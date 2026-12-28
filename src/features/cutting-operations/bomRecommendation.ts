import type { BomData, MasterRecord } from './api'
import { CUTTING_FACTORY } from './navigation'
import type { OrderData } from './ordersApi'

type Order = OrderData['order']

export function orderSets(order: Order) {
  const raw = String(order.quantity ?? '').trim()
  const unit = String(order.order_unit ?? '').trim()
  if (unit && !/^(套|sets?)$/i.test(unit)) return null
  return /^\d+(?:\.0+)?$/.test(raw) && Number(raw) >= 1 && Number(raw) <= 1e9 ? Number(raw) : null
}

// Kingdee keeps the sheet number in item_no and the full variant in the finished product name.
export function matchEvidence(order: Order, record: MasterRecord): string {
  if (record.factory_id !== CUTTING_FACTORY || record.kind !== 'bom' || record.status !== 'published') return ''
  const sku = String(order.product_no ?? '')
  const { item_no: item, name } = record.data as BomData
  if (!sku.trim() || !item?.trim()) return ''
  if (!record.code.startsWith('KD-')) return sku === item ? '订单与 BOM 货号一致' : ''
  const title = name.replace(/[（(]手工[）)]$/, '').trim()
  const variant = sku.startsWith(item + '-') && sku.length > item.length + 1
  if (!variant && sku !== item) return ''
  const alternate = variant ? item + '/' + sku.slice(item.length + 1) : sku
  const prefix = [sku, alternate].find(code => title.startsWith(code) && !/^[\w./-]/.test(title.slice(code.length)))
  if (!prefix) return ''
  const orderName = String(order.product_name_zh ?? '').trim()
  if (variant && !orderName) return ''
  const normalized = (value: string) => value.replace(/\s/g, '').replace(/[（(]手工[）)]$/, '')
  const description = title.slice(prefix.length)
  if (orderName && ![title, sku + description, description].some(v => normalized(v) === normalized(orderName))) return ''
  return variant ? `订单货号 ${sku} 对应金蝶母货号 ${item}，成品名 ${title}` : '订单与金蝶成品货号一致'
}

export function recommendBom(order: Order, records: MasterRecord[], total: number) {
  if (records.length !== total) return null
  const matches = records.filter(row => matchEvidence(order, row))
  return matches.length === 1 ? matches[0]! : null
}
