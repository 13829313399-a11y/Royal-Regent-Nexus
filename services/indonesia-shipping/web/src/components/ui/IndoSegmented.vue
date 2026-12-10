<script setup lang="ts">
import { ToggleGroupRoot, ToggleGroupItem } from 'reka-ui'
defineProps<{ value: string; options: { label: string; value: string }[]; label?: string }>()
defineEmits<{ change: [value: string] }>()
</script>
<template>
  <ToggleGroupRoot
    type="single"
    :aria-label="label || '筛选范围'"
    class="order-segment"
    :model-value="value"
    @update:model-value="
      (v) => {
        if (v) $emit('change', String(v))
      }
    "
  >
    <ToggleGroupItem v-for="item in options" :key="item.value" :value="item.value">
      {{ item.label }}
    </ToggleGroupItem>
  </ToggleGroupRoot>
</template>
