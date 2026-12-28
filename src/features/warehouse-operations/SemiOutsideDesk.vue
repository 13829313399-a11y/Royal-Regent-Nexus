<script setup lang="ts">
import { useTemplateRef } from 'vue'
import SemiDecisionDialog from './SemiDecisionDialog.vue'
import { computed, ref, watch } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router'
import { postingWarning } from './semiPostingWindow'
import SemiReceiptPacks from './SemiReceiptPacks.vue'
import { receiptMicros, receiptText, packInspection, type SemiPacking } from './semiReceiptQuantity'
import { useRouter } from 'vue-router'
import SemiRowActionMenu, { type SemiMenuAction } from './SemiRowActionMenu.vue'
import SemiLocationPicker from './SemiLocationPicker.vue'
import { allocationIssue, allocationsFor, filledAllocations } from './semiPointAllocation'
import SemiPointSources from './SemiPointSources.vue'
import { compareSemiTasks, type SemiTaskOrder } from './semiTaskOrder'
import SemiProcessingGroupDesk from './SemiProcessingGroupDesk.vue'
import SemiProcessingOrderSummary from './SemiProcessingOrderSummary.vue'
import { Truck } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import WarehouseDetailDialog from '@/features/warehouse-foundation/WarehouseDetailDialog.vue'
import {
  warehouseOperationsApi as api,
  type WarehouseDocument,
  type WarehouseDocumentInput,
  type WarehouseOperationsWorkspace,
} from '@/api/warehouseOperations'
import { getApiErrorMessage } from '@/lib/http'
import { warehouseRequestId } from './requestIdentity'
import { shanghaiToday } from './semiInventorySetup'
import { remaining, semiHandoffActions, pendingHandoffQuantity, sumQuantities } from './operations'
import { externalInputPlans, externalOutputProgress } from './semiProcessingChoices'
import { receiptPaperIssue } from './semiPaper'
import { semiVoucher } from './semiPresentation'
import { useSemiCommandScope, uncertainSemiCommand } from './semiCommandScope'
const props = defineProps<{
  workspace: WarehouseOperationsWorkspace
  visibleTaskIds?: string[]
  canInternalReturn: (row: WarehouseDocument) => boolean
  order?: SemiTaskOrder
  focused?: boolean
}>()
const emit = defineEmits<{
  saved: [message?: string]
  detail: [WarehouseDocument]
  send: [WarehouseDocument]
  original: [kind: 'PROCESS_LATE_RETURN' | 'TASK_CLOSE' | 'RETURN' | 'PROCESS_RETURN', row: WarehouseDocument]
  supplement: [row: WarehouseDocument]
}>()
const refreshed = ref<WarehouseOperationsWorkspace>()
const currentWorkspace = computed(() =>
  refreshed.value && refreshed.value.revision >= props.workspace.revision ? refreshed.value : props.workspace,
)
const rereadRequired = ref(false),
  rereading = ref(false),
  rereadNote = ref('')
async function reread() {
  if (busy.value || rereading.value || frozen.value) return
  const ticket = scope.readTicket()
  rereading.value = true
  try {
    const w = await api.workspace('semi')
    if (scope.validRead(ticket)) {
      refreshed.value = w
      rereadRequired.value = false
      error.value = ''
      rereadNote.value = '已重新读取当前原单，请核对待点、原投入和仓位。保留填写，未自动提交。'
    }
  } catch (e) {
    if (scope.validRead(ticket)) rereadNote.value = getApiErrorMessage(e) + '；未成功重新读取，不能提交。'
  } finally {
    if (scope.validRead(ticket)) rereading.value = false
  }
}
const tasks = computed(() =>
  currentWorkspace.value.documents.filter((r) => r.kind === 'TASK' && !r.reversed && r.data.task_origin === 'EXTERNAL'),
)
const displayedTasks = computed(() => {
  const wanted = props.visibleTaskIds ? new Set(props.visibleTaskIds) : undefined
  return currentWorkspace.value.documents
    .filter((t) => t.kind === 'TASK' && (!wanted || wanted.has(t.id)))
    .sort((a, b) => compareSemiTasks(props.order || 'party', a, b))
})
const external = (t: WarehouseDocument) => t.data.task_origin === 'EXTERNAL'
const closureFor = (t: WarehouseDocument) =>
  currentWorkspace.value.documents.find((r) => r.kind === 'TASK_CLOSE' && !r.reversed && r.data.original_id === t.id)
const internalReturns = (t: WarehouseDocument) =>
  !external(t) && !t.reversed && !t.closed ? sends(t).filter(props.canInternalReturn) : []
const followupSends = (t: WarehouseDocument) =>
  sends(t).filter(
    (s) =>
      semiHandoffActions(s).some((a) => a.kind === 'RETURN') ||
      (!external(t) && !t.closed && props.canInternalReturn(s)),
  )

const expanded = ref(new Set<string>())
function noteExpansion(id: string, e: Event) {
  if ((e.currentTarget as HTMLDetailsElement).open) expanded.value.add(id)
  else expanded.value.delete(id)
}
const autoOpen = (t: WarehouseDocument) =>
  !!(props.focused || (t.output_only_closed && followupSends(t).length) || internalReturns(t).length > 1)
const overdue = (t: WarehouseDocument) =>
  !!(
    !t.closed &&
    t.data.due_date &&
    t.data.due_date < shanghaiToday() &&
    Number(external(t) ? outputProgress(t).notArrived : t.pending_output_quantity) > 0
  )
const arrivals = (task: WarehouseDocument) =>
  currentWorkspace.value.documents.filter(
    (r) => r.kind === 'PROCESS_ARRIVAL' && !r.reversed && r.data.task_id === task.id,
  )
const sends = (task: WarehouseDocument) =>
  currentWorkspace.value.documents.filter((r) => r.kind === 'PROCESS_SEND' && !r.reversed && r.data.task_id === task.id)
function rawNumber(row?: WarehouseDocument) {
  if (!row) return '原发出单'

  return [semiVoucher(row.data.source_no) || row.business_date, row.data.source_line].filter(Boolean).join(' / ')
}

const pendingInputs = computed(() => {
  const groups = new Map<string, Map<string, string[]>>()
  for (const s of currentWorkspace.value.documents) {
    if (s.kind !== 'PROCESS_SEND' || !s.data.task_id || s.reversed || s.closed || s.handoff_closed) continue
    const pending = s.input_pending_quantity ?? pendingHandoffQuantity(s)
    if (!pending || !(Number(pending) > 0)) continue
    let byUnit = groups.get(s.data.task_id)
    if (!byUnit) {
      byUnit = new Map()
      groups.set(s.data.task_id, byUnit)
    }
    const unit = s.data.unit
    if (!byUnit.has(unit)) byUnit.set(unit, [])
    byUnit.get(unit)!.push(pending)
  }
  return new Map(
    Array.from(groups, ([id, byUnit]) => [
      id,
      Array.from(byUnit, ([unit, values]) => sumQuantities(values) + ' ' + unit).join('、'),
    ]),
  )
})
const pendingArrivals = (t: WarehouseDocument) =>
  arrivals(t).filter((a) => Number(remaining(a.data.quantity, a.received_quantity)) > 0)
const outputProgress = (t: WarehouseDocument) => externalOutputProgress(t, currentWorkspace.value.documents)
const groupDesk = ref<InstanceType<typeof SemiProcessingGroupDesk>>()
const ordinaryPlans = (t: WarehouseDocument) => externalInputPlans(t, currentWorkspace.value.documents, shanghaiToday())
const planExhausted = (t: WarehouseDocument) =>
  ordinaryPlans(t).length > 0 && ordinaryPlans(t).every((p) => Number(p.remaining) <= 0)
const scope = useSemiCommandScope<WarehouseDocumentInput>('semi-outside-pending-huakang-c')
const canOperate = computed(() => props.workspace.permissions.operate && scope.ready.value)
const eligibleInstant = (t: WarehouseDocument) =>
  !t.closed &&
  !t.reversed &&
  t.kind === 'TASK' &&
  t.data.task_origin === 'EXTERNAL' &&
  !!t.data.semi_processor_id &&
  sends(t).length > 0 &&
  Number(outputProgress(t).notArrived) > 0
function canInstant(t: WarehouseDocument) {
  return canOperate.value && eligibleInstant(t) && !scope.pending.value && !!groupDesk.value?.canBegin(t)
}
function beginInstant(t: WarehouseDocument) {
  if (canInstant(t)) groupDesk.value?.begin(t)
}
const groupAvailable = computed(
  () => canOperate.value && !scope.pending.value && tasks.value.some((t) => !t.closed && sends(t).length),
)
function beginGroup() {
  if (groupAvailable.value && groupDesk.value?.canBegin()) groupDesk.value.begin()
}
defineExpose({ canInstant, beginInstant, groupAvailable, beginGroup })
const router = useRouter()
const allArrived = (t: WarehouseDocument) => sends(t).length > 0 && outputProgress(t).notArrived === '0'
const inputRemainders = (t: WarehouseDocument) => ordinaryPlans(t).filter((p) => Number(p.remaining) > 0)
function moreActions(t: WarehouseDocument) {
  const items: SemiMenuAction[] = []
  if (t.reversed) return items
  if (canOperate.value && !t.read_only) {
    if (external(t) && !t.closed && allArrived(t)) {
      items.push({ id: 'extra-arrival', label: '登记超交到厂' })
      if (!planExhausted(t)) items.push({ id: 'send', label: '登记加工发出' })
    }
    if (external(t) && !t.closed && sends(t).length) items.push({ id: 'supplement', label: '申请损坏补料' })
    if (t.closed && Number(t.settled_output_difference) > 0)
      items.push({ id: 'PROCESS_LATE_RETURN', label: '结案后实际补回' })
    if (!t.closed && !pendingArrivals(t).length) items.push({ id: 'TASK_CLOSE', label: '核对结差与结案' })
  }
  const p = props.workspace.permissions
  if (external(t) && (p.operate || p.correct || p.master))
    items.push({ id: 'fees', label: '核对费用与争议' }, { id: 'damage', label: '损坏与赔偿' })
  return items
}
function moreAction(t: WarehouseDocument, id: string) {
  if (id === 'extra-arrival') {
    begin(t)
    return
  }
  if (id === 'send') {
    emit('send', t)
    return
  }
  if (id === 'supplement') {
    emit('supplement', t)
    return
  }
  if (id === 'TASK_CLOSE' || id === 'PROCESS_LATE_RETURN') {
    emit('original', id, t)
    return
  }
  void router.push(feeRoute(t, id))
}
function feeRoute(t: WarehouseDocument, lane: string) {
  return {
    path: '/modules/pmc-warehouse/semi-finished-warehouse/closing',
    query: {
      factory: 'huakang-c',
      view: 'reconciliation',
      reconcile_lane: lane,
      fee_task: t.id,
      fee_processor: t.data.semi_processor_id,
      fee_from: 'task',
    },
  }
}
const packs = ref<SemiPacking[]>([]),
  confirmedPack = ref(false)
const mode = ref<'arrival' | 'point'>(),
  task = ref<WarehouseDocument>(),
  arrival = ref<WarehouseDocument>()
const date = ref(shanghaiToday()),
  paper = ref(''),
  line = ref(''),
  qty = ref(''),
  location = ref(''),
  lot = ref('')
const onlySend = ref('')
const allocations = ref<{ send_id: string; consumed_quantity: string; output_quantity: string }[]>([])
const busy = ref(false),
  error = ref(''),
  frozen = ref<WarehouseDocumentInput>()
watch(qty, (value) => {
  if (mode.value === 'point' && !frozen.value && allocations.value.length === 1)
    allocations.value[0]!.output_quantity = value
})

const initialDraft = ref(''),
  discardAsked = ref(false)
const draftSnapshot = computed(() =>
  JSON.stringify([
    date.value,
    paper.value,
    line.value,
    qty.value,
    location.value,
    lot.value,
    allocations.value,
    packs.value,
    confirmedPack.value,
  ]),
)
const dirty = computed(() => !!mode.value && draftSnapshot.value !== initialDraft.value)
const liveArrival = computed(
  () => arrival.value && currentWorkspace.value.documents.find((r) => r.id === arrival.value?.id && !r.reversed),
)
const paperField = useTemplateRef<HTMLInputElement>('paperField')
const quantityField = useTemplateRef<HTMLInputElement>('quantityField')
const pointArrival = computed(() => liveArrival.value || arrival.value)
function startAtEntry(event: Event) {
  const entry = paper.value ? quantityField.value : paperField.value
  if (!entry || entry.disabled || frozen.value) return
  event.preventDefault()
  entry.focus({ preventScroll: true })
}
const currentTask = computed(() => tasks.value.find((t) => t.id === task.value?.id))
const excessArrival = computed(() => {
  if (mode.value !== 'arrival' || !currentTask.value) return
  const added = receiptMicros(qty.value, false)
  const pending = receiptMicros(outputProgress(currentTask.value).notArrived, true)
  return added !== undefined && pending !== undefined && added > pending ? receiptText(added - pending) : undefined
})
const quantityIssue = computed(() => {
  if (!mode.value || frozen.value) return ''
  const lock = postingWarning(
    currentWorkspace.value.posting_window,
    date.value,
    mode.value === 'arrival' ? 'PROCESS_ARRIVAL' : 'PROCESS_RETURN',
  )
  if (lock) return lock
  if (!date.value) return '请填写实际业务日期'
  if (!paper.value || !line.value) return '请核对本次凭证号及明细'
  if (!tasks.value.some((t) => t.id === task.value?.id && !t.closed)) return '原任务已关闭或变化，请重新核对'
  const duplicate = receiptPaperIssue(currentWorkspace.value.documents, {
    records: currentWorkspace.value.master_records,
    kind: mode.value === 'arrival' ? 'PROCESS_ARRIVAL' : 'PROCESS_RETURN',
    party: currentTask.value?.data.counterparty,
    processorId: currentTask.value?.data.semi_processor_id,
    taskId: currentTask.value?.id,
    arrivalId: arrival.value?.id,
    paper: paper.value,
    line: line.value,
  })
  if (duplicate) return duplicate
  const n = receiptMicros(qty.value, false)
  if (n === undefined) return qty.value ? '请填写有效的正数量' : '请填写本次数量'
  if (mode.value === 'point') {
    const packed = packInspection(packs.value, qty.value, confirmedPack.value)
    if (packed.blocking) return packed.status
    if (!liveArrival.value || liveArrival.value.data.task_id !== task.value?.id) return '原到厂凭证已变化，请返回核对'
    if (date.value < liveArrival.value.business_date) return '点收日不能早于原到厂日'
    const reported = receiptMicros(liveArrival.value.data.quantity, true),
      received = receiptMicros(liveArrival.value.received_quantity || '0', true)
    if (reported === undefined || received === undefined) return '原到厂余量待核'
    const available = reported - received
    if (n > available)
      return (
        '本次点收 ' +
        qty.value +
        ' ' +
        task.value?.data.unit +
        '，超过到厂待点量 ' +
        receiptText(available) +
        ' ' +
        task.value?.data.unit
      )
    if (
      !location.value ||
      !currentWorkspace.value.locations?.some((l) => l.id === location.value && l.status === 'ACTIVE')
    )
      return '请选择有效入库仓位'
    return allocationIssue(allocations.value, task.value?.id || '', n, sendRow, undefined, date.value)
  }
  return ''
})
watch(draftSnapshot, () => {
  if (mode.value && !busy.value && !frozen.value && !rereadRequired.value) error.value = ''
})
const reviewing = ref(false),
  reviewResult = ref(''),
  showPendingSummary = ref(false)
function restore() {
  const saved = scope.pending.value
  if (!saved || reviewing.value || busy.value) return
  showPendingSummary.value = true
  if (!canOperate.value) return
  const p = saved.payload,
    t = tasks.value.find((row) => row.id === p.task_id)
  if (!t || t.closed || (p.kind === 'PROCESS_RETURN' && !arrivals(t).some((row) => row.id === p.arrival_id))) {
    error.value = '原任务或到厂记录已变化，请先核对上次提交结果。'
    return
  }
  task.value = t
  mode.value = p.kind === 'PROCESS_ARRIVAL' ? 'arrival' : 'point'
  arrival.value = arrivals(t).find((row) => row.id === p.arrival_id)
  date.value = p.business_date
  paper.value = p.source_no
  line.value = p.source_line
  qty.value = p.quantity
  location.value = p.location_id || ''
  lot.value = p.lot || ''
  packs.value = (p.receipt_packs || []).map((row) => ({ ...row }))
  confirmedPack.value = !!p.confirmed_pack_difference
  onlySend.value = ''
  allocations.value = (p.processing_allocations || []).map((row) => ({ ...row }))
  frozen.value = p
  error.value = '原提交结果未明，请核对原单或用原内容重试。'
}
watch(
  [scope.identity, canOperate],
  () => {
    rereadRequired.value = false
    rereading.value = false
    rereadNote.value = ''
    refreshed.value = undefined
    busy.value = false
    mode.value = undefined
    task.value = undefined
    arrival.value = undefined
    frozen.value = undefined
    error.value = ''
    restore()
  },
  { immediate: true },
)
watch(
  () => props.workspace.revision,
  () => {
    if (!mode.value) restore()
  },
)
function begin(t: WarehouseDocument, a?: WarehouseDocument) {
  if (!canOperate.value || busy.value || reviewing.value || frozen.value || scope.pending.value) return
  reviewResult.value = ''
  showPendingSummary.value = false
  rereadRequired.value = false
  rereadNote.value = ''
  refreshed.value = undefined
  discardAsked.value = false
  task.value = t
  arrival.value = a
  mode.value = a ? 'point' : 'arrival'
  date.value = shanghaiToday()
  paper.value = ''
  line.value = '1'
  qty.value = ''
  location.value = ''
  lot.value = ''
  error.value = ''
  // First actual count can reuse the verified arrival paper. Subsequent partial counts must have their own unique evidence.
  if (a && Number(a.received_quantity || 0) === 0) {
    paper.value = a.data.source_no
    line.value = a.data.source_line
  }
  packs.value = []
  confirmedPack.value = false
  const originalSends = sends(t)
  onlySend.value = ''
  allocations.value = allocationsFor(originalSends)
  initialDraft.value = draftSnapshot.value
}
function finishClose() {
  discardAsked.value = false
  mode.value = undefined
  task.value = undefined
  arrival.value = undefined
}
function close() {
  if (!busy.value && !reviewing.value) {
    if (dirty.value && !frozen.value) {
      discardAsked.value = true
      return
    }
    finishClose()
  }
}
function allowNavigation() {
  if (busy.value || reviewing.value) return false
  if (dirty.value && !frozen.value) {
    discardAsked.value = true
    return false
  }
  return true
}
onBeforeRouteLeave(allowNavigation)
onBeforeRouteUpdate(allowNavigation)
function sendRow(id: string) {
  return currentWorkspace.value.documents.find((r) => r.id === id)
}
async function readCurrent() {
  const saved = scope.pending.value
  if (!saved || reviewing.value || busy.value) return
  const ticket = scope.readTicket()
  reviewing.value = true
  reviewResult.value = ''
  try {
    const current = await api.workspace('semi')
    if (!scope.validRead(ticket) || scope.pending.value?.payload.request_id !== saved.payload.request_id) return
    const same = current.documents.find((r) => r.data.request_id === saved.payload.request_id)
    const original = current.documents.find((r) => r.id === saved.payload.task_id)
    reviewResult.value = same
      ? '上次已办成，凭证 ' + (semiVoucher(same.data.source_no) || same.business_date)
      : '暂未查到凭证，仍可能在处理中。请先核实，暂勿重新开单。'
    if (!original || original.reversed || original.closed) reviewResult.value += ' 原任务已变化，不能直接重办。'
    if (saved.payload.arrival_id && !current.documents.some((r) => r.id === saved.payload.arrival_id && !r.reversed))
      reviewResult.value += ' 原到厂凭证已变化。'
  } catch (e) {
    if (scope.validRead(ticket)) reviewResult.value = getApiErrorMessage(e)
  } finally {
    if (scope.validRead(ticket)) reviewing.value = false
  }
}
async function resolveCurrent() {
  const saved = scope.pending.value
  if (
    !saved ||
    reviewing.value ||
    busy.value ||
    !(await decisionPrompt.value?.ask(
      '核实上次提交并停止重试？',
      '已入账的保留凭证。未入账的将作废，之后可重新办理。本次核对不会新增收发。',
      '确认核实并停止重试',
      '返回原凭证',
    )) ||
    scope.pending.value !== saved
  )
    return
  const ticket = scope.start(saved.action, saved.payload)
  if (!ticket) return
  reviewing.value = true
  try {
    const result = await api.recover('semi', saved.payload)
    if (scope.valid(ticket)) {
      scope.finish(ticket)
      reviewResult.value =
        result.state === 'committed'
          ? '已核实上次办成，未重复记账。无需重办。'
          : '已核实上次没有入账，旧提交已作废，可按当前原单重新办理。'
      frozen.value = undefined
      showPendingSummary.value = false
      mode.value = undefined
      task.value = undefined
      emit('saved')
    }
  } catch (e) {
    if (scope.valid(ticket)) reviewResult.value = getApiErrorMessage(e)
  } finally {
    if (scope.validRead(ticket) || !scope.pending.value) reviewing.value = false
  }
}
watch(scope.identity, () => {
  reviewing.value = false
  reviewResult.value = ''
  showPendingSummary.value = false
})
async function submit() {
  if (
    !task.value ||
    !mode.value ||
    busy.value ||
    reviewing.value ||
    !canOperate.value ||
    (!frozen.value && (quantityIssue.value || rereadRequired.value || rereading.value))
  )
    return
  const t = task.value,
    loc = (currentWorkspace.value.locations || []).find((row) => row.id === location.value)
  const used = filledAllocations(allocations.value)
  const payload: WarehouseDocumentInput = frozen.value ?? {
    factory_id: 'huakang-c',
    request_id: warehouseRequestId(),
    expected_revision: currentWorkspace.value.revision,
    kind: mode.value === 'arrival' ? 'PROCESS_ARRIVAL' : 'PROCESS_RETURN',
    source_system: 'MANUAL',
    source_no: paper.value.trim(),
    source_line: line.value.trim(),
    source_version: '',
    business_date: date.value,
    item_code: t.data.item_code,
    item_name: t.data.item_name,
    unit: t.data.unit,
    process_state: t.data.process_state,
    material_category: 'FABRIC',
    location: loc?.label || '',
    location_id: loc?.id || '',
    lot: lot.value,
    roll_no: '',
    quantity: qty.value,
    consumed_quantity: '',
    counterparty: t.data.counterparty,
    production_no: '',
    purpose: t.data.purpose,
    due_date: null,
    batch_id: '',
    original_id: mode.value === 'point' ? used[0]?.send_id || '' : '',
    task_id: t.id,
    quality_status: 'PENDING_INSPECTION',
    responsible_person: '',
    reason: '沿外发原单实际登记',
    allocations: [],
    ...(mode.value === 'point'
      ? {
          arrival_id: arrival.value?.id,
          processing_allocations: used,
          ...(packs.value.length ? { receipt_packs: packs.value, confirmed_pack_difference: confirmedPack.value } : {}),
        }
      : {}),
  }
  const ticket = scope.start(mode.value, payload)
  if (!ticket) return
  busy.value = true
  error.value = ''
  try {
    await api.post('semi', payload)
    if (scope.valid(ticket)) {
      scope.finish(ticket)
      const action = payload.kind === 'PROCESS_ARRIVAL' ? '已登记到厂' : '已点收入库'
      const proof = [semiVoucher(payload.source_no), payload.source_line].filter(Boolean).join(' / ')
      const message =
        action +
        ' ' +
        payload.quantity +
        ' ' +
        payload.unit +
        ' · ' +
        proof +
        (payload.kind === 'PROCESS_ARRIVAL' ? '，待实际点收。' : ' · ' + payload.location)
      reviewResult.value = ''
      frozen.value = undefined
      showPendingSummary.value = false
      mode.value = undefined
      emit('saved', message)
    }
  } catch (e) {
    if (scope.valid(ticket)) {
      frozen.value = uncertainSemiCommand(e) ? payload : undefined
      if (!frozen.value) scope.finish(ticket)
      error.value = frozen.value ? '结果未明，请用原内容重试。' : getApiErrorMessage(e)
      if (!frozen.value && (e as { response?: { status?: number } })?.response?.status === 409) {
        rereadRequired.value = true
        rereadNote.value = '本次未成功登记，需要重新读取原单。'
      }
    }
  } finally {
    if (scope.valid(ticket) || !scope.pending.value) busy.value = false
  }
}
const decisionPrompt = useTemplateRef<InstanceType<typeof SemiDecisionDialog>>('decisionPrompt')
</script>
<template>
  <section
    v-if="displayedTasks.length || tasks.length || scope.pending.value || reviewResult"
    :class="{ 'outside-focused': focused }"
    class="semi-outside-desk"
    aria-label="加工原单与点收"
  >
    <div v-if="scope.pending.value || reviewResult" class="outside-recovery" role="status">
      <p v-if="scope.pending.value">
        尚未确认是否办成，已保留原单 {{ scope.pending.value.payload.source_no }} /
        {{ scope.pending.value.payload.source_line }}。不自动重发。
      </p>
      <p v-if="reviewResult">{{ reviewResult }}</p>
      <Button v-if="scope.pending.value" variant="outline" size="sm" :disabled="reviewing || busy" @click="readCurrent"
        >查看上次提交结果</Button
      >
      <Button
        v-if="scope.pending.value"
        variant="outline"
        size="sm"
        :disabled="reviewing || busy"
        @click="resolveCurrent"
        >核实并停止重试</Button
      >
      <Button
        v-if="scope.pending.value && !mode"
        variant="outline"
        size="sm"
        :disabled="reviewing || busy"
        @click="restore"
        >查看原提交内容</Button
      >
      <div v-if="scope.pending.value && showPendingSummary" class="outside-recovery-summary">
        <strong>原提交内容（只读）</strong>
        <p>
          {{ scope.pending.value.payload.kind === 'PROCESS_ARRIVAL' ? '登记到厂' : '实际点收' }} ·
          {{ scope.pending.value.payload.source_no }} / {{ scope.pending.value.payload.source_line }} ·
          {{ scope.pending.value.payload.business_date }}
        </p>
        <p>
          {{ scope.pending.value.payload.item_code }} · {{ scope.pending.value.payload.quantity }}
          {{ scope.pending.value.payload.unit }}
        </p>
        <p v-for="(line, i) in scope.pending.value.payload.processing_allocations" :key="line.send_id">
          原发 {{ i + 1 }}：{{ semiVoucher(sendRow(line.send_id)?.data.source_no) || '当前原发待核' }} /
          {{ sendRow(line.send_id)?.data.source_line || '—' }} · 核销 {{ line.consumed_quantity }}
          {{ sendRow(line.send_id)?.data.unit || '' }} · 产出 {{ line.output_quantity }}
          {{ scope.pending.value.payload.unit }}
        </p>
      </div>
    </div>
    <SemiProcessingGroupDesk
      ref="groupDesk"
      :workspace="currentWorkspace"
      :order="order"
      hide-entry
      @saved="emit('saved', $event)"
    />
    <article v-for="t in displayedTasks" :key="t.id" class="outside-task" :data-semi-task="t.id">
      <div class="outside-identity">
        <strong
          >{{ rawNumber(t) }} <span v-if="t.data.source_version">{{ semiVoucher(t.data.source_version) }}</span></strong
        >
        <span>{{ t.data.item_name }} · {{ t.data.item_code }}{{ t.data.purpose ? ' · ' + t.data.purpose : '' }}</span>
        <small
          >{{ external(t) ? '委外' : t.data.task_origin === 'INTERNAL' ? '内部' : '历史类型待核' }} ·
          {{ t.data.counterparty }}</small
        >
      </div>
      <div v-if="t.reversed" class="outside-reversed">
        已冲销 · {{ t.business_date }} · 原计划 {{ t.data.quantity }} {{ t.data.unit }}
      </div>
      <dl v-else class="outside-counts">
        <div>
          <dt>计划产出</dt>
          <dd>{{ t.data.quantity }} {{ t.data.unit }}</dd>
        </div>
        <div>
          <dt>已点入库</dt>
          <dd>{{ t.received_quantity || '0' }} {{ t.data.unit }}</dd>
        </div>
        <div v-if="external(t)" :class="{ waiting: Number(outputProgress(t).arrived) > 0 }">
          <dt>已到未点</dt>
          <dd>{{ outputProgress(t).arrived }} {{ t.data.unit }}</dd>
        </div>
        <div v-else>
          <dt>原发笔数</dt>
          <dd>{{ sends(t).length }}</dd>
        </div>
        <div>
          <dt>{{ t.closed ? '已结产出差' : external(t) ? '尚未送到' : '尚待回货' }}</dt>
          <dd>
            {{
              t.closed
                ? t.settled_output_difference || '0'
                : external(t)
                  ? outputProgress(t).notArrived
                  : t.pending_output_quantity || '0'
            }}
            {{ t.data.unit }}
          </dd>
        </div>
        <p v-if="external(t) && Number(outputProgress(t).excess) > 0" class="waiting">
          含已到未点，超计划 {{ outputProgress(t).excess }} {{ t.data.unit }}
        </p>
        <p v-else-if="external(t) && !t.closed && allArrived(t) && !pendingArrivals(t).length">产出已收齐</p>
        <p v-if="!sends(t).length && !t.closed && (!external(t) || !ordinaryPlans(t).length)">
          尚未发料，请先登记加工发出。
        </p>
        <p v-else-if="!t.closed && (pendingInputs.has(t.id) || (external(t) && ordinaryPlans(t).length))">
          <template v-if="pendingInputs.has(t.id)"
            >待核销 {{ pendingInputs.get(t.id)
            }}<template v-if="external(t) && ordinaryPlans(t).length"> · </template></template
          ><template v-if="external(t) && ordinaryPlans(t).length"
            >{{ planExhausted(t) ? '原料已按计划发完' : allArrived(t) ? '原料计划余量' : '计划待发'
            }}<template v-if="!planExhausted(t)"
              ><span v-for="p in inputRemainders(t)" :key="[p.item_code, p.process_state, p.unit].join('/')">
                · {{ p.item_code }} {{ p.process_state }} {{ p.remaining }} {{ p.unit }}</span
              ></template
            ></template
          >
        </p>
      </dl>
      <div class="outside-actions">
        <template v-if="canOperate && !t.reversed && !t.closed && !t.read_only && !external(t)">
          <Button
            v-if="internalReturns(t).length === 1"
            size="sm"
            :disabled="!!scope.pending.value"
            @click="emit('original', 'PROCESS_RETURN', internalReturns(t)[0]!)"
            >登记加工回货</Button
          >
          <Button
            size="sm"
            :variant="sends(t).length ? 'outline' : 'default'"
            :disabled="!!scope.pending.value"
            @click="emit('send', t)"
            >登记加工发出</Button
          >
        </template>
        <template v-else-if="canOperate && !t.reversed && !t.closed && !t.read_only && !allArrived(t)">
          <Button
            v-if="eligibleInstant(t)"
            :disabled="!canInstant(t)"
            :variant="pendingArrivals(t).length ? 'outline' : 'default'"
            size="sm"
            @click="beginInstant(t)"
            >当场点收</Button
          >
          <Button v-if="sends(t).length" :disabled="!!scope.pending.value" variant="outline" size="sm" @click="begin(t)"
            >先登记到厂</Button
          >
          <Button
            v-if="!sends(t).length || !planExhausted(t)"
            :disabled="!!scope.pending.value"
            :variant="sends(t).length ? 'outline' : 'default'"
            size="sm"
            @click="emit('send', t)"
            >登记加工发出</Button
          >
        </template>
        <Button variant="outline" size="sm" :data-semi-focus="'detail:' + t.id" @click="emit('detail', t)"
          >查看加工原单</Button
        >
        <Button v-if="!t.reversed && closureFor(t)" variant="outline" size="sm" @click="emit('detail', closureFor(t)!)"
          >结差凭证</Button
        >
        <SemiRowActionMenu :items="moreActions(t)" :disabled="!!scope.pending.value" @choose="moreAction(t, $event)" />
      </div>
      <div v-for="a in pendingArrivals(t)" :key="a.id" class="outside-arrival outside-waiting">
        <span
          >{{ rawNumber(a) }} · 到厂 {{ a.data.quantity }} {{ a.data.unit }} · 待点收
          {{ remaining(a.data.quantity, a.received_quantity) }} {{ a.data.unit }}</span
        ><Button
          v-if="canOperate && !t.closed && !t.read_only"
          :disabled="!!scope.pending.value"
          size="sm"
          @click="begin(t, a)"
          >实际点收（入库）</Button
        >
      </div>
      <details v-if="!t.reversed" class="outside-history" :open="autoOpen(t)" @toggle="noteExpansion(t.id, $event)">
        <summary>
          <span>原料核销与交接明细</span
          ><small
            >{{ t.data.production_no ? '生产单 ' + t.data.production_no : external(t) ? '独立委外' : '内部加工' }} ·
            开单 {{ t.business_date }}</small
          >
          <small v-if="t.data.due_date" :class="{ overdue: overdue(t) }"
            >{{ t.closed ? '原定' : overdue(t) ? '已逾期 · 应回' : '应回' }} {{ t.data.due_date }}</small
          >
        </summary>
        <template v-if="expanded.has(t.id) || autoOpen(t)">
          <div v-for="s in followupSends(t)" :key="s.id" class="outside-raw-return">
            <span>原发 {{ rawNumber(s) }} · {{ s.data.item_code }} {{ s.data.process_state }}</span>
            <strong
              >{{ t.output_only_closed ? '应退' : '待退或待耗' }} {{ s.input_pending_quantity }}
              {{ s.data.unit }}</strong
            >
            <span v-if="t.input_due_date" :class="{ overdue: t.input_due_date <= shanghaiToday() }"
              >余料应退 {{ t.input_due_date
              }}{{
                t.input_due_date < shanghaiToday()
                  ? '（已逾期）'
                  : t.input_due_date === shanghaiToday()
                    ? '（今天到期）'
                    : ''
              }}</span
            >
            <Button
              v-if="canOperate && !t.read_only && internalReturns(t).length > 1 && canInternalReturn(s)"
              size="sm"
              :aria-label="'加工回货 ' + rawNumber(s)"
              :disabled="!!scope.pending.value"
              @click="emit('original', 'PROCESS_RETURN', s)"
              >登记加工回货</Button
            >
            <Button
              v-if="canOperate && !t.read_only && semiHandoffActions(s).some((a) => a.kind === 'RETURN')"
              size="sm"
              :variant="t.output_only_closed ? 'default' : 'outline'"
              :disabled="!!scope.pending.value"
              :aria-label="'原物料退回 ' + rawNumber(s)"
              @click="emit('original', 'RETURN', s)"
              >原物料退回</Button
            >
          </div>
          <SemiProcessingOrderSummary
            :task="t"
            :workspace="currentWorkspace"
            hide-output-progress
            @detail="emit('detail', $event)"
          />
          <details
            v-if="arrivals(t).some((a) => Number(remaining(a.data.quantity, a.received_quantity)) === 0)"
            class="outside-history"
          >
            <summary>已点清的到厂凭证</summary>
            <div
              v-for="a in arrivals(t).filter((a) => Number(remaining(a.data.quantity, a.received_quantity)) === 0)"
              :key="a.id"
            >
              {{ rawNumber(a) }} · 到厂 {{ a.data.quantity }} {{ a.data.unit }} · 待点收 0
            </div>
          </details>
        </template>
      </details>
    </article>
  </section>
  <WarehouseDetailDialog
    v-if="mode && task"
    :title="mode === 'arrival' ? '登记外发到厂' : '外发实际点收'"
    :description="rawNumber(task) + ' · ' + task.data.counterparty + ' · ' + task.data.item_code + ' ' + task.data.unit"
    :icon="Truck"
    close-label="关闭外发操作"
    @open-auto-focus="startAtEntry"
    @close="close"
  >
    <form id="semi-outside-command" class="outside-form" @submit.prevent="submit">
      <p v-if="pointArrival" class="outside-alloc">
        原到厂 {{ rawNumber(pointArrival) }} · 到厂 {{ pointArrival.data.quantity }} {{ task.data.unit }} · 已点
        {{ pointArrival.received_quantity || '0' }} {{ task.data.unit }} ·
        <strong
          >待点收 {{ remaining(pointArrival.data.quantity, pointArrival.received_quantity) }}
          {{ task.data.unit }}</strong
        >
        <small v-if="Number(pointArrival.received_quantity) > 0">分次点收，请填本次凭证号或同一凭证的新行号。</small>
      </p>
      <p v-else-if="currentTask" class="outside-alloc" :class="{ 'outside-excess': excessArrival }" role="status">
        计划 {{ currentTask.data.quantity }} {{ task.data.unit }} · 已点 {{ currentTask.received_quantity || '0' }} ·
        已到未点 {{ outputProgress(currentTask).arrived }} · 尚未送到 {{ outputProgress(currentTask).notArrived }}
        {{ task.data.unit }}
        <strong v-if="excessArrival"
          >本次含超交 {{ excessArrival }} {{ task.data.unit }}。按实物登记，超交部分不会自动增加应付。</strong
        >
      </p>
      <label
        >业务日期<input v-model="date" type="date" required :disabled="busy || !!frozen" aria-label="外发业务日期"
      /></label>
      <label
        >本次凭证号<input
          ref="paperField"
          v-model.trim="paper"
          required
          :disabled="busy || !!frozen"
          aria-label="外发本次凭证号"
      /></label>
      <label
        >凭证行号（自动带出）<input v-model.trim="line" required :disabled="busy || !!frozen" aria-label="外发凭证行号"
      /></label>
      <label
        >{{ mode === 'arrival' ? '到厂数量' : '实际点收量' }}（{{ task.data.unit }}）<input
          ref="quantityField"
          v-model.trim="qty"
          required
          inputmode="decimal"
          :disabled="busy || !!frozen"
          aria-label="外发本次数量"
      /></label>
      <template v-if="mode === 'point'">
        <label
          >入库仓位<SemiLocationPicker
            v-model="location"
            :disabled="busy || !!frozen"
            label="外发入库仓位"
            :locations="currentWorkspace.locations || []"
        /></label>
        <label>批号（选填）<input v-model.trim="lot" :disabled="busy || !!frozen" /></label>
        <SemiReceiptPacks
          v-model="packs"
          v-model:confirmed="confirmedPack"
          v-model:actual="qty"
          :unit="task.data.unit"
          :disabled="busy || !!frozen"
        />
        <SemiPointSources
          v-if="allocations.length > 1"
          :allocations="allocations"
          :point="qty"
          :lookup="sendRow"
          :unit="task.data.unit"
          :disabled="busy || !!frozen"
          v-model:only-send="onlySend"
        />
        <div v-else-if="allocations.length === 1" class="outside-alloc">
          <template v-for="(row, index) in allocations" :key="row.send_id">
            <strong
              >{{ rawNumber(sendRow(row.send_id)) }} · {{ sendRow(row.send_id)?.business_date }} ·
              {{ sendRow(row.send_id)?.data.item_code }} · {{ sendRow(row.send_id)?.data.unit }}</strong
            ><small
              >待核销 {{ sendRow(row.send_id)?.input_pending_quantity || '0' }}
              {{ sendRow(row.send_id)?.data.unit }}</small
            >
            <label
              >实耗（{{ sendRow(row.send_id)?.data.unit }}）<input
                v-model.trim="row.consumed_quantity"
                inputmode="decimal"
                :aria-label="'原发核销量' + (index + 1)"
                :disabled="busy || !!frozen"
            /></label>
            <label
              >本次产出（自动）（{{ task.data.unit }}）<input
                v-model.trim="row.output_quantity"
                readonly
                inputmode="decimal"
                :aria-label="'原发产出分配' + (index + 1)"
                :disabled="busy || !!frozen"
            /></label>
          </template>
        </div>
      </template>
      <p v-if="error" role="alert" class="fabric-row-error">{{ error }}</p>
      <div v-if="frozen" class="outside-alloc">
        <p v-if="reviewResult">{{ reviewResult }}</p>
        <Button type="button" variant="outline" :disabled="reviewing || busy" @click="readCurrent"
          >查看上次提交结果</Button
        ><Button type="button" variant="outline" :disabled="reviewing || busy" @click="resolveCurrent"
          >核实并停止重试</Button
        ><Button type="button" variant="outline" :disabled="busy || reviewing" @click="close"
          >返回列表，保留本单</Button
        >
      </div>
    </form>
    <template #actions
      ><template v-if="discardAsked"
        ><span role="alert">本次填写未保存，放弃不入库。</span
        ><Button variant="outline" @click="discardAsked = false">继续填写</Button
        ><Button variant="destructive" @click="finishClose">放弃本次填写</Button></template
      ><template v-else
        ><span v-if="quantityIssue" role="status">{{ quantityIssue }}</span
        ><span v-if="rereadNote" role="status">{{ rereadNote }}</span
        ><Button v-if="rereadRequired && !frozen" variant="outline" :disabled="rereading || busy" @click="reread"
          >重新读取原单</Button
        ><Button
          type="submit"
          form="semi-outside-command"
          :variant="excessArrival && !frozen ? 'outline' : 'default'"
          :disabled="busy || reviewing || (!frozen && (!!quantityIssue || rereadRequired || rereading))"
          >{{
            frozen
              ? '用原内容重试'
              : mode === 'arrival'
                ? excessArrival
                  ? '按实登记超交（不入库）'
                  : '确认到厂（不入库）'
                : '确认实际点收（一次入库）'
          }}</Button
        ></template
      ></template
    >
  </WarehouseDetailDialog>
  <SemiDecisionDialog ref="decisionPrompt" />
</template>
<style scoped>
.outside-excess strong {
  display: block;
  color: #92400e;
  font-weight: 600;
  margin-top: 6px;
}
.semi-outside-desk {
  margin: 0;
  display: grid;
  gap: 0;
  min-width: 0;
}
.outside-task {
  display: grid;
  grid-template-columns: minmax(195px, 1fr) minmax(315px, 1.7fr) minmax(362px, 1.4fr);
  align-items: center;
  gap: 4px 22px;
  padding: 12px 20px;
  border-bottom: 1px solid var(--border);
  font-size: 13px;
  scroll-margin-block: 112px 18px;
}
.outside-recovery {
  padding: 12px;
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}
.outside-recovery p {
  width: 100%;
}
.outside-task small,
.outside-alloc small {
  display: block;
  color: var(--muted-foreground);
  font-size: 12px;
}
.outside-reversed {
  color: var(--muted-foreground);
}
.outside-identity {
  display: grid;
  min-width: 0;
  gap: 2px;
  overflow-wrap: anywhere;
}
.outside-identity strong {
  font-size: 15px;
  font-variant-numeric: tabular-nums;
}
.outside-identity strong span {
  font-weight: 400;
  font-size: 12px;
  color: var(--muted-foreground);
}
.outside-raw-return {
  display: flex;
  gap: 6px 16px;
  align-items: center;
  flex-wrap: wrap;
  border-top: 1px solid var(--border);
  min-height: 38px;
  padding: 6px 0;
}
.outside-history .overdue {
  color: var(--destructive);
  font-weight: 650;
}
.outside-raw-return strong {
  font-variant-numeric: tabular-nums;
  margin-right: auto;
}
.outside-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  justify-content: flex-end;
}
.outside-counts {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 8px;
  border-left: 1px solid var(--border);
  padding-left: 18px;
}
.outside-counts dt,
.outside-counts p {
  color: var(--muted-foreground);
  font-size: 12px;
}
.outside-counts dd {
  font-size: 16px;
  font-weight: 650;
  margin-top: 4px;
  font-variant-numeric: tabular-nums;
  overflow-wrap: anywhere;
}
.outside-counts p {
  grid-column: 1/-1;
}
.outside-counts .waiting {
  color: #945a04;
}
.outside-history {
  grid-column: 1/-1;
  min-width: 0;
  overflow-wrap: anywhere;
}
.outside-history summary {
  width: fit-content;
  cursor: pointer;
  color: var(--primary);
  font-size: 13px;
  font-weight: 550;
  padding: 3px 0;
}
.outside-history > summary > small {
  display: inline;
  font-weight: 400;
  margin-left: 18px;
}
.outside-task :is(button, summary) {
  scroll-margin-block: 118px 20px;
}
.outside-task:focus-within {
  background: color-mix(in srgb, var(--muted) 32%, transparent);
}
.outside-task:last-child {
  border-bottom: 0;
}
.outside-waiting {
  background: var(--muted);
  padding: 8px 12px;
  border-radius: 6px;
}
.outside-arrival {
  grid-column: 1/-1;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
@media (max-width: 1080px) {
  .outside-task {
    grid-template-columns: minmax(170px, 1fr) minmax(320px, 1.6fr);
  }
  .outside-actions {
    grid-column: 1/-1;
    justify-content: flex-start;
  }
}
@media (max-width: 650px) {
  .outside-history > summary > small {
    display: block;
    margin-left: 15px;
  }
  .outside-counts {
    padding: 8px 0;
    border: 0;
  }
  .outside-task {
    padding: 12px;
    gap: 8px;
  }
}
@media (max-width: 430px) {
  .outside-counts {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
.outside-form,
.outside-alloc {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}
.outside-form label {
  display: grid;
  gap: 4px;
}
.outside-form input,
.outside-form select {
  border: 1px solid var(--border);
  border-radius: 6px;
  min-width: 0;
  min-height: 40px;
  padding: 7px;
}
.outside-alloc {
  grid-column: 1/-1;
  border: 1px solid var(--border);
  padding: 10px;
  border-radius: 8px;
}
p.outside-alloc {
  display: block;
  font-variant-numeric: tabular-nums;
  line-height: 1.65;
  overflow-wrap: anywhere;
}
.outside-alloc strong,
.outside-alloc small {
  grid-column: 1/-1;
}
@media (max-width: 650px) {
  .outside-task {
    grid-template-columns: minmax(0, 1fr);
  }
  .outside-actions {
    justify-content: flex-start;
  }
  .semi-outside-desk {
    margin: 8px 0;
  }
}
@media (max-width: 379px) {
  .outside-form,
  .outside-alloc {
    grid-template-columns: minmax(0, 1fr);
  }
}
.outside-form label {
  min-width: 0;
}
.outside-form label > input {
  width: 100%;
  max-width: 100%;
}
</style>
