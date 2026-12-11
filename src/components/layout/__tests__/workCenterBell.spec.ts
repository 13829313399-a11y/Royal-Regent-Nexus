import { DOMWrapper, flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import { afterEach, expect, it, vi } from 'vitest'
import type { AuthMeResponse } from '@/api/auth'
import WorkCenterBell from '@/features/work-center/WorkCenterBell.vue'
import { entry, snap } from '@/features/work-center/__tests__/fixtures'
import { useAuthStore } from '@/stores/auth'
import { useWorkCenterStore } from '@/stores/workCenter'

const api = vi.hoisted(() => ({ snapshot: vi.fn(), preferences: vi.fn(), patch: vi.fn() }))
vi.mock('@/api/workCenter', () => ({ workCenterApi: api }))

let cleanup: (() => void) | undefined
afterEach(() => { cleanup?.(); vi.resetAllMocks(); vi.unstubAllGlobals() })

it('loads the three feeds, previews the active view without marking read and routes a deliberate open to the source', async () => {
  const pinia = createPinia()
  setActivePinia(pinia)
  useAuthStore().$patch({ currentUser: { id: 'bell-tester' } as AuthMeResponse })
  const center = useWorkCenterStore()
  const placeholder = { template: '<div />' }
  const router = createRouter({ history: createMemoryHistory(), routes: [
    { path: '/', component: placeholder },
    { path: '/notifications', name: 'notification-center', component: placeholder },
    { path: '/source', name: 'molding-sample-production-tasks', component: placeholder },
  ] })
  await router.push('/')
  const task = entry('MS-32')
  const activity = {
    ...entry('MS-29'), updated_at: '2026-09-28T01:45:00Z',
    latest_activity: { summary: '张工 更新了生产计划', actor_name: '张工', occurred_at: '2026-09-28T01:45:00Z', kind: 'status' as const },
  }
  const info = { ...entry('notice'), kind: 'info' as const, can_act_now: false }
  api.preferences.mockResolvedValue({ sound_enabled: false, toast_level: 'assigned', version: 1 })
  api.snapshot.mockImplementation(async ({ view }) => {
    const result = snap(view === 'activity' ? [activity] : view === 'info' ? [info] : [task])
    Object.assign(result.summary, { info_unread_total: 1, recent_activity_total: 2 })
    return result
  })
  api.patch.mockResolvedValue(task)
  const wrapper = mount(WorkCenterBell, { attachTo: document.body, global: { plugins: [pinia, router] } })
  cleanup = () => { wrapper.unmount(); center.stop() }
  const body = new DOMWrapper(document.body)
  const panel = () => body.get('.nc-popover')
  const tab = async (value: 'todo' | 'activity' | 'info') => {
    const index = ['todo', 'activity', 'info'].indexOf(value)
    await panel().findAll('[role="tab"]')[index]!.trigger('mousedown', { button: 0 })
    await flushPromises()
    expect(panel().get('[role="tab"][aria-selected="true"]').attributes('aria-controls')).toBe(
      panel().get('[role="tabpanel"][data-state="active"]').attributes('id'),
    )
  }
  await wrapper.get('.nc-bell').trigger('click')
  await vi.waitFor(() => expect(panel().findAll('[role="tab"]').map(node => node.text())).toEqual(['待办 1', '最新进展 2', '知会 1']))
  expect(api.patch).not.toHaveBeenCalled()
  expect(panel().get('a[href="/notifications?view=todo"]').exists()).toBe(true)
  await tab('activity')
  expect(api.snapshot).toHaveBeenCalledWith({ view: 'activity', limit: 10 })
  expect(panel().get('[role="tabpanel"] strong').text()).toBe('审核啤办单 · MS-29')
  expect(panel().get('.nc-row-progress').text()).toBe('张工 更新了生产计划')
  expect(panel().get('.nc-updated').text()).toContain('15 分钟前')
  expect(panel().get('a[href="/notifications?view=activity"]').exists()).toBe(true)
  await tab('info')
  expect(panel().get('a[href="/notifications?view=info"]').exists()).toBe(true)
  expect(panel().text()).toContain('本页已读')
  expect(panel().find('[aria-label="1 小时后提醒"]').exists()).toBe(false)
  await tab('activity')
  await panel().get('[aria-label="在工作台预览"]').trigger('click')
  await flushPromises()
  expect(router.currentRoute.value.query).toEqual({ view: 'activity', entry: activity.id })
  expect(api.patch).not.toHaveBeenCalled()
  await wrapper.get('.nc-bell').trigger('click')
  await vi.waitFor(() => expect(panel().findAll('[role="tab"]')).toHaveLength(3))
  await tab('todo')
  expect(panel().get('[aria-label="1 小时后提醒"]').exists()).toBe(true)
  await panel().get('[data-work-entry="MS-32"]').trigger('click')
  await flushPromises()
  expect(router.currentRoute.value).toMatchObject({ name: 'molding-sample-production-tasks', query: { order_id: task.id } })
  expect(api.patch).toHaveBeenCalledExactlyOnceWith(task.id, { observed_content_version: task.content_version })
})

it('closes the handset drawer with Escape from a focused action and returns focus to the bell', async () => {
  vi.stubGlobal('matchMedia', () => ({ matches: true, addEventListener() {}, removeEventListener() {} }))
  const pinia = createPinia()
  setActivePinia(pinia)
  const router = createRouter({ history: createMemoryHistory(), routes: [
    { path: '/', component: { template: '<div />' } },
    { path: '/notifications', name: 'notification-center', component: { template: '<div />' } },
  ] })
  await router.push('/')
  useAuthStore().$patch({ currentUser: { id: 'mobile-bell-tester' } as AuthMeResponse })
  api.snapshot.mockResolvedValue(snap())
  api.preferences.mockResolvedValue({ sound_enabled: false, toast_level: 'assigned', version: 1 })
  const wrapper = mount(WorkCenterBell, { attachTo: document.body, global: { plugins: [pinia, router] } })
  cleanup = () => { wrapper.unmount(); useWorkCenterStore().stop() }
  const bell = wrapper.get<HTMLElement>('.nc-bell')
  await bell.trigger('click')
  const body = new DOMWrapper(document.body)
  const health = await vi.waitFor(() => body.get<HTMLElement>('.nc-bell-sheet [aria-label^="核验状态与覆盖范围"]'))
  await health.trigger('click')
  await vi.waitFor(() => expect(body.find('.nc-health-card[data-state="open"]').exists()).toBe(true))
  health.element.focus()
  await health.trigger('keydown', { key: 'Escape' })
  await vi.waitFor(() => expect(body.find('.nc-health-card').exists()).toBe(false))
  expect(body.find('.nc-bell-sheet[data-state="open"]').exists()).toBe(true)
  const close = await vi.waitFor(() => body.get<HTMLElement>('.nc-bell-sheet [aria-label="关闭通知面板"]'))
  close.element.focus()
  await close.trigger('keydown', { key: 'Escape' })
  await vi.waitFor(() => expect(body.find('.nc-bell-sheet').exists()).toBe(false))
  expect(document.activeElement).toBe(bell.element)
})
