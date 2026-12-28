import { afterEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import { monthlySearchKey } from '../inventorySearch'
import { DOMWrapper, flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import Report from '../FabricCustomerInventory.vue'
import Field from '../FabricCustomerNameField.vue'
import type { CustomerInventoryBatch, CustomerInventoryReport } from '@/api/fabricCustomerInventory'

const api = vi.hoisted(() => ({ report: vi.fn(), export: vi.fn(), suggestions: vi.fn() }))
vi.mock('@/api/fabricCustomerInventory', () => ({ fabricCustomerInventoryApi: api, unassignedCustomer: '未注明客户' }))
const row: CustomerInventoryBatch = { id: 'B01', original_batch_id: 'B01', item_code: '000031', item_name: '蓝色布', unit: '码',
  customer_name: '北岸客户', currency: 'CNY', quantity: '9.000000', unit_price: '4.00', price_unit: '码', amount: '36.00',
  status: 'VALUED', unpriced_quantity: '0', conversion_quantity: '0', warehouse: '一仓', location: '一仓／A01', location_key: 'A01',
  price_basis: '原入库单据', source_no: '000098', receipt_date: '2026-11-18', source_document: 'R01' }
const report: CustomerInventoryReport = {
  groups: [{ customer_name: row.customer_name, currency: row.currency, batch_count: 1, amount: row.amount,
    units: [row], items: [{ ...row, batches: [row] }] },
  { customer_name: '', currency: '', batch_count: 1, amount: null,
    units: [{ unit: '米', quantity: '5', unpriced_quantity: '3', conversion_quantity: '2' }], items: [] }],
  version: 'report-v1', batch_count: 2, units: [{ unit: '码', quantity: '9', unpriced_quantity: '0', conversion_quantity: '0' },
    { unit: '米', quantity: '5', unpriced_quantity: '3', conversion_quantity: '2' }],
  options: { customers: ['', '北岸客户'], currencies: ['', 'CNY'], warehouses: ['一仓'], locations: [{ key: 'A01', label: '一仓／A01', warehouse: '一仓' }] },
}

let wrapper: VueWrapper | undefined
afterEach(() => { wrapper?.unmount(); wrapper = undefined; document.body.innerHTML = ''; vi.restoreAllMocks(); vi.unstubAllGlobals(); vi.useRealTimers() })

describe('fabric inventory by customer', () => {
  it('shows amounts and exceptions by group, then opens the original price evidence', async () => {
    api.report.mockResolvedValue(report)
    wrapper = mount(Report, { attachTo: document.body }); await flushPromises()
    const groups = wrapper.findAll('.customer-group')
    expect(groups[0]!.text()).toContain('36.00 CNY')
    expect(groups[1]!.text()).toContain('未注明客户')
    expect(groups[1]!.text()).toContain('待核价 3 米')
    expect(groups[1]!.text()).toContain('待换算 2 米')
    const expand = groups[0]!.get('button[aria-expanded]')
    await expand.trigger('click')
    expect(expand.attributes('aria-expanded')).toBe('true')
    expect(groups[0]!.get('tbody').text()).toContain('000031')
    await groups[0]!.get('.customer-name').trigger('click'); await flushPromises()
    const dialog = new DOMWrapper(document.body).get('[role="dialog"]')
    expect(dialog.text()).toContain('000098')
    expect(dialog.text()).toContain('4.00 CNY / 码')
    expect(dialog.text()).toContain('9 码')
    expect(dialog.text()).not.toContain('9.000000')
    expect(dialog.text()).toContain('原入库单据')
    expect(dialog.text()).toContain('一仓／A01')
  })

  it('downloads the applied filters at the rendered version and distinguishes unassigned from all', async () => {
    api.report.mockResolvedValue(report)
    api.export.mockResolvedValue(new Blob())
    vi.stubGlobal('URL', { createObjectURL: vi.fn(() => 'blob:test'), revokeObjectURL: vi.fn() })
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
    wrapper = mount(Report, { attachTo: document.body }); await flushPromises()
    const download = wrapper.get('.customer-filters .fabric-list-actions button')
    await wrapper.get('[aria-label="库存截止日期"]').setValue('2026-11-18')
    await wrapper.get('[aria-label="客户筛选"]').setValue('c:')
    await wrapper.get('[aria-label="物料关键字"]').setValue('000031')
    await wrapper.get('[aria-label="仓库筛选"]').setValue('一仓')
    await wrapper.get('[aria-label="仓位筛选"]').setValue('A01')
    await wrapper.get('[aria-label="币种筛选"]').setValue('c:CNY')
    expect(download.attributes('disabled')).toBeDefined()
    await wrapper.get('form').trigger('submit'); await flushPromises()
    const query = { through: '2026-11-18', customer: '', search: '000031', warehouse: '一仓', location_key: 'A01', currency: 'CNY' }
    expect(api.report).toHaveBeenLastCalledWith(query, expect.any(AbortSignal))
    await download.trigger('click'); await flushPromises()
    expect(api.export).toHaveBeenCalledWith(query, 'report-v1')
  })

  it('uses the shell material search on submit and clears it when resetting the report', async () => {
    api.report.mockResolvedValue(report)
    const search = ref(''), submitted = ref(0), active = ref(true)
    wrapper = mount(Report, { global: { provide: { [monthlySearchKey]: { search, submitted, active } } } })
    await flushPromises()

    expect(wrapper.find('.customer-filters input[type=search]').exists()).toBe(false)
    search.value = ' 000031 '
    submitted.value++
    await flushPromises()
    expect(api.report).toHaveBeenLastCalledWith(expect.objectContaining({ search: '000031' }), expect.any(AbortSignal))

    await wrapper.get('.filter-buttons button[type=button]').trigger('click')
    await flushPromises()
    expect(search.value).toBe('')
    expect(api.report).toHaveBeenLastCalledWith(expect.objectContaining({ search: undefined }), expect.any(AbortSignal))

    active.value = false
    await flushPromises()
    expect(wrapper.get('.customer-filters input[type=search]').attributes('aria-label')).toBe('物料关键字')
  })

  it('provides non-blocking suggestions and accepts a free-text customer', async () => {
    vi.useFakeTimers()
    api.suggestions.mockResolvedValue(['北岸客户'])
    wrapper = mount(Field, { props: { modelValue: '北' } })
    const field = wrapper.get('input')
    await field.trigger('focus')
    await vi.advanceTimersByTimeAsync(200)
    expect(api.suggestions).toHaveBeenCalledWith('北', expect.any(AbortSignal))
    expect(wrapper.get('datalist option').attributes('value')).toBe('北岸客户')
    await field.setValue('新客户')
    expect(wrapper.emitted('update:modelValue')).toEqual([['新客户']])
  })
})
