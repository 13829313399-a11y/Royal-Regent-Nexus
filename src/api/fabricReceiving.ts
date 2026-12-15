import { http } from '@/lib/http'
import type { PurchaseFacts, PurchasePriceReference } from './fabricProcurement'
import type { FabricSourceTraits, FabricOrderBasis } from './fabricSources'

export type MaterialCategory = 'FABRIC' | 'ACCESSORY' | 'THREAD'
export interface ReceiptCounts {
  counted_quantity: string
  damaged_quantity: string
  rejected_quantity: string
  other_unusable_quantity: string
}
export interface ReceiptPriceInput { unit_price?: string; price_unit?: string; currency?: '' | 'CNY' | 'HKD' | 'USD' | 'EUR'; customer_name?: string }
export interface ReceiptBatchInput { location_id?: string; quantity: string; location: string; dye_lot: string; roll_no: string
  counted_quantity?: string; damaged_quantity?: string; rejected_quantity?: string; other_unusable_quantity?: string }
export type ReceiptRollIdentifier = Pick<ReceiptBatchInput, 'dye_lot' | 'roll_no'>
export type ReceiptRollOrigin = {
  rolls: ReceiptRollIdentifier[]
} & ({ source_line_id: string } | { material_id: string; supplier_id: string })
export interface ReceiptRollCheck {
  duplicates: string[]
  warnings: string[]
}
export interface ReceiptLineEvidence extends Omit<ReceiptBatchInput, 'quantity'> {
  batch_id: string | null; counted_quantity: string; damaged_quantity: string; rejected_quantity: string
  other_unusable_quantity: string; accepted_quantity: string; returned_to_supplier: string
  shortage_quantity: string; shortage_scope: 'RECEIPT'; disposition: 'RETURNED_TO_SUPPLIER' | 'ACCEPTED'
}
export interface ReceiptPackagingInput { standard_quantity: string; note: string }
export interface ReceiptPackagingGroup {
  id: string; dye_lot: string; location_id: string; location: string
  counted_quantity: string; whole_bundle_count: string; tail_quantity?: string
}
export interface ReceiptPackaging extends ReceiptPackagingInput { unit: string; groups: ReceiptPackagingGroup[] }
export interface ReceiptInput extends ReceiptPriceInput {
  packaging?: ReceiptPackagingInput
  delivery_quantity?: string
  factory_id: 'huakang-c'; request_id: string
  receipt_date: string; delivery_reference: string; delivery_note_date: string | null
  material_category: MaterialCategory; note: string
  batches: ReceiptBatchInput[]; confirmed: boolean
}
export interface ReceiveRequest extends ReceiptInput {
  expected_source_revision: number; expected_receipt_count: number; difference_reason: string
}
export interface ReceiveManualRequest extends ReceiptInput {
  material_id: string; material_revision: number; supplier_id: string; supplier_revision: number; procurement_pending_reason: string
}
export interface FabricReceiptReversal { id: string; date: string; reason: string; actor_name: string }
export interface ReceiptMetadataEvent {
  id: string; actor_name: string; occurred_at: string; reason: string
  changes: { field: 'delivery_reference' | 'note' | 'dye_lot' | 'roll_no' | 'customer_name'; batch_id?: string; before: string; after: string }[]
}
export interface ReceiptMetadataBatch {
  batch_id: string; location: string; dye_lot: string; roll_no: string
}
export type ReceiptMetadataTarget = { receipt_id: string; batch_id?: never } | { batch_id: string; receipt_id?: never }
export interface ReceiptMetadataPreview {
  receipt_id: string; batch_id: string | null; revision: number
  delivery_reference: string; note: string; reference_locked: boolean
  customer_name?: string; customer_only?: boolean; customer_locked?: boolean
  batches: ReceiptMetadataBatch[]; history: ReceiptMetadataEvent[]
}
export type ReceiptMetadataRequest = ReceiptMetadataTarget & {
  factory_id: 'huakang-c'; request_id: string; expected_revision: number; reason: string
  delivery_reference?: string; note?: string; customer_name?: string; batches: Omit<ReceiptMetadataBatch, 'location'>[]
}
export interface FabricReceiptBatch extends ReceiptBatchInput {
  id: string; quality_status: 'PENDING_INSPECTION'; reversal?: FabricReceiptReversal | null; customer_name?: string
}
export interface FabricReceipt extends FabricSourceTraits {
  receipt_stock_key?: string
  order_basis?: FabricOrderBasis | null
  memo_unit_price?: string; memo_price_unit?: string; memo_currency?: string
  metadata_history?: ReceiptMetadataEvent[]
  packaging?: ReceiptPackaging
  delivery_note_date?: string | null
  customer_name?: string
  receipt_lines?: ReceiptLineEvidence[]; delivered_quantity?: string; counted_quantity?: string; accepted_quantity?: string
  damaged_quantity?: string; rejected_quantity?: string; other_unusable_quantity?: string; shortage_quantity?: string; returned_to_supplier?: string
  delivery_quantity?: string
  history_key?: string; receipt_origin?: 'PROCUREMENT' | 'HANDOVER' | 'MANUAL' | 'SUBCONTRACT'; subcontract_order_id?: string; operation_id?: string
  handover_document_id?: string; source_version?: string
  purchase_status?: '' | 'PENDING' | 'LINKED'; procurement_pending_reason?: string; purchase_source_id?: string
  reversed?: boolean; reversal?: FabricReceiptReversal | null
  unit_price?: string; price_unit?: string; currency?: string; amount?: string; price_basis?: string
  purchase_price?: PurchasePriceReference | null
  delivery_price?: { unit_price: string; price_unit?: string | null; currency?: string | null } | null
  id: string; source_line_id: string; source_revision: number; facts: PurchaseFacts; quantity: string; unit: string
  prior_received_quantity: string | null; receipt_date: string; accounting_month: string; delivery_reference: string
  material_category: MaterialCategory; difference_reason: string; note: string; actor_name: string; occurred_at: string; stock_posted: boolean
  batches: FabricReceiptBatch[]
}
export interface HandoverReceiptDetail {
  has_posting: boolean
  original_quantity: string
  effective_quantity: string
  batches: FabricReceiptBatch[]
  observation: (Partial<ReceiptCounts> & {
    packaging?: ReceiptPackaging
    complete: boolean
    delivered_quantity: string | null
    shortage_quantity: string | null
    parts: (ReceiptCounts & { location: string; dye_lot: string; roll_no: string; accepted_quantity: string })[]
  }) | null
}
export interface FabricReceiptBlocker {
  label: string
  kind: string
  movement_id: string
  subcontract_order_id?: string | null
}
export interface FabricReceiptReversalPreview {
  blocked_movements?: FabricReceiptBlocker[]
  receipt_id: string; expected_revision: number; quantity: string; unit: string; delivery_reference: string; can_reverse: boolean; blocked_reason: string; locations?: string[]; affects_purchase?: boolean; affects_delivery?: boolean }
export interface FabricReceiptReversalRequest { factory_id: 'huakang-c'; request_id: string; expected_revision: number; business_date: string; reason: string; confirmed: boolean }
export interface ReceiveSourcesRequest {
  factory_id: 'huakang-c'; request_id: string; receipt_date: string; delivery_reference: string
  delivery_note_date: string | null; note: string; confirmed: boolean
  items: (Pick<ReceiveRequest, 'expected_source_revision' | 'expected_receipt_count' | 'material_category' | 'difference_reason' | 'batches' | 'delivery_quantity' | 'packaging'> & ReceiptPriceInput & { source_line_id: string })[]
}
export interface ReceiveSourcesResult { request_id: string; receipts: FabricReceipt[] }
export interface FabricStockBatch {
  id: string; receipt_id: string; movement_id: string; kind: 'RECEIPT'; source_line_id: string; facts: PurchaseFacts
  quantity: string; unit: string; location: string; dye_lot: string; roll_no: string; material_category: MaterialCategory
  quality_status: 'PENDING_INSPECTION'; receipt_date: string; accounting_month: string; delivery_reference: string
  actor_name: string; occurred_at: string
}
export interface ReceiptFilters {
  receipt_id?: string
  channel?: '' | 'MANUAL_ENTRY' | 'HANDOVER' | 'SUBCONTRACT'
  purchase_status?: '' | 'PENDING'
  purchase_id?: string
  supplier?: string; category?: '' | MaterialCategory; receipt_from?: string; receipt_to?: string
  state?: '' | 'ACTIVE' | 'REVERSED'; sort?: 'RECEIPT_DESC' | 'RECEIPT_ASC' | 'RECORDED_DESC' | 'SUPPLIER'
}
export const materialCategoryLabels: Record<MaterialCategory, string> = { FABRIC: '布料', ACCESSORY: '辅料', THREAD: '线' }
export const fabricReceivingApi = {
  async checkRolls(deliveryReference: string, origins: ReceiptRollOrigin[], signal: AbortSignal) {
    return (await http.post<ReceiptRollCheck>('/fabric-warehouse/procurement/receipts/roll-check', {
      factory_id: 'huakang-c', delivery_reference: deliveryReference, origins,
    }, { signal, timeout: 3000 })).data
  },
  async metadata(target: ReceiptMetadataTarget, signal?: AbortSignal) {
    return (await http.get<ReceiptMetadataPreview>('/warehouse-operations/fabric/receipt-metadata', {
      params: { factory_id: 'huakang-c', ...target }, signal,
    })).data
  },
  async correctMetadata(payload: ReceiptMetadataRequest) {
    return (await http.post<ReceiptMetadataEvent>('/warehouse-operations/fabric/receipt-metadata', payload)).data
  },
  async receiveBatch(payload: ReceiveSourcesRequest) {
    return (await http.post<ReceiveSourcesResult>('/fabric-warehouse/procurement/receipts/batch', payload)).data
  },
  async receive(id: string, payload: ReceiveRequest) {
    return (await http.post<FabricReceipt>(`/fabric-warehouse/procurement/lines/${encodeURIComponent(id)}/receive`, payload)).data
  },
  async receiveManual(payload: ReceiveManualRequest) {
    return (await http.post<FabricReceipt>('/fabric-warehouse/procurement/receipts/manual', payload)).data
  },
  async manualReceiptResult(requestId: string, signal: AbortSignal) {
    const { data } = await http.get<{ request_id: string; receipt: FabricReceipt | null }>(
      `/fabric-warehouse/procurement/receipts/manual/requests/${encodeURIComponent(requestId)}`,
      { params: { factory_id: 'huakang-c' }, signal, timeout: 6000 },
    )
    if (data.request_id !== requestId) throw new Error('返回的请求编号与本次入库不一致')
    return data.receipt
  },
  async receipts(search = '', offset = 0, filters: ReceiptFilters = {}) {
    return (await http.get<{ total: number; items: FabricReceipt[]; can_reverse?: boolean; can_request_reverse?: boolean; can_link_purchase?: boolean; operations_included?: boolean; options?: { suppliers: string[] } }>('/fabric-warehouse/procurement/receipts', {
      params: { factory_id: 'huakang-c', unified: true, search, offset, ...filters, receipt_from: filters.receipt_from || undefined, receipt_to: filters.receipt_to || undefined },
    })).data
  },
  async handoverDetail(id: string, signal?: AbortSignal) {
    return (await http.get<HandoverReceiptDetail>(`/fabric-warehouse/procurement/receipts/${encodeURIComponent(id)}/handover-detail`, {
      params: { factory_id: 'huakang-c' }, signal,
    })).data
  },
  async reversalPreview(id: string) { return (await http.get<FabricReceiptReversalPreview>(`/fabric-warehouse/procurement/receipts/${encodeURIComponent(id)}/reversal-preview`, { params: { factory_id: 'huakang-c' } })).data },
  async reverse(id: string, input: FabricReceiptReversalRequest) { return (await http.post(`/fabric-warehouse/procurement/receipts/${encodeURIComponent(id)}/reverse`, input)).data },
  async stock(search = '', offset = 0) {
    return (await http.get<{ total: number; items: FabricStockBatch[] }>('/fabric-warehouse/procurement/stock', { params: { factory_id: 'huakang-c', search, offset } })).data
  },
}
