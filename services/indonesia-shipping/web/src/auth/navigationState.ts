import { onUnmounted, toValue, watch, type MaybeRefOrGetter } from 'vue'
import { nexusBase } from '../deployment'
import { isNexusSessionLocked, subscribeSession } from './permissions'
import { activeConfirm, askConfirm, finishConfirm } from '../components/ui/confirm'

const drafts = new Map<symbol, { dirty: boolean; pending: boolean }>()
let writes = 0
let confirming: Promise<boolean> | null = null
export function navigationState() {
  return {
    dirty: [...drafts.values()].some((v) => v.dirty),
    pending: writes > 0 || [...drafts.values()].some((v) => v.pending),
  }
}
function publish() {
  const state = navigationState()
  if (confirming && state.pending && activeConfirm.value) finishConfirm(false)
  if (nexusBase() && window.parent !== window)
    window.parent.postMessage({ type: 'nexus-shipping-navigation', ...state }, window.location.origin)
}
export function useNavigationDraft(dirty: MaybeRefOrGetter<boolean>, pending: MaybeRefOrGetter<boolean> = false) {
  const id = Symbol('draft')
  watch(
    () => [toValue(dirty), toValue(pending)] as const,
    ([dirty, pending]) => {
      if (!nexusBase()) return
      drafts.set(id, { dirty, pending })
      publish()
    },
    { immediate: true, flush: 'sync' },
  )
  onUnmounted(() => {
    if (drafts.delete(id)) publish()
  })
}
export function beginNavigationWrite() {
  if (!nexusBase()) return () => {}
  writes++
  publish()
  let finished = false
  return () => {
    if (!finished) {
      finished = true
      writes--
      publish()
    }
  }
}
subscribeSession(() => {
  if (isNexusSessionLocked()) finishConfirm(false)
})
export function confirmNavigation(): Promise<boolean> {
  const { dirty, pending } = navigationState()
  if (!pending && !dirty) return Promise.resolve(true)
  if (confirming) return confirming
  confirming = askConfirm({
    title: pending ? '操作正在提交' : '离开当前工作区？',
    description: pending
      ? '请等待当前操作完成后再离开。'
      : '当前有修改或编辑窗口尚未关闭。离开会放弃尚未保存的内容。',
    confirmLabel: '不保存并离开',
    cancelLabel: '继续留在工作区',
    blocked: pending,
  })
    .then((ok) => ok && !navigationState().pending && !isNexusSessionLocked())
    .finally(() => {
      confirming = null
    })
  return confirming
}
if (typeof window !== 'undefined')
  window.addEventListener('beforeunload', (event) => {
    const state = navigationState()
    if (nexusBase() && (state.dirty || state.pending)) {
      event.preventDefault()
      event.returnValue = ''
    }
  })
