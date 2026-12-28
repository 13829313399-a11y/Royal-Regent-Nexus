<script setup lang="ts">
import { computed } from 'vue'
import { CircleCheck, LoaderCircle, TriangleAlert } from '@lucide/vue'
import type { ShippingScheduleRow } from '@/api/shippingMail'
import type { ScheduleRowFeedback } from './useFactoryScheduleRowLookup'

const props = defineProps<{ feedback?: ScheduleRowFeedback; rowNumber: number; compact?: boolean }>()
const emit = defineEmits<{ choose: [index: number] }>()

function optionLabel(row: ShippingScheduleRow) {
  return [
    row.product_code, `箱唛 ${row.customer_po || '—'}`, row.quantity == null ? '数量待补' : `${row.quantity} 件`,
    row.so_number || row.sales_order_no, row.port, row.planned_ship_date, row.customer,
    row.cartons == null ? '' : `${row.cartons} 箱`, row.gross_weight == null ? '' : `毛重 ${row.gross_weight}`,
    row.net_weight == null ? '' : `净重 ${row.net_weight}`, row.cbm == null ? '' : `${row.cbm} CBM`,
    row.country || row.destination_country, row.brand, row.declare_code, row.remark,
  ].filter(Boolean).join(' · ')
}

const options = computed(() => {
  if (props.feedback?.kind !== 'multiple') return []
  const labels = props.feedback.rows.map(optionLabel)
  const counts = new Map<string, number>()
  for (const label of labels) counts.set(label, (counts.get(label) ?? 0) + 1)
  return labels.map(label => ({ label, indistinguishable: counts.get(label)! > 1 }))
})

const hasDuplicates = computed(() => options.value.some(option => option.indistinguishable))

function choose(event: Event) {
  const select = event.target as HTMLSelectElement
  if (select.value === '') return
  select.closest('td')?.querySelector('input')?.focus()
  emit('choose', Number(select.value))
}
</script>

<template>
  <div v-if="feedback" class="text-[11px] leading-snug" :class="compact ? 'flex shrink-0 items-center' : 'mt-1 max-w-32'">
    <p role="status" :title="compact ? feedback.message : undefined" :class="[
      compact ? 'cursor-help' : 'break-words',
      feedback.kind === 'warning' || feedback.kind === 'error' ? 'text-amber-800' : 'text-emerald-800',
    ]">
      <span :class="{ 'sr-only': compact }">{{ feedback.message }}</span>
      <template v-if="compact">
        <CircleCheck v-if="feedback.kind === 'filled'" aria-hidden="true" class="size-3.5" />
        <LoaderCircle v-else-if="feedback.kind === 'loading'" aria-hidden="true" class="size-3.5 motion-safe:animate-spin" />
        <TriangleAlert v-else-if="feedback.kind !== 'multiple'" aria-hidden="true" class="size-3.5" />
      </template>
    </p>
    <select v-if="feedback.kind === 'multiple'" value="" :aria-label="`第${rowNumber}行选择匹配排期`"
      class="h-7 rounded border border-emerald-200 bg-white px-1 text-emerald-950" :class="compact ? 'w-18' : 'mt-1 w-full'"
      :title="compact && hasDuplicates ? '同信息的排期请在原单核对。' : undefined" @change="choose">
      <option value="" disabled>{{ compact ? '选择排期' : '选择本行排期' }}</option>
      <option v-for="(option, index) in options" :key="index" :value="index" :disabled="option.indistinguishable">{{ option.label }}</option>
    </select>
    <p v-if="hasDuplicates" :class="compact ? 'sr-only' : 'mt-1 text-amber-800'">同信息的排期请在原单核对。</p>
  </div>
</template>
