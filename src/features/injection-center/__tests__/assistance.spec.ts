import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, it, vi } from 'vitest'
import { http } from '@/lib/http'
import ChangeoverHint from '../ChangeoverHint.vue'
import Exchange from '../Exchange.vue'
import DeskTasks from '../DeskTasks.vue'
import WarehouseChanges from '../WarehouseChanges.vue'
import type { Board, Line, Slot } from '../model'
import { runPositions, savedText, trialLabels, type RunOption } from '../changeover'
import { balance, type WarehouseReview } from '../warehouse'
import { blockers, deliveryRisk, orders, roster } from '../workflow'

vi.mock('@/lib/http', () => ({ http: { post: vi.fn() } }))
const post = vi.mocked(http.post)
afterEach(() => {
  vi.useRealTimers()
  vi.resetAllMocks()
})

const slot: Slot = {
  level: '可接',
  blocked: false,
  change: '转模转色',
  setup: 100.8,
  late: 0,
  end: '2026-12-25T13:00',
  issues: [],
  reasons: [],
}
function line(id: string): Line {
  return {
    id,
    owner: 'huaxing',
    machine: '旧10',
    mold: id === 'b' ? 'M2' : 'M1',
    tool: id === 'b' ? 'M2' : 'M1',
    name: id === 'b' ? '旋钮' : '锁扣',
    bill: 'P-' + id,
    status: '已排',
    color: id === 'b' ? '白' : '蓝',
    sku: '01',
    qty: 300,
    left: 300,
    done: 0,
    rank: 1,
    target: 3600,
    due: '2026-12-30',
    material: 'PP',
    slot,
    source: '仓库',
  }
}
const rows = ['a', 'b', 'c'].map(line)
it('连排后易混淆的行才补充货号，换序后跟随明细，重复货号用仓库编号', () => {
  const a = { ...line('a'), bill: '同一单', sku: 'A', original: { warehouseId: '11' } }
  const c = { ...line('c'), bill: '同一单', sku: 'C', original: { warehouseId: '12' } }
  expect(trialLabels(rows).size).toBe(0)
  expect([...trialLabels([c, line('b'), a])]).toEqual([
    ['c', '货号 C'],
    ['a', '货号 A'],
  ])
  expect(trialLabels([a, { ...c, sku: 'A' }]).get('c')).toBe('明细 12')
  expect(trialLabels([a, { ...c, color: '绿' }]).size).toBe(0)
})
it('手动插位已有货号，仅为相同货号的候选位置补充仓库明细编号', () => {
  const same = { ...line('a'), original: { warehouseId: 'R-11' } }
  const other = { ...same, id: 'b', sku: '02' }
  const copy = { ...same, id: 'c', original: { warehouseId: 'R-12' } }
  expect([...trialLabels([copy, other, same], { skuVisible: true })]).toEqual([
    ['c', '明细 R-12'],
    ['a', '明细 R-11'],
  ])
  expect(trialLabels([same, other], { skuVisible: true }).size).toBe(0)
})
const board: Board = {
  actor: '试验',
  factory: 'huaxing',
  version: 10,
  catalogVersion: 2,
  at: '2026-12-20T08:00',
  source: '',
  anchor: '',
  shift: { day: '2026-12-18', shift: '夜班' },
  shots: [],
  machines: [{ id: '旧10' }],
  tools: {},
  rows,
  rates: {},
  shipments: [],
  labels: {},
  daysOff: [],
  releases: 2,
  issues: [],
  shiftChecks: [
    { id: 'a', machines: ['原机'], source: '交接' },
    { id: 'c', machines: ['旧10'], source: '发布' },
  ],
}
it('交期入口与订单进度同口径，区分单数和明细，排除未定和完工，不重复计入待处理', async () => {
  const late = { ...line('a'), bill: 'P', slot: { ...slot, late: 2 } }
  const booked = [
    late,
    { ...late, id: 'b' },
    { ...late, id: 'c', owner: 'huadeng' },
    { ...late, id: 'd', left: 0 },
    { ...late, id: 'e', status: '外发' },
    { ...late, id: 'f', status: '已归档' },
  ]
  const b = { ...board, rows: booked, shiftChecks: [] }
  const risks = orders(booked).filter((g) => g.late)
  expect(deliveryRisk(booked)).toEqual({
    orders: risks.length,
    lines: risks.flatMap((g) => g.lateLines).length,
  })
  expect(deliveryRisk([{ ...late, slot: { ...late.slot, blocked: true } }])).toEqual({
    orders: 0,
    lines: 0,
  })
  expect(blockers(b)).toEqual([])
  const w = mount(DeskTasks, { props: { board: b, issues: [], busy: false } })
  expect(w.text()).toBe('交期风险 2 单 · 3 条明细')
  await w.get('.ic-task-risk').trigger('click')
  expect(w.emitted('delivery')).toEqual([[]])
  await w.setProps({ board: { ...b, rows: [] } })
  expect(w.find('button').exists()).toBe(false)
  w.unmount()
})
it('合并上一班待核，能找到已调机的任务，核完隐藏入口', async () => {
  const b = { ...board, rows: rows.map((r) => ({ ...r, slot: undefined })) }
  expect([...roster(b, '2026-12-18', '夜班')]).toEqual(['a', 'c'])
  expect(roster(b, '2026-12-18', '白班').size).toBe(0)
  const w = mount(DeskTasks, {
    props: { board, issues: [], busy: false },
  })
  const prompt = w.get('.ic-task-shift')
  expect(prompt.text()).toBe('上一班待核 2 条')
  expect(prompt.attributes('title')).toContain('2026-12-18 夜班')
  await prompt.trigger('click')
  expect(w.emitted('shift')).toEqual([[]])
  await w.setProps({ board: { ...board, shiftChecks: [] } })
  expect(w.text()).not.toMatch(/上一班待核|核对班产/)
  w.unmount()
})

const review: WarehouseReview = {
  token: 'checked',
  count: 1,
  unchanged: 6,
  items: [
    {
      bill: 'P-a',
      old: [line('a')],
      new: [{ ...line('a'), row: 9, qty: 500 }],
      reason: '',
      fields: [{ key: 'qty', label: '需啤数', old: 300, value: 500, prior: 300 }],
    },
  ],
  effects: [{ ...line('b'), old: slot, new: { ...slot, late: 1 } }],
}
it('改单只展开新增风险，保留实报和超啤，不用负数误导', async () => {
  const w = mount(WarehouseChanges, { props: { review, at: board.at } })
  expect(w.text()).toMatch(/1 条可更新.*6 条相同已略过/)
  expect(w.get('details').element.open).toBe(true)
  expect(w.text()).toContain('已啤 0 · 欠 300 → 欠 500')
  const hold = {
    ...review.items[0]!,
    reason: '新需求低于已啤数，保留实报',
    old: [{ ...line('a'), done: 600, left: -300 }],
  }
  expect(balance(hold)).toBe('已啤 600 · 超 300 → 超 100')
  expect(balance({ ...hold, new: [] })).toBe('')
  await w.setProps({
    review: { ...review, count: 0, token: '', effects: [], items: [hold] },
  })
  expect(w.text()).toContain('新需求低于已啤数')
  expect(w.text()).not.toContain('可更新草稿')
  w.unmount()
})
async function preview(mixed = false, result = review) {
  const bills = mixed ? ['P-a', 'P-b'] : ['P-a']
  post.mockResolvedValueOnce({
    data: {
      type: 'warehouse',
      rows: rows.slice(0, bills.length),
      bills,
      duplicate: !mixed,
      duplicateBills: ['P-a'],
      review: result,
    },
  })
  const w = mount(Exchange, {
    props: {
      board,
      rows,
      selection: [],
      pending: 0,
      kind: '导入',
      date: board.shift.day,
      fields: [],
    },
  })
  const input = w.get('input[type=file]')
  Object.defineProperty(input.element, 'files', {
    value: [new File(['demo'], '改单.xlsx')],
  })
  await input.trigger('change')
  await flushPromises()
  return w
}
function sent(n: number) {
  const body = post.mock.calls[n]![1] as FormData
  return JSON.parse(String(body.get('options')))
}
it('混合文件默认只导入新单，清空新单不能自动选择改单', async () => {
  const w = await preview(true)
  expect(w.get('details').element.open).toBe(false)
  expect(w.text()).toContain('若更新已有草稿')
  expect(sent(0)).toMatchObject({
    confirm: false,
    version: 10,
    catalogVersion: 2,
  })
  expect(sent(0)).not.toHaveProperty('reviewToken')
  const apply = w.get('footer button')
  expect(apply.text()).toBe('导入并整单试排')
  await w
    .findAll('button')
    .find((b) => b.text() === '清空')!
    .trigger('click')
  expect(apply.attributes('disabled')).toBeDefined()
  await w.get('footer input').setValue(true)
  expect(w.get('details').element.open).toBe(true)
  expect(w.text()).toContain('采用改单后')
  expect(apply.text()).toBe('确认更新 1 条草稿')
  post.mockResolvedValueOnce({ data: { ids: ['a'] } })
  await apply.trigger('click')
  await flushPromises()
  expect(sent(1)).toMatchObject({
    confirm: true,
    bills: [],
    reviewToken: 'checked',
  })
  expect(w.emitted('imported')).toEqual([[['a'], 1]])
  w.unmount()
})
it('只导入新单不会携带改单凭据，草稿或工模变更后禁止确认', async () => {
  const w = await preview(true)
  post.mockResolvedValueOnce({ data: { ids: ['b'] } })
  await w.get('footer button').trigger('click')
  await flushPromises()
  expect(sent(1).bills).toEqual(['P-b'])
  expect(sent(1)).not.toHaveProperty('reviewToken')
  expect(w.emitted('imported')).toEqual([[['b'], 0]])
  w.unmount()
  const update = await preview()
  expect(update.get('footer button').text()).toBe('确认更新 1 条草稿')
  await update.setProps({ board: { ...board, catalogVersion: 3 } })
  expect(update.get('footer button').attributes('disabled')).toBeDefined()
  expect(update.text()).toContain('请重新选取文件核对')
  update.unmount()
})
it('完全重复不显示确认按钮', async () => {
  const w = await preview(false, {
    ...review,
    count: 0,
    token: '',
    items: [],
    effects: [],
  })
  expect(w.text()).toContain('无需重复导入')
  expect(w.find('footer').exists()).toBe(false)
  w.unmount()
})

const run: RunOption = {
  partner: 'a',
  move: { machine: '旧10', before: 'b', ids: ['c'] },
  sameTool: true,
  pushed: 1,
  molds: 1,
  colors: 1,
  minutes: 100.8,
  before: { molds: 2, colors: 2, minutes: 201.6 },
  after: { molds: 1, colors: 1, minutes: 100.8 },
  diff: [{ id: 'c', old: slot, new: { ...slot, setup: 0, change: '续啤' } }],
}
it('预览还原前后顺序和节省时间，不修改原排期', () => {
  const [q] = runPositions(rows, run)
  expect(q!.old.map((r) => r.id)).toEqual(['a', 'b', 'c'])
  expect(q!.next.map((r) => r.id)).toEqual(['a', 'c', 'b'])
  expect(rows.map((r) => r.id)).toEqual(['a', 'b', 'c'])
  expect(savedText({ molds: 0, colors: 1, minutes: 30 })).toBe('少转色 1 次 · 预计省 30 分钟')
  const cross = runPositions(
    rows.map((r) => (r.id === 'c' ? { ...r, machine: '新01' } : r)),
    run,
  )
  expect(cross[0]!.next).toHaveLength(0)
  expect(cross[1]!.next.map((r) => r.id)).toEqual(['a', 'c', 'b'])
})
it('连排只自动读取建议，有节省才出现，展开不保存，点击仅进入试排', async () => {
  vi.useFakeTimers()
  post.mockResolvedValueOnce({
    data: { at: board.at, option: run, checked: 4, partial: false },
  })
  const w = mount(ChangeoverHint, { props: { board, rows, busy: false } })
  expect(w.text()).toBe('')
  await vi.advanceTimersByTimeAsync(181)
  expect(post).toHaveBeenCalledWith(
    '/injection-center/huaxing/changeover-preview',
    expect.objectContaining({ version: 10, catalogVersion: 2 }),
    expect.anything(),
  )
  expect(w.text()).toMatch(/同模连排.*100.8 分钟/)
  expect(w.text()).toContain('1 条完工后移')
  expect(w.find('.ic-run-body').exists()).toBe(false)
  await w.get('.ic-run-summary').trigger('click')
  expect(w.text()).toContain('转模转色 → 续啤')
  await w.get('.ic-btn').trigger('click')
  expect(w.emitted('apply')).toEqual([[run]])
  expect(post).toHaveBeenCalledTimes(1)
  post.mockResolvedValueOnce({
    data: { at: board.at, option: null, checked: 2, partial: false },
  })
  await w.setProps({ moves: [run.move] })
  await vi.advanceTimersByTimeAsync(181)
  expect(w.text()).toBe('')
  w.unmount()
})
it('快速调序取消过期建议，后台失败不打断，厂区授权过期须交给工作台', async () => {
  vi.useFakeTimers()
  let done!: (value: unknown) => void
  post.mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        done = resolve
      }),
  )
  const w = mount(ChangeoverHint, { props: { board, rows, busy: false } })
  await vi.advanceTimersByTimeAsync(181)
  const signal = post.mock.calls[0]![2]!.signal
  await w.setProps({ busy: true })
  expect(signal?.aborted).toBe(true)
  done({ data: { at: board.at, option: run } })
  await vi.advanceTimersByTimeAsync(500)
  expect(w.text()).toBe('')
  post.mockRejectedValueOnce(new Error('network'))
  await w.setProps({ busy: false })
  await vi.advanceTimersByTimeAsync(181)
  expect(w.emitted('failed')).toBeUndefined()
  const error = { isAxiosError: true, response: { status: 403 } }
  post.mockRejectedValueOnce(error)
  await w.setProps({ board: { ...board, version: 11 } })
  await vi.advanceTimersByTimeAsync(181)
  expect(w.emitted('failed')).toEqual([[error]])
  w.unmount()
})
