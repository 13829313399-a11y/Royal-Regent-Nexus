<script setup lang="ts">
import { nextTick } from 'vue'
import { Minus, Plus } from '@lucide/vue'

const included = defineModel<boolean>()
defineProps<{ disabled?: boolean }>()

async function toggle(event: MouseEvent) {
  const button = event.currentTarget as HTMLButtonElement
  included.value = !included.value
  await nextTick()
  if (!included.value) return
  // This button can be at the far right edge of a horizontally scrolled table.
  const input = button.closest('table')?.querySelector<HTMLInputElement>('input[data-extra-remark]')
  input?.focus({ preventScroll: true })
  const target = input ?? button.closest('th')?.nextElementSibling
  target?.scrollIntoView?.({ block: 'nearest', inline: 'nearest' })
}
</script>

<template>
  <button type="button" :disabled="disabled" :aria-expanded="included === true"
    :title="included ? '隐藏备注2，生成的表格不含这一列。再次添加可恢复当前草稿的内容' : '在备注右侧添加备注2，生成和打印时保留这一列'"
    class="ml-1.5 inline-flex h-5 items-center gap-0.5 whitespace-nowrap rounded border border-emerald-200 bg-white px-1 align-middle text-[10px] font-medium text-emerald-800 hover:bg-emerald-100 focus-visible:outline-emerald-600 disabled:opacity-50"
    @click="toggle">
    <component :is="included ? Minus : Plus" class="size-3" aria-hidden="true" />
    {{ included ? '取消备注' : '添加备注' }}
  </button>
</template>
