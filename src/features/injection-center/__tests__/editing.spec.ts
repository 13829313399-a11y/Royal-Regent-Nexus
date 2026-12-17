import { flushPromises, mount } from '@vue/test-utils'
import { defineComponent, nextTick, shallowRef } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import { expect, it, vi } from 'vitest'
import Workspace from '../Workspace.vue'
import { http } from '@/lib/http'

vi.mock('@/lib/http', () => ({ http: { get: vi.fn(), post: vi.fn() }, getApiErrorMessage: String }))
// jsdom has no row geometry. Render a small fixed viewport, keeping the real table,
// keyboard, filters, versioned draft and input components.
vi.mock('@tanstack/vue-virtual', () => ({
  defaultRangeExtractor: () => [],
  useVirtualizer: () =>
    shallowRef({
      getTotalSize: () => 380,
      getVirtualItems: () =>
        Array.from({ length: 10 }, (_, index) => ({ index, start: 40 + index * 38 })),
      scrollToIndex: () => {},
    }),
}))

it('连续报产按已确认行序定位，即使本批试算消除了交期风险', async () => {
  const day = '2026-11-24'
  const rows = ['A', 'B', 'C'].map((id, rank) => ({
    id,
    rank,
    name: id,
    bill: id,
    tool: id,
    mold: id,
    machine: '01',
    status: '已排',
    qty: 500,
    done: 0,
    left: 500,
    slot: { change: '续啤', late: 1, reasons: [], issues: [], level: '可接' },
  }))
  vi.mocked(http.get).mockResolvedValue({
    data: {
      rows,
      shots: [],
      machines: [{ id: '01' }],
      labels: { day: '白班' },
      shift: { day, shift: '白班' },
      actor: 'tester',
      version: 1,
      at: day + 'T08:00:00',
      factory: 'huaxing',
      tools: {},
    },
  })
  vi.mocked(http.post).mockResolvedValue({ data: { A: { done: 500, left: 0, slot: null } } })
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/', component: Workspace, props: { factory: 'huaxing' } },
      { path: '/modules/production', component: defineComponent({ template: '<div />' }) },
    ],
  })
  await router.push('/')
  const wrapper = mount(defineComponent({ template: '<router-view />' }), {
    attachTo: document.body,
    global: { plugins: [router] },
  })
  try {
    await flushPromises()
    await wrapper
      .findAll('button')
      .find((b) => b.text() === '产量登记')!
      .trigger('click')
    await wrapper.get('select[aria-label="状态"]').setValue('交期风险')
    await wrapper
      .findAll('[role=columnheader] button')
      .find((b) => b.text() === '白班')!
      .trigger('click')
    await nextTick()
    const sequence = () => wrapper.findAll('[data-line]').map((r) => r.attributes('data-line'))
    const focus = () => document.activeElement?.closest('[data-line]')?.getAttribute('data-line')
    expect(sequence()).toEqual(['A', 'B', 'C'])
    for (const cell of wrapper.findAll('[data-cell]')) cell.element.scrollIntoView = () => {}
    const input = wrapper.get<HTMLInputElement>('[data-line="A"] .ic-qty')
    input.element.focus()
    await input.setValue('500')
    await input.trigger('keydown', { key: 'Enter' })
    await nextTick()
    expect(focus()).toBe('B')
    await vi.waitFor(() => expect(wrapper.text()).toContain('未确认试算'))
    expect(wrapper.get('[data-line="A"]').text()).toContain('待完工')
    expect(sequence()).toEqual(['A', 'B', 'C'])
    expect(focus()).toBe('B')
    expect(vi.mocked(http.post).mock.calls.map((c) => c[0])).toEqual([
      '/injection-center/huaxing/progress-preview',
    ])
  } finally {
    wrapper.unmount()
    vi.clearAllMocks()
  }
})
