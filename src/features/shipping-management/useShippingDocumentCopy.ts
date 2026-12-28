import { onDeactivated, ref, watch, type Ref } from 'vue'
import { copyShippingDocuments } from '@/api/shippingMail'
import { getApiErrorMessageAsync } from '@/lib/http'
import { useShippingDownloadScope } from './useShippingHistoryDownload'
import { CopyAssistantError, copyWithAssistant, isLocalShippingPage } from './shippingCopyAssistant'

export function useShippingDocumentCopy(
  kind: 'loading' | 'truck',
  factory: () => string,
  busy: Ref<boolean>,
  message: Ref<string>,
  clearDownload: () => void,
) {
  const capture = useShippingDownloadScope(factory)
  const copySetup = ref('')
  let view = 0
  onDeactivated(() => { view++; copySetup.value = '' })
  watch(factory, () => { copySetup.value = '' })
  async function copyDocuments(selection: string[]) {
    if (busy.value || !selection.length) return
    const ids = [...new Set(selection)]
    const scope = capture()
    const factoryId = scope.factoryId
    const fromView = view
    const isCurrent = () => view === fromView && scope.isCurrent()
    clearDownload()
    copySetup.value = ''
    busy.value = true
    message.value = `正在复制 ${ids.length} 份文档…`
    try {
      if (ids.length > 100) throw new Error('每次最多复制 100 份文档，请分批选择。')
      const copied = isLocalShippingPage()
        ? await copyShippingDocuments(factoryId, kind, ids)
        : await copyWithAssistant(kind, factoryId, ids, isCurrent)
      if (copied !== ids.length) throw new Error('未能确认全部文件已复制，请重试。')
      message.value = `已复制 ${copied} 份 Excel 文档，可按 Ctrl+V 粘贴到文件夹或聊天窗口。`
    } catch (error) {
      if (error instanceof CopyAssistantError) {
        if (isCurrent()) copySetup.value = error.message
        message.value = ''
      } else {
        message.value = `复制失败：${await getApiErrorMessageAsync(error)}`
      }
    } finally {
      if (!isCurrent()) message.value = ''
      busy.value = false
    }
  }
  return { copyDocuments, copySetup }
}
