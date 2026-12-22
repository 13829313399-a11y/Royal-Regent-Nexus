vi.mock('@/stores/auth', () => ({ useAuthStore: () => ({ currentUser: { id: 'keeper' }, authorizationVersion: 0 }) }))
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { DOMWrapper, flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { ref } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import Workspace from '../FabricProcurementWorkspace.vue'
import Dialog from '../FabricBatchReceiptDialog.vue'
import DateRangeFilter from '@/components/DateRangeFilter.vue'
import { purchaseSearchKey } from '../purchaseSearch'
import type { PurchaseDetail } from '@/api/fabricProcurement'

const api = vi.hoisted(() => ({ checkRolls: vi.fn(), receiveBatch: vi.fn() }))
const sourceApi = vi.hoisted(() => ({ groups: vi.fn(), lines: vi.fn(), detail: vi.fn(), imports: vi.fn() }))
vi.mock('@/api/fabricReceiving', () => ({ fabricReceivingApi: api, materialCategoryLabels: { FABRIC: '布料', ACCESSORY: '辅料', THREAD: '线' } }))
vi.mock('@/api/fabricProcurement', () => ({ fabricProcurementApi: sourceApi }))
const source = (id: string, unit = '码', category: 'FABRIC' | 'ACCESSORY' = 'FABRIC'): PurchaseDetail => ({ id, revision: 2, receipt_count: 0, can_receive: true,
  material_category: category, warehouse_received_quantity: '0', warehouse_outstanding_quantity: id === 'L1' ? '5' : null,
  facts: { order_no: `PO-${id}`, material_code: id, material_name: `物料${id}`, supplier: '供应商', unit, source_category: 'PURCHASE', production_no: 'P1', style_no: 'ST1',
    status: 'PENDING', source_line_id: id, plan_no: '', old_material_code: '', contract_no: '', ordered_quantity: '100', reported_received_quantity: null,
    unit_price: null, order_date: null, order_date_raw: '', delivery_detail: '', delivery_note_no: '', delivery_note_date: null, delivery_note_date_raw: '',
    reported_receipt_date: null, reported_receipt_date_raw: '', supplier_reply: '', supplier_reply_date: null, second_reply: '', second_reply_date: null,
    note: '', warehouse_note: '' },
  available_locations: ['A01','A02'].map(code => ({ id: code, code, name: code, warehouse: '一仓', category, label: `一仓／${code}` })), evidence: [],
})
let wrapper: VueWrapper | undefined
const body = () => new DOMWrapper(document.body)
const button = (label: string) => body().findAll('button').find(item => item.text().startsWith(label))!
async function router() {
  const instance = createRouter({ history: createMemoryHistory(), routes: [{ path: '/:pathMatch(.*)*', component: { template: '<div />' } }] })
  await instance.push('/'); await instance.isReady(); return instance
}
beforeEach(() => { vi.clearAllMocks(); api.checkRolls.mockResolvedValue({ duplicates: [], warnings: [] }); sourceApi.groups.mockResolvedValue({ total: 0, line_total: 0, groups: [] }); sourceApi.lines.mockResolvedValue({ total: 100, items: [source('L1')], can_receive: true }); sourceApi.detail.mockImplementation(async id => source(id)) })
afterEach(() => { wrapper?.unmount(); wrapper = undefined; document.body.innerHTML = ''; vi.restoreAllMocks() })
async function openDialog(sources = [source('L1'), source('L2', '个', 'ACCESSORY')]) {
  wrapper = mount(Dialog, { props: { sources }, attachTo: document.body, global: { plugins: [await router()] } }); await flushPromises()
}
async function fill() {
  await body().get('[aria-label="批量送货依据编号"]').setValue('DN-ALL')
  for (const index of [1, 2]) {
    await body().get(`[aria-label="物料${index}明细1实点数量"]`).setValue('0.125')
    await body().get(`[aria-label="物料${index}明细1仓位"]`).setValue(`一仓／A0${index}`)
  }
  await body().get('[aria-label="物料1明细1缸号"]').setValue('0001')
}
describe('carton-style fabric selection and batch receiving', () => {
  it('checks fully rejected fabric before saving the batch and allows a different roll', async () => {
    await openDialog(); await fill()
    await body().get('[aria-label="物料1明细1卷号"]').setValue('A1')
    await body().get('[aria-label="物料1明细1拒收数量"]').setValue('0.125')
    api.checkRolls.mockResolvedValueOnce({ duplicates: ['卷号 A1 已退回供应商 0.125 码'], warnings: [] })
    await body().get('form').trigger('submit'); await flushPromises()
    expect(body().text()).toContain('卷号 A1 已退回供应商 0.125 码')
    expect(button('保存全部并入库').attributes('disabled')).toBeDefined()
    expect(api.receiveBatch).not.toHaveBeenCalled()
    await body().get('[aria-label="物料1明细1卷号"]').setValue('A2')
    api.receiveBatch.mockResolvedValue({ receipts: [] })
    await body().get('form').trigger('submit'); await flushPromises()
    expect(api.receiveBatch).toHaveBeenCalledTimes(1)
  })
  it('keeps all splits through a conflict and a failed refresh until every source has been reviewed', async () => {
    await openDialog(); await fill()
    await body().get('[aria-label="物料1明细1卷号"]').setValue('B-002')
    await body().get('[aria-label="批量收料备注"]').setValue('同纸单两项')
    api.receiveBatch.mockRejectedValueOnce({ isAxiosError: true, response: { status: 409, data: { detail: '采购来源已变化' } } })
    await body().get('form').trigger('submit'); await flushPromises()
    expect(wrapper!.emitted('stale')).toBeUndefined()
    expect(wrapper!.emitted('conflict')).toHaveLength(1)
    expect(body().get('[role="dialog"]').text()).toContain('采购来源已变化')
    sourceApi.detail.mockRejectedValueOnce(new Error('刷新暂时失败'))
    await button('刷新最新来源').trigger('click'); await flushPromises()
    expect(body().get('button[type="submit"]').attributes('disabled')).toBeDefined()
    sourceApi.detail.mockImplementation(async id => ({
      ...(id === 'L1' ? source(id) : source(id, '个', 'ACCESSORY')), revision: 4, receipt_count: id === 'L1' ? 1 : 2,
    }))
    await button('刷新最新来源').trigger('click'); await flushPromises()
    expect(api.receiveBatch).toHaveBeenCalledOnce()
    const original = api.receiveBatch.mock.calls[0]![0]
    expect(original.items[0].batches[0].roll_no).toBe('B-002')
    api.receiveBatch.mockResolvedValueOnce({ receipts: [] })
    await body().get('form').trigger('submit'); await flushPromises()
    const retried = api.receiveBatch.mock.calls[1]![0]
    expect(retried).toEqual({ ...original, request_id: expect.any(String), items: [
      { ...original.items[0], expected_source_revision: 4, expected_receipt_count: 1 },
      { ...original.items[1], expected_source_revision: 4, expected_receipt_count: 2 },
    ] })
    expect(retried.request_id).not.toBe(original.request_id)
    expect(wrapper!.emitted('saved')).toHaveLength(1)
  })
  it('shows each purchase customer and leaves ownership to the backend', async () => {
    const first = source('L1'), second = source('L2', '个', 'ACCESSORY')
    first.facts.customer_name = '甲客户'; second.facts.customer_name = '乙客户'
    await openDialog([first, second]); await fill()
    const customers = body().findAll('.fabric-intake-readonly')
    expect(customers.map(field => field.text())).toEqual(['客户名称 · 甲客户', '客户名称 · 乙客户'])
    expect(body().find('.fabric-customer-field input').exists()).toBe(false)
    api.receiveBatch.mockResolvedValue({ receipts: [] })
    await body().get('form').trigger('submit'); await flushPromises()
    expect(api.receiveBatch.mock.calls[0]![0].items[0]).not.toHaveProperty('customer_name')
    expect(api.receiveBatch.mock.calls[0]![0].items[1]).not.toHaveProperty('customer_name')
  })
  it('suggests per source, preserves confirmed categories and closes untouched suggestions', async () => {
    const inputs = [source('L1'), source('L2', 'Pcs'), source('L3', '公斤'), source('L4', '码', 'ACCESSORY')]
    inputs.slice(0, 3).forEach(item => { item.material_category = null })
    await openDialog(inputs)
    for (const [index, value] of ['FABRIC', 'ACCESSORY', '', 'ACCESSORY'].entries()) {
      expect(body().get<HTMLSelectElement>(`[aria-label="第${index + 1}项物料分类"]`).element.value).toBe(value)
    }
    const confirm = vi.spyOn(window, 'confirm')
    await button('关闭').trigger('click')
    expect(confirm).not.toHaveBeenCalled()
    expect(wrapper!.emitted('close')).toHaveLength(1)
    expect(api.receiveBatch).not.toHaveBeenCalled()
  })
  it('shares the table order and posts per-item counted, damages and zero-stock evidence', async () => {
    await openDialog(); await fill()
    const tables = body().findAll('table')
    const orderedFields = tables[0]!.get('tbody tr').findAll('td').slice(1, 4)
    expect(orderedFields.map(cell => cell.get('input').attributes('aria-label'))).toEqual([
      '物料1明细1实点数量', '物料1明细1缸号', '物料1明细1仓位',
    ])
    expect(body().get<HTMLInputElement>('[aria-label="物料2明细1拒收数量"]').element.value).toBe('0')
    expect(body().get('[aria-label="第1项入库单价"]').isVisible()).toBe(false)
    expect(body().get('[aria-label="批量送货单日期"]').isVisible()).toBe(true)
    await body().get('[aria-label="物料2明细1拒收数量"]').setValue('0.126')
    expect(button('保存全部并入库').attributes('disabled')).toBeDefined()
    expect(api.receiveBatch).not.toHaveBeenCalled()
    await body().get('[aria-label="物料2明细1拒收数量"]').setValue('0.125')
    await body().get('[aria-label="物料1明细1破损数量"]').setValue('0.02')
    expect(body().get('[aria-label="物料1明细1入库数量"]').text()).toBe('0.105')
    expect(body().get('[aria-label="物料2明细1入库数量"]').text()).toBe('0')
    expect(body().text()).toContain('本项全部不可用，只登记差异')
    api.receiveBatch.mockResolvedValue({ receipts: [] })
    await body().get('form').trigger('submit'); await flushPromises()
    expect(api.receiveBatch.mock.calls[0]![0].items).toMatchObject([
      { delivery_quantity: '0.125', batches: [{ quantity: '0.105', damaged_quantity: '0.02' }] },
      { delivery_quantity: '0.125', batches: [{ quantity: '0', rejected_quantity: '0.125' }] },
    ])
  })
  it('blocks a repeated known roll in one item without requiring roll numbers', async () => {
    await openDialog(); await fill()
    await button('＋ 增加明细').trigger('click')
    await body().get('[aria-label="物料1明细2实点数量"]').setValue('0.125')
    await body().get('[aria-label="物料1明细2仓位"]').setValue('一仓／A01')
    await body().get('[aria-label="物料1明细2缸号"]').setValue('0001')
    expect(button('保存全部并入库').attributes('disabled')).toBeUndefined()
    await body().get('[aria-label="物料1明细1卷号"]').setValue('001')
    await body().get('[aria-label="物料1明细2卷号"]').setValue('001')
    expect(body().text()).toContain('第 1 项和第 2 项的缸号、卷号和仓位相同')
    expect(button('保存全部并入库').attributes('disabled')).toBeDefined()
  })
  it('sums only the priced segment for fabric while keeping the received yardage and accessory amount', async () => {
    const first = { ...source('L1'), quota_occupied_quantity: '99.975' }
    await openDialog([first, source('L2', '个', 'ACCESSORY')]); await fill()
    const toggles = body().findAll('button').filter(item => item.text() === '补充本次入库单价')
    await toggles[0]!.trigger('click'); await toggles[1]!.trigger('click')
    await body().get('[aria-label="第1项入库单价"]').setValue('8')
    await body().get('[aria-label="第2项入库单价"]').setValue('10')
    expect(body().get('[aria-label="第1项本次计价分段"]').findAll('dd').map(item => item.text())).toEqual(['0.125 码', '0.025 码', '0.1 码'])
    expect(body().get('[aria-label="第2项本次计价分段"]').findAll('dd').map(item => item.text())).toEqual(['0.125 个', '0.125 个', '0 个'])
    expect(body().text()).toContain('本批已填写金额合计：1.45 CNY')
    api.receiveBatch.mockResolvedValue({ request_id: 'batch', receipts: [] })
    await button('保存全部并入库').trigger('click'); await flushPromises()
    expect(api.receiveBatch.mock.calls[0]![0].items[0]).toMatchObject({ delivery_quantity: '0.125', batches: [{ quantity: '0.125' }] })
  })
  it('excludes an amount if the purchase quota has unsupported precision', async () => {
    const line = source('L1')
    line.facts.ordered_quantity = '0.0123456'
    line.facts.unit_price = '8'
    await openDialog([line, source('L2', '个', 'ACCESSORY')]); await fill()
    expect(body().text()).toContain('采购数量超出预览精度')
    expect(body().text()).not.toContain('1.00 CNY')
  })
  it('calculates each item and sums batch amounts in CNY without mixing inventory units', async () => {
    const first = source('L1')
    first.facts.unit_price = '0.04'
    await openDialog([first, source('L2', '个', 'ACCESSORY')]); await fill()
    const currencyFields = body().findAll<HTMLInputElement>('input[aria-label$="入库币种"]')
    expect(currencyFields).toHaveLength(2)
    for (const field of currencyFields) {
      expect(field.element.value).toBe('人民币 CNY')
      expect(field.element.readOnly).toBe(true)
    }
    expect(body().get<HTMLInputElement>('[aria-label="第1项入库单价"]').element.value).toBe('0.04')
    await button('补充本次入库单价').trigger('click')
    expect(body().get<HTMLInputElement>('[aria-label="第2项入库单价"]').element.value).toBe('')
    expect(body().text()).toContain('本批已填写金额合计：0.01 CNY')
    await body().get('[aria-label="第2项入库单价"]').setValue('10')
    expect(body().text()).toContain('本批已填写金额合计：1.26 CNY')
    api.receiveBatch.mockResolvedValue({ request_id: 'batch', receipts: [] })
    await button('保存全部并入库').trigger('click'); await flushPromises()
    expect(api.receiveBatch.mock.calls[0]![0].items).toEqual([
      expect.objectContaining({ unit_price: '0.04', price_unit: '码', currency: 'CNY' }),
      expect.objectContaining({ unit_price: '10', price_unit: '个', currency: 'CNY' })])
  })
  it('closes untouched CNY defaults without a discard prompt and still submits no price for unpriced items', async () => {
    await openDialog()
    const confirm = vi.spyOn(window, 'confirm')
    await button('关闭').trigger('click')
    expect(confirm).not.toHaveBeenCalled()
    expect(wrapper!.emitted('close')).toHaveLength(1)
    await fill()
    api.receiveBatch.mockResolvedValue({ request_id: 'batch', receipts: [] })
    await button('保存全部并入库').trigger('click'); await flushPromises()
    for (const item of api.receiveBatch.mock.calls[0]![0].items) {
      expect(item).not.toHaveProperty('unit_price')
      expect(item).not.toHaveProperty('price_unit')
      expect(item).not.toHaveProperty('currency')
    }
  })
  it('uses the header keyword across all purchase text, without lower duplicate search fields', async () => {
    const search = ref(''), submitted = ref(0)
    wrapper = mount(Workspace, { props: { mode: 'pending' }, attachTo: document.body, global: { plugins: [await router()], provide: { [purchaseSearchKey as symbol]: { search, submitted } } } })
    await flushPromises()
    await button('按采购明细').trigger('click'); await flushPromises()
    expect(body().find('input[type="search"]').exists()).toBe(false)
    expect(body().find('[aria-label="款号筛选"]').exists()).toBe(false)
    expect(body().find('[aria-label="采购单号筛选"]').exists()).toBe(false)
    search.value = 'ST1'; submitted.value++; await flushPromises()
    expect(sourceApi.lines).toHaveBeenLastCalledWith('PENDING', 'ST1', 0, 'OUTSTANDING', expect.any(Object))
    expect(body().find('[aria-label="选择供应商复期范围"]').exists()).toBe(true)
    await button('采购详情').trigger('click'); await flushPromises()
    await new Promise(resolve => setTimeout(resolve, 450))
    expect(sourceApi.lines).toHaveBeenCalledTimes(2)
    expect(body().get('[role="dialog"]').text()).toContain('采购来源详情')
  })
  it('queries the selected promise date range and clears both request dates and calendar display once', async () => {
    wrapper = mount(Workspace, { props: { mode: 'pending' }, attachTo: document.body, global: { plugins: [await router()] } }); await flushPromises()
    await button('按采购明细').trigger('click'); await flushPromises()
    wrapper.getComponent(DateRangeFilter).vm.$emit('update:modelValue', { start: { toString: () => '2026-09-01' }, end: { toString: () => '2026-09-30' } })
    await flushPromises()
    expect(sourceApi.lines).toHaveBeenLastCalledWith('PENDING', '', 0, 'OUTSTANDING', expect.objectContaining({ promise_from: '2026-09-01', promise_to: '2026-09-30' }))
    const before = sourceApi.lines.mock.calls.length
    await button('清空筛选').trigger('click'); await flushPromises()
    expect(sourceApi.lines).toHaveBeenCalledTimes(before + 1)
    expect(sourceApi.lines).toHaveBeenLastCalledWith('PENDING', '', 0, 'OUTSTANDING', expect.objectContaining({ promise_from: '', promise_to: '' }))
    expect(wrapper.getComponent(DateRangeFilter).props('modelValue')).toEqual({ start: undefined, end: undefined })
  })
  it('rechecks a mixed selection from purchase details before presenting the receipt', async () => {
    sourceApi.groups.mockResolvedValueOnce({ total: 0, line_total: 2, groups: [], can_receive: true })
    sourceApi.lines.mockResolvedValueOnce({ total: 2, items: [source('L1'), source('L2', '个', 'ACCESSORY')], can_receive: true })
    sourceApi.detail.mockImplementation(async id => id === 'L2' ? source('L2', '个', 'ACCESSORY') : source(id))
    wrapper = mount(Workspace, { props: { mode: 'pending' }, attachTo: document.body, global: { plugins: [await router()] } })
    await flushPromises()
    await button('按采购明细').trigger('click'); await flushPromises()
    expect(button('批量入库').attributes()).not.toHaveProperty('disabled')
    expect(wrapper!.find('.fabric-selection-toolbar').exists()).toBe(false)
    await body().get('[aria-label="全选当前页可入库物料"]').setValue(true)
    await button('批量入库').trigger('click'); await flushPromises()
    expect(sourceApi.detail.mock.calls.map(call => call[0])).toEqual(['L1', 'L2'])
    expect(body().text()).toContain('批量登记入库 · 2 项物料')
  })
  it('preserves selected sources across pages and filters and rechecks every source before opening', async () => {
    wrapper = mount(Workspace, { props: { mode: 'pending' }, attachTo: document.body, global: { plugins: [await router()] } }); await flushPromises()
    await button('按采购明细').trigger('click'); await flushPromises()
    await body().get('[aria-label="选择 PO-L1 · L1"]').setValue(true)
    sourceApi.lines.mockResolvedValue({ total: 100, items: [source('L2')], can_receive: true })
    await button('下一页').trigger('click'); await flushPromises()
    expect(body().text()).toContain('其中 1 项不在当前筛选内')
    await body().get('[aria-label="全选当前页可入库物料"]').setValue(true)
    expect(button('批量入库').text()).toContain('2')
    await body().get('[aria-label="采购类型筛选"]').setValue('SUPPLEMENT'); await flushPromises()
    expect(button('批量入库').text()).toContain('2')
    await button('批量入库').trigger('click'); await flushPromises()
    expect(sourceApi.detail.mock.calls.map(call => call[0])).toEqual(['L1', 'L2'])
    expect(body().text()).toContain('批量登记入库 · 2 项物料')
  })
  it('blocks the whole selection when a freshly checked source cannot receive', async () => {
    sourceApi.lines.mockResolvedValue({ total: 2, items: [source('L1'), source('L2')], can_receive: true })
    sourceApi.detail.mockImplementation(async id => ({ ...source(id), can_receive: id === 'L1' }))
    wrapper = mount(Workspace, { props: { mode: 'pending' }, attachTo: document.body, global: { plugins: [await router()] } }); await flushPromises()
    await button('按采购明细').trigger('click'); await flushPromises()
    await body().get('[aria-label="全选当前页可入库物料"]').setValue(true)
    await button('批量入库').trigger('click'); await flushPromises()
    expect(body().find('[role="dialog"]').exists()).toBe(false)
    expect(body().get('[role="alert"]').text()).toContain('PO-L2')
  })
  it('caps selection at 50, keeps hidden selections removable, and hides checkboxes for read-only users', async () => {
    const many = Array.from({ length: 50 }, (_, index) => source(`L${index + 1}`))
    sourceApi.lines.mockResolvedValueOnce({ total: 51, items: many, can_receive: true }).mockResolvedValueOnce({ total: 51, items: [source('L51')], can_receive: true })
    wrapper = mount(Workspace, { props: { mode: 'pending' }, attachTo: document.body, global: { plugins: [await router()] } }); await flushPromises()
    await button('按采购明细').trigger('click'); await flushPromises()
    await body().get('[aria-label="全选当前页可入库物料"]').setValue(true)
    await button('下一页').trigger('click'); await flushPromises()
    await body().get('[aria-label="选择 PO-L51 · L51"]').setValue(true)
    expect(body().get('[role="alert"]').text()).toContain('最多选择 50')
    expect(button('批量入库').text()).toContain('50')
    await body().get('[aria-label="取消选择 PO-L1 · L1 · 物料L1"]').trigger('click'); await flushPromises()
    expect(button('批量入库').text()).toContain('49')
    sourceApi.lines.mockResolvedValue({ total: 1, items: [source('L51')], can_receive: false })
    await button('刷新').trigger('click'); await flushPromises()
    expect(body().find('input[type="checkbox"]').exists()).toBe(false)
    expect(body().find('[aria-label="批量已选范围"]').exists()).toBe(false)
  })
  it('never fills actual quantities from chase; requires each bin and fabric dye, and posts unlike units separately', async () => {
    await openDialog()
    expect(body().get<HTMLInputElement>('[aria-label="物料1明细1实点数量"]').element.value).toBe('')
    expect(body().find('[aria-label="物料2明细1缸号"]').exists()).toBe(false)
    await fill()
    await body().get('[aria-label="物料1明细1缸号"]').setValue('')
    expect(button('保存全部并入库').attributes('disabled')).toBeDefined()
    await body().get('[aria-label="物料1明细1缸号"]').setValue('0001')
    await body().get('[aria-label="物料2明细1仓位"]').setValue('')
    expect(button('保存全部并入库').attributes('disabled')).toBeDefined()
    await body().get('[aria-label="物料2明细1仓位"]').setValue('一仓／A02')
    api.receiveBatch.mockResolvedValue({ request_id: 'R', receipts: [{ id: 'R1' }, { id: 'R2' }] })
    await body().get('form').trigger('submit'); await flushPromises()
    expect(api.receiveBatch).toHaveBeenCalledWith(expect.objectContaining({ delivery_reference: 'DN-ALL', confirmed: true, items: [
      expect.objectContaining({ source_line_id: 'L1', material_category: 'FABRIC', delivery_quantity: '0.125', batches: [expect.objectContaining({ quantity: '0.125', location_id: 'A01', location: '一仓／A01', dye_lot: '0001', roll_no: '' })] }),
      expect.objectContaining({ source_line_id: 'L2', material_category: 'ACCESSORY', delivery_quantity: '0.125', batches: [expect.objectContaining({ quantity: '0.125', location_id: 'A02', location: '一仓／A02', dye_lot: '', roll_no: '' })] }),
    ] }))
    expect(wrapper!.emitted('saved')).toHaveLength(1)
  })
  it('requires an explanation only for known per-item overage, and leaves unknown chase receivable', async () => {
    await openDialog(); await fill()
    await body().get('[aria-label="物料1明细1实点数量"]').setValue('6')
    await body().get('[aria-label="物料2明细1实点数量"]').setValue('600')
    expect(body().find('[aria-label="第2项超收说明"]').exists()).toBe(false)
    expect(button('保存全部并入库').attributes('disabled')).toBeDefined()
    await body().get('[aria-label="第1项超收说明"]').setValue('供应商多送1码')
    expect(button('保存全部并入库').attributes('disabled')).toBeUndefined()
  })
  it.each([undefined, 408, 500])('freezes the complete payload after unknown outcome %s and replays the same UUID', async status => {
    await openDialog(); await fill()
    api.receiveBatch.mockRejectedValueOnce({ isAxiosError: true, message: 'network', ...(status ? { response: { status, data: { detail: 'timeout' } } } : {}) }).mockResolvedValueOnce({ request_id: 'R', receipts: [] })
    await body().get('form').trigger('submit'); await flushPromises()
    const sent = JSON.parse(JSON.stringify(api.receiveBatch.mock.calls[0]![0]))
    expect(body().find('fieldset[disabled]').exists()).toBe(true)
    await button('重试本次入库').trigger('click'); await flushPromises()
    expect(api.receiveBatch.mock.calls[1]![0]).toEqual(sent)
  })
  it('keeps drafts editable after a validation rejection and protects dirty dismissal', async () => {
    await openDialog(); await fill()
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    await button('关闭').trigger('click'); expect(confirm).toHaveBeenCalled(); expect(wrapper!.emitted('close')).toBeUndefined()
    api.receiveBatch.mockRejectedValueOnce({ isAxiosError: true, response: { status: 422, data: { detail: '仓位资料已停用' } } })
    await body().get('form').trigger('submit'); await flushPromises()
    expect(body().find('fieldset[disabled]').exists()).toBe(false)
    expect(body().get<HTMLInputElement>('[aria-label="物料1明细1实点数量"]').element.value).toBe('0.125')
  })
})
