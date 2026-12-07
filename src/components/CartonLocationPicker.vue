<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ComboboxAnchor, ComboboxContent, ComboboxEmpty, ComboboxInput, ComboboxItem, ComboboxPortal, ComboboxRoot, ComboboxViewport } from 'reka-ui'
import type { CartonLocation } from '@/api/cartonPositions'
const props = defineProps<{ modelValue?: string; locations: CartonLocation[]; factoryId: string; disabled?: boolean }>()
const emit = defineEmits<{ 'update:modelValue': [string]; created: [] }>()
const query = ref('')
const places = computed(() => props.locations.filter(p => p.factory_id === props.factoryId && (!p.status || p.status === 'ACTIVE')))
const normalize = (text: string) => text.normalize('NFKC').replace(/\s/g, '').toLowerCase()
const labelFor = (id: unknown) => places.value.find(p => p.id === id)?.label ?? ''
const candidates = computed(() => {
  const filter = query.value === labelFor(props.modelValue) ? '' : normalize(query.value)
  return places.value.filter(p => [p.label, p.warehouse, p.bin_code].some(value => normalize(value).includes(filter)))
})
watch(() => [props.modelValue, props.locations, props.factoryId] as const, () => {
  if (props.modelValue) query.value = labelFor(props.modelValue)
}, { immediate: true })
watch(() => props.factoryId, () => { query.value = ''; emit('update:modelValue', '') })
function input(event: Event) {
  query.value = (event.target as HTMLInputElement).value
  const matches = places.value.filter(p => normalize(p.label) === normalize(query.value))
  emit('update:modelValue', matches.length === 1 ? matches[0]!.id : '')
}
function choose(id: unknown) {
  const selected = places.value.find(p => p.id === id)
  if (!selected) return
  query.value = selected.label
  emit('update:modelValue', selected.id)
}
</script>
<template>
  <div class="min-w-40 space-y-1">
    <ComboboxRoot :model-value="modelValue" :disabled="disabled" open-on-click open-on-focus ignore-filter
      :reset-search-term-on-blur="false" :reset-search-term-on-select="false" :reset-model-value-on-clear="false"
      @update:model-value="choose">
      <ComboboxAnchor>
        <ComboboxInput :model-value="query" aria-label="仓库及仓位" :aria-invalid="Boolean(query && !modelValue)"
          placeholder="选择或搜索仓库／仓位" class="h-9 w-full min-w-0 rounded-lg border border-slate-200 bg-white px-2 text-xs outline-none focus:border-teal-500" @input="input" />
      </ComboboxAnchor>
      <ComboboxPortal>
        <ComboboxContent position="popper" :side-offset="4" class="pointer-events-auto z-[100] max-h-56 min-w-[var(--reka-combobox-trigger-width)] overflow-auto rounded-lg border border-input bg-card p-1 shadow-md">
          <ComboboxViewport>
            <ComboboxEmpty class="p-2 text-xs text-muted-foreground">没有可选的仓位</ComboboxEmpty>
            <ComboboxItem v-for="place in candidates" :key="place.id" :value="place.id" :text-value="place.label"
              class="cursor-pointer rounded px-3 py-2 text-xs data-highlighted:bg-accent">{{ place.label }}</ComboboxItem>
          </ComboboxViewport>
        </ComboboxContent>
      </ComboboxPortal>
    </ComboboxRoot>
    <p v-if="query && !modelValue && !disabled" class="text-[10px] text-red-600">请选择基础资料中已有的仓位</p>
  </div>
</template>
