import { http } from '@/lib/http'
import type { CartonInventoryBalanceResponse } from './cartonProcurement'

export type StocktakeStatus = 'DRAFT' | 'SUBMITTED' | 'POSTED' | 'CANCELLED'
export interface StocktakeHeader {
  id: string; factory_id: string; status: StocktakeStatus; revision: number
  created_by: string; created_by_name: string; created_at: string
  assignee_id?: string; assignee_name?: string; posting_date?: string
  submitted_by: string; submitted_by_name: string; submitted_at: string
  reviewed_by: string; reviewed_by_name: string; reviewed_at: string; note: string
}
export interface StocktakeLine extends CartonInventoryBalanceResponse {
  id: string; initial_quantity: string; count_book_quantity: string; current_quantity: string | null
  actual_quantity: string | null; difference: string | null; reason: string
  location_changed: boolean; movement_id: string
  changed?: boolean; needs_return?: boolean; fixed_count?: boolean; shortage?: boolean; current_revision?: number
}
export interface StocktakeDetail extends StocktakeHeader {
  business_today?: string; earliest_date?: string
  review_assessment?: { policy: StocktakePolicy; requires_supervisor: boolean; triggers: string[]; absolute_amount_cny: string; has_difference: boolean; complete: boolean } | null
  pending_review_count?: number
  review_conclusions?: { id: string; at: string; actor: string; conclusion: string }[]
  reconciliation_error?: string
  ledger_token: string; cutoff_at: string; basis_changed: boolean; lines: StocktakeLine[]
  events: { action: string; actor: string; at: string; detail: { reason?: string; previous_name?: string; assignee_name?: string; posting_date?: string; review_assessment?: {
    requires_supervisor: boolean; same_actor_confirmation: boolean; supervisor_authorized: boolean
  } } }[]
}
export type StocktakeAction = 'SAVE' | 'AUTO_SUBMIT' | 'SUBMIT' | 'APPROVE' | 'CONFIRM' | 'RETURN' | 'CANCEL' | 'TRANSFER'
export interface StocktakeAssignee { id: string; name: string; username: string }
export interface StocktakePolicy { factory_id: string; revision: number; amount_threshold: string; ratio_threshold: string }
export interface PendingStocktakeReview { id: string; date: string; pending_count: number }
export const cartonStocktakeApi = {
  async assignees(factory_id: string) {
    return (await http.get<StocktakeAssignee[]>('/carton-procurement/stocktake-assignees', { params: { factory_id } })).data
  },
  async pendingReviews(factory_id: string, period = '', signal?: AbortSignal) {
    return (await http.get<PendingStocktakeReview[]>('/carton-procurement/stocktake-review-pending', { params: { factory_id, period }, signal })).data
  },
  async policy(factory_id: string) {
    return (await http.get<StocktakePolicy>('/carton-procurement/stocktake-policy', { params: { factory_id } })).data
  },
  async updatePolicy(payload: { factory_id: string; expected_revision: number; amount_threshold: string; ratio_threshold: string; reason: string }) {
    return (await http.put<StocktakePolicy>('/carton-procurement/stocktake-policy', payload)).data
  },
  async list(factory_id: string, offset = 0, status: StocktakeStatus | '' = '', filters: Record<string, string> = {}) {
    return (await http.get<StocktakeHeader[]>('/carton-procurement/stocktakes', { params: { factory_id, offset, limit: 100, status, ...filters } })).data
  },
  async detail(factory_id: string, id: string) {
    return (await http.get<StocktakeDetail>(`/carton-procurement/stocktakes/${id}`, { params: { factory_id } })).data
  },
  async create(factory_id: string, position_keys: string[]) {
    return (await http.post<StocktakeDetail>('/carton-procurement/stocktakes', { factory_id, position_keys })).data
  },
  async reviewPosted(id: string, payload: { factory_id: string; expected_revision: number; conclusion: string }) {
    return (await http.post<StocktakeDetail>(`/carton-procurement/stocktakes/${id}/review-posted`, payload)).data
  },
  async act(id: string, payload: {
    factory_id: string; expected_revision: number; action: StocktakeAction; ledger_token: string
    cutoff_acknowledged: boolean; reason: string; posting_confirmed?: boolean
    posting_date?: string; assignee_id?: string
    lines: { id: string; actual_quantity: string | null; reason: string }[]
  }) {
    return (await http.post<StocktakeDetail>(`/carton-procurement/stocktakes/${id}/actions`, payload)).data
  },
}
