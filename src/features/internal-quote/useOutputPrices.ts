import { computed, ref, watch } from 'vue'
import { internalQuoteApi, type ApiInternalQuoteSeriesRow } from '@/api/internalQuote'
import { getApiErrorMessage } from '@/lib/http'

interface Selection { id: string; revision?: number }

// Reuse the overview's permission checks, frozen snapshots and currency precision.
export function useOutputPrices(anchor: () => string, selections: () => Selection[]) {
  const prices = ref<ApiInternalQuoteSeriesRow[]>([])
  const checking = ref(false)
  const error = ref('')
  const byId = computed(() => new Map(prices.value.map(row => [row.quote_id, row])))
  watch([anchor, selections], async ([id, items], previous, onCleanup) => {
    let active = true
    onCleanup(() => { active = false })
    const known = previous[0] === id ? byId.value : new Map<string, ApiInternalQuoteSeriesRow>()
    prices.value = []
    error.value = ''
    checking.value = false
    if (!id || !items.length || items.some(item => !item.id || !item.revision)) return
    checking.value = true
    try {
      const missing = items.filter(item => known.get(item.id)?.header_revision !== item.revision)
      const rows = missing.length === items.length && items.length > 1
        ? await internalQuoteApi.seriesOverview(id)
        : []
      if (!active) return
      const merged = new Map([...known, ...rows.map(row => [row.quote_id, row] as const)])
      const selected = await Promise.all(items.map(async item => {
        const row = merged.get(item.id) ?? (await internalQuoteApi.seriesOverview(item.id, true))[0]
        if (!row || row.quote_id !== item.id || row.header_revision !== item.revision) {
          throw new Error('报价已变化，请重新读取并核对本次版本。')
        }
        return row
      }))
      if (active) prices.value = selected
    } catch (cause) {
      if (active) error.value = getApiErrorMessage(cause)
    } finally {
      if (active) checking.value = false
    }
  }, { immediate: true })
  function description(id: string) {
    const row = byId.value.get(id)
    if (!row) return ''
    if (row.blockers.length) return row.blockers.map(item => item.reason).join('、')
    const freight = row.region_code === 'indonesia' ? ' · 运费 HKD ' + row.indonesia_freight_hkd + '/件' : ''
    const difference = row.difference_usd == null ? ''
      : Number(row.difference_usd) > 0 ? ' · 超目标 USD ' + row.difference_usd : ' · 达标'
    return '报价 USD ' + row.quote_usd + ' · 目标 ' + (row.target_text || '无') + difference + freight
  }
  return { checking, error, description }
}
