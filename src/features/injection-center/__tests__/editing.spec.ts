import { flushPromises, mount } from '@vue/test-utils'
import { defineComponent, nextTick, shallowRef } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import { expect, it, vi } from 'vitest'
import Workspace from '../Workspace.vue'
import Operations from '../Operations.vue'
import type { Board } from '../model'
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

it('跨厂移交前核对旧发布欠数，取消不撤下，确认后整副实物一起释放', async () => {
  const action = vi.fn().mockResolvedValue(true)
  const rows = ['A', 'B'].map((id) => ({
    id,
    bill: id,
    mold: 'MX',
    tool: 'MX',
    machine: '01',
    owner: 'huaxing',
    qty: 200,
    done: 200,
    left: 0,
    status: '已完工',
  }))
  const board = {
    version: 4,
    daysOff: [],
    rates: {},
    shipments: [],
    labels: {},
    issues: [],
    factory: 'huaxing',
    shots: [],
    rows,
    tools: { MX: { mold: 'MX' } },
    machines: [{ id: '01' }],
    published: [{ ...rows[0], qty: 300 }, rows[1]],
  } as unknown as Board
  const ask = vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValueOnce(true)
  const wrapper = mount(Operations, {
    props: { board, action, mode: '基础资料', factory: 'huaxing', busy: false },
  })
  try {
    const button = (text: string) => wrapper.findAll('button').find((b) => b.text() === text)
    await button('实物模具')!.trigger('click')
    await wrapper.get('aside button:nth-child(2)').trigger('click')
    expect(wrapper.get('[role=alert]').text()).toContain('A 仍欠 100 啤')
    await button('归档并释放排期占用')!.trigger('click')
    expect(ask).toHaveBeenCalledWith(expect.stringContaining('从现场撤下'))
    expect(action).not.toHaveBeenCalled()
    await button('归档并释放排期占用')!.trigger('click')
    expect(action).toHaveBeenCalledWith('archive', { ids: ['A', 'B'], tool: 'MX' })
    await wrapper.setProps({ board: { ...board, mounted: { '01': { tool: 'MX' } } } })
    await wrapper.get('aside button:nth-child(2)').trigger('click')
    expect(button('归档并释放排期占用')).toBeUndefined()
  } finally {
    ask.mockRestore()
    wrapper.unmount()
  }
})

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
      .find((b) => b.text() === '白班实际产量')!
      .trigger('click')
    await nextTick()
    const sequence = () => wrapper.findAll('[data-line]').map((r) => r.attributes('data-line'))
    const focus = () => document.activeElement?.closest('[data-line]')?.getAttribute('data-line')
    expect(sequence()).toEqual(['A', 'B', 'C'])
    for (const cell of wrapper.findAll('[data-cell]')) cell.element.scrollIntoView = () => {}
    const input = wrapper.get<HTMLInputElement>('[data-line="A"] .ic-qty')
    input.element.focus()
    await input.trigger('paste', { clipboardData: { getData: () => '200\n6,0' } })
    expect(wrapper.text()).toContain('整批未写入')
    expect(vi.mocked(http.post)).not.toHaveBeenCalled()
    await input.setValue('5O0')
    await input.trigger('blur')
    expect(input.attributes('aria-invalid')).toBe('true')
    expect(input.element.value).toBe('5O0')
    expect(wrapper.text()).toContain('格未录入')
    expect(vi.mocked(http.post)).not.toHaveBeenCalled()
    await input.setValue('5,00')
    await input.trigger('blur')
    expect(input.attributes('aria-invalid')).toBe('true')
    expect(vi.mocked(http.post)).not.toHaveBeenCalled()
    await input.setValue('500')
    await input.trigger('keydown', { key: 'Enter' })
    await nextTick()
    expect(focus()).toBe('B')
    expect(wrapper.text()).not.toContain('整批未写入')
    await vi.waitFor(() => expect(wrapper.text()).toContain('未确认试算'))
    expect(wrapper.get('[data-line="A"]').text()).toContain('确认后完工')
    expect(sequence()).toEqual(['A', 'B', 'C'])
    expect(focus()).toBe('B')
    expect(vi.mocked(http.post).mock.calls[0]?.[1]).toMatchObject({
      entries: [{ id: 'A', shift: '白班', qty: 500, mode: 'total' }],
    })
    expect(vi.mocked(http.post).mock.calls.map((c) => c[0])).toEqual([
      '/injection-center/huaxing/progress-preview',
    ])
  } finally {
    wrapper.unmount()
    vi.clearAllMocks()
  }
})
