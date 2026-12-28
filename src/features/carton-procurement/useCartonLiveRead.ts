import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { http } from '@/lib/http'

interface WatchOptions {
  factory: () => string
  scope: () => string
  revision: () => string | undefined
  blocked: () => boolean
  // Fetch first, then commit only after rechecking the viewer, filters and editor.
  load: (signal: AbortSignal) => Promise<() => void>
  denied: () => void
}

export function useCartonLiveRead(options: WatchOptions) {
  const notice = ref('')
  let timer: ReturnType<typeof setTimeout> | undefined
  let active: AbortController | undefined
  let mounted = false
  let pending = false
  let failures = 0
  const visible = () => mounted && !document.hidden && navigator.onLine !== false
  const protectedInput = () => options.blocked() ||
    !!document.querySelector('dialog[open], [role="dialog"]:not([hidden]), [aria-modal="true"]') ||
    !!document.activeElement?.matches('input:not([type=checkbox]):not([readonly]), textarea, [contenteditable=true]')

  function cancel() {
    clearTimeout(timer)
    active?.abort()
    active = undefined
  }

  function schedule(delay = 15000) {
    clearTimeout(timer)
    if (visible() && options.revision() && !active) timer = setTimeout(check, delay)
  }

  function defer() {
    pending = true
    notice.value = '数据有更新，结束当前操作或取消勾选后自动刷新。'
  }

  async function check() {
    const revision = options.revision()
    if (!visible() || !revision || active) return
    const factory = options.factory()
    const scope = options.scope()
    const controller = new AbortController()
    const signal = controller.signal
    active = controller
    const current = () => !signal.aborted && visible() && factory === options.factory() &&
      scope === options.scope() && revision === options.revision()
    try {
      const response = await http.get<{ revision: string }>('/carton-procurement/schedule-summary/revision', {
        params: { factory_id: factory }, signal, timeout: 10000,
      })
      if (!current()) return
      if (!response.data.revision) throw new Error('缺少排期版本')
      if (response.data.revision === revision) {
        failures = 0
        pending = false
        notice.value = ''
        return
      }
      if (protectedInput()) return defer()
      const apply = await options.load(signal)
      if (!current()) return
      if (protectedInput()) return defer()
      apply()
      failures = 0
      pending = false
      notice.value = ''
    } catch (error) {
      if (!current()) return
      const status = (error as { response?: { status?: number } }).response?.status
      if (status === 401 || status === 403) {
        options.denied()
        return
      }
      failures++
      notice.value = '暂时无法确认最新数据，正在重试。'
    } finally {
      if (active === controller) {
        active = undefined
        schedule(Math.min(60000, 15000 * 2 ** failures))
      }
    }
  }

  function resume() {
    if (!visible()) {
      cancel()
      if (options.revision() && navigator.onLine === false) notice.value = '网络已断开，恢复后自动更新。'
    } else schedule(0)
  }

  watch([options.factory, options.scope, options.revision], () => {
    cancel()
    pending = false
    failures = 0
    notice.value = ''
    schedule()
  })
  watch(options.blocked, busy => { if (!busy && pending) schedule(0) })
  function afterEditing() {
    if (pending && !options.blocked()) schedule(0)
  }
  onMounted(() => {
    mounted = true
    document.addEventListener('visibilitychange', resume)
    document.addEventListener('focusout', afterEditing)
    window.addEventListener('focus', resume)
    window.addEventListener('online', resume)
    window.addEventListener('offline', resume)
    schedule()
  })
  onBeforeUnmount(() => {
    mounted = false
    cancel()
    document.removeEventListener('visibilitychange', resume)
    document.removeEventListener('focusout', afterEditing)
    window.removeEventListener('focus', resume)
    window.removeEventListener('online', resume)
    window.removeEventListener('offline', resume)
  })
  return notice
}
