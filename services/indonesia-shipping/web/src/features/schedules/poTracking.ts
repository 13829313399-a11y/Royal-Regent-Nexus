export interface TrackingSelection {
  orderNo: string
  code: string
  source?: string
}
export interface TrackingRecord {
  shipment_item_id: number
  shipment_id: number
  outbound_id?: number
  container_no?: string
  status: string
  ship_date?: string
  load_date?: string
  out_date?: string
  qty: number | null
  unit?: string
  regular_qty: number | null
  spare_qty: number | null
  counted: boolean
  issues: string[]
}
export interface TrackingMaterial {
  po_item_id: number
  po_id: number
  po_no: string
  source_po_no?: string
  material_id?: number
  material_name?: string
  spec?: string
  supplier?: string
  unit?: string
  linked_order_nos?: string
  purchase_qty: number | null
  received_qty: number | null
  received_spare_qty: number | null
  outbound_qty: number | null
  shipped_qty: number | null
  shipped_spare_qty: number | null
  pending_qty: number | null
  pending_spare_qty: number | null
  remaining_qty: number | null
  status: string
  issues: string[]
  records: TrackingRecord[]
  reference_totals?: {
    purchase_qty: number | null
    received_qty: number
    received_spare_qty: number
    outbound_qty: number
  } | null
}
export interface PoTracking {
  schedule_id: number
  customer: string
  order_no: string
  code: string
  source: string
  product_name?: string
  eta?: string
  as_of: string
  materials: TrackingMaterial[]
  material_count: number
  purchase_order_count: number
  completed_count: number
  review_count: number
  outstanding_count: number
}

export const trackingQuantity = (value: number | null | undefined) =>
  value == null ? '—' : Number(value).toLocaleString('zh-CN', { maximumFractionDigits: 4 })
const unitNames: Record<string, string> = {
  KGM: '千克',
  KG: '千克',
  TNE: '吨',
  PCE: '个',
  PCS: '个',
  SET: '套',
  ROL: '卷',
  ROLL: '卷',
  MTR: '米',
}
export const unitName = (unit?: string) => unitNames[(unit || '').trim().toUpperCase()] || unit || '—'

const statuses = {
  complete: { label: '已走齐', tone: 'emerald' },
  partial: { label: '部分走货', tone: 'blue' },
  unshipped: { label: '未走货', tone: 'slate' },
  review: { label: '待核对 / 分配', tone: 'amber' },
  draft: { label: '草稿', tone: 'slate' },
  loaded: { label: '已装箱', tone: 'teal' },
  shipped: { label: '已出运', tone: 'blue' },
  arrived: { label: '已到港', tone: 'emerald' },
} as const

export function trackingStatus(value: string) {
  return (
    statuses[value as keyof typeof statuses] ?? {
      label: value || '状态未知',
      tone: 'slate' as const,
    }
  )
}

export function recordExplanation(record: TrackingRecord) {
  if (record.status === 'draft') return '草稿，未计入已走货及待出运'
  if (!record.counted) return record.issues.join('；') || '归属尚未确认，未计入'
  return record.status === 'loaded' ? '计入待出运' : '计入已走货'
}

// A purchase line may cover multiple orders. Its totals are only references until allocated.
export function trackingQuantities(item: TrackingMaterial) {
  const totals = item.reference_totals
  return [
    { quantity: item.purchase_qty, reference: totals?.purchase_qty },
    {
      quantity: item.received_qty,
      spare: item.received_spare_qty,
      reference: totals?.received_qty,
      referenceSpare: totals?.received_spare_qty,
    },
    { quantity: item.shipped_qty, spare: item.shipped_spare_qty },
    { quantity: item.pending_qty, spare: item.pending_spare_qty },
    { quantity: item.remaining_qty },
  ]
}
