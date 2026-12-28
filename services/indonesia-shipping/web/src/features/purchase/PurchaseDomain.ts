import { normalizeToolCurrency } from '../../utils/toolPrice'
import { type Material } from '../../api/client'
import { purchaseItemCodes } from '../../utils/purchaseCustoms'
import { type ScheduleStatusRow } from '../../utils/scheduleLineStatus'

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
  cartons?: number
  unitPrice?: number
  eta?: string
}
export interface PoSummary {
  id: number
  merge_revision?: number
  merged_po_numbers?: string[]
  po_no?: string
  supplier?: string
  status?: string
  order_date?: string
  delivery_date?: string
  notes?: string
  created_at?: string
  item_count?: number
  total_amount?: number
  received_qty?: number
  spare_qty?: number
  shortage_qty?: number
}
export interface PoItem {
  id?: number
  source_po_no?: string | null
  source_delivery_date?: string | null
  source_order_date?: string | null
  delivery_date_override?: string | null
  has_delivery_date_override?: boolean
  product_code?: string
  material_id?: number
  material_name?: string
  qty?: number
  price?: number
  currency?: string
  notes?: string
  category?: string
  spec?: string
  usage_qty?: number
  ordered_qty?: number
  material_qty?: number
  spoilage_qty?: number
  purchase_qty?: number
  purchase_unit?: string
  ship_unit?: string
  net_per_pc?: number
  eta?: string
  tomy_po?: string
  received_qty?: number
  spare_qty?: number
  shortage_qty?: number
}
export interface QuoteRow {
  supplier?: string
  productCode?: string
  product_code?: string
  code?: string
  matName?: string
  spec?: string
  minQty?: number
  unitPrice?: number
  currency?: string
  notes?: string
}
export interface PoDetail extends PoSummary {
  items?: PoItem[]
}
export type SyncField = 'material_name' | 'category' | 'spec' | 'ship_unit' | 'net_per_pc'
export interface MaterialChange {
  index: number
  materialId: number
  field: SyncField
  label: string
  before: string | number | undefined
  after: string | number
}
export interface PurchaseItemRow extends PoItem {
  supplier_reply_date?: string | null
  id: number
  po_id: number
  po_no?: string
  supplier?: string
  status?: string
  order_date?: string
  delivery_date?: string
  po_notes?: string
  receipt_summary?: string
}
export interface ReceiptRecord {
  id: number
  po_item_id: number
  receipt_date: string
  qty: number
  spare_qty?: number
  batch_no?: string
  notes?: string
  created_at?: string
}
export interface PoForm {
  po_no?: string
  supplier?: string
  status?: string
  order_date?: string
  delivery_date?: string
  notes?: string
}
export const SYNC_FIELDS: {
  field: SyncField
  label: string
  materialField: keyof Pick<Material, 'name_zh' | 'category' | 'spec' | 'unit_kg' | 'net_per_pc'>
}[] = [
  { field: 'material_name', label: '物料名称', materialField: 'name_zh' },
  { field: 'category', label: '类别', materialField: 'category' },
  { field: 'spec', label: '规格', materialField: 'spec' },
  { field: 'ship_unit', label: '走货单位', materialField: 'unit_kg' },
  { field: 'net_per_pc', label: '单件净重', materialField: 'net_per_pc' },
]
export function materialChanges(items: PoItem[], materials: Map<number, Material>): MaterialChange[] {
  return items.flatMap((item, index) => {
    const material = item.material_id == null ? undefined : materials.get(Number(item.material_id))
    if (!material) return []
    return SYNC_FIELDS.flatMap(({ field, label, materialField }) => {
      const after = material[materialField]
      if (after == null || typeof after === 'boolean' || String(item[field] ?? '') === String(after)) return []
      return [{ index, materialId: Number(item.material_id), field, label, before: item[field], after }]
    })
  })
}
export function applyMaterialChanges(items: PoItem[], changes: MaterialChange[]): PoItem[] {
  const next = items.map((item) => ({ ...item }))
  for (const change of changes) {
    const item = next[change.index]
    // 弹窗打开期间若用户已修改明细，不覆盖新的手工输入。
    if (
      item?.material_id != null &&
      Number(item.material_id) === change.materialId &&
      String(item[change.field] ?? '') === String(change.before ?? '')
    ) {
      ;(item as any)[change.field] = change.after
    }
  }
  return next
}
export const STATUS = [
  { value: 'draft', label: '草稿', color: 'default' as const },
  { value: 'sent', label: '已发出', color: 'processing' as const },
  { value: 'received', label: '已入库', color: 'success' as const },
  { value: 'cancelled', label: '已取消', color: 'error' as const },
]
export const CURR = [
  { value: '¥', label: '¥ 人民币' },
  { value: 'HK$', label: 'HK$ 港币' },
  { value: 'US$', label: 'US$ 美金' },
  { value: 'Rp', label: 'Rp 印尼盾' },
]
export function spoilageRate(category: string | undefined, materialQty: number): number {
  if (['工具', '机器设备', '模具', '设备', '耗材'].includes(category || '')) return 0
  if (!String(category ?? '').includes('五金')) return 0.01
  if (materialQty < 10000) return 0.1
  if (materialQty < 20000) return 0.05
  return 0.04
}
export function roundPurchaseQuantity(quantity: number): number {
  if (!Number.isFinite(quantity) || Number.isInteger(quantity)) return Math.round(quantity)
  // 0.145 * 100 is one binary step below 14.5. Correct only that half-integer
  // boundary noise; quantities meaningfully below it must still round down.
  const half = Math.floor(quantity) + 0.5
  const tolerance = Math.min(1e-7, Number.EPSILON * 2 ** Math.floor(Math.log2(Math.abs(quantity))))
  return Math.round(Math.abs(quantity - half) <= tolerance ? half : quantity)
}
export function applyAutoSpoilage(item: PoItem): PoItem {
  const materialQty = Math.max(0, Number(item.material_qty ?? 0) || 0)
  const spoilageQty = Math.round(materialQty * spoilageRate(item.category, materialQty) * 100) / 100
  const purchaseQty = roundPurchaseQuantity(materialQty + spoilageQty)
  return {
    ...item,
    material_qty: materialQty,
    spoilage_qty: spoilageQty,
    purchase_qty: purchaseQty,
    qty: purchaseQty,
  }
}
export function patchPoItem(item: PoItem, field: keyof PoItem, value: any): PoItem {
  const next: PoItem = { ...item, [field]: value }
  if (field === 'ordered_qty' || field === 'usage_qty') {
    next.material_qty = (next.ordered_qty ?? 0) * (next.usage_qty ?? 1)
    return applyAutoSpoilage(next)
  }
  if (field === 'category') return applyAutoSpoilage(next)
  if (field === 'spoilage_qty') {
    next.purchase_qty = roundPurchaseQuantity(Math.max(0, (next.material_qty ?? 0) + (next.spoilage_qty ?? 0)))
    next.qty = next.purchase_qty
  }
  return next
}
export function restoreSavedSpoilage(item: PoItem, integerDraft = false): PoItem {
  const materialQty = Math.max(0, Number(item.material_qty ?? 0) || 0)
  // Existing purchase orders may contain a manually adjusted loss. Only use the
  // category default for legacy rows where loss was never stored.
  const hasSavedSpoilage = item.spoilage_qty !== null && item.spoilage_qty !== undefined
  const spoilageQty = hasSavedSpoilage
    ? Math.max(0, Number(item.spoilage_qty) || 0)
    : Math.round(materialQty * spoilageRate(item.category, materialQty) * 100) / 100
  const hasSavedPurchaseQty = item.purchase_qty !== null && item.purchase_qty !== undefined
  const savedPurchaseQty = hasSavedPurchaseQty
    ? Math.max(0, Number(item.purchase_qty) || 0)
    : Math.round((materialQty + spoilageQty) * 100) / 100
  const purchaseQty =
    integerDraft && !Number(item.received_qty) && !Number(item.spare_qty)
      ? roundPurchaseQuantity(savedPurchaseQty)
      : savedPurchaseQty
  return {
    ...item,
    material_qty: materialQty,
    spoilage_qty: spoilageQty,
    purchase_qty: purchaseQty,
    qty: purchaseQty,
  }
}
export function shipQuantity(item: PoItem): number {
  const purchaseQty = Number(item.purchase_qty ?? item.qty ?? 0) || 0
  const unit = String(item.ship_unit || '')
    .trim()
    .toUpperCase()
  const netKg = purchaseQty * (Number(item.net_per_pc) || 0)
  const qty =
    unit === 'KGM' || unit === 'KG' ? netKg : unit === 'TNE' || unit === 'TON' ? netKg / 1000 : purchaseQty
  return Math.round(qty * 1_000_000) / 1_000_000
}
export function shipQuantityDigits(unit: string | undefined): number {
  const code = String(unit || '')
    .trim()
    .toUpperCase()
  return code === 'TNE' || code === 'TON' ? 4 : 2
}
export function contractUnitLabel(unit: string | undefined): string {
  const code = String(unit ?? '')
    .trim()
    .toUpperCase()
  const labels: Record<string, string> = {
    PCE: '个',
    PCS: '个',
    EA: '个',
    KGM: '千克',
    KG: '千克',
    MTR: '米',
    M: '米',
    SET: '套',
    PAR: '对',
    PAIR: '对',
    ROLL: '卷',
    TNE: '吨',
    TON: '吨',
    CTN: '箱',
  }
  return labels[code] || unit || ''
}

// 对比实际字段，空值和清空后的空字符串等价；手动改回原值不再提醒。
export function purchaseSnapshot(header: PoForm, lines: PoItem[]) {
  const { po_no, supplier, status, order_date, delivery_date, notes } = header
  return {
    header: [po_no, supplier, status, order_date, delivery_date, notes].map((v) => v ?? ''),
    lines: JSON.stringify(lines),
  }
}

export function ordersForExport(orders: readonly PoSummary[]) {
  const collator = new Intl.Collator('en', { numeric: true, sensitivity: 'base' })
  return [...orders].sort((a, b) => {
    const left = a.po_no?.trim() || ''
    const right = b.po_no?.trim() || ''
    if (!left || !right) return Number(!left) - Number(!right)
    return collator.compare(left, right)
  })
}

export { isHsyOrder } from '../../utils/poNumber'

export function foreignPrice(item: PoItem) {
  return !!Number(item.price) && !!item.currency?.trim() && normalizeToolCurrency(item.currency) !== 'CNY'
}

export function hsyLine(item: PoItem, poNo?: string) {
  // Editing a legacy HSY order must not rewrite RMB/CNY aliases when saving dates or notes.
  if (poNo?.trim().length === 8 && normalizeToolCurrency(item.currency ?? '') === 'CNY') return item
  // A non-zero foreign price requires explicit review or a new CNY quote.
  return item.currency === '¥' || foreignPrice(item) ? item : { ...item, currency: '¥' }
}

export function applyQuotePrices(
  sourceItems: PoItem[],
  quotes: QuoteRow[],
  supplier: string,
  overwrite: boolean,
  knownCodes: string[] = [],
) {
  let hit = 0
  const normalizedSupplier = supplier.trim()
  if (!normalizedSupplier) return { items: sourceItems, hit }
  const normalizeCode = (value: unknown) =>
    String(value ?? '')
      .trim()
      .toUpperCase()
  const normalizeMaterial = (value: unknown) =>
    String(value ?? '')
      .trim()
      .toUpperCase()
      .replace(/[×*]/g, 'X')
      .replace(/\s+/g, '')
  const quoteCode = (q: QuoteRow) =>
    normalizeCode(
      q.productCode ||
        q.product_code ||
        q.code ||
        String(q.notes ?? '').match(/(?:^|\/)\s*货号\s*[:：]\s*([^/]+?)\s*$/)?.[1] ||
        '',
    )

  const items = sourceItems.map((it) => {
    if (!overwrite && Number(it.price) > 0) return it
    const matName =
      (it.material_name ?? '').trim() ||
      ((it.notes ?? '')
        .split('·')[1]
        ?.replace(/\(.*\)/, '')
        .trim() ??
        '')
    // 手动套价可覆盖单价，但不能用其他币种的报价改变采购单币种。
    const lineCurrency = normalizeToolCurrency(it.currency || '')
    const normalizedName = normalizeMaterial(matName)
    const normalizedSpec = normalizeMaterial(it.spec)
    const nameGroup = quotes.filter((q) => {
      if (it.currency && (!lineCurrency || normalizeToolCurrency(q.currency || '¥') !== lineCurrency)) return false
      const quoteName = normalizeMaterial(q.matName)
      return (
        (q.supplier ?? '').trim() === normalizedSupplier &&
        !!quoteName &&
        quoteName === normalizedName &&
        normalizeMaterial(q.spec) === normalizedSpec
      )
    })
    const purchaseCodes = new Set(
      String(it.product_code || '')
        .split(/[,，;]/)
        .flatMap((code) => purchaseItemCodes(code, [...knownCodes, ...quotes.map(quoteCode)]))
        .map(normalizeCode),
    )
    const codeGroups = [
      nameGroup.filter((q) => purchaseCodes.has(quoteCode(q))),
      nameGroup.filter((q) => quoteCode(q) === '共用'),
      nameGroup.filter((q) => !quoteCode(q)),
    ]
    const sameGroup = codeGroups.find((group) => group.length > 0)
    if (!sameGroup) return it
    const qty = Number(it.purchase_qty ?? it.qty ?? 0)
    if (!Number.isFinite(qty) || qty <= 0) return it
    // 未达到该组的起订量时保留原值，不能默认使用第一档价格。
    let pick: QuoteRow | undefined
    let bestMin = -1
    for (const q of sameGroup) {
      const min = Number(q.minQty ?? 0)
      if (min >= 0 && min <= qty && min >= bestMin) {
        pick = q
        bestMin = min
      }
    }
    if (!pick || !Number.isFinite(Number(pick.unitPrice)) || Number(pick.unitPrice) <= 0) return it
    hit++
    return { ...it, price: Number(pick.unitPrice), currency: it.currency || pick.currency }
  })
  return { items, hit }
}
