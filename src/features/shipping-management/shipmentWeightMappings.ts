import { fetchMappingYear } from '@/api/shippingMail'
import { getAuthenticationGeneration } from '@/lib/authenticationGeneration'
import {
  distinctMappings, expandMappingRows, isMappingSource, loadCustomRows, loadDeletedKeys, loadGeneratedMappingRows,
  mappingCartonVolume, mappingIdentity, yearOptions, type CodeRow,
} from './shippingCodeMappings'
import { cartonCbmFromDimensions, mappedCartonDimensions, type CartonSizeOption } from './cartonDimensions'

export type CartonWeights = { grossPerCarton: number | null; netPerCarton: number | null }
export type WeightOption = CartonWeights & { date: string; source: string }
type ProductInfo = { name?: string | null; packing?: number | null }
type Entry = WeightOption & ProductInfo & ReturnType<typeof mappingIdentity> & { code: string; size: CartonSizeOption | null }
export type WeightCatalog = {
  byCode: Map<string, WeightOption[]>
  sizesByCode?: Map<string, CartonSizeOption[]>
  productsByCode?: Map<string, ProductInfo>
  incomplete: boolean
}

function nonnegative(value: unknown) {
  if (value == null || String(value).trim() === '') return null
  const number = Number(value)
  return Number.isFinite(number) && number >= 0 ? number : null
}

function mappingSize(row: CodeRow): CartonSizeOption | null {
  let dimensions = mappedCartonDimensions(row)
  if (cartonCbmFromDimensions(dimensions) === null) {
    const cbmPerCarton = mappingCartonVolume(row)
    if (cbmPerCarton) dimensions = { ...dimensions, cbmPerCarton }
  }
  return dimensions && { dimensions, customer: row.customer, perCarton: row.perCarton }
}

function mappingEntries(rows: CodeRow[]): Entry[] {
  return expandMappingRows(rows).map(row => {
    const packing = String(row.perCarton ?? '').trim().match(/^(\d+(?:\.\d+)?)\s*(?:个|件|pcs?)?$/i)
    return {
      name: String(row.name ?? '').trim().replace(/^[-—]$/, ''), packing: packing ? Number(packing[1]) : undefined,
      code: String(row.code ?? '').trim(), ...mappingIdentity(row), date: row.date || '', source: row.source,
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
  const productsByCode = new Map<string, ProductInfo>()
  const sizeKeys = new Map<string, Set<string>>()
  const batches = sources.flatMap(result => result.status === 'fulfilled' ? [result.value] : [])
  if (!batches.length || sources.some(result => result.status === 'rejected' && [401, 403].includes(result.reason?.response?.status))) {
    return { byCode, incomplete: true }
  }
  const custom = mappingEntries(loadCustomRows(factoryId))
  // Distinct historical volume estimates still need to be offered to the operator.
  const volumeChoice = (entry: Entry) => entry.key + '|' + (entry.size?.dimensions.cbmPerCarton ?? '')
  for (const entry of distinctMappings(batches, custom, deleted, { groupBy: volumeChoice })) {
    if (!entry.code || entry.code === '-' || entry.code === '—') continue
    // A conflict stays unresolved even if a later registration happens to agree.
    const info = productsByCode.get(entry.code) ?? {}
    if (entry.name) info.name = info.name === undefined || info.name === entry.name ? entry.name : null
    if (entry.packing) info.packing = info.packing === undefined || info.packing === entry.packing ? entry.packing : null
    productsByCode.set(entry.code, info)
    const size = entry.size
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
  return { byCode, sizesByCode, productsByCode, incomplete: sources.some(result => result.status === 'rejected') }
}
