<script setup lang="ts">
import { computed, onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import { Download, RefreshCw } from '@lucide/vue'
import { getApiErrorMessage } from '@/lib/http'
import {
  defaultScheduleSummaryFilters, downloadScheduleSummary, readScheduleSummary, readScheduleSummaryGroup, schedulePoint,
  schedulePointKey, type SchedulePoint, type ScheduleSummaryRow,
} from '@/features/carton-procurement/scheduleSummary'
import { scheduleBatchGroupKey, schedulePacking, SCHEDULE_BATCH_LIMIT } from '@/features/carton-procurement/scheduleBatch'
import type { ScheduleWorkView } from '@/features/carton-procurement/scheduleWorkViews'
import CartonScheduleSummaryActionsCell from './CartonScheduleSummaryActionsCell.vue'
import CartonScheduleSummaryFilters from './CartonScheduleSummaryFilters.vue'
import CartonScheduleBatchPicker from './CartonScheduleBatchPicker.vue'
import CartonOrderDetailDialog from './CartonOrderDetailDialog.vue'

const props = defineProps<{
  factoryId: string; revision: number; initialCustomer: string; initialSearch: string; searchSubmit?: number;
  canWork: (customer: string) => boolean; actionBusy: boolean; canMark: (customer: string) => boolean; draftLabel?: string
}>()
const emit = defineEmits<{
  source: [point: SchedulePoint]; order: [row: ScheduleSummaryRow]; batch: [rows: ScheduleSummaryRow[]]
  resume: [event: MouseEvent]; mark: [row: ScheduleSummaryRow]; bulkMark: [rows: ScheduleSummaryRow[]]
  review: [row: ScheduleSummaryRow]; linked: [orderNo: string]; clearSearch: []
}>()
const cards = [
  { key: 'ATTENTION', label: '当前需处理' }, { key: 'FUTURE', label: '后续待安排' },
  { key: 'ORDERED', label: '已下单／历史' }, { key: 'ALL', label: '全部' },
] as const
const pageSize = 50
const queue = ref<ScheduleWorkView>('ATTENTION')
const customer = ref(props.initialCustomer)
const search = ref(props.initialSearch.trim())
const filters = ref({ ...defaultScheduleSummaryFilters })
const invalidDates = computed(() => !!filters.value.date_from && !!filters.value.date_to && filters.value.date_from > filters.value.date_to)
const offset = ref(0)
const request = ref(0)
const data = shallowRef<Awaited<ReturnType<typeof readScheduleSummary>> | null>(null)
const selected = shallowRef(new Map<string, ScheduleSummaryRow>())
const loading = ref(true)
const error = ref('')
const stale = ref(false)
const pickerError = ref('')
const downloadError = ref('')
const downloading = ref(false)
let downloadController: AbortController | null = null
const linkedOrders = shallowRef<ScheduleSummaryRow['orders'] | null>(null)
let linkedTrigger: HTMLElement | null = null
const pickerLoading = ref(false)
const picker = shallowRef<{ anchor: ScheduleSummaryRow; group: Awaited<ReturnType<typeof readScheduleSummaryGroup>> } | null>(null)
let pickerController: AbortController | null = null
let pickerTrigger: HTMLElement | null = null
const total = computed(() => data.value?.counts[queue.value] ?? 0)
const pageNumber = computed(() => Math.floor(offset.value / pageSize) + 1)
const batch = computed(() => Array.from(selected.value.values()))
const anchor = computed(() => batch.value[0])
const canOrder = (row: ScheduleSummaryRow) => row.can_order && props.canWork(row.customer_code) && !!schedulePoint(row)
const canBatch = (row: ScheduleSummaryRow) => canOrder(row) && (row.batch_orderable ?? row.can_order)
const canMark = (row: ScheduleSummaryRow) => row.can_order && props.canMark(row.customer_code) && !!schedulePoint(row)
const selectable = (row: ScheduleSummaryRow) => canBatch(row) || canMark(row)
function innerBox(row: ScheduleSummaryRow) {
  if (row.has_inner_box != null) return row.has_inner_box
  const packing = schedulePacking({ carton_rule: row.carton_rule ?? '' })
  return packing ? Boolean(packing['内箱']) : null
}
const groupKey = (row: ScheduleSummaryRow) => JSON.stringify([
  scheduleBatchGroupKey({ customer_code: row.customer_code, item_no: row.item_no ?? undefined }), innerBox(row),
])
const showBatch = (row: ScheduleSummaryRow) => canBatch(row) && (row.same_item_batch_count ?? 0) >= 2
const selectedForMark = computed(() => batch.value.filter(canMark))
const selectedForBatch = computed(() => batch.value.filter(canBatch))
const allSelectedSameBatchGroup = computed(() => {
  const first = anchor.value
  if (!first || selectedForBatch.value.length !== batch.value.length) return false
  const firstGroup = groupKey(first)
  return batch.value.every(row => groupKey(row) === firstGroup)
})
const remainingGroup = computed(() => allSelectedSameBatchGroup.value
  ? Math.max(0, (anchor.value?.same_item_batch_count ?? 0) - selectedForBatch.value.length) : 0)
const selectableOnPage = computed(() => data.value?.items.filter(selectable) ?? [])
const selectedOnPage = computed(() => selectableOnPage.value.filter(row => selected.value.has(schedulePointKey(row))).length)
const pageChecked = computed(() => selectedOnPage.value > 0 && selectedOnPage.value === selectableOnPage.value.length)
const pagePartiallyChecked = computed(() => selectedOnPage.value > 0 && !pageChecked.value)
const busy = computed(() => loading.value || pickerLoading.value || props.actionBusy || !!error.value)
const pickerRows = computed(() => picker.value?.group.rows.map(row => ({
  id: schedulePointKey(row), contract: row.contract_no, customerPo: row.customer_po ?? '',
  businessSo: row.source_reference ?? '', orderType: row.order_type ?? '', quantity: row.quantity,
  packing: row.carton_rule, inspection: row.inspection_window ?? '', shipping: row.customer_due_date,
  insideFilters: row.inside_filters,
})) ?? [])

function toggle(row: ScheduleSummaryRow) {
  if (!selectable(row) || busy.value) return
  const next = new Map(selected.value), key = schedulePointKey(row)
  if (next.has(key)) next.delete(key)
  else if (next.size < SCHEDULE_BATCH_LIMIT) next.set(key, row)
  selected.value = next
}

function togglePage(event: Event) {
  if (busy.value) return
  const input = event.currentTarget as HTMLInputElement
  const next = new Map(selected.value)
  const adding = input.checked && next.size < SCHEDULE_BATCH_LIMIT
  for (const row of selectableOnPage.value) {
    const key = schedulePointKey(row)
    if (!adding) next.delete(key)
    else if (next.size < SCHEDULE_BATCH_LIMIT) next.set(key, row)
  }
  selected.value = next
  input.checked = pageChecked.value
  input.indeterminate = pagePartiallyChecked.value
}

function reset() {
  offset.value = 0
  selected.value = new Map()
  pickerController?.abort()
  pickerLoading.value = false
  pickerError.value = ''
  picker.value = null
  request.value++
}

function clearFilters() {
  customer.value = ''
  filters.value = { ...defaultScheduleSummaryFilters }
  search.value = ''
  emit('clearSearch')
}

watch(() => props.initialSearch, (value, _, onCleanup) => {
  const timer = setTimeout(() => { search.value = value.trim() }, 250)
  onCleanup(() => clearTimeout(timer))
})
watch(() => props.searchSubmit, () => { search.value = props.initialSearch.trim() })
watch(() => props.initialCustomer, value => { customer.value = value })
watch([() => props.factoryId, () => props.revision], ([factory], prior) => {
  if (prior && factory !== prior[0]) {
    downloadController?.abort()
    downloadError.value = ''
    linkedOrders.value = null
    customer.value = ''; queue.value = 'ATTENTION'; data.value = null
    filters.value = { ...defaultScheduleSummaryFilters }; search.value = ''
    emit('clearSearch')
  }
  reset()
})
watch([queue, customer, search, filters], reset, { deep: true })
watch([offset, request], async ([skip], _, onCleanup) => {
  if (invalidDates.value) {
    loading.value = false
    return
  }
  const controller = new AbortController()
  onCleanup(() => controller.abort())
  loading.value = true; error.value = ''; stale.value = false
  try {
    const page = await readScheduleSummary({
      factory_id: props.factoryId, customer_code: customer.value, search: search.value,
      queue: queue.value, offset: skip, limit: pageSize, expected_version: skip ? data.value?.version ?? '' : '',
    }, controller.signal, filters.value)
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
onBeforeUnmount(() => {
  pickerController?.abort()
  downloadController?.abort()
})

async function downloadLatest() {
  if (downloading.value) return
  downloading.value = true
  downloadError.value = ''
  const controller = new AbortController()
  downloadController = controller
  try {
    await downloadScheduleSummary(props.factoryId, controller.signal)
  } catch (cause) {
    if (!controller.signal.aborted) downloadError.value = `下载最新排期失败。${getApiErrorMessage(cause)}`
  } finally {
    downloading.value = false
    downloadController = null
  }
}

function openLinked(row: ScheduleSummaryRow, event: MouseEvent) {
  if (row.orders.length === 1) emit('linked', row.orders[0]!.order_no)
  else if (row.orders.length > 1) {
    linkedTrigger = event.currentTarget as HTMLElement
    linkedOrders.value = row.orders
  }
}

function selectLinked(orderNo: string) {
  linkedOrders.value = null
  emit('linked', orderNo)
}

function restoreLinkedFocus(event: Event) {
  if (linkedTrigger?.isConnected) {
    event.preventDefault()
    linkedTrigger.focus()
  }
  linkedTrigger = null
}

async function openPicker(row: ScheduleSummaryRow, event: MouseEvent) {
  if (!row.item_no || !data.value || busy.value || !canBatch(row)) return
  pickerLoading.value = true; pickerError.value = ''
  pickerTrigger = event.currentTarget as HTMLElement
  const controller = new AbortController()
  pickerController = controller
  const version = data.value.version
  try {
    const group = await readScheduleSummaryGroup({
      factory_id: props.factoryId, customer_code: row.customer_code, item_no: row.item_no,
      has_inner_box: innerBox(row) === true, search: search.value, queue: queue.value, expected_version: version,
    }, filters.value, controller.signal)
    if (controller.signal.aborted || data.value?.version !== version) return
    if (!group.rows.some(candidate => schedulePointKey(candidate) === schedulePointKey(row))) {
      pickerError.value = '当前来源已失效，请刷新汇总后重新选择'
      return
    }
    picker.value = { anchor: row, group }
  } catch (cause) {
    if (!controller.signal.aborted) pickerError.value = getApiErrorMessage(cause)
  } finally {
    if (!controller.signal.aborted) pickerLoading.value = false
  }
}

function nextFromPicker(ids: string[]) {
  if (!picker.value || !data.value || busy.value || picker.value.group.version !== data.value.version) return
  const { group, anchor: source } = picker.value
  const chosen = new Set(ids)
  const rows = group.rows.filter(row => chosen.has(schedulePointKey(row))).map(row => ({ ...source, ...row }))
  if (rows.length !== chosen.size || !rows.length || rows.some(row => !canBatch(row))) return
  pickerTrigger = null
  picker.value = null
  selected.value = new Map(rows.map(row => [schedulePointKey(row), row]))
  emit('batch', rows)
}

function restorePickerFocus(event: Event) {
  if (pickerTrigger?.isConnected) {
    event.preventDefault()
    pickerTrigger.focus()
  }
  pickerTrigger = null
}

function openSource(row: ScheduleSummaryRow) {
  const point = schedulePoint(row)
  if (point) emit('source', point)
}
</script>

<template>
  <section aria-labelledby="carton-summary-heading" class="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm" data-testid="carton-schedule-summary">
    <header class="flex flex-wrap items-center justify-between gap-3 px-4 pt-4">
      <h2 id="carton-summary-heading" class="text-base font-bold text-slate-950">全厂当前有效排期汇总</h2>
      <div class="flex flex-wrap gap-2">
        <button type="button" class="carton-workspace-button !border-teal-200 !bg-teal-50/70 !text-teal-800 hover:!bg-teal-100"
          :disabled="downloading" @click="downloadLatest">
          <Download class="size-4" aria-hidden="true" />{{ downloading ? '正在下载…' : '下载最新排期' }}
        </button>
        <button type="button" class="carton-workspace-button" :disabled="loading || actionBusy" @click="reset">
          <RefreshCw class="size-4" aria-hidden="true" />刷新汇总
        </button>
      </div>
    </header>
    <p v-if="downloadError" role="alert" class="mx-4 mt-3 rounded-md bg-amber-50 px-3 py-2 text-xs text-amber-900">{{ downloadError }}</p>
    <div class="grid grid-cols-2 gap-2 px-4 pb-3 pt-3 lg:grid-cols-4" aria-label="排期分类">
      <button v-for="card in cards" :key="card.key" type="button" :aria-pressed="queue === card.key"
        class="flex items-center justify-between gap-2 rounded-lg border px-3 py-2.5 text-left text-xs font-semibold focus-visible:outline focus-visible:outline-2 focus-visible:outline-teal-700"
        :class="queue === card.key ? 'border-teal-600 bg-teal-50 text-teal-900' : 'border-slate-200 bg-white text-slate-600 hover:border-teal-300'"
        @click="queue = card.key">
        {{ card.label }} <span class="text-base font-bold tabular-nums">{{ !loading && !error && !invalidDates ? data?.counts[card.key] ?? '—' : '—' }}</span>
      </button>
    </div>
    <CartonScheduleSummaryFilters v-model="filters" v-model:customer="customer" :customers="data?.customers ?? []" :invalid-dates="invalidDates" @clear="clearFilters" />
    <div class="flex h-[52px] items-center justify-between gap-3 overflow-x-auto overflow-y-hidden whitespace-nowrap border-b border-slate-200 px-4"
      role="group" aria-label="批量排期操作">
      <div class="flex shrink-0 items-center gap-3 text-xs">
        <span class="tabular-nums" :class="batch.length ? 'font-semibold text-slate-800' : 'text-slate-500'"
          aria-live="polite">已选 {{ batch.length }} 条</span>
        <span v-if="batch.length && !allSelectedSameBatchGroup" class="text-slate-500">
          {{ selectedForMark.length ? '可批量标记已下单' : '同货号批下需选择同组排期' }}
        </span>
        <button type="button" class="font-semibold text-slate-600 enabled:hover:underline disabled:text-slate-400"
          :disabled="actionBusy || !batch.length" @click="selected = new Map()">清空排期选择</button>
        <button v-if="anchor && allSelectedSameBatchGroup && remainingGroup > 0" type="button" class="carton-workspace-button text-teal-800"
          :disabled="busy" @click="openPicker(anchor, $event)">一键带上同货号其余 {{ remainingGroup }} 条</button>
      </div>
      <div class="flex shrink-0 items-center gap-2">
        <button v-if="draftLabel" type="button" class="carton-workspace-button" :disabled="actionBusy" @click="emit('resume', $event)">{{ draftLabel }}</button>
        <button type="button" class="carton-workspace-button" :disabled="busy || !selectedForMark.length"
          @click="emit('bulkMark', selectedForMark)">批量标记已下单（{{ selectedForMark.length }}）</button>
        <button type="button" class="carton-workspace-button carton-button-primary" :disabled="busy || !allSelectedSameBatchGroup"
          title="同货号批量下单仅支持同一客户、同一货号且同一装箱结构"
          @click="allSelectedSameBatchGroup && !busy && emit('batch', selectedForBatch)">同货号批量下单（{{ allSelectedSameBatchGroup ? selectedForBatch.length : 0 }}）</button>
      </div>
    </div>
    <p v-if="pickerLoading" role="status" class="bg-teal-50 px-4 py-2 text-xs text-teal-900">正在读取同货号排期…</p>
    <p v-if="pickerError" role="alert" class="bg-amber-50 px-4 py-2 text-xs text-amber-900">{{ pickerError }}</p>
    <template v-if="!invalidDates">
      <p v-if="error" role="alert" class="bg-amber-50 px-4 py-4 text-sm text-amber-900">{{ error }}
        <button type="button" class="ml-2 font-semibold underline" @click="reset">{{ stale ? '刷新并返回第一页' : '重新读取' }}</button>
      </p>
      <p v-else-if="loading" role="status" class="px-4 py-8 text-sm text-slate-600">正在读取有效排期…</p>
      <p v-else-if="!data?.items.length" class="px-4 py-10 text-center text-sm text-slate-500">当前筛选没有排期记录。</p>
      <div v-else class="carton-table-wrap overflow-x-auto">
        <table class="carton-table-fit w-full min-w-[1130px] table-fixed text-left text-xs">
          <colgroup><col class="w-[4%]"><col class="w-[12%]"><col class="w-[12%]"><col class="w-[11%]">
            <col class="w-[18%]"><col class="w-[18%]"><col class="w-[25%]"></colgroup>
          <thead class="bg-slate-50 text-slate-600">
            <tr>
              <th class="px-3 py-2.5 text-center" scope="col"><input type="checkbox" aria-label="勾选本页可操作排期"
                :checked="pageChecked" :indeterminate.prop="pagePartiallyChecked"
                :disabled="!selectableOnPage.length || busy || (batch.length >= SCHEDULE_BATCH_LIMIT && !selectedOnPage)" class="size-4 accent-teal-700" @change="togglePage"></th>
              <th class="px-3 py-2.5" scope="col">客户 / 合同</th><th class="px-3 py-2.5" scope="col">货号 / SO</th>
              <th class="px-3 py-2.5 text-right" scope="col">数量 / 客户交期</th><th class="px-3 py-2.5" scope="col">下单状态 / 关联单</th>
              <th class="px-3 py-2.5" scope="col">来源批次</th><th class="px-4 py-2.5 text-right" scope="col">操作</th>
            </tr>
          </thead>
          <tbody class="divide-y divide-slate-100">
            <tr v-for="row in data.items" :key="schedulePointKey(row)" :data-source-id="schedulePointKey(row)"
              class="align-middle hover:bg-slate-50" :class="selected.has(schedulePointKey(row)) ? 'bg-teal-50/50' : ''">
              <td class="px-3 py-2.5 text-center">
                <input v-if="selectable(row)" type="checkbox" :checked="selected.has(schedulePointKey(row))"
                  :disabled="busy || (batch.length >= SCHEDULE_BATCH_LIMIT && !selected.has(schedulePointKey(row)))"
                  class="size-4 accent-teal-700" :aria-label="'选择 ' + row.contract_no + ' ' + row.source_sheet + ' ' + row.source_row" @change="toggle(row)" />
              </td>
              <td class="px-3 py-2.5"><strong class="block truncate" :title="row.customer_name">{{ row.customer_name }}</strong>
                <div class="truncate text-slate-600" :title="row.contract_no ?? undefined">{{ row.contract_no || '—' }}</div></td>
              <td class="px-3 py-2.5"><strong class="block truncate" :title="row.item_no ?? undefined">{{ row.item_no || '—' }}</strong>
                <div class="truncate text-slate-600" :title="row.source_reference || row.customer_po || undefined">{{ row.source_reference || row.customer_po || '—' }}</div></td>
              <td class="px-3 py-2.5 text-right tabular-nums"><strong>{{ row.quantity ?? '—' }}</strong><div class="text-slate-600">{{ row.customer_due_date || '未填交期' }}</div></td>
              <td class="break-words px-3 py-2.5">
                <span class="inline-block rounded-full px-2 py-0.5 font-semibold" :class="row.queue === 'ATTENTION' ? 'bg-amber-50 text-amber-900' : 'bg-slate-100 text-slate-700'">{{ row.label }}</span>
                <div v-if="row.changes.length || row.previous_source" class="mt-1 flex flex-wrap items-baseline gap-x-2 text-slate-600">
                  <ul v-if="row.changes.length"><li v-for="change in row.changes" :key="change.field">{{ change.field }} {{ change.before || '未填' }} → {{ change.after || '未填' }}</li></ul>
                  <button v-if="row.previous_source?.source_sheet && row.previous_source?.source_row != null" type="button"
                    class="whitespace-nowrap font-semibold text-teal-800 hover:underline" @click="emit('source', row.previous_source)">看前版</button>
                </div>
                <button v-if="row.orders.length" type="button" class="mt-0.5 flex w-full min-w-0 items-center gap-1 whitespace-nowrap text-left font-semibold text-teal-800 hover:underline"
                  :title="row.orders.map(order => order.order_no).join('、')"
                  :aria-haspopup="row.orders.length > 1 ? 'dialog' : undefined"
                  :disabled="busy" @click="openLinked(row, $event)">
                  <span class="shrink-0">原单</span><span class="min-w-0 truncate">{{ row.orders[0]?.order_no }}</span>
                  <span v-if="row.orders.length > 1" class="shrink-0">等 {{ row.orders.length }} 张</span>
                </button>
              </td>
              <td class="break-words px-3 py-2.5">
                <button v-if="schedulePoint(row)" type="button" class="block max-w-full truncate text-left font-semibold text-teal-800 hover:underline" :title="row.source_sheet ?? undefined" @click="openSource(row)">{{ row.source_sheet }} · 第 {{ row.source_row }} 行</button>
                <span v-else>未保留行号</span><div class="truncate text-slate-500" :title="row.filename">{{ row.filename }}</div>
              </td>
              <td class="px-4 py-2.5">
                <CartonScheduleSummaryActionsCell :row="row" :can-batch="showBatch(row)" :can-order="canOrder(row)"
                  :can-mark="canMark(row)" :can-review="row.can_review && props.canMark(row.customer_code) && !!schedulePoint(row)" :busy="busy"
                  @pick="openPicker(row, $event)" @order="emit('order', row)" @mark="emit('mark', row)"
                  @review="emit('review', row)" @linked="openLinked(row, $event)" />
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <nav v-if="!error && total" aria-label="汇总分页" class="flex flex-wrap items-center justify-between gap-2 border-t border-slate-200 px-4 py-2 text-xs text-slate-700">
        <span class="tabular-nums">共 {{ total }} 条 · 当前显示第 {{ offset + 1 }}–{{ Math.min(total, offset + pageSize) }} 行（每页 50 行）</span>
        <div class="flex items-center gap-2">
          <button type="button" class="carton-workspace-button !h-8 !min-h-8" aria-label="汇总上一页" :disabled="loading || offset === 0" @click="offset -= pageSize">上一页</button>
          <span class="tabular-nums">第 {{ pageNumber }} / {{ Math.ceil(total / pageSize) }} 页</span>
          <button type="button" class="carton-workspace-button !h-8 !min-h-8" aria-label="汇总下一页" :disabled="loading || offset + pageSize >= total" @click="offset += pageSize">下一页</button>
        </div>
      </nav>
    </template>

    <CartonOrderDetailDialog v-if="linkedOrders" narrow hide-footer title="查看关联采购单"
      description="选择要查看的采购单" close-label="关闭关联采购单" @close="linkedOrders = null" @close-auto-focus="restoreLinkedFocus">
      <ul class="space-y-1">
        <li v-for="order in linkedOrders" :key="order.order_no">
          <button type="button" class="w-full break-all rounded-md border border-slate-200 px-3 py-2 text-left text-sm font-semibold text-teal-800 hover:bg-teal-50"
            @click="selectLinked(order.order_no)">{{ order.order_no }}</button>
        </li>
      </ul>
    </CartonOrderDetailDialog>
    <CartonScheduleBatchPicker v-if="picker" :customer="picker.anchor.customer_name" :item="picker.anchor.item_no || ''"
      :rows="pickerRows" :excluded="new Map(Object.entries(picker.group.excluded))" :anchor-id="schedulePointKey(picker.anchor)"
      :can-return="false" :replaces-selection="batch.length > 0" :unavailable="false" error=""
      @close="picker = null" @next="nextFromPicker" @close-auto-focus="restorePickerFocus" />
  </section>
</template>
