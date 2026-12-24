<script setup lang="ts">
import { Check, MapPin } from '@lucide/vue'

defineProps<{ detail?: string }>()
const enabled = defineModel<boolean>({ default: false })
</script>

<template>
  <button type="button" :aria-pressed="enabled"
    :title="enabled ? '切回原地址' : detail || '手填或选择详细地址'"
    class="inline-flex shrink-0 items-center justify-center gap-0.5 whitespace-nowrap rounded px-1 text-[11px] font-medium leading-4 focus-visible:outline-2 focus-visible:outline-emerald-600"
    :class="enabled ? 'bg-emerald-700 text-white' : 'text-emerald-700 hover:bg-emerald-50'"
    @click="enabled = !enabled">
    <component :is="enabled ? Check : MapPin" aria-hidden="true" class="size-3" />
    详细地址
  </button>
</template>
