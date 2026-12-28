<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Button } from '@/components/ui/button'
import { packInspection, packNames, receiptMicros, receiptText, type SemiPacking } from './semiReceiptQuantity'

const props = defineProps<{
  modelValue: SemiPacking[]
  confirmed: boolean
  actual: string
  unit?: string
  disabled?: boolean
}>()
const emit = defineEmits<{
  'update:modelValue': [value: SemiPacking[]]
  'update:confirmed': [value: boolean]
  'update:actual': [value: string]
}>()
const blank = (): SemiPacking => ({ kind: 'BOX', count: '1', per_pack: '' })
const rows = computed(() => (props.modelValue.length ? props.modelValue : [blank()]))
const check = computed(() => packInspection(props.modelValue, props.actual, props.confirmed))
const difference = computed(() => {
  const actual = receiptMicros(props.actual, false)
  return check.value.total === undefined || actual === undefined ? undefined : actual - check.value.total
})
const suggested = ref<string>()
// Only update a blank field or the last quantity this editor supplied.
// Never rewrite a clerk's independent count when the packing list changes.
function update(next: SemiPacking[]) {
  if (props.disabled) return
  emit('update:modelValue', next)
  emit('update:confirmed', false)
  if (props.actual && props.actual !== suggested.value) return
  const { total } = packInspection(next, '', false)
  const value = total === undefined ? '' : receiptText(total)
  suggested.value = value || undefined
  if (value !== props.actual) emit('update:actual', value)
}
function set(index: number, field: keyof SemiPacking, value: string) {
  const next = rows.value.map((p) => ({ ...p }))
  Object.assign(next[index]!, { [field]: value })
  if (field === 'kind' && value === 'LOOSE') next[index]!.count = '1'
  update(next)
}
function subtotal(row: SemiPacking) {
  const n = packInspection([row], '', false).total
  return n === undefined ? '' : receiptText(n) + (props.unit || '')
}
watch(
  () => props.actual,
  (value) => {
    if (value !== suggested.value) suggested.value = undefined
  },
)
watch([() => props.actual, () => JSON.stringify(props.modelValue)], () => {
  if (!props.disabled) emit('update:confirmed', false)
})
</script>
<template>
  <section class="semi-pack-notes" aria-label="箱袋明细（选填）">
    <fieldset :disabled="disabled">
      <div v-for="(r, i) in rows" :key="i" class="pack-line">
        <label
          ><span>{{ i === 0 ? '包装（选填）' : '装法 ' + (i + 1) }}</span>
          <select :value="r.kind" @change="set(i, 'kind', ($event.target as HTMLSelectElement).value)">
            <option v-for="(name, kind) in packNames" :key="kind" :value="kind">{{ name }}</option>
          </select>
        </label>
        <label v-if="r.kind !== 'LOOSE'"
          ><span>{{ packNames[r.kind] }}数</span>
          <input
            :value="r.count"
            inputmode="numeric"
            maxlength="12"
            @input="set(i, 'count', ($event.target as HTMLInputElement).value)"
          />
        </label>
        <label
          ><span
            >{{ r.kind === 'LOOSE' ? '散数' : '每' + packNames[r.kind] + '数量'
            }}{{ unit ? '（' + unit + '）' : '' }}</span
          >
          <input
            :value="r.per_pack"
            inputmode="decimal"
            maxlength="32"
            placeholder="有则填"
            @input="set(i, 'per_pack', ($event.target as HTMLInputElement).value)"
          />
        </label>
        <output v-if="subtotal(r) && rows.length > 1">{{ subtotal(r) }}</output>
        <Button
          v-if="modelValue.length"
          class="pack-remove"
          type="button"
          size="sm"
          variant="ghost"
          @click="update(rows.filter((_, n) => n !== i))"
          >移除</Button
        >
        <Button
          v-if="i === rows.length - 1 && rows.length < 100"
          type="button"
          variant="outline"
          size="sm"
          @click="update([...rows, blank()])"
          >＋ 增加装法 / 散数</Button
        >
      </div>
      <p v-if="check.total !== undefined" role="status">
        包装合计 {{ receiptText(check.total) }} {{ unit
        }}<template v-if="suggested">，已带入实点数，请按实物核对。</template>
      </p>
      <p v-if="check.blocking && check.total === undefined" role="status">{{ check.status }}，请完成或移除该包装行。</p>
      <label v-if="difference" class="pack-check">
        <input
          type="checkbox"
          :checked="confirmed"
          @change="emit('update:confirmed', ($event.target as HTMLInputElement).checked)"
        />
        实点比包装合计{{ difference < 0n ? '少 ' + receiptText(-difference) : '多 ' + receiptText(difference) }}
        {{ unit }}，已核实，按实点总数入库 {{ actual }} {{ unit }}
      </label>
    </fieldset>
  </section>
</template>
<style scoped>
.semi-pack-notes {
  grid-column: 1/-1;
  min-width: 0;
  border-top: 1px dashed var(--border);
  padding: 8px 0 0;
  color: var(--muted-foreground);
  font-size: 13px;
}
fieldset {
  border: 0;
  min-width: 0;
  padding: 0;
  margin: 0;
  display: grid;
  gap: 6px;
}
.pack-line {
  display: flex;
  align-items: flex-end;
  gap: 8px;
  flex-wrap: wrap;
}
.pack-line label {
  display: grid;
  flex: 1 1 95px;
  min-width: 0;
  gap: 4px;
  font-size: 13px;
}
.pack-line label:nth-child(2) {
  flex: 0.8 1 86px;
}
.pack-line label:last-of-type {
  flex: 1.35 1 135px;
}
.pack-line input,
.pack-line select {
  width: 100%;
  min-width: 0;
  min-height: 34px;
  line-height: 1.45;
  color: var(--foreground);
  padding: 5px 8px;
  border: 1px solid var(--input);
  border-radius: 6px;
  background: var(--background);
}
.pack-line output {
  padding-bottom: 7px;
  font-variant-numeric: tabular-nums;
  overflow-wrap: anywhere;
}
.pack-line button {
  flex: none;
  min-height: 34px;
}
.semi-pack-notes .pack-check {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
  color: var(--foreground);
}
.pack-check input[type='checkbox'] {
  width: 17px;
  height: 17px;
  min-height: 17px;
  flex: none;
  accent-color: var(--primary);
}
@media (max-width: 600px) {
  .pack-line {
    display: grid;
    grid-template-columns: 1fr 1fr;
  }
  .pack-line label:last-of-type {
    grid-column: 1/-1;
  }
  .pack-line output {
    grid-column: 1/-1;
    padding: 0;
  }
  .pack-line button:last-child {
    grid-column: 1/-1;
  }
}
</style>
