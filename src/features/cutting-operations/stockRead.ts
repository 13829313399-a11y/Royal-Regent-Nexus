import { nextTick, onBeforeUnmount, onMounted, ref, shallowRef } from 'vue'
import { getAuthenticationGeneration } from '@/lib/authenticationGeneration'
import { formatBusinessDateTime } from '@/lib/dateTime'
import { errorMessage } from './api'
import { trackReadFocus } from './readFocus'

export function stockReadDenied(error: unknown) {
  const status = (error as { response?: { status?: number } })?.response?.status
  return status === 401 || status === 403
}

export function useStockRead<Target, Result>(
  fetch: (target: Target) => Promise<{ target: Target; value: Result }>,
  onSuccess: (target: Target) => void,
  focusResult: () => void,
) {
  const result = shallowRef<Result>()
  const failed = shallowRef<Target>()
  const error = ref(''), readAt = ref(''), busy = ref(false)
  const retryButton = ref<HTMLButtonElement>()
  let generation = 0
  let focus: ReturnType<typeof trackReadFocus>

  function cancel() {
    generation++
    focus?.cancel()
    busy.value = false
  }
  function clear() {
    cancel()
    result.value = undefined
    failed.value = undefined
    error.value = ''
    readAt.value = ''
  }
  async function read(target: Target, event?: Event) {
    focus?.cancel()
    const intent = focus = trackReadFocus(event)
    const ticket = ++generation, session = getAuthenticationGeneration()
    const current = () => ticket === generation && session === getAuthenticationGeneration()
    busy.value = true
    try {
      const loaded = await fetch(target)
      if (!current()) return
      result.value = loaded.value
      failed.value = undefined
      error.value = ''
      readAt.value = formatBusinessDateTime(new Date().toISOString(), { includeSeconds: true })
      onSuccess(loaded.target)
    } catch (cause) {
      if (!current()) return
      if (stockReadDenied(cause)) {
        clear()
        error.value = errorMessage(cause)
        window.dispatchEvent(new Event('cutting-authorization-recheck'))
      } else {
        failed.value = target
        error.value = errorMessage(cause)
      }
    } finally {
      if (current()) {
        busy.value = false
        await nextTick()
      }
      if (intent?.finish() && current()) {
        if (failed.value !== undefined) retryButton.value?.focus()
        else if (result.value !== undefined) focusResult()
      }
    }
  }
  onMounted(() => window.addEventListener('auth-session-boundary-changed', clear))
  onBeforeUnmount(() => {
    window.removeEventListener('auth-session-boundary-changed', clear)
    cancel()
  })
  return { result, readAt, failed, error, busy, retryButton, read, cancel, clear }
}
