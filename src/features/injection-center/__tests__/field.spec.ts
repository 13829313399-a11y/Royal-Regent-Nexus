import { mount, flushPromises } from '@vue/test-utils'
import { it, expect, vi, afterEach } from 'vitest'
import { http } from '@/lib/http'
import { buildCapacity, reason, percent, type CapacityGroup } from '../capacity'
import { checkSheet, matchesBoard, sendSheet } from '../shiftSheet'
import { submission } from '../workflow'
import type { Board, Floor, Line, Slot, Step } from '../model'
import ShiftReturn from '../ShiftReturn.vue'
import FloorPreparation from '../FloorPreparation.vue'
import HandoverPanel from '../HandoverPanel.vue'

vi.mock('@/lib/http', () => ({ http: { post: vi.fn() }, getApiErrorMessage: () => '请重试' }))
vi.mock('vue-router', () => ({ onBeforeRouteUpdate: vi.fn(), onBeforeRouteLeave: vi.fn() }))
const post = vi.mocked(http.post)
afterEach(() => vi.resetAllMocks())
const machine = '旧07'
const line: Line & Slot = {
  id: 'job',
  machine,
  mold: 'MX-2406',
  tool: 'MX-2406',
  name: '外壳',
  bill: 'P-261213',
  sku: 'RR-8405',
  rank: 1,
  status: '生产中',
  qty: 16000,
  done: 1900,
  left: 14100,
  target: 3200,
  source: '仓库原单',
  owner: 'huaxing',
  due: '2026-12-23',
  level: '可接',
  reasons: [],
  issues: [],
  blocked: false,
  change: '转模',
  setup: 120,
  prepare: '2026-12-19T08:00',
}
const date = { day: '2026-12-19', shift: '夜班' }
const board: Board = {
  version: 55,
  factory: 'huaxing',
  actor: '排期员',
  source: '',
  at: '',
  anchor: '',
  daysOff: [],
  releases: 54,
  shift: date,
  rates: {},
  machines: [{ id: machine }],
  rows: [line],
  shots: [],
  shipments: [],
  tools: {},
  labels: {},
  issues: [],
}
const result = {
  ...date,
  crew: '白夜班',
  digest: 'result',
  same: 7,
  empty: 1,
  issues: [{ machine, mold: line.mold, cell: 'J8', shift: '夜班', reason: '导出后已登记 1800' }],
  entries: [
    {
      id: line.id,
      ...date,
      shift: '白班',
      qty: 0,
      mode: 'total',
      note: '班产表 I4',
      before: null,
      cell: 'I4',
    },
    { id: line.id, ...date, qty: 1800, mode: 'total', note: '班产表 J4', before: 1900, cell: 'J4' },
  ],
}
it('回导用同一份原表发送，零产有记录，更正按净差试算、按总量核对', async () => {
  const file = new File(['xlsx'], '班产表.xlsx')
  post.mockResolvedValue({ data: result })
  const s = await checkSheet(file, board)
  expect(s.batch.map((e) => e.qty)).toEqual([0, -100])
  expect(submission(s.batch).map((e) => e.qty)).toEqual([0, 1800])
  expect(matchesBoard(s, board)).toBe(true)
  for (const change of [
    { version: 56 },
    { factory: 'huadeng' },
    { catalogVersion: 1 },
    { actor: '其他人' },
  ]) {
    expect(matchesBoard(s, { ...board, ...change })).toBe(false)
  }
  await sendSheet(s.factory, s.file, { digest: s.digest, confirm: true })
  for (const [i, [url, form, options]] of post.mock.calls.entries()) {
    expect(url).toContain('/huaxing/import')
    expect(options?.headers).toHaveProperty('Content-Type', undefined)
    expect(form).toBeInstanceOf(FormData)
    expect((form as FormData).get('file')).toBe(file)
    expect(JSON.parse(String((form as FormData).get('options')))).toEqual(
      i
        ? { type: 'shift', confirm: true, digest: 'result' }
        : { type: 'shift', version: 55, catalogVersion: 0 },
    )
  }
  const w = mount(ShiftReturn, { props: { sheet: s, busy: false, stale: false } })
  expect(w.text()).toContain('待确认 2 笔')
  expect(w.text()).toContain('净变动 -100 啤')
  expect(w.text()).toContain('新填 1')
  expect(w.text()).toContain('更正 1')
  expect(w.text()).toContain('相同跳过 7')
  expect(w.text()).toContain('J8')
  await w.setProps({ stale: true })
  expect(w.text()).not.toContain('待确认 2 笔')
  await w.get('[role="alert"] button').trigger('click')
  expect(w.emitted('retry')).toHaveLength(1)
  w.unmount()
})
const summary: CapacityGroup = {
  machine,
  mold: line.mold,
  tool: line.tool,
  name: line.name,
  material: 'PP',
  color: '红色',
  powder: 'T2',
  standard: 1600,
  prior: { median: 1400, count: 3 },
  recent: { median: 1050, count: 3 },
  samples: [
    ...['2026-12-07', '2026-12-08', '2026-12-09', '2026-12-17', '2026-12-18', '2026-12-19'].map(
      (day, i) => ({
        id: line.id,
        bill: line.bill,
        day,
        shift: '夜班',
        qty: [1350, 1400, 1450, 1040, 1060, 1050][i]!,
      }),
    ),
  ],
}
it('产能按交班点对齐白夜班，保留缺口，配方不混用，低于标准和趋势各用自己的分母', () => {
  const other = {
    ...summary,
    material: 'ABS',
    samples: [{ ...summary.samples[0]!, qty: 9000 }],
    prior: { median: null, count: 1 },
    recent: { median: null, count: 0 },
  }
  const { rows, slots, lower, ceiling } = buildCapacity({
    through: '2026-12-20T08:00:00',
    groups: [other, summary],
    omitted: {},
  })
  expect(slots).toHaveLength(28)
  expect(slots[14]).toMatchObject({ day: '2026-12-13', shift: '白班' })
  expect(slots.at(-1)).toMatchObject(date)
  expect(rows[0]?.series[26]?.sample).toBeUndefined()
  expect(rows[0]?.series.at(-1)?.sample?.qty).toBe(1050)
  expect(rows[0]!.key).not.toEqual(rows[1]!.key)
  expect(rows[0]!.allBelow).toBe(true)
  expect(percent(rows[0]!.delta!)).toBe('-34.4%')
  expect(percent(rows[0]!.trend!)).toBe('-25%')
  expect(ceiling).toBe(1.25)
  expect(rows[1]!.delta).toBeNull()
  expect(lower).toBe(1)
  expect(reason(other.recent)).toBe('无样本')
  expect(reason(other.prior)).toBe('样本不足')
  expect(reason({ median: null, count: 4 })).toBe('波动较大')
})
it('晚交班只算已结束白班，不用本夜班；当期有整班达到标准时不标各班均低', () => {
  const today = { ...summary.samples[5]!, day: '2026-12-20', shift: '白班', qty: 1600 }
  const { slots, rows } = buildCapacity({
    through: '2026-12-20T20:00:00',
    groups: [{ ...summary, samples: [...summary.samples, today] }],
    omitted: {},
  })
  expect(slots[14]).toMatchObject({ day: '2026-12-13', shift: '夜班' })
  expect(slots.at(-1)).toMatchObject({ day: '2026-12-20', shift: '白班' })
  expect(rows[0]!.allBelow).toBe(false)
  expect(rows[0]!.series.at(-1)?.ratio).toBe(1)
})

const next = {
  ...line,
  id: 'next',
  tool: 'MX-2511',
  mold: 'MX-2511',
  done: 0,
  qty: 200,
  left: 200,
  rank: 2,
  name: '电池盖',
  prepare: '2026-12-20T14:00',
}
const later = {
  ...next,
  id: 'later',
  tool: 'MX-2512',
  mold: 'MX-2512',
  rank: 3,
  prepare: '2026-12-20T20:00',
}
const step: Step = {
  token: 'v1',
  tool: line.tool,
  currentId: line.id,
  nextId: next.id,
  afterId: next.id,
  nextTool: next.tool,
  action: 'down',
  blocked: '',
  groupIds: [line.id],
  continues: false,
  lastOnly: false,
  held: false,
}
const floor: Floor = {
  version: 54,
  stamp: '2026-12-18T08:00',
  updated: '2026-12-20T08:00',
  rows: [line, next, later],
  steps: { [machine]: step },
  preparations: [
    {
      id: next.id,
      machine,
      prepare: next.prepare,
      period: '本班',
      ahead: line.id,
      occupied: false,
    },
    {
      id: later.id,
      machine,
      prepare: later.prepare,
      period: '下一班',
      ahead: next.id,
      occupied: true,
    },
  ],
}
it('准备表按发布的班次分开显示，带回对应任务，绝不代替上下模', async () => {
  const w = mount(FloorPreparation, { props: { floor, lost: false, filter: 'now' } })
  expect(w.text()).toContain('前单欠 14,100 啤')
  expect(w.text()).not.toContain(later.tool)
  await w.get('.ic-prep-row').trigger('click')
  expect(w.emitted('station')).toEqual([[machine, next.id]])
  await w.setProps({ filter: 'next' })
  expect(w.text()).toContain('实物仍在别机')
  expect(w.get('.ic-prep-row').text()).toContain(later.tool)
  expect(post).not.toHaveBeenCalled()
  w.unmount()
})
it('准备目标已在卡片内时只标记一次，点常见异常可直接发给对应任务；未确认交接', async () => {
  post.mockResolvedValue({ data: {} })
  const w = mount(HandoverPanel, {
    props: { factory: board.factory, machine, floor, step, lost: false, focusPreparation: next.id },
  })
  expect(w.get('article.for-prep').text()).toContain('电池盖')
  expect(w.find('.ic-focus-prep').exists()).toBe(false)
  await w.get('.ic-floor-act button.plain').trigger('click')
  expect(w.get('.ic-issue-target [aria-pressed="true"]').text()).toContain(next.tool)
  await w.get('.ic-issue-types button').trigger('click')
  await w.get('form').trigger('submit')
  await flushPromises()
  expect(post).toHaveBeenCalledTimes(1)
  expect(post.mock.calls[0]![1]).toMatchObject({
    operation: 'issue',
    line: next.id,
    category: '物料未到',
    token: step.token,
    release: 54,
    machine,
  })
  expect(w.emitted('sync')).toHaveLength(1)
  w.unmount()
})
it('反馈填写期间任务被撤下，保留原文，断线或未重新核对时不发送', async () => {
  const w = mount(HandoverPanel, {
    props: {
      factory: board.factory,
      machine,
      floor,
      step,
      lost: false,
      focusPreparation: later.id,
    },
  })
  expect(w.get('.ic-focus-prep').text()).toContain(later.tool)
  await w.get('.ic-floor-act button.plain').trigger('click')
  await w.get('textarea').setValue('请协助核对夹具')
  await w.setProps({ lost: true })
  await w.get('form').trigger('submit')
  await w.setProps({ lost: false, floor: { ...floor, preparations: [] } })
  expect(w.text()).toContain('交接已变更，核对后继续')
  await w.get('form').trigger('submit')
  await w.setProps({ step: undefined })
  expect(w.get('textarea').element.value).toBe('请协助核对夹具')
  await w.get('form').trigger('submit')
  expect(post).not.toHaveBeenCalled()
  w.unmount()
})

it('同机两条准备只突出所选任务，反馈跟随明细，实物占用同时可见', async () => {
  const both = {
    ...floor,
    preparations: floor.preparations!.map((x) => ({ ...x, period: '本班' as const })),
    feedback: [
      {
        machine,
        tool: later.tool,
        line: later.id,
        actor: '换模员',
        stamp: '2026-12-20T08:00',
        note: '缺夹具',
      },
    ],
  }
  const list = mount(FloorPreparation, {
    props: { floor: both, filter: 'now', active: later.id, lost: false },
  })
  expect(list.findAll('[aria-current="true"]')).toHaveLength(1)
  expect(list.get('[aria-current="true"]').text()).toContain('有反馈待处理')
  expect(list.get('[aria-current="true"]').text()).toContain('实物仍在别机')
  expect(list.findAll('.ic-prep-row')[0]!.text()).not.toContain('反馈')
  list.unmount()
  const w = mount(HandoverPanel, {
    props: {
      factory: board.factory,
      machine,
      floor: both,
      step,
      lost: false,
      focusPreparation: next.id,
    },
  })
  await w.get('.ic-floor-act button.plain').trigger('click')
  await w.get('textarea').setValue('确认夹具编号')
  await w.setProps({ focusPreparation: later.id })
  expect(w.get('textarea').element.value).toBe('确认夹具编号')
  expect(w.text()).toContain('交接已变更，核对后继续')
  await w.get('form').trigger('submit')
  expect(post).not.toHaveBeenCalled()
  await w.get('form .ic-inline button:last-child').trigger('click')
  expect(w.get('.ic-issue-target [aria-pressed="true"]').text()).toContain(later.tool)
  await w.get('form').trigger('submit')
  await flushPromises()
  expect(post.mock.calls[0]![1]).toMatchObject({ line: later.id, note: '确认夹具编号' })
  w.unmount()
})
