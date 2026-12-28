<script setup lang="ts">
import { remainingBundles } from './receiptPackaging'
import { computed, ref, useId } from 'vue'
import { ChevronDown } from '@lucide/vue'
import { PopoverContent, PopoverRoot, PopoverTrigger } from 'reka-ui'
import { Button } from '@/components/ui/button'
import type { WarehouseBatch } from '@/api/warehouseOperations'
import { fabricQuantity } from './fabricDisplay'

const props = defineProps<{
  choices: WarehouseBatch[]
  rows: { batch: WarehouseBatch; quantity: string }[]
  errors: Record<string, string>
  selectionLabel?: string
  disabled?: boolean
  dropdown: boolean
}>()
const emit = defineEmits<{
  pick: [id: string, checked: boolean]
  remove: [id: string]
  quantity: [id: string, value: string]
}>()
const id = useId()
const open = ref(false)
function closePickerOnEscape(event: KeyboardEvent) {
  if (!open.value) return
  event.stopPropagation()
  event.preventDefault()
  open.value = false
}
const selected = computed(() => new Set(props.rows.map(row => row.batch.id)))
const options = computed(() => {
  const [first, ...additional] = props.rows
  const choices = [...(first ? [first.batch] : []), ...props.choices]
  const known = new Set(choices.map(batch => batch.id))
  return [...choices, ...additional.map(row => row.batch).filter(batch => !known.has(batch.id))]
})
const place = (batch: WarehouseBatch) => batch.location_label || batch.location
const code = (batch: WarehouseBatch) => [
  batch.lot && `${batch.material_category === 'FABRIC' ? '缸号' : '批号'} ${batch.lot}`,
  batch.roll_no && `卷号 ${batch.roll_no}`,
].filter(Boolean).join(' · ')
const available = (batch: WarehouseBatch) => `可发 ${fabricQuantity(batch.available_quantity)} ${batch.unit}`
const batchLabel = (batch: WarehouseBatch) => [place(batch), code(batch) || '未标缸批', available(batch)].filter(Boolean).join(' · ')
const triggerText = computed(() => {
  if (props.rows.length > 1) return `已选 ${props.rows.length} 批`
  return props.selectionLabel || (props.rows[0] ? batchLabel(props.rows[0].batch) : '请选择出库批次')
})
</script>

<template>
  <div class="issue-batch-field">
    <label v-if="dropdown" :for="id">出库批次</label>
    <PopoverRoot v-if="dropdown" v-model:open="open">
      <PopoverTrigger :id="id" type="button" class="issue-batch-trigger" aria-label="出库批次"
        :aria-describedby="`${id}-selection`" :disabled="disabled" :title="triggerText"
        @keydown.esc="closePickerOnEscape">
        <span :id="`${id}-selection`">{{ triggerText }}</span><ChevronDown :size="15" aria-hidden="true" />
      </PopoverTrigger>
      <!-- Keep the options inside the existing modal focus scope. -->
      <PopoverContent align="start" :side-offset="4" :collision-padding="12" aria-label="可选出库批次"
        @keydown.esc="closePickerOnEscape">
        <div class="issue-choice-list">
          <label v-for="batch in options" :key="batch.id">
            <input type="checkbox" :checked="selected.has(batch.id)"
              :disabled="disabled || (selected.has(batch.id) ? rows.length === 1 : rows.length >= 100)"
              @change="emit('pick', batch.id, ($event.target as HTMLInputElement).checked)" />
            <span>{{ batchLabel(batch) }}<small>{{ batch.source_no || batch.received_on }} · {{ batch.id.slice(-8) }}</small></span>
          </label>
        </div>
      </PopoverContent>
    </PopoverRoot>
    <details v-else-if="options.length > 1" class="legacy-issue-choice">
      <summary>选择同物料其他批次<template v-if="rows.length > 1"> · 已选 {{ rows.length }} 批</template></summary>
      <div class="issue-choice-list">
        <label v-for="batch in options.slice(1)" :key="batch.id">
          <input type="checkbox" :checked="selected.has(batch.id)" :disabled="rows.length >= 100 && !selected.has(batch.id)"
            @change="emit('pick', batch.id, ($event.target as HTMLInputElement).checked)" />
          <span>{{ batchLabel(batch) }}<small>{{ batch.source_no || batch.received_on }} · {{ batch.id.slice(-8) }}</small></span>
        </label>
      </div>
    </details>
    <small v-if="rows.length === 1 && rows[0]?.batch.material_category === 'FABRIC'" class="text-muted-foreground">
      {{ remainingBundles(rows[0].batch) }}
    </small>
    <small v-for="{batch, quantity} in rows.filter(r => r.batch.spool_rule)" :key="batch.id" class="text-muted-foreground">
      {{ place(batch) }} · {{ batch.spool_rule?.supplier }} · {{ Number(quantity) > 0 ? '发料后自动登记 ' + Number(quantity) * (batch.spool_rule?.factor ?? 0) + ' 筒' : '按实发量自动记筒' }}
    </small>
    <div v-if="rows.length > 1" class="issue-row-list" :class="{ 'legacy-issue-rows': !dropdown }" role="group" aria-label="逐批实发数量">
      <div v-for="({ batch, quantity }, index) in rows" :key="batch.id" class="issue-row">
        <div><strong>{{ place(batch) }}</strong><small v-if="code(batch)">{{ code(batch) }}</small>
          <small v-if="batch.material_category === 'FABRIC'">{{ remainingBundles(batch) }}</small>
        </div>
        <span class="issue-available">{{ available(batch) }}</span>
        <label>本次实发
          <input :value="quantity" :aria-label="`第 ${index + 1} 批实发数量`" aria-required="true" inputmode="decimal" maxlength="32"
            :aria-invalid="!!errors[batch.id]" :aria-describedby="errors[batch.id] ? `${id}-error-${index}` : undefined"
            @input="emit('quantity', batch.id, ($event.target as HTMLInputElement).value.trim())" />
        </label>
        <Button v-if="!dropdown" type="button" size="sm" variant="ghost" :aria-label="`移除第 ${index + 1} 批`" @click="emit('remove', batch.id)">移除</Button>
        <p v-if="errors[batch.id]" :id="`${id}-error-${index}`" class="issue-row-error" role="alert">{{ errors[batch.id] }}</p>
      </div>
    </div>
  </div>
</template>

<style scoped>
.issue-batch-field { min-width: 0; }
.issue-batch-field > label { display: block; margin-bottom: 6px; color: var(--foreground); font-size: 13px; }
.issue-batch-trigger { display: flex; align-items: center; justify-content: space-between; gap: 8px; width: 100%; min-height: 36px; padding: 8px 10px; border: 1px solid var(--input); border-radius: 6px; background: var(--background); color: var(--foreground); font-size: 13px; text-align: left; cursor: pointer; }
.issue-batch-trigger span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.issue-batch-trigger svg { flex: none; }
.issue-batch-trigger:focus-visible, .issue-choice-list label:focus-within { outline: 2px solid var(--ring); outline-offset: -2px; }
.issue-choice-list { width: var(--reka-popover-trigger-width); max-height: min(220px, var(--reka-popover-content-available-height)); overflow: auto; overscroll-behavior: contain; border: 1px solid var(--border); border-radius: 6px; background: var(--popover); color: var(--popover-foreground); box-shadow: 0 4px 14px #0f172a26; font-size: 13px; }
.issue-choice-list label { display: flex; gap: 10px; align-items: center; padding: 7px 10px; cursor: pointer; }
.issue-choice-list label + label { border-top: 1px solid var(--border); }
.legacy-issue-choice { margin-top: 8px; color: var(--foreground); font-size: 13px; }
.legacy-issue-choice summary { width: fit-content; color: var(--primary); cursor: pointer; padding-block: 6px; }
.legacy-issue-choice .issue-choice-list { width: auto; max-height: 180px; box-shadow: none; }
.legacy-issue-rows { margin-top: 10px; border-radius: 8px; overflow: hidden; }
.legacy-issue-rows .issue-row { grid-template-columns: minmax(0, 1fr) minmax(75px, .52fr) minmax(85px, .55fr) auto; padding: 9px 12px; }
.issue-choice-list label:hover { background: var(--accent); }
.issue-choice-list input { flex: none; accent-color: var(--primary); }
.issue-choice-list small, .issue-row small { display: block; color: var(--muted-foreground); font-size: 12px; }
.issue-row-list { margin-top: 8px; border: 1px solid var(--border); border-radius: 6px; }
.issue-row { display: grid; grid-template-columns: minmax(0, 1fr) minmax(75px, .52fr) minmax(85px, .55fr); align-items: center; gap: 6px 12px; padding: 8px 10px; font-size: 13px; }
.issue-row + .issue-row { border-top: 1px solid var(--border); }
.issue-row strong { overflow-wrap: anywhere; }
.issue-available { color: var(--muted-foreground); font-variant-numeric: tabular-nums; }
.issue-row label { display: grid; gap: 3px; color: var(--muted-foreground); }
.issue-row input { min-width: 0; width: 100%; padding: 6px 8px; border: 1px solid var(--border); border-radius: 6px; background: var(--background); color: var(--foreground); font: inherit; }
.issue-row input:focus-visible { outline: 2px solid var(--ring); outline-offset: 2px; }
.issue-row input[aria-invalid='true'] { border-color: var(--destructive); }
.issue-row-error { grid-column: 1 / -1; color: var(--destructive); font-size: 12px; }
@media (max-width: 640px) {
  .issue-batch-trigger, .issue-choice-list label { min-height: 44px; }
  .issue-row, .legacy-issue-rows .issue-row { grid-template-columns: minmax(0, 1fr) minmax(90px, .7fr); }
  .legacy-issue-rows button { justify-self: end; }
  .issue-row input { min-height: 40px; font-size: 16px; }
}
</style>
