import type { Planning, PlanTaskInput } from './planning'
import { http } from '@/lib/http'
import { CUTTING_FACTORY } from './navigation'
import type { Command, MasterRecord, Requirement } from './api'
import type { ScheduleBucket } from './location'

export interface DemandInput { row: number; quantity: string; purchase_mode: 'purchase' | 'no_purchase'; no_purchase_reason: string }
export interface Demand extends Requirement { row: number; quantity: string; purchase_mode?: 'purchase' | 'no_purchase'; no_purchase_reason?: string; theoretical_quantity: string; replied_quantity: string; awaiting_reply_quantity: string; material: { code: string; name: string } }
export interface EtaPurchaseSource { id: string; revision: number; detail_no?: string }
export interface PurchaseCandidate extends EtaPurchaseSource {
  detail_no: string; production_no: string; quantity: string | null; unit: string
}
export interface PurchaseProgress {
  read_at: string
  sources: { row: number; id: string; order_no: string; detail_no: string; unit: string; linked_revision: number; current_revision: number | null
    status: 'active' | 'identity_changed' | 'unavailable'; received_quantity: string | null; outstanding_quantity: string | null }[]
  cutting: { row: number; unit: string; signed_quantity: string; returned_quantity: string }[]
}
export interface EtaBatch { row: number; quantity: string; expected_date: string; supplier: string; purchase_reference: string; purchase_source?: EtaPurchaseSource }
export interface OrderReceipt {
  mode: 'automatic' | 'manual' | 'note_only'
  source_version: number
  received_at: string
  note_comparison?: { before_version: number; before: string; after: string }
}
export interface OrderData {
  planning?: Planning
  unplanned_task?: PlanTaskInput & { bom_id:string; bom_version:number; dispatch_id:string }
  receipt?: OrderReceipt
  order: Record<string, string | number | null>; dispatch_id: string; bom: MasterRecord | null
  target_sets?: number; quantity_basis?: string; bom_match_basis?: string; purchase_reconciliation_required: boolean
  requisition: { version: number; lines: Demand[]; actor_id: string; created_at: string } | null; batches: EtaBatch[]
  pending_requisition_version?: number | null
  reconciliation_request?: { kind: string; actor_id: string; reason: string } | null
  reconciliation?: { requisition_version: number; disposition: string; evidence: string; actor_id: string; created_at: string }
}
export interface OrderRevision { version: number; data: OrderData; actor_id: string; created_at: string; reason: string }
export interface PendingPurchase extends Pick<OrderData, 'requisition' | 'bom' | 'order' | 'batches'> {
  has_purchase_evidence?: boolean
  prior_purchase_reply?: { revision: number; batches: EtaBatch[] } | null
}
export interface StockCheck {
  has_material_activity?: boolean
  state: 'ready' | 'short' | 'unknown'
  token: string
  lines: Array<{ row: number; code: string; name: string; unit: string; required: string; covered: string | null; gap: string | null; reason: string; pending_inspection: boolean }>
}
export type LedgerStatus = 'unfinished' | 'completed' | 'unreported' | 'in_progress' | 'awaiting_handover'
export type ReportStatus = 'all' | 'reported' | LedgerStatus
export interface CuttingOrder { production?: {reported:boolean;completed:number;handed:number}; stock_check?: StockCheck; planning_summary?: { receipt_review_required?: boolean; states?: string[]; published_stale: boolean; draft_stale: boolean; published_version: number | null; draft_version: number | null }; line_id: string; dispatch_id: string; source_version: number; snapshot: OrderData['order']; received_at: string; needs_receipt: boolean; current: OrderRevision | null; workflow_status?: string; expected_date_passed?: boolean; pending_purchase?: PendingPurchase | null }
export interface Page<T> { data: T[]; total: number; page: number; page_size: number }
export type OrderAction = 'receive' | 'bom' | 'requisition' | 'eta' | 'withdraw' | 'reconcile' | 'plan' | 'plan-publish'
export type OrderCommand = Command & { stock_check?: string } & ({ tasks: PlanTaskInput[]; receipt_snapshot?:string; removed_task_reasons?: Record<string,string> } | { draft_version: number } | { dispatch_id: string } | { bom_id: string; bom_version: number; target_sets: number; quantity_basis: string; bom_match_basis: string } | { lines: DemandInput[] } | { requisition_version: number; batches: EtaBatch[] } | { requisition_version: number } | { requisition_version: number; disposition: 'not_ordered' | 'cancelled_or_reallocated'; evidence: string; all_handled: boolean })
const base = '/cutting-operations/orders'
const params = { factory_id: CUTTING_FACTORY }
export const ordersApi = {
  async read(id: string): Promise<CuttingOrder> { return (await http.get(`${base}/${encodeURIComponent(id)}`, { params })).data },
  async list(page = 1, q = '', status = '', planStatus = '', changesOnly = false, scheduleBucket?: ScheduleBucket, reportStatus?: ReportStatus): Promise<Page<CuttingOrder> & {report_counts?:Record<'all'|'reported'|'unreported',number>;ledger_counts?:Record<LedgerStatus,number>}> {
    return (await http.get(base, { params: { ...params, page, q, status:status||undefined, plan_status:planStatus||undefined,
      changes_only:changesOnly||undefined, schedule_bucket:scheduleBucket, report_status:reportStatus } })).data
  },
  async history(id: string, page = 1): Promise<Page<OrderRevision>> { return (await http.get(`${base}/${encodeURIComponent(id)}/versions`, { params: { ...params, page } })).data },
  async purchaseCandidates(id: string, row: number, reference: string, supplier: string): Promise<{ items: PurchaseCandidate[] }> {
    return (await http.get(`${base}/${encodeURIComponent(id)}/purchase-candidates`, { params: { ...params, row, reference, supplier } })).data
  },
  async purchaseProgress(id: string): Promise<PurchaseProgress> {
    return (await http.get(`${base}/${encodeURIComponent(id)}/purchase-progress`, { params })).data
  },
  async command(id: string, action: OrderAction, body: OrderCommand): Promise<CuttingOrder> { return (await http.post(`${base}/${encodeURIComponent(id)}/${action}`, body)).data },
  async recover(id: string, action: OrderAction, command: OrderCommand): Promise<{ state: 'committed'; result: CuttingOrder } | { state: 'abandoned' }> { return (await http.post(`${base}/${encodeURIComponent(id)}/operations/recover`, { action, command })).data },
}
