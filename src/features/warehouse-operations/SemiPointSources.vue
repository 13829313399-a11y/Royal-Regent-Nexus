<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { Button } from '@/components/ui/button'
import type { WarehouseDocument } from '@/api/warehouseOperations'
import { allocationsFor, type PointAllocation } from './semiPointAllocation'
import { semiVoucher } from './semiPresentation'

const props = defineProps<{
  allocations: PointAllocation[]
  point: string
  unit: string
  lookup: (id: string) => WarehouseDocument | undefined
  prefix?: string
  disabled?: boolean
}>()
const onlySend = defineModel<string>('onlySend', { default: '' })
const label = (text: string) => (props.prefix || '') + text
const filledZero = ref('')
const sourceList = ref<HTMLElement>()
function focusAmount(row: PointAllocation) {
  const number = items.value.find((i) => i.row === row)?.n
  if (number)
    void nextTick(() =>
      sourceList.value?.querySelector<HTMLInputElement>('[data-source="' + number + '"] input')?.focus(),
    )
}
const items = computed(() =>
  props.allocations.map((row, i) => {
    const doc = props.lookup(row.send_id)
    const voucher = [semiVoucher(doc?.data.source_no) || doc?.business_date, doc?.data.source_line]
      .filter(Boolean)
      .join(' / ')
    return { row, n: i + 1, doc, voucher }
  }),
)
const sole = computed(() => items.value.find((a) => a.row.send_id === onlySend.value))
const visibleRows = computed(() => (sole.value ? [sole.value] : items.value))
// Only a deliberate choice can attribute the entire output to one original.
// Never silently move consumption or replace an existing split.
const touched = computed(() => props.allocations.filter((r) => r.consumed_quantity || r.output_quantity))
function canChoose(row: PointAllocation) {
  return !props.disabled && !row.output_quantity && touched.value.every((a) => a === row)
}
function choose(row: PointAllocation) {
  const doc = props.lookup(row.send_id)
  if (!doc || !canChoose(row)) return
  if (!row.consumed_quantity && allocationsFor([doc])[0]?.consumed_quantity === '0') {
    row.consumed_quantity = '0'
    filledZero.value = row.send_id
  }
  row.output_quantity = props.point
  onlySend.value = row.send_id
  focusAmount(row)
}
function split() {
  const row = sole.value?.row
  if (!row || props.disabled) return
  if (row.send_id === filledZero.value && row.consumed_quantity === '0') row.consumed_quantity = ''
  filledZero.value = ''
  row.output_quantity = ''
  onlySend.value = ''
  focusAmount(row)
}
watch(
  () => props.point,
  (value) => {
    if (sole.value && !props.disabled) sole.value.row.output_quantity = value
  },
  { flush: 'sync' },
)
</script>

<template>
  <div ref="sourceList" class="point-sources">
    <header>
      <strong>{{ sole ? '本次只用一笔原发' : '原料发出 · ' + items.length + ' 笔' }}</strong>
      <Button
        v-if="sole"
        type="button"
        size="sm"
        variant="link"
        :disabled="disabled"
        :aria-label="label('改为多笔分配')"
        @click="split"
        >改为多笔分配</Button
      >
      <small v-else>未用的原发留空。只用一笔时可带出本次全部产出。</small>
    </header>
    <div class="point-source" :data-source="n" v-for="{ row, n, doc, voucher } in visibleRows" :key="row.send_id">
      <div class="source">
        <div>
          <strong>{{ voucher || '原发已变化，请重读' }}</strong>
          <small>{{
            [doc?.data.item_code, doc?.data.process_state, doc?.business_date].filter(Boolean).join(' · ')
          }}</small>
          <span>待核销 {{ doc?.input_pending_quantity ?? '待核' }} {{ doc?.data.unit }}</span>
        </div>
        <Button
          v-if="!sole"
          size="sm"
          type="button"
          variant="outline"
          :disabled="!doc || !canChoose(row)"
          :aria-label="label('只用原发' + n)"
          :title="canChoose(row) ? '将实点产出全部归到这笔原发' : '已填分配，请先核对并清空分配，保留本笔实耗'"
          @click="choose(row)"
          >只用这笔</Button
        >
      </div>
      <label
        >实耗（{{ doc?.data.unit }}）
        <input
          v-model.trim="row.consumed_quantity"
          :disabled="disabled"
          inputmode="decimal"
          :aria-label="label('原发核销量' + n)"
          placeholder="无新增填 0"
          @input="filledZero = ''"
        />
      </label>
      <label
        >{{ sole ? '本次产出（自动）' : '本次产出分配' }} · {{ unit }}
        <input
          v-model.trim="row.output_quantity"
          :readonly="!!sole"
          :disabled="disabled"
          inputmode="decimal"
          :aria-label="label('原发产出分配' + n)"
        />
      </label>
    </div>
    <slot v-if="!sole" />
  </div>
</template>

<style scoped>
.point-sources {
  grid-column: 1/-1;
  min-width: 0;
  margin-top: 8px;
  border-top: 1px solid var(--border);
  font-size: 13px;
  container-type: inline-size;
}
.point-sources header,
.source {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 6px;
  align-items: center;
}
.point-sources header {
  padding: 8px 0 4px;
}
.point-sources small {
  display: block;
  color: var(--muted-foreground);
  font-size: 12px;
}
.point-source {
  display: grid;
  grid-template-columns: minmax(0, 1.6fr) repeat(2, minmax(0, 1fr));
  gap: 8px 14px;
  align-items: center;
  padding: 8px 0;
  border-bottom: 1px solid var(--border);
}
.point-source:last-child {
  border-bottom: none;
}
.source div {
  flex: 1 1 140px;
  min-width: 0;
  overflow-wrap: anywhere;
}
.source span {
  color: var(--primary);
}
.point-source label {
  display: grid;
  min-width: 0;
  gap: 4px;
  align-content: start;
}
.point-source input {
  min-width: 0;
  width: 100%;
  min-height: 36px;
  border: 1px solid var(--input);
  border-radius: var(--radius);
  padding: 6px 9px;
  background: var(--card);
  font-size: 14px;
}
.point-source input:read-only {
  background: var(--muted);
}
.point-source input:focus-visible {
  outline: 2px solid var(--ring);
  outline-offset: 1px;
}
@container (max-width:620px) {
  .point-source {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .source {
    grid-column: 1/-1;
  }
}
@container (max-width:278px) {
  .point-source {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
