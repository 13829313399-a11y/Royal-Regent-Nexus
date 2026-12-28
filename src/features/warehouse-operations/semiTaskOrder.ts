import { computed, ref, watch } from 'vue'
import type { WarehouseDocument } from '@/api/warehouseOperations'

export const semiTaskOrders = [
  { id: 'party', label: '加工厂' },
  { id: 'production', label: '生产单' },
  { id: 'due', label: '应回日期' },
  { id: 'created', label: '开单日期' },
] as const
export type SemiTaskOrder = (typeof semiTaskOrders)[number]['id']

const chinese = new Intl.Collator('zh-CN', { numeric: true, sensitivity: 'base' })
function compareText(a?: string | null, b?: string | null) {
  if (!a || !b) return Number(!!b) - Number(!!a)
  return chinese.compare(a, b)
}

export function compareSemiTasks(order: SemiTaskOrder, a: WarehouseDocument, b: WarehouseDocument) {
  const party = () => compareText(a.data.counterparty, b.data.counterparty)
  const production = () => compareText(a.data.production_no, b.data.production_no)
  const due = () => compareText(a.data.due_date, b.data.due_date)
  const latest = () => b.business_date.localeCompare(a.business_date) || b.sequence - a.sequence
  // Same keys are used by the task list and by the picker. Empty due dates come last.
  const primary =
    order === 'due' ? due() : order === 'created' ? latest() : order === 'production' ? production() : party()
  return (
    primary ||
    party() ||
    production() ||
    due() ||
    latest() ||
    compareText(a.data.source_no, b.data.source_no) ||
    compareText(a.data.source_line, b.data.source_line) ||
    b.sequence - a.sequence
  )
}

export function useSemiTaskOrder(user: () => string | number | undefined | null) {
  const order = ref<SemiTaskOrder>('party')
  const pref = computed(() => (user() == null ? '' : 'warehouse.huakang-c.semi.task-order.' + user()))
  watch(
    pref,
    (key) => {
      let value: string | null = null
      try {
        if (key) value = localStorage.getItem(key)
      } catch {
        /* The desk works without personal preferences. */
      }
      order.value = semiTaskOrders.find((o) => o.id === value)?.id ?? 'party'
    },
    { immediate: true, flush: 'sync' },
  )
  watch(
    order,
    (value) => {
      try {
        if (pref.value) localStorage.setItem(pref.value, value)
      } catch {
        /* Memory only */
      }
    },
    { flush: 'sync' },
  )
  return order
}
