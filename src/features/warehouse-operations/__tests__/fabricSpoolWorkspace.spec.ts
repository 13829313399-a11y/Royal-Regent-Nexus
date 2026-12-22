import { ref } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import { inventorySearchKey } from '../inventorySearch'
import { flushPromises, mount, DOMWrapper, type VueWrapper } from '@vue/test-utils'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import FabricSpoolWorkspace from '../FabricSpoolWorkspace.vue'

const api = vi.hoisted(() => ({ load: vi.fn(), save: vi.fn() }))
vi.mock('@/api/fabricSpoolFlow', () => ({ flowApi: api }))
vi.mock('@/stores/auth', () => ({ useAuthStore: () => ({ currentUser: { id: 'keeper-test' } }) }))
const stock = { received: 100, issued: 60, collected: 40, sent_back: 10, full: 40, outside: 20, empty: 30, due: 90, variance: 0 }
const supplier = { ...stock, account: 's1', supplier: '甲厂' }
const data = { totals: stock, can_operate: true, revision: 4, business_date: '2026-07-21', suppliers: [supplier],
  recipients: [{ ...supplier, recipient: '车缝组', account: 'r1' }],
  entries: [{ id: 'EMPTY-x', kind: 'COLLECT', label: '收回空筒', reversible: true, business_date: '2026-07-21',
    recipient_account: 'r1', supplier_account: 's1', supplier: '甲厂', recipient: '车缝组', quantity: 40 }] }
let wrapper: VueWrapper
const search = ref('')
const body = () => new DOMWrapper(document.body)
async function open(can_operate = true) {
  api.load.mockResolvedValue({ ...data, can_operate, can_correct: can_operate })
  search.value = ''
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/:pathMatch(.*)*', component: { template: '<div />' } }] })
  await router.push('/')
  wrapper = mount(FabricSpoolWorkspace, { props: { factoryId: 'huakang-c' }, attachTo: document.body,
    global: { plugins: [router], provide: { [inventorySearchKey as symbol]: { search, active: ref(true), submitted: ref(0) } } } })
  await flushPromises()
}
async function click(label: string) {
  await body().findAll('button').find(button => button.text() === label)!.trigger('click')
  await flushPromises()
}
async function submit() {
  await body().get('form').trigger('submit')
  await flushPromises()
}
beforeEach(() => { vi.resetAllMocks() })
it('links to the current factory spool month report between refresh and export even in read-only mode', async () => {
  await open(false)
  const actions = wrapper.get('.core-bar .core-buttons')
  expect(actions.findAll('button,a').map(element => element.text())).toEqual(['刷新', '线筒月报', '导出全账'])
  expect(actions.get('a').attributes('href')).toBe('/modules/pmc-warehouse/fabric-warehouse/closing?factory=huakang-c&view=spool-monthly')
})
afterEach(() => { wrapper.unmount(); sessionStorage.removeItem('fabric-empty:huakang-c:keeper-test') })

it('按领用方登记实交数，防止超收，重复请求使用原交接号', async () => {
  await open()
  await click('领用方往来')
  await click('收回空筒')
  const qty = body().get('[aria-label="本次筒数"]')
  await qty.setValue('21')
  await submit()
  expect(api.save).not.toHaveBeenCalled()
  await qty.setValue('12')
  expect(body().text()).toContain('登记后剩余 8 筒')
  api.save.mockRejectedValueOnce(new Error('lost response'))
  await submit()
  expect(api.save).toHaveBeenCalledWith(expect.objectContaining({ account: 'r1', quantity: 12, action: 'COLLECT', revision: 4 }))
  await submit()
  expect(api.save.mock.calls[1]![0]).toEqual(api.save.mock.calls[0]![0])
  expect(api.load).toHaveBeenCalledTimes(2)
})
it('只能以可退空筒为上限，按供线方退供', async () => {
  await open()
  await click('退给供应商')
  expect(body().text()).toContain('可退供 30 筒')
  await body().get('[aria-label="本次筒数"]').setValue('18')
  await submit()
  expect(api.save).toHaveBeenCalledWith(expect.objectContaining({ account: 's1', quantity: 18, action: 'SEND_BACK' }))
})
it('原交接冲销须说明原因且锁定筒数和对象', async () => {
  await open()
  await click('收发流水')
  await click('冲销')
  expect(body().get('form').text()).toContain('原交接数量')
  expect(body().get('select').text()).not.toContain('20 筒')
  expect(body().get('[aria-label="本次筒数"]').attributes('readonly')).toBeDefined()
  await submit()
  expect(api.save).not.toHaveBeenCalled()
  await body().get('input[placeholder="填写冲销原因"]').setValue('重复录入')
  await submit()
  expect(api.save).toHaveBeenCalledWith(expect.objectContaining({ account: 'r1', quantity: 40, reverse_id: 'EMPTY-x', note: '重复录入' }))
})
it('只读角色不能交接或冲销', async () => {
  await open(false)
  expect(wrapper.findAll('button').some(button => button.text() === '退给供应商')).toBe(false)
  await click('收发流水')
  expect(wrapper.findAll('button').some(b => b.text() === '冲销')).toBe(false)
  await click('明细')
  expect(body().get('[role="dialog"]').text()).toContain('车缝组')
  expect(api.save).not.toHaveBeenCalled()
})

it('明细弹窗保留整批交接依据，已冲销的原单显示原因且不再提供冲销', async () => {
  const original = { ...data.entries[0], reversible: false, actor: '张三', source_no: 'batch-123456789',
    occurred_at: '2026-07-21T09:10:00+08:00', balance: 90, note: '交接单第七行' }
  api.load.mockResolvedValueOnce({ ...data, can_correct: true, entries: [original,
    { ...original, id: 'EMPTY-rev', original_id: original.id, note: '重复录入', quantity: -40 }] })
  await open()
  await click('收发流水')
  expect(wrapper.findAll('button').some(b => b.text() === '冲销')).toBe(false)
  await click('明细')
  const dialog = body().get('[role="dialog"]')
  for (const field of ['车缝组', '甲厂', '张三', '09:10', '90 筒', '交接单第七行', 'batch-123456789', '重复录入', 'EMPTY-rev'])
    expect(dialog.text()).toContain(field)
  await dialog.get('[aria-label="关闭流水明细"]').trigger('click')
  await flushPromises()
  expect(body().find('[role="dialog"]').exists()).toBe(false)
  expect(api.save).not.toHaveBeenCalled()
})

it('盘盈多出的空筒不允许超额退供', async () => {
  api.load.mockResolvedValueOnce({ ...data, suppliers: [{ ...supplier, due: 10, empty: 11 }] })
  await open()
  expect(wrapper.text()).toContain('多出 1 筒')
  expect(wrapper.get('.core-list').text()).toContain('可退 10 筒')
  await click('退给供应商')
  expect(body().text()).toContain('可退供 10 筒')
  await body().get('[aria-label="本次筒数"]').setValue('11')
  await submit()
  expect(api.save).not.toHaveBeenCalled()
})

it('各往来页只显示当前可办的交接，移除逐行流水入口', async () => {
  await open()
  expect(wrapper.get('nav').text()).not.toContain('空筒库存')
  for (const [label, action] of [['供应商往来', '退给供应商'], ['领用方往来', '收回空筒']] as const) {
    await click(label)
    expect(wrapper.get('[aria-label="空筒交接"]').findAll('button').map(b => b.text())).toEqual([action])
    expect(wrapper.get('.core-list').text()).not.toContain('操作')
    expect(wrapper.get('.core-list').findAll('button').some(b => b.text() === '流水')).toBe(false)
  }
  expect(api.save).not.toHaveBeenCalled()
})

it('只带入勾选的领用方与供线方，逐笔限额，整批一次提交，断线重试保持原单', async () => {
  const recipients = [
    { ...supplier, account: 'r1', recipient: '外发加工三组', outside: 110 },
    { ...supplier, account: 'r2', recipient: '样板房', supplier: '乙厂', outside: 40 },
    { ...supplier, account: 'r3', recipient: '样板房', supplier: '丙厂', outside: 16 },
  ]
  api.load.mockResolvedValueOnce({ ...data, recipients })
  await open()
  await click('领用方往来')
  for (const name of ['外发加工三组 · 甲厂', '样板房 · 乙厂']) {
    await wrapper.get('[aria-label="选择' + name + '"]').setValue(true)
  }
  expect(wrapper.get('[role=status]').text()).toContain('150 筒')
  await click('收回空筒（2）')
  expect(body().get('form').find('select').exists()).toBe(false)
  expect(body().get('form').text()).not.toContain('丙厂')
  const inputs = body().findAll('input[inputmode=numeric]')
  expect(inputs).toHaveLength(2)
  await inputs[0]!.setValue('80')
  await submit()
  await inputs[1]!.setValue('41')
  await submit()
  expect(api.save).not.toHaveBeenCalled()
  await inputs[1]!.setValue('30')
  api.save.mockRejectedValueOnce(new Error('lost response'))
  await submit()
  expect(api.save).toHaveBeenCalledTimes(1)
  expect(api.save).toHaveBeenCalledWith(expect.objectContaining({ action: 'COLLECT', revision: 4,
    lines: [{ account: 'r1', quantity: 80 }, { account: 'r2', quantity: 30 }] }))
  await submit()
  expect(api.save.mock.calls[1]![0]).toEqual(api.save.mock.calls[0]![0])
  expect(wrapper.text()).toContain('已收回空筒 110 筒')
  expect(wrapper.text()).not.toContain('已选')
})

it('退供只列可退行，逐行按空筒和欠筒取小值，余额冲突后保留输入重核', async () => {
  const suppliers = [supplier, { ...supplier, account: 's2', supplier: '乙厂', due: 6 },
    { ...supplier, account: 's3', supplier: '丙厂', empty: 0 }]
  api.load.mockResolvedValueOnce({ ...data, suppliers })
  await open()
  await wrapper.get('[aria-label="全选筛选结果"]').setValue(true)
  expect(wrapper.text()).toContain('1 条无可交接余额')
  await click('退给供应商（2）')
  const inputs = body().findAll('input[inputmode=numeric]')
  expect(inputs).toHaveLength(2)
  await inputs[0]!.setValue('15')
  await inputs[1]!.setValue('7')
  await submit()
  expect(api.save).not.toHaveBeenCalled()
  await inputs[1]!.setValue('6')
  api.save.mockRejectedValueOnce({ isAxiosError: true, response: { status: 409, data: { detail: '余额变化' } } })
  api.load.mockResolvedValueOnce({ ...data, revision: 5, suppliers: [supplier, { ...suppliers[1], due: 3 }] })
  await submit()
  expect((inputs[0]!.element as HTMLInputElement).value).toBe('15')
  await submit()
  expect(api.save).toHaveBeenCalledTimes(1)
  await inputs[1]!.setValue('3')
  await submit()
  expect(api.save).toHaveBeenLastCalledWith(expect.objectContaining({ action: 'SEND_BACK', revision: 5,
    lines: [{ account: 's1', quantity: 15 }, { account: 's2', quantity: 3 }] }))
})

it('供应商往来可以单独查仓内有空筒、可退和盘差，含已结清但仍有空筒的供应商', async () => {
  const extra = { ...supplier, account: 's2', supplier: '乙厂', due: 0, empty: 1 }
  const none = { ...supplier, account: 's3', supplier: '丙厂', empty: 0 }
  api.load.mockResolvedValueOnce({ ...data, suppliers: [supplier, extra, none] })
  await open()
  const filter = wrapper.findAllComponents({ name: 'FabricSpoolFilter' })[1]!
  async function names(status: string) {
    expect(filter.props('options')).toContain(status)
    filter.vm.$emit('update:modelValue', [status])
    await flushPromises()
    return wrapper.findAll('.core-object b').map(b => b.text())
  }
  expect(await names('仓内有空筒')).toEqual(['甲厂', '乙厂'])
  expect(await names('有空筒可退')).toEqual(['甲厂'])
  expect(await names('有盘差待核对')).toEqual(['乙厂'])
})

it('先展示供应商，统一使用顶部搜索，切换账簿仍按关键字核对', async () => {
  await open()
  expect(wrapper.get('nav button[aria-pressed=true]').text()).toBe('供应商往来')
  expect(wrapper.find('input[type=search]').exists()).toBe(false)
  search.value = '乙厂'
  await flushPromises()
  expect(wrapper.text()).toContain('没有匹配的往来对象')
  await click('领用方往来')
  expect(wrapper.text()).toContain('没有匹配的往来对象')
  await click('重置筛选')
  expect(search.value).toBe('')
  expect(wrapper.text()).toContain('车缝组')
  search.value = 'EMPTY-x'
  await flushPromises()
  expect(wrapper.text()).toContain('车缝组')
})

it('只合计当前可见的勾选行，查看所选流水不触发交接', async () => {
  const extra = { ...supplier, account: 's2', supplier: '乙厂', due: 6 }
  api.load.mockResolvedValueOnce({ ...data, suppliers: [supplier, extra] })
  await open()
  await wrapper.get('[aria-label="全选筛选结果"]').setValue(true)
  expect(wrapper.text()).toContain('已选 2 条')
  expect(wrapper.text()).toContain('96 筒')
  search.value = '乙厂'
  await flushPromises()
  expect(wrapper.text()).toContain('已选 1 条')
  expect(wrapper.get('[role=status]').text()).toContain('可退空筒 6 筒')
  await click('查看所选流水')
  expect(wrapper.text()).toContain('没有符合条件的收发流水')
  await click('已限定 1 条往来 · 取消限定')
  expect(wrapper.get('.core-moves').text()).toContain('明细')
  expect(api.save).not.toHaveBeenCalled()
})

it('同一筛选条件支持多选，不同条件同时生效', async () => {
  const extras = ['乙厂','丙厂'].map((name,i) => ({ ...supplier, supplier:name, account: 'extra' + i, due:0, empty:0 }))
  api.load.mockResolvedValueOnce({ ...data, suppliers: [supplier,...extras] })
  await open()
  const filters = wrapper.findAllComponents({ name: 'FabricSpoolFilter' })
  filters[0]!.vm.$emit('update:modelValue', ['甲厂','乙厂'])
  await flushPromises()
  expect(wrapper.findAll('.core-object')).toHaveLength(2)
  filters[1]!.vm.$emit('update:modelValue', ['已结清'])
  await flushPromises()
  expect(wrapper.findAll('.core-object')).toHaveLength(1)
  expect(wrapper.get('.core-object').text()).toContain('乙厂')
})
