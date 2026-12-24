<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { getActivePinia } from 'pinia'
import { Building2, ChevronDown } from '@lucide/vue'
import { listShippingFactories, type FactoryAttribution, type FactoryRow } from '@/api/shippingMail'
import { useAuthStore } from '@/stores/auth'
import { getApiErrorMessage } from '@/lib/http'
import { factoryNameKey } from './factoryAttribution'

type Cargo = FactoryAttribution & {
  contract?: string; salesConf?: string; filingCode?: string; itemNo?: string; declareCode?: string
  name?: string; description?: string; quantity?: number | null; qty?: number | null
}
const props = defineProps<{ factoryId: string; lines: Cargo[]; carrier?: string; suggestedCarrier?: string; suggestOnly?: boolean }>()
const emit = defineEmits<{ carrier: [company: string]; suggestion: [company: string] }>()
const pinia = getActivePinia()
const auth = pinia ? useAuthStore(pinia) : undefined
const allowed = computed(() => auth?.can('shipping:read', props.factoryId))
const open = ref(false)
const loading = ref(false)
const error = ref('')
const rows = ref<FactoryRow[]>([])
const factories = computed(() => new Map(rows.value.filter(r => r.active).map(r => [r.id, r])))
const assigned = computed(() => props.lines.filter(l => !!l.actualFactoryId))
const stale = (line: Cargo) => !!line.actualFactoryId && (!factories.value.has(line.actualFactoryId)
  || factories.value.get(line.actualFactoryId)?.version !== line.factoryVersion)
const hasStale = computed(() => !loading.value && !error.value && assigned.value.some(stale))
const summary = computed(() => {
  const names = new Map<string, number>()
  for (const line of assigned.value) {
    const name = line.factorySnapshot?.chinese || factories.value.get(line.actualFactoryId!)?.chinese
    if (name) names.set(name, (names.get(name) ?? 0) + 1)
  }
  return [...names].map(([name, n]) => name + ' ' + n + ' 行').join('　')
})
const carriers = computed(() => {
  const groups = assigned.value.map(l => factories.value.get(l.actualFactoryId!)?.carriers ?? [])
  return groups[0]?.filter(c => groups.every(group => group.some(name => factoryNameKey(name) === factoryNameKey(c)))) ?? []
})
let generation = 0
async function load() {
  if (!allowed.value) return
  const ticket = ++generation
  loading.value = true
  error.value = ''
  try {
    const result = await listShippingFactories(props.factoryId)
    if (ticket === generation) rows.value = result
  } catch (cause) {
    if (ticket === generation) error.value = getApiErrorMessage(cause)
  } finally {
    if (ticket === generation) loading.value = false
  }
}
watch([() => props.factoryId, () => auth?.currentUser?.id, allowed], () => {
  generation++
  open.value = false
  rows.value = []
  void load()
}, { immediate: true })
onBeforeUnmount(() => { generation++ })

function assign(line: Cargo, event: Event) {
  const row = factories.value.get((event.target as HTMLSelectElement).value)
  delete line.factorySnapshot
  delete line.factoryReview
  if (row) {
    line.actualFactoryId = row.id
    line.factoryVersion = row.version
  } else {
    delete line.actualFactoryId
    delete line.factoryVersion
  }
}

// Re-evaluate only recommendations. A company from the mail or a manual choice takes priority.
watch(() => props.lines.map(l => [l.actualFactoryId, l.factoryVersion]), () => {
  if (!allowed.value || loading.value || error.value || props.carrier === undefined) return
  if (props.carrier !== (props.suggestedCarrier || '')) return
  const automatic = !hasStale.value && assigned.value.length === props.lines.length && carriers.value.length === 1
    ? carriers.value[0]! : ''
  if (props.carrier !== automatic) {
    emit('suggestion', automatic)
    emit('carrier', automatic)
  }
})
</script>

<template>
  <section v-if="!suggestOnly && allowed && lines.length" aria-label="拼柜工厂归属" class="my-2 rounded-lg border border-emerald-100 bg-white text-xs">
    <button type="button" :aria-expanded="open" class="flex w-full flex-wrap items-center gap-2 px-3 py-2.5 text-left text-emerald-900" @click="open = !open; if (open) load()">
      <Building2 class="size-4" /><strong>工厂归属</strong>
      <span class="text-slate-500">{{ assigned.length }} / {{ lines.length }} 行</span>
      <span>{{ summary }}</span>
      <span v-if="hasStale" class="text-amber-800">工厂已修改或停用，请重新选择</span>
      <span v-if="lines.some(line => line.factoryReview)" class="text-amber-800">工厂信息有冲突或未匹配，请逐行核对</span>
      <span class="ml-auto font-medium">{{ open ? '收起' : '按行设置' }}</span><ChevronDown class="size-4" :class="{ 'rotate-180': open }" />
    </button>
    <div v-if="open" class="border-t border-emerald-100 p-3">
      <p v-if="error" role="alert" class="text-rose-800">{{ error }} <button type="button" class="underline" @click="load">重试</button></p>
      <p v-else-if="loading" role="status">正在读取工厂…</p>
      <template v-else>
        <p class="mb-2 text-slate-600">同一柜可逐行选择不同工厂。未指定的明细保持空白。</p>
        <div class="max-h-64 overflow-y-auto">
          <div v-for="(line, i) in lines" :key="i" class="grid items-center gap-2 border-t border-slate-100 py-1.5 sm:grid-cols-[minmax(0,1fr)_minmax(160px,30%)]">
            <span class="min-w-0 break-words"><strong class="mr-2 text-slate-500">第 {{ i + 1 }} 行</strong>
              {{ line.contract || line.salesConf || '未填合同' }} · {{ line.filingCode || line.itemNo || line.declareCode || '未填货号' }}
              <span class="ml-2 text-slate-600">{{ line.description || line.name }}</span>
              <span v-if="line.quantity != null || line.qty != null" class="ml-2 text-slate-600">数量 {{ line.quantity ?? line.qty }}</span>
              <span v-if="line.factoryReview" class="ml-2 text-amber-800">待核对</span>
            </span>
            <select :aria-label="'第' + (i + 1) + '行所属工厂'" :value="stale(line) ? 'stale' : line.actualFactoryId || ''" class="h-8 min-w-0 rounded-md border px-2" :class="stale(line) ? 'border-amber-500' : 'border-emerald-200'" @change="assign(line, $event)">
              <option v-if="stale(line)" disabled value="stale">{{ line.factorySnapshot?.chinese || '原工厂' }} · 请重新选择</option>
              <option value="">未指定工厂</option>
              <option v-for="row in factories.values()" :key="row.id" :value="row.id">{{ row.chinese }} · {{ row.english }}</option>
            </select>
          </div>
        </div>
        <div v-if="carrier !== undefined && assigned.length && !hasStale" class="mt-2 flex flex-wrap items-center gap-2 text-slate-600">
          <span>当前运输公司　{{ carrier || '待填写' }}</span>
          <template v-if="carriers.length">
            <span>可选</span>
            <button v-for="company in carriers" :key="company" type="button" class="rounded-md border border-emerald-200 px-2 py-1 text-emerald-900 hover:bg-emerald-50" :aria-pressed="carrier === company" @click="emit('suggestion', ''); emit('carrier', company)">{{ company }}</button>
          </template>
          <span v-else>没有共同的运输公司，请核对表头</span>
        </div>
      </template>
    </div>
  </section>
</template>
