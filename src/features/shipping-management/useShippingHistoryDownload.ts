import { onMounted, onScopeDispose, ref, watch } from 'vue'
import { shippingHistoryDownloadUrl } from '@/api/shippingDownload'
import { getAuthenticationGeneration } from '@/lib/authenticationGeneration'

export function useShippingHistoryDownload(kind: Parameters<typeof shippingHistoryDownloadUrl>[0], getFactoryId: () => string) {
  const href = ref('')
  let disposed = false
  function clearLink() { href.value = '' }
  onMounted(() => window.addEventListener('auth-session-boundary-changed', clearLink))
  onScopeDispose(() => {
    disposed = true
    window.removeEventListener('auth-session-boundary-changed', clearLink)
  })
  watch(getFactoryId, clearLink, { flush: 'sync' })

  function prepareDownload(recordId?: string) {
    const factoryId = getFactoryId()
    const generation = getAuthenticationGeneration()
    href.value = recordId ? shippingHistoryDownloadUrl(kind, factoryId, recordId) : ''
    return {
      factoryId,
      isCurrent: () => !disposed && getFactoryId() === factoryId && getAuthenticationGeneration() === generation,
    }
  }

  return { href, prepareDownload }
}
