<script setup lang="ts">
import CartonPrintSplitInfo from '@/components/CartonPrintSplitInfo.vue'
import CartonSpecialOrderActions from '@/components/CartonSpecialOrderActions.vue'
import CartonOrderOperations from '@/components/CartonOrderOperations.vue'
import CartonRecordSource from '@/features/carton-procurement/CartonRecordSource.vue'
import { cartonSelection, isCartonInventoryIdentity } from '@/features/carton-procurement/assistantContext'
import { registerCartonNavigationGuard } from '@/features/carton-procurement/navigationGuard'
import { registerAssistantSelection } from '@/features/assistant/selection'
import type { ContextSelection } from '@/features/assistant/v2'
import CartonPurchaseOrderDialog from '@/components/CartonPurchaseOrderDialog.vue'
import CartonOrderDetailContent from '@/components/CartonOrderDetailContent.vue'
import { projectSplitLedger, type SplitLedgerChild, type SplitLedgerMetrics } from '@/features/carton-procurement/splitLedgerProjection'
import CartonOrderMainFields from '@/components/CartonOrderMainFields.vue'
import CartonOrderPaperSection from '@/components/CartonOrderPaperSection.vue'
import CartonOrderQuantityField from '@/components/CartonOrderQuantityField.vue'
import CartonOrderNoteField from '@/components/CartonOrderNoteField.vue'
import '@/features/carton-procurement/layout.css'
import CartonMobileIssue from '@/features/carton-procurement/CartonMobileIssue.vue'
import type { IssuePhotoDraft } from '@/features/carton-procurement/issuePhoto'
import CartonOrderDetailDialog from '@/components/CartonOrderDetailDialog.vue'
import CartonOrderScheduleHistory from '@/components/CartonOrderScheduleHistory.vue'
import CartonScheduleSummary from '@/components/CartonScheduleSummary.vue'
import CartonScheduleWithdrawControl from '@/components/CartonScheduleWithdrawControl.vue'
import CartonScheduleWithdrawDialog from '@/components/CartonScheduleWithdrawDialog.vue'
import CartonScheduleHistoryDownload from '@/components/CartonScheduleHistoryDownload.vue'
import CartonScheduleSourceDialog from '@/components/CartonScheduleSourceDialog.vue'
import type { ScheduleSourcePoint, ScheduleSummaryRow } from '@/features/carton-procurement/scheduleSummary'
import CartonSchedulePurchaseCheck from '@/components/CartonSchedulePurchaseCheck.vue'
import { hasSchedulePurchaseRisk } from '@/features/carton-procurement/schedulePurchaseCheck'
import { useCartonScheduleSummaryActions } from '@/features/carton-procurement/useCartonScheduleSummaryActions'
import CartonInspectionReviewDialog, { type CartonReviewDialogRow } from '@/components/CartonInspectionReviewDialog.vue'
import { Button } from '@/components/ui/button'
import CartonOrderPaperEditor from '@/components/CartonOrderPaperEditor.vue'
import CartonScheduleBatchDialog from '@/components/CartonScheduleBatchDialog.vue'
import CartonScheduleBatchPicker, { type ScheduleBatchPickerRow } from '@/components/CartonScheduleBatchPicker.vue'
import CartonPaperWeightFields from '@/components/CartonPaperWeightFields.vue'
import type { ScheduleBatchResult } from '@/api/cartonScheduleBatch'
import { batchSourceError, matchesScheduleBatchSearch, scheduleBatchGroupKey, pendingScheduleBatches, readScheduleBatchDraft, clearScheduleBatchDraft, scheduleBatchDraftKey, scheduleSourceKey, scheduleBatchDraftVersion, SCHEDULE_BATCH_LIMIT, type ScheduleBatchPreview } from '@/features/carton-procurement/scheduleBatch'
import CartonOrderLedgerRow, { type LedgerOrderPresentation } from '@/components/CartonOrderLedgerRow.vue'
import CartonOrderEditorForm from '@/components/CartonOrderEditorForm.vue'
import CartonOrderActionDialog from '@/components/CartonOrderActionDialog.vue'
import CartonReasonQuickPicks from '@/components/CartonReasonQuickPicks.vue'
import { CARTON_REASON_PRESETS } from '@/features/carton-procurement/reasonPresets'
import CartonOrderStockFields from '@/components/CartonOrderStockFields.vue'
import CartonFilterBar from '@/components/CartonFilterBar.vue'
import CartonSourceLinks from '@/components/CartonSourceLinks.vue'
import { sourceDeliveryRoute, type CartonSourceRequest } from '@/features/carton-procurement/sourceLinks'
import { cartonUnifiedDeliveriesApi } from '@/api/cartonUnifiedDeliveries'
import CartonSpecialRequests from '@/components/CartonSpecialRequests.vue'
import CartonOrderAdjustmentForm from '@/components/CartonOrderAdjustmentForm.vue'
import CartonSpecialStockActionDialog from '@/components/CartonSpecialStockActionDialog.vue'
import type { SpecialStockAction } from '@/api/cartonSpecialStockActions'
import { cartonSpecialRequestsApi, type UnifiedOrderEntry, type SpecialRequest } from '@/api/cartonSpecialRequests'
import { cartonDimensionParts, formatCartonSpecification, UNORDERED_CUSTOMER_CODE } from '@/lib/cartonDimensions'
import { paperStandard, showPaperWeightInputs } from '@/features/carton-procurement/paperCatalog'
import CartonQuantityRuleInput from '@/components/CartonQuantityRuleInput.vue'
import { paperDemands, reusableQuantityRule, referencesAfterRemoval, quantityRuleLabel } from '@/features/carton-procurement/paperQuantity'

import { mainDocument } from '@/api/cartonQuickAssets'
import CartonQuickAssetLibrary from '@/components/CartonQuickAssetLibrary.vue'
import { canQuickAsset } from '@/features/carton-procurement/quickAssets'
import { useScheduleMarks, type ScheduleMarkPreview } from '@/features/carton-procurement/useScheduleMarks'
import CartonScheduleMarkHint from '@/components/CartonScheduleMarkHint.vue'
import CartonSupplierReceiving from '@/components/CartonSupplierReceiving.vue'
import CartonSupplierChangeTasks from '@/components/CartonSupplierChangeTasks.vue'
import type { SupplierChangeFilter, SupplierChangePendingState } from '@/api/cartonSupplierChanges'
import CartonFeedbackCenter from '@/components/CartonFeedbackCenter.vue'
import { cartonDashboardApi, type CartonDashboardWorkspace } from '@/api/cartonDashboard'
import CartonActionNotice from '@/components/CartonActionNotice.vue'
import CartonOpeningInventoryImport from '@/components/CartonOpeningInventoryImport.vue'
import CartonOrderSplitDialog from '@/components/CartonOrderSplitDialog.vue'
import CartonSplitReceiptReview from '@/components/CartonSplitReceiptReview.vue'
import CartonHistoryImportDialog from '@/components/CartonHistoryImportDialog.vue'
import CartonBatchAppendDialog from '@/components/CartonBatchAppendDialog.vue'
import CartonOrderImportDialog from '@/components/CartonOrderImportDialog.vue'
import { cartonOrderImportApi, type ImportMode } from '@/api/cartonOrderImport'
import type { BatchResult } from '@/api/cartonBatchOrders'
import { pendingCartonBatches } from '@/features/carton-procurement/batchOrders'
import CartonBusinessImportSummary from '@/components/CartonBusinessImportSummary.vue'
import CartonScheduleImportScope from '@/components/CartonScheduleImportScope.vue'
import { emptyScheduleImportScope, scheduleScopeErrors, scheduleMissingStatusLabel } from '@/api/cartonScheduleCoverage'
import CartonSettlementOverview from '@/components/CartonSettlementOverview.vue'
import CartonSupplierReturns from '@/components/CartonSupplierReturns.vue'
import CartonPayables from '@/components/CartonPayables.vue'
import CartonPriceCorrectionDialog from '@/components/CartonPriceCorrectionDialog.vue'
import type { PriceCorrectionBlocker } from '@/api/cartonPriceCorrections'
import { useMoneyPreference } from '@/features/carton-procurement/moneyPreference'
import { estimateMoney, moneyLabel, unitCostLabel, moneyTotals, type InventoryMoney } from '@/lib/cartonInventoryMoney'
import { formatBusinessDate } from '@/lib/dateTime'
import { compactScheduleResult, scheduleOrderReminder, type ScheduleOrderReminder } from '@/lib/cartonScheduleDeadline'
import { effectiveMarkSnapshot, scheduleMarkChanges, effectiveSchedulePo, scheduleCustomerPo, scheduleLinkedPoMatches, scheduleDemandSnapshot, scheduleMarkState, scheduleQuantityCandidates, scheduleQuantityMatchBasis } from '@/features/carton-procurement/scheduleDemand'
import { buildBusinessOrderAlerts, type BusinessOrderAlert, type BusinessOrderAlertKind } from '@/features/carton-procurement/businessAlerts'
import { orderDraftKey, orderDraftFormFingerprint, readOrderDraft, writeOrderDraft, removeOrderDraft, type OrderDraftContext, type OrderDraftForm, type OrderDraftMaterial } from '@/features/carton-procurement/orderDraft'
import CartonDimensionInput from '@/components/CartonDimensionInput.vue'
import { useDimensionPreference } from '@/features/carton-procurement/dimensionPreference'
import CartonMaterialCorrectionDialog from '@/components/CartonMaterialCorrectionDialog.vue'
import CartonOrderMergeDialog from '@/components/CartonOrderMergeDialog.vue'
import { orderSubmissionFor, type OrderSubmission } from '@/features/carton-procurement/orderSubmission'
import { cartonBoxSpecificationError, invalidCartonBoxSpecification, normalizeCartonOrderSpecification } from '@/lib/cartonDimensionPaste'
import { createRandomUuid } from '@/lib/randomUuid'
import { isSupplierOrderSource, type SupplierOrderSource } from '@/features/carton-procurement/supplierOrderSource'
import { useCartonMovementHistory } from '@/features/carton-procurement/useCartonMovementHistory'
import { formatShanghaiMovementTime } from '@/lib/cartonMovementTime'
import { scheduleDates } from '@/lib/cartonScheduleDeadline'
import { scheduleWorkItem, scheduleWorkViewMatches, compareScheduleWorkPriority, type ScheduleWorkView, type ScheduleWorkItem, type ScheduleOrderCategory } from '@/features/carton-procurement/scheduleWorkViews'
import CartonPaperPicker from '@/components/CartonPaperPicker.vue'
import CartonMasterWorkspace from '@/components/CartonMasterWorkspace.vue'
import { cartonCustomerResponsibilitiesApi, emptyResponsibilities } from '@/api/cartonCustomerResponsibilities'
import CartonMasterOrderAssist from '@/components/CartonMasterOrderAssist.vue'
import CartonNumberRuleHint from '@/components/CartonNumberRuleHint.vue'
import CartonMasterLookup from '@/components/CartonMasterLookup.vue'
import CartonScheduleCustomerFilter from '@/components/CartonScheduleCustomerFilter.vue'
import CartonCustomerPicker from '@/components/CartonCustomerPicker.vue'
import { cartonMasterApi, emptyMaster, masterDueRules, masterPaperOptions, type MasterRecord } from '@/api/cartonMaster'

import CartonLocationPicker from '@/components/CartonLocationPicker.vue'
import CartonReceiptAllocations from '@/components/CartonReceiptAllocations.vue'
import CartonReceiptPaperSelection from '@/components/CartonReceiptPaperSelection.vue'
import { cartonPositionsApi, type CartonLocation, type LocationAllocation } from '@/api/cartonPositions'

import { computed, defineAsyncComponent, nextTick, onBeforeUnmount, onMounted, reactive, ref, shallowRef, watch, type Component } from 'vue'
import axios from 'axios'
import {
  AlertTriangle,
  ArrowLeft,
  Bell,
  BookOpen,
  Boxes,
  Building2,
  CalendarClock,
  CheckCircle2,
  ClipboardCheck,
  Copy,
  Download,
  FileSpreadsheet,
  GitBranch,
  LayoutDashboard,
  Minus,
  PackageCheck,
  Pencil,
  Plus,
  RefreshCw,
  Search,
  Send,
  ShieldCheck,
  Truck,
  Trash2,
  Upload,
  Users,
  X,
  ChevronDown,
  ArrowRight,
  PackageOpen,
} from '@lucide/vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import {
  DialogRoot, DialogOverlay, DialogContent, DialogTitle, DialogDescription, DialogClose,
  PopoverRoot, PopoverTrigger, PopoverPortal, PopoverContent,
  type DateRange,
} from 'reka-ui'
import AccountMenu from '@/components/layout/AccountMenu.vue'
import NotificationCenter from '@/components/notifications/NotificationCenter.vue'
import { deliveryPaperNeedsReceipt, shipmentNeedsReceipt } from '@/features/carton-procurement/receiptDisplay'
import { cartonSupplierPortalApi, type PendingSupplierShipment } from '@/api/cartonSupplierPortal'
import { useWorkCenterStore } from '@/stores/workCenter'
import DateRangeFilter from '@/components/DateRangeFilter.vue'
import CartonStocktakeWorkspace from '@/components/CartonStocktakeWorkspace.vue'
import CartonExceptionDeliverySource from '@/components/CartonExceptionDeliverySource.vue'
import { exceptionGuide } from '@/features/carton-procurement/exceptionGuide'
import CartonOrderBatchActionDialog from '@/components/CartonOrderBatchActionDialog.vue'
import CartonSelectionSummary from '@/components/CartonSelectionSummary.vue'
import CartonInventoryProgress from '@/components/CartonInventoryProgress.vue'
import CartonInventorySummary from '@/components/CartonInventorySummary.vue'
import CartonReceiptDetail from '@/components/CartonReceiptDetail.vue'
import CartonReceiptHistory from '@/components/CartonReceiptHistory.vue'
import {
  cartonProcurementApi,
  type CartonAuditEventResponse,
  type CartonClosingResponse,
  type CartonPricingIssue,
  type CartonCustomerResponse,
  type CartonCustomerSaveRequest,
  type CartonExceptionResponse,
  type CartonImportBatchResponse,
  type CartonImportPreviewRow,
  type CartonInventoryBalanceResponse,
  type CartonInventoryMovementResponse,
  type CartonOrderHistorySuggestionResponse,
  type CartonOrderResponse,
  type CartonScheduleOrder,
  type CartonScheduleOrderMark,
  type CartonSupplierPromiseChange,
  type CartonSupplierPromiseLate,
  type CartonPurchaseOrderContextResponse,
  type CartonPurchaseOrderIssueResponse,
  type CartonReceiptResponse,
} from '@/api/cartonProcurement'
import {
  factoryContexts,
  getFactoryScopedRoute,
  isProductionFactoryContextId,
  type ProductionFactoryContextId,
} from '@/data/enterpriseMock'
import {
  cartonClosings as cartonClosingDemo,
  cartonCustomers,
  cartonExceptions,
  inventoryMovements as inventoryMovementDemo,
  receiptSeed,
  weeklyChecks,
  type CartonMaterialLine,
  type CartonExceptionRow,
  type InventoryMovementRow,
  type CartonOrderRow,
  type CartonTone,
  type InspectionReminderRow,
  type ReceiptLineSeed,
  type WeeklyCheckRow,
} from '@/features/carton-procurement/demoData'
import { useAppStore } from '@/stores/app'
import { useAuthStore } from '@/stores/auth'
import { getApiErrorMessage, getApiErrorMessageAsync } from '@/lib/http'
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
  else if (destination === 'receipts') {
    openReceiptPage(canReviewSupplierDeliveries.value ? 'SUPPLIER' : 'PENDING')
    setActiveTab('receipts')
  }
  else setActiveTab(destination)
}

type CartonTab = 'dashboard' | 'orders' | 'carton-marks' | 'weekly-check' | 'business-alerts' | 'receipts' | 'inventory' | 'inventory-movements' | 'inventory-summary' | 'master-data' | 'closing' | 'exceptions' | 'audit'
const DEFAULT_CARTON_SAFETY_LEAD_DAYS = 3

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
  { id: 'exceptions', label: '异常处理', shortLabel: '异常处理', icon: AlertTriangle },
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
const weeklyHistoryExpanded = ref(false)
const scheduleCustomer = ref('全部客户')
const scheduleSectionFilter = ref<'ALL' | 'PENDING' | 'SHIPPED' | 'CANCELLED'>('ALL')
const scheduleOrderTypeFilter = ref('ALL')
const weeklyImportCustomerCode = ref('')
const weeklyImportScope = ref(emptyScheduleImportScope())
watch(weeklyImportCustomerCode, () => { weeklyImportScope.value = { ...weeklyImportScope.value, full_scope_confirmed: false } })
let weeklyImportGeneration = 0
const scheduleOrderFilter = ref('ALL')
const scheduleChangeFilter = ref('ALL')
const scheduleDateField = ref<'CUSTOMER_DUE' | 'INSPECTION'>('CUSTOMER_DUE')
const scheduleDateFrom = ref(''), scheduleDateTo = ref('')
const scheduleSort = ref('WORK_PRIORITY')
const scheduleWorkView = ref<ScheduleWorkView>('ATTENTION')
const scheduleWorkViewOptions: { id: ScheduleWorkView; label: string }[] = [
  { id: 'ATTENTION', label: '当前需处理' }, { id: 'FUTURE', label: '后续待安排' },
  { id: 'ORDERED', label: '已下单 / 历史' }, { id: 'ALL', label: '全部排期' },
]
const scheduleMarkRecords = ref<Record<string, CartonScheduleOrderMark>>({})
const inspectionReview = ref<{ batchId: string; rows: Array<CartonReviewDialogRow & { customer: string }> } | null>(null)
const inspectionDialogRows = computed(() => inspectionReview.value?.rows.map(row => {
  const canRush = canIssuePurchaseOrders.value && responsibleForCustomer(row.customer)
  return { ...row, canRush, canAdjust: canRush && canAdjustSubmittedOrders.value }
}) ?? [])
const candidateScheduleRow = ref<WeeklyCheckRow | null>(null)
const candidateOrderLoading = ref('')
let inspectionReviewTrigger: HTMLElement | null = null
const scheduleMarkReview = ref<{ rows: WeeklyCheckRow[]; batchId: string; single: boolean } | null>(null)
const scheduleMarkReason = ref('')
const scheduleMarkBusy = ref('')
let scheduleMarkGeneration = 0
const selectedScheduleRowIds = ref<string[]>([])
const schedulePickerOpen = ref(false)
const scheduleBatchPicker = ref<{ groupKey: string; customer: string; item: string; anchorId: string } | null>(null)
const schedulePickerNextError = ref('')
const draftChoice = ref<{ groupKey: string; ids: string[]; raw: string | null } | null>(null)
const draftChoiceError = ref('')
const scheduleItemSearch = ref('')
const scheduleBatchOpen = ref(false)
const scheduleBatchSelection = ref<ScheduleBatchPreview[]>([])
const expectedScheduleDraft = ref<string | null>()
const scheduleBatchButton = ref<HTMLButtonElement | null>(null)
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
const closingQueryPeriod = ref(''), closingStatusFilter = ref('ALL')
let closingGeneration = 0
const exceptionStatusFilter = ref('OPEN'), exceptionTypeFilter = ref('ALL')
const exceptionOwner = ref(''), exceptionSort = ref('DEFAULT')
const exceptionOwners = computed(() => [...new Set(localExceptions.map(row => row.owner))].sort((a, b) => a.localeCompare(b, 'zh-CN')))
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
function clearWeeklyFilters() {
  schedulePage.value = 1
  scheduleSort.value = 'WORK_PRIORITY'
  selectScheduleCustomer('全部客户'); scheduleSectionFilter.value = 'ALL'
  scheduleOrderTypeFilter.value = 'ALL'
  scheduleOrderFilter.value = 'ALL'; scheduleChangeFilter.value = 'ALL'; scheduleDateField.value = 'CUSTOMER_DUE'
  scheduleDateFrom.value = ''; scheduleDateTo.value = ''
  globalSearch.value = ''
  scheduleWorkView.value = 'ALL'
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
const pendingSupplierReminders = ref<PendingSupplierShipment[]>([])
const supplierReminderTotal = ref(0)
const workCenter = useWorkCenterStore()
const supplierReminderLoading = ref(false)
const supplierReminderError = ref('')
let supplierReminderGeneration = 0
const scheduleToday = ref(businessTodayIso())
function refreshScheduleClock() { scheduleToday.value = businessTodayIso() }
const scheduleClockTimer = setInterval(refreshScheduleClock, 60_000)
window.addEventListener('focus', refreshScheduleClock)
document.addEventListener('visibilitychange', refreshScheduleClock)
let backendLoadGeneration = 0, backendLoadFactory = '', backendLoadWorkspace = ''
let backendAuxGeneration = 0, ledgerController: AbortController | undefined
let orderSearchTimer: ReturnType<typeof setTimeout> | undefined
let dashboardFilterTimer: ReturnType<typeof setTimeout> | undefined
let dashboardRead: { key: string; controller: AbortController } | undefined
const dashboardCustomersLoading = ref(false)
const customerReads = new Map<string, Promise<CartonCustomerResponse[]>>()
const savingOrder = ref(false)
const exportingOrderNo = ref('')
const exportingSelectedOrders = ref(false)
const issuingSelectedPurchaseOrders = ref(false)
const purchaseBatchConfirmation = ref('')
let resolvePurchaseBatchConfirmation: ((confirmed: boolean) => void) | undefined
let purchaseBatchActive = true
function closePurchaseBatchConfirmation(confirmed = false) {
  const resolve = resolvePurchaseBatchConfirmation
  resolvePurchaseBatchConfirmation = undefined
  purchaseBatchConfirmation.value = ''
  resolve?.(confirmed)
}
function confirmPurchaseBatch(message: string) {
  purchaseBatchConfirmation.value = message
  return new Promise<boolean>(resolve => { resolvePurchaseBatchConfirmation = resolve })
}
onBeforeUnmount(() => {
  backendLoadGeneration++; backendAuxGeneration++; ledgerController?.abort()
  if (orderSearchTimer) clearTimeout(orderSearchTimer)
  customerReads.clear()
  closingGeneration++; purchaseBatchActive = false; closePurchaseBatchConfirmation()
  supplierReminderGeneration++
  clearInterval(scheduleClockTimer)
  window.removeEventListener('focus', refreshScheduleClock)
  document.removeEventListener('visibilitychange', refreshScheduleClock)
})
const purchaseOrderDialogNo = ref('')
const purchaseOrderContextRecord = ref<CartonPurchaseOrderContextResponse | null>(null)
const loadingPurchaseOrderContext = ref(false)
const issuingPurchaseOrder = ref(false)
const downloadingPurchaseOrderIssueId = ref('')
const selectedOrderNos = ref<string[]>([])
const selectedSpecialOrderIds = ref<string[]>([])
const selectedSpecialCache = ref<SpecialRequest[]>([])
const orderStockActionTarget = ref<{ id: string; requestNo: string; action: SpecialStockAction; regularOrder?: boolean } | null>(null)
const unifiedBatchOpen = ref(false)
const batchAppendOpen = ref(false), demandImportOpen = ref(false), downloadingDemandTemplate = ref(false)
const demandImportFile = ref<File | null>(null), demandFileInput = ref<HTMLInputElement>()
const unifiedBatchAction = ref<'CONFIRM' | 'CANCEL' | 'DELETE'>('CONFIRM')
const unifiedBatchEntries = ref<UnifiedOrderEntry[]>([])
function openUnifiedBatch(action: 'CONFIRM' | 'CANCEL' | 'DELETE', entries: UnifiedOrderEntry[]) {
  if (!entries.length || entries.length > 100) { reportActionFailure('请勾选 1 至 100 张订单。'); return }
  unifiedBatchAction.value = action; unifiedBatchEntries.value = entries; unifiedBatchOpen.value = true
}
async function unifiedBatchSaved() {
  const done = unifiedBatchEntries.value
  selectedOrderNos.value = selectedOrderNos.value.filter(id => !done.some(entry => entry.order?.order_no === id))
  selectedSpecialOrderIds.value = selectedSpecialOrderIds.value.filter(id => !done.some(entry => entry.special?.id === id))
  await loadBackendData(selectedFactoryId.value, { supersede: true })
}
function clearUnifiedSelection() { selectedOrderNos.value = []; selectedSpecialOrderIds.value = []; selectedSpecialCache.value = [] }
function removeUnifiedSelection(id: string) {
  selectedOrderNos.value = selectedOrderNos.value.filter(value => `PURCHASE:${value}` !== id)
  selectedSpecialOrderIds.value = selectedSpecialOrderIds.value.filter(value => `SPECIAL:${value}` !== id)
}

const selectedExceptionNos = ref<string[]>([])
const bulkExceptionNote = ref('')
const deleteOrderTarget = ref<CartonOrderResponse | null>(null)
const deleteOrderTargets = ref<CartonOrderResponse[]>([])
const deleteOrderReason = ref('订单录入有误')
const deletingOrders = ref(false)
const undoImportTarget = ref<CartonImportBatchResponse | null>(null)
const scheduleWithdrawTarget = ref<CartonImportBatchResponse | null>(null)
const scheduleHistoryList = ref<HTMLElement | null>(null)
const undoImportReason = ref('本次导入文件有误')
const undoingImport = ref(false)
const selectedWeeklyBatchId = ref('')
const pendingScheduleNavigation = ref<{ batchId: string; kind: 'WEEKLY_SCHEDULE' | 'INSPECTION_SCHEDULE'; search?: string } | null>(null)
const selectedInspectionBatchId = ref('')
const replenishTarget = ref<CartonOrderResponse | null>(null)
const replenishResponsibility = ref<'' | 'OWN' | 'SUPPLIER'>('')
const replenishReason = ref('')
const replenishQuantities = ref<Record<string, number | string>>({})
const replenishing = ref(false)
const replenishError = ref('')
const orderDetailNo = ref('')
const orderDetailPinned = ref(false)
const openOrderMoreMenu = ref('')
const combinedPurchaseOrderMessage = ref('')
const combinedPurchaseOrderTone = ref<'progress' | 'success' | 'error'>('progress')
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
const historyOrderFileInput = ref<HTMLInputElement | null>(null)
const importingHistoryOrders = ref(false)
const showOrderModal = ref(false)
const supplierOrderSource = ref<SupplierOrderSource | null>(null)
const supplierReceiptReturnSource = ref<SupplierOrderSource | null>(null)
const orderFeedbackMessage = ref('')
const orderFeedbackElement = ref<HTMLElement | null>(null)
const editingOrderNo = ref('')
const copiedOrderNo = ref('')
const scheduleOrderSource = ref<{ batchId: string; filename: string; row: CartonImportPreviewRow } | null>(null)
const purchaseCheckGeneration = ref<number | null>(null)

function confirmSchedulePurchase() {
  const generation = purchaseCheckGeneration.value
  purchaseCheckGeneration.value = null
  if (showOrderModal.value && generation === orderFormContextGeneration) void createLocalOrder(true)
}
const orderChangeReason = ref('')
const submitSupplierOrderNo = ref('')
let scheduleConfirmation: Pick<CartonOrderResponse, 'id' | 'order_no' | 'customer_code'> | null = null
const bulkSubmitSupplierOrderNos = ref<string[]>([])
const submittingSupplierOrder = ref(false)
const cancelOrderNo = ref('')
const dateAdjustmentOrder = ref<CartonOrderResponse | null>(null)
const dateAdjustmentCustomerDue = ref('')
const dateAdjustmentDue = ref('')
const dateAdjustmentReason = ref('客户调整交期')
const dateAdjustmentBusy = ref(false)
const dateAdjustmentManualPlan = computed(() => Boolean(dateAdjustmentOrder.value
  && (dateAdjustmentOrder.value.quantity_basis === 'EXPLICIT'
    || (!dateAdjustmentOrder.value.customer_due_date && !dateAdjustmentCustomerDue.value))))
const dateAdjustmentPlan = computed(() => {
  const order = dateAdjustmentOrder.value
  return !order ? '' : dateAdjustmentManualPlan.value ? dateAdjustmentDue.value
    : dateAdjustmentCustomerDue.value ? derivePlanDueDate(order.order_date, dateAdjustmentCustomerDue.value,
      order.safety_lead_days ?? DEFAULT_CARTON_SAFETY_LEAD_DAYS) : order.due_date
})
const cancelOrderReason = ref('')
const supplierChangeTasksRef = ref<{ refresh: () => Promise<void> } | null>(null)
const supplierChangeOpen = ref(false), supplierChangeShowClosed = ref(false)
type SupplierNoticeFilter = SupplierChangeFilter | 'promise'
const supplierNoticeFilter = ref<SupplierNoticeFilter>()
const supplierChangeState = ref<SupplierChangePendingState>({ loading: true, error: '', counts: { REGULAR: 0, SPECIAL: 0, REPLENISHMENT: 0, PRINT: 0 }, stats: { pending: 0, read: 0, cancellation: 0, disputed: 0, overdue: 0 } })
const promiseChanges = ref<CartonSupplierPromiseChange[]>([])
const promiseLate = ref<CartonSupplierPromiseLate[]>([])
const promiseAcks = ref<Set<string>>(new Set())
const promiseChangeLoading = ref(false)
const promiseChangeError = ref('')
const promiseAcking = ref('')
const promiseNoticeOffset = ref(0), promiseNoticeTotal = ref<number | null>(null), promiseNoticeMore = ref(false)
const promiseNoticeCount = computed(() => promiseNoticeTotal.value ?? promiseNotices.value.length)
const promiseNoticeContext = () => JSON.stringify([selectedFactoryId.value, authStore.currentUser?.id,
  authStore.authorizationVersion, authStore.currentUser?.identity?.employment_epoch, canReadRegularCarton.value])
let promiseChangeGeneration = 0
let promiseNoticesDisposed = false
onBeforeUnmount(() => { promiseNoticesDisposed = true; promiseChangeGeneration++ })
interface PromiseNotice { key: string; orderNo: string; text: string; detail: string }
const promiseNotices = computed<PromiseNotice[]>(() => {
  const items: PromiseNotice[] = []
  for (const row of promiseLate.value) {
    if (promiseAcks.value.has(row.key)) continue
    const document = row.source_kind === 'REPLENISHMENT' ? `补单 ${row.document_no}` : row.order_no
    items.push({ key: row.key, orderNo: row.order_no, text: `${document} · ${row.customer_name}`,
      detail: `${row.packaging_type}${row.planned_date ? `计划 ${row.planned_date}，` : ''}承诺 ${row.promised_date}，比计划晚 ${row.difference_days} 天` })
  }
  for (const change of promiseChanges.value) {
    const key = `CHANGE:${change.id}`
    if (promiseAcks.value.has(key)) continue
    const document = change.source_kind === 'REPLENISHMENT' ? `补单 ${change.document_no}` : change.order_no
    items.push({ key, orderNo: change.order_no, text: `${document} · ${change.packaging_type}`,
      detail: `${change.planned_date ? `计划 ${change.planned_date}；` : ''}供应商把承诺从 ${change.previous_promised_date} 改到 ${change.promised_date}` })
  }
  return items
})
const supplierNoticeChips: { filter: SupplierNoticeFilter; label: string }[] = [
  { filter: 'pending', label: '待确认' },
  { filter: 'read', label: '已读未回' },
  { filter: 'cancellation', label: '停止通知待确认' },
  { filter: 'disputed', label: '有异议' },
  { filter: 'promise', label: '承诺晚到/改期' },
]
const supplierTaskFilter = computed(() => supplierNoticeFilter.value === 'promise' ? undefined : supplierNoticeFilter.value)
function supplierNoticeCount(filter: SupplierNoticeFilter) {
  if (filter === 'promise') {
    if (promiseChangeError.value) return '暂不可用'
    return (!dashboardAuxReady.value || promiseChangeLoading.value) && promiseNoticeTotal.value === null ? '读取中' : promiseNoticeCount.value
  }
  if (supplierChangeState.value.error) return '暂不可用'
  if (supplierChangeState.value.loading) return '读取中'
  const state = supplierChangeState.value
  return state.stats?.[filter] ?? (filter === 'pending' ? Object.values(state.counts).reduce((sum, count) => sum + count, 0) : 0)
}
function openSupplierNotices(filter?: SupplierNoticeFilter) {
  const showPromises = !filter || filter === 'promise'
  if (showPromises && filter !== supplierNoticeFilter.value && promiseNoticeOffset.value > 0) void loadPromiseChanges()
  supplierNoticeFilter.value = filter
  supplierChangeOpen.value = true
}
const supplierChangeCountLabel = computed(() => {
  const state = supplierChangeState.value
  if (state.loading || promiseChangeLoading.value) return '读取中…'
  if (state.error || promiseChangeError.value) return '暂不可用'
  const pending = state.stats?.pending ?? Object.values(state.counts).reduce((sum, value) => sum + value, 0)
  return `${pending + promiseNoticeCount.value} 项待处理`
})
async function loadPromiseChanges(more = false) {
  if (!canReadRegularCarton.value || promiseNoticesDisposed) return
  const factory = selectedFactoryId.value, context = promiseNoticeContext(), token = ++promiseChangeGeneration
  const offset = more ? promiseNoticeOffset.value + 20 : 0
  promiseChangeLoading.value = true; promiseChangeError.value = ''
  try {
    const result = await cartonProcurementApi.supplierPromiseNotices(factory, 20, offset)
    if (token === promiseChangeGeneration && context === promiseNoticeContext()) {
      promiseChanges.value = more ? [...promiseChanges.value, ...result.changes] : result?.changes ?? []
      promiseLate.value = more ? [...promiseLate.value, ...result.late] : result?.late ?? []
      promiseAcks.value = new Set(result?.acknowledged ?? [])
      promiseNoticeOffset.value = offset
      promiseNoticeTotal.value = result?.total ?? null
      promiseNoticeMore.value = Boolean(result?.has_more)
    }
  } catch (error) {
    if (token === promiseChangeGeneration && context === promiseNoticeContext()) promiseChangeError.value = getApiErrorMessage(error)
  } finally {
    if (token === promiseChangeGeneration) promiseChangeLoading.value = false
  }
}
async function acknowledgePromise(notice: PromiseNotice) {
  if (promiseAcking.value) return
  const factory = selectedFactoryId.value, context = promiseNoticeContext()
  promiseAcking.value = notice.key
  try {
    await cartonProcurementApi.acknowledgePromiseNotice(factory, notice.key)
    if (promiseNoticesDisposed || context !== promiseNoticeContext()) return
    const next = new Set(promiseAcks.value)
    next.add(notice.key)
    promiseAcks.value = next
    if (promiseNoticeTotal.value !== null) promiseNoticeTotal.value = Math.max(0, promiseNoticeTotal.value - 1)
    // Acknowledgements change the pending queue's offsets; restart from its first page.
    await loadPromiseChanges()
  } catch (error) {
    if (context === promiseNoticeContext()) reportActionFailure(`确认收到失败：${getApiErrorMessage(error)}`)
  } finally {
    if (context === promiseNoticeContext()) promiseAcking.value = ''
  }
}
const cancellingOrder = ref(false)
const appendOrderNo = ref('')
const appendOrderQuantity = ref(0)
const appendLineTargets = reactive<Record<string, number | string>>({})
const reduceLineTargets = reactive<Record<string, number | string>>({})
const DEFAULT_APPEND_ORDER_REASON = '客人追加订单'
const DEFAULT_REDUCE_ORDER_REASON = '客人退单'
const appendOrderReason = ref(DEFAULT_APPEND_ORDER_REASON)
const appendOrderCustomerDueDate = ref('')
const appendOrderDueDate = ref('')
const appendingOrder = ref(false)
const reduceOrderNo = ref('')
const reduceOrderQuantity = ref(0)
const reduceOrderReason = ref(DEFAULT_REDUCE_ORDER_REASON)
const reducingOrder = ref(false)
const showCustomerModal = ref(false)
const customerCreatedFromOrder = ref(false)
const customerEditError = ref('')
let customerEditGeneration = 0
const savingCustomer = ref(false)
const editingCustomerId = ref('')
const receiptFeedbackMessage = ref('')
const receiptFeedbackTone = ref<'error' | 'warning'>('error')
const manualDeliveryNoteInput = ref<HTMLInputElement | null>(null)
const manualDeliveryDateInput = ref<HTMLInputElement | null>(null)
const manualAcceptanceDateInput = ref<HTMLInputElement | null>(null)
const receiptEntryMode = ref<'IMPORT' | 'MANUAL' | 'UNORDERED'>('MANUAL')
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
const receiptOrderSort = ref<'DUE_ASC' | 'DUE_DESC' | 'DEFAULT'>('DUE_ASC')
const showReceiptDialog = ref(false)
const receiptDialogTrigger = ref<HTMLButtonElement | null>(null)
const manualReceiptOrderNos = ref<string[]>([])
const manualReceiptSpecialIds = ref<string[]>([])
const expandedReceiptSources = ref<string[]>([])
const manualReceiptDialogSources = ref<string[]>([])
let pendingWarehouseSubmission: { fingerprint: string; requestId: string } | null = null
const receiptContractKey = ref('')
const receiptBusinessKind = ref('ALL')
const pendingSpecialOrders = ref<SpecialRequest[]>([])
const receiptDueCalendarValue = shallowRef<DateRange>({ start: undefined, end: undefined })
const receiptPlannedDueFrom = computed(() => receiptDueCalendarValue.value.start?.toString() ?? '')
const receiptPlannedDueTo = computed(() => receiptDueCalendarValue.value.end?.toString() ?? '')
const receiptFileInput = ref<HTMLInputElement | null>(null)
const selectedReceiptFileName = ref('')
const weeklyFileInput = ref<HTMLInputElement | null>(null)
const selectedWeeklyFileName = ref('')
const importingWeekly = ref(false)
const businessAlertStatusFilter = ref<'ACTIONABLE' | 'ALL'>('ACTIONABLE')
const businessAlertKindFilter = ref<'ALL' | 'ACTIONABLE' | 'TIMING' | 'REDUCTION' | 'MISSING_ORDER' | 'NEW_ORDER' | 'QUANTITY_INCREASE' | 'QUANTITY_DECREASE' | 'SCHEDULE_CANCELLED' | 'CANCELLED_AFTER_ORDER'>('ACTIONABLE')
type WeeklyCheckMode = 'ORDER_GAP' | 'INSPECTION_REMINDER' | 'HISTORY'
const scheduleRulesOpen = ref(false)
const weeklyCheckMode = ref<WeeklyCheckMode>('ORDER_GAP')
const legacyWeeklyBatch = ref(false)
const showScheduleSummary = computed(() => weeklyCheckMode.value === 'ORDER_GAP' && !legacyWeeklyBatch.value)
const summaryRevision = ref(0)
const summaryInitialCustomer = ref('')
const summarySearchSubmit = ref(0)
const previewScheduleSource = ref<Pick<ScheduleSourcePoint, 'batch_id'> & Partial<ScheduleSourcePoint> | null>(null)
function showCurrentSchedule() {
  legacyWeeklyBatch.value = false
  weeklyCheckMode.value = 'ORDER_GAP'
}
function openDashboardSchedule() {
  const customer = selectedCustomer.value
  summaryInitialCustomer.value = customer === '全部客户' ? '' :
    customerRecords.value.find(item => item.factory_id === selectedFactoryId.value && item.customer_name === customer)?.customer_code ?? ''
  showCurrentSchedule()
  setActiveTab('weekly-check')
}
function openScheduleSource(point: ScheduleSourcePoint) {
  previewScheduleSource.value = point
}

const inspectionFileInput = ref<HTMLInputElement | null>(null)
const selectedInspectionFileName = ref('')
const inspectionAdvanceDays = ref(3)
const importingInspection = ref(false)
const importingReceipt = ref(false)
const deletingReceiptImport = ref(false)
const savingReceipt = ref(false)
const confirmingReceipt = ref(false)
const receiptBatchId = ref('')
const receiptImportBatch = ref<CartonImportBatchResponse | null>(null)
const receiptImportRows = ref<CartonImportPreviewRow[]>([])
const receiptDeliveryNoteNo = ref('DN26061301')
const receiptDeliveryDate = ref(businessTodayIso())
const receiptAcceptanceDate = ref(businessTodayIso())
const currentReceipt = ref<CartonReceiptResponse | null>(null)
const legacyReceiptCorrection = ref<{ receiptId: string; supplierId: string } | null>(null)
const receiptRecords = ref<CartonReceiptResponse[]>([])
const weeklyImportHistory = ref<CartonImportBatchResponse[]>([])
const inspectionImportHistory = ref<CartonImportBatchResponse[]>([])
const scheduleHistoryLoading = ref(false), scheduleHistoryError = ref('')
const importDetailLoading = ref(false), importDetailError = ref('')
const activeWeeklyBatch = ref<CartonImportBatchResponse | null>(null)
const latestCustomerWeeklyBatchId = ref('')
let latestKnownForRestoredBatch = ''
const activeInspectionBatch = ref<CartonImportBatchResponse | null>(null)
const scheduleMarkPreview = ref<ScheduleMarkPreview | null>(null)
let scheduleHistorySequence = 0, importDetailSequence = 0
function matchesScheduleDetail(detail: CartonImportBatchResponse | undefined, factory: string, id: string,
  kind: CartonImportBatchResponse['import_type']): detail is CartonImportBatchResponse {
  return detail?.id === id && detail.factory_id === factory
    && detail.import_type === kind && detail.detail_loaded !== false
}

async function viewImportResult(batch: CartonImportBatchResponse, knownLatest = '', prepared?: CartonImportBatchResponse) {
  const token = ++importDetailSequence, factory = selectedFactoryId.value, viewer = authStore.currentUser?.id, authorization = authStore.authorizationVersion
  importDetailLoading.value = true; importDetailError.value = ''
  try {
    const data = matchesScheduleDetail(prepared, factory, batch.id, batch.import_type)
      ? prepared : (batch.detail_loaded === false ? await cartonProcurementApi.importDetail(factory, batch.id) : batch)
    if (token !== importDetailSequence || factory !== selectedFactoryId.value || viewer !== authStore.currentUser?.id || authorization !== authStore.authorizationVersion || activeTab.value !== 'weekly-check') return
    if (data.id !== batch.id || (data.factory_id && data.factory_id !== factory) || data.import_type !== batch.import_type) throw new Error('排期明细与当前批次不一致，请重试')
    if (data.status === 'REJECTED') throw new Error('该批次已撤销，请刷新历史列表')
    if (data.import_type === 'WEEKLY_SCHEDULE') restoreWeeklyImport(data, knownLatest)
    else restoreInspectionImport(data)
  } catch (cause) { if (token === importDetailSequence) importDetailError.value = getApiErrorMessage(cause) }
  finally { if (token === importDetailSequence) importDetailLoading.value = false }
}

async function loadEntryScheduleEvidence(factory: string, current: () => boolean, batchId?: string) {
  const generation = scheduleEvidenceGeneration
  const applicable = () => current() && generation === scheduleEvidenceGeneration
  try {
    const result = await cartonProcurementApi.scheduleEvidence(factory, batchId).catch(error => {
      if (!batchId || !axios.isAxiosError(error) || error.response?.status !== 404 || !applicable()) throw error
      return cartonProcurementApi.scheduleEvidence(factory)
    })
    if (!applicable()) return undefined
    scheduleOrderRecords.value = result.orders
    scheduleMarkRecords.value = result.marks
    scheduleEvidenceGeneration++
    scheduleEvidenceLoading.value = false
    scheduleEvidenceError.value = false
    return result.batch
  } catch (error) {
    if (applicable()) {
      scheduleEvidenceGeneration++
      scheduleEvidenceLoading.value = false
      scheduleEvidenceError.value = true
    }
    throw error
  }
}

async function loadScheduleHistory(restore = false, includeEvidence = false) {
  if (weeklyCheckMode.value === 'HISTORY') return
  const token = ++scheduleHistorySequence, factory = selectedFactoryId.value, viewer = authStore.currentUser?.id, authorization = authStore.authorizationVersion
  const kind: 'WEEKLY_SCHEDULE' | 'INSPECTION_SCHEDULE' = weeklyCheckMode.value === 'ORDER_GAP' ? 'WEEKLY_SCHEDULE' : 'INSPECTION_SCHEDULE'
  const current = () => token === scheduleHistorySequence && factory === selectedFactoryId.value
    && viewer === authStore.currentUser?.id && authorization === authStore.authorizationVersion && activeTab.value === 'weekly-check'
    && weeklyCheckMode.value === (kind === 'WEEKLY_SCHEDULE' ? 'ORDER_GAP' : 'INSPECTION_REMINDER')
  scheduleHistoryLoading.value = true; scheduleHistoryError.value = ''
  try {
    const page = await cartonProcurementApi.listImportsPage(factory, { types: [kind], limit: 20, offset: 0, customer: scheduleCustomer.value })
    if (!current()) return
    const history = kind === 'WEEKLY_SCHEDULE' ? weeklyImportHistory : inspectionImportHistory
    history.value = page.items
    const navigation = pendingScheduleNavigation.value
    const selected = kind === 'WEEKLY_SCHEDULE' ? activeWeeklyBatch.value : activeInspectionBatch.value
    const batch = page.items.find(item => item.id === selected?.id) ?? (selected ? { ...selected, detail_loaded: false } : page.items.find(item => item.status !== 'REJECTED'))
    const batchId = navigation?.kind === kind ? navigation.batchId
      : restore && batch?.status !== 'REJECTED' && batch?.detail_loaded === false ? batch.id : undefined
    let prepared: CartonImportBatchResponse | undefined
    let evidenceFailure: { cause: unknown } | undefined
    try {
      if (includeEvidence) prepared = await loadEntryScheduleEvidence(factory, current, batchId)
    } catch (cause) {
      evidenceFailure = { cause }
    }
    if (!current()) return
    if (navigation?.kind === kind) {
      const batch = matchesScheduleDetail(prepared, factory, navigation.batchId, kind) ? prepared
        : kind === 'WEEKLY_SCHEDULE' ? await cartonDashboardApi.batch(factory, navigation.batchId)
          : await cartonProcurementApi.importDetail(factory, navigation.batchId)
      if (!current() || pendingScheduleNavigation.value !== navigation) return
      if (batch.id !== navigation.batchId || batch.status === 'REJECTED' || batch.factory_id !== factory || batch.import_type !== kind) {
        throw new Error('原排期批次已撤回或当前不可用。')
      }
      if (kind === 'WEEKLY_SCHEDULE') restoreWeeklyImport(batch)
      else restoreInspectionImport(batch)
      if (navigation.search) globalSearch.value = navigation.search
      pendingScheduleNavigation.value = null
    } else if (restore) {
      if (batch?.status === 'REJECTED') {
        if (kind === 'WEEKLY_SCHEDULE') { activeWeeklyBatch.value = null; selectedWeeklyBatchId.value = ''; selectedWeeklyFileName.value = ''; localWeeklyChecks.splice(0) }
        else { activeInspectionBatch.value = null; selectedInspectionBatchId.value = ''; selectedInspectionFileName.value = ''; localInspectionChecks.splice(0) }
      } else if (batch) {
        const code = batch.parse_summary.schedule_customer?.customer_code || ''
        const knownLatest = kind === 'WEEKLY_SCHEDULE'
          ? page.items.find(item => item.status !== 'REJECTED' && (item.parse_summary.schedule_customer?.customer_code || '') === code)?.id
          : undefined
        await viewImportResult(batch, knownLatest, prepared)
      }
    }
    if (evidenceFailure) throw evidenceFailure.cause
  } catch (cause) { if (current()) { scheduleHistoryError.value = getApiErrorMessage(cause); throw cause } }
  finally { if (token === scheduleHistorySequence) scheduleHistoryLoading.value = false }
}

const HISTORY_PAGE_SIZE = 20
const historyItems = ref<CartonImportBatchResponse[]>([])
const historyTotal = ref(0), historyPage = ref(1), historyLoading = ref(false), historyError = ref('')
const historyType = ref<'ALL' | 'WEEKLY_SCHEDULE' | 'INSPECTION_SCHEDULE'>('ALL')
const historyStatus = ref<'ALL' | 'ACTIVE' | 'REJECTED'>('ALL')
const historyDateFrom = ref(''), historyDateTo = ref('')
const historySearch = ref(''), historyCustomer = ref('全部客户')
const latestScheduleBatch = ref<CartonImportBatchResponse | null>(null)
let latestHistoryChecked = false
const importedCustomerOptions = ref<{ code: string; label: string }[]>([])
const historyCustomerOptionsError = ref('')
let historySequence = 0, historySearchTimer: ReturnType<typeof setTimeout> | null = null
let openingHistoryResult = false
const historyTypeOptions = [{ id: 'ALL', label: '全部类型' }, { id: 'WEEKLY_SCHEDULE', label: '下单排期' }, { id: 'INSPECTION_SCHEDULE', label: '查货排期' }] as const
const historyStatusOptions = [{ id: 'ALL', label: '全部状态' }, { id: 'ACTIVE', label: '有效' }, { id: 'REJECTED', label: '已撤销' }] as const
const historyTypeLabel = (value: string) => value === 'INSPECTION_SCHEDULE' ? '查货排期' : '下单排期'
const historyDateInvalid = computed(() => Boolean(historyDateFrom.value && historyDateTo.value && historyDateFrom.value > historyDateTo.value))
const historyPageCount = computed(() => Math.max(1, Math.ceil(historyTotal.value / HISTORY_PAGE_SIZE)))
const latestScheduleHint = computed(() => {
  const batch = latestScheduleBatch.value
  if (!batch) return '本厂尚无下单排期导入'
  const day = (batch.created_at || '').slice(0, 10)
  const today = formatBusinessDate(new Date().toISOString())
  const days = day ? Math.round((Date.parse(today + 'T00:00:00Z') - Date.parse(day + 'T00:00:00Z')) / 86400000) : Number.NaN
  const age = !Number.isFinite(days) ? '日期待核实' : days <= 0 ? '今天' : days === 1 ? '昨天' : `${days} 天前`
  return `本厂最近一次排期导入：${age} · ${batch.parse_summary.schedule_customer?.customer_name || '未绑定客户'}`
})
async function loadHistory(propagateError = false) {
  if (weeklyCheckMode.value !== 'HISTORY') return
  const token = ++historySequence, factory = selectedFactoryId.value, viewer = authStore.currentUser?.id, authorization = authStore.authorizationVersion
  const current = () => token === historySequence && factory === selectedFactoryId.value && viewer === authStore.currentUser?.id
    && authorization === authStore.authorizationVersion && activeTab.value === 'weekly-check' && weeklyCheckMode.value === 'HISTORY'
  if (historyDateInvalid.value) {
    historyLoading.value = false; historyError.value = '结束日期不能早于开始日期。'
    return
  }
  historyLoading.value = true; historyError.value = ''
  try {
    const types: ('WEEKLY_SCHEDULE' | 'INSPECTION_SCHEDULE')[] = historyType.value === 'ALL' ? ['WEEKLY_SCHEDULE', 'INSPECTION_SCHEDULE'] : [historyType.value]
    const readPage = (page: number) => cartonProcurementApi.listImportsPage(factory, {
      types, status: historyStatus.value, search: historySearch.value.trim(), customer: historyCustomer.value,
      dateFrom: historyDateFrom.value, dateTo: historyDateTo.value,
      limit: HISTORY_PAGE_SIZE, offset: (page - 1) * HISTORY_PAGE_SIZE,
    })
    let page = await readPage(historyPage.value)
    if (!current()) return
    const lastPage = Math.max(1, Math.ceil(page.total / HISTORY_PAGE_SIZE))
    if (historyPage.value > lastPage) {
      historyPage.value = lastPage
      page = await readPage(lastPage)
      if (!current()) return
    }
    historyItems.value = page.items; historyTotal.value = page.total
    if (propagateError || !latestHistoryChecked) {
      const latest = await cartonProcurementApi.listImportsPage(factory, { types: ['WEEKLY_SCHEDULE'], limit: 1, offset: 0 })
      if (!current()) return
      latestScheduleBatch.value = latest.items[0] ?? null
      latestHistoryChecked = true
      void refreshHistoryCustomerOptions()
    }
  } catch (cause) {
    if (!current()) return
    historyError.value = getApiErrorMessage(cause)
    if (propagateError) throw cause
  } finally {
    if (token === historySequence) historyLoading.value = false
  }
}
async function refreshHistoryCustomerOptions() {
  const factory = selectedFactoryId.value, viewer = specialViewerKey.value
  const current = () => factory === selectedFactoryId.value && viewer === specialViewerKey.value
    && activeTab.value === 'weekly-check' && weeklyCheckMode.value === 'HISTORY'
  historyCustomerOptionsError.value = ''
  try {
    const options = await cartonProcurementApi.importCustomerOptions(factory)
    if (current()) importedCustomerOptions.value = options
  } catch (error) {
    if (current()) historyCustomerOptionsError.value = getApiErrorMessage(error)
  }
}
async function openHistoryBatch(batch: CartonImportBatchResponse) {
  if (batch.status === 'REJECTED') {
    previewScheduleSource.value = { batch_id: batch.id }
    return
  }
  legacyWeeklyBatch.value = batch.import_type === 'WEEKLY_SCHEDULE'
  openingHistoryResult = true
  weeklyCheckMode.value = batch.import_type === 'INSPECTION_SCHEDULE' ? 'INSPECTION_REMINDER' : 'ORDER_GAP'
  await nextTick()
  openingHistoryResult = false
  await viewImportResult(batch)
  if (legacyWeeklyBatch.value) scheduleWorkView.value = 'ALL'
}
function goHistoryPage(page: number) {
  historyPage.value = Math.min(Math.max(1, page), historyPageCount.value)
  void loadHistory()
}
const historyReviewCount = (batch: CartonImportBatchResponse) => typeof batch.parse_summary.review_count === 'number' ? batch.parse_summary.review_count : null
const historyAsOf = (batch: CartonImportBatchResponse) => batch.parse_summary.schedule_coverage?.as_of_date || '未声明'
const showInventoryImport = ref(false)
const showStocktake = ref(false)
const stocktakeSourceId = ref('')
const stocktakeWorkspace = ref<InstanceType<typeof CartonStocktakeWorkspace> | null>(null)
const openingInventoryWorkspace = ref<InstanceType<typeof CartonOpeningInventoryImport> | null>(null)
const showInventoryOperation = ref(false)
const showInventoryRelocation = ref(false)
const relocationTarget = shallowRef<InventoryBalanceRow | null>(null)
const relocationLocation = ref('')
const relocationQuantity = ref(0)
const inventoryLocations = ref<CartonLocation[]>([])
const inventoryPaperType = ref(''), inventoryUnit = ref('')
const inventoryBusinessKind = ref('ALL')
const inventoryKindLabels: Record<string, string> = { PURCHASE: '正单', SAMPLE: '样板单', WORKSHOP_MISC: '杂单', SUPPLIER_GIFT: '历史赠送', LEGACY: '其他历史库存' }
const inventoryPaperOptions = computed(() => [...new Set(localInventoryBalances.map(row => row.packagingType))].sort())
const inventoryUnitOptions = computed(() => [...new Set(localInventoryBalances.map(row => row.unit))].sort())
const warehouseFilter = ref(''), locationFilter = ref('')
const masterWorkspace = ref(emptyMaster())
const masterSection = ref('SETTINGS')
const masterLoaded = ref(false), masterError = ref('')
const scheduleRuleRecords = ref<MasterRecord[]>([])
const scheduleRulesLoaded = ref(false)
const chosenMaster = ref<Pick<MasterRecord, 'id' | 'revision' | 'code'> | null>(null)
const outboundWorkshop = ref(''), bulkWorkshops = ref<Record<string, string>>({})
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
function applyMaster(row: MasterRecord) {
  if (editingOrderStructureLocked.value) return
  orderForm.itemNo = row.code; orderForm.productName = row.data.product_name || ''
  orderForm.materials.splice(0, orderForm.materials.length, ...(row.data.lines || []).map((l, i) => ({
    id: `MASTER-${row.id}-${i}`, packagingType: l.packaging_type, paperQuality: l.paper_quality,
    specification: l.specification, dimensionUnit: l.dimension_unit, unit: l.unit,
    quantityRule: reusableQuantityRule(l.quantity_rule), unitsPerCarton: l.usage_quantity == null ? '' as const : Number(l.usage_quantity), unitPrice: 0, currency: 'CNY', priceSource: 'manual', note: '',
    processNote: l.process_note,
    netWeight: l.net_weight_kg == null ? '' as const : Number(l.net_weight_kg),
    grossWeight: l.gross_weight_kg == null ? '' as const : Number(l.gross_weight_kg),
  })))
  chosenMaster.value = row
}
function orderFromMaster(row: MasterRecord) { if (apiConnected.value && prepareOrderFromSource()) { showOrderModal.value = true; applyMaster(row) } }
const outboundKind = ref('USAGE')
const inventoryReturnDate = ref('')
const outboundKinds = [{ id: 'USAGE', label: '正常领用／发货' }, { id: 'RETURN', label: '退供应商' }, { id: 'LOSS', label: '损耗／报损' }, { id: 'LOAN', label: '借出' }, { id: 'OTHER', label: '其他用途' }]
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
  return status !== 'ACCEPTED' && status !== 'NOT_REQUIRED'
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
  const parts = [acceptance.document_no, `已接单 ${acceptance.accepted_line_count}/${acceptance.total_line_count} 项纸品`]
  if (acceptance.accepted_at) {
    const acceptedAt = new Date(acceptance.accepted_at)
    if (Number.isFinite(acceptedAt.getTime())) parts.push(`最近接单：${acceptedAt.toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai', hour12: false })}`)
  }
  return parts.filter(Boolean).join(' · ')
}

const relocationNote = ref('')
const relocationBusy = ref(false)
const relocationFeedback = ref('')
const inventoryBulkMode = ref(false)
const inventoryBulkQuantities = ref<Record<string, string | number>>({})
const inventoryDialogTrigger = shallowRef<HTMLElement | null>(null)
const inventoryTargetId = ref('')
const inventoryOperationQuantity = ref<number | ''>('')
const inventoryOperationLocation = ref('')
const inventoryOperationDocumentNo = ref('')
const inventoryOutboundReasons = computed(() => ({ USAGE: ['客户要货', '补货', '生产领用'], RETURN: ['退供应商'], LOSS: ['损耗', '报损'], LOAN: ['借出'], OTHER: ['其他'] }[outboundKind.value] ?? ['其他']))
watch(outboundKind, () => { inventoryOperationReason.value = outboundKind.value === 'OTHER' ? '' : inventoryOutboundReasons.value[0] ?? '' })
const inventoryOperationReason = ref('客户要货')
const selectedInventoryTargetIds = ref<string[]>([])
const inventoryBalanceSort = ref<'DEFAULT' | 'CUSTOMER_ASC' | 'CONTRACT_ASC' | 'ITEM_ASC' | 'LOCATION_ASC' | 'BALANCE_ASC' | 'BALANCE_DESC' | 'INBOUND_ASC' | 'INBOUND_DESC'>('DEFAULT')
const inventoryTextCollator = new Intl.Collator('zh-CN', { numeric: true, sensitivity: 'base' })
const inventoryBalanceDateRange = shallowRef<DateRange>({ start: undefined, end: undefined })
const inventoryBalanceDateFrom = computed(() => inventoryBalanceDateRange.value.start?.toString() ?? '')
const inventoryBalanceDateTo = computed(() => inventoryBalanceDateRange.value.end?.toString() ?? '')
const inventoryMovementFilter = ref<'ALL' | 'INBOUND' | 'OUTBOUND' | 'ADJUSTMENT' | 'REVERSAL'>('ALL')
const inventoryMovementDateRange = shallowRef<DateRange>({ start: undefined, end: undefined })
const inventoryDateFrom = computed(() => inventoryMovementDateRange.value.start?.toString() ?? '')
const inventoryDateTo = computed(() => inventoryMovementDateRange.value.end?.toString() ?? '')
const inventoryOperationBusy = ref(false)
const inventoryOperationFeedback = ref('')
const receiptHistoryStatus = ref('ALL')
const receiptHistoryDateField = ref('ACCEPTANCE'), receiptHistorySort = ref('DESC')
const supplierReceivingRef = ref<{ refresh: () => Promise<void>; saving?: boolean; resumeOrderSource?: (source: SupplierOrderSource, orderId?: string) => Promise<boolean> } | null>(null)
const openingSupplierReversal = ref(false)
let supplierReversalGeneration = 0
onBeforeUnmount(() => { supplierReversalGeneration++ })
async function openSupplierReceiptReversal(receiptId: string) {
  if (!canCorrectReceipt.value) { reportActionFailure('需要当前厂区的收料及库存操作权限。'); return }
  if (openingSupplierReversal.value) return
  const factory = selectedFactoryId.value, token = ++supplierReversalGeneration
  const current = () => token === supplierReversalGeneration && factory === selectedFactoryId.value && canCorrectReceipt.value
  openingSupplierReversal.value = true
  try {
    const receipt = await cartonProcurementApi.receiptDetail(factory, receiptId, receiptViewScope)
    if (!current()) return
    if (!receipt) { reportActionFailure('收料单状态已变化，请刷新供应商收货记录。'); await supplierReceivingRef.value?.refresh(); return }
    openReceiptCorrection(receipt)
  } catch (cause) { if (current()) reportActionFailure(getApiErrorMessage(cause)) }
  finally { if (token === supplierReversalGeneration) openingSupplierReversal.value = false }
}
const receiptHistoryDateRange = shallowRef<DateRange>({ start: undefined, end: undefined })
const receiptDetailTarget = ref<CartonReceiptResponse | null>(null)
const receiptDetailPinned = ref(false)
const receiptCorrectionTarget = ref<CartonReceiptResponse | null>(null)
const receiptCorrectionReason = ref('')
const receiptCorrectionError = ref('')
const receiptCorrectionBusy = ref(false)
const receiptCorrectionNote = ref('')
const reversingMovementId = ref('')
const reversalReason = ref('')
const reversalBusy = ref(false)
const closingPeriod = ref(dateOffsetIso(`${businessTodayIso().slice(0, 7)}-01`, -1).slice(0, 7))
const closingBusyId = ref('')
const closingDecision = ref<{ closing: CartonClosingResponse; action: 'LOCK' | 'UNLOCK' } | null>(null)
const closingDecisionReason = ref('')
const closingDecisionError = ref('')
const canFinalizeClosing = computed(() => apiConnected.value && authStore.can('carton_procurement:closing_manage')
  && authStore.can('carton_procurement:order_adjust'))
const exceptionBusyId = ref('')
const inventoryReportRefreshKey = ref(0)
const auditRecords = ref<CartonAuditEventResponse[]>([])
const auditSearch = ref('')
const auditEventFilter = ref('ALL')
const auditActorFilter = ref('ALL')
const auditDateFrom = ref('')
const auditDateTo = ref('')
const auditPage = ref(1), auditTotal = ref(0), auditSort = ref('DESC'), auditLoading = ref(false), auditError = ref('')
const auditPageRows = ref<CartonAuditEventResponse[]>([]), auditLabels = ref<Record<string, string>>({}), auditActors = ref<{ id: string; name: string }[]>([])
const auditDetails = ref<Record<string, CartonAuditEventResponse>>({}), auditDetailErrors = ref<Record<string, string>>({}), auditDetailBusy = ref<Record<string, boolean>>({})
async function expandAudit(row: CartonAuditEventResponse, event: Event) {
  if (!(event.target as HTMLDetailsElement).open) { delete auditDetailErrors.value[row.id]; return }
  if (auditDetails.value[row.id] || auditDetailBusy.value[row.id] || auditDetailErrors.value[row.id]) return
  const token = auditSequence, factory = selectedFactoryId.value
  auditDetailBusy.value[row.id] = true; delete auditDetailErrors.value[row.id]
  try {
    const detail = await cartonProcurementApi.auditDetail(factory, row.id)
    if (token === auditSequence && factory === selectedFactoryId.value) auditDetails.value[row.id] = detail
  } catch (cause) { if (token === auditSequence) auditDetailErrors.value[row.id] = getApiErrorMessage(cause) }
  finally { if (token === auditSequence) auditDetailBusy.value[row.id] = false }
}
let auditSequence = 0, auditTimer: ReturnType<typeof setTimeout> | undefined
async function loadAuditPage() {
  if (activeTab.value !== 'audit') return
  const token = ++auditSequence, factory = selectedFactoryId.value, viewer = authStore.currentUser?.id
  auditDetails.value = {}; auditDetailErrors.value = {}; auditDetailBusy.value = {}
  auditLoading.value = true; auditError.value = ''; auditPageRows.value = []
  try {
    const result = await cartonProcurementApi.listAuditEventsPage(factory, { search: auditSearch.value.trim(), event_type: auditEventFilter.value === 'ALL' ? '' : auditEventFilter.value, actor_user_id: auditActorFilter.value === 'ALL' ? '' : auditActorFilter.value, date_from: auditDateFrom.value, date_to: auditDateTo.value, sort: auditSort.value, limit: 50, offset: (auditPage.value - 1) * 50 })
    if (token !== auditSequence || factory !== selectedFactoryId.value || viewer !== authStore.currentUser?.id) return
    auditPageRows.value = result.items; auditTotal.value = result.total; auditLabels.value = result.event_types; auditActors.value = result.actors
  } catch (cause) { if (token === auditSequence) auditError.value = getApiErrorMessage(cause) }
  finally { if (token === auditSequence) auditLoading.value = false }
}
watch([auditSearch, auditEventFilter, auditActorFilter, auditDateFrom, auditDateTo, auditSort], () => {
  auditSequence++; auditPage.value = 1; auditPageRows.value = []
  if (auditTimer) clearTimeout(auditTimer)
  if (activeTab.value === 'audit') auditTimer = setTimeout(() => void loadAuditPage(), 200)
})
onBeforeUnmount(() => { auditSequence++; if (auditTimer) clearTimeout(auditTimer) })
const autoFilledProductName = ref('')
const historyItemSuggestions = ref<CartonOrderHistorySuggestionResponse[]>([])
const historyItemSuggestionsLoading = ref(false)
const historyItemSuggestionsError = ref('')
const showHistoryItemSuggestions = ref(false)
const selectedHistoryItemSource = ref<Pick<CartonOrderHistorySuggestionResponse, 'item_no' | 'latest_order_no'> | null>(null)
let historyItemSearchTimer: ReturnType<typeof setTimeout> | null = null
let historyItemSearchGeneration = 0
let skipHistoryItemSearchFor = ''
const resolutionNotes = reactive<Record<string, string>>({})
const localOrders = reactive<CartonOrderRow[]>([])
type InventoryMovementViewRow = InventoryMovementRow & {
  isReversed?: boolean
  sourceType?: string
  money?: InventoryMoney
  rawMovementType?: CartonInventoryMovementResponse['movement_type']
  reversalOfMovementId?: string | null
}

const localMovements = reactive<InventoryMovementViewRow[]>(inventoryMovementDemo.map((row) => ({ ...row })))
interface InventoryBalanceRow {
  sourceRequests?: CartonSourceRequest[]
  businessKinds?: string[]
  money?: InventoryMoney & Partial<CartonInventoryBalanceResponse>
  locationId?: string
  warehouse?: string
  positionRevision?: number
  id: string
  customer: string
  poNumber: string
  itemNo: string
  packagingType: string
  paperQuality: string
  specification: string
  unit: string
  orderLineId: string | null
  latestMovementId: string
  latestDocumentNo: string
  inboundDate: string
  locationRevision: number
  balance: number
  location: string
  date: string
}

const localInventoryBalances = reactive<InventoryBalanceRow[]>([])
const inventoryReadPending = computed(() => backendLoading.value && !localInventoryBalances.length && !pageReadErrors.value['实时库存'])
const localClosings = reactive(cartonClosingDemo.map((row) => ({ ...row })))
const localWeeklyChecks = reactive<WeeklyCheckRow[]>(weeklyChecks.map((row) => ({ ...row })))
const localInspectionChecks = reactive<InspectionReminderRow[]>([])
const localExceptions = reactive<CartonExceptionRow[]>(cartonExceptions.map((row) => ({ ...row })))
const closingRecords = ref<CartonClosingResponse[]>([])
const exceptionRecords = ref<CartonExceptionResponse[]>([])
const exceptionByNumber = computed(() => new Map(exceptionRecords.value.map(record => [record.exception_no, record])))
const exceptionDeliverySource = shallowRef<CartonExceptionResponse | null>(null)
const exceptionOrderLookup = ref('')
let exceptionSourceOpener: HTMLElement | null = null
let exceptionSourceSequence = 0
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
const scheduleEvidenceLoading = ref(false)
const scheduleEvidenceError = ref(false)
let scheduleEvidenceGeneration = 0
let scheduleDetailGeneration = 0
const scheduleMatchingOrders = computed(() => ['weekly-check', 'dashboard', 'business-alerts'].includes(activeTab.value) ? scheduleOrderRecords.value : orderRecords.value)
const inventoryOrderLines = computed(() => {
  const result = new Map(orderRecords.value.flatMap(order => order.lines.map(line => [line.id, line] as const)))
  for (const order of orderRecords.value) for (const plan of order.split_records ?? []) {
    if (plan.status !== 'ACTIVE') continue
    for (const target of plan.targets) for (const line of target.lines) {
      const original = order.lines.find(paper => paper.id === line.order_line_id)
      if (!original) continue
      const stock = line.stock.reduce((sum, part) => sum + Number(part.quantity), 0)
      result.set(line.target_line_id, { ...original, id: line.target_line_id,
        required_quantity: String(stock + Number(line.pending_quantity)),
        received_quantity: String(stock + Number(line.received_quantity)), remaining_quantity: line.pending_remaining })
    }
  }
  return result
})

interface ReceiptReviewLine extends Omit<ReceiptLineSeed, 'unitPrice'> {
  unitPrice: number | ''
  manualSourceKey?: string
  specialRequestId?: string
  specialRevision?: number
  unorderedReceipt?: boolean
  dimensionUnit?: string
  zeroPriceKind?: 'FREE' | 'PENDING'
  materialCorrectionId?: string
  selectedForReceipt?: boolean
  deliveryUnitPrice?: number
  orderUnitPrice?: number
  replenishmentIssueId?: string
  replacementResponsibility?: string
  replacementDocumentNo?: string
  allocations?: LocationAllocation[]
  sourceType: 'FORMAL_ORDER' | 'AD_HOC'
  orderLineId: string
  customerCode: string
  contractNo: string
  itemNo: string
  packagingType: string
  paperQuality: string
  unit: string
  currency: string
  location: string
  sourceLabel: string
  remainingQuantity: number
}

const receiptLines = reactive<ReceiptReviewLine[]>(receiptSeed.map((line) => ({
  ...line,
  sourceType: 'FORMAL_ORDER',
  orderLineId: '',
  customerCode: '',
  contractNo: '',
  itemNo: '',
  packagingType: '',
  paperQuality: '',
  unit: '个',
  currency: 'CNY',
  location: '',
  sourceLabel: '只读演示',
  remainingQuantity: 0,
})))

type OrderFormMaterialLine = OrderDraftMaterial

const historyImportFile = ref<File | null>(null)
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
const orderForm = reactive<OrderDraftForm>({
  requesterName: '',
  workshopId: '',
  customerPo: '',
  quantityBasis: 'CALCULATED' as 'CALCULATED' | 'EXPLICIT',
  customerCode: '',
  supplierId: '',
  contractNo: '',
  itemNo: '',
  productName: '',
  orderQuantity: 0 as number | '',
  orderDate: businessTodayIso(),
  customerDueDate: '',
  dueDate: '2026-08-12',
  planDateManual: false,
  rush: false,
  rushReason: '',
  note: '',
  materials: [
    {
      id: 'FORM-MAT-1',
      packagingType: '',
      paperQuality: '',
      specification: '',
      unitsPerCarton: 120,
      unit: '个',
      dimensionUnit: 'cm',
      unitPrice: 0,
      currency: 'CNY',
      priceSource: 'manual',
      note: '',
    },
  ] as OrderFormMaterialLine[],
})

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
const orderImportKind = ref<'' | 'HISTORY' | 'DEMAND' | 'REGULAR'>('')
const newImportMode = ref<ImportMode>('SPECIAL')
function restoreOrderImportFocus(event: Event) {
  event.preventDefault()
  void nextTick(() => {
    if (!historyImportFile.value && !demandImportOpen.value) orderImportTrigger.value?.focus()
  })
}
watch([selectedFactoryId, () => authStore.currentUser?.id, () => authStore.authorizationVersion, () => route.query.tab], () => {
  newOrderEntryOpen.value = false; orderImportMenuOpen.value = false; orderImportKind.value = ''
})
function openOrderImport(kind: 'HISTORY' | 'DEMAND' | 'REGULAR') {
  if (!apiConnected.value) return
  orderImportMenuOpen.value = false
  if (kind !== 'HISTORY') newImportMode.value = kind === 'REGULAR' ? 'REGULAR' : 'SPECIAL'
  orderImportKind.value = kind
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
watch([selectedFactoryId, () => authStore.currentUser?.id, () => authStore.authorizationVersion], () => { unifiedEntries.value = []; pendingSpecialOrders.value = []; specialDetailId.value = ''; canCreateSpecial.value = false; clearUnifiedSelection(); unifiedBatchOpen.value = false }, { flush: 'sync' })
const editorKind = ref<'REGULAR' | 'SAMPLE' | 'WORKSHOP_MISC'>('REGULAR')
const specialEditor = computed(() => editorKind.value !== 'REGULAR')
const orderEditorKinds = computed(() => [
  ...(canIssuePurchaseOrders.value ? [{ value: 'REGULAR', label: '正单' }] : []),
  ...(canCreateSpecial.value ? [{ value: 'SAMPLE', label: '样板单' }, { value: 'WORKSHOP_MISC', label: '杂单' }] : []),
])
const orderEditorKindLocked = computed(() => Boolean(editingOrderNo.value || scheduleOrderSource.value || supplierOrderSource.value || savingOrder.value || pendingOrderSubmission.value))
const orderCreateLabel = computed(() => ({ REGULAR: '创建正单', SAMPLE: '创建样板单', WORKSHOP_MISC: '创建杂单' }[editorKind.value]))
function createUnifiedOrder() {
  const kind = newOrderKind.value
  if (kind === 'PURCHASE' ? !canIssuePurchaseOrders.value : !canCreateSpecial.value) return
  openOrderModal(kind === 'PURCHASE' ? 'REGULAR' : kind)
}
const specialKindLabels: Record<string, string> = { SAMPLE: '样板', WORKSHOP_MISC: '杂单', SUPPLIER_GIFT: '历史赠送' }
const specialStatusLabels: Record<string, string> = { SUBMITTED: '待确认锁定', SENT: '已确认锁定', QUOTED: '已确认锁定', READY: '已确认锁定', PARTIALLY_RECEIVED: '部分收料', COMPLETED: '已完成', CANCELLED: '已取消' }
function specialStatusLabel(row: SpecialRequest) {
  if (row.kind === 'SUPPLIER_GIFT' && ['SENT', 'QUOTED', 'READY'].includes(row.status)) return '历史赠送 · 待送货'
  return specialStatusLabels[row.status] || row.status
}
function specialQuantity(row: SpecialRequest, received = false) { return row.lines.reduce((total, line) => total + Number(received ? line.received_quantity || 0 : line.quantity), 0) }
function specialRemaining(row: SpecialRequest) { return Math.max(0, specialQuantity(row) - specialQuantity(row, true)) }
function specialProgress(row: SpecialRequest) { return specialQuantity(row) > 0 ? Math.min(100, specialQuantity(row, true) / specialQuantity(row) * 100) : 0 }
function specialDueReminder(row: SpecialRequest) {
  return orderDueReminder({ status: specialStatusLabels[row.status] || row.status, dueDate: row.required_date })
}
function previewSpecialDetails(row: SpecialRequest) {
  if (orderDetailPinned.value || specialDialogOpen.value || unifiedBatchOpen.value) return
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
const supplierChangeContext = computed(() => JSON.stringify([selectedFactoryId.value, specialViewerKey.value, customerViewScope.value, canReadRegularCarton.value]))
const supplierChangePendingHandler = computed(() => {
  const context = supplierChangeContext.value
  return (state: SupplierChangePendingState) => {
    if (context === supplierChangeContext.value) supplierChangeState.value = state
  }
})
watch(supplierChangeContext, () => {
  supplierChangeOpen.value = false; supplierChangeShowClosed.value = false; supplierNoticeFilter.value = undefined
  supplierChangeState.value = { loading: true, error: '', counts: { REGULAR: 0, SPECIAL: 0, REPLENISHMENT: 0, PRINT: 0 }, stats: { pending: 0, read: 0, cancellation: 0, disputed: 0, overdue: 0 } }
}, { flush: 'sync' })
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
watch(specialViewerKey, () => { clearUnifiedSelection(); unifiedEntries.value = []; pendingSpecialOrders.value = []; unifiedBatchOpen.value = false; unifiedBatchEntries.value = []; specialDetailId.value = '' }, { flush: 'sync' })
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
const canManageClosingPrices = computed(() =>
  authStore.can('carton_procurement:closing_manage', selectedFactoryId.value, 'carton')
  || authStore.can('carton_procurement:closing_manage', selectedFactoryId.value, 'pmc-warehouse'),
)
const currentOrderDraftContext = computed<OrderDraftContext | null>(() => {
  const user = authStore.currentUser
  return user?.id ? { userId: user.id, employmentEpoch: user.identity?.employment_epoch ?? 1, factoryId: selectedFactoryId.value, orderKind: editorKind.value } : null
})
let activeOrderDraftContext = currentOrderDraftContext.value
const { reference: moneyReference } = useMoneyPreference(currentOrderDraftContext)
let orderDraftSessionActive = false
let suspendOrderDraft = false
let blankOrderDraftFingerprint = ''
let orderFormContextGeneration = 0
const orderDraftStatus = ref('')
const orderDraftStorageError = ref('')
const orderDraftNotice = ref('')
const hasStoredOrderDraft = ref(false)
const orderDraftCustomerQuery = ref('')
const pendingOrderSubmission = ref<OrderSubmission | null>(null)
const pricingTarget = ref<Pick<CartonPricingIssue, 'movement_id' | 'document_no' | 'item_no' | 'packaging_type' | 'currency' | 'unit'> | null>(null)
const pricingAmount = ref('')
const pricingZeroConfirmed = ref(false)
const pricingReason = ref('')
const pricingFeedback = ref('')
const pricingBusy = ref(false)
const activeCustomers = computed(() => customerRecords.value.filter((customer) => customer.status === 'ACTIVE'))
const selectedOrderCustomer = computed(() =>
  activeCustomers.value.find((customer) => customer.customer_code === orderForm.customerCode) ?? null,
)
const editingOrderRecord = computed(() =>
  orderRecords.value.find((order) => order.order_no === editingOrderNo.value) ?? null,
)
const appendingOrderRecord = computed(() =>
  orderRecords.value.find((order) => order.order_no === appendOrderNo.value) ?? null,
)
const orderMasterRules = computed(() => masterDueRules(
  masterLoaded.value ? masterWorkspace.value.records : scheduleRuleRecords.value, orderForm.customerCode,
))
const orderLeadDays = computed(() => editingOrderRecord.value?.safety_lead_days ?? orderMasterRules.value.lead_days)
const appendLeadDays = computed(() => appendingOrderRecord.value?.safety_lead_days ?? DEFAULT_CARTON_SAFETY_LEAD_DAYS)
const orderDueDateManual = computed({ get: () => orderForm.planDateManual, set: value => { orderForm.planDateManual = value } })
const calculatedOrderDueDate = computed(() => {
  if (orderForm.quantityBasis === 'EXPLICIT' || orderDueDateManual.value) return orderForm.dueDate
  return orderForm.customerDueDate ? derivePlanDueDate(orderForm.orderDate, orderForm.customerDueDate, orderLeadDays.value) : orderForm.dueDate
})
watch([() => orderForm.orderDate, () => orderForm.customerDueDate, orderLeadDays], () => {
  if (orderDueDateManual.value || orderForm.quantityBasis === 'EXPLICIT') return
  orderForm.dueDate = orderForm.customerDueDate ? derivePlanDueDate(orderForm.orderDate, orderForm.customerDueDate, orderLeadDays.value) : ''
}, { immediate: true })
const rushDialogOrder = ref<CartonOrderResponse | null>(null)
const rushDialogReason = ref('')
const rushDialogBusy = ref(false)
function canManageRush(orderNo: string) {
  const status = rawOrderStatus(orderNo)
  return canIssuePurchaseOrders.value && Boolean(status) && !['COMPLETED', 'CANCELLED'].includes(status!)
}
function openRushDialog(orderNo: string) {
  const order = orderRecords.value.find(item => item.order_no === orderNo)
  if (!order || !canManageRush(orderNo)) return
  rushDialogOrder.value = order
  rushDialogReason.value = order.rush_reason || ''
}
async function saveRush() {
  const order = rushDialogOrder.value
  if (!order || rushDialogBusy.value || !canManageRush(order.order_no)) return
  rushDialogBusy.value = true
  try {
    const next = !order.rush
    await cartonProcurementApi.setOrderRush(selectedFactoryId.value, order.order_no, next, rushDialogReason.value.trim())
    rushDialogOrder.value = null
    await refreshAfterSavedAction(`订单 ${order.order_no} ${next ? '已发出催货提醒，供应商会在订单页优先看到' : '已取消催货标记'}。`, selectedFactoryId.value)
  } catch (error) {
    reportActionFailure(`催货标记保存失败：${getApiErrorMessage(error)}`)
  } finally {
    rushDialogBusy.value = false
  }
}
const orderSafetyLeadWarning = computed(() =>
  safetyLeadWarning(orderForm.orderDate, orderForm.customerDueDate, orderLeadDays.value),
)
const calculatedAppendOrderDueDate = computed(() =>
  appendOrderCustomerDueDate.value && appendingOrderRecord.value && appendingOrderRecord.value.quantity_basis !== 'EXPLICIT'
    ? derivePlanDueDate(appendingOrderRecord.value.order_date, appendOrderCustomerDueDate.value, appendLeadDays.value)
    : appendOrderDueDate.value,
)
const appendSafetyLeadWarning = computed(() =>
  appendingOrderRecord.value?.quantity_basis === 'EXPLICIT' ? '' : safetyLeadWarning(
    appendingOrderRecord.value?.order_date ?? '',
    appendOrderCustomerDueDate.value, appendLeadDays.value,
  ),
)
const appendOrderGuidance = computed(() => {
  if (appendingOrderRecord.value?.status === 'COMPLETED') {
    return '该订单已经全部到货；追加后会自动恢复为“部分到货”，新增差额可继续登记入库。'
  }
  if (appendingOrderRecord.value?.status === 'PARTIALLY_RECEIVED') {
    return '该订单已有入库记录；追加只增加需求量，不修改既有入库流水，追加后仍为“部分到货”。'
  }
  if (appendingOrderRecord.value?.quantity_basis === 'EXPLICIT') return '逐纸品填写追加后的总需求，产品数量保持原记录；采购单只生成本次增加的纸品差额。'
  return '系统会沿用原订单纸品规则重新计算需求量，并生成追加订单复核提醒和操作记录。'
})
const reducingOrderRecord = computed(() =>
  orderRecords.value.find((order) => order.order_no === reduceOrderNo.value) ?? null,
)
const purchaseOrderDialogRecord = computed(() =>
  orderRecords.value.find((order) => order.order_no === purchaseOrderDialogNo.value) ?? null,
)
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
const reduceOrderMaximumQuantity = computed(() => (
  reducingOrderRecord.value ? maximumReducibleProductQuantity(reducingOrderRecord.value) : 0
))
const reduceOrderRemainingQuantity = computed(() => Math.max(
  0,
  Number(reducingOrderRecord.value?.product_order_quantity ?? 0) - Number(reduceOrderQuantity.value || 0),
))
const editingOrderHasPostedReceipts = computed(() =>
  Boolean(editingOrderRecord.value?.lines.some((line) => Number(line.received_quantity) > 0)),
)
const editingOrderStructureLocked = computed(() =>
  ['PENDING_SUPPLIER', 'PARTIALLY_RECEIVED', 'COMPLETED'].includes(editingOrderRecord.value?.status ?? '') || editingOrderHasPostedReceipts.value,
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

const activeTab = computed<CartonTab>(() => {
  const routeTab = route.query.tab ?? (route.query.closing_view === 'payables' ? 'closing' : undefined)
  if (routeTab === 'carton-marks' && !canReadAnyMarks.value) return 'orders'
  if (specialOnlyAccess.value) return routeTab === 'carton-marks' ? 'carton-marks' : 'orders'
  return typeof routeTab === 'string' && validTabs.has(routeTab as CartonTab)
    ? routeTab as CartonTab
    : 'dashboard'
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


watch([selectedFactoryId, selectedWeeklyBatchId, specialViewerKey, customerViewScope, activeTab, weeklyCheckMode,
  canReadAnyMarks, canReadRegularCarton, apiConnected], () => { scheduleMarkPreview.value = null }, { flush: 'sync' })
watch([selectedFactoryId, selectedWeeklyBatchId, specialViewerKey, customerViewScope, activeTab, canIssuePurchaseOrders], () => {
  draftChoice.value = null; selectedScheduleRowIds.value = []; schedulePickerOpen.value = false; scheduleBatchPicker.value = null; scheduleBatchOpen.value = false; scheduleBatchSelection.value = []
  scheduleItemSearch.value = ''
  expectedScheduleDraft.value = undefined
}, { flush: 'sync' })
watch(weeklyCheckMode, () => { schedulePickerOpen.value = false; scheduleBatchPicker.value = null; draftChoice.value = null }, { flush: 'sync' })
function previewScheduleMarks(preview: ScheduleMarkPreview) {
  if (canReadRegularCarton.value && canReadAnyMarks.value && apiConnected.value) scheduleMarkPreview.value = preview
}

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
async function openInventoryPage(tab: CartonTab, stocktake = false, openingStock = false, documentId = '') {
  if (activeTab.value === tab && showStocktake.value === stocktake && showInventoryImport.value === openingStock && stocktakeSourceId.value === documentId) return
  if (!canLeaveCarton()) return
  const factory = selectedFactoryId.value, viewer = specialViewerKey.value
  // These workspaces share the inventory route. Replacing that same URL returns
  // a duplicated-navigation failure, even though switching the local page is valid.
  if (activeTab.value !== tab) {
    const failure = await setActiveTab(tab)
    if (failure || selectedFactoryId.value !== factory || specialViewerKey.value !== viewer || activeTab.value !== tab) return
  }
  stocktakeSourceId.value = documentId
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

const visibleOrders = computed(() => localOrders.filter((row) => {
  if (apiConnected.value && activeTab.value === 'orders' && !orderPageNumbers.value.includes(row.id)) return false
  const rawOrder = orderRecords.value.find((order) => order.order_no === row.id)
  const acceptance = rawOrder?.supplier_acceptance
  const statusMatches = orderStatusFilter.value === 'ALL'
    || orderStatusOptions.find(option => option.id === orderStatusFilter.value)?.statuses.includes(rawOrder?.status ?? '')
  const collaborationMatches = collaborationFilter.value === 'ALL'
    || (collaborationFilter.value === 'LATE_PROMISE'
      ? (acceptance?.delivery_differences ?? []).some(item => item.difference_days > 0)
      : collaborationFilter.value === 'AWAITING_ACCEPTANCE'
        ? acceptance?.status === 'PENDING' || acceptance?.status === 'PARTIAL'
        : acceptance?.status === collaborationFilter.value)
  const dueMatches = orderDueFilter.value === 'ALL'
    || orderDueReminder(row).level === orderDueFilter.value
  const orderDateMatches = (!orderDateRange.value.start || row.orderDate >= orderDateRange.value.start.toString())
    && (!orderDateRange.value.end || row.orderDate <= orderDateRange.value.end.toString())
  return statusMatches
    && collaborationMatches
    && dueMatches
    && orderDateMatches
    && matchesCustomer(row.customer)
    && includesSearch([
      row.id,
      row.customer,
      row.contractNo,
      customerPoForOrder(row.id),
      rawOrder?.product_name || '',
      ...(rawOrder ? projectSplitLedger(rawOrder).children.flatMap(child => [child.contractNo, child.customerPo]) : []),
      row.itemNo,
      row.status,
      ...row.materials.flatMap((material) => [
        material.packagingType,
        material.paperQuality,
        material.specification,
      ]),
    ])
}))
const selectedOrders = computed(() => orderRecords.value.filter((order) =>
  selectedOrderNos.value.includes(order.order_no),
))
const selectedSpecialOrders = computed(() => [...new Map([...selectedSpecialCache.value, ...unifiedEntries.value.flatMap(entry => entry.special ? [entry.special] : [])].map(row => [row.id, row])).values()].filter(row => selectedSpecialOrderIds.value.includes(row.id)))
const selectedUnifiedEntries = computed<UnifiedOrderEntry[]>(() => [
  ...selectedOrders.value.map(order => ({ kind: mainLedgerKind(order), order })),
  ...selectedSpecialOrders.value.map(special => ({ kind: special.kind, special })),
])
const unifiedSelectionCount = computed(() => selectedOrderNos.value.length + selectedSpecialOrderIds.value.length)
const selectionComplete = computed(() => selectedUnifiedEntries.value.length === unifiedSelectionCount.value)
const batchAppendSelection = computed(() => selectedUnifiedEntries.value.map(entry => ({ kind: entry.kind, id: entry.order?.order_no || entry.special!.id, expected_revision: entry.order?.revision ?? entry.special!.revision })))
const canBatchAppend = computed(() => apiConnected.value && canIssuePurchaseOrders.value && (pendingAppend.value || (selectionComplete.value && unifiedSelectionCount.value > 0 && unifiedSelectionCount.value <= 100
  && selectedUnifiedEntries.value.every(entry => entry.order ? canAppendOrder(entry.order.order_no) : entry.special?.kind !== 'SUPPLIER_GIFT' && entry.special?.permissions.can_append))))
const selectedUnifiedSummary = computed(() => selectedUnifiedEntries.value.map(entry => ({
  id: entry.order ? `${mainLedgerKind(entry.order)}:${entry.order.order_no}` : `SPECIAL:${entry.special!.id}`,
  label: entry.order ? `${entry.order.customer_name} · ${entry.order.contract_no} · ${entry.order.item_no}` : `${specialKindLabels[entry.kind]} · ${entry.special!.request_no} · ${entry.special!.customer_name || '未关联客户'}`,
})))
const visibleUnifiedIds = computed(() => displayedUnifiedEntries.value.map(entry => entry.order ? `PURCHASE:${entry.order.id}` : `SPECIAL:${entry.special!.id}`))
type LedgerEntry = { order?: CartonOrderRow; special?: SpecialRequest }
function toggleLedgerSelection(entry: LedgerEntry, checked: boolean) {
  const target = entry.order ? selectedOrderNos : selectedSpecialOrderIds, id = entry.order?.id || entry.special!.id
  target.value = checked ? [...new Set([...target.value, id])] : target.value.filter(value => value !== id)
}
const splitLedgerByOrder = computed(() => new Map(orderRecords.value.filter(order => order.split_records?.length)
  .map(order => [order.order_no, projectSplitLedger(order)])))
function ledgerSplitChildren(entry: LedgerEntry) {
  return entry.order ? splitLedgerByOrder.value.get(entry.order.id)?.children ?? [] : []
}
function ledgerDisplayRows(entry: LedgerEntry) {
  return [{ key: entry.order?.id || entry.special!.id, child: null as SplitLedgerChild | null },
    ...ledgerSplitChildren(entry).map(child => ({ key: child.key, child }))]
}
function splitLedgerNumbers(metrics: SplitLedgerMetrics) {
  const total = (field: 'quantity' | 'received' | 'remaining') => metrics.lines.reduce((sum, line) => sum + Number(line[field]), 0)
  const quantity = total('quantity'), received = total('received'), remaining = total('remaining')
  return { quantity, received, remaining, progress: quantity > 0 ? Math.min(100, Math.round(received / quantity * 100)) : 0,
    papers: metrics.lines.map(line => ({ label: line.packagingType, quantity: Number(line.quantity), unit: line.unit })) }
}
function splitChildRow(entry: LedgerEntry, child: SplitLedgerChild): LedgerOrderPresentation {
  const original = entry.order!
  const base = ledgerRow(entry)
  const metrics = splitLedgerNumbers(child)
  const preview = child.status === 'PENDING_WAREHOUSE'
  return { ...base, ...metrics, orderNo: child.contractNo, identity: child.contractNo, customerPo: child.customerPo,
    kind: '旧分配 · 待转单', splitHints: [`拆自 ${original.contractNo}`, `来源采购单 ${original.id} · 待转为独立订单`],
    quantityNote: preview ? '预计归属 · 尚未扣原单' : '本子单归属数量',
    productQuantity: child.productQuantity, progressLabel: preview ? '确认后生效' : '本子单到货',
    emptyProgressLabel: '无待到数量', progressPending: preview,
    status: preview ? '待仓库确认' : metrics.remaining <= 0 ? '已收齐' : metrics.received > 0 ? '部分收货' : '待收货',
    tone: preview ? 'bg-amber-50 text-amber-800 ring-amber-200' : 'bg-sky-50 text-sky-800 ring-sky-200',
    due: preview ? '确认后分配' : metrics.remaining <= 0 ? '本子单已收齐' : base.due,
    dueTone: preview || metrics.remaining <= 0 ? 'text-slate-500' : base.dueTone }
}
function orderSplitHints(orderNo: string): string[] {
  const order = orderRecords.value.find(candidate => candidate.order_no === orderNo)
  if (!order) return []
  const hints: string[] = []
  if (order.order_split?.source_order_no) hints.push(`拆自 ${order.order_split.source_contract_no} · ${order.order_split.source_order_no}`)
  if (order.order_split?.children.length) hints.push(`拆出 ${order.order_split.children.map(child => child.contract_no).join('、')}`)
  if (order.print_split) hints.push(order.print_split.role === 'CHILD' ? `拆自 ${order.print_split.source_contract_no}` : `拆单 → ${order.print_split.targets.join('、')}${order.print_split.status === 'ACTIVE' ? '（已生效）' : '（待供应商回应）'}`)
  const source = order.schedule_split_source
  if (source && source.current_contract_no === order.contract_no) hints.push(`拆自 ${source.source_contract_no}`)
  const plans = (order.split_records || []).filter(plan => plan.order_id === order.id && plan.factory_id === order.factory_id && plan.customer_code === order.customer_code && plan.item_no === order.item_no)
  for (const plan of plans.filter(plan => plan.status !== 'CANCELLED')) {
    hints.push(`拆至 ${plan.targets.map(target => target.contract_no).join('、')}${plan.status === 'PENDING_WAREHOUSE' ? '（待仓库确认）' : '（已生效）'}`)
  }
  if (plans.some(plan => plan.status === 'CANCELLED')) hints.push('有已取消拆单记录 · 详见明细')
  return hints
}
function ledgerRow(entry: LedgerEntry): LedgerOrderPresentation {
  const reminder = entry.special ? specialDueReminder(entry.special) : orderDueReminder(entry.order!)
  const dueTone = ['OVERDUE', 'TODAY'].includes(reminder.level) ? 'text-red-600' : reminder.level === 'DUE_SOON' ? 'text-amber-700' : 'text-slate-500'
  if (entry.special) {
    const row = entry.special
    return { orderNo: row.request_no, orderDate: row.created_at?.slice(0, 10) || '', kind: specialKindLabels[row.kind] || row.kind, customer: row.customer_name || '未关联客户', identity: row.request_no, item: row.lines.map(line => line.item_no).filter(Boolean).join('、') || '未填写', papers: row.lines.map(line => ({ label: line.packaging_type, quantity: Number(line.quantity), unit: line.unit })), quantity: specialQuantity(row), received: specialQuantity(row, true), remaining: specialRemaining(row), progress: specialProgress(row), dates: [{ label: '需', value: row.required_date }], status: specialStatusLabel(row), tone: toneClass(orderTone(['SENT', 'QUOTED', 'READY'].includes(row.status) ? 'PENDING_SUPPLIER' : row.status)), due: reminder.label, dueTone }
  }
  const row = entry.order!
  const base: LedgerOrderPresentation = { orderNo: row.id, orderDate: row.orderDate, kind: specialKindLabels[orderRecords.value.find(order => order.order_no === row.id)?.order_kind || ''] || '正单', customer: row.customer, identity: row.contractNo, splitHints: orderSplitHints(row.id), customerPo: customerPoForOrder(row.id), item: row.itemNo, papers: orderMaterialBreakdown(row).map(line => ({ label: line.packagingType, quantity: line.quantity, unit: line.unit })), quantity: orderPaperItemQuantity(row), received: orderPaperItemReceivedQuantity(row), remaining: orderPaperItemRemainingQuantity(row), progress: orderPaperItemProgress(row), dates: [{ label: '客', value: row.customerDueDate || '' }, { label: '计', value: row.dueDate }], status: row.status, tone: toneClass(row.tone), due: reminder.label, dueTone }
  const split = splitLedgerByOrder.value.get(row.id)
  if (!split?.valid || !split.children.length) return { ...base, quantityNote: split?.errors[0] }
  const active = split.children.some(child => child.status === 'ACTIVE')
  const metrics = splitLedgerNumbers(split.parent)
  const original = splitLedgerNumbers(split.original)
  return { ...base, ...metrics, productQuantity: split.parent.productQuantity,
    quantityNote: active ? `原采购 ${formatNumber(original.quantity)} 件 · 已拆 ${formatNumber(original.quantity - metrics.quantity)} 件` : '有拆分待仓库确认 · 原数量未扣减',
    progressLabel: '本合同到货', emptyProgressLabel: '已全部拆出',
    due: active && metrics.remaining === 0 ? (metrics.quantity === 0 ? '已全部拆出' : '本合同已收齐') : base.due,
    dueTone: active && metrics.remaining === 0 ? 'text-slate-500' : base.dueTone }
}
const allVisibleOrdersSelected = computed(() => !!visibleUnifiedIds.value.length && displayedUnifiedEntries.value.every(entry => entry.order ? selectedOrderNos.value.includes(entry.order.id) : selectedSpecialOrderIds.value.includes(entry.special!.id)))
const selectedSubmittableOrderCount = computed(() => selectedUnifiedEntries.value.filter(entry => entry.order ? entry.order.status === 'CONFIRMED' : entry.special?.permissions.can_confirm).length)
const selectedOrdersCanCancel = computed(() => selectionComplete.value && unifiedSelectionCount.value > 0 && unifiedSelectionCount.value <= 100
  && selectedUnifiedEntries.value.every(entry => entry.order ? canCancelUnreceivedOrder(entry.order.order_no) : entry.special?.permissions.can_cancel && !entry.special.shipments.length))
const selectedOrdersCanDelete = computed(() => apiConnected.value && canDeleteOrders.value && selectionComplete.value && unifiedSelectionCount.value > 0 && unifiedSelectionCount.value <= 100
  && selectedUnifiedEntries.value.every(entry => entry.order ? responsibleForCustomer(entry.order.customer_code) && entry.order.can_delete === true : entry.special?.permissions.can_delete))
function openBulkDeleteOrders() {
  if (!selectedOrdersCanDelete.value) return
  if (selectedSpecialOrderIds.value.length) { openUnifiedBatch('DELETE', selectedUnifiedEntries.value); return }
  deleteOrderTarget.value = null; deleteOrderTargets.value = [...selectedOrders.value]; deleteOrderReason.value = '订单录入有误'
}
const canUndoScheduleImport = computed(() => authStore.can('carton_procurement:import', selectedFactoryId.value, 'pmc-warehouse')
  || authStore.can('carton_procurement:import', selectedFactoryId.value, 'carton'))

const scheduleCustomers = computed(() => customerRecords.value.filter(customer => customer.factory_id === selectedFactoryId.value)
  .map(customer => ({ code: customer.customer_code, label: customer.customer_name + (customer.status === 'INACTIVE' ? '（已停用）' : '') }))
  .sort((a, b) => a.label.localeCompare(b.label, 'zh-CN')))
const scheduleCustomerOptions = computed(() => [{ code: '全部客户', label: '全部客户' }, ...scheduleCustomers.value,
  { code: '__UNBOUND__', label: '未绑定客户' }])
const historyCustomerOptions = computed(() => {
  const current = new Set(scheduleCustomers.value.map(customer => customer.code))
  const archived = importedCustomerOptions.value.filter(customer => !current.has(customer.code))
    .map(customer => ({ ...customer, label: customer.label + '（历史客户）' }))
  return [...scheduleCustomerOptions.value.slice(0, -1), ...archived, { code: '__UNBOUND__', label: '未绑定客户' }]
})
const weeklyImportCustomers = computed(() => activeCustomers.value.filter(customer => customer.factory_id === selectedFactoryId.value))
const weeklyImportCustomer = computed(() => weeklyImportCustomers.value.find(customer => customer.customer_code === weeklyImportCustomerCode.value))
function scheduleOrderTypeGroup(type: string | undefined) {
  const value = type?.trim() || ''
  return ['加单', '改单'].includes(value) ? '正单' : value
}
const scheduleOrderTypeOptions = computed(() => {
  const preferredTypes = ['正单', '备料单', '样板单', '正式PO']
  const types = [...new Set([...preferredTypes, ...localWeeklyChecks.map(row => scheduleOrderTypeGroup(row.orderType))])]
  const rank = (type: string) => {
    const index = preferredTypes.indexOf(type)
    return index < 0 ? preferredTypes.length : index
  }
  types.sort((a, b) => rank(a) - rank(b) || a.localeCompare(b, 'zh-CN'))
  return [{ id: 'ALL', label: '全部类型' }, ...types.map(type => ({ id: type, label: type || '未记录类型' }))]
})
const scheduleDateRangeInvalid = computed(() => Boolean(scheduleDateFrom.value && scheduleDateTo.value && scheduleDateFrom.value > scheduleDateTo.value))
const scheduleWorkProjections = computed(() => {
  const result = new Map<string, { category: ScheduleOrderCategory; assessment: ReturnType<typeof calculateScheduleAssessment>; work: ScheduleWorkItem }>()
  for (const row of localWeeklyChecks) {
    const source = scheduleSourceRow(row), assessment = calculateScheduleAssessment(row), category = scheduleOrderCategory(row)
    const splits = source ? scheduleSplitsForSource(source) : []
    result.set(row.id, { category, assessment, work: scheduleWorkItem(row, { category, source,
      result: splits.length > 1 ? '待人工选择' : assessment.result, reminder: assessment.reminder,
      pendingSplit: splits.some(match => match.plan.status === 'PENDING_WAREHOUSE') }) })
  }
  return result
})
const filteredWeeklyChecks = computed(() => localWeeklyChecks.filter((row) =>
  (scheduleCustomer.value === '全部客户' || (row.customerCode || '__UNBOUND__') === scheduleCustomer.value)
  && (scheduleSectionFilter.value === 'ALL' || row.scheduleSection === scheduleSectionFilter.value)
  && (scheduleOrderTypeFilter.value === 'ALL' || scheduleOrderTypeGroup(row.orderType) === scheduleOrderTypeFilter.value)
  && (scheduleOrderFilter.value === 'ALL' || scheduleWorkProjections.value.get(row.id)?.category === scheduleOrderFilter.value)
  && scheduleChangeMatches(row)
  && !scheduleDateRangeInvalid.value
  && ((!scheduleDateFrom.value && !scheduleDateTo.value) || Boolean(scheduleFilterDate(row)
    && (!scheduleDateFrom.value || scheduleFilterDate(row) >= scheduleDateFrom.value)
    && (!scheduleDateTo.value || scheduleFilterDate(row) <= scheduleDateTo.value)))
  && includesSearch([
    row.reference,
    row.poNumbers,
    row.sourceReference ?? '',
    row.sourceItemNo ?? '',
    row.splitSource ?? '',
    row.customer,
    row.itemNo,
    row.productName,
    scheduleAssessment(row).result,
    scheduleAssessment(row).displayResult,
    row.procurementState ?? '',
    row.businessCustomer ?? '',
  ]),
))
const scheduleWorkCounts = computed(() => {
  const counts: Record<ScheduleWorkView, number> = { ATTENTION: 0, FUTURE: 0, ORDERED: 0, ALL: filteredWeeklyChecks.value.length }
  for (const row of filteredWeeklyChecks.value) {
    const item = scheduleWorkProjections.value.get(row.id)!.work
    if (item.attention) counts.ATTENTION++
    if (item.future) counts.FUTURE++
    if (item.ordered || item.historical) counts.ORDERED++
  }
  return counts
})
const visibleWeeklyChecks = computed(() => filteredWeeklyChecks.value.filter(row =>
  scheduleWorkViewMatches(scheduleWorkProjections.value.get(row.id)!.work, scheduleWorkView.value),
).sort((left, right) => {
  if (scheduleSort.value === 'WORK_PRIORITY' && scheduleWorkView.value === 'ORDERED') {
    const due = (row: WeeklyCheckRow) => [...scheduleDates(row.customerDueDate),
      ...scheduleDates(scheduleSourceRow(row)?.customer_due_date), ...scheduleDates(scheduleSourceRow(row)?.source_customer_due_date)].sort()[0]
    const a = due(left), b = due(right)
    return a && b ? a.localeCompare(b) : a ? -1 : b ? 1 : 0
  }
  if (scheduleSort.value === 'WORK_PRIORITY') return compareScheduleWorkPriority(scheduleWorkProjections.value.get(left.id)!.work, scheduleWorkProjections.value.get(right.id)!.work)
  if (scheduleSort.value === 'SOURCE') return 0
  const a = scheduleFilterDate(left), b = scheduleFilterDate(right)
  return !a ? (!b ? 0 : 1) : !b ? -1 : a.localeCompare(b) * (scheduleSort.value === 'DATE_DESC' ? -1 : 1)
}))
const selectedScheduleRows = computed(() => localWeeklyChecks.filter(row => selectedScheduleRowIds.value.includes(row.id)))
const huakangSchedule = computed(() => selectedFactoryId.value === 'huakang-a')
type ScheduleItemGroup = { key: string; item: string; customer: string; code: string; rows: WeeklyCheckRow[]; blocked: Map<string, number> }
const batchCandidates = computed(() => {
  const groups = new Map<string, ScheduleItemGroup>()
  const byRow = new Map<string, ScheduleItemGroup>()
  const seen = new Set<string>()
  if (canIssuePurchaseOrders.value && activeWeeklyBatch.value?.id === selectedWeeklyBatchId.value) {
    for (const row of localWeeklyChecks) {
      const source = scheduleBatchSource(row)
      if (!source?.customer_code || !responsibleForCustomer(source.customer_code)) continue
      const key = scheduleBatchGroupKey(source)
      const identity = JSON.stringify([selectedWeeklyBatchId.value, source.source_sheet, source.source_row])
      if (!key || seen.has(identity)) continue
      seen.add(identity)
      const group: ScheduleItemGroup = groups.get(key) ?? { key, item: source.item_no!, customer: source.customer_name || row.customer, code: source.customer_code, rows: [], blocked: new Map<string, number>() }
      const reason = scheduleBatchBlockedReason(row)
      if (reason) group.blocked.set(reason, (group.blocked.get(reason) ?? 0) + 1)
      else {
        group.rows.push(row)
        byRow.set(row.id, group)
      }
      groups.set(key, group)
    }
  }
  return { groups, byRow }
})
const matchingScheduleItemGroups = computed(() => [...batchCandidates.value.groups.values()].filter(group =>
  group.rows.length && matchesScheduleBatchSearch(scheduleItemSearch.value, group.item, group.customer, group.code)))
const visibleScheduleIds = computed(() => new Set(visibleWeeklyChecks.value.map(row => row.id)))
const selectedBatchRows = computed(() => selectedScheduleRows.value.filter(row => batchCandidates.value.byRow.has(row.id)))
const selectedMarkRows = computed(() => selectedScheduleRows.value.filter(canBulkMarkScheduleRow))
const selectedReviewRows = computed(() => huakangSchedule.value ? selectedScheduleRows.value.filter(canReviewScheduleRow) : [])
const batchSelectionRows = computed(() => huakangSchedule.value ? selectedBatchRows.value : selectedScheduleRows.value)
const selectedBatchGroup = computed(() => {
  const rows = batchSelectionRows.value
  const group = batchCandidates.value.byRow.get(rows[0]?.id || '')
  return group && rows.every(row => batchCandidates.value.byRow.get(row.id) === group) ? group : undefined
})
const invalidScheduleBatchSelection = computed(() => batchSelectionRows.value.length > 0
  && (!selectedBatchGroup.value || batchSelectionRows.value.length > SCHEDULE_BATCH_LIMIT))
const scheduleBatchBusy = computed(() => !apiConnected.value || backendLoading.value || Boolean(scheduleMarkBusy.value)
  || importDetailLoading.value || scheduleEvidenceLoading.value)
const scheduleBatchStartDisabled = computed(() => !canIssuePurchaseOrders.value || scheduleBatchBusy.value || scheduleNeedsVerification.value
  || !!importDetailError.value || scheduleEvidenceError.value
  || Boolean(pageReadErrors.value['排期关联订单与处理标记']))
const scheduleBatchDisabled = computed(() => scheduleNeedsVerification.value ? scheduleBatchBusy.value
  : scheduleBatchStartDisabled.value || invalidScheduleBatchSelection.value)
const remainingGroupRows = computed(() => {
  const selected = new Set(selectedScheduleRowIds.value)
  return selectedBatchGroup.value?.rows.filter(row => !selected.has(row.id)) ?? []
})
const batchSelectionHint = computed(() => {
  const reasons = new Map<string, { reference: string; count: number }>()
  const groups = new Set<string>()
  for (const row of batchSelectionRows.value) {
    const group = batchCandidates.value.byRow.get(row.id)
    if (group) groups.add(group.key)
    else {
      const reason = scheduleBatchBlockedReason(row) || '当前来源不可办理'
      const entry = reasons.get(reason) ?? { reference: row.reference, count: 0 }
      entry.count++
      reasons.set(reason, entry)
    }
  }
  const messages = [...reasons].map(([reason, entry]) => `${entry.reference} 等 ${entry.count} 条：${reason}`)
  if (groups.size > 1) messages.push('已选排期跨客户或跨货号')
  return messages.length ? messages.join('；') + '。请按组选择后下单。' : ''
})
function groupWithinFilters(group: ScheduleItemGroup) {
  return group.rows.filter(row => visibleScheduleIds.value.has(row.id))
}
const schedulePickerGroup = computed(() => scheduleBatchPicker.value ? batchCandidates.value.groups.get(scheduleBatchPicker.value.groupKey) : undefined)
const schedulePickerRows = computed<ScheduleBatchPickerRow[]>(() => (schedulePickerGroup.value?.rows ?? []).map(row => {
  const source = scheduleBatchSource(row)
  return {
    id: row.id, contract: source?.contract_no || row.reference, customerPo: source?.customer_po || row.poNumbers,
    businessSo: row.sourceReference || '', orderType: row.orderType || '', quantity: row.quantity, packing: row.cartonRule,
    inspection: row.inspectionWindow, shipping: source?.customer_due_date || '', insideFilters: visibleScheduleIds.value.has(row.id),
  }
}))
const schedulePickerReplacesSelection = computed(() => !huakangSchedule.value && selectedScheduleRows.value.some(row =>
  !schedulePickerGroup.value || batchCandidates.value.byRow.get(row.id) !== schedulePickerGroup.value))

function showScheduleGroups(event?: Event) {
  if (scheduleBatchStartDisabled.value) return
  scheduleItemSearch.value = ''
  scheduleBatchOpener = event?.currentTarget instanceof HTMLElement ? event.currentTarget : scheduleBatchButton.value
  schedulePickerOpen.value = true
}
function openScheduleBatchPicker(group: ScheduleItemGroup, anchorId = '') {
  if (scheduleBatchStartDisabled.value || !group.rows.length || batchCandidates.value.groups.get(group.key) !== group) return
  schedulePickerOpen.value = false
  schedulePickerNextError.value = ''
  scheduleBatchPicker.value = { groupKey: group.key, customer: group.customer, item: group.item, anchorId }
}
function backToScheduleGroups() {
  schedulePickerOpen.value = true
  scheduleBatchPicker.value = null
}
function refreshBatchSelection(groupKey: string, ids: string[]): ScheduleBatchPreview[] | undefined {
  if (scheduleBatchStartDisabled.value || !ids.length || ids.length > SCHEDULE_BATCH_LIMIT) return
  const idSet = new Set(ids)
  const rows = batchCandidates.value.groups.get(groupKey)?.rows.filter(row => idSet.has(row.id))
  if (rows?.length !== ids.length) return
  return rows.map(row => ({ batchId: selectedWeeklyBatchId.value, source: scheduleBatchSource(row)! }))
}
function editPickedScheduleBatch(ids: string[], preview: ScheduleBatchPreview[], rawDraft: string | null) {
  selectedScheduleRowIds.value = huakangSchedule.value ? [...new Set([...selectedScheduleRowIds.value, ...ids])] : ids
  scheduleBatchSelection.value = preview
  expectedScheduleDraft.value = rawDraft
  scheduleBatchOpen.value = true
}
function startPickedScheduleBatch(groupKey: string, ids: string[]) {
  const preview = refreshBatchSelection(groupKey, ids)
  if (!preview) return
  const factory = selectedFactoryId.value, identity = batchIdentityKey.value
  let raw: string | null
  try {
    raw = window.localStorage.getItem(scheduleBatchDraftKey(identity, factory))
  } catch {
    const message = '未能读取本机草稿，请检查浏览器存储后再试。'
    if (scheduleBatchPicker.value) schedulePickerNextError.value = message
    else reportActionFailure(message)
    return
  }
  const saved = readScheduleBatchDraft({ getItem: () => raw }, identity, factory)
  if (saved?.attempt) {
    scheduleBatchDraftVersion.value++
    return
  }
  const priorRows = new Set(saved?.preview.map(scheduleSourceKey))
  if (priorRows.size && (preview.length !== priorRows.size || preview.some(row => !priorRows.has(scheduleSourceKey(row))))) {
    draftChoiceError.value = ''
    draftChoice.value = { groupKey, ids, raw }
  } else {
    editPickedScheduleBatch(ids, preview, raw)
  }
  scheduleBatchPicker.value = null
}
function resolveDraftChoice(replace: boolean) {
  const choice = draftChoice.value
  if (!choice) return
  if (scheduleBatchStartDisabled.value) {
    draftChoiceError.value = '当前不能继续，请先恢复连接、等待读取或核对原提交结果。'
    return
  }
  const preview = replace ? refreshBatchSelection(choice.groupKey, choice.ids) : undefined
  if (replace && !preview) {
    draftChoiceError.value = '所选排期有变化，请关闭后重新选择。'
    return
  }
  try {
    const key = scheduleBatchDraftKey(batchIdentityKey.value, selectedFactoryId.value)
    if (choice.raw === null || window.localStorage.getItem(key) !== choice.raw) {
      draftChoiceError.value = '草稿已在其他页面更新，请关闭后重新选择或核对原提交结果。'
      return
    }
    if (replace) clearScheduleBatchDraft(window.localStorage, batchIdentityKey.value, selectedFactoryId.value)
  } catch {
    draftChoiceError.value = '未能读取或更新本机草稿，请检查浏览器存储后再试。'
    return
  }
  if (preview) editPickedScheduleBatch(choice.ids, preview, null)
  else resumeScheduleBatch(undefined, choice.raw)
  draftChoice.value = null
}
function openRowBatch(row: WeeklyCheckRow, event: Event) {
  const group = batchCandidates.value.byRow.get(row.id)
  if (!group || scheduleBatchStartDisabled.value) return
  scheduleBatchOpener = event.currentTarget as HTMLElement
  openScheduleBatchPicker(group, row.id)
}
function includeRemainingRows() {
  if (!selectedBatchGroup.value) return
  const remaining = remainingGroupRows.value.slice(0, Math.max(0, SCHEDULE_BATCH_LIMIT - batchSelectionRows.value.length))
  selectedScheduleRowIds.value = [...selectedScheduleRowIds.value, ...remaining.map(row => row.id)]
}
function removeScheduleBatchSource(entry: ScheduleBatchPreview) {
  if (entry.batchId !== selectedWeeklyBatchId.value) return
  const row = localWeeklyChecks.find(row => row.sourceSheet === entry.source.source_sheet && row.sourceRow === entry.source.source_row)
  if (row) selectedScheduleRowIds.value = selectedScheduleRowIds.value.filter(id => id !== row.id)
}
const schedulePage = ref(1)
const schedulePageSize = 50
const schedulePageCount = computed(() => Math.max(1, Math.ceil(visibleWeeklyChecks.value.length / schedulePageSize)))
const pagedWeeklyChecks = computed(() => visibleWeeklyChecks.value.slice((schedulePage.value - 1) * schedulePageSize, schedulePage.value * schedulePageSize))
const scheduleMarkPageMounted = ref(false)
onMounted(() => { scheduleMarkPageMounted.value = true })
const scheduleMarkViewer = computed(() => canReadRegularCarton.value && canReadAnyMarks.value && apiConnected.value
  ? JSON.stringify([specialViewerKey.value, customerViewScope.value]) : '')
const scheduleMarks = useScheduleMarks(() => {
  const batch = selectedWeeklyBatchId.value
  const enabled = !!scheduleMarkViewer.value && scheduleMarkPageMounted.value && activeTab.value === 'weekly-check'
    && weeklyCheckMode.value === 'ORDER_GAP' && legacyWeeklyBatch.value
  return { factory: selectedFactoryId.value, viewer: scheduleMarkViewer.value, enabled,
    points: enabled ? pagedWeeklyChecks.value.flatMap(row => row.sourceRow && row.sourceSheet
      ? [{ batch_id: batch, source_sheet: row.sourceSheet, source_row: row.sourceRow }] : []) : [] }
})
const historyMarks = computed(() => scheduleMarks.batches.get(selectedWeeklyBatchId.value))
const selectableVisibleScheduleRows = computed(() => pagedWeeklyChecks.value.filter(canSelectScheduleRow))
const allVisibleScheduleRowsSelected = computed(() => selectableVisibleScheduleRows.value.length > 0
  && selectableVisibleScheduleRows.value.every(row => selectedScheduleRowIds.value.includes(row.id)))
const hiddenScheduleSelectionCount = computed(() => selectedScheduleRows.value.filter(row => !pagedWeeklyChecks.value.includes(row)).length)
const activeScheduleSourceRows = computed(() => {
  // History is paginated metadata; the selected detail owns the actionable rows.
  const batch = activeWeeklyBatch.value?.id === selectedWeeklyBatchId.value
    ? activeWeeklyBatch.value
    : weeklyImportHistory.value.find(item => item.id === selectedWeeklyBatchId.value)
  const rows = batch?.status !== 'REJECTED' ? batch?.parse_summary.rows ?? [] : []
  return new Map(rows.map((source, index) => [`WK-${source.source_sheet ?? 'S'}-${source.source_row ?? index + 1}`, source]))
})
const scheduleOrderIndex = computed(() => {
  const index = new Map<string, CartonScheduleOrder[]>()
  for (const order of scheduleMatchingOrders.value) {
    if (order.factory_id !== selectedFactoryId.value || order.status === 'CANCELLED') continue
    const key = JSON.stringify([order.customer_code, scheduleIdentifier(order.contract_no), scheduleIdentifier(order.item_no)])
    index.set(key, [...(index.get(key) ?? []), order])
  }
  return index
})
const scheduleOrdersById = computed(() => new Map(scheduleMatchingOrders.value.map(order => [order.id, order])))
const scheduleQuantityIndex = computed(() => {
  const index = new Map<string, CartonScheduleOrder[]>()
  for (const order of scheduleMatchingOrders.value as CartonScheduleOrder[]) {
    for (const proof of order.schedule_quantity_matches ?? []) {
      const orders = index.get(proof.schedule_identity) ?? []
      if (!orders.some(candidate => candidate.id === order.id)) orders.push(order)
      index.set(proof.schedule_identity, orders)
    }
  }
  return index
})
const scheduleSplitIndex = computed(() => {
  const pairs = scheduleMatchingOrders.value.filter(order => order.factory_id === selectedFactoryId.value)
    .flatMap(order => (order.split_records ?? []).filter(plan => plan.status !== 'CANCELLED')
      .flatMap(plan => plan.targets.map(target => ({ order, plan, target }))))
  const index = new Map<string, typeof pairs>()
  for (const pair of pairs) {
    const key = JSON.stringify([pair.order.customer_code, scheduleIdentifier(pair.plan.item_no), scheduleIdentifier(pair.target.contract_no)])
    const matches = index.get(key) ?? []
    matches.push(pair); index.set(key, matches)
  }
  return index
})

const latestScheduleRowsByIdentity = computed(() => {
  const rows = new Map<string, CartonImportPreviewRow>()
  for (const batch of weeklyImportHistory.value) {
    if (batch.status === 'REJECTED') continue
    for (const row of batch.parse_summary.rows ?? []) {
      if (row.schedule_identity && !rows.has(row.schedule_identity)) rows.set(row.schedule_identity, row)
    }
  }
  return rows
})

const scheduleDueRulesByCustomer = computed(() => {
  const codes = new Set(['', ...customerRecords.value.map(customer => customer.customer_code),
    ...[...activeScheduleSourceRows.value.values()].map(row => row.schedule_customer_code || '')])
  return new Map([...codes].map(code => [code, masterDueRules(scheduleRuleRecords.value, code)]))
})

function currentScheduleReminder(source: CartonImportPreviewRow) {
  const customerCode = source.schedule_customer_code || scheduleCustomerForSource(source)?.customer_code
  const rules = scheduleDueRulesByCustomer.value.get(customerCode || '') ?? masterDueRules(scheduleRuleRecords.value, customerCode || '')
  const orders = scheduleOrdersForSource(source)
  const review = !orders.length && scheduleQuantityReview(source).length > 0
  const current = source.match_basis === scheduleQuantityMatchBasis
    ? { ...source, match_status: orders.length ? 'MATCHED' as const : 'MISSING_ORDER' as const } : source
  const reminder = scheduleOrderReminder(review ? { ...current, match_status: 'AMBIGUOUS' } : current, {
    today: scheduleToday.value, leadDays: rules.lead_days,
    productionDays: scheduleRulesLoaded.value ? rules.production_days : null,
    marked: scheduleSourceIsMarked(source), orderStatus: orders[0]?.status ?? (scheduleMarkRecords.value[source.schedule_identity || '']?.decision?.order_id ? 'PENDING_SUPPLIER' : undefined),
    orderCount: orders.length || Number(!!scheduleMarkRecords.value[source.schedule_identity || '']?.decision?.order_id),
    markChanges: scheduleMarkChanges(source, scheduleMarkState(source, scheduleMarkRecords.value)),
    identityReview: Boolean(source.schedule_customer_code && !customerCode) || scheduleEvidenceLoading.value || scheduleEvidenceError.value,
  })
  return review && reminder ? { ...reminder, quantityMatchReview: true, label: '数量及装箱匹配待核对',
    detail: '合同、货号、产品数量及装箱存在多个候选或来源待核实；请核对原订单，勿重复下单。' } : reminder
}

function calculateScheduleAssessment(row: WeeklyCheckRow) {
  const source = scheduleSourceRow(row)
  const reminder = source ? currentScheduleReminder(source) : null
  // Quantity/date matching evidence is independent of the current ordering deadline.
  const quantityReview = source && scheduleQuantityReview(source).length > 0 && !scheduleOrdersForSource(source).length
  const staleAmbiguity = source?.match_basis === scheduleQuantityMatchBasis && source.match_status === 'AMBIGUOUS'
  const preserveMatch = !['ORDERED', 'CHANGE_REVIEW'].includes(reminder?.state || '') && !quantityReview && !staleAmbiguity && source && !source.schedule_identity_duplicate && (['QUANTITY_MISMATCH', 'DATE_MISMATCH', 'AMBIGUOUS'].includes(source.match_status || '')
    || (source.match_status === 'REVIEW_REQUIRED' && reminder?.state === 'ORDERED'))
  const result = preserveMatch || !reminder ? row.result : reminder.label
  return { result, displayResult: compactScheduleResult(result, reminder),
    reminderTitle: reminder ? `${reminder.label}。${reminder.detail}` : undefined,
    tone: preserveMatch || !reminder ? row.tone : reminder.tone, reminder,
    suggestion: reminder && !preserveMatch ? reminder.detail : row.suggestion }
}

function scheduleAssessment(row: WeeklyCheckRow) {
  return scheduleWorkProjections.value.get(row.id)?.assessment ?? calculateScheduleAssessment(row)
}

function scheduleNeedsAttention(row: WeeklyCheckRow) {
  return scheduleWorkProjections.value.get(row.id)?.work.attention ?? false
}

function businessIdentity(value: string | undefined) {
  return (value ?? '').trim().toLowerCase().replace(/[\s\-_/\\.]/g, '')
}

const dashboardData = shallowRef<CartonDashboardWorkspace | null>(null)
const usesDashboardWorkspace = computed(() => ['dashboard', 'business-alerts'].includes(activeTab.value))
const dashboardPage = ref(1)
const dashboardActionBusy = ref(false)
const dashboardPageCount = computed(() => Math.max(1, Math.ceil((dashboardData.value?.total ?? 0) / 8)))
const dashboardActive = computed(() => usesDashboardWorkspace.value && dashboardData.value?.factory_id === selectedFactoryId.value)
const dashboardReadStatus = computed(() => pageReadErrors.value[activeTab.value === 'dashboard' ? '工作看板' : '业务提醒'] ? '暂不可用' : '读取中')
const dashboardFilters = computed(() => {
  const isDashboard = activeTab.value === 'dashboard'
  return {
    customer: selectedCustomer.value === '全部客户' ? '' : selectedCustomer.value,
    responsibility_scope: customerViewScope.value,
    search: globalSearch.value.trim(),
    status: isDashboard || businessAlertStatusFilter.value !== 'ALL' ? 'OPEN' : 'ALL',
    kind: isDashboard ? 'ALL' : businessAlertKindFilter.value,
    offset: isDashboard ? 0 : (dashboardPage.value - 1) * 8,
    limit: 8,
  }
})
function dashboardReadKey(factoryId: string) {
  return JSON.stringify([factoryId, activeTab.value, specialViewerKey.value, scheduleToday.value, dashboardFilters.value])
}
function cancelDashboardRead() {
  dashboardRead?.controller.abort()
  dashboardRead = undefined
}
const dashboardAlertTotal = computed(() => dashboardActive.value ? dashboardData.value!.total : visibleBusinessOrderAlerts.value.length)
const businessAlertCategories = [
  { kind: 'ACTIONABLE' as const, key: 'total' as const, label: '当前待处理' },
  { kind: 'TIMING' as const, key: 'missing' as const, label: '下单时限待处理' },
  { kind: 'QUANTITY_INCREASE' as const, key: 'increase' as const, label: '需追加' },
  { kind: 'REDUCTION' as const, key: 'decrease' as const, label: '需减单 / 退单变化' },
]
let dashboardActionGeneration = 0

const businessOrderAlerts = computed(() => usesDashboardWorkspace.value ? (dashboardData.value?.factory_id === selectedFactoryId.value ? dashboardData.value.items : []) : buildBusinessOrderAlerts({ factoryId: selectedFactoryId.value,
  batches: weeklyImportHistory.value, exceptions: exceptionRecords.value,
  reminder: currentScheduleReminder, ordersForSource: scheduleOrdersForSource }))

const visibleBusinessOrderAlerts = computed(() => dashboardActive.value ? dashboardData.value!.items : businessOrderAlerts.value.filter((alert) => {
  const statusMatches = businessAlertStatusFilter.value === 'ALL'
    || ['OPEN', 'IN_PROGRESS'].includes(alert.status)
  const kindMatches = businessAlertKindFilter.value === 'ALL'
    || alert.kind === businessAlertKindFilter.value
  return statusMatches
    && kindMatches
    && matchesCustomer(alert.customerName)
    && includesSearch([
      alert.alertNo,
      alert.customerName,
      alert.contractNo,
      alert.itemNo,
      alert.productName,
      alert.orderNo,
      alert.sourceFilename,
      alert.sourceOperatorName,
    ])
}))

const businessAlertSummary = computed(() => {
  if (dashboardActive.value) return dashboardData.value!.summary
  const actionable = visibleBusinessOrderAlerts.value.filter((alert) => ['OPEN', 'IN_PROGRESS'].includes(alert.status)
    && (!alert.reminder || alert.reminder.attention))
  return {
    total: actionable.length,
    missing: actionable.filter(alert => alert.reminder?.attention && !['CHANGE_REVIEW', 'REVIEW'].includes(alert.reminder.state)).length,
    increase: actionable.filter((alert) => alert.kind === 'QUANTITY_INCREASE').length,
    decrease: actionable.filter((alert) => ['QUANTITY_DECREASE', 'SCHEDULE_CANCELLED', 'CANCELLED_AFTER_ORDER'].includes(alert.kind)).length,
  }
})
const dashboardBusinessReminders = computed(() => dashboardActive.value ? dashboardData.value!.reminders : visibleBusinessOrderAlerts.value.filter((alert) =>
  ['OPEN', 'IN_PROGRESS'].includes(alert.status) && (!alert.reminder || alert.reminder.attention),
))
const businessAlertCategorySummary = computed(() => dashboardActive.value
  ? dashboardData.value!.category_summary ?? dashboardData.value!.summary : businessAlertSummary.value)
function openBusinessAlertDetails(kind: 'ACTIONABLE' | 'TIMING' | 'QUANTITY_INCREASE' | 'REDUCTION' = 'ACTIONABLE') {
  businessAlertStatusFilter.value = 'ACTIONABLE'
  businessAlertKindFilter.value = kind
  dashboardPage.value = 1
  setActiveTab('business-alerts')
}

function supplierReminderRoute(shipment: PendingSupplierShipment) {
  return { path: '/modules/pmc-warehouse/carton-procurement', query: { factory: selectedFactoryId.value, tab: 'receipts', receipt_page: 'supplier', shipment: shipment.id } }
}

const dashboardAuxWorkspace = ref('')
const dashboardAuxReady = computed(() => activeTab.value === 'dashboard' && dashboardAuxWorkspace.value === supplierChangeContext.value)
watch(activeTab, tab => { if (tab !== 'dashboard') dashboardAuxWorkspace.value = '' })

async function loadSupplierReminders() {
  if (!dashboardAuxReady.value || !canReviewSupplierDeliveries.value || supplierReminderLoading.value) return
  const factoryId = selectedFactoryId.value
  const generation = ++supplierReminderGeneration
  supplierReminderLoading.value = true
  supplierReminderError.value = ''
  try {
    const result = await cartonSupplierPortalApi.pendingShipments(factoryId, 3)
    if (generation !== supplierReminderGeneration || factoryId !== selectedFactoryId.value || activeTab.value !== 'dashboard') return
    pendingSupplierReminders.value = result.items
    supplierReminderTotal.value = result.total
  } catch (error) {
    if (generation !== supplierReminderGeneration || factoryId !== selectedFactoryId.value || activeTab.value !== 'dashboard') return
    supplierReminderError.value = getApiErrorMessage(error)
  } finally {
    if (generation === supplierReminderGeneration) supplierReminderLoading.value = false
  }
}

watch([dashboardAuxReady, selectedFactoryId, activeTab, canReviewSupplierDeliveries, () => authStore.currentUser?.id, () => workCenter.bell?.context.viewer_key], () => {
  supplierReminderGeneration++
  pendingSupplierReminders.value = []
  supplierReminderError.value = ''
  supplierReminderLoading.value = false

  supplierReminderTotal.value = 0
  if (activeTab.value !== 'dashboard' || !canReviewSupplierDeliveries.value) return
  void loadSupplierReminders()

}, { immediate: true })

watch(() => workCenter.bell?.health.as_of, () => { void loadSupplierReminders() })
watch([dashboardAuxReady, activeTab, selectedFactoryId, canReadRegularCarton, () => authStore.currentUser?.id,
  () => authStore.authorizationVersion, () => authStore.currentUser?.identity?.employment_epoch], () => {
  promiseChangeGeneration++
  promiseChanges.value = []; promiseLate.value = []; promiseAcks.value = new Set()
  promiseNoticeOffset.value = 0; promiseNoticeTotal.value = null; promiseNoticeMore.value = false
  promiseChangeLoading.value = false; promiseChangeError.value = ''; promiseAcking.value = ''
  if (!dashboardAuxReady.value || !canReadRegularCarton.value) return
  void loadPromiseChanges()
}, { immediate: true })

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

const visibleClosings = computed(() => localClosings.filter((row) =>
  (!closingQueryPeriod.value || row.period === closingQueryPeriod.value)
  && (closingStatusFilter.value === 'ALL' || (closingStatusFilter.value === 'OPEN' ? row.status !== '已锁账' : row.status === '已锁账'))
  && matchesCustomer(row.customer)
  && includesSearch([row.customer, row.period, row.status]),
))

const exceptionTypeOptions = computed(() => [...new Set(localExceptions.map(row => row.type))])
const visibleExceptions = computed(() => localExceptions.filter((row) =>
  (exceptionStatusFilter.value === 'ALL' || (exceptionStatusFilter.value === 'OPEN' ? ['待处理', '处理中'].includes(row.status) : row.status === exceptionStatusFilter.value))
  && (exceptionTypeFilter.value === 'ALL' || row.type === exceptionTypeFilter.value)
  && (!exceptionOwner.value || row.owner === exceptionOwner.value)
  && matchesCustomer(row.customer)
  && includesSearch([row.id, row.customer, row.type, row.title, row.detail, row.status, row.owner]),
).sort((a, b) => {
  if (exceptionSort.value === 'OPEN_FIRST') return Number(!['待处理', '处理中'].includes(a.status)) - Number(!['待处理', '处理中'].includes(b.status))
  if (exceptionSort.value === 'DEFAULT') return 0
  const left = exceptionRecord(a.id)?.created_at || '', right = exceptionRecord(b.id)?.created_at || ''
  return Number(!left) - Number(!right) || (exceptionSort.value === 'OLDEST' ? left.localeCompare(right) : right.localeCompare(left)) || a.id.localeCompare(b.id)
}))

const selectedExceptions = computed(() => localExceptions.filter(row => selectedExceptionNos.value.includes(row.id)))
const visibleExceptionCards = computed(() => visibleExceptions.value.map(row => {
  const record = exceptionByNumber.value.get(row.id)
  return { row, record, guide: record ? exceptionGuide(record) : null }
}))
const allVisibleExceptionsSelected = computed(() => visibleExceptions.value.length > 0 && visibleExceptions.value.every(row => selectedExceptionNos.value.includes(row.id)))
const someVisibleExceptionsSelected = computed(() => visibleExceptions.value.some(row => selectedExceptionNos.value.includes(row.id)))
function selectVisibleExceptions(selected: boolean) {
  const ids = visibleExceptions.value.map(row => row.id)
  selectedExceptionNos.value = selected ? [...new Set([...selectedExceptionNos.value, ...ids])] : selectedExceptionNos.value.filter(id => !ids.includes(id))
}

const selectedReceiptLines = computed(() => receiptLines.filter(row => row.selectedForReceipt !== false))
const hasManualPaperSelection = computed(() => receiptLines.some(row => row.selectedForReceipt !== undefined))
const manualReceiptDialogSelection = computed(() => hasManualPaperSelection.value && !currentReceipt.value)
const receiptDialogRows = computed(() => manualReceiptDialogSelection.value
  ? receiptEntryMode.value === 'MANUAL'
    ? receiptLines.filter(row => manualReceiptDialogSources.value.includes(row.manualSourceKey || ''))
    : receiptLines
  : visibleReceiptLines.value)
const receiptLocations = ref<CartonLocation[]>([])
const receiptLocationsLoading = ref(false)
const receiptLocationsError = ref('')
let receiptLocationGeneration = 0
const availableReceiptLocations = computed(() => receiptLocations.value.filter(row => row.factory_id === selectedFactoryId.value && row.status !== 'INACTIVE'))
const receiptDialogLocations = computed(() => {
  if (!currentReceipt.value) return receiptLocations.value
  const rows = new Map(inventoryLocations.value.filter(row => row.factory_id === selectedFactoryId.value).map(row => [row.id, row]))
  for (const row of receiptLocations.value) rows.set(row.id, row)
  return [...rows.values()]
})
async function loadReceiptLocations() {
  if (!showReceiptDialog.value || currentReceipt.value || receiptLocationsLoading.value) return
  const factory = selectedFactoryId.value, viewer = specialViewerKey.value, generation = ++receiptLocationGeneration
  const current = () => generation === receiptLocationGeneration && factory === selectedFactoryId.value
    && viewer === specialViewerKey.value && showReceiptDialog.value && !currentReceipt.value
  receiptLocationsLoading.value = true; receiptLocationsError.value = ''
  try {
    const rows = await cartonPositionsApi.locations(factory)
    if (current()) receiptLocations.value = rows.filter(row => row.factory_id === factory)
  } catch (cause) {
    if (current()) receiptLocationsError.value = getApiErrorMessage(cause)
  } finally { if (current()) receiptLocationsLoading.value = false }
}
watch([showReceiptDialog, selectedFactoryId, specialViewerKey, currentReceipt], (values, previous) => {
  receiptLocationGeneration++; receiptLocationsError.value = ''; receiptLocationsLoading.value = false
  if (!values[0] || !previous?.[0] || values[1] !== previous[1] || values[2] !== previous[2]) receiptLocations.value = []
  if (showReceiptDialog.value && !currentReceipt.value) void loadReceiptLocations()
}, { flush: 'sync' })
onBeforeUnmount(() => { receiptLocationGeneration++ })
watch(showReceiptDialog, open => {
  if (open) manualReceiptDialogSources.value = [
    ...manualReceiptOrderNos.value.map(id => `REGULAR:${id}`),
    ...manualReceiptSpecialIds.value.map(id => `SPECIAL:${id}`),
  ]
}, { flush: 'sync' })
const visibleReceiptLines = computed(() => {
  if (showReceiptDialog.value) return selectedReceiptLines.value
  const term = globalSearch.value.trim().toLowerCase()
  if (!term) return selectedReceiptLines.value
  return selectedReceiptLines.value.filter((row) => [
    receiptDeliveryNoteNo.value,
    row.orderNo,
    row.description,
    row.specification,
  ].join(' ').toLowerCase().includes(term))
})

const manualReceiptOrders = computed(() => orderRecords.value.filter((order) =>
  ['PENDING_SUPPLIER', 'PARTIALLY_RECEIVED'].includes(order.status)
  && order.lines.some((line) => Number(line.remaining_quantity) > 0),
))
const fullyReservedReceiptOrders = computed(() => new Set(manualReceiptOrders.value.filter(order =>
  order.lines.every(line => Number(line.remaining_quantity) <= Number(line.pending_received_quantity ?? 0)),
).map(order => order.order_no)))
function contractReceiptKey(order: CartonOrderResponse) {
  return JSON.stringify([order.customer_code, order.contract_no])
}
const filteredManualReceiptOrders = computed(() => manualReceiptOrders.value.filter((order) => {
  const term = globalSearch.value.trim().toLowerCase()
  const text = [order.order_no, order.customer_name, order.contract_no, order.customer_po || '', order.item_no, order.product_name,
    ...order.lines.flatMap((line) => [line.packaging_type, line.paper_quality, line.specification])].join(' ').toLowerCase()
  return (receiptBusinessKind.value === 'ALL' || receiptBusinessKind.value === (order.order_kind && order.order_kind !== 'REGULAR' ? order.order_kind : 'PURCHASE')) && matchesCustomer(order.customer_name)
    && (!receiptPlannedDueFrom.value || order.due_date >= receiptPlannedDueFrom.value)
    && (!receiptPlannedDueTo.value || order.due_date <= receiptPlannedDueTo.value)
    && (!term || term.split(/\s+/).every((word) => text.includes(word)))
}))
const receiptContractOptions = computed(() => {
  const groups = new Map<string, { key: string; label: string; count: number }>()
  for (const order of filteredManualReceiptOrders.value) {
    const key = contractReceiptKey(order)
    const group = groups.get(key)
    if (group) group.count += 1
    else groups.set(key, { key, label: `${order.customer_name} · ${order.contract_no}`, count: 1 })
  }
  return [...groups.values()]
})
const visibleManualReceiptOrders = computed(() => filteredManualReceiptOrders.value.filter(order =>
  !receiptContractKey.value || contractReceiptKey(order) === receiptContractKey.value,
))

const receiptLedgerRows = computed(() => {
  const rows = visibleManualReceiptOrders.value.map((order) => ({
    ...mapOrder(order),
    productName: order.product_name,
  }))
  if (receiptOrderSort.value === 'DEFAULT') return rows
  return rows.sort((left, right) => {
    if (!left.dueDate) return right.dueDate ? 1 : 0
    if (!right.dueDate) return -1
    const dueComparison = left.dueDate.localeCompare(right.dueDate)
    return (receiptOrderSort.value === 'DUE_DESC' ? -dueComparison : dueComparison)
      || left.id.localeCompare(right.id)
  })
})

const visiblePendingSpecialOrders = computed(() => pendingSpecialOrders.value.filter(row => {
  const terms = globalSearch.value.trim().toLowerCase().split(/\s+/).filter(Boolean)
  const text = [row.request_no, row.title, row.customer_name, row.requester_name, row.purpose,
    ...row.lines.flatMap(line => [line.item_no, line.packaging_type, line.paper_quality, line.specification])].join(' ').toLowerCase()
  return ['SENT', 'QUOTED', 'READY', 'PARTIALLY_RECEIVED'].includes(row.status) && specialRemaining(row) > 0
    && (receiptBusinessKind.value === 'ALL' || row.kind === receiptBusinessKind.value)
    && !receiptContractKey.value && matchesCustomer(row.customer_name)
    && (!receiptPlannedDueFrom.value || row.required_date >= receiptPlannedDueFrom.value)
    && (!receiptPlannedDueTo.value || row.required_date <= receiptPlannedDueTo.value)
    && terms.every(term => text.includes(term))
}))
watch([filteredManualReceiptOrders, receiptPage], ([rows, page]) => {
  if (activeTab.value === 'receipts' && !orderDetailPinned.value && orderDetailNo.value
    && (page !== 'PENDING' || !rows.some(row => row.order_no === orderDetailNo.value))) closeOrderDetails()
})
watch(visiblePendingSpecialOrders, rows => {
  if (activeTab.value === 'receipts' && specialPreviewRequest.value) specialPreviewRequest.value = rows.find(row => row.id === specialPreviewRequest.value?.id) || null
}, { flush: 'sync' })
const pendingReceiptEntries = computed(() => {
  const entries: { order?: typeof receiptLedgerRows.value[number]; special?: SpecialRequest; id: string; due: string; created: string; arrival: ReturnType<typeof pendingReceiptProgress> }[] = [
    ...receiptLedgerRows.value.map(order => ({ order, id: order.id, due: order.dueDate, created: order.orderDate,
      arrival: pendingReceiptProgress(order.materials.map(material => ({ unit: materialDisplayUnit(material),
        required: orderRowMaterialQuantity(order, material), received: orderRowMaterialReceivedQuantity(order, material) }))) })),
    ...visiblePendingSpecialOrders.value.map(special => ({ special, id: special.id, due: special.required_date, created: special.created_at || '',
      arrival: pendingReceiptProgress(special.lines.map(line => ({ unit: line.unit,
        required: Number(line.quantity), received: Number(line.received_quantity || 0) }))) })),
  ]
  return entries.sort((a, b) => receiptOrderSort.value === 'DEFAULT'
    ? b.created.localeCompare(a.created) || a.id.localeCompare(b.id)
    : ((!a.due ? (b.due ? 1 : 0) : !b.due ? -1 : (receiptOrderSort.value === 'DUE_DESC' ? b.due.localeCompare(a.due) : a.due.localeCompare(b.due))) || a.id.localeCompare(b.id)))
})
function pendingReceiptProgress(lines: { unit: string; required: number; received: number }[]) {
  const units = new Set<string>()
  let required = 0
  let received = 0
  let remaining = 0
  for (const line of lines) {
    units.add(line.unit.trim() || '单位未填')
    required += line.required
    received += line.received
    remaining += Math.max(0, Math.round((line.required - line.received) * 10_000))
  }
  remaining /= 10_000
  const unit = units.size === 1 ? [...units][0] : '件'
  const percent = required > 0 ? Math.min(remaining > 0 ? 99 : 100, Math.round((required - remaining) * 100 / required)) : 0
  return {
    percent,
    required: lines.length ? `${receiptQuantityLabel(required)} ${unit}` : '',
    received: lines.length ? `${receiptQuantityLabel(received)}/${receiptQuantityLabel(required)} ${unit}` : '',
    remaining: remaining > 0 ? `${receiptQuantityLabel(remaining)} ${unit}` : '',
  }
}
watch(receiptBusinessKind, () => { receiptContractKey.value = '' })

const receiptUnsubmittedOrderNos = computed(() => {
  const lineIds = new Set(selectedReceiptLines.value
    .filter((line) => line.sourceType === 'FORMAL_ORDER')
    .map((line) => line.orderLineId)
    .filter(Boolean))
  return orderRecords.value
    .filter((order) => order.status === 'CONFIRMED' && order.lines.some((line) => lineIds.has(line.id)))
    .map((order) => order.order_no)
})
const adHocReceiptLineCount = computed(() => receiptLines.filter((line) => line.sourceType === 'AD_HOC' && !line.specialRequestId).length)
const hasAdHocReceiptLines = computed(() => adHocReceiptLineCount.value > 0)

const visibleInspectionChecks = computed(() => localInspectionChecks.filter((row) =>
  matchesCustomer(row.customer)
  && includesSearch([
    row.reference,
    row.poNumbers,
    row.customer,
    row.itemNo,
    row.productName,
    row.result,
    row.requiredDeliveryDate,
  ]),
))

const inspectionPage = ref(1)
const inspectionPageCount = computed(() => Math.max(1, Math.ceil(visibleInspectionChecks.value.length / 50)))
const pagedInspectionChecks = computed(() => visibleInspectionChecks.value.slice((inspectionPage.value - 1) * 50, inspectionPage.value * 50))

type OrderDueLevel = 'OVERDUE' | 'TODAY' | 'DUE_SOON' | 'UPCOMING' | 'CLOSED' | 'INVALID'

interface OrderDueReminder {
  level: OrderDueLevel
  label: string
  days: number | null
  priority: number
}

const orderedVisibleOrders = computed(() => [...visibleOrders.value].sort((left, right) => {
  if (orderSort.value === 'DUE_DESC') return right.dueDate.localeCompare(left.dueDate) || left.id.localeCompare(right.id)
  if (orderSort.value === 'ORDER_DESC') return right.orderDate.localeCompare(left.orderDate) || right.id.localeCompare(left.id)
  const leftReminder = orderDueReminder(left)
  const rightReminder = orderDueReminder(right)
  return leftReminder.priority - rightReminder.priority
    || left.dueDate.localeCompare(right.dueDate)
    || left.id.localeCompare(right.id)
}))

const displayedUnifiedEntries = computed(() => {
  const regular = new Map(orderedVisibleOrders.value.map(row => [row.id, row]))
  return unifiedEntries.value.map(entry => ({ special: entry.special, order: entry.order ? regular.get(entry.order.order_no) : undefined })).filter(entry => entry.special || entry.order)
})
const orderDetailScheduleId = computed(() => {
  const order = orderDetailRecord.value
  return activeTab.value === 'orders' && orderDetailPinned.value && apiConnected.value && canReadRegularCarton.value
    && order?.factory_id === selectedFactoryId.value && (order.order_kind ?? 'REGULAR') === 'REGULAR' ? order.id : ''
})
const filteredDetailScheduleLabel = computed(() => scheduleDifferenceOnly.value
  ? unifiedEntries.value.find(entry => entry.kind === 'PURCHASE' && entry.order?.id === orderDetailScheduleId.value)?.schedule_difference
  : undefined)
const detailScheduleDifference = shallowRef<{ loading?: boolean; label?: string; error?: string }>({})
const detailScheduleRetry = ref(0)
watch([orderDetailScheduleId, filteredDetailScheduleLabel, selectedFactoryId, customerViewScope, detailScheduleRetry,
  () => authStore.currentUser?.id, () => authStore.authorizationVersion],
async ([orderId, filteredLabel, factory, scope], _, onCleanup) => {
  if (!orderId || filteredLabel) {
    detailScheduleDifference.value = { label: filteredLabel }
    return
  }
  const controller = new AbortController()
  onCleanup(() => controller.abort())
  detailScheduleDifference.value = { loading: true }
  try {
    const labels = await cartonSpecialRequestsApi.scheduleDifferences(factory, scope, [orderId], controller.signal)
    if (!controller.signal.aborted) detailScheduleDifference.value = { label: labels[orderId] }
  } catch (cause) {
    if (!controller.signal.aborted) detailScheduleDifference.value = { error: getApiErrorMessage(cause) }
  }
})
const orderReadPending = computed(() => backendLoading.value && !displayedUnifiedEntries.value.length && !pageReadErrors.value['订单台账'])
const orderDueSummary = computed(() => apiConnected.value && activeTab.value === 'orders' ? { ...orderStatistics.value, upcoming: upcomingOrderCount.value } : visibleOrders.value.reduce((summary, order) => {
  const level = orderDueReminder(order).level
  if (level === 'OVERDUE') summary.overdue += 1
  if (level === 'TODAY') summary.today += 1
  if (level === 'DUE_SOON') summary.dueSoon += 1
  if (level === 'UPCOMING') summary.upcoming += 1
  return summary
}, { overdue: 0, today: 0, dueSoon: 0, upcoming: 0 }))

const selectedManualReceiptSpecials = computed(() => pendingSpecialOrders.value.filter(row => manualReceiptSpecialIds.value.includes(row.id)))
const manualReceiptSelection = computed(() => [
  ...selectedManualReceiptOrders.value.map(row => ({ id: row.order_no, label: `${row.customer_name} · ${row.contract_no} · ${row.item_no}${row.customer_po ? ' · PO ' + row.customer_po : ''}` })),
  ...selectedManualReceiptSpecials.value.map(row => ({ id: row.id, label: `${specialKindLabels[row.kind]} · ${row.request_no} · ${row.customer_name || '未关联客户'}` })),
])
const usesWarehouseReceipt = computed(() => selectedReceiptLines.value.length > 0 && selectedReceiptLines.value.every(derivedManualReceipt))
const selectedManualReceiptOrders = computed(() => manualReceiptOrders.value.filter((order) =>
  manualReceiptOrderNos.value.includes(order.order_no),
))
const blockedManualReceiptOrders = computed(() => {
  if (!showReceiptDialog.value || receiptEntryMode.value !== 'MANUAL' || currentReceipt.value || receiptDialogRows.value.length
    || selectedManualReceiptSpecials.value.length) return []
  const orders = selectedManualReceiptOrders.value
  return orders.every(order => fullyReservedReceiptOrders.value.has(order.order_no)) ? orders : []
})
const blockedReceiptDocuments = shallowRef<CartonReceiptResponse[]>([])
const blockedReceiptLoading = ref(false)
const blockedReceiptIncomplete = ref(false)
const blockingReceiptPapers = computed(() => {
  const lineIds = new Set(blockedManualReceiptOrders.value.flatMap(order => order.lines
    .filter(line => Number(line.remaining_quantity) > 0).map(line => line.id)))
  return blockedReceiptDocuments.value.map(receipt => ({
    receipt,
    lines: receipt.lines.filter(line => line.order_line_id && lineIds.has(line.order_line_id) && Number(line.effective_quantity) > 0),
  })).filter(document => document.lines.length)
})
watch([blockedManualReceiptOrders, selectedFactoryId, specialViewerKey], async ([orders, factory], _, onCleanup) => {
  blockedReceiptDocuments.value = []
  blockedReceiptIncomplete.value = false
  blockedReceiptLoading.value = orders.length > 0
  if (!orders.length) return
  const controller = new AbortController()
  onCleanup(() => controller.abort())
  // Look up a bounded set of references only on opening the blocked form. History remains paginated.
  const limit = 8
  const orderNumbers = orders.slice(0, limit).map(order => order.order_no)
  const summaries = await Promise.allSettled(orderNumbers.map(search => cartonProcurementApi.receiptHistory(factory, {
    responsibility_scope: receiptViewScope, status_filter: 'PENDING_CONFIRMATION', search, limit,
  })))
  if (controller.signal.aborted) return
  const ids = [...new Set(summaries.flatMap(result => result.status === 'fulfilled' ? result.value.items.map(row => row.id) : []))]
  const details = await Promise.allSettled(ids.slice(0, limit).map(id => cartonProcurementApi.receiptDetail(factory, id, receiptViewScope, controller.signal)))
  if (controller.signal.aborted) return
  blockedReceiptDocuments.value = details.flatMap(result => result.status === 'fulfilled' && result.value.status === 'PENDING_CONFIRMATION' ? [result.value] : [])
  blockedReceiptIncomplete.value = orders.length > limit || ids.length > limit || blockedReceiptDocuments.value.length !== details.length
    || summaries.some(result => result.status === 'rejected' || result.value.total > result.value.items.length)
  blockedReceiptLoading.value = false
})

async function openBlockedReceiptHistory() {
  const orderNumbers = blockedManualReceiptOrders.value.map(order => order.order_no)
  if (!orderNumbers.length) return
  showReceiptDialog.value = false
  await openReceiptPage('HISTORY', orderNumbers)
}

function receiptLineEffectiveQuantity(row: ReceiptReviewLine) {
  const values = [receiptLineGrossQuantity(row), row.damagedQuantity, row.rejectedQuantity, row.unusableQuantity].map(Number)
  if (values.some(value => !Number.isFinite(value) || value < 0)) return Number.NaN
  const units = values.map(value => Math.round(value * 10000))
  const effective = units[0]! - units[1]! - units[2]! - units[3]!
  return effective < 0 ? Number.NaN : effective / 10000
}
function derivedManualReceipt(row: ReceiptReviewLine) {
  return receiptEntryMode.value === 'MANUAL' && row.id.startsWith('MANUAL-') && !legacyReceiptCorrection.value
}
function receiptLineGrossQuantity(row: ReceiptReviewLine) {
  return Number(derivedManualReceipt(row) ? row.deliveryQuantity : row.receivedQuantity)
}
function receiptEffectiveLabel(row: ReceiptReviewLine) {
  return receiptQuantityLabel(receiptLineEffectiveQuantity(row))
}
function receiptQuantityLabel(quantity: number) {
  return Number.isFinite(quantity) ? new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 4 }).format(quantity) : '数量待核对'
}

const manualReceiptWillCompleteOrder = computed(() =>
  receiptEntryMode.value === 'MANUAL'
  && manualReceiptSelection.value.length > 0
  && selectedManualReceiptOrders.value.every(order => order.lines.every(line => {
    const remaining = Number(line.remaining_quantity)
    const draft = selectedReceiptLines.value.find(row => row.orderLineId === line.id)
    return remaining <= 0 || Boolean(draft && receiptLineEffectiveQuantity(draft) >= remaining)
  }))
  && selectedManualReceiptSpecials.value.every(order => order.lines.every(line => {
    const remaining = Number(line.quantity) - Number(line.received_quantity || 0)
    const draft = selectedReceiptLines.value.find(row => row.specialRequestId === order.id && row.orderLineId === line.id)
    return remaining <= 0 || Boolean(draft && receiptLineEffectiveQuantity(draft) >= remaining)
  })),
)
const receiptConfirmButtonLabel = computed(() => {
  if (currentReceipt.value?.status === 'REVERSED') return '已作废 / 冲销'
  if (currentReceipt.value?.status === 'POSTED') return '已确认入库'
  if (confirmingReceipt.value) return '正在入库…'
  if (hasAdHocReceiptLines.value) return '确认入库并计入月结'
  if (manualReceiptWillCompleteOrder.value) return '确认入库并完成订单'
  if (receiptEntryMode.value === 'MANUAL') return '确认入库（订单转部分收料）'
  return '人工确认并入库'
})

const pendingOrderCount = computed(() => dashboardActive.value ? dashboardData.value!.pending_order_count : apiConnected.value && activeTab.value === 'orders' ? orderStatistics.value.pending : localOrders.filter(row => !['已完成', '已取消'].includes(row.status) && matchesCustomer(row.customer) && includesSearch([row.id, row.contractNo, row.itemNo, row.customer])).length)
const weeklyRiskCount = computed(() => visibleWeeklyChecks.value.filter(row => scheduleWorkProjections.value.get(row.id)?.work.attention).length)
const inspectionReminderCount = computed(() => visibleInspectionChecks.value.filter((row) => row.reminderStatus !== 'READY').length)
const weeklyAttentionCount = computed(() => dashboardActive.value ? dashboardData.value!.weekly_attention_count : weeklyRiskCount.value + inspectionReminderCount.value)
const openExceptionCount = computed(() => dashboardActive.value ? dashboardData.value!.open_exception_count : visibleExceptions.value.filter((row) => row.status !== '已关闭').length)
function inventoryBalanceLatestDocumentNo(row: InventoryBalanceRow) {
  return row.latestDocumentNo
}

const inventoryBalances = computed(() => {
  const rows = localInventoryBalances.filter((row) => {
    const latestDocumentNo = inventoryBalanceLatestDocumentNo(row)
    const rowDate = row.inboundDate.slice(0, 10)
    const fields = [
      row.date,
      latestDocumentNo,
      row.customer,
      row.poNumber,
      row.itemNo,
      row.packagingType,
      row.paperQuality,
      row.specification,
      row.location,
    ]
    const dateMatches = (!(inventoryBalanceDateFrom.value || inventoryBalanceDateTo.value) || Boolean(rowDate))
      && (!inventoryBalanceDateFrom.value || rowDate >= inventoryBalanceDateFrom.value)
      && (!inventoryBalanceDateTo.value || rowDate <= inventoryBalanceDateTo.value)
    return row.balance > 0 && matchesCustomer(row.customer)
      && (inventoryBusinessKind.value === 'ALL' || (row.businessKinds || ['LEGACY']).includes(inventoryBusinessKind.value))
      && (!inventoryPaperType.value || row.packagingType === inventoryPaperType.value)
      && (!inventoryUnit.value || row.unit === inventoryUnit.value)
      && (!warehouseFilter.value || row.warehouse === warehouseFilter.value)
      && (!locationFilter.value || row.locationId === locationFilter.value)
      && dateMatches
      && includesSearch(fields)
  })
  return rows.sort((left, right) => {
    switch (inventoryBalanceSort.value) {
      case 'CUSTOMER_ASC': return inventoryTextCollator.compare(left.customer, right.customer)
      case 'CONTRACT_ASC': return inventoryTextCollator.compare(left.poNumber, right.poNumber)
      case 'ITEM_ASC': return inventoryTextCollator.compare(left.itemNo, right.itemNo)
      case 'LOCATION_ASC': return inventoryTextCollator.compare(left.location, right.location)
      case 'BALANCE_ASC': return left.balance - right.balance
      case 'BALANCE_DESC': return right.balance - left.balance
      case 'INBOUND_ASC':
      case 'INBOUND_DESC': {
        if (!left.inboundDate || !right.inboundDate) return Number(!left.inboundDate) - Number(!right.inboundDate)
        return inventoryBalanceSort.value === 'INBOUND_ASC'
          ? left.inboundDate.localeCompare(right.inboundDate)
          : right.inboundDate.localeCompare(left.inboundDate)
      }
      default: return 0
    }
  })
})
const hasInventoryBalanceFilters = computed(() => Boolean(
  inventoryBalanceSort.value !== 'DEFAULT' ||
  inventoryBusinessKind.value !== 'ALL' || inventoryPaperType.value || inventoryUnit.value
  ||
  selectedCustomer.value !== '全部客户'
  || globalSearch.value.trim()
  || inventoryBalanceDateFrom.value
  || inventoryBalanceDateTo.value
  || warehouseFilter.value || locationFilter.value,
))
const selectedInventoryBalances = computed(() => localInventoryBalances.filter((row) =>
  selectedInventoryTargetIds.value.includes(row.id),
))
const auditEventOptions = computed(() => [...new Set([...Object.keys(auditLabels.value), ...auditRecords.value.map(row => row.event_type)])].sort())
const auditActorOptions = computed(() => auditActors.value)
const visibleAuditRecords = computed(() => auditPageRows.value)
const hasAuditFilters = computed(() => Boolean(
  auditPage.value > 1
  || auditSort.value !== 'DESC'
  || auditSearch.value
  || auditEventFilter.value !== 'ALL'
  || auditActorFilter.value !== 'ALL'
  || auditDateFrom.value
  || auditDateTo.value,
))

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

const selectedInventoryBalance = computed(() =>
  localInventoryBalances.find((row) => row.id === inventoryTargetId.value) ?? null,
)
const mobileIssueReady = computed(() => canWriteCartonInventory.value && apiConnected.value && masterLoaded.value)
const mobileIssueError = computed(() => pageReadErrors.value['实时库存'] || masterError.value)

const receiptHistoryRows = computed(() => {
  return receiptRecords.value.flatMap((receipt) => receipt.lines.map((line) => ({
    id: `${receipt.id}-${line.id}`,
    receiptId: receipt.id,
    receipt,
    receiptNo: receipt.receipt_no,
    deliveryNoteNo: receipt.delivery_note_no,
    deliveryDate: receipt.delivery_date,
    acceptanceDate: receipt.acceptance_date,
    status: receipt.status,
    sourceType: line.source_type,
    customer: line.customer_name,
    contractNo: line.contract_no,
    customerPo: customerPoForLine(line.order_line_id || ''),
    itemNo: line.item_no,
    packagingType: line.packaging_type,
    paperQuality: line.paper_quality,
    paper: `${line.packaging_type} ${line.paper_quality}`.trim(),
    specification: formatCartonSpecification(line.specification, inventoryOrderLines.value.get(line.order_line_id || '')?.dimension_unit),
    effectiveQuantity: Number(line.effective_quantity),
    unit: line.unit,
    location: line.location_allocations?.length ? line.location_allocations.map(a => `${a.label || a.location_id}：${Number(a.quantity)} ${line.unit}`).join('；') : line.location,
    operator: receipt.confirmed_by_name || receipt.created_by_name,
    confirmedAt: receipt.confirmed_at || receipt.created_at,
  }))).filter((row) =>
    matchesCustomer(row.customer)
    && (receiptHistoryStatus.value === 'ALL' || row.status === receiptHistoryStatus.value)
    && (!receiptHistoryDateRange.value.start || !!(receiptHistoryDateField.value === 'ACCEPTANCE' ? row.acceptanceDate : row.deliveryDate) && (receiptHistoryDateField.value === 'ACCEPTANCE' ? row.acceptanceDate! : row.deliveryDate) >= receiptHistoryDateRange.value.start.toString())
    && (!receiptHistoryDateRange.value.end || !!(receiptHistoryDateField.value === 'ACCEPTANCE' ? row.acceptanceDate : row.deliveryDate) && (receiptHistoryDateField.value === 'ACCEPTANCE' ? row.acceptanceDate! : row.deliveryDate) <= receiptHistoryDateRange.value.end.toString())
    && includesSearch([
      row.receiptNo,
      row.deliveryNoteNo,
      row.customer,
      row.contractNo,
      row.customerPo,
      row.itemNo,
      row.paper,
      row.specification,
    ]),
  ).sort((a, b) => {
    const left = (receiptHistoryDateField.value === 'ACCEPTANCE' ? a.acceptanceDate : a.deliveryDate) || '', right = (receiptHistoryDateField.value === 'ACCEPTANCE' ? b.acceptanceDate : b.deliveryDate) || ''
    return Number(!left) - Number(!right) || (receiptHistorySort.value === 'ASC' ? left.localeCompare(right) : right.localeCompare(left)) || b.confirmedAt.localeCompare(a.confirmedAt) || a.id.localeCompare(b.id)
  })
})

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
  dashboardData.value = null; dashboardPage.value = 1; dashboardActionGeneration++; dashboardActionBusy.value = false
  pendingScheduleNavigation.value = null
  orderPage.value = 1; orderTotal.value = 0; orderPageNumbers.value = []
  clearActionNotice()
  closingGeneration++; if (closingBusyId.value === 'generate') closingBusyId.value = ''
  customerEditGeneration += 1
  showCustomerModal.value = false; customerEditError.value = ''; resetCustomerForm()
  if (previousFactory) {
    customerRecords.value = []; orderRecords.value = []; closingRecords.value = []; exceptionRecords.value = []; auditRecords.value = []
    localOrders.splice(0); localMovements.splice(0); localInventoryBalances.splice(0); localClosings.splice(0); localExceptions.splice(0)
    apiConnected.value = false
  }
  warehouseFilter.value = ''; locationFilter.value = ''; inventoryLocations.value = []
  pricingTarget.value = null
  closingDecision.value = null
  receiptHistoryStatus.value = 'ALL'
  receiptHistoryDateRange.value = { start: undefined, end: undefined }
  receiptCorrectionTarget.value = null
  receiptCorrectionNote.value = ''
  historyItemSearchGeneration += 1
  if (historyItemSearchTimer) {
    clearTimeout(historyItemSearchTimer)
    historyItemSearchTimer = null
  }
  appStore.setActiveFactory(factoryId)
  selectedCustomer.value = '全部客户'
  scheduleCustomer.value = '全部客户'
  scheduleSectionFilter.value = 'ALL'
  scheduleOrderTypeFilter.value = 'ALL'
  weeklyImportCustomerCode.value = ''; weeklyImportScope.value = emptyScheduleImportScope(); weeklyImportGeneration += 1; importingWeekly.value = false
  scheduleOrderFilter.value = 'ALL'; scheduleChangeFilter.value = 'ALL'; scheduleDateFrom.value = ''; scheduleDateTo.value = ''
  scheduleDateField.value = 'CUSTOMER_DUE'; scheduleSort.value = 'WORK_PRIORITY'; scheduleWorkView.value = 'ATTENTION'
  scheduleMarkRecords.value = {}
  scheduleMarkReview.value = null; scheduleMarkReason.value = ''
  scheduleMarkBusy.value = ''
  scheduleMarkGeneration += 1
  selectedScheduleRowIds.value = []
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
  selectedInspectionFileName.value = ''
  scheduleHistorySequence++; importDetailSequence++
  activeWeeklyBatch.value = null; activeInspectionBatch.value = null; scheduleHistoryError.value = ''; importDetailError.value = ''
  localWeeklyChecks.splice(0); localInspectionChecks.splice(0)
  weeklyImportHistory.value = []
  inspectionImportHistory.value = []
  receiptRecords.value = []
  receiptEntryMode.value = 'MANUAL'
  receiptPage.value = route.query.receipt_page === 'pending' ? 'PENDING' : route.query.receipt_page === 'history' ? 'HISTORY' : 'SUPPLIER'
  showReceiptDialog.value = false
  manualReceiptOrderNos.value = []
  manualReceiptSpecialIds.value = []; pendingWarehouseSubmission = null
  legacyReceiptCorrection.value = null; currentReceipt.value = null
  receiptDeliveryNoteNo.value = ''
  receiptDeliveryDate.value = businessTodayIso()
  receiptAcceptanceDate.value = businessTodayIso()
  selectedOrderNos.value = []
  selectedExceptionNos.value = []
  bulkExceptionNote.value = ''
  deleteOrderTarget.value = null
  deleteOrderTargets.value = []
  undoImportTarget.value = null
  scheduleWithdrawTarget.value = null
  selectedWeeklyBatchId.value = ''
  selectedInspectionBatchId.value = ''
  replenishTarget.value = null
  replenishQuantities.value = {}
  historyItemSuggestions.value = []
  showHistoryItemSuggestions.value = false
  selectedHistoryItemSource.value = null
  selectedInventoryTargetIds.value = []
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
  weeklyHistoryExpanded.value = false
  closingQueryPeriod.value = ''; closingStatusFilter.value = 'ALL'; exceptionStatusFilter.value = 'OPEN'; exceptionTypeFilter.value = 'ALL'
  orderStatusFilter.value = 'ALL'
  collaborationFilter.value = 'ALL'; scheduleDifferenceOnly.value = false
  orderDueFilter.value = 'ALL'
  orderDateRange.value = { start: undefined, end: undefined }
  orderSort.value = 'DUE_ASC'
  scheduleRuleRecords.value = []; scheduleRulesLoaded.value = false
  masterWorkspace.value = emptyMaster(); masterLoaded.value = false; chosenMaster.value = null; outboundWorkshop.value = ''; bulkWorkshops.value = {}
  void loadBackendData(factoryId)
}, { immediate: true })

watch(
  [() => orderForm.itemNo, () => orderForm.customerCode, showOrderModal, apiConnected],
  ([itemNo, customerCode, orderModalOpen]) => {
  if (historyItemSearchTimer) {
    clearTimeout(historyItemSearchTimer)
    historyItemSearchTimer = null
  }
  const generation = ++historyItemSearchGeneration
  historyItemSuggestionsError.value = ''
  const rawItemNo = itemNo.trim()
  const normalized = rawItemNo.toLowerCase()
  if (selectedHistoryItemSource.value && selectedHistoryItemSource.value.item_no.toLowerCase() !== normalized) {
    selectedHistoryItemSource.value = null
  }
  if (editingOrderNo.value || !orderModalOpen) {
    historyItemSuggestions.value = []
    historyItemSuggestionsLoading.value = false
    showHistoryItemSuggestions.value = false
    return
  }
  if (skipHistoryItemSearchFor === rawItemNo) {
    skipHistoryItemSearchFor = ''
    historyItemSuggestionsLoading.value = false
    showHistoryItemSuggestions.value = false
    return
  }
  const historical = normalized
    ? orderRecords.value.find((order) => order.item_no.trim().toLowerCase() === normalized && order.product_name.trim())
    : null
  const hasScheduleProduct = scheduleOrderSource.value
    && scheduleIdentifier(scheduleOrderSource.value.row.item_no) === scheduleIdentifier(rawItemNo)
    && Boolean(orderForm.productName.trim())
  if (historical && !hasScheduleProduct) {
    if (!orderForm.productName.trim() || orderForm.productName === autoFilledProductName.value) {
      orderForm.productName = historical.product_name
      autoFilledProductName.value = historical.product_name
    }
  } else if (!hasScheduleProduct && orderForm.productName === autoFilledProductName.value) {
    orderForm.productName = ''
    autoFilledProductName.value = ''
  }
  if (!apiConnected.value || rawItemNo.length < 2) {
    historyItemSuggestions.value = []
    historyItemSuggestionsLoading.value = false
    showHistoryItemSuggestions.value = false
    return
  }
  historyItemSuggestionsLoading.value = true
  showHistoryItemSuggestions.value = true
  historyItemSearchTimer = setTimeout(async () => {
    try {
      const suggestions = await cartonProcurementApi.searchOrderHistoryItems(
        selectedFactoryId.value,
        rawItemNo,
        customerCode,
      )
      if (generation !== historyItemSearchGeneration || orderForm.itemNo.trim() !== rawItemNo) return
      historyItemSuggestions.value = suggestions
      showHistoryItemSuggestions.value = true
    } catch (error) {
      if (generation !== historyItemSearchGeneration) return
      historyItemSuggestions.value = []
      showHistoryItemSuggestions.value = false
      historyItemSuggestionsError.value = `历史货号查询失败：${getApiErrorMessage(error)}。可重试查询或补齐资料后手工填写。`
    } finally {
      if (generation === historyItemSearchGeneration) historyItemSuggestionsLoading.value = false
    }
  }, 220)
})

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
      tab: tab === 'dashboard' ? undefined : tab,
    },
  })
}

function populateManualReceipt(orderNos: string[]) {
  const previous = new Map((!currentReceipt.value && receiptEntryMode.value === 'MANUAL' ? receiptLines : [])
    .filter(line => line.selectedForReceipt !== undefined)
    .map(line => [`${line.manualSourceKey}:${line.orderLineId}`, line]))
  const fresh = previous.size === 0
  receiptCorrectionNote.value = ''
  const draftSources = new Set([...previous.values()].map(row => row.manualSourceKey))
  const orders = manualReceiptOrders.value.filter(item => orderNos.includes(item.order_no)
    || expandedReceiptSources.value.includes(`REGULAR:${item.order_no}`) || draftSources.has(`REGULAR:${item.order_no}`))
  const specialOrders = pendingSpecialOrders.value.filter(item => manualReceiptSpecialIds.value.includes(item.id)
    || expandedReceiptSources.value.includes(`SPECIAL:${item.id}`) || draftSources.has(`SPECIAL:${item.id}`))
  legacyReceiptCorrection.value = null; currentReceipt.value = null
  receiptEntryMode.value = 'MANUAL'
  receiptLines.splice(0)
  if (!orders.length && !specialOrders.length) {
    actionMessage.value = manualReceiptOrders.value.length
      ? '请至少选择一张需要登记收料的正式订单。'
      : '当前没有待收料的正式订单。'
    return
  }
  const lineAvailableToReceive = (line: { id: string; remaining_quantity: string | number; pending_received_quantity?: string | number | null }) => Math.max(0, Number(line.remaining_quantity) - Number(line.pending_received_quantity ?? pendingReceiptQuantity(line.id)))
  receiptLines.push(...orders.flatMap((order) => order.lines
    .filter((line) => lineAvailableToReceive(line) > 0)
    .map((line): ReceiptReviewLine => previous.get(`REGULAR:${order.order_no}:${line.id}`) ?? ({
        id: `MANUAL-${line.id}`,
        manualSourceKey: `REGULAR:${order.order_no}`,
        selectedForReceipt: orderNos.includes(order.order_no) && order.lines.filter(row => lineAvailableToReceive(row) > 0).length === 1,
        orderNo: `${order.order_no} · ${order.contract_no}-${order.item_no}`,
        description: `${line.packaging_type} ${line.paper_quality}`.trim(),
        specification: formatCartonSpecification(line.specification, line.dimension_unit),
        deliveryQuantity: 0,
        unitPrice: '',
        receivedQuantity: 0,
        damagedQuantity: 0,
        rejectedQuantity: 0,
        unusableQuantity: 0,
        sourceType: 'FORMAL_ORDER' as const,
        materialCorrectionId: line.material_correction_id,
        orderLineId: line.id,
        customerCode: order.customer_code,
        contractNo: order.contract_no,
        itemNo: order.item_no,
        packagingType: line.packaging_type,
        paperQuality: line.paper_quality,
        unit: line.unit,
        currency: line.currency,
        location: '',
        sourceLabel: '人工录入',
        remainingQuantity: Number(line.remaining_quantity),
      }))))
  for (const request of specialOrders) for (const line of request.lines) {
    if (!line.id) continue
    const remaining = Number(line.quantity) - Number(line.received_quantity || 0)
    if (remaining <= 0) continue
    receiptLines.push(previous.get(`SPECIAL:${request.id}:${line.id}`) ?? {
      id: `MANUAL-SPECIAL-${request.id}-${line.id}`, selectedForReceipt: manualReceiptSpecialIds.value.includes(request.id)
        && request.lines.filter(row => Number(row.quantity) > Number(row.received_quantity || 0)).length === 1, specialRequestId: request.id,
      manualSourceKey: `SPECIAL:${request.id}`,
      specialRevision: request.revision, orderNo: request.request_no, orderLineId: line.id,
      description: `${line.packaging_type} ${line.paper_quality}`, specification: line.specification,
      dimensionUnit: line.dimension_unit, deliveryQuantity: 0, receivedQuantity: 0, damagedQuantity: 0,
      rejectedQuantity: 0, unusableQuantity: 0, unitPrice: '', sourceType: 'AD_HOC', customerCode: request.customer_code,
      contractNo: '', itemNo: line.item_no || '', packagingType: line.packaging_type, paperQuality: line.paper_quality,
      unit: line.unit, currency: 'CNY', location: '', sourceLabel: specialKindLabels[request.kind] || request.kind, remainingQuantity: remaining,
    })
  }
  for (const row of receiptLines) {
    if (!orderNos.some(id => row.manualSourceKey === `REGULAR:${id}`)
      && !manualReceiptSpecialIds.value.some(id => row.manualSourceKey === `SPECIAL:${id}`)) row.selectedForReceipt = false
    if (row.specialRequestId) continue
    if (previous.has(`${row.manualSourceKey}:${row.orderLineId}`)) continue
    const options = receiptReplacementOptions(row)
    if (options.length === 1 && Number(options[0]!.remaining_quantity) >= row.remainingQuantity) {
      row.replenishmentIssueId = options[0]!.replenishment_issue_id
    }
    if (options.length) changeReceiptReplacement(row)
  }
  if (fresh) {
    receiptDeliveryNoteNo.value = ''
    receiptDeliveryDate.value = businessTodayIso()
    receiptAcceptanceDate.value = businessTodayIso()
  }
  actionMessage.value = '勾选本次到货纸品，再登记送货数量；实收入库量自动扣减破损、拒收和其他不可用数量。'
}

function selectReceiptContract() {
  if (!receiptContractKey.value) return
  for (const order of visibleManualReceiptOrders.value) setReceiptSourceSelection(`REGULAR:${order.order_no}`, true)
}

function selectReceiptPaper(id: string, checked: boolean) {
  if (currentReceipt.value || savingReceipt.value) return
  const row = receiptLines.find(line => line.id === id)
  if (row) {
    row.selectedForReceipt = checked
    if (receiptEntryMode.value === 'IMPORT') row.receivedQuantity = checked ? Number(row.deliveryQuantity) : 0
    if (row.manualSourceKey) syncReceiptSourceSelection(row.manualSourceKey)
  }
}

function updateReceiptActual(row: ReceiptReviewLine, quantity: number) {
  if (currentReceipt.value || savingReceipt.value || row.selectedForReceipt === false) return
  row.receivedQuantity = quantity
}

function receiptSourceState(key: string) {
  const papers = receiptLines.filter(row => row.manualSourceKey === key)
  const selected = papers.filter(row => row.selectedForReceipt === true).length
  return { all: papers.length > 0 && selected === papers.length, some: selected > 0 && selected < papers.length }
}
function syncReceiptSourceSelection(key: string) {
  const selected = receiptLines.some(row => row.manualSourceKey === key && row.selectedForReceipt === true)
  const special = key.startsWith('SPECIAL:'), id = key.slice(key.indexOf(':') + 1)
  const target = special ? manualReceiptSpecialIds : manualReceiptOrderNos
  target.value = selected ? [...new Set([...target.value, id])] : target.value.filter(value => value !== id)
}
function setReceiptSourceSelection(key: string, checked: boolean) {
  if (savingReceipt.value) return
  if (currentReceipt.value || receiptEntryMode.value !== 'MANUAL') receiptLines.splice(0)
  currentReceipt.value = null; receiptEntryMode.value = 'MANUAL'
  const special = key.startsWith('SPECIAL:'), id = key.slice(key.indexOf(':') + 1)
  const target = special ? manualReceiptSpecialIds : manualReceiptOrderNos
  target.value = [...new Set([...target.value, id])]
  if (checked && pendingReceiptPaperCount(key) > 1 && !expandedReceiptSources.value.includes(key)) expandedReceiptSources.value.push(key)
  populateManualReceipt(manualReceiptOrderNos.value)
  for (const row of receiptLines) if (row.manualSourceKey === key) row.selectedForReceipt = checked
  syncReceiptSourceSelection(key)
}
function pendingReceiptPaperCount(key: string) {
  if (key.startsWith('SPECIAL:')) return pendingSpecialOrders.value.find(row => `SPECIAL:${row.id}` === key)?.lines.filter(line => Number(line.quantity) > Number(line.received_quantity || 0)).length || 0
  return manualReceiptOrders.value.find(row => `REGULAR:${row.order_no}` === key)?.lines.filter(line => Number(line.remaining_quantity) > 0).length || 0
}
function toggleReceiptSource(key: string) {
  if (savingReceipt.value) return
  if (pendingReceiptPaperCount(key) <= 1) { setReceiptSourceSelection(key, !receiptSourceState(key).all); return }
  expandedReceiptSources.value = expandedReceiptSources.value.includes(key)
    ? expandedReceiptSources.value.filter(value => value !== key) : [...expandedReceiptSources.value, key]
  populateManualReceipt(manualReceiptOrderNos.value)
}
function specialReceiptPaperOrder(request: SpecialRequest) {
  return { order_no: request.request_no, customer_name: request.customer_name, kind_label: specialKindLabels[request.kind],
    lines: request.lines.filter(line => Boolean(line.id)).map(line => ({ ...line, id: line.id!, required_quantity: line.quantity,
      received_quantity: line.received_quantity || '0', remaining_quantity: String(Number(line.quantity) - Number(line.received_quantity || 0)) })) }
}


function restoreReceiptFocus(event: Event) {
  event.preventDefault()
  receiptDialogTrigger.value?.focus()
}

function clearReceiptPlannedDueRange() {
  receiptDueCalendarValue.value = { start: undefined, end: undefined }
}

function clearReceiptOrderFilters() {
  receiptOrderSort.value = 'DUE_ASC'
  receiptBusinessKind.value = 'ALL'
  receiptContractKey.value = ''
  globalSearch.value = ''
  selectedCustomer.value = '全部客户'
  clearReceiptPlannedDueRange()
}

function toggleSpecialReceiptOrder(id: string) {
  setReceiptSourceSelection(`SPECIAL:${id}`, !receiptSourceState(`SPECIAL:${id}`).all)
}
function clearManualReceiptSelection() {
  manualReceiptOrderNos.value = []; manualReceiptSpecialIds.value = []
  for (const row of receiptLines) row.selectedForReceipt = false
}
watch([selectedFactoryId, specialViewerKey, customerViewScope], () => {
  stocktakeSearch.value = ''
  manualReceiptOrderNos.value = []; manualReceiptSpecialIds.value = []; pendingWarehouseSubmission = null
  expandedReceiptSources.value = []; manualReceiptDialogSources.value = []
  showReceiptDialog.value = false; currentReceipt.value = null; savingReceipt.value = false
  receiptLines.splice(0)
}, { flush: 'sync' })
function removeManualReceiptSelection(id: string) {
  if (manualReceiptOrderNos.value.includes(id)) setReceiptSourceSelection(`REGULAR:${id}`, false)
  if (manualReceiptSpecialIds.value.includes(id)) setReceiptSourceSelection(`SPECIAL:${id}`, false)
}
function toggleVisibleReceiptOrders(checked: boolean) {
  for (const request of visiblePendingSpecialOrders.value) setReceiptSourceSelection(`SPECIAL:${request.id}`, checked)
  for (const order of visibleManualReceiptOrders.value) setReceiptSourceSelection(`REGULAR:${order.order_no}`, checked)
}

function toggleReceiptOrder(orderNo: string) {
  toggleReceiptSource(`REGULAR:${orderNo}`)
}

let manualReceiptLookup = 0
const supplierReceiptFocus = shallowRef<{
  factory: string; viewer: string; shipment: string | undefined; shipmentIds: string | undefined; papers: Record<string, string[]>
} | null>(null)
const supplierReceiptEntryPapers = computed(() => {
  const focus = supplierReceiptFocus.value
  if (focus?.factory === selectedFactoryId.value && focus.viewer === specialViewerKey.value
    && route.query.tab === 'receipts' && route.query.receipt_page === 'supplier'
    && focus.shipment === route.query.shipment && focus.shipmentIds === route.query.shipment_ids) return focus.papers
  return undefined
})
watch(() => route.query, () => {
  if (!supplierReceiptEntryPapers.value) supplierReceiptFocus.value = null
})
function clearSupplierReceiptFocus() {
  supplierReceiptFocus.value = null
  void router.replace({ query: { ...route.query, shipment: undefined, shipment_ids: undefined } })
}
onBeforeUnmount(() => { manualReceiptLookup++ })
watch([selectedFactoryId, specialViewerKey, customerViewScope], () => {
  manualReceiptLookup++
  supplierReceiptFocus.value = null
})
async function openManualReceipt(orderNo = '') {
  if (!canLeaveCarton()) return
  const legacyOrder = orderRecords.value.find(order => (orderNo ? order.order_no === orderNo || order.id === orderNo : manualReceiptOrderNos.value.includes(order.order_no)) && order.split_records?.some(p => p.status !== 'CANCELLED'))
  if (legacyOrder) {
    reportActionFailure('此单仍是旧数量分配记录，请先转为独立订单，再分别登记收料。')
    void openOrderSplit(legacyOrder.order_no)
    return
  }
  if (!apiConnected.value) {
    reportActionFailure('后端未连接，不能登记正式收料，请刷新后核对连接状态。')
    return
  }
  const factory = selectedFactoryId.value
  const viewer = specialViewerKey.value
  const generation = ++manualReceiptLookup
  const sourceRoute = JSON.stringify(route.query)
  async function enterManualReceiptPage() {
    if (sourceRoute !== JSON.stringify(route.query)) return false
    if (route.query.tab !== 'receipts' || route.query.receipt_page !== 'pending' || route.query.shipment || route.query.shipment_ids) {
      const failure = await router.replace({ query: { ...route.query, factory, tab: 'receipts', receipt_page: 'pending', shipment: undefined, shipment_ids: undefined } })
      if (failure) return false
    }
    if (generation !== manualReceiptLookup || factory !== selectedFactoryId.value || viewer !== specialViewerKey.value) return false
    receiptPage.value = 'PENDING'
    return true
  }
  const regularOrders = orderNo ? [orderNo] : [...manualReceiptOrderNos.value]
  const specialOrders = orderNo ? [] : [...manualReceiptSpecialIds.value]
  const selection = orderNo ? [] : receiptLines.filter(line => line.selectedForReceipt === true)
  function matchesPaper(kind: 'REGULAR' | 'SPECIAL', order: string, lineId?: string | null) {
    if (!(kind === 'REGULAR' ? regularOrders : specialOrders).includes(order)) return false
    const papers = selection.filter(line => line.manualSourceKey === `${kind}:${order}`)
    return !papers.length || papers.some(line => line.orderLineId === lineId)
  }
  const lookupCurrent = () => generation === manualReceiptLookup && factory === selectedFactoryId.value
    && viewer === specialViewerKey.value && sourceRoute === JSON.stringify(route.query)
  const fullyReserved = !specialOrders.length && regularOrders.length > 0 && regularOrders.every(no => fullyReservedReceiptOrders.value.has(no))
  if (!fullyReserved && canReviewSupplierDeliveries.value && (regularOrders.length || specialOrders.length)) {
    try {
      const matches = new Map<string, string[]>()
      if (specialOrders.length) {
        const workspace = await cartonUnifiedDeliveriesApi.list(factory)
        if (!lookupCurrent()) return
        for (const group of workspace.items) {
          const papers = group.lines.filter(line => deliveryPaperNeedsReceipt(line) && (line.source_kind === 'SPECIAL'
            ? matchesPaper('SPECIAL', line.special_request_id || '', line.original_special_line_id)
            : group.formal && shipmentNeedsReceipt(group.formal) && matchesPaper('REGULAR', line.order_no, line.order_line_id)))
          if (papers.length) matches.set(group.id, papers.map(line => line.id))
        }
      } else {
        const workspace = await cartonSupplierPortalApi.workspace(factory, true, receiptViewScope)
        if (!lookupCurrent()) return
        for (const shipment of workspace.shipments.filter(shipmentNeedsReceipt)) {
          const papers = shipment.lines.filter(line => deliveryPaperNeedsReceipt(line) && matchesPaper('REGULAR', line.order_no, line.order_line_id))
          if (papers.length) matches.set(shipment.id, papers.map(line => line.id))
        }
      }
      if (matches.size) {
        const ids = [...matches.keys()]
        const shipment = ids.length === 1 ? ids[0] : undefined
        const shipmentIds = ids.length > 1 ? ids.join(',') : undefined
        const focus = { factory, viewer, shipment, shipmentIds, papers: Object.fromEntries(matches) }
        supplierReceiptFocus.value = focus
        showReceiptDialog.value = false
        const failure = await router.replace({ query: { ...route.query, factory, tab: 'receipts', receipt_page: 'supplier', shipment, shipment_ids: shipmentIds } })
        if (failure && supplierReceiptFocus.value === focus) supplierReceiptFocus.value = null
        if (failure || generation !== manualReceiptLookup || factory !== selectedFactoryId.value || viewer !== specialViewerKey.value) return
        receiptPage.value = 'SUPPLIER'
        actionMessage.value = matches.size === 1 ? '所选纸品在原送货单仍有待收或待更正记录，请核实本次到货。' : '所选纸品涉及多张待收送货单，请选择本次到货的原单。'
        return
      }
    } catch (error) {
      if (lookupCurrent()) reportActionFailure(getApiErrorMessage(error) || '查询供应商送货单失败，请重试后登记收料。')
      return
    }
  }
  if (!await enterManualReceiptPage()) return
  if (specialOrders.length) {
    receiptFeedbackMessage.value = ''
    populateManualReceipt(manualReceiptOrderNos.value); showReceiptDialog.value = true
    return
  }
  if (orderNo) manualReceiptSpecialIds.value = []
  const reopensCurrentSelection = !orderNo
    || (manualReceiptOrderNos.value.length === 1 && manualReceiptOrderNos.value[0] === orderNo)
  const canResumeReceipt = !currentReceipt.value || currentReceipt.value.status === 'PENDING_CONFIRMATION'
  if (reopensCurrentSelection && canResumeReceipt && receiptEntryMode.value === 'MANUAL' && (manualReceiptOrderNos.value.length || currentReceipt.value)) {
    showReceiptDialog.value = true
    return
  }
  receiptEntryMode.value = 'MANUAL'
  receiptFeedbackMessage.value = ''
  receiptPage.value = 'PENDING'
  receiptImportBatch.value = null
  receiptImportRows.value = []
  receiptBatchId.value = ''
  selectedReceiptFileName.value = ''
  const requestedOrderNos = orderNo ? [orderNo] : manualReceiptOrderNos.value
  const remainingSelection = manualReceiptOrders.value
    .filter((order) => requestedOrderNos.includes(order.order_no))
    .map((order) => order.order_no)
  manualReceiptOrderNos.value = remainingSelection.length
    ? remainingSelection
    : manualReceiptOrders.value[0]?.order_no ? [manualReceiptOrders.value[0].order_no] : []
  populateManualReceipt(manualReceiptOrderNos.value)
  if (orderNo && pendingReceiptPaperCount(`REGULAR:${orderNo}`) === 1) {
    for (const row of receiptLines) if (row.manualSourceKey === `REGULAR:${orderNo}`) row.selectedForReceipt = true
  }
  showReceiptDialog.value = true
}

function toneClass(tone: CartonTone, variant: 'badge' | 'surface' = 'badge') {
  const classes = {
    teal: variant === 'badge' ? 'bg-teal-50 text-teal-700 ring-teal-200' : 'border-teal-200 bg-teal-50 text-teal-900',
    blue: variant === 'badge' ? 'bg-blue-50 text-blue-700 ring-blue-200' : 'border-blue-200 bg-blue-50 text-blue-900',
    amber: variant === 'badge' ? 'bg-amber-50 text-amber-700 ring-amber-200' : 'border-amber-200 bg-amber-50 text-amber-900',
    red: variant === 'badge' ? 'bg-red-50 text-red-700 ring-red-200' : 'border-red-200 bg-red-50 text-red-900',
    green: variant === 'badge' ? 'bg-emerald-50 text-emerald-700 ring-emerald-200' : 'border-emerald-200 bg-emerald-50 text-emerald-900',
    slate: variant === 'badge' ? 'bg-slate-100 text-slate-600 ring-slate-200' : 'border-slate-200 bg-slate-50 text-slate-800',
  }
  return classes[tone]
}

function formatNumber(value: number) {
  return new Intl.NumberFormat('zh-CN').format(value)
}

function formatUnitsPerCarton(value: number) {
  return new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 8 }).format(Number(value || 0))
}

function calculateRequiredQuantity(unitsPerCarton: number | null | '', orderQuantity: number | null | '') {
  const normalizedUnitsPerCarton = Number(unitsPerCarton || 0)
  const normalizedOrderQuantity = Number(orderQuantity || 0)
  if (normalizedUnitsPerCarton <= 0 || normalizedOrderQuantity <= 0) return 0
  const result = normalizedOrderQuantity / normalizedUnitsPerCarton
  const nearestInteger = Math.round(result)
  return Math.abs(result - nearestInteger) < 1e-8 ? nearestInteger : Math.ceil(result)
}

function formatRequiredQuantity(unitsPerCarton: number | null | '', orderQuantity: number | null | '') {
  return new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 0 }).format(
    calculateRequiredQuantity(unitsPerCarton, orderQuantity),
  )
}

function orderRowSourceLine(order: CartonOrderRow, material: CartonMaterialLine) {
  return orderRecords.value
    .find((record) => record.order_no === order.id)
    ?.lines.find((line) => line.id === material.id)
}

function orderRowMaterialQuantity(order: CartonOrderRow, material: CartonMaterialLine) {
  const sourceLine = orderRowSourceLine(order, material)
  return sourceLine
    ? Number(sourceLine.required_quantity || 0)
    : calculateRequiredQuantity(material.unitsPerCarton, order.orderQuantity)
}

function orderRowMaterialReceivedQuantity(order: CartonOrderRow, material: CartonMaterialLine) {
  const sourceLine = orderRowSourceLine(order, material)
  if (sourceLine) return Number(sourceLine.received_quantity || 0)
  return order.status === '已完成' ? orderRowMaterialQuantity(order, material) : 0
}

function materialDisplayUnit(material: CartonMaterialLine) {
  return material.unit || (material.packagingType.includes('箱') ? '箱' : '个')
}

function orderPaperItemQuantity(order: CartonOrderRow) {
  return order.materials
    .reduce((total, material) => total + orderRowMaterialQuantity(order, material), 0)
}

function orderPaperItemReceivedQuantity(order: CartonOrderRow) {
  return order.materials
    .reduce((total, material) => total + orderRowMaterialReceivedQuantity(order, material), 0)
}

function orderPaperItemRemainingQuantity(order: CartonOrderRow) {
  return Math.max(0, orderPaperItemQuantity(order) - orderPaperItemReceivedQuantity(order))
}

function orderPaperItemProgress(order: CartonOrderRow) {
  const required = orderPaperItemQuantity(order)
  if (required <= 0) return 0
  return Math.min(100, Math.round((orderPaperItemReceivedQuantity(order) / required) * 100))
}

function orderMaterialBreakdown(order: CartonOrderRow) {
  const grouped = new Map<string, { packagingType: string; quantity: number; unit: string }>()
  for (const material of order.materials) {
    const unit = materialDisplayUnit(material)
    const key = `${material.packagingType}\u0000${unit}`
    const current = grouped.get(key) ?? { packagingType: material.packagingType, quantity: 0, unit }
    current.quantity += orderRowMaterialQuantity(order, material)
    grouped.set(key, current)
  }
  return [...grouped.values()]
}

function orderDetailSourceLine(material: CartonMaterialLine) {
  return orderDetailRecord.value?.lines.find((line) => line.id === material.id) ?? null
}

function orderDetailRequiredQuantity(material: CartonMaterialLine) {
  const sourceLine = orderDetailSourceLine(material)
  return sourceLine
    ? Number(sourceLine.required_quantity || 0)
    : calculateRequiredQuantity(material.unitsPerCarton, orderDetailRow.value?.orderQuantity ?? 0)
}

function orderDetailReceivedQuantity(material: CartonMaterialLine) {
  return Number(orderDetailSourceLine(material)?.received_quantity || 0)
}

function orderDetailRemainingQuantity(material: CartonMaterialLine) {
  const sourceLine = orderDetailSourceLine(material)
  return sourceLine
    ? Number(sourceLine.remaining_quantity || 0)
    : Math.max(0, orderDetailRequiredQuantity(material) - orderDetailReceivedQuantity(material))
}

function orderDetailProgress(material: CartonMaterialLine) {
  const required = orderDetailRequiredQuantity(material)
  if (required <= 0) return 0
  return Math.min(100, Math.round((orderDetailReceivedQuantity(material) / required) * 100))
}

function formatMoney(value: number, currency = 'CNY') {
  const normalizedCurrency = currency.trim().toUpperCase() || 'CNY'
  try {
    return new Intl.NumberFormat(normalizedCurrency === 'HKD' ? 'zh-HK' : 'zh-CN', {
      style: 'currency',
      currency: normalizedCurrency,
      currencyDisplay: 'symbol',
      minimumFractionDigits: 2,
    }).format(value)
  } catch {
    return `${normalizedCurrency} ${new Intl.NumberFormat('zh-CN', {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    }).format(value)}`
  }
}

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

function businessTodayIso() {
  return formatBusinessDate(new Date().toISOString())
}

function formatMonthDay(value?: string | null) {
  if (!value) return ''
  const match = value.match(/^\d{4}-(\d{2})-(\d{2})/)
  return match ? `${match[1]}/${match[2]}` : value
}

function dateOffsetIso(value: string, days: number) {
  const parsed = new Date(`${value}T00:00:00Z`)
  if (!Number.isFinite(parsed.getTime())) return ''
  parsed.setUTCDate(parsed.getUTCDate() + days)
  return parsed.toISOString().slice(0, 10)
}

function calendarDayDifference(fromDate: string, toDate: string) {
  const from = Date.parse(`${fromDate}T00:00:00Z`)
  const to = Date.parse(`${toDate}T00:00:00Z`)
  if (!Number.isFinite(from) || !Number.isFinite(to)) return null
  return Math.round((to - from) / 86_400_000)
}

function derivePlanDueDate(orderDate: string, customerDueDate: string, lead = DEFAULT_CARTON_SAFETY_LEAD_DAYS) {
  const leadAdjustedDate = dateOffsetIso(customerDueDate, -lead)
  if (!orderDate || !leadAdjustedDate) return ''
  return leadAdjustedDate < orderDate ? orderDate : leadAdjustedDate
}

function safetyLeadWarning(orderDate: string, customerDueDate: string, lead = DEFAULT_CARTON_SAFETY_LEAD_DAYS) {
  if (!orderDate || !customerDueDate) return ''
  const availableDays = calendarDayDifference(orderDate, customerDueDate)
  if (availableDays === null || availableDays < 0 || availableDays >= lead) return ''
  return `客户交期距下单仅 ${availableDays} 天，不足默认 ${lead} 天安全提前量；计划交期已设为下单当天，请重点跟进。`
}

watch(showOrderModal, open => { if (open && apiConnected.value) void refreshMaster() })
watch([() => orderForm.customerCode, () => orderForm.itemNo], () => { if (chosenMaster.value && (chosenMaster.value.code !== orderForm.itemNo)) chosenMaster.value = null })
const BUSINESS_IDENTIFIER_RE = /^[0-9A-Za-z\u4e00-\u9fff](?:[0-9A-Za-z\u4e00-\u9fff._/#()（）+& -]*[0-9A-Za-z\u4e00-\u9fff])?$/

function orderFormMemoryKey(factoryId = selectedFactoryId.value) {
  return `carton-order-form-memory:${factoryId}`
}

function readOrderFormMemory(): Pick<OrderFormMaterialLine, 'packagingType' | 'paperQuality' | 'specification' | 'unitsPerCarton' | 'unit'> | null {
  try {
    const raw = window.localStorage.getItem(orderFormMemoryKey())
    if (!raw) return null
    const parsed = JSON.parse(raw) as Partial<OrderFormMaterialLine>
    if (!parsed.paperQuality || !parsed.specification) return null
    return {
      packagingType: parsed.packagingType || '外箱',
      paperQuality: parsed.paperQuality,
      specification: parsed.specification,
      unitsPerCarton: Number(parsed.unitsPerCarton || 1),
      unit: parsed.unit || '个',
    }
  } catch {
    return null
  }
}

function rememberOrderFormMaterial() {
  if (orderForm.quantityBasis === 'EXPLICIT') return
  const material = orderForm.materials[0]
  if (!material?.paperQuality.trim() || !material.specification.trim()) return
  window.localStorage.setItem(orderFormMemoryKey(), JSON.stringify({
    packagingType: material.packagingType,
    paperQuality: material.paperQuality.trim(),
    specification: material.specification.trim(),
    unitsPerCarton: Number(material.unitsPerCarton),
    unit: material.unit,
  }))
}

function persistNewOrderDraft(context = activeOrderDraftContext) {
  if (suspendOrderDraft || !orderDraftSessionActive || editingOrderNo.value || !context) return true
  try {
    if (orderDraftFormFingerprint(orderForm) === blankOrderDraftFingerprint && !orderDraftCustomerQuery.value && !copiedOrderNo.value && !scheduleOrderSource.value) {
      if (hasStoredOrderDraft.value) return true
      removeOrderDraft(window.localStorage, context)
      orderDraftStatus.value = ''
    } else {
      writeOrderDraft(window.localStorage, context, {
        form: orderForm,
        customerSearchText: orderDraftCustomerQuery.value,
        copiedOrderNo: copiedOrderNo.value,
        master: chosenMaster.value ? { id: chosenMaster.value.id, revision: chosenMaster.value.revision, code: chosenMaster.value.code, factory_id: context.factoryId } : null,
        history: selectedHistoryItemSource.value,
        schedule: scheduleOrderSource.value,
        supplierDelivery: supplierOrderSource.value,
        ...(pendingOrderSubmission.value ? { submission: pendingOrderSubmission.value } : {}),
      })
      hasStoredOrderDraft.value = false
      orderDraftStatus.value = '草稿已保存在本机；关闭、离开或刷新后，点“新建纸箱订单”继续填写。'
    }
    orderDraftStorageError.value = ''
    return true
  } catch (error) {
    orderDraftStorageError.value = `本机草稿未保存：${getApiErrorMessage(error)}。请保持页面打开，或完成订单后再离开。`
    return false
  }
}

function closeOrderForm() {
  if (savingOrder.value) return
  if (!persistNewOrderDraft()) return
  hasStoredOrderDraft.value = Boolean(activeOrderDraftContext && readOrderDraft(window.localStorage, activeOrderDraftContext))
  showOrderModal.value = false
  const receiptSource = supplierReceiptReturnSource.value ?? supplierOrderSource.value
  if (receiptSource) void supplierReceivingRef.value?.resumeOrderSource?.(receiptSource)
}

function resumeNewOrderDraft() {
  if (!restoreNewOrderDraft()) return false
  hasStoredOrderDraft.value = false
  return true
}

function clearNewOrderDraft() {
  try {
    if (activeOrderDraftContext) removeOrderDraft(window.localStorage, activeOrderDraftContext)
  } catch (error) {
    orderDraftStorageError.value = `本机草稿未清空：${getApiErrorMessage(error)}`
    return
  }
  resetOrderForm(editorKind.value)
  hasStoredOrderDraft.value = false
  orderDraftSessionActive = true
}

function restoreNewOrderDraft() {
  const context = currentOrderDraftContext.value
  if (!context || !(specialEditor.value ? canCreateSpecial.value : canIssuePurchaseOrders.value)) return false
  let draft
  try { draft = readOrderDraft(window.localStorage, context) }
  catch (error) { orderDraftStorageError.value = `无法读取本机草稿：${getApiErrorMessage(error)}`; return false }
  if (!draft) return false
  suspendOrderDraft = true
  Object.assign(orderForm, { requesterName: '', workshopId: '' }, draft.form)
  if (specialEditor.value && !draft.submission && orderForm.orderQuantity === 0) orderForm.orderQuantity = ''
  orderDueDateManual.value = Boolean(draft.form.planDateManual)
  // Empty specifications have no source size to relabel. Preserve any in-flight submission.
  if (!draft.submission) {
    for (const material of orderForm.materials) {
      if (!material.dimensionUnit && !material.specification.trim()) material.dimensionUnit = newPaperDimensionUnit.value
    }
  }
  orderDraftCustomerQuery.value = draft.customerSearchText ?? ''
  copiedOrderNo.value = draft.copiedOrderNo
  chosenMaster.value = draft.master
  selectedHistoryItemSource.value = draft.history
  scheduleOrderSource.value = draft.schedule
  if (!draft.submission && draft.schedule
    && scheduleIdentifier(orderForm.contractNo) === scheduleIdentifier(draft.schedule.row.contract_no)
    && scheduleIdentifier(orderForm.itemNo) === scheduleIdentifier(draft.schedule.row.item_no)
    && scheduleIdentifier(orderForm.customerPo) === scheduleIdentifier(draft.schedule.row.source_reference)
    && scheduleIdentifier(orderForm.customerPo) !== scheduleIdentifier(draft.schedule.row.customer_po)) {
    orderForm.customerPo = scheduleCustomerPo(draft.schedule.row)
  }
  supplierOrderSource.value = draft.supplierDelivery ?? null
  pendingOrderSubmission.value = draft.submission ?? null
  // Do not automatically replace a restored product name with a history guess.
  autoFilledProductName.value = ''
  skipHistoryItemSearchFor = orderForm.itemNo.trim()
  orderDraftStatus.value = '已恢复本机草稿，请核对客户、纸品和交期后再创建订单。'
  orderDraftSessionActive = true
  suspendOrderDraft = false
  return true
}

function prepareOrderFromSource() {
  // A deliberately chosen source wins over a leftover local draft. Replace the
  // draft immediately so the clicked row is what the operator sees.
  const context = currentOrderDraftContext.value && { ...currentOrderDraftContext.value, orderKind: 'REGULAR' as const }
  let replacedDraft = false
  if (context) {
    try { replacedDraft = Boolean(readOrderDraft(window.localStorage, context)) } catch { replacedDraft = false }
    if (replacedDraft) {
      try { removeOrderDraft(window.localStorage, context) }
      catch (error) {
        orderDraftStorageError.value = `本机旧草稿无法清除：${getApiErrorMessage(error)}。请先清空草稿再载入新资料。`
        return false
      }
    }
  }
  resetOrderForm()
  hasStoredOrderDraft.value = false
  orderDraftNotice.value = replacedDraft ? '已放弃本机旧草稿，并载入本次选择的资料；原草稿未创建订单。' : ''
  orderDraftSessionActive = true
  return true
}

function orderFromSupplierDelivery(source: SupplierOrderSource) {
  if (!isSupplierOrderSource(source) || source.factoryId !== selectedFactoryId.value
    || !apiConnected.value || !canIssuePurchaseOrders.value || !canReviewSupplierDeliveries.value || savingOrder.value) {
    reportActionFailure('请先核对当前厂区、订单维护和供应商收料权限，再补建正式订单。')
    return
  }
  supplierReceiptReturnSource.value = source
  if (!prepareOrderFromSource()) return
  supplierOrderSource.value = JSON.parse(JSON.stringify(source)) as SupplierOrderSource
  orderForm.contractNo = source.contractNo
  orderForm.itemNo = source.itemNo
  orderForm.customerPo = source.customerPo
  orderForm.supplierId = source.supplierId
  orderForm.customerCode = source.customerCode && responsibleForCustomer(source.customerCode) ? source.customerCode : ''
  orderForm.quantityBasis = 'EXPLICIT'
  orderForm.orderQuantity = ''
  orderForm.materials.splice(0, orderForm.materials.length, ...source.papers.map((paper, index) => ({
    id: `FORM-DELIVERY-${index + 1}`,
    packagingType: paper.packaging_type,
    paperQuality: paper.paper_quality,
    specification: paper.specification,
    dimensionUnit: paper.dimension_unit || (/(?:inches|inch|in|英寸|[″"])\s*$/i.test(paper.specification) ? 'inch'
      : /(?:mm|毫米)\s*$/i.test(paper.specification) ? 'mm' : 'cm'),
    unitsPerCarton: '' as const,
    requiredQuantity: '' as const,
    unit: paper.unit,
    unitPrice: Number(paper.delivery_unit_price ?? paper.unit_price) || 0,
    currency: paper.currency || 'CNY',
    priceSource: 'supplier_delivery_reference',
    note: `送货单 ${source.deliveryNoteNo} 本次已送 ${paper.quantity} ${paper.unit}；总需求另行核对`,
  })))
  orderForm.note = `补录供应商送货单 ${source.deliveryNoteNo} 的正式需求；来源行 ${source.sourceLineId}。本次送货数量不代表整张订单需求。`
  showOrderModal.value = true
  persistNewOrderDraft()
}

async function continueSupplierOrder(source: SupplierOrderSource, orderNo: string) {
  const scope = selectedFactoryId.value, generation = orderFormContextGeneration
  if (source.factoryId !== scope || !canIssuePurchaseOrders.value || !canReviewSupplierDeliveries.value) {
    reportActionFailure(`订单 ${orderNo} 已保存，请核对当前厂区和岗位权限后继续；勿重新创建。`)
    return
  }
  // Create-request replay deliberately returns the first response. Read current state before continuing.
  const current = (await cartonProcurementApi.selectedOrders(scope, [orderNo])).find(order => order.order_no === orderNo)
  if (scope !== selectedFactoryId.value || generation !== orderFormContextGeneration) return
  if (!current || scheduleIdentifier(current.contract_no) !== scheduleIdentifier(source.contractNo)
    || scheduleIdentifier(current.item_no) !== scheduleIdentifier(source.itemNo)) {
    throw new Error(`订单 ${orderNo} 已保存，但当前订单未能重新核实；请查台账，勿重复创建`)
  }
  replaceOrderState(current)
  showOrderModal.value = false
  if (current.status === 'CONFIRMED') openSubmitSupplierOrder(current.order_no)
  else if (['PENDING_SUPPLIER', 'PARTIALLY_RECEIVED'].includes(current.status)) await finishSupplierOrderSource(source, current)
  else reportActionFailure(`订单 ${current.order_no} 当前状态不允许继续关联，请核对原单；勿重新创建。`)
}

async function finishSupplierOrderSource(source: SupplierOrderSource, order: CartonOrderResponse) {
  const generation = orderFormContextGeneration
  if (source.factoryId !== selectedFactoryId.value || !canReviewSupplierDeliveries.value) return
  const receiptSource = supplierReceiptReturnSource.value ?? source
  const sameSource = receiptSource.shipmentId === source.shipmentId && receiptSource.sourceLineId === source.sourceLineId
  const resumed = await supplierReceivingRef.value?.resumeOrderSource?.(receiptSource, sameSource ? order.id : undefined)
  if (generation !== orderFormContextGeneration || source.factoryId !== selectedFactoryId.value
    || supplierOrderSource.value?.sourceLineId !== source.sourceLineId) return
  if (!resumed) throw new Error(`订单 ${order.order_no} 已锁定，原送货单尚未恢复；请从原补建入口继续，勿重新创建`)
  if (activeOrderDraftContext) {
    const draft = readOrderDraft(window.localStorage, activeOrderDraftContext)
    if (draft?.supplierDelivery?.createdOrderNo === order.order_no) removeOrderDraft(window.localStorage, activeOrderDraftContext)
  }
  supplierOrderSource.value = null
  supplierReceiptReturnSource.value = null
  orderDraftSessionActive = false
  actionMessage.value = sameSource
    ? `订单 ${order.order_no} 已确认锁定；请选择本次送货对应纸品并关联，再核实实际收料。当前尚未入库。`
    : `原草稿订单 ${order.order_no} 已确认锁定；当前送货的核实草稿已恢复，原订单请在其对应送货单关联。当前尚未入库。`
}

function dueDayDelta(dueDate: string) {
  const today = Date.parse(`${businessTodayIso()}T00:00:00Z`)
  const due = Date.parse(`${dueDate}T00:00:00Z`)
  return Number.isFinite(today) && Number.isFinite(due)
    ? Math.round((due - today) / 86_400_000)
    : null
}

function orderDueReminder(order: Pick<CartonOrderRow, 'status' | 'dueDate'>): OrderDueReminder {
  if (order.status === '已完成' || order.status === '已取消') {
    return { level: 'CLOSED', label: order.status === '已完成' ? '交付已完成' : '订单已取消', days: null, priority: 5 }
  }
  const days = dueDayDelta(order.dueDate)
  if (days === null) return { level: 'INVALID', label: '交期待确认', days: null, priority: 4 }
  if (days < 0) return { level: 'OVERDUE', label: `已逾期 ${Math.abs(days)} 天`, days, priority: 0 }
  if (days === 0) return { level: 'TODAY', label: '今日交期', days, priority: 1 }
  if (days === 1) return { level: 'DUE_SOON', label: '明日交期', days, priority: 2 }
  if (days <= 3) return { level: 'DUE_SOON', label: `剩 ${days} 天`, days, priority: 2 }
  return { level: 'UPCOMING', label: `距交期 ${days} 天`, days, priority: 3 }
}

function orderTone(status: string): CartonTone {
  if (status === 'COMPLETED' || status === 'PENDING_SUPPLIER') return 'green'
  if (status === 'CONFIRMED') return 'teal'
  if (status === 'PARTIALLY_RECEIVED') return 'blue'
  if (status === 'CANCELLED') return 'red'
  if (status === 'DRAFT') return 'slate'
  return 'amber'
}

function orderStatusLabel(status: string) {
  return ({
    DRAFT: '草稿',
    PENDING_SUPPLIER: '已确认锁定',
    CONFIRMED: '待发送',
    PARTIALLY_RECEIVED: '部分收料',
    COMPLETED: '已完成',
    CANCELLED: '已取消',
  } as Record<string, string>)[status] ?? status
}

function rawOrderStatus(orderNo: string) {
  return orderRecords.value.find((order) => order.order_no === orderNo)?.status ?? ''
}

function mainLedgerKind(order: CartonOrderResponse) {
  return order.order_kind && order.order_kind !== 'REGULAR' ? order.order_kind : 'PURCHASE' as const
}

function canEditDraft(orderNo: string) {
  const row = orderRecords.value.find(order => order.order_no === orderNo)
  return canEditConfirmedOrder(orderNo) || !!(canCreateSpecial.value && row?.order_kind && row.order_kind !== 'REGULAR'
    && row.created_by === authStore.currentUser?.id && ['DRAFT', 'CONFIRMED'].includes(row.status))
}

function canEditConfirmedOrder(orderNo: string) {
  return canIssuePurchaseOrders.value && responsibleForOrder(orderNo) && ['DRAFT', 'CONFIRMED'].includes(rawOrderStatus(orderNo))
}

function canCancelUnreceivedOrder(orderNo: string) {
  const order = orderRecords.value.find(item => item.order_no === orderNo)
  return Boolean(order && canIssuePurchaseOrders.value && responsibleForOrder(orderNo)
    && ['CONFIRMED', 'PENDING_SUPPLIER'].includes(order.status)
    && order.lines.every(line => Number(line.received_quantity || 0) === 0 && pendingReceiptQuantity(line.id) === 0))
}

const replenishPositions = computed(() => {
  const ids = new Set(replenishTarget.value?.lines.map(line => line.id) || [])
  return localInventoryBalances.filter(row => row.orderLineId && ids.has(row.orderLineId) && row.balance > 0 && row.locationId)
})
function canReplenishOrder(orderNo: string) {
  return responsibleForOrder(orderNo) && canIssuePurchaseOrders.value && canWriteCartonInventory.value
    && ['PARTIALLY_RECEIVED', 'COMPLETED'].includes(rawOrderStatus(orderNo))
}
async function openReplenishOrder(orderNo: string) {
  if (!canReplenishOrder(orderNo)) return
  replenishTarget.value = orderRecords.value.find(row => row.order_no === orderNo) || null
  replenishResponsibility.value = ''; replenishReason.value = ''; replenishQuantities.value = {}; replenishError.value = ''
  const factory = selectedFactoryId.value
  try {
    const balances = await cartonProcurementApi.listInventoryBalances(factory)
    if (factory === selectedFactoryId.value && replenishTarget.value?.order_no === orderNo) {
      localInventoryBalances.splice(0, localInventoryBalances.length, ...balances.map(mapInventoryBalance))
    }
  } catch (error) {
    if (factory === selectedFactoryId.value && replenishTarget.value?.order_no === orderNo) replenishError.value = `库存读取失败：${getApiErrorMessage(error)}`
  }
}
async function submitReplenishment() {
  const order = replenishTarget.value
  if (!order || replenishing.value || !apiConnected.value) return
  if (!replenishResponsibility.value) { replenishError.value = '请选择责任方：我方问题或供应商问题。'; return }
  const positions = replenishPositions.value.filter(row => Number(replenishQuantities.value[row.id]) > 0)
  if (!positions.length || replenishPositions.value.some(row => {
    const value = Number(replenishQuantities.value[row.id] || 0)
    return !Number.isFinite(value) || value < 0 || value > row.balance
  })) { replenishError.value = '请填写至少一项补单数量，且不能超过对应仓位库存。'; return }
  const factoryId = selectedFactoryId.value
  replenishing.value = true; replenishError.value = ''
  try {
    const result = await cartonProcurementApi.replenishOrder(factoryId, order, replenishResponsibility.value, replenishReason.value.trim(), positions.map(row => ({
      order_line_id: row.orderLineId!, location_id: row.locationId!, quantity: Number(replenishQuantities.value[row.id]),
    })))
    if (selectedFactoryId.value !== factoryId) return
    replenishTarget.value = null
    await refreshAfterSavedAction(`补单 ${result.issue.document_no} 已生成并自动出库；原订单数量不变，补货到仓后在收料入库登记。采购单中可下载补单。`, factoryId)
  } catch (error) {
    if (selectedFactoryId.value === factoryId) {
      if (replenishTarget.value) replenishError.value = getApiErrorMessage(error)
      else reportActionFailure(`补单已提交，列表刷新失败：${getApiErrorMessage(error)}。请点击刷新；不要重复下单。`, 'warning')
    }
  } finally { replenishing.value = false }
}

function canDeleteOrder(orderNo: string) {
  return responsibleForOrder(orderNo) && canDeleteOrders.value && orderRecords.value.find(order => order.order_no === orderNo)?.can_delete === true
}

function showDeleteOrder(orderNo: string) {
  const order = orderRecords.value.find(item => item.order_no === orderNo)
  return !!order && ['DRAFT', 'CONFIRMED', 'CANCELLED'].includes(order.status) && canDeleteOrder(orderNo)
}

function orderDeleteHint(orderNo: string) {
  if (!responsibleForOrder(orderNo)) return '未获授权操作该客户，不能删除此订单'
  return orderRecords.value.find(order => order.order_no === orderNo)?.deletion_block_reason
    || '主管或仓管可在客户授权范围内删除符合条件的订单，删除前需确认原因'
}

function openDeleteOrder(orderNo: string) {
  if (!apiConnected.value || !canDeleteOrder(orderNo) || deletingOrders.value) return
  openOrderMoreMenu.value = ''
  deleteOrderTargets.value = []
  deleteOrderReason.value = '订单录入有误'
  deleteOrderTarget.value = orderRecords.value.find(order => order.order_no === orderNo) || null
}

async function deleteOrder() {
  const orders = deleteOrderTarget.value ? [deleteOrderTarget.value] : deleteOrderTargets.value
  if (!apiConnected.value || !orders.length || !canDeleteOrders.value || deletingOrders.value || deleteOrderReason.value.trim().length < 4) return
  if (!orders.every(order => canDeleteOrder(order.order_no))) {
    reportActionFailure('所选订单的客户授权或可删除状态已变化，请刷新后重试。')
    return
  }
  const factoryId = selectedFactoryId.value
  deletingOrders.value = true
  try {
    if (deleteOrderTarget.value) await cartonProcurementApi.deleteOrder(factoryId, orders[0]!, deleteOrderReason.value.trim())
    else await cartonProcurementApi.bulkDeleteOrders(factoryId, orders, deleteOrderReason.value.trim())
    if (selectedFactoryId.value !== factoryId) return
    deleteOrderTarget.value = null
    deleteOrderTargets.value = []
    selectedOrderNos.value = selectedOrderNos.value.filter(id => !orders.some(order => order.order_no === id))
    orderRecords.value = orderRecords.value.filter(order => !orders.some(deleted => deleted.id === order.id))
    localOrders.splice(0, localOrders.length, ...orderRecords.value.map(mapOrder))
    await refreshAfterSavedAction(`${orders.length} 张订单已删除，删除前明细已保留在操作日志。`, factoryId)
  } catch (error) {
    if (selectedFactoryId.value === factoryId) reportActionFailure(`订单未删除：${getApiErrorMessage(error)}`)
  } finally { deletingOrders.value = false }
}

function canAppendOrder(orderNo: string) {
  const status = rawOrderStatus(orderNo)
  return responsibleForOrder(orderNo) && (['DRAFT', 'CONFIRMED'].includes(status) ? canIssuePurchaseOrders.value
    : ['PENDING_SUPPLIER', 'PARTIALLY_RECEIVED', 'COMPLETED'].includes(status) && canAdjustSubmittedOrders.value)
}

function canAdjustOrderDates(orderNo: string) {
  const status = rawOrderStatus(orderNo)
  return canIssuePurchaseOrders.value && responsibleForOrder(orderNo) && (status === 'CONFIRMED' ? true
    : ['PENDING_SUPPLIER', 'PARTIALLY_RECEIVED'].includes(status) && canAdjustSubmittedOrders.value)
}

function openDateAdjustment(orderNo: string) {
  if (!canAdjustOrderDates(orderNo)) return
  const order = orderRecords.value.find(row => row.order_no === orderNo)
  if (!order) return
  dateAdjustmentOrder.value = order
  dateAdjustmentCustomerDue.value = order.customer_due_date || ''
  dateAdjustmentDue.value = order.due_date
  dateAdjustmentReason.value = '客户调整交期'
  openOrderMoreMenu.value = ''
}

async function confirmDateAdjustment() {
  const order = dateAdjustmentOrder.value
  if (!order || dateAdjustmentBusy.value) return
  const factory = selectedFactoryId.value
  if (order.factory_id !== factory || !canAdjustOrderDates(order.order_no)) return
  if (dateAdjustmentCustomerDue.value === (order.customer_due_date || '') && dateAdjustmentPlan.value === order.due_date) {
    reportActionFailure('交期没有变化，请修改日期后再保存。'); return
  }
  dateAdjustmentBusy.value = true
  let saved = false
  try {
    const updated = await cartonProcurementApi.adjustOrderDates(factory, order, dateAdjustmentReason.value.trim(),
      dateAdjustmentCustomerDue.value, dateAdjustmentManualPlan.value ? dateAdjustmentDue.value : undefined)
    saved = true
    if (factory !== selectedFactoryId.value || dateAdjustmentOrder.value !== order) return
    replaceOrderState(updated)
    dateAdjustmentOrder.value = null
    await refreshAfterSavedAction(`订单 ${updated.order_no} 交期已更新；数量保持原值。${order.status === 'CONFIRMED' ? '' : '请在采购单中生成交期变更单，由供应商重新确认。'}`, factory)
  } catch (error) {
    if (factory === selectedFactoryId.value) reportActionFailure(saved
      ? `交期已保存，页面刷新失败：${getApiErrorMessage(error)}。请刷新查看。`
      : `交期调整失败：${getApiErrorMessage(error)}`, saved ? 'warning' : 'error')
  } finally { dateAdjustmentBusy.value = false }
}

function pendingReceiptQuantity(orderLineId: string) {
  return receiptRecords.value.reduce((total, receipt) => {
    if (receipt.status !== 'PENDING_CONFIRMATION') return total
    return total + receipt.lines.reduce((lineTotal, line) => (
      line.order_line_id === orderLineId ? lineTotal + Number(line.effective_quantity || 0) : lineTotal
    ), 0)
  }, 0)
}

function maximumReducibleProductQuantity(order: CartonOrderResponse) {
  if (order.quantity_basis === 'EXPLICIT') return order.lines.reduce((sum, line) => sum + Math.max(0, Number(line.maximum_reducible_quantity ?? Number(line.required_quantity) - Number(line.received_quantity) - pendingReceiptQuantity(line.id))), 0)
  if (order.maximum_reducible_quantity !== undefined) {
    return Math.max(0, Number(order.maximum_reducible_quantity))
  }
  const protectedProductQuantity = order.lines.reduce((maximum, line) => {
    const protectedPaperQuantity = Number(line.received_quantity || 0) + pendingReceiptQuantity(line.id)
    if (protectedPaperQuantity <= 0) return maximum
    const unitsPerCarton = Number(line.usage_quantity || 0)
    return Math.max(maximum, protectedPaperQuantity * unitsPerCarton)
  }, 0)
  return Math.max(0, Number(order.product_order_quantity) - protectedProductQuantity)
}

function canReduceSubmittedOrder(orderNo: string) {
  const order = orderRecords.value.find((item) => item.order_no === orderNo)
  return Boolean(
    order
    && ['PENDING_SUPPLIER', 'PARTIALLY_RECEIVED'].includes(order.status)
    && responsibleForOrder(orderNo) && canAdjustSubmittedOrders.value
    && (maximumReducibleProductQuantity(order) > 0 || order.lines.some(line => Number(line.maximum_reducible_quantity ?? 0) > 0)),
  )
}

function canReceiveOrder(orderNo: string) {
  if (!canReviewSupplierDeliveries.value) return false
  return ['PENDING_SUPPLIER', 'PARTIALLY_RECEIVED'].includes(rawOrderStatus(orderNo))
}

function canReturnOrder(orderNo: string) {
  return canIssuePurchaseOrders.value && canWriteCartonInventory.value && responsibleForOrder(orderNo)
    && ['PARTIALLY_RECEIVED', 'COMPLETED'].includes(rawOrderStatus(orderNo))
}

function mapOrder(row: CartonOrderResponse): CartonOrderRow {
  return {
    id: row.order_no,
    orderDate: row.order_date,
    customerDueDate: row.customer_due_date,
    safetyLeadDays: row.safety_lead_days ?? DEFAULT_CARTON_SAFETY_LEAD_DAYS,
    customer: row.customer_name || '未填写',
    contractNo: row.contract_no || '未填写',
    itemNo: row.item_no || '未填写',
    rush: Boolean(row.rush),
    rushReason: row.rush_reason || '',
    rushAcknowledged: Boolean(row.rush_acknowledged),
    orderQuantity: row.product_order_quantity == null ? null : Number(row.product_order_quantity),
    materials: row.lines.map((line) => ({
      id: line.id,
      packagingType: line.packaging_type,
      paperQuality: line.paper_quality,
      specification: formatCartonSpecification(line.specification, line.dimension_unit),
      unitsPerCarton: line.usage_quantity == null ? null : Number(line.usage_quantity),
      unit: line.unit,
    })),
    dueDate: row.due_date,
    status: orderStatusLabel(row.status),
    tone: orderTone(row.status),
    note: row.note,
  }
}

function inventoryQuantity(value?: string | null) {
  return value == null || !Number.isFinite(Number(value)) ? '—' : Number(value).toLocaleString('zh-CN', { maximumFractionDigits: 4 })
}
function inventoryQuantityNotes(row?: Partial<CartonInventoryBalanceResponse>) {
  return ([['期初', row?.opening_quantity], ['调仓净额', row?.transfer_quantity], ['调整', row?.adjustment_quantity]] as const)
    .filter(([, value]) => value != null && Number(value) !== 0)
    .map(([label, value]) => `${label} ${label !== '期初' && Number(value) > 0 ? '+' : ''}${inventoryQuantity(value)} ${row?.unit || ''}`)
}

const showInventoryMoney = ref(false)
const inventoryMoneySummary = computed(() => moneyTotals(inventoryBalances.value.map(row => row.money)))
const outboundMoneySummary = computed(() => moneyTotals(inventoryBulkMode.value
  ? selectedInventoryBalances.value.map(row => estimateMoney(row.money, inventoryBulkQuantities.value[row.id] || ''))
  : [estimateMoney(selectedInventoryBalance.value?.money, inventoryOperationQuantity.value)]))

function mapMovement(row: CartonInventoryMovementResponse & { is_reversed?: boolean }) {
  const movementType = row.source_type === 'HISTORY_INVENTORY'
    ? '期初' as const
    : row.movement_type === 'INBOUND'
    ? '入库' as const
    : row.movement_type === 'OUTBOUND'
      ? '出库' as const
      : row.movement_type === 'REVERSAL'
        ? '冲销' as const
        : '调整' as const
  return {
    id: row.id,
    date: formatShanghaiMovementTime(row.occurred_at),
    returnDate: row.return_date,
    returnDateBasis: row.return_date_basis,
    isReversed: row.is_reversed,
    documentNo: row.document_no,
    customer: row.customer_name,
    poNumber: row.contract_no,
    itemNo: row.item_no,
    packagingType: row.packaging_type,
    paperQuality: row.paper_quality,
    specification: formatCartonSpecification(row.specification, inventoryOrderLines.value.get(row.order_line_id || '')?.dimension_unit),
    movementType,
    quantity: Number(row.quantity),
    balance: Number(row.balance),
    location: row.location,
    operator: row.actor_name,
    source: row.source_type === 'RECEIPT'
      ? '收料反馈'
      : row.source_type === 'HISTORY_INVENTORY'
        ? '历史库存导入'
        : [row.reason, row.workshop_name ? `领用车间：${row.workshop_name}` : ''].filter(Boolean).join('；'),
    money: row,
    rawMovementType: row.movement_type,
    sourceType: row.source_type,
    reversalOfMovementId: row.reversal_of_movement_id,
  }
}

function mapInventoryBalance(row: CartonInventoryBalanceResponse): InventoryBalanceRow {
  return {
    money: row,
    sourceRequests: row.source_requests,
    businessKinds: row.business_kinds || [row.order_line_id ? 'PURCHASE' : 'LEGACY'],
    id: row.position_key || row.inventory_key || row.order_line_id || JSON.stringify([
      row.customer_code,
      row.contract_no,
      row.item_no,
      row.packaging_type,
      row.paper_quality,
      row.specification,
      row.unit,
    ]),
    customer: row.customer_name,
    poNumber: row.contract_no,
    itemNo: row.item_no,
    packagingType: row.packaging_type,
    paperQuality: row.paper_quality,
    specification: formatCartonSpecification(row.specification, inventoryOrderLines.value.get(row.order_line_id || '')?.dimension_unit),
    unit: row.unit,
    orderLineId: row.order_line_id,
    latestMovementId: row.latest_movement_id,
    latestDocumentNo: row.latest_document_no
      || localMovements.find((movement) => movement.id === row.latest_movement_id)?.documentNo
      || '',
    balance: Number(row.balance),
    location: row.latest_location,
    date: row.latest_movement_at.replace('T', ' ').slice(0, 16),
    inboundDate: row.latest_inbound_at?.replace('T', ' ').slice(0, 16) ?? '',
    locationRevision: row.location_revision ?? 0,
    locationId: row.location_id, warehouse: row.warehouse, positionRevision: row.position_revision,
  }
}

function mapClosing(row: CartonClosingResponse) {
  const status = ({ DRAFT: '草稿', PENDING: '待核对', CONFIRMED: '已核对确认', LOCKED: '已锁账' } as Record<string, string>)[row.status] ?? row.status
  const tone: CartonTone = row.status === 'LOCKED' || row.status === 'CONFIRMED'
    ? 'green'
    : row.status === 'PENDING'
      ? 'amber'
      : 'slate'
  return {
    id: row.id,
    customer: row.customer_name,
    period: row.period,
    openingQuantity: Number(row.opening_quantity),
    inboundQuantity: Number(row.inbound_quantity),
    outboundQuantity: Number(row.outbound_quantity),
    adjustmentQuantity: Number(row.adjustment_quantity),
    endingQuantity: Number(row.ending_quantity),
    endingAmount: Number(row.ending_amount),
    currency: row.currency,
    status,
    tone,
  }
}

function mapWeeklyPreview(row: CartonImportPreviewRow, index: number): WeeklyCheckRow {
  const result = ({
    MATCHED: '已匹配',
    MISSING_ORDER: '未匹配订单',
    QUANTITY_MISMATCH: '数量差异',
    AMBIGUOUS: '待人工选择',
    REVIEW_REQUIRED: '待人工确认',
    DATE_MISMATCH: '交期差异',
  } as Record<string, string>)[row.match_status ?? ''] ?? '待核对'
  const tone: CartonTone = row.match_status === 'MATCHED'
    ? 'green'
    : row.match_status === 'MISSING_ORDER'
      ? 'blue'
      : 'amber'
  return {
    customerCode: row.schedule_customer_code,
    scheduleSection: row.schedule_section,
    scheduleChange: row.schedule_change,
    scheduleIdentity: row.schedule_identity,
    identityDuplicate: row.schedule_identity_duplicate,
    sourceSheet: row.source_sheet,
    sourceRow: row.source_row,
    manualOrdered: row.manual_ordered,
    id: `WK-${row.source_sheet ?? 'S'}-${row.source_row ?? index + 1}`,
    orderType: row.order_type,
    sourceReference: row.source_reference,
    sourceItemNo: row.source_item_no,
    splitSource: row.split_source,
    sourceLocation: row.source_sheet ? `${row.source_sheet} · 第 ${row.source_row} 行` : '',
    customerDueDate: row.customer_due_date || row.source_customer_due_date,
    dateReviewRequired: row.date_review_required,
    procurementState: ({ NEEDS_ORDER: '需要下单', ORDERED: '已下单', COMPLETED: '已完单', REVIEW: '待确认' } as Record<string, string>)[row.procurement_state ?? ''] ?? (row.template ? '待确认' : ''),
    quantityMissing: row.quantity === null || row.quantity === undefined,
    businessCustomer: row.source_customer_name,
    reference: row.reference ?? row.contract_no ?? '',
    poNumbers: row.po_numbers ?? '',
    customer: row.schedule_customer_name || (row.schedule_customer_code ? row.customer_name : '未绑定客户') || '未绑定客户',
    itemNo: row.item_no ?? '',
    productName: row.product_name ?? '',
    quantity: Number(row.quantity ?? 0),
    cartonRule: row.carton_rule ?? '',
    inspectionWindow: row.inspection_window || row.source_inspection_window || '',
    result,
    tone,
    linkedOrder: row.order_no ?? '—',
    suggestion: row.suggestion ?? '请人工复核',
  }
}

function mapException(row: CartonExceptionResponse): CartonExceptionRow {
  const tone: CartonTone = row.severity === 'HIGH' ? 'red' : row.severity === 'MEDIUM' ? 'amber' : 'blue'
  const status = ({ OPEN: '待处理', IN_PROGRESS: '处理中', RESOLVED: '已解决', CLOSED: '已关闭' } as Record<string, string>)[row.status] ?? row.status
  return {
    id: row.exception_no,
    customer: row.customer_name || '待识别客户',
    type: ({
      MISSING_ORDER: '未匹配订单',
      SCHEDULE_NEW_ORDER: '业务新加单',
      SCHEDULE_CANCELLED: '业务退单',
      SCHEDULE_CANCELLED_AFTER_ORDER: '已下单后退单',
      RECEIPT_UNMATCHED: '收料未匹配',
      QUANTITY_MISMATCH: '数量差异',
      SCHEDULE_DATE_MISMATCH: '业务交期差异',
      SCHEDULE_REVIEW_REQUIRED: row.source_type === 'DELIVERY_NOTE' ? '收料待确认' : '业务明细待确认',
      RECEIPT_REVIEW_REQUIRED: '收料待确认',
      AMBIGUOUS_MATCH: '匹配不唯一',
      ORDER_APPENDED: '追加订单复核提醒',
      INSPECTION_ORDER_MISSING: '查货合同漏单',
      INSPECTION_ORDER_AMBIGUOUS: '查货订单待关联',
      INSPECTION_DATE_INVALID: '验货日期待补充',
      INSPECTION_DELIVERY_OVERDUE: '纸箱交货逾期',
      INSPECTION_DELIVERY_DUE: '纸箱交货临近',
      INSPECTION_DELIVERY_REMINDER: '纸箱提前交货提醒',
      STOCKTAKE_REVIEW: '盘点差异复核',
    } as Record<string, string>)[row.category] ?? row.category,
    title: row.source_type === 'DELIVERY_NOTE' && row.category === 'SCHEDULE_REVIEW_REQUIRED'
      ? '送货明细待人工确认'
      : row.title,
    detail: [row.contract_no, row.item_no, row.description].filter(Boolean).join(' · '),
    owner: row.owner_department,
    deadline: `创建于 ${row.created_at.replace('T', ' ').slice(0, 16)}`,
    status,
    tone: row.status === 'CLOSED' ? 'slate' : tone,
  }
}

const importedDeliveryNumbers = computed(() => [...new Set(receiptImportRows.value.map(row => row.delivery_note_no).filter((value): value is string => Boolean(value)))])

function applyReceiptImport(batch: CartonImportBatchResponse, requestedDeliveryNo?: string) {
  const preserveAcceptanceDate = receiptBatchId.value === batch.id && !currentReceipt.value
  const rows = batch.parse_summary.rows ?? []
  receiptEntryMode.value = 'IMPORT'
  receiptFeedbackMessage.value = ''
  receiptPage.value = 'SUPPLIER'
  manualReceiptOrderNos.value = []
  receiptImportBatch.value = batch
  receiptImportRows.value = rows
  const matched = rows.filter((row) => row.match_status === 'MATCHED' && row.order_line_id)
  const deliveryNumbers = [...new Set(rows.map((row) => row.delivery_note_no).filter(Boolean))] as string[]
  const selectedDeliveryNo = (requestedDeliveryNo && deliveryNumbers.includes(requestedDeliveryNo) ? requestedDeliveryNo : deliveryNumbers[0])
    ?? batch.parse_summary.document?.delivery_note_no
    ?? `IMPORT-${batch.id.slice(-8).toUpperCase()}`
  const selectedRows = matched.filter((row) => !row.delivery_note_no || row.delivery_note_no === selectedDeliveryNo)
  receiptLines.splice(0, receiptLines.length, ...selectedRows.map((row, index) => ({
    id: receiptImportLineId(batch.id, row, index),
    orderNo: `${row.order_no ?? ''} · ${row.contract_no ?? ''}-${row.item_no ?? ''}`,
    description: `${row.packaging_type ?? '待复核'} ${row.paper_quality ?? ''}`.trim(),
    specification: row.specification ?? '',
    deliveryQuantity: Number(row.delivered_quantity ?? 0),
    unitPrice: Number(row.template === 'dongkang-delivery'
      ? (Number(row.unit_price) > 0 && (row.order_currency ?? 'CNY').toUpperCase() === 'CNY' ? row.unit_price : (row.order_unit_price ?? 0))
      : (row.unit_price ?? 0)),
    deliveryUnitPrice: row.template === 'dongkang-delivery' ? Number(row.unit_price ?? 0) : undefined,
    orderUnitPrice: row.template === 'dongkang-delivery' ? Number(row.order_unit_price ?? 0) : undefined,
    receivedQuantity: 0,
    selectedForReceipt: false,
    damagedQuantity: 0,
    rejectedQuantity: 0,
    unusableQuantity: 0,
    sourceType: 'FORMAL_ORDER' as const,
    orderLineId: row.order_line_id ?? '',
    customerCode: row.customer_code ?? '',
    contractNo: row.contract_no ?? row.reference ?? '',
    itemNo: row.item_no ?? '',
    packagingType: row.packaging_type ?? '',
    paperQuality: row.paper_quality ?? '',
    unit: row.unit ?? '个',
    currency: row.order_currency ?? 'CNY',
    location: row.location ?? '',
    sourceLabel: `${row.source_sheet ?? 'OCR'} 第 ${row.source_row ?? index + 1} 行`,
    remainingQuantity: 0,
  })))
  if (!preserveAcceptanceDate) receiptAcceptanceDate.value = businessTodayIso()
  receiptBatchId.value = batch.id
  receiptDeliveryNoteNo.value = selectedDeliveryNo
  receiptDeliveryDate.value = selectedRows.find((row) => row.delivery_date)?.delivery_date
    ?? batch.parse_summary.document?.delivery_date
    ?? businessTodayIso()
  legacyReceiptCorrection.value = null; currentReceipt.value = null
  const extraDocuments = Math.max(0, deliveryNumbers.length - 1)
  actionMessage.value = `送货单识别完成：共 ${batch.parse_summary.row_count ?? rows.length} 行，已匹配 ${batch.parse_summary.matched_count ?? matched.length} 行，${batch.parse_summary.issue_count ?? 0} 行需要人工处理。${extraDocuments ? `本次还包含 ${extraDocuments} 张其他送货单，可切换单号逐张核实。` : ''}`
}

function scheduleSectionLabel(section: WeeklyCheckRow['scheduleSection']) {
  return ({ PENDING: '待下单', SHIPPED: '已送货', CANCELLED: '退单' } as Record<string, string>)[section ?? ''] ?? '待确认'
}

function scheduleChangeLabel(change: string | undefined) {
  return ({ BASELINE: '首次记录', UNCHANGED: '无变化', MODIFIED: '需求有变', NEW: '新加单', CANCELLED: '新增退单', CANCELLED_AFTER_ORDER: '已下单后退单', SHIPPED: '转已送货', REOPENED: '退单恢复', REVIEW_REQUIRED: '身份待核', NOT_TRACKED: '非正单待核' } as Record<string, string>)[change ?? ''] ?? '—'
}

function scheduleIsMarked(row: WeeklyCheckRow) {
  return row.scheduleIdentity
    ? (scheduleMarkRecords.value[row.scheduleIdentity]?.marked ?? row.manualOrdered ?? false)
    : false
}

function scheduleSourceIsMarked(row: CartonImportPreviewRow) {
  return row.schedule_identity ? (scheduleMarkRecords.value[row.schedule_identity]?.marked ?? row.manual_ordered ?? false) : false
}

function scheduleMarkNeedsReview(row: WeeklyCheckRow) {
  const source = scheduleSourceRow(row)
  return Boolean(source && scheduleMarkChanges(source, scheduleMarkState(source, scheduleMarkRecords.value)).length)
}

function scheduleMarkReviewDetail(row: WeeklyCheckRow) {
  const source = scheduleSourceRow(row)
  if (!source) return '来源待核实'
  const mark = scheduleMarkState(source, scheduleMarkRecords.value)
  const changed = scheduleMarkChanges(source, mark)
  if (changed.includes('退单')) return '新排期已退单，请核对供应商和在途数量。'
  const frozen = effectiveMarkSnapshot(mark)
  if (!frozen) return '原下单依据待核实，请先核对原采购记录与供应商。'
  const current = scheduleDemandSnapshot(source)
  const fields = { quantity: '数量', carton_rule: '装箱', inspection_window: '验货日期', customer_due_date: '客户交期' }
  return (Object.keys(fields) as Array<keyof typeof fields>).filter(key => changed.includes(fields[key]))
    .map(key => `${key === 'quantity' ? '产品数量' : fields[key]}：${frozen[key] || '未填'} → ${current[key] || '未填'}`).join('；')
}

function canReviewScheduleRow(row: WeeklyCheckRow) {
  const source = scheduleSourceRow(row)
  const decision = scheduleMarkRecords.value[row.scheduleIdentity || '']?.decision
  return Boolean(source && row.scheduleIdentity && row.sourceSheet && row.sourceRow && decision?.changes.length
    && decision.review_fields?.length && decision.review_fingerprint && decision.batch_id === selectedWeeklyBatchId.value
    && (decision.order_id || row.scheduleSection === 'CANCELLED') && !scheduleMatchUncertain(source)
    && canUndoScheduleImport.value && responsibleForCustomer(source.schedule_customer_code || source.customer_code || '') && source.can_operate_source !== false
    && apiConnected.value && !importDetailLoading.value && !importDetailError.value
    && !scheduleEvidenceLoading.value && !scheduleEvidenceError.value && !pageReadErrors.value['排期关联订单与处理标记'])
}
function openInspectionReviews(rows: WeeklyCheckRow[], event: Event) {
  if (inspectionReview.value || scheduleMarkBusy.value || !rows.length || rows.length > SCHEDULE_BATCH_LIMIT || !rows.every(canReviewScheduleRow)) return
  inspectionReviewTrigger = event.currentTarget instanceof HTMLElement ? event.currentTarget : null
  inspectionReview.value = { batchId: selectedWeeklyBatchId.value, rows: rows.map(row => {
    const source = scheduleSourceRow(row)!
    const identity = row.scheduleIdentity!
    const decision = scheduleMarkRecords.value[identity]!.decision!
    return { id: row.id, identity, sourceSheet: row.sourceSheet!, sourceRow: row.sourceRow!, reference: row.reference,
      itemNo: row.itemNo, orderNo: decision.inspection_review?.order_no || scheduleOrdersById.value.get(decision.order_id)?.order_no || '',
      decision, customer: source.schedule_customer_code || source.customer_code || '', canRush: false, canAdjust: false }
  }) }
}
async function reviewPlacedChange(row: WeeklyCheckRow, event: Event) {
  const factory = selectedFactoryId.value, batch = selectedWeeklyBatchId.value
  if (!canUndoScheduleImport.value || !apiConnected.value || scheduleMarkBusy.value || !row.sourceSheet || !row.sourceRow) return
  if (huakangSchedule.value) {
    openInspectionReviews([row], event)
    return
  }
  scheduleMarkBusy.value = row.id
  try {
    const decision = scheduleMarkRecords.value[row.scheduleIdentity || '']?.decision
    await cartonProcurementApi.reviewScheduleChange(factory, batch, row.sourceSheet, row.sourceRow, undefined, decision?.manual_review_fingerprint)
    if (factory === selectedFactoryId.value && batch === selectedWeeklyBatchId.value) await loadBackendData(factory, { supersede: true })
  } catch (error) {
    actionMessage.value = getApiErrorMessage(error)
  } finally { scheduleMarkBusy.value = '' }
}

async function closeInspectionReview(message?: string, completedIds: string[] = []) {
  const trigger = inspectionReviewTrigger
  const factory = selectedFactoryId.value
  const viewer = specialViewerKey.value
  const completed = new Set(completedIds.filter(id => inspectionReview.value?.rows.some(row => row.id === id)))
  selectedScheduleRowIds.value = selectedScheduleRowIds.value.filter(id => !completed.has(id))
  inspectionReviewTrigger = null
  inspectionReview.value = null
  if (message) {
    await refreshAfterSavedAction(message, factory)
  }
  await nextTick()
  if (factory !== selectedFactoryId.value || viewer !== specialViewerKey.value || activeTab.value !== 'weekly-check') return
  if (trigger?.isConnected) trigger.focus()
  else document.querySelector<HTMLButtonElement>('button[aria-label="当前需处理"]')?.focus()
}

function scheduleFilterDate(row: WeeklyCheckRow) {
  const source = scheduleSourceRow(row)
  const value = scheduleDateField.value === 'CUSTOMER_DUE'
    ? source?.customer_due_date || row.customerDueDate || '' : source?.inspection_window || row.inspectionWindow || ''
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return ''
  const parsed = new Date(`${value}T00:00:00Z`)
  return Number.isFinite(parsed.getTime()) && parsed.toISOString().slice(0, 10) === value ? value : ''
}

function scheduleOrderCategory(row: WeeklyCheckRow): ScheduleOrderCategory {
  const source = scheduleSourceRow(row)
  const orders = source ? scheduleOrdersForSource(source) : []
  const splitOnly = source && !scheduleIsMarked(row) && scheduleSplitsForSource(source).some(link => link.plan.status === 'PENDING_WAREHOUSE')
    && !orders.some(order => scheduleIdentifier(order.contract_no) === scheduleIdentifier(source.contract_no))
  if (splitOnly) return 'REVIEW'
  if (source && scheduleMarkRecords.value[source.schedule_identity || '']?.decision?.order_id && orders.length <= 1) return orders[0]?.status === 'COMPLETED' ? 'COMPLETED' : 'ORDERED'
  if (orders.length > 1) return 'REVIEW'
  if (source && !orders.length && scheduleQuantityReview(source).length) return 'REVIEW'
  if (orders[0]?.status === 'COMPLETED') return 'COMPLETED'
  if (orders[0] && ['DRAFT', 'CONFIRMED'].includes(orders[0].status)) return 'CREATED'
  if (orders.length || scheduleIsMarked(row)) return 'ORDERED'
  const reminder = source ? currentScheduleReminder(source) : null
  if (reminder && ['WAIT', 'DUE_SOON', 'DUE_TODAY', 'OVERDUE'].includes(reminder.state)) return 'UNPLACED'
  if (row.dateReviewRequired || row.scheduleChange === 'REVIEW_REQUIRED' || row.procurementState === '待确认') return 'REVIEW'
  if (!['正单', '正式PO', '加单', '改单'].includes(row.orderType || '') && source?.template === 'unified-item') return 'REVIEW'
  if (row.procurementState === '已下单') return 'ORDERED'
  if (row.procurementState === '已完单') return 'COMPLETED'
  return 'UNPLACED'
}

function scheduleChangeMatches(row: WeeklyCheckRow) {
  const change = scheduleChangeFilter.value
  if (change === 'ALL') return true
  if (change === 'NEW') return scheduleShowsNewOrder(row)
  if (change === 'QUANTITY_INCREASE' || change === 'QUANTITY_DECREASE') {
    const source = scheduleSourceRow(row), orders = source ? scheduleOrdersForSource(source) : []
    const orderQuantity = Number(orders[0]?.product_order_quantity)
    if (orders.length !== 1 || !orderQuantity) return false
    return change === 'QUANTITY_INCREASE' ? row.quantity > orderQuantity : row.quantity < orderQuantity
  }
  if (change === 'CANCELLED') return ['CANCELLED', 'CANCELLED_AFTER_ORDER'].includes(row.scheduleChange || '')
  if (change === 'REVIEW') return scheduleMarkNeedsReview(row) || row.dateReviewRequired || row.scheduleChange === 'REVIEW_REQUIRED' || ['待人工确认', '待人工选择'].includes(row.result)
  if (change === 'UNCHANGED') return ['BASELINE', 'UNCHANGED'].includes(row.scheduleChange || '')
  return row.scheduleChange === change
}

function selectScheduleCustomer(code: string) {
  if (scheduleCustomer.value === code) return
  scheduleOrderTypeFilter.value = 'ALL'
  scheduleCustomer.value = code
  activeWeeklyBatch.value = null; selectedWeeklyBatchId.value = ''; selectedWeeklyFileName.value = ''; selectedScheduleRowIds.value = []
  localWeeklyChecks.splice(0)
  reloadScheduleSelection(true)
}

function reloadScheduleSelection(restoreSchedule: boolean) {
  if (backendLoading.value || !apiConnected.value) {
    void loadBackendData(selectedFactoryId.value, { supersede: true, restoreSchedule })
  } else void loadScheduleHistory(restoreSchedule).catch(() => {})
}

function scheduleSourceForMark(row: WeeklyCheckRow, batchId: string) {
  if (batchId === selectedWeeklyBatchId.value) return scheduleSourceRow(row)
  return weeklyImportHistory.value.find(batch => batch.id === batchId)?.parse_summary.rows
    ?.find(source => source.source_sheet === row.sourceSheet && source.source_row === row.sourceRow)
}

function scheduleHasFormalOrder(source?: CartonImportPreviewRow) {
  if (!source) return false
  const state = scheduleMarkRecords.value[source.schedule_identity || '']
  if (selectedFactoryId.value === 'huakang-a' && state?.decision?.order_id
      && (!source.schedule_batch_id || source.schedule_batch_id === state.decision.batch_id)) return true
  if (state?.matching_order_ids?.some(id => state.explicit_order_ids?.includes(id))) return true
  const splits = scheduleSplitsForSource(source)
  if (splits.length) {
    if (splits.length !== 1 || state?.matching_order_ids?.length || state?.ambiguous_order_ids?.length) return false
    const { plan, target } = splits[0]!
    const key = JSON.stringify([plan.customer_code, scheduleIdentifier(target.contract_no), scheduleIdentifier(plan.item_no)])
    const po = source.source_reference || source.customer_po
    return !(scheduleOrderIndex.value.get(key) ?? []).some(order => !po || scheduleIdentifier(order.customer_po) === scheduleIdentifier(po))
  }
  return Boolean(state?.matching_order_ids?.length || scheduleOrdersForSource(source).length === 1)
}

function canMarkScheduleRow(row: WeeklyCheckRow, batchId = selectedWeeklyBatchId.value, marked = true) {
  const source = scheduleSourceForMark(row, batchId)
  return apiConnected.value && !importDetailError.value && !importDetailLoading.value && canUndoScheduleImport.value
    && Boolean(source) && !scheduleHasFormalOrder(source)
    && (!huakangSchedule.value || source && responsibleForCustomer(source.schedule_customer_code || source.customer_code || '')
      && (!marked || !scheduleMatchUncertain(source)))
    && (!marked || !source?.schedule_identity_duplicate && source?.can_operate_source !== false && !scheduleEvidenceLoading.value && !scheduleEvidenceError.value
      && !pageReadErrors.value['排期关联订单与处理标记'])
    && (activeWeeklyBatch.value?.id === batchId && activeWeeklyBatch.value?.status !== 'REJECTED'
      || weeklyImportHistory.value.some(batch => batch.id === batchId && batch.status !== 'REJECTED'))
    && row.scheduleSection === 'PENDING' && Boolean(row.scheduleIdentity && row.sourceSheet && row.sourceRow)
    && ['正单', '正式PO', '加单', '改单'].includes(row.orderType || '')
    && !row.quantityMissing && row.quantity > 0
    && (row.scheduleChange !== 'REVIEW_REQUIRED' || row.identityDuplicate)
}
function canBulkMarkScheduleRow(row: WeeklyCheckRow) {
  if (!canMarkScheduleRow(row)) return false
  if (!huakangSchedule.value) return true
  const source = scheduleSourceRow(row)!
  return !scheduleIsMarked(row) && !scheduleMarkNeedsReview(row) && !scheduleSplitsForSource(source).length
    && (!latestCustomerWeeklyBatchId.value || latestCustomerWeeklyBatchId.value === selectedWeeklyBatchId.value)
}

function toggleScheduleSelection(row: WeeklyCheckRow) {
  if (scheduleMarkBusy.value) return
  if (selectedScheduleRowIds.value.includes(row.id)) {
    selectedScheduleRowIds.value = selectedScheduleRowIds.value.filter(id => id !== row.id)
    return
  }
  if (!canSelectScheduleRow(row)) return
  selectedScheduleRowIds.value = [...selectedScheduleRowIds.value, row.id]
}
function toggleScheduleRowClick(row: WeeklyCheckRow, event: MouseEvent) {
  if (!huakangSchedule.value || event.defaultPrevented || event.button !== 0 || !(event.target instanceof Element)) return
  const control = event.target.closest('button, a, input, select, textarea, label, details, [role="button"], [contenteditable], [tabindex]')
  if (control && event.currentTarget instanceof Element && event.currentTarget.contains(control)) return
  if (window.getSelection()?.isCollapsed === false) return
  toggleScheduleSelection(row)
}

function scheduleBatchSource(row: WeeklyCheckRow) {
  const source = scheduleSourceRow(row)
  if (!source) return undefined
  const customer = activeWeeklyBatch.value?.parse_summary.schedule_customer
  return { ...source, customer_code: source.schedule_customer_code || source.customer_code || customer?.customer_code || '', customer_name: source.schedule_customer_name || source.customer_name || customer?.customer_name || '' }
}
function scheduleBatchBlockedReason(row: WeeklyCheckRow) {
  const source = scheduleBatchSource(row)
  if (!source) return '找不到原排期行'
  if (source.can_operate_source === false) return '来源资料需要先核对'
  if (pageReadErrors.value['排期关联订单与处理标记']) return '关联订单或处理标记读取失败，请先重试'
  if (scheduleMarkRecords.value[source.schedule_identity || '']?.ambiguous_order_ids?.length) return 'SO 或 PO 匹配多个订单，请先核对'
  if (huakangSchedule.value && (scheduleMatchUncertain(source) || scheduleHasFormalOrder(source))) return '请先核对关联订单'
  if (scheduleOrdersForSource(source).length || scheduleSplitsForSource(source).length) return '已有关联订单或拆分记录，请从原订单办理'
  if (scheduleIsMarked(row) || scheduleMarkNeedsReview(row)) return '人工已下单标记需核对'
  return batchSourceError(source) || (scheduleOrderActionDisabled(row) ? '下单权限或来源匹配待核对' : '')
}
function canSelectScheduleRow(row: WeeklyCheckRow) {
  if (huakangSchedule.value && canReviewScheduleRow(row)) return true
  if (huakangSchedule.value && scheduleIsMarked(row)) return false
  return canBulkMarkScheduleRow(row) || batchCandidates.value.byRow.has(row.id)
}
function openScheduleBatch(event?: Event) {
  if (!canIssuePurchaseOrders.value || scheduleBatchDisabled.value) return
  if (event?.currentTarget instanceof HTMLElement) scheduleBatchOpener = event.currentTarget
  if (scheduleNeedsVerification.value) {
    resumeScheduleBatch(event)
  } else if (!selectedScheduleRows.value.length) {
    showScheduleGroups(event)
  } else if (selectedBatchGroup.value) {
    startPickedScheduleBatch(selectedBatchGroup.value.key, batchSelectionRows.value.map(row => row.id))
  }
}
function resumeScheduleBatch(event?: Event, rawDraft?: string | null) {
  if (!canIssuePurchaseOrders.value || scheduleBatchBusy.value || (!savedScheduleDraft.value && !scheduleNeedsVerification.value)) return
  if (event?.currentTarget instanceof HTMLElement) scheduleBatchOpener = event.currentTarget
  const draft = savedScheduleDraft.value
  const pending = pendingScheduleBatches.get(`schedule:${batchIdentityKey.value}:${selectedFactoryId.value}`)
  scheduleBatchSelection.value = huakangSchedule.value || showScheduleSummary.value ? draft?.attempt?.preview ?? pending?.preview ?? draft?.preview ?? [] : []
  expectedScheduleDraft.value = rawDraft
  scheduleBatchOpen.value = true
}
async function scheduleBatchSaved(orders: ScheduleBatchResult[]) {
  if (huakangSchedule.value) {
    const completed = new Set(scheduleBatchSelection.value.map(scheduleSourceKey))
    const ids = new Set(localWeeklyChecks.filter(row => completed.has(
      JSON.stringify([selectedWeeklyBatchId.value, row.sourceSheet, row.sourceRow]))).map(row => row.id))
    selectedScheduleRowIds.value = selectedScheduleRowIds.value.filter(id => !ids.has(id))
  } else selectedScheduleRowIds.value = []
  for (const order of orders) replaceOrderState(order, { refreshSchedule: false })
  const warnings = orders.filter(order => order.planned_due_warning).length
  actionMessage.value = `已分别创建 ${orders.length} 张待发送订单。${warnings ? `其中 ${warnings} 张需重点核对计划交期。` : ''}请核对后从订单台账发送供应商。`
  await refreshScheduleEvidence({ includeMarks: true })
}

function restoreScheduleBatchFocus(event: Event) {
  if (activeTab.value !== 'weekly-check' || weeklyCheckMode.value !== 'ORDER_GAP' || showScheduleSummary.value) return
  event.preventDefault()
  void nextTick(() => {
    if (schedulePickerOpen.value || scheduleBatchPicker.value || draftChoice.value || scheduleBatchOpen.value) return
    if (scheduleBatchOpener?.isConnected && !scheduleBatchOpener.matches(':disabled')) scheduleBatchOpener.focus()
    else scheduleBatchButton.value?.focus()
  })
}
function closeBatchStepFocus(event: Event) {
  if (schedulePickerOpen.value || scheduleBatchPicker.value || draftChoice.value || scheduleBatchOpen.value) event.preventDefault()
  else restoreScheduleBatchFocus(event)
}

function toggleVisibleScheduleSelection(event: Event) {
  if (scheduleMarkBusy.value) return
  const ids = new Set(selectableVisibleScheduleRows.value.map(row => row.id))
  selectedScheduleRowIds.value = allVisibleScheduleRowsSelected.value
    ? selectedScheduleRowIds.value.filter(id => !ids.has(id)) : [...new Set([...selectedScheduleRowIds.value, ...ids])]
  const checkbox = event.currentTarget as HTMLInputElement
  checkbox.checked = allVisibleScheduleRowsSelected.value
}

function applySavedScheduleMark(existing: CartonScheduleOrderMark | undefined,
  saved: { marked: boolean; demand_snapshot: CartonScheduleOrderMark['demand_snapshot'] }): CartonScheduleOrderMark {
  return { ...existing, marked: saved.marked, demand_snapshot: saved.demand_snapshot, effective_snapshot: undefined,
    decision: undefined, review_required: false, actor: '', updated_at: '' }
}

async function markScheduleRows(rows: WeeklyCheckRow[], batchId = selectedWeeklyBatchId.value, reason?: string, marked = true, reviewed = false) {
  if (!rows.length || rows.length > 100 || scheduleMarkBusy.value || !rows.every(row => canMarkScheduleRow(row, batchId, marked))) return
  if (marked && !reviewed && !reason && rows.some(scheduleMarkNeedsReview)) {
    scheduleMarkReason.value = ''; scheduleMarkReview.value = { rows, batchId, single: false }; return
  }
  const factoryId = selectedFactoryId.value
  const generation = ++scheduleMarkGeneration
  scheduleMarkBusy.value = 'BULK'
  try {
    const sources = rows.map(row => ({ source_sheet: row.sourceSheet!, source_row: row.sourceRow! }))
    const result = reason ? await cartonProcurementApi.setScheduleOrderMarks(factoryId, batchId, sources, marked, reason)
      : await cartonProcurementApi.setScheduleOrderMarks(factoryId, batchId, sources, marked)
    if (factoryId !== selectedFactoryId.value || generation !== scheduleMarkGeneration) return
    const marks = { ...scheduleMarkRecords.value }
    for (const item of result.items) marks[item.identity] = applySavedScheduleMark(marks[item.identity], item)
    scheduleMarkRecords.value = marks
    scheduleMarkReview.value = null; scheduleMarkReason.value = ''
    if (batchId === selectedWeeklyBatchId.value) {
      const saved = new Set(result.items.map(item => item.identity))
      selectedScheduleRowIds.value = huakangSchedule.value
        ? selectedScheduleRows.value.filter(row => !saved.has(row.scheduleIdentity || '')).map(row => row.id) : []
    }
    actionMessage.value = marked ? `已按本次核对的数量、装箱和日期标记 ${result.items.length} 条排期为“已下单”；后续需求变化或退单仍会提醒核实。`
      : `已移除 ${result.items.length} 条排期的人工已下单标记，请继续核对并安排需求。`
    if (usesDashboardWorkspace.value) await loadBackendData(factoryId, { dashboardOnly: true, forceDashboard: true })
  } catch (error) {
    if (factoryId === selectedFactoryId.value && generation === scheduleMarkGeneration) {
      if (huakangSchedule.value) {
        reportActionFailure(`未能确认下单标记结果：${getApiErrorMessage(error)}。请核对刷新后的状态。`)
        await refreshScheduleEvidence({ includeMarks: true })
      } else reportActionFailure(`已下单标记未保存：${getApiErrorMessage(error)}`)
    }
  } finally {
    if (generation === scheduleMarkGeneration) scheduleMarkBusy.value = ''
  }
}

async function toggleScheduleMark(row: WeeklyCheckRow, reason?: string, reviewed = false) {
  const needsReview = manualScheduleReview(row)
  const marked = needsReview || !scheduleIsMarked(row)
  if (!canMarkScheduleRow(row, selectedWeeklyBatchId.value, marked) || scheduleMarkBusy.value) return
  if (needsReview && !reviewed && !reason) { scheduleMarkReason.value = ''; scheduleMarkReview.value = { rows: [row], batchId: selectedWeeklyBatchId.value, single: true }; return }
  const factoryId = selectedFactoryId.value
  const generation = ++scheduleMarkGeneration
  scheduleMarkBusy.value = row.scheduleIdentity!
  try {
    const response = reason ? await cartonProcurementApi.setScheduleOrderMark(factoryId, selectedWeeklyBatchId.value, row.sourceSheet!, row.sourceRow!, marked, reason)
      : await cartonProcurementApi.setScheduleOrderMark(factoryId, selectedWeeklyBatchId.value, row.sourceSheet!, row.sourceRow!, marked)
    if (factoryId !== selectedFactoryId.value || generation !== scheduleMarkGeneration) return
    scheduleMarkRecords.value = { ...scheduleMarkRecords.value, [response.identity]: applySavedScheduleMark(scheduleMarkRecords.value[response.identity], response) }
    if (huakangSchedule.value) selectedScheduleRowIds.value = selectedScheduleRowIds.value.filter(id => id !== row.id)
    scheduleMarkReview.value = null; scheduleMarkReason.value = ''
    actionMessage.value = `${row.customer} · ${row.reference} · ${row.itemNo} 已${response.marked ? '标记' : '取消标记'}“已下单”。后续排期会沿用此记录。`
  } catch (error) {
    if (factoryId === selectedFactoryId.value && generation === scheduleMarkGeneration) reportActionFailure(`已下单标记未保存：${getApiErrorMessage(error)}`)
  } finally { if (generation === scheduleMarkGeneration) scheduleMarkBusy.value = '' }
}
function manualScheduleReview(row: WeeklyCheckRow) {
  const source = scheduleSourceRow(row)
  return scheduleMarkNeedsReview(row) && (!huakangSchedule.value || !source || !scheduleMatchUncertain(source))
}

async function confirmScheduleMarkReview(marked = true) {
  const review = scheduleMarkReview.value, reason = scheduleMarkReason.value.trim()
  if (!review || scheduleMarkBusy.value) return
  if (marked && review.single && review.rows[0]) await toggleScheduleMark(review.rows[0], reason, true)
  else await markScheduleRows(review.rows, review.batchId, reason, marked, true)
}

function selectImportedDeliveryNote(noteNo: string) {
  if (!receiptImportBatch.value || noteNo === receiptDeliveryNoteNo.value) return
  if (receiptLines.some(row => row.selectedForReceipt) && !window.confirm('切换送货单会清除当前未提交的验收勾选，确定继续吗？')) return
  applyReceiptImport(receiptImportBatch.value, noteNo)
  showReceiptDialog.value = false
}

function selectAllImportedArrival() {
  if (receiptEntryMode.value !== 'IMPORT' || currentReceipt.value || savingReceipt.value) return
  for (const row of receiptLines) {
    row.selectedForReceipt = Number(row.deliveryQuantity) > 0
    row.receivedQuantity = row.selectedForReceipt ? Number(row.deliveryQuantity) : 0
  }
}

function receiptImportLineId(batchId: string, row: CartonImportPreviewRow, index: number) {
  return `${batchId}-${row.source_sheet ?? 'ROW'}-${row.source_row ?? index + 1}`
}

function receiptImportRowAdded(row: CartonImportPreviewRow, index: number) {
  if (!receiptImportBatch.value) return false
  return receiptLines.some((line) => line.id === receiptImportLineId(receiptImportBatch.value!.id, row, index))
}

function addAdHocReceiptLine(row: CartonImportPreviewRow, index: number, unordered = false) {
  const batch = receiptImportBatch.value
  if (!batch || row.match_status !== 'MISSING_ORDER' || row.template === 'dongkang-delivery'
    || (row.delivery_note_no && row.delivery_note_no !== receiptDeliveryNoteNo.value)) return
  const id = receiptImportLineId(batch.id, row, index)
  if (receiptLines.some((line) => line.id === id)) return
  const matchedCustomer = activeCustomers.value.find((customer) =>
    (row.customer_code && customer.customer_code === row.customer_code)
    || (row.customer_name && businessIdentity(customer.customer_name) === businessIdentity(row.customer_name)),
  )
  receiptLines.push({
    id,
    orderNo: unordered ? '无落单入库' : '非正式 / 打板收料',
    unorderedReceipt: unordered,
    dimensionUnit: cartonDimensionParts(row.specification ?? '', row.dimension_unit).unit,
    description: `${row.packaging_type ?? ''} ${row.paper_quality ?? ''}`.trim(),
    specification: unordered ? cartonDimensionParts(row.specification ?? '', row.dimension_unit).specification : row.specification ?? '',
    deliveryQuantity: Number(row.delivered_quantity ?? row.quantity ?? 0),
    unitPrice: Number(row.unit_price ?? 0),
    receivedQuantity: Number(row.delivered_quantity ?? row.quantity ?? 0),
    damagedQuantity: 0,
    rejectedQuantity: 0,
    unusableQuantity: 0,
    sourceType: 'AD_HOC',
    orderLineId: '',
    customerCode: unordered ? '' : matchedCustomer?.customer_code ?? '',
    contractNo: row.contract_no ?? row.reference ?? '',
    itemNo: row.item_no ?? '',
    packagingType: row.packaging_type ?? '',
    paperQuality: row.paper_quality ?? '',
    unit: row.unit ?? '个',
    currency: 'CNY',
    location: row.location ?? '',
    sourceLabel: `${unordered ? '无落单入库' : '非正式收料'} · ${row.source_sheet ?? '文件'} 第 ${row.source_row ?? index + 1} 行`,
    remainingQuantity: 0,
  })
  legacyReceiptCorrection.value = null; currentReceipt.value = null
  receiptFeedbackMessage.value = ''
  showReceiptDialog.value = true
  actionMessage.value = unordered
    ? '已加入无落单入库；客户、合同、货号可空，请核对物料、数量、单价及仓位，确认后计入供应商月结。'
    : '已把未匹配明细加入非正式/打板收料；请补齐客户与物料信息，核对无误后点击“确认入库”即可入库并计入月结。'
}

function removeAdHocReceiptLine(lineId: string) {
  const index = receiptLines.findIndex((line) => line.id === lineId && line.sourceType === 'AD_HOC')
  if (index < 0 || currentReceipt.value) return
  receiptLines.splice(index, 1)
  receiptFeedbackMessage.value = ''
}

async function loadLedgerOrders(factoryId: string, generation: number) {
  ledgerController?.abort()
  const controller = new AbortController()
  ledgerController = controller
  const current = () => !controller.signal.aborted && factoryId === selectedFactoryId.value && generation === backendLoadGeneration
  const selectedRefs = selectedSpecialOrders.value.map(row => ({ kind: row.kind, id: row.id }))
  const selectedBatches = Array.from({ length: Math.ceil(selectedRefs.length / 100) }, (_, index) => selectedRefs.slice(index * 100, (index + 1) * 100))
  const filters = {
    kind: unifiedKind.value,
    responsibility_scope: customerViewScope.value, limit: orderPageSize, offset: (orderPage.value - 1) * orderPageSize,
    customer_name: selectedCustomer.value === '全部客户' ? '' : selectedCustomer.value,
    status_filter: orderStatusFilter.value === 'ALL' ? '' : orderStatusFilter.value, collaboration_filter: collaborationFilter.value, schedule_difference: Number(scheduleDifferenceOnly.value),
    due_filter: orderDueFilter.value, sort: orderSort.value, search: globalSearch.value.trim(),
    order_from: orderDateRange.value.start?.toString() ?? '', order_to: orderDateRange.value.end?.toString() ?? '',
  }
  upcomingOrderCount.value = null
  const [page, selected, selectedSpecial] = await Promise.all([
    cartonSpecialRequestsApi.ledger(factoryId, filters, controller.signal),
    !specialOnlyAccess.value && selectedOrderNos.value.length ? cartonProcurementApi.selectedOrders(factoryId, selectedOrderNos.value, controller.signal) : Promise.resolve([]),
    Promise.all(selectedBatches.map(items => cartonSpecialRequestsApi.selected(factoryId, items, controller.signal))).then(pages => pages.flat()).catch(cause => {
      if (current()) { clearUnifiedSelection(); unifiedBatchOpen.value = false; unifiedBatchEntries.value = [] }
      throw cause
    }),
  ])
  const purchases = page.items.flatMap(entry => entry.order ? [entry.order] : [])
  if (current()) {
    selectedSpecialCache.value = [...new Map([...selectedSpecial, ...page.items].flatMap(entry => entry.special ? [[entry.special.id, entry.special] as const] : [])).values()]
    const availableSpecial = new Set(selectedSpecialCache.value.map(row => row.id))
    selectedSpecialOrderIds.value = selectedSpecialOrderIds.value.filter(id => availableSpecial.has(id))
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
  if (dashboardFilterTimer) { clearTimeout(dashboardFilterTimer); dashboardFilterTimer = undefined }
  const dashboardKey = usesDashboardWorkspace.value && !specialOnlyAccess.value ? dashboardReadKey(factoryId) : ''
  if (!options.forceDashboard && dashboardKey && dashboardRead?.key === dashboardKey) return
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
    pendingSpecialOrders.value = []
    if (tab === 'orders') unifiedEntries.value = []
  }
  backendLoadWorkspace = workspaceKey
  const request = dashboardKey ? { key: dashboardKey, controller: new AbortController() } : undefined
  if (request) {
    dashboardRead = request
    dashboardData.value = null
  }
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
    const mainRead = read(dashboardLabel, () => cartonDashboardApi.workspace(factoryId, {
      ...dashboardFilters.value, signal: request.controller.signal,
    }), data => {
      if (data.factory_id !== factoryId) throw new Error('服务器返回的看板厂区与当前选择不一致，请重试')
      dashboardData.value = data
    }, true)
    void mainRead.then(() => {
      if (!current()) return
      if (needsCustomers || dashboardCustomersLoading.value) loadCustomers()
      if (tab === 'dashboard') dashboardAuxWorkspace.value = supplierChangeContext.value
    })
  } else if (tab === 'orders') {
    read('订单台账', () => loadLedgerOrders(factoryId, generation), data => {
      orderRecords.value = data; localOrders.splice(0, localOrders.length, ...data.map(mapOrder))
    }, true)
  } else if (tab === 'weekly-check') {
    const showingHistory = weeklyCheckMode.value === 'HISTORY'
    if (showScheduleSummary.value) summaryRevision.value++
    if (!showingHistory) {
      if (!responsibilityLoading.value) void refreshResponsibilities()
      if (weeklyMode !== 'ORDER_GAP') read('排期关联订单与处理标记', async () => {
        await loadEntryScheduleEvidence(factoryId, current)
        return true
      }, () => {}, true)
      if (!showScheduleSummary.value) {
      scheduleRulesLoaded.value = false
      read('排期交期规则', () => cartonMasterApi.get(factoryId, true), data => {
        scheduleRuleRecords.value = data.records; scheduleRulesLoaded.value = true
      }, true)
      }
    }
    if (showingHistory) read('核对历史', async () => {
      await loadHistory(true)
      return true
    }, () => {}, true)
    else if (!showScheduleSummary.value) read('排期历史', () => loadScheduleHistory(options.restoreSchedule ?? true, weeklyMode === 'ORDER_GAP'), () => {}, true)
  } else if (tab === 'receipts' && receiptPage.value === 'PENDING') {
    pendingSpecialOrders.value = []
    read('待收订单', () => cartonProcurementApi.listOrders(factoryId, { responsibilityScope: receiptViewScope, orderKind: 'ALL', receiving: true }), data => {
      orderRecords.value = data; localOrders.splice(0, localOrders.length, ...data.map(mapOrder))
    }, true)
  } else if (tab === 'inventory') {
    read('库存关联订单', () => cartonProcurementApi.listOrders(factoryId, { responsibilityScope: 'ALL', orderKind: 'ALL' }), data => { orderRecords.value = data })
    read('实时库存', () => cartonProcurementApi.listInventoryBalances(factoryId), data => {
      localInventoryBalances.splice(0, localInventoryBalances.length, ...data.map(mapInventoryBalance))
    }, true)
  } else if (tab === 'closing') {
    read('盘点差异', () => cartonProcurementApi.listExceptions(factoryId), data => { exceptionRecords.value = data })
    read('月结对账', () => cartonProcurementApi.listClosings(factoryId), data => {
      closingRecords.value = data; localClosings.splice(0, localClosings.length, ...data.map(mapClosing))
    }, true)
  } else if (tab === 'exceptions') {
    read('异常记录', () => cartonProcurementApi.listExceptions(factoryId), data => {
      exceptionRecords.value = data; localExceptions.splice(0, localExceptions.length, ...data.map(mapException))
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
    if (request && dashboardRead === request) dashboardRead = undefined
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
  scheduleEvidenceGeneration++; scheduleEvidenceLoading.value = false; scheduleEvidenceError.value = false
}, { flush: 'sync' })
function refreshScheduleEvidence({ includeMarks = false } = {}) {
  if (activeTab.value === 'weekly-check' && showScheduleSummary.value) {
    summaryRevision.value++
    return
  }
  if (!['weekly-check', 'dashboard', 'business-alerts'].includes(activeTab.value)) return
  const factory = selectedFactoryId.value, viewer = specialViewerKey.value, generation = ++scheduleEvidenceGeneration
  scheduleEvidenceLoading.value = true; scheduleEvidenceError.value = false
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
      scheduleEvidenceError.value = true
      reportActionFailure(`排期关联订单刷新失败：${getApiErrorMessage(error)}；请刷新后核对。`, 'warning')
    }
  }).finally(() => {
    if (factory === selectedFactoryId.value && viewer === specialViewerKey.value && generation === scheduleEvidenceGeneration)
      scheduleEvidenceLoading.value = false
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

async function createLocalOrder(purchaseChecked = false) {
  if (!apiConnected.value || savingOrder.value || purchaseCheckGeneration.value !== null) return
  orderFeedbackMessage.value = ''
  if (!(specialEditor.value ? canCreateSpecial.value : canIssuePurchaseOrders.value)) {
    setOrderFeedback('当前没有本厂区订单维护权限，草稿保留在本机；请刷新权限后再创建订单。')
    return
  }
  if (responsibilityLoading.value || responsibilityError.value) {
    setOrderFeedback(responsibilityLoading.value ? '正在核对客户授权，请稍候再保存。' : `客户责任范围读取失败：${responsibilityError.value}；请重新点选客户后重试。`)
    return
  }
  const supplierSource = !editingOrderRecord.value ? supplierOrderSource.value : null
  if (supplierSource && (!canReviewSupplierDeliveries.value || supplierSource.factoryId !== selectedFactoryId.value)) {
    setOrderFeedback('当前没有本厂供应商收料权限，补建草稿保留；请核对权限后继续。')
    return
  }
  if (supplierSource?.createdOrderNo) {
    const generation = orderFormContextGeneration
    savingOrder.value = true
    try { await continueSupplierOrder(supplierSource, supplierSource.createdOrderNo) }
    catch (error) { if (generation === orderFormContextGeneration) setOrderFeedback(`已保存订单 ${supplierSource.createdOrderNo} 的续办未完成：${getApiErrorMessage(error)}；勿重新创建。`) }
    finally { if (generation === orderFormContextGeneration) savingOrder.value = false }
    return
  }
  if (supplierSource && (orderForm.contractNo !== supplierSource.contractNo || orderForm.itemNo !== supplierSource.itemNo)) {
    setOrderFeedback('补建订单的合同号和货号须对应原送货行；其他合同或货号请分别补建。')
    return
  }
  if (!editingOrderNo.value && !specialEditor.value && orderForm.materials.some(material =>
    invalidCartonBoxSpecification(material.packagingType, material.specification, orderForm.quantityBasis === 'EXPLICIT'))) {
    setOrderFeedback(cartonBoxSpecificationError)
    return
  }
  const validMaterials = orderForm.materials.filter((material) =>
    material.packagingType.trim()
    && (orderForm.quantityBasis === 'EXPLICIT' ? Number(material.requiredQuantity) > 0 : material.paperQuality.trim() && material.specification.trim() && !orderFormDemands.value[orderForm.materials.indexOf(material)]?.error && Number(orderFormDemands.value[orderForm.materials.indexOf(material)]?.actual) > 0),
  )
  const currentOrder = editingOrderRecord.value
  const selectedCustomer = selectedOrderCustomer.value
    ?? (currentOrder && currentOrder.customer_code === orderForm.customerCode ? {
      customer_code: currentOrder.customer_code,
      customer_name: currentOrder.customer_name,
    } : specialEditor.value && !orderForm.customerCode && !orderDraftCustomerQuery.value.trim() ? { customer_code: '', customer_name: '' } : null)
  if (!selectedCustomer) {
    setOrderFeedback('表单核对未通过：请先搜索并选择客户；新客户须由有高级维护权限的人员核对并保存。')
    return
  }
  if (selectedCustomer.customer_code && !specialOnlyAccess.value && !responsibleForCustomer(selectedCustomer.customer_code)) {
    setOrderFeedback('当前未获该客户的操作授权；若负责人已授权，请重新点选客户后重试，否则请联系负责人或主管核对。')
    return
  }
  if (orderForm.materials.some(material => [material.netWeight, material.grossWeight].some(value => value != null && value !== '' && (!Number.isFinite(Number(value)) || Number(value) < 0))
    || material.netWeight != null && material.netWeight !== '' && material.grossWeight != null && material.grossWeight !== '' && Number(material.grossWeight) < Number(material.netWeight))) {
    setOrderFeedback('请核对每条纸品的每箱重量：重量不得为负，毛重不能小于净重。')
    return
  }
  if ((!specialEditor.value && (!orderForm.contractNo.trim() || !orderForm.itemNo.trim())) || validMaterials.length !== orderForm.materials.length) {
    setOrderFeedback('表单核对未通过：请填写合同号、货号，并补齐每条纸品明细的类型、纸质、规格和每箱个数。')
    return
  }
  if (validMaterials.some(material => !material.dimensionUnit.trim())) {
    setOrderFeedback('原尺寸缺少单位，请在基础资料核实并补齐包装尺寸单位后重新选用；个人尺寸习惯不会覆盖已有规格。')
    return
  }
  if ([orderForm.contractNo, orderForm.itemNo].some(value => value.trim() && !BUSINESS_IDENTIFIER_RE.test(value.trim()))) {
    setOrderFeedback('表单核对未通过：合同号和货号仅允许中英文、数字、空格及 - _ . / # ( ) + &，且首尾必须为文字或数字。')
    return
  }
  if ((orderForm.quantityBasis !== 'EXPLICIT' || orderForm.orderQuantity !== '') && (!Number.isFinite(Number(orderForm.orderQuantity)) || Number(orderForm.orderQuantity) <= 0)) {
    setOrderFeedback('表单核对未通过：产品订单数量必须大于 0，系统不再预填 3600。')
    return
  }
  if (!orderForm.orderDate) {
    setOrderFeedback('表单核对未通过：请选择下单日期。')
    return
  }
  if (!specialEditor.value && !currentOrder && !orderForm.customerDueDate) {
    setOrderFeedback('表单核对未通过：请选择客户交期，系统会自动生成计划交期。')
    return
  }
  if (orderForm.customerDueDate && orderForm.customerDueDate < orderForm.orderDate) {
    setOrderFeedback('表单核对未通过：客户交期不能早于下单日期。')
    return
  }
  if (!calculatedOrderDueDate.value) {
    setOrderFeedback('表单核对未通过：无法计算计划交期，请检查下单日期和客户交期。')
    return
  }
  const matchingProduct = orderRecords.value.find((order) =>
    order.item_no.trim().toLowerCase() === orderForm.itemNo.trim().toLowerCase() && order.product_name.trim(),
  )
  if (!specialEditor.value && !currentOrder && !orderForm.productName.trim() && !matchingProduct) {
    setOrderFeedback('表单核对未通过：该货号尚无历史产品名称，请先填写产品名称；后续再用同一货号时会自动带出。')
    return
  }

  const scheduleSource = currentOrder ? null : scheduleOrderSource.value
  if (scheduleSource && (!scheduleSource.row.source_sheet || !scheduleSource.row.source_row
      || scheduleIdentifier(scheduleSource.row.contract_no) !== scheduleIdentifier(orderForm.contractNo)
      || scheduleIdentifier(scheduleSource.row.item_no) !== scheduleIdentifier(orderForm.itemNo)
      || scheduleIdentifier(scheduleSource.row.customer_po) !== scheduleIdentifier(orderForm.customerPo)
      || (scheduleSource.row.schedule_customer_code && scheduleSource.row.schedule_customer_code !== selectedCustomer.customer_code))) {
    setOrderFeedback('排期来源的客户、合同、货号和客户 PO 必须与原表一致，请返回对应排期重新打开。')
    return
  }
  if (scheduleSource && hasSchedulePurchaseRisk(scheduleSource.row) && !purchaseChecked) {
    purchaseCheckGeneration.value = orderFormContextGeneration
    return
  }
  savingOrder.value = true
  const factoryId = selectedFactoryId.value
  const formGeneration = orderFormContextGeneration
  const savedDraftContext = activeOrderDraftContext
  persistNewOrderDraft()
  let submittedDraftRaw: string | null | undefined
  try { if (savedDraftContext) submittedDraftRaw = window.localStorage.getItem(orderDraftKey(savedDraftContext)) } catch { /* A business save remains available when local storage is unavailable. */ }
  let savedOrderNo = ''
  let draftCleanupError = ''
  let newerDraftPreserved = false
  try {
    const payload = {
      factory_id: factoryId,
      ...(specialEditor.value ? { order_kind: editorKind.value } : {}),
      customer_code: selectedCustomer.customer_code,
      customer_name: selectedCustomer.customer_name,
      supplier_id: orderForm.supplierId || undefined,
      contract_no: orderForm.contractNo.trim(),
      customer_po: orderForm.customerPo.trim(),
      ...(specialEditor.value ? { requester_name: orderForm.requesterName?.trim(), workshop_id: orderForm.workshopId } : {}),
      item_no: orderForm.itemNo.trim(),
      product_name: orderForm.productName.trim(),
      quantity_basis: orderForm.quantityBasis,
      product_order_quantity: orderForm.orderQuantity === '' ? null : Number(orderForm.orderQuantity),
      order_date: orderForm.orderDate,
      customer_due_date: orderForm.customerDueDate || null,
      due_date: calculatedOrderDueDate.value,
      plan_date_manual: orderDueDateManual.value,
      rush: Boolean(orderForm.rush),
      rush_reason: (orderForm.rushReason || '').trim(),
      master_config_id: chosenMaster.value?.id || '',
      master_config_revision: chosenMaster.value?.revision || 0,
      note: orderForm.note.trim(),
      lines: validMaterials.map((material) => ({
        net_weight_kg: material.netWeight == null || material.netWeight === '' ? null : Number(material.netWeight),
        gross_weight_kg: material.grossWeight == null || material.grossWeight === '' ? null : Number(material.grossWeight),
        packaging_type: material.packagingType.trim(),
        paper_quality: material.paperQuality.trim(),
        specification: editingOrderNo.value ? material.specification.trim() : normalizeCartonOrderSpecification(material.specification),
        dimension_unit: material.dimensionUnit,
        quantity_rule: orderForm.quantityBasis === 'CALCULATED' ? material.quantityRule ?? null : null,
        usage_quantity: material.quantityRule?.mode === 'PER_CARTON' || material.unitsPerCarton === '' ? null : Number(material.unitsPerCarton),
        ...(orderForm.quantityBasis === 'EXPLICIT' ? { required_quantity: Number(material.requiredQuantity) } : {}),
        unit: material.unit,
        unit_price: Number(material.unitPrice),
        currency: material.currency,
        price_source: material.priceSource,
        note: material.note,
        process_note: material.processNote,
      })),
    }
    const createPayload = { ...payload, status: 'CONFIRMED' as const,
      ...(scheduleSource ? { schedule_source: { batch_id: scheduleSource.batchId,
        source_sheet: scheduleSource.row.source_sheet!, source_row: scheduleSource.row.source_row! } } : {}) }
    if (!currentOrder) {
      pendingOrderSubmission.value = orderSubmissionFor(createPayload, pendingOrderSubmission.value)
      persistNewOrderDraft()
      try { if (savedDraftContext) submittedDraftRaw = window.localStorage.getItem(orderDraftKey(savedDraftContext)) } catch { /* Preserve the in-memory request identity. */ }
    }
    const saved = currentOrder
      ? await cartonProcurementApi.updateOrder(currentOrder, {
        ...payload,
        reason: orderChangeReason.value.trim(),
      })
      : await cartonProcurementApi.createOrder({
        ...createPayload,
        request_id: pendingOrderSubmission.value!.requestId,
      })
    savedOrderNo = saved.order_no
    if (supplierSource && factoryId === selectedFactoryId.value && formGeneration === orderFormContextGeneration) {
      supplierOrderSource.value = { ...supplierSource, createdOrderNo: savedOrderNo }
      persistNewOrderDraft()
    }
    if (!currentOrder && savedDraftContext && !supplierSource) {
      // A late response may clear only the exact draft submitted by this form instance.
      let matchesSubmittedDraft = false
      try {
        const currentRaw = window.localStorage.getItem(orderDraftKey(savedDraftContext))
        if (submittedDraftRaw === undefined) throw new Error('无法确认提交时的本机草稿')
        if (currentRaw !== submittedDraftRaw) newerDraftPreserved = true
        else {
          matchesSubmittedDraft = true
          if (formGeneration === orderFormContextGeneration) { orderDraftSessionActive = false; hasStoredOrderDraft.value = false }
          removeOrderDraft(window.localStorage, savedDraftContext)
        }
      }
      catch (error) {
        // If removal is unavailable but replacement is possible, leave a non-restorable marker.
        if (formGeneration === orderFormContextGeneration) orderDraftSessionActive = false
        if (matchesSubmittedDraft) {
          try { window.localStorage.setItem(orderDraftKey(savedDraftContext), JSON.stringify({ submittedOrderNo: savedOrderNo })) }
          catch { draftCleanupError = `本机草稿未能清除：${getApiErrorMessage(error)}。订单已保存，请勿再次提交该草稿。` }
        } else draftCleanupError = `无法核对并清除本机草稿：${getApiErrorMessage(error)}。订单已保存，请核对台账，勿重复提交。`
      }
    }
    if (factoryId !== selectedFactoryId.value || formGeneration !== orderFormContextGeneration) return
    replaceOrderState(saved)
    if (supplierSource) {
      await continueSupplierOrder({ ...supplierSource, createdOrderNo: savedOrderNo }, savedOrderNo)
      return
    }
    if (scheduleSource) {
      const key = scheduleSource.row.schedule_identity!
      scheduleMarkRecords.value = { ...scheduleMarkRecords.value, [key]: {
        ...(scheduleMarkRecords.value[key] ?? { marked: false, actor: '', updated_at: '' }),
        order_ids: [...new Set([...(scheduleMarkRecords.value[key]?.order_ids ?? []), saved.id])],
        explicit_order_ids: [...new Set([...(scheduleMarkRecords.value[key]?.explicit_order_ids ?? []), saved.id])],
        matching_order_ids: [saved.id], ambiguous_order_ids: [],
      } }
    }
    void refreshMaster()
    rememberOrderFormMaterial()
    apiConnected.value = true
    showOrderModal.value = newerDraftPreserved
    actionMessage.value = currentOrder
      ? `正式纸箱订单 ${saved.order_no} 已按原因完成第 ${saved.revision} 版修订。`
      : `正式纸箱订单 ${saved.order_no} 已进入待发送，含 ${saved.lines.length} 条纸品明细；发送给供应商前仍可修改、追加或取消。`
    if (supplierReceiptReturnSource.value) {
      const receiptSource = supplierReceiptReturnSource.value
      if (await supplierReceivingRef.value?.resumeOrderSource?.(receiptSource)) supplierReceiptReturnSource.value = null
    }
    if (draftCleanupError) reportActionFailure(`订单 ${savedOrderNo} 已保存。${draftCleanupError}`, 'warning')
    else if (newerDraftPreserved) reportActionFailure(`订单 ${savedOrderNo} 已按提交时的内容保存；提交后修改的本机草稿已保留，请先核对台账，避免重复创建。`, 'warning')
  } catch (error) {
    if (factoryId !== selectedFactoryId.value || formGeneration !== orderFormContextGeneration) return
    if (savedOrderNo) {
      showOrderModal.value = false
      reportActionFailure(`订单 ${savedOrderNo} 已保存，但页面更新或操作日志读取失败：${getApiErrorMessage(error)}。请刷新台账查看，避免重复提交。${draftCleanupError}`, 'warning')
    } else {
      setOrderFeedback(`${currentOrder ? '订单修订' : '新建订单'}未完成（保存到服务器）：${getApiErrorMessage(error)}。如请求超时，请先核对台账再重试。`)
    }
  } finally {
    if (formGeneration === orderFormContextGeneration) savingOrder.value = false
  }
}

function setOrderFeedback(message: string) {
  orderFeedbackMessage.value = message
  reportActionFailure(message)
  void nextTick(() => orderFeedbackElement.value?.scrollIntoView?.({ block: 'nearest' }))
}

function openSubmitSupplierOrder(orderNo: string) {
  const order = orderRecords.value.find((item) => item.order_no === orderNo)
  if (!order || order.status !== 'CONFIRMED') {
    reportActionFailure('只有待发送且尚未确认的订单可以执行此操作。')
    return
  }
  bulkSubmitSupplierOrderNos.value = []
  submitSupplierOrderNo.value = orderNo
}

function openBulkSubmitSupplierOrders() {
  if (selectedSpecialOrderIds.value.length) {
    if (!selectionComplete.value) { reportActionFailure('所选订单正在刷新，请稍后重试。'); return }
    openUnifiedBatch('CONFIRM', selectedUnifiedEntries.value.filter(entry => entry.order ? entry.order.status === 'CONFIRMED' && responsibleForCustomer(entry.order.customer_code) : entry.special?.permissions.can_confirm)); return
  }
  if (selectedOrders.value.some(order => !responsibleForCustomer(order.customer_code))) { reportActionFailure('所选订单包含未分配给你的客户，请重新勾选。'); return }
  if (!selectedOrders.value.length) {
    reportActionFailure('请先勾选需要确认并锁定的订单。')
    return
  }
  if (!selectedSubmittableOrderCount.value) {
    reportActionFailure('所选订单中没有“待发送”订单。')
    return
  }
  submitSupplierOrderNo.value = ''
  bulkSubmitSupplierOrderNos.value = selectedOrders.value.map((order) => order.order_no)
}

function closeSubmitSupplierDialog() {
  scheduleConfirmation = null
  submitSupplierOrderNo.value = ''
  bulkSubmitSupplierOrderNos.value = []
  if (supplierOrderSource.value?.createdOrderNo && !submittingSupplierOrder.value) showOrderModal.value = true
}

async function confirmSubmitSupplierOrder() {
  if (!apiConnected.value) return
  if (submittingSupplierOrder.value) return
  clearActionNotice()
  if (bulkSubmitSupplierOrderNos.value.length) {
    const selected = orderRecords.value.filter((order) => bulkSubmitSupplierOrderNos.value.includes(order.order_no))
    if (!selected.length) {
      reportActionFailure('所选订单状态已变化，请刷新后重试。')
      closeSubmitSupplierDialog()
      return
    }
    submittingSupplierOrder.value = true
    const factoryId = selectedFactoryId.value
    try {
      const savedOrders = await cartonProcurementApi.bulkSubmitOrdersToSupplier(factoryId, selected)
      if (selectedFactoryId.value !== factoryId) return
      savedOrders.forEach(order => replaceOrderState(order))
      const submittedOrderNos = new Set(savedOrders.map((order) => order.order_no))
      selectedOrderNos.value = selectedOrderNos.value.filter((orderNo) => !submittedOrderNos.has(orderNo))
      const skippedCount = selected.length - savedOrders.length
      closeSubmitSupplierDialog()
      const batches = new Map<string, NonNullable<CartonOrderResponse['purchase_order_batch']>>()
      for (const saved of savedOrders) {
        if (saved.purchase_order_batch) batches.set(saved.purchase_order_batch.id, saved.purchase_order_batch)
      }
      const singleCount = savedOrders.filter(saved => !saved.purchase_order_batch).length
      const documentMessage = batches.size
        ? (singleCount ? `生成 ${batches.size + singleCount} 张采购单，其中 ${batches.size} 张为合并采购单` : `合并为 ${batches.size} 张采购单`)
        : '首次采购单已自动生成'
      const confirmedMessage = `已确认并锁定 ${savedOrders.length} 张订单，${documentMessage}${batches.size ? '并生成' : ''}到供应商协同${skippedCount ? `；跳过 ${skippedCount} 张非待发送订单` : ''}。`
      actionMessage.value = confirmedMessage
      void refreshMaster()
      const refreshWarning = ''
      if (batches.size) {
        try {
          for (const batch of batches.values()) {
            const blob = await cartonProcurementApi.downloadPurchaseOrderBatch(factoryId, batch.id)
            if (selectedFactoryId.value !== factoryId) return
            downloadWorkbook(blob, `${batch.document_no}_合并采购单.xlsx`)
          }
          actionMessage.value = `${confirmedMessage}合并采购单已下载，可从采购单历史重新下载。${refreshWarning}`
        } catch (error) {
          const reason = await getApiErrorMessageAsync(error)
          if (selectedFactoryId.value === factoryId) reportActionFailure(`${confirmedMessage}合并单下载失败：${reason}，可从采购单历史重试。${refreshWarning}`, 'warning')
        }
      }
    } catch (error) {
      if (selectedFactoryId.value === factoryId) reportActionFailure(`批量确认锁定失败：${getApiErrorMessage(error)}`)
    } finally {
      submittingSupplierOrder.value = false
    }
    return
  }

  let order = orderRecords.value.find((item) => item.order_no === submitSupplierOrderNo.value)
  const source = supplierOrderSource.value?.createdOrderNo === order?.order_no ? supplierOrderSource.value : null
  if (scheduleConfirmation && (!order || order.id !== scheduleConfirmation.id || order.order_no !== scheduleConfirmation.order_no
    || order.customer_code !== scheduleConfirmation.customer_code || order.factory_id !== selectedFactoryId.value
    || !canIssuePurchaseOrders.value || !responsibleForCustomer(order.customer_code))) {
    closeSubmitSupplierDialog()
    reportActionFailure('订单状态或权限已变化，请刷新排期后核对。')
    return
  }
  if (!order || (order.status !== 'CONFIRMED' && !source)) {
    reportActionFailure('订单状态已变化，请刷新后重试。')
    closeSubmitSupplierDialog()
    return
  }
  submittingSupplierOrder.value = true
  const factoryId = selectedFactoryId.value
  const confirmationGeneration = orderFormContextGeneration
  let confirmedOrderNo = ''
  try {
    if (source) {
      if (!canReviewSupplierDeliveries.value || source.factoryId !== factoryId) throw new Error('当前厂区或供应商收料权限已变化')
      const fresh = (await cartonProcurementApi.selectedOrders(factoryId, [order.order_no])).find(item => item.order_no === order!.order_no)
      if (factoryId !== selectedFactoryId.value || confirmationGeneration !== orderFormContextGeneration
        || supplierOrderSource.value?.sourceLineId !== source.sourceLineId) return
      if (!fresh) throw new Error('已创建订单未能重新核实，请查台账，勿重新创建')
      order = fresh
      replaceOrderState(fresh)
      if (['PENDING_SUPPLIER', 'PARTIALLY_RECEIVED'].includes(fresh.status)) {
        confirmedOrderNo = fresh.order_no
        closeSubmitSupplierDialog()
        await finishSupplierOrderSource(source, fresh)
        return
      }
      if (fresh.status !== 'CONFIRMED') throw new Error('已创建订单的当前状态不允许锁定或关联，请核对原单')
    }
    const saved = await cartonProcurementApi.submitOrderToSupplier(factoryId, order)
    confirmedOrderNo = saved.order_no
    if (factoryId !== selectedFactoryId.value || source && (confirmationGeneration !== orderFormContextGeneration
      || supplierOrderSource.value?.sourceLineId !== source.sourceLineId)) return
    replaceOrderState(saved)
    closeSubmitSupplierDialog()
    actionMessage.value = `订单 ${saved.order_no} 已确认并锁定，首次采购单已自动生成到供应商协同；有权限的仓管或主管可追加或减单。`
    if (source) await finishSupplierOrderSource(source, saved)
    if (source && confirmationGeneration !== orderFormContextGeneration) return
    void refreshMaster()
  } catch (error) {
    if (factoryId !== selectedFactoryId.value || source && confirmationGeneration !== orderFormContextGeneration) return
    reportActionFailure(confirmedOrderNo
      ? `订单 ${confirmedOrderNo} 已确认并锁定，采购单已生成；${source ? '后续关联或页面恢复' : '操作日志刷新'}失败：${getApiErrorMessage(error)}。请刷新后查看，勿重复下单。`
      : `确认锁定失败：${getApiErrorMessage(error)}`, confirmedOrderNo ? 'warning' : 'error')
  } finally {
    if (!source || confirmationGeneration === orderFormContextGeneration) submittingSupplierOrder.value = false
  }
}

function openOrderStockReturn(orderNo: string) {
  if (!canReturnOrder(orderNo)) {
    reportActionFailure('当前订单状态或权限不允许退货，请刷新核对。')
    return
  }
  orderStockActionTarget.value = { id: orderNo, requestNo: orderNo, action: 'RETURN', regularOrder: true }
}

function openCancelOrder(orderNo: string) {
  if (!canCancelUnreceivedOrder(orderNo)) {
    reportActionFailure('当前订单状态或权限不允许取消，请刷新核对。')
    return
  }
  cancelOrderNo.value = orderNo
  cancelOrderReason.value = ''
}

async function confirmCancelOrder() {
  if (!apiConnected.value) return
  clearActionNotice()
  const factoryId = selectedFactoryId.value
  const isBulk = cancelOrderNo.value === '__BULK__'
  const orders = isBulk
    ? selectedOrders.value
    : orderRecords.value.filter((item) => item.order_no === cancelOrderNo.value)
  if (!orders.every(order => canCancelUnreceivedOrder(order.order_no))) {
    reportActionFailure('订单状态、客户授权或库存操作权限已变化，请刷新后重试。')
    return
  }
  if (!orders.length) {
    reportActionFailure('未找到需要取消的正式订单，请刷新后重试。')
    return
  }
  cancellingOrder.value = true
  try {
    const cancelledOrders = isBulk
      ? await cartonProcurementApi.bulkCancelOrders(factoryId, orders, cancelOrderReason.value.trim())
      : [await cartonProcurementApi.cancelOrder(factoryId, orders[0], cancelOrderReason.value.trim())]
    if (factoryId !== selectedFactoryId.value) return
    cancelledOrders.forEach(order => replaceOrderState(order))
    cancelOrderNo.value = ''
    cancelOrderReason.value = ''
    selectedOrderNos.value = selectedOrderNos.value.filter((orderNo) =>
      !cancelledOrders.some((order) => order.order_no === orderNo),
    )
    const message = isBulk
      ? `已批量取消 ${cancelledOrders.length} 张尚未发生收发的订单，并保留审计记录。`
      : `正式纸箱订单 ${cancelledOrders[0].order_no} 已取消并保留审计记录。`
    await refreshAfterSavedAction(message, factoryId)
  } catch (error) {
    if (factoryId === selectedFactoryId.value) reportActionFailure(`订单取消失败：${getApiErrorMessage(error)}`)
  } finally {
    cancellingOrder.value = false
  }
}

function auditEventLabel(eventType: string) {
  const serverLabel = auditLabels.value[eventType]
  return ({
    ORDER_DATES_CHANGED: '订单交期调整', ORDER_RUSH_MARKED: '标记催货', ORDER_RUSH_CLEARED: '取消催货', SUPPLIER_CANCELLATION_ACKNOWLEDGED: '供应商收到取消通知',
    SUPPLIER_SHIPMENT_DEFERRED: '暂未到货，继续待收', SUPPLIER_SHIPMENT_NON_ARRIVAL_REOPENED: '更正未到货，重新待收',
    CARTON_MARK_ASSOCIATIONS_SAVED: '箱唛资料关联订单', CARTON_MARK_REQUEST_SAVED: '箱唛资料请求留证', CARTON_MARK_ASSET_CREATED: '箱唛原文件上传', CARTON_MARK_ASSET_BOUND: '箱唛关联订单', CARTON_MARK_ASSET_RESTORED: '箱唛资料恢复', CARTON_MARK_ASSET_ARCHIVED: '箱唛资料归档', CARTON_MARK_ASSET_CLASSIFIED: '箱唛分类与版本确认',
    FEEDBACK_CREATED: '员工问题反馈', FEEDBACK_REPLIED: '管理员回复反馈', FEATURE_UPDATE_PUBLISHED: '发布功能变动',
    SUPPLIER_PAPER_ACCEPTED: '供应商纸品接单', SUPPLIER_SHIPMENT_CREATED: '供应商确认发货', SUPPLIER_SHIPMENT_RECEIVED: '仓库核实收货', SUPPLIER_SHIPMENT_NOT_RECEIVED: '仓库未收到', SUPPLIER_SHIPMENT_RECEIPT_REVERSED: '收料冲销待更正', SUPPLIER_SHIPMENT_LINE_LINKED: '无单纸品关联订单',
    MASTER_DATA_SAVED: '基础资料维护',
    MASTER_LOCATION_UPDATED: '仓位资料维护',
    INVENTORY_LOCATION_CREATED: '仓位建档',
    ORDER_CONTRACT_MERGED: '订单归入新合同', CONTRACT_MERGE_CREATED: '合单新建合同',
    ORDER_CREATED: '订单创建确认',
    ORDER_SUBMITTED_SUPPLIER: '发送供应商',
    PURCHASE_ORDER_ISSUED: '供应商采购单生成',
    PURCHASE_ORDER_BASELINE_BACKFILLED: '既有订单供应商历史基线补录',
    HISTORY_ORDER_PLACED: '历史已下单转待收料',
    HISTORY_ORDER_MATERIAL_COMPLETED: '收料补齐历史纸品资料',
    ORDER_UPDATED: '订单修改',
    ORDER_APPENDED: '追加订单',
    ORDER_REPLENISHED: '补单并出库',
    HISTORY_ORDER_DELETED: '删除历史订单',
    ORDER_DELETED: '删除订单',
    ORDER_REDUCED: '订单减单 / 退单',
    ORDER_CANCELLED: '订单取消',
    ORDER_RETURNED: '订单退单',
    RETURN_DATE_RECORDED: '实际退货日期记录',
    RETURN_DATE_CORRECTED: '实际退货日期更正',
    RECEIPT_CREATED: '收料单创建',
    RECEIPT_DRAFT_CREATED: '收料草稿创建',
    RECEIPT_CONFIRMED: '收料确认入库',
    RECEIPT_REPLENISHMENT_LINKED: '补货关联补单及计费责任',
    RECEIPT_ORDINARY_CLASSIFIED: '收料确认为普通采购',
    RECEIPT_REVERSED: '收料作废 / 冲销',
    INVENTORY_MOVEMENT_CREATED: '库存流水登记',
    INVENTORY_PRICE_CONFIRMED: '入库单价核实',
    INVENTORY_LOCATION_CHANGED: '库存调仓',
    STOCKTAKE_CREATED: '生成盘点单',
    STOCKTAKE_SAVE: '盘点草稿保存',
    STOCKTAKE_CONFIRM: '盘点确认提交并入账',
    STOCKTAKE_SUBMIT: '盘点提交复核',
    STOCKTAKE_APPROVE: '盘点复核入账',
    STOCKTAKE_RETURN: '盘点退回重盘',
    STOCKTAKE_CANCEL: '盘点取消',
    INVENTORY_BULK_OUTBOUND_CREATED: '批量出库',
    INVENTORY_MOVEMENT_REVERSED: '库存流水冲销',
    HISTORY_INVENTORY_IMPORTED: '历史库存导入',
    HISTORY_INVENTORY_BATCH_REVERSED: '期初库存整批撤销',
    IMPORT_BATCH_CREATED: '导入批次创建',
    SCHEDULE_IMPORT_UNDONE: '整批撤销排期导入',
    UNMATCHED_DELIVERY_IMPORT_DELETED: '未匹配送货导入删除',
    EXCEPTION_STATUS_UPDATED: '异常状态更新',
    CLOSING_GENERATED: '月结草稿生成',
    CLOSING_PENDING: '月结提交核对',
    CLOSING_CONFIRMED: '月结确认',
    CLOSING_LOCKED: '最终锁账',
    CLOSING_UNLOCKED: '主管解锁月结',
    CARTON_MARK_TEMPLATE_CREATED: '唛头模板创建',
    CARTON_MARK_TEMPLATE_RECHECKED: '唛头模板复核',
  } as Record<string, string>)[eventType] ?? (serverLabel && serverLabel !== eventType ? serverLabel : '其他纸箱操作')
}

function auditEntityLabel(row: CartonAuditEventResponse) {
  const detail = row.detail
  const orderNo = row.entity_type === 'carton_order'
    ? orderRecords.value.find((order) => order.id === row.entity_id)?.order_no
    : ''
  return String(detail.order_no || orderNo || detail.receipt_no || detail.document_no || row.entity_id)
}

function clearAuditFilters() {
  auditPage.value = 1
  auditSort.value = 'DESC'
  auditSearch.value = ''
  auditEventFilter.value = 'ALL'
  auditActorFilter.value = 'ALL'
  auditDateFrom.value = ''
  auditDateTo.value = ''
}

function auditDetailSummary(detail: Record<string, unknown>) {
  if (typeof detail.to_location === 'string') {
    return `${detail.customer_name || ''} · 合同 ${detail.contract_no || '—'} · 货号 ${detail.item_no || '—'} · 仓位：${detail.from_location || '未设置'} → ${detail.to_location} · ${detail.reason || ''}`
  }
  const preferredKeys = ['reason', 'change_reason', 'additional_quantity', 'reduction_quantity', 'before_quantity', 'after_quantity', 'old_quantity', 'new_quantity', 'status', 'receipt_no', 'document_no', 'count']
  const entries = preferredKeys
    .filter((key) => detail[key] !== undefined && detail[key] !== null && detail[key] !== '')
    .map((key) => `${({
      reason: '原因',
      change_reason: '修改原因',
      additional_quantity: '追加数量',
      reduction_quantity: '减少数量',
      before_quantity: '调整前数量',
      after_quantity: '调整后数量',
      old_quantity: '原数量',
      new_quantity: '新数量',
      status: '状态',
      receipt_no: '收料单',
      document_no: '单据号',
      count: '条数',
    } as Record<string, string>)[key] ?? key}：${String(detail[key])}`)
  const before = detail.before && typeof detail.before === 'object' ? detail.before as Record<string, unknown> : null
  const after = detail.after && typeof detail.after === 'object' ? detail.after as Record<string, unknown> : null
  if (before && after) {
    const changeLabels: Record<string, string> = {
      customer_code: '客户',
      contract_no: '合同号',
      item_no: '货号',
      product_order_quantity: '产品数量',
      order_date: '下单日期',
      customer_due_date: '客户交期',
      due_date: '计划交期',
      note: '备注',
      lines: '纸品明细',
    }
    const changes = Object.keys(changeLabels)
      .filter((key) => JSON.stringify(before[key]) !== JSON.stringify(after[key]))
      .map((key) => key === 'lines'
        ? `${changeLabels[key]}已变更`
        : `${changeLabels[key]}：${String(before[key] ?? '—')} → ${String(after[key] ?? '—')}`)
    if (changes.length) entries.push(`变更：${changes.join('；')}`)
  }
  return entries.join(' · ') || JSON.stringify(detail)
}

function openBulkCancelOrders() {
  if (!selectedOrdersCanCancel.value) {
    actionMessage.value = selectedOrders.value.length
      ? '批量取消只允许选择尚无收料及在途送货的订单；已发布订单须由供应商确认收到停止通知。'
      : '请先勾选需要批量取消的订单。'
    return
  }
  if (selectedSpecialOrderIds.value.length) { openUnifiedBatch('CANCEL', selectedUnifiedEntries.value); return }
  cancelOrderNo.value = '__BULK__'
  cancelOrderReason.value = ''
}

function toggleVisibleOrders(selected: boolean) {
  const visibleOrderNos = displayedUnifiedEntries.value.flatMap(entry => entry.order ? [entry.order.id] : [])
  const specials = displayedUnifiedEntries.value.flatMap(entry => entry.special ? [entry.special.id] : [])
  selectedSpecialOrderIds.value = selected ? [...new Set([...selectedSpecialOrderIds.value, ...specials])] : selectedSpecialOrderIds.value.filter(id => !specials.includes(id))
  selectedOrderNos.value = selected
    ? [...new Set([...selectedOrderNos.value, ...visibleOrderNos])]
    : selectedOrderNos.value.filter((orderNo) => !visibleOrderNos.includes(orderNo))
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

function toggleVisibleInventoryBalances(selected: boolean) {
  const visibleIds = inventoryBalances.value.filter((row) => row.balance > 0).map((row) => row.id)
  selectedInventoryTargetIds.value = selected
    ? [...new Set([...selectedInventoryTargetIds.value, ...visibleIds])]
    : selectedInventoryTargetIds.value.filter((id) => !visibleIds.includes(id))
}

function clearInventoryBalanceFilters() {
  inventoryBalanceSort.value = 'DEFAULT'
  inventoryBusinessKind.value = 'ALL'; inventoryPaperType.value = ''; inventoryUnit.value = ''
  warehouseFilter.value = ''; locationFilter.value = ''
  selectedCustomer.value = '全部客户'
  globalSearch.value = ''
  inventoryBalanceDateRange.value = { start: undefined, end: undefined }
}

function receiptReplacementOptions(row: ReceiptReviewLine) {
  return orderRecords.value.flatMap(order => order.lines).find(line => line.id === row.orderLineId)?.replenishment_options ?? []
}
function receiptReplacementNeedsReview(row: ReceiptReviewLine) {
  return orderRecords.value.flatMap(order => order.lines).find(line => line.id === row.orderLineId)?.replenishment_review_required
}
function receiptReplacement(row: ReceiptReviewLine) {
  return receiptReplacementOptions(row).find(option => option.replenishment_issue_id === row.replenishmentIssueId)
}
function freeReplacement(row: ReceiptReviewLine) {
  return (receiptReplacement(row)?.responsibility ?? row.replacementResponsibility) === 'SUPPLIER'
}
function hasExplicitZeroReceiptPrice(row: ReceiptReviewLine) {
  return row.unitPrice !== '' && Number(row.unitPrice) === 0
}
function clearReceiptZeroPriceChoice(row: ReceiptReviewLine, event: Event) {
  if ((event.target as HTMLInputElement).valueAsNumber !== 0) row.zeroPriceKind = undefined
}
function changeReceiptReplacement(row: ReceiptReviewLine) {
  const option = receiptReplacement(row)
  row.replacementResponsibility = option?.responsibility
  row.replacementDocumentNo = option?.document_no
  const original = orderRecords.value.flatMap(order => order.lines).find(line => line.id === row.orderLineId)
  const ordinary = Math.max(0, Number(original?.remaining_quantity ?? row.remainingQuantity) - Number(original?.pending_received_quantity ?? 0)
    - receiptReplacementOptions(row).reduce((sum, item) => sum + Number(item.remaining_quantity), 0))
  row.remainingQuantity = option ? Number(option.remaining_quantity) : ordinary
  row.deliveryQuantity = Math.min(row.deliveryQuantity, row.remainingQuantity)
  row.receivedQuantity = Math.min(row.receivedQuantity, row.deliveryQuantity)
  row.damagedQuantity = 0; row.rejectedQuantity = 0; row.unusableQuantity = 0; row.allocations = []
  row.unitPrice = freeReplacement(row) ? 0 : derivedManualReceipt(row) ? '' : Number(original?.unit_price ?? 0)
  if (derivedManualReceipt(row)) row.zeroPriceKind = undefined
}
function paperProtectedQuantity(line: CartonOrderResponse['lines'][number]) {
  if (line.maximum_reducible_quantity != null) return Math.max(0, Number(line.required_quantity) - Number(line.maximum_reducible_quantity))
  return Number(line.received_quantity) + Number(line.pending_received_quantity ?? pendingReceiptQuantity(line.id))
}
function validatePaperTargets(order: CartonOrderResponse, targets: Record<string, number | string>, increasing: boolean) {
  let changed = false
  for (const line of order.lines) {
    const target = targets[line.id], value = Number(target), current = Number(line.required_quantity)
    if (target === '' || target == null || !Number.isFinite(value) || value < 0 || Math.abs(value * 10000 - Math.round(value * 10000)) > 0.00001 || (increasing ? value < current : value > current || value < paperProtectedQuantity(line))) {
      reportActionFailure(increasing ? '请填写每条纸品的调整后需求量，追加不能低于当前需求。' : '减单目标不能超过当前需求，也不能低于已收和待确认数量。')
      return false
    }
    if (value !== current) changed = true
  }
  if (!changed) reportActionFailure('纸品需求数量没有变化。')
  return changed
}
const appendByPaper = ref(false), reduceByPaper = ref(false)
const undoOrder = ref<CartonOrderResponse | null>(null)
const undoIssue = ref('')
const undoReason = ref('')
const undoBusy = ref(false)
let undoRequestId = ''
function openUndoReplenishment(number: string) {
  const order = orderRecords.value.find(item => item.order_no === number)
  if (!order?.undoable_replenishments?.length || !canIssuePurchaseOrders.value || !canWriteCartonInventory.value || !responsibleForOrder(number)) return
  undoOrder.value = order
  undoIssue.value = order.undoable_replenishments[0]!.issue_id
  undoReason.value = ''
  undoRequestId = createRandomUuid()
  openOrderMoreMenu.value = ''
}
async function confirmUndoReplenishment() {
  const order = undoOrder.value
  if (!apiConnected.value || !order || undoBusy.value || order.factory_id !== selectedFactoryId.value
    || !canIssuePurchaseOrders.value || !canWriteCartonInventory.value || !responsibleForOrder(order.order_no)) return
  undoBusy.value = true
  try {
    await cartonProcurementApi.undoReplenishment(order, undoIssue.value, undoReason.value.trim(), undoRequestId)
    undoOrder.value = null
    await refreshAfterSavedAction('补单已撤销，原坏损库存已回补，已通知东康停供。', order.factory_id)
  } catch (error) { reportActionFailure(getApiErrorMessage(error)) }
  finally { undoBusy.value = false }
}

function switchQuantityTab(orderNo: string, tab: 'append' | 'reduce') {
  if (!apiConnected.value || appendingOrder.value || reducingOrder.value) return
  if (tab === 'append' && canAppendOrder(orderNo)) {
    reduceOrderNo.value = ''
    openAppendOrder(orderNo)
  } else if (tab === 'reduce' && canReduceSubmittedOrder(orderNo)) {
    appendOrderNo.value = ''
    openReduceOrder(orderNo)
  }
}

function openAppendOrder(orderNo: string) {
  const order = orderRecords.value.find((item) => item.order_no === orderNo)
  if (!order || !canAppendOrder(orderNo)) {
    reportActionFailure(['PENDING_SUPPLIER', 'PARTIALLY_RECEIVED', 'COMPLETED'].includes(order?.status ?? '')
      ? '你没有当前厂区已锁定订单的追加权限。'
      : '该订单当前不能追加。')
    return
  }
  appendOrderNo.value = orderNo
  appendOrderQuantity.value = 0
  appendByPaper.value = order.quantity_basis === 'EXPLICIT'
  Object.keys(appendLineTargets).forEach(key => delete appendLineTargets[key])
  order.lines.forEach(line => { appendLineTargets[line.id] = Number(line.required_quantity) })
  appendOrderReason.value = DEFAULT_APPEND_ORDER_REASON
  appendOrderCustomerDueDate.value = order.customer_due_date ?? ''
  appendOrderDueDate.value = order.due_date
}

async function confirmAppendOrder() {
  if (!apiConnected.value || !canAppendOrder(appendOrderNo.value)) return
  clearActionNotice()
  const factoryId = selectedFactoryId.value
  const order = orderRecords.value.find((item) => item.order_no === appendOrderNo.value)
  if (!order || (!appendByPaper.value && appendOrderQuantity.value <= 0)) {
    reportActionFailure('追加数量必须大于 0。')
    return
  }
  if (appendOrderCustomerDueDate.value && appendOrderCustomerDueDate.value < order.order_date) {
    reportActionFailure('追加订单的客户交期不能早于原订单的下单日期。')
    return
  }
  if (appendByPaper.value && !validatePaperTargets(order, appendLineTargets, true)) return
  appendingOrder.value = true
  try {
    const wasCompleted = order.status === 'COMPLETED'
    const saved = await cartonProcurementApi.appendOrder(
      factoryId,
      order,
      appendByPaper.value ? null : appendOrderQuantity.value,
      appendOrderReason.value.trim() || DEFAULT_APPEND_ORDER_REASON,
      calculatedAppendOrderDueDate.value,
      appendOrderCustomerDueDate.value,
      ...(appendByPaper.value ? [order.lines.map(line => ({ order_line_id: line.id, required_quantity: Number(appendLineTargets[line.id]) }))] : []),
    )
    if (factoryId !== selectedFactoryId.value) return
    replaceOrderState(saved)
    appendOrderNo.value = ''
    const message = appendByPaper.value ? `订单 ${saved.order_no} 已按逐纸品目标数量追加，新增需求可继续收料。` : wasCompleted
      ? `订单 ${saved.order_no} 已追加 ${formatNumber(appendOrderQuantity.value)} 件，并已恢复为“部分到货”，可继续登记新增数量。`
      : `订单 ${saved.order_no} 已追加 ${formatNumber(appendOrderQuantity.value)} 件，追加订单复核提醒和操作记录已生成。`
    await refreshAfterSavedAction(message, factoryId)
  } catch (error) {
    if (factoryId === selectedFactoryId.value) reportActionFailure(`订单追加失败：${getApiErrorMessage(error)}`)
  } finally {
    appendingOrder.value = false
  }
}

function openReduceOrder(orderNo: string) {
  const order = orderRecords.value.find((item) => item.order_no === orderNo)
  if (!order || !canReduceSubmittedOrder(orderNo)) {
    reportActionFailure(['PENDING_SUPPLIER', 'PARTIALLY_RECEIVED'].includes(order?.status ?? '')
      ? '减单需要当前厂区的订单调整权限或订单与库存操作权限，且不能低于已入库及待确认收料数量。'
      : '当前订单状态不能减单。')
    return
  }
  reduceOrderNo.value = orderNo
  reduceOrderQuantity.value = 0
  reduceByPaper.value = order.quantity_basis === 'EXPLICIT'
  Object.keys(reduceLineTargets).forEach(key => delete reduceLineTargets[key])
  order.lines.forEach(line => { reduceLineTargets[line.id] = Number(line.required_quantity) })
  reduceOrderReason.value = DEFAULT_REDUCE_ORDER_REASON
}

async function confirmReduceOrder() {
  if (!apiConnected.value || !canReduceSubmittedOrder(reduceOrderNo.value)) return
  clearActionNotice()
  const factoryId = selectedFactoryId.value
  const order = orderRecords.value.find((item) => item.order_no === reduceOrderNo.value)
  const maximumReduction = order ? maximumReducibleProductQuantity(order) : 0
  if (!order || (!reduceByPaper.value && (reduceOrderQuantity.value <= 0 || reduceOrderQuantity.value > maximumReduction))) {
    reportActionFailure(`减单数量必须大于 0，且不能超过可减数量 ${formatNumber(maximumReduction)}。`)
    return
  }
  if (reduceByPaper.value && !validatePaperTargets(order, reduceLineTargets, false)) return
  const reductionQuantity = reduceOrderQuantity.value
  reducingOrder.value = true
  try {
    const wasPartiallyReceived = order.status === 'PARTIALLY_RECEIVED'
    const saved = await cartonProcurementApi.reduceOrder(
      factoryId,
      order,
      reduceByPaper.value ? null : reductionQuantity,
      reduceOrderReason.value.trim() || DEFAULT_REDUCE_ORDER_REASON,
      ...(reduceByPaper.value ? [order.lines.map(line => ({ order_line_id: line.id, required_quantity: Number(reduceLineTargets[line.id]) }))] : []),
    )
    if (factoryId !== selectedFactoryId.value) return
    replaceOrderState(saved)
    reduceOrderNo.value = ''
    const message = saved.status === 'CANCELLED'
      ? `订单 ${saved.order_no} 已减至 0 并转为已取消（退单），操作记录已保存。`
      : wasPartiallyReceived && saved.status === 'COMPLETED'
        ? `订单 ${saved.order_no} 已退掉全部未入库数量，现有入库量已满足调整后订单，状态转为“全部到货”。`
        : reduceByPaper.value ? `订单 ${saved.order_no} 已按逐纸品目标数量减单；已收料及待确认数量保持不变。` : `订单 ${saved.order_no} 已减少 ${formatNumber(reductionQuantity)} 件，纸箱需求量已重新计算并留痕。`
    await refreshAfterSavedAction(message, factoryId)
  } catch (error) {
    if (factoryId === selectedFactoryId.value) reportActionFailure(`订单减单失败：${getApiErrorMessage(error)}`)
  } finally {
    reducingOrder.value = false
  }
}

async function exportPurchaseOrder(orderNo: string) {
  if (!apiConnected.value || exportingOrderNo.value) return
  exportingOrderNo.value = orderNo
  const factoryId = selectedFactoryId.value
  try {
    const blob = await cartonProcurementApi.exportPurchaseOrder(factoryId, orderNo)
    if (factoryId !== selectedFactoryId.value) return
    downloadWorkbook(blob, `${orderNo}_纸箱采购单.xlsx`)
    actionMessage.value = `${orderNo} 采购单已生成并开始下载。`
  } catch (error) {
    const reason = await getApiErrorMessageAsync(error)
    if (factoryId === selectedFactoryId.value) reportActionFailure(`采购单导出失败：${reason}`)
  } finally {
    exportingOrderNo.value = ''
  }
}

function purchaseOrderTypeLabel(type: CartonPurchaseOrderContextResponse['pending_type'] | CartonPurchaseOrderIssueResponse['document_type']) {
  return {
    NONE: '暂无待生成变更',
    LEGACY_BASELINE: '历史累计基线',
    INITIAL: '首次采购单',
    APPEND: '追加采购单',
    REDUCE: '减单通知',
    ADJUSTMENT: '采购变更单',
  }[type]
}

function signedQuantity(value: string | number | null) {
  if (value === null) return '未记录'
  const quantity = Number(value || 0)
  return `${quantity > 0 ? '+' : ''}${formatNumber(quantity)}`
}

async function loadPurchaseOrderContext(savedMessage = '') {
  if (!purchaseOrderDialogNo.value || !apiConnected.value) return
  loadingPurchaseOrderContext.value = true
  const factoryId = selectedFactoryId.value, orderNo = purchaseOrderDialogNo.value
  try {
    const context = await cartonProcurementApi.getPurchaseOrderContext(
      factoryId,
      orderNo,
    )
    if (factoryId !== selectedFactoryId.value || orderNo !== purchaseOrderDialogNo.value) return
    purchaseOrderContextRecord.value = context
  } catch (error) {
    if (factoryId !== selectedFactoryId.value || orderNo !== purchaseOrderDialogNo.value) return
    reportActionFailure(`${savedMessage}采购单记录读取失败：${getApiErrorMessage(error)}`, savedMessage ? 'warning' : 'error')
    purchaseOrderContextRecord.value = null
  } finally {
    loadingPurchaseOrderContext.value = false
  }
}

async function openPurchaseOrderDialog(orderNo: string) {
  clearActionNotice()
  purchaseOrderDialogNo.value = orderNo
  purchaseOrderContextRecord.value = null
  await loadPurchaseOrderContext()
}

function closePurchaseOrderDialog() {
  if (issuingPurchaseOrder.value || downloadingPurchaseOrderIssueId.value) return
  purchaseOrderDialogNo.value = ''
  purchaseOrderContextRecord.value = null
}

async function issuePendingPurchaseOrder() {
  const order = purchaseOrderDialogRecord.value
  const context = purchaseOrderContextRecord.value
  if (!apiConnected.value || !order || !context?.can_generate || !canIssuePurchaseOrders.value || !responsibleForCustomer(order.customer_code) || issuingPurchaseOrder.value) return
  issuingPurchaseOrder.value = true
  const factoryId = selectedFactoryId.value
  let issuedDocumentNo = ''
  try {
    const result = await cartonProcurementApi.issuePurchaseOrder(factoryId, order)
    issuedDocumentNo = result.documentNo
    if (factoryId !== selectedFactoryId.value) return
    downloadWorkbook(result.blob, `${result.documentNo}_${purchaseOrderTypeLabel(context.pending_type)}.xlsx`)
    actionMessage.value = `${result.documentNo} ${purchaseOrderTypeLabel(context.pending_type)}已固定生成并开始下载。`
    await loadPurchaseOrderContext(`${result.documentNo} 已生成并开始下载。`)
  } catch (error) {
    const reason = await getApiErrorMessageAsync(error)
    if (factoryId === selectedFactoryId.value) reportActionFailure(issuedDocumentNo
      ? `${issuedDocumentNo} 已生成，但文件下载失败：${reason}。请从采购单历史重新下载，勿重复生成。`
      : `供应商采购单生成失败：${reason}`, issuedDocumentNo ? 'warning' : 'error')
  } finally {
    issuingPurchaseOrder.value = false
  }
}

async function downloadPurchaseOrderIssue(issue: CartonPurchaseOrderIssueResponse) {
  if (!purchaseOrderDialogNo.value || downloadingPurchaseOrderIssueId.value) return
  downloadingPurchaseOrderIssueId.value = issue.id
  const factoryId = selectedFactoryId.value, orderNo = purchaseOrderDialogNo.value
  try {
    const blob = await cartonProcurementApi.downloadPurchaseOrderIssue(
      factoryId,
      orderNo,
      issue.id,
    )
    if (factoryId !== selectedFactoryId.value || orderNo !== purchaseOrderDialogNo.value) return
    downloadWorkbook(blob, `${issue.document_no}_${(issue.is_replenishment ? '补单采购单' : purchaseOrderTypeLabel(issue.document_type))}.xlsx`)
    actionMessage.value = `${issue.document_no} 已按原生成版本重新下载。`
  } catch (error) {
    const reason = await getApiErrorMessageAsync(error)
    if (factoryId === selectedFactoryId.value && orderNo === purchaseOrderDialogNo.value) reportActionFailure(`采购单历史下载失败：${reason}`)
  } finally {
    downloadingPurchaseOrderIssueId.value = ''
  }
}

async function downloadPurchaseOrderBatch(issue: CartonPurchaseOrderIssueResponse) {
  const batch = issue.purchase_order_batch
  if (!batch || downloadingPurchaseOrderIssueId.value) return
  const factoryId = selectedFactoryId.value
  downloadingPurchaseOrderIssueId.value = batch.id
  try {
    const blob = await cartonProcurementApi.downloadPurchaseOrderBatch(factoryId, batch.id)
    if (selectedFactoryId.value !== factoryId) return
    downloadWorkbook(blob, `${batch.document_no}_合并采购单.xlsx`)
    actionMessage.value = `${batch.document_no} 已按原合并采购单重新下载，包含 ${batch.order_count} 张订单。`
  } catch (error) {
    const reason = await getApiErrorMessageAsync(error)
    if (selectedFactoryId.value === factoryId) reportActionFailure(`合并采购单下载失败：${reason}`)
  } finally {
    downloadingPurchaseOrderIssueId.value = ''
  }
}

async function exportCumulativePurchaseOrderReference() {
  if (!purchaseOrderDialogNo.value) return
  await exportPurchaseOrder(purchaseOrderDialogNo.value)
}

function downloadWorkbook(blob: Blob, filename: string) {
  if (!(blob instanceof Blob) || blob.size === 0) {
    throw new Error('后端未返回有效的采购单文件')
  }

  const url = window.URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  link.style.display = 'none'
  document.body.appendChild(link)
  try {
    link.click()
  } catch (error) {
    window.URL.revokeObjectURL(url)
    throw error
  } finally {
    link.remove()
  }

  // Chromium may not consume the blob URL until after the click task has
  // completed. Revoking immediately can make the download appear to do
  // nothing, especially inside the in-app browser.
  window.setTimeout(() => window.URL.revokeObjectURL(url), 30_000)
}

async function exportSelectedPurchaseOrders() {
  const factoryId = selectedFactoryId.value
  if (!selectedOrderNos.value.length || exportingSelectedOrders.value) return
  if (!apiConnected.value) {
    combinedPurchaseOrderTone.value = 'error'
    combinedPurchaseOrderMessage.value = '后端未连接，当前订单不能导出；请刷新页面或重新登录后再试。'
    return
  }

  const orderNos = selectedOrders.value.map((order) => order.order_no)
  if (orderNos.length !== selectedOrderNos.value.length) {
    combinedPurchaseOrderTone.value = 'error'
    combinedPurchaseOrderMessage.value = '所选订单已发生变化，请刷新订单列表后重新勾选。'
    return
  }

  exportingSelectedOrders.value = true
  combinedPurchaseOrderTone.value = 'progress'
    combinedPurchaseOrderMessage.value = `正在合并生成 ${orderNos.length} 张订单的累计对账表，请稍候…`
  try {
    const blob = await cartonProcurementApi.exportPurchaseOrders(factoryId, orderNos)
    if (factoryId !== selectedFactoryId.value) return
    downloadWorkbook(blob, `纸箱累计对账表_${businessTodayIso()}.xlsx`)
    combinedPurchaseOrderTone.value = 'success'
    combinedPurchaseOrderMessage.value = `已将 ${orderNos.length} 张订单合并为累计对账表，文件已开始下载；该文件不代表新增下单。`
    actionMessage.value = `已将 ${orderNos.length} 张订单合并导出为累计对账表。`
  } catch (error) {
    const message = `合并导出失败：${await getApiErrorMessageAsync(error)}`
    if (factoryId !== selectedFactoryId.value) return
    combinedPurchaseOrderTone.value = 'error'
    combinedPurchaseOrderMessage.value = `${message}。请刷新订单列表后重试。`
    reportActionFailure(message)
  } finally {
    exportingSelectedOrders.value = false
  }
}

function triggerHistoryOrderImport() {
  historyOrderFileInput.value?.click()
}

async function handleHistoryOrderFile(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  if (!/\.(xlsx|xlsm|xls)$/i.test(file.name)) {
    reportActionFailure('历史订单仅支持 Excel 文件，请使用系统映射模板填写后再导入。')
    return
  }

  orderImportKind.value = ''
  historyImportFile.value = file
}
async function completeHistoryImport(result: import('@/api/cartonProcurement').CartonHistoryOrderImportResponse) {
  historyImportFile.value = null
  const message = `历史订单“${result.original_filename}”已导入 ${result.imported_count} 张、${result.imported_line_count} 条纸品，重复跳过 ${result.skipped_count} 张。历史订单已直接进入待收料，无需再次确认锁定或生成采购单。`
  await refreshAfterSavedAction(message)
}
watch(selectedFactoryId, () => { historyImportFile.value = null })

function mapInspectionPreview(row: CartonImportPreviewRow, index: number): InspectionReminderRow {
  const result = ({
    READY: '纸箱已备齐',
    UPCOMING: '待提前交货',
    DUE_SOON: '交货临近',
    OVERDUE: '交货已逾期',
    MISSING_ORDER: '未匹配订单',
    AMBIGUOUS: '待人工关联',
    INVALID_DATE: '送货日期待补充',
    REVIEW_REQUIRED: '待人工确认',
  } as Record<string, string>)[row.reminder_status ?? ''] ?? '待核对'
  const tone: CartonTone = row.reminder_status === 'READY'
    ? 'green'
    : ['OVERDUE', 'MISSING_ORDER'].includes(row.reminder_status ?? '')
      ? 'red'
      : ['DUE_SOON', 'AMBIGUOUS', 'INVALID_DATE'].includes(row.reminder_status ?? '')
        ? 'amber'
        : 'blue'
  return {
    ...mapWeeklyPreview(row, index),
    id: `INSP-${row.source_sheet ?? 'S'}-${row.source_row ?? index + 1}`,
    result,
    tone,
    inspectionStartDate: row.inspection_start_date ?? '',
    requiredDeliveryDate: row.required_delivery_date ?? '',
    advanceDays: Number(row.advance_days ?? inspectionAdvanceDays.value),
    daysUntilDelivery: row.days_until_delivery ?? null,
    orderStatus: row.order_status ?? '',
    reminderStatus: row.reminder_status ?? 'INVALID_DATE',
  }
}

async function openingInventoryImported(result: import('@/api/cartonProcurement').CartonHistoryInventoryImportResponse) {
  const factory = selectedFactoryId.value
  const message = `期初库存已入账 ${result.imported_count} 行，跳过 ${result.skipped_count} 行。`
  try {
    await refreshInventoryLedger()
    if (factory === selectedFactoryId.value) actionMessage.value = message
  } catch (error) {
    if (factory === selectedFactoryId.value) reportActionFailure(`${message} 库存列表刷新失败：${getApiErrorMessage(error)}。请刷新查看；不要重复登记。`, 'warning')
  }
}

function openInventoryRelocation(row: InventoryBalanceRow, event: Event) {
  inventoryDialogTrigger.value = event.currentTarget as HTMLElement | null
  relocationTarget.value = { ...row }
  relocationLocation.value = ''
  relocationQuantity.value = row.balance
  relocationNote.value = ''
  relocationFeedback.value = ''
  showInventoryRelocation.value = true
}

async function submitInventoryRelocation() {
  if (!apiConnected.value) return
  const target = relocationTarget.value
  const factoryId = selectedFactoryId.value
  if (!target || relocationBusy.value) return
  const location = relocationLocation.value.trim()
  if (!location || location === target.locationId) {
    relocationFeedback.value = !location ? '请填写目标仓位。' : '目标仓位与当前仓位相同。'
    return
  }
  if (!Number.isFinite(relocationQuantity.value) || relocationQuantity.value <= 0 || relocationQuantity.value > target.balance
    || Math.abs(relocationQuantity.value * 10000 - Math.round(relocationQuantity.value * 10000)) > 0.00001) {
    relocationFeedback.value = '调仓数量须大于零、不超过本仓结存，最多四位小数。'
    return
  }
  relocationBusy.value = true
  relocationFeedback.value = ''
  try {
    const result = await cartonPositionsApi.transfer({
      factory_id: factoryId, position_key: target.id,
      expected_position_revision: target.positionRevision || 0,
      location_id: location, quantity: relocationQuantity.value, note: relocationNote.value.trim(),
    })
    if (selectedFactoryId.value !== factoryId || relocationTarget.value !== target) return
    actionMessage.value = `调仓完成：${result.from_location} → ${result.to_location}，${result.quantity} ${target.unit}；总库存不变。`
    showInventoryRelocation.value = false
    try {
      await refreshInventoryLedger()
    } catch (error) {
      if (selectedFactoryId.value === factoryId) reportActionFailure(`${actionMessage.value} 库存列表刷新失败：${getApiErrorMessage(error)}。可稍后点击刷新，勿重复调仓。`, 'warning')
    }
  } catch (error) {
    if (selectedFactoryId.value !== factoryId || relocationTarget.value !== target) return
    relocationFeedback.value = `调仓失败：${getApiErrorMessage(error)}`
  } finally {
    relocationBusy.value = false
  }
}

const mobileIssueEditor = ref(false)
const mobileIssuePhotoOpen = ref(false)
const mobileIssueRequested = ref<Record<string, string>>({})
function toggleMobileIssuePosition(id: string) {
  if (selectedInventoryTargetIds.value.includes(id)) removeMobileIssuePosition(id)
  else selectedInventoryTargetIds.value = [...selectedInventoryTargetIds.value, id]
}
function removeMobileIssuePosition(id: string) {
  selectedInventoryTargetIds.value = selectedInventoryTargetIds.value.filter(value => value !== id)
  delete inventoryBulkQuantities.value[id]
  delete bulkWorkshops.value[id]
  delete mobileIssueRequested.value[id]
  inventoryOperationFeedback.value = ''
  if (!selectedInventoryTargetIds.value.length) setInventoryDialogOpen(false)
}
function openInventoryOperation(targetId: string, bulk: boolean, event?: Event) {
  const mobile = mobileWorkspace.value === 'issue' && bulk
  const resumeMobile = mobile && mobileIssueEditor.value
  inventoryDialogTrigger.value = (event?.currentTarget ?? document.activeElement) as HTMLElement | null
  if (!resumeMobile) {
    outboundKind.value = 'USAGE'
    inventoryReturnDate.value = ''
    outboundWorkshop.value = ''; bulkWorkshops.value = {}
    inventoryOperationDocumentNo.value = ''
    inventoryOperationReason.value = '客户要货'
    mobileIssueRequested.value = {}
  }
  inventoryBulkMode.value = bulk
  inventoryBulkQuantities.value = bulk
    ? Object.fromEntries(selectedInventoryBalances.value.map((row) => [
      row.id, resumeMobile ? inventoryBulkQuantities.value[row.id] ?? '' : '',
    ]))
    : {}
  mobileIssueEditor.value = mobile
  if (mobileIssueEditor.value) inventoryDialogTrigger.value?.blur()
  selectInventoryTarget(targetId)
  showInventoryOperation.value = true
}

function applyMobileIssuePhoto(draft: IssuePhotoDraft) {
  if (!mobileIssueReady.value || mobileWorkspace.value !== 'issue') return
  if (mobileIssueEditor.value && inventoryOperationDocumentNo.value.trim()
    && inventoryOperationDocumentNo.value.trim() !== draft.documentNo) return
  const available = new Set(localInventoryBalances.filter(row => row.balance > 0).map(row => row.id))
  const positions = draft.positions.filter(id => available.has(id))
  if (!positions.length) return
  selectedInventoryTargetIds.value = [...new Set([...selectedInventoryTargetIds.value, ...positions])]
  openInventoryOperation('', true)
  if (draft.documentNo && !inventoryOperationDocumentNo.value.trim()) inventoryOperationDocumentNo.value = draft.documentNo
  mobileIssueRequested.value = Object.fromEntries(positions.flatMap(id => draft.requested[id] ? [[id, draft.requested[id]]] : []))
}

function clearMobileIssueSelection() {
  selectedInventoryTargetIds.value = []
  mobileIssueEditor.value = false
  mobileIssueRequested.value = {}
}

function setInventoryDialogOpen(open: boolean) {
  if (!inventoryOperationBusy.value) showInventoryOperation.value = open
}

function restoreInventoryFocus(event: Event) {
  event.preventDefault()
  inventoryDialogTrigger.value?.focus()
}

function focusMobileIssue(event: Event) {
  if (!mobileIssueEditor.value) return
  event.preventDefault()
  if (event.target instanceof HTMLElement) event.target.focus({ preventScroll: true })
}

function selectInventoryTarget(targetId: string) {
  inventoryTargetId.value = targetId
  const target = localInventoryBalances.find((row) => row.id === targetId)
  inventoryOperationLocation.value = target?.location ?? ''
  inventoryOperationQuantity.value = ''
  inventoryOperationFeedback.value = ''
}

async function refreshInventoryLedger() {
  const message = actionMessage.value, factory = selectedFactoryId.value
  const result = await loadBackendData(selectedFactoryId.value, { supersede: true })
  if (selectedFactoryId.value === factory) actionMessage.value = message
  if (result && !result.success) throw new Error(result.error)
}

async function submitInventoryOperation() {
  if (!apiConnected.value) return
  if (inventoryOperationBusy.value) return
  if (outboundKind.value === 'RETURN' && (!inventoryReturnDate.value || inventoryReturnDate.value > businessTodayIso())) {
    inventoryOperationFeedback.value = '请填写不晚于今天的实际退货交接日期。'
    return
  }
  const target = selectedInventoryBalance.value
  const amount = Number(inventoryOperationQuantity.value)
  if (!target) {
    inventoryOperationFeedback.value = '请先选择需要出库的库存记录。'
    return
  }
  if (!Number.isFinite(amount) || amount <= 0) {
    inventoryOperationFeedback.value = '出库数量必须大于 0。'
    return
  }
  if (!inventoryOperationDocumentNo.value.trim() || !inventoryOperationReason.value.trim()) {
    inventoryOperationFeedback.value = '请填写来源单据号和业务原因。'
    return
  }
  const factoryId = selectedFactoryId.value
  inventoryOperationBusy.value = true
  inventoryOperationFeedback.value = ''
  try {
    await cartonProcurementApi.createInventoryMovement({
      factory_id: factoryId,
      order_line_id: target.orderLineId,
      reference_movement_id: target.orderLineId ? null : target.latestMovementId,
      movement_type: 'OUTBOUND',
      location_id: target.locationId, issue_kind: outboundKind.value,
      ...(outboundKind.value === 'RETURN' ? { return_date: inventoryReturnDate.value } : {}),
      workshop_id: outboundWorkshop.value,
      quantity: amount,
      location: target.locationId ? '' : inventoryOperationLocation.value.trim(),
      document_no: inventoryOperationDocumentNo.value.trim(),
      reason: inventoryOperationReason.value.trim(),
    })
    if (selectedFactoryId.value !== factoryId) return
    // A successful write stays successful even if the following read fails.
    inventoryOperationQuantity.value = ''
    inventoryOperationDocumentNo.value = ''
    inventoryOperationReason.value = '客户要货'
    inventoryOperationFeedback.value = '出库已登记。'
    actionMessage.value = inventoryOperationFeedback.value
    showInventoryOperation.value = false
    try {
      await refreshInventoryLedger()
    } catch (error) {
      if (selectedFactoryId.value !== factoryId) return
      inventoryOperationFeedback.value += ` 结存刷新失败：${getApiErrorMessage(error)}。请稍后刷新台账，勿重复登记。`
      reportActionFailure(inventoryOperationFeedback.value, 'warning')
    }
    if (selectedFactoryId.value !== factoryId) return
    actionMessage.value = inventoryOperationFeedback.value
  } catch (error) {
    if (selectedFactoryId.value !== factoryId) return
    inventoryOperationFeedback.value = `出库失败：${getApiErrorMessage(error)}`
    reportActionFailure(inventoryOperationFeedback.value)
  } finally {
    inventoryOperationBusy.value = false
  }
}

async function submitBulkInventoryOutbound() {
  if (inventoryOperationBusy.value || !apiConnected.value) return
  if (outboundKind.value === 'RETURN' && (!inventoryReturnDate.value || inventoryReturnDate.value > businessTodayIso())) {
    inventoryOperationFeedback.value = '请填写不晚于今天的实际退货交接日期。'
    return
  }
  if (outboundKind.value === 'OTHER' && !inventoryOperationReason.value.trim()) {
    inventoryOperationFeedback.value = '其他出库请填写具体用途。'
    return
  }
  const rows = selectedInventoryBalances.value
  if (!rows.length || rows.length !== selectedInventoryTargetIds.value.length) {
    inventoryOperationFeedback.value = '请先勾选当前有结存的库存记录。'
    return
  }
  if (!inventoryOperationDocumentNo.value.trim()) {
    inventoryOperationFeedback.value = '批量出库前请填写来源单据号。'
    return
  }
  for (const row of rows) {
    const raw = String(inventoryBulkQuantities.value[row.id] ?? '').trim()
    const amount = Number(raw)
    const label = `${row.poNumber || row.customer} · ${row.itemNo} · ${row.packagingType} · ${row.location || '仓位未设置'}`
    if (!/^\d+(\.\d{1,4})?$/.test(raw) || !Number.isFinite(amount) || amount <= 0) {
      inventoryOperationFeedback.value = `${label}：请填写大于 0 的本次出库数量，最多 4 位小数。`
      return
    }
    if (amount > row.balance) {
      inventoryOperationFeedback.value = `${label}：本次出库数量不能超过当前结存 ${formatNumber(row.balance)} ${row.unit}。`
      return
    }
  }
  const factoryId = selectedFactoryId.value
  inventoryOperationBusy.value = true
  inventoryOperationFeedback.value = ''
  try {
    await cartonProcurementApi.createInventoryMovementsBulk({
      factory_id: factoryId,
      document_no: inventoryOperationDocumentNo.value.trim(),
      reason: inventoryOperationReason.value.trim() || '客户要货',
      issue_kind: outboundKind.value, workshop_id: outboundWorkshop.value,
      ...(outboundKind.value === 'RETURN' ? { return_date: inventoryReturnDate.value } : {}),
      items: rows.map((row) => ({
        order_line_id: row.orderLineId,
        reference_movement_id: row.orderLineId ? null : row.latestMovementId,
        quantity: Number(inventoryBulkQuantities.value[row.id]),
        location_id: row.locationId, workshop_id: bulkWorkshops.value[row.id] || outboundWorkshop.value,
        location: row.locationId ? '' : row.location,
      })),
    })
    if (selectedFactoryId.value !== factoryId) return
    selectedInventoryTargetIds.value = []
    inventoryBulkQuantities.value = {}
    mobileIssueRequested.value = {}
    inventoryOperationDocumentNo.value = ''
    inventoryOperationReason.value = '客户要货'
    inventoryOperationFeedback.value = `已按填写数量批量出库 ${rows.length} 条记录。`
    actionMessage.value = inventoryOperationFeedback.value
    showInventoryOperation.value = false
    try {
      await refreshInventoryLedger()
    } catch (error) {
      if (selectedFactoryId.value !== factoryId) return
      inventoryOperationFeedback.value += ` 结存刷新失败：${getApiErrorMessage(error)}。请稍后刷新台账，勿重复出库。`
      reportActionFailure(inventoryOperationFeedback.value, 'warning')
    }
    if (selectedFactoryId.value !== factoryId) return
    actionMessage.value = inventoryOperationFeedback.value
  } catch (error) {
    if (selectedFactoryId.value !== factoryId) return
    inventoryOperationFeedback.value = `批量出库失败：${getApiErrorMessage(error)}`
    reportActionFailure(inventoryOperationFeedback.value)
  } finally {
    inventoryOperationBusy.value = false
    if (!selectedInventoryTargetIds.value.length) mobileIssueEditor.value = false
  }
}

function bulkOutboundRemaining(row: InventoryBalanceRow) {
  const raw = String(inventoryBulkQuantities.value[row.id] ?? '').trim()
  const amount = Number(raw)
  return raw && Number.isFinite(amount) && amount > 0 && amount <= row.balance
    ? `${Number((row.balance - amount).toFixed(4)).toLocaleString('zh-CN', { maximumFractionDigits: 4 })} ${row.unit}`
    : '—'
}

function movementCanReverse(row: InventoryMovementViewRow) {
  return apiConnected.value
    && canWriteCartonInventory.value
    && !['ORDER_REPLENISHMENT', 'STOCKTAKE'].includes(row.sourceType ?? '')
    && ['OUTBOUND', 'ADJUSTMENT'].includes(row.rawMovementType ?? '')
    && !row.isReversed
    && !localMovements.some((candidate) => candidate.reversalOfMovementId === row.id)
}

function openInventoryReversal(row: InventoryMovementViewRow) {
  reversingMovementId.value = row.id
  reversalReason.value = '原单录入有误，冲销重录'
}

async function confirmInventoryReversal() {
  clearActionNotice()
  if (!reversingMovementId.value || !reversalReason.value.trim()) {
    reportActionFailure('冲销必须填写原因。')
    return
  }
  reversalBusy.value = true
  const factoryId = selectedFactoryId.value, movementId = reversingMovementId.value
  let saved = false
  try {
    await cartonProcurementApi.reverseInventoryMovement(
      factoryId,
      movementId,
      reversalReason.value.trim(),
    )
    saved = true
    if (factoryId !== selectedFactoryId.value) return
    actionMessage.value = `库存流水 ${movementId} 已冲销；原记录未被覆盖。`
    reversingMovementId.value = ''
    reversalReason.value = ''
    await refreshInventoryLedger()
  } catch (error) {
    if (factoryId === selectedFactoryId.value) reportActionFailure(saved
      ? `库存流水 ${movementId} 已冲销，但库存刷新失败：${getApiErrorMessage(error)}。请刷新查看，勿重复冲销。`
      : `库存冲销失败：${getApiErrorMessage(error)}`, saved ? 'warning' : 'error')
  } finally {
    reversalBusy.value = false
  }
}

function clearReceiptHistoryFilters() {
  receiptHistoryStatus.value = 'ALL'
  receiptHistoryDateRange.value = { start: undefined, end: undefined }
  selectedCustomer.value = '全部客户'
  globalSearch.value = ''
}

function showReceiptDetails(receipt: CartonReceiptResponse, pinned = false) {
  if (receiptDetailPinned.value && !pinned) return
  receiptDetailTarget.value = receipt
  receiptDetailPinned.value = pinned
}
let monthlyReceiptGeneration = 0
onBeforeUnmount(() => { monthlyReceiptGeneration++ })
async function openMonthlyReceipt(factory: string, receiptId: string, signal: AbortSignal) {
  if (factory !== selectedFactoryId.value || !canReadRegularCarton.value) return
  const token = ++monthlyReceiptGeneration
  const current = () => token === monthlyReceiptGeneration && !signal.aborted
  try {
    const receipt = await cartonProcurementApi.receiptDetail(factory, receiptId, receiptViewScope, signal)
    if (!current()) return
    if (!receipt || receipt.id !== receiptId || receipt.factory_id !== factory) {
      throw new Error('原收料单已变化或无法读取，请刷新本月对账。')
    }
    showReceiptDetails(receipt, true)
  } catch (cause) {
    if (current()) reportActionFailure(getApiErrorMessage(cause))
  }
}
async function openMonthlyReturn(factory: string, id: string, refundId?: string) {
  const viewer = specialViewerKey.value
  if (factory !== selectedFactoryId.value) return
  try {
    await selectClosingView('RETURNS')
    if (factory === selectedFactoryId.value && viewer === specialViewerKey.value
      && activeTab.value === 'closing' && closingView.value === 'RETURNS') {
      monthlyReturnSource.value = { id, refundId }
    }
  } catch (cause) { reportActionFailure(getApiErrorMessage(cause)) }
}
watch([activeTab, closingView], ([tab, view]) => {
  if (tab !== 'closing' || view !== 'RETURNS') monthlyReturnSource.value = null
  closeReceiptDetails()
}, { flush: 'sync' })
watch([selectedFactoryId, specialViewerKey], () => {
  monthlyReturnSource.value = null; monthlySearch.value = ''
  closeReceiptDetails()
}, { flush: 'sync' })
function closeReceiptDetailPreview() {
  if (!receiptDetailPinned.value) receiptDetailTarget.value = null
}
function closeReceiptDetails() {
  receiptDetailTarget.value = null
  receiptDetailPinned.value = false
}
function continueReceiptDetails() {
  const receipt = receiptDetailTarget.value
  closeReceiptDetails()
  if (receipt) openReceiptHistoryDocument(receipt)
}
watch([selectedFactoryId, activeTab, selectedCustomer, globalSearch, receiptHistoryStatus, receiptHistoryDateRange,
  specialViewerKey, closingView, canReadRegularCarton], () => {
  monthlyReceiptGeneration++
  closeReceiptDetails()
}, { flush: 'sync' })

function openReceiptCorrection(receipt: CartonReceiptResponse) {
  if (!canOperateReceipt(receipt)) { reportActionFailure('需要当前厂区的收料及库存操作权限。'); return }
  receiptCorrectionTarget.value = receipt
  receiptCorrectionReason.value = receipt.status === 'POSTED' ? '' : '收料登记有误，作废重录'
  receiptCorrectionError.value = ''
}

async function openReceiptHistoryDocument(receipt: CartonReceiptResponse, reenter = false) {
  if (reenter && !canOperateReceipt(receipt)) { reportActionFailure('需要当前厂区的收料及库存操作权限后才能重新登记。'); return }
  if (reenter && receipt.status !== 'REVERSED') return
  if (reenter && receipt.delivery_id) {
    legacyReceiptCorrection.value = null
    globalSearch.value = ''
    receiptPage.value = 'SUPPLIER'
    void router.replace(sourceDeliveryRoute(selectedFactoryId.value, receipt.delivery_id))
    return
  }
  const factory = selectedFactoryId.value, viewer = authStore.currentUser?.id, authorization = authStore.authorizationVersion
  try {
    const [orders, locations] = await Promise.all([
      cartonProcurementApi.listOrders(factory, { responsibilityScope: receiptViewScope, orderKind: 'ALL', receiving: true }), cartonPositionsApi.locations(factory),
    ])
    if (factory !== selectedFactoryId.value || viewer !== authStore.currentUser?.id || authorization !== authStore.authorizationVersion) return
    orderRecords.value = orders; localOrders.splice(0, localOrders.length, ...orders.map(mapOrder)); inventoryLocations.value = locations
  } catch (cause) { if (factory === selectedFactoryId.value) reportActionFailure(`收料资料读取失败：${getApiErrorMessage(cause)}`); return }
  const linkedOrders = orderRecords.value.filter((order) => order.lines.some((line) =>
    receipt.lines.some((item) => item.order_line_id === line.id)))
  const missingOrderLine = receipt.lines.some((line) => line.order_line_id
    && !linkedOrders.some((order) => order.lines.some((item) => item.id === line.order_line_id)))
  if (reenter && (missingOrderLine || linkedOrders.some((order) => !['PENDING_SUPPLIER', 'PARTIALLY_RECEIVED'].includes(order.status)))) {
    reportActionFailure('关联订单当前不能收料，请先核对订单状态。')
    return
  }
  receiptEntryMode.value = receipt.lines.every(line => line.customer_code === UNORDERED_CUSTOMER_CODE) ? 'UNORDERED' : 'MANUAL'
  receiptPage.value = 'PENDING'
  receiptBatchId.value = ''
  manualReceiptOrderNos.value = linkedOrders.map((order) => order.order_no)
  currentReceipt.value = reenter ? null : receipt
  legacyReceiptCorrection.value = reenter && receipt.lines.some(line => line.source_type === 'AD_HOC') ? { receiptId: receipt.id, supplierId: receipt.supplier_id } : null
  receiptCorrectionNote.value = reenter ? `更正原收料单 ${receipt.receipt_no}；原送货单号 ${receipt.delivery_note_no}；原单已作废或冲销。` : receipt.note.startsWith('更正原收料单') ? receipt.note : ''
  // Keep the original business document immutable; a correction uses an explicit distinct registration identifier.
  const suffix = `-更正-${receipt.receipt_no}`
  receiptDeliveryNoteNo.value = reenter ? `${receipt.delivery_note_no.slice(0, 128 - suffix.length)}${suffix}` : receipt.delivery_note_no
  receiptDeliveryDate.value = receipt.delivery_date
  receiptAcceptanceDate.value = receipt.acceptance_date ?? ''
  receiptLines.splice(0, receiptLines.length, ...receipt.lines.map((line) => ({
    id: `HISTORY-${line.id}`, orderNo: receipt.receipt_no, sourceType: line.source_type || 'FORMAL_ORDER',
    unorderedReceipt: line.customer_code === UNORDERED_CUSTOMER_CODE, dimensionUnit: cartonDimensionParts(line.specification, line.dimension_unit).unit,
    orderLineId: line.order_line_id || '', customerCode: line.customer_code === UNORDERED_CUSTOMER_CODE ? '' : line.customer_code, contractNo: line.contract_no,
    itemNo: line.item_no, description: `${line.packaging_type} ${line.paper_quality}`, packagingType: line.packaging_type,
    paperQuality: line.paper_quality, specification: line.customer_code === UNORDERED_CUSTOMER_CODE ? cartonDimensionParts(line.specification).specification : line.specification, unit: line.unit, currency: line.currency,
    replenishmentIssueId: line.replenishment_issue_id ?? undefined, replacementResponsibility: line.responsibility ?? undefined,
    replacementDocumentNo: line.document_no ?? undefined,
    unitPrice: Number(line.settlement_unit_price ?? line.unit_price), zeroPriceKind: line.zero_price_kind || undefined, deliveryQuantity: Number(line.delivered_quantity),
    receivedQuantity: Number(line.received_quantity), damagedQuantity: Number(line.damaged_quantity),
    rejectedQuantity: Number(line.rejected_quantity), unusableQuantity: Number(line.unusable_quantity), location: line.location, allocations: line.location_allocations?.map(part => ({ ...part })),
    sourceLabel: reenter ? '更正重录' : '历史记录',
    remainingQuantity: Number(linkedOrders.flatMap((order) => order.lines).find((item) => item.id === line.order_line_id)?.remaining_quantity ?? 0),
  })))
  receiptFeedbackMessage.value = ''
  showReceiptDialog.value = true
}

async function confirmReceiptCorrection() {
  const target = receiptCorrectionTarget.value
  const factoryId = selectedFactoryId.value
  if (!target || receiptCorrectionBusy.value || !canOperateReceipt(target)) return
  const viewer = specialViewerKey.value
  const reason = receiptCorrectionReason.value.trim()
  if (target.status === 'PENDING_CONFIRMATION' && reason.length < 4) {
    receiptCorrectionError.value = '请填写至少 4 个字的原因，说明哪些信息录错了。'
    return
  }
  receiptCorrectionBusy.value = true
  receiptCorrectionError.value = ''
  try {
    const result = await cartonProcurementApi.reverseReceipt(factoryId, target.id, target.revision, reason)
    if (selectedFactoryId.value !== factoryId || specialViewerKey.value !== viewer) return
    receiptCorrectionTarget.value = null
    if (currentReceipt.value?.id === result.id) currentReceipt.value = result
    const index = receiptRecords.value.findIndex((row) => row.id === result.id)
    if (index >= 0) receiptRecords.value[index] = result
    await supplierReceivingRef.value?.refresh()
    await refreshAfterSavedAction(`收料单 ${result.receipt_no} 已${target.status === 'POSTED' ? '整单冲销' : '作废'}；原单保留，可从历史台账重新登记。`, factoryId)
  } catch (error) {
    if (selectedFactoryId.value !== factoryId || specialViewerKey.value !== viewer) return
    const message = getApiErrorMessage(error)
    if (receiptCorrectionTarget.value) receiptCorrectionError.value = `未完成：${message}。若提示 Not Found，当前后端尚未启用收料冲销接口。`
    else reportActionFailure(`收料单已处理，但刷新失败：${message}。请刷新台账，不要重复操作。`, 'warning')
  } finally {
    receiptCorrectionBusy.value = false
  }
}

function receiptStatusLabel(status: CartonReceiptResponse['status']) {
  return ({
    DRAFT: '草稿',
    PENDING_CONFIRMATION: '待确认',
    POSTED: '已入库',
    REVERSED: '已冲销',
  } as const)[status]
}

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


async function issueSelectedPurchaseOrders() {
  if (selectedOrders.value.some(order => !responsibleForCustomer(order.customer_code))) { reportActionFailure('所选订单包含未分配给你的客户，无法生成采购单。'); return }
  if (!selectedOrderNos.value.length || issuingSelectedPurchaseOrders.value) return
  if (!apiConnected.value) {
    combinedPurchaseOrderTone.value = 'error'
    combinedPurchaseOrderMessage.value = '后端未连接，当前订单不能生成供应商采购单。'
    return
  }
  const orders = selectedOrders.value.map(order => ({ ...order }))
  const factoryId = selectedFactoryId.value
  const selection = JSON.stringify(selectedOrderNos.value)
  const isCurrent = () => purchaseBatchActive && selectedFactoryId.value === factoryId && activeTab.value === 'orders' && JSON.stringify(selectedOrderNos.value) === selection
  if (orders.length !== selectedOrderNos.value.length) {
    combinedPurchaseOrderTone.value = 'error'
    combinedPurchaseOrderMessage.value = '所选订单已发生变化，请刷新订单列表后重新勾选。'
    return
  }

  issuingSelectedPurchaseOrders.value = true
  let issuedCount: number | null = null
  combinedPurchaseOrderTone.value = 'progress'
  combinedPurchaseOrderMessage.value = `正在核对 ${orders.length} 张订单，只生成尚未生成的首次、追加或减单净变化…`
  try {
    const contexts = await Promise.all(orders.map((order) =>
      cartonProcurementApi.getPurchaseOrderContext(factoryId, order.order_no),
    ))
    if (!isCurrent()) return
    const nonInitialContexts = contexts.filter((context) =>
      context.can_generate && !['NONE', 'INITIAL'].includes(context.pending_type),
    )
    const reusedContexts = contexts.filter((context) =>
      !context.can_generate && context.issues.length > 0,
    )
    const warningContexts = [
      ...nonInitialContexts.map((context) => ({
        orderNo: context.order_no,
        label: purchaseOrderTypeLabel(context.pending_type),
      })),
      ...reusedContexts.map((context) => ({
        orderNo: context.order_no,
        label: `重新下载 ${context.issues[0]?.document_no}`,
      })),
    ]
    if (warningContexts.length) {
      const preview = warningContexts
        .slice(0, 3)
        .map((context) => `${context.orderNo}（${context.label}）`)
        .join('、')
      const remaining = warningContexts.length - 3
      const warningSummary = [
        nonInitialContexts.length ? `${nonInitialContexts.length} 张将生成非首次采购单` : '',
        reusedContexts.length ? `${reusedContexts.length} 张没有新变化、将重新打包最近一次历史快照` : '',
      ].filter(Boolean).join('；')
      const confirmed = await confirmPurchaseBatch(
        `本次选择包含 ${warningContexts.length} 张非首次或已生成采购单：${preview}${remaining > 0 ? `，另有 ${remaining} 张` : ''}。\n其中${warningSummary}；系统不会重复编号。供应商仍只按各采购单的“本次箱数变化”执行。是否继续生成？`,
      )
      if (!isCurrent()) return
      if (!confirmed) {
        combinedPurchaseOrderTone.value = 'progress'
        combinedPurchaseOrderMessage.value = '已取消批量生成，没有生成新的供应商采购单。'
        return
      }
    }
    combinedPurchaseOrderMessage.value = `正在处理 ${orders.length} 张所选订单${nonInitialContexts.length ? `，其中 ${nonInitialContexts.length} 张生成非首次采购单` : ''}${reusedContexts.length ? `、${reusedContexts.length} 张重新打包历史快照` : ''}…`
    const result = await cartonProcurementApi.issuePurchaseOrders(factoryId, orders)
    issuedCount = result.issueCount
    if (!isCurrent()) return
    downloadWorkbook(result.blob, `供应商采购单批次_${businessTodayIso()}.xlsx`)
    if (!isCurrent()) return
    const skippedCount = Math.max(0, orders.length - result.issueCount)
    const reusedCount = Math.min(reusedContexts.length, result.issueCount)
    const createdCount = Math.max(0, result.issueCount - reusedCount)
    combinedPurchaseOrderTone.value = 'success'
    combinedPurchaseOrderMessage.value = `批次文件包含 ${result.issueCount} 份供应商采购单：新生成 ${createdCount} 份${reusedCount ? `，重新打包历史快照 ${reusedCount} 份` : ''}${skippedCount ? `；跳过 ${skippedCount} 张既无变化也无历史采购单的订单` : ''}。供应商只按“本次箱数变化”执行。`
    actionMessage.value = `已生成 ${result.issueCount} 份不可变供应商采购单的批次文件。`
  } catch (error) {
    if (!isCurrent()) return
    const reason = await getApiErrorMessageAsync(error)
    if (!isCurrent()) return
    const message = issuedCount !== null
      ? `${issuedCount} 份供应商采购单已处理，但批次文件下载失败：${reason}。请从历史采购单重新下载，勿重复生成。`
      : `供应商采购单批量生成失败：${reason}`
    combinedPurchaseOrderTone.value = 'error'
    combinedPurchaseOrderMessage.value = message
    reportActionFailure(message, issuedCount !== null ? 'warning' : 'error')
  } finally {
    issuingSelectedPurchaseOrders.value = false
  }
}

function resetOrderForm(kind: typeof editorKind.value = 'REGULAR') {
  const previousSuspend = suspendOrderDraft
  suspendOrderDraft = true
  orderDraftSessionActive = false
  editorKind.value = kind
  activeOrderDraftContext = currentOrderDraftContext.value
  orderDraftStatus.value = ''
  orderDraftStorageError.value = ''
  orderDraftNotice.value = ''
  orderDraftCustomerQuery.value = ''
  pendingOrderSubmission.value = null
  orderFeedbackMessage.value = ''
  chosenMaster.value = null
  const remembered = readOrderFormMemory()
  editingOrderNo.value = ''
  copiedOrderNo.value = ''
  scheduleOrderSource.value = null
  supplierOrderSource.value = null
  orderChangeReason.value = ''
  orderForm.customerCode = ''
  orderForm.supplierId = ''
  orderForm.requesterName = ''
  orderForm.workshopId = ''
  orderForm.customerPo = ''
  orderForm.contractNo = ''
  orderForm.itemNo = ''
  orderForm.productName = ''
  orderForm.quantityBasis = kind === 'REGULAR' ? 'CALCULATED' : 'EXPLICIT'
  orderForm.orderQuantity = kind === 'REGULAR' ? 0 : ''
  orderForm.orderDate = businessTodayIso()
  orderForm.customerDueDate = ''
  orderForm.dueDate = ''
  orderDueDateManual.value = kind !== 'REGULAR'
  orderForm.rush = false
  orderForm.rushReason = ''
  orderForm.note = ''
  autoFilledProductName.value = ''
  historyItemSuggestions.value = []
  historyItemSuggestionsLoading.value = false
  showHistoryItemSuggestions.value = false
  selectedHistoryItemSource.value = null
  skipHistoryItemSearchFor = ''
  orderForm.materials.splice(0, orderForm.materials.length, {
    id: 'FORM-MAT-1',
    packagingType: '',
    paperQuality: '',
    specification: '',
    unitsPerCarton: remembered?.unitsPerCarton ?? 120,
    unit: remembered?.unit ?? '个',
    dimensionUnit: newPaperDimensionUnit.value,
    unitPrice: 0,
    currency: 'CNY',
    priceSource: 'manual',
    note: '',
  })
  blankOrderDraftFingerprint = orderDraftFormFingerprint(orderForm)
  suspendOrderDraft = previousSuspend
}

function orderDetailPaperWeights(id: string) {
  const line = orderDetailRecord.value?.lines.find(item => item.id === id)
  return line && (line.net_weight_kg != null || line.gross_weight_kg != null) ? `每箱净重 ${line.net_weight_kg ?? "未记录"} kg · 毛重 ${line.gross_weight_kg ?? "未记录"} kg` : ""
}

function historyItemMatchLabel(matchType: CartonOrderHistorySuggestionResponse['match_type']) {
  return ({
    EXACT: '完全一致',
    PREFIX: '前缀匹配',
    CONTAINS: '包含匹配',
    SIMILAR: '相似货号',
  } as const)[matchType]
}

function applyHistoryItemSuggestion(suggestion: CartonOrderHistorySuggestionResponse) {
  if (editingOrderNo.value) return
  historyItemSearchGeneration += 1
  if (historyItemSearchTimer) {
    clearTimeout(historyItemSearchTimer)
    historyItemSearchTimer = null
  }
  skipHistoryItemSearchFor = suggestion.item_no
  orderForm.itemNo = suggestion.item_no
  orderForm.customerCode = suggestion.customer_code
  orderForm.productName = suggestion.product_name
  autoFilledProductName.value = suggestion.product_name
  orderForm.materials.splice(0, orderForm.materials.length, ...suggestion.lines.map((line, index) => ({
    id: `FORM-HISTORY-${index + 1}-${Date.now()}`,
    packagingType: line.packaging_type,
    paperQuality: line.paper_quality,
    specification: line.specification,
    quantityRule: line.quantity_rule ? { ...line.quantity_rule } : null,
    unitsPerCarton: line.usage_quantity == null ? '' as const : Number(line.usage_quantity),
    netWeight: line.net_weight_kg == null ? '' as const : Number(line.net_weight_kg),
    grossWeight: line.gross_weight_kg == null ? '' as const : Number(line.gross_weight_kg),
    unit: line.unit,
    dimensionUnit: line.dimension_unit,
    unitPrice: Number(line.unit_price),
    currency: line.currency,
    priceSource: line.price_source,
    note: line.note,
    processNote: line.process_note,
  })))
  selectedHistoryItemSource.value = suggestion
  historyItemSuggestions.value = []
  historyItemSuggestionsLoading.value = false
  showHistoryItemSuggestions.value = false
  actionMessage.value = `已复用历史货号 ${suggestion.item_no} 最近订单 ${suggestion.latest_order_no} 的客户、产品名称和 ${suggestion.lines.length} 条纸品资料；本次合同、数量和日期未覆盖。`
}

function openOrderModal(kind: typeof editorKind.value = 'REGULAR') {
  if (savingOrder.value || (kind === 'REGULAR' ? !canIssuePurchaseOrders.value : !canCreateSpecial.value)) return
  const wasOpen = showOrderModal.value
  resetOrderForm(kind)
  orderDraftStatus.value = ''
  orderDraftNotice.value = ''
  const context = currentOrderDraftContext.value
  hasStoredOrderDraft.value = Boolean(context && readOrderDraft(window.localStorage, context))
  if (hasStoredOrderDraft.value) orderDraftStatus.value = '本机有未完成的草稿；点“继续上次草稿”恢复，或直接填写新单。'
  orderDraftSessionActive = true
  showOrderModal.value = true
  if (!wasOpen) void refreshResponsibilities()
}

function switchNewOrderKind(kind: string) {
  if (orderEditorKindLocked.value || kind === editorKind.value
    || (kind !== 'REGULAR' && kind !== 'SAMPLE' && kind !== 'WORKSHOP_MISC')
    || !orderEditorKinds.value.some(option => option.value === kind) || !persistNewOrderDraft()) return
  openOrderModal(kind)
  if (hasStoredOrderDraft.value) resumeNewOrderDraft()
}

function scheduleSourceRow(row: WeeklyCheckRow) {
  return activeScheduleSourceRows.value.get(row.id)
}

function schedulePurchaseSplitHints(row: WeeklyCheckRow) {
  const source = scheduleSourceRow(row)
  return source ? scheduleSplitsForSource(source).map(({ order, plan, target }) =>
    `${plan.original_contract_no || order.contract_no} → ${target.contract_no}（${plan.status === 'PENDING_WAREHOUSE' ? '待仓库确认' : '已生效'}）`) : []
}

function scheduleIdentifier(value: string | undefined) {
  return (value ?? '').normalize('NFKC').trim().toLocaleLowerCase()
}

function scheduleCustomerForSource(source: CartonImportPreviewRow) {
  const code = source.schedule_customer_code || source.customer_code
  const matches = activeCustomers.value.filter(customer => customer.factory_id === selectedFactoryId.value && (code
    ? customer.customer_code === code
    : scheduleIdentifier(customer.customer_name) === scheduleIdentifier(source.customer_name || source.source_customer_name)))
  return matches.length === 1 ? matches[0] : undefined
}

function scheduleSplitsForSource(source: CartonImportPreviewRow) {
  const linkedIds = source.schedule_identity_duplicate
    ? new Set(scheduleMarkRecords.value[source.schedule_identity ?? '']?.order_ids ?? []) : null
  const key = JSON.stringify([source.schedule_customer_code, scheduleIdentifier(source.item_no), scheduleIdentifier(source.contract_no)])
  return (scheduleSplitIndex.value.get(key) ?? []).filter(({ order, target }) => (!linkedIds || linkedIds.has(order.id))
    && (!(source.source_reference || source.customer_po)
      || scheduleIdentifier(target.customer_po) === scheduleIdentifier(source.source_reference || source.customer_po)))
}

function scheduleOrdersForSource(source: CartonImportPreviewRow) {
  const current = scheduleMarkRecords.value[source.schedule_identity ?? '']
  if (current?.matching_order_ids !== undefined) {
    const exact = current.matching_order_ids.map(id => scheduleOrdersById.value.get(id))
      .filter((order): order is CartonScheduleOrder => Boolean(order && order.factory_id === selectedFactoryId.value
        && order.status !== 'CANCELLED' && (!source.schedule_customer_code || order.customer_code === source.schedule_customer_code)
        && scheduleIdentifier(order.contract_no) === scheduleIdentifier(source.contract_no)
        && scheduleIdentifier(order.item_no) === scheduleIdentifier(source.item_no)
        && scheduleLinkedPoMatches(source, order.customer_po)))
    if (exact.length || current.ambiguous_order_ids?.length) return exact
    const splits = [...new Map(scheduleSplitsForSource(source).map(match => [match.order.id, match.order])).values()]
    return splits.length ? splits : scheduleQuantityCandidates(source, scheduleQuantityIndex.value.get(source.schedule_identity || '') ?? [], selectedFactoryId.value)
  }
  const linkedIds = new Set([...(scheduleMarkRecords.value[source.schedule_identity ?? '']?.order_ids ?? []),
    ...(source.order_id && source.match_basis !== scheduleQuantityMatchBasis ? [source.order_id] : [])])
  const linked = [...linkedIds].map(id => scheduleOrdersById.value.get(id)).filter((order): order is CartonScheduleOrder => Boolean(order))
    .filter(order => order.factory_id === selectedFactoryId.value
    && (!source.schedule_customer_code || order.customer_code === source.schedule_customer_code)
    && order.status !== 'CANCELLED' && scheduleIdentifier(order.contract_no) === scheduleIdentifier(source.contract_no || source.reference)
    && scheduleIdentifier(order.item_no) === scheduleIdentifier(source.item_no)
    && scheduleLinkedPoMatches(source, order.customer_po))
  if (linked.length) return linked
  if (source.schedule_identity_duplicate) return []
  const splitLinked = [...new Map(scheduleSplitsForSource(source).map(match => [match.order.id, match.order])).values()]
  if (splitLinked.length) return splitLinked
  const customer = scheduleCustomerForSource(source)
  if (!customer) return []
  const key = JSON.stringify([customer.customer_code, scheduleIdentifier(source.contract_no || source.reference), scheduleIdentifier(source.item_no)])
  const po = source.source_reference || source.customer_po
  const exact = (scheduleOrderIndex.value.get(key) ?? []).filter(order => !po
    || scheduleIdentifier(order.customer_po) === scheduleIdentifier(po))
  return exact.length ? exact : scheduleQuantityCandidates(source, scheduleQuantityIndex.value.get(source.schedule_identity || '') ?? [], selectedFactoryId.value)
}

function scheduleQuantityReview(source: CartonImportPreviewRow) {
  const ids = scheduleMarkRecords.value[source.schedule_identity ?? '']?.ambiguous_order_ids
  if (ids?.length) return ids.map(id => scheduleOrdersById.value.get(id)).filter((order): order is CartonScheduleOrder => Boolean(order))
  return scheduleQuantityCandidates(source, scheduleQuantityIndex.value.get(source.schedule_identity || '') ?? [], selectedFactoryId.value, true)
}

function scheduleMatchUncertain(source: CartonImportPreviewRow) {
  const mark = scheduleMarkRecords.value[source.schedule_identity || '']
  if (mark?.ambiguous_order_ids?.length || source.schedule_identity_duplicate || source.legacy_match_stale) return true
  const matches = scheduleOrdersForSource(source)
  if (matches.length > 1 || scheduleSplitsForSource(source).length > 1) return true
  if (matches.length || mark?.decision?.order_id && mark.decision.batch_id === selectedWeeklyBatchId.value) return false
  return source.match_status === 'AMBIGUOUS' || scheduleQuantityReview(source).length > 0
}

const candidateScheduleOrders = computed(() => {
  const source = candidateScheduleRow.value && scheduleSourceRow(candidateScheduleRow.value)
  if (!source || !canReadRegularCarton.value) return []
  const orders = [...scheduleQuantityReview(source), ...scheduleOrdersForSource(source), ...scheduleDuplicateCandidates(source)]
  return [...new Map(orders.filter(order => order.factory_id === selectedFactoryId.value && order.status !== 'CANCELLED'
    && (!source.schedule_customer_code || order.customer_code === source.schedule_customer_code)).map(order => [order.id, order])).values()]
})
watch(candidateScheduleRow, () => { candidateOrderLoading.value = '' }, { flush: 'sync' })
async function viewCandidateOrder(candidate: CartonScheduleOrder) {
  if (candidateOrderLoading.value || !candidateScheduleOrders.value.some(order => order.id === candidate.id)) return
  const factory = selectedFactoryId.value, generation = ++scheduleDetailGeneration
  const current = () => generation === scheduleDetailGeneration && factory === selectedFactoryId.value
    && candidateOrderLoading.value === candidate.id && candidateScheduleOrders.value.some(order => order.id === candidate.id)
  candidateOrderLoading.value = candidate.id
  try {
    const [detail] = await cartonProcurementApi.selectedOrders(factory, [candidate.order_no])
    if (!current()) return
    if (!detail || detail.factory_id !== factory || detail.id !== candidate.id || detail.customer_code !== candidate.customer_code) {
      throw new Error('候选订单已变化，请刷新排期后查看。')
    }
    replaceOrderState(detail, { refreshSchedule: false })
    candidateScheduleRow.value = null
    openOrderDetails(detail.order_no)
  } catch (error) {
    if (current()) reportActionFailure(`候选订单读取失败：${getApiErrorMessage(error)}`)
  } finally {
    if (generation === scheduleDetailGeneration) candidateOrderLoading.value = ''
  }
}

function scheduleDuplicateCandidates(source: CartonImportPreviewRow) {
  if (!source.schedule_identity_duplicate) return []
  return scheduleMatchingOrders.value.filter(order => order.factory_id === selectedFactoryId.value
    && order.status !== 'CANCELLED' && order.customer_code === source.schedule_customer_code
    && scheduleIdentifier(order.contract_no) === scheduleIdentifier(source.contract_no)
    && scheduleIdentifier(order.item_no) === scheduleIdentifier(source.item_no)
    && scheduleLinkedPoMatches(source, order.customer_po))
}

function scheduleOtherPoCandidates(source: CartonImportPreviewRow) {
  if (!effectiveSchedulePo(source)) return []
  const shown = new Set([...scheduleOrdersForSource(source), ...scheduleQuantityReview(source)].map(order => order.id))
  return scheduleMatchingOrders.value.filter(order => order.factory_id === selectedFactoryId.value
    && order.status !== 'CANCELLED' && order.customer_code === source.schedule_customer_code
    && scheduleIdentifier(order.contract_no) === scheduleIdentifier(source.contract_no)
    && scheduleIdentifier(order.item_no) === scheduleIdentifier(source.item_no)
    && !shown.has(order.id) && scheduleIdentifier(order.customer_po) !== effectiveSchedulePo(source))
}

function scheduleLinkedOrderLabel(row: WeeklyCheckRow) {
  const source = scheduleSourceRow(row)
  if (source && scheduleMarkRecords.value[source.schedule_identity ?? '']?.matching_order_ids !== undefined)
    return scheduleOrdersForSource(source).map(order => order.order_no).join('、')
  return (source ? scheduleOrdersForSource(source).map(order => order.order_no).join('、') : '')
    || (source?.match_basis === scheduleQuantityMatchBasis ? '' : row.linkedOrder)
}

function scheduleProcurementLabel(row: WeeklyCheckRow) {
  const source = scheduleSourceRow(row)
  if (source && scheduleMarkRecords.value[source.schedule_identity ?? '']?.ambiguous_order_ids?.length) return '客户 PO / SO 匹配待核对'
  const splits = source ? scheduleSplitsForSource(source) : []
  if (splits.length > 1) return '多个拆分，待核对'
  if (splits[0]) return splits[0].plan.status === 'PENDING_WAREHOUSE' ? '拆单待仓库确认'
    : splits[0].target.lines.every(line => Number(line.pending_remaining) === 0) ? '拆单已齐' : '已下单 · 拆分'
  const orders = source ? scheduleOrdersForSource(source) : []
  if (source && !orders.length && scheduleQuantityReview(source).length) return '数量及装箱匹配待核对'
  if (orders.length > 1) return '多个订单，待核对'
  if (orders[0]) return ['DRAFT', 'CONFIRMED'].includes(orders[0].status) ? '已建单 · 待确认' : orders[0].status === 'COMPLETED' ? '已完单' : '已下单'
  if (scheduleIsMarked(row)) return '人工已下单'
  const reminder = source ? currentScheduleReminder(source) : null
  if (reminder) return ['REVIEW', 'DATE_REVIEW', 'RULE_REVIEW'].includes(reminder.state) ? '待确认' : '需要下单'
  return row.procurementState || '待确认'
}

function scheduleShowsNewOrder(row: WeeklyCheckRow) {
  if (!apiConnected.value || backendLoading.value || scheduleEvidenceLoading.value || scheduleEvidenceError.value
    || row.scheduleChange !== 'NEW' || row.scheduleSection !== 'PENDING' || !latestCustomerWeeklyBatchId.value
    || activeWeeklyBatch.value?.id !== latestCustomerWeeklyBatchId.value) return false
  if (scheduleIsMarked(row) && !scheduleMarkNeedsReview(row)) return false
  const source = scheduleSourceRow(row)
  if (!source || scheduleMarkRecords.value[source.schedule_identity ?? '']?.ambiguous_order_ids?.length) return true
  const splits = scheduleSplitsForSource(source)
  const orders = scheduleOrdersForSource(source)
  const issued = (order?: CartonScheduleOrder) => Boolean(order && ['PENDING_SUPPLIER', 'PARTIALLY_RECEIVED', 'COMPLETED'].includes(order.status))
  if (splits.length) return !(splits.length === 1 && splits[0]!.plan.status === 'ACTIVE' && issued(splits[0]!.order))
  return !(orders.length === 1 && issued(orders[0]))
}

const scheduleSendBusy = ref('')
let scheduleSendGeneration = 0
function invalidateScheduleSend() {
  if (scheduleConfirmation && !submittingSupplierOrder.value) closeSubmitSupplierDialog()
  scheduleSendGeneration++
  scheduleSendBusy.value = ''
}
watch([selectedFactoryId, specialViewerKey, selectedWeeklyBatchId, activeTab, weeklyCheckMode, customerViewScope,
  canIssuePurchaseOrders, apiConnected, showScheduleSummary, summaryRevision], invalidateScheduleSend, { flush: 'sync' })

function canSendSummary(row: ScheduleSummaryRow) {
  return row.factory_id === selectedFactoryId.value && row.supplier_send_candidate === true && row.queue === 'ATTENTION'
    && !row.can_review && !row.can_order && row.orders.length === 1 && row.orders[0]?.status === 'CONFIRMED'
    && !!row.customer_code && canWorkSummary(row.customer_code)
}

function openSummarySend(row: ScheduleSummaryRow) {
  if (!showScheduleSummary.value || !canSendSummary(row)) return
  return readScheduleSendOrder({ order_no: row.orders[0]!.order_no, customer_code: row.customer_code }, row.orders[0]!.order_no)
}
function scheduleSendOrder(row: WeeklyCheckRow) {
  if (scheduleEvidenceLoading.value || scheduleEvidenceError.value || !canIssuePurchaseOrders.value || row.scheduleSection && row.scheduleSection !== 'PENDING') return null
  const source = scheduleSourceRow(row)
  const orders = source ? scheduleOrdersForSource(source) : []
  const order = orders.length === 1 ? orders[0] : null
  return order?.status === 'CONFIRMED' && responsibleForCustomer(order.customer_code) ? order : null
}
async function openScheduleSend(row: WeeklyCheckRow) {
  const candidate = scheduleSendOrder(row)
  if (candidate) return readScheduleSendOrder(candidate, row.id)
}

async function readScheduleSendOrder(candidate: { order_no: string; customer_code: string; id?: string }, key: string) {
  if (!apiConnected.value || scheduleSendBusy.value || submittingSupplierOrder.value || submitSupplierOrderNo.value) return
  const factory = selectedFactoryId.value, viewer = specialViewerKey.value, batch = selectedWeeklyBatchId.value
  const generation = ++scheduleSendGeneration
  const current = () => generation === scheduleSendGeneration && factory === selectedFactoryId.value && viewer === specialViewerKey.value
    && batch === selectedWeeklyBatchId.value && activeTab.value === 'weekly-check'
  scheduleSendBusy.value = key
  try {
    const matches = await cartonProcurementApi.selectedOrders(factory, [candidate.order_no])
    const order = matches.length === 1 ? matches[0] : undefined
    if (!current()) return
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
function scheduleOrderActionLabel(row: WeeklyCheckRow) {
  const source = scheduleSourceRow(row)
  if (huakangSchedule.value && source && scheduleMatchUncertain(source)) return '先核对候选订单'
  if (source && scheduleSplitsForSource(source).length && scheduleOrdersForSource(source).length === 1) return '查看拆单'
  if (source && scheduleOrdersForSource(source).length === 1) return '查看订单'
  if (source && scheduleQuantityReview(source).length) return '先核对候选订单'
  if (scheduleMarkNeedsReview(row)) return '先复核已下单'
  return scheduleIsMarked(row) ? '已标记下单' : '按此下单'
}

function canUseScheduleSource(source: CartonImportPreviewRow) {
  return !scheduleEvidenceLoading.value && !scheduleEvidenceError.value
    && (!huakangSchedule.value || !scheduleMatchUncertain(source) && !scheduleHasFormalOrder(source))
    && source.can_operate_source !== false && (!source.schedule_section || source.schedule_section === 'PENDING')
    && (source.template !== 'unified-item' || ['正单', '正式PO', '加单', '改单'].includes(source.order_type ?? ''))
    && !source.schedule_identity_duplicate && source.schedule_change !== 'REVIEW_REQUIRED'
    && (source.match_status !== 'AMBIGUOUS' || source.match_basis === scheduleQuantityMatchBasis)
    && !scheduleQuantityReview(source).length
    && Boolean(source.contract_no || source.reference) && Boolean(source.item_no)
    && Number(source.quantity ?? 0) > 0
}

function scheduleOrderActionDisabled(row: WeeklyCheckRow) {
  const source = scheduleSourceRow(row)
  if (!apiConnected.value || !source || scheduleEvidenceLoading.value || scheduleEvidenceError.value) return true
  if (huakangSchedule.value && scheduleMatchUncertain(source)) return !canReadRegularCarton.value || importDetailLoading.value || !!importDetailError.value
  const orders = scheduleOrdersForSource(source)
  if (orders.length === 1) return false
  if (scheduleQuantityReview(source).length) return true
  return orders.length > 1 || !canIssuePurchaseOrders.value || importDetailLoading.value || Boolean(importDetailError.value) || scheduleIsMarked(row) || scheduleMarkNeedsReview(row) || !canUseScheduleSource(source) || savingOrder.value
}

async function openOrderFromSchedule(source: CartonImportPreviewRow, batchId: string, note = '') {
  if (!apiConnected.value || savingOrder.value || importDetailError.value || importDetailLoading.value) return
  if (scheduleQuantityReview(source).length && !scheduleOrdersForSource(source).length) {
    reportActionFailure('客户 PO、SO 或数量及装箱存在多个候选或来源待核实，请先核对原订单，勿重复下单。'); return
  }
  const detailGeneration = ++scheduleDetailGeneration
  const loadGeneration = backendLoadGeneration
  const tab = activeTab.value
  const selectedBatch = selectedWeeklyBatchId.value
  const isCurrent = () => detailGeneration === scheduleDetailGeneration && loadGeneration === backendLoadGeneration
    && tab === activeTab.value && selectedBatch === selectedWeeklyBatchId.value
  const batch = activeWeeklyBatch.value?.id === batchId && activeWeeklyBatch.value.status !== 'REJECTED' ? activeWeeklyBatch.value : weeklyImportHistory.value.find(item => item.id === batchId && item.status !== 'REJECTED')
  if (!batch) return
  const orders = scheduleOrdersForSource(source)
  if (orders.length === 1) {
    const factory = selectedFactoryId.value
    try {
      const [detail] = await cartonProcurementApi.selectedOrders(factory, [orders[0]!.order_no])
      if (factory !== selectedFactoryId.value || !isCurrent()) return
      if (!detail) throw new Error('订单已删除，请刷新排期后核对')
      replaceOrderState(detail)
    } catch (error) {
      if (factory === selectedFactoryId.value && isCurrent()) reportActionFailure(`订单读取失败：${getApiErrorMessage(error)}`)
      return
    }
    if (scheduleSplitsForSource(source).length) openOrderSplit(orders[0]!.order_no)
    else openOrderDetails(orders[0]!.order_no)
    return
  }
  if (orders.length > 1 || !canIssuePurchaseOrders.value || scheduleSourceIsMarked(source) || !canUseScheduleSource(source)) return
  fillOrderFromSchedule(source, batchId, batch.original_filename, note)
}

function fillOrderFromSchedule(source: CartonImportPreviewRow, batchId: string, filename: string, note = '') {
  if (!prepareOrderFromSource()) return
  scheduleOrderSource.value = { batchId, filename, row: { ...source } }
  orderForm.customerCode = scheduleCustomerForSource(source)?.customer_code ?? ''
  orderForm.customerPo = scheduleCustomerPo(source)
  orderForm.contractNo = source.contract_no || source.reference || ''
  orderForm.itemNo = source.item_no || ''
  orderForm.productName = source.product_name || ''
  autoFilledProductName.value = orderForm.productName
  skipHistoryItemSearchFor = orderForm.itemNo.trim()
  orderForm.orderQuantity = Number(source.quantity) > 0 ? Number(source.quantity) : ''
  orderForm.customerDueDate = /^\d{4}-\d{2}-\d{2}$/.test(source.customer_due_date || '') ? source.customer_due_date! : ''
  orderForm.note = [note, ['加单', '改单'].includes(source.order_type?.trim() ?? '') ? `业务排期订单类型：${source.order_type!.trim()}` : '',
    `来源业务排期：${filename} · ${source.source_sheet || '来源表'} 第 ${source.source_row ?? ''} 行`,
    source.source_reference ? `业务 SO：${source.source_reference}` : '', source.carton_rule ? `原表装箱：${source.carton_rule}` : '',
    source.split_source ? `拆单来源：${source.split_source}` : '',
    source.source_item_no ? `原表产品编号：${source.source_item_no}` : '',
    source.source_customer_due_date ? `原表走货期：${source.source_customer_due_date}` : ''].filter(Boolean).join('；')
  const packing = (source.carton_rule || '').trim().match(/^(\d+(?:\.\d+)?)(?:\s*[/／]\s*(\d+(?:\.\d+)?))?$/)
  if (packing) {
    const counts = packing[2] === undefined ? [{ type: '外箱', count: Number(packing[1]) }]
      : [{ type: '内箱', count: Number(packing[1]) }, { type: '外箱', count: Number(packing[2]) }]
    const lines = counts.filter(item => item.count > 0).map((item, index) => ({
      ...orderForm.materials[0]!, id: `FORM-SCHEDULE-${index + 1}`, packagingType: item.type,
      unitsPerCarton: item.count, unit: '个',
    }))
    if (lines.length) orderForm.materials.splice(0, orderForm.materials.length, ...lines)
    else orderForm.materials[0]!.unitsPerCarton = ''
  } else orderForm.materials[0]!.unitsPerCarton = ''
  showOrderModal.value = true
}

function canWorkSummary(customer: string) {
  return apiConnected.value && canIssuePurchaseOrders.value && responsibleForCustomer(customer)
}

function canMarkSummary(customer: string) {
  return apiConnected.value && canUndoScheduleImport.value && responsibleForCustomer(customer)
}

const summaryActions = useCartonScheduleSummaryActions({
  scope: () => ({ factory: selectedFactoryId.value, viewer: specialViewerKey.value, revision: summaryRevision.value,
    active: activeTab.value === 'weekly-check' && showScheduleSummary.value, draftIdentity: batchIdentityKey.value }),
  canOrder: canWorkSummary,
  canMark: canMarkSummary,
  openOrderForm: fillOrderFromSchedule,
  openBatchForm: (preview, raw) => editPickedScheduleBatch([], preview, raw),
  resumeBatch: raw => resumeScheduleBatch(undefined, raw),
  openLinkedOrder: order => {
    replaceOrderState(order, { refreshSchedule: false })
    openOrderDetails(order.order_no)
  },
  saved: message => { summaryRevision.value++; actionMessage.value = message },
  failure: reportActionFailure,
})

function openScheduleOrder(row: WeeklyCheckRow) {
  const source = scheduleSourceRow(row)
  if (!source || scheduleOrderActionDisabled(row)) return
  if (huakangSchedule.value && scheduleMatchUncertain(source)) {
    candidateScheduleRow.value = row
    return
  }
  openOrderFromSchedule(source, selectedWeeklyBatchId.value)
}

function copyOrderInformation(orderNo: string) {
  if (!apiConnected.value || !canIssuePurchaseOrders.value || savingOrder.value) return
  const order = orderRecords.value.find(item => item.order_no === orderNo && item.factory_id === selectedFactoryId.value)
  if (!order) {
    reportActionFailure('未找到当前厂区需要复制的正式订单，请刷新后重试。')
    return
  }
  if (!responsibleForCustomer(order.customer_code)) {
    reportActionFailure('该客户未分配给你，请联系主管分配后再复制下单。')
    return
  }
  openOrderMoreMenu.value = ''
  if (!prepareOrderFromSource()) return
  copiedOrderNo.value = order.order_no
  orderForm.customerCode = order.customer_code
  orderForm.supplierId = order.supplier_id
  orderForm.requesterName = order.requester_name || ''
  orderForm.workshopId = order.workshop_id || ''
  orderForm.customerPo = order.customer_po || ''
  orderForm.contractNo = order.contract_no
  orderForm.itemNo = order.item_no
  orderForm.productName = order.product_name
  autoFilledProductName.value = order.product_name
  skipHistoryItemSearchFor = order.item_no.trim()
  orderForm.quantityBasis = order.quantity_basis || 'CALCULATED'
  orderForm.orderQuantity = order.product_order_quantity == null ? '' : Number(order.product_order_quantity)
  orderForm.note = order.note
  orderForm.materials.splice(0, orderForm.materials.length, ...order.lines.map((line, index) => ({
    id: `FORM-COPY-${index + 1}-${Date.now()}`,
    requiredQuantity: Number(line.required_quantity),
    packagingType: line.packaging_type,
    paperQuality: line.paper_quality,
    specification: line.specification,
    quantityRule: line.quantity_rule ? { ...line.quantity_rule } : null,
    unitsPerCarton: line.usage_quantity == null ? '' as const : Number(line.usage_quantity),
    netWeight: line.net_weight_kg == null ? '' as const : Number(line.net_weight_kg),
    grossWeight: line.gross_weight_kg == null ? '' as const : Number(line.gross_weight_kg),
    unit: line.unit,
    dimensionUnit: line.dimension_unit,
    unitPrice: Number(line.unit_price),
    currency: line.currency,
    priceSource: line.price_source,
    note: line.note,
    processNote: line.process_note,
  })))
  showOrderModal.value = true
}

function openEditOrderModal(orderNo: string) {
  const order = orderRecords.value.find((item) => item.order_no === orderNo)
  if (!order) {
    reportActionFailure('未找到需要修改的正式订单，请刷新后重试。')
    return
  }
  if (!canEditDraft(orderNo)) {
    reportActionFailure('订单确认并锁定后不能再修改。')
    return
  }
  if (!persistNewOrderDraft()) return
  orderDraftSessionActive = false
  editorKind.value = order.order_kind || 'REGULAR'
  editingOrderNo.value = order.order_no
  orderFeedbackMessage.value = ''
  copiedOrderNo.value = ''
  scheduleOrderSource.value = null
  orderChangeReason.value = '修正订单录入信息'
  orderForm.customerCode = order.customer_code
  orderForm.supplierId = order.supplier_id
  orderForm.requesterName = order.requester_name || ''
  orderForm.workshopId = order.workshop_id || ''
  orderForm.customerPo = order.customer_po || ''
  orderForm.contractNo = order.contract_no
  orderForm.itemNo = order.item_no
  orderForm.productName = order.product_name
  orderForm.quantityBasis = order.quantity_basis || 'CALCULATED'
  orderForm.orderQuantity = order.product_order_quantity == null ? '' : Number(order.product_order_quantity)
  orderForm.orderDate = order.order_date
  orderForm.customerDueDate = order.customer_due_date ?? ''
  orderForm.dueDate = order.due_date
  orderDueDateManual.value = Boolean(order.plan_date_manual) || orderForm.dueDate !== (orderForm.customerDueDate ? derivePlanDueDate(orderForm.orderDate, orderForm.customerDueDate, orderLeadDays.value) : '')
  orderForm.note = order.note
  orderForm.materials.splice(0, orderForm.materials.length, ...order.lines.map((line) => ({
    id: line.id,
    requiredQuantity: Number(line.required_quantity),
    packagingType: line.packaging_type,
    paperQuality: line.paper_quality,
    specification: line.specification,
    quantityRule: line.quantity_rule ? { ...line.quantity_rule } : null,
    unitsPerCarton: line.usage_quantity == null ? '' as const : Number(line.usage_quantity),
    netWeight: line.net_weight_kg == null ? '' as const : Number(line.net_weight_kg),
    grossWeight: line.gross_weight_kg == null ? '' as const : Number(line.gross_weight_kg),
    unit: line.unit,
    dimensionUnit: line.dimension_unit,
    unitPrice: Number(line.unit_price),
    currency: line.currency,
    priceSource: line.price_source,
    note: line.note,
    processNote: line.process_note,
  })))
  showOrderModal.value = true
}

function businessAlertKindLabel(kind: BusinessOrderAlertKind) {
  return ({
    MISSING_ORDER: '漏下单',
    NEW_ORDER: '新加单待下',
    QUANTITY_INCREASE: '订单增加',
    QUANTITY_DECREASE: '订单减少 / 退单',
    QUANTITY_REVIEW: '数量待复核',
    SCHEDULE_CANCELLED: '业务退单',
    CANCELLED_AFTER_ORDER: '已下单后退单',
  } as Record<BusinessOrderAlertKind, string>)[kind]
}

function businessAlertLabel(alert: BusinessOrderAlert) {
  return alert.reminder?.label || businessAlertKindLabel(alert.kind)
}

function businessAlertClass(alert: BusinessOrderAlert) {
  return alert.reminder ? toneClass(alert.reminder.tone) : businessAlertKindClass(alert.kind)
}

function businessAlertKindClass(kind: BusinessOrderAlertKind) {
  return ({
    MISSING_ORDER: 'bg-red-50 text-red-700 ring-red-200',
    NEW_ORDER: 'bg-amber-50 text-amber-800 ring-amber-200',
    QUANTITY_INCREASE: 'bg-amber-50 text-amber-800 ring-amber-200',
    QUANTITY_DECREASE: 'bg-violet-50 text-violet-700 ring-violet-200',
    QUANTITY_REVIEW: 'bg-slate-100 text-slate-600 ring-slate-200',
    SCHEDULE_CANCELLED: 'bg-violet-50 text-violet-700 ring-violet-200',
    CANCELLED_AFTER_ORDER: 'bg-red-50 text-red-700 ring-red-200',
  } as Record<BusinessOrderAlertKind, string>)[kind]
}

function businessAlertStatusLabel(status: CartonExceptionResponse['status']) {
  return ({
    OPEN: '待处理',
    IN_PROGRESS: '处理中',
    RESOLVED: '已解决',
    CLOSED: '已关闭',
  } as Record<CartonExceptionResponse['status'], string>)[status]
}

function businessAlertActionLabel(alert: BusinessOrderAlert) {
  if (alert.reminder?.state === 'CHANGE_REVIEW') return '复核下单依据'
  if (dashboardActive.value && ['QUANTITY_INCREASE', 'QUANTITY_DECREASE'].includes(alert.kind)) return '处理数量变化'
  if (alert.kind === 'CANCELLED_AFTER_ORDER' || alert.kind === 'SCHEDULE_CANCELLED') return '核实退单'
  if (alert.kind === 'MISSING_ORDER' || alert.kind === 'NEW_ORDER') return alert.order ? '查看订单' : '按提醒新建'
  if (alert.kind === 'QUANTITY_INCREASE' && alert.order && canAppendOrder(alert.order.order_no)) return '追加订单'
  if (alert.kind === 'QUANTITY_DECREASE' && alert.orderStatus === 'CONFIRMED') {
    return alert.scheduleQuantity <= 0 ? '取消订单' : '调整订单数量'
  }
  if (alert.kind === 'QUANTITY_DECREASE' && alert.order && canReduceSubmittedOrder(alert.order.order_no)) return '减少未入库量'
  if (alert.orderNo) return alert.orderStatus === 'PENDING_SUPPLIER' ? '查看锁定订单' : '查看订单'
  return '核对提醒'
}

function businessAlertActionDisabled(alert: BusinessOrderAlert) {
  if (!apiConnected.value || (usesDashboardWorkspace.value && backendLoading.value) || dashboardActionBusy.value || ['RESOLVED', 'CLOSED'].includes(alert.status)) return true
  if (dashboardActive.value && ['MISSING_ORDER', 'NEW_ORDER'].includes(alert.kind)) return !alert.sourceRow || (!alert.order && (!canIssuePurchaseOrders.value || !canUseScheduleSource(alert.sourceRow) || savingOrder.value))
  if (['MISSING_ORDER', 'NEW_ORDER'].includes(alert.kind)) {
    if (!alert.sourceRow) return true
    const orders = scheduleOrdersForSource(alert.sourceRow)
    return orders.length !== 1 && (orders.length > 1 || !canIssuePurchaseOrders.value
      || scheduleSourceIsMarked(alert.sourceRow) || !canUseScheduleSource(alert.sourceRow) || savingOrder.value)
  }
  return false
}

function openBusinessAlertException(alert: BusinessOrderAlert) {
  if (!alert.exception || alert.reminder?.state === 'CHANGE_REVIEW'
    || alert.reminder?.state === 'REVIEW' && alert.kind === 'QUANTITY_REVIEW') {
    clearWeeklyFilters()
    legacyWeeklyBatch.value = true
    pendingScheduleNavigation.value = { batchId: alert.batchId, kind: 'WEEKLY_SCHEDULE' }
    weeklyCheckMode.value = 'ORDER_GAP'
    selectedWeeklyBatchId.value = ''; selectedWeeklyFileName.value = ''; localWeeklyChecks.splice(0)
    selectedCustomer.value = '全部客户'; globalSearch.value = ''
    setActiveTab('weekly-check')
    return
  }
  exceptionStatusFilter.value = 'ALL'; exceptionTypeFilter.value = 'ALL'
  globalSearch.value = alert.alertNo
  setActiveTab('exceptions')
}

async function openBusinessAlertOrder(alert: BusinessOrderAlert) {
  if (dashboardActive.value) {
    const current = await loadDashboardAlertContext(alert)
    if (!current) return
    alert = current
  }
  if (businessAlertActionDisabled(alert)) return
  if (alert.reminder?.state === 'CHANGE_REVIEW'
    || alert.reminder?.state === 'REVIEW' && alert.kind === 'QUANTITY_REVIEW') {
    openBusinessAlertException(alert)
    return
  }
  if (alert.kind === 'CANCELLED_AFTER_ORDER' || alert.kind === 'SCHEDULE_CANCELLED') {
    openBusinessAlertException(alert)
    return
  }
  if (alert.kind === 'MISSING_ORDER' || alert.kind === 'NEW_ORDER') {
    if (alert.sourceRow) openOrderFromSchedule(alert.sourceRow, alert.batchId, `业务排期提醒 ${alert.alertNo}`)
    return
  }

  if (alert.kind === 'QUANTITY_INCREASE' && alert.order && canAppendOrder(alert.order.order_no)) {
    openAppendOrder(alert.order.order_no)
    appendOrderQuantity.value = alert.differenceQuantity
    appendOrderReason.value = `业务排期数量增加（${alert.alertNo}）`
    return
  }

  if (alert.kind === 'QUANTITY_DECREASE' && alert.order?.status === 'CONFIRMED') {
    if (alert.scheduleQuantity <= 0) {
      openCancelOrder(alert.order.order_no)
      cancelOrderReason.value = `业务排期取消订单（${alert.alertNo}）`
    } else {
      openEditOrderModal(alert.order.order_no)
      orderForm.orderQuantity = alert.scheduleQuantity
      orderChangeReason.value = `业务排期数量减少（${alert.alertNo}）`
    }
    return
  }

  if (alert.kind === 'QUANTITY_DECREASE' && alert.order && canReduceSubmittedOrder(alert.order.order_no)) {
    openReduceOrder(alert.order.order_no)
    reduceOrderQuantity.value = alert.scheduleQuantity <= 0
      ? Number(alert.order.product_order_quantity)
      : Math.abs(alert.differenceQuantity)
    reduceOrderReason.value = `业务排期数量减少（${alert.alertNo}）`
    return
  }

  if (alert.kind === 'QUANTITY_DECREASE' && alert.order && ['PARTIALLY_RECEIVED', 'COMPLETED'].includes(alert.order.status)) {
    globalSearch.value = alert.order.order_no
    clearOrderFilters()
    globalSearch.value = alert.orderNo
    setActiveTab('orders')
    void nextTick(() => {
      actionMessage.value = `订单 ${alert.order!.order_no} 当前没有可直接减少的未入库量；请查看订单明细，已入库记录如有错误请按库存冲销流程处理。`
    })
    return
  }

  if (alert.orderNo) {
    globalSearch.value = alert.orderNo
    clearOrderFilters()
    globalSearch.value = alert.orderNo
    setActiveTab('orders')
    void nextTick(() => {
      actionMessage.value = alert.orderStatus === 'PENDING_SUPPLIER'
        ? `订单 ${alert.orderNo} 已确认锁定；有权限的仓管或主管可按订单状态追加，或减少受保护数量之外的未入库量。`
        : `已定位提醒 ${alert.alertNo} 关联的订单 ${alert.orderNo}。`
    })
    return
  }
  openBusinessAlertException(alert)
}

function canMarkBusinessAlert(alert: BusinessOrderAlert) {
  const source = alert.sourceRow
  if (!source || source.can_operate_source === false || alert.orderNo || scheduleHasFormalOrder(source)) return false
  if (dashboardActive.value) {
    return apiConnected.value && canUndoScheduleImport.value && !dashboardActionBusy.value && Boolean(source.schedule_section === 'PENDING' && source.schedule_identity && source.source_sheet && source.source_row && ['正单', '正式PO', '加单', '改单'].includes(source.order_type || '') && Number(source.quantity) > 0 && !source.schedule_identity_duplicate && source.schedule_change !== 'REVIEW_REQUIRED') && ['MISSING_ORDER', 'NEW_ORDER'].includes(alert.kind)
  }
  return ['MISSING_ORDER', 'NEW_ORDER'].includes(alert.kind) && canMarkScheduleRow(mapWeeklyPreview(source, 0), alert.batchId)
}

async function markBusinessAlertOrdered(alert: BusinessOrderAlert) {
  if (dashboardActive.value) {
    const current = await loadDashboardAlertContext(alert)
    if (!current) return
    alert = current
  }
  if (canMarkBusinessAlert(alert) && alert.sourceRow) void markScheduleRows([mapWeeklyPreview(alert.sourceRow, 0)], alert.batchId)
}

async function loadDashboardAlertContext(alert: BusinessOrderAlert) {
  if (dashboardActionBusy.value || !apiConnected.value) return null
  const factory = selectedFactoryId.value, generation = ++dashboardActionGeneration, loadGeneration = backendLoadGeneration
  const viewer = authStore.currentUser?.id
  const workspaceTab = activeTab.value
  const current = () => factory === selectedFactoryId.value && usesDashboardWorkspace.value && activeTab.value === workspaceTab && generation === dashboardActionGeneration && loadGeneration === backendLoadGeneration && viewer === authStore.currentUser?.id
  dashboardActionBusy.value = true
  try {
    const result = await cartonDashboardApi.context(factory, alert.id)
    if (!current()) return null
    rememberImportBatch(weeklyImportHistory.value, result.batch)
    scheduleMarkRecords.value = result.marks
    orderRecords.value = result.orders
    scheduleOrderRecords.value = result.matching_orders
    scheduleEvidenceGeneration++; scheduleEvidenceLoading.value = false; scheduleEvidenceError.value = false
    localOrders.splice(0, localOrders.length, ...result.orders.map(mapOrder))
    return result.alert
  } catch (error) {
    if (current()) reportActionFailure(`提醒读取失败：${getApiErrorMessage(error)}`)
    return null
  } finally { if (generation === dashboardActionGeneration) dashboardActionBusy.value = false }
}

const orderFormQuantityLines = computed(() => orderForm.materials.map(line => ({
  packaging_type: line.packagingType, usage_quantity: line.unitsPerCarton, quantity_rule: line.quantityRule,
})))
const orderFormDemands = computed(() => paperDemands(orderForm.orderQuantity, orderFormQuantityLines.value))
function suggestOrderQuantityMode(material: OrderFormMaterialLine, index: number) {
  if (editingOrderNo.value || material.quantityRule || orderForm.quantityBasis === 'EXPLICIT' || !paperStandard(material.packagingType)?.card) return
  const parents = orderForm.materials.map((line, i) => ({ line, no: i + 1 })).filter(row => row.no !== index + 1 && row.line.quantityRule?.mode !== 'PER_CARTON')
  material.quantityRule = { mode: 'PER_CARTON', carton_line_no: parents.length === 1 ? parents[0]!.no : null, per_carton_quantity: 1, manual_quantity: null }
}
function manualOrderQuantity(material: OrderFormMaterialLine, value: string) {
  material.quantityRule = { mode: 'PACKING', ...material.quantityRule, manual_quantity: value }
}
function restoreOrderQuantity(material: OrderFormMaterialLine) {
  if (material.quantityRule) material.quantityRule = { ...material.quantityRule, manual_quantity: null }
}

function addOrderMaterialLine() {
  orderForm.materials.push({
    id: `FORM-MAT-${createRandomUuid()}`,
    packagingType: '',
    paperQuality: '',
    specification: '',
    requiredQuantity: '',
    unitsPerCarton: orderForm.quantityBasis === 'EXPLICIT' ? '' : 1,
    unit: '张',
    dimensionUnit: newPaperDimensionUnit.value,
    unitPrice: 0,
    currency: 'CNY',
    priceSource: 'manual',
    note: '',
  })
}

function removeOrderMaterialLine(index: number) {
  if (orderForm.materials.length === 1) {
    reportActionFailure('一张合同至少需要保留一条纸品明细。')
    return
  }
  orderForm.materials.splice(index, 1)
  orderForm.materials.forEach(line => { line.quantityRule = referencesAfterRemoval(line.quantityRule, index) })
}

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
    const exceptions = await cartonProcurementApi.listExceptions(factoryId)
    if (factoryId !== selectedFactoryId.value) return
    exceptionRecords.value = exceptions
    localExceptions.splice(0, localExceptions.length, ...exceptions.map(mapException))
    actionMessage.value = `送货单导入“${batch.original_filename}”已删除；其派生异常已清理，订单、收料和库存未受影响。`
  } catch (error) {
    if (factoryId === selectedFactoryId.value) reportActionFailure(deleted
      ? `送货单导入“${batch.original_filename}”已删除，异常列表刷新失败：${getApiErrorMessage(error)}。请刷新查看，勿重复删除。`
      : `送货单导入未删除：${getApiErrorMessage(error)}`, deleted ? 'warning' : 'error')
  } finally {
    deletingReceiptImport.value = false
  }
}

function triggerWeeklyImport() {
  if (!weeklyImportCustomer.value || !apiConnected.value || !canUndoScheduleImport.value || importingWeekly.value || scheduleScopeErrors(weeklyImportScope.value).length) return
  weeklyFileInput.value?.click()
}

function triggerInspectionImport() {
  inspectionFileInput.value?.click()
}

function rememberImportBatch(history: CartonImportBatchResponse[], batch: CartonImportBatchResponse) {
  const index = history.findIndex((item) => item.id === batch.id)
  if (index >= 0) history.splice(index, 1)
  history.unshift(batch)
}

function restoreWeeklyImport(batch: CartonImportBatchResponse, knownLatest = '') {
  if (showScheduleSummary.value) summaryRevision.value++
  latestKnownForRestoredBatch = knownLatest
  activeWeeklyBatch.value = batch
  if (batch.status === 'REJECTED') return
  const customerCode = batch.parse_summary.schedule_customer?.customer_code || '__UNBOUND__'
  if (scheduleCustomer.value !== '全部客户' && scheduleCustomer.value !== customerCode) scheduleCustomer.value = customerCode
  if (batch.id !== selectedWeeklyBatchId.value) {
    selectedScheduleRowIds.value = []
    scheduleOrderTypeFilter.value = 'ALL'
  }
  selectedWeeklyBatchId.value = batch.id
  const rows = batch.parse_summary.rows ?? []
  selectedWeeklyFileName.value = batch.original_filename
  localWeeklyChecks.splice(0, localWeeklyChecks.length, ...rows.map(mapWeeklyPreview))
  actionMessage.value = `已查看 ${batch.original_filename} 的历史核对结果：${batch.parse_summary.row_count ?? rows.length} 行。`
}

function restoreInspectionImport(batch: CartonImportBatchResponse) {
  activeInspectionBatch.value = batch
  if (batch.status === 'REJECTED') return
  selectedInspectionBatchId.value = batch.id
  const rows = batch.parse_summary.rows ?? []
  selectedInspectionFileName.value = batch.original_filename
  inspectionAdvanceDays.value = batch.parse_summary.advance_days ?? inspectionAdvanceDays.value
  localInspectionChecks.splice(0, localInspectionChecks.length, ...rows.map(mapInspectionPreview))
  actionMessage.value = `已查看 ${batch.original_filename} 的历史交期提醒：${batch.parse_summary.reminder_count ?? rows.length} 条。`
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
  rememberImportBatch(batch.import_type === 'WEEKLY_SCHEDULE' ? weeklyImportHistory.value : inspectionImportHistory.value, updated)
  exceptionRecords.value = exceptionRecords.value.filter(item => item.source_id !== batch.id)
  localExceptions.splice(0, localExceptions.length, ...exceptionRecords.value.map(mapException))
  selectedExceptionNos.value = selectedExceptionNos.value.filter(id => exceptionRecords.value.some(item => item.exception_no === id))
  if (selectedWeeklyBatchId.value === batch.id) {
    selectedWeeklyFileName.value = ''; selectedWeeklyBatchId.value = ''; localWeeklyChecks.splice(0)
  }
  if (selectedInspectionBatchId.value === batch.id) {
    selectedInspectionFileName.value = ''; selectedInspectionBatchId.value = ''; localInspectionChecks.splice(0)
  }
  undoImportTarget.value = null
  await refreshAfterSavedAction(`已整批撤销 ${batch.original_filename} 的核对结果和异常工作项，原始记录保留；可重新导入该文件生成新批次。`, factoryId)
  await nextTick()
  if (selectedFactoryId.value === factoryId && activeTab.value === 'weekly-check' && weeklyCheckMode.value === 'HISTORY') {
    scheduleHistoryList.value?.focus({ preventScroll: true })
  }
}

async function handleWeeklyFile(event: Event) {
  clearActionNotice()
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  input.value = ''
  if (!weeklyImportCustomer.value || !apiConnected.value || !canUndoScheduleImport.value || importingWeekly.value) {
    reportActionFailure('请先选择当前厂区基础资料中的排期客户，再导入文件。')
    return
  }
  const scopeErrors = scheduleScopeErrors(weeklyImportScope.value)
  if (scopeErrors.length) { reportActionFailure(scopeErrors.join(' ')); return }
  const factoryId = selectedFactoryId.value, customerCode = weeklyImportCustomer.value.customer_code
  const scope = { ...weeklyImportScope.value }
  const generation = ++weeklyImportGeneration
  importingWeekly.value = true
  let importedBatch: CartonImportBatchResponse | null = null
  try {
    const batch = await cartonProcurementApi.uploadWeeklySchedule(factoryId, file, customerCode, scope)
    importedBatch = batch
    if (factoryId !== selectedFactoryId.value || generation !== weeklyImportGeneration) return
    const rows = batch.parse_summary.rows ?? []
    rememberImportBatch(weeklyImportHistory.value, batch)
    scheduleCustomer.value = customerCode; selectedCustomer.value = '全部客户'
    restoreWeeklyImport(batch)
    await refreshScheduleEvidence()
    if (factoryId !== selectedFactoryId.value || generation !== weeklyImportGeneration) return
    apiConnected.value = true
    actionMessage.value = batch.duplicate
      ? `排期“${file.name}”已导入过，已恢复原核对结果；没有重复生成异常。`
      : `排期已核对 ${batch.parse_summary.row_count ?? rows.length} 行：匹配 ${batch.parse_summary.matched_count ?? 0} 行，待处理 ${batch.parse_summary.issue_count ?? 0} 行；未创建任何正式订单。`
    if (batch.parse_summary.reimported_from_batch_id && !batch.duplicate) {
      actionMessage.value = `已重新导入为新批次，原撤销记录保留。${actionMessage.value}`
    }
    reportEmptyImport(batch, '排期')
    const exceptions = await cartonProcurementApi.listExceptions(factoryId)
    if (factoryId !== selectedFactoryId.value || generation !== weeklyImportGeneration) return
    exceptionRecords.value = exceptions
    localExceptions.splice(0, localExceptions.length, ...exceptions.map(mapException))
  } catch (error) {
    if (factoryId === selectedFactoryId.value && generation === weeklyImportGeneration) reportActionFailure(importedBatch
      ? `排期“${file.name}”已保存为批次 ${importedBatch.id}，异常列表刷新失败：${getApiErrorMessage(error)}。请刷新查看，勿重复导入。`
      : `排期导入失败：${getApiErrorMessage(error)}`, importedBatch ? 'warning' : 'error')
  } finally {
    if (generation === weeklyImportGeneration) importingWeekly.value = false
  }
}

async function handleInspectionFile(event: Event) {
  clearActionNotice()
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  selectedInspectionFileName.value = file.name
  input.value = ''
  importingInspection.value = true
  const factoryId = selectedFactoryId.value
  let importedBatch: CartonImportBatchResponse | null = null
  inspectionAdvanceDays.value = Math.max(0, Math.min(30, Math.round(Number(inspectionAdvanceDays.value) || 0)))
  try {
    const batch = await cartonProcurementApi.uploadInspectionSchedule(
      factoryId,
      file,
      inspectionAdvanceDays.value,
    )
    importedBatch = batch
    if (factoryId !== selectedFactoryId.value) return
    const rows = batch.parse_summary.rows ?? []
    rememberImportBatch(inspectionImportHistory.value, batch)
    restoreInspectionImport(batch)
    apiConnected.value = true
    actionMessage.value = batch.duplicate
      ? `查货合同“${file.name}”已按提前 ${inspectionAdvanceDays.value} 天核对过，已恢复原提醒结果。`
      : `查货合同已核对 ${batch.parse_summary.row_count ?? rows.length} 行：生成 ${batch.parse_summary.reminder_count ?? 0} 条提醒，其中逾期 ${batch.parse_summary.overdue_count ?? 0} 条、临近 ${batch.parse_summary.due_soon_count ?? 0} 条；未创建订单或库存。`
    if (batch.parse_summary.reimported_from_batch_id && !batch.duplicate) {
      actionMessage.value = `已重新导入为新批次，原撤销记录保留。${actionMessage.value}`
    }
    reportEmptyImport(batch, '查货合同')
    const exceptions = await cartonProcurementApi.listExceptions(factoryId)
    if (factoryId !== selectedFactoryId.value) return
    exceptionRecords.value = exceptions
    localExceptions.splice(0, localExceptions.length, ...exceptions.map(mapException))
  } catch (error) {
    if (factoryId === selectedFactoryId.value) reportActionFailure(importedBatch
      ? `查货合同“${file.name}”已保存为批次 ${importedBatch.id}，异常列表刷新失败：${getApiErrorMessage(error)}。请刷新查看，勿重复导入。`
      : `查货合同导入失败：${getApiErrorMessage(error)}`, importedBatch ? 'warning' : 'error')
  } finally {
    importingInspection.value = false
  }
}

function reportEmptyImport(batch: CartonImportBatchResponse, label: string) {
  if ((batch.parse_summary.row_count ?? batch.parse_summary.rows?.length ?? 0) > 0) return
  const reasons = batch.parse_summary.warnings?.filter(Boolean).join('；') || batch.parse_summary.message || '文件中没有可识别的业务明细，请核对工作表和表头'
  reportActionFailure(`${label}文件已接收，但未识别到有效明细：${reasons}。导入记录已保留，请核对原文件后重试。`, 'warning')
}

function setReceiptFeedback(message: string, tone: 'error' | 'warning' = 'error') {
  receiptFeedbackMessage.value = message
  receiptFeedbackTone.value = tone
  reportActionFailure(message, tone)
}

async function finishPostedReceipt(message: string, factoryId: ProductionFactoryContextId) {
  const viewerKey = specialViewerKey.value
  receiptFeedbackMessage.value = ''
  actionMessage.value = message
  actionNoticeTone.value = 'success'
  actionNoticeMessage.value = message
  const closeManualEntry = receiptEntryMode.value === 'MANUAL'
  if (closeManualEntry) showReceiptDialog.value = false
  let refreshError: string | undefined
  try {
    const refresh = await refreshAfterSavedAction(message, factoryId)
    if (refresh && !refresh.success) refreshError = refresh.error
  } catch (error) {
    if (factoryId !== selectedFactoryId.value || viewerKey !== specialViewerKey.value) return
    refreshError = getApiErrorMessage(error)
    reportActionFailure(`${message} 台账刷新失败：${refreshError}。请刷新页面查看，勿重复入库。`, 'warning')
  }
  if (!closeManualEntry && refreshError && factoryId === selectedFactoryId.value && viewerKey === specialViewerKey.value) {
    setReceiptFeedback(`${message} 台账刷新失败：${refreshError}。请刷新页面查看，勿重复入库。`, 'warning')
  }
}

function focusReceiptField(field: HTMLInputElement | null) {
  void nextTick(() => {
    field?.focus()
    field?.scrollIntoView?.({ behavior: 'smooth', block: 'center' })
  })
}

async function saveWarehouseReceipt(payload: Parameters<typeof cartonProcurementApi.createReceipt>[0], lines: ReceiptReviewLine[]) {
  const body = {
    factory_id: payload.factory_id, delivery_note_no: payload.delivery_note_no, delivery_date: payload.delivery_date,
    acceptance_date: payload.acceptance_date, split_confirmation: payload.split_confirmation,
    order_revisions: Object.fromEntries(selectedManualReceiptOrders.value.map(order => [order.order_no, order.revision])),
    formal_lines: payload.lines.filter((_, index) => !lines[index]?.specialRequestId),
    special_requests: selectedManualReceiptSpecials.value.map(request => ({ id: request.id, expected_revision: request.revision,
      lines: lines.filter(line => line.specialRequestId === request.id).map(line => ({ line_id: line.orderLineId,
        received_quantity: receiptLineGrossQuantity(line), damaged_quantity: line.damagedQuantity, rejected_quantity: line.rejectedQuantity,
        unusable_quantity: line.unusableQuantity, unit_price: line.unitPrice === '' || hasExplicitZeroReceiptPrice(line) && line.zeroPriceKind !== 'FREE' ? null : Number(line.unitPrice),
        location_allocations: receiptLineEffectiveQuantity(line) > 0 ? line.allocations : [],
      })),
    })).filter(request => request.lines.length),
  }
  const fingerprint = JSON.stringify(body)
  if (pendingWarehouseSubmission?.fingerprint !== fingerprint) pendingWarehouseSubmission = { fingerprint, requestId: createRandomUuid() }
  const result = await cartonUnifiedDeliveriesApi.warehouseReceive({ ...body, request_id: pendingWarehouseSubmission.requestId })
  if (!result.receipts.length) throw new Error('入库结果未能确认，请先核对收料历史')
  return result.receipts[0]!
}

async function saveReceiptFeedback() {
  const factoryId = selectedFactoryId.value
  const viewerKey = specialViewerKey.value
  if (savingReceipt.value || currentReceipt.value) return
  receiptFeedbackMessage.value = ''
  if (receiptLocationsLoading.value || receiptLocationsError.value) {
    setReceiptFeedback(receiptLocationsLoading.value ? '入库未完成：正在读取仓位，请稍后再确认。' : '入库未完成：仓位资料读取失败，请先刷新仓位后再确认。')
    return
  }
  const candidateLines = selectedReceiptLines.value
  if (!candidateLines.length) {
    setReceiptFeedback(receiptEntryMode.value === 'MANUAL'
      ? '请先勾选本次到货的纸品，并填写本次实际收到数量。'
      : '当前没有已复核的送货明细；导入文件后须先完成字段匹配，才能提交正式收料反馈。')
    return
  }
  if (receiptEntryMode.value === 'IMPORT' && !receiptBatchId.value) {
    setReceiptFeedback('入库未完成：请先导入送货单并完成订单纸品匹配。')
    return
  }
  if (candidateLines.some((row) => row.sourceType === 'FORMAL_ORDER' && !row.orderLineId)) {
    setReceiptFeedback('入库未完成：正式订单收料必须先完成订单纸品匹配。')
    return
  }
  const incompleteAdHocLine = candidateLines.find((row) => row.sourceType === 'AD_HOC' && !row.specialRequestId && [
    ...(row.unorderedReceipt ? [row.dimensionUnit ?? ''] : [row.customerCode, row.itemNo]),
    row.packagingType,
    row.paperQuality,
    row.specification,
    row.unit,
  ].some((value) => !value.trim()))
  if (incompleteAdHocLine) {
    setReceiptFeedback(incompleteAdHocLine.unorderedReceipt ? '入库未完成：无落单入库必须补齐纸品类型、纸质、规格、尺寸单位和计数单位。' : '入库未完成：非正式/打板收料必须补齐客户、货号、纸品类型、纸质、规格和单位。')
    return
  }
  if (candidateLines.some(row => row.sourceType === 'FORMAL_ORDER' && (Number(row.deliveryQuantity) > 0 || Number(row.receivedQuantity) > 0) && (!row.paperQuality.trim() || !row.specification.trim()))) {
    setReceiptFeedback('入库未完成：请补齐本次收料纸品的纸质和规格。')
    return
  }
  if (receiptUnsubmittedOrderNos.value.length) {
    setReceiptFeedback(`入库未完成：订单 ${receiptUnsubmittedOrderNos.value.join('、')} 尚未发送给供应商，必须先发送给供应商后才能登记收料。`)
    return
  }
  if (!receiptDeliveryNoteNo.value.trim()) {
    setReceiptFeedback('入库未完成：请先填写送货单号（送货单当前显示“待识别”）。')
    focusReceiptField(manualDeliveryNoteInput.value)
    return
  }
  if (!receiptDeliveryDate.value) {
    setReceiptFeedback('入库未完成：请先填写送货日期。')
    focusReceiptField(manualDeliveryDateInput.value)
    return
  }
  if (!receiptAcceptanceDate.value) {
    setReceiptFeedback('入库未完成：请填写实际验收日期，用于供应商对账月份。')
    focusReceiptField(manualAcceptanceDateInput.value)
    return
  }
  if (candidateLines.some(row => [row.deliveryQuantity, receiptLineGrossQuantity(row), row.damagedQuantity, row.rejectedQuantity, row.unusableQuantity].some(value => !Number.isFinite(Number(value)) || Number(value) < 0))) {
    setReceiptFeedback('入库未完成：收料数量必须是大于或等于 0 的有效数字。')
    return
  }
  if (candidateLines.some(row => !Number.isFinite(receiptLineEffectiveQuantity(row)))) {
    setReceiptFeedback(receiptEntryMode.value === 'MANUAL'
      ? '入库未完成：破损、拒收和其他不可用数量之和不能大于本次送货数量。'
      : '入库未完成：破损、拒收和其他不可用数量之和不能大于实收数量。')
    return
  }
  if (candidateLines.some((row) => receiptLineGrossQuantity(row) > Number(row.deliveryQuantity))) {
    setReceiptFeedback('入库未完成：实收数量不能大于送货数量。')
    return
  }
  if (receiptEntryMode.value === 'MANUAL' && candidateLines.some((row) => (row.sourceType === 'FORMAL_ORDER' || derivedManualReceipt(row))
    && (receiptLineEffectiveQuantity(row) > row.remainingQuantity || derivedManualReceipt(row) && receiptLineGrossQuantity(row) > row.remainingQuantity))) {
    setReceiptFeedback('入库未完成：人工录入的送货数量或实收入库量不能大于该订单明细当前待收数量。')
    return
  }
  if (receiptEntryMode.value === 'MANUAL' && candidateLines.some(row => row.selectedForReceipt === true && receiptLineGrossQuantity(row) <= 0)) {
    setReceiptFeedback('入库未完成：请为每条勾选纸品填写大于 0 的本次实际收到数量；未到货纸品请取消勾选。')
    return
  }
  const linesToSubmit = candidateLines.filter((row) => Number(row.deliveryQuantity) > 0 || receiptLineGrossQuantity(row) > 0)
  if (linesToSubmit.some(receiptReplacementNeedsReview)) {
    setReceiptFeedback('历史补单收料尚未关联，请核对原收料后通过冲销重录关联补单，再继续入库。')
    return
  }
  if (!linesToSubmit.length) {
    setReceiptFeedback('入库未完成：请至少填写一条大于 0 的送货或实收数量。')
    return
  }
  const missingPrice = linesToSubmit.find(row => derivedManualReceipt(row) && !freeReplacement(row) && row.unitPrice === '')
  if (missingPrice) {
    setReceiptFeedback(`入库未完成：${missingPrice.orderNo} · ${missingPrice.description} 请填写单价。价格未定时，填 0 并选择「暂未定价」。`)
    return
  }
  const invalidPriceLine = linesToSubmit.find((row) => {
    if (freeReplacement(row)) return false
    const price = String(row.unitPrice ?? '').trim()
    return (row.unorderedReceipt && Number(price) <= 0) || !/^\d{1,12}(\.\d{1,6})?$/.test(price)
  })
  if (invalidPriceLine) {
    setReceiptFeedback('入库未完成：无落单入库单价须大于 0；其他收料单价须为大于或等于 0 的数字，最多 12 位整数和 6 位小数。零价请选择免费赠送或暂未定价。')
    return
  }
  const missingZeroChoice = linesToSubmit.find(row => derivedManualReceipt(row) && !freeReplacement(row) && hasExplicitZeroReceiptPrice(row) && !row.zeroPriceKind)
  if (missingZeroChoice) {
    setReceiptFeedback(`入库未完成：${missingZeroChoice.orderNo} · ${missingZeroChoice.description} 单价为 0，请选择「暂未定价」或「建议免费」。`)
    return
  }
  savingReceipt.value = true
  const willCompleteOrder = manualReceiptWillCompleteOrder.value
  const includesAdHoc = hasAdHocReceiptLines.value
  const targetOrderNos = [...manualReceiptOrderNos.value, ...selectedManualReceiptSpecials.value.map(row => row.request_no)].join('、')
  let receiptStep = '核对入库仓位'
  try {
    for (const row of candidateLines) {
      const effective = receiptLineEffectiveQuantity(row)
      if (effective > 0 && (!row.allocations?.length || row.allocations.some(part => !part.location_id || !Number.isFinite(Number(part.quantity)) || Number(part.quantity) <= 0) || Math.abs(row.allocations.reduce((sum, part) => sum + Number(part.quantity), 0) - effective) > 0.00001)) {
        throw new Error(`${row.contractNo} ${row.itemNo}：请选择入库仓位，分仓合计须等于有效入库数量。`)
      }
    }
    receiptStep = '提交收料并过账'
    const receiptPayload: Parameters<typeof cartonProcurementApi.createReceipt>[0] = {
      ...(legacyReceiptCorrection.value ? { legacy_correction_receipt_id: legacyReceiptCorrection.value.receiptId, supplier_id: legacyReceiptCorrection.value.supplierId } : {}),
      post_immediately: true,
      split_confirmation: splitReceiptConfirmation.value,
      factory_id: factoryId,
      delivery_note_no: receiptDeliveryNoteNo.value.trim(),
      delivery_date: receiptDeliveryDate.value,
      acceptance_date: receiptAcceptanceDate.value,
      import_batch_id: receiptEntryMode.value === 'IMPORT' ? receiptBatchId.value : null,
      note: receiptCorrectionNote.value || (receiptEntryMode.value === 'UNORDERED' ? '供应商送货，无落单入库' : receiptEntryMode.value === 'MANUAL'
        ? `人工批量录入订单收料：${manualReceiptOrderNos.value.join('、')}`
        : `来源文件：${selectedReceiptFileName.value}；已逐行人工复核；非正式/打板明细 ${adHocReceiptLineCount.value} 行`),
      lines: linesToSubmit.map((row) => ({
        source_type: row.sourceType,
        unordered_receipt: row.unorderedReceipt || false,
        ...(row.unorderedReceipt ? { dimension_unit: row.dimensionUnit as 'cm' | 'in' } : {}),
        replenishment_issue_id: row.replenishmentIssueId || undefined,
        material_correction_id: row.materialCorrectionId,
        order_line_id: row.orderLineId || null,
        customer_code: row.customerCode,
        contract_no: row.contractNo,
        item_no: row.itemNo,
        packaging_type: row.packagingType,
        paper_quality: row.paperQuality,
        specification: row.specification,
        unit: row.unit,
        currency: row.currency,
        delivered_quantity: Number(row.deliveryQuantity),
        received_quantity: receiptLineGrossQuantity(row),
        damaged_quantity: Number(row.damagedQuantity),
        rejected_quantity: Number(row.rejectedQuantity),
        unusable_quantity: Number(row.unusableQuantity),
        unit_price: freeReplacement(row) || row.unitPrice === '' ? undefined : Number(row.unitPrice),
        zero_price_kind: !freeReplacement(row) && hasExplicitZeroReceiptPrice(row) ? row.zeroPriceKind || 'PENDING' : undefined,
        location: row.location,
        location_allocations: receiptLineEffectiveQuantity(row) > 0 ? row.allocations : [],
        feedback_note: row.unorderedReceipt ? '供应商送货，无落单入库，人工复核' : row.sourceType === 'AD_HOC'
          ? '送货单未匹配正式订单，作为非正式/打板收料人工复核'
          : receiptEntryMode.value === 'MANUAL' ? '仓管人工录入收料' : '导入识别后人工复核',
      })),
    }
    const savedReceipt = usesWarehouseReceipt.value ? await saveWarehouseReceipt(receiptPayload, linesToSubmit) : await cartonProcurementApi.createReceipt(receiptPayload)
    if (factoryId !== selectedFactoryId.value || viewerKey !== specialViewerKey.value) return
    legacyReceiptCorrection.value = null
    currentReceipt.value = savedReceipt
    receiptAcceptanceDate.value = currentReceipt.value.acceptance_date ?? ''
    if (currentReceipt.value.status !== 'POSTED') {
      setReceiptFeedback(currentReceipt.value.status === 'REVERSED'
        ? '原入库单已被冲销，本次重试没有再次入库，请到收料历史查看原记录。'
        : '此单尚未入库，请继续确认原单；不要另建一张重复收料单。')
      return
    }
    const message = includesAdHoc
      ? `入库成功：送货单 ${receiptDeliveryNoteNo.value} 已生成独立入库流水，并纳入对应月份月结。`
      : willCompleteOrder
      ? `入库成功：订单 ${targetOrderNos} 的全部明细已收齐并自动完成。`
      : `入库成功：送货单 ${receiptDeliveryNoteNo.value} 已生成库存流水，未收齐订单保持“部分收料”。`
    await finishPostedReceipt(message, factoryId)
  } catch (error) {
    if (factoryId !== selectedFactoryId.value || viewerKey !== specialViewerKey.value) return
    setReceiptFeedback(`入库未完成（${receiptStep}）：${getApiErrorMessage(error)}${receiptStep === '提交收料并过账' ? '。如请求超时，请先核对收料历史再重试。' : ''}`)
  } finally {
    if (factoryId === selectedFactoryId.value && viewerKey === specialViewerKey.value) savingReceipt.value = false
  }
}

async function confirmCurrentReceipt() {
  if (!currentReceipt.value || confirmingReceipt.value || currentReceipt.value.status !== 'PENDING_CONFIRMATION') return
  confirmingReceipt.value = true
  const factoryId = selectedFactoryId.value
  const viewerKey = specialViewerKey.value
  try {
    const willCompleteOrder = manualReceiptWillCompleteOrder.value
    const includesAdHoc = hasAdHocReceiptLines.value
    const targetOrderNos = manualReceiptOrderNos.value.join('、')
    const savedReceipt = await cartonProcurementApi.confirmReceipt(
      factoryId,
      currentReceipt.value.id,
      currentReceipt.value.revision,
      splitReceiptConfirmation.value,
    )
    if (factoryId !== selectedFactoryId.value || viewerKey !== specialViewerKey.value) return
    currentReceipt.value = savedReceipt
    receiptAcceptanceDate.value = currentReceipt.value.acceptance_date ?? ''
    if (savedReceipt.status !== 'POSTED') {
      setReceiptFeedback('此单尚未确认入库，请核对收料历史。')
      return
    }
    const confirmedReceiptNo = currentReceipt.value.receipt_no
    const message = includesAdHoc
      ? `收料单 ${confirmedReceiptNo} 已人工确认；非正式/打板明细已生成独立入库流水，并纳入对应月份月结。`
      : willCompleteOrder
      ? `收料单 ${confirmedReceiptNo} 已确认入库，订单 ${targetOrderNos} 的全部明细已收齐并自动完成。`
      : `收料单 ${confirmedReceiptNo} 已确认入库；后端已生成库存流水，未收齐订单保持“部分收料”。`
    await finishPostedReceipt(message, factoryId)
  } catch (error) {
    if (factoryId !== selectedFactoryId.value || viewerKey !== specialViewerKey.value) return
    setReceiptFeedback(`确认入库未完成（提交确认并过账）：${getApiErrorMessage(error)}。如请求超时，请先核对收料历史再重试。`)
  } finally {
    confirmingReceipt.value = false
  }
}

async function generateClosingSnapshot() {
  if (!apiConnected.value || !canManageClosingPrices.value || closingBusyId.value || !closingPeriod.value) return
  const factory = selectedFactoryId.value, period = closingPeriod.value, generation = ++closingGeneration
  const current = () => factory === selectedFactoryId.value && generation === closingGeneration
  closingQueryPeriod.value = period
  closingBusyId.value = 'generate'
  try {
    const closings = await cartonProcurementApi.generateClosings(factory, period)
    if (!current()) return
    closingRecords.value = [...closingRecords.value.filter(row => !closings.some(next => next.id === row.id)), ...closings]
    localClosings.splice(0, localClosings.length, ...closingRecords.value.map(mapClosing))
    actionMessage.value = `已生成 ${period} 月结草稿，共 ${closings.filter(row => row.status !== 'LOCKED').length} 份待重新核对；已锁账快照保留。`
  } catch (error) {
    if (current()) reportActionFailure(`月结生成失败：${getApiErrorMessage(error)}`)
  } finally {
    if (current()) closingBusyId.value = ''
  }
}

function closingNextStatus(status: CartonClosingResponse['status']) {
  return ({ DRAFT: 'PENDING', PENDING: 'CONFIRMED', CONFIRMED: 'LOCKED' } as const)[status as 'DRAFT' | 'PENDING' | 'CONFIRMED']
}

function closingActionLabel(status: CartonClosingResponse['status']) {
  return ({ DRAFT: '提交核对', PENDING: '核对确认', CONFIRMED: '最终锁账', LOCKED: '已最终锁账' } as const)[status]
}

function closingRecord(rowId: string) {
  return closingRecords.value.find((row) => row.id === rowId)
}

function closingQuantityText(rowId: string, field: 'opening_quantity' | 'inbound_quantity' | 'outbound_quantity' | 'adjustment_quantity' | 'ending_quantity') {
  const amounts = closingRecord(rowId)?.quantities_by_unit ?? []
  return amounts.map(amount => {
    const value = Number(amount[field])
    const prefix = value > 0 && (field === 'inbound_quantity' || field === 'adjustment_quantity') ? '+' : value > 0 && field === 'outbound_quantity' ? '-' : ''
    return `${prefix}${value.toLocaleString('zh-CN', { maximumFractionDigits: 4 })} ${amount.unit}`
  }).join('\n') || '—'
}

function closingButtonLabel(rowId: string) {
  const closing = closingRecord(rowId)
  return closing ? closingActionLabel(closing.status) : '等待正式数据'
}

function closingButtonHint(rowId: string) {
  const closing = closingRecord(rowId)
  if (!closing) return '等待正式数据'
  if (closing.status === 'LOCKED' && closing.snapshot_stale) return '已锁账快照与当前流水不一致，请主管核对并按顺序解锁重核'
  if (closing.quantity_snapshot_missing) return closing.status === 'LOCKED' ? '旧锁账未保存分单位数量，原金额保留；如需补齐请解锁重核' : '旧月结未保存分单位数量，请重新生成草稿'
  if (closing.status === 'LOCKED') return '最终锁账后，禁止新增和冲销影响本期结存的流水'
  if (closing.snapshot_stale) return '收发数据已有变动，请重新生成草稿并核对'
  if (closing.status === 'CONFIRMED' && closing.period >= businessTodayIso().slice(0, 7)) return '月份尚未结束，可继续正常收发货'
  if (closing.status === 'CONFIRMED' && !canFinalizeClosing.value) return '最终锁账须由有权限的主管执行'
  return closing.status === 'CONFIRMED' ? '月份已结束，核对完成后可最终锁账' : '核对确认不限制正常收发货'
}

function closingButtonDisabled(rowId: string) {
  const closing = closingRecord(rowId)
  return !apiConnected.value || !authStore.can('carton_procurement:closing_manage')
    || !closing || closing.status === 'LOCKED' || Boolean(closingBusyId.value) || closing.snapshot_stale || closing.quantity_snapshot_missing
    || (closing.status === 'CONFIRMED' && (!canFinalizeClosing.value || closing.period >= businessTodayIso().slice(0, 7)))
    || (closing.status !== 'DRAFT' && Boolean(closing.pricing_issues?.length))
}

function openClosingDecision(closing: CartonClosingResponse, action: 'LOCK' | 'UNLOCK') {
  if (!canFinalizeClosing.value || closingBusyId.value) return
  closingDecision.value = { closing, action }
  closingDecisionReason.value = ''
  closingDecisionError.value = ''
}

async function confirmClosingDecision() {
  const decision = closingDecision.value
  const factoryId = selectedFactoryId.value
  if (!decision || closingBusyId.value || !canFinalizeClosing.value) return
  if (decision.action === 'UNLOCK' && closingDecisionReason.value.trim().length < 4) {
    closingDecisionError.value = '请填写至少 4 个字的解锁原因。'
    return
  }
  if (decision.action === 'LOCK' && closingButtonDisabled(decision.closing.id)) {
    closingDecisionError.value = closingButtonHint(decision.closing.id)
    return
  }
  closingBusyId.value = decision.closing.id
  try {
    const updated = decision.action === 'UNLOCK'
      ? await cartonProcurementApi.unlockClosing(factoryId, decision.closing, closingDecisionReason.value.trim())
      : await cartonProcurementApi.updateClosingStatus(factoryId, decision.closing, 'LOCKED')
    if (selectedFactoryId.value !== factoryId) return
    closingRecords.value = closingRecords.value.map((row) => row.id === updated.id ? updated : row)
    localClosings.splice(0, localClosings.length, ...closingRecords.value.map(mapClosing))
    closingDecision.value = null
    actionMessage.value = decision.action === 'UNLOCK'
      ? `${updated.customer_name} ${updated.period} ${updated.currency} 已解锁并退回草稿，原因已留痕；更正后需重新生成、核对确认。`
      : `${updated.customer_name} ${updated.period} ${updated.currency} 已最终锁账。`
  } catch (error) {
    if (selectedFactoryId.value !== factoryId) return
    const message = getApiErrorMessage(error)
    closingDecisionError.value = message.includes('Not Found') ? '当前后端尚未启用解锁接口，账目未改动。' : `操作失败：${message}`
  } finally {
    closingBusyId.value = ''
  }
}

function openPriceConfirmation(issue: NonNullable<typeof pricingTarget.value>) {
  pricingTarget.value = issue
  pricingAmount.value = ''
  pricingZeroConfirmed.value = false
  pricingReason.value = ''
  pricingFeedback.value = ''
}

async function confirmClosingPrice() {
  const target = pricingTarget.value
  if (!target || pricingBusy.value || !canManageClosingPrices.value) return
  if (!pricingAmount.value.trim() || !Number.isFinite(Number(pricingAmount.value)) || Number(pricingAmount.value) < 0) {
    pricingFeedback.value = '请输入有效的单价。'
    return
  }
  if (Number(pricingAmount.value) === 0 && !pricingZeroConfirmed.value) {
    pricingFeedback.value = '零单价需要明确勾选免费物料。'
    return
  }
  const factoryId = selectedFactoryId.value
  const viewer = specialViewerKey.value
  pricingBusy.value = true
  let saved = false
  try {
    await cartonProcurementApi.confirmInventoryPrice(target.movement_id, {
      factory_id: factoryId, unit_price: pricingAmount.value,
      zero_price_confirmed: pricingZeroConfirmed.value, reason: pricingReason.value.trim(),
    })
    saved = true
    if (factoryId !== selectedFactoryId.value || viewer !== specialViewerKey.value) return
    pricingTarget.value = null
    inventoryReportRefreshKey.value++
    actionMessage.value = '单价已核实，受影响的未锁账月结已退回草稿，请重新核对。'
    const rows = await cartonProcurementApi.listClosings(factoryId)
    if (factoryId !== selectedFactoryId.value || viewer !== specialViewerKey.value) return
    closingRecords.value = rows
    localClosings.splice(0, localClosings.length, ...rows.map(mapClosing))
  } catch (error) {
    if (factoryId !== selectedFactoryId.value || viewer !== specialViewerKey.value) return
    if (saved) reportActionFailure(`单价已保存，月结刷新失败：${getApiErrorMessage(error)}。请点击刷新查看，勿重复补价。`, 'warning')
    else pricingFeedback.value = `核价失败：${getApiErrorMessage(error)}`
  } finally {
    pricingBusy.value = false
  }
}

async function advanceClosing(rowId: string) {
  const closing = closingRecords.value.find((row) => row.id === rowId)
  if (!closing || closingButtonDisabled(rowId)) return
  if (closing.status === 'CONFIRMED') {
    openClosingDecision(closing, 'LOCK')
    return
  }
  const nextStatus = closingNextStatus(closing.status)
  if (!nextStatus) return
  const factoryId = selectedFactoryId.value
  closingBusyId.value = rowId
  try {
    const updated = await cartonProcurementApi.updateClosingStatus(factoryId, closing, nextStatus)
    if (factoryId !== selectedFactoryId.value) return
    closingRecords.value = closingRecords.value.map((row) => row.id === updated.id ? updated : row)
    localClosings.splice(0, localClosings.length, ...closingRecords.value.map(mapClosing))
    actionMessage.value = `${updated.customer_name} ${updated.period} 月结已更新为“${mapClosing(updated).status}”。`
  } catch (error) {
    if (factoryId !== selectedFactoryId.value) return
    reportActionFailure(`月结状态更新失败：${getApiErrorMessage(error)}`)
  } finally {
    closingBusyId.value = ''
  }
}

const canManageExceptions = computed(() => apiConnected.value && ['carton', 'pmc-warehouse'].some(
  dept => authStore.can('carton_procurement:exception_manage', selectedFactoryId.value, dept),
))

function canBulkAdvanceExceptions(status: CartonExceptionResponse['status']) {
  return canManageExceptions.value && !exceptionBusyId.value && selectedExceptionNos.value.length > 0
    && selectedExceptionNos.value.length <= 500
    && selectedExceptionNos.value.every(id => exceptionRecord(id)?.status === status)
    && selectedExceptionNos.value.every(id => {
      const row = exceptionRecord(id)
      return row?.category !== 'STOCKTAKE_REVIEW' || (canReviewStocktakeException()
        && (!['RESOLVED', 'CLOSED'].includes(nextExceptionStatus(status)) || Boolean(bulkExceptionNote.value.trim())))
    })
}

function canReviewStocktakeException() {
  return ['carton', 'pmc-warehouse'].some(dept => authStore.can('carton_procurement:order_adjust', selectedFactoryId.value, dept))
}

async function bulkAdvanceExceptions(status: CartonExceptionResponse['status']) {
  if (!canBulkAdvanceExceptions(status)) return
  const nextStatus = nextExceptionStatus(status)
  const note = bulkExceptionNote.value.trim()
  const factoryId = selectedFactoryId.value
  const records = selectedExceptionNos.value.map(id => exceptionRecord(id)!)
  exceptionBusyId.value = '__BULK__'
  try {
    const updated = await cartonProcurementApi.bulkUpdateExceptions(factoryId, records, nextStatus, note)
    if (factoryId !== selectedFactoryId.value) return
    const byId = new Map(updated.map(row => [row.id, row]))
    exceptionRecords.value = exceptionRecords.value.map(row => byId.get(row.id) || row)
    localExceptions.splice(0, localExceptions.length, ...exceptionRecords.value.map(mapException))
    selectedExceptionNos.value = selectedExceptionNos.value.filter(id => !records.some(row => row.exception_no === id))
    bulkExceptionNote.value = ''
    actionMessage.value = `已批量更新 ${updated.length} 条异常。`
  } catch (error) {
    if (factoryId === selectedFactoryId.value) reportActionFailure(`批量处理未生效：${getApiErrorMessage(error)}`)
  } finally { exceptionBusyId.value = '' }
}

function nextExceptionStatus(status: CartonExceptionResponse['status']) {
  return ({ OPEN: 'IN_PROGRESS', IN_PROGRESS: 'RESOLVED', RESOLVED: 'CLOSED', CLOSED: 'OPEN' } as const)[status]
}

function exceptionActionLabel(status: CartonExceptionResponse['status']) {
  return ({ OPEN: '开始处理', IN_PROGRESS: '标记已解决', RESOLVED: '关闭异常', CLOSED: '重新打开' } as const)[status]
}

function exceptionRecord(displayId: string) {
  return exceptionByNumber.value.get(displayId)
}

function restoreExceptionSourceFocus(event: Event) {
  if (exceptionSourceOpener?.isConnected) {
    event.preventDefault()
    exceptionSourceOpener.focus()
  }
  exceptionSourceOpener = null
}

watch([selectedFactoryId, specialViewerKey, activeTab], () => {
  exceptionSourceSequence++
  exceptionOrderLookup.value = ''
  exceptionDeliverySource.value = null
}, { flush: 'sync' })
onBeforeUnmount(() => { exceptionSourceSequence++ })

async function openExceptionSource(record: CartonExceptionResponse, event: Event) {
  const factory = selectedFactoryId.value
  if (!apiConnected.value || !record.source_id || record.factory_id !== factory || !canLeaveCarton()) return
  if (record.source_type === 'DELIVERY_NOTE') {
    exceptionSourceOpener = event.currentTarget as HTMLElement
    exceptionDeliverySource.value = record
    return
  }
  if (record.source_type === 'STOCKTAKE') {
    await openInventoryPage('inventory', true, false, record.source_id)
    return
  }
  if (record.source_type === 'WEEKLY_SCHEDULE' || record.source_type === 'INSPECTION_SCHEDULE') {
    const kind = record.source_type
    const navigation = { batchId: record.source_id, kind, search: record.contract_no || record.item_no } as const
    clearWeeklyFilters()
    pendingScheduleNavigation.value = navigation
    legacyWeeklyBatch.value = navigation.kind === 'WEEKLY_SCHEDULE'
    if (kind === 'WEEKLY_SCHEDULE') {
      weeklyCheckMode.value = 'ORDER_GAP'
      activeWeeklyBatch.value = null; selectedWeeklyBatchId.value = ''; selectedWeeklyFileName.value = ''; localWeeklyChecks.splice(0)
    } else {
      weeklyCheckMode.value = 'INSPECTION_REMINDER'
      activeInspectionBatch.value = null; selectedInspectionBatchId.value = ''; selectedInspectionFileName.value = ''; localInspectionChecks.splice(0)
    }
    const failure = await setActiveTab('weekly-check')
    if (failure && pendingScheduleNavigation.value?.batchId === navigation.batchId) pendingScheduleNavigation.value = null
    return
  }
  if (record.source_type !== 'ORDER' || exceptionOrderLookup.value) return
  const search = record.contract_no || record.item_no
  if (!search) { reportActionFailure('原订单缺少可查询的合同或货号，请按留存单据核对。'); return }
  const token = ++exceptionSourceSequence
  const current = () => token === exceptionSourceSequence && activeTab.value === 'exceptions'
  exceptionOrderLookup.value = record.id
  try {
    const orders = await cartonProcurementApi.listOrders(factory, { search, responsibilityScope: customerViewScope.value })
    if (!current()) return
    const order = orders.find(row => row.id === record.source_id && row.factory_id === factory)
    if (!order) throw new Error('原订单已移出台账或超出当前可查范围。')
    clearOrderFilters()
    globalSearch.value = order.order_no
    await setActiveTab('orders')
  } catch (cause) {
    if (current()) reportActionFailure(`无法定位原订单：${getApiErrorMessage(cause)}`)
  } finally { if (current()) exceptionOrderLookup.value = '' }
}

function exceptionButtonDisabled(displayId: string) {
  const exception = exceptionRecord(displayId)
  return !canManageExceptions.value || !exception || Boolean(exceptionBusyId.value) || (exception.category === 'STOCKTAKE_REVIEW'
    && (!canReviewStocktakeException() || (['RESOLVED', 'CLOSED'].includes(nextExceptionStatus(exception.status))
      && !(resolutionNotes[exception.id]?.trim() || exception.resolution_note.trim()))))
}

async function advanceException(displayId: string) {
  const exception = exceptionRecord(displayId)
  if (!exception || exceptionButtonDisabled(displayId)) return
  const nextStatus = nextExceptionStatus(exception.status)
  const note = resolutionNotes[exception.id]?.trim() || exception.resolution_note
  const factoryId = selectedFactoryId.value
  exceptionBusyId.value = exception.id
  try {
    const updated = await cartonProcurementApi.updateException(factoryId, exception, nextStatus, note)
    if (factoryId !== selectedFactoryId.value) return
    exceptionRecords.value = exceptionRecords.value.map((row) => row.id === updated.id ? updated : row)
    localExceptions.splice(0, localExceptions.length, ...exceptionRecords.value.map(mapException))
    actionMessage.value = `异常 ${updated.exception_no} 已更新为“${mapException(updated).status}”。`
  } catch (error) {
    if (factoryId !== selectedFactoryId.value) return
    reportActionFailure(`异常更新失败：${getApiErrorMessage(error)}`)
  } finally {
    exceptionBusyId.value = ''
  }
}

function refreshDemo() {
  if (activeTab.value === 'carton-marks') quickAssetRefresh.value++
  const dashboardContext = dashboardAuxReady.value ? supplierChangeContext.value : ''
  void loadBackendData(selectedFactoryId.value, { forceDashboard: true }).then(() => {
    if (!dashboardAuxReady.value || supplierChangeContext.value !== dashboardContext) return
    void loadSupplierReminders()
    void supplierChangeTasksRef.value?.refresh?.()
    void loadPromiseChanges()
  })
  if (activeTab.value === 'audit') void loadAuditPage()
}
const splitOrder = ref<CartonOrderResponse | null>(null)
const splitReceiptConfirmation = ref('')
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
    const action = ++dashboardActionGeneration, viewer = authStore.currentUser?.id
    const current = () => factory === selectedFactoryId.value && generation === backendLoadGeneration
      && activeTab.value === 'dashboard' && action === dashboardActionGeneration && viewer === authStore.currentUser?.id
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
function closeOrderSplit() { dashboardActionGeneration++; dashboardActionBusy.value = false; splitOrder.value = null }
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
watch(visibleWeeklyChecks, () => { schedulePage.value = 1 })
watch(visibleInspectionChecks, () => { inspectionPage.value = 1 })
watch(orderPage, () => { if (activeTab.value === 'orders') void loadBackendData(selectedFactoryId.value, { supersede: true, ordersOnly: true }) })
watch([selectedFactoryId, specialViewerKey, canCorrectReceipt], () => {
  supplierReversalGeneration++
  openingSupplierReversal.value = false
  receiptCorrectionTarget.value = null
}, { flush: 'sync' })
watch([selectedFactoryId, specialViewerKey], () => { pricingTarget.value = null }, { flush: 'sync' })
watch(receiptPage, () => { if (activeTab.value === 'receipts') void loadBackendData(selectedFactoryId.value, { supersede: true }) })
watch([activeTab, auditPage], () => { void loadAuditPage() }, { immediate: true })
watch([selectedFactoryId, () => authStore.currentUser?.id, () => authStore.authorizationVersion], () => {
  markSearch.value = ''; masterSearch.value = ''; returnSearch.value = ''; payablesSearch.value = ''; auditSearch.value = ''
  dateAdjustmentOrder.value = null
  auditSequence++; auditPageRows.value = []; auditLabels.value = {}; auditActors.value = []; auditTotal.value = 0; auditPage.value = 1
  inventoryBusinessKind.value = 'ALL'; inventoryPaperType.value = ''; inventoryUnit.value = ''
  receiptHistoryDateField.value = 'ACCEPTANCE'; receiptHistorySort.value = 'DESC'
  scheduleChangeFilter.value = 'ALL'; exceptionOwner.value = ''; exceptionSort.value = 'DEFAULT'
  void loadAuditPage()
})
watch(weeklyCheckMode, (mode, previous) => {
  if (activeTab.value !== 'weekly-check') return
  if (showScheduleSummary.value || mode === 'HISTORY') void loadBackendData(selectedFactoryId.value, { supersede: true })
  else if (previous === 'HISTORY' || mode === 'INSPECTION_REMINDER') {
    void loadBackendData(selectedFactoryId.value, { supersede: true, restoreSchedule: !openingHistoryResult })
  } else reloadScheduleSelection(!openingHistoryResult)
})
watch([selectedFactoryId, specialViewerKey], () => {
  previewScheduleSource.value = null
  historySequence++
  if (historySearchTimer) clearTimeout(historySearchTimer)
  historyItems.value = []; historyTotal.value = 0; historyPage.value = 1
  latestScheduleBatch.value = null; latestHistoryChecked = false; historyLoading.value = false; historyError.value = ''
  historyCustomer.value = '全部客户'
  importedCustomerOptions.value = []; historyCustomerOptionsError.value = ''
}, { flush: 'sync' })
watch([activeWeeklyBatch, selectedFactoryId, specialViewerKey, activeTab, weeklyCheckMode], async ([batch, factory, , tab, mode], _, onCleanup) => {
  const knownLatest = latestKnownForRestoredBatch
  latestKnownForRestoredBatch = ''
  latestCustomerWeeklyBatchId.value = ''
  if (tab !== 'weekly-check' || showScheduleSummary.value || mode !== 'ORDER_GAP' || !batch || batch.factory_id !== factory || batch.status === 'REJECTED'
    || !batch.parse_summary.rows?.some(row => row.schedule_change === 'NEW')) return
  if (knownLatest) {
    latestCustomerWeeklyBatchId.value = knownLatest
    return
  }
  let current = true
  onCleanup(() => { current = false })
  try {
    const page = await cartonProcurementApi.listImportsPage(factory, {
      types: ['WEEKLY_SCHEDULE'], status: 'ACTIVE', limit: 1,
      customer: batch.parse_summary.schedule_customer?.customer_code || '__UNBOUND__',
    })
    if (current) latestCustomerWeeklyBatchId.value = page.items[0]?.id ?? ''
  } catch {
    // Without a verified latest batch, no row is promoted to a current reminder.
  }
})
watch([historyType, historyStatus, historyDateFrom, historyDateTo, historyCustomer], () => {
  historyPage.value = 1
  if (activeTab.value === 'weekly-check' && weeklyCheckMode.value === 'HISTORY') void loadHistory()
})
watch(historySearch, () => {
  if (activeTab.value !== 'weekly-check' || weeklyCheckMode.value !== 'HISTORY') return
  historyPage.value = 1
  if (historySearchTimer) clearTimeout(historySearchTimer)
  historySearchTimer = setTimeout(() => { void loadHistory() }, 250)
})
onBeforeUnmount(() => { scheduleHistorySequence++; importDetailSequence++; historySequence++ })
watch(activeTab, (tab, previous) => {
  if (tab !== previous) {
    scheduleHistorySequence++; importDetailSequence++; if (tab !== 'audit') auditSequence++
    dashboardActionGeneration++; dashboardActionBusy.value = false
    if (tab !== 'weekly-check') pendingScheduleNavigation.value = null
    if (previous === 'dashboard') splitOrder.value = null
    if (usesDashboardWorkspace.value || ['dashboard', 'business-alerts'].includes(previous)) dashboardData.value = null
    void loadBackendData(selectedFactoryId.value, { supersede: true })
  }
})
watch([selectedCustomer, () => globalSearch.value.trim(), businessAlertStatusFilter, businessAlertKindFilter], ([customer, search], [previousCustomer, previousSearch]) => {
  if (!usesDashboardWorkspace.value) return
  if (activeTab.value === 'dashboard' && customer === previousCustomer && search === previousSearch) return
  if (dashboardRead?.key === dashboardReadKey(selectedFactoryId.value)) return
  if (dashboardFilterTimer) clearTimeout(dashboardFilterTimer)
  cancelDashboardRead()
  dashboardData.value = null
  delete pageReadErrors.value[activeTab.value === 'dashboard' ? '工作看板' : '业务提醒']
  backendLoading.value = true
  backendLoadGeneration++; dashboardActionGeneration++; dashboardActionBusy.value = false
  dashboardFilterTimer = setTimeout(() => {
    if (!usesDashboardWorkspace.value) return
    if (activeTab.value === 'business-alerts' && dashboardPage.value !== 1) dashboardPage.value = 1
    else void loadBackendData(selectedFactoryId.value, { dashboardOnly: true })
  }, 200)
})
watch(scheduleToday, () => { if (usesDashboardWorkspace.value) void loadBackendData(selectedFactoryId.value, { dashboardOnly: true }) })
watch(dashboardPage, () => { if (activeTab.value === 'business-alerts') void loadBackendData(selectedFactoryId.value, { dashboardOnly: true }) })
watch(specialViewerKey, () => {
  backendAuxGeneration++; customerReads.clear(); ledgerController?.abort()
  weeklyImportGeneration++; importingWeekly.value = false; weeklyImportScope.value = emptyScheduleImportScope(); weeklyImportCustomerCode.value = ''
  backendLoadGeneration++; scheduleHistorySequence++; importDetailSequence++; masterGeneration++
  apiConnected.value = false; customerRecords.value = []; orderRecords.value = []; selectedOrderNos.value = []
  localOrders.splice(0); localInventoryBalances.splice(0); localClosings.splice(0); localExceptions.splice(0)
  scheduleRuleRecords.value = []; scheduleRulesLoaded.value = false
  masterWorkspace.value = emptyMaster(); masterLoaded.value = false
  activeWeeklyBatch.value = null; activeInspectionBatch.value = null; weeklyImportHistory.value = []; inspectionImportHistory.value = []
  localWeeklyChecks.splice(0); localInspectionChecks.splice(0); selectedWeeklyBatchId.value = ''; selectedInspectionBatchId.value = ''
  receiptRecords.value = []; receiptDetailTarget.value = null
  dashboardData.value = null; dashboardActionGeneration++; dashboardActionBusy.value = false
  void loadBackendData(selectedFactoryId.value, { supersede: true })
})
onBeforeUnmount(() => {
  if (dashboardFilterTimer) clearTimeout(dashboardFilterTimer)
  cancelDashboardRead()
  backendLoadGeneration++; backendAuxGeneration++; dashboardActionGeneration++
})
watch([activeTab, selectedFactoryId], () => {
  ledgerController?.abort()
  if (orderSearchTimer) { clearTimeout(orderSearchTimer); orderSearchTimer = undefined }
}, { flush: 'sync' })
watch([selectedFactoryId, selectedWeeklyBatchId, activeTab, weeklyCheckMode, specialViewerKey, customerViewScope], () => {
  candidateScheduleRow.value = null
  inspectionReview.value = null; inspectionReviewTrigger = null
  scheduleMarkReview.value = null; scheduleMarkReason.value = ''; scheduleMarkGeneration++; scheduleMarkBusy.value = ''
}, { flush: 'sync' })
watch(() => {
  if (!huakangSchedule.value || !selectedScheduleRowIds.value.length || inspectionReview.value
    || backendLoading.value || scheduleMarkBusy.value || !apiConnected.value || scheduleEvidenceLoading.value || scheduleEvidenceError.value
    || importDetailLoading.value || importDetailError.value || pageReadErrors.value['排期关联订单与处理标记']) return
  return selectedScheduleRows.value.filter(canSelectScheduleRow).map(row => row.id)
}, eligible => {
  if (eligible && eligible.length !== selectedScheduleRowIds.value.length) selectedScheduleRowIds.value = eligible
}, { flush: 'post' })
watch([() => authStore.currentUser?.id, () => authStore.currentUser?.identity?.employment_epoch ?? 1, selectedFactoryId], () => {
  persistNewOrderDraft()
  orderFormContextGeneration++
  savingOrder.value = false
  supplierReceiptReturnSource.value = null
  scheduleConfirmation = null
  submitSupplierOrderNo.value = ''; bulkSubmitSupplierOrderNos.value = []; submittingSupplierOrder.value = false
  showOrderModal.value = false
  resetOrderForm()
  historyItemSearchGeneration++
}, { flush: 'sync' })
watch(canIssuePurchaseOrders, allowed => {
  if (!allowed && !specialEditor.value && showOrderModal.value) {
    persistNewOrderDraft()
    orderFormContextGeneration++
    savingOrder.value = false
    showOrderModal.value = false
    resetOrderForm()
  }
})
watch([showOrderModal, scheduleOrderSource, selectedFactoryId], () => { purchaseCheckGeneration.value = null }, { flush: 'sync' })
watch([orderForm, orderDraftCustomerQuery, copiedOrderNo, scheduleOrderSource, chosenMaster, selectedHistoryItemSource], () => {
  const context = currentOrderDraftContext.value
  if (showOrderModal.value && context && activeOrderDraftContext && orderDraftKey(context) === orderDraftKey(activeOrderDraftContext)) persistNewOrderDraft()
}, { deep: true, flush: 'sync' })
watch(showOrderModal, open => { if (!open) persistNewOrderDraft() }, { flush: 'sync' })
function preserveOrderDraftOnPageExit() { persistNewOrderDraft() }
window.addEventListener('pagehide', preserveOrderDraftOnPageExit)
window.addEventListener('beforeunload', preserveOrderDraftOnPageExit)
onBeforeUnmount(() => {
  persistNewOrderDraft()
  orderFormContextGeneration++
  orderDraftSessionActive = false
  window.removeEventListener('pagehide', preserveOrderDraftOnPageExit)
  window.removeEventListener('beforeunload', preserveOrderDraftOnPageExit)
})
watch([
  savingOrder, submittingSupplierOrder, importingWeekly, importingInspection, importingReceipt,
  savingReceipt, confirmingReceipt, exportingOrderNo, exportingSelectedOrders,
  issuingPurchaseOrder, downloadingPurchaseOrderIssueId, issuingSelectedPurchaseOrders,
  deletingReceiptImport, inventoryOperationBusy, reversalBusy, undoingImport, deletingOrders,
  closingBusyId, exceptionBusyId, pricingBusy, relocationBusy, replenishing, savingCustomer,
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
    [closingBusyId.value, '处理月结'], [exceptionBusyId.value, '处理异常'], [pricingBusy.value, '保存核价结果'],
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
    [inspectionReview.value, '排期变更核对'],
    [scheduleBatchOpen.value || schedulePickerOpen.value || scheduleBatchPicker.value || draftChoice.value, '同货号批量下单'],
    [showOrderModal.value, '纸箱订单编辑'], [showReceiptDialog.value, '收料登记'], [showCustomerModal.value, '客户资料编辑'],
    [showInventoryOperation.value, '库存出入库／调整'], [mobileIssuePhotoOpen.value, '领料单核对'], [showInventoryRelocation.value, '库存调仓'],
    [priceCorrectionOpen.value || pricingTarget.value, '收料核价'], [correctionOrderNo.value, '订单资料更正'],
    [mergeOrderNo.value, '订单合并'], [splitOrder.value, '订单拆单'], [dateAdjustmentOrder.value, '订单交期调整'],
    [rushDialogOrder.value, '催货'], [appendOrderNo.value, '追加订单'], [reduceOrderNo.value, '订单减量'],
    [replenishTarget.value, '补单'], [receiptCorrectionTarget.value, '收料更正'], [closingDecision.value, '月结确认'],
    [deleteOrderTarget.value || deleteOrderTargets.value.length, '删除订单确认'], [undoImportTarget.value, '撤销导入确认'],
    [unifiedBatchOpen.value, '订单批量处理'], [batchAppendOpen.value, '批量追加'], [demandImportOpen.value, '订单导入'],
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
    return cartonSelection(selectedFactoryId.value, selectedUnifiedEntries.value.map(entry => entry.order ? `${mainLedgerKind(entry.order)}:${entry.order.order_no}` : `${entry.kind}:${entry.special!.id}`), {})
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
</script>

<template>
  <main tabindex="-1" class="min-h-screen bg-slate-100 text-[13px] leading-relaxed text-slate-900" data-yl-help="carton-procurement.overview">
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

        <label class="relative order-last w-full lg:order-none lg:ml-1 lg:w-auto">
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

    <div class="mx-auto max-w-[1720px] space-y-3 px-4 pb-12 pt-3 sm:px-5">
      <template v-if="!mobileWorkspace">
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
        <button v-for="page in [{ id: 'orders' as const, label: '订单台账' }, ...(!specialOnlyAccess ? [{ id: 'weekly-check' as const, label: '排期核对与交期提醒' }] : []), ...(canReadAnyMarks ? [{ id: 'carton-marks' as const, label: '箱唛资料库' }] : [])]" :key="page.id" type="button" :aria-current="activeTab === page.id || page.id === 'weekly-check' && activeTab === 'business-alerts' ? 'page' : undefined" class="rounded-lg px-4 py-2 text-xs font-semibold" :class="activeTab === page.id || page.id === 'weekly-check' && activeTab === 'business-alerts' ? 'bg-teal-50 text-teal-800 ring-1 ring-teal-200' : 'text-slate-500 hover:bg-slate-50'" @click="setActiveTab(page.id)">{{ page.label }}</button>
      </nav>
      <nav v-if="activeTab === 'weekly-check'" aria-label="业务排期子页面" class="flex flex-wrap items-center gap-2 rounded-xl border border-slate-200 bg-white p-2 shadow-sm">
        <button v-for="page in [{ id: 'ORDER_GAP' as const, label: '下单防漏核对' }, { id: 'INSPECTION_REMINDER' as const, label: '下周查货提醒' }, { id: 'HISTORY' as const, label: '核对历史' }]" :key="page.id" type="button" :aria-current="weeklyCheckMode === page.id ? 'page' : undefined" :aria-pressed="weeklyCheckMode === page.id" class="rounded-lg px-4 py-2 text-xs font-semibold" :class="weeklyCheckMode === page.id ? 'bg-teal-700 text-white' : 'text-slate-500 hover:bg-slate-50'" @click="if (page.id === 'ORDER_GAP') showCurrentSchedule(); else weeklyCheckMode = page.id; setActiveTab('weekly-check')">{{ page.label }}</button>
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
      <section v-else-if="activeTab === 'dashboard'" class="space-y-4">
        <article v-if="pendingSplitOrders.length" class="rounded-xl border-2 border-amber-300 bg-amber-50 p-4">
          <h2 class="font-bold text-amber-900">拆单待仓库确认 · {{ dashboardActive ? dashboardData!.pending_split_count : pendingSplitOrders.length }} 张原订单</h2>
          <p class="mt-1 text-xs text-amber-800">核对尚未领用的库存及新合同去向后确认归属。待确认方案会阻止相关订单继续入库。</p>
          <div v-for="order in pendingSplitOrders" :key="order.id" class="mt-3 flex flex-wrap items-center justify-between gap-3 text-sm"><span>{{ order.customer_name }} · {{ order.contract_no }} · {{ order.item_no }}</span><button type="button" class="rounded-lg bg-amber-700 px-4 py-2 text-xs font-bold text-white" @click="openOrderSplit(order.order_no)">核对拆单</button></div>
          <button v-if="dashboardActive && dashboardData!.pending_split_count > 3" type="button" class="mt-2 text-xs font-bold text-amber-800" @click="setActiveTab('orders')">前往订单台账查看全部待确认拆单</button>
        </article>
        <section aria-label="工作待办提醒" class="overflow-hidden rounded-xl border-2 border-amber-300 bg-white shadow-[0_8px_24px_-16px_rgba(180,83,9,0.45)]">
          <div class="flex flex-wrap items-center justify-between gap-3 bg-gradient-to-r from-amber-100 via-amber-50 to-teal-50 px-4 py-3 sm:px-5">
            <div class="flex items-center gap-3">
              <span class="flex size-10 shrink-0 items-center justify-center rounded-xl bg-amber-600 text-white"><Bell class="size-5" aria-hidden="true" /></span>
              <div>
                <h2 class="text-base font-bold text-slate-950">今日待办 · 先看这里</h2>
                <p id="dashboard-customer-scope" class="text-[11px] text-slate-600">客户筛选适用于排期、订单、库存和异常。供应商待办按当前厂区汇总。</p>
              </div>
            </div>
            <div class="flex flex-wrap items-center gap-2 text-[11px] font-bold" aria-live="polite">
              <span class="rounded-full bg-red-600 px-3 py-1 text-white">业务排期 {{ dashboardActive ? businessAlertSummary.total : dashboardReadStatus }}</span>
              <span v-if="canReviewSupplierDeliveries" class="rounded-full bg-teal-700 px-3 py-1 text-white">供应商送货 {{ (!dashboardAuxReady || supplierReminderLoading) && !pendingSupplierReminders.length ? '读取中' : supplierReminderError && !pendingSupplierReminders.length ? '暂不可用' : supplierReminderTotal }}</span>
            </div>
          </div>
          <div class="grid gap-3 p-3 sm:p-4" :class="{ 'lg:grid-cols-2': canReadRegularCarton || canReviewSupplierDeliveries }">
            <div aria-label="业务排期提醒" class="min-w-0 rounded-xl border border-amber-200 bg-amber-50/50 p-3">
              <div class="flex items-center justify-between gap-2">
                <h3 class="font-bold text-amber-950">业务排期提醒</h3>
                <button type="button" class="text-[11px] font-bold text-amber-800 hover:underline" @click="openBusinessAlertDetails()">查看全部</button>
              </div>
              <div role="group" aria-label="业务提醒分类" class="mt-3 flex flex-wrap gap-2">
                <button v-for="category in businessAlertCategories" :key="category.kind" type="button" :aria-label="category.label" :disabled="backendLoading || !apiConnected" class="inline-flex items-center gap-1.5 whitespace-nowrap rounded-md bg-amber-100/80 px-2.5 py-1.5 text-[11px] text-amber-800 transition hover:bg-amber-200 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-amber-700 disabled:cursor-wait" @click="openBusinessAlertDetails(category.kind)">
                  <span>{{ category.label }}</span>
                  <strong class="text-[12px] tabular-nums">{{ dashboardActive ? businessAlertCategorySummary[category.key] : '—' }}</strong>
                </button>
              </div>
              <p v-if="!dashboardActive" role="status" class="mt-3 text-xs text-slate-500">业务排期提醒{{ dashboardReadStatus }}</p>
              <p v-else-if="!dashboardBusinessReminders.length" class="mt-3 text-xs text-slate-500">当前没有待处理的业务排期提醒。</p>
              <div v-else class="mt-2 divide-y divide-amber-100">
                <div v-for="alert in dashboardBusinessReminders.slice(0, 3)" :key="alert.id" class="flex flex-wrap items-center justify-between gap-2 py-2">
                  <div class="min-w-0 flex-1"><div class="truncate text-xs font-semibold text-slate-900">{{ businessAlertLabel(alert) }} · {{ alert.customerName }} · {{ alert.contractNo || '合同待识别' }}</div><div class="truncate text-[10px] text-slate-600">{{ alert.itemNo || '货号待识别' }} · {{ alert.reminder?.deadline ? `最迟下单 ${alert.reminder.deadline}` : alert.alertNo }}</div></div>
                  <button type="button" :disabled="businessAlertActionDisabled(alert)" class="rounded-lg border border-amber-300 bg-white px-2.5 py-1.5 text-[11px] font-bold text-amber-900 hover:bg-amber-100 disabled:opacity-40" @click="openBusinessAlertOrder(alert)">{{ businessAlertActionLabel(alert) }}</button>
                </div>
              </div>
              <p v-if="businessAlertSummary.total > 3" class="mt-2 text-[10px] text-amber-800">另有 {{ businessAlertSummary.total - 3 }} 条，点击“查看全部”查看明细。</p>
            </div>
            <div v-if="canReadRegularCarton || canReviewSupplierDeliveries" aria-label="供应商待办" class="min-w-0 rounded-xl border border-teal-200 bg-teal-50/50 p-3">
              <section v-if="canReadRegularCarton" aria-label="供应商变更通知" class="min-w-0">
                <div class="flex flex-wrap items-start justify-between gap-2">
                  <button type="button" aria-controls="dashboard-supplier-change-content" :aria-expanded="supplierChangeOpen" class="flex min-w-0 flex-1 flex-wrap items-center justify-between gap-2 text-left focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-700" @click="supplierChangeOpen = !supplierChangeOpen">
                    <span class="font-bold text-teal-950">供应商变更通知</span>
                    <span class="inline-flex items-center gap-2 text-[11px] font-semibold text-teal-800"><span aria-live="polite">{{ supplierChangeCountLabel }}</span><ChevronDown class="size-4 transition-transform motion-reduce:transition-none" :class="{ 'rotate-180': supplierChangeOpen }" aria-hidden="true" /></span>
                  </button>
                  <button type="button" aria-controls="dashboard-supplier-change-content" class="shrink-0 text-[11px] font-bold text-teal-800 hover:underline" @click="openSupplierNotices()">查看全部</button>
                </div>
                <div role="group" aria-label="变更通知分类" class="mt-3 flex flex-wrap gap-2">
                  <button v-for="chip in supplierNoticeChips" :key="chip.filter" type="button" aria-controls="dashboard-supplier-change-content" :aria-pressed="supplierChangeOpen && supplierNoticeFilter === chip.filter" class="inline-flex items-center gap-1.5 rounded-md border border-transparent px-2.5 py-1.5 text-[11px] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-700" :class="supplierChangeOpen && supplierNoticeFilter === chip.filter ? 'border-teal-800 bg-teal-700 text-white' : 'bg-teal-100/80 text-teal-800 hover:border-teal-500'" @click="openSupplierNotices(chip.filter)">
                    <span>{{ chip.label }}</span><strong class="text-[12px] tabular-nums">{{ supplierNoticeCount(chip.filter) }}</strong>
                  </button>
                </div>
                <p v-if="(supplierChangeState.error || promiseChangeError) && !supplierChangeOpen" role="alert" class="py-2 text-xs text-red-700">部分通知读取失败，请展开后刷新核对。</p>
                <div id="dashboard-supplier-change-content" v-show="supplierChangeOpen" class="mt-3 border-t border-teal-100 pt-3">
                  <div v-if="(!supplierNoticeFilter || supplierNoticeFilter === 'promise') && (supplierNoticeFilter === 'promise' || promiseNotices.length || promiseChangeError || promiseChangeLoading)" class="mb-3 space-y-2 rounded-lg border border-amber-200 bg-amber-50 p-2" aria-label="承诺与改期提醒">
                    <p class="text-[11px] font-bold text-amber-900">承诺与改期 · {{ supplierNoticeCount('promise') }}<template v-if="!promiseChangeError && promiseNoticeTotal !== null"> 项待确认收到<span v-if="promiseNoticeMore" class="ml-2 font-normal">已显示 {{ promiseNotices.length }} 项</span></template></p>
                    <p v-if="promiseChangeError" role="alert" class="text-[11px] text-red-700">读取失败：{{ promiseChangeError }}</p>
                    <p v-else-if="!promiseChangeLoading && !promiseNotices.length" class="text-[11px] text-slate-600">当前没有待确认收到的承诺提醒。</p>
                    <template v-if="!promiseChangeError">
                    <div v-for="notice in promiseNotices" :key="notice.key" class="flex flex-wrap items-center justify-between gap-2 rounded bg-white px-2 py-1.5 text-[11px]">
                      <span class="min-w-0 break-words [overflow-wrap:anywhere]"><b>{{ notice.text }}</b><span class="ml-2 text-slate-600">{{ notice.detail }}</span></span>
                      <span class="flex shrink-0 items-center gap-2"><button type="button" class="underline" @click="openPromiseOrder(notice.orderNo)">查看订单</button><button type="button" :disabled="promiseAcking === notice.key" class="rounded bg-amber-700 px-2 py-1 font-bold text-white disabled:opacity-40" @click="acknowledgePromise(notice)">确认收到</button></span>
                    </div>
                    <button v-if="promiseLate.some(row => row.source_kind !== 'REPLENISHMENT')" type="button" class="text-[10px] font-bold text-amber-800 underline" @click="openLatePromiseOrders">筛选普通订单承诺晚于计划</button>
                    <button v-if="promiseNoticeMore" type="button" :disabled="promiseChangeLoading || Boolean(promiseAcking)" class="ml-3 rounded border border-amber-300 bg-white px-2 py-1 text-[11px] font-semibold text-amber-900 disabled:opacity-40" @click="loadPromiseChanges(true)">{{ promiseChangeLoading ? '正在读取…' : '加载更多承诺与改期提醒' }}</button>
                    </template>
                    <button v-if="supplierNoticeFilter === 'promise' || promiseChangeError" type="button" :disabled="promiseChangeLoading || Boolean(promiseAcking)" class="ml-3 text-[11px] font-bold text-amber-800 underline disabled:opacity-40" @click="loadPromiseChanges()">重新读取提醒</button>
                  </div>
                  <CartonSupplierChangeTasks v-if="dashboardAuxReady" v-show="supplierNoticeFilter !== 'promise'" :key="supplierChangeContext" ref="supplierChangeTasksRef" v-model:show-closed="supplierChangeShowClosed" internal read-only embedded :factory-id="selectedFactoryId" :viewer-key="supplierChangeContext" :task-filter="supplierTaskFilter" @pending-state="supplierChangePendingHandler" />
                </div>
              </section>
              <div v-if="canReviewSupplierDeliveries" aria-label="供应商送货待核实" class="min-w-0" :class="{ 'mt-3 border-t border-teal-100 pt-3': canReadRegularCarton }">
                <div class="flex items-center justify-between gap-2">
                  <h3 class="font-bold text-teal-950">供应商送货待核实</h3>
                  <RouterLink :to="{ path: '/modules/pmc-warehouse/carton-procurement', query: { factory: selectedFactoryId, tab: 'receipts', receipt_page: 'supplier' } }" class="text-[11px] font-bold text-teal-800 hover:underline">查看全部</RouterLink>
                </div>
                <p v-if="supplierReminderError" role="alert" class="mt-3 text-xs text-red-700">送货提醒暂未更新：{{ supplierReminderError }} <button type="button" class="font-bold underline" @click="loadSupplierReminders">重试</button></p>
                <p v-if="(!dashboardAuxReady || supplierReminderLoading) && !pendingSupplierReminders.length" class="mt-3 text-xs text-slate-500">正在读取本厂区送货提醒…</p>
                <p v-else-if="!supplierReminderError && !pendingSupplierReminders.length" class="mt-3 text-xs text-slate-500">本厂区当前没有待核实的供应商送货单。</p>
                <div v-if="pendingSupplierReminders.length" class="mt-2 divide-y divide-teal-100">
                  <div v-for="shipment in pendingSupplierReminders.slice(0, 3)" :key="shipment.id" class="flex flex-wrap items-center justify-between gap-2 py-2">
                    <div class="min-w-0 flex-1"><div class="truncate text-xs font-semibold text-slate-900">送货单 {{ shipment.delivery_note_no }} · {{ shipment.requires_correction ? '待更正验收' : '待核实收料' }}</div><div class="truncate text-[10px] text-slate-600">送货日期 {{ shipment.delivery_date }}{{ shipment.requires_correction ? ' · 原收料已冲销，请重新核实' : ' · 请核对本厂区实际到货' }}</div></div>
                    <RouterLink :to="supplierReminderRoute(shipment)" class="rounded-lg bg-teal-700 px-2.5 py-1.5 text-[11px] font-bold text-white hover:bg-teal-800">{{ shipment.requires_correction ? '更正验收' : '核实收料' }}</RouterLink>
                  </div>
                </div>
                <p v-if="supplierReminderTotal > 3" class="mt-2 text-[10px] text-teal-800">另有 {{ supplierReminderTotal - 3 }} 张待核实送货单。</p>
              </div>
            </div>
          </div>
        </section>
        <div class="grid gap-3 sm:grid-cols-2 xl:grid-cols-4 xl:gap-4">
          <button type="button" aria-label="查看待跟进订单" class="rounded-xl border border-slate-200 bg-white p-4 text-left shadow-sm hover:border-teal-300 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-700" @click="openFollowUpOrders">
            <div class="flex items-center justify-between text-[11px] font-semibold text-slate-500">
              待跟进订单
              <ClipboardCheck class="size-4 text-teal-600" aria-hidden="true" />
            </div>
            <div class="mt-2 text-3xl font-bold tabular-nums text-slate-950">{{ dashboardActive ? pendingOrderCount : '—' }}</div>
            <p class="mt-1 text-[11px] text-slate-400">查看当前客户范围内仍需跟进的订单</p>
          </button>
          <button type="button" aria-label="查看本周核对与提醒" class="rounded-xl border border-slate-200 bg-white p-4 text-left shadow-sm hover:border-teal-300 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-700" @click="openDashboardSchedule">
            <div class="flex items-center justify-between text-[11px] font-semibold text-slate-500">
              本周核对与提醒
              <CalendarClock class="size-4 text-amber-600" aria-hidden="true" />
            </div>
            <div class="mt-2 text-3xl font-bold tabular-nums text-slate-950">{{ !canReadRegularCarton ? '无权查看' : dashboardActive ? weeklyAttentionCount : dashboardReadStatus }}</div>
            <p class="mt-1 text-[11px] text-slate-400">查看当前筛选范围内需处理的有效排期</p>
          </button>
          <button type="button" aria-label="查看当前库存结存" class="rounded-xl border border-slate-200 bg-white p-4 text-left shadow-sm hover:border-teal-300 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-700" @click="setActiveTab('inventory')">
            <div class="flex items-center justify-between text-[11px] font-semibold text-slate-500">
              当前库存结存
              <Boxes class="size-4 text-blue-600" aria-hidden="true" />
            </div>
            <div aria-label="看板库存数量合计" class="mt-2 break-words text-2xl font-bold tabular-nums text-slate-950">{{ dashboardActive ? inventoryBalanceSummary : '—' }}</div>
            <p class="mt-1 text-[11px] text-slate-400">后端在线时取自不可变库存流水</p>
          </button>
          <button type="button" aria-label="查看未关闭异常" class="rounded-xl border border-slate-200 bg-white p-4 text-left shadow-sm hover:border-teal-300 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-700" @click="setActiveTab('exceptions')">
            <div class="flex items-center justify-between text-[11px] font-semibold text-slate-500">
              未关闭异常
              <AlertTriangle class="size-4 text-red-600" aria-hidden="true" />
            </div>
            <div class="mt-2 text-3xl font-bold tabular-nums text-slate-950">{{ dashboardActive ? openExceptionCount : '—' }}</div>
            <p class="mt-1 text-[11px] text-slate-400">异常需责任人反馈并人工关闭</p>
          </button>
        </div>

      </section>

      <section v-else-if="activeTab === 'orders'" class="space-y-4">
        <div class="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white px-4 py-3 shadow-sm">
          <div class="flex min-w-0 flex-wrap items-center gap-3">
            <h2 class="font-bold text-slate-950">纸箱订单台账</h2>
            <label v-if="!specialOnlyAccess" class="flex min-w-0 flex-wrap items-center gap-2 text-xs font-semibold">客户范围<select v-model="customerViewScope" aria-label="查看客户范围" title="操作仍需客户授权；授权在基础资料设置" class="h-9 max-w-full rounded-lg border bg-white px-2"><option value="OWN">{{ responsibilities.unrestricted ? '本厂客户（统筹）' : '我负责的 + 未认领' }}</option><option value="ALL">全部客户（含其他人负责的）</option></select></label>
          </div>
          <div class="flex flex-wrap items-center gap-2">
            <input ref="historyOrderFileInput" type="file" accept=".xlsx,.xlsm,.xls" class="hidden" aria-label="选择历史订单文件" @change="handleHistoryOrderFile">
            <input ref="demandFileInput" type="file" accept=".xlsx" class="hidden" aria-label="选择样板杂单新建需求文件" @change="selectedDemandFile">
            <PopoverRoot v-model:open="orderImportMenuOpen">
              <PopoverTrigger as-child><button type="button" class="inline-flex h-9 items-center gap-2 rounded-lg border border-slate-200 bg-white px-3 text-xs font-semibold disabled:opacity-40" :disabled="!apiConnected" aria-label="订单导入入口" @click="orderImportTrigger = $event.currentTarget as HTMLButtonElement"><Upload class="size-4" />导入 / 模板<ChevronDown class="size-3" /></button></PopoverTrigger>
              <PopoverPortal><PopoverContent @close-auto-focus="event => { if (orderImportKind) event.preventDefault() }" align="end" :side-offset="6" :collision-padding="8" class="z-[75] w-60 max-w-[calc(100vw-2rem)] rounded-xl border border-slate-200 bg-white p-2 shadow-xl">
                <button v-if="canIssuePurchaseOrders" type="button" :disabled="!apiConnected" class="w-full rounded-lg px-3 py-2.5 text-left text-xs font-semibold hover:bg-teal-50 disabled:opacity-40" @click="openOrderImport('REGULAR')">{{ pendingRegularImport ? '核对正单导入结果' : '导入正单' }}<span class="mt-1 block text-[11px] font-normal text-slate-500">新下正单 / 支持自有 Excel</span></button>
                <button type="button" :disabled="!apiConnected || !canCreateSpecial" class="w-full rounded-lg px-3 py-2.5 text-left text-xs font-semibold hover:bg-teal-50 disabled:opacity-40" @click="openOrderImport('DEMAND')">{{ pendingDemandImport ? '核对需求导入结果' : '导入样板／杂单需求' }}<span class="mt-1 block text-[11px] font-normal text-slate-500">支持自有 Excel / 下载参考模板</span></button>
                <button v-if="!specialOnlyAccess" type="button" :disabled="!apiConnected || importingHistoryOrders" class="w-full rounded-lg px-3 py-2.5 text-left text-xs font-semibold hover:bg-teal-50 disabled:opacity-40" @click="openOrderImport('HISTORY')">导入历史订单<span class="mt-1 block text-[11px] font-normal text-slate-500">下载历史订单模板 / 选择文件</span></button>
              </PopoverContent></PopoverPortal>
            </PopoverRoot>
            <PopoverRoot v-model:open="newOrderEntryOpen">
              <PopoverTrigger :disabled="!apiConnected || (!canIssuePurchaseOrders && !canCreateSpecial)" class="inline-flex h-9 items-center gap-2 rounded-lg bg-teal-700 px-3.5 text-xs font-bold text-white disabled:opacity-40" aria-label="新建订单"><Plus class="size-4" />新建订单<ChevronDown class="size-3" /></PopoverTrigger>
              <PopoverPortal><PopoverContent @close-auto-focus="event => { if (showOrderModal || specialDialogOpen) event.preventDefault() }" align="end" :side-offset="6" :collision-padding="8" aria-label="选择新建订单类型" class="z-[75] w-44 max-w-[calc(100vw-2rem)] rounded-xl border border-slate-200 bg-white p-2 shadow-xl">
                <button v-if="canIssuePurchaseOrders" type="button" :disabled="!apiConnected" aria-label="新建正单" class="w-full rounded-lg px-3 py-2.5 text-left text-xs font-semibold hover:bg-teal-50" @click="startNewOrder('PURCHASE')">正单</button>
                <button type="button" :disabled="!apiConnected || !canCreateSpecial" aria-label="新建样板单" class="w-full rounded-lg px-3 py-2.5 text-left text-xs font-semibold hover:bg-teal-50 disabled:opacity-40" @click="startNewOrder('SAMPLE')">样板</button>
                <button type="button" :disabled="!apiConnected || !canCreateSpecial" aria-label="新建杂单" class="w-full rounded-lg px-3 py-2.5 text-left text-xs font-semibold hover:bg-teal-50 disabled:opacity-40" @click="startNewOrder('WORKSHOP_MISC')">杂单</button>
              </PopoverContent></PopoverPortal>
            </PopoverRoot>
          </div>
        </div>

        <div aria-label="订单台账与筛选" class="rounded-xl border border-slate-200 bg-white shadow-sm">
        <div aria-label="订单交期提醒汇总" class="flex items-center overflow-x-auto whitespace-nowrap [&>button]:shrink-0 gap-2 rounded-t-xl border-b border-slate-200 bg-white px-4 py-3 text-xs">
          <span class="mr-1 font-semibold text-slate-600">计划交期</span>
          <button v-for="item in ([{ value: 'ALL', label: '全部交期' }, { value: 'OVERDUE', label: '逾期', count: orderDueSummary.overdue }, { value: 'TODAY', label: '今日', count: orderDueSummary.today }, { value: 'DUE_SOON', label: '未来 3 天', count: orderDueSummary.dueSoon }, { value: 'UPCOMING', label: '后续交期', count: orderDueSummary.upcoming }] as const)" :key="item.value" type="button" :aria-label="`按交期查看：${item.label}`" :aria-pressed="orderDueFilter === item.value" :disabled="backendLoading" class="inline-flex min-h-9 items-center gap-1.5 rounded-lg border px-3 font-semibold disabled:opacity-50" :class="orderDueFilter === item.value ? 'border-teal-700 bg-teal-700 text-white' : item.value === 'OVERDUE' && orderDueSummary.overdue > 0 ? 'border-red-200 bg-red-50 text-red-700' : 'border-slate-200 bg-white text-slate-600 hover:border-teal-300'" @click="orderDueFilter = item.value">{{ item.label }}<span v-if="'count' in item" class="tabular-nums">{{ ' ' + (backendLoading || pageReadErrors['订单台账'] ? '—' : item.count ?? '—') }}</span></button>
          <span class="text-[11px] text-slate-500">按当前筛选统计</span>
        </div>

        <CartonFilterBar label="订单筛选与批量操作" class="carton-order-filters" :active-more="secondaryOrderFilters">
          <label class="space-y-1"><span class="block text-[10px] font-bold text-slate-500">类型</span><select v-model="unifiedKind" aria-label="订单类型筛选" class="h-9 rounded-lg border bg-white px-3 text-xs"><option value="ALL">全部类型</option><option v-if="!specialOnlyAccess" value="PURCHASE">正单</option><option value="SAMPLE">样板</option><option value="WORKSHOP_MISC">杂单</option></select></label>
          <label v-if="!specialOnlyAccess" class="space-y-1"><span class="block text-[10px] font-bold text-slate-500">客户</span><select v-model="selectedCustomer" aria-label="客户筛选" class="h-9 rounded-lg border border-slate-200 bg-white px-3 text-[11px] font-semibold outline-none focus:border-teal-500"><option v-for="customer in customerFilterOptions" :key="customer" :value="customer">{{ customer }}</option></select></label>
          <label class="space-y-1"><span class="block text-[10px] font-bold text-slate-500">订单状态</span><select v-model="orderStatusFilter" aria-label="订单状态筛选" class="h-9 rounded-lg border border-slate-200 bg-white px-3 text-[11px] font-semibold outline-none focus:border-teal-500"><option v-for="option in orderStatusOptions" :key="option.id" :value="option.id">{{ option.label }}</option></select></label>
          <template #more>
            <label class="flex items-center gap-2 text-xs text-slate-600"><input v-model="scheduleDifferenceOnly" type="checkbox" aria-label="仅看与排期有差异" class="size-4 accent-teal-700">仅看与排期有差异</label>
            <label class="space-y-1"><span class="block text-[10px] font-bold text-slate-500">供应商接单</span><select v-model="collaborationFilter" aria-label="供应商接单状态筛选" class="h-9 rounded-lg border bg-white px-3 text-[11px]"><option v-for="option in collaborationOptions" :key="option.id" :value="option.id">{{ option.label }}</option></select></label>
            <div class="carton-filter-field space-y-1"><span class="block text-[10px] font-bold text-slate-500">下单日期</span><DateRangeFilter v-model="orderDateRange" label="订单下单日期筛选" /></div>
            <label class="space-y-1"><span class="block text-[10px] font-bold text-slate-500">排序</span><select v-model="orderSort" aria-label="订单排序" class="h-9 rounded-lg border border-slate-200 bg-white px-3 text-[11px] font-semibold outline-none focus:border-teal-500"><option value="DUE_ASC">交期由近到远</option><option value="DUE_DESC">交期由远到近</option><option value="ORDER_DESC">下单日期最新</option></select></label>
          </template>
          <template #actions>
            <button type="button" aria-label="清空筛选" @click="clearOrderFilters">清空筛选</button>
          </template>
          <template #footer>
<p v-if="secondaryOrderFilters.length" aria-label="已设置的更多筛选" class="mt-2 text-xs leading-5 text-teal-800">{{ secondaryOrderFilters.join(' · ') }}</p>
<p v-if="canDeleteOrders && orderStatusFilter === 'CANCELLED'" aria-label="已取消订单删除说明" class="mt-2 text-[11px] text-slate-600">已发布订单须完成供应商停止通知回执后才可删除，业务历史保留。</p>
          </template>
        </CartonFilterBar>

        <div aria-label="订单批量操作栏" class="min-h-[3.25rem] border-b border-slate-200 bg-white px-4 py-2">
          <div v-if="unifiedSelectionCount" role="group" aria-label="所选订单批量操作" class="flex flex-wrap items-center gap-3 xl:flex-nowrap">
            <CartonSelectionSummary class="min-w-0 flex-1" :rows="selectedUnifiedSummary" :visible-ids="visibleUnifiedIds" unit="张" @clear="clearUnifiedSelection" @remove="removeUnifiedSelection" />
            <div class="ml-auto flex flex-wrap items-center justify-end gap-2">
              <button type="button" :disabled="!apiConnected || !selectedSubmittableOrderCount || submittingSupplierOrder" class="carton-workspace-button carton-button-primary" @click="openBulkSubmitSupplierOrders"><ShieldCheck class="size-3.5" />{{ submittingSupplierOrder ? '正在发送…' : `发给供应商（${selectedSubmittableOrderCount}）` }}</button>
              <button type="button" :disabled="!apiConnected || !selectedOrderNos.length || selectedSpecialOrderIds.length > 0 || issuingSelectedPurchaseOrders || !canIssuePurchaseOrders" title="适用于正单；样板和杂单在确认锁定后直接进入供应商协同" class="carton-workspace-button carton-button-primary" @click="issueSelectedPurchaseOrders"><Send class="size-3.5" />{{ issuingSelectedPurchaseOrders ? '生成中…' : `生成供应商采购单（${selectedOrderNos.length}）` }}</button>
              <button type="button" :disabled="!apiConnected || !selectedOrderNos.length || selectedSpecialOrderIds.length > 0 || exportingSelectedOrders" :title="!apiConnected ? '后端未连接，当前订单不能导出' : selectedSpecialOrderIds.length ? '累计对账表适用于正单，请单独选择正单' : '累计对账表不代表向供应商新增下单'" class="carton-workspace-button" @click="exportSelectedPurchaseOrders"><Download class="size-3.5" />{{ exportingSelectedOrders ? '合并生成中…' : '导出累计对账表' }}</button>
              <button type="button" :disabled="!canBatchAppend" title="最多 100 张，逐纸品填写追加数量；所选订单须均可追加" class="carton-workspace-button" @click="batchAppendOpen = true"><Plus class="size-3.5" />{{ pendingAppend ? '核对追加结果' : `批量追加（${unifiedSelectionCount}）` }}</button>
              <button type="button" :disabled="!apiConnected || !selectedOrdersCanCancel || cancellingOrder" title="取消所选符合条件且无执行记录的订单" class="carton-workspace-button" @click="openBulkCancelOrders"><X class="size-3.5" />批量取消</button>
              <button v-if="canDeleteOrders" type="button" :disabled="!selectedOrdersCanDelete || deletingOrders" title="主管或仓管可删除客户授权范围内的草稿或已完成取消回执的订单。已发布订单须先取消并由供应商确认收到停止通知。最多 100 张，全部校验通过后一次删除" class="carton-workspace-button" @click="openBulkDeleteOrders"><Trash2 class="size-3.5" />批量删除订单</button>
            </div>
          </div>
          <button v-else-if="pendingAppend" type="button" :disabled="!canBatchAppend" class="carton-workspace-button" @click="batchAppendOpen = true">核对追加结果</button>
          <p v-else class="flex min-h-9 items-center text-xs text-slate-500">勾选订单后可批量操作</p>
          <p
            v-if="selectedOrderNos.length && (!apiConnected || combinedPurchaseOrderMessage)"
            role="status"
            aria-live="polite"
            class="mt-2 rounded-lg border px-3 py-1.5 text-[11px] font-semibold"
            :class="!apiConnected || combinedPurchaseOrderTone === 'error'
              ? 'border-red-200 bg-red-50 text-red-700'
              : combinedPurchaseOrderTone === 'success'
                ? 'border-emerald-200 bg-emerald-50 text-emerald-700'
                : 'border-blue-200 bg-blue-50 text-blue-700'"
          >
            {{ !apiConnected ? '后端未连接，当前订单不能导出；请刷新页面或重新登录后再试。' : combinedPurchaseOrderMessage }}
          </p>
        </div>

        <div aria-label="订单批量选择" class="border-b border-slate-100 bg-slate-50 px-4 py-2.5">
            <div class="flex min-h-10 items-center justify-between gap-3 xl:hidden">
              <label class="inline-flex min-h-10 cursor-pointer items-center gap-2.5 rounded-lg pr-2 text-[12px] font-bold text-slate-700 transition hover:bg-teal-50 hover:text-teal-700">
                <input
                  type="checkbox"
                  aria-label="全选当前订单结果"
                  class="size-5 shrink-0 cursor-pointer accent-teal-600 disabled:cursor-not-allowed disabled:opacity-40"
                  :checked="allVisibleOrdersSelected"
                  :disabled="!displayedUnifiedEntries.length"
                  @change="toggleVisibleOrders(($event.target as HTMLInputElement).checked)"
                >
                全选当前结果
              </label>
              <span class="rounded-lg bg-slate-100 px-3 py-2 text-[11px] font-bold text-slate-600">已选 {{ unifiedSelectionCount }} 张</span>
            </div>
            <div class="order-ledger-grid hidden min-h-9 items-center gap-x-3 text-[11px] font-bold tracking-wide text-slate-700 xl:grid">
              <label class="grid cursor-pointer grid-cols-[1.25rem_minmax(0,1fr)] items-center gap-x-1.5 rounded-lg py-1 transition hover:bg-teal-50 hover:text-teal-700">
                <input
                  type="checkbox"
                  aria-label="全选当前订单结果"
                  class="size-5 shrink-0 cursor-pointer accent-teal-600 disabled:cursor-not-allowed disabled:opacity-40"
                  :checked="allVisibleOrdersSelected"
                  :disabled="!displayedUnifiedEntries.length"
                  @change="toggleVisibleOrders(($event.target as HTMLInputElement).checked)"
                >
                <span class="text-left">下单日期</span>
              </label>
              <span class="text-left">客户</span>
              <span class="text-left">合同 / 单号</span>
              <span class="text-left">货号</span>
              <span class="text-left">纸品明细</span>
              <span class="truncate text-left" title="交期（客户 / 计划）">交期（客/计）</span>
              <span class="text-left">到货进度</span>
              <span class="text-left">订单状态</span>
              <span class="text-left">交期提醒</span>
              <span class="relative flex items-center justify-start"><span>操作</span><span class="absolute right-0 shrink-0 rounded-lg bg-slate-100 px-2.5 py-1.5 text-[10px] text-slate-600">已选 {{ unifiedSelectionCount }} 张</span></span>
            </div>
          </div>
          <template v-for="entry in displayedUnifiedEntries" :key="entry.order ? 'REGULAR:' + entry.order.id : 'SPECIAL:' + entry.special!.id">
          <CartonOrderLedgerRow v-for="display in ledgerDisplayRows(entry)" :key="display.key" :data-order-no="display.child ? undefined : entry.order?.id" :data-special-request="entry.special?.id" :data-split-child="display.child?.key" :data-source-order="display.child ? entry.order!.id : undefined" :row="display.child ? splitChildRow(entry, display.child) : ledgerRow(entry)" :child="!!display.child" :selectable="!display.child" :selected="!display.child && (entry.order ? selectedOrderNos.includes(entry.order.id) : selectedSpecialOrderIds.includes(entry.special!.id))" @select="value => !display.child && toggleLedgerSelection(entry, value)">
            <template #status><template v-for="row in entry.order ? [entry.order] : []" :key="row.id"><button v-if="heldMaterialCorrection(row.id)" type="button" class="mt-1 block max-w-full truncate text-left text-[10px] font-semibold text-amber-800" :title="heldMaterialCorrection(row.id)?.status === 'RETURNED' ? '资料更正退回核实' : '资料更正待供应商确认'" @click="correctionOrderNo = row.id">{{ heldMaterialCorrection(row.id)?.status === 'RETURNED' ? '资料更正退回核实' : '资料更正待供应商确认' }}</button>
                <div v-if="showSupplierAcceptanceInLedger(row.id)" class="mt-1 flex max-w-full items-center gap-1" :aria-label="`${row.id} 供应商接单状态`" :title="supplierAcceptanceDescription(row.id)"><span class="inline-block max-w-full truncate whitespace-nowrap rounded-full px-2 py-0.5 text-[10px] font-bold leading-4 ring-1 ring-inset" :class="supplierAcceptanceTone(row.id)">{{ supplierAcceptanceShortLabel(row.id) }}</span><span v-if="supplierAcceptance(row.id)?.status === 'PARTIAL'" class="shrink-0 text-[10px] tabular-nums text-sky-700">{{ supplierAcceptance(row.id)?.accepted_line_count }}/{{ supplierAcceptance(row.id)?.total_line_count }}</span></div></template></template>
            <template #reminders><template v-for="row in entry.order ? [entry.order] : []" :key="row.id"><p v-if="row.rush" class="mt-1 inline-flex max-w-full items-center rounded bg-red-50 px-1.5 py-0.5 text-[10px] font-bold leading-4 text-red-700 ring-1 ring-inset ring-red-200" :aria-label="`急单 ${row.id}`" :title="`急单 · ${row.rushReason || '优先处理'} · ${row.rushAcknowledged ? '供应商已收到' : '待供应商确认'}`"><span class="truncate whitespace-nowrap">急单 · {{ row.rushAcknowledged ? '已确认' : '待确认' }}</span><span class="sr-only"> · {{ row.rushReason || '优先处理' }} · {{ row.rushAcknowledged ? '供应商已收到' : '待供应商确认' }}</span></p><p v-for="difference in supplierAcceptance(row.id)?.delivery_differences || []" :key="difference.order_line_id" class="mt-1 truncate whitespace-nowrap text-[10px] font-semibold leading-4" :class="difference.difference_days > 0 ? 'text-red-600' : 'text-amber-700'" :title="`${difference.packaging_type}承诺 ${difference.promised_date}，比计划${difference.difference_days > 0 ? '晚' : '早'} ${Math.abs(difference.difference_days)} 天`">{{ difference.packaging_type }}承诺 {{ difference.promised_date.slice(5) }}（{{ difference.difference_days > 0 ? '晚' : '早' }}{{ Math.abs(difference.difference_days) }}天）<span class="sr-only">{{ difference.packaging_type }}承诺 {{ difference.promised_date }}，比计划{{ difference.difference_days > 0 ? '晚' : '早' }} {{ Math.abs(difference.difference_days) }} 天</span></p></template></template>
            <template #actions><CartonSpecialOrderActions v-if="entry.special" :request="entry.special" @action="openSpecialDetails(entry.special)" @preview="previewSpecialDetails(entry.special)" @close-preview="closeSpecialDetailsPreview(entry.special.id)" /><template v-for="row in entry.order ? [entry.order] : []" :key="row.id">                <div class="grid w-full grid-cols-[7.25rem_3.25rem_2.5rem] items-center justify-start gap-1 overflow-visible">
                  <button v-if="display.child" type="button" :disabled="!apiConnected" class="inline-flex h-8 w-full items-center justify-center whitespace-nowrap rounded-md border border-teal-300 px-2 text-[10px] font-bold text-teal-700" @click="openOrderSplit(row.id)">转为独立订单</button>
                  <button v-else-if="canEditConfirmedOrder(row.id)" type="button" :disabled="!apiConnected || submittingSupplierOrder" class="inline-flex h-8 w-full items-center justify-center gap-1 whitespace-nowrap rounded-md bg-teal-700 px-2 text-[10px] font-bold text-white transition hover:bg-teal-800 disabled:opacity-40" :aria-label="`发送订单 ${row.id} 给供应商`" @click="openSubmitSupplierOrder(row.id)"><ShieldCheck class="size-3.5" />发给供应商</button>
                  <button v-else-if="canReceiveOrder(row.id)" type="button" :disabled="!apiConnected" class="inline-flex h-8 w-full items-center justify-center gap-1 whitespace-nowrap rounded-md bg-teal-700 px-2 text-[10px] font-bold text-white transition hover:bg-teal-800 disabled:cursor-not-allowed disabled:bg-slate-300" :aria-label="`登记 ${row.id} 收料`" @click="openManualReceipt(row.id)"><Truck class="size-3.5" />登记收料</button>
                  <button v-else-if="!specialOnlyAccess" type="button" :disabled="!apiConnected" class="inline-flex h-8 w-full items-center justify-center gap-1 whitespace-nowrap rounded-md bg-teal-700 px-2 text-[10px] font-bold text-white transition hover:bg-teal-800 disabled:cursor-not-allowed disabled:bg-slate-300" :aria-label="`管理 ${row.id} 采购单`" @click="openPurchaseOrderDialog(row.id)"><Download class="size-3.5" />采购单</button>

                  <CartonOrderOperations v-if="canEditDraft(row.id) || canReceiveOrder(row.id) || canAppendOrder(row.id) || canReduceSubmittedOrder(row.id) || canReplenishOrder(row.id) || canIssuePurchaseOrders || splitEntryVisible(row.id) || materialCorrectionEntry(row.id)" :order-no="row.id" :open="openOrderMoreMenu === display.key" :disabled="!apiConnected" class="col-start-2 row-start-1" @update:open="openOrderMoreMenu = $event ? display.key : openOrderMoreMenu === display.key ? '' : openOrderMoreMenu" :actions="[
{ key: 'purchase-order', visible: !display.child && (canEditConfirmedOrder(row.id) || canReceiveOrder(row.id)) && canIssuePurchaseOrders, disabled: !apiConnected, aria: `管理 ${row.id} 采购单`, run: () => { openOrderMoreMenu = ''; openPurchaseOrderDialog(row.id) } },
{ key: 'correction', visible: !canEditDraft(row.id) && materialCorrectionEntry(row.id), disabled: !apiConnected, run: () => { openOrderMoreMenu = ''; correctionOrderNo = row.id } },
{ key: 'edit', visible: canEditDraft(row.id), disabled: !apiConnected, aria: `修改 ${row.id} 订单`, run: () => { openOrderMoreMenu = ''; openEditOrderModal(row.id) } },
{ key: 'merge', visible: isRegularOrder(row.id) && canEditConfirmedOrder(row.id), disabled: !apiConnected, aria: `合单 ${row.id}`, run: () => { openOrderMoreMenu = ''; mergeOrderNo = row.id } },
{ key: 'copy', visible: canIssuePurchaseOrders, disabled: !apiConnected || savingOrder, aria: `复制 ${row.id} 订单信息`, run: () => { copyOrderInformation(row.id) } },
{ key: 'split', visible: splitEntryVisible(row.id), disabled: !apiConnected, aria: `拆单 ${row.id}`, run: () => { openOrderSplit(row.id) } },
{ key: 'rush', visible: canManageRush(row.id), disabled: !apiConnected, hint: row.rush ? '取消催货标记' : '催货，让供应商优先处理这一单', aria: `${row.rush ? '取消' : '标记'} ${row.id} 催货`, run: () => { openOrderMoreMenu = ''; openRushDialog(row.id) } },
{ key: 'date', visible: canAdjustOrderDates(row.id), disabled: !apiConnected, aria: `调整 ${row.id} 交期`, run: () => { openDateAdjustment(row.id) } },
{ key: 'replenish', visible: canReplenishOrder(row.id), disabled: !apiConnected || replenishing, aria: `补单 ${row.id}`, run: () => { openOrderMoreMenu = ''; openReplenishOrder(row.id) } },
{ key: 'quantity', aria: `加减 ${row.id} 数量`, visible: canAppendOrder(row.id) || canReduceSubmittedOrder(row.id), run: () => { openOrderMoreMenu = ''; switchQuantityTab(row.id, canAppendOrder(row.id) ? 'append' : 'reduce') } },
{ key: 'undo-replenish', visible: canIssuePurchaseOrders && canWriteCartonInventory && responsibleForOrder(row.id) && !!orderRecords.find(item => item.order_no === row.id)?.undoable_replenishments?.length, run: () => openUndoReplenishment(row.id) },
{ key: 'return-stock', visible: canReturnOrder(row.id), disabled: !apiConnected, aria: `订单退货 ${row.id}`, run: () => { openOrderMoreMenu = ''; openOrderStockReturn(row.id) } },
{ key: 'cancel', visible: !showDeleteOrder(row.id) && canCancelUnreceivedOrder(row.id), disabled: !apiConnected || cancellingOrder, aria: `取消 ${row.id}`, run: () => { openOrderMoreMenu = ''; openCancelOrder(row.id) } },
{ key: 'delete', visible: showDeleteOrder(row.id), disabled: !apiConnected || !canDeleteOrder(row.id) || deletingOrders, hint: orderDeleteHint(row.id), aria: `删除订单 ${row.id}`, run: () => { openDeleteOrder(row.id) } }
]" />
                  <button type="button" title="悬停预览完整明细，单击后保持显示" class="col-start-3 row-start-1 inline-flex h-8 w-full items-center justify-center whitespace-nowrap rounded-md border border-slate-200 bg-white text-[10px] font-bold text-slate-600 transition hover:border-teal-300 hover:bg-teal-50 hover:text-teal-700" :aria-label="`查看 ${row.id} 完整订单明细`" @mouseenter="previewOrderDetails(row.id)" @mouseleave="closeOrderDetailsPreview(row.id)" @focus="previewOrderDetails(row.id)" @blur="closeOrderDetailsPreview(row.id)" @click="openOrderDetails(row.id)">明细</button>
                </div></template></template>
          </CartonOrderLedgerRow>
          </template>
          <div v-if="displayedUnifiedEntries.length === 0" class="px-4 py-12 text-center text-slate-400" role="status">{{ orderReadPending ? '正在读取订单台账…' : pageReadErrors['订单台账'] ? '订单读取失败，请重试' : '没有符合当前筛选条件的订单' }}</div>
          <nav v-if="!orderReadPending && !pageReadErrors['订单台账']" aria-label="订单分页" class="flex items-center justify-end gap-3 border-t border-slate-200 px-4 py-3 text-xs">
            <span>共 {{ orderTotal }} 张 · 第 {{ orderPage }} / {{ orderPageCount }} 页 · 每页 {{ orderPageSize }} 张<span v-if="displayedUnifiedEntries.some(entry => ledgerSplitChildren(entry).length)"> · 拆分子单随原单展示，不重复计采购数</span></span>
            <button type="button" :disabled="backendLoading || orderPage <= 1" class="rounded border px-3 py-1 disabled:opacity-40" @click="orderPage--">上一页</button>
            <button type="button" :disabled="backendLoading || orderPage >= orderPageCount" class="rounded border px-3 py-1 disabled:opacity-40" @click="orderPage++">下一页</button>
          </nav>
        </div>

      </section>

      <section v-else-if="activeTab === 'carton-marks'" class="space-y-4">
        <CartonQuickAssetLibrary carton-filters :read-only="!apiConnected" v-model:search="markSearch" :factory-id="selectedFactoryId" audience="warehouse" :refresh-key="quickAssetRefresh" @changed="quickAssetRefresh++; scheduleMarks.refresh()" />
        <div v-if="canReadMarks" class="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-teal-200 bg-teal-50 p-4"><p class="text-xs leading-5 text-teal-900">资料状态由业务、仓库和供应商协作维护，可关联多个订单；排期显示资料情况，供订购时参考。</p></div>

      </section>

      <section v-else-if="activeTab === 'business-alerts'" class="space-y-4">
        <div class="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white px-4 py-3">
          <h2 class="text-[14px] font-bold text-slate-950">业务排期提醒明细</h2>
          <button type="button" class="rounded-lg border border-slate-200 px-3 py-2 text-xs font-semibold text-slate-600 hover:border-teal-300 hover:text-teal-700" @click="setActiveTab('dashboard')">返回工作看板</button>
        </div>
        <article id="business-order-alerts" aria-label="业务排期提醒明细" data-testid="business-order-collaboration-panel" class="scroll-mt-32 overflow-hidden rounded-xl border border-teal-200 bg-white shadow-sm">
          <CartonFilterBar label="业务排期提醒筛选">
            <label class="space-y-1"><span class="block text-[9px] font-bold text-slate-500">处理状态</span><select v-model="businessAlertStatusFilter" aria-label="业务提醒处理状态" class="h-8 rounded-lg border border-slate-200 bg-white px-2.5 text-[10px] font-semibold"><option value="ACTIONABLE">待处理 / 处理中</option><option value="ALL">全部状态</option></select></label>
            <label class="space-y-1"><span class="block text-[9px] font-bold text-slate-500">提醒类型</span><select v-model="businessAlertKindFilter" aria-label="业务提醒类型" class="h-8 rounded-lg border border-slate-200 bg-white px-2.5 text-[10px] font-semibold"><option value="ALL">全部类型</option><option value="ACTIONABLE">当前待处理</option><option value="TIMING">下单时限待处理</option><option value="REDUCTION">需减单 / 退单变化</option><option value="MISSING_ORDER">未下单</option><option value="NEW_ORDER">新加单</option><option value="QUANTITY_INCREASE">需追加</option><option value="QUANTITY_DECREASE">需减单</option><option value="SCHEDULE_CANCELLED">业务退单</option><option value="CANCELLED_AFTER_ORDER">已下单后退单</option></select></label>
            <template #actions><button type="button" @click="selectedCustomer = '全部客户'; globalSearch = ''; businessAlertStatusFilter = 'ACTIONABLE'; businessAlertKindFilter = 'ALL'">清空筛选</button></template>
            <template #footer><span class="ml-auto text-[10px] text-slate-500">{{ dashboardActive ? `共 ${dashboardAlertTotal} 条 · 按最新有效业务排期核对` : `业务提醒${dashboardReadStatus}` }}</span></template>
          </CartonFilterBar>

          <div v-if="visibleBusinessOrderAlerts.length" class="divide-y divide-slate-100">
            <div v-for="alert in visibleBusinessOrderAlerts.slice(0, 8)" :key="alert.id" class="grid gap-3 px-4 py-3 lg:grid-cols-[minmax(0,1.2fr)_minmax(240px,0.8fr)_auto] lg:items-center">
              <div class="min-w-0">
                <div class="flex flex-wrap items-center gap-2">
                  <span class="rounded-full px-2 py-0.5 text-[9px] font-bold ring-1 ring-inset" :class="businessAlertClass(alert)">{{ businessAlertLabel(alert) }}</span>
                  <span class="font-mono text-[9px] text-slate-400">{{ alert.alertNo }}</span>
                  <span class="rounded-full bg-slate-100 px-2 py-0.5 text-[9px] font-bold text-slate-600">{{ businessAlertStatusLabel(alert.status) }}</span>
                </div>
                <div class="mt-1.5 truncate text-[12px] font-bold text-slate-950">{{ alert.customerName }} · {{ alert.contractNo || '合同待识别' }} · {{ alert.itemNo || '货号待识别' }}</div>
                <div class="mt-1 truncate text-[10px] text-slate-500">{{ alert.productName || '产品名称待补充' }}<template v-if="alert.orderNo"> · 纸箱订单 {{ alert.orderNo }}（{{ orderStatusLabel(alert.orderStatus) }}）</template></div>
              </div>
              <div class="min-w-0">
                <div class="text-[11px] font-semibold text-slate-700">
                  <template v-if="alert.reminder?.state === 'CHANGE_REVIEW'">原下单依据待复核 · 当前排期 {{ formatNumber(alert.scheduleQuantity) }}</template>
                  <template v-else-if="alert.kind === 'MISSING_ORDER' || alert.kind === 'NEW_ORDER'">排期数量 {{ formatNumber(alert.scheduleQuantity) }}</template>
                  <template v-else-if="alert.kind === 'CANCELLED_AFTER_ORDER' || alert.kind === 'SCHEDULE_CANCELLED'">来源排期已转入退单区，等待核实</template>
                  <template v-else>订单 {{ formatNumber(alert.orderQuantity) }} → 排期 {{ formatNumber(alert.scheduleQuantity) }} <span :class="alert.differenceQuantity > 0 ? 'text-amber-700' : 'text-violet-700'">（{{ alert.differenceQuantity > 0 ? '+' : '' }}{{ formatNumber(alert.differenceQuantity) }}）</span></template>
                </div>
                <div class="mt-1 truncate text-[9px] text-slate-400">{{ alert.sourceOperatorName }} · {{ alert.sourceFilename }} · {{ alert.sourceCreatedAt.replace('T', ' ').slice(0, 16) }}</div>
                <div class="mt-1 truncate text-[9px] text-slate-500" :title="alert.suggestion">{{ alert.suggestion }}</div>
              </div>
              <div class="flex flex-wrap justify-start gap-2 lg:justify-end">
                <button type="button" :disabled="businessAlertActionDisabled(alert)" :aria-label="`${businessAlertActionLabel(alert)} ${alert.alertNo}`" class="h-8 rounded-lg bg-teal-700 px-3 text-[10px] font-bold text-white hover:bg-teal-800 disabled:cursor-not-allowed disabled:bg-slate-300" @click="openBusinessAlertOrder(alert)">{{ businessAlertActionLabel(alert) }}</button>
                <button v-if="canMarkBusinessAlert(alert)" type="button" :disabled="Boolean(scheduleMarkBusy)" :aria-label="`标记提醒已下单 ${alert.alertNo}`" class="h-8 rounded-lg border border-teal-200 bg-white px-3 text-[10px] font-bold text-teal-700 disabled:opacity-50" @click="markBusinessAlertOrdered(alert)">标记已下单</button>
                <button v-else-if="!['SCHEDULE_CANCELLED', 'CANCELLED_AFTER_ORDER'].includes(alert.kind)" type="button" :aria-label="`查看提醒 ${alert.alertNo}`" class="h-8 rounded-lg border border-slate-200 bg-white px-3 text-[10px] font-bold text-slate-600 hover:border-teal-200 hover:text-teal-700" @click="openBusinessAlertException(alert)">查看提醒</button>
              </div>
            </div>
            <div v-if="dashboardPageCount > 1" class="flex items-center justify-between border-t border-slate-100 px-4 py-3 text-xs">
              <button type="button" :disabled="dashboardPage <= 1 || backendLoading" class="rounded border px-3 py-1 disabled:opacity-40" @click="dashboardPage--">上一页提醒</button>
              <span>第 {{ dashboardPage }} / {{ dashboardPageCount }} 页 · 共 {{ dashboardAlertTotal }} 条</span>
              <button type="button" :disabled="dashboardPage >= dashboardPageCount || backendLoading" class="rounded border px-3 py-1 disabled:opacity-40" @click="dashboardPage++">下一页提醒</button>
            </div>
          </div>
          <div v-else-if="dashboardActive" class="px-4 py-10 text-center text-[11px] text-slate-400">当前没有符合条件的下单时限或订单更新提醒；可导入最新客户排期进行核对。</div>
        </article>
      </section>

      <section v-else-if="activeTab === 'weekly-check'" class="space-y-4">
        <CartonScheduleSummary v-if="showScheduleSummary" :key="specialViewerKey" :factory-id="selectedFactoryId"
          :revision="summaryRevision" :initial-customer="summaryInitialCustomer" :initial-search="globalSearch" :search-submit="summarySearchSubmit" :can-work="canWorkSummary" :can-mark="canMarkSummary"
          :action-busy="summaryActions.busy.value || scheduleBatchBusy || !!scheduleSendBusy || submittingSupplierOrder"
          :mark-viewer="scheduleMarkViewer" :can-send="canSendSummary"
          @preview-marks="previewScheduleMarks" @send="openSummarySend" @page-change="invalidateScheduleSend"
          :draft-label="canIssuePurchaseOrders && (savedScheduleDraft || scheduleNeedsVerification) ? (scheduleNeedsVerification ? '核对原提交结果' : '继续上次草稿') : undefined"
          @resume="resumeScheduleBatch($event)" @source="openScheduleSource" @order="summaryActions.order"
          @batch="summaryActions.batch" @bulk-mark="summaryActions.bulkMark" @clear-search="globalSearch = ''" @mark="summaryActions.mark" @review="summaryActions.review" @linked="summaryActions.linked" />
        <template v-if="weeklyCheckMode !== 'HISTORY'">
        <component :is="weeklyCheckMode === 'ORDER_GAP' ? 'details' : 'div'" :key="weeklyCheckMode" :class="weeklyCheckMode === 'ORDER_GAP' ? 'rounded-xl border border-slate-200 bg-white p-4' : ''" data-testid="warehouse-schedule-import">
          <summary v-if="weeklyCheckMode === 'ORDER_GAP'" class="cursor-pointer text-sm font-semibold text-teal-700">仓库补充导入排期<span class="ml-2 text-xs font-normal text-slate-500">通常由业务上传，需要补导时展开</span></summary>
        <div class="grid gap-4 xl:grid-cols-[1fr_360px]" :class="{ 'mt-4': weeklyCheckMode === 'ORDER_GAP' }">
          <article v-if="weeklyCheckMode === 'ORDER_GAP'" class="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
            <div class="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 class="font-bold text-slate-950">业务 ITEM 排期与下单核对</h2>
                <p class="mt-1 text-[11px] text-slate-500">先选择基础资料中的客户，再导入业务排期；文档客名保留为原始信息，待下单、已送货和退单按所选客户核对。系统只核对文件中出现的行，文件缺少某行不据此判漏单或退单。</p>
              </div>
              <input ref="weeklyFileInput" type="file" accept=".xlsx,.xls" class="hidden" aria-label="选择每周排期文件" @change="handleWeeklyFile">
              <div class="flex flex-wrap items-end gap-2">
                <label class="space-y-1 text-[11px] font-semibold text-slate-600">
                  <span class="block">排期归属客户 <span class="text-red-600">*</span></span>
                  <select v-model="weeklyImportCustomerCode" aria-label="业务排期导入客户" :disabled="importingWeekly || !apiConnected || !canUndoScheduleImport" class="h-9 min-w-40 rounded-lg border border-slate-200 bg-white px-3 text-xs disabled:bg-slate-50">
                    <option value="">请选择基础客户</option>
                    <option v-for="customer in weeklyImportCustomers" :key="customer.customer_code" :value="customer.customer_code">{{ customer.customer_name }}</option>
                  </select>
                </label>
                <button
                  type="button"
                  :disabled="importingWeekly || !weeklyImportCustomer || !apiConnected || !canUndoScheduleImport || scheduleScopeErrors(weeklyImportScope).length > 0"
                  class="inline-flex h-9 items-center gap-2 rounded-lg border border-teal-200 bg-white px-3 text-[12px] font-bold text-teal-700 transition hover:bg-teal-50 disabled:cursor-not-allowed disabled:border-slate-200 disabled:text-slate-400"
                  @click="triggerWeeklyImport"
                >
                  <FileSpreadsheet class="size-4" />{{ importingWeekly ? '正在核对…' : '导入业务排期' }}
                </button>
              </div>
            </div>
            <CartonScheduleImportScope v-model="weeklyImportScope" :disabled="importingWeekly || !apiConnected || !canUndoScheduleImport" />
            <p v-if="selectedWeeklyFileName" class="mt-2 text-[10px] text-slate-500">当前文件：<span class="font-semibold text-slate-700">{{ selectedWeeklyFileName }}</span></p>
          </article>
          <article v-else class="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
            <div class="flex flex-wrap items-end justify-between gap-3">
              <div>
                <h2 class="font-bold text-slate-950">下周查货合同交期提醒</h2>
                <p class="mt-1 text-[11px] text-slate-500">以验货期第一天倒推最迟交货日；已完成收料的订单不会催交。</p>
              </div>
              <div class="flex flex-wrap items-end gap-2">
                <label class="space-y-1">
                  <span class="block text-[10px] font-bold text-slate-500">提前交货天数</span>
                  <input v-model.number="inspectionAdvanceDays" aria-label="提前交货天数" type="number" min="0" max="30" class="h-9 w-24 rounded-lg border border-slate-200 bg-white px-3 text-right font-semibold outline-none focus:border-blue-500">
                </label>
                <input ref="inspectionFileInput" type="file" accept=".xlsx,.xls" class="hidden" aria-label="选择下周查货合同文件" @change="handleInspectionFile">
                <button
                  type="button"
                  :disabled="importingInspection"
                  class="inline-flex h-9 items-center gap-2 rounded-lg bg-blue-700 px-3 text-[12px] font-bold text-white transition hover:bg-blue-800 disabled:cursor-not-allowed disabled:opacity-60"
                  @click="triggerInspectionImport"
                >
                  <Upload class="size-4" />{{ importingInspection ? '正在计算提醒…' : '导入下周查货合同' }}
                </button>
              </div>
            </div>
            <p v-if="selectedInspectionFileName" class="mt-2 text-[10px] text-slate-500">当前文件：<span class="font-semibold text-slate-700">{{ selectedInspectionFileName }}</span> · 提前 {{ inspectionAdvanceDays }} 天</p>
          </article>
          <article class="rounded-xl border border-amber-200 bg-amber-50 p-4 text-amber-900 shadow-sm">
            <div class="flex gap-2 font-bold"><ShieldCheck class="size-4 shrink-0" />{{ weeklyCheckMode === 'ORDER_GAP' ? '防误建规则' : '提醒计算规则' }}</div>
            <div v-if="weeklyCheckMode === 'ORDER_GAP'" class="mt-2 space-y-1.5 text-[11px] leading-5">
              <p>读取全部 <strong>ITEM 表</strong>及其分区，按所选基础客户、合同号、货号和<strong>SO#/Reference</strong>跟踪变化，SO 空白时用 P/O#: 保持排期身份。下单的客户 PO 只取原表 P/O#:，不以 SO 代替。相同身份的多行提示人工确认，可分别操作；人工已下单后数量、装箱或日期变化须重新复核。</p>
              <p>唯一匹配后，将模板“数量”与正式订单的<strong>产品订单数量</strong>直接比较，不按装箱数换算。</p>
              <p>已在外部下单的可多选标记；未下单的点击<strong>按此下单</strong>，带入资料、补齐纸品并确认保存。文件缺少某行不代表退单；明确转入退单区才提醒核实，原采购单仍需人工决定。</p>
            </div>
            <p v-else class="mt-2 text-[11px] leading-5">最迟交货日＝验货开始日－提前天数；只生成纸箱部提醒，<strong>不会修改订单或库存</strong>。</p>
          </article>
        </div>
        <CartonBusinessImportSummary v-if="weeklyCheckMode === 'ORDER_GAP'" class="mt-4" :batch="activeWeeklyBatch || undefined" :ordered-marks="scheduleMarkRecords" />
        </component>
        <article v-if="weeklyCheckMode === 'ORDER_GAP' && legacyWeeklyBatch" class="min-w-0 overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
          <header class="flex items-center justify-between gap-3 px-4 py-3">
            <h2 class="font-bold text-slate-950">按客户查看排期变化</h2>
            <button type="button" class="carton-workspace-button" aria-controls="carton-schedule-rules" :aria-expanded="scheduleRulesOpen" @click="scheduleRulesOpen = !scheduleRulesOpen">规则说明</button>
          </header>
          <div v-show="scheduleRulesOpen" id="carton-schedule-rules" class="mx-4 mb-3 space-y-1 rounded-lg bg-slate-50 px-3 py-2 text-xs leading-relaxed text-slate-600">
            <p>下单时已确认的差异归入历史。下单后业务改量、改期或退单会重新提醒，仓库核对最新排期后归回历史。三组互斥，合计为全部排期。</p><p>未下单取验货期和客户走货期中最早的有效日期倒推。验货待定时使用有效走货期，两项均无有效日期时才提示核实日期。</p>
            <p>首次导入作为基准；以后按同一客户的上次有效排期识别新加单、退单和已送货。未出现在新文件里的订单不自动判退单。</p>
            <p>人工“已下单”标记跨批次保留；退单仍需人工核实采购单</p>
            <p aria-label="排期箱唛提示">{{ historyMarks?.policy === 'ASSET_V1' ? '按有效订单或排期关联显示有资料、待确认及已确认；资料状态不限制下单。' : '箱唛按合同号关联，仅提示分类为“已确认可用”的资料；没有已确认箱唛也可下单。' }}</p>
          </div>
          <div class="grid grid-cols-2 gap-2 px-4 pb-4 sm:grid-cols-4" role="group" aria-label="排期工作视图">
            <button v-for="view in scheduleWorkViewOptions" :key="view.id" type="button" :aria-label="view.label" :aria-pressed="scheduleWorkView === view.id" class="flex min-w-0 items-center justify-between gap-2 whitespace-nowrap rounded-xl border px-4 py-3 text-left text-xs font-semibold" :class="scheduleWorkView === view.id ? 'border-teal-500 bg-teal-50 text-teal-900 ring-1 ring-teal-100' : 'border-slate-200 bg-white text-slate-600 hover:border-teal-300'" @click="scheduleWorkView = view.id">
              <span>{{ view.label }}</span><strong class="text-lg font-bold tabular-nums">{{ scheduleWorkCounts[view.id] }}</strong>
            </button>
          </div>
          <CartonFilterBar label="排期筛选" :active-more="[scheduleOrderTypeFilter !== 'ALL', scheduleSectionFilter !== 'ALL', scheduleDateField !== 'CUSTOMER_DUE', scheduleDateFrom, scheduleDateTo, scheduleSort !== 'WORK_PRIORITY']">
            <CartonScheduleCustomerFilter :model-value="scheduleCustomer" :options="scheduleCustomerOptions" @update:model-value="selectScheduleCustomer" />
            <label>下单状态<select v-model="scheduleOrderFilter" aria-label="排期下单状态筛选"><option value="ALL">全部状态</option><option value="UNPLACED">未下单</option><option value="CREATED">已建单待确认</option><option value="ORDERED">已下单</option><option value="COMPLETED">已完单</option><option value="REVIEW">待核对</option></select></label>
            <label>排期变化<select v-model="scheduleChangeFilter" aria-label="排期变化筛选"><option value="ALL">全部变化</option><option value="NEW">新加单</option><option value="MODIFIED">需求有变</option><option value="QUANTITY_INCREASE">需追加（排期大于订单）</option><option value="QUANTITY_DECREASE">需减单（排期小于订单）</option><option value="CANCELLED">退单提醒</option><option value="REOPENED">恢复下单</option><option value="REVIEW">待人工核对</option><option value="UNCHANGED">基准 / 无变化</option></select></label>
            <template #more>
              <label>订单类型<select v-model="scheduleOrderTypeFilter" aria-label="排期订单类型筛选"><option v-for="type in scheduleOrderTypeOptions" :key="type.id" :value="type.id">{{ type.label }}</option></select></label>
              <label>排期分区<select v-model="scheduleSectionFilter" aria-label="排期分区筛选"><option value="ALL">全部</option><option value="PENDING">待下单</option><option value="SHIPPED">已送货</option><option value="CANCELLED">退单</option></select></label>
              <label>按哪个日期筛选及排序<select v-model="scheduleDateField" aria-label="排期日期字段"><option value="CUSTOMER_DUE">客户交期</option><option value="INSPECTION">验货日期</option></select></label>
              <label>开始日期<input v-model="scheduleDateFrom" aria-label="排期开始日期" type="date"></label>
              <label>结束日期<input v-model="scheduleDateTo" aria-label="排期结束日期" type="date" :min="scheduleDateFrom || undefined"></label>
              <label>排序<select v-model="scheduleSort" aria-label="排期日期排序"><option value="WORK_PRIORITY">处理优先顺序</option><option value="SOURCE">原表顺序</option><option value="DATE_ASC">日期由近到远</option><option value="DATE_DESC">日期由远到近</option></select></label>
            </template>
            <template #actions>
              <button type="button" @click="clearWeeklyFilters">清空筛选</button>
            </template>
            <template #footer>
              <p class="mt-2 text-[11px] text-slate-500">
                筛选结果 {{ visibleWeeklyChecks.length }} / {{ localWeeklyChecks.length }} 条
                <span v-if="scheduleDateFrom || scheduleDateTo || scheduleSort.startsWith('DATE_')"> · 日期按{{ scheduleDateField === 'INSPECTION' ? '验货日期' : '客户交期' }}</span>
              </p>
            </template>
          </CartonFilterBar>
          <p v-if="scheduleDateRangeInvalid" role="alert" class="mx-4 mt-2 text-xs text-red-700">结束日期不能早于开始日期。</p>
          <p v-else-if="scheduleDateFrom || scheduleDateTo" class="mx-4 mt-2 text-[11px] text-slate-500">日期范围包含起止当天；日期未填或原文待确认的记录不计入该范围。</p>
          <p v-if="activeWeeklyBatch && !activeWeeklyBatch.parse_summary.schedule_customer" class="mx-4 mt-3 rounded-lg bg-amber-50 px-3 py-2 text-[11px] text-amber-800">此旧批次尚未绑定基础客户。请在上方选择客户并重新导入；旧标记保留在原批次，新批次的已下单状态需重新确认。</p>
          <p v-else-if="activeWeeklyBatch" class="mx-4 mt-3 text-[11px] text-slate-500">当前批次客户：{{ activeWeeklyBatch.parse_summary.schedule_customer?.customer_name }} · 排期版本 {{ activeWeeklyBatch.parse_summary.schedule_coverage?.as_of_date || '未声明' }} · 导入时间 {{ activeWeeklyBatch.created_at.replace('T', ' ').slice(0, 16) }}</p>
          <p v-if="activeWeeklyBatch && scheduleCustomer === '全部客户'" class="mx-4 mt-1 text-[11px] text-slate-500">当前查看单份历史批次。查看其他客户，请在上方选择具体客户或前往核对历史。</p>
          <p v-if="historyMarks?.error" role="alert" class="mx-4 my-2 text-xs text-red-700">箱唛状态读取失败：{{ historyMarks?.error }}；不影响下单，可刷新重试。</p>
          <div v-if="huakangSchedule && canIssuePurchaseOrders && (savedScheduleDraft || scheduleNeedsVerification)" class="px-4 py-2">
            <button type="button" :disabled="scheduleBatchBusy" class="carton-workspace-button" @click="resumeScheduleBatch($event)">{{ scheduleNeedsVerification ? '核对原提交结果' : '继续上次草稿' }}</button>
          </div>
          <div v-if="!huakangSchedule || selectedScheduleRows.length" class="flex flex-wrap items-center gap-3 border-b border-slate-100 px-4 py-3" aria-label="排期多选下单标记">
            <div class="flex flex-wrap items-center gap-3 text-xs" aria-label="排期所选范围">
              <span>已选 <strong>{{ selectedScheduleRows.length }}</strong> 条<template v-if="hiddenScheduleSelectionCount">（{{ hiddenScheduleSelectionCount }} 条不在主表当前页）</template></span>
              <button type="button" :disabled="!selectedScheduleRows.length || !!scheduleMarkBusy" class="text-slate-500 disabled:opacity-40" @click="selectedScheduleRowIds = []">清空排期选择</button>
              <button v-if="remainingGroupRows.length && batchSelectionRows.length < SCHEDULE_BATCH_LIMIT && !scheduleNeedsVerification" type="button" class="font-semibold text-teal-800 underline" @click="includeRemainingRows">一键带上同货号其余 {{ remainingGroupRows.length }} 条{{ remainingGroupRows.length + batchSelectionRows.length > SCHEDULE_BATCH_LIMIT ? `（本批带至 ${SCHEDULE_BATCH_LIMIT} 条）` : '' }}</button>
              <button v-if="canIssuePurchaseOrders && invalidScheduleBatchSelection && !scheduleNeedsVerification" type="button" :disabled="scheduleBatchStartDisabled" class="font-semibold text-teal-800 underline disabled:opacity-40" @click="showScheduleGroups">按货号重新选择</button>
            </div>
            <div class="ml-auto flex flex-wrap justify-end gap-2" aria-label="排期批量操作">
              <button v-if="selectedReviewRows.length" type="button" aria-label="批量确认排期已核对" :disabled="selectedReviewRows.length > SCHEDULE_BATCH_LIMIT || scheduleBatchBusy || !!inspectionReview"
                class="h-9 rounded-lg bg-teal-700 px-3 text-xs font-semibold text-white disabled:opacity-40" @click="openInspectionReviews(selectedReviewRows, $event)">确认已核对（{{ selectedReviewRows.length }}）</button>
              <button v-if="canUndoScheduleImport && (!huakangSchedule || selectedMarkRows.length)" type="button" aria-label="批量标记排期已下单" :disabled="!selectedMarkRows.length || (!huakangSchedule && selectedMarkRows.length !== selectedScheduleRows.length) || selectedMarkRows.length > SCHEDULE_BATCH_LIMIT || !!scheduleMarkBusy" class="h-9 rounded-lg border border-input px-3 text-xs disabled:opacity-40" @click="markScheduleRows(selectedMarkRows)">{{ huakangSchedule ? '标记已下单' : '多选标记已下单' }}（{{ selectedMarkRows.length }}）</button>
              <button v-if="!huakangSchedule && canIssuePurchaseOrders && savedScheduleDraft && !scheduleNeedsVerification" type="button" :disabled="scheduleBatchBusy" class="h-9 rounded-lg border border-input px-3 text-xs font-semibold text-teal-800 disabled:opacity-40" @click="resumeScheduleBatch($event)">继续上次草稿</button>
              <button v-if="canIssuePurchaseOrders && (!huakangSchedule || selectedBatchGroup && !scheduleNeedsVerification)" ref="scheduleBatchButton" type="button" aria-label="批量创建排期订单" :disabled="scheduleBatchDisabled" class="h-9 rounded-lg bg-teal-700 px-3 text-xs font-semibold text-white disabled:cursor-not-allowed disabled:bg-slate-200 disabled:text-slate-600" @click="openScheduleBatch($event)">{{ scheduleNeedsVerification ? '核对原提交结果' : `同货号批量下单（${selectedBatchRows.length}）` }}</button>
            </div>
            <p v-if="!huakangSchedule && selectedMarkRows.length < selectedScheduleRows.length && canUndoScheduleImport" class="basis-full text-xs text-amber-800">所选排期含不可标记的来源，请核对后再标记。</p>
              <p v-if="(huakangSchedule ? Math.max(selectedMarkRows.length, selectedReviewRows.length, selectedBatchRows.length) : selectedScheduleRows.length) > SCHEDULE_BATCH_LIMIT" role="alert" class="basis-full text-xs text-amber-800">每批最多 {{ SCHEDULE_BATCH_LIMIT }} 条，请分批办理。</p>
            <p v-if="batchSelectionHint && canIssuePurchaseOrders" role="status" class="basis-full text-xs text-amber-800">{{ batchSelectionHint }}</p>
          </div>
          <div class="overflow-x-auto carton-table-wrap">
            <table aria-label="业务排期明细" class="weekly-schedule-table min-w-[1200px] w-full table-fixed text-left text-[12px] carton-table-fit"
              :class="{ 'huakang-a-weekly-schedule': selectedFactoryId === 'huakang-a' }">
              <colgroup>
                <col class="schedule-select-col w-[2.8%]"><col class="schedule-customer-col w-[10%]"><col class="w-[9.5%]"><col class="w-[7.5%]">
                <col class="w-[6.5%]"><col class="w-[4.5%]"><col class="w-[4.2%]"><col class="w-[8.5%]">
                <col class="w-[10.5rem]"><col class="schedule-order-col w-[8%]"><col class="schedule-manual-col w-[6%]"><col class="schedule-actions-col">
              </colgroup>
              <thead class="bg-slate-50 text-[10px] font-bold text-slate-500">
                <tr>
                  <th class="w-10 px-3 py-3"><input type="checkbox" aria-label="全选本页可办理排期" :checked="allVisibleScheduleRowsSelected" :disabled="!selectableVisibleScheduleRows.length || Boolean(scheduleMarkBusy)" class="size-4 accent-teal-700" @change="toggleVisibleScheduleSelection"></th>
                  <th class="px-4 py-3">客户 / 产品</th>
                  <th class="px-4 py-3">合同</th>
                  <th class="px-4 py-3">货号 / 订单类型</th>
                  <th class="px-4 py-3"><span class="block">排期区</span><span class="block">变化</span></th>
                  <th class="px-4 py-3 text-right">数量</th>
                  <th class="px-4 py-3">装箱</th>
                  <th class="px-4 py-3"><span class="block">验货期</span><span class="block">客户走货期</span></th>
                  <th class="px-4 py-3">核对结果</th>
                  <th class="px-4 py-3"><span class="block">关联订单</span><span class="block">下单状态</span></th>
                  <th class="px-4 py-3">人工已下单</th>
                  <th class="px-4 py-3 text-right">下单 / 提示</th>
                </tr>
              </thead>
              <tbody class="divide-y divide-slate-100">
                <tr v-for="row in pagedWeeklyChecks" :key="row.id" class="hover:bg-slate-50/80"
                  :class="{ 'schedule-selected': huakangSchedule && selectedScheduleRowIds.includes(row.id), 'cursor-pointer': huakangSchedule && canSelectScheduleRow(row) }"
                  @click="toggleScheduleRowClick(row, $event)">
                  <td data-label="选择" class="px-3 py-3"><input type="checkbox" :aria-label="`选择排期 ${row.reference} ${row.itemNo}`" :checked="selectedScheduleRowIds.includes(row.id)" :disabled="Boolean(scheduleMarkBusy) || (!selectedScheduleRowIds.includes(row.id) && !canSelectScheduleRow(row))" class="size-4 accent-teal-700 disabled:opacity-30" @change="toggleScheduleSelection(row)"></td>
                  <td data-label="客户 / 产品" class="px-4 py-3"><div class="font-semibold">{{ row.customer }}</div><div v-if="row.businessCustomer && row.businessCustomer !== row.customer" class="text-[10px] text-slate-500">业务客名：{{ row.businessCustomer }}</div><div class="mt-0.5 text-[10px] text-slate-500">{{ row.productName }}</div></td>
                  <td data-label="合同" class="px-4 py-3"><div class="break-words font-semibold">{{ row.reference || '合同待确认' }}</div>
                    <div v-if="row.splitSource" class="mt-2 rounded-md border border-sky-200 bg-sky-50 p-2 text-[11px] text-sky-800"><strong class="block">排期拆单 · 来源</strong><span class="break-words">{{ row.splitSource }}</span><span class="mt-1 block">→ 本合同</span></div>
                    <div v-for="hint in schedulePurchaseSplitHints(row)" :key="hint" class="mt-2 rounded-md border border-sky-200 bg-sky-50 p-2 text-[11px] text-sky-800"><strong class="block">采购拆单</strong>{{ hint }}</div><details v-if="row.poNumbers || row.sourceReference || row.sourceItemNo || row.sourceLocation || scheduleAssessment(row).suggestion" class="mt-1 text-[10px] text-slate-500"><summary class="cursor-pointer">原表信息</summary><div v-if="row.poNumbers">P/O#: {{ row.poNumbers }}</div><div v-if="row.sourceReference">SO: {{ row.sourceReference }}</div><div v-if="row.sourceItemNo" class="break-words">原表产品编号：{{ row.sourceItemNo }}</div><div v-if="row.sourceLocation" class="mt-0.5 text-slate-400">{{ row.sourceLocation }}</div><div v-if="scheduleAssessment(row).suggestion" class="mt-0.5 leading-4 text-slate-600">{{ scheduleAssessment(row).suggestion }}</div></details>
                    <CartonScheduleMarkHint :hint="scheduleMarks.hint(selectedWeeklyBatchId, row.sourceSheet, row.sourceRow)"
                      :contract="row.reference" :item="row.itemNo" :allowed="canReadAnyMarks" @open="previewScheduleMarks" />

                  </td>
                  <td data-label="货号 / 订单类型" class="px-4 py-3"><div class="font-mono font-semibold">{{ row.itemNo }}</div><span v-if="row.orderType?.trim() === '加单'" :aria-label="`加单提醒 ${row.reference} ${row.itemNo}`" class="mt-1 inline-flex rounded-full bg-amber-50 px-2 py-0.5 text-[10px] font-bold text-amber-800 ring-1 ring-inset ring-amber-200">加单</span><div v-else class="text-[10px] text-slate-500">{{ row.orderType }}</div></td>
                  <td data-label="排期区 变化" class="px-4 py-3 text-[11px]"><div class="font-bold" :class="row.scheduleSection === 'CANCELLED' ? 'text-red-700' : row.scheduleSection === 'SHIPPED' ? 'text-blue-700' : 'text-teal-700'">{{ scheduleSectionLabel(row.scheduleSection) }}</div><div v-if="row.scheduleChange !== 'NEW' || scheduleShowsNewOrder(row)" class="mt-1" :class="row.scheduleChange === 'CANCELLED_AFTER_ORDER' ? 'font-bold text-red-700' : row.scheduleChange === 'NEW' ? 'font-bold text-amber-700' : 'text-slate-500'">{{ scheduleChangeLabel(row.scheduleChange) }}</div></td>
                  <td data-label="数量" class="px-4 py-3 text-right font-semibold tabular-nums">{{ row.quantityMissing ? '待确认' : formatNumber(row.quantity) }}</td>
                  <td data-label="装箱" class="px-4 py-3">{{ row.cartonRule }}</td>
                  <td data-label="验货期 客户走货期" class="px-4 py-3"><div class="font-semibold">{{ row.inspectionWindow || '验货期未填' }}</div><div v-if="row.customerDueDate" class="text-[10px] text-slate-500">走货 {{ row.customerDueDate }}</div><div v-if="scheduleAssessment(row).reminder?.state === 'DATE_REVIEW'" class="text-[10px] text-amber-800">日期原文待确认</div></td>
                  <td data-label="核对结果" class="px-4 py-3">
                    <span class="inline-block whitespace-nowrap rounded-full px-2 py-0.5 text-[10px] font-bold ring-1 ring-inset" :class="toneClass(scheduleAssessment(row).tone)"
                      :title="[scheduleAssessment(row).reminderTitle, scheduleAssessment(row).suggestion].filter(Boolean).join('；')">{{ scheduleAssessment(row).displayResult }}</span>
                  </td>
                  <td data-label="关联订单 下单状态" class="px-4 py-3 text-[11px]"><div class="font-mono">{{ scheduleLinkedOrderLabel(row) }}</div><div class="mt-1 font-semibold" :class="scheduleProcurementLabel(row) === '需要下单' ? 'text-amber-800' : 'text-teal-800'">{{ scheduleProcurementLabel(row) }}</div></td>
                  <td data-label="人工已下单" class="px-4 py-3">
                    <button v-if="scheduleAssessment(row).reminder?.state === 'CHANGE_REVIEW' && (scheduleHasFormalOrder(scheduleSourceRow(row)) || row.scheduleSection === 'CANCELLED')" type="button" class="carton-workspace-button" :disabled="!apiConnected || !canUndoScheduleImport || !!scheduleMarkBusy || (huakangSchedule && !canReviewScheduleRow(row))" @click="reviewPlacedChange(row, $event)">确认已核对</button>
                    <span v-else-if="scheduleHasFormalOrder(scheduleSourceRow(row))" class="text-[10px] text-slate-400">—</span>
                    <button v-else-if="row.scheduleSection === 'PENDING' && row.scheduleIdentity && ['正单', '正式PO', '加单', '改单'].includes(row.orderType || '')" type="button" :disabled="!canMarkScheduleRow(row, selectedWeeklyBatchId, manualScheduleReview(row) || !scheduleIsMarked(row)) || Boolean(scheduleMarkBusy)" :aria-label="`${manualScheduleReview(row) ? '重新确认已下单' : scheduleIsMarked(row) ? '取消已下单标记' : '标记已下单'} ${row.reference} ${row.itemNo}`" class="whitespace-nowrap rounded-lg border px-2.5 py-1.5 text-[10px] font-bold disabled:opacity-40" :class="manualScheduleReview(row) ? 'border-amber-300 bg-amber-50 text-amber-800' : scheduleIsMarked(row) ? 'border-teal-300 bg-teal-50 text-teal-800' : 'border-slate-200 bg-white text-slate-600'" @click="toggleScheduleMark(row)">{{ manualScheduleReview(row) ? '待复核 · 重新确认' : scheduleIsMarked(row) ? '✓ 已下单' : '标记已下单' }}</button>
                    <span v-else class="text-[10px] text-slate-400">{{ scheduleIsMarked(row) ? '✓ 已下单' : '—' }}</span>
                  </td>
                  <td data-label="下单 / 提示" class="px-4 py-3 text-[11px] text-slate-500"><div class="flex flex-nowrap items-center gap-1.5 lg:justify-end"><button v-if="batchCandidates.byRow.has(row.id)" type="button" :disabled="scheduleBatchStartDisabled" :aria-label="`同货号批下 ${row.reference}`" class="whitespace-nowrap rounded-md border border-teal-200 px-2 py-1 text-[10px] font-semibold text-teal-800 disabled:opacity-40" @click="openRowBatch(row, $event)">同货号批下（{{ batchCandidates.byRow.get(row.id)!.rows.length }}）<span v-if="batchCandidates.byRow.get(row.id)!.rows.length > 100"> · 本批 100 条</span></button><button v-if="!row.scheduleSection || row.scheduleSection === 'PENDING'" type="button" :aria-label="`${scheduleOrderActionLabel(row)} ${row.reference} ${row.itemNo}`" :data-schedule-action="`${row.reference} ${row.itemNo}`" :disabled="scheduleOrderActionDisabled(row)" class="whitespace-nowrap rounded-lg bg-teal-700 px-2.5 py-1.5 text-[10px] font-bold text-white disabled:bg-slate-200 disabled:text-slate-500" @click="openScheduleOrder(row)">{{ scheduleOrderActionLabel(row) }}</button><button v-if="scheduleSendOrder(row)" type="button" :aria-label="`发送排期订单 ${row.reference} 给供应商`" :disabled="!apiConnected || Boolean(scheduleSendBusy) || submittingSupplierOrder" class="whitespace-nowrap rounded-lg border border-teal-300 bg-teal-50 px-2.5 py-1.5 text-[10px] font-bold text-teal-800 disabled:opacity-40" @click="openScheduleSend(row)">{{ scheduleSendBusy === row.id ? '正在读取…' : '发给供应商' }}</button></div><div v-if="scheduleSourceRow(row)?.missing_review" class="mt-2 rounded bg-amber-50 p-2 text-amber-900">缺行核实：{{ scheduleMissingStatusLabel(scheduleSourceRow(row)!.missing_review!.status) }}<p v-if="scheduleSourceRow(row)?.missing_review?.reason">{{ scheduleSourceRow(row)!.missing_review!.reason }}</p><p class="mt-1 text-[10px]">缺行核实清单入口已关闭；如需从该来源下单，请先联系主管核对原批次。</p></div><div v-if="scheduleSourceRow(row)?.legacy_match_stale" class="mt-1 text-amber-700">此旧批次的下单匹配需按 SO 重新核对；重新导入原文件可刷新结果。</div><div v-if="row.identityDuplicate && scheduleSourceRow(row) && scheduleDuplicateCandidates(scheduleSourceRow(row)!).length" class="mt-1 text-amber-700">已有同 SO 候选订单：{{ scheduleDuplicateCandidates(scheduleSourceRow(row)!).map(order => order.order_no).join('、') }}；请核实后操作。</div><div v-if="scheduleSourceRow(row) && scheduleOtherPoCandidates(scheduleSourceRow(row)!).length" class="mt-1 text-amber-700">同合同货号已有其他 PO 或未填 PO 的订单：{{ scheduleOtherPoCandidates(scheduleSourceRow(row)!).map(order => order.order_no).join('、') }}；请确认不是同一需求。</div></td>
                </tr>
                <tr v-if="visibleWeeklyChecks.length === 0"><td colspan="12" class="px-4 py-12 text-center text-slate-400">没有符合当前筛选条件的核对记录</td></tr>
              </tbody>
            </table>
          </div>
          <nav aria-label="排期分页" class="flex flex-wrap items-center justify-end gap-3 border-t border-slate-200 px-4 py-3 text-xs">
            <span>共 {{ visibleWeeklyChecks.length }} 条 · 第 {{ schedulePage }} / {{ schedulePageCount }} 页 · 每页 {{ schedulePageSize }} 条</span>
            <button type="button" aria-label="排期上一页" :disabled="schedulePage <= 1" class="rounded border px-3 py-2 disabled:opacity-40" @click="schedulePage--">上一页</button>
            <button type="button" aria-label="排期下一页" :disabled="schedulePage >= schedulePageCount" class="rounded border px-3 py-2 disabled:opacity-40" @click="schedulePage++">下一页</button>
          </nav>
        </article>
        <div v-else-if="weeklyCheckMode === 'INSPECTION_REMINDER'" class="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
          <div class="overflow-x-auto carton-table-wrap">
            <table class="min-w-[1260px] w-full text-left carton-table-fit">
              <thead class="bg-slate-50 text-[10px] font-bold text-slate-500">
                <tr><th class="px-4 py-3">Reference / PO.NO</th><th class="px-4 py-3">客户 / 产品</th><th class="px-4 py-3">货号</th><th class="px-4 py-3">验货期</th><th class="px-4 py-3">最迟交货日</th><th class="px-4 py-3 text-center">提前天数</th><th class="px-4 py-3">提醒状态</th><th class="px-4 py-3">关联订单</th><th class="px-4 py-3">处理建议</th></tr>
              </thead>
              <tbody class="divide-y divide-slate-100">
                <tr v-for="row in pagedInspectionChecks" :key="row.id" class="hover:bg-slate-50/80">
                  <td data-label="Reference / PO.NO" class="px-4 py-3"><div class="font-semibold">{{ row.reference }}</div><div class="mt-0.5 text-[10px] text-slate-500">{{ row.poNumbers }}</div></td>
                  <td data-label="客户 / 产品" class="px-4 py-3"><div class="font-semibold">{{ row.customer }}</div><div class="mt-0.5 text-[10px] text-slate-500">{{ row.productName }}</div></td>
                  <td data-label="货号" class="px-4 py-3 font-mono font-semibold">{{ row.itemNo }}</td>
                  <td data-label="验货期" class="px-4 py-3 font-semibold">{{ row.inspectionWindow }}</td>
                  <td data-label="最迟交货日" class="px-4 py-3 font-mono font-bold" :class="row.reminderStatus === 'OVERDUE' ? 'text-red-700' : 'text-slate-900'">{{ row.requiredDeliveryDate || '待补充' }}</td>
                  <td data-label="提前天数" class="px-4 py-3 text-center tabular-nums">{{ row.advanceDays }} 天</td>
                  <td data-label="提醒状态" class="px-4 py-3"><span class="rounded-full px-2 py-0.5 text-[10px] font-bold ring-1 ring-inset" :class="toneClass(row.tone)">{{ row.result }}</span></td>
                  <td data-label="关联订单" class="px-4 py-3 font-mono text-[11px]">{{ row.linkedOrder }}</td>
                  <td data-label="处理建议" class="max-w-[300px] px-4 py-3 text-[11px] leading-5 text-slate-500">{{ row.suggestion }}</td>
                </tr>
                <tr v-if="visibleInspectionChecks.length === 0"><td colspan="9" class="px-4 py-12 text-center text-slate-400">请导入下周查货合同，系统将计算最迟交货日和提醒状态</td></tr>
              </tbody>
            </table>
          </div>
        </div>
      <nav v-if="weeklyCheckMode === 'INSPECTION_REMINDER'" aria-label="查货分页" class="flex justify-end gap-3 text-xs">
        <span>{{ visibleInspectionChecks.length }} 条 · 第 {{ inspectionPage }} / {{ inspectionPageCount }} 页</span>
        <button :disabled="inspectionPage <= 1" @click="inspectionPage--">上一页</button>
        <button :disabled="inspectionPage >= inspectionPageCount" @click="inspectionPage++">下一页</button>
      </nav>
        </template>
        <template v-else>
          <article class="rounded-xl border border-teal-200 bg-white p-4 shadow-sm">
            <div class="flex flex-wrap items-start justify-between gap-3">
              <div>
                <h2 class="font-bold text-slate-950">核对历史</h2>
                <p class="mt-1 text-[11px] text-slate-500">每次导入及核对结果均由后端保存；查看结果会恢复该批次当时的明细，撤销后原记录仍保留。</p>
                <p class="mt-1 text-[11px] font-semibold text-teal-800" data-testid="latest-schedule-hint">{{ latestScheduleHint }}</p>
              </div>
              <div class="flex flex-wrap items-start gap-2">
                <span class="rounded-full bg-slate-100 px-2.5 py-1 text-[10px] font-bold text-slate-600">{{ historyTotal }} 个批次</span>
                <CartonScheduleHistoryDownload :key="specialViewerKey" :factory-id="selectedFactoryId" />
              </div>
            </div>
            <div class="mt-3 flex flex-wrap items-end gap-3 text-xs">
              <label class="space-y-1"><span class="block text-[10px] font-bold text-slate-500">类型</span><select v-model="historyType" aria-label="核对历史类型" class="h-9 rounded-lg border border-slate-200 bg-white px-3 text-xs"><option v-for="option in historyTypeOptions" :key="option.id" :value="option.id">{{ option.label }}</option></select></label>
              <label class="space-y-1"><span class="block text-[10px] font-bold text-slate-500">客户</span><select v-model="historyCustomer" aria-label="核对历史客户" class="h-9 min-w-32 rounded-lg border border-slate-200 bg-white px-3 text-xs"><option v-for="customer in historyCustomerOptions" :key="customer.code" :value="customer.code">{{ customer.label }}</option></select></label>
              <label class="space-y-1"><span class="block text-[10px] font-bold text-slate-500">状态</span><select v-model="historyStatus" aria-label="核对历史状态" class="h-9 rounded-lg border border-slate-200 bg-white px-3 text-xs"><option v-for="option in historyStatusOptions" :key="option.id" :value="option.id">{{ option.label }}</option></select></label>
              <label class="space-y-1"><span class="block text-[10px] font-bold text-slate-500">开始日期</span><input v-model="historyDateFrom" aria-label="核对历史开始日期" type="date" class="h-9 rounded-lg border border-slate-200 bg-white px-2 text-xs"></label>
              <label class="space-y-1"><span class="block text-[10px] font-bold text-slate-500">结束日期</span><input v-model="historyDateTo" aria-label="核对历史结束日期" type="date" :min="historyDateFrom || undefined" class="h-9 rounded-lg border border-slate-200 bg-white px-2 text-xs"></label>
            </div>
            <p v-if="historyDateInvalid" role="alert" class="mt-2 text-xs text-red-700">结束日期不能早于开始日期。</p>
          </article>
          <p v-if="historyCustomerOptionsError" role="status" class="px-4 text-xs text-amber-800">历史客户列表暂时无法加载。<button type="button" class="ml-2 underline" @click="refreshHistoryCustomerOptions">重试客户列表</button></p>
          <article class="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm" ref="scheduleHistoryList" aria-label="核对历史批次" tabindex="-1">
            <div v-if="historyItems.length" class="divide-y divide-slate-100">
              <div v-for="batch in historyItems" :key="batch.id" role="group" :aria-label="batch.original_filename" class="flex flex-col gap-2 px-4 py-3 lg:flex-row lg:items-center lg:justify-between lg:gap-3">
                <div class="min-w-0">
                  <div class="flex flex-wrap items-center gap-2">
                    <span class="rounded px-1.5 py-0.5 text-[10px] font-bold" :class="batch.import_type === 'INSPECTION_SCHEDULE' ? 'bg-blue-50 text-blue-800' : 'bg-teal-50 text-teal-800'">{{ historyTypeLabel(batch.import_type) }}</span>
                    <span class="truncate text-[12px] font-semibold text-slate-900">{{ batch.original_filename }}</span>
                    <span v-if="batch.status === 'REJECTED'" class="text-[10px] font-bold text-slate-500">已整批撤销</span>
                  </div>
                  <div class="mt-0.5 text-[10px] text-slate-500">{{ batch.parse_summary.schedule_customer?.customer_name || '未绑定客户' }} · {{ (batch.created_at || '').replace('T', ' ').slice(0, 16) || '历史时间待补充' }} · {{ batch.imported_by_name || '历史操作人' }} · {{ batch.parse_summary.row_count ?? 0 }} 行<span v-if="historyReviewCount(batch) !== null"> · 待人工确认 {{ historyReviewCount(batch) }}</span> · 排期版本 {{ historyAsOf(batch) }}<span v-if="batch.parse_summary.sheet_warning_count"> · 未识别附页 {{ batch.parse_summary.sheet_warning_count }} 项</span></div>
                </div>
                <div class="flex min-w-0 flex-wrap items-center gap-2 lg:grid lg:grid-cols-[minmax(0,1fr)_auto_8rem]">
                  <template v-if="batch.status !== 'REJECTED'">
                    <button type="button" class="h-8 shrink-0 whitespace-nowrap rounded-lg border border-slate-200 bg-white px-3 text-[11px] font-bold text-slate-700 hover:border-teal-300 hover:text-teal-700 lg:col-start-2 lg:row-start-1" :disabled="importDetailLoading" @click="openHistoryBatch(batch)">查看结果</button>
                    <CartonScheduleWithdrawControl v-if="batch.import_type === 'WEEKLY_SCHEDULE'" :batch="batch" :busy="undoingImport || !apiConnected"
                      @preview="value => scheduleWithdrawTarget = value" />
                    <button v-else-if="canUndoScheduleImport" type="button" :disabled="undoingImport || !apiConnected" :aria-label="`撤销本次导入 ${batch.original_filename}`" class="h-8 shrink-0 whitespace-nowrap rounded-lg border border-red-200 px-3 text-[11px] font-bold text-red-700 disabled:opacity-40 lg:col-start-3 lg:row-start-1 lg:justify-self-end" @click="undoImportTarget = batch; undoImportReason = '本次导入文件有误'">撤销本次导入</button>
                  </template>
                    <button v-else type="button" class="carton-workspace-button shrink-0 whitespace-nowrap lg:col-start-2 lg:col-span-2 lg:justify-self-end" @click="openHistoryBatch(batch)">查看已撤销批次</button>
                </div>
              </div>
            </div>
            <p v-else-if="!historyLoading && !historyError" class="px-4 py-8 text-center text-[11px] text-slate-400">没有符合条件的核对历史</p>
            <p v-if="historyError" role="alert" class="p-3 text-xs text-red-700">{{ historyError }}</p>
            <p v-if="historyLoading" class="p-3 text-xs text-slate-500">正在读取核对记录…</p>
            <div class="flex items-center justify-end gap-3 border-t p-3 text-xs">
              <button type="button" :disabled="historyLoading || historyPage <= 1" @click="goHistoryPage(historyPage - 1)">上一页</button>
              <span>第 {{ historyPage }} / {{ historyPageCount }} 页 · 每页 {{ HISTORY_PAGE_SIZE }} 条</span>
              <button type="button" :disabled="historyLoading || historyPage >= historyPageCount" @click="goHistoryPage(historyPage + 1)">下一页</button>
            </div>
          </article>
        </template>
      </section>
      <section v-else-if="activeTab === 'receipts'" class="space-y-4" :class="{ 'mx-auto max-w-xl': mobileWorkspace === 'receive' }">
        <nav v-if="!mobileWorkspace" ref="receiptNavigation" aria-label="收料入库子页面" class="flex flex-wrap items-center gap-2 rounded-xl border border-slate-200 bg-white p-2 shadow-sm">
          <button v-for="page in [{ id: 'SUPPLIER' as const, label: '供应商发货待收' }, { id: 'PENDING' as const, label: '待收订单（手动收料）' }, { id: 'HISTORY' as const, label: '收料历史' }]" :key="page.id" type="button" :aria-current="receiptPage === page.id ? 'page' : undefined" class="rounded-lg px-4 py-2 text-xs font-semibold" :class="receiptPage === page.id ? 'bg-teal-50 text-teal-800 ring-1 ring-teal-200' : 'text-slate-500 hover:bg-slate-50'" @click="openReceiptPage(page.id)">{{ page.label }}</button>

          <p class="ml-auto text-xs leading-5 text-slate-600" aria-label="收料客户范围">本厂全部客户 · 有收料岗位权限的仓管可收货，支持同单多个客户；订单操作仍按客户责任。</p>
        </nav>
        <article v-if="receiptPage === 'PENDING'" class="overflow-hidden rounded-xl border border-blue-200 bg-white shadow-sm">
          <div class="flex flex-wrap items-center justify-between gap-4 border-b border-slate-200 px-5 py-4">
            <div>
              <h2 class="flex items-center gap-2 text-lg font-bold text-slate-950"><Truck class="size-5 text-teal-700" />待收订单 <span class="text-sm font-medium text-slate-500">{{ pendingReceiptEntries.length }} 张</span></h2>
              <p class="mt-1 text-sm text-slate-500">正单、样板和杂单可一起勾选收料。已有送货单沿原单验收；未登记送货时按真实凭证一次代录，各纸品可分批入库。</p>
            </div>
          </div>
          <CartonFilterBar label="待收订单筛选" :active-more="[receiptPlannedDueFrom || receiptPlannedDueTo, receiptOrderSort !== 'DUE_ASC']">
            <label class="inline-flex items-center gap-2 text-xs font-semibold text-slate-600"><span>类型</span><select v-model="receiptBusinessKind" aria-label="待收订单类型筛选" class="h-9 rounded-lg border border-slate-200 bg-white px-3 text-xs"><option value="ALL">全部类型</option><option value="PURCHASE">正单</option><option value="SAMPLE">样板单</option><option value="WORKSHOP_MISC">杂单</option><option value="SUPPLIER_GIFT">历史赠送</option></select></label>
            <label class="inline-flex items-center gap-2 text-xs font-semibold text-slate-600"><span>客户</span><select v-model="selectedCustomer" aria-label="待收订单客户筛选" class="h-9 min-w-28 rounded-lg border border-slate-200 bg-white px-3 text-xs text-slate-700 outline-none focus:border-teal-500"><option v-for="customer in customerFilterOptions" :key="customer" :value="customer">{{ customer }}</option></select></label>
            <label class="inline-flex items-center gap-2 text-xs font-semibold text-slate-600"><span>选择大单（合同）</span><select v-model="receiptContractKey" aria-label="选择收料合同" class="h-9 max-w-80 rounded-lg border border-slate-200 bg-white px-3 text-xs" @change="selectReceiptContract"><option value="">全部合同</option><option v-for="contract in receiptContractOptions" :key="contract.key" :value="contract.key">{{ contract.label }} · {{ contract.count }} 张订单</option></select></label>
            <template #more>
              <div role="group" aria-label="计划交期筛选" class="carton-filter-field flex items-center gap-2 text-xs font-semibold text-slate-600">
                <span>计划交期</span>
                <DateRangeFilter v-model="receiptDueCalendarValue" label="选择计划交期范围" />
              </div>
              <label class="inline-flex items-center gap-2 text-xs font-semibold text-slate-600"><span>排序</span><select v-model="receiptOrderSort" aria-label="待收订单排序" class="h-9 rounded-lg border border-slate-200 bg-white px-3 text-xs text-slate-700 outline-none focus:border-teal-500"><option value="DUE_ASC">交期由近到远</option><option value="DUE_DESC">交期由远到近</option><option value="DEFAULT">下单日期最新</option></select></label>
            </template>
            <template #actions>
              <button type="button" @click="clearReceiptOrderFilters">清空筛选</button>
            </template>
            <template #toolbar>
              <span class="mr-auto text-sm text-slate-600">已选 <strong class="text-teal-700">{{ manualReceiptSelection.length }}</strong> 张</span>
              <button ref="receiptDialogTrigger" type="button" :disabled="!manualReceiptSelection.length || !apiConnected" class="carton-button-primary" @click="openManualReceipt()"><Plus class="size-4" />登记所选订单收料</button>
            </template>
            <template #footer><CartonSelectionSummary :rows="manualReceiptSelection" :visible-ids="pendingReceiptEntries.map(row => row.id)" unit="张" @clear="clearManualReceiptSelection" @remove="removeManualReceiptSelection" /></template>
          </CartonFilterBar>
          <div class="bg-white">
            <div class="receipt-order-ledger-grid grid min-h-11 items-center gap-x-3 border-b border-slate-100 bg-slate-50 px-4 text-[11px] font-bold tracking-wide text-slate-700" aria-label="待收订单列表表头">
              <div class="grid min-w-0 grid-cols-[1.25rem_minmax(0,1fr)] items-center gap-x-1.5">
                <label class="inline-flex cursor-pointer items-center" title="全选当前订单"><input type="checkbox" aria-label="全选待收订单" title="选择当前筛选中的正单、样板和杂单" class="size-5 shrink-0 cursor-pointer accent-teal-600" :disabled="!pendingReceiptEntries.length" :checked="pendingReceiptEntries.length > 0 && pendingReceiptEntries.every(entry => receiptSourceState(entry.special ? `SPECIAL:${entry.special.id}` : `REGULAR:${entry.order!.id}`).all)" :indeterminate="pendingReceiptEntries.some(entry => { const state = receiptSourceState(entry.special ? `SPECIAL:${entry.special.id}` : `REGULAR:${entry.order!.id}`); return state.all || state.some }) && !pendingReceiptEntries.every(entry => receiptSourceState(entry.special ? `SPECIAL:${entry.special.id}` : `REGULAR:${entry.order!.id}`).all)" @change="toggleVisibleReceiptOrders(($event.target as HTMLInputElement).checked)"><span class="sr-only">全选当前订单</span></label>
                <span class="hidden xl:inline">下单日期</span><span class="xl:hidden">全选当前订单</span>
              </div><span class="hidden xl:block">客户</span><span class="hidden xl:block">合同号</span><span class="hidden xl:block">货号 / 产品名称</span><span class="hidden xl:block">纸品明细</span><span class="hidden xl:block">交期（客户 / 计划）</span><span class="hidden xl:block">到货进度</span><span class="hidden xl:block">订单状态</span><span class="hidden xl:block">交期提醒</span><span class="hidden xl:block">操作</span>
            </div>
            <template v-for="entry in pendingReceiptEntries" :key="entry.id">
          <article v-if="entry.special" :data-special-request="entry.special.id" class="relative border-b border-slate-100 transition-colors last:rounded-b-xl last:border-b-0" :class="manualReceiptSpecialIds.includes(entry.special.id) ? 'bg-teal-50/60' : 'hover:bg-teal-50/40'">
            <div @click="toggleReceiptSource(`SPECIAL:${entry.special.id}`)" class="receipt-order-ledger-grid grid cursor-pointer grid-cols-2 gap-x-4 gap-y-2 px-4 py-3.5 sm:grid-cols-3 xl:items-center xl:gap-x-3">
              <div class="min-w-0"><div class="mb-1 text-[10px] font-bold text-slate-400 xl:hidden">下单日期</div><div class="grid grid-cols-[1.25rem_minmax(0,1fr)] items-center gap-x-1.5"><input type="checkbox" :aria-label="`选择 ${entry.special.request_no} 待收订单`" :checked="receiptSourceState(`SPECIAL:${entry.special.id}`).all" :indeterminate="receiptSourceState(`SPECIAL:${entry.special.id}`).some" class="size-5 accent-teal-600" @click.stop @change="toggleSpecialReceiptOrder(entry.special.id)"><span class="text-[13px] font-semibold leading-tight tabular-nums text-slate-800" :title="entry.special.created_at?.slice(0, 10)">{{ formatMonthDay(entry.special.created_at?.slice(0, 10) || '') }}<span class="mt-1 block text-[10px] text-teal-700">{{ specialKindLabels[entry.special.kind] }}</span></span></div></div>
              <div class="min-w-0 text-left" :aria-label="`${entry.special.request_no} 客户`"><div class="mb-1 text-[10px] font-bold text-slate-400 xl:hidden">客户</div><div class="break-words text-[13px] font-semibold leading-tight text-slate-800" :title="entry.special.customer_name || '未关联客户'">{{ entry.special.customer_name || '未关联客户' }}</div></div>
              <div class="min-w-0 text-left" :aria-label="`${entry.special.request_no} 单号`"><div class="mb-1 text-[10px] font-bold text-slate-400 xl:hidden">合同 / 单号</div><div class="truncate font-mono text-[13px] font-bold leading-tight text-slate-950" :title="entry.special.request_no">{{ entry.special.request_no }}</div></div>
              <div class="min-w-0 text-left"><div class="mb-1 text-[10px] font-bold text-slate-400 xl:hidden">货号</div><div class="truncate font-mono text-[13px] font-bold text-slate-950" :title="entry.special.lines.map(line => line.item_no).filter(Boolean).join('、')">{{ entry.special.lines.map(line => line.item_no).filter(Boolean).join('、') || '未填写' }}</div></div>
              <div class="min-w-0 text-left" :aria-label="`${entry.special.request_no} 纸品明细`"><div class="mb-1 text-[10px] font-bold text-slate-400 xl:hidden">纸品明细</div><div class="text-[11px] text-slate-500">纸品合计 <b class="text-[13px] tabular-nums text-slate-950">{{ entry.arrival.required || '—' }}</b></div><div class="mt-1 flex flex-wrap gap-1"><span v-for="(line, index) in entry.special.lines" :key="line.id || index" class="inline-flex items-center gap-1 rounded border border-slate-200 bg-white px-1.5 py-0.5 text-[9px] leading-none text-slate-600">{{ line.packaging_type }} <b class="tabular-nums text-teal-700">{{ formatNumber(Number(line.quantity)) }}</b><span>{{ line.unit }}</span></span></div></div>
              <div class="min-w-0 text-left"><div class="mb-1 text-[10px] font-bold text-slate-400 xl:hidden">需用日期</div><div class="grid w-fit max-w-full grid-cols-[1.5rem_minmax(0,1fr)] items-center gap-x-1"><span class="text-center text-[10px] font-bold text-slate-400">需</span><span class="text-[13px] font-bold tabular-nums text-slate-950" :title="entry.special.required_date">{{ formatMonthDay(entry.special.required_date) }}</span></div></div>
              <div class="min-w-0 text-right" :aria-label="`${entry.special.request_no} 到货进度`"><div class="mb-1 text-[10px] font-bold text-slate-400 xl:hidden">到货进度</div><div class="flex flex-wrap items-center gap-x-2 gap-y-1">
                  <div role="progressbar" aria-label="整单到货进度" :aria-valuenow="entry.arrival.percent" class="h-1.5 min-w-10 flex-1 overflow-hidden rounded-full bg-slate-200">
                    <span class="block h-full rounded-full bg-emerald-600 transition-all" :style="{ width: entry.arrival.percent + '%' }"></span>
                  </div>
                  <span class="ml-auto text-[11px] font-semibold tabular-nums text-slate-700">{{ entry.arrival.received }}</span>
                </div>
                <div v-if="entry.arrival.remaining" class="mt-1 text-[10px] font-semibold tabular-nums text-red-600">待 {{ entry.arrival.remaining }}</div>
                <div v-else class="mt-1 text-[10px] font-semibold text-emerald-700">已齐</div></div>
              <div class="min-w-0 text-left"><div class="mb-1 text-[10px] font-bold text-slate-400 xl:hidden">订单状态</div><span class="inline-flex whitespace-nowrap rounded-full px-2 py-0.5 text-[10px] font-bold ring-1 ring-inset" :class="toneClass(orderTone(['SENT', 'QUOTED', 'READY'].includes(entry.special.status) ? 'PENDING_SUPPLIER' : entry.special.status))">{{ specialStatusLabel(entry.special) }}</span></div>
              <div class="min-w-0 text-left" :aria-label="`${entry.special.request_no} 交期提醒`"><div class="mb-1 text-[10px] font-bold text-slate-400 xl:hidden">交期提醒</div><span class="text-[11px] font-semibold" :class="['OVERDUE', 'TODAY'].includes(specialDueReminder(entry.special).level) ? 'text-red-600' : specialDueReminder(entry.special).level === 'DUE_SOON' ? 'text-amber-700' : 'text-slate-500'">{{ specialDueReminder(entry.special).label }}</span></div>
              <div class="relative col-span-2 flex h-full min-w-0 items-center xl:col-span-1" @click.stop><CartonSpecialOrderActions :request="entry.special" :disabled="!apiConnected" receiving @action="openSpecialDetails(entry.special)" @preview="previewSpecialDetails(entry.special)" @close-preview="closeSpecialDetailsPreview(entry.special.id)" /></div>
            </div>
            <CartonReceiptPaperSelection v-if="expandedReceiptSources.includes(`SPECIAL:${entry.special.id}`) && pendingReceiptPaperCount(`SPECIAL:${entry.special.id}`) > 1 && receiptEntryMode === 'MANUAL' && !currentReceipt && !showReceiptDialog" :order="specialReceiptPaperOrder(entry.special)" :drafts="receiptLines.filter(line => line.specialRequestId === entry.special!.id)" :disabled="savingReceipt" @select="selectReceiptPaper" />
          </article>
            <template v-else-if="entry.order" v-for="row in [entry.order]" :key="row.id">
            <article :data-receipt-order="row.id" class="relative border-b border-slate-100 transition-colors last:border-b-0" :class="manualReceiptOrderNos.includes(row.id) ? 'bg-teal-50/60' : 'hover:bg-teal-50/40'">
            <div class="receipt-order-ledger-grid grid cursor-pointer grid-cols-2 gap-x-4 gap-y-2 px-4 py-3.5 sm:grid-cols-3 xl:items-center xl:gap-x-3" @click="toggleReceiptOrder(row.id)">
              <div class="min-w-0">
                <div class="mb-1 text-[10px] font-bold text-slate-400 xl:hidden">下单日期</div>
                <div class="grid min-w-0 grid-cols-[1.25rem_minmax(0,1fr)] items-center gap-x-1.5 text-left">
                  <input type="checkbox" :checked="receiptSourceState(`REGULAR:${row.id}`).all" :indeterminate="receiptSourceState(`REGULAR:${row.id}`).some" :aria-label="`选择 ${row.id} 待收订单`" @click.stop @change="setReceiptSourceSelection(`REGULAR:${row.id}`, ($event.target as HTMLInputElement).checked)" class="size-5 shrink-0 cursor-pointer accent-teal-600">
                  <span class="truncate text-[13px] font-semibold leading-tight tabular-nums text-slate-800" :title="row.orderDate">{{ formatMonthDay(row.orderDate) }}</span>
                </div>
              </div>
              <div class="min-w-0 text-left">
                <div class="mb-1 text-[10px] font-bold text-slate-400 xl:hidden">客户</div>
                <div class="truncate text-[13px] font-semibold leading-tight text-slate-800">{{ row.customer }}</div>
              </div>
              <div class="min-w-0 text-left">
                <div class="mb-1 text-[10px] font-bold text-slate-400 xl:hidden">合同号</div>
                <div class="truncate font-mono text-[13px] font-bold leading-tight text-slate-950" :title="row.contractNo">{{ row.contractNo }}</div><div v-if="customerPoForOrder(row.id)" class="mt-1 break-all text-[10px] text-teal-700">客户 PO {{ customerPoForOrder(row.id) }}</div>
              </div>
              <div class="min-w-0 text-left"><div class="mb-1 text-[10px] font-bold text-slate-400 xl:hidden">货号 / 产品名称</div><div class="truncate font-mono text-[13px] font-bold text-slate-950" :title="row.itemNo">{{ row.itemNo }}</div><div v-if="row.productName" class="mt-1 truncate text-[11px] text-slate-500" :title="row.productName">{{ row.productName }}</div></div>
              <div class="min-w-0 text-left" :aria-label="`${row.id} 纸品明细`">
                <div class="mb-1 text-[10px] font-bold text-slate-400 xl:hidden">纸品明细</div>
                <div class="text-[11px] text-slate-500">纸品合计 <b class="text-[13px] tabular-nums text-slate-950">{{ entry.arrival.required || '—' }}</b></div>
                <div class="mt-1 flex flex-wrap gap-1">
                  <span v-for="material in orderMaterialBreakdown(row)" :key="`${material.packagingType}-${material.unit}`" class="inline-flex items-center gap-1 rounded border border-slate-200 bg-white px-1.5 py-0.5 text-[9px] leading-none text-slate-600">
                    {{ material.packagingType }} <b class="tabular-nums text-teal-700">{{ formatNumber(material.quantity) }}</b><span>{{ material.unit }}</span>
                  </span>
                </div>
              </div>
              <div class="min-w-0 text-left">
                <div class="mb-1 text-[10px] font-bold text-slate-400 xl:hidden">交期（客户 / 计划）</div>
                <div class="grid w-fit max-w-full grid-cols-[1.5rem_minmax(0,1fr)] items-center gap-x-1 gap-y-1 text-left">
                  <span class="text-center text-[10px] font-bold text-slate-400">客</span>
                  <span class="truncate text-[13px] font-bold tabular-nums text-slate-950" :title="row.customerDueDate || undefined">{{ formatMonthDay(row.customerDueDate) || '未记录' }}</span>
                  <span class="text-center text-[10px] font-bold text-slate-400">计</span>
                  <span class="text-[13px] font-bold tabular-nums text-slate-950" :title="row.dueDate">{{ formatMonthDay(row.dueDate) }}</span>
                </div>
              </div>
              <div class="min-w-0 text-right" :aria-label="`${row.id} 到货进度`">
                <div class="mb-1 text-[10px] font-bold text-slate-400 xl:hidden">到货进度</div>
                <div class="flex flex-wrap items-center gap-x-2 gap-y-1">
                  <div role="progressbar" aria-label="整单到货进度" :aria-valuenow="entry.arrival.percent" class="h-1.5 min-w-10 flex-1 overflow-hidden rounded-full bg-slate-200">
                    <span class="block h-full rounded-full bg-emerald-600 transition-all" :style="{ width: entry.arrival.percent + '%' }"></span>
                  </div>
                  <span class="ml-auto text-[11px] font-semibold tabular-nums text-slate-700">{{ entry.arrival.received }}</span>
                </div>
                <div v-if="entry.arrival.remaining" class="mt-1 text-[10px] font-semibold tabular-nums text-red-600">待 {{ entry.arrival.remaining }}</div>
                <div v-else class="mt-1 text-[10px] font-semibold text-emerald-700">已齐</div>
                <div v-if="fullyReservedReceiptOrders.has(row.id)" class="mt-1 text-[10px] font-semibold text-amber-700">待确认已占满</div>
              </div>
              <div class="min-w-0 text-left">
                <div class="mb-1 text-[10px] font-bold text-slate-400 xl:hidden">订单状态</div>
                <span class="inline-flex rounded-full px-2 py-0.5 text-[10px] font-bold ring-1 ring-inset" :class="toneClass(row.tone)">{{ row.status }}</span><div class="mt-1 whitespace-nowrap text-[10px] text-slate-500">领用：{{ usageLabel(row.id) }}</div>
              </div>
              <div class="min-w-0 text-left">
                <div class="mb-1 text-[10px] font-bold text-slate-400 xl:hidden">交期提醒</div>
                <span
                  class="text-[11px] font-semibold"
                  :class="orderDueReminder(row).level === 'OVERDUE' || orderDueReminder(row).level === 'TODAY' ? 'text-red-600' : orderDueReminder(row).level === 'DUE_SOON' ? 'text-amber-700' : 'text-slate-500'"
                >{{ orderDueReminder(row).label }}</span><p v-for="difference in supplierAcceptance(row.id)?.delivery_differences || []" :key="difference.order_line_id" class="mt-1 text-[10px] font-semibold" :class="difference.difference_days > 0 ? 'text-red-600' : 'text-amber-700'">{{ difference.packaging_type }}承诺 {{ difference.promised_date }}，比计划{{ difference.difference_days > 0 ? '晚' : '早' }} {{ Math.abs(difference.difference_days) }} 天</p>
              </div>
              <div class="col-span-2 flex flex-wrap items-center gap-2 xl:col-span-1" @click.stop>
                <button type="button" :disabled="!apiConnected" class="inline-flex h-8 items-center justify-center gap-1 whitespace-nowrap rounded-md bg-teal-700 px-3 text-[11px] font-bold text-white transition hover:bg-teal-800 disabled:opacity-40" :aria-label="`登记 ${row.id} 收料`" @click="openManualReceipt(row.id)"><Truck class="size-3.5" />登记收料</button>
                <button type="button" title="悬停预览完整明细，单击后保持显示" class="inline-flex h-8 items-center justify-center rounded-md border border-slate-200 bg-white px-2 text-[11px] font-bold text-slate-600 transition hover:border-teal-300 hover:bg-teal-50 hover:text-teal-700" :aria-label="`查看 ${row.id} 完整订单明细`" @mouseenter="previewOrderDetails(row.id)" @mouseleave="closeOrderDetailsPreview(row.id)" @focus="previewOrderDetails(row.id)" @blur="closeOrderDetailsPreview(row.id)" @click="openOrderDetails(row.id)">明细</button>
              </div>
            </div>
            <CartonReceiptPaperSelection v-if="expandedReceiptSources.includes(`REGULAR:${row.id}`) && pendingReceiptPaperCount(`REGULAR:${row.id}`) > 1 && receiptEntryMode === 'MANUAL' && !currentReceipt && !showReceiptDialog" :order="manualReceiptOrders.find(order => order.order_no === row.id)!" :drafts="receiptLines.filter(line => line.manualSourceKey === `REGULAR:${row.id}`)" :disabled="savingReceipt" @select="selectReceiptPaper" />
            </article>
            </template></template>
            <p v-if="!pendingReceiptEntries.length" class="py-10 text-center text-sm text-slate-500">{{ backendLoading ? '正在加载待收订单…' : '当前没有符合条件的待收订单。只有已确认锁定或部分收料的订单会显示在这里。' }}</p>
          </div>
        </article>

        <CartonSupplierReceiving v-if="receiptPage === 'SUPPLIER'" ref="supplierReceivingRef" v-model:search="globalSearch" :mobile="mobileWorkspace === 'receive'" :hide-search="true" :responsibility-scope="receiptViewScope" :factory-id="selectedFactoryId" :shipment-id="typeof route.query.shipment === 'string' ? route.query.shipment : undefined" :receipt-entry-papers="supplierReceiptEntryPapers" @changed="refreshDemo" @reverse="openSupplierReceiptReversal" @create-order="orderFromSupplierDelivery" @clear-focus="clearSupplierReceiptFocus" />

        <CartonReceiptHistory v-if="receiptPage === 'HISTORY'" :factory-id="selectedFactoryId" :responsibility-scope="receiptViewScope" :customers="customerRecords" :search="globalSearch" :customer="selectedCustomer" :refresh-key="inventoryReportRefreshKey" :can-correct="canCorrectReceipt" :start-pending="receiptHistoryStartsPending" @detail="showReceiptDetails($event, true)" @correct="openReceiptCorrection" @register="openReceiptHistoryDocument($event, true)" @clear="clearReceiptHistoryFilters" @customer="selectedCustomer = $event" />
      </section>

      <CartonMasterWorkspace :read-only="!apiConnected" v-else-if="activeTab === 'master-data'" :key="selectedFactoryId" :factory-id="selectedFactoryId" :customers="customerRecords" :initial-tab="masterSection" :preference-scope="currentOrderDraftContext" :dimension-unit="newPaperDimensionUnit" :dimension-preference-error="dimensionPreferenceError" @update:dimension-unit="setDimensionPreference" v-model:search="masterSearch" @changed="masterChanged" @customers="openCustomerManager" @use="orderFromMaster" />
      <section v-else-if="activeTab === 'inventory' || activeTab === 'inventory-movements'" class="space-y-4">
        <CartonStocktakeWorkspace
          v-if="showStocktake && activeTab === 'inventory'" ref="stocktakeWorkspace" v-model:search="stocktakeSearch"
          :key="`${selectedFactoryId}:${stocktakeSourceId}:${stocktakeSourceId ? specialViewerKey : ''}`"
          :factory-id="selectedFactoryId" :read-only="!apiConnected" :initial-document-id="stocktakeSourceId || undefined"
          :initial-position-keys="stocktakeSourceId ? undefined : selectedInventoryBalances.map(row => row.id)"
          @close="showStocktake = false; stocktakeSourceId = ''" @posted="refreshInventoryLedger"
        />
        <CartonOpeningInventoryImport ref="openingInventoryWorkspace" v-else-if="showInventoryImport && activeTab === 'inventory'" :key="selectedFactoryId" :factory-id="selectedFactoryId" :viewer-key="currentOrderDraftContext ? `${currentOrderDraftContext.userId}:${currentOrderDraftContext.employmentEpoch}` : ''" :connected="apiConnected" :can-import="authStore.can('carton_procurement:inventory_write')" :customers="customerRecords" :locations="inventoryLocations" @close="showInventoryImport = false" @imported="openingInventoryImported" @reversed="refreshInventoryLedger" />
        <template v-else>
        <div v-if="activeTab === 'inventory'" class="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
          <div class="border-b border-slate-200 px-4 py-3">
            <div class="flex flex-wrap items-start justify-between gap-3">
              <div><h2 class="flex items-center gap-2 text-lg font-bold text-slate-950"><Boxes class="size-5 text-teal-700" />实时库存结存台账</h2><p class="mt-1 text-[11px] text-slate-500">收、发、存按本仓位累计；结余 = 期初 + 入库 − 出库 + 调仓净额 + 调整。冲销抵减原收发数量。</p></div>
              <div class="flex flex-wrap items-center gap-2"><button type="button" :disabled="!apiConnected" class="h-9 rounded-lg border px-3 text-xs font-bold text-teal-800 disabled:opacity-40" @click="openPriceCorrection('')">核价 / 改价</button><label class="mr-2 inline-flex items-center gap-2 text-xs text-slate-600"><input v-model="showInventoryMoney" type="checkbox" class="accent-teal-700">显示金额</label><span data-yl-help="carton.inventory.scope" aria-label="实时库存数量合计" class="mr-2 text-xs text-slate-500"><template v-if="inventoryReadPending">正在读取库存…</template><template v-else-if="pageReadErrors['实时库存'] && !localInventoryBalances.length">暂时无法读取库存</template><template v-else>当前结存 {{ inventoryBalanceSummary }} · 显示 {{ inventoryBalances.length }} / {{ localInventoryBalances.length }} 条</template></span><button type="button" class="h-9 rounded-lg border border-slate-200 px-3 text-xs font-bold text-slate-600" @click="setActiveTab('closing')">月结对账</button></div>
            </div>

          </div>
          <CartonFilterBar label="库存筛选" :active-more="[inventoryBusinessKind !== 'ALL', inventoryPaperType, inventoryUnit, inventoryBalanceDateFrom || inventoryBalanceDateTo, inventoryBalanceSort !== 'DEFAULT']">
            <label class="inline-flex items-center gap-2 whitespace-nowrap"><span class="text-xs font-semibold text-slate-600">客户</span><select v-model="selectedCustomer" aria-label="库存台账客户筛选" class="h-9 rounded-lg border border-slate-200 bg-white px-3 text-xs"><option v-for="customer in customerFilterOptions" :key="customer" :value="customer">{{ customer }}</option></select></label>
            <label class="inline-flex items-center gap-2 whitespace-nowrap"><span class="text-xs font-semibold text-slate-600">仓库</span><select v-model="warehouseFilter" aria-label="库存仓库筛选" class="h-9 w-32 rounded-lg border border-slate-200 bg-white px-2 text-xs" @change="locationFilter = ''"><option value="">全部仓库</option><option v-for="place in [...new Set(inventoryLocations.map(row => row.warehouse))]" :key="place">{{ place }}</option></select></label>
            <label class="inline-flex items-center gap-2 whitespace-nowrap"><span class="text-xs font-semibold text-slate-600">仓位</span><select v-model="locationFilter" aria-label="库存仓位筛选" class="h-9 w-44 rounded-lg border border-slate-200 bg-white px-2 text-xs"><option value="">全部仓位</option><option v-for="place in inventoryLocations.filter(row => !warehouseFilter || row.warehouse === warehouseFilter)" :key="place.id" :value="place.id">{{ place.label }}</option></select></label>
            <template #more>
              <label class="inline-flex items-center gap-2 whitespace-nowrap"><span class="text-xs font-semibold text-slate-600">类型</span><select v-model="inventoryBusinessKind" aria-label="库存订单类型筛选" class="h-9 rounded-lg border border-slate-200 bg-white px-3 text-xs"><option value="ALL">全部类型</option><option v-for="(label, kind) in inventoryKindLabels" :key="kind" :value="kind">{{ label }}</option></select></label>
              <label >纸品类型<select v-model="inventoryPaperType" aria-label="库存纸品类型" class="h-9 rounded-lg border px-3 text-xs"><option value="">全部纸品类型</option><option v-for="paper in inventoryPaperOptions" :key="paper">{{ paper }}</option></select></label>
              <label >计数单位<select v-model="inventoryUnit" aria-label="库存单位" class="h-9 rounded-lg border px-3 text-xs"><option value="">全部单位</option><option v-for="unit in inventoryUnitOptions" :key="unit">{{ unit }}</option></select></label>
              <div class="carton-filter-field inline-flex items-center gap-2 whitespace-nowrap"><span class="text-xs font-semibold text-slate-600">最近入库日期</span><DateRangeFilter v-model="inventoryBalanceDateRange" label="结存台账最近入库日期范围" title="按最近入库日期筛选" /></div>
              <label class="inline-flex items-center gap-2 whitespace-nowrap"><span class="text-xs font-semibold text-slate-600">排序</span><select v-model="inventoryBalanceSort" aria-label="实时库存排序" class="h-9 rounded-lg border border-slate-200 bg-white px-3 text-xs outline-none focus:border-teal-500 focus:ring-2 focus:ring-teal-500/20"><option value="DEFAULT">默认顺序</option><option value="CUSTOMER_ASC">客户名称顺序</option><option value="CONTRACT_ASC">合同号顺序</option><option value="ITEM_ASC">货号顺序</option><option value="LOCATION_ASC">仓位顺序</option><option value="BALANCE_ASC">结余从少到多</option><option value="BALANCE_DESC">结余从多到少</option><option value="INBOUND_DESC">最近入库最新</option><option value="INBOUND_ASC">最近入库最早</option></select></label>
            </template>
            <template #actions>
              <button type="button" aria-label="清空筛选" :disabled="!hasInventoryBalanceFilters" @click="clearInventoryBalanceFilters">清空筛选</button>
            </template>
            <template #toolbar>
              <button type="button" :disabled="!apiConnected || !selectedInventoryTargetIds.length" class="carton-button-primary" @click="openInventoryOperation('', true, $event)"><PackageCheck class="size-4" />登记所选库存出库</button>
              <button v-if="canWriteCartonInventory" type="button" :disabled="!apiConnected || !selectedInventoryTargetIds.length" @click="openInventoryPage('inventory', true)">盘点所选库存</button>
            </template>
            <template #footer><CartonSelectionSummary :rows="selectedInventoryBalances.map(row => ({ id: row.id, label: `${row.customer} · ${row.poNumber} · ${row.itemNo} · ${row.packagingType} ${row.paperQuality} · ${row.location}` }))" :visible-ids="inventoryBalances.map(row => row.id)" @clear="selectedInventoryTargetIds = []" @remove="selectedInventoryTargetIds = selectedInventoryTargetIds.filter(id => id !== $event)" /></template>
          </CartonFilterBar>
          <div v-if="showInventoryMoney" class="flex flex-wrap items-center gap-x-5 gap-y-1 border-b bg-teal-50/50 px-4 py-3 text-xs" aria-label="库存金额汇总" data-yl-help="carton.inventory.valuation">
            <span class="text-slate-600">筛选范围 · {{ inventoryMoneySummary.pending ? '已计价小计' : '库存金额' }}</span><b v-for="amount in inventoryMoneySummary.amounts" :key="amount" class="text-teal-800">{{ amount }}</b><span v-if="inventoryMoneySummary.pending" class="text-amber-700">{{ inventoryMoneySummary.pending }} 条待核价／核算，未计入金额</span><span v-if="!inventoryBalances.length" class="text-slate-500">暂无库存</span>
          </div>
          <p v-if="inventoryBalances.some(row => (row.businessKinds?.length || 0) > 1)" class="px-4 py-2 text-xs text-slate-500">同一库存身份可能包含多种订单来源；类型筛选保留整项结存，不拆分或重复计算库存。</p>
          <div class="overflow-x-auto carton-table-wrap">
            <table class="inventory-balance-table w-full table-fixed text-left text-xs carton-table-fit">
              <colgroup><col style="width:3%"><col style="width:5%"><col style="width:15%"><col style="width:10%"><col style="width:11%"><col style="width:6%"><col style="width:7%"><col style="width:7%"><col style="width:10%"><col style="width:16%"><col style="width:10%"></colgroup>
              <thead class="bg-slate-50 text-[10px] font-bold text-slate-500"><tr><th scope="col" class="px-2 py-3"><label class="inline-flex cursor-pointer items-center" title="全选筛选结果"><input type="checkbox" aria-label="全选库存筛选结果" class="size-5 cursor-pointer accent-teal-600" :checked="inventoryBalances.filter((row) => row.balance > 0).length > 0 && inventoryBalances.filter((row) => row.balance > 0).every((row) => selectedInventoryTargetIds.includes(row.id))" @change="toggleVisibleInventoryBalances(($event.target as HTMLInputElement).checked)"><span class="sr-only">全选筛选结果</span></label></th><th class="px-2 py-3">客户</th><th class="px-2 py-3">合同号</th><th class="px-2 py-3">货号</th><th class="px-2 py-3">纸品类型 / 纸质 / 规格</th><th class="px-2 py-3">仓位</th><th class="px-2 py-3 text-right" title="本仓位累计净入库，含入库冲销">累计入库</th><th class="px-2 py-3 text-right" title="本仓位累计净出库，含退货及出库冲销">累计出库</th><th class="px-2 py-3 text-right bg-teal-50/60">当前结余</th><th class="px-2 py-3">到货情况</th><th class="px-2 py-3 text-right">操作</th></tr></thead>
              <tbody class="divide-y divide-slate-100">
                <tr v-for="row in inventoryBalances" :key="row.id" :data-inventory-balance="row.id" :title="`最近单据：${inventoryBalanceLatestDocumentNo(row) || '—'}；${row.date}`" class="hover:bg-teal-50/40" :class="selectedInventoryTargetIds.includes(row.id) ? 'bg-teal-50/50' : ''">
                  <td data-label="全选筛选结果" class="px-2 py-3"><input v-model="selectedInventoryTargetIds" class="size-5 accent-teal-600" type="checkbox" :value="row.id" :disabled="row.balance <= 0" :aria-label="`选择库存 ${row.itemNo} ${row.specification}`"></td>
                  <td data-label="客户" class="px-2 py-3 font-semibold">{{ row.customer }}<div class="mt-1 text-[10px] font-normal text-teal-700">{{ (row.businessKinds || ['LEGACY']).map(kind => inventoryKindLabels[kind]).join(' / ') }}</div></td>
                  <td data-label="合同号" class="px-2 py-3"><div class="truncate font-mono font-semibold" :title="row.poNumber">{{ row.poNumber || '—' }}</div><div v-if="customerPoForLine(row.orderLineId || '')" class="mt-1 break-all text-[10px] text-teal-700">客户 PO {{ customerPoForLine(row.orderLineId || '') }}</div></td><td data-label="货号" class="px-2 py-3"><div class="truncate font-mono font-semibold" :title="row.itemNo">{{ row.itemNo }}</div></td>
                  <td data-label="纸品类型 / 纸质 / 规格" class="px-2 py-3"><div class="break-words font-semibold">{{ row.packagingType }} · {{ row.paperQuality }}</div><div class="mt-1 break-words text-slate-500">{{ row.specification }}</div>
                    <details v-if="inventoryOrderLines.get(row.orderLineId || '')?.process_note" class="mt-1 text-xs"><summary class="cursor-pointer text-teal-700">纸品明细</summary><p class="mt-1 whitespace-pre-wrap break-words">工艺备注 · {{ inventoryOrderLines.get(row.orderLineId || '')?.process_note }}</p></details>
                  </td>
                  <td data-label="仓位" class="break-words px-2 py-3">{{ row.location }}</td>
                  <td data-label="累计入库" class="px-2 py-3 text-right tabular-nums text-sm whitespace-nowrap">{{ inventoryQuantity(row.money?.inbound_quantity) }} <span class="text-[10px] text-slate-400">{{ row.unit }}</span></td>
                  <td data-label="累计出库" class="px-2 py-3 text-right tabular-nums text-sm whitespace-nowrap">{{ inventoryQuantity(row.money?.outbound_quantity) }} <span class="text-[10px] text-slate-400">{{ row.unit }}</span></td>
                  <td data-label="当前结余" :data-yl-help="row.id === inventoryBalances[0]?.id ? 'carton.inventory.balance' : undefined" class="bg-teal-50/40 px-2 py-3 text-right"><div class="whitespace-nowrap text-base font-bold tabular-nums text-teal-800">{{ inventoryQuantity(String(row.balance)) }} <span class="text-xs font-normal">{{ row.unit }}</span></div><div v-if="showInventoryMoney" class="mt-1 break-words text-[11px] text-slate-600" :title="unitCostLabel(row.money)">{{ moneyLabel(row.money) }}</div><div v-for="issue in row.money?.pricing_sources" :key="issue.movement_id" class="mt-1"><button v-if="issue.receipt_line_id" type="button" class="text-xs font-semibold text-teal-800 underline" :disabled="!apiConnected" @click="openPriceCorrection(issue.receipt_line_id)">{{ issue.document_no }} · 核价 / 改价</button><button v-else-if="issue.source_type === 'HISTORY_INVENTORY' && canManageClosingPrices" type="button" class="text-xs font-semibold text-teal-800 underline" :disabled="!apiConnected" @click="openPriceConfirmation(issue)">{{ issue.document_no }} · 期初库存补价</button></div><div v-for="note in inventoryQuantityNotes(row.money)" :key="note" class="mt-1 text-[11px] leading-4 text-slate-500">{{ note }}</div></td>
                  <td data-label="到货情况" class="px-2 py-3"><CartonInventoryProgress :factory-id="selectedFactoryId" :sources="row.sourceRequests" :balance="row.balance" :unit="row.unit" :formal="Boolean(row.orderLineId)" :line="inventoryOrderLines.get(row.orderLineId || '')" /></td>
<td data-label="操作" class="px-2 py-3"><div class="flex justify-end gap-2"><button type="button" :aria-label="`出库 ${row.id}`" :disabled="!apiConnected || row.balance <= 0" class="h-8 whitespace-nowrap rounded-md bg-teal-700 px-2 text-xs font-bold text-white disabled:opacity-40" @click="openInventoryOperation(row.id, false, $event)">出库</button><button type="button" :aria-label="`调仓 ${row.id}`" :disabled="!apiConnected || row.balance <= 0 || !authStore.can('carton_procurement:inventory_write')" class="h-8 whitespace-nowrap rounded-md border border-teal-200 px-2 text-xs font-bold text-teal-700 hover:bg-teal-50 disabled:opacity-40" @click="openInventoryRelocation(row, $event)">调仓</button></div></td>
                </tr>
                <tr v-if="inventoryBalances.length === 0"><td colspan="11" class="px-2 py-12 text-center text-slate-400">{{ inventoryReadPending ? '正在读取实时库存…' : pageReadErrors['实时库存'] ? '库存读取失败，请重试' : '没有符合当前筛选条件的实时结存' }}</td></tr>
              </tbody>
            </table>
          </div>
        </div>
        <div v-if="activeTab === 'inventory-movements'" class="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
          <div class="border-b border-slate-200 px-4 py-3">
            <div class="flex flex-wrap items-start justify-between gap-3">
              <div><h2 class="font-bold text-slate-950">逐笔交易流水</h2><p class="mt-1 text-[11px] text-slate-500">本表追踪库存数量与成本变化；提交、追加、退单和修改请在操作日志中追溯。</p></div>
              <label class="ml-auto inline-flex items-center gap-2 text-xs text-slate-600"><input v-model="showInventoryMoney" type="checkbox" class="accent-teal-700">显示金额</label>
            </div>
            <CartonFilterBar label="库存流水筛选" class="mt-3 rounded-lg" :active-more="[!!inventoryMovementDateRange.start || !!inventoryMovementDateRange.end]">
              <label>客户<select v-model="selectedCustomer" aria-label="客户筛选" class="h-9 rounded-lg border bg-white px-3 text-xs"><option v-for="customer in customerFilterOptions" :key="customer" :value="customer">{{ customer }}</option></select></label>
              <label class="space-y-1"><span class="block text-[10px] font-bold text-slate-500">流水类型</span><select v-model="inventoryMovementFilter" aria-label="库存流水类型" class="h-9 rounded-lg border border-slate-200 bg-white px-3 text-[11px]"><option value="ALL">全部</option><option value="INBOUND">入库</option><option value="OUTBOUND">出库</option><option value="ADJUSTMENT">调整</option><option value="REVERSAL">冲销</option></select></label>
              <template #more>
                <div class="carton-filter-field"><span class="block text-[10px] font-bold text-slate-500">记账时间</span><DateRangeFilter v-model="inventoryMovementDateRange" label="库存流水记账时间范围" /></div>
              </template>
              <template #actions>
                <button type="button" aria-label="清空筛选" @click="clearMovementFilters">清空筛选</button>
              </template>
              <template #footer><p class="w-full text-xs text-slate-500">按客户、合同或货号、流水类型和记账时间查询；仓位及最近入库日期筛选仅用于实时库存。</p></template>
            </CartonFilterBar>
          </div>
          <div class="overflow-x-auto carton-table-wrap">
            <table class="min-w-[1380px] w-full text-left carton-table-fit">
              <thead class="bg-slate-50 text-[10px] font-bold text-slate-500"><tr><th class="px-4 py-3">记账时间</th><th class="px-4 py-3">业务单据号</th><th class="px-4 py-3">客户 / PO</th><th class="px-4 py-3">货号</th><th class="px-4 py-3">纸品类型</th><th class="px-4 py-3">纸质</th><th class="px-4 py-3">类型</th><th class="px-4 py-3 text-right">变动数量</th><th v-if="showInventoryMoney" class="px-4 py-3 text-right">成本金额 / 单位成本</th><th class="px-4 py-3 text-right">结存</th><th class="px-4 py-3">仓位</th><th class="px-4 py-3">经手人</th><th class="px-4 py-3">操作</th></tr></thead>
              <tbody class="divide-y divide-slate-100">
                <tr v-for="row in visibleMovements" :key="row.id" class="hover:bg-slate-50/80">
                  <td data-label="记账时间" class="whitespace-nowrap px-4 py-3"><time class="font-semibold" :title="`流水号：${row.id}`">{{ row.date }}</time><p v-if="row.returnDateBasis" class="mt-1 text-[10px] text-slate-500">{{ row.returnDate ? `实际退货 ${row.returnDate}` : '历史退货实际日期待核实' }}</p></td>
                  <td data-label="业务单据号" class="px-4 py-3"><div class="font-mono font-semibold">{{ row.documentNo }}</div><div class="mt-0.5 text-[10px] text-slate-500">{{ row.source }}</div></td>
                  <td data-label="客户 / PO" class="px-4 py-3"><div class="font-semibold">{{ row.customer }}</div><div class="mt-0.5 text-[10px] text-slate-500">{{ row.poNumber }}</div></td>
                  <td data-label="货号" class="px-4 py-3 font-mono font-semibold">{{ row.itemNo }}</td>
                  <td data-label="纸品类型" class="px-4 py-3"><div class="font-semibold">{{ row.packagingType }}</div><div class="text-[10px] text-slate-500">{{ row.specification }}</div></td>
                  <td data-label="纸质" class="px-4 py-3 font-semibold text-teal-700">{{ row.paperQuality }}</td>
                  <td data-label="类型" class="px-4 py-3"><span class="rounded-full px-2 py-0.5 text-[10px] font-bold ring-1 ring-inset" :class="row.movementType === '入库' ? toneClass('green') : row.movementType === '出库' ? toneClass('blue') : toneClass('amber')">{{ row.movementType }}</span></td>
                  <td data-label="变动数量" class="px-4 py-3 text-right font-bold tabular-nums" :class="row.quantity < 0 ? 'text-red-600' : 'text-emerald-700'">{{ row.quantity > 0 ? '+' : '' }}{{ row.quantity }}</td>
                  <td data-label="成本金额 / 单位成本" v-if="showInventoryMoney" class="whitespace-nowrap px-4 py-3 text-right"><div class="font-semibold tabular-nums">{{ moneyLabel(row.money) }}</div><div class="mt-1 text-[10px] text-slate-500">{{ unitCostLabel(row.money) }}</div></td>
                  <td data-label="结存" class="px-4 py-3 text-right font-bold tabular-nums">{{ row.balance }}</td>
                  <td data-label="仓位" class="px-4 py-3">{{ row.location }}</td><td data-label="经手人" class="px-4 py-3">{{ row.operator }}</td>
                  <td data-label="操作" class="px-4 py-3"><button v-if="movementCanReverse(row)" type="button" class="h-8 rounded-lg border border-red-200 bg-white px-3 text-[10px] font-bold text-red-700 hover:bg-red-50" @click="openInventoryReversal(row)">冲销</button><span v-else-if="row.isReversed" class="text-[10px] font-bold text-slate-400">已冲销</span><span v-else class="text-[10px] text-slate-300">—</span></td>
                </tr>
                <tr v-if="movementHistoryLoading"><td data-label="记账时间" :colspan="showInventoryMoney ? 13 : 12" class="px-4 py-12 text-center text-slate-500">正在查询库存流水…</td></tr>
                <tr v-else-if="movementHistoryError"><td data-label="记账时间" :colspan="showInventoryMoney ? 13 : 12" class="px-4 py-8 text-center text-red-700" role="alert">库存流水查询失败：{{ movementHistoryError }} <button type="button" class="ml-2 rounded border px-3 py-1" @click="reloadMovementHistory">重试</button></td></tr>
                <tr v-else-if="visibleMovements.length === 0"><td data-label="记账时间" :colspan="showInventoryMoney ? 13 : 12" class="px-4 py-12 text-center text-slate-400">没有符合当前筛选条件的库存流水</td></tr>
              </tbody>
            </table>
          </div>
          <nav aria-label="库存流水分页" class="flex items-center justify-end gap-3 border-t px-4 py-3 text-xs"><span>共 {{ movementHistoryTotal }} 笔 · 第 {{ movementPage }} / {{ movementPageCount }} 页 · 每页 {{ movementPageSize }} 笔 · 北京时间</span><button type="button" :disabled="movementHistoryLoading || movementPage <= 1" class="rounded border px-3 py-1 disabled:opacity-40" @click="movementPage--">上一页</button><button type="button" :disabled="movementHistoryLoading || movementPage >= movementPageCount" class="rounded border px-3 py-1 disabled:opacity-40" @click="movementPage++">下一页</button></nav>
        </div>
        </template>
      </section>

      <CartonInventorySummary v-else-if="activeTab === 'inventory-summary'" @context="assistantInventoryScope = $event" @selected="selectAssistantCarton" :factory-id="selectedFactoryId" :customers="customerRecords" :search="globalSearch" :refresh-key="inventoryReportRefreshKey" :connected="apiConnected" @clear-search="globalSearch = ''" @inventory="setActiveTab('inventory')" @closing="setActiveTab('closing')" />

      <section v-else-if="activeTab === 'closing'" class="space-y-4">
        <nav aria-label="月结对账子页面" class="flex flex-wrap gap-2 rounded-xl border bg-white p-2 text-xs">
          <button v-for="tab in closingNavigation" :key="tab.id" type="button" :aria-pressed="closingView === tab.id"
            class="min-h-9 rounded-md px-3 font-semibold" :class="closingView === tab.id ? 'bg-teal-700 text-white' : 'hover:bg-slate-100'"
            @click="selectClosingView(tab.id)">{{ tab.label }}</button>
          <button type="button" :aria-pressed="closingView === 'INVENTORY'" class="ml-auto min-h-9 rounded-md border px-3 text-slate-700" @click="selectClosingView('INVENTORY')">仓库内部 · 库存成本月结</button>
        </nav>
        <CartonSettlementOverview v-if="closingView === 'OVERVIEW'" :factory-id="selectedFactoryId" :viewer-key="specialViewerKey" :money-reference="moneyReference"
          v-model:period="monthlyPeriod" v-model:currency="monthlyCurrency" v-model:search="monthlySearch" :refresh-key="inventoryReportRefreshKey"
          :read-only="!apiConnected" @open-price="openPriceCorrection" @open-receipt="openMonthlyReceipt" @open-return="openMonthlyReturn" />
        <CartonSupplierReturns v-if="closingView === 'RETURNS'" :factory-id="selectedFactoryId" internal :viewer-key="specialViewerKey"
          v-model:search="returnSearch" :source-id="monthlyReturnSource?.id" :refund-id="monthlyReturnSource?.refundId"
          @close-source="monthlyReturnSource = null" />
        <button v-if="closingView === 'PAYABLES'" type="button" class="carton-workspace-button" @click="selectClosingView('OVERVIEW')">返回本月对账</button>
        <CartonPayables :read-only="!apiConnected" ref="payablesRef" v-if="closingView === 'PAYABLES'" :factory-id="selectedFactoryId" internal :viewer-key="specialViewerKey" v-model:search="payablesSearch" />
        <template v-if="closingView === 'INVENTORY'">
        <div v-if="exceptionRecords.some(row => row.category === 'STOCKTAKE_REVIEW' && ['OPEN', 'IN_PROGRESS'].includes(row.status) && (!closingQueryPeriod || row.created_at.startsWith(closingQueryPeriod)))" class="rounded-lg border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
          <div class="flex flex-wrap items-center justify-between gap-2"><strong>{{ closingQueryPeriod || '全部月份' }}盘点差异待抽查 / 复核</strong><button type="button" class="underline" @click="setActiveTab('exceptions')">去异常处理填写结论</button></div>
          <p v-for="row in exceptionRecords.filter(item => item.category === 'STOCKTAKE_REVIEW' && ['OPEN', 'IN_PROGRESS'].includes(item.status) && (!closingQueryPeriod || item.created_at.startsWith(closingQueryPeriod)))" :key="row.id" class="mt-2 text-xs">{{ row.created_at.slice(0, 10) }} · {{ row.customer_name }} · {{ row.contract_no }} · {{ row.item_no }} · {{ row.description }}</p>
        </div>
        <CartonFilterBar label="月结记录筛选">
          <label>客户<select v-model="selectedCustomer" aria-label="客户筛选" class="h-9 rounded-lg border bg-white px-3 text-xs"><option v-for="customer in customerFilterOptions" :key="customer" :value="customer">{{ customer }}</option></select></label>
          <label>查询月份 <input v-model="closingQueryPeriod" aria-label="月结查询月份" type="month" class="h-9 rounded-lg border px-3"></label>
          <label >状态<select v-model="closingStatusFilter" aria-label="月结状态筛选" class="h-9 rounded-lg border px-3"><option value="ALL">全部状态</option><option value="OPEN">待处理</option><option value="LOCKED">已锁账</option></select></label>
          <template #actions>
            <button type="button" @click="closingQueryPeriod = ''; closingStatusFilter = 'ALL'; selectedCustomer = '全部客户'; globalSearch = ''">清空筛选</button>
          </template>
          <template #footer><span class="text-slate-500">{{ closingQueryPeriod || '全部月份' }} · 查询不会生成或修改月结</span></template>
        </CartonFilterBar>
        <div class="grid gap-4 xl:grid-cols-[1fr_380px]">
          <article class="rounded-xl border border-violet-200 bg-violet-50 p-4 shadow-sm"><div class="flex items-center gap-2 font-bold text-violet-950"><FileSpreadsheet class="size-4" />期间库存月结核对页</div><p class="mt-1 text-[11px] leading-5 text-violet-800">回答“某客户在选定期间的期初、入库、出库、调整和期末是否对平”。此页核对库存账；供应商送货账单需另行逐笔核对。当月可以核对确认并继续收发货；月份结束、数据核对完成后，再由主管最终锁账。</p></article>
          <article class="rounded-xl border border-slate-200 bg-white p-4 shadow-sm"><div class="text-[11px] font-bold text-slate-900">与库存页面的区别</div><p class="mt-1 text-[11px] text-slate-500">要看当前余量、仓位或某一笔收发来源，应返回实时库存台账。</p><button type="button" class="mt-3 text-[11px] font-bold text-teal-700" @click="setActiveTab('inventory')">去实时库存台账 →</button></article>
        </div>
        <div class="grid gap-3 md:grid-cols-3">
          <article class="rounded-xl border border-slate-200 bg-white p-4 shadow-sm"><div class="text-[11px] text-slate-500">月结期间</div><div class="mt-2 flex flex-wrap items-center gap-2"><input v-model="closingPeriod" aria-label="月结期间" type="month" class="h-9 rounded-lg border border-slate-200 bg-white px-3 text-[13px] font-bold outline-none focus:border-teal-500"><button type="button" :disabled="Boolean(closingBusyId) || !apiConnected || !canManageClosingPrices || !closingPeriod" :title="!apiConnected ? '后端未连接' : !canManageClosingPrices ? '需要月结管理权限' : '按月份生成或更新草稿'" class="h-9 rounded-lg bg-teal-700 px-3 text-[11px] font-bold text-white disabled:cursor-not-allowed disabled:opacity-50" @click="generateClosingSnapshot">{{ closingBusyId === 'generate' ? '生成中…' : '生成月结草稿' }}</button></div><div class="mt-1 text-[10px] text-slate-400">按所选月份形成快照，生成或更新草稿后需重新核对；已锁账客户不受影响</div></article>
          <article aria-label="库存月结记录统计" class="rounded-xl border border-slate-200 bg-white p-4 shadow-sm"><div class="text-[11px] text-slate-500">月结记录</div><div class="mt-2 text-2xl font-bold">{{ visibleClosings.length }} 份</div><div class="mt-1 text-[10px] text-slate-400">按月份、客户及币种分别统计</div></article>
          <article aria-label="库存月结待处理统计" class="rounded-xl border border-amber-200 bg-amber-50 p-4 shadow-sm"><div class="text-[11px] font-bold text-amber-800">待处理记录</div><div class="mt-2 text-2xl font-bold text-amber-900">{{ visibleClosings.filter((row) => row.status !== '已锁账').length }} 份</div><div class="mt-1 text-[10px] text-amber-700">草稿、待核对或已核对确认的月结记录</div></article>
        </div>
        <div class="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
          <div class="border-b border-slate-200 px-4 py-3"><h2 class="font-bold text-slate-950">客户月结汇总快照</h2><p class="mt-1 text-[11px] text-slate-500">期末 = 期初 + 入库 − 出库 + 调整；库存金额按移动加权成本计算。缺价或计价异常处理后才能确认、锁账。</p></div>
          <div class="overflow-x-auto carton-table-wrap">
            <table class="min-w-[1220px] w-full text-left carton-table-fit">
              <thead class="bg-slate-50 text-[10px] font-bold text-slate-500"><tr><th class="px-4 py-3">客户</th><th class="px-4 py-3">期间</th><th class="px-4 py-3 text-right">期初</th><th class="px-4 py-3 text-right">入库</th><th class="px-4 py-3 text-right">出库</th><th class="px-4 py-3 text-right">调整</th><th class="px-4 py-3 text-right">期末</th><th class="px-4 py-3 text-right">期末金额</th><th class="px-4 py-3">对账状态</th><th class="px-4 py-3">操作</th></tr></thead>
              <tbody class="divide-y divide-slate-100">
                <tr v-for="row in visibleClosings" :key="row.id" class="hover:bg-slate-50/80">
                  <td data-label="客户" class="px-4 py-3 font-bold">{{ row.customer }}</td><td data-label="期间" class="px-4 py-3">{{ row.period }}</td><td data-label="期初" class="px-4 py-3 text-right tabular-nums"><span class="whitespace-pre-line">{{ closingQuantityText(row.id, 'opening_quantity') }}</span></td><td data-label="入库" class="px-4 py-3 text-right text-emerald-700 tabular-nums"><span class="whitespace-pre-line">{{ closingQuantityText(row.id, 'inbound_quantity') }}</span></td><td data-label="出库" class="px-4 py-3 text-right text-blue-700 tabular-nums"><span class="whitespace-pre-line">{{ closingQuantityText(row.id, 'outbound_quantity') }}</span></td><td data-label="调整" class="px-4 py-3 text-right tabular-nums"><span class="whitespace-pre-line">{{ closingQuantityText(row.id, 'adjustment_quantity') }}</span></td><td data-label="期末" class="px-4 py-3 text-right text-[14px] font-bold tabular-nums"><span class="whitespace-pre-line">{{ closingQuantityText(row.id, 'ending_quantity') }}</span></td><td data-label="期末金额" class="px-4 py-3 text-right"><div class="font-semibold tabular-nums">{{ formatMoney(row.endingAmount, row.currency) }}</div><p v-if="moneyReference(row.endingAmount, row.currency)" class="mt-1 text-xs text-teal-700">{{ moneyReference(row.endingAmount, row.currency) }}</p><div class="mt-0.5 text-[9px] font-bold text-slate-400">{{ row.currency }}</div><div v-if="closingRecord(row.id)?.pricing_issues?.length" class="mt-1 text-xs font-semibold text-amber-700">暂估金额 · 待核价</div></td><td data-label="对账状态" class="px-4 py-3"><span class="rounded-full px-2 py-0.5 text-[10px] font-bold ring-1 ring-inset" :class="toneClass(row.tone)">{{ row.status }}</span></td><td data-label="操作" class="px-4 py-3"><button type="button" :disabled="closingButtonDisabled(row.id)" :title="closingButtonHint(row.id)" class="h-8 rounded-lg border border-teal-200 bg-white px-3 text-[11px] font-bold text-teal-700 disabled:cursor-not-allowed disabled:border-slate-200 disabled:text-slate-400" @click="advanceClosing(row.id)">{{ closingBusyId === row.id ? '处理中…' : closingButtonLabel(row.id) }}</button><button v-if="closingRecord(row.id)?.status === 'LOCKED' && canFinalizeClosing" type="button" :disabled="Boolean(closingBusyId)" class="ml-2 h-8 rounded-lg border border-amber-300 px-3 text-xs font-bold text-amber-800" @click="openClosingDecision(closingRecord(row.id)!, 'UNLOCK')">解锁重核</button><p class="mt-1 max-w-52 text-[10px] text-slate-500">{{ closingButtonHint(row.id) }}</p></td>
                </tr>
                <tr v-if="visibleClosings.length === 0"><td colspan="10" class="px-4 py-12 text-center text-slate-400">没有符合当前筛选条件的月结记录；可先选择期间生成草稿</td></tr>
              </tbody>
            </table>
          </div>
          <div class="border-t border-slate-200 px-4 py-3"><p class="text-[11px] text-slate-500">核对流程：草稿 → 待核对 → 核对确认，期间可以正常收发货。月份结束后由主管最终锁账；误锁需填写原因解锁，并重新核对。</p></div>
        </div>
        <div v-for="closing in closingRecords.filter((row) => visibleClosings.some((visible) => visible.id === row.id) && row.status !== 'LOCKED' && row.pricing_issues?.length)" :key="`pricing-${closing.id}`" class="rounded-xl border border-amber-200 bg-amber-50 p-4">
          <h3 class="text-sm font-bold text-amber-900">{{ closing.customer_name }} · {{ closing.period }} · {{ closing.currency }} 待核价</h3>
          <p class="mt-1 text-xs text-amber-800">以下记录会影响库存金额，处理完成前不能确认或锁账。补价将保留原始记录，并重新核对相关月结。</p>
          <div v-for="issue in closing.pricing_issues" :key="issue.movement_id + issue.message" class="mt-3 flex flex-wrap items-center justify-between gap-3 rounded-lg bg-white p-3 text-xs">
            <div><div class="font-semibold">{{ issue.document_no }} · {{ issue.item_no }} · {{ issue.packaging_type }}</div><div class="mt-1 text-slate-500">{{ issue.occurred_at.slice(0, 10) }} · {{ issue.message }}</div></div>
            <button v-if="issue.can_price && issue.receipt_line_id" type="button" :disabled="!apiConnected" class="h-8 rounded-lg border px-3 font-semibold disabled:opacity-40" @click="openPriceCorrection(issue.receipt_line_id)">核价 / 改价</button>
            <button v-else-if="issue.can_price && issue.source_type === 'HISTORY_INVENTORY'" type="button" :disabled="!apiConnected || !canManageClosingPrices" class="h-8 rounded-lg border border-amber-300 px-3 font-semibold text-amber-800 disabled:opacity-40" @click="openPriceConfirmation(issue)">期初库存补价</button>
          </div>
        </div>
        </template>
      </section>

      <section v-else-if="activeTab === 'exceptions'" class="space-y-4">
        <CartonFilterBar label="异常筛选" :active-more="[exceptionOwner, exceptionSort !== 'DEFAULT']">
          <label>客户<select v-model="selectedCustomer" aria-label="客户筛选" class="h-9 rounded-lg border bg-white px-3 text-xs"><option v-for="customer in customerFilterOptions" :key="customer" :value="customer">{{ customer }}</option></select></label>
          <label >状态<select v-model="exceptionStatusFilter" aria-label="异常状态筛选" class="h-9 rounded-lg border px-3"><option value="OPEN">待处理 / 处理中</option><option value="ALL">全部状态</option><option>待处理</option><option>处理中</option><option>已解决</option><option>已关闭</option></select></label>
          <label >类型<select v-model="exceptionTypeFilter" aria-label="异常类型筛选" class="h-9 rounded-lg border px-3"><option value="ALL">全部类型</option><option v-for="type in exceptionTypeOptions" :key="type">{{ type }}</option></select></label>
          <template #more>
            <label >责任部门<select v-model="exceptionOwner" aria-label="异常责任部门筛选" class="h-9 rounded-lg border px-3"><option value="">全部责任部门</option><option v-for="owner in exceptionOwners" :key="owner">{{ owner }}</option></select></label>
            <label >排序<select v-model="exceptionSort" aria-label="异常排序" class="h-9 rounded-lg border px-3"><option value="DEFAULT">原顺序</option><option value="OPEN_FIRST">未关闭优先</option><option value="OLDEST">最早创建优先</option><option value="LATEST">最近创建优先</option></select></label>
          </template>
          <template #actions>
            <button type="button" @click="exceptionSort = 'DEFAULT'; exceptionStatusFilter = 'OPEN'; exceptionTypeFilter = 'ALL'; exceptionOwner = ''; selectedCustomer = '全部客户'; globalSearch = ''">清空筛选</button>
          </template>
        </CartonFilterBar>
        <div class="rounded-xl border border-blue-200 bg-blue-50 p-4 text-xs leading-5 text-blue-800">
          <div class="font-bold text-blue-950">先核对原单，再记录处理结论</div>
          <p class="mt-1">这里记录异常的跟进状态。下单、收料和库存更正请到对应业务单据办理。盘点差异由有主管调整权限的人员填写复核结论。</p>
        </div>
        <div class="grid gap-3 md:grid-cols-3"><article class="rounded-xl border border-red-200 bg-red-50 p-4"><div class="text-[11px] font-bold text-red-800">高优先级</div><div class="mt-2 text-2xl font-bold text-red-900">{{ visibleExceptions.filter((row) => row.tone === 'red' && row.status !== '已关闭').length }}</div></article><article class="rounded-xl border border-amber-200 bg-amber-50 p-4"><div class="text-[11px] font-bold text-amber-800">待处理 / 处理中</div><div class="mt-2 text-2xl font-bold text-amber-900">{{ visibleExceptions.filter((row) => row.status === '待处理' || row.status === '处理中').length }}</div></article><article class="rounded-xl border border-slate-200 bg-white p-4"><div class="text-[11px] font-bold text-slate-600">已解决 / 已关闭</div><div class="mt-2 text-2xl font-bold text-slate-900">{{ visibleExceptions.filter((row) => row.status === '已解决' || row.status === '已关闭').length }}</div></article></div>
        <div class="rounded-xl border border-slate-200 bg-white p-3 space-y-2">
          <label class="flex items-center gap-2 text-xs font-semibold"><input type="checkbox" aria-label="全选当前筛选异常" :checked="allVisibleExceptionsSelected" :indeterminate="someVisibleExceptionsSelected && !allVisibleExceptionsSelected" :disabled="!visibleExceptions.length" class="size-4 accent-teal-600" @change="selectVisibleExceptions(($event.target as HTMLInputElement).checked)">全选当前筛选异常（{{ visibleExceptions.length }} 条）</label>
          <div v-if="canManageExceptions" class="flex flex-wrap items-center gap-2">
            <input v-model="bulkExceptionNote" aria-label="批量异常处理说明" placeholder="处理说明（盘点差异结论必填）" maxlength="4000" class="h-9 min-w-0 flex-1 basis-52 rounded-lg border px-3 text-xs" :disabled="Boolean(exceptionBusyId)">
            <button v-for="status in (['OPEN', 'IN_PROGRESS', 'RESOLVED'] as const)" :key="status" type="button" :disabled="!canBulkAdvanceExceptions(status)" class="h-9 rounded-lg border border-teal-200 px-3 text-xs font-semibold text-teal-700 disabled:opacity-40" @click="bulkAdvanceExceptions(status)">批量{{ exceptionActionLabel(status) }}</button>
          </div>
          <p v-else-if="apiConnected" class="text-xs text-slate-600">查看原单和处理记录。更新状态需要本厂区异常处理权限。</p>
          <p v-if="selectedExceptionNos.length > 500" class="text-xs text-amber-700">单次最多处理 500 条，请在“查看已选”中减少选择。</p>
          <CartonSelectionSummary :rows="selectedExceptions.map(row => ({ id: row.id, label: `${row.customer} · ${row.id} · ${row.title}` }))" :visible-ids="visibleExceptions.map(row => row.id)" @clear="selectedExceptionNos = []" @remove="selectedExceptionNos = selectedExceptionNos.filter(id => id !== $event)" />
        </div>
        <div class="grid gap-3 xl:grid-cols-2">
          <article v-for="{ row, record, guide } in visibleExceptionCards" :key="row.id" class="min-w-0 rounded-xl border p-4 shadow-sm" :class="[toneClass(row.tone, 'surface'), selectedExceptionNos.includes(row.id) ? 'ring-2 ring-teal-500' : '']">
            <div class="flex items-start gap-3">
              <input v-model="selectedExceptionNos" type="checkbox" :value="row.id" :aria-label="`选择异常 ${row.id}`" class="mt-2 size-4 shrink-0 accent-teal-600">
              <span class="mt-0.5 hidden size-9 shrink-0 items-center justify-center rounded-lg bg-white/80 sm:flex"><AlertTriangle class="size-4" /></span>
              <div class="min-w-0 flex-1">
                <div class="flex flex-wrap items-center gap-2">
                  <span class="break-all text-[10px] font-bold">{{ row.id }}</span>
                  <span class="rounded-full bg-white/70 px-2 py-0.5 text-[10px] font-bold">{{ row.type }}</span>
                  <span class="ml-auto rounded-full bg-white/70 px-2 py-0.5 text-[10px] font-bold">{{ row.status }}</span>
                </div>
                <h2 class="mt-2 break-words text-sm font-bold">{{ row.title }}</h2>
                <p class="mt-1 whitespace-pre-line break-words text-xs">{{ row.detail }}</p>
                <div class="mt-3 flex flex-wrap gap-x-4 gap-y-1 text-[11px] font-semibold">
                  <span>客户 {{ row.customer }}</span><span>责任部门 {{ row.owner || '待确认' }}</span><span>{{ row.deadline }}</span>
                </div>
                <template v-if="record && guide">
                  <div class="mt-3 space-y-2 border-t border-current/10 pt-3 text-xs leading-5">
                    <div class="flex flex-wrap items-center gap-2">
                      <span class="font-semibold">来源 {{ guide.label }}</span>
                      <button v-if="guide.action" type="button" :disabled="!apiConnected || record.source_type === 'ORDER' && Boolean(exceptionOrderLookup)"
                        class="min-h-8 rounded-lg border border-current/20 bg-white/80 px-3 py-1 font-semibold text-teal-800 disabled:opacity-40"
                        @click="openExceptionSource(record, $event)">{{ exceptionOrderLookup === record.id ? '正在定位…' : guide.action }}</button>
                    </div>
                    <p>{{ guide.guidance }}</p>
                    <p v-if="record.resolution_note" class="whitespace-pre-line break-words"><strong>已记录结论</strong> {{ record.resolution_note }}</p>
                  </div>
                  <div v-if="canManageExceptions && (record.category !== 'STOCKTAKE_REVIEW' || canReviewStocktakeException())" class="mt-3 flex flex-col gap-2 sm:flex-row">
                    <input v-model="resolutionNotes[record.id]" :aria-label="`${row.id} 处理说明`" maxlength="4000"
                      :placeholder="record.category === 'STOCKTAKE_REVIEW' ? '主管抽查 / 复核结论（解决时必填）' : '处理说明（选填）'"
                      class="h-9 min-w-0 flex-1 rounded-lg border border-white/80 bg-white/80 px-3 text-xs text-slate-800 outline-none focus:border-teal-500">
                    <button type="button" :disabled="exceptionButtonDisabled(row.id)" class="h-9 rounded-lg bg-white px-3 text-xs font-bold text-teal-700 shadow-sm disabled:cursor-not-allowed disabled:text-slate-400"
                      @click="advanceException(row.id)">{{ exceptionBusyId === record.id ? '处理中…' : exceptionActionLabel(record.status) }}</button>
                  </div>
                </template>
              </div>
            </div>
          </article>
          <div v-if="visibleExceptions.length === 0" class="col-span-full rounded-xl border border-slate-200 bg-white py-16 text-center text-slate-400">没有符合当前筛选条件的异常</div>
        </div>
        <CartonExceptionDeliverySource v-if="exceptionDeliverySource" :key="exceptionDeliverySource.id" :exception="exceptionDeliverySource"
          @close="exceptionDeliverySource = null" @close-auto-focus="restoreExceptionSourceFocus" />
      </section>

      <section v-else-if="activeTab === 'audit'" class="space-y-4">
        <div class="rounded-xl border border-violet-200 bg-violet-50 p-4"><div class="flex items-center gap-2 font-bold text-violet-950"><GitBranch class="size-4" />统一操作日志</div><p class="mt-1 text-[11px] leading-5 text-violet-800">发送供应商、追加、退单、修改、收料和出入库均写入同一份不可变日志，统一记录时间、操作人、操作、业务对象和关键变更。</p></div>
        <CartonFilterBar label="操作日志筛选" :active-more="[auditDateFrom, auditDateTo, auditSort !== 'DESC']">
          <label class="space-y-1"><span class="block text-[10px] font-bold text-slate-500">操作人</span><select v-model="auditActorFilter" aria-label="操作日志操作人" class="h-9 min-w-36 rounded-lg border border-slate-200 bg-white px-3 text-[11px]"><option value="ALL">全部操作人</option><option v-for="actor in auditActorOptions" :key="actor.id" :value="actor.id">{{ actor.name }}</option></select></label>
          <label class="space-y-1"><span class="block text-[10px] font-bold text-slate-500">操作</span><select v-model="auditEventFilter" aria-label="操作日志操作" class="h-9 min-w-36 rounded-lg border border-slate-200 bg-white px-3 text-[11px]"><option value="ALL">全部操作</option><option v-for="eventType in auditEventOptions" :key="eventType" :value="eventType">{{ auditEventLabel(eventType) }}</option></select></label>
          <template #more>
            <label class="space-y-1"><span class="block text-[10px] font-bold text-slate-500">开始日期</span><input v-model="auditDateFrom" aria-label="操作日志开始日期" type="date" class="h-9 rounded-lg border border-slate-200 px-3 text-[11px]"></label>
            <label class="space-y-1"><span class="block text-[10px] font-bold text-slate-500">结束日期</span><input v-model="auditDateTo" aria-label="操作日志结束日期" type="date" class="h-9 rounded-lg border border-slate-200 px-3 text-[11px]"></label>
            <label >排序<select v-model="auditSort" aria-label="操作日志排序" class="h-9 rounded-lg border px-3 text-xs"><option value="DESC">最新操作优先</option><option value="ASC">最早操作优先</option></select></label>
          </template>
          <template #actions>
            <button type="button" aria-label="清空筛选" :disabled="!hasAuditFilters" @click="clearAuditFilters">清空筛选</button>
          </template>
          <template #toolbar>
            <span class="mr-auto rounded-lg bg-slate-100 px-3 py-2 text-[11px] font-bold text-slate-600">共 {{ auditTotal }} 条（本页 {{ visibleAuditRecords.length }} 条）</span>
            <button type="button" :disabled="auditLoading" @click="loadAuditPage">刷新日志</button>
          </template>
        </CartonFilterBar>
        <div class="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm"><div class="overflow-x-auto carton-table-wrap"><table class="min-w-[1120px] w-full text-left carton-table-fit"><thead class="bg-slate-50 text-[10px] font-bold text-slate-500"><tr><th class="px-4 py-3">时间</th><th class="px-4 py-3">操作人</th><th class="px-4 py-3">操作</th><th class="px-4 py-3">业务对象</th><th class="px-4 py-3">变更内容</th></tr></thead><tbody class="divide-y divide-slate-100"><tr v-for="row in visibleAuditRecords" :key="row.id" class="hover:bg-slate-50/80"><td data-label="时间" class="px-4 py-3"><div class="font-semibold">{{ row.created_at.replace('T', ' ').slice(0, 16) }}</div><div class="mt-0.5 font-mono text-[9px] text-slate-400">#{{ row.sequence }}</div></td><td data-label="操作人" class="px-4 py-3"><div class="font-semibold">{{ row.actor_name || row.actor_user_id }}</div><div class="mt-0.5 font-mono text-[9px] text-slate-400">{{ row.actor_user_id }}</div></td><td data-label="操作" class="px-4 py-3"><span class="rounded-full bg-violet-50 px-2 py-1 text-[10px] font-bold text-violet-700 ring-1 ring-inset ring-violet-200">{{ auditEventLabel(row.event_type) }}</span></td><td data-label="业务对象" class="px-4 py-3"><div class="font-semibold">{{ auditEntityLabel(row) }}</div><div class="text-[9px] text-slate-400">{{ row.entity_type }} · {{ row.entity_id }}</div></td><td data-label="变更内容" class="max-w-[480px] px-4 py-3 text-[11px] leading-5 text-slate-600"><details @toggle="expandAudit(row, $event)"><summary class="cursor-pointer font-semibold text-teal-700">查看变更内容</summary><p v-if="auditDetailBusy[row.id]" class="mt-2">正在读取…</p><p v-else-if="auditDetailErrors[row.id]" role="alert" class="mt-2 text-red-700">{{ auditDetailErrors[row.id] }}；收起后可重新展开重试。</p><p v-else-if="auditDetails[row.id]" class="mt-2 whitespace-pre-wrap">{{ auditDetailSummary(auditDetails[row.id]!.detail) }}</p></details></td></tr><tr v-if="!visibleAuditRecords.length"><td colspan="5" class="px-4 py-12 text-center text-slate-400">没有符合当前筛选条件的操作日志</td></tr></tbody></table></div></div>
        <p v-if="auditError" role="alert" class="rounded-lg bg-red-50 p-3 text-xs text-red-700">{{ auditError }}</p><p v-if="auditLoading" class="text-xs text-slate-500">正在查询操作日志…</p><div class="flex items-center justify-end gap-3 text-xs"><button type="button" :disabled="auditLoading || auditPage <= 1" class="rounded-lg border px-3 py-2 disabled:opacity-40" @click="auditPage--">上一页</button><span>第 {{ auditPage }} / {{ Math.max(1, Math.ceil(auditTotal / 50)) }} 页</span><button type="button" :disabled="auditLoading || auditPage * 50 >= auditTotal" class="rounded-lg border px-3 py-2 disabled:opacity-40" @click="auditPage++">下一页</button></div>
      </section>
    </div>

    <CartonOrderDetailDialog v-if="orderImportKind" :title="orderImportKind === 'HISTORY' ? '导入历史订单' : orderImportKind === 'REGULAR' ? '导入正单' : '导入样板／杂单需求'" :description="orderImportKind === 'HISTORY' ? '先下载对应模板填写，再选择文件核对。' : '可使用自己的 Excel，列顺序不限；选择文件后匹配字段、补齐资料并按整单导入。'" close-label="关闭订单导入" narrow @close="orderImportKind = ''" @close-auto-focus="restoreOrderImportFocus">
      <template v-if="orderImportKind === 'HISTORY'">
        <p class="text-sm leading-6 text-slate-600">适用于已下单的历史正单。导入后进入待收料，无需再次发送供应商。</p>
        <p class="text-xs leading-5 text-slate-500">模板按必填、按条件填写、选填排列；“填写示例”含多纸品、不同 PO 和不同历史批次，仅供参考，不会导入。</p>
        <a href="/templates/carton-history-order-import-template.xlsx?v=carton-history-guide-v4" download="纸箱历史订单导入模板.xlsx" class="inline-flex min-h-9 items-center gap-2 rounded-lg border px-3 text-xs font-semibold text-teal-700"><Download class="size-4" />下载历史订单模板</a>
        <button type="button" :disabled="!apiConnected || importingHistoryOrders" class="ml-2 inline-flex min-h-9 items-center gap-2 rounded-lg bg-teal-700 px-3 text-xs font-semibold text-white disabled:opacity-40" @click="triggerHistoryOrderImport"><Upload class="size-4" />选择历史订单文件</button>
      </template>
      <template v-else>
        <p class="text-xs leading-5 text-slate-500">模板必填项在前，按从左到右的顺序填写；“填写示例”提供{{ newImportMode === 'REGULAR' ? '直接填数量、装箱计算和配套纸卡' : '样板单、杂单和多纸品分组' }}示范，仅供参考，不会导入。</p>
        <p class="text-sm leading-6 text-slate-600">{{ newImportMode === 'REGULAR' ? '适用于新下的正单。导入后生成独立订单，再由仓库发送供应商。' : '适用于样板或杂单需求。导入后生成待确认订单，再沿现有流程办理下单。' }}缺资料的整单可留待补充，先导入其他完整订单。</p>
        <p class="text-xs leading-5 text-slate-500">参考模板已标明必填、选填及按条件必填。灰色演示行导入时自动跳过，不计入订单或数量；实际订单请从下一行填写。</p>
        <button type="button" :disabled="!apiConnected || !(newImportMode === 'REGULAR' ? canIssuePurchaseOrders : canCreateSpecial) || downloadingDemandTemplate" class="inline-flex min-h-9 items-center gap-2 rounded-lg border px-3 text-xs font-semibold text-teal-700 disabled:opacity-40" @click="downloadDemandTemplate"><Download class="size-4" />{{ downloadingDemandTemplate ? '下载中…' : newImportMode === 'REGULAR' ? '下载正单参考模板' : '新建需求模板' }}</button>
        <button type="button" :disabled="!apiConnected || !(newImportMode === 'REGULAR' ? canIssuePurchaseOrders : canCreateSpecial)" class="ml-2 inline-flex min-h-9 items-center gap-2 rounded-lg bg-teal-700 px-3 text-xs font-semibold text-white disabled:opacity-40" @click="chooseDemandFile"><Upload class="size-4" />{{ pendingNewImport ? '核对原导入结果' : '选择 Excel 文件' }}</button>
      </template>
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

    <CartonInspectionReviewDialog v-if="inspectionReview && canUndoScheduleImport" :factory-id="selectedFactoryId" :batch-id="inspectionReview.batchId"
      :rows="inspectionDialogRows"
      @close="closeInspectionReview()" @done="closeInspectionReview" />
    <DialogRoot :open="Boolean(candidateScheduleRow) && canReadRegularCarton" @update:open="open => { if (!open) candidateScheduleRow = null }">
      <DialogOverlay class="fixed inset-0 z-[70] bg-slate-950/40" />
      <DialogContent class="fixed left-1/2 top-1/2 z-[71] max-h-[85vh] w-[calc(100%-2rem)] max-w-lg -translate-x-1/2 -translate-y-1/2 overflow-auto rounded-2xl bg-white p-5 shadow-xl">
        <DialogTitle class="text-base font-bold text-slate-950">核对候选订单</DialogTitle>
        <DialogDescription class="mt-1 text-sm text-slate-600">{{ candidateScheduleRow?.reference }} · {{ candidateScheduleRow?.itemNo }}。请核对客户 PO、产品数量与原排期。</DialogDescription>
        <p v-if="candidateScheduleRow" class="mt-3 rounded-lg bg-slate-50 px-3 py-2 text-xs">原排期 PO {{ candidateScheduleRow.poNumbers || '未填' }} · SO {{ candidateScheduleRow.sourceReference || '未填' }} · 数量 {{ formatNumber(candidateScheduleRow.quantity) }} · 装箱 {{ candidateScheduleRow.cartonRule || '未填' }}</p>
        <ul v-if="candidateScheduleOrders.length" class="my-4 divide-y divide-slate-200 border-y border-slate-200">
          <li v-for="order in candidateScheduleOrders" :key="order.id" class="py-3 text-xs">
            <strong class="text-sm">{{ order.order_no }}</strong><p class="mt-1">客户 PO {{ order.customer_po || '未填' }} · 产品数量 {{ order.product_order_quantity ?? '未填' }}</p>
            <p class="mt-1 text-slate-600">{{ order.contract_no }} · {{ order.item_no }} · 客户交期 {{ order.customer_due_date || '未填' }}</p>
            <button type="button" class="mt-2 font-semibold text-teal-800 underline disabled:opacity-50" :disabled="!!candidateOrderLoading || !apiConnected" :aria-label="`查看候选订单 ${order.order_no} 明细`" @click="viewCandidateOrder(order)">{{ candidateOrderLoading === order.id ? '正在读取…' : '查看订单明细' }}</button>
          </li>
        </ul>
        <p v-else class="my-4 text-sm text-slate-600">当前排期资料不足，暂时无法定位候选订单，请核实原始 PO 或 SO。</p>
        <DialogClose as-child><button type="button" class="carton-workspace-button">关闭</button></DialogClose>
      </DialogContent>
    </DialogRoot>
    <DialogRoot :open="Boolean(scheduleMarkReview)" @update:open="open => { if (!open && !scheduleMarkBusy) scheduleMarkReview = null }">
      <DialogOverlay class="fixed inset-0 z-[70] bg-slate-950/40" />
      <DialogContent class="fixed left-1/2 top-1/2 z-[71] max-h-[90vh] w-[calc(100%-2rem)] max-w-xl -translate-x-1/2 -translate-y-1/2 overflow-auto rounded-2xl bg-white p-6 shadow-xl" @interact-outside.prevent @escape-key-down="event => { if (scheduleMarkBusy) event.preventDefault() }">
        <DialogTitle class="text-base font-bold text-slate-950">复核已下单需求</DialogTitle>
        <DialogDescription class="mt-2 text-sm leading-6 text-slate-600">排期与原下单依据不同，或旧依据尚未核实。请核对原采购记录及供应商，再确认当前需求已下单或改为待下单。</DialogDescription>
        <div class="my-4 max-h-52 space-y-2 overflow-auto">
          <div v-for="row in scheduleMarkReview?.rows" :key="row.id" class="rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900"><b>{{ row.reference }} · {{ row.itemNo }}</b><p class="mt-1 break-words">{{ scheduleMarkReviewDetail(row) }}</p></div>
        </div>
        <div class="space-y-1.5">
          <label class="block text-xs font-semibold text-slate-700">核对理由（选填）</label>
          <CartonReasonQuickPicks v-model="scheduleMarkReason" :options="CARTON_REASON_PRESETS.scheduleMark" :disabled="Boolean(scheduleMarkBusy)" />
          <textarea v-model="scheduleMarkReason" aria-label="排期下单复核理由" maxlength="500" rows="3" :disabled="Boolean(scheduleMarkBusy)" placeholder="可点选上方常见理由，或自行补充说明（选填）" class="block w-full rounded-lg border border-slate-200 p-3 text-xs font-normal" />
        </div>
        <div class="mt-4 flex flex-wrap justify-end gap-2">
          <DialogClose as-child><button type="button" :disabled="Boolean(scheduleMarkBusy)" class="h-9 rounded-lg border px-3 text-xs">返回核对</button></DialogClose>
          <button type="button" aria-label="复核后改为待下单" :disabled="Boolean(scheduleMarkBusy)" class="h-9 rounded-lg border px-3 text-xs disabled:opacity-40" @click="confirmScheduleMarkReview(false)">改为待下单</button>
          <button type="button" aria-label="确认复核排期已下单" :disabled="Boolean(scheduleMarkBusy)" class="h-9 rounded-lg bg-teal-700 px-3 text-xs font-bold text-white disabled:opacity-40" @click="confirmScheduleMarkReview()">确认当前需求已下单</button>
        </div>
      </DialogContent>
    </DialogRoot>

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

    <DialogRoot :open="showInventoryRelocation" @update:open="(open) => { if (!relocationBusy) showInventoryRelocation = open }">
      <DialogOverlay class="fixed inset-0 z-[70] bg-slate-950/40 backdrop-blur-sm" />
      <DialogContent class="fixed left-1/2 top-1/2 z-[71] max-h-[90vh] w-[calc(100%-2rem)] max-w-xl -translate-x-1/2 -translate-y-1/2 overflow-auto rounded-2xl bg-white p-6 shadow-2xl" @interact-outside.prevent @escape-key-down="(event) => { if (relocationBusy) event.preventDefault() }" @close-auto-focus="restoreInventoryFocus">
        <div class="flex items-start justify-between gap-4">
          <div><DialogTitle class="text-lg font-bold text-slate-950">库存调仓</DialogTitle><DialogDescription class="mt-1 text-sm text-slate-500">将部分或全部库存移至另一仓位，总库存保持不变。</DialogDescription></div>
          <DialogClose :disabled="relocationBusy" aria-label="关闭调仓" class="rounded-lg p-1 text-slate-500 hover:bg-slate-100 disabled:opacity-40"><X class="size-5" /></DialogClose>
        </div>
        <form v-if="relocationTarget" class="mt-5 space-y-5" @submit.prevent="submitInventoryRelocation">
          <div class="rounded-xl border border-slate-200 bg-slate-50 p-4">
            <div class="flex items-start justify-between gap-3"><div><p class="font-bold text-slate-950">{{ relocationTarget.customer }} · {{ relocationTarget.itemNo }}</p><p class="mt-1 text-xs text-slate-500">合同号 {{ relocationTarget.poNumber || '—' }}</p></div><span class="whitespace-nowrap text-lg font-bold text-teal-700">{{ formatNumber(relocationTarget.balance) }} <span class="text-xs font-medium">{{ relocationTarget.unit }}</span></span></div>
            <p class="mt-3 text-sm text-slate-600">{{ relocationTarget.packagingType }} · {{ relocationTarget.paperQuality }} · {{ relocationTarget.specification }}</p>
          </div>
          <div class="grid gap-3 sm:grid-cols-2">
            <div><span class="block text-xs font-semibold text-slate-500">当前仓位</span><div class="mt-2 flex h-9 items-center rounded-lg bg-slate-100 px-3 font-semibold text-slate-600">{{ relocationTarget.location || '未设置仓位' }}</div></div>
            <label><span class="block text-xs font-semibold text-teal-700">目标仓位 *</span><CartonLocationPicker class="mt-2" v-model="relocationLocation" :locations="inventoryLocations" :factory-id="selectedFactoryId" :disabled="relocationBusy" @created="refreshLocations" /></label><label class="block space-y-2 text-sm sm:col-span-2">调仓数量<input v-model.number="relocationQuantity" :disabled="relocationBusy" type="number" min="0.0001" step="0.0001" :max="relocationTarget?.balance" aria-label="调仓数量" class="h-10 w-full rounded-lg border px-3"><span v-if="relocationQuantity > 0 && relocationQuantity <= relocationTarget.balance" class="block text-xs text-teal-700">调后本仓剩余 {{ formatNumber(relocationTarget.balance - relocationQuantity) }} {{ relocationTarget.unit }}；目标仓位增加 {{ formatNumber(relocationQuantity) }} {{ relocationTarget.unit }}。</span></label>
          </div>
          <label class="block"><span class="text-xs font-semibold text-slate-600">调仓备注 <span class="font-normal text-slate-400">（选填）</span></span><textarea v-model="relocationNote" :disabled="relocationBusy" aria-label="调仓备注" maxlength="2000" rows="2" placeholder="例如 库位整理，移至靠近出货区" class="mt-2 w-full resize-none rounded-lg border border-slate-200 px-3 py-2 text-sm outline-none focus:border-teal-500" /></label>
          <p class="text-xs leading-5 text-slate-500">来源仓位扣减、目标仓位增加；不计入入库或领用数量。历史收发保留原仓位，调仓详情可在订单流水和操作日志中查看。</p>
          <p v-if="relocationFeedback" role="alert" class="rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-800">{{ relocationFeedback }}</p>
          <div class="flex justify-end gap-3 border-t border-slate-100 pt-4"><DialogClose :disabled="relocationBusy" class="h-10 rounded-lg border border-slate-200 px-4 text-sm font-semibold text-slate-600 disabled:opacity-40">取消</DialogClose><button type="submit" :disabled="!apiConnected || relocationBusy || !authStore.can('carton_procurement:inventory_write')" class="h-10 rounded-lg bg-teal-700 px-5 text-sm font-bold text-white hover:bg-teal-800 disabled:opacity-40">{{ relocationBusy ? '正在调仓…' : '确认调仓' }}</button></div>
        </form>
      </DialogContent>
    </DialogRoot>

    <DialogRoot :open="showInventoryOperation" @update:open="setInventoryDialogOpen">
      <DialogOverlay class="fixed inset-0 z-[70] bg-slate-950/40 backdrop-blur-sm" />
      <DialogContent tabindex="-1" class="fixed z-[71] bg-white shadow-2xl" :class="mobileIssueEditor ? 'carton-phone-dialog carton-phone-issue inset-0 mx-auto flex w-full max-w-xl flex-col' : 'left-1/2 top-1/2 max-h-[90vh] w-[calc(100%-2rem)] max-w-5xl -translate-x-1/2 -translate-y-1/2 overflow-auto rounded-2xl p-4 sm:p-6'" @interact-outside.prevent @open-auto-focus="focusMobileIssue" @close-auto-focus="restoreInventoryFocus">

        <form :class="mobileIssueEditor ? 'flex min-h-0 flex-1 flex-col' : 'space-y-5'" :novalidate="mobileIssueEditor" @submit.prevent="inventoryBulkMode ? submitBulkInventoryOutbound() : submitInventoryOperation()">
          <div class="flex items-start justify-between gap-4 border-b border-slate-200" :class="mobileIssueEditor ? 'shrink-0 px-4 py-2' : 'pb-4'">
            <div>
              <DialogTitle class="text-lg font-bold text-slate-950">{{ mobileIssueEditor ? '登记车间发料' : inventoryBulkMode ? '批量出库' : '登记出库' }}</DialogTitle>
              <DialogDescription class="mt-1 text-sm text-slate-500">{{ inventoryBulkMode ? '逐条填写本次出库数量，核对出库后结存，再确认提交。' : '核对库存、数量和来源单据后确认；每次操作都会保留流水。' }}</DialogDescription>
            </div>
            <DialogClose :disabled="inventoryOperationBusy" aria-label="关闭库存作业" class="rounded-lg text-slate-500 hover:bg-slate-100 disabled:opacity-40" :class="mobileIssueEditor ? 'grid size-11 shrink-0 place-items-center border' : 'p-1'"><X class="size-5" /></DialogClose>
          </div>
          <div :class="mobileIssueEditor ? 'carton-phone-receipt-body flex flex-1 flex-col gap-4 p-4' : 'contents'">
          <div v-if="inventoryBulkMode" class="rounded-lg border border-slate-200 carton-table-wrap" :class="mobileIssueEditor ? 'carton-phone-issue-rows' : 'mt-4 max-h-[45vh] overflow-auto'">
            <table class="w-full min-w-[760px] text-left text-xs carton-table-fit">
              <thead class="sticky top-0 bg-slate-50 text-slate-500"><tr><th class="px-3 py-3">客户 / 合同</th><th class="px-3 py-3">货号 / 纸品</th><th class="px-3 py-3">仓位</th><th class="px-3 py-3 text-right">当前结存</th><th class="px-3 py-3 text-right">本次出库 *</th><th class="px-3 py-3 text-right">出库后结存</th><th class="px-3 py-3 text-right">预估成本金额</th></tr></thead>
              <tbody class="divide-y divide-slate-100"><tr v-for="row in selectedInventoryBalances" :key="row.id">
                <td data-label="客户 / 合同" class="px-3 py-3"><div class="font-semibold">{{ row.customer }}</div><div class="mt-1 font-mono text-slate-500">{{ row.poNumber || '无合同' }}</div></td>
                <td data-label="货号 / 纸品" class="px-3 py-3"><div class="font-mono font-semibold">{{ row.itemNo }}</div><div class="mt-1 text-slate-500">{{ row.packagingType }} · {{ row.paperQuality }} · {{ row.specification }}</div></td>
                <td data-label="仓位" class="px-3 py-3">{{ row.location || '未设置' }}</td><td data-label="当前结存" class="whitespace-nowrap px-3 py-3 text-right">{{ formatNumber(row.balance) }} {{ row.unit }}</td>
                <td data-label="本次出库 *" class="px-3 py-3">
                  <div class="flex items-center gap-2">
                    <input v-model="inventoryBulkQuantities[row.id]" :aria-label="`本次出库数量 ${row.id}`" type="number" inputmode="decimal" step="0.0001" min="0.0001" :max="row.balance" :disabled="inventoryOperationBusy" required class="h-10 w-28 min-w-0 rounded-lg border border-teal-200 bg-white px-3 text-right font-semibold outline-none focus:border-teal-500">
                    <button type="button" :disabled="inventoryOperationBusy" class="min-h-11 shrink-0 rounded-lg border px-2 text-xs font-semibold text-teal-800" @click="inventoryBulkQuantities[row.id] = String(row.balance)">全发</button>
                  </div>
                  <div v-if="mobileIssueEditor && mobileIssueRequested[row.id]" class="mt-1 flex flex-wrap items-center gap-2 text-xs text-slate-700">
                    <span>纸单领料数参考 {{ mobileIssueRequested[row.id] }}，请核对单位</span>
                    <button v-if="Number(mobileIssueRequested[row.id]) <= row.balance" type="button" :disabled="inventoryOperationBusy" class="min-h-11 rounded-lg border px-2 font-semibold text-teal-800" @click="inventoryBulkQuantities[row.id] = mobileIssueRequested[row.id] || ''">单位一致，带入</button>
                  </div>
                  <select v-model="bulkWorkshops[row.id]" :aria-label="`本行领用车间 ${row.id}`" class="mt-1 h-8 w-full rounded border text-xs"><option :value="undefined">沿用统一车间</option><option v-for="place in workshops" :key="place.id" :value="place.id">{{ place.code }}</option></select>
                </td>
                <td data-label="出库后结存" class="whitespace-nowrap px-3 py-3 text-right font-semibold text-teal-700">{{ bulkOutboundRemaining(row) }}</td><td data-label="预估成本金额" class="whitespace-nowrap px-3 py-3 text-right">{{ moneyLabel(estimateMoney(row.money, inventoryBulkQuantities[row.id] || '')) }}</td>
                <td v-if="mobileIssueEditor" class="px-3 py-2"><button type="button" :disabled="inventoryOperationBusy" class="min-h-11 rounded-lg border px-3 text-xs font-semibold text-slate-700" :aria-label="`移除 ${row.itemNo} ${row.location}`" @click="removeMobileIssuePosition(row.id)">移除</button></td>
              </tr></tbody>
            </table>
          </div>
          <div class="grid gap-4 sm:grid-cols-3" :class="{ 'order-first': mobileIssueEditor }">
            <label v-if="!inventoryBulkMode" class="min-w-0 space-y-1.5 sm:col-span-3"><span class="block text-xs font-bold text-slate-600">库存记录 *</span><select v-model="inventoryTargetId" aria-label="库存作业记录" class="h-10 w-full rounded-lg border border-slate-200 bg-white px-3 outline-none focus:border-teal-500" @change="selectInventoryTarget(inventoryTargetId)"><option value="">请选择客户、合同、货号和纸品</option><option v-for="row in operableInventoryBalances" :key="row.id" :value="row.id">{{ row.customer }} · {{ row.poNumber || '无合同' }} · {{ customerPoForLine(row.orderLineId || '') ? '客户 PO ' + customerPoForLine(row.orderLineId || '') + ' · ' : '' }}{{ row.itemNo }} · {{ row.packagingType }} {{ row.paperQuality }} · {{ row.location || '待核仓位' }} · 结存 {{ row.balance }}</option></select></label>
            <div v-if="!inventoryBulkMode" class="min-w-0 space-y-1.5">
              <label for="carton-outbound-quantity" class="block text-xs font-bold text-slate-600">出库数量 *</label>
              <div class="flex items-center gap-2">
                <input id="carton-outbound-quantity" v-model.number="inventoryOperationQuantity" aria-label="库存作业数量" type="number" inputmode="decimal" step="0.0001" min="0.0001" :max="selectedInventoryBalance?.balance" :disabled="inventoryOperationBusy" placeholder="大于 0" class="h-10 w-full min-w-0 rounded-lg border border-slate-200 px-3 text-right font-semibold outline-none focus:border-teal-500">
                <button type="button" :disabled="inventoryOperationBusy || !selectedInventoryBalance" class="h-10 shrink-0 rounded-lg border px-2 text-xs font-semibold text-teal-800" @click="selectedInventoryBalance && (inventoryOperationQuantity = selectedInventoryBalance.balance)">全发</button>
              </div>
            </div>
            <label class="min-w-0 space-y-1.5"><span class="block text-xs font-bold text-slate-600">来源单据号 *</span><input v-model="inventoryOperationDocumentNo" aria-label="库存作业单据号" placeholder="例如 OUT-260811-001" class="h-10 w-full rounded-lg border border-slate-200 px-3 font-mono outline-none focus:border-teal-500"></label>
            <label v-if="!inventoryBulkMode" class="min-w-0 space-y-1.5"><span class="block text-xs font-bold text-slate-600">仓位</span><input :value="selectedInventoryBalance?.location" aria-label="库存作业仓位" readonly class="h-10 w-full rounded-lg border border-slate-200 bg-slate-50 px-3"></label>
          </div>
          <div class="rounded-lg border border-teal-100 bg-teal-50/50 px-4 py-3 text-sm" aria-label="出库预估成本">
            <div class="flex flex-wrap items-center gap-x-4 gap-y-1"><span class="font-semibold">预估成本金额</span><b v-for="amount in outboundMoneySummary.amounts" :key="amount" class="text-teal-800">{{ amount }}</b><span v-if="outboundMoneySummary.pending" class="text-amber-700">{{ inventoryBulkMode ? `${outboundMoneySummary.pending} 条暂无法计价` : moneyLabel(estimateMoney(selectedInventoryBalance?.money, inventoryOperationQuantity)) }}</span></div>
            <p class="mt-1 text-xs text-slate-500"><span v-if="!inventoryBulkMode && unitCostLabel(selectedInventoryBalance?.money)">单位成本 {{ unitCostLabel(selectedInventoryBalance?.money) }} / {{ selectedInventoryBalance?.unit }}；</span>按当前移动平均成本预估，实际以提交后流水为准。缺价可正常出库，金额待核价后计算。</p>
          </div>
          <div class="grid gap-4 sm:grid-cols-2" :class="{ 'order-first': mobileIssueEditor }">
            <label v-if="outboundKind === 'RETURN'" class="min-w-0 space-y-1.5 sm:col-span-2"><span class="block text-xs font-bold text-slate-600">实际退货交接日期 *</span><input v-model="inventoryReturnDate" aria-label="出库实际退货日期" type="date" required :max="businessTodayIso()" class="h-10 w-full rounded-lg border border-slate-200 px-3"><span class="block text-xs text-slate-500">供应商月结按此日期归月；库存按本次录入时间记账，成本不代表供应商退款价。</span></label>
            <label class="min-w-0 space-y-1.5"><span class="block text-xs font-bold text-slate-600">领用车间（非车间用途可不选）</span><select v-model="outboundWorkshop" aria-label="领用车间" class="h-10 w-full rounded-lg border px-3"><option value="">未指定／其他去向</option><option v-for="place in workshops" :key="place.id" :value="place.id">{{ place.code }}</option></select></label><label class="min-w-0 space-y-1.5"><span class="block text-xs font-bold text-slate-600">出库用途 *</span><select v-model="outboundKind" aria-label="出库用途" class="h-10 w-full rounded-lg border border-slate-200 px-3"><option v-for="kind in outboundKinds" :key="kind.id" :value="kind.id">{{ kind.label }}</option></select><span class="text-[10px] text-slate-500">调仓请使用调仓按钮；仅正常领用／发货计入领用状态。</span></label><label class="min-w-0 space-y-1.5 sm:col-span-2">
              <span class="block text-xs font-bold text-slate-600">出库原因 *</span>
              <select v-if="outboundKind !== 'OTHER'" v-model="inventoryOperationReason" aria-label="库存作业原因" class="h-10 w-full rounded-lg border border-slate-200 bg-white px-3 outline-none focus:border-teal-500">
                <option v-for="reason in inventoryOutboundReasons" :key="reason" :value="reason">{{ reason }}</option>
              </select>
              <input v-else v-model="inventoryOperationReason" aria-label="库存作业原因" placeholder="请说明具体出库用途" class="h-10 w-full rounded-lg border border-slate-200 px-3 outline-none focus:border-teal-500">
            </label>
          </div>
          </div>
          <footer :class="mobileIssueEditor ? 'carton-phone-footer shrink-0 space-y-2 border-t border-slate-200 px-4 pt-3' : 'space-y-3'">
            <p v-if="mobileIssueEditor && inventoryOperationFeedback" role="alert" class="text-sm text-red-700">{{ inventoryOperationFeedback }}</p>
            <div class="flex justify-end gap-3" :class="mobileIssueEditor ? '' : 'border-t border-slate-200 pt-4'">
              <DialogClose :disabled="inventoryOperationBusy" class="h-10 rounded-lg border border-slate-200 px-5 text-sm text-slate-600">取消</DialogClose>
            <button type="submit" :disabled="!apiConnected || inventoryOperationBusy" class="inline-flex items-center justify-center gap-2 rounded-lg bg-teal-700 px-5 font-bold text-white disabled:cursor-not-allowed disabled:opacity-50" :class="mobileIssueEditor ? 'min-h-12 flex-1 text-base' : 'h-10 text-[12px]'"><CheckCircle2 class="size-4" />{{ inventoryOperationBusy ? '正在登记…' : mobileIssueEditor ? `确认发料（${selectedInventoryTargetIds.length} 项）` : inventoryBulkMode ? '确认批量出库' : '确认出库' }}</button>
            </div>

            <div v-if="!mobileIssueEditor && inventoryOperationFeedback" role="status" class="mt-3 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-[11px] font-semibold text-slate-700">{{ inventoryOperationFeedback }}</div>
          </footer>
        </form>
      </DialogContent>
    </DialogRoot>

    <CartonOrderSplitDialog v-if="splitOrder" :order="splitOrder" :can-create="apiConnected && canCreateSplits" :can-confirm="apiConnected && canReviewSupplierDeliveries" @close="closeOrderSplit" @changed="loadBackendData(selectedFactoryId, { supersede: true, forceDashboard: true })" @completed="orderSplitCompleted" />
    <DialogRoot v-model:open="showReceiptDialog">
      <DialogOverlay class="fixed inset-0 z-[70] bg-slate-950/45" />
      <DialogContent class="receipt-entry-dialog fixed left-1/2 top-1/2 z-[71] flex max-h-[94dvh] w-[calc(100%-2rem)] -translate-x-1/2 -translate-y-1/2 flex-col overflow-hidden rounded-2xl bg-white shadow-2xl" :class="blockedManualReceiptOrders.length ? 'max-w-3xl' : 'max-w-[1440px]'" @interact-outside.prevent @close-auto-focus="restoreReceiptFocus">
        <div class="flex shrink-0 items-start justify-between gap-4 border-b border-slate-200 px-4 py-3 sm:px-5">
          <div><DialogTitle class="text-lg font-bold text-slate-950">{{ receiptEntryMode === 'UNORDERED' ? '无落单入库' : receiptEntryMode === 'MANUAL' ? '人工录入订单收料' : '送货单收料反馈' }}</DialogTitle><DialogDescription class="mt-1 text-sm text-slate-500">{{ blockedManualReceiptOrders.length ? '请先处理占用余量的待确认收料单。' : manualReceiptDialogSelection ? '每次填写一张送货单，可勾选多种纸品。同单分次录入时填写原单号及原送货日期，只勾选尚未登记的纸品。' : '核对送货信息、单价、数量及仓位，点击确认入库后立即更新库存。' }}</DialogDescription></div>
          <DialogClose as-child><button type="button" aria-label="关闭收料录入" class="rounded-lg p-2 text-slate-500 hover:bg-slate-100"><X class="size-5" /></button></DialogClose>
        </div>
        <div data-testid="receipt-entry-body" class="min-h-0 min-w-0 space-y-3 overflow-y-auto p-3 sm:p-4">
          <section v-if="blockedManualReceiptOrders.length" aria-labelledby="carton-receipt-blocked-heading" class="space-y-3 rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-950 sm:p-5">
            <h2 id="carton-receipt-blocked-heading" class="flex items-start gap-2 font-bold"><AlertTriangle class="mt-0.5 size-4 shrink-0" aria-hidden="true" />当前所选订单的剩余待收数量已全部被待确认收料单占用</h2>
            <p>已到货就确认原单入库。原单录错时，作废后重新登记。</p>
            <p v-if="blockedReceiptLoading" role="status">正在查找占用余量的收料单…</p>
            <ul v-else-if="blockingReceiptPapers.length" class="divide-y divide-amber-100 rounded-lg border border-amber-200 bg-white px-3" aria-label="占用余量的待确认收料单">
              <li v-for="{ receipt, lines } in blockingReceiptPapers" :key="receipt.id" class="flex flex-wrap justify-between gap-x-5 gap-y-1 py-2">
                <span class="min-w-0 break-all"><strong>{{ receipt.delivery_note_no ? `送货单 ${receipt.delivery_note_no}` : receipt.receipt_no }}</strong><span v-if="receipt.delivery_note_no" class="ml-2 text-xs text-slate-600">收料单 {{ receipt.receipt_no }}</span></span>
                <span class="text-xs leading-5"><span v-for="line in lines" :key="line.id" class="mr-3 inline-block">{{ line.packaging_type }} {{ receiptQuantityLabel(Number(line.effective_quantity)) }} {{ line.unit }}</span></span>
              </li>
            </ul>
            <p v-if="!blockedReceiptLoading && (blockedReceiptIncomplete || !blockingReceiptPapers.length)" class="text-xs">此处未列出全部原单，请到收料历史核对。</p>
            <button type="button" class="inline-flex min-h-9 items-center gap-2 rounded-lg bg-teal-700 px-3 py-2 text-xs font-bold text-white hover:bg-teal-800 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-700" @click="openBlockedReceiptHistory">
              前往收料历史处理 <ArrowRight class="size-4" aria-hidden="true" />
            </button>
          </section>
          <template v-else>
          <div class="receipt-document-fields grid min-w-0 gap-3 rounded-xl border border-slate-200 bg-slate-50 p-3 sm:grid-cols-3">
            <label class="space-y-1.5"><span class="text-sm font-bold text-slate-600">送货单号 *</span><input ref="manualDeliveryNoteInput" v-model="receiptDeliveryNoteNo" :disabled="Boolean(currentReceipt) || savingReceipt" aria-label="人工送货单号" :aria-invalid="receiptFeedbackTone === 'error' && receiptFeedbackMessage.includes('送货单号')" placeholder="例如 DN26081001" class="h-11 w-full rounded-lg border bg-white px-3 font-mono outline-none focus:border-blue-500" :class="receiptFeedbackTone === 'error' && receiptFeedbackMessage.includes('送货单号') ? 'border-red-400 ring-2 ring-red-100' : 'border-slate-200'" @input="receiptFeedbackMessage = ''"></label>
            <label class="space-y-1.5"><span class="text-sm font-bold text-slate-600">送货日期 *</span><input ref="manualDeliveryDateInput" v-model="receiptDeliveryDate" :disabled="Boolean(currentReceipt) || savingReceipt" aria-label="人工送货日期" type="date" class="h-11 w-full rounded-lg border border-slate-200 bg-white px-3 outline-none focus:border-blue-500"></label>
            <label class="space-y-1.5"><span class="text-sm font-bold text-slate-600">实际验收日期 *</span><input ref="manualAcceptanceDateInput" v-model="receiptAcceptanceDate" :disabled="Boolean(currentReceipt) || savingReceipt" aria-label="实际验收日期" type="date" class="h-11 w-full rounded-lg border border-slate-200 bg-white px-3 outline-none focus:border-blue-500"><span class="block text-xs text-slate-500">{{ currentReceipt && !receiptAcceptanceDate ? '历史未记录，须核实实际验收日期。' : '按实际验收日期归属供应商对账月份，与下单、送货及记账时间分别记录。' }}</span></label>
          </div>
          <div v-if="!currentReceipt" data-testid="receipt-location-status" :role="receiptLocationsError ? 'alert' : 'status'" class="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs">
            <span :class="receiptLocationsError ? 'text-red-700' : 'text-slate-600'">{{ receiptLocationsLoading ? '正在读取本厂入库仓位…' : receiptLocationsError ? `仓位读取失败：${receiptLocationsError}。已填数量保留，请重试。` : availableReceiptLocations.length ? `本厂可用仓位 ${availableReceiptLocations.length} 个，请从候选中选择完整仓库／仓位。` : '当前厂区暂无可用仓位，请刷新或到基础资料核对仓位是否已启用。' }}</span>
            <button type="button" aria-label="刷新本单入库仓位" :disabled="receiptLocationsLoading || savingReceipt" class="shrink-0 font-semibold text-teal-700 underline disabled:opacity-50" @click="loadReceiptLocations">刷新仓位</button>
          </div>
          <div class="flex flex-wrap gap-x-6 gap-y-2 text-sm text-slate-600">
            <p v-if="receiptCorrectionNote" class="w-full text-amber-700">{{ receiptCorrectionNote }} <span v-if="!currentReceipt">本次使用带“更正”后缀的新登记号，请核对后确认入库。</span></p>
            <span v-if="receiptEntryMode === 'MANUAL'">已选订单 <strong>{{ manualReceiptSelection.length }} 张</strong></span><span>本次明细 <strong>{{ selectedReceiptLines.length }} 行</strong></span><span>实收入库<strong class="text-teal-700">{{ receiptTotalLabel('effective') }}</strong></span>
            <span v-if="receiptEntryMode === 'MANUAL' && selectedReceiptLines.length && !currentReceipt" :class="manualReceiptWillCompleteOrder ? 'text-emerald-700' : 'text-amber-700'">{{ manualReceiptWillCompleteOrder ? '全部收齐，确认后自动完成' : '分批收料，未收齐的订单继续待收' }}</span>
          </div>
          <template v-for="printOrder in manualReceiptOrders.filter(order => order.print_split && manualReceiptOrderNos.includes(order.order_no))" :key="printOrder.id"><CartonPrintSplitInfo :info="printOrder.print_split!" :factory="printOrder.factory_id" /></template>
        <div class="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
          <div class="border-b border-slate-200 px-4 py-3">
            <div class="flex items-center justify-between gap-3"><h2 class="font-bold text-slate-950">收料反馈明细</h2></div>
            <p v-if="receiptEntryMode === 'UNORDERED'" class="mt-2 text-sm text-slate-600">供应商沿用当前厂区配置；客户、合同、货号可空，确认后计入供应商月结。</p>
            <p v-if="receiptEntryMode === 'UNORDERED'" class="mt-1 text-sm text-teal-700">请填写大于 0 的入库单价，按实际验收日期计入供应商月结。</p>
            <p v-else-if="receiptDialogRows.some(derivedManualReceipt)" class="mt-1 text-sm text-teal-700">确认入库前须填写单价。价格未定时，填 0 并选择「暂未定价」。</p>
            <p v-else class="mt-1 text-sm text-teal-700">请核对本次入库单价；采购单为 CNY 时优先带入东康送货单的有效单价，缺价或币种不同时带入采购单价。零单价可入库，请区分免费赠送与暂未定价。</p>
            <p class="mt-1 text-sm text-slate-500">实收入库 = {{ receiptDialogRows.every(row => derivedManualReceipt(row)) ? '本次送货数量' : '实收' }} − 破损 − 拒收 − 其他不可用；核对后确认入库，未入库的需求继续待收。</p>
            <button v-if="receiptEntryMode === 'IMPORT' && !currentReceipt" type="button" :disabled="savingReceipt" class="mt-2 rounded-lg border border-teal-300 bg-teal-50 px-3 py-1.5 text-xs font-bold text-teal-800 disabled:opacity-40" @click="selectAllImportedArrival">本单全部到齐</button>
          </div>
          <div class="min-w-0">
            <table data-testid="receipt-review-table" class="receipt-review-table w-full text-left">
              <thead class="sr-only">
                <tr><th v-if="manualReceiptDialogSelection" class="px-3 py-3 whitespace-nowrap">本次收料</th><th class="px-4 py-3">合同 / 货号</th><th class="px-4 py-3">纸品类型 / 纸质 / 规格</th><th class="px-4 py-3 text-right">送货数量 / 入库仓位</th><th class="px-4 py-3 text-center">单价 / 单位 *</th><th v-if="receiptDialogRows.some(row => !derivedManualReceipt(row))" class="px-3 py-3 text-right">实收</th><th class="px-3 py-3 text-right">破损</th><th class="px-3 py-3 text-right">拒收</th><th class="px-3 py-3 text-right">其他不可用</th><th class="px-4 py-3 text-right">实收入库</th><th class="px-4 py-3">来源</th></tr>
              </thead>
              <tbody class="divide-y divide-slate-100">
                <tr v-for="row in receiptDialogRows" :key="row.id" class="receipt-review-row" :class="{ 'has-paper-selection': manualReceiptDialogSelection, 'bg-slate-50/70': row.selectedForReceipt === false, 'derived-manual-quantity': derivedManualReceipt(row) }">
                  <td v-if="manualReceiptDialogSelection" class="receipt-paper-select"><input type="checkbox" :aria-label="`选择纸品 ${row.orderLineId}`" :checked="row.selectedForReceipt !== false" :disabled="savingReceipt" class="size-4 accent-teal-600" @change="selectReceiptPaper(row.id, ($event.target as HTMLInputElement).checked)"></td>
                  <td class="receipt-paper-identity" data-label="合同 / 货号">
                    <div v-if="row.sourceType === 'AD_HOC' && !row.specialRequestId" class="w-52 space-y-1.5">
                      <span class="inline-flex rounded-full bg-amber-50 px-2 py-0.5 text-[9px] font-bold text-amber-800 ring-1 ring-inset ring-amber-200">{{ row.unorderedReceipt ? '无落单入库' : '非正式 / 打板收料' }}</span>
                      <select v-if="!row.unorderedReceipt" v-model="row.customerCode" :aria-label="`${row.id} 客户`" :disabled="Boolean(currentReceipt) || savingReceipt || row.selectedForReceipt === false" class="h-8 w-full rounded-md border border-slate-200 bg-white px-2 text-xs outline-none focus:border-amber-500 disabled:bg-slate-50"><option value="">请选择客户 *</option><option v-for="customer in activeCustomers" :key="customer.id" :value="customer.customer_code">{{ customer.customer_name }}</option></select>
                      <input v-model="row.contractNo" :aria-label="`${row.id} 合同或来源号`" :disabled="Boolean(currentReceipt) || savingReceipt || row.selectedForReceipt === false" :placeholder="row.unorderedReceipt ? '合同号（可空）' : '合同/打板来源号（可空）'" class="h-8 w-full rounded-md border border-slate-200 px-2 font-mono text-xs outline-none focus:border-amber-500 disabled:bg-slate-50">
                      <input v-model="row.itemNo" :aria-label="`${row.id} 货号`" :disabled="Boolean(currentReceipt) || savingReceipt || row.selectedForReceipt === false" :placeholder="row.unorderedReceipt ? '货号（可空）' : '货号 *'" class="h-8 w-full rounded-md border border-slate-200 px-2 font-mono text-xs outline-none focus:border-amber-500 disabled:bg-slate-50">
                    </div>
                    <div v-else class="space-y-1">
                      <div class="break-all font-mono text-sm font-semibold">{{ row.specialRequestId ? row.orderNo : row.contractNo || '—' }}</div>
                      <div v-if="!row.specialRequestId" class="text-xs text-slate-500">{{ orderRecords.find(order => order.lines.some(line => line.id === row.orderLineId))?.customer_name }} · {{ row.orderNo }}</div>
                      <div v-else class="text-xs text-slate-500">{{ row.sourceLabel }}</div>
                      <button v-if="canReadMarks && (row.specialRequestId || (row.manualSourceKey?.startsWith('REGULAR:') && !isRegularOrder(row.manualSourceKey.slice(8))))" type="button" class="text-xs text-teal-700 underline" :disabled="savingReceipt" @click="openMarkLibrary">箱唛资料库</button>
                      <div v-if="customerPoForLine(row.orderLineId)" class="break-all text-xs text-teal-700">客户 PO {{ customerPoForLine(row.orderLineId) }}</div>
                      <div class="break-all font-mono text-xs text-slate-500">货号 {{ row.itemNo || '—' }}</div>
                    </div>
                  </td>
                  <td class="receipt-paper-material" data-label="纸品类型 / 纸质 / 规格">
                    <div v-if="row.sourceType === 'AD_HOC' && !row.specialRequestId" class="w-48 space-y-1.5">
                      <input v-model="row.packagingType" :aria-label="`${row.id} 纸品类型`" :disabled="Boolean(currentReceipt) || savingReceipt || row.selectedForReceipt === false" placeholder="纸品类型 *" class="h-8 w-full rounded-md border border-slate-200 px-2 text-xs outline-none focus:border-amber-500 disabled:bg-slate-50">
                      <input v-model="row.paperQuality" :aria-label="`${row.id} 纸质`" :disabled="Boolean(currentReceipt) || savingReceipt || row.selectedForReceipt === false" placeholder="纸质 *" class="h-8 w-full rounded-md border border-slate-200 px-2 text-xs outline-none focus:border-amber-500 disabled:bg-slate-50">
                      <input v-model="row.specification" :aria-label="`${row.id} 规格`" :disabled="Boolean(currentReceipt) || savingReceipt || row.selectedForReceipt === false" placeholder="规格 *" class="h-8 w-full rounded-md border border-slate-200 px-2 text-xs outline-none focus:border-amber-500 disabled:bg-slate-50">
                      <label v-if="row.unorderedReceipt" class="flex items-center gap-2 text-xs text-slate-600">尺寸单位<select v-model="row.dimensionUnit" :aria-label="`${row.id} 尺寸单位`" :disabled="Boolean(currentReceipt) || savingReceipt" class="h-8 flex-1 rounded-md border border-slate-200 bg-white px-2"><option value="cm">cm（厘米）</option><option value="in">inch</option></select></label>
                    </div>
                    <div v-else-if="orderRecords.some(order => order.lines.some(line => line.id === row.orderLineId && (!line.paper_quality || !line.specification)))" class="w-48 space-y-1.5">
                      <div class="font-semibold">{{ row.packagingType }}</div>
                      <input v-model="row.paperQuality" :aria-label="`${row.id} 纸质`" :disabled="Boolean(currentReceipt) || savingReceipt || row.selectedForReceipt === false || orderRecords.some(order => order.lines.some(line => line.id === row.orderLineId && Boolean(line.paper_quality)))" placeholder="补填纸质 *" class="h-8 w-full rounded-md border border-amber-300 px-2 text-xs">
                      <input v-model="row.specification" :aria-label="`${row.id} 规格`" :disabled="Boolean(currentReceipt) || savingReceipt || row.selectedForReceipt === false || orderRecords.some(order => order.lines.some(line => line.id === row.orderLineId && Boolean(line.specification)))" placeholder="补填规格 *" class="h-8 w-full rounded-md border border-amber-300 px-2 text-xs">
                      <p class="text-[10px] text-amber-700">历史资料待补齐，入库后保留记录</p>
                    </div>
                    <template v-else><div class="font-semibold">{{ row.description }}</div><div class="mt-0.5 text-xs text-slate-500">{{ row.specification }}</div></template>
                  </td>
                  <td class="receipt-delivered text-right" data-label="送货数量"><input v-if="receiptEntryMode === 'MANUAL' || row.sourceType === 'AD_HOC' && !row.specialRequestId" v-model.number="row.deliveryQuantity" :aria-label="`${row.id} 送货数量`" :disabled="Boolean(currentReceipt) || savingReceipt || row.selectedForReceipt === false" type="number" min="0" :max="derivedManualReceipt(row) ? row.remainingQuantity : undefined" step="0.0001" class="ml-auto block h-8 w-24 rounded-md border border-slate-200 px-2 text-right font-semibold outline-none focus:border-blue-500 disabled:bg-slate-50"><div v-else class="font-semibold tabular-nums">{{ row.deliveryQuantity }}</div><div v-if="derivedManualReceipt(row)" class="mt-0.5 text-[9px] text-slate-400">待收 {{ formatNumber(row.remainingQuantity) }}</div>
                    <div class="receipt-location mt-3 text-left">
                      <p class="mb-1.5 text-xs font-semibold text-slate-500">入库仓位</p>
                      <CartonReceiptAllocations v-model="row.allocations" :effective="receiptLineEffectiveQuantity(row)" :locations="receiptDialogLocations" :factory-id="selectedFactoryId" :disabled="Boolean(currentReceipt) || savingReceipt || row.selectedForReceipt === false" :locations-disabled="receiptLocationsLoading || !!receiptLocationsError" @created="loadReceiptLocations" />
                    </div>
                  </td>
                  <td class="receipt-price" data-label="单价 / 单位 *">
                    <div class="mx-auto w-28 text-center">
                      <div v-if="freeReplacement(row)" class="text-xs font-semibold text-teal-700">供应商责任 · 免费补货<br>应付 0，不计月结<span class="mt-1 block font-normal text-slate-500">库存成本沿用原补单出库成本</span></div><input v-else v-model.number="row.unitPrice" @input="clearReceiptZeroPriceChoice(row, $event)" :aria-label="`${row.id} 单价`" :disabled="Boolean(currentReceipt) || savingReceipt || row.selectedForReceipt === false" type="number" min="0" step="0.000001" :aria-required="row.selectedForReceipt !== false && receiptLineGrossQuantity(row) > 0" :aria-invalid="row.selectedForReceipt !== false && receiptLineEffectiveQuantity(row) > 0 && Number(row.unitPrice) < 0" placeholder="送货单单价，可为 0" class="block h-8 w-full rounded-md border border-slate-200 px-2 text-right text-xs outline-none focus:border-amber-500 disabled:bg-slate-50">
                      <div v-if="row.sourceType === 'AD_HOC' && !row.specialRequestId" class="mt-1 flex justify-center gap-1">
                        <select v-model="row.currency" :aria-label="`${row.id} 币种`" :disabled="Boolean(currentReceipt) || savingReceipt || row.selectedForReceipt === false" class="h-7 w-16 rounded border border-slate-200 bg-white px-1 text-[9px] disabled:bg-slate-50"><option value="CNY">CNY</option><option value="HKD">HKD</option><option value="USD">USD</option></select>
                        <input v-model="row.unit" :aria-label="`${row.id} 单位`" :disabled="Boolean(currentReceipt) || savingReceipt || row.selectedForReceipt === false" placeholder="单位" class="h-7 w-12 rounded border border-slate-200 px-1 text-[9px] disabled:bg-slate-50">
                      </div>
                      <div v-else class="mt-1 text-xs text-slate-500">{{ row.currency === 'CNY' ? '人民币 CNY' : row.currency }} / {{ row.unit }}</div><p v-if="!freeReplacement(row) && moneyReference(row.unitPrice, row.currency, 6)" class="mt-1 text-[10px] text-teal-700" title="基础资料设置的参考汇率，不改变收料原价">{{ moneyReference(row.unitPrice, row.currency, 6) }} / {{ row.unit }}</p>
                      <div v-if="row.deliveryUnitPrice && row.currency.toUpperCase() !== 'CNY'" class="mt-1 text-[10px] text-amber-700">送货单价按 CNY 识别；采购单为 {{ row.currency }}，已带采购单价，请核对</div>
                      <div v-else-if="row.deliveryUnitPrice && row.orderUnitPrice && row.deliveryUnitPrice !== row.orderUnitPrice" class="mt-1 text-[10px] text-amber-700">送货单 CNY {{ row.deliveryUnitPrice }} · 采购单 {{ row.currency }} {{ row.orderUnitPrice }}</div>
                      <label v-if="!row.unorderedReceipt && !freeReplacement(row) && hasExplicitZeroReceiptPrice(row)" class="mt-2 block text-xs text-amber-800">零价处理<select :value="row.zeroPriceKind ?? (derivedManualReceipt(row) ? '' : 'PENDING')" :aria-label="`${row.id} 零价处理`" :disabled="Boolean(currentReceipt) || savingReceipt" class="mt-1 h-8 w-full rounded border px-1" @change="row.zeroPriceKind = ($event.target as HTMLSelectElement).value as 'FREE' | 'PENDING'"><option v-if="derivedManualReceipt(row)" value="" disabled>请选择零价处理</option><option value="PENDING">暂未定价 · 后续核价</option><option value="FREE">{{ usesWarehouseReceipt ? '建议免费 · 待主管核定' : '免费赠送 · 应付 0' }}</option></select></label>
                    </div>
                  </td>
                  <td v-if="!derivedManualReceipt(row)" class="receipt-actual" data-label="实收"><input :value="row.receivedQuantity || ''" @input="updateReceiptActual(row, Number(($event.target as HTMLInputElement).value))" :aria-label="`${row.id} 实收`" :max="receiptEntryMode === 'MANUAL' ? row.remainingQuantity : undefined" step="0.0001" :disabled="Boolean(currentReceipt) || savingReceipt || row.selectedForReceipt === false" type="number" min="0" class="ml-auto block h-8 w-20 rounded-md border border-slate-200 px-2 text-right font-semibold outline-none focus:border-teal-500 disabled:bg-slate-50"></td>
                  <td class="receipt-damaged" data-label="破损"><input v-model.number="row.damagedQuantity" :aria-label="`${row.id} 破损`" :disabled="Boolean(currentReceipt) || savingReceipt || row.selectedForReceipt === false" type="number" min="0" step="0.0001" class="ml-auto block h-8 w-20 rounded-md border border-slate-200 px-2 text-right outline-none focus:border-teal-500 disabled:bg-slate-50"></td>
                  <td class="receipt-rejected" data-label="拒收"><input v-model.number="row.rejectedQuantity" :aria-label="`${row.id} 拒收`" :disabled="Boolean(currentReceipt) || savingReceipt || row.selectedForReceipt === false" type="number" min="0" step="0.0001" class="ml-auto block h-8 w-20 rounded-md border border-slate-200 px-2 text-right outline-none focus:border-teal-500 disabled:bg-slate-50"></td>
                  <td class="receipt-unusable" data-label="其他不可用"><input v-model.number="row.unusableQuantity" :aria-label="`${row.id} 其他不可用`" :disabled="Boolean(currentReceipt) || savingReceipt || row.selectedForReceipt === false" type="number" min="0" step="0.0001" class="ml-auto block h-8 w-20 rounded-md border border-slate-200 px-2 text-right outline-none focus:border-teal-500 disabled:bg-slate-50"></td>
                  <td class="receipt-effective text-right text-[14px] font-bold text-teal-700 tabular-nums" data-label="实收入库">{{ row.selectedForReceipt === false ? '—' : receiptEffectiveLabel(row) }}<span v-if="row.selectedForReceipt !== false" class="ml-1 text-xs font-normal">{{ row.unit }}</span></td>
                  <td class="receipt-source" data-label="来源"><p v-if="receiptReplacementNeedsReview(row)" class="mb-2 text-xs text-red-600">历史补单收料未关联，请核对并冲销重录。</p><div v-if="receiptReplacementOptions(row).length && !currentReceipt" class="mb-2 min-w-0"><select v-model="row.replenishmentIssueId" :aria-label="`${row.id} 收料来源`" :disabled="savingReceipt || row.selectedForReceipt === false" class="h-8 w-full rounded border px-1 text-xs" @change="changeReceiptReplacement(row)"><option :value="undefined">普通采购收料</option><option v-for="option in receiptReplacementOptions(row)" :key="option.replenishment_issue_id" :value="option.replenishment_issue_id">{{ option.document_no }} · {{ option.responsibility === 'SUPPLIER' ? '供应商责任／免费' : '我方责任／计费' }} · 待补 {{ option.remaining_quantity }}</option></select><p class="mt-1 text-xs text-slate-500">普通货与不同补单请分开登记。</p></div><p v-if="row.replacementDocumentNo" class="mb-1 text-xs text-teal-700">{{ row.replacementDocumentNo }} · {{ freeReplacement(row) ? '免费补货' : '我方责任／计入月结' }}</p><span class="inline-flex whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-bold ring-1 ring-inset" :class="row.sourceType === 'AD_HOC' && !row.specialRequestId ? 'bg-amber-50 text-amber-800 ring-amber-200' : 'bg-violet-50 text-violet-700 ring-violet-200'">{{ row.sourceLabel }}</span><button v-if="row.sourceType === 'AD_HOC' && !row.specialRequestId && !currentReceipt" type="button" class="mt-2 block text-[9px] font-bold text-red-600" @click="removeAdHocReceiptLine(row.id)">移除此行</button></td>
                </tr>
                <tr v-if="receiptDialogRows.length === 0"><td :colspan="(manualReceiptDialogSelection ? 12 : 11) - (receiptDialogRows.some(row => !derivedManualReceipt(row)) ? 0 : 1)" class="px-4 py-12 text-center text-slate-400">{{ receiptEntryMode === 'MANUAL' ? '所选订单暂无待收纸品' : '没有找到匹配的送货明细' }}</td></tr>
              </tbody>
              <tfoot class="receipt-review-totals border-t border-slate-200 bg-slate-50 text-sm">
                <tr><td :colspan="(manualReceiptDialogSelection ? 12 : 11) - (receiptDialogRows.some(row => !derivedManualReceipt(row)) ? 0 : 1)" class="px-4 py-3"><div class="flex flex-wrap items-center gap-x-6 gap-y-2 tabular-nums"><strong>本次合计</strong><span>送货 <strong>{{ receiptTotalLabel('delivered') }}</strong></span><span v-if="receiptDialogRows.some(row => !derivedManualReceipt(row))">实收 <strong>{{ receiptTotalLabel('received') }}</strong></span><span class="text-red-600">不可用 <strong>{{ receiptTotalLabel('unusable') }}</strong></span><span class="text-teal-700">实收入库 <strong>{{ receiptTotalLabel('effective') }}</strong></span></div></td></tr>
              </tfoot>
            </table>
          </div>
        </div>
          </template>
        </div>
          <div v-if="!blockedManualReceiptOrders.length" class="flex shrink-0 flex-wrap items-center justify-between gap-3 border-t border-slate-200 bg-white px-4 py-3 sm:px-5">
            <div class="min-w-0 basis-full sm:basis-0 sm:flex-1">
              <CartonSplitReceiptReview v-if="hasReceiptSplits && currentReceipt?.status !== 'POSTED'" :factory="selectedFactoryId" :lines="splitReceiptLines" @update:confirmation="splitReceiptConfirmation = $event" />
              <p v-if="usesWarehouseReceipt" class="text-xs leading-5 text-amber-700">仓库记录价待供应商核实。确认入库后可在收料历史按送货单核对。</p>
              <p class="text-xs leading-5 text-slate-500">核对数量、单价和仓位后确认入库；填错可在历史台账冲销。</p>
              <div
                v-if="receiptFeedbackMessage"
                data-testid="receipt-save-feedback"
                role="alert"
                aria-live="polite"
                class="mt-2 flex items-start gap-2 rounded-lg border px-3 py-2 text-sm font-semibold leading-5"
                :class="receiptFeedbackTone === 'error' ? 'border-red-200 bg-red-50 text-red-700' : 'border-amber-200 bg-amber-50 text-amber-800'"
              >
                <AlertTriangle class="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
                <span>{{ receiptFeedbackMessage }}</span>
              </div>
            </div>
            <div class="flex w-full flex-wrap justify-end gap-2 sm:w-auto">
              <DialogClose as-child><button type="button" class="h-9 rounded-lg border border-slate-200 px-3 text-sm font-semibold text-slate-600">{{ receiptEntryMode === 'UNORDERED' ? '返回收料入库' : receiptEntryMode === 'MANUAL' ? '返回待收订单' : '返回导入结果' }}</button></DialogClose>
              <button v-if="!currentReceipt" type="button" :disabled="selectedReceiptLines.length === 0 || savingReceipt || hasReceiptSplits" class="inline-flex h-9 items-center gap-2 rounded-lg border border-teal-300 bg-white px-4 text-[12px] font-bold text-teal-700 disabled:cursor-not-allowed disabled:opacity-50" @click="saveReceiptFeedback">
                <CheckCircle2 class="size-4" />{{ savingReceipt ? '正在入库…' : '确认入库' }}
              </button>
              <button v-else type="button" :disabled="currentReceipt.status !== 'PENDING_CONFIRMATION' || confirmingReceipt || hasReceiptSplits" class="inline-flex h-9 items-center gap-2 rounded-lg bg-teal-700 px-4 text-[12px] font-bold text-white disabled:cursor-not-allowed disabled:opacity-50" @click="confirmCurrentReceipt">
                <ShieldCheck class="size-4" />{{ receiptConfirmButtonLabel }}
              </button>
            </div>
          </div>
      </DialogContent>
    </DialogRoot>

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

    <CartonOrderDetailDialog v-if="orderDetailRow" data-testid="order-detail-overlay" order-actions :pinned="orderDetailPinned" :title="'订单明细 — ' + (orderDetailRecord?.order_kind && orderDetailRecord.order_kind !== 'REGULAR' && !orderDetailRecord.contract_no && !orderDetailRecord.item_no ? orderDetailRow.id : orderDetailRow.contractNo + ' / ' + orderDetailRow.itemNo)" @close="closeOrderDetails">
      <form v-if="orderDetailPinned && orderDetailRecord?.order_kind && orderDetailRecord.order_kind !== 'REGULAR' && (!orderDetailRecord.customer_code || !orderDetailRecord.contract_no || !orderDetailRecord.item_no) && orderDetailRecord.status === 'PENDING_SUPPLIER' && canIssuePurchaseOrders" class="flex flex-wrap items-end gap-3 border-b p-4 text-sm" @submit.prevent="saveOrderSupplement">
        <label v-if="!orderDetailRecord.customer_code">补录客户<select v-model="supplementCode" class="ml-2 rounded border p-2"><option value="">选择客户</option><option v-for="customer in orderCustomers" :key="customer.customer_code" :value="customer.customer_code">{{ customer.customer_name }}</option></select></label>
        <label v-if="!orderDetailRecord.contract_no">补录合同号<input v-model="supplementContract" aria-label="补录合同号" maxlength="128" class="ml-2 rounded border p-2"></label>
        <label v-if="!orderDetailRecord.item_no">补录货号<input v-model="supplementItem" aria-label="补录货号" maxlength="128" class="ml-2 rounded border p-2"></label>
        <label>补录原因<input v-model="supplementReason" aria-label="补录原因" required minlength="4" maxlength="500" class="ml-2 rounded border p-2"></label>
        <button type="submit" :disabled="!apiConnected || supplementBusy || !canSaveSupplement" class="rounded border px-3 py-2">保存补录资料</button>
      </form>
          <CartonOrderDetailContent :order="orderDetailRecord ?? undefined" :fields="[{ label: '客户', value: orderDetailRow.customer }, { label: '订单类型', value: specialKindLabels[orderDetailRecord?.order_kind || ''] || '正单' }, { label: '订单单号', value: orderDetailRow.id }, { label: '客户 PO', value: customerPoForOrder(orderDetailRow.id) || '未填写' }, { label: '产品名称', value: orderDetailRecord?.product_name || detailMissingValue }, { label: '产品订单数量', value: orderDetailRow.orderQuantity == null ? detailMissingValue : formatNumber(orderDetailRow.orderQuantity) }, { label: '状态', value: orderDetailRow.status }, { label: '下单日期', value: formatMonthDay(orderDetailRow.orderDate) }, { label: '客户要求交期', value: formatMonthDay(orderDetailRow.customerDueDate) || detailMissingValue }, { label: '计划交期', value: formatMonthDay(orderDetailRow.dueDate) }, { label: '备注', value: orderDetailRow.note || (detailMissingValue === '未填写' ? detailMissingValue : '—') }]" :rows="orderDetailRow.materials.map(material => ({ id: material.id, label: material.packagingType, quality: material.paperQuality, specification: material.specification, unit: material.unit, rule: orderDetailSourceLine(material)?.quantity_rule?.mode === 'PER_CARTON' ? quantityRuleLabel(orderDetailSourceLine(material)!) : material.unitsPerCarton == null ? detailMissingValue : formatUnitsPerCarton(material.unitsPerCarton), required: orderDetailRequiredQuantity(material), received: orderDetailReceivedQuantity(material), remaining: orderDetailRemainingQuantity(material), progress: orderDetailProgress(material), note: orderDetailPaperWeights(material.id), processNote: orderDetailSourceLine(material)?.process_note }))">
<template #status>

          <p v-if="orderDetailRecord && (orderDetailRecord.net_weight_kg != null || orderDetailRecord.gross_weight_kg != null)" class="px-5 py-2 text-xs text-slate-600">历史整单每箱净重：{{ orderDetailRecord.net_weight_kg ?? '未记录' }} kg · 毛重：{{ orderDetailRecord.gross_weight_kg ?? '未记录' }} kg</p>

          <CartonOrderScheduleHistory v-if="orderDetailPinned && orderDetailRecord && (orderDetailRecord.order_kind ?? 'REGULAR') === 'REGULAR' && orderDetailRecord.factory_id === selectedFactoryId && apiConnected && canReadRegularCarton"
            :key="specialViewerKey" :factory-id="selectedFactoryId" :order-no="orderDetailRecord.order_no" @source="openScheduleSource" />
          <details v-if="orderDetailPinned && orderDetailRecord" class="rounded-xl border p-3 text-xs"><summary class="cursor-pointer font-semibold">本单箱唛资料</summary><CartonQuickAssetLibrary :factory-id="selectedFactoryId" audience="warehouse" :document-context="mainDocument(orderDetailRecord)" :read-only="!apiConnected" /></details>

          <section v-if="orderDetailScheduleId" aria-label="订单排期差异" class="rounded-xl border border-slate-200 bg-slate-50 px-4 py-3 text-[12px]">
            <h3 class="font-semibold text-slate-700">排期差异</h3>
            <p v-if="detailScheduleDifference.loading" role="status" class="mt-1 text-slate-600">正在读取本单排期差异…</p>
            <div v-else-if="detailScheduleDifference.error" class="mt-1 text-amber-800">
              <p role="alert">排期差异暂未载入：{{ detailScheduleDifference.error }}</p>
              <button type="button" class="mt-1 font-semibold text-teal-800 underline" @click="detailScheduleRetry++">重试加载排期差异</button>
            </div>
            <p v-else-if="detailScheduleDifference.label" class="mt-1 break-words text-amber-800">{{ detailScheduleDifference.label }}</p>
            <p v-else class="mt-1 text-slate-600">未发现与排期有差异。</p>
          </section>

          <section aria-label="订单供应商接单信息" class="rounded-xl border border-slate-200 bg-slate-50 px-4 py-3 text-[12px]">
            <div class="flex flex-wrap items-center gap-2"><span class="font-semibold text-slate-600">供应商接单</span><span class="inline-flex rounded-full px-2 py-0.5 text-[11px] font-bold ring-1 ring-inset" :class="supplierAcceptanceTone(orderDetailRow.id)">{{ supplierAcceptance(orderDetailRow.id)?.label || '接单状态待同步' }}</span></div><p v-for="difference in supplierAcceptance(orderDetailRow.id)?.delivery_differences || []" :key="difference.order_line_id" class="mt-2 font-semibold text-amber-700">{{ difference.packaging_type }}：我方计划 {{ difference.planned_date }}，供应商承诺 {{ difference.promised_date }}，{{ difference.difference_days > 0 ? '延后' : '提前' }} {{ Math.abs(difference.difference_days) }} 天，请核对。</p>
            <p class="mt-2 break-words text-slate-500">{{ supplierAcceptanceDescription(orderDetailRow.id) }}</p>
          </section>

          </template>
</CartonOrderDetailContent>
      <template #footer><Button type="button" :disabled="!apiConnected" @click="openOrderDetailPurchaseOrder">查看采购单</Button></template>
    </CartonOrderDetailDialog>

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
    <div v-if="showOrderModal" data-testid="order-form-overlay" class="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/45 p-4">
      <CartonOrderEditorForm :title="editingOrderNo ? '修改纸箱合同订单 ' + editingOrderNo : '新建纸箱订单'" :description="editingOrderNo ? '待发送且尚未确认的订单可以修订，保存后生成新版本并保留原因。' : specialEditor ? '创建后可在订单台账复核并确认锁定。' : '先创建为待发送订单；复核无误后再从台账发给供应商。'" :busy="savingOrder" :disabled="Boolean(supplierOrderSource?.createdOrderNo)" :submit-disabled="!apiConnected || !(specialEditor ? canCreateSpecial : canIssuePurchaseOrders)" :close-label="editingOrderNo ? '关闭修改订单' : '关闭新建订单'" :back-label="editingOrderNo ? '返回' : '保存草稿并离开'" :submit-label="supplierOrderSource?.createdOrderNo ? '继续办理已保存订单' : editingOrderNo ? '保存订单修订' : orderCreateLabel" @submit="createLocalOrder()" @close="closeOrderForm">
          <section v-if="supplierOrderSource" aria-label="送货单补建订单来源" class="rounded-xl border border-teal-200 bg-teal-50 p-4 text-xs leading-6 text-teal-900">
            <strong>补录正单 · 原送货单 {{ supplierOrderSource.deliveryNoteNo }}</strong>
            <p>填写整张订单的全部纸品和总需求，可新增本次未送的纸品。本次送货只作为核对参考，产品数量不反推，总需求不自动按送货量填写。</p>
            <p v-for="paper in supplierOrderSource.papers" :key="paper.id">本次已送：{{ paper.packaging_type }} · {{ paper.paper_quality }} · {{ paper.specification }} · {{ paper.quantity }} {{ paper.unit }}</p>
            <p v-if="supplierOrderSource.createdOrderNo" class="font-semibold">订单 {{ supplierOrderSource.createdOrderNo }} 已保存；继续办理原单，不再新建。当前显示保存时的资料，修改请在订单台账办理。清空本机草稿不会删除已创建订单。</p>
            <p v-else>保存后先复核并确认锁定，再选择本次送货对应纸品关联，最后沿原送货单核实入库。日期请填写实际下单和交期，不按上传日期补猜。</p>
          </section>
          <div v-if="!editingOrderNo" data-testid="order-draft-status" class="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-blue-200 bg-blue-50 px-3 py-2 text-[11px] leading-5 text-blue-800">
            <p v-if="orderDraftNotice" role="status" class="font-semibold text-teal-700">{{ orderDraftNotice }}</p>
            <p :role="orderDraftStorageError ? 'alert' : 'status'" :class="orderDraftStorageError ? 'font-semibold text-red-700' : ''">{{ orderDraftStorageError || orderDraftStatus || '填写内容会自动保存为本机草稿，按当前账号和厂区分别保留；草稿尚未创建订单。' }}</p>
            <button v-if="hasStoredOrderDraft && !editingOrderNo && !supplierOrderSource?.createdOrderNo" type="button" :disabled="savingOrder" aria-label="继续上次新建订单草稿" class="shrink-0 rounded border border-teal-200 bg-white px-2 py-1 font-semibold text-teal-700 disabled:opacity-40" @click="resumeNewOrderDraft">继续上次草稿</button>
            <button type="button" :disabled="savingOrder" aria-label="清空新建订单草稿" class="shrink-0 rounded border border-blue-200 bg-white px-2 py-1 font-semibold disabled:opacity-40" @click="clearNewOrderDraft">清空草稿</button>
          </div>
          <div v-if="scheduleOrderSource" class="rounded-lg border border-teal-200 bg-teal-50 px-3 py-2 text-[11px] leading-5 text-teal-800"><p>来自业务排期 {{ scheduleOrderSource.filename }} · {{ scheduleOrderSource.row.source_sheet }} 第 {{ scheduleOrderSource.row.source_row }} 行。已带入下单资料，请补齐纸质、规格并核对后保存。</p><p v-if="scheduleOrderSource.row.schedule_identity_duplicate" class="font-bold text-amber-800">合同、货号和 SO#/Reference 在本批次重复，请核实是否为分批需求，确认前暂停下单订单。</p><p v-if="scheduleOrderSource.row.legacy_match_stale" class="font-bold text-amber-800">此旧批次的历史匹配不能直接证明该 SO 已下单，请核对原订单；重新导入原文件可刷新结果。</p><p v-if="scheduleDuplicateCandidates(scheduleOrderSource.row).length" class="font-bold text-amber-800">已有同 SO 候选订单：{{ scheduleDuplicateCandidates(scheduleOrderSource.row).map(order => order.order_no).join('、') }}。请核实是否需要再建一张订单。</p><p v-if="scheduleOtherPoCandidates(scheduleOrderSource.row).length" class="font-bold text-amber-800">同合同货号已有其他 PO 或未填 PO 的订单：{{ scheduleOtherPoCandidates(scheduleOrderSource.row).map(order => order.order_no).join('、') }}。请确认不是同一需求。</p><p v-if="scheduleOrderSource.row.order_type?.trim() === '加单'" aria-label="业务排期加单提示" class="font-bold text-amber-800">加单提示：本次下单来源于业务加单。</p><p v-if="!orderForm.customerCode" class="font-bold text-amber-800">原表客户尚未匹配本厂客户资料，请先选择正确客户。</p><p v-if="scheduleOrderSource.row.date_review_required" class="font-bold text-amber-800">原表日期需要人工确认：{{ scheduleOrderSource.row.source_customer_due_date || scheduleOrderSource.row.source_inspection_window }}，请填写完整交期。</p></div>
          <p v-if="copiedOrderNo" class="rounded-lg border border-teal-200 bg-teal-50 px-3 py-2 text-[11px] leading-5 text-teal-800">复制自订单 {{ copiedOrderNo }}，已带入 {{ orderForm.materials.length }} 条纸品资料。请核对本次合同、客户 PO、数量和纸品信息，并重新选择交期；保存后生成新的待发送订单。</p>
          <div v-if="editingOrderStructureLocked" class="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-[11px] font-semibold text-amber-800">该订单已确认锁定或发生正式收料，不能再保存修改。</div>
<CartonOrderMainFields :kind="editorKind" :kind-choices="orderEditorKinds" :type-locked="orderEditorKindLocked || orderEditorKinds.length === 1" hide-date @update:kind="switchNewOrderKind"><template #customer><CartonCustomerPicker :optional="specialEditor" v-model="orderForm.customerCode" v-model:search-text="orderDraftCustomerQuery" :customers="orderCustomers" :known-customers="customerRecords" :can-create="apiConnected && masterLoaded && masterWorkspace.can_manage && !responsibilityLoading && !responsibilityError" :disabled="editingOrderStructureLocked" @create="createOrderCustomer" @refresh="refreshResponsibilities" /></template>


              <label class="block space-y-1.5"><span class="text-[11px] font-bold text-slate-600">客户 PO（选填）</span><input v-model="orderForm.customerPo" aria-label="客户 PO" maxlength="128" :disabled="editingOrderStructureLocked" placeholder="同合同同货号时，用客户 PO 区分" class="h-10 w-full rounded-lg border border-slate-200 px-3 outline-none focus:border-teal-500 disabled:bg-slate-50"><CartonNumberRuleHint v-if="masterLoaded && orderForm.customerCode && orderForm.customerPo" :rule="orderMasterRules.customer_po_rule" :value="orderForm.customerPo" label="客户 PO" /><span v-else class="block text-[9px] text-slate-400">选填；格式规则可在基础资料按客户设置</span></label>
              <CartonMasterLookup :records="masterLoaded ? masterWorkspace.records : []" :customer="orderForm.customerCode" :query="orderForm.contractNo" field="contract" :disabled="editingOrderStructureLocked || !masterLoaded" @select="orderForm.contractNo = $event.code"><label class="space-y-1.5"><span class="text-[11px] font-bold text-slate-600">{{ specialEditor ? '合同号（选填）' : '合同号 *' }}</span><input v-model="orderForm.contractNo" aria-label="合同号" :disabled="editingOrderStructureLocked" placeholder="例如 SC700145365" class="h-10 w-full rounded-lg border border-slate-200 px-3 outline-none focus:border-teal-500 disabled:bg-slate-50 disabled:text-slate-500"></label><template #hint><CartonNumberRuleHint v-if="masterLoaded && orderForm.customerCode" :rule="masterDueRules(masterWorkspace.records, orderForm.customerCode).contract_rule" :value="orderForm.contractNo" label="合同号" /><span v-else class="mt-1.5 block text-[9px] text-slate-400">支持中英文、数字及 - _ . / # ( ) + &</span></template></CartonMasterLookup>
              <div class="relative space-y-1.5">
                <CartonMasterLookup :records="masterLoaded ? masterWorkspace.records : []" :customer="orderForm.customerCode" :query="orderForm.itemNo" field="item" :disabled="editingOrderStructureLocked || !masterLoaded" @select="applyMaster($event)"><label class="block space-y-1.5"><span class="text-[11px] font-bold text-slate-600">{{ specialEditor ? '货号（选填）' : '货号 *' }}</span><input v-model="orderForm.itemNo" aria-label="货号" :disabled="editingOrderStructureLocked" autocomplete="off" placeholder="例如 203302044" class="h-10 w-full rounded-lg border border-slate-200 px-3 outline-none focus:border-teal-500 disabled:bg-slate-50 disabled:text-slate-500" @focus="showHistoryItemSuggestions = historyItemSuggestionsLoading || historyItemSuggestions.length > 0" @keydown.esc="showHistoryItemSuggestions = false"></label><template #hint><CartonNumberRuleHint v-if="masterLoaded && orderForm.customerCode" :rule="masterDueRules(masterWorkspace.records, orderForm.customerCode).item_rule" :value="orderForm.itemNo" label="货号" /></template></CartonMasterLookup>
                <p v-if="historyItemSuggestionsError" role="alert" class="text-xs text-red-700">{{ historyItemSuggestionsError }}</p>
                <div v-if="!masterLoaded && showHistoryItemSuggestions && (historyItemSuggestionsLoading || historyItemSuggestions.length > 0)" class="absolute left-0 top-[60px] z-30 max-h-80 w-[min(42rem,90vw)] overflow-y-auto rounded-xl border border-teal-200 bg-white p-1.5 shadow-2xl" aria-label="历史货号候选">
                  <div v-if="historyItemSuggestionsLoading" class="px-3 py-3 text-[11px] font-semibold text-slate-500">正在查找近似历史货号…</div>
                  <button v-for="suggestion in historyItemSuggestions" :key="`${suggestion.customer_code}-${suggestion.item_no}`" type="button" :aria-label="`复用历史货号 ${suggestion.item_no} ${suggestion.customer_name}`" class="block w-full rounded-lg px-3 py-2.5 text-left hover:bg-teal-50" @mousedown.prevent="applyHistoryItemSuggestion(suggestion)">
                    <span class="flex flex-wrap items-center gap-2"><span class="font-mono text-[12px] font-bold text-slate-950">{{ suggestion.item_no }}</span><span class="rounded-full bg-teal-50 px-2 py-0.5 text-[9px] font-bold text-teal-700">{{ historyItemMatchLabel(suggestion.match_type) }}</span><span class="text-[11px] font-semibold text-slate-700">{{ suggestion.product_name || '未记录产品名称' }}</span></span>
                    <span class="mt-1 block text-[10px] text-slate-500">{{ suggestion.customer_name }} · 最近 {{ suggestion.latest_order_no }} / {{ formatMonthDay(suggestion.latest_order_date) }} · {{ suggestion.lines.length }} 条纸品 · 历史 {{ suggestion.order_count }} 单</span>
                    <span class="mt-1 block truncate text-[10px] text-slate-400">{{ suggestion.lines.map((line) => `${line.packaging_type} ${line.paper_quality} ${line.specification}`).join('；') }}</span>
                  </button>
                </div>
                <span v-if="selectedHistoryItemSource" class="block text-[9px] font-semibold text-teal-700">已复用 {{ selectedHistoryItemSource.latest_order_no }}；本次合同、数量和日期仍需单独填写</span><span v-else class="block text-[9px] text-slate-400">输入货号后，可在下方选择本客户的基础资料；不同配置请逐项核对</span>
              </div>
              <CartonMasterLookup :records="masterLoaded ? masterWorkspace.records : []" :customer="orderForm.customerCode" :query="orderForm.productName" field="product" :disabled="editingOrderStructureLocked || !masterLoaded" @select="applyMaster($event)"><label class="space-y-1.5"><span class="text-[11px] font-bold text-slate-600">{{ specialEditor ? '产品名称（选填）' : '产品名称 *' }}</span><input v-model="orderForm.productName" aria-label="产品名称" :disabled="editingOrderStructureLocked" placeholder="例如 仿真消防车" class="h-10 w-full rounded-lg border border-slate-200 px-3 outline-none focus:border-teal-500 disabled:bg-slate-50 disabled:text-slate-500"></label></CartonMasterLookup>
              <label class="space-y-1.5"><span class="text-[11px] font-bold text-slate-600">产品订单数量{{ orderForm.quantityBasis === 'EXPLICIT' ? '（选填）' : ' *' }}</span><input v-model.number="orderForm.orderQuantity" aria-label="订单数量" type="number" min="1" placeholder="请填写实际数量" :disabled="editingOrderStructureLocked" class="h-10 w-full rounded-lg border border-slate-200 px-3 outline-none focus:border-teal-500 disabled:bg-slate-50 disabled:text-slate-500"></label>
              <div class="grid gap-4 sm:col-span-2 sm:grid-cols-3">
                <label class="space-y-1.5"><span class="text-[11px] font-bold text-slate-600">下单日期</span><input v-model="orderForm.orderDate" aria-label="下单日期" type="date" :disabled="editingOrderStructureLocked" class="h-10 w-full rounded-lg border border-slate-200 px-3 outline-none focus:border-teal-500 disabled:bg-slate-50 disabled:text-slate-500"></label>
                <label class="space-y-1.5"><span class="text-[11px] font-bold text-slate-600">{{ specialEditor ? '客户交期（选填）' : '客户交期 *' }}</span><input v-model="orderForm.customerDueDate" aria-label="客户交期" type="date" :min="orderForm.orderDate || undefined" class="h-10 w-full rounded-lg border border-blue-200 px-3 outline-none focus:border-blue-500"><span v-if="editingOrderRecord && !editingOrderRecord.customer_due_date && !orderForm.customerDueDate" class="block text-[9px] text-slate-400">历史订单未记录，可在本次修改时补充</span></label>
                <label class="space-y-1.5"><span class="text-[11px] font-bold text-slate-600">{{ specialEditor ? '计划交期 *' : orderForm.quantityBasis === 'EXPLICIT' ? supplierOrderSource ? '计划交期（请核实）' : '计划交期（原表）' : '计划交期' }}</span><input v-model="orderForm.dueDate" aria-label="计划交期" type="date" :required="specialEditor" :disabled="editingOrderStructureLocked" class="h-10 w-full rounded-lg border border-teal-200 bg-white px-3 font-semibold text-teal-800 outline-none focus:border-teal-500 disabled:bg-slate-50 disabled:text-slate-500" @input="orderForm.quantityBasis === 'EXPLICIT' || (orderDueDateManual = true)"><span class="block text-[9px] text-slate-500">{{ specialEditor ? '请填写本单纸品的计划交期' : orderForm.quantityBasis === 'EXPLICIT' ? supplierOrderSource ? '按原订单实际计划填写，不用送货日期代替' : '保留原表计划，不自动覆盖' : orderDueDateManual ? `已手动调整；默认按客户交期减 ${orderLeadDays} 个自然日` : `默认按客户交期减 ${orderLeadDays} 个自然日，可手动改` }}</span></label>
                <button v-if="!editingOrderNo && !orderForm.customerDueDate && orderMasterRules.customer_days != null" type="button" class="text-left text-xs text-teal-700 sm:col-span-3" @click="orderForm.customerDueDate = dateOffsetIso(orderForm.orderDate, orderMasterRules.customer_days)">采纳建议客户交期 {{ dateOffsetIso(orderForm.orderDate, orderMasterRules.customer_days) }}（请先核对客户要求）</button>
                <p v-if="orderSafetyLeadWarning" role="alert" class="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-[10px] font-semibold text-red-700 sm:col-span-3">{{ orderSafetyLeadWarning }}</p>
                <div class="flex flex-wrap items-center gap-2 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-800 sm:col-span-3">
                  <label class="flex items-center gap-2 font-bold"><input v-model="orderForm.rush" type="checkbox" aria-label="急单" class="size-4 rounded border-red-300">急单（供应商优先处理）</label>
                  <input v-if="orderForm.rush" v-model="orderForm.rushReason" maxlength="80" aria-label="急单原因" placeholder="原因（选填），例如客户临时确认、来不及提前下单" class="h-8 min-w-[14rem] flex-1 rounded border border-red-200 bg-white px-2 text-xs font-normal text-slate-700">
                  <span v-if="orderForm.rush" class="text-[10px] text-red-700">加急只提醒供应商优先处理，不改变计划交期；供应商确认收到后本厂可见。</span>
                </div>
              </div>
            <template v-if="specialEditor">
              <label class="space-y-1.5 text-xs">提报人（选填）<input v-model="orderForm.requesterName" aria-label="提报人" maxlength="128" :disabled="editingOrderStructureLocked" class="h-10 w-full rounded-lg border px-3"></label>
              <label class="space-y-1.5 text-xs">使用车间（选填）<select v-model="orderForm.workshopId" aria-label="使用车间" :disabled="editingOrderStructureLocked" class="h-10 w-full rounded-lg border px-3"><option value="">未填写</option><option v-for="place in workshops" :key="place.id" :value="place.id">{{ place.code }}</option></select></label>
            </template>
            </CartonOrderMainFields>

          <div v-if="responsibilityLoading || responsibilityError || !orderCustomers.length" class="text-xs">
            <p v-if="responsibilityLoading" role="status" class="text-slate-500">正在核对客户授权…</p>
            <p v-else-if="responsibilityError" role="alert" class="text-red-700">客户责任范围读取失败：{{ responsibilityError }}；请重新点选客户后重试。</p>
            <p v-else-if="!orderCustomers.length" class="text-amber-700">当前没有可操作客户，请联系负责人或主管核对；获授权后重新点选客户即可更新。</p>
          </div>
          <CartonMasterOrderAssist v-if="masterLoaded && orderForm.quantityBasis !== 'EXPLICIT'" :records="masterWorkspace.records" :customer="orderForm.customerCode" :item="orderForm.itemNo" :contract="orderForm.contractNo" :product="orderForm.productName" :disabled="editingOrderStructureLocked" :lines="orderForm.materials.map(l => ({ packaging_type: l.packagingType, paper_quality: l.paperQuality, specification: l.specification, dimension_unit: l.dimensionUnit, unit: l.unit, usage_quantity: l.quantityRule?.mode === 'PER_CARTON' ? null : l.unitsPerCarton, quantity_rule: reusableQuantityRule(l.quantityRule), net_weight_kg: l.netWeight == null || l.netWeight === '' ? null : l.netWeight, gross_weight_kg: l.grossWeight == null || l.grossWeight === '' ? null : l.grossWeight }))" @select="applyMaster" />
          <p v-else-if="masterError" class="text-xs text-amber-700">基础资料暂未读到，可稍后刷新；{{ masterError }}</p>
<CartonOrderPaperSection :disabled="editingOrderStructureLocked" :guidance="editingOrderNo ? '尺寸单位按每条纸品分别保存；更正单位保留规格数字，不做数值换算。' : '优先带出基础资料的规格和单位；本单可逐项选择尺寸单位，规格数字不会自动换算。'" @add="addOrderMaterialLine"><template #help><p class="mt-0.5 text-[10px] text-slate-500">{{ orderForm.quantityBasis === 'EXPLICIT' ? supplierOrderSource ? '逐项填写整张订单的纸品总需求；可补齐其他纸品，每箱个数和产品数量选填。本次送货只关联对应纸品，未送数量仍待收。' : '按历史纸品需求数量登记；每箱个数选填，不用反推产品数量。缺失纸质、规格可先保存，确认锁定前须补齐。' : '默认自动计算，数量可直接修改；手动数量会保留，点击“恢复自动”重新计算。' }}</p></template><CartonOrderPaperEditor v-for="(material, index) in orderForm.materials" :key="material.id" :index="index" process-notes :note-source="material" v-model:process-note="material.processNote" v-model:packaging="material.packagingType" v-model:quality="material.paperQuality" v-model:specification="material.specification" :format-order-specification="!editingOrderNo" v-model:dimension="material.dimensionUnit" v-model:unit="material.unit" :packaging-options="orderPackagingOptions" :quality-options="paperQualitySuggestions" :specification-options="specificationSuggestions" :unit-options="orderUnitOptions" :preferred-unit="newPaperDimensionUnit" dimension-editable allow-millimeters :disabled="editingOrderStructureLocked" @update:packaging="suggestOrderQuantityMode(material, index)" @remove="removeOrderMaterialLine(index)">
                <template #basis>                  <label v-if="material.quantityRule?.mode !== 'PER_CARTON'" class="min-w-0 space-y-1.5"><span class="block whitespace-nowrap text-[11px] font-bold leading-4 text-slate-500">{{ orderForm.quantityBasis === 'EXPLICIT' ? '装箱数（选填）' : '每箱装产品数 *' }}</span><input v-model.number="material.unitsPerCarton" :aria-label="`每箱个数 ${index + 1}`" type="number" min="0.00000001" step="any" :disabled="editingOrderStructureLocked" class="h-9 w-full rounded-lg border border-slate-200 bg-white px-2 text-right outline-none focus:border-teal-500 disabled:bg-slate-100"></label>
                  <div v-else class="min-w-0 space-y-1.5"><span class="block text-[11px] font-bold leading-4 text-slate-500">配套方式</span><div class="flex h-9 items-center text-xs text-slate-500">按箱配套</div></div>
</template>
                <template #quantity><CartonOrderQuantityField :index="index" :disabled="editingOrderStructureLocked" :calculated="orderForm.quantityBasis !== 'EXPLICIT'" :manual="material.quantityRule?.manual_quantity != null" :model-value="orderForm.quantityBasis === 'EXPLICIT' ? material.requiredQuantity : material.quantityRule?.manual_quantity ?? orderFormDemands[index]?.actual" @update:model-value="value => orderForm.quantityBasis === 'EXPLICIT' ? material.requiredQuantity = Number(value) : manualOrderQuantity(material, value)" @restore="restoreOrderQuantity(material)" /></template>
                <div v-if="orderForm.quantityBasis !== 'EXPLICIT'" class="space-y-2 border-t border-slate-200/70 pt-3"><CartonQuantityRuleInput v-model="material.quantityRule" :lines="orderFormQuantityLines" :index="index" :disabled="editingOrderStructureLocked" /><p v-if="orderFormDemands[index]?.error" role="alert" class="text-xs text-red-700">{{ orderFormDemands[index]?.error }}</p><p v-else-if="material.quantityRule?.manual_quantity != null" class="text-xs text-slate-500">自动参考 {{ orderFormDemands[index]?.automatic }} {{ material.unit }}，本次按手动数量下单。</p></div>
                <CartonPaperWeightFields v-if="showPaperWeightInputs(material.packagingType, material.quantityRule?.mode)" :net="material.netWeight" :gross="material.grossWeight" :index="index" :disabled="editingOrderStructureLocked" @update:net="material.netWeight = $event ?? ''" @update:gross="material.grossWeight = $event ?? ''" />
              </CartonOrderPaperEditor>
              <p class="text-xs text-slate-500">纸箱净重为每箱货物不含包装的重量，毛重为含包装的整箱重量，单位 kg；两项选填，毛重不得小于净重。卡类及按箱配套纸品无需填写重量；选择货号包装资料可带入，保存后不随基础资料修改。</p>
            </CartonOrderPaperSection>
          <datalist id="carton-paper-quality-history"><option v-for="value in paperQualitySuggestions" :key="value" :value="value" /></datalist>
          <datalist id="carton-specification-history"><option v-for="value in specificationSuggestions" :key="value" :value="value" /></datalist>

          <CartonOrderNoteField v-model="orderForm.note" />
          <div v-if="editingOrderNo" class="space-y-1.5">
            <label class="block text-[11px] font-bold text-slate-600">修改原因（选填）</label>
            <CartonReasonQuickPicks v-model="orderChangeReason" :options="CARTON_REASON_PRESETS.orderModify" :disabled="savingOrder" />
            <textarea v-model="orderChangeReason" aria-label="订单修改原因" rows="2" maxlength="500" placeholder="可点选上方常见理由，或自行补充说明（选填）" class="w-full rounded-lg border border-amber-200 bg-amber-50/60 px-3 py-2 outline-none focus:border-amber-500"></textarea>
          </div>
        <template #feedback><p v-if="orderFeedbackMessage" ref="orderFeedbackElement" data-testid="order-save-feedback" role="alert" aria-live="polite" class="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs font-semibold leading-5 text-red-700">{{ orderFeedbackMessage }}</p><p v-else class="text-[10px] text-slate-500">{{ editingOrderNo ? '保存后版本号递增并写入修改原因。' : '创建后仍可修改、追加或取消；必须另行“确认订单并锁定”后才允许入库。' }}</p></template>
      </CartonOrderEditorForm>
      <CartonSchedulePurchaseCheck v-if="purchaseCheckGeneration !== null && scheduleOrderSource" :sources="[scheduleOrderSource.row]"
        @close="purchaseCheckGeneration = null" @confirm="confirmSchedulePurchase" />
    </div>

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

    <CartonOrderActionDialog v-if="submitSupplierOrderNo || bulkSubmitSupplierOrderNos.length" :title="bulkSubmitSupplierOrderNos.length ? '批量发送 ' + selectedSubmittableOrderCount + ' 张待发送订单' : '发送订单 ' + submitSupplierOrderNo + ' 给供应商'" :description="bulkSubmitSupplierOrderNos.length ? '发送后订单进入已确认锁定状态，同一供应商的本批订单自动合并为一张采购单并下载，同时显示在供应商协同。' : '发送后订单进入已确认锁定状态，首次采购单同步生成并出现在供应商协同；Excel 可从采购单历史重新下载。'" :busy="submittingSupplierOrder" close-label="关闭发送订单" back-label="返回检查" submit-label="发给供应商" submit-aria="执行发送订单给供应商" @close="closeSubmitSupplierDialog" @submit="confirmSubmitSupplierOrder"><div class="rounded-xl border border-amber-200 bg-amber-50 p-4 text-xs font-semibold leading-6 text-amber-900">此操作会锁定普通编辑：确认锁定后客户、合同、货号和纸品资料不可直接修改；有权限的仓管或主管可继续追加，也可减少尚未入库且未进入待确认收料单的数量。</div></CartonOrderActionDialog>

    <div v-if="dateAdjustmentOrder" class="fixed inset-0 z-[60] flex items-center justify-center bg-slate-950/45 p-4" @click.self="!dateAdjustmentBusy && (dateAdjustmentOrder = null)">
      <CartonOrderAdjustmentForm action="date" :order-no="dateAdjustmentOrder.order_no" :busy="dateAdjustmentBusy" customer-date-enabled :customer-date-required="Boolean(dateAdjustmentOrder.customer_due_date)" v-model:customer-date="dateAdjustmentCustomerDue" v-model:due-date="dateAdjustmentDue" :manual-plan="dateAdjustmentManualPlan" :planned-date="dateAdjustmentPlan" :min-date="dateAdjustmentOrder.order_date" v-model:reason="dateAdjustmentReason" guidance="仅修改交期；沿用原订单提前天数，保留原数量和纸品。" :date-help="dateAdjustmentManualPlan ? '历史未记录客户交期时无需猜测补填' : '客户交期减原订单 ' + (dateAdjustmentOrder.safety_lead_days ?? DEFAULT_CARTON_SAFETY_LEAD_DAYS) + ' 个自然日'" :submit-label="dateAdjustmentOrder.status === 'CONFIRMED' ? '保存交期' : '保存并同步供应商'" @submit="confirmDateAdjustment" @close="dateAdjustmentOrder = null" />
    </div>

    <CartonOrderActionDialog v-if="undoOrder" title="撤销补单并回补库存" description="选择尚未发货的补单，系统将原仓位的坏损扣库冲回并通知东康停供。" submit-label="撤销补单并回补库存" reason-label="撤销原因" v-model:reason="undoReason" :busy="undoBusy" :disabled="!apiConnected" danger @submit="confirmUndoReplenishment" @close="undoOrder = null">
      <label>补单版本 <select v-model="undoIssue" :disabled="undoBusy"><option v-for="issue in undoOrder.undoable_replenishments" :key="issue.issue_id" :value="issue.issue_id">{{ issue.document_no }}</option></select></label>
    </CartonOrderActionDialog>
    <CartonOrderActionDialog v-if="cancelOrderNo" :title="cancelOrderNo === '__BULK__' ? '批量取消 ' + selectedOrders.length + ' 张订单' : '取消订单 ' + cancelOrderNo" :description="cancelOrderNo === '__BULK__' ? '仅无收料及在途送货的订单可批量取消，全部校验通过后一次生效。已发布订单会产生停止通知，供应商确认收到后才可删除。' : '取消后暂停继续执行并保留原订单。已发布订单会产生停止通知，供应商确认收到后才可删除；此回执不代表费用争议已解决。'" :busy="cancellingOrder" danger close-label="关闭取消订单" reason-label="取消原因" reason-aria="订单取消退单原因" reason-optional :reason-presets="CARTON_REASON_PRESETS.orderCancel" v-model:reason="cancelOrderReason" :submit-label="cancelOrderNo === '__BULK__' ? '确认批量取消' : '确认取消'" @close="cancelOrderNo = ''" @submit="confirmCancelOrder" />

    <CartonPurchaseOrderDialog v-if="purchaseOrderDialogNo" :order-no="purchaseOrderDialogNo" :context="purchaseOrderContextRecord" :loading="loadingPurchaseOrderContext" :generating="issuingPurchaseOrder" :downloading-id="downloadingPurchaseOrderIssueId" :exporting="Boolean(exportingOrderNo)" :can-generate="apiConnected && canIssuePurchaseOrders && responsibleForOrder(purchaseOrderDialogNo)" reference-enabled @close="closePurchaseOrderDialog" @generate="issuePendingPurchaseOrder" @download="downloadPurchaseOrderIssue" @batch="downloadPurchaseOrderBatch" @reference="exportCumulativePurchaseOrderReference" />

    <CartonHistoryImportDialog v-if="historyImportFile" :file="historyImportFile" :factory-id="selectedFactoryId" @close="historyImportFile = null" @imported="completeHistoryImport" />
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
        <h2 class="text-lg font-bold">{{ receiptCorrectionTarget.status === 'POSTED' ? '整单冲销入库' : '作废待确认收料单' }}</h2>
        <p class="mt-2 text-sm text-slate-600">收料单 {{ receiptCorrectionTarget.receipt_no }} · 送货单 {{ receiptCorrectionTarget.delivery_note_no }}</p>
        <p class="mt-3 rounded-lg bg-amber-50 p-3 text-sm text-amber-800">{{ receiptCorrectionTarget.status === 'POSTED' ? '本操作会冲销这张收料单的全部明细，并恢复关联订单的待收数量。已锁账、库存不足或金额无法对平时会阻止操作。' : '本单尚未入库，作废会释放待确认数量，不改变库存。' }}原单长期保留；处理后可重新登记正确信息。</p>
        <ul class="my-3 divide-y divide-slate-100 text-sm"><li v-for="line in receiptCorrectionTarget.lines" :key="line.id" class="flex justify-between gap-3 py-2"><span>{{ line.contract_no }} / {{ line.item_no }} · {{ line.packaging_type }} {{ line.paper_quality }}</span><strong class="whitespace-nowrap">{{ formatNumber(Number(line.effective_quantity)) }} {{ line.unit }}</strong></li></ul>
        <div class="space-y-1.5">
          <label class="block text-sm font-semibold">{{ receiptCorrectionTarget.status === 'POSTED' ? '冲销原因（选填）' : '作废原因（必填）' }}</label>
          <CartonReasonQuickPicks v-if="receiptCorrectionTarget.status === 'POSTED'" v-model="receiptCorrectionReason" :options="CARTON_REASON_PRESETS.receiptReversal" :disabled="receiptCorrectionBusy" />
          <textarea v-model="receiptCorrectionReason" :disabled="receiptCorrectionBusy" :aria-required="receiptCorrectionTarget.status === 'PENDING_CONFIRMATION'" aria-label="收料纠错原因" rows="3" maxlength="2000" class="mt-1 w-full rounded-lg border border-slate-200 p-3 text-sm" :placeholder="receiptCorrectionTarget.status === 'POSTED' ? '可点选上方常见理由，或自行补充说明（选填）' : '说明录错的信息及作废原因（必填）'"></textarea>
        </div>
        <p v-if="receiptCorrectionError" role="alert" class="my-3 text-sm text-red-600">{{ receiptCorrectionError }}</p>
        <div class="mt-4 flex justify-end gap-3"><button type="button" :disabled="receiptCorrectionBusy" class="h-9 rounded-lg border px-4" @click="receiptCorrectionTarget = null">取消</button><button type="submit" :disabled="receiptCorrectionBusy" class="h-9 rounded-lg bg-red-600 px-4 font-bold text-white disabled:opacity-50">{{ receiptCorrectionBusy ? '正在处理…' : receiptCorrectionTarget.status === 'POSTED' ? '确认整单冲销' : '确认作废' }}</button></div>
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
        <form role="dialog" aria-modal="true" aria-labelledby="inventory-price-title" class="w-full max-w-lg rounded-2xl bg-white p-5 shadow-xl" @submit.prevent="confirmClosingPrice">
          <h2 id="inventory-price-title" class="text-lg font-bold">核实入库单价</h2>
          <p class="mt-2 text-sm text-slate-600">{{ pricingTarget.document_no }} · {{ pricingTarget.item_no }} · {{ pricingTarget.packaging_type }}</p>
          <p class="mt-2 text-xs text-slate-600">依据期初导入凭证核实这批库存的成本，单价按下方币种和单位填写。</p>
          <p v-if="!canManageClosingPrices" class="mt-3 text-sm text-amber-800">请由本厂有月结权限的同事填写单价和依据。</p>
          <label class="mt-4 block text-sm font-semibold">单价（{{ pricingTarget.currency }} / {{ pricingTarget.unit }}）<input v-model="pricingAmount" :disabled="pricingBusy || !canManageClosingPrices" aria-label="核实入库单价" type="text" inputmode="decimal" class="mt-2 h-10 w-full rounded-lg border border-slate-200 px-3"></label>
          <label v-if="pricingAmount !== '' && Number(pricingAmount) === 0" class="mt-3 flex items-center gap-2 text-sm"><input v-model="pricingZeroConfirmed" :disabled="pricingBusy || !canManageClosingPrices" aria-label="确认免费物料" type="checkbox">已核实为免费物料，实际单价为 0</label>
          <div class="mt-4 space-y-1.5">
            <label class="block text-sm font-semibold">核价依据（选填）</label>
            <CartonReasonQuickPicks v-model="pricingReason" :options="CARTON_REASON_PRESETS.priceCorrection" :disabled="pricingBusy || !canManageClosingPrices" />
            <textarea v-model="pricingReason" :disabled="pricingBusy || !canManageClosingPrices" aria-label="核价依据" maxlength="500" rows="3" placeholder="可点选上方常见理由，或补充期初清单/原始报价（选填）" class="mt-1 w-full rounded-lg border border-slate-200 p-3 text-sm" />
          </div>
          <p v-if="pricingFeedback" role="alert" class="mt-3 text-sm text-red-600">{{ pricingFeedback }}</p>
          <div class="mt-5 flex justify-end gap-2"><button type="button" :disabled="pricingBusy" class="h-9 rounded-lg border px-4" @click="pricingTarget = null">取消</button><button type="submit" :disabled="pricingBusy || !canManageClosingPrices" class="h-9 rounded-lg bg-teal-700 px-4 font-semibold text-white disabled:opacity-40">{{ pricingBusy ? '保存中…' : '确认单价' }}</button></div>
        </form>
      </div>
  </main>
  <CartonOrderDetailDialog v-if="scheduleMarkPreview && canReadAnyMarks" :title="`排期箱唛资料 · ${scheduleMarkPreview.contract}`" close-label="关闭排期箱唛资料" :description="scheduleMarkPreview.policy === 'ASSET_V1' ? '列入有效关联的待处理、待确认及已确认原件；资料状态不代表 QC 放行，也不影响下单。' : '仅列入分类为已确认可用的关联原文件；资料分类不代替 QC 放行，也不影响下单。'" @close="scheduleMarkPreview = null">
    <CartonQuickAssetLibrary :factory-id="selectedFactoryId" audience="warehouse" :document-context="scheduleMarkPreview.context" read-only />
  </CartonOrderDetailDialog>
    <CartonSpecialStockActionDialog v-if="orderStockActionTarget" :key="`${selectedFactoryId}:${specialViewerKey}:${customerViewScope}:${orderStockActionTarget.id}:${orderStockActionTarget.action}:${Boolean(orderStockActionTarget.regularOrder)}`" :factory-id="selectedFactoryId" :request-id="orderStockActionTarget.id" :request-no="orderStockActionTarget.requestNo" :action="orderStockActionTarget.action" :regular-order="orderStockActionTarget.regularOrder" :viewer-key="specialViewerKey" @close="orderStockActionTarget = null" @changed="orderStockActionChanged" />
    <CartonOrderBatchActionDialog v-model:open="unifiedBatchOpen" :factory-id="selectedFactoryId" :viewer-key="specialViewerKey" :action="unifiedBatchAction" :entries="unifiedBatchEntries" @saved="unifiedBatchSaved" />
    <CartonOrderDetailDialog v-if="schedulePickerOpen" narrow title="选择同货号分组" close-label="关闭分组选择"
      description="按当前批次的客户和货号选取可下单排期，每批最多 100 条。"
      @close="schedulePickerOpen = false" @close-auto-focus="closeBatchStepFocus">
      <label class="grid gap-1 text-sm">查找客户或货号<input v-model="scheduleItemSearch" type="search" aria-label="查找货号组" class="h-9 rounded-lg border border-input px-3"></label>
      <div v-for="group in matchingScheduleItemGroups" :key="group.key" class="space-y-1 border-b border-border py-2 text-xs">
        <strong>{{ group.customer }} · {{ group.item }}</strong><p>可下单 {{ group.rows.length }} 条 · 筛选内 {{ groupWithinFilters(group).length }} 条 · 已选 {{ group.rows.filter(row => selectedScheduleRowIds.includes(row.id)).length }} 条</p>
        <button type="button" :aria-label="`选择分组 ${group.customer} ${group.item}`" :disabled="scheduleBatchStartDisabled" class="rounded-lg border px-3 py-2 font-semibold text-teal-800 disabled:opacity-40" @click="openScheduleBatchPicker(group)">挑选排期</button>
      </div>
      <p v-if="!matchingScheduleItemGroups.length" class="text-sm text-muted-foreground">当前批次没有匹配的可下单分组。</p>
    </CartonOrderDetailDialog>
    <CartonScheduleBatchPicker v-if="scheduleBatchPicker" :customer="scheduleBatchPicker.customer" :item="scheduleBatchPicker.item"
      :rows="schedulePickerRows" :excluded="schedulePickerGroup?.blocked ?? new Map()" :anchor-id="scheduleBatchPicker.anchorId"
      :can-return="!scheduleBatchPicker.anchorId" :replaces-selection="schedulePickerReplacesSelection" :unavailable="scheduleBatchStartDisabled" :error="schedulePickerNextError"
      @back="backToScheduleGroups" @close="scheduleBatchPicker = null" @close-auto-focus="closeBatchStepFocus"
      @next="ids => startPickedScheduleBatch(scheduleBatchPicker!.groupKey, ids)" />
    <CartonOrderDetailDialog v-if="draftChoice" narrow title="还有一份未提交的批量草稿" close-label="关闭草稿选择"
      description="可接着填旧草稿，也可以放弃旧草稿，从这次选的排期重新填写。"
      @close="draftChoice = null" @close-auto-focus="closeBatchStepFocus">
      <p class="text-sm">本次选择：{{ batchCandidates.groups.get(draftChoice.groupKey)?.item }} · {{ draftChoice.ids.length }} 条排期</p>
      <p v-if="draftChoiceError" role="alert" class="text-sm text-red-700">{{ draftChoiceError }}</p>
      <div class="mt-3 flex flex-wrap justify-end gap-2">
        <button type="button" :disabled="scheduleBatchStartDisabled" class="rounded-lg border px-3 py-2 text-sm disabled:opacity-40" @click="resolveDraftChoice(false)">继续旧草稿</button>
        <button type="button" :disabled="scheduleBatchStartDisabled" class="rounded-lg bg-teal-700 px-3 py-2 text-sm font-semibold text-white disabled:opacity-40" @click="resolveDraftChoice(true)">放弃旧草稿，按这次选的排期重开</button>
      </div>
    </CartonOrderDetailDialog>
    <CartonScheduleSourceDialog v-if="previewScheduleSource" :key="specialViewerKey" :factory-id="selectedFactoryId"
      :batch-id="previewScheduleSource.batch_id" :sheet="previewScheduleSource.source_sheet" :row="previewScheduleSource.source_row" :folded="previewScheduleSource.folded" @source="openScheduleSource" @close="previewScheduleSource = null" />
    <CartonScheduleBatchDialog v-model:open="scheduleBatchOpen" :effective-selection="showScheduleSummary" :factory-id="selectedFactoryId" :viewer-key="specialViewerKey" :identity-key="batchIdentityKey" :selection="scheduleBatchSelection" :expected-draft="expectedScheduleDraft" :default-dimension="newPaperDimensionUnit" @saved="scheduleBatchSaved" @remove-source="removeScheduleBatchSource" @close-auto-focus="restoreScheduleBatchFocus" />
    <CartonBatchAppendDialog v-model:open="batchAppendOpen" :factory-id="selectedFactoryId" :viewer-key="specialViewerKey" :identity-key="batchIdentityKey" :selection="batchAppendSelection" @saved="result => batchOrderSaved(result)" />
    <CartonOrderImportDialog v-model:open="demandImportOpen" :file="demandImportFile" :mode="newImportMode" :factory-id="selectedFactoryId" :viewer-key="specialViewerKey" :identity-key="batchIdentityKey" @saved="result => batchOrderSaved(result, true)" @close-auto-focus="restoreOrderImportFocus" />
    <CartonOrderDetailDialog v-if="specialPreviewRequest" data-testid="special-order-detail-preview" :pinned="false" :title="'订单明细 — ' + specialPreviewRequest.request_no"><CartonSpecialRequests :factory-id="selectedFactoryId" :viewer-key="specialViewerKey" mode="detail" :preview-request="specialPreviewRequest" /></CartonOrderDetailDialog>
    <CartonOrderDetailDialog v-if="specialDialogOpen" title="历史订单明细" @close="specialDialogOpen = false">
      <CartonSpecialRequests :factory-id="selectedFactoryId" :viewer-key="specialViewerKey" :request-id="specialDetailId" :receiving="activeTab === 'receipts' && canReviewSupplierDeliveries" @changed="refreshDemo" @open-delivery="specialDialogOpen = false" />
    </CartonOrderDetailDialog>

</template>

<style scoped>
.receipt-document-fields > label,
.receipt-document-fields input {
  min-width: 0;
}
.receipt-document-fields input {
  height: 2.5rem;
}
.receipt-review-table,
.receipt-review-table tbody,
.receipt-review-totals,
.receipt-review-totals tr,
.receipt-review-totals td {
  display: block;
  width: 100%;
}
.receipt-review-table { position: relative; }
.receipt-review-table thead { top: 0; left: 0; }
.receipt-review-row {
  position: relative;
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0.875rem 1rem;
  padding: 1rem;
}
.receipt-review-row > td {
  min-width: 0;
  align-self: start;
  overflow-wrap: anywhere;
}
.receipt-review-row > td[data-label]::before {
  display: block;
  margin-bottom: 0.375rem;
  color: #64748b;
  font-size: 0.75rem;
  font-weight: 600;
  line-height: 1rem;
  text-align: left;
  content: attr(data-label);
}
.receipt-paper-select {
  position: absolute;
  top: 1rem;
  left: 1rem;
}
.receipt-paper-identity,
.receipt-paper-material,
.receipt-source {
  grid-column: 1 / -1;
}
.receipt-paper-identity { order: 0; }
.has-paper-selection .receipt-paper-identity { padding-left: 1.75rem; }
.receipt-paper-material { order: 1; }
.receipt-source { order: 2; }
.receipt-delivered { order: 3; }
.receipt-price { order: 4; }
.receipt-actual { order: 5; }
.receipt-damaged { order: 6; }
.receipt-rejected { order: 7; }
.receipt-unusable { order: 8; }
.receipt-effective {
  order: 9;
  grid-column: 1 / -1;
  border-top: 1px solid #e2e8f0;
  padding-top: 0.75rem;
}
.receipt-review-row > td > input,
.receipt-price > div,
.receipt-paper-identity > div,
.receipt-paper-material > div {
  width: 100%;
  min-width: 0;
}
.receipt-review-row input:not([type='checkbox']),
.receipt-review-row select {
  min-width: 0;
  max-width: 100%;
  height: 2.25rem;
  font-size: 0.875rem;
}
.receipt-price > div { text-align: left; }
.receipt-location :deep(.min-w-64),
.receipt-location :deep(.min-w-40) { min-width: 0; }
.receipt-location :deep(.min-w-40) { flex: 1; }
.receipt-location :deep(input[aria-label='分仓入库数量']) { flex: 0 0 5rem; }
.receipt-location :deep(input[aria-label='仓库及仓位']) { font-size: 0.875rem; }
@media (min-width: 640px) {
  .receipt-review-row { grid-template-columns: repeat(3, minmax(0, 1fr)); }
  .receipt-paper-identity { grid-column: span 2; }
  .receipt-paper-material { grid-column: span 1; }
  .receipt-source { grid-column: 1 / -1; }
  .receipt-effective { grid-column: span 1; }
  .receipt-effective {
    border-top: 1px solid #e2e8f0;
    padding-top: 0.75rem;
  }
}
@media (min-width: 1024px) {
  .receipt-review-row { grid-template-columns: repeat(14, minmax(0, 1fr)); }
  .receipt-paper-identity { grid-column: span 4; }
  .receipt-paper-material { grid-column: span 7; }
  .receipt-source { grid-column: span 2; order: 3; }
  .receipt-effective { grid-column: span 1; order: 4; border-top: 0; padding-top: 0; }
  .receipt-delivered { grid-column: span 2; order: 5; }
  .derived-manual-quantity .receipt-delivered { grid-column: span 4; }
  .receipt-price { grid-column: span 4; order: 6; }
  .receipt-actual { grid-column: span 2; order: 7; }
  .receipt-damaged { grid-column: span 2; order: 8; }
  .receipt-rejected { grid-column: span 2; order: 9; }
  .receipt-unusable { grid-column: span 2; order: 10; }
}

.weekly-schedule-table th,
.weekly-schedule-table td {
  padding: 0.625rem 0.75rem;
  vertical-align: top;
  overflow-wrap: anywhere;
}
.weekly-schedule-table th:first-child,
.weekly-schedule-table td:first-child {
  padding-inline: 0.5rem;
}

.huakang-a-weekly-schedule tr.schedule-selected > td { background-color: var(--color-teal-50, #f0fdfa); }
.huakang-a-weekly-schedule tr.schedule-selected > td:first-child { box-shadow: inset 3px 0 0 var(--color-teal-700, #0f766e); }
.huakang-a-weekly-schedule th:last-child { text-align: left; }
.huakang-a-weekly-schedule td[data-label="下单 / 提示"] > div:first-child {
  flex-wrap: wrap;
  justify-content: flex-start;
}
/* Below the desktop table breakpoint, the shared layout shows labelled fields. */
@container (min-width: 901px) {
  .huakang-a-weekly-schedule { min-width: 75rem !important; }
  .huakang-a-weekly-schedule .schedule-select-col { width: 2.25rem; }
  .huakang-a-weekly-schedule .schedule-customer-col { width: auto; }
  .huakang-a-weekly-schedule .schedule-order-col { width: 9.5rem; }
  .huakang-a-weekly-schedule .schedule-manual-col { width: 6.5rem; }
  .huakang-a-weekly-schedule .schedule-actions-col { width: 12rem; }
}

@media (min-width: 1280px) {
  .receipt-order-ledger-grid {
    grid-template-columns:
      minmax(0, 0.65fr)
      minmax(0, 0.6fr)
      minmax(0, 0.95fr)
      minmax(0, 0.7fr)
      minmax(0, 0.95fr)
      minmax(0, 0.75fr)
      8.75rem
      6rem
      6.25rem
      9rem;
  }
}

@media (min-width: 1280px) {
  .order-ledger-grid {
    grid-template-columns:
      minmax(0, 0.65fr)
      minmax(4.25rem, 0.45fr)
      minmax(0, 0.78fr)
      minmax(0, 0.55fr)
      minmax(0, 0.85fr)
      minmax(0, 0.54fr)
      7.75rem
      7.5rem
      7.5rem
      14.5rem;
  }
}

.inventory-balance-table td { overflow-wrap: anywhere; }
@media (max-width: 1023px) {
  .inventory-balance-table colgroup, .inventory-balance-table thead { display: none; }
  .inventory-balance-table, .inventory-balance-table tbody { display: block; width: 100%; }
  .inventory-balance-table tr { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); padding: 8px; }
  .inventory-balance-table td { min-width: 0; text-align: left; padding: 6px; }
  .inventory-balance-table td:nth-child(3), .inventory-balance-table td:nth-child(4), .inventory-balance-table td:nth-child(5), .inventory-balance-table td:nth-child(11), .inventory-balance-table td[colspan] { grid-column: 1 / -1; }
  .inventory-balance-table td:nth-child(6)::before { content: '仓位'; }
  .inventory-balance-table td:nth-child(7)::before { content: '累计入库'; }
  .inventory-balance-table td:nth-child(8)::before { content: '累计出库'; }
  .inventory-balance-table td:nth-child(9)::before { content: '当前结余'; }
  .inventory-balance-table td:nth-child(10)::before { content: '到货情况'; }
  .inventory-balance-table td::before { display: block; font-size: 10px; color: #64748b; margin-bottom: 4px; }
}

.carton-order-filters :deep(.carton-filter-fields) { grid-template-columns:repeat(3,minmax(0,1fr)); }
.carton-order-filters :deep(.carton-filter-extra) { grid-template-columns:repeat(4,minmax(0,1fr)); }
@media(max-width:639px) { .carton-order-filters :deep(.carton-filter-fields) { grid-template-columns:repeat(2,minmax(0,1fr)); } }
</style>
