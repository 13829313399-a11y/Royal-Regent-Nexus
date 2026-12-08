<script setup lang="ts">
import { computed, ref, shallowRef, watch } from 'vue'
import { ArrowLeft, ArrowRight, History, RefreshCw, Search } from '@lucide/vue'
import { getApiErrorMessage } from '@/lib/http'
import { readScheduleSummary, schedulePoint, schedulePointKey, type SchedulePoint, type ScheduleSummaryRow } from '@/features/carton-procurement/scheduleSummary'
import { scheduleBatchGroupKey, SCHEDULE_BATCH_LIMIT } from '@/features/carton-procurement/scheduleBatch'
import type { ScheduleWorkView } from '@/features/carton-procurement/scheduleWorkViews'

const props = defineProps<{
  factoryId: string; revision: number; initialCustomer: string; initialSearch: string; canWork: (customer: string) => boolean; actionBusy: boolean; canMark: (customer: string) => boolean; draftLabel?: string
}>()
const emit = defineEmits<{
  history: []; source: [point: SchedulePoint]; order: [row: ScheduleSummaryRow]; batch: [rows: ScheduleSummaryRow[]]
  resume: [event: MouseEvent]; mark: [row: ScheduleSummaryRow]; review: [row: ScheduleSummaryRow]; linked: [orderNo: string]
}>()
const cards = [
  { key: 'ATTENTION', label: '当前需处理' },
  { key: 'FUTURE', label: '后续待安排' },
  { key: 'ORDERED', label: '已下单／历史' },
  { key: 'ALL', label: '全部' },
] as const
const pageSize = 50
const queue = ref<ScheduleWorkView>('ATTENTION')
const customer = ref(props.initialCustomer)
const query = ref(props.initialSearch)
const search = ref(props.initialSearch)
const offset = ref(0)
const request = ref(0)
const data = shallowRef<Awaited<ReturnType<typeof readScheduleSummary>> | null>(null)
const selected = shallowRef(new Map<string, ScheduleSummaryRow>())
const loading = ref(true)
const error = ref('')
const stale = ref(false)
const total = computed(() => data.value?.counts[queue.value] ?? 0)
const batch = computed(() => Array.from(selected.value.values()))
const selection = (row: ScheduleSummaryRow) => row.can_order && props.canWork(row.customer_code) && !!schedulePoint(row)
const group = (row: ScheduleSummaryRow) => scheduleBatchGroupKey({ customer_code: row.customer_code, item_no: row.item_no ?? undefined })
const sameGroup = (row: ScheduleSummaryRow) => !batch.value.length || group(batch.value[0]!) === group(row)
function toggle(row: ScheduleSummaryRow) {
  if (!selection(row) || !sameGroup(row) || stale.value) return
  const next = new Map(selected.value), key = schedulePointKey(row)
  if (next.has(key)) next.delete(key)
  else next.set(key, row)
  selected.value = next
}
function reset() {
  offset.value = 0
  selected.value = new Map()
  request.value++
}
watch([() => props.factoryId, () => props.revision], ([factory], prior) => {
  if (prior && factory !== prior[0]) {
    customer.value = ''; search.value = ''; query.value = ''; queue.value = 'ATTENTION'; data.value = null
  }
  reset()
}, { flush: 'sync' })
watch([queue, customer, search], reset, { flush: 'sync' })
watch([offset, request], async ([skip], _, onCleanup) => {
  const controller = new AbortController()
  onCleanup(() => controller.abort())
  loading.value = true; error.value = ''; stale.value = false
  try {
    const page = await readScheduleSummary({
      factory_id: props.factoryId, customer_code: customer.value, search: search.value,
      queue: queue.value, offset: skip, limit: pageSize, expected_version: skip ? data.value?.version ?? '' : '',
    }, controller.signal)
    if (!controller.signal.aborted) data.value = page
  } catch (cause) {
    if (controller.signal.aborted) return
    stale.value = (cause as { response?: { status?: number } }).response?.status === 409
    error.value = stale.value ? '排期在翻页期间已更新。请刷新后从第一页核对。' : getApiErrorMessage(cause)
    if (stale.value) selected.value = new Map()
  } finally {
    if (!controller.signal.aborted) loading.value = false
  }
}, { immediate: true })
function openSource(row: ScheduleSummaryRow) {
  const point = schedulePoint(row)
  if (point) emit('source', point)
}
</script>

<template>
  <section aria-labelledby="carton-summary-heading" class="space-y-3" data-testid="carton-schedule-summary">
    <header class="flex flex-wrap items-center justify-between gap-3">
      <h2 id="carton-summary-heading" class="text-base font-bold text-slate-950">全厂当前有效排期汇总</h2>
      <button type="button" class="carton-workspace-button inline-flex items-center gap-2" @click="emit('history')">
        <History class="size-4" aria-hidden="true" />切回单份历史批次
      </button>
    </header>
    <div class="grid grid-cols-2 gap-2 lg:grid-cols-4" aria-label="排期分类">
      <button v-for="card in cards" :key="card.key" type="button" :aria-pressed="queue === card.key"
        class="flex items-center justify-between gap-2 rounded-lg border px-3 py-2.5 text-left text-xs font-semibold focus-visible:outline focus-visible:outline-2 focus-visible:outline-teal-700"
        :class="queue === card.key ? 'border-teal-700 bg-teal-50 text-teal-900' : 'border-slate-200 bg-white text-slate-600 hover:border-teal-300'"
        @click="queue = card.key">
        {{ card.label }} <span class="text-base font-bold tabular-nums">{{ !loading && !error ? data?.counts[card.key] ?? '—' : '—' }}</span>
      </button>
    </div>
    <div class="overflow-hidden rounded-xl border border-slate-200 bg-white">
      <div class="flex flex-wrap items-end justify-between gap-3 border-b border-slate-200 px-3 py-2.5">
        <div class="flex flex-wrap items-end gap-2">
          <label class="grid gap-1 text-xs font-semibold text-slate-700">客户
            <select v-model="customer" class="h-8 max-w-52 rounded-md border border-slate-300 bg-white px-2 font-normal" aria-label="筛选排期客户">
              <option value="">全部客户</option>
              <option v-for="item in data?.customers" :key="item.code" :value="item.code">{{ item.name }}</option>
            </select>
          </label>
          <form class="flex items-end gap-1" @submit.prevent="search = query.trim()">
            <label class="grid gap-1 text-xs font-semibold text-slate-700">合同、货号或 SO
              <input v-model="query" type="search" maxlength="200" class="h-8 rounded-md border border-slate-300 px-2 font-normal" />
            </label>
            <button type="submit" class="carton-workspace-button" aria-label="搜索排期"><Search aria-hidden="true" class="size-4" /></button>
          </form>
        </div>
        <div class="flex flex-wrap items-center gap-2">
          <button v-if="draftLabel" type="button" class="carton-workspace-button" :disabled="actionBusy" @click="emit('resume', $event)">{{ draftLabel }}</button>
          <button v-if="batch.length" type="button" class="carton-workspace-button" :disabled="loading || !!error || actionBusy" @click="emit('batch', batch)">批量下单（{{ batch.length }}）</button>
          <button v-if="batch.length" type="button" class="carton-workspace-button" @click="selected = new Map()">清空勾选</button>
          <button type="button" class="carton-workspace-button inline-flex items-center gap-1" :disabled="loading" @click="reset"><RefreshCw class="size-3.5" aria-hidden="true" />刷新汇总</button>
        </div>
      </div>
      <p v-if="error" role="alert" class="bg-amber-50 px-4 py-4 text-sm text-amber-900">{{ error }}
        <button type="button" class="ml-2 font-semibold underline" @click="reset">{{ stale ? '刷新并返回第一页' : '重新读取' }}</button>
      </p>
      <p v-else-if="loading" role="status" class="px-4 py-8 text-sm text-slate-600">正在读取有效排期…</p>
      <p v-else-if="!data?.items.length" class="px-4 py-10 text-center text-sm text-slate-500">当前筛选没有排期记录。</p>
      <div v-else class="overflow-x-auto">
        <table class="w-full min-w-[960px] table-auto text-left text-xs">
          <thead class="bg-slate-50 text-slate-600">
            <tr><th class="px-3 py-2" scope="col">勾选</th><th scope="col">客户 / 合同</th><th scope="col">货号 / SO</th>
              <th scope="col">数量 / 客户交期</th><th scope="col">下单状态 / 变动</th><th scope="col">来源批次</th><th scope="col">操作</th></tr>
          </thead>
          <tbody class="divide-y divide-slate-100">
            <tr v-for="row in data.items" :key="schedulePointKey(row)" v-bind:data-source-id="schedulePointKey(row)" class="align-top hover:bg-slate-50">
              <td class="px-3 py-2.5">
                <input v-if="selection(row)" type="checkbox" :checked="selected.has(schedulePointKey(row))" :disabled="!sameGroup(row) || (batch.length >= SCHEDULE_BATCH_LIMIT && !selected.has(schedulePointKey(row)))"
                  class="accent-teal-700" :aria-label="`选择 ${row.contract_no} ${row.source_sheet} ${row.source_row}`" @change="toggle(row)" />
              </td>
              <td class="py-2.5 pr-3"><strong>{{ row.customer_name }}</strong><div class="text-slate-600">{{ row.contract_no || '—' }}</div></td>
              <td class="py-2.5 pr-3"><strong>{{ row.item_no || '—' }}</strong><div class="text-slate-600">{{ row.source_reference || row.customer_po || '—' }}</div></td>
              <td class="py-2.5 pr-3 tabular-nums">{{ row.quantity ?? '—' }}<div class="text-slate-600">{{ row.customer_due_date || '未填交期' }}</div></td>
              <td class="py-2.5 pr-3">
                <span class="rounded-full px-2 py-0.5 font-semibold" :class="row.queue === 'ATTENTION' ? 'bg-amber-50 text-amber-900' : 'bg-slate-100 text-slate-700'">{{ row.label }}</span>
                <ul v-if="row.changes.length" class="mt-1 text-slate-600"><li v-for="change in row.changes" :key="change.field">{{ change.field }} {{ change.before || '未填' }} → {{ change.after || '未填' }}</li></ul>
                <button v-if="row.previous_source?.source_sheet && row.previous_source?.source_row != null" type="button"
                  class="mt-1 font-semibold text-teal-800 hover:underline" @click="emit('source', row.previous_source)">看前版</button>
              </td>
              <td class="max-w-60 py-2.5 pr-3">
                <button v-if="schedulePoint(row)" type="button" class="text-left font-semibold text-teal-800 hover:underline" @click="openSource(row)">{{ row.source_sheet }} · 第 {{ row.source_row }} 行</button>
                <span v-else>未保留行号</span>
                <div class="break-all text-slate-500">{{ row.filename }}</div>
              </td>
              <td class="py-2.5 pr-3">
                <div v-if="row.can_order && schedulePoint(row)" class="flex flex-wrap gap-2">
                  <button v-if="selection(row)" type="button" class="font-semibold text-teal-800 hover:underline disabled:opacity-50" :disabled="actionBusy" @click="emit('order', row)">下单</button>
                  <button v-if="canMark(row.customer_code)" type="button" class="font-semibold text-slate-700 hover:underline disabled:opacity-50" :disabled="actionBusy" @click="emit('mark', row)">标记已下单</button>
                </div>
                <button v-if="row.can_review && canMark(row.customer_code)" type="button" class="block font-semibold text-teal-800 hover:underline"
                  :disabled="actionBusy" @click="emit('review', row)">确认已核对</button>
                <button v-for="order in row.orders" :key="order.order_no" type="button" class="block whitespace-nowrap font-semibold text-teal-800 hover:underline"
                  :disabled="actionBusy" @click="emit('linked', order.order_no)">{{ order.order_no }}</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <nav v-if="!error && total" aria-label="汇总分页" class="flex items-center justify-end gap-2 border-t border-slate-200 px-3 py-2 text-xs text-slate-700">
        <span class="mr-1 tabular-nums">{{ offset + 1 }}–{{ Math.min(total, offset + pageSize) }} / {{ total }} 行</span>
        <button type="button" class="carton-workspace-button disabled:opacity-40" aria-label="汇总上一页" :disabled="loading || offset === 0" @click="offset -= pageSize"><ArrowLeft class="size-4" aria-hidden="true" /></button>
        <button type="button" class="carton-workspace-button disabled:opacity-40" aria-label="汇总下一页" :disabled="loading || offset + pageSize >= total" @click="offset += pageSize"><ArrowRight class="size-4" aria-hidden="true" /></button>
      </nav>
    </div>
  </section>
</template>
