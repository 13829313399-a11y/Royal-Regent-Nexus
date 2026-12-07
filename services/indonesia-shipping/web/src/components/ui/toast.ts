import { shallowRef } from 'vue'

type Tone = 'success' | 'info' | 'warning' | 'error'
interface Notice {
  id: number
  key?: string
  tone: Tone
  text: string
}
export const notices = shallowRef<readonly Notice[]>([])
let serial = 0
const timers = new Map<number, ReturnType<typeof setTimeout>>()
export function dismissToast(id: number) {
  clearTimeout(timers.get(id))
  timers.delete(id)
  notices.value = notices.value.filter((n) => n.id !== id)
}
function show(tone: Tone, text: string, key?: string) {
  const existing = key && notices.value.find((n) => n.key === key)
  if (existing) dismissToast(existing.id)
  if (notices.value.length >= 4) dismissToast(notices.value[0].id)
  const id = ++serial
  notices.value = [...notices.value, { id, key, tone, text }]
  timers.set(
    id,
    setTimeout(() => dismissToast(id), tone === 'error' ? 7500 : 4500),
  )
}
export const toast = {
  error: (text: string, key?: string) => show('error', text, key),
  warning: (text: string) => show('warning', text),
  success: (text: string) => show('success', text),
  info: (text: string) => show('info', text),
}
