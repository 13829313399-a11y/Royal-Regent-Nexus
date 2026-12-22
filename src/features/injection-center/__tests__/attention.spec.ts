import { flushPromises, mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import { http } from '@/lib/http'
import { type Board, type Line } from '../model'
import { deliveryWindow, deskCounts, diagnosis, tightest } from '../attention'
import { orders } from '../workflow'
import DeskTasks from '../DeskTasks.vue'
import OrderProgress from '../OrderProgress.vue'
import ToolPriority from '../ToolPriority.vue'

vi.mock('@/lib/http', () => ({ http: { post: vi.fn() }, getApiErrorMessage: String }))
const timed = (id: string, clock: string, extra: Partial<Line> = {}): Line => ({
  id,
  machine: '旧13',
  owner: 'huaxing',
  status: '已排',
  bill: 'HX-1',
  mold: 'M' + id,
  tool: 'T1',
  sku: id,
  name: '车轮',
  rank: 1,
  qty: 20,
  left: 20,
  done: 0,
  target: 300,
  source: 'test',
  due: '2026-12-31',
  material: 'PC',
  slot: {
    stock: '2026-12-31T' + clock,
    level: '可接',
    setup: 0,
    change: '续啤',
    reasons: [],
    issues: [],
    late: 0,
    blocked: false,
  },
  ...extra,
})
const board = {
  factory: 'huaxing',
  actor: 'u',
  version: 12,
  catalogVersion: 2,
  at: '2026-12-25T10:00',
  rows: [timed('a', '19:30'), timed('b', '23:50:48', { machine: '新5' })],
  materialChecks: [{ machine: '旧23', resin: 'PC', note: '不能啤PC' }],
  sharedTools: [{ tool: 'T1', first: 'a', second: 'b', reserved: false }],
} as unknown as Board

it('交期当天按上海墙上时间算到次日零点，检查整条队列并向下取整', () => {
  const sixth = timed('6', '23:50:48')
  expect(
    tightest([...Array.from({ length: 5 }, (_, i) => timed(String(i), '20:00')), sixth]),
  ).toMatchObject({ row: sixth, critical: true, label: '余9分' })
  expect(deliveryWindow(timed('1', '19:59:59'))).toBeUndefined()
  expect(deliveryWindow(timed('2', '20:00'))).toMatchObject({ critical: false, label: '余4小时' })
  expect(deliveryWindow(timed('3', '23:00'))?.critical).toBe(true)
  expect(deliveryWindow(timed('4', '23:59:59'))?.label).toBe('不足1分钟')
  for (const change of [
    { status: '外发' },
    { status: '暂停' },
    { left: 0 },
    { detached: '旧1' },
    { inventoryReview: true, slot: undefined },
    { slot: { ...sixth.slot!, blocked: true } },
    { slot: { ...sixth.slot!, late: 1 } },
  ]) {
    expect(deliveryWindow({ ...sixth, ...change })).toBeUndefined()
  }
})
it('同厂同单仅算一单，来源不同各算一单，未排、暂停和缺资料不承诺齐套', () => {
  const rows = [
    ...board.rows,
    timed('c', '21:20'),
    timed('d', '22:10', { owner: 'huadeng' }),
    timed('e', '22:10', { status: '暂停' }),
    timed('f', '22:10', { status: '待排', machine: '', slot: undefined }),
    timed('g', '22:10', { missingMaster: true }),
  ]
  expect(deskCounts({ ...board, rows })).toEqual({ near: 2, waiting: 1 })
  const g = orders(rows)[0]!
  expect(g.unknown).toBe(3)
  expect(g.lastPart).toBeUndefined()
  expect(diagnosis(g).blockers.map((b) => b.reason)).toEqual(['暂停', '待排机', '工模资料待补'])
})
it('搜索单号直达整单且可从齐套阻塞点回查具体明细', async () => {
  const paused = timed('p', '20:30', { status: '暂停' })
  const w = mount(OrderProgress, {
    props: {
      board: { ...board, rows: [...board.rows, paused] },
      busy: false,
      visible: true,
      initialQuery: 'HX-1',
    },
  })
  expect(w.get('.ic-kit').text()).toContain('齐套待核')
  expect(w.get('.ic-kit').text()).not.toContain('最后入库')
  await w.get('.ic-kit button').trigger('click')
  expect(w.emitted('detail')?.[0]).toEqual([paused])
  w.unmount()
})
it('今日待处理从同一处进入余量、共模和对应机台核对', async () => {
  const w = mount(DeskTasks, { props: { board, busy: false, issues: [] } })
  await w.get('.ic-task-agenda').trigger('click')
  expect(w.emitted('agenda')).toHaveLength(1)
  await w.setProps({ expanded: true })
  for (const button of w.findAll('button')) await button.trigger('click')
  expect(w.emitted('near')).toHaveLength(1)
  expect(w.emitted('tools')).toHaveLength(1)
  expect(w.emitted('machine')).toEqual([['旧23']])
  w.unmount()
})
it('比选只读，保存要提交本人的对应比选凭据，过期、待确认产量均不能采用', async () => {
  const action = vi.fn()
  const preview = {
    ...board.sharedTools![0],
    at: board.at,
    token: 'proof',
    stress: { before: 6, after: 0, changed: [] },
  }
  vi.mocked(http.post).mockResolvedValueOnce({ data: preview })
  const w = mount(ToolPriority, {
    props: { board, busy: false, pending: true, stale: false, action },
  })
  await flushPromises()
  expect(http.post).toHaveBeenCalledWith(
    '/injection-center/huaxing/tool-preview',
    { actor: 'u', tool: 'T1', version: 12, catalogVersion: 2 },
    expect.anything(),
  )
  expect(w.text()).toContain('模拟')
  expect(w.text()).toContain('6 单 → 0 单')
  expect(w.get('button.primary').attributes('disabled')).toBeDefined()
  expect(action).not.toHaveBeenCalled()
  await w.setProps({ pending: false })
  await w.get('button.primary').trigger('click')
  expect(action).toHaveBeenCalledWith('tool-priority', { actor: 'u', tool: 'T1', token: 'proof' })
  await w.setProps({ stale: true })
  expect(w.find('button.primary').exists()).toBe(false)
  w.unmount()
})
it('换模具后丢弃先前慢请求的比选结果', async () => {
  const pairs = [...board.sharedTools!, { tool: 'T2', first: 'a', second: 'b', reserved: false }]
  let old!: () => void
  vi.mocked(http.post)
    .mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          old = () => resolve({ data: { ...pairs[0], token: 'old' } })
        }),
    )
    .mockResolvedValueOnce({ data: { ...pairs[1], reason: '上模待核' } })
  const w = mount(ToolPriority, {
    props: {
      board: { ...board, sharedTools: pairs },
      busy: false,
      pending: false,
      stale: false,
      action: vi.fn(),
    },
  })
  await w.get('select').setValue('T2')
  await flushPromises()
  old()
  await flushPromises()
  expect(w.text()).toContain('上模待核')
  expect(w.find('button.primary').exists()).toBe(false)
  vi.mocked(http.post).mockResolvedValueOnce({ data: { ...pairs[1], reason: '已锁定' } })
  await w.setProps({ board: { ...board, sharedTools: pairs, version: 13 } })
  await flushPromises()
  expect(w.get('select').element.value).toBe('T2')
  expect(w.text()).toContain('已锁定')
  await w.setProps({ board: { ...board, version: 14 } })
  await flushPromises()
  expect(w.get('select').element.value).toBe('')
  expect(w.text()).toContain('请重新选择')
  w.unmount()
})
