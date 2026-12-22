import * as summary from '@/features/carton-procurement/scheduleSummary'
import {
  setupCartonWorkspace, routeState, authStoreMock, authStoreState, scheduleMarksApiMock, cartonApiMock, mountView, findButton, businessDateOffset,
  orderFixture, mockReceiptWorkspace, pendingScheduleFixture, mockWeeklySchedule, summaryRow, summaryPage,
} from './cartonProcurementHarness'
import { defineComponent } from 'vue'
import { flushPromises } from '@vue/test-utils'
import { beforeEach, afterEach, describe, expect, it, vi } from 'vitest'
import type { CartonImportBatchResponse } from '@/api/cartonProcurement'
import CartonQuickAssetLibrary from '@/components/CartonQuickAssetLibrary.vue'
import { readScheduleSource, readScheduleSummary } from '@/features/carton-procurement/scheduleSummary'

describe('Effective weekly schedule workspace', () => {
  setupCartonWorkspace()
  beforeEach(() => {
    vi.spyOn(summary, 'readScheduleSummary').mockResolvedValue(summaryPage())
    vi.spyOn(summary, 'readScheduleSource')
  })
  afterEach(() => vi.restoreAllMocks())

  it('refreshes PO-less proof after importing a new source without a page reload', async () => {
    const source = pendingScheduleFixture('SC-IMPORT-PROOF', 4, { match_basis: 'CONTRACT_ITEM_QUANTITY_PACKING', match_status: 'MATCHED' })
    const plain = { ...orderFixture('CT-IMPORT-PROOF', businessDateOffset(5), 'CONFIRMED'),
      contract_no: source.contract_no!, item_no: source.item_no!, customer_po: '', product_order_quantity: '240' }
    mockReceiptWorkspace([plain])
    const batch = mockWeeklySchedule([source])
    cartonApiMock.listImports.mockResolvedValue([])
    cartonApiMock.uploadWeeklySchedule.mockResolvedValue(batch)
    let finishRead!: (page: ReturnType<typeof summaryPage>) => void
    vi.mocked(readScheduleSummary).mockResolvedValueOnce(summaryPage())
      .mockImplementationOnce(() => new Promise(resolve => { finishRead = resolve }))
    const wrapper = mountView('weekly-check', { Teleport: true }); await flushPromises()
    await findButton(wrapper, '补导排期').trigger('click'); await flushPromises()
    await wrapper.get('[aria-label="业务排期导入客户"]').setValue('DICKIE')
    const input = wrapper.get<HTMLInputElement>('[aria-label="选择每周排期文件"]')
    Object.defineProperty(input.element, 'files', { configurable: true, value: [new File(['schedule'], 'new-proof.xlsx')] })
    await input.trigger('change'); await flushPromises()
    await wrapper.get('#carton-weekly-import').trigger('submit'); await flushPromises()
    expect(readScheduleSummary).toHaveBeenCalledTimes(2)
    expect(wrapper.find('[data-testid="carton-schedule-summary"] [data-source-id]').exists()).toBe(false)
    finishRead(summaryPage(summaryRow(source, { can_order: false, label: '待核对并确认下单',
      orders: [{ order_no: plain.order_no, status: plain.status }] })))
    await flushPromises()
    const row = wrapper.get('[data-testid="carton-schedule-summary"] [data-source-id]')
    expect(row.text()).toContain('CT-IMPORT-PROOF')
    expect(row.text()).toContain('查看原单')
    expect(row.findAll('button').some(button => button.text() === '去下单')).toBe(false)
    expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('retains live evidence when a reminder-mode switch supersedes the initial summary', async () => {
    mockReceiptWorkspace([])
    let finish!: (page: ReturnType<typeof summaryPage>) => void
    vi.mocked(readScheduleSummary).mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
    const wrapper = mountView('weekly-check'); await flushPromises()
    await findButton(wrapper, '下周查货提醒').trigger('click'); await flushPromises()
    expect(cartonApiMock.listImportsPage).toHaveBeenCalledWith('huaxing',
      expect.objectContaining({ types: ['INSPECTION_SCHEDULE'] }))
    finish(summaryPage(summaryRow(pendingScheduleFixture('STALE-SUMMARY')))); await flushPromises()
    expect(wrapper.text()).not.toContain('STALE-SUMMARY')
    expect(wrapper.text()).not.toContain('未连接 · 只读预览')
    wrapper.unmount()
  })

  it.each(['0004685', ''])('loads the selected original row before prefilling its exact PO %s', async customer_po => {
    mockReceiptWorkspace([])
    const source = pendingScheduleFixture('SC-SOURCE', 7, { source_reference: 'SO-99', customer_po })
    const page = summaryPage(summaryRow(source, { batch_id: 'current' }))
    vi.mocked(readScheduleSummary).mockResolvedValue(page)
    vi.mocked(readScheduleSource).mockResolvedValue({ row: source, filename: '当前排期.xlsx' })
    const view = mountView('weekly-check')
    await flushPromises()
    expect(view.find('[aria-label="业务排期明细"]').exists()).toBe(false)
    await view.get('tr[data-source-id]').findAll('button').find(b => b.text() === '去下单')!.trigger('click')
    await flushPromises()
    expect(readScheduleSource).toHaveBeenCalledWith('huaxing', { batch_id: 'current', source_sheet: 'ITEM表', source_row: 7 })
    expect(view.get<HTMLInputElement>('[aria-label="客户 PO"]').element.value).toBe(customer_po)
    expect(view.get<HTMLInputElement>('[aria-label="合同号"]').element.value).toBe('SC-SOURCE')
    expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
  })

  it('keeps conflicting rows read-only and marks a valid selection across batches without combining different items', async () => {
    mockReceiptWorkspace([])
    const rows = ['A', 'B', 'DUP'].map(contract => summaryRow(pendingScheduleFixture(contract), { batch_id: contract }))
    const [a, b, dup] = rows
    vi.mocked(readScheduleSummary).mockResolvedValue(summaryPage(a!, { ...b!, item_no: 'OTHER' },
      { ...dup!, label: '同批业务订单重号', queue: 'ATTENTION', can_order: false }))
    cartonApiMock.setEffectiveScheduleOrderMarks.mockResolvedValue({ changed_count: 2 })
    const view = mountView('weekly-check')
    await flushPromises()
    const table = view.get('[data-testid="carton-schedule-summary"]')
    const conflict = table.findAll('tr[data-source-id]')[2]!
    expect(conflict.get('button[title="先核实重号"]').text()).toBe('核对原表')
    expect(conflict.find('input[type="checkbox"]').exists()).toBe(false)
    expect(conflict.findAll('button').some(button => ['标记已下单', '去下单'].includes(button.text()))).toBe(false)
    await table.get('[aria-label="勾选本页可操作排期"]').setValue(true)
    expect(table.findAll('button:enabled').some(button => button.text().includes('同货号批量下单'))).toBe(false)
    await findButton(view, '批量标记已下单（2）').trigger('click')
    await flushPromises()
    expect(cartonApiMock.setEffectiveScheduleOrderMarks).toHaveBeenCalledTimes(1)
    expect(cartonApiMock.setEffectiveScheduleOrderMarks).toHaveBeenCalledWith('huaxing',
      ['A', 'B'].map(batch_id => ({ batch_id, source_sheet: 'ITEM表', source_row: 4 })))
    expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    expect(readScheduleSummary).toHaveBeenCalledTimes(2)
  })

  it('reads only visible carton marks by batch and opens the correct read-only original despite a sibling error', async () => {
    mockReceiptWorkspace([])
    const source = pendingScheduleFixture('SC-MARKS')
    const rows = ['A', 'B', 'C'].map(batch_id => summaryRow(source, { batch_id, contract_no: batch_id }))
    vi.mocked(readScheduleSummary).mockResolvedValue(summaryPage(...rows, summaryRow(source, { batch_id: 'A', source_row: 10 })))
    scheduleMarksApiMock.get.mockImplementation(async (factory_id: string, batch_id: string) => {
      if (batch_id === 'B') throw new Error('读取失败')
      return { factory_id, batch_id, source_policy: 'ASSET_V1', rows: [{ source_sheet: 'ITEM表', source_row: 4,
        source_fingerprint: batch_id.repeat(64), status: batch_id === 'C' ? 'RESTRICTED' : 'UPLOADED',
        asset_ids: ['FILE-1'], status_label: '已确认（1）' }], assets: [] }
    })
    const view = mountView('weekly-check', { CartonQuickAssetLibrary: true })
    await flushPromises()
    expect(scheduleMarksApiMock.get).toHaveBeenCalledTimes(3)
    expect(scheduleMarksApiMock.get).toHaveBeenCalledWith('huaxing', 'A', expect.any(AbortSignal), [
      { source_sheet: 'ITEM表', source_row: 4 }, { source_sheet: 'ITEM表', source_row: 10 },
    ])
    expect(view.get('[aria-label="排期箱唛状态 B ITEM-SCHEDULE"]').text()).toContain('读取失败')
    expect(view.get('[aria-label="排期箱唛状态 C ITEM-SCHEDULE"]').text()).toContain('无客户权限')
    expect(view.find('[aria-label="查看排期箱唛 C ITEM-SCHEDULE"]').exists()).toBe(false)
    const errorRow = view.findAll('tr[data-source-id]')[1]!
    expect(errorRow.findAll('button').find(b => b.text() === '去下单')!.attributes('disabled')).toBeUndefined()
    await view.get('[aria-label="查看排期箱唛 A ITEM-SCHEDULE"]').trigger('click')
    await flushPromises()
    expect(view.getComponent(CartonQuickAssetLibrary).props()).toMatchObject({
      factoryId: 'huaxing', readOnly: true, documentContext: { source: 'SCHEDULE', id: 'A', sheet: 'ITEM表', row: 4, fingerprint: 'A'.repeat(64) },
    })
  })

  function prepareSupplier() {
    const order = orderFixture('SEND-SCHEDULE', businessDateOffset(3))
    mockReceiptWorkspace([order])
    const row = summaryRow(pendingScheduleFixture(order.contract_no), { can_order: false, supplier_send_candidate: true,
      orders: [{ order_no: order.order_no, status: order.status }] })
    vi.mocked(readScheduleSummary).mockResolvedValue(summaryPage(row))
    return { row, order }
  }

  const send = '[aria-label="发送排期订单 SC-SEND-SCHEDULE 给供应商"]'
  it('reads once, allows cancellation and sends exactly once only after explicit confirmation', async () => {
    const { order, row } = prepareSupplier()
    const view = mountView('weekly-check', { CartonOrderActionDialog: true })
    await flushPromises()
    const button = view.get(send)
    await Promise.all([button.trigger('click'), button.trigger('click')])
    await flushPromises()
    expect(cartonApiMock.selectedOrders).toHaveBeenCalledTimes(1)
    expect(cartonApiMock.selectedOrders).toHaveBeenCalledWith('huaxing', [order.order_no])
    const dialog = () => view.getComponent({ name: 'CartonOrderActionDialog' })
    expect(dialog().props('title')).toContain(order.order_no)
    dialog().vm.$emit('close')
    await flushPromises()
    expect(cartonApiMock.submitOrderToSupplier).not.toHaveBeenCalled()
    await view.get(send).trigger('click')
    await flushPromises()
    const sent = { ...order, status: 'PENDING_SUPPLIER' }
    cartonApiMock.submitOrderToSupplier.mockResolvedValue(sent)
    vi.mocked(readScheduleSummary).mockResolvedValue(summaryPage({ ...row, supplier_send_candidate: false,
      orders: [{ order_no: sent.order_no, status: sent.status }] }))
    dialog().vm.$emit('submit')
    dialog().vm.$emit('submit')
    await flushPromises()
    expect(cartonApiMock.submitOrderToSupplier).toHaveBeenCalledTimes(1)
    expect(cartonApiMock.submitOrderToSupplier).toHaveBeenCalledWith('huaxing', expect.objectContaining({ id: order.id }))
    expect(view.find(send).exists()).toBe(false)
    expect(view.get('[data-testid="carton-schedule-summary"]').text()).toContain('查看原单')
    expect(routeState.query.tab).toBe('weekly-check')
  })

  it.each(['issued', 'ambiguous', 'hold', 'older-server', 'read-only', 'other-factory'])('does not offer unsafe summary sending for %s', async reason => {
    const { row } = prepareSupplier()
    if (reason === 'issued') row.orders[0]!.status = 'PENDING_SUPPLIER'
    if (reason === 'ambiguous') row.orders.push({ order_no: 'SECOND', status: 'CONFIRMED' })
    if (reason === 'hold') row.supplier_send_candidate = false
    if (reason === 'older-server') delete row.supplier_send_candidate
    const restricted = ['read-only', 'other-factory'].includes(reason)
    if (restricted) authStoreMock.can.mockImplementation((permission: string, factory?: string) =>
      permission === 'carton_procurement:read' || (reason === 'other-factory' && factory === 'huadeng'))
    vi.mocked(readScheduleSummary).mockResolvedValue(summaryPage(row, summaryRow(pendingScheduleFixture('UNLINKED'))))
    const view = mountView('weekly-check')
    await flushPromises()
    expect(view.get('[data-testid="carton-schedule-summary"]').text()).toContain('查看原单')
    expect(view.find(send).exists()).toBe(false)
    if (restricted) {
      expect(view.find('tr[data-source-id] input[type=checkbox]').exists()).toBe(false)
      expect(view.findAll('tr[data-source-id] button').some(b => ['去下单', '标记已下单'].includes(b.text()))).toBe(false)
      expect(scheduleMarksApiMock.get).not.toHaveBeenCalled()
    }
    expect(cartonApiMock.submitOrderToSupplier).not.toHaveBeenCalled()
  })

  it.each(['success', 'failure'])('ignores late supplier POST %s after the acting account changes', async outcome => {
    const { order } = prepareSupplier()
    let finish!: () => void
    cartonApiMock.submitOrderToSupplier.mockImplementationOnce(() => new Promise((resolve, reject) => {
      finish = () => outcome === 'success'
        ? resolve({ ...order, status: 'PENDING_SUPPLIER' })
        : reject(new Error('previous account request'))
    }))
    const view = mountView('weekly-check', { CartonOrderActionDialog: true })
    await flushPromises()
    await view.get(send).trigger('click')
    await flushPromises()
    const dialog = () => view.findComponent({ name: 'CartonOrderActionDialog' })
    dialog().vm.$emit('submit')
    await flushPromises()
    expect(cartonApiMock.submitOrderToSupplier).toHaveBeenCalledTimes(1)
    authStoreState.authorizationVersion++
    await flushPromises()
    expect(dialog().exists()).toBe(false)
    await view.get(send).trigger('click')
    await flushPromises()
    expect(dialog().exists()).toBe(true)
    finish()
    await flushPromises()
    expect(dialog().exists()).toBe(true)
    expect(view.text()).not.toContain('previous account request')
    expect(cartonApiMock.submitOrderToSupplier).toHaveBeenCalledTimes(1)
  })

  it('closes a pending confirmation when the acting account changes', async () => {
    prepareSupplier()
    const view = mountView('weekly-check', { CartonOrderActionDialog: true })
    await flushPromises()
    await view.get(send).trigger('click')
    await flushPromises()
    expect(view.findComponent({ name: 'CartonOrderActionDialog' }).exists()).toBe(true)
    authStoreState.authorizationVersion++
    await flushPromises()
    expect(view.findComponent({ name: 'CartonOrderActionDialog' }).exists()).toBe(false)
    expect(cartonApiMock.submitOrderToSupplier).not.toHaveBeenCalled()
  })

  it.each(['wrong-order', 'wrong-factory', 'customer', 'issued', 'failed', 'viewer', 'refresh'])('rejects stale supplier confirmation after %s', async reason => {
    const { order } = prepareSupplier()
    let finish!: (orders: unknown[]) => void
    cartonApiMock.selectedOrders.mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
    const view = mountView('weekly-check', { CartonOrderActionDialog: true })
    await flushPromises()
    await view.get(send).trigger('click')
    if (reason === 'viewer') authStoreState.authorizationVersion++
    if (reason === 'refresh') await findButton(view, '刷新').trigger('click')
    await flushPromises()
    finish(reason === 'failed' ? [] : [{ ...order,
      order_no: reason === 'wrong-order' ? 'DIFFERENT' : order.order_no,
      factory_id: reason === 'wrong-factory' ? 'huadeng' : order.factory_id,
      customer_code: reason === 'customer' ? 'OTHER' : order.customer_code,
      status: reason === 'issued' ? 'PENDING_SUPPLIER' : order.status,
    }])
    await flushPromises()
    expect(view.findComponent({ name: 'CartonOrderActionDialog' }).exists()).toBe(false)
    expect(cartonApiMock.submitOrderToSupplier).not.toHaveBeenCalled()
  })
})
