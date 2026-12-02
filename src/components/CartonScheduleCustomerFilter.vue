<script setup lang="ts">
import { ChevronDown } from '@lucide/vue'
import { ComboboxAnchor, ComboboxContent, ComboboxEmpty, ComboboxInput, ComboboxItem, ComboboxPortal, ComboboxRoot, ComboboxTrigger, ComboboxViewport } from 'reka-ui'

const props = defineProps<{ modelValue: string; options: { code: string; label: string }[] }>()
const emit = defineEmits<{ 'update:modelValue': [code: string] }>()
const displayName = (code: string) => props.options.find(option => option.code === code)?.label ?? ''
</script>

<template>
  <div class="carton-filter-field">
    <span>客户</span>
    <ComboboxRoot :model-value="modelValue" open-on-click :reset-model-value-on-clear="false"
      @update:model-value="code => { if (typeof code === 'string') emit('update:modelValue', code) }">
      <ComboboxAnchor class="relative flex items-center">
        <ComboboxInput aria-label="排期客户筛选" placeholder="搜索客户名称或编码" :display-value="displayName" class="w-full pr-9" />
        <ComboboxTrigger aria-label="选择排期客户" class="absolute right-1 grid size-8 place-items-center"><ChevronDown class="size-4" /></ComboboxTrigger>
      </ComboboxAnchor>
      <ComboboxPortal><ComboboxContent position="popper" :side-offset="4" class="z-50 max-h-64 min-w-[var(--reka-combobox-trigger-width)] overflow-auto rounded-lg border border-input bg-card p-1 shadow-md">
        <ComboboxViewport>
          <ComboboxEmpty class="p-2 text-xs text-muted-foreground">没有匹配的客户</ComboboxEmpty>
          <ComboboxItem v-for="option in options" :key="option.code" :value="option.code" :text-value="option.label + ' ' + option.code"
            class="cursor-pointer rounded px-3 py-2 text-sm data-highlighted:bg-accent">{{ option.label }}</ComboboxItem>
        </ComboboxViewport>
      </ComboboxContent></ComboboxPortal>
    </ComboboxRoot>
  </div>
</template>

<style scoped>
.carton-filter-field :deep(input[role="combobox"]) { padding-right: 2.5rem; }
.carton-filter-field :deep(button[aria-haspopup]) { width: 2rem; height: 2rem; padding: 0; border: 0; background: transparent; }
</style>
