import { inject, onScopeDispose, ref, shallowRef, watch, type InjectionKey } from 'vue'
import type { DraftCommit } from './gridEvents'
export const draftRegistry: InjectionKey<
  (commit: DraftCommit, pending: () => Promise<boolean> | null) => () => void
> = Symbol('shipment-drafts')
export function registerCellDraft(commit: DraftCommit, pending: () => Promise<boolean> | null) {
  const register = inject(draftRegistry, null)
  if (register) onScopeDispose(register(commit, pending))
}
type Result = boolean | void | Promise<boolean | void>
export function numberDraft(p: { value?: number; onCommit: (n: number) => Result }) {
  const draft = ref<number | null>(p.value ?? null),
    pending = shallowRef<Promise<boolean> | null>(null)
  watch(
    () => p.value,
    (v) => {
      draft.value = v ?? null
    },
    { flush: 'sync' },
  )
  function reset() {
    draft.value = p.value ?? null
  }
  function commit() {
    if (pending.value) return pending.value
    if (draft.value == null || draft.value === (p.value ?? 0)) {
      reset()
      return Promise.resolve(true)
    }
    const task = Promise.resolve(p.onCommit(draft.value)).then((accepted) => {
      if (accepted === false) reset()
      return accepted !== false
    })
    pending.value = task
    const clear = () => {
      if (pending.value === task) pending.value = null
    }
    void task.then(clear, clear)
    return task
  }
  return { draft, commit, reset, pending }
}
export function textDraft(p: { value?: string; format?: (s: string) => string; onCommit: (s: string) => Result }) {
  const draft = ref(p.value ?? ''),
    pending = shallowRef<Promise<boolean> | null>(null)
  let composing = false,
    revision = 0
  function change(s: string) {
    revision++
    draft.value = s
  }
  const reset = () => change(p.value ?? '')
  watch(() => p.value, reset, { flush: 'sync' })
  function commit(text = draft.value) {
    if (pending.value) return pending.value
    if (composing) return Promise.resolve(false)
    const v = p.format ? p.format(text) : text
    change(v)
    if (v === (p.value ?? '')) return Promise.resolve(true)
    const at = revision
    const task = Promise.resolve(p.onCommit(v)).then((accepted) => {
      if (accepted === false && at === revision) reset()
      return accepted !== false
    })
    pending.value = task
    const clear = () => {
      if (pending.value === task) pending.value = null
    }
    void task.then(clear, clear)
    return task
  }
  return {
    draft,
    change,
    commit,
    reset,
    pending,
    compositionStart() {
      composing = true
    },
    compositionEnd(s: string) {
      composing = false
      change(s)
    },
    blur(s: string) {
      composing = false
      return commit(s)
    },
    escape(e: KeyboardEvent) {
      if (!composing && !e.isComposing && e.keyCode !== 229 && e.key === 'Escape') reset()
    },
  }
}
