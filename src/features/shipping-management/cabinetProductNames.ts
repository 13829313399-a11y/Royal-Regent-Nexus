import type { BulkTruckLine, LoadingLine, ShipmentProductNames } from '@/api/shippingMail'

export type NameDisplay = NonNullable<ShipmentProductNames['display']>
type NameState = ShipmentProductNames & { display: NameDisplay }
export type CabinetNameEdit = { description: string; productNames: NameState }

const text = (value: unknown) => typeof value === 'string' ? value.trim() : ''
const hasHan = (value: string) => /\p{Script=Han}/u.test(value)

// A row can come from a saved shipment, a schedule cell or a paired product lookup.
export function sourceProductNames(row: {
  productNames?: unknown; schedule_product_names?: unknown
  product_name_en?: unknown; product_name_zh?: unknown; product_name?: unknown
}): ShipmentProductNames | undefined {
  const source = row.productNames ?? row.schedule_product_names
  const names = source && typeof source === 'object' ? source as Record<string, unknown> : {}
  const display = names.display
  const en = text(names.en) || text(row.product_name_en)
  const raw = text(row.product_name)
  const zh = text(names.zh) || text(row.product_name_zh) || (en && hasHan(raw) && !raw.includes(en) ? raw : '')
  if (display === 'zh' || display === 'en' || display === 'both' || display === 'custom') {
    return { zh, en, display, ...(typeof names.custom === 'string' ? { custom: names.custom } : {}) }
  }
  return zh === en ? undefined : { zh, en }
}

function splitNames(raw: string, carrier: string) {
  const parts = raw.split(/[\r\n|｜／/]/).map(text).filter(Boolean)
  const wrapped = raw.match(/^(.+?)\s*[(（]([^()（）]+)[)）]$/)
  const pair = parts.length === 2 ? parts : wrapped?.slice(1).map(text)
  if (!pair || hasHan(pair[0]!) === hasHan(pair[1]!)) return
  const [zh, en] = hasHan(pair[0]!) ? pair : [pair[1], pair[0]]
  if (!zh || !en || !/[A-Za-z]{2}/.test(en)) return
  // A carrier, tariff code or pack/model annotation is not an English product name.
  const key = (value: string) => value.normalize('NFKC').replace(/[^a-z0-9]/gi, '').toUpperCase()
  if (key(en) === key(carrier) || /^(?:HS\b|SKU\b|PO\b|CMA\s*CGM$|\d+\s)/i.test(en)) return
  if (wrapped && /^(?:[A-Z]{1,3}|[A-Z]+[-_]?\d+[\w-]*|\d+\s*(?:PCS?|PACK))$/.test(en)) return
  return { zh, en }
}

export function cabinetNameState(description: string, saved?: ShipmentProductNames, carrier = ''): NameState {
  if (saved?.display) return { ...saved, display: saved.display }
  const raw = text(description)
  const pair = splitNames(raw, carrier)
  const english = raw && !hasHan(raw) && /[a-z]/i.test(raw)
  const zh = saved?.zh || pair?.zh || (english ? '' : raw)
  const en = saved?.en || pair?.en || (english ? raw : '')
  const combined = zh && en && raw.includes(zh) && raw.includes(en) && raw !== zh && raw !== en
  const display = combined ? 'both' : en && (raw === en || !zh) ? 'en' : 'zh'
  return { zh, en, display }
}

export function cabinetNameEdit(names: NameState): CabinetNameEdit {
  const { display, zh, en } = names
  const description = display === 'both' ? [zh, en].filter(Boolean).join(' / ') : names[display] ?? ''
  return { productNames: { ...names }, description }
}

export type ProductLine = BulkTruckLine | LoadingLine
export type ProductNameRow = { index: number; line: ProductLine }
const filingKey = (line: ProductLine) => text(line.filingCode).toLowerCase()
export const productLabel = (line: ProductLine) => ('description' in line ? line.description : line.name) ?? ''

function setCustomName(line: ProductLine, custom: string, carrier: string) {
  const original = cabinetNameState(productLabel(line), line.productNames, carrier)
  line.productNames = { ...original, display: 'custom', custom }
  if ('description' in line) line.description = custom
  else line.name = custom
}

export type NameRemoval = ProductNameRow & { before: string; after: string }

export function previewNameRemoval(lines: ProductLine[], fragment: string): NameRemoval[] {
  const changes: NameRemoval[] = []
  if (!fragment.trim()) return changes
  lines.forEach((line, index) => {
    const before = productLabel(line)
    if (!before.includes(fragment)) return
    changes.push({ line, index, before, after: before.replaceAll(fragment, '').trim() })
  })
  return changes
}

export function applyNameRemoval(lines: ProductLine[], changes: NameRemoval[], carrier = '') {
  // Do not apply an old preview to replaced, reordered or refreshed lines.
  if (changes.some(({ line, index, before }) => lines[index] !== line || productLabel(line) !== before)) return
  for (const { line, after } of changes) setCustomName(line, after, carrier)
}

// Share one list per code across rows, even when the same SKU spans multiple contracts.
export function productNameGroups(lines: ProductLine[]) {
  const groups = new Map<string, ProductNameRow[]>()
  return lines.map((line, index) => {
    const code = filingKey(line)
    if (!code) return
    let group = groups.get(code)
    if (!group) {
      group = []
      groups.set(code, group)
    }
    group.push({ index, line })
    return group
  })
}

export function syncProductNames(lines: ProductLine[], sourceIndex: number, targets: ProductNameRow[], carrier = '') {
  const source = lines[sourceIndex]
  if (!source) return
  const code = filingKey(source)
  const custom = productLabel(source).trim()
  if (!code || !custom) return
  for (const { index, line } of targets) {
    if (lines[index] !== line || line === source || filingKey(line) !== code || productLabel(line) === custom) continue
    // Copy only the displayed text so each recipient can still switch back to its own names.
    setCustomName(line, custom, carrier)
  }
}
