<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, shallowRef, watch } from 'vue'
import { ChevronLeft, ChevronRight, Inbox, RefreshCw, RotateCcw, Search, Trash2 } from '@lucide/vue'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import {
  confirmShipment, getShipmentLines, listShipments, onShipmentChange, removeShipments,
  downloadGeneratedDocAttachment, downloadLoadingSheet, downloadW217Export, previewGeneratedDoc, previewLoadingSheet, previewW217Export,
  type ShipmentLine, type ShipmentModule, type ShipmentSummary,
} from '@/api/shippingMail'
import { shippingHistoryDownloadUrl } from '@/api/shippingDownload'
import { getApiErrorMessage, getApiErrorMessageAsync, type AccessFailure } from '@/lib/http'
import { useAuthStore } from '@/stores/auth'
import { shipmentStatusMeta, type ShipmentStatus } from './contracts'
import ShippingWorkbookPreviewModal from './ShippingWorkbookPreviewModal.vue'
import { useShippingWorkbookPreview } from './useShippingWorkbookPreview'
import { useShippingHistoryDownload } from './useShippingHistoryDownload'

const props = defineProps<{ factoryId: string }>()
const emit = defineEmits<{ notify: [message: string] }>()
const focusedId = ref('')
function focusShipment(id: string, module: ShipmentModule) {
  reset()
  focusedId.value = module + ':' + id
}
defineExpose({ focusShipment })
const auth = useAuthStore()
const canWrite = computed(() => props.factoryId === 'huaxing'
  && auth.can('shipping:read', props.factoryId) && auth.can('shipping:write', props.factoryId))
const rows = shallowRef<ShipmentSummary[]>([])
const loading = ref(true)
const error = ref('')
const syncFailed = ref(false)
const page = ref(1)
const pageSize = ref(50)
const grid = ref<HTMLElement>()
const refreshButton = ref<HTMLButtonElement>()
const sources = {
  loading: { label: '柜货单', kind: 'loading', category: 'so', action: '柜单' },
  truck_export: { label: '车单/散货单', kind: 'generated', category: 'truck', action: '车单' },
  so_dk: { label: 'DK 生成单', kind: 'generated', category: 'so', action: '柜单' },
  so_zuru: { label: 'ZURU 柜单', kind: 'generated', category: 'so', action: '柜单' },
  so_w217: { label: 'W 柜单', kind: 'w217', category: 'w217', action: '柜单' },
  truck_bulk: { label: '散货车单', kind: 'generated', category: 'truck', action: '车单' },
  truck_buzzbee: { label: '客上车单', kind: 'generated', category: 'truck', action: '车单' },
  supplement: { label: '补料单', kind: 'generated', category: 'supplement', action: '补料单' },
} as const
const sourceOf = (row: ShipmentSummary) => sources[row.module]
const rowKey = (row: ShipmentSummary) => row.module + ':' + row.id
type ShipmentCategory = typeof sources[ShipmentModule]['category']
const categories: Record<ShipmentCategory, string> = { so: 'SO排出货单', w217: 'W 柜单', truck: '车单', supplement: '补料单' }
const defaults = {
  category: '' as ShipmentCategory | '', module: '' as ShipmentModule | '',
  so: '', port: '', destination: '', type: '', status: '', from: '', to: '', cbm: '',
}
const filters = reactive({ ...defaults })
const categoryRows = computed(() => filters.category
  ? rows.value.filter(row => sourceOf(row).category === filters.category)
  : rows.value)
const modules = computed(() => [...new Set(categoryRows.value.map(row => row.module))])
const destinations = computed(() => {
  const names = new Map<string, string>()
  for (const row of rows.value) {
    const name = row.destination.trim()
    if (!name || /^[-—–/／]+$/.test(name)) continue
    const key = name.toLowerCase()
    if (!names.has(key)) names.set(key, name)
  }
  return [...names.values()].sort((a, b) => a.localeCompare(b, 'zh-CN'))
})
const types = computed(() => [...new Set(rows.value.map(row => row.containerType).filter(Boolean))].sort())
const statuses = computed(() => [...new Set(['shipped', ...rows.value.map(row => row.status)])])
const invalidRange = computed(() => Boolean(filters.from && filters.to && filters.to < filters.from))

function statusLabel(status: string) {
  if (status === 'shipped') return '已出货'
  if (status === 'completed') return '任务完成'
  if (status === 'created') return '已创建'
  return shipmentStatusMeta[status as ShipmentStatus]?.label || status || '—'
}

function displayDate(value: string) {
  return value ? value.replace('T', ' ').slice(0, 16) : '—'
}

function volume(value: number | null) {
  return value == null ? '—' : value.toFixed(3)
}

const filtered = computed(() => {
  const so = filters.so.trim().toLowerCase()
  const destination = filters.destination.toLowerCase()
  return categoryRows.value.filter(row => {
    const day = row.shipDate.slice(0, 10)
    return (!focusedId.value || focusedId.value === rowKey(row)) && row.soNo.toLowerCase().includes(so)
      && (!filters.module || filters.module === row.module)
      && (!filters.port || row.port.trim() === filters.port)
      && (!destination || row.destination.trim().toLowerCase() === destination)
      && (!filters.type || filters.type === row.containerType)
      && (!filters.status || filters.status === row.status)
      && (!filters.from || day >= filters.from)
      && (!filters.to || (day && day <= filters.to))
      && (filters.cbm === '' || (row.cbm !== null && Number(volume(row.cbm)) === Number(filters.cbm)))
  })
})
const pages = computed(() => Math.max(1, Math.ceil(filtered.value.length / pageSize.value)))
type ShipmentRow = ShipmentSummary & { soNumbers: string[] }
const pageRows = computed<ShipmentRow[]>(() => filtered.value
  .slice((page.value - 1) * pageSize.value, page.value * pageSize.value)
  // The register joins distinct SO numbers with " / ". A slash inside an SO is part of the number.
  .map(row => ({ ...row, soNumbers: row.soNo ? row.soNo.split(' / ') : [] })))

const checked = ref(new Set<string>())
const versionKey = (row: ShipmentSummary) => rowKey(row) + ':' + row.revision
const checkedPageCount = computed(() => pageRows.value.filter(row => checked.value.has(versionKey(row))).length)
const removal = shallowRef<{ all: boolean; records: ShipmentSummary[] }>()
const removing = ref(false)
const removalError = ref('')
const removalStale = computed(() => {
  if (!removal.value) return false
  const current = new Map(filtered.value.map(row => [versionKey(row), row.status]))
  return removal.value.records.some(row => current.get(versionKey(row)) !== row.status)
})

function togglePage(select: boolean) {
  for (const row of pageRows.value) {
    if (select) checked.value.add(versionKey(row))
    else checked.value.delete(versionKey(row))
  }
}

function askRemoval(all: boolean, event: MouseEvent) {
  if (!canWrite.value || removing.value || invalidRange.value || loading.value) return
  const records = filtered.value.filter(row => all || checked.value.has(versionKey(row)))
  if (!records.length) return
  trigger = event.currentTarget as HTMLElement
  removalError.value = ''
  removal.value = { all, records }
}

async function submitRemoval() {
  const pending = removal.value
  if (!pending || !canWrite.value || removing.value || removalStale.value) return
  removing.value = true
  removalError.value = ''
  try {
    const { removed } = await removeShipments(props.factoryId, pending.records)
    if (disposed || pending !== removal.value) return
    const keys = new Set(pending.records.map(rowKey))
    rows.value = rows.value.filter(row => !keys.has(rowKey(row)))
    checked.value.clear()
    removal.value = undefined
    emit('notify', '已从出货单管理移除 ' + removed + ' 条记录，原文档和出货确认已保留。')
    void refresh(true)
  } catch (cause) {
    if (disposed || pending !== removal.value) return
    removalError.value = getApiErrorMessage(cause)
    const status = (cause as AccessFailure)?.response?.status
    if (status && [401, 403, 404, 409].includes(status)) void refresh(true)
  } finally {
    removing.value = false
  }
}

function reset() {
  focusedId.value = ''
  Object.assign(filters, defaults)
  page.value = 1
}

watch(() => filters.category, category => {
  if (category && filters.module && sources[filters.module].category !== category) filters.module = ''
})
watch(destinations, names => {
  if (filters.destination && !error.value) {
    const selected = filters.destination.toLowerCase()
    filters.destination = names.find(name => name.toLowerCase() === selected) ?? ''
  }
})
watch([filters, pageSize], () => { page.value = 1 })
watch([filters, focusedId], () => checked.value.clear())
watch(canWrite, allowed => {
  if (!allowed) {
    checked.value.clear()
    removal.value = undefined
  }
})
watch(filtered, records => {
  if (!checked.value.size) return
  const visible = new Set(records.map(versionKey))
  for (const key of checked.value) if (!visible.has(key)) checked.value.delete(key)
})
watch(pages, count => { page.value = Math.min(count, page.value) })
watch([filters, pageSize, page], () => { if (grid.value) grid.value.scrollTop = 0 })

let disposed = false
let activeRead: AbortController | undefined
let changedWhileBusy = false
let accessDenied = false

function sync() {
  if (disposed || accessDenied || document.hidden || !navigator.onLine || activeRead) return
  void refresh(true)
}

async function refresh(background = false) {
  activeRead?.abort()
  const request = new AbortController()
  activeRead = request
  changedWhileBusy = false
  if (!background) {
    loading.value = true
    error.value = ''
    syncFailed.value = false
    accessDenied = false
  }
  try {
    const data = await listShipments(props.factoryId, request.signal)
    if (request.signal.aborted) return
    const unique = new Map<string, ShipmentSummary>()
    for (const row of data) {
      if (Object.hasOwn(sources, row.module) && !unique.has(rowKey(row))) {
        unique.set(rowKey(row), { ...row, soNo: row.soNo?.trim() || '' })
      }
    }
    rows.value = [...unique.values()]
    error.value = ''
    syncFailed.value = false
  } catch (cause) {
    if (request.signal.aborted) return
    const status = (cause as AccessFailure | undefined)?.response?.status
    accessDenied = status === 401 || status === 403
    if (accessDenied) {
      removal.value = undefined
      checked.value.clear()
      selection.value = undefined
      lines.value = []
      closePreview()
      clearDownload()
      reset()
    }
    if (background && !accessDenied && !error.value) {
      syncFailed.value = true
    } else {
      rows.value = []
      syncFailed.value = false
      error.value = getApiErrorMessage(cause)
    }
  } finally {
    if (activeRead === request) {
      activeRead = undefined
      loading.value = false
      if (changedWhileBusy) sync()
    }
  }
}

let timer: number
let unsubscribe: () => void
onMounted(() => {
  unsubscribe = onShipmentChange(props.factoryId, () => {
    // A committed change can arrive after an in-flight read took its snapshot.
    if (activeRead) changedWhileBusy = true
    else sync()
  })
  window.addEventListener('focus', sync)
  window.addEventListener('online', sync)
  document.addEventListener('visibilitychange', sync)
  timer = window.setInterval(sync, 10_000)
  void refresh()
})

onBeforeUnmount(() => {
  disposed = true
  activeRead?.abort()
  window.clearInterval(timer)
  unsubscribe()
  window.removeEventListener('focus', sync)
  window.removeEventListener('online', sync)
  document.removeEventListener('visibilitychange', sync)
})

type Mode = 'details' | 'volume' | 'confirm'
const selection = shallowRef<{ row: ShipmentRow; mode: Mode }>()
const lines = shallowRef<ShipmentLine[]>([])
const linesBusy = ref(false)
const linesError = ref('')
const confirming = ref(false)
const confirmError = ref('')
const confirmBlocker = computed(() => {
  if (selection.value?.mode !== 'confirm') return ''
  if (!canWrite.value) return '当前账号没有确认出货权限。'
  const selected = selection.value.row
  const latest = rows.value.find(row => rowKey(row) === rowKey(selected))
  if (!latest || latest.revision !== selected.revision) return '单据已更新或移除，请关闭后重新核对。'
  if (latest.status === 'shipped') return '这张单已确认出货，请关闭后查看确认记录。'
  if (latest.status === 'cancelled') return '关联任务已取消，不能确认出货。'
  return ''
})
let trigger: HTMLElement | null = null

async function loadLines() {
  const current = selection.value
  if (!current) return
  linesBusy.value = true
  linesError.value = ''
  try {
    const result = await getShipmentLines(props.factoryId, current.row.id, current.row.revision, current.row.module)
    if (current === selection.value) lines.value = result
  } catch (cause) {
    if (current === selection.value) linesError.value = getApiErrorMessage(cause)
  } finally {
    if (current === selection.value) linesBusy.value = false
  }
}

function open(row: ShipmentRow, mode: Mode, event: MouseEvent) {
  trigger = event.currentTarget as HTMLElement
  selection.value = { row, mode }
  confirmError.value = ''
  lines.value = []
  void loadLines()
}

async function submitConfirmation() {
  const current = selection.value
  if (current?.mode !== 'confirm' || confirming.value || confirmBlocker.value || linesBusy.value || linesError.value) return
  const { row } = current
  confirming.value = true
  confirmError.value = ''
  try {
    const receipt = await confirmShipment(props.factoryId, row.id, row.revision, row.module)
    if (disposed || current !== selection.value) return
    rows.value = rows.value.map(item => rowKey(item) === rowKey(row) && item.revision === row.revision
      ? { ...item, ...receipt } : item)
    selection.value = undefined
    emit('notify', '本单已确认出货，可在「查看」中核对确认人和时间。')
    // A read started before confirmation could still return the old status.
    if (activeRead) void refresh(true)
  } catch (cause) {
    if (disposed || current !== selection.value) return
    confirmError.value = getApiErrorMessage(cause)
    const status = (cause as AccessFailure)?.response?.status
    if (status && [401, 403, 404, 409].includes(status)) void refresh(true)
  } finally {
    confirming.value = false
  }
}

function restoreFocus(event: Event) {
  event.preventDefault()
  void nextTick(() => (trigger?.isConnected ? trigger : refreshButton.value)?.focus({ preventScroll: true }))
}

const { preview, showPreview, closePreview } = useShippingWorkbookPreview<ShipmentSummary>(() => props.factoryId)
const { prepareDownload, clearDownload, receipt } = useShippingHistoryDownload('generated', () => props.factoryId)
const downloading = ref(false)
const downloadError = ref('')

function viewSheet(row: ShipmentSummary) {
  clearDownload()
  downloadError.value = ''
  const { kind, label } = sourceOf(row)
  const load = { loading: previewLoadingSheet, generated: previewGeneratedDoc, w217: previewW217Export }[kind]
  return showPreview(row, label, () => load(props.factoryId, row.id))
}

async function download(row: ShipmentSummary) {
  if (downloading.value) return
  downloading.value = true
  downloadError.value = ''
  const { kind, category, label } = sourceOf(row)
  const fallbackName = preview.value?.filename || label
  const fetchFile = { loading: downloadLoadingSheet, generated: downloadGeneratedDocAttachment, w217: downloadW217Export }[kind]
  const { factoryId, isCurrent, save } = prepareDownload(row.id, kind)
  try {
    const { blob, filename } = await fetchFile(factoryId, row.id)
    if (isCurrent()) await save(blob, filename || fallbackName, category)
  } catch (cause) {
    if (isCurrent()) downloadError.value = await getApiErrorMessageAsync(cause)
  } finally {
    downloading.value = false
  }
}
</script>

<template>
  <section class="shipment-panel overflow-hidden rounded-xl border border-emerald-100 bg-white text-xs text-slate-700" aria-label="出货单管理">
    <header class="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 px-4 py-3.5">
      <div class="flex flex-wrap items-center gap-2.5">
        <h2 class="text-base font-bold text-emerald-950">出货单管理</h2>
        <span v-if="!error && !loading" role="status" class="rounded-full bg-emerald-50 px-2 py-0.5 text-[11px] font-semibold tabular-nums text-emerald-800">共 {{ filtered.length }} 条</span>
        <button v-if="focusedId" type="button" class="font-semibold text-teal-700 hover:underline" @click="reset">仅关联单据 · 查看全部</button>
        <select v-if="modules.length > 1 || filters.module" v-model="filters.module" aria-label="单据来源"
          class="h-8 rounded-lg border border-slate-200 bg-white px-2 text-slate-700">
          <option value="">全部来源</option>
          <option v-for="key in modules" :key="key" :value="key">{{ sources[key].label }}</option>
          <option v-if="filters.module && !modules.includes(filters.module)" :value="filters.module">{{ sources[filters.module].label }}</option>
        </select>
      </div>
      <div class="ml-auto flex flex-wrap items-center gap-2">
        <template v-if="canWrite">
          <span v-if="checked.size" class="text-emerald-800">已选 {{ checked.size }} 条</span>
          <button type="button" class="remove-button" :disabled="!checked.size || loading || removing || invalidRange"
            aria-haspopup="dialog" @click="askRemoval(false, $event)"><Trash2 class="size-3.5" aria-hidden="true" />选择删除</button>
          <button type="button" class="remove-button" :disabled="!filtered.length || loading || removing || invalidRange"
            title="删除当前筛选结果的全部页" aria-haspopup="dialog" @click="askRemoval(true, $event)">一键删除</button>
        </template>
        <button ref="refreshButton" type="button" class="inline-flex h-8 items-center gap-1.5 rounded-lg bg-emerald-700 px-3 font-semibold text-white hover:bg-emerald-800" :disabled="loading" @click="refresh()">
          <RefreshCw class="size-3.5" :class="{ 'animate-spin': loading }" aria-hidden="true" />刷新
        </button>
      </div>
    </header>

    <form class="filters grid items-end gap-2.5 px-4 py-3" aria-label="筛选出货单" @submit.prevent>
      <label class="so-search">SO号
        <span class="relative block">
          <Search class="absolute top-2 left-2.5 size-4 text-slate-400" aria-hidden="true" />
          <input v-model="filters.so" type="search" placeholder="搜索 SO 号" class="pl-8!">
        </span>
      </label>
      <label>港口<select v-model="filters.port" aria-label="港口">
        <option value="">全部港口</option>
        <option value="盐田">盐田</option>
        <option value="蛇口">蛇口</option>
      </select></label>
      <label>收货地<select v-model="filters.destination" aria-label="收货地" @focus="sync">
        <option value="">全部收货地</option>
        <option v-for="name in destinations" :key="name" :value="name">{{ name }}</option>
      </select></label>
      <label>柜型<select v-model="filters.type">
        <option value="">全部柜型</option>
        <option v-for="type in types" :key="type" :value="type">{{ type }}</option>
        <option v-if="filters.type && !types.includes(filters.type)" :value="filters.type">{{ filters.type }}</option>
      </select></label>
      <label>状态<select v-model="filters.status" aria-label="状态">
        <option value="">全部状态</option>
        <option v-for="status in statuses" :key="status" :value="status">{{ statusLabel(status) }}</option>
        <option v-if="filters.status && !statuses.includes(filters.status)" :value="filters.status">{{ statusLabel(filters.status) }}</option>
      </select></label>
      <fieldset class="dates min-w-0">
        <legend>出货时间</legend>
        <div class="flex items-center gap-1.5">
          <input v-model="filters.from" type="date" aria-label="开始日期" :aria-invalid="invalidRange">
          <span>至</span>
          <input v-model="filters.to" type="date" aria-label="结束日期" :aria-invalid="invalidRange">
        </div>
      </fieldset>
      <label>CBM<input v-model="filters.cbm" type="number" min="0" step="0.001" placeholder="全部体积"></label>
      <button type="button" class="inline-flex h-8 items-center justify-center gap-1 rounded-lg border border-slate-200 bg-white font-semibold text-slate-700 hover:border-emerald-300 hover:text-emerald-800" @click="reset">
        <RotateCcw class="size-3.5" aria-hidden="true" />重置
      </button>
    </form>

    <p v-if="syncFailed" role="status" class="bg-amber-50 px-4 py-2 text-amber-900">自动更新暂时失败，当前显示上次结果，稍后将自动重试。</p>
    <div v-if="error" role="alert" class="border-t border-rose-100 bg-rose-50 p-5 text-rose-800">
      读取出货单失败，{{ error }} <button class="ml-2 font-semibold underline" @click="refresh()">重试</button>
    </div>
    <p v-else-if="loading" role="status" class="p-12 text-center">正在读取出货单…</p>
    <p v-else-if="invalidRange" role="alert" class="bg-amber-50 px-4 py-3 text-amber-900">开始日期不能晚于结束日期。</p>
    <template v-else>
      <div ref="grid" role="region" aria-label="出货单列表" tabindex="0" class="shipment-grid overflow-auto border-y border-slate-200 focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-emerald-600">
        <table class="w-full min-w-[1060px] table-fixed border-separate border-spacing-0 text-left tabular-nums">
          <colgroup>
            <col class="w-[13.75%]"><col class="w-[6.3%]"><col class="w-[7.6%]"><col class="w-[10.5%]"><col class="w-[10.5%]">
            <col class="w-[5.5%]"><col class="w-[7%]"><col class="w-[5.3%]"><col class="w-[6%]"><col><col class="w-[6.7%]"><col class="w-[130px]">
          </colgroup>
          <thead class="sticky top-0 z-20 whitespace-nowrap bg-emerald-50 text-[11.5px] text-emerald-950">
            <tr>
              <th scope="col" aria-label="SO号" class="so-heading">
                <div class="flex flex-wrap items-center gap-x-1.5 gap-y-1">
                  <input v-if="canWrite" type="checkbox" class="size-3.5 accent-emerald-700" aria-label="全选本页"
                    :checked="!!pageRows.length && checkedPageCount === pageRows.length" :disabled="!pageRows.length"
                    :indeterminate="checkedPageCount > 0 && checkedPageCount < pageRows.length"
                    @change="togglePage(($event.target as HTMLInputElement).checked)">
                  <span>SO号</span>
                  <select v-model="filters.category" aria-label="单据类型"
                    class="h-6 w-[92px] max-w-full rounded-md border border-emerald-200 bg-white px-1 text-[11px] font-medium text-emerald-900 hover:border-emerald-500">
                    <option value="">全部类型</option>
                    <option v-for="(label, key) in categories" :key="key" :value="key">{{ label }}</option>
                  </select>
                </div>
              </th>
              <th scope="col">柜型</th><th scope="col">出货时间</th>
              <th scope="col">SI截止</th><th scope="col">截数期</th><th scope="col">港口</th><th scope="col">收货地</th>
              <th scope="col" class="text-center">PL项数</th><th scope="col" class="text-right">CBM</th>
              <th scope="col">特殊要求</th><th scope="col" class="text-center">状态</th><th scope="col" class="text-center">操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in pageRows" :key="rowKey(row)" class="bg-white even:bg-slate-50/60 hover:bg-emerald-50/80 focus-within:bg-emerald-50">
              <td>
                <div class="flex items-start gap-1.5">
                <input v-if="canWrite" v-model="checked" type="checkbox" :value="versionKey(row)"
                  :aria-label="'选择' + sourceOf(row).label + ' ' + (row.soNo || row.contractNo || '未填 SO') + ' ' + displayDate(row.createdAt)"
                  class="mt-0.5 size-3.5 shrink-0 accent-emerald-700">
                <button class="group flex min-w-0 max-w-full flex-wrap items-center gap-x-1.5 gap-y-0.5 text-left font-semibold text-teal-800"
                  aria-haspopup="dialog" @click="open(row, 'details', $event)">
                  <span class="max-w-full group-hover:underline">{{ row.soNumbers[0] || '未填 SO' }}</span>
                  <span v-if="row.soNumbers.length > 1"
                    class="whitespace-nowrap rounded-md bg-teal-50 px-1.5 text-[11px] font-medium text-teal-800 group-hover:bg-teal-100"
                    :title="'查看全部 ' + row.soNumbers.length + ' 个 SO 号'">共 {{ row.soNumbers.length }} 个</span>
                </button>
                </div>
                <div v-if="!row.soNo && row.contractNo" class="mt-0.5 text-[11px] text-slate-600">合同号 {{ row.contractNo }}</div>
                <div class="mt-0.5 flex flex-wrap gap-x-1.5 text-[11px] text-slate-500">
                  <span>{{ sourceOf(row).label }}</span>
                  <time v-if="row.createdAt" :datetime="row.createdAt" :title="'建单时间 ' + displayDate(row.createdAt)">
                    建单 {{ displayDate(row.createdAt) }}
                  </time>
                </div>
              </td>
              <td>{{ row.containerType || '—' }}</td>
              <td>{{ displayDate(row.shipDate) }}</td>
              <td>{{ displayDate(row.siDeadline) }}</td>
              <td>{{ displayDate(row.cutoff) }}</td>
              <td>{{ row.port || '—' }}</td>
              <td>{{ row.destination || '—' }}</td>
              <td class="text-center"><span class="inline-block min-w-6 rounded-md bg-teal-50 px-1.5 py-0.5 font-semibold text-teal-800">{{ row.plCount }}</span></td>
              <td class="text-right font-semibold text-emerald-800">{{ volume(row.cbm) }}</td>
              <td><span class="block truncate" :title="row.special">{{ row.special || '—' }}</span></td>
              <td class="text-center"><span class="inline-block max-w-full rounded-xl px-1.5 py-1 text-[11px] font-medium"
                :title="row.confirmedAt ? row.confirmedBy + ' 于 ' + displayDate(row.confirmedAt) + ' 确认出货' : undefined" :class="{
                'bg-amber-50 text-amber-800': row.status === 'review',
                'bg-emerald-100 text-emerald-900': row.status === 'shipped',
                'bg-rose-50 text-rose-700': row.status === 'cancelled',
                'bg-slate-100 text-slate-700': !['review', 'shipped', 'cancelled'].includes(row.status),
              }">{{ statusLabel(row.status) }}</span></td>
              <td class="actions">
                <div class="grid grid-cols-[repeat(3,max-content)] items-center justify-center gap-0.5 whitespace-nowrap font-medium text-teal-800">
                  <button @click="open(row, 'details', $event)">查看</button>
                  <button @click="open(row, 'volume', $event)">体积</button>
                  <button :disabled="downloading" :title="'打开预览 · ' + sourceOf(row).label" @click="viewSheet(row)">{{ sourceOf(row).action }}</button>
                  <button v-if="canWrite && row.status !== 'shipped' && row.status !== 'cancelled'"
                    type="button" aria-haspopup="dialog" class="confirm-shipment bg-emerald-50 font-semibold text-emerald-800"
                    @click="open(row, 'confirm', $event)">确认出货</button>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <div v-if="!filtered.length" class="flex flex-col items-center gap-2 py-14">
        <Inbox class="size-7 text-emerald-600" aria-hidden="true" />
        <p>{{ rows.length ? '没有符合筛选条件的出货单' : '华兴暂无已收录的出货单' }}</p>
        <button v-if="rows.length" class="font-semibold text-emerald-700 underline" @click="reset">清空筛选</button>
      </div>
      <footer v-else class="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5 text-slate-600">
        <label>每页
          <select v-model="pageSize" aria-label="每页条数" class="mx-1 h-7 rounded-md border border-slate-200 px-1.5">
            <option v-for="size in [20, 50, 100]" :key="size" :value="size">{{ size }}</option>
          </select>条
        </label>
        <div class="flex items-center gap-3 tabular-nums">
          <button aria-label="上一页" class="rounded-md border border-slate-200 p-1.5 hover:bg-emerald-50" :disabled="page <= 1" @click="page--"><ChevronLeft class="size-4" /></button>
          第 {{ page }} / {{ pages }} 页
          <button aria-label="下一页" class="rounded-md border border-slate-200 p-1.5 hover:bg-emerald-50" :disabled="page >= pages" @click="page++"><ChevronRight class="size-4" /></button>
        </div>
      </footer>
    </template>


    <Dialog :open="!!removal" @update:open="value => { if (!value && !removing) removal = undefined }">
      <DialogContent v-if="removal" :show-close-button="!removing" class="max-w-md gap-4 bg-white p-5 text-sm" @close-auto-focus="restoreFocus">
        <DialogTitle>从出货单管理删除 {{ removal.records.length }} 条记录？</DialogTitle>
        <DialogDescription class="space-y-2 leading-6 text-slate-700">
          <span class="block font-semibold">{{ removal.all ? '范围为当前筛选结果的全部页' : '仅删除已勾选的记录' }}，共 {{ removal.records.length }} 条。</span>
          <span class="block">这些记录将从华兴的管理列表移除，刷新后不会重新收录。原文档、Excel 和出货确认均保留。</span>
        </DialogDescription>
        <ul class="max-h-[30vh] divide-y divide-slate-100 overflow-auto rounded-lg bg-slate-50 px-3 text-xs">
          <li v-for="row in removal.records.slice(0, 10)" :key="rowKey(row)" class="flex flex-wrap justify-between gap-1 py-2">
            <span class="break-all">{{ sourceOf(row).label }} · {{ row.soNo || (row.contractNo ? '合同号 ' + row.contractNo : '未填 SO') }}</span>
            <span class="text-slate-600">{{ displayDate(row.createdAt) }}</span>
          </li>
          <li v-if="removal.records.length > 10" class="py-2">另有 {{ removal.records.length - 10 }} 条</li>
        </ul>
        <p v-if="removalStale || removalError" role="alert" class="text-rose-800">{{ removalStale ? '单据已变化，请关闭后重新选择。' : removalError }}</p>
        <div class="flex justify-end gap-2">
          <button type="button" class="h-9 rounded-lg border border-slate-200 px-4 hover:bg-slate-50" :disabled="removing" @click="removal = undefined">取消</button>
          <button type="button" class="h-9 rounded-lg bg-rose-700 px-4 font-semibold text-white hover:bg-rose-800 disabled:opacity-50"
            :disabled="removing || removalStale || !canWrite" @click="submitRemoval">{{ removing ? '删除中…' : '确认删除' }}</button>
        </div>
      </DialogContent>
    </Dialog>

    <Dialog :open="!!selection" @update:open="value => { if (!value && !confirming) selection = undefined }">
      <DialogContent v-if="selection" :show-close-button="!confirming" class="shipment-panel max-w-3xl gap-4 overflow-y-auto bg-white p-5 text-sm" @close-auto-focus="restoreFocus">
        <DialogTitle class="pr-8">{{ selection.mode === 'confirm' ? '确认出货' : selection.mode === 'volume' ? '体积明细' : '出货单详情' }}</DialogTitle>
        <DialogDescription class="flex flex-wrap items-center gap-x-5 gap-y-1 break-all text-xs text-slate-600">
          <span v-if="selection.row.soNumbers.length > 1" class="font-semibold text-emerald-900">共 {{ selection.row.soNumbers.length }} 个 SO 号</span>
          <span v-else class="font-semibold text-emerald-900">SO号 {{ selection.row.soNo || '未填 SO' }}</span>
          <span>{{ sourceOf(selection.row).label }}</span>
          <span>合同号 {{ selection.row.contractNo || '—' }}</span>
          <span>建单时间 {{ displayDate(selection.row.createdAt) }}</span>
        </DialogDescription>
        <ul v-if="selection.row.soNumbers.length > 1" aria-label="全部 SO 号" class="flex max-h-[25dvh] shrink-0 flex-wrap gap-1.5 overflow-y-auto text-xs">
          <li v-for="(so, index) in selection.row.soNumbers" :key="index"
            class="max-w-full rounded-md bg-teal-50 px-2 py-1 font-medium text-teal-900 [overflow-wrap:anywhere]">{{ so }}</li>
        </ul>

        <div class="min-h-0 space-y-4 overflow-auto text-xs">
          <dl v-if="selection.mode !== 'volume'" class="grid grid-cols-2 gap-3 rounded-lg bg-slate-50 p-3 sm:grid-cols-3">
            <div><dt>柜型</dt><dd>{{ selection.row.containerType || '—' }}</dd></div>
            <div><dt>港口</dt><dd>{{ selection.row.port || '—' }}</dd></div>
            <div><dt>收货地</dt><dd>{{ selection.row.destination || '—' }}</dd></div>
            <div><dt>出货时间</dt><dd>{{ displayDate(selection.row.shipDate) }}</dd></div>
            <div><dt>SI截止</dt><dd>{{ displayDate(selection.row.siDeadline) }}</dd></div>
            <div><dt>截数期</dt><dd>{{ displayDate(selection.row.cutoff) }}</dd></div>
            <div><dt>状态</dt><dd>{{ statusLabel(selection.row.status) }}</dd></div>
            <div class="col-span-2"><dt>特殊要求</dt><dd class="whitespace-pre-wrap">{{ selection.row.special || '—' }}</dd></div>
            <template v-if="selection.row.confirmedAt">
              <div><dt>确认人</dt><dd>{{ selection.row.confirmedBy }}</dd></div>
              <div class="col-span-2"><dt>确认时间（北京时间）</dt><dd>{{ displayDate(selection.row.confirmedAt) }}</dd></div>
            </template>
          </dl>
          <div class="flex items-center justify-between rounded-lg bg-emerald-50 px-3 py-2.5 text-emerald-950">
            <strong>PL 明细 · {{ selection.row.plCount }} 项</strong>
            <span>总体积 <b class="ml-1 text-base tabular-nums">{{ volume(selection.row.cbm) }}</b> CBM</span>
          </div>
          <p v-if="linesBusy" role="status">正在读取明细…</p>
          <p v-else-if="linesError" role="alert" class="text-rose-800">{{ linesError }} <button class="underline" @click="loadLines">重试</button></p>
          <p v-else-if="!lines.length">没有 PL 明细</p>
          <div v-else class="overflow-x-auto">
            <table class="w-full text-left tabular-nums [&_td.text-right]:whitespace-nowrap">
              <thead class="bg-slate-50 whitespace-nowrap text-slate-600">
                <tr><th>合同号</th><th>备案货号</th><th v-if="selection.mode !== 'volume'">产品名称</th><th v-if="selection.mode !== 'volume'">所属工厂</th><th v-if="selection.mode !== 'volume'" class="text-right">数量</th><th class="text-right">箱数</th><th class="text-right">CBM</th></tr>
              </thead>
              <tbody>
                <tr v-for="(line, index) in lines" :key="index">
                  <td>{{ line.contract || '—' }}</td><td>{{ line.filingCode || '—' }}</td>
                  <td v-if="selection.mode !== 'volume'">{{ line.description || '—' }}</td>
                  <td v-if="selection.mode !== 'volume'">
                    <details v-if="line.factorySnapshot" class="min-w-24">
                      <summary class="cursor-pointer text-emerald-800">{{ line.factorySnapshot.chinese }}</summary>
                      <p class="mt-1">{{ line.factorySnapshot.english }}</p>
                      <p v-if="line.factorySnapshot.titles.length">抬头 {{ line.factorySnapshot.titles.join('、') }}</p>
                      <p v-if="line.factorySnapshot.aliases.length">别名 {{ line.factorySnapshot.aliases.join('、') }}</p>
                      <p v-if="line.factorySnapshot.carriers.length">当时可选运输公司 {{ line.factorySnapshot.carriers.join('、') }}</p>
                      <p v-for="(link, i) in line.factorySnapshot.customers" :key="i">{{ [link.customer, link.tradingHouse, link.brand, link.country].filter(Boolean).join(' · ') }}</p>
                    </details>
                    <span v-else>—</span>
                  </td>
                  <td v-if="selection.mode !== 'volume'" class="text-right">{{ line.quantity ?? '—' }}</td>
                  <td class="text-right">{{ line.cartons ?? '—' }}</td><td class="text-right font-semibold text-emerald-800">{{ volume(line.cbm) }}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>
        <footer v-if="selection.mode === 'confirm'" class="shrink-0 space-y-3 border-t border-slate-200 pt-3 text-xs">
          <p v-if="confirmBlocker || confirmError" role="alert" class="text-rose-800">{{ confirmBlocker || confirmError }}</p>
          <div class="flex flex-wrap items-center justify-between gap-3">
            <p class="leading-5 text-slate-600">
              <strong class="block text-slate-900">请核实本单货物已实际发出。</strong>
              只标记当前单据，不改变其他单据、工厂排期或库存。
            </p>
            <div class="ml-auto flex gap-2">
              <button type="button" class="h-9 rounded-lg border border-slate-200 px-4 hover:bg-slate-50"
                :disabled="confirming" @click="selection = undefined">{{ confirmBlocker ? '关闭' : '取消' }}</button>
              <button type="button" class="h-9 rounded-lg bg-emerald-700 px-4 font-semibold text-white hover:bg-emerald-800"
                :disabled="!!confirmBlocker || confirming || linesBusy || !!linesError" @click="submitConfirmation">
                {{ confirming ? '确认中…' : '确认出货' }}
              </button>
            </div>
          </div>
        </footer>
      </DialogContent>
    </Dialog>

    <ShippingWorkbookPreviewModal
      v-if="preview" :filename="preview.filename" :sheets="preview.sheets" :loading="preview.loading"
      :preview-error="preview.error" can-download :download-busy="downloading" :status-message="downloadError"
      :download-receipt="receipt" :browser-download-href="shippingHistoryDownloadUrl(sourceOf(preview.record).kind, factoryId, preview.record.id)"
      @close="closePreview" @download="download(preview.record)"
    />
  </section>
</template>

<style scoped>
.shipment-panel { container-type: inline-size; }
.shipment-panel button:enabled, select { cursor: pointer; }
.shipment-panel button:disabled { cursor: not-allowed; opacity: .45; }
.remove-button {
  display: inline-flex; align-items: center; gap: 5px; height: 32px; padding: 0 10px;
  border: 1px solid #fecdd3; border-radius: 8px; color: #be123c; font-weight: 600;
}
.remove-button:enabled:hover { background: #fff1f2; }
.shipment-panel :is(button, input, select):focus-visible { outline: 2px solid #0d9488; outline-offset: 1px; }
.filters { grid-template-columns: 1.65fr 1fr 1.15fr 1fr 1fr minmax(292px, 2.4fr) 1fr 70px; }
.filters label, .filters fieldset { min-width: 0; font-size: 11.5px; color: #475569; font-weight: 500; }
.filters :is(input, select) {
  display: block; width: 100%; min-width: 0; height: 32px; margin-top: 5px; padding: 0 8px; border: 1px solid #dce5ea;
  border-radius: 7px; background: white; color: #0f172a; font-size: 12px; font-weight: 400;
}
.filters :is(input, select):focus { border-color: #0d9488; }
.filters input::placeholder { color: #64748b; }
.filters input[type="date"] { padding: 0 5px; }
.shipment-grid { max-height: max(320px, calc(100dvh - 290px)); }
th, td { padding: 9px 8px; border-bottom: 1px solid #edf2f4; overflow-wrap: anywhere; }
.so-heading { padding-block: 5px; }
tbody tr:last-child td { border-bottom: 0; }
.actions { padding: 6px 4px; }
.actions button { border-radius: 5px; padding: 6px 4px; }
.actions button:hover { background-color: #d1fae5; }
.actions .confirm-shipment { grid-column: 1 / -1; border: 1px solid #a7f3d0; padding: 4px 6px; }
dt { margin-bottom: 4px; color: #64748b; }
dd { color: #0f172a; font-weight: 500; overflow-wrap: anywhere; }
@container (max-width: 1130px) {
  .filters { grid-template-columns: repeat(6, minmax(0, 1fr)); }
  .so-search { grid-column: span 2; }
  .dates { grid-column: span 4; }
  .shipment-grid { max-height: max(310px, calc(100dvh - 368px)); }
  .shipment-grid :is(th, td) { padding-inline: 5px; }
  .shipment-grid table { font-size: 11.5px; }
}
@container (min-width: 880px) and (max-width: 1059px) {
  .shipment-grid table { min-width: 860px; }
  .shipment-grid :is(th, td) { padding-inline: 4px; }
  .shipment-grid col:first-child { width: 15%; }
  .shipment-grid col:nth-child(3) { width: 8.8%; }
  .shipment-grid col:is(:nth-child(4), :nth-child(5)) { width: 9.5%; }
  .shipment-grid col:nth-child(9) { width: 7%; }
  .shipment-grid col:nth-child(11) { width: 7.6%; }
  .shipment-grid col:last-child { width: 108px; }
  .actions button { padding: 4px 2px; }
  .actions .confirm-shipment { padding-inline: 3px; }
}
@container (max-width: 740px) {
  .filters { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .dates { grid-column: span 2; }
}
@container (max-width: 480px) {
  th, td { padding-inline: 4px; }
}
@media (min-width: 768px) and (max-width: 1023px) {
  .shipment-grid { max-height: max(310px, calc(100dvh - 500px)); }
}
@container (min-width: 600px) {
  .shipment-grid :is(th, td):first-child { position: sticky; left: 0; background-color: #fff; box-shadow: 1px 0 #edf2f4; }
  .shipment-grid th:first-child { background-color: #ecfdf5; }
  .shipment-grid tr:hover td:first-child { background-color: #ecfdf5; }
}
@container (min-width: 800px) {
  .shipment-grid :is(th, td):last-child { position: sticky; right: 0; background-color: #fff; box-shadow: -1px 0 #edf2f4; }
  .shipment-grid th:last-child { background-color: #ecfdf5; }
  .shipment-grid tr:hover td:last-child { background-color: #ecfdf5; }
}
</style>
