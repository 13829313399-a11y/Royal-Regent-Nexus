import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { RouterLinkStub, flushPromises, mount, DOMWrapper, type VueWrapper } from '@vue/test-utils'
import { ref } from 'vue'
import { parseDate } from '@internationalized/date'
import DateRangeFilter from '@/components/DateRangeFilter.vue'
import Summary from '../FabricOrderSummary.vue'
import { inventorySearchKey } from '../inventorySearch'
import type { FabricOrderReport } from '@/api/warehouseOperations'
const api = vi.hoisted(() => ({ orderSummary: vi.fn() }))
vi.mock('@/api/warehouseOperations', () => ({ warehouseOperationsApi: api }))
const report: FabricOrderReport = {
  date_from: '', date_to: '', search: '', supplier: '', suppliers: ['纺织厂'], version: '1', basis: '记录结余，未接入历史期初',
  rows: [{ key: 'K', source_line_id: 'S', order_no: 'PO-001', production_no: 'FC-001', style_no: '', supplier: '纺织厂', item_code: '0001', item_name: '白布', unit: '码', linked: true, document_count: 2, opening: '50', inbound: '0', outbound: '4', adjustment: '1', balance: '47' }],
  totals: [{ unit: '码', opening: '50', inbound: '0', outbound: '4', adjustment: '1', balance: '47' }],
  details: [{ key: 'K', source_line_id: 'S', order_no: 'PO-001', production_no: 'FC-001', style_no: '', supplier: '纺织厂', item_code: '0001', item_name: '白布', unit: '码', linked: true, id: 'I', date: '2026-10-10', mode: 'OUTBOUND', label: '手动出库', quantity: '4', stock_change: '-4', moved_quantity: '0', source_no: 'IS-001', original_id: '', recipient: '车间一', location: 'A01', channel: 'MANUAL', actor_name: '仓管', reason: '', sequence: 1 }],
}
let wrapper: VueWrapper
beforeEach(() => { vi.resetAllMocks(); api.orderSummary.mockResolvedValue(structuredClone(report)) })
afterEach(() => { wrapper?.unmount(); document.body.innerHTML = ''; vi.useRealTimers() })
async function open() { wrapper = mount(Summary, { attachTo: document.body }); await flushPromises() }
describe('fabric order receiving issuing and adjustments', () => {
  it.each([
    ['', '', '全部已登记记录'], ['2026-12-01', '', '2026-12-01 起'],
    ['', '2026-12-16', '截至 2026-12-16'], ['2026-12-01', '2026-12-16', '2026-12-01 至 2026-12-16'],
  ])('describes the applied range without fake bounds (%s, %s)', async (date_from, date_to, text) => {
    api.orderSummary.mockResolvedValueOnce({ ...report, date_from, date_to })
    await open()
    expect(wrapper.get('.order-basis').text()).toBe('当前统计：' + text)
  })
  it('keeps trace links in the timeline and details and separates receipts sharing one paper number', async () => {
    const details = ['a', 'b'].map(id => ({ ...report.details[0]!, id, source_no: 'SAME',
      issue_id: 'issue-' + id, stock_batch_id: 'stock-' + id, packaging_receipt_id: 'receipt-' + id, packaging_group_id: '1' }))
    api.orderSummary.mockResolvedValue({ ...report, details })
    wrapper = mount(Summary, { attachTo: document.body, global: { stubs: { RouterLink: RouterLinkStub } } })
    await flushPromises()
    expect(wrapper.findAllComponents(RouterLinkStub)).toHaveLength(0)
    const links = () => wrapper.findAllComponents(RouterLinkStub).map(link => {
      const to = link.props('to')
      return typeof to === 'string' ? {} : to.query
    })
    await wrapper.get('tbody button').trigger('click')
    await flushPromises()
    expect(links()).toEqual(['a', 'b'].flatMap(id => [
      expect.objectContaining({ record: 'issue-' + id }), expect.objectContaining({ batch: 'stock-' + id }),
      expect.objectContaining({ receipt: 'receipt-' + id, packaging_group: '1' }),
    ]))
    await new DOMWrapper(document.body).get('[role="dialog"] button').trigger('click')
    await flushPromises()
    await wrapper.findAll('nav button').find(button => button.text() === '出库明细')!.trigger('click')
    await flushPromises()
    expect(links().map(link => link.receipt).filter(Boolean)).toEqual(['receipt-a', 'receipt-b'])
  })

  it('identifies subcontract receipts across summary, timeline and detail while keeping ordinary receipts distinct', async () => {
    const origin = { linked: false, order_no: '', subcontract_order_id: 'WW-001', subcontract_source_no: '纸单-092' }
    const row = { ...report.rows[0]!, ...origin }
    api.orderSummary.mockResolvedValue({ ...report, rows: [row, { ...row, key: 'ordinary', subcontract_order_id: '', subcontract_source_no: '' }],
      details: [
        { ...report.details[0]!, ...origin, mode: 'INBOUND', label: '委外回仓' },
        { ...report.details[0]!, ...origin, id: 'R', mode: 'INBOUND', label: '委外退厂返工', quantity: '-2', stock_change: '-2' },
        { ...report.details[0]!, ...origin, id: 'V', mode: 'INBOUND', label: '委外退厂返工冲销', quantity: '2', stock_change: '2' },
      ] })
    await open()
    const check = (text: string) => {
      for (const expected of ['委外回仓 · WW-001', '委外加工回仓，不扣减采购欠货', '纸单-092']) expect(text).toContain(expected)
    }
    check(wrapper.get('tbody').text())
    expect(wrapper.get('tbody').text()).toContain('未关联采购来源，不扣减采购欠货')
    await wrapper.findAll('button').find(button => button.text() === '订单流水')!.trigger('click')
    await flushPromises()
    const dialog = new DOMWrapper(document.body).get('[role="dialog"]')
    check(dialog.text())
    expect(dialog.text()).toContain('委外退厂返工冲销')
    expect(dialog.text()).toContain('-2 码')
    await dialog.findAll('button').find(button => button.text() === '关闭流水')!.trigger('click')
    await wrapper.findAll('nav button').find(button => button.text() === '入库明细')!.trigger('click')
    check(wrapper.get('tbody').text())
    expect(wrapper.get('tbody td').text()).toContain('委外回仓')
    expect(wrapper.get('tbody').text()).toContain('委外退厂返工')
  })
  it('shows the carton four-view structure and original-unit balance with order timeline', async () => {
    await open()
    expect(wrapper.get('nav').text()).toBe('订单汇总入库明细出库明细调整明细')
    expect(wrapper.get('tbody').text()).toContain('PO-001')
    expect(wrapper.get('.balance').text()).toBe('47')
    await wrapper.findAll('button').find(button => button.text() === '订单流水')!.trigger('click'); await flushPromises()
    const body = new DOMWrapper(document.body)
    expect(body.get('[role="dialog"]').text()).toContain('-4 码')
    await body.findAll('button').find(button => button.text() === '关闭流水')!.trigger('click')
    await wrapper.findAll('nav button').find(button => button.text() === '出库明细')!.trigger('click')
    expect(wrapper.get('tbody').text()).toContain('IS-001')
    expect(wrapper.get('tbody').text()).toContain('车间一')
  })
  it('displays exact quantities without trailing decimal zeroes in totals, details and timeline', async () => {
    const quantities = { opening: '0.000000', inbound: '448.000000', outbound: '4.125000', adjustment: '-0.000001', balance: '443.874999' }
    const issue = { ...report.details[0]!, quantity: '4.125000', stock_change: '-4.125000', moved_quantity: '0.000000' }
    api.orderSummary.mockResolvedValue({
      ...report,
      rows: [{ ...report.rows[0]!, ...quantities }],
      totals: [{ unit: '码', ...quantities }],
      details: [issue, {
        ...issue, id: 'T', mode: 'ADJUSTMENT', label: '调仓', quantity: '0.000000',
        stock_change: '0.000000', moved_quantity: '12.500000',
      }],
    })
    await open()
    const expected = ['0', '448', '4.125', '-0.000001', '443.874999']
    expect(wrapper.findAll('.order-totals dd').map(value => value.text())).toEqual(expected)
    expect(wrapper.findAll('tbody td').slice(4, 9).map(value => value.text())).toEqual(expected)
    await wrapper.findAll('button').find(button => button.text() === '订单流水')!.trigger('click')
    await flushPromises()
    const body = new DOMWrapper(document.body)
    const dialog = body.get('[role="dialog"]')
    expect(dialog.text()).toContain('-4.125 码')
    expect(dialog.text()).toContain('调仓 12.5 码')
    expect(dialog.text()).not.toContain('调仓 0')
    await dialog.findAll('button').find(button => button.text() === '关闭流水')!.trigger('click')
    await wrapper.findAll('nav button').find(button => button.text() === '调整明细')!.trigger('click')
    expect(wrapper.findAll('tbody td').slice(4, 6).map(value => value.text())).toEqual(['0 码', '12.5 码'])
  })
  it('applies a completed date range with supplier and keyword, and clears both date bounds together', async () => {
    await open()
    await wrapper.get('[aria-label="订单收发关键字"]').setValue(' PO-001 ')
    await wrapper.get('[aria-label="订单收发供应商"]').setValue('纺织厂')
    expect(api.orderSummary).toHaveBeenCalledTimes(1)
    wrapper.getComponent(DateRangeFilter).vm.$emit('update:modelValue', { start: parseDate('2026-10-01'), end: parseDate('2026-10-13') }); await flushPromises()
    expect(api.orderSummary).toHaveBeenCalledTimes(2)
    expect(api.orderSummary).toHaveBeenLastCalledWith({ date_from: '2026-10-01', date_to: '2026-10-13', search: 'PO-001', supplier: '纺织厂' })
    wrapper.getComponent(DateRangeFilter).vm.$emit('update:modelValue', { start: undefined, end: undefined }); await flushPromises()
    expect(api.orderSummary).toHaveBeenLastCalledWith({ date_from: '', date_to: '', search: 'PO-001', supplier: '纺织厂' })
  })
  it('clears old balances on permission failure and ignores responses after unmount', async () => {
    await open()
    api.orderSummary.mockRejectedValueOnce({ isAxiosError: true, response: { status: 403, data: { detail: '无查询权限' } } })
    await wrapper.get('form').trigger('submit'); await flushPromises()
    expect(wrapper.find('table').exists()).toBe(false)
    expect(wrapper.get('[role="alert"]').text()).toContain('无查询权限')
    let resolve!: (value: FabricOrderReport) => void
    api.orderSummary.mockReturnValueOnce(new Promise(done => { resolve = done }))
    await wrapper.get('form').trigger('submit')
    wrapper.unmount(); resolve(report); await flushPromises()
    expect(document.body.textContent).not.toContain('PO-001')
  })
  it('uses the shared header query, discards stale results and cancels debounce on Enter or reset', async () => {
    vi.useFakeTimers()
    const search = ref(''), submitted = ref(0)
    let resolveOld!: (value: FabricOrderReport) => void
    api.orderSummary.mockReturnValueOnce(new Promise(done => { resolveOld = done }))
    wrapper = mount(Summary, { global: { provide: { [inventorySearchKey as symbol]: { search, submitted, active: ref(true) } } } })
    expect(wrapper.find('[aria-label="订单收发关键字"]').exists()).toBe(false)
    search.value = ' PO-002 '
    resolveOld(report); await flushPromises()
    expect(wrapper.find('table').exists()).toBe(false)
    expect(wrapper.text()).toContain('正在核对')
    await vi.advanceTimersByTimeAsync(349)
    expect(api.orderSummary).toHaveBeenCalledTimes(1)
    await vi.advanceTimersByTimeAsync(1); await flushPromises()
    expect(api.orderSummary).toHaveBeenLastCalledWith(expect.objectContaining({ search: 'PO-002' }))
    search.value = 'PO-003'; submitted.value++; await flushPromises()
    expect(api.orderSummary).toHaveBeenCalledTimes(3)
    await vi.advanceTimersByTimeAsync(400)
    expect(api.orderSummary).toHaveBeenCalledTimes(3)
    await wrapper.findAll('button').find(button => button.text() === '清空筛选')!.trigger('click'); await flushPromises()
    expect(search.value).toBe('')
    expect(api.orderSummary).toHaveBeenLastCalledWith({ date_from: '', date_to: '', search: '', supplier: '' })
    await vi.advanceTimersByTimeAsync(400)
    expect(api.orderSummary).toHaveBeenCalledTimes(4)
  })
})
