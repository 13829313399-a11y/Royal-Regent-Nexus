import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { DOMWrapper, flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { createPinia } from 'pinia'
import Dialog from '../FabricReceiptDialog.vue'
import Detail from '../FabricReceiptDetail.vue'
import type { FabricReceipt } from '@/api/fabricReceiving'
import Records from '../FabricReceivingRecords.vue'
import Workspace from '../FabricProcurementWorkspace.vue'
import { receiptQuantity, receiptTotal, receiptAmount, receiptAmountTotals } from '../receiptQuantities'
import type { PurchaseDetail } from '@/api/fabricProcurement'

const api = vi.hoisted(() => ({ checkRolls: vi.fn(), receive: vi.fn(), receiveManual: vi.fn(), manualReceiptResult: vi.fn(), receipts: vi.fn(), stock: vi.fn() }))
const sourceApi = vi.hoisted(() => ({ groups: vi.fn(), lines: vi.fn(), detail: vi.fn(), imports: vi.fn() }))
const masterApi = vi.hoisted(() => ({ list: vi.fn() }))
vi.mock('@/api/fabricReceiving', () => ({ fabricReceivingApi: api, materialCategoryLabels: { FABRIC: '布料', ACCESSORY: '辅料', THREAD: '线' } }))
vi.mock('@/api/fabricProcurement', () => ({ fabricProcurementApi: sourceApi }))
vi.mock('@/api/fabricMaster', () => ({ fabricMasterApi: masterApi }))
const source: PurchaseDetail = { id: 'L1', revision: 2, receipt_count: 0, prior_received_quantity: '50', warehouse_received_quantity: '0', can_receive: true,
  facts: { order_no: 'PO1', supplier: '供应商', material_code: '001', material_name: '白色布', unit: '码', ordered_quantity: '100', reported_received_quantity: '50', source_category: 'SUPPLEMENT',
    status: 'PENDING', source_line_id: '', production_no: 'P1', plan_no: '', old_material_code: '', contract_no: '', unit_price: '0',
    order_date: null, order_date_raw: '', delivery_detail: '', delivery_note_no: '', delivery_note_date: null, delivery_note_date_raw: '',
    reported_receipt_date: null, reported_receipt_date_raw: '', supplier_reply: '', supplier_reply_date: null, second_reply: '', second_reply_date: null,
    note: '', warehouse_note: '' }, available_locations: ['A01','A02'].map(code => ({ id: code, code, name: code, warehouse: '一仓', category: 'FABRIC', label: `一仓／${code}` })), evidence: [] }
let wrapper: VueWrapper | undefined
const body = () => new DOMWrapper(document.body)
const button = (label: string) => body().findAll('button').find(item => item.text() === label)!
const openPrice = () => button('补充本次入库单价').trigger('click')
async function router() {
  const instance = createRouter({ history: createMemoryHistory(), routes: [{ path: '/:pathMatch(.*)*', component: { template: '<div />' } }] })
  await instance.push('/'); await instance.isReady(); return instance
}
beforeEach(() => { vi.useFakeTimers({ toFake: ['Date'] }); vi.setSystemTime(new Date('2026-10-05T18:00:00Z')); vi.clearAllMocks(); api.checkRolls.mockResolvedValue({ duplicates: [], warnings: [] }); sourceApi.groups.mockResolvedValue({ total: 0, line_total: 0, groups: [] }); api.receipts.mockResolvedValue({ total: 0, items: [] }); api.stock.mockResolvedValue({ total: 0, items: [] }); sourceApi.lines.mockResolvedValue({ total: 1, items: [source], can_receive: true }); sourceApi.detail.mockResolvedValue(source) })
afterEach(() => { wrapper?.unmount(); wrapper = undefined; document.body.innerHTML = ''; vi.restoreAllMocks(); vi.unstubAllGlobals(); vi.useRealTimers() })
async function open(receiptSource = source) { wrapper = mount(Dialog, { props: { source: receiptSource }, attachTo: document.body, global: { plugins: [await router(), createPinia()] } }); await flushPromises() }
async function fill() {
  await body().get('[aria-label="送货依据编号"]').setValue('DN-001')
  await body().get('[aria-label="入库物料分类"]').setValue('FABRIC')
  await body().get('[aria-label="第1项实点数量"]').setValue('0.1')
  await body().get('[aria-label="第1项仓位"]').setValue('一仓／A01')
  await body().get('[aria-label="第1项缸号"]').setValue('0001')
}
function mockManualMasters() {
  masterApi.list.mockImplementation(async (kind: string) => ({ items: ({
    MATERIAL: [{ id: 'M1', code: '001', name: '白色布', revision: 3, data: { category: 'FABRIC', unit: '码' } }],
    SUPPLIER: [{ id: 'S1', code: 'SUP1', name: '供应商', revision: 4, data: {} }],
    LOCATION: [{ id: 'A01', code: 'A01', data: { warehouse: '一仓', category: 'FABRIC' } }],
  } as Record<string, object[]>)[kind] ?? [] }))
}
const manualResult = {
  id: 'FM-DIRECT', receipt_origin: 'MANUAL', stock_posted: true, quantity: '0.1', unit: '码',
  purchase_status: 'PENDING', batches: [{ location: '一仓／A01' }],
}
async function openManual() {
  vi.useRealTimers()
  vi.useFakeTimers({ now: new Date('2026-10-05T18:00:00Z'), toFake: ['Date', 'setTimeout', 'clearTimeout'] })
  mockManualMasters()
  wrapper = mount(Dialog, { props: { initialMode: 'PENDING', canPendingPurchase: true },
    attachTo: document.body, global: { plugins: [await router(), createPinia()] } })
  await flushPromises()
  await body().get('[aria-label="选择入库物料"]').setValue('M1')
  await body().get('[aria-label="选择入库供应商"]').setValue('S1')
  await fill()
  await body().get('[aria-label="采购待核对原因"]').setValue('紧急到货暂无采购单')
}
describe('fabric actual receiving', () => {
  it.each([['北岸客户', '北岸客户'], ['', '未注明客户']])('shows the purchase customer %s without submitting a warehouse override', async (name, label) => {
    await open({ ...source, facts: { ...source.facts, customer_name: name } }); await fill()
    expect(body().get('.fabric-intake-readonly').text()).toContain(label)
    expect(body().find('.fabric-customer-field input').exists()).toBe(false)
    api.receive.mockResolvedValue({ id: 'customer-clear' })
    await body().get('form').trigger('submit'); await flushPromises()
    expect(api.receive.mock.calls[0]![1]).not.toHaveProperty('customer_name')
  })
  it('keeps the zero procurement default, allows a manual price and restores the original CNY quote', async () => {
    await open()
    const price = body().get<HTMLInputElement>('[aria-label="入库单价"]')
    expect(price.element.value).toBe('0')
    expect(body().get('.receipt-price-status').text()).toContain('0 元／码')
    expect(body().get('.receipt-price-amount').text()).toContain('待填写实点数量')
    expect(body().text()).not.toContain('请选择币种')
    await price.setValue('8.5')
    expect(price.element.value).toBe('8.5')
    await button('恢复采购单价').trigger('click')
    expect(price.element.value).toBe('0')
  })
  it('shows a foreign quote separately, leaving only the confirmed CNY unit price editable', async () => {
    await open({ ...source, facts: { ...source.facts, unit_price: '8', currency: 'HKD' } })
    const price = body().get<HTMLInputElement>('[aria-label="入库单价"]')
    expect(price.element.value).toBe('')
    expect(body().get('.receipt-price-status').text()).toContain('8 HKD／码')
    expect(body().get('.receipt-price-amount').text()).toContain('待核价')
    await fill()
    await price.setValue('6')
    expect(body().get('.receipt-price-amount').text()).toContain('0.60 CNY')
  })
  it('shows a missing price without suggesting a zero receipt price', async () => {
    await open({ ...source, facts: { ...source.facts, unit_price: null } })
    expect(body().get('.receipt-price-status').text()).toContain('待补价')
    await openPrice()
    expect(body().get('.receipt-price-amount').text()).toContain('待核价')
    expect(body().get<HTMLInputElement>('[aria-label="入库单价"]').element.value).toBe('')
  })
  it.each([
    ['8.5000000', '8.5'], ['8.5000001', ''], ['8.800000000000001', '8.8'],
    ['8.799999999999999', '8.8'], ['12345.678000000002', '12345.678'], ['0.0000001', ''],
    ['123456789012.1234560000000001', ''],
  ])('copies %s only when its exact value fits the receipt price', async (reference, expected) => {
    await open({ ...source, facts: { ...source.facts, unit_price: reference } })
    if (!expected) await openPrice()
    expect(body().get<HTMLInputElement>('[aria-label="入库单价"]').element.value).toBe(expected)
    if (expected === '8.8') expect(body().get('.receipt-price-status').text()).toContain('8.8 元／码')
  })
  it.each([
    [' PＣＳ ', undefined, 'ACCESSORY'], ['米', undefined, 'FABRIC'], ['卷', undefined, 'ACCESSORY'],
    ['公斤', undefined, ''], ['千克(转算专用)', undefined, ''], ['片', undefined, ''],
    ['码', 'THREAD', 'THREAD'], ['Pcs', 'FABRIC', 'FABRIC'],
  ] as const)('suggests from %s while preserving confirmed category %s', async (unit, material_category, expected) => {
    await open({ ...source, material_category, facts: { ...source.facts, unit } })
    expect(body().get<HTMLSelectElement>('[aria-label="入库物料分类"]').element.value).toBe(expected)
    expect(api.receive).not.toHaveBeenCalled()
  })
  it('previews a 50-yard roll as 30 priced and 20 free without reducing the physical receipt', async () => {
    await open({ ...source, quota_occupied_quantity: '1070', warehouse_outstanding_quantity: '50',
      facts: { ...source.facts, ordered_quantity: '1100.0000000' } })
    await fill()
    await body().get('[aria-label="第1项实点数量"]').setValue('50')
    await body().get('[aria-label="入库单价"]').setValue('8.5')
    expect(body().get('[aria-label="本次计价分段"]').findAll('dd').map(item => item.text())).toEqual(['50 码', '30 码', '20 码'])
    expect(body().get('[aria-label="入库价格"]').text()).toContain('255.00 CNY')
    api.receive.mockResolvedValue({ id: 'split' })
    await button('保存并入库').trigger('click'); await flushPromises()
    expect(api.receive.mock.calls[0]![1]).toMatchObject({ delivery_quantity: '50', batches: [{ quantity: '50' }] })
  })
  it('keeps the required field order and automatically submits the exact split counts', async () => {
    await open(); await fill()
    const cells = body().get('tbody tr').findAll('td')
    expect(cells.slice(1, 4).map(cell => cell.get('input').attributes('aria-label'))).toEqual([
      '第1项实点数量', '第1项缸号', '第1项仓位',
    ])
    expect(body().find('input[name="delivery_quantity"]').exists()).toBe(false)
    await button('＋ 增加明细').trigger('click')
    await body().get('[aria-label="第2项实点数量"]').setValue('0.200001')
    await body().get('[aria-label="第2项仓位"]').setValue('一仓／A02')
    await body().get('[aria-label="第2项缸号"]').setValue('0001')
    expect(button('保存并入库').attributes('disabled')).toBeUndefined()
    api.receive.mockResolvedValue({ id: 'split' })
    await button('保存并入库').trigger('click'); await flushPromises()
    expect(api.receive.mock.calls[0]![1]).toMatchObject({ delivery_quantity: '0.300001', batches: [
      { quantity: '0.1', counted_quantity: '0.1' }, { quantity: '0.200001', counted_quantity: '0.200001' },
    ] })
  })
  it('calculates amounts exactly with whole-receipt rounding, without floating-point or missing-price zeroes', () => {
    expect(receiptAmount('0.125', '0.04')).toBe('0.01')
    expect(receiptAmount('0.1', '0.2')).toBe('0.02')
    expect(receiptAmount('50', '0')).toBe('0.00')
    expect(receiptAmount('50', '')).toBeUndefined()
    expect(receiptAmount('50', '-1')).toBeUndefined()
    expect(receiptAmount('999999999999.999999', '999999999999.999999')).toBe('999999999999999998000000.00')
    expect(receiptAmountTotals([{ amount: '0.01', currency: 'CNY' }, { amount: '1.25', currency: 'CNY' }, { amount: '2.00', currency: 'HKD' }, { amount: undefined, currency: 'CNY' }])).toEqual([{ currency: 'CNY', amount: '1.26' }, { currency: 'HKD', amount: '2.00' }])
  })
  it('uses fixed CNY, previews amount and submits frozen receipt evidence', async () => {
    await open(); await fill()
    expect(body().get<HTMLInputElement>('[aria-label="入库币种"]').element.value).toBe('人民币 CNY')
    await body().get('[aria-label="入库单价"]').setValue('0.05')
    expect(button('保存并入库').attributes('disabled')).toBeUndefined()
    expect(body().get('.receipt-price-amount').text()).toContain('0.01 CNY')
    expect(body().get<HTMLInputElement>('[aria-label="入库币种"]').element.readOnly).toBe(true)
    await body().get('[aria-label="入库单价"]').setValue('-1')
    expect(button('保存并入库').attributes('disabled')).toBeDefined()
    await body().get('[aria-label="入库单价"]').setValue('0')
    expect(body().get('.receipt-price-amount').text()).toContain('0.00 CNY')
    api.receive.mockResolvedValue({ id: 'R-PRICE' })
    await button('保存并入库').trigger('click'); await flushPromises()
    expect(api.receive.mock.calls[0]![1]).toEqual(expect.objectContaining({ unit_price: '0', price_unit: '码', currency: 'CNY' }))
    expect(api.receive.mock.calls[0]![1]).not.toHaveProperty('amount')
  })
  it('defaults dates to Shanghai today, suggests category and closes untouched defaults', async () => {
    await open()
    expect(body().get<HTMLInputElement>('[aria-label="入库币种"]').element.value).toBe('人民币 CNY')
    expect(body().get<HTMLInputElement>('[aria-label="实际收货日期"]').element.value).toBe('2026-10-06')
    expect(body().get<HTMLInputElement>('[aria-label="送货单日期"]').element.value).toBe('2026-10-06')
    expect(body().get<HTMLSelectElement>('[aria-label="入库物料分类"]').element.value).toBe('FABRIC')
    expect(body().find('[aria-label="记账月份"]').exists()).toBe(false)
    expect(body().find('[aria-label="此前实收基数"]').exists()).toBe(false)
    expect(body().find('[aria-label="此前没收过"]').exists()).toBe(false)
    expect(body().find('[aria-label="确认实际入库"]').exists()).toBe(false)
    expect(body().get('[aria-label="收料备注"]').isVisible()).toBe(true)
    expect(body().get('[aria-label="送货单日期"]').isVisible()).toBe(true)
    const confirm = vi.spyOn(window, 'confirm')
    await button('返回待收料').trigger('click')
    expect(confirm).not.toHaveBeenCalled(); expect(wrapper!.emitted('close')).toHaveLength(1)
  })
  it('requires manual category, every location and dye lot for fabric, with no first-receipt question', async () => {
    await open()
    await body().get('[aria-label="送货依据编号"]').setValue('DN-001')
    await body().get('[aria-label="第1项实点数量"]').setValue('29')
    await body().get('[aria-label="第1项仓位"]').setValue('一仓／A01')
    expect(button('保存并入库').attributes('disabled')).toBeDefined()
    await body().get('[aria-label="入库物料分类"]').setValue('FABRIC')
    expect(button('保存并入库').attributes('disabled')).toBeDefined()
    expect(body().get('[aria-label="第1项缸号"]').attributes('required')).toBeDefined()
    await body().get('[aria-label="第1项仓位"]').setValue('一仓／A01')
    await body().get('[aria-label="第1项缸号"]').setValue('0001')
    expect(button('保存并入库').attributes('disabled')).toBeUndefined()
    await body().get('[aria-label="第1项仓位"]').setValue('  ')
    expect(button('保存并入库').attributes('disabled')).toBeDefined()
  })
  it('does not submit manually editable month or a prior receipt quantity', async () => {
    await open(); await fill()
    api.receive.mockResolvedValue({ id: 'R1' })
    await button('保存并入库').trigger('click'); await flushPromises()
    const payload = api.receive.mock.calls[0]![1]
    expect(payload).not.toHaveProperty('accounting_month')
    expect(payload).not.toHaveProperty('prior_received_quantity')
    expect(payload).toMatchObject({ unit_price: '0', price_unit: '码', currency: 'CNY' })
    expect(payload).toEqual(expect.objectContaining({ confirmed: true, delivery_note_date: '2026-10-06' }))
  })
  it('shows the remaining quantity after recorded receipts without repeating historical questions', async () => {
    await open({ ...source, receipt_count: 1, warehouse_received_quantity: '20' }); await fill()
    expect(body().get('.fabric-intake-progress').text()).toContain('30 码')
    await body().get('[aria-label="第1项实点数量"]').setValue('30')
    expect(body().find('[aria-label="超收说明"]').exists()).toBe(false)
    api.receive.mockResolvedValue({ id: 'R2' })
    await button('保存并入库').trigger('click'); await flushPromises()
    expect(api.receive.mock.calls[0]![1].expected_receipt_count).toBe(1)
  })
  it.each(['ACCESSORY', 'THREAD'])('hides fabric identifiers for %s and clears them in the submitted payload', async category => {
    await open({ ...source, available_locations: [...source.available_locations!, { id: 'NEW', code: 'NEW', name: 'NEW', warehouse: '分类仓', label: '分类仓／NEW', category }] } as PurchaseDetail); await fill()
    await body().get('[aria-label="第1项卷号"]').setValue('0002')
    await body().get('[aria-label="入库物料分类"]').setValue(category)
    expect(button('保存并入库').attributes('disabled')).toBeDefined()
    await body().get('[aria-label="第1项仓位"]').setValue('分类仓／NEW')
    expect(body().find('[aria-label="第1项缸号"]').exists()).toBe(false)
    expect(body().find('[aria-label="第1项卷号"]').exists()).toBe(false)
    expect(button('保存并入库').attributes('disabled')).toBeUndefined()
    api.receive.mockResolvedValue({ id: 'R1' })
    await button('保存并入库').trigger('click'); await flushPromises()
    expect(api.receive.mock.calls[0]![1]).toEqual(expect.objectContaining({ material_category: category, batches: [{ quantity: '0.1', counted_quantity: '0.1', damaged_quantity: '0', rejected_quantity: '0', other_unusable_quantity: '0', location_id: 'NEW', location: '分类仓／NEW', dye_lot: '', roll_no: '' }] }))
  })
  it('only requires an explanation for exact overage and clears stale explanations for normal partial receipts', async () => {
    await open(); await fill()
    expect(body().find('[aria-label="超收说明"]').exists()).toBe(false)
    await body().get('[aria-label="第1项实点数量"]').setValue('50.000001')
    expect(body().get('.fabric-receipt-overage').text()).toContain('超出待收数量 0.000001 码')
    expect(button('保存并入库').attributes('disabled')).toBeDefined()
    await body().get('[aria-label="超收说明"]').setValue('实物多到')
    expect(button('保存并入库').attributes('disabled')).toBeUndefined()
    await body().get('[aria-label="第1项实点数量"]').setValue('30')
    expect(body().find('[aria-label="超收说明"]').exists()).toBe(false)
    api.receive.mockResolvedValue({ id: 'R1' })
    await button('保存并入库').trigger('click'); await flushPromises()
    expect(api.receive.mock.calls[0]![1].difference_reason).toBe('')
  })
  it('keeps backdated receipt and delivery dates without an independent accounting month', async () => {
    await open(); await fill()
    await body().get('[aria-label="实际收货日期"]').setValue('2026-09-29')
    await body().get('[aria-label="送货单日期"]').setValue('2026-09-28')
    await body().get('[aria-label="第1项缸号"]').setValue('0002')
    await body().get('[aria-label="第1项卷号"]').setValue('0003')
    api.receive.mockResolvedValue({ id: 'R1' })
    await button('保存并入库').trigger('click'); await flushPromises()
    expect(api.receive.mock.calls[0]![1]).toEqual(expect.objectContaining({ receipt_date: '2026-09-29', delivery_note_date: '2026-09-28', batches: [{ quantity: '0.1', counted_quantity: '0.1', damaged_quantity: '0', rejected_quantity: '0', other_unusable_quantity: '0', location_id: 'A01', location: '一仓／A01', dye_lot: '0002', roll_no: '0003' }] }))
  })
  it('does not turn unknown source quantities into zero', async () => {
    await open({ ...source, prior_received_quantity: null, receipt_quantity_review_required: true, can_receive: true }); await fill()
    expect(body().text()).toContain('起始待收量待负责人核对')
    expect(button('保存并入库').attributes('disabled')).toBeUndefined()
    expect(body().text()).toContain('待收数量待核对')
  })
  it('can open and post from HTTP browsers without crypto.randomUUID', async () => {
    vi.stubGlobal('crypto', { getRandomValues: crypto.getRandomValues.bind(crypto) })
    await open(); await fill()
    api.receive.mockResolvedValue({ id: 'R1' })
    await button('保存并入库').trigger('click'); await flushPromises()
    expect(api.receive.mock.calls[0]![1].request_id).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/)
  })
  it('uses exact decimals and distinguishes empty, explicit zero and invalid splits', () => {
    expect(receiptTotal(['0.1', '0.2'])).toBe('0.3')
    expect(receiptTotal(['1.000001', '2.999999'])).toBe('4')
    expect(receiptQuantity('0')).toBe(0n)
    expect(receiptQuantity('')).toBeUndefined()
    expect(receiptQuantity('0.0000001')).toBeUndefined()
    expect(receiptTotal(['0', '1'])).toBeUndefined()
    expect(receiptQuantity('1000000000000')).toBeUndefined()
  })
  it('submits only actual splits with source and receipt versions', async () => {
    await open()
    expect(body().find('[aria-label="此前实收基数"]').exists()).toBe(false)
    expect(button('保存并入库').attributes('disabled')).toBeDefined()
    await fill()
    await button('＋ 增加明细').trigger('click')
    await body().get('[aria-label="第2项实点数量"]').setValue('0.2')
    await body().get('[aria-label="第2项仓位"]').setValue('一仓／A02')
    await body().get('[aria-label="第2项缸号"]').setValue('0002')
    await body().get('[aria-label="第1项卷号"]').setValue('00001')
    expect(body().get('[aria-label="本次数量汇总"]').text()).toContain('净入库合计 0.3 码')
    api.receive.mockResolvedValue({ id: 'R1', quantity: '0.3', unit: '码', stock_posted: true })
    await button('保存并入库').trigger('click'); await flushPromises()
    expect(api.receive).toHaveBeenCalledWith('L1', expect.objectContaining({ expected_source_revision: 2, expected_receipt_count: 0, confirmed: true,
      batches: [{ quantity: '0.1', counted_quantity: '0.1', damaged_quantity: '0', rejected_quantity: '0', other_unusable_quantity: '0', location_id: 'A01', location: '一仓／A01', dye_lot: '0001', roll_no: '00001' }, { quantity: '0.2', counted_quantity: '0.2', damaged_quantity: '0', rejected_quantity: '0', other_unusable_quantity: '0', location_id: 'A02', location: '一仓／A02', dye_lot: '0002', roll_no: '' }] }))
    expect(wrapper!.emitted('saved')?.[0]?.[0]).toEqual(expect.objectContaining({ id: 'R1' }))
  })
  it('freezes the exact payload and reuses its request after an unknown save outcome', async () => {
    await open(); await fill()
    api.receive.mockRejectedValueOnce(new Error('连接中断'))
    await button('保存并入库').trigger('click'); await flushPromises()
    const first = api.receive.mock.calls[0]![1]
    expect(body().get('fieldset').attributes('disabled')).toBeDefined()
    expect(body().text()).toContain('填写内容已锁定')
    api.receive.mockResolvedValueOnce({ id: 'R1' })
    await button('重试本次入库').trigger('click'); await flushPromises()
    expect(api.receive.mock.calls[1]![1]).toEqual(first)
  })
  it('guards a date-only change and keeps an HTTP timeout outcome frozen for retry', async () => {
    await open()
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    await body().get('[aria-label="送货单日期"]').setValue('2026-09-16')
    await button('返回待收料').trigger('click')
    expect(confirm).toHaveBeenCalledOnce(); expect(wrapper!.emitted('close')).toBeUndefined()
    await fill(); api.receive.mockRejectedValueOnce({ response: { status: 408 }, isAxiosError: true })
    await button('保存并入库').trigger('click'); await flushPromises()
    expect(body().get('fieldset').attributes('disabled')).toBeDefined()
    expect(button('重试本次入库').exists()).toBe(true)
  })
  it('guards losing filled rows, permits correcting rejected input and reloads a changed source without losing the paper receipt', async () => {
    await open(); await fill()
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    await button('返回待收料').trigger('click')
    expect(confirm).toHaveBeenCalledOnce(); expect(wrapper!.emitted('close')).toBeUndefined()
    api.receive.mockRejectedValueOnce({ response: { status: 422, data: { detail: '请输入差异原因' } }, isAxiosError: true })
    await button('保存并入库').trigger('click'); await flushPromises()
    expect(body().get('fieldset').attributes('disabled')).toBeUndefined()
    await body().get('[aria-label="第1项卷号"]').setValue('R-009')
    await body().get('[aria-label="收料备注"]').setValue('纸单短少半码')
    api.receive.mockRejectedValueOnce({ response: { status: 409, data: { detail: '来源已变化' } }, isAxiosError: true })
    await button('保存并入库').trigger('click'); await flushPromises()
    expect(wrapper!.emitted('conflict')).toHaveLength(1)
    expect(wrapper!.emitted('stale')).toBeUndefined()
    expect(body().get('[role="dialog"]').text()).toContain('来源已变化')
    expect(button('保存并入库').attributes('disabled')).toBeDefined()
    const original = api.receive.mock.calls[1]![1]
    sourceApi.detail.mockResolvedValueOnce({ ...source, revision: 4, receipt_count: 1,
      available_locations: source.available_locations!.filter(bin => bin.id !== 'A01') })
    await button('刷新最新来源').trigger('click'); await flushPromises()
    expect(body().get<HTMLInputElement>('[aria-label="第1项仓位"]').element.value).toBe('一仓／A01')
    expect(body().text()).toContain('原仓位「一仓／A01」已不可用')
    expect(button('保存并入库').attributes('disabled')).toBeDefined()
    expect(api.receive).toHaveBeenCalledTimes(2)
    await body().get('[aria-label="第1项仓位"]').setValue('一仓／A02')
    api.receive.mockResolvedValueOnce({ id: 'rechecked' })
    await button('保存并入库').trigger('click'); await flushPromises()
    const retried = api.receive.mock.calls[2]![1]
    expect(retried).toMatchObject({ delivery_reference: 'DN-001', note: '纸单短少半码', expected_source_revision: 4,
      expected_receipt_count: 1, batches: [expect.objectContaining({ location_id: 'A02', dye_lot: '0001', roll_no: 'R-009', counted_quantity: '0.1' })] })
    expect(retried.request_id).not.toBe(original.request_id)
    expect(wrapper!.emitted('saved')).toHaveLength(1)
  })
  it('opens receiving from a freshly read source, refreshes the list after posting, and respects read-only accounts', async () => {
    wrapper = mount(Workspace, { props: { mode: 'pending' }, attachTo: document.body, global: { plugins: [await router(), createPinia()] } }); await flushPromises()
    await button('按采购明细').trigger('click'); await flushPromises()
    await wrapper!.get('tbody').findAll('button').find(item => item.text() === '登记入库')!.trigger('click'); await flushPromises()
    expect(sourceApi.detail).toHaveBeenCalledWith('L1')
    await fill(); api.receive.mockResolvedValue({ id: 'R1', quantity: '0.1', unit: '码' })
    await button('保存并入库').trigger('click'); await flushPromises()
    expect(wrapper!.text()).toContain('本次实收 0.1 码 已计入待检库存')
    expect(sourceApi.lines).toHaveBeenCalledTimes(2)
    sourceApi.lines.mockResolvedValue({ total: 1, items: [source], can_receive: false })
    await wrapper!.get('form').trigger('submit'); await flushPromises()
    expect(wrapper!.findAll('button').some(item => item.text() === '登记入库')).toBe(false)
  })
  it.each(['ORDER', 'PENDING'])('opens the receipt from a purchase row for %s and links the saved voucher', async mode => {
    sourceApi.groups.mockResolvedValue({ total: 0, line_total: 0, groups: [], can_receive: true, can_receive_pending_purchase: true })
    sourceApi.lines.mockResolvedValue({ total: 1, items: [source], can_receive: true, can_receive_pending_purchase: true })
    mockManualMasters()
    wrapper = mount(Workspace, { props: { mode: 'pending' }, attachTo: document.body, global: { plugins: [await router(), createPinia()] } })
    await flushPromises()
    expect(wrapper.get('[aria-label="采购常用操作"]').findAll('button').map(item => item.text())).toEqual(['批量入库', '新建来源', '快捷入库'])
    await button('按采购明细').trigger('click'); await flushPromises()
    await wrapper.get('tbody').findAll('button').find(item => item.text() === '登记入库')!.trigger('click'); await flushPromises()
    if (mode === 'ORDER') {
      api.receive.mockResolvedValueOnce({ id: 'R-LINKED', quantity: '0.1', unit: '码' })
    } else {
      await button('采购待核对').trigger('click'); await flushPromises()
      await body().get('[aria-label="选择入库物料"]').setValue('M1')
      await body().get('[aria-label="选择入库供应商"]').setValue('S1')
      api.receiveManual.mockResolvedValueOnce({ ...manualResult, id: 'FM-PENDING' })
    }
    await fill()
    if (mode === 'PENDING') {
      expect(button('保存并入库').attributes('disabled')).toBeDefined()
      await body().get('[aria-label="采购待核对原因"]').setValue('纸单没有采购编号')
    }
    await button('保存并入库').trigger('click'); await flushPromises()
    if (mode === 'PENDING') {
      expect(body().get('.fabric-intake-footer').text()).toContain('入库成功')
      await button('返回待收料').trigger('click'); await flushPromises()
    }
    const receiptId = mode === 'ORDER' ? 'R-LINKED' : 'FM-PENDING'
    expect(wrapper!.findAll('a').find(link => link.text() === '查看本次入库')?.attributes('href')).toContain(`view=history&receipt=${receiptId}`)
    if (mode === 'ORDER') {
      expect(api.receive).toHaveBeenCalledWith('L1', expect.objectContaining({ expected_source_revision: 2 }))
      expect(api.receiveManual).not.toHaveBeenCalled()
    } else {
      expect(api.receiveManual).toHaveBeenCalledWith(expect.objectContaining({
        material_id: 'M1', material_revision: 3, supplier_id: 'S1', supplier_revision: 4,
        procurement_pending_reason: '纸单没有采购编号',
        batches: [expect.objectContaining({ quantity: '0.1', location_id: 'A01' })],
      }))
      expect(api.receive).not.toHaveBeenCalled()
    }
  })
  it('opens pending-purchase manual receiving directly from the grouped toolbar even with no purchase rows', async () => {
    sourceApi.groups.mockResolvedValue({ total: 0, line_total: 0, groups: [], can_receive: false, can_receive_pending_purchase: true })
    mockManualMasters()
    wrapper = mount(Workspace, { props: { mode: 'pending' }, attachTo: document.body, global: { plugins: [await router(), createPinia()] } })
    await flushPromises()
    expect(button('新建来源')).toBeUndefined()
    const menuTrigger = button('快捷入库')
    expect(menuTrigger.attributes('aria-expanded')).toBe('false')
    await menuTrigger.trigger('keydown', { key: 'ArrowDown' }); await flushPromises()
    const manual = body().findAll('[role="menuitem"]').find(item => item.text() === '无单手动入库')!
    await manual.trigger('click'); await flushPromises()
    expect(body().get('[aria-label="入库单价"]').isVisible()).toBe(true)
    expect(button('补充本次入库单价')).toBeUndefined()
    await body().get('[aria-label="选择入库物料"]').setValue('M1')
    await body().get('[aria-label="选择入库供应商"]').setValue('S1')
    await fill()
    await body().get('[aria-label="采购待核对原因"]').setValue('紧急到货暂无采购单')
    const reads = sourceApi.groups.mock.calls.length
    api.receiveManual.mockResolvedValueOnce(manualResult)
    await button('保存并入库').trigger('click'); await flushPromises()
    expect(api.receiveManual).toHaveBeenCalledWith(expect.objectContaining({
      material_id: 'M1', supplier_id: 'S1', procurement_pending_reason: '紧急到货暂无采购单',
    }))
    expect(body().get('.fabric-intake-footer').text()).toContain('待核价')
    await button('返回待收料').trigger('click'); await flushPromises()
    expect(sourceApi.groups).toHaveBeenCalledTimes(reads + 1)
    expect(wrapper!.text()).toContain('上一笔入库单 FM-DIRECT')
    sourceApi.groups.mockResolvedValue({ total: 0, line_total: 0, groups: [], can_receive: true, can_receive_pending_purchase: false })
    await wrapper!.get('form').trigger('submit'); await flushPromises()
    expect(button('新建来源')).toBeDefined()
    await button('快捷入库').trigger('keydown', { key: 'ArrowDown' }); await flushPromises()
    expect(body().findAll('[role=menuitem]').map(item => item.text())).toEqual(['扫码入库', '送货单入库'])
  })
  it('shows the confirmed manual receipt for three seconds and emits it only once', async () => {
    await openManual()
    await body().get('[aria-label="第1项实点数量"]').setValue('20')
    await body().get('[aria-label="入库单价"]').setValue('5')
    const receipt = { ...manualResult, quantity: '20', amount: '100.00', currency: 'CNY' }
    api.receiveManual.mockResolvedValueOnce(receipt)
    await button('保存并入库').trigger('click'); await flushPromises()
    const footer = body().get('.fabric-intake-footer').text()
    for (const value of ['入库成功', 'FM-DIRECT', '20 码', '100.00 CNY', '一仓／A01']) expect(footer).toContain(value)
    expect(button('保存并入库')).toBeUndefined()
    await body().get('form').trigger('submit')
    expect(api.receiveManual).toHaveBeenCalledOnce()
    expect(api.manualReceiptResult).not.toHaveBeenCalled()
    await vi.advanceTimersByTimeAsync(2999)
    expect(wrapper!.emitted('saved')).toBeUndefined()
    await vi.advanceTimersByTimeAsync(1)
    expect(wrapper!.emitted('saved')).toEqual([[receipt]])
    await button('返回待收料').trigger('click')
    expect(wrapper!.emitted('saved')).toHaveLength(1)
  })
  it('looks up only the original manual request after a timeout, a miss and another connection failure', async () => {
    await openManual()
    api.receiveManual.mockRejectedValueOnce({ response: { status: 408 } })
    api.manualReceiptResult.mockResolvedValueOnce(null).mockRejectedValueOnce(new Error('连接中断')).mockResolvedValueOnce(manualResult)
    await button('保存并入库').trigger('click'); await flushPromises()
    const request = api.receiveManual.mock.calls[0]![0]
    expect(api.manualReceiptResult).toHaveBeenCalledOnce()
    expect(body().text()).toContain('暂未查到本次入库')
    const leave = new Event('beforeunload', { cancelable: true })
    window.dispatchEvent(leave)
    expect(leave.defaultPrevented).toBe(true)
    expect(body().get('fieldset').attributes('disabled')).toBeDefined()
    expect(button('重试本次入库')).toBeUndefined()
    await body().get('form').trigger('submit'); await flushPromises()
    await button('查询入账结果').trigger('click'); await flushPromises()
    expect(body().text()).toContain('暂时无法核对')
    await vi.advanceTimersByTimeAsync(4000)
    expect(wrapper!.emitted('saved')).toBeUndefined()
    expect(wrapper!.emitted('close')).toBeUndefined()
    await button('查询入账结果').trigger('click'); await flushPromises()
    expect(api.manualReceiptResult.mock.calls.map(args => args[0])).toEqual(Array(3).fill(request.request_id))
    expect(body().text()).toContain('入库成功')
    await vi.advanceTimersByTimeAsync(3000)
    expect(wrapper!.emitted('saved')).toEqual([[manualResult]])
    expect(api.receiveManual).toHaveBeenCalledOnce()
  })
  it('keeps a rejected manual draft editable without checking or closing it', async () => {
    await openManual()
    api.receiveManual.mockRejectedValueOnce({ response: { status: 422, data: { detail: '请核对单价' } }, isAxiosError: true })
    await button('保存并入库').trigger('click'); await flushPromises()
    await vi.advanceTimersByTimeAsync(4000)
    expect(body().get('.fabric-intake-footer').text()).toContain('请核对单价')
    expect(body().get('fieldset').attributes('disabled')).toBeUndefined()
    expect(body().get<HTMLInputElement>('[aria-label="送货依据编号"]').element.value).toBe('DN-001')
    expect(button('保存并入库').attributes('disabled')).toBeUndefined()
    expect(wrapper!.emitted('close')).toBeUndefined()
    expect(wrapper!.emitted('saved')).toBeUndefined()
    expect(api.manualReceiptResult).not.toHaveBeenCalled()
  })
  it('shows a discrepancy only when a manual receipt adds no stock', async () => {
    await openManual()
    await body().get('[aria-label="第1项拒收数量"]').setValue('0.1')
    const receipt = { ...manualResult, stock_posted: false, quantity: '0', batches: [], purchase_status: '' }
    api.receiveManual.mockResolvedValueOnce(receipt)
    await button('保存并入库').trigger('click'); await flushPromises()
    const footer = body().get('.fabric-intake-footer').text()
    expect(footer).toContain('差异已保存，未增加库存')
    expect(footer).not.toContain('入库成功')
    await vi.advanceTimersByTimeAsync(3000)
    expect(wrapper!.emitted('saved')).toEqual([[receipt]])
  })
  it('distinguishes a reversed manual receipt when confirmation comes from a read', async () => {
    await openManual()
    api.receiveManual.mockRejectedValueOnce(new Error('连接中断'))
    api.manualReceiptResult.mockResolvedValueOnce({ ...manualResult, reversed: true })
    await button('保存并入库').trigger('click'); await flushPromises()
    await vi.advanceTimersByTimeAsync(4000)
    expect(body().text()).toContain('原入库单已冲销')
    expect(body().text()).not.toContain('入库成功')
    expect(wrapper!.emitted('saved')).toBeUndefined()
    expect(api.receiveManual).toHaveBeenCalledOnce()
  })
  it('loads posted receipt/stock views and clears protected records on a denied query', async () => {
    api.stock.mockResolvedValue({ total: 1, items: [{ id: 'B1', receipt_id: 'R1', movement_id: 'M1', facts: source.facts, quantity: '0.3', unit: '码', material_category: 'FABRIC', location_id: 'A01', location: '一仓／A01', dye_lot: '', roll_no: '', receipt_date: '2026-09-16', accounting_month: '2026-09', delivery_reference: 'DN1' }] })
    wrapper = mount(Records, { props: { mode: 'stock' }, global: { plugins: [await router(), createPinia()] } }); await flushPromises()
    expect(wrapper!.text()).toContain('0.3 码')
    expect(wrapper!.text()).toContain('期初、退料、调仓和盘点不计入本页')
    api.stock.mockRejectedValue({ response: { status: 403, data: { detail: '无权限' } }, isAxiosError: true })
    await wrapper!.get('form').trigger('submit'); await flushPromises()
    expect(wrapper!.findAll('tbody tr')).toHaveLength(0)
    expect(wrapper!.text()).toContain('无权限')
    await wrapper!.setProps({ mode: 'receipts' }); await flushPromises()
    expect(api.receipts).toHaveBeenCalledWith('', 0, expect.objectContaining({ sort: 'RECEIPT_DESC' }))
  })
})


describe('purchase receipt v2 differences', () => {
  it('shows default zero anomalies and updates the return summary as they change', async () => {
    await open(); await fill()
    for (const label of ['破损数量', '拒收数量', '其他不可用']) {
      const field = body().get<HTMLInputElement>('[aria-label="第1项' + label + '"]')
      expect(field.isVisible()).toBe(true)
      expect(field.element.value).toBe('0')
    }
    expect(button('记录破损 / 拒收')).toBeUndefined()
    expect(body().get('[aria-label="本次数量汇总"]').text()).not.toContain('当场退供应商')
    await body().get('[aria-label="第1项拒收数量"]').setValue('0.05')
    expect(body().get('[aria-label="本次数量汇总"]').text()).toContain('当场退供应商 0.05 码')
  })
  it('calculates net quantity separately from actual counted and returned quantities', async () => {
    await open({ ...source, warehouse_outstanding_quantity: '1000' }); await fill()
    await body().get('[aria-label="第1项实点数量"]').setValue('980')
    await body().get('[aria-label="第1项拒收数量"]').setValue('20')
    expect(body().get('[aria-label="第1项入库数量"]').text()).toBe('960')
    const summary = body().get('[aria-label="本次数量汇总"]')
    expect(summary.text()).toContain('实点合计 980 码 · 净入库合计 960 码')
    expect(summary.text()).toContain('当场退供应商 20 码（破损 0 / 拒收 20 / 其他 0）')
    api.receive.mockResolvedValue({ id: 'V2', quantity: '960', stock_posted: true })
    await button('保存并入库').trigger('click'); await flushPromises()
    expect(api.receive).toHaveBeenCalledWith('L1', expect.objectContaining({
      expected_source_revision: 2, expected_receipt_count: 0, delivery_quantity: '980',
      batches: [expect.objectContaining({ quantity: '960', counted_quantity: '980', damaged_quantity: '0', rejected_quantity: '20', other_unusable_quantity: '0' })],
    }))
  })
  it('recomputes the exact delivery total at save after editing a split', async () => {
    await open(); await fill()
    await body().get('[aria-label="第1项实点数量"]').setValue('0')
    expect(button('保存并入库').attributes('disabled')).toBeDefined()
    await body().get('[aria-label="第1项实点数量"]').setValue('10.125')
    await body().get('[aria-label="第1项拒收数量"]').setValue('0.125')
    await button('＋ 增加明细').trigger('click')
    expect(button('保存并入库').attributes('disabled')).toBeDefined()
    await body().get('[aria-label="第2项实点数量"]').setValue('5.375')
    await body().get('[aria-label="第2项仓位"]').setValue('一仓／A02')
    await body().get('[aria-label="第2项缸号"]').setValue('0002')
    await body().get('[aria-label="第2项实点数量"]').setValue('5.25')
    expect(body().get('[aria-label="本次数量汇总"]').text()).toContain('实点合计 15.375 码 · 净入库合计 15.25 码')
    api.receive.mockResolvedValue({ id: 'split-counted' })
    await button('保存并入库').trigger('click'); await flushPromises()
    expect(api.receive).toHaveBeenCalledWith('L1', expect.objectContaining({ delivery_quantity: '15.375', batches: [
      expect.objectContaining({ counted_quantity: '10.125', rejected_quantity: '0.125', quantity: '10' }),
      expect.objectContaining({ counted_quantity: '5.25', quantity: '5.25' }),
    ] }))
  })
  it.each([
    ['实点数量', ''], ['实点数量', '-1'], ['实点数量', '1e2'], ['实点数量', '0.0000001'],
    ['破损数量', '-1'], ['拒收数量', '0.2'], ['其他不可用', ''],
  ])('blocks invalid %s = %s', async (field, value) => {
    await open(); await fill()
    await body().get(`[aria-label="第1项${field}"]`).setValue(value)
    expect(button('保存并入库').attributes('disabled')).toBeDefined()
    await body().get('form').trigger('submit'); expect(api.receive).not.toHaveBeenCalled()
  })
  it('accepts zero stock with separate damage and other evidence and zero price amount', async () => {
    await open(); await fill()
    await body().get('[aria-label="第1项实点数量"]').setValue('10')
    await body().get('[aria-label="第1项破损数量"]').setValue('2')
    await body().get('[aria-label="第1项拒收数量"]').setValue('5')
    await body().get('[aria-label="第1项其他不可用"]').setValue('3')
    await body().get('[aria-label="入库单价"]').setValue('5')
    expect(body().text()).toContain('本次全部不可用，只登记差异，不增加库存')
    expect(body().get('.receipt-price-amount').text()).toContain('0.00 CNY')
    expect(button('保存并入库').attributes('disabled')).toBeUndefined()
    api.receive.mockResolvedValue({ id: 'ZERO', quantity: '0', stock_posted: false })
    await button('保存并入库').trigger('click'); await flushPromises()
    expect(api.receive.mock.calls[0]![1].batches[0]).toMatchObject({ quantity: '0', counted_quantity: '10', damaged_quantity: '2', rejected_quantity: '5', other_unusable_quantity: '3' })
  })
  it('blocks an already returned roll on the original note, then allows the new delivery note', async () => {
    await open(); await fill()
    await body().get('[aria-label="第1项卷号"]').setValue('A1')
    await body().get('[aria-label="第1项实点数量"]').setValue('10')
    await body().get('[aria-label="第1项拒收数量"]').setValue('10')
    api.checkRolls.mockResolvedValueOnce({ duplicates: ['卷号 A1 已退回供应商 10 码'], warnings: [] })
    await body().get('form').trigger('submit'); await flushPromises()
    expect(api.checkRolls).toHaveBeenCalledWith('DN-001', [
      { source_line_id: 'L1', rolls: [{ dye_lot: '0001', roll_no: 'A1' }] },
    ], expect.anything())
    expect(body().text()).toContain('卷号 A1 已退回供应商 10 码')
    expect(button('保存并入库').attributes('disabled')).toBeDefined()
    await body().get('form').trigger('submit')
    expect(api.receive).not.toHaveBeenCalled()
    await body().get('[aria-label="送货依据编号"]').setValue('DN-002')
    await body().get('[aria-label="第1项拒收数量"]').setValue('0')
    api.receive.mockResolvedValue({ id: 'NEW', quantity: '10', stock_posted: true })
    await body().get('form').trigger('submit'); await flushPromises()
    expect(api.receive).toHaveBeenCalledTimes(1)
    expect(api.receive.mock.calls[0]![1].delivery_reference).toBe('DN-002')
  })
  it('adds a same-dye roll without copying physical quantities and rejects duplicate roll/bin', async () => {
    await open(); await fill()
    await body().get('[aria-label="第1项卷号"]').setValue('0002')
    await body().get('[aria-label="第1项破损数量"]').setValue('0.01')
    await body().get('[aria-label="送货单日期"]').setValue('2026-09-13')
    await body().get('[aria-label="第1项同缸新增一卷"]').trigger('click')
    expect(body().get<HTMLInputElement>('[aria-label="送货单日期"]').element.value).toBe('2026-09-13')
    expect(body().get('tbody tr').findAll('button').at(-1)?.text()).toBe('移除')
    for (const [field, value] of [['缸号','0001'], ['卷号',''], ['实点数量',''], ['破损数量','0'], ['拒收数量','0'], ['其他不可用','0']]) {
      expect(body().get<HTMLInputElement>(`[aria-label="第2项${field}"]`).element.value).toBe(value)
    }
    expect(body().get<HTMLInputElement>('[aria-label="第2项仓位"]').element.value).toBe('')
    expect(button('保存并入库').attributes('disabled')).toBeDefined()
    await body().get('[aria-label="第2项实点数量"]').setValue('1')
    await body().get('[aria-label="第2项卷号"]').setValue('0002')
    await body().get('[aria-label="第2项仓位"]').setValue('一仓／A01')
    expect(body().text()).toContain('第 1 项和第 2 项的缸号、卷号和仓位相同')
    expect(button('保存并入库').attributes('disabled')).toBeDefined()
    await body().get('[aria-label="第1项卷号"]').setValue('')
    await body().get('[aria-label="第2项卷号"]').setValue('')
    expect(button('保存并入库').attributes('disabled')).toBeUndefined()
    await body().get('[aria-label="第1项卷号"]').setValue('0002')
    await body().get('[aria-label="第2项卷号"]').setValue('0002')
    await body().get('[aria-label="第2项仓位"]').setValue('一仓／A02')
    expect(button('保存并入库').attributes('disabled')).toBeUndefined()
  })
  it('previews packaging from counted yards in each bin and submits only the standard and note', async () => {
    await open(); await fill()
    await body().get('[aria-label="第1项实点数量"]').setValue('23')
    await body().get('[aria-label="第1项拒收数量"]').setValue('2')
    await body().get('[aria-label="第1项同缸新增一卷"]').trigger('click')
    await body().get('[aria-label="第2项实点数量"]').setValue('40')
    await body().get('[aria-label="第2项仓位"]').setValue('一仓／A02')
    await body().findAll('summary').find(item => item.text() === '交接包装（选填）')!.trigger('click')
    await body().get('[aria-label="整捆标准"]').setValue('20')
    await body().get('[aria-label="包装备注"]').setValue('尾捆单独扎')
    const groups = body().get('[aria-label="交接包装预览"]').findAll('li').map(group => group.text())
    expect(groups).toHaveLength(2)
    expect(groups[0]).toContain('实点 23 码 · 1 整捆（每捆 20 码） · 1 尾捆 3 码')
    expect(groups[1]).toContain('实点 40 码 · 2 整捆（每捆 20 码）')
    expect(groups[1]).not.toContain('尾捆')
    expect(body().get('[aria-label="第1项入库数量"]').text()).toBe('21')
    if (body().find('[aria-label="超收说明"]').exists()) await body().get('[aria-label="超收说明"]').setValue('按本次实物验收')
    api.receive.mockResolvedValueOnce({ id: 'packaging' })
    await body().get('form').trigger('submit'); await flushPromises()
    expect(api.receive.mock.calls[0]![1].packaging).toEqual({ standard_quantity: '20', note: '尾捆单独扎' })
  })
  it('requires overage reason only for accepted, not counted', async () => {
    await open(); await fill()
    await body().get('[aria-label="第1项实点数量"]').setValue('60')
    await body().get('[aria-label="第1项拒收数量"]').setValue('10')
    expect(body().find('[aria-label="超收说明"]').exists()).toBe(false)
    expect(button('保存并入库').attributes('disabled')).toBeUndefined()
    await body().get('[aria-label="第1项拒收数量"]').setValue('9')
    expect(button('保存并入库').attributes('disabled')).toBeDefined()
  })
  it('shows a zero-stock success notice after saving from the purchase workspace', async () => {
    wrapper = mount(Workspace, { props: { mode: 'pending' }, attachTo: document.body, global: { plugins: [await router(), createPinia()] } }); await flushPromises()
    await button('按采购明细').trigger('click'); await flushPromises()
    await wrapper!.get('tbody').findAll('button').find(item => item.text() === '登记入库')!.trigger('click'); await flushPromises(); await fill()
    await body().get('[aria-label="第1项拒收数量"]').setValue('0.1')
    api.receive.mockResolvedValue({ id: 'ZERO', quantity: '0', unit: '码', stock_posted: false })
    await button('保存并入库').trigger('click'); await flushPromises()
    expect(wrapper.text()).toContain('本次入库 0，全部为差异/退供应商；未增加库存')
    expect(wrapper.text()).not.toContain('已计入待检库存')
  })
  it('renders difference evidence and zero-stock status without an empty stock table', async () => {
    const record: FabricReceipt = { id: 'R0', source_line_id: 'L1', source_revision: 2, facts: source.facts, quantity: '0', unit: '码',
      material_category: 'FABRIC', stock_posted: false, receipt_date: '2026-10-06', accounting_month: '2026-10',
      prior_received_quantity: '50', delivery_reference: 'DN-001', difference_reason: '', note: '', actor_name: '仓管员',
      occurred_at: '2026-10-06T10:00:00+08:00', batches: [], delivered_quantity: '1000', counted_quantity: '980',
      accepted_quantity: '0', damaged_quantity: '10', rejected_quantity: '960', other_unusable_quantity: '10', shortage_quantity: '20', returned_to_supplier: '980',
      receipt_lines: [{ batch_id: null, location: '一仓／A01', dye_lot: '0001', roll_no: '0002', counted_quantity: '980',
        damaged_quantity: '10', rejected_quantity: '960', other_unusable_quantity: '10', accepted_quantity: '0', returned_to_supplier: '980',
        shortage_quantity: '20', shortage_scope: 'RECEIPT', disposition: 'RETURNED_TO_SUPPLIER' }],
    }
    wrapper = mount(Detail, { props: { record }, attachTo: document.body, global: { plugins: [await router()] } }); await flushPromises()
    expect(body().text()).toContain('本次入库 0，全部为差异/退供应商')
    expect(body().get('.receipt-differences').text()).toContain('退供应商合计980 码')
    expect(body().get('[aria-label="逐卷差异"]').text()).toContain('不可用量当场退供应商')
    expect(body().find('[aria-label="入库批次明细"]').exists()).toBe(false)
    await wrapper.setProps({ record: { ...record, quantity: '1000', accepted_quantity: '1000', counted_quantity: '1000', shortage_quantity: '0', returned_to_supplier: '0', stock_posted: true } })
    expect(body().find('.receipt-differences').exists()).toBe(false)
    await wrapper.setProps({ record: { ...record, quantity: '10', stock_posted: true, receipt_lines: undefined } })
    expect(body().find('.receipt-differences').exists()).toBe(false)
  })
})
