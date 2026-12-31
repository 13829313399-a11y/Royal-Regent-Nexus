import { mount, flushPromises } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import IndonesiaShippingView from '@/views/IndonesiaShippingView.vue'
import { useAppStore } from '@/stores/app'
import { useAuthStore } from '@/stores/auth'
import { guardShippingNavigation } from '@/features/indonesia-shipping/navigationGuard'
import { advanceAuthenticationGeneration, announceSessionBoundary } from '@/lib/authenticationGeneration'
const mocks = vi.hoisted(() => ({ get: vi.fn(), replace: vi.fn(), push: vi.fn() }))
vi.mock('@/lib/http', () => ({ http: { get: mocks.get } }))
vi.mock('vue-router', () => ({ useRouter: () => ({ push: mocks.push, replace: mocks.replace, currentRoute: { value: { query: {} } } }) }))

function setup(factory: 'group' | 'huaxing' | 'huadeng' = 'huaxing') {
  const pinia = createPinia(); setActivePinia(pinia)
  const app = useAppStore(); const auth = useAuthStore()
  app.activeFactoryId = factory; auth.isAuthenticated = true
  return { app, auth, wrapper: mount(IndonesiaShippingView, { attachTo: document.body, global: { plugins: [pinia] } }) }
}
beforeEach(() => { vi.clearAllMocks(); mocks.get.mockResolvedValue({ data: { ready: true } }) })
afterEach(() => { vi.unstubAllGlobals() })

describe('印尼走货独立业务入口', () => {
  it('lets users read the guide by task or in sequence without reloading their workspace', async () => {
    const { wrapper, app } = setup()
    try {
      await flushPromises()
      const frame = wrapper.get('iframe').element
      const trigger = wrapper.get('.shipping-header .shipping-guide-trigger')
      expect(trigger.text()).toContain('使用教程')
      await trigger.trigger('click')
      await flushPromises()
      const dialog = document.querySelector<HTMLElement>('[role="dialog"]')!
      const panel = () => dialog.querySelector('[role="tabpanel"][data-state="active"]')?.textContent
      const tabs = Array.from(dialog.querySelectorAll<HTMLButtonElement>('[role="tab"]'))
      expect(tabs.map(tab => tab.textContent?.trim())).toEqual(['快速上手', '资料排期', '采购跟进', '出库装柜', '核对导出', '常见问题'])
      expect(panel()).toContain('先选厂区')
      tabs[3]!.focus()
      await flushPromises()
      expect(panel()).toContain('拉物料到本走货')
      const next = dialog.querySelector<HTMLButtonElement>('footer button:last-child')!
      next.click()
      await flushPromises()
      expect(panel()).toContain('导出报关明细')
      next.click()
      await flushPromises()
      expect(panel()).toContain('0 票')
      expect(next.textContent).toContain('完成')
      next.click()
      await flushPromises()
      expect(document.querySelector('[role="dialog"]')).toBeNull()
      expect(wrapper.get('iframe').element).toBe(frame)
      expect(app.activeFactoryId).toBe('huaxing')
      expect(mocks.get).toHaveBeenCalledTimes(1)
      expect(mocks.replace).not.toHaveBeenCalled()
    } finally { wrapper.unmount() }
  })
  it.each(['group', 'huadeng'] as const)('offers help even without an active workspace in %s', async factory => {
    mocks.get.mockRejectedValue({ response: { data: { detail: '服务尚未配置' } } })
    const { wrapper } = setup(factory)
    try {
      await flushPromises()
      await wrapper.get('.shipping-header .shipping-guide-trigger').trigger('click')
      await flushPromises()
      expect(document.querySelector('[role="dialog"]')?.textContent).toContain('先选厂区')
      document.querySelector<HTMLButtonElement>('[aria-label="关闭使用教程"]')!.click()
      await flushPromises()
      expect(wrapper.find('iframe').exists()).toBe(false)
      expect(mocks.get).toHaveBeenCalledTimes(factory === 'group' ? 0 : 1)
    } finally { wrapper.unmount() }
  })
  it('opens the workspace and switches factories on HTTP without crypto.randomUUID', async () => {
    vi.stubGlobal('crypto', { getRandomValues: crypto.getRandomValues.bind(crypto) })
    const { wrapper, app } = setup()
    try {
      for (const factory of ['huaxing', 'huadeng'] as const) {
        app.activeFactoryId = factory
        await flushPromises()
        expect(mocks.get).toHaveBeenLastCalledWith(`/indonesia-shipping/${factory}/status`, { timeout: 20000 })
        expect(wrapper.get('iframe').attributes('src')).toBe(`/api/indonesia-shipping/${factory}/app/shipments`)
      }
    } finally {
      wrapper.unmount()
    }
  })
  it('accepts toolbar counts only from the current frame, factory and connection', async () => {
    const { wrapper, app } = setup(); await flushPromises()
    const frame = wrapper.get('iframe').element as HTMLIFrameElement
    const post = vi.spyOn(frame.contentWindow!, 'postMessage')
    await wrapper.get('iframe').trigger('load')
    const connect = post.mock.calls[0][0] as { id: string }
    const send = (data: object, source: MessageEventSource | null = frame.contentWindow, origin = window.location.origin) => window.dispatchEvent(new MessageEvent('message', {
      origin, source, data: { type: 'nexus-shipping-toolbar-state', factory: 'huaxing', id: connect.id, alertsEnabled: true, count: 7, ...data },
    }))
    send({}, null); send({}, frame.contentWindow, 'https://untrusted.example'); send({ factory: 'huadeng' }); send({ id: 'old' })
    await flushPromises(); expect(wrapper.text()).not.toContain('物料提醒')
    send({}); await flushPromises()
    const alertButton = wrapper.findAll('button').find(button => button.text().includes('物料提醒'))!
    expect(alertButton.text()).toContain('7')
    await alertButton.trigger('click')
    expect(post).toHaveBeenLastCalledWith(expect.objectContaining({ action: 'alerts', id: connect.id, factory: 'huaxing' }), window.location.origin)
    send({ alertsEnabled: false }); await flushPromises(); expect(wrapper.text()).not.toContain('物料提醒')
    send({ active: false }); await flushPromises(); expect(wrapper.text()).not.toContain('物料提醒')
    send({}); await flushPromises(); app.activeFactoryId = 'huadeng'; await flushPromises()
    send({}); await flushPromises(); expect(wrapper.text()).not.toContain('物料提醒')
    wrapper.unmount()
  })
  it('returns focus only for a requested menu close from the current connection', async () => {
    const { wrapper } = setup(); await flushPromises()
    const frame = wrapper.get('iframe').element as HTMLIFrameElement
    const post = vi.spyOn(frame.contentWindow!, 'postMessage')
    await wrapper.get('iframe').trigger('load')
    const { id } = post.mock.calls[0][0] as { id: string }
    const state = (extra = {}, origin = window.location.origin) => window.dispatchEvent(new MessageEvent('message', {
      source: frame.contentWindow, origin, data: { type: 'nexus-shipping-toolbar-state', factory: 'huaxing', id, ...extra },
    }))
    state(); await flushPromises()
    const menu = wrapper.get<HTMLButtonElement>('button[aria-label="工作区菜单"]')
    frame.focus()
    state({ returnFocus: 'menu' }); expect(document.activeElement).toBe(frame)
    await menu.trigger('click')
    state({ returnFocus: 'menu', id: 'old' }); state({ returnFocus: 'menu', factory: 'huadeng' })
    state({ returnFocus: 'menu' }, 'https://untrusted.example')
    expect(document.activeElement).toBe(frame)
    state({ returnFocus: 'menu' }); expect(document.activeElement).toBe(menu.element)
    frame.focus(); state({ returnFocus: 'menu' }); expect(document.activeElement).toBe(frame)
    wrapper.unmount()
  })
  it('accepts draft notices only from its own frame and checks before factory context changes', async () => {
    const { wrapper, app } = setup(); await flushPromises()
    const frame = wrapper.get('iframe').element as HTMLIFrameElement
    const send = (source: MessageEventSource | null) => window.dispatchEvent(new MessageEvent('message', { origin: window.location.origin, source, data: { type: 'nexus-shipping-navigation', dirty: true } }))
    send(null)
    expect(guardShippingNavigation({ fullPath: '/other' }, { fullPath: '/shipping' })).toBe(true)
    send(frame.contentWindow)
    const leaving = guardShippingNavigation({ fullPath: '/other' }, { fullPath: '/shipping' })
    await flushPromises()
    const stay = [...document.body.querySelectorAll('button')].find(button => button.textContent?.includes('继续留在工作区'))!
    expect(stay).toBeTruthy(); stay.click()
    expect(await leaving).toBe(false)
    expect(app.activeFactoryId).toBe('huaxing')
    expect(guardShippingNavigation({ fullPath: '/login', name: 'login' }, { fullPath: '/shipping' })).toBe(true)
    wrapper.unmount()
  })
  it('requires a real factory without falling back from group', async () => {
    const { wrapper } = setup('group'); await flushPromises()
    expect(wrapper.text()).toContain('请选择厂区')
    expect(mocks.get).not.toHaveBeenCalled(); expect(wrapper.find('iframe').exists()).toBe(false)
    wrapper.unmount()
  })
  it('routes all six quick choices through the same factory query as the select', async () => {
    const { wrapper } = setup('group')
    try {
      const ids = ['huakang-a', 'huakang-b', 'huakang-c', 'huakang-d', 'huadeng', 'huaxing']
      const cards = wrapper.findAll('button[aria-label$="独立账套"]')
      expect(cards).toHaveLength(ids.length)
      for (const [index, factory] of ids.entries()) {
        await cards[index].trigger('click')
        expect(mocks.replace).toHaveBeenLastCalledWith({ query: { factory } })
        await wrapper.get('select').setValue(factory)
        expect(mocks.replace).toHaveBeenLastCalledWith({ query: { factory } })
      }
      expect(wrapper.find('iframe').exists()).toBe(false)
      expect(mocks.get).not.toHaveBeenCalled()
    } finally { wrapper.unmount() }
  })
  it('shows unavailable service errors without mounting a business frame', async () => {
    mocks.get.mockRejectedValue({ response: { data: { detail: '当前厂区的印尼走货服务尚未配置' } } })
    const { wrapper } = setup(); await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('尚未配置')
    expect(wrapper.find('iframe').exists()).toBe(false); wrapper.unmount()
  })
  it('drops the previous factory immediately and ignores its late response', async () => {
    let finishOld!: (value: unknown) => void
    let finishNew!: (value: unknown) => void
    mocks.get.mockImplementationOnce(() => new Promise(resolve => { finishOld = resolve }))
      .mockImplementationOnce(() => new Promise(resolve => { finishNew = resolve }))
    const { app, wrapper } = setup()
    app.activeFactoryId = 'huadeng'; await flushPromises()
    finishOld({}); await flushPromises(); expect(wrapper.find('iframe').exists()).toBe(false)
    finishNew({}); await flushPromises()
    expect(wrapper.get('iframe').attributes('src')).toBe('/api/indonesia-shipping/huadeng/app/shipments')
    expect(mocks.get).toHaveBeenLastCalledWith('/indonesia-shipping/huadeng/status', { timeout: 20000 })
    wrapper.unmount()
  })
  it('rechecks changed authority and clears previous content while reconnecting', async () => {
    const { auth, wrapper } = setup(); await flushPromises()
    expect(wrapper.find('iframe').exists()).toBe(true)
    mocks.get.mockReturnValue(new Promise(() => {})); auth.authorizationVersion++
    await flushPromises(); expect(wrapper.find('iframe').exists()).toBe(false)
    expect(wrapper.get('[role="status"]').text()).toContain('核对'); wrapper.unmount()
  })
  it('drops the active iframe on an authentication boundary and ignores its pending response after logout', async () => {
    const { auth, wrapper } = setup(); await flushPromises()
    let finish!: () => void
    mocks.get.mockImplementationOnce(() => new Promise<void>(resolve => { finish = resolve }))
    advanceAuthenticationGeneration(); announceSessionBoundary()
    await flushPromises(); expect(wrapper.find('iframe').exists()).toBe(false)
    auth.isAuthenticated = false; finish(); await flushPromises()
    expect(wrapper.find('iframe').exists()).toBe(false)
    expect(wrapper.get('[role="alert"]').text()).toContain('登录')
    wrapper.unmount()
  })
  it('keeps a stalled frame accessible after the safety timeout without claiming a connection', async () => {
    vi.useFakeTimers()
    const { wrapper } = setup()
    try {
      await flushPromises()
      expect(wrapper.get('iframe').attributes('inert')).toBeDefined()
      expect(wrapper.get('[role="status"]').text()).toContain('等待')
      await vi.advanceTimersByTimeAsync(8000)
      expect(wrapper.get('iframe').attributes('inert')).toBeUndefined()
      expect(wrapper.text()).toContain('等待载入')
      expect(wrapper.text()).not.toContain('已连接')
    } finally { wrapper.unmount(); vi.useRealTimers() }
  })
})
