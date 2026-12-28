<script setup lang="ts">
import ShippingOptionMenu from './ShippingOptionMenu.vue'
import { addressKey } from './useShippingAddresses'

defineProps<{ factoryId: string; label: string; compact?: boolean; inputId?: string; shortPort?: string }>()
const address = defineModel<string>({ default: '' })
</script>

<template>
  <div class="min-w-0">
    <div class="relative">
      <textarea :id="inputId" v-model="address" :aria-label="label" autocomplete="off" rows="1"
        :placeholder="shortPort?.trim() || '手填或选择详细地址'"
        class="block max-h-36 w-full resize-y break-all rounded-lg border border-emerald-200 bg-emerald-50 py-1.5 pl-2 pr-9 leading-[18px] text-emerald-950 placeholder:text-slate-600 focus-visible:outline-2 focus-visible:outline-emerald-500 [field-sizing:content]"
        :class="compact ? 'min-h-8 text-[11px]' : 'min-h-9 text-xs'" />
      <ShippingOptionMenu v-model="address" :factory-id="factoryId" label="详细地址" kind="originPortDetail"
        :option-key="addressKey" :options="[]" show-delete-all />
    </div>
    <p v-if="!address?.trim()" role="status" class="mt-1 text-[11px] leading-4 text-amber-800">邮件未提供详细地址，可手填或下拉选择。</p>
  </div>
</template>
