import { computed, onScopeDispose, ref, shallowReactive, toRaw, watch } from 'vue'
import { loadWeightCatalog, type CartonWeights, type WeightCatalog, type WeightOption } from './shipmentWeightMappings'
import { roundShippingNumber, shippingNumber } from './shipmentNumbers'

type Line = CartonWeights & { filingCode: string; cartons: number | null; grossWeight?: number | null; netWeight?: number | null }
type Match = { code: string; options: WeightOption[]; manual?: boolean }
const emptyWeights: CartonWeights = { grossPerCarton: null, netPerCarton: null, cbmPerCarton: null, cuftPerCarton: null }

export function setShipmentWeights(line: Line, weights: CartonWeights) {
  const total = (value: unknown) => {
    const rate = shippingNumber(value)
    return line.cartons == null || rate === null ? null : roundShippingNumber(line.cartons * rate)
  }
  line.grossPerCarton = weights.grossPerCarton
  line.netPerCarton = weights.netPerCarton
  if ('grossWeight' in line) line.grossWeight = total(weights.grossPerCarton)
  if ('netWeight' in line) line.netWeight = total(weights.netPerCarton)
  const editable = line as unknown as Record<string, unknown>
  if (weights.cuftPerCarton != null && 'cartonVolume' in line) editable.cartonVolume = weights.cuftPerCarton
  if (weights.cbmPerCarton != null && 'cbm' in line && line.cartons != null) editable.cbm = line.cartons * weights.cbmPerCarton
}

export function useShipmentWeightMapping(factory: () => string, lines: () => readonly Line[]) {
  let matches = shallowReactive(new WeakMap<Line, Match>())
  let catalog: WeightCatalog | undefined
  let scope: string | undefined
  let generation = 0
  const loading = ref(false)
  const incomplete = ref(false)
  onScopeDispose(() => { ++generation })

  function resolve(line: Line, match: Match) {
    if (!catalog) return
    const options = catalog.byCode.get(match.code) ?? []
    matches.set(line, { ...match, options })
    if (!match.manual) setShipmentWeights(line, options.length === 1 ? options[0]! : emptyWeights)
  }

  async function load() {
    const current = ++generation
    loading.value = true
    try {
      const result = await loadWeightCatalog(factory())
      if (current !== generation) return
      catalog = result
      incomplete.value = result.incomplete
      for (const line of lines()) {
        const match = matches.get(line)
        if (match && match.code === line.filingCode.trim()) resolve(line, match)
      }
    } catch {
      if (current === generation) incomplete.value = true
    } finally {
      if (current === generation) loading.value = false
    }
  }

  watch(() => [factory(), lines().map(line => [line, line.filingCode?.trim() || ''] as const)] as const, ([factoryId, rows]) => {
    if (scope !== factoryId) {
      scope = factoryId
      ++generation
      catalog = undefined
      matches = shallowReactive(new WeakMap())
      loading.value = incomplete.value = false
    }
    if (!factoryId) return
    for (const [line, code] of rows) {
      if (matches.get(line)?.code === code) continue
      const match = { code, options: [] }
      matches.set(line, match)
      setShipmentWeights(line, emptyWeights)
      if (catalog && code) resolve(line, match)
    }
    if (rows.some(([, code]) => code) && !catalog && !loading.value && !incomplete.value) void load()
  }, { immediate: true })

  function manual(line: Line) {
    if (!scope) return
    const code = line.filingCode.trim()
    matches.set(line, { code, options: catalog?.byCode.get(code) ?? [], manual: true })
    setShipmentWeights(line, { grossPerCarton: shippingNumber(line.grossPerCarton), netPerCarton: shippingNumber(line.netPerCarton) })
  }

  function restore(savedLines: readonly Line[]) {
    for (const line of savedLines) {
      const code = line.filingCode?.trim() ?? ''
      matches.set(toRaw(line), { code, options: catalog?.byCode.get(code) ?? [], manual: true })
    }
  }
  function choose(line: Line, index: number) {
    const match = matches.get(line)
    const option = match?.options[index]
    if (!option || match?.code !== line.filingCode.trim()) return
    setShipmentWeights(line, option)
    matches.set(line, { ...match, manual: true })
  }
  return {
    pending: computed(() => loading.value && lines().some(line => line.filingCode?.trim() && !matches.get(line)?.manual)),
    options: (line: Line) => matches.get(line)?.options ?? [],
    unmatched: (line: Line) => !!line.filingCode?.trim() && !loading.value && !incomplete.value && matches.get(line)?.options.length === 0 && !matches.get(line)?.manual,
    incomplete, retry: load, manual, choose, restore,
  }
}
