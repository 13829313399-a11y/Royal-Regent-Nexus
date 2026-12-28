import { http } from '@/lib/http'
import type { MasterRecord } from './fabricMaster'
import type { MaterialCategory } from './fabricReceiving'
import type { FabricCurrency, FabricSourceTraits, FabricSourceType, FabricUsage } from './fabricSources'

export type PurchaseScope = 'PENDING' | 'RETURNED' | 'ALL' | 'TRACKING'
export type PurchaseView = 'OUTSTANDING' | 'NOT_ARRIVED' | 'PARTIAL' | 'ARRIVAL_REVIEW' | 'CHANGED' | 'OVERDUE' | 'DUE_TODAY' | 'AWAITING_DATE' | 'QUANTITY_REVIEW'
export type TrackingSummary = Record<'outstanding' | 'not_arrived' | 'partial' | 'arrival_review' | 'changed', number> & Partial<Record<'overdue' | 'due_today' | 'awaiting_date' | 'quantity_review', number>>
export interface ChaseResolution { id: string; revision: number; starting_quantity: string; evidence: string; actor_name: string; occurred_at: string; cutoff: { first_receipt_id: string | null; receipt_count_at_confirmation: number; warehouse_received_at_confirmation: string; before_all_system_receipts: true } }
export interface PurchaseFilters { supplier?: string; unit?: string; source_category?: string; source_type?: FabricSourceType | ''; usage?: FabricUsage | ''; category?: string; promise_from?: string; promise_to?: string; order_no?: string; production_no?: string; material_code?: string; style_no?: string; import_batch?: string; quantity_review?: string; sort?: string; group_key?: string; purchase_id?: string; located_order_no?: string }
export interface PurchaseMaterialGroup {
  key: string; supplier: string; material_code: string; material_name: string; unit: string
  line_count: number; order_count: number; production_count: number; supplement_count: number
  remaining_quantity: string | null; known_remaining_quantity: string; unknown_quantity_count: number
  warehouse_received_quantity: string | null; known_received_quantity: string; unknown_received_count: number
  earliest_promise: string | null; latest_promise: string | null
  overdue_count: number; due_today_count: number; awaiting_date_count: number; changed_count: number
}
export interface PurchaseGroupResult {
  total: number; line_total: number; groups: PurchaseMaterialGroup[]; summary: TrackingSummary
  options?: { suppliers: string[]; units: string[]; imports?: { id: string; name: string }[] }; can_receive?: boolean; can_receive_pending_purchase?: boolean
}
export type ImportAction = 'ALL' | 'NEW' | 'UPDATE' | 'UNCHANGED' | 'BLOCKED' | 'EXCLUDED'
export interface ReceiptPriceDefault { unit_price: string; price_unit: string; currency: FabricCurrency; from_prior: boolean }
export interface PurchasePriceReference { unit_price: string | null; price_unit: string; currency: FabricCurrency }
export interface PurchaseFacts extends FabricSourceTraits {
  customer_name?: string
  customer_basis?: string
  source_category?: 'PURCHASE' | 'SUPPLEMENT' | 'RETURN'
  source_document_no?: string
  currency?: FabricCurrency
  return_no?: string
  return_date?: string | null
  return_quantity?: string
  return_reason?: string
  supplement_no?: string
  style_no?: string
  workshop_group?: string
  release_date?: string | null
  release_date_raw?: string
  status: 'PENDING' | 'RETURNED'
  source_line_id: string
  order_no: string
  supplier: string
  production_no: string
  plan_no: string
  material_code: string
  old_material_code: string
  material_name: string
  unit: string
  contract_no: string
  ordered_quantity: string
  cutover_ordered?: string
  cutover_received?: string
  reported_received_quantity: string | null
  reported_received_quantity_basis?: 'EMPTY_PENDING_DELIVERY'
  unit_price: string | null
  order_date: string | null
  order_date_raw: string
  delivery_detail: string
  delivery_note_no: string
  delivery_note_date: string | null
  delivery_note_date_raw: string
  reported_receipt_date: string | null
  reported_receipt_date_raw: string
  supplier_reply: string
  supplier_reply_date: string | null
  supplier_reply_note?: string
  second_reply: string
  second_reply_date: string | null
  second_reply_note?: string
  note: string
  warehouse_note: string
}
export interface ImportCounts { total: number; new: number; updated: number; unchanged: number; blocked: number; excluded?: number; warnings: number; pending: number; returned: number }
export interface PurchasePreviewRow { row_key: string; sheet: string; row_number: number; facts: PurchaseFacts; previous: PurchaseFacts | null; changes: string[]; action: Exclude<ImportAction, 'ALL'>; errors: string[]; warnings: string[]; exclusion?: string; customer_suggestions?: string[] }
export interface PurchasePreview { preview_token: string; revision: number; counts: ImportCounts; sheets: string[]; ignored_sheets: string[]; excluded_history?: number; filtered_total: number; offset: number; limit: number; items: PurchasePreviewRow[] }
export interface ImportWithdrawal { actor_name: string; occurred_at: string; reason: string; remove_count: number; restore_count: number }
export interface PurchaseImport { id: string; source_name: string; actor_name: string; occurred_at: string; counts: ImportCounts; scope: PurchaseScope; stock_posted: false; can_withdraw?: boolean; withdrawal?: ImportWithdrawal }
export interface PurchaseLine {
  id: string; revision: number; updated_at: string; facts: PurchaseFacts; reported_outstanding_quantity?: string | null
  unreviewed_changes?: number; tracking?: Partial<Record<keyof TrackingSummary, boolean>>; receipt_count?: number
  prior_received_quantity?: string | null; warehouse_received_quantity?: string; warehouse_outstanding_quantity?: string | null
  starting_chase_quantity?: string | null; chase_resolution?: ChaseResolution | null; receipt_reconciliation_required?: boolean
  receipt_quantity_review_required?: boolean; receipt_quantity_conflict?: boolean; receipt_identity_review_required?: boolean; promise_date?: string | null; promise_text?: string; overdue_days?: number; promise_elapsed_days?: number | null
  material_category?: MaterialCategory | null; master_material?: MasterRecord | null
  quota_occupied_quantity?: string; reduced_below_quota?: boolean; quota_history_estimated?: boolean
}
export interface PurchaseDetail extends Omit<PurchaseLine, 'updated_at'> { receipt_price_default?: ReceiptPriceDefault | null; can_review?: boolean; can_receive?: boolean; active?: boolean; delivery_documents?: { id: string; source_no: string }[]; available_locations?: { id: string; label: string; code: string; name: string; warehouse: string; category?: string }[]; chase_resolution_history?: ChaseResolution[]; evidence: { id?: string; withdrawal?: ImportWithdrawal; source_name: string; sheet: string; row_number: number; actor_name: string; occurred_at: string; before: Partial<PurchaseFacts>; after: PurchaseFacts }[] }
export interface WithdrawalPreview { id: string; source_name: string; remove_count: number; restore_count: number; preview_token: string; revision: number }
export interface ManualFabricSource {
  request_id: string; source_type: 'LOCAL' | 'CUSTOMER'; usage: FabricUsage; supplier: string
  material_code: string; material_name: string; material_category: MaterialCategory; unit: string
  quantity: string; unit_price: string; currency: FabricCurrency; expected_date: string; document_no: string; note: string
}
export interface ManualFabricSourceResult { source_id: string; order_no: string }

function form(file: File, scope: PurchaseScope) {
  const body = new FormData()
  body.append('factory_id', 'huakang-c'); body.append('scope', scope); body.append('file', file)
  return body
}
const uploadOptions = { headers: { 'Content-Type': 'multipart/form-data' }, timeout: 120_000 }
export const fabricProcurementApi = {
  async groups(search = '', offset = 0, view: PurchaseView = 'OUTSTANDING', filters: PurchaseFilters = {}) {
    const cleanFilters = Object.fromEntries(Object.entries(filters).filter(([, value]) => value))
    return (await http.get<PurchaseGroupResult>('/fabric-warehouse/procurement/lines', { params: { factory_id: 'huakang-c', status: 'PENDING', search, offset, view, ...cleanFilters, group_by: 'MATERIAL' } })).data
  },
  async preview(file: File, scope: PurchaseScope, offset = 0, action: ImportAction = 'ALL') {
    const body = form(file, scope); body.append('offset', String(offset)); body.append('action', action)
    return (await http.post<PurchasePreview>('/fabric-warehouse/procurement/imports/preview', body, uploadOptions)).data
  },
  async apply(file: File, scope: PurchaseScope, previewToken: string, requestId: string, acknowledgeExcluded: boolean, customerChoices?: Record<string, string>) {
    const body = form(file, scope)
    body.append('preview_token', previewToken); body.append('request_id', requestId)
    body.append('confirmed', 'true'); body.append('acknowledge_excluded', String(acknowledgeExcluded))
    if (customerChoices) body.append('customer_choices', JSON.stringify(customerChoices))
    return (await http.post<PurchaseImport>('/fabric-warehouse/procurement/imports/apply', body, uploadOptions)).data
  },
  async createSource(input: ManualFabricSource) {
    return (await http.post<ManualFabricSourceResult>('/fabric-warehouse/procurement/lines/manual', { factory_id: 'huakang-c', ...input })).data
  },
  async lines(status: Exclude<PurchaseScope, 'TRACKING'>, search = '', offset = 0, view?: PurchaseView, filters: PurchaseFilters = {}) {
    const cleanFilters = Object.fromEntries(Object.entries(filters).filter(([, value]) => value))
    return (await http.get<{ total: number; items: PurchaseLine[]; offset: number; limit: number; summary: TrackingSummary; options?: { suppliers: string[]; units: string[]; imports?: { id: string; name: string }[] }; can_receive?: boolean; can_receive_pending_purchase?: boolean }>('/fabric-warehouse/procurement/lines', { params: { factory_id: 'huakang-c', status, search, offset, view, ...cleanFilters } })).data
  },
  async detail(id: string) {
    return (await http.get<PurchaseDetail>(`/fabric-warehouse/procurement/lines/${encodeURIComponent(id)}`, { params: { factory_id: 'huakang-c' } })).data
  },
  async imports(offset = 0) {
    return (await http.get<{ items: PurchaseImport[]; can_import: boolean }>('/fabric-warehouse/procurement/imports', { params: { factory_id: 'huakang-c', offset } })).data
  },
  async withdrawalPreview(id: string) {
    return (await http.get<WithdrawalPreview>(`/fabric-warehouse/procurement/imports/${encodeURIComponent(id)}/withdraw-preview`, { params: { factory_id: 'huakang-c' } })).data
  },
  async withdraw(id: string, previewToken: string, reason: string) {
    return (await http.post<PurchaseImport>(`/fabric-warehouse/procurement/imports/${encodeURIComponent(id)}/withdraw`, { factory_id: 'huakang-c', preview_token: previewToken, reason, confirmed: true })).data
  },
  async reviewChanges(id: string, expectedRevision: number) {
    return (await http.post(`/fabric-warehouse/procurement/lines/${encodeURIComponent(id)}/review-changes`, { factory_id: 'huakang-c', expected_revision: expectedRevision })).data
  },
  async resolveChase(id: string, payload: { request_id: string; expected_source_revision: number; expected_receipt_count: number; expected_resolution_revision: number; starting_quantity: string; evidence: string; confirmed_start: boolean }) {
    return (await http.post(`/fabric-warehouse/procurement/lines/${encodeURIComponent(id)}/resolve-chase`, { factory_id: 'huakang-c', ...payload })).data
  },
}
