import { afterEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { defineComponent, nextTick, ref } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import { departmentModuleRegistry } from '@/data/enterpriseMock'
import { useAppStore } from '@/stores/app'
import { useAuthStore } from '@/stores/auth'
import { useMessagingStore } from '@/stores/messaging'
import { navigationScope, auroraKey } from '@/components/aurora/scope'
import { allowedTarget, searchLaunch, useCatalog } from '@/components/aurora/catalog'
import { useFactorySwitch } from '@/components/aurora/switchFactory'
import LaunchPanel from '@/components/aurora/LaunchPanel.vue'
import CommandPalette from '@/components/aurora/CommandPalette.vue'
import SidebarNav from '@/components/layout/SidebarNav.vue'
import { useInstrument } from '@/components/aurora/instrument/motion'
import { cuttingOperationsRoutes } from '@/features/cutting-operations/routes'
import { warehouseOperationsRoutes } from '@/features/warehouse-operations/routes'
import ModuleCenterView from '@/views/ModuleCenterView.vue'
import { getHomeExperienceScope } from '@/lib/portalRouteScope'
import { useWorkCenterStore } from '@/stores/workCenter'
import { snap } from '@/features/work-center/__tests__/fixtures'

const page = { template: '<div />' }
const wrappers: VueWrapper[] = []
afterEach(() => {
  wrappers.splice(0).forEach((w) => w.unmount())
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  document.body.innerHTML = ''
})
async function setup(path = '/?factory=huakang-a') {
  const pinia = createPinia()
  setActivePinia(pinia)
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/', name: 'dashboard', component: page },
      { path: '/modules/:department', name: 'modules-department', component: page },
      { path: '/modules/shipping/shipping-management', name: 'shipping-management', component: page },
      { path: '/modules/:department/:module', name: 'module-detail', component: page },
      { path: '/modules/production/injection-scheduling', name: 'injection', component: page },
      { path: '/modules/production/three-d-printing', name: '3d', component: page },
      { path: '/modules/production/uv-printing/live', name: 'uv', component: page },
      { path: '/modules/qc/inspection-operations', name: 'qc', component: page },
      { path: '/supplier-quality/:client(mobile)?', name: 'supplier-quality', component: page },
      ...cuttingOperationsRoutes,
      ...warehouseOperationsRoutes,
      {
        path: '/restricted',
        name: 'strict',
        component: page,
        meta: {
          strictPermissions: true,
          enforcePermissions: true,
          permissions: ['restricted:read'],
          permissionFactoryContext: true,
        },
      },
      {
        path: '/browse',
        name: 'browse',
        component: page,
        meta: { enforcePermissions: true, permissions: ['restricted:read'] },
      },
      { path: '/via', redirect: { name: 'strict' } },
      { path: '/loop', redirect: '/loop' },
      { path: '/empty', name: 'empty', children: [] },
      { path: '/notifications', name: 'notification-center', component: page },
      { path: '/tools', name: 'shared-tool-center', component: page },
      { path: '/workbench', name: 'workbench', component: page },
      { path: '/messages', name: 'messages', component: page },
      { path: '/people', name: 'people-directory', component: page },
      { path: '/me', name: 'my-space', component: page },
      { path: '/:pathMatch(.*)*', redirect: '/' },
    ],
  })
  await router.push(path)
  const app = useAppStore(),
    auth = useAuthStore()
  app.setActiveFactory('huakang-a')
  auth.currentUser = { id: 'a', profile: { primary_department: 'production' } } as NonNullable<
    typeof auth.currentUser
  >
  auth.factoryScopes = ['huakang-a']
  const options = {
    attachTo: document.body,
    global: { plugins: [pinia, router], provide: { [auroraKey as symbol]: ref(true) } },
  }
  const harness = defineComponent({
    setup() {
      return { ...useCatalog(), choose: useFactorySwitch() }
    },
    template: '<div />',
  })
  const host = mount(harness, options)
  wrappers.push(host)
  return { router, app, auth, options, catalog: host.vm }
}

describe('first hover preparation', () => {
  it('prepares a single idle frame, skips reduced motion and cancels work after unmount', async () => {
    let idle: (() => void) | undefined
    const stop = vi.fn(),
      send = vi.fn(),
      cancel = vi.fn()
    vi.stubGlobal('requestIdleCallback', (cb: () => void) => {
      idle = cb
      return 11
    })
    vi.stubGlobal('cancelIdleCallback', cancel)
    vi.stubGlobal('matchMedia', () => ({ matches: false }))
    vi.stubGlobal('OffscreenCanvas', class {})
    vi.stubGlobal(
      'Worker',
      class {
        postMessage = send
        terminate = stop
      },
    )
    const motion = ref('off')
    const widget = mount(
      defineComponent({
        setup() {
          return useInstrument(ref('group' as const), motion, ref(true))
        },
        template: '<div><canvas ref="canvas" /></div>',
      }),
    )
    await nextTick()
    expect(idle).toBeUndefined()
    motion.value = 'expressive'
    await nextTick()
    expect(send).not.toHaveBeenCalled()
    idle!()
    expect(send).toHaveBeenCalledTimes(1)
    expect(send).toHaveBeenCalledWith(expect.objectContaining({ kind: 'group', open: 0 }))
    expect(widget.attributes('data-live')).toBeUndefined()
    widget.unmount()
    expect(cancel).toHaveBeenCalledWith(11)
    expect(stop).toHaveBeenCalledOnce()
  })
})
describe('home routing and navigation', () => {
  it('shares Aurora navigation without widening the home entrance or full-page scope', () => {
    const check = (name: string, department = '') =>
      navigationScope({ name, params: { department } }) !== null
    expect(check('dashboard')).toBe(true)
    for (const id of Object.keys(departmentModuleRegistry)) expect(check('modules-department', id)).toBe(true)
    expect(check('modules-department', 'missing')).toBe(false)
    expect(check('shared-tool-center')).toBe(true)
    for (const name of ['module-detail', 'workbench', 'login', 'system-users'])
      expect(check(name, 'qc')).toBe(false)
    for (const [name, scope] of [
      ['notification-center', 'work-center'], ['messages', 'collaboration'],
      ['people-directory', 'collaboration'], ['my-space', 'collaboration'],
    ] as const) {
      const route = { name, params: {} }
      expect(navigationScope(route)).toBe(scope)
      expect(getHomeExperienceScope(route)).toBeNull()
      expect(navigationScope({ ...route, meta: { fullPage: true } })).toBeNull()
    }
  })
  it.each(['/notifications?view=todo&entry=1&q=待办', '/messages?conversation=one', '/people?factory_id=huakang-b', '/me?section=preferences'])(
    'opens a clean department link from %s and finds the work center by name and aliases', async (path) => {
      const { catalog } = await setup(path)
      const engineering = catalog.directories.find(item => item.id === 'engineering')
      expect(engineering?.to).toBe('/modules/engineering?factory=huakang-a')
      for (const word of ['事项', '待办', '通知', 'daiban', 'shixiang', 'tongzhi']) {
        expect(searchLaunch(catalog.all, word)).toContainEqual(expect.objectContaining({ title: '事项工作台', to: '/notifications' }))
      }
    },
  )
  it('shows work and messaging counts and moves the sidebar indicator to the active workspace', async () => {
    const { router, auth, options } = await setup('/notifications?view=todo')
    auth.currentUser!.internal_member = true
    const messaging = useMessagingStore()
    messaging.capabilities = { enabled: true, eligible: true, owner: { user_id: 'a', employment_epoch: 1 }, features: {} }
    messaging.unread = 2
    const center = useWorkCenterStore()
    center.bell = snap([])
    center.bell.summary.actionable_total = 106
    const sidebar = mount(SidebarNav, options)
    wrappers.push(sidebar)
    const link = sidebar.get('[aria-label="事项工作台"]')
    expect(link.attributes('href')).toBe('/notifications')
    expect(link.attributes('aria-current')).toBe('page')
    expect(link.attributes('aria-description')).toBe('待办 106 项')
    expect(link.get('.sidebar-work-count').text()).toBe('99+')
    await vi.waitFor(() => expect(sidebar.get('.home-sidebar-indicator').attributes('data-ready')).toBe('true'))
    await sidebar.setProps({ collapsed: true })
    center.bell.summary.actionable_total = 3
    await nextTick()
    expect(link.get('.sidebar-work-count').text()).toBe('3')
    for (const path of ['/messages', '/people']) {
      await router.push(path)
      expect(link.attributes('aria-current')).toBeUndefined()
      const collaboration = sidebar.get('[aria-label="消息与通讯录"]')
      expect(collaboration.attributes('aria-current')).toBe('page')
      expect(collaboration.get('.connect-count').text()).toBe('2')
      await vi.waitFor(() => expect(sidebar.get('.home-sidebar-indicator').attributes('data-ready')).toBe('true'))
    }
    messaging.capabilities = null
    await nextTick()
    expect(sidebar.get('[aria-label="成员目录"]').attributes('href')).toBe('/people')
    await router.push('/me')
    await vi.waitFor(() => expect(sidebar.get('.home-sidebar-indicator').attributes('data-ready')).toBe('false'))
    center.bell.summary.actionable_total = 0
    await nextTick()
    expect(link.find('.sidebar-work-count').exists()).toBe(false)
  })
  it('carries the current factory through the public tools entry and command palette', async () => {
    const { app, catalog } = await setup()
    const tools = () => catalog.all.find((item) => item.id === 'tools')?.to
    expect(tools()).toBe('/tools?factory=huakang-a')
    app.setActiveFactory('group')
    expect(tools()).toBe('/tools?factory=group')
  })
  it('distinguishes a readable route from strict access, redirects, invalid routes and cross-factory destinations', async () => {
    const { router, auth } = await setup()
    const check = (path: string) => allowedTarget(router, auth, 'huakang-a', path)
    router.addRoute({ path: '/unnamed', component: page, meta: router.resolve('/restricted').meta })
    expect(check('/browse')).toBe(true)
    expect(check('/restricted')).toBe(false)
    expect(check('/via')).toBe(false)
    expect(check('/unnamed')).toBe(false)
    auth.permissions = ['restricted:read']
    expect(check('/via')).toBe(true)
    expect(check('/unnamed')).toBe(true)
    for (const path of [
      '/restricted?factory=huakang-c',
      '/missing/path',
      '/loop',
      '/empty',
      '//external',
      'javascript:x',
      '/modules/qc/missing',
    ])
      expect(check(path)).toBe(false)
  })
  it.each([
    ['production', 'cutting', '裁床部', 'dashboard'],
    ['pmc-warehouse', 'semi-finished-warehouse', '半成品仓', 'overview'],
  ])('opens the real %s/%s workspace from the card and search only in Huakang C', async (dept, id, title, landing) => {
    const { router, app, catalog, options } = await setup(`/modules/${dept}?factory=huakang-c`)
    app.setActiveFactory('huakang-c')
    const portal = mount(ModuleCenterView, options)
    wrappers.push(portal)
    const card = `[data-route-entry-id="${id}"]`
    const base = `/modules/${dept}/${id}`
    const link = portal.get(`${card} a.st-row-main`)
    expect(link.attributes('href')).toBe(`${base}?factory=huakang-c`)
    expect(link.text()).not.toContain('仅说明')
    expect(searchLaunch(catalog.all, title).map((m) => m.to)).toContain(link.attributes('href'))
    const navigation = new Promise<void>((resolve, reject) => {
      router.afterEach((_to, _from, failure) => (failure ? reject(failure) : resolve()))
      router.onError(reject)
    })
    await link.trigger('click')
    await navigation
    expect(router.currentRoute.value.fullPath).toBe(`${base}/${landing}?factory=huakang-c`)
    app.setActiveFactory('huakang-a')
    await router.push(`/modules/${dept}?factory=huakang-a`)
    expect(portal.find(card).exists()).toBe(false)
    expect(searchLaunch(catalog.all, title)).toHaveLength(0)
  })
  it('keeps shipping navigation, search and the mobile heading scoped after a factory switch', async () => {
    const { router, app, auth, catalog, options } = await setup()
    const sidebar = mount(SidebarNav, options)
    wrappers.push(sidebar)
    const entry = () => sidebar.find('[aria-label="船务部"]')
    const search = () => searchLaunch(catalog.all, '船务').map(m => m.to)
    expect(entry().exists()).toBe(false)
    expect(search()).toEqual([])
    auth.permissions = ['shipping:read']
    auth.factoryScopes = ['huakang-a']
    await nextTick()
    expect(entry().attributes('href')).toBe('/modules/shipping?factory=huakang-a')
    expect(search()).toEqual(expect.arrayContaining([
      '/modules/shipping?factory=huakang-a', '/modules/shipping/shipping-management?factory=huakang-a',
    ]))
    await router.push('/modules/shipping?factory=huakang-a')
    app.setActiveDepartment('shipping')
    expect(entry().attributes('aria-current')).toBe('page')
    expect(sidebar.text()).toContain('华康A · 船务部')
    for (const factory of ['huadeng', 'huakang-c', 'group'] as const) {
      app.setActiveFactory(factory)
      await router.push('/?factory=' + factory)
      expect(entry().exists()).toBe(false)
      expect(sidebar.text()).not.toContain('船务部')
      expect(search()).toEqual([])
    }
  })

  it('requires one matching factory, including for injection, and never treats group as Huaxing', async () => {
    const { router, app, auth, catalog } = await setup()
    expect(searchLaunch(catalog.all, 'zspc')).toHaveLength(0)
    auth.currentUser!.injection_center_factories = ['huakang-a']
    expect(searchLaunch(catalog.all, 'zspc').map((m) => m.id)).toEqual(['injection-scheduling'])
    expect(searchLaunch(catalog.all, '注塑排产')[0]?.to).toContain('factory=huakang-a')
    expect(catalog.modules.some((m) => m.id === 'production-plan')).toBe(false)
    for (const path of [
      '/',
      '/?factory=huakang-a&factory=huakang-a',
      '/?factory=huaxing',
      '/?factory=invalid',
    ]) {
      await router.push(path)
      expect(catalog.modules).toHaveLength(0)
    }
    app.setActiveFactory('group')
    await router.push('/?factory=group')
    expect(app.activeProductionFactory.id).toBe('huaxing')
    expect(catalog.modules).toHaveLength(0)
    expect(catalog.directories).toHaveLength(7)
  })
  it.each(['qa', 'qc'] as const)(
    'keeps shared inspection in both department filters with a %s favorite',
    async (primary) => {
      const { auth, options } = await setup()
      auth.currentUser!.profile!.primary_department = primary
      const messages = useMessagingStore()
      messages.capabilities = {
        enabled: true,
        eligible: true,
        owner: { user_id: 'a', employment_epoch: 1 },
        features: {},
      }
      messages.preferences = { module_shortcuts: ['inspection-operations'] } as NonNullable<
        typeof messages.preferences
      >
      const panel = mount(LaunchPanel, options)
      wrappers.push(panel)
      for (const name of ['QA', 'QC']) {
        await panel
          .findAll('.av-filters button')
          .find((b) => b.text().includes(name))!
          .trigger('click')
        expect(panel.findAll('a[href*="inspection-operations"]')).toHaveLength(1)
      }
    },
  )
  it('rechecks permissions for a visible locked module, including aliases and personal shortcuts', async () => {
    const { auth, catalog, options } = await setup()
    expect(searchLaunch(catalog.all, 'uvdayin')).toHaveLength(0)
    auth.permissions = ['uv_ops:read']
    // A legacy permission alone must not expose UV. Only evaluated IAM grants qualify.
    expect(searchLaunch(catalog.all, 'uvdayin')).toHaveLength(0)
    auth.hasEffectiveAccessSnapshot = true
    auth.effectiveAccess = [
      {
        permission_code: 'uv_ops:read',
        factory_id: 'huakang-a',
        department: 'production',
        effect: 'allow',
        allowed: true,
        source_type: 'position',
        source_ids: [],
      },
    ]
    expect(searchLaunch(catalog.all, 'uvdayin').map((m) => m.id)).toEqual(['uv-printing'])
    const messages = useMessagingStore()
    messages.capabilities = {
      enabled: true,
      eligible: true,
      owner: { user_id: 'a', employment_epoch: 1 },
      features: {},
    }
    messages.preferences = { module_shortcuts: ['uv-printing', 'uv-printing'] } as NonNullable<
      typeof messages.preferences
    >
    const panel = mount(LaunchPanel, options)
    wrappers.push(panel)
    expect(panel.findAll('.av-star')).toHaveLength(1)
    expect(panel.get('.av-tile').attributes('href')).toContain('uv-printing/live')
    auth.effectiveAccess = []
    auth.permissions = []
    auth.authorizationVersion++
    await nextTick()
    expect(panel.find('.av-star').exists()).toBe(false)
    expect(searchLaunch(catalog.all, 'uvdayin')).toHaveLength(0)
  })
  it.each(['/supplier-quality', '/supplier-quality/mobile'])('drops factory-specific IQC links on a switch at %s', async path => {
    const { router, catalog } = await setup(path + '?factory=huakang-a&supplier=s1&record=r1&view=board#here')
    catalog.choose('huakang-a')
    await flushPromises()
    expect(router.currentRoute.value.query).toMatchObject({ supplier: 's1', record: 'r1' })
    catalog.choose('huaxing')
    await flushPromises()
    expect(router.currentRoute.value.query).toEqual({ factory: 'huaxing', view: 'board' })
    expect(router.currentRoute.value.hash).toBe('#here')
  })
  it('writes the explicitly selected factory with the existing query and hash, without committing a rejected switch', async () => {
    const { router, app, catalog } = await setup('/?keep=yes#here')
    catalog.choose('huakang-a')
    await flushPromises()
    expect(router.currentRoute.value.query).toEqual({ keep: 'yes', factory: 'huakang-a' })
    expect(router.currentRoute.value.hash).toBe('#here')
    router.beforeEach(() => false)
    catalog.choose('huaxing')
    await flushPromises()
    expect(app.activeFactoryId).toBe('huakang-a')
    expect(router.currentRoute.value.query.factory).toBe('huakang-a')
  })
  it.each(['group', 'huakang-b'] as const)('honors a rapid return to %s while a work-center switch is pending', async (original) => {
    const url = original === 'group' ? '/notifications' : '/notifications?factory=huakang-b'
    const { router, app, catalog } = await setup(url)
    app.setActiveFactory(original)
    let release = () => {}
    let entered = false
    let guarded = 0
    const remove = router.beforeEach(() => {
      guarded++
      if (entered) return true
      entered = true
      return new Promise<boolean>(resolve => { release = () => resolve(true) })
    })
    try {
      catalog.choose(original === 'group' ? 'huakang-b' : 'group')
      await vi.waitFor(() => expect(entered).toBe(true))
      catalog.choose(original)
      release()
      await flushPromises()
      expect(router.currentRoute.value.fullPath).toBe(url)
      expect(app.activeFactoryId).toBe(original)
      expect(guarded).toBe(2)
    } finally { release(); remove() }
  })
  it('uses one keyboard palette, protects composing Enter, and dismisses on same-user authorization changes', async () => {
    const { options, auth, router } = await setup()
    auth.currentUser!.injection_center_factories = ['huakang-a']
    vi.stubGlobal(
      'ResizeObserver',
      class {
        observe() {}
        unobserve() {}
        disconnect() {}
      },
    )
    const panel = mount(CommandPalette, options)
    wrappers.push(panel)
    const dialog = document.createElement('dialog')
    dialog.setAttribute('open', '')
    document.body.append(dialog)
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'k', ctrlKey: true, bubbles: true }))
    await nextTick()
    expect(document.querySelector('[role=combobox]')).toBeNull()
    dialog.remove()
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'k', ctrlKey: true, bubbles: true }))
    await nextTick()
    const input = document.querySelector<HTMLInputElement>('[role=combobox]')!
    expect(input).toBeTruthy()
    input.value = 'zspc'
    input.dispatchEvent(new Event('input', { bubbles: true }))
    await nextTick()
    expect(document.querySelectorAll('[role=option]')).toHaveLength(1)
    input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', isComposing: true, bubbles: true }))
    await nextTick()
    expect(router.currentRoute.value.name).toBe('dashboard')
    auth.authorizationVersion++
    await nextTick()
    await flushPromises()
    expect(document.querySelector('[role=combobox]')).toBeNull()
  })
  it('reserves slash for local search and keeps the global shortcut available', async () => {
    const { options, router } = await setup('/notifications')
    vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} })
    wrappers.push(mount(CommandPalette, options))
    const shortcut = (key: string, ctrlKey = false) => {
      const event = new KeyboardEvent('keydown', { key, ctrlKey, bubbles: true, cancelable: true })
      document.dispatchEvent(event)
      return event
    }
    expect(shortcut('/').defaultPrevented).toBe(false)
    await nextTick()
    expect(document.querySelector('.av-palette')).toBeNull()
    const search = document.createElement('input')
    search.setAttribute('data-work-search', '')
    document.body.append(search)
    search.focus()
    const globalKey = new KeyboardEvent('keydown', { key: 'k', ctrlKey: true, bubbles: true, cancelable: true })
    expect(search.dispatchEvent(globalKey)).toBe(false)
    await nextTick()
    expect(document.querySelector('.av-palette')).not.toBeNull()
    search.remove()

    await router.push('/tools')
    await flushPromises()
    const workspace = document.createElement('main')
    workspace.id = 'app-content'
    workspace.innerHTML = '<input data-work-search>'
    document.body.append(workspace)
    expect(shortcut('/').defaultPrevented).toBe(false)
    await nextTick()
    expect(document.querySelector('.av-palette')).toBeNull()
    workspace.remove()
    expect(shortcut('/').defaultPrevented).toBe(true)
    await nextTick()
    expect(document.querySelector('.av-palette')).not.toBeNull()
  })
  it('waits for the top bar factory and matching URL without duplicating navigation', async () => {
    const { app, router, options } = await setup('/modules/qc?factory=group&from=home')
    app.setActiveFactory('group')
    const portal = mount(ModuleCenterView, options)
    wrappers.push(portal)
    expect(portal.get('.st-scope-note').text()).toContain('顶栏选择厂区')
    expect(portal.find('.av-factory-list, .mp-shelf').exists()).toBe(false)
    app.setActiveFactory('huakang-a')
    await nextTick()
    expect(portal.find('.mp-shelf').exists()).toBe(false)
    await router.push('/modules/qc?factory=huakang-a&from=home')
    expect(portal.find('.portal-module-grid').exists()).toBe(true)
    expect(portal.find('input[type=search], .portal-candidates, .home-preview-button').exists()).toBe(false)
    expect(portal.text()).not.toMatch(/角色与权限矩阵|待办示例|后续规划/)
  })
  it.each([0, 1])('renders a QC catalog of %i modules without inventing entries', async (count) => {
    const { options } = await setup('/modules/qc?factory=huakang-a')
    const original = departmentModuleRegistry.qc.modules
    try {
      departmentModuleRegistry.qc.modules = original.slice(0, count)
      const portal = mount(ModuleCenterView, options)
      wrappers.push(portal)
      expect(portal.findAll('.st-row')).toHaveLength(count)
      expect(portal.find('.mp-frame').exists()).toBe(false)
      if (!count) expect(portal.get('.home-empty').text()).toContain('当前厂区没有可显示的模块')
      else expect(portal.get('.st-row').text()).toContain(original[0]!.title)
    } finally {
      departmentModuleRegistry.qc.modules = original
    }
  })
  it('opens a description without granting navigation and clears it on revocation or department change', async () => {
    vi.stubGlobal(
      'ResizeObserver',
      class {
        observe() {}
        disconnect() {}
      },
    )
    vi.stubGlobal('CSS', { escape: (id: string) => id })
    vi.spyOn(Element.prototype, 'getBoundingClientRect').mockReturnValue(new DOMRect(20, 160, 180, 98))
    const { options, auth, router } = await setup('/modules/production?factory=huakang-a')
    const portal = mount(ModuleCenterView, options)
    wrappers.push(portal)
    const locked = portal.get('div.st-row-main[role=button]')
    expect(locked.attributes('href')).toBeUndefined()
    await locked.trigger('keydown', { key: 'Enter' })
    expect(portal.get('[role=tooltip]').text()).toContain('仅说明')
    auth.authorizationVersion++
    await nextTick()
    expect(portal.find('[role=tooltip]').exists()).toBe(false)
    await portal.get('div.st-row-main[role=button]').trigger('click')
    await router.push('/modules/qc?factory=huakang-a')
    expect(portal.find('[role=tooltip]').exists()).toBe(false)
    expect(portal.get('h1').text()).toContain('QC')
  })
})
