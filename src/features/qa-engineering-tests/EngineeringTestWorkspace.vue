<script setup lang="ts">
import { computed, inject, nextTick, onBeforeUnmount, ref, watch, type Component } from 'vue'
import { RouterLink, routerKey } from 'vue-router'
import {
  ArrowDown,
  ArrowLeft,
  Building2,
  ChevronDown,
  ChevronUp,
  ClipboardList,
  FileText,
  FlaskConical,
  List,
  Plus,
  RefreshCw,
  Search,
  SlidersHorizontal,
  Upload,
  X,
} from '@lucide/vue'
import Button from '@/components/ui/button/Button.vue'
import AccountMenu from '@/components/layout/AccountMenu.vue'
import type { FactoryContextId } from '@/data/enterpriseMock'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import {
  Drawer,
  DrawerContent,
  DrawerDescription,
  DrawerHeader,
  DrawerTitle,
} from '@/components/ui/drawer'
import { useAppStore } from '@/stores/app'
import { useAuthStore } from '@/stores/auth'
import {
  QA_FACTORY_LABEL,
  QA_TEST_STAGES,
  QA_TEST_TYPES,
  QA_VERDICT_LABEL,
  addDays,
  appendTimeline,
  createEngineeringTest,
  displayStatusMeta,
  filterEngineeringTests,
  isTestComplete,
  nextReportNo,
  recordVerdict,
  replaceTest,
  shanghaiToday,
  testTypeDefinition,
  withMeasuredValue,
  withVisualResult,
} from './catalog'
import { createDemoEngineeringTests } from './demoData'
import { buildCsv, parseCsv } from './csv'
import CreateReportTableDialog from './CreateReportTableDialog.vue'
import DepartmentApplication from './applications/DepartmentApplication.vue'
import { applicationScopeFor, isApplicationFactory } from './applications/factory'
import { readTestPlan } from './applications/testPlan'
import { exportCustomerTable, tableApplication } from './applications/reportWorkbook'
import ConvertStageDialog from './ConvertStageDialog.vue'
import EngineeringTestTable from './EngineeringTestTable.vue'
import NewTestDrawer from './NewTestDrawer.vue'
import PeriodReportDialog from './PeriodReportDialog.vue'
import PeriodExportDialog from './PeriodExportDialog.vue'
import { buildPeriodReport, type PeriodKind, type PeriodReport } from './periodReport'
import ReportPreviewDialog from './ReportPreviewDialog.vue'
import TestDetail from './TestDetail.vue'
import EpReportEditor from './ep/EpReportEditor.vue'
import { newPaperReport } from './paper/report'
import { newSaltReport } from './salt/report'
import { emptyReport, loadEpAssets, newEpReport, setReportCell } from './ep/report'
import { epReportName, type ReportKind, type ReportSample } from './ep/reportName'
import { completeWorkbookPair, convertWorkbookPair, downloadReportWorkbook, newWorkbookId, openLocalWorkbook, stageWorkbook, type StageWorkbook } from './ep/localWorkbook'
import { loadWorkbookRecords, persistWorkbookChanges, workbookRecordPrefix } from './ep/localMaster'
import { savedSample, useWorkbookFiles } from './ep/useWorkbookFiles'
import { getWorkbookFiles } from './ep/localWorkbook'
import type {
  EpReportData,
  QaEngineeringTest,
  QaEngineeringTestDraft,
  QaEngineeringTestInlineDraft,
  QaEngineeringTestListStatus,
  QaEngineeringTestPreset,
  QaEngineeringTestStage,
  QaEngineeringTestType,
  QaItemResult,
} from './types'

type QaViewKey = 'applications' | 'all' | 'stage' | 'salt' | 'paper' | 'transport'

interface QaViewState {
  query: string
  typeFilter: QaEngineeringTestType | 'all'
  yearFilter: string
  page: number
  activeStage: QaEngineeringTestStage
  workbenchExpanded: boolean
  actionMessage?: string
  scrollTop?: number
}

const appStore = useAppStore()
const auth = useAuthStore()
const router = inject(routerKey, null)
const applicationScope = computed(() => applicationScopeFor(auth.currentUser, appStore.activeFactoryId))
const today = shanghaiToday()
const pageSize = 10

const records = ref(loadWorkbookRecords(createDemoEngineeringTests(today)))
function setRecords(next: QaEngineeringTest[]) {
  persistWorkbookChanges(records.value, next)
  records.value = next
}
function syncWorkbookRecords(event: StorageEvent) {
  if (!event.key || event.key.startsWith(workbookRecordPrefix)) records.value = loadWorkbookRecords(records.value)
}
window.addEventListener('storage', syncWorkbookRecords)
function defaultView(factory: FactoryContextId): QaViewKey {
  return isApplicationFactory(factory) ? 'applications' : 'all'
}
const activeView = ref<QaViewKey>(defaultView(appStore.activeFactoryId))
const showsTests = computed(() => activeView.value !== 'applications')
const workbenchExpanded = ref(true)
const testList = ref<HTMLElement>()
const activeStage = ref<QaEngineeringTestStage>('EP')
const typeFilter = ref<QaEngineeringTestType | 'all'>('all')
const yearFilter = ref('all')
const query = ref('')
const page = ref(1)
const loading = ref(false)
const editingId = ref('')
const draft = ref<QaEngineeringTestInlineDraft | null>(null)
const detailOpen = ref(false)
const selectedId = ref('')
const disableTarget = ref<QaEngineeringTest | null>(null)
const deleteTarget = ref<QaEngineeringTest | null>(null)
const bulkDeleteOpen = ref(false)
const bulkDeleteIds = ref<string[]>([])
const selectedIds = ref<string[]>([])
const newDrawerOpen = ref(false)
let drawerSession = 0
const epEditor = ref<{ initial: EpReportData } | null>(null)
const epBusy = ref(false)
const epFeedback = ref<{ workbookId: string; message: string }>()
const reportOpen = ref(false)
const reportPeriod = ref<PeriodKind | null>(null)
const exportKind = ref<PeriodKind | null>(null)
const exportError = ref('')
const createTableOpen = ref(false)
const creatingTable = ref(false)
const createTableCustomerId = ref('zuru')
const newTestPreset = ref<QaEngineeringTestPreset>({})
const convertOpen = ref(false)
const conversionBusy = ref(false)
const conversionError = ref('')
const conversionSourceId = ref('')
const importInput = ref<HTMLInputElement | null>(null)
const lastRefreshed = ref(new Date())
const toast = ref<{ message: string; tone: 'success' | 'error' } | null>(null)

let toastTimer: ReturnType<typeof setTimeout> | undefined
let returnFocus: HTMLElement | null = null
let restoringViewState = false
const viewStates = new Map<QaViewKey, QaViewState>()

const activeFactoryId = computed(() => appStore.activeFactoryId)
const groupScope = computed(() => activeFactoryId.value === 'group')
const factoryLabel = computed(() => QA_FACTORY_LABEL[activeFactoryId.value] ?? activeFactoryId.value)
const QA_FACTORY_OPTIONS = [
  { id: 'huaxing', label: '华兴' },
  { id: 'huakang-a', label: '华康A' },
  { id: 'huakang-b', label: '华康B' },
  { id: 'huakang-c', label: '华康C' },
  { id: 'huakang-d', label: '华康D' },
  { id: 'huadeng', label: '华登' },
] as const satisfies ReadonlyArray<{ id: FactoryContextId; label: string }>

// An existing link can still point to a factory outside this menu. Do not
// display the first choice as active or change the factory without a selection.
const factorySelection = computed(() => groupScope.value ? 'group'
  : QA_FACTORY_OPTIONS.find(option => option.id === activeFactoryId.value)?.id ?? '')

function onFactoryChange(event: Event) {
  const select = event.target as HTMLSelectElement
  const factoryId = QA_FACTORY_OPTIONS.find(option => option.id === select.value)?.id
  select.value = factorySelection.value
  if (!factoryId || factoryId === activeFactoryId.value) return
  if (router) {
    const { query, hash } = router.currentRoute.value
    void router.replace({ query: { ...query, factory: factoryId }, hash })
  } else {
    appStore.setRequestedFactoryContext(factoryId)
    appStore.setActiveFactory(factoryId)
    const url = new URL(window.location.href)
    url.searchParams.set('factory', factoryId)
    window.history.replaceState(window.history.state, '', url)
  }
}

const qaCenterRoute = computed(() => ({
  path: '/modules/qa',
  query: groupScope.value ? {} : { factory: activeFactoryId.value },
}))
const viewTabs: ReadonlyArray<{ value: QaViewKey; label: string; title?: string; icon: Component }> = [
  { value: 'applications', label: '各部门申请表', icon: ClipboardList },
  { value: 'all', label: '全部测试单', icon: List },
  { value: 'stage', label: 'EP/FEP/PP', icon: FlaskConical },
  { value: 'salt', label: '盐雾测试报告', icon: FileText },
  { value: 'paper', label: '水溶模胶纸老化/跌落', title: '水溶模胶纸做老化/跌落测试报告', icon: FileText },
  { value: 'transport', label: '运输报告', icon: FileText },
]
const viewStatus = computed<QaEngineeringTestListStatus>(() => (
  activeView.value === 'stage' ? 'active' : 'all'
))
const viewStage = computed<QaEngineeringTestStage | 'all'>(() => (
  activeView.value === 'stage' ? activeStage.value : 'all'
))
const viewTypes = computed<QaEngineeringTestType[] | undefined>(() => {
  if (activeView.value === 'salt') return ['salt-spray']
  if (activeView.value === 'paper') return ['aging', 'drop']
  if (activeView.value === 'transport') return ['transport']
  return undefined
})
const currentViewLabel = computed(() => (
  viewTabs.find(tab => tab.value === activeView.value)?.label ?? '全部测试单'
))
const reportKind = computed<ReportKind | undefined>(() => {
  const view = activeView.value
  if (view === 'stage') return activeStage.value
  if (view === 'salt' || view === 'paper' || view === 'transport') return view
})

function snapshotViewState(): QaViewState {
  return {
    query: query.value,
    typeFilter: typeFilter.value,
    yearFilter: yearFilter.value,
    page: page.value,
    activeStage: activeStage.value,
    workbenchExpanded: workbenchExpanded.value,
    actionMessage: actionMessage.value,
    scrollTop: typeof window === 'undefined' ? 0 : window.scrollY,
  }
}

function jumpToTestList() {
  testList.value?.scrollIntoView?.({ block: 'start', behavior: 'instant' })
  testList.value?.focus({ preventScroll: true })
}

async function switchView(next: QaViewKey) {
  if (applicationScope.value) window.scrollTo({ top: 0, behavior: 'instant' })
  if (next === activeView.value) return
  viewStates.set(activeView.value, snapshotViewState())
  activeView.value = next
  const state = viewStates.get(next) ?? {
    query: '',
    typeFilter: 'all',
    yearFilter: 'all',
    page: 1,
    activeStage: 'EP',
    workbenchExpanded: true,
  }
  restoringViewState = true
  query.value = state.query
  typeFilter.value = state.typeFilter
  yearFilter.value = state.yearFilter
  page.value = state.page
  activeStage.value = state.activeStage
  workbenchExpanded.value = state.workbenchExpanded
  editingId.value = ''
  draft.value = null
  selectedIds.value = []
  reportPeriod.value = null
  await nextTick()
  restoringViewState = false
  actionMessage.value = state.actionMessage ?? `已切换到${currentViewLabel.value}，当前 ${total.value} 条。`
  if (!applicationScope.value) window.scrollTo({ top: state.scrollTop ?? 0 })
}

function resetAllViewState() {
  if (activeView.value !== 'all') viewStates.set(activeView.value, snapshotViewState())
  activeView.value = 'all'
  viewStates.delete('all')
  workbenchExpanded.value = true
  restoringViewState = true
  query.value = ''
  typeFilter.value = 'all'
  yearFilter.value = 'all'
  page.value = 1
  activeStage.value = 'EP'
  editingId.value = ''
  draft.value = null
  selectedIds.value = []
  void nextTick(() => { restoringViewState = false })
}

const { fileStates, displayRecords, refresh: refreshWorkbookFiles } = useWorkbookFiles(records, activeFactoryId)
const scopedRecords = computed(() => filterEngineeringTests(
  displayRecords.value,
  { status: 'all', type: 'all', query: '' },
  activeFactoryId.value,
))
const filteredRecords = computed(() => filterEngineeringTests(
  displayRecords.value,
  {
    status: viewStatus.value,
    type: typeFilter.value,
    types: viewTypes.value,
    excludeDisabled: activeView.value === 'salt' || activeView.value === 'paper' || activeView.value === 'transport',
    stage: viewStage.value,
    year: yearFilter.value,
    query: query.value,
  },
  activeFactoryId.value,
))
const total = computed(() => filteredRecords.value.length)
const convertCandidates = computed(() => groupScope.value ? [] : scopedRecords.value.filter(record => (
  !record.disabled
  && record.type === 'ep' && !record.epReport?.kind && Boolean(record.epWorkbookId)
  && QA_TEST_STAGES.includes(record.stage)
  && (record.status === 'pending' || record.status === 'testing')
)))
const actionMessage = ref(`已载入${factoryLabel.value} ${scopedRecords.value.length} 条演示测试单；周报/月报与列表均按当前厂区计算。`)
const pageCount = computed(() => Math.max(1, Math.ceil(total.value / pageSize)))
const pagedRecords = computed(() => filteredRecords.value.slice((page.value - 1) * pageSize, page.value * pageSize))
const selectedRecord = computed(() => displayRecords.value.find(record => record.id === selectedId.value) ?? null)
const filtersActive = computed(() => (
  activeView.value !== 'all'
  || typeFilter.value !== 'all'
  || yearFilter.value !== 'all'
  || query.value.trim() !== ''
))
const yearOptions = computed(() => [...new Set(scopedRecords.value.map(record => record.createdAt.slice(0, 4)))]
  .filter(Boolean)
  .sort((left, right) => right.localeCompare(left)))
const groupHint = '集团视图仅做跨厂汇总。切换右上角厂区后可新增、编辑和停用测试单。'

interface PeriodScope {
  prefix: string
  types?: QaEngineeringTestType[]
  stages?: QaEngineeringTestStage[]
}

const periodScope = computed<PeriodScope>(() => {
  if (activeView.value === 'stage') {
    return { prefix: 'EP FEP PP', stages: ['EP', 'FEP', 'PP'] }
  }
  if (activeView.value === 'salt') {
    return { prefix: '盐雾测试', types: ['salt-spray'] }
  }
  if (activeView.value === 'paper') {
    return { prefix: '水溶模胶纸老化/跌落', types: ['aging', 'drop'] }
  }
  if (activeView.value === 'transport') {
    return { prefix: '运输', types: ['transport'] }
  }
  return { prefix: '' }
})

const periodRecords = computed(() => scopedRecords.value.filter(record => (
  (!periodScope.value.types || periodScope.value.types.includes(record.type))
  && (!periodScope.value.stages || periodScope.value.stages.includes(record.stage))
)))

function periodLabel(kind: PeriodKind | 'selection') {
  const prefix = periodScope.value.prefix
  const label = { week: '周报', month: '月报', selection: '自选汇总' }
  return (prefix ? prefix + ' ' : '') + label[kind]
}

const periodSummaries = computed(() => (['week', 'month'] as const).map(kind => ({
  ...buildPeriodReport(kind, today, periodRecords.value, today),
  label: periodLabel(kind),
})))
const reportSummary = computed(() => periodSummaries.value.find(period => period.kind === reportPeriod.value) ?? null)

function openPeriodReport(kind: PeriodKind) {
  reportPeriod.value = kind
}

function openPeriodExport(kind: PeriodKind) {
  exportError.value = ''
  exportKind.value = kind
}

watch([activeFactoryId, activeView], () => { exportKind.value = null })

const lastRefreshedLabel = computed(() => new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai',
  hour: '2-digit',
  minute: '2-digit',
  second: '2-digit',
  hourCycle: 'h23',
}).format(lastRefreshed.value))

watch([activeStage, typeFilter, yearFilter, query], () => {
  if (restoringViewState) return
  page.value = 1
  editingId.value = ''
  draft.value = null
  selectedIds.value = []
})

watch(pageCount, (count) => {
  if (page.value > count) page.value = count
})

watch(activeFactoryId, factory => {
  convertOpen.value = false
  createTableOpen.value = false
  epEditor.value = null
  viewStates.clear()
  workbenchExpanded.value = true
  activeView.value = defaultView(factory)
  page.value = 1
  editingId.value = ''
  draft.value = null
  selectedIds.value = []
  query.value = ''
  typeFilter.value = 'all'
  yearFilter.value = 'all'
  detailOpen.value = false
  newDrawerOpen.value = false
  reportOpen.value = false
  selectedId.value = ''
  selectedIds.value = []
  disableTarget.value = null
  deleteTarget.value = null
  reportPeriod.value = null
  activeStage.value = 'EP'
  actionMessage.value = `已切换到${factoryLabel.value}，共 ${scopedRecords.value.length} 条测试单。`
})

onBeforeUnmount(() => {
  if (toastTimer) clearTimeout(toastTimer)
  window.removeEventListener('storage', syncWorkbookRecords)
})

function showToast(message: string, tone: 'success' | 'error' = 'success') {
  toast.value = { message, tone }
  if (toastTimer) clearTimeout(toastTimer)
  toastTimer = setTimeout(() => { toast.value = null }, 3400)
}

function clearFilters() {
  activeStage.value = 'EP'
  typeFilter.value = 'all'
  yearFilter.value = 'all'
  query.value = ''
}

async function refreshAll() {
  if (loading.value) return
  epEditor.value = null
  loading.value = true
  actionMessage.value = '正在刷新 QA 工程测试数据，重新计算周报/月报与列表...'
  editingId.value = ''
  draft.value = null
  detailOpen.value = false
  reportOpen.value = false
  selectedId.value = ''
  selectedIds.value = []
  disableTarget.value = null
  deleteTarget.value = null
  reportPeriod.value = null
  exportKind.value = null
  await new Promise(resolve => setTimeout(resolve, 420))
  records.value = loadWorkbookRecords(createDemoEngineeringTests(today))
  await refreshWorkbookFiles()
  page.value = 1
  lastRefreshed.value = new Date()
  loading.value = false
  actionMessage.value = `已刷新${factoryLabel.value} ${scopedRecords.value.length} 条演示测试单，周报/月报与列表已同步。`
  showToast('周报/月报统计与列表已同步刷新（演示数据）。')
}

function openDetail(id: string) {
  const record = records.value.find(candidate => candidate.id === id)
  if (!record) return
  returnFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null
  selectedId.value = id
  detailOpen.value = true
}

function onDetailOpen(open: boolean) {
  detailOpen.value = open
  if (!open) {
    selectedId.value = ''
    void nextTick(() => returnFocus?.focus?.())
  }
}

function startEdit(id: string) {
  const record = records.value.find(candidate => candidate.id === id)
  if (!record || record.disabled) return
  editingId.value = id
  draft.value = { owner: record.owner, priority: record.priority, dueDate: record.dueDate }
}

function patchDraft(patch: Partial<QaEngineeringTestInlineDraft>) {
  if (!draft.value) return
  draft.value = { ...draft.value, ...patch }
}

function cancelEdit() {
  editingId.value = ''
  draft.value = null
}

function saveEdit() {
  const record = records.value.find(candidate => candidate.id === editingId.value)
  if (!record || !draft.value) return
  const owner = draft.value.owner.trim()
  if (!owner) {
    showToast('负责人不能为空。', 'error')
    return
  }
  if (!draft.value.dueDate) {
    showToast('请选择要求完成日期。', 'error')
    return
  }
  const nextDraft = { ...draft.value, owner }
  setRecords(replaceTest(records.value, record.id, current => appendTimeline({
    ...current,
    owner: nextDraft.owner,
    priority: nextDraft.priority,
    dueDate: nextDraft.dueDate,
  }, 'QA 工程测试员 · 演示', '行内更新测试单', `负责人 ${nextDraft.owner} · 优先级 ${nextDraft.priority === 'urgent' ? '加急' : '普通'} · 交期 ${nextDraft.dueDate}`)))
  editingId.value = ''
  draft.value = null
  showToast(`已更新 ${record.id}。`)
  actionMessage.value = `已更新 ${record.id} 的负责人、优先级或要求完成日期。`
}

function requestDisable(id: string) {
  disableTarget.value = records.value.find(record => record.id === id) ?? null
}

function confirmDisable() {
  const record = disableTarget.value
  if (!record) return
  setRecords(replaceTest(records.value, record.id, current => appendTimeline({
    ...current,
    disabled: true,
  }, 'QA 工程测试员 · 演示', '停用测试单', '保留历史与报告，不计入在测、待审核和逾期统计')))
  disableTarget.value = null
  editingId.value = ''
  draft.value = null
  showToast(`${record.id} 已停用，可在列表中重新启用。`)
  actionMessage.value = `${record.id} 已停用，仍保留历史与报告。`
}

function enableRecord(id: string) {
  setRecords(replaceTest(records.value, id, current => appendTimeline({
    ...current,
    disabled: false,
  }, 'QA 工程测试员 · 演示', '启用测试单', '恢复计入在测、待审核和逾期统计')))
  showToast(`${id} 已启用。`)
  actionMessage.value = `${id} 已重新启用。`
}

function updateItem(itemId: string, payload: { value?: number | null; result?: QaItemResult | null }) {
  const record = selectedRecord.value
  if (!record || record.disabled || record.status === 'review' || record.status === 'archived') return
  setRecords(replaceTest(records.value, record.id, (current) => {
    const items = current.items.map((item) => {
      if (item.id !== itemId) return item
      return payload.value !== undefined
        ? withMeasuredValue(item, payload.value)
        : withVisualResult(item, payload.result ?? null)
    })
    const next = { ...current, items }
    return current.status === 'pending'
      ? appendTimeline({ ...next, status: 'testing' }, current.owner, '开始测试并录入实测')
      : next
  }))
}

function saveDraft() {
  const record = selectedRecord.value
  if (!record || record.disabled) return
  setRecords(replaceTest(records.value, record.id, current => appendTimeline(current, current.owner, '保存草稿')))
  showToast('草稿已保存。')
}

async function submitForReview() {
  const record = selectedRecord.value
  if (!record || record.disabled || !['pending', 'testing'].includes(record.status)) return
  if (!isTestComplete(record)) {
    showToast('还有测试项未判定，完成全部实测后才能提交。', 'error')
    return
  }
  let digest: string | undefined
  let sample = record.sample
  if (record.epWorkbookId) {
    try {
      const saved = (await getWorkbookFiles([record.epWorkbookId]))[record.epWorkbookId]
      digest = saved?.digest
      if (!digest || !saved || saved.error || !saved.cover) throw new Error()
      sample = savedSample(record, saved)
    } catch {
      showToast('暂时无法确认送审版本，请在 WPS 中保存后重试。', 'error')
      return
    }
    const latest = selectedRecord.value
    if (latest?.id !== record.id || latest.disabled || !['pending', 'testing'].includes(latest.status) || !isTestComplete(latest)) return
  }
  setRecords(replaceTest(records.value, record.id, current => appendTimeline({
    ...current,
    sample,
    epReviewDigest: digest,
    status: 'review',
    verdict: recordVerdict(current),
  }, current.owner, '提交审核', digest ? '已核对 WPS 工作表' : undefined)))
  showToast('已提交审核，实测值锁定。')
}

function approveTest() {
  const record = selectedRecord.value
  if (!record || record.disabled) return
  const verdict = recordVerdict(record)
  if (!verdict) {
    showToast('测试项尚未全部判定，不能归档。', 'error')
    return
  }
  const reportNo = nextReportNo(records.value, today)
  setRecords(replaceTest(records.value, record.id, current => appendTimeline({
    ...current,
    status: 'archived',
    verdict,
    archivedAt: today,
    reportNo,
    reviewer: current.reviewer === '待指派' ? 'QA 主管 · 林' : current.reviewer,
  }, 'QA 主管 · 林（演示）', '审核通过，报告归档', verdict === 'fail' ? '判定不合格，已通知工程与业务复判' : '测试项与证据符合要求')))
  showToast(`已归档，报告号 ${reportNo}。`)
}

function returnTest(reason: string) {
  const record = selectedRecord.value
  if (!record || record.disabled) return
  setRecords(replaceTest(records.value, record.id, current => appendTimeline({
    ...current,
    status: 'testing',
    verdict: null,
    epReviewVersion: undefined,
    epReviewDigest: undefined,
    returnReason: reason,
  }, 'QA 主管 · 林（演示）', '审核退回', reason)))
  showToast('已退回测试员补充测试或证据。')
}

function createTest(testDraft: QaEngineeringTestDraft, epReport?: EpReportData, workbookId?: string) {
  if (groupScope.value) {
    showToast('集团视图不能新增，请先切换到具体厂区。', 'error')
    return
  }
  const factoryId = activeFactoryId.value as Exclude<typeof activeFactoryId.value, 'group'>
  const record = createEngineeringTest(testDraft, records.value, factoryId, today)
  if (epReport) record.epReport = epReport
  if (workbookId) record.epWorkbookId = workbookId
  setRecords([record, ...records.value])
  resetAllViewState()
  newDrawerOpen.value = false
  selectedId.value = record.id
  detailOpen.value = true
  showToast(`已创建 ${record.id}（演示，仅当前页面）。`)
  actionMessage.value = `已创建 ${record.id}，当前厂区共 ${scopedRecords.value.length} 条测试单。`
}

function openNewTest(preset: QaEngineeringTestPreset = {}) {
  if (groupScope.value) {
    showToast('集团视图不能新增，请先切换到具体厂区。', 'error')
    return
  }
  newTestPreset.value = preset
  drawerSession++
  newDrawerOpen.value = true
}

function openPaperTest() {
  openNewTest({ type: 'aging', protocol: 'paper-01', customer: '银辉' })
}

function openCreateTable(customerId = 'zuru') {
  toast.value = null
  createTableCustomerId.value = customerId
  createTableOpen.value = true
}

async function openEpTest(draft: QaEngineeringTestDraft) {
  if (activeFactoryId.value === 'group' || epBusy.value) return
  const factory = activeFactoryId.value
  const session = drawerSession
  const initial = draft.protocol === 'paper-01' ? newPaperReport(factory, draft, draft.note, draft.documentName)
    : draft.type === 'salt-spray' ? newSaltReport(factory, draft, draft.note, draft.documentName)
    : newEpReport(factory, draft.epFormat)
  if (!initial.kind) {
    setReportCell(initial, '1!H6', draft.customer.trim() || '银辉')
    if (draft.documentName) initial.documentName = draft.documentName
    setReportCell(initial, '1!B6', draft.name)
    setReportCell(initial, '1!E6', draft.sku)
    initial.cells['1!K8'] = draft.source
    initial.cells['1!E8'] = String(draft.quantity)
    initial.cells['1!A37'] = draft.note
  }
  if (!initial.documentName) initial.documentName = epReportName(initial)
  const id = newWorkbookId()
  await useEpWorkbook(id, initial, false, async () => {
    const [record] = await registerWorkbooks(factory, [{ id, report: initial, draft }])
    if (!record || factory !== activeFactoryId.value || session !== drawerSession || !newDrawerOpen.value) return
    resetAllViewState()
    newDrawerOpen.value = false
    openDetail(record.id)
  })
}

function workbookReadOnly(record: QaEngineeringTest) {
  return groupScope.value || record.disabled || record.status === 'review' || record.status === 'archived'
}

async function viewTest(record: QaEngineeringTest) {
  if (!record.epWorkbookId) {
    openDetail(record.id)
    return
  }
  if (epBusy.value) return
  const report = record.epReport ?? emptyReport(record.sample.factoryId)
  await useEpWorkbook(record.epWorkbookId, report, true, undefined, workbookReadOnly(record), record.epReviewDigest)
}

async function openSavedEpReport() {
  const record = selectedRecord.value
  if (!record || (!['ep', 'salt-spray'].includes(record.type) && record.epReport?.kind !== 'paper') || epBusy.value) return
  if (record.epWorkbookId) {
    await viewTest(record)
    return
  }
  const readOnly = workbookReadOnly(record)
  const salt = record.type === 'salt-spray'
  const initial = record.epReport ?? (salt ? newSaltReport(record.sample.factoryId, record.sample) : readOnly
    ? emptyReport(record.sample.factoryId)
    : newEpReport(record.sample.factoryId))
  if (!record.epReport && !salt) {
    setReportCell(initial, '1!B6', record.sample.name)
    setReportCell(initial, '1!E6', record.sample.sku)
    setReportCell(initial, '1!H6', record.sample.customer)
    initial.cells['1!K8'] = record.sample.source
    initial.cells['1!E8'] = String(record.sample.quantity)
    if (record.stage !== 'EP') {
      initial.checks[1] = false
      initial.checks[record.stage === 'FEP' ? 2 : 3] = true
    }
  }
  if (readOnly) {
    if (initial.kind) { reportOpen.value = true; return }
    epEditor.value = { initial }
    return
  }
  const id = newWorkbookId()
  const output = { ...initial, documentName: initial.documentName || epReportName(initial) }
  await useEpWorkbook(id, output, false, () => {
    const current = records.value.find(row => row.id === record.id && row.sample.factoryId === record.sample.factoryId)
    if (current && !current.epWorkbookId) setRecords(replaceTest(records.value, current.id, row => ({ ...row, epWorkbookId: id, epReport: output })))
  })
}

async function useEpWorkbook(id: string, report: EpReportData, reopen: boolean, onReady?: () => void | Promise<void>, preview = false, expectedDigest?: string) {
  epBusy.value = true
  epFeedback.value = undefined
  try {
    const factoryId = activeFactoryId.value
    const scope = applicationScope.value
    const output = !reopen && isApplicationFactory(factoryId)
      ? { ...report, cover: { factoryId, testPlan: scope && readTestPlan(scope) } }
      : report
    let result = preview ? await openLocalWorkbook(id, report, reopen, true, expectedDigest) : await openLocalWorkbook(id, output, reopen)
    if (result.linked) {
      if (!reopen && result.documentName) report.documentName = result.documentName
      await onReady?.()
      if (!reopen && result.readyToOpen) result = await openLocalWorkbook(id, report, true)
    }
    const { message } = result
    epFeedback.value = { workbookId: id, message }
    actionMessage.value = message
    showToast(message)
  } catch (error) {
    const message = error instanceof Error ? error.message : '无法打开本机 EP 工作簿。'
    epFeedback.value = { workbookId: id, message }
    showToast(message, 'error')
  } finally {
    epBusy.value = false
  }
}

function workbookDraft(name: string, stage: QaEngineeringTestStage): QaEngineeringTestDraft {
  return { type: 'ep', stage, name, sku: '', customer: '银辉', batch: '', quantity: 0,
    source: '', priority: 'normal', dueDate: addDays(shanghaiToday(), 3), note: '' }
}

async function registerWorkbooks(factory: Exclude<FactoryContextId, 'group'>,
  entries: { id: string; report: EpReportData; draft: QaEngineeringTestDraft }[]) {
  const register = () => {
    const latest = loadWorkbookRecords(records.value)
    const additions: QaEngineeringTest[] = []
    const registered = entries.map(({ id, report, draft }) => {
      const existing = latest.find(row => row.epWorkbookId === id)
      if (existing && existing.sample.factoryId !== factory) throw new Error('这份原表已登记在其他厂区。')
      if (existing) return existing
      const record = createEngineeringTest(report.kind === 'salt-spray' ? { ...draft, protocol: 'salt-01' } : draft,
        latest, factory, shanghaiToday())
      record.epWorkbookId = id
      record.epReport = report
      additions.push(record)
      latest.unshift(record)
      return record
    })
    try { persistWorkbookChanges([], additions) }
    catch {
      persistWorkbookChanges(additions, [])
      throw new Error('本机主数据保存失败。请检查浏览器存储空间后重试。已保存的全面测试报告可在「转换 FEP/PP」中重新选择文件。')
    }
    records.value = latest
    return registered
  }
  return navigator.locks ? navigator.locks.request('rr.qa.workbook.register', register) : register()
}

function showStageRecord(record: QaEngineeringTest) {
  activeStage.value = record.stage
  typeFilter.value = 'all'
  yearFilter.value = 'all'
  query.value = ''
  const index = filteredRecords.value.findIndex(row => row.id === record.id)
  void nextTick(() => { if (index >= 0) page.value = Math.floor(index / pageSize) + 1 })
}

function openConvert() {
  if (groupScope.value || epBusy.value || conversionBusy.value) return
  const checked = selectedIds.value.length === 1 ? selectedIds.value[0] : undefined
  selectConversionSource(convertCandidates.value.find(row => row.id === checked && row.stage === activeStage.value)?.epWorkbookId ?? '')
  convertOpen.value = true
}

function selectConversionSource(id: string) {
  conversionSourceId.value = id
  conversionError.value = ''
}

function draftFromFile(file: StageWorkbook, original?: QaEngineeringTest) {
  const draft = workbookDraft(file.name || original?.sample.name || file.documentName, file.stage)
  if (file.kind === 'salt-spray') draft.type = 'salt-spray'
  if (file.kind === 'paper') { draft.type = 'aging'; draft.protocol = 'paper-01' }
  draft.sku = file.sku || original?.sample.sku || ''
  draft.customer = file.customer || original?.sample.customer || ''
  draft.quantity = Number.parseInt(file.quantity, 10) || original?.sample.quantity || 0
  draft.source = file.source || original?.sample.source || ''
  if (original) {
    draft.brand = original.brand
    draft.batch = original.sample.batch
    draft.priority = original.priority
    draft.dueDate = original.dueDate
    draft.note = '由 ' + original.stage + ' 测试单 ' + original.id + ' 另存'
  }
  return draft
}

async function runStageAction(source?: QaEngineeringTest) {
  const factory = activeFactoryId.value
  const from = activeStage.value
  if (factory === 'group' || !convertOpen.value || conversionBusy.value) return
  if (source && !convertCandidates.value.includes(source)) return
  conversionBusy.value = true
  conversionError.value = ''
  try {
    const sourceId = source?.epWorkbookId || ''
    let files: StageWorkbook[]
    if (source) {
      files = await convertWorkbookPair(sourceId, source.stage)
    } else {
      conversionSourceId.value = ''
      const file = await stageWorkbook({ action: 'pick', id: newWorkbookId(), sourceStage: from })
      if (!file) return
      files = [file]
    }
    const registered = await registerWorkbooks(factory, files.map(file => {
      const draft = draftFromFile(file, source)
      if (file.kind === 'paper') return { id: file.id, draft, report: newPaperReport(factory, draft, '', file.documentName) }
      if (file.kind === 'salt-spray') return { id: file.id, draft, report: newSaltReport(factory, draft, '', file.documentName) }
      const report = emptyReport(factory, file.format)
      report.documentName = file.documentName
      for (const [i, stage] of QA_TEST_STAGES.entries()) report.checks[i + 1] = stage === file.stage
      setReportCell(report, '1!B6', file.name)
      setReportCell(report, '1!E6', file.sku)
      setReportCell(report, '1!H6', file.customer)
      return { id: file.id, report, draft }
    }))
    if (source) completeWorkbookPair(sourceId, files[0]!.id)
    if (factory !== activeFactoryId.value || !convertOpen.value || activeStage.value !== from) return
    const record = registered.find(row => row.stage === from) ?? registered[0]!
    if (!source) {
      if (!record.epWorkbookId || record.stage !== from || !convertCandidates.value.some(row => row.epWorkbookId === record.epWorkbookId)) {
        throw new Error('该原表已登记，请核对原测试单的阶段及可用状态。')
      }
      conversionSourceId.value = record.epWorkbookId
    } else {
      convertOpen.value = false
      showStageRecord(record)
      actionMessage.value = '已生成 FEP 和 PP 两份表格，可在主数据对应的阶段查看。'
      showToast(actionMessage.value)
    }
  } catch (error) {
    conversionError.value = error instanceof Error ? error.message : '转换失败，请重试。'
  } finally { conversionBusy.value = false }
}

function confirmConvert(workbookId: string) {
  const source = convertCandidates.value.find(row => row.epWorkbookId === workbookId)
  if (source) void runStageAction(source)
}

function downloadCsv(filename: string, rows: string[][]) {
  if (!rows.length) {
    showToast('当前没有可导出的数据。', 'error')
    return
  }
  if (typeof URL.createObjectURL !== 'function') {
    showToast('当前环境不支持 CSV 导出。', 'error')
    return
  }
  const blob = new Blob([`\ufeff${buildCsv(rows)}`], { type: 'text/csv;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = filename
  anchor.rel = 'noopener'
  document.body.appendChild(anchor)
  anchor.click()
  anchor.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

async function handleCreateTable(payload: {
  customerName: string
  fileName: string
  sample?: ReportSample
  rows: string[][]
  rowCount: number
}) {
  if (creatingTable.value) return
  creatingTable.value = true
  try {
    const scope = applicationScope.value
    const factory = activeFactoryId.value
    const cover = tableApplication(factory, filteredRecords.value, viewStage.value, scope && readTestPlan(scope))
    if (payload.sample) {
      cover.customer = payload.sample.customer
      cover.sku = payload.sample.sku
      cover.product = payload.sample.name
    }
    const assets = await loadEpAssets('application')
    if (!createTableOpen.value || factory !== activeFactoryId.value || scope?.userId !== applicationScope.value?.userId) return
    await downloadReportWorkbook(exportCustomerTable(cover, payload.rows, assets, factory === 'group' && payload.rowCount !== 1), payload.fileName, factory)
    createTableOpen.value = false
    actionMessage.value = `已生成 ${payload.customerName} 工作簿，首页为 QA 测试申请单，明细共 ${payload.rowCount} 条。`
    showToast(actionMessage.value)
  } catch (error) {
    showToast(error instanceof Error ? error.message : '无法生成 Excel 工作簿。', 'error')
  } finally {
    creatingTable.value = false
  }
}

function exportCsv() {
  const rows = filteredRecords.value
  if (!rows.length) {
    showToast('当前筛选没有可导出的测试单。', 'error')
    return
  }
  const header = ['测试单号', '阶段', '测试类型', '样品名称', '货号', '客户', '厂区', '测试标准', '负责人', '优先级', '状态', '判定', '要求完成', '文档名称']
  const body = rows.map(record => [
    record.id,
    record.stage,
    testTypeDefinition(record.type).name,
    record.sample.name,
    record.sample.sku,
    record.sample.customer,
    QA_FACTORY_LABEL[record.sample.factoryId] ?? record.sample.factoryId,
    record.standard,
    record.owner,
    record.priority === 'urgent' ? '加急' : '普通',
    displayStatusMeta(record).label,
    record.verdict ? QA_VERDICT_LABEL[record.verdict] : '未判定',
    record.dueDate,
    record.epReport?.documentName ?? record.documentName ?? '',
  ])
  downloadCsv(`QA工程测试_${activeFactoryId.value}_${today.replaceAll('-', '')}.csv`, [header, ...body])
  showToast(`已导出当前筛选 ${rows.length} 条（演示数据）。`)
}

function exportPeriodReport(report: PeriodReport) {
  if (exportKind.value !== report.kind) return
  if (typeof URL.createObjectURL !== 'function') {
    exportError.value = '当前环境不支持 CSV 导出。'
    return
  }
  const manual = report.mode === 'selection'
  const label = periodLabel(manual ? 'selection' : report.kind)
  const { start, end, records: rows, inProgress, review, archived, passed, failed, overdue } = report
  const summary: string[][] = [
    [`QA 工程测试 · ${label}`],
    ['厂区', factoryLabel.value],
    [manual ? '所选测试单创建日期范围' : '周期', `${start} 至 ${end}`],
    ['生成时间', lastRefreshedLabel.value],
    [],
    ['指标', '数值'],
    ['测试单总数', String(rows.length)],
    ['在测', String(inProgress)],
    ['待审核', String(review)],
    ['已归档', String(archived)],
    ['合格', String(passed)],
    ['不合格', String(failed)],
    ['逾期', String(overdue)],
    [],
    ['测试单号', '阶段', '测试类型', '样品名称', '客户', '负责人', '状态', '判定', '要求完成',
      ...(manual ? ['文档名称', '报告编号', '货号', '创建日期', '厂区'] : [])],
    ...rows.map(record => [
      record.id,
      record.stage,
      testTypeDefinition(record.type).name,
      record.sample.name,
      record.sample.customer,
      record.owner,
      displayStatusMeta(record).label,
      record.verdict ? QA_VERDICT_LABEL[record.verdict] : '未判定',
      record.dueDate,
      ...(manual ? [record.epReport?.documentName || record.documentName || '', record.reportNo ?? '',
        record.sample.sku, record.createdAt, QA_FACTORY_LABEL[record.sample.factoryId] ?? record.sample.factoryId] : []),
    ]),
  ]
  const filename = `QA工程测试_${label.replaceAll('/', '-')}_${activeFactoryId.value}_${start}_${end}.csv`
  try {
    downloadCsv(filename, summary)
    exportKind.value = null
    showToast(`${label}已导出，${start} 至 ${end}，共 ${rows.length} 条。`)
  } catch {
    exportError.value = '导出失败，请重试。'
  }
}

function triggerImport() {
  importInput.value?.click()
}

function importCell(row: string[], index: number): string {
  return index >= 0 ? (row[index] ?? '').trim() : ''
}

async function onImportFile(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  if (groupScope.value) {
    showToast('集团视图不能导入，请先切换到具体厂区。', 'error')
    return
  }
  const text = await file.text()
  const rows = parseCsv(text)
  if (rows.length < 2) {
    showToast('CSV 没有数据行。模板需包含：测试类型、样品名称、货号、要求完成。', 'error')
    return
  }
  const header = rows[0]!.map(cell => cell.replace(/^\ufeff/, '').trim())
  const column = (...names: string[]) => {
    const index = header.findIndex(cell => names.includes(cell))
    return index
  }
  const nameColumn = column('样品名称', '样品')
  const documentNameColumn = column('文档名称')
  const skuColumn = column('货号', '物料编号')
  const dueColumn = column('要求完成', '要求完成日期', '交期')
  if (nameColumn < 0 || skuColumn < 0 || dueColumn < 0) {
    showToast('CSV 缺少必需列：样品名称、货号、要求完成。', 'error')
    return
  }
  const typeColumn = column('测试类型', '类别')
  const stageColumn = column('样板阶段', '阶段')
  const customerColumn = column('客户')
  const batchColumn = column('批次')
  const quantityColumn = column('数量', '送测数量')
  const sourceColumn = column('来源', '送测来源')
  const priorityColumn = column('优先级')
  const noteColumn = column('备注')
  const factoryId = activeFactoryId.value as Exclude<typeof activeFactoryId.value, 'group'>
  let working = [...records.value]
  let added = 0
  let skipped = 0

  for (const row of rows.slice(1)) {
    const name = importCell(row, nameColumn)
    const sku = importCell(row, skuColumn)
    const dueDate = importCell(row, dueColumn)
    const typeText = importCell(row, typeColumn)
    const type = QA_TEST_TYPES.find(candidate => (
      candidate.name === typeText || candidate.shortName === typeText || candidate.id === typeText
    ))
    const stageText = importCell(row, stageColumn).toUpperCase()
    const stage = QA_TEST_STAGES.find(candidate => candidate === stageText) ?? 'PP'
    if (!name || !sku || !/^\d{4}-\d{2}-\d{2}$/.test(dueDate) || !type) {
      skipped += 1
      continue
    }
    const quantity = Math.max(1, Number.parseInt(importCell(row, quantityColumn), 10) || 1)
    const record = createEngineeringTest({
      type: type.id,
      stage,
      sku,
      name,
      documentName: importCell(row, documentNameColumn),
      customer: importCell(row, customerColumn) || '待补客户',
      batch: importCell(row, batchColumn) || '待补批次',
      quantity,
      source: importCell(row, sourceColumn) || '工程送测',
      dueDate,
      priority: importCell(row, priorityColumn).includes('加急') ? 'urgent' : 'normal',
      note: importCell(row, noteColumn),
    }, working, factoryId, today)
    working = [record, ...working]
    added += 1
  }

  if (!added) {
    showToast(`没有可导入的有效行（跳过 ${skipped} 行）。`, 'error')
    return
  }
  records.value = working
  resetAllViewState()
  showToast(`已导入 ${added} 条${skipped ? `，跳过 ${skipped} 行` : ''}（演示，仅当前页面）。`)
  actionMessage.value = `已导入 ${added} 条测试单${skipped ? `，跳过 ${skipped} 行` : ''}，当前列表共 ${filteredRecords.value.length} 条。`
}

function requestDelete(id: string) {
  deleteTarget.value = records.value.find(record => record.id === id) ?? null
}

function confirmDelete() {
  const record = deleteTarget.value
  if (!record) return
  setRecords(records.value.filter(candidate => candidate.id !== record.id))
  if (selectedId.value === record.id) {
    detailOpen.value = false
    selectedId.value = ''
  }
  if (editingId.value === record.id) {
    editingId.value = ''
    draft.value = null
  }
  selectedIds.value = selectedIds.value.filter(id => id !== record.id)
  deleteTarget.value = null
  showToast(`${record.id} 已从列表删除。`)
  actionMessage.value = `${record.id} 已从当前演示列表删除。`
}

function toggleRowSelection(id: string, checked: boolean) {
  if (checked) {
    if (!selectedIds.value.includes(id)) selectedIds.value = [...selectedIds.value, id]
    return
  }
  selectedIds.value = selectedIds.value.filter(candidate => candidate !== id)
}

function togglePageSelection(checked: boolean) {
  const pageIds = new Set(pagedRecords.value.map(record => record.id))
  if (checked) {
    selectedIds.value = [...new Set([...selectedIds.value, ...pageIds])]
    return
  }
  selectedIds.value = selectedIds.value.filter(id => !pageIds.has(id))
}

function requestDeleteSelected() {
  if (groupScope.value) {
    showToast('集团视图不能删除，请先切换到具体厂区。', 'error')
    return
  }
  if (!selectedIds.value.length) {
    showToast('请先勾选要删除的测试单。', 'error')
    return
  }
  bulkDeleteIds.value = [...selectedIds.value]
  bulkDeleteOpen.value = true
}

function confirmBulkDelete() {
  const ids = new Set(bulkDeleteIds.value)
  if (!ids.size) {
    bulkDeleteOpen.value = false
    return
  }
  setRecords(records.value.filter(record => !ids.has(record.id)))
  if (selectedId.value && ids.has(selectedId.value)) {
    detailOpen.value = false
    selectedId.value = ''
  }
  selectedIds.value = selectedIds.value.filter(id => !ids.has(id))
  editingId.value = ''
  draft.value = null
  bulkDeleteOpen.value = false
  bulkDeleteIds.value = []
  const message = `已删除所选 ${ids.size} 条测试单。`
  showToast(message)
  actionMessage.value = message
}
</script>

<template>
  <main class="qae qae-fullpage" data-qa-engineering-tests>
    <a class="qae-skip-link" href="#qae-main">跳到主要内容</a>

    <header class="qae-modheader">
      <div class="qae-modheader__bar">
        <RouterLink class="qae-modback" :to="qaCenterRoute">
          <ArrowLeft :size="16" aria-hidden="true" />
          <span class="qae-modback__long">QA 部模块</span>
          <span class="qae-modback__short">QA</span>
        </RouterLink>

        <div class="qae-modbrand">
          <span class="qae-modbrand__icon" aria-hidden="true">
            <FlaskConical :size="20" />
          </span>
          <div class="qae-modbrand__text">
            <span class="qae-modbrand__title">QA 工程测试模块</span>
            <span class="qae-modbrand__sub">Quality Assurance · 工程测试 / 主数据</span>
          </div>
        </div>

        <label v-if="showsTests" class="qae-globalsearch">
          <Search :size="15" aria-hidden="true" />
          <span class="sr-only">全局搜索</span>
          <input v-model="query" type="search" aria-label="全局搜索" placeholder="搜索测试单 / 样品 / 货号..."
            @keydown.enter="applicationScope && !$event.isComposing && jumpToTestList()">
        </label>

        <div class="qae-modheader__right">
          <label class="qae-factory-chip qae-factory-chip--light qae-factory-select">
            <Building2 :size="15" aria-hidden="true" />
            <span v-if="factorySelection" class="qae-factory-select__label">当前厂区：</span>
            <select aria-label="切换厂区" :value="factorySelection" @change="onFactoryChange">
              <option v-if="!factorySelection" value="" disabled hidden>请选择厂区</option>
              <option v-if="groupScope" value="group">集团汇总</option>
              <option v-for="factory in QA_FACTORY_OPTIONS" :key="factory.id" :value="factory.id">
                {{ factory.label }}
              </option>
            </select>
          </label>
          <AccountMenu />
        </div>
      </div>

      <nav class="qae-modtabs" aria-label="QA 工程测试视图">
        <button
          v-for="tab in viewTabs"
          :key="tab.value"
          type="button"
          class="qae-modtab"
          :class="{ 'is-active': activeView === tab.value }"
          :aria-pressed="activeView === tab.value"
          :title="tab.title"
          @click="switchView(tab.value)"
        >
          <component :is="tab.icon" :size="14" aria-hidden="true" />
          {{ tab.label }}
        </button>
        <button v-if="applicationScope && showsTests" type="button" class="qae-modtab-action"
          aria-controls="qae-test-list" @click="jumpToTestList">
          <ArrowDown :size="14" aria-hidden="true" />测试单列表 · {{ total }}
        </button>
      </nav>
    </header>

    <div id="qae-main" class="qae-pagebody">

    <KeepAlive v-if="applicationScope" :key="applicationScope.factoryId + ':' + applicationScope.userId">
      <DepartmentApplication v-if="activeView === 'applications'" :scope="applicationScope" />
    </KeepAlive>
    <section v-else-if="activeView === 'applications'" class="qae-workbench" aria-labelledby="qae-applications-title">
      <header class="qae-workbench__head">
        <h1 id="qae-applications-title" class="qae-workbench__title">各部门申请表</h1>
      </header>
      <p class="qae-workbench__desc">{{ groupScope ? '请选择具体厂区查看部门申请表。' : '当前账号没有该厂区的申请表权限。' }}</p>
    </section>
    <template v-if="showsTests">
    <section class="qae-workbench" aria-labelledby="qae-workbench-title">
      <header class="qae-workbench__head">
        <div class="min-w-0 flex-1">
          <h1 id="qae-workbench-title" class="qae-workbench__title">QA 工程测试工作台</h1>
          <p class="qae-workbench__desc">
            当前 {{ factoryLabel }} 共 {{ scopedRecords.length }} 条测试单 · WPS 测试单保存在本机 · 含演示数据 · 最后刷新 {{ lastRefreshedLabel }}
          </p>
        </div>
        <Button
          type="button" variant="outline" size="sm"
          aria-controls="qae-workbench-details"
          :aria-expanded="workbenchExpanded"
          :aria-label="workbenchExpanded ? '收起工作台' : '展开工作台'"
          @click="workbenchExpanded = !workbenchExpanded"
        >
          <ChevronUp v-if="workbenchExpanded" aria-hidden="true" />
          <ChevronDown v-else aria-hidden="true" />
          {{ workbenchExpanded ? '收起' : '展开' }}
        </Button>
      </header>

      <div v-show="workbenchExpanded" id="qae-workbench-details">
        <section class="qae-periods" aria-label="周报月报统计">
          <article v-for="period in periodSummaries" :key="period.kind" class="qae-period-card">
            <header class="qae-period-card__head">
              <div class="qae-period-card__title">
                <strong>{{ period.label }}</strong>
                <span>{{ period.range }}</span>
              </div>
              <div class="qae-period-card__actions">
                <span class="qae-period-card__hint">按创建日期</span>
                <button
                  type="button"
                  class="qae-period-card__open"
                  @click="openPeriodReport(period.kind)"
                >
                  打开{{ period.kind === 'week' ? '周报' : '月报' }}
                </button>
              </div>
            </header>

            <div v-if="loading" class="qae-period-card__loading" aria-hidden="true">
              <span class="qae-skeleton" />
              <span class="qae-skeleton" />
              <span class="qae-skeleton" />
              <span class="qae-skeleton" />
              <span class="qae-skeleton" />
              <span class="qae-skeleton" />
            </div>
            <dl v-else class="qae-period-card__metrics">
              <div><dt>测试单</dt><dd>{{ period.total }}</dd></div>
              <div><dt>在测</dt><dd>{{ period.inProgress }}</dd></div>
              <div><dt>待审核</dt><dd>{{ period.review }}</dd></div>
              <div><dt>已归档</dt><dd>{{ period.archived }}</dd></div>
              <div><dt>合格率</dt><dd>{{ period.passRate }}</dd></div>
              <div><dt>逾期</dt><dd>{{ period.overdue }}</dd></div>
            </dl>

            <footer class="qae-period-card__foot">
              <button type="button" class="qae-period-card__view" @click="openPeriodReport(period.kind)">
                查看
              </button>
            </footer>
          </article>
        </section>

        <div v-if="activeView !== 'all'" class="qae-actionbar qae-actionbar--bottom">
          <div class="qae-actionbar__actions">
            <template v-if="activeView === 'stage'">
              <Button variant="outline" :disabled="groupScope || epBusy || conversionBusy" @click="openConvert">转换 FEP/PP</Button>
              <span class="qae-actionbar__divider" aria-hidden="true" />
            </template>

            <Button v-if="activeView === 'paper'" variant="outline" :disabled="groupScope || epBusy" @click="openPaperTest">创建老化/跌落报告 01</Button>
            <Button v-if="activeView === 'salt'" variant="outline" :disabled="groupScope || epBusy" @click="openNewTest({ type: 'salt-spray', customer: '银辉' })">创建盐雾报告 01</Button>
            <Button v-if="activeView !== 'stage'" variant="outline" @click="openCreateTable()">创建表格</Button>
            <Button class="qae-report-button" variant="outline" @click="openPeriodExport('week')">导出周报</Button>
            <Button class="qae-report-button" variant="outline" @click="openPeriodExport('month')">导出月报</Button>
            <Button class="qae-refresh" variant="outline" :disabled="loading" @click="refreshAll">
              <RefreshCw :size="14" :class="{ 'qae-spin': loading }" aria-hidden="true" />
              {{ loading ? '刷新中' : '刷新' }}
            </Button>
          </div>
        </div>

        <div v-if="activeView === 'all'" class="qae-all-actions">
          <Button class="qae-report-button" variant="outline" @click="openPeriodExport('week')">导出周报</Button>
          <Button class="qae-report-button" variant="outline" @click="openPeriodExport('month')">导出月报</Button>
          <Button class="qae-refresh" variant="outline" :disabled="loading" @click="refreshAll">
            <RefreshCw :size="14" :class="{ 'qae-spin': loading }" aria-hidden="true" />
            {{ loading ? '刷新中' : '刷新' }}
          </Button>
        </div>
      </div>
    </section>

    <section id="qae-test-list" ref="testList" class="qae-list" tabindex="-1" aria-labelledby="qae-list-title">
      <header class="qae-list__head">
        <div class="qae-list__title">
          <h2 id="qae-list-title">测试单 · 主数据</h2>
          <p>QA 工程测试 / {{ factoryLabel }} · 每页 {{ pageSize }} 条 · 共 {{ total }} 条</p>
          <div v-if="activeView === 'stage'" class="qae-subtabs" role="group" aria-label="EP/FEP/PP 子模块">
            <span class="qae-subtabs__label">阶段</span>
            <button
              v-for="stage in QA_TEST_STAGES"
              :key="stage"
              type="button"
              class="qae-subtab"
              :class="{ 'is-active': activeStage === stage }"
              :aria-pressed="activeStage === stage"
              @click="activeStage = stage"
            >
              {{ stage }}
            </button>
          </div>
        </div>

        <div class="qae-list__tools">
          <label class="qae-filter qae-filter--search">
            <Search :size="15" aria-hidden="true" />
            <span class="sr-only">搜索测试单</span>
            <input v-model="query" type="search" aria-label="搜索测试单" autocomplete="off" placeholder="搜索单号、样品、货号、客户">
          </label>

          <label class="qae-filter">
            <SlidersHorizontal :size="14" aria-hidden="true" />
            <span class="sr-only">测试类别</span>
            <select v-model="typeFilter" aria-label="测试类别筛选">
              <option value="all">全部类别</option>
              <option v-for="definition in QA_TEST_TYPES" :key="definition.id" :value="definition.id">
                {{ definition.name }}
              </option>
            </select>
          </label>

          <label class="qae-filter">
            <span class="sr-only">年份</span>
            <select v-model="yearFilter" aria-label="年份筛选">
              <option value="all">全部年份</option>
              <option v-for="year in yearOptions" :key="year" :value="year">{{ year }} 年</option>
            </select>
          </label>

          <Button class="qae-delete-selected" variant="outline" :disabled="!selectedIds.length || groupScope" :title="groupScope ? groupHint : undefined" @click="requestDeleteSelected">
            删除所选{{ selectedIds.length ? ` (${selectedIds.length})` : '' }}
          </Button>
          <Button class="qae-list-refresh" variant="outline" :disabled="loading" @click="refreshAll">
            <RefreshCw :size="14" :class="{ 'animate-spin': loading }" aria-hidden="true" />
            刷新
          </Button>
          <Button class="qae-import" variant="outline" :disabled="groupScope" :title="groupScope ? groupHint : undefined" @click="triggerImport">
            <Upload :size="14" aria-hidden="true" />
            导入
          </Button>
          <input
            ref="importInput"
            class="qae-file-input"
            type="file"
            accept=".csv,text/csv"
            aria-label="导入测试单 CSV"
            @change="onImportFile"
          >
          <Button class="qae-export" variant="outline" :disabled="!total || loading" @click="exportCsv">
            导出
          </Button>
        </div>
        <Button v-if="activeView !== 'stage'" class="qae-add-button" :disabled="groupScope" :title="groupScope ? groupHint : undefined" @click="activeView === 'paper' ? openPaperTest() : openNewTest(activeView === 'salt' ? { type: 'salt-spray', customer: '银辉' } : {})">
          <Plus :size="14" aria-hidden="true" />
          新增测试单
        </Button>
      </header>

      <p v-if="groupScope" class="qae-group-hint">{{ groupHint }}</p>

      <EngineeringTestTable
        :records="pagedRecords"
        :total="total"
        :page="page"
        :page-size="pageSize"
        :loading="loading"
        :workbook-busy="epBusy"
        :editing-id="editingId"
        :draft="draft"
        :selected-id="selectedId"
        :selected-ids="selectedIds"
        :today="today"
        :filters-active="filtersActive"
        @open="openDetail"
        @view="viewTest"
        @edit="startEdit"
        @cancel-edit="cancelEdit"
        @save-edit="saveEdit"
        @patch-draft="patchDraft"
        @disable="requestDisable"
        @enable="enableRecord"
        @delete="requestDelete"
        @toggle-row="toggleRowSelection"
        @toggle-all="togglePageSelection"
        @update:page="page = $event"
        @clear-filters="clearFilters"
      />
    </section>

    <footer class="qae-foot">
      <p>
        <FlaskConical :size="14" aria-hidden="true" />
        原型范围：{{ QA_TEST_TYPES.length }} 类测试 · {{ records.length }} 条记录 · 正式接口与权限待接入。
      </p>
      <p>EP、FEP、PP 工作簿记录保存在本机。刷新会重新载入主数据和演示记录。</p>
    </footer>
    </template>
    </div>

    <Drawer :open="detailOpen" @update:open="onDetailOpen">
      <DrawerContent class="qae-detail-drawer" :show-close-button="false">
        <button
          type="button"
          class="qae-detail-drawer__close"
          aria-label="关闭测试单详情"
          @click="onDetailOpen(false)"
        >
          <X :size="16" aria-hidden="true" />
        </button>
        <DrawerHeader class="sr-only">
          <DrawerTitle>测试单详情</DrawerTitle>
          <DrawerDescription>查看测试单样品、规程、实测、复核与报告。</DrawerDescription>
        </DrawerHeader>
        <div class="qae-detail-drawer__body">
          <TestDetail
            v-if="selectedRecord"
            :record="selectedRecord"
            :file-error="selectedRecord.epWorkbookId ? fileStates[selectedRecord.epWorkbookId]?.error : undefined"
            :today="today"
            :disabled="Boolean(selectedRecord.disabled)"
            :ep-busy="epBusy"
            :ep-preview-only="groupScope"
            :ep-message="epFeedback && epFeedback.workbookId === selectedRecord.epWorkbookId ? epFeedback.message : undefined"
            @update-item="updateItem"
            @save="saveDraft"
            @submit="submitForReview"
            @approve="approveTest"
            @return="returnTest"
            @preview-report="reportOpen = true"
            @open-ep="openSavedEpReport"
          />
        </div>
      </DrawerContent>
    </Drawer>

    <Dialog :open="Boolean(disableTarget)" @update:open="(open: boolean) => { if (!open) disableTarget = null }">
      <DialogContent class="qae-confirm-dialog">
        <DialogHeader>
          <p class="qae-eyebrow">DISABLE RECORD</p>
          <DialogTitle>停用测试单</DialogTitle>
          <DialogDescription>
            停用后保留历史、附件和报告，但不再计入在测、待审核和逾期统计，可在列表中重新启用。
          </DialogDescription>
        </DialogHeader>
        <p v-if="disableTarget" class="qae-confirm-dialog__target">
          <strong>{{ disableTarget.id }}</strong> · {{ disableTarget.sample.name }} · {{ disableTarget.sample.customer }}
        </p>
        <DialogFooter>
          <Button variant="outline" size="sm" @click="disableTarget = null">取消</Button>
          <Button variant="destructive" size="sm" @click="confirmDisable">确认停用</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>

    <Dialog :open="Boolean(deleteTarget)" @update:open="(open: boolean) => { if (!open) deleteTarget = null }">
      <DialogContent class="qae-confirm-dialog">
        <DialogHeader>
          <p class="qae-eyebrow">DELETE RECORD</p>
          <DialogTitle>删除测试单</DialogTitle>
          <DialogDescription>
            {{ deleteTarget?.epWorkbookId ? '删除后该工作簿需重新登记，桌面文件仍可打开。' : '删除后该测试单、实测和报告将从当前演示列表移除，刷新页面后恢复。' }}
          </DialogDescription>
        </DialogHeader>
        <p v-if="deleteTarget" class="qae-confirm-dialog__target">
          <strong>{{ deleteTarget.id }}</strong> · {{ deleteTarget.sample.name }} · {{ deleteTarget.sample.customer }}
        </p>
        <DialogFooter>
          <Button variant="outline" size="sm" @click="deleteTarget = null">取消</Button>
          <Button variant="destructive" size="sm" @click="confirmDelete">确认删除</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>

    <Dialog :open="bulkDeleteOpen" @update:open="(open: boolean) => { bulkDeleteOpen = open }">
      <DialogContent class="qae-confirm-dialog">
        <DialogHeader>
          <p class="qae-eyebrow">DELETE SELECTED</p>
          <DialogTitle>删除所选测试单</DialogTitle>
          <DialogDescription>
            删除已勾选的 {{ bulkDeleteIds.length }} 条测试单。本机工作簿记录删除后需重新登记。
          </DialogDescription>
        </DialogHeader>
        <p class="qae-confirm-dialog__target">
          已选择 <strong>{{ bulkDeleteIds.length }}</strong> 条，删除后这些测试单会从当前演示列表移除。
        </p>
        <DialogFooter>
          <Button variant="outline" size="sm" @click="bulkDeleteOpen = false">取消</Button>
          <Button variant="destructive" size="sm" :disabled="!bulkDeleteIds.length" @click="confirmBulkDelete">
            确认删除 {{ bulkDeleteIds.length }} 条
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>

    <PeriodReportDialog
      :open="Boolean(reportPeriod)"
      :kind="reportPeriod"
      :factory-label="factoryLabel"
      :summary="reportSummary"
      :records="reportSummary?.records ?? []"
      @update:open="(open: boolean) => { if (!open) reportPeriod = null }"
      @export="openPeriodExport"
    />

    <PeriodExportDialog
      v-if="exportKind"
      :kind="exportKind"
      :today="today"
      :factory-label="factoryLabel"
      :module-label="currentViewLabel"
      :records="periodRecords"
      :error="exportError"
      @cancel="exportKind = null"
      @confirm="exportPeriodReport"
    />

    <CreateReportTableDialog
      v-model:open="createTableOpen"
      :report-kind="reportKind"
      :factory="activeFactoryId"
      :busy="creatingTable"
      :module-label="currentViewLabel"
      :records="filteredRecords"
      :initial-customer-id="createTableCustomerId"
      @create="handleCreateTable"
    />

    <ConvertStageDialog
      :open="convertOpen"
      :factory-label="factoryLabel"
      :local-stage="activeStage"
      :source-id="conversionSourceId"
      @update:source-id="selectConversionSource"
      :busy="conversionBusy"
      :error="conversionError"
      @pick="runStageAction()"
      :records="convertCandidates"
      @update:open="(open: boolean) => { if (!open && !conversionBusy) convertOpen = false }"
      @convert="confirmConvert"
    />

    <NewTestDrawer v-model:open="newDrawerOpen" :ep-busy="epBusy" :preset="newTestPreset" @create="createTest" @fill-ep="openEpTest" />
    <EpReportEditor v-if="epEditor" :initial="epEditor.initial" existing readonly @close="epEditor = null" />
    <ReportPreviewDialog v-model:open="reportOpen" :record="selectedRecord" />

    <div v-if="toast" class="qae-toast" :data-tone="toast.tone" role="status" aria-live="polite">
      {{ toast.message }}
    </div>
  </main>
</template>

<style src="./workspace.css"></style>
