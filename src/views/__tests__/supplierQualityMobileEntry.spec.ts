import { flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { reactive } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import { expect, it, vi } from 'vitest'
import SupplierQualityView from '@/views/SupplierQualityView.vue'
import { useAppStore } from '@/stores/app'

const auth = reactive({
  currentUser: { id: 'employee', identity: { effective_context_key: 'initial', server_now: 0 } },
  authorizationVersion: 1,
  can: (_permission: string, factory: string) => factory === 'huakang-b',
})
const get = vi.fn()
vi.mock('@/stores/auth', () => ({ useAuthStore: () => auth }))
vi.mock('@/lib/http', () => ({ http: { get: (...args: unknown[]) => get(...args) } }))

it('opens a deep arrival only after the explicit factory grant, never under a fallback factory', async () => {
  const router = createRouter({ history: createMemoryHistory(), routes: [{
    path: '/supplier-quality/:client(mobile)?', name: 'supplier-quality', component: SupplierQualityView,
  }] })
  await router.push('/supplier-quality/mobile?factory=huakang-b&supplier=2&record=sim09201')
  get.mockImplementation(async (path: string) => path.endsWith('/mobile-factories')
    ? { data: { factories: ['huakang-b'] } } : { data: { base: path.replace(/entry$/, '') } })
  const wrapper = mount(SupplierQualityView, { global: { plugins: [createPinia(), router] } })
  try {
    await flushPromises()
    expect(wrapper.get('iframe').attributes('src')).toMatch(/huakang-b\/mobile\/records\.html#2\/sim09201$/)
    await router.push('/supplier-quality/mobile?factory=huaxing&supplier=2&record=sim09201')
    await flushPromises()
    expect(wrapper.find('iframe').exists()).toBe(false)
    expect(wrapper.text()).toContain('未获评分授权')
    await wrapper.get('select').setValue('huakang-b')
    await flushPromises()
    expect(router.currentRoute.value.query).toEqual({ factory: 'huakang-b' })
    expect(wrapper.get('iframe').attributes('src')).toMatch(/huakang-b\/mobile\/$/)
  } finally {
    wrapper.unmount()
  }
})

it('keeps board mode but clears factory-local IDs when switching factory', async () => {
  const router = createRouter({ history: createMemoryHistory(), routes: [{
    path: '/supplier-quality', name: 'supplier-quality', component: SupplierQualityView,
  }] })
  await router.push('/supplier-quality?view=board&factory=huaxing&supplier=2&record=sim09201')
  const pinia = createPinia()
  const app = useAppStore(pinia)
  app.setActiveFactory('huaxing')
  router.beforeEach(to => { if (to.query.factory === 'huakang-b') app.setActiveFactory('huakang-b') })
  get.mockImplementation(async (path: string) => ({ data: { base: path.replace(/entry$/, '') } }))
  const wrapper = mount(SupplierQualityView, { global: { plugins: [pinia, router] } })
  try {
    await wrapper.get('select').setValue('huakang-b')
    await flushPromises()
    expect(router.currentRoute.value.query).toEqual({ view: 'board', factory: 'huakang-b' })
    expect(wrapper.get('iframe').attributes('src')).toMatch(/huakang-b\/web\/$/)
  } finally {
    wrapper.unmount()
  }
})

it('rechecks timed grants at their boundary without interrupting a normal session refresh', async () => {
  const router = createRouter({ history: createMemoryHistory(), routes: [{
    path: '/supplier-quality/:client(mobile)?', name: 'supplier-quality', component: SupplierQualityView, meta: { fullPage: true },
  }] })
  await router.push('/supplier-quality/mobile')
  let factories = ['huaxing', 'huakang-a']
  get.mockImplementation(async (path: string) => path.endsWith('/mobile-factories')
    ? { data: { factories } } : { data: { base: path.replace(/entry$/, '') } })
  const pinia = createPinia()
  const wrapper = mount(SupplierQualityView, { global: { plugins: [pinia, router] } })
  try {
    expect(router.currentRoute.value.meta.fullPage).toBe(true)
    const app = useAppStore(pinia)
    app.setActiveFactory('huakang-a') // Background sync while the list loads.
    await flushPromises()
    expect(wrapper.find('iframe').exists()).toBe(false)
    app.setActiveFactory('huaxing') // Even an authorized global scope is not an IQC choice.
    await flushPromises()
    expect(wrapper.find('iframe').exists()).toBe(false)
    await wrapper.get('select').setValue('huakang-a')
    await flushPromises()
    const frame = wrapper.get('iframe').element
    expect(frame.getAttribute('src')).toContain('/huakang-a/')
    expect(wrapper.element).toBe(frame)
    const count = get.mock.calls.length
    auth.currentUser.identity.server_now++
    await flushPromises()
    expect(get).toHaveBeenCalledTimes(count)
    expect(wrapper.get('iframe').element).toBe(frame)

    let deliverStale!: (reply: unknown) => void
    get.mockImplementationOnce(() => new Promise(resolve => { deliverStale = resolve }))
    auth.currentUser.identity.effective_context_key = 'grant-expiring'
    await flushPromises()
    expect(wrapper.find('iframe').exists()).toBe(false)
    factories = ['huaxing']
    auth.currentUser.identity.effective_context_key = 'grant-expired'
    await flushPromises()
    deliverStale({ data: { factories: ['huakang-a'] } })
    await flushPromises()
    expect(wrapper.get('iframe').attributes('src')).toContain('/huaxing/')
    expect(wrapper.find('select').exists()).toBe(false)

    factories = ['huaxing', 'huadeng']
    auth.currentUser.identity.effective_context_key = 'new-grant-effective'
    await flushPromises()
    expect(wrapper.find('iframe').exists()).toBe(false)
    expect(wrapper.get('select').text()).toContain('华登')
  } finally {
    wrapper.unmount()
  }
})
