<script setup lang="ts">
import { onBeforeUnmount, shallowRef, watch } from 'vue'
import {
  AlertDialogRoot,
  AlertDialogOverlay,
  AlertDialogContent,
  AlertDialogPortal,
  AlertDialogTitle,
  AlertDialogDescription,
  AlertDialogCancel,
} from 'reka-ui'
import { getActivePinia } from 'pinia'
import { TriangleAlert } from '@lucide/vue'
import { useAuthStore } from '@/stores/auth'
import { Button } from '@/components/ui/button'

interface Question {
  title: string
  message: string
  confirm: string
  cancel: string
}
const active = shallowRef<Question>()
let settle: ((answer: boolean) => void) | undefined
let previous: HTMLElement | null
function ask(title: string, message: string, confirm = '放弃本次填写', cancel = '继续填写'): Promise<boolean> {
  if (settle) return Promise.resolve(false)
  previous = document.activeElement instanceof HTMLElement ? document.activeElement : null
  return new Promise((resolve) => {
    settle = resolve
    active.value = { title, message, confirm, cancel }
  })
}
function answer(value: boolean) {
  const finish = settle
  settle = undefined
  active.value = undefined
  finish?.(value)
}
function restore(e: Event) {
  const target = previous
  previous = null
  if (!target?.isConnected || target.matches(':disabled')) return
  e.preventDefault()
  target.focus({ preventScroll: true })
}
const pinia = getActivePinia()
const auth = pinia ? useAuthStore(pinia) : undefined
watch(
  [() => auth?.currentUser?.id, () => auth?.authorizationVersion, () => auth?.isConfirmingSession],
  () => answer(false),
  { flush: 'sync' },
)
onBeforeUnmount(() => answer(false))
defineExpose({ ask, active })
</script>
<template>
  <AlertDialogRoot
    :open="!!active"
    @update:open="
      (value) => {
        if (!value) answer(false)
      }
    "
  >
    <AlertDialogPortal>
      <AlertDialogOverlay class="decision-overlay" />
      <AlertDialogContent class="decision-box" @close-auto-focus="restore">
        <template v-if="active">
          <AlertDialogTitle><TriangleAlert :size="20" aria-hidden="true" />{{ active.title }}</AlertDialogTitle>
          <AlertDialogDescription>{{ active.message }}</AlertDialogDescription>
          <div class="decision-actions">
            <AlertDialogCancel as-child
              ><Button type="button" variant="outline" @click="answer(false)">{{
                active.cancel
              }}</Button></AlertDialogCancel
            >
            <Button type="button" variant="destructive" @click="answer(true)">{{ active.confirm }}</Button>
          </div>
        </template>
      </AlertDialogContent>
    </AlertDialogPortal>
  </AlertDialogRoot>
</template>
<style scoped>
.decision-overlay {
  position: fixed;
  inset: 0;
  z-index: 180;
  background: rgb(15 23 42 / 45%);
}
.decision-box {
  position: fixed;
  z-index: 181;
  top: 50%;
  left: 50%;
  transform: translate(-50%, -50%);
  width: min(420px, calc(100vw - 32px));
  max-height: calc(100dvh - 32px);
  overflow: auto;
  background: var(--card);
  color: var(--foreground);
  border: 1px solid var(--border);
  border-radius: 14px;
  box-shadow: 0 16px 60px #0817302b;
  padding: 20px;
}
.decision-box h2 {
  display: flex;
  align-items: center;
  gap: 9px;
  font-size: 17px;
  font-weight: 600;
  overflow-wrap: anywhere;
}
.decision-box h2 svg {
  color: var(--destructive);
  flex-shrink: 0;
}
.decision-box p {
  margin: 10px 0 20px;
  font-size: 14px;
  line-height: 1.65;
  overflow-wrap: anywhere;
}
.decision-actions {
  display: flex;
  gap: 10px;
  align-items: center;
  justify-content: flex-end;
  flex-wrap: wrap;
}
</style>
