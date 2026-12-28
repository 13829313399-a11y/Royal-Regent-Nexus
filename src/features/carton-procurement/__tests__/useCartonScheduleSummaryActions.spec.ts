import { effectScope } from 'vue'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cartonProcurementApi, type CartonOrderResponse } from '@/api/cartonProcurement'
import { useCartonScheduleSummaryActions } from '../useCartonScheduleSummaryActions'
import type { ScheduleSummaryRow } from '../scheduleSummary'

vi.mock('@/api/cartonProcurement', () => ({ cartonProcurementApi: {
  selectedOrders: vi.fn(), reviewScheduleChange: vi.fn(), setEffectiveScheduleOrderMarks: vi.fn(), setScheduleOrderMarks: vi.fn(),
} }))

const row: ScheduleSummaryRow = {
  factory_id: 'huakang-a', batch_id: 'current', source_sheet: 'ITEM', source_row: 4, filename: 'current.xlsx',
  customer_code: 'DICKIE', customer_name: 'Dickie', contract_no: 'CT-1', item_no: 'ITEM-1',
  product_name: null, source_reference: 'SO-1', customer_po: 'PO-1', quantity: 60, carton_rule: '12',
  customer_due_date: null, queue: 'ATTENTION', label: '待核对', changes: [], can_order: false,
  can_review: true, orders: [], review_fingerprint: 'f'.repeat(64),
}
const observers = effectScope()
let canReadOrders = true
let canMark = true
const input = {
  scope: () => ({ factory: 'huakang-a', viewer: 'warehouse', active: true, revision: 5, draftIdentity: '' }),
  canOrder: () => false, canMark: () => canMark, canReadOrders: () => canReadOrders,
  openOrderForm: vi.fn(), openBatchForm: vi.fn(), resumeBatch: vi.fn(), openLinkedOrder: vi.fn(),
  saved: vi.fn(), failure: vi.fn(),
}
const actions = observers.run(() => useCartonScheduleSummaryActions(input))!
afterEach(() => {
  actions.closeDialog()
  canMark = true
  canReadOrders = true
  vi.resetAllMocks()
})

describe('current schedule actions', () => {
  it('directly revokes an unchanged authorized mark without opening a dialog', async () => {
    const marked = { ...row, manual_ordered: true, manual_mark_action: 'REVOKE' as const }
    await actions.openManualMark({ ...marked, factory_id: 'huaxing' })
    canMark = false
    await actions.openManualMark(marked)
    expect(cartonProcurementApi.setEffectiveScheduleOrderMarks).not.toHaveBeenCalled()
    canMark = true
    await actions.openManualMark(marked)
    expect(actions.dialogOpen.value).toBe(false)
    expect(cartonProcurementApi.setEffectiveScheduleOrderMarks).toHaveBeenCalledWith('huakang-a',
      [{ batch_id: 'current', source_sheet: 'ITEM', source_row: 4 }], false)
  })

  it('retains the changed manual mark after a fingerprinted review', async () => {
    actions.openManualMark({ ...row, manual_ordered: true, manual_mark_action: 'CORRECT' })
    expect(actions.dialogOpen.value).toBe(true)
    await actions.submitManualMark(true, '  已核对采购记录 ')
    expect(cartonProcurementApi.reviewScheduleChange).toHaveBeenCalledWith(
      'huakang-a', 'current', 'ITEM', 4, undefined, row.review_fingerprint, '已核对采购记录')
    expect(actions.manualRows.value).toHaveLength(0)
  })

  it.each(['huakang-a', 'huakang-b', 'huadeng', 'huaxing'])('blocks repeat registration of changed marks in %s', factory => {
    const corrected = { ...row, factory_id: factory, manual_ordered: true, manual_mark_action: 'CORRECT' as const }
    const local = useCartonScheduleSummaryActions({ ...input, scope: () => ({ ...input.scope(), factory }) })
    local.bulkMark([corrected, { ...corrected, source_row: 7 }])
    expect(local.manualRows.value).toHaveLength(0)
    expect(cartonProcurementApi.setScheduleOrderMarks).not.toHaveBeenCalled()
    expect(cartonProcurementApi.setEffectiveScheduleOrderMarks).not.toHaveBeenCalled()
    local.openManualMark(corrected)
    expect(local.manualRows.value).toHaveLength(1)
    local.closeDialog()
  })

  it('legacy flow submits same-batch corrections together, rechecks each permission and keeps different batches separate', async () => {
    const corrected = { ...row, factory_id: 'huakang-c', manual_ordered: true, manual_mark_action: 'CORRECT' as const }
    const next = { ...corrected, source_row: 7, customer_code: 'OTHER' }
    const local = useCartonScheduleSummaryActions({ ...input, canMark: code => code !== 'OTHER' || canMark,
      scope: () => ({ ...input.scope(), factory: 'huakang-c' }) })
    local.bulkMark([corrected, { ...next, batch_id: 'another-batch' }])
    expect(local.dialogOpen.value).toBe(false)
    local.bulkMark([corrected, next])
    expect(local.manualRows.value).toHaveLength(2)
    canMark = false
    await local.submitManualMark(true, '')
    expect(cartonProcurementApi.setScheduleOrderMarks).not.toHaveBeenCalled()
    canMark = true
    await local.submitManualMark(true, ' 一起复核 ')
    expect(cartonProcurementApi.setScheduleOrderMarks).toHaveBeenCalledWith('huakang-c', 'current',
      [{ source_sheet: 'ITEM', source_row: 4 }, { source_sheet: 'ITEM', source_row: 7 }], true, '一起复核', true)
    local.bulkMark([corrected, next])
    await local.submitManualMark(false, '待下单')
    expect(cartonProcurementApi.setScheduleOrderMarks).toHaveBeenCalledWith('huakang-c', 'current',
      [4, 7].map(source_row => ({ source_sheet: 'ITEM', source_row })), false, '待下单', true)
  })

  it('opens a read-only candidate only after rechecking its factory, customer and identity', async () => {
    const candidate = { id: 'candidate', order_no: 'PO-1', customer_code: 'DICKIE',
      contract_no: 'CT-1', item_no: 'ITEM-1', customer_po: 'PO-1', product_order_quantity: '60', customer_due_date: null }
    canReadOrders = false
    actions.openCandidates({ ...row, candidate_orders: [candidate] })
    expect(actions.candidateRow.value).toBeNull()
    canReadOrders = true
    actions.openCandidates({ ...row, candidate_orders: [candidate] })
    const order = { ...candidate, factory_id: 'huakang-a', status: 'CONFIRMED' } as CartonOrderResponse
    vi.mocked(cartonProcurementApi.selectedOrders).mockResolvedValueOnce([{ ...order, customer_code: 'OTHER' }])
      .mockResolvedValueOnce([order])
    await actions.selectCandidate(candidate)
    expect(input.openLinkedOrder).not.toHaveBeenCalled()
    expect(actions.dialogError.value).toContain('候选订单已变化')
    await actions.selectCandidate(candidate)
    expect(input.openLinkedOrder).toHaveBeenCalledWith(order)
    expect(cartonProcurementApi.reviewScheduleChange).not.toHaveBeenCalled()
  })
})
