import { mount, type VueWrapper } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { nextTick } from 'vue'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import DepartmentTabs from '@/components/modules/DepartmentTabs.vue'
import ModuleCard from '@/components/modules/ModuleCard.vue'
import PermissionMatrix from '@/components/modules/PermissionMatrix.vue'
import TodoQueue from '@/components/modules/TodoQueue.vue'
import PageHeader from '@/components/common/PageHeader.vue'
import {
  departmentMap,
  departmentModuleRegistry,
  moduleDepartmentIds,
  type EnterpriseModule,
  type ModuleDepartmentId,
} from '@/data/enterpriseMock'
import { useAppStore } from '@/stores/app'
import { useAuthStore } from '@/stores/auth'
import ModuleCenterView from '@/views/ModuleCenterView.vue'

const routeState = vi.hoisted(() => ({
  path: '/modules/engineering',
  name: 'modules-department',
  params: { department: 'engineering' } as { department: string },
  query: {} as Record<string, string>,
}))
const routerPushMock = vi.hoisted(() => vi.fn())

vi.mock('vue-router', () => ({
  RouterLink: {
    name: 'RouterLink',
    props: ['to'],
    template: '<a :href="to"><slot /></a>',
  },
  useRoute: () => ({ ...routeState, get query() { return { factory: useAppStore().activeFactoryId } } }),
  useRouter: () => ({
    push: routerPushMock,
    // Test factory scoping here. The real router and strict permission cases are covered in auroraHome.
    resolve: (path: string) => {
      const url = new URL(path, 'https://example.invalid')
      return {
        matched: [{ path: url.pathname, components: { default: { template: '<div />' } } }],
        query: Object.fromEntries(url.searchParams),
        meta: {},
      }
    },
  }),
}))

type ModuleSnapshot = Pick<EnterpriseModule, 'id' | 'title' | 'owner' | 'stats' | 'route' | 'href' | 'todos'> & {
  childLabels: string[]
  metrics: Array<{ label: string; value: string }>
}

function moduleSnapshots(wrapper: VueWrapper): ModuleSnapshot[] {
  return wrapper.findAllComponents(ModuleCard).map((card) => {
    const module = card.props('module') as EnterpriseModule

    return {
      id: module.id,
      title: module.title,
      owner: module.owner,
      stats: module.stats,
      route: module.route,
      href: module.href,
      todos: [...module.todos],
      childLabels: module.children.map((child) => child.label),
      metrics: module.statusMetrics.map((metric) => ({ label: metric.label, value: metric.value })),
    }
  })
}

function sharedStructure(modules: ModuleSnapshot[]) {
  return modules.map(({ id, title, childLabels, metrics }) => ({
    id,
    title,
    childLabels,
    metricLabels: metrics.map(({ label }) => label),
  }))
}

function expectFactoryScopedRoutes(modules: ModuleSnapshot[], factoryId: 'huakang-c' | 'huakang-d') {
  const internalTargets = modules.flatMap((module) => [module.route, module.href]
    .filter((target): target is string => Boolean(target) && !/^https?:\/\//i.test(target!)))

  expect(internalTargets.length).toBeGreaterThan(0)
  for (const target of internalTargets) {
    const url = new URL(target, 'http://nexus.local')
    expect(url.pathname.startsWith('/')).toBe(true)
    if (['/carton-supplier', '/carton-supplier/carton-mark'].includes(url.pathname)) {
      expect(url.searchParams.get('factory')).toBeNull()
      continue
    }
    expect(url.searchParams.get('factory')).toBe(factoryId)
    expect(target).not.toContain('factory=huaxing')
  }
}

function expectNoForeignFactoryData(
  wrapper: VueWrapper,
  modules: ModuleSnapshot[],
  factoryId: 'huakang-c' | 'huakang-d',
  factoryName: '华康C' | '华康D',
) {
  const serializedVisibleData = JSON.stringify({
    moduleTodos: modules.flatMap((module) => module.todos),
    visible: wrapper.text(),
  })

  const foreignReferences = [
    ['华兴', '华兴'],
    ['华康A', 'A 厂'],
    ['华康B', 'B 厂'],
    ['华康C', 'C 厂'],
    ['华康D', 'D 厂'],
  ].filter(([factoryReference]) => factoryReference !== factoryName).flat()

  for (const foreignReference of foreignReferences) {
    expect(serializedVisibleData).not.toContain(foreignReference)
  }

  expect(modules.every((module) => module.todos.length === 0)).toBe(true)
  expect(wrapper.findComponent(TodoQueue).exists()).toBe(false)
  expect(modules.some((module) => module.stats === `${factoryName} · 当前暂无本厂数据`)).toBe(true)
  expect(modules.some((module) => module.metrics.every(({ value }) => value === '—'))).toBe(true)
  expectFactoryScopedRoutes(modules, factoryId)
}

function expectCompactDirectory(wrapper: VueWrapper) {
  expect(wrapper.findComponent(DepartmentTabs).exists()).toBe(false)
  expect(wrapper.findComponent(PermissionMatrix).exists()).toBe(false)
  expect(wrapper.findComponent(TodoQueue).exists()).toBe(false)
}

describe('module center factory scope', () => {
  beforeEach(() => {
    routeState.path = '/modules/engineering'
    routeState.params.department = 'engineering'
    routeState.query = {}
    routerPushMock.mockReset()
  })

  it('routes supplier accounts to their own collaboration and carton mark checks even with internal roles', async () => {
    routeState.path = '/modules/pmc-warehouse'
    routeState.params.department = 'pmc-warehouse'
    const pinia = createPinia()
    setActivePinia(pinia)
    useAppStore().setActiveFactory('huaxing')
    const auth = useAuthStore()
    const wrapper = mount(ModuleCenterView, { global: { plugins: [pinia] } })
    const getModule = (id: string) => wrapper.findAllComponents(ModuleCard)
      .find(card => (card.props('module') as EnterpriseModule).id === id)!.props('module') as EnterpriseModule

    expect(wrapper.findAllComponents(ModuleCard).some(card => (card.props('module') as EnterpriseModule).id === 'carton-procurement')).toBe(false)
    expect(getModule('carton-supplier').route).toBe('/carton-supplier')
    expect(getModule('carton-mark-check').route).toBe('/carton-supplier/carton-mark')

    auth.factoryScopes = ['*']
    auth.permissions = ['carton_supplier:read']
    auth.effectiveAccess = [{ permission_code: 'carton_supplier:read', factory_id: '*', department: '*', effect: 'allow', allowed: true, source_type: 'user_override', source_ids: ['supplier-read'] }]
    auth.hasEffectiveAccessSnapshot = true
    await nextTick()
    expect(getModule('carton-supplier').route).toBe('/carton-supplier')
    expect(getModule('carton-mark-check').route).toBe('/carton-supplier/carton-mark')

    auth.permissions = ['carton_supplier:read', 'carton_procurement:read', 'carton_mark:read']
    await nextTick()
    expect(getModule('carton-procurement').route).toBe('/modules/pmc-warehouse/carton-procurement?factory=huaxing')
    expect(getModule('carton-supplier').route).toBe('/carton-supplier')
    expect(getModule('carton-mark-check').route).toBe('/carton-supplier/carton-mark')
    expect(wrapper.findAllComponents(ModuleCard).find(card => card.props('module').id === 'carton-mark-check')!.get('a.st-row-main').attributes('href')).toBe('/carton-supplier/carton-mark')
    auth.permissions = ['carton_procurement:read', 'carton_mark:read']
    auth.effectiveAccess = []
    await nextTick()
    expect(getModule('carton-supplier').route).toBe('/modules/pmc-warehouse/carton-procurement?factory=huaxing&tab=receipts&receipt_page=supplier')
    expect(getModule('carton-mark-check').route).toBe('/modules/pmc-warehouse/carton-mark-check?factory=huaxing')
    wrapper.unmount()
  })

  it('shows the carton submission entry only for the current factory and accepted department scope', async () => {
    routeState.path = '/modules/pmc-warehouse'
    routeState.params.department = 'pmc-warehouse'
    const pinia = createPinia()
    setActivePinia(pinia)
    useAppStore().setActiveFactory('huaxing')
    const auth = useAuthStore()
    auth.factoryScopes = ['huaxing']
    auth.permissions = ['carton_procurement:special_request_submit']
    auth.authzMode = 'enforce'
    auth.hasEffectiveAccessSnapshot = true
    const grant = { permission_code: 'carton_procurement:special_request_submit', factory_id: 'huaxing', department: 'engineering', effect: 'allow' as const, allowed: true, source_type: 'user_override', source_ids: ['submit'] }
    auth.effectiveAccess = [grant]
    const wrapper = mount(ModuleCenterView, { global: { plugins: [pinia] } })
    const visible = () => wrapper.findAllComponents(ModuleCard).some(card => card.props('module').id === 'carton-procurement')
    expect(visible()).toBe(false)
    auth.effectiveAccess = [{ ...grant, department: 'pmc-warehouse' }]
    await nextTick()
    expect(visible()).toBe(true)
    useAppStore().setActiveFactory('huakang-c')
    await nextTick()
    expect(visible()).toBe(false)
    wrapper.unmount()
  })

  it('registers the 3D printing card only for Huakang A', () => {
    const module = departmentModuleRegistry.production.modules.find(
      (item) => item.id === 'three-d-printing',
    )

    expect(module?.factoryIds).toEqual(['huakang-a'])
    expect(module?.owner).toBe('华康A · 3D部门')
  })

  it('separates shipping from PMC and checks both the active factory and its actual access', async () => {
    expect(departmentModuleRegistry['pmc-warehouse'].modules.map(m => m.id)).not.toContain('shipping-management')
    expect(departmentModuleRegistry.shipping.modules.map(m => m.id)).toEqual(['shipping-management'])
    routeState.path = '/modules/shipping'
    routeState.params.department = 'shipping'
    const pinia = createPinia()
    setActivePinia(pinia)
    const store = useAppStore()
    const wrapper = mount(ModuleCenterView, { global: { plugins: [pinia] } })
    const findCard = () => wrapper.findAllComponents(ModuleCard)
      .find(card => (card.props('module') as EnterpriseModule).id === 'shipping-management')

    const auth = useAuthStore()
    auth.authzMode = 'enforce'
    auth.hasEffectiveAccessSnapshot = true
    const factories = ['huaxing', 'huadeng', 'huakang-a', 'huakang-b', 'huakang-d'] as const
    store.setActiveFactory('huaxing')
    await nextTick()
    expect(findCard()).toBeUndefined()
    auth.effectiveAccess = factories.map(factory_id => ({
      permission_code: 'shipping:read', factory_id, department: 'shipping', effect: 'allow',
      allowed: true, source_type: 'role_binding', source_ids: ['test'],
    }))
    for (const factory of factories) {
      store.setActiveFactory(factory)
      await nextTick()
      const card = findCard()
      expect(wrapper.getComponent(PageHeader).props('title')).toBe('船务部')
      expect(wrapper.text()).not.toContain('PMC / 仓管')
      expect(card!.props('module').stats).not.toContain('暂无本厂数据')
      expect(card, factory).toBeTruthy()
      expect(card!.props('module').title).toBe('船务管理')
      expect(card!.props('module').detailPage).toBe(true)
      expect(card!.props('module').route).toBe(`/modules/shipping/shipping-management?factory=${factory}`)
      expect(card!.get('a.st-row-main').attributes('href')).toBe(`/modules/shipping/shipping-management?factory=${factory}`)
    }

    auth.effectiveAccess.push({ ...auth.effectiveAccess.at(-1)!, effect: 'deny', department: 'pmc-warehouse',
      source_type: 'user_override', allowed: false })
    await nextTick()
    expect(findCard()).toBeUndefined()
    for (const factory of ['huakang-c', 'group'] as const) {
      store.setActiveFactory(factory)
      await nextTick()
      expect(findCard()).toBeUndefined()
    }
    wrapper.unmount()
  })

  it('opens the UV card only for current Huakang A permission and reacts to revocation', async () => {
    routeState.path = '/modules/production'
    routeState.params.department = 'production'
    const pinia = createPinia()
    setActivePinia(pinia)
    const store = useAppStore()
    store.setActiveFactory('huakang-a')
    const wrapper = mount(ModuleCenterView, { global: { plugins: [pinia] } })
    const findCard = () => wrapper.findAllComponents(ModuleCard).find(
      (item) => item.props('module').id === 'uv-printing',
    )
    const card = findCard()!
    expect(card.text()).toContain('权限待开通')
    expect(card.props('module').detailPage).toBe(false)
    expect(card.find('a').exists()).toBe(false)
    expect(card.find('.portal-module-card__children').exists()).toBe(false)
    expect(card.attributes('role')).toBeUndefined()
    expect(card.get('.st-row-main').attributes('role')).toBe('button')
    await card.trigger('click')
    await card.trigger('keydown', { key: 'Enter' })
    await card.trigger('keydown', { key: ' ' })
    expect(routerPushMock).not.toHaveBeenCalled()
    const auth = useAuthStore()
    auth.applySession({
      id: 'uv-user', username: 'uv-user', display_name: 'UV user', roles: [],
      permissions: ['uv_ops:read'], grants: [], factory_scopes: ['huakang-a'],
      department_scopes: ['production'], force_password_change: false,
      profile: {
        primary_factory_id: 'huakang-a', primary_department: 'production',
        position: '', confirmation_status: 'confirmed',
      },
      effective_access: [{
        permission_code: 'uv_ops:read', factory_id: 'huakang-a', department: 'production',
        effect: 'allow', allowed: true, source_type: 'role_binding', source_ids: ['uv'],
      }],
    })
    await nextTick()
    expect(findCard()!.props('module').detailPage).toBe(true)
    expect(findCard()!.find('a').exists()).toBe(true)
    expect(findCard()!.get('a.st-row-main').attributes('href')).toBe('/modules/production/uv-printing/live?factory=huakang-a')
    for (const factory of ['group', 'huaxing', 'huakang-b', 'huakang-c', 'huakang-d', 'huadeng'] as const) {
      store.setActiveFactory(factory)
      await nextTick()
      expect(findCard()).toBeUndefined()
    }
    store.setActiveFactory('huakang-a')
    await nextTick()
    expect(findCard()?.text()).toContain('工作区')
    auth.applySession({ ...auth.currentUser!, permissions: [], effective_access: [] })
    await nextTick()
    expect(findCard()?.text()).toContain('权限待开通')
    expect(findCard()!.find('a').exists()).toBe(false)
    wrapper.unmount()
  })

  it.each(['huaxing', 'huakang-a', 'huakang-b', 'huadeng'] as const)(
    'offers a description without navigation for the production placeholder in %s',
    async (factoryId) => {
      routeState.path = '/modules/production'
      routeState.params.department = 'production'
      const pinia = createPinia()
      setActivePinia(pinia)
      useAppStore().setActiveFactory(factoryId)
      const wrapper = mount(ModuleCenterView, { global: { plugins: [pinia] } })
      const card = wrapper.findAllComponents(ModuleCard).find(
        (item) => item.props('module').id === 'spray-production',
      )!

      expect(card.text()).toContain('待重构')
      expect(card.props('module').detailPage).toBe(false)
      expect(card.find('a').exists()).toBe(false)
      expect(card.find('.portal-module-card__metrics').exists()).toBe(false)
      expect(card.find('.portal-module-card__children').exists()).toBe(false)
      expect(card.attributes('role')).toBeUndefined()
      expect(card.get('.st-row-main').attributes('role')).toBe('button')
      await card.trigger('click')
      await card.trigger('keydown', { key: 'Enter' })
      expect(routerPushMock).not.toHaveBeenCalled()
      wrapper.unmount()
    },
  )

  it('shows the cutting entry only in Huakang C and supports keyboard entry', async () => {
    routeState.params.department = 'production'
    const pinia = createPinia()
    setActivePinia(pinia)
    const store = useAppStore()
    store.setActiveFactory('huakang-c')
    const wrapper = mount(ModuleCenterView, { global: { plugins: [pinia] } })
    const card = wrapper.findAllComponents(ModuleCard).find(item => item.props('module').id === 'cutting')!
    expect(card.props('module').stats).toBe('工作区已开放 · 业务待接入')
    expect(card.get('a.st-row-main').attributes('href')).toBe('/modules/production/cutting?factory=huakang-c')
    for (const factory of ['group', 'huaxing', 'huakang-a', 'huakang-b', 'huakang-d', 'huadeng'] as const) {
      store.setActiveFactory(factory)
      await nextTick()
      expect(wrapper.findAllComponents(ModuleCard).some(item => item.props('module').id === 'cutting')).toBe(false)
    }
    wrapper.unmount()
  })

  it.each(['', 'acceptance-test'])('scopes the acceptance copy marker and entry text to the dedicated production build (%s)', async release => {
    vi.stubEnv('VITE_CUTTING_ACCEPTANCE_RELEASE',release)
    routeState.path='/modules/production';routeState.params.department='production'
    const pinia=createPinia();setActivePinia(pinia)
    const store=useAppStore();store.setActiveFactory('huakang-c')
    const wrapper=mount(ModuleCenterView,{global:{plugins:[pinia]}})
    try {
      const card=wrapper.findAllComponents(ModuleCard).find(card=>card.props('module').id==='cutting')!
      expect(card.props('module').stats).toBe(release?'合成流程已接入 · 正式业务待验收':'工作区已开放 · 业务待接入')
      expect(wrapper.text().includes('独立验收环境 · 数据库副本')).toBe(Boolean(release))
      expect(wrapper.find('[aria-label="合成验收样本"]').exists()).toBe(false)
      store.setActiveFactory('huakang-d');await nextTick()
      expect(wrapper.text()).not.toContain('独立验收环境')
      expect(wrapper.findAllComponents(ModuleCard).some(card=>card.props('module').id==='cutting')).toBe(false)
    } finally {wrapper.unmount();vi.unstubAllEnvs()}
  })
  it('does not display the cutting acceptance notice in another department',()=>{
    vi.stubEnv('VITE_CUTTING_ACCEPTANCE_RELEASE','acceptance-test')
    routeState.params.department='engineering'
    const pinia=createPinia();setActivePinia(pinia);useAppStore().setActiveFactory('huakang-c')
    const wrapper=mount(ModuleCenterView,{global:{plugins:[pinia]}})
    try {expect(wrapper.text()).not.toContain('独立验收环境')} finally {wrapper.unmount();vi.unstubAllEnvs()}
  })

  it('opens both warehouse frameworks only from the explicit Huakang C catalog', async () => {
    routeState.params.department = 'pmc-warehouse'
    const pinia = createPinia()
    setActivePinia(pinia)
    const store = useAppStore()
    store.setActiveFactory('huakang-c')
    const wrapper = mount(ModuleCenterView, { global: { plugins: [pinia] } })
    const warehouseIds = ['fabric-warehouse', 'semi-finished-warehouse']
    for (const id of warehouseIds) {
      const card = wrapper.findAllComponents(ModuleCard).find(item => item.props('module').id === id)!
      expect(card.props('module').stats).toBe(id === 'fabric-warehouse' ? '七个工作区 · 追货与实收入库' : '八个工作区 · 加工流转待接入')
      expect(card.get('a.st-row-main').attributes('href')).toBe(`/modules/pmc-warehouse/${id}?factory=huakang-c`)
    }
    for (const factory of ['group', 'huaxing', 'huakang-a', 'huakang-b', 'huakang-d', 'huadeng'] as const) {
      store.setActiveFactory(factory)
      await nextTick()
      expect(wrapper.findAllComponents(ModuleCard).some(item => warehouseIds.includes(item.props('module').id))).toBe(false)
    }
    wrapper.unmount()
  })

  // Shipping has no Huakang C catalog. Its five factories and denied states are tested above.
  it.each(moduleDepartmentIds.filter(id => id !== 'shipping'))(
    'shares the %s module structure while keeping Huakang C and D routes isolated',
    async (departmentId: ModuleDepartmentId) => {
      routeState.path = `/modules/${departmentId}`
      routeState.params.department = departmentId
      const pinia = createPinia()
      setActivePinia(pinia)
      const store = useAppStore()
      store.setActiveFactory('huakang-c')

      const wrapper = mount(ModuleCenterView, {
        global: {
          plugins: [pinia],
        },
      })
      await nextTick()

      expectCompactDirectory(wrapper)
      expect(wrapper.getComponent(PageHeader).props('title')).toBe(departmentMap[departmentId].name)
      expect(wrapper.get('.st-site').text()).toContain('华康C')

      const huakangCModules = moduleSnapshots(wrapper)
      // This session has no grants for the restricted material, procurement or IQC workspaces.
      const restricted = ['material-planning', 'material-purchasing', 'process-material-dates', 'carton-procurement', 'material-handover', 'supplier-quality']
      const expectedHuakangCModules = departmentModuleRegistry[departmentId].modules
        .filter((module) => !module.factoryIds?.length || module.factoryIds.includes('huakang-c'))
        .filter((module) => !restricted.includes(module.id))
      expect(huakangCModules).toHaveLength(expectedHuakangCModules.length)
      expect(huakangCModules.map(({ id, title, childLabels }) => ({ id, title, childLabels }))).toEqual(
        expectedHuakangCModules.map((module) => ({
          id: module.id,
          title: module.id === 'bom-process' ? '工程 BOM' : module.title,
          childLabels: module.id === 'bom-process' ? ['工程资料']
            : module.id === 'mainland-invoice' ? []
              : module.children.filter(child => departmentId !== 'pmc-warehouse' || module.id !== 'carton-mark-check' || ['客人 Excel', '印刷 PDF', '内容核对'].includes(child.label)).map((child) => child.label),
        })),
      )
      if (departmentId === 'engineering') {
        expect(huakangCModules.find(module => module.id === 'bom-process')).toMatchObject({
          route: undefined, href: undefined, stats: '工程建档 · 审核留存', metrics: [], todos: [],
        })
      }
      expectNoForeignFactoryData(wrapper, huakangCModules, 'huakang-c', '华康C')
      if (departmentId === 'accounting') {
        // Huakang C has an informational card only; no invoice template or action.
        expect(huakangCModules.find(module => module.id === 'mainland-invoice')).toMatchObject({
          stats: '华康 C · 待接入', route: undefined, href: undefined, childLabels: [],
        })
        expect(wrapper.get('[data-route-entry-id="mainland-invoice"]').find('a').exists()).toBe(false)
      }
      if (departmentId === 'pmc-warehouse') {
        const rawMaterialModule = huakangCModules.find((module) => module.id === 'raw-material-management')
        expect(rawMaterialModule?.stats).toBe('华康C · 公共原料资料已接入')
        expect(rawMaterialModule?.metrics).toContainEqual({ label: '原料', value: '共享' })
      }

      store.setActiveFactory('huakang-d')
      await nextTick()

      expect(wrapper.get('.st-site').text()).toContain('华康D')
      expect(wrapper.getComponent(PageHeader).props('title')).not.toContain('华兴')
      const huakangDModules = moduleSnapshots(wrapper)
      // Compare shared entries separately from the two factories' distinct catalogs.
      const cSpecific = ['cutting', 'fabric-warehouse', 'semi-finished-warehouse', 'material-handover', 'bom-process', 'mainland-invoice']
      const dSpecific = ['bom-process', 'mainland-invoice']
      expect(sharedStructure(huakangDModules.filter(module => !dSpecific.includes(module.id))))
        .toEqual(sharedStructure(huakangCModules.filter(module => !cSpecific.includes(module.id))))
      if (departmentId === 'accounting') {
        const invoice = wrapper.get('[data-route-entry-id="mainland-invoice"]')
        expect(invoice.text()).toContain('权限待开通')
        expect(invoice.find('a').exists()).toBe(false)
      }
      if (departmentId === 'engineering') {
        const generic = departmentModuleRegistry.engineering.modules.find(module => module.id === 'bom-process')!
        expect(huakangDModules.find(module => module.id === generic.id)).toMatchObject({
          title: generic.title, route: '/modules/engineering/bom-process?factory=huakang-d',
          childLabels: generic.children.map(child => child.label),
          metrics: generic.statusMetrics.map(({ label }) => ({ label, value: '—' })), todos: [],
        })
      }
      expectNoForeignFactoryData(wrapper, huakangDModules, 'huakang-d', '华康D')
      if (departmentId === 'pmc-warehouse') {
        const rawMaterialModule = huakangDModules.find((module) => module.id === 'raw-material-management')
        expect(rawMaterialModule?.stats).toBe('华康D · 公共原料资料已接入')
        expect(rawMaterialModule?.metrics).toContainEqual({ label: '原料', value: '共享' })
      }

      store.setActiveFactory('huakang-c')
      await nextTick()

      const restoredHuakangCModules = moduleSnapshots(wrapper)
      expect(restoredHuakangCModules).toEqual(huakangCModules)
      expectFactoryScopedRoutes(restoredHuakangCModules, 'huakang-c')

      wrapper.unmount()
    },
  )
})
