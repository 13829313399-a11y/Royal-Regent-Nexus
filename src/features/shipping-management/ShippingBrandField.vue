<script setup lang="ts">
import { computed, onDeactivated, onScopeDispose, ref, useId, watch } from 'vue'
import { getActivePinia } from 'pinia'
import { useAuthStore } from '@/stores/auth'
import ShippingOptionMenu from './ShippingOptionMenu.vue'
import { isShippingFactory } from './contracts'
import { listShippingSheetBrands } from '@/api/shippingMail'

const props = defineProps<{ factoryId: string; label?: string }>()
const fieldLabel = computed(() => props.label ?? '品牌')
const brand = defineModel<string>({ default: '' })
const inputId = useId()
const pinia = getActivePinia()
const auth = pinia ? useAuthStore(pinia) : undefined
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

const hiddenBrandKeys = new Set(hiddenBrands.map(brandKey))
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
  <div class="min-w-0 text-[11px] text-slate-500">
    <label :for="inputId">{{ fieldLabel }}</label>
    <div class="relative mt-1">
      <input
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
        :options="brandOptions"
        :option-key="brandKey"
        :notice="brandLoadState === 'loading' ? '正在读取已保存品牌…' : brandLoadState === 'failed' ? '暂时无法读取已保存品牌，可手填或重新打开下拉框。' : ''"
        @open="refreshSavedBrands"
      />
    </div>
  </div>
</template>
