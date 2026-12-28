<script setup lang="ts">
import { nextTick, ref } from 'vue'
import { ChevronDown } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'

export interface SemiMenuAction {
  id: string
  label: string
  disabled?: boolean
}
withDefaults(defineProps<{ items: SemiMenuAction[]; label?: string; disabled?: boolean; directSingle?: boolean }>(), {
  label: '更多',
})
const emit = defineEmits<{ choose: [id: string] }>()
const triggerButton = ref<{ $el: HTMLButtonElement }>()
const isDanger = (id?: string) =>
  !!id && ['CORRECTION', 'REQUEST_CLOSE', 'DEFECT_SCRAP', 'TASK_CLOSE', 'REWORK_CLOSE', 'STOCK_RELEASE'].includes(id)
let chosen = false
function chooseItem(id: string) {
  chosen = true
  triggerButton.value?.$el.focus({ preventScroll: true })
  emit('choose', id)
}
function closeMenu(event: Event) {
  if (chosen) event.preventDefault()
  chosen = false
}

let keyboardTrigger: HTMLElement | undefined
function rememberKeyboardTrigger(event: KeyboardEvent) {
  if (['Enter', ' ', 'ArrowDown'].includes(event.key)) keyboardTrigger = event.currentTarget as HTMLElement
}
async function focusOpenedMenu(open: boolean) {
  const trigger = keyboardTrigger
  keyboardTrigger = undefined
  if (!open || !trigger) return
  await nextTick()
  requestAnimationFrame(() => {
    const menu = document.getElementById(trigger.getAttribute('aria-controls') || '')
    if (!menu || (menu.contains(document.activeElement) && document.activeElement?.matches('[role="menuitem"]'))) return
    menu.querySelector<HTMLElement>('[role="menuitem"]:not([data-disabled])')?.focus({ preventScroll: true })
  })
}
</script>

<template>
  <Button
    v-if="directSingle && items.length === 1"
    type="button"
    size="sm"
    :variant="isDanger(items[0]?.id) ? 'destructive' : 'outline'"
    :disabled="disabled || items[0]!.disabled"
    @click="$emit('choose', items[0]!.id)"
    >{{ items[0]!.label }}</Button
  >
  <DropdownMenu v-else-if="items.length" :modal="false" @update:open="focusOpenedMenu">
    <DropdownMenuTrigger as-child>
      <Button
        ref="triggerButton"
        type="button"
        size="sm"
        variant="outline"
        :disabled="disabled"
        @keydown.capture="rememberKeyboardTrigger"
        >{{ label }}<ChevronDown :size="14" aria-hidden="true"
      /></Button>
    </DropdownMenuTrigger>
    <DropdownMenuContent align="end" :side-offset="4" @close-auto-focus="closeMenu">
      <DropdownMenuItem
        v-for="item in items"
        :key="item.id"
        :class="{ 'text-destructive': isDanger(item.id) }"
        :disabled="item.disabled"
        @select="chooseItem(item.id)"
        >{{ item.label }}</DropdownMenuItem
      >
    </DropdownMenuContent>
  </DropdownMenu>
</template>
