import { http } from '@/lib/http'
import type { PurchasePriceReference } from './fabricProcurement'
import type { ReceiptMetadataEvent } from './fabricReceiving'
import type { SemiMasterRecord } from './semiMaster'

export type WarehouseDomain = 'fabric' | 'semi'
export type SupplierReturnPolicy = 'SUPPLIER_FREE' | 'NO_REPLACEMENT'
export type SemiStockControlKind = 'STOCK_HOLD' | 'STOCK_RELEASE' | 'DEFECT_TO_NORMAL' | 'DEFECT_SCRAP'
export type WarehouseLogMeta = 'MASTER_LOCATION' | 'MASTER_LOCATION_BATCH' | 'MASTER_PRODUCT' | 'MASTER_UNIT' | 'MASTER_PROCESS_STATE' | 'MASTER_PARTNER' | 'SEMI_RELEASE_IMPORT' | 'OPENING_IMPORT' | 'STOCKTAKE_DRAFT' | 'STOCKTAKE_SAVE' | 'STOCKTAKE_REFRESH' | 'STOCKTAKE_POST' | 'STOCKTAKE_CANCEL' | 'PERIOD_LOCK' | 'PERIOD_UNLOCK' | 'UNFINISHED_OPENING' | 'UNFINISHED_VOID'
export type WarehouseOperationKind = 'RECEIPT' | 'REQUEST' | 'ISSUE' | 'SUPPLIER_REPLACEMENT' | 'SUPPLIER_RETURN' | 'SUB_REWORK' | 'RETURN' | 'TRANSFER' | 'QUALITY' | 'CORRECTION' | 'SEMI_RELEASE' | 'TASK' | 'PROCESS_SEND' | 'PROCESS_RETURN' | 'PROCESS_ARRIVAL' | 'PACK_SEND' | 'PACK_RECEIVE' | 'LOCATION_BIND' | 'REQUEST_CLOSE' | 'CUTTING_RECEIPT' | 'CUTTING_RECEIPT_VOID' | 'CUTTING_REQUEST_REUSE' | 'OPENING' | 'STOCKTAKE' | 'DEFECT_RETURN' | 'REWORK_SEND' | 'REWORK_RETURN' | 'REWORK_CLOSE' | 'TASK_CLOSE' | 'PACK_CLOSE' | 'RELEASE_LINK' | SemiStockControlKind | WarehouseLogMeta
export type WarehouseQuality = 'PENDING_INSPECTION' | 'QUALIFIED' | 'REJECTED' | 'HOLD'
export type SemiBatchBucket = 'NORMAL' | 'DEFECT_PENDING'
export interface WarehouseDocumentInput {
  supplier_return_policy?: SupplierReturnPolicy
  issue_group?: FabricIssueGroup
  factory_id: 'huakang-c'; request_id: string; expected_revision: number; kind: WarehouseOperationKind; business_date: string
  source_system: string; source_no: string; source_line: string; source_version: string
  item_code: string; item_name: string; unit: string; process_state: string; material_category: 'FABRIC' | 'ACCESSORY' | 'THREAD'
  location_id?: string; confirmed?: boolean
  location: string; lot: string; roll_no: string; quantity: string; consumed_quantity: string; counterparty: string
  production_no: string; purpose: string; due_date: string | null; batch_id: string; original_id: string; task_id: string
  release_id?: string; part?: string; label_code?: string; consumed_unit?: string
  source_department?: string; contract_no?: string; style_no?: string; processor_name?: string
  quality_status: WarehouseQuality; responsible_person: string; reason: string
  batch_bucket?: SemiBatchBucket; business_note?: string
  book_quantity?: string; actual_quantity?: string
  import_source?: { filename: string; sheet: string; row_number: number }
  task_origin?: 'INTERNAL' | 'EXTERNAL'; semi_processor_id?: string; arrival_id?: string
  planned_inputs?: { item_code:string; process_state:string; unit:string; quantity:string }[]
  processing_allocations?: {send_id:string; consumed_quantity:string; output_quantity:string; source_no?:string; source_line?:string; item_code?:string; unit?:string}[]
  arrival_source_no?: string; arrival_source_line?: string; release_link_date?: string
  allocations: { production_no: string; quantity: string }[]
  cutting_request?: { line_id: string; order_no: string; task_name: string; resource_name: string; bom_version: number; plan_version: number; mapping_basis: string; warehouse_material: {code:string; name:string; revision:number; spec:string; color:string; unit:string; category:string}; cutting_material: {code: string; name: string; specification: string; color: string} }
  reversed_kind?: WarehouseOperationKind
}
export interface WarehouseLocation { category?: string; id: string; warehouse: string; code: string; label: string; status: string; revision: number }
export interface WarehouseBulkIssue { factory_id: 'huakang-c'; request_id: string; expected_revision: number; business_date: string; counterparty: string; reason: string; items: { batch_id: string; quantity: string; counterparty: string; original_id?:string }[] }
export interface WarehouseBatch {
  metadata_editable?: boolean
  metadata_customer_only?: boolean
  metadata_history?: ReceiptMetadataEvent[]
  receipt_note?: string
  stock_hold_id?: string
  batch_bucket?: SemiBatchBucket; rework_available_quantity?: string
  rework_quantity?: string
  supplier_returned_quantity?: string
  actor_name?: string
  procurement_receipt?: { source_facts?: { order_no?: string } }
  release_id?: string
  style_no?: string; customer_name?: string; material_detail?: string
  location_id?: string; location_verified?: boolean; location_status?: string; location_label?: string; warehouse_name?: string
  inbound_quantity?: string; outbound_quantity?: string; transfer_quantity?: string; opening_quantity?: string; adjustment_quantity?: string
  id: string; item_code: string; item_name: string; unit: string; process_state: string; material_category: string
  location: string; lot: string; roll_no: string; quantity: string; available_quantity: string; quality_status: WarehouseQuality
  source_no: string; source_document: string; received_on: string; counterparty: string; production_no: string
}
export interface WarehouseDocument {
  input_pending_quantity?: string; input_settled_difference?: string
  task_origin?: 'INTERNAL' | 'EXTERNAL';
  task_pending_output_quantity?: string; task_settled_output_difference?: string
  pending_output_quantity?: string; settled_output_difference?: string
  no_replacement_quantity?: string
  id: string; kind: WarehouseOperationKind; sequence: number; business_date: string
  data: WarehouseDocumentInput & {
    handover_document_id?: string; manual_receipt_id?: string; subcontract_order_id?: string; previous_location?: string
    subcontract_stage?: string; processor_id?: string; subcontract_output_id?: string; subcontract_receipt_id?: string
    procurement_receipt?: WarehouseBatch['procurement_receipt']
    receipt_note?: string; receipt_reference?: string; bulk_request_id?: string
    source_meta?: {kind:WarehouseLogMeta;reference:string}
    settled_input_differences?: { send_id: string; source_no?: string; source_line?: string; item_code?: string; unit: string; process_state: string; quantity: string }[]
    settled_output_difference?: string; task_close_voucher?: string; processor_snapshot?: {id:string;code:string;name:string}
  }
  actor_name: string; occurred_at: string; reversed?: boolean; batch_snapshot?: WarehouseBatch
  supplier_returned_quantity?: string; replaced_quantity?: string
  supplier_return_batches?: { id: string; location: string; quantity: string }[]
  read_only?: boolean; receipt_record_id?: string
  closed?: boolean; close_reason?: string; cutting_received_quantity?: string
  closed_quantity?: string; defect_returned_quantity?: string; raw_returned_quantity?: string; handoff_closed?: boolean
  issued_quantity?: string; returned_quantity?: string; received_quantity?: string; consumed_quantity?: string
  cutting_return_limit?: CuttingReturnLimit
}
export interface CuttingReturnLimit { day: string; quantity: string; reason: string }
export interface PendingRequestSummary {
  total: number
  items: { id: string; item_name: string; order_no: string; task_name: string; remaining: string; unit: string }[]
}
export interface SemiProgressItem {
  item_code: string; item_name: string; process_state: string; unit: string
}
export interface SemiProgressQuantity extends SemiProgressItem { quantity: string }
export interface SemiPackagingProgress extends SemiProgressItem { sent: string; received: string; returned: string; pending: string }
export interface SemiReworkProgress extends SemiProgressItem {
  defect_returned: string; defect_stock: string; rework_sent: string; rework_returned: string; rework_closed: string; rework_pending: string
  defect_to_normal?: string; defect_scrapped?: string
}
export interface SemiTaskProgress extends SemiProgressItem { planned: string; received: string; extra_received: string; pending: string }
export interface SemiOrderProgress {
  release_id: string; received: string; pending_receipt: string; extra_received: string
  stock: SemiProgressQuantity[]; processing: SemiProgressQuantity[]; packaging: SemiPackagingProgress[]; document_ids: string[]
  rework?: SemiReworkProgress[]; tasks?: SemiTaskProgress[]
}
export interface WarehouseOperationsWorkspace {
  source_conflicts?: { source_no:string; source_line:string; first_date:string; second_date:string; reason?:string }[]
  master_records?: SemiMasterRecord[]
  issue_groups?: FabricIssueGroup[]
  order_progress?: SemiOrderProgress[]
  revision: number; stock: WarehouseBatch[]; documents: WarehouseDocument[]
  original_receipts?: WarehouseDocument[]
  locations?: WarehouseLocation[]
  permissions: Record<'read' | 'operate' | 'quality' | 'correct', boolean> & { master?: boolean }
}
export type FabricMonthlyView = 'monthly' | 'reconciliation' | 'recipients'
export interface SemiDocumentsQuery {
  view: 'activity' | 'movements'; kind: string; actor: string; state: string
  date_from: string; date_to: string; search: string; page: number
}
export interface SemiDocumentsPage {
  rows: WarehouseDocument[]; related: WarehouseDocument[]; total: number; actors: string[]
  revision: number; page: number; page_size: number; permissions: WarehouseOperationsWorkspace['permissions']
}
export type FabricMonthlySource = 'MANUAL' | 'HANDOVER' | 'CUTTING'
export interface FabricMonthlyQuery { month: string; direction: '' | 'IN' | 'OUT'; channel?: '' | 'MANUAL' | 'SCAN'; source?: '' | FabricMonthlySource; party_key: string; search?: string; unit?: string; date_order?: 'ASC' | 'DESC' }
export interface FabricMonthlyQuantities {
  subcontract_reworked?: string; subcontract_raw_returned?: string
  received: string; supplier_returned?: string; receipt_reversed: string; net_received: string; issued: string; issue_reversed: string
  returned: string; net_issued: string; net_outbound: string; stock_change: string
  manual_received: string; scan_received: string; manual_outbound: string; scan_outbound: string
}
export interface FabricMonthlyDetail {
  lot?: string; roll_no?: string; receipt_note?: string; receipt_reference?: string
    source_meta?: {kind:WarehouseLogMeta;reference:string}
    settled_input_differences?: { send_id: string; source_no?: string; source_line?: string; item_code?: string; unit: string; process_state: string; quantity: string }[]
    settled_output_difference?: string; task_close_voucher?: string; processor_snapshot?: {id:string;code:string;name:string}
  supplier_return_policy?: SupplierReturnPolicy
  id: string; date: string; direction: 'IN' | 'OUT'; kind: 'RECEIPT' | 'ISSUE' | 'SUPPLIER_REPLACEMENT' | 'SUPPLIER_RETURN' | 'RETURN' | 'SUB_REWORK'; correction: boolean
  kind_label?: string; subcontract_stage?: string; subcontract_order_id?: string
  original_id: string; channel: 'MANUAL' | 'SCAN'; channel_label: string; origin: string; source_no: string; source_line: string
  document_id: string; party_key: string; party_name: string; recorded_party: string; supplier_id: string; identity_basis: string
  item_code: string; item_name: string; unit: string; quantity: string; actor_name: string
  unit_price: string; price_unit: string; currency: string; price_note: string
  amount?: string
  purchase_price?: PurchasePriceReference
}
export interface FabricMonthlyReport extends FabricMonthlyQuery {
  units?: string[]
  parties: { key: string; name: string; direction: 'IN' | 'OUT' }[]
  summary: (FabricMonthlyQuantities & { direction: 'IN' | 'OUT'; party_key: string; party_name: string; item_code: string; item_name: string; unit: string; document_count: number })[]
  totals: (FabricMonthlyQuantities & { unit: string })[]; details: FabricMonthlyDetail[]
  version: string; cutting_interface: 'PENDING'; cutting_actuals_included?: boolean; basis: string; live: boolean; closed: boolean; amounts_calculated: boolean
}
export interface FabricOrderSummaryQuery { date_from: string; date_to: string; search: string; supplier: string }
export interface FabricOrderQuantities { opening: string; inbound: string; outbound: string; adjustment: string; balance: string }
export interface FabricOrderIdentity {
  subcontract_order_id?: string; subcontract_source_no?: string; processor_name?: string
  key: string; source_line_id: string; order_no: string; production_no: string; style_no: string; supplier: string
  item_code: string; item_name: string; unit: string; linked: boolean
}
export interface FabricOrderRow extends FabricOrderIdentity, FabricOrderQuantities { document_count: number }
export interface FabricOrderDetail extends FabricOrderIdentity {
  id: string; date: string; mode: 'INBOUND' | 'OUTBOUND' | 'ADJUSTMENT'; label: string; quantity: string; stock_change: string
  moved_quantity: string; source_no: string; original_id: string; recipient: string; location: string; channel: 'MANUAL' | 'SCAN'
  actor_name: string; reason: string; sequence: number
}
export interface FabricOrderReport extends FabricOrderSummaryQuery {
  rows: FabricOrderRow[]; details: FabricOrderDetail[]; totals: (FabricOrderQuantities & { unit: string })[]
  suppliers: string[]; basis: string; version: string
}
export interface FabricIssueGroup { group_id: string; order_no: string; name: string; request_ids: string[] }
export interface FabricIssueGroupSave extends FabricIssueGroup { factory_id: 'huakang-c'; request_id: string; expected_revision: number }
export interface FabricIssuePlanLine { original_id: string; batch_id: string; quantity: string }
export interface FabricIssuePlan {
  group: FabricIssueGroup; revision: number; token: string; items: FabricIssuePlanLine[]; candidates: WarehouseBatch[]
  demands: { request: WarehouseDocument; remaining: string; available_on_date?: string; recommended: string; shortage: string }[]
}
export interface FabricGroupIssue {
  factory_id: 'huakang-c'; group_id: string; request_id: string; expected_revision: number; token: string
  business_date: string; confirmed: boolean; reason: string; items: FabricIssuePlanLine[]
}
export const warehouseOperationsApi = {
  async semiDocuments(query: SemiDocumentsQuery) {
    const { date_from, date_to, ...filters } = query
    return (await http.get<SemiDocumentsPage>('/warehouse-operations/semi/documents', { params: {
      factory_id: 'huakang-c', ...filters, date_from: date_from || undefined, date_to: date_to || undefined,
    } })).data
  },
  async exportSemiMovements(query: SemiDocumentsQuery, version:number) {
    const {date_from,date_to,view,page,...filters}=query
    return (await http.get<Blob>('/warehouse-operations/semi/documents/export',{params:{factory_id:'huakang-c',...filters,date_from:date_from||undefined,date_to:date_to||undefined,version},responseType:'blob'})).data
  },
  async pendingRequests() {
    return (await http.get<PendingRequestSummary>('/warehouse-operations/fabric/pending-requests', {
      params: { factory_id: 'huakang-c' },
    })).data
  },
  async recoverIssueGroup(input: { kind: 'group'; body: FabricIssueGroupSave } | { kind: 'issue'; body: FabricGroupIssue }): Promise<{ state: 'committed' | 'abandoned' }> { return (await http.post('/warehouse-operations/fabric/issue-groups/recover', input)).data },
  async saveIssueGroup(input: FabricIssueGroupSave): Promise<FabricIssueGroup> { return (await http.post('/warehouse-operations/fabric/issue-groups', input)).data },
  async previewIssueGroup(group_id: string, business_date: string): Promise<FabricIssuePlan> { return (await http.post('/warehouse-operations/fabric/issue-groups/preview', { factory_id: 'huakang-c', group_id, business_date })).data },
  async issueGroup(input: FabricGroupIssue): Promise<{ documents: WarehouseDocument[] }> { return (await http.post('/warehouse-operations/fabric/issue-groups/issue', input)).data },
  async recover(warehouse: WarehouseDomain, input: WarehouseDocumentInput): Promise<{state:'committed'|'abandoned'}> { return (await http.post(`/warehouse-operations/${warehouse}/documents/recover`, input)).data },
  async orderSummary(query: FabricOrderSummaryQuery) { return (await http.get<FabricOrderReport>('/warehouse-operations/fabric/order-summary', { params: { factory_id: 'huakang-c', ...query } })).data },
  async monthly(query: FabricMonthlyQuery) { return (await http.get<FabricMonthlyReport>('/warehouse-operations/fabric/monthly', { params: { factory_id: 'huakang-c', ...query } })).data },
  async exportMonthly(query: FabricMonthlyQuery, version: string) { return (await http.get<Blob>('/warehouse-operations/fabric/monthly/export', { params: { factory_id: 'huakang-c', ...query, version }, responseType: 'blob' })).data },
  async saveLocation(input: { factory_id: 'huakang-c'; request_id: string; id: string; expected_revision: number; warehouse: string; code: string; status: 'ACTIVE' | 'INACTIVE' }) { return (await http.post<WarehouseLocation>('/warehouse-operations/semi/locations', input)).data },
  async bulkIssue(warehouse: WarehouseDomain, input: WarehouseBulkIssue) { return (await http.post(`/warehouse-operations/${warehouse}/issues/bulk`, input)).data },
  async workspace(warehouse: WarehouseDomain, includeCuttingReturns = false, includeOrderProgress = false) {
    return (await http.get<WarehouseOperationsWorkspace>(`/warehouse-operations/${warehouse}`, { params: {
      factory_id: 'huakang-c', include_cutting_returns: includeCuttingReturns || undefined, include_order_progress: includeOrderProgress || undefined,
    } })).data
  },
  async cuttingReturnLimit(issueId: string, day: string) {
    return (await http.get<CuttingReturnLimit>('/warehouse-operations/fabric/return-limit', { params: { factory_id: 'huakang-c', issue_id: issueId, day } })).data
  },
  async post(warehouse: WarehouseDomain, input: WarehouseDocumentInput) {
    return (await http.post<WarehouseDocument>(`/warehouse-operations/${warehouse}/documents`, input)).data
  },
}
