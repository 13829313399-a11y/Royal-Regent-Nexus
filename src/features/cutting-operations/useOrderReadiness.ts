import { shallowRef, watch } from 'vue'
import { materialApi } from './materialsApi'
import type { CuttingOrder } from './ordersApi'
import { orderHandling } from './orderHandling'

// Only the scheduling preview knows which signed lots can be used together.
// Check active orders with outstanding material work, never use warehouse stock as a receipt.
export function useOrderReadiness(source: () => CuttingOrder[], permitted: () => boolean) {
  const ready = shallowRef(new Set<CuttingOrder>())
  watch([source, permitted], ([rows, allowed], _, onCleanup) => {
    const result = ready.value = new Set<CuttingOrder>()
    if (!allowed) return
    let stopped = false
    onCleanup(() => { stopped = true })
    const queue = rows.filter(row => row.current?.data.bom && orderHandling(row).status === '已申请领料')
    async function read() {
      while (!stopped && queue.length) {
        const row = queue.shift()!
        try {
          const status = await materialApi.planSupply(row.line_id, row.current!.version, [])
          if (!stopped && status.tasks.order?.ready) {
            result.add(row)
            ready.value = new Set(result)
          }
        } catch {
          // Lack of preview access or a stale version must never imply readiness.
        }
      }
    }
    for (let i = 0, n = Math.min(3, queue.length); i < n; i++) void read()
  }, { immediate: true })
  return (row: CuttingOrder) => ready.value.has(row)
    ? { status: '已齐料', todo: '安排排期', ready: true } : { ...orderHandling(row), ready: false }
}
