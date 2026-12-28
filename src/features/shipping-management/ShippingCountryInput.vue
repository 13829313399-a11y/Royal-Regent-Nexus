<script setup lang="ts">
import { ChevronDown } from '@lucide/vue'
import { useId } from 'vue'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { SHIPPING_COUNTRY_OPTIONS } from './shippingCountryOptions'

defineProps<{ rowNumber?: number; hint?: string }>()
const country = defineModel<string>({ default: '' })
const emit = defineEmits<{ change: [] }>()
const inputId = useId()

function selectCountry(option: string) {
  country.value = option
  emit('change')
}
</script>

<template>
  <div>
    <label v-if="!rowNumber" :for="inputId" class="flex items-center gap-1 text-[11px] text-slate-500">
      出口国家
      <span v-if="hint" class="text-[9px]">{{ hint }}</span>
    </label>
    <div :class="rowNumber ? 'relative min-w-16' : 'relative mt-1'">
      <input
        :id="inputId"
        v-model="country"
        placeholder=""
        autocomplete="off"
        type="text"
        :aria-label="rowNumber ? `第${rowNumber}行出口国家` : '出口国家'"
        class="block w-full border border-emerald-100 bg-white text-emerald-950 focus-visible:outline-2 focus-visible:outline-emerald-500"
        :class="rowNumber ? 'h-7 rounded pl-1 pr-6' : [hint ? 'h-8' : 'h-9', 'rounded-lg pl-2 pr-9 text-[12px]']"
        @change="emit('change')"
      >
      <DropdownMenu>
        <DropdownMenuTrigger as-child>
          <button
            type="button"
            :aria-label="rowNumber ? `第${rowNumber}行选择出口国家` : '选择出口国家'"
            class="absolute inset-y-px right-px inline-flex items-center justify-center border-l border-emerald-100 text-emerald-800 hover:bg-emerald-50 focus-visible:ring-2 focus-visible:ring-emerald-400"
            :class="rowNumber ? 'w-5 rounded-r' : 'w-8 rounded-r-lg'"
          >
            <ChevronDown class="size-3.5" aria-hidden="true" />
          </button>
        </DropdownMenuTrigger>
        <DropdownMenuContent
          align="end"
          aria-label="出口国家选项"
          class="max-h-[min(18rem,var(--reka-dropdown-menu-content-available-height))] rounded-lg border border-emerald-100 bg-white"
        >
          <DropdownMenuItem
            v-for="option in SHIPPING_COUNTRY_OPTIONS"
            :key="option"
            class="px-2 py-1 text-[12px]"
            @select="selectCountry(option)"
          >
            {{ option }}
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
    </div>
  </div>
</template>
