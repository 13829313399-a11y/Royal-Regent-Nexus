<script lang="ts">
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

const hiddenBrandKeys = new Set(hiddenBrands.map(brandKey))
</script>

<script setup lang="ts">
import { computed, onDeactivated, onScopeDispose, ref, useId, watch } from 'vue'
import { getActivePinia } from 'pinia'
import { useAuthStore } from '@/stores/auth'
import ShippingOptionMenu from './ShippingOptionMenu.vue'
import { isShippingFactory } from './contracts'
import { listShippingSheetBrands } from '@/api/shippingMail'

const props = defineProps<{ factoryId: string; label?: string; rowNumber?: number; modelValue?: string }>()
const emit = defineEmits<{ 'update:modelValue': [value: string] }>()
const fieldLabel = computed(() => props.label ?? '品牌')
const brand = computed({
  get: () => props.modelValue ?? '',
  set: (value: string) => emit('update:modelValue', value),
})
const inputId = useId()
const pinia = getActivePinia()
const auth = pinia ? useAuthStore(pinia) : undefined
const savedBrands = ref<string[]>([])
const brandLoadState = ref<'ready' | 'loading' | 'failed'>('ready')
let latestRequest = 0

const brandOptions = computed(() => savedBrands.value.filter(name => !hiddenBrandKeys.has(brandKey(name))))

function reset() {
  latestRequest++
  savedBrands.value = []
  brandLoadState.value = 'ready'
}

watch([() => props.factoryId, () => auth?.currentUser?.id], reset, { flush: 'sync' })
onDeactivated(reset)
onScopeDispose(reset)

async function refreshSavedBrands() {
  if (!isShippingFactory(props.factoryId)) return
  const request = ++latestRequest
  savedBrands.value = []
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
  <div :class="rowNumber ? 'w-28' : 'min-w-0 text-[11px] text-slate-500'">
    <label v-if="!rowNumber" :for="inputId">{{ fieldLabel }}</label>
    <div :class="rowNumber ? 'grid grid-cols-[minmax(0,1fr)_1.5rem]' : 'relative mt-1'">
      <input
        v-if="rowNumber"
        :id="inputId"
        v-model.trim="brand"
        :aria-label="`第${rowNumber}行${fieldLabel}`"
        :title="brand || undefined"
        placeholder=""
        autocomplete="off"
        type="text"
        class="block h-7 w-full min-w-0 rounded-l border border-r-0 border-emerald-100 bg-white px-1 focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-emerald-500"
      >
      <input
        v-else
        :id="inputId"
        v-model="brand"
        placeholder=""
        autocomplete="off"
        type="text"
        class="block h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]"
        :class="{ 'pr-10': isShippingFactory(factoryId) }"
      >
      <ShippingOptionMenu
        v-if="isShippingFactory(factoryId)"
        v-model="brand"
        :factory-id="factoryId"
        kind="brand"
        :label="fieldLabel"
        :row-number="rowNumber"
        :show-delete-all="!!rowNumber"
        :options="brandOptions"
        :option-key="brandKey"
        :notice="brandLoadState === 'loading' ? '正在读取已保存品牌…' : brandLoadState === 'failed' ? '暂时无法读取已保存品牌，可手填或重新打开下拉框。' : ''"
        @open="refreshSavedBrands"
      />
    </div>
  </div>
</template>
