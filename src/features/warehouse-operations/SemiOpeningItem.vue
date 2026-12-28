<script setup lang="ts">
import { computed } from 'vue'
import type { SemiMasterRecord } from '@/api/semiMaster'
import SemiCatalogField from './SemiCatalogField.vue'

type Item = { item_code: string; item_name: string; process_state: string; unit: string; lot: string; part?: string }
const item = defineModel<Item>({ required: true })
const props = defineProps<{ records: SemiMasterRecord[]; raw?: boolean }>()
const products = computed(() => props.records.filter((r) => r.kind === 'PRODUCT'))
const states = computed(() => props.records.filter((r) => r.kind === 'PROCESS_STATE'))
const units = computed(() => props.records.filter((r) => r.kind === 'UNIT'))
const selected = computed(() => products.value.find((r) => r.code === item.value.item_code))
const productUnit = computed(() => units.value.find((r) => r.code === selected.value?.unit_code))
const expectedUnit = computed(() => productUnit.value?.ledger_name || productUnit.value?.name || '')
const conflict = computed(
  () =>
    !!selected.value &&
    (item.value.item_name !== selected.value.name ||
      (!!expectedUnit.value && item.value.unit !== expectedUnit.value) ||
      (!props.raw && !!selected.value.part && item.value.part !== selected.value.part)),
)
const title = computed(() => (props.raw ? '原料' : '产品'))

function picked(record: SemiMasterRecord) {
  const unit = units.value.find((r) => r.code === record.unit_code)
  Object.assign(item.value, { item_name: record.name, unit: unit?.ledger_name || unit?.name || '' })
  if (!props.raw) item.value.part = record.part || ''
}
function clearIfChanged(code: string) {
  if (code !== item.value.item_code) {
    Object.assign(item.value, { item_name: '', unit: '', process_state: '' })
    if (!props.raw) item.value.part = ''
  }
  item.value.item_code = code
}
</script>
<template>
  <label
    >{{ title }}编码<SemiCatalogField
      :key="raw ? 'raw' : 'product'"
      :model-value="item.item_code"
      @update:model-value="clearIfChanged"
      :records="products"
      by-code
      allow-paper
      :label="title + '编码'"
      @picked="picked"
  /></label>
  <label
    >{{ title }}名称<input
      v-model.trim="item.item_name"
      :readonly="!!selected && selected.name === item.item_name"
      maxlength="128"
  /></label>
  <label v-if="!raw"
    >部位<input v-model.trim="item.part" :readonly="!!selected?.part && item.part === selected.part" maxlength="128"
  /></label>
  <label
    >{{ raw ? '原料工序' : '加工状态'
    }}<SemiCatalogField
      v-model="item.process_state"
      :records="states"
      allow-paper
      :label="raw ? '原料工序' : '加工状态'"
      :max-length="64"
  /></label>
  <label
    >原单位
    <input
      v-if="expectedUnit && item.unit === expectedUnit"
      :aria-label="raw ? '原料原单位' : '产品原单位'"
      readonly
      :value="item.unit"
    />
    <select v-else v-model="item.unit" :aria-label="raw ? '原料原单位' : '产品原单位'">
      <option value="">请选择</option>
      <option v-if="item.unit && !units.some((u) => (u.ledger_name || u.name) === item.unit)" :value="item.unit">
        {{ item.unit }}（待核）
      </option>
      <option v-for="u in units" :key="u.id" :value="u.ledger_name || u.name">
        {{ u.name }}{{ u.status === 'INACTIVE' ? '（历史停用）' : '' }}
      </option>
    </select>
  </label>
  <label>原批号<input v-model.trim="item.lot" maxlength="128" /></label>
  <div v-if="selected && conflict" class="carry-wide" role="status">
    <span
      >{{ title }}档案为
      {{ [selected.name, selected.part, expectedUnit].filter(Boolean).join(' · ') }}，请核对原单。</span
    >
    <button type="button" class="semi-source-link" @click="picked(selected)">按档案带入</button>
  </div>
</template>
