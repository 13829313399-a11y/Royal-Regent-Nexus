import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { reactive, ref } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import View from '../FabricSpoolMonthly.vue'
import { monthlySearchKey } from '../inventorySearch'

const api = vi.hoisted(() => ({ monthly: vi.fn(), downloadMonth: vi.fn() }))
vi.mock('@/api/fabricSpoolFlow', () => ({ flowApi: api }))
const auth = reactive({ currentUser: { id: 'warehouse' }, authorizationVersion: 1 })
vi.mock('@/stores/auth', () => ({ useAuthStore: () => auth }))
const search = ref(''), submitted = ref(0)
const group = (name: string, opening: number, increase: number, decrease: number, closing: number) => {
  const totals = { opening, increase, decrease, closing }
  return { rows: [{ ...totals, account: name || 'A', supplier: '甲线厂', recipient: name }], totals }
}
const sample = (month: string, term = '') => ({
  month, search: term, revision: 8,
  suppliers: group('', 70, 50, 20, 100), recipients: group('车缝一组', 20, 20, 15, 25),
})
let wrapper: VueWrapper
const button = (text: string) => wrapper.findAll('button').find(b => b.text() === text)!
async function open() {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/:pathMatch(.*)*', component: View }],
  })
  await router.push('/?factory=huakang-c')
  wrapper = mount(View, { global: { plugins: [router], provide: {
    [monthlySearchKey as symbol]: { search, submitted, active: ref(true) },
  } } })
  await flushPromises()
  return router
}
beforeEach(() => {
  vi.resetAllMocks()
  search.value = ''
  submitted.value = 0
  api.monthly.mockImplementation(async (_factory, month, term) => sample(month, term))
})
afterEach(() => { wrapper.unmount(); vi.restoreAllMocks() })

it('keeps both balances separate and exports the displayed month, query and revision', async () => {
  vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:spools')
  const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
  api.downloadMonth.mockResolvedValue(new Blob(['xlsx']))
  await open()
  await wrapper.get('input[type=month]').setValue('2026-01')
  await wrapper.get('[aria-label="上个月"]').trigger('click')
  await flushPromises()
  expect(api.monthly).toHaveBeenLastCalledWith('huakang-c', '2025-12', '')
  expect(wrapper.findAll('tfoot').map(row => row.text())).toEqual(['合计705020100', '合计20201525'])
  expect(wrapper.get('a').attributes('href')).toContain('inventory?factory=huakang-c&view=spools')
  search.value = ' 甲线厂 '
  await flushPromises()
  expect(button('导出月报').attributes('disabled')).toBeDefined()
  submitted.value++
  await flushPromises()
  await button('导出月报').trigger('click')
  await flushPromises()
  expect(api.downloadMonth).toHaveBeenCalledWith('huakang-c', sample('2025-12', '甲线厂'))
  expect(click).toHaveBeenCalledOnce()
  expect(wrapper.text()).not.toMatch(/锁月|金额|确认对账/)
})

it('drops stale responses and clears data on a factory change', async () => {
  let resolve!: (data: ReturnType<typeof sample>) => void
  api.monthly.mockImplementationOnce(() => new Promise(done => { resolve = done }))
  const router = await open()
  await wrapper.get('input[type=month]').setValue('2025-09')
  await flushPromises()
  resolve({ ...sample('2025-08'), suppliers: group('', 0, 999, 0, 999) })
  await flushPromises()
  expect(wrapper.text()).not.toContain('999')
  expect(wrapper.findAll('table')).toHaveLength(2)
  await router.push('/?factory=huakang-a')
  await flushPromises()
  expect(wrapper.find('table').exists()).toBe(false)
  expect(api.monthly).toHaveBeenCalledTimes(2)
})

it('requires refresh when movements change before export', async () => {
  api.downloadMonth.mockRejectedValue({ isAxiosError: true, response: { status: 409 } })
  await open()
  await button('导出月报').trigger('click')
  await flushPromises()
  expect(wrapper.get('[role=alert]').text()).toContain('刷新月报')
  await button('刷新').trigger('click')
  await flushPromises()
  expect(wrapper.find('[role=alert]').exists()).toBe(false)
})
