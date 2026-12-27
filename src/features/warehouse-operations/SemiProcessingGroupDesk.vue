<script setup lang="ts">
import { compareSemiTasks, type SemiTaskOrder } from './semiTaskOrder'
import { paperKey, receiptPaperIssue } from './semiPaper'
import { useTemplateRef } from 'vue'
import SemiDecisionDialog from './SemiDecisionDialog.vue'
import SemiGroupTaskPicker from './SemiGroupTaskPicker.vue'
import { computed, ref, watch } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router'
import { externalOutputProgress } from './semiProcessingChoices'
import { remaining } from './operations'
import SemiLocationPicker from './SemiLocationPicker.vue'
import SemiReceiptPacks from './SemiReceiptPacks.vue'
import { Button } from '@/components/ui/button'
import { Truck } from '@lucide/vue'
import WarehouseDetailDialog from '@/features/warehouse-foundation/WarehouseDetailDialog.vue'
import { http, getApiErrorMessage } from '@/lib/http'
import { warehouseRequestId } from './requestIdentity'
import { shanghaiToday } from './semiInventorySetup'
import { useSemiCommandScope, uncertainSemiCommand } from './semiCommandScope'
import { receiptQuantity, quantityText } from './receiptQuantities'
import { allocationIssue, allocationsFor, filledAllocations } from './semiPointAllocation'
import SemiPointSources from './SemiPointSources.vue'
import { postingWarning } from './semiPostingWindow'
import { receiptMicros, packInspection, type SemiPacking } from './semiReceiptQuantity'
import {
  warehouseOperationsApi as api,
  type WarehouseDocument,
  type WarehouseOperationsWorkspace,
} from '@/api/warehouseOperations'
type Allocation = { send_id: string; consumed_quantity: string; output_quantity: string }
type Row = {
  onlySend?: string
  splitArrival?: boolean
  receipt_packs?: SemiPacking[]
  confirmed_pack_difference?: boolean
  key: number
  alternate_point: boolean
  task_id: string
  arrival_id: string
  source_line: string
  arrived_quantity: string
  point_quantity: string
  point_no: string
  point_line: string
  location_id: string
  lot: string
  allocations: Allocation[]
  actual_consumed: string
}
type Body = {
  factory_id: 'huakang-c'
  request_id: string
  expected_revision: number
  business_date: string
  confirmed: boolean
  processor_id: string
  paper: string
  rows: Omit<Row, 'key' | 'actual_consumed' | 'alternate_point' | 'splitArrival' | 'onlySend'>[]
}
const props = defineProps<{ workspace: WarehouseOperationsWorkspace; hideEntry?: boolean; order?: SemiTaskOrder }>()
const emit = defineEmits<{ saved: [message?: string] }>()
const scope = useSemiCommandScope<Body>('semi-f3-processing-group')
const rereadRequired = ref(false),
  rereading = ref(false),
  rereadNote = ref('')
const refreshed = ref<WarehouseOperationsWorkspace>()
const currentWorkspace = computed(() =>
  refreshed.value && refreshed.value.revision >= props.workspace.revision ? refreshed.value : props.workspace,
)
async function reread() {
  if (busy.value || rereading.value || pending.value) return
  const ticket = scope.readTicket()
  rereading.value = true
  try {
    const w = await api.workspace('semi')
    if (scope.validRead(ticket)) {
      refreshed.value = w
      rereadRequired.value = false
      err.value = ''
      rereadNote.value = '已重新读取原单及库存；保留本次填写，请核对最新余量后重新确认。未自动提交。'
      confirmed.value = false
    }
  } catch (e) {
    if (scope.validRead(ticket)) rereadNote.value = getApiErrorMessage(e) + '；未成功重新读取，不能提交。'
  } finally {
    if (scope.validRead(ticket)) rereading.value = false
  }
}

const open = ref(false),
  busy = ref(false),
  err = ref(''),
  msg = ref(''),
  party = ref(''),
  paper = ref(''),
  day = ref(shanghaiToday()),
  rows = ref<Row[]>([]),
  confirmed = ref(false)
const focusedTask = ref(''),
  discardAsked = ref(false),
  initialDraft = ref(''),
  partyChange = ref('')
const pending = computed(() => scope.pending.value?.payload)
const tasks = computed(() =>
  currentWorkspace.value.documents
    .filter((t) => t.kind === 'TASK' && !t.closed && !t.reversed && t.data.task_origin === 'EXTERNAL')
    .sort((a, b) => compareSemiTasks(props.order || 'party', a, b)),
)
const parties = computed(() =>
  Array.from(new Map(tasks.value.map((t) => [t.data.semi_processor_id || '', t.data.counterparty])).entries()).filter(
    ([id]) => id,
  ),
)
const actualSends = (taskId: string) =>
  currentWorkspace.value.documents.filter((s) => s.kind === 'PROCESS_SEND' && !s.reversed && s.data.task_id === taskId)
const chosen = computed(() => tasks.value.filter((t) => t.data.semi_processor_id === party.value))
const validGroup = computed(
  () =>
    rows.value.length > 0 &&
    rows.value.every(
      (r) =>
        r.task_id &&
        actualSends(r.task_id).length > 0 &&
        r.allocations.some((a) => a.consumed_quantity !== '' || a.output_quantity !== '') &&
        r.allocations
          .filter((a) => a.consumed_quantity !== '' || a.output_quantity !== '')
          .every((a) => a.consumed_quantity !== ''),
    ),
)
const docs = (id: string) => currentWorkspace.value.documents.find((r) => r.id === id)
const locs = computed(() => currentWorkspace.value.locations?.filter((r) => r.status === 'ACTIVE') || [])
let serial = 0
const partyField = useTemplateRef<HTMLSelectElement>('partyField')
const paperField = useTemplateRef<HTMLInputElement>('paperField')
function startAtEntry(event: Event) {
  const entry = party.value ? paperField.value : partyField.value
  if (pending.value || !entry || entry.disabled) return
  event.preventDefault()
  entry.focus({ preventScroll: true })
}
function canBegin(task?: WarehouseDocument) {
  return (
    workspaceAllowed() &&
    scope.ready.value &&
    !busy.value &&
    !open.value &&
    !pending.value &&
    (!task ||
      (tasks.value.some((t) => t.id === task.id) && !!task.data.semi_processor_id && actualSends(task.id).length > 0))
  )
}
function begin(task?: WarehouseDocument) {
  if (!canBegin(task)) return
  rereadRequired.value = false
  rereadNote.value = ''
  refreshed.value = undefined
  discardAsked.value = false
  partyChange.value = ''
  focusedTask.value = task?.id || ''
  rows.value = []
  party.value = task?.data.semi_processor_id || ''
  paper.value = ''
  day.value = shanghaiToday()
  confirmed.value = false
  msg.value = err.value = ''
  add()
  if (task) {
    rows.value[0]!.task_id = task.id
    selectTask(rows.value[0]!)
  }
  initialDraft.value = draftKey()
  open.value = true
}
const workspaceAllowed = () => props.workspace.permissions.operate
defineExpose({ begin, canBegin })
function draftKey() {
  return JSON.stringify([party.value, paper.value, day.value, rows.value, confirmed.value])
}
const dirty = computed(() => draftKey() !== initialDraft.value)
const title = computed(() =>
  focusedTask.value ? '原单当场点收 · ' + (docs(focusedTask.value)?.data.source_no || '原任务') : '同厂同趟集中点收',
)
function close() {
  if (busy.value) return
  if (pending.value) {
    open.value = false
    return
  }
  if (dirty.value) discardAsked.value = true
  else open.value = false
}
function finishClose() {
  discardAsked.value = false
  open.value = false
}
async function canLeave() {
  return (
    !busy.value &&
    (!open.value ||
      !!pending.value ||
      !dirty.value ||
      !!(await decisionPrompt.value?.ask('放弃本次点收？', '这张送货单尚未提交，离开会清除已填的数量和分摊。')))
  )
}
onBeforeRouteLeave(canLeave)
onBeforeRouteUpdate(canLeave)
function setParty(e: Event) {
  const el = e.target as HTMLSelectElement
  const next = el.value
  if (next === party.value) return
  el.value = party.value
  if (party.value && rows.value.some((r) => r.task_id || hasInput(r))) {
    partyChange.value = next || '__empty__'
    return
  }
  applyParty(next)
}
function applyParty(next: string) {
  if (party.value) paper.value = ''
  party.value = next
  focusedTask.value = ''
  rows.value = []
  add()
  partyChange.value = ''
  confirmed.value = false
}
function actualArrival(row: Pick<Row, 'arrival_id' | 'splitArrival' | 'arrived_quantity' | 'point_quantity'>) {
  return row.arrival_id ? '' : row.splitArrival ? row.arrived_quantity : row.point_quantity
}
function extraArrival(row: Row) {
  const task = docs(row.task_id)
  if (!task || row.arrival_id) return false
  const total = rows.value
    .filter((r) => !r.arrival_id && r.task_id === row.task_id)
    .reduce((v, r) => v + (receiptMicros(actualArrival(r), false) ?? 0n), 0n)
  return total > (receiptMicros(externalOutputProgress(task, currentWorkspace.value.documents).notArrived, true) ?? 0n)
}
const verify = computed(
  () =>
    !!rereadNote.value ||
    rows.value.some((r) => r.splitArrival || extraArrival(r) || (r.allocations.length > 1 && !r.onlySend)),
)
const missing = computed(() => {
  const usedBySend = new Map<string, bigint>()
  const counted = new Map<string, bigint>()
  const list: string[] = []
  const lock = postingWarning(currentWorkspace.value.posting_window, day.value, 'PROCESS_RETURN')
  if (lock) list.push(lock)
  if (!party.value) list.push('加工方')
  if (!paper.value) list.push('送货原纸单')
  if (!day.value) list.push('实际业务日')
  rows.value.forEach((r, i) => {
    const needs: string[] = []
    if (!r.task_id || !chosen.value.some((t) => t.id === r.task_id) || !actualSends(r.task_id).length)
      needs.push('有实际原发的加工任务')
    if (!r.source_line) needs.push('请在其他凭证中补送货行号')
    if (!r.arrival_id && r.splitArrival) {
      const total = receiptMicros(r.arrived_quantity, false)
      if (total === undefined) needs.push('实际到厂数量')
      else if ((receiptMicros(r.point_quantity, false) ?? 0n) > total) needs.push('点收不可超过到厂量')
    }
    if (receiptMicros(r.point_quantity, false) === undefined) needs.push('实际点收数量')
    if (r.alternate_point && (!r.point_no || !r.point_line)) needs.push('实际点收凭证及行号')
    if (!r.location_id || !locs.value.some((l) => l.id === r.location_id)) needs.push('有效入库仓位')
    const a = docs(r.arrival_id)
    const point = receiptMicros(r.point_quantity, false)
    if (r.arrival_id) {
      const total = (counted.get(r.arrival_id) ?? 0n) + (point ?? 0n)
      counted.set(r.arrival_id, total)
      if (
        !a ||
        a.reversed ||
        a.data.task_id !== r.task_id ||
        paperKey(a.data.source_no) !== paperKey(paper.value) ||
        paperKey(a.data.source_line) !== paperKey(r.source_line) ||
        total > (receiptMicros(a.data.quantity, true) ?? 0n) - (receiptMicros(a.received_quantity || '0', true) ?? 0n)
      )
        needs.push('原到厂凭证或待点量已变化，请核对')
    }
    if (rows.value.some((prev, j) => j < i && paperKey(prev.source_line) === paperKey(r.source_line)))
      needs.push('送货原表行号重复')
    const scopeOfRow = {
      records: currentWorkspace.value.master_records,
      party: docs(r.task_id)?.data.counterparty,
      processorId: party.value,
      taskId: r.task_id,
    }
    const duplicate =
      (!r.arrival_id &&
        receiptPaperIssue(currentWorkspace.value.documents, {
          ...scopeOfRow,
          kind: 'PROCESS_ARRIVAL',
          paper: paper.value,
          line: r.source_line,
        })) ||
      receiptPaperIssue(currentWorkspace.value.documents, {
        ...scopeOfRow,
        kind: 'PROCESS_RETURN',
        arrivalId: r.arrival_id,
        paper: r.alternate_point ? r.point_no : paper.value,
        line: r.alternate_point ? r.point_line : r.source_line,
      })
    if (duplicate) needs.push(duplicate)
    if (
      r.alternate_point &&
      paperKey(r.point_no) === paperKey(paper.value) &&
      rows.value.some((other) => other !== r && paperKey(other.source_line) === paperKey(r.point_line))
    )
      needs.push('点收凭证行已属于另一行到厂明细')
    const allocation = allocationIssue(r.allocations, r.task_id, point, docs, usedBySend, day.value)
    if (allocation && r.task_id) needs.push(allocation)
    if (a && day.value && day.value < a.business_date) needs.push('点收日不能早于原到厂日')
    const voucher = (row: Row) =>
      JSON.stringify(
        (row.alternate_point ? [row.point_no, row.point_line] : [paper.value, row.source_line]).map(paperKey),
      )
    if (rows.value.some((prev, j) => j < i && voucher(prev) === voucher(r))) needs.push('点收凭证及行号重复')
    const pack = packInspection(r.receipt_packs || [], r.point_quantity, !!r.confirmed_pack_difference)
    if (pack.blocking) needs.push(pack.status)

    if (needs.length) list.push('第 ' + (i + 1) + ' 行：' + needs.join('、'))
  })
  if (verify.value && !confirmed.value) list.push('核对差异及原发分配')
  return list
})
function hasInput(row: Row) {
  return !!(
    row.arrival_id ||
    row.point_quantity ||
    row.arrived_quantity ||
    row.location_id ||
    row.lot ||
    row.point_no ||
    row.actual_consumed ||
    row.allocations.some((a) => a.consumed_quantity || a.output_quantity) ||
    row.receipt_packs?.length
  )
}
async function removeRow(row: Row) {
  if (pending.value || busy.value || !open.value) return
  if (
    hasInput(row) &&
    !(await decisionPrompt.value?.ask(
      '移除本次点收明细？',
      '将清除 ' + (docs(row.task_id)?.data.source_no || '这一行') + ' 已填的数量、仓位和分摊，其他行保留。',
      '移除本行',
      '保留明细',
    ))
  )
    return
  const index = rows.value.indexOf(row)
  if (index === -1 || !open.value || busy.value || pending.value || (focusedTask.value && index === 0)) return
  rows.value.splice(index, 1)
  if (!rows.value.length) add()
}
function chooseTask(id: string, selected: boolean) {
  if (
    focusedTask.value ||
    busy.value ||
    pending.value ||
    !open.value ||
    !chosen.value.some((t) => !t.read_only && t.id === id) ||
    !actualSends(id).length
  )
    return
  const existing = rows.value.filter((r) => r.task_id === id)
  if (!selected) {
    if (existing.length === 1) void removeRow(existing[0]!)
    return
  }
  if (existing.length) return
  let row = rows.value.find((r) => !r.task_id && !hasInput(r))
  if (!row) {
    if (rows.value.length >= 100) return
    add()
    row = rows.value.at(-1)!
  }
  row.task_id = id
  selectTask(row)
  matchArrival(row)
}
async function changeTask(row: Row, event: Event) {
  const el = event.target as HTMLSelectElement
  const next = el.value
  el.value = row.task_id
  if (next === row.task_id || pending.value || busy.value) return
  if (row.task_id && hasInput(row)) {
    if (
      !(await decisionPrompt.value?.ask(
        '改选加工任务？',
        '将清空本行点收数量、仓位和原发分摊，防止把旧数据带入新单。',
        '改选并清空本行',
        '保留原单',
      ))
    )
      return
    if (!rows.value.includes(row) || !open.value || pending.value || busy.value) return
    Object.assign(row, {
      location_id: '',
      actual_consumed: '',
      alternate_point: false,
      point_no: '',
      point_line: '',
      point_quantity: '',
      lot: '',
      receipt_packs: [],
      confirmed_pack_difference: false,
    })
  }
  row.task_id = next
  selectTask(row)
  if (next) matchArrival(row)
}
function add() {
  if (rows.value.length >= 100) return
  let n = 1
  while (rows.value.some((r) => paperKey(r.source_line) === String(n))) n++
  rows.value.push({
    key: ++serial,
    splitArrival: false,
    alternate_point: false,
    task_id: '',
    arrival_id: '',
    source_line: String(n),
    arrived_quantity: '',
    point_quantity: '',
    point_no: '',
    point_line: '',
    location_id: '',
    lot: '',
    allocations: [],
    actual_consumed: '',
  })
}
function selectTask(r: Row) {
  r.arrival_id = ''
  r.arrived_quantity = ''
  r.splitArrival = false
  r.onlySend = ''
  r.allocations = allocationsFor(actualSends(r.task_id))
}
function arrivals(r: Row) {
  return currentWorkspace.value.documents.filter(
    (a) =>
      a.kind === 'PROCESS_ARRIVAL' &&
      !a.reversed &&
      a.data.task_id === r.task_id &&
      paperKey(a.data.source_no) === paperKey(paper.value) &&
      Number(a.data.quantity) > Number(a.received_quantity || 0),
  )
}
function matchArrival(r: Row) {
  const candidates = currentWorkspace.value.documents.filter(
    (a) =>
      a.kind === 'PROCESS_ARRIVAL' &&
      !a.reversed &&
      paperKey(a.data.source_no) === paperKey(paper.value) &&
      paperKey(a.data.source_line) === paperKey(r.source_line) &&
      chosen.value.some((t) => t.id === a.data.task_id) &&
      Number(a.data.quantity) > Number(a.received_quantity || 0),
  )
  if (candidates.length === 1 && (!r.task_id || r.task_id === candidates[0]!.data.task_id)) {
    if (!r.task_id) {
      r.task_id = candidates[0]!.data.task_id
      selectTask(r)
    }
    selectArrival(r, candidates[0]!.id)
  }
}
function clearProof(r: Row) {
  if (r.point_no) msg.value = '已清除上张单的点收凭证。请核对本次点收数量、实耗和仓位。'
  r.alternate_point = false
  r.point_no = ''
  r.point_line = ''
}
watch(
  paper,
  (next, previous) => {
    if (!open.value || !previous || paperKey(next) === paperKey(previous) || pending.value) return
    for (const r of rows.value) {
      r.arrival_id = ''
      clearProof(r)
    }
  },
  { flush: 'sync' },
)
function selectArrival(r: Row, id: string) {
  if (r.arrival_id === id) return
  clearProof(r)
  r.arrival_id = id
  r.splitArrival = false
  const a = docs(id)
  if (!a) return
  r.source_line = a.data.source_line
  r.arrived_quantity = ''
  if (Number(a.received_quantity || 0) > 0) {
    r.alternate_point = true
    if (!r.point_line) r.point_line = r.source_line
  }
}
function canSuggest(r: Row) {
  const pool = r.allocations
    .map((a) => docs(a.send_id))
    .filter((x): x is WarehouseDocument => !!x && Number(x.input_pending_quantity) > 0)
  function same(s: WarehouseDocument) {
    const x = s.batch_snapshot || s.data
    return JSON.stringify([x.item_code, x.item_name, x.process_state, x.unit, x.production_no, x.release_id])
  }
  return (
    !r.onlySend &&
    pool.length > 1 &&
    pool.length === r.allocations.length &&
    pool.every((s) => s.batch_snapshot?.production_no || s.data.production_no) &&
    new Set(pool.map(same)).size === 1
  )
}
async function suggest(r: Row) {
  const pool = r.allocations.map((a) => docs(a.send_id)).filter((x): x is WarehouseDocument => !!x)
  const q = receiptQuantity(r.actual_consumed),
    out = receiptQuantity(r.point_quantity)
  if (!canSuggest(r) || q === undefined || q <= 0n || out === undefined || out <= 0n) {
    err.value = '仅同料、同规格名称、状态、单位和归属且各原发均有余额时，可按有效剩余测算；请手工核实。'
    return
  }
  const weights = pool.map((s) => receiptQuantity(s.input_pending_quantity || '0') || 0n),
    sum = weights.reduce((a, b) => a + b, 0n)
  if (q > sum || !sum) {
    err.value = '实际核销量超过原发余额'
    return
  }
  if (filledAllocations(r.allocations).length) {
    const prior = JSON.stringify(r)
    if (
      !(await decisionPrompt.value?.ask(
        '重新分摊本行？',
        '重新测算将替换本行已填的实耗和产出分配。其他送货行保持不变。',
        '替换本行分配',
        '保留已填分配',
      ))
    )
      return
    if (
      busy.value ||
      pending.value ||
      !open.value ||
      !rows.value.includes(r) ||
      prior !== JSON.stringify(r) ||
      !canSuggest(r)
    )
      return
  }
  const portions = weights.map((w) => (q * w) / sum)
  let residual = q - portions.reduce((a, b) => a + b, 0n)
  for (let i = 0; i < weights.length && residual > 0n; i++) {
    const free = weights[i]! - portions[i]!,
      take = free < residual ? free : residual
    portions[i] = portions[i]! + take
    residual -= take
  }
  let output = out
  r.allocations.forEach((a, i) => {
    const qo = i === weights.length - 1 ? output : (out * weights[i]!) / sum
    a.consumed_quantity = quantityText(portions[i]!)
    a.output_quantity = quantityText(qo)
    output -= qo
  })
  err.value = ''
  msg.value = '仅建议，按剩余量分配，未入账；请人工逐行核对。'
  confirmed.value = false
}
function setAlternate(row: Row, event: Event) {
  row.alternate_point = (event.target as HTMLInputElement).checked
  if (row.alternate_point && !row.point_line) row.point_line = row.source_line
}
function restore() {
  const p = pending.value
  if (!p) return
  discardAsked.value = false
  partyChange.value = ''
  focusedTask.value = ''
  party.value = p.processor_id
  paper.value = p.paper
  day.value = p.business_date
  rows.value = p.rows.map((r) => ({
    ...r,
    key: ++serial,
    actual_consumed: '',
    splitArrival: !!r.arrived_quantity && r.arrived_quantity !== r.point_quantity,
    alternate_point: r.point_no !== p.paper || r.point_line !== r.source_line,
  }))
  open.value = true
}
watch(
  [scope.identity, workspaceAllowed],
  () => {
    msg.value = ''
    party.value = ''
    focusedTask.value = ''
    paper.value = ''
    rereadRequired.value = false
    rereading.value = false
    rereadNote.value = ''
    refreshed.value = undefined
    open.value = false
    rows.value = []
    err.value = ''
    busy.value = false
    discardAsked.value = false
    partyChange.value = ''
    if (workspaceAllowed()) restore()
  },
  { immediate: true },
)
watch(
  () => rows.value.map((r) => [r.key, r.point_quantity, r.allocations.length]),
  () => {
    if (!pending.value)
      for (const r of rows.value) if (r.allocations.length === 1) r.allocations[0]!.output_quantity = r.point_quantity
  },
  { flush: 'sync' },
)
watch(
  [party, paper, day, rows],
  () => {
    if (!pending.value) {
      confirmed.value = false
      if (!rereadRequired.value) err.value = ''
    }
  },
  { deep: true, flush: 'sync' },
)
async function save() {
  if (!scope.ready.value || busy.value || (!pending.value && (rereadRequired.value || rereading.value))) return
  let p = pending.value
  if (!p) {
    if (
      (verify.value && !confirmed.value) ||
      !party.value ||
      !paper.value ||
      !rows.value.length ||
      missing.value.length
    )
      return
    if (!validGroup.value) {
      err.value = '有明细没有实际原发或未核对投入与产出分配，整组未办理。请先登记实际加工发出或核对原发。'
      return
    }
    p = {
      factory_id: 'huakang-c',
      request_id: warehouseRequestId(),
      expected_revision: currentWorkspace.value.revision,
      business_date: day.value,
      confirmed: true,
      processor_id: party.value,
      paper: paper.value,
      rows: rows.value.map(({ key, actual_consumed, alternate_point, splitArrival, onlySend, ...r }) => ({
        ...r,
        arrived_quantity: actualArrival({ ...r, splitArrival }),
        point_no: alternate_point ? r.point_no : paper.value,
        point_line: alternate_point ? r.point_line : r.source_line,
        allocations: filledAllocations(r.allocations),
      })),
    }
  }
  const ticket = scope.start('F3_PROCESS_GROUP', p, p.processor_id + '|' + p.paper)
  if (!ticket) return
  busy.value = true
  err.value = ''
  try {
    const resp = await http.post('/warehouse-operations/semi/processing-group', p)
    if (scope.valid(ticket)) {
      scope.finish(ticket)
      open.value = false
      const note = '已点收入库 ' + resp.data.data.rows.length + ' 行 · 送货单 ' + p.paper + '，可在加工原单查看凭证。'
      msg.value = props.hideEntry ? '' : note
      emit('saved', note)
    }
  } catch (e) {
    if (scope.valid(ticket)) {
      if (!uncertainSemiCommand(e)) scope.finish(ticket)
      err.value = uncertainSemiCommand(e) ? '原同趟请求结果未明，只按原内容重试。' : getApiErrorMessage(e)
      if (!uncertainSemiCommand(e) && (e as { response?: { status?: number } })?.response?.status === 409) {
        rereadRequired.value = true
        rereadNote.value = '本次未成功登记，请重新读取原单；不自动提交。'
        confirmed.value = false
      }
    }
  } finally {
    if (scope.validRead(ticket) || !scope.pending.value) busy.value = false
  }
}
const decisionPrompt = useTemplateRef<InstanceType<typeof SemiDecisionDialog>>('decisionPrompt')
</script>
<template>
  <div
    v-if="(!hideEntry && workspace.permissions.operate && parties.length) || pending || (msg && !open)"
    class="group-top"
  >
    <Button
      v-if="!hideEntry && workspace.permissions.operate && parties.length"
      variant="outline"
      :disabled="busy || !!pending"
      @click="begin()"
      >同厂送货单集中点收</Button
    ><Button v-if="pending" variant="outline" @click="restore">核对原同趟请求 / 重试</Button>
    <p v-if="msg && !open" role="status">{{ msg }}</p>
  </div>
  <WarehouseDetailDialog
    v-if="open"
    :title="title"
    :icon="Truck"
    wide
    @open-auto-focus="startAtEntry"
    close-label="关闭集中点收"
    @close="close"
  >
    <form id="f3-processing-group" @submit.prevent="save" class="group-form">
      <p v-if="msg" role="status">{{ msg }}</p>
      <fieldset :disabled="busy || !!pending">
        <div class="grid-pair">
          <label
            >加工方<select ref="partyField" :value="party" :disabled="!!focusedTask" required @change="setParty">
              <option value="">请选择</option>
              <option v-for="[id, name] in parties" :key="id" :value="id">{{ name }}</option>
            </select></label
          ><label
            >送货原纸单<input
              ref="paperField"
              v-model.trim="paper"
              required
              @change="rows.forEach(matchArrival)" /></label
          ><label>实际业务日<input type="date" v-model="day" required /></label>
        </div>
        <SemiGroupTaskPicker
          v-if="party && !focusedTask && !pending"
          :key="party"
          :tasks="chosen"
          :documents="currentWorkspace.documents"
          :selected="rows.map((r) => r.task_id)"
          :at-limit="rows.length >= 100 && rows.every((row) => !!row.task_id)"
          @select="chooseTask"
        />
        <article v-for="(r, i) in rows" :key="r.key">
          <header>
            <strong>第 {{ i + 1 }} 行</strong>
            <span v-for="a in r.allocations.length === 1 ? r.allocations : []" :key="a.send_id"
              >原发 {{ docs(a.send_id)?.data.source_no || docs(a.send_id)?.business_date
              }}{{ docs(a.send_id)?.data.source_line ? ' / ' + docs(a.send_id)?.data.source_line : '' }} ·
              {{ docs(a.send_id)?.data.item_code }} 待核 {{ docs(a.send_id)?.input_pending_quantity }}
              {{ docs(a.send_id)?.data.unit }}</span
            >
            <Button
              v-if="rows.length > 1 && (!focusedTask || i > 0)"
              type="button"
              size="sm"
              variant="ghost"
              @click="removeRow(r)"
              >移除</Button
            >
          </header>
          <div class="group-primary" :class="{ 'has-input-column': r.allocations.length === 1 }">
            <label class="group-task"
              >原加工任务<select
                :value="r.task_id"
                :aria-label="'第 ' + (i + 1) + ' 行原加工任务'"
                :disabled="!!focusedTask && i === 0"
                required
                @change="changeTask(r, $event)"
              >
                <option value="">选择原单</option>
                <option v-for="t in chosen" :key="t.id" :value="t.id" :disabled="!actualSends(t.id).length">
                  {{ t.data.source_no }} / {{ t.data.source_line }} · {{ t.data.item_code }} {{ t.data.item_name }} ·
                  {{ t.data.production_no }}{{ actualSends(t.id).length ? '' : ' · 尚无实际原发，不可点收' }}
                </option>
              </select></label
            >
            <label
              >本次实际点收 {{ docs(r.task_id)?.data.unit
              }}<input
                required
                inputmode="decimal"
                v-model.trim="r.point_quantity"
                :aria-label="'第 ' + (i + 1) + ' 行实际点收'"
            /></label>
            <template v-if="r.allocations.length === 1"
              ><label v-for="a in r.allocations" :key="a.send_id"
                >实耗 {{ docs(a.send_id)?.data.unit }}
                <input
                  v-model.trim="a.consumed_quantity"
                  inputmode="decimal"
                  :aria-label="'第 ' + (i + 1) + ' 行实耗'"
                  placeholder="无新增填 0"
                /> </label
            ></template>
            <label
              >入库仓位<SemiLocationPicker
                v-model="r.location_id"
                :locations="locs"
                :label="'第 ' + (i + 1) + ' 行入库仓位'"
            /></label>
            <label v-if="!r.arrival_id"
              >到厂与点收<select v-model="r.splitArrival" :aria-label="'第 ' + (i + 1) + ' 行到厂与点收'">
                <option :value="false">当场点清，数量一致</option>
                <option :value="true">分次点收，另填到厂量</option>
              </select></label
            >
            <label v-if="!r.arrival_id && r.splitArrival"
              >本趟实际到厂 {{ docs(r.task_id)?.data.unit
              }}<input
                required
                inputmode="decimal"
                v-model.trim="r.arrived_quantity"
                :aria-label="'第 ' + (i + 1) + ' 行实际到厂'"
            /></label>
            <label v-if="arrivals(r).length || r.arrival_id"
              >原到厂凭证<select
                :value="r.arrival_id"
                @change="selectArrival(r, ($event.target as HTMLSelectElement).value)"
              >
                <option value="">本次实到，尚未登记</option>
                <option v-for="a in arrivals(r)" :key="a.id" :value="a.id">
                  {{ a.data.source_no }} / {{ a.data.source_line }} · 待点
                  {{ remaining(a.data.quantity, a.received_quantity) }} {{ a.data.unit }}
                </option>
              </select></label
            >
            <p v-if="extraArrival(r)" class="point-warning">本趟到厂超过计划。按实点入库，超交部分不自动计入应付。</p>
            <p
              v-else-if="
                r.splitArrival &&
                !r.arrival_id &&
                Number(r.arrived_quantity) > Number(r.point_quantity) &&
                r.point_quantity
              "
              class="point-note"
            >
              本次入库 {{ r.point_quantity }} {{ docs(r.task_id)?.data.unit }}，余
              {{ remaining(r.arrived_quantity, r.point_quantity) }} {{ docs(r.task_id)?.data.unit }} 待点收。
            </p>
          </div>
          <p v-if="r.task_id && !actualSends(r.task_id).length" role="alert">
            此原任务尚无实际原发，不能点收；先回加工任务登记实际发出。
          </p>
          <SemiReceiptPacks
            :model-value="r.receipt_packs || []"
            :confirmed="!!r.confirmed_pack_difference"
            v-model:actual="r.point_quantity"
            :disabled="busy || !!pending"
            :unit="docs(r.task_id)?.data.unit"
            @update:model-value="r.receipt_packs = $event"
            @update:confirmed="r.confirmed_pack_difference = $event"
          />
          <SemiPointSources
            v-if="r.allocations.length > 1"
            :key="r.task_id"
            :allocations="r.allocations"
            :point="r.point_quantity"
            :lookup="docs"
            :unit="docs(r.task_id)?.data.unit || ''"
            :prefix="'第 ' + (i + 1) + ' 行'"
            :disabled="busy || !!pending"
            v-model:only-send="r.onlySend"
          >
            <details v-if="canSuggest(r)" class="group-suggest">
              <summary>同料无法区分，按原发余量测算</summary>
              <div class="grid-pair">
                <label>已核实原料总耗用<input inputmode="decimal" v-model.trim="r.actual_consumed" /></label>
                <Button
                  type="button"
                  variant="outline"
                  :disabled="!r.actual_consumed || !r.point_quantity"
                  @click="suggest(r)"
                  >测算分摊建议</Button
                >
              </div>
            </details>
          </SemiPointSources>
          <details class="group-more" :open="!!r.arrival_id || !!r.alternate_point">
            <summary>送货行 {{ r.source_line || '待填' }} · 行号与点收凭证</summary>
            <div class="grid-pair">
              <label
                >送货行号（自动带出）<input
                  required
                  v-model.trim="r.source_line"
                  :readonly="!!r.arrival_id"
                  @change="matchArrival(r)"
              /></label>
              <label class="check-label"
                ><input
                  type="checkbox"
                  :checked="r.alternate_point"
                  @change="setAlternate(r, $event)"
                />另有实际点收凭证或后续独立点收</label
              >
              <template v-if="r.alternate_point"
                ><label>实际点收凭证<input required v-model.trim="r.point_no" /></label
                ><label>点收原行号<input required v-model.trim="r.point_line" /></label
              ></template>
            </div>
          </details>
        </article>
        <Button type="button" variant="outline" :disabled="rows.length >= 100" @click="add">增加同趟明细</Button
        ><label v-if="verify" class="check-label"
          ><input
            type="checkbox"
            v-model="confirmed"
            aria-label="核对差异及原发分配"
            :disabled="rereadRequired || rereading"
          />已核对本次点收差异及原发分配</label
        >
      </fieldset>
    </form>
    <template #actions
      ><template v-if="discardAsked"
        ><span role="alert" class="group-footer-note">本次点收未保存，放弃不会入库或核销原发。</span
        ><Button variant="outline" @click="discardAsked = false">继续填写</Button
        ><Button variant="destructive" @click="finishClose">放弃本次填写</Button></template
      ><template v-else-if="partyChange"
        ><span role="alert" class="group-footer-note">更换加工方会清除该趟的送货单号和明细，确认更换？</span
        ><Button variant="outline" @click="partyChange = ''">保留原加工方</Button
        ><Button variant="destructive" @click="applyParty(partyChange === '__empty__' ? '' : partyChange)"
          >确认更换</Button
        ></template
      ><template v-else
        ><p v-if="err" role="alert" class="group-error">{{ err }}</p>
        <span v-if="!pending && missing.length" class="group-footer-note" role="status"
          >还需：{{ missing.slice(0, 2).join('；')
          }}{{ missing.length > 2 ? '，另有 ' + (missing.length - 2) + ' 项待补' : '' }}</span
        ><span v-if="rereadNote" role="status">{{ rereadNote }}</span
        ><Button v-if="rereadRequired && !pending" variant="outline" :disabled="rereading || busy" @click="reread"
          >重新读取原单</Button
        ><Button variant="outline" @click="close" :disabled="busy || rereading">{{
          focusedTask ? '返回加工原单' : '返回加工交接'
        }}</Button
        ><Button
          form="f3-processing-group"
          type="submit"
          :disabled="busy || (!pending && (rereadRequired || rereading || !validGroup || missing.length > 0))"
          >{{ pending ? '按原内容重试' : '确认实际点收入库' }}</Button
        ></template
      ></template
    ></WarehouseDetailDialog
  >
  <SemiDecisionDialog ref="decisionPrompt" />
</template>
<style scoped>
.group-top {
  padding: 0 12px 8px;
  display: flex;
  align-items: center;
  gap: 9px;
  flex-wrap: wrap;
}
.group-form fieldset {
  display: grid;
  gap: 10px;
  min-width: 0;
}
.grid-pair {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
  align-items: end;
}
.group-form label {
  display: grid;
  gap: 4px;
}
.group-form .check-label {
  display: flex;
  gap: 8px;
  align-items: center;
}
.group-form .check-label input {
  width: auto;
  flex: none;
}
.group-error {
  max-width: 100%;
  color: var(--destructive);
  white-space: normal;
  overflow-wrap: anywhere;
}
.group-form input:not([type='checkbox']),
.group-form select {
  border: 1px solid var(--border);
  border-radius: 6px;
  padding: 8px;
  min-width: 0;
  width: 100%;
  min-height: 36px;
}
.group-pack {
  grid-column: 1/-1;
}
.group-pack summary {
  cursor: pointer;
  color: var(--primary);
  padding: 5px 0;
}
.group-footer-note {
  flex: 1;
  min-width: 0;
  overflow-wrap: anywhere;
  font-size: 12px;
  color: var(--muted-foreground);
}
@media (max-width: 650px) {
  .group-footer-note {
    flex-basis: 100%;
  }
}
.group-form article {
  padding: 10px;
  border: 1px solid var(--border);
  border-radius: 8px;
}
.group-form header {
  display: flex;
  justify-content: space-between;
  margin-bottom: 8px;
}
@media (max-width: 650px) {
  .grid-pair {
    grid-template-columns: 1fr;
  }
}
.point-note,
.point-warning {
  font-size: 13px;
  grid-column: 1/-1;
  background: var(--muted);
  padding: 6px 10px;
  border-radius: 6px;
}
.point-warning {
  color: var(--destructive);
}
.group-form label {
  min-width: 0;
}
.group-form details > summary {
  cursor: pointer;
  color: var(--primary);
  font-weight: 500;
  margin: 6px 0;
}
.group-form input:read-only:not([type='checkbox']),
.group-form select:disabled {
  background: var(--muted);
  color: var(--muted-foreground);
}
@media (min-width: 850px) {
  .grid-pair {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
  .group-pack {
    grid-column: span 2;
  }
}
.group-primary {
  display: grid;
  gap: 6px 12px;
  align-items: end;
  grid-template-columns: minmax(0, 2fr) minmax(118px, 0.8fr) minmax(165px, 1.12fr) minmax(178px, 1.18fr);
}
@media (min-width: 931px) {
  .group-primary.has-input-column {
    grid-template-columns: minmax(0, 2fr) minmax(110px, 0.8fr) minmax(96px, 0.72fr) minmax(165px, 1.12fr) minmax(
        175px,
        1.2fr
      );
  }
}
.group-form article header {
  align-items: center;
  gap: 6px 14px;
  justify-content: flex-start;
  flex-wrap: wrap;
  margin-bottom: 3px;
}
.group-form article header > span {
  font-size: 12px;
  color: var(--muted-foreground);
  min-width: 0;
  overflow-wrap: anywhere;
}
.group-form article header button {
  margin-left: auto;
  min-height: 28px;
}
.group-form article .group-more > summary {
  margin-bottom: 0;
  width: fit-content;
  max-width: 100%;
  font-size: 12px;
}
.group-more[open] > div {
  margin-top: 6px;
}
.group-form article [role='alert'] {
  color: var(--destructive);
}
@media (max-width: 930px) {
  .group-primary {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .group-task {
    grid-column: 1/-1;
  }
}
@media (max-width: 480px) {
  .group-primary,
  .grid-pair {
    grid-template-columns: minmax(0, 1fr);
  }
  .group-form article header > span {
    order: 2;
    flex-basis: 100%;
  }
}
</style>
