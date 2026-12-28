import { computed, onBeforeUnmount, ref } from 'vue'
import { getApiErrorMessage, http } from '@/lib/http'
import type { ThreeDSchedule } from '@/types/threeDPrinting'

export interface MachineAdvice {
  schedule_id: string
  schedule: ThreeDSchedule
  machine_no: number | null
  assigned: boolean
  product_name: string
  quantity: number
  due_date: string
  reason: string
  eta?: string
  late?: boolean
  warnings?: string[]
}

export function useScheduleAdvice() {
  const advice = ref<MachineAdvice[]>([])
  const adviceError = ref(''), notice = ref(''), calculating = ref(false)
  const suggestions = computed(() => new Map(advice.value.map(item => [item.schedule_id, item])))
  let version = 0
  onBeforeUnmount(() => { version++ })
  async function refreshAdvice() {
    const current = ++version
    calculating.value = true
    adviceError.value = notice.value = ''
    advice.value = []
    try {
      const { data } = await http.get<{ items: MachineAdvice[]; notice?: string; blocked_reason?: string }>(
        '/three-d-printing/operations/recommendations',
      )
      if (current !== version) return
      advice.value = data.items
      notice.value = data.notice || data.blocked_reason || ''
    } catch (error) {
      if (current === version) adviceError.value = getApiErrorMessage(error)
    } finally {
      if (current === version) calculating.value = false
    }
  }
  return { advice, adviceError, notice, suggestions, calculating, refreshAdvice }
}

// The queue and the recommendation service are read separately. Do not
// present a recommendation for an older version of the plan next to a new one.
export function adviceFor(schedule: ThreeDSchedule, byId: Map<string, MachineAdvice>) {
  const item = byId.get(schedule.id)
  return schedule.status === 'pending' && item?.schedule?.revision === schedule.revision &&
    item.schedule.id === schedule.id ? item : undefined
}
