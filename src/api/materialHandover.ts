import axios from 'axios'
import { http } from '@/lib/http'
import type { WarehouseOperationsWorkspace } from './warehouseOperations'
import type { MasterRecord } from './fabricMaster'
import type { PurchasePriceReference, ReceiptPriceDefault } from './fabricProcurement'
import type { ReceiptCounts, ReceiptPackaging, ReceiptPackagingInput } from './fabricReceiving'

export const HANDOVER_FACTORY = 'huakang-c' as const
export interface HandoverLine {
  id: string; source_line: string; item_code: string; item_name: string; specification: string; color: string
  quantity: string; unit: string; material_category: '' | 'FABRIC' | 'ACCESSORY' | 'THREAD'; lot: string; roll_no: string
  roll_quantities: string; contract_no: string; production_no: string; product_no: string; note: string
  purchase_detail_id?: string; purchase_order_no?: string; ordered_quantity?: string; plan_no?: string
  unit_price?: string; price_unit?: string; currency?: '' | 'CNY' | 'HKD' | 'USD' | 'EUR'; price_note?: string
}
export interface HandoverData {
  kind: 'DELIVERY' | 'ISSUE'; source_no: string; document_date: string | null; counterparty: string
  contract_no: string; production_no: string; product_no: string; note: string; lines: HandoverLine[]
  supplier_id?: string
  purchase_order_no?: string
}
export interface HandoverDocument {
  posted_receipt_ids?: string[]
  void_reason?: string
  id: string; factory_id: string; issuer_id: string | null; status: 'DRAFT' | 'CONFIRMED' | 'VOID'; revision: number
  code_version: number; code: string; data: HandoverData; warnings: string[]; evidence: Record<string, unknown>
  engine: string; raw_text: string; file_name: string; source_sha256: string; confirmed_at: string; created_at: string
  progress: Record<string, { processed: string; remaining: string }>; processing_status: 'PENDING' | 'PARTIAL' | 'COMPLETE'
  movements: {
    operation_id?: string; line_id: string; quantity: string; business_date: string; reversed: boolean; manual_reference?: string
    receipt_id?: string; receipt_actor_name?: string; receipt_occurred_at?: string
  }[]
  receipt_observations?: HandoverReceiptObservation[]
  receipt_rejection?: HandoverRejectionSummary
  prior_receipts?: Record<string, { items: HandoverPriorReceipt[]; review_token: string }>
  revoked_receipt_links?: { link_id: string; line_id: string; reference: string; quantity: string; business_date: string
    revoked_at: string; revoked_by: string; reason: string }[]
}
export interface HandoverPriorReceipt {
  id: string
  reference: string
  date: string
  quantity: string
  production_no: string
  contract_no: string
  order_no: string
  parts: { lot: string; roll_no: string; location: string }[]
  exact_reference: boolean
  blocks_posting: boolean
  can_link: boolean
  reason: string
}
export interface HandoverReceiptLink {
  factory_id: 'huakang-c'
  request_id: string
  expected_revision: number
  line_id: string
  receipt_id: string
}
export interface HandoverReceiptUnlink {
  factory_id: 'huakang-c'
  request_id: string
  expected_revision: number
  expected_processed: string
  link_id: string
  reason: string
}
export type HandoverRejectionStatus = 'PENDING_REDELIVERY' | 'RESOLVED'
export interface HandoverRejectionSummary {
  rejected_quantity: string
  unit: string
  status: HandoverRejectionStatus | null
}
export interface HandoverRejectionFollowup {
  factory_id: 'huakang-c'
  request_id: string
  expected_revision: number
  observation_request_id: string
  line_id: string
  status: HandoverRejectionStatus
  reason: string
}
export interface HandoverReceiptObservation {
  request_id: string
  business_date: string
  actor_name: string
  lines: {
    line_id: string
    item_name: string
    item_code: string
    unit: string
    packaging?: ReceiptPackaging
    delivered_quantity?: string
    shortage_quantity?: string
    full_rejection?: {
      rejected_quantity: string
      followup: { status: HandoverRejectionStatus; reason: string; actor_name: string; recorded_at: string } | null
    }
    parts: (ReceiptCounts & {
      accepted_quantity: string
      lot: string
      roll_no: string
      location?: string
      operation_id?: string
    })[]
  }[]
}
export interface HandoverSummary {
  id: string; status: HandoverDocument['status']; revision: number; data: Omit<HandoverData, 'lines'>; line_count: number; created_at: string
  processing_status?: HandoverDocument['processing_status']
  receipt_rejection?: HandoverRejectionSummary
}
export interface HandoverListFilters { search: string; status: 'ALL' | HandoverDocument['status']; kind: 'ALL' | HandoverData['kind']; supplier_id: string }
export interface PendingDelivery extends HandoverSummary { pending_line_count: number; processing_status: 'PENDING' | 'PARTIAL'; first_item_name: string }
export interface PendingDeliveries { total: number; items: PendingDelivery[]; limit: number; offset: number; stock_totals: { unit: string; quantity: string }[] }
export interface HandoverIssuer { id: string; name: string; kind: 'SUPPLIER' | 'REQUESTOR'; active: number; revision: number; expires_at: string; created_at: string; token?: string; supplier_id?: string; supplier_code?: string; replayed?: boolean }
export interface HandoverWorkspace { factory_id: string; inventory: WarehouseOperationsWorkspace; can_operate: boolean; can_manage: boolean; can_read_purchase?: boolean; materials: { id: string; code: string; name: string }[]; suppliers?: MasterRecord[] }
export interface HandoverReceiptPrice {
  source: 'PRIOR' | 'PURCHASE' | 'DELIVERY' | 'MANUAL'
  unit_price: string
  currency: 'CNY'
  price_unit: string
}
export interface HandoverPurchaseSource {
  quota_occupied_quantity?: string
  price_options?: HandoverReceiptPrice[]
  source_type?: 'PURCHASE' | 'LOCAL' | 'CUSTOMER'
  customer_name?: string
  id: string; revision: number; receipt_count: number; remaining: string | null; received: string
  order_no: string; production_no: string; plan_no: string; contract_no: string; supplier: string
  item_code: string; item_name: string; unit: string; can_receive: boolean; suggested: boolean
  primary_match?: boolean; ordered_quantity?: string | null; ordered_quantity_matches?: boolean
  purchase_price?: PurchasePriceReference | null
  receipt_price_default?: ReceiptPriceDefault | null
}
export type HandoverPurchaseMatchStatus = 'MATCHED' | 'NO_REFERENCE' | 'NOT_FOUND' | 'CONFLICT'
export interface HandoverPurchaseSources {
  delivery_prices?: Record<string, HandoverReceiptPrice[]>
  document_revision: number; lines: Record<string, HandoverPurchaseSource[]>
  match_status?: Record<string, HandoverPurchaseMatchStatus>
}
export interface HandoverPurchaseReview {
  expected_revision: number
  operation_ids: string[]
  quantity: string
  unit: string
  reference: string
  reason: string
  locations: string[]
  sources: HandoverPurchaseSource[]
  match_status: HandoverPurchaseMatchStatus
}
export interface HandoverPurchaseLink {
  factory_id: 'huakang-c'
  request_id: string
  expected_revision: number
  operation_ids: string[]
  purchase_source_id: string
  expected_source_revision: number
  expected_receipt_count: number
  difference_reason: string
}
export interface HandoverPosting {
  factory_id: 'huakang-c'
  request_id: string
  expected_revision: number
  expected_inventory_revision: number
  code_version: number
  business_date: string
  issue_destination?: 'INDONESIA'
  receipt_packaging?: Record<string, ReceiptPackagingInput>
  delivery_quantities?: Record<string, string>
  manual_receipt_reviews?: Record<string, string>
  lines: {
    line_id: string
    quantity: string
    batch_id: string
    location_id: string
    lot: string
    roll_no: string
    purchase_source_id?: string
    expected_source_revision?: number
    expected_receipt_count?: number
    roll_no_is_blank?: boolean
    difference_reason?: string
    procurement_pending_reason?: string
    receipt_price?: HandoverReceiptPrice
    receipt_counts?: ReceiptCounts
    customer_name?: string
    issue_roll_mode?: 'WHOLE' | 'CUT'
  }[]
}
export interface HandoverSave { request_id: string; expected_revision: number; data: HandoverData }
export interface HandoverAction { request_id: string; expected_revision: number; acknowledge_warnings: boolean; reason: string; data?: HandoverData }
export interface HandoverMonthlyRow { document_id: string; line_id: string; source_no: string; document_date: string; supplier_id: string; supplier_name: string; item_code: string; item_name: string; unit: string; declared: string; prior_received: string; month_received: string; month_reversed: string; month_net_received: string; cumulative_received: string; outstanding: string; unit_price: string; price_unit: string; currency: string; price_note: string; notes: string[] }
export interface HandoverMonthly { month: string; basis: string; version: string; closed: false; amounts_calculated: false; live: true; details: HandoverMonthlyRow[]; summary: { supplier_id: string; supplier_name: string; item_code: string; item_name: string; unit: string; month_received: string; month_reversed: string; month_net_received: string; outstanding: string; document_count: number }[]; totals: { unit: string; month_received: string; month_reversed: string; month_net_received: string }[]; unlinked_receipts: { id: string; source_no: string; date: string; counterparty: string; item_code: string; quantity: string; unit: string; reason: string }[] }
export interface HandoverLinkInput { request_id: string; name: string; kind: HandoverIssuer['kind']; supplier_id: string; valid_days: number }
export interface HandoverLinkAction { request_id: string; expected_revision: number; valid_days?: number; supplier_id?: string }

export function handoverApi(key = '') {
  const external = Boolean(key)
  const client = external ? axios.create({ baseURL: '/api/material-handover/external', withCredentials: false, headers: { 'X-Handover-Key': key }, timeout: 240_000 }) : http
  const base = external ? '' : '/material-handover'
  const config = external ? {} : { params: { factory_id: HANDOVER_FACTORY } }
  return {
    async context() { return (await client.get<HandoverIssuer>(base + '/context')).data },
    async workspace() { return (await http.get<HandoverWorkspace>('/material-handover/workspace', config)).data },
    async deliveryQueue() {
      return (await http.get<Pick<PendingDeliveries, 'stock_totals' | 'total'> & {
        items: (Pick<PendingDelivery, 'id' | 'pending_line_count' | 'processing_status' | 'first_item_name' | 'receipt_rejection'> & {
          data: Pick<HandoverData, 'source_no' | 'counterparty' | 'document_date'>
        })[]
      }>('/material-handover/pending-deliveries', { params: { factory_id: HANDOVER_FACTORY, include_queue: true } })).data
    },
    async pendingDeliveries(offset = 0, limit = 50) { return (await http.get<PendingDeliveries>('/material-handover/pending-deliveries', { params: { factory_id: HANDOVER_FACTORY, offset, limit } })).data },
    async list(offset = 0, filters?: HandoverListFilters) { return (await client.get<{ items: HandoverSummary[]; total: number; limit: number; offset: number }>(base + '/documents', { ...config, params: { search: filters?.search, status: filters?.status, kind: filters?.kind, ...(external ? {} : { factory_id: HANDOVER_FACTORY, supplier_id: filters?.supplier_id }), limit: 50, offset } })).data },
    async detail(id: string) { return (await client.get<HandoverDocument>(base + '/documents/' + encodeURIComponent(id), config)).data },
    async purchaseSources(id: string) { return (await http.get<HandoverPurchaseSources>('/material-handover/documents/' + encodeURIComponent(id) + '/purchase-sources', config)).data },
    async upload(file: File, requestId: string) {
      const body = new FormData(); body.append('file', file); body.append('request_id', requestId)
      if (!external) body.append('factory_id', HANDOVER_FACTORY)
      return (await client.post<HandoverDocument>(base + '/documents/upload', body, { headers: { 'Content-Type': 'multipart/form-data' }, timeout: 240_000 })).data
    },
    async save(id: string, body: HandoverSave) { return (await client.put<HandoverDocument>(base + '/documents/' + encodeURIComponent(id), body, config)).data },
    async action(id: string, action: 'confirm' | 'void', body: HandoverAction) { return (await client.post<HandoverDocument>(base + '/documents/' + encodeURIComponent(id) + (external ? '/' : '/actions/') + action, body, config)).data },
    async file(id: string, kind: 'source' | 'qr') { return (await client.get<Blob>(base + '/documents/' + encodeURIComponent(id) + '/' + kind, { ...config, responseType: 'blob' })).data },
    async printFile(id: string, expected_revision: number, corner: 'left' | 'right') { return (await client.get<Blob>(base + '/documents/' + encodeURIComponent(id) + '/print', { ...config, params: { ...(external ? {} : { factory_id: HANDOVER_FACTORY }), expected_revision, corner }, responseType: 'blob', timeout: 240_000 })).data },
    async scan(code: string) { return (await http.post<HandoverDocument>('/material-handover/scan', { factory_id: HANDOVER_FACTORY, code })).data },
    async post(id: string, body: HandoverPosting) { return (await http.post<HandoverDocument>('/material-handover/documents/' + encodeURIComponent(id) + '/post', body)).data },
    async recordRejectionFollowup(id: string, body: HandoverRejectionFollowup) { return (await http.post<HandoverDocument>('/material-handover/documents/' + encodeURIComponent(id) + '/rejection-followup', body)).data },
    async linkReceipt(id: string, body: HandoverReceiptLink) { return (await http.post<HandoverDocument>('/material-handover/documents/' + encodeURIComponent(id) + '/link-receipt', body)).data },
    async unlinkReceipt(id: string, body: HandoverReceiptUnlink) { return (await http.post<HandoverDocument>('/material-handover/documents/' + encodeURIComponent(id) + '/unlink-receipt', body)).data },
    async purchaseReview(id: string) { return (await http.get<HandoverPurchaseReview>('/material-handover/receipts/' + encodeURIComponent(id) + '/purchase-review', { params: { factory_id: HANDOVER_FACTORY } })).data },
    async previewPurchaseLink(id: string, body: HandoverPurchaseLink) {
      return (await http.post<{ needs_review: boolean; changes: string[] }>(
        '/material-handover/receipts/' + encodeURIComponent(id) + '/purchase-link/preview', body)).data
    },
    async linkPurchase(id: string, body: HandoverPurchaseLink) { return (await http.post<{ purchase_order_no: string }>('/material-handover/receipts/' + encodeURIComponent(id) + '/purchase-link', body)).data },
    async issuers() { return (await http.get<HandoverIssuer[]>('/material-handover/issuers', config)).data },
    async createIssuer(body: HandoverLinkInput) { return (await http.post<HandoverIssuer>('/material-handover/issuers', { factory_id: HANDOVER_FACTORY, ...body })).data },
    async linkAction(id: string, action: 'renew' | 'bind' | 'revoke', body: HandoverLinkAction) { return (await http.post<HandoverIssuer>('/material-handover/issuers/' + id + '/' + action, { factory_id: HANDOVER_FACTORY, ...body })).data },
    async monthly(month: string, supplier_id = '') { return (await client.get<HandoverMonthly>(base + '/monthly', { ...config, params: { ...(external ? {} : { factory_id: HANDOVER_FACTORY }), month, supplier_id } })).data },
    async exportMonthly(month: string, supplier_id = '') { return (await client.get<Blob>(base + '/monthly/export', { responseType: 'blob', params: { ...(external ? {} : { factory_id: HANDOVER_FACTORY }), month, supplier_id } })).data },
  }
}
