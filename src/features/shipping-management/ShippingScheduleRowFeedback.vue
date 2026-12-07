<script setup lang="ts">
import { computed } from 'vue'
import type { ShippingScheduleRow } from '@/api/shippingMail'
import type { ScheduleRowFeedback } from './useFactoryScheduleRowLookup'

const props = defineProps<{ feedback?: ScheduleRowFeedback; rowNumber: number }>()
const emit = defineEmits<{ choose: [index: number] }>()

function optionLabel(row: ShippingScheduleRow) {
  return [
    row.so_number || row.sales_order_no, row.port, row.planned_ship_date, row.customer,
    row.customer_po && `PO ${row.customer_po}`, row.quantity == null ? '' : `${row.quantity} 件`,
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

function choose(event: Event) {
  const select = event.target as HTMLSelectElement
  if (select.value === '') return
  select.closest('td')?.querySelector('input')?.focus()
  emit('choose', Number(select.value))
}
</script>

<template>
  <div v-if="feedback" class="mt-1 max-w-32 text-[11px] leading-snug">
    <p role="status" class="break-words" :class="feedback.kind === 'warning' || feedback.kind === 'error' ? 'text-amber-800' : 'text-emerald-800'">{{ feedback.message }}</p>
    <select v-if="feedback.kind === 'multiple'" value="" :aria-label="`第${rowNumber}行选择匹配排期`" class="mt-1 h-7 w-full rounded border border-emerald-200 bg-white px-1 text-emerald-950" @change="choose">
      <option value="" disabled>选择本行排期</option>
      <option v-for="(option, index) in options" :key="index" :value="index" :disabled="option.indistinguishable">{{ option.label }}</option>
    </select>
    <p v-if="options.some(option => option.indistinguishable)" class="mt-1 text-amber-800">同信息的排期请在原单核对。</p>
  </div>
</template>
