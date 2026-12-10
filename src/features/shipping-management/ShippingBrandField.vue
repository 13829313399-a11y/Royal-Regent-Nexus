<script setup lang="ts">
import { computed, ref, useId } from 'vue'
import { Check, ChevronDown } from '@lucide/vue'
import { listShippingSheetBrands } from '@/api/shippingMail'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'

const props = defineProps<{ factoryId: string; label?: string }>()
const fieldLabel = computed(() => props.label ?? '品牌')
const brand = defineModel<string>({ default: '' })
const inputId = useId()
const savedBrands = ref<string[]>([])
const brandLoadState = ref<'ready' | 'loading' | 'failed'>('ready')
let latestRequest = 0

const hiddenBrands = [
  'ROSS', 'WMU', 'CENTURY (CDS)',
  '360', '彩星', '迪士尼', '施信', '银辉', 'EDU', 'MMI', 'TMAX',
  'Barter', 'BuzzBee', 'Dickie', 'MAXX', 'Shushupapa', 'ZURU',
]

const brandAliases = new Map([
  ['caixing', '彩星'], ['彩星(caixing)', '彩星'],
  ['disney', '迪士尼'], ['迪士尼(disney)', '迪士尼'],
  ['seasons', '施信'], ['(seasons)', '施信'], ['施信(seasons)', '施信'], ['seasons(施信)', '施信'],
  ['yinhui', '银辉'], ['银辉(yinhui)', '银辉'],
  ['maxox', 'maxx'], ['maxx(maxox)', 'maxx'],
])

function brandKey(name: string) {
  const key = name.normalize('NFKC').trim().toLowerCase()
    .replace(/\s+/g, ' ').replace(/\s*\(\s*/g, '(').replace(/\s*\)/g, ')')
  const repeatedName = key.match(/^(.+)\(\1\)$/)
  const nameKey = repeatedName?.[1] ?? key
  return brandAliases.get(nameKey) ?? nameKey
}

const hiddenBrandKeys = hiddenBrands.map(brandKey)
const selectedBrandKey = computed(() => brandKey(brand.value))
const brandOptions = computed(() => {
  const seen = new Set(hiddenBrandKeys)
  return savedBrands.value.filter((name) => {
    const key = brandKey(name)
    if (!key || seen.has(key)) return false
    seen.add(key)
    return true
  })
})

async function refreshSavedBrands(open: boolean) {
  if (!open || props.factoryId !== 'huaxing') return
  const request = ++latestRequest
  brandLoadState.value = 'loading'
  try {
    const names = await listShippingSheetBrands(props.factoryId)
    if (request !== latestRequest) return
    savedBrands.value = names
    brandLoadState.value = 'ready'
  } catch {
    if (request === latestRequest) brandLoadState.value = 'failed'
  }
}
</script>

<template>
  <div class="min-w-0 text-[11px] text-slate-500">
    <label :for="inputId">{{ fieldLabel }}</label>
    <div class="relative mt-1">
      <input
        :id="inputId"
        v-model="brand"
        type="text"
        class="block h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]"
        :class="{ 'pr-10': factoryId === 'huaxing' }"
      >
      <DropdownMenu v-if="factoryId === 'huaxing'" @update:open="refreshSavedBrands">
        <DropdownMenuTrigger as-child>
          <button
            type="button"
            :aria-label="`选择${fieldLabel}`"
            :title="`选择${fieldLabel}`"
            class="absolute inset-y-px right-px inline-flex w-8 items-center justify-center rounded-r-lg border-l border-emerald-100 text-emerald-800 outline-none hover:bg-emerald-50 focus-visible:ring-2 focus-visible:ring-emerald-400"
          >
            <ChevronDown class="size-4" aria-hidden="true" />
          </button>
        </DropdownMenuTrigger>
        <DropdownMenuContent
          align="end"
          :side-offset="4"
          :aria-label="`${fieldLabel}选项`"
          class="w-44 rounded-lg border border-emerald-100 bg-white"
        >
          <DropdownMenuLabel v-if="brandLoadState !== 'ready'" class="text-[11px] font-normal text-slate-500">
            {{ brandLoadState === 'loading' ? '正在读取已保存品牌…' : '已保存品牌暂未更新' }}
          </DropdownMenuLabel>
          <DropdownMenuLabel v-else-if="!brandOptions.length" class="text-[11px] font-normal text-slate-500">
            暂无可选品牌，可手填
          </DropdownMenuLabel>
          <DropdownMenuItem
            v-for="option in brandOptions"
            :key="option"
            class="justify-between px-2 py-1.5 text-[12px]"
            @select="brand = option"
          >
            <span class="min-w-0 break-words">{{ option }}</span>
            <Check v-if="selectedBrandKey === brandKey(option)" class="size-3.5 text-emerald-700" aria-hidden="true" />
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
    </div>
  </div>
</template>
