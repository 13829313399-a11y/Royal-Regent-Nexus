import { onMounted, onScopeDispose, ref, shallowRef, watch } from 'vue'
import { shippingHistoryDownloadUrl } from '@/api/shippingDownload'
import { getAuthenticationGeneration } from '@/lib/authenticationGeneration'
import { saveShippingDownload, type ShippingDownloadModule, type ShippingDownloadReceipt } from './downloadBlob'

export function useShippingHistoryDownload(kind: Parameters<typeof shippingHistoryDownloadUrl>[0], getFactoryId: () => string) {
  const href = ref('')
  const receipt = shallowRef<ShippingDownloadReceipt>()
  let disposed = false
  function clearDownload() {
    href.value = ''
    receipt.value = undefined
  }
  onMounted(() => window.addEventListener('auth-session-boundary-changed', clearDownload))
  onScopeDispose(() => {
    disposed = true
    window.removeEventListener('auth-session-boundary-changed', clearDownload)
  })
  watch(getFactoryId, clearDownload, { flush: 'sync' })

  function prepareDownload(recordId?: string) {
    const factoryId = getFactoryId()
    const generation = getAuthenticationGeneration()
    const isCurrent = () => !disposed && getFactoryId() === factoryId && getAuthenticationGeneration() === generation
    href.value = recordId ? shippingHistoryDownloadUrl(kind, factoryId, recordId) : ''
    receipt.value = undefined
    return {
      factoryId,
      isCurrent,
      async save(blob: Blob, filename: string, module: ShippingDownloadModule) {
        const result = await saveShippingDownload(blob, filename, module, isCurrent)
        if (isCurrent()) receipt.value = result
        return result
      },
    }
  }

  return { href, receipt, prepareDownload, clearDownload }
}
