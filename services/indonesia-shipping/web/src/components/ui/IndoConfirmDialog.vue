<script setup lang="ts">
import { computed, watch } from 'vue'
import {
  AlertDialogRoot,
  AlertDialogPortal,
  AlertDialogOverlay,
  AlertDialogContent,
  AlertDialogTitle,
  AlertDialogDescription,
  AlertDialogCancel,
} from 'reka-ui'
import { TriangleAlert } from '@lucide/vue'
import IndoButton from './IndoButton.vue'
import { activeConfirm, finishConfirm } from './confirm'
const props = defineProps<{
  host?: boolean
  open?: boolean
  title?: string
  description?: string
  confirmLabel?: string
  cancelLabel?: string
  blocked?: boolean
}>()
const emit = defineEmits<{ 'update:open': [value: boolean]; confirm: []; cancel: [] }>()
const options = computed(() => (props.host ? activeConfirm.value : props.open ? props : null))
let trigger: HTMLElement | null = null
watch(
  () => !!options.value,
  (open) => {
    if (open) trigger = document.activeElement as HTMLElement
  },
  { flush: 'sync' },
)
function restore(event: Event) {
  if (trigger?.isConnected) {
    event.preventDefault()
    trigger.focus({ preventScroll: true })
  }
}
function finish(value: boolean) {
  if (!options.value || (value && options.value.blocked)) return
  if (props.host) finishConfirm(value)
  else {
    if (value) emit('confirm')
    else emit('cancel')
    emit('update:open', false)
  }
}
</script>
<template>
  <AlertDialogRoot :open="!!options" @update:open="!$event && finish(false)">
    <AlertDialogPortal>
      <AlertDialogOverlay class="indo-overlay" />
      <AlertDialogContent class="indo-dialog confirm-box" @close-auto-focus="restore">
        <div class="confirm-icon"><TriangleAlert :size="22" /></div>
        <AlertDialogTitle>{{ options?.title }}</AlertDialogTitle>
        <AlertDialogDescription>{{ options?.description }}</AlertDialogDescription>
        <footer>
          <IndoButton v-if="!options?.blocked" variant="danger" @click="finish(true)">
            {{ options?.confirmLabel || '确认' }}
          </IndoButton>
          <AlertDialogCancel as-child>
            <IndoButton variant="outline">{{ options?.cancelLabel || '取消' }}</IndoButton>
          </AlertDialogCancel>
        </footer>
      </AlertDialogContent>
    </AlertDialogPortal>
  </AlertDialogRoot>
</template>
