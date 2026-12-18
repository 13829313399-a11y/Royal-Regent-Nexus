import { computed, ref, watch, type Ref } from 'vue'
import { fabricReceivingApi, type ReceiptRollCheck, type ReceiptRollOrigin } from '@/api/fabricReceiving'
import { receiptNetQuantity, receiptQuantity, type ReceiptRow } from './receiptQuantities'

export function receiptRollIdentifiers(rows: ReceiptRow[]) {
  // Fully returned rolls have a difference record even without a stock batch.
  return rows.filter(row => (receiptQuantity(row.counted_quantity) ?? 0n) > 0n && receiptNetQuantity(row) !== undefined)
    .map(row => ({ dye_lot: row.dye_lot.trim(), roll_no: row.roll_no.trim() }))
}

export function useReceiptRollCheck(reference: Ref<string>, origins: Ref<ReceiptRollOrigin[]>) {
  const result = ref<ReceiptRollCheck>()
  const unavailable = ref(false)
  const key = computed(() => JSON.stringify([reference.value.trim(), origins.value]))
  let checkCurrent = async (): Promise<ReceiptRollCheck | undefined> => undefined
  watch(key, (_key, _previous, onCleanup) => {
    result.value = undefined
    unavailable.value = false
    const deliveryReference = reference.value.trim()
    const request = origins.value
    checkCurrent = async () => undefined
    if (!deliveryReference || !request.length) return

    const controller = new AbortController()
    let pending: Promise<ReceiptRollCheck | undefined> | undefined
    const start = () => pending ??= (async () => {
      try {
        const checked = await fabricReceivingApi.checkRolls(deliveryReference, request, controller.signal)
        if (controller.signal.aborted) return undefined
        result.value = checked
        return checked
      } catch {
        if (!controller.signal.aborted) unavailable.value = true
        return undefined
      }
    })()
    const timer = setTimeout(() => void start(), 200)
    checkCurrent = () => {
      clearTimeout(timer)
      return start()
    }
    onCleanup(() => {
      clearTimeout(timer)
      controller.abort()
    })
  }, { immediate: true })
  async function showNewDuplicatesBeforeSave() {
    // Leave the form open if this is the first time the warehouse keeper sees the match.
    return result.value ? false : Boolean((await checkCurrent())?.duplicates.length)
  }
  return { result, unavailable, showNewDuplicatesBeforeSave }
}
