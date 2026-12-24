import { shippingNumber } from './shipmentNumbers'
import { getGeneratedDoc, getLoadingSheet, listGeneratedDocs, listLoadingSheets, type GeneratedDoc } from '@/api/shippingMail'

export interface CodeRow {
  sourceFactoryId?: string
  sourceDocId?: string
  sizeSpecId?: string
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

export function legacyRowKey(row: CodeRow) {
  if (row.sizeSpecId) return `size-spec:${row.sizeSpecId}`
  return [row.date, row.contractNo, row.code, row.quantity, row.cartons, row.trip, row.containerNo, row.sealNo].join('|')
}

export function rowKey(row: CodeRow) {
  if (row.sizeSpecId) return legacyRowKey(row)
  return JSON.stringify([legacyRowKey(row), row.gross, row.net])
}

export function deletedMappingKey(factoryId: string) {
  // The original unqualified register belongs to Huaxing.
  return factoryId === 'huaxing' ? 'shipping-code-mapping-deleted' : `shipping-code-mapping-deleted:${factoryId}`
}

export function loadDeletedKeys(factoryId: string): string[] {
  if (typeof window === 'undefined' || !window.localStorage) return []
  try {
    return JSON.parse(window.localStorage.getItem(deletedMappingKey(factoryId)) || '[]') as string[]
  } catch {
    return []
  }
}

export function customMappingKey(factoryId: string) {
  return `shipping-code-mapping-imported:${factoryId}`
}

// Legacy rows have no marker and are only accepted from the requested site's own store or endpoint.
export function isMappingSource(factoryId: string, row: { sourceFactoryId?: unknown }) {
  return !!factoryId && (row.sourceFactoryId == null || row.sourceFactoryId === factoryId)
}

function readStoredRows(factoryId: string): CodeRow[] {
  const rows = JSON.parse(window.localStorage.getItem(customMappingKey(factoryId)) ?? '[]')
  if (!Array.isArray(rows)) throw new Error('无法读取原有货号映射')
  return rows
}

export function loadCustomRows(factoryId: string): CodeRow[] {
  if (typeof window === 'undefined' || !window.localStorage) return []
  try {
    return readStoredRows(factoryId).filter(row => isMappingSource(factoryId, row))
  } catch {
    return []
  }
}

export function writeCustomRows(factoryId: string, rows: CodeRow[]) {
  if (rows.some(row => !isMappingSource(factoryId, row))) throw new Error('货号映射来源厂区不一致')
  // Preserve, but never use, a conflicting historical row if the browser store was copied.
  const excluded = readStoredRows(factoryId).filter(row => !isMappingSource(factoryId, row))
  const local = rows.map(row => row.sourceFactoryId ? row : { ...row, sourceFactoryId: factoryId })
  window.localStorage.setItem(customMappingKey(factoryId), JSON.stringify([...local, ...excluded]))
}

export function saveImportedMappings(factoryId: string, incoming: CodeRow[]): number {
  if (!incoming.length) return 0
  if (incoming.some(row => !isMappingSource(factoryId, row))) throw new Error('货号映射来源厂区不一致，请在原厂区导入。')
  const key = customMappingKey(factoryId)
  // Read again after the upload. A failed read must never replace the saved
  // mappings or reintroduce a previously deleted specification.
  let added: CodeRow[]
  try {
    const existing = readStoredRows(factoryId).filter(row => isMappingSource(factoryId, row))
    const deleted: string[] = JSON.parse(window.localStorage.getItem(deletedMappingKey(factoryId)) ?? '[]')
    if (!Array.isArray(deleted)) throw new Error()
    const known = new Set([...deleted, ...existing.filter(row => row.sizeSpecId).map(rowKey)])
    added = incoming.filter(row => {
      if (!row.sizeSpecId) return true
      const id = rowKey(row)
      if (known.has(id)) return false
      known.add(id)
      return true
    })
    if (!added.length) return 0
    writeCustomRows(factoryId, [...added, ...existing])
  } catch {
    throw new Error('货号映射未保存，请检查浏览器存储空间或权限后重试。')
  }
  window.dispatchEvent(new StorageEvent('storage', { key }))
  return added.length
}

function rateFromTotal(total: unknown, cartons: number) {
  const kg = shippingNumber(total)
  return kg !== null && cartons > 0 ? kg / cartons : null
}

export async function loadGeneratedMappingRows(factoryId: string) {
  const [soDocs, exportedTrucks, bulkTrucks] = await Promise.all([
    listGeneratedDocs(factoryId, 'so'), listGeneratedDocs(factoryId, 'truck_export'), listGeneratedDocs(factoryId, 'truck_bulk'),
  ])
  const truckDocs = [...exportedTrucks, ...bulkTrucks]
  const docs: GeneratedDoc[] = [...soDocs.slice(0, 12), ...truckDocs.slice(0, 12)]
  const next: CodeRow[] = []
  const seen = new Set<string>()
  const sheetMetrics = new Map<string, { cartons: number; quantity: number; gross: number | null; net: number | null; cbm: number; cuft: number }>()
  try {
    const sheets = await listLoadingSheets(factoryId, 'dk')
    for (const sheet of sheets.slice(0, 12)) {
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
    let detail
    try { detail = await getGeneratedDoc(factoryId, doc.id) } catch { continue }
    if (!isMappingSource(factoryId, detail)) continue
    const header = (detail.header ?? {}) as Record<string, unknown>
    const customer = String(doc.brand_name || header.brandName || header.brandNote || '').trim() || '—'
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
      const key = JSON.stringify([code, row.description || row.name || '', perCarton, customer, gross, net])
      if (seen.has(key)) continue
      seen.add(key)
      const headerDate = String(header.sheetDate || header.etd || header.shipDate || '').slice(0, 10)
      const rowCbm = Number(row.cbm) || metric?.cbm || 0
      const transport = String(header.transportCompany || header.transport || '').trim()
      const trip = String(header.truckHead || header.vehicle || header.number || header.truckNo || header.truck_no || '').trim()
      const containerType = String(header.containerType || header.truckType || '').trim()
      const plate = String(header.plate || row.plate || '').trim()
      const containerNo = String(header.containerNo || row.containerNo || '').trim()
      const sealNo = String(header.sealNo || row.sealNo || '').trim()
      next.push({
        sourceFactoryId: factoryId,
        sourceDocId: doc.id,
        code,
        name: String(row.description || row.name || ''),
        date: headerDate || doc.created_at.slice(0, 10),
        contractNo: String(header.contractNo || row.contractNo || row.contract_no || '-'),
        quantity: qty ? String(qty) : '-',
        cartons: cartons ? String(cartons) : '-',
        volume: rowCbm ? rowCbm.toFixed(3) : '-',
        cuft: rowCbm ? (rowCbm * 35.34).toFixed(3) : (metric?.cuft ? metric.cuft.toFixed(3) : '-'),
        country: String(header.destinationCountry || header.country || row.country || '-'),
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
        customer,
        status: '已同步',
        tone: 'blue',
      })
    }
  }
  return next
}
