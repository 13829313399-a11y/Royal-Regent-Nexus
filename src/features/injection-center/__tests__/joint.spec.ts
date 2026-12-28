import { computed, effectScope, shallowRef } from 'vue'
import { afterEach, describe, it, expect, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { http } from '@/lib/http'
import type { Board, Line } from '../model'
import {
  needsJoint,
  useJointTrial,
  matchesReceipt,
  type JointChange,
  type JointPreview,
  type TrackSlot,
} from '../joint'
import { trackScale, trackOrder } from '../jointTracks'
import { orders } from '../workflow'
import JointReview from '../JointReview.vue'

vi.mock('@/lib/http', () => ({ http: { post: vi.fn() }, getApiErrorMessage: String }))
const through = '2026-12-31T20:00:00'
const first = {
  id: 'a',
  name: '外壳',
  bill: 'A',
  mold: 'MX01',
  machine: '旧07',
  owner: 'huaxing',
  status: '已排',
  qty: 100,
  material: 'PP',
  due: '2027-01-02',
  done: 0,
  left: 100,
  slot: { stock: '2027-01-03T15:00', late: 1, level: '可接' },
} as Line
const next = {
  ...first,
  id: 'b',
  name: '底座',
  mold: 'MX02',
  machine: '旧09',
  slot: { stock: '2027-01-02T19:30', late: 0, level: '可接' },
} as Line
const board = {
  version: 24,
  catalogVersion: 7,
  factory: 'huaxing',
  actor: 'user-1',
  shots: [],
  rows: [first, next],
  pace: { through, lines: { b: { estimate: { warning: true, late: 1 } } } },
} as unknown as Board
const moved: JointChange = {
  id: 'a',
  from: '旧07',
  machine: '新01',
  fromRank: 1,
  rank: 2,
  late: 1,
  previous: first.slot!.stock!,
  previousSetup: 72,
  setup: 72,
  change: '转模',
  prepare: '2026-12-31T03:30',
  end: '2026-12-31T09:30',
  stock: '2027-01-02T09:30',
}
const receipt = { through, changes: [moved], saved: 1 }
const plan: JointPreview = {
  through,
  partial: false,
  checked: 12,
  at: '2026-12-31T20:03',
  bills: [
    {
      bill: 'A',
      owner: 'huaxing',
      count: 2,
      unknown: 0,
      changed: ['a'],
      others: [{ id: 'b', stock: next.slot!.stock!, late: 0 }],
      remaining: [],
      before: { stock: first.slot!.stock!, last: 'a', late: 1, limiting: 'a' },
      after: { stock: next.slot!.stock!, last: 'b', late: 0, limiting: null },
      saved: true,
    },
  ],
  changes: [moved],
  options: [{ id: 'a', machines: ['新01', '新03'] }],
  offer: [{ id: 'a', machine: moved.machine, rank: moved.rank }],
  untouched: 1,
  reasons: {},
  remainingDays: {},
  saved: 0,
  tracks: [],
  limit: 16,
}
function setup(initial: Board = board) {
  const source = shallowRef<Board | undefined>(initial)
  const scope = effectScope()
  const fail = vi.fn()
  const trial = scope.run(() =>
    useJointTrial(
      computed(() => source.value),
      fail,
    ),
  )!
  return { trial, source, fail, scope }
}
const post = vi.mocked(http.post)
afterEach(() => post.mockReset())

describe('联合试排与齐套', () => {
  it('计划迟交和班产预警合并，单条不重复发起全厂试排', () => {
    expect(needsJoint(board)).toBe(true)
    expect(needsJoint({ ...board, rows: [next] })).toBe(false)
    for (const protectedLine of [
      { locked: true },
      { status: '生产中' },
      { loan: 'loan-1' },
      { owner: 'huakang-a' },
      { shipment: 'order-1' },
      { left: 0 },
    ]) {
      expect(needsJoint({ ...board, rows: [first, { ...next, ...protectedLine }] })).toBe(false)
    }
    expect(needsJoint({ ...board, shots: [{ line: 'a', qty: 0 } as Board['shots'][number]] })).toBe(
      false,
    )
  })
  it('整单最后入库只取未完工胶件，待排时不显示虚假齐套日期', () => {
    const closed = {
      ...first,
      id: 'z',
      status: '已归档',
      left: 0,
      slot: { stock: '2027-01-09T23:45' },
    } as Line
    const [kit] = orders([first, next, closed])
    expect(kit!.lastPart).toBe(first)
    expect(kit!.stock).toBe(first.slot!.stock)
    expect(
      orders([first, { ...next, machine: '', status: '待排', slot: undefined }])[0]!.lastPart,
    ).toBeUndefined()
  })
  it('草稿回执必须核对这批明细和机台位置', () => {
    const payload = { through, offer: plan.offer }
    expect(matchesReceipt(receipt, payload)).toBe(true)
    expect(matchesReceipt({ ...receipt, through: '2027-01-01T08:00' }, payload)).toBe(false)
    for (const fields of [{ id: 'b' }, { machine: '新34' }, { rank: 1 }]) {
      expect(matchesReceipt(receipt, { through, offer: [{ ...plan.offer[0], ...fields }] })).toBe(
        false,
      )
    }
    expect(matchesReceipt(receipt, { through, offer: [] })).toBe(false)
  })
  it('只读试算，取消选择不发送请求，恢复默认不重算', async () => {
    post.mockResolvedValueOnce({ data: plan })
    const { trial, scope } = setup()
    await flushPromises()
    expect(post).toHaveBeenCalledWith(
      '/injection-center/huaxing/joint-preview',
      { actor: 'user-1', version: 24, catalogVersion: 7, through },
      expect.anything(),
    )
    expect(trial.label.value).toBe('1 单可按期')
    await trial.calculate([])
    expect(trial.result.value).toBeUndefined()
    trial.reset()
    expect(trial.result.value).toBe(plan)
    expect(post).toHaveBeenCalledTimes(1)
    scope.stop()
  })
  it('切换机台和交班后迟到的响应不能覆盖当前方案', async () => {
    let complete!: (value: { data: JointPreview }) => void
    const later = new Promise<{ data: JointPreview }>((resolve) => {
      complete = resolve
    })
    post.mockResolvedValueOnce({ data: plan })
    const { trial, source, scope, fail } = setup()
    await flushPromises()
    post
      .mockReturnValueOnce(later)
      .mockResolvedValueOnce({ data: { ...plan, changes: [], offer: [] } })
    const request = trial.calculate([{ id: 'a', machine: '新01' }])
    await trial.calculate([{ id: 'a', machine: '新03' }])
    expect(trial.result.value?.changes).toHaveLength(0)
    expect(post.mock.calls[1]![2]?.signal?.aborted).toBe(true)
    complete({ data: plan })
    await request
    expect(trial.result.value?.changes).toHaveLength(0)
    expect(fail).not.toHaveBeenCalled()
    source.value = undefined
    expect(trial.automatic.value).toBeUndefined()
    expect(trial.visible.value).toBe(false)
    scope.stop()
  })
  it('交班或账号变化后不保留选择和失效回执', async () => {
    const { trial, source, scope, fail } = setup({ ...board, jointAdopted: receipt })
    expect(trial.receipt.value).toEqual(receipt)
    expect(post).not.toHaveBeenCalled()
    post.mockResolvedValueOnce({ data: plan })
    trial.nextGroup()
    await flushPromises()
    expect(trial.result.value).toBe(plan)
    trial.reset()
    expect(trial.result.value).toBeUndefined()
    expect(trial.receipt.value).toEqual(receipt)
    post.mockRejectedValueOnce(new Error('已交班'))
    source.value = { ...board, actor: 'user-2' }
    await flushPromises()
    expect(fail).toHaveBeenCalled()
    expect(trial.problem.value).toContain('已交班')
    expect(trial.receipt.value).toBeUndefined()
    expect(trial.result.value).toBeUndefined()
    scope.stop()
  })
})
describe('同一时间尺对照', () => {
  const slot = (id: string, prepare: string, end: string): TrackSlot => ({
    id,
    prepare,
    start: prepare,
    end,
  })
  const before = slot('a', '2026-12-31T20:00', '2027-01-01T08:00')
  const after = slot('a', '2026-12-31T08:00', '2026-12-31T20:00')
  const fixed = slot('b', '2027-01-01T12:00', '2027-01-02T08:00')
  const tracks = [
    { machine: '新01', before: [], after: [after] },
    { machine: '旧09', before: [fixed], after: [] },
    { machine: '旧07', before: [before], after: [] },
  ]
  it('跨年白夜班、空队列和停用空隙保持实际比例', () => {
    const scale = trackScale(tracks)!
    expect(scale.ticks.map((t) => t.label)).toEqual(['12-31', '01-01'])
    expect(scale.bar(before)).toEqual({ left: '25%', width: '25%' })
    expect(scale.bar(after)).toEqual({ left: '0%', width: '25%' })
    expect(trackScale([])).toBeUndefined()
  })
  it('同机多条只显示一组轨道，聚焦时只保留关联两台', () => {
    const changes = [moved, { ...moved, id: 'b', from: '旧09' }]
    expect(trackOrder(tracks, changes).map((t) => t.machine)).toEqual(['旧07', '新01', '旧09'])
    expect(trackOrder(tracks, changes, 'b').map((t) => t.machine)).toEqual(['旧09', '新01'])
  })
})

describe('整组采纳界面', () => {
  const base = {
    board,
    plan,
    auto: plan,
    more: false,
    continuing: false,
    problem: '',
    blocked: false,
    computing: false,
    busy: false,
    stale: false,
  }
  it('同机连续插单按生产顺序展示与编号，采纳和撤销保留原始顺序', async () => {
    const front = { ...moved, id: 'b', from: '旧09', rank: 1 }
    const changes = [moved, front]
    const offer = changes.map(({ id, machine, rank }) => ({ id, machine, rank }))
    const multi = {
      ...plan,
      changes,
      offer,
      bills: [{ ...plan.bills[0]!, changed: ['a', 'b'], others: [] }],
      options: [...plan.options, { id: 'b', machines: ['新01'] }],
      tracks: [
        {
          machine: '新01',
          before: [],
          after: [
            { id: 'b', prepare: '2026-12-30T23:30', start: '2026-12-31T00:30', end: moved.prepare },
            { id: 'a', prepare: moved.prepare, start: '2026-12-31T04:30', end: moved.end },
          ],
        },
      ],
    }
    const action = vi.fn().mockResolvedValue(true)
    const wrapper = mount(JointReview, { props: { ...base, plan: multi, auto: multi, action } })
    const texts = (selector: string) => wrapper.findAll(selector).map((x) => x.text())
    expect(texts('.ij-id b')).toEqual(['底座', '外壳'])
    await wrapper.get('.ij-tune').trigger('click')
    expect(texts('.ij-pick label b')).toEqual(['底座', '外壳'])
    await wrapper.get('.ic-switch button:nth-child(2)').trigger('click')
    expect(texts('.ij-chips button b')).toEqual(['底座', '外壳'])
    expect(texts('.ij-bar.incoming b')).toEqual(['1', '2'])
    await wrapper.get('footer .primary').trigger('click')
    expect(action).toHaveBeenCalledWith('joint-adopt', { through, offer })
    expect(offer.map((v) => v.id)).toEqual(['a', 'b'])
    await wrapper.setProps({ plan: undefined, receipt: { ...receipt, changes } })
    expect(texts('.ij-id b')).toEqual(['底座', '外壳'])
    await wrapper.get('footer button').trigger('click')
    expect(action).toHaveBeenCalledWith('joint-undo', { through, receipt: ['a', 'b'] })
    expect(changes.map((v) => v.id)).toEqual(['a', 'b'])
    wrapper.unmount()
  })
  it('只固定人工指定的机台，其他勾选任务交给系统搭配', async () => {
    const multi = {
      ...plan,
      changes: [moved, { ...moved, id: 'b', from: '旧09', machine: '新03' }],
      options: [...plan.options, { id: 'b', machines: ['新01', '新03'] }],
    }
    const wrapper = mount(JointReview, {
      props: { ...base, plan: multi, auto: multi, action: vi.fn() },
    })
    await wrapper.get('.ij-tune').trigger('click')
    const select = wrapper.findAll('select')
    expect(select[0]!.element.value).toBe('')
    await select[0]!.setValue('新03')
    expect(wrapper.emitted('recalculate')).toEqual([
      [
        [
          { id: 'a', machine: '新03' },
          { id: 'b', machine: '' },
        ],
      ],
    ])
    wrapper.unmount()
  })
  it('不将未确认的产量混入旧方案或开放采纳', async () => {
    const action = vi.fn()
    const wrapper = mount(JointReview, { props: { ...base, blocked: true, action } })
    expect(wrapper.find('.ij-outcome').exists()).toBe(false)
    expect(wrapper.find('.primary').exists()).toBe(false)
    expect(wrapper.text()).toContain('请先处理未提交的产量')
    wrapper.unmount()
  })
  it('跟进清单与整单齐套同用最晚的迟交天数，缺依据时不补零', async () => {
    const same = {
      ...plan,
      bills: [
        {
          ...plan.bills[0]!,
          saved: false,
          remaining: ['b'],
          after: { ...plan.bills[0]!.after, late: 2 },
          others: [{ ...plan.bills[0]!.others[0]!, late: 2 }],
        },
      ],
      remainingDays: { b: 2 },
    }
    const wrapper = mount(JointReview, { props: { ...base, plan: same, action: vi.fn() } })
    expect(wrapper.get('.ij-held').text()).toContain('晚 2 天')
    expect(wrapper.get('.ij-kit').text()).toContain('仍晚 2 天')
    await wrapper.setProps({ plan: { ...same, remainingDays: { b: null } } })
    expect(wrapper.get('.ij-held').text()).toContain('交期待核')
    wrapper.unmount()
  })
  it('最后入库可能换成别的胶件，交期跨年且采纳只传服务端提案', async () => {
    const action = vi.fn().mockResolvedValue(true)
    const wrapper = mount(JointReview, { props: { ...base, action } })
    expect(wrapper.get('.ij-kit').text()).toContain('最后入库 · 底座')
    expect(wrapper.find('.ij-mate').exists()).toBe(false)
    await wrapper.get('.ij-mates-toggle').trigger('click')
    expect(wrapper.get('.ij-mate').text()).toContain('最后入库 · 按期')
    expect(wrapper.get('.ij-mate').text()).toContain('2027-01-02 19:30')
    expect(wrapper.get('.ij-was').text()).toContain('2027-01-03')
    await wrapper.get('footer button.primary').trigger('click')
    expect(action).toHaveBeenCalledWith('joint-adopt', { through, offer: plan.offer })
    expect(action).toHaveBeenCalledTimes(1)
    wrapper.unmount()
  })
  it('同单另有待核、班次过期或手动组合不可行时不误报整单', async () => {
    const action = vi.fn()
    const bill = plan.bills[0]!
    const partial = {
      ...plan,
      bills: [
        {
          ...bill,
          saved: false,
          unknown: 1,
          after: { stock: null, last: null, late: null, limiting: 'b' },
        },
      ],
    }
    const wrapper = mount(JointReview, { props: { ...base, plan: partial, action } })
    expect(wrapper.get('.ij-kit').text()).toContain('齐套待核')
    expect(wrapper.get('.ij-outcome').text()).not.toContain('按期齐套')
    expect(wrapper.find('.ij-kit .ij-ok').exists()).toBe(false)
    await wrapper.setProps({
      selection: [{ id: 'a', machine: '新03' }],
      plan: { ...plan, offer: [], changes: [] },
    })
    expect(wrapper.text()).toContain('当前组合未找到')
    expect(wrapper.find('footer button.primary').exists()).toBe(false)
    await wrapper.setProps({ stale: true, plan: undefined })
    expect(wrapper.text()).toContain('刷新排期')
    expect(wrapper.findAll('.ij-grid')).toHaveLength(0)
    expect(action).not.toHaveBeenCalled()
    wrapper.unmount()
  })
})
