export interface FilterableTrackingMaterial {
  product_code: string
  item_no?: string
  material_name?: string
  category?: string
  lead_category?: string
  supplier?: string
  order_nos: string[]
  order_details?: { order_no: string }[]
  status: string
  tracking_type: string
  workflow_status: string
  due_date?: string
  accepted_date?: string
  detail?: string
  order_count?: number
  lead_days?: number
  capacity_per_day?: number
  required_qty?: number
  ordered_qty?: number
  received_qty?: number
  outbound_qty?: number
  available_qty?: number
  purchase_shortage_qty?: number
  receipt_shortage_qty?: number
  outbound_shortage_qty?: number
}

export interface TrackingNumberRange {
  min?: number
  max?: number
}
export type TrackingRangeField =
  | 'order_count'
  | 'lead_days'
  | 'capacity_per_day'
  | 'required_qty'
  | 'ordered_qty'
  | 'received_qty'
  | 'outbound_qty'
  | 'available_qty'
  | 'purchase_shortage_qty'
  | 'receipt_shortage_qty'
  | 'outbound_shortage_qty'
  | 'completion'
export interface TrackingColumnFilters {
  productKeyword?: string
  orderKeyword?: string
  acceptedRange?: [string, string]
  ranges?: Partial<Record<TrackingRangeField, TrackingNumberRange>>
}

export interface MaterialTrackingFilters {
  keyword?: string
  scope?: string
  typeScope?: string
  risks?: string[]
  suppliers?: string[]
  categories?: string[]
  steps?: string[]
  dueFrom?: string
  dueTo?: string
  columns?: TrackingColumnFilters
}

export const materialTrackingSteps = (value: string) =>
  (value || '')
    .split('·')
    .map((step) => step.trim())
    .filter(Boolean)
export const materialTrackingCategory = (row: FilterableTrackingMaterial) =>
  (row.lead_category || row.category || '').trim()
export const materialTrackingOrders = (row: FilterableTrackingMaterial) => [
  ...(row.order_nos || []),
  ...(row.order_details || []).map((order) => order.order_no),
]
export const trackingRangeActive = (range?: TrackingNumberRange) => range?.min != null || range?.max != null
export function materialTrackingCompletion(row: FilterableTrackingMaterial) {
  if (row.required_qty == null || !Number.isFinite(row.required_qty)) return undefined
  if (row.required_qty <= 0) return 100
  if (row.outbound_shortage_qty == null || !Number.isFinite(row.outbound_shortage_qty)) return undefined
  return Math.max(
    0,
    Math.min(100, Math.round(((row.required_qty - row.outbound_shortage_qty) / row.required_qty) * 100)),
  )
}
const matchesText = (values: (string | undefined)[], keyword?: string) =>
  !keyword?.trim() ||
  values.some((value) =>
    String(value || '')
      .toLowerCase()
      .includes(keyword.trim().toLowerCase()),
  )

export function filterTrackingMaterials<T extends FilterableTrackingMaterial>(
  items: T[],
  filters: MaterialTrackingFilters,
): T[] {
  const keyword = (filters.keyword || '').trim().toLowerCase()
  const type = ({ 外购物料: 'purchase', 塑胶件: 'plastic', 搪胶件: 'vinyl' } as Record<string, string>)[
    filters.typeScope || ''
  ]
  return items.filter((row) => {
    if (type && row.tracking_type !== type) return false
    if (filters.scope === '待处理' && row.status === 'covered') return false
    if (filters.scope === '已完成' && row.status !== 'covered') return false
    if (filters.scope === '未配置' && row.status !== 'unconfigured') return false
    if (filters.risks?.length && !filters.risks.includes(row.status)) return false
    if (filters.suppliers?.length && !filters.suppliers.includes((row.supplier || '').trim())) return false
    if (filters.categories?.length && !filters.categories.includes(materialTrackingCategory(row))) return false
    if (
      filters.steps?.length &&
      !materialTrackingSteps(row.workflow_status).some((step) => filters.steps!.includes(step))
    )
      return false
    const due = row.due_date?.slice(0, 10)
    if ((filters.dueFrom || filters.dueTo) && !due) return false
    if (filters.dueFrom && due! < filters.dueFrom) return false
    if (filters.dueTo && due! > filters.dueTo) return false
    const columns = filters.columns
    const productValues = [
      row.product_code,
      row.item_no,
      row.material_name,
      row.category,
      row.lead_category,
      row.supplier,
      row.detail,
    ]
    if (!matchesText(productValues, columns?.productKeyword)) return false
    const orders = materialTrackingOrders(row)
    if (!matchesText(orders, columns?.orderKeyword)) return false
    if (columns?.acceptedRange) {
      const accepted = row.accepted_date?.slice(0, 10)
      if (
        !accepted ||
        (columns.acceptedRange[0] && accepted < columns.acceptedRange[0]) ||
        (columns.acceptedRange[1] && accepted > columns.acceptedRange[1])
      )
        return false
    }
    for (const [field, range] of Object.entries(columns?.ranges || {}) as [
      TrackingRangeField,
      TrackingNumberRange,
    ][]) {
      if (!trackingRangeActive(range)) continue
      const value = field === 'completion' ? materialTrackingCompletion(row) : row[field]
      if (value == null || !Number.isFinite(value)) return false
      if ((range.min != null && value < range.min) || (range.max != null && value > range.max)) return false
    }
    return matchesText([...productValues, ...orders], keyword)
  })
}
