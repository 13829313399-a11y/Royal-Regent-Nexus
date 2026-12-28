import type { Material } from '../api/client'
import { isHsyOrder } from './poNumber'
import { purchaseScheduleCustomer, type PurchaseCustomerSchedule } from './purchaseCustomer'

export interface PurchaseMaterialGroup {
  key: string
  code: string
  label: string
  quantity: number
  scheduleCount?: number
}

interface MaterialSchedule extends PurchaseCustomerSchedule {
  qty?: number; eta?: string; customerPO?: string; productName?: string
}

export function purchaseScheduleGroupKey(row: MaterialSchedule) {
  const code = row.code?.trim()
  const qty = Number(row.qty)
  // Zero-quantity cancellations and rows needing a quantity stay individually editable.
  if (!code || !Number.isFinite(qty) || qty <= 0) return undefined
  return purchaseMaterialBucket(row.source, '', code, purchaseScheduleCustomer(row))
}

export function pickScheduleRows<T extends MaterialSchedule>(row: T, index: number, rows: T[], selected: (string | number)[]) {
  const key = purchaseScheduleGroupKey(row)
  if (!key || !selected.map(String).includes(String(index))) return [row]
  return selected.map(i => rows[Number(i)]).filter(item => item && purchaseScheduleGroupKey(item) === key)
}

/** Exact schedule SKUs share one material selection, including slash-containing
 * full codes. Catalogue aliases, customers and purchasing origins stay separate. */
export function purchaseScheduleMaterialGroups<T extends MaterialSchedule>(rows: T[], mergeSameCode = true) {
  const buckets = new Map<string, { key: string; code: string; rows: T[] }>()
  rows.forEach((row, index) => {
    const code = (row.code || '').trim()
    const bucket = (mergeSameCode ? purchaseScheduleGroupKey(row) : undefined) ?? String(index)
    if (!buckets.has(bucket)) buckets.set(bucket, { key: String(index), code, rows: [] })
    buckets.get(bucket)!.rows.push(row)
  })
  return [...buckets.values()].map(group => {
    const join = (field: 'orderNo' | 'customerPO') => [...new Set(group.rows
      .flatMap(row => String(row[field] || '').split(/[;；]/)).map(value => value.trim()).filter(Boolean))].join('; ')
    const quantity = group.rows.reduce((sum, row) => sum + (Number(row.qty) || 0), 0)
    const schedule = { ...group.rows[0], code: group.code, qty: quantity,
      orderNo: join('orderNo'), customerPO: join('customerPO'),
      eta: group.rows.map(row => row.eta?.trim()).filter(Boolean).sort()[0] || '' }
    return { key: group.key, code: group.code, quantity, schedule, scheduleCount: group.rows.length,
      label: [schedule.source, schedule.orderNo, schedule.productName,
        group.rows.length > 1 ? `${group.rows.length} 条排期合计 ${quantity}` : ''].filter(Boolean).join(' · ') }
  })
}

export interface PurchaseMaterialChoice {
  key: string
  groupKey?: string
  productCode: string
  label: string
  material: Material
  quantity: number
}

export function purchaseMaterialChoices(materials: Material[], code: string, group?: PurchaseMaterialGroup): PurchaseMaterialChoice[] {
  return materials.filter(m => m.id != null && m.active !== false).map(material => ({
    key: group ? `${group.key}:${material.id}` : String(material.id),
    groupKey: group?.key,
    productCode: group?.code || code,
    label: group?.label || '',
    material,
    quantity: group?.quantity ?? 0,
  }))
}

export function selectedPurchaseMaterials(choices: PurchaseMaterialChoice[], keys: string[], quantities: Record<string, number>) {
  const selected = new Set(keys)
  return choices.filter(choice => selected.has(choice.key)).map(choice => ({
    ...choice, quantity: quantities[choice.key] ?? choice.quantity,
  }))
}

export function purchaseMaterialLine(choice: PurchaseMaterialChoice, currency: string) {
  const m = choice.material
  const usage = m.usage_qty == null ? 1 : Math.max(0, Number(m.usage_qty) || 0)
  return {
    product_code: choice.productCode, material_id: m.id,
    material_name: m.name_zh || '', category: m.category || '', spec: m.spec || '',
    usage_qty: usage, ordered_qty: choice.quantity, material_qty: choice.quantity * usage,
    price: 0, currency, purchase_unit: '个', ship_unit: m.unit_kg || 'PCE',
    net_per_pc: Number(m.net_per_pc) || 0, notes: '',
  }
}

export function purchaseMaterialBucket(source: string | undefined, supplier: string, groupKey?: string, customer?: string) {
  return [(source || '').trim().toUpperCase() === 'RRM' ? 'RRM' : 'RRI', supplier, groupKey ?? '',
    purchaseScheduleCustomer({ source, customer })].join('\u0000')
}

export function purchaseSelectionSource(choices: PurchaseMaterialChoice[], sources: Record<string, string | undefined>, currentPoNo = '', existingSources: (string | undefined)[] = []) {
  const selected = new Set(choices.filter(c => c.groupKey != null).map(c =>
    (sources[c.groupKey!] || '').trim().toUpperCase() === 'RRM' ? 'RRM' : 'RRI'))
  if (selected.size > 1) throw new Error('RRI 与 RRM 排期请分开下单，或使用按供应商生成采购单。')
  const source = [...selected][0]
  if (!source) return undefined
  const number = currentPoNo.trim().toUpperCase()
  const prefix = number.startsWith('IRRM') ? 'RRM' : number.startsWith('IRRI') ? 'RRI' : undefined
  // HSY numbers identify the contract entity, not RRI/RRM schedule origin.
  const known = new Set(existingSources.filter(s => s?.trim()).map(s =>
    s!.trim().toUpperCase() === 'RRM' ? 'RRM' : 'RRI'))
  if (known.size > 1 || (prefix && known.size && !known.has(prefix))) {
    throw new Error('当前采购单的排期来源不一致，请核对后分开下单。')
  }
  if (isHsyOrder(number) && existingSources.some(s => !s?.trim())) {
    throw new Error('当前华胜益采购单已有排期的来源未能确认，请使用批量下单另建采购单。')
  }
  const current = prefix || [...known][0]
  if (source && current && source !== current) {
    throw new Error(`所选 ${source} 排期与当前 ${current} 采购单不一致，请使用批量下单另建采购单。`)
  }
  return source
}

export function purchaseSelectionSupplier(choices: PurchaseMaterialChoice[], currentSupplier = '') {
  const suppliers = [...new Set(choices.map(c => (c.material.supplier || '').trim()))]
  if (suppliers.includes('')) throw new Error('所选物料有未填写供应商的记录，请先在货号库补齐。')
  if (suppliers.length !== 1) throw new Error(`已选物料属于 ${suppliers.length} 家供应商。加入当前采购单需选择同一供应商；多家供应商请点击「批量下单」。`)
  if (currentSupplier.trim() && currentSupplier.trim().toLowerCase() !== suppliers[0].toLowerCase()) {
    throw new Error('所选物料供应商与当前采购单不一致，请分开下单。')
  }
  return currentSupplier.trim() || suppliers[0]
}
