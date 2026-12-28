<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { isAxiosError } from 'axios'
import {
  CalendarClock,
  ChevronLeft,
  ChevronRight,
  FileSpreadsheet,
  RefreshCw,
  Search,
  Truck,
  X,
} from '@lucide/vue'
import StatusPill from '@/components/common/StatusPill.vue'
import { getAuthenticationGeneration } from '@/lib/authenticationGeneration'
import { getApiErrorMessage } from '@/lib/http'
import { importFactorySchedule, importFactoryScheduleFile, listScheduleRows, type ScheduleFileImportResult, type ShippingScheduleRow } from '@/api/shippingMail'
import ShippingScheduleImport from './ShippingScheduleImport.vue'
import type { ShippingFactoryProfile, ShippingOrder, ShippingOrderStatus } from './contracts'
import { shippingOrderStatusMeta } from './contracts'
import { expandMappingRows, loadGeneratedMappingRows, loadMappingRegistrations, saveImportedMappings } from './shippingCodeMappings'
import { useShippingAccess } from './useShippingAccess'

const props = defineProps<{ profile: ShippingFactoryProfile; initialTaskIds?: string[]; mappingUserId?: string }>()
const { canWrite, canWriteAt } = useShippingAccess(() => props.profile.factoryId)
const emit = defineEmits<{ 'view-links': [target: { kind: 'schedule'; id: string }]; notify: [message: string]; 'open-so-sheet': []; 'open-truck-sheet': []; 'open-supplement': [] }>()

const DEFAULT_PAGE_SIZE = 50

const actionCards = [
  { id: 'so-export', title: '柜货单', hint: '按 SO 汇总出货明细', icon: FileSpreadsheet },
  { id: 'vehicle-export', title: '车单/散货单', hint: '按车汇总交仓出货明细', icon: Truck },
  { id: 'si-supplement', title: '补料', hint: 'SI 截止前补料与配补料提醒', icon: CalendarClock },
]

interface OrderFilters {
  keyword: string
  customer: string
  port: string
  containerType: string
  status: '' | ShippingOrderStatus
  from: string
  to: string
}

function emptyFilters(): OrderFilters {
  return { keyword: '', customer: '', port: '', containerType: '', status: '', from: '', to: '' }
}

const filters = reactive<OrderFilters>(emptyFilters())
const pageSize = ref(DEFAULT_PAGE_SIZE)
const isHuakangA = computed(() => props.profile.factoryId === 'huakang-a')
const isHuaxing = computed(() => props.profile.factoryId === 'huaxing')
const showOrderMetadata = computed(() => !isHuakangA.value && !isHuaxing.value)
const orderKeyword = computed(() => filters.keyword.trim().toLowerCase())
const searchingAllSchedules = computed(() => Boolean(orderKeyword.value || filters.customer))

const page = ref(1)
const detail = ref<ShippingOrder | null>(null)
const refreshNote = ref('')
const closeButton = ref<HTMLButtonElement | null>(null)

const scheduleRows = ref<ShippingScheduleRow[]>([])
const customerOptions = computed(() => {
  const names = scheduleRows.value.map(row => row.customer?.trim()).filter(name => name && name !== '—' && name !== '-')
  return [...new Set(names)].sort((a, b) => a.localeCompare(b, 'zh-CN'))
})
const fileImportTaskIds = ref<Set<string> | null>(props.initialTaskIds?.length ? new Set(props.initialTaskIds) : null)
const scheduleTaskCount = ref(0)
const scheduleLoading = ref(false)
const scheduleError = ref('')
const scheduleKeyword = ref('')
let scheduleRequest = 0
let workspaceActive = true

function scheduleOrderStatus(value: string): ShippingOrderStatus {
  return (value in shippingOrderStatusMeta ? value : '已创建') as ShippingOrderStatus
}

const shownScheduleRows = computed(() => {
  const taskIds = fileImportTaskIds.value
  return taskIds && !searchingAllSchedules.value
    ? scheduleRows.value.filter(row => taskIds.has(row.task_id) || (!!row.mail_task_id && taskIds.has(row.mail_task_id)))
    : scheduleRows.value
})

const nameLanguage = ref<'zh' | 'en'>('zh')
const hasBilingualNames = computed(() => isHuakangA.value && shownScheduleRows.value.some(
  row => row.product_name_en && row.product_name_en !== row.product_name,
))

function displayProductName(order: ShippingOrder) {
  const product = order.products[0]
  if (hasBilingualNames.value && nameLanguage.value === 'en' && product?.nameEn) return product.nameEn
  return product?.name || '—'
}

const orderSource = computed<ShippingOrder[]>(() => shownScheduleRows.value.map((row, index) => ({
  taskId: row.task_id,
  id: row.so_number || `schedule-${index + 1}`,
  containerNo: '',
  so: row.so_number || '',
  customer: row.customer || '',
  containerType: row.container_type || '散货',
  departureDate: row.planned_ship_date || '',
  siDeadline: row.si_deadline || '',
  cutoff: row.cutoff_date || '',
  port: row.port || '',
  destination: row.destination_country || '',
  plCount: 1,
  cbm: Number(row.cbm) || 0,
  special: row.customer_po || '',
  status: scheduleOrderStatus(row.status),
  contractNo: row.contract_no || '',
  filingNo: row.product_code || '',
  orderDate: row.order_date || '',
  inspectionDate: row.inspection_date || '',
  requestedShipDate: row.requested_ship_date || '',
  salesOrderNo: row.sales_order_no || row.so_number || '',
  packing: row.packing,
  cartons: row.cartons,
  quantity: row.quantity,
  standard: row.standard || row.destination_country || '',
  remark: row.remark || '',
  poNo: displayIdentifier(row.customer_po),
  products: [{ code: row.product_code || '', name: row.product_name || '', nameEn: row.product_name_en }],
})))

/** 一个备案货号对应多个合同号时，接口已拆行；这里标记出来便于人工核对。 */
const multiContractCodes = computed(() => {
  const contracts = new Map<string, Set<string>>()
  for (const row of scheduleRows.value) {
    const code = row.product_code || '—'
    const set = contracts.get(code) ?? new Set<string>()
    set.add(row.contract_no || '—')
    contracts.set(code, set)
  }
  return new Set([...contracts.entries()].filter(([, set]) => set.size > 1).map(([code]) => code))
})

const visibleScheduleRows = computed(() => {
  const keyword = scheduleKeyword.value.trim().toLowerCase()
  if (!keyword) return scheduleRows.value
  return scheduleRows.value.filter((row) =>
    row.contract_no.toLowerCase().includes(keyword)
    || row.product_code.toLowerCase().includes(keyword)
    || row.product_name.toLowerCase().includes(keyword)
    || row.product_name_en?.toLowerCase().includes(keyword),
  )
})

async function loadScheduleRows() {
  const request = ++scheduleRequest
  scheduleLoading.value = true
  scheduleError.value = ''
  try {
    const result = await listScheduleRows(props.profile.factoryId)
    if (request !== scheduleRequest) return false
    scheduleRows.value = isHuakangA.value
      ? result.rows.filter(row => !['', '/', '／', '-', '—', '未填合同号'].includes((row.contract_no || '').trim()))
      : result.rows
    if (filters.customer && !customerOptions.value.includes(filters.customer)) filters.customer = ''
    scheduleTaskCount.value = result.tasks
    return true
  } catch (error) {
    if (request === scheduleRequest) scheduleError.value = getApiErrorMessage(error)
    return false
  } finally {
    if (request === scheduleRequest) scheduleLoading.value = false
  }
}

function formatNumber(value: number | null | undefined, digits = 0) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return '—'
  return digits ? Number(value).toFixed(digits) : String(Math.round(Number(value)))
}

const scheduleStatusLabels: Record<string, string> = {
  waiting: '待通知', review: '待复核', shipment: '待出货', completed: '已完成', cancelled: '已取消',
}

function scheduleStatusLabel(status: string) {
  return scheduleStatusLabels[status] ?? status
}

const selectedYear = ref('all')
const scheduleYears = computed(() => [...new Set(orderSource.value.map((order) => String(order.requestedShipDate || '').slice(0, 4)).filter(Boolean))].sort().reverse())
const ports = computed(() => [...new Set(orderSource.value.map((order) => order.port))])
const containerTypes = computed(() => [...new Set(orderSource.value.map((order) => order.containerType))])
const statuses = computed(() => Object.keys(shippingOrderStatusMeta) as ShippingOrderStatus[])

/** 所有条件都是即时筛选：下拉、日期、关键字变化后立即重新过滤。 */
const filteredOrders = computed(() => {
  const keyword = orderKeyword.value
  return orderSource.value
    .filter((order) => {
      if (filters.customer && order.customer.trim() !== filters.customer) return false
      if (keyword) {
        const matched = order.products.some((product) =>
          product.code.toLowerCase().includes(keyword) || product.name.toLowerCase().includes(keyword)
          || product.nameEn?.toLowerCase().includes(keyword),
        ) || [order.contractNo, order.filingNo, order.so, order.salesOrderNo, order.poNo, order.special, order.customer].some((value) =>
          String(value || '').toLowerCase().includes(keyword),
        )
        if (!matched) return false
      }
      if (selectedYear.value !== 'all' && String(order.requestedShipDate || '').slice(0, 4) !== selectedYear.value) return false
      if (filters.port && order.port !== filters.port) return false
      if (filters.containerType && order.containerType !== filters.containerType) return false
      if (filters.status && order.status !== filters.status) return false
      if (filters.from && (!order.departureDate || order.departureDate < filters.from)) return false
      if (filters.to && (!order.departureDate || order.departureDate > filters.to)) return false
      return true
    })
    .sort((a, b) => {
      const today = new Date()
      today.setHours(0, 0, 0, 0)
      const distance = (value?: string) => {
        if (!value) return Number.POSITIVE_INFINITY
        const day = new Date(`${value.slice(0, 10)}T00:00:00`)
        return Number.isNaN(day.getTime()) ? Number.POSITIVE_INFINITY : Math.abs(day.getTime() - today.getTime())
      }
      const left = distance(a.requestedShipDate)
      const right = distance(b.requestedShipDate)
      if (left !== right) return left - right
      return (a.requestedShipDate || '').localeCompare(b.requestedShipDate || '')
    })
})

const total = computed(() => filteredOrders.value.length)
const pageCount = computed(() => Math.max(1, Math.ceil(total.value / pageSize.value)))
const pagedOrders = computed(() => filteredOrders.value.slice((page.value - 1) * pageSize.value, page.value * pageSize.value))

watch(filteredOrders, () => {
  page.value = 1
})

watch(pageCount, (count) => {
  if (page.value > count) page.value = count
})

watch(pageSize, () => { page.value = 1 })

// A refresh notice includes the count before the user changed the filters.
watch([orderKeyword, () => filters.customer], () => {
  if (isHuakangA.value) refreshNote.value = ''
}, { flush: 'sync' })

function clearFilters() {
  Object.assign(filters, emptyFilters())
  selectedYear.value = 'all'
  fileImportTaskIds.value = null
  refreshNote.value = ''
  page.value = 1
}

function showAllSchedules() {
  fileImportTaskIds.value = null
  page.value = 1
}

function focusSchedules(ids: string[]) {
  clearFilters()
  fileImportTaskIds.value = new Set(ids)
  void loadScheduleRows()
}

defineExpose({ focusSchedules })

const refreshing = ref(false)

async function refresh() {
  if (refreshing.value) return
  refreshing.value = true
  page.value = 1
  try {
    if (await loadScheduleRows()) refreshNote.value = `已刷新 · 共 ${total.value} 条`
  } finally {
    refreshing.value = false
  }
}

const importing = ref(false)
const importFileError = ref('')
const importFileWarnings = ref<string[]>([])
const scheduleFileInput = ref<HTMLInputElement | null>(null)
const scheduleFileButton = ref<HTMLButtonElement>()
const scheduleImport = ref<InstanceType<typeof ShippingScheduleImport>>()
const encryptedScheduleFile = ref<File | null>(null)
const schedulePassword = ref('')
const schedulePasswordInput = ref<HTMLInputElement | null>(null)

function cancelSchedulePassword() {
  encryptedScheduleFile.value = null
  schedulePassword.value = ''
  importFileError.value = ''
}

async function importSchedule(history = false) {
  if (!canWrite.value) return
  importing.value = true
  try {
    const result = await importFactorySchedule(props.profile.factoryId, history)
    if (!workspaceActive) return
    fileImportTaskIds.value = null
    page.value = 1
    await loadScheduleRows()
    if (!workspaceActive) return
    const label = history ? '厂区总排期旧单' : '厂区总排期'
    refreshNote.value = `${label}已导入 · 新增 ${result.created} / 更新 ${result.updated}`
    if (result.matched) refreshNote.value += ` · 自动关联 ${result.matched} 封邮件`
    emit('notify', `${label}导入完成：新增 ${result.created} 条、更新 ${result.updated} 条排期。`)
  } catch (error) {
    if (workspaceActive) emit('notify', `厂区总排期导入失败：${getApiErrorMessage(error)}`)
  } finally {
    importing.value = false
  }
}

function previewScheduleFile(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!canWrite.value || !file || importing.value || !scheduleFileButton.value) return
  cancelSchedulePassword()
  scheduleImport.value?.previewWorkbook(file, scheduleFileButton.value)
}

async function retryScheduleFile() {
  const file = encryptedScheduleFile.value
  const password = schedulePassword.value
  if (!file || !password || importing.value) return
  schedulePassword.value = ''
  await uploadScheduleFile(file, password)
}

async function scheduleImported(result: ScheduleFileImportResult, sizeNote = '', sizeWarning = '') {
  cancelSchedulePassword()
  importFileWarnings.value = sizeWarning ? [sizeWarning] : []
  clearFilters()
  nameLanguage.value = 'zh'
  fileImportTaskIds.value = result.task_ids?.length ? new Set(result.task_ids) : null
  const undated = result.undated_rows ? ` · ${result.undated_rows} 行走货期待定` : ''
  refreshNote.value = `${result.filename} 已导入 · ${result.groups} 组 / ${result.rows} 行${undated}`
  if (result.sheet_count && result.sheet_count > 1) refreshNote.value += ` · ${result.sheet_count} 张工作表`
  if (result.changed_rows !== undefined) refreshNote.value += ' · 实际新增或修改 ' + result.changed_rows + ' 行'
  if (result.protected_rows) importFileWarnings.value.push(`已跳过 ${result.protected_rows} 行受保护的排期，已有邮件、单据或已流转的任务保持原样。`)
  if (result.matched) refreshNote.value += ` · 自动关联 ${result.matched} 封邮件`
  if (sizeNote) refreshNote.value += ` · ${sizeNote}`
  if (result.skipped_rows) {
    const locations = result.skipped_locations?.map(({ sheet, row }) => `${sheet}第 ${row} 行`).join('、')
    const remaining = result.skipped_rows - (result.skipped_locations?.length ?? 0)
    const required = isHuakangA.value ? '合同号和货号' : '货号、合同号或 SO'
    importFileWarnings.value.push(`${result.skipped_rows} 行未导入，请核对${required}。${locations || ''}${locations && remaining > 0 ? `等 ${result.skipped_rows} 行` : ''}`)
  }
  if (result.unrecognized_sheets?.length) {
    importFileWarnings.value.push(`未识别排期表头的工作表：${result.unrecognized_sheets.join('、')}`)
  }
  emit('notify', `排期表导入完成，新增 ${result.created} 组、更新 ${result.updated} 组。${sizeNote}`)
  await loadScheduleRows()
}

async function scheduleDeleted(count: number) {
  clearFilters()
  importFileWarnings.value = []
  importFileError.value = ''
  scheduleRows.value = []
  emit('notify', '已删除 ' + count + ' 条排期明细。')
  await loadScheduleRows()
}

async function uploadScheduleFile(file: File, password = '') {
  if (!canWrite.value || !workspaceActive || !props.mappingUserId || importing.value) return
  const factoryId = props.profile.factoryId
  const generation = getAuthenticationGeneration()
  const isCurrent = () => workspaceActive && factoryId === props.profile.factoryId && generation === getAuthenticationGeneration()
  importing.value = true
  importFileError.value = ''
  importFileWarnings.value = []
  refreshNote.value = ''
  try {
    const result = password
      ? await importFactoryScheduleFile(factoryId, file, password)
      : await importFactoryScheduleFile(factoryId, file)
    if (generation !== getAuthenticationGeneration() || !canWriteAt(factoryId)) return
    let sizeNote = ''
    let sizeWarning = ''
    const sizes = factoryId === 'huaxing' ? result.size_mappings?.filter(row => row.sizeSpecId) : undefined
    if (sizes?.length) {
      try {
        const sessionActive = () => generation === getAuthenticationGeneration() && canWriteAt(factoryId)
        const [registrations, generated] = await Promise.all([
          loadMappingRegistrations(factoryId, sessionActive), loadGeneratedMappingRows(factoryId),
        ])
        if (!registrations || !sessionActive()) return
        const incoming = expandMappingRows(sizes)
        const added = saveImportedMappings(factoryId, incoming, [...registrations, ...generated])
        sizeNote = `识别 ${incoming.length} 条尺码，货号映射新增 ${added} 条`
      } catch {
        sizeWarning = '尺码未保存，请检查本厂登记读取权限和浏览器存储空间，再从货号映射导入该文件。'
      }
    } else if (sizes) {
      sizeWarning = '「尺码」页没有有效明细，请核对货号、装箱数和外箱厘米长宽高。'
    }
    if (!isCurrent()) return
    cancelSchedulePassword()
    if (sizeWarning) importFileWarnings.value.push(sizeWarning)
    if (sizes && !result.groups) {
      refreshNote.value = sizeNote
      importFileWarnings.value.push('未识别到有效排单行，工厂排期单未更新。')
      if (sizeNote) emit('notify', sizeNote)
      return
    }
    await scheduleImported(result, sizeNote, sizeWarning)
  } catch (error) {
    if (!isCurrent()) return
    const code = isAxiosError<{ detail?: { code?: string } }>(error) ? error.response?.data?.detail?.code : undefined
    if (code === 'PASSWORD_REQUIRED' || code === 'INVALID_PASSWORD') {
      encryptedScheduleFile.value = file
      if (code === 'INVALID_PASSWORD') importFileError.value = getApiErrorMessage(error)
      void nextTick(() => schedulePasswordInput.value?.focus())
    } else {
      cancelSchedulePassword()
      importFileError.value = `排期表导入失败：${getApiErrorMessage(error)}`
    }
  } finally {
    importing.value = false
  }
}

function preview(title: string) {
  emit('notify', `界面预览：${title}尚未接入后端接口。`)
}

function openAction(action: { id: string; title: string }) {
  if (action.id === 'so-export') {
    emit('open-so-sheet')
    return
  }
  if (action.id === 'vehicle-export') {
    emit('open-truck-sheet')
    return
  }
  if (action.id === 'si-supplement') {
    emit('open-supplement')
    return
  }
  preview(action.title)
}

function openDetail(order: ShippingOrder) {
  detail.value = order
  void nextTick(() => closeButton.value?.focus())
}

function closeDetail() {
  detail.value = null
}

function onKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape' && detail.value) closeDetail()
}

onMounted(() => window.addEventListener('keydown', onKeydown))
onBeforeUnmount(() => {
  workspaceActive = false
  scheduleRequest++
  window.removeEventListener('keydown', onKeydown)
})
onMounted(() => { void loadScheduleRows() })

function shortDate(value: string) {
  return value ? value.slice(5).replace('-', '/') : ''
}

function displayIdentifier(value?: string) {
  const identifier = String(value || '')
  return isHuakangA.value ? identifier : identifier.replace(/\/10$/, '')
}

function fullDate(value: string) {
  return value ? value.slice(0, 10).replace(/-/g, '/') : ''
}

function shortDateTime(value: string) {
  return value ? value.slice(5, 16).replace('-', '/') : '—'
}

function statusTone(order: ShippingOrder) {
  return shippingOrderStatusMeta[order.status].tone
}
</script>

<template>
  <div class="space-y-4">
    <section aria-label="船务作业" class="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
      <button
        v-for="action in actionCards"
        :key="action.id"
        type="button"
        class="group flex min-w-0 items-center gap-2.5 rounded-lg border border-slate-200 bg-white px-3 py-2 text-left transition hover:border-teal-200 hover:bg-slate-50/70 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-500"
        :aria-label="action.title"
        @click="openAction(action)"
      >
        <span class="flex size-7 shrink-0 items-center justify-center rounded-md bg-slate-100 text-slate-600 transition group-hover:bg-teal-100/70 group-hover:text-teal-800" aria-hidden="true">
          <component :is="action.icon" class="size-3.5" />
        </span>
        <span class="min-w-0">
          <span class="block truncate text-[13px] font-bold text-slate-900">{{ action.title }}</span>
          <span class="block truncate text-[11px] text-slate-500">{{ action.hint }}</span>
        </span>
      </button>
    </section>

    <section class="enterprise-panel rounded-xl" aria-label="工厂货期排单">
      <header class="flex flex-wrap items-start justify-between gap-3 border-b border-slate-100 px-4 py-4 sm:px-5">
        <div class="min-w-0">
          <div class="flex flex-wrap items-center gap-x-2 gap-y-1">
            <h2 class="text-[17px] font-semibold tracking-[-0.02em] text-slate-950">工厂货期排单</h2>
            <p class="text-[11px] text-slate-500" role="status" aria-live="polite">
              共 <b class="tabular-nums text-slate-800">{{ total }}</b> 条
              <span v-if="refreshNote" class="ml-1 text-slate-400">{{ refreshNote }}</span>
            </p>
          </div>
          <p class="mt-1 text-[11px] text-slate-500">
            {{ isHuakangA ? '按货期距今天由近到远 · 装箱显示总箱数' : '按客要求走货期距今天由近到远 · 每页可选 50 / 100 / 200 条' }}
          </p>
        </div>
        <div class="flex min-w-0 flex-wrap items-center gap-2">
          <label class="relative w-full max-w-sm" :class="isHuakangA ? 'sm:w-48 lg:w-56' : 'sm:w-56 lg:w-64 2xl:w-72'">
            <span class="sr-only">搜索合同号或备案货号</span>
            <Search class="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-slate-400" aria-hidden="true" />
            <input
              v-model="filters.keyword"
              type="search"
              aria-label="搜索合同号或备案货号"
              placeholder="搜索合同号 / 备案货号"
              class="h-8 w-full rounded-lg border border-slate-200 bg-white pl-9 pr-3 text-[13px] text-slate-800 outline-none transition placeholder:text-slate-400 focus:border-teal-500 focus:ring-3 focus:ring-teal-500/15"
            >
          </label>
          <select
            v-if="isHuakangA"
            v-model="filters.customer"
            aria-label="客户筛选"
            :title="filters.customer || '全部客户'"
            class="h-8 w-full max-w-sm cursor-pointer rounded-lg border border-slate-200 bg-white px-2 text-[13px] text-slate-700 outline-none transition hover:border-teal-300 focus:border-teal-500 focus:ring-3 focus:ring-teal-500/15 sm:w-32"
          >
            <option value="">全部客户</option>
            <option v-for="customer in customerOptions" :key="customer" :value="customer">{{ customer }}</option>
          </select>
          <button
            v-if="canWrite"
            type="button"
            class="inline-flex h-8 items-center gap-1.5 rounded-lg border border-emerald-200 bg-emerald-50 px-2.5 text-[12px] font-semibold text-emerald-800 transition hover:bg-emerald-100 disabled:opacity-60"
            :disabled="importing"
            @click="importSchedule(false)"
          >
            <RefreshCw class="size-3.5" :class="importing ? 'animate-spin' : ''" aria-hidden="true" />{{ importing ? '导入中…' : '从厂区总排期导入' }}
          </button>
          <button
            v-if="canWrite"
            ref="scheduleFileButton"
            type="button"
            class="inline-flex h-8 items-center gap-1.5 rounded-lg border border-teal-200 bg-teal-50 px-2.5 text-[12px] font-semibold text-teal-800 transition hover:bg-teal-100 disabled:opacity-60"
            :title="mappingUserId ? '选文件后先核对工作表和字段，也可改用原模板' : '需当前厂区的船务读写权限'"
            :disabled="!mappingUserId || importing"
            @click="scheduleFileInput?.click()"
          >
            <FileSpreadsheet class="size-3.5" aria-hidden="true" />只读导入表格
          </button>
          <input v-if="canWrite" ref="scheduleFileInput" type="file" accept=".xlsx,.xlsm,.xls" class="hidden" aria-label="选择只读导入的排期表" :disabled="!mappingUserId || importing" @change="previewScheduleFile">
          <ShippingScheduleImport v-if="canWrite && mappingUserId" ref="scheduleImport" :key="JSON.stringify([mappingUserId, profile.factoryId])"
            :factory-id="profile.factoryId" :factory-label="profile.label" :user-id="mappingUserId" :disabled="importing"
            @imported="scheduleImported" @deleted="scheduleDeleted" @template-import="uploadScheduleFile" />
          <button
            v-if="canWrite"
            type="button"
            class="inline-flex h-8 items-center gap-1.5 rounded-lg border border-amber-200 bg-amber-50 px-2.5 text-[12px] font-semibold text-amber-800 transition hover:bg-amber-100 disabled:opacity-60"
            :disabled="importing"
            @click="importSchedule(true)"
          >
            <RefreshCw class="size-3.5" :class="importing ? 'animate-spin' : ''" aria-hidden="true" />拾取旧单
          </button>
          <button
            type="button"
            class="inline-flex h-8 items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2.5 text-[12px] font-semibold text-slate-600 transition hover:border-teal-200 hover:text-teal-800"
            :disabled="importing || refreshing || scheduleLoading"
            @click="refresh"
          >
            <RefreshCw class="size-3.5" :class="refreshing ? 'animate-spin' : ''" aria-hidden="true" />{{ refreshing ? '刷新中…' : '刷新' }}
          </button>
        </div>
      </header>

      <form v-if="canWrite && encryptedScheduleFile" class="flex flex-wrap items-end gap-2 border-b border-emerald-100 bg-emerald-50/60 px-4 py-3 sm:px-5" @submit.prevent="retryScheduleFile">
        <label class="grid gap-1 text-[12px] text-slate-700">
          排期表打开密码
          <input ref="schedulePasswordInput" v-model="schedulePassword" type="password" required maxlength="255" autocomplete="off" class="h-8 w-52 rounded-lg border border-emerald-200 bg-white px-2">
        </label>
        <button type="submit" class="h-8 rounded-lg bg-emerald-800 px-3 text-[12px] font-semibold text-white disabled:opacity-50" :disabled="!schedulePassword || importing">只读导入</button>
        <button type="button" class="h-8 rounded-lg border border-emerald-200 bg-white px-3 text-[12px] text-emerald-900" :disabled="importing" @click="cancelSchedulePassword">取消</button>
        <span class="max-w-full break-all text-[12px] text-slate-600">{{ encryptedScheduleFile.name }}</span>
      </form>

      <div v-if="fileImportTaskIds" class="flex flex-wrap items-center gap-x-3 gap-y-1 border-b border-slate-100 px-4 py-2 text-[12px] sm:px-5">
        <span class="text-slate-600">{{ searchingAllSchedules ? '正在搜索当前厂区的全部排期' : '正在查看本次导入涉及的排期组' }}</span>
        <button type="button" class="font-semibold text-teal-700 hover:underline" @click="showAllSchedules">查看全部排期</button>
      </div>

      <p v-if="importFileError || scheduleError" role="alert" class="px-4 py-2 text-[12px] text-rose-700 sm:px-5">
        {{ importFileError || `工厂排期读取失败：${scheduleError}` }}
      </p>
      <ul v-if="importFileWarnings.length" role="status" class="space-y-1 bg-amber-50 px-4 py-2 text-[12px] text-amber-900 sm:px-5">
        <li v-for="warning in importFileWarnings" :key="warning">{{ warning }}</li>
      </ul>

      <div class="overflow-x-auto">
        <table
          class="w-full border-collapse text-left text-[12px] leading-4"
          :class="isHuakangA ? 'min-w-[840px] table-fixed [overflow-wrap:anywhere]' : isHuaxing ? 'min-w-[880px]' : 'min-w-[1300px]'"
        >
          <colgroup v-if="hasBilingualNames">
            <col class="w-[12%]">
            <col class="w-[14%]">
            <col class="w-[12%]">
            <col class="w-[10%]">
            <col class="w-[20%]">
            <col class="w-[9%]">
            <col span="2" class="w-[7%]">
            <col>
          </colgroup>
          <colgroup v-else-if="isHuakangA">
            <col class="w-[13%]">
            <col class="w-[16%]">
            <col class="w-[20%]">
            <col class="w-[12%]">
            <col class="w-[11%]">
            <col class="w-[7%]">
            <col span="2" class="w-[6%]">
            <col>
          </colgroup>
          <thead class="whitespace-nowrap bg-slate-50 text-[11px] font-semibold text-slate-500">
            <tr>
              <template v-if="showOrderMetadata">
                <th scope="col" class="px-2 py-1.5">客出单日期</th>
                <th scope="col" class="px-2 py-1.5">ID</th>
              </template>
              <th scope="col" class="px-2 py-1.5">合同号</th>
              <th scope="col" class="px-2 py-1.5">备案号</th>
              <th v-if="showOrderMetadata" scope="col" class="px-2 py-1.5">销售订单号</th>
              <th scope="col" class="px-2 py-1.5">客户</th>
              <th scope="col" class="px-2 py-1.5" :title="isHuakangA ? '第三方客户 PO NO' : undefined">{{ isHuakangA ? '箱唛数' : '箱唛 / PO' }}</th>
              <th scope="col" class="px-2 py-1.5">
                <select
                  v-if="hasBilingualNames"
                  v-model="nameLanguage"
                  aria-label="产品名称语言"
                  class="h-6 rounded-md border border-teal-200 bg-white px-1 text-[11px] font-semibold text-teal-800 focus-visible:outline-2 focus-visible:outline-teal-600"
                >
                  <option value="zh">产品中文名称</option>
                  <option value="en">产品英文名称</option>
                </select>
                <template v-else>产品中文名称</template>
              </th>
              <th scope="col" class="px-2 py-1.5 text-right">数量</th>
              <th scope="col" class="px-2 py-1.5 text-right">装箱</th>
              <th v-if="!isHuakangA" scope="col" class="px-2 py-1.5">客要求走货期</th>
              <th v-if="showOrderMetadata" scope="col" class="px-2 py-1.5">验货日期</th>
              <th scope="col" class="px-2 py-1.5 text-right">CBM</th>
              <th scope="col" class="px-2 py-1.5">备注</th>
            </tr>
          </thead>
          <tbody class="divide-y divide-slate-100">
            <tr
              v-for="(order, index) in pagedOrders"
              :key="`${order.id}-${order.contractNo || ''}-${order.filingNo || ''}-${index}`"
              class="bg-white hover:bg-slate-50/60"
            >
              <template v-if="showOrderMetadata">
                <td class="px-2 py-1 tabular-nums text-slate-600">{{ order.orderDate ? fullDate(order.orderDate) : '—' }}</td>
                <td class="px-2 py-1 font-semibold tabular-nums text-slate-800">{{ order.id }}</td>
              </template>
              <td class="px-2 py-1">
                <button
                  type="button"
                  class="font-semibold tabular-nums text-teal-700 underline-offset-2 hover:underline"
                  :aria-label="`查看 SO ${order.so}`"
                  @click="openDetail(order)"
                >
                  {{ displayIdentifier(order.contractNo) || order.so }}
                </button>
              </td>
              <td class="px-2 py-1 tabular-nums text-slate-600">{{ order.products.map((product) => product.code).join(' / ') || '—' }}</td>
              <td v-if="showOrderMetadata" class="px-2 py-1 tabular-nums text-slate-700">{{ order.salesOrderNo || order.so || '—' }}</td>
              <td class="px-2 py-1 text-slate-700">{{ order.customer || '—' }}</td>
              <td class="px-2 py-1 tabular-nums text-slate-600">{{ order.poNo || '—' }}</td>
              <td
                class="px-2 py-1 text-slate-700"
                :class="hasBilingualNames ? 'whitespace-normal' : 'max-w-[160px] truncate'"
                :title="displayProductName(order)"
              >{{ displayProductName(order) }}</td>
              <td class="px-2 py-1 text-right tabular-nums text-slate-700">{{ order.quantity ?? '—' }}</td>
              <td class="px-2 py-1 text-right tabular-nums text-slate-700">{{ (isHuakangA ? order.cartons : order.packing) ?? '—' }}</td>
              <td v-if="!isHuakangA" class="px-2 py-1 tabular-nums text-slate-700">{{ order.requestedShipDate ? fullDate(order.requestedShipDate) : '待定' }}</td>
              <td v-if="showOrderMetadata" class="whitespace-pre-line px-2 py-1 tabular-nums text-slate-700">{{ order.inspectionDate?.match(/^\d{4}-\d{2}-\d{2}$/) ? fullDate(order.inspectionDate) : order.inspectionDate || '—' }}</td>
              <td class="px-2 py-1 text-right tabular-nums text-slate-800">{{ order.cbm.toFixed(2) }}</td>
              <td class="max-w-[190px] truncate px-2 py-1 text-slate-500" :title="order.remark">{{ order.remark || '—' }}</td>
            </tr>
          </tbody>
        </table>
      </div>

      <div v-if="!scheduleRows.length && !orderKeyword && !fileImportTaskIds && !scheduleError" class="px-5 py-12 text-center" role="status">
        <p v-if="scheduleLoading" class="text-[12px] text-slate-500">正在读取排单…</p>
        <template v-else>
          <p class="text-[13px] font-semibold text-slate-800">{{ profile.label.replace(/^华康/, '华康 ') }} 暂无排单</p>
          <p v-if="canWrite" class="mt-1 text-[12px] text-slate-500">{{ mappingUserId ? '点击「自定义导入」选择工作表和字段，确认后导入排期。' : '导入排期需要当前厂区的船务读写权限。' }}</p>
        </template>
      </div>
      <div v-else-if="!pagedOrders.length && !scheduleError" class="px-5 py-12 text-center" role="status">
        <p class="text-[13px] font-semibold text-slate-800">没有匹配的出货单</p>
        <p class="mt-1 text-[12px] text-slate-500">调整关键字或筛选条件，或清空筛选查看全部 {{ orderSource.length }} 票。</p>
        <button type="button" class="mt-3 text-[12px] font-semibold text-teal-700 hover:underline" @click="clearFilters">清空筛选</button>
      </div>

      <footer class="flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 px-4 py-3 sm:px-5">
        <p class="text-[11px] text-slate-500">共 <b class="tabular-nums text-slate-800">{{ total }}</b> 条</p>
        <div class="flex items-center gap-2">
          <label class="inline-flex items-center gap-1 text-[11px] text-slate-500">每页
            <select v-model.number="pageSize" aria-label="每页条数" class="h-7 rounded-md border border-slate-200 bg-white px-1.5 text-[11px] text-slate-700">
              <option :value="50">50 条</option>
              <option :value="100">100 条</option>
              <option :value="200">200 条</option>
            </select>
          </label>
          <span class="text-[11px] text-slate-400">{{ page }} / {{ pageCount }} 页</span>
        </div>
        <div class="flex items-center gap-1">
          <button
            type="button"
            class="inline-flex h-7 items-center gap-1 rounded-md border border-slate-200 bg-white px-2 text-[11px] font-semibold text-slate-600 disabled:opacity-40"
            :disabled="page <= 1"
            aria-label="上一页"
            @click="page -= 1"
          >
            <ChevronLeft class="size-3.5" aria-hidden="true" />上一页
          </button>
          <button
            type="button"
            class="inline-flex h-7 items-center gap-1 rounded-md border border-slate-200 bg-white px-2 text-[11px] font-semibold text-slate-600 disabled:opacity-40"
            :disabled="page >= pageCount"
            aria-label="下一页"
            @click="page += 1"
          >
            下一页<ChevronRight class="size-3.5" aria-hidden="true" />
          </button>
        </div>
      </footer>
    </section>

    <Teleport to="body">
      <div
        v-if="detail"
        class="fixed inset-0 z-[70] flex items-center justify-center bg-slate-950/40 p-4"
        role="dialog"
        aria-modal="true"
        aria-labelledby="shipping-order-detail-title"
        @click.self="closeDetail"
      >
        <div class="w-[min(760px,calc(100vw-2rem))] max-h-[calc(100vh-2rem)] overflow-y-auto rounded-2xl border border-slate-200 bg-white shadow-2xl">
          <header class="flex items-start justify-between gap-3 border-b border-slate-100 px-5 py-4">
            <div class="min-w-0">
              <p class="text-[11px] font-bold uppercase tracking-[0.16em] text-teal-700">Shipment Order</p>
              <h2 id="shipping-order-detail-title" class="mt-1 flex flex-wrap items-baseline gap-2 text-lg font-semibold text-slate-950">
                <span class="tabular-nums">{{ detail.so }}</span>
                <span class="text-sm font-medium text-slate-500">ID {{ detail.id }}</span>
                <StatusPill :label="detail.status" :tone="statusTone(detail)" compact />
              </h2>
            </div>
            <button ref="closeButton" type="button" class="flex size-8 items-center justify-center rounded-lg border border-slate-200 text-slate-500 hover:border-slate-300 hover:text-slate-800" aria-label="关闭详情" @click="closeDetail">
              <X class="size-4" aria-hidden="true" />
            </button>
          </header>
          <div class="grid gap-3 px-5 py-4 sm:grid-cols-2 lg:grid-cols-3">
            <div class="surface-subtle rounded-lg px-3 py-2">
              <p class="text-[10.5px] font-semibold text-slate-500">柜号</p>
              <p class="mt-0.5 text-[13px] font-semibold tabular-nums text-slate-900">{{ detail.containerNo || '—' }}</p>
            </div>
            <div class="surface-subtle rounded-lg px-3 py-2">
              <p class="text-[10.5px] font-semibold text-slate-500">柜型</p>
              <p class="mt-0.5 text-[13px] font-semibold text-slate-900">{{ detail.containerType }}</p>
            </div>
            <div class="surface-subtle rounded-lg px-3 py-2">
              <p class="text-[10.5px] font-semibold text-slate-500">出场时间</p>
              <p class="mt-0.5 text-[13px] font-semibold tabular-nums text-slate-900">{{ detail.departureDate || '待排' }}</p>
            </div>
            <div class="surface-subtle rounded-lg px-3 py-2">
              <p class="text-[10.5px] font-semibold text-slate-500">SI截止</p>
              <p class="mt-0.5 text-[13px] font-semibold tabular-nums text-slate-900">{{ detail.siDeadline || '—' }}</p>
            </div>
            <div class="surface-subtle rounded-lg px-3 py-2">
              <p class="text-[10.5px] font-semibold text-slate-500">截重期</p>
              <p class="mt-0.5 text-[13px] font-semibold tabular-nums text-slate-900">{{ detail.cutoff || '—' }}</p>
            </div>
            <div class="surface-subtle rounded-lg px-3 py-2">
              <p class="text-[10.5px] font-semibold text-slate-500">港口 / 收货地</p>
              <p class="mt-0.5 text-[13px] font-semibold text-slate-900">{{ detail.port }} · {{ detail.destination }}</p>
            </div>
            <div class="surface-subtle rounded-lg px-3 py-2">
              <p class="text-[10.5px] font-semibold text-slate-500">PL票数 / CBM</p>
              <p class="mt-0.5 text-[13px] font-semibold tabular-nums text-slate-900">{{ detail.plCount }} 票 · {{ detail.cbm.toFixed(2) }} CBM</p>
            </div>
            <div class="surface-subtle rounded-lg px-3 py-2 sm:col-span-2">
              <p class="text-[10.5px] font-semibold text-slate-500">特殊要求</p>
              <p class="mt-0.5 text-[13px] font-semibold text-slate-900">{{ detail.special || '—' }}</p>
            </div>
          </div>
          <footer class="flex flex-wrap justify-end gap-2 border-t border-slate-100 px-5 py-3">
            <button v-if="detail.taskId" type="button" class="h-9 rounded-lg border border-teal-200 px-3.5 text-xs font-semibold text-teal-800"
              @click="emit('view-links', { kind: 'schedule', id: detail.taskId }); closeDetail()">查看关联</button>
            <button type="button" class="h-9 rounded-lg bg-teal-700 px-3.5 text-[12px] font-semibold text-white hover:bg-teal-800" @click="closeDetail">关闭</button>
          </footer>
        </div>
      </div>
    </Teleport>
  </div>
</template>
