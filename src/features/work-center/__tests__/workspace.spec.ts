import { DOMWrapper, flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { createMemoryHistory, createRouter, type LocationQueryRaw } from 'vue-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { AuthMeResponse } from '@/api/auth'
import { useAuthStore } from '@/stores/auth'
import { useWorkCenterStore } from '@/stores/workCenter'
import { Select } from '@/components/ui'
import Workspace from '@/views/NotificationCenterView.vue'
import WorkSnoozePopover from '../WorkSnoozePopover.vue'
import { entry, snap } from './fixtures'

const api = vi.hoisted(() => ({ snapshot: vi.fn(), entry: vi.fn(), patch: vi.fn(), batch: vi.fn(), events: vi.fn(), preferences: vi.fn() }))
vi.mock('@/api/workCenter', () => ({ workCenterApi: api }))

function deferred<T>() {
  let resolve!: (value: T) => void, reject!: (reason: Error) => void
  const promise = new Promise<T>((yes, no) => { resolve = yes; reject = no })
  return { promise, resolve, reject }
}

let wrapper: VueWrapper
let pinia: ReturnType<typeof createPinia>
let center: ReturnType<typeof useWorkCenterStore>
beforeEach(() => {
  pinia = createPinia()
  setActivePinia(pinia)
  useAuthStore().$patch({ currentUser: { id: 'test-viewer' } as AuthMeResponse })
  center = useWorkCenterStore()
  vi.resetAllMocks()
  vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} })
  vi.stubGlobal('matchMedia', () => ({ matches: false, addEventListener() {}, removeEventListener() {} }))
  api.snapshot.mockImplementation(async () => snap([entry('A'), entry('B'), entry('C')]))
  api.entry.mockImplementation(async (id: string) => entry(id))
  api.events.mockResolvedValue({ items: [], next_cursor: null })
  api.preferences.mockResolvedValue({ sound_enabled: false, toast_level: 'assigned', version: 0 })
  api.patch.mockImplementation(async (id: string) => entry(id))
})
afterEach(() => {
  wrapper?.unmount()
  document.body.replaceChildren()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})
async function workspace(query: LocationQueryRaw = {}) {
  const router = createRouter({ history: createMemoryHistory(), routes: [
    { path: '/notifications', name: 'notification-center', component: Workspace },
    { path: '/source', name: 'molding-sample-production-tasks', component: { template: '<div />' } },
  ] })
  await router.push({ name: 'notification-center', query })
  wrapper = mount(Workspace, { attachTo: document.body, global: { plugins: [pinia, router] } })
  await flushPromises()
  return router
}
function button(label: string, scope: VueWrapper | DOMWrapper<Element> = wrapper) {
  const match = scope.findAll('button').find(node => node.text().trim() === label)
  if (!match) throw new Error('Missing button ' + label)
  return match
}

describe('work center route and selection', () => {
  it('previews the first desktop row without acknowledging it until the viewer selects it', async () => {
    const router = await workspace()
    expect(wrapper.get('.nc-focus h2').text()).toContain('审核啤办单 · A')
    expect(wrapper.get('[data-work-entry="A"] .nc-unread').exists()).toBe(true)
    expect(button('标为已读', wrapper.get('.nc-focus')).exists()).toBe(true)
    expect(router.currentRoute.value.query.entry).toBeUndefined()
    expect(api.patch).not.toHaveBeenCalled()
    const item = entry('A')
    api.patch.mockResolvedValueOnce({ ...item, personal: { ...item.personal, read_state: 'read' } })
    await wrapper.get('[data-work-entry="A"]').trigger('click')
    await flushPromises()
    expect(router.currentRoute.value.query.entry).toBe('A')
    expect(api.patch).toHaveBeenCalledExactlyOnceWith('A', { observed_content_version: item.content_version })
    expect(wrapper.find('[data-work-entry="A"] .nc-unread').exists()).toBe(false)
  })
  it('restores keyboard focus in the preview after explicit mark-read', async () => {
    await workspace()
    const detail = wrapper.get('.nc-focus')
    const mark = button('标为已读', detail)
    const item = entry('A')
    api.patch.mockResolvedValueOnce({ ...item, personal: { ...item.personal, read_state: 'read' } })
    mark.element.focus()
    await mark.trigger('click')
    await flushPromises()
    expect(document.activeElement).toBe(detail.get('h2').element)
  })
  it('drops an expired pagination cursor from the URL without losing the requested sort', async () => {
    api.snapshot.mockRejectedValueOnce({ response: { status: 409 } })
    const router = await workspace({ view: 'waiting', sort: 'oldest', cursor: 'expired' })
    expect(router.currentRoute.value.query).toEqual({ view: 'waiting', sort: 'oldest' })
    const requests = api.snapshot.mock.calls.map(([query]) => query)
    expect(requests.filter(query => query.cursor === 'expired')).toHaveLength(1)
    expect(requests).toContainEqual(expect.objectContaining({ view: 'waiting', sort: 'oldest', cursor: undefined }))
    expect(center.selected?.id).toBe('A')
  })
  it('keeps the current activity preview and groups during a background reorder', async () => {
    const a = { ...entry('A'), updated_at: '2026-09-27T20:00:00Z' }
    const b = { ...entry('B'), updated_at: '2026-09-27T12:00:00Z' }
    api.snapshot.mockResolvedValue(snap([a, b]))
    await workspace({ view: 'activity' })
    expect(center.selected?.id).toBe('A')
    api.snapshot.mockImplementation(async () => snap([{ ...b, updated_at: '2026-09-28T02:00:00Z' }, a]))
    await center.refresh(true)
    await flushPromises()
    expect(wrapper.findAll('[data-work-entry]').map(row => row.attributes('data-work-entry'))).toEqual(['A', 'B'])
    expect(center.selected?.id).toBe('A')
    expect(api.patch).not.toHaveBeenCalled()
    await button('有新事项到达 · 点击刷新').trigger('click')
    await flushPromises()
    expect(center.selected?.id).toBe('B')
  })
  it('uses real counts, switches views with metrics and persists sorting in the URL', async () => {
    const data = snap([entry('A')])
    Object.assign(data.summary, { recent_activity_total: 3, waiting_total: 2, info_total: 4, info_unread_total: 2, history_recent_total: 5 })
    api.snapshot.mockResolvedValue(data)
    const router = await workspace()
    expect(wrapper.findAll('[role="tab"] .nc-tab-count').map(el => el.text())).toEqual(['1', '3', '2', '4', '5'])
    const activity = wrapper.findAll('[role="tab"]').find(el => el.text().includes('最新进展'))!
    await activity.trigger('mousedown', { button: 0, ctrlKey: false })
    await flushPromises()
    expect(router.currentRoute.value.query.view).toBe('activity')
    expect(wrapper.get('.nc-group-heading').text()).toBe('今天')
    expect(wrapper.get('[aria-label="排序"]').text()).toContain('最新变动优先')
    const info = wrapper.findAll('.nc-metric').find(el => el.text().includes('未读知会'))!
    await info.trigger('click')
    await flushPromises()
    expect(router.currentRoute.value.query).toEqual({ view: 'info', unread: '1' })
    const waiting = wrapper.findAll('.nc-metric').find(el => el.text().includes('我在等待'))!
    await waiting.trigger('click')
    await flushPromises()
    expect(router.currentRoute.value.query).toEqual({ view: 'waiting' })
    const sort = wrapper.findAllComponents(Select).find(component => component.find('[aria-label="排序"]').exists())!
    sort.vm.$emit('update:modelValue', 'oldest')
    await flushPromises()
    expect(router.currentRoute.value.query.sort).toBe('oldest')
    expect(api.snapshot).toHaveBeenCalledWith(expect.objectContaining({ view: 'waiting', sort: 'oldest' }), expect.any(AbortSignal))
  })
  it('opens a narrow drawer only from a row and restores focus to that row', async () => {
    vi.stubGlobal('matchMedia', () => ({ matches: true, addEventListener() {}, removeEventListener() {} }))
    const router = await workspace()
    expect(document.querySelector('[role="dialog"]')).toBeNull()
    expect(api.entry).not.toHaveBeenCalled()
    const row = wrapper.get<HTMLElement>('[data-work-entry="B"]')
    row.element.focus()
    await row.trigger('click')
    await vi.waitFor(() => expect(document.querySelector('[role="dialog"] .nc-detail')).not.toBeNull())
    expect(router.currentRoute.value.query.entry).toBe('B')
    expect(api.patch).toHaveBeenCalledExactlyOnceWith('B', { observed_content_version: 1 })
    const close = document.querySelector<HTMLButtonElement>('[role="dialog"] [aria-label="关闭预览"]')!
    close.click()
    await vi.waitFor(() => expect(document.activeElement).toBe(row.element))
    expect(router.currentRoute.value.query.entry).toBeUndefined()
    expect(document.querySelector('[role="dialog"]')).toBeNull()
  })
  it('supports list movement, reading, snoozing, escape and opening a source by keyboard', async () => {
    vi.stubGlobal('matchMedia', () => ({ matches: false, addEventListener() {}, removeEventListener() {} }))
    const router = await workspace()
    const key = (id: string, value: string) => wrapper.get(`[data-work-entry="${id}"]`).trigger('keydown', { key: value })
    await key('A', 'j')
    await flushPromises()
    expect(center.selected?.id).toBe('B')
    await key('B', 'k')
    await flushPromises()
    expect(center.selected?.id).toBe('A')
    await key('A', 'm')
    await flushPromises()
    expect(api.patch).toHaveBeenLastCalledWith('A', { observed_content_version: 1 })
    await key('A', 's')
    const popover = await vi.waitFor(() => new DOMWrapper(document.body).get('.nc-snooze'))
    await popover.trigger('keydown', { key: 'Escape' })
    await vi.waitFor(() => expect(document.querySelector('.nc-snooze')).toBeNull())
    await key('A', 'Escape')
    await flushPromises()
    expect(center.selected).toBeNull()
    await wrapper.get('[data-work-entry="A"]').trigger('click')
    await flushPromises()
    await key('A', 'Enter')
    await flushPromises()
    expect(router.currentRoute.value.name).toBe('molding-sample-production-tasks')
  })
  it('switches the detail layout on the CSS media boundary without a window resize', async () => {
    const desktopBoundary = Object.assign(new EventTarget(), { matches: false })
    vi.stubGlobal('matchMedia', (query: string) => query === '(width < 1024px)'
      ? desktopBoundary : Object.assign(new EventTarget(), { matches: false }))
    await workspace()
    expect(wrapper.find('.nc-focus').exists()).toBe(true)
    desktopBoundary.dispatchEvent(Object.assign(new Event('change'), { matches: true }))
    await flushPromises()
    expect(wrapper.find('.nc-focus').exists()).toBe(false)
    desktopBoundary.dispatchEvent(Object.assign(new Event('change'), { matches: false }))
    await flushPromises()
    expect(wrapper.find('.nc-focus').exists()).toBe(true)
  })
  it.each(['manual', 'background'])('opens only the current deep link after %s recovery', async (mode) => {
    api.snapshot.mockRejectedValueOnce(new Error('暂时无法同步'))
    const router = await workspace({ entry: 'A', module: 'molding' })
    expect(api.entry).not.toHaveBeenCalled()
    await router.replace({ query: { ...router.currentRoute.value.query, entry: 'B' } })
    if (mode === 'manual') await button('重新同步').trigger('click')
    else await center.refresh(true)
    await flushPromises()
    expect(api.entry.mock.calls).toEqual([['B']])
    expect(center.selected?.id).toBe('B')
    await center.refresh()
    await flushPromises()
    expect(api.entry).toHaveBeenCalledOnce()
  })
  it('clears detail loading on failure even if an unrelated URL parameter changes', async () => {
    const read = deferred<ReturnType<typeof entry>>()
    api.entry.mockReturnValueOnce(read.promise)
    const router = await workspace({ entry: 'A' })
    expect(wrapper.get('.nc-focus').text()).toContain('正在读取事项')
    await router.replace({ query: { entry: 'A', from: 'bell' } })
    read.reject(new Error('详情暂时不可用'))
    await flushPromises()
    expect(wrapper.get('.nc-focus').text()).toContain('详情暂时不可用')
    expect(api.entry).toHaveBeenCalledOnce()
    await wrapper.get('[data-work-entry="A"]').trigger('click')
    await flushPromises()
    expect(center.selected?.id).toBe('A')
  })
  it('keeps the newer detail loading when an earlier request completes', async () => {
    const first = deferred<ReturnType<typeof entry>>(), second = deferred<ReturnType<typeof entry>>()
    api.entry.mockReturnValueOnce(first.promise).mockReturnValueOnce(second.promise)
    const router = await workspace({ entry: 'A' })
    await router.replace({ query: { entry: 'B' } })
    first.resolve(entry('A'))
    await flushPromises()
    expect(wrapper.get('.nc-focus').text()).toContain('正在读取事项')
    second.resolve(entry('B'))
    await flushPromises()
    expect(center.selected?.id).toBe('B')
  })
  it('restores the URL filters and detail only when permission returns', async () => {
    await workspace({ module: 'molding', entry: 'A' })
    center.accessDenied({ response: { status: 403 } })
    await flushPromises()
    expect(center.selected).toBeNull()
    await center.refresh(true)
    await flushPromises()
    expect(center.query.module).toBe('molding')
    expect(center.selected?.id).toBe('A')
    expect(api.entry.mock.calls).toEqual([['A'], ['A']])
  })
  it('scopes shortcuts to workspace focus and serializes repeated pin keys', async () => {
    await workspace({ entry: 'A' })
    const outside = document.body.appendChild(document.createElement('a'))
    outside.href = '#shell'
    outside.focus()
    expect(outside.dispatchEvent(new KeyboardEvent('keydown', { key: '/', bubbles: true, cancelable: true }))).toBe(true)
    expect(document.activeElement).toBe(outside)
    const row = wrapper.get('[data-work-entry="A"]')
    await row.trigger('keydown', { key: '/' })
    const search = wrapper.get('[data-work-search]')
    expect(document.activeElement).toBe(search.element)
    const write = deferred<ReturnType<typeof entry>>()
    api.patch.mockClear().mockReturnValueOnce(write.promise)
    await search.trigger('keydown', { key: 'p' })
    expect(api.patch).not.toHaveBeenCalled()
    await row.trigger('keydown', { key: 'p' })
    await row.trigger('keydown', { key: 'p', repeat: true })
    expect(api.patch.mock.calls).toEqual([['A', { pinned: true, state_version: 0 }]])
    write.resolve(entry('A'))
    await flushPromises()
  })
  it.each(['unchanged', 'cancel', 'reselect', 'filter'])('preserves the %s selection after a partial batch failure', async (change) => {
    const router = await workspace()
    const check = (id: string) => wrapper.get('[aria-label="勾选 ' + id + '"]').trigger('click')
    await check('A')
    await check('B')
    const write = deferred<{ results: { id: string; status: string; message?: string }[] }>()
    api.batch.mockReturnValueOnce(write.promise)
    await button('标为已读', wrapper.get('.nc-batch')).trigger('click')
    if (change === 'cancel' || change === 'reselect') await button('取消').trigger('click')
    if (change === 'filter') await router.replace({ query: { module: 'molding' } })
    if (change === 'reselect' || change === 'filter') await check('C')
    write.resolve({ results: [{ id: 'A', status: 'error', message: '版本已变化' }, { id: 'B', status: 'ok' }] })
    await flushPromises()
    const selected = wrapper.findAll('.nc-row [role="checkbox"][aria-checked="true"]').map(el => el.attributes('aria-label'))
    expect(selected).toEqual(change === 'unchanged' ? ['勾选 A'] : change === 'cancel' ? [] : ['勾选 C'])
    expect(center.feedback).toContain('版本已变化')
  })
})

describe('snooze at submission', () => {
  it('schedules batch reminders from the time of the click', async () => {
    let elapsed = 0
    vi.spyOn(performance, 'now').mockImplementation(() => elapsed)
    await workspace()
    elapsed += 15 * 60_000
    api.batch.mockResolvedValue({ results: [] })
    await wrapper.get('[aria-label="勾选 A"]').trigger('click')
    await button('稍后 1 小时').trigger('click')
    expect(api.batch).toHaveBeenCalledWith([{ id: 'A', state_version: 0, snoozed_until: '2026-09-28T03:15:00.000Z' }])
    await flushPromises()
  })
  it('uses elapsed server time for one hour and rejects a custom time that expired while open', async () => {
    let elapsed = 0
    vi.spyOn(performance, 'now').mockImplementation(() => elapsed)
    await center.refresh()
    elapsed += 10 * 60_000
    const data = center.snapshot!
    wrapper = mount(WorkSnoozePopover, { attachTo: document.body, props: { entry: entry(), serverTime: data.context.server_time },
      global: { plugins: [pinia] } })
    await wrapper.get('[data-snooze-entry]').trigger('click')
    const page = new DOMWrapper(document.body)
    const menu = await vi.waitFor(() => page.get('.nc-snooze'))
    await vi.waitFor(() => expect(menu.element.parentElement?.style.transform).toMatch(/^translate\([^%]+px, [^%]+px\)$/))
    await button('自定义上海时间', menu).trigger('click')
    await menu.get('input[type="datetime-local"]').setValue('2026-09-28T10:11')
    expect(button('确定', menu).attributes('disabled')).toBeUndefined()
    elapsed += 2 * 60_000
    await button('确定', menu).trigger('click')
    expect(api.patch).not.toHaveBeenCalled()
    expect(button('确定', menu).attributes('disabled')).toBeDefined()
    const hour = menu.findAll('button').find(el => el.text().includes('1 小时后'))!
    await hour.trigger('click')
    await flushPromises()
    expect(api.patch).toHaveBeenCalledWith('first', { state_version: 0, snoozed_until: '2026-09-28T03:12:00.000Z' })
  })
})
