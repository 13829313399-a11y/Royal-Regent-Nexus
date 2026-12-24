<script setup lang="ts">
import SemiRequestGroup from './SemiRequestGroup.vue'
import SemiFeeWorkspace from './SemiFeeWorkspace.vue'
import { fabricQuantity } from './fabricDisplay'
import FabricClearFilters from './FabricClearFilters.vue'
import { computed, inject, nextTick, onBeforeUnmount, ref, useId, watch } from 'vue'
import { parseDate } from '@internationalized/date'
import type { DateRange } from 'reka-ui'
import DateRangeFilter from '@/components/DateRangeFilter.vue'
import { RouterLink, onBeforeRouteLeave, onBeforeRouteUpdate, useRoute, useRouter } from 'vue-router'
import { isAxiosError } from 'axios'
import { FocusScope } from 'reka-ui'
import SemiDocumentDetail from './SemiDocumentDetail.vue'
import WarehouseStockLedger from './WarehouseStockLedger.vue'
import { matchesLocationCategory } from './fabricLocationZones'
import WarehouseLocationPicker from './WarehouseLocationPicker.vue'
import WarehouseBulkIssueDialog from './WarehouseBulkIssueDialog.vue'
import FabricIssueGroupDialog from './FabricIssueGroupDialog.vue'
import FabricMovementDetail from './FabricMovementDetail.vue'
import SemiOrderProgress from './SemiOrderProgress.vue'
import SemiOrderTrace from './SemiOrderTrace.vue'
import SemiMasterChoice from './SemiMasterChoice.vue'
import SemiMasterEditor from './SemiMasterEditor.vue'
import { useSemiFormDefaults } from './useSemiFormDefaults'
import { paperLineKinds, referencePlaceholder, semiChoiceLabels, semiLaneFor, semiRecordAllowed } from './semiWorkspaceHelpers'
import { useSemiWorkspaceDesks } from './useSemiWorkspaceDesks'
import SemiRowActionMenu from './SemiRowActionMenu.vue'
import SemiHandoffActions from './SemiHandoffActions.vue'
import SemiMovementRecords from './SemiMovementRecords.vue'
import SemiDocumentRecords from './SemiDocumentRecords.vue'
import SemiStockHoldRecords from './SemiStockHoldRecords.vue'
import SemiTaskFields from './SemiTaskFields.vue'
import SemiOutsideDesk from './SemiOutsideDesk.vue'
import SemiDefectBatches from './SemiDefectBatches.vue'
import SemiHandoffProgress from './SemiHandoffProgress.vue'
import { Button } from '@/components/ui/button'
import { getApiErrorMessage } from '@/lib/http'
import { formatBusinessDateTime } from '@/lib/dateTime'
import { warehouseOperationsApi as api, type CuttingReturnLimit, type SemiDocumentsPage, type WarehouseBatch, type WarehouseDocument, type WarehouseDocumentInput, type WarehouseDomain, type WarehouseOperationsWorkspace } from '@/api/warehouseOperations'
import { warehouseRequestId } from './requestIdentity'
import { documentProgress, supplierPolicyLabel, supplierPolicyLabels, remaining, fabricOperationLabel, hasUnissuedRemainder, isSubcontractRawReturn, isSubcontractSend, operationLabels, operationsView, pendingHandoffQuantity, hasProcessingFollowup, referenceKinds, semiActivityKinds, semiHandoffActions, signedDefectAllowance } from './operations'
import { inventorySearchKey, exceptionSearchKey } from './inventorySearch'
import { matchesDocument, searchTerm } from './warehouseSearch'
import { FABRIC_RECORD_KIND_BY_VIEW, WAREHOUSE_FACTORY, WAREHOUSE_HOME } from './navigation'
import { fabricIssueNoteHtml } from './fabricIssueNotePrint'
import { fabricIssueCsv } from './fabricIssueCsv'
import type { SemiMasterKind, SemiMasterRecord, SemiPartnerType } from '@/api/semiMaster'
import { semiDocumentSearch, semiDocumentTitle, semiMatches, semiSearchKey, semiVoucher } from './semiPresentation'
import { isSemiStockControl, semiMovementKinds, semiOperationLabel, sumQuantities, taskSettlement } from './operations'
import { openSemiVouchers, openSemiVoucher, semiPaperNumber } from './semiVoucherPrint'

const props = defineProps<{ warehouse: WarehouseDomain; section: string; view: string; title?: string; description?: string }>()
const route = useRoute()
const router = useRouter()
const data = ref<WarehouseOperationsWorkspace>(), loading = ref(false), saving = ref(false), error = ref(''), success = ref('')
const documentsById = computed(() => new Map((data.value?.documents ?? []).map(row => [row.id, row])))
const recordFilterId = 'warehouse-record-filter-' + useId()
const recordSearchInput = ref<HTMLInputElement>()
const localSearch = ref(''), offset = ref(0), from = ref(''), to = ref('')
const dates = computed<DateRange>({
  get: () => ({ start: from.value ? parseDate(from.value) : undefined, end: to.value ? parseDate(to.value) : undefined }),
  set: value => { from.value = value.start?.toString() ?? ''; to.value = value.end?.toString() ?? '' },
})
const inventoryHeader = inject(props.section === 'exceptions' ? exceptionSearchKey : inventorySearchKey, undefined)
const semi = computed(() => props.warehouse === 'semi')
const displayQuantity = (value: string | number | null | undefined) => !semi.value ? fabricQuantity(value) : value
const { semiActivity, semiMovements, semiDifferences, semiHolds, holdsHistory, readOnlyDesk, processingDesk, packagingDesk,
  reworkDesk, desk, handoffLanes, handoffLane, handoffAxis, defectLane, pendingHandoffs, selectHandoffLane, destination } = useSemiWorkspaceDesks(props, documentsById)
const pagedView = computed(() => semiActivity.value ? 'activity' as const
  : semiMovements.value ? 'movements' as const : undefined)
const documentPage = ref<SemiDocumentsPage>()
const actionContextLoading = ref(false)
let pageTimer: ReturnType<typeof setTimeout> | undefined
let pageQueryKey = ''
const semiHeader = inject(semiSearchKey, undefined)
const fabricInventory = computed(() => props.warehouse === 'fabric' && props.section === 'inventory')
const fabricExceptions = computed(() => props.warehouse === 'fabric' && props.section === 'exceptions')
const fabricFilters = computed(() => fabricInventory.value || fabricExceptions.value)
const semiOriginalKinds = computed(() => [...new Set([...semiActivityKinds, ...(data.value?.documents ?? [])
  .flatMap(row => row.kind === 'CORRECTION' && row.data.reversed_kind ? [row.data.reversed_kind] : [])])])
const correctionActors = computed(() => [...new Set((data.value?.documents ?? []).filter(row => row.kind === 'CORRECTION').map(row => row.actor_name))].sort((a, b) => a.localeCompare(b, 'zh-CN')))
const recordActor = ref('')
const originalKindLabels: Record<string, string> = { SUPPLIER_REPLACEMENT: '供应商补回', SUPPLIER_RETURN: '退给供应商', RECEIPT: '入库', ISSUE: '出库', SUB_REWORK: '委外退厂返工', TRANSFER: '调仓' }
const headerSearch = computed(() => semi.value ? semiHeader : fabricFilters.value && inventoryHeader?.active.value ? inventoryHeader.search : undefined)
const useHeaderSearch = computed(() => !!headerSearch.value)
const search = computed({ get: () => headerSearch.value?.value ?? localSearch.value, set: value => { if (headerSearch.value) headerSearch.value.value = value; else localSearch.value = value } })
const receiptKind=ref('')
const processingOrigin = ref(''), processingStatus=ref(''), printIds = ref<string[]>([])
const localRecordKind = ref(''), recordState = ref(''), recordSort = ref('DATE_DESC')
const movementKindLabels: Record<string, string> = { SUPPLIER_REPLACEMENT: '供应商补回', SUPPLIER_RETURN: '退给供应商', RECEIPT: '入库', ISSUE: '出库', TRANSFER: '调仓', RETURN: '车间退料', RAW_RETURN: '委外原料退回', SUB_REWORK: '委外退厂返工', CORRECTION: '单据冲销', OPENING: '期初库存', STOCKTAKE: '盘点差异' }
const recordKinds = Object.keys(movementKindLabels)
import { downloadSemiWorkbook } from './semiTableExport'
const fabricMovements = computed(() => fabricInventory.value && props.view === 'movements')
const recordKind = computed({
  get: () => {
    if (semiMovements.value) {
      const kind = route.query.kind
      return typeof kind === 'string' && (semiMovementKinds as readonly string[]).includes(kind) ? kind : ''
    }
    if (!fabricMovements.value) return localRecordKind.value
    const legacyKind = typeof route.query.view === 'string' ? FABRIC_RECORD_KIND_BY_VIEW[route.query.view] : undefined
    const kind = legacyKind ?? route.query.kind
    return typeof kind === 'string' && recordKinds.includes(kind) ? kind : ''
  },
  set: (kind: string) => {
    if (fabricMovements.value || semiMovements.value) void router.replace({ path: route.path, query: { ...route.query, view: 'movements', kind: kind || undefined, record: undefined } })
    else localRecordKind.value = kind
  },
})
async function resetRecordFilters() {
  receiptKind.value=''; processingOrigin.value=''; processingStatus.value=''; pendingHandoffs.value=false
  search.value = ''
  from.value = ''
  to.value = ''
  recordKind.value = ''
  recordState.value = ''
  recordSort.value = 'DATE_DESC'
  recordActor.value = ''
  if (!fabricMovements.value) return
  await nextTick()
  if (!fabricMovements.value) return
  if (useHeaderSearch.value) inventoryHeader?.focus?.()
  else recordSearchInput.value?.focus()
}
const recordFiltersActive = computed(() => !!(search.value || from.value || to.value || recordKind.value || recordState.value || recordActor.value || recordSort.value !== 'DATE_DESC' || !!receiptKind.value || !!processingOrigin.value || !!processingStatus.value || (processingDesk.value && pendingHandoffs.value)))
function matchesRecordState(row: WarehouseDocument) {
  if (!recordState.value) return true
  if (props.view === 'pending-issues') {
    if (row.reversed) return recordState.value === 'REVERSED'
    return recordState.value !== 'REVERSED' && (Number(remaining(row.data.quantity, row.issued_quantity)) > 0) === (recordState.value === 'PENDING')
  }
  return Boolean(row.reversed) === (recordState.value === 'REVERSED')
}
const draft = ref<WarehouseDocumentInput>(), detail = ref<WarehouseDocument>(), frozen = ref<WarehouseDocumentInput>()
const progressId = ref('')
const orderScope = ref('')
const progressList = ref<HTMLElement>()
let progressTrigger: HTMLElement | undefined
const printError = ref('')
watch(detail, () => { printError.value = '' })
let openedRecord = ''
watch(() => [route.query.record, props.warehouse, props.section, props.view, data.value, loading.value], () => {
  const id = typeof route.query.record === 'string' ? route.query.record : ''
  if (!id) { openedRecord = ''; return }
  if (draft.value || id === openedRecord || loading.value) return
  const row = documentsById.value.get(id)
  if (!row) return
  if (semi.value) {
    if (semiActivity.value || (orderProgressMode.value && !row.reversed && route.query.release === id)) return
    if (!semiRecordAllowed(props.section, props.view, row, documentsById.value, semiMovements.value ? semiMovementKinds : config.value.kinds)) return
  } else {
    const kinds = fabricMovements.value ? ['RECEIPT', 'ISSUE', 'SUB_REWORK', 'RETURN'] : props.view === 'pending-issues' ? ['REQUEST'] : []
    if (!fabricInventory.value || !kinds.includes(row.kind)) return
  }
  if (row) { detail.value = row; openedRecord = id }
}, { flush: 'post' })
watch([semiMovements, () => route.query.record, loading, documentPage], async ([active, id, busy, page], _, onCleanup) => {
  if (!active || typeof id !== 'string' || !id || busy || !page || draft.value || id === openedRecord || documentsById.value.has(id)) return
  const previousDetail = detail.value
  let current = true
  onCleanup(() => { current = false })
  try {
    const workspace = await api.workspace('semi')
    if (!current || draft.value || detail.value !== previousDetail) return
    const linked = workspace.documents.find(row => row.id === id && semiRecordAllowed('inventory', 'movements', row, documentsById.value, semiMovementKinds))
    if (linked) { data.value = workspace; detail.value = linked; openedRecord = id }
    else error.value = '所选收发记录无法查看。'
  } catch (e) {
    if (current) error.value = getApiErrorMessage(e)
  }
}, { flush: 'post' })
const correctionTarget = ref<WarehouseDocument>()
const blockingVouchers = ref<{ id:string; kind:string; voucher:string; date:string }[]>([])
function openBlockingVoucher(id:string) {
  const row=documentsById.value.get(id)
  if(row) { draft.value=undefined; frozen.value=undefined; detail.value=row; blockingVouchers.value=[] }
}
watch(draft, () => { blockingVouchers.value=[] })

const fixedOriginal = ref(false)
const fixedTask = ref(false)
const taskReleaseDefaults = ref({ source: '', processor: '' })
const returnOriginal = computed(() => draft.value?.kind === 'RETURN' ? data.value?.documents.find(row => row.id === draft.value?.original_id) : undefined)
const returnDue = computed(() => {
  const row = returnOriginal.value
  if (!row) return '0'
  return row.kind === 'PACK_SEND' || row.kind === 'PROCESS_SEND' ? pendingHandoffQuantity(row) ?? '0' : remaining(row.data.quantity, row.returned_quantity)
})
const cuttingRequests = computed(() => new Set(data.value?.documents.filter(row => row.kind === 'REQUEST' && row.data.cutting_request).map(row => row.id)))
const cuttingIssue = (row: WarehouseDocument) => props.warehouse === 'fabric' && (row.cutting_return_limit != null || cuttingRequests.value.has(row.data.original_id))
const cuttingReturnId = computed(() => returnOriginal.value && cuttingIssue(returnOriginal.value) ? returnOriginal.value.id : '')
const returnLimit = ref<CuttingReturnLimit>(), returnLimitLoading = ref(false), returnLimitError = ref(''), returnLimitRetry = ref(0)
const returnDay = computed(() => draft.value?.business_date ?? '')
const validReturnLimit = computed(() => returnLimit.value?.day === returnDay.value ? returnLimit.value : undefined)
watch([cuttingReturnId, returnDay, data, returnLimitRetry], async ([id, day], _, onCleanup) => {
  let current = true
  onCleanup(() => { current = false })
  returnLimit.value = undefined; returnLimitError.value = ''; returnLimitLoading.value = Boolean(id && day)
  if (!id || !day) return
  try { const result = await api.cuttingReturnLimit(id, day); if (current) returnLimit.value = result }
  catch (e) { if (current) returnLimitError.value = getApiErrorMessage(e) }
  finally { if (current) returnLimitLoading.value = false }
}, { flush: 'sync' })
const returnQuantityExceeded = computed(() => {
  const amount = draft.value?.quantity?.trim() ?? ''
  return !!validReturnLimit.value && /^\d+(?:\.\d{1,6})?$/.test(amount)
    && remaining(validReturnLimit.value.quantity, amount).startsWith('-')
})
const cuttingReturnBlocked = computed(() => Boolean(cuttingReturnId.value &&
  (returnLimitLoading.value || !validReturnLimit.value || Number(validReturnLimit.value.quantity) <= 0 || returnQuantityExceeded.value)))
const formError = ref(''), initial = ref(''), fixedBatch = ref(false)
const fixedIssueRequest = ref(false)
const bulkRows = ref<WarehouseBatch[]>()
const issueGroupOpen = ref(false)
const activeLocations = computed(() => (data.value?.locations ?? []).filter(row => row.status === 'ACTIVE'))
const formElement = ref<HTMLElement>()
let formTrigger: HTMLElement | undefined
let formTriggerKey: string | undefined
const masterEdit = ref<{ kind: SemiMasterKind; target?: 'counterparty' | 'source_department' | 'processor_name'; partnerType?: SemiPartnerType }>()
const masterBusy = ref(false)
let masterTrigger: HTMLElement | undefined
const masterRecords = computed(() => data.value?.master_records ?? [])
const canEditMaster = computed(() => semi.value && !!data.value?.permissions.master)
const activeMaster = (kind: SemiMasterKind, types: SemiPartnerType[] = []) => masterRecords.value.filter(row =>
  row.kind === kind && row.status === 'ACTIVE' && (!types.length || (row.partner_type && types.includes(row.partner_type))))
const processorTypes: SemiPartnerType[] = ['EXTERNAL_PROCESSOR', 'INTERNAL_WORKSHOP']
const taskPartnerType = computed<SemiPartnerType>(() => draft.value?.kind === 'PACK_SEND' ? 'PACKAGING'
  : draft.value?.kind === 'TASK' && draft.value?.task_origin === 'EXTERNAL' ? 'EXTERNAL_PROCESSOR' : 'INTERNAL_WORKSHOP')
const counterparties = computed(() => activeMaster('PARTNER', draft.value?.kind === 'PACK_SEND' ? ['PACKAGING']
  : draft.value?.kind === 'TASK' || draft.value?.kind === 'PROCESS_SEND' ? processorTypes : []))
function openMaster(input: NonNullable<typeof masterEdit.value>) {
  masterTrigger = document.activeElement instanceof HTMLElement ? document.activeElement : undefined
  masterEdit.value = input
}
function closeMaster() {
  masterEdit.value = undefined
  void nextTick(() => masterTrigger?.focus())
}
const { reset: resetSemiDefaults, refreshPaperLine, fillProduct, markPaperLineEdited } = useSemiFormDefaults(draft, () => semi.value,
  () => data.value?.documents ?? [], () => activeMaster('UNIT'), () => saving.value || !!frozen.value)
function savedMaster(record: SemiMasterRecord) {
  if (data.value) data.value.master_records = [...masterRecords.value.filter(row => row.id !== record.id), record]
  const form = draft.value
  if (form) {
    if (record.kind === 'PRODUCT') fillProduct(record)
    else if (record.kind === 'PROCESS_STATE') form.process_state = record.name
    else if (record.kind === 'UNIT') form.unit = record.name
    else {
      form[masterEdit.value?.target ?? 'counterparty'] = record.name
      if (form.kind==='TASK' && record.partner_type===(form.task_origin==='EXTERNAL'?'EXTERNAL_PROCESSOR':'INTERNAL_WORKSHOP')) form.semi_processor_id=record.id
    }
  }
  masterBusy.value = false
  closeMaster()
}
function restoreFormFocus(event: Event) {
  if (!semi.value) return
  event.preventDefault()
  void nextTick(() => {
    if (formTrigger?.isConnected) formTrigger.focus()
    else if (formTriggerKey) {
      const trigger = [...document.querySelectorAll<HTMLElement>('[data-semi-focus]')]
        .find(element => element.dataset.semiFocus === formTriggerKey)
      ;(trigger ?? progressTrigger)?.focus()
    } else progressTrigger?.focus()
  })
}
watch(() => !!draft.value, async open => { if (open) { await nextTick(); formElement.value?.querySelector<HTMLElement>('button')?.focus() } })
let sequence = 0
const config = computed(() => operationsView(props.warehouse, props.section, props.view)!)
const stockMode = computed(() => config.value.stock)
const orderProgressMode = computed(() => !!config.value.progress)
const receiptProgressFilter = computed(() => route.query.receipt_progress === 'all' || route.query.receipt_progress === 'extra' ? route.query.receipt_progress : 'pending')
function setReceiptProgress(filter: 'pending' | 'all' | 'extra') {
  void router.replace({ path: route.path, query: { ...route.query, receipt_progress: filter === 'pending' ? undefined : filter } })
}
const semiActors = computed(() => documentPage.value?.actors ?? [])
const releases = computed(() => props.warehouse === 'semi'
  ? (data.value?.documents ?? []).filter(row => row.kind === 'SEMI_RELEASE' && !row.reversed) : [])
const progress = computed(() => data.value?.order_progress?.find(row => row.release_id === progressId.value))
const progressRelease = computed(() => releases.value.find(row => row.id === progressId.value))
const linkedProgressId = computed(() => orderProgressMode.value && typeof route.query.release === 'string' ? route.query.release : '')
const linkedProgress = computed(() => data.value?.order_progress?.find(row => row.release_id === linkedProgressId.value))
let openedProgress = ''
watch([linkedProgressId, linkedProgress, loading], ([id, linked, busy]) => {
  if (!id) { openedProgress = ''; return }
  if (!busy && linked && !draft.value && id !== openedProgress) {
    progressTrigger = undefined
    progressId.value = id
    openedProgress = id
  }
}, { flush: 'post' })
const progressDocuments = computed(() => {
  if (!progress.value) return []
  const ids = new Set(progress.value.document_ids)
  return (data.value?.documents ?? []).filter(row => ids.has(row.id) && row.kind !== 'SEMI_RELEASE')
    .sort((a, b) => b.business_date.localeCompare(a.business_date) || b.sequence - a.sequence)
})
function processingTask(row: WarehouseDocument) {
  if(row.kind==='TASK')return row
  const original=documentsById.value.get(row.data.original_id)
  const taskId = row.data.task_id || (original?.kind==='TASK'?original.id:original?.data.task_id)
  return taskId ? documentsById.value.get(taskId) : undefined
}
const stillDefectiveBySend = computed(() => {
  const returns = new Map<string, string[]>()
  if (!reworkDesk.value) return new Map<string, string>()
  for (const row of documentsById.value.values()) {
    if (row.kind !== 'REWORK_RETURN' || row.reversed || row.data.batch_bucket !== 'DEFECT_PENDING') continue
    const values = returns.get(row.data.original_id) ?? []
    values.push(row.data.quantity)
    returns.set(row.data.original_id, values)
  }
  return new Map(Array.from(returns, ([id, values]) => [id, sumQuantities(values)]))
})
const progressHasStock = computed(() => data.value?.stock.some(row => row.release_id === progressId.value && Number(row.available_quantity) > 0) ?? false)
const progressHasTask = computed(() => data.value?.documents.some(row => row.kind === 'TASK' && !row.reversed
  && row.data.release_id === progressId.value && !row.closed) ?? false)
const linkedRelease = computed(() => releases.value.find(row => row.id === draft.value?.release_id))
const releaseUnavailable = computed(() => !!draft.value?.release_id && !linkedRelease.value)
const linkedReceipt = computed(() => draft.value?.kind === 'RECEIPT' && !!draft.value.release_id)
const detailOriginal = computed(() => data.value?.documents.find(row => row.id === (detail.value?.data.original_id || detail.value?.data.task_id)))
const detailRelease = computed(() => detail.value?.kind === 'SEMI_RELEASE' ? detail.value
  : data.value?.documents.find(row => row.id === detail.value?.data.release_id && row.kind === 'SEMI_RELEASE'))
const datesMatch = (value: string) => (!from.value || value >= from.value) && (!to.value || value <= to.value)
const subcontractSends = computed(() => new Set((data.value?.documents ?? []).filter(isSubcontractSend).map(row => row.id)))
const rawReturn = (row: WarehouseDocument) => isSubcontractRawReturn(row, subcontractSends.value)
const movementKind = (row: WarehouseDocument) => rawReturn(row) ? 'RAW_RETURN' : row.kind
const term = computed(() => searchTerm(search.value))
const ordinaryStock = computed(() => (data.value?.stock ?? []).filter(row => !semi.value || row.batch_bucket !== 'DEFECT_PENDING'))
const heldStock = computed(() => ordinaryStock.value.filter(row => ['HOLD', 'REJECTED'].includes(row.quality_status)))
const defectBatches = computed(() => (data.value?.stock ?? []).filter(row => row.batch_bucket === 'DEFECT_PENDING' && Number(row.quantity) > 0))
const defectStock = computed(() => defectBatches.value.filter(row => (!route.query.batch || route.query.batch === row.id)
  && semiMatches([row.item_name, row.item_code, row.lot, row.production_no, row.process_state, semiVoucher(row.source_no), row.location_label].join(' '), search.value)))
const repairSends = computed(() => (data.value?.documents ?? []).filter(row => row.kind === 'REWORK_SEND'))
const pendingRepairs = computed(() => repairSends.value.filter(row => pendingHandoffQuantity(row)).length)
function matchesRecord(row: WarehouseDocument) {
  if (!term.value) return true
  if (props.warehouse === 'fabric') return matchesDocument(row, term.value)
  if (processingDesk.value) {
    const task = processingTask(row)
    const original = documentsById.value.get(row.data.original_id)
    const releaseId = row.data.release_id || task?.data.release_id || original?.data.release_id
    const release = releaseId ? documentsById.value.get(releaseId) : undefined
    const searchable = [row, task, original, release].filter(item => !!item).map(semiDocumentSearch).join(' ')
    return term.value.split(/\s+/).every(value => searchable.includes(value) || row.batch_snapshot?.production_no?.toLocaleLowerCase().includes(value))
  }
  return semiMatches(semiDocumentSearch(row), term.value)
}
const records = computed(() => {
  if (pagedView.value) return loading.value ? [] : documentPage.value?.rows ?? []
  const movements = props.section === 'inventory' && props.view === 'movements'
  const rows = [...(data.value?.documents ?? []), ...(movements ? data.value?.original_receipts ?? [] : [])]
  return rows.filter(row => (!movements || (semi.value && ['PACK_RECEIVE', 'DEFECT_RETURN', 'REWORK_SEND', 'REWORK_RETURN'].includes(row.kind)) || ['RECEIPT', 'ISSUE', 'RETURN', 'SUB_REWORK', 'SUPPLIER_RETURN', 'SUPPLIER_REPLACEMENT', 'TRANSFER', 'CORRECTION', 'OPENING', 'STOCKTAKE', 'PROCESS_SEND', 'PROCESS_RETURN', 'PACK_SEND'].includes(row.kind))
    && (!pendingHandoffs.value || (row.kind === 'PROCESS_SEND' ? hasProcessingFollowup(row) : !!pendingHandoffQuantity(row)))
    && (!desk.value || semiLaneFor(desk.value, row, documentsById.value) === handoffLane.value?.id)
    && (!semi.value || props.view!=='history' || !receiptKind.value || row.kind===receiptKind.value)
    && (!processingDesk.value || !processingOrigin.value || (processingTask(row)?.data.task_origin||'HISTORICAL')===processingOrigin.value)
    && (!processingDesk.value || !processingStatus.value || (row.reversed?'REVERSED':processingTask(row)?.closed?'CLOSED':'OPEN')===processingStatus.value)
    && (!config.value.kinds.length || config.value.kinds.includes(row.kind)) && matchesRecord(row) && datesMatch(row.business_date)
    && (!semiActivity.value || ((!recordKind.value || row.kind === recordKind.value) && matchesRecordState(row) && (!recordActor.value || row.actor_name === recordActor.value)))
    && (!semiDifferences.value || ((!recordKind.value || row.data.reversed_kind === recordKind.value) && (!recordActor.value || row.actor_name === recordActor.value)))
    && (!fabricFilters.value || ((!recordKind.value || (fabricExceptions.value ? row.data.reversed_kind : movementKind(row)) === recordKind.value) && matchesRecordState(row) && (!recordActor.value || row.actor_name === recordActor.value))))
    .sort((a, b) => (b.business_date.localeCompare(a.business_date) || b.sequence - a.sequence) * (fabricFilters.value && recordSort.value === 'DATE_ASC' ? -1 : 1))
})
const count = computed(() => pagedView.value ? documentPage.value?.total ?? 0 : records.value.length)
const issueRecords = computed(() => records.value.filter(row => row.kind === 'ISSUE'))
const visibleRecords = computed(() => pagedView.value ? records.value : records.value.slice(offset.value, offset.value + 50))
const dispatchSelections = computed(()=>printIds.value.flatMap(id=>{const row=documentsById.value.get(id);return row?.kind==='PROCESS_SEND'&&!row.reversed?[row]:[]}))
const hiddenPrintCount = computed(()=>dispatchSelections.value.filter(row=>!visibleRecords.value.some(v=>v.id===row.id)).length)
watch(()=>[data.value,processingDesk.value],()=>{printIds.value=processingDesk.value?dispatchSelections.value.map(row=>row.id):[]})
function printSelectedDispatches() {
  printError.value=openSemiVouchers(dispatchSelections.value.map(row=>({row,refs:{task:processingTask(row),release:documentsById.value.get(row.data.release_id||'')}})))
}
function originalSendText(id?:string) {
  const original=documentsById.value.get(id||'')
  if(!original)return id ? '原发标识 '+id : '原发待核'
  return [semiVoucher(original.data.source_no)||'原凭证未登记',original.data.source_line||'原行未登记','登记序 '+original.sequence,original.id].join(' / ')
}
function exportProcessingMovements() {
  if(!processingDesk.value||processingStatus.value==='REVERSED')return
  const all=(data.value?.documents??[]).filter(row=>!row.reversed && ['PROCESS_SEND','PROCESS_RETURN','PROCESS_ARRIVAL','RETURN'].includes(row.kind)
    && (row.kind!=='RETURN'||documentsById.value.get(row.data.original_id)?.kind==='PROCESS_SEND')
    && matchesRecord(row)&&datesMatch(row.business_date)&&(!processingOrigin.value||(processingTask(row)?.data.task_origin||'HISTORICAL')===processingOrigin.value) && (!processingStatus.value||(row.reversed?'REVERSED':processingTask(row)?.closed?'CLOSED':'OPEN')===processingStatus.value))
  const lines=all.flatMap(row=>{
    const task=processingTask(row)
    const prefix=[semiOperationLabel(row.kind),row.business_date,semiVoucher(task?.data.source_no),semiVoucher(row.data.source_no),row.data.source_line,
      row.data.item_code,row.data.item_name,row.data.unit]
    const common=[...prefix,{number:row.data.quantity},row.kind==='PROCESS_ARRIVAL'?'到厂待点，不入库':row.kind==='PROCESS_RETURN'?'产出入库':row.kind==='PROCESS_SEND'?'投入发出':'投入退回',
      row.data.processing_allocations?.length?'':{number:row.data.consumed_quantity||'0'},row.data.consumed_unit||documentsById.value.get(row.data.original_id)?.data.unit||'',row.data.counterparty, row.kind==='PROCESS_RETURN'||row.kind==='RETURN' ? originalSendText(row.data.original_id) : '']
    const allocation=(row.data.processing_allocations||[]).map(line=>['原发分摊核销',row.business_date,semiVoucher(task?.data.source_no),semiVoucher(row.data.source_no),row.data.source_line,
       line.item_code||'', '',line.unit||'', {number:'0'},'只记原发核销，不重复计产出',{number:line.consumed_quantity},line.unit||'',row.data.counterparty,originalSendText(line.send_id)])
    return [common,...allocation]
  })
  downloadSemiWorkbook(['业务','业务日','原任务','来源单','行号','产品编码','品名','原单位','本次数量','实物口径','投入核销量','投入单位','加工方','分摊原发凭证'],
    lines,'加工收发量','半成品-加工收发量')
}
watch(handoffLane,()=>{if(handoffLane.value?.id!=='tasks')processingStatus.value=''})
const firstTaskDispatch = computed(() => {
  const first = new Map<string, string>()
  for (const row of visibleRecords.value) {
    if (row.kind === 'PROCESS_SEND' && row.data.task_id && !first.has(row.data.task_id)) first.set(row.data.task_id, row.id)
  }
  return first
})
const standaloneDefect = computed(() => draft.value?.kind === 'DEFECT_RETURN' && !draft.value.original_id)
const zeroProcessingSupplement = computed(() => draft.value?.kind === 'PROCESS_RETURN' && draft.value.consumed_quantity !== '' && Number(draft.value.consumed_quantity) === 0)
const lightClose = computed(() => ['TASK_CLOSE', 'PACK_CLOSE', 'REWORK_CLOSE'].includes(draft.value?.kind ?? ''))
const stockControlForm = computed(() => isSemiStockControl(draft.value?.kind))
const undoClosure = computed(() => ['TASK_CLOSE', 'PACK_CLOSE', 'REWORK_CLOSE'].includes(correctionTarget.value?.kind ?? ''))
const actionSource = computed(() => data.value?.documents.find(row => row.id === draft.value?.original_id))
const taskCloseDifferences = computed(() => {
  if (draft.value?.kind !== 'TASK_CLOSE' || !actionSource.value) return []
  const task = actionSource.value
  const rows = (data.value?.documents ?? []).filter(row => row.kind === 'PROCESS_SEND' && !row.reversed && row.data.task_id === task.id)
  // Keep each dispatch and its unit distinct: no cross-unit sum or guessed fate.
  return [
    ...rows.filter(row => Number(row.input_pending_quantity) > 0).map(row => ({
      label: '投入差', quantity: row.input_pending_quantity!, unit: row.data.unit, item: row.data.item_code, state: row.data.process_state,
      source: semiVoucher(row.data.source_no) || row.business_date,
    })),
    ...(Number(task.pending_output_quantity) > 0 ? [{ label: '产出差', quantity: task.pending_output_quantity!, unit: task.data.unit, source: '整单', item: task.data.item_code, state: task.data.process_state }] : []),
  ]
})
const linkReleaseChoices = computed(() => {
  if (draft.value?.kind !== 'RELEASE_LINK' || !actionSource.value) return releases.value
  const source = actionSource.value
  return releases.value.filter(row => row.business_date <= source.business_date && row.data.item_code === source.data.item_code && row.data.unit === source.data.unit
    && (source.kind !== 'RECEIPT' || row.data.process_state === source.data.process_state))
})
const taskCloseInputTotals = computed(() => {
  const groups = new Map<string, { item:string; state:string; unit:string; quantities:string[] }>()
  for (const difference of taskCloseDifferences.value.filter(row => row.label === '投入差')) {
    const key=JSON.stringify([difference.item,difference.state,difference.unit])
    const group=groups.get(key) ?? {item:difference.item,state:difference.state,unit:difference.unit,quantities:[]}
    group.quantities.push(difference.quantity);groups.set(key,group)
  }
  return Array.from(groups.values(), group => ({ ...group, quantity: sumQuantities(group.quantities) }))
})
const needsBatch = computed(() => !!draft.value && ['ISSUE', 'TRANSFER', 'QUALITY', 'PROCESS_SEND', 'PACK_SEND', 'LOCATION_BIND', 'REWORK_SEND'].includes(draft.value.kind))
const needsItem = computed(() => standaloneDefect.value || (!!draft.value && ['RECEIPT', 'REQUEST', 'TASK', 'SEMI_RELEASE'].includes(draft.value.kind)))
const needsLocation = computed(() => !!draft.value && ['RECEIPT', 'SUPPLIER_REPLACEMENT', 'RETURN', 'TRANSFER', 'PROCESS_RETURN', 'LOCATION_BIND', 'DEFECT_RETURN', 'REWORK_RETURN', 'DEFECT_TO_NORMAL'].includes(draft.value.kind))
const selectedBatch = computed(() => data.value?.stock.find(row => row.id === draft.value?.batch_id))
const locationCategory = computed(() => {
  if (props.warehouse !== 'fabric' || draft.value?.kind === 'LOCATION_BIND') return undefined
  if (draft.value?.kind === 'RETURN') {
    const original = data.value?.documents.find(row => row.id === draft.value?.original_id)
    return original?.batch_snapshot?.material_category ?? original?.data.material_category ?? ''
  }
  if (draft.value?.kind === 'TRANSFER') return selectedBatch.value?.material_category ?? ''
  return draft.value?.material_category ?? ''
})
const issuing = computed(() => draft.value?.kind === 'ISSUE')
function matchesIssueRequest(batch: WarehouseBatch, request: WarehouseDocument) {
  const item = request.data
  return batch.item_code === item.item_code && batch.unit === item.unit
    && (batch.process_state ?? '') === (item.process_state ?? '')
    && (!semi.value || (batch.production_no || '') === (item.production_no || ''))
    && (!item.cutting_request || (batch.item_name === item.item_name && batch.material_category === item.material_category))
}
function canCloseRequest(row: WarehouseDocument) {
  return !!row.data.cutting_request && hasUnissuedRemainder(row)
}
const originalOptions = computed(() => (data.value?.documents ?? []).filter(row =>
  !row.reversed && !row.closed && (draft.value?.kind !== 'REQUEST_CLOSE' || canCloseRequest(row))
  && (props.warehouse !== 'fabric' || draft.value?.kind !== 'RETURN' || !isSubcontractSend(row))
  && (semi.value || row.kind !== 'TASK' || !!row.data.release_id)
  && (!orderScope.value || row.data.release_id === orderScope.value || row.id === orderScope.value)
  && referenceKinds(draft.value?.kind ?? 'RECEIPT', props.warehouse).includes(row.kind)
  && (draft.value?.kind !== 'PACK_RECEIVE' || !!pendingHandoffQuantity(row))
  && (draft.value?.kind !== 'PROCESS_RETURN' || row.task_origin !== 'EXTERNAL')
  && (!issuing.value || (hasUnissuedRemainder(row)
    && (!(fixedBatch.value || (semi.value && !fixedIssueRequest.value)) || !selectedBatch.value || matchesIssueRequest(selectedBatch.value, row))))))
const linkedIssue = computed(() => issuing.value && !!draft.value?.original_id)
const linkedIssueRequest = computed(() => linkedIssue.value
  ? originalOptions.value.find(row => row.id === draft.value?.original_id)
  : undefined)
const tasks = computed(() => {
  const scope = orderScope.value || selectedBatch.value?.release_id
  return (data.value?.documents ?? []).filter(row => row.kind === 'TASK' && !row.reversed && !row.closed
    && ((!orderScope.value && !selectedBatch.value) || (row.data.release_id || '') === (scope || '')))
})
const selectedTask = computed(() => tasks.value.find(row => row.id === draft.value?.task_id))
const selectableBatches = computed(() => (data.value?.stock ?? []).filter(row =>
  Number(row.quantity) > 0 && (draft.value?.kind === 'LOCATION_BIND' ? !row.location_verified : row.location_verified)
  && (!orderScope.value || row.release_id === orderScope.value)
  && (!selectedTask.value || (row.release_id || '') === (selectedTask.value.data.release_id || ''))
  && (!semi.value || row.batch_bucket !== 'DEFECT_PENDING' || ['TRANSFER', 'REWORK_SEND'].includes(draft.value?.kind ?? ''))
  && (draft.value?.kind !== 'REWORK_SEND' || Number(row.rework_available_quantity) > 0)
  && (['TRANSFER', 'LOCATION_BIND', 'REWORK_SEND'].includes(draft.value?.kind ?? '') || !['HOLD', 'REJECTED'].includes(row.quality_status))
  && (!semi.value || !issuing.value || Number(row.available_quantity) > 0)
  && (!linkedIssue.value || (linkedIssueRequest.value && matchesIssueRequest(row, linkedIssueRequest.value)))))
const linkedIssueBatchBlocked = computed(() => linkedIssue.value
  && !selectableBatches.value.some(row => row.id === draft.value?.batch_id))
const soleIssueBatch = computed(() => fixedIssueRequest.value && selectableBatches.value.length === 1
  ? selectableBatches.value[0] : undefined)
function issueChoiceLabels<T extends { id: string }>(rows: T[], label: (row: T) => string, source: (row: T) => string) {
  if (semi.value) return semiChoiceLabels(rows, label, source)
  const choices = rows.map(row => ({ row, text: label(row) }))
  const counts = new Map<string, number>()
  for (const { text } of choices) counts.set(text, (counts.get(text) ?? 0) + 1)
  return new Map(choices.map(({ row, text }) => [row.id, counts.get(text) === 1
    ? text
    : [text, source(row), row.id.slice(-8)].filter(Boolean).join(' · ')]))
}
const issueRequestLabels = computed(() => issueChoiceLabels(originalOptions.value, ({ data: item }) => {
  const order = item.cutting_request?.order_no
  const reference = order ? `订单 ${order}` : item.production_no ? `放产单 ${item.production_no}` : semi.value ? semiVoucher(item.source_no) : item.source_no
  const task = item.cutting_request?.task_name
  return [item.item_name, item.item_code, semi.value && item.process_state, reference, task && `裁床任务 ${task}`].filter(Boolean).join(' · ')
}, row => semi.value ? [semiPaperNumber(row), semiVoucher(row.data.source_no), row.data.source_line].filter(Boolean).join(' / ') : row.data.cutting_request ? row.business_date : row.data.source_no))
const issueBatchLabels = computed(() => issueChoiceLabels(selectableBatches.value, row => [
  !linkedIssue.value && row.item_name,
  !linkedIssue.value && row.item_code,
  semi.value && row.process_state,
  semi.value && (row.production_no ? '生产单 '+row.production_no : '生产单归属未明'),
  row.location_label || row.location,
  row.lot && `${!semi.value && row.material_category === 'FABRIC' ? '缸号' : '批号'} ${row.lot}`,
  !semi.value && row.roll_no && `卷号 ${row.roll_no}`,
  `可发 ${displayQuantity(row.available_quantity)} ${row.unit}`,
  semi.value && (semiVoucher(row.source_no) || (documentsById.value.get(row.id) ? semiPaperNumber(documentsById.value.get(row.id)!) : row.received_on)),
].filter(Boolean).join(' · '), row => {
  if (!semi.value) return row.source_no || row.received_on
  const source = documentsById.value.get(row.id) ?? documentsById.value.get(row.source_document)
  return [semiVoucher(row.source_no), source ? semiPaperNumber(source) : row.received_on].filter(Boolean).join(' · ')
}))
const dirty = computed(() => !!draft.value && JSON.stringify(draft.value) !== initial.value)
function permitted(kind: WarehouseDocumentInput['kind']) {
  return kind !== 'QUALITY' && !!data.value?.permissions[['CORRECTION', 'LOCATION_BIND'].includes(kind) || isSemiStockControl(kind) ? 'correct' : 'operate']
}
function visibleAction(kind: WarehouseDocumentInput['kind']) { return (!semi.value && !fabricMovements.value) || permitted(kind) }
function pageFilters() {
  return { kind: recordKind.value, actor: recordActor.value, state: recordState.value,
    date_from: from.value, date_to: to.value, search: search.value.trim(), page: Math.floor(offset.value / 50) + 1 }
}
async function load(clear = false) {
  clearTimeout(pageTimer)
  const ticket = ++sequence
  loading.value = true; error.value = ''
  if (clear && semi.value) { data.value = undefined; documentPage.value = undefined; pageQueryKey = '' }
  try {
    if (pagedView.value) {
      const query = { view: pagedView.value, ...pageFilters() }
      pageQueryKey = JSON.stringify(query)
      const result = await api.semiDocuments(query)
      if (ticket !== sequence) return
      const last = Math.max(0, Math.ceil(result.total / 50) - 1) * 50
      if (offset.value > last) { offset.value = last; await load(); return }
      documentPage.value = result
      data.value = { revision: result.revision, permissions: result.permissions, stock: [],
        documents: [...result.rows, ...result.related] }
      return
    }
    const includeCuttingReturns = fabricInventory.value && ['issues', 'movements'].includes(props.view)
    const result = await api.workspace(props.warehouse, includeCuttingReturns, orderProgressMode.value)
    if (ticket === sequence) data.value = result
  }
  catch (e) { if (ticket === sequence) {
    if (!pagedView.value) data.value = undefined
    else documentPage.value = documentPage.value ? { ...documentPage.value, rows: [] } : undefined
    error.value = getApiErrorMessage(e)
  } }
  finally { if (ticket === sequence) loading.value = false }
}
function changePage(delta: number) {
  offset.value += delta * 50
  if (pagedView.value) void load()
}
function begin(kind: WarehouseDocumentInput['kind'], batchId = '') {
  if (!permitted(kind) || !data.value) return
  if (semi.value) {
    formTrigger = document.activeElement instanceof HTMLElement ? document.activeElement : undefined
    formTriggerKey = formTrigger?.dataset.semiFocus
  }
  const businessDate = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai' }).format(new Date())
  correctionTarget.value = undefined
  orderScope.value = ''
  fixedOriginal.value = false
  fixedTask.value = false
  taskReleaseDefaults.value = { source: '', processor: '' }
  fixedIssueRequest.value = false
  fixedBatch.value = !!batchId
  resetSemiDefaults()
  draft.value = { factory_id: 'huakang-c', request_id: warehouseRequestId(), expected_revision: data.value.revision, kind, business_date: businessDate,
    ...(semi.value && kind === 'TASK' ? {task_origin:'INTERNAL' as const} : {}),
    source_system: 'MANUAL', source_no: '', source_line: semi.value && !paperLineKinds.includes(kind) ? '' : '1', source_version: '', item_code: '', item_name: '', unit: '', process_state: '', material_category: 'FABRIC',
    location: '', location_id: '', confirmed: false, lot: '', roll_no: '', quantity: '', consumed_quantity: '', counterparty: '', production_no: '', purpose: '', due_date: null,
    batch_id: batchId, original_id: '', task_id: '', quality_status: 'PENDING_INSPECTION', responsible_person: '', reason: '', allocations: [] }
  initial.value = JSON.stringify(draft.value); formError.value = ''; frozen.value = undefined
}
function openProgress(id: string, event: MouseEvent) {
  progressTrigger = event.currentTarget instanceof HTMLElement ? event.currentTarget : undefined
  progressId.value = id
}
function closeProgress() { progressId.value = '' }
function restoreProgressFocus(event: Event) {
  event.preventDefault()
  if (!progressId.value && !draft.value && !detail.value) {
    void nextTick(() => (progressTrigger?.isConnected ? progressTrigger : progressList.value?.querySelector<HTMLElement>('[aria-pressed="true"]'))?.focus())
  }
}
function keepDialogFocus(event: Event) {
  if (draft.value || progressId.value || detail.value) event.preventDefault()
}
const supplierReturnMode = ref<'full' | 'partial'>('full')
const supplierReason = ref('')
const supplierReasons = ['质量问题', '色差或缸差', '规格不符', '送错物料', '多送退回', '布卷破损']
const supplierReceipt = computed(() => draft.value?.kind === 'SUPPLIER_RETURN'
  ? [...(data.value?.documents ?? []), ...(data.value?.original_receipts ?? [])].find(row => row.id === draft.value?.original_id)
  : undefined)
const supplierBatch = computed(() => supplierReceipt.value?.supplier_return_batches?.find(row => row.id === draft.value?.batch_id))
function setSupplierQuantity() {
  if (draft.value) draft.value.quantity = supplierReturnMode.value === 'full' ? supplierBatch.value?.quantity ?? '' : ''
}
const replacementSource = computed(() => draft.value?.kind === 'SUPPLIER_REPLACEMENT'
  ? data.value?.documents.find(row => row.id === draft.value?.original_id && !row.reversed) : undefined)
const replacementDue = computed(() => replacementSource.value
  ? remaining(replacementSource.value.data.quantity, replacementSource.value.replaced_quantity) : '0')
function receiveReplacement(row: WarehouseDocument) {
  if (row.reversed || row.data.supplier_return_policy === 'NO_REPLACEMENT' || loading.value || !permitted('SUPPLIER_REPLACEMENT')) return
  begin('SUPPLIER_REPLACEMENT')
  if (!draft.value) return
  draft.value.original_id = row.id
  draft.value.material_category = row.data.material_category
  draft.value.quantity = replacementDue.value
  const previousLocation = activeLocations.value.find(place => place.id === row.data.location_id
    && matchesLocationCategory(place, row.data.material_category))
  draft.value.location_id = previousLocation?.id || ''
  initial.value = JSON.stringify(draft.value)
}
function returnToSupplier(row: WarehouseDocument) {
  const batch = row.supplier_return_batches?.[0]
  if (!batch || loading.value || !permitted('SUPPLIER_RETURN')) return
  begin('SUPPLIER_RETURN', batch.id)
  if (!draft.value) return
  draft.value.original_id = row.id
  draft.value.source_no = row.data.source_no
  supplierReason.value = ''
  supplierReturnMode.value = 'full'
  draft.value.supplier_return_policy = 'SUPPLIER_FREE'
  setSupplierQuantity()
  initial.value = JSON.stringify(draft.value)
}
function beginFromOriginal(kind: WarehouseDocumentInput['kind'], original: WarehouseDocument, releaseId = '') {
  if (loading.value || !permitted(kind)) return false
  begin(kind)
  if (!draft.value) return false
  orderScope.value = releaseId
  if (kind === 'PROCESS_SEND') {
    draft.value.task_id = original.id
    draft.value.counterparty = original.data.counterparty
    fixedTask.value = true
  } else draft.value.original_id = original.id
  if (kind === 'CORRECTION') {
    correctionTarget.value = original
    if (undoClosure.value) draft.value.confirmed = true
    if (props.warehouse === 'fabric') draft.value.source_no = original.data.source_no
  } else if (kind !== 'REQUEST_CLOSE' && kind !== 'PROCESS_SEND') {
    fixedIssueRequest.value = kind === 'ISSUE'
    fixedOriginal.value = kind !== 'ISSUE'
    selectOriginal()
    if (soleIssueBatch.value) draft.value.batch_id = soleIssueBatch.value.id
  }
  initial.value = JSON.stringify(draft.value)
  return true
}
function beginHandoffFromDetail(kind: WarehouseDocumentInput['kind']) {
  const original = detail.value
  if (original && beginFromOriginal(kind, original)) {
    formTriggerKey = `detail:${original.id}`
    detail.value = undefined
  }
}
async function prepareSemiAction(kind: WarehouseDocumentInput['kind']) {
  if (loading.value || actionContextLoading.value || !permitted(kind)) return false
  if (!pagedView.value || kind === 'CORRECTION') return true
  const ticket = sequence
  actionContextLoading.value = true
  try {
    const latest = await api.workspace('semi')
    if (sequence !== ticket) return false
    data.value = latest
    return permitted(kind)
  } catch (e) {
    if (sequence === ticket) error.value = getApiErrorMessage(e)
    return false
  } finally { actionContextLoading.value = false }
}
async function refreshDraftContext() {
  const form = draft.value
  if (!pagedView.value || !form) { await load(); return !!data.value }
  const current = sequence
  try {
    const latest = await api.workspace('semi')
    if (sequence !== current || form !== draft.value) return false
    data.value = latest
    return true
  } catch (failure) {
    if (sequence === current) formError.value = getApiErrorMessage(failure)
    return false
  }
}
async function startSemiAction(kind: WarehouseDocumentInput['kind']) {
  const trigger = document.activeElement instanceof HTMLElement ? document.activeElement : undefined
  if (await prepareSemiAction(kind)) {
    begin(kind)
    formTrigger = trigger
  }
}
async function startSemiRowAction(kind: WarehouseDocumentInput['kind'], row: WarehouseDocument, fromDetail = false) {
  const trigger = document.activeElement instanceof HTMLElement ? document.activeElement : undefined
  if (!await prepareSemiAction(kind)) return
  const latest = documentsById.value.get(row.id)
  if (!latest || !rowActions(latest).some(action => action.kind === kind)) {
    error.value = '原单状态已变化，请刷新记录后再核对。'
    return
  }
  if (fromDetail) { detail.value = latest; beginHandoffFromDetail(kind) }
  else if (beginFromOriginal(kind, latest)) {
    formTrigger = trigger
    formTriggerKey = trigger?.dataset.semiFocus
  }
}
async function openOriginal(row: WarehouseDocument) {
  if (!pagedView.value || !row.data.original_id || documentsById.value.has(row.data.original_id)) { detail.value = row; return }
  const previous = detail.value, ticket = sequence
  try {
    const snapshot = await api.workspace('semi')
    if (ticket !== sequence || detail.value !== previous || draft.value) return
    data.value = snapshot
    detail.value = documentsById.value.get(row.id) ?? row
  } catch (failure) {
    if (ticket === sequence && detail.value === previous) printError.value = getApiErrorMessage(failure)
  }
}
async function issueFromDetail() {
  const opened = detail.value
  if (!opened || !hasUnissuedRemainder(opened)) return
  if (pagedView.value && (!await prepareSemiAction('ISSUE') || detail.value !== opened)) return
  const request = pagedView.value ? documentsById.value.get(opened.id) : opened
  if (!request || !hasUnissuedRemainder(request)) {
    if (request) detail.value = request
    printError.value = '申请余量已变化，请重新核对原单。'
    return
  }
  if (beginFromOriginal('ISSUE', request)) detail.value = undefined
}
function selectRelease() {
  if (!draft.value) return
  const source = linkedRelease.value?.data
  if (draft.value.kind === 'TASK') {
    draft.value.production_no = source?.production_no ?? ''
    const previous = taskReleaseDefaults.value
    const defaults = { source: semiVoucher(source?.source_no), processor: source?.processor_name ?? '' }
    if (!draft.value.source_no || draft.value.source_no === previous.source) {
      draft.value.source_no = defaults.source
    }
    if (draft.value.task_origin==='INTERNAL' && (!draft.value.counterparty || draft.value.counterparty === previous.processor)) {
      if(draft.value.counterparty!==defaults.processor)draft.value.semi_processor_id=''
      draft.value.counterparty = defaults.processor
    }
    taskReleaseDefaults.value = defaults
    return
  }
  if (draft.value.kind !== 'RECEIPT') return
  draft.value.production_no = source?.production_no ?? ''
  draft.value.item_code = source?.item_code ?? ''
  draft.value.item_name = source?.item_name ?? ''
  draft.value.unit = source?.unit ?? ''
  draft.value.process_state = source?.process_state ?? ''
}
function beginForOrder(kind: WarehouseDocumentInput['kind'], original?: WarehouseDocument) {
  const release = progressRelease.value
  if (!release || !permitted(kind) || loading.value) return
  if (original) { beginFromOriginal(kind, original, release.id); return }
  begin(kind)
  if (!draft.value) return
  orderScope.value = release.id
  if (kind === 'RECEIPT' || kind === 'TASK') {
    draft.value.release_id = release.id
    draft.value.production_no = release.data.production_no
    selectRelease()
  }
  initial.value = JSON.stringify(draft.value)
}
function selectProcessingBatch() {
  if (draft.value?.kind === 'PROCESS_SEND' && !fixedTask.value && !selectedTask.value) draft.value.task_id = ''
}
function issueRequest(row: WarehouseDocument) { beginFromOriginal('ISSUE', row) }
function closeRequest(row: WarehouseDocument) { beginFromOriginal('REQUEST_CLOSE', row) }
function isReturnableIssue(row: WarehouseDocument) {
  return fabricInventory.value && ['issues', 'movements'].includes(props.view) && row.kind === 'ISSUE' && !row.read_only && !row.reversed
    && (cuttingIssue(row) || Number(remaining(row.data.quantity, row.returned_quantity)) > 0)
}
function returnIssue(row: WarehouseDocument) {
  if (!isReturnableIssue(row) || !permitted('RETURN') || loading.value) return
  if (isSubcontractSend(row)) {
    void router.push({path:route.path, query:{factory:WAREHOUSE_FACTORY, view:'subcontract',
      subcontract_id:row.data.subcontract_order_id, raw_return_from:row.id}})
    return
  }
  beginFromOriginal('RETURN', row)
}
function canCorrectMovement(row: WarehouseDocument) {
  return props.warehouse === 'fabric' && row.kind !== 'RECEIPT' && !row.data.subcontract_order_id && !rawReturn(row)
    && !row.read_only && !row.reversed && referenceKinds('CORRECTION').includes(row.kind)
}
function canCorrectSemi(row: WarehouseDocument) {
  return semi.value && !readOnlyDesk.value && permitted('CORRECTION') && !row.read_only && !row.reversed && referenceKinds('CORRECTION', 'semi').includes(row.kind)
}
function rowActions(row: WarehouseDocument) {
  if (readOnlyDesk.value) return []
  return semiHandoffActions(row).filter(action => permitted(action.kind))
}
function semiRowAction(kind: WarehouseDocumentInput['kind'], row: WarehouseDocument) {
  if (readOnlyDesk.value) return
  if (kind === 'CORRECTION') { if (canCorrectSemi(row)) beginFromOriginal(kind, row) }
  else if (kind === 'ISSUE' && hasUnissuedRemainder(row)) issueRequest(row)
  else void startSemiRowAction(kind, row)
}
function correct(row: WarehouseDocument) {
  if (canCorrectMovement(row)) beginFromOriginal('CORRECTION', row)
}
function selectOriginal() {
  if (!draft.value) return
  const original = data.value?.documents.find(row => row.id === draft.value?.original_id)
  draft.value.counterparty = original?.data.counterparty ?? ''
  if (!fixedBatch.value && draft.value.batch_id && linkedIssueBatchBlocked.value) {
    draft.value.batch_id = ''
    draft.value.quantity = ''
  }
}
function canLeave() {
  if (masterBusy.value) return false
  if (saving.value || frozen.value) { formError.value = '本次保存结果尚未确认，请使用原内容重试。'; return false }
  return !dirty.value || window.confirm('当前单据尚未保存，离开将丢失填写内容。确定离开？')
}
function close() { if (canLeave()) { draft.value = undefined; frozen.value = undefined } }
onBeforeRouteLeave(canLeave)
onBeforeRouteUpdate(canLeave)
function beforeUnload(event: BeforeUnloadEvent) { if (dirty.value || saving.value || frozen.value) { event.preventDefault(); event.returnValue = '' } }
window.addEventListener('beforeunload', beforeUnload)
onBeforeUnmount(() => { sequence++; clearTimeout(pageTimer); window.removeEventListener('beforeunload', beforeUnload) })
watch([() => props.warehouse, () => props.section, () => props.view, () => semi.value ? route.query.factory : undefined], () => {
  closeProgress(); orderScope.value = ''; openedProgress = ''; openedRecord = ''
  printError.value = ''; printIds.value=[]; processingOrigin.value=''; processingStatus.value='';receiptKind.value=''
  draft.value = undefined; detail.value = undefined; bulkRows.value = undefined; frozen.value = undefined; success.value = ''; localSearch.value = ''; from.value = ''; to.value = ''; localRecordKind.value = ''; recordState.value = ''; recordSort.value = 'DATE_DESC'; recordActor.value = ''; offset.value = 0; void load(true)
}, { immediate: true })
watch([search, from, to, recordKind, recordState, recordSort, recordActor, pendingHandoffs, handoffLane, processingOrigin, processingStatus, receiptKind], () => {
  offset.value = 0
  if (!pagedView.value || pageQueryKey === JSON.stringify({ view: pagedView.value, ...pageFilters() })) return
  sequence++
  loading.value = true
  clearTimeout(pageTimer)
  pageTimer = setTimeout(() => { void load() }, 220)
})
async function submit() {
  if (!draft.value || saving.value || (!frozen.value && !permitted(draft.value.kind))) return
  if (!frozen.value) {
    if (cuttingReturnBlocked.value || linkedIssueBatchBlocked.value || releaseUnavailable.value) return
    if (draft.value.kind === 'SUPPLIER_REPLACEMENT'
      && (!(Number(draft.value.quantity) > 0) || Number(draft.value.quantity) > Number(replacementDue.value))) {
      formError.value = '请按实际收到的数量填写，补回数量不能超过这笔退料的待补量。'
      return
    }
    if (draft.value.kind === 'SUPPLIER_RETURN') {
      if (!supplierBatch.value || !(Number(draft.value.quantity) > 0) || Number(draft.value.quantity) > Number(supplierBatch.value.quantity)
        || (supplierReturnMode.value === 'full' && draft.value.quantity !== supplierBatch.value.quantity)) {
        formError.value = '请核对本批可退数量，再选择全退或填写部分退料数量。'
        return
      }
    }
    if (draft.value.kind === 'REQUEST_CLOSE' && !originalOptions.value.some(row => row.id === draft.value?.original_id)) {
      formError.value = '该领料申请已无可关闭的未发余量，请重新核对原单。'
      return
    }
    if (draft.value.kind === 'TASK_CLOSE' && !draft.value.confirmed) { formError.value = '请重新核对差异并确认整单结案'; return }
    if (draft.value.kind === 'CORRECTION' && (!draft.value.confirmed || !draft.value.reason.trim())) { formError.value = '请填写原因并确认整单冲销'; return }
    if (needsLocation.value && !activeLocations.value.some(row => row.id === draft.value?.location_id && matchesLocationCategory(row, locationCategory.value))) { formError.value = '请选择基础资料中已启用的仓位'; return }
    if (draft.value.location_id) draft.value.location = activeLocations.value.find(row => row.id === draft.value?.location_id)?.label ?? ''
  }
  const input = frozen.value ?? JSON.parse(JSON.stringify(draft.value)) as WarehouseDocumentInput
  if (!frozen.value) {
    if (input.kind !== 'ISSUE') input.allocations = []
    if (input.kind === 'PROCESS_SEND') input.counterparty = selectedTask.value?.data.counterparty ?? ''
  }
  saving.value = true; formError.value = ''
  try {
    const saved = await api.post(props.warehouse, input)
    if (input.kind === 'CORRECTION' && input.original_id === progressId.value) closeProgress()
    draft.value = undefined; frozen.value = undefined; correctionTarget.value = undefined
    success.value = orderProgressMode.value ? '单据已保存。' : '单据已保存，可在记录中查看来源和经办信息。'
    if (input.kind === 'CORRECTION') {
      const originalKind = saved?.data?.reversed_kind
      success.value = originalKind === 'SEMI_RELEASE' || originalKind === 'TASK'
        ? '已冲销，可在操作日志查看原记录。' : '已整单冲销，库存与关联进度已恢复，原单保留。'
      if (originalKind === 'STOCK_HOLD' || originalKind === 'STOCK_RELEASE') success.value = '已整单冲销，发料管控状态已恢复，原单保留。'
      if (semi.value && ['TASK_CLOSE', 'PACK_CLOSE', 'REWORK_CLOSE'].includes(originalKind ?? '')) success.value = '已恢复追收，原结案记录保留。'
    } else if (input.kind === 'SUPPLIER_REPLACEMENT') {
      success.value = '补回已入库，原退料单的待补数量已更新。'
    } else if (input.kind === 'SUPPLIER_RETURN') {
      success.value = '已登记退给供应商，库存已按实际退料数量扣减。'
    } else if (input.kind === 'RETURN' && fabricInventory.value) {
      success.value = '退料已登记，可在收发记录筛选“车间退料”查看；原出库单保留。'
    } else if (input.kind === 'STOCK_HOLD') {
      success.value = '已按通知暂停发料；调仓保留限制，可退厂送修，待确认后再解除暂停。'
    } else if (input.kind === 'STOCK_RELEASE') {
      success.value = '已解除暂停，恢复可发（已留存确认依据）。'
    }
    await load()
  } catch (e) {
    const status = isAxiosError(e) ? e.response?.status : undefined
    if (frozen.value || status === undefined || status === 408 || status >= 500) {
      frozen.value = input; formError.value = '保存结果尚未确认。已保留本次内容，请点击“用原内容重试”，避免重复登记。'
    } else {
      frozen.value = undefined; formError.value = getApiErrorMessage(e)
      const detail = isAxiosError(e) ? e.response?.data?.detail : undefined
      blockingVouchers.value = detail && typeof detail === 'object' && Array.isArray(detail.related) ? detail.related.filter((row: any) => typeof row.id === 'string' && typeof row.voucher === 'string') : []
      if (status === 409 && await refreshDraftContext()) {
        refreshPaperLine()
        if (draft.value && data.value) {
          if (input.kind === 'TASK_CLOSE') { draft.value.confirmed = false; formError.value += '；请重新核对本次投入与产出差异，再勾选确认。' }
          draft.value.expected_revision = data.value.revision
          draft.value.request_id = warehouseRequestId()
          if (input.kind === 'SUPPLIER_RETURN' && supplierReturnMode.value === 'full') setSupplierQuantity()
        }
      }
    }
  } finally { saving.value = false }
}
async function recover() {
  if (!frozen.value || saving.value) return
  saving.value = true
  try {
    const result = await api.recover(props.warehouse, frozen.value)
    frozen.value = undefined
    if (result.state === 'committed') { draft.value = undefined; success.value = '原操作已成功，已刷新记录。' }
    else if (draft.value) { draft.value.request_id = warehouseRequestId(); formError.value = '已停止原未执行操作，填写内容保留，请核对最新库存后重新提交。' }
    const refreshed = await refreshDraftContext()
    if (refreshed && draft.value && data.value) {
      refreshPaperLine()
      draft.value.expected_revision = data.value.revision
      if (draft.value.kind === 'SUPPLIER_RETURN' && supplierReturnMode.value === 'full') setSupplierQuantity()
    }
  } catch(e) { formError.value = getApiErrorMessage(e) }
  finally { saving.value = false }
}
function issueGroupFor(row: WarehouseDocument) { return row.data.issue_group ?? data.value?.issue_groups?.find(g => g.request_ids.includes(row.kind === 'REQUEST' ? row.id : row.data.original_id)) }
function rowTitle(row: WarehouseDocument) { return row.data.item_name || row.batch_snapshot?.item_name || (semi.value ? semiVoucher(row.data.source_no) || '—' : row.data.source_no) }
function printSemi(row: WarehouseDocument) {
  printError.value = openSemiVoucher(row, {
    release: data.value?.documents.find(record => record.id === row.data.release_id),
    task: data.value?.documents.find(record => record.id === row.data.task_id),
  })
}
function printFabricIssueNote() {
  printError.value = ''
  if (props.warehouse !== 'fabric' || detail.value?.kind !== 'ISSUE') return
  const html = fabricIssueNoteHtml(detail.value, {})
  const note = window.open('', '_blank', 'width=960,height=1280')
  if (!note) { printError.value = '浏览器拦截了打印窗口，请允许本页弹窗后重试。'; return }
  note.document.write(html)
  note.document.close()
  note.focus()
  setTimeout(() => { if (!note.closed) note.print() }, 300)
}
 async function exportSemiMovements() {
  if(!semiMovements.value||!documentPage.value||loading.value)return
  const ticket=sequence;printError.value=''
  try{const blob=await api.exportSemiMovements({view:'movements',...pageFilters()},documentPage.value.revision);if(ticket!==sequence)return;const url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download='半成品-收发记录.xlsx';a.click();setTimeout(()=>URL.revokeObjectURL(url),5000)}catch(e){if(ticket===sequence)printError.value=getApiErrorMessage(e)}
}
function exportFabricIssues() {
  if (props.warehouse !== 'fabric' || props.view !== 'movements' || !issueRecords.value.length) return
  const file = new Blob(['\ufeff', fabricIssueCsv(issueRecords.value)], { type: 'text/csv;charset=utf-8' })
  const url = URL.createObjectURL(file), link = document.createElement('a')
  const date = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai' }).format(new Date())
  link.href = url; link.download = `布料仓领用记录-${date}.csv`; link.click()
  setTimeout(() => URL.revokeObjectURL(url), 30000)
}
</script>

<template>
  <div class="warehouse-operations-live" :class="{ 'fabric-touch-workspace': warehouse === 'fabric' }">
    <div v-if="!stockMode || semiHolds" class="warehouse-table-heading">
      <div><h2>{{ title || '收发记录' }}</h2>
        <p>{{ description || '查看实际办理记录，点击详情追溯原单与经办信息。' }}</p>
        <p v-if="fabricInventory && view === 'pending-issues'">多张领料单统一选缸，确认后分别更新进度。</p>
      </div>
      <div class="warehouse-heading-actions">
        <template v-if="semiHolds"><RouterLink class="semi-source-link" :to="{path: WAREHOUSE_HOME + '/semi-finished-warehouse/master', query: {factory: WAREHOUSE_FACTORY, view: 'locations'}}">查看仓位</RouterLink>
          <RouterLink class="semi-source-link" :to="{path: WAREHOUSE_HOME + '/semi-finished-warehouse/receipts', query: {factory: WAREHOUSE_FACTORY, view: 'history'}}">查看入库记录 ↗</RouterLink></template>
        <template v-if="fabricExceptions"><RouterLink class="exception-source-link" to="/modules/pmc-warehouse/fabric-warehouse/receipts?factory=huakang-c&amp;view=history">查看入库记录 ↗</RouterLink><RouterLink class="exception-source-link" to="/modules/pmc-warehouse/fabric-warehouse/inventory?factory=huakang-c&amp;view=movements&amp;kind=ISSUE">查看出库记录 ↗</RouterLink></template>
        <Button v-if="!processingDesk&&!semiMovements" variant="outline" :disabled="loading" @click="load()">刷新</Button>
        <Button v-if="fabricInventory && view === 'pending-issues'" :disabled="loading || !permitted('ISSUE')" @click="issueGroupOpen = true">同订单配套发料</Button>
        <Button v-if="reworkDesk && permitted('DEFECT_RETURN')" :disabled="loading" @click="begin('DEFECT_RETURN')">登记无原单不良退回</Button>
        <template v-if="orderProgressMode">
          <Button v-for="kind in config.actions.filter(permitted)" :key="kind" :variant="kind === 'RECEIPT' ? 'default' : 'outline'" :disabled="loading" @click="begin(kind)">{{ operationLabels[kind] }}</Button>
        </template>
      </div>
    </div>
    <p v-if="loading" role="status" class="fabric-message">正在读取仓库记录…</p>
    <p v-if="error" role="alert" class="fabric-error">{{ error }}</p>
    <p v-if="success" role="status" class="fabric-message">{{ success }}</p>
    <div v-if="data && semiHolds" class="semi-handoff-lanes" role="group" aria-label="受限库存范围">
      <button type="button" :aria-pressed="!holdsHistory" @click="router.replace({query: {...route.query, holds_lane: undefined, record: undefined}})">当前受限批次 ({{ heldStock.filter(row => Number(row.quantity) > 0).length }} 批)</button>
      <button type="button" :aria-pressed="holdsHistory" @click="router.replace({query: {...route.query, holds_lane: 'history', record: undefined}})">管控记录</button>
    </div>
    <SemiStockHoldRecords v-if="data && holdsHistory" :documents="data.documents" :search="search" :correct="permitted('CORRECTION')" :busy="loading"
      @detail="detail = $event" @correct="row => semiRowAction('CORRECTION', row)" />
    <div v-if="semi && data?.source_conflicts?.length" class="fabric-row-error" role="alert"><strong>存在历史来源冲突，请核对原凭证；未自动抹平。</strong><p v-for="(conflict,index) in data.source_conflicts" :key="index">{{conflict.source_no}} / {{conflict.source_line}} · {{conflict.first_date}} 与 {{conflict.second_date}} {{conflict.reason||''}}</p></div>
    <WarehouseStockLedger v-if="data && stockMode && !holdsHistory" :embedded="semiHolds" :key="`${warehouse}:${view}`" :title="title" :restricted-only="section === 'exceptions' && view === 'holds'" :rows="view === 'holds' ? heldStock : ordinaryStock" :defect-rows="semi ? data.stock.filter(row=>row.batch_bucket==='DEFECT_PENDING') : undefined" :warehouse="warehouse" :loading="loading" :can-operate="permitted('ISSUE')" :can-bind="permitted('LOCATION_BIND')" :can-control="permitted('STOCK_HOLD')" :can-correct-metadata="!semi && !!data.permissions.correct" @bulk="ids => bulkRows = ordinaryStock.filter(row => ids.includes(row.id))" @action="begin" @refresh="load()" />
    <WarehouseBulkIssueDialog v-if="bulkRows && data" :rows="bulkRows" :warehouse="warehouse" :revision="data.revision" @close="bulkRows = undefined" @saved="bulkRows = undefined; load()" />
    <FabricIssueGroupDialog v-if="issueGroupOpen" @close="issueGroupOpen = false; load()" @saved="load" />
    <div v-if="orderProgressMode && data?.order_progress" ref="progressList">
      <p v-if="linkedProgressId && !linkedProgress && !loading" role="status" class="fabric-message mx-5">所选放产明细已冲销或无法查看。</p>
      <SemiOrderProgress :progress="data.order_progress" :releases="releases" :busy="loading"
        :filter="receiptProgressFilter" @filter-change="setReceiptProgress" @open="openProgress" />
    </div>
    <p v-else-if="data && orderProgressMode && !loading" role="status" class="fabric-message">放产进度不可用，请核对服务版本。</p>
    <SemiOrderTrace v-if="orderProgressMode && progress && progressRelease" :key="progress.release_id" :open="!draft && !detail"
      :order="progress" :release="progressRelease" :documents="progressDocuments"
      :can-operate="!loading && permitted('RECEIPT')" :can-correct="!loading && permitted('CORRECTION')"
      :has-stock="progressHasStock" :has-task="progressHasTask"
      @close="closeProgress" @close-auto-focus="restoreProgressFocus" @detail="detail = $event" @action="beginForOrder" />
    <template v-if="data && !stockMode && !orderProgressMode">
      <div v-if="handoffLane" class="semi-handoff-lanes" role="group" :aria-label="processingDesk ? '加工记录范围' : packagingDesk ? '包装记录范围' : '返修记录范围'">
        <button v-for="lane in handoffLanes" :key="lane.id" type="button" :aria-pressed="handoffLane.id === lane.id" @click="selectHandoffLane(lane.id)">{{ lane.label }}<template v-if="reworkDesk && lane.id === 'batches'"> ({{ defectBatches.length }} 批)</template><template v-if="reworkDesk && lane.id === 'sends'"> ({{ repairSends.length }} 笔)</template></button>
      </div>
      <RouterLink v-if="defectLane && route.query.batch" class="semi-source-link" :to="{ query: { ...route.query, batch: undefined } }">查看全部待处理批次</RouterLink>
      <SemiDefectBatches v-if="defectLane" :rows="defectStock" :loading="loading" :can-operate="permitted('REWORK_SEND')" :can-correct="permitted('DEFECT_SCRAP')"
        :pending-sends="pendingRepairs" :filtered="!!(search || route.query.batch)" @sends="selectHandoffLane('sends', true)" @action="begin" />
      <template v-else>
      <div class="warehouse-operation-toolbar" :class="{ 'semi-processing-toolbar':processingDesk, 'fabric-inventory-toolbar fabric-filter-grid fabric-filter-surface': fabricFilters }">
        <label v-if="!useHeaderSearch" class="grow">查找记录
          <input ref="recordSearchInput" :id="`${recordFilterId}-query`" name="record_q" v-model="search" type="search"
            :placeholder="warehouse === 'semi' ? '产品 / 生产单号 / 加工方 / 仓位' : '物料名称 / 单号 / 领用方 / 仓位'" aria-label="查找仓库收发" />
        </label>
        <div :class="fabricFilters ? 'fabric-filter-calendar' : 'flex min-w-0 flex-wrap items-center gap-2 whitespace-nowrap text-xs'">
          <span>业务日期</span><DateRangeFilter v-model="dates" label="收发记录日期范围" />
        </div>
        <label v-if="handoffAxis">办理状态
          <select v-model="pendingHandoffs" aria-label="交接办理状态">
            <option :value="false">全部记录</option>
            <option :value="true">{{ reworkDesk ? '返修在外' : view === 'processing' ? '待回货' : '待签收' }}</option>
          </select>
        </label>
        <template v-if="semi&&view==='history'"><label>入库类型<select v-model="receiptKind" aria-label="入库类型"><option value="">全部入库</option><option value="RECEIPT">首收（放产 / 无单）</option><option value="PROCESS_RETURN">加工回货</option></select></label><Button variant="ghost" :disabled="!recordFiltersActive" @click="resetRecordFilters">清空筛选</Button></template>
        <template v-if="processingDesk">
          <label>加工类型<select v-model="processingOrigin" aria-label="加工类型"><option value="">全部类型</option><option value="INTERNAL">内部加工</option><option value="EXTERNAL">委外加工</option><option value="HISTORICAL">历史类型待核</option></select></label>
          <label v-if="handoffLane?.id==='tasks'">任务状态<select v-model="processingStatus" aria-label="加工任务状态"><option value="">全部任务</option><option value="OPEN">进行中</option><option value="CLOSED">已结案</option><option value="REVERSED">已冲销</option></select></label>
          <Button variant="ghost" :disabled="!recordFiltersActive" @click="resetRecordFilters">清空筛选</Button>
          <div class="semi-processing-export"><Button variant="outline" :disabled="loading" @click="load()">刷新</Button><Button variant="outline" :disabled="loading||processingStatus==='REVERSED'" @click="exportProcessingMovements">导出收发量</Button><small v-if="processingStatus==='REVERSED'">已冲销任务仅供追溯，不纳入有效收发量。</small><small v-else>仅导出有效收发，不计已冲销。</small></div>
        </template>
        <template v-if="fabricFilters">
          <label v-if="fabricExceptions">原业务
            <select v-model="recordKind" aria-label="更正原业务">
              <option value="">全部业务</option>
              <option v-for="(label, kind) in originalKindLabels" :key="kind" :value="kind">{{ label }}</option>
            </select>
          </label>
          <label v-if="fabricExceptions">经办人
            <select v-model="recordActor" aria-label="更正经办人">
              <option value="">全部经办人</option>
              <option v-for="name in correctionActors" :key="name">{{ name }}</option>
            </select>
          </label>
          <label v-if="view === 'movements'">业务类型
            <select :id="`${recordFilterId}-kind`" name="record_kind" v-model="recordKind" aria-label="收发业务类型">
              <option value="">全部类型</option>
              <option v-for="kind in recordKinds" :key="kind" :value="kind">{{ movementKindLabels[kind] }}</option>
            </select>
          </label>
          <label v-if="!fabricExceptions">{{ view === 'pending-issues' ? '办理状态' : '单据状态' }}
            <select :id="`${recordFilterId}-state`" name="record_state" v-model="recordState" aria-label="收发单据状态">
              <option value="">全部状态</option>
              <template v-if="view === 'pending-issues'"><option value="PENDING">尚未发完</option><option value="COMPLETE">已发完</option><option value="REVERSED">已冲销</option></template>
              <template v-else><option value="ACTIVE">未冲销</option><option value="REVERSED">已冲销</option></template>
            </select>
          </label>
          <label>排序
            <select :id="`${recordFilterId}-sort`" name="record_sort" v-model="recordSort" aria-label="收发记录排序">
              <option value="DATE_DESC">业务日期 · 最新在前</option><option value="DATE_ASC">业务日期 · 最早在前</option>
            </select>
          </label>
          <FabricClearFilters :disabled="!recordFiltersActive" @click="resetRecordFilters" />
        </template>
        <template v-if="semiDifferences">
          <label>原业务<select v-model="recordKind" aria-label="更正原业务"><option value="">全部业务</option><option v-for="kind in semiOriginalKinds" :key="kind" :value="kind">{{ semiOperationLabel(kind) }}</option></select></label>
          <label>经办人<select v-model="recordActor" aria-label="更正经办人"><option value="">全部经办人</option><option v-for="name in correctionActors" :key="name">{{ name }}</option></select></label>
          <Button size="sm" variant="outline" :disabled="!recordFiltersActive" @click="resetRecordFilters">清空筛选</Button>
        </template>
        <template v-if="pagedView">
          <label>业务类型<select v-model="recordKind" :aria-label="semiActivity ? '操作日志业务类型' : '收发记录业务类型'"><option value="">全部业务</option><option v-for="kind in semiActivity ? semiActivityKinds : semiMovementKinds" :key="kind" :value="kind">{{ semiOperationLabel(kind) }}</option></select></label>
          <label>经办人<select v-model="recordActor" :aria-label="semiActivity ? '操作日志经办人' : '收发流水经办人'"><option value="">全部经办人</option><option v-for="name in semiActors" :key="name" :value="name">{{ name }}</option></select></label>
          <label>是否冲销<select v-model="recordState" :aria-label="semiActivity ? '操作日志是否冲销' : '收发流水是否冲销'"><option value="">全部</option><option value="ACTIVE">未冲销</option><option value="REVERSED">已冲销</option></select></label>
          <Button variant="outline" size="sm" :disabled="!recordFiltersActive" @click="resetRecordFilters">清空筛选</Button>
        </template>
    <SemiRequestGroup v-if="semi&&view==='pending-issues'&&data" :workspace="data" :search="search" @saved="load()" />
        <Button v-if="warehouse === 'fabric' && view === 'movements'" variant="outline" :disabled="!issueRecords.length" @click="exportFabricIssues">导出领用记录</Button>
        <div v-if="semiMovements" class="semi-toolbar-actions"><Button variant="outline" :disabled="loading" @click="load()">刷新</Button><Button variant="outline" :disabled="loading||!count" @click="exportSemiMovements">导出收发记录</Button><template v-if="config.actions.some(permitted)"><SemiRowActionMenu label="快捷登记" :disabled="loading || actionContextLoading"
          :items="config.actions.filter(permitted).map(kind => ({ id: kind, label: operationLabels[kind] }))" @choose="kind => startSemiAction(kind as WarehouseDocumentInput['kind'])" /></template></div>
        <div v-else-if="semi && !reworkDesk && config.actions.some(permitted)" class="warehouse-heading-actions semi-toolbar-actions">
          <Button v-for="kind in config.actions.filter(permitted)" :key="kind"
            :variant="(processingDesk && kind !== 'PROCESS_SEND') || (packagingDesk && kind === 'PACK_RECEIVE') || (semiMovements && kind !== 'ISSUE') ? 'outline' : 'default'"
            :disabled="loading || actionContextLoading" @click="startSemiAction(kind)">{{ kind === 'DEFECT_RETURN' ? '登记无原单不良退回' : operationLabels[kind] }}</Button>
        </div>
        <template v-else-if="!semi">
          <Button v-for="kind in config.actions" :key="kind" :disabled="loading || !permitted(kind)" @click="begin(kind)">{{ operationLabels[kind] }}</Button>
        </template>
      </div>
      <details v-if="section === 'overview' && warehouse === 'fabric'" class="warehouse-quick-help">
        <summary>登记领料申请怎么用？</summary><p>仓库代录车间需求，只建立申请，办理实际出库后才扣库存。</p>
      </details>
      <p v-if="fabricExceptions" class="exception-record-note">已办理的冲销记录 {{ count }} 笔 · 保留原单与更正原因，查看详情可追溯原单编号。</p>
      <details v-if="semiActivity" class="semi-risk-log"><summary>当前页高风险操作 · {{visibleRecords.filter(r=>['CORRECTION','STOCK_HOLD','STOCK_RELEASE','STOCKTAKE_POST','PERIOD_LOCK','PERIOD_UNLOCK'].includes(r.kind)).length}} 项</summary>
        <p v-for="row in visibleRecords.filter(r=>['CORRECTION','STOCK_HOLD','STOCK_RELEASE','STOCKTAKE_POST','PERIOD_LOCK','PERIOD_UNLOCK'].includes(r.kind))" :key="row.id">{{row.business_date}} · {{semiOperationLabel(row.kind)}} · {{semiVoucher(row.data.source_no)||'原凭证'}} <Button size="sm" variant="link" @click="detail=row">查看详情</Button></p>
      </details>
      <p v-if="semi && printError && !detail" class="fabric-row-error mx-6 my-3" role="alert">{{ printError }}</p>
      <SemiOutsideDesk v-if="processingDesk && handoffLane?.id === 'tasks' && data" :workspace="data" :visible-task-ids="visibleRecords.filter(r=>r.kind==='TASK').map(r=>r.id)" @saved="load()" />
      <SemiFeeWorkspace v-if="processingDesk && handoffLane?.id === 'tasks' && data" :task-id="typeof route.query.fee_task==='string'?route.query.fee_task:undefined" />
      <div v-if="processingDesk && handoffLane?.id==='sends' && printIds.length" class="semi-print-selection">
        <span>已选 {{printIds.length}} 笔加工发出<template v-if="hiddenPrintCount"> · {{hiddenPrintCount}} 笔不在当前页</template></span>
        <Button size="sm" :disabled="loading" @click="printSelectedDispatches">批量打印加工单</Button>
        <Button size="sm" variant="ghost" @click="printIds=[]">清空选择</Button>
      </div>
      <div v-if="handoffAxis && visibleRecords.length" class="semi-handoff-cards">
        <SemiHandoffProgress v-for="row in visibleRecords" :key="row.id" :row="row" :task="processingTask(row)" :show-task-totals="firstTaskDispatch.get(row.data.task_id) === row.id" :still-defective="stillDefectiveBySend.get(row.id)">
          <template #actions><label v-if="processingDesk&&!row.reversed" class="semi-print-check"><input v-model="printIds" type="checkbox" :value="row.id" :aria-label="'选择加工发出 '+semiVoucher(row.data.source_no)" />选择打印</label><SemiHandoffActions :row="row" :operate="permitted('ISSUE')" :correct="canCorrectSemi(row)" :busy="loading"
            @detail="detail = row" @print="printSemi(row)" @action="kind => semiRowAction(kind, row)" /></template>
        </SemiHandoffProgress>
      </div>
      <SemiMovementRecords v-else-if="semiMovements" :rows="visibleRecords" :related="documentPage?.related" :can-return="permitted('RETURN')" :busy="loading || actionContextLoading"
        @detail="detail = $event" @return="row => startSemiRowAction('RETURN', row)" />
      <SemiDocumentRecords v-else-if="semi && !handoffAxis" :rows="visibleRecords" :activity="semiActivity" :corrections="semiDifferences"
        :busy="loading || actionContextLoading" :issue="permitted('ISSUE')" :actions="rowActions" :can-correct="canCorrectSemi" :destination="destination"
        @action="semiRowAction" @detail="detail = $event" @print="printSemi" />
      <div v-else-if="!semi && !handoffAxis" class="warehouse-table-scroll" tabindex="0" role="region" aria-label="业务记录">
        <table class="warehouse-records-table"><thead><tr><th>{{ fabricExceptions ? '更正日期 / 原业务' : semiActivity ? '业务 / 时间' : '业务 / 日期' }}</th><th>{{ semi ? '产品 / 数量进度' : '物料 / 数量进度' }}</th><th>{{ fabricExceptions ? '更正原因' : '仓位 / 去向' }}</th><th>来源凭证</th><th>经办人</th><th>操作</th></tr></thead><tbody>
          <tr v-for="row in visibleRecords" :key="row.id">
            <td :data-label="fabricExceptions ? '更正日期 / 原业务' : '业务 / 日期'"><template v-if="fabricExceptions"><strong>{{ row.business_date }}</strong><small>{{ originalKindLabels[row.data.reversed_kind || ''] || '原单' }}冲销</small></template><template v-else><strong>{{ warehouse === 'fabric' ? rawReturn(row) ? '委外原料退回' : fabricOperationLabel(row.kind) : semiOperationLabel(row.kind) }}</strong><template v-if="semiActivity"><small>业务日期 {{ row.business_date }}</small><small>登记时间 {{ formatBusinessDateTime(row.occurred_at) }}</small></template><small v-else>{{ row.business_date }}</small></template></td>
            <td data-label="物料 / 数量进度"><strong>{{ rowTitle(row) }}</strong><small>{{ row.data.item_code || row.batch_snapshot?.item_code }}<template v-if="row.data.process_state || row.batch_snapshot?.process_state"> · {{ row.data.process_state || row.batch_snapshot?.process_state }}</template></small><span v-if="row.data.quantity">{{ displayQuantity(row.data.quantity) }} {{ row.data.unit || row.batch_snapshot?.unit }}</span><small v-if="fabricInventory && row.kind === 'ISSUE' && !row.reversed">已退 {{ displayQuantity(row.returned_quantity || '0') }} · <template v-if="cuttingIssue(row)"><template v-if="row.cutting_return_limit">{{ row.cutting_return_limit.day }} 可退 {{ displayQuantity(row.cutting_return_limit.quantity) }} {{ row.data.unit || row.batch_snapshot?.unit }}</template><template v-else>可退额度待核对</template></template><template v-else>可退 {{ displayQuantity(remaining(row.data.quantity, row.returned_quantity)) }} {{ row.data.unit || row.batch_snapshot?.unit }}</template></small><small v-else>{{ documentProgress(row, undefined, semi ? undefined : fabricQuantity) }}</small><small v-if="fabricMovements && supplierPolicyLabel(row)">{{ supplierPolicyLabel(row) }}</small></td>
            <td :data-label="fabricExceptions ? '更正原因' : '仓位 / 去向'"><template v-if="fabricExceptions">{{ row.data.reason || '—' }}</template><template v-else-if="row.kind === 'TRANSFER'">{{ row.batch_snapshot?.location }} → {{ row.data.location }}</template><template v-else>{{ row.data.location || row.batch_snapshot?.location || '—' }}<small>{{ row.data.counterparty || '—' }}</small></template></td>
            <td data-label="来源凭证">{{ (semi ? semiVoucher(row.data.source_no) : row.data.source_no) || '未另填凭证' }}<small v-if="row.data.original_id">已关联原单</small><small v-if="issueGroupFor(row)">配套：{{ issueGroupFor(row)?.order_no }} · {{ issueGroupFor(row)?.name }}</small><small v-if="row.data.cutting_request">裁床订单 {{row.data.cutting_request.order_no}} · {{row.data.cutting_request.task_name}} · BOM V{{row.data.cutting_request.bom_version}} / 计划V{{row.data.cutting_request.plan_version}}<br />仓库：{{row.data.cutting_request.warehouse_material.code}} / {{row.data.cutting_request.warehouse_material.spec}} / {{row.data.cutting_request.warehouse_material.color}} / {{row.data.cutting_request.warehouse_material.unit}}<br />裁床：{{row.data.cutting_request.cutting_material.code}} / {{row.data.cutting_request.cutting_material.specification}} / {{row.data.cutting_request.cutting_material.color}}<br />对应依据：{{row.data.cutting_request.mapping_basis}}</small></td>
            <td data-label="经办人">{{ row.actor_name }}</td>
            <td class="warehouse-record-actions" :class="{ 'semi-row-actions': semi }">
              <Button v-if="canCorrectMovement(row) && visibleAction('CORRECTION')" title="原单录错时整单冲销，保留原记录和更正原因" variant="outline" size="sm" :disabled="loading || !permitted('CORRECTION')" @click="correct(row)">冲销</Button>
              <Button v-if="fabricMovements && permitted('SUPPLIER_REPLACEMENT') && row.kind === 'SUPPLIER_RETURN' && !row.reversed && row.data.supplier_return_policy !== 'NO_REPLACEMENT' && Number(remaining(row.data.quantity, row.replaced_quantity)) > 0" variant="outline" size="sm" :disabled="loading || !permitted('SUPPLIER_REPLACEMENT')" @click="receiveReplacement(row)">登记补回</Button>
              <Button v-if="fabricMovements && permitted('SUPPLIER_RETURN') && row.supplier_return_batches?.length" variant="outline" size="sm" :disabled="loading || !permitted('SUPPLIER_RETURN')" @click="returnToSupplier(row)">退给供应商</Button>
              <Button v-if="isReturnableIssue(row) && visibleAction('RETURN')" :title="isSubcontractSend(row) ? '到原委外单登记这笔实发的退回数量' : '原出库正确，车间实际退回材料时登记；可分次退料'" variant="outline" size="sm" :disabled="loading || !permitted('RETURN')" @click="returnIssue(row)">{{ isSubcontractSend(row) ? '委外原料退回' : '退料' }}</Button>
              <Button v-if="hasUnissuedRemainder(row) && visibleAction('ISSUE')" size="sm" :disabled="!permitted('ISSUE')" @click="issueRequest(row)">办理出库</Button>
              <Button v-if="canCloseRequest(row) && visibleAction('REQUEST_CLOSE')" variant="outline" size="sm" :disabled="!permitted('REQUEST_CLOSE')" @click="closeRequest(row)">关闭未发余量</Button>
              <Button variant="outline" size="sm" :data-semi-focus="semi ? `detail:${row.id}` : undefined" @click="detail = row">详情</Button>
            </td>
          </tr>
        </tbody></table>
      </div>
      <div v-if="!count && (!pagedView || !loading)" class="warehouse-empty" role="status"><h3>暂无{{ handoffLane?.label || title || '业务记录' }}</h3><p>{{ recordFiltersActive || pendingHandoffs ? '试试调整筛选条件。' : fabricExceptions ? '从原单办理冲销后会显示在这里；正常分批到货请继续在待收料跟进。' : '办理对应业务后，记录会显示在这里。' }}</p></div>
      <footer class="warehouse-list-footer"><span>共 {{ count }} 条</span><div><Button variant="outline" size="sm" :disabled="offset === 0 || (!!pagedView && loading)" @click="changePage(-1)">上一页</Button><Button variant="outline" size="sm" :disabled="offset + 50 >= count || (!!pagedView && loading)" @click="changePage(1)">下一页</Button></div></footer>
      </template>
    </template>
    <Teleport to="body">
      <div v-if="draft" class="warehouse-operation-overlay" :class="{ 'fabric-touch-overlay': warehouse === 'fabric' }"><FocusScope as-child loop :trapped="!masterEdit" @unmount-auto-focus="restoreFormFocus"><form ref="formElement" :inert="!!masterEdit" class="warehouse-operation-dialog" :class="{ 'fabric-touch-dialog': warehouse === 'fabric', 'semi-operation-dialog': semi }" role="dialog" aria-modal="true" :aria-label="operationLabels[draft.kind]" @keydown.esc.prevent="close" @submit.prevent="submit">
        <header><div><h2>{{ operationLabels[draft.kind] }}</h2><p>{{ warehouse === 'fabric' ? '布料仓' : '半成品仓' }} · 华康 C</p></div><Button type="button" variant="outline" :disabled="saving || !!frozen" @click="close">关闭</Button></header>
        <div class="warehouse-operation-form">
          <SemiTaskFields v-if="semi && draft.kind === 'TASK'" v-model="draft" :disabled="saving || !!frozen" :linked="!!orderScope" :releases="releases"
            :products="activeMaster('PRODUCT')" :units="activeMaster('UNIT')" :states="activeMaster('PROCESS_STATE')" :partners="counterparties" :can-add="canEditMaster"
            @release="selectRelease" @edit-line="markPaperLineEdited" @add="kind => openMaster({ kind, partnerType: taskPartnerType })" @product="fillProduct" />
          <template v-else-if="stockControlForm">
            <div v-if="selectedBatch" class="operation-stock-card">
              <strong>{{ selectedBatch.item_name }} · {{ selectedBatch.item_code }}</strong>
              <span>{{ selectedBatch.lot || '未填批号' }} · {{ selectedBatch.location_label || selectedBatch.location }}</span>
              <strong>结余 {{ displayQuantity(selectedBatch.quantity) }} {{ selectedBatch.unit }}</strong>
            </div>
            <p v-if="draft.kind === 'STOCK_HOLD' || draft.kind === 'STOCK_RELEASE'" class="fabric-message">按 QC 或主管通知执行发料管控，保留确认依据。</p>
            <fieldset :disabled="saving || !!frozen" class="warehouse-operation-fields">
              <label>业务日期<input v-model="draft.business_date" type="date" required aria-label="业务日期" /></label>
              <label>{{ draft.kind === 'STOCK_HOLD' || draft.kind === 'STOCK_RELEASE' ? '通知人 / QC 确认人（选填）' : '确认人（选填）' }}
                <input v-model.trim="draft.responsible_person" maxlength="128" aria-label="确认人" />
              </label>
              <label v-if="draft.kind === 'DEFECT_TO_NORMAL' || draft.kind === 'DEFECT_SCRAP'">本次处置数量
                <input v-model.trim="draft.quantity" required inputmode="decimal" maxlength="32" aria-label="本次数量" />
              </label>
              <label v-if="needsLocation">目标仓位<WarehouseLocationPicker v-model="draft.location_id" :locations="activeLocations" :disabled="saving || !!frozen" /></label>
              <label class="full">原因 / 依据<textarea v-model.trim="draft.reason" required rows="2" maxlength="1000" aria-label="业务依据" /></label>
            </fieldset>
          </template>
          <template v-else>
          <p v-if="draft.kind === 'SEMI_RELEASE'" class="fabric-message">按已有放产单登记计划。实际到仓时，另办实收并选择对应仓位。</p>
          <p v-if="draft.kind === 'CORRECTION'" class="fabric-message">冲销保留原单和原因。已有后续业务的单据需先核对关联记录。</p>
          <p v-if="draft.kind === 'PACK_RECEIVE'" class="fabric-message">此操作为仓库代录包装接收回执，须填写实际接收人，回执备注可选填；不会再次扣库存。</p>
          <p v-if="draft.kind === 'RELEASE_LINK'" class="fabric-message">补挂后与原记录绑定不可撤销，请先核对无误再保存。</p>
          <div v-if="draft.kind === 'PROCESS_RETURN'" class="fabric-message">
            <p>本次产出量按加工任务的产品和单位记录；本轮核销量按原发出单位填写，不能直接用产出量相减。</p>
            <p v-if="actionSource && processingTask(actionSource)">任务 {{ semiVoucher(processingTask(actionSource)?.data.source_no) || '原加工任务' }} · 产出 {{ processingTask(actionSource)?.data.item_code }} {{ processingTask(actionSource)?.data.item_name }} · 尚待回 {{ actionSource.task_pending_output_quantity || '0' }} {{ processingTask(actionSource)?.data.unit }}；本发出待核销 {{ actionSource.input_pending_quantity || '0' }} {{ actionSource.data.unit }}</p>
          </div>
          <div v-if="correctionTarget?.kind === 'TASK_CLOSE'" class="fabric-message">
            <p>恢复加工任务 {{ semiVoucher(correctionTarget.data.task_close_voucher || documentsById.get(correctionTarget.data.original_id)?.data.source_no) || '原加工任务' }}：{{ taskSettlement(correctionTarget) }}。只恢复原差异追收，仓内实物不变。</p>
            <p v-for="line in correctionTarget.data.settled_input_differences || []" :key="line.send_id">{{ semiVoucher(line.source_no || documentsById.get(line.send_id)?.data.source_no) || '原发出凭证' }} · {{ line.quantity }} {{ line.unit }}</p>
          </div>
          <p v-else-if="correctionTarget" class="fabric-message">本次整单冲销：{{ rowTitle(correctionTarget) }} · {{ correctionTarget.business_date }} · {{ displayQuantity(correctionTarget.data.quantity) }} {{ correctionTarget.data.unit || correctionTarget.batch_snapshot?.unit }} · {{ correctionTarget.data.counterparty }}。请核对原单及整单数量。</p>
          <div v-if="returnOriginal" class="operation-stock-card"><strong>{{ returnOriginal.kind === 'PROCESS_SEND' ? '原加工发出：' : returnOriginal.kind === 'PACK_SEND' ? '原包装发出：' : '原出库：' }}{{ rowTitle(returnOriginal) }}</strong><span>{{ returnOriginal.data.item_code || returnOriginal.batch_snapshot?.item_code }} · {{ returnOriginal.business_date }} · 领用方：{{ returnOriginal.data.counterparty }}</span><div><span>实发 {{ displayQuantity(returnOriginal.data.quantity) }} · 已退 {{ displayQuantity((returnOriginal.kind === 'PROCESS_SEND' ? returnOriginal.raw_returned_quantity : returnOriginal.returned_quantity) || '0') }}</span><strong v-if="cuttingReturnId && validReturnLimit">可退 {{ displayQuantity(validReturnLimit.quantity) }} {{ returnOriginal.data.unit || returnOriginal.batch_snapshot?.unit }}</strong><strong v-else-if="!cuttingReturnId">可退 {{ displayQuantity(returnDue) }} {{ returnOriginal.data.unit || returnOriginal.batch_snapshot?.unit }}</strong></div><small>{{ semi ? '按实际收回数量登记，产品和原单位沿用原发出单。' : '按实际收回数量登记，物料、单位和领用方沿用原出库单。' }}</small>
            <template v-if="cuttingReturnId">
              <small v-if="returnLimitLoading" role="status">正在读取所选业务日期的裁床可退余料…</small>
              <small v-else-if="!returnDay">请选择业务日期后核对可退余料。</small>
              <small v-else-if="returnLimitError" role="alert">可退余料读取失败。{{ returnLimitError }} <Button type="button" variant="outline" size="sm" @click="returnLimitRetry++">重新读取</Button></small>
              <small v-else-if="validReturnLimit?.reason" role="status">{{ validReturnLimit.reason }}</small>
              <small v-else-if="returnQuantityExceeded" role="status">本次数量超过所选业务日期的可退余料。</small>
            </template>
          </div>
           <div v-if="selectedBatch && !issuing && draft.kind !== 'SUPPLIER_RETURN'" class="operation-stock-card"><strong>{{ selectedBatch.item_name }}</strong><span>{{ selectedBatch.item_code }} · {{ selectedBatch.lot || '—' }} <template v-if="!semi && selectedBatch.roll_no">· 卷 {{ selectedBatch.roll_no }}</template></span><div><span>当前仓位：{{ selectedBatch.location_label || selectedBatch.location }} <b v-if="!selectedBatch.location_verified">（待核实）</b></span><strong>结余 {{ displayQuantity(selectedBatch.quantity) }} {{ selectedBatch.unit }}</strong></div></div>
          <p v-if="needsLocation && !activeLocations.length" class="fabric-error">尚无可用仓位，请先到基础资料建立仓库与仓位。</p>
          <p v-if="draft.kind === 'LOCATION_BIND'" class="fabric-message">核实旧记录的实际存放位置，只关联正式仓位，不增加或扣减库存。实物已经移动的情况需另行登记调仓。</p>
          <div v-if="actionSource && (lightClose || ['DEFECT_RETURN', 'REWORK_RETURN', 'RELEASE_LINK'].includes(draft.kind))" class="operation-stock-card">
            <strong>{{ semiDocumentTitle(actionSource) }}</strong><span>{{ actionSource.data.counterparty }}</span>
            <small v-if="draft.kind === 'DEFECT_RETURN'">已签收 {{ displayQuantity(actionSource.received_quantity) }} {{ actionSource.data.unit }} · 可退不良 {{ signedDefectAllowance(actionSource) }} {{ actionSource.data.unit }}</small>
            <small v-if="draft.kind === 'REWORK_RETURN' || draft.kind === 'REWORK_CLOSE' || draft.kind === 'PACK_CLOSE'">待处理 {{ pendingHandoffQuantity(actionSource) || '0' }} {{ actionSource.data.unit }}</small>
          </div>
          <fieldset :disabled="saving || !!frozen" class="warehouse-operation-fields">
            <label v-if="draft.kind === 'RELEASE_LINK' || (semi && (draft.kind === 'RECEIPT' || standaloneDefect) && !orderScope && (releases.length || draft.release_id))" class="full">
              {{ draft.kind === 'RELEASE_LINK' ? '补挂放产明细' : '关联放产明细（选填）' }}
              <select v-model="draft.release_id" aria-label="关联放产明细" :required="draft.kind === 'RELEASE_LINK'" @change="selectRelease">
                <option value="">{{ draft.kind === 'RELEASE_LINK' ? '请选择匹配的放产明细' : '放产待核对' }}</option>
                <option v-for="row in linkReleaseChoices" :key="row.id" :value="row.id">{{ row.data.production_no }} · {{ row.data.part }} · {{ row.data.label_code || '无布标' }} · {{ semiVoucher(row.data.source_no) || '原放产单' }} / {{ row.data.source_line }}</option>
              </select>
            </label>
            <p v-if="draft.kind === 'RELEASE_LINK' && !linkReleaseChoices.length" class="full" role="status">暂无产品、单位和实收状态匹配的放产明细，请先核对放产记录。</p>
            <div v-if="linkedRelease || (orderScope && progressRelease)" class="full issue-readback" role="group" aria-label="已关联放产明细">
              <small>已关联放产明细</small>
              <p>{{ (linkedRelease || progressRelease)?.data.production_no }} · {{ (linkedRelease || progressRelease)?.data.part }} · {{ (linkedRelease || progressRelease)?.data.label_code || '无布标' }}</p>
              <small v-if="linkedReceipt && linkedRelease">{{ linkedRelease.data.item_code }} · {{ linkedRelease.data.item_name }} · {{ linkedRelease.data.process_state }} · 收料单位 {{ linkedRelease.data.unit }}</small>
              <small>{{ semiVoucher((linkedRelease || progressRelease)?.data.source_no) || '原放产单' }} / {{ (linkedRelease || progressRelease)?.data.source_line }}</small>
            </div>
            <p v-if="releaseUnavailable" class="full fabric-error" role="alert">所选放产明细已冲销或无法办理，请重新核对来源。</p>
            <label>{{ draft.kind === 'SEMI_RELEASE' ? '放产日期' : '业务日期' }}<input v-model="draft.business_date" type="date" required aria-label="业务日期" /></label>
            <label v-if="draft.kind === 'SEMI_RELEASE'">放产来源单号<input v-model.trim="draft.source_no" required maxlength="128" aria-label="来源单号" placeholder="填写已有放产单号" /></label>
            <template v-else-if="draft.kind === 'SUPPLIER_REPLACEMENT'">
              <div class="full issue-readback"><strong>{{ replacementSource?.data.item_name }} · {{ replacementSource?.data.counterparty }}</strong><p>原退料 {{ displayQuantity(replacementSource?.data.quantity) }} · 已补 {{ displayQuantity(replacementSource?.replaced_quantity || '0') }} · 待补 {{ displayQuantity(replacementDue) }} {{ replacementSource?.data.unit }}</p></div>
              <label>补货凭证号（选填）<input v-model.trim="draft.source_no" maxlength="128" /></label>
            </template>
            <template v-else-if="draft.kind === 'SUPPLIER_RETURN'">
              <div class="full issue-readback"><strong>{{ supplierReceipt?.data.item_name }} · {{ supplierReceipt?.data.counterparty }}</strong><p>原入库凭证 {{ draft.source_no }} · 缸号 {{ supplierReceipt?.data.lot || '未登记' }} · 卷号 {{ supplierReceipt?.data.roll_no || '未登记' }}</p></div>
              <label>退货批次<select v-model="draft.batch_id" required @change="setSupplierQuantity"><option v-for="batch in supplierReceipt?.supplier_return_batches" :key="batch.id" :value="batch.id">{{ batch.location }} · 可退 {{ displayQuantity(batch.quantity) }} {{ supplierReceipt?.data.unit }}</option></select></label>
              <p v-if="!supplierBatch" class="full fabric-message" role="status">原批次的可退数量已变化，请核对退货批次。</p>
              <label>退货处理方式<select v-model="draft.supplier_return_policy" aria-label="退货处理方式"><option v-for="(label, policy) in supplierPolicyLabels" :key="policy" :value="policy">{{ label }}</option></select></label>
              <label>退料方式<select v-model="supplierReturnMode" aria-label="退料方式" @change="setSupplierQuantity"><option value="full">全退（所选批次可退量）</option><option value="partial">部分退料</option></select></label>
            </template>
            <label v-else-if="!lightClose && draft.kind !== 'RELEASE_LINK'">{{ standaloneDefect ? '纸单号 / MA号' : draft.kind === 'REWORK_SEND' ? '送修凭证号（选填）' : `来源单号 / 手工凭证号${needsItem || zeroProcessingSupplement ? '（必填）' : '（选填）'}` }}<input v-model.trim="draft.source_no" :required="needsItem || zeroProcessingSupplement" maxlength="128" aria-label="来源单号" :placeholder="linkedReceipt ? '填写本次收货凭证号' : needsItem ? '保留原单编号，手工单可自行编号' : '有外部凭证时填写'" /></label>
            <label v-if="semi && draft.kind === 'PROCESS_RETURN'">本次回货凭证行号{{ zeroProcessingSupplement ? '（必填）' : '（有纸单请填写）' }}<input v-model.trim="draft.source_line" :required="zeroProcessingSupplement" maxlength="128" aria-label="回货凭证行号" /></label>
            <template v-if="needsItem">
              <label v-if="!semi || paperLineKinds.includes(draft.kind)">{{ semi ? '纸单行号' : '来源明细编号' }}<input v-model.trim="draft.source_line" required maxlength="128" :aria-label="semi ? '纸单行号' : '来源明细编号'" @input="markPaperLineEdited" /></label>
              <label v-if="!semi">来源版本（选填）<input v-model.trim="draft.source_version" maxlength="128" aria-label="来源版本" /></label>
              <template v-if="draft.kind === 'SEMI_RELEASE'">
                <label>生产单号<input v-model.trim="draft.production_no" required maxlength="128" aria-label="生产放产单号" /></label>
                <label>部位<input v-model.trim="draft.part" required maxlength="128" placeholder="如头、身体、衣服" /></label>
                <label>布标日期码（选填）<input v-model.trim="draft.label_code" maxlength="128" /></label>
                <SemiMasterChoice v-model="draft.source_department" label="来单部门" :options="activeMaster('PARTNER', ['SOURCE_DEPT'])" :can-add="canEditMaster" @add="openMaster({ kind: 'PARTNER', target: 'source_department', partnerType: 'SOURCE_DEPT' })" />
                <label>合同号（选填）<input v-model.trim="draft.contract_no" maxlength="128" aria-label="合同号" /></label>
                <label>货号 / 款号（选填）<input v-model.trim="draft.style_no" maxlength="128" aria-label="货号 / 款号" /></label>
                <SemiMasterChoice v-model="draft.processor_name" label="默认加工厂" :maxlength="255" :options="activeMaster('PARTNER', processorTypes)" :can-add="canEditMaster" @add="openMaster({ kind: 'PARTNER', target: 'processor_name', partnerType: 'EXTERNAL_PROCESSOR' })" />
              </template>
              <template v-if="!linkedReceipt">
                <SemiMasterChoice v-if="semi" v-model="draft.item_code" label="产品编码" accessible-label="物料产品编码" :options="activeMaster('PRODUCT')" by-code required :can-add="canEditMaster" @add="openMaster({ kind: 'PRODUCT' })" @picked="fillProduct" />
                <label v-else>物料 / 产品编码<input v-model.trim="draft.item_code" required maxlength="128" aria-label="物料产品编码" /></label>
                <label>名称规格<input v-model.trim="draft.item_name" required maxlength="255" aria-label="名称规格" /></label>
                <template v-if="semi">
                  <SemiMasterChoice v-model="draft.unit" label="原单位" :options="activeMaster('UNIT')" required :maxlength="32" :can-add="canEditMaster" @add="openMaster({ kind: 'UNIT' })" />
                  <SemiMasterChoice v-model="draft.process_state" :label="draft.kind === 'TASK' ? '计划产出加工状态' : draft.kind === 'SEMI_RELEASE' ? '计划实收状态' : '加工状态'" accessible-label="加工状态" :options="activeMaster('PROCESS_STATE')" required :maxlength="64" :can-add="canEditMaster" @add="openMaster({ kind: 'PROCESS_STATE' })" />
                </template>
                <template v-else>
                  <label>原单位<input v-model.trim="draft.unit" required maxlength="32" aria-label="原单位" placeholder="码、米、件等" /></label>
                  <label>物料分类<select v-model="draft.material_category" aria-label="物料分类"><option value="FABRIC">布料</option><option value="ACCESSORY">辅料</option><option value="THREAD">线</option></select></label>
                </template>
              </template>
              <SemiMasterChoice v-if="semi && draft.kind !== 'SEMI_RELEASE'" v-model="draft.counterparty" :label="standaloneDefect ? '退回方' : draft.kind === 'REQUEST' ? '领用方' : '来源单位'" accessible-label="往来单位" required :maxlength="255" :options="counterparties" :can-add="canEditMaster" @add="openMaster({ kind: 'PARTNER', partnerType: taskPartnerType })" />
              <label v-else-if="!semi && draft.kind !== 'SEMI_RELEASE'">来源单位 / 领用方 / 加工方<input v-model.trim="draft.counterparty" required maxlength="255" aria-label="往来单位" /></label>
              <label v-if="draft.kind !== 'SEMI_RELEASE' && !draft.release_id">生产 / 放产单号（选填）<input v-model.trim="draft.production_no" maxlength="128" aria-label="生产放产单号" /></label>
              <label v-if="draft.kind === 'TASK' || draft.kind === 'REQUEST'">{{ draft.kind === 'TASK' ? '加工工序 / 返工说明' : '领用用途（选填）' }}<input v-model.trim="draft.purpose" :required="draft.kind === 'TASK'" maxlength="255" aria-label="用途工序" /></label>
              <label v-if="draft.kind === 'TASK' || draft.kind === 'SEMI_RELEASE'">{{ draft.kind === 'TASK' ? '要求回货日期（选填）' : '应收日期（选填）' }}<input v-model="draft.due_date" type="date" aria-label="要求回货日期" /></label>
            </template>
            <div v-if="fixedIssueRequest" class="full issue-readback" role="group" aria-label="已关联领料申请">
              <small>已关联领料申请</small>
              <p v-if="linkedIssueRequest">{{ issueRequestLabels.get(linkedIssueRequest.id) }}</p>
              <small v-if="linkedIssueRequest">本单待发 {{ displayQuantity(remaining(linkedIssueRequest.data.quantity, linkedIssueRequest.issued_quantity)) }} {{ linkedIssueRequest.data.unit }}</small>
              <p v-else role="status">该申请已无待发余量或已不可办理，请核对原单。</p>
            </div>
            <label v-else-if="referenceKinds(draft.kind, warehouse).length" class="full">
              {{ draft.kind === 'ISSUE' ? '关联领料申请（选填）' : '关联原单' }}
              <select v-model="draft.original_id" :disabled="!!correctionTarget || fixedOriginal || !!orderScope" :required="draft.kind !== 'ISSUE'" aria-label="关联原单" @change="selectOriginal">
                <option value="">{{ semi ? referencePlaceholder(draft.kind) : draft.kind === 'ISSUE' ? '不关联申请，直接出库' : '请选择原发出单' }}</option>
                <option v-for="row in originalOptions" :key="row.id" :value="row.id">
                  <template v-if="issuing">{{ issueRequestLabels.get(row.id) }}</template>
                  <template v-else-if="semi">{{ semiDocumentTitle(row) }} · {{ documentProgress(row) }}</template>
                  <template v-else>{{ row.data.source_no }} · {{ rowTitle(row) }} · {{ documentProgress(row, undefined, fabricQuantity) }} · {{ row.id }}</template>
                </option>
              </select>
              <small v-if="linkedIssueRequest">本单待发 {{ displayQuantity(remaining(linkedIssueRequest.data.quantity, linkedIssueRequest.issued_quantity)) }} {{ linkedIssueRequest.data.unit }}</small>
            </label>
            <label v-if="draft.kind === 'PROCESS_SEND'" class="full">本轮加工任务<select v-model="draft.task_id" required :disabled="fixedTask" aria-label="本轮加工任务"><option value="">请选择任务</option><option v-for="row in tasks" :key="row.id" :value="row.id">{{ semiVoucher(row.data.source_no) || row.business_date }} · {{ row.data.item_name }} · {{ row.data.process_state }} · {{ row.data.counterparty }}</option></select></label>
            <p v-if="!issuing && data?.documents.find(r => r.id === draft?.original_id)?.data.cutting_request" class="full fabric-message">裁床申请按冻结订单、任务、BOM及物料版本核对；发料不代表裁床已签收或生产耗用。关闭余量不冲回已发数量。</p>
            <div v-if="soleIssueBatch && draft.batch_id === soleIssueBatch.id" class="full issue-readback" role="group" aria-label="出库批次">
              <small>出库批次</small>
              <p>{{ issueBatchLabels.get(soleIssueBatch.id) }}</p>
            </div>
            <label v-else-if="needsBatch" class="full">
              {{ draft.kind === 'TRANSFER' ? '来源批次 / 仓位' : issuing ? '出库批次' : '出入库批次' }}
              <select v-model="draft.batch_id" required :disabled="fixedBatch" aria-label="实际批次" @change="selectProcessingBatch">
                <option value="">{{ fixedIssueRequest ? '请选择实际出库的批次' : '请选择批次' }}</option>
                <option v-for="row in selectableBatches" :key="row.id" :value="row.id">
                  <template v-if="issuing">{{ issueBatchLabels.get(row.id) }}</template>
                  <template v-else>{{ row.item_code }} · {{ row.item_name }} · {{ row.process_state }} · {{ row.location_label || row.location }}<template v-if="row.lot"> · 批号 {{ row.lot }}</template> · 结余 {{ displayQuantity(row.quantity) }} {{ row.unit }} · {{ semiVoucher(row.source_no) || row.received_on }}<template v-if="!semi"> · {{ row.id.slice(-8) }}</template></template>
                </option>
              </select>
              <small v-if="selectedBatch && !issuing">原单位：{{ selectedBatch.unit }}，实物结余：{{ displayQuantity(selectedBatch.quantity) }}<template v-if="draft.kind !== 'REWORK_SEND'">，可出库：{{ displayQuantity(selectedBatch.available_quantity) }}</template></small>
              <small v-else-if="linkedIssueRequest && !selectableBatches.length" role="status">该申请暂无匹配的可出库批次。</small>
            </label>
            <label v-if="!lightClose && !['QUALITY', 'CORRECTION', 'LOCATION_BIND', 'REQUEST_CLOSE', 'RELEASE_LINK'].includes(draft.kind)">{{ draft.kind === 'REQUEST' ? '申请数量' : draft.kind === 'SEMI_RELEASE' ? '计划实收数量' : draft.kind === 'PROCESS_RETURN' ? '本次实际产出数量' : '本次实际数量' }}<input v-model.trim="draft.quantity" :readonly="draft.kind === 'SUPPLIER_RETURN' && supplierReturnMode === 'full'" required inputmode="decimal" aria-label="本次数量" :placeholder="draft.kind === 'SEMI_RELEASE' ? '按放产单填写' : '请按本次实物填写'" /></label>
            <label v-if="draft.kind === 'PROCESS_RETURN'">本次核销发出量（原发出单位；原投入已核清时可填0）<input v-model.trim="draft.consumed_quantity" required inputmode="decimal" aria-label="核销发出量" /></label>
            <SemiMasterChoice v-if="semi && draft.kind === 'ISSUE' && !draft.original_id" v-model="draft.counterparty" label="领用方" required :maxlength="255" :options="counterparties" :can-add="canEditMaster" @add="openMaster({ kind: 'PARTNER', partnerType: taskPartnerType })" />
            <label v-else-if="draft.kind === 'ISSUE'">领用部门 / 领用方<input v-model.trim="draft.counterparty" required maxlength="255" aria-label="领用方" :readonly="!!draft.original_id" :placeholder="semi ? '例如包装部门或加工车间' : '例如裁床、车间或外发厂'" /></label>
            <label v-if="draft.kind === 'ISSUE'">领用用途（选填）<input v-model.trim="draft.purpose" maxlength="255" aria-label="领用用途" /></label>
            <SemiMasterChoice v-if="draft.kind === 'PACK_SEND'" v-model="draft.counterparty" label="包装接收部门" required :maxlength="255" :options="counterparties" :can-add="canEditMaster" @add="openMaster({ kind: 'PARTNER', partnerType: 'PACKAGING' })" />
            <template v-if="draft.kind === 'REWORK_SEND'">
              <SemiMasterChoice v-model="draft.counterparty" label="承修方" required :maxlength="255" :options="activeMaster('PARTNER', processorTypes)" :can-add="canEditMaster" @add="openMaster({ kind: 'PARTNER', partnerType: 'EXTERNAL_PROCESSOR' })" />
              <label>预计回期（选填）<input v-model="draft.due_date" type="date" aria-label="预计回期" /></label>
              <p v-if="selectedBatch">本批最多可送修 {{ displayQuantity(selectedBatch.rework_available_quantity) }} {{ selectedBatch.unit }}</p>
            </template>
            <label v-if="draft.kind === 'REWORK_RETURN'">回仓结果<select v-model="draft.batch_bucket" aria-label="回仓结果"><option :value="undefined">修好回仓</option><option value="DEFECT_PENDING">仍不良，回待处理区</option></select></label>
            <template v-if="needsLocation"><label>{{ draft.kind === 'LOCATION_BIND' ? '实际所在仓位' : draft.kind === 'TRANSFER' ? '调入仓位' : draft.kind === 'RETURN' ? '退回仓位' : '入库仓位' }}<WarehouseLocationPicker :category="locationCategory" :disabled="saving || !!frozen" v-model="draft.location_id" :locations="activeLocations" /></label><label v-if="['RECEIPT', 'PROCESS_RETURN', 'SUPPLIER_REPLACEMENT', 'DEFECT_RETURN', 'REWORK_RETURN'].includes(draft.kind)">{{ semi ? '批号' : '缸号 / 批号' }}{{ standaloneDefect || (warehouse === 'fabric' && draft.material_category === 'FABRIC') ? '' : '（选填）' }}<input v-model.trim="draft.lot" :required="standaloneDefect || (warehouse === 'fabric' && draft.material_category === 'FABRIC')" maxlength="128" :aria-label="semi ? '批号' : '缸号批号'" /></label><label v-if="warehouse === 'fabric' && ['RECEIPT', 'SUPPLIER_REPLACEMENT'].includes(draft.kind)">卷号（选填）<input v-model.trim="draft.roll_no" maxlength="128" aria-label="卷号" /></label></template>
            <label v-if="standaloneDefect" class="full">业务归属（选填）<input v-model.trim="draft.business_note" maxlength="500" aria-label="业务归属" placeholder="如 A/B 排期、客供料或余料" /></label>
            <label v-if="draft.kind === 'PACK_RECEIVE'">实际接收人<input v-model.trim="draft.responsible_person" required maxlength="128" aria-label="实际接收人" /></label>
            <label v-if="draft.kind === 'SUPPLIER_RETURN'">退料原因（选填）<select v-model="supplierReason" aria-label="退料原因" @change="draft.reason = supplierReason === '其他' ? '' : supplierReason"><option value="">不填写</option><option v-for="reason in supplierReasons" :key="reason">{{ reason }}</option><option>其他</option></select></label>
            <label v-if="draft.kind === 'SUPPLIER_RETURN' && supplierReason === '其他'" class="full">其他原因（选填）<textarea v-model.trim="draft.reason" maxlength="1000" rows="2" /></label>
            <label v-if="draft.kind !== 'SUPPLIER_RETURN' && draft.kind !== 'RELEASE_LINK'" class="full">{{ lightClose ? '结案原因' : draft.kind === 'LOCATION_BIND' ? '仓位核对依据（必填）' : draft.kind === 'REQUEST_CLOSE' ? '关闭未发余量原因（必填）' : draft.kind === 'CORRECTION' ? '冲销原因（必填）' : '业务依据 / 差异原因 / 备注（选填）' }}<textarea v-model.trim="draft.reason" :required="lightClose || ['CORRECTION', 'LOCATION_BIND', 'REQUEST_CLOSE'].includes(draft.kind)" maxlength="1000" :rows="lightClose || undoClosure ? 2 : 3" aria-label="业务依据" :placeholder="lightClose ? '如短少、破损或无法修回' : draft.kind === 'LOCATION_BIND' ? '请填写实物位置的核对依据' : draft.kind === 'CORRECTION' ? '请说明录错或冲销的原因' : '有需要补充的情况再填写'" /></label>
            <div v-if="draft.kind === 'TASK_CLOSE'" class="full fabric-message">
              <p>整单结案：{{ semiVoucher(actionSource?.data.source_no) || (actionSource ? semiPaperNumber(actionSource) : '') }} · 不改变实物库存、不推定物料去向。</p>
              <p v-for="total in taskCloseInputTotals" :key="total.item + total.state + total.unit"><strong>本次结投入差 {{ total.item }} · {{ total.state }} · {{ total.quantity }} {{ total.unit }}</strong></p>
              <p v-for="output in taskCloseDifferences.filter(row => row.label === '产出差')" :key="output.unit"><strong>本次结产出差 {{ output.quantity }} {{ output.unit }}</strong></p>
              <ul v-if="taskCloseDifferences.length"><li v-for="(difference, index) in taskCloseDifferences" :key="index">{{ difference.source }} · {{ difference.item }} · {{ difference.label }} {{ difference.quantity }} {{ difference.unit }}</li></ul>
              <p v-else>当前投入与产出均无待结差异。</p>
            </div>
            <label v-if="draft.kind === 'TASK_CLOSE'" class="full"><span><input v-model="draft.confirmed" type="checkbox" required aria-label="确认整单差异结案" /> {{ taskCloseDifferences.length ? '已核对并同意上述非零差异结案' : '已核对，确认结案' }}</span></label>
            <label v-if="draft.kind === 'LOCATION_BIND'" class="full"><span><input v-model="draft.confirmed" type="checkbox" required aria-label="已核实实物仓位" /> 已核实实物在所选仓位，本次只补齐仓位身份</span></label>
            <label v-if="draft.kind === 'CORRECTION' && !undoClosure" class="full"><span><input v-model="draft.confirmed" type="checkbox" required aria-label="确认整单冲销" /> 已核对原单，确认整单冲销并保留原记录</span></label>
            <p v-if="draft.kind === 'TRANSFER'" class="full fabric-message">来源仓位减少、目标仓位增加；总库存和原始入库日期保持不变。</p>
            <div v-if="!semi && draft.kind === 'ISSUE' && !data?.documents.find(r => r.id === draft?.original_id)?.data.cutting_request" class="full warehouse-operation-allocations"><h3>放产单用料分配（选填）</h3><p>需要按放产单分配时再添加；填写后合计须等于本次出库数量。</p><div v-for="(allocation, index) in draft.allocations" :key="index"><label>放产单 / 用途编号<input v-model.trim="allocation.production_no" required :aria-label="`分配编号 ${index + 1}`" /></label><label>分配数量<input v-model.trim="allocation.quantity" required inputmode="decimal" :aria-label="`分配数量 ${index + 1}`" /></label><Button type="button" variant="outline" @click="draft.allocations.splice(index, 1)">移除</Button></div><Button type="button" variant="outline" :disabled="draft.allocations.length >= 100" @click="draft.allocations.push({ production_no: '', quantity: '' })">添加放产单分配</Button></div>
          </fieldset>
          </template>
          <div v-if="frozen"><a href="/login" target="_blank" rel="noopener">重新登录</a><Button type="button" variant="outline" :disabled="saving" @click="recover">核对保存结果／停止未执行操作</Button></div>
        </div>
        <footer><div v-if="formError" role="alert" class="fabric-row-error"><p>{{ formError }}</p><div v-for="row in blockingVouchers" :key="row.id"><Button size="sm" variant="link" type="button" class="p-0" @click="openBlockingVoucher(row.id)">查看原凭证 {{ semiVoucher(row.voucher) || '原业务单据' }} · {{ row.date }}</Button></div></div><span v-else>保存后保留原单与经办记录</span><Button type="submit" :disabled="saving || (!frozen && (cuttingReturnBlocked || linkedIssueBatchBlocked || releaseUnavailable || (draft.kind === 'SUPPLIER_RETURN' && !supplierBatch) || (needsLocation && !activeLocations.length)))">{{ saving ? '正在保存…' : frozen ? '用原内容重试' : undoClosure ? '冲销结案并恢复追收' : draft.kind === 'CORRECTION' ? '确认整单冲销' : draft.kind === 'TASK_CLOSE' ? '确认整单结差' : '确认保存' }}</Button></footer>
      </form></FocusScope></div>
      <SemiMasterEditor v-if="masterEdit && draft && canEditMaster" :kind="masterEdit.kind" :records="masterRecords" :partner-type="masterEdit.partnerType" @busy="masterBusy = $event" @close="closeMaster" @saved="savedMaster" />
      <FabricMovementDetail v-if="detail && warehouse === 'fabric'" :record="detail" :raw-return="rawReturn(detail)" :issue-group="issueGroupFor(detail)" :print-error="printError"
        @close="detail = undefined" @close-auto-focus="keepDialogFocus" @print="printFabricIssueNote">
        <template v-if="hasUnissuedRemainder(detail) && permitted('ISSUE')" #actions>
          <Button :disabled="loading" @click="issueFromDetail">办理出库</Button>
        </template>
      </FabricMovementDetail>
      <SemiDocumentDetail v-else-if="detail" :key="detail.id" :detail="detail" :detail-original="detailOriginal" :detail-arrival="detail.data.arrival_id ? documentsById.get(detail.data.arrival_id) : undefined" :detail-release="detailRelease"
        :progress-open="!!progressId" :read-only-desk="readOnlyDesk" :semi-differences="semiDifferences" :destination="readOnlyDesk ? destination(detail) : undefined"
        :can-issue="permitted('ISSUE')" :can-correct="canCorrectSemi(detail)" :actions="rowActions(detail)" :loading="loading || actionContextLoading" :print-error="printError"
        @close="detail = undefined" @close-auto-focus="keepDialogFocus" @original="openOriginal" @print="printSemi(detail)" @issue="issueFromDetail"
        @action="kind => kind === 'CORRECTION' ? beginHandoffFromDetail(kind) : startSemiRowAction(kind, detail!, true)" />
    </Teleport>
  </div>
</template>

<style scoped>
.semi-handoff-lanes {
  display: flex;
  flex-wrap: wrap;
  gap: 0.3rem 0.9rem;
  margin: 0.45rem 1.15rem 0;
  border-bottom: 1px solid var(--border);
}
.semi-handoff-lanes button {
  padding: 0.44rem 0.2rem;
  border-bottom: 2px solid transparent;
  color: var(--muted-foreground);
  font-size: 0.8rem;
}
.semi-handoff-lanes button[aria-pressed="true"] {
  border-color: var(--primary);
  color: var(--primary);
  font-weight: 650;
}
.semi-handoff-lanes button:focus-visible { outline: 2px solid var(--ring); outline-offset: 2px; }
.semi-handoff-cards { display: grid; gap: 0.65rem; margin: 0.4rem 1.15rem 1rem; }
@media (max-width: 640px) { .semi-handoff-lanes, .semi-handoff-cards { margin-inline: 0.65rem; } }

.warehouse-operation-dialog.fabric-touch-dialog > header { flex-wrap: wrap; }
.warehouse-operation-dialog.fabric-touch-dialog > header > div { min-width: 0; overflow-wrap: anywhere; }
.warehouse-operation-dialog.fabric-touch-dialog > header .warehouse-record-actions { display: flex; flex-wrap: wrap; gap: 8px; white-space: normal; }
.warehouse-operation-dialog.fabric-touch-dialog > header .warehouse-record-actions button { margin: 0; }
.warehouse-operation-dialog.fabric-touch-dialog > footer > [role="alert"] { color: var(--destructive); font-size: 13px; }
.warehouse-operation-dialog.semi-operation-dialog > footer > [role="alert"] {
  margin-inline-start: auto;
  min-width: 0;
  color: var(--destructive);
  font-size: 13px;
  font-weight: 600;
  overflow-wrap: anywhere;
}
.warehouse-operation-dialog.semi-operation-dialog > footer > button { flex-shrink: 0; }
.issue-readback{min-width:0;padding:8px 12px;border:1px solid var(--border);border-radius:6px;background:var(--muted);font-size:13px;overflow-wrap:anywhere}
.issue-readback small:first-child{margin-top:0}
.warehouse-quick-help{padding:12px 24px;background:#f8fafc;font-size:13px;color:#475569}.warehouse-quick-help summary{cursor:pointer;color:#0f766e}.warehouse-quick-help p{margin-top:8px}
.operation-stock-card{border:1px solid var(--border);border-radius:9px;padding:16px;background:var(--muted);display:grid;gap:6px;margin-bottom:20px}.operation-stock-card>span{font-size:12px;color:var(--muted-foreground)}.operation-stock-card>div{display:flex;justify-content:space-between;gap:16px;font-size:13px}.operation-stock-card b{color:#b45309}
.warehouse-operation-toolbar{padding:0 24px}.warehouse-records-table{width:100%;border-collapse:collapse;text-align:left}.warehouse-records-table th{padding:12px 20px}.warehouse-records-table td{padding:16px 20px;border-bottom:1px solid var(--border);vertical-align:top;min-width:120px}.warehouse-records-table td strong{font-size:14px;font-weight:600}.warehouse-record-actions{white-space:nowrap}.warehouse-record-actions button+button{margin-left:8px}.warehouse-operations-live>.fabric-message,.warehouse-operations-live>.fabric-error{margin:16px 24px}

.warehouse-operation-summary{display:flex;gap:24px;background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;padding:12px 16px;font-size:13px;margin:12px 0}.warehouse-operation-summary strong{font-size:18px;margin-left:8px;color:#0f766e}.warehouse-operation-toolbar{display:flex;align-items:end;flex-wrap:wrap;gap:12px;margin:16px 0}.grow{flex:1;min-width:200px}.warehouse-operation-toolbar label,.warehouse-operation-fields label{display:flex;flex-direction:column;gap:6px;font-size:13px;color:#334155}input,select,textarea{border:1px solid #cbd5e1;border-radius:6px;background:white;padding:8px 10px;min-width:0;color:#0f172a;font:inherit}input:focus,select:focus,textarea:focus{outline:2px solid #99f6e4;outline-offset:1px}small{display:block;font-size:12px;color:#64748b;margin-top:4px;overflow-wrap:anywhere}.warehouse-quality{background:#fff7ed;color:#9a3412;border-radius:4px;padding:3px 8px;white-space:nowrap}.warehouse-quality.qualified{background:#ecfdf5;color:#047857}.warehouse-operation-overlay{position:fixed;inset:0;background:#0f172a80;z-index:90;display:grid;place-items:center;padding:24px}.warehouse-operation-dialog{display:flex;flex-direction:column;width:min(960px,100%);max-height:92dvh;background:white;border-radius:12px;box-shadow:0 20px 60px #0003;overflow:hidden}.warehouse-operation-dialog header,.warehouse-operation-dialog footer{padding:16px 24px;display:flex;justify-content:space-between;align-items:center;gap:12px;border-bottom:1px solid #e2e8f0}.warehouse-operation-dialog h2{font-size:20px;font-weight:600}.warehouse-operation-dialog header p,.warehouse-operation-dialog footer span{font-size:12px;color:#64748b}.warehouse-operation-dialog footer{border-bottom:0;border-top:1px solid #e2e8f0}.warehouse-operation-form{padding:20px 24px;overflow:auto}.warehouse-operation-fields{display:grid;grid-template-columns:1fr 1fr;gap:16px;border:0}.full{grid-column:1/-1}.warehouse-operation-fields:disabled{opacity:.65}.warehouse-operation-allocations{background:#f8fafc;border-radius:8px;padding:16px}.warehouse-operation-allocations h3{font-weight:600}.warehouse-operation-allocations p{font-size:12px;color:#64748b;margin-bottom:12px}.warehouse-operation-allocations>div{display:flex;align-items:end;gap:12px;margin-bottom:12px}.warehouse-operation-allocations label{flex:1}.warehouse-operation-form>.fabric-message{margin-bottom:16px}@media(max-width:640px){.warehouse-operation-summary{flex-direction:column;gap:8px}.warehouse-operation-overlay{padding:8px}.warehouse-operation-dialog{max-height:96dvh}.warehouse-operation-fields{grid-template-columns:1fr}.warehouse-operation-dialog header,.warehouse-operation-dialog footer,.warehouse-operation-form{padding:16px}.warehouse-operation-allocations>div{flex-wrap:wrap}.warehouse-operation-allocations label{min-width:120px}.warehouse-operation-toolbar label{flex:1}.warehouse-operation-toolbar input{width:100%}}
</style>
<style scoped>
.warehouse-operation-toolbar.fabric-inventory-toolbar { align-items: center; margin: 0; padding: 14px 22px; border-block: 1px solid var(--border); gap: 12px; }
.fabric-inventory-toolbar label { flex-direction: row; align-items: center; gap: 8px; white-space: nowrap; font-size: 12px; }
.fabric-inventory-toolbar input, .fabric-inventory-toolbar select { min-height: 36px; padding: 7px 10px; max-width: 200px; font-size: 12px; background: #f8fafc; }
@media(max-width:760px){.warehouse-operation-toolbar.fabric-inventory-toolbar{padding:12px 16px}.fabric-inventory-toolbar label{flex:1;min-width:210px;justify-content:space-between}.fabric-inventory-toolbar input,.fabric-inventory-toolbar select{flex:1;max-width:none;min-width:0}}
</style>
