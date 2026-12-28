<script setup lang="ts">
import { nextTick, onBeforeUnmount, ref, useId, watch } from 'vue'
import { X } from '@lucide/vue'
import { Button } from '@/components/ui/button'

const props = defineProps<{ title: string; subtitle?: string; inline?: boolean; busy?: boolean; compact?: boolean }>()
defineEmits<{ close: [] }>()
const dialog = ref<HTMLDialogElement>()
const titleId = useId()
let origin: HTMLElement | null = null

function release() {
  const target = origin
  origin = null
  if (dialog.value?.open) dialog.value.close()
  if (target) void nextTick(() => {
    if (target.isConnected && (document.activeElement === document.body || !document.activeElement)) {
      target.focus({ preventScroll: true })
    }
  })
}
watch(dialog, el => {
  if (!el) return
  origin = document.activeElement instanceof HTMLElement ? document.activeElement : null
  el.showModal?.()
}, { flush: 'post' })
watch(() => props.inline, inline => { if (inline) release() }, { flush: 'sync' })
onBeforeUnmount(release)
</script>
<template>
  <slot v-if="inline" />
  <dialog v-else ref="dialog" class="cut-detail" :class="{compact}" :aria-labelledby="titleId"
    @cancel.prevent="!busy && $emit('close')">
    <div class="cut-detail-frame">
      <div class="cut-detail-header">
        <div>
          <h2 :id="titleId" tabindex="-1" autofocus>{{ title }}</h2>
          <p v-if="subtitle">{{ subtitle }}</p>
        </div>
        <Button type="button" variant="ghost" size="icon" aria-label="关闭窗口" :disabled="busy" @click="$emit('close')"><X aria-hidden="true" /></Button>
      </div>
      <div class="cut-detail-body"><slot /></div>
      <div v-if="$slots.footer" class="cut-detail-footer"><slot name="footer" /></div>
    </div>
  </dialog>
</template>
<style scoped>
.cut-detail {
  position:fixed; inset:0; margin:auto; width:min(1000px,calc(100vw - 40px)); max-width:none;
  max-height:none; padding:0; border:1px solid var(--border); border-radius:16px;
  color:var(--foreground); background:var(--card); box-shadow:0 22px 76px #071e2640; overflow:hidden;
}
.cut-detail.compact{width:min(680px,calc(100vw - 32px))}
.cut-detail::backdrop{background:rgb(7 27 36 / 43%)}
.cut-detail-frame{display:flex;flex-direction:column;max-height:calc(100dvh - 44px);min-width:0}
.cut-detail-header,.cut-detail-footer{display:flex;align-items:center;gap:12px;padding:14px 20px;flex:none}
.cut-detail-header{justify-content:space-between;border-bottom:1px solid var(--border);background:linear-gradient(100deg,color-mix(in srgb,var(--accent) 55%,var(--card)),var(--card))}
.cut-detail-header h2{font-size:18px;line-height:1.35;font-weight:700;overflow-wrap:anywhere}
.cut-detail-header p{color:var(--muted-foreground);font-size:14px;margin-top:4px;overflow-wrap:anywhere}
.cut-detail-header button{flex:none}
.cut-detail-body{overflow:auto;overscroll-behavior:contain;min-height:0;min-width:0;padding:16px 20px;display:flex;flex-direction:column;gap:12px;scroll-padding:14px}
.cut-detail-body > :deep(*){min-width:0;flex-shrink:0}
.cut-detail-footer{border-top:1px solid var(--border);justify-content:flex-end;flex-wrap:wrap;padding-block:12px}
:global(.cutting-shell:has(dialog.cut-detail[open])){overflow:hidden}
:global(.cutting-shell:has(dialog.cut-detail[open]) .cutting-main){overflow:hidden}
:global(body:has(dialog.cut-detail[open])){overflow:hidden}
@media(max-width:640px), (max-height:520px){
 .cut-detail,.cut-detail.compact{width:calc(100vw - 12px);border-radius:12px}
 .cut-detail-frame{max-height:calc(100dvh - 16px)}
 .cut-detail-header,.cut-detail-footer,.cut-detail-body{padding:10px 12px;gap:8px}
 .cut-detail-header h2{font-size:16px}
 .cut-detail-header p{font-size:12px}
}
</style>
