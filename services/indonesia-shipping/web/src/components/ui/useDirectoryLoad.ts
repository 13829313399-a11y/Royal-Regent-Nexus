import { onScopeDispose, ref, shallowRef } from 'vue'
export function useDirectoryLoad<T>(initial: T, read: () => Promise<T>) {
  const data = shallowRef<T>(initial),
    loading = ref(false),
    error = ref('')
  let generation = 0
  onScopeDispose(() => {
    generation++
  })
  async function refresh() {
    const ticket = ++generation
    loading.value = true
    error.value = ''
    try {
      const next = await read()
      if (ticket === generation) {
        data.value = next
        return next
      }
    } catch (e) {
      if (ticket === generation) error.value = e instanceof Error ? e.message : '读取资料失败'
    } finally {
      if (ticket === generation) loading.value = false
    }
  }
  return { data, loading, error, refresh }
}
