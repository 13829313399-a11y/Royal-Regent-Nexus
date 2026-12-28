<script setup lang="ts">
import { packagingScoped, outerCount, exactPackaging, keepRequiredBoxes } from '@/features/carton-procurement/packagingMatch'
import { schedulePacking } from '@/features/carton-procurement/scheduleBatch'

import type { PortalShipment } from '@/api/cartonSupplierPortal'
import { receiptTotal, retainedReceipts } from '@/features/carton-procurement/receiptQuantities'
import { cartonStocktakeApi } from '@/api/cartonStocktake'
import CartonDashboardTab from '@/features/carton-procurement/tabs/CartonDashboardTab.vue'
import CartonOrderLedgerTab from '@/features/carton-procurement/tabs/CartonOrderLedgerTab.vue'
import CartonBusinessAlertsTab from '@/features/carton-procurement/tabs/CartonBusinessAlertsTab.vue'
import CartonWeeklyScheduleTab from '@/features/carton-procurement/tabs/CartonWeeklyScheduleTab.vue'
import CartonReceivingTab from '@/features/carton-procurement/tabs/CartonReceivingTab.vue'
import CartonInventoryTab from '@/features/carton-procurement/tabs/CartonInventoryTab.vue'
import CartonMonthClosingTab from '@/features/carton-procurement/tabs/CartonMonthClosingTab.vue'
import CartonAuditTab from '@/features/carton-procurement/tabs/CartonAuditTab.vue'
import CartonInventoryOperationDialogs from '@/features/carton-procurement/tabs/CartonInventoryOperationDialogs.vue'
import CartonReceiptEntryDialog from '@/features/carton-procurement/tabs/CartonReceiptEntryDialog.vue'
import CartonOrderDetailsDialog from '@/features/carton-procurement/tabs/CartonOrderDetailsDialog.vue'
import CartonPurchaseOrderEditor from '@/features/carton-procurement/tabs/CartonPurchaseOrderEditor.vue'
import { useCartonScheduleNavigation } from '@/features/carton-procurement/useCartonScheduleNavigation'
import { useCartonScheduleHistory } from '@/features/carton-procurement/useCartonScheduleHistory'
import { useCartonInspectionSchedule } from '@/features/carton-procurement/useCartonInspectionSchedule'
import { useCartonBusinessReminders } from '@/features/carton-procurement/useCartonBusinessReminders'
import { useCartonWeeklyScheduleImport } from '@/features/carton-procurement/useCartonWeeklyScheduleImport'
import { useCartonInventoryWorkspace } from '@/features/carton-procurement/useCartonInventoryWorkspace'
import { useCartonMonthClosing } from '@/features/carton-procurement/useCartonMonthClosing'
import { useCartonReceiptForm } from '@/features/carton-procurement/useCartonReceiptForm'
import { useCartonDashboardSupplierNotices } from '@/features/carton-procurement/useCartonDashboardSupplierNotices'
import { useCartonAuditLog } from '@/features/carton-procurement/useCartonAuditLog'
import {
  specialKindLabels,
  specialStatusLabel,
  specialDueReminder,
  toneClass,
  formatNumber,
  formatUnitsPerCarton,
  materialDisplayUnit,
  formatMoney,
  businessTodayIso,
  formatMonthDay,
  orderDueReminder,
  orderTone,
  orderStatusLabel,
  mainLedgerKind,
  mapOrder,
} from '@/features/carton-procurement/orderLedgerPresentation'
import { useCartonOrderLedger } from '@/features/carton-procurement/useCartonOrderLedger'
import { useCartonScheduleOrderEvidence, businessIdentity, scheduleIdentifier } from '@/features/carton-procurement/useCartonScheduleOrderEvidence'
import { useCartonPendingReceipts } from '@/features/carton-procurement/useCartonPendingReceipts'
import { useCartonReceiptHistory } from '@/features/carton-procurement/useCartonReceiptHistory'
import CartonRecordSource from '@/features/carton-procurement/CartonRecordSource.vue'
import { cartonSelection, isCartonInventoryIdentity } from '@/features/carton-procurement/assistantContext'
import { registerCartonNavigationGuard } from '@/features/carton-procurement/navigationGuard'
import { registerAssistantSelection } from '@/features/assistant/selection'
import type { ContextSelection } from '@/features/assistant/v2'
import CartonPurchaseOrderDialog from '@/components/CartonPurchaseOrderDialog.vue'
import '@/features/carton-procurement/layout.css'
import CartonMobileIssue from '@/features/carton-procurement/CartonMobileIssue.vue'
import CartonOrderDetailDialog from '@/components/CartonOrderDetailDialog.vue'
import CartonOpeningPurchaseImport from '@/components/CartonOpeningPurchaseImport.vue'
import CartonScheduleWithdrawDialog from '@/components/CartonScheduleWithdrawDialog.vue'
import CartonScheduleSourceDialog from '@/components/CartonScheduleSourceDialog.vue'
import { useCartonScheduleSummaryActions } from '@/features/carton-procurement/useCartonScheduleSummaryActions'
import CartonScheduleBatchDialog from '@/components/CartonScheduleBatchDialog.vue'
import type { ScheduleBatchResult } from '@/api/cartonScheduleBatch'
import { pendingScheduleBatches, readScheduleBatchDraft, scheduleBatchDraftKey, scheduleBatchDraftVersion, type ScheduleBatchPreview } from '@/features/carton-procurement/scheduleBatch'
import CartonOrderActionDialog from '@/components/CartonOrderActionDialog.vue'
import CartonReasonQuickPicks from '@/components/CartonReasonQuickPicks.vue'
import { CARTON_REASON_PRESETS } from '@/features/carton-procurement/reasonPresets'
import CartonOrderStockFields from '@/components/CartonOrderStockFields.vue'
import CartonSpecialRequests from '@/components/CartonSpecialRequests.vue'
import CartonOrderAdjustmentForm from '@/components/CartonOrderAdjustmentForm.vue'
import CartonOrderStockReturnDialog from '@/components/CartonOrderStockReturnDialog.vue'
import { cartonSpecialRequestsApi, type ScheduleComparison, type UnifiedOrderEntry, type SpecialRequest } from '@/api/cartonSpecialRequests'
import { reusableQuantityRule } from '@/features/carton-procurement/paperQuantity'

import type { ScheduleMarkPreview } from '@/features/carton-procurement/useScheduleMarks'
import type { ScheduleSummaryRow } from '@/features/carton-procurement/scheduleSummary'
import CartonQuickAssetLibrary from '@/components/CartonQuickAssetLibrary.vue'
import { canQuickAsset } from '@/features/carton-procurement/quickAssets'
import CartonFeedbackCenter from '@/components/CartonFeedbackCenter.vue'
import CartonActionNotice from '@/components/CartonActionNotice.vue'
import CartonOpeningInventoryImport from '@/components/CartonOpeningInventoryImport.vue'
import CartonOrderSplitDialog from '@/components/CartonOrderSplitDialog.vue'
import CartonBatchAppendDialog from '@/components/CartonBatchAppendDialog.vue'
import CartonOrderImportDialog from '@/components/CartonOrderImportDialog.vue'
import { cartonOrderImportApi, type ImportMode } from '@/api/cartonOrderImport'
import type { BatchResult } from '@/api/cartonBatchOrders'
import { pendingCartonBatches } from '@/features/carton-procurement/batchOrders'
import CartonPayables from '@/components/CartonPayables.vue'
import CartonPriceCorrectionDialog from '@/components/CartonPriceCorrectionDialog.vue'
import type { PriceCorrectionBlocker } from '@/api/cartonPriceCorrections'
import { useMoneyPreference } from '@/features/carton-procurement/moneyPreference'
import type { OrderDraftContext } from '@/features/carton-procurement/orderDraft'
import { useDimensionPreference } from '@/features/carton-procurement/dimensionPreference'
import CartonMaterialCorrectionDialog from '@/components/CartonMaterialCorrectionDialog.vue'
import CartonOrderMergeDialog from '@/components/CartonOrderMergeDialog.vue'
import type { SupplierOrderSource } from '@/features/carton-procurement/supplierOrderSource'
import { useCartonMovementHistory } from '@/features/carton-procurement/useCartonMovementHistory'
import CartonMasterWorkspace from '@/components/CartonMasterWorkspace.vue'
import { cartonCustomerResponsibilitiesApi, emptyResponsibilities } from '@/api/cartonCustomerResponsibilities'
import { cartonMasterApi, emptyMaster, masterPaperOptions, type MasterRecord } from '@/api/cartonMaster'

import { cartonPositionsApi, type CartonLocation } from '@/api/cartonPositions'

import { computed, defineAsyncComponent, nextTick, onBeforeUnmount, reactive, ref, shallowRef, watch, type Component } from 'vue'
import axios from 'axios'
import {
  ArrowLeft,
  Bell,
  BookOpen,
  Boxes,
  Building2,
  CalendarClock,
  ClipboardCheck,
  Download,
  FileSpreadsheet,
  GitBranch,
  LayoutDashboard,
  PackageCheck,
  RefreshCw,
  Search,
  ShieldCheck,
  Upload,
  Users,
  X,
  ArrowRight,
  PackageOpen,
} from '@lucide/vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import {
  DialogRoot,
  DialogOverlay,
  DialogContent,
  DialogTitle,
  DialogDescription,
  DialogClose,
  type DateRange,
} from 'reka-ui'
import AccountMenu from '@/components/layout/AccountMenu.vue'
import NotificationCenter from '@/components/notifications/NotificationCenter.vue'
import { useSupplierPurchaseDocuments } from '@/features/carton-procurement/useSupplierPurchaseDocuments'
import { useCartonOrderAmendments } from '@/features/carton-procurement/useCartonOrderAmendments'
import { DEFAULT_CARTON_SAFETY_LEAD_DAYS, dateOffsetIso } from '@/features/carton-procurement/orderDueDates'
import { useCartonOrderFormState } from '@/features/carton-procurement/useCartonOrderFormState'
import { useCartonOrderEditor } from '@/features/carton-procurement/useCartonOrderEditor'
import { useCartonOrderLifecycle } from '@/features/carton-procurement/useCartonOrderLifecycle'
import { useWorkCenterStore } from '@/stores/workCenter'
import CartonStocktakeWorkspace from '@/components/CartonStocktakeWorkspace.vue'
import CartonInventorySummary from '@/components/CartonInventorySummary.vue'
import CartonReceiptDetail from '@/components/CartonReceiptDetail.vue'
import {
  cartonProcurementApi,
  type CartonCustomerResponse,
  type CartonCustomerSaveRequest,
  type CartonImportBatchResponse,
  type CartonImportPreviewRow,
  type CartonOrderResponse,
  type CartonScheduleOrder,
  type CartonScheduleOrderMark,
  type CartonReceiptResponse,
} from '@/api/cartonProcurement'
import {
  factoryContexts,
  getFactoryScopedRoute,
  isProductionFactoryContextId,
  type ProductionFactoryContextId,
} from '@/data/enterpriseMock'
import { cartonCustomers, type CartonOrderRow } from '@/features/carton-procurement/demoData'
import { useAppStore } from '@/stores/app'
import { useAuthStore } from '@/stores/auth'
import { getApiErrorMessage } from '@/lib/http'
import type { CartonGuideDestination } from '@/features/carton-procurement/usageGuide'

const CartonUsageGuide = defineAsyncComponent({
  loader: () => import('@/components/CartonUsageGuide.vue'),
  onError(error, _retry, fail) {
    closeUsageGuide()
    const reason = error instanceof Error && error.message.trim() ? error.message : '教程文件未能加载'
    reportActionFailure(`使用教程加载失败：${reason}。请刷新页面后重试。`)
    fail()
  },
})
const showUsageGuide = ref(false)
const usageGuideTrigger = ref<HTMLButtonElement | null>(null)
const feedbackCenter = ref<InstanceType<typeof CartonFeedbackCenter> | null>(null)
function closeUsageGuide() {
  showUsageGuide.value = false
  void nextTick(() => usageGuideTrigger.value?.focus())
}
function openUsageGuideDestination(destination: CartonGuideDestination) {
  closeUsageGuide()
  if (destination === 'opening-inventory') openInventoryPage('inventory', false, true)
  else if (destination === 'feedback') void nextTick(() => feedbackCenter.value?.openFeedback())
  else if (destination === 'supplier-receiving') {
    if (canReviewSupplierDeliveries.value) void router.push({ path: '/modules/pmc-warehouse/carton-procurement', query: { factory: selectedFactoryId.value, tab: 'receipts', receipt_page: 'supplier' } })
  } else if (destination === 'inventory') openInventoryPage('inventory')
  else if (destination === 'receipt-history') {
    openReceiptPage('HISTORY')
    setActiveTab('receipts')
  }
  else if (destination === 'receipts') {
    openReceiptPage(canReviewSupplierDeliveries.value ? 'SUPPLIER' : 'PENDING')
    setActiveTab('receipts')
  }
  else {
    if (destination === 'weekly-check') showCurrentSchedule()
    void setActiveTab(destination)
  }
}

type CartonTab = 'dashboard' | 'orders' | 'carton-marks' | 'weekly-check' | 'business-alerts' | 'receipts' | 'inventory' | 'inventory-movements' | 'inventory-summary' | 'master-data' | 'closing' | 'audit'

interface CartonTabItem {
  id: CartonTab
  label: string
  shortLabel: string
  icon: Component
}

const route = useRoute()
const router = useRouter()
const appStore = useAppStore()
const authStore = useAuthStore()

const tabs: CartonTabItem[] = [
  { id: 'dashboard', label: '工作看板', shortLabel: '工作看板', icon: LayoutDashboard },
  { id: 'orders', label: '订单管理', shortLabel: '订单管理', icon: ClipboardCheck },
  { id: 'receipts', label: '收料入库', shortLabel: '收料入库', icon: PackageCheck },
  { id: 'inventory', label: '库存管理', shortLabel: '库存管理', icon: Boxes },
  { id: 'closing', label: '月结对账', shortLabel: '月结对账', icon: FileSpreadsheet },
  { id: 'master-data', label: '基础资料', shortLabel: '基础资料', icon: Users },
  { id: 'audit', label: '操作日志', shortLabel: '操作日志', icon: GitBranch },
]
const subPages: CartonTabItem[] = [
  { id: 'carton-marks', label: '箱唛资料库', shortLabel: '箱唛资料库', icon: FileSpreadsheet },
  { id: 'weekly-check', label: '排期核对与交期提醒', shortLabel: '排期核对', icon: CalendarClock },
  { id: 'business-alerts', label: '业务排期提醒明细', shortLabel: '提醒明细', icon: Bell },
  { id: 'inventory-summary', label: '收发汇总', shortLabel: '收发汇总', icon: FileSpreadsheet },
  { id: 'inventory-movements', label: '库存流水', shortLabel: '库存流水', icon: GitBranch },
]

const validTabs = new Set<CartonTab>([...tabs, ...subPages].map((tab) => tab.id))
const selectedCustomer = ref('全部客户')
const {
  weeklyImportCustomerCode, weeklyImportScope, selectedWeeklyFileName, importingWeekly,
  weeklyImportCustomers, weeklyImportCustomer, importWeeklyFile,
  invalidateWeeklyImport, resetWeeklyBatch, clearWithdrawnWeekly,
} = useCartonWeeklyScheduleImport({
  factory: () => selectedFactoryId.value, customers: () => activeCustomers.value,
  apiConnected: () => apiConnected.value, canImport: () => canUndoScheduleImport.value,
  showSummary: () => showScheduleSummary.value, refreshSummary: () => { summaryRevision.value++ },
  refreshEvidence: refreshScheduleEvidence, clearCustomerFilter: () => { selectedCustomer.value = '全部客户' },
  clearNotice: clearActionNotice, reportFailure: reportActionFailure, reportEmpty: batch => reportEmptyImport(batch, '排期'),
  connected: () => { apiConnected.value = true }, message: value => { actionMessage.value = value },
})
const scheduleMarkRecords = ref<Record<string, CartonScheduleOrderMark>>({})
const scheduleBatchOpen = ref(false)
const scheduleBatchSelection = ref<ScheduleBatchPreview[]>([])
const expectedScheduleDraft = ref<string | null>()
let scheduleBatchOpener: HTMLElement | null = null
const payablesSearch = ref('')
const monthlySearch = ref('')
const monthlyPeriod = ref(businessTodayIso().slice(0, 7))
const monthlyCurrency = ref('CNY')
const monthlyReturnSource = ref<{ id: string; refundId?: string } | null>(null)
const closingView = ref(route.query.closing_view === 'inventory' ? 'INVENTORY' : route.query.closing_view === 'returns' ? 'RETURNS' : route.query.closing_view === 'payables' ? 'PAYABLES' : 'OVERVIEW')
const closingNavigation = [
  { id: 'OVERVIEW', label: '本月对账' }, { id: 'RETURNS', label: '退货核对' },
] as const
watch(() => route.query.closing_view, value => { closingView.value = value === 'inventory' ? 'INVENTORY' : value === 'returns' ? 'RETURNS' : value === 'payables' ? 'PAYABLES' : 'OVERVIEW' })
function selectClosingView(value: 'OVERVIEW' | 'RETURNS' | 'PAYABLES' | 'INVENTORY') {
  return router.replace({ query: { ...route.query, factory: selectedFactoryId.value, tab: 'closing', closing_view: value === 'OVERVIEW' ? undefined : value.toLowerCase() } })
}
function clearOrderFilters() {
  orderSort.value = 'DUE_ASC'
  orderPage.value = 1
  selectedCustomer.value = '全部客户'; globalSearch.value = ''; unifiedKind.value = 'ALL'; orderStatusFilter.value = 'ALL'; orderDueFilter.value = 'ALL'; collaborationFilter.value = 'ALL'; scheduleDifferenceOnly.value = false
  orderDateRange.value = { start: undefined, end: undefined }
}
function clearMovementFilters() {
  movementPage.value = 1
  selectedCustomer.value = '全部客户'; globalSearch.value = ''; inventoryMovementFilter.value = 'ALL'
  inventoryMovementDateRange.value = { start: undefined, end: undefined }
}
const globalSearch = ref('')
const stocktakeSearch = ref('')
const markSearch = ref(''), masterSearch = ref(''), returnSearch = ref('')
const activeHeaderSearch = computed({
  get: () => activeTab.value === 'inventory' && showStocktake.value ? stocktakeSearch.value
    : activeTab.value === 'carton-marks' ? markSearch.value
    : activeTab.value === 'master-data' ? masterSearch.value
    : activeTab.value === 'audit' ? auditSearch.value
    : activeTab.value === 'weekly-check' && weeklyCheckMode.value === 'HISTORY' ? historySearch.value
    : activeTab.value === 'closing' && closingView.value === 'OVERVIEW' ? monthlySearch.value
    : activeTab.value === 'closing' && closingView.value === 'RETURNS' ? returnSearch.value
    : activeTab.value === 'closing' && closingView.value === 'PAYABLES' ? payablesSearch.value : globalSearch.value,
  set: (value: string) => {
    if (activeTab.value === 'inventory' && showStocktake.value) stocktakeSearch.value = value
    else if (activeTab.value === 'carton-marks') markSearch.value = value
    else if (activeTab.value === 'master-data') masterSearch.value = value
    else if (activeTab.value === 'audit') auditSearch.value = value
    else if (activeTab.value === 'weekly-check' && weeklyCheckMode.value === 'HISTORY') historySearch.value = value
    else if (activeTab.value === 'closing' && closingView.value === 'OVERVIEW') monthlySearch.value = value
    else if (activeTab.value === 'closing' && closingView.value === 'RETURNS') returnSearch.value = value
    else if (activeTab.value === 'closing' && closingView.value === 'PAYABLES') payablesSearch.value = value
    else globalSearch.value = value
  },
})
const headerSearchPlaceholder = computed(() => activeTab.value === 'inventory' && showStocktake.value ? '搜索盘点库存：客户 / 合同 / 货号 / 纸品 / 规格...'
  : activeTab.value === 'carton-marks' ? '搜索合同 / 客户 / 货号 / 文件名...'
  : activeTab.value === 'master-data' ? '搜索客户 / 合同 / 货号 / 纸品 / 仓位...'
  : activeTab.value === 'audit' ? '搜索订单 / 单据 / 原因 / 变更内容...'
  : activeTab.value === 'inventory-summary' ? '搜索需求号 / 合同 / 货号 / 纸品 / 单据...'
  : activeTab.value === 'weekly-check' && showScheduleSummary.value ? '客户 / 合同 / 货号 / SO / PO'
  : activeTab.value === 'weekly-check' && weeklyCheckMode.value === 'HISTORY' ? '搜索文件名 / 客户...'
  : activeTab.value === 'closing' && closingView.value === 'OVERVIEW' ? '搜索对账客户 / 合同 / 货号 / 单据...'
  : activeTab.value === 'closing' && closingView.value === 'RETURNS' ? '搜索退货客户 / 合同 / 货号 / 退货单...'
  : activeTab.value === 'closing' && closingView.value === 'PAYABLES' ? '搜索往来凭证 / 摘要 / 依据...'
  : '搜索合同 / PO / 货号 / 单据...')
const initialReadMessage = '正在读取纸箱采购台账…'
const actionMessage = ref(initialReadMessage)
const actionNoticeMessage = ref('')
const actionNoticeTone = ref<'error' | 'warning' | 'success'>('error')
function reportActionFailure(message: string, tone: 'error' | 'warning' = 'error') {
  actionMessage.value = message
  actionNoticeTone.value = tone
  actionNoticeMessage.value = message
}
function clearActionNotice() { actionNoticeMessage.value = '' }
const ledgerConnected = ref(false)
const browserOnline = ref(navigator.onLine)
const apiConnected = computed({
  get: () => browserOnline.value && ledgerConnected.value,
  set: (connected: boolean) => { ledgerConnected.value = connected },
})
function updateNetworkStatus() {
  browserOnline.value = navigator.onLine
  ledgerConnected.value = false
  if (browserOnline.value) void loadBackendData(selectedFactoryId.value, { supersede: true })
}
window.addEventListener('offline', updateNetworkStatus)
window.addEventListener('online', updateNetworkStatus)
onBeforeUnmount(() => {
  window.removeEventListener('offline', updateNetworkStatus)
  window.removeEventListener('online', updateNetworkStatus)
})
const pageReadErrors = ref<Record<string, string>>({})
const backendLoading = ref(false)
const connectionBadge = computed(() => {
  if (backendLoading.value) return { text: '正在读取', tone: 'bg-slate-100 text-slate-700 ring-slate-200' }
  if (!apiConnected.value) return { text: '未连接 · 只读预览', tone: 'bg-amber-50 text-amber-700 ring-amber-200' }
  if (Object.keys(pageReadErrors.value).length) return { text: '部分资料待重试', tone: 'bg-amber-50 text-amber-700 ring-amber-200' }
  return { text: '正式台账', tone: 'bg-emerald-50 text-emerald-700 ring-emerald-200' }
})
const workCenter = useWorkCenterStore()
const scheduleToday = ref(businessTodayIso())
function refreshScheduleClock() { scheduleToday.value = businessTodayIso() }
const scheduleClockTimer = setInterval(refreshScheduleClock, 60_000)
window.addEventListener('focus', refreshScheduleClock)
document.addEventListener('visibilitychange', refreshScheduleClock)
let backendLoadGeneration = 0, backendLoadFactory = '', backendLoadWorkspace = ''
let backendAuxGeneration = 0, ledgerController: AbortController | undefined
let orderSearchTimer: ReturnType<typeof setTimeout> | undefined
const dashboardCustomersLoading = ref(false)
const customerReads = new Map<string, Promise<CartonCustomerResponse[]>>()
const orderEditorState = useCartonOrderFormState(businessTodayIso)
const {
  savingOrder, showOrderModal, supplierOrderSource, orderFeedbackMessage, orderFeedbackElement,
  editingOrderNo, copiedOrderNo, scheduleOrderSource, purchaseCheckGeneration, orderChangeReason,
  chosenMaster, historyItemSuggestions, historyItemSuggestionsLoading, historyItemSuggestionsError,
  showHistoryItemSuggestions, selectedHistoryItemSource, orderForm, editorKind, specialEditor,
} = orderEditorState
onBeforeUnmount(() => {
  backendLoadGeneration++; backendAuxGeneration++; ledgerController?.abort()
  if (orderSearchTimer) clearTimeout(orderSearchTimer)
  customerReads.clear()
  invalidateClosingRead(); disposePurchaseDocuments()
  invalidateSupplierReminders()
  clearInterval(scheduleClockTimer)
  window.removeEventListener('focus', refreshScheduleClock)
  document.removeEventListener('visibilitychange', refreshScheduleClock)
})
const selectedOrderNos = ref<string[]>([])
const orderStockActionTarget = ref<string | null>(null)
const batchAppendOpen = ref(false), demandImportOpen = ref(false), downloadingDemandTemplate = ref(false)
const demandImportFile = ref<File | null>(null), demandFileInput = ref<HTMLInputElement>()
function clearUnifiedSelection() { selectedOrderNos.value = [] }
function removeUnifiedSelection(id: string) {
  selectedOrderNos.value = selectedOrderNos.value.filter(value => `PURCHASE:${value}` !== id)
}

const undoImportTarget = ref<CartonImportBatchResponse | null>(null)
const scheduleWithdrawTarget = ref<CartonImportBatchResponse | null>(null)
const scheduleHistoryList = ref<HTMLElement | null>(null)
const undoImportReason = ref('本次导入文件有误')
const undoingImport = ref(false)
const orderDetailNo = ref('')
const orderDetailPinned = ref(false)
const openOrderMoreMenu = ref('')
const orderStatusOptions = [
  { id: 'ALL', label: '全部状态', statuses: [] },
  { id: 'FOLLOW_UP', label: '待跟进', statuses: ['DRAFT', 'CONFIRMED', 'SUBMITTED', 'PENDING_SUPPLIER', 'SENT', 'QUOTED', 'READY', 'PARTIALLY_RECEIVED'] },
  { id: 'UNLOCKED', label: '未锁定', statuses: ['DRAFT', 'CONFIRMED', 'SUBMITTED'] },
  { id: 'LOCKED', label: '已确认锁定', statuses: ['PENDING_SUPPLIER', 'SENT', 'QUOTED', 'READY'] },
  { id: 'PARTIALLY_RECEIVED', label: '部分收料', statuses: ['PARTIALLY_RECEIVED'] },
  { id: 'COMPLETED', label: '已完成', statuses: ['COMPLETED'] },
  { id: 'CANCELLED', label: '已取消', statuses: ['CANCELLED'] },
]
const collaborationOptions = [
  { id: 'ALL', label: '全部接单状态' },
  { id: 'AWAITING_ACCEPTANCE', label: '待接单（含部分接单）' },
  { id: 'ACCEPTED', label: '已接单' },
  { id: 'LATE_PROMISE', label: '承诺晚于计划' },
]
const orderStatusFilter = ref('ALL')
const scheduleDifferenceOnly = ref(false)
const collaborationFilter = ref('ALL')
const orderDueFilter = ref<'ALL' | 'OVERDUE' | 'TODAY' | 'DUE_SOON' | 'UPCOMING'>('ALL')
const orderDateRange = shallowRef<DateRange>({ start: undefined, end: undefined })
const orderSort = ref<'DUE_ASC' | 'DUE_DESC' | 'ORDER_DESC'>('DUE_ASC')
const secondaryOrderFilters = computed(() => [
  scheduleDifferenceOnly.value ? '仅看与排期有差异' : '',
  collaborationFilter.value !== 'ALL' ? `接单：${collaborationOptions.find(option => option.id === collaborationFilter.value)?.label}` : '',
  orderDateRange.value.start || orderDateRange.value.end ? `下单：${orderDateRange.value.start || '未选开始日期'} 至 ${orderDateRange.value.end || '未选结束日期'}` : '',
  orderSort.value !== 'DUE_ASC' ? `排序：${orderSort.value === 'DUE_DESC' ? '交期由远到近' : '下单日期最新'}` : '',
].filter(Boolean))
const orderPage = ref(1)
const orderPageSize = 50
const orderTotal = ref(0)
const upcomingOrderCount = ref<number | null>(null)
const orderStatistics = ref({ overdue: 0, today: 0, dueSoon: 0, pending: 0 })
const orderPageNumbers = ref<string[]>([])
const orderPageCount = computed(() => Math.max(1, Math.ceil(orderTotal.value / orderPageSize)))

const {
  supplierChangeTasksRef, supplierChangeOpen, supplierChangeShowClosed, supplierNoticeFilter,
  supplierChangeState, promiseChangeLoading, promiseChangeError, promiseAcking, promiseNoticeTotal,
  promiseNoticeMore, promiseLate, promiseNotices, supplierNoticeChips, supplierTaskFilter,
  supplierNoticeCount, openSupplierNotices, supplierChangeCountLabel, loadPromiseChanges,
  acknowledgePromise, supplierChangeContext, supplierChangePendingHandler, supplierReminderRoute,
  dashboardAuxReady, pendingSupplierReminders, supplierReminderTotal, supplierReminderLoading,
  supplierReminderError, loadSupplierReminders, watchSupplierChangeContext, watchDashboardSupplierNotices,
  enableDashboardSupplierNotices, refreshDashboardSupplierNotices, invalidateSupplierReminders,
} = useCartonDashboardSupplierNotices({
  factory: () => selectedFactoryId.value, viewer: () => specialViewerKey.value,
  user: () => authStore.currentUser?.id, authorization: () => authStore.authorizationVersion,
  employmentEpoch: () => authStore.currentUser?.identity?.employment_epoch,
  tab: () => activeTab.value, responsibilityScope: () => customerViewScope.value,
  canReadCarton: () => canReadRegularCarton.value, canReviewSupplierDeliveries: () => canReviewSupplierDeliveries.value,
  bellViewer: () => workCenter.bell?.context.viewer_key, bellDate: () => workCenter.bell?.health.as_of,
  reportFailure: reportActionFailure,
})
const showCustomerModal = ref(false)
const customerCreatedFromOrder = ref(false)
const customerEditError = ref('')
let customerEditGeneration = 0
const savingCustomer = ref(false)
const editingCustomerId = ref('')
const receiptPage = ref<'PENDING' | 'SUPPLIER' | 'HISTORY'>(route.query.receipt_page === 'pending' ? 'PENDING' : route.query.receipt_page === 'history' ? 'HISTORY' : 'SUPPLIER')
const receiptHistoryStartsPending = ref(false)
const receiptNavigation = ref<HTMLElement | null>(null)
watch(() => route.query.receipt_page, page => { receiptPage.value = page === 'pending' ? 'PENDING' : page === 'history' ? 'HISTORY' : 'SUPPLIER' })
const quickAssetRefresh = ref(0)
const canReadMarks = computed(() => ['pmc-warehouse', 'carton', 'qa', 'qc'].some(d => authStore.can('carton_mark:read', selectedFactoryId.value, d)))
const canReadQuickAssets = computed(() => (['pmc-warehouse', 'carton'] as const).some(d => canQuickAsset(authStore, selectedFactoryId.value, d, 'read')))
const canReadAnyMarks = computed(() => canReadMarks.value || canReadQuickAssets.value)
async function openReceiptPage(page: typeof receiptPage.value, blockedOrderNos: string[] = []) {
  if (!canLeaveCarton()) return
  const previousSearch = globalSearch.value, previousCustomer = selectedCustomer.value
  const previousPendingFilter = receiptHistoryStartsPending.value
  receiptHistoryStartsPending.value = blockedOrderNos.length > 0
  if (receiptHistoryStartsPending.value) {
    globalSearch.value = blockedOrderNos.length === 1 ? blockedOrderNos[0]! : ''
    selectedCustomer.value = '全部客户'
  }
  const failure = await router.replace({ query: { ...route.query, receipt_page: page === 'SUPPLIER' ? 'supplier' : page === 'HISTORY' ? 'history' : 'pending', shipment: undefined, shipment_ids: undefined } })
  if (failure) {
    globalSearch.value = previousSearch; selectedCustomer.value = previousCustomer
    receiptHistoryStartsPending.value = previousPendingFilter
    return
  }
  receiptPage.value = page
  closeReceiptDetails()
  if (blockedOrderNos.length) {
    await nextTick()
    receiptNavigation.value?.querySelector<HTMLButtonElement>('[aria-current="page"]')?.focus()
  }
}
watch(receiptPage, page => { if (page !== 'HISTORY') receiptHistoryStartsPending.value = false })
const receiptForm = useCartonReceiptForm({
  factory: () => selectedFactoryId.value, viewer: () => specialViewerKey.value,
  receiptPage, activeCustomers: () => activeCustomers.value, orders: () => orderRecords.value,
  stockLocations: () => inventoryLocations.value,
  businessIdentity, businessToday: businessTodayIso, search: globalSearch, actionMessage,
  notifyPosted: message => { actionNoticeTone.value = 'success'; actionNoticeMessage.value = message },
  refreshAfterSavedAction, reportActionFailure,
})
const {
  receiptFeedbackMessage, receiptFeedbackTone, manualDeliveryNoteInput, manualDeliveryDateInput,
  manualAcceptanceDateInput, receiptEntryMode, receiptOrderSort, showReceiptDialog,
  receiptDialogTrigger, manualReceiptOrderNos, expandedReceiptSources,
  manualReceiptDialogSources, receiptContractKey, receiptBusinessKind,
  receiptDueCalendarValue, receiptPlannedDueFrom, receiptPlannedDueTo, receiptFileInput,
  selectedReceiptFileName, importingReceipt, deletingReceiptImport, savingReceipt, confirmingReceipt,
  receiptBatchId, receiptImportBatch, receiptImportRows, receiptDeliveryNoteNo, receiptDeliveryDate,
  receiptAcceptanceDate, currentReceipt, legacyReceiptCorrection, receiptRecords,
  receiptCorrectionNote, receiptLines, selectedReceiptLines, manualReceiptDialogSelection,
  receiptDialogRows, receiptLocations, receiptLocationsLoading, receiptLocationsError,
  availableReceiptLocations, receiptDialogLocations, loadReceiptLocations, visibleReceiptLines,
  manualReceiptOrders, fullyReservedReceiptOrders,
  manualReceiptSelection, usesWarehouseReceipt, selectedManualReceiptOrders,
  receiptLineEffectiveQuantity, derivedManualReceipt, receiptLineGrossQuantity, receiptEffectiveLabel,
  receiptQuantityLabel, manualReceiptWillCompleteOrder, receiptConfirmButtonLabel, applyReceiptImport,
  selectAllImportedArrival, removeAdHocReceiptLine, receiptReplacementOptions,
  receiptReplacementNeedsReview, freeReplacement, hasExplicitZeroReceiptPrice,
  clearReceiptZeroPriceChoice, changeReceiptReplacement, saveReceiptFeedback, confirmCurrentReceipt,
  splitReceiptConfirmation, invalidateReceiptLocations, resetWarehouseSubmission,
} = receiptForm
const {
  scheduleRulesOpen, weeklyCheckMode, showScheduleSummary, summaryRevision, summaryInitialCustomer,
  summarySearchSubmit, previewScheduleSource, scheduleSummaryLocation, showCurrentSchedule,
  openWeeklyPage, leaveLegacyScheduleLink, openDashboardSchedule, locateScheduleSummary,
  openScheduleSource,
} = useCartonScheduleNavigation({
  factory: () => selectedFactoryId.value, viewer: () => specialViewerKey.value,
  active: () => activeTab.value === 'weekly-check', canLeave: canLeaveCarton,
  navigate: () => setActiveTab('weekly-check'), closeOrderDetails,
  dashboardCustomer: () => selectedCustomer.value === '全部客户' ? '' :
    customerRecords.value.find(row => row.factory_id === selectedFactoryId.value && row.customer_name === selectedCustomer.value)?.customer_code ?? '',
  clearLegacyLink: () => router.replace({ query: { ...route.query, schedule_view: undefined } }),
  clearSearch: () => { globalSearch.value = '' },
})
const {
  inspectionFileInput, selectedInspectionFileName, inspectionAdvanceDays, importingInspection,
  scheduleHistoryLoading, scheduleHistoryError, importDetailLoading, importDetailError,
  visibleInspectionChecks, inspectionPage, inspectionPageCount, pagedInspectionChecks,
  loadScheduleHistory, resetInspection, invalidateInspection, clearWithdrawnInspection,
  triggerInspectionImport, handleInspectionFile,
} = useCartonInspectionSchedule({
  factory: () => selectedFactoryId.value, viewer: () => specialViewerKey.value,
  active: () => activeTab.value === 'weekly-check' && weeklyCheckMode.value === 'INSPECTION_REMINDER',
  modeActive: () => weeklyCheckMode.value === 'INSPECTION_REMINDER',
  matchesCustomer, includesSearch, clearNotice: clearActionNotice, reportFailure: reportActionFailure,
  reportEmpty: batch => reportEmptyImport(batch, '查货合同'),
  connected: () => { apiConnected.value = true },
  message: value => { actionMessage.value = value },
})
const {
  HISTORY_PAGE_SIZE, historyItems, historyTotal, historyPage, historyLoading, historyError, historyType,
  historyStatus, historyDateFrom, historyDateTo, historySearch, historyCustomer,
  historyCustomerOptionsError, historyTypeOptions, historyStatusOptions, historyTypeLabel,
  historyDateInvalid, historyPageCount, latestScheduleHint, historyCustomerOptions, loadHistory,
  refreshHistoryCustomerOptions, openHistoryBatch, goHistoryPage, historyReviewCount, historyAsOf,
  resetHistory, invalidateHistory, watchHistoryFilters,
} = useCartonScheduleHistory({
  factory: () => selectedFactoryId.value, user: () => authStore.currentUser?.id,
  viewer: () => specialViewerKey.value, authorization: () => authStore.authorizationVersion,
  historySelected: () => weeklyCheckMode.value === 'HISTORY',
  active: () => activeTab.value === 'weekly-check' && weeklyCheckMode.value === 'HISTORY',
  customers: () => customerRecords.value,
  openSource: batchId => { previewScheduleSource.value = { batch_id: batchId } },
})
const showInventoryImport = ref(false)
const showStocktake = ref(false)
const stocktakeSourceId = ref('')
const stocktakePrefill = ref<string[]>()
const stocktakeWorkspace = ref<InstanceType<typeof CartonStocktakeWorkspace> | null>(null)
const openingInventoryWorkspace = ref<InstanceType<typeof CartonOpeningInventoryImport> | null>(null)
const {
  showInventoryOperation, showInventoryRelocation, relocationTarget, relocationLocation,
  relocationQuantity, inventoryPaperType, inventoryUnit, inventoryBusinessKind, inventoryKindLabels,
  inventoryPaperOptions, inventoryUnitOptions, warehouseFilter, locationFilter, outboundWorkshop,
  bulkWorkshops, outboundKind, inventoryReturnDate, returnSuppliers, returnDocuments, outboundKinds, relocationNote, relocationBusy,
  relocationFeedback, inventoryBulkMode, inventoryBulkQuantities, inventoryTargetId,
  inventoryOperationQuantity, inventoryOperationDocumentNo, inventoryOutboundReasons,
  inventoryOperationReason, selectedInventoryTargetIds, inventoryBalanceSort,
  inventoryBalanceDateRange, inventoryBalanceDateFrom, inventoryBalanceDateTo, inventoryOperationBusy,
  inventoryOperationFeedback, reversingMovementId, reversalReason, reversalBusy, localMovements,
  localInventoryBalances, inventoryOrderLines, inventoryBalanceLatestDocumentNo, inventoryBalances,
  hasInventoryBalanceFilters, selectedInventoryBalances, selectedInventoryBalance, inventoryQuantity,
  inventoryQuantityNotes, showInventoryMoney, outboundMoneySummary,
  mapMovement, mapInventoryBalance, toggleVisibleInventoryBalances, clearInventoryBalanceFilters,
  openingInventoryImported, openInventoryRelocation, submitInventoryRelocation, mobileIssueEditor,
  mobileIssuePhotoOpen, mobileIssueRequested, toggleMobileIssuePosition, removeMobileIssuePosition,
  openInventoryOperation, applyMobileIssuePhoto, clearMobileIssueSelection, setInventoryDialogOpen,
  restoreInventoryFocus, focusMobileIssue, selectInventoryTarget, refreshInventoryLedger,
  submitInventoryOperation, submitBulkInventoryOutbound, bulkOutboundRemaining, movementCanReverse,
  openInventoryReversal, confirmInventoryReversal,
} = useCartonInventoryWorkspace({
  factory: () => selectedFactoryId.value,
  connected: apiConnected,
  canWrite: () => canWriteCartonInventory.value,
  orders: () => orderRecords.value,
  customer: selectedCustomer,
  search: globalSearch,
  matchesCustomer, includesSearch,
  mobileWorkspace: () => mobileWorkspace.value,
  mobileIssueReady: () => mobileIssueReady.value,
  businessToday: businessTodayIso,
  formatNumber, actionMessage, clearActionNotice, reportActionFailure,
  reload: factory => loadBackendData(factory, { supersede: true }),
})
const inventoryLocations = ref<CartonLocation[]>([])
const masterWorkspace = ref(emptyMaster())
const masterSection = ref('SETTINGS')
const masterLoaded = ref(false), masterError = ref('')
const scheduleRuleRecords = ref<MasterRecord[]>([])
const workshops = computed(() => masterWorkspace.value.records.filter(r => r.kind === 'WORKSHOP' && r.status === 'ACTIVE'))
const responsibilities = ref(emptyResponsibilities()), responsibilityError = ref(''), responsibilityLoading = ref(false)
const customerViewScope = ref<'OWN' | 'ALL'>('OWN')
const receiptViewScope = 'ALL' as const
let responsibilityGeneration = 0
onBeforeUnmount(() => { responsibilityGeneration++ })
async function refreshResponsibilities() {
  if (specialOnlyAccess.value) { responsibilityGeneration++; responsibilityLoading.value = false; responsibilityError.value = ''; return }
  const generation = ++responsibilityGeneration, factory = selectedFactoryId.value
  responsibilityLoading.value = true
  try {
    const result = await cartonCustomerResponsibilitiesApi.get(factory, undefined, true)
    if (generation === responsibilityGeneration && factory === selectedFactoryId.value) { responsibilities.value = result; responsibilityError.value = '' }
  } catch (cause) {
    if (generation === responsibilityGeneration && factory === selectedFactoryId.value) { responsibilities.value = emptyResponsibilities(); responsibilityError.value = getApiErrorMessage(cause) }
  } finally {
    if (generation === responsibilityGeneration) responsibilityLoading.value = false
  }
}
function refreshOpenOrderResponsibilities() {
  if (showOrderModal.value && document.visibilityState !== 'hidden') void refreshResponsibilities()
}
window.addEventListener('focus', refreshOpenOrderResponsibilities)
document.addEventListener('visibilitychange', refreshOpenOrderResponsibilities)
onBeforeUnmount(() => {
  window.removeEventListener('focus', refreshOpenOrderResponsibilities)
  document.removeEventListener('visibilitychange', refreshOpenOrderResponsibilities)
})
function responsibleForCustomer(code: string) { return responsibilities.value.unrestricted || responsibilities.value.own_customer_codes.includes(code)
  || (Array.isArray(responsibilities.value.blocked_customer_codes) && !responsibilities.value.blocked_customer_codes.includes(code)) }
function responsibleForOrder(number: string) { const row = orderRecords.value.find(order => order.order_no === number); return !!row && responsibleForCustomer(row.customer_code) }
function responsibleForReceipt(receipt: CartonReceiptResponse) { return receipt.lines.every(line => responsibleForCustomer(line.customer_code)) }
function canOperateReceipt(receipt: CartonReceiptResponse) { return receipt.factory_id === selectedFactoryId.value && canReviewSupplierDeliveries.value }
const orderCustomers = computed(() => customerRecords.value.filter(customer => responsibleForCustomer(customer.customer_code)))
let masterGeneration = 0
async function refreshMaster() {
  void refreshResponsibilities()
  const generation = ++masterGeneration
  const factory = selectedFactoryId.value
  try {
    const data = await cartonMasterApi.get(factory)
    if (factory !== selectedFactoryId.value || generation !== masterGeneration) return
    masterWorkspace.value = data; masterLoaded.value = true; masterError.value = ''
  } catch (e) { if (factory === selectedFactoryId.value && generation === masterGeneration) { masterLoaded.value = false; masterError.value = getApiErrorMessage(e) } }
}
async function masterChanged() { await refreshMaster(); await refreshLocations(); await refreshResponsibilities() }
function formOuterCount() { return outerCount(orderForm.materials.map(l=>({packaging_type:l.packagingType,usage_quantity:l.unitsPerCarton,quantity_rule:l.quantityRule}))) }
const packScoped = computed(()=>packagingScoped(selectedFactoryId.value) && !specialEditor.value)
function applyMaster(row: MasterRecord) {
  if (editingOrderStructureLocked.value) return
  if (packScoped.value) {
    if (row.status!=='ACTIVE'||(orderForm.itemNo.trim() && row.code!==orderForm.itemNo.trim())) { reportActionFailure('请选择本厂完整货号的启用包装');return }
    const count=formOuterCount(), candidate=outerCount(row.data.lines||[])
    if (candidate===null || (count!==null && count!==candidate)) { reportActionFailure('本次外箱装数与所选资料不同，请核对后重新选择');return }
    orderForm.itemNo=row.code
    if (!orderForm.productName.trim()) orderForm.productName=row.data.product_name||''
    if (orderForm.materials.some(l=>l.paperQuality.trim()||l.specification.trim()||l.unitPrice>0||l.note.trim()||l.processNote?.trim()||l.netWeight !== undefined && l.netWeight!==''||l.grossWeight!==undefined && l.grossWeight!=='')) {
      chosenMaster.value=row;orderForm.masterConfigAction=''
      reportActionFailure('现有手填纸品已保留，已选择原资料；请逐行核对差异后选择处理方式。','warning')
      return
    }
    orderForm.masterConfigAction=''
  } else { orderForm.itemNo = row.code; orderForm.productName = row.data.product_name || '' }
  const loaded: typeof orderForm.materials = (row.data.lines || []).map((l, i) => ({
    id: `MASTER-${row.id}-${i}`, packagingType: l.packaging_type, paperQuality: l.paper_quality,
    specification: l.specification, dimensionUnit: l.dimension_unit, unit: l.unit,
    quantityRule: reusableQuantityRule(l.quantity_rule), unitsPerCarton: l.usage_quantity == null ? '' as const : Number(l.usage_quantity), unitPrice: 0, currency: 'CNY', priceSource: 'manual', note: '',
    processNote: l.process_note,
    netWeight: l.net_weight_kg == null ? '' as const : Number(l.net_weight_kg),
    grossWeight: l.gross_weight_kg == null ? '' as const : Number(l.gross_weight_kg),
  }))
  if (packScoped.value && scheduleOrderSource.value) {
    const required = schedulePacking(scheduleOrderSource.value.row)
    if (required) {
      const kind = (type:string) => ['外箱','普通箱','半翼箱'].includes(type)?'外箱':type
      const slots: typeof orderForm.materials = Object.entries(required).map(([type,count],index)=>{
        const existing=orderForm.materials.find(l=>kind(l.packagingType)===type && l.quantityRule?.mode!=='PER_CARTON')
        return existing ? {...existing,unitsPerCarton:count} : {
          id:'FORM-REQUIRED-'+index,packagingType:type,paperQuality:'',specification:'',unitsPerCarton:count,
          unit:'个',dimensionUnit:newPaperDimensionUnit.value,unitPrice:0,currency:'CNY',priceSource:'manual',note:'',
        }
      })
      for (const line of loaded) {
        const amount=required[kind(line.packagingType)]
        if (amount!==undefined && line.quantityRule?.mode!=='PER_CARTON') line.unitsPerCarton=amount
      }
      const complete = keepRequiredBoxes(loaded, slots, l=>l.packagingType, l=>l.quantityRule?.mode==='PER_CARTON')
      orderForm.materials.splice(0,orderForm.materials.length,...complete)
    } else orderForm.materials.splice(0,orderForm.materials.length,...loaded)
  } else orderForm.materials.splice(0,orderForm.materials.length,...loaded)
  chosenMaster.value = row
}
let autoPackKey = ''
watch([showOrderModal, masterLoaded, () => orderForm.itemNo, () => formOuterCount(), scheduleOrderSource], () => {
  if(!showOrderModal.value||!masterLoaded.value||!packScoped.value||editingOrderNo.value||chosenMaster.value||orderForm.masterConfigAction) return
  if(orderForm.materials.some(l=>l.paperQuality.trim()||l.specification.trim()||l.unitPrice>0||l.note.trim())) return
  const key=JSON.stringify([selectedFactoryId.value,orderForm.itemNo,formOuterCount(),scheduleOrderSource.value?.batchId,scheduleOrderSource.value?.row.source_row])
  if(autoPackKey===key)return
  const matches=exactPackaging(masterWorkspace.value.records,orderForm.itemNo,formOuterCount())
  if(matches.length===1){autoPackKey=key;applyMaster(matches[0]!)}
},{flush:'post'})
watch(showOrderModal,open=>{if(!open)autoPackKey=''})
function orderFromMaster(row: MasterRecord) { if (apiConnected.value && prepareOrderFromSource()) { showOrderModal.value = true; applyMaster(row) } }
async function refreshLocations() {
  const factory = selectedFactoryId.value
  const rows = await cartonPositionsApi.locations(factory)
  if (factory === selectedFactoryId.value) inventoryLocations.value = rows
}
function usageLabel(orderNo: string) { return orderRecords.value.find(row => row.order_no === orderNo)?.usage_status_label || '未入库' }

function supplierAcceptance(orderNo: string) {
  return orderRecords.value.find(row => row.order_no === orderNo)?.supplier_acceptance
}

function showSupplierAcceptanceInLedger(orderNo: string) {
  const status = supplierAcceptance(orderNo)?.status
  return status !== 'NOT_REQUIRED'
}

function supplierAcceptanceTone(orderNo: string) {
  const status = supplierAcceptance(orderNo)?.status
  if (status === 'ACCEPTED') return 'bg-emerald-50 text-emerald-700 ring-emerald-200'
  if (status === 'PARTIAL') return 'bg-sky-50 text-sky-700 ring-sky-200'
  if (status === 'PENDING' || status === 'PENDING_CHANGE') return 'bg-amber-50 text-amber-800 ring-amber-200'
  return 'bg-slate-50 text-slate-500 ring-slate-200'
}

function supplierAcceptanceShortLabel(orderNo: string) {
  const label = supplierAcceptance(orderNo)?.label || '接单状态待同步'
  if (label === '未下单已取消，无需通知供应商') return '未下单已取消'
  if (label === '取消通知待供应商确认') return '取消待确认'
  return label
}

function supplierAcceptanceDescription(orderNo: string) {
  const acceptance = supplierAcceptance(orderNo)
  if (!acceptance) return '接单状态待同步，请刷新订单台账。'
  if (acceptance.status === 'PENDING_CHANGE') return '订单已变更；生成变更采购单后，需要供应商重新确认。'
  if (acceptance.status === 'NOT_ISSUED') return '发送给供应商后，供应商可以确认接单。'
  if (acceptance.status === 'CANCELLED') return acceptance.label || '订单已取消。'
  if (acceptance.status === 'NOT_REQUIRED') return acceptance.label
  const parts = [acceptance.document_no, `已接单 ${acceptance.accepted_line_count}/${acceptance.total_line_count} 项纸品`]
  if (acceptance.accepted_at) {
    const acceptedAt = new Date(acceptance.accepted_at)
    if (Number.isFinite(acceptedAt.getTime())) parts.push(`最近接单：${acceptedAt.toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai', hour12: false })}`)
  }
  return parts.filter(Boolean).join(' · ')
}

const inventoryMovementFilter = ref<'ALL' | 'WORKSHOP_RETURN' | 'INBOUND' | 'OUTBOUND' | 'ADJUSTMENT' | 'REVERSAL'>('ALL')
const inventoryMovementDateRange = shallowRef<DateRange>({ start: undefined, end: undefined })
const inventoryDateFrom = computed(() => inventoryMovementDateRange.value.start?.toString() ?? '')
const inventoryDateTo = computed(() => inventoryMovementDateRange.value.end?.toString() ?? '')
const {
  receiptHistoryStatus, receiptHistoryDateField, receiptHistorySort,
  disposeSupplierReceiptReversalOnUnmount, openSupplierReceiptReversal, receiptHistoryDateRange,
  receiptDetailTarget, receiptDetailPinned, receiptCorrectionTarget, receiptCorrectionReason,
  receiptCorrectionError, receiptCorrectionBusy, clearReceiptHistoryFilters, showReceiptDetails,
  disposeMonthlyReceiptOnUnmount, openMonthlyReceipt, openMonthlyReturn, watchReceiptClosingView,
  watchReceiptClosingScope, closeReceiptDetails, continueReceiptDetails, watchReceiptDetailFilters,
  openReceiptCorrection, openReceiptHistoryDocument, confirmReceiptCorrection,
  watchReceiptCorrectionScope,
} = useCartonReceiptHistory({
  form: receiptForm,
  factory: () => selectedFactoryId.value, viewer: () => specialViewerKey.value, scope: receiptViewScope,
  canRead: () => canReadRegularCarton.value, canCorrect: () => canCorrectReceipt.value,
  canOperate: receipt => canOperateReceipt(receipt),
  activeTab: () => activeTab.value, closingView: () => closingView.value,
  openReturns: () => selectClosingView('RETURNS'), returnSource: monthlyReturnSource, monthlySearch,
  page: receiptPage, customer: selectedCustomer, search: globalSearch,
  orders: () => orderRecords.value,
  updateReceiptReferences: (orders, locations) => {
    orderRecords.value = orders
    localOrders.splice(0, localOrders.length, ...orders.map(mapOrder))
    inventoryLocations.value = locations
  },
  customerPoForLine: id => customerPoForLine(id),
  dimensionUnitForLine: id => inventoryOrderLines.value.get(id)?.dimension_unit,
  matchesCustomer, includesSearch, refreshSupplier: () => supplierReceivingRef.value?.refresh(),
  refreshAfterSavedAction: (message, factory) => refreshAfterSavedAction(message, factory),
  reportActionFailure,
})
const supplierReceivingRef = ref<{ shipmentForReceipt?: (id: string) => PortalShipment | undefined; refresh: () => Promise<void>; saving?: boolean; resumeOrderSource?: (source: SupplierOrderSource, orderId?: string) => Promise<boolean> } | null>(null)
const correctionShipment = computed(() => receiptCorrectionTarget.value
  ? supplierReceivingRef.value?.shipmentForReceipt?.(receiptCorrectionTarget.value.id) : undefined)
const retainedReceiptQuantity = computed(() => correctionShipment.value && receiptCorrectionTarget.value
  ? retainedReceipts(correctionShipment.value, receiptCorrectionTarget.value.id) : '')
disposeSupplierReceiptReversalOnUnmount()
const {
  closingQueryPeriod, closingStatusFilter, closingPeriod, closingBusyId, closingDecision,
  closingDecisionReason, closingDecisionError, localClosings, closingRecords, pricingTarget, pricingGain, priceInput,
  pricingAmount, pricingZeroConfirmed, pricingReason, pricingFeedback, pricingBusy, visibleClosings,
  mapClosing, generateClosingSnapshot, closingRecord, closingQuantityText, closingButtonLabel,
  closingButtonHint, closingButtonDisabled, openClosingDecision, confirmClosingDecision,
  openPriceConfirmation, confirmClosingPrice, advanceClosing, invalidateClosingRead,
} = useCartonMonthClosing({
  factory: () => selectedFactoryId.value,
  viewer: () => specialViewerKey.value,
  connected: apiConnected,
  canFinalize: () => canFinalizeClosing.value,
  canManagePrices: () => canManageClosingPrices.value,
  canManage: () => authStore.can('carton_procurement:closing_manage'),
  businessToday: businessTodayIso, offsetDate: dateOffsetIso, matchesCustomer, includesSearch,
  invalidateInventory: () => { inventoryReportRefreshKey.value++ },
  actionMessage, reportActionFailure,
})
const canFinalizeClosing = computed(() => apiConnected.value && authStore.can('carton_procurement:closing_manage')
  && authStore.can('carton_procurement:order_adjust'))
const inventoryReportRefreshKey = ref(0)
const {
  auditRecords, auditSearch, auditEventFilter, auditActorFilter, auditDateFrom, auditDateTo, auditPage,
  auditTotal, auditSort, auditLoading, auditError, auditDetails, auditDetailErrors, auditDetailBusy,
  expandAudit, loadAuditPage, auditEventOptions, auditActorOptions, visibleAuditRecords, hasAuditFilters,
  auditEventLabel, auditEntityLabel, clearAuditFilters, auditDetailSummary, watchAuditPage,
  resetAuditScope, invalidateAudit,
} = useCartonAuditLog({
  factory: () => selectedFactoryId.value, user: () => authStore.currentUser?.id,
  tab: () => activeTab.value, orderNumber: id => orderRecords.value.find(order => order.id === id)?.order_no,
})
const localOrders = reactive<CartonOrderRow[]>([])

const inventoryReadPending = computed(() => backendLoading.value && !localInventoryBalances.length && !pageReadErrors.value['实时库存'])
const customerRecords = ref<CartonCustomerResponse[]>([])
const correctionOrderNo = ref('')
const orderRecords = ref<CartonOrderResponse[]>([])
function openLatePromiseOrders() { collaborationFilter.value = 'LATE_PROMISE'; setActiveTab('orders') }
function openFollowUpOrders() {
  unifiedKind.value = 'ALL'
  orderStatusFilter.value = 'FOLLOW_UP'
  collaborationFilter.value = 'ALL'; scheduleDifferenceOnly.value = false
  orderDueFilter.value = 'ALL'
  orderDateRange.value = { start: undefined, end: undefined }
  orderPage.value = 1
  setActiveTab('orders')
}
const openPromiseOrder = (orderNo: string) => { setActiveTab('orders'); openOrderDetails(orderNo) }
function materialCorrectionEntry(number: string) {
  const order = orderRecords.value.find(row => row.order_no === number)
  return !!order && canAdjustSubmittedOrders.value && responsibleForOrder(number) && ['PENDING_SUPPLIER', 'PARTIALLY_RECEIVED', 'COMPLETED'].includes(order.status)
}
function heldMaterialCorrection(number: string) {
  return orderRecords.value.find(row => row.order_no === number)?.material_corrections?.find(row => ['PENDING', 'RETURNED'].includes(row.status))
}
const scheduleOrderRecords = shallowRef<CartonScheduleOrder[]>([])
let scheduleEvidenceGeneration = 0
let scheduleDetailGeneration = 0
const scheduleMatchingOrders = computed(() => ['weekly-check', 'dashboard', 'business-alerts'].includes(activeTab.value) ? scheduleOrderRecords.value : orderRecords.value)

function customerPoForOrder(orderNo: string) {
  return orderRecords.value.find(order => order.order_no === orderNo)?.customer_po || ''
}
const customerPoByLine = computed(() => {
  const result = new Map<string, string>()
  for (const order of orderRecords.value) {
    for (const line of order.lines) result.set(line.id, order.customer_po || '')
    for (const plan of order.split_records ?? []) for (const target of plan.targets) {
      for (const line of target.lines) result.set(line.target_line_id, target.customer_po)
    }
  }
  return result
})
function customerPoForLine(lineId: string) {
  return customerPoByLine.value.get(lineId) || ''
}
const mobileIssuePositions = computed(() => localInventoryBalances.map(row => ({
  ...row, customerPo: customerPoForLine(row.orderLineId || ''),
})))

const confirmCustomerDelete = ref(false)
watch(showCustomerModal, () => { confirmCustomerDelete.value = false })
const editingBusinessCustomer = computed(() => customerRecords.value.find(c => c.id === editingCustomerId.value && c.factory_id === selectedFactoryId.value))
const customerForm = reactive<CartonCustomerSaveRequest>({
  factory_id: '',
  customer_code: '',
  customer_name: '',
  country_region: '',
  contact_name: '',
  contact_phone: '',
  note: '',
  status: 'ACTIVE',
})

function demoCustomers(factoryId: string): CartonCustomerResponse[] {
  return cartonCustomers.filter((name) => name !== '全部客户').map((name) => ({
    id: `DEMO-${factoryId}-${name}`,
    factory_id: factoryId,
    customer_code: ({ Dickie: 'DICKIE', '360': '360', 施信: 'SHIXIN', BuzzBee: 'BUZZBEE' } as Record<string, string>)[name] ?? name.toUpperCase(),
    customer_name: name,
    country_region: '',
    contact_name: '',
    contact_phone: '',
    note: '只读演示客户',
    status: 'ACTIVE',
    revision: 1,
    created_by: 'demo',
    created_by_name: '演示数据',
    updated_by: 'demo',
    updated_by_name: '演示数据',
    created_at: '',
    updated_at: '',
  }))
}

const selectedFactoryId = computed<ProductionFactoryContextId>(() => {
  const routeFactory = route.query.factory
  if (typeof routeFactory === 'string' && isProductionFactoryContextId(routeFactory)) {
    return routeFactory
  }

  return isProductionFactoryContextId(appStore.activeProductionFactory.id)
    ? appStore.activeProductionFactory.id
    : 'huaxing'
})

const activeFactory = computed(() =>
  factoryContexts.find((factory) => factory.id === selectedFactoryId.value)
  ?? factoryContexts.find((factory) => factory.id === 'huaxing')!,
)
const canIssuePurchaseOrders = computed(() =>
  authStore.can('carton_procurement:order_write', selectedFactoryId.value, 'carton')
  || authStore.can('carton_procurement:order_write', selectedFactoryId.value, 'pmc-warehouse'),
)
const canReadRegularCarton = computed(() => ['carton', 'pmc-warehouse'].some(department => authStore.can('carton_procurement:read', selectedFactoryId.value, department)))
const businessInboxRecipient = computed(() => authStore.can('customer_order:inbox_read', selectedFactoryId.value, 'pmc-warehouse')
  ? 'pmc' : authStore.can('customer_order:inbox_read', selectedFactoryId.value, 'warehouse') ? 'warehouse' : '')
const specialOnlyAccess = computed(() => !canReadRegularCarton.value && ['carton', 'pmc-warehouse'].some(department => authStore.can('carton_procurement:special_request_submit', selectedFactoryId.value, department)))
const unifiedKind = ref('ALL')
const unifiedEntries = ref<UnifiedOrderEntry[]>([])
const canCreateSpecial = ref(false)
const newOrderKind = ref<'PURCHASE' | 'SAMPLE' | 'WORKSHOP_MISC'>('PURCHASE')
const newOrderEntryOpen = ref(false)
const orderImportMenuOpen = ref(false)
const orderImportTrigger = ref<HTMLButtonElement | null>(null)
const orderImportKind = ref<'' | 'DEMAND' | 'REGULAR' | 'OPENING'>('')
const newImportMode = ref<ImportMode>('SPECIAL')
function restoreOrderImportFocus(event: Event) {
  event.preventDefault()
  void nextTick(() => {
    if (!demandImportOpen.value) orderImportTrigger.value?.focus()
  })
}
watch([selectedFactoryId, () => authStore.currentUser?.id, () => authStore.authorizationVersion, () => route.query.tab], () => {
  newOrderEntryOpen.value = false; orderImportMenuOpen.value = false; orderImportKind.value = ''
})
function openOrderImport(kind: 'DEMAND' | 'REGULAR' | 'OPENING') {
  if (!apiConnected.value || (kind === 'OPENING' && !canIssuePurchaseOrders.value)) return
  orderImportMenuOpen.value = false
  if (kind === 'REGULAR' || kind === 'DEMAND') newImportMode.value = kind === 'REGULAR' ? 'REGULAR' : 'SPECIAL'
  orderImportKind.value = kind
}
function finishOpeningPurchases(count: number, factory: ProductionFactoryContextId) {
  orderImportKind.value = ''
  const message = count ? `已导入 ${count} 张在途采购期初单。` : '这份在途采购期初已导入，请在台账核对原采购单。'
  void refreshAfterSavedAction(message, factory)
}
function startNewOrder(kind: 'PURCHASE' | 'SAMPLE' | 'WORKSHOP_MISC') {
  if (!apiConnected.value) return
  newOrderEntryOpen.value = false
  newOrderKind.value = kind
  createUnifiedOrder()
}
const specialDetailId = ref(typeof route.query.special_request === 'string' ? route.query.special_request : '')
const specialPreviewRequest = ref<SpecialRequest | null>(null)
const specialDialogOpen = computed({
  get: () => Boolean(specialDetailId.value),
  set: open => {
    if (open) return
    specialDetailId.value = ''
    void router.replace({ query: { ...route.query, special_request: undefined, order_kind: undefined } })
  },
})
watch(() => route.query.special_request, id => { specialDetailId.value = typeof id === 'string' ? id : '' })
watch([selectedFactoryId, () => authStore.currentUser?.id, () => authStore.authorizationVersion], () => { unifiedEntries.value = []; specialDetailId.value = ''; canCreateSpecial.value = false; clearUnifiedSelection() }, { flush: 'sync' })
function createUnifiedOrder() {
  const kind = newOrderKind.value
  if (kind === 'PURCHASE' ? !canIssuePurchaseOrders.value : !canCreateSpecial.value) return
  openOrderModal(kind === 'PURCHASE' ? 'REGULAR' : kind)
}
function previewSpecialDetails(row: SpecialRequest) {
  if (orderDetailPinned.value || specialDialogOpen.value) return
  orderDetailNo.value = ''; specialPreviewRequest.value = row
}
function closeSpecialDetailsPreview(id: string) { if (specialPreviewRequest.value?.id === id) specialPreviewRequest.value = null }
function openSpecialDetails(row: SpecialRequest) {
  if (row.factory_id !== selectedFactoryId.value) return
  selectAssistantCarton(`${row.kind}:${row.id}`, row.request_no)
  specialPreviewRequest.value = null
  specialDetailId.value = row.id
}
function orderStockActionChanged() {
  inventoryReportRefreshKey.value++
  void refreshAfterSavedAction('订单与库存资料已更新。')
  void loadSupplierReminders()
}
function openMarkLibrary() {
  if (!canReadMarks.value) return
  showReceiptDialog.value = false
  markSearch.value = ''
  void router.replace({ query: { factory: selectedFactoryId.value, tab: 'carton-marks' } })
}

const specialViewerKey = computed(() => JSON.stringify([authStore.currentUser?.id, authStore.authorizationVersion, authStore.authzMode, authStore.currentUser?.identity?.employment_epoch, authStore.currentUser?.identity?.effective_context_key]))
const batchIdentityKey = computed(() => JSON.stringify([authStore.currentUser?.id, authStore.currentUser?.identity?.employment_epoch, authStore.currentUser?.identity?.effective_context_key]))
const pendingAppend = computed(() => pendingCartonBatches.has(`append:${batchIdentityKey.value}:${selectedFactoryId.value}`))
const pendingDemandImport = computed(() => pendingCartonBatches.has(`order-import:SPECIAL:${batchIdentityKey.value}:${selectedFactoryId.value}`) || pendingCartonBatches.has(`import:${batchIdentityKey.value}:${selectedFactoryId.value}`))
const pendingRegularImport = computed(() => pendingCartonBatches.has(`order-import:REGULAR:${batchIdentityKey.value}:${selectedFactoryId.value}`))
const pendingScheduleCreate = computed(() => pendingScheduleBatches.has(`schedule:${batchIdentityKey.value}:${selectedFactoryId.value}`))
const savedScheduleDraft = computed(() => {
  void scheduleBatchDraftVersion.value
  try { return readScheduleBatchDraft(window.localStorage, batchIdentityKey.value, selectedFactoryId.value) } catch { return null }
})
const scheduleNeedsVerification = computed(() => pendingScheduleCreate.value || !!savedScheduleDraft.value?.attempt)
function syncBatchStorage(event: StorageEvent) {
  if (event.key === null || event.key === scheduleBatchDraftKey(batchIdentityKey.value, selectedFactoryId.value))
    scheduleBatchDraftVersion.value++
}
window.addEventListener('storage', syncBatchStorage)
onBeforeUnmount(() => window.removeEventListener('storage', syncBatchStorage))
const pendingNewImport = computed(() => newImportMode.value === 'REGULAR' ? pendingRegularImport.value : pendingDemandImport.value)
watch([selectedFactoryId, specialViewerKey], () => { batchAppendOpen.value = false; demandImportOpen.value = false; demandImportFile.value = null }, { flush: 'sync' })
function chooseDemandFile() {
  if (pendingNewImport.value) { orderImportKind.value = ''; demandImportOpen.value = true; return }
  demandFileInput.value?.click()
}
function selectedDemandFile(event: Event) {
  const input = event.target as HTMLInputElement
  demandImportFile.value = input.files?.[0] || null; input.value = ''
  if (demandImportFile.value) { orderImportKind.value = ''; demandImportOpen.value = true }
}
async function downloadDemandTemplate() {
  if (downloadingDemandTemplate.value || !apiConnected.value || !(newImportMode.value === 'REGULAR' ? canIssuePurchaseOrders.value : canCreateSpecial.value)) return
  downloadingDemandTemplate.value = true
  const scope = supplierChangeContext.value
  try {
    const mode = newImportMode.value
    const blob = await cartonOrderImportApi.template(selectedFactoryId.value, mode)
    if (scope !== supplierChangeContext.value) return
    const url = URL.createObjectURL(blob), link = document.createElement('a')
    link.href = url; link.download = mode === 'REGULAR' ? '正单导入参考模板.xlsx' : '样板杂单新建需求模板.xlsx'; link.click(); setTimeout(() => URL.revokeObjectURL(url), 1000)
  } catch (cause) { if (scope === supplierChangeContext.value) reportActionFailure(getApiErrorMessage(cause)) }
  finally { downloadingDemandTemplate.value = false }
}
async function batchOrderSaved(result: BatchResult, imported = false) {
  clearUnifiedSelection()
  actionMessage.value = `${imported ? '已生成' : '已追加'} ${result.count} 张订单${imported ? (newImportMode.value === 'REGULAR' ? '，请核对后发送供应商' : '草稿，请核对后确认下单') : '，历史收货记录保持不变'}。批次：${result.batch_id}`
  try { await loadBackendData(selectedFactoryId.value, { supersede: true }) }
  catch { reportActionFailure('操作已保存，但台账刷新失败，请刷新查看；不要重复提交。') }
}
watchSupplierChangeContext()
watch(() => route.query.tab, tab => {
  if (tab !== 'exceptions') return
  if (specialOnlyAccess.value) { void setActiveTab('orders'); return }
  showCurrentSchedule()
  void setActiveTab('weekly-check')
}, { immediate: true })

function openStocktakeDocument(id = '') {
  void openInventoryPage('inventory', true, false, id)
}

watch([selectedFactoryId, specialViewerKey, customerViewScope], () => { orderStockActionTarget.value = null }, { flush: 'sync' })
const priceCorrectionOpen = ref(false), priceCorrectionLineId = ref('')
const payablesRef = ref<InstanceType<typeof CartonPayables> | null>(null)
function openPriceCorrection(line?: string) {
  if (!canReadRegularCarton.value) return
  if (line !== undefined) priceCorrectionLineId.value = line
  closeReceiptDetails(); priceCorrectionOpen.value = true
}
function priceCorrectionChanged() { inventoryReportRefreshKey.value++ }
async function navigatePriceBlocker(blocker: PriceCorrectionBlocker, currency: string) {
  const factory = selectedFactoryId.value, viewer = specialViewerKey.value
  const target = blocker.kind === 'INVENTORY_CLOSING' ? 'INVENTORY' : blocker.kind === 'ALLOCATION' ? 'PAYABLES' : 'OVERVIEW'
  let failure: unknown
  try { failure = await selectClosingView(target) }
  catch (cause) { reportActionFailure(`未能打开相关证据：${getApiErrorMessage(cause)}`); return }
  if (factory !== selectedFactoryId.value || viewer !== specialViewerKey.value) return
  if (failure && !(route.query.tab === 'closing' && closingView.value === target)) return
  await nextTick()
  if (factory !== selectedFactoryId.value || viewer !== specialViewerKey.value) return
  if (blocker.kind === 'INVENTORY_CLOSING') closingQueryPeriod.value = blocker.period || ''
  if (blocker.kind === 'SUPPLIER_SETTLEMENT') {
    if (blocker.period) monthlyPeriod.value = blocker.period
    monthlyCurrency.value = currency
    monthlySearch.value = ''
    reportActionFailure('已定位到受影响月份。历史确认凭证的更正仍按原凭证权限办理。', 'warning')
  }
  if (blocker.kind === 'ALLOCATION') {
    if (!payablesRef.value) { reportActionFailure('核销工作区尚未就绪，请重试；原单价更正批次已保留。'); return }
    payablesRef.value.focusAllocation(blocker.id, currency)
  }
  if (factory === selectedFactoryId.value && viewer === specialViewerKey.value) priceCorrectionOpen.value = false
}
watch([selectedFactoryId, specialViewerKey], () => { priceCorrectionOpen.value = false; priceCorrectionLineId.value = '' }, { flush: 'sync' })
watch(() => route.query.receipt_line_id || route.query.price_correction, value => { if (typeof value === 'string' && value) openPriceCorrection(value === 'workspace' ? '' : value) }, { immediate: true })
watch([selectedFactoryId, specialViewerKey, () => route.query.tab, receiptPage, customerViewScope], () => { specialPreviewRequest.value = null }, { flush: 'sync' })
watch(unifiedEntries, entries => { if (specialPreviewRequest.value && activeTab.value === 'orders') specialPreviewRequest.value = entries.find(entry => entry.special?.id === specialPreviewRequest.value?.id)?.special || null })
watch(specialViewerKey, () => { clearUnifiedSelection(); unifiedEntries.value = []; specialDetailId.value = '' }, { flush: 'sync' })
const canWriteCartonInventory = computed(() =>
  authStore.can('carton_procurement:inventory_write', selectedFactoryId.value, 'carton')
  || authStore.can('carton_procurement:inventory_write', selectedFactoryId.value, 'pmc-warehouse'),
)
const canDeleteOrders = computed(() => canIssuePurchaseOrders.value && (
  canWriteCartonInventory.value
  || authStore.can('carton_procurement:order_adjust', selectedFactoryId.value, 'carton')
  || authStore.can('carton_procurement:order_adjust', selectedFactoryId.value, 'pmc-warehouse')
))
const canReviewSupplierDeliveries = computed(() =>
  ['carton_procurement:read', 'carton_procurement:receipt_write', 'carton_procurement:inventory_write'].every((permission) =>
    authStore.can(permission, selectedFactoryId.value, 'carton')
    || authStore.can(permission, selectedFactoryId.value, 'pmc-warehouse')),
)
const canCorrectReceipt = computed(() => apiConnected.value && canReviewSupplierDeliveries.value)
watch(canIssuePurchaseOrders, value => { if (!value && newOrderKind.value === 'PURCHASE') newOrderKind.value = 'SAMPLE' }, { immediate: true })
watch([canReviewSupplierDeliveries, () => route.query.receipt_page], ([allowed, page]) => { if (!allowed && !page) receiptPage.value = 'PENDING' }, { immediate: true })
const canAdjustSubmittedOrders = computed(() =>
  authStore.can('carton_procurement:order_adjust', selectedFactoryId.value, 'carton')
  || authStore.can('carton_procurement:order_adjust', selectedFactoryId.value, 'pmc-warehouse')
  || (canIssuePurchaseOrders.value && canWriteCartonInventory.value),
)
function stocktakePriceLabel(issue: import('@/api/cartonProcurement').CartonPricingIssue) {
  return [issue.contract_no && `合同 ${issue.contract_no}`, issue.paper_quality, issue.specification,
    issue.location && `仓位 ${issue.location}`, issue.gain_quantity && `盘盈 ${inventoryQuantity(issue.gain_quantity)} ${issue.unit}`]
    .filter(Boolean).join(' · ')
}

const canManageClosingPrices = computed(() =>
  authStore.can('carton_procurement:closing_manage', selectedFactoryId.value, 'carton')
  || authStore.can('carton_procurement:closing_manage', selectedFactoryId.value, 'pmc-warehouse'),
)
const currentOrderDraftContext = computed<OrderDraftContext | null>(() => {
  const user = authStore.currentUser
  return user?.id ? { userId: user.id, employmentEpoch: user.identity?.employment_epoch ?? 1, factoryId: selectedFactoryId.value, orderKind: editorKind.value } : null
})
const { reference: moneyReference } = useMoneyPreference(currentOrderDraftContext)
const activeCustomers = computed(() => customerRecords.value.filter((customer) => customer.status === 'ACTIVE'))
const {
  dateAdjustmentOrder, dateAdjustmentCustomerDue, dateAdjustmentDue, dateAdjustmentReason, dateAdjustmentBusy,
  dateAdjustmentManualPlan, dateAdjustmentPlan, canAdjustOrderDates, openDateAdjustment, confirmDateAdjustment,
  rushDialogOrder, rushDialogReason, rushDialogBusy, canManageRush, openRushDialog, saveRush,
  appendOrderNo, appendOrderQuantity, appendOrderReason, appendOrderCustomerDueDate, appendOrderDueDate,
  appendingOrder, appendingOrderRecord, appendByPaper, appendLineTargets, appendLeadDays,
  calculatedAppendOrderDueDate, appendSafetyLeadWarning, appendOrderGuidance,
  reduceOrderNo, reduceOrderQuantity, reduceOrderReason, reducingOrder, reducingOrderRecord,
  reduceByPaper, reduceLineTargets, reduceOrderMaximumQuantity, reduceOrderRemainingQuantity,
  rawOrderStatus, paperProtectedQuantity, canAppendOrder, canReduceSubmittedOrder, switchQuantityTab,
  openAppendOrder, confirmAppendOrder, openReduceOrder, confirmReduceOrder,
} = useCartonOrderAmendments({
  selectedFactoryId, orderRecords, apiConnected, canIssuePurchaseOrders, canAdjustSubmittedOrders,
  openOrderMoreMenu, responsibleForOrder, pendingReceiptQuantity, formatNumber, clearActionNotice,
  reportActionFailure, replaceOrderState, refreshAfterSavedAction,
})
const orderDetailRecord = computed(() =>
  orderRecords.value.find((order) => order.order_no === orderDetailNo.value) ?? null,
)
const supplementCode = ref('')
const supplementContract = ref('')
const supplementItem = ref('')
const supplementReason = ref('')
const supplementBusy = ref(false)
watch(() => [orderDetailRecord.value?.id, selectedFactoryId.value, authStore.authorizationVersion], () => {
  supplementCode.value = ''
  supplementContract.value = ''
  supplementItem.value = ''
  supplementReason.value = ''
})
const detailMissingValue = computed(() => orderDetailRecord.value?.order_kind && orderDetailRecord.value.order_kind !== 'REGULAR' ? '未填写' : '未记录')
const canSaveSupplement = computed(() => !!(supplementCode.value || supplementContract.value.trim() || supplementItem.value.trim())
  && (!supplementCode.value || responsibleForCustomer(supplementCode.value)) && supplementReason.value.trim().length >= 4)
async function saveOrderSupplement() {
  const order = orderDetailRecord.value
  if (!order || !canIssuePurchaseOrders.value || !apiConnected.value || supplementBusy.value
    || !canSaveSupplement.value) return
  supplementBusy.value = true
  try {
    const factory = selectedFactoryId.value
    await cartonProcurementApi.supplementOrder(order, { customer_code: supplementCode.value, contract_no: supplementContract.value.trim(),
      item_no: supplementItem.value.trim() }, supplementReason.value.trim())
    await refreshAfterSavedAction('已保存补录资料。', factory)
  } catch (cause) { reportActionFailure(getApiErrorMessage(cause)) }
  finally { supplementBusy.value = false }
}

const orderDetailRow = computed(() =>
  localOrders.find((order) => order.id === orderDetailNo.value) ?? null,
)
const customerFilterOptions = computed(() => [
  '全部客户',
  ...new Set([
    ...customerRecords.value.map((customer) => customer.customer_name),
    ...localOrders.map((order) => order.customer),
  ]),
])
const orderMasterPapers = computed(() => masterWorkspace.value.records
  .filter(r => r.kind === 'CONFIG' && r.status === 'ACTIVE')
  .flatMap(r => r.data.lines || []))
const { unit: newPaperDimensionUnit, error: dimensionPreferenceError, setUnit: setDimensionPreference } = useDimensionPreference(
  currentOrderDraftContext,
  () => (masterLoaded.value ? masterWorkspace.value.records : scheduleRuleRecords.value)
    .find(row => row.kind === 'RULE' && !row.customer_code)?.data.default_dimension_unit || 'cm',
)
const mergeOrderNo = ref('')
const mergeSourceOrder = computed(() => mergeOrderNo.value ? orderRecords.value.find(order => order.order_no === mergeOrderNo.value && order.factory_id === selectedFactoryId.value) ?? null : null)
watch(() => selectedFactoryId.value, () => { mergeOrderNo.value = '' })
const orderPackagingOptions = computed(() => masterPaperOptions(masterWorkspace.value.records, 'packaging_type', masterWorkspace.value.paper_history))
const orderUnitOptions = computed(() => [...new Set(['个', '张', '套', ...orderMasterPapers.value.map(l => l.unit).filter(Boolean)])])
const paperQualitySuggestions = computed(() => masterPaperOptions(masterWorkspace.value.records, 'paper_quality', masterWorkspace.value.paper_history))
const specificationSuggestions = computed(() => masterPaperOptions(masterWorkspace.value.records, 'specification', masterWorkspace.value.paper_history))
const {
  deleteOrderTarget, deleteOrderTargets, deleteOrderReason, deletingOrders, replenishTarget,
  replenishResponsibility, replenishReason, replenishQuantities, replenishing, replenishError,
  submitSupplierOrderNo, bulkSubmitSupplierOrderNos, submittingSupplierOrder, cancelOrderNo,
  cancelOrderReason, cancellingOrder, canCancelUnreceivedOrder, replenishPositions,
  canReplenishOrder, openReplenishOrder, submitReplenishment, canDeleteOrder, showDeleteOrder,
  orderDeleteHint, openDeleteOrder, deleteOrder, canReturnOrder, openSubmitSupplierOrder,
  openBulkSubmitSupplierOrders, closeSubmitSupplierDialog, confirmSubmitSupplierOrder,
  openOrderStockReturn, openCancelOrder, confirmCancelOrder, openBulkCancelOrders, undoOrder,
  undoIssue, undoReason, undoBusy, openUndoReplenishment, confirmUndoReplenishment,
} = useCartonOrderLifecycle({
  viewerKey: specialViewerKey,
  selectedFactoryId, apiConnected, canIssuePurchaseOrders, canDeleteOrders,
  canWriteCartonInventory, canReviewSupplierDeliveries, orderRecords, localInventoryBalances,
  selectedOrderNos,  openOrderMoreMenu, actionMessage, showOrderModal,
  supplierOrderSource, responsibleForOrder, responsibleForCustomer, rawOrderStatus,
  pendingReceiptQuantity, clearActionNotice, reportActionFailure, refreshMaster, replaceOrderState,
  refreshAfterSavedAction,
  selection: {
    selectedOrders: () => selectedOrders.value,
    selectedSubmittableOrderCount: () => selectedSubmittableOrderCount.value,
    selectedOrdersCanCancel: () => selectedOrdersCanCancel.value,
  },
  getOrderFormGeneration: () => getOrderFormGeneration(),
  finishSupplierOrderSource: (source, order) => finishSupplierOrderSource(source, order),
  syncLedgerRows: () => { localOrders.splice(0, localOrders.length, ...orderRecords.value.map(mapOrder)) },
  applyInventoryBalances: balances => {
    localInventoryBalances.splice(0, localInventoryBalances.length, ...balances.map(mapInventoryBalance))
  },
  openRegularReturn: orderNo => {
    orderStockActionTarget.value = orderNo
  },
})

const activeTab = computed<CartonTab>(() => {
  const routeTab = route.query.tab ?? (route.query.closing_view === 'payables' ? 'closing' : undefined)
  if (routeTab === 'carton-marks' && !canReadAnyMarks.value) return 'orders'
  if (specialOnlyAccess.value) return routeTab === 'carton-marks' ? 'carton-marks' : 'orders'
  if (routeTab === 'exceptions') return 'weekly-check'
  return typeof routeTab === 'string' && validTabs.has(routeTab as CartonTab)
    ? routeTab as CartonTab
    : 'dashboard'
})
const {
  confirmSchedulePurchase, orderEditorKinds, orderEditorKindLocked, orderCreateLabel,
  orderDraftStatus, orderDraftStorageError, orderDraftNotice, hasStoredOrderDraft,
  orderDraftCustomerQuery, singleScheduleDraftBusy, scheduleRetryVerified, verifiedScheduleDraft,
  frozenScheduleSubmission, savedSingleScheduleDraft, waitingScheduleDraftChoice,
  editingOrderRecord, orderMasterRules, orderLeadDays, orderDueDateManual, orderSafetyLeadWarning,
  editingOrderStructureLocked, closeOrderForm, resumeNewOrderDraft, clearNewOrderDraft,
  resumeScheduleOrderDraft, openVerifiedScheduleDraftSource, discardVerifiedScheduleDraft,
  prepareOrderFromSource, orderFromSupplierDelivery, finishSupplierOrderSource, createLocalOrder,
  resetOrderForm, openOrderModal, switchNewOrderKind, fillOrderFromSchedule, copyOrderInformation,
  openEditOrderModal, orderFormQuantityLines, orderFormDemands, suggestOrderQuantityMode,
  manualOrderQuantity, restoreOrderQuantity, addOrderMaterialLine, removeOrderMaterialLine,
  historyItemMatchLabel, applyHistoryItemSuggestion, watchOrderItemHistory,
  cancelHistoryItemSearch, getOrderFormGeneration, invalidateScheduleDraftTab, resetEditorIdentity,
  watchOrderEditorHeader, watchEditorDraftLifecycle,
} = useCartonOrderEditor(orderEditorState, {
  selectedFactoryId, apiConnected, specialViewerKey, currentOrderDraftContext,
  canIssuePurchaseOrders, specialOnlyAccess, canCreateSpecial, canReviewSupplierDeliveries,
  responsibilityError, responsibilityLoading, activeCustomers, orderRecords, actionMessage,
  openOrderMoreMenu, newPaperDimensionUnit, showScheduleSummary, businessTodayIso, refreshMaster,
  refreshResponsibilities, responsibleForCustomer, canEditDraft, reportActionFailure,
  replaceOrderState, openSubmitSupplierOrder, openOrderDetails, showCurrentSchedule,
  openScheduleSource, scheduleIdentifier,
  currentTab: () => activeTab.value,
  masterRecords: () => masterLoaded.value ? masterWorkspace.value.records : scheduleRuleRecords.value,
  enterScheduleTab: () => setActiveTab('weekly-check'),
  customerCodeForSchedule: source => scheduleCustomerForSource(source)?.customer_code,
  resumeSupplierSource: (...args) => supplierReceivingRef.value?.resumeOrderSource?.(...args),
  linkScheduleOrder: (source, saved) => {
    const key = source.schedule_identity!
    scheduleMarkRecords.value = { ...scheduleMarkRecords.value, [key]: {
      ...(scheduleMarkRecords.value[key] ?? { marked: false, actor: '', updated_at: '' }),
      order_ids: [...new Set([...(scheduleMarkRecords.value[key]?.order_ids ?? []), saved.id])],
      explicit_order_ids: [...new Set([...(scheduleMarkRecords.value[key]?.explicit_order_ids ?? []), saved.id])],
      matching_order_ids: [saved.id], ambiguous_order_ids: [],
    } }
  },
})

const phoneMedia = window.matchMedia?.('(max-width: 639px)')
const phoneWidth = ref(phoneMedia?.matches ?? false)
function updatePhoneWidth(event: MediaQueryListEvent) { phoneWidth.value = event.matches }
phoneMedia?.addEventListener('change', updatePhoneWidth)
onBeforeUnmount(() => phoneMedia?.removeEventListener('change', updatePhoneWidth))
const mobileWorkspace = computed(() => {
  if (!canReadRegularCarton.value || (!canReviewSupplierDeliveries.value && !canWriteCartonInventory.value)) return ''
  if (activeTab.value === 'closing' && route.query.closing_view === 'payables') return ''
  if (route.query.view !== 'mobile') {
    return phoneWidth.value && route.query.view !== 'desktop' && !route.query.tab && !route.query.carton_record && !route.query.special_request ? 'home' : ''
  }
  if (activeTab.value === 'receipts' && receiptPage.value === 'SUPPLIER' && canReviewSupplierDeliveries.value) return 'receive'
  if (activeTab.value === 'inventory' && canWriteCartonInventory.value) return 'issue'
  return activeTab.value === 'dashboard' ? 'home' : ''
})
function mobileDestination(workspace: 'home' | 'receive' | 'issue' | 'desktop') {
  return { query: {
    factory: selectedFactoryId.value,
    view: workspace === 'desktop' ? 'desktop' : 'mobile',
    tab: workspace === 'receive' ? 'receipts' : workspace === 'issue' ? 'inventory' : undefined,
    receipt_page: workspace === 'receive' ? 'supplier' : undefined,
  } }
}
watch(mobileWorkspace, (workspace, previous) => {
  if (workspace || previous) {
    if (workspace === 'receive' && previous !== 'receive') globalSearch.value = ''
    window.scrollTo({ top: 0, behavior: 'instant' })
  }
}, { flush: 'post' })

watch([selectedFactoryId, specialViewerKey, customerViewScope, activeTab, canIssuePurchaseOrders], () => {
  scheduleBatchOpen.value = false; scheduleBatchSelection.value = []
  expectedScheduleDraft.value = undefined
}, { flush: 'sync' })

const activeModule = computed<CartonTab>(() => ['weekly-check', 'business-alerts', 'carton-marks'].includes(activeTab.value) ? 'orders'
  : ['inventory', 'inventory-summary', 'inventory-movements'].includes(activeTab.value) ? 'inventory' : activeTab.value)
const activeTabItem = computed(() => tabs.find(tab => tab.id === activeModule.value) ?? tabs[0])
watch(activeTab, tab => {
  if (tab !== 'inventory') {
    showStocktake.value = false
    stocktakeSourceId.value = ''
  }
})
function openModule(tab: CartonTab) {
  if (!canLeaveCarton()) return
  showStocktake.value = false
  stocktakeSourceId.value = ''
  showInventoryImport.value = false
  setActiveTab(tab)
}
function countSelectedInventory() {
  if (!canWriteCartonInventory.value || !apiConnected.value || !selectedInventoryTargetIds.value.length) return
  void openInventoryPage('inventory', true, false, '', [...selectedInventoryTargetIds.value])
}
async function openInventoryPage(tab: CartonTab, stocktake = false, openingStock = false, documentId = '', prefill?: string[]) {
  if (activeTab.value === tab && showStocktake.value === stocktake && showInventoryImport.value === openingStock && stocktakeSourceId.value === documentId) return
  if (!canLeaveCarton()) return
  const factory = selectedFactoryId.value, viewer = specialViewerKey.value
  // These workspaces share the inventory route. Replacing that same URL returns
  // a duplicated-navigation failure, even though switching the local page is valid.
  if (activeTab.value !== tab) {
    const failure = await setActiveTab(tab)
    if (failure || selectedFactoryId.value !== factory || specialViewerKey.value !== viewer || activeTab.value !== tab) return
  }
  stocktakeSourceId.value = stocktake ? documentId : ''
  stocktakePrefill.value = prefill
  if (prefill) stocktakeSearch.value = ''
  showStocktake.value = stocktake
  showInventoryImport.value = openingStock
}
const warehouseDepartmentRoute = computed(() => getFactoryScopedRoute(
  '/modules/pmc-warehouse',
  selectedFactoryId.value,
))
const normalizedSearch = computed(() => globalSearch.value.trim().toLowerCase())

function includesSearch(values: Array<string | number>) {
  if (!normalizedSearch.value) return true
  return values.join(' ').toLowerCase().includes(normalizedSearch.value)
}

function matchesCustomer(customer: string) {
  return selectedCustomer.value === '全部客户' || customer === selectedCustomer.value
}

const {
  selectedOrders, selectedUnifiedEntries, unifiedSelectionCount,
  selectionComplete, batchAppendSelection, canBatchAppend, selectedUnifiedSummary,
  visibleUnifiedIds, toggleLedgerSelection, ledgerSplitChildren, ledgerDisplayRows, splitChildRow,
  ledgerRow, allVisibleOrdersSelected, selectedSubmittableOrderCount, selectedOrdersCanCancel,
  selectedOrdersCanDelete, openBulkDeleteOrders, displayedUnifiedEntries, orderReadPending,
  orderDueSummary, orderRowMaterialQuantity, orderRowMaterialReceivedQuantity,
  orderMaterialBreakdown, orderDetailSourceLine, orderDetailRequiredQuantity,
  orderDetailReceivedQuantity, orderDetailRemainingQuantity, orderDetailProgress,
  toggleVisibleOrders,
} = useCartonOrderLedger({
  localOrders, apiConnected, activeTab, orderPageNumbers, orderRecords, orderStatusFilter,
  orderStatusOptions, collaborationFilter, orderDueFilter, orderDateRange, matchesCustomer,
  includesSearch, customerPoForOrder, selectedOrderNos, unifiedEntries,
   canIssuePurchaseOrders, pendingAppend, canAppendOrder,
  canCancelUnreceivedOrder, canDeleteOrders, responsibleForCustomer,
  deleteOrderTarget, deleteOrderTargets, deleteOrderReason, orderSort, backendLoading,
  pageReadErrors, orderStatistics, upcomingOrderCount, orderDetailRecord, orderDetailRow,
})
const {
  purchaseOrderDialogNo, purchaseOrderContextRecord, loadingPurchaseOrderContext,
  issuingPurchaseOrder, downloadingPurchaseOrderIssueId, exportingOrderNo,
  purchaseBatchConfirmation, closePurchaseBatchConfirmation, disposePurchaseDocuments,
  issuingSelectedPurchaseOrders, exportingSelectedOrders, combinedPurchaseOrderMessage, combinedPurchaseOrderTone,
  openPurchaseOrderDialog, closePurchaseOrderDialog, issuePendingPurchaseOrder,
  downloadPurchaseOrderIssue, downloadPurchaseOrderBatch, exportCumulativePurchaseOrderReference,
  exportSelectedPurchaseOrders, issueSelectedPurchaseOrders,
} = useSupplierPurchaseDocuments({
  selectedFactoryId, activeTab, apiConnected, canIssuePurchaseOrders, orderRecords, selectedOrders,
  selectedOrderNos, actionMessage, responsibleForCustomer, businessTodayIso, clearActionNotice, reportActionFailure,
})
const canUndoScheduleImport = computed(() => authStore.can('carton_procurement:import', selectedFactoryId.value, 'pmc-warehouse')
  || authStore.can('carton_procurement:import', selectedFactoryId.value, 'carton'))

const scheduleBatchBusy = computed(() => !apiConnected.value || backendLoading.value)

function editPickedScheduleBatch(preview: ScheduleBatchPreview[], rawDraft: string | null) {
  scheduleBatchSelection.value = preview
  expectedScheduleDraft.value = rawDraft
  scheduleBatchOpen.value = true
}

const { scheduleCustomerForSource, scheduleDuplicateCandidates, scheduleOtherPoCandidates } = useCartonScheduleOrderEvidence(
  scheduleMatchingOrders, selectedFactoryId, activeCustomers, scheduleMarkRecords,
)

const {
  dashboardData, dashboardNotice, usesDashboardWorkspace, dashboardPage, dashboardPageCount, dashboardActive,
  dashboardReadStatus, dashboardAlertTotal, businessAlertCategories, visibleBusinessOrderAlerts,
  dashboardBusinessReminders, businessAlertSummary, businessAlertCategorySummary,
  businessAlertStatusFilter, businessAlertKindFilter, businessAlertLabel, businessAlertClass,
  businessAlertStatusLabel, businessAlertActionLabel, businessAlertActionBusy, openAlertSource,
  openBusinessAlertOrder, openBusinessAlertDetails, beginDashboardAction,
  isCurrentDashboardAction, invalidateDashboardAction, disposeDashboard, watchDashboardFilters,
  cancelDashboardRead, clearDashboardFilterTimer, dashboardReadKey, hasDashboardRead, beginDashboardRead,
  finishDashboardRead, fetchDashboardWorkspace, applyDashboardWorkspace,
} = useCartonBusinessReminders({
  factory: () => selectedFactoryId.value, viewer: () => specialViewerKey.value, tab: () => activeTab.value,
  customer: () => selectedCustomer.value, search: () => globalSearch.value,
  responsibilityScope: () => customerViewScope.value, businessDate: () => scheduleToday.value,
  readErrors: () => pageReadErrors.value, loading: () => !apiConnected.value || backendLoading.value,
  editing: () => Boolean(cartonNavigationMessage.value),
  canLeave: canLeaveCarton, reload: () => { void loadBackendData(selectedFactoryId.value, { dashboardOnly: true }) },
  beginFilteredRead: () => {
    delete pageReadErrors.value[activeTab.value === 'dashboard' ? '工作看板' : '业务提醒']
    backendLoading.value = true
    backendLoadGeneration++
  },
  openList: () => { void setActiveTab('business-alerts') },
  openOrder: order => { replaceOrderState(order, { refreshSchedule: false }); openOrderDetails(order.order_no) },
  openCurrentSchedule: () => openWeeklyPage(),
  openSource: point => { previewScheduleSource.value = point },
  locateSchedule: locateScheduleSummary, reportFailure: reportActionFailure, toneClass,
})
watchDashboardSupplierNotices()
const movementPage = ref(1)
const movementPageSize = 100
const { items: movementHistoryItems, total: movementHistoryTotal, loading: movementHistoryLoading,
  error: movementHistoryError, reload: reloadMovementHistory } = useCartonMovementHistory(() => {
  if (activeTab.value !== 'inventory-movements' || !apiConnected.value) return null
  return { factory_id: selectedFactoryId.value, customer_name: selectedCustomer.value === '全部客户' ? '' : selectedCustomer.value, search: globalSearch.value,
    movement_type: inventoryMovementFilter.value === 'ALL' ? '' : inventoryMovementFilter.value,
    date_from: inventoryDateFrom.value, date_to: inventoryDateTo.value,
    limit: movementPageSize, offset: (movementPage.value - 1) * movementPageSize }
}, () => [inventoryReportRefreshKey.value, authStore.currentUser?.id, authStore.authorizationVersion])
const visibleMovements = computed(() => movementHistoryItems.value.map(mapMovement))
const movementPageCount = computed(() => Math.max(1, Math.ceil(movementHistoryTotal.value / movementPageSize)))
watch([movementHistoryLoading, movementHistoryTotal], () => {
  if (!movementHistoryLoading.value && !movementHistoryError.value && movementPage.value > movementPageCount.value)
    movementPage.value = movementPageCount.value
})
watch([selectedFactoryId, selectedCustomer, globalSearch, inventoryMovementFilter, inventoryMovementDateRange], () => { movementPage.value = 1 }, { flush: 'sync' })

watch([showReceiptDialog, selectedFactoryId, specialViewerKey, currentReceipt], (values, previous) => {
  invalidateReceiptLocations(); receiptLocationsError.value = ''; receiptLocationsLoading.value = false
  if (!values[0] || !previous?.[0] || values[1] !== previous[1] || values[2] !== previous[2]) receiptLocations.value = []
  if (showReceiptDialog.value && !currentReceipt.value) void loadReceiptLocations()
}, { flush: 'sync' })
onBeforeUnmount(() => { invalidateReceiptLocations() })
watch(showReceiptDialog, open => {
  if (open) manualReceiptDialogSources.value = manualReceiptOrderNos.value.map(id => `REGULAR:${id}`)
}, { flush: 'sync' })

const {
  filteredManualReceiptOrders, receiptContractOptions,
  pendingReceiptEntries, blockedManualReceiptOrders, blockedReceiptLoading, blockedReceiptIncomplete,
  blockingReceiptPapers, watchBlockedReceiptDocuments, openBlockedReceiptHistory,
  selectReceiptContract, selectReceiptPaper, updateReceiptActual, receiptSourceState,
  setReceiptSourceSelection, pendingReceiptPaperCount, toggleReceiptSource,
  restoreReceiptFocus, clearReceiptPlannedDueRange, clearReceiptOrderFilters,
  clearManualReceiptSelection, removeManualReceiptSelection,
  toggleVisibleReceiptOrders, toggleReceiptOrder, supplierReceiptEntryPapers,
  watchSupplierReceiptRoute, clearSupplierReceiptFocus, watchSupplierReceiptScope, openManualReceipt,
  cancelManualReceiptLookup, resetReceiptScopeSelection,
} = useCartonPendingReceipts({
  form: receiptForm,
  factory: () => selectedFactoryId.value, viewer: () => specialViewerKey.value,
  customerScope: () => customerViewScope.value, receiptScope: receiptViewScope,
  connected: apiConnected, canReview: () => canReviewSupplierDeliveries.value,
  page: receiptPage, customer: selectedCustomer, search: globalSearch,
  orders: () => orderRecords.value, matchesCustomer, mapOrder: order => mapOrder(order),
  paperProgress: (order, material) => ({
    unit: materialDisplayUnit(material),
    required: orderRowMaterialQuantity(order, material), received: orderRowMaterialReceivedQuantity(order, material),
  }),
  pendingQuantity: lineId => pendingReceiptQuantity(lineId), today: businessTodayIso,
  canLeave: canLeaveCarton, openOrderSplit: number => openOrderSplit(number),
  openHistory: numbers => openReceiptPage('HISTORY', numbers),
  actionMessage, reportActionFailure,
})

watch([filteredManualReceiptOrders, receiptPage], ([rows, page]) => {
  if (activeTab.value === 'receipts' && !orderDetailPinned.value && orderDetailNo.value
    && (page !== 'PENDING' || !rows.some(row => row.order_no === orderDetailNo.value))) closeOrderDetails()
})
watch(receiptBusinessKind, () => { receiptContractKey.value = '' })

const orderDetailScheduleId = computed(() => {
  const order = orderDetailRecord.value
  return ['orders', 'weekly-check'].includes(activeTab.value) && orderDetailPinned.value && apiConnected.value && canReadRegularCarton.value
    && order?.factory_id === selectedFactoryId.value && (order.order_kind ?? 'REGULAR') === 'REGULAR' ? order.id : ''
})
const detailScheduleDifference = shallowRef<{ loading?: boolean; comparison?: ScheduleComparison; label?: string; error?: string }>({})
const detailScheduleRetry = ref(0)
watch([orderDetailScheduleId, selectedFactoryId, customerViewScope, detailScheduleRetry,
  () => orderDetailRecord.value?.revision, () => authStore.currentUser?.id, () => authStore.authorizationVersion],
async ([orderId, factory, scope], _, onCleanup) => {
  if (!orderId) {
    detailScheduleDifference.value = {}
    return
  }
  const controller = new AbortController()
  onCleanup(() => controller.abort())
  detailScheduleDifference.value = { loading: true }
  try {
    const labels = await cartonSpecialRequestsApi.scheduleDifferences(factory, scope, [orderId], controller.signal)
    if (controller.signal.aborted) return
    const result = labels[orderId]
    detailScheduleDifference.value = typeof result === 'string' ? { label: result } : { comparison: result }
  } catch (cause) {
    if (!controller.signal.aborted) detailScheduleDifference.value = { error: getApiErrorMessage(cause) }
  }
})
watchBlockedReceiptDocuments()

const pendingOrderCount = computed(() => dashboardActive.value ? dashboardData.value!.pending_order_count : apiConnected.value && activeTab.value === 'orders' ? orderStatistics.value.pending : localOrders.filter(row => !['已完成', '已取消'].includes(row.status) && matchesCustomer(row.customer) && includesSearch([row.id, row.contractNo, row.itemNo, row.customer])).length)
const weeklyAttentionCount = computed(() => dashboardActive.value ? dashboardData.value!.weekly_attention_count : 0)
const stocktakeReviewCount = ref<number>()
watch([selectedFactoryId, activeTab, specialViewerKey, inventoryReportRefreshKey, canReadRegularCarton], (_, __, onCleanup) => {
  stocktakeReviewCount.value = undefined
  if (activeTab.value !== 'dashboard' || !canReadRegularCarton.value) return
  const controller = new AbortController()
  onCleanup(() => controller.abort())
  void cartonStocktakeApi.pendingReviews(selectedFactoryId.value, '', controller.signal).then(rows => {
    if (!controller.signal.aborted) stocktakeReviewCount.value = rows.length
  }).catch(() => { /* A failed read leaves the dashboard count unavailable. */ })
}, { immediate: true })

const inventoryBalanceSummary = computed(() => {
  if (dashboardActive.value) return dashboardData.value!.inventory_by_unit.map(row => `${Number(row.quantity).toLocaleString('zh-CN', { maximumFractionDigits: 4 })} ${row.unit}`).join(' · ') || '暂无库存'
  const quantities = new Map<string, number>()
  for (const row of inventoryBalances.value) {
    const unit = row.unit.trim() || '单位未注明'
    quantities.set(unit, (quantities.get(unit) ?? 0) + Math.round(row.balance * 10_000))
  }
  return [...quantities].map(([unit, quantity]) =>
    `${(quantity / 10_000).toLocaleString('zh-CN', { maximumFractionDigits: 4 })} ${unit}`,
  ).join(' · ') || '暂无库存'
})

const operableInventoryBalances = computed(() => inventoryBalances.value.filter((row) =>
  row.balance > 0,
))

const mobileIssueReady = computed(() => canWriteCartonInventory.value && apiConnected.value && masterLoaded.value)
const mobileIssueError = computed(() => pageReadErrors.value['实时库存'] || masterError.value)

const receiptTotals = computed(() => {
  const byUnit = new Map<string, { delivered: number; received: number; unusable: number; effective: number }>()
  const scaled = (value: number) => Math.round(value * 10_000)
  for (const row of visibleReceiptLines.value) {
    const unit = row.unit.trim() || '单位未填'
    const totals = byUnit.get(unit) ?? { delivered: 0, received: 0, unusable: 0, effective: 0 }
    totals.delivered += scaled(Number(row.deliveryQuantity || 0))
    totals.received += scaled(receiptLineGrossQuantity(row))
    totals.unusable += scaled(Number(row.damagedQuantity || 0)) + scaled(Number(row.rejectedQuantity || 0)) + scaled(Number(row.unusableQuantity || 0))
    totals.effective += scaled(receiptLineEffectiveQuantity(row))
    byUnit.set(unit, totals)
  }
  return byUnit
})
function receiptTotalLabel(field: 'delivered' | 'received' | 'unusable' | 'effective') {
  return [...receiptTotals.value].map(([unit, totals]) => `${receiptQuantityLabel(totals[field] / 10_000)} ${unit}`).join(' · ') || '—'
}

const receiptImportStats = computed(() => ({
  total: receiptImportBatch.value?.parse_summary.row_count ?? receiptImportRows.value.length,
  matched: receiptImportBatch.value?.parse_summary.matched_count ?? 0,
  issues: receiptImportBatch.value?.parse_summary.issue_count ?? 0,
}))
const receiptImportNeedsReview = computed(() => receiptImportStats.value.total === 0 || receiptImportStats.value.matched === 0 || receiptImportStats.value.issues > 0)
const receiptImportPreviewRows = computed(() => receiptImportRows.value
  .filter(row => !receiptDeliveryNoteNo.value || !row.delivery_note_no || row.delivery_note_no === receiptDeliveryNoteNo.value)
  .slice(0, 50))
const receiptImportIsDongkang = computed(() => receiptImportRows.value.some(row => row.template === 'dongkang-delivery'))
const receiptImportWarnings = computed(() => receiptImportBatch.value?.parse_summary.warnings ?? [])
const receiptImportRawText = computed(() => receiptImportBatch.value?.parse_summary.document?.raw_text_excerpt?.trim() ?? '')

watch([selectedFactoryId, () => authStore.currentUser?.id], () => { correctionOrderNo.value = '' })
watch(selectedFactoryId, (factoryId, previousFactory) => {
  dashboardData.value = null; dashboardPage.value = 1; invalidateDashboardAction()
  orderPage.value = 1; orderTotal.value = 0; orderPageNumbers.value = []
  clearActionNotice()
  invalidateClosingRead(); if (closingBusyId.value === 'generate') closingBusyId.value = ''
  customerEditGeneration += 1
  showCustomerModal.value = false; customerEditError.value = ''; resetCustomerForm()
  if (previousFactory) {
    customerRecords.value = []; orderRecords.value = []; closingRecords.value = []; auditRecords.value = []
    localOrders.splice(0); localMovements.splice(0); localInventoryBalances.splice(0); localClosings.splice(0)
    apiConnected.value = false
  }
  warehouseFilter.value = ''; locationFilter.value = ''; inventoryLocations.value = []
  pricingTarget.value = null
  closingDecision.value = null
  receiptHistoryStatus.value = 'ALL'
  receiptHistoryDateRange.value = { start: undefined, end: undefined }
  receiptCorrectionTarget.value = null
  receiptCorrectionNote.value = ''
  cancelHistoryItemSearch()
  appStore.setActiveFactory(factoryId)
  selectedCustomer.value = '全部客户'
  invalidateWeeklyImport()
  scheduleMarkRecords.value = {}
  clearReceiptPlannedDueRange()
  receiptOrderSort.value = 'DUE_ASC'
  receiptContractKey.value = ''
  showOrderModal.value = false
  resetOrderForm()
  receiptImportBatch.value = null
  receiptImportRows.value = []
  receiptBatchId.value = ''
  selectedReceiptFileName.value = ''
  selectedWeeklyFileName.value = ''
  resetWeeklyBatch(true)
  resetInspection(true)
  receiptRecords.value = []
  receiptEntryMode.value = 'MANUAL'
  receiptPage.value = route.query.receipt_page === 'pending' ? 'PENDING' : route.query.receipt_page === 'history' ? 'HISTORY' : 'SUPPLIER'
  showReceiptDialog.value = false
  manualReceiptOrderNos.value = []
  resetWarehouseSubmission()
  legacyReceiptCorrection.value = null; currentReceipt.value = null
  receiptDeliveryNoteNo.value = ''
  receiptDeliveryDate.value = businessTodayIso()
  receiptAcceptanceDate.value = businessTodayIso()
  selectedOrderNos.value = []
  deleteOrderTarget.value = null
  deleteOrderTargets.value = []
  undoImportTarget.value = null
  scheduleWithdrawTarget.value = null
  replenishTarget.value = null
  replenishQuantities.value = {}
  historyItemSuggestions.value = []
  showHistoryItemSuggestions.value = false
  selectedHistoryItemSource.value = null
  selectedInventoryTargetIds.value = []
  stocktakePrefill.value = undefined
  inventoryBulkQuantities.value = {}
  showInventoryImport.value = false
  showStocktake.value = false
  stocktakeSourceId.value = ''
  showInventoryOperation.value = false
  showInventoryRelocation.value = false
  relocationTarget.value = null
  inventoryBalanceSort.value = 'DEFAULT'
  inventoryBalanceDateRange.value = { start: undefined, end: undefined }
  inventoryMovementDateRange.value = { start: undefined, end: undefined }
  closingQueryPeriod.value = ''; closingStatusFilter.value = 'ALL'
  orderStatusFilter.value = 'ALL'
  collaborationFilter.value = 'ALL'; scheduleDifferenceOnly.value = false
  orderDueFilter.value = 'ALL'
  orderDateRange.value = { start: undefined, end: undefined }
  orderSort.value = 'DUE_ASC'
  scheduleRuleRecords.value = []
  masterWorkspace.value = emptyMaster(); masterLoaded.value = false; chosenMaster.value = null; outboundWorkshop.value = ''; bulkWorkshops.value = {}
  void loadBackendData(factoryId)
}, { immediate: true })

watchOrderItemHistory()

watch([selectedCustomer, globalSearch], () => {
  actionMessage.value = selectedCustomer.value === '全部客户'
    ? `当前显示全部客户的${apiConnected.value ? '正式台账' : '只读视图'}。`
    : `当前已筛选客户：${selectedCustomer.value}。`
})
watch(selectedCustomer, () => { receiptContractKey.value = '' })

watch(selectedOrderNos, () => {
  if (!exportingSelectedOrders.value && !issuingSelectedPurchaseOrders.value) combinedPurchaseOrderMessage.value = ''
}, { deep: true })
watch([selectedFactoryId, activeTab, () => JSON.stringify(selectedOrderNos.value)], () => closePurchaseBatchConfirmation())

function setActiveTab(tab: CartonTab) {
  return router.replace({
    query: {
      ...route.query,
      factory: selectedFactoryId.value,
      ...(route.query.schedule_view ? { schedule_view: undefined } : {}),
      ...(route.query.correction_view ? { correction_view: undefined } : {}),
      tab: tab === 'dashboard' ? undefined : tab,
    },
  })
}

watch([selectedFactoryId, specialViewerKey, customerViewScope], () => {
  stocktakeSearch.value = ''
  resetReceiptScopeSelection()
}, { flush: 'sync' })

watchSupplierReceiptRoute()
onBeforeUnmount(cancelManualReceiptLookup)
watchSupplierReceiptScope()

function importMatchLabel(status?: CartonImportPreviewRow['match_status']) {
  return ({
    MATCHED: '已匹配',
    MISSING_ORDER: '未找到订单',
    QUANTITY_MISMATCH: '数量不一致',
    AMBIGUOUS: '匹配不唯一',
  } as Record<string, string>)[status ?? ''] ?? '待人工复核'
}

function importMatchTone(status?: CartonImportPreviewRow['match_status']) {
  if (status === 'MATCHED') return 'bg-emerald-50 text-emerald-700 ring-emerald-200'
  if (status === 'QUANTITY_MISMATCH' || status === 'AMBIGUOUS') return 'bg-amber-50 text-amber-700 ring-amber-200'
  return 'bg-red-50 text-red-700 ring-red-200'
}

function importQuantityLabel(row: CartonImportPreviewRow) {
  const value = Number(row.delivered_quantity ?? row.quantity ?? 0)
  return value > 0 ? formatNumber(value) : '待复核'
}

watchOrderEditorHeader()

function canEditDraft(orderNo: string) {
  const row = orderRecords.value.find(order => order.order_no === orderNo)
  return canEditConfirmedOrder(orderNo) || !!(canCreateSpecial.value && row?.order_kind && row.order_kind !== 'REGULAR'
    && row.created_by === authStore.currentUser?.id && ['DRAFT', 'CONFIRMED'].includes(row.status))
}

function canEditConfirmedOrder(orderNo: string) {
  return canIssuePurchaseOrders.value && responsibleForOrder(orderNo) && ['DRAFT', 'CONFIRMED'].includes(rawOrderStatus(orderNo))
}

function pendingReceiptQuantity(orderLineId: string) {
  return receiptRecords.value.reduce((total, receipt) => {
    if (receipt.status !== 'PENDING_CONFIRMATION') return total
    return total + receipt.lines.reduce((lineTotal, line) => (
      line.order_line_id === orderLineId ? lineTotal + Number(line.effective_quantity || 0) : lineTotal
    ), 0)
  }, 0)
}

function canReceiveOrder(orderNo: string) {
  if (!canReviewSupplierDeliveries.value) return false
  return ['PENDING_SUPPLIER', 'PARTIALLY_RECEIVED'].includes(rawOrderStatus(orderNo))
}

function resumeScheduleBatch(event?: Event, rawDraft?: string | null) {
  if (!canIssuePurchaseOrders.value || scheduleBatchBusy.value || (!savedScheduleDraft.value && !scheduleNeedsVerification.value)) return
  if (event?.currentTarget instanceof HTMLElement) scheduleBatchOpener = event.currentTarget
  const draft = savedScheduleDraft.value
  const pending = pendingScheduleBatches.get(`schedule:${batchIdentityKey.value}:${selectedFactoryId.value}`)
  scheduleBatchSelection.value = draft?.attempt?.preview ?? pending?.preview ?? draft?.preview ?? []
  expectedScheduleDraft.value = rawDraft
  scheduleBatchOpen.value = true
}
async function scheduleBatchSaved(orders: ScheduleBatchResult[]) {
  for (const order of orders) replaceOrderState(order, { refreshSchedule: false })
  const warnings = orders.filter(order => order.planned_due_warning).length
  actionMessage.value = `已分别创建 ${orders.length} 张待发送订单。${warnings ? `其中 ${warnings} 张需重点核对计划交期。` : ''}请核对后从订单台账发送供应商。`
  summaryRevision.value++
}

function restoreScheduleBatchFocus(event: Event) {
  const opener = scheduleBatchOpener
  scheduleBatchOpener = null
  if (!opener?.isConnected || opener.matches(':disabled')) return
  event.preventDefault()
  void nextTick(() => opener.focus())
}

async function loadLedgerOrders(factoryId: string, generation: number) {
  ledgerController?.abort()
  const controller = new AbortController()
  ledgerController = controller
  const current = () => !controller.signal.aborted && factoryId === selectedFactoryId.value && generation === backendLoadGeneration
  const filters = {
    kind: unifiedKind.value,
    responsibility_scope: customerViewScope.value, limit: orderPageSize, offset: (orderPage.value - 1) * orderPageSize,
    customer_name: selectedCustomer.value === '全部客户' ? '' : selectedCustomer.value,
    status_filter: orderStatusFilter.value === 'ALL' ? '' : orderStatusFilter.value, collaboration_filter: collaborationFilter.value, schedule_difference: Number(scheduleDifferenceOnly.value),
    due_filter: orderDueFilter.value, sort: orderSort.value, search: globalSearch.value.trim(),
    order_from: orderDateRange.value.start?.toString() ?? '', order_to: orderDateRange.value.end?.toString() ?? '',
  }
  upcomingOrderCount.value = null
  const [page, selected] = await Promise.all([
    cartonSpecialRequestsApi.ledger(factoryId, filters, controller.signal),
    !specialOnlyAccess.value && selectedOrderNos.value.length ? cartonProcurementApi.selectedOrders(factoryId, selectedOrderNos.value, controller.signal) : Promise.resolve([]),
  ])
  const purchases = page.items.flatMap(entry => entry.order ? [entry.order] : [])
  if (current()) {
    unifiedEntries.value = page.items; canCreateSpecial.value = page.can_create
    orderTotal.value = page.total
    if (filters.due_filter === 'UPCOMING') upcomingOrderCount.value = page.total
    else if (filters.due_filter !== 'ALL' || page.total === 0) upcomingOrderCount.value = 0
    else if (page.statistics?.upcoming !== undefined) upcomingOrderCount.value = page.statistics.upcoming
    else if (page.statistics && page.total === page.items.length) {
      const missingDates = page.items.filter(({ order, special }) => {
        const status = order?.status ?? special?.status
        return status !== 'CANCELLED' && status !== 'COMPLETED' && !(order?.due_date || special?.required_date)
      }).length
      const { pending, overdue, today, dueSoon } = page.statistics
      upcomingOrderCount.value = pending - overdue - today - dueSoon - missingDates
    } else {
      // The pending statistic also includes orders without a due date.
      void cartonSpecialRequestsApi.ledger(factoryId, { ...filters, due_filter: 'UPCOMING', limit: 1, offset: 0 }, controller.signal)
        .then(result => { if (current()) upcomingOrderCount.value = result.total })
        .catch(() => { if (current()) upcomingOrderCount.value = null })
    }
    orderStatistics.value = page.statistics ?? { overdue: 0, today: 0, dueSoon: 0, pending: 0 }
    if (orderPage.value > Math.max(1, Math.ceil(page.total / orderPageSize))) {
      orderPage.value = Math.max(1, Math.ceil(page.total / orderPageSize))
    }
    orderPageNumbers.value = purchases.map(row => row.order_no)
    const available = new Set([...purchases, ...selected].map(row => row.order_no))
    selectedOrderNos.value = selectedOrderNos.value.filter(number => available.has(number))
  }
  return [...new Map([...selected, ...purchases].map(row => [row.order_no, row])).values()]
}

async function loadBackendData(factoryId = selectedFactoryId.value, options: { supersede?: boolean; ordersOnly?: boolean; dashboardOnly?: boolean; forceDashboard?: boolean; restoreSchedule?: boolean } = {}) {
  if (orderSearchTimer) { clearTimeout(orderSearchTimer); orderSearchTimer = undefined }
  clearDashboardFilterTimer()
  const dashboardKey = usesDashboardWorkspace.value && !specialOnlyAccess.value ? dashboardReadKey(factoryId) : ''
  if (!options.forceDashboard && dashboardKey && hasDashboardRead(dashboardKey)) return
  cancelDashboardRead()
  if (!dashboardKey) dashboardCustomersLoading.value = false
  if (specialOnlyAccess.value) {
    const generation = ++backendLoadGeneration
    backendLoading.value = true; pageReadErrors.value = {}
    try {
      const records = await loadLedgerOrders(factoryId, generation)
      if (generation === backendLoadGeneration) {
        apiConnected.value = true
        orderRecords.value = records
        localOrders.splice(0, localOrders.length, ...records.map(mapOrder))
      }
    }
    catch (error) { if (generation === backendLoadGeneration) { unifiedEntries.value = []; apiConnected.value = false; pageReadErrors.value = { '订单台账': getApiErrorMessage(error) } } }
    finally { if (generation === backendLoadGeneration) backendLoading.value = false }
    return
  }
  if (!dashboardKey && !options.supersede && backendLoading.value && backendLoadFactory === factoryId) return
  const generation = ++backendLoadGeneration, tab = activeTab.value
  const weeklyMode = weeklyCheckMode.value
  const viewer = authStore.currentUser?.id, authorization = authStore.authorizationVersion
  const workspaceKey = `${factoryId}:${tab}:${tab === 'receipts' ? receiptPage.value : ''}:${viewer}:${authorization}`
  const ordersOnly = options.ordersOnly && tab === 'orders' && backendLoadFactory === factoryId
  const dashboardOnly = options.dashboardOnly && dashboardKey && backendLoadWorkspace === workspaceKey
  const dashboardLabel = tab === 'dashboard' ? '工作看板' : '业务提醒'
  const auxGeneration = ordersOnly || dashboardOnly ? backendAuxGeneration : ++backendAuxGeneration
  const current = () => factoryId === selectedFactoryId.value && generation === backendLoadGeneration
    && tab === activeTab.value && (tab !== 'weekly-check' || weeklyMode === weeklyCheckMode.value)
    && viewer === authStore.currentUser?.id && authorization === authStore.authorizationVersion
  // A filter refresh must not discard customer data still arriving from page entry.
  const auxiliaryCurrent = () => factoryId === selectedFactoryId.value && auxGeneration === backendAuxGeneration
    && tab === activeTab.value && viewer === authStore.currentUser?.id && authorization === authStore.authorizationVersion
  backendLoadFactory = factoryId
  backendLoading.value = true
  if (ordersOnly) delete pageReadErrors.value['订单台账']
  else if (dashboardOnly) delete pageReadErrors.value[dashboardLabel]
  else pageReadErrors.value = {}
  if (backendLoadWorkspace !== workspaceKey) {
    apiConnected.value = false
    if (tab === 'orders') unifiedEntries.value = []
  }
  backendLoadWorkspace = workspaceKey
  const request = beginDashboardRead(dashboardKey)
  let primaryReady = true
  let primaryPending = 0
  const tasks: Promise<void>[] = []
  function read<T>(label: string, request: () => Promise<T>, apply: (data: T) => void, primary = false, auxiliary = false) {
    const isCurrent = auxiliary ? auxiliaryCurrent : current
    if (primary) primaryPending++
    const task = (async () => {
      try {
        const data = await request()
        if (data === undefined && label !== '排期历史') throw new Error('服务器未返回该项资料，请重试')
        if (isCurrent()) apply(data)
      } catch (cause) {
        if (isCurrent()) { pageReadErrors.value[label] = getApiErrorMessage(cause); if (primary) primaryReady = false }
      } finally {
        if (dashboardKey && auxiliary && isCurrent()) dashboardCustomersLoading.value = false
        if (primary) primaryPending--
        if (current() && (primaryPending === 0 || !primaryReady)) apiConnected.value = primaryReady
      }
    })()
    if (!dashboardKey || !auxiliary) tasks.push(task)
    return task
  }
  const needsCustomers = !ordersOnly && !dashboardOnly && !['audit', 'carton-marks', 'inventory-movements'].includes(tab)
  if (dashboardKey && needsCustomers) dashboardCustomersLoading.value = true
  const loadCustomers = () => read('客户资料', () => {
    const key = JSON.stringify([factoryId, viewer, authorization, authStore.currentUser?.identity?.effective_context_key])
    const pending = customerReads.get(key)
    if (pending) return pending
    const request = cartonProcurementApi.listCustomers(factoryId)
    customerReads.set(key, request)
    void request.finally(() => { if (customerReads.get(key) === request) customerReads.delete(key) }).catch(() => {})
    return request
  }, data => { customerRecords.value = data }, false, true)
  if (!request && needsCustomers) loadCustomers()
  if (request) {
    const mainRead = read(dashboardLabel, () => fetchDashboardWorkspace(factoryId, request),
      data => applyDashboardWorkspace(factoryId, data), true)
    void mainRead.then(() => {
      if (!current()) return
      if (needsCustomers || dashboardCustomersLoading.value) loadCustomers()
      if (tab === 'dashboard') enableDashboardSupplierNotices()
    })
  } else if (tab === 'orders') {
    read('订单台账', () => loadLedgerOrders(factoryId, generation), data => {
      orderRecords.value = data; localOrders.splice(0, localOrders.length, ...data.map(mapOrder))
    }, true)
  } else if (tab === 'weekly-check') {
    if (showScheduleSummary.value) {
      summaryRevision.value++
      if (!responsibilityLoading.value) void refreshResponsibilities()
    } else if (weeklyMode === 'HISTORY') {
      read('核对历史', async () => {
        await loadHistory(true)
        return true
      }, () => {}, true)
    } else {
      if (!responsibilityLoading.value) void refreshResponsibilities()
      read('排期交期规则', () => cartonMasterApi.get(factoryId, true), data => {
        scheduleRuleRecords.value = data.records
      }, true)
      read('排期历史', () => loadScheduleHistory(options.restoreSchedule ?? true), () => {}, true)
    }
  } else if (tab === 'receipts' && receiptPage.value === 'PENDING') {
    read('待收订单', () => cartonProcurementApi.listOrders(factoryId, { responsibilityScope: receiptViewScope, orderKind: 'ALL', receiving: true }), data => {
      orderRecords.value = data; localOrders.splice(0, localOrders.length, ...data.map(mapOrder))
    }, true)
  } else if (tab === 'inventory') {
    read('库存关联订单', () => cartonProcurementApi.listOrders(factoryId, { responsibilityScope: 'ALL', orderKind: 'ALL' }), data => { orderRecords.value = data })
    read('实时库存', () => cartonProcurementApi.listInventoryBalances(factoryId), data => {
      localInventoryBalances.splice(0, localInventoryBalances.length, ...data.map(mapInventoryBalance))
    }, true)
  } else if (tab === 'closing') {
    read('月结对账', () => cartonProcurementApi.listClosings(factoryId), data => {
      closingRecords.value = data; localClosings.splice(0, localClosings.length, ...data.map(mapClosing))
    }, true)
  }
  if (!ordersOnly && (tab === 'inventory' || (tab === 'receipts' && receiptPage.value === 'PENDING'))) void refreshMaster()
  if (tab === 'inventory' || tab === 'receipts' && receiptPage.value === 'PENDING') read('仓位资料', () => cartonPositionsApi.locations(factoryId), data => { inventoryLocations.value = data })
  try {
    await Promise.all(tasks)
    if (!current()) return
    apiConnected.value = primaryReady
    if (!ordersOnly && tab === 'orders') {
      if (primaryReady) void refreshMaster()
      else void refreshResponsibilities()
    }
    inventoryReportRefreshKey.value += 1
    const errors = Object.entries(pageReadErrors.value).map(([label, reason]) => `${label}读取失败：${reason}`)
    if (!errors.length) actionMessage.value = `已连接 ${activeFactory.value.shortName} ${activeTabItem.value.label}。`
    return { success: !errors.length, error: errors.join('；') }
  } finally {
    finishDashboardRead(request)
    if (generation === backendLoadGeneration) backendLoading.value = false
  }
}

async function refreshAfterSavedAction(message: string, factoryId = selectedFactoryId.value) {
  const result = await loadBackendData(factoryId, { supersede: true, forceDashboard: true })
  if (factoryId !== selectedFactoryId.value || !result) return
  void supplierChangeTasksRef.value?.refresh?.()
  if (result.success) {
    if (actionNoticeTone.value !== 'success' || actionNoticeMessage.value !== message) clearActionNotice()
    actionMessage.value = message
  } else {
    reportActionFailure(`${message} 台账刷新失败：${result.error}。请刷新后查看，勿重复提交。`, 'warning')
  }
  return result
}

watch([selectedFactoryId, specialViewerKey], () => {
  scheduleEvidenceGeneration++
}, { flush: 'sync' })
function refreshScheduleEvidence({ includeMarks = false } = {}) {
  if (activeTab.value === 'weekly-check' && showScheduleSummary.value) {
    summaryRevision.value++
    return
  }
  if (!['weekly-check', 'dashboard', 'business-alerts'].includes(activeTab.value)) return
  const factory = selectedFactoryId.value, viewer = specialViewerKey.value, generation = ++scheduleEvidenceGeneration
  scheduleOrderRecords.value = scheduleOrderRecords.value.map(order => ({ ...order, schedule_quantity_matches: [] }))
  return Promise.all([
    cartonProcurementApi.scheduleOrders(factory),
    includeMarks ? cartonProcurementApi.listScheduleOrderMarks(factory) : undefined,
  ]).then(([orders, marks]) => {
    if (factory === selectedFactoryId.value && viewer === specialViewerKey.value && generation === scheduleEvidenceGeneration) {
      scheduleOrderRecords.value = orders
      if (marks) scheduleMarkRecords.value = marks
    }
  }).catch(error => {
    if (factory === selectedFactoryId.value && viewer === specialViewerKey.value && generation === scheduleEvidenceGeneration) {
      reportActionFailure(`排期关联订单刷新失败：${getApiErrorMessage(error)}；请刷新后核对。`, 'warning')
    }
  })
}

function replaceOrderState(order: CartonOrderResponse, { refreshSchedule = true } = {}) {
  const kind = mainLedgerKind(order)
  const inLedger = activeTab.value === 'orders' && (unifiedKind.value === 'ALL' || unifiedKind.value === kind)
  if (inLedger) {
    const index = unifiedEntries.value.findIndex(entry => entry.order?.order_no === order.order_no)
    if (index < 0) unifiedEntries.value.unshift({ kind, order })
    else unifiedEntries.value[index] = { kind, order }
  }
  const scheduleIndex = scheduleOrderRecords.value.findIndex(item => item.id === order.id)
  scheduleOrderRecords.value = scheduleIndex < 0 ? [...scheduleOrderRecords.value, order]
    : scheduleOrderRecords.value.map(item => item.id === order.id ? order : item)
  if (inLedger && !orderPageNumbers.value.includes(order.order_no)) {
    orderPageNumbers.value = [order.order_no, ...orderPageNumbers.value]
    orderTotal.value += 1
  }
  const recordIndex = orderRecords.value.findIndex((item) => item.order_no === order.order_no)
  if (recordIndex >= 0) orderRecords.value.splice(recordIndex, 1, order)
  else orderRecords.value.unshift(order)
  const rowIndex = localOrders.findIndex((item) => item.id === order.order_no)
  if (rowIndex >= 0) localOrders.splice(rowIndex, 1, mapOrder(order))
  else localOrders.unshift(mapOrder(order))
  if (refreshSchedule) refreshScheduleEvidence()
}

function openOrderDetails(orderNo: string) {
  const row = orderRecords.value.find(item => item.factory_id === selectedFactoryId.value && item.order_no === orderNo)
  if (apiConnected.value && row) selectAssistantCarton(`${row.order_kind && row.order_kind !== 'REGULAR' ? row.order_kind : 'PURCHASE'}:${orderNo}`, orderNo)
  specialPreviewRequest.value = null
  orderDetailNo.value = orderNo
  orderDetailPinned.value = true
  openOrderMoreMenu.value = ''
}

function previewOrderDetails(orderNo: string) {
  if (orderDetailPinned.value) return
  specialPreviewRequest.value = null
  orderDetailNo.value = orderNo
}

function closeOrderDetailsPreview(orderNo: string) {
  if (!orderDetailPinned.value && orderDetailNo.value === orderNo) {
    orderDetailNo.value = ''
  }
}

function closeOrderDetails() {
  orderDetailNo.value = ''
  orderDetailPinned.value = false
}

function openOrderDetailPurchaseOrder() {
  const orderNo = orderDetailNo.value
  closeOrderDetails()
  if (orderNo) void openPurchaseOrderDialog(orderNo)
}

function signedQuantity(value: string | number | null) {
  if (value === null) return '未记录'
  const quantity = Number(value || 0)
  return `${quantity > 0 ? '+' : ''}${formatNumber(quantity)}`
}


disposeMonthlyReceiptOnUnmount()
watchReceiptClosingView()
watchReceiptClosingScope()
watchReceiptDetailFilters()

function resetCustomerForm() {
  editingCustomerId.value = ''
  Object.assign(customerForm, {
    factory_id: selectedFactoryId.value,
    customer_code: '',
    customer_name: '',
    country_region: '',
    contact_name: '',
    contact_phone: '',
    note: '',
    status: 'ACTIVE',
  } satisfies CartonCustomerSaveRequest)
}

function openCustomerManager(customer?: CartonCustomerResponse) {
  customerCreatedFromOrder.value = false
  customerEditGeneration += 1
  if (customer && customer.factory_id !== selectedFactoryId.value) return
  resetCustomerForm()
  customerEditError.value = ''
  if (customer) editCustomer(customer)
  showCustomerModal.value = true
  if (!customer && activeTab.value === 'master-data' && apiConnected.value) void syncManagedCustomers()
}

async function syncManagedCustomers() {
  const factory = selectedFactoryId.value, edit = customerEditGeneration, auxiliary = backendAuxGeneration, viewer = specialViewerKey.value
  const current = () => factory === selectedFactoryId.value && edit === customerEditGeneration
    && auxiliary === backendAuxGeneration && viewer === specialViewerKey.value
  try {
    const result = await cartonProcurementApi.synchronizeBusinessCustomers(factory)
    if (!result?.added || !current()) return
    const customers = await cartonProcurementApi.listCustomers(factory)
    if (current()) customerRecords.value = customers
  } catch (error) {
    if (current()) customerEditError.value = getApiErrorMessage(error)
  }
}

function createOrderCustomer(name: string) {
  if (!masterLoaded.value || !masterWorkspace.value.can_manage || editingOrderStructureLocked.value) return
  openCustomerManager()
  customerForm.customer_name = name
  customerCreatedFromOrder.value = true
}

function editCustomer(customer: CartonCustomerResponse) {
  editingCustomerId.value = customer.id
  Object.assign(customerForm, {
    factory_id: selectedFactoryId.value,
    customer_code: customer.customer_code,
    customer_name: customer.customer_name,
    country_region: customer.country_region,
    contact_name: customer.contact_name,
    contact_phone: customer.contact_phone,
    note: customer.note,
    status: customer.status,
  } satisfies CartonCustomerSaveRequest)
}

async function deleteEditingCustomer() {
  const customer = editingBusinessCustomer.value
  if (!customer || savingCustomer.value || !confirmCustomerDelete.value) return
  const factory = selectedFactoryId.value, generation = customerEditGeneration
  savingCustomer.value = true; customerEditError.value = ''
  try {
    await cartonProcurementApi.deleteCustomer(factory, customer.id)
    if (factory !== selectedFactoryId.value || generation !== customerEditGeneration) return
    backendAuxGeneration++; customerReads.clear()
    customerRecords.value = customerRecords.value.filter(c => c.id !== customer.id)
    showCustomerModal.value = false
    await refreshResponsibilities()
  } catch (error) {
    if (factory === selectedFactoryId.value && generation === customerEditGeneration) customerEditError.value = `客户未删除：${getApiErrorMessage(error)}`
  } finally { savingCustomer.value = false }
}

async function saveCustomer() {
  if (!apiConnected.value) return
  if (savingCustomer.value) return
  customerEditError.value = ''
  if (customerForm.factory_id !== selectedFactoryId.value) { customerEditError.value = '厂区已变更，请重新打开客户资料。'; return }
  const editingId = editingCustomerId.value, generation = customerEditGeneration
  const current = editingId ? customerRecords.value.find(c => c.id === editingId && c.factory_id === customerForm.factory_id) : undefined
  if (editingId && !current) { customerEditError.value = '客户资料已变化，请刷新后重新打开。'; return }
  if (!customerForm.customer_name.trim()) {
    customerEditError.value = '请填写客户名称。'
    return
  }
  savingCustomer.value = true
  const payload: CartonCustomerSaveRequest = {
    ...customerForm,
    factory_id: selectedFactoryId.value,
    customer_code: editingCustomerId.value ? customerForm.customer_code : '',
    customer_name: customerForm.customer_name.trim(),
    country_region: customerForm.country_region.trim(),
    contact_name: customerForm.contact_name.trim(),
    contact_phone: customerForm.contact_phone.trim(),
    note: customerForm.note.trim(),
  }
  try {
    const saved = current
      ? await cartonProcurementApi.updateCustomer(current, payload)
      : await cartonProcurementApi.createCustomer(payload)
    if (payload.factory_id !== selectedFactoryId.value || generation !== customerEditGeneration) return
    backendAuxGeneration++; customerReads.clear()
    const index = customerRecords.value.findIndex((customer) => customer.id === saved.id)
    if (index >= 0) customerRecords.value.splice(index, 1, saved)
    else customerRecords.value.push(saved)
    customerRecords.value.sort((left, right) => left.customer_name.localeCompare(right.customer_name, 'zh-CN'))
    if (customerCreatedFromOrder.value && showOrderModal.value && saved.status === 'ACTIVE' && responsibleForCustomer(saved.customer_code)) orderForm.customerCode = saved.customer_code
    actionMessage.value = current
      ? `客户 ${saved.customer_name} 的资料已更新。`
      : `客户 ${saved.customer_name} 已加入 ${activeFactory.value.shortName} 客户主数据。未认领客户可按岗位权限操作，也可到基础资料认领。`
    resetCustomerForm()
    showCustomerModal.value = false
  } catch (error) {
    if (payload.factory_id === selectedFactoryId.value && generation === customerEditGeneration) customerEditError.value = `客户资料未保存：${getApiErrorMessage(error)}`
  } finally {
    savingCustomer.value = false
  }
}

function orderDetailPaperWeights(id: string) {
  const line = orderDetailRecord.value?.lines.find(item => item.id === id)
  return line && (line.net_weight_kg != null || line.gross_weight_kg != null) ? `每箱净重 ${line.net_weight_kg ?? "未记录"} kg · 毛重 ${line.gross_weight_kg ?? "未记录"} kg` : ""
}

function canWorkSummary(customer: string) {
  return apiConnected.value && canIssuePurchaseOrders.value && responsibleForCustomer(customer)
}

function canAdjustSummary(customer: string) {
  return canWorkSummary(customer) && canAdjustSubmittedOrders.value
}

function canMarkSummary(customer: string) {
  return apiConnected.value && canUndoScheduleImport.value && responsibleForCustomer(customer)
}

const summaryActions = useCartonScheduleSummaryActions({
  scope: () => ({ factory: selectedFactoryId.value, viewer: specialViewerKey.value, revision: summaryRevision.value,
    active: activeTab.value === 'weekly-check' && showScheduleSummary.value, draftIdentity: batchIdentityKey.value }),
  canReadOrders: () => canReadRegularCarton.value,
  canOrder: canWorkSummary,
  canMark: canMarkSummary,
  openOrderForm: fillOrderFromSchedule,
  openBatchForm: (preview, raw) => editPickedScheduleBatch(preview, raw),
  resumeBatch: raw => resumeScheduleBatch(undefined, raw),
  openLinkedOrder: order => {
    replaceOrderState(order, { refreshSchedule: false })
    openOrderDetails(order.order_no)
  },
  saved: message => { summaryRevision.value++; actionMessage.value = message },
  failure: reportActionFailure,
})

function triggerReceiptImport() {
  receiptFileInput.value?.click()
}

function deliveryImportFactory(error: unknown): ProductionFactoryContextId | null {
  if (!axios.isAxiosError(error) || error.response?.status !== 409) return null
  const detail = error.response.data?.detail
  if (!detail || typeof detail !== 'object' || detail.code !== 'DELIVERY_FACTORY_MISMATCH') return null
  return typeof detail.factory_id === 'string' && isProductionFactoryContextId(detail.factory_id)
    ? detail.factory_id : null
}

async function handleReceiptFile(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  selectedReceiptFileName.value = file.name
  input.value = ''
  importingReceipt.value = true
  const originalFactory = selectedFactoryId.value
  let importedBatch: CartonImportBatchResponse | null = null
  let redirectedFactory: ProductionFactoryContextId | null = null
  try {
    let batch: CartonImportBatchResponse
    try {
      batch = await cartonProcurementApi.uploadReceipt(originalFactory, file)
      importedBatch = batch
      if (selectedFactoryId.value !== originalFactory) return
    } catch (error) {
      const destination = deliveryImportFactory(error)
      if (!destination) throw error
      if (!authStore.can('carton_procurement:import', destination, 'pmc-warehouse')
        && !authStore.can('carton_procurement:import', destination, 'carton')) {
        throw new Error(`送货单属于 ${factoryContexts.find(factory => factory.id === destination)?.shortName ?? destination}；当前账号没有该厂区的导入权限`)
      }
      if (selectedFactoryId.value !== originalFactory) throw new Error('导入期间厂区已切换，请在当前厂区重新选择文件')
      batch = await cartonProcurementApi.uploadReceipt(destination, file)
      importedBatch = batch
      redirectedFactory = destination
      if (selectedFactoryId.value !== originalFactory) return
      await router.replace({ query: { ...route.query, factory: destination, tab: 'receipts' } })
    }
    if (selectedFactoryId.value !== batch.factory_id) throw new Error('导入已保存，但页面厂区未切换成功；请切换到送货厂区查看导入批次')
    apiConnected.value = true
    applyReceiptImport(batch)
    reportEmptyImport(batch, '送货单')
    selectedReceiptFileName.value = file.name
    showReceiptDialog.value = receiptLines.length > 0
    if (batch.duplicate) {
      actionMessage.value = `送货单“${file.name}”已导入过，已恢复原复核批次 ${batch.id}；没有重复创建收料或库存。`
    } else if (redirectedFactory) {
      actionMessage.value = `已按送货对象切换到 ${activeFactory.value.shortName} 并导入：${actionMessage.value}`
    }
  } catch (error) {
    if (selectedFactoryId.value !== originalFactory && selectedFactoryId.value !== redirectedFactory) return
    reportActionFailure(importedBatch
      ? `送货单“${file.name}”已保存为批次 ${importedBatch.id}，但页面更新失败：${getApiErrorMessage(error)}。请在对应送货厂区刷新查看，勿重复导入。`
      : `送货单导入失败：${getApiErrorMessage(error)}`, importedBatch ? 'warning' : 'error')
  } finally {
    importingReceipt.value = false
  }
}

async function removeUnmatchedReceiptImport() {
  const batch = receiptImportBatch.value
  if (!batch || receiptImportStats.value.matched > 0) return
  if (!window.confirm(`确定删除送货单导入“${batch.original_filename}”吗？\n\n系统会同时删除本批次生成的异常记录；正式订单、收料单和库存不会受影响。`)) return
  deletingReceiptImport.value = true
  const factoryId = selectedFactoryId.value
  let deleted = false
  try {
    await cartonProcurementApi.deleteReceiptImport(factoryId, batch.id)
    deleted = true
    if (factoryId !== selectedFactoryId.value) return
    receiptImportBatch.value = null
    receiptImportRows.value = []
    receiptLines.splice(0)
    receiptBatchId.value = ''
    selectedReceiptFileName.value = ''
    receiptDeliveryNoteNo.value = ''
    receiptDeliveryDate.value = ''
    receiptAcceptanceDate.value = businessTodayIso()
    legacyReceiptCorrection.value = null; currentReceipt.value = null
    receiptFeedbackMessage.value = ''
    if (factoryId !== selectedFactoryId.value) return
    actionMessage.value = `送货单导入“${batch.original_filename}”已删除；其派生异常已清理，订单、收料和库存未受影响。`
  } catch (error) {
    if (factoryId === selectedFactoryId.value) reportActionFailure(deleted
      ? `送货单导入“${batch.original_filename}”已删除，异常列表刷新失败：${getApiErrorMessage(error)}。请刷新查看，勿重复删除。`
      : `送货单导入未删除：${getApiErrorMessage(error)}`, deleted ? 'warning' : 'error')
  } finally {
    deletingReceiptImport.value = false
  }
}

async function undoScheduleImport() {
  const batch = undoImportTarget.value
  if (!batch || undoingImport.value || undoImportReason.value.trim().length < 4 || !canUndoScheduleImport.value) return
  const factoryId = selectedFactoryId.value
  undoingImport.value = true
  try {
    const updated = await cartonProcurementApi.undoScheduleImport(factoryId, batch.id, undoImportReason.value.trim())
    await applyScheduleUndo(updated, factoryId)
  } catch (error) {
    if (selectedFactoryId.value === factoryId) reportActionFailure(`撤销未完成：${getApiErrorMessage(error)}`)
  } finally { undoingImport.value = false }
}

async function applyScheduleUndo(updated: CartonImportBatchResponse, factoryId = updated.factory_id) {
  const batch = updated
  if (selectedFactoryId.value !== factoryId) return
  scheduleWithdrawTarget.value = null
  clearWithdrawnWeekly(batch.id)
  clearWithdrawnInspection(batch.id)
  undoImportTarget.value = null
  await refreshAfterSavedAction(`已整批撤销 ${batch.original_filename} 的核对结果和异常工作项，原始记录保留；可重新导入该文件生成新批次。`, factoryId)
  await nextTick()
  if (selectedFactoryId.value === factoryId && activeTab.value === 'weekly-check' && weeklyCheckMode.value === 'HISTORY') {
    scheduleHistoryList.value?.focus({ preventScroll: true })
  }
}

function reportEmptyImport(batch: CartonImportBatchResponse, label: string) {
  if ((batch.parse_summary.row_count ?? batch.parse_summary.rows?.length ?? 0) > 0) return
  const reasons = batch.parse_summary.warnings?.filter(Boolean).join('；') || batch.parse_summary.message || '文件中没有可识别的业务明细，请核对工作表和表头'
  reportActionFailure(`${label}文件已接收，但未识别到有效明细：${reasons}。导入记录已保留，请核对原文件后重试。`, 'warning')
}

function refreshDemo() {
  if (activeTab.value === 'carton-marks') quickAssetRefresh.value++
  refreshDashboardSupplierNotices(() => loadBackendData(selectedFactoryId.value, { forceDashboard: true }))
  if (activeTab.value === 'audit') void loadAuditPage()
}
const splitOrder = ref<CartonOrderResponse | null>(null)
const canCreateSplits = computed(() => canIssuePurchaseOrders.value && !!splitOrder.value && (!splitOrder.value.supplier_acceptance?.issue_id || canAdjustSubmittedOrders.value) && responsibleForCustomer(splitOrder.value.customer_code))
function isRegularOrder(number: string) {
  return (orderRecords.value.find(order => order.order_no === number)?.order_kind || 'REGULAR') === 'REGULAR'
}

function splitEntryVisible(number: string) {
  if (!isRegularOrder(number)) return false
  const order = orderRecords.value.find(order => order.order_no === number)
  if (order && ['DRAFT', 'CONFIRMED'].includes(order.status) && !order.order_split && !order.split_records?.length) return canIssuePurchaseOrders.value
  return !!order && (['DRAFT', 'CONFIRMED', 'PENDING_SUPPLIER', 'PARTIALLY_RECEIVED'].includes(order.status) || !!order.split_records?.length || !!order.order_split || !!order.print_split)
}
const pendingSplitOrders = computed(() => usesDashboardWorkspace.value ? dashboardData.value?.pending_splits ?? [] : orderRecords.value.filter(order =>
  order.split_records?.some(plan => plan.status === 'PENDING_WAREHOUSE')))
async function openOrderSplit(number: string) {
  if (dashboardActive.value) {
    const factory = selectedFactoryId.value, generation = backendLoadGeneration
    const action = beginDashboardAction(), viewer = authStore.currentUser?.id
    const current = () => factory === selectedFactoryId.value && generation === backendLoadGeneration
      && activeTab.value === 'dashboard' && isCurrentDashboardAction(action) && viewer === authStore.currentUser?.id
    try {
      const [order] = await cartonProcurementApi.selectedOrders(factory, [number])
      if (!current()) return
      if (!order) throw new Error('订单已变化，请刷新看板')
      replaceOrderState(order)
    } catch (error) { if (current()) reportActionFailure(`拆单读取失败：${getApiErrorMessage(error)}`); return }
  }
  openOrderMoreMenu.value = ''
  splitOrder.value = orderRecords.value.find(order => order.order_no === number) ?? null
}
function closeOrderSplit() { invalidateDashboardAction(); splitOrder.value = null }
function orderSplitCompleted(result: import('@/api/cartonOrderDivisions').OrderDivision) {
  actionMessage.value = `已生成独立订单：${result.members.filter(member => member.role === 'CHILD').map(member => `${member.contract_no}（${member.order_no}）`).join('、')}。${result.supplier_notified ? '已通知供应商，请在现有变更待办跟进确认。' : '各订单可分别维护并发送。'}`
  closeOrderSplit()
  void loadBackendData(selectedFactoryId.value, { supersede: true, forceDashboard: true })
}
watch(customerViewScope, () => { clearUnifiedSelection(); orderPage.value = 1;
  void loadBackendData(selectedFactoryId.value, { supersede: true }) })
watch([selectedFactoryId, () => authStore.currentUser?.id, () => authStore.authorizationVersion,
  () => authStore.authzMode, () => authStore.currentUser?.identity?.effective_context_key,
  () => authStore.currentUser?.identity?.employment_epoch,
], () => {
  legacyReceiptCorrection.value = null
  responsibilities.value = emptyResponsibilities()
  responsibilityGeneration++
  // On ledger entry, start the order and customer reads before the auxiliary responsibility query.
  if (activeTab.value !== 'orders' || showOrderModal.value) void refreshResponsibilities()
}, { immediate: true })
watch(selectedFactoryId, () => { closeOrderSplit(); splitReceiptConfirmation.value = '' })
watch(showReceiptDialog, () => { splitReceiptConfirmation.value = '' })
const splitReceiptLines = computed(() => currentReceipt.value
  ? currentReceipt.value.lines.filter(line => line.order_line_id).map(line => ({ order_line_id: line.order_line_id!, effective_quantity: line.effective_quantity }))
  : selectedReceiptLines.value.filter(line => line.orderLineId).map(line => ({ order_line_id: line.orderLineId,
    effective_quantity: Math.max(0, receiptLineEffectiveQuantity(line)) })))
const hasReceiptSplits = computed(() => splitReceiptLines.value.some(line => orderRecords.value.some(order =>
  order.lines.some(paper => paper.id === line.order_line_id) && order.split_records?.some(plan => plan.status !== 'CANCELLED'))))
function refreshOrderFilters() {
  if (activeTab.value !== 'orders') return
  if (orderPage.value !== 1) orderPage.value = 1
  else void loadBackendData(selectedFactoryId.value, { supersede: true, ordersOnly: true })
}
watch([unifiedKind, selectedCustomer, orderStatusFilter, collaborationFilter, scheduleDifferenceOnly, orderDueFilter, orderDateRange, orderSort], refreshOrderFilters)
watch(globalSearch, () => {
  if (activeTab.value !== 'orders') return
  if (orderSearchTimer) clearTimeout(orderSearchTimer)
  orderSearchTimer = setTimeout(() => { orderSearchTimer = undefined; refreshOrderFilters() }, 250)
})
watch(visibleInspectionChecks, () => { inspectionPage.value = 1 })
watch(orderPage, () => { if (activeTab.value === 'orders') void loadBackendData(selectedFactoryId.value, { supersede: true, ordersOnly: true }) })
watchReceiptCorrectionScope()
watch([selectedFactoryId, specialViewerKey], () => { pricingTarget.value = null }, { flush: 'sync' })
watch(receiptPage, () => { if (activeTab.value === 'receipts') void loadBackendData(selectedFactoryId.value, { supersede: true }) })
watchAuditPage()
watch([selectedFactoryId, () => authStore.currentUser?.id, () => authStore.authorizationVersion], () => {
  markSearch.value = ''; masterSearch.value = ''; returnSearch.value = ''; payablesSearch.value = ''
  dateAdjustmentOrder.value = null
  resetAuditScope()
  inventoryBusinessKind.value = 'ALL'; inventoryPaperType.value = ''; inventoryUnit.value = ''
  receiptHistoryDateField.value = 'ACCEPTANCE'; receiptHistorySort.value = 'DESC'
  void loadAuditPage()
})
watch(weeklyCheckMode, () => {
  if (activeTab.value === 'weekly-check') void loadBackendData(selectedFactoryId.value, { supersede: true })
})
watch([selectedFactoryId, specialViewerKey], () => {
  previewScheduleSource.value = null; scheduleSummaryLocation.value = null
  resetHistory()
}, { flush: 'sync' })
watchHistoryFilters()
onBeforeUnmount(() => { invalidateInspection(); invalidateHistory() })
watch(activeTab, (tab, previous) => {
  if (tab !== previous) {
    invalidateInspection(); if (tab !== 'audit') invalidateAudit()
    invalidateDashboardAction()
    if (tab !== 'weekly-check') {
      scheduleSummaryLocation.value = null
      weeklyCheckMode.value = 'ORDER_GAP'
    }
    if (previous === 'dashboard') splitOrder.value = null
    if (usesDashboardWorkspace.value || ['dashboard', 'business-alerts'].includes(previous)) dashboardData.value = null
    void loadBackendData(selectedFactoryId.value, { supersede: true })
  }
})
watchDashboardFilters()
watch(specialViewerKey, () => {
  backendAuxGeneration++; customerReads.clear(); ledgerController?.abort()
  invalidateWeeklyImport()
  backendLoadGeneration++; masterGeneration++
  apiConnected.value = false; customerRecords.value = []; orderRecords.value = []; selectedOrderNos.value = []
  localOrders.splice(0); localInventoryBalances.splice(0); localClosings.splice(0)
  scheduleRuleRecords.value = []
  masterWorkspace.value = emptyMaster(); masterLoaded.value = false
  resetWeeklyBatch()
  resetInspection()
  receiptRecords.value = []; receiptDetailTarget.value = null
  dashboardData.value = null; invalidateDashboardAction()
  void loadBackendData(selectedFactoryId.value, { supersede: true })
})
onBeforeUnmount(() => {
  disposeDashboard()
  backendLoadGeneration++; backendAuxGeneration++
})
watch([activeTab, weeklyCheckMode], invalidateScheduleDraftTab, { flush: 'sync' })
watch([activeTab, selectedFactoryId], () => {
  ledgerController?.abort()
  if (orderSearchTimer) { clearTimeout(orderSearchTimer); orderSearchTimer = undefined }
}, { flush: 'sync' })
watch([() => authStore.currentUser?.id, () => authStore.currentUser?.identity?.employment_epoch ?? 1, selectedFactoryId], () => {
  resetEditorIdentity(() => {
    submitSupplierOrderNo.value = ''
    bulkSubmitSupplierOrderNos.value = []
    submittingSupplierOrder.value = false
  })
}, { flush: 'sync' })
watchEditorDraftLifecycle()
watch([
  savingOrder, submittingSupplierOrder, importingWeekly, importingInspection, importingReceipt,
  savingReceipt, confirmingReceipt, exportingOrderNo, exportingSelectedOrders,
  issuingPurchaseOrder, downloadingPurchaseOrderIssueId, issuingSelectedPurchaseOrders,
  deletingReceiptImport, inventoryOperationBusy, reversalBusy, undoingImport, deletingOrders,
  closingBusyId, pricingBusy, relocationBusy, replenishing, savingCustomer,
], (current, previous) => {
  if (current.some((value, index) => Boolean(value) && !previous[index])) clearActionNotice()
}, { flush: 'sync' })
const assistantCarton = ref<{ id: string; label: string; date_from: string; date_to: string } | null>(null)
const cartonSourceOpener = shallowRef<HTMLElement | null>(null)
const assistantInventoryScope = ref<ContextSelection['filters'] | null>(null)
const cartonSourceId = computed(() => typeof route.query.carton_record === 'string' ? route.query.carton_record : '')
const cartonSourceScopeValid = computed(() => route.query.factory === selectedFactoryId.value && isProductionFactoryContextId(String(route.query.factory)))
function selectAssistantCarton(id: string, label: string, dates = { date_from: '', date_to: '' }) {
  assistantCarton.value = { id, label, ...dates }
}
function invalidateAssistantCarton(id: string) { if (assistantCarton.value?.id === id) assistantCarton.value = null }
function closeCartonSource() {
  void router.replace({ query: { ...route.query, carton_record: undefined, carton_from: undefined, carton_to: undefined } })
}
function openAssistantCarton(event: MouseEvent) {
  const selected = assistantCarton.value
  if (!selected) return
  cartonSourceOpener.value = event.currentTarget instanceof HTMLElement ? event.currentTarget : null
  void router.replace({ query: { ...route.query, factory: selectedFactoryId.value, carton_record: selected.id,
    tab: isCartonInventoryIdentity(selected.id) ? 'inventory-summary' : 'orders',
    carton_from: selected.date_from || undefined, carton_to: selected.date_to || undefined } })
}
const cartonNavigationMessage = computed(() => {
  const pending: Array<[unknown, string]> = [
    [savingOrder.value, '保存纸箱订单'], [savingReceipt.value || confirmingReceipt.value || (mobileWorkspace.value === 'receive' && supplierReceivingRef.value?.saving), '保存收料并确认入库'],
    [savingCustomer.value, '保存客户资料'], [inventoryOperationBusy.value, '提交库存操作'],
    [submittingSupplierOrder.value, '发送采购单给供应商'],
    [importingWeekly.value, '导入客户排期'], [importingInspection.value, '导入验货排期'], [importingReceipt.value, '导入收料资料'],
    [issuingPurchaseOrder.value || issuingSelectedPurchaseOrders.value, '生成采购单版本'],
    [closingBusyId.value, '处理月结'], [pricingBusy.value, '保存核价结果'],
    [relocationBusy.value, '提交调仓'], [replenishing.value, '提交补单'], [deletingOrders.value, '删除订单'],
    [undoingImport.value, '撤销导入'], [receiptCorrectionBusy.value || reversalBusy.value, '处理收料冲销或更正'],
  ]
  const running = pending.find(([enabled]) => enabled)
  if (running) return `正在${running[1]}，请等待完成后再切换页面。`
  if (showStocktake.value && stocktakeWorkspace.value?.navigationBlocked)
    return stocktakeWorkspace.value.navigationBlockMessage || '库存盘点尚未处理完成，请先保存草稿或返回库存台账。'
  if (showInventoryImport.value && openingInventoryWorkspace.value?.navigationBlocked)
    return openingInventoryWorkspace.value.navigationBlockMessage || '期初库存尚未处理完成，请先完成或关闭当前预览。'
  const editors: Array<[unknown, string]> = [
    [summaryActions.dialogOpen.value, '排期核对'],
    [scheduleBatchOpen.value, '同货号批量下单'],
    [showOrderModal.value, '纸箱订单编辑'], [showReceiptDialog.value, '收料登记'], [showCustomerModal.value, '客户资料编辑'],
    [showInventoryOperation.value, '库存出入库／调整'], [mobileIssuePhotoOpen.value, '领料单核对'], [showInventoryRelocation.value, '库存调仓'],
    [priceCorrectionOpen.value || pricingTarget.value, '收料核价'], [correctionOrderNo.value, '订单资料更正'],
    [mergeOrderNo.value, '订单合并'], [splitOrder.value, '订单拆单'], [dateAdjustmentOrder.value, '订单交期调整'],
    [rushDialogOrder.value, '催货'], [appendOrderNo.value, '追加订单'], [reduceOrderNo.value, '订单减量'],
    [replenishTarget.value, '补单'], [receiptCorrectionTarget.value, '收料更正'], [closingDecision.value, '月结确认'],
    [deleteOrderTarget.value || deleteOrderTargets.value.length, '删除订单确认'], [undoImportTarget.value, '撤销导入确认'],
    [batchAppendOpen.value, '批量追加'], [demandImportOpen.value, '订单导入'],
    [orderStockActionTarget.value, '订单库存操作'],
    [submitSupplierOrderNo.value || bulkSubmitSupplierOrderNos.value.length, '发送采购单确认'], [cancelOrderNo.value, '取消订单确认'],
  ]
  const editor = editors.find(([enabled]) => enabled)
  return editor ? `已打开“${editor[1]}”，请先完成或关闭该操作，再切换页面或打开其他记录。` : ''
})
watch(cartonNavigationMessage, (message, previous) => {
  // Clear/update only this guard's warning; unrelated operation failures stay visible.
  if (previous && actionMessage.value === previous) actionMessage.value = message
  if (previous && actionNoticeTone.value === 'warning' && actionNoticeMessage.value === previous) {
    actionNoticeMessage.value = message
  }
}, { flush: 'sync' })
const cartonOwner = specialViewerKey.value
function canLeaveCarton() {
  if (cartonOwner !== specialViewerKey.value || !cartonNavigationMessage.value) return true
  reportActionFailure(cartonNavigationMessage.value, 'warning')
  return false
}
onBeforeUnmount(registerCartonNavigationGuard(canLeaveCarton))
onBeforeUnmount(registerAssistantSelection('carton-procurement', () => {
  if (cartonOwner !== specialViewerKey.value) return null
  const failed = (reason: string) => cartonSelection(selectedFactoryId.value, [], { scope_error: reason })
  if (cartonSourceId.value && !assistantCarton.value) return failed('原记录正在读取或已不可用，请完成读取后再带入曜灵。')
  if (activeTab.value === 'orders' && unifiedSelectionCount.value) {
    if (!selectionComplete.value) return failed('选中订单尚未完整读取，请刷新后重试。')
    return cartonSelection(selectedFactoryId.value, selectedUnifiedEntries.value.map(entry => `${entry.kind}:${entry.order.order_no}`), {})
  }
  if (assistantCarton.value) {
    const selection = assistantCarton.value
    return cartonSelection(selectedFactoryId.value, [selection.id], isCartonInventoryIdentity(selection.id)
      ? { view: 'inventory', date_from: selection.date_from, date_to: selection.date_to } : {})
  }
  if (activeTab.value === 'inventory-summary') return assistantInventoryScope.value
    ? cartonSelection(selectedFactoryId.value, [], assistantInventoryScope.value) : failed('库存汇总尚未读取成功，请重试后再查询。')
  if (activeTab.value !== 'orders') return failed('本子页尚未接入业务读取；请在订单管理或库存汇总中选择范围。')
  if (!apiConnected.value || backendLoading.value) return failed('订单台账尚未读取成功，请重试后再查询。')
  return cartonSelection(selectedFactoryId.value, [], { view: 'orders', responsibility_scope: customerViewScope.value,
    kind: unifiedKind.value, customer_name: selectedCustomer.value === '全部客户' ? '' : selectedCustomer.value,
    status_filter: orderStatusFilter.value === 'ALL' ? '' : orderStatusFilter.value, collaboration_filter: collaborationFilter.value, schedule_difference: Number(scheduleDifferenceOnly.value),
    due_filter: orderDueFilter.value, sort: orderSort.value, search: globalSearch.value.trim(),
    date_from: orderDateRange.value.start?.toString() ?? '', date_to: orderDateRange.value.end?.toString() ?? '' })
}))
watch([selectedFactoryId, specialViewerKey], () => { assistantCarton.value = null; assistantInventoryScope.value = null }, { flush: 'sync' })

const dashboardTab = {
  pendingSplitOrders, dashboardActive, dashboardData, openOrderSplit, setActiveTab,
  businessAlertSummary, dashboardReadStatus, canReviewSupplierDeliveries, dashboardAuxReady,
  supplierReminderLoading, pendingSupplierReminders, supplierReminderError,
  supplierReminderTotal, canReadRegularCarton, openBusinessAlertDetails,
  businessAlertCategories, backendLoading, apiConnected, businessAlertCategorySummary,
  dashboardBusinessReminders, businessAlertLabel, businessAlertActionBusy,
  openBusinessAlertOrder, businessAlertActionLabel, supplierChangeOpen,
  supplierChangeCountLabel, openSupplierNotices, supplierNoticeChips, supplierNoticeFilter,
  supplierNoticeCount, supplierChangeState, promiseChangeError, promiseNotices,
  promiseChangeLoading, promiseNoticeTotal, promiseNoticeMore, openPromiseOrder,
  promiseAcking, acknowledgePromise, promiseLate, openLatePromiseOrders, loadPromiseChanges,
  supplierChangeContext, supplierChangeShowClosed, selectedFactoryId, supplierTaskFilter,
  supplierChangePendingHandler, loadSupplierReminders, supplierReminderRoute,
  openFollowUpOrders, pendingOrderCount, openDashboardSchedule, weeklyAttentionCount,
  inventoryBalanceSummary, stocktakeReviewCount, openStocktakeDocument,
  elements: { supplierChangeTasksRef },
}
export type DashboardTabModel = typeof dashboardTab

const orderLedgerTab = {
  specialOnlyAccess, customerViewScope, responsibilities,
  selectedDemandFile, orderImportMenuOpen, apiConnected, orderImportTrigger, orderImportKind,
  canIssuePurchaseOrders, openOrderImport, pendingRegularImport, canCreateSpecial,
  pendingDemandImport, newOrderEntryOpen, showOrderModal,
  specialDialogOpen, startNewOrder, orderDueSummary, orderDueFilter, backendLoading,
  pageReadErrors, secondaryOrderFilters, scheduleDifferenceOnly, collaborationFilter,
  collaborationOptions, orderDateRange, orderSort, clearOrderFilters, canDeleteOrders,
  orderStatusFilter, unifiedKind, selectedCustomer, customerFilterOptions, orderStatusOptions,
  unifiedSelectionCount, selectedUnifiedSummary, visibleUnifiedIds, clearUnifiedSelection,
  removeUnifiedSelection, selectedSubmittableOrderCount, submittingSupplierOrder,
  openBulkSubmitSupplierOrders, selectedOrderNos,
  issuingSelectedPurchaseOrders, issueSelectedPurchaseOrders, exportingSelectedOrders,
  exportSelectedPurchaseOrders, canBatchAppend, batchAppendOpen, pendingAppend,
  selectedOrdersCanCancel, cancellingOrder, openBulkCancelOrders, selectedOrdersCanDelete,
  deletingOrders, openBulkDeleteOrders, combinedPurchaseOrderMessage,
  combinedPurchaseOrderTone, allVisibleOrdersSelected, displayedUnifiedEntries,
  toggleVisibleOrders, ledgerDisplayRows, splitChildRow, ledgerRow, toggleLedgerSelection,
  heldMaterialCorrection, correctionOrderNo, showSupplierAcceptanceInLedger,
  supplierAcceptanceDescription, supplierAcceptanceTone, supplierAcceptanceShortLabel,
  supplierAcceptance, openSpecialDetails, previewSpecialDetails, closeSpecialDetailsPreview,
  openOrderSplit, canEditConfirmedOrder, openSubmitSupplierOrder, canReceiveOrder,
  openManualReceipt, openPurchaseOrderDialog, canEditDraft, canAppendOrder,
  canReduceSubmittedOrder, canReplenishOrder, splitEntryVisible, materialCorrectionEntry,
  openOrderMoreMenu, openEditOrderModal, isRegularOrder, mergeOrderNo, savingOrder,
  copyOrderInformation, canManageRush, openRushDialog, canAdjustOrderDates,
  openDateAdjustment, replenishing, openReplenishOrder, switchQuantityTab,
  canWriteCartonInventory, responsibleForOrder, orderRecords, openUndoReplenishment,
  canReturnOrder, openOrderStockReturn, showDeleteOrder, canCancelUnreceivedOrder,
  openCancelOrder, canDeleteOrder, orderDeleteHint, openDeleteOrder, previewOrderDetails,
  closeOrderDetailsPreview, openOrderDetails, orderReadPending, orderTotal, orderPage,
  orderPageCount, orderPageSize, ledgerSplitChildren,
  elements: { demandFileInput },
}
export type OrderLedgerTabModel = typeof orderLedgerTab

const businessAlertsTab = {
  setActiveTab, selectedFactoryId, selectedCustomer, globalSearch, businessAlertStatusFilter,
  businessAlertKindFilter, dashboardActive, dashboardAlertTotal, dashboardReadStatus,
  visibleBusinessOrderAlerts, businessAlertClass, businessAlertLabel,
  businessAlertStatusLabel, orderStatusLabel, formatNumber, businessAlertActionBusy,
  businessAlertActionLabel, openBusinessAlertOrder, openAlertSource,
  dashboardPageCount, dashboardPage, backendLoading,
}
export type BusinessAlertsTabModel = typeof businessAlertsTab

function refreshHuakangBSchedule() {
  summaryRevision.value++
  void refreshScheduleEvidence()
}


const scheduleMarkPreview = ref<ScheduleMarkPreview | null>(null)
const scheduleMarkViewer = computed(() => canReadRegularCarton.value && canReadAnyMarks.value && apiConnected.value
  ? JSON.stringify([specialViewerKey.value, customerViewScope.value]) : '')
function previewScheduleMarks(preview: ScheduleMarkPreview) {
  if (scheduleMarkViewer.value) scheduleMarkPreview.value = preview
}
const scheduleSendBusy = ref('')
let scheduleSendGeneration = 0
let scheduleConfirmation: Pick<CartonOrderResponse, 'id' | 'order_no' | 'customer_code'> | null = null
function invalidateScheduleSend() {
  scheduleSendGeneration++
  scheduleSendBusy.value = ''
  scheduleMarkPreview.value = null
  if (scheduleConfirmation && !submittingSupplierOrder.value) closeSubmitSupplierDialog()
}
watch([selectedFactoryId, specialViewerKey, activeTab, weeklyCheckMode, customerViewScope, scheduleMarkViewer,
  canIssuePurchaseOrders, apiConnected, showScheduleSummary, summaryRevision], invalidateScheduleSend, { flush: 'sync' })
watch(submitSupplierOrderNo, number => {
  if (number !== scheduleConfirmation?.order_no) scheduleConfirmation = null
}, { flush: 'sync' })
function confirmCheckedOrder() {
  if (scheduleConfirmation) {
    const order = orderRecords.value.find(item => item.order_no === submitSupplierOrderNo.value)
    if (!order || order.id !== scheduleConfirmation.id || order.order_no !== scheduleConfirmation.order_no
      || order.customer_code !== scheduleConfirmation.customer_code || order.factory_id !== selectedFactoryId.value
      || order.status !== 'CONFIRMED' || !canWorkSummary(order.customer_code)) {
      closeSubmitSupplierDialog()
      reportActionFailure('订单状态或权限已变化，请刷新排期后核对。')
      return
    }
  }
  return confirmSubmitSupplierOrder()
}
function canSendSummary(row: ScheduleSummaryRow) {
  return row.factory_id === selectedFactoryId.value && row.supplier_send_candidate === true && row.queue === 'ATTENTION'
    && !row.can_review && !row.can_order && row.orders.length === 1 && row.orders[0]?.status === 'CONFIRMED'
    && !!row.customer_code && canWorkSummary(row.customer_code)
    && !row.candidate_orders?.length && !row.review_decision
}

function openSummarySend(row: ScheduleSummaryRow) {
  if (!showScheduleSummary.value || !canSendSummary(row)) return
  return readScheduleSendOrder({ order_no: row.orders[0]!.order_no, customer_code: row.customer_code }, row.orders[0]!.order_no)
}

async function readScheduleSendOrder(candidate: { order_no: string; customer_code: string; id?: string }, key: string) {
  if (!apiConnected.value || scheduleSendBusy.value || submittingSupplierOrder.value || submitSupplierOrderNo.value) return
  const factory = selectedFactoryId.value, viewer = specialViewerKey.value
  const generation = ++scheduleSendGeneration
  const current = () => generation === scheduleSendGeneration && factory === selectedFactoryId.value && viewer === specialViewerKey.value
    && showScheduleSummary.value && activeTab.value === 'weekly-check'
  scheduleSendBusy.value = key
  try {
    const matches = await cartonProcurementApi.selectedOrders(factory, [candidate.order_no])
    const order = matches.length === 1 ? matches[0] : undefined
    if (!current() || submitSupplierOrderNo.value || bulkSubmitSupplierOrderNos.value.length) return
    if (!order || (candidate.id && order.id !== candidate.id) || order.order_no !== candidate.order_no
      || order.factory_id !== factory || order.customer_code !== candidate.customer_code || order.status !== 'CONFIRMED'
      || !canIssuePurchaseOrders.value || !responsibleForCustomer(order.customer_code)) {
      reportActionFailure('订单状态或权限已变化，请刷新排期后核对。'); return
    }
    replaceOrderState(order, { refreshSchedule: false })
    scheduleConfirmation = { id: order.id, customer_code: order.customer_code, order_no: order.order_no }
    openSubmitSupplierOrder(order.order_no)
  } catch (error) {
    if (current()) reportActionFailure(`订单读取失败：${getApiErrorMessage(error)}`)
  } finally { if (generation === scheduleSendGeneration) scheduleSendBusy.value = '' }
}

const weeklyScheduleTab = {
  cartonNavigationMessage,
  scheduleMarkViewer, previewScheduleMarks, scheduleSendBusy, invalidateScheduleSend, openSummarySend, canSendSummary,
  route, leaveLegacyScheduleLink, showScheduleSummary, verifiedScheduleDraft, showOrderModal,
  singleScheduleDraftBusy, openVerifiedScheduleDraftSource, discardVerifiedScheduleDraft,
  specialViewerKey, selectedFactoryId, summaryActions, canReadRegularCarton, canAdjustSummary,
  scheduleSummaryLocation, summaryRevision, summaryInitialCustomer, globalSearch,
  summarySearchSubmit, canWorkSummary, canMarkSummary, scheduleBatchBusy,
  canIssuePurchaseOrders, savedScheduleDraft, scheduleNeedsVerification,
  savedSingleScheduleDraft, resumeScheduleOrderDraft, resumeScheduleBatch, openScheduleSource,
  weeklyCheckMode, importWeeklyFile, weeklyImportCustomerCode, importingWeekly, apiConnected, refreshHuakangBSchedule,
  canUndoScheduleImport, weeklyImportCustomers, weeklyImportCustomer, weeklyImportScope,
  inspectionAdvanceDays, handleInspectionFile,
  importingInspection, triggerInspectionImport, selectedInspectionFileName,
  scheduleHistoryError, importDetailError, scheduleHistoryLoading,
  importDetailLoading, pagedInspectionChecks, toneClass, visibleInspectionChecks,
  inspectionPage, inspectionPageCount, latestScheduleHint, historyTotal, historyType,
  historyTypeOptions, historyCustomer, historyCustomerOptions, historyStatus,
  historyStatusOptions, historyDateFrom, historyDateTo, historyDateInvalid,
  historyCustomerOptionsError, refreshHistoryCustomerOptions, historyItems, historyTypeLabel,
  historyReviewCount, historyAsOf, openHistoryBatch, undoingImport, scheduleWithdrawTarget,
  undoImportTarget, undoImportReason, historyLoading, historyError, historyPage,
  goHistoryPage, historyPageCount, HISTORY_PAGE_SIZE,
  elements: { inspectionFileInput, scheduleHistoryList },
}
export type WeeklyScheduleTabModel = typeof weeklyScheduleTab

const receivingTab = {
  mobileWorkspace, receiptPage, openReceiptPage, pendingReceiptEntries, receiptPlannedDueFrom,
  receiptPlannedDueTo, receiptOrderSort, receiptDueCalendarValue, clearReceiptOrderFilters,
  manualReceiptSelection, apiConnected, openManualReceipt, clearManualReceiptSelection,
  removeManualReceiptSelection, receiptBusinessKind, selectedCustomer, customerFilterOptions,
  receiptContractKey, selectReceiptContract, receiptContractOptions, receiptSourceState,
  toggleVisibleReceiptOrders, toggleReceiptSource,
  formatMonthDay, specialKindLabels, formatNumber, toneClass,
  orderTone, specialStatusLabel, specialDueReminder, openSpecialDetails,
  previewSpecialDetails, closeSpecialDetailsPreview, expandedReceiptSources,
  pendingReceiptPaperCount, receiptEntryMode, currentReceipt, showReceiptDialog,
  receiptLines, savingReceipt, selectReceiptPaper,
  manualReceiptOrderNos, toggleReceiptOrder, setReceiptSourceSelection, customerPoForOrder,
  orderMaterialBreakdown, fullyReservedReceiptOrders, usageLabel, orderDueReminder,
  supplierAcceptance, previewOrderDetails, closeOrderDetailsPreview, openOrderDetails,
  manualReceiptOrders, backendLoading, globalSearch, receiptViewScope, selectedFactoryId,
  route, supplierReceiptEntryPapers, refreshDemo, openSupplierReceiptReversal,
  orderFromSupplierDelivery, clearSupplierReceiptFocus, customerRecords,
  inventoryReportRefreshKey, canCorrectReceipt, receiptHistoryStartsPending,
  showReceiptDetails, openReceiptCorrection, openReceiptHistoryDocument,
  clearReceiptHistoryFilters, openPriceCorrection,
  elements: { receiptNavigation, receiptDialogTrigger, supplierReceivingRef },
}
export type ReceivingTabModel = typeof receivingTab

const inventoryTab = {
  stocktakePrefill, countSelectedInventory,
  showStocktake, activeTab, stocktakeSearch, selectedFactoryId, stocktakeSourceId,
  specialViewerKey, apiConnected, selectedInventoryBalances, refreshInventoryLedger,
  showInventoryImport, currentOrderDraftContext, canWriteCartonInventory, customerRecords,
  inventoryLocations, openingInventoryImported, openPriceCorrection, showInventoryMoney,
  inventoryReadPending, pageReadErrors, localInventoryBalances, inventoryBalanceSummary,
  inventoryBalances, inventoryBusinessKind, inventoryPaperType, inventoryUnit,
  inventoryBalanceDateFrom, inventoryBalanceDateTo, inventoryBalanceSort, inventoryKindLabels,
  inventoryPaperOptions, inventoryUnitOptions, inventoryBalanceDateRange,
  hasInventoryBalanceFilters, clearInventoryBalanceFilters, selectedInventoryTargetIds,
  openInventoryOperation, selectedCustomer,
  customerFilterOptions, warehouseFilter, locationFilter,
  toggleVisibleInventoryBalances, inventoryBalanceLatestDocumentNo, customerPoForLine,
  inventoryOrderLines, inventoryQuantity, canManageClosingPrices, openPriceConfirmation,
  inventoryQuantityNotes, openInventoryRelocation, inventoryMovementDateRange,
  clearMovementFilters, inventoryMovementFilter, visibleMovements, toneClass,
  movementCanReverse, openInventoryReversal, movementHistoryLoading, movementHistoryError,
  actionMessage, reportActionFailure, clearActionNotice,
  reloadMovementHistory, movementHistoryTotal, movementPage, movementPageCount,
  movementPageSize,
  elements: { stocktakeWorkspace, openingInventoryWorkspace },
}
export type InventoryTabModel = typeof inventoryTab

const monthClosingTab = {
  closingNavigation, closingView, selectClosingView, selectedFactoryId, specialViewerKey,
  moneyReference, monthlyPeriod, monthlyCurrency, monthlySearch, inventoryReportRefreshKey,
  apiConnected, openPriceCorrection, openMonthlyReceipt, openMonthlyReturn, returnSearch,
  monthlyReturnSource, payablesSearch, closingQueryPeriod, openStocktakeDocument, setActiveTab,
  closingStatusFilter, selectedCustomer, globalSearch, customerFilterOptions, closingPeriod,
  closingBusyId, canManageClosingPrices, generateClosingSnapshot, visibleClosings,
  closingQuantityText, formatMoney, closingRecord, toneClass, closingButtonDisabled,
  closingButtonHint, advanceClosing, closingButtonLabel, canFinalizeClosing,
  openClosingDecision, closingRecords, openPriceConfirmation, stocktakePriceLabel,
  elements: { payablesRef },
}
export type MonthClosingTabModel = typeof monthClosingTab

const auditTab = {
  auditDateFrom, auditDateTo, auditSort, hasAuditFilters, clearAuditFilters, auditTotal,
  visibleAuditRecords, auditLoading, loadAuditPage, auditActorFilter, auditActorOptions,
  auditEventFilter, auditEventOptions, auditEventLabel, auditEntityLabel, expandAudit,
  auditDetailBusy, auditDetailErrors, auditDetails, auditDetailSummary, auditError, auditPage,
}
export type AuditTabModel = typeof auditTab

const inventoryOperationDialogs = {
  showInventoryRelocation, relocationBusy, restoreInventoryFocus, relocationTarget,
  submitInventoryRelocation, formatNumber, relocationLocation, inventoryLocations,
  selectedFactoryId, refreshLocations, relocationQuantity, relocationNote, relocationFeedback,
  apiConnected, authStore, showInventoryOperation, setInventoryDialogOpen, mobileIssueEditor,
  focusMobileIssue, inventoryBulkMode, submitBulkInventoryOutbound, submitInventoryOperation,
  inventoryOperationBusy, selectedInventoryBalances, inventoryBulkQuantities,
  mobileIssueRequested, bulkWorkshops, workshops, bulkOutboundRemaining,
  removeMobileIssuePosition, inventoryTargetId, selectInventoryTarget,
  operableInventoryBalances, customerPoForLine, inventoryOperationQuantity,
  selectedInventoryBalance, inventoryOperationDocumentNo, outboundMoneySummary, outboundKind,
  inventoryReturnDate, returnSuppliers, returnDocuments, businessTodayIso, outboundWorkshop, outboundKinds,
  inventoryOperationReason, inventoryOutboundReasons, inventoryOperationFeedback,
  selectedInventoryTargetIds,
}
export type InventoryOperationDialogsModel = typeof inventoryOperationDialogs

const receiptEntryDialog = {
  showReceiptDialog, blockedManualReceiptOrders, restoreReceiptFocus, receiptEntryMode,
  manualReceiptDialogSelection, blockedReceiptLoading, blockingReceiptPapers,
  receiptQuantityLabel, blockedReceiptIncomplete, openBlockedReceiptHistory,
  receiptDeliveryNoteNo, currentReceipt, savingReceipt, receiptFeedbackTone,
  receiptFeedbackMessage, receiptDeliveryDate, receiptAcceptanceDate, receiptLocationsError,
  receiptLocationsLoading, availableReceiptLocations, loadReceiptLocations,
  receiptCorrectionNote, manualReceiptSelection, selectedReceiptLines, receiptTotalLabel,
  manualReceiptWillCompleteOrder, manualReceiptOrders, manualReceiptOrderNos,
  receiptDialogRows, derivedManualReceipt, selectAllImportedArrival, selectReceiptPaper,
  activeCustomers, orderRecords, canReadMarks, isRegularOrder, openMarkLibrary,
  customerPoForLine, formatNumber, receiptLineEffectiveQuantity, receiptDialogLocations,
  selectedFactoryId, freeReplacement, clearReceiptZeroPriceChoice, receiptLineGrossQuantity,
  moneyReference, hasExplicitZeroReceiptPrice, usesWarehouseReceipt, updateReceiptActual,
  receiptEffectiveLabel, receiptReplacementNeedsReview, receiptReplacementOptions,
  changeReceiptReplacement, removeAdHocReceiptLine, hasReceiptSplits, splitReceiptLines,
  splitReceiptConfirmation, saveReceiptFeedback, confirmingReceipt, confirmCurrentReceipt,
  receiptConfirmButtonLabel,
  elements: { manualDeliveryNoteInput, manualDeliveryDateInput, manualAcceptanceDateInput },
}
export type ReceiptEntryDialogModel = typeof receiptEntryDialog

const orderDetailsDialog = {
  orderDetailRow, orderDetailPinned, orderDetailRecord, closeOrderDetails, apiConnected,
  openOrderDetailPurchaseOrder, canIssuePurchaseOrders, saveOrderSupplement, supplementCode,
  orderCustomers, supplementContract, supplementItem, supplementReason, supplementBusy,
  canSaveSupplement, specialKindLabels, customerPoForOrder, detailMissingValue, formatNumber,
  formatMonthDay, orderDetailSourceLine, formatUnitsPerCarton, orderDetailRequiredQuantity,
  orderDetailReceivedQuantity, orderDetailRemainingQuantity, orderDetailProgress,
  orderDetailPaperWeights, selectedFactoryId, canReadRegularCarton, specialViewerKey,
  openScheduleSource, orderDetailScheduleId, detailScheduleDifference, detailScheduleRetry,
  supplierAcceptanceTone, supplierAcceptance, supplierAcceptanceDescription,
}
export type OrderDetailsDialogModel = typeof orderDetailsDialog

const purchaseOrderEditor = {
  showOrderModal, editingOrderNo, specialEditor, savingOrder, singleScheduleDraftBusy,
  supplierOrderSource, apiConnected, canCreateSpecial, canIssuePurchaseOrders,
  waitingScheduleDraftChoice, frozenScheduleSubmission, scheduleRetryVerified,
  orderCreateLabel, createLocalOrder, closeOrderForm, orderFeedbackMessage, orderDraftNotice,
  orderDraftStorageError, orderDraftStatus, hasStoredOrderDraft, resumeNewOrderDraft,
  savedSingleScheduleDraft, clearNewOrderDraft, verifiedScheduleDraft,
  openVerifiedScheduleDraftSource, discardVerifiedScheduleDraft, scheduleOrderSource,
  scheduleDuplicateCandidates, scheduleOtherPoCandidates, orderForm, copiedOrderNo,
  editingOrderStructureLocked, editorKind, orderEditorKinds, orderEditorKindLocked,
  switchNewOrderKind, orderDraftCustomerQuery, orderCustomers, customerRecords, masterLoaded,
  masterWorkspace, responsibilityLoading, responsibilityError, createOrderCustomer,
  refreshResponsibilities, orderMasterRules, applyMaster, packScoped, chosenMaster, showHistoryItemSuggestions,
  historyItemSuggestionsLoading, historyItemSuggestions, historyItemSuggestionsError,
  applyHistoryItemSuggestion, historyItemMatchLabel, formatMonthDay,
  selectedHistoryItemSource, editingOrderRecord, orderDueDateManual, orderLeadDays,
  dateOffsetIso, orderSafetyLeadWarning, workshops, masterError, addOrderMaterialLine,
  suggestOrderQuantityMode, orderPackagingOptions, paperQualitySuggestions,
  specificationSuggestions, orderUnitOptions, newPaperDimensionUnit, removeOrderMaterialLine,
  orderFormDemands, manualOrderQuantity, restoreOrderQuantity, orderFormQuantityLines,
  orderChangeReason, purchaseCheckGeneration, confirmSchedulePurchase,
  elements: { orderFeedbackElement },
}
export type PurchaseOrderEditorModel = typeof purchaseOrderEditor
</script>

<template>
  <main tabindex="-1" class="bg-slate-100 text-[13px] leading-relaxed text-slate-900" :class="activeTab === 'dashboard' && !mobileWorkspace ? 'flex min-h-dvh flex-col' : 'min-h-screen'" data-yl-help="carton-procurement.overview">
    <CartonActionNotice :message="actionNoticeMessage" :tone="actionNoticeTone" @dismiss="clearActionNotice" />
    <header v-if="mobileWorkspace" class="sticky top-0 z-30 border-b border-slate-200 bg-white">
      <div class="mx-auto flex min-h-16 max-w-xl items-center gap-3 px-4">
        <RouterLink :to="mobileWorkspace === 'home' ? warehouseDepartmentRoute : mobileDestination('home')" class="flex size-11 shrink-0 items-center justify-center rounded-lg border border-slate-200 text-slate-700" :aria-label="mobileWorkspace === 'home' ? '返回仓管模块' : '返回纸箱仓库首页'">
          <ArrowLeft class="size-5" aria-hidden="true" />
        </RouterLink>
        <div class="min-w-0 flex-1 py-2">
          <h1 class="text-lg font-bold leading-tight">{{ mobileWorkspace === 'home' ? '纸箱仓库' : mobileWorkspace === 'receive' ? '供应商收料' : '车间发料' }}</h1>
          <p class="mt-0.5 text-xs font-medium text-slate-600">{{ activeFactory.shortName }}</p>
        </div>
        <AccountMenu v-if="mobileWorkspace === 'home'" />
      </div>
    </header>
    <header v-else class="sticky top-0 z-40 border-b border-slate-200 bg-white/95 backdrop-blur">
      <div class="mx-auto flex max-w-[1720px] flex-wrap items-center gap-3 px-4 py-2.5 sm:px-5">
        <RouterLink
          :to="warehouseDepartmentRoute"
          class="inline-flex h-9 shrink-0 items-center gap-2 whitespace-nowrap rounded-lg border border-slate-200 bg-white px-3 text-[12px] font-semibold text-slate-600 transition hover:border-slate-300 hover:text-slate-950"
        >
          <ArrowLeft class="size-4" aria-hidden="true" />
          <span class="hidden sm:inline">PMC / 仓管模块</span>
          <span class="sm:hidden">返回</span>
        </RouterLink>

        <div class="flex min-w-0 items-center gap-2.5">
          <span class="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-teal-700 text-white">
            <PackageCheck class="size-5" aria-hidden="true" />
          </span>
          <div class="min-w-0">
            <div class="truncate text-[15px] font-bold leading-tight">纸箱采购协同</div>
            <div class="hidden truncate text-[11px] text-slate-400 sm:block">Carton Procurement · 下单 / 收料 / 库存 / 月结</div>
          </div>
        </div>

        <label v-if="!stocktakeWorkspace?.showingRecords" class="relative order-last w-full lg:order-none lg:ml-1 lg:w-auto">
          <Search class="pointer-events-none absolute left-2.5 top-1/2 size-4 -translate-y-1/2 text-slate-400" aria-hidden="true" />
          <input
            v-model="activeHeaderSearch"
            aria-label="顶部搜索"
            :placeholder="headerSearchPlaceholder"
            @keydown.enter="activeTab === 'weekly-check' && showScheduleSummary && summarySearchSubmit++"
            class="h-8 w-full lg:w-72 rounded-lg border border-slate-200 bg-slate-50 pl-8 pr-3 text-[12px] outline-none transition focus:border-teal-500 focus:bg-white"
          >
        </label>

        <div class="ml-auto flex w-full items-center justify-end gap-2 sm:w-auto">
          <span class="hidden h-8 items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2.5 text-[12px] font-medium text-slate-600 md:inline-flex">
            <Building2 class="size-4" aria-hidden="true" />
            当前厂区：{{ activeFactory.shortName }}
          </span>
          <button ref="usageGuideTrigger" type="button" aria-label="打开纸箱使用教程" title="纸箱模块使用教程" class="inline-flex h-8 shrink-0 items-center gap-1.5 rounded-lg border border-teal-200 bg-teal-50 px-2 text-xs font-semibold text-teal-800 hover:bg-teal-100 sm:px-3" @click="showUsageGuide = true"><BookOpen class="size-4" aria-hidden="true" /><span class="hidden sm:inline">使用教程</span></button>
          <RouterLink v-if="canReadRegularCarton && businessInboxRecipient" :to="{ path: '/modules/pmc-warehouse/customer-order-inbox', query: { factory: selectedFactoryId, recipient: businessInboxRecipient } }"
            class="inline-flex h-8 shrink-0 items-center rounded-lg border border-slate-200 px-3 text-xs font-semibold text-slate-600 hover:bg-slate-50">业务通知</RouterLink>
          <CartonFeedbackCenter ref="feedbackCenter" :factory-id="selectedFactoryId" :factory-name="activeFactory.shortName" :viewer-key="`${authStore.currentUser?.id ?? ''}:${authStore.currentUser?.authorization_version ?? ''}`" />
          <NotificationCenter />
          <AccountMenu />
        </div>
      </div>

      <nav class="mx-auto flex max-w-[1720px] flex-wrap items-center gap-1 px-4 sm:px-5" aria-label="纸箱采购协同功能">
        <button
          v-for="tab in specialOnlyAccess ? tabs.filter(item => item.id === 'orders') : tabs"
          :key="tab.id"
          type="button"
          class="inline-flex items-center gap-1.5 whitespace-nowrap rounded-t-lg px-3 py-2 text-[12px] font-semibold transition"
          :class="activeModule === tab.id ? 'bg-teal-700 text-white' : 'text-slate-500 hover:bg-slate-50 hover:text-slate-900'"
          :aria-current="activeModule === tab.id ? 'page' : undefined"
          @click="openModule(tab.id)"
        >
          <component :is="tab.icon" class="size-4" aria-hidden="true" />
          <span>{{ tab.label }}</span>
        </button>
      </nav>
    </header>
    <div v-if="assistantCarton" role="status" class="mx-auto flex max-w-[1720px] flex-wrap items-center gap-3 px-4 py-2 text-xs text-teal-800 sm:px-5">
      <span class="min-w-0 break-words">曜灵选中范围：{{ assistantCarton.label }}<template v-if="isCartonInventoryIdentity(assistantCarton.id)"> · {{ assistantCarton.date_from || '流水起点' }} 至 {{ assistantCarton.date_to || '本次读取' }}</template></span>
      <button type="button" data-carton-source-opener class="rounded border border-teal-200 bg-white px-2 py-1" @click="openAssistantCarton">查看原记录</button>
      <button type="button" class="rounded border border-teal-200 bg-white px-2 py-1" @click="assistantCarton = null">清除选中范围</button>
    </div>
    <CartonRecordSource v-if="cartonSourceId" :factory-id="selectedFactoryId" :resource-id="cartonSourceId" :viewer-key="specialViewerKey" :scope-valid="cartonSourceScopeValid" :date-from="route.query.carton_from" :date-to="route.query.carton_to" :return-focus="cartonSourceOpener" @close="closeCartonSource" @selected="selectAssistantCarton" @unavailable="invalidateAssistantCarton" />

    <CartonUsageGuide v-if="showUsageGuide" :factory-name="activeFactory.shortName" :can-review-supplier-deliveries="canReviewSupplierDeliveries" @close="closeUsageGuide" @navigate="openUsageGuideDestination" />

    <div class="space-y-3 px-4 pt-3 sm:px-5" :class="activeTab === 'dashboard' && !mobileWorkspace ? 'flex w-full flex-1 flex-col pb-3' : 'mx-auto max-w-[1720px] pb-12'">
      <template v-if="!mobileWorkspace">
        <p v-if="usesDashboardWorkspace && dashboardNotice" role="status" class="text-xs font-medium text-amber-900">{{ dashboardNotice }}</p>
        <div v-for="(reason, label) in pageReadErrors" :key="label" role="alert" class="flex items-center justify-between gap-3 rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-xs text-amber-900"><span>{{ label }}读取失败：{{ reason }}</span><button type="button" :disabled="backendLoading" class="shrink-0 rounded-lg border px-3 py-1" @click="refreshDemo">重试</button></div>
      </template>
      <section v-if="!mobileWorkspace" class="flex flex-row items-center gap-2 rounded-xl border border-teal-200 bg-white px-4 py-2 shadow-[0_1px_2px_rgba(15,23,42,0.04)] lg:flex-row lg:items-center">
        <div class="flex min-w-0 items-start gap-3">
          <span class="mt-0.5 flex size-8 shrink-0 items-center justify-center rounded-lg bg-teal-50 text-teal-700">
            <ShieldCheck class="size-4" aria-hidden="true" />
          </span>
          <div class="min-w-0">
            <div class="flex flex-wrap items-center gap-2">
              <h1 class="text-[14px] font-bold text-slate-950">{{ activeTabItem.label }}</h1>
              <span
                class="rounded-full px-2 py-0.5 text-[10px] font-bold ring-1 ring-inset"
                :class="connectionBadge.tone"
              >{{ connectionBadge.text }}</span>
            </div>
            <p v-if="!apiConnected && !backendLoading" class="mt-0.5 text-[11px] text-slate-500">当前仅可查看，恢复连接后可继续办理。</p>
            <p v-if="!actionMessage.startsWith('已连接 ') && (apiConnected || backendLoading || actionMessage !== initialReadMessage)" class="mt-0.5 text-[11px] text-slate-500">{{ actionMessage }}</p>
          </div>
        </div>

        <div class="ml-auto flex flex-wrap items-center gap-2">
          <label v-if="usesDashboardWorkspace" class="flex flex-wrap items-center gap-2 text-[11px] font-semibold text-slate-600">
            <span>{{ activeTab === 'dashboard' ? '内部业务客户' : '业务提醒客户' }}</span>
            <select
              v-model="selectedCustomer"
              :aria-describedby="activeTab === 'dashboard' ? 'dashboard-customer-scope' : undefined"
              :aria-busy="dashboardCustomersLoading"
              class="h-9 rounded-lg border border-slate-200 bg-white px-3 text-[12px] font-semibold text-slate-700 outline-none focus:border-teal-500"
            >
              <option v-for="customer in customerFilterOptions" :key="customer" :value="customer">{{ customer }}</option>
            </select>
            <span v-if="dashboardCustomersLoading" role="status">客户资料读取中</span>
          </label>
          <button
            type="button"
            class="inline-flex h-9 items-center gap-2 rounded-lg border border-slate-200 bg-white px-3 text-[12px] font-semibold text-slate-600 transition hover:border-slate-300 hover:text-slate-950"
            @click="refreshDemo"
          >
            <RefreshCw class="size-4" :class="backendLoading ? 'animate-spin' : ''" aria-hidden="true" />
            刷新
          </button>
        </div>
      </section>

      <nav v-if="activeModule === 'orders'" aria-label="订单管理子页面" class="flex flex-wrap items-center gap-2 rounded-xl border border-slate-200 bg-white p-2 shadow-sm">
        <button v-for="page in [{ id: 'orders' as const, label: '订单台账' }, ...(!specialOnlyAccess ? [{ id: 'weekly-check' as const, label: '排期核对与交期提醒' }] : []), ...(canReadAnyMarks ? [{ id: 'carton-marks' as const, label: '箱唛资料库' }] : [])]" :key="page.id" type="button" :aria-current="activeTab === page.id || page.id === 'weekly-check' && activeTab === 'business-alerts' ? 'page' : undefined" class="rounded-lg px-4 py-2 text-xs font-semibold" :class="activeTab === page.id || page.id === 'weekly-check' && activeTab === 'business-alerts' ? 'bg-teal-50 text-teal-800 ring-1 ring-teal-200' : 'text-slate-500 hover:bg-slate-50'" @click="page.id === 'weekly-check' ? openWeeklyPage() : setActiveTab(page.id)">{{ page.label }}</button>
      </nav>
      <nav v-if="activeTab === 'weekly-check'" aria-label="业务排期子页面" class="flex flex-wrap items-center gap-2 rounded-xl border border-slate-200 bg-white p-2 shadow-sm">
        <button v-for="page in [{ id: 'ORDER_GAP' as const, label: '排期核对' }, { id: 'INSPECTION_REMINDER' as const, label: '下周查货提醒' }, { id: 'HISTORY' as const, label: '核对历史' }]" :key="page.id" type="button" :aria-current="weeklyCheckMode === page.id ? 'page' : undefined" :aria-pressed="weeklyCheckMode === page.id" class="rounded-lg px-4 py-2 text-xs font-semibold" :class="weeklyCheckMode === page.id ? 'bg-teal-700 text-white' : 'text-slate-500 hover:bg-slate-50'" @click="openWeeklyPage(page.id)">{{ page.label }}</button>
      </nav>
      <nav v-if="!mobileWorkspace && activeModule === 'inventory'" aria-label="库存管理子页面" class="flex flex-wrap items-center gap-2 rounded-xl border border-slate-200 bg-white p-2 shadow-sm">
        <button v-for="page in [{ id: 'inventory' as const, label: '实时库存' }, { id: 'inventory-summary' as const, label: '收发汇总' }, { id: 'inventory-movements' as const, label: '库存流水' }]" :key="page.id" type="button" :aria-current="activeTab === page.id && !showStocktake && !showInventoryImport ? 'page' : undefined" class="rounded-lg px-4 py-2 text-xs font-semibold" :class="activeTab === page.id && !showStocktake && !showInventoryImport ? 'bg-teal-50 text-teal-800 ring-1 ring-teal-200' : 'text-slate-500 hover:bg-slate-50'" @click="openInventoryPage(page.id)">{{ page.label }}</button>
        <button type="button" :disabled="!apiConnected" :aria-current="activeTab === 'inventory' && showStocktake ? 'page' : undefined" class="rounded-lg px-4 py-2 text-xs font-semibold disabled:opacity-40" :class="showStocktake ? 'bg-teal-50 text-teal-800 ring-1 ring-teal-200' : 'text-slate-500 hover:bg-slate-50'" @click="openInventoryPage('inventory', true)">库存盘点</button>
        <button type="button" :aria-current="activeTab === 'inventory' && showInventoryImport ? 'page' : undefined" class="rounded-lg px-4 py-2 text-xs font-semibold" :class="showInventoryImport ? 'bg-teal-50 text-teal-800 ring-1 ring-teal-200' : 'text-slate-500 hover:bg-slate-50'" @click="openInventoryPage('inventory', false, true)">期初库存</button>
      </nav>

      <section v-if="mobileWorkspace === 'home'" aria-label="纸箱仓库作业" class="mx-auto max-w-xl space-y-3 pt-2">
        <RouterLink v-if="canReviewSupplierDeliveries" :to="mobileDestination('receive')" class="flex min-h-24 items-center gap-3 rounded-2xl bg-teal-800 p-4 text-white shadow-sm">
          <span class="flex size-12 shrink-0 items-center justify-center rounded-xl bg-white/15"><PackageCheck class="size-6" aria-hidden="true" /></span>
          <span class="min-w-0 flex-1">
            <strong class="block text-lg">供应商收料</strong>
            <span class="block text-sm text-teal-50">{{ (!dashboardAuxReady || supplierReminderLoading) ? '正在读取待收单' : supplierReminderError ? '待收单数量暂不可用' : `${supplierReminderTotal} 张送货单待核实` }}</span>
          </span>
          <ArrowRight class="size-5 shrink-0" aria-hidden="true" />
        </RouterLink>
        <button v-if="canReviewSupplierDeliveries && supplierReminderError" type="button" class="min-h-11 rounded-lg border bg-white px-3 text-sm font-semibold text-teal-800" @click="loadSupplierReminders">重试读取待收数量</button>
        <RouterLink v-if="canWriteCartonInventory" :to="mobileDestination('issue')" class="flex min-h-24 items-center gap-3 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
          <span class="flex size-12 shrink-0 items-center justify-center rounded-xl bg-teal-50 text-teal-800"><PackageOpen class="size-6" aria-hidden="true" /></span>
          <span class="min-w-0 flex-1"><strong class="block text-lg">车间发料</strong><span class="block text-sm text-slate-600">查可发库存，登记车间领用</span></span>
          <ArrowRight class="size-5 shrink-0 text-teal-800" aria-hidden="true" />
        </RouterLink>
        <RouterLink :to="mobileDestination('desktop')" class="inline-flex min-h-11 items-center px-1 text-sm font-medium text-slate-600 underline underline-offset-4">完整工作台</RouterLink>
      </section>
      <CartonMobileIssue v-else-if="mobileWorkspace === 'issue'" class="mx-auto max-w-xl"
        :factory="selectedFactoryId" :positions="mobileIssuePositions" :draft-document="mobileIssueEditor ? inventoryOperationDocumentNo : ''" :loading="backendLoading || (!masterLoaded && !masterError)"
        :error="mobileIssueError" :ready="mobileIssueReady" :selected="selectedInventoryTargetIds" :message="actionMessage.startsWith('已按填写数量批量出库') ? actionMessage : ''"
        @select="toggleMobileIssuePosition" @clear="clearMobileIssueSelection"
        @photo-apply="applyMobileIssuePhoto" @photo-open="mobileIssuePhotoOpen = $event"
        @review="openInventoryOperation('', true, $event)" @refresh="refreshDemo" />
      <CartonDashboardTab v-else-if="activeTab === 'dashboard'" :model="dashboardTab" />

      <CartonOrderLedgerTab v-else-if="activeTab === 'orders'" :model="orderLedgerTab" />

      <section v-else-if="activeTab === 'carton-marks'" class="space-y-4">
        <CartonQuickAssetLibrary carton-filters :read-only="!apiConnected" v-model:search="markSearch" :factory-id="selectedFactoryId" audience="warehouse" :refresh-key="quickAssetRefresh" @changed="quickAssetRefresh++" />
        <div v-if="canReadMarks" class="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-teal-200 bg-teal-50 p-4"><p class="text-xs leading-5 text-teal-900">资料状态由业务、仓库和供应商协作维护，可关联多个订单；排期显示资料情况，供订购时参考。</p></div>

      </section>

      <CartonBusinessAlertsTab v-else-if="activeTab === 'business-alerts'" :model="businessAlertsTab" />

      <CartonWeeklyScheduleTab v-else-if="activeTab === 'weekly-check'" :model="weeklyScheduleTab" />
      <CartonReceivingTab v-else-if="activeTab === 'receipts'" :model="receivingTab" />

      <CartonMasterWorkspace :read-only="!apiConnected" v-else-if="activeTab === 'master-data'" :key="selectedFactoryId" :factory-id="selectedFactoryId" :customers="customerRecords" :initial-tab="masterSection" :preference-scope="currentOrderDraftContext" :dimension-unit="newPaperDimensionUnit" :dimension-preference-error="dimensionPreferenceError" @update:dimension-unit="setDimensionPreference" v-model:search="masterSearch" @changed="masterChanged" @customers="openCustomerManager" @use="orderFromMaster" />
      <CartonInventoryTab v-else-if="activeTab === 'inventory' || activeTab === 'inventory-movements'" :model="inventoryTab" />

      <CartonInventorySummary v-else-if="activeTab === 'inventory-summary'" @context="assistantInventoryScope = $event" @selected="selectAssistantCarton" :factory-id="selectedFactoryId" :customers="customerRecords" :search="globalSearch" :refresh-key="inventoryReportRefreshKey" :connected="apiConnected" @clear-search="globalSearch = ''" @inventory="setActiveTab('inventory')" @closing="setActiveTab('closing')" />

      <CartonMonthClosingTab v-else-if="activeTab === 'closing'" :model="monthClosingTab" />

      <CartonAuditTab v-else-if="activeTab === 'audit'" :model="auditTab" />
    </div>

    <CartonOpeningPurchaseImport v-if="orderImportKind === 'OPENING' && canIssuePurchaseOrders && activeTab === 'orders'"
      :key="selectedFactoryId + ':' + specialViewerKey" :factory-id="selectedFactoryId" :connected="apiConnected"
      @close="orderImportKind = ''" @close-auto-focus="restoreOrderImportFocus"
      @imported="finishOpeningPurchases" />
    <CartonOrderDetailDialog v-else-if="orderImportKind && orderImportKind !== 'OPENING'" :title="orderImportKind === 'REGULAR' ? '导入正单' : '导入样板／杂单需求'" description="可使用自己的 Excel，列顺序不限；选择文件后匹配字段、补齐资料并按整单导入。" close-label="关闭订单导入" narrow @close="orderImportKind = ''" @close-auto-focus="restoreOrderImportFocus">
      <p class="text-xs leading-5 text-slate-500">模板必填项在前，按从左到右的顺序填写；“填写示例”提供{{ newImportMode === 'REGULAR' ? '直接填数量、装箱计算和配套纸卡' : '样板单、杂单和多纸品分组' }}示范，仅供参考，不会导入。</p>
      <p class="text-sm leading-6 text-slate-600">{{ newImportMode === 'REGULAR' ? '适用于新下的正单。导入后生成独立订单，再由仓库发送供应商。' : '适用于样板或杂单需求。导入后生成待确认订单，再沿现有流程办理下单。' }}缺资料的整单可留待补充，先导入其他完整订单。</p>
      <p class="text-xs leading-5 text-slate-500">参考模板已标明必填、选填及按条件必填。灰色演示行导入时自动跳过，不计入订单或数量；实际订单请从下一行填写。</p>
      <button type="button" :disabled="!apiConnected || !(newImportMode === 'REGULAR' ? canIssuePurchaseOrders : canCreateSpecial) || downloadingDemandTemplate" class="inline-flex min-h-9 items-center gap-2 rounded-lg border px-3 text-xs font-semibold text-teal-700 disabled:opacity-40" @click="downloadDemandTemplate"><Download class="size-4" />{{ downloadingDemandTemplate ? '下载中…' : newImportMode === 'REGULAR' ? '下载正单参考模板' : '新建需求模板' }}</button>
      <button type="button" :disabled="!apiConnected || !(newImportMode === 'REGULAR' ? canIssuePurchaseOrders : canCreateSpecial)" class="ml-2 inline-flex min-h-9 items-center gap-2 rounded-lg bg-teal-700 px-3 text-xs font-semibold text-white disabled:opacity-40" @click="chooseDemandFile"><Upload class="size-4" />{{ pendingNewImport ? '核对原导入结果' : '选择 Excel 文件' }}</button>
    </CartonOrderDetailDialog>

    <DialogRoot :open="Boolean(replenishTarget)" @update:open="open => { if (!open && !replenishing) replenishTarget = null }">
      <DialogOverlay class="fixed inset-0 z-[70] bg-slate-950/40" />
      <DialogContent class="fixed left-1/2 top-1/2 z-[71] max-h-[90vh] w-[calc(100%-2rem)] max-w-3xl -translate-x-1/2 -translate-y-1/2 overflow-auto rounded-2xl bg-white p-6 shadow-xl" @interact-outside.prevent @escape-key-down="event => { if (replenishing) event.preventDefault() }">
        <DialogTitle class="text-lg font-bold">补单 {{ replenishTarget?.order_no }}</DialogTitle>
        <DialogDescription class="mt-2 text-sm text-slate-600">原订单数量保持不变。提交时按下面的仓位自动出库，生成独立补单；供应商补货到仓后，再通过收料入库补回。</DialogDescription>
        <form class="mt-5 space-y-4" @submit.prevent="submitReplenishment">
          <CartonOrderStockFields v-model:responsibility="replenishResponsibility" :disabled="replenishing" :lines="replenishPositions.map(row => ({ id: row.id, label: row.packagingType + ' · ' + row.paperQuality + ' · ' + row.specification, location: row.location, available: row.balance, unit: row.unit, quantity: replenishQuantities[row.id] ?? '', aria: '补单数量 ' + row.id }))" @quantity="(id, value) => replenishQuantities[id] = value" />
          <label class="block text-sm">补单说明（选填）<textarea v-model="replenishReason" aria-label="补单说明" maxlength="500" :disabled="replenishing" class="mt-2 w-full rounded-lg border p-3" /></label>
          <p v-if="replenishError" role="alert" class="text-sm text-red-600">{{ replenishError }}</p>
          <div class="flex justify-end gap-2"><DialogClose :disabled="replenishing" class="rounded-lg border px-4 py-2">返回</DialogClose><button type="submit" :disabled="replenishing || !replenishPositions.length || !apiConnected" class="rounded-lg bg-teal-700 px-4 py-2 font-semibold text-white disabled:opacity-40">{{ replenishing ? '正在提交…' : '确认补单并出库' }}</button></div>
        </form>
      </DialogContent>
    </DialogRoot>

    <CartonOrderActionDialog v-if="deleteOrderTarget || deleteOrderTargets.length" :title="deleteOrderTarget ? '删除订单 ' + deleteOrderTarget.order_no : '批量删除 ' + deleteOrderTargets.length + ' 张订单'" description="主管或仓管可删除客户授权范围内的已取消订单，删除后从台账移除，原收料、库存、供应商及拆单历史保留。未取消订单须无收料、库存、供应商执行及拆单记录。全部校验通过后一次生效，操作日志保留原始明细。" :busy="deletingOrders" :disabled="!apiConnected || !canDeleteOrders" danger reason-label="删除原因" reason-aria="订单删除原因" v-model:reason="deleteOrderReason" submit-label="确认删除订单" @close="deleteOrderTarget = null; deleteOrderTargets = []" @submit="deleteOrder"><p v-if="deleteOrderTargets.length" class="text-xs text-slate-600">{{ deleteOrderTargets.map(order => order.order_no).join('、') }}</p></CartonOrderActionDialog>

    <CartonScheduleWithdrawDialog v-if="scheduleWithdrawTarget" :factory-id="selectedFactoryId" :batch="scheduleWithdrawTarget"
      @close="scheduleWithdrawTarget = null" @complete="applyScheduleUndo" @pending="value => undoingImport = value" />
    <DialogRoot :open="Boolean(undoImportTarget)" @update:open="open => { if (!open && !undoingImport) undoImportTarget = null }">
      <DialogOverlay class="fixed inset-0 z-[70] bg-slate-950/40" />
      <DialogContent class="fixed left-1/2 top-1/2 z-[71] w-[calc(100%-2rem)] max-w-lg -translate-x-1/2 -translate-y-1/2 rounded-2xl bg-white p-6 shadow-xl" @interact-outside.prevent @escape-key-down="event => { if (undoingImport) event.preventDefault() }">
        <DialogTitle class="text-lg font-bold">撤销本次导入</DialogTitle>
        <DialogDescription class="mt-2 text-sm text-slate-600">将一次性撤销 {{ undoImportTarget?.original_filename }} 的全部 {{ undoImportTarget?.parse_summary.row_count ?? 0 }} 行核对结果及关联异常工作项，不支持单条删除。正式订单和库存不受影响，原始记录与撤销原因保留在操作日志。撤销后不能再次操作此批次。</DialogDescription>
        <form class="mt-4 space-y-4" @submit.prevent="undoScheduleImport">
          <label class="block text-sm">撤销原因 *<textarea v-model="undoImportReason" aria-label="导入批次撤销原因" required minlength="4" maxlength="500" class="mt-2 w-full rounded-lg border p-3" /></label>
          <div class="flex justify-end gap-2"><DialogClose :disabled="undoingImport" class="rounded-lg border px-4 py-2">返回</DialogClose><button type="submit" :disabled="undoingImport || undoImportReason.trim().length < 4" class="rounded-lg bg-red-600 px-4 py-2 text-white disabled:opacity-40">{{ undoingImport ? '撤销中…' : '确认整批撤销' }}</button></div>
        </form>
      </DialogContent>
    </DialogRoot>

    <CartonInventoryOperationDialogs :model="inventoryOperationDialogs" />

    <CartonOrderSplitDialog v-if="splitOrder" :order="splitOrder" :can-create="apiConnected && canCreateSplits" :can-confirm="apiConnected && canReviewSupplierDeliveries" @close="closeOrderSplit" @changed="loadBackendData(selectedFactoryId, { supersede: true, forceDashboard: true })" @completed="orderSplitCompleted" />
    <CartonReceiptEntryDialog :model="receiptEntryDialog" />

    <div v-if="showCustomerModal" class="fixed inset-0 z-[65] flex items-center justify-center bg-slate-950/45 p-4" @keydown.esc.stop="!savingCustomer && (showCustomerModal = false)">
      <form role="dialog" aria-modal="true" aria-label="编辑客户资料" class="flex max-h-[90vh] w-full max-w-2xl flex-col overflow-hidden rounded-2xl bg-white shadow-xl" @submit.prevent="saveCustomer">
        <div class="flex items-center justify-between border-b p-4"><div><h2 class="font-bold">{{ editingCustomerId ? '修改客户' : '新增客户' }}</h2><p class="mt-1 text-xs text-slate-500">仅维护 {{ activeFactory.shortName }} 客户；停用保留历史订单。</p></div><button type="button" :disabled="savingCustomer" aria-label="关闭客户资料维护" class="rounded-lg p-2 text-slate-400 hover:bg-slate-100" @click="showCustomerModal = false"><X class="size-4" /></button></div>
        <div class="min-h-0 space-y-3 overflow-y-auto p-5 text-xs"><div class="grid gap-3 sm:grid-cols-2">
          <p v-if="editingBusinessCustomer?.business_customer_code" class="rounded-lg border border-teal-200 bg-teal-50 p-3 leading-5 text-teal-800 sm:col-span-2"><b>来自业务</b> · 业务原名：{{ editingBusinessCustomer.business_customer_name }}。这里只带入名称，仓库可以改名，排期仍关联此客户。</p>
          <label>客户名称 *<input v-model="customerForm.customer_name" required aria-label="客户名称" placeholder="客户正式名称" class="mt-1 h-9 w-full rounded-lg border px-3"></label>
          <label>状态<select v-model="customerForm.status" aria-label="客户状态" class="mt-1 h-9 w-full rounded-lg border px-3"><option value="ACTIVE">启用</option><option value="INACTIVE">停用</option></select></label>
          <label>联系人<input v-model="customerForm.contact_name" aria-label="客户联系人" class="mt-1 h-9 w-full rounded-lg border px-3"></label>
          <label>联系电话<input v-model="customerForm.contact_phone" aria-label="客户联系电话" class="mt-1 h-9 w-full rounded-lg border px-3"></label>
          <label>国家 / 地区<input v-model="customerForm.country_region" aria-label="客户国家地区" placeholder="例如 德国" class="mt-1 h-9 w-full rounded-lg border px-3"></label>
          <label>备注<textarea v-model="customerForm.note" aria-label="客户备注" rows="1" class="mt-1 min-h-9 w-full rounded-lg border px-3 py-2" /></label>
        </div><p class="text-slate-500">编号格式和默认交期可在客户列表的“规则”中设置。</p><p v-if="customerEditError" role="alert" class="text-red-700">{{ customerEditError }}</p></div>
        <div class="flex flex-wrap items-center justify-end gap-2 border-t p-4"><p v-if="confirmCustomerDelete" class="basis-full text-xs leading-5 text-red-700">确认删除“{{ editingBusinessCustomer?.customer_name }}”？已有订单的客户只能停用；来自业务的客户删除后不会自动重新带入，也不再接收后续排期。</p><button v-if="editingCustomerId" type="button" :disabled="savingCustomer" class="mr-auto h-9 rounded-lg border border-red-200 px-3 text-xs text-red-700 disabled:opacity-60" @click="confirmCustomerDelete ? deleteEditingCustomer() : (confirmCustomerDelete = true)">{{ confirmCustomerDelete ? '确认删除客户' : '删除客户' }}</button><button v-if="confirmCustomerDelete" type="button" :disabled="savingCustomer" class="h-9 rounded-lg border px-3 text-xs" @click="confirmCustomerDelete = false">取消删除</button><button v-else type="submit" :disabled="savingCustomer" class="h-9 rounded-lg bg-teal-700 px-5 text-xs font-bold text-white disabled:opacity-60">{{ savingCustomer ? '正在保存…' : editingCustomerId ? '保存客户修改' : '新增客户' }}</button></div>
      </form>
    </div>

    <CartonOrderDetailsDialog :model="orderDetailsDialog" />

    <div v-if="rushDialogOrder" data-testid="rush-order-overlay" class="fixed inset-0 z-[60] flex items-center justify-center bg-slate-950/45 p-4">
      <div class="w-full max-w-md rounded-2xl bg-white p-5 shadow-2xl">
        <h2 class="text-base font-bold text-slate-950">{{ rushDialogOrder.rush ? '取消催货标记' : '催货（标记急单）' }} · {{ rushDialogOrder.order_no }}</h2>
        <p class="mt-1 text-xs text-slate-500">催货只提醒供应商优先处理，不增加数量，不重新生成采购单，也不改变计划交期。</p>
        <label v-if="!rushDialogOrder.rush" class="mt-3 block text-xs font-bold text-slate-600">原因（选填）
          <input v-model="rushDialogReason" maxlength="80" aria-label="催货原因" placeholder="例如客户临时确认、来不及提前下单" class="mt-1 h-9 w-full rounded-lg border border-slate-200 px-2 font-normal text-slate-700">
        </label>
        <p v-else class="mt-3 rounded-lg bg-slate-50 p-2 text-xs text-slate-600">当前原因：{{ rushDialogOrder.rush_reason || '未填写' }}；取消后供应商不再看到急单标记。</p>
        <p v-if="rushDialogOrder.rush && rushDialogOrder.rush_acknowledged" class="mt-2 text-xs font-semibold text-teal-700">供应商已确认收到催货。</p>
        <div class="mt-4 flex justify-end gap-2">
          <button type="button" class="rounded-lg border border-slate-200 px-4 py-2 text-xs font-semibold" @click="rushDialogOrder = null">取消</button>
          <button type="button" :disabled="rushDialogBusy" class="rounded-lg bg-red-600 px-4 py-2 text-xs font-bold text-white disabled:opacity-40" @click="saveRush">{{ rushDialogBusy ? '保存中…' : rushDialogOrder.rush ? '取消催货' : '确认催货' }}</button>
        </div>
      </div>
    </div>
    <CartonPurchaseOrderEditor :model="purchaseOrderEditor" />

    <CartonMaterialCorrectionDialog v-if="correctionOrderNo" :key="`${authStore.currentUser?.id}:${selectedFactoryId}:${correctionOrderNo}`" :factory-id="selectedFactoryId" :order-no="correctionOrderNo" @close="correctionOrderNo = ''" @changed="loadBackendData(selectedFactoryId, { supersede: true })" />
    <CartonOrderMergeDialog v-if="mergeSourceOrder" :key="`${authStore.currentUser?.id}:${authStore.currentUser?.identity?.employment_epoch}:${selectedFactoryId}:${mergeSourceOrder.id}`" :source="mergeSourceOrder" @close="mergeOrderNo = ''" @merged="mergeOrderNo = ''; loadBackendData(selectedFactoryId, { supersede: true })" />

    <DialogRoot :open="Boolean(purchaseBatchConfirmation)" @update:open="!$event && closePurchaseBatchConfirmation()">
      <DialogOverlay class="fixed inset-0 z-[80] bg-slate-950/45" />
      <DialogContent class="fixed left-1/2 top-1/2 z-[81] w-[calc(100%-2rem)] max-w-xl -translate-x-1/2 -translate-y-1/2 rounded-2xl bg-white p-5 shadow-2xl" aria-label="批量采购单确认">
        <DialogTitle class="text-lg font-bold text-slate-950">确认生成采购单批次</DialogTitle>
        <DialogDescription class="mt-3 whitespace-pre-line text-sm leading-6 text-slate-600">{{ purchaseBatchConfirmation }}</DialogDescription>
        <div class="mt-5 flex justify-end gap-3">
          <button type="button" class="h-9 rounded-lg border border-slate-200 px-4 text-sm text-slate-600" @click="closePurchaseBatchConfirmation()">取消</button>
          <button type="button" class="h-9 rounded-lg bg-teal-700 px-4 text-sm font-bold text-white" @click="closePurchaseBatchConfirmation(true)">确认并下载</button>
        </div>
      </DialogContent>
    </DialogRoot>

  <CartonOrderDetailDialog v-if="scheduleMarkPreview && canReadAnyMarks" :title="`排期箱唛资料 · ${scheduleMarkPreview.contract}`" close-label="关闭排期箱唛资料" :description="scheduleMarkPreview.policy === 'ASSET_V1' ? '列入有效关联的待处理、待确认及已确认原件；资料状态不代表 QC 放行，也不影响下单。' : '仅列入分类为已确认可用的关联原文件；资料分类不代替 QC 放行，也不影响下单。'" @close="scheduleMarkPreview = null">
    <CartonQuickAssetLibrary :factory-id="selectedFactoryId" audience="warehouse" :document-context="scheduleMarkPreview.context" read-only />
  </CartonOrderDetailDialog>
    <CartonOrderActionDialog v-if="submitSupplierOrderNo || bulkSubmitSupplierOrderNos.length" :title="bulkSubmitSupplierOrderNos.length ? '批量发送 ' + selectedSubmittableOrderCount + ' 张待发送订单' : '发送订单 ' + submitSupplierOrderNo + ' 给供应商'" :description="bulkSubmitSupplierOrderNos.length ? '发送后订单进入已确认锁定状态，同一供应商的本批订单自动合并为一张采购单并下载，同时显示在供应商协同。' : '发送后订单进入已确认锁定状态，首次采购单同步生成并出现在供应商协同；Excel 可从采购单历史重新下载。'" :busy="submittingSupplierOrder" close-label="关闭发送订单" back-label="返回检查" submit-label="发给供应商" submit-aria="执行发送订单给供应商" @close="closeSubmitSupplierDialog" @submit="confirmCheckedOrder"><div class="rounded-xl border border-amber-200 bg-amber-50 p-4 text-xs font-semibold leading-6 text-amber-900">此操作会锁定普通编辑：确认锁定后客户、合同、货号和纸品资料不可直接修改；有权限的仓管或主管可继续追加，也可减少尚未入库且未进入待确认收料单的数量。</div></CartonOrderActionDialog>

    <div v-if="dateAdjustmentOrder" class="fixed inset-0 z-[60] flex items-center justify-center bg-slate-950/45 p-4" @click.self="!dateAdjustmentBusy && (dateAdjustmentOrder = null)">
      <CartonOrderAdjustmentForm action="date" :order-no="dateAdjustmentOrder.order_no" :busy="dateAdjustmentBusy" customer-date-enabled :customer-date-required="Boolean(dateAdjustmentOrder.customer_due_date)" v-model:customer-date="dateAdjustmentCustomerDue" v-model:due-date="dateAdjustmentDue" :manual-plan="dateAdjustmentManualPlan" :planned-date="dateAdjustmentPlan" :min-date="dateAdjustmentOrder.order_date" v-model:reason="dateAdjustmentReason" guidance="仅修改交期；沿用原订单提前天数，保留原数量和纸品。" :date-help="dateAdjustmentManualPlan ? '历史未记录客户交期时无需猜测补填' : '客户交期减原订单 ' + (dateAdjustmentOrder.safety_lead_days ?? DEFAULT_CARTON_SAFETY_LEAD_DAYS) + ' 个自然日'" :submit-label="dateAdjustmentOrder.status === 'CONFIRMED' ? '保存交期' : '保存并同步供应商'" @submit="confirmDateAdjustment" @close="dateAdjustmentOrder = null" />
    </div>

    <CartonOrderActionDialog v-if="undoOrder" title="撤销补单并回补库存" description="选择尚未发货的补单，系统将原仓位的坏损扣库冲回并通知东康停供。" submit-label="撤销补单并回补库存" reason-label="撤销原因" v-model:reason="undoReason" :busy="undoBusy" :disabled="!apiConnected" danger @submit="confirmUndoReplenishment" @close="undoOrder = null">
      <label>补单版本 <select v-model="undoIssue" :disabled="undoBusy"><option v-for="issue in undoOrder.undoable_replenishments" :key="issue.issue_id" :value="issue.issue_id">{{ issue.document_no }}</option></select></label>
    </CartonOrderActionDialog>
    <CartonOrderActionDialog v-if="cancelOrderNo" :title="cancelOrderNo === '__BULK__' ? '批量取消 ' + selectedOrders.length + ' 张订单' : '取消订单 ' + cancelOrderNo" :description="cancelOrderNo === '__BULK__' ? '仅无收料及在途送货的订单可批量取消，全部校验通过后一次生效。已发布订单会产生停止通知，供应商确认收到后才可删除。' : '取消后暂停继续执行并保留原订单。已发布订单会产生停止通知，供应商确认收到后才可删除；此回执不代表费用争议已解决。'" :busy="cancellingOrder" danger close-label="关闭取消订单" reason-label="取消原因" reason-aria="订单取消退单原因" reason-optional :reason-presets="CARTON_REASON_PRESETS.orderCancel" v-model:reason="cancelOrderReason" :submit-label="cancelOrderNo === '__BULK__' ? '确认批量取消' : '确认取消'" @close="cancelOrderNo = ''" @submit="confirmCancelOrder" />

    <CartonPurchaseOrderDialog v-if="purchaseOrderDialogNo" :order-no="purchaseOrderDialogNo" :context="purchaseOrderContextRecord" :loading="loadingPurchaseOrderContext" :generating="issuingPurchaseOrder" :downloading-id="downloadingPurchaseOrderIssueId" :exporting="Boolean(exportingOrderNo)" :can-generate="apiConnected && canIssuePurchaseOrders && responsibleForOrder(purchaseOrderDialogNo)" reference-enabled @close="closePurchaseOrderDialog" @generate="issuePendingPurchaseOrder" @download="downloadPurchaseOrderIssue" @batch="downloadPurchaseOrderBatch" @reference="exportCumulativePurchaseOrderReference" />

    <div v-if="appendOrderNo" class="fixed inset-0 z-[60] flex items-center justify-center bg-slate-950/45 p-4">
      <CartonOrderAdjustmentForm action="append" :quantity-tabs="{ append: canAppendOrder(appendOrderNo), reduce: canReduceSubmittedOrder(appendOrderNo) }" @switch-tab="switchQuantityTab(appendOrderNo, $event)" :order-no="appendOrderNo" :busy="appendingOrder" :product-enabled="appendingOrderRecord?.quantity_basis !== 'EXPLICIT'" :product-current="Number(appendingOrderRecord?.product_order_quantity || 0)" v-model:by-paper="appendByPaper" v-model:quantity="appendOrderQuantity" :targets="appendLineTargets" @update:targets="Object.assign(appendLineTargets, $event)" :lines="(appendingOrderRecord?.lines || []).map(line => ({ id: line.id, label: [line.packaging_type, line.paper_quality, line.specification].join(' · '), unit: line.unit, current: Number(line.required_quantity), protected: paperProtectedQuantity(line) }))" customer-date-enabled v-model:customer-date="appendOrderCustomerDueDate" v-model:due-date="appendOrderDueDate" :manual-plan="appendingOrderRecord?.quantity_basis === 'EXPLICIT'" :planned-date="calculatedAppendOrderDueDate" :min-date="appendingOrderRecord?.order_date" :date-help="appendingOrderRecord?.quantity_basis === 'EXPLICIT' ? '沿用原计划，可按实际修改' : '客户交期减 ' + appendLeadDays + ' 个自然日'" v-model:reason="appendOrderReason" :guidance="appendOrderGuidance" :error="appendSafetyLeadWarning" notice="保存后同步变更采购单，供应商需核对新版重新确认。" @submit="confirmAppendOrder" @close="appendOrderNo = ''" />
    </div>

    <div v-if="reduceOrderNo" class="fixed inset-0 z-[60] flex items-center justify-center bg-slate-950/45 p-4">
      <CartonOrderAdjustmentForm action="reduce" :quantity-tabs="{ append: canAppendOrder(reduceOrderNo), reduce: canReduceSubmittedOrder(reduceOrderNo) }" @switch-tab="switchQuantityTab(reduceOrderNo, $event)" :order-no="reduceOrderNo" :busy="reducingOrder" :title="reducingOrderRecord?.status === 'PARTIALLY_RECEIVED' ? '减少未入库量' : '减单 / 退单'" :product-enabled="reducingOrderRecord?.quantity_basis !== 'EXPLICIT'" :product-current="Number(reducingOrderRecord?.product_order_quantity || 0)" :product-maximum="reduceOrderMaximumQuantity" v-model:by-paper="reduceByPaper" v-model:quantity="reduceOrderQuantity" :targets="reduceLineTargets" @update:targets="Object.assign(reduceLineTargets, $event)" :lines="(reducingOrderRecord?.lines || []).map(line => ({ id: line.id, label: [line.packaging_type, line.paper_quality, line.specification].join(' · '), unit: line.unit, current: Number(line.required_quantity), protected: paperProtectedQuantity(line) }))" v-model:reason="reduceOrderReason" notice="保存后同步变更采购单，供应商需核对新版重新确认。" guidance="仅可减少尚未入库且未进入待确认收料单的数量；不改写既有收料单或库存流水。" :submit-label="reduceByPaper ? '确认按纸品减单' : reduceOrderRemainingQuantity === 0 ? '确认整单退单' : reducingOrderRecord?.status === 'PARTIALLY_RECEIVED' ? '确认减少未入库量' : '确认减单并同步供应商'" @submit="confirmReduceOrder" @close="reduceOrderNo = ''" />
    </div>

    <div v-if="closingDecision" class="fixed inset-0 z-[70] flex items-center justify-center bg-slate-950/45 p-4">
      <form role="dialog" aria-label="月结最终操作确认" aria-modal="true" class="w-full max-w-lg rounded-2xl bg-white p-5 shadow-xl" @submit.prevent="confirmClosingDecision">
        <h2 class="text-lg font-bold">{{ closingDecision.action === 'LOCK' ? '最终锁账确认' : '解锁并重新核对' }}</h2>
        <p class="mt-3 font-semibold">{{ closingDecision.closing.customer_name }} · {{ closingDecision.closing.period }} · {{ closingDecision.closing.currency }}</p>
        <p class="mt-3 rounded-lg bg-amber-50 p-3 text-sm leading-6 text-amber-900">{{ closingDecision.action === 'LOCK' ? '最终锁账后，该客户本月不能再新增入库、出库、调整或冲销。请确认该月收发记录已录齐，数量和单价已核对完毕。' : '解锁后回到草稿，原锁账快照和本次原因会保留在操作日志中。更正完成后须重新生成草稿并核对；如有后续已锁月份，需先从最新月份解锁。' }}</p>
        <label v-if="closingDecision.action === 'UNLOCK'" class="mt-3 block text-sm font-bold">解锁原因 *<textarea v-model="closingDecisionReason" :disabled="Boolean(closingBusyId)" aria-label="月结解锁原因" rows="3" maxlength="2000" class="mt-2 w-full rounded-lg border border-slate-200 p-3" placeholder="例如：本月尚未结束，误操作提前锁账"></textarea></label>
        <p v-if="closingDecisionError" role="alert" class="mt-3 text-sm text-red-600">{{ closingDecisionError }}</p>
        <div class="mt-5 flex justify-end gap-3"><button type="button" :disabled="Boolean(closingBusyId)" class="h-9 rounded-lg border px-4" @click="closingDecision = null">取消</button><button type="submit" :disabled="Boolean(closingBusyId)" class="h-9 rounded-lg bg-teal-700 px-4 font-bold text-white disabled:opacity-50">{{ closingBusyId ? '正在处理…' : closingDecision.action === 'LOCK' ? '确认最终锁账' : '确认解锁' }}</button></div>
      </form>
    </div>
    <CartonReceiptDetail v-if="receiptDetailTarget" :receipt="receiptDetailTarget" :pinned="receiptDetailPinned" :can-continue="canCorrectReceipt && canOperateReceipt(receiptDetailTarget)" :can-report-price="apiConnected && canReviewSupplierDeliveries && responsibleForReceipt(receiptDetailTarget)" @price="openPriceCorrection" @close="closeReceiptDetails" @continue="continueReceiptDetails" />
    <CartonPriceCorrectionDialog :read-only="!apiConnected" v-if="priceCorrectionOpen && canReadRegularCarton" v-model:open="priceCorrectionOpen" :factory-id="selectedFactoryId" internal :receipt-line-id="priceCorrectionLineId" :viewer-key="specialViewerKey" @changed="priceCorrectionChanged" @navigate="navigatePriceBlocker" />

    <div v-if="receiptCorrectionTarget" class="fixed inset-0 z-[60] flex items-center justify-center bg-slate-950/45 p-4">
      <form role="dialog" aria-modal="true" aria-label="收料纠错确认" class="max-h-[90vh] w-full max-w-2xl overflow-auto rounded-2xl bg-white p-5 shadow-xl" @submit.prevent="confirmReceiptCorrection">
        <h2 class="text-lg font-bold">{{ receiptCorrectionTarget.status === 'POSTED' ? '冲销本次收料' : '作废待确认收料单' }}</h2>
        <p class="mt-2 break-all text-sm text-slate-600">收料单 {{ receiptCorrectionTarget.receipt_no }} · 送货单 {{ receiptCorrectionTarget.original_delivery_note_no || correctionShipment?.delivery_note_no || receiptCorrectionTarget.delivery_note_no }}</p>
        <div v-if="receiptCorrectionTarget.status === 'POSTED'" class="mt-3 flex flex-wrap gap-x-5 gap-y-1 text-sm">
          <span v-if="receiptCorrectionTarget.acceptance_date">验收日期 {{ receiptCorrectionTarget.acceptance_date }}</span>
          <strong class="text-red-700">本次冲销 {{ receiptTotal(receiptCorrectionTarget.lines) || '见下方明细' }}</strong>
          <span v-if="retainedReceiptQuantity">同一送货单其他收料仍有效 <strong>{{ retainedReceiptQuantity }}</strong></span>
        </div>
        <p class="mt-3 rounded-lg bg-amber-50 p-3 text-sm text-amber-800">{{ receiptCorrectionTarget.status === 'POSTED' ? '只冲销这张收料单的全部明细，恢复关联订单的待收数量。同一送货单的其他收料不受影响。已锁账、库存不足或金额无法对平时会阻止操作。' : '本单尚未入库，作废会释放待确认数量，不改变库存。' }}原单长期保留；处理后可重新登记正确信息。</p>
        <ul class="my-3 divide-y divide-slate-100 text-sm"><li v-for="line in receiptCorrectionTarget.lines" :key="line.id" class="flex justify-between gap-3 py-2"><span>{{ line.contract_no }} / {{ line.item_no }} · {{ line.packaging_type }} {{ line.paper_quality }}</span><strong class="whitespace-nowrap">{{ formatNumber(Number(line.effective_quantity)) }} {{ line.unit }}</strong></li></ul>
        <div class="space-y-1.5">
          <label class="block text-sm font-semibold">{{ receiptCorrectionTarget.status === 'POSTED' ? '冲销原因（选填）' : '作废原因（必填）' }}</label>
          <CartonReasonQuickPicks v-if="receiptCorrectionTarget.status === 'POSTED'" v-model="receiptCorrectionReason" :options="CARTON_REASON_PRESETS.receiptReversal" :disabled="receiptCorrectionBusy" />
          <textarea v-model="receiptCorrectionReason" :disabled="receiptCorrectionBusy" :aria-required="receiptCorrectionTarget.status === 'PENDING_CONFIRMATION'" aria-label="收料纠错原因" rows="3" maxlength="2000" class="mt-1 w-full rounded-lg border border-slate-200 p-3 text-sm" :placeholder="receiptCorrectionTarget.status === 'POSTED' ? '可点选上方常见理由，或自行补充说明（选填）' : '说明录错的信息及作废原因（必填）'"></textarea>
        </div>
        <p v-if="receiptCorrectionError" role="alert" class="my-3 text-sm text-red-600">{{ receiptCorrectionError }}</p>
        <div class="mt-4 flex justify-end gap-3"><button type="button" :disabled="receiptCorrectionBusy" class="h-9 rounded-lg border px-4" @click="receiptCorrectionTarget = null">取消</button><button type="submit" :disabled="receiptCorrectionBusy" class="h-9 rounded-lg bg-red-600 px-4 font-bold text-white disabled:opacity-50">{{ receiptCorrectionBusy ? '正在处理…' : receiptCorrectionTarget.status === 'POSTED' ? '确认冲销本次收料' : '确认作废' }}</button></div>
      </form>
    </div>
    <div v-if="reversingMovementId" class="fixed inset-0 z-[60] flex items-center justify-center bg-slate-950/45 p-4">
      <form class="w-full max-w-lg overflow-hidden rounded-2xl bg-white shadow-2xl" @submit.prevent="confirmInventoryReversal">
        <div class="flex items-start justify-between border-b border-slate-200 px-5 py-4">
          <div><h2 class="text-[16px] font-bold text-slate-950">冲销库存流水</h2><p class="mt-1 text-[11px] text-slate-500">系统将新增一笔方向相反的冲销流水，原流水不会被修改或删除。</p></div>
          <button type="button" aria-label="关闭库存冲销" class="rounded-lg p-2 text-slate-400 hover:bg-slate-100" @click="reversingMovementId = ''"><X class="size-4" /></button>
        </div>
        <div class="space-y-3 p-5">
          <div class="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 font-mono text-[11px] text-slate-700">原流水：{{ reversingMovementId }}</div>
          <label class="block space-y-1.5"><span class="text-[11px] font-bold text-slate-600">冲销原因（默认已填写，可修改）</span><textarea v-model="reversalReason" aria-label="库存冲销原因" rows="4" maxlength="2000" placeholder="说明原单据错误或作废原因" class="w-full rounded-lg border border-red-200 bg-red-50/40 px-3 py-2 outline-none focus:border-red-500"></textarea></label>
        </div>
        <div class="flex justify-end gap-2 border-t border-slate-200 bg-slate-50 px-5 py-4"><button type="button" class="h-9 rounded-lg border border-slate-200 bg-white px-4 text-[12px] font-bold text-slate-600" @click="reversingMovementId = ''">返回</button><button type="submit" :disabled="reversalBusy" class="h-9 rounded-lg bg-red-600 px-4 text-[12px] font-bold text-white disabled:opacity-60">{{ reversalBusy ? '正在冲销…' : '确认冲销' }}</button></div>
      </form>
    </div>
        <div v-if="pricingTarget" class="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/40 p-4" @keydown.esc="!pricingBusy && (pricingTarget = null)">
        <form role="dialog" aria-modal="true" aria-labelledby="inventory-price-title" class="max-h-[calc(100dvh-2rem)] w-full max-w-lg overflow-y-auto rounded-2xl bg-white p-5 shadow-xl" @submit.prevent="confirmClosingPrice">
          <h2 id="inventory-price-title" class="text-lg font-bold">{{ pricingGain ? '核实盘盈单价' : '核实入库单价' }}</h2>
          <p class="mt-2 break-all text-sm text-slate-600">{{ pricingTarget.document_no }} · {{ pricingTarget.item_no }} · {{ pricingTarget.packaging_type }}</p>
          <p v-if="pricingGain" class="mt-1 break-all text-sm font-semibold">{{ stocktakePriceLabel(pricingTarget) }}</p>
          <p v-if="pricingGain" class="mt-2 text-xs text-slate-600">盘盈时没有可用的结存成本。请按盘点单和核价依据填写单价，只计入库存成本。</p>
          <p v-else class="mt-2 text-xs text-slate-600">依据期初导入凭证核实这批库存的成本，单价按下方币种和单位填写。</p>
          <p v-if="!canManageClosingPrices" class="mt-3 text-sm text-amber-800">请由本厂有月结权限的同事填写单价和依据。</p>
          <label class="mt-4 block text-sm font-semibold">单价（{{ pricingTarget.currency }} / {{ pricingTarget.unit }}）<input ref="priceInput" v-model="pricingAmount" :disabled="pricingBusy || !canManageClosingPrices" :aria-label="pricingGain ? '核实盘盈单价' : '核实入库单价'" type="text" inputmode="decimal" class="mt-2 h-10 w-full rounded-lg border border-slate-200 px-3"></label>
          <label v-if="pricingAmount !== '' && Number(pricingAmount) === 0" class="mt-3 flex items-center gap-2 text-sm"><input v-model="pricingZeroConfirmed" :disabled="pricingBusy || !canManageClosingPrices" aria-label="确认免费物料" type="checkbox">已核实为免费物料，实际单价为 0</label>
          <div class="mt-4 space-y-1.5">
            <label class="block text-sm font-semibold">核价依据（选填）</label>
            <CartonReasonQuickPicks v-if="!pricingGain" v-model="pricingReason" :options="CARTON_REASON_PRESETS.priceCorrection" :disabled="pricingBusy || !canManageClosingPrices" />
            <textarea v-model="pricingReason" :disabled="pricingBusy || !canManageClosingPrices" aria-label="核价依据" maxlength="500" rows="3" :placeholder="pricingGain ? '可填写盘点单号或参考报价（选填）' : '可点选上方常见理由，或补充期初清单/原始报价（选填）'" class="mt-1 w-full rounded-lg border border-slate-200 p-3 text-sm" />
          </div>
          <p v-if="pricingFeedback" role="alert" class="mt-3 text-sm text-red-600">{{ pricingFeedback }}</p>
          <div class="mt-5 flex justify-end gap-2"><button type="button" :disabled="pricingBusy" class="h-9 rounded-lg border px-4" @click="pricingTarget = null">取消</button><button type="submit" :disabled="pricingBusy || !canManageClosingPrices" class="h-9 rounded-lg bg-teal-700 px-4 font-semibold text-white disabled:opacity-40">{{ pricingBusy ? '保存中…' : '确认单价' }}</button></div>
        </form>
      </div>
  </main>
    <CartonOrderStockReturnDialog v-if="orderStockActionTarget" :key="`${selectedFactoryId}:${specialViewerKey}:${customerViewScope}:${orderStockActionTarget}`" :factory-id="selectedFactoryId" :order-no="orderStockActionTarget" :viewer-key="specialViewerKey" @close="orderStockActionTarget = null" @changed="orderStockActionChanged" />
    <CartonScheduleSourceDialog v-if="previewScheduleSource" :key="specialViewerKey" :factory-id="selectedFactoryId"
      :batch-id="previewScheduleSource.batch_id" :sheet="previewScheduleSource.source_sheet" :row="previewScheduleSource.source_row" :candidate-search="previewScheduleSource.candidateSearch" :can-read-marks="canReadAnyMarks" @locate="locateScheduleSummary" :folded="previewScheduleSource.folded" @source="openScheduleSource" @close="previewScheduleSource = null" />
    <CartonScheduleBatchDialog v-model:open="scheduleBatchOpen" :effective-selection="showScheduleSummary" :factory-id="selectedFactoryId" :viewer-key="specialViewerKey" :identity-key="batchIdentityKey" :selection="scheduleBatchSelection" :expected-draft="expectedScheduleDraft" :default-dimension="newPaperDimensionUnit" @saved="scheduleBatchSaved" @close-auto-focus="restoreScheduleBatchFocus" />
    <CartonBatchAppendDialog v-model:open="batchAppendOpen" :factory-id="selectedFactoryId" :viewer-key="specialViewerKey" :identity-key="batchIdentityKey" :selection="batchAppendSelection" @saved="result => batchOrderSaved(result)" />
    <CartonOrderImportDialog v-model:open="demandImportOpen" :file="demandImportFile" :mode="newImportMode" :factory-id="selectedFactoryId" :viewer-key="specialViewerKey" :identity-key="batchIdentityKey" @saved="result => batchOrderSaved(result, true)" @close-auto-focus="restoreOrderImportFocus" />
    <CartonOrderDetailDialog v-if="specialPreviewRequest" data-testid="special-order-detail-preview" :pinned="false" :title="'订单明细 — ' + specialPreviewRequest.request_no"><CartonSpecialRequests :factory-id="selectedFactoryId" :viewer-key="specialViewerKey" mode="detail" :preview-request="specialPreviewRequest" /></CartonOrderDetailDialog>
    <CartonOrderDetailDialog v-if="specialDialogOpen" title="历史订单明细" @close="specialDialogOpen = false">
      <CartonSpecialRequests :factory-id="selectedFactoryId" :viewer-key="specialViewerKey" :request-id="specialDetailId" :receiving="activeTab === 'receipts' && canReviewSupplierDeliveries" />
    </CartonOrderDetailDialog>

</template>
