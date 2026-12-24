<script setup lang="ts">
import { computed, useId } from 'vue'
import ShippingOptionMenu from './ShippingOptionMenu.vue'
import { SHIPPING_TRADING_HOUSE_OPTIONS } from './shippingTradingHouseOptions'

const props = withDefaults(defineProps<{ factoryId: string; rowNumber?: number; modelValue: string; label?: string }>(), {
  label: '洋行',
})
const emit = defineEmits<{ 'update:modelValue': [value: string] }>()
const inputId = useId()
const value = computed({
  get: () => props.modelValue,
  set: (value: string) => emit('update:modelValue', value),
})
</script>

<template>
  <div :class="rowNumber ? 'min-w-32' : 'min-w-0 text-[11px] text-slate-500'">
    <label v-if="!rowNumber" :for="inputId">{{ label }}</label>
    <div :class="rowNumber ? 'grid grid-cols-[minmax(0,1fr)_1.5rem]' : 'relative mt-1'">
      <input :id="inputId" v-model.trim="value" type="text" :aria-label="rowNumber ? `第${rowNumber}行${label}` : label" :title="value || undefined"
        autocomplete="off" :placeholder="rowNumber ? undefined : '可手填或选择'"
        class="block w-full min-w-0 border border-emerald-100 bg-white focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-emerald-500"
        :class="rowNumber ? 'h-7 rounded-l border-r-0 px-1' : 'h-9 rounded-lg px-2 pr-10 text-[12px] text-emerald-950'">
      <ShippingOptionMenu v-model="value" :factory-id="factoryId" kind="tradingHouse" :label="label"
        :row-number="rowNumber" :options="SHIPPING_TRADING_HOUSE_OPTIONS" />
    </div>
  </div>
</template>
