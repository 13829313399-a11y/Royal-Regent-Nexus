import { computed, ref, watch, type ComputedRef } from 'vue'
export function usePageRows<T>(rows: ComputedRef<T[]>, initialSize = 50) {
  const page = ref(1),
    pageSize = ref(initialSize)
  watch(
    [rows, pageSize],
    () => {
      page.value = Math.max(1, Math.min(page.value, Math.ceil(rows.value.length / pageSize.value)))
    },
    { flush: 'sync' },
  )
  const visible = computed(() => rows.value.slice((page.value - 1) * pageSize.value, page.value * pageSize.value))
  return { page, pageSize, visible }
}
