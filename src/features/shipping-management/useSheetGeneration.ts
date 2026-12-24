import { onMounted, onScopeDispose, ref, watch } from 'vue'
import { getApiErrorMessageAsync } from '@/lib/http'
import { useShippingDownloadScope } from './useShippingHistoryDownload'

export function useSheetGeneration(getFactoryId: () => string, getDraft: () => object | null) {
  const capture = useShippingDownloadScope(getFactoryId)
  const filename = ref('')
  const failure = ref('')
  function clear() {
    filename.value = ''
    failure.value = ''
  }
  watch([getFactoryId, getDraft], clear, { flush: 'sync' })
  onMounted(() => window.addEventListener('auth-session-boundary-changed', clear))
  onScopeDispose(() => window.removeEventListener('auth-session-boundary-changed', clear))

  function begin() {
    clear()
    const scope = capture()
    const draft = getDraft()
    const isCurrent = () => scope.isCurrent() && draft === getDraft()
    async function fail(error: unknown) {
      const reason = await getApiErrorMessageAsync(error)
      if (isCurrent()) failure.value = `生成失败：${reason}`
    }
    return { factoryId: scope.factoryId, isCurrent, fail }
  }

  return { filename, failure, begin }
}
