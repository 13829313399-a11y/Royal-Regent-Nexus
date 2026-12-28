<script setup lang="ts" generic="T extends string">
import { nextTick, ref } from 'vue'

const group = ref<HTMLElement>()
defineProps<{ label: string; options: ReadonlyArray<{ value: T; label: string; count: number }> }>()
const selected = defineModel<T | ''>({ required: true })

async function clearFilter() {
  const previous = group.value?.querySelector<HTMLButtonElement>('button[aria-pressed="true"]')
  selected.value = ''
  await nextTick()
  const fallback = group.value?.querySelector<HTMLButtonElement>('button:enabled')
  const target = previous?.isConnected && !previous.disabled ? previous : fallback
  if (group.value?.isConnected) (target ?? group.value).focus({ preventScroll: true })
}
</script>

<template>
  <div ref="group" tabindex="-1" class="todo-filters" role="group" :aria-label="label">
    <button v-for="item in options" :key="item.value" type="button" :aria-pressed="selected === item.value"
      :disabled="!item.count && selected !== item.value" @click="selected = selected === item.value ? '' : item.value">
      {{ item.label }} <b>{{ item.count }} 张</b>
    </button>
    <button v-if="selected" type="button" class="reset" @click="clearFilter">清除筛选</button>
  </div>
</template>

<style scoped>
.todo-filters { display: flex; align-items: center; flex-wrap: wrap; gap: 5px; }
button { display: inline-flex; align-items: center; gap: 6px; min-height: 24px; padding: 2px 7px; border-radius: 5px; background: #fff3d7; color: #774912; font-size: 12px; white-space: nowrap; font-variant-numeric: tabular-nums; }
button[aria-pressed="true"] { color: #683703; background: #ffe3a5; box-shadow: inset 0 0 0 1px #b37313; }
button:disabled { cursor: not-allowed; }
.reset { color: var(--primary); background: transparent; }
button:enabled:hover { text-decoration: underline; text-underline-offset: 3px; }
button:focus-visible { outline: 2px solid var(--ring); outline-offset: 2px; }
@media (max-width: 700px), (pointer: coarse) { button { min-height: 44px; } }
</style>
