<script setup lang="ts">
import { useTemplateRef } from 'vue'
import SemiReviewFocus from './SemiReviewFocus.vue'
import SemiDecisionDialog from './SemiDecisionDialog.vue'
import type { SemiPacking } from './semiReceiptQuantity'
import { postingWarning } from './semiPostingWindow'
import { computed, ref, watch, onBeforeUnmount, nextTick } from 'vue'
import { RouterLink, useRoute, onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router'
import { Button } from '@/components/ui/button'
import { formatBusinessDateTime } from '@/lib/dateTime'
import { receiptOptions } from './semiReceiptOptions'
import { semiDocumentProduct, semiMaterialIssue, semiVoucher } from './semiPresentation'
import { ClipboardList } from '@lucide/vue'
import WarehouseDetailDialog from '@/features/warehouse-foundation/WarehouseDetailDialog.vue'
import SemiReceiptPacks from './SemiReceiptPacks.vue'
import { receiptMicros, receiptText, receiptDifference, packInspection } from './semiReceiptQuantity'
import SemiLocationPicker from './SemiLocationPicker.vue'
import SemiCatalogField from './SemiCatalogField.vue'
import { http, getApiErrorMessage } from '@/lib/http'
import { warehouseRequestId } from './requestIdentity'
import { shanghaiToday } from './semiInventorySetup'
import { useSemiCommandScope, uncertainSemiCommand } from './semiCommandScope'
import {
  warehouseOperationsApi as api,
  type WarehouseDocument,
  type WarehouseOperationsWorkspace,
} from '@/api/warehouseOperations'
type Line = {
  catalogChoice?: string
  separateReport?: boolean
  receipt_packs: SemiPacking[]
  confirmed_pack_difference: boolean
  line: string
  auto_line: boolean
  production_no: string
  item_code: string
  item_name: string
  process_state: string
  unit: string
  part: string
  customer_ref: string
  price_ref: string
  reported_quantity: string
  actual_quantity: string
  location_id: string
  lot: string
  origin: string
  receipt_class: 'NORMAL' | 'REWORK'
  original_id: string
  supplement_of: string
  release_id: string
  still_defective: boolean
  difference_reason: string
}
import SemiAttributionFacts from './SemiAttributionFacts.vue'
import SemiReceiptImpact from './SemiReceiptImpact.vue'
import SemiOutsideImpact from './SemiOutsideImpact.vue'
import { useOutsideImpact } from './semiOutsideImpact'
import { cents } from './semiFeeComparison'
import {
  attributionPermission,
  changeInProgress,
  originalFacts,
  reviewSearch,
  unavailableRelease,
  type AttributionRequest as RequestRow,
  type ReceiptImpact,
} from './semiAttribution'
import { protectedByLock } from './semiPostingWindow'
type Flow = {
  ordinary_impact?: ReceiptImpact | null
  posting_window?: WarehouseOperationsWorkspace['posting_window']
  revision: number
  business_revision?: number
  requests: RequestRow[]
  deliveries: {
    id: string
    reversed_on?: string
    reissue_options?: { id: string; line: string; reversed_on: string }[]
    current_lines?: { id: string; line: string; actual: string; unit: string }[]
    actor_name?: string
    occurred_at?: string
    business_date?: string
    data: {
      source_no: string
      counterparty?: string
      lines: {
        id: string
        line: string
        line_kind?: string
        reported: string
        actual: string
        unit: string
        difference: string
        kind: string
      }[]
    }
  }[]
}
type Command = Record<string, unknown> & { request_id: string }
import type { SemiMasterRecord } from '@/api/semiMaster'
const props = defineProps<{
  search?: string
  catalogProducts?: SemiMasterRecord[]
  catalogStates?: SemiMasterRecord[]
  catalogPartners?: SemiMasterRecord[]
  catalogUnits?: SemiMasterRecord[]
  mode: 'history' | 'pending' | 'corrections'
  workspace: WarehouseOperationsWorkspace
}>()
const emit = defineEmits<{
  saved: []
  'clear-search': []
  opened: [open: boolean]
  inspect: [row: WarehouseDocument]
}>()
const scope = useSemiCommandScope<Command>('semi-f2-receipt-flow')
const endpoint = '/warehouse-operations/semi/receipt-flow'
const state = ref<Flow>(),
  busy = ref(false),
  error = ref(''),
  message = ref(''),
  action = ref<'delivery' | 'plan' | 'attribution' | 'outside-attribution' | 'decision' | 'rework-link'>(),
  source = ref<WarehouseDocument>(),
  request = ref<RequestRow>()
const route = useRoute()
const focusedReview = computed(() => props.mode === 'corrections' && route?.query.review !== undefined)
const selectedReview = computed(() =>
  focusedReview.value && typeof route.query.review === 'string' ? route.query.review : '',
)
const focusRow = computed(() => state.value?.requests.find((r) => r.id === selectedReview.value))
function allReviews() {
  approvalStatus.value = ''
  emit('clear-search')
}
const approvalStatus = ref('PENDING')
watch(focusRow, async (target) => {
  if (!target) return
  await nextTick()
  const ref = document.getElementById('attribution-' + target.id)
  ref?.scrollIntoView?.({ block: 'center' })
  ref?.focus({ preventScroll: true })
})
const requests = computed(() =>
  (state.value?.requests || [])
    .filter(
      (r) =>
        (focusedReview.value
          ? r === focusRow.value
          : !approvalStatus.value || r.data.status === approvalStatus.value) &&
        reviewSearch(r, currentWorkspace.value, props.search || ''),
    )
    .reverse(),
)
const latestRequest = ref('')
const reviewLink = (id: string) => ({
  path: '/modules/pmc-warehouse/semi-finished-warehouse/exceptions',
  query: { factory: 'huakang-c', view: 'differences', review_lane: 'attributions', review: id },
})
const existingRequest = computed(
  () =>
    source.value &&
    (state.value?.requests || []).find((r) => r.data.status === 'PENDING' && r.data.original_id === source.value!.id),
)
const blockApproval = (row: RequestRow) => attributionPermission(row, currentWorkspace.value)
const sourceTableMonth = ref('')
const day = ref(shanghaiToday()),
  paper = ref(''),
  sender = ref(''),
  department = ref(''),
  reason = ref(''),
  evidence = ref(''),
  quantity = ref(''),
  sendId = ref(''),
  targetTask = ref(''),
  approve = ref(true),
  confirmed = ref(false)
const verificationInput = ref<HTMLInputElement>()
let lineSerial = 0
const reissueId = ref('')
let heldDraft: Line[] = []
const lastSavedId = ref('')
const discardAsked = ref(false),
  initialDraft = ref('')
const lines = ref<Line[]>([]),
  allocations = ref<{ release_id: string; quantity: string }[]>([])
const operate = computed(() => props.workspace.permissions.operate),
  correct = computed(() => props.workspace.permissions.correct)
const releases = computed(() =>
  currentWorkspace.value.documents.filter(
    (r) =>
      r.kind === 'SEMI_RELEASE' &&
      !r.reversed &&
      (Number(r.data.quantity) > 0 || (action.value === 'delivery' && source.value?.id === r.id)),
  ),
)
function pendingRepair(s: WarehouseDocument) {
  const n =
    (receiptMicros(s.data.quantity, true) ?? 0n) -
    (receiptMicros(s.received_quantity || '0', true) ?? 0n) -
    (receiptMicros(s.closed_quantity || '0', true) ?? 0n)
  return n > 0n ? n : 0n
}
const sends = computed(() =>
  currentWorkspace.value.documents.filter(
    (r) => r.kind === 'REWORK_SEND' && !r.reversed && !r.closed && pendingRepair(r) > 0n,
  ),
)
const validLoc = computed(() => (currentWorkspace.value.locations || []).filter((l) => l.status === 'ACTIVE'))
const supplierTotal = ref(''),
  financeBasis = ref('')
const replaceApproval = computed(() => action.value === 'decision' && approve.value && request.value?.data.replacement)
const rereadRequired = ref(false),
  rereading = ref(false),
  rereadNote = ref(''),
  sourceChanged = ref('')
const refreshedWorkspace = ref<WarehouseOperationsWorkspace>()
const currentWorkspace = computed(() =>
  refreshedWorkspace.value && refreshedWorkspace.value.revision >= props.workspace.revision
    ? refreshedWorkspace.value
    : props.workspace,
)
const pending = computed(() => scope.pending.value)
const frozen = computed(() => !!pending.value)
const title = computed(
  () =>
    ({
      delivery: reissueId.value
        ? '重办已冲销明细'
        : source.value
          ? '登记实收'
          : lines.value.some((l) => l.supplement_of)
            ? '原差异补送'
            : '无单入库',
      plan: '变更放产计划',
      attribution: '原收货归属核对',
      'outside-attribution': '申请更正委外原单',
      decision: approve.value ? '批准归属更正' : '驳回归属更正',
      'rework-link': '未匹配返修补关联',
    })[action.value || 'delivery'],
)
let epoch = 0
const checking = ref(false)
function receiptParams() {
  return {
    factory_id: 'huakang-c',
    ...(action.value === 'attribution' && source.value ? { receipt_id: source.value.id } : {}),
  }
}
async function load() {
  const t = ++epoch,
    identity = scope.readTicket()
  const valid = () => t === epoch && scope.validRead(identity)
  checking.value = true
  try {
    const flow = (await http.get<Flow>(endpoint, { params: receiptParams() })).data
    if (!valid()) return
    const revision = flow.business_revision ?? flow.revision
    if (
      props.mode === 'corrections' &&
      !action.value &&
      flow.requests?.length &&
      (currentWorkspace.value.revision !== revision || !currentWorkspace.value.order_progress)
    ) {
      const snapshot = await api.workspace('semi', false, true)
      if (!valid()) return
      if (snapshot.revision !== revision) {
        state.value = undefined
        error.value = '核对期间原单又有变化，请刷新后再审批。'
        return
      }
      refreshedWorkspace.value = snapshot
    }
    if (!action.value) error.value = ''
    if (action.value && !pending.value) {
      if (currentWorkspace.value.revision !== revision) {
        confirmed.value = false
        rereadRequired.value = true
        rereadNote.value = '账本已更新，填写已保留。请重新读取原单。'
      }
      if (action.value === 'decision' && request.value) {
        const latest = flow.requests.find((r) => r.id === request.value?.id && r.data.status === 'PENDING')
        if (latest) request.value = latest
        else sourceChanged.value = '原申请已办完，请返回查看处理结果。'
      }
    }
    state.value = flow
  } catch (e) {
    if (valid()) {
      state.value = undefined
      error.value = getApiErrorMessage(e)
    }
  } finally {
    if (t === epoch) checking.value = false
  }
}
function reset() {
  supplierTotal.value = ''
  financeBasis.value = ''
  discardAsked.value = false
  initialDraft.value = ''
  rereadRequired.value = false
  rereading.value = false
  rereadNote.value = ''
  sourceChanged.value = ''
  refreshedWorkspace.value = undefined
  day.value = shanghaiToday()
  sourceTableMonth.value = ''
  paper.value =
    sender.value =
    department.value =
    reason.value =
    evidence.value =
    quantity.value =
    sendId.value =
    targetTask.value =
      ''
  confirmed.value = false
  error.value = ''
  lineSerial = 0
  source.value = undefined
  request.value = undefined
  reissueId.value = ''
  heldDraft = []
  lines.value = []
  allocations.value = []
}
function addLine(r?: WarehouseDocument) {
  const d = r?.data
  lines.value.push({
    receipt_packs: [],
    confirmed_pack_difference: false,
    line: String(++lineSerial),
    auto_line: true,
    production_no: d?.production_no || '',
    item_code: d?.item_code || '',
    item_name: d?.item_name || '',
    process_state: d?.process_state || '',
    unit: d?.unit || '',
    part: d?.part || '',
    customer_ref: d?.semi_customer || '',
    price_ref: d?.semi_price_reference || '',
    reported_quantity: '',
    actual_quantity: '',
    location_id: '',
    lot: '',
    origin: r ? 'PRODUCTION' : 'UNKNOWN',
    receipt_class: 'NORMAL',
    original_id: '',
    supplement_of: '',
    release_id: r?.id || '',
    still_defective: false,
    difference_reason: '',
  })
}
function begin(a: typeof action.value, row?: WarehouseDocument) {
  if (frozen.value || busy.value) return
  const reviewed = props.mode === 'corrections' ? refreshedWorkspace.value : undefined
  reset()
  refreshedWorkspace.value = reviewed
  action.value = a
  source.value = row
  emit('opened', true)
  if (a === 'delivery') addLine(row)
  if (a === 'plan' && row) quantity.value = row.data.quantity
  if (a === 'attribution' && row) allocations.value = [{ release_id: '', quantity: row.data.quantity }]
  initialDraft.value = draftKey()
  void load()
}
function focusPaper(event: Event) {
  if (pending.value) return
  const selector =
    action.value === 'delivery'
      ? '.f2-paper input'
      : action.value === 'decision'
        ? replaceApproval.value
          ? 'input[maxlength="128"]'
          : 'textarea'
        : action.value === 'attribution'
          ? '.f2-line select'
          : action.value === 'outside-attribution'
            ? '.f2-wide select'
            : ''
  if (!selector) return
  const field = document.querySelector<HTMLElement>('#f2-flow-form ' + selector)
  if (field) {
    event.preventDefault()
    field.focus({ preventScroll: true })
  }
}
function openDelivery(row?: WarehouseDocument) {
  begin('delivery', row)
}
function openSupplement(row: WarehouseDocument) {
  begin('delivery')
  const d = row.data
  sender.value = d.counterparty
  department.value = d.source_department || ''
  Object.assign(lines.value[0]!, {
    item_code: d.item_code,
    item_name: d.item_name,
    process_state: d.process_state,
    unit: d.unit,
    part: d.part || '',
    customer_ref: d.customer_ref || '',
    price_ref: d.price_ref || '',
    origin: d.receipt_origin || 'PRODUCTION',
    production_no: d.production_no || '',
    release_id: d.release_id || '',
    supplement_of: row.id,
  })
  source.value = undefined
  message.value = '沿原差异凭证 ' + d.source_no + ' 登记实际补送；新纸单另录。'
  initialDraft.value = draftKey()
}
function openPlan(row: WarehouseDocument) {
  begin('plan', row)
}
function openAttribution(row: WarehouseDocument) {
  begin(row.data.receipt_class === 'REWORK_UNLINKED' ? 'rework-link' : 'attribution', row)
}
function openOutside(row: WarehouseDocument) {
  begin('outside-attribution', row)
}
function openDecision(row: RequestRow, accept: boolean) {
  if (
    !correct.value ||
    busy.value ||
    pending.value ||
    checking.value ||
    row.data.status !== 'PENDING' ||
    (accept && blockApproval(row))
  )
    return
  begin('decision')
  request.value = row
  approve.value = accept
}
function draftKey() {
  return JSON.stringify([
    day.value,
    sourceTableMonth.value,
    supplierTotal.value,
    financeBasis.value,
    paper.value,
    sender.value,
    department.value,
    reason.value,
    evidence.value,
    quantity.value,
    sendId.value,
    targetTask.value,
    confirmed.value,
    reissueId.value,
    lines.value,
    allocations.value,
  ])
}
const dirty = computed(() => initialDraft.value !== draftKey())
async function canLeave() {
  return (
    !busy.value &&
    (!action.value ||
      (!dirty.value && !frozen.value) ||
      !!(await (frozen.value
        ? decisionPrompt.value?.ask('暂时离开？', '提交结果还未确认。保留原内容供核对和重试。', '暂时离开', '继续核对')
        : decisionPrompt.value?.ask('放弃本次填写？', '单据还未保存，离开后将清除当前填写内容。'))))
  )
}
onBeforeRouteLeave(canLeave)
onBeforeRouteUpdate(canLeave)
// Clear the editor only after navigation actually succeeds (another route guard may cancel it).
watch(
  () => route?.fullPath,
  () => {
    if (action.value) finishClose()
  },
)
function finishClose() {
  discardAsked.value = false
  action.value = undefined
  emit('opened', false)
}
async function close() {
  if (busy.value) return
  if (frozen.value) {
    if (await canLeave()) finishClose()
    return
  }
  if (dirty.value) discardAsked.value = true
  else finishClose()
}
function restore() {
  if (!pending.value) return
  action.value = pending.value.action as typeof action.value
  emit('opened', true)
}
function sendIdentity(s: WarehouseDocument) {
  const r = currentWorkspace.value.documents.find(
    (r) =>
      r.kind === 'SEMI_RELEASE' && !r.reversed && (r.id === s.data.release_id || r.id === s.batch_snapshot?.release_id),
  )
  const d = currentWorkspace.value.documents.find((r) => r.id === s.batch_snapshot?.source_document)?.data
  return {
    production_no: r?.data.production_no || d?.production_no || s.data.production_no || '',
    part: r?.data.part || d?.part || s.data.part || '',
    item_name: r?.data.item_name || d?.item_name || s.data.item_name,
  }
}
function matchedSends(l: Line) {
  if (reissueId.value && !l.original_id) return []
  return sends.value.filter((s) => {
    const d = sendIdentity(s)
    return (
      s.data.item_code === l.item_code &&
      s.data.process_state === l.process_state &&
      s.data.unit === l.unit &&
      sameSender(s) &&
      l.production_no &&
      l.part &&
      l.item_name &&
      d.production_no === l.production_no &&
      d.part === l.part &&
      d.item_name === l.item_name
    )
  })
}
const products = computed(() =>
  receiptOptions(currentWorkspace.value.documents, currentWorkspace.value.master_records || []),
)
const productChoices = computed(() => (props.catalogProducts || []).filter((r) => r.status === 'ACTIVE'))
const hasChoices = computed(() => products.value.length > 0 || productChoices.value.length > 0)
function manualProduct(l: Line) {
  return !hasChoices.value || l.catalogChoice === 'paper' || (!l.catalogChoice && !!l.item_code)
}
function listedPart(l: Line) {
  if (manualProduct(l)) return ''
  return productChoices.value.find((r) => r.code === l.item_code)?.part || ''
}
function clearIdentity(l: Line) {
  Object.assign(l, {
    original_id: '',
    release_id: '',
    production_no: '',
    item_code: '',
    item_name: '',
    unit: '',
    part: '',
    process_state: '',
    customer_ref: '',
    price_ref: '',
  })
}
function chooseProduct(l: Line, ev: Event) {
  const id = (ev.target as HTMLSelectElement).value
  const paperFacts = { production_no: l.production_no, customer_ref: l.customer_ref, price_ref: l.price_ref }
  clearIdentity(l)
  Object.assign(l, paperFacts)
  l.catalogChoice = id
  if (!id || id === 'paper') return
  if (id.startsWith('master:')) {
    const product = productChoices.value.find((r) => r.id === id.slice(7))
    const unit = props.catalogUnits?.find((u) => u.code === product?.unit_code && u.status === 'ACTIVE')
    if (product)
      Object.assign(l, {
        item_code: product.code,
        item_name: product.name,
        unit: unit?.ledger_name || unit?.name || '',
        part: product.part || '',
      })
    return
  }
  const selected = products.value.find((r) => r.id === id)
  if (selected)
    Object.assign(l, {
      item_code: selected.item_code,
      item_name: selected.item_name,
      process_state: selected.process_state,
      unit: selected.unit,
      part: selected.part,
    })
}
function chooseClass(l: Line) {
  clearIdentity(l)
  l.catalogChoice = undefined
  l.still_defective = false
  if (l.receipt_class === 'NORMAL' && source.value) {
    const d = source.value.data
    Object.assign(l, {
      release_id: source.value.id,
      production_no: d.production_no,
      item_code: d.item_code,
      item_name: d.item_name,
      process_state: d.process_state,
      unit: d.unit,
      part: d.part || '',
      customer_ref: d.semi_customer || '',
      price_ref: d.semi_price_reference || '',
    })
  }
}
function chooseSend(line: Line) {
  const s = sends.value.find((r) => r.id === line.original_id)
  if (s) {
    const d = {
      ...sendIdentity(s),
      item_code: s.data.item_code,
      process_state: s.data.process_state,
      unit: s.data.unit,
    }
    if ((Object.keys(d) as (keyof typeof d)[]).some((k) => line[k] && d[k] && line[k] !== d[k])) {
      line.original_id = ''
      error.value = '已填纸单身份与所选原送修冲突，请按原凭证核对后选择；不自动覆盖。'
      return
    }
    error.value = ''
    Object.assign(line, { ...d, release_id: '' })
    if (!sender.value) sender.value = s.data.counterparty
  }
}
const reported = (l: Line) => (l.separateReport ? l.reported_quantity : l.actual_quantity)
const diffFor = (l: Line) => receiptDifference(reported(l), l.actual_quantity)
function changeComparison(l: Line, ev: Event) {
  const separate = (ev.target as HTMLSelectElement).value === 'difference'
  if (separate && !l.separateReport && !l.reported_quantity) l.reported_quantity = l.actual_quantity
  l.separateReport = separate
  if (!separate) {
    l.reported_quantity = ''
    l.difference_reason = ''
  }
}
const planNext = computed(() => (action.value === 'plan' ? receiptMicros(quantity.value, true) : undefined))
const planWithdrawal = computed(() => planNext.value === 0n)
const planUnchanged = computed(
  () => action.value === 'plan' && !!source.value && planNext.value === receiptMicros(source.value.data.quantity, true),
)
const planNotice = computed(() => {
  const next = planNext.value
  if (next === undefined || !source.value) return ''
  const order = currentWorkspace.value.order_progress?.find((p) => p.release_id === source.value?.id)
  const received = receiptMicros(order?.received || '0', true)
  if (received === undefined) return ''
  const unit = ' ' + source.value.data.unit
  if (!next) return '只记录上游正式撤回。原交货单仍有效的在途货，凭原单按实收退。'
  if (planUnchanged.value) return '计划未变，无需重复登记。'
  if (next < received)
    return '已收超过新计划 ' + receiptText(received - next) + unit + '。差额不代表可退库存，原订单仍按实收退。'
  return '按新计划尚需 ' + receiptText(next - received) + unit + '，原订单交付情况请沿原单核对。'
})
watch([quantity, evidence, reason], () => {
  if (action.value === 'plan') confirmed.value = false
})
const needsConfirmation = computed(() =>
  action.value === 'delivery'
    ? !!rereadNote.value || lines.value.some((l) => l.separateReport && diffFor(l) !== 0n)
    : planWithdrawal.value || action.value === 'outside-attribution' || !!replaceApproval.value,
)
const reviewReminder = computed(() => {
  if (rereading.value) return '填写已保留，核对完成前不会提交。'
  if (pending.value || !rereadNote.value) return ''
  if (rereadRequired.value) return rereadNote.value
  if (sourceIssues.value.length || confirmed.value) return ''
  return rereadNote.value + (needsConfirmation.value ? '请核对后勾选确认。' : '请核对变动后再提交。')
})
const missingAttribution = computed(() => {
  if (action.value === 'decision') {
    if (replaceApproval.value && !financeBasis.value) return ['填写财务核实依据']
    if (!reason.value) return [approve.value ? '填写审批意见' : '填写驳回原因']
    return replaceApproval.value && !confirmed.value ? ['核实未结未付及整单金额'] : []
  }
  if (action.value === 'outside-attribution') {
    if (!targetTask.value) return ['选择目标委外单']
    if (!outsideFacts.value) return ['核对改挂影响']
    if (outsideFacts.value.replacement && !supplierTotal.value) return ['填写厂方更正后的账单总额']
    if (supplierMismatch.value) return ['核对厂方更正后的账单总额']
    return !evidence.value
      ? ['填写核对依据']
      : !reason.value
        ? ['填写更正原因']
        : !confirmed.value
          ? ['复核本次影响']
          : []
  }
  if (action.value !== 'attribution') return []
  const missing: string[] = []
  if (allocations.value.some((a) => !a.release_id)) missing.push('选择放产明细')
  if (allocations.value.some((a) => !a.quantity)) missing.push('填写归属量')
  if (!evidence.value) missing.push('填写依据')
  if (!reason.value) missing.push('填写核对原因')
  return missing
})
function commandLine(line: Line, position: number) {
  const { separateReport, catalogChoice: _selection, ...row } = line
  if (row.auto_line && !reissueId.value) row.line = String(position + 1)
  row.reported_quantity = separateReport ? row.reported_quantity : row.actual_quantity
  if (diffFor(line) === 0n) row.difference_reason = ''
  return row
}
const packFor = (l: Line) => packInspection(l.receipt_packs, l.actual_quantity, l.confirmed_pack_difference)
const supplementSource = computed(() => lines.value.some((l) => l.supplement_of))
const receiptEvidenceKey = computed(() =>
  JSON.stringify([day.value, sourceTableMonth.value, paper.value, sender.value, department.value, lines.value]),
)
watch(
  receiptEvidenceKey,
  () => {
    if (action.value === 'delivery' && !frozen.value) {
      confirmed.value = false
      if (!rereadRequired.value) error.value = ''
    }
  },
  { flush: 'sync' },
)
function identityLocked(l: Line) {
  return !!reissueId.value || !!l.supplement_of || !!l.original_id || (!!source.value && l.receipt_class === 'NORMAL')
}
function identityFacts(l: Line) {
  return [
    ['产品编码', l.item_code],
    ['产品名称/规格', l.item_name],
    ['工序', l.process_state],
    ['原单位', l.unit],
    ['纸单生产单号', l.production_no],
    ['部位', l.part],
    ['客户依据', l.customer_ref],
    ['计价依据编号（非价格）', l.price_ref],
  ].filter(([, v]) => !!v)
}
// Compare a paper only within the same handover party. Display the unmodified original.
import { paperKey, previousReceipt, samePaperParty, matchesHandover } from './semiPaper'
const partyRecords = computed(() => currentWorkspace.value.master_records ?? props.catalogPartners ?? [])
function sameSender(doc: WarehouseDocument) {
  return matchesHandover(doc.data.counterparty, sender.value, partyRecords.value, doc.data.processor_snapshot?.id)
}
const priorRecord = computed(() =>
  action.value === 'delivery'
    ? previousReceipt(currentWorkspace.value.documents, {
        kind: 'RECEIPT',
        paper: paper.value,
        party: sender.value,
        records: partyRecords.value,
      })
    : undefined,
)
const priorDelivery = computed(() => {
  if (action.value !== 'delivery' || !paper.value || !sender.value) return
  const code = paperKey(paper.value)
  return state.value?.deliveries?.find(
    (r) =>
      paperKey(r.data.source_no) === code &&
      samePaperParty(r.data.counterparty, sender.value, partyRecords.value) &&
      (!r.reversed_on || day.value < r.reversed_on),
  )
})
const previousLines = computed(() => priorDelivery.value?.current_lines ?? priorDelivery.value?.data.lines ?? [])
const reissueOptions = computed(() => {
  const options = priorDelivery.value?.reissue_options ?? []
  return options.flatMap((option) => {
    const doc = currentWorkspace.value.documents.find((r) => r.id === option.id && r.reversed)
    if (!doc || (source.value && source.value.id !== doc.data.release_id)) return []
    return [{ ...option, doc }]
  })
})
type ReissueOption = (typeof reissueOptions.value)[number]
function deliveryLineNumber(line: Line, index: number) {
  return reissueId.value ? line.line : index + 1
}
function reissue(option: ReissueOption) {
  if (busy.value || frozen.value || reissueId.value || day.value < option.reversed_on) return
  const d = option.doc.data
  heldDraft = lines.value
  reissueId.value = option.id
  lines.value = []
  addLine()
  Object.assign(lines.value[0]!, {
    line: option.line,
    auto_line: d.receipt_line_kind === 'SYSTEM_SEQUENCE',
    item_code: d.item_code,
    item_name: d.item_name,
    process_state: d.process_state,
    unit: d.unit,
    part: d.part || '',
    origin: d.receipt_origin || 'UNKNOWN',
    receipt_class: d.receipt_class?.startsWith('REWORK') ? 'REWORK' : 'NORMAL',
    still_defective: !!d.receipt_class?.startsWith('REWORK') && d.batch_bucket === 'DEFECT_PENDING',
    customer_ref: d.customer_ref || '',
    price_ref: d.price_ref || '',
    production_no: d.receipt_order_ref || d.production_no || '',
    original_id: d.original_id || '',
    supplement_of: d.supplement_of || '',
    // A repair is linked to its dispatch, never a second first receipt.
    release_id: d.receipt_class?.startsWith('REWORK') ? '' : d.release_id || '',
    location_id: validLoc.value.some((l) => l.id === d.location_id) ? d.location_id : '',
    lot: d.lot || '',
  })
  void nextTick(() => document.querySelector<HTMLInputElement>('#f2-flow-form [data-actual-quantity]')?.focus())
}
function exitReissue() {
  if (!reissueId.value || busy.value || frozen.value) return
  reissueId.value = ''
  lines.value = heldDraft
  heldDraft = []
  void nextTick(() =>
    document.querySelector<HTMLInputElement>('#f2-flow-form [aria-label="本趟有效交接凭证"]')?.focus(),
  )
}
function deliveryProduct(row: WarehouseDocument) {
  return [semiDocumentProduct(row), row.data.item_code].filter(Boolean).join(' · ')
}
const priorLines = computed(
  () =>
    previousLines.value.map((l) => {
      const row = currentWorkspace.value.documents.find((r) => r.id === l.id)
      return [
        l.line ? '第 ' + l.line + ' 行' : '',
        row && deliveryProduct(row),
        '实收 ' + l.actual + ' ' + l.unit,
        row?.reversed
          ? '已冲销'
          : row?.supplement_pending && Number(row.supplement_pending) > 0
            ? '尚待补 ' + row.supplement_pending + ' ' + l.unit
            : '',
      ]
        .filter(Boolean)
        .join(' · ')
    }) || [],
)
const staleDelivery = computed(() => action.value === 'delivery' && (rereadRequired.value || rereading.value))
function supplementReceipt(line: Line) {
  return currentWorkspace.value.documents.find(
    (r) => r.id === line.supplement_of && !r.reversed && r.kind === 'RECEIPT',
  )
}
function supplementLabel(line: Line) {
  const root = supplementReceipt(line)
  if (!root) return '原补送凭证待核对'
  const paper = '补送原凭证 ' + (semiVoucher(root.data.source_no) || root.business_date)
  // A paper shortage can remain open even when the production plan no longer needs anything.
  if (staleDelivery.value) return paper + ' · 待重新核对'
  const remaining = root.supplement_pending
  const amount = remaining === undefined ? undefined : receiptMicros(remaining, true)
  if (amount === undefined) return paper + ' · 原差异待核对'
  if (amount === 0n) return paper + ' · 已补清'
  return paper + ' · 原差异待补 ' + receiptText(amount) + ' ' + root.data.unit
}
const sourceIssues = computed(() => {
  if (action.value !== 'delivery') {
    const issues = sourceChanged.value ? [sourceChanged.value] : []
    if (action.value === 'plan' && source.value) {
      if (protectedByLock(currentWorkspace.value.posting_window, source.value))
        issues.push('原放产月份已锁账，请先核对原期。')
      if (day.value && day.value < source.value.business_date) issues.push('变更日不能早于原放产日')
      if (quantity.value && planNext.value === undefined) issues.push('请输入不小于零的计划数量')
    }
    if (action.value === 'decision' && request.value) {
      if (approve.value && blockApproval(request.value)) issues.push(blockApproval(request.value))
      if (request.value.business_date && day.value < request.value.business_date)
        issues.push('审批日不能早于申请日 ' + request.value.business_date)
    }
    if (action.value === 'attribution' && source.value) {
      if (!checking.value && state.value?.ordinary_impact === null)
        issues.push('原实收已变化，请返回重新选择有效批次。')
      if (protectedByLock(currentWorkspace.value.posting_window, source.value))
        issues.push('原实收所属期间已锁账，请先核对原期。')
      if (day.value && day.value < source.value.business_date) issues.push('办理日不能早于原实收日')
      if (allocations.value.length > 1 && !maySplit.value) issues.push('本单不能拆分归属，请按原实收整笔核对')
      let total = 0n
      for (const a of allocations.value) {
        const q = receiptMicros(a.quantity, false)
        if (q !== undefined) total += q
        else if (a.quantity) issues.push('每行归属量须为有效正数')
        if (!a.release_id) continue
        const r = releases.value.find((x) => x.id === a.release_id)
        if (
          !r ||
          !releaseChoices(source.value).some((x) => x.id === a.release_id) ||
          attributionIneligible(r, source.value)
        )
          issues.push(
            '目标无法关联：' +
              (r
                ? releaseIdentity(r.id) + ' · ' + (attributionIneligible(r, source.value) || '产品、工序或单位不符')
                : '原放产已变化'),
          )
      }
      const original = receiptMicros(source.value.data.quantity, false)
      if (
        original !== undefined &&
        allocations.value.every((a) => receiptMicros(a.quantity, false) !== undefined) &&
        total !== original
      )
        issues.push('归属量合计须等于原实收 ' + source.value.data.quantity + ' ' + source.value.data.unit)
      if (
        new Set(allocations.value.map((a) => a.release_id).filter(Boolean)).size !==
        allocations.value.filter((a) => a.release_id).length
      )
        issues.push('同一放产明细请合并数量')
    }
    if (action.value === 'outside-attribution' && outsideMismatch.value) issues.push(outsideMismatch.value)
    if (['attribution', 'outside-attribution'].includes(action.value || '') && existingRequest.value)
      issues.push('这笔原收货已有待审批申请')
    return issues
  }
  const notes: string[] = sourceChanged.value ? [sourceChanged.value] : [],
    docs = currentWorkspace.value.documents
  const totals = new Map<string, bigint>()
  lines.value.forEach((l, i) => {
    const n = receiptMicros(l.actual_quantity, false)
    if (l.supplement_of) {
      const root = supplementReceipt(l)
      if (
        !root ||
        !sameSender(root) ||
        root.data.item_code !== l.item_code ||
        root.data.unit !== l.unit ||
        root.data.process_state !== l.process_state ||
        (root.data.release_id || '') !== l.release_id
      ) {
        notes.push('第 ' + deliveryLineNumber(l, i) + ' 行：原补送凭证已变化，请回原单核对')
        return
      }
      const max = root.supplement_pending === undefined ? undefined : receiptMicros(root.supplement_pending, true)
      if (n !== undefined) totals.set(root.id, (totals.get(root.id) || 0n) + n)
      if (max === 0n) notes.push('第 ' + deliveryLineNumber(l, i) + ' 行：原差异已补清，不能再次补送')
      else if (max === undefined || (totals.get(root.id) || 0n) > max)
        notes.push(
          '第 ' +
            deliveryLineNumber(l, i) +
            ' 行：本次合计超过原差异当前待补 ' +
            (root.supplement_pending || '待核') +
            ' ' +
            l.unit,
        )
    }
    if (l.release_id) {
      const r = docs.find((x) => x.id === l.release_id && !x.reversed && x.kind === 'SEMI_RELEASE')
      if (!r || r.data.item_code !== l.item_code || r.data.unit !== l.unit || r.data.process_state !== l.process_state)
        notes.push('第 ' + deliveryLineNumber(l, i) + ' 行：原放产身份已变化，请返回核对')
    }
    if (l.receipt_class === 'REWORK') {
      const candidates = matchedSends(l)
      const original = l.original_id
        ? sends.value.find((r) => r.id === l.original_id)
        : candidates.length === 1
          ? candidates[0]
          : undefined
      if (l.original_id && (!original || !sameSender(original)))
        notes.push('第 ' + deliveryLineNumber(l, i) + ' 行的交接方或原送修已变化，请重新选择')
      if (original) {
        if (day.value && day.value < original.business_date)
          notes.push('第 ' + deliveryLineNumber(l, i) + ' 行的回仓日不能早于原送修日 ' + original.business_date)
        const max = pendingRepair(original)
        if (n !== undefined) totals.set(original.id, (totals.get(original.id) || 0n) + n)
        if ((totals.get(original.id) || 0n) > max)
          notes.push(
            '第 ' +
              deliveryLineNumber(l, i) +
              ' 行合计超过原送修 ' +
              (semiVoucher(original.data.source_no) || original.business_date) +
              ' 待回 ' +
              receiptText(max) +
              ' ' +
              original.data.unit,
          )
      }
    }
    if (l.location_id && !validLoc.value.some((x) => x.id === l.location_id))
      notes.push('第 ' + deliveryLineNumber(l, i) + ' 行：原选仓位已不可用，请重新选择')
  })
  return [...new Set(notes)]
})
async function rereadOriginal() {
  if (busy.value || rereading.value || pending.value) return
  const ticket = scope.readTicket()
  rereading.value = true
  confirmed.value = false
  rereadNote.value = ''
  try {
    const w = await api.workspace('semi', false, true)
    const f = (await http.get<Flow>(endpoint, { params: receiptParams() })).data
    if (!scope.validRead(ticket) || !action.value) return
    if (w.revision !== (f.business_revision ?? f.revision)) {
      rereadNote.value = '两次读取期间账本又变化，请再次重新读取原单。'
      return
    }
    refreshedWorkspace.value = w
    state.value = f
    if (source.value) {
      const previous = source.value,
        now = w.documents.find((r) => r.id === previous.id && !r.reversed)
      if (!now || (action.value !== 'delivery' && JSON.stringify(now.data) !== JSON.stringify(previous.data)))
        sourceChanged.value = '原单内容已变化，请取消后由最新原单重新办理。'
      else source.value = now
    }
    if (action.value === 'decision') {
      const latest = f.requests.find((r) => r.id === request.value?.id && r.data.status === 'PENDING')
      if (latest) request.value = latest
      else sourceChanged.value = '原申请已由其他人员办完，请返回核对。'
    }
    rereadRequired.value = false
    error.value = ''
    rereadNote.value = '已重新读取原单，填写已保留。'
    if (action.value === 'delivery' && !sourceIssues.value.length) {
      void nextTick(() => {
        if (!rereading.value && scope.validRead(ticket) && action.value === 'delivery') {
          const confirm = verificationInput.value
          if (confirm && !confirm.disabled) confirm.focus()
        }
      })
    }
  } catch (e) {
    if (scope.validRead(ticket)) rereadNote.value = getApiErrorMessage(e) + '；尚未重新读取成功，不能提交。'
  } finally {
    if (scope.validRead(ticket)) rereading.value = false
  }
}
function verifiedOriginalUnit(line: Line) {
  // The list of selectable plans excludes withdrawals. Open paperwork can
  // still reference a valid release whose current plan has gone down to zero.
  if (line.release_id)
    return currentWorkspace.value.documents.find(
      (r) => r.kind === 'SEMI_RELEASE' && !r.reversed && r.id === line.release_id,
    )?.data.unit
  if (line.supplement_of) return supplementReceipt(line)?.data.unit
  if (reissueId.value) return reissueOptions.value.find((o) => o.id === reissueId.value)?.doc.data.unit
  return undefined
}
// Reissuing a reversed line is the one case where an existing paper is expected.
const deliveryPaperIssue = computed(() => {
  if (action.value !== 'delivery') return
  if (reissueId.value) {
    const option = reissueOptions.value.find((o) => o.id === reissueId.value)
    if (!option || lines.value.length !== 1 || lines.value[0]?.line !== option.line)
      return '该行已变化，请返回核对原凭证'
    if (option.reversed_on > day.value) return '重办日期不能早于该行冲销日 ' + option.reversed_on
    return
  }
  if (priorDelivery.value?.reversed_on) return '重办日期不能早于整张原单冲销日 ' + priorDelivery.value.reversed_on
  if (priorDelivery.value || priorRecord.value) return '已登记过这张交接凭证，请核对原收货记录'
})
const missingDelivery = computed(() => {
  if (action.value !== 'delivery') return []
  const notes: string[] = []
  if (deliveryPaperIssue.value) notes.push(deliveryPaperIssue.value)
  if (!day.value) notes.push('业务日期')
  if (!paper.value) notes.push('本趟有效交接凭证')
  if (!sender.value) notes.push('实际交接方')
  lines.value.forEach((l, i) => {
    const missing: string[] = []
    if (!l.item_code || !l.item_name) missing.push(manualProduct(l) ? '产品编码和名称' : '请选择产品或按纸单填写')
    else {
      if (!l.process_state) missing.push('请选择工序')
      if (!l.unit) missing.push('请选择原单位')
    }
    if (l.receipt_class === 'NORMAL') {
      const originalUnit = verifiedOriginalUnit(l)
      const issue = semiMaterialIssue(
        currentWorkspace.value.master_records || [],
        { ...l, counterparty: sender.value },
        originalUnit,
      )
      if (issue) missing.push(issue)
    }
    if (l.separateReport && receiptMicros(l.reported_quantity, true) === undefined) missing.push('有效原报数')
    if (receiptMicros(l.actual_quantity, false) === undefined) missing.push('有效实点数')
    const d = diffFor(l)
    if (d !== undefined && d !== 0n && !l.difference_reason) missing.push('差异核实原因')
    if (!l.location_id) missing.push('正式仓位')
    if (packFor(l).blocking) missing.push(packFor(l).status)
    if (missing.length) notes.push('第 ' + deliveryLineNumber(l, i) + ' 行：' + missing.join('、'))
  })
  notes.push(...sourceIssues.value)
  if (needsConfirmation.value && !confirmed.value) notes.push('复核差异或重读结果')
  return notes
})
const unitTotals = computed(() => {
  const totals = new Map<string, bigint>()
  for (const line of lines.value) {
    const actual = receiptMicros(line.actual_quantity, false)
    if (line.unit && actual !== undefined) totals.set(line.unit, (totals.get(line.unit) || 0n) + actual)
  }
  return Array.from(totals, ([unit, quantity]) => receiptText(quantity) + ' ' + unit).join('、')
})
// A supplementary or corrected receipt is opened from its paper, not the
// tracking list. Its valid release still determines the plan warning.
const deliveryPlan = computed(() => {
  if (action.value !== 'delivery' || staleDelivery.value) return
  const id = lines.value.find((l) => l.receipt_class === 'NORMAL' && l.release_id)?.release_id
  if (!id) return
  return currentWorkspace.value.documents.find((r) => r.kind === 'SEMI_RELEASE' && !r.reversed && r.id === id)
})
const linkedPreview = computed(() => {
  const r = action.value === 'delivery' ? deliveryPlan.value : source.value
  if (!r) return
  const pr = currentWorkspace.value.order_progress?.find((p) => p.release_id === r.id)
  const plan = receiptMicros(r.data.quantity, true),
    prior = pr && receiptMicros(pr.received, true)
  if (plan === undefined || prior === undefined) return
  const additional = lines.value
    .filter((l) => l.receipt_class === 'NORMAL' && l.release_id === r.id)
    .reduce((n, l) => n + (receiptMicros(l.actual_quantity, false) ?? 0n), 0n)
  const resulting = prior + additional
  return {
    prior: receiptText(prior),
    beforePending: receiptText(plan > prior ? plan - prior : 0n),
    plan: receiptText(plan),
    result: receiptText(resulting),
    pending: receiptText(plan > resulting ? plan - resulting : 0n),
    extra: receiptText(resulting > plan ? resulting - plan : 0n),
  }
})
const maySplit = computed(() => {
  const row = source.value
  if (!row || row.data.release_id) return false
  const stock = currentWorkspace.value.stock.find((s) => s.id === row.id)
  if (stock && receiptMicros(stock.quantity, true) !== receiptMicros(row.data.quantity, true)) return false
  return !currentWorkspace.value.documents.some((r) => !r.reversed && r.data.batch_id === row.id)
})
import { linkedIssueRequest } from './semiAttribution'
const requestForSource = computed(() => linkedIssueRequest(source.value, currentWorkspace.value))
function attributionIneligible(r: WarehouseDocument, row?: WarehouseDocument) {
  return unavailableRelease(r, row, currentWorkspace.value, requestForSource.value)
}
const changedOrders = computed(() => {
  const original = source.value
  if (!original || action.value !== 'attribution') return []
  const delta = receiptMicros(original.data.quantity, true)
  if (delta === undefined || !allocations.value.some((a) => a.release_id)) return []
  const moves = [
    ...(original.data.release_id ? [{ id: original.data.release_id, delta: -delta }] : []),
    ...allocations.value
      .filter((a) => a.release_id)
      .map((a) => ({ id: a.release_id, delta: receiptMicros(a.quantity, true) ?? 0n })),
  ]
  return moves.map((change) => changeInProgress(currentWorkspace.value, change.id, change.delta))
})
const outsideChoices = computed(() => {
  const rows = currentWorkspace.value.documents
  const old = rows.find((r) => r.id === source.value?.data.task_id)
  if (!old) return []
  const used = new Set(
    rows
      .filter((r) => !r.reversed && ['PROCESS_SEND', 'PROCESS_RETURN', 'PROCESS_ARRIVAL'].includes(r.kind))
      .map((r) => r.data.task_id),
  )
  const dispatchDay = rows
    .filter((r) => r.kind === 'PROCESS_SEND' && !r.reversed && r.data.task_id === old.id)
    .map((r) => r.business_date)
    .sort()[0]
  return rows.filter(
    (t) =>
      t.kind === 'TASK' &&
      !t.reversed &&
      !t.closed &&
      t.data.task_origin === 'EXTERNAL' &&
      t.id !== old.id &&
      !used.has(t.id) &&
      t.data.semi_processor_id === old.data.semi_processor_id &&
      t.data.item_code === old.data.item_code &&
      t.data.item_name === old.data.item_name &&
      t.data.unit === old.data.unit &&
      t.data.process_state === old.data.process_state &&
      t.data.purpose === old.data.purpose &&
      (t.data.release_id || '') === (old.data.release_id || '') &&
      (!!old.data.release_id || (t.data.production_no || '') === (old.data.production_no || '')) &&
      (!dispatchDay || t.business_date <= dispatchDay) &&
      !protectedByLock(currentWorkspace.value.posting_window, t),
  )
})
const outsideMismatch = computed(() => {
  if (action.value !== 'outside-attribution' || !source.value) return ''
  const key = source.value.data.task_id,
    rows = currentWorkspace.value.documents
  if (!key || !rows.some((t) => t.id === key && !t.closed && !t.reversed))
    return '原任务已变更或结案，请先核对原加工任务。'
  const sends = new Set(source.value.data.processing_allocations?.map((r) => r.send_id) ?? [])
  if (
    rows.some(
      (r) =>
        !r.reversed &&
        ((r.data.task_id === key &&
          ((r.kind === 'PROCESS_SEND' && !sends.has(r.id)) ||
            (r.kind === 'PROCESS_RETURN' && r.id !== source.value!.id) ||
            (r.kind === 'PROCESS_ARRIVAL' && r.id !== source.value!.data.arrival_id))) ||
          (r.kind === 'RETURN' && sends.has(r.data.original_id))),
    )
  )
    return '这张委外单还有其他交接或退料，不能只移动这一笔。请核对原发出、到厂与点收。'
  if (!outsideChoices.value.length)
    return '暂无符合条件的目标委外单。请核对加工厂、产品、工序、生产归属和发料日期，目标单须尚未交接。'
  return targetTask.value && !outsideChoices.value.some((t) => t.id === targetTask.value)
    ? '目标委外单已变化，请重新核对。'
    : ''
})
const attributionEvidenceKey = computed(() =>
  JSON.stringify([
    day.value,
    quantity.value,
    supplierTotal.value,
    financeBasis.value,
    evidence.value,
    reason.value,
    allocations.value,
    targetTask.value,
    sendId.value,
    approve.value,
  ]),
)
watch(
  attributionEvidenceKey,
  () => {
    if (action.value && action.value !== 'delivery' && !pending.value) {
      confirmed.value = false
      if (!rereadRequired.value) error.value = ''
    }
  },
  { flush: 'sync' },
)
function releaseChoices(row?: WarehouseDocument) {
  return releases.value.filter(
    (r) =>
      !row ||
      (r.data.item_code === row.data.item_code &&
        r.data.unit === row.data.unit &&
        r.data.process_state === row.data.process_state),
  )
}
function releaseIdentity(id: string) {
  return originalFacts(currentWorkspace.value.documents.find((x) => x.id === id)) || '原放产明细待核'
}
const strictReasons = computed(() => {
  const d = source.value?.data
  if (!d || action.value !== 'attribution') return []
  const notes = []
  if (d.release_id) return ['主管批准后才会调整两单进度，实际库存不变。']
  for (const a of allocations.value) {
    const t = releases.value.find((r) => r.id === a.release_id)?.data
    if (!t) continue
    const paperOrder = d.receipt_order_ref || d.production_no
    if (paperOrder && paperOrder !== t.production_no)
      notes.push('纸单生产单号 ' + paperOrder + ' 与目标不一致，需主管核对原件。')
    const missing = [
      ['部位', d.part, t.part],
      ['客户依据', d.customer_ref, t.semi_customer],
      ['计价依据', d.price_ref, t.semi_price_reference],
    ]
      .filter(([, x, y]) => !x || x !== y)
      .map(([label]) => label)
    if (missing.length) notes.push(missing.join('、') + '缺失或不一致，需主管审批。')
  }
  return [...new Set(notes)]
})
const lockWarning = computed(() => {
  const current = state.value
  const window = current && 'posting_window' in current ? current.posting_window : props.workspace.posting_window
  return postingWarning(window, day.value, action.value === 'delivery' ? 'RECEIPT' : 'NATURAL')
})
// Present the first blocking line once, beside the disabled action. Other issues stay with the form.
const deliveryFooterIssue = computed(() =>
  action.value === 'delivery' &&
  !pending.value &&
  !discardAsked.value &&
  !reviewReminder.value &&
  !lockWarning.value &&
  !staleDelivery.value &&
  !deliveryPaperIssue.value
    ? sourceIssues.value[0]
    : undefined,
)
const inlineSourceIssues = computed(() => {
  // The old snapshot cannot tell the keeper how much remains after a concurrent update.
  if (staleDelivery.value) return []
  return deliveryFooterIssue.value ? sourceIssues.value.slice(1) : sourceIssues.value
})
const {
  facts: outsideFacts,
  loading: checkingOutside,
  message: outsideError,
  retry: retryOutside,
} = useOutsideImpact(
  () => {
    if (
      action.value !== 'outside-attribution' ||
      !source.value ||
      !targetTask.value ||
      !day.value ||
      !state.value ||
      outsideMismatch.value ||
      existingRequest.value ||
      rereadRequired.value ||
      rereading.value ||
      pending.value ||
      lockWarning.value ||
      sourceChanged.value ||
      checking.value
    )
      return
    return {
      original_id: source.value.id,
      target_task_id: targetTask.value,
      business_date: day.value,
      revision: state.value.revision,
    }
  },
  () => {
    rereadRequired.value = true
    rereadNote.value = '核对期间原单或相关业务有变化，请重新读取原单。'
  },
)
const supplierMismatch = computed(
  () =>
    !!(
      outsideFacts.value?.replacement &&
      supplierTotal.value &&
      cents(supplierTotal.value) !== cents(outsideFacts.value.replacement.supplier_total)
    ),
)
watch(
  targetTask,
  () => {
    supplierTotal.value = ''
  },
  { flush: 'sync' },
)
watch(
  outsideFacts,
  () => {
    if (action.value === 'outside-attribution' && !pending.value) confirmed.value = false
  },
  { flush: 'sync' },
)
function command(): Command | undefined {
  if (
    lockWarning.value ||
    checking.value ||
    !state.value ||
    !action.value ||
    (needsConfirmation.value && !confirmed.value) ||
    missingAttribution.value.length > 0 ||
    rereadRequired.value ||
    rereading.value ||
    sourceIssues.value.length ||
    (action.value === 'delivery' && (!validLoc.value.length || missingDelivery.value.length))
  )
    return
  const base = {
    factory_id: 'huakang-c',
    request_id: warehouseRequestId(),
    expected_revision: state.value.revision,
    business_date: day.value,
    confirmed: true,
  }
  if (action.value === 'delivery')
    return {
      ...base,
      paper: paper.value,
      ...(reissueId.value ? { replace_receipt_id: reissueId.value } : {}),
      ...(sourceTableMonth.value ? { source_table_month: sourceTableMonth.value } : {}),
      sender: sender.value,
      source_department: department.value,
      rows: lines.value.map(commandLine),
    }
  if (action.value === 'plan')
    return {
      ...base,
      release_id: source.value?.id,
      quantity: quantity.value,
      evidence: evidence.value,
      reason: reason.value,
    }
  if (action.value === 'attribution')
    return {
      ...base,
      original_id: source.value?.id,
      allocations: allocations.value.map((l) => ({ ...l })),
      evidence: evidence.value,
      reason: reason.value,
    }
  if (action.value === 'outside-attribution')
    return {
      ...base,
      original_id: source.value?.id,
      target_task_id: targetTask.value,
      evidence: evidence.value,
      reason: reason.value,
      ...(outsideFacts.value?.replacement
        ? { replace_statement_id: outsideFacts.value.replacement.statement_id, supplier_total: supplierTotal.value }
        : {}),
    }
  if (action.value === 'decision')
    return {
      ...base,
      original_id: request.value?.id,
      approve: approve.value,
      reason: reason.value,
      ...(replaceApproval.value ? { unsettled_unpaid: confirmed.value, finance_basis: financeBasis.value } : {}),
    }
  return { ...base, original_id: source.value?.id, send_id: sendId.value, reason: reason.value }
}
async function submit() {
  const data = pending.value?.payload || command(),
    path = (pending.value?.action || action.value) as string
  if (!data || busy.value || (!pending.value && discardAsked.value)) return
  const ticket = scope.start(path, data)
  if (!ticket) return
  busy.value = true
  error.value = ''
  try {
    const r = await http.post(endpoint + '/' + path, data)
    if (scope.valid(ticket)) {
      scope.finish(ticket)
      lastSavedId.value = path === 'delivery' ? r.data.data?.document_ids?.[0] || '' : ''
      latestRequest.value = ['attribution', 'outside-attribution'].includes(path) ? r.data.id || '' : ''
      message.value =
        path === 'delivery'
          ? data.replace_receipt_id && Array.isArray(data.rows) && data.rows[0]?.line
            ? '已重办第 ' + data.rows[0].line + ' 行，同趟其他行不变。'
            : '实收已登记。原报数、实点及差异保留，可查原入库记录。'
          : path === 'decision' && data.unsettled_unpaid
            ? '原账单已由新版替代，整单应付已重核，实物数量未变。'
            : path === 'decision'
              ? data.approve
                ? '已批准归属更正，实物库存未变。'
                : '已驳回，原归属和库存未变。'
              : path === 'attribution' || path === 'outside-attribution'
                ? r.data.data?.status === 'PENDING'
                  ? '申请已提交主管，未改库存或归属。'
                  : '归属已更新，未重复入库。'
                : '原单处理已登记，保留历史和经办依据。'
      action.value = undefined
      emit('opened', false)
      emit('saved')
      await load()
    }
  } catch (e) {
    if (scope.valid(ticket)) {
      if (!uncertainSemiCommand(e)) scope.finish(ticket)
      error.value = uncertainSemiCommand(e) ? '结果未明，请用原内容核对重试，勿重复录入。' : getApiErrorMessage(e)
      if (!scope.pending.value) {
        if ((e as { response?: { status?: number } })?.response?.status === 409) {
          rereadRequired.value = true
          confirmed.value = false
          rereadNote.value = '本次未入账，填写已保留。请重新读取原单，不会自动重发。'
        } else await load()
      }
    }
  } finally {
    if (scope.validRead(ticket) || !scope.pending.value) busy.value = false
  }
}
watch(
  scope.identity,
  () => {
    epoch++
    state.value = undefined
    busy.value = false
    action.value = undefined
    reset()
    message.value = ''
    lastSavedId.value = ''
    latestRequest.value = ''
    emit('opened', false)
    void load()
  },
  { flush: 'sync' },
)
watch(
  () => props.workspace.revision,
  (v, old) => {
    if (action.value && !pending.value && v !== old) {
      confirmed.value = false
      rereadRequired.value = true
      rereadNote.value = '账本已更新，填写已保留。请重新读取原单。'
    }
    void load()
  },
)
onBeforeUnmount(() => epoch++)
void load()
const canOpenDelivery = computed(() => operate.value && !busy.value && !frozen.value)
const priorReceipt = computed(() => {
  const id = priorDelivery.value?.data.lines[0]?.id
  return id ? currentWorkspace.value.documents.find((r) => r.id === id) : priorRecord.value
})
async function viewPrior() {
  const row = priorReceipt.value
  if (!row || !(await canLeave()) || priorReceipt.value !== row) return
  finishClose()
  await nextTick()
  emit('inspect', row)
}
defineExpose({ canOpenDelivery, openDelivery, openPlan, openAttribution, openSupplement, openOutside })
const decisionPrompt = useTemplateRef<InstanceType<typeof SemiDecisionDialog>>('decisionPrompt')
</script>
<template>
  <section
    class="f2-section"
    :class="{ 'f2-inline': mode !== 'corrections' && !message && !error && !pending }"
    :aria-label="mode === 'corrections' ? '归属更正审批' : '交接收货与归属'"
  >
    <SemiDecisionDialog ref="decisionPrompt" />
    <p v-if="message" role="status">
      {{ message }}
      <RouterLink
        v-if="lastSavedId"
        :to="{
          path: '/modules/pmc-warehouse/semi-finished-warehouse/receipts',
          query: { factory: 'huakang-c', view: 'history', record: lastSavedId },
        }"
        >查看本次原收货 ↗</RouterLink
      ><RouterLink v-else-if="latestRequest" :to="reviewLink(latestRequest)">查看本次归属处理 ↗</RouterLink>
    </p>
    <p v-if="error && !action" role="alert" class="f2-error">{{ error }}</p>
    <p v-if="pending" role="status">
      尚未确认是否办成，已保留本单。请先查看上次提交。<Button variant="outline" size="sm" @click="restore"
        >查看上次提交</Button
      >
    </p>
    <template v-if="mode === 'corrections'">
      <div class="f2-head">
        <h2>归属更正审批</h2>
        <Button variant="outline" :disabled="busy || checking" @click="load">刷新</Button>
      </div>
      <SemiReviewFocus
        v-if="focusedReview && state"
        :loading="checking"
        :exists="!!focusRow"
        :matches="!!requests.length"
        :search="search"
        @all="allReviews"
        @clear-search="emit('clear-search')"
      />
      <div v-if="!focusedReview" class="f2-review-tools">
        <label
          >审批状态<select v-model="approvalStatus">
            <option value="">全部状态</option>
            <option value="PENDING">待审批</option>
            <option value="APPROVED">已办理</option>
            <option value="REJECTED">已驳回</option>
          </select></label
        >
        <Button variant="ghost" :disabled="!approvalStatus && !search" @click="allReviews">清空筛选</Button>
        <span>{{ requests.length }} 笔</span>
      </div>
      <p v-if="checking && !state" class="f2-review-empty" role="status">正在读取申请与原单…</p>
      <p v-else-if="!focusedReview && state && !requests.length" class="f2-review-empty">
        {{ approvalStatus === 'PENDING' ? '暂无待审批的归属更正申请。' : '没有匹配的归属更正申请。' }}
      </p>
      <article
        v-for="r in requests"
        :key="r.id"
        :id="'attribution-' + r.id"
        tabindex="-1"
        class="f2-request"
        :class="{ 'f2-focus': selectedReview === r.id }"
      >
        <SemiAttributionFacts :row="r" :workspace="currentWorkspace" :show-amounts="correct">
          <RouterLink
            class="f2-link"
            :to="{
              path: '/modules/pmc-warehouse/semi-finished-warehouse/receipts',
              query: {
                factory: 'huakang-c',
                view: r.data.scope === 'OUTSIDE' ? 'processing' : 'history',
                ...(r.data.scope === 'OUTSIDE' ? { processing_lane: 'returns' } : {}),
                record: r.data.original_id,
              },
            }"
            >查看原收货 ↗</RouterLink
          >
        </SemiAttributionFacts>
        <div v-if="correct && r.data.status === 'PENDING'" class="f2-review-actions">
          <span v-if="blockApproval(r)">{{ blockApproval(r) }}</span>
          <Button v-else size="sm" :disabled="busy || checking || !!pending" @click="openDecision(r, true)"
            >审批确认</Button
          >
          <Button
            size="sm"
            :disabled="busy || checking || !!pending"
            variant="destructive"
            @click="openDecision(r, false)"
            >驳回</Button
          >
        </div>
      </article>
    </template>
    <WarehouseDetailDialog
      v-if="action"
      @open-auto-focus="focusPaper"
      :title="title"
      :icon="ClipboardList"
      wide
      close-label="关闭交接处理"
      @close="close"
    >
      <form id="f2-flow-form" @submit.prevent="submit">
        <template v-if="pending"
          ><p>请核对下列单据。用原内容重试不会重复入账。</p>
          <p>
            {{ pending.payload.business_date }} ·
            {{ pending.payload.paper || pending.payload.evidence || '原单核对' }} ·
            {{ pending.payload.sender || pending.payload.reason }}
          </p>
          <p v-for="(l, i) in (pending.payload.rows as Line[]) || []" :key="i">
            {{ l.line }} · {{ l.item_name }} · 原报 {{ l.reported_quantity }} / 实点 {{ l.actual_quantity }}
            {{ l.unit }}
          </p></template
        >
        <fieldset
          v-else
          class="f2-fields"
          :class="{
            'f2-delivery-grid': action === 'delivery',
            'f2-attribution-grid':
              action === 'attribution' || action === 'decision' || action === 'outside-attribution',
          }"
          :disabled="busy"
        >
          <label class="f2-date"
            >{{ action === 'attribution' ? '本次办理日' : action === 'decision' ? '审批日期' : '业务日期'
            }}<input v-model="day" type="date" required
          /></label>
          <template v-if="action === 'delivery'">
            <label class="f2-paper"
              >本趟有效交接凭证<input
                aria-label="本趟有效交接凭证"
                v-model.trim="paper"
                :readonly="!!reissueId"
                required
                maxlength="128" /></label
            ><label v-if="!supplementSource && !reissueId" class="f2-sender"
              >实际交接方<SemiCatalogField
                label="实际交接方"
                v-model="sender"
                :records="catalogPartners || []"
                required
                allow-paper
                :max-length="255"
            /></label>
            <p v-else class="f2-locked-party">
              原交接方：<strong>{{ sender }}</strong>
            </p>
            <div v-if="reissueId" class="f2-prior" role="status">
              <strong>仅重办已冲销的第 {{ lines[0]?.line }} 行，同趟其他行不变。</strong>
              <p v-if="lines[0]?.receipt_class === 'REWORK'">已带回原返修结果，请核对实点数量、仓位和是否仍不良。</p>
              <p v-else>按原纸单重新核对实点数量和仓位。</p>
              <Button type="button" size="sm" variant="outline" @click="exitReissue">返回原填写</Button>
            </div>
            <div v-else-if="priorDelivery" class="f2-prior" role="alert">
              <strong>{{ sender }} 的 {{ semiVoucher(priorDelivery.data.source_no) }} 已登记，请勿重复收货。</strong>
              <p>
                {{ priorDelivery.business_date
                }}<span v-if="priorDelivery.actor_name"> · 经办 {{ priorDelivery.actor_name }}</span
                ><span v-if="priorDelivery.occurred_at">
                  · 登记于 {{ formatBusinessDateTime(priorDelivery.occurred_at) }}</span
                >
              </p>
              <p v-for="(label, i) in priorLines" :key="i">{{ label }}</p>
              <div v-for="option in reissueOptions" :key="option.id">
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  :disabled="!day || day < option.reversed_on"
                  @click="reissue(option)"
                >
                  重办第 {{ option.line }} 行 · {{ deliveryProduct(option.doc) }}
                </Button>
                <small v-if="!day || day < option.reversed_on">业务日不能早于冲销日 {{ option.reversed_on }}</small>
              </div>
              <Button v-if="priorReceipt" type="button" size="sm" variant="outline" @click="viewPrior"
                >查看原入库记录</Button
              >
              <RouterLink
                v-else-if="priorDelivery.data.lines[0]"
                :to="{
                  path: '/modules/pmc-warehouse/semi-finished-warehouse/receipts',
                  query: { factory: 'huakang-c', view: 'history', record: priorDelivery.data.lines[0].id },
                }"
                >查看原入库记录 ↗</RouterLink
              >
            </div>
            <div v-else-if="priorRecord" class="f2-prior" role="alert">
              <strong
                >{{ sender }} 的 {{ semiVoucher(priorRecord.data.source_no) }}
                {{
                  priorRecord.kind === 'PROCESS_ARRIVAL'
                    ? '已登记到厂，请沿加工原单点收'
                    : '已有入库记录，请勿重复收货'
                }}。</strong
              >
              <p>
                {{ priorRecord.business_date }} · {{ deliveryProduct(priorRecord) }} · {{ priorRecord.data.quantity }}
                {{ priorRecord.data.unit }} · 经办 {{ priorRecord.actor_name }}
              </p>
              <Button type="button" size="sm" variant="outline" @click="viewPrior">查看原记录</Button>
            </div>
            <p v-if="deliveryPlan" class="f2-source-summary">
              沿放产原单 {{ deliveryPlan.data.production_no }} /
              {{ deliveryPlan.data.part }} 收货。原明细自动带出。<span v-if="linkedPreview">
                · 计划 {{ linkedPreview.plan }} / 已收 {{ linkedPreview.prior }} / 尚欠
                {{ linkedPreview.beforePending }} {{ deliveryPlan.data.unit }}</span
              >
            </p>
            <p v-if="deliveryPlan && Number(deliveryPlan.data.quantity) === 0" class="f2-wide f2-impact" role="status">
              生产计划已取消。交货单仍有效时，凭有效原单核对在途货，能退则退，不能退就按实际收到的数量登记。
            </p>
            <p
              v-else-if="
                deliveryPlan &&
                Number(currentWorkspace.order_progress?.find((p) => p.release_id === deliveryPlan?.id)?.previous_plan) >
                  Number(deliveryPlan.data.quantity)
              "
              class="f2-wide f2-impact"
              role="status"
            >
              放产已减量，原订单未自动取消。请凭有效原单按实收退。
            </p>
            <div v-for="(l, i) in lines" :key="l.line" class="f2-line">
              <header>
                <strong>{{ reissueId ? '重办 · 原第 ' + l.line + ' 行' : '实收 · 自动明细 ' + (i + 1) }}</strong
                ><span v-if="l.supplement_of">{{ supplementLabel(l) }}</span
                ><Button v-if="lines.length > 1" size="sm" variant="ghost" @click="lines.splice(i, 1)">移除</Button>
              </header>
              <label class="f2-class"
                >收货类别<select
                  v-model="l.receipt_class"
                  :disabled="!!l.supplement_of || !!reissueId"
                  @change="chooseClass(l)"
                >
                  <option value="NORMAL">正常货</option>
                  <option value="REWORK">返修回仓</option>
                </select></label
              >
              <label v-if="!source && !l.supplement_of && !reissueId"
                >来源类型<select v-model="l.origin">
                  <option value="UNKNOWN">暂不明确</option>
                  <option value="PRODUCTION">生产</option>
                  <option value="PURCHASE">采购（待核采购原单）</option>
                  <option value="OUTSIDE">委外（无本仓原发才用此入口）</option>
                  <option value="INTERNAL">内部加工</option>
                  <option value="OTHER">其他</option>
                </select></label
              >
              <label v-if="l.receipt_class === 'REWORK'"
                >原送修（按凭证选择；不清楚可暂挂）<select
                  v-model="l.original_id"
                  :disabled="!!reissueId"
                  @change="chooseSend(l)"
                >
                  <option value="">
                    {{
                      matchedSends(l).length === 1
                        ? '将关联：' + matchedSends(l)[0]?.data.source_no
                        : '待关联 / 核对身份'
                    }}
                  </option>
                  <option v-for="s in sends.filter((s) => !sender || sameSender(s))" :key="s.id" :value="s.id">
                    {{ s.data.source_no }} / {{ sendIdentity(s).production_no || '单号未明' }} /
                    {{ sendIdentity(s).part || '部位未明' }} · {{ s.data.item_name }} · 待回
                    {{ receiptText(pendingRepair(s)) }} {{ s.data.unit }}
                  </option>
                </select></label
              >
              <p v-if="l.receipt_class === 'REWORK' && !l.original_id && matchedSends(l).length === 1">
                凭证身份唯一：{{ matchedSends(l)[0]?.data.source_no }} · 待回
                {{ receiptText(pendingRepair(matchedSends(l)[0]!)) }} {{ l.unit }}。
              </p>
              <p v-else-if="reissueId && l.receipt_class === 'REWORK' && !l.original_id" role="status">
                本行原来未关联送修。重办后按原凭证继续核对送修单。
              </p>
              <p v-else-if="l.receipt_class === 'REWORK' && !l.original_id" role="status">
                尚未唯一核对原送修；按实收入待关联，可选原单或分行分配。
              </p>
              <label
                v-if="
                  hasChoices &&
                  !reissueId &&
                  !l.supplement_of &&
                  !l.original_id &&
                  (!source || l.receipt_class === 'REWORK')
                "
                >产品与规格<select
                  :value="l.catalogChoice || ''"
                  :aria-label="'第 ' + deliveryLineNumber(l, i) + ' 行选择产品规格'"
                  @change="chooseProduct(l, $event)"
                >
                  <option value="">请选择</option>
                  <optgroup v-if="products.length" label="最近收货及放产">
                    <option v-for="r in products" :key="r.id" :value="r.id">
                      {{ [r.item_code, r.item_name, r.part, r.process_state].filter(Boolean).join(' · ') }} /
                      {{ r.unit }}
                    </option>
                  </optgroup>
                  <optgroup v-if="productChoices.length" label="产品档案">
                    <option v-for="r in productChoices" :key="'master:' + r.id" :value="'master:' + r.id">
                      {{ r.code }} · {{ r.name }} · {{ r.part || '部位待核' }}
                    </option>
                  </optgroup>
                  <option value="paper">其他 · 按纸单填写</option>
                </select></label
              >
              <template v-if="identityLocked(l)">
                <p :class="{ 'f2-product-summary': l.receipt_class === 'NORMAL' }">
                  {{
                    [l.item_code, l.item_name, l.part, l.process_state, l.unit, l.production_no]
                      .filter(Boolean)
                      .join(' · ')
                  }}
                </p>
                <details>
                  <summary>产品及原凭证详细资料</summary>
                  <dl class="f2-identity">
                    <div v-for="[label, value] in identityFacts(l)" :key="label">
                      <dt>{{ label }}</dt>
                      <dd>{{ value }}</dd>
                    </div>
                  </dl>
                </details>
              </template>
              <template v-else-if="manualProduct(l) || l.catalogChoice">
                <template v-if="manualProduct(l)">
                  <label
                    >产品编码<input
                      :aria-label="'第 ' + deliveryLineNumber(l, i) + ' 行产品编码'"
                      v-model.trim="l.item_code"
                      maxlength="128"
                      required
                  /></label>
                  <label>产品名称/规格<input v-model.trim="l.item_name" maxlength="255" required /></label>
                  <label>部位<input v-model.trim="l.part" maxlength="128" /></label>
                </template>
                <label
                  >工序<SemiCatalogField
                    :label="'第 ' + deliveryLineNumber(l, i) + ' 行工序'"
                    v-model="l.process_state"
                    :records="catalogStates || []"
                    required
                    allow-paper
                    :max-length="64"
                /></label>
                <label
                  >原单位<SemiCatalogField
                    :label="'第 ' + deliveryLineNumber(l, i) + ' 行原单位'"
                    v-model="l.unit"
                    :records="catalogUnits || []"
                    ledger
                    required
                    :allow-paper="!catalogUnits?.length"
                    :max-length="32"
                /></label>
                <label>纸单生产单号（选填）<input v-model.trim="l.production_no" maxlength="128" /></label>
              </template>
              <label
                >实点数量{{ l.unit ? '（' + l.unit + '）' : ''
                }}<input
                  data-actual-quantity
                  :aria-label="'第 ' + deliveryLineNumber(l, i) + ' 行实点数量'"
                  v-model.trim="l.actual_quantity"
                  required
                  inputmode="decimal"
                  placeholder="填现场实数"
              /></label>
              <label
                >与纸单核对<select
                  :aria-label="'第 ' + deliveryLineNumber(l, i) + ' 行与纸单核对'"
                  :value="l.separateReport ? 'difference' : 'same'"
                  @change="changeComparison(l, $event)"
                >
                  <option value="same">原报与实点一致</option>
                  <option value="difference">有差异，分开填</option>
                </select></label
              >
              <label
                >正式仓位<SemiLocationPicker
                  v-model="l.location_id"
                  :locations="validLoc"
                  :label="lines.length === 1 ? '目标仓位' : '第 ' + deliveryLineNumber(l, i) + ' 行目标仓位'"
              /></label>
              <label v-if="l.separateReport"
                >纸单原报数量<input
                  :aria-label="'第 ' + deliveryLineNumber(l, i) + ' 行纸单原报数量'"
                  v-model.trim="l.reported_quantity"
                  required
                  inputmode="decimal"
              /></label>
              <p v-if="diffFor(l) !== undefined && l.separateReport" class="f2-quantity-result" role="status">
                {{
                  diffFor(l) === 0n
                    ? '原报与实点一致'
                    : (diffFor(l)! < 0n
                        ? '实点少 ' + receiptText(-diffFor(l)!)
                        : '实点多 ' + receiptText(diffFor(l)!)) +
                      ' ' +
                      l.unit
                }}；本次入库 {{ receiptText(receiptMicros(l.actual_quantity, false)!) }} {{ l.unit }}
              </p>
              <label v-if="diffFor(l) !== undefined && diffFor(l) !== 0n"
                >差异核实原因<input v-model.trim="l.difference_reason" required
              /></label>
              <details class="f2-lot" :class="{ 'f2-extra-reference': !identityLocked(l) }">
                <summary>
                  批次（如有）{{ l.lot ? ' · ' + l.lot : ''
                  }}<template v-if="!identityLocked(l)">
                    ·
                    {{ !manualProduct(l) && l.catalogChoice && !listedPart(l) ? '部位、' : '' }}客户与计价依据</template
                  >
                </summary>
                <label
                  >批次<input
                    v-model.trim="l.lot"
                    :aria-label="'第 ' + deliveryLineNumber(l, i) + ' 行批次'"
                    maxlength="128"
                /></label>
                <template v-if="!identityLocked(l)">
                  <label v-if="!manualProduct(l) && l.catalogChoice && !listedPart(l)"
                    >部位<input v-model.trim="l.part" maxlength="128"
                  /></label>
                  <label>客户依据<input v-model.trim="l.customer_ref" maxlength="128" /></label>
                  <label>计价依据编号（非价格）<input v-model.trim="l.price_ref" maxlength="128" /></label>
                </template>
              </details>
              <SemiReceiptPacks
                v-model="l.receipt_packs"
                v-model:confirmed="l.confirmed_pack_difference"
                v-model:actual="l.actual_quantity"
                :disabled="busy"
                :unit="l.unit"
              />
              <label class="f2-check" v-if="l.receipt_class === 'REWORK'"
                ><input v-model="l.still_defective" type="checkbox" />仍不良（不可发）</label
              >
              <p
                v-if="receiptMicros(l.actual_quantity, false) !== undefined && l.receipt_class === 'REWORK'"
                role="status"
              >
                {{ l.original_id || matchedSends(l).length === 1 ? '按原送修记录回仓' : '先登记实物，待核对原送修' }}
              </p>
            </div>
            <Button v-if="!reissueId" type="button" variant="outline" @click="addLine(source)">＋ 同趟加行</Button>
            <p
              v-if="
                linkedPreview &&
                deliveryPlan &&
                unitTotals &&
                !sourceIssues.length &&
                !deliveryPaperIssue &&
                !lockWarning
              "
              role="status"
            >
              确认后该放产累计 {{ linkedPreview.result }}，尚欠 {{ linkedPreview.pending
              }}<span v-if="linkedPreview.extra !== '0'">，超计划 {{ linkedPreview.extra }}</span>
              {{ deliveryPlan.data.unit }}
            </p>
            <details class="f2-options">
              <summary>
                原表月份与来单部门{{ sourceTableMonth ? ' · 原表 ' + sourceTableMonth : ''
                }}{{ department ? ' · ' + department : '' }}
              </summary>
              <div>
                <label>原表月份（有依据才填）<input v-model="sourceTableMonth" type="month" /></label>
                <label
                  >来单部门（选填）<SemiCatalogField
                    label="来单部门"
                    v-model="department"
                    :records="(catalogPartners || []).filter((p) => p.partner_type === 'SOURCE_DEPT')"
                    allow-paper
                /></label>
              </div>
            </details>
          </template>
          <template v-else-if="action === 'plan'"
            ><p class="f2-wide">
              {{ source?.data.production_no }} · {{ source?.data.part }} · 原计划 {{ source?.data.quantity }}
              {{ source?.data.unit }}
              <span v-if="linkedPreview"> · 累计实收 {{ linkedPreview.prior }} {{ source?.data.unit }}</span
              >。只登记上游已批准的变更，不改实收和库存。
            </p>
            <label>新计划数量<input v-model.trim="quantity" inputmode="decimal" required /></label>
            <label>上游正式变更依据<input v-model.trim="evidence" maxlength="128" required /></label>
            <p v-if="planNotice" class="f2-wide f2-impact" role="status">{{ planNotice }}</p>
          </template>
          <template v-else-if="action === 'attribution'">
            <div class="f2-origin">
              <strong
                >{{ [semiVoucher(source?.data.source_no), source?.data.source_line].filter(Boolean).join(' / ') }} ·
                {{ source && deliveryProduct(source) }} · {{ source?.data.quantity }} {{ source?.data.unit }}</strong
              >
              <span
                >原实收日 {{ source?.business_date
                }}<template v-if="source?.data.release_id">
                  · 当前归属 {{ releaseIdentity(source.data.release_id) }}</template
                ></span
              >
            </div>
            <p
              v-if="!releaseChoices(source).some((r) => !attributionIneligible(r, source))"
              class="f2-wide"
              role="status"
            >
              没有可选的同料放产明细。请核对产品、部位、加工状态、原单位和放产日期。
            </p>
            <div v-for="(a, i) in allocations" :key="i" class="f2-line attribution-line">
              <label
                >放产明细
                <select v-model="a.release_id" required>
                  <option value="">请选择{{ source?.data.release_id ? '正确的放产明细' : '' }}</option>
                  <option
                    v-for="r in releaseChoices(source)"
                    :key="r.id"
                    :value="r.id"
                    :disabled="!!attributionIneligible(r, source)"
                  >
                    {{ releaseIdentity(r.id) }} · 放产日 {{ r.business_date }} · 计划 {{ r.data.quantity }}
                    {{ r.data.unit
                    }}{{
                      attributionIneligible(r, source) ? '（不可选：' + attributionIneligible(r, source) + '）' : ''
                    }}
                  </option>
                </select>
              </label>
              <label
                >归属量（{{ source?.data.unit }}）<input
                  v-model.trim="a.quantity"
                  :readonly="!maySplit"
                  required
                  inputmode="decimal"
                  aria-label="归属量"
              /></label>
              <Button type="button" v-if="allocations.length > 1" variant="ghost" @click="allocations.splice(i, 1)"
                >移除</Button
              >
            </div>
            <Button
              v-if="maySplit"
              type="button"
              class="add-allocation"
              variant="outline"
              :disabled="allocations.length >= 100"
              @click="allocations.push({ release_id: '', quantity: '' })"
              >增加分配</Button
            >
            <div v-if="!sourceIssues.length && changedOrders.some(Boolean)" class="f2-wide f2-impact">
              <span v-for="(impact, i) in changedOrders" :key="i">{{
                impact
                  ? (source?.data.release_id ? (i === 0 ? '原单' : '目标单') : '分配 ' + (i + 1)) + ' · ' + impact
                  : ''
              }}</span>
            </div>
            <SemiReceiptImpact
              v-if="state?.ordinary_impact && !checking && !rereadRequired && !sourceChanged"
              class="f2-wide"
              :facts="state.ordinary_impact"
              label="本批收发"
            />
            <p v-for="note in strictReasons" :key="note" class="f2-wide" role="status">{{ note }}</p>
            <label class="f2-wide"
              >核对依据（交接单号或附件页次）<input
                v-model.trim="evidence"
                maxlength="128"
                required
                aria-label="依据编号"
            /></label>
          </template>
          <template v-else-if="action === 'outside-attribution'">
            <div class="f2-origin">
              <strong
                >原点收 {{ semiVoucher(source?.data.source_no) }} · {{ source?.data.item_name }} ·
                {{ source?.data.quantity }} {{ source?.data.unit }}</strong
              >
              <span>原委外 {{ releaseIdentity(source?.data.task_id || '') }} · {{ source?.data.counterparty }}</span>
            </div>
            <label v-if="!outsideMismatch || targetTask" class="f2-wide"
              >目标委外原单及明细<select v-model="targetTask" required>
                <option value="">请选择</option>
                <option v-for="t in outsideChoices" :key="t.id" :value="t.id">
                  {{ t.data.source_no }} / {{ t.data.source_line }} · {{ t.data.counterparty }} · {{ t.data.quantity }}
                  {{ t.data.unit }}
                </option>
              </select></label
            >
            <SemiOutsideImpact v-if="outsideFacts" class="f2-wide" :facts="outsideFacts" show-amounts />
            <p v-else-if="checkingOutside" class="f2-wide" role="status">正在核对两单进度、领用、结余与待对账费用…</p>
            <div v-else-if="outsideError" class="f2-wide f2-error" role="alert">
              {{ outsideError }}
              <Button type="button" size="sm" variant="outline" @click="retryOutside">重新核对</Button>
            </div>
            <template v-if="outsideFacts?.replacement">
              <label
                >厂方更正后整单总额（元）<input
                  v-model.trim="supplierTotal"
                  inputmode="decimal"
                  maxlength="32"
                  required
                  :aria-invalid="supplierMismatch"
              /></label>
              <p v-if="supplierMismatch" class="f2-error" role="alert">
                与改后厂方总额不符，请核对原账单。<template
                  v-if="outsideFacts.replacement.held || outsideFacts.replacement.held_excess"
                  >暂挂明细仍需保留。</template
                >
              </p>
              <p v-else>请对照加工厂更正凭证填写。已付款或财务已结账，请交财务处理。</p>
            </template>
            <label v-if="!outsideMismatch" class="f2-wide"
              >{{ outsideFacts?.replacement ? '交接凭证及厂方核对依据' : '实际纸单及原料去向的核对依据'
              }}<input v-model.trim="evidence" maxlength="128" required
            /></label>
          </template>
          <template v-else-if="action === 'decision'">
            <div class="decision-change">
              <strong>{{ approve ? '批准后按下列归属更新' : '驳回后维持原归属' }}</strong
              ><span>实物库存数量不变。</span>
            </div>
            <SemiAttributionFacts
              v-if="request"
              class="f2-wide"
              :row="request"
              :workspace="currentWorkspace"
              :show-amounts="correct"
            />
            <label v-if="replaceApproval && !request?.stale" class="f2-wide"
              >财务核实依据（经办人、日期或凭证）<input v-model.trim="financeBasis" required maxlength="128"
            /></label>
          </template>
          <template v-else
            ><p>待关联返修 {{ source?.data.source_no }}，不再入库。</p>
            <label
              >原送修<select v-model="sendId" required>
                <option value="">请选择</option>
                <option
                  v-for="s in sends.filter(
                    (r) =>
                      r.data.item_code === source?.data.item_code &&
                      r.data.unit === source?.data.unit &&
                      r.data.process_state === source?.data.process_state,
                  )"
                  :key="s.id"
                  :value="s.id"
                >
                  {{ s.data.source_no }} · {{ s.data.quantity }} {{ s.data.unit }}
                </option>
              </select></label
            ></template
          >
          <label v-if="action !== 'delivery' && !outsideMismatch" class="f2-wide"
            >{{ action === 'decision' ? (approve ? '审批意见' : '驳回原因（申请人可见）') : '核对原因'
            }}<textarea v-model.trim="reason" required maxlength="1000" />
          </label>
          <label
            v-if="needsConfirmation && !outsideMismatch && (action !== 'outside-attribution' || outsideFacts)"
            class="f2-wide f2-check"
            ><input
              ref="verificationInput"
              v-model="confirmed"
              type="checkbox"
              required
              :disabled="rereadRequired || rereading || !!sourceIssues.length"
            />{{
              planWithdrawal
                ? '已核对上游正式撤回依据，确认本行计划改为零'
                : replaceApproval
                  ? '已向财务核实未付款、未结账，确认撤销旧版并重核整单应付'
                  : outsideFacts?.replacement
                    ? '已与加工厂核对更正后账单，原始收发数量不变'
                    : '已核对原凭证、实际数量及本次影响'
            }}</label
          >
        </fieldset>
        <p v-if="error" role="alert" class="f2-error">{{ error }}</p>
        <p
          v-for="issue in inlineSourceIssues"
          :key="issue"
          :role="issue === outsideMismatch ? 'status' : 'alert'"
          :class="issue === outsideMismatch ? 'f2-explanation' : 'f2-error'"
        >
          {{ issue }}
        </p>
        <RouterLink
          v-if="existingRequest && (action === 'attribution' || action === 'outside-attribution')"
          class="f2-link"
          :to="reviewLink(existingRequest.id)"
          >查看原申请 ↗</RouterLink
        >
      </form>

      <template #actions
        ><template v-if="discardAsked"
          ><span role="alert" class="f2-save-reason">本次尚未保存，放弃本次填写不会改变库存或原单。</span
          ><Button variant="outline" @click="discardAsked = false">继续填写</Button
          ><Button variant="destructive" @click="finishClose">放弃本次填写</Button></template
        ><template v-else
          ><span v-if="reviewReminder" class="f2-save-reason f2-reread" role="status">{{ reviewReminder }}</span>
          <span v-else-if="lockWarning && !pending" class="f2-save-reason" role="status">{{ lockWarning }}</span
          ><span
            v-else-if="!pending && !rereadRequired && !sourceIssues.length && missingAttribution.length"
            class="f2-save-reason"
            role="status"
            >下一步 · {{ missingAttribution[0] }}</span
          ><span v-else-if="deliveryFooterIssue" class="f2-save-reason f2-error" role="alert">{{
            deliveryFooterIssue
          }}</span
          ><span
            v-else-if="action === 'delivery' && !pending && missingDelivery.length"
            class="f2-save-reason"
            role="status"
            >{{ priorDelivery || priorRecord ? missingDelivery[0] : missingDelivery.slice(0, 2).join('，')
            }}{{
              missingDelivery.length > 2 && !priorDelivery && !priorRecord && !sourceIssues.length
                ? ' 等' + missingDelivery.length + '项'
                : ''
            }}</span
          ><span
            v-else-if="action === 'delivery' && unitTotals && !pending"
            class="f2-save-reason f2-summary"
            role="status"
            >本趟 {{ lines.length }} 行 · 实收 {{ unitTotals }}</span
          ><Button
            v-if="rereadRequired && !pending"
            variant="outline"
            :disabled="rereading || busy"
            @click="rereadOriginal"
            >{{ rereading ? '正在读取…' : '重新读取原单' }}</Button
          ><Button variant="outline" :disabled="busy || rereading" @click="close">{{
            action === 'delivery' && !source && !lines.some((l) => l.supplement_of) ? '返回入库记录' : '返回原单'
          }}</Button
          ><Button
            :variant="
              planWithdrawal || (action === 'decision' && (!approve || replaceApproval)) ? 'destructive' : 'default'
            "
            form="f2-flow-form"
            type="submit"
            :disabled="
              busy ||
              (!pending &&
                (!!lockWarning ||
                  !state ||
                  checking ||
                  (needsConfirmation && !confirmed) ||
                  (action === 'plan' && (planUnchanged || planNext === undefined || !evidence || !reason)) ||
                  missingAttribution.length > 0 ||
                  rereadRequired ||
                  rereading ||
                  !!sourceIssues.length ||
                  (action === 'delivery' && (!validLoc.length || missingDelivery.length > 0))))
            "
            >{{
              busy
                ? '正在办理…'
                : pending
                  ? '用原内容重试'
                  : action === 'attribution'
                    ? strictReasons.length || !maySplit
                      ? '提交主管审批'
                      : '确认归属核对'
                    : action === 'outside-attribution'
                      ? '提交主管审批'
                      : action === 'decision'
                        ? replaceApproval
                          ? '批准并替换整张账单'
                          : approve
                            ? '确认批准更正'
                            : '驳回更正申请'
                        : action === 'delivery'
                          ? reissueId
                            ? '确认重办该行'
                            : '确认实点入库'
                          : action === 'plan'
                            ? planWithdrawal
                              ? '记录正式撤回'
                              : '确认计划变更'
                            : '确认保存'
            }}</Button
          ></template
        ></template
      >
    </WarehouseDetailDialog>
  </section>
</template>
<style scoped>
.f2-prior {
  grid-column: 1/-1;
  padding: 10px 14px;
  overflow-wrap: anywhere;
  border: 1px solid #fcd34d;
  color: #92400e;
  background: #fffbeb;
  border-radius: 7px;
}
.f2-prior a {
  display: inline-block;
  margin-top: 5px;
  color: var(--primary);
  font-weight: 600;
}
.f2-focus {
  background: var(--accent);
  outline: 2px solid var(--primary);
  outline-offset: -2px;
  padding: 12px;
  border-radius: 6px;
}
.f2-section.f2-inline {
  margin: 0;
}
.f2-section {
  margin: 8px 20px;
  color: var(--foreground);
  font-size: 13px;
}
.f2-head,
.f2-line header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}
.f2-section p {
  margin: 5px 0;
  overflow-wrap: anywhere;
}
.f2-fields {
  display: grid;
  gap: 10px;
  min-width: 0;
  border: 0;
}
.f2-delivery-grid {
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 7px;
}
.f2-delivery-grid > .f2-date {
  grid-column: 1;
  grid-row: 1;
}
.f2-delivery-grid > .f2-paper {
  grid-column: 2;
  grid-row: 1;
}
.f2-delivery-grid > .f2-sender,
.f2-delivery-grid > .f2-locked-party {
  grid-column: 3;
  grid-row: 1;
  align-self: center;
}
.f2-line .f2-product-summary {
  grid-column: 2/-1;
  grid-row: auto;
  align-self: center;
}
.f2-line .f2-class {
  grid-column: 1;
}
.f2-source-summary {
  padding: 0;
}
.f2-line .f2-quantity-result {
  margin: 0;
}
.f2-delivery-grid > .f2-line,
.f2-delivery-grid > p,
.f2-delivery-grid > .f2-check {
  grid-column: 1/-1;
}
.f2-fields label {
  display: grid;
  gap: 4px;
  min-width: 0;
  align-content: start;
  align-self: start;
}
.f2-fields input:not([type='checkbox']),
.f2-fields select,
.f2-fields textarea {
  border: 1px solid var(--border);
  border-radius: 5px;
  background: var(--card);
  padding: 7px;
  min-width: 0;
  width: 100%;
}
.f2-line {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 8px;
  background: var(--muted);
  padding: 10px;
  border-radius: 7px;
}
.f2-line header,
.f2-line p {
  grid-column: 1/-1;
}
.f2-error {
  color: var(--destructive);
  overflow-wrap: anywhere;
}
.f2-fields .f2-check {
  display: flex;
  align-items: center;
}
.f2-fields .f2-check input {
  width: 16px;
  height: 16px;
  flex: 0 0 16px;
}
.f2-line details {
  grid-column: 1/-1;
}
.f2-line details label {
  display: inline-grid;
  margin: 4px 2%;
  width: 29%;
  vertical-align: top;
}
.f2-line details summary {
  cursor: pointer;
  color: var(--primary);
}
@media (max-width: 760px) {
  .f2-line details label {
    width: 96%;
  }
}
.f2-identity {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 5px 18px;
  margin: 6px 0;
}
.f2-identity div {
  min-width: 0;
}
.f2-identity dt {
  color: var(--muted-foreground);
  font-size: 12px;
}
.f2-identity dd {
  margin: 0;
  overflow-wrap: anywhere;
}
.f2-quantity-result {
  font-weight: 600;
}
.f2-pack-fold {
  padding: 6px 0;
}
.f2-save-reason {
  flex: 1;
  min-width: 0;
  overflow-wrap: anywhere;
  font-size: 12px;
  color: var(--muted-foreground);
}
.f2-save-reason.f2-error {
  color: var(--destructive);
  font-weight: 600;
}
.f2-save-reason.f2-reread {
  color: var(--foreground);
  font-size: 13px;
  font-weight: 600;
  line-height: 1.55;
}
.f2-discard {
  background: var(--card);
  padding: 8px;
  border: 1px solid var(--border);
}
.f2-optional summary {
  cursor: pointer;
  color: var(--primary);
}
@media (max-width: 760px) {
  .f2-identity {
    grid-template-columns: 1fr;
  }
  .f2-save-reason {
    flex-basis: 100%;
  }
}
.f2-payload {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  max-width: 100%;
  font-size: 12px;
}
@media (max-width: 760px) {
  .f2-delivery-grid {
    grid-template-columns: 1fr;
  }
  .f2-delivery-grid > .f2-date,
  .f2-delivery-grid > .f2-paper,
  .f2-delivery-grid > .f2-sender,
  .f2-delivery-grid > .f2-locked-party,
  .f2-delivery-grid > .f2-optional,
  .f2-delivery-grid > .f2-department,
  .f2-line .f2-product-summary,
  .f2-line .f2-class {
    grid-column: 1/-1;
    grid-row: auto;
  }
  .f2-section {
    margin: 8px 12px;
  }
  .f2-line {
    grid-template-columns: 1fr;
  }
}
.f2-line .f2-lot {
  grid-column: span 1;
  padding: 4px 0;
}
.f2-options {
  grid-column: 1/-1;
  color: var(--muted-foreground);
}
.f2-options summary {
  cursor: pointer;
  padding: 4px 0;
  color: var(--primary);
}
.f2-options > div {
  display: flex;
  gap: 12px;
  flex-wrap: wrap;
}
.f2-options label {
  flex: 1 1 210px;
}
.f2-source-summary {
  background: var(--accent);
  color: var(--primary);
  padding: 6px 10px;
  border-radius: 6px;
}
.f2-fields .f2-line .f2-quantity-result {
  color: var(--primary);
}
.f2-line .f2-lot[open],
.f2-line .f2-extra-reference {
  grid-column: 1/-1;
}

.f2-delivery-grid > .f2-sender {
  align-self: start;
}
.f2-fields {
  font-size: 14px;
}
.f2-delivery-grid {
  gap: 10px;
}
.f2-line {
  padding: 12px;
  gap: 9px 12px;
}
.f2-line .f2-product-summary {
  font-weight: 600;
}
.f2-save-reason.f2-summary {
  font-size: 14px;
  font-variant-numeric: tabular-nums;
  color: var(--foreground);
  font-weight: 600;
}
.f2-head h2 {
  font-size: 19px;
  font-weight: 650;
}
.f2-review-tools {
  display: flex;
  gap: 12px;
  align-items: end;
  flex-wrap: wrap;
  margin: 14px 0;
}
.f2-review-tools label {
  display: grid;
  font-size: 13px;
  gap: 4px;
}
.f2-review-tools select {
  height: 36px;
  min-width: 145px;
  border: 1px solid var(--input);
  padding: 0 10px;
  border-radius: 6px;
  background: var(--card);
}
.f2-review-tools span {
  margin-left: auto;
  color: var(--muted-foreground);
  align-self: center;
}
.f2-review-empty {
  text-align: center;
  padding: 48px 12px;
  color: var(--muted-foreground);
}
.f2-request {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 12px 24px;
  padding: 16px 0;
  border-top: 1px solid var(--border);
}
.f2-review-actions {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  flex-wrap: wrap;
  gap: 8px;
  max-width: 240px;
}
.f2-review-actions span {
  color: var(--muted-foreground);
}
.f2-link {
  color: var(--primary);
  font-weight: 600;
}
.f2-link:hover {
  text-decoration: underline;
}
.f2-attribution-grid {
  grid-template-columns: 12.5rem minmax(0, 1fr);
  gap: 12px 18px;
}
.f2-attribution-grid .f2-wide,
.f2-attribution-grid .attribution-line {
  grid-column: 1/-1;
}
.attribution-line {
  grid-template-columns: minmax(0, 1fr) 9rem auto;
  align-items: end;
}
.attribution-line label:nth-child(2):last-child {
  grid-column: 2/-1;
}
.attribution-line input[readonly] {
  background: transparent;
  border-color: transparent;
  font-variant-numeric: tabular-nums;
}
.f2-origin,
.decision-change {
  display: grid;
  gap: 4px;
  align-content: center;
  overflow-wrap: anywhere;
}
.f2-origin span,
.decision-change span {
  font-size: 13px;
  color: var(--muted-foreground);
}
.f2-impact {
  display: flex;
  gap: 8px 24px;
  flex-wrap: wrap;
  font-variant-numeric: tabular-nums;
  color: var(--primary);
}
.f2-explanation {
  margin: 12px 0;
  color: var(--muted-foreground);
}
.add-allocation {
  justify-self: start;
}
@media (max-width: 700px) {
  .f2-request,
  .f2-attribution-grid,
  .attribution-line {
    grid-template-columns: minmax(0, 1fr);
  }
  .f2-review-actions {
    max-width: none;
    justify-content: flex-start;
  }
  .attribution-line label:nth-child(2):last-child {
    grid-column: auto;
  }
  .f2-origin,
  .decision-change {
    grid-row: 1;
  }
}
</style>
