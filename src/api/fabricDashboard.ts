import { http } from '@/lib/http'
import type { FabricApprovalEntry } from './fabricApprovals'

export type BudgetCurrency = 'CNY' | 'HKD' | 'USD' | 'EUR'
export interface FabricReceiptBudget {
  month: string
  amount: string
  currency: BudgetCurrency
  revision: number
  actor_name: string
  occurred_at: string
}
interface Quantity { quantity: string; unit: string }
export interface FabricSubcontractTodo {
  loss_pending?: boolean
  id: string; source_no: string; processor: string; process: string; due_date: string
  outside: boolean; late: boolean; waiting: Quantity[]; outstanding: Quantity[]; undelivered: Quantity[]
}
export interface FabricDashboardSummary {
  approval_entry?: FabricApprovalEntry
  pending_purchase_count?: number
  month: string
  budget: FabricReceiptBudget | null
  budget_ready: boolean
  formal_period?: boolean
  budget_spent?: string | null
  hkd_to_cny?: string | null
  usd_to_cny?: string | null
  budget_rate_missing?: boolean
  can_manage_budget: boolean
  subcontract: { total: number; outside: number; late: number; waiting: number; items: FabricSubcontractTodo[] }
  receipts: {
    priced: { currency: BudgetCurrency; amount: string }[]
    unpriced: Quantity[]
    unpriced_count: number
  }
}
export type BudgetSave = Pick<FabricReceiptBudget, 'month' | 'amount' | 'currency'> & {
  expected_revision: number
  request_id: string
}

export const fabricDashboardApi = {
  async summary(includeQueue = false) {
    return (await http.get<FabricDashboardSummary>('/warehouse-operations/fabric/dashboard-summary', {
      params: { factory_id: 'huakang-c', include_queue: includeQueue },
    })).data
  },
  async saveBudget(body: BudgetSave) {
    return (await http.post<FabricReceiptBudget>('/warehouse-operations/fabric/receipt-budget', {
      factory_id: 'huakang-c', ...body,
    })).data
  },
}
