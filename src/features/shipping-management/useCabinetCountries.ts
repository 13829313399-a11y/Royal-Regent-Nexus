import { computed, ref, watch } from 'vue'
import { destinationCountryKey, SHIPPING_COUNTRY_OPTIONS } from './shippingCountryOptions'
import { useShippingOptionStorage } from './useShippingOptionStorage'

const presets = new Set(SHIPPING_COUNTRY_OPTIONS.map(destinationCountryKey))

export function useCabinetCountries(factoryId: () => string) {
  const { storageKey, readSaved, writeSaved } = useShippingOptionStorage(factoryId, () => 'destinationCountry')
  const unsaved = ref<string[]>([])
  const options = computed(() => [...unsaved.value, ...SHIPPING_COUNTRY_OPTIONS])
  const notice = computed(() => unsaved.value.length ? '部分目的国暂未保存到本机，重新打开菜单可重试。' : '')
  watch(storageKey, () => { unsaved.value = [] }, { flush: 'sync' })

  function collect(values: (string | undefined)[]) {
    const candidates = new Map<string, string>()
    for (const raw of [...unsaved.value, ...values]) {
      const name = raw?.trim().replace(/\s+/g, ' ')
      if (!name) continue
      const id = destinationCountryKey(name)
      if (id && !presets.has(id) && !candidates.has(id)) candidates.set(id, name)
    }
    if (!candidates.size) return
    try {
      const latest = readSaved()
      for (const id of latest.hidden) candidates.delete(id)
      for (const name of latest.added) candidates.delete(destinationCountryKey(name))
      if (candidates.size) writeSaved({ ...latest, added: [...candidates.values(), ...latest.added] })
      if (unsaved.value.length) unsaved.value = []
    } catch {
      // Keep this sheet usable without overwriting unavailable or malformed storage.
      unsaved.value = [...candidates.values()]
    }
  }

  return { options, notice, collect }
}
