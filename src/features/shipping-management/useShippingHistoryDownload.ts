import { onMounted, onScopeDispose, ref, shallowRef, watch } from 'vue'
import { shippingHistoryDownloadUrl } from '@/api/shippingDownload'
import { getAuthenticationGeneration } from '@/lib/authenticationGeneration'
import { saveShippingDownload, type ShippingDownloadModule, type ShippingDownloadReceipt } from './downloadBlob'

export function useShippingDownloadScope(getFactoryId: () => string) {
  let revision = 0
  watch(getFactoryId, () => { revision++ }, { flush: 'sync' })
  onScopeDispose(() => { revision++ })
  return () => {
    const factoryId = getFactoryId()
    const current = revision
    const generation = getAuthenticationGeneration()
    const isCurrent = () => current === revision && getFactoryId() === factoryId && generation === getAuthenticationGeneration()
    return { factoryId, isCurrent }
  }
}

export function useShippingHistoryDownload(kind: Parameters<typeof shippingHistoryDownloadUrl>[0], getFactoryId: () => string) {
  const href = ref('')
  const receipt = shallowRef<ShippingDownloadReceipt>()
  const capture = useShippingDownloadScope(getFactoryId)
  function clearDownload() {
    href.value = ''
    receipt.value = undefined
  }
  onMounted(() => window.addEventListener('auth-session-boundary-changed', clearDownload))
  onScopeDispose(() => {
    window.removeEventListener('auth-session-boundary-changed', clearDownload)
  })
  watch(getFactoryId, clearDownload, { flush: 'sync' })

  function prepareDownload(recordId?: string, historyKind = kind) {
    const { factoryId, isCurrent } = capture()
    href.value = recordId ? shippingHistoryDownloadUrl(historyKind, factoryId, recordId) : ''
    receipt.value = undefined
    return {
      factoryId,
      isCurrent,
      async save(blob: Blob, filename: string, module: ShippingDownloadModule) {
        const result = await saveShippingDownload(blob, filename, module, factoryId, isCurrent)
        if (isCurrent()) receipt.value = result
        return result
      },
    }
  }

  return { href, receipt, prepareDownload, clearDownload }
}
