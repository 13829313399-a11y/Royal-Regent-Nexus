<script setup lang="ts">
import { computed, ref, shallowRef, watch } from 'vue'
import { readInventoryMonth, type InventoryMonthRow } from '@/api/cartonInventoryMonth'
import { getApiErrorMessage } from '@/lib/http'
import { formatMoney } from '../orderLedgerPresentation'

const props = defineProps<{
  factoryId: string
  viewerKey: string
  period: string
  customer: string
  search: string
  refreshKey: number
  connected: boolean
}>()
const rows = shallowRef<InventoryMonthRow[]>([])
const reload = ref(0)
const pending = ref(false)
const error = ref('')
watch(() => [props.factoryId, props.viewerKey, props.period, props.refreshKey, props.connected, reload.value],
  async (_, __, cleanup) => {
    rows.value = []
    error.value = ''
    pending.value = false
    if (!props.connected || !props.period) return
    const controller = new AbortController()
    cleanup(() => controller.abort())
    pending.value = true
    try {
      const result = await readInventoryMonth(props.factoryId, props.period, controller.signal)
      if (!controller.signal.aborted) rows.value = result
    } catch (reason) {
      if (!controller.signal.aborted) error.value = getApiErrorMessage(reason)
    } finally {
      if (!controller.signal.aborted) pending.value = false
    }
  }, { immediate: true })

function customerLabel(row: InventoryMonthRow) {
  return row.customer_name.trim() || row.customer_code.trim() || '未标明客户'
}
const visible = computed(() => {
  const keyword = props.search.trim().toLowerCase()
  return rows.value.filter(row =>
    (props.customer === '全部客户' || props.customer === row.customer_name)
    && [customerLabel(row), row.customer_code, row.currency, props.period].some(text => text.toLowerCase().includes(keyword)))
})
const fields = ['opening_quantity', 'inbound_quantity', 'outbound_quantity', 'adjustment_quantity', 'ending_quantity'] as const
function quantity(field: typeof fields[number], raw: string) {
  const value = Number(raw)
  const delta = field === 'outbound_quantity' ? -value : value
  const signed = field !== 'opening_quantity' && field !== 'ending_quantity'
  const reversal = value < 0 && (field === 'inbound_quantity' || field === 'outbound_quantity')
  return (signed && delta > 0 ? '+' : '') + (delta || 0).toLocaleString('zh-CN', { maximumFractionDigits: 4 })
    + (reversal ? '（净冲销）' : '')
}
</script>

<template>
  <section aria-label="实时库存月报" class="min-w-0 overflow-hidden rounded-xl border bg-card">
    <div class="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
      <div>
        <h2 class="font-bold">{{ period }} 实时库存月报</h2>
        <p class="mt-1 text-xs text-muted-foreground">按已入账流水计算，正负号表示库存增减。查看或刷新不会更改草稿和签核。</p>
      </div>
      <button type="button" class="carton-workspace-button" :disabled="pending || !connected || !period" @click="reload++">刷新月报</button>
    </div>
    <p v-if="error" role="alert" class="px-4 pb-4 text-sm text-destructive">月报读取失败，请刷新重试。{{ error }}</p>
    <p v-else-if="!connected || !period || pending || !visible.length" role="status" class="px-4 pb-4 text-sm text-muted-foreground">
      {{ !connected ? '后端未连接，无法读取实时库存。' : !period ? '请选择报表月份。' : pending ? '正在读取库存…' : '本月没有符合条件的库存记录。' }}
    </p>
    <div v-else tabindex="0" role="region" aria-label="分客户、币种及单位的库存数量和金额" class="max-h-80 overflow-auto border-t focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring">
      <table class="w-full min-w-[800px] text-right text-sm tabular-nums">
        <thead class="sticky top-0 bg-muted text-xs text-muted-foreground">
          <tr><th class="px-4 py-2 text-left">客户</th><th v-for="label in ['单位', '期初', '入库', '出库', '调整', '期末', '期末金额']" :key="label" class="px-4 py-2">{{ label }}</th></tr>
        </thead>
        <tbody v-for="row in visible" :key="JSON.stringify([row.customer_code, row.currency])" class="border-t">
          <tr v-for="(unit, index) in row.quantities_by_unit" :key="unit.unit" class="hover:bg-muted/50">
            <th v-if="!index" :rowspan="row.quantities_by_unit.length" scope="rowgroup" class="max-w-64 break-all px-4 py-3 text-left">
              {{ customerLabel(row) }}
              <span v-if="row.customer_name && row.customer_code" class="block text-xs font-normal text-muted-foreground">{{ row.customer_code }}</span>
            </th>
            <td class="px-4 py-2">{{ unit.unit || '未标明' }}</td>
            <td v-for="field in fields" :key="field" class="whitespace-nowrap px-4 py-2" :class="{ 'font-bold text-primary': field === 'ending_quantity' }">{{ quantity(field, unit[field]) }}</td>
            <td v-if="!index" :rowspan="row.quantities_by_unit.length" class="whitespace-nowrap px-4 py-3 font-semibold">
              <span v-if="row.ending_amount === null" class="text-amber-800">待核价</span>
              <template v-else>{{ formatMoney(Number(row.ending_amount), row.currency) }}</template>
              <span class="ml-1 text-xs font-normal text-muted-foreground">{{ row.currency }}</span>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </section>
</template>
