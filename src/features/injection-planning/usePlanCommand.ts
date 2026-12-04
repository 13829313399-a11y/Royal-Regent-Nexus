import { ref } from 'vue'
import type { PlanningApi } from '@/api/injectionPlanning'
import { failure } from './dailyTypes'

export function usePlanCommand(api: PlanningApi) {
  const busy = ref(false),
    error = ref(''),
    responseStatus = ref<number>(),
    receipt = ref('')
  let last: { key: string; id: string } | undefined
  async function send<T extends { operation_id: string }>(path: string, data: Record<string, unknown>) {
    if (busy.value) return
    const key = JSON.stringify([path, data])
    if (last?.key !== key) last = { key, id: crypto.randomUUID() }
    busy.value = true
    responseStatus.value = undefined
    error.value = ''
    try {
      const result = await api.post<T>(path, {
        ...data,
        operation_id: last.id,
      })
      receipt.value = result.operation_id
      last = undefined
      return result
    } catch (e) {
      const status = (e as { response?: { status?: number } }).response?.status
      responseStatus.value = status
      if (!status || status >= 500) {
        try {
          const recovered = await api.get<T>('/commands/' + last!.id)
          receipt.value = recovered.operation_id
          last = undefined
          return recovered
        } catch {
          /* Keep the original operation ID for retry. */
        }
      }
      error.value = failure(e)
    } finally {
      busy.value = false
    }
  }
  return { busy, error, responseStatus, receipt, send }
}
export function shanghaiInput() {
  return new Date(Date.now() + 8 * 3600000).toISOString().slice(0, 16)
}
