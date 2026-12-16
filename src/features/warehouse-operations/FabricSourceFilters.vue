<script setup lang="ts">
import type { FabricSourceType, FabricUsage } from '@/api/fabricSources'
import { sourceLabels, usageLabels } from './fabricSourceLabels'

defineProps<{ disabled?: boolean }>()
const source = defineModel<FabricSourceType | '' | undefined>('source', { required: true })
const usage = defineModel<FabricUsage | '' | undefined>('usage', { required: true })
const emit = defineEmits<{ change: [] }>()

function toggleSource(value: FabricSourceType) {
  source.value = source.value === value ? '' : value
  emit('change')
}
function toggleUsage(value: FabricUsage) {
  usage.value = usage.value === value ? '' : value
  emit('change')
}
</script>

<template>
  <div class="fabric-source-filters" role="group" aria-label="来源与用途快捷筛选">
    <button v-for="(label, value) in sourceLabels" :key="value" type="button" :disabled="disabled" :aria-pressed="source === value" @click="toggleSource(value)">{{ label }}</button>
    <button v-for="(label, value) in usageLabels" :key="value" type="button" :disabled="disabled" :aria-pressed="usage === value" @click="toggleUsage(value)">{{ label }}</button>
  </div>
</template>

<style scoped>
.fabric-source-filters { display: flex; flex-wrap: wrap; align-items: center; gap: 5px; min-inline-size: 0; padding: 0; border: 0; }
.fabric-source-filters button { min-block-size: 32px; padding: 3px 9px; border: 1px solid var(--border); border-radius: 999px; font-size: .8125rem; color: var(--foreground); background: var(--card); }
.fabric-source-filters button[aria-pressed='true'] { background: var(--primary); color: var(--primary-foreground); border-color: var(--primary); }
.fabric-source-filters button:focus-visible { outline: 2px solid var(--ring); outline-offset: 2px; }
.fabric-source-filters button:disabled { opacity: .7; }
@media (max-width: 639px), (pointer: coarse) { .fabric-source-filters button { min-block-size: 44px; } }
</style>
