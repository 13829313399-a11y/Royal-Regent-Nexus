import type { CartonImportPreviewRow } from '@/api/cartonProcurement'
import { http } from '@/lib/http'
import type { ScheduleSummaryQueue } from './scheduleWorkViews'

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
  order_type: 'ALL' | 'FORMAL' | 'ADDITION' | 'REVISION' | 'MISSING'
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
  can_order: boolean
  batch_orderable?: boolean
  same_item_batch_count?: number
  has_inner_box?: boolean | null
  can_review: boolean
  supplier_send_candidate?: boolean
  manual_ordered?: boolean
  review_fingerprint?: string
  previous_source?: SchedulePoint | null
  field_capability?: Record<string, string>
  field_notes?: Record<string, string>
  folded_old_batches?: number
  orders: Array<{ order_no: string; status: string }>
}

interface ScheduleSummaryPage {
  items: ScheduleSummaryRow[]
  counts: Record<ScheduleSummaryQueue, number>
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
    params: { ...params, ...summaryFilterParams(filters) }, signal,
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
