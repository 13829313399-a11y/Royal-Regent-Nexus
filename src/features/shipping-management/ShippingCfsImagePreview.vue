<script setup lang="ts">
import { computed } from 'vue'
import type { ShippingMailLine } from '@/api/shippingMail'

const props = defineProps<{ filename: string; rows: ShippingMailLine[] }>()
const columns = [
  { key: 'booking_no', label: 'CFS SO NO' },
  { key: 'customer_po', label: 'PO#' },
  { key: 'client', label: '客户' },
  { key: 'product_code', label: '货号' },
  { key: 'cartons', label: '箱数', numeric: true },
  { key: 'boards', label: '卡板', numeric: true },
  { key: 'gross_weight', label: '毛重', numeric: true },
  { key: 'cbm', label: 'CBM', numeric: true },
  { key: 'factory', label: '厂名' },
  { key: 'closing', label: 'CLOSING' },
] as const
const totalKeys = ['cartons', 'boards', 'gross_weight', 'cbm'] as const
const formatter = new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 6, useGrouping: false })
const totals = computed(() => totalKeys.map(key => {
  const values = props.rows.map(row => row[key]).filter(value => typeof value === 'number')
  return values.length ? formatter.format(values.reduce((sum, value) => sum + value, 0)) : '—'
}))
</script>

<template>
  <div class="mt-3 overflow-x-auto rounded-lg border border-emerald-100 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-emerald-600" role="region" :aria-label="`CFS 出货明细 ${filename}`" tabindex="0">
    <table class="w-full min-w-[740px] whitespace-nowrap text-left text-[12px] tabular-nums text-slate-700">
      <caption class="bg-white px-3 py-2 text-left font-semibold text-emerald-950">CFS 出货明细 · {{ filename }}</caption>
      <thead class="bg-emerald-50 text-emerald-900">
        <tr>
          <th v-for="column in columns" :key="column.key" scope="col" class="px-3 py-2 font-medium" :class="'numeric' in column && 'text-right'">{{ column.label }}</th>
        </tr>
      </thead>
      <tbody class="divide-y divide-emerald-50 bg-white">
        <tr v-for="(row, index) in rows" :key="index">
          <td v-for="column in columns" :key="column.key" class="px-3 py-2" :class="'numeric' in column && 'text-right'">{{ row[column.key] ?? '—' }}</td>
        </tr>
      </tbody>
      <tfoot class="border-t border-emerald-100 bg-emerald-50/70 font-semibold text-emerald-950">
        <tr>
          <th scope="row" colspan="4" class="px-3 py-2">已识别合计</th>
          <td v-for="(key, index) in totalKeys" :key="key" class="px-3 py-2 text-right">{{ totals[index] }}</td>
          <td colspan="2" />
        </tr>
      </tfoot>
    </table>
  </div>
</template>
