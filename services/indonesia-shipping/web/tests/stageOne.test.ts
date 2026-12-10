// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h, nextTick, ref } from 'vue'
import { createMemoryHistory } from 'vue-router'
import { flushPromises, mount } from '@vue/test-utils'
import { api } from '../src/api/client'
import { createShippingAuth, type ShippingAuth } from '../src/auth/useAuth'
import { saveSession, type AuthSession } from '../src/auth/permissions'
import { createShippingRouter, businessRoutes } from '../src/router'
import { useToolbar } from '../src/layouts/useToolbar'
import { createActionGuard } from '../src/layouts/blockReadOnlyAction'
import { validateExportSession } from '../src/auth/validateExportSession'
import {
  beginNavigationWrite,
  confirmNavigation,
  navigationState,
  useNavigationDraft,
} from '../src/auth/navigationState'
import IndoConfirmDialog from '../src/components/ui/IndoConfirmDialog.vue'
import ImportTemplateDownload from '../src/components/ImportTemplateDownload.vue'
import App from '../src/App.vue'

const base = '/api/indonesia-shipping/huaxing/app'
const meta = () => {
  const m = document.createElement('meta')
  m.name = 'nexus-shipping-base'
  m.content = base + '/'
  document.head.append(m)
}
const user = (bits = '111111111', edit = '000000000'): AuthSession => ({
  nexus: true,
  identity: 'fixture',
  factoryId: 'huaxing',
  token: '',
  displayName: '合成操作人',
  userbqrpower: bits,
  usereditpower: edit,
})
const original = api.defaults.adapter
let auth: ShippingAuth | undefined
const cleanups: Array<() => void> = []
function gateway(bits = '111111111', edit = '000000000') {
  meta()
  const calls: string[] = []
  api.defaults.adapter = async (config) => {
    calls.push(config.url!)
    return {
      status: 200,
      statusText: 'OK',
      config,
      headers: {},
      data:
        config.url === '/session'
          ? user(bits, edit)
          : config.url === '/material-alerts/stats'
            ? { pending_critical: 0, pending_warning: 0, pending_total: 104 }
            : config.url === '/dictionaries'
              ? { suppliers: [], hs: [], translations: [] }
              : [],
    }
  }
  auth = createShippingAuth()
  return { auth, calls, router: createShippingRouter(auth, createMemoryHistory(base)) }
}
beforeEach(() => {
  vi.stubGlobal('matchMedia', () => ({ matches: false, addEventListener() {}, removeEventListener() {} }))
})
afterEach(() => {
  cleanups
    .splice(0)
    .reverse()
    .forEach((fn) => fn())
  auth?.dispose()
  auth = undefined
  saveSession(null)
  document.head.querySelector('meta[name=nexus-shipping-base]')?.remove()
  document.body.innerHTML = ''
  api.defaults.adapter = original
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})
describe('Vue workbench routes and session boundaries', () => {
  it('renders the actual two navigation groups and follows each of the twelve registered paths', async () => {
    const ctx = gateway()
    await ctx.router.push('/shipments')
    const view = mount(App, {
      attachTo: document.body,
      props: { auth: ctx.auth },
      global: { plugins: [ctx.router] },
    })
    cleanups.push(() => view.unmount())
    await flushPromises()
    const links = view.findAll('.nav-link')
    expect(links).toHaveLength(12)
    expect(view.text()).toContain('只读权限')
    expect(view.get('.nav-count').text()).toBe('99+')
    const paths = links.map((link) => link.attributes('href'))
    expect(paths).toEqual(businessRoutes.map((r) => base + r.path))
    for (const r of businessRoutes) {
      await ctx.router.push(r.path)
      await flushPromises()
      expect(view.get('h1').text()).toBe(r.meta.title)
      expect(view.find('.directory-page').exists()).toBe(true)
      expect(view.text()).toContain('只读权限')
      expect(ctx.auth.canEdit(r.meta.module)).toBe(false)
      const controls = (view.element as Element).querySelectorAll<HTMLInputElement>('input,select,textarea')
      expect(
        [...controls].filter((el) => !el.name && !el.id).map((el) => el.outerHTML),
        r.path,
      ).toEqual([])
    }
    expect(new Set(ctx.calls)).toEqual(
      new Set([
        '/session',
        '/material-alerts/stats',
        '/customers',
        '/products',
        '/materials/tools',
        '/dictionaries',
        '/quotes/blob',
        '/schedules',
        '/schedules/latest',
        '/purchase',
        '/purchase/items',
        '/purchase/placed-keys',
        '/schedules/placed-manual',
        '/molding-pos/blob',
        '/material-alerts',
        '/material-alerts/profiles',
        '/material-alerts/history',
        '/outbound',
        '/outbound/summary/by-po',
        '/outbound/available',
        '/outbound/ledger',
        '/outbound/audit-logs',
        '/shipments',
      ]),
    )
    await view.get('button[aria-label="折叠导航"]').trigger('click')
    expect(view.find('button[aria-label="展开导航"]').exists()).toBe(true)
  })
  it('opens the mobile navigation dialog and follows a permitted link from the drawer', async () => {
    vi.stubGlobal('matchMedia', () => ({ matches: true, addEventListener() {}, removeEventListener() {} }))
    const ctx = gateway()
    await ctx.router.push('/shipments')
    const view = mount(App, {
      attachTo: document.body,
      props: { auth: ctx.auth },
      global: { plugins: [ctx.router] },
    })
    cleanups.push(() => view.unmount())
    await flushPromises()
    expect(view.find('aside.channel-nav, aside:has(.nav-link)').exists()).toBe(false)
    await view.get('button[aria-label="工作区菜单"]').trigger('click')
    await flushPromises()
    const dialog = document.querySelector('[role="dialog"]')!
    expect(dialog.textContent).toContain('工作区导航')
    expect(dialog.querySelectorAll('.nav-link')).toHaveLength(12)
    dialog.querySelector<HTMLAnchorElement>('a[aria-label="客户管理"]')!.click()
    await flushPromises()
    expect(ctx.router.currentRoute.value.path).toBe('/customers')
    expect(document.querySelector('[role="dialog"]')).toBeNull()
  })
  it('a narrow embedded workspace returns focus to the authenticated toolbar after Escape', async () => {
    const hostFrame = document.createElement('iframe')
    document.body.append(hostFrame)
    const host = hostFrame.contentWindow!
    vi.stubGlobal('parent', host)
    vi.stubGlobal('matchMedia', () => ({ matches: true, addEventListener() {}, removeEventListener() {} }))
    const post = vi.spyOn(host, 'postMessage').mockImplementation(() => {})
    const ctx = gateway()
    await ctx.router.push('/shipments')
    const view = mount(App, {
      attachTo: document.body,
      props: { auth: ctx.auth },
      global: { plugins: [ctx.router] },
    })
    cleanups.push(() => view.unmount())
    await flushPromises()
    const send = (action: string, id: string) =>
      window.dispatchEvent(
        new MessageEvent('message', {
          origin: window.location.origin,
          source: host,
          data: { type: 'nexus-shipping-toolbar', factory: 'huaxing', action, id },
        }),
      )
    send('connect', 'qa-menu')
    send('menu', 'wrong')
    await flushPromises()
    expect(document.querySelector('[role=dialog]')).toBeNull()
    send('menu', 'qa-menu')
    await flushPromises()
    const dialog = document.querySelector<HTMLElement>('[role=dialog]')!
    expect(dialog.textContent).toContain('工作区导航')
    dialog.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }))
    await vi.waitFor(() => expect(document.querySelector('[role=dialog]')).toBeNull())
    await vi.waitFor(() =>
      expect(post).toHaveBeenCalledWith(
        expect.objectContaining({
          type: 'nexus-shipping-toolbar-state',
          factory: 'huaxing',
          id: 'qa-menu',
          returnFocus: 'menu',
        }),
        window.location.origin,
      ),
    )
  })
  it('redirects forbidden and retired paths to the first permitted page, with no missing-product-bit access', async () => {
    const { router, auth } = gateway('100000001', '111111111')
    for (const path of ['/', '/products', '/users', '/db-admin', '/login']) {
      await router.push(path)
      expect(router.currentRoute.value.path).toBe('/shipments')
    }
    expect(auth.canAccess('products')).toBe(false)
    expect(auth.canEdit('products')).toBe(false)
    expect(auth.canEdit('shipments')).toBe(true)
  })
  it('uses a stable denial page for a session without business grants', async () => {
    const { router } = gateway('000000000')
    await router.push('/db-admin')
    expect(router.currentRoute.value.path).toBe('/access')
    await router.push('/shipments')
    expect(router.currentRoute.value.path).toBe('/access')
  })
  it('uses independent login only outside the Nexus deployment', async () => {
    auth = createShippingAuth()
    const router = createShippingRouter(auth, createMemoryHistory())
    await router.push('/shipments')
    expect(router.currentRoute.value.fullPath).toBe('/login?from=/shipments')
  })
  it('keeps all four template links, names and nested gateway URLs', () => {
    meta()
    for (const [kind, name, label] of [
      ['engineering', '产品转移工程表', '下载工程表模板'],
      ['tools', '工具及非生产物料', '下载物料模板'],
      ['quotes', '供应商报价', '下载报价模板'],
      ['shipments', '走货明细', '下载走货模板'],
    ] as const) {
      const w = mount(ImportTemplateDownload, { props: { kind } })
      expect(w.get('a').attributes('href')).toBe(base + '/import-templates/' + kind + '.xlsx')
      expect(w.get('a').attributes('download')).toBe(name + '导入模板.xlsx')
      expect(w.text()).toBe(label)
      w.unmount()
    }
  })
  it('refuses foreign toolbar commands and retires the current connection on teardown', async () => {
    meta()
    const post = vi.spyOn(window, 'postMessage').mockImplementation(() => {}),
      actions = { menu: vi.fn(), alerts: vi.fn() }
    const enabled = ref(true),
      count = ref<number | null>(3)
    const w = mount(
      defineComponent({
        setup() {
          useToolbar(true, enabled, count, actions)
          return () => h('div')
        },
      }),
    )
    const send = (
      action: string,
      id: string,
      extra: object = {},
      source: Window | null = window,
      origin = window.location.origin,
    ) =>
      window.dispatchEvent(
        new MessageEvent('message', {
          source,
          origin,
          data: { type: 'nexus-shipping-toolbar', action, id, factory: 'huaxing', ...extra },
        }),
      )
    expect(post).toHaveBeenCalledWith(
      { type: 'nexus-shipping-toolbar-ready', factory: 'huaxing' },
      window.location.origin,
    )
    send('connect', 'test')
    send('alerts', 'wrong')
    send('menu', 'test', { factory: 'huadeng' })
    send('menu', 'test', {}, null)
    send('menu', 'test', {}, window, 'https://example.invalid')
    expect(actions.menu).not.toHaveBeenCalled()
    expect(actions.alerts).not.toHaveBeenCalled()
    send('menu', 'test')
    send('alerts', 'test')
    expect(actions.menu).toHaveBeenCalledOnce()
    expect(actions.alerts).toHaveBeenCalledOnce()
    enabled.value = false
    send('alerts', 'test')
    expect(actions.alerts).toHaveBeenCalledOnce()
    w.unmount()
    expect(post).toHaveBeenLastCalledWith(
      expect.objectContaining({ id: 'test', active: false, count: 0 }),
      window.location.origin,
    )
  })
  it('blocks read-only verbs and replays one export only after validating its unchanged session', async () => {
    const { auth } = gateway()
    await auth.initialize()
    const readers: string[] = []
    let path = '/purchase'
    const guard = createActionGuard(() => ({ readOnly: true, nexus: true, path }))
    const parent = document.createElement('div')
    document.body.append(parent)
    parent.addEventListener('click', guard, true)
    const make = (name: string) => {
      const b = document.createElement('button')
      b.setAttribute('aria-label', name)
      b.onclick = () => readers.push(name)
      parent.append(b)
      return b
    }
    make('新增').click()
    expect(readers).toEqual([])
    let finish!: () => void
    api.defaults.adapter = (config) =>
      new Promise((resolve) => {
        finish = () => resolve({ status: 200, statusText: 'OK', config, headers: {}, data: user() })
      })
    const button = make('打印')
    button.click()
    button.click()
    await flushPromises()
    expect(readers).toEqual([])
    finish()
    await flushPromises()
    expect(readers).toEqual(['打印'])
    button.click()
    await flushPromises()
    path = '/shipments'
    finish()
    await flushPromises()
    expect(readers).toEqual(['打印'])
    expect(await validateExportSession(-1)).toBe(false)
  })
  it('protects back/forward, beforeunload and pending writes, including a write starting while confirmation is open', async () => {
    const { router } = gateway()
    await router.push('/customers')
    const dirty = ref(true)
    const view = mount(
      defineComponent({
        setup() {
          useNavigationDraft(dirty)
          return () => h(IndoConfirmDialog, { host: true })
        },
      }),
      { attachTo: document.body },
    )
    cleanups.push(() => view.unmount())
    const event = new Event('beforeunload', { cancelable: true })
    window.dispatchEvent(event)
    expect(event.defaultPrevented).toBe(true)
    const rejected = router.push('/products')
    await flushPromises()
    const stay = () =>
      Array.from(document.querySelectorAll('button')).find((b) => b.textContent?.includes('继续留在'))!
    expect(stay()).toBeTruthy()
    stay().click()
    await rejected
    expect(router.currentRoute.value.path).toBe('/customers')
    const pending = confirmNavigation()
    await nextTick()
    const release = beginNavigationWrite()
    expect(await pending).toBe(false)
    const blocked = confirmNavigation()
    await flushPromises()
    expect(document.querySelector('[role=alertdialog]')?.textContent).toContain('正在提交')
    expect(document.querySelector('[role=alertdialog]')?.textContent).not.toContain('不保存并离开')
    stay().click()
    expect(await blocked).toBe(false)
    release()
    const leave = router.push('/products')
    await flushPromises()
    Array.from(document.querySelectorAll('button'))
      .find((b) => b.textContent?.includes('不保存并离开'))!
      .click()
    await leave
    expect(router.currentRoute.value.path).toBe('/products')
    router.back()
    await flushPromises()
    expect(document.querySelector('[role=alertdialog]')?.textContent).toContain('离开当前工作区')
    stay().click()
    await flushPromises()
    expect(router.currentRoute.value.path).toBe('/products')
    dirty.value = false
    expect(navigationState()).toEqual({ dirty: false, pending: false })
  })
})
