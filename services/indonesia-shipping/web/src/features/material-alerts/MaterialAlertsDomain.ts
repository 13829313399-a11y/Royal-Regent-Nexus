export interface TrackingAdjustment {
  required_delta?: number | null
  ordered_qty?: number | null
  received_qty?: number | null
  outbound_qty?: number | null
  manual_qty?: number | null
  ordered_base?: number | null
  received_base?: number | null
  outbound_base?: number | null
  manual_base?: number | null
  status?: string | null
  note: string
  updated_at: string
  updated_by: string
}
export type TrackingQuantities = Record<keyof typeof trackingQuantityLabels, number> & { status?: string }
export interface AdjustmentHistoryEntry {
  id: number
  occurred_at: string
  username: string
  action: string
  details: {
    after: TrackingAdjustment
    previous?: TrackingQuantities
    current?: TrackingQuantities
    source?: TrackingQuantities
  }
}
export interface TrackingOrder {
  key: string
  order_no: string
  product_code: string
  customer: string
  schedule_label: string
  manual_qty: number
  accepted_date: string
  required_qty: number
  ordered_qty: number
  received_qty: number
  outbound_qty: number
  status: string
  source_required_qty: number
  source_ordered_qty: number
  source_received_qty: number
  source_outbound_qty: number
  source_manual_qty: number
  estimated_date?: string
  supplier_reply_date?: string
  reply_delay_days?: number
  adjustment_version: number
  adjustment?: TrackingAdjustment | null
}
export interface AlertItem {
  key: string
  product_code: string
  material_id: number
  item_no?: string
  material_name?: string
  category?: string
  lead_category?: string
  supplier?: string
  order_count: number
  order_nos: string[]
  order_details?: TrackingOrder[]
  has_adjustments?: boolean
  source_required_qty?: number
  source_ordered_qty?: number
  source_received_qty?: number
  source_outbound_qty?: number
  accepted_date: string
  due_date?: string
  lead_days?: number
  required_qty: number
  ordered_qty: number
  available_qty: number
  in_transit_qty: number
  received_qty: number
  outbound_qty: number
  purchase_shortage_qty: number
  receipt_shortage_qty: number
  outbound_shortage_qty: number
  shortage_qty: number
  manual_completed?: boolean
  workflow_status: string
  days_remaining?: number
  risk_label?: string
  tracking_type: 'purchase' | 'plastic' | 'vinyl'
  detail?: string
  capacity_per_day?: number
  status: 'critical' | 'warning' | 'normal' | 'covered' | 'unconfigured'
}
export interface AlertResponse {
  latest_revision_id?: number
  revision_id?: number
  schedule_id?: number
  schedule_label?: string
  schedule_upload_date?: string
  order_count?: number
  items: AlertItem[]
}
export interface TrackingRevision {
  id: number
  week_label?: string
  upload_date?: string
  captured_at?: string
}
export interface LeadProfile {
  id?: number
  product_code: string
  product_name?: string
  category: string
  component_name?: string
  lead_days: number
  capacity_per_day?: number
  source_name?: string
  active?: boolean
  updated_at?: string
}
export interface ProfileMatrixRow {
  product_code: string
  product_name: string
  active: boolean
  source_name?: string
  updated_at?: string
  categories: Record<string, LeadProfile[]>
}
export const trackingQuantityLabels = {
  required_qty: '需求',
  ordered_qty: '采购/排产',
  received_qty: '入库',
  outbound_qty: '出库',
  manual_qty: '送完确认',
} as const
export const numberFmt = new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 2 })
export const PROFILE_CATEGORIES = [
  '五金',
  '吸塑',
  '彩盒',
  '电子',
  '电池',
  '搪胶',
  '喷油',
  '塑胶',
  '平卡',
  '其他外购',
]
export const statusMeta: Record<AlertItem['status'], { text: string; color: string }> = {
  critical: { text: '超急/逾期', color: 'red' },
  warning: { text: '7天内到期', color: 'orange' },
  normal: { text: '待追踪', color: 'blue' },
  covered: { text: '已完成', color: 'green' },
  unconfigured: { text: '周期未配置', color: 'default' },
}
