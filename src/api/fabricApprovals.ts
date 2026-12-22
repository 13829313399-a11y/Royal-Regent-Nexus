import { http } from '@/lib/http'

export type FabricApprovalSource = 'MOVEMENT' | 'RECEIPT' | 'SUBCONTRACT' | 'COUNT' | 'METADATA' | 'PRICE' | 'STATUS' | 'PURCHASE_LINK'
export type FabricApprovalCategory = 'ROLL_ISSUE' | 'CORRECTION' | 'STOCKTAKE' | 'SUBCONTRACT_LOSS' | 'VALUATION' | 'STATUS'
export type FabricApprovalStatus = 'PENDING' | 'APPROVED' | 'RETURNED' | 'INVALIDATED'
export type FabricApprovalMode = 'review' | 'mine' | 'audit'
export type FabricStockStatus = 'NORMAL' | 'COMMON' | 'UNASSIGNED' | 'STALE' | 'IMPAIRMENT'

export interface FabricValuation {
  customer_name: string
  currency: string
  quantity: string
  unit_price: string | null
  price_unit: string
  amount: string | null
  status: string
  priced_quantity?: string
  free_quantity?: string
}

export interface FabricStockComparison {
  id: string
  item_code: string
  item_name: string
  quantity: string
  unit: string
  customer_name: string
  production_no: string
  location: string
  lot: string
  roll_no: string
  inventory_status: FabricStockStatus
  valuation: FabricValuation[]
}

export interface FabricAccountEntry {
  direction: 'TRANSFER_OUT' | 'TRANSFER_IN'
  customer_name: string
  currency: string
  quantity: string
  unit: string
  amount: string | null
}

export interface FabricProductionState {
  state: 'IN_PRODUCTION' | 'UNKNOWN' | 'FINISHED' | 'CANCELLED' | 'UNASSIGNED'
  release_no: string
}

export interface FabricStockPolicyEvent {
  id: string
  approval_id: string
  action: 'PRICE' | 'STATUS'
  inventory_status?: FabricStockStatus
  original_customer: string
  original_customers?: string[]
  original_production_no: string
  business_date: string
  approved_by: string
  reason: string
  reason_code?: string
  approval_authorizer?: string
  approval_basis?: string
  account_entries?: FabricAccountEntry[]
}

export interface FabricApproval {
  id: string
  factory_id: string
  status: FabricApprovalStatus
  category: FabricApprovalCategory
  source: FabricApprovalSource | 'REQUEST'
  target_id: string
  record_id: string
  reason: string
  business_date: string
  submitted_at: string
  submitted_by: string
  direct: boolean
  decided_by: string
  decided_at: string
  count_summary?: {
    note: string; line_count: number; difference_count: number; triggers: string[]; amount_cny: string | null
    item_name?: string; book?: string; actual?: string; difference?: string; percent?: string | null; unit?: string
  }
  decision_note: string | unknown[]
  effect_ids: string[]
  impact: {
    changes?: { before: FabricStockComparison; after: FabricStockComparison }[]
    dependencies?: Record<string, unknown>[]
    requests?: { original_id: string; requested_quantity: string; previously_issued: string; planned_quantity: string; after_quantity: string; percentage?: string; extra_quantity?: string }[]
    rolls?: { id: string; item_code?: string; item_name?: string; lot?: string; roll_no?: string; quantity: string; picked: string; unit?: string }[]
    shortfalls?: Record<string, unknown>[]
    raw_loss?: Record<string, unknown>[]
    rework_loss?: Record<string, unknown>[]
    accounting?: FabricAccountEntry[]
    production?: FabricProductionState | null
    authorizer?: string
    authorization_basis?: string
  }
}

export interface FabricApprovalEntry { can_review: boolean; can_submit: boolean; pending: number }
interface FabricApprovalBoard extends FabricApprovalEntry { items: FabricApproval[] }
interface FabricApprovalResult { approval_id: string; status: FabricApprovalStatus; reason?: string }

interface FabricStockPolicy {
  batch_id: string
  item_code: string
  item_name: string
  qty: string
  unit: string
  status: FabricStockStatus
  shared_ownership: boolean
  customer_name: string
  production: FabricProductionState
  valuation: FabricValuation[]
  location: string
  lot: string
  roll_no: string
  history: FabricStockPolicyEvent[]
  revision: number
  can_operate: boolean
  can_correct: boolean
}

const base = '/warehouse-operations/fabric'
const scope = { factory_id: 'huakang-c' }
export const fabricApprovalsApi = {
  async list(mode: FabricApprovalMode) {
    return (await http.get<FabricApprovalBoard>(base + '/approvals', { params: { ...scope, mode } })).data
  },
  async post(source: FabricApprovalSource, target_id: string, command: object, direct = false) {
    return (await http.post<FabricApprovalResult>(base + '/approvals', {
      ...scope, source, target_id, command, mode: direct ? 'DIRECT' : 'SUBMIT',
    })).data
  },
  async decide(id: string, decision: 'APPROVE' | 'RETURN', reason: string) {
    return (await http.post<FabricApprovalResult>(`${base}/approvals/${encodeURIComponent(id)}/decision`, {
      ...scope, decision, reason,
    })).data
  },
  async stock(batchId: string) {
    return (await http.get<FabricStockPolicy>(`${base}/stock-policy/${encodeURIComponent(batchId)}`, { params: scope })).data
  },
}
