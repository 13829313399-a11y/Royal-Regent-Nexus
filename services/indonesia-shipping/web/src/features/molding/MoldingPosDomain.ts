import { productionFactories } from '../../deployment'
import { type ScheduleStatusRow } from '../../utils/scheduleLineStatus'

export interface MpoItem {
  code?: string // 货号
  productName?: string
  orderNo?: string // TOMY PO
  moldId?: string
  moldName?: string
  partCode?: string
  partName?: string
  partsSummary?: string
  partsCount?: number
  materialName?: string
  colorName?: string
  colorCode?: string
  colorDisplay?: string
  pigmentCode?: string
  qty?: number
  unitPrice?: number
  currency?: string
  netGramsPerShot?: number
  setsPerShot?: number
  ejections?: number
  usage?: number
  deliveryDate?: string
  notes?: string
}
export interface SchedRow extends ScheduleStatusRow {
  source?: string
  customer?: string
  country?: string
  endCustomer?: string
  code?: string
  productName?: string
  orderNo?: string
  customerPO?: string
  qty?: number
  eta?: string
}
export interface Mpo {
  no?: string
  customer?: string
  category?: string
  workshop?: string
  status?: string
  orderDate?: string
  deliveryDate?: string
  currency?: string
  vendorContact?: string
  buyerContact?: string
  buyerPhone?: string
  notes?: string
  items?: MpoItem[]
}
export const STATUS = [
  { value: 'draft', label: '草稿', color: 'default' as const },
  { value: 'sent', label: '已发出', color: 'processing' as const },
  { value: 'received', label: '已收货', color: 'success' as const },
]
export const CATEGORIES = ['塑胶', '搪胶', '车缝']
export const factoryOptions = productionFactories.map((value) => ({ value, label: value }))
export const CURR = [
  { value: 'HK$', label: 'HK$ 港币' },
  { value: '¥', label: '¥ 人民币' },
  { value: 'US$', label: 'US$ 美金' },
  { value: 'Rp', label: 'Rp 印尼盾' },
]
export function missingUnitPrice(item: MpoItem): boolean {
  return item.unitPrice == null || Number(item.unitPrice) <= 0
}
export function earliestItemDelivery(items?: MpoItem[]): string {
  return (
    (items ?? [])
      .map((it) => it.deliveryDate ?? '')
      .filter(Boolean)
      .sort()[0] ?? ''
  )
}
export function priceKeys(item: MpoItem): string[] {
  return [
    item.moldId ? `mold:${item.moldId}` : '',
    item.partCode ? `part:${item.code ?? ''}:${item.partCode}` : '',
    item.partName ? `name:${item.code ?? ''}:${item.partName}` : '',
  ].filter(Boolean)
}
