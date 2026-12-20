import { mount, flushPromises } from '@vue/test-utils'
import { expect, it, vi, beforeEach } from 'vitest'
import { http } from '@/lib/http'
import { effects, type DeliveryPreview } from '../delivery'
import { type Board, type Line, type Slot } from '../model'
import OrderProgress from '../OrderProgress.vue'
import OrderTrial from '../OrderTrial.vue'

vi.mock('@/lib/http', () => ({ http: { post: vi.fn() }, getApiErrorMessage: String }))
const post = vi.mocked(http.post)
beforeEach(() => {
  post.mockReset()
})
const old: Slot = {
  level: '可接',
  blocked: false,
  late: 4,
  change: '转模',
  setup: 60,
  end: '2026-12-21T10:00',
  stock: '2026-12-24T10:00',
  reasons: [],
  issues: [],
}
function line(id: string, over: Partial<Line> = {}): Line {
  return {
    id,
    owner: 'huaxing',
    machine: '01',
    mold: 'M' + id,
    name: '盖子',
    bill: 'P-001',
    status: '已排',
    sku: 'Q' + id,
    tool: id,
    rank: 1,
    qty: 100,
    done: 0,
    left: 100,
    source: 'test',
    target: 60,
    due: '2026-12-20',
    material: 'PP',
    slot: old,
    ...over,
  }
}
const board = {
  factory: 'huaxing',
  version: 4,
  catalogVersion: 3,
  at: '2026-12-16T08:00',
  rows: [line('a'), line('b', { bill: 'P-002', slot: { ...old, late: 0 } })],
  machines: [{ id: '01' }, { id: '02' }],
  rates: {},
  labels: {},
  daysOff: [],
  shots: [],
  issues: [],
} as unknown as Board
const move = { ids: ['a'], machine: '02', before: '' }
const diff = [
  { id: 'a', old, new: { ...old, machine: '02', late: 0, end: '2026-12-16T10:00' } },
  { id: 'b', old: { ...old, late: 0 }, new: { ...old, late: 0, end: '2026-12-21T19:00' } },
]
const preview: DeliveryPreview = {
  at: board.at,
  checked: 128,
  eligible: 1,
  unknown: 1,
  worst: 4,
  late: 1,
  partial: true,
  recheck: { at: '2026-12-19T08:00', worst: 7, late: 1, unknown: 1 },
  options: [
    {
      type: 'tradeoff',
      move,
      worst: 0,
      late: 0,
      diff,
      recheck: {
        worst: 3,
        late: 1,
        changes: [
          { id: 'a', before: 7, after: 3 },
          { id: 'b', before: 0, after: 1 },
        ],
      },
    },
  ],
}

it('同一明细仅在从现在复算时晚交，也要标出来，双重迟交只算一项', () => {
  const option = preview.options[0]!
  expect(effects(option).losses).toEqual([
    { id: 'b', original: undefined, now: { id: 'b', before: 0, after: 1 } },
  ])
  const later = { ...diff[1]!, new: { ...old, late: 1 } }
  expect(effects({ ...option, diff: [diff[0]!, later] }).losses).toHaveLength(1)
  const scheduled = effects({ ...option, recheck: null })
  expect(scheduled.losses).toHaveLength(0)
  expect(scheduled.pushed.map((d) => d.id)).toEqual(['b'])
})

it('风险订单排在前面，按工模搜索并保留所选明细和返回位置', async () => {
  const copy = {
    ...board,
    rows: [
      board.rows[1]!,
      board.rows[0]!,
      line('a2', { owner: 'huadeng', slot: { ...old, late: 0 } }),
    ],
  }
  const w = mount(OrderProgress, { props: { board: copy, busy: false, visible: true } })
  try {
    expect(w.findAll('tbody')).toHaveLength(3)
    expect(w.get('tbody').text()).toContain('Ma')
    await w.get('input').setValue('Ma')
    await w.findAll('.ic-switch button')[1]!.trigger('click')
    expect(w.findAll('tbody')).toHaveLength(1)
    await w.get('.ic-order-link').trigger('click')
    await w.get('.ic-order-sub button').trigger('click')
    expect(w.emitted('detail')?.[0]).toEqual([board.rows[0]])
    await w.setProps({ visible: false })
    await w.setProps({ visible: true })
    expect(w.get('.ic-order-link').attributes('aria-expanded')).toBe('true')
    await w.get('tbody button.primary').trigger('click')
    expect(w.emitted('trial')).toEqual([[['a'], true]])
  } finally {
    w.unmount()
  }
})

it('比选明示抽查和未知，放入后只重算，能撤销，必须另外保存才进草稿', async () => {
  const action = vi.fn()
  post.mockImplementation(async (url, body) => {
    if (url.endsWith('/delivery-preview')) return { data: preview }
    if ((body as { recommendFor?: string }).recommendFor) return { data: { top: [], options: [] } }
    return { data: { diff, moves: [move], previous: [], next: [], skipped: [] } }
  })
  const w = mount(OrderTrial, {
    props: { board, ids: ['a'], action, busy: false, compareOnOpen: true },
  })
  try {
    await flushPromises()
    expect(w.text()).toContain('抽查了 128 个位置')
    expect(w.text()).toContain('另有 1 条交期未定')
    expect(w.get('.ic-compare-cost').text()).toContain('P-002')
    expect(w.get('.ic-compare-cost').text()).toContain('按期 → 晚 1 天')
    const request = post.mock.calls.find(([url]) => url.endsWith('/delivery-preview'))!
    expect(request[1]).toEqual({ ids: ['a'], version: 4, catalogVersion: 3, moves: [] })
    await w.get('.ic-compare-actions button').trigger('click')
    await flushPromises()
    expect(
      post.mock.calls.some(
        ([url, p]) => url.endsWith('/simulate') && (p as { moves: unknown[] }).moves.length === 1,
      ),
    ).toBe(true)
    expect(action).not.toHaveBeenCalled()
    expect(w.get('footer button.primary').text()).toContain('保存 1 条到草稿')
    await w
      .findAll('button')
      .find((b) => b.text() === '撤销')!
      .trigger('click')
    await flushPromises()
    expect(w.get('footer button.primary').attributes()).toHaveProperty('disabled')
    expect(action).not.toHaveBeenCalled()
  } finally {
    w.unmount()
  }
})

it('过期时中止比选，晚返回的响应不会替换原试排或启用保存', async () => {
  let resolve!: () => void
  let signal: AbortSignal | undefined
  post.mockImplementation((url, _body, config) => {
    if (!url.endsWith('/delivery-preview'))
      return Promise.resolve({ data: { top: [], options: [] } })
    signal = config?.signal as AbortSignal
    return new Promise<{ data: DeliveryPreview }>((r) => {
      resolve = () => r({ data: preview })
    })
  })
  const action = vi.fn()
  const w = mount(OrderTrial, {
    props: { board, ids: ['a'], action, busy: false, compareOnOpen: true },
  })
  try {
    await flushPromises()
    expect(w.find('.ic-compare').exists()).toBe(true)
    await w.setProps({ stale: true })
    expect(signal?.aborted).toBe(true)
    resolve()
    await flushPromises()
    expect(w.text()).toContain('请关闭试排并刷新核对')
    expect(w.find('.ic-compare').exists()).toBe(false)
    expect(action).not.toHaveBeenCalled()
  } finally {
    w.unmount()
  }
})
