<script setup lang="ts">
import { ChevronDown } from '@lucide/vue'
import { computed } from 'vue'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'
import { SHIPPING_TRADING_HOUSE_OPTIONS } from './shippingTradingHouseOptions'

const props = defineProps<{ rowNumber: number; modelValue: string }>()
const emit = defineEmits<{ 'update:modelValue': [value: string] }>()
const value = computed({
  get: () => props.modelValue,
  set: (value: string) => emit('update:modelValue', value),
})
</script>

<template>
  <div class="grid min-w-32 grid-cols-[minmax(0,1fr)_1.5rem]">
    <input v-model.trim="value" type="text" :aria-label="`第${rowNumber}行洋行`" :title="value || undefined"
      class="h-7 w-full min-w-0 rounded-l border border-r-0 border-emerald-100 bg-white px-1 focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-emerald-500">
    <DropdownMenu>
      <DropdownMenuTrigger as-child>
        <button type="button" :aria-label="`第${rowNumber}行选择洋行`" class="inline-flex h-7 items-center justify-center rounded-r border border-emerald-100 bg-white text-emerald-800 hover:bg-emerald-50 focus-visible:ring-2 focus-visible:ring-emerald-400 focus-visible:ring-inset">
          <ChevronDown class="size-3.5" aria-hidden="true" />
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" :side-offset="4" :aria-label="`第${rowNumber}行洋行选项`" class="rounded-lg border border-emerald-100 bg-white">
        <DropdownMenuItem v-for="option in SHIPPING_TRADING_HOUSE_OPTIONS" :key="option" class="text-[12px]" @select="value = option">{{ option }}</DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  </div>
</template>
