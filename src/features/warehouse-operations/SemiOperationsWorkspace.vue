<script setup lang="ts">
import { useTemplateRef } from 'vue'
import { ChevronDown } from '@lucide/vue'
import SemiDecisionDialog from './SemiDecisionDialog.vue'
import SemiRepairFeeLink from './SemiRepairFeeLink.vue'
import { postingWarning, protectedByLock } from './semiPostingWindow'
import SemiStockValue from './SemiStockValue.vue'
import SemiFlowReviewDesk from './SemiFlowReviewDesk.vue'
import SemiReceiptPacks from './SemiReceiptPacks.vue'
import { receiptPaperIssue, stockPaperIssue } from './semiPaper'
import {
  allocationLimit,
  eligibleIssueStock,
  borrowHint,
  packSignChoices,
  processReceiptIssue,
  returnEntryIssue,
  stockEntryIssue,
} from './semiStockEntry'
import { packInspection } from './semiReceiptQuantity'
import SemiReceiptFlow from './SemiReceiptFlow.vue'
import SemiRequestGroup from './SemiRequestGroup.vue'
import { computed, inject, nextTick, onBeforeUnmount, ref, useId, watch } from 'vue'
import { parseDate } from '@internationalized/date'
import type { DateRange } from 'reka-ui'
import DateRangeFilter from '@/components/DateRangeFilter.vue'
import { RouterLink, onBeforeRouteLeave, onBeforeRouteUpdate, useRoute, useRouter } from 'vue-router'
import { isAxiosError } from 'axios'
import { FocusScope } from 'reka-ui'
import SemiDocumentDetail from './SemiDocumentDetail.vue'
import SemiActivityRecords from './SemiActivityRecords.vue'
import SemiHoldNotice from './SemiHoldNotice.vue'
import SemiStockLedger from './SemiStockLedger.vue'
import SemiLocationPicker from './SemiLocationPicker.vue'
import WarehouseBulkIssueDialog from './WarehouseBulkIssueDialog.vue'
import SemiOrderProgress from './SemiOrderProgress.vue'
import { externalInputAllowed, externalInputPlans } from './semiProcessingChoices'
import { shanghaiToday } from './semiInventorySetup'
import SemiOrderTrace from './SemiOrderTrace.vue'
import SemiMasterChoice from './SemiMasterChoice.vue'
import SemiMasterEditor from './SemiMasterEditor.vue'
import { useSemiFormDefaults } from './useSemiFormDefaults'
import {
  existingPaperLine,
  paperLineKinds,
  referencePlaceholder,
  semiChoiceLabels,
  semiLaneFor,
  semiRecordAllowed,
} from './semiWorkspaceHelpers'
import { useSemiWorkspaceDesks } from './useSemiWorkspaceDesks'
import SemiRowActionMenu from './SemiRowActionMenu.vue'
import SemiPackagingHistory from './SemiPackagingHistory.vue'
import SemiProcessingReturns from './SemiProcessingReturns.vue'
import SemiHandoffActions from './SemiHandoffActions.vue'
import SemiMovementRecords from './SemiMovementRecords.vue'
import SemiDocumentRecords from './SemiDocumentRecords.vue'
import SemiStockHoldRecords from './SemiStockHoldRecords.vue'
import SemiTaskFields from './SemiTaskFields.vue'
import SemiRequestFields from './SemiRequestFields.vue'
import SemiOutsideDesk from './SemiOutsideDesk.vue'
import { semiTaskOrders, useSemiTaskOrder, compareSemiTasks } from './semiTaskOrder'
import SemiDefectBatches from './SemiDefectBatches.vue'
import SemiHandoffProgress from './SemiHandoffProgress.vue'
import { Button } from '@/components/ui/button'
import SemiCorrectionCheck from './SemiCorrectionCheck.vue'
import { useSemiCorrection } from './semiCorrection'
import { http, getApiErrorMessage } from '@/lib/http'
import { useAuthStore } from '@/stores/auth'
import {
  warehouseOperationsApi as api,
  type SemiDocumentsPage,
  type WarehouseBatch,
  type WarehouseDocument,
  type WarehouseDocumentInput,
  type WarehouseDomain,
  type WarehouseOperationsWorkspace,
} from '@/api/warehouseOperations'
import { warehouseRequestId } from './requestIdentity'
import {
  receiptCategory,
  receiptNeedsLink,
  documentProgress,
  remaining,
  hasUnissuedRemainder,
  operationLabels,
  operationsView,
  pendingHandoffQuantity,
  hasProcessingFollowup,
  referenceKinds,
  semiActivityGroups,
  semiHandoffActions,
  signedDefectAllowance,
} from './operations'
import { searchTerm } from './warehouseSearch'
import { WAREHOUSE_FACTORY, WAREHOUSE_HOME } from './navigation'
import type { SemiMasterKind, SemiMasterRecord, SemiPartnerType } from '@/api/semiMaster'
import {
  semiBatchProduct,
  semiBatchSource,
  semiMaterialIssue,
  semiDocumentSearch,
  semiDocumentProduct,
  semiDocumentAmount,
  semiDocumentTitle,
  semiMatches,
  semiSearchKey,
  semiVoucher,
} from './semiPresentation'
import { isSemiStockControl, semiMovementKinds, semiOperationLabel, sumQuantities, taskSettlement } from './operations'
import { openSemiVouchers, openSemiVoucher, semiPaperNumber } from './semiVoucherPrint'
import { rememberSemiLog, takeSemiLog, hasSemiLog } from './semiLogReturn'
import { getAuthenticationGeneration } from '@/lib/authenticationGeneration'
const props = defineProps<{
  warehouse: WarehouseDomain
  section: string
  view: string
  title?: string
  description?: string
}>()
const auth = useAuthStore()
const taskOrder = useSemiTaskOrder(() => auth.currentUser?.id)
const route = useRoute()
const router = useRouter()
const data = ref<WarehouseOperationsWorkspace>(),
  loading = ref(false),
  saving = ref(false),
  error = ref(''),
  success = ref('')
const outsideDesk = ref<InstanceType<typeof SemiOutsideDesk>>()
const receiptFlow = ref<InstanceType<typeof SemiReceiptFlow>>(),
  receiptFlowOpen = ref(false)
const documentsById = computed(() => new Map((data.value?.documents ?? []).map((row) => [row.id, row])))
const recordFilterId = 'warehouse-record-filter-' + useId()
const localSearch = ref(''),
  offset = ref(0),
  from = ref(''),
  to = ref('')
const dates = computed<DateRange>({
  get: () => ({
    start: from.value ? parseDate(from.value) : undefined,
    end: to.value ? parseDate(to.value) : undefined,
  }),
  set: (value) => {
    from.value = value.start?.toString() ?? ''
    to.value = value.end?.toString() ?? ''
  },
})
const displayQuantity = (value: string | number | null | undefined) => value
const {
  semiActivity,
  semiMovements,
  semiDifferences,
  semiHolds,
  holdsHistory,
  readOnlyDesk,
  processingDesk,
  packagingDesk,
  reworkDesk,
  desk,
  handoffLanes,
  handoffLane,
  handoffAxis,
  defectLane,
  pendingHandoffs,
  selectHandoffLane,
  destination,
} = useSemiWorkspaceDesks(props, documentsById)
const logIdentity = () => ({
  owner: auth.currentUser?.id,
  authorization: auth.authorizationVersion,
  context: auth.currentUser?.identity?.effective_context_key,
  factory: route.query.factory,
})
function rowDestination(row: WarehouseDocument) {
  const target = destination(row)
  return target && semiActivity.value
    ? {
        ...target,
        query: {
          ...target.query,
          log_return_row: row.id,
        },
      }
    : target
}
const returnLogRoute = computed(() =>
  typeof route.query.log_return_row === 'string' && hasSemiLog(logIdentity())
    ? {
        path: WAREHOUSE_HOME + '/semi-finished-warehouse/activity',
        query: {
          factory: WAREHOUSE_FACTORY,
          view: 'all',
        },
      }
    : undefined,
)
let restoringLog = false
const pagedView = computed(() =>
  semiActivity.value ? ('activity' as const) : semiMovements.value ? ('movements' as const) : undefined,
)
const documentPage = ref<SemiDocumentsPage>()
const actionContextLoading = ref(false)
let pageTimer: ReturnType<typeof setTimeout> | undefined
let pageQueryKey = ''
const semiHeader = inject(semiSearchKey, undefined)
const semiOriginalKinds = computed(() => [
  ...new Set([
    ...referenceKinds('CORRECTION', 'semi'),
    ...(data.value?.documents ?? []).flatMap((row) =>
      row.kind === 'CORRECTION' && row.data.reversed_kind ? [row.data.reversed_kind] : [],
    ),
  ]),
])
const correctionActors = computed(() =>
  [
    ...new Set((data.value?.documents ?? []).filter((row) => row.kind === 'CORRECTION').map((row) => row.actor_name)),
  ].sort((a, b) => a.localeCompare(b, 'zh-CN')),
)
const recordActor = ref('')
const headerSearch = computed(() => semiHeader)
const useHeaderSearch = computed(() => !!headerSearch.value)
const search = computed({
  get: () => headerSearch.value?.value ?? localSearch.value,
  set: (value) => {
    if (headerSearch.value) headerSearch.value.value = value
    else localSearch.value = value
  },
})
const receiptKind = ref('')
const reviewLane = computed(() =>
  route.query.record || route.query.record_seq || route.query.review_lane === 'reversals'
    ? 'reversals'
    : route.query.review_lane === 'attributions'
      ? 'attributions'
      : 'operations',
)
const showReviews = computed(() => semiDifferences.value && reviewLane.value !== 'reversals')
function chooseReview(lane: string) {
  if (draft.value || detail.value) return
  void router.replace({
    path: route.path,
    query: {
      ...route.query,
      review_lane: lane,
      review_status: undefined,
      review: undefined,
      record: undefined,
      record_kind: undefined,
      record_day: undefined,
      record_seq: undefined,
    },
  })
}
const requestStatus = ref('')
const focusLog = ref(false)
function requestMatches(row: WarehouseDocument) {
  if (!requestStatus.value) return true
  if (row.reversed) return requestStatus.value === 'REVERSED'
  if (row.closed) return requestStatus.value === 'CLOSED'
  return requestStatus.value === (hasUnissuedRemainder(row) ? 'PENDING' : 'COMPLETE')
}
const receiptPending = ref(false)
watch(
  () => route.query.receipt_pending,
  (v) => {
    receiptPending.value = v === '1'
  },
  {
    immediate: true,
  },
)
const processingOrigin = ref(''),
  processingStatus = ref(''),
  printIds = ref<string[]>([])
const localRecordKind = ref(''),
  recordState = ref(''),
  recordSort = ref('DATE_DESC')
import { downloadSemiWorkbook } from './semiTableExport'
const recordKind = computed({
  get: () => {
    if (semiMovements.value) {
      const kind = route.query.kind
      return typeof kind === 'string' && (semiMovementKinds as readonly string[]).includes(kind) ? kind : ''
    }
    return localRecordKind.value
  },
  set: (kind: string) => {
    if (semiMovements.value)
      void router.replace({
        path: route.path,
        query: {
          ...route.query,
          view: 'movements',
          kind: kind || undefined,
          record: undefined,
        },
      })
    else localRecordKind.value = kind
  },
})
async function resetRecordFilters() {
  requestStatus.value = ''
  receiptKind.value = ''
  receiptPending.value = false
  if (route.query.receipt_pending)
    void router.replace({
      path: route.path,
      query: {
        ...route.query,
        receipt_pending: undefined,
      },
    })
  processingOrigin.value = ''
  processingStatus.value = ''
  pendingHandoffs.value = false
  search.value = ''
  focusLog.value = false
  from.value = ''
  to.value = ''
  recordKind.value = ''
  recordState.value = ''
  recordSort.value = 'DATE_DESC'
  recordActor.value = ''
  return
}
const auditFiltersOpen = ref(false)
const auditFilterSummary = computed(() =>
  [recordActor.value, recordState.value === 'ACTIVE' ? '未冲销' : recordState.value === 'REVERSED' ? '已冲销' : '']
    .filter(Boolean)
    .join(' · '),
)
watch(pagedView, () => {
  auditFiltersOpen.value = false
})
const recordFiltersActive = computed(
  () =>
    !!(
      focusLog.value ||
      requestStatus.value ||
      search.value ||
      from.value ||
      to.value ||
      recordKind.value ||
      recordState.value ||
      recordActor.value ||
      recordSort.value !== 'DATE_DESC' ||
      !!receiptKind.value ||
      receiptPending.value ||
      !!processingOrigin.value ||
      !!processingStatus.value ||
      (processingDesk.value && pendingHandoffs.value)
    ),
)
function matchesRecordState(row: WarehouseDocument) {
  if (!recordState.value) return true
  if (props.view === 'pending-issues') {
    if (row.reversed) return recordState.value === 'REVERSED'
    return (
      recordState.value !== 'REVERSED' &&
      Number(remaining(row.data.quantity, row.issued_quantity)) > 0 === (recordState.value === 'PENDING')
    )
  }
  return Boolean(row.reversed) === (recordState.value === 'REVERSED')
}
const draft = ref<WarehouseDocumentInput>(),
  detail = ref<WarehouseDocument>(),
  frozen = ref<WarehouseDocumentInput>()
// An unknown closure outcome may be resolved only by the original operator
// in the original route and against the exact original document and day.
const frozenCloseContext = ref('')
const closeRetryContext = (input: WarehouseDocumentInput) =>
  JSON.stringify([
    auth.currentUser?.id,
    route.fullPath,
    input.factory_id,
    input.original_id,
    input.business_date,
    input.request_id,
  ])
const closeRetryAllowed = (input: WarehouseDocumentInput) =>
  (!['TASK_CLOSE', 'REQUEST_CLOSE', 'CORRECTION'].includes(input.kind) && !frozenReviewKind.value) ||
  (!!auth.currentUser?.id &&
    !auth.isConfirmingSession &&
    permitted(input.kind) &&
    frozenCloseContext.value === closeRetryContext(input))
const progressId = ref('')
const orderScope = ref('')
const progressList = ref<HTMLElement>()
let progressTrigger: HTMLElement | undefined
const printError = ref('')
watch(detail, () => {
  printError.value = ''
})
watch(
  () => [
    route.query.record_seq,
    route.query.record_kind,
    route.query.record_day,
    loading.value,
    auth.currentUser?.id,
    auth.authorizationVersion,
    data.value?.permissions.read,
    documentPage.value?.permissions.read,
  ],
  async ([seq, kind, day, busy], _, onCleanup) => {
    if (
      !(data.value?.permissions.read || documentPage.value?.permissions.read) ||
      busy ||
      draft.value ||
      typeof seq !== 'string' ||
      !/^\d+$/.test(seq) ||
      typeof kind !== 'string' ||
      typeof day !== 'string'
    )
      return
    let active = true
    onCleanup(() => {
      active = false
    })
    const path = route.path
    try {
      const linked = await api.semiDocumentReference(Number(seq), kind, day)
      if (!active || route.path !== path) return
      const query = {
        ...route.query,
        record_seq: undefined,
        record_kind: undefined,
        record_day: undefined,
        record: linked.id,
        ...(kind === 'SEMI_RELEASE'
          ? {
              release: linked.id,
            }
          : {}),
      }
      await router.replace({
        path,
        query,
      })
    } catch (e) {
      if (active) error.value = getApiErrorMessage(e)
    }
  },
  {
    flush: 'post',
    immediate: true,
  },
)
let openedRecord = ''
watch(
  () => [route.query.record, props.warehouse, props.section, props.view, data.value, loading.value],
  () => {
    const id = typeof route.query.record === 'string' ? route.query.record : ''
    if (!id) {
      openedRecord = ''
      return
    }
    if (draft.value || id === openedRecord || loading.value) return
    const row = documentsById.value.get(id)
    if (!row) return
    {
      if (semiActivity.value || (orderProgressMode.value && !row.reversed && route.query.release === id)) return
      if (
        !semiRecordAllowed(
          props.section,
          props.view,
          row,
          documentsById.value,
          semiMovements.value ? semiMovementKinds : config.value.kinds,
        )
      )
        return
    }
    if (row) {
      detail.value = row
      openedRecord = id
    }
  },
  {
    flush: 'post',
  },
)
watch(
  [semiMovements, () => route.query.record, loading, documentPage],
  async ([active, id, busy, page], _, onCleanup) => {
    if (
      !active ||
      typeof id !== 'string' ||
      !id ||
      busy ||
      !page ||
      draft.value ||
      id === openedRecord ||
      documentsById.value.has(id)
    )
      return
    const previousDetail = detail.value
    let current = true
    onCleanup(() => {
      current = false
    })
    try {
      const workspace = await api.workspace('semi')
      if (!current || draft.value || detail.value !== previousDetail) return
      const linked = workspace.documents.find(
        (row) =>
          row.id === id && semiRecordAllowed('inventory', 'movements', row, documentsById.value, semiMovementKinds),
      )
      if (linked) {
        data.value = workspace
        detail.value = linked
        openedRecord = id
      } else error.value = '所选收发记录无法查看。'
    } catch (e) {
      if (current) error.value = getApiErrorMessage(e)
    }
  },
  {
    flush: 'post',
  },
)
const correctionTarget = ref<WarehouseDocument>()
function deliveryLine(row?: WarehouseDocument) {
  if (!row?.data.receipt_group_id || !['RECEIPT', 'REWORK_RETURN'].includes(row.kind)) return ''
  const line = semiVoucher(row.data.source_line)
  return line ? '第 ' + line + ' 行' : '本行'
}
const lineToReverse = computed(() => deliveryLine(correctionTarget.value))
const correctionLabel = computed(() => (lineToReverse.value ? '确认冲销' + lineToReverse.value : '确认整单冲销'))
const blockingVouchers = ref<
  {
    id: string
    kind: string
    voucher: string
    date: string
  }[]
>([])
const {
  result: correctionCheck,
  blocked: checkBlocked,
  retry: retryCorrection,
} = useSemiCorrection(() => (!frozen.value && correctionTarget.value ? draft.value : undefined))
const correctionIncomplete = computed(() => {
  const form = draft.value
  return (
    form?.kind === 'CORRECTION' &&
    (!form.confirmed ||
      !form.reason.trim() ||
      !correctionTarget.value ||
      form.original_id !== correctionTarget.value.id)
  )
})
async function openBlockingVoucher(id: string) {
  const original = draft.value
  if (!original || frozen.value || saving.value || actionContextLoading.value) return
  const ticket = sequence
  const current = () => ticket === sequence && original === draft.value && !frozen.value && !saving.value
  actionContextLoading.value = true
  try {
    // A later issue, transfer or count may be on another page. Only open
    // the exact ID from the check and keep the current draft on failure.
    const context = documentsById.value.has(id) ? data.value : await api.workspace('semi')
    if (!current()) return
    const row = context?.documents.find((doc) => doc.id === id)
    if (!context?.permissions.read || !row) {
      formError.value = '无法读取这张关联凭证，请重新核对原单。'
      return
    }
    if (!(await canLeave()) || !current()) return
    data.value = context
    draft.value = undefined
    correctionTarget.value = undefined
    blockingVouchers.value = []
    detail.value = row
  } catch (e) {
    if (current()) formError.value = getApiErrorMessage(e)
  } finally {
    actionContextLoading.value = false
  }
}
watch(draft, () => {
  blockingVouchers.value = []
})
const fixedOriginal = ref(false)
const fixedTask = ref(false)
let previousDefectRelease: WarehouseDocument['data'] | undefined
const taskReleaseDefaults = ref({
  source: '',
  processor: '',
})
const returnOriginal = computed(() =>
  draft.value?.kind === 'RETURN' ? data.value?.documents.find((row) => row.id === draft.value?.original_id) : undefined,
)
const returnDue = computed(() => {
  const row = returnOriginal.value
  if (!row) return '0'
  return row.kind === 'PACK_SEND' || row.kind === 'PROCESS_SEND'
    ? (pendingHandoffQuantity(row) ?? '0')
    : remaining(row.data.quantity, row.returned_quantity)
})
const previousFormError = ref(''),
  semiRereadRequired = ref(false),
  semiRereading = ref(false),
  semiRereadNote = ref('')
const formError = ref(''),
  initial = ref(''),
  fixedBatch = ref(false)
const semiPackingState = computed(() =>
  draft.value &&
  ['RECEIPT', 'PROCESS_RETURN', 'PROCESS_LATE_RETURN', 'RETURN', 'DEFECT_RETURN', 'REWORK_RETURN'].includes(
    draft.value.kind,
  )
    ? packInspection(draft.value.receipt_packs || [], draft.value.quantity, !!draft.value.confirmed_pack_difference)
    : undefined,
)
const fixedIssueRequest = ref(false)
const bulkRows = ref<WarehouseBatch[]>()
const activeLocations = computed(() => (data.value?.locations ?? []).filter((row) => row.status === 'ACTIVE'))
const formElement = ref<HTMLElement>()
let formTrigger: HTMLElement | undefined
let formTriggerKey: string | undefined
const masterEdit = ref<{
  kind: SemiMasterKind
  target?: 'counterparty' | 'source_department' | 'processor_name' | 'requesting_department'
  partnerType?: SemiPartnerType
}>()
const masterBusy = ref(false)
let masterTrigger: HTMLElement | undefined
const masterRecords = computed(() => data.value?.master_records ?? [])
const canEditMaster = computed(() => data.value?.permissions.manage_master === true)
const activeMaster = (kind: SemiMasterKind, types: SemiPartnerType[] = []) =>
  masterRecords.value.filter(
    (row) =>
      row.kind === kind &&
      row.status === 'ACTIVE' &&
      (!types.length || (row.partner_type && types.includes(row.partner_type))),
  )
const submittedReview = ref<{ id: string; receipt: string }>()
watch(
  [
    () => auth.currentUser?.id,
    () => auth.authorizationVersion,
    () => auth.currentUser?.identity?.effective_context_key,
  ],
  () => {
    submittedReview.value = undefined
    success.value = ''
  },
  { flush: 'sync' },
)
const lastRepairId = ref('')
const lastRepair = computed(() =>
  lastRepairId.value ? data.value?.documents.find((r) => r.id === lastRepairId.value && !r.reversed) : undefined,
)
const repairNeedsFee = computed(
  () => draft.value?.kind === 'REWORK_RETURN' && actionSource.value?.data.repair_party_type === 'EXTERNAL_PROCESSOR',
)
function setRepairer(record: SemiMasterRecord) {
  if (draft.value?.kind === 'REWORK_SEND') draft.value.semi_processor_id = record.id
}
watch(
  () => draft.value?.counterparty,
  (name) => {
    const d = draft.value
    if (
      d?.kind === 'REWORK_SEND' &&
      d.semi_processor_id &&
      !masterRecords.value.some((p) => p.id === d.semi_processor_id && p.name === name)
    )
      d.semi_processor_id = undefined
  },
  {
    flush: 'sync',
  },
)
const processorTypes: SemiPartnerType[] = ['EXTERNAL_PROCESSOR', 'INTERNAL_WORKSHOP']
watch(success, (value) => {
  if (!value) lastRepairId.value = ''
  if (submittedReview.value?.receipt !== value) submittedReview.value = undefined
})
const taskPartnerType = computed<SemiPartnerType>(() =>
  draft.value?.kind === 'PACK_SEND'
    ? 'PACKAGING'
    : draft.value?.kind === 'TASK' && draft.value?.task_origin === 'EXTERNAL'
      ? 'EXTERNAL_PROCESSOR'
      : 'INTERNAL_WORKSHOP',
)
const counterparties = computed(() =>
  activeMaster(
    'PARTNER',
    draft.value?.kind === 'PACK_SEND'
      ? ['PACKAGING']
      : draft.value?.kind === 'TASK' || draft.value?.kind === 'PROCESS_SEND'
        ? processorTypes
        : [],
  ),
)
function openMaster(input: NonNullable<typeof masterEdit.value>) {
  if (!canEditMaster.value) return
  masterTrigger = document.activeElement instanceof HTMLElement ? document.activeElement : undefined
  masterEdit.value = input
}
function closeMaster() {
  masterEdit.value = undefined
  void nextTick(() => masterTrigger?.focus())
}
watch(canEditMaster, (granted) => {
  if (!granted && masterEdit.value) closeMaster()
})
const {
  reset: resetSemiDefaults,
  refreshPaperLine,
  fillProduct,
  markPaperLineEdited,
} = useSemiFormDefaults(
  draft,
  () => true,
  () => data.value?.documents ?? [],
  () => activeMaster('UNIT'),
  () => saving.value || !!frozen.value,
)
function savedMaster(record: SemiMasterRecord) {
  if (data.value) data.value.master_records = [...masterRecords.value.filter((row) => row.id !== record.id), record]
  const form = draft.value
  if (form) {
    if (record.kind === 'PRODUCT') fillProduct(record)
    else if (record.kind === 'PROCESS_STATE') form.process_state = record.name
    else if (record.kind === 'UNIT') form.unit = record.name
    else {
      form[masterEdit.value?.target ?? 'counterparty'] = record.name
      if (form.kind === 'REWORK_SEND') setRepairer(record)
      if (
        form.kind === 'TASK' &&
        record.partner_type === (form.task_origin === 'EXTERNAL' ? 'EXTERNAL_PROCESSOR' : 'INTERNAL_WORKSHOP')
      )
        form.semi_processor_id = record.id
    }
  }
  masterBusy.value = false
  closeMaster()
}
function restoreFormFocus(event: Event) {
  event.preventDefault()
  void nextTick(() => {
    const savedButton =
      formTriggerKey &&
      [...document.querySelectorAll<HTMLElement>('[data-semi-focus]')].find(
        (element) => element.dataset.semiFocus === formTriggerKey,
      )
    const target =
      formTrigger?.isConnected && !formTrigger.matches(':disabled') ? formTrigger : savedButton || progressTrigger
    if (!target?.isConnected || target.matches(':disabled')) return
    target.focus({ preventScroll: true })
    const rect = target.getBoundingClientRect()
    if (rect.top < 106 || rect.bottom > window.innerHeight - 15)
      target.scrollIntoView?.({ block: 'center', inline: 'nearest' })
  })
}
watch(
  () => !!draft.value,
  async (open) => {
    if (!open) return
    await nextTick()
    focusEntry()
  },
)
function focusEntry() {
  const form = formElement.value
  if (!form || !draft.value) return
  // The first missing entry may be a picker or a quantity. Avoid jumping past the
  // source on a short screen, and do not focus a confirmation button on opening.
  const input = [
    ...form.querySelectorAll<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>(
      'input:required:not([type=checkbox]):not([readonly]),select:required,textarea:required',
    ),
  ].find((field) => !field.value && !field.matches(':disabled') && !field.closest('[hidden],details:not([open])'))
  const box = input?.getBoundingClientRect()
  const region = form.querySelector('.warehouse-operation-form')?.getBoundingClientRect()
  if (input && (!box || !region || (box.top >= region.top && box.bottom <= region.bottom))) {
    input.focus({ preventScroll: true })
  } else {
    form.querySelector<HTMLElement>('header button')?.focus({ preventScroll: true })
  }
}
let sequence = 0
const config = computed(() => operationsView(props.warehouse, props.section, props.view)!)
const stockMode = computed(() => config.value.stock)
const focusedStock = computed(() =>
  props.view === 'stock' && typeof route.query.stock_batch === 'string' ? route.query.stock_batch : '',
)
function clearStockFocus() {
  void router.replace({ path: route.path, query: { ...route.query, stock_batch: undefined } })
}
const orderProgressMode = computed(() => !!config.value.progress)
const receiptProgressFilter = computed(() =>
  route.query.receipt_progress === 'all' ||
  route.query.receipt_progress === 'extra' ||
  route.query.receipt_progress === 'changed'
    ? route.query.receipt_progress
    : 'pending',
)
function setReceiptProgress(filter: 'pending' | 'all' | 'extra' | 'changed') {
  void router.replace({
    path: route.path,
    query: {
      ...route.query,
      receipt_progress: filter === 'pending' ? undefined : filter,
    },
  })
}
const semiActors = computed(() => documentPage.value?.actors ?? [])
const releases = computed(() =>
  (data.value?.documents ?? []).filter((row) => row.kind === 'SEMI_RELEASE' && !row.reversed),
)
const progress = computed(() => data.value?.order_progress?.find((row) => row.release_id === progressId.value))
const progressRelease = computed(() => releases.value.find((row) => row.id === progressId.value))
const linkedProgressId = computed(() =>
  orderProgressMode.value && typeof route.query.release === 'string' ? route.query.release : '',
)
const linkedProgress = computed(() =>
  data.value?.order_progress?.find((row) => row.release_id === linkedProgressId.value),
)
let openedProgress = ''
watch(
  [linkedProgressId, linkedProgress, loading],
  ([id, linked, busy]) => {
    if (!id) {
      openedProgress = ''
      return
    }
    if (!busy && linked && !draft.value && id !== openedProgress) {
      progressTrigger = undefined
      progressId.value = id
      openedProgress = id
    }
  },
  {
    flush: 'post',
  },
)
const progressDocuments = computed(() => {
  if (!progress.value) return []
  const ids = new Set(progress.value.document_ids)
  return (data.value?.documents ?? [])
    .filter((row) => ids.has(row.id) && row.kind !== 'SEMI_RELEASE')
    .sort((a, b) => b.business_date.localeCompare(a.business_date) || b.sequence - a.sequence)
})
function processingTask(row: WarehouseDocument) {
  if (row.kind === 'TASK') return row
  const original = documentsById.value.get(row.data.original_id)
  const taskId = row.data.task_id || (original?.kind === 'TASK' ? original.id : original?.data.task_id)
  return taskId ? documentsById.value.get(taskId) : undefined
}
const stillDefectiveBySend = computed(() => {
  const returns = new Map<string, string[]>()
  if (!reworkDesk.value) return new Map<string, string>()
  for (const row of documentsById.value.values()) {
    const sendId =
      row.kind === 'REWORK_RETURN'
        ? row.data.original_id
        : row.data.receipt_class === 'REWORK_LINKED'
          ? row.rework_send_id
          : ''
    if (!sendId || row.reversed || row.data.batch_bucket !== 'DEFECT_PENDING') continue
    const values = returns.get(sendId) ?? []
    values.push(row.data.quantity)
    returns.set(sendId, values)
  }
  return new Map(Array.from(returns, ([id, values]) => [id, sumQuantities(values)]))
})
const linkedRelease = computed(() => releases.value.find((row) => row.id === draft.value?.release_id))
const releaseUnavailable = computed(() => !!draft.value?.release_id && !linkedRelease.value)
const linkedReceipt = computed(() => draft.value?.kind === 'RECEIPT' && !!draft.value.release_id)
const detailOriginal = computed(() =>
  data.value?.documents.find((row) => row.id === (detail.value?.data.original_id || detail.value?.data.task_id)),
)
const detailRelease = computed(() =>
  detail.value?.kind === 'SEMI_RELEASE'
    ? detail.value
    : data.value?.documents.find((row) => row.id === detail.value?.data.release_id && row.kind === 'SEMI_RELEASE'),
)
const datesMatch = (value: string) => (!from.value || value >= from.value) && (!to.value || value <= to.value)
const term = computed(() => searchTerm(search.value))
const ordinaryStock = computed(() => (data.value?.stock ?? []).filter((row) => row.batch_bucket !== 'DEFECT_PENDING'))
const heldStock = computed(() => ordinaryStock.value.filter((row) => ['HOLD', 'REJECTED'].includes(row.quality_status)))
const defectBatches = computed(() =>
  (data.value?.stock ?? []).filter((row) => row.batch_bucket === 'DEFECT_PENDING' && Number(row.quantity) > 0),
)
const defectStock = computed(() =>
  defectBatches.value.filter(
    (row) =>
      (!route.query.batch || route.query.batch === row.id) &&
      semiMatches(
        [
          semiBatchProduct(row),
          row.item_code,
          row.lot,
          row.production_no,
          row.process_state,
          semiVoucher(row.source_no),
          row.location_label,
        ].join(' '),
        search.value,
      ),
  ),
)
const repairSends = computed(() => (data.value?.documents ?? []).filter((row) => row.kind === 'REWORK_SEND'))
const pendingRepairs = computed(() => repairSends.value.filter((row) => pendingHandoffQuantity(row)).length)
const outputSettledFollowups = computed(
  () =>
    new Set(
      (data.value?.documents ?? [])
        .filter((row) => row.kind === 'PROCESS_SEND' && row.output_only_closed && hasProcessingFollowup(row))
        .map((row) => row.data.task_id),
    ),
)
function processingRecordStatus(row: WarehouseDocument) {
  if (row.reversed) return 'REVERSED'
  const t = processingTask(row)
  return t?.closed && !outputSettledFollowups.value.has(t.id) ? 'CLOSED' : 'OPEN'
}
function matchesRecord(row: WarehouseDocument) {
  if (!term.value) return true
  if (processingDesk.value) {
    const task = processingTask(row)
    const original = documentsById.value.get(row.data.original_id)
    const releaseId = row.data.release_id || task?.data.release_id || original?.data.release_id
    const release = releaseId ? documentsById.value.get(releaseId) : undefined
    const searchable = [row, task, original, release]
      .filter((item) => !!item)
      .map(semiDocumentSearch)
      .join(' ')
    return term.value
      .split(/\s+/)
      .every(
        (value) => searchable.includes(value) || row.batch_snapshot?.production_no?.toLocaleLowerCase().includes(value),
      )
  }
  return semiMatches(semiDocumentSearch(row), term.value)
}
const recordBar = computed(
  () =>
    (props.section === 'receipts' && props.view === 'history') ||
    props.view === 'pending-issues' ||
    packagingDesk.value,
)
const packagingHistory = computed(() => packagingDesk.value && handoffLane.value?.id === 'history')
const settlementLane = computed(() => processingDesk.value && handoffLane.value?.id === 'settlements')
const processingTaskLane = computed(() => processingDesk.value && handoffLane.value?.id === 'tasks')
const focusedOutsideId = computed(() =>
  processingTaskLane.value && typeof route.query.task_focus === 'string' ? route.query.task_focus : '',
)
const pendingTaskScope = computed(() => processingTaskLane.value && route.query.task_pending === '1')
const taskFollowups = computed(
  () =>
    new Set(
      (data.value?.documents ?? [])
        .filter(
          (r) =>
            hasProcessingFollowup(r) ||
            (r.kind === 'PROCESS_ARRIVAL' &&
              !r.reversed &&
              Number(remaining(r.data.quantity, r.received_quantity)) > 0),
        )
        .map((r) => r.data.task_id),
    ),
)
function eligibleInternalSend(row: WarehouseDocument) {
  return (
    row.kind === 'PROCESS_SEND' &&
    !row.reversed &&
    !row.closed &&
    !row.handoff_closed &&
    row.task_origin !== 'EXTERNAL' &&
    processingTask(row)?.data.task_origin !== 'EXTERNAL' &&
    !row.output_only_closed &&
    hasProcessingFollowup(row) &&
    (!!pendingHandoffQuantity(row) || Number(row.consumed_quantity) > 0)
  )
}
const internalReturnEligible = computed(() => (data.value?.documents ?? []).some(eligibleInternalSend))
function returnToOutsideTasks() {
  void router.replace({
    path: route.path,
    query: {
      ...route.query,
      processing_lane: 'tasks',
      task_focus: undefined,
      task_pending: undefined,
      fee_task: undefined,
      record: undefined,
      followup: undefined,
    },
  })
}
function clearFocusedTasks() {
  void router.replace({
    path: route.path,
    query: {
      ...route.query,
      task_focus: undefined,
      task_pending: undefined,
    },
  })
}
const records = computed(() => {
  if (focusedOutsideId.value) {
    const row = documentsById.value.get(focusedOutsideId.value)
    return row?.kind === 'TASK' ? [row] : []
  }
  if (pagedView.value) return loading.value ? [] : (documentPage.value?.rows ?? [])
  const rows = data.value?.documents ?? []
  return rows
    .filter(
      (row) =>
        (!packagingHistory.value || !recordKind.value || row.kind === recordKind.value) &&
        (!pendingTaskScope.value || (row.kind === 'TASK' && taskFollowups.value.has(row.id))) &&
        (!pendingHandoffs.value ||
          (row.kind === 'PROCESS_SEND' ? hasProcessingFollowup(row) : !!pendingHandoffQuantity(row))) &&
        (!desk.value || semiLaneFor(desk.value, row, documentsById.value) === handoffLane.value?.id) &&
        (props.view !== 'pending-issues' || requestMatches(row)) &&
        (props.view !== 'history' || !receiptKind.value || receiptCategory(row) === receiptKind.value) &&
        (props.view !== 'history' || !receiptPending.value || receiptNeedsLink(row)) &&
        (!processingDesk.value ||
          !processingOrigin.value ||
          (processingTask(row)?.data.task_origin || 'HISTORICAL') === processingOrigin.value) &&
        (!processingDesk.value || !processingStatus.value || processingRecordStatus(row) === processingStatus.value) &&
        (!config.value.kinds.length || config.value.kinds.includes(row.kind)) &&
        matchesRecord(row) &&
        datesMatch(row.business_date) &&
        (!semiActivity.value ||
          ((!recordKind.value || row.kind === recordKind.value) &&
            matchesRecordState(row) &&
            (!recordActor.value || row.actor_name === recordActor.value))) &&
        (!semiDifferences.value ||
          ((!recordKind.value || row.data.reversed_kind === recordKind.value) &&
            (!recordActor.value || row.actor_name === recordActor.value))),
    )
    .sort((a, b) =>
      processingTaskLane.value
        ? compareSemiTasks(taskOrder.value, a, b)
        : b.business_date.localeCompare(a.business_date) || b.sequence - a.sequence,
    )
})
const count = computed(() => (pagedView.value ? (documentPage.value?.total ?? 0) : records.value.length))
const visibleRecords = computed(() =>
  pagedView.value ? records.value : records.value.slice(offset.value, offset.value + 50),
)
const documentTableRecords = computed(() => (processingTaskLane.value ? [] : visibleRecords.value))
watch(
  [focusedOutsideId, pendingTaskScope],
  () => {
    offset.value = 0
    void nextTick(() =>
      document.getElementById('semi-focused-task-anchor')?.scrollIntoView({
        block: 'nearest',
      }),
    )
  },
  {
    flush: 'post',
  },
)
const dispatchSelections = computed(() =>
  printIds.value.flatMap((id) => {
    const row = documentsById.value.get(id)
    return row?.kind === 'PROCESS_SEND' && !row.reversed ? [row] : []
  }),
)
const hiddenPrintCount = computed(
  () => dispatchSelections.value.filter((row) => !visibleRecords.value.some((v) => v.id === row.id)).length,
)
watch(
  () => [data.value, processingDesk.value],
  () => {
    printIds.value = processingDesk.value ? dispatchSelections.value.map((row) => row.id) : []
  },
)
function printSelectedDispatches() {
  printError.value = openSemiVouchers(
    dispatchSelections.value.map((row) => ({
      row,
      refs: {
        task: processingTask(row),
        release: documentsById.value.get(row.data.release_id || ''),
      },
    })),
  )
}
function originalSendText(id?: string) {
  const original = documentsById.value.get(id || '')
  if (!original) return '原发待核'
  return [semiVoucher(original.data.source_no) || '原凭证未登记', original.data.source_line || '原行未登记'].join(' / ')
}
function exportProcessingMovements() {
  if (!processingDesk.value || (!focusedOutsideId.value && processingStatus.value === 'REVERSED')) return
  const all = (data.value?.documents ?? []).filter(
    (row) =>
      !row.reversed &&
      ['PROCESS_SEND', 'PROCESS_RETURN', 'PROCESS_LATE_RETURN', 'PROCESS_ARRIVAL', 'RETURN'].includes(row.kind) &&
      (row.kind !== 'RETURN' || documentsById.value.get(row.data.original_id)?.kind === 'PROCESS_SEND') &&
      (focusedOutsideId.value
        ? processingTask(row)?.id === focusedOutsideId.value
        : (!pendingTaskScope.value || taskFollowups.value.has(processingTask(row)?.id ?? '')) &&
          matchesRecord(row) &&
          datesMatch(row.business_date) &&
          (!processingOrigin.value ||
            (processingTask(row)?.data.task_origin || 'HISTORICAL') === processingOrigin.value) &&
          (!processingStatus.value || processingRecordStatus(row) === processingStatus.value)),
  )
  const lines = all.flatMap((row) => {
    const task = processingTask(row)
    const prefix = [
      semiOperationLabel(row.kind),
      row.business_date,
      semiVoucher(task?.data.source_no),
      semiVoucher(row.data.source_no),
      row.data.source_line,
      row.data.item_code,
      row.data.item_name,
      row.data.unit,
    ]
    const common = [
      ...prefix,
      {
        number: row.data.quantity,
      },
      row.kind === 'PROCESS_ARRIVAL'
        ? '到厂待点，不入库'
        : row.kind === 'PROCESS_LATE_RETURN'
          ? '结案后补回入库'
          : row.kind === 'PROCESS_RETURN'
            ? '产出入库'
            : row.kind === 'PROCESS_SEND'
              ? '投入发出'
              : '投入退回',
      row.data.processing_allocations?.length
        ? ''
        : {
            number: row.data.consumed_quantity || '0',
          },
      row.data.consumed_unit || documentsById.value.get(row.data.original_id)?.data.unit || '',
      row.data.counterparty,
      row.kind === 'PROCESS_RETURN' || row.kind === 'RETURN' ? originalSendText(row.data.original_id) : '',
      row.kind === 'PROCESS_RETURN' || row.kind === 'RETURN'
        ? documentsById.value.get(row.data.original_id)?.sequence?.toString() || ''
        : '',
      row.kind === 'PROCESS_RETURN' || row.kind === 'RETURN' ? row.data.original_id : '',
    ]
    const allocation = (row.data.processing_allocations || []).map((line) => [
      '原发分摊核销',
      row.business_date,
      semiVoucher(task?.data.source_no),
      semiVoucher(row.data.source_no),
      row.data.source_line,
      line.item_code || '',
      '',
      line.unit || '',
      {
        number: '0',
      },
      '只记原发核销，不重复计产出',
      {
        number: line.consumed_quantity,
      },
      line.unit || '',
      row.data.counterparty,
      originalSendText(line.send_id),
      documentsById.value.get(line.send_id)?.sequence?.toString() || '',
      line.send_id,
    ])
    return [common, ...allocation]
  })
  downloadSemiWorkbook(
    [
      '业务',
      '业务日',
      '原任务',
      '来源单',
      '行号',
      '产品编码',
      '品名',
      '原单位',
      '本次数量',
      '实物口径',
      '投入核销量',
      '投入单位',
      '加工方',
      '分摊原发凭证',
      '原发登记序（追溯）',
      '原发标识（追溯）',
    ],
    lines,
    '加工收发量',
    '半成品-加工收发量',
  )
}
watch(handoffLane, () => {
  if (handoffLane.value?.id !== 'tasks') processingStatus.value = ''
  if (packagingDesk.value) localRecordKind.value = ''
})
const firstTaskDispatch = computed(() => {
  const first = new Map<string, string>()
  for (const row of visibleRecords.value) {
    if (row.kind === 'PROCESS_SEND' && row.data.task_id && !first.has(row.data.task_id))
      first.set(row.data.task_id, row.id)
  }
  return first
})
const standaloneDefect = computed(() => draft.value?.kind === 'DEFECT_RETURN' && !draft.value.original_id)
const zeroProcessingSupplement = computed(
  () =>
    draft.value?.kind === 'PROCESS_RETURN' &&
    draft.value.consumed_quantity !== '' &&
    Number(draft.value.consumed_quantity) === 0,
)
const lightClose = computed(() =>
  ['REQUEST_CLOSE', 'TASK_CLOSE', 'PACK_CLOSE', 'REWORK_CLOSE'].includes(draft.value?.kind ?? ''),
)
const stockControlForm = computed(() => isSemiStockControl(draft.value?.kind))
const undoClosure = computed(() =>
  ['REQUEST_CLOSE', 'TASK_CLOSE', 'PACK_CLOSE', 'REWORK_CLOSE'].includes(correctionTarget.value?.kind ?? ''),
)
const actionSource = computed(() => data.value?.documents.find((row) => row.id === draft.value?.original_id))
const fixedTargetId = ref('')
const openingHold = ref<{ batch: string; notice?: string; quantity: string }>()
const requestBalance = (row: WarehouseDocument) => remaining(row.data.quantity, row.issued_quantity)
const closureFor = (row: WarehouseDocument) =>
  row.kind === 'REQUEST' && row.closed
    ? data.value?.documents.find((r) => r.kind === 'REQUEST_CLOSE' && r.data.original_id === row.id && !r.reversed)
    : undefined
function showClosure(row: WarehouseDocument) {
  const closure = closureFor(row)
  if (closure) detail.value = closure
}
const packReturnTitle = computed(() =>
  actionSource.value?.kind === 'PACK_SEND'
    ? draft.value?.kind === 'DEFECT_RETURN'
      ? '实收签后不良退回'
      : draft.value?.kind === 'RETURN'
        ? '实收未签退料'
        : ''
    : '',
)
const packNotices = computed(() =>
  actionSource.value?.kind === 'PACK_SEND'
    ? (data.value?.documents || []).filter(
        (r) =>
          r.kind === 'PACK_RETURN_NOTICE' &&
          !r.reversed &&
          r.data.original_id === actionSource.value?.id &&
          r.data.pack_return_class === (draft.value?.kind === 'DEFECT_RETURN' ? 'DEFECT' : 'UNSIGNED') &&
          Number(r.data.quantity) > Number(r.actual_returned || 0),
      )
    : [],
)
const packSigns = computed(() =>
  actionSource.value?.kind === 'PACK_SEND' ? packSignChoices(actionSource.value.id, data.value?.documents || []) : [],
)
const taskCloseDifferences = computed(() => {
  if (draft.value?.kind !== 'TASK_CLOSE' || !actionSource.value) return []
  const task = actionSource.value
  const rows = (data.value?.documents ?? []).filter(
    (row) => row.kind === 'PROCESS_SEND' && !row.reversed && row.data.task_id === task.id,
  )
  // Keep each dispatch and its unit distinct: no cross-unit sum or guessed fate.
  return [
    ...rows
      .filter((row) => Number(row.input_pending_quantity) > 0)
      .map((row) => ({
        label: '投入差',
        quantity: row.input_pending_quantity!,
        unit: row.data.unit,
        item: row.data.item_code,
        state: row.data.process_state,
        source: [semiVoucher(row.data.source_no) || row.business_date, row.data.source_line]
          .filter(Boolean)
          .join(' / '),
      })),
    ...(Number(task.pending_output_quantity) > 0
      ? [
          {
            label: '产出差',
            quantity: task.pending_output_quantity!,
            unit: task.data.unit,
            source: '整单',
            item: task.data.item_code,
            state: task.data.process_state,
          },
        ]
      : []),
  ]
})
const taskCloseSends = computed(() => taskCloseDifferences.value.filter((row) => row.label === '投入差'))
const mustChooseCloseScope = computed(
  () => !!taskCloseSends.value.length && taskCloseDifferences.value.some((r) => r.label === '产出差'),
)
const closeConfirmation = computed(() =>
  draft.value?.processing_close_scope === 'OUTPUT_ONLY' ? '确认只结产出差，投入仍按原发追收' : '确认整单投入与产出结差',
)
function chooseCloseScope(value: string) {
  if (!draft.value || frozen.value || saving.value) return
  draft.value.processing_close_scope = value === 'OUTPUT_ONLY' || value === 'ALL' ? value : undefined
  draft.value.confirmed = false
}
const linkReleaseChoices = computed(() => {
  if (draft.value?.kind !== 'RELEASE_LINK' || !actionSource.value) return releases.value
  const source = actionSource.value
  return releases.value.filter(
    (row) =>
      row.business_date <= source.business_date &&
      !protectedByLock(data.value?.posting_window, source) &&
      !protectedByLock(data.value?.posting_window, row) &&
      row.data.item_code === source.data.item_code &&
      row.data.item_name === source.data.item_name &&
      (!source.data.part || source.data.part === row.data.part) &&
      row.data.unit === source.data.unit &&
      (!['RECEIPT', 'OPENING'].includes(source.kind) || row.data.process_state === source.data.process_state) &&
      (source.kind !== 'OPENING' ||
        (row.data.production_no === source.data.production_no &&
          row.data.part === source.data.part &&
          (!source.data.label_code || row.data.label_code === source.data.label_code))),
  )
})
const taskCloseInputTotals = computed(() => {
  const groups = new Map<
    string,
    {
      item: string
      state: string
      unit: string
      quantities: string[]
    }
  >()
  for (const difference of taskCloseSends.value) {
    const key = JSON.stringify([difference.item, difference.state, difference.unit])
    const group = groups.get(key) ?? {
      item: difference.item,
      state: difference.state,
      unit: difference.unit,
      quantities: [],
    }
    group.quantities.push(difference.quantity)
    groups.set(key, group)
  }
  return Array.from(groups.values(), (group) => ({
    ...group,
    quantity: sumQuantities(group.quantities),
  }))
})
const needsBatch = computed(
  () =>
    !!draft.value &&
    ['ISSUE', 'TRANSFER', 'PROCESS_SEND', 'PACK_SEND', 'LOCATION_BIND', 'REWORK_SEND'].includes(draft.value.kind),
)
const needsItem = computed(
  () => standaloneDefect.value || (!!draft.value && ['RECEIPT', 'SEMI_RELEASE'].includes(draft.value.kind)),
)
const needsLocation = computed(
  () =>
    !!draft.value &&
    [
      'RECEIPT',
      'RETURN',
      'TRANSFER',
      'PROCESS_RETURN',
      'PROCESS_LATE_RETURN',
      'LOCATION_BIND',
      'DEFECT_RETURN',
      'REWORK_RETURN',
      'DEFECT_TO_NORMAL',
    ].includes(draft.value.kind),
)
const selectedBatch = computed(() => data.value?.stock.find((row) => row.id === draft.value?.batch_id))
const destinationLocations = computed(() =>
  draft.value?.kind === 'TRANSFER'
    ? activeLocations.value.filter((item) => item.id !== selectedBatch.value?.location_id)
    : activeLocations.value,
)
const borrowMode = ref(false),
  supplementMode = ref(false)
const frozenReviewKind = ref('')
const issuing = computed(() => draft.value?.kind === 'ISSUE')
function canCloseRequest(row: WarehouseDocument) {
  return (
    !data.value?.pending_request_closures?.[row.id] &&
    !row.data.cutting_request &&
    !row.data.opening_carry &&
    hasUnissuedRemainder(row)
  )
}
const originalOptions = computed(() =>
  (data.value?.documents ?? []).filter(
    (row) =>
      !row.reversed &&
      (!row.closed || draft.value?.kind === 'PROCESS_LATE_RETURN') &&
      (draft.value?.kind !== 'REQUEST_CLOSE' || canCloseRequest(row)) &&
      (!orderScope.value || row.data.release_id === orderScope.value || row.id === orderScope.value) &&
      referenceKinds(draft.value?.kind ?? 'RECEIPT', props.warehouse).includes(row.kind) &&
      (draft.value?.kind !== 'PROCESS_RETURN' || eligibleInternalSend(row)) &&
      (!issuing.value ||
        (hasUnissuedRemainder(row) &&
          (!(fixedBatch.value || !fixedIssueRequest.value) ||
            !selectedBatch.value ||
            eligibleIssueStock(selectedBatch.value, row, borrowMode.value)))),
  ),
)
const linkedIssue = computed(() => issuing.value && !!draft.value?.original_id)
const linkedIssueRequest = computed(() =>
  linkedIssue.value ? originalOptions.value.find((row) => row.id === draft.value?.original_id) : undefined,
)
const tasks = computed(() => {
  const scope = orderScope.value || selectedBatch.value?.release_id
  return (data.value?.documents ?? []).filter(
    (row) =>
      row.kind === 'TASK' &&
      !row.reversed &&
      !row.closed &&
      ((!orderScope.value && !selectedBatch.value) || (row.data.release_id || '') === (scope || '')),
  )
})
const selectedTask = computed(() => tasks.value.find((row) => row.id === draft.value?.task_id))
const externalTask = computed(() =>
  draft.value?.kind === 'PROCESS_SEND' && selectedTask.value?.data.task_origin === 'EXTERNAL'
    ? selectedTask.value
    : undefined,
)
const externalPlans = computed(() =>
  externalTask.value
    ? externalInputPlans(externalTask.value, data.value?.documents ?? [], draft.value?.business_date || '')
    : [],
)
const ordinaryPlanExhausted = computed(
  () =>
    !!externalTask.value &&
    !supplementMode.value &&
    externalPlans.value.length > 0 &&
    externalPlans.value.every((p) => Number(p.remaining) <= 0),
)
const selectableBatches = computed(() =>
  (data.value?.stock ?? []).filter(
    (row) =>
      Number(row.quantity) > 0 &&
      (draft.value?.kind === 'LOCATION_BIND' ? !row.location_verified : row.location_verified) &&
      (!orderScope.value || borrowMode.value || row.release_id === orderScope.value) &&
      (!selectedTask.value || (row.release_id || '') === (selectedTask.value.data.release_id || '')) &&
      (!externalTask.value ||
        externalInputAllowed(
          row,
          externalTask.value,
          externalPlans.value,
          supplementMode.value,
          draft.value?.business_date || '',
        )) &&
      (row.batch_bucket !== 'DEFECT_PENDING' || ['TRANSFER', 'REWORK_SEND'].includes(draft.value?.kind ?? '')) &&
      (draft.value?.kind !== 'REWORK_SEND' || Number(row.rework_available_quantity) > 0) &&
      (['TRANSFER', 'LOCATION_BIND', 'REWORK_SEND'].includes(draft.value?.kind ?? '') ||
        !['HOLD', 'REJECTED'].includes(row.quality_status)) &&
      (!issuing.value || Number(row.available_quantity) > 0) &&
      (!linkedIssue.value ||
        (linkedIssueRequest.value && eligibleIssueStock(row, linkedIssueRequest.value, borrowMode.value))),
  ),
)
const processingSource = computed(() =>
  selectedTask.value?.data.release_id
    ? releases.value.find((r) => r.id === selectedTask.value?.data.release_id)
    : undefined,
)
const processingOpeningCandidates = computed(() => {
  const release = processingSource.value
  if (!release) return []
  return (data.value?.documents || []).filter(
    (r) =>
      r.kind === 'OPENING' &&
      !r.reversed &&
      !r.read_only &&
      !r.data.release_id &&
      !!r.data.production_no &&
      !!r.data.part &&
      r.business_date >= release.business_date &&
      r.data.item_code === release.data.item_code &&
      r.data.unit === release.data.unit &&
      r.data.process_state === release.data.process_state &&
      r.data.production_no === release.data.production_no &&
      r.data.part === release.data.part &&
      (!r.data.label_code || r.data.label_code === release.data.label_code) &&
      (data.value?.stock || []).some((b) => b.source_document === r.id && Number(b.quantity) > 0),
  )
})
const processingRelatedStock = computed(() =>
  (data.value?.stock || []).filter(
    (b) => (b.release_id || '') === (selectedTask.value?.data.release_id || '') && Number(b.quantity) > 0,
  ),
)
const borrowWindow = computed(() =>
  borrowMode.value && linkedIssueRequest.value
    ? data.value?.semi_borrow_windows?.[linkedIssueRequest.value.id]
    : undefined,
)
const linkedIssueBatchBlocked = computed(
  () => linkedIssue.value && !selectableBatches.value.some((row) => row.id === draft.value?.batch_id),
)
const soleIssueBatch = computed(() =>
  fixedIssueRequest.value && selectableBatches.value.length === 1 ? selectableBatches.value[0] : undefined,
)
function issueChoiceLabels<
  T extends {
    id: string
  },
>(rows: T[], label: (row: T) => string, source: (row: T) => string) {
  return semiChoiceLabels(rows, label, source)
}
const issueRequestLabels = computed(() =>
  issueChoiceLabels(
    originalOptions.value,
    (row) => {
      const item = row.data
      const reference = item.production_no ? `放产单 ${item.production_no}` : semiVoucher(item.source_no)
      return [
        semiDocumentProduct(row),
        item.item_code,
        item.process_state,
        [semiVoucher(item.source_no), item.source_line && '行 ' + item.source_line, item.counterparty]
          .filter(Boolean)
          .join(' / '),
        reference,
        '待发 ' + remaining(item.quantity, row.issued_quantity) + ' ' + item.unit,
      ]
        .filter(Boolean)
        .join(' · ')
    },
    (row) => [semiPaperNumber(row), semiVoucher(row.data.source_no), row.data.source_line].filter(Boolean).join(' / '),
  ),
)
const issueBatchLabels = computed(() =>
  issueChoiceLabels(
    selectableBatches.value,
    (row) =>
      [
        !linkedIssue.value && row.item_name,
        row.semi_origin?.part,
        row.item_code,
        row.process_state,
        row.production_no ? '生产单 ' + row.production_no : '生产单归属未明',
        row.location_label || row.location,
        row.lot && `批号 ${row.lot}`,
        `可发 ${displayQuantity(row.available_quantity)} ${row.unit}`,
        semiBatchSource(row) ||
          (documentsById.value.get(row.id) ? semiPaperNumber(documentsById.value.get(row.id)!) : row.received_on),
        !row.semi_origin?.line && documentsById.value.get(row.source_document)?.data.source_line
          ? '凭证行 ' + documentsById.value.get(row.source_document)?.data.source_line
          : '',
      ]
        .filter(Boolean)
        .join(' · '),
    (row) => {
      const source = documentsById.value.get(row.id) ?? documentsById.value.get(row.source_document)
      return [semiVoucher(row.source_no), source ? semiPaperNumber(source) : row.received_on]
        .filter(Boolean)
        .join(' · ')
    },
  ),
)
const noticeReplaced = computed(
  () =>
    draft.value?.kind === 'STOCK_RELEASE' &&
    (!openingHold.value ||
      openingHold.value.batch !== selectedBatch.value?.id ||
      openingHold.value.notice !== selectedBatch.value?.stock_hold_id),
)
const heldAmountChanged = computed(
  () =>
    draft.value?.kind === 'STOCK_RELEASE' &&
    !noticeReplaced.value &&
    selectedBatch.value?.quality_status === 'HOLD' &&
    Number(selectedBatch.value.quantity) > 0 &&
    openingHold.value?.quantity !== selectedBatch.value.quantity,
)
const entryIssue = computed(() => {
  const d = draft.value
  if (!d || frozen.value) return ''
  const paperConflict = stockPaperIssue(data.value?.documents || [], d, data.value?.master_records)
  if (paperConflict) return paperConflict
  if (d.kind === 'RELEASE_LINK' && d.release_id && !linkReleaseChoices.value.some((r) => r.id === d.release_id))
    return '原单已锁账或规格不符，请重新核对放产明细'
  if (standaloneDefect.value && linkedRelease.value) {
    const plan = linkedRelease.value.data
    if (
      d.item_code !== plan.item_code ||
      d.item_name !== plan.item_name ||
      d.unit !== plan.unit ||
      (d.part && d.part !== plan.part)
    )
      return '产品、名称规格、部位或单位与放产明细不符，请核对原单'
  }
  if (noticeReplaced.value) return '暂停通知已更换或已解除，请关闭后从当前批次重新办理。'
  if (heldAmountChanged.value && !d.confirmed) return '请核对最新受限数量'
  if (
    ['RECEIPT', 'SEMI_RELEASE', 'TASK', 'REQUEST'].includes(d.kind) ||
    (d.kind === 'DEFECT_RETURN' && !d.original_id)
  ) {
    const existing = existingPaperLine(d, data.value?.documents || [])
    if (existing)
      return '原凭证 ' + existing.data.source_no + ' 第 ' + existing.data.source_line + ' 行已登记，请核对原单和行号'
    const issued = d.kind === 'RECEIPT' && d.release_id ? documentsById.value.get(d.release_id)?.data.unit : undefined
    const issue = semiMaterialIssue(masterRecords.value, d, issued)
    if (issue) return issue
    if (d.kind === 'TASK' && d.planned_inputs) {
      for (const [index, line] of d.planned_inputs.entries()) {
        const problem = semiMaterialIssue(masterRecords.value, line)
        if (problem) return '投入原料第 ' + (index + 1) + ' 行，' + problem
      }
    }
  }
  if (d.kind === 'TASK_CLOSE') {
    if (mustChooseCloseScope.value && !d.processing_close_scope) return '请选择结差范围'
    if (d.processing_close_scope === 'OUTPUT_ONLY' && taskCloseSends.value.length) {
      if (!d.due_date && !data.value?.permissions.correct) return '请填写预计余料归还日'
      if (d.due_date && d.due_date < d.business_date) return '预计归还日不能早于结差日期'
    }
    if (!d.reason?.trim()) return '请填写结案原因'
    if (!d.confirmed) return '请核对结差范围及差额'
  }
  if (actionSource.value && ['REWORK_RETURN', 'PROCESS_RETURN', 'PROCESS_LATE_RETURN'].includes(d.kind)) {
    const anchor = d.kind === 'REWORK_RETURN' ? actionSource.value : processingTask(actionSource.value)
    const duplicate = receiptPaperIssue(data.value?.documents || [], {
      records: data.value?.master_records,
      kind: d.kind,
      party: anchor?.data.counterparty,
      paper: d.source_no,
      line: d.source_line,
      processorId: anchor?.data.task_origin === 'EXTERNAL' ? anchor.data.semi_processor_id : undefined,
      taskId: anchor?.id,
    })
    if (duplicate) return duplicate
    if (d.kind === 'PROCESS_LATE_RETURN' && !d.reason.trim() && d.source_no && d.quantity && d.location_id) {
      return processReceiptIssue(d, actionSource.value, documentsById.value) || '请填写补回原因及依据'
    }
  }
  return (
    processReceiptIssue(d, actionSource.value, documentsById.value) ||
    stockEntryIssue(
      d,
      selectedBatch.value,
      linkedIssueRequest.value,
      externalTask.value ? externalPlans.value : undefined,
      supplementMode.value,
      borrowWindow.value,
    ) ||
    returnEntryIssue(d, actionSource.value, packNotices.value, packSigns.value, data.value?.documents)
  )
})
const issueReadback = computed(() =>
  issuing.value && (fixedBatch.value || soleIssueBatch.value) ? selectedBatch.value : undefined,
)
const entryUnit = computed(() => {
  const d = draft.value
  if (!d) return ''
  if (d.kind === 'PROCESS_RETURN')
    return (actionSource.value && processingTask(actionSource.value)?.data.unit) || d.unit
  return selectedBatch.value?.unit || actionSource.value?.data.unit || d.unit
})
// Any actual business edit invalidates the old validation result, not the server's rule.
watch(
  () => JSON.stringify(draft.value),
  (value, old) => {
    if (!draft.value || !old || !value || frozen.value || saving.value || semiRereadRequired.value || !formError.value)
      return
    previousFormError.value = formError.value
    formError.value = ''
    blockingVouchers.value = []
  },
  {
    flush: 'sync',
  },
)
const dirty = computed(() => !!draft.value && JSON.stringify(draft.value) !== initial.value)
function permitted(kind: WarehouseDocumentInput['kind']) {
  if (
    ['REQUEST_CLOSE', 'TASK_CLOSE', 'REWORK_CLOSE', 'CORRECTION', 'PROCESS_REALLOCATE', 'DEFECT_SCRAP'].includes(
      kind,
    ) &&
    data.value?.permissions.operate
  )
    return true
  return (
    kind !== 'QUALITY' &&
    !['PACK_RECEIVE', 'PACK_CLOSE', 'PACK_RETURN_NOTICE'].includes(kind) &&
    !!data.value?.permissions[
      ['CORRECTION', 'LOCATION_BIND', 'REQUEST_CLOSE', 'TASK_CLOSE'].includes(kind) || isSemiStockControl(kind)
        ? 'correct'
        : 'operate'
    ]
  )
}
function pageFilters() {
  return {
    ...(semiActivity.value && focusLog.value
      ? {
          focus: true,
        }
      : {}),
    kind: recordKind.value,
    actor: recordActor.value,
    state: recordState.value,
    date_from: from.value,
    date_to: to.value,
    search: search.value.trim(),
    page: Math.floor(offset.value / 50) + 1,
  }
}
function reloadProcessing(note = '') {
  success.value = note
  void load()
}
async function load(clear = false) {
  clearTimeout(pageTimer)
  const ticket = ++sequence
  loading.value = true
  error.value = ''
  if (clear) {
    data.value = undefined
    documentPage.value = undefined
    pageQueryKey = ''
  }
  try {
    if (pagedView.value) {
      const query = {
        view: pagedView.value,
        ...pageFilters(),
      }
      pageQueryKey = JSON.stringify(query)
      const result = await api.semiDocuments(query)
      if (ticket !== sequence) return
      const last = Math.max(0, Math.ceil(result.total / 50) - 1) * 50
      if (offset.value > last) {
        offset.value = last
        await load()
        return
      }
      documentPage.value = result
      data.value = {
        revision: result.revision,
        permissions: result.permissions,
        posting_window: result.posting_window,
        stock: [],
        documents: [...result.rows, ...result.related],
      }
      return
    }
    const result = await api.workspace(
      props.warehouse,
      false,
      orderProgressMode.value ||
        props.view === 'history' ||
        (semiDifferences.value && reviewLane.value === 'attributions'),
    )
    if (ticket === sequence) data.value = result
  } catch (e) {
    if (ticket === sequence) {
      if (!pagedView.value) data.value = undefined
      else
        documentPage.value = documentPage.value
          ? {
              ...documentPage.value,
              rows: [],
            }
          : undefined
      error.value = getApiErrorMessage(e)
    }
  } finally {
    if (ticket === sequence) loading.value = false
  }
}
function changePage(delta: number) {
  offset.value += delta * 50
  if (pagedView.value) void load()
}
function begin(kind: WarehouseDocumentInput['kind'], batchId = '') {
  if (!permitted(kind) || !data.value) return
  if (kind === 'RECEIPT' && receiptFlow.value) {
    receiptFlow.value.openDelivery()
    return
  }
  {
    formTrigger = document.activeElement instanceof HTMLElement ? document.activeElement : undefined
    formTriggerKey = formTrigger?.dataset.semiFocus
  }
  const businessDate = new Intl.DateTimeFormat('sv-SE', {
    timeZone: 'Asia/Shanghai',
  }).format(new Date())
  correctionTarget.value = undefined
  fixedTargetId.value = ''
  borrowMode.value = false
  supplementMode.value = false
  frozenReviewKind.value = ''
  orderScope.value = ''
  fixedOriginal.value = false
  fixedTask.value = false
  previousDefectRelease = undefined
  taskReleaseDefaults.value = {
    source: '',
    processor: '',
  }
  fixedIssueRequest.value = false
  fixedBatch.value = !!batchId
  const hold = kind === 'STOCK_RELEASE' ? data.value.stock.find((item) => item.id === batchId) : undefined
  openingHold.value = hold ? { batch: hold.id, notice: hold.stock_hold_id, quantity: hold.quantity } : undefined
  resetSemiDefaults()
  draft.value = {
    factory_id: 'huakang-c',
    request_id: warehouseRequestId(),
    expected_revision: data.value.revision,
    kind,
    business_date: businessDate,
    ...(kind === 'TASK'
      ? {
          task_origin: 'INTERNAL' as const,
        }
      : {}),
    source_system: 'MANUAL',
    source_no: '',
    source_line: paperLineKinds.includes(kind) || kind === 'PROCESS_LATE_RETURN' ? '1' : '',
    source_version: '',
    item_code: '',
    item_name: '',
    unit: '',
    process_state: '',
    material_category: 'FABRIC',
    location: '',
    location_id: '',
    confirmed: false,
    lot: '',
    roll_no: '',
    quantity: '',
    consumed_quantity: '',
    counterparty: '',
    production_no: '',
    purpose: '',
    due_date: null,
    batch_id: batchId,
    original_id: '',
    task_id: '',
    quality_status: 'PENDING_INSPECTION',
    responsible_person: '',
    reason: '',
    allocations: [],
  }
  initial.value = JSON.stringify(draft.value)
  formError.value = ''
  previousFormError.value = ''
  semiRereadRequired.value = false
  semiRereadNote.value = ''
  frozen.value = undefined
}
function openProgress(id: string, event: MouseEvent) {
  progressTrigger = event.currentTarget instanceof HTMLElement ? event.currentTarget : undefined
  progressId.value = id
}
function closeProgress() {
  progressId.value = ''
}
function restoreProgressFocus(event: Event) {
  event.preventDefault()
  if (!progressId.value && !draft.value && !detail.value) {
    void nextTick(() =>
      (progressTrigger?.isConnected
        ? progressTrigger
        : progressList.value?.querySelector<HTMLElement>('[aria-pressed="true"]')
      )?.focus(),
    )
  }
}
let logDetailAnchor:
  | {
      id: string
      y: number
      owner: string | undefined
    }
  | undefined
function openAttributionFromDetail() {
  const source = detail.value
  if (!source || !receiptFlow.value || !permitted('RECEIPT') || readOnlyDesk.value || source.reversed) return
  if (source.kind === 'PROCESS_RETURN') {
    if (!processingDesk.value || !source.data.arrival_id || protectedByLock(data.value?.posting_window, source)) return
    detail.value = undefined
    receiptFlow.value.openOutside(source)
    return
  }
  detail.value = undefined
  receiptFlow.value.openAttribution(source)
}
function showRecordDetail(row: WarehouseDocument) {
  if (semiActivity.value)
    logDetailAnchor = {
      id: row.id,
      y: window.scrollY,
      owner: auth.currentUser?.id,
    }
  detail.value = row
}
async function instantPointFromDetail() {
  const task = detail.value
  if (!task || !outsideDesk.value?.canInstant(task)) return
  detail.value = undefined
  await nextTick()
  outsideDesk.value?.beginInstant(task)
}
function keepDialogFocus(event: Event) {
  if (draft.value || progressId.value || detail.value) {
    event.preventDefault()
    return
  }
  const anchor = logDetailAnchor
  logDetailAnchor = undefined
  if (!semiActivity.value || !anchor || anchor.owner !== auth.currentUser?.id) return
  event.preventDefault()
  void nextTick(() => {
    if (!semiActivity.value || anchor.owner !== auth.currentUser?.id) return
    const target = [...document.querySelectorAll<HTMLElement>('[data-semi-focus]')].find(
      (el) => el.dataset.semiFocus === 'detail:' + anchor.id,
    )
    target?.focus({
      preventScroll: true,
    })
    window.scrollTo({
      top: anchor.y,
      behavior: 'instant',
    })
  })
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
  fixedTargetId.value = original.id
  if (kind === 'REQUEST_CLOSE') {
    fixedOriginal.value = true
    draft.value.quantity = requestBalance(original)
    draft.value.confirmed = false
  } else if (kind === 'CORRECTION') {
    correctionTarget.value = original
    draft.value.confirmed = false
    draft.value.source_no = original.data.source_no || ''
  } else if (kind !== 'PROCESS_SEND') {
    fixedIssueRequest.value = kind === 'ISSUE'
    fixedOriginal.value = kind !== 'ISSUE'
    selectOriginal()
    if (soleIssueBatch.value) draft.value.batch_id = soleIssueBatch.value.id
  }
  if (kind === 'PROCESS_REALLOCATE') {
    draft.value.processing_allocations = (original.data.processing_allocations || []).map((a) => ({
      send_id: a.send_id,
      consumed_quantity: a.consumed_quantity,
      output_quantity: a.output_quantity,
    }))
    draft.value.quantity = original.data.quantity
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
  } finally {
    actionContextLoading.value = false
  }
}
async function refreshDraftContext() {
  const form = draft.value
  if (!pagedView.value || !form) {
    await load()
    return !!data.value
  }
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
async function rereadSemiOriginal() {
  if (!draft.value || frozen.value || saving.value || semiRereading.value) return
  const original = draft.value,
    identity = auth.currentUser?.id,
    authorization = auth.authorizationVersion
  semiRereading.value = true
  try {
    const latest = await api.workspace('semi', false, true)
    if (original !== draft.value || identity !== auth.currentUser?.id || authorization !== auth.authorizationVersion)
      return
    data.value = latest
    if (!permitted(original.kind)) {
      semiRereadNote.value = '当前已无办理权限，请返回核对。'
      return
    }
    if (original.original_id && !latest.documents.some((r) => r.id === original.original_id && !r.reversed)) {
      semiRereadNote.value = '原凭证已变化，不能继续本次办理。'
      return
    }
    if (['CORRECTION', 'REQUEST_CLOSE'].includes(original.kind)) {
      const source = latest.documents.find((r) => r.id === fixedTargetId.value)
      if (
        !source ||
        original.original_id !== source.id ||
        !(original.kind === 'CORRECTION' ? canCorrectSemi(source) : canCloseRequest(source))
      ) {
        semiRereadNote.value = '原凭证已无法办理，请返回原单核对。'
        return
      }
      if (original.kind === 'CORRECTION') correctionTarget.value = source
      else original.quantity = requestBalance(source)
    }
    original.expected_revision = latest.revision
    original.request_id = warehouseRequestId()
    original.confirmed = false
    original.confirmed_pack_difference = false
    previousFormError.value = ''
    formError.value = ''
    blockingVouchers.value = []
    semiRereadNote.value =
      noticeReplaced.value || heldAmountChanged.value ? '' : '已重读原单，保留填写。请核对后重新提交。'
    semiRereadRequired.value = false
  } catch (e) {
    semiRereadNote.value = getApiErrorMessage(e) + '；重新读取未成功，仍不能提交。'
  } finally {
    semiRereading.value = false
  }
}
async function startSemiAction(kind: WarehouseDocumentInput['kind']) {
  const trigger = document.activeElement instanceof HTMLElement ? document.activeElement : undefined
  if (await prepareSemiAction(kind)) {
    begin(kind)
    formTrigger = trigger
  }
}
async function receivePackNotice(notice: WarehouseDocument) {
  const original = documentsById.value.get(notice.data.original_id)
  if (!original || original.kind !== 'PACK_SEND' || notice.kind !== 'PACK_RETURN_NOTICE') return
  const kind = notice.data.pack_return_class === 'DEFECT' ? 'DEFECT_RETURN' : 'RETURN'
  await startSemiRowAction(kind, original)
  const entry = draft.value
  if (!entry || entry.kind !== kind || entry.original_id !== original.id) return
  if (!packNotices.value.some((n) => n.id === notice.id)) {
    error.value = '退料预告已变化，请核对原包装交接单。'
    close()
    return
  }
  entry.pack_return_notice_id = notice.id
}
async function startSemiRowAction(
  kind: WarehouseDocumentInput['kind'],
  row: WarehouseDocument,
  fromDetail = false,
  supplement = false,
) {
  if (kind === 'RELEASE_LINK' && row.kind === 'RECEIPT' && receiptFlow.value) {
    detail.value = undefined
    receiptFlow.value.openAttribution(row)
    return
  }
  const trigger = document.activeElement instanceof HTMLElement ? document.activeElement : undefined
  if (!(await prepareSemiAction(kind))) return
  const latest = documentsById.value.get(row.id)
  if (!latest || !rowActions(latest).some((action) => action.kind === kind)) {
    error.value = '原单状态已变化，请刷新记录后再核对。'
    return
  }
  if (fromDetail) {
    detail.value = latest
    beginHandoffFromDetail(kind)
  } else if (beginFromOriginal(kind, latest)) {
    if (supplement && kind === 'PROCESS_SEND' && latest.data.task_origin === 'EXTERNAL') supplementMode.value = true
    formTrigger = trigger
    const task = trigger?.closest<HTMLElement>('[data-semi-task]')?.dataset.semiTask
    formTriggerKey = trigger?.dataset.semiFocus ?? (task ? 'detail:' + task : undefined)
  }
}
async function openOriginal(row: WarehouseDocument) {
  if (!pagedView.value || !row.data.original_id || documentsById.value.has(row.data.original_id)) {
    detail.value = row
    return
  }
  const previous = detail.value,
    ticket = sequence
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
  if (pagedView.value && (!(await prepareSemiAction('ISSUE')) || detail.value !== opened)) return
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
    const defaults = {
      source: semiVoucher(source?.source_no),
      processor: source?.processor_name ?? '',
    }
    if (!draft.value.source_no || draft.value.source_no === previous.source) {
      draft.value.source_no = defaults.source
    }
    if (
      draft.value.task_origin === 'INTERNAL' &&
      (!draft.value.counterparty || draft.value.counterparty === previous.processor)
    ) {
      if (draft.value.counterparty !== defaults.processor) draft.value.semi_processor_id = ''
      draft.value.counterparty = defaults.processor
    }
    taskReleaseDefaults.value = defaults
    return
  }
  if (standaloneDefect.value) {
    const d = draft.value
    const old = previousDefectRelease
    if (!d.item_code || (old && d.item_code === old.item_code && d.item_name === old.item_name)) {
      d.item_code = source?.item_code ?? ''
      d.item_name = source?.item_name ?? ''
      if (!d.unit || d.unit === old?.unit) d.unit = source?.unit ?? ''
      if (!d.part || d.part === old?.part) d.part = source?.part ?? ''
    }
    previousDefectRelease = source
    return
  }
  if (draft.value.kind !== 'RECEIPT') return
  draft.value.production_no = source?.production_no ?? ''
  draft.value.item_code = source?.item_code ?? ''
  draft.value.item_name = source?.item_name ?? ''
  draft.value.unit = source?.unit ?? ''
  draft.value.process_state = source?.process_state ?? ''
}
function selectProcessingTask() {
  const current = draft.value
  supplementMode.value = false
  if (!fixedBatch.value && current?.batch_id && !selectableBatches.value.some((b) => b.id === current.batch_id)) {
    current.batch_id = ''
    current.quantity = ''
  }
}
function selectProcessingBatch() {
  if (draft.value?.kind === 'PROCESS_SEND' && !fixedTask.value && !selectedTask.value) draft.value.task_id = ''
}
function issueRequest(row: WarehouseDocument) {
  beginFromOriginal('ISSUE', row)
}
const draftLock = computed(() =>
  draft.value && !frozen.value
    ? postingWarning(data.value?.posting_window, draft.value.business_date, draft.value.kind, correctionTarget.value)
    : '',
)
function canCorrectSemi(row: WarehouseDocument) {
  return (
    !protectedByLock(data.value?.posting_window, row) &&
    !row.data.opening_carry &&
    !(
      row.kind === 'PROCESS_LATE_RETURN' &&
      row.data.late_review_status &&
      row.data.late_review_status !== 'NOT_REQUIRED'
    ) &&
    !['PACK_RECEIVE', 'PACK_CLOSE', 'PACK_RETURN_NOTICE'].includes(row.kind) &&
    !readOnlyDesk.value &&
    (!!data.value?.permissions.correct ||
      (!!data.value?.permissions.operate &&
        [
          'TASK',
          'PROCESS_SEND',
          'PROCESS_RETURN',
          'PROCESS_LATE_RETURN',
          'PROCESS_ARRIVAL',
          'TASK_CLOSE',
          'REWORK_SEND',
          'REWORK_RETURN',
          'REWORK_CLOSE',
        ].includes(row.kind))) &&
    !row.read_only &&
    !row.reversed &&
    !row.attribution_split &&
    !row.linked_rework_receipts?.length &&
    !row.data.rework_link_id &&
    (!row.data.release_link_id || documentsById.value.get(row.data.release_link_id)?.kind === 'RELEASE_LINK') &&
    referenceKinds('CORRECTION', 'semi').includes(row.kind)
  )
}
function rowActions(row: WarehouseDocument) {
  if (readOnlyDesk.value) return []
  if (row.kind === 'REQUEST' && canCloseRequest(row) && permitted('REQUEST_CLOSE'))
    return [
      {
        kind: 'REQUEST_CLOSE' as const,
        label: data.value?.permissions.correct ? '关闭余量' : '申请关闭余量',
      },
    ]
  return semiHandoffActions(row)
    .filter(
      (action) =>
        permitted(action.kind) &&
        (action.kind !== 'PROCESS_RETURN' || eligibleInternalSend(row)) &&
        !(
          action.kind === 'RELEASE_LINK' &&
          (row.kind === 'RECEIPT' || protectedByLock(data.value?.posting_window, row))
        ),
    )
    .map((action) => {
      if (row.kind === 'TASK' && row.data.task_origin === 'EXTERNAL' && action.kind === 'PROCESS_SEND') {
        const plans = externalInputPlans(row, data.value?.documents ?? [], shanghaiToday())
        return {
          ...action,
          label: plans.length && plans.every((p) => Number(p.remaining) <= 0) ? '损坏补料／发料核对' : action.label,
        }
      }
      return action
    })
}
function semiRowAction(kind: WarehouseDocumentInput['kind'], row: WarehouseDocument) {
  if (readOnlyDesk.value) return
  if (kind === 'CORRECTION') {
    if (canCorrectSemi(row)) beginFromOriginal(kind, row)
  } else if (kind === 'ISSUE' && hasUnissuedRemainder(row)) issueRequest(row)
  else void startSemiRowAction(kind, row)
}
function selectOriginal() {
  if (!draft.value) return
  const original = data.value?.documents.find((row) => row.id === draft.value?.original_id)
  draft.value.pack_sign_id = ''
  draft.value.pack_return_notice_id = ''
  if (draft.value.kind === 'PROCESS_RETURN') {
    const task = original && processingTask(original)
    draft.value.unit = task?.data.unit || ''
    draft.value.consumed_quantity =
      original &&
      Number(original.consumed_quantity) > 0 &&
      original.input_pending_quantity !== undefined &&
      Number(original.input_pending_quantity) === 0
        ? '0'
        : ''
  }
  if (draft.value.kind === 'PROCESS_LATE_RETURN') draft.value.unit = original?.data.unit || ''
  draft.value.counterparty = original?.data.counterparty ?? ''
  if (!fixedBatch.value && draft.value.batch_id && linkedIssueBatchBlocked.value) {
    draft.value.batch_id = ''
    draft.value.quantity = ''
  }
}
async function canLeave() {
  if (masterBusy.value) return false
  if (saving.value || frozen.value) {
    formError.value = '本次保存结果尚未确认，请使用原内容重试。'
    return false
  }
  return (
    !dirty.value ||
    !!(await decisionPrompt.value?.ask('放弃本次填写？', '这张单据还未保存。放弃后将清除已填的内容，库存不变。'))
  )
}
async function close() {
  const before = draft.value
  if ((await canLeave()) && draft.value === before) {
    draft.value = undefined
    frozen.value = undefined
  }
}
onBeforeRouteLeave(async (targetRoute) => {
  if (!(await canLeave())) return false
  if (
    semiActivity.value &&
    targetRoute.path.startsWith(WAREHOUSE_HOME + '/semi-finished-warehouse/') &&
    targetRoute.query.factory === WAREHOUSE_FACTORY &&
    typeof targetRoute.query.log_return_row === 'string' &&
    visibleRecords.value.some((r) => r.id === targetRoute.query.log_return_row)
  ) {
    rememberSemiLog(logIdentity(), {
      row: targetRoute.query.log_return_row,
      y: logDetailAnchor?.id === targetRoute.query.log_return_row ? logDetailAnchor.y : window.scrollY,
      search: search.value,
      offset: offset.value,
      from: from.value,
      to: to.value,
      kind: recordKind.value,
      actor: recordActor.value,
      state: recordState.value,
      sort: recordSort.value,
      focus: focusLog.value,
    })
  }
  return true
})
onBeforeRouteUpdate(canLeave)
function beforeUnload(event: BeforeUnloadEvent) {
  if (dirty.value || saving.value || frozen.value) {
    event.preventDefault()
    event.returnValue = ''
  }
}
window.addEventListener('beforeunload', beforeUnload)
onBeforeUnmount(() => {
  sequence++
  clearTimeout(pageTimer)
  window.removeEventListener('beforeunload', beforeUnload)
})
watch(
  [() => props.warehouse, () => props.section, () => props.view, () => route.query.factory],
  () => {
    closeProgress()
    orderScope.value = ''
    openedProgress = ''
    openedRecord = ''
    printError.value = ''
    printIds.value = []
    processingOrigin.value = ''
    processingStatus.value = ''
    receiptKind.value = ''
    requestStatus.value = props.view === 'pending-issues' && route.query.request_status === 'pending' ? 'PENDING' : ''
    draft.value = undefined
    detail.value = undefined
    bulkRows.value = undefined
    frozen.value = undefined
    success.value = ''
    localSearch.value = ''
    from.value = ''
    to.value = ''
    localRecordKind.value = ''
    recordState.value = ''
    recordSort.value = 'DATE_DESC'
    recordActor.value = ''
    offset.value = 0
    focusLog.value = false
    const saved = semiActivity.value ? takeSemiLog(logIdentity()) : undefined
    if (!saved) {
      void load(true)
      return
    }
    restoringLog = true
    const identity = logIdentity(),
      generation = getAuthenticationGeneration()
    void (async () => {
      await nextTick()
      const still = () =>
        semiActivity.value &&
        identity.owner === auth.currentUser?.id &&
        identity.authorization === auth.authorizationVersion &&
        identity.context === auth.currentUser?.identity?.effective_context_key &&
        identity.factory === route.query.factory &&
        generation === getAuthenticationGeneration()
      if (!still()) {
        restoringLog = false
        return
      }
      search.value = saved.search
      from.value = saved.from
      to.value = saved.to
      recordKind.value = saved.kind
      recordActor.value = saved.actor
      recordState.value = saved.state
      recordSort.value = saved.sort
      focusLog.value = !!saved.focus
      await nextTick()
      if (!still()) {
        restoringLog = false
        return
      }
      offset.value = saved.offset
      restoringLog = false
      await load(true)
      await nextTick()
      if (!still() || error.value || !documentPage.value?.permissions.read) return
      const target = [...document.querySelectorAll<HTMLElement>('[data-semi-focus]')].find(
        (el) => el.dataset.semiFocus === 'detail:' + saved.row,
      )
      if (target) {
        target.focus({
          preventScroll: true,
        })
        window.scrollTo({
          top: saved.y,
          behavior: 'instant',
        })
      }
    })()
  },
  {
    immediate: true,
  },
)
watch(
  [
    search,
    focusLog,
    requestStatus,
    from,
    to,
    recordKind,
    recordState,
    recordSort,
    recordActor,
    pendingHandoffs,
    handoffLane,
    processingOrigin,
    processingStatus,
    taskOrder,
    receiptKind,
    receiptPending,
  ],
  () => {
    if (restoringLog) return
    offset.value = 0
    if (
      !pagedView.value ||
      pageQueryKey ===
        JSON.stringify({
          view: pagedView.value,
          ...pageFilters(),
        })
    )
      return
    sequence++
    loading.value = true
    clearTimeout(pageTimer)
    pageTimer = setTimeout(() => {
      void load()
    }, 220)
  },
)
async function submit() {
  if (!draft.value || saving.value || (!frozen.value && !permitted(draft.value.kind))) return
  if (frozen.value && !closeRetryAllowed(frozen.value)) {
    formError.value = '请回到原经办身份、原单和原业务日期核对，不能在当前范围重发。'
    return
  }
  if (!frozen.value) {
    if (
      draftLock.value ||
      semiRereadRequired.value ||
      semiRereading.value ||
      checkBlocked.value ||
      actionContextLoading.value
    )
      return
    if (linkedIssueBatchBlocked.value || releaseUnavailable.value) return
    if (entryIssue.value) {
      formError.value = entryIssue.value
      return
    }
    if (semiPackingState.value?.blocking) {
      formError.value = semiPackingState.value.status
      return
    }
    if (externalTask.value && !selectableBatches.value.some((b) => b.id === draft.value?.batch_id)) {
      formError.value = '请核对原委外计划、原料批次及可发余量。'
      return
    }
    if (
      (fixedOriginal.value || fixedIssueRequest.value || ['CORRECTION', 'REQUEST_CLOSE'].includes(draft.value.kind)) &&
      (!fixedTargetId.value || fixedTargetId.value !== draft.value.original_id)
    ) {
      formError.value = '关联原单与本次打开的凭证不一致，请返回原单重新办理。'
      return
    }
    if (draft.value.kind === 'REQUEST_CLOSE' && (!draft.value.confirmed || !draft.value.reason.trim())) {
      formError.value = '请核对未发数量，填写依据后确认'
      return
    }
    if (
      draft.value.kind === 'REQUEST_CLOSE' &&
      !originalOptions.value.some((row) => row.id === draft.value?.original_id)
    ) {
      formError.value = '该领料申请已无可关闭的未发余量，请重新核对原单。'
      return
    }
    if (draft.value.kind === 'TASK_CLOSE' && mustChooseCloseScope.value && !draft.value.processing_close_scope) {
      formError.value = '请先明确选择结差范围'
      return
    }
    if (draft.value.kind === 'TASK_CLOSE' && !draft.value.confirmed) {
      formError.value = '请重新核对选定的结差范围并确认'
      return
    }
    if (correctionIncomplete.value) {
      formError.value = '请填写原因并' + correctionLabel.value
      return
    }
    if (needsLocation.value && !destinationLocations.value.some((row) => row.id === draft.value?.location_id)) {
      formError.value = '请选择基础资料中已启用的仓位'
      return
    }
    if (draft.value.location_id)
      draft.value.location = activeLocations.value.find((row) => row.id === draft.value?.location_id)?.label ?? ''
  }
  const input = frozen.value ?? (JSON.parse(JSON.stringify(draft.value)) as WarehouseDocumentInput)
  if (
    !frozen.value &&
    !input.source_no &&
    ['ISSUE', 'PROCESS_RETURN', 'REWORK_RETURN', 'RETURN', 'DEFECT_RETURN'].includes(input.kind)
  )
    input.source_line = ''
  if (!frozen.value) {
    if (input.kind !== 'ISSUE') input.allocations = []
    if (input.kind === 'PROCESS_SEND') input.counterparty = selectedTask.value?.data.counterparty ?? ''
  }
  const reviewKind = frozen.value
    ? frozenReviewKind.value
    : borrowMode.value
      ? 'BORROW'
      : supplementMode.value
        ? 'SUPPLEMENT'
        : input.kind === 'PROCESS_REALLOCATE'
          ? 'REALLOCATE'
          : input.kind === 'DEFECT_SCRAP' && !data.value?.permissions.correct
            ? 'REWORK_DISPOSAL'
            : !data.value?.permissions.correct &&
                ['TASK', 'TASK_CLOSE', 'REQUEST_CLOSE', 'REWORK_CLOSE', 'CORRECTION'].includes(input.kind)
              ? input.kind
              : ''
  const closeContext =
    ['TASK_CLOSE', 'REQUEST_CLOSE', 'CORRECTION'].includes(input.kind) || reviewKind ? closeRetryContext(input) : ''
  saving.value = true
  formError.value = ''
  previousFormError.value = ''
  try {
    const saved = reviewKind
      ? (
          await http.post('/warehouse-operations/semi/flow-reviews/request', {
            factory_id: 'huakang-c',
            kind: reviewKind,
            command: input,
          })
        ).data
      : await api.post(props.warehouse, input)
    if (closeContext && closeContext !== closeRetryContext(input)) {
      frozenCloseContext.value = closeContext
      frozen.value = input
      formError.value = '原提交结果请从原身份及原单核对，不在当前范围重办。'
      return
    }
    const reversedLine =
      input.kind === 'CORRECTION'
        ? deliveryLine(correctionTarget.value || documentsById.value.get(input.original_id || ''))
        : ''
    if (input.kind === 'CORRECTION' && input.original_id === progressId.value) closeProgress()
    draft.value = undefined
    frozen.value = undefined
    correctionTarget.value = undefined
    success.value = orderProgressMode.value ? '单据已保存。' : '单据已保存，可在记录中查看来源和经办信息。'
    if (input.kind === 'CORRECTION') {
      const originalKind = saved?.data?.reversed_kind
      success.value =
        originalKind === 'SEMI_RELEASE' || originalKind === 'TASK'
          ? '已冲销，可在操作日志查看原记录。'
          : '已整单冲销，库存与关联进度已恢复，原单保留。'
      if (reversedLine) success.value = '已冲销' + reversedLine + '。同趟其他行不变，原记录保留。'
      if (originalKind === 'STOCK_HOLD' || originalKind === 'STOCK_RELEASE')
        success.value = '已整单冲销，发料管控状态已恢复，原单保留。'
      if (originalKind === 'REQUEST_CLOSE') success.value = '关闭记录已冲销，未发余量重新开放，已发数和库存不变。'
      if (['TASK_CLOSE', 'PACK_CLOSE', 'REWORK_CLOSE'].includes(originalKind ?? ''))
        success.value = '已恢复追收，原结案记录保留。'
    } else if (input.kind === 'STOCK_HOLD') {
      success.value = '已按通知暂停发料；调仓保留限制，可退厂送修，待确认后再解除暂停。'
    } else if (input.kind === 'STOCK_RELEASE') {
      success.value = '已解除暂停，恢复可发（已留存确认依据）。'
    }
    lastRepairId.value = input.kind === 'REWORK_RETURN' ? saved?.id || '' : ''
    if (input.kind === 'REWORK_RETURN')
      success.value =
        input.batch_bucket === 'DEFECT_PENDING'
          ? '返修已回仓，仍不良的数量已进入待处理区。'
          : '返修已回仓，送修在外余量已更新。'
    if (input.kind === 'REWORK_SEND') success.value = '已送修，实发数量已从本批扣除。可从“不良与返修”跟进回仓。'
    if (input.kind === 'PACK_SEND')
      success.value =
        '已发往' +
        input.counterparty +
        ' ' +
        input.quantity +
        ' ' +
        (saved?.data?.unit || input.unit) +
        '，待包装签收。'
    if (
      (input.kind === 'RETURN' || input.kind === 'DEFECT_RETURN') &&
      documentsById.value.get(input.original_id)?.kind === 'PACK_SEND'
    ) {
      const unit = documentsById.value.get(input.original_id)?.data.unit || input.unit
      const qty = input.quantity + ' ' + unit
      success.value =
        input.kind === 'RETURN'
          ? '未签退料已入库 ' + qty + '，待签量已扣减。'
          : '已收签后不良 ' + qty + '，已转入不良库存，待签量不变。'
    }
    if (input.kind === 'REQUEST_CLOSE') success.value = '已关闭未发余量，已发数和库存不变。'
    submittedReview.value = undefined
    if (reviewKind) {
      const paper = [saved?.data?.source_no || input.source_no, saved?.data?.source_line || input.source_line]
        .filter(Boolean)
        .join(' / ')
      const subject = [paper, saved?.data?.item_name || input.item_name].filter(Boolean).join(' · ')
      success.value = (subject ? subject + '　' : '') + '已提交主管审批，库存未变。'
      if (saved?.id) submittedReview.value = { id: saved.id, receipt: success.value }
    }
    const returnKey = formTriggerKey
    await load()
    if (processingTaskLane.value && returnKey?.startsWith('detail:') && !draft.value && !detail.value) {
      await nextTick()
      if (document.activeElement === document.body) {
        const button = [...document.querySelectorAll<HTMLElement>('[data-semi-focus]')].find(
          (el) => el.dataset.semiFocus === returnKey,
        )
        button?.focus()
      }
    }
  } catch (e) {
    const status = isAxiosError(e) ? e.response?.status : undefined
    if (frozen.value || status === undefined || status === 408 || status >= 500) {
      frozenCloseContext.value = closeContext
      frozenReviewKind.value = reviewKind
      frozen.value = input
      formError.value = '保存结果尚未确认。已保留本次内容，请点击“用原内容重试”，避免重复登记。'
    } else {
      frozen.value = undefined
      formError.value = getApiErrorMessage(e)
      const detail = isAxiosError(e) ? e.response?.data?.detail : undefined
      blockingVouchers.value =
        detail && typeof detail === 'object' && Array.isArray(detail.related)
          ? detail.related.filter((row: any) => typeof row.id === 'string' && typeof row.voucher === 'string')
          : []
      if (status === 409) {
        semiRereadRequired.value = true
        semiRereadNote.value = '本次未成功登记，请重新读取原单；保留填写。'
        if (draft.value) {
          draft.value.confirmed = false
          draft.value.confirmed_pack_difference = false
        }
      }
    }
  } finally {
    saving.value = false
  }
}
async function recover() {
  if (!frozen.value || saving.value || frozenReviewKind.value) return
  const input = frozen.value
  if (!closeRetryAllowed(input)) {
    formError.value = '请回到原经办身份、原单和原业务日期核对结果。'
    return
  }
  saving.value = true
  try {
    const result = await api.recover(props.warehouse, input)
    if (!closeRetryAllowed(input)) return
    frozen.value = undefined
    if (result.state === 'committed') {
      draft.value = undefined
      success.value = '原操作已成功，已刷新记录。'
    } else if (draft.value) {
      draft.value.request_id = warehouseRequestId()
      formError.value = '已停止原未执行操作，填写内容保留，请核对最新库存后重新提交。'
    }
    const refreshed = await refreshDraftContext()
    if (refreshed && draft.value && data.value) {
      refreshPaperLine()
      draft.value.expected_revision = data.value.revision
    }
  } catch (e) {
    formError.value = getApiErrorMessage(e)
  } finally {
    saving.value = false
  }
}
function rowTitle(row: WarehouseDocument) {
  return semiDocumentProduct(row) || semiVoucher(row.data.source_no) || '—'
}
function printSemi(row: WarehouseDocument) {
  printError.value = openSemiVoucher(row, {
    release: data.value?.documents.find((record) => record.id === row.data.release_id),
    task: data.value?.documents.find((record) => record.id === row.data.task_id),
  })
}
async function exportSemiMovements() {
  if (!semiMovements.value || !documentPage.value || loading.value) return
  const ticket = sequence
  printError.value = ''
  try {
    const blob = await api.exportSemiMovements(
      {
        view: 'movements',
        ...pageFilters(),
      },
      documentPage.value.revision,
    )
    if (ticket !== sequence) return
    const url = URL.createObjectURL(blob),
      a = document.createElement('a')
    a.href = url
    a.download = '半成品-收发记录.xlsx'
    a.click()
    setTimeout(() => URL.revokeObjectURL(url), 5000)
  } catch (e) {
    if (ticket === sequence) printError.value = getApiErrorMessage(e)
  }
}
const decisionPrompt = useTemplateRef<InstanceType<typeof SemiDecisionDialog>>('decisionPrompt')

function afterBulkSaved() {
  bulkRows.value = undefined
  void load()
}

function clearIssueFilters() {
  requestStatus.value = ''
  resetRecordFilters()
}

function resetMaterialSelection() {
  if (!draft.value) return
  draft.value.batch_id = ''
  draft.value.quantity = ''
}
</script>

<template>
  <div class="warehouse-operations-live semi-operations">
    <SemiDecisionDialog ref="decisionPrompt" />
    <div v-if="semiDifferences" class="semi-section-tabs" role="group" aria-label="单据更正范围">
      <button type="button" :aria-pressed="reviewLane === 'operations'" @click="chooseReview('operations')">
        业务审批
      </button>
      <button type="button" :aria-pressed="reviewLane === 'attributions'" @click="chooseReview('attributions')">
        归属更正审批
      </button>
      <button type="button" :aria-pressed="reviewLane === 'reversals'" @click="chooseReview('reversals')">
        冲销记录
      </button>
    </div>
    <div
      v-if="
        (!stockMode || semiHolds) &&
        !focusedOutsideId &&
        !showReviews &&
        (!recordBar || !data || route.query.return_month)
      "
      class="warehouse-table-heading"
    >
      <div>
        <h2>{{ semiDifferences ? '冲销记录' : title || '收发记录' }}</h2>
        <p v-if="!semiDifferences" :class="{ 'semi-record-intro': !!pagedView }">
          {{
            packagingDesk
              ? '仓库登记发出和实物退回，包装岗签收。未接入的交接按纸单跟进。'
              : view === 'history'
                ? '有放产或加工原单时，请沿原单实收。'
                : description
          }}
        </p>
      </div>
      <div class="warehouse-heading-actions">
        <RouterLink
          v-if="route.query.return_month"
          class="semi-source-link"
          :to="{
            path: WAREHOUSE_HOME + '/semi-finished-warehouse/closing',
            query: { factory: WAREHOUSE_FACTORY, view: 'records', month: route.query.return_month, check_open: '1' },
          }"
          >返回原月结 ↗</RouterLink
        >

        <Button
          v-if="!processingDesk && !semiMovements && !(semiHolds && !holdsHistory) && (!recordBar || !data)"
          variant="outline"
          :disabled="loading"
          @click="load()"
          >刷新</Button
        >

        <SemiRowActionMenu
          v-if="reworkDesk && permitted('DEFECT_RETURN')"
          label="例外处理"
          :disabled="loading"
          :items="[{ id: 'DEFECT_RETURN', label: '登记无原单不良退回' }]"
          @choose="begin('DEFECT_RETURN')"
        />
        <template v-if="orderProgressMode">
          <Button
            v-for="kind in config.actions.filter(permitted)"
            :key="kind"
            :variant="kind === 'RECEIPT' ? 'default' : 'outline'"
            :disabled="loading"
            @click="begin(kind)"
            >{{ operationLabels[kind] }}</Button
          >
        </template>
      </div>
    </div>
    <p v-if="loading" role="status" class="fabric-message">正在读取仓库记录…</p>
    <p v-if="error" role="alert" class="fabric-error">{{ error }}</p>
    <p v-if="success" role="status" class="fabric-message">
      {{ success }}
      <RouterLink
        v-if="submittedReview && data?.permissions.read"
        class="review-receipt-link"
        :to="{
          path: WAREHOUSE_HOME + '/semi-finished-warehouse/exceptions',
          query: {
            factory: WAREHOUSE_FACTORY,
            view: 'differences',
            review_lane: 'operations',
            review: submittedReview.id,
          },
        }"
        >查看本次申请</RouterLink
      >
      <template v-if="lastRepair"><SemiRepairFeeLink :row="lastRepair" explain /></template>
    </p>
    <div v-if="data && semiHolds" class="semi-handoff-lanes" role="group" aria-label="受限库存范围">
      <button
        type="button"
        :aria-pressed="!holdsHistory"
        @click="router.replace({ query: { ...route.query, holds_lane: undefined, record: undefined } })"
      >
        当前受限批次 ({{ heldStock.filter((row) => Number(row.quantity) > 0).length }} 批)
      </button>
      <button
        type="button"
        :aria-pressed="holdsHistory"
        @click="router.replace({ query: { ...route.query, holds_lane: 'history', record: undefined } })"
      >
        管控记录
      </button>
    </div>
    <SemiStockHoldRecords
      v-if="data && holdsHistory"
      :documents="data.documents"
      :search="search"
      :busy="loading"
      @detail="detail = $event"
      @clear-search="search = ''"
    />
    <div v-if="data?.source_conflicts?.length" class="fabric-row-error" role="alert">
      <strong>存在历史来源冲突，请核对原凭证；未自动抹平。</strong>
      <p v-for="(conflict, index) in data.source_conflicts" :key="index">
        {{ conflict.source_no }} / {{ conflict.source_line }} · {{ conflict.first_date }} 与 {{ conflict.second_date }}
        {{ conflict.reason || '' }}
      </p>
    </div>
    <SemiFlowReviewDesk
      v-if="data && semiDifferences && reviewLane === 'operations'"
      :search="search"
      @clear-search="search = ''"
      :workspace="data"
      @saved="load()"
    />
    <SemiReceiptFlow
      v-if="
        data &&
        (orderProgressMode ||
          (section === 'receipts' && view === 'history') ||
          (semiDifferences && reviewLane === 'attributions') ||
          processingDesk)
      "
      ref="receiptFlow"
      :search="search"
      @clear-search="search = ''"
      :workspace="data"
      :catalog-states="activeMaster('PROCESS_STATE')"
      :catalog-partners="activeMaster('PARTNER')"
      :catalog-products="activeMaster('PRODUCT')"
      :catalog-units="activeMaster('UNIT')"
      :mode="orderProgressMode || processingDesk ? 'pending' : semiDifferences ? 'corrections' : 'history'"
      @inspect="showRecordDetail"
      @opened="receiptFlowOpen = $event"
      @saved="load()"
    />
    <SemiStockLedger
      v-if="data && stockMode && !holdsHistory"
      :identity="auth.currentUser?.id"
      :embedded="semiHolds"
      :notices="documentsById"
      :focus-batch="focusedStock"
      @clear-focus="clearStockFocus"
      :key="`${warehouse}:${view}`"
      :title="title"
      :restricted-only="section === 'exceptions' && view === 'holds'"
      :rows="view === 'holds' ? heldStock : ordinaryStock"
      :defect-rows="data.stock.filter((row) => row.batch_bucket === 'DEFECT_PENDING')"
      :warehouse="warehouse"
      :loading="loading"
      :can-operate="permitted('ISSUE')"
      :can-bind="permitted('LOCATION_BIND')"
      :can-control="permitted('STOCK_HOLD')"
      :can-correct-metadata="false"
      @bulk="(ids) => (bulkRows = ordinaryStock.filter((row) => ids.includes(row.id)))"
      @action="begin"
      @refresh="load()"
    />
    <SemiStockValue v-if="data && stockMode && !semiHolds" :revision="data.revision" />
    <WarehouseBulkIssueDialog
      v-if="bulkRows && data"
      :rows="bulkRows"
      :warehouse="warehouse"
      :revision="data.revision"
      @close="bulkRows = undefined"
      @saved="afterBulkSaved"
    />

    <div v-if="orderProgressMode && data?.order_progress" ref="progressList">
      <p v-if="linkedProgressId && !linkedProgress && !loading" role="status" class="fabric-message mx-5">
        所选放产明细已冲销或无法查看。
      </p>
      <SemiOrderProgress
        :progress="data.order_progress"
        :releases="releases"
        :documents="data.documents"
        :busy="loading"
        :filter="receiptProgressFilter"
        :can-operate="permitted('RECEIPT')"
        @filter-change="setReceiptProgress"
        @open="openProgress"
        @receive="(row) => receiptFlow?.openDelivery(row)"
      />
    </div>
    <p v-else-if="data && orderProgressMode && !loading" role="status" class="fabric-message">
      放产进度不可用，请核对服务版本。
    </p>
    <SemiOrderTrace
      v-if="orderProgressMode && progress && progressRelease"
      :key="progress.release_id"
      :open="!draft && !detail && !receiptFlowOpen"
      :order="progress"
      :release="progressRelease"
      :documents="progressDocuments"
      :can-operate="!loading && permitted('RECEIPT')"
      @close="closeProgress"
      @close-auto-focus="restoreProgressFocus"
      @detail="detail = $event"
      @receipt="progressRelease && receiptFlow?.openDelivery(progressRelease)"
      @plan="(r) => receiptFlow?.openPlan(r)"
    />
    <template v-if="data && !showReviews && !stockMode && !orderProgressMode">
      <h2 v-if="recordBar && !route.query.return_month" class="sr-only">{{ title }}</h2>
      <div
        v-if="handoffLane && !focusedOutsideId"
        class="semi-handoff-lanes"
        role="group"
        :aria-label="processingDesk ? '加工记录范围' : packagingDesk ? '包装记录范围' : '返修记录范围'"
      >
        <button
          v-for="lane in handoffLanes"
          :key="lane.id"
          type="button"
          :aria-pressed="handoffLane.id === lane.id"
          @click="selectHandoffLane(lane.id)"
        >
          {{ lane.label
          }}<template v-if="reworkDesk && lane.id === 'batches'"> ({{ defectBatches.length }} 批)</template
          ><template v-if="reworkDesk && lane.id === 'sends'"> ({{ repairSends.length }} 笔)</template>
        </button>
      </div>
      <RouterLink
        v-if="defectLane && route.query.batch"
        class="semi-source-link"
        :to="{ query: { ...route.query, batch: undefined } }"
        >查看全部待处理批次</RouterLink
      >
      <div
        v-if="
          reworkDesk &&
          data?.documents.some((r) => r.kind === 'RECEIPT' && r.data.receipt_class === 'REWORK_UNLINKED' && !r.reversed)
        "
        class="fabric-message"
      >
        未匹配返修已按实收，待核原送修：<RouterLink
          v-for="r in data.documents.filter(
            (r) => r.kind === 'RECEIPT' && r.data.receipt_class === 'REWORK_UNLINKED' && !r.reversed,
          )"
          :key="r.id"
          :to="{
            path: WAREHOUSE_HOME + '/semi-finished-warehouse/receipts',
            query: { factory: WAREHOUSE_FACTORY, view: 'history', record: r.id },
          }"
          >{{ r.data.source_no }} / {{ r.data.source_line }} ↗
        </RouterLink>
      </div>
      <div v-if="defectLane && (search || !useHeaderSearch)" class="warehouse-operation-toolbar">
        <label v-if="!useHeaderSearch" class="grow"
          >查找批次<input type="search" v-model="search" placeholder="产品 / 批号 / 仓位"
        /></label>
        <Button variant="ghost" :disabled="!search" @click="resetRecordFilters">清空筛选</Button>
      </div>
      <SemiDefectBatches
        v-if="defectLane"
        :rows="defectStock"
        :loading="loading"
        :can-operate="permitted('REWORK_SEND')"
        :can-correct="!!data?.permissions.correct"
        :can-request-disposal="permitted('DEFECT_SCRAP') && !data?.permissions.correct"
        :pending-sends="pendingRepairs"
        :filtered="!!(search || route.query.batch)"
        @sends="selectHandoffLane('sends', true)"
        @action="begin"
      />
      <template v-else>
        <div
          :id="processingTaskLane ? 'semi-focused-task-anchor' : undefined"
          class="warehouse-operation-toolbar"
          :class="{
            'semi-processing-toolbar': processingDesk,
            'semi-audit-tools': pagedView,
            'show-optional-filters': auditFiltersOpen,
          }"
        >
          <p v-if="focusedOutsideId || pendingTaskScope" class="semi-related-scope">
            {{ focusedOutsideId ? '所选加工原单' : '看板待跟进加工任务' }}
            <Button size="sm" variant="link" @click="clearFocusedTasks">查看全部加工任务</Button
            ><RouterLink
              v-if="focusedOutsideId && route.query.return_month"
              :to="{
                path: WAREHOUSE_HOME + '/semi-finished-warehouse/closing',
                query: {
                  factory: WAREHOUSE_FACTORY,
                  view: 'records',
                  month: route.query.return_month,
                  check_open: '1',
                },
              }"
              >返回原月结</RouterLink
            >
          </p>
          <label v-if="!useHeaderSearch && !focusedOutsideId" class="grow"
            >查找记录
            <input
              :id="`${recordFilterId}-query`"
              name="record_q"
              v-model="search"
              type="search"
              :placeholder="'产品 / 生产单号 / 加工方 / 仓位'"
              aria-label="查找仓库收发"
            />
          </label>
          <div v-if="!focusedOutsideId" class="semi-date-field">
            <span>业务日期</span
            ><DateRangeFilter
              v-model="dates"
              :label="
                semiActivity
                  ? '操作日志日期范围'
                  : semiDifferences
                    ? '冲销记录日期范围'
                    : (title || '收发记录') + '日期范围'
              "
            />
          </div>
          <label v-if="packagingHistory"
            >交接事项<select v-model="recordKind" aria-label="包装交接事项">
              <option value="">全部事项</option>
              <option value="PACK_RECEIVE">包装签收</option>
              <option value="PACK_RETURN_NOTICE">退料预告</option>
              <option value="RETURN">未签退回</option>
              <option value="DEFECT_RETURN">签后不良退回</option>
              <option value="PACK_CLOSE">历史差异结案</option>
            </select></label
          >
          <label v-if="handoffAxis"
            >办理状态
            <select v-model="pendingHandoffs" aria-label="交接办理状态">
              <option :value="false">全部记录</option>
              <option :value="true">{{ reworkDesk ? '返修在外' : view === 'processing' ? '待回货' : '待签收' }}</option>
            </select>
          </label>
          <template v-if="view === 'history'"
            ><label
              >入库类型<select v-model="receiptKind" aria-label="入库类型">
                <option value="">全部入库</option>
                <option value="RECEIPT">首收（放产 / 无单）</option>
                <option value="PROCESS_RETURN">加工回货</option>
                <option value="PROCESS_LATE_RETURN">结案后补回</option>
                <option value="REWORK_RETURN">返修回仓</option>
              </select></label
            ><label class="semi-filter-check"><input type="checkbox" v-model="receiptPending" />仅待关联</label
            ><Button variant="ghost" :disabled="!recordFiltersActive" @click="resetRecordFilters"
              >清空筛选</Button
            ></template
          >
          <label v-if="view === 'pending-issues'"
            >申请状态<select v-model="requestStatus" aria-label="领料申请状态">
              <option value="">全部状态</option>
              <option value="PENDING">尚未发完</option>
              <option value="COMPLETE">已发完</option>
              <option value="CLOSED">余量已关闭</option>
              <option value="REVERSED">已冲销</option>
            </select></label
          >
          <template v-if="processingDesk">
            <label v-if="!focusedOutsideId"
              >加工类型<select v-model="processingOrigin" aria-label="加工类型">
                <option value="">全部类型</option>
                <option value="INTERNAL">内部加工</option>
                <option value="EXTERNAL">委外加工</option>
                <option value="HISTORICAL">历史类型待核</option>
              </select></label
            >
            <label v-if="handoffLane?.id === 'tasks' && !focusedOutsideId"
              >任务状态<select v-model="processingStatus" aria-label="加工任务状态">
                <option value="">全部任务</option>
                <option value="OPEN">进行中（含仍追投入）</option>
                <option value="CLOSED">已结案</option>
                <option value="REVERSED">已冲销</option>
              </select></label
            >
            <label v-if="processingTaskLane && !focusedOutsideId"
              >排列<select v-model="taskOrder" aria-label="加工任务排列">
                <option v-for="item in semiTaskOrders" :key="item.id" :value="item.id">{{ item.label }}</option>
              </select></label
            >
            <Button
              v-if="!focusedOutsideId"
              variant="ghost"
              :disabled="!recordFiltersActive"
              @click="resetRecordFilters"
              >清空筛选</Button
            >
            <div class="semi-processing-export">
              <Button variant="outline" :disabled="loading" @click="reloadProcessing()">刷新</Button
              ><Button
                v-if="!settlementLane"
                variant="outline"
                title="仅导出有效收发，不计已冲销"
                :disabled="loading || (!focusedOutsideId && processingStatus === 'REVERSED')"
                @click="exportProcessingMovements"
                >{{ focusedOutsideId ? '导出本单收发量' : '导出收发量' }}</Button
              ><small v-if="!focusedOutsideId && processingStatus === 'REVERSED'"
                >已冲销任务仅供追溯，不纳入有效收发量。</small
              >
            </div>
          </template>

          <template v-if="semiDifferences">
            <label
              >原业务<select v-model="recordKind" aria-label="更正原业务">
                <option value="">全部业务</option>
                <option v-for="kind in semiOriginalKinds" :key="kind" :value="kind">
                  {{ semiOperationLabel(kind) }}
                </option>
              </select></label
            >
            <label
              >经办人<select v-model="recordActor" aria-label="更正经办人">
                <option value="">全部经办人</option>
                <option v-for="name in correctionActors" :key="name">{{ name }}</option>
              </select></label
            >
          </template>
          <Button
            v-if="!pagedView && !processingDesk && view !== 'history'"
            variant="ghost"
            :disabled="!requestStatus && !recordFiltersActive && !pendingHandoffs"
            @click="clearIssueFilters"
            >清空筛选</Button
          >
          <template v-if="pagedView">
            <label
              >业务类型<select
                v-model="recordKind"
                :aria-label="semiActivity ? '操作日志业务类型' : '收发记录业务类型'"
              >
                <option value="">全部业务</option>
                <template v-if="semiActivity"
                  ><optgroup v-for="group in semiActivityGroups" :key="group.label" :label="group.label">
                    <option v-for="kind in group.kinds" :key="kind" :value="kind">
                      {{ semiOperationLabel(kind) }}
                    </option>
                  </optgroup>
                  <option v-if="documentPage?.has_historical_quality" value="QUALITY">历史质检记录</option></template
                ><template v-else
                  ><option v-for="kind in semiMovementKinds" :key="kind" :value="kind">
                    {{ semiOperationLabel(kind) }}
                  </option></template
                >
              </select></label
            >
            <Button
              type="button"
              class="semi-more-fields"
              variant="outline"
              :aria-expanded="auditFiltersOpen"
              @click="auditFiltersOpen = !auditFiltersOpen"
            >
              {{ auditFiltersOpen ? '收起筛选' : auditFilterSummary || '经办人 / 冲销' }}
              <ChevronDown :class="{ 'rotate-180': auditFiltersOpen }" :size="14" aria-hidden="true" />
            </Button>
            <label class="semi-extra-field"
              >经办人<select v-model="recordActor" :aria-label="semiActivity ? '操作日志经办人' : '收发流水经办人'">
                <option value="">全部经办人</option>
                <option v-for="name in semiActors" :key="name" :value="name">{{ name }}</option>
              </select></label
            >
            <label class="semi-extra-field"
              >是否冲销<select
                v-model="recordState"
                :aria-label="semiActivity ? '操作日志是否冲销' : '收发流水是否冲销'"
              >
                <option value="">全部</option>
                <option value="ACTIVE">未冲销</option>
                <option value="REVERSED">已冲销</option>
              </select></label
            >
            <Button
              v-if="semiActivity"
              :variant="focusLog ? 'soft' : 'outline'"
              :aria-pressed="focusLog"
              @click="focusLog = !focusLog"
              >重点追溯 · {{ documentPage?.focus_total ?? 0 }}</Button
            >
            <Button variant="ghost" :disabled="!recordFiltersActive" @click="resetRecordFilters">清空筛选</Button>
          </template>
          <span v-if="recordBar && !loading" class="semi-filter-total" role="status">{{ count }} 条</span>
          <SemiRequestGroup
            v-if="view === 'pending-issues' && data"
            :workspace="data"
            :search="search"
            @saved="load()"
          />

          <div v-if="semiMovements" class="semi-toolbar-actions">
            <Button variant="outline" :disabled="loading" @click="load()">刷新</Button
            ><Button variant="outline" :disabled="loading || !count" @click="exportSemiMovements">导出收发记录</Button>
          </div>
          <div
            v-else-if="!focusedOutsideId && !reworkDesk && (config.actions.some(permitted) || recordBar)"
            class="warehouse-heading-actions semi-toolbar-actions"
          >
            <span v-if="recordBar && view === 'history' && permitted('RECEIPT')" class="semi-action-help"
              >有放产或加工原单时，沿原单实收</span
            >
            <span v-if="packagingDesk && !packagingHistory" class="semi-action-help"
              >仓库登记发出和实物退回，包装岗签收。未接入时按纸单跟进。</span
            >
            <Button v-if="recordBar" variant="outline" :disabled="loading" @click="load()">刷新</Button>
            <Button
              v-if="section === 'receipts' && view === 'history' && permitted('RECEIPT')"
              :disabled="loading || !receiptFlow?.canOpenDelivery"
              @click="receiptFlow?.openDelivery()"
              >无单入库</Button
            >
            <Button
              v-if="processingTaskLane && outsideDesk?.groupAvailable && !focusedOutsideId"
              variant="outline"
              :disabled="loading"
              @click="outsideDesk?.beginGroup()"
              >同厂集中点收</Button
            >
            <Button
              v-if="processingDesk && permitted('PROCESS_RETURN') && !settlementLane && handoffLane?.id !== 'tasks'"
              :variant="handoffLane?.id === 'returns' ? 'default' : 'outline'"
              :disabled="loading"
              @click="returnToOutsideTasks"
              >委外到厂／点收</Button
            >
            <Button
              v-for="kind in config.actions
                .filter(permitted)
                .filter(
                  (k) =>
                    !packagingHistory &&
                    !focusedOutsideId &&
                    (!processingDesk ||
                      (k === 'TASK'
                        ? processingTaskLane
                        : k === 'PROCESS_SEND'
                          ? handoffLane?.id === 'sends'
                          : handoffLane?.id === 'returns' && internalReturnEligible)),
                )"
              :key="kind"
              :variant="
                (processingDesk &&
                  (handoffLane?.id === 'sends'
                    ? kind !== 'PROCESS_SEND'
                    : handoffLane?.id === 'returns'
                      ? kind !== 'PROCESS_RETURN'
                      : kind !== 'TASK')) ||
                (packagingDesk && kind === 'PACK_RECEIVE') ||
                (semiMovements && kind !== 'ISSUE') ||
                (view === 'pending-issues' && kind === 'ISSUE')
                  ? 'outline'
                  : 'default'
              "
              :disabled="loading || actionContextLoading"
              @click="startSemiAction(kind)"
              >{{
                kind === 'DEFECT_RETURN'
                  ? '登记无原单不良退回'
                  : processingDesk && kind === 'PROCESS_RETURN'
                    ? '登记内部加工回货'
                    : kind === 'ISSUE'
                      ? '登记直接出库'
                      : operationLabels[kind]
              }}</Button
            >
          </div>
        </div>

        <p v-if="printError && !detail" class="fabric-row-error mx-6 my-3" role="alert">{{ printError }}</p>
        <div v-if="processingTaskLane && focusedOutsideId && !loading && !count" class="semi-task-anchor">
          <p role="status" class="fabric-message">原加工任务未找到或不可读取，请查看全部任务核对。</p>
        </div>
        <SemiOutsideDesk
          v-if="processingTaskLane && data"
          ref="outsideDesk"
          :workspace="data"
          :can-internal-return="eligibleInternalSend"
          :order="taskOrder"
          :visible-task-ids="visibleRecords.filter((r) => r.kind === 'TASK').map((r) => r.id)"
          :focused="!!focusedOutsideId"
          @saved="reloadProcessing"
          @detail="showRecordDetail"
          @send="(row) => startSemiRowAction('PROCESS_SEND', row)"
          @original="(kind, row) => startSemiRowAction(kind, row)"
          @supplement="(row) => startSemiRowAction('PROCESS_SEND', row, false, true)"
        />

        <div v-if="processingDesk && handoffLane?.id === 'sends' && printIds.length" class="semi-print-selection">
          <span
            >已选 {{ printIds.length }} 笔加工发出<template v-if="hiddenPrintCount">
              · {{ hiddenPrintCount }} 笔不在当前页</template
            ></span
          >
          <Button size="sm" :disabled="loading" @click="printSelectedDispatches">批量打印加工单</Button>
          <Button size="sm" variant="ghost" @click="printIds = []">清空选择</Button>
        </div>
        <div v-if="handoffAxis && visibleRecords.length" class="semi-handoff-cards">
          <SemiHandoffProgress
            v-for="row in visibleRecords"
            :key="row.id"
            :row="row"
            :task="processingTask(row)"
            :show-task-totals="firstTaskDispatch.get(row.data.task_id) === row.id"
            :still-defective="stillDefectiveBySend.get(row.id)"
          >
            <template #actions
              ><label v-if="processingDesk && !row.reversed" class="semi-print-check"
                ><input
                  v-model="printIds"
                  type="checkbox"
                  :value="row.id"
                  :aria-label="'选择加工发出 ' + semiVoucher(row.data.source_no)"
                />选择打印</label
              ><SemiHandoffActions
                :row="row"
                :operate="permitted('ISSUE')"
                :correct="canCorrectSemi(row)"
                :busy="loading"
                @detail="detail = row"
                @print="printSemi(row)"
                @action="(kind) => semiRowAction(kind, row)"
            /></template>
          </SemiHandoffProgress>
        </div>
        <SemiProcessingReturns
          v-else-if="processingDesk && handoffLane?.id === 'returns' && visibleRecords.length"
          :rows="visibleRecords"
          :task-for="processingTask"
          :documents="documentsById"
          :busy="loading || actionContextLoading"
          @detail="showRecordDetail"
        />
        <SemiPackagingHistory
          v-else-if="packagingHistory && visibleRecords.length"
          :rows="visibleRecords"
          :documents="documentsById"
          :operate="permitted('RETURN')"
          :busy="loading || actionContextLoading"
          @detail="showRecordDetail"
          @receive="receivePackNotice"
        />
        <SemiMovementRecords
          v-else-if="semiMovements"
          :rows="visibleRecords"
          :related="documentPage?.related"
          :can-return="permitted('RETURN')"
          :busy="loading || actionContextLoading"
          @detail="detail = $event"
          @return="(row) => startSemiRowAction('RETURN', row)"
        />
        <SemiActivityRecords
          v-else-if="semiActivity && documentTableRecords.length"
          :rows="documentTableRecords"
          :destination="rowDestination"
          @detail="showRecordDetail"
        />
        <SemiDocumentRecords
          v-else-if="!handoffAxis && documentTableRecords.length"
          :rows="documentTableRecords"
          :view="view"
          :settlements="settlementLane"
          :can-reopen="!!data?.permissions.correct"
          @closure="showClosure"
          :pending-closures="data?.pending_request_closures"
          :corrections="semiDifferences"
          :busy="loading || actionContextLoading"
          :issue="permitted('ISSUE')"
          :actions="rowActions"
          :can-correct="canCorrectSemi"
          :destination="rowDestination"
          :receipt-flow="section === 'receipts' && view === 'history' && permitted('RECEIPT')"
          @action="semiRowAction"
          @detail="showRecordDetail"
          @print="printSemi"
          @attribution="(r) => receiptFlow?.openAttribution(r)"
          @supplement="(r) => receiptFlow?.openSupplement(r)"
        />

        <div v-if="!focusedOutsideId && !count && (!pagedView || !loading)" class="warehouse-empty" role="status">
          <h3>
            {{
              recordFiltersActive || pendingHandoffs
                ? '没有符合筛选条件的记录'
                : '暂无' + (semiDifferences ? '冲销记录' : handoffLane?.label || title || '业务记录')
            }}
          </h3>
          <p>
            {{
              recordFiltersActive || pendingHandoffs
                ? '试试调整筛选条件。'
                : packagingHistory
                  ? '包装签收回执和仓库实收退料会显示在这里。期初已办数量可查原包装交接单。'
                  : '办理对应业务后，记录会显示在这里。'
            }}
          </p>
        </div>
        <footer v-if="!focusedOutsideId" class="warehouse-list-footer">
          <span
            >共 {{ count }} 条<template v-if="semiActivity">
              · 第 {{ Math.floor(offset / 50) + 1 }} / {{ Math.max(1, Math.ceil(count / 50)) }} 页</template
            ></span
          >
          <div>
            <Button
              variant="outline"
              size="sm"
              :disabled="offset === 0 || (!!pagedView && loading)"
              @click="changePage(-1)"
              >上一页</Button
            ><Button
              variant="outline"
              size="sm"
              :disabled="offset + 50 >= count || (!!pagedView && loading)"
              @click="changePage(1)"
              >下一页</Button
            >
          </div>
        </footer>
      </template>
    </template>
    <Teleport to="body">
      <div v-if="draft" class="warehouse-operation-overlay">
        <FocusScope
          as-child
          loop
          :trapped="!masterEdit && !decisionPrompt?.active"
          @unmount-auto-focus="restoreFormFocus"
          ><form
            ref="formElement"
            :inert="!!masterEdit"
            class="warehouse-operation-dialog semi-operation-dialog"
            :class="{
              'semi-task-close-dialog': draft.kind === 'TASK_CLOSE',
              'semi-correction-dialog': draft.kind === 'CORRECTION',
            }"
            role="dialog"
            aria-modal="true"
            :aria-label="
              draft.kind === 'DEFECT_SCRAP' && !data?.permissions.correct
                ? '申请不良报废'
                : supplementMode
                  ? '损坏补料申请'
                  : packReturnTitle || operationLabels[draft.kind]
            "
            @keydown.esc.stop.prevent="close"
            @submit.prevent="submit"
          >
            <header>
              <div>
                <h2>
                  {{
                    draft.kind === 'REQUEST_CLOSE'
                      ? data?.permissions.correct
                        ? '关闭未发余量'
                        : '申请关闭未发余量'
                      : draft.kind === 'DEFECT_SCRAP' && !data?.permissions.correct
                        ? '申请不良报废'
                        : supplementMode
                          ? '损坏补料申请'
                          : packReturnTitle || operationLabels[draft.kind]
                  }}
                </h2>
                <p>半成品仓 · 华康 C</p>
              </div>
              <Button type="button" variant="outline" :disabled="saving || !!frozen" @click="close">关闭</Button>
            </header>
            <div class="warehouse-operation-form">
              <SemiTaskFields
                v-if="draft.kind === 'TASK'"
                v-model="draft"
                :disabled="saving || !!frozen"
                :linked="!!orderScope"
                :requires-reason="!data?.permissions.correct"
                :releases="releases"
                :products="activeMaster('PRODUCT')"
                :units="activeMaster('UNIT')"
                :states="activeMaster('PROCESS_STATE')"
                :partners="counterparties"
                :can-add="canEditMaster"
                @release="selectRelease"
                @edit-line="markPaperLineEdited"
                @add="(kind) => openMaster({ kind, partnerType: taskPartnerType })"
                @product="fillProduct"
              />
              <SemiRequestFields
                v-else-if="draft.kind === 'REQUEST'"
                v-model="draft"
                :disabled="saving || !!frozen"
                :products="activeMaster('PRODUCT')"
                :units="activeMaster('UNIT')"
                :states="activeMaster('PROCESS_STATE')"
                :partners="counterparties"
                :departments="activeMaster('PARTNER', ['SOURCE_DEPT'])"
                :can-add="canEditMaster"
                @edit-line="markPaperLineEdited"
                @product="fillProduct"
                @add="(kind) => openMaster({ kind, partnerType: taskPartnerType })"
                @add-department="
                  openMaster({ kind: 'PARTNER', target: 'requesting_department', partnerType: 'SOURCE_DEPT' })
                "
              />
              <template v-else-if="stockControlForm">
                <p v-if="draft.kind === 'DEFECT_SCRAP' && !data?.permissions.correct" class="fabric-message">
                  申请报废：提交不改变实物，主管核准后才按本次批准数量扣库存。原批移动后须重新核对。
                </p>
                <div v-if="selectedBatch" class="operation-stock-card">
                  <strong>{{ semiBatchProduct(selectedBatch) }} · {{ selectedBatch.item_code }}</strong>
                  <span>{{
                    [
                      selectedBatch.process_state,
                      selectedBatch.production_no && '生产单 ' + selectedBatch.production_no,
                      selectedBatch.lot && '批号 ' + selectedBatch.lot,
                      selectedBatch.location_label || selectedBatch.location,
                      semiVoucher(selectedBatch.source_no) && '原凭证 ' + semiBatchSource(selectedBatch),
                    ]
                      .filter(Boolean)
                      .join(' · ')
                  }}</span>
                  <strong>结余 {{ displayQuantity(selectedBatch.quantity) }} {{ selectedBatch.unit }}</strong>
                </div>
                <SemiHoldNotice
                  v-if="selectedBatch && draft.kind === 'STOCK_RELEASE'"
                  :batch="selectedBatch"
                  :notices="documentsById"
                />
                <p v-if="draft.kind === 'STOCK_HOLD' || draft.kind === 'STOCK_RELEASE'" class="fabric-message">
                  {{
                    draft.kind === 'STOCK_RELEASE'
                      ? '只解除本仓位这一批的暂停，恢复原状态，库存数量不变。'
                      : '暂停后本批不可发料，调仓仍保留限制。'
                  }}请按 QC 或主管通知办理。
                </p>
                <fieldset :disabled="saving || !!frozen" class="warehouse-operation-fields">
                  <label
                    >业务日期<input v-model="draft.business_date" type="date" required aria-label="业务日期"
                  /></label>
                  <label
                    >{{
                      draft.kind === 'STOCK_HOLD' || draft.kind === 'STOCK_RELEASE'
                        ? '通知人 / QC 确认人（选填）'
                        : '确认人（选填）'
                    }}
                    <input v-model.trim="draft.responsible_person" maxlength="128" aria-label="确认人" />
                  </label>
                  <label v-if="draft.kind === 'DEFECT_TO_NORMAL' || draft.kind === 'DEFECT_SCRAP'"
                    >本次处置数量{{ entryUnit ? '（' + entryUnit + '）' : '' }}
                    <input
                      v-model.trim="draft.quantity"
                      required
                      inputmode="decimal"
                      maxlength="32"
                      aria-label="本次数量"
                    />
                  </label>
                  <label v-if="needsLocation"
                    >目标仓位<SemiLocationPicker
                      v-model="draft.location_id"
                      :locations="activeLocations"
                      :disabled="saving || !!frozen"
                  /></label>
                  <label v-if="heldAmountChanged && openingHold && selectedBatch" class="full"
                    ><span
                      ><input v-model="draft.confirmed" type="checkbox" required aria-label="核对最新受限数量" />
                      本批结余 {{ openingHold.quantity }} {{ selectedBatch.unit }} → {{ selectedBatch.quantity }}
                      {{ selectedBatch.unit }}，已核对最新数量和解除范围
                    </span></label
                  >
                  <label class="full"
                    >原因 / 依据<textarea
                      v-model.trim="draft.reason"
                      required
                      rows="2"
                      maxlength="1000"
                      aria-label="业务依据"
                    />
                  </label>
                </fieldset>
              </template>
              <template v-else>
                <p v-if="draft.kind === 'SEMI_RELEASE'" class="fabric-message">
                  按已有放产单登记计划。实际到仓时，另办实收并选择对应仓位。
                </p>
                <p
                  v-if="
                    borrowMode ||
                    supplementMode ||
                    draft.kind === 'PROCESS_REALLOCATE' ||
                    (!data?.permissions.correct &&
                      ['TASK', 'TASK_CLOSE', 'REQUEST_CLOSE', 'REWORK_CLOSE', 'CORRECTION'].includes(draft.kind))
                  "
                  class="fabric-message"
                >
                  此项只提交主管审批，不立即改库存或进度；请填原单依据和实际原因。
                </p>
                <p v-if="draft.kind === 'RELEASE_LINK'" class="fabric-message">
                  补挂后与原记录绑定不可撤销，请先核对无误再保存。期初补挂不补录首收，不改变实物。
                </p>
                <div v-if="draft.kind === 'PROCESS_RETURN'" class="fabric-message">
                  <p v-if="!actionSource">选原发出单后，按任务单位收产物，按原料单位填实际耗用。</p>
                  <p v-if="actionSource && processingTask(actionSource)">
                    任务 {{ semiVoucher(processingTask(actionSource)?.data.source_no) || '原加工任务' }} · 产出
                    {{ processingTask(actionSource)?.data.item_code }}
                    {{ processingTask(actionSource)?.data.item_name }} · 尚待回
                    {{ actionSource.task_pending_output_quantity || '0' }}
                    {{ processingTask(actionSource)?.data.unit }}；本发出待核销
                    {{ actionSource.input_pending_quantity || '0' }} {{ actionSource.data.unit }}
                  </p>
                </div>
                <div v-if="draft.kind === 'PROCESS_LATE_RETURN' && actionSource" class="operation-stock-card">
                  <strong
                    >{{ semiVoucher(actionSource.data.source_no) }} / {{ actionSource.data.source_line }} ·
                    {{ actionSource.data.item_code }} {{ semiDocumentProduct(actionSource) }}</strong
                  >
                  <span>{{ actionSource.data.counterparty }} · {{ actionSource.business_date }}</span>
                  <div>
                    <span
                      >计划 {{ actionSource.data.quantity }} {{ actionSource.data.unit }} · 已收
                      {{ actionSource.received_quantity || '0' }} {{ actionSource.data.unit }}</span
                    >
                    <strong>还可补回 {{ actionSource.settled_output_difference }} {{ actionSource.data.unit }}</strong>
                  </div>
                  <small>按实收增加库存，已有赔偿及加工费另行核对。</small>
                </div>
                <div v-if="correctionTarget?.kind === 'TASK_CLOSE'" class="fabric-message">
                  <p>
                    恢复加工任务
                    {{
                      semiVoucher(
                        correctionTarget.data.task_close_voucher ||
                          documentsById.get(correctionTarget.data.original_id)?.data.source_no,
                      ) || '原加工任务'
                    }}：{{ taskSettlement(correctionTarget) }}。只恢复原差异追收，仓内实物不变。
                  </p>
                  <p v-for="line in correctionTarget.data.settled_input_differences || []" :key="line.send_id">
                    {{ semiVoucher(line.source_no || documentsById.get(line.send_id)?.data.source_no) || '原发出凭证' }}
                    · {{ line.quantity }} {{ line.unit }}
                  </p>
                </div>
                <p v-else-if="correctionTarget?.kind === 'REQUEST_CLOSE'" class="fabric-message">
                  仅恢复原申请的未发余量，已发数和库存不变。
                </p>
                <div v-if="returnOriginal" class="operation-stock-card">
                  <strong
                    >{{
                      returnOriginal.kind === 'PROCESS_SEND'
                        ? '原加工发出：'
                        : returnOriginal.kind === 'PACK_SEND'
                          ? '原包装发出：'
                          : '原出库：'
                    }}{{ rowTitle(returnOriginal) }}</strong
                  ><span
                    >{{ returnOriginal.data.item_code || returnOriginal.batch_snapshot?.item_code }} ·
                    {{
                      returnOriginal.data.opening_carry
                        ? '期初承接 · 原单 ' + (returnOriginal.data.carry_source_date || '待核')
                        : returnOriginal.business_date
                    }}
                    ·
                    {{
                      returnOriginal.kind === 'PROCESS_SEND'
                        ? '加工方'
                        : returnOriginal.kind === 'PACK_SEND'
                          ? '包装交接方'
                          : '领用方'
                    }}：{{ returnOriginal.data.counterparty }}</span
                  ><small
                    >{{
                      semiVoucher(returnOriginal.data.source_no)
                        ? '原发纸单 ' + semiVoucher(returnOriginal.data.source_no)
                        : '出库登记 ' + semiPaperNumber(returnOriginal)
                    }}<template v-if="returnOriginal.data.source_line">
                      / 行 {{ returnOriginal.data.source_line }}</template
                    ><template
                      v-if="
                        returnOriginal.data.original_id &&
                        documentsById.get(returnOriginal.data.original_id)?.kind === 'REQUEST'
                      "
                    >
                      · 原申请
                      {{
                        semiVoucher(documentsById.get(returnOriginal.data.original_id)?.data.source_no) ||
                        '原申请号未记'
                      }}
                      / 行
                      {{ documentsById.get(returnOriginal.data.original_id)?.data.source_line || '未记录' }}</template
                    ><template v-else-if="returnOriginal.kind === 'ISSUE' && !returnOriginal.data.original_id">
                      · 未关联申请</template
                    ></small
                  >
                  <div>
                    <span
                      >实发 {{ displayQuantity(returnOriginal.data.quantity) }} {{ returnOriginal.data.unit
                      }}<template v-if="returnOriginal.kind === 'PROCESS_SEND'">
                        · 实耗 {{ displayQuantity(returnOriginal.consumed_quantity || '0') }}
                        {{ returnOriginal.data.unit }}</template
                      ><template v-else-if="returnOriginal.kind === 'PACK_SEND'">
                        · 已签 {{ displayQuantity(returnOriginal.received_quantity || '0') }}
                        {{ returnOriginal.data.unit }}</template
                      >
                      · {{ returnOriginal.kind === 'PACK_SEND' ? '未签退回' : '已退' }}
                      {{
                        displayQuantity(
                          (returnOriginal.kind === 'PROCESS_SEND'
                            ? returnOriginal.raw_returned_quantity
                            : returnOriginal.returned_quantity) || '0',
                        )
                      }}
                      {{ returnOriginal.data.unit }}</span
                    ><strong
                      >可退 {{ displayQuantity(returnDue) }}
                      {{ returnOriginal.data.unit || returnOriginal.batch_snapshot?.unit }}</strong
                    >
                  </div>
                </div>
                <div v-if="selectedBatch && !issuing" class="operation-stock-card" role="group" aria-label="已选批次">
                  <strong>{{ semiBatchProduct(selectedBatch) }} · {{ selectedBatch.item_code }}</strong>
                  <span>{{
                    [
                      selectedBatch.process_state,
                      selectedBatch.production_no && '生产单 ' + selectedBatch.production_no,
                      selectedBatch.lot && '批号 ' + selectedBatch.lot,
                      semiBatchSource(selectedBatch),
                    ]
                      .filter(Boolean)
                      .join(' · ')
                  }}</span>
                  <div>
                    <span
                      >当前仓位 {{ selectedBatch.location_label || selectedBatch.location }}
                      <b v-if="!selectedBatch.location_verified">（待核实）</b></span
                    >
                    <strong v-if="draft.kind === 'REWORK_SEND'"
                      >最多可送修 {{ displayQuantity(selectedBatch.rework_available_quantity) }}
                      {{ selectedBatch.unit }}</strong
                    >
                    <strong v-else-if="['PACK_SEND', 'PROCESS_SEND'].includes(draft.kind)"
                      >可发 {{ displayQuantity(selectedBatch.available_quantity) }} {{ selectedBatch.unit }}</strong
                    >
                    <strong v-else>结余 {{ displayQuantity(selectedBatch.quantity) }} {{ selectedBatch.unit }}</strong>
                  </div>
                </div>

                <p v-if="draft.kind === 'LOCATION_BIND'" class="fabric-message">
                  核实旧记录的实际存放位置，只关联正式仓位，不增加或扣减库存。实物已经移动的情况需另行登记调仓。
                </p>
                <div
                  v-if="
                    actionSource &&
                    draft.kind !== 'REQUEST_CLOSE' &&
                    (lightClose || ['DEFECT_RETURN', 'REWORK_RETURN', 'RELEASE_LINK'].includes(draft.kind))
                  "
                  class="operation-stock-card"
                >
                  <template v-if="draft.kind === 'TASK_CLOSE'"
                    ><strong
                      >{{ semiVoucher(actionSource.data.source_no) }} / {{ actionSource.data.source_line }} ·
                      {{ semiDocumentProduct(actionSource) }}</strong
                    >
                    <span>{{ actionSource.data.counterparty }}</span>
                    <small
                      >计划产出 {{ actionSource.data.quantity }} {{ actionSource.data.unit }} · 已入库
                      {{ actionSource.received_quantity || '0' }} {{ actionSource.data.unit }}</small
                    ></template
                  >
                  <template v-else
                    ><strong>{{ semiDocumentTitle(actionSource) }}</strong
                    ><span>{{ actionSource.data.counterparty }}</span></template
                  >
                  <small v-if="draft.kind === 'DEFECT_RETURN'"
                    >已签收 {{ displayQuantity(actionSource.received_quantity) }} {{ actionSource.data.unit
                    }}<template v-if="Number(actionSource.defect_returned_quantity)">
                      · 已退不良 {{ actionSource.defect_returned_quantity }} {{ actionSource.data.unit }}</template
                    >
                    · 可退不良 {{ signedDefectAllowance(actionSource) }} {{ actionSource.data.unit }} ·
                    本次进不良库存，待签不变</small
                  >
                  <small v-if="draft.kind === 'REWORK_RETURN' || draft.kind === 'REWORK_CLOSE'"
                    >待处理 {{ pendingHandoffQuantity(actionSource) || '0' }} {{ actionSource.data.unit }}</small
                  >
                </div>
                <fieldset :disabled="saving || !!frozen" class="warehouse-operation-fields">
                  <label
                    v-if="
                      draft.kind === 'RELEASE_LINK' ||
                      ((draft.kind === 'RECEIPT' || standaloneDefect) &&
                        !orderScope &&
                        (releases.length || draft.release_id))
                    "
                    class="full"
                  >
                    {{ draft.kind === 'RELEASE_LINK' ? '补挂放产明细' : '关联放产明细（选填）' }}
                    <select
                      v-model="draft.release_id"
                      aria-label="关联放产明细"
                      :required="draft.kind === 'RELEASE_LINK'"
                      @change="selectRelease"
                    >
                      <option value="">
                        {{ draft.kind === 'RELEASE_LINK' ? '请选择匹配的放产明细' : '放产待核对' }}
                      </option>
                      <option v-for="row in linkReleaseChoices" :key="row.id" :value="row.id">
                        {{ row.data.item_code }} · {{ row.data.item_name }} · {{ row.data.process_state }} ·
                        {{ row.data.unit }} · {{ row.data.production_no }} · {{ row.data.part }} ·
                        {{ row.data.label_code || '无布标' }} · {{ semiVoucher(row.data.source_no) || '原放产单' }} /
                        {{ row.data.source_line }}
                      </option>
                    </select>
                  </label>
                  <p v-if="draft.kind === 'RELEASE_LINK' && !linkReleaseChoices.length" class="full" role="status">
                    没有可补挂的未锁账放产明细。请核对日期、产品规格、原单位、部位及期初原表。
                  </p>
                  <div
                    v-if="linkedRelease || (orderScope && progressRelease)"
                    class="full issue-readback"
                    role="group"
                    aria-label="已关联放产明细"
                  >
                    <small>已关联放产明细</small>
                    <p>
                      {{ (linkedRelease || progressRelease)?.data.production_no }} ·
                      {{ (linkedRelease || progressRelease)?.data.part }} ·
                      {{ (linkedRelease || progressRelease)?.data.label_code || '无布标' }}
                    </p>
                    <small v-if="linkedReceipt && linkedRelease"
                      >{{ linkedRelease.data.item_code }} · {{ linkedRelease.data.item_name }} ·
                      {{ linkedRelease.data.process_state }} · 收料单位 {{ linkedRelease.data.unit }}</small
                    >
                    <small
                      >{{ semiVoucher((linkedRelease || progressRelease)?.data.source_no) || '原放产单' }} /
                      {{ (linkedRelease || progressRelease)?.data.source_line }}</small
                    >
                  </div>
                  <p v-if="releaseUnavailable" class="full fabric-error" role="alert">
                    所选放产明细已冲销或无法办理，请重新核对来源。
                  </p>
                  <label class="entry-date"
                    >{{
                      draft.kind === 'SEMI_RELEASE'
                        ? '放产日期'
                        : draft.kind === 'CORRECTION'
                          ? '冲销日期'
                          : '业务日期'
                    }}<input v-model="draft.business_date" type="date" required aria-label="业务日期"
                  /></label>
                  <label v-if="draft.kind === 'SEMI_RELEASE'"
                    >放产来源单号<input
                      v-model.trim="draft.source_no"
                      required
                      maxlength="128"
                      aria-label="来源单号"
                      placeholder="填写已有放产单号"
                  /></label>

                  <label
                    v-else-if="
                      !lightClose &&
                      draft.kind !== 'CORRECTION' &&
                      !['RELEASE_LINK', 'PROCESS_REALLOCATE'].includes(draft.kind)
                    "
                    >{{
                      standaloneDefect
                        ? '纸单号 / MA号'
                        : draft.kind === 'REWORK_SEND'
                          ? '送修凭证号（选填）'
                          : `来源单号 / 手工凭证号${needsItem || zeroProcessingSupplement || draft.kind === 'PROCESS_LATE_RETURN' ? '（必填）' : '（选填）'}`
                    }}<input
                      v-model.trim="draft.source_no"
                      :required="needsItem || zeroProcessingSupplement || draft.kind === 'PROCESS_LATE_RETURN'"
                      maxlength="128"
                      aria-label="来源单号"
                      :placeholder="
                        linkedReceipt
                          ? '填写本次收货凭证号'
                          : draft.kind === 'PROCESS_LATE_RETURN' || zeroProcessingSupplement
                            ? '填写本次补回凭证号'
                            : needsItem
                              ? '保留原单编号，手工单可自行编号'
                              : '有外部凭证时填写'
                      "
                  /></label>

                  <template v-if="needsItem">
                    <label v-if="paperLineKinds.includes(draft.kind)"
                      >纸单行号<input
                        v-model.trim="draft.source_line"
                        required
                        maxlength="128"
                        :aria-label="'纸单行号'"
                        @input="markPaperLineEdited"
                    /></label>

                    <template v-if="draft.kind === 'SEMI_RELEASE'">
                      <label
                        >生产单号<input
                          v-model.trim="draft.production_no"
                          required
                          maxlength="128"
                          aria-label="生产放产单号"
                      /></label>
                      <label
                        >部位<input v-model.trim="draft.part" required maxlength="128" placeholder="如头、身体、衣服"
                      /></label>
                    </template>
                    <template v-if="!linkedReceipt">
                      <SemiMasterChoice
                        v-model="draft.item_code"
                        label="产品编码"
                        accessible-label="物料产品编码"
                        :options="activeMaster('PRODUCT')"
                        by-code
                        required
                        :can-add="canEditMaster"
                        @add="openMaster({ kind: 'PRODUCT' })"
                        @picked="fillProduct"
                      />

                      <label
                        >名称规格<input v-model.trim="draft.item_name" required maxlength="255" aria-label="名称规格"
                      /></label>

                      <SemiMasterChoice
                        v-model="draft.unit"
                        label="原单位"
                        :options="activeMaster('UNIT')"
                        required
                        :maxlength="32"
                        :can-add="canEditMaster"
                        @add="openMaster({ kind: 'UNIT' })"
                      />
                      <SemiMasterChoice
                        v-model="draft.process_state"
                        :label="draft.kind === 'SEMI_RELEASE' ? '计划实收状态' : '加工状态'"
                        accessible-label="加工状态"
                        :options="activeMaster('PROCESS_STATE')"
                        required
                        :maxlength="64"
                        :can-add="canEditMaster"
                        @add="openMaster({ kind: 'PROCESS_STATE' })"
                      />
                    </template>
                    <SemiMasterChoice
                      v-if="draft.kind !== 'SEMI_RELEASE'"
                      v-model="draft.counterparty"
                      :label="standaloneDefect ? '退回方' : '来源单位'"
                      accessible-label="往来单位"
                      required
                      :maxlength="255"
                      :options="counterparties"
                      :can-add="canEditMaster"
                      @add="openMaster({ kind: 'PARTNER', partnerType: taskPartnerType })"
                    />

                    <label v-if="draft.kind !== 'SEMI_RELEASE' && !draft.release_id"
                      >生产 / 放产单号（选填）<input
                        v-model.trim="draft.production_no"
                        maxlength="128"
                        aria-label="生产放产单号"
                    /></label>
                  </template>
                  <div v-if="fixedIssueRequest" class="full issue-readback" role="group" aria-label="已关联领料申请">
                    <label class="semi-f3-check" v-if="linkedIssueRequest?.data.production_no"
                      ><input
                        type="checkbox"
                        v-model="borrowMode"
                        @change="resetMaterialSelection"
                      />其他明确生产单同料借用（须主管批准，不直接出库）</label
                    >
                    <small>已关联领料申请</small>
                    <p v-if="linkedIssueRequest">{{ issueRequestLabels.get(linkedIssueRequest.id) }}</p>
                    <small v-if="linkedIssueRequest?.data.requesting_department"
                      >来单部门 {{ linkedIssueRequest.data.requesting_department }} · 实际领用方
                      {{ linkedIssueRequest.data.counterparty }}</small
                    ><small v-if="linkedIssueRequest"
                      >本单待发
                      {{
                        displayQuantity(remaining(linkedIssueRequest.data.quantity, linkedIssueRequest.issued_quantity))
                      }}
                      {{ linkedIssueRequest.data.unit }}</small
                    >
                    <p v-else role="status">该申请已无待发余量或已不可办理，请核对原单。</p>
                    <p v-if="borrowWindow && linkedIssueRequest" role="status">
                      {{ borrowHint(borrowWindow, linkedIssueRequest.data.unit) }}
                    </p>
                  </div>
                  <div
                    v-else-if="draft.kind === 'CORRECTION' || draft.kind === 'REQUEST_CLOSE'"
                    class="issue-readback"
                    :class="{ full: draft.kind !== 'CORRECTION' }"
                    role="group"
                    aria-label="锁定的关联原单"
                  >
                    <small
                      >关联原单 · 本次已锁定<template v-if="correctionTarget">
                        · {{ semiOperationLabel(correctionTarget.kind).replace(/^登记/, '') }}</template
                      ></small
                    >
                    <strong
                      >{{ semiVoucher((correctionTarget || actionSource)?.data.source_no) || '未填凭证号' }}
                      {{
                        (correctionTarget || actionSource)?.data.source_line
                          ? '/ ' + (correctionTarget || actionSource)?.data.source_line
                          : ''
                      }}</strong
                    >
                    <p>
                      {{
                        [
                          (correctionTarget || actionSource)?.business_date,
                          correctionTarget
                            ? semiDocumentProduct(correctionTarget)
                            : actionSource && semiDocumentProduct(actionSource),
                          correctionTarget && semiDocumentAmount(correctionTarget),
                          (correctionTarget || actionSource)?.data.counterparty,
                        ]
                          .filter(Boolean)
                          .join(' · ')
                      }}
                    </p>
                    <p v-if="draft.kind === 'CORRECTION' && lineToReverse" class="correction-scope">
                      仅冲销{{ lineToReverse }}，同趟其他行不变。
                    </p>
                    <p v-if="draft.kind === 'REQUEST_CLOSE' && actionSource">
                      申请 {{ actionSource.data.quantity }} {{ actionSource.data.unit }} · 已发
                      {{ actionSource.issued_quantity || 0 }} {{ actionSource.data.unit }} · 本次关闭
                      {{ draft.quantity }} {{ actionSource.data.unit }}
                    </p>
                  </div>
                  <div
                    v-else-if="fixedOriginal"
                    class="full"
                    v-show="
                      !returnOriginal &&
                      !lightClose &&
                      !['DEFECT_RETURN', 'REWORK_RETURN', 'PROCESS_LATE_RETURN', 'RELEASE_LINK'].includes(draft.kind)
                    "
                  >
                    <p v-if="actionSource" class="issue-readback">
                      {{ semiDocumentTitle(actionSource) }} · {{ actionSource.data.item_code }} ·
                      {{ actionSource.data.counterparty }} · {{ actionSource.business_date }}
                    </p>
                    <p v-else role="alert">关联原单已变化，请刷新后核对。</p>
                  </div>
                  <label v-else-if="referenceKinds(draft.kind, warehouse).length" class="full">
                    {{ draft.kind === 'ISSUE' ? '原领料申请（按申请发料）' : '关联原单' }}
                    <select
                      v-model="draft.original_id"
                      :disabled="!!orderScope"
                      :required="draft.kind !== 'ISSUE'"
                      aria-label="关联原单"
                      @change="selectOriginal"
                    >
                      <option value="">{{ referencePlaceholder(draft.kind) }}</option>
                      <option v-for="row in originalOptions" :key="row.id" :value="row.id">
                        <template v-if="issuing">{{ issueRequestLabels.get(row.id) }}</template>
                        <template v-else
                          >{{ semiDocumentTitle(row) }} · {{ row.data.item_code }} ·
                          {{ row.data.source_line ? '行 ' + row.data.source_line : semiPaperNumber(row)
                          }}<template v-if="draft.kind === 'RETURN' && row.kind === 'ISSUE'">
                            · 可退 {{ remaining(row.data.quantity, row.returned_quantity) }}
                            {{ row.data.unit }}</template
                          >
                          · {{ documentProgress(row) }}</template
                        >
                      </option>
                    </select>
                    <small v-if="linkedIssueRequest"
                      >本单待发
                      {{
                        displayQuantity(remaining(linkedIssueRequest.data.quantity, linkedIssueRequest.issued_quantity))
                      }}
                      {{ linkedIssueRequest.data.unit }}</small
                    >
                    <small v-else-if="issuing" role="status"
                      >直接出库只扣库存，不扣任何申请待发。<template v-if="originalOptions.length">
                        当前有
                        {{ originalOptions.length }} 笔可核对的申请；如按申请发料，请先选原申请（不自动猜）。</template
                      ></small
                    >
                  </label>
                  <label
                    v-if="draft.kind === 'PROCESS_SEND' && !fixedTask && selectedTask?.data.task_origin === 'EXTERNAL'"
                    class="full semi-f3-check"
                    ><input type="checkbox" v-model="supplementMode" @change="resetMaterialSelection" /><span
                      >损坏补料申请（主管批准后实发，计划产出不变）</span
                    ></label
                  ><label v-if="draft.kind === 'PROCESS_SEND'" class="full"
                    >本轮加工任务<select
                      v-model="draft.task_id"
                      required
                      :disabled="fixedTask"
                      aria-label="本轮加工任务"
                      @change="selectProcessingTask"
                    >
                      <option value="">请选择任务</option>
                      <option v-for="row in tasks" :key="row.id" :value="row.id">
                        {{ semiVoucher(row.data.source_no) || row.business_date }} · {{ row.data.item_name }} ·
                        {{ row.data.process_state }} · {{ row.data.counterparty }}
                      </option>
                    </select></label
                  >
                  <div v-if="draft.kind === 'PROCESS_SEND' && selectedTask" class="full issue-readback" role="status">
                    <p v-if="processingSource">
                      {{ processingSource.data.item_code }} · {{ processingSource.data.item_name }} ·
                      {{ processingSource.data.process_state }} · {{ processingSource.data.unit }} · 原放产
                      {{ semiVoucher(processingSource.data.source_no) }} / {{ processingSource.data.source_line }} ·
                      {{ processingSource.data.production_no }} / {{ processingSource.data.part }} /
                      {{ processingSource.data.label_code || '无布标' }}
                    </p>
                    <p v-else>本任务未关联有效原料放产明细；请核对原任务，不从其他生产单借料。</p>
                    <p>
                      计划产出 {{ selectedTask.data.item_name }} {{ selectedTask.data.quantity }}
                      {{ selectedTask.data.unit }}
                    </p>
                    <template v-if="externalTask">
                      <p v-for="p in externalPlans" :key="JSON.stringify([p.item_code, p.process_state, p.unit])">
                        原料 {{ p.item_code }} · {{ p.process_state }} · 计划 {{ p.quantity }} {{ p.unit }} ·
                        <strong>还可发 {{ p.remaining }} {{ p.unit }}</strong>
                      </p>
                      <p v-if="ordinaryPlanExhausted">原料已按计划发完。损坏补料请从原单申请。</p>
                      <p v-else-if="!externalPlans.length">请先核对原委外任务的计划投入。</p>
                    </template>
                    <template v-if="!selectableBatches.length && !ordinaryPlanExhausted">
                      <p v-if="processingOpeningCandidates.length">
                        已有与原放产身份相符的期初原批尚未补挂；核对真实原凭证、同生产单、部位、布标及日期后，先补挂再回任务发料，库存不重入。
                      </p>
                      <p v-for="r in processingOpeningCandidates" :key="r.id">
                        <RouterLink
                          :to="{
                            path: WAREHOUSE_HOME + '/semi-finished-warehouse/inventory',
                            query: { factory: WAREHOUSE_FACTORY, view: 'movements', record: r.id },
                          }"
                          >核对期初原单 {{ semiVoucher(r.data.source_no) }} / {{ r.data.source_line }} ↗</RouterLink
                        >
                      </p>
                      <p v-if="processingRelatedStock.length">
                        原放产有关联库存，但当前没有合规可发原料：核对计划投入物料、工序、单位、仓位、暂停／不良及可发数量；产物不能替代原料。
                      </p>
                      <p v-if="!processingRelatedStock.length && !processingOpeningCandidates.length">
                        未找到本任务原料放产明细的在库批次；核对原料放产、入库或期初原件，其他原单不能替代。已批错原单按既有流程核对，不在此改挂。
                      </p>
                      <RouterLink
                        :to="{
                          path: WAREHOUSE_HOME + '/semi-finished-warehouse/inventory',
                          query: { factory: WAREHOUSE_FACTORY, view: 'stock' },
                        }"
                        >查看库存台账 ↗</RouterLink
                      >
                      <span> · </span
                      ><RouterLink
                        :to="{
                          path: WAREHOUSE_HOME + '/semi-finished-warehouse/receipts',
                          query: { factory: WAREHOUSE_FACTORY, view: 'pending', receipt_progress: 'all' },
                        }"
                        >核对原料放产 ↗</RouterLink
                      >
                    </template>

                    <p v-if="fixedBatch && draft.batch_id && !selectableBatches.some((b) => b.id === draft?.batch_id)">
                      当前原选批次不可用于本任务，请返回核对原料及计划。
                    </p>
                  </div>
                  <div v-if="issueReadback" class="full issue-readback" role="group" aria-label="出库批次">
                    <small>出库批次</small>
                    <p>
                      {{
                        issueBatchLabels.get(issueReadback.id) ||
                        [issueReadback.item_code, issueReadback.item_name, issueReadback.location].join(' · ')
                      }}
                    </p>
                  </div>
                  <p v-else-if="needsBatch && fixedBatch && !selectedBatch" role="alert">
                    原批次已变化，请关闭后重新选择。
                  </p>
                  <label v-else-if="needsBatch && !fixedBatch" class="full">
                    {{ draft.kind === 'TRANSFER' ? '来源批次 / 仓位' : issuing ? '出库批次' : '出入库批次' }}
                    <select v-model="draft.batch_id" required aria-label="实际批次" @change="selectProcessingBatch">
                      <option value="">{{ fixedIssueRequest ? '请选择实际出库的批次' : '请选择批次' }}</option>
                      <option v-for="row in selectableBatches" :key="row.id" :value="row.id">
                        <template v-if="issuing">{{ issueBatchLabels.get(row.id) }}</template>
                        <template v-else
                          >{{ row.item_code }} · {{ semiBatchProduct(row) }} · {{ row.process_state }} ·
                          {{ row.location_label || row.location
                          }}<template v-if="row.lot"> · 批号 {{ row.lot }}</template> · 结余
                          {{ displayQuantity(row.quantity) }} {{ row.unit }} ·
                          {{ semiBatchSource(row) || row.received_on }}</template
                        >
                      </option>
                    </select>
                    <small v-if="linkedIssueRequest && !selectableBatches.length" role="status"
                      >该申请暂无匹配的可出库批次。请核对生产单、品名规格、部位、加工状态和单位。</small
                    >
                  </label>
                  <label
                    v-if="
                      !lightClose &&
                      ![
                        'QUALITY',
                        'CORRECTION',
                        'LOCATION_BIND',
                        'REQUEST_CLOSE',
                        'RELEASE_LINK',
                        'PROCESS_REALLOCATE',
                      ].includes(draft.kind)
                    "
                    >{{
                      draft.kind === 'SEMI_RELEASE'
                        ? '计划实收数量'
                        : draft.kind === 'PROCESS_RETURN'
                          ? '本次实际产出数量'
                          : draft.kind === 'REWORK_RETURN'
                            ? '本次回仓数量'
                            : draft.kind === 'REWORK_SEND'
                              ? '送修数量'
                              : '本次实际数量'
                    }}{{ entryUnit ? '（' + entryUnit + '）' : ''
                    }}<input
                      v-model.trim="draft.quantity"
                      required
                      inputmode="decimal"
                      aria-label="本次数量"
                      :placeholder="draft.kind === 'SEMI_RELEASE' ? '按放产单填写' : '请按本次实物填写'"
                  /></label>
                  <div v-if="draft.kind === 'PROCESS_REALLOCATE'" class="full">
                    <p>
                      产出 {{ actionSource?.data.quantity }}
                      {{ actionSource?.data.unit }} 不变。仅改原料投入核销分摊，须主管审批。
                    </p>
                    <div v-for="(a, i) in draft.processing_allocations" :key="a.send_id">
                      <small
                        >原发 {{ semiVoucher(documentsById.get(a.send_id)?.data.source_no) || '未填凭证号' }}
                        {{ documentsById.get(a.send_id)?.data.source_line || '' }} ·
                        {{ documentsById.get(a.send_id)?.data.item_name }}
                        {{ documentsById.get(a.send_id)?.batch_snapshot?.lot }} · 原核销
                        {{ actionSource?.data.processing_allocations?.[i]?.consumed_quantity }}
                        {{ documentsById.get(a.send_id)?.data.unit }} · 产出 {{ a.output_quantity }}
                        {{ actionSource?.data.unit }}</small
                      ><label
                        >调整后实际耗用（最多
                        {{
                          allocationLimit(
                            documentsById.get(a.send_id),
                            actionSource?.data.processing_allocations?.[i]?.consumed_quantity || '0',
                          )
                        }}
                        {{ documentsById.get(a.send_id)?.data.unit }}）<input
                          v-model.trim="a.consumed_quantity"
                          required
                          inputmode="decimal"
                      /></label>
                    </div>
                  </div>
                  <label v-if="draft.kind === 'PROCESS_RETURN'"
                    >本次核销发出量{{ actionSource ? '（' + actionSource.data.unit + '）' : ''
                    }}<input
                      v-model.trim="draft.consumed_quantity"
                      required
                      inputmode="decimal"
                      aria-label="核销发出量"
                    /><small v-if="zeroProcessingSupplement">本次只收欠回产物，不再耗用原料。</small></label
                  >
                  <SemiMasterChoice
                    v-if="draft.kind === 'ISSUE' && !draft.original_id"
                    v-model="draft.counterparty"
                    label="领用方"
                    required
                    :maxlength="255"
                    :options="counterparties"
                    :can-add="canEditMaster"
                    @add="openMaster({ kind: 'PARTNER', partnerType: taskPartnerType })"
                  />
                  <label v-else-if="draft.kind === 'ISSUE'"
                    >领用部门 / 领用方<input
                      v-model.trim="draft.counterparty"
                      required
                      maxlength="255"
                      aria-label="领用方"
                      :readonly="!!draft.original_id"
                      :placeholder="'例如包装部门或加工车间'"
                  /></label>
                  <label v-if="draft.kind === 'ISSUE'"
                    >领用用途（选填）<input v-model.trim="draft.purpose" maxlength="255" aria-label="领用用途"
                  /></label>
                  <SemiMasterChoice
                    v-if="draft.kind === 'PACK_SEND'"
                    v-model="draft.counterparty"
                    label="包装接收部门"
                    required
                    :maxlength="255"
                    :options="counterparties"
                    :can-add="canEditMaster"
                    @add="openMaster({ kind: 'PARTNER', partnerType: 'PACKAGING' })"
                  />
                  <template v-if="draft.kind === 'REWORK_SEND'">
                    <SemiMasterChoice
                      v-model="draft.counterparty"
                      label="承修方"
                      distinguish
                      :selected-id="draft.semi_processor_id"
                      @picked="setRepairer"
                      required
                      :maxlength="255"
                      :options="activeMaster('PARTNER', processorTypes)"
                      :can-add="canEditMaster"
                      @add="openMaster({ kind: 'PARTNER', partnerType: 'EXTERNAL_PROCESSOR' })"
                    />
                    <label
                      >送修原因（选填）<select v-model="draft.purpose" aria-label="送修原因">
                        <option value="">请选择</option>
                        <option>缝制不良</option>
                        <option>尺寸或外观不符</option>
                        <option>破损</option>
                        <option>返工调整</option>
                        <option>其他</option>
                      </select></label
                    >
                    <label>预计回期（选填）<input v-model="draft.due_date" type="date" aria-label="预计回期" /></label>
                    <p v-if="draft.counterparty && !draft.semi_processor_id" class="full" role="status">
                      请核实承修方。未能匹配加工厂的送修只记实物，费用需另核。
                    </p>
                  </template>
                  <details v-if="draft.kind === 'SEMI_RELEASE'" class="full semi-release-optional">
                    <summary>
                      放产补充资料（选填）{{
                        draft.label_code ||
                        draft.source_department ||
                        draft.contract_no ||
                        draft.style_no ||
                        draft.processor_name ||
                        draft.due_date ||
                        draft.semi_customer ||
                        draft.semi_price_reference
                          ? ' · 已填写'
                          : ''
                      }}
                    </summary>
                    <div class="warehouse-operation-fields">
                      <label>布标日期码（选填）<input v-model.trim="draft.label_code" maxlength="128" /></label>
                      <SemiMasterChoice
                        v-model="draft.source_department"
                        label="来单部门"
                        :options="activeMaster('PARTNER', ['SOURCE_DEPT'])"
                        :can-add="canEditMaster"
                        @add="openMaster({ kind: 'PARTNER', target: 'source_department', partnerType: 'SOURCE_DEPT' })"
                      />
                      <label
                        >合同号（选填）<input v-model.trim="draft.contract_no" maxlength="128" aria-label="合同号"
                      /></label>
                      <label
                        >货号 / 款号（选填）<input
                          v-model.trim="draft.style_no"
                          maxlength="128"
                          aria-label="货号 / 款号"
                      /></label>
                      <SemiMasterChoice
                        v-model="draft.processor_name"
                        label="默认加工厂"
                        :maxlength="255"
                        :options="activeMaster('PARTNER', processorTypes)"
                        :can-add="canEditMaster"
                        @add="
                          openMaster({ kind: 'PARTNER', target: 'processor_name', partnerType: 'EXTERNAL_PROCESSOR' })
                        "
                      /><label
                        >应收日期（选填）<input v-model="draft.due_date" type="date" aria-label="要求回货日期" /></label
                      ><label>客户依据编号（选填）<input v-model.trim="draft.semi_customer" /></label
                      ><label>计价依据编号（选填，非价格）<input v-model.trim="draft.semi_price_reference" /></label>
                    </div>
                  </details>
                  <label v-if="draft.kind === 'REWORK_RETURN'"
                    >回仓结果<select v-model="draft.batch_bucket" aria-label="回仓结果">
                      <option :value="undefined">修好回仓</option>
                      <option value="DEFECT_PENDING">仍不良，回待处理区</option>
                    </select></label
                  >
                  <template v-if="needsLocation"
                    ><label
                      >{{
                        draft.kind === 'LOCATION_BIND'
                          ? '实际所在仓位'
                          : draft.kind === 'TRANSFER'
                            ? '调入仓位'
                            : draft.kind === 'RETURN'
                              ? '退回仓位'
                              : '入库仓位'
                      }}<SemiLocationPicker
                        :disabled="saving || !!frozen"
                        v-model="draft.location_id"
                        :locations="destinationLocations"
                        :empty-message="
                          draft.kind === 'TRANSFER' ? '暂无其他启用仓位，请先在基础资料新增或启用仓位' : undefined
                        " /></label
                    ><label
                      v-if="
                        ['RECEIPT', 'PROCESS_RETURN', 'PROCESS_LATE_RETURN', 'DEFECT_RETURN', 'REWORK_RETURN'].includes(
                          draft.kind,
                        )
                      "
                      >批号{{ standaloneDefect ? '' : '（选填）'
                      }}<input
                        v-model.trim="draft.lot"
                        :required="standaloneDefect"
                        maxlength="128"
                        :aria-label="'批号'" /></label
                  ></template>
                  <SemiReceiptPacks
                    v-if="semiPackingState"
                    :model-value="draft.receipt_packs || []"
                    :confirmed="!!draft.confirmed_pack_difference"
                    v-model:actual="draft.quantity"
                    :disabled="saving || !!frozen"
                    :unit="entryUnit"
                    @update:model-value="draft.receipt_packs = $event"
                    @update:confirmed="draft.confirmed_pack_difference = $event"
                  />
                  <p v-if="repairNeedsFee" class="full semi-fee-note">回仓后可沿本单核对返修费，未核价前保留待核。</p>
                  <label v-if="standaloneDefect" class="full"
                    >业务归属（选填）<input
                      v-model.trim="draft.business_note"
                      maxlength="500"
                      aria-label="业务归属"
                      placeholder="如 A/B 排期、客供料或余料"
                  /></label>
                  <template
                    v-if="actionSource?.kind === 'PACK_SEND' && ['RETURN', 'DEFECT_RETURN'].includes(draft.kind)"
                  >
                    <label v-if="packNotices.length"
                      >原包装退料预告（有据选填）<select v-model="draft.pack_return_notice_id">
                        <option value="">按原纸单实收，不指定预告</option>
                        <option v-for="n in packNotices" :key="n.id" :value="n.id">
                          {{ n.data.source_no }} / {{ n.data.source_line }} · 待实退
                          {{ remaining(n.data.quantity, n.actual_returned) }} {{ n.data.unit }}
                        </option>
                      </select></label
                    >
                    <label v-if="draft.kind === 'DEFECT_RETURN' && packSigns.length"
                      >关联包装签次（有据选填）<select v-model="draft.pack_sign_id">
                        <option value="">按原交接总量核对，不猜签次</option>
                        <option v-for="n in packSigns" :key="n.id" :value="n.id">
                          {{ n.data.source_no }} / {{ n.data.source_line }} · {{ n.business_date }} · 可退
                          {{ n.available }} {{ n.data.unit }}
                        </option>
                      </select></label
                    >
                  </template>

                  <SemiCorrectionCheck
                    v-if="correctionCheck && !draftLock && !semiRereadRequired"
                    :result="correctionCheck"
                    :busy="actionContextLoading || semiRereading || saving"
                    @view="openBlockingVoucher"
                    @retry="retryCorrection"
                    @reread="rereadSemiOriginal"
                  />
                  <label
                    v-if="
                      (draft.kind !== 'RELEASE_LINK' || actionSource?.kind === 'OPENING') &&
                      (correctionCheck?.status !== 'blocked' || draft.reason)
                    "
                    class="full"
                    >{{
                      draft.kind === 'REQUEST_CLOSE'
                        ? '关闭未发余量原因（必填）'
                        : lightClose
                          ? '结案原因'
                          : draft.kind === 'RELEASE_LINK'
                            ? '原表核对依据（必填）'
                            : draft.kind === 'LOCATION_BIND'
                              ? '仓位核对依据（必填）'
                              : draft.kind === 'CORRECTION'
                                ? '冲销原因（必填）'
                                : borrowMode ||
                                    supplementMode ||
                                    ['PROCESS_REALLOCATE', 'PROCESS_LATE_RETURN'].includes(draft.kind)
                                  ? '原单依据 / 实际原因（必填）'
                                  : ['REWORK_SEND', 'REWORK_RETURN', 'RETURN'].includes(draft.kind)
                                    ? '备注（选填）'
                                    : '业务依据 / 差异原因 / 备注（选填）'
                    }}<textarea
                      v-model.trim="draft.reason"
                      :disabled="checkBlocked || (!!draftLock && draft.kind === 'CORRECTION')"
                      :required="
                        borrowMode ||
                        supplementMode ||
                        ['PROCESS_REALLOCATE', 'PROCESS_LATE_RETURN'].includes(draft.kind) ||
                        lightClose ||
                        (draft.kind === 'RELEASE_LINK' && actionSource?.kind === 'OPENING') ||
                        ['CORRECTION', 'LOCATION_BIND', 'REQUEST_CLOSE'].includes(draft.kind)
                      "
                      maxlength="1000"
                      :rows="
                        lightClose || undoClosure || ['REWORK_SEND', 'REWORK_RETURN', 'RETURN'].includes(draft.kind)
                          ? 2
                          : 3
                      "
                      aria-label="业务依据"
                      :placeholder="
                        draft.kind === 'REQUEST_CLOSE'
                          ? '如领用车间确认不再领取余料'
                          : lightClose
                            ? '如短少、破损或无法修回'
                            : draft.kind === 'LOCATION_BIND'
                              ? '请填写实物位置的核对依据'
                              : draft.kind === 'CORRECTION'
                                ? '请说明录错或冲销的原因'
                                : draft.kind === 'PROCESS_LATE_RETURN'
                                  ? '如加工厂补送原结差的成品'
                                  : supplementMode || borrowMode || draft.kind === 'PROCESS_REALLOCATE'
                                    ? '请简述实际原因和核对依据'
                                    : '有需要补充的情况再填写'
                      "
                    />
                  </label>
                  <label v-if="draft.kind === 'TASK_CLOSE' && mustChooseCloseScope" class="full"
                    >结差范围
                    <select
                      aria-label="结差范围"
                      required
                      :value="draft.processing_close_scope || ''"
                      :disabled="saving || !!frozen"
                      @change="chooseCloseScope(($event.target as HTMLSelectElement).value)"
                    >
                      <option value="">请选择，不默认结差</option>
                      <option value="OUTPUT_ONLY">只结产出差，投入继续追收</option>
                      <option value="ALL">整单投入与产出结差</option>
                    </select>
                  </label>
                  <div v-if="draft.kind === 'TASK_CLOSE'" class="full fabric-message">
                    <p>
                      {{
                        mustChooseCloseScope && !draft.processing_close_scope
                          ? '选择范围后再核对差额'
                          : draft.processing_close_scope === 'OUTPUT_ONLY'
                            ? '只结产出差'
                            : '整单结案'
                      }}
                      · 不改变实物库存
                    </p>
                    <p v-for="total in taskCloseInputTotals" :key="total.item + total.state + total.unit">
                      <strong
                        >{{
                          draft.processing_close_scope === 'OUTPUT_ONLY'
                            ? '继续追收投入'
                            : draft.processing_close_scope === 'ALL' || !mustChooseCloseScope
                              ? '本次结投入差'
                              : '待核投入'
                        }}
                        {{ total.item }} · {{ total.state }} · {{ total.quantity }} {{ total.unit }}</strong
                      >
                    </p>
                    <p
                      v-for="output in taskCloseDifferences.filter((row) => row.label === '产出差')"
                      :key="output.unit"
                    >
                      <strong
                        >{{ mustChooseCloseScope && !draft.processing_close_scope ? '待核产出差' : '本次结产出差' }}
                        {{ output.quantity }} {{ output.unit }}</strong
                      >
                    </p>
                    <details v-if="taskCloseSends.length">
                      <summary>查看 {{ taskCloseSends.length }} 笔原发余量</summary>
                      <ul>
                        <li v-for="(difference, index) in taskCloseSends" :key="index">
                          {{ difference.source }} · {{ difference.item }} {{ difference.state }} ·
                          {{ difference.quantity }} {{ difference.unit }}
                        </li>
                      </ul>
                    </details>
                    <p v-if="!taskCloseDifferences.length">当前投入与产出均无待结差异。</p>
                  </div>
                  <label
                    v-if="
                      draft.kind === 'TASK_CLOSE' &&
                      draft.processing_close_scope === 'OUTPUT_ONLY' &&
                      taskCloseInputTotals.length
                    "
                    class="full"
                    >预计余料归还日{{ data?.permissions.correct ? '（选填）' : '（必填）'
                    }}<input
                      v-model="draft.due_date"
                      type="date"
                      :min="draft.business_date"
                      :required="!data?.permissions.correct" /></label
                  ><label
                    v-if="draft.kind === 'TASK_CLOSE' && (!mustChooseCloseScope || draft.processing_close_scope)"
                    class="full semi-close-confirmation"
                    ><input
                      v-model="draft.confirmed"
                      type="checkbox"
                      required
                      :aria-label="closeConfirmation"
                    /><span>{{ closeConfirmation }}</span></label
                  >
                  <label v-if="draft.kind === 'LOCATION_BIND'" class="full"
                    ><span
                      ><input v-model="draft.confirmed" type="checkbox" required aria-label="已核实实物仓位" />
                      已核实实物在所选仓位，本次只补齐仓位身份</span
                    ></label
                  >
                  <label v-if="draft.kind === 'CORRECTION' && correctionCheck?.status !== 'blocked'" class="full"
                    ><span
                      ><input
                        v-model="draft.confirmed"
                        type="checkbox"
                        required
                        :disabled="checkBlocked || !!draftLock || semiRereadRequired"
                        :aria-label="correctionLabel"
                      />
                      已核对原单，{{ correctionLabel }}并保留原记录</span
                    ></label
                  >
                  <label v-if="draft.kind === 'REQUEST_CLOSE'" class="full"
                    ><span
                      ><input v-model="draft.confirmed" type="checkbox" required aria-label="核对未发余量" />
                      已核对领用方依据，本次仅关闭未发的 {{ draft.quantity }}
                      {{ actionSource?.data.unit }}，不改库存</span
                    ></label
                  >
                  <p v-if="draft.kind === 'TRANSFER'" class="full fabric-message">
                    来源仓位减少、目标仓位增加；总库存和原始入库日期保持不变。
                  </p>

                  <details
                    class="full semi-form-details"
                    v-if="
                      [
                        'RECEIPT',
                        'ISSUE',
                        'RETURN',
                        'PROCESS_RETURN',
                        'PROCESS_LATE_RETURN',
                        'PROCESS_SEND',
                        'REWORK_RETURN',
                        'REWORK_SEND',
                        'PACK_SEND',
                        'DEFECT_RETURN',
                        'DEFECT_SCRAP',
                      ].includes(draft.kind)
                    "
                  >
                    <summary>
                      更多凭证信息<template
                        v-if="
                          [
                            'ISSUE',
                            'PROCESS_RETURN',
                            'PROCESS_LATE_RETURN',
                            'REWORK_RETURN',
                            'RETURN',
                            'DEFECT_RETURN',
                          ].includes(draft.kind) && draft.source_no
                        "
                      >
                        · {{ draft.source_line ? '凭证行 ' + draft.source_line : '填写凭证行' }}</template
                      >{{ draft.semi_source_table_month ? ' · 原表 ' + draft.semi_source_table_month : '' }}
                    </summary>
                    <label
                      v-if="
                        [
                          'ISSUE',
                          'PROCESS_RETURN',
                          'PROCESS_LATE_RETURN',
                          'REWORK_RETURN',
                          'RETURN',
                          'DEFECT_RETURN',
                        ].includes(draft.kind) && draft.source_no
                      "
                      >{{
                        draft.kind === 'ISSUE'
                          ? '领料'
                          : draft.kind === 'RETURN' || draft.kind === 'DEFECT_RETURN'
                            ? '退料'
                            : '回货'
                      }}凭证行号（按原件可改）<input
                        v-model.trim="draft.source_line"
                        maxlength="128"
                        :aria-label="
                          draft.kind === 'ISSUE'
                            ? '领料凭证行号'
                            : draft.kind === 'RETURN' || draft.kind === 'DEFECT_RETURN'
                              ? '退料凭证行号'
                              : '回货凭证行号'
                        "
                    /></label>
                    <label v-if="draft.kind !== 'PROCESS_LATE_RETURN'"
                      >原表月份（有依据才填）<input
                        v-model="draft.semi_source_table_month"
                        type="month"
                        aria-label="原表月份"
                    /></label>
                  </details>
                </fieldset>
              </template>
              <div v-if="frozen">
                <a href="/login" target="_blank" rel="noopener">重新登录</a
                ><Button
                  v-if="!frozenReviewKind"
                  type="button"
                  variant="outline"
                  :disabled="saving || !closeRetryAllowed(frozen)"
                  @click="recover"
                  >核对保存结果／停止未执行操作</Button
                >
              </div>
            </div>
            <footer>
              <span v-if="draftLock" role="status" class="fabric-row-error">{{ draftLock }}</span>
              <div v-else-if="formError" role="alert" class="fabric-row-error">
                <p>{{ formError }}</p>
                <div v-for="row in blockingVouchers" :key="row.id">
                  <Button size="sm" variant="link" type="button" class="p-0" @click="openBlockingVoucher(row.id)"
                    >查看原凭证 {{ semiVoucher(row.voucher) || '原业务单据' }} · {{ row.date }}</Button
                  >
                </div>
              </div>
              <span v-else-if="entryIssue" role="status">{{ entryIssue }}</span
              ><span v-else-if="semiPackingState?.blocking" role="status">{{ semiPackingState.status }}</span
              ><span v-else-if="previousFormError" role="status"
                >已修改填写内容，提交时将重新核验。
                <details>
                  <summary>上次未通过的原因</summary>
                  {{ previousFormError }}
                </details></span
              ><span v-else-if="draft.kind === 'CORRECTION' && !frozen">{{
                checkBlocked
                  ? '核对通过后才能办理'
                  : !draft.reason
                    ? '请填写冲销原因'
                    : !draft.confirmed
                      ? '请核对原单与本次影响'
                      : '保留原单和冲销记录'
              }}</span
              ><span v-else-if="draft.kind === 'REQUEST'"
                >本次登记 {{ draft.quantity }} {{ draft.unit }}，实发时扣库存。</span
              ><span v-else>保存后保留原单与经办记录</span
              ><span v-if="semiRereadNote" role="status">{{ semiRereadNote }}</span
              ><Button
                v-if="semiRereadRequired && !frozen"
                type="button"
                variant="outline"
                :disabled="semiRereading || saving"
                @click="rereadSemiOriginal"
                >重新读取原单</Button
              ><Button
                type="submit"
                :variant="
                  [
                    'CORRECTION',
                    'DEFECT_SCRAP',
                    'TASK_CLOSE',
                    'REWORK_CLOSE',
                    'REQUEST_CLOSE',
                    'STOCK_RELEASE',
                    'DEFECT_TO_NORMAL',
                  ].includes(draft.kind)
                    ? 'destructive'
                    : 'default'
                "
                :disabled="
                  saving ||
                  (!!frozen && !closeRetryAllowed(frozen)) ||
                  (!frozen &&
                    (checkBlocked ||
                      correctionIncomplete ||
                      actionContextLoading ||
                      !!draftLock ||
                      semiRereadRequired ||
                      semiRereading ||
                      !!entryIssue ||
                      !!semiPackingState?.blocking ||
                      (draft.kind === 'TASK_CLOSE' && mustChooseCloseScope && !draft.processing_close_scope) ||
                      linkedIssueBatchBlocked ||
                      releaseUnavailable ||
                      (needsLocation && !destinationLocations.length)))
                "
                >{{
                  saving
                    ? '正在保存…'
                    : frozen
                      ? '用原内容重试'
                      : draft.kind === 'REQUEST_CLOSE'
                        ? data?.permissions.correct
                          ? '确认关闭未发余量'
                          : '提交关闭申请'
                        : draft.kind === 'CORRECTION' && !data?.permissions.correct
                          ? lineToReverse
                            ? '提交' + lineToReverse + '冲销申请'
                            : '提交冲销申请'
                          : correctionTarget?.kind === 'REQUEST_CLOSE'
                            ? '撤销关闭并恢复未发余量'
                            : undoClosure
                              ? '冲销结案并恢复追收'
                              : draft.kind === 'CORRECTION'
                                ? correctionLabel
                                : draft.kind === 'TASK_CLOSE'
                                  ? mustChooseCloseScope && !draft.processing_close_scope
                                    ? '先选择结差范围'
                                    : !data?.permissions.correct
                                      ? '提交结差申请'
                                      : draft.processing_close_scope === 'OUTPUT_ONLY'
                                        ? '确认只结产出差'
                                        : '确认整单结差'
                                  : supplementMode ||
                                      borrowMode ||
                                      draft.kind === 'PROCESS_REALLOCATE' ||
                                      (draft.kind === 'DEFECT_SCRAP' && !data?.permissions.correct)
                                    ? '提交主管审批'
                                    : draft.kind === 'SEMI_RELEASE'
                                      ? '登记放产计划（不入库）'
                                      : draft.kind === 'TASK'
                                        ? data?.permissions.correct
                                          ? draft.task_origin === 'EXTERNAL' && !draft.release_id
                                            ? '批准独立委外方案'
                                            : '登记加工任务（不扣库存）'
                                          : '提交加工任务审批'
                                        : draft.kind === 'REWORK_RETURN'
                                          ? '确认返修回仓'
                                          : draft.kind === 'PROCESS_LATE_RETURN'
                                            ? '确认补回入库'
                                            : ['RETURN', 'DEFECT_RETURN'].includes(draft.kind)
                                              ? '确认实退入库'
                                              : draft.kind === 'PACK_SEND'
                                                ? '确认包装发出'
                                                : draft.kind === 'ISSUE'
                                                  ? '确认实发出库'
                                                  : draft.kind === 'REQUEST'
                                                    ? '登记领料申请（不出库）'
                                                    : draft.kind === 'PROCESS_RETURN'
                                                      ? '确认实际回货入库'
                                                      : draft.kind === 'PROCESS_SEND'
                                                        ? '确认加工实发'
                                                        : draft.kind === 'TRANSFER'
                                                          ? '确认实际调仓'
                                                          : draft.kind === 'STOCK_HOLD'
                                                            ? '确认暂停发料'
                                                            : draft.kind === 'STOCK_RELEASE'
                                                              ? '确认解除暂停'
                                                              : draft.kind === 'LOCATION_BIND'
                                                                ? '确认补齐仓位（不改库存）'
                                                                : draft.kind === 'REWORK_SEND'
                                                                  ? '确认实际送修'
                                                                  : draft.kind === 'DEFECT_TO_NORMAL'
                                                                    ? '确认不良转正常'
                                                                    : draft.kind === 'DEFECT_SCRAP'
                                                                      ? '确认不良报废'
                                                                      : '确认保存'
                }}</Button
              >
            </footer>
          </form></FocusScope
        >
      </div>
      <SemiMasterEditor
        v-if="masterEdit && draft && canEditMaster"
        :kind="masterEdit.kind"
        :records="masterRecords"
        :partner-type="masterEdit.partnerType"
        @busy="masterBusy = $event"
        @close="closeMaster"
        @saved="savedMaster"
      />

      <SemiDocumentDetail
        v-if="detail"
        :key="detail.id"
        :detail="detail"
        :release-progress="data?.order_progress?.find((p) => p.release_id === detail?.id)"
        :release-documents="data?.documents"
        :detail-original="detailOriginal"
        :detail-arrival="detail.data.arrival_id ? documentsById.get(detail.data.arrival_id) : undefined"
        :detail-release="detailRelease"
        :detail-task="detail.data.task_id ? documentsById.get(detail.data.task_id) : undefined"
        :detail-old-task="detail.data.original_task_id ? documentsById.get(detail.data.original_task_id) : undefined"
        :allow-late-review="!!data?.permissions.correct && !readOnlyDesk"
        :progress-open="!!progressId"
        :read-only-desk="readOnlyDesk"
        :semi-differences="semiDifferences"
        :destination="readOnlyDesk ? rowDestination(detail) : undefined"
        :return-log="returnLogRoute"
        :can-issue="permitted('ISSUE')"
        :protected-month="protectedByLock(data?.posting_window, detail) ? data?.posting_window?.through : undefined"
        :can-correct="canCorrectSemi(detail)"
        :can-instant-point="!!outsideDesk?.canInstant(detail)"
        :actions="rowActions(detail)"
        :can-attribute="!!receiptFlow && permitted('RECEIPT')"
        :processing-desk="processingDesk"
        @attribution="openAttributionFromDetail"
        :loading="loading || actionContextLoading"
        :print-error="printError"
        @late-reviewed="load()"
        @close="detail = undefined"
        @close-auto-focus="keepDialogFocus"
        @original="openOriginal"
        @print="printSemi(detail)"
        @issue="issueFromDetail"
        @instant-point="instantPointFromDetail"
        @action="
          (kind) => (kind === 'CORRECTION' ? beginHandoffFromDetail(kind) : startSemiRowAction(kind, detail!, true))
        "
      />
    </Teleport>
  </div>
</template>

<style scoped>
.review-receipt-link {
  margin-inline-start: 8px;
  color: var(--primary);
  font-weight: 600;
  text-decoration: underline;
  text-underline-offset: 3px;
}

#semi-focused-task-anchor {
  scroll-margin-top: 110px;
}
.semi-related-scope {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
  align-self: center;
  font-size: 13px;
  margin-right: auto;
}
.semi-related-scope a {
  color: var(--primary);
  text-decoration: underline;
}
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
.semi-handoff-lanes button[aria-pressed='true'] {
  border-color: var(--primary);
  color: var(--primary);
  font-weight: 650;
}
.semi-handoff-lanes button:focus-visible {
  outline: 2px solid var(--ring);
  outline-offset: 2px;
}
.semi-handoff-cards {
  display: grid;
  gap: 0.65rem;
  margin: 0.4rem 1.15rem 1rem;
}
@media (max-width: 640px) {
  .semi-handoff-lanes,
  .semi-handoff-cards {
    margin-inline: 0.65rem;
  }
}

.warehouse-operation-dialog.semi-operation-dialog > footer > [role='alert'] {
  margin-inline-start: auto;
  min-width: 0;
  color: var(--destructive);
  font-size: 13px;
  font-weight: 600;
  overflow-wrap: anywhere;
}
.warehouse-operation-dialog.semi-operation-dialog > footer > button {
  flex-shrink: 0;
}
.semi-task-close-dialog > header,
.semi-task-close-dialog > footer {
  flex: 0 0 auto;
}
.semi-correction-dialog .warehouse-operation-fields {
  grid-template-columns: minmax(0, 1fr);
}
@media (min-width: 760px) {
  .semi-correction-dialog .warehouse-operation-fields {
    grid-template-columns: 12rem minmax(0, 1fr);
    align-items: center;
  }
  .semi-correction-dialog .entry-date {
    align-self: start;
  }
}
.semi-correction-dialog .issue-readback {
  overflow-wrap: anywhere;
}
.semi-correction-dialog .issue-readback p {
  margin: 0;
}
.semi-task-close-dialog > .warehouse-operation-form {
  min-height: 0;
  scroll-padding-block: 12px;
}
.semi-task-close-dialog .warehouse-operation-fields .semi-close-confirmation {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr);
  align-items: start;
  gap: 8px;
  padding-block: 4px;
  scroll-margin-block: 12px;
  line-height: 1.5;
}
.semi-task-close-dialog .semi-close-confirmation input {
  width: auto;
  margin-top: 3px;
}
.semi-task-close-dialog .semi-close-confirmation span {
  overflow-wrap: anywhere;
}
.semi-task-close-dialog .warehouse-operation-form :is(select, input, textarea) {
  scroll-margin-block: 12px;
}
@media (max-width: 640px) {
  .semi-task-close-dialog > footer {
    flex-wrap: wrap;
  }
  .semi-task-close-dialog > footer > button {
    max-width: 100%;
    white-space: normal;
  }
}

.issue-readback {
  min-width: 0;
  padding: 8px 12px;
  border: 1px solid var(--border);
  border-radius: 6px;
  background: var(--muted);
  font-size: 13px;
  overflow-wrap: anywhere;
}
.semi-correction-dialog .issue-readback .correction-scope {
  color: var(--destructive);
  font-weight: 600;
}
.issue-readback small:first-child {
  margin-top: 0;
}
.warehouse-quick-help {
  padding: 12px 24px;
  background: #f8fafc;
  font-size: 13px;
  color: #475569;
}
.warehouse-quick-help summary {
  cursor: pointer;
  color: #0f766e;
}
.warehouse-quick-help p {
  margin-top: 8px;
}
.operation-stock-card {
  border: 1px solid var(--border);
  border-radius: 9px;
  padding: 16px;
  background: var(--muted);
  display: grid;
  gap: 6px;
  margin-bottom: 20px;
}
.operation-stock-card > span {
  font-size: 12px;
  color: var(--muted-foreground);
}
.operation-stock-card > div {
  display: flex;
  justify-content: space-between;
  gap: 16px;
  font-size: 13px;
}
.operation-stock-card b {
  color: #b45309;
}
.warehouse-operation-toolbar {
  padding: 0 24px;
}
.warehouse-records-table {
  width: 100%;
  border-collapse: collapse;
  text-align: left;
}
.warehouse-records-table th {
  padding: 12px 20px;
}
.warehouse-records-table td {
  padding: 16px 20px;
  border-bottom: 1px solid var(--border);
  vertical-align: top;
  min-width: 120px;
}
.warehouse-records-table td strong {
  font-size: 14px;
  font-weight: 600;
}
.warehouse-record-actions {
  white-space: nowrap;
}
.warehouse-record-actions button + button {
  margin-left: 8px;
}
.warehouse-operations-live > .fabric-message,
.warehouse-operations-live > .fabric-error {
  margin: 16px 24px;
}

.warehouse-operation-summary {
  display: flex;
  gap: 24px;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  padding: 12px 16px;
  font-size: 13px;
  margin: 12px 0;
}
.warehouse-operation-summary strong {
  font-size: 18px;
  margin-left: 8px;
  color: #0f766e;
}
.warehouse-operation-toolbar {
  display: flex;
  align-items: end;
  flex-wrap: wrap;
  gap: 12px;
  margin: 16px 0;
}
.grow {
  flex: 1;
  min-width: 200px;
}
.warehouse-operation-toolbar label,
.warehouse-operation-fields label {
  display: flex;
  flex-direction: column;
  gap: 6px;
  font-size: 13px;
  color: #334155;
}
input,
select,
textarea {
  border: 1px solid #cbd5e1;
  border-radius: 6px;
  background: white;
  padding: 8px 10px;
  min-width: 0;
  color: #0f172a;
  font: inherit;
}
input:focus,
select:focus,
textarea:focus {
  outline: 2px solid #99f6e4;
  outline-offset: 1px;
}
small {
  display: block;
  font-size: 12px;
  color: #64748b;
  margin-top: 4px;
  overflow-wrap: anywhere;
}
.warehouse-quality {
  background: #fff7ed;
  color: #9a3412;
  border-radius: 4px;
  padding: 3px 8px;
  white-space: nowrap;
}
.warehouse-quality.qualified {
  background: #ecfdf5;
  color: #047857;
}
.warehouse-operation-overlay {
  position: fixed;
  inset: 0;
  background: #0f172a80;
  z-index: 90;
  display: grid;
  place-items: center;
  padding: 24px;
}
.warehouse-operation-dialog {
  display: flex;
  flex-direction: column;
  width: min(960px, 100%);
  max-height: 92dvh;
  background: white;
  border-radius: 12px;
  box-shadow: 0 20px 60px #0003;
  overflow: hidden;
}
.warehouse-operation-dialog header,
.warehouse-operation-dialog footer {
  padding: 16px 24px;
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  border-bottom: 1px solid #e2e8f0;
}
.warehouse-operation-dialog h2 {
  font-size: 20px;
  font-weight: 600;
}
.warehouse-operation-dialog header p,
.warehouse-operation-dialog footer span {
  font-size: 12px;
  color: #64748b;
}
.warehouse-operation-dialog footer {
  border-bottom: 0;
  border-top: 1px solid #e2e8f0;
}
.warehouse-operation-form {
  padding: 20px 24px;
  overflow: auto;
}
.warehouse-operation-fields {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 16px;
  border: 0;
}
.full {
  grid-column: 1/-1;
}
.warehouse-operation-fields:disabled {
  opacity: 0.65;
}
.warehouse-operation-allocations {
  background: #f8fafc;
  border-radius: 8px;
  padding: 16px;
}
.warehouse-operation-allocations h3 {
  font-weight: 600;
}
.warehouse-operation-allocations p {
  font-size: 12px;
  color: #64748b;
  margin-bottom: 12px;
}
.warehouse-operation-allocations > div {
  display: flex;
  align-items: end;
  gap: 12px;
  margin-bottom: 12px;
}
.warehouse-operation-allocations label {
  flex: 1;
}
.warehouse-operation-form > .fabric-message {
  margin-bottom: 16px;
}
@media (max-width: 640px) {
  .warehouse-operation-summary {
    flex-direction: column;
    gap: 8px;
  }
  .warehouse-operation-overlay {
    padding: 8px;
  }
  .warehouse-operation-dialog {
    max-height: 96dvh;
  }
  .warehouse-operation-fields {
    grid-template-columns: 1fr;
  }
  .warehouse-operation-dialog header,
  .warehouse-operation-dialog footer,
  .warehouse-operation-form {
    padding: 16px;
  }
  .warehouse-operation-allocations > div {
    flex-wrap: wrap;
  }
  .warehouse-operation-allocations label {
    min-width: 120px;
  }
  .warehouse-operation-toolbar label {
    flex: 1;
  }
  .warehouse-operation-toolbar input {
    width: 100%;
  }
}
</style>
<style scoped></style>

<style>
.semi-operation-dialog .warehouse-operation-fields .semi-f3-check {
  display: flex !important;
  gap: 8px;
  align-items: flex-start;
  flex-direction: row;
  min-width: 0;
}
.semi-operation-dialog .warehouse-operation-fields .semi-f3-check input[type='checkbox'] {
  width: auto !important;
  min-height: 0 !important;
  height: 16px;
  min-width: 14px;
  flex: 0 0 auto;
  margin-top: 3px;
}
.semi-operation-dialog .warehouse-operation-fields,
.semi-operation-dialog .warehouse-operation-fields > label,
.semi-operation-dialog .warehouse-operation-fields select {
  min-width: 0;
  max-width: 100%;
}
.semi-operation-dialog .warehouse-operation-fields select {
  width: 100%;
  text-overflow: ellipsis;
}
.semi-operation-dialog .warehouse-operation-fields .full {
  min-width: 0;
  overflow-wrap: anywhere;
}
@media (max-width: 700px) {
  .semi-operation-dialog .warehouse-operation-fields {
    grid-template-columns: minmax(0, 1fr) !important;
  }
  .semi-operation-dialog .warehouse-operation-fields > label,
  .semi-operation-dialog .warehouse-operation-fields > div {
    min-width: 0;
    max-width: 100%;
    overflow-wrap: anywhere;
  }
}
</style>
