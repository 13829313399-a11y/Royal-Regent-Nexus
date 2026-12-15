import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { DOMWrapper, flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import ReceiptDetail from '../FabricReceiptDetail.vue'
import StockLedger from '../WarehouseStockLedger.vue'
import type { FabricReceipt, ReceiptMetadataEvent, ReceiptMetadataPreview } from '@/api/fabricReceiving'
import type { WarehouseBatch } from '@/api/warehouseOperations'

const api = vi.hoisted(() => ({ metadata: vi.fn(), correctMetadata: vi.fn(), handoverDetail: vi.fn() }))
vi.mock('@/api/fabricReceiving', () => ({
  fabricReceivingApi: api, materialCategoryLabels: { FABRIC: '布料', ACCESSORY: '辅料', THREAD: '线' },
}))
const ui = () => new DOMWrapper(document.body)
const button = (text: string) => ui().findAll('button').find(button => button.text() === text)
const editReceipt = '更正单号 / 缸卷号 / 客户', editBatch = '更正缸卷号 / 客户'
const stubs = { RouterLink: { template: '<a><slot /></a>' }, DateRangeFilter: true }
const batch: WarehouseBatch = {
  id: 'TRANSFER-1', item_code: 'TEST', item_name: '白色布', unit: '码', material_category: 'FABRIC', process_state: '',
  location: '一仓/A02', lot: 'A1', roll_no: '1', quantity: '9', available_quantity: '9', quality_status: 'QUALIFIED',
  source_no: 'DN-001', source_document: 'BATCH-1', received_on: '2026-11-02', counterparty: '测试供应商',
  production_no: '', location_verified: true, metadata_editable: true,
}
const base: ReceiptMetadataPreview = {
  receipt_id: 'R1', batch_id: null, revision: 4, reference_locked: false, delivery_reference: 'DN-001',
  note: '纸单备注', history: [], batches: [{ batch_id: 'BATCH-1', location: '一仓/A01', dye_lot: 'A1', roll_no: '1' }],
}
const original: FabricReceipt = {
  id: 'R1', facts: { material_name: '白色布', material_code: 'TEST', supplier: '测试供应商' } as FabricReceipt['facts'],
  unit: '码', material_category: 'FABRIC', source_line_id: 'L1', source_revision: 1, quantity: '12',
  prior_received_quantity: null, receipt_date: '2026-11-02', accounting_month: '2026-11',
  delivery_reference: 'DN-001', difference_reason: '', note: '纸单备注', actor_name: '仓管',
  occurred_at: '2026-11-02T10:00:00+08:00', stock_posted: true,
  batches: [{ id: 'BATCH-1', location: '一仓/A01', dye_lot: 'A1', roll_no: '1', quality_status: 'PENDING_INSPECTION', quantity: '12' }],
}
const event: ReceiptMetadataEvent = {
  id: 'E1', actor_name: '仓主管', occurred_at: '2026-11-03T10:00:00+08:00', reason: '原缸号录错',
  changes: [{ field: 'dye_lot', batch_id: 'BATCH-1', before: 'A1', after: 'A2' }],
}
let wrapper: VueWrapper | undefined
beforeEach(() => {
  vi.resetAllMocks()
  api.metadata.mockResolvedValue(base)
  api.correctMetadata.mockResolvedValue(event)
})
afterEach(() => { wrapper?.unmount(); wrapper = undefined; document.body.innerHTML = '' })

describe('fabric receipt identifier edits', () => {
  it('requires permission and a real change plus reason, then shows refreshed values and audit', async () => {
    wrapper = mount(ReceiptDetail, { attachTo: document.body, props: { record: original }, global: { stubs } })
    expect(button(editReceipt)).toBeUndefined()
    await wrapper.setProps({ canCorrect: true })
    await button(editReceipt)!.trigger('click'); await flushPromises()
    expect(api.metadata).toHaveBeenCalledWith({ receipt_id: 'R1' }, expect.any(AbortSignal))
    expect(button('保存更正')!.attributes('disabled')).toBeDefined()
    await ui().get('[aria-label="批次 1 缸号"]').setValue('A2')
    expect(button('保存更正')!.attributes('disabled')).toBeDefined()
    await ui().get('form textarea[required]').setValue(event.reason)
    await ui().get('form').trigger('submit'); await flushPromises()
    expect(api.correctMetadata).toHaveBeenCalledWith(expect.objectContaining({
      receipt_id: 'R1', expected_revision: 4, reason: event.reason, batches: [{ batch_id: 'BATCH-1', dye_lot: 'A2', roll_no: '1' }],
    }))
    expect(wrapper.emitted('metadataSaved')).toHaveLength(1)
    await wrapper.setProps({ record: { ...original, metadata_history: [event], batches: [{ ...original.batches[0]!, dye_lot: 'A2' }] } })
    expect(ui().get('[aria-label="标识更正记录"]').text()).toContain('A1 → A2')
    expect(ui().get('[aria-label="标识更正记录"]').text()).toContain(event.reason)
    await wrapper.setProps({ record: { ...original, reversed: true } })
    expect(button(editReceipt)).toBeUndefined()
  })

  it('keeps the handover voucher read-only while allowing a roll change', async () => {
    api.handoverDetail.mockResolvedValue({ has_posting: true, batches: original.batches, original_quantity: '12', effective_quantity: '12' })
    api.metadata.mockResolvedValue({ ...base, reference_locked: true })
    wrapper = mount(ReceiptDetail, { attachTo: document.body, props: { record: { ...original, receipt_origin: 'HANDOVER' }, canCorrect: true }, global: { stubs } })
    await flushPromises()
    await button(editReceipt)!.trigger('click'); await flushPromises()
    expect(ui().get<HTMLInputElement>('form input[readonly]').element.value).toBe('DN-001')
    await ui().get('[aria-label="批次 1 卷号"]').setValue('2')
    await ui().get('form textarea[required]').setValue('核对卷签')
    await ui().get('form').trigger('submit'); await flushPromises()
    const sent = api.correctMetadata.mock.calls[0]![0]
    expect(sent).not.toHaveProperty('delivery_reference')
    expect(sent.batches[0].roll_no).toBe('2')
  })

  it('applies the child-batch shortcut and refreshes the open detail', async () => {
    wrapper = mount(StockLedger, { attachTo: document.body, props: {
      warehouse: 'fabric', rows: [batch], canOperate: true, canCorrectMetadata: true, loading: false,
    }, global: { stubs } })
    await button('详情')!.trigger('click'); await flushPromises()
    await button(editBatch)!.trigger('click'); await flushPromises()
    expect(api.metadata).toHaveBeenCalledWith({ batch_id: batch.id }, expect.any(AbortSignal))
    expect(ui().find('form input[readonly]').exists()).toBe(false)
    await ui().get('form [aria-label="缸号"]').setValue('A2')
    await ui().get('form textarea').setValue(event.reason)
    await ui().get('form').trigger('submit'); await flushPromises()
    expect(api.correctMetadata.mock.calls[0]![0]).toMatchObject({ batch_id: batch.id, batches: [expect.objectContaining({ batch_id: 'BATCH-1', dye_lot: 'A2' })] })
    expect(wrapper.emitted('refresh')).toHaveLength(1)
    await wrapper.setProps({ rows: [{ ...batch, lot: 'A2', metadata_history: [event] }] })
    expect(ui().get('[aria-label="标识更正记录"]').text()).toContain('A1 → A2')
    expect(ui().get('[aria-label="批次概览"]').text()).toContain('9 码')
  })

  it('clears the customer on an accessory batch without changing its other identifiers', async () => {
    api.metadata.mockResolvedValue({ ...base, customer_name: '北岸客户', customer_only: true, batches: [] })
    wrapper = mount(StockLedger, { attachTo: document.body, props: { warehouse: 'fabric', canCorrectMetadata: true,
      canOperate: true, loading: false, rows: [{ ...batch, material_category: 'ACCESSORY', metadata_customer_only: true }] }, global: { stubs } })
    await button('详情')!.trigger('click'); await flushPromises()
    await button('更正客户名称')!.trigger('click'); await flushPromises()
    await ui().get('.fabric-customer-field input').setValue('')
    expect(ui().find('form [aria-label="缸号"]').exists()).toBe(false)
    await ui().get('form textarea').setValue('改为共用')
    await ui().get('form').trigger('submit'); await flushPromises()
    expect(api.correctMetadata.mock.calls[0]![0]).toMatchObject({ batch_id: batch.id, customer_name: '', batches: [] })
  })

  it.each([['semi', 'FABRIC', true], ['fabric', 'FABRIC', false]] as const)(
    'keeps the correction UI out of %s %s with correct=%s',
    async (warehouse, category, canCorrectMetadata) => {
      wrapper = mount(StockLedger, { attachTo: document.body, props: {
        warehouse, canCorrectMetadata, canOperate: warehouse === 'semi', loading: false,
        rows: [{ ...batch, material_category: category, metadata_history: [event] }],
      }, global: { stubs } })
      await button('详情')!.trigger('click'); await flushPromises()
      expect(button(editBatch)).toBeUndefined()
      expect(button('更正客户名称')).toBeUndefined()
      expect(ui().find('[aria-label="标识更正记录"]').exists()).toBe(warehouse === 'fabric')
      expect(api.metadata).not.toHaveBeenCalled()
    },
  )
})
