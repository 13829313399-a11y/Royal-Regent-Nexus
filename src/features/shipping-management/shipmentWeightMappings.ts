import { fetchMappingYear } from '@/api/shippingMail'
import { getAuthenticationGeneration } from '@/lib/authenticationGeneration'
import { isMappingSource, loadCustomRows, loadDeletedKeys, loadGeneratedMappingRows, legacyRowKey, rowKey, yearOptions, type CodeRow } from './shippingCodeMappings'
import { cartonCbmFromDimensions, mappedCartonDimensions, type CartonSizeOption } from './cartonDimensions'
import { CUBIC_FEET_PER_CBM } from './shipmentNumbers'

export type CartonWeights = { grossPerCarton: number | null; netPerCarton: number | null }
export type WeightOption = CartonWeights & { date: string; source: string }
type Entry = WeightOption & { code: string; key: string; legacyKey: string; size: CartonSizeOption | null }
export type WeightCatalog = { byCode: Map<string, WeightOption[]>; sizesByCode?: Map<string, CartonSizeOption[]>; incomplete: boolean }

function nonnegative(value: unknown) {
  if (value == null || String(value).trim() === '') return null
  const number = Number(value)
  return Number.isFinite(number) && number >= 0 ? number : null
}

function mappingSize(row: CodeRow): CartonSizeOption | null {
  let dimensions = mappedCartonDimensions(row)
  if (cartonCbmFromDimensions(dimensions) === null) {
    const cartons = nonnegative(row.cartons)
    const cuft = nonnegative(row.cuft)
    const volume = nonnegative(row.volume) || (cuft && cuft / CUBIC_FEET_PER_CBM)
    const sizeSheet = !!row.sizeSpecId || row.source === '尺码表'
    // A shipment without its original carton count does not identify a per-carton volume.
    const divisor = sizeSheet ? 1 : cartons
    if (volume && divisor) {
      dimensions = { ...dimensions, cbmPerCarton: volume / divisor }
    }
  }
  return dimensions && { dimensions, customer: row.customer, perCarton: row.perCarton }
}

function mappingEntries(rows: CodeRow[]): Entry[] {
  return rows.map(row => {
    return {
      code: String(row.code ?? '').trim(), key: rowKey(row), legacyKey: legacyRowKey(row), date: row.date || '', source: row.source,
      grossPerCarton: nonnegative(row.gross), netPerCarton: nonnegative(row.net), size: mappingSize(row),
    }
  })
}

// Reuse the compact mapping entries for the same factory and signed-in session.
const years = new Map<string, Promise<Entry[]>>()
function registrationWeights(factoryId: string, year: string) {
  const key = `${getAuthenticationGeneration()}:${factoryId}:${year}`
  let request = years.get(key)
  if (!request) {
    request = fetchMappingYear(factoryId, year).then(rows => mappingEntries(rows.filter(row => isMappingSource(factoryId, row)))).catch(error => {
      years.delete(key)
      throw error
    })
    years.set(key, request)
  }
  return request
}

const pending = new Map<string, Promise<WeightCatalog>>()
export function loadWeightCatalog(factoryId: string): Promise<WeightCatalog> {
  const key = `${getAuthenticationGeneration()}:${factoryId}`
  const existing = pending.get(key)
  if (existing) return existing
  const request = buildCatalog(factoryId).finally(() => pending.delete(key))
  pending.set(key, request)
  return request
}

async function buildCatalog(factoryId: string): Promise<WeightCatalog> {
  const sources = await Promise.allSettled([
    loadGeneratedMappingRows(factoryId).then(mappingEntries), ...yearOptions.map(year => registrationWeights(factoryId, year)),
  ])
  const deleted = new Set(loadDeletedKeys(factoryId))
  const byCode = new Map<string, WeightOption[]>()
  const sizesByCode = new Map<string, CartonSizeOption[]>()
  const sizeKeys = new Map<string, Set<string>>()
  const seen = new Set<string>()
  const batches = sources.flatMap(result => result.status === 'fulfilled' ? [result.value] : [])
  if (!batches.length || sources.some(result => result.status === 'rejected' && [401, 403].includes(result.reason?.response?.status))) {
    return { byCode, incomplete: true }
  }
  const customRows = loadCustomRows(factoryId)
  const customEntries = mappingEntries(customRows)
  const editedSizes = new Map(customEntries.filter((_, index) => customRows[index]?.overridesSource).map(entry => [entry.key, entry.size]))
  batches.push(customEntries)
  for (const entries of batches) {
    for (const entry of entries) {
      if (!entry.code || entry.code === '-' || entry.code === '—' || deleted.has(entry.key) || deleted.has(entry.legacyKey) || seen.has(entry.key)) continue
      seen.add(entry.key)
      const size = editedSizes.has(entry.key) ? editedSizes.get(entry.key) : entry.size
      if (size) {
        const key = JSON.stringify({
          ...size.dimensions, cbmPerCarton: size.dimensions.cbmPerCarton?.toPrecision(10),
        })
        const keys = sizeKeys.get(entry.code) ?? new Set<string>()
        if (!keys.has(key)) {
          keys.add(key)
          sizeKeys.set(entry.code, keys)
          sizesByCode.set(entry.code, [...(sizesByCode.get(entry.code) ?? []), size])
        }
      }
      if (entry.grossPerCarton === null && entry.netPerCarton === null) continue
      const matches = byCode.get(entry.code) ?? []
      const same = matches.find(pair => pair.grossPerCarton === entry.grossPerCarton && pair.netPerCarton === entry.netPerCarton)
      if (!same) {
        matches.push(entry)
        byCode.set(entry.code, matches)
      }
    }
  }
  return { byCode, sizesByCode, incomplete: sources.some(result => result.status === 'rejected') }
}
