import { http } from '@/lib/http'
import type { PurchasePriceReference } from './fabricProcurement'
import type { ReceiptMetadataEvent } from './fabricReceiving'
import type { FabricSourceTraits } from './fabricSources'
import type { SemiMasterRecord } from './semiMaster'

export type WarehouseDomain = 'fabric' | 'semi'
export type SupplierReturnPolicy = 'SUPPLIER_FREE' | 'NO_REPLACEMENT'
export type SemiStockControlKind = 'STOCK_HOLD' | 'STOCK_RELEASE' | 'DEFECT_TO_NORMAL' | 'DEFECT_SCRAP'
export type WarehouseLogMeta = 'MASTER_LOCATION' | 'MASTER_LOCATION_BATCH' | 'MASTER_PRODUCT' | 'MASTER_UNIT' | 'MASTER_PROCESS_STATE' | 'MASTER_PARTNER' | 'SEMI_RELEASE_IMPORT' | 'OPENING_IMPORT' | 'STOCKTAKE_DRAFT' | 'STOCKTAKE_SAVE' | 'STOCKTAKE_REFRESH' | 'STOCKTAKE_POST' | 'STOCKTAKE_CANCEL' | 'STOCKTAKE_SUBMIT' | 'STOCKTAKE_HANDOVER' | 'STOCKTAKE_RETURN' | 'STOCKTAKE_REVIEW' | 'STOCKTAKE_DEFER' | 'PERIOD_LOCK' | 'PERIOD_UNLOCK' | 'PERIOD_CUTOFF' | 'PERIOD_CHECK_ASSIGN' | 'F3_REVIEW_REQUEST' | 'F3_REVIEW_DECISION' | 'F3_REVIEW_EXECUTION' | 'F3_PROCESS_GROUP' | 'F3_LATE_REVIEW' | 'UNFINISHED_OPENING' | 'UNFINISHED_VOID' | 'F3_CARRY_DRAFT' | 'F3_CARRY_DECISION' | 'F3_OPEN_FEE'
export type WarehouseOperationKind = 'SEMI_RELEASE_CHANGE' | 'F2_PLAN_CHANGE' | 'F2_DELIVERY' | 'F2_SPLIT' | 'F2_ATTRIBUTION' | 'F2_ATTRIBUTION_REQUEST' | 'F2_ATTRIBUTION_DECISION' | 'F2_REWORK_LINK' | 'F2_OUTSIDE_ATTRIBUTION' | 'RECEIPT' | 'REQUEST' | 'ISSUE' | 'SUPPLIER_REPLACEMENT' | 'SUPPLIER_RETURN' | 'SUB_REWORK' | 'SUB_LOSS' | 'RETURN' | 'TRANSFER' | 'QUALITY' | 'CORRECTION' | 'SEMI_RELEASE' | 'TASK' | 'PROCESS_SEND' | 'PROCESS_RETURN' | 'PROCESS_ARRIVAL' | 'PROCESS_REALLOCATE' | 'PROCESS_LATE_RETURN' | 'PACK_SEND' | 'PACK_RECEIVE' | 'PACK_RETURN_NOTICE' | 'LOCATION_BIND' | 'REQUEST_CLOSE' | 'CUTTING_RECEIPT' | 'CUTTING_RECEIPT_VOID' | 'CUTTING_REQUEST_REUSE' | 'OPENING' | 'STOCKTAKE' | 'DEFECT_RETURN' | 'REWORK_SEND' | 'REWORK_RETURN' | 'REWORK_CLOSE' | 'TASK_CLOSE' | 'PACK_CLOSE' | 'RELEASE_LINK' | SemiStockControlKind | WarehouseLogMeta
export type WarehouseQuality = 'PENDING_INSPECTION' | 'QUALIFIED' | 'REJECTED' | 'HOLD'
export interface RollSegments { priced_quantity: string; free_quantity: string }
export interface FabricRollFlow {
  original_roll_id: string; batch_id: string; roll_no: string; lot: string
  before_quantity: string; moved_quantity: string; remaining_quantity: string; remainder_batch_id: string
  destination: string; document_id: string; destination_batch_id?: string; reversal_of?: string
}
export interface IssueChoice {
  index: number
  source: 'REQUEST' | 'HANDOVER' | 'DIRECT'
  document_id: string
  line_id: string
}
export interface IssueReview { token: string; choices: IssueChoice[] }
export interface IssueOption {
  source: 'REQUEST' | 'HANDOVER'
  document_id: string; line_id: string; source_no: string; order_no: string
  business_date: string; remaining: string; blocked: string; description: string; position?: number; task_name?: string
}
export interface IssueMatchPrompt {
  code: 'ISSUE_MATCH_REQUIRED'
  token: string
  message: string
  total: number
  rows: {
    index: number; batch_id: string; item_name: string; item_code: string; lot: string; roll_no: string
    location: string; quantity: string; unit: string; counterparty: string; options: IssueOption[]
  }[]
}
export type SemiBatchBucket = 'NORMAL' | 'DEFECT_PENDING'
export interface SemiPacking {
  kind: 'BOX'|'CARTON'|'CRATE'|'BAG'|'LOOSE'
  count: string
  per_pack: string
  total?: string
}
export interface WarehouseDocumentInput {
  issue_review?: IssueReview
  receipt_packs?:SemiPacking[];confirmed_pack_difference?:boolean;pack_difference_confirmed?:boolean
  opening_carry?:boolean;carry_source_date?:string;opening_received?:string;opening_issued?:string;opening_consumed?:string;opening_returned?:string;opening_defective?:string
  supplier_return_policy?: SupplierReturnPolicy
  issue_destination?: 'INDONESIA'
  issue_group?: FabricIssueGroup
  factory_id: 'huakang-c'; request_id: string; expected_revision: number; kind: WarehouseOperationKind; business_date: string
  source_system: string; source_no: string; source_line: string; source_version: string
  item_code: string; item_name: string; unit: string; process_state: string; material_category: 'FABRIC' | 'ACCESSORY' | 'THREAD'
  location_id?: string; confirmed?: boolean; processing_close_scope?: 'OUTPUT_ONLY' | 'ALL'
  location: string; lot: string; roll_no: string; quantity: string; consumed_quantity: string; counterparty: string
  production_no: string; purpose: string; due_date: string | null; batch_id: string; original_id: string; task_id: string
  pack_return_class?:'UNSIGNED'|'DEFECT';pack_return_notice_id?:string;pack_sign_id?:string
  release_id?: string; part?: string; label_code?: string; consumed_unit?: string
  semi_source_table_month?:string;semi_accounting_period?:string;semi_accounting_direction?:string;semi_cutoff_day?:number;requesting_department?:string;source_department?: string; contract_no?: string; style_no?: string; processor_name?: string; semi_customer?:string; semi_price_reference?:string
  supplement_of?:string; receipt_class?:string; receipt_origin?:string; receipt_order_ref?:string; receipt_line_kind?:string; source_receipt_id?:string; original_task_id?:string; outside_attribution_id?:string; before_task_no?:string; target_task_no?:string; receipt_group_id?:string; status?:string; before_quantity?:string; before_production_no?:string; after_production_no?:string; release_link_id?:string; rework_link_id?:string; reported_quantity?:string; delivery_difference?:string; customer_ref?:string; price_ref?:string
  quality_status: WarehouseQuality; responsible_person: string; reason: string
  batch_bucket?: SemiBatchBucket; business_note?: string
  book_quantity?: string; actual_quantity?: string
  import_source?: { filename: string; sheet: string; row_number: number }
  task_origin?: 'INTERNAL' | 'EXTERNAL'; semi_processor_id?: string; arrival_id?: string
  planned_inputs?: { item_code:string; process_state:string; unit:string; quantity:string }[]
  processing_allocations?: {send_id:string; consumed_quantity:string; output_quantity:string; source_no?:string; source_line?:string; item_code?:string; unit?:string}[]
  arrival_source_no?: string; arrival_source_line?: string; release_link_date?: string
  allocations: { production_no: string; quantity: string }[]
  cutting_request?: { line_id: string; order_no: string; task_name: string; resource_name: string; bom_version: number; scope?: 'order'; plan_version: number | null; mapping_basis: string; warehouse_material: {code:string; name:string; revision:number; spec:string; color:string; unit:string; category:string}; cutting_material: {code: string; name: string; specification: string; color: string} }
  reversed_kind?: WarehouseOperationKind
}
export interface WarehouseLocation { category?: string; id: string; warehouse: string; code: string; label: string; status: string; revision: number; usage?:import("./semiMaster").MasterUsage }
export type FabricStockIssue = Pick<WarehouseDocumentInput, 'issue_review' | 'factory_id' | 'request_id' | 'expected_revision'
  | 'business_date' | 'source_no' | 'original_id' | 'counterparty' | 'purpose' | 'issue_destination' | 'reason'> & {
  items: { batch_id: string; quantity: string; expected_available: string; expected_location_id: string; allocations: WarehouseDocumentInput['allocations'] }[]
}
export interface WarehouseBulkIssue { semi_source_table_month?: string; issue_review?: IssueReview; factory_id: 'huakang-c'; request_id: string; expected_revision: number; business_date: string; counterparty: string; reason: string; items: { batch_id: string; quantity: string; counterparty: string; original_id?: string }[] }
import type { FabricStockPolicyEvent, FabricStockStatus } from './fabricApprovals'

export interface WarehouseBatch extends FabricSourceTraits {
  part?: string
  semi_origin?: {line?:string;part?:string;label_code?:string;automatic?:boolean}
  spool_rule?: { factor: number; supplier: string }
  packaging_group_id?: string
  bundle_standard?: string
  packaging_reversed?: boolean
  inventory_status?: FabricStockStatus
  shared_ownership?: boolean
  stock_policy_history?: FabricStockPolicyEvent[]
  subcontract_order_id?: string
  subcontract_attribution?: import('./fabricSubcontract').SubAttribution & { original_release_nos?: string[] }
  processing_cost?: {
    currency: string; unit_price: string | null; raw: Record<string, string>; fee: string | null
    totals: Record<string, string>; pending: string; exception?: string
    shares: import('./fabricSubcontract').SubAttribution['shares']
  }
  physical_roll?: boolean
  valuation_segments?: RollSegments
  receipt_stock_key?: string
  receipt_record_id?: string
  original_batch_id?: string
  metadata_editable?: boolean
  metadata_customer_only?: boolean
  metadata_history?: ReceiptMetadataEvent[]
  receipt_note?: string
  last_business_date?: string
  stock_hold_id?: string
  batch_bucket?: SemiBatchBucket; rework_available_quantity?: string
  rework_quantity?: string
  supplier_returned_quantity?: string
  actor_name?: string
  procurement_receipt?: { source_line_id?: string; source_facts?: { order_no?: string; release_no?: string } & FabricSourceTraits }
  release_id?: string
  style_no?: string; customer_name?: string; material_detail?: string
  location_id?: string; location_verified?: boolean; location_status?: string; location_label?: string; warehouse_name?: string
  inbound_quantity?: string; outbound_quantity?: string; transfer_quantity?: string; opening_quantity?: string; adjustment_quantity?: string
  id: string; item_code: string; item_name: string; unit: string; process_state: string; material_category: string
  location: string; lot: string; roll_no: string; quantity: string; available_quantity: string; quality_status: WarehouseQuality
  source_no: string; source_document: string; received_on: string; counterparty: string; production_no: string
}
export interface WarehouseDocument {
  semi_part?: string
  rework_send_id?: string
  repair_fee_anchor?: string
  repair_party_internal?: boolean
  attribution_split?:boolean; plan_changed?:boolean; supplement_pending?: string;
  input_pending_quantity?: string; input_settled_difference?: string
  task_origin?: 'INTERNAL' | 'EXTERNAL';
  task_pending_output_quantity?: string; task_settled_output_difference?: string
  pending_output_quantity?: string; settled_output_difference?: string
  no_replacement_quantity?: string
  id: string; kind: WarehouseOperationKind; sequence: number; business_date: string; accounting_month?: string
  data: WarehouseDocumentInput & {
    issue_match_origin?: IssueChoice['source']; direct_source_no?: string; handover_line_id?: string; stocktake_id?: string
    before_release_id?: string; evidence?: string
    repair_party_type?:'EXTERNAL_PROCESSOR'|'INTERNAL_WORKSHOP'|'UNRESOLVED'
    supplement_approved?:boolean;review_request_id?:string;review_kind?:string;borrow_source_order?:string;borrow_target_order?:string;review_decision_id?:string;processing_group_id?:string;fee_review_pending?:boolean;late_review_status?:'PENDING'|'NOT_REQUIRED'|'REVIEWED'|'FINANCE_PENDING';before_allocations?:{send_id:string;consumed_quantity:string;output_quantity:string;unit?:string}[];after_allocations?:{send_id:string;consumed_quantity:string;output_quantity:string;unit?:string}[]
    handover_document_id?: string; manual_receipt_id?: string; subcontract_order_id?: string; previous_location?: string
    subcontract_stage?: string; processor_id?: string; subcontract_output_id?: string; subcontract_receipt_id?: string
    subcontract_loss?: { shortfalls: SubcontractLossLine[]; raw_loss: SubcontractLossLine[]; rework_loss: SubcontractLossLine[] }
    procurement_receipt?: WarehouseBatch['procurement_receipt']
    receipt_note?: string; receipt_reference?: string; bulk_request_id?: string
    source_meta?: {kind:WarehouseLogMeta;reference:string;clue_id?:string;master_targets?:{id:string;code:string}[];opening_record_id?:string;opening_batch_no?:string;opening_source_line?:string;review_id?:string;late_receipt_id?:string;group_point_ids?:string[];origin_month?:string;check_id?:string;destination?:string;search?:string;refs?:{id:string;kind:string;day:string;sequence:number;voucher:string}[]}
    settled_input_differences?: { send_id: string; source_no?: string; source_line?: string; item_code?: string; unit: string; process_state: string; quantity: string }[]
    settled_output_difference?: string; task_close_voucher?: string; processor_snapshot?: {id:string;code:string;name:string}
    cutting_return_id?: string; cutting_issue_id?: string; unit_price?: string; currency?: string; memo_unit_price?: string; memo_currency?: string; price_unit?: string; memo_price_unit?: string
    issue_destination?: 'INDONESIA'; issue_approval_id?: string
    roll_flow?: FabricRollFlow; moved_segments?: RollSegments; restored_segments?: RollSegments
    fabric_over_issue?: FabricOverIssue
  }
  linked_rework_receipts?: string[]
  actor_name: string; occurred_at: string; reversed?: boolean; batch_snapshot?: WarehouseBatch
  supplier_returned_quantity?: string; replaced_quantity?: string
  supplier_return_batches?: { id: string; location: string; quantity: string }[]
  read_only?: boolean; receipt_record_id?: string
  closed?: boolean; close_reason?: string; cutting_received_quantity?: string
  closed_quantity?: string; defect_returned_quantity?: string; raw_returned_quantity?: string; handoff_closed?: boolean; output_only_closed?: boolean; input_followup_pending?: boolean; input_due_date?: string
  actual_returned?:string;issued_quantity?: string; returned_quantity?: string; received_quantity?: string; consumed_quantity?: string
  cutting_return_limit?: CuttingReturnLimit
}
interface SubcontractLossLine {
  item_name: string; quantity: string; unit: string; batch_id?: string; stock_issue_id?: string; stock_id?: string
  shares?: import('./fabricSubcontract').SubAttribution['shares']
}
export interface CuttingReturnLimit { day: string; quantity: string; reason: string }
export type PendingIssueSource = 'ALL' | 'REQUEST' | 'HANDOVER'
export type PendingIssue = {
  processing_status?: 'PENDING' | 'PARTIAL'
  id: string; business_date: string; item_name: string; unit: string
} & (
  | { source: 'REQUEST'; order_no: string; task_name: string; remaining: string }
  | { source: 'HANDOVER'; source_no: string; counterparty: string; pending_line_count: number; remaining: string | null }
)
export interface PendingRequestSummary {
  total: number
  request_total: number
  handover_total: number
  source: PendingIssueSource
  page: number
  pages: number
  items: PendingIssue[]
}
export interface SemiProgressItem {
  item_code: string; item_name: string; process_state: string; unit: string; part?: string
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
  previous_plan?: string; plan_change_date?: string
  stock: SemiProgressQuantity[]; processing: SemiProgressQuantity[]; packaging: SemiPackagingProgress[]; document_ids: string[]
  rework?: SemiReworkProgress[]; tasks?: SemiTaskProgress[]
}
export interface FabricCorrectionCheck {
  original_id: string
  reason: string
  blockers: Array<{ movement_id: string; name: string; hint: string }>
}
export interface SemiPostingWindow {
  through: string
  directions: Record<string, 'RECEIPT'|'ISSUE'|'NATURAL'>
  starts: Record<'RECEIPT'|'ISSUE'|'NATURAL', string>
}
export interface SemiBorrowWindow {
  demand: string
  issued: string
  reserved: string
  limit?: string
  remaining?: string
}
export interface WarehouseOperationsWorkspace {
  semi_borrow_windows?: Record<string,SemiBorrowWindow>
  posting_window?: SemiPostingWindow | null
  pending_request_closures?: Record<string, string>
  correction_check?: FabricCorrectionCheck
  source_conflicts?: { source_no:string; source_line:string; first_date:string; second_date:string; reason?:string }[]
  master_records?: SemiMasterRecord[]
  issue_groups?: FabricIssueGroup[]
  issue_approvals?: FabricIssueApproval[]
  over_issue_review?: FabricIssueReview[]
  order_progress?: SemiOrderProgress[]
  semi_summary?: {
    balances: { unit: string; quantity: string }[]
    open_requests: number
    ready_to_issue?: number
    fee_disputes?: number
    pending_damage?: number
    reviews?: { operations: number; attributions: number; counts: number; openings: number }
  }
  revision: number; stock: WarehouseBatch[]; documents: WarehouseDocument[]
  original_receipts?: WarehouseDocument[]
  locations?: WarehouseLocation[]
  permissions: Record<'read' | 'operate' | 'quality' | 'correct', boolean> & { master?: boolean; manage_master?: boolean; approve_issue?: boolean }
}
export type FabricMonthlyView = 'monthly' | 'reconciliation' | 'recipients'
export interface SemiDocumentsQuery {
  view: 'activity' | 'movements'; focus?:boolean; kind: string; actor: string; state: string
  date_from: string; date_to: string; search: string; page: number
}
export interface SemiDocumentsPage {
  posting_window?: SemiPostingWindow | null
  focus_total?: number
  has_historical_quality?: boolean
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
    source_meta?: {kind:WarehouseLogMeta;reference:string;clue_id?:string;master_targets?:{id:string;code:string}[];opening_record_id?:string;opening_batch_no?:string;opening_source_line?:string;review_id?:string;late_receipt_id?:string;group_point_ids?:string[];origin_month?:string;check_id?:string;destination?:string;search?:string;refs?:{id:string;kind:string;day:string;sequence:number;voucher:string}[]}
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
  receipt_record_id?: string; stock_batch_id?: string; issue_id?: string
  packaging_receipt_id?: string; packaging_group_id?: string; packaging_reversed?: boolean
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
export type FabricRollMode = 'WHOLE' | 'CUT'
export interface FabricIssuePlanLine { original_id: string; batch_id: string; quantity: string; mode?: FabricRollMode }
export interface FabricOverIssue {
  original_id: string; requested_quantity: string; previously_issued: string; planned_quantity: string
  extra_quantity: string; percentage: string; review_required: boolean; approved_by?: string; approval_id?: string
}
export interface FabricIssueReview extends FabricOverIssue {
  documents: { id: string; reversed: boolean }[]
  date: string; reason: string; actor_name: string
}
export interface FabricIssueApproval {
  id: string; status: 'PENDING' | 'APPROVED' | 'RETURNED'; request_ids: string[]; documents: string[]
  business_date: string; items: (FabricIssuePlanLine & { roll_no?: string; lot?: string; location?: string; unit?: string })[]
  excesses: FabricOverIssue[]; reason: string
  submitted_by: string; submitted_at: string; decision_note: string; decided_by: string; decided_at: string
}
export interface FabricRollIssue {
  issue_review?: IssueReview
  factory_id: 'huakang-c'; request_id: string; business_date: string; expected_revision: number
  counterparty: string; reason: string; items: FabricIssuePlanLine[]
  source_no?: string; destination?: 'INDONESIA'; approval_action?: 'SUBMIT'
}
export interface FabricIssueResult { documents: WarehouseDocument[]; approval?: FabricIssueApproval }
export interface FabricRollHistory {
  batches: WarehouseBatch[]
  movements: { id: string; kind: WarehouseOperationKind; date: string; reversed: boolean; flow: FabricRollFlow; segments?: RollSegments }[]
}
export interface FabricIssuePlan {
  group: FabricIssueGroup; revision: number; token: string; items: FabricIssuePlanLine[]; candidates: WarehouseBatch[]
  demands: { request: WarehouseDocument; remaining: string; available_on_date?: string; recommended: string; shortage: string }[]
}
export interface FabricGroupIssue {
  factory_id: 'huakang-c'; group_id: string; request_id: string; expected_revision: number; token: string
  business_date: string; confirmed: boolean; reason: string; items: FabricIssuePlanLine[]
  approval_action?: 'SUBMIT'
}
export const warehouseOperationsApi = {
  async semiDocumentReference(sequence:number, kind:string, day:string) {
    return (await http.get<{id:string}>('/warehouse-operations/semi/document-reference',{params:{factory_id:'huakang-c',sequence,kind,day}})).data
  },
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
  async pendingRequests(source: PendingIssueSource = 'ALL', page = 1, includeQueue = false) {
    return (await http.get<PendingRequestSummary>('/warehouse-operations/fabric/pending-requests', {
      params: { factory_id: 'huakang-c', source, page, include_queue: includeQueue },
    })).data
  },
  async recoverIssueGroup(input: { kind: 'group'; body: FabricIssueGroupSave } | { kind: 'issue'; body: FabricGroupIssue }): Promise<{ state: 'committed' | 'abandoned' }> { return (await http.post('/warehouse-operations/fabric/issue-groups/recover', input)).data },
  async saveIssueGroup(input: FabricIssueGroupSave): Promise<FabricIssueGroup> { return (await http.post('/warehouse-operations/fabric/issue-groups', input)).data },
  async previewIssueGroup(group_id: string, business_date: string): Promise<FabricIssuePlan> { return (await http.post('/warehouse-operations/fabric/issue-groups/preview', { factory_id: 'huakang-c', group_id, business_date })).data },
  async issueGroup(input: FabricGroupIssue) { return (await http.post<FabricIssueResult>('/warehouse-operations/fabric/issue-groups/issue', input)).data },
  async rollIssue(input: FabricRollIssue) { return (await http.post<FabricIssueResult>('/warehouse-operations/fabric/roll-issues', input)).data },
  async decideIssue(id: string, decision: 'APPROVE' | 'RETURN', reason = '') {
    return (await http.post<FabricIssueApproval>(`/warehouse-operations/fabric/issue-approvals/${encodeURIComponent(id)}`,
      { factory_id: 'huakang-c', decision, reason })).data
  },
  async rollHistory(id: string) {
    return (await http.get<FabricRollHistory>(`/warehouse-operations/fabric/rolls/${encodeURIComponent(id)}`,
      { params: { factory_id: 'huakang-c' } })).data
  },
  async recover(warehouse: WarehouseDomain, input: WarehouseDocumentInput): Promise<{state:'committed'|'abandoned'}> { return (await http.post(`/warehouse-operations/${warehouse}/documents/recover`, input)).data },
  async orderSummary(query: FabricOrderSummaryQuery) { return (await http.get<FabricOrderReport>('/warehouse-operations/fabric/order-summary', { params: { factory_id: 'huakang-c', ...query } })).data },
  async monthly(query: FabricMonthlyQuery) { return (await http.get<FabricMonthlyReport>('/warehouse-operations/fabric/monthly', { params: { factory_id: 'huakang-c', ...query } })).data },
  async exportMonthly(query: FabricMonthlyQuery, version: string) { return (await http.get<Blob>('/warehouse-operations/fabric/monthly/export', { params: { factory_id: 'huakang-c', ...query, version }, responseType: 'blob' })).data },
  async saveLocation(input: { factory_id: 'huakang-c'; request_id: string; id: string; expected_revision: number; warehouse: string; code: string; status: 'ACTIVE' | 'INACTIVE' }) { return (await http.post<WarehouseLocation>('/warehouse-operations/semi/locations', input)).data },
  async issueFabricStockBatches(input: FabricStockIssue): Promise<{ documents: WarehouseDocument[] }> {
    return (await http.post('/warehouse-operations/fabric/issues/by-batch', input)).data
  },
  async recoverFabricStockBatches(input: FabricStockIssue): Promise<{ state: 'committed' | 'abandoned' }> {
    return (await http.post('/warehouse-operations/fabric/issues/by-batch/recover', input)).data
  },
  async bulkIssue(warehouse: WarehouseDomain, input: WarehouseBulkIssue) { return (await http.post(`/warehouse-operations/${warehouse}/issues/bulk`, input)).data },
  async workspace(warehouse: WarehouseDomain, includeCuttingReturns = false, includeOrderProgress = false, correctionId?: string) {
    return (await http.get<WarehouseOperationsWorkspace>(`/warehouse-operations/${warehouse}`, { params: {
      factory_id: 'huakang-c', include_cutting_returns: includeCuttingReturns || undefined, include_order_progress: includeOrderProgress || undefined,
      correction_id: correctionId,
    } })).data
  },
  async cuttingReturnLimit(issueId: string, day: string) {
    return (await http.get<CuttingReturnLimit>('/warehouse-operations/fabric/return-limit', { params: { factory_id: 'huakang-c', issue_id: issueId, day } })).data
  },
  async post(warehouse: WarehouseDomain, input: WarehouseDocumentInput) {
    return (await http.post<WarehouseDocument>(`/warehouse-operations/${warehouse}/documents`, input)).data
  },
}
