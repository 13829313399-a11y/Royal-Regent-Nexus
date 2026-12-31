import { CUBIC_FEET_PER_CBM, shippingNumber } from './shipmentNumbers'
import { getAuthenticationGeneration } from '@/lib/authenticationGeneration'
import { mappingFilingCodes } from './mappingFilingCodes'
import { MappingStorageError, readMappingArray, writeMappingArray } from './shippingMappingStorage'
import { mappedCartonDimensions, mappingDimensionFields, readCartonDimensions } from './cartonDimensions'
import { fetchMappingYear, getGeneratedDoc, getLoadingSheet, listGeneratedDocs, listLoadingSheets, type GeneratedDoc } from '@/api/shippingMail'

export interface CodeRow {
  sourceFactoryId?: string
  sourceDocId?: string
  sizeSpecId?: string
  legacySizeSpecId?: string
  code: string
  name: string
  perCarton: string
  category: string
  note: string
  gross: string
  net: string
  source: string
  customer: string
  cartonLength?: string
  cartonWidth?: string
  cartonHeight?: string
  rawLength?: string
  rawWidth?: string
  rawHeight?: string
  noteImages?: string[]
  overridesSource?: true
  originalMappingKey?: string
  date?: string
  contractNo?: string
  quantity?: string
  cartons?: string
  volume?: string
  cuft?: string
  country?: string
  transport?: string
  containerMode?: string
  trip?: string
  containerType?: string
  plate?: string
  containerNo?: string
  sealNo?: string
  port?: string
  mode?: string
  po?: string
  status: string
  tone: 'blue' | 'orange' | 'red'
}

export const yearOptions = ['2026', '2025', '2024', '2023', '2022', '2021', '2020'] as const

export { mappingDimensionFields } from './cartonDimensions'

// Existing local corrections and deletions may refer to the original code
// in a spec key, a shipment key, or a shipment key plus weights.
export function expandedKeys(key: string): string[] {
  if (!key.includes('-')) return [key]
  try {
    if (key.startsWith('spec:')) {
      const [code, ...rest] = JSON.parse(key.slice(5))
      return mappingFilingCodes(code).map(part => 'spec:' + JSON.stringify([part, ...rest]))
    }
    if (key.startsWith('[')) {
      const [shipment, gross, net] = JSON.parse(key)
      return expandedKeys(shipment).map(id => JSON.stringify([id, gross, net]))
    }
    const parts = key.split('|')
    if (parts.length === 8) {
      return mappingFilingCodes(parts[2]!).map(code => [parts[0], parts[1], code, ...parts.slice(3)].join('|'))
    }
  } catch {
    // Unknown historical keys remain untouched.
  }
  return [key]
}

// When a single existing record is edited into a pair, only the matching
// part owns the former record. The other is independent, even for size IDs.
export function splitMappingEdit(row: CodeRow, codes: string[], previousCode?: string) {
  const [primary, extra] = previousCode === codes[1] ? [codes[1]!, codes[0]!] : [codes[0]!, codes[1]!]
  const sibling = { ...row, code: extra }
  delete sibling.originalMappingKey
  delete sibling.overridesSource
  delete sibling.legacySizeSpecId
  if (row.sizeSpecId) sibling.sizeSpecId = `${row.sizeSpecId}:copy:${extra}`
  return [{ ...row, code: primary }, sibling]
}

export function expandMappingRows(rows: CodeRow[]): CodeRow[] {
  const result: CodeRow[] = []
  for (const row of rows) {
    if (!row.originalMappingKey && !String(row.code).includes('-')) {
      result.push(row)
      continue
    }
    const codes = mappingFilingCodes(row.code)
    const originals = row.originalMappingKey ? expandedKeys(row.originalMappingKey) : []
    if (codes.length > 1 && originals.length === 1) {
      const previous = originals[0]!.startsWith(`spec:["${codes[1]}",`) ? codes[1] : codes[0]
      result.push(...splitMappingEdit({ ...row, originalMappingKey: originals[0] }, codes, previous))
      continue
    }
    for (const [index, code] of codes.entries()) {
      // An older correction replacing a whole pair with one code still covers both originals.
      const original = originals.length > codes.length ? row.originalMappingKey : originals[index]
      if (code === row.code && original === row.originalMappingKey) {
        result.push(row)
        continue
      }
      const part = { ...row, code }
      if (original) part.originalMappingKey = original
      if (codes.length > 1) {
        // Imported size rows use a single workbook identifier. Keep edits
        // and deletions of one filing code independent of its sibling.
        if (row.sizeSpecId) part.sizeSpecId = `${row.sizeSpecId}:part:${index + 1}`
        if (row.legacySizeSpecId) part.legacySizeSpecId = `${row.legacySizeSpecId}:part:${index + 1}`
      }
      result.push(part)
    }
  }
  return result
}

export function legacyRowKey(row: CodeRow) {
  if (row.sizeSpecId) return `size-spec:${row.sizeSpecId}`
  return [row.date, row.contractNo, row.code, row.quantity, row.cartons, row.trip, row.containerNo, row.sealNo].join('|')
}

function previousRowKey(row: CodeRow) {
  if (row.sizeSpecId) return legacyRowKey(row)
  return JSON.stringify([legacyRowKey(row), row.gross, row.net])
}

export function normalizeMappingRow(row: CodeRow): CodeRow {
  // A product name can contain parentheses or a customer request. Never
  // derive an identifier from it or replace the supplied note.
  if (row.sizeSpecId || (row.category && row.category !== '-' && row.category !== '未分类')) return row
  return { ...row, category: '塑胶' }
}

function specText(value: unknown) {
  const text = String(value ?? '').trim()
  return text === '-' || text === '—' ? '' : text
}

function specNumber(value: unknown) {
  const text = specText(value)
  return text && Number.isFinite(Number(text)) ? Number(text) : text
}

// A mapping describes the package, independent of shipment, worksheet or notes.
// Keep identifiers literal. Only numeric fields may lose leading/trailing zeros.
export function rowKey(row: CodeRow) {
  const { code, name, category } = normalizeMappingRow(row)
  const pack = specText(row.perCarton).replace(/^(\d+(?:\.\d+)?)\s*(?:个|件|pcs?)$/i, '$1')
  const dimensions = mappedCartonDimensions(row)
  const sides = mappingDimensionFields.map(({ key }) => dimensions?.[key]?.toPrecision(12) ?? '')
  // Shipment totals are not package specifications. Size sheets can instead
  // supply a direct per-carton volume when the three sides are unavailable.
  const cbm = sides.includes('') && (row.sizeSpecId || row.source === '尺码表') ? mappingCartonVolume(row) : null
  return 'spec:' + JSON.stringify([
    specText(code), specText(name), specText(row.customer), specText(row.country), specText(category),
    specNumber(row.cartons), specNumber(pack), specNumber(row.gross), specNumber(row.net),
    ...sides, cbm?.toPrecision(12),
  ])
}

export function mappingCartonVolume(row: CodeRow) {
  const volume = Number(row.volume) || Number(row.cuft) / CUBIC_FEET_PER_CBM
  const count = row.sizeSpecId || row.source === '尺码表' ? 1 : Number(row.cartons)
  return Number.isFinite(volume) && volume > 0 && Number.isFinite(count) && count > 0 ? volume / count : null
}

export function mappingIdentity(row: CodeRow) {
  const priorKey = previousRowKey(row)
  return {
    key: rowKey(row), priorKey, legacyKey: legacyRowKey(row), country: specText(row.country),
    replaces: row.originalMappingKey || (row.overridesSource ? priorKey : undefined),
  }
}

type MappingIdentity = ReturnType<typeof mappingIdentity>

function isDeleted(deleted: Set<string>, id: MappingIdentity) {
  return deleted.has(id.key) || deleted.has(id.priorKey) || deleted.has(id.legacyKey)
    || (id.legacyKey.startsWith('size-spec:') && deleted.has(id.legacyKey.replace(/:part:[12]$/, '')))
}

// Older edits reference a shipment, which could contain several specifications.
// Country was never editable. Only replace a different spec when the source
// can be identified uniquely. Otherwise keep every original visible.
function resolveLegacyCorrections<T extends MappingIdentity>(sources: T[][], custom: T[]) {
  const candidates = new Map<string, string | null>()
  const lookup = (priorKey: string, country: string) => JSON.stringify([priorKey, country])
  for (const item of custom) {
    if (item.replaces && !item.replaces.startsWith('spec:')) candidates.set(lookup(item.replaces, item.country), '')
  }
  if (!candidates.size) return custom
  for (const batch of sources) {
    for (const source of batch) {
      const key = lookup(source.priorKey, source.country)
      const previous = candidates.get(key)
      if (previous === undefined || previous === null) continue
      candidates.set(key, previous && previous !== source.key ? null : source.key)
    }
  }
  return custom.map(item => {
    if (!item.replaces || item.replaces.startsWith('spec:')) return item
    const sourceKey = candidates.get(lookup(item.replaces, item.country))
    return { ...item, replaces: sourceKey || item.key }
  })
}

// Resolve saved corrections before grouping. Older browser overrides still refer to
// the shipment key. A correction to a new mapping applies to all its occurrences.
export function distinctMappings<T extends MappingIdentity>(
  sources: T[][], custom: T[], deleted: Set<string>,
  options: { include?: (entry: T, source: T) => boolean; groupBy?: (entry: T) => string } = {},
) {
  const groupBy = options.groupBy ?? ((entry: T) => entry.key)
  custom = resolveLegacyCorrections(sources, custom)
  const overrides = new Map<string, T>()
  const local = new Map<string, T>()
  for (const entry of custom) {
    if (isDeleted(deleted, entry)) continue
    if (entry.replaces) {
      for (const key of expandedKeys(entry.replaces)) overrides.set(key, entry)
    }
    const group = groupBy(entry)
    if (!local.has(group) || entry.replaces) local.set(group, entry)
  }
  const result = new Map<string, T>()
  for (const batch of [...sources, custom]) {
    for (const source of batch) {
      if (isDeleted(deleted, source)) continue
      const override = overrides.get(source.key)
      // A notes-only change must not replace the shipment date, contract or
      // historical volume of other occurrences used for filtering and lookup.
      const entry = override && override.key !== source.key ? override : source
      const group = groupBy(entry)
      if (result.has(group) || (options.include && !options.include(entry, source))) continue
      result.set(group, local.get(group) ?? entry)
    }
  }
  return [...result.values()]
}

export function deletedMappingKey(factoryId: string) {
  // The original unqualified register belongs to Huaxing.
  return factoryId === 'huaxing' ? 'shipping-code-mapping-deleted' : `shipping-code-mapping-deleted:${factoryId}`
}

export function loadDeletedKeys(factoryId: string): string[] {
  try {
    return readDeletedKeys(factoryId)
  } catch {
    return []
  }
}

function readDeletedKeys(factoryId: string) {
  const keys = readMappingArray<string>(deletedMappingKey(factoryId), '删除记录', key => typeof key === 'string')
  return keys.flatMap(expandedKeys)
}

export function customMappingKey(factoryId: string) {
  return `shipping-code-mapping-imported:${factoryId}`
}

// Legacy rows have no marker and are only accepted from the requested site's own store or endpoint.
export function isMappingSource(factoryId: string, row: { sourceFactoryId?: unknown }) {
  return !!factoryId && (row.sourceFactoryId == null || row.sourceFactoryId === factoryId)
}

// Imports and exports must check the same factory history, even when the list
// is displaying only the current year. A cache belongs to one editor instance.
export async function loadMappingRegistrations(
  factoryId: string, isCurrent: () => boolean, cache = new Map<string, CodeRow[]>(),
) {
  const records: CodeRow[][] = []
  for (let index = 0; index < yearOptions.length; index += 3) {
    if (!isCurrent()) return
    const batch = await Promise.all(yearOptions.slice(index, index + 3).map(async year => ({
      year, rows: cache.get(year) ?? expandMappingRows(await fetchMappingYear(factoryId, year)),
    })))
    if (!isCurrent()) return
    for (const { year, rows } of batch) {
      cache.set(year, rows)
      records.push(rows.filter(row => isMappingSource(factoryId, row)))
    }
  }
  return records.flat()
}

function readStoredRows(factoryId: string): CodeRow[] {
  return readMappingArray<CodeRow>(customMappingKey(factoryId), '已有映射', row =>
    !!row && typeof row === 'object' && 'code' in row && (typeof row.code === 'string' || typeof row.code === 'number'))
}

function localRows(factoryId: string, stored: CodeRow[]) {
  return expandMappingRows(stored.filter(row => isMappingSource(factoryId, row)))
}

// Rendering can tolerate an inaccessible store, but mutations must never
// treat a failed read as an empty register.
export function readMappingHistory(factoryId: string) {
  return { custom: localRows(factoryId, readStoredRows(factoryId)), deleted: new Set(readDeletedKeys(factoryId)) }
}

export function loadCustomRows(factoryId: string): CodeRow[] {
  try {
    return localRows(factoryId, readStoredRows(factoryId))
  } catch {
    return []
  }
}

export function writeCustomRows(factoryId: string, rows: CodeRow[]) {
  persistRows(factoryId, rows, readStoredRows(factoryId))
}

function persistRows(factoryId: string, rows: CodeRow[], stored: CodeRow[]) {
  if (rows.some(row => !isMappingSource(factoryId, row))) throw new Error('货号映射来源厂区不一致')
  // Preserve, but never use, a conflicting historical row if the browser store was copied.
  const excluded = stored.filter(row => !isMappingSource(factoryId, row))
  const local = rows.map(row => row.sourceFactoryId ? row : { ...row, sourceFactoryId: factoryId })
  writeMappingArray(customMappingKey(factoryId), [...local, ...excluded])
}

export function saveImportedMappings(factoryId: string, incoming: CodeRow[], sources: CodeRow[] = []): number {
  if (!incoming.length) return 0
  if (incoming.some(row => !isMappingSource(factoryId, row))) throw new Error('货号映射来源厂区不一致，请在原厂区导入。')
  const key = customMappingKey(factoryId)
  // Read again after the upload. A failed read must never replace the saved
  // mappings or reintroduce a previously deleted specification.
  let added: CodeRow[]
  try {
    const stored = readStoredRows(factoryId)
    const existing = localRows(factoryId, stored)
    incoming = expandMappingRows(incoming)
    const saved = new Map(existing.filter(row => row.sizeSpecId).map(row => [row.sizeSpecId, row]))
    const removed = new Set(readDeletedKeys(factoryId))
    const known = new Set<string>()
    const codes = new Set(incoming.map(row => specText(row.code)))
    for (const row of existing) {
      known.add(rowKey(row))
      if (row.originalMappingKey) {
        for (const sourceKey of expandedKeys(row.originalMappingKey)) known.add(sourceKey)
      }
    }
    for (const row of expandMappingRows(sources)) {
      if (isMappingSource(factoryId, row) && codes.has(specText(row.code))) known.add(rowKey(row))
    }
    added = incoming.filter(row => {
      const id = mappingIdentity(row)
      if (known.has(id.key) || isDeleted(removed, id) || (row.sizeSpecId && saved.has(row.sizeSpecId))) return false
      if (row.legacySizeSpecId) {
        if (removed.has(`size-spec:${row.legacySizeSpecId}`) || removed.has(`size-spec:${row.legacySizeSpecId.replace(/:part:[12]$/, '')}`)) return false
        // The old key omitted customer, packing and weights. Preserve an edited
        // entry without letting it block a different specification from this file.
        const old = saved.get(row.legacySizeSpecId)
        if (old && old.code === row.code && (old.name !== '-' || row.name === '-')
          && old.customer === row.customer && old.cartons === row.cartons
          && old.gross === row.gross && old.net === row.net && old.country === row.country
          && old.category === row.category) return false
      }
      known.add(id.key)
      if (row.sizeSpecId) saved.set(row.sizeSpecId, row)
      return true
    })
    if (!added.length) return 0
    persistRows(factoryId, [...added, ...existing], stored)
  } catch (error) {
    const reason = error instanceof MappingStorageError ? error.message : '合并记录时出错，请核对货号和规格后重试。'
    throw new Error(`货号映射未保存，${reason}`)
  }
  window.dispatchEvent(new StorageEvent('storage', { key }))
  return added.length
}

function rateFromTotal(total: unknown, cartons: number) {
  const kg = shippingNumber(total)
  return kg !== null && cartons > 0 ? kg / cartons : null
}

export async function loadGeneratedMappingRows(factoryId: string) {
  const generation = getAuthenticationGeneration()
  const [soDocs, exportedTrucks, bulkTrucks] = await Promise.all([
    listGeneratedDocs(factoryId, 'so'), listGeneratedDocs(factoryId, 'truck_export'), listGeneratedDocs(factoryId, 'truck_bulk'),
  ])
  const truckDocs = [...exportedTrucks, ...bulkTrucks]
  const docs: GeneratedDoc[] = [...soDocs.slice(0, 12), ...truckDocs.slice(0, 12)]
  const next: CodeRow[] = []
  const sheetMetrics = new Map<string, { cartons: number; quantity: number; gross: number | null; net: number | null; cbm: number; cuft: number }>()
  try {
    if (generation !== getAuthenticationGeneration()) return []
    const sheets = await listLoadingSheets(factoryId, 'dk')
    for (const sheet of sheets.slice(0, 12)) {
      if (generation !== getAuthenticationGeneration()) return []
      const detail = await getLoadingSheet(factoryId, sheet.id)
      if (!isMappingSource(factoryId, detail)) continue
      for (const line of detail.lines ?? []) {
        const code = String(line.filingCode || '').trim()
        if (!code) continue
        const contract = String(line.contract || '').trim()
        const key = `${contract}|${code}`
        const cartons = Number(line.cartons) || 0
        const quantity = Number(line.quantity) || 0
        const grossPerCarton = shippingNumber(line.grossPerCarton) ?? rateFromTotal(line.grossWeight, cartons)
        const netPerCarton = shippingNumber(line.netPerCarton) ?? rateFromTotal(line.netWeight, cartons)
        sheetMetrics.set(key, { cartons, quantity, gross: grossPerCarton, net: netPerCarton, cbm: Number(line.cbm) || 0, cuft: Number((line as unknown as Record<string, unknown>).cuft) || 0 })
      }
    }
  } catch {
    // generated docs still provide a partial mapping when loading sheets are unavailable
  }
  for (const doc of docs) {
    if (generation !== getAuthenticationGeneration()) return []
    let detail
    try { detail = await getGeneratedDoc(factoryId, doc.id) } catch { continue }
    if (!isMappingSource(factoryId, detail)) continue
    const header = (detail.header ?? {}) as Record<string, unknown>
    const customer = header.tradingCompany || header.tradingHouse || header.customer || doc.brand_name || header.brandName || header.brandNote
    for (const line of detail.lines ?? []) {
      const row = line as Record<string, unknown>
      const code = String(row.filingCode || row.product_code || '').trim()
      if (!code) continue
      const metric = sheetMetrics.get(`${String(row.contract || row.contract_no || '').trim()}|${code}`)
      const cartons = Number(row.cartons) || metric?.cartons || 0
      const qty = Number(row.quantity) || metric?.quantity || 0
      const coefficient = Number(row.coefficient) || (cartons ? qty / cartons : 0)
      const perCarton = coefficient ? `${Math.round(coefficient * 100) / 100} 个` : '默认'
      const gross = shippingNumber(row.grossPerCarton) ?? metric?.gross ?? rateFromTotal(row.grossWeight, cartons)
      const net = shippingNumber(row.netPerCarton) ?? metric?.net ?? rateFromTotal(row.netWeight, cartons)
      const headerDate = String(header.sheetDate || header.etd || header.shipDate || '').slice(0, 10)
      const rowCbm = Number(row.cbm) || metric?.cbm || 0
      const transport = String(header.transportCompany || header.transport || '').trim()
      const trip = String(header.truckHead || header.vehicle || header.number || header.truckNo || header.truck_no || '').trim()
      const containerType = String(header.containerType || header.truckType || '').trim()
      const plate = String(header.plate || row.plate || '').trim()
      const containerNo = String(header.containerNo || row.containerNo || '').trim()
      const sealNo = String(header.sealNo || row.sealNo || '').trim()
      const mapping: CodeRow = {
        sourceFactoryId: factoryId,
        sourceDocId: doc.id,
        code,
        name: String(row.description || row.name || ''),
        date: headerDate || doc.created_at.slice(0, 10),
        contractNo: String(row.contract || row.contractNo || row.contract_no || header.contractNo || '-'),
        quantity: qty ? String(qty) : '-',
        cartons: cartons ? String(cartons) : '-',
        volume: rowCbm ? rowCbm.toFixed(3) : '-',
        cuft: rowCbm ? (rowCbm * 35.34).toFixed(3) : (metric?.cuft ? metric.cuft.toFixed(3) : '-'),
        country: String(row.country || header.destinationCountry || header.country || '-'),
        transport: transport || '-',
        containerMode: containerType ? '柜' : (trip ? 'T车' : '-'),
        trip: trip || '-',
        containerType: containerType || '-',
        plate: plate || '-',
        containerNo: containerNo || '-',
        sealNo: sealNo || '-',
        port: String(header.originPort || '-'),
        mode: String(header.truckType || header.containerType || '-'),
        po: String(row.customer_po || header.poNo || '-'),
        perCarton,
        category: String(row.category || '塑胶'),
        note: String(row.cartonMark || '-'),
        gross: gross !== null ? gross.toFixed(3) : '-',
        net: net !== null ? net.toFixed(3) : '-',
        source: doc.module === 'truck_export' ? '车表' : 'SO',
        customer: String(row.tradingCompany || row.tradingHouse || row.customer || customer || '').trim() || '—',
        status: '已同步',
        tone: 'blue',
      }
      const dims = readCartonDimensions(row.cartonDimensions ?? row)
      if (dims) {
        for (const { key, rawKey } of mappingDimensionFields) {
          if (dims[key] != null) mapping[key] = String(dims[key])
          if (dims[rawKey] != null) mapping[rawKey] = String(dims[rawKey])
        }
      }
      // Keep occurrences until the month / contract filter has run.
      next.push(mapping)
    }
  }
  return expandMappingRows(next)
}
