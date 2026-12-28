import { http } from '@/lib/http'
import type { BudgetCurrency } from './fabricDashboard'

export const closingRoot = '/modules/pmc-warehouse/fabric-warehouse/closing'
const api = '/warehouse-operations/fabric'
const factory_id = 'huakang-c'
export const amountFields = ['opening', 'net_inbound', 'outbound', 'adjustment', 'closing'] as const
export type MonthAmountField = typeof amountFields[number]
export type CloseTab = 'summary' | 'customer' | 'status' | 'supplier' | 'pending' | 'history'

export interface MonthSettings {
  inbound_day: number
  outbound_day: number
  hkd_to_cny: string | null
  usd_to_cny?: string | null
  budget_amount: string | null
  budget_currency: BudgetCurrency
}
export interface MonthPeriod extends MonthSettings {
  month: string; revision: number; locked: boolean; latest_lock: string; available: boolean
}
export type Statement = Record<MonthAmountField, string> & {
  customer: string; currency: string; check: string; rounding: string
  translations?: Partial<Record<'HKD' | 'USD', Record<MonthAmountField | 'rounding', string>>>
}
export interface AffectedVoucher {
  id: string; kind: string; date: string; before: string; after: string; href: string
}
export interface CloseRecord {
  id: string; date: string; accounting_month: string; href: string; item_code: string; item_name: string
  quantity: string; unit: string; source_no?: string; name?: string; customer?: string; currency?: string
  original_customer?: string; production_no?: string; status?: string; reason?: string
  amount?: string; loss_amount?: string; reference_amount?: string; field?: MonthAmountField; party_name?: string; kind_label?: string; replaced?: string; pending?: string
  amount_rows?: { customer: string; currency: string; amount: string }[]
}
interface ClosePage { total: number; records: CloseRecord[] }
interface ReviewPosition {
  sequence: number; receipt_at: string; receipt_ids: string[]
}
export interface LockVoucher {
  id: string; date: string; kind: string; accounting_month: string; href: string; source_no: string; original_id: string
}
export interface LockCheck {
  period: MonthPeriod
  future: boolean
  review: NonNullable<MonthCloseResult['lock_review']> | null
  vouchers: LockVoucher[]
  pricing_gaps: MonthPricingGaps
}
export interface LockFigures {
  inbound: number; outbound: number; closing_cents: Record<string, string>
}
export interface MonthPricingGaps {
  count: number
  totals: { unit: string; quantity: string }[]
  rows: { batch_id: string; item_code: string; item_name: string; lot: string; roll_no: string; location: string;
    unit: string; quantity: string; source_no: string; reason: string }[]
}
export interface MonthCloseResult {
  pricing_gaps?: MonthPricingGaps
  lock_review?: LockFigures & { token: string; position?: ReviewPosition }
  period: MonthPeriod; from_date: string; to_date: string; can_manage: boolean; warehouse?: Statement[]; summary?: Statement[]
  version: string; suppliers?: string[]; details?: ClosePage; status?: ClosePage; supplier?: ClosePage; pending?: ClosePage
  history?: { revision: number; action: 'SETTINGS' | 'LOCK' | 'UNLOCK'; actor_name: string; occurred_at: string;
    has_archive?: boolean; reason: string; settings: MonthSettings | null; affected: AffectedVoucher[] }[]
}
export interface MonthCloseQuery {
  month: string; view: CloseTab; from_date?: string; to_date?: string; supplier?: string; customer?: string; currency?: string; page?: number
}
export interface MonthCommand {
  month: string; expected_revision: number; request_id: string; reason?: string; review_token?: string
}
export interface CutoffCommand extends MonthCommand, MonthSettings { preview_token?: string }
export interface CutoffPreview { token: string; affected: AffectedVoucher[]; blocked: string }

export const fabricMonthCloseApi = {
  async read(query: MonthCloseQuery, signal?: AbortSignal) {
    return (await http.get<MonthCloseResult>(api + '/month-close', { params: { factory_id, ...query }, signal })).data
  },
  async checkLock(month: string, position?: ReviewPosition) {
    return (await http.post<LockCheck>(api + '/monthly/lock-review', { factory_id, month, position })).data
  },
  async preview(command: CutoffCommand) {
    return (await http.post<CutoffPreview>(api + '/monthly/cutoff-preview', { factory_id, ...command })).data
  },
  async update(action: 'cutoff' | 'lock' | 'unlock', command: MonthCommand | CutoffCommand) {
    return (await http.post<MonthPeriod>(api + '/monthly/' + action, { factory_id, ...command })).data
  },
  async requestStatus(requestId: string) {
    return (await http.get<{ committed: boolean }>(api + '/monthly/requests/' + requestId, { params: { factory_id } })).data
  },
  async archive(month: string, revision: number, signal: AbortSignal) {
    return (await http.get<Blob>(api + '/month-close/archive', {
      params: { factory_id, month, revision }, responseType: 'blob', signal,
    })).data
  },
  async export(query: Pick<MonthCloseQuery, 'month' | 'supplier' | 'from_date' | 'to_date'>, include_pending: boolean) {
    return (await http.get<Blob>(api + '/month-close/export', {
      params: { factory_id, ...query, include_pending }, responseType: 'blob',
    })).data
  },
  async periodForReceipt(day: string, signal?: AbortSignal) {
    return (await http.get<{ accounting_month: string }>(api + '/receipt-accounting-month', {
      params: { factory_id, day }, signal,
    })).data.accounting_month
  },
}
