import { flushPromises, shallowMount } from '@vue/test-utils'
import { ref } from 'vue'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import MemberDirectoryEntry from '@/components/directory/MemberDirectoryEntry.vue'
import TopBar from '@/components/layout/TopBar.vue'
import { factoryContexts, productionFactoryContextIds } from '@/data/enterpriseMock'
import { useAppStore } from '@/stores/app'
import { registerFactoryChangeGuard } from '@/lib/factoryChangeGuard'
import { auroraKey } from '@/components/aurora/scope'
import { useWorkCenterStore } from '@/stores/workCenter'
import { entry } from '@/features/work-center/__tests__/fixtures'

const routeState = vi.hoisted(() => ({
  path: '/modules/engineering',
  name: 'modules-department',
  params: { department: 'engineering' },
  query: { layout: 'cards', factory: 'huaxing' } as Record<string, string>,
}))
const routerReplaceMock = vi.hoisted(() => vi.fn())

vi.mock('vue-router', () => ({
  RouterLink: {
    name: 'RouterLink',
    props: ['to'],
    template: '<a><slot /></a>',
  },
  useRoute: () => routeState,
  useRouter: () => ({
    replace: routerReplaceMock,
  }),
}))

describe('TopBar factory switcher', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    routerReplaceMock.mockReset()
    routerReplaceMock.mockResolvedValue(undefined)
    routeState.path = '/modules/engineering'
    routeState.name = 'modules-department'
    routeState.query = { layout: 'cards', factory: 'huaxing' }
  })

  it('includes Huakang C and D in the complete production factory list', () => {
    const physicalFactoryIds = factoryContexts
      .filter((factory) => factory.id !== 'group')
      .map((factory) => factory.id)

    expect(productionFactoryContextIds).toEqual(physicalFactoryIds)
    expect(productionFactoryContextIds).toContain('huakang-c')
    expect(productionFactoryContextIds).toContain('huakang-d')
  })

  it('offers a compact factory selector on the Sales module portal', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    routeState.path = '/modules/sales-business'
    const store = useAppStore()
    store.setActiveFactory('group')
    const wrapper = shallowMount(TopBar, { props: { homeScope: 'department' }, global: { plugins: [pinia] } })
    try {
      const select = wrapper.get('select[aria-label="当前厂区"]')
      expect(select.findAll('option')).toHaveLength(factoryContexts.length)
      await select.setValue('huakang-c')
      expect(store.activeFactoryId).toBe('huakang-c')
      expect(routerReplaceMock).toHaveBeenCalledWith(expect.objectContaining({
        path: routeState.path, query: expect.objectContaining({ factory: 'huakang-c' }),
      }))
    } finally { wrapper.unmount() }
  })
  it.each([true, false])('keeps dirty worksheet mounted when factory change is cancelled (query=%s)', async (hasQuery) => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const store = useAppStore()
    store.setActiveFactory('huaxing')
    routeState.path = '/online-documents'
    routeState.query = hasQuery ? { factory: 'huaxing' } : {}
    const unregister = registerFactoryChangeGuard(() => false)
    const wrapper = shallowMount(TopBar, { global: { plugins: [pinia] } })
    try {
      await wrapper.get('button[aria-label="切换至华登"]').trigger('click')
      expect(store.activeFactoryId).toBe('huaxing')
      expect(routerReplaceMock).not.toHaveBeenCalled()
    } finally { unregister(); wrapper.unmount() }
  })

  it('places the member directory in the global header with the current scope', () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const store = useAppStore()
    store.setActiveFactory('huakang-b')
    store.setActiveDepartment('qc')

    const wrapper = shallowMount(TopBar, {
      global: {
        plugins: [pinia],
        stubs: {
          AccountMenu: true,
          NotificationCenter: true,
          RouteLoadingBar: true,
        },
      },
    })

    const entry = wrapper.getComponent(MemberDirectoryEntry)
    expect(wrapper.find('[data-testid="topbar-member-directory-slot"]').exists()).toBe(true)
    expect(entry.props('currentFactoryId')).toBe('huakang-b')
    expect(entry.props('currentDepartment')).toBe('qc')
  })

  it.each([
    ['huakang-c', '华康C'],
    ['huakang-d', '华康D'],
  ] as const)('switches to %s and synchronizes the route factory query', async (factoryId, factoryLabel) => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const store = useAppStore()
    const wrapper = shallowMount(TopBar, {
      global: {
        plugins: [pinia],
        stubs: {
          AccountMenu: true,
          NotificationCenter: true,
          RouteLoadingBar: true,
        },
      },
    })

    await wrapper.get(`button[aria-label="切换至${factoryLabel}"]`).trigger('click')

    expect(store.activeFactoryId).toBe(factoryId)
    expect(store.activeProductionFactory.id).toBe(factoryId)
    expect(routerReplaceMock).toHaveBeenCalledTimes(1)
    expect(routerReplaceMock).toHaveBeenCalledWith(expect.objectContaining({
      query: {
        layout: 'cards',
        factory: factoryId,
      },
    }))
  })

  it.each([true, false])('keeps a manual dashboard switch consistent with an existing factory query: %s', async (hasQuery) => {
    const pinia = createPinia()
    setActivePinia(pinia)
    routeState.path = '/'
    routeState.query = hasQuery ? { factory: 'huakang-a' } : {}
    const store = useAppStore()
    store.setRequestedFactoryContext(routeState.query.factory)
    store.syncAuthenticatedFactoryContext({ userId: 'a', primaryFactoryId: 'huakang-a' })
    const wrapper = shallowMount(TopBar, { global: { plugins: [pinia] } })
    await wrapper.get('button[aria-label="切换至华登"]').trigger('click')
    expect(store.activeFactoryId).toBe('huadeng')
    if (hasQuery) {
      expect(routerReplaceMock).toHaveBeenCalledWith(expect.objectContaining({ path: '/', query: { factory: 'huadeng' } }))
    } else {
      expect(routerReplaceMock).not.toHaveBeenCalled()
      store.syncAuthenticatedFactoryContext({ userId: 'a', primaryFactoryId: 'huakang-a' })
      expect(store.activeFactoryId).toBe('huadeng')
    }
    wrapper.unmount()
  })

  it.each([false, true])('switches the work-center filter and preserves only a matching detail (%s)', async (matchesFactory) => {
    routeState.path = '/notifications'
    routeState.name = 'notification-center'
    const filters = { view: 'todo', q: '模具', module: 'molding', due: 'today', unread: '1', sort: 'latest' }
    routeState.query = { ...filters, cursor: 'old-page', entry: 'selected' }
    const store = useAppStore()
    store.setActiveFactory('huakang-b')
    useWorkCenterStore().selected = {
      ...entry('selected'), source_factory: { id: 'huakang-a', label: '华康A' },
      execution_factory: matchesFactory ? { id: 'huakang-b', label: '华康B' } : null,
    }
    const wrapper = shallowMount(TopBar, {
      props: { homeScope: 'work-center' }, global: { provide: { [auroraKey as symbol]: ref(true) } },
    })
    try {
      expect(routerReplaceMock).not.toHaveBeenCalled()
      await wrapper.get('button[aria-label="切换至华康B"]').trigger('click')
      await flushPromises()
      expect(store.activeFactoryId).toBe('huakang-b')
      const query = { ...filters, factory: 'huakang-b', cursor: undefined, entry: matchesFactory ? 'selected' : undefined }
      expect(routerReplaceMock).toHaveBeenLastCalledWith(expect.objectContaining({ path: '/notifications', query }))
      routeState.query = { ...filters, factory: 'huakang-b', ...(matchesFactory ? { entry: 'selected' } : {}) }
      await wrapper.get('button[aria-label="切换至集团"]').trigger('click')
      await flushPromises()
      expect(store.activeFactoryId).toBe('group')
      expect(routerReplaceMock).toHaveBeenLastCalledWith(expect.objectContaining({ path: '/notifications', query: { ...query, factory: undefined } }))
    } finally { wrapper.unmount() }
  })

  it('respects the guard before changing a work-center factory or its address', async () => {
    routeState.path = '/notifications'
    routeState.name = 'notification-center'
    routeState.query = { view: 'todo', entry: 'current' }
    const unregister = registerFactoryChangeGuard(() => false)
    const wrapper = shallowMount(TopBar, {
      props: { homeScope: 'work-center' }, global: { provide: { [auroraKey as symbol]: ref(true) } },
    })
    try {
      await wrapper.get('button[aria-label="切换至华康B"]').trigger('click')
      expect(useAppStore().activeFactoryId).toBe('group')
      expect(routerReplaceMock).not.toHaveBeenCalled()
    } finally { unregister(); wrapper.unmount() }
  })

  it.each([
    ['messages', '/messages', { conversation: 'thread', factory: 'huakang-a' }],
    ['people-directory', '/people', { org_unit_id: 'huakang-c', q: '工程' }],
    ['my-space', '/me', { section: 'appreciations', item: 'item-1' }],
  ])('changes the %s capsule without redirecting or changing page filters', async (name, path, query) => {
    routeState.path = path
    routeState.name = name
    routeState.query = { ...query } as Record<string, string>
    const store = useAppStore()
    const wrapper = shallowMount(TopBar, {
      props: { homeScope: 'collaboration' }, global: { provide: { [auroraKey as symbol]: ref(true) } },
    })
    try {
      await wrapper.get('button[aria-label="切换至华康B"]').trigger('click')
      expect(store.activeFactoryId).toBe('huakang-b')
      expect(wrapper.getComponent(MemberDirectoryEntry).props('currentFactoryId')).toBe('huakang-b')
      expect(routeState.query).toEqual(query)
      expect(routerReplaceMock).not.toHaveBeenCalled()
    } finally { wrapper.unmount() }
  })
})
