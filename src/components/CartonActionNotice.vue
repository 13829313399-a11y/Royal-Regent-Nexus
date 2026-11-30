<script setup lang="ts">
import { AlertCircle, CheckCircle2, X } from '@lucide/vue'
import { onBeforeUnmount, ref, watch } from 'vue'

const props = defineProps<{ message: string; tone?: 'error' | 'warning' | 'success' }>()
const emit = defineEmits<{ dismiss: [] }>()
const successDuration = 3000
let timer: ReturnType<typeof setTimeout> | undefined
let remaining = successDuration
let expiresAt = 0
const hovered = ref(false)
const focused = ref(false)

function stopTimer() {
  if (timer === undefined) return
  clearTimeout(timer)
  timer = undefined
  remaining = Math.max(0, expiresAt - Date.now())
}

function resumeTimer() {
  if (!props.message || props.tone !== 'success' || hovered.value || focused.value || timer !== undefined) return
  expiresAt = Date.now() + remaining
  timer = setTimeout(dismiss, remaining)
}

function dismiss() {
  stopTimer()
  emit('dismiss')
}

watch([() => props.message, () => props.tone], () => {
  stopTimer()
  remaining = successDuration
  if (!props.message) { hovered.value = false; focused.value = false }
  resumeTimer()
}, { immediate: true })
onBeforeUnmount(stopTimer)
</script>

<template>
  <Teleport to="body">
    <Transition name="carton-notice">
    <div v-if="message" data-testid="carton-action-notice" :role="tone === 'success' ? 'status' : 'alert'" :aria-live="tone === 'success' ? 'polite' : 'assertive'"
      @mouseenter="hovered = true; stopTimer()" @mouseleave="hovered = false; resumeTimer()" @focusin="focused = true; stopTimer()" @focusout="focused = false; resumeTimer()"
      class="pointer-events-auto fixed right-4 top-4 z-[200] flex max-h-[45vh] w-[calc(100%-2rem)] max-w-lg items-start gap-3 overflow-auto rounded-xl border p-4 shadow-xl"
      :class="tone === 'success' ? 'border-emerald-300 bg-emerald-50 text-emerald-900' : tone === 'warning' ? 'border-amber-300 bg-amber-50 text-amber-900' : 'border-red-300 bg-red-50 text-red-900'">
      <CheckCircle2 v-if="tone === 'success'" class="mt-0.5 size-5 shrink-0" aria-hidden="true" />
      <AlertCircle v-else class="mt-0.5 size-5 shrink-0" aria-hidden="true" />
      <p class="min-w-0 flex-1 whitespace-pre-wrap break-words text-sm leading-6">{{ message }}</p>
      <button type="button" aria-label="关闭操作提醒" class="shrink-0 rounded p-1 hover:bg-white/70" @click="dismiss"><X class="size-4" /></button>
    </div>
    </Transition>
  </Teleport>
</template>

<style scoped>
.carton-notice-leave-active { transition: opacity 220ms ease-out; pointer-events: none; }
.carton-notice-leave-to { opacity: 0; }
@media (prefers-reduced-motion: reduce) {
  .carton-notice-leave-active { transition: none; }
}
</style>
