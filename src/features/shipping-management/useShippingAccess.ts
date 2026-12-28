import { computed } from 'vue'
import { useAuthStore } from '@/stores/auth'

// Match the API's read prerequisite for all actions, including writes to
// browser-only mappings that never make a separate authorization request.
export function useShippingAccess(factoryId: () => string) {
  const auth = useAuthStore()
  const canRead = computed(() => auth.can('shipping:read', factoryId()))
  const canImport = computed(() => canRead.value && auth.can('shipping:import', factoryId()))
  const canConfirm = computed(() => canRead.value && auth.can('shipping:confirm', factoryId()))
  const canWriteAt = (id: string) => auth.can('shipping:read', id) && auth.can('shipping:write', id)
  const canWrite = computed(() => canWriteAt(factoryId()))
  const summary = computed(() => {
    if (!canRead.value) return ''
    if (canImport.value && canConfirm.value && canWrite.value) return '全部操作'
    return ['查看', canImport.value && '导入', canConfirm.value && '确认', canWrite.value && '维护']
      .filter(Boolean).join('、')
  })
  return { canImport, canConfirm, canWrite, canWriteAt, summary }
}
