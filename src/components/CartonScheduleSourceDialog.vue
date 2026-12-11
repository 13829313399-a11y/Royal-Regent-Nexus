<script setup lang="ts">
import { computed, nextTick, ref, shallowRef, watch } from 'vue'
import CartonOrderDetailDialog from '@/components/CartonOrderDetailDialog.vue'
import CartonQuickAssetLibrary from '@/components/CartonQuickAssetLibrary.vue'
import CartonScheduleFoldedMembers from '@/components/CartonScheduleFoldedMembers.vue'
import type { CartonImportBatchResponse } from '@/api/cartonProcurement'
import type { CartonDocumentContext } from '@/api/cartonQuickAssets'
import { cartonScheduleMarksApi } from '@/api/cartonScheduleMarks'
import {
  readScheduleSummaryLocation, scheduleLocationMessages, type SchedulePoint, type ScheduleSourcePoint,
  type ScheduleSummaryLocation, type ScheduleSummaryLocationResult,
} from '@/features/carton-procurement/scheduleSummary'
import { getApiErrorMessage, http } from '@/lib/http'

type ParseSummary = CartonImportBatchResponse['parse_summary'] & {
  row_evidence?: { field_notes?: Record<string, string> }[]
  display_warnings?: string[]
}
type HistoryBatch = Omit<CartonImportBatchResponse, 'parse_summary'> & { parse_summary: ParseSummary }
const props = defineProps<{
  factoryId: string; batchId: string; sheet?: string; row?: number
  folded?: ScheduleSourcePoint['folded']; candidateSearch?: string; canReadMarks?: boolean
}>()
const emit = defineEmits<{ close: []; source: [point: ScheduleSourcePoint]; locate: [location: ScheduleSummaryLocation] }>()
const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null
const batch = shallowRef<HistoryBatch | null>(null)
const loading = ref(true)
const error = ref('')
const retry = ref(0)
interface HistoricalException {
  id: string; exception_no: string; title: string; description: string; created_at: string
  resolution_note: string; resolved_by_name: string; resolved_at: string
}
const historicalExceptions = shallowRef<HistoricalException[]>()
const historicalTotal = ref(0), historicalOffset = ref(0), historicalError = ref(''), historicalLoading = ref(false)
let exceptionRead = 0
watch(() => [props.factoryId, props.batchId], () => {
  exceptionRead++
  historicalExceptions.value = undefined; historicalOffset.value = 0; historicalTotal.value = 0
  historicalError.value = ''; historicalLoading.value = false
})
async function readHistoricalExceptions(offset = 0) {
  const sequence = ++exceptionRead
  historicalLoading.value = true; historicalError.value = ''
  try {
    const { data } = await http.get<{ items: HistoricalException[]; total: number }>(
      `/carton-procurement/imports/${encodeURIComponent(props.batchId)}/exception-history`,
      { params: { factory_id: props.factoryId, offset } },
    )
    if (sequence !== exceptionRead) return
    historicalExceptions.value = data.items; historicalTotal.value = data.total; historicalOffset.value = offset
  } catch (cause) {
    if (sequence === exceptionRead) historicalError.value = getApiErrorMessage(cause)
  } finally {
    if (sequence === exceptionRead) historicalLoading.value = false
  }
}
const sheet = ref('')
const page = ref(0)
const selectedIndex = ref<number | null>(null)
const rowHeading = ref<HTMLElement | null>(null)
const enteredCandidateSearch = computed(() => props.sheet == null || props.row == null ? props.candidateSearch?.trim() || '' : '')
const pageSize = 50
const sections: Record<string, string> = { PENDING: '待下单', CANCELLED: '退单', SHIPPED: '已走货' }
const rows = computed(() => {
  const source = batch.value?.parse_summary.rows
  return Array.isArray(source) ? source.flatMap((item, index) =>
    item && typeof item === 'object' && !Array.isArray(item) ? [{ item, index }] : []) : []
})
const fieldMappings = computed(() => {
  const mappings = batch.value?.parse_summary.field_mappings
  return Array.isArray(mappings) ? mappings.filter(item => item && typeof item === 'object' && !Array.isArray(item)) : []
})
const batchClues = computed(() => {
  if (!batch.value) return {}
  const { rows: _rows, row_evidence: _hints, display_warnings: _warnings, ...header } = batch.value.parse_summary
  return _rows != null && !Array.isArray(_rows) ? { ...header, rows: _rows } : header
})
const sheets = computed(() => Array.from(new Set(rows.value.map(({ item }) => item.source_sheet || ''))))
const candidateRows = computed(() => {
  const query = enteredCandidateSearch.value.normalize('NFKC').toLocaleLowerCase()
  return query ? rows.value.filter(({ item }) => [
    item.contract_no, item.reference, item.item_no, item.source_item_no, item.source_reference, item.customer_po,
  ].some(value => String(value ?? '').normalize('NFKC').toLocaleLowerCase().includes(query))) : []
})
const visibleRows = computed(() => enteredCandidateSearch.value
  ? candidateRows.value : rows.value.filter(({ item }) => (item.source_sheet || '') === sheet.value))
const shown = computed(() => visibleRows.value.slice(page.value * pageSize, (page.value + 1) * pageSize))
const selected = computed(() => rows.value.find(({ index }) => index === selectedIndex.value)?.item)
const hints = computed(() => selectedIndex.value != null ? batch.value?.parse_summary.row_evidence?.[selectedIndex.value]?.field_notes : undefined)
const coordinates = computed<SchedulePoint | null>(() => selected.value?.source_sheet && selected.value.source_row != null
  ? { batch_id: props.batchId, source_sheet: selected.value.source_sheet, source_row: selected.value.source_row } : null)
const matchingCoordinate = computed(() => coordinates.value && rows.value.filter(({ item }) =>
  item.source_sheet === coordinates.value?.source_sheet && item.source_row === coordinates.value?.source_row).length === 1)
const requestedStatus = ref('')
const locationResult = shallowRef<ScheduleSummaryLocationResult | null>(null)
const locationError = ref('')
const locationBusy = ref(false)
const locationRetry = ref(0)
const markContext = shallowRef<CartonDocumentContext>()
const markState = ref<'idle' | 'loading' | 'ready' | 'error'>('idle')
const markError = ref('')
const marksAllowed = computed(() => props.canReadMarks && matchingCoordinate.value
  && batch.value?.import_type === 'WEEKLY_SCHEDULE' && batch.value.status !== 'REJECTED')
let markController: AbortController | undefined
let movingToSummary = false

function focusHistoryRow() {
  void nextTick(() => {
    rowHeading.value?.focus()
    rowHeading.value?.scrollIntoView?.({ block: 'nearest' })
  })
}

function setInitialRow() {
  requestedStatus.value = ''
  selectedIndex.value = null
  sheet.value = props.sheet ?? sheets.value[0] ?? ''
  page.value = 0
  if (props.row == null || props.sheet == null) return
  const matches = visibleRows.value.filter(({ item }) => item.source_row === props.row && item.source_sheet === props.sheet)
  if (matches.length !== 1) {
    requestedStatus.value = matches.length ? scheduleLocationMessages.AMBIGUOUS : scheduleLocationMessages.MISSING
    return
  }
  selectedIndex.value = matches[0]!.index
  page.value = Math.floor(visibleRows.value.findIndex(({ index }) => index === selectedIndex.value) / pageSize)
  focusHistoryRow()
}

watch([() => props.factoryId, () => props.batchId, retry], async ([factory, id], _, onCleanup) => {
  const controller = new AbortController()
  onCleanup(() => controller.abort())
  batch.value = null
  selectedIndex.value = null
  error.value = ''
  loading.value = true
  try {
    const result = await http.get<HistoryBatch>(`/carton-procurement/schedule-history/${encodeURIComponent(id)}`, {
      params: { factory_id: factory }, signal: controller.signal,
    })
    if (controller.signal.aborted) return
    batch.value = result.data
    setInitialRow()
  } catch (cause) {
    if (!controller.signal.aborted) error.value = getApiErrorMessage(cause)
  } finally {
    if (!controller.signal.aborted) loading.value = false
  }
}, { immediate: true })
watch([() => props.sheet, () => props.row, enteredCandidateSearch], () => {
  if (batch.value) setInitialRow()
})

watch([coordinates, matchingCoordinate, locationRetry], async ([point, unique], _, onCleanup) => {
  const controller = new AbortController()
  onCleanup(() => controller.abort())
  locationResult.value = null
  locationError.value = ''
  locationBusy.value = false
  if (!point || !unique || batch.value?.status === 'REJECTED' || batch.value?.import_type !== 'WEEKLY_SCHEDULE') return
  locationBusy.value = true
  try {
    const result = await readScheduleSummaryLocation(props.factoryId, point, controller.signal)
    if (!controller.signal.aborted) locationResult.value = result
  } catch (cause) {
    if (!controller.signal.aborted) locationError.value = getApiErrorMessage(cause)
  } finally {
    if (!controller.signal.aborted) locationBusy.value = false
  }
})

watch([coordinates, marksAllowed], (_, __, onCleanup) => {
  markController?.abort()
  onCleanup(() => markController?.abort())
  markContext.value = undefined
  markState.value = 'idle'
  markError.value = ''
}, { immediate: true })

async function openMarks() {
  const point = coordinates.value
  if (!point || !marksAllowed.value) return
  markController?.abort()
  const controller = new AbortController()
  markController = controller
  markState.value = 'loading'
  markError.value = ''
  try {
    const workspace = await cartonScheduleMarksApi.get(props.factoryId, point.batch_id, controller.signal, [
      { source_sheet: point.source_sheet, source_row: point.source_row },
    ])
    if (controller.signal.aborted) return
    const row = workspace.rows.find(item => item.source_sheet === point.source_sheet && item.source_row === point.source_row)
    if (row?.source_fingerprint && row.status !== 'RESTRICTED') {
      markContext.value = { source: 'SCHEDULE', kind: 'SCHEDULE', id: point.batch_id,
        sheet: point.source_sheet, row: point.source_row, fingerprint: row.source_fingerprint }
      markState.value = 'ready'
    } else {
      markState.value = 'error'
      markError.value = '这条原表行没有可查看的关联箱唛。'
    }
  } catch (cause) {
    if (controller.signal.aborted) return
    markState.value = 'error'
    markError.value = getApiErrorMessage(cause)
  }
}

function selectRow(index: number) {
  selectedIndex.value = index
  requestedStatus.value = ''
  focusHistoryRow()
}
function locate(location: ScheduleSummaryLocation) {
  movingToSummary = true
  emit('locate', location)
}
function restoreFocus(event: Event) {
  event.preventDefault()
  if (!movingToSummary && opener?.isConnected) void nextTick(() => opener.focus())
}
</script>

<template>
  <CartonOrderDetailDialog :title="batch?.original_filename || '历史排期批次'" close-label="关闭历史排期"
    :description="batch?.status === 'REJECTED' ? '已撤销 · 只读原批证据' : batch?.import_type === 'INSPECTION_SCHEDULE' ? '查货提醒历史 · 原批导入记录' : '历史排期 · 原批导入记录'"
    @close="emit('close')" @close-auto-focus="restoreFocus">
    <p v-if="loading" role="status" class="text-sm text-slate-600">正在读取历史排期…</p>
    <p v-else-if="error" role="alert" class="text-sm text-amber-900">{{ error }} <button type="button" class="underline" @click="retry++">重试</button></p>
    <template v-else-if="batch">
      <p class="text-xs text-slate-600">{{ batch.imported_by_name || '导入人未留存' }} · {{ batch.created_at.replace('T', ' ').slice(0, 16) }} · {{ rows.length }} 行</p>
      <section v-if="selected" class="space-y-3 rounded-lg border border-slate-200 bg-slate-50 p-4">
        <h3 ref="rowHeading" tabindex="-1" class="rounded text-sm font-semibold text-slate-900">原表 · {{ selected.source_sheet || '未留存表页' }} · 第 {{ selected.source_row ?? '—' }} 行</h3>
        <dl class="grid gap-3 text-xs sm:grid-cols-3">
          <div><dt class="text-slate-500">合同 / 货号</dt><dd>{{ selected.contract_no || selected.reference || '—' }} / {{ selected.item_no || '—' }}</dd></div>
          <div><dt class="text-slate-500">SO / 客户 PO</dt><dd>{{ selected.source_reference || '—' }} / {{ selected.customer_po || selected.po_numbers || '—' }}</dd></div>
          <div><dt class="text-slate-500">数量 / 装箱</dt><dd>{{ selected.quantity ?? '—' }} / {{ selected.carton_rule || '—' }}</dd></div>
          <div><dt class="text-slate-500">原表分区 / 类型</dt><dd>{{ sections[selected.schedule_section || ''] || '—' }} / {{ selected.order_type || '—' }}</dd></div>
          <div><dt class="text-slate-500">验货期 / 客户交期</dt><dd>{{ selected.source_inspection_window || selected.inspection_window || '—' }} / {{ selected.source_customer_due_date || selected.customer_due_date || '—' }}</dd></div>
          <div><dt class="text-slate-500">原表备注</dt><dd class="whitespace-pre-wrap break-words">{{ selected.note || '—' }}</dd></div>
          <template v-if="batch.import_type === 'INSPECTION_SCHEDULE'">
            <div><dt class="text-slate-500">导入时匹配订单</dt><dd>{{ selected.order_no || '—' }}</dd></div>
            <div><dt class="text-slate-500">导入时要求到仓</dt><dd>{{ selected.required_delivery_date || '—' }}</dd></div>
            <div v-if="selected.suggestion"><dt class="text-slate-500">导入时查货提示</dt><dd>{{ selected.suggestion }}</dd></div>
          </template>
        </dl>
        <p v-for="(hint, field) in hints" :key="field" class="text-xs text-amber-900">{{ hint }}</p>
        <details class="text-xs text-slate-700">
          <summary class="cursor-pointer font-medium">完整原行解析记录</summary>
          <pre class="mt-2 max-h-64 overflow-auto whitespace-pre-wrap break-all rounded border bg-white p-3">{{ JSON.stringify(selected, null, 2) }}</pre>
        </details>
        <CartonScheduleFoldedMembers v-if="folded && coordinates && coordinates.source_sheet === props.sheet && coordinates.source_row === props.row"
          :factory-id="factoryId" :representative="coordinates"
          :version="folded.version" :count="folded.count" @source="emit('source', $event)" />
      </section>

      <section v-if="selected" class="space-y-2 rounded-lg border border-teal-200 bg-teal-50/60 p-4 text-xs">
        <h3 class="text-sm font-semibold text-teal-950">当前汇总定位</h3>
        <p v-if="batch.status === 'REJECTED'">{{ scheduleLocationMessages.WITHDRAWN }}</p>
        <p v-else-if="batch.import_type === 'INSPECTION_SCHEDULE'">{{ scheduleLocationMessages.NOT_WEEKLY }}</p>
        <p v-else-if="!matchingCoordinate">{{ coordinates ? scheduleLocationMessages.AMBIGUOUS : '原表没有完整行坐标，无法定位当前汇总。' }}</p>
        <p v-else-if="locationBusy" role="status">正在核实当前排期…</p>
        <p v-else-if="locationError" role="alert">{{ locationError }} <button type="button" class="underline" @click="locationRetry++">重试</button></p>
        <template v-else-if="locationResult">
          <p role="status">{{ scheduleLocationMessages[locationResult.status] }}</p>
          <template v-if="locationResult.location">
            <p class="break-words">{{ locationResult.location.filename }} · {{ locationResult.location.target.source_sheet }} 第 {{ locationResult.location.target.source_row }} 行</p>
            <button type="button" class="carton-workspace-button font-semibold" @click="locate(locationResult.location)">
              {{ locationResult.status === 'SUPERSEDED' ? '查看新版排期' : locationResult.status === 'FOLDED' ? '定位折叠代表行' : '定位当前汇总行' }}
            </button>
          </template>
        </template>
      </section>

      <section v-if="marksAllowed" class="space-y-2 text-xs">
        <button v-if="markState !== 'ready'" type="button" class="carton-workspace-button" :disabled="markState === 'loading'" @click="openMarks">
          {{ markState === 'loading' ? '正在查找箱唛…' : '查看关联箱唛' }}
        </button>
        <p v-if="markError" role="status">{{ markError }}</p>
        <CartonQuickAssetLibrary v-if="markContext" :factory-id="factoryId" audience="warehouse" :document-context="markContext" read-only />
      </section>

      <div v-if="enteredCandidateSearch" class="text-xs text-slate-600" role="status">
        原记录只留存搜索条件「{{ enteredCandidateSearch }}」，找到 {{ candidateRows.length }} 条本批候选。请核对工作表和行号后选择。
      </div>
      <label v-else-if="sheets.length" class="flex items-center gap-2 text-xs">原表页
        <select v-model="sheet" class="rounded border border-slate-300 px-2 py-1" @change="page = 0">
          <option v-for="name in sheets" :key="name" :value="name">{{ name || '未留存表页' }}</option>
        </select>
      </label>
      <p v-if="requestedStatus" role="status" class="text-xs text-amber-900">{{ requestedStatus }}</p>
      <p v-if="!shown.length && !enteredCandidateSearch" class="text-sm text-slate-500">当前原表页没有可读解析行。</p>
      <div v-if="shown.length" class="overflow-x-auto rounded-lg border border-slate-200">
        <table class="w-full min-w-[620px] text-left text-xs">
          <thead class="bg-slate-50 text-slate-600"><tr>
            <th scope="col" class="px-3 py-2">表页 / 行号</th><th scope="col" class="px-3 py-2">合同 / 货号</th>
            <th scope="col" class="px-3 py-2">SO / 客户 PO</th><th scope="col" class="px-3 py-2">验货期 / 客户交期</th>
          </tr></thead>
          <tbody class="divide-y divide-slate-100">
            <tr v-for="{ item, index } in shown" :key="index" :class="{ 'bg-teal-50': index === selectedIndex }">
              <td class="px-3 py-2">
                <button type="button" class="font-semibold text-teal-800 underline" :aria-current="index === selectedIndex ? 'true' : undefined" @click="selectRow(index)">
                  {{ item.source_sheet || '未留存表页' }} · 第 {{ item.source_row ?? '—' }} 行
                </button>
              </td>
              <td class="px-3 py-2">{{ item.contract_no || item.reference || '—' }} / {{ item.item_no || '—' }}</td>
              <td class="px-3 py-2">{{ item.source_reference || '—' }} / {{ item.customer_po || '—' }}</td>
              <td class="px-3 py-2">{{ item.source_inspection_window || item.inspection_window || '—' }} / {{ item.source_customer_due_date || item.customer_due_date || '—' }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <nav v-if="visibleRows.length > pageSize" class="flex items-center justify-end gap-2 text-xs" aria-label="原表分页">
        <button type="button" class="carton-workspace-button" :disabled="page === 0" @click="page--">上一页</button>
        <span>{{ page + 1 }} / {{ Math.ceil(visibleRows.length / pageSize) }}</span>
        <button type="button" class="carton-workspace-button" :disabled="(page + 1) * pageSize >= visibleRows.length" @click="page++">下一页</button>
      </nav>
      <details v-if="['WEEKLY_SCHEDULE', 'INSPECTION_SCHEDULE'].includes(batch.import_type)" class="text-xs text-slate-700"
        @toggle="event => { if ((event.target as HTMLDetailsElement).open && !historicalExceptions && !historicalLoading) readHistoricalExceptions() }">
        <summary class="cursor-pointer font-medium">本批历史异常记录</summary>
        <p v-if="historicalError" role="alert" class="mt-2">{{ historicalError }} <button type="button" class="underline" @click="readHistoricalExceptions(historicalOffset)">重试</button></p>
        <p v-else-if="historicalLoading" role="status" class="mt-2">正在读取历史记录…</p>
        <p v-else-if="!historicalExceptions?.length" class="mt-2">本批没有旧异常记录。</p>
        <ul v-else class="mt-2 divide-y">
          <li v-for="event in historicalExceptions" :key="event.id" class="space-y-1 py-2">
            <strong>{{ event.exception_no }} · {{ event.title }}</strong>
            <p class="whitespace-pre-line">{{ event.description }}</p>
            <p v-if="event.resolution_note">{{ event.resolved_by_name }} · {{ event.resolution_note }}</p>
          </li>
        </ul>
        <nav v-if="historicalTotal > 50" class="mt-2 flex justify-end gap-2" aria-label="历史异常记录分页">
          <button type="button" class="carton-workspace-button" :disabled="historicalLoading || historicalOffset === 0" @click="readHistoricalExceptions(historicalOffset - 50)">上一页</button>
          <button type="button" class="carton-workspace-button" :disabled="historicalLoading || historicalOffset + 50 >= historicalTotal" @click="readHistoricalExceptions(historicalOffset + 50)">下一页</button>
        </nav>
      </details>
      <details class="text-xs text-slate-700">
        <summary class="cursor-pointer font-medium">导入批次解析线索</summary>
        <p v-if="batch.parse_summary.message" class="mt-2">{{ batch.parse_summary.message }}</p>
        <p v-for="warning in batch.parse_summary.display_warnings ?? batch.parse_summary.warnings ?? []" :key="warning" class="mt-1 text-amber-900">{{ warning }}</p>
        <dl v-for="mapping in fieldMappings" :key="`${mapping.sheet}:${mapping.header_row}`" class="mt-2 border-t pt-2">
          <dt class="font-semibold">{{ mapping.sheet }} · 表头第 {{ mapping.header_row }} 行</dt>
          <dd class="mt-1 break-words">{{ Object.entries(mapping.fields || {}).map(([field, source]) => `${field} ← ${source}`).join(' · ') }}</dd>
        </dl>
        <pre class="mt-2 max-h-64 overflow-auto whitespace-pre-wrap break-all rounded border bg-white p-3">{{ JSON.stringify(batchClues, null, 2) }}</pre>
      </details>
    </template>
  </CartonOrderDetailDialog>
</template>
