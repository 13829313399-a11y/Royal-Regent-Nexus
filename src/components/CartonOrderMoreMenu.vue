<script setup lang="ts">
import { ref, watch } from 'vue'
import { DropdownMenuRoot, DropdownMenuTrigger, DropdownMenuPortal, DropdownMenuContent } from 'reka-ui'
import { ChevronDown } from '@lucide/vue'

const props = defineProps<{ orderNo: string; disabled?: boolean }>()
const open = defineModel<boolean>('open', { default: false })
const menuElement = ref<HTMLElement | null>(null)
watch(() => props.disabled, disabled => { if (disabled) open.value = false })
watch(() => props.orderNo, () => { open.value = false })

watch(menuElement, menu => {
  if (!menu) return
  requestAnimationFrame(() => {
    if (!open.value || !menu.isConnected) return
    const target = menu.querySelector<HTMLElement>('[role="menuitem"]:not([data-disabled])') ?? menu
    target.focus({ preventScroll: true })
  })
})
</script>

<template>
  <div class="relative w-full">
    <DropdownMenuRoot v-model:open="open" :modal="false">
      <DropdownMenuTrigger :disabled="disabled" :aria-label="`更多 ${orderNo} 订单操作`" class="inline-flex h-8 w-full items-center justify-center gap-1 whitespace-nowrap rounded-md border border-slate-200 bg-white px-1 text-[13px] font-bold text-slate-600 transition hover:border-slate-300 hover:bg-slate-100 disabled:opacity-40">更多<ChevronDown aria-hidden="true" class="size-2.5" /></DropdownMenuTrigger>
      <DropdownMenuPortal>
        <DropdownMenuContent align="end" :side-offset="4" :collision-padding="8" :aria-label="`${orderNo} 订单操作`" class="z-[75] max-h-[var(--reka-dropdown-menu-content-available-height)] w-64 max-w-[calc(100vw-1rem)] overflow-y-auto rounded-lg border border-slate-200 bg-white py-1 shadow-xl">
          <div ref="menuElement" role="presentation"><slot /></div>
        </DropdownMenuContent>
      </DropdownMenuPortal>
    </DropdownMenuRoot>
  </div>
</template>
