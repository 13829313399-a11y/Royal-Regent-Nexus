import type { Ref } from 'vue'
import { copyShippingDocuments } from '@/api/shippingMail'
import { getApiErrorMessageAsync } from '@/lib/http'
import { useShippingDownloadScope } from './useShippingHistoryDownload'

export function useShippingDocumentCopy(
  kind: 'loading' | 'truck',
  factory: () => string,
  busy: Ref<boolean>,
  message: Ref<string>,
  clearDownload: () => void,
) {
  const capture = useShippingDownloadScope(factory)
  return async (selection: string[]) => {
    if (busy.value || !selection.length) return
    const ids = [...new Set(selection)]
    const { factoryId, isCurrent } = capture()
    clearDownload()
    busy.value = true
    message.value = `正在复制 ${ids.length} 份文档…`
    try {
      const copied = await copyShippingDocuments(factoryId, kind, ids)
      if (copied !== ids.length) throw new Error('未能确认全部文件已复制，请重试。')
      message.value = `已复制 ${copied} 份 Excel 文档，可按 Ctrl+V 粘贴到文件夹或聊天窗口。`
    } catch (error) {
      message.value = `复制失败：${await getApiErrorMessageAsync(error)}`
    } finally {
      if (!isCurrent()) message.value = ''
      busy.value = false
    }
  }
}
