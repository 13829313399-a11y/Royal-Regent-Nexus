import { fetchMappingYear } from '@/api/shippingMail'
import { getAuthenticationGeneration } from '@/lib/authenticationGeneration'
import { loadCustomRows, loadDeletedKeys, loadGeneratedMappingRows, legacyRowKey, rowKey, yearOptions, type CodeRow } from './shippingCodeMappings'

export type CartonWeights = { grossPerCarton: number | null; netPerCarton: number | null; cbmPerCarton?: number | null; cuftPerCarton?: number | null }
export type WeightOption = CartonWeights & { date: string; source: string }
type Entry = WeightOption & { code: string; key: string; legacyKey: string }
export type WeightCatalog = { byCode: Map<string, WeightOption[]>; incomplete: boolean }

function kilos(value: unknown) {
  if (value == null || String(value).trim() === '') return null
  const kg = Number(value)
  return Number.isFinite(kg) && kg >= 0 ? kg : null
}

function weightEntries(rows: CodeRow[]): Entry[] {
  return rows.map(row => {
    const cartons = kilos(row.cartons)
    const volume = kilos(row.volume)
    const cuft = kilos(row.cuft)
    return {
      code: String(row.code ?? '').trim(), key: rowKey(row), legacyKey: legacyRowKey(row), date: row.date || '', source: row.source,
      grossPerCarton: kilos(row.gross), netPerCarton: kilos(row.net),
      cbmPerCarton: volume === null ? null : (cartons && cartons > 0 ? volume / cartons : volume),
      cuftPerCarton: cuft === null ? null : (cartons && cartons > 0 ? cuft / cartons : cuft),
    }
  })
}

// Reuse only the compact weight fields for the same factory and signed-in session.
const years = new Map<string, Promise<Entry[]>>()
function registrationWeights(factoryId: string, year: string) {
  const key = `${getAuthenticationGeneration()}:${factoryId}:${year}`
  let request = years.get(key)
  if (!request) {
    request = fetchMappingYear(factoryId, year).then(weightEntries).catch(error => {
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
    loadGeneratedMappingRows(factoryId).then(weightEntries), ...yearOptions.map(year => registrationWeights(factoryId, year)),
  ])
  const deleted = new Set(loadDeletedKeys(factoryId))
  const byCode = new Map<string, WeightOption[]>()
  const seen = new Set<string>()
  const batches = sources.flatMap(result => result.status === 'fulfilled' ? [result.value] : [])
  if (!batches.length || sources.some(result => result.status === 'rejected' && [401, 403].includes(result.reason?.response?.status))) {
    return { byCode, incomplete: true }
  }
  batches.push(weightEntries(loadCustomRows(factoryId)))
  for (const entries of batches) {
    for (const entry of entries) {
      if (!entry.code || entry.code === '-' || entry.code === '—' || deleted.has(entry.key) || deleted.has(entry.legacyKey) || seen.has(entry.key)) continue
      seen.add(entry.key)
      if (entry.grossPerCarton === null && entry.netPerCarton === null) continue
      const matches = byCode.get(entry.code) ?? []
      const same = matches.find(pair => pair.grossPerCarton === entry.grossPerCarton && pair.netPerCarton === entry.netPerCarton)
      if (!same) {
        matches.push(entry)
        byCode.set(entry.code, matches)
      }
    }
  }
  return { byCode, incomplete: sources.some(result => result.status === 'rejected') }
}
