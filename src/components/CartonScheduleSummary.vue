<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import { RefreshCw } from '@lucide/vue'
import { getApiErrorMessage } from '@/lib/http'
import {
  defaultScheduleSummaryFilters, readScheduleSummary, readScheduleSummaryGroup, schedulePoint,
  schedulePointKey, separateScheduleRevisions, type ScheduleSourcePoint, type ScheduleSummaryLocation, type ScheduleSummaryRow,
} from '@/features/carton-procurement/scheduleSummary'
import { scheduleBatchGroupKey, schedulePacking, SCHEDULE_BATCH_LIMIT } from '@/features/carton-procurement/scheduleBatch'
import type { ScheduleSummaryQueue } from '@/features/carton-procurement/scheduleSummary'
import { scheduleReviewDialogRow, type CartonScheduleSummaryActions } from '@/features/carton-procurement/useCartonScheduleSummaryActions'
import CartonScheduleSummaryDialogs from './CartonScheduleSummaryDialogs.vue'
import CartonScheduleRowEvidence from './CartonScheduleRowEvidence.vue'
import CartonScheduleSummaryActionsCell from './CartonScheduleSummaryActionsCell.vue'
import CartonScheduleSummaryFilters from './CartonScheduleSummaryFilters.vue'
import CartonScheduleBatchPicker from './CartonScheduleBatchPicker.vue'
import CartonOrderDetailDialog from './CartonOrderDetailDialog.vue'

const props = withDefaults(defineProps<{
  location?: ScheduleSummaryLocation | null
  actions?: CartonScheduleSummaryActions; canAdjust?: (customer: string) => boolean; canReadOrders?: boolean
  factoryId: string; revision: number; initialCustomer: string; initialSearch: string; searchSubmit?: number;
  canWork: (customer: string) => boolean; actionBusy: boolean; canMark: (customer: string) => boolean; draftLabel?: string
  singleDraftLabel?: string; singleDraftBusy?: boolean
}>(), { canReadOrders: true })
const emit = defineEmits<{
  source: [point: ScheduleSourcePoint]; order: [row: ScheduleSummaryRow]; batch: [rows: ScheduleSummaryRow[]]
  resume: [event: MouseEvent]; mark: [row: ScheduleSummaryRow]; bulkMark: [rows: ScheduleSummaryRow[], event?: MouseEvent]
  resumeSingle: []
  review: [row: ScheduleSummaryRow, event: MouseEvent]; linked: [orderNo: string]; clearSearch: []
  bulkReview: [rows: ScheduleSummaryRow[], event: MouseEvent]
  manualMark: [row: ScheduleSummaryRow, event: MouseEvent]; candidates: [row: ScheduleSummaryRow, event: MouseEvent]
}>()
const cards = [
  { key: 'ATTENTION', label: '当前需处理', hint: '' },
  { key: 'FUTURE', label: '后续待安排', hint: '这些单还没到最迟下单日，先确认交期，需要提前采购时可点「去下单」。' },
  { key: 'ORDERED', label: '已下单／历史', hint: '查已下单、走货或退单的记录，点「查看原单」或行号追溯。' },
  { key: 'ALL', label: '全部', hint: '这里合看三组正单，找某张单可用页顶搜索。' },
] as const
const pageSize = 50
const queue = ref<ScheduleSummaryQueue>('ATTENTION')
const queueHint = computed(() => cards.find(card => card.key === queue.value)?.hint)
const customer = ref(props.initialCustomer)
const search = ref(props.initialSearch.trim())
const filters = ref({ ...defaultScheduleSummaryFilters })
const invalidDates = computed(() => !!filters.value.date_from && !!filters.value.date_to && filters.value.date_from > filters.value.date_to)
const offset = ref(0)
const request = ref(0)
const location = shallowRef<ScheduleSummaryLocation | null>(null)
const locatedRow = ref<HTMLElement | null>(null)
const locationKey = computed(() => location.value ? schedulePointKey(location.value.target) : '')
function locateRowRef(element: unknown, row: ScheduleSummaryRow) {
  if (locationKey.value === schedulePointKey(row)) locatedRow.value = element as HTMLElement | null
}
const data = shallowRef<Awaited<ReturnType<typeof readScheduleSummary>> | null>(null)
const selected = shallowRef(new Map<string, ScheduleSummaryRow>())
const loading = ref(true)
const error = ref('')
const stale = ref(false)
const pickerError = ref('')
const revisionReview = shallowRef<{ row: ScheduleSummaryRow; version: string } | null>(null)
const revisionReviewBusy = ref(false)
const revisionReviewError = ref('')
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
const canEditMark = (row: ScheduleSummaryRow) => !!(props.actions && row.manual_mark_action && props.canMark(row.customer_code) && schedulePoint(row))
const canInspectCandidates = (row: ScheduleSummaryRow) => !!(props.actions && props.canReadOrders && row.candidate_orders != null)
const canReview = (row: ScheduleSummaryRow) => row.can_review && row.manual_mark_action !== 'CORRECT' &&
  row.candidate_orders == null && props.canMark(row.customer_code) && !!schedulePoint(row)
const canBulkReview = (row: ScheduleSummaryRow) => props.factoryId === 'huakang-a' && !!row.review_decision && canReview(row)
const canSelectMark = (row: ScheduleSummaryRow) => canMark(row) ||
  (props.factoryId !== 'huakang-a' && row.manual_mark_action === 'CORRECT' && canEditMark(row))
const selectable = (row: ScheduleSummaryRow) => canBatch(row) || canSelectMark(row) || canBulkReview(row)
function innerBox(row: ScheduleSummaryRow) {
  if (row.has_inner_box != null) return row.has_inner_box
  const packing = schedulePacking({ carton_rule: row.carton_rule ?? '' })
  return packing ? Boolean(packing['内箱']) : null
}
const groupKey = (row: ScheduleSummaryRow) => JSON.stringify([
  scheduleBatchGroupKey({ customer_code: row.customer_code, item_no: row.item_no ?? undefined }), innerBox(row),
])
const showBatch = (row: ScheduleSummaryRow) => canBatch(row) && (row.same_item_batch_count ?? 0) >= 2
const selectedForMark = computed(() => batch.value.filter(canSelectMark))
function submitSelectedMarks(event: MouseEvent) {
  if (selectedForMark.value.some(row => row.manual_mark_action === 'CORRECT')) {
    emit('bulkMark', selectedForMark.value, event)
  } else {
    emit('bulkMark', selectedForMark.value)
  }
}
const selectedForBatch = computed(() => batch.value.filter(canBatch))
const selectedForReview = computed(() => batch.value.filter(canBulkReview))
const reviewRows = computed(() => (props.actions?.reviewRows.value ?? []).flatMap(row => {
  if (!canBulkReview(row)) return []
  const item = scheduleReviewDialogRow(row, props.canWork(row.customer_code), props.canAdjust?.(row.customer_code) ?? false)
  return item ? [item] : []
}))
const manualRows = computed(() => {
  const rows = props.actions?.manualRows.value ?? []
  return rows.every(row => canEditMark(row) || canMark(row)) ? rows : []
})
const candidateRow = computed(() => {
  const row = props.actions?.candidateRow.value
  return row && canInspectCandidates(row) ? row : null
})
watch([reviewRows, manualRows, candidateRow], ([rows, mark, candidates]) => {
  if (!rows.length && !mark.length && !candidates && props.actions?.dialogOpen.value) props.actions.closeDialog()
})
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

function reset(keepSelection = false) {
  location.value = null
  offset.value = 0
  if (!keepSelection) selected.value = new Map()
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
  const completed = new Set(props.actions?.consumeCompleted())
  if (prior && factory !== prior[0]) {
    linkedOrders.value = null
    customer.value = ''; queue.value = 'ATTENTION'; data.value = null
    filters.value = { ...defaultScheduleSummaryFilters }; search.value = ''
    emit('clearSearch')
  }
  const keepSelection = prior?.[0] === factory && completed.size > 0
  if (keepSelection) selected.value = new Map([...selected.value].filter(([id]) => !completed.has(id)))
  reset(keepSelection)
})
watch([queue, customer, search, filters], () => reset(), { deep: true, flush: 'sync' })
watch(() => props.location, (target) => {
  if (!target || target.factory_id !== props.factoryId) return
  clearFilters()
  queue.value = target.queue
  reset()
  location.value = target
  offset.value = target.offset
}, { immediate: true })
watch([offset, request], async ([skip], _, onCleanup) => {
  if (invalidDates.value) {
    loading.value = false
    return
  }
  const controller = new AbortController()
  onCleanup(() => controller.abort())
  loading.value = true; error.value = ''; stale.value = false
  const target = location.value?.offset === skip ? location.value : null
  try {
    const page = await readScheduleSummary({
      factory_id: props.factoryId, customer_code: customer.value, search: search.value,
      queue: queue.value, offset: skip, limit: pageSize, expected_version: target?.version ?? (skip ? data.value?.version ?? '' : ''),
    }, controller.signal, filters.value)
    if (controller.signal.aborted) return
    if (target && !page.items.some(row => schedulePointKey(row) === schedulePointKey(target.target))) {
      error.value = '这一页已找不到原定位行，请返回历史重新定位。'
      return
    }
    data.value = page
    if (selected.value.size) {
      const fresh = new Map(selected.value)
      for (const row of page.items) {
        const key = schedulePointKey(row)
        if (fresh.has(key)) selectable(row) ? fresh.set(key, row) : fresh.delete(key)
      }
      selected.value = fresh
    }
  } catch (cause) {
    if (controller.signal.aborted) return
    stale.value = (cause as { response?: { status?: number } }).response?.status === 409
    error.value = stale.value
      ? target ? '排期在定位期间已更新，请返回历史重新定位。' : '排期在翻页期间已更新。请刷新后从第一页核对。'
      : getApiErrorMessage(cause)
    if (stale.value) selected.value = new Map()
  } finally {
    if (!controller.signal.aborted) loading.value = false
  }
  if (target && !error.value && !controller.signal.aborted) {
    await nextTick()
    if (!controller.signal.aborted && location.value === target) {
      locatedRow.value?.focus()
      locatedRow.value?.scrollIntoView?.({ block: 'nearest' })
    }
  }
}, { immediate: true })
onBeforeUnmount(() => pickerController?.abort())

function openLinked(row: ScheduleSummaryRow, event: MouseEvent) {
  if (canInspectCandidates(row)) emit('candidates', row, event)
  else if (props.canReadOrders === false) return
  else if (row.orders.length === 1) emit('linked', row.orders[0]!.order_no)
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

function customerDue(row: ScheduleSummaryRow) {
  if (row.customer_due_date) return row.customer_due_date
  const evidence = row.field_capability?.customer_due_date
  return evidence && evidence !== 'EMPTY' ? '交期待核' : '交期未填'
}

function openSource(row: ScheduleSummaryRow) {
  const point = schedulePoint(row)
  if (point) {
    if (row.possible_revisions?.length && data.value) {
      revisionReviewError.value = ''
      revisionReview.value = { row, version: data.value.version }
      return
    }
    const count = row.folded_old_batches
    emit('source', count && data.value ? { ...point, folded: { count, version: data.value.version } } : point)
  }
}
async function confirmSeparateRevisions() {
  const review = revisionReview.value
  const point = review && schedulePoint(review.row)
  if (!point || !review || revisionReviewBusy.value) return
  const factory = props.factoryId
  revisionReviewBusy.value = true
  revisionReviewError.value = ''
  try {
    await separateScheduleRevisions(factory, point, review.version)
    if (factory === props.factoryId) { revisionReview.value = null; reset() }
  } catch (cause) {
    if (factory === props.factoryId) revisionReviewError.value = getApiErrorMessage(cause)
  } finally { revisionReviewBusy.value = false }
}
watch(() => props.factoryId, () => { revisionReview.value = null })

</script>

<template>
  <section aria-labelledby="carton-summary-heading" class="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm" data-testid="carton-schedule-summary">
    <header class="flex flex-wrap items-center justify-between gap-3 px-4 pt-4">
      <h2 id="carton-summary-heading" class="text-base font-bold text-slate-950">全厂当前有效排期汇总</h2>
      <div class="flex flex-wrap gap-2">
        <button type="button" class="carton-workspace-button" :disabled="loading || actionBusy" @click="reset()">
          <RefreshCw class="size-4" aria-hidden="true" />刷新汇总
        </button>
        <slot name="actions" />
      </div>
    </header>
    <div class="grid grid-cols-2 gap-2 px-4 pb-3 pt-3 lg:grid-cols-4" aria-label="排期分类">
      <button v-for="card in cards" :key="card.key" type="button" :aria-pressed="queue === card.key"
        class="flex items-center justify-between gap-2 rounded-lg border min-w-0 px-3 py-2.5 text-left text-xs font-semibold focus-visible:outline focus-visible:outline-2 focus-visible:outline-teal-700"
        :class="queue === card.key ? 'border-teal-600 bg-teal-50 text-teal-900' : 'border-slate-200 bg-white text-slate-600 hover:border-teal-300'"
        @click="queue = card.key">
        {{ card.label }} <span class="text-base font-bold tabular-nums">{{ !loading && !error && !invalidDates ? data?.counts[card.key] ?? '—' : '—' }}</span>
      </button>
    </div>
    <p v-if="queueHint" class="mx-4 mb-3 border-l-2 border-teal-500 pl-2.5 text-xs leading-5 text-slate-700" aria-live="polite">{{ queueHint }}</p>
    <CartonScheduleSummaryFilters v-model="filters" v-model:customer="customer" :customers="data?.customers ?? []" :invalid-dates="invalidDates" @clear="clearFilters" />
    <div class="grid h-[5.25rem] grid-rows-2 items-center gap-0.5 border-b border-slate-200 px-3 sm:h-12 sm:grid-cols-[minmax(0,1fr)_auto] sm:grid-rows-1 sm:gap-3 sm:px-4"
      role="group" aria-label="批量排期操作">
      <div class="flex min-w-0 items-center gap-2 overflow-x-auto text-xs">
        <span v-if="!batch.length && !singleDraftLabel && !draftLabel" class="line-clamp-2 text-slate-600">
          勾选后可批量标已下单，同客户、同货号、同装箱可合并下单。
        </span>
        <button v-if="singleDraftLabel" type="button" class="carton-workspace-button shrink-0" :disabled="actionBusy || singleDraftBusy"
          @click="emit('resumeSingle')">{{ singleDraftBusy ? '正在核实草稿…' : singleDraftLabel }}</button>
        <button v-if="draftLabel" type="button" class="carton-workspace-button shrink-0" :disabled="actionBusy" @click="emit('resume', $event)">{{ draftLabel }}</button>
        <span v-if="batch.length && !allSelectedSameBatchGroup && !selectedForReview.length" class="line-clamp-2 text-slate-600">
          {{ selectedForMark.length ? '可批量标已下单，合并下单需同客户、同货号、同装箱。' : '选择同客户、同货号、同装箱的排期可合并下单。' }}
        </span>
        <button v-if="anchor && allSelectedSameBatchGroup && remainingGroup > 0" type="button" class="carton-workspace-button shrink-0 text-teal-800"
          :disabled="busy" @click="openPicker(anchor, $event)">带上其余 {{ remainingGroup }} 条</button>
      </div>
      <div v-if="batch.length" class="flex min-w-0 items-center gap-2 overflow-x-auto whitespace-nowrap sm:justify-self-end">
        <button v-if="selectedForReview.length" type="button" class="carton-workspace-button shrink-0 text-teal-800" :disabled="busy"
          @click="emit('bulkReview', selectedForReview, $event)">确认已核对（{{ selectedForReview.length }}）</button>
        <button v-if="selectedForMark.length" type="button" class="carton-workspace-button shrink-0 text-teal-800" :disabled="busy"
          title="仅记录线下已买，不生成线上采购单" @click="submitSelectedMarks($event)">批量标记已下单（{{ selectedForMark.length }}）</button>
        <button v-if="allSelectedSameBatchGroup" type="button" class="carton-workspace-button carton-button-primary shrink-0" :disabled="busy"
          title="同货号批量下单仅支持同一客户、同一货号且同一装箱结构"
          @click="emit('batch', selectedForBatch)">同货号批量下单（{{ selectedForBatch.length }}）</button>
      </div>
    </div>
    <p v-if="pickerLoading" role="status" class="bg-teal-50 px-4 py-2 text-xs text-teal-900">正在读取同货号排期…</p>
    <p v-if="pickerError" role="alert" class="bg-amber-50 px-4 py-2 text-xs text-amber-900">{{ pickerError }}</p>
    <p v-if="location?.status === 'FOLDED' && location.offset === offset && !loading && !error" role="status"
      class="bg-teal-50 px-4 py-2 text-xs text-teal-900">
      已定位折叠代表行。可从高亮行的来源展开查看原批 {{ location.requested.source_sheet }} 第 {{ location.requested.source_row }} 行。
    </p>
    <template v-if="!invalidDates">
      <p v-if="error" role="alert" class="bg-amber-50 px-4 py-4 text-sm text-amber-900">{{ error }}
        <button type="button" class="ml-2 font-semibold underline" @click="reset()">{{ stale ? '刷新并返回第一页' : '重新读取' }}</button>
        <button v-if="location" type="button" class="ml-2 font-semibold underline" @click="emit('source', location.requested)">返回原表行</button>
      </p>
      <p v-else-if="loading" role="status" class="px-4 py-8 text-sm text-slate-600">正在读取有效排期…</p>
      <p v-else-if="!data?.items.length" class="px-4 py-10 text-center text-sm text-slate-500">当前筛选没有排期记录。</p>
      <div v-else class="carton-table-wrap overflow-x-auto">
        <table class="carton-table-fit w-full min-w-[1130px] table-fixed text-left text-xs">
          <colgroup><col class="w-[4%]"><col class="w-[12%]"><col class="w-[12%]"><col class="w-[11%]">
            <col class="w-[29%]"><col class="w-[7%]"><col class="w-[25%]"></colgroup>
          <thead class="bg-slate-50 text-slate-600">
            <tr>
              <th class="px-3 py-2.5 text-center" scope="col"><input type="checkbox" aria-label="勾选本页可操作排期"
                :checked="pageChecked" :indeterminate.prop="pagePartiallyChecked"
                :disabled="!selectableOnPage.length || busy || (batch.length >= SCHEDULE_BATCH_LIMIT && !selectedOnPage)" class="size-4 accent-teal-700" @change="togglePage"></th>
              <th class="px-3 py-2.5" scope="col">客户 / 合同</th><th class="px-3 py-2.5" scope="col">货号 / SO</th>
              <th class="px-3 py-2.5 text-right" scope="col">数量 / 客户交期</th><th class="px-3 py-2.5" scope="col">下单状态 / 关联单</th>
              <th class="px-3 py-2.5" scope="col">来源</th><th class="px-4 py-2.5 text-right" scope="col">操作</th>
            </tr>
          </thead>
          <tbody class="divide-y divide-slate-100">
            <tr v-for="row in data.items" :key="schedulePointKey(row)" :data-source-id="schedulePointKey(row)"
              :ref="el => locateRowRef(el, row)" :tabindex="locationKey === schedulePointKey(row) ? -1 : undefined"
              class="align-middle hover:bg-slate-50" :class="locationKey === schedulePointKey(row) ? 'bg-teal-100 outline outline-2 -outline-offset-2 outline-teal-700' : selected.has(schedulePointKey(row)) ? 'bg-teal-50/50' : ''">
              <td class="px-3 py-2.5 text-center">
                <input v-if="selectable(row)" type="checkbox" :checked="selected.has(schedulePointKey(row))"
                  :disabled="busy || (batch.length >= SCHEDULE_BATCH_LIMIT && !selected.has(schedulePointKey(row)))"
                  class="size-4 accent-teal-700" :aria-label="'选择 ' + row.contract_no + ' ' + row.source_sheet + ' ' + row.source_row" @change="toggle(row)" />
              </td>
              <td class="px-3 py-2.5"><strong class="block truncate" :title="row.customer_name">{{ row.customer_name }}</strong>
                <div class="truncate text-slate-600" :title="row.contract_no ?? undefined">{{ row.contract_no || '—' }}</div></td>
              <td class="px-3 py-2.5"><strong class="block truncate" :title="row.item_no ?? undefined">{{ row.item_no || '—' }}</strong>
                <div class="truncate text-slate-600" :title="row.source_reference || row.customer_po || undefined">{{ row.source_reference || row.customer_po || '—' }}</div></td>
              <td class="px-3 py-2.5 text-right tabular-nums">
                <strong class="block">{{ row.quantity ?? '—' }}</strong>
                <div class="truncate text-slate-600" :title="row.customer_due_date || row.field_notes?.customer_due_date">{{ customerDue(row) }}</div>
              </td>
              <td class="schedule-status-cell min-w-0 px-3 py-2">
                <CartonScheduleRowEvidence :row="row" :busy="busy" @linked="openLinked(row, $event)" />
              </td>
              <td class="schedule-source-cell px-3 py-2.5">
                <button v-if="schedulePoint(row)" type="button" class="block max-w-full truncate whitespace-nowrap text-left font-semibold text-teal-800 hover:underline"
                  :title="[row.filename, row.source_sheet].filter(Boolean).join(' · ')" @click="openSource(row)">第 {{ row.source_row }} 行</button>
                <span v-else class="text-slate-500">未留行号</span>
              </td>
              <td class="schedule-actions-cell px-4 py-2.5">
                <CartonScheduleSummaryActionsCell :row="row" :can-batch="showBatch(row)" :can-order="canOrder(row)"
                  :can-mark="canMark(row)" :can-review="canReview(row)" :can-edit-mark="canEditMark(row)"
                  :can-inspect-candidates="canInspectCandidates(row)" :busy="busy"
                  @pick="openPicker(row, $event)" @order="emit('order', row)" @mark="emit('mark', row)"
                  @review="emit('review', row, $event)" @linked="openLinked(row, $event)" @source="openSource(row)"
                  @manual-mark="emit('manualMark', row, $event)" @candidates="emit('candidates', row, $event)" />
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

    <CartonScheduleSummaryDialogs v-if="actions" :actions="actions" :factory-id="factoryId"
      :review-rows="reviewRows" :manual-rows="manualRows" :candidate-row="candidateRow" />
    <CartonOrderDetailDialog v-if="revisionReview" title="核对原表" hide-footer compact :busy="revisionReviewBusy"
      description="这两条可能是同一单，先核对原表，确认前不要下单。" close-label="关闭原表核对" @close="revisionReview = null">
      <div class="grid gap-3 sm:grid-cols-2">
        <article v-for="source in revisionReview.row.possible_revisions" :key="schedulePointKey(source)"
          class="min-w-0 rounded-lg border p-3 text-sm">
          <h4 class="break-all font-semibold">{{ source.filename }}</h4>
          <p class="mt-1 text-slate-600">{{ source.source_sheet }} · 第 {{ source.source_row }} 行</p>
          <dl class="mt-2 grid grid-cols-[auto_minmax(0,1fr)] gap-x-2 gap-y-1 text-xs">
            <dt>订单类型</dt><dd>{{ source.order_type || '未填' }}</dd>
            <dt>合同</dt><dd class="break-all">{{ source.contract_no || '未填' }}</dd>
            <dt>客户 PO / SO</dt><dd class="break-all">{{ source.customer_po || '未填' }} / {{ source.source_reference || '未填' }}</dd>
            <dt>货号</dt><dd>{{ source.item_no || '未填' }}</dd>
            <dt>数量 / 装箱</dt><dd>{{ source.quantity ?? '未填' }} / {{ source.carton_rule || '未填' }}</dd>
            <dt>客户交期</dt><dd>{{ source.customer_due_date || '未填' }}</dd>
          </dl>
          <button type="button" class="carton-workspace-button mt-3" :disabled="revisionReviewBusy"
            @click="revisionReview = null; emit('source', source)">打开原表第 {{ source.source_row }} 行</button>
        </article>
      </div>
      <p v-if="revisionReviewError" role="alert" class="text-sm text-red-700">{{ revisionReviewError }}</p>
      <div v-if="canWork(revisionReview.row.customer_code)" class="mt-3 flex justify-end">
        <button type="button" class="carton-workspace-button" :disabled="revisionReviewBusy" @click="confirmSeparateRevisions">确认是两笔</button>
      </div>
    </CartonOrderDetailDialog>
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


<style scoped>
@container (max-width:900px) {
  .carton-table-fit tbody tr > .schedule-actions-cell { grid-column: 1 / -1; }
}
@container (max-width:600px) {
  .carton-table-fit tbody tr > :is(.schedule-status-cell, .schedule-source-cell) { grid-column: 1 / -1; }
}
</style>
