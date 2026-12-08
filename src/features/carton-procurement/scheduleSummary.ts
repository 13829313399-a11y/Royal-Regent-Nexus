import type { CartonImportPreviewRow } from '@/api/cartonProcurement'
import { http } from '@/lib/http'
import type { ScheduleWorkView } from './scheduleWorkViews'

export interface SchedulePoint {
  batch_id: string
  source_sheet: string
  source_row: number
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
  queue: Exclude<ScheduleWorkView, 'ALL'>
  label: string
  changes: Array<{ field: string; before: string | null; after: string | null }>
  can_order: boolean
  can_review: boolean
  previous_source?: SchedulePoint | null
  orders: Array<{ order_no: string; status: string }>
}

interface ScheduleSummaryPage {
  items: ScheduleSummaryRow[]
  counts: Record<ScheduleWorkView, number>
  customers: Array<{ code: string; name: string }>
  version: string
}
export const schedulePointKey = (row: ScheduleSummaryRow) =>
  JSON.stringify([row.batch_id, row.source_sheet, row.source_row])

export function schedulePoint(row: ScheduleSummaryRow): SchedulePoint | null {
  return row.source_sheet && row.source_row != null
    ? { batch_id: row.batch_id, source_sheet: row.source_sheet, source_row: row.source_row }
    : null
}

export async function readScheduleSummary(params: {
  factory_id: string; customer_code: string; search: string; queue: ScheduleWorkView;
  offset: number; limit: number; expected_version: string
}, signal: AbortSignal) {
  return (await http.get<ScheduleSummaryPage>('/carton-procurement/schedule-summary', { params, signal })).data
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
