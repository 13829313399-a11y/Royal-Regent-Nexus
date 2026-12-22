import { type SpecialRequest } from '@/api/cartonSpecialRequests'
import { type SplitLedgerMetrics } from '@/features/carton-procurement/splitLedgerProjection'
import { type CartonTone, type CartonMaterialLine, type CartonOrderRow } from '@/features/carton-procurement/demoData'
import { formatBusinessDate } from '@/lib/dateTime'
import { type CartonOrderResponse } from '@/api/cartonProcurement'
import { formatCartonSpecification } from '@/lib/cartonDimensions'
import { DEFAULT_CARTON_SAFETY_LEAD_DAYS } from './orderDueDates'

export const specialKindLabels: Record<string, string> = { SAMPLE: '样板', WORKSHOP_MISC: '杂单', SUPPLIER_GIFT: '历史赠送' }

export const specialStatusLabels: Record<string, string> = { SUBMITTED: '待确认锁定', SENT: '已确认锁定', QUOTED: '已确认锁定', READY: '已确认锁定', PARTIALLY_RECEIVED: '部分收料', COMPLETED: '已完成', CANCELLED: '已取消' }

export function specialStatusLabel(row: SpecialRequest) {
  if (row.kind === 'SUPPLIER_GIFT' && ['SENT', 'QUOTED', 'READY'].includes(row.status)) return '历史赠送 · 待送货'
  return specialStatusLabels[row.status] || row.status
}

export function specialQuantity(row: SpecialRequest, received = false) { return row.lines.reduce((total, line) => total + Number(received ? line.received_quantity || 0 : line.quantity), 0) }

export function specialRemaining(row: SpecialRequest) { return Math.max(0, specialQuantity(row) - specialQuantity(row, true)) }

export function specialProgress(row: SpecialRequest) { return specialQuantity(row) > 0 ? Math.min(100, specialQuantity(row, true) / specialQuantity(row) * 100) : 0 }

export function specialDueReminder(row: SpecialRequest) {
  return orderDueReminder({ status: specialStatusLabels[row.status] || row.status, dueDate: row.required_date })
}

export function splitLedgerNumbers(metrics: SplitLedgerMetrics) {
  const total = (field: 'quantity' | 'received' | 'remaining') => metrics.lines.reduce((sum, line) => sum + Number(line[field]), 0)
  const quantity = total('quantity'), received = total('received'), remaining = total('remaining')
  return { quantity, received, remaining, progress: quantity > 0 ? Math.min(100, Math.round(received / quantity * 100)) : 0,
    papers: metrics.lines.map(line => ({ label: line.packagingType, quantity: Number(line.quantity), unit: line.unit })) }
}

export type OrderDueLevel = 'OVERDUE' | 'TODAY' | 'DUE_SOON' | 'UPCOMING' | 'CLOSED' | 'INVALID'

export interface OrderDueReminder {
  level: OrderDueLevel
  label: string
  days: number | null
  priority: number
}

export function toneClass(tone: CartonTone, variant: 'badge' | 'surface' = 'badge') {
  const classes = {
    teal: variant === 'badge' ? 'bg-teal-50 text-teal-700 ring-teal-200' : 'border-teal-200 bg-teal-50 text-teal-900',
    blue: variant === 'badge' ? 'bg-blue-50 text-blue-700 ring-blue-200' : 'border-blue-200 bg-blue-50 text-blue-900',
    amber: variant === 'badge' ? 'bg-amber-50 text-amber-700 ring-amber-200' : 'border-amber-200 bg-amber-50 text-amber-900',
    red: variant === 'badge' ? 'bg-red-50 text-red-700 ring-red-200' : 'border-red-200 bg-red-50 text-red-900',
    green: variant === 'badge' ? 'bg-emerald-50 text-emerald-700 ring-emerald-200' : 'border-emerald-200 bg-emerald-50 text-emerald-900',
    slate: variant === 'badge' ? 'bg-slate-100 text-slate-600 ring-slate-200' : 'border-slate-200 bg-slate-50 text-slate-800',
  }
  return classes[tone]
}

export function formatNumber(value: number) {
  return new Intl.NumberFormat('zh-CN').format(value)
}

export function formatUnitsPerCarton(value: number) {
  return new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 8 }).format(Number(value || 0))
}

export function calculateRequiredQuantity(unitsPerCarton: number | null | '', orderQuantity: number | null | '') {
  const normalizedUnitsPerCarton = Number(unitsPerCarton || 0)
  const normalizedOrderQuantity = Number(orderQuantity || 0)
  if (normalizedUnitsPerCarton <= 0 || normalizedOrderQuantity <= 0) return 0
  const result = normalizedOrderQuantity / normalizedUnitsPerCarton
  const nearestInteger = Math.round(result)
  return Math.abs(result - nearestInteger) < 1e-8 ? nearestInteger : Math.ceil(result)
}

export function formatRequiredQuantity(unitsPerCarton: number | null | '', orderQuantity: number | null | '') {
  return new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 0 }).format(
    calculateRequiredQuantity(unitsPerCarton, orderQuantity),
  )
}

export function materialDisplayUnit(material: CartonMaterialLine) {
  return material.unit || (material.packagingType.includes('箱') ? '箱' : '个')
}

export function formatMoney(value: number, currency = 'CNY') {
  const normalizedCurrency = currency.trim().toUpperCase() || 'CNY'
  try {
    return new Intl.NumberFormat(normalizedCurrency === 'HKD' ? 'zh-HK' : 'zh-CN', {
      style: 'currency',
      currency: normalizedCurrency,
      currencyDisplay: 'symbol',
      minimumFractionDigits: 2,
    }).format(value)
  } catch {
    return `${normalizedCurrency} ${new Intl.NumberFormat('zh-CN', {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    }).format(value)}`
  }
}

export function businessTodayIso() {
  return formatBusinessDate(new Date().toISOString())
}

export function formatMonthDay(value?: string | null) {
  if (!value) return ''
  const match = value.match(/^\d{4}-(\d{2})-(\d{2})/)
  return match ? `${match[1]}/${match[2]}` : value
}

export function dueDayDelta(dueDate: string) {
  const today = Date.parse(`${businessTodayIso()}T00:00:00Z`)
  const due = Date.parse(`${dueDate}T00:00:00Z`)
  return Number.isFinite(today) && Number.isFinite(due)
    ? Math.round((due - today) / 86_400_000)
    : null
}

export function orderDueReminder(order: Pick<CartonOrderRow, 'status' | 'dueDate'>): OrderDueReminder {
  if (order.status === '已完成' || order.status === '已取消') {
    return { level: 'CLOSED', label: order.status === '已完成' ? '交付已完成' : '订单已取消', days: null, priority: 5 }
  }
  const days = dueDayDelta(order.dueDate)
  if (days === null) return { level: 'INVALID', label: '交期待确认', days: null, priority: 4 }
  if (days < 0) return { level: 'OVERDUE', label: `已逾期 ${Math.abs(days)} 天`, days, priority: 0 }
  if (days === 0) return { level: 'TODAY', label: '今日交期', days, priority: 1 }
  if (days === 1) return { level: 'DUE_SOON', label: '明日交期', days, priority: 2 }
  if (days <= 3) return { level: 'DUE_SOON', label: `剩 ${days} 天`, days, priority: 2 }
  return { level: 'UPCOMING', label: `距交期 ${days} 天`, days, priority: 3 }
}

export function orderTone(status: string): CartonTone {
  if (status === 'COMPLETED' || status === 'PENDING_SUPPLIER') return 'green'
  if (status === 'CONFIRMED') return 'teal'
  if (status === 'PARTIALLY_RECEIVED') return 'blue'
  if (status === 'CANCELLED') return 'red'
  if (status === 'DRAFT') return 'slate'
  return 'amber'
}

export function orderStatusLabel(status: string) {
  return ({
    DRAFT: '草稿',
    PENDING_SUPPLIER: '已确认锁定',
    CONFIRMED: '待发送',
    PARTIALLY_RECEIVED: '部分收料',
    COMPLETED: '已完成',
    CANCELLED: '已取消',
  } as Record<string, string>)[status] ?? status
}

export function mainLedgerKind(order: CartonOrderResponse) {
  return order.order_kind && order.order_kind !== 'REGULAR' ? order.order_kind : 'PURCHASE' as const
}

export function mapOrder(row: CartonOrderResponse): CartonOrderRow {
  return {
    id: row.order_no,
    orderDate: row.order_date,
    customerDueDate: row.customer_due_date,
    safetyLeadDays: row.safety_lead_days ?? DEFAULT_CARTON_SAFETY_LEAD_DAYS,
    customer: row.customer_name || '未填写',
    contractNo: row.contract_no || '未填写',
    itemNo: row.item_no || '未填写',
    rush: Boolean(row.rush),
    rushReason: row.rush_reason || '',
    rushAcknowledged: Boolean(row.rush_acknowledged),
    orderQuantity: row.product_order_quantity == null ? null : Number(row.product_order_quantity),
    materials: row.lines.map((line) => ({
      id: line.id,
      packagingType: line.packaging_type,
      paperQuality: line.paper_quality,
      specification: formatCartonSpecification(line.specification, line.dimension_unit),
      unitsPerCarton: line.usage_quantity == null ? null : Number(line.usage_quantity),
      unit: line.unit,
    })),
    dueDate: row.due_date,
    status: orderStatusLabel(row.status),
    tone: orderTone(row.status),
    note: row.note,
  }
}
