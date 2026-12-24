import { flushPromises, mount } from '@vue/test-utils'
import { computed, shallowRef } from 'vue'
import { afterEach, expect, it, vi } from 'vitest'
import PaceList from '../PaceList.vue'
import { paceKey } from '../pace'
import type { Action, Board, Line, PaceReport } from '../model'

const suggestion = {
  machine: '新34',
  after: 'wheel',
  before: '',
  start: '2026-12-22T16:00',
  end: '2026-12-24T02:21',
  stock: '2026-12-27',
  change: '转模',
  setup: 86.4,
  saved: 36,
}
const through = '2026-12-19T20:00:00'
const report: PaceReport = {
  release: 42,
  through,
  lines: {
    cover: {
      suggestion,
      estimate: {
        afterRun: true,
        late: 1,
        standardLate: 0,
        warning: true,
        end: '2026-12-25T18:37',
        stock: '2026-12-28T18:37',
        standardEnd: '2026-12-24T04:54',
        standardStock: '2026-12-27T04:54',
      },
    },
  },
}
const cover = {
  id: 'cover',
  bill: 'P-11',
  name: '电池盖',
  left: 5400,
  qty: 5400,
  target: 4200,
  due: '2026-12-27',
  mold: 'MX-2573',
  machine: '旧07',
  status: '已排',
  rank: 2,
} as Line
const board = {
  version: 49,
  rows: [
    cover,
    { ...cover, id: 'wheel', bill: 'P-12', mold: 'MX-2577', machine: '新34', name: '车轮座' },
  ],
  shift: { day: '2026-12-19', shift: '白班' },
  pace: report,
} as Board
function setup(action: Action = vi.fn()) {
  vi.stubGlobal('matchMedia', () => ({ matches: true }))
  const pace = shallowRef<PaceReport | undefined>(report)
  const wrapper = mount(PaceList, {
    props: { board, visible: true, labels: new Map(), action, busy: false, pending: false },
    global: { provide: { [paceKey as symbol]: computed(() => pace.value) } },
  })
  return { wrapper, pace, action }
}
afterEach(() => vi.unstubAllGlobals())

it('keeps trial and proof read-only and names the exact placement and delivery benefit', async () => {
  const { wrapper: w, action } = setup()
  const item = w.get('.ic-pace-offer')
  expect(item.text()).toMatch(/电池盖.*新34机.*车轮座后.*12-28.*12-27 按期.*其他订单时间不变.*36/s)
  const proof = item.get('button[aria-controls]')
  expect(item.get('[data-adopt]').text()).toBe('采纳到草稿')
  expect(proof.attributes('aria-expanded')).toBe('false')
  await proof.trigger('click')
  expect(proof.attributes('aria-expanded')).toBe('true')
  expect(item.get('.ic-offer-proof').text()).toContain('转模 86.4 分钟')
  expect(w.text()).toContain('采纳只改草稿')
  expect(action).not.toHaveBeenCalled()
  w.unmount()
})

it('submits one offer per click, preserves search, and only shows undo after the server acknowledges it', async () => {
  let done!: (ok: boolean) => void
  const send = vi
    .fn()
    .mockImplementationOnce(
      () =>
        new Promise<boolean>((r) => {
          done = r
        }),
    )
    .mockResolvedValue(false)
  const { wrapper: w, pace } = setup(send)
  await w.get('input').setValue('电池盖')
  const adopt = w.get('[data-adopt]')
  await Promise.all([adopt.trigger('click'), adopt.trigger('click')])
  expect(send).toHaveBeenCalledExactlyOnceWith('pace-adopt', { id: 'cover', through, suggestion })
  expect(adopt.attributes('disabled')).toBeDefined()
  expect(w.find('.ic-pace-saved').exists()).toBe(false)
  pace.value = {
    release: 42,
    through,
    lines: {},
    adopted: { id: 'cover', from: '旧07', machine: '新34', stock: suggestion.stock },
  }
  await w.setProps({ board: { ...board, version: 50, pace: pace.value } })
  done(true)
  await flushPromises()
  expect(w.get('input').element.value).toBe('电池盖')
  expect(w.text()).not.toContain('没有匹配的任务')
  expect(w.get('.ic-pace-saved').text()).toMatch(/预警已解除.*未发布/)
  expect(w.get('.ic-pace-saved').text()).toContain('P-11')
  const updated = { ...cover, machine: '新34', slot: { late: 1 } } as Line
  await w.setProps({ board: { ...board, version: 50, rows: [updated], pace: pace.value } })
  expect(w.get('.ic-pace-saved').text()).toMatch(/当前草稿预计晚 1 天/)
  expect(w.text()).not.toContain('预警已解除')
  await w.get('.ic-pace-saved button').trigger('click')
  expect(send).toHaveBeenLastCalledWith('pace-undo', { id: 'cover', through })
  expect(w.text()).not.toContain('已撤销调机')
  w.unmount()
})

it('withdraws the action for unconfirmed quantities, busy saves and stale revisions', async () => {
  const { wrapper: w, pace, action } = setup()
  await w.setProps({ pending: true })
  expect(w.find('[data-adopt]').exists()).toBe(false)
  expect(w.text()).toContain('未确认的产量')
  await w.setProps({ pending: false, busy: true })
  expect(w.get('[data-adopt]').attributes('disabled')).toBeDefined()
  pace.value = undefined
  await w.setProps({ busy: false })
  expect(w.find('[data-adopt]').exists()).toBe(false)
  expect(w.find('.ic-pace-saved').exists()).toBe(false)
  await w.get('.ic-empty button').trigger('click')
  expect(w.emitted('refresh')).toHaveLength(1)
  expect(action).not.toHaveBeenCalled()
  w.unmount()
})
