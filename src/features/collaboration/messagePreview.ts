import type { Message } from '@/api/collaboration'
export function messagePreview(message?: Message | null) {
  if (!message) return '暂无消息'
  if (message.retracted_at) return '消息已撤回'
  if (message.body.trim()) return message.body.replace(/\s+/g, ' ').trim()
  if (message.reference) return message.reference.available ? message.reference.label : '该业务记录当前不可查看'
  const attachment = message.attachments[0]
  if (attachment) return attachment.mime.startsWith('image/') ? '图片' : '附件 · ' + attachment.filename
  return '附件'
}
