import { computed, onScopeDispose, ref, shallowReactive, shallowRef, toRaw, watch } from 'vue'
import { loadWeightCatalog, type CartonWeights, type WeightCatalog, type WeightOption } from './shipmentWeightMappings'
import { roundShippingNumber, shippingNumber } from './shipmentNumbers'
import { cartonCbmFromDimensions, cartonCbmFromSpecification, type CartonDimensions, type CartonSizeOption } from './cartonDimensions'

type Line = CartonWeights & { filingCode: string; cartons: number | null; cartonDimensions?: CartonDimensions | null; grossWeight?: number | null; netWeight?: number | null }
type Match = { code: string; options: WeightOption[]; manual?: boolean }
const emptyWeights: CartonWeights = { grossPerCarton: null, netPerCarton: null }

export function setShipmentWeights(line: Line, weights: CartonWeights) {
  const total = (value: unknown) => {
    const rate = shippingNumber(value)
    return line.cartons == null || rate === null ? null : roundShippingNumber(line.cartons * rate)
  }
  line.grossPerCarton = weights.grossPerCarton
  line.netPerCarton = weights.netPerCarton
  if ('grossWeight' in line) line.grossWeight = total(weights.grossPerCarton)
  if ('netWeight' in line) line.netWeight = total(weights.netPerCarton)
}

export function useShipmentWeightMapping(factory: () => string, lines: () => readonly Line[]) {
  let matches = shallowReactive(new WeakMap<Line, Match>())
  const catalog = shallowRef<WeightCatalog>()
  let scope: string | undefined
  let generation = 0
  const loading = ref(false)
  const incomplete = ref(false)
  onScopeDispose(() => { ++generation })

  function resolve(line: Line, match: Match) {
    if (!catalog.value) return
    const options = catalog.value.byCode.get(match.code) ?? []
    matches.set(line, { ...match, options })
    if (!match.manual) setShipmentWeights(line, options.length === 1 ? options[0]! : emptyWeights)
    if (!catalog.value.incomplete && line.cartonDimensions === undefined) {
      const sizes = catalog.value.sizesByCode?.get(match.code) ?? []
      const measured = sizes.filter(size => cartonCbmFromDimensions(size.dimensions) !== null)
      const withVolume = measured.length ? measured : sizes.filter(size => cartonCbmFromSpecification(size.dimensions) !== null)
      const candidates = withVolume.length ? withVolume : sizes
      if (candidates.length === 1) line.cartonDimensions = { ...candidates[0]!.dimensions }
    }
  }

  async function load() {
    const current = ++generation
    loading.value = true
    try {
      const result = await loadWeightCatalog(factory())
      if (current !== generation) return
      catalog.value = result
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
      // A reused line must not keep the previous site's dimensions or manual weights.
      for (const [line] of rows) {
        if (!matches.has(line)) continue
        delete line.cartonDimensions
        setShipmentWeights(line, emptyWeights)
      }
      scope = factoryId
      ++generation
      catalog.value = undefined
      matches = shallowReactive(new WeakMap())
      loading.value = incomplete.value = false
    }
    if (!factoryId) return
    for (const [line, code] of rows) {
      const previous = matches.get(line)
      if (previous?.code === code) continue
      if (previous?.code) delete line.cartonDimensions
      const match = { code, options: [] }
      matches.set(line, match)
      setShipmentWeights(line, emptyWeights)
      if (catalog.value && code) resolve(line, match)
    }
    if (rows.some(([, code]) => code) && !catalog.value && !loading.value && !incomplete.value) void load()
  }, { immediate: true })

  function manual(line: Line) {
    if (!scope) return
    const code = line.filingCode.trim()
    matches.set(line, { code, options: catalog.value?.byCode.get(code) ?? [], manual: true })
    setShipmentWeights(line, { grossPerCarton: shippingNumber(line.grossPerCarton), netPerCarton: shippingNumber(line.netPerCarton) })
  }

  function restore(savedLines: readonly Line[]) {
    for (const line of savedLines) {
      const code = line.filingCode?.trim() ?? ''
      line.cartonDimensions ??= null
      matches.set(toRaw(line), { code, options: catalog.value?.byCode.get(code) ?? [], manual: true })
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
    sizes: (line: Line): CartonSizeOption[] => catalog.value?.sizesByCode?.get(line.filingCode.trim()) ?? [],
    loading,
    unmatched: (line: Line) => !!line.filingCode?.trim() && !loading.value && !incomplete.value && matches.get(line)?.options.length === 0 && !matches.get(line)?.manual,
    incomplete, retry: load, manual, choose, restore,
  }
}
