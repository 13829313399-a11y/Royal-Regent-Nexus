import { onDeactivated, onScopeDispose, shallowRef, watch } from 'vue'
import type { WorkbookPreviewSheet } from '@/api/shippingMail'
import { getApiErrorMessageAsync } from '@/lib/http'

interface WorkbookPreview {
  filename?: string
  sheets?: WorkbookPreviewSheet[]
}

interface PreviewState<T> {
  record: T
  filename: string
  sheets: WorkbookPreviewSheet[]
  loading: boolean
  error: string
}

export function useShippingWorkbookPreview<T>(factoryId: () => string) {
  const preview = shallowRef<PreviewState<T> | null>(null)

  function closePreview() {
    preview.value = null
  }

  watch(factoryId, closePreview, { flush: 'sync' })
  onDeactivated(closePreview)
  onScopeDispose(closePreview)

  async function showPreview(
    record: T,
    filename: string,
    load: () => Promise<WorkbookPreview>,
    markViewed?: () => void,
  ) {
    const pending = { record, filename, sheets: [], loading: true, error: '' }
    preview.value = pending
    try {
      const result = await load()
      if (preview.value !== pending) return
      preview.value = { ...pending, filename: result.filename || filename, sheets: result.sheets ?? [], loading: false }
    } catch (error) {
      if (preview.value !== pending) return
      const message = await getApiErrorMessageAsync(error)
      if (preview.value === pending) {
        preview.value = { ...pending, loading: false, error: '打开失败：' + message }
      }
      return
    }
    markViewed?.()
  }

  return { preview, showPreview, closePreview }
}
