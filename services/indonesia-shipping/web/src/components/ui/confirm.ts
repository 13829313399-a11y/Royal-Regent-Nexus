import { shallowRef } from 'vue'

export interface ConfirmOptions {
  title: string
  description: string
  confirmLabel?: string
  cancelLabel?: string
  blocked?: boolean
}
export const activeConfirm = shallowRef<ConfirmOptions | null>(null)
let settle: ((value: boolean) => void) | null = null
export function finishConfirm(accepted: boolean) {
  if (accepted && activeConfirm.value?.blocked) return
  const complete = settle
  settle = null
  activeConfirm.value = null
  complete?.(accepted)
}
export function askConfirm(options: ConfirmOptions): Promise<boolean> {
  if (settle) return Promise.resolve(false)
  activeConfirm.value = options
  return new Promise((resolve) => {
    settle = resolve
  })
}
