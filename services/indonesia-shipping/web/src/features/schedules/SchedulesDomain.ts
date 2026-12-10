import dayjs from 'dayjs'
import { scheduleLineKey } from '../../utils/scheduleLineStatus'

export interface ScheduleSummary {
  id: number
  customer?: string
  week_label?: string
  upload_date?: string
  row_count?: number
}
export interface ScheduleDetail {
  id: number
  customer?: string
  week_label?: string
  upload_date?: string
  raw_rows?: string
  diff_from_prev?: string
  created_at?: string
}
export interface SchedRow {
  source?: string // KIK / RRM ...
  customer?: string
  country?: string
  endCustomer?: string
  code?: string
  productName?: string
  orderNo?: string // 订单 PO
  customerPO?: string
  orderDate?: string // 接单期
  qty?: number
  cartons?: number // 总箱数
  unitPrice?: number // 单价 USD
  eta?: string // PO 走货期
  inspDate?: string // 验货期
  [k: string]: any
}
export interface Diff {
  added?: SchedRow[]
  removed?: SchedRow[]
  changed?: { from?: SchedRow; to?: SchedRow }[]
}
export interface ScheduleUploadDraft {
  session: number
  request: number
  open: boolean
  phase: 'idle' | 'parsing' | 'ready' | 'uploading'
  rows: SchedRow[]
  customer: string
  weekLabel: string
}
export const FX_PER_USD: Record<string, number> = {
  '¥': 7.1,
  CNY: 7.1,
  RMB: 7.1,
  人民币: 7.1,
  HK$: 7.8,
  HKD: 7.8,
  港币: 7.8,
  US$: 1,
  USD: 1,
  $: 1,
  美元: 1,
  美金: 1,
  '€': 0.92,
  EUR: 0.92,
}
export function schedKeyOf(r: SchedRow): string {
  return scheduleLineKey(r)
}
export function placedKeyOf(r: SchedRow): string {
  return scheduleLineKey(r)
}
export function significantChangedDiff(from: SchedRow, to: SchedRow): Record<string, { from: any; to: any }> {
  const d: Record<string, { from: any; to: any }> = {}
  if ((Number(from.qty) || 0) !== (Number(to.qty) || 0)) d.qty = { from: from.qty ?? 0, to: to.qty ?? 0 }
  if (String(from.eta ?? '') !== String(to.eta ?? '')) d.eta = { from: from.eta ?? '', to: to.eta ?? '' }
  if (String(from.productName ?? '') !== String(to.productName ?? ''))
    d.productName = { from: from.productName ?? '', to: to.productName ?? '' }
  if ((Number(from.unitPrice) || 0) !== (Number(to.unitPrice) || 0))
    d.unitPrice = { from: from.unitPrice ?? 0, to: to.unitPrice ?? 0 }
  return d
}
export function safeParse<T>(s: string | undefined | null): T | null {
  if (!s) return null
  try {
    return JSON.parse(s) as T
  } catch {
    return null
  }
}
export function suggestWeekLabel(): string {
  const d = dayjs()
  // Approx ISO week
  const start = d.startOf('year')
  const week = Math.ceil((d.diff(start, 'day') + start.day() + 1) / 7)
  return `${d.year()}-W${String(week).padStart(2, '0')}`
}
