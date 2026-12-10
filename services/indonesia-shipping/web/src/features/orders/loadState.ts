import { onScopeDispose, ref } from 'vue'
// Keep read failures visible until a newer request succeeds. Never replace an open draft on failure.
export function useLoadState() {
  const error = ref('')
  let sequence = 0
  onScopeDispose(() => {
    sequence++
  })
  function wrap<T>(read: () => Promise<T>) {
    return async () => {
      const current = ++sequence
      try {
        const value = await read()
        if (current === sequence) error.value = ''
        return value
      } catch (e) {
        if (current === sequence) error.value = e instanceof Error ? e.message : '连接未完成'
        throw e
      }
    }
  }
  return { error, wrap }
}
