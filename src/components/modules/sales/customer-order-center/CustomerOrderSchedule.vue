<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import {
  customerOrderScheduleApi,
  type CustomerOrderScheduleColumn,
  type CustomerOrderScheduleOrganizeReport,
  type CustomerOrderScheduleResult,
  type CustomerOrderScheduleSection,
} from '@/api/customerOrderSchedule'
import type { CustomerOrderLedgerLine } from '@/api/customerOrderLedger'
import type { FeedbackContext } from '@/api/moduleFeedback'
import { getApiErrorMessage, getApiErrorMessageAsync } from '@/lib/http'
import { listShippingTasks, type ShippingScheduleTask } from '@/api/shippingTasks'
import CustomerOrderLedger from './CustomerOrderLedger.vue'
import CasdonWorkbookTools from './CasdonWorkbookTools.vue'
import BuzzBeeScheduleBook from './BuzzBeeScheduleBook.vue'
import CartonHuakangBScheduleDialog from '@/components/CartonHuakangBScheduleDialog.vue'
import { customerOrderLedgerApi } from '@/api/customerOrderLedger'
import type { HuakangBScheduleResult } from '@/api/cartonHuakangBSchedule'

const props = withDefaults(defineProps<{ factoryId: string; factoryName: string; workbookToolsEnabled?: boolean; historyImportEnabled?: boolean; localOnly?: boolean }>(), { workbookToolsEnabled: true, historyImportEnabled: true, localOnly: false })
const emit = defineEmits<{ import: []; feedback: [context: FeedbackContext] }>()

type SectionKey = 'unshipped' | 'shipped' | 'cancelled' | 'inspection_pending' | 'completed'
type AppliedFilters = { customerCode: string; q: string; dateFrom: string; dateTo: string }

const customers = ref<Array<{ code: string; name: string }>>([])
const customersLoading = ref(false)
const loading = ref(false)
const message = ref('')
const customerMessage = ref('')
const draft = ref<AppliedFilters>({ customerCode: '', q: '', dateFrom: '', dateTo: '' })
const bookRef = ref<InstanceType<typeof BuzzBeeScheduleBook> | null>(null)
const showSavedOrders = ref(false)
const bookReady = ref(false)
const huakangB = computed(() => !props.localOnly && props.factoryId === 'huakang-b')
const canSync = ref(false)
const syncOpen = ref(false)
const syncButton = ref<HTMLButtonElement>()
const workbookSelected = computed(() => !huakangB.value && !props.localOnly && !!draft.value.customerCode)
const onlineBook = computed(() => workbookSelected.value && !showSavedOrders.value)
const applied = ref<AppliedFilters | null>(null)
const schedule = ref<CustomerOrderScheduleResult | null>(null)
function initialPages(): Record<SectionKey, number> {
  return { unshipped: 1, shipped: 1, cancelled: 1, inspection_pending: 1, completed: 1 }
}
const pages = ref(initialPages())
const visibleColumnKeys = ref<string[]>([])
const selectedLineId = ref('')
let customersRequestSequence = 0
let scheduleRequestSequence = 0
let organizeRequestSequence = 0
const organizeFile = ref<File | null>(null)
const organizeInput = ref<HTMLInputElement | null>(null)
const organizing = ref(false)
const organizeMessage = ref('')
const organizeReport = ref<CustomerOrderScheduleOrganizeReport | null>(null)
const shippingTasks = ref<ShippingScheduleTask[]>([])
const shippingQuery = ref('')
const shippingBusy = ref(false)
const shippingMessage = ref('')
let shippingRequestSequence = 0
const is360Selected = computed(() => props.factoryId === 'huakang-a' && draft.value.customerCode === '360')
const inspectionGrouping = computed(() => props.factoryId === 'huakang-a' && schedule.value?.customer_code === '360'
  ? schedule.value.inspection_grouping : undefined)
const displayedSections = computed<SectionKey[]>(() => inspectionGrouping.value
  ? ['inspection_pending', 'completed', 'shipped'] : ['unshipped', 'shipped'])
let dateRefreshTimer: ReturnType<typeof setInterval> | undefined

const customerName = computed(() => schedule.value?.customer_name
  || customers.value.find((item) => item.code === applied.value?.customerCode)?.name
  || '')
const visibleColumns = computed(() => (schedule.value?.columns ?? [])
  .filter((column) => visibleColumnKeys.value.includes(column.key)))

function emptySection(): CustomerOrderScheduleSection {
  return { items: [], total: 0, page: 1, page_size: 50 }
}

function section(key: SectionKey) {
  return schedule.value?.sections[key] ?? emptySection()
}

function pageCount(key: SectionKey) {
  const current = section(key)
  return Math.max(1, Math.ceil(current.total / current.page_size))
}

function resetForFactory() {
  bookReady.value = false
  showSavedOrders.value = false
  customersRequestSequence += 1
  scheduleRequestSequence += 1
  shippingRequestSequence += 1
  customers.value = []
  customerMessage.value = ''
  loading.value = false
  message.value = ''
  draft.value = { customerCode: '', q: '', dateFrom: '', dateTo: '' }
  applied.value = null
  schedule.value = null
  pages.value = initialPages()
  visibleColumnKeys.value = []
  selectedLineId.value = ''
  shippingTasks.value = []
  shippingQuery.value = ''
  shippingMessage.value = ''
  shippingBusy.value = false
  resetOrganizer()
}

async function loadShippingSchedule() {
  const factoryId = props.factoryId
  if (!factoryId || !props.localOnly) return
  const token = ++shippingRequestSequence
  shippingBusy.value = true
  shippingMessage.value = ''
  try {
    const tasks = await listShippingTasks(factoryId, { q: shippingQuery.value.trim() })
    if (token !== shippingRequestSequence || factoryId !== props.factoryId) return
    shippingTasks.value = tasks
    shippingMessage.value = tasks.length
      ? `已拿取 ${tasks.length} 条船务排期（来自邮件导入）。`
      : '没有匹配的船务排期，请先确认船务管理已完成邮件解析或调整筛选。'
  } catch (error) {
    if (token !== shippingRequestSequence || factoryId !== props.factoryId) return
    shippingTasks.value = []
    shippingMessage.value = `拿取船务排期失败：${getApiErrorMessage(error)}`
  } finally {
    if (token === shippingRequestSequence) shippingBusy.value = false
  }
}

function shippingStatusLabel(status: string) {
  return ({ review: '待复核', confirmed: '已确认', planned: '已排期', cancelled: '已取消' } as Record<string, string>)[status] || status || '-'
}

function resetForCustomer() {
  bookReady.value = false
  showSavedOrders.value = false
  scheduleRequestSequence += 1
  loading.value = false
  message.value = ''
  applied.value = null
  schedule.value = null
  pages.value = initialPages()
  visibleColumnKeys.value = []
  selectedLineId.value = ''
  resetOrganizer()
}

async function loadCustomers() {
  const token = ++customersRequestSequence
  const factoryId = props.factoryId
  if (!factoryId) return
  customersLoading.value = true
  customerMessage.value = ''
  try {
    const response = await customerOrderScheduleApi.customers(factoryId)
    if (token !== customersRequestSequence || factoryId !== props.factoryId) return
    if (response.factory_id !== factoryId) {
      customers.value = []
      customerMessage.value = '客户列表与当前厂区不一致，请刷新后重试。'
      return
    }
    customers.value = response.items
  } catch (error) {
    if (token !== customersRequestSequence || factoryId !== props.factoryId) return
    customers.value = []
    customerMessage.value = `无法读取客户列表：${getApiErrorMessage(error)}`
  } finally {
    if (token === customersRequestSequence) customersLoading.value = false
  }
}

function scheduleOptions(filters: AppliedFilters) {
  return {
    customerCode: filters.customerCode,
    q: filters.q,
    dateFrom: filters.dateFrom,
    dateTo: filters.dateTo,
    unshippedPage: pages.value.unshipped,
    shippedPage: pages.value.shipped,
    cancelledPage: pages.value.cancelled,
    inspectionPendingPage: pages.value.inspection_pending,
    completedPage: pages.value.completed,
    pageSize: 50,
  }
}

function initialiseColumns(columns: CustomerOrderScheduleColumn[]) {
  visibleColumnKeys.value = columns.slice(0, 4).map((column) => column.key)
}

let dayRefreshInFlight = false
async function loadSchedule(resetColumns = false, keepDetail = false, background = false) {
  if (!applied.value?.customerCode) return
  const token = ++scheduleRequestSequence
  const factoryId = props.factoryId
  const filters = { ...applied.value }
  if (!background) { loading.value = true; message.value = ''; schedule.value = null }
  if (!keepDetail) selectedLineId.value = ''
  try {
    const response = await customerOrderScheduleApi.get(factoryId, scheduleOptions(filters))
    if (token !== scheduleRequestSequence || factoryId !== props.factoryId) return
    if (response.factory_id !== factoryId || response.customer_code !== filters.customerCode
      || Object.values(response.sections).some((group) => group.items.some((line) => line.factory_id !== factoryId || line.customer_code !== filters.customerCode))) {
      schedule.value = null
      message.value = '返回数据与当前厂区或客户不一致，未显示该结果。'
      return
    }
    if (factoryId === 'huakang-a' && filters.customerCode === '360'
      && (!response.inspection_grouping || !response.sections.inspection_pending || !response.sections.completed)) {
      schedule.value = null
      message.value = '未取得 360 验货日期归类结果，请刷新后重试。'
      return
    }
    message.value = ''
    schedule.value = response
    pages.value = {
      unshipped: response.sections.unshipped.page,
      shipped: response.sections.shipped.page,
      cancelled: response.sections.cancelled.page,
      inspection_pending: response.sections.inspection_pending?.page ?? 1,
      completed: response.sections.completed?.page ?? 1,
    }
    if (resetColumns) initialiseColumns(response.columns)
    else {
      const allowed = new Set(response.columns.map((column) => column.key))
      visibleColumnKeys.value = visibleColumnKeys.value.filter((key) => allowed.has(key))
    }
  } catch (error) {
    if (token !== scheduleRequestSequence || factoryId !== props.factoryId) return
    message.value = `无法读取客户排期：${getApiErrorMessage(error)}`
  } finally {
    if (token === scheduleRequestSequence) loading.value = false
  }
}

function applyFilters() {
  if (bookRef.value?.hasPending()) {
    message.value = '请先保存或放弃当前编辑。'
    return
  }
  if (workbookSelected.value) showSavedOrders.value = true
  if (!draft.value.customerCode) {
    schedule.value = null
    applied.value = null
    message.value = '请先选择客户，再查询排期。'
    return
  }
  pages.value = initialPages()
  applied.value = { ...draft.value, q: draft.value.q.trim() }
  void loadSchedule(true)
}

function goToPage(key: SectionKey, nextPage: number) {
  if (!applied.value || nextPage < 1 || nextPage > pageCount(key) || nextPage === pages.value[key]) return
  pages.value = { ...pages.value, [key]: nextPage }
  void loadSchedule()
}

function refreshSchedule() {
  if (!applied.value) return
  void loadSchedule(false, true)
}

function displayValue(value: unknown) {
  if (value === null || value === undefined || value === '') return '—'
  if (typeof value === 'boolean') return value ? '是' : '否'
  return ['string', 'number'].includes(typeof value) ? String(value) : '—'
}

function mappedValue(line: CustomerOrderLedgerLine, column: CustomerOrderScheduleColumn) {
  return displayValue(line.data[column.key])
}

function stringField(line: CustomerOrderLedgerLine, keys: string[]) {
  for (const key of keys) {
    const value = line.data[key]
    if (typeof value === 'string' || typeof value === 'number') return String(value)
  }
  return '—'
}

function statusLabel(line: CustomerOrderLedgerLine) {
  return line.status === 'cancelled' ? '已取消' : '有效'
}

function dispatchLabel(line: CustomerOrderLedgerLine) {
  return ({ unsent: '未发送', sent: '已发送', changed: '有变更' } as Record<string, string>)[line.dispatch_status] ?? line.dispatch_status
}

function sectionTitle(key: SectionKey) {
  return ({ unshipped: '未走货订单', shipped: '已走货订单', cancelled: '已取消订单', inspection_pending: '未完成（按验货日期）', completed: '已完成（按验货日期）' } as Record<SectionKey, string>)[key]
}

function selectLine(line: CustomerOrderLedgerLine) {
  selectedLineId.value = line.id
}

function shanghaiToday() {
  const parts = new Intl.DateTimeFormat('en', { timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit' }).formatToParts(new Date())
  const part = (type: string) => parts.find((item) => item.type === type)?.value ?? ''
  return `${part('year')}-${part('month')}-${part('day')}`
}

function refreshAcrossDate() {
  if (document.visibilityState !== 'visible' || loading.value || dayRefreshInFlight || !inspectionGrouping.value ||
    inspectionGrouping.value.as_of_date === shanghaiToday()) return
  dayRefreshInFlight = true
  void loadSchedule(false, true, true).finally(() => { dayRefreshInFlight = false })
}

function resetOrganizer(clearInput = true) {
  organizeRequestSequence += 1
  organizing.value = false
  organizeFile.value = null
  organizeMessage.value = ''
  organizeReport.value = null
  if (clearInput && organizeInput.value) organizeInput.value.value = ''
}

function selectOrganizeFile(event: Event) {
  const file = (event.target as HTMLInputElement).files?.[0] ?? null
  resetOrganizer(false)
  if (file && !file.name.toLowerCase().endsWith('.xlsx')) {
    if (organizeInput.value) organizeInput.value.value = ''
    organizeMessage.value = '请选择 .xlsx 排期文件。'
    return
  }
  organizeFile.value = file
}

async function organize360() {
  if (!is360Selected.value || !organizeFile.value || organizing.value) return
  const token = ++organizeRequestSequence
  const factoryId = props.factoryId
  const file = organizeFile.value
  organizing.value = true
  organizeMessage.value = ''
  organizeReport.value = null
  const isCurrent = () => token === organizeRequestSequence && factoryId === props.factoryId && is360Selected.value
  try {
    const response = await customerOrderScheduleApi.organize360(factoryId, file)
    if (!isCurrent()) return
    const url = URL.createObjectURL(response.blob)
    const link = document.createElement('a')
    link.href = url
    link.download = response.fileName
    document.body.appendChild(link)
    link.click()
    link.remove()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
    organizeMessage.value = '已下载整理后的 Excel 副本。'
    organizeReport.value = response.report ?? null
  } catch (error) {
    const reason = await getApiErrorMessageAsync(error)
    if (isCurrent()) organizeMessage.value = `无法整理排期：${reason}`
  } finally {
    if (isCurrent()) organizing.value = false
  }
}

watch(() => props.workbookToolsEnabled, enabled => { if (!enabled) resetOrganizer() })

onMounted(() => {
  dateRefreshTimer = setInterval(refreshAcrossDate, 30_000)
  window.addEventListener('focus', refreshAcrossDate)
  document.addEventListener('visibilitychange', refreshAcrossDate)
})

onUnmounted(() => {
  customersRequestSequence += 1
  scheduleRequestSequence += 1
  organizeRequestSequence += 1
  clearInterval(dateRefreshTimer)
  window.removeEventListener('focus', refreshAcrossDate)
  document.removeEventListener('visibilitychange', refreshAcrossDate)
})

async function afterSync(result: HuakangBScheduleResult) {
  if (!huakangB.value || !result.preview.order_count) return
  const token = customersRequestSequence + 1
  await loadCustomers()
  if (!huakangB.value || token !== customersRequestSequence) return
  const codes = new Set(result.batches.map(batch => batch.customer_code))
  const first = customers.value.find(customer => codes.has(customer.code))
  if (!first) return
  resetForCustomer()
  draft.value = { customerCode: first.code, q: '', dateFrom: '', dateTo: '' }
  applyFilters()
}

function closeSync() {
  syncOpen.value = false
  syncButton.value?.focus()
}

watch(huakangB, (enabled, _, cleanup) => {
  syncOpen.value = false
  canSync.value = false
  if (!enabled) return
  let active = true
  cleanup(() => { active = false })
  void customerOrderLedgerApi.capabilities('huakang-b').then(caps => {
    if (active) canSync.value = caps.write
  }).catch(() => { if (active) customerMessage.value = '无法核对同步权限，请刷新后重试。' })
}, { immediate: true })

watch(() => props.factoryId, () => {
  resetForFactory()
  void loadCustomers()
}, { immediate: true })
</script>

<template>
  <section class="customer-schedule" data-testid="customer-order-schedule">
    <header class="customer-schedule__header">
      <div>
        <p class="customer-schedule__eyebrow">客户订单中心</p>
        <h2>{{ factoryName }}客户排期</h2>
        <p v-if="onlineBook">在客户工作表中维护排期，也可查询已保存的正式订单。</p>
        <p v-else-if="is360Selected">选择客户后查看已保存订单。360 按现有验货日期归类，走货情况独立显示，数量汇总按订单只计算一次。</p>
        <p v-else>选择客户后查看已保存订单。未走货、已走货和已取消订单分开列示，数量汇总按订单只计算一次。</p>
      </div>
      <button v-if="localOnly" class="customer-schedule__button customer-schedule__button--primary" type="button" @click="emit('import')">导入客户订单</button>
      <button v-else-if="huakangB && canSync" ref="syncButton" type="button" aria-haspopup="dialog"
        class="customer-schedule__button customer-schedule__button--primary" @click="syncOpen = true">同步华康 B 排期</button>
    </header>
    <CartonHuakangBScheduleDialog v-if="huakangB && syncOpen && canSync" origin="business"
      @close="closeSync" @imported="afterSync" />

    <section v-if="localOnly" class="shipping-schedule mb-4 rounded-xl border border-slate-200 bg-white p-4" aria-label="客户订单中心船务排期">
      <h3 class="text-[14px] font-bold text-slate-900">船务排期（来自邮件导入）</h3>
      <p class="mt-1 text-[11px] text-slate-500">从船务管理的邮件导入结果拿取 SO 排期，可按订仓号 / 客户 / 港口筛选；确认建单后的排期会出现在这里。</p>
      <div class="mt-3 flex flex-wrap items-end gap-2">
        <label class="text-[11px] text-slate-600">订仓号 / 客户 / 港口
          <input v-model="shippingQuery" type="search" placeholder="输入后点击拿取排期" class="mt-1 block h-9 w-[240px] rounded-lg border border-slate-200 bg-white px-3 text-[12px] outline-none focus:border-teal-500" @keydown.enter.prevent="loadShippingSchedule">
        </label>
        <button class="customer-schedule__button customer-schedule__button--primary" type="button" :disabled="shippingBusy" @click="loadShippingSchedule">
          {{ shippingBusy ? '拿取中…' : '拿取排期' }}
        </button>
      </div>
      <p v-if="shippingMessage" class="mt-2 text-[11px] text-slate-500" role="status">{{ shippingMessage }}</p>
      <div v-if="shippingTasks.length" class="mt-3 overflow-x-auto">
        <table data-testid="customer-shipping-schedule" class="w-full text-left text-[11px]">
          <thead class="bg-slate-50 text-slate-500">
            <tr><th class="px-2 py-1.5">SO号</th><th class="px-2 py-1.5">港口</th><th class="px-2 py-1.5">计划开航</th><th class="px-2 py-1.5">SI截止</th><th class="px-2 py-1.5">截关</th><th class="px-2 py-1.5">状态</th></tr>
          </thead>
          <tbody class="divide-y divide-slate-100">
            <tr v-for="task in shippingTasks" :key="task.id">
              <td class="px-2 py-1.5 font-semibold text-slate-800">{{ task.so_number || '-' }}</td>
              <td class="px-2 py-1.5">{{ task.port || '-' }}</td>
              <td class="px-2 py-1.5">{{ task.planned_ship_date || '-' }}</td>
              <td class="px-2 py-1.5">{{ task.si_deadline ? task.si_deadline.replace('T', ' ') : '-' }}</td>
              <td class="px-2 py-1.5">{{ task.cutoff_date ? task.cutoff_date.replace('T', ' ') : '-' }}</td>
              <td class="px-2 py-1.5">{{ shippingStatusLabel(task.status) }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <form class="customer-schedule__filters" @submit.prevent="applyFilters">
      <label>客户
        <select v-model="draft.customerCode" :disabled="customersLoading || !!bookRef?.hasPending()" @change="resetForCustomer">
          <option value="">请选择客户</option>
          <option v-for="customer in customers" :key="customer.code" :value="customer.code">{{ customer.name }}（{{ customer.code }}）</option>
        </select>
      </label>
      <template v-if="!onlineBook || (!bookReady && draft.customerCode !== 'buzzbee')">
      <label>订单号或货号<input v-model="draft.q" type="search" placeholder="输入后点击查询"></label>
      <label>交期从<input v-model="draft.dateFrom" type="date"></label>
      <label>交期至<input v-model="draft.dateTo" type="date"></label>
      <button v-if="!onlineBook" class="customer-schedule__button" type="submit" :disabled="loading">{{ loading ? '查询中…' : '查询' }}</button>
      </template>
      <button v-if="onlineBook" class="customer-schedule__button" type="submit">查看已保存订单</button>
      <button v-else-if="workbookSelected" class="customer-schedule__button" type="button" @click="showSavedOrders = false">返回在线排期</button>
    </form>
    <p v-if="customerMessage" class="customer-schedule__message">{{ customerMessage }}</p>
    <p v-if="message" class="customer-schedule__message">{{ message }}</p>

    <section v-if="workbookToolsEnabled && is360Selected" class="customer-schedule__organize" aria-label="按验货日期整理Excel">
      <h3>按验货日期整理Excel</h3>
      <p class="customer-schedule__note">选择 360 统一排期（ITEM表、接单表、正单评审表），按现有验货日期整理并下载副本。原文件保留，系统台账不受影响。</p>
      <label>选择排期文件 <input ref="organizeInput" type="file" accept=".xlsx" :disabled="organizing" @change="selectOrganizeFile"></label>
      <span v-if="organizeFile">{{ organizeFile.name }}</span>
      <button class="customer-schedule__button" type="button" :disabled="!organizeFile || organizing" @click="organize360">{{ organizing ? '整理中…' : '整理并下载' }}</button>
      <p v-if="organizeMessage" role="status">{{ organizeMessage }}</p>
      <div v-if="organizeReport" class="customer-schedule__organize-report" data-testid="organize-report" role="status">
        <p>本次整理按上海日期 {{ organizeReport.as_of_date }} 判断。</p>
        <ul><li v-for="(stats, name) in organizeReport.sheets" :key="name">{{ name }}：移入已完成 {{ stats.moved_to_completed }} 条，移回未完成 {{ stats.moved_to_pending }} 条。</li></ul>
        <p :class="{ 'customer-schedule__date-warning': organizeReport.warning_count > 0 }">日期提醒 {{ organizeReport.warning_count }} 条<span v-if="organizeReport.warning_count">（最多展示前 3 条，完整内容已记录在导出审计中）</span>。</p>
        <ul v-if="organizeReport.warnings.length" class="customer-schedule__organize-warnings"><li v-for="(warning, index) in organizeReport.warnings" :key="index">{{ warning }}</li></ul>
      </div>
    </section>

    <CasdonWorkbookTools v-if="workbookToolsEnabled && factoryId === 'huadeng' && draft.customerCode === 'casdon'" :key="factoryId + draft.customerCode" :factory-id="factoryId" />

    <BuzzBeeScheduleBook v-if="onlineBook" :key="factoryId + '/' + draft.customerCode" ref="bookRef" @ready="bookReady = $event" :factory-id="factoryId" :customer-code="draft.customerCode" :customer-name="customers.find(c => c.code === draft.customerCode)?.name || draft.customerCode" />
    <template v-if="schedule && !onlineBook">
      <section class="customer-schedule__summary" aria-label="订单汇总">
        <div><span>客户</span><strong>{{ customerName }}</strong></div>
        <div><span>订单数</span><strong>{{ schedule.summary.order_count }}</strong></div>
        <div><span>订单数量</span><strong>{{ schedule.summary.ordered_quantity }}</strong></div>
        <div><span>已走货</span><strong>{{ schedule.summary.shipped_quantity }}</strong></div>
        <div><span>未走货</span><strong>{{ schedule.summary.remaining_quantity }}</strong></div>
        <div><span>已取消</span><strong>{{ schedule.summary.cancelled_count }}</strong></div>
      </section>
      <p v-if="schedule.summary.unknown_quantity_count" class="customer-schedule__unknown">有 {{ schedule.summary.unknown_quantity_count }} 条订单数量无法汇总，请在订单详情中核对。</p>
      <p v-if="inspectionGrouping" class="customer-schedule__note" data-testid="inspection-rule">按上海日期 {{ inspectionGrouping.as_of_date }} 归类：现有验货日期早于今天归入已完成；今天、未来或无有效日期归入未完成，日期冲突保留在未完成并提示待核对。走货状态与数量独立保留，已走货订单也可能出现在前两节中。</p>

      <details v-if="schedule.columns.length" class="customer-schedule__columns">
        <summary>选择补充显示字段（默认显示前 4 项）</summary>
        <label v-for="column in schedule.columns" :key="column.key"><input v-model="visibleColumnKeys" type="checkbox" :value="column.key"> {{ column.label }}</label>
      </details>

      <section v-for="key in displayedSections" :key="key" class="customer-schedule__section" :data-section="key">
        <h3>{{ sectionTitle(key) }} <small>{{ section(key).total }} 条</small></h3>
        <p v-if="key === 'unshipped'" class="customer-schedule__note">部分走货的订单仍会在这里显示剩余数量，也会出现在已走货订单中；上方汇总不会重复计算。</p>
        <div class="customer-schedule__table-wrap">
          <table>
            <thead><tr><th class="customer-schedule__sticky">参考号</th><th>合同号</th><th>客户 P/O</th><th>产品编号</th><th>中文名称</th><th>英文名称</th><th>订单数量</th><th>客户要求交期</th><th v-if="inspectionGrouping">验货日期</th><th>已走货</th><th>未走货</th><th>状态</th><th>发送</th><th>版本</th><th v-for="column in visibleColumns" :key="column.key">{{ column.label }}</th><th>操作</th></tr></thead>
            <tbody>
              <tr v-for="line in section(key).items" :key="line.id">
                <td class="customer-schedule__sticky customer-schedule__reference">{{ line.reference_no }}</td><td>{{ stringField(line, ['contract_no']) }}</td><td>{{ stringField(line, ['po_no', 'customer_po']) }}</td><td>{{ line.product_no || '—' }}</td><td>{{ stringField(line, ['product_name_zh']) }}</td><td>{{ stringField(line, ['product_name_en']) }}</td><td>{{ line.quantity }}</td><td>{{ stringField(line, ['requested_ship_date', 'ship_date']) }}</td><td v-if="inspectionGrouping">{{ line.schedule_inspection_date || '—' }}<small v-if="line.inspection_date_warning" class="customer-schedule__date-warning">待核对：{{ line.inspection_date_warning }}</small></td><td>{{ line.shipped_quantity }}</td><td>{{ line.remaining_quantity }}</td><td>{{ statusLabel(line) }}</td><td>{{ dispatchLabel(line) }}</td><td>V{{ line.version }}</td><td v-for="column in visibleColumns" :key="column.key">{{ mappedValue(line, column) }}</td><td><button class="customer-schedule__link" type="button" @click="selectLine(line)">详情</button></td>
              </tr>
              <tr v-if="section(key).items.length === 0"><td :colspan="14 + visibleColumns.length + (inspectionGrouping ? 1 : 0)">暂无符合条件的订单。</td></tr>
            </tbody>
          </table>
        </div>
        <footer class="customer-schedule__pagination"><span>第 {{ section(key).page }} / {{ pageCount(key) }} 页，共 {{ section(key).total }} 条</span><button class="customer-schedule__button" type="button" :disabled="loading || pages[key] <= 1" @click="goToPage(key, pages[key] - 1)">上一页</button><button class="customer-schedule__button" type="button" :disabled="loading || pages[key] >= pageCount(key)" @click="goToPage(key, pages[key] + 1)">下一页</button></footer>
      </section>

      <details class="customer-schedule__cancelled">
        <summary>{{ sectionTitle('cancelled') }}（{{ section('cancelled').total }} 条）</summary>
        <p>已取消订单的未走货数量为 0。</p>
        <div class="customer-schedule__table-wrap">
          <table><thead><tr><th class="customer-schedule__sticky">参考号</th><th>合同号</th><th>客户 P/O</th><th>产品编号</th><th>中文名称</th><th>英文名称</th><th>订单数量</th><th>客户要求交期</th><th v-if="inspectionGrouping">验货日期</th><th>已走货</th><th>未走货</th><th>状态</th><th>发送</th><th>版本</th><th v-for="column in visibleColumns" :key="column.key">{{ column.label }}</th><th>操作</th></tr></thead><tbody><tr v-for="line in section('cancelled').items" :key="line.id"><td class="customer-schedule__sticky customer-schedule__reference">{{ line.reference_no }}</td><td>{{ stringField(line, ['contract_no']) }}</td><td>{{ stringField(line, ['po_no', 'customer_po']) }}</td><td>{{ line.product_no || '—' }}</td><td>{{ stringField(line, ['product_name_zh']) }}</td><td>{{ stringField(line, ['product_name_en']) }}</td><td>{{ line.quantity }}</td><td>{{ stringField(line, ['requested_ship_date', 'ship_date']) }}</td><td v-if="inspectionGrouping">{{ line.schedule_inspection_date || '—' }}<small v-if="line.inspection_date_warning" class="customer-schedule__date-warning">待核对：{{ line.inspection_date_warning }}</small></td><td>{{ line.shipped_quantity }}</td><td>0</td><td>已取消</td><td>{{ dispatchLabel(line) }}</td><td>V{{ line.version }}</td><td v-for="column in visibleColumns" :key="column.key">{{ mappedValue(line, column) }}</td><td><button class="customer-schedule__link" type="button" @click="selectLine(line)">详情</button></td></tr><tr v-if="section('cancelled').items.length === 0"><td :colspan="14 + visibleColumns.length + (inspectionGrouping ? 1 : 0)">暂无已取消订单。</td></tr></tbody></table>
        </div>
        <footer class="customer-schedule__pagination"><span>第 {{ section('cancelled').page }} / {{ pageCount('cancelled') }} 页，共 {{ section('cancelled').total }} 条</span><button class="customer-schedule__button" type="button" :disabled="loading || pages.cancelled <= 1" @click="goToPage('cancelled', pages.cancelled - 1)">上一页</button><button class="customer-schedule__button" type="button" :disabled="loading || pages.cancelled >= pageCount('cancelled')" @click="goToPage('cancelled', pages.cancelled + 1)">下一页</button></footer>
      </details>
    </template>

    <CustomerOrderLedger v-if="selectedLineId" :factory-id="factoryId" :factory-name="factoryName" :history-import-enabled="historyImportEnabled" :local-only="localOnly" detail-only :focus-line-id="selectedLineId" @changed="refreshSchedule" @close-detail="selectedLineId = ''" @feedback="emit('feedback', $event)" />
  </section>
</template>

<style scoped>
.customer-schedule{color:#191b23}.customer-schedule__header{display:flex;justify-content:space-between;gap:18px;align-items:start;margin-bottom:18px}.customer-schedule__header h2,.customer-schedule__header p,.customer-schedule h3{margin:0}.customer-schedule__header h2{margin-top:4px;font-size:28px}.customer-schedule__header>div>p:last-child,.customer-schedule__note,.customer-schedule__cancelled>p{color:#596070;font-size:13px;line-height:1.5}.customer-schedule__eyebrow{color:#003d9b;font-size:11px!important;font-weight:800;letter-spacing:.08em}.customer-schedule__filters{display:flex;flex-wrap:wrap;gap:10px;align-items:end;margin-bottom:10px}.customer-schedule__filters label{display:grid;gap:4px;color:#434654;font-size:12px;font-weight:700}.customer-schedule__filters input,.customer-schedule__filters select{min-width:150px;border:1px solid #c3c6d6;border-radius:6px;padding:8px;font:inherit}.customer-schedule__button{border:1px solid #c3c6d6;border-radius:6px;background:#fff;padding:8px 12px;color:#303440;font-weight:800}.customer-schedule__button:disabled{cursor:not-allowed;opacity:.55}.customer-schedule__button--primary{border-color:#003d9b;background:#003d9b;color:#fff}.customer-schedule__message{margin:8px 0;color:#93000a}.customer-schedule__summary{display:grid;grid-template-columns:repeat(6,minmax(110px,1fr));gap:10px;margin:18px 0}.customer-schedule__summary div{display:grid;gap:4px;padding:12px;border:1px solid #dce0eb;border-radius:8px;background:#fff}.customer-schedule__summary span{color:#596070;font-size:12px}.customer-schedule__summary strong{font-size:17px}.customer-schedule__unknown{margin:0 0 12px;border-left:3px solid #a86500;background:#fff3dc;padding:9px;color:#6b3d00;font-size:13px}.customer-schedule__columns{margin:0 0 16px;border:1px solid #d9dbe5;border-radius:7px;padding:10px;background:#fafaff}.customer-schedule__columns summary{cursor:pointer;color:#003d9b;font-size:13px;font-weight:800}.customer-schedule__columns label{display:inline-flex;gap:4px;margin:9px 12px 0 0;font-size:12px}.customer-schedule__section,.customer-schedule__cancelled{margin-top:20px}.customer-schedule__section h3,.customer-schedule__cancelled summary{font-size:17px}.customer-schedule__section h3 small{color:#596070;font-size:12px;font-weight:400}.customer-schedule__table-wrap{overflow:auto;margin-top:10px;border:1px solid #cfd2df;border-radius:8px;background:#fff}.customer-schedule table{width:100%;min-width:1500px;border-collapse:separate;border-spacing:0;font-size:12px}.customer-schedule th,.customer-schedule td{padding:10px;border-bottom:1px solid #e6e7ee;text-align:left;white-space:nowrap;background:#fff}.customer-schedule th{background:#f3f3fd;color:#434654}.customer-schedule__sticky{position:sticky;left:0;z-index:1;box-shadow:1px 0 0 #d9dbe5}.customer-schedule th.customer-schedule__sticky{z-index:2;background:#f3f3fd}.customer-schedule__reference{font-family:ui-monospace,Consolas,monospace}.customer-schedule__link{border:0;background:transparent;color:#003d9b;font-weight:800}.customer-schedule__pagination{display:flex;justify-content:flex-end;align-items:center;gap:8px;margin-top:10px}.customer-schedule__pagination span{margin-right:auto;color:#596070;font-size:12px}.customer-schedule__cancelled{border:1px solid #d9dbe5;border-radius:8px;padding:14px;background:#fafaff}.customer-schedule__cancelled summary{cursor:pointer;font-weight:800}@media(max-width:800px){.customer-schedule__header{display:grid}.customer-schedule__summary{grid-template-columns:repeat(2,minmax(0,1fr))}.customer-schedule__filters label{width:100%}.customer-schedule__filters input,.customer-schedule__filters select{width:100%}}
.customer-schedule__organize{margin:16px 0;padding:14px;border:1px solid #d9dbe5;border-radius:8px;background:#fafaff}.customer-schedule__organize label,.customer-schedule__organize span{display:inline-block;margin:0 12px 10px 0;font-size:13px}.customer-schedule__date-warning{display:block;max-width:260px;white-space:normal;color:#8b4d00;line-height:1.5}
.customer-schedule__organize-report{margin-top:12px;font-size:13px;line-height:1.6}.customer-schedule__organize-report p{margin:6px 0}.customer-schedule__organize-report ul{margin:6px 0;padding-left:22px}.customer-schedule__organize-report>.customer-schedule__date-warning{max-width:none}.customer-schedule__organize-warnings{color:#8b4d00}
.shipping-schedule table{min-width:0;width:100%;table-layout:fixed}
.shipping-schedule th,.shipping-schedule td{padding:6px 8px;white-space:normal}
</style>
