import type { CartonImportPreviewRow, CartonScheduleDecision, CartonScheduleOrder } from '@/api/cartonProcurement'
import type { ScheduleComparison } from '@/api/cartonSpecialRequests'
import { http } from '@/lib/http'
export type ScheduleSummaryQueue = 'ATTENTION' | 'FUTURE' | 'ORDERED' | 'ALL'

export interface SchedulePoint {
  batch_id: string
  source_sheet: string
  source_row: number
}

export interface ScheduleSourcePoint extends SchedulePoint {
  folded?: { count: number; version: string }
}

export interface ScheduleSummaryFilters {
  order_status: 'ALL' | 'UNPLACED' | 'REVIEW' | 'ORDERED'
  change_type: 'ALL' | 'NEW' | 'MODIFIED' | 'CANCELLED' | 'PROBLEM'
  order_type: 'ALL' | 'FORMAL' | 'ADDITION' | 'REVISION' | 'SUPPLEMENT' | 'RESTORED' | 'MISSING'
  schedule_section: 'ALL' | 'PENDING' | 'SHIPPED' | 'CANCELLED'
  date_field: 'CUSTOMER_DUE' | 'INSPECTION'
  date_from: string
  date_to: string
  sort: 'PRIORITY' | 'DUE_ASC' | 'DUE_DESC'
}

export const defaultScheduleSummaryFilters: ScheduleSummaryFilters = {
  order_status: 'ALL', change_type: 'ALL', order_type: 'ALL', schedule_section: 'ALL',
  date_field: 'CUSTOMER_DUE', date_from: '', date_to: '', sort: 'PRIORITY',
}

function summaryFilterParams(filters?: ScheduleSummaryFilters) {
  if (!filters) return
  const { date_from, date_to, ...rest } = filters
  return { ...rest, date_from: date_from || undefined, date_to: date_to || undefined }
}

export interface ScheduleMotherHint {
  contract_no: string
  order_no: string
  initial_product_quantity?: string | null
  product_order_quantity?: string | null
  stock: Array<{ packaging_type: string; unit: string; inbound: string; outbound: string; opening?: string; balance: string }>
}

export type ScheduleCandidateOrder = Pick<CartonScheduleOrder, 'id' | 'customer_code' | 'order_no' |
  'contract_no' | 'item_no' | 'customer_po' | 'product_order_quantity' | 'customer_due_date'>

export interface ScheduleSummaryRow extends Omit<SchedulePoint, 'source_sheet' | 'source_row'> {
  factory_id: string
  source_sheet: string | null
  source_row: number | null
  filename: string
  customer_code: string
  customer_name: string
  contract_no: string | null
  item_no: string | null
  product_name: string | null
  source_reference: string | null
  customer_po: string | null
  order_type?: string | null
  quantity: number | null
  carton_rule: string | null
  customer_due_date: string | null
  queue: Exclude<ScheduleSummaryQueue, 'ALL'>
  label: string
  note?: string | null
  paused?: boolean
  mother_hint?: ScheduleMotherHint | null
  date_lost?: boolean
  changes: Array<{ field: string; before: string | null; after: string | null }>
  order_differences?: ScheduleComparison['groups'][number]['fields']
  after_order_change?: boolean
  can_order: boolean
  batch_orderable?: boolean
  same_item_batch_count?: number
  has_inner_box?: boolean | null
  can_review: boolean
  supplier_send_candidate?: boolean
  manual_ordered?: boolean
  schedule_identity?: string | null
  inspection_window?: string | null
  distinct?: { token: string; rows: Array<{ source_reference: string; customer_po: string; quantity: number
    carton_rule: string; customer_due_date: string; source_row: number; source_sheet: string }> } | null
  correction?: { request_id?: string; changes?: Record<string, string | number>; reason?: string;
    can_withdraw?: boolean; can_review?: boolean } | null
  review_decision?: CartonScheduleDecision | null
  manual_mark_action?: 'CORRECT' | 'REVOKE' | null
  candidate_orders?: ScheduleCandidateOrder[] | null
  review_fingerprint?: string
  previous_source?: SchedulePoint | null
  field_capability?: Record<string, string>
  field_notes?: Record<string, string>
  folded_old_batches?: number
  orders: Array<{ order_no: string; status: string }>
}

interface ScheduleSummaryPage {
  live_revision?: string
  items: ScheduleSummaryRow[]
  counts: Record<ScheduleSummaryQueue, number>
  data_issue_count?: number
  customers: Array<{ code: string; name: string }>
  version: string
}
export const schedulePointKey = (row: Pick<ScheduleSummaryRow, 'batch_id' | 'source_sheet' | 'source_row'>) =>
  JSON.stringify([row.batch_id, row.source_sheet, row.source_row])

export function schedulePoint(row: ScheduleSummaryRow): SchedulePoint | null {
  return row.source_sheet && row.source_row != null
    ? { batch_id: row.batch_id, source_sheet: row.source_sheet, source_row: row.source_row }
    : null
}

export async function readScheduleSummary(params: {
  factory_id: string; customer_code: string; search: string; queue: ScheduleSummaryQueue;
  offset: number; limit: number; expected_version: string
}, signal: AbortSignal, filters?: ScheduleSummaryFilters) {
  return (await http.get<ScheduleSummaryPage>('/carton-procurement/schedule-summary', {
    params: { ...params, watch_updates: true, ...summaryFilterParams(filters) }, signal,
  })).data
}

export interface FoldedScheduleMember extends SchedulePoint {
  filename: string
  created_at: string
}

export async function readFoldedScheduleMembers(factoryId: string, point: SchedulePoint, version: string, signal: AbortSignal) {
  return (await http.get<FoldedScheduleMember[]>('/carton-procurement/schedule-summary/folded-members', {
    params: { factory_id: factoryId, ...point, expected_version: version }, signal,
  })).data
}

export async function downloadSyncedSchedule(factoryId: string, batchId: string, signal: AbortSignal) {
  const response = await http.get<Blob>('/carton-procurement/schedule-summary/received', {
    params: { factory_id: factoryId, batch_id: batchId }, responseType: 'blob', signal,
  })
  if (!signal.aborted) saveScheduleWorkbook(response.data, String(response.headers['content-disposition'] || ''), '同步排期.xlsx')
}

export async function downloadScheduleSummary(factoryId: string, signal: AbortSignal) {
  const response = await http.get<Blob>('/carton-procurement/schedule-summary/export', {
    params: { factory_id: factoryId }, responseType: 'blob', signal,
  })
  if (signal.aborted) return
  saveScheduleWorkbook(response.data, String(response.headers['content-disposition'] || ''), '全厂最新有效排期.xlsx')
}

function saveScheduleWorkbook(content: Blob, header: string, fallback: string) {
  const encoded = /filename\*=UTF-8''([^;]+)/i.exec(header)?.[1]
  const filename = encoded ? decodeURIComponent(encoded) : fallback
  const url = URL.createObjectURL(content)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.append(link)
  link.click()
  link.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

export interface ScheduleSummaryGroupRow extends SchedulePoint {
  contract_no: string
  customer_po: string | null
  source_reference: string | null
  order_type: string | null
  quantity: number
  carton_rule: string
  inspection_window: string | null
  customer_due_date: string
  inside_filters: boolean
}

export async function readScheduleSummaryGroup(params: {
  factory_id: string; customer_code: string; item_no: string; has_inner_box: boolean
  search: string; queue: ScheduleSummaryQueue; expected_version: string
}, filters: ScheduleSummaryFilters, signal: AbortSignal) {
  return (await http.get<{ rows: ScheduleSummaryGroupRow[]; excluded: Record<string, number>; version: string }>(
    '/carton-procurement/schedule-summary/item-group', { params: { ...params, ...summaryFilterParams(filters) }, signal },
  )).data
}

export async function readScheduleSource(factory_id: string, point: SchedulePoint) {
  return (await http.get<{ row: CartonImportPreviewRow; filename: string }>('/carton-procurement/schedule-summary/source', {
    params: { factory_id, ...point },
  })).data
}

export async function readScheduleSources(factory_id: string, points: SchedulePoint[], signal?: AbortSignal) {
  return (await http.post<Array<{ row: CartonImportPreviewRow; filename: string }>>(
    '/carton-procurement/schedule-summary/sources', points, { params: { factory_id }, signal },
  )).data
}

export type ScheduleSummaryLocationStatus = 'CURRENT' | 'SUPERSEDED' | 'FOLDED'

export interface ScheduleSummaryLocation {
  status: ScheduleSummaryLocationStatus
  factory_id: string
  target: SchedulePoint
  requested: SchedulePoint
  filename: string
  queue: Exclude<ScheduleSummaryQueue, 'ALL'>
  page: number
  offset: number
  version: string
}

export type ScheduleSummaryLocationResult =
  | { status: ScheduleSummaryLocationStatus; location: ScheduleSummaryLocation }
  | { status: 'WITHDRAWN' | 'UNBOUND' | 'AMBIGUOUS' | 'NO_CURRENT' | 'SOURCE_ONLY' | 'NOT_WEEKLY' | 'MISSING'; location?: never }

export const scheduleLocationMessages: Record<ScheduleSummaryLocationResult['status'], string> = {
  CURRENT: '这条原表行仍在当前汇总。',
  SUPERSEDED: '这条原表行已被有效新版覆盖。可核对新版坐标后打开。',
  FOLDED: '这条原表行已折叠在汇总代表行中。原始行仍在本批留存。',
  WITHDRAWN: '这份批次已撤销，只能查看原批证据。',
  UNBOUND: '这条原表行未绑定本厂客户，无法定位当前排期。',
  AMBIGUOUS: '原表坐标或业务身份存在多条匹配，无法确认唯一当前行。',
  NO_CURRENT: '这条原表行没有可定位的当前汇总记录。',
  SOURCE_ONLY: '这条记录仅供原表核对，可在当前原行或导出的「原表核对」页查看。',
  NOT_WEEKLY: '这份查货提醒留在历史批次，可查看原始提醒。',
  MISSING: '这条来源坐标在原批次的解析记录中找不到。',
}

export async function readScheduleSummaryLocation(factoryId: string, point: SchedulePoint, signal?: AbortSignal) {
  return (await http.get<ScheduleSummaryLocationResult>('/carton-procurement/schedule-summary/location', {
    params: { factory_id: factoryId, ...point }, signal,
  })).data
}
