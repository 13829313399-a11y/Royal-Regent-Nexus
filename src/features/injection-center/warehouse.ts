import { format, type Slot } from './model'

type WarehouseLine = {
  row?: number
  warehouseId?: string
  name?: string
  mold: string
  sku?: string
  material?: string
  color?: string
  powder?: string
  pieces?: number
  sets?: number
  note?: string
  qty: number | null
  due?: string
}
type Existing = WarehouseLine & {
  id: string
  machine: string
  done: number
  left: number
}
export type WarehouseItem = {
  bill: string
  old: Existing[]
  new: WarehouseLine[]
  reason: string
  fields: {
    key: string
    label: string
    old: string | number
    value: string | number
    prior: string | number
  }[]
}
type TimeChange = Pick<Slot, 'end' | 'late' | 'setup'>
export type WarehouseReview = {
  count: number
  unchanged: number
  token: string
  items: WarehouseItem[]
  effects: {
    id: string
    bill: string
    machine: string
    mold: string
    name: string
    old: TimeChange
    new: TimeChange
  }[]
}
export function describeLine(r: WarehouseLine) {
  return [
    r.warehouseId,
    r.mold,
    r.sku,
    r.color,
    r.powder,
    r.material,
    format(r.qty) + ' 啤',
    r.due,
    r.sets != null && format(r.sets) + ' 套',
    r.pieces != null && format(r.pieces) + ' 件',
    r.note,
  ]
    .filter(Boolean)
    .join(' · ')
}
export function balance(item: WarehouseItem) {
  const current = item.old[0]
  const next = item.new[0]
  if (!current || !next || item.old.length !== 1 || item.new.length !== 1) return ''
  const remaining = (v: number) => (v >= 0 ? '欠 ' + format(v) : '超 ' + format(-v))
  return (
    '已啤 ' +
    format(current.done) +
    ' · ' +
    remaining(current.left) +
    (next.qty == null || next.qty === current.qty ? '' : ' → ' + remaining(next.qty - current.done))
  )
}
