<script setup lang="ts">
import {
  DialogRoot,
  DialogPortal,
  DialogOverlay,
  DialogContent,
  DialogTitle,
  DialogDescription,
  DialogClose,
} from 'reka-ui'
import { Maximize2, Minimize2, X } from '@lucide/vue'
import { ref, watch } from 'vue'
const props = withDefaults(
  defineProps<{
    open: boolean
    title: string
    description?: string
    side?: 'left' | 'right'
    size?: 'md' | 'lg' | 'xl' | 'wide'
    fullscreen?: boolean
    managedFullscreen?: boolean
    drawer?: boolean
    businessActions?: boolean
  }>(),
  { businessActions: true },
)
const emit = defineEmits<{ 'update:open': [value: boolean]; closeAutoFocus: [event: Event] }>()
const expanded = ref(false)
let trigger: HTMLElement | null = null
watch(
  () => props.open,
  (open) => {
    if (open) expanded.value = false
    if (open && typeof document !== 'undefined') trigger = document.activeElement as HTMLElement
  },
  { immediate: true, flush: 'sync' },
)
function restore(event: Event) {
  emit('closeAutoFocus', event)
  if (event.defaultPrevented) return
  if (trigger?.isConnected) {
    event.preventDefault()
    trigger.focus({ preventScroll: true })
  }
}
</script>
<template>
  <DialogRoot :open="open" @update:open="$emit('update:open', $event)">
    <DialogPortal>
      <DialogOverlay class="indo-overlay" />
      <DialogContent
        class="indo-dialog"
        :data-drawer="drawer || !!side || undefined"
        :data-side="drawer || side ? side || 'left' : undefined"
        :data-size="size"
        :data-full="fullscreen || expanded || undefined"
        @close-auto-focus="restore"
      >
        <header>
          <div>
            <DialogTitle>{{ title }}</DialogTitle>
            <DialogDescription :class="{ 'sr-only': !description }">{{ description || title }}</DialogDescription>
          </div>
          <div class="dialog-tools" :data-business-actions="businessActions ? '' : undefined">
            <slot name="extra" />
            <button
              v-if="size === 'wide' && !fullscreen && !managedFullscreen"
              type="button"
              class="icon-action"
              :aria-label="expanded ? '还原窗口' : '全屏'"
              :aria-pressed="expanded"
              @click="expanded = !expanded"
            >
              <component :is="expanded ? Minimize2 : Maximize2" :size="16" />
            </button>
            <DialogClose aria-label="关闭" class="icon-action"><X :size="18" /></DialogClose>
          </div>
        </header>
        <div class="dialog-body" :data-business-actions="businessActions ? '' : undefined"><slot /></div>
        <footer v-if="$slots.footer" :data-business-actions="businessActions ? '' : undefined">
          <slot name="footer" />
        </footer>
      </DialogContent>
    </DialogPortal>
  </DialogRoot>
</template>
