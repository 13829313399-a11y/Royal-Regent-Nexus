<script setup lang="ts">
import { semiMatches } from './semiPresentation'
import SemiStatementBreakdown from './SemiStatementBreakdown.vue'
import { computed, ref, watch, onBeforeUnmount } from 'vue'
import { RouterLink, onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router'
import SemiStatementHistory from './SemiStatementHistory.vue'
import SemiCatalogField from './SemiCatalogField.vue'
import { ReceiptText } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import WarehouseDetailDialog from '@/features/warehouse-foundation/WarehouseDetailDialog.vue'
import {
  semiFeesApi as api,
  type FeeReport,
  type FeeLine,
  type FeeAction,
  type FeeCommand,
  type FeeStatement,
  type SupplierPreview,
} from '@/api/semiFees'
import { semiMasterApi, type SemiMasterRecord } from '@/api/semiMaster'
import { getApiErrorMessage } from '@/lib/http'
import { useAuthStore } from '@/stores/auth'
import { useSemiCommandScope, uncertainSemiCommand } from './semiCommandScope'
import { warehouseRequestId } from './requestIdentity'
import { shanghaiToday } from './semiInventorySetup'
import {
  billPreview,
  excessClaim,
  carryOnBill,
  cents,
  checkAmount,
  feeRowLocked,
  moneyText,
  statementIssue,
} from './semiFeeComparison'
import { estimatedMinimumDifference } from './semiFeePreview'
const props = defineProps<{
  initialProcessor?: string
  partyName?: string
  disputesOnly?: boolean
  sourceId?: string
  allowCompare?: boolean
  openOnEntry?: boolean
  mode?: 'quotes' | 'report'
  quoteSearch?: string
  taskId?: string
  month?: string
  archiveVersion?: string
  originMonth?: string
}>()
const emit = defineEmits<{ processor: [id: string, name: string]; 'full-month': [] }>()
const masters = ref<SemiMasterRecord[]>([])
const liveRecords = (kind: SemiMasterRecord['kind']) =>
  masters.value.filter((r) => r.status === 'ACTIVE' && r.kind === kind)
const products = computed(() => liveRecords('PRODUCT'))
const states = computed(() => liveRecords('PROCESS_STATE'))
const units = computed(() => liveRecords('UNIT'))
const auth = useAuthStore()
const scope = useSemiCommandScope<FeeCommand>('semi-fees-pending-huakang-c')
const can = (key: string) => auth.can?.('semi_operations:' + key, 'huakang-c', 'pmc-warehouse')
const compareOnly = computed(
  () =>
    !can('master') &&
    !can('correct') &&
    !!can('operate') &&
    props.allowCompare &&
    props.mode !== 'quotes' &&
    !props.archiveVersion,
)
const mayRead = computed(() => can('read') && (can('master') || can('correct') || compareOnly.value))
const mayCompare = computed(
  () => mayRead.value && (can('operate') || can('correct')) && !archiveReadOnly.value && props.mode !== 'quotes',
)
const archiveReadOnly = computed(
  () =>
    !!props.archiveVersion ||
    report.value?.archive_status === 'ARCHIVED' ||
    report.value?.archive_status === 'LEGACY_NO_SNAPSHOT',
)
const mayMaintain = computed(() => mayRead.value && can('master') && !archiveReadOnly.value)
const mayConfirm = computed(() => mayRead.value && can('correct') && !archiveReadOnly.value)
const expanded = ref(!!props.taskId || !!props.openOnEntry),
  report = ref<FeeReport>(),
  parties = ref<SemiMasterRecord[]>([])
const processor = ref(props.taskId ? '' : props.initialProcessor || ''),
  from = ref(''),
  to = ref(''),
  error = ref(''),
  status = ref(''),
  loading = ref(false),
  busy = ref(false)
const draft = ref<FeeCommand>(),
  initialDraft = ref(''),
  discardAsked = ref(false)
const supplierFileName = ref('')
const imported = ref<SupplierPreview>(),
  importBusy = ref(false),
  importError = ref('')
let importEpoch = 0
function resetImport() {
  supplierFileName.value = ''
  importEpoch++
  imported.value = undefined
  importBusy.value = false
  importError.value = ''
}
let beforeImport: { paper: string; total: string; amounts: Map<string, string | null> } | undefined
watch(
  draft,
  () => {
    beforeImport = undefined
    resetImport()
  },
  { flush: 'sync' },
)
const pendingAny = computed(() => scope.pending.value?.payload)
const scopeRestricted = computed(
  () => !!(props.month || props.archiveVersion || from.value || to.value || processor.value),
)
const monthEnd = computed(() => {
  const m = props.month
  return m ? m + '-' + String(new Date(Number(m.slice(0, 4)), Number(m.slice(5, 7)), 0).getDate()).padStart(2, '0') : ''
})
const customCutoff = computed(
  () => !!(props.allowCompare && props.month && !props.archiveVersion && (from.value || to.value)),
)
const canSelectDates = computed(
  () =>
    props.mode !== 'quotes' &&
    !props.archiveVersion &&
    (!props.month || compareOnly.value || (!!props.allowCompare && !archiveReadOnly.value)),
)
const repairSource = computed(
  () => props.sourceId && report.value?.rows.find((r) => r.id === props.sourceId && r.kind === 'REWORK'),
)
const originRoute = (id: string, repair = false) =>
  repair
    ? {
        path: '/modules/pmc-warehouse/semi-finished-warehouse/exceptions',
        query: { factory: 'huakang-c', view: 'rework', rework_lane: 'sends', record: id },
      }
    : {
        path: '/modules/pmc-warehouse/semi-finished-warehouse/receipts',
        query: { factory: 'huakang-c', view: 'processing', processing_lane: 'tasks', task_focus: id },
      }
const selectedTask = computed(() => report.value?.tasks.find((t) => t.id === props.taskId))
const standaloneRepair = computed(() => selectedTask.value?.kind === 'REWORK_SEND')
defineExpose({ standaloneRepair })
const contextKey = computed(() =>
  JSON.stringify([
    props.mode,
    props.taskId,
    props.month,
    props.archiveVersion,
    props.originMonth,
    props.disputesOnly,
    props.sourceId,
  ]),
)
const viewKey = computed(() => JSON.stringify([contextKey.value, processor.value, from.value, to.value]))
const pending = computed(() =>
  pendingAny.value && scope.pending.value?.context === viewKey.value && !archiveReadOnly.value
    ? pendingAny.value
    : undefined,
)
const rows = computed(() => (report.value?.rows ?? []).filter((r) => !props.taskId || r.task_id === props.taskId))
const byId = computed(() => new Map(rows.value.map((r) => [r.id, r])))
const isLocked = (row: FeeLine) => feeRowLocked(row, report.value?.locked_through)
const priceScopeLocked = (row: FeeLine) =>
  !!row.price_scope && row.price_scope.first.slice(0, 7) <= (report.value?.locked_through || '')
const billBlock = (s: FeeStatement) => statementIssue(s, byId.value, report.value?.locked_through)
const billRows = computed(() =>
  rows.value.filter((r) => !r.confirmed && !r.reversed && !['REVERSAL', 'DEDUCTION_REVERSAL'].includes(r.kind)),
)
const includesLocked = computed(() =>
  billRows.value.some(
    (row) => isLocked(row) && !carryOnBill(row, filters().date_from || '', report.value?.locked_through),
  ),
)
const bill = computed(() =>
  draft.value?.action === 'STATEMENT_CHECK' ? billPreview(draft.value, byId.value) : undefined,
)
type Quote = FeeReport['quotes'][number]
const quoteBook = ref<Pick<FeeReport, 'revision' | 'quotes' | 'locked_through'>>()
const currentView = computed(() => (props.mode === 'quotes' ? quoteBook.value : report.value))
const processorQuotes = computed(() =>
  (quoteBook.value?.quotes || []).filter((q) => !processor.value || q.processor_id === processor.value),
)
const filteredQuotes = computed(() =>
  processorQuotes.value.filter(
    (q) =>
      !props.quoteSearch ||
      semiMatches(
        [q.processor, q.item_code, q.process_state, q.purpose, q.unit, q.effective_date].join(' '),
        props.quoteSearch!,
      ),
  ),
)
const targetQuote = computed(() => processorQuotes.value.find((q) => q.id === draft.value?.target_id))
const chargeTasks = computed(() =>
  (report.value?.tasks || []).filter(
    (t) =>
      t.kind !== 'REWORK_SEND' &&
      !t.reversed &&
      t.processor_id === draft.value?.processor_id &&
      (!props.taskId || props.taskId === t.id),
  ),
)
const feeHistory = computed(() =>
  (report.value?.events ?? []).filter((e) => !['SEMI_FEE_QUOTE', 'SEMI_FEE_VOID_QUOTE'].includes(e.kind)),
)
const rowFilter = ref('')
const hasFilter = computed(() => !!(rowFilter.value || props.disputesOnly || props.sourceId))
const displayRows = computed(() =>
  rows.value.filter((r) => {
    if (props.sourceId && r.id !== props.sourceId) return false
    if (props.disputesOnly || rowFilter.value === 'disputed') return r.disputed && !r.reversed
    if (rowFilter.value === 'pending') return !r.reversed && !r.confirmed && r.amount === null && r.kind !== 'REVERSAL'
    if (rowFilter.value === 'ready')
      return (
        !r.reversed &&
        !r.confirmed &&
        !r.disputed &&
        r.amount !== null &&
        !['REVERSAL', 'DEDUCTION_REVERSAL'].includes(r.kind)
      )
    return true
  }),
)
function changeProcessor(id: string) {
  processor.value = id
  emit('processor', id, parties.value.find((r) => r.id === id)?.name || '')
}
function resetFilters() {
  from.value = to.value = rowFilter.value = ''
  if (!props.taskId) changeProcessor('')
  if (props.disputesOnly) emit('full-month')
}
function setQuoteUnit(item: SemiMasterRecord) {
  const u = units.value.find((r) => r.code === item.unit_code)
  if (draft.value?.action === 'QUOTE') draft.value.unit = u?.ledger_name || u?.name || ''
}
function preserveDraft() {
  if (!draft.value) return true
  close()
  return !draft.value
}
onBeforeRouteLeave(preserveDraft)
onBeforeRouteUpdate(preserveDraft)
function pricingBasis(row: FeeLine) {
  if (row.kind === 'REWORK' && !row.reversed && (row.rate === null || row.fee_total_basis || row.free)) return ''
  if (row.pricing_basis === '按实际点收（待检不等于合格）') return ''
  return row.pricing_basis?.replace('（待检不等于合格）', '').replace('；', '，') || ''
}
const pendingFinance = computed(
  () => rows.value.filter((r) => r.kind === 'OPENING_FEE' && r.amount === null && !r.reversed).length,
)
const floor = ref('')
const simulation = computed(() => {
  const result = report.value
  return props.taskId &&
    !scopeRestricted.value &&
    result &&
    rows.value.some((row) => row.kind === 'NORMAL' && !row.reversed) &&
    !result.pending_count
    ? estimatedMinimumDifference(floor.value, result.processing_amount ?? '')
    : undefined
})
watch(
  () => props.taskId,
  () => {
    floor.value = ''
  },
)
watch(scope.identity, () => {
  floor.value = ''
})
const actionNames: Record<FeeAction, string> = {
  DAMAGE_REPORT: '登记损坏',
  DAMAGE_REVIEW: '核实赔偿去向',
  VOID_QUOTE: '作废原报价',
  QUOTE: '新增生效报价',
  PRICE: '补核单价',
  CONFIRM: '确认应付',
  UNCONFIRM: '撤销确认',
  DEDUCTION: '登记赔偿扣款',
  VOID_DEDUCTION: '作废赔偿扣款',
  FREE_REWORK: '明确免费返修',
  CHECK: '核对供应商报账',
  DISPUTE: '争议暂挂',
  RESOLVE_DISPUTE: '解除暂挂',
  STATEMENT_CHECK: '保存整张账单核对',
  STATEMENT_CONFIRM: '一次确认本张应付',
  STATEMENT_REVOKE: '整张撤销原确认',
}
const eventLabels: Record<string, string> = {
  SEMI_FEE_DAMAGE_REPORT: '登记损坏',
  SEMI_FEE_DAMAGE_REVIEW: '核实赔偿去向',
  SEMI_FEE_VOID_QUOTE: '作废报价',
  SEMI_FEE_QUOTE: '生效报价',
  SEMI_FEE_PRICE: '补核单价',
  SEMI_FEE_CONFIRM: '确认应付',
  SEMI_FEE_UNCONFIRM: '撤销确认',
  SEMI_FEE_DEDUCTION: '登记赔偿扣款',
  SEMI_FEE_VOID_DEDUCTION: '作废赔偿扣款',
  SEMI_FEE_FREE_REWORK: '明确免费返修',
  SEMI_FEE_CHECK: '核对供应商报账',
  SEMI_FEE_DISPUTE: '争议暂挂',
  SEMI_FEE_RESOLVE_DISPUTE: '解除暂挂',
  SEMI_FEE_STATEMENT_CHECK: '整张账单核对',
  SEMI_FEE_STATEMENT_CONFIRM: '整张应付确认',
  SEMI_FEE_STATEMENT_REVOKE: '整张撤销',
}
const kindLabels: Record<string, string> = {
  OPENING_FEE: '期初未结原报',
  NORMAL: '实际点收加工费',
  REWORK: '返修费用',
  REVERSAL: '原点收/返修冲销',
  DEDUCTION: '赔偿扣款',
  DEDUCTION_REVERSAL: '赔偿作废反向',
}
const filters = () => {
  const m = props.month
  const dates =
    (compareOnly.value || customCutoff.value) && m
      ? { date_from: from.value || m + '-01', date_to: to.value || monthEnd.value }
      : { date_from: from.value, date_to: to.value }
  return {
    processor_id: processor.value,
    ...dates,
    ...(props.taskId
      ? { task_id: props.taskId }
      : m && !compareOnly.value && !customCutoff.value
        ? { month: m, archive_version: props.archiveVersion || '' }
        : {}),
  }
}
let epoch = 0
async function load() {
  const ticket = ++epoch,
    identity = scope.readTicket()
  if (!mayRead.value || !expanded.value) {
    quoteBook.value = undefined
    report.value = undefined
    return
  }
  loading.value = true
  error.value = ''
  quoteBook.value = undefined
  report.value = undefined
  try {
    const [data, master] = await Promise.all([
      props.mode === 'quotes'
        ? api.quotes(processor.value).then((book) => ({ book }))
        : api.view(filters(), compareOnly.value).then((report) => ({ report })),
      semiMasterApi.catalog(),
    ])
    if (ticket !== epoch || !scope.validRead(identity)) return
    masters.value = master.records
    parties.value = liveRecords('PARTNER').filter((r) => r.partner_type === 'EXTERNAL_PROCESSOR')
    if (!props.taskId && !processor.value && props.partyName) {
      const matching = parties.value.filter((r) => r.name === props.partyName)
      if (matching.length === 1) {
        changeProcessor(matching[0]!.id)
        return
      }
      error.value = '当前往来方没有唯一的在用加工厂档案，请先选择加工方或清空筛选。'
      return
    }
    if ('report' in data) report.value = data.report
    else quoteBook.value = data.book
  } catch (e) {
    if (ticket === epoch && scope.validRead(identity)) error.value = getApiErrorMessage(e)
  } finally {
    if (ticket === epoch) loading.value = false
  }
}
watch(
  contextKey,
  () => {
    // Invalidate the previous report/draft immediately, but wait for all new
    // route-derived props before sending the next request.
    epoch++
    draft.value = undefined
    quoteBook.value = undefined
    report.value = undefined
    processor.value = props.taskId ? '' : props.initialProcessor || ''
    rowFilter.value = ''
    from.value = ''
    to.value = ''
    if (props.taskId || props.openOnEntry) expanded.value = true
  },
  { flush: 'sync' },
)
watch(
  () => props.openOnEntry,
  (open) => {
    if (open && !expanded.value) {
      expanded.value = true
      void load()
    }
  },
)
watch(
  () => props.initialProcessor,
  (id) => {
    if (!props.taskId) processor.value = id || ''
  },
)
watch(
  () => props.partyName,
  (name, old) => {
    if (old && !name && !processor.value && !report.value && !loading.value) void load()
  },
)
watch(
  viewKey,
  () => {
    draft.value = undefined
    floor.value = ''
    status.value = ''
    error.value = ''
    if (expanded.value) void load()
  },
  { flush: 'post' },
)
watch(
  scope.identity,
  () => {
    epoch++
    draft.value = undefined
    busy.value = false
    quoteBook.value = undefined
    report.value = undefined
    parties.value = []
    masters.value = []
    rowFilter.value = ''
    error.value = ''
    status.value = ''
    loading.value = false
    processor.value = ''
    from.value = ''
    to.value = ''
    if (mayRead.value && expanded.value) void load()
  },
  { flush: 'sync' },
)
onBeforeUnmount(() => epoch++)
if (expanded.value && mayRead.value) void load()
function toggle() {
  expanded.value = !expanded.value
  if (expanded.value) void load()
  else {
    epoch++
    quoteBook.value = undefined
    report.value = undefined
    error.value = ''
    status.value = ''
  }
}
function start(action: FeeAction, row?: FeeLine) {
  if (!currentView.value || pendingAny.value || busy.value || draft.value || (row && isLocked(row))) return
  if (
    ['CONFIRM', 'UNCONFIRM', 'VOID_DEDUCTION', 'RESOLVE_DISPUTE', 'STATEMENT_CONFIRM', 'STATEMENT_REVOKE'].includes(
      action,
    )
      ? !mayConfirm.value
      : ['CHECK', 'DISPUTE', 'STATEMENT_CHECK'].includes(action)
        ? !mayCompare.value
        : !mayMaintain.value
  )
    return
  draft.value = {
    factory_id: 'huakang-c',
    request_id: warehouseRequestId(),
    expected_revision: currentView.value.revision,
    action,
    business_date: shanghaiToday(),
    target_id: row?.id,
    task_id: props.taskId || row?.task_id,
    processor_id: row?.processor_id || selectedTask.value?.processor_id || processor.value || '',
    item_code: '',
    process_state: '',
    unit: '',
    purpose: '',
    source_no: '',
    amount: action === 'FREE_REWORK' ? '0' : '',
    free: action === 'FREE_REWORK',
    reason: '',
    ...(action === 'DEDUCTION' ? { deduction_disposition: 'UNKNOWN' as const } : {}),
  }
  discardAsked.value = false
  initialDraft.value = draftSignature(draft.value)
}
function startVoid(q: Quote) {
  if (q.voided || q.locked || q.referenced || draft.value) return
  start('VOID_QUOTE')
  if (!draft.value) return
  const original = { ...(draft.value as FeeCommand), processor_id: q.processor_id, target_id: q.id }
  draft.value = original
  initialDraft.value = draftSignature(original)
}
function resume() {
  if (pending.value && !busy.value) {
    discardAsked.value = false
    draft.value = { ...pending.value }
    initialDraft.value = draftSignature(draft.value)
  }
}
// A cleared blank must compare equal to the original missing quote. An explicit zero is a real entry.
function draftSignature(command: FeeCommand) {
  return JSON.stringify(command, (key, value) => (key === 'supplier_amount' && value === '' ? null : value))
}
function close() {
  if (busy.value) return
  if (!pending.value && draft.value && draftSignature(draft.value) !== initialDraft.value) {
    discardAsked.value = true
    return
  }
  draft.value = undefined
  discardAsked.value = false
}
function finishClose() {
  discardAsked.value = false
  draft.value = undefined
}

async function submit() {
  const command = pending.value || draft.value
  if (
    !command ||
    busy.value ||
    (!pending.value && feeIssue.value) ||
    (!pending.value && statementAction.value && !statementTarget.value) ||
    importBusy.value ||
    (!pending.value && imported.value && !imported.value.can_save) ||
    archiveReadOnly.value ||
    (props.taskId && command.task_id !== props.taskId)
  )
    return
  if (!pending.value && command.action === 'DEDUCTION' && !chargeTasks.value.some((t) => t.id === command.task_id)) {
    error.value = '请核对加工方和委外原单'
    return
  }
  if (
    !pending.value &&
    command.action === 'VOID_QUOTE' &&
    (!targetQuote.value ||
      targetQuote.value.processor_id !== command.processor_id ||
      targetQuote.value.referenced ||
      targetQuote.value.locked ||
      targetQuote.value.voided)
  ) {
    error.value = '请刷新后重新核对原报价'
    return
  }
  const submittingView = viewKey.value
  if (
    ['CONFIRM', 'UNCONFIRM', 'VOID_DEDUCTION', 'RESOLVE_DISPUTE', 'STATEMENT_CONFIRM', 'STATEMENT_REVOKE'].includes(
      command.action,
    )
      ? !mayConfirm.value
      : ['CHECK', 'DISPUTE', 'STATEMENT_CHECK'].includes(command.action)
        ? !mayCompare.value
        : !mayMaintain.value
  )
    return
  const ticket = scope.start(command.action, { ...command }, submittingView)
  if (!ticket) return
  busy.value = true
  error.value = ''
  status.value = ''
  try {
    await api.submit(command)
    if (scope.valid(ticket)) {
      scope.finish(ticket)
      if (submittingView === viewKey.value) {
        draft.value = undefined
        status.value =
          command.action === 'VOID_QUOTE'
            ? '原报价已作废，可按实际生效日重新登记。'
            : command.action === 'QUOTE'
              ? '报价已登记。'
              : '费用凭证已登记，实物数量未改变。'
        await load()
      }
    }
  } catch (e) {
    if (scope.valid(ticket)) {
      if (!uncertainSemiCommand(e)) scope.finish(ticket)
      if (submittingView === viewKey.value)
        error.value = uncertainSemiCommand(e)
          ? '还没确认费用是否入账。请先核对费用明细，或用原内容重试。'
          : getApiErrorMessage(e)
    }
  } finally {
    if (scope.validRead(ticket) || !scope.pending.value) busy.value = false
  }
}
async function download() {
  if (!report.value || loading.value) return
  const ticket = scope.readTicket(),
    version = report.value.revision,
    query = filters()
  try {
    const file = await api.download(query, version, compareOnly.value)
    if (
      !scope.validRead(ticket) ||
      report.value?.revision !== version ||
      JSON.stringify(query) !== JSON.stringify(filters())
    )
      return
    const url = URL.createObjectURL(file),
      a = document.createElement('a')
    a.href = url
    a.download = '半成品加工费用.xlsx'
    a.click()
    setTimeout(() => URL.revokeObjectURL(url), 5000)
  } catch (e) {
    if (scope.validRead(ticket)) error.value = getApiErrorMessage(e)
  }
}
function label(row: FeeLine) {
  if (row.kind === 'REVERSAL') return row.amount === null ? '已冲销反向（原未核价，不计费）' : '已冲销反向'
  if (row.kind === 'DEDUCTION_REVERSAL') return '已作废反向'
  if (row.reversed) return row.amount === null ? '原单已冲销（不计待核）' : '原单已冲销 / 作废'
  if (row.held_excess) return (row.confirmed ? '原额已确认' : '原额待确认') + ' · 另挂 ' + row.held_excess + ' 元'
  return row.disputed
    ? '争议暂挂'
    : row.kind === 'OPENING_FEE' && row.amount === null
      ? '待财务核实'
      : row.amount === null
        ? '待核价'
        : row.confirmed
          ? '已确认应付'
          : '待确认'
}
const qualityLabels: Record<string, string> = {
  PENDING_INSPECTION: '待检',
  QUALIFIED: '点收时合格',
  HOLD: '点收时暂停',
  REJECTED: '点收时不合格',
}
function amountText(row: FeeLine) {
  return row.amount ?? '—'
}
function pricingType(row: FeeLine) {
  if (row.kind === 'OPENING_FEE') return row.amount === null ? '期初待财务核实' : '期初原报总额'
  if (row.kind === 'DEDUCTION') return '独立赔偿扣款'
  if (row.kind === 'DEDUCTION_REVERSAL') return '赔偿作废反向'
  if (row.kind === 'REVERSAL' && row.free) return '原免费费用冲销反向'
  if (row.kind === 'REVERSAL')
    return (row.fee_total_basis ? '返修总额' : row.rate === null ? '原未核价' : '原单位计价') + '冲销反向'
  if (row.kind === 'REWORK' && row.free) return '明确免费返修'
  if (row.kind === 'REWORK')
    return row.fee_total_basis ? '本次返修总额' : row.amount === null ? '返修费用待核' : '历史返修单价'
  return row.rate === null ? '待核单价' : '原单位计价'
}
function rateText(row: FeeLine) {
  return row.rate ?? '—'
}
function showBasis(line: FeeLine) {
  return (
    line.price_basis &&
    !['返修费用待核，须明确免费依据', '返修费用待核，不重复计原加工费'].includes(line.price_basis) &&
    line.price_basis !== line.pricing_basis &&
    line.price_basis !== pricingBasis(line)
  )
}
const billHint = computed(() => {
  if (!processor.value || !to.value || !(from.value || props.month))
    return '选加工厂和截止日后，可按纸单填报或导入厂方原表。'
  if (from.value && from.value > to.value) return '起始日期不能晚于截止日。'
  if (to.value > shanghaiToday()) return '账单核对的实际截止日不能晚于今天。'
  if (includesLocked.value) return '含已锁账的未确认凭证，请由主管核对原账期。'
  if (!billRows.value.length) return '本厂在所选期间没有待确认的有效明细。'
  return ''
})
const canOpenBill = computed(
  () => !!(props.allowCompare && !hasFilter.value && !props.taskId && !billHint.value && report.value),
)
function startBill() {
  if (!canOpenBill.value || !mayCompare.value) return
  start('STATEMENT_CHECK')
  if (!draft.value) return
  const q = filters()
  draft.value.date_from = q.date_from || props.month + '-01'
  draft.value.date_to = q.date_to || monthEnd.value
  draft.value.statement_lines = billRows.value.map((r) => ({
    id: r.id,
    supplier_amount: r.supplier_amount ?? null,
    disputed: !!r.disputed,
    reason: r.dispute_reason || '',
  }))
  draft.value.supplier_total = ''
  initialDraft.value = draftSignature(draft.value)
}
function startStatement(action: 'STATEMENT_CONFIRM' | 'STATEMENT_REVOKE', s: FeeStatement) {
  if (billBlock(s)) return
  start(action)
  if (draft.value) {
    draft.value.processor_id = s.processor_id
    draft.value.target_id = action === 'STATEMENT_CONFIRM' ? s.id : s.confirmation_id
    initialDraft.value = draftSignature(draft.value)
  }
}
const statementTarget = computed(() =>
  draft.value?.action === 'STATEMENT_CONFIRM'
    ? report.value?.statements?.find((s) => s.id === draft.value?.target_id)
    : draft.value?.action === 'STATEMENT_REVOKE'
      ? report.value?.statements?.find((s) => s.confirmation_id === draft.value?.target_id)
      : undefined,
)
function statementProcessor(s: FeeStatement) {
  const p = parties.value.find((p) => p.id === s.processor_id)
  return p
    ? p.code + ' · ' + p.name
    : report.value?.rows.find((r) => r.processor_id === s.processor_id)?.processor || '原加工方待核'
}
const statementAction = computed(
  () => draft.value?.action === 'STATEMENT_CONFIRM' || draft.value?.action === 'STATEMENT_REVOKE',
)
const statementConfirmAmount = computed(() =>
  moneyText(
    (statementTarget.value?.lines || [])
      .filter((l) => ['MATCHED', 'EXCESS_DISPUTED', 'EXCESS_RESOLVED'].includes(l.status))
      .reduce((n, l) => n + (cents(l.amount) ?? 0n), 0n),
  ),
)
function pendingCaption(id?: string) {
  return id && byId.value.get(id)?.kind === 'OPENING_FEE' ? '待财务核实' : '待核价'
}
type BillItem = NonNullable<FeeCommand['statement_lines']>[number]
function setAgreed(item: BillItem, event: Event) {
  const row = byId.value.get(item.id)
  if (
    (event.target as HTMLInputElement).checked &&
    row?.amount &&
    item.disputed &&
    excessClaim(row, item.supplier_amount)
  )
    item.agreed_amount = row.amount
  else delete item.agreed_amount
}
function resetAgreed(item: BillItem) {
  delete item.agreed_amount
}
function comparison(id: string, value: string | null, disputed: boolean, agreed?: string) {
  const row = byId.value.get(id)
  if (!row) return '请重新核对原单'
  if (checkAmount(value, row)) return '金额无效'
  if (disputed) return agreed ? '只挂多报 ' + excessClaim(row, value) + ' 元' : '整行暂挂'
  const expected = cents(row.amount),
    amount = cents(value)
  if (expected === undefined) return pendingCaption(id)
  if (amount === undefined) return '未报账'
  return amount === expected ? '相符' : '差 ' + moneyText(amount - expected) + ' 元'
}
async function downloadSupplier(statementId?: string) {
  const ticket = scope.readTicket(),
    key = viewKey.value
  try {
    const file = statementId ? await api.supplierOriginal(statementId) : await api.supplierTemplate()
    if (!scope.validRead(ticket) || key !== viewKey.value) return
    const url = URL.createObjectURL(file),
      a = document.createElement('a')
    a.href = url
    a.download = statementId ? '厂方原始账单.xlsx' : '厂方账单空白模板.xlsx'
    a.click()
    setTimeout(() => URL.revokeObjectURL(url), 5000)
  } catch (e) {
    if (scope.validRead(ticket) && key === viewKey.value) error.value = getApiErrorMessage(e)
  }
}
function clearImport() {
  if (!draft.value || pending.value) return
  resetImport()
  delete draft.value.supplier_import
  if (beforeImport) {
    draft.value.source_no = beforeImport.paper
    draft.value.supplier_total = beforeImport.total
    for (const line of draft.value.statement_lines || []) {
      resetAgreed(line)
      line.supplier_amount = beforeImport.amounts.get(line.id) ?? null
    }
    beforeImport = undefined
  }
}
async function chooseSupplier(event: Event) {
  const input = event.target as HTMLInputElement,
    file = input.files?.[0]
  input.value = ''
  if (!file || !draft.value || pending.value) return
  const target = draft.value
  clearImport()
  supplierFileName.value = file.name
  if (file.size > 256 * 1024) {
    importError.value = '厂方文件不能超过256 KiB'
    return
  }
  const ticket = ++importEpoch,
    identity = scope.readTicket(),
    key = viewKey.value
  const valid = () =>
    ticket === importEpoch && scope.validRead(identity) && key === viewKey.value && target === draft.value
  importBusy.value = true
  try {
    const preview = await api.supplierPreview(file, {
      processor_id: target.processor_id || '',
      date_from: target.date_from || '',
      date_to: target.date_to || '',
      revision: target.expected_revision,
    })
    if (!valid()) return
    const bytes = new Uint8Array(await file.arrayBuffer())
    if (!valid()) return
    let binary = ''
    for (const byte of bytes) binary += String.fromCharCode(byte)
    beforeImport = {
      paper: target.source_no || '',
      total: target.supplier_total || '',
      amounts: new Map((target.statement_lines || []).map((line) => [line.id, line.supplier_amount])),
    }
    imported.value = preview
    target.supplier_import = { filename: preview.filename, token: preview.token, content_base64: btoa(binary) }
    target.source_no = preview.source_no
    target.supplier_total = preview.supplier_total
    const matched = new Map(preview.rows.filter((r) => r.id).map((r) => [r.id, r.supplier_amount ?? null]))
    for (const l of target.statement_lines || []) {
      resetAgreed(l)
      l.supplier_amount = matched.get(l.id) ?? null
    }
  } catch (e) {
    if (valid()) importError.value = getApiErrorMessage(e)
  } finally {
    if (valid()) importBusy.value = false
  }
}
const previewCaption: Record<string, string> = {
  MATCHED: '相符',
  DIFFERENCE: '金额差异',
  UNPRICED: '待核价',
  DISPUTED: '争议暂挂',
  MISSING: '厂方未报',
  DUPLICATE: '原表重复',
  AMBIGUOUS: '同号多行不明确',
  WRONG_FACTORY: '错厂区',
  WRONG_PROCESSOR: '错加工方',
  OUT_OF_PERIOD: '跨期',
  INACTIVE: '原行确认或冲销',
  UNKNOWN: '未匹配',
  INVALID: '资料无效',
}
const importIssue = computed(() => {
  const sheet = imported.value
  if (!sheet || sheet.can_save) return ''
  const declared = cents(sheet.supplier_total),
    added = cents(sheet.detail_total)
  if (!sheet.total_ok && declared !== undefined && added !== undefined && declared !== added) {
    return (
      '厂方总计比原表明细' +
      (declared > added ? '多 ' : '少 ') +
      moneyText(declared > added ? declared - added : added - declared) +
      ' 元。'
    )
  }
  const lines = sheet.rows.filter((r) => !r.id && r.row).map((r) => r.row)
  if (lines.length) return '原表第 ' + lines.slice(0, 4).join('、') + (lines.length > 4 ? ' 等' : '') + ' 行未匹配。'
  return '请核对原表金额与凭证。'
})
const activeDraft = computed(() => pending.value || draft.value)
const targetFee = computed(() => report.value?.rows.find((r) => r.id === activeDraft.value?.target_id))
const repairPricing = computed(
  () => targetFee.value?.kind === 'REWORK' && ['FREE_REWORK', 'PRICE'].includes(activeDraft.value?.action || ''),
)
const feeIssue = computed(() => {
  const d = draft.value
  if (!d || pending.value) return ''
  if (d.business_date && d.business_date.slice(0, 7) <= (currentView.value?.locked_through || ''))
    return '该日期已锁账，请按实际办理日期核对。'
  if (d.action !== 'QUOTE' && d.business_date > shanghaiToday()) return '实际费用办理日不能晚于今天。'
  if (targetFee.value && isLocked(targetFee.value)) return '已锁账的原凭证只读。'
  if (targetFee.value && d.action === 'PRICE' && priceScopeLocked(targetFee.value))
    return '同明细有已锁账的待核点收，请先核对原账期。'
  const latest = d.action === 'PRICE' ? targetFee.value?.price_scope?.latest : targetFee.value?.latest_fee_date
  if (latest && d.business_date && d.business_date < latest) return '办理日不能早于原点收或最近核对日 ' + latest
  if (targetFee.value && d.business_date < targetFee.value.business_date)
    return '业务日不能早于原凭证 ' + targetFee.value.business_date
  if (!d.business_date) return '请填写实际业务日期。'
  if (d.action === 'STATEMENT_CHECK') {
    if (importError.value) return '原表读取失败，请重新选表或清除导入后手填。'
    if (importIssue.value) return importIssue.value
    if (d.date_to && d.date_to > d.business_date) return '本次核对日期不能早于账单截止日。'
    if (bill.value?.issue) return bill.value.issue
  }
  if (statementTarget.value && billBlock(statementTarget.value)) return billBlock(statementTarget.value)
  if (d.action === 'STATEMENT_REVOKE' && (!d.unsettled_unpaid || !d.source_no?.trim()))
    return '请核实未付款、未结账，并填写财务核实依据。'
  if (d.action === 'CHECK' && targetFee.value) {
    if (!d.amount?.trim()) return '请填写供应商原报金额。'
    const error = checkAmount(d.amount, targetFee.value)
    if (error) return error
  }
  if (d.action === 'DEDUCTION' && d.deduction_disposition !== 'AGREED_UNCOLLECTED')
    return d.deduction_disposition === 'CASH_RECEIVED'
      ? '已收赔款不能再次冲减应付。'
      : '仅在已约定抵扣且尚未收款时登记。'
  if (d.action === 'QUOTE' || (d.action === 'PRICE' && !repairPricing.value)) {
    if (d.action === 'QUOTE' && (!d.processor_id || !d.item_code || !d.process_state || !d.unit || !d.purpose?.trim()))
      return '请选加工方、产品、状态、单位并填明工序。'
    if (
      !d.free &&
      (!/^(?:\d+(?:\.\d{0,6})?|\.\d{1,6})$/.test(d.amount || '') || Number(d.amount) <= 0 || Number(d.amount) > 1e9)
    )
      return '请填有效单价，免费须明确选择。'
    if (!d.reason.trim()) return '请填写计价依据。'
  }
  if (repairPricing.value) {
    if (
      d.action === 'PRICE' &&
      (!/^(?:\d+(?:\.\d{0,2})?|\.\d{1,2})$/.test(d.amount || '') ||
        Number(d.amount) <= 0 ||
        Number(d.amount) > 1000000000)
    )
      return '请填本次收费总额，精确到分。未谈妥可返回，继续待核。'
    if (!d.reason.trim()) return '请填写本次返修费的核对依据。'
  }
  if (!d.reason?.trim()) return '请填写本次核对依据或原因。'
  return ''
})
</script>
<template>
  <section v-if="mayRead" class="semi-fees">
    <header v-if="!openOnEntry">
      <div>
        <strong>{{
          mode === 'quotes' ? '加工厂报价表' : allowCompare && !taskId ? '加工厂账单' : '加工费用与应付核对'
        }}</strong>
        <p>
          {{
            mode === 'quotes'
              ? '按加工厂、产品工序和原单位查看生效报价，有权岗位维护。'
              : allowCompare && !taskId
                ? '选择加工厂及截止日，上传厂方 Excel 或手填核对。确认不是付款。'
                : '按原单和实际点收核对费用，超交不追加应付，确认不是付款。'
          }}
        </p>
      </div>
      <Button :variant="allowCompare && !expanded ? 'default' : 'outline'" :aria-expanded="expanded" @click="toggle">{{
        expanded
          ? '收起'
          : allowCompare && !taskId
            ? '核对加工厂账单'
            : '查看' + (mode === 'quotes' ? '报价' : '加工费用')
      }}</Button>
    </header>
    <template v-if="expanded">
      <div v-if="taskId" class="fee-task-label">
        <p v-if="selectedTask">
          {{ selectedTask.kind === 'REWORK_SEND' ? '原送修' : '委外原单' }}
          <strong
            >{{ selectedTask.source_no || '未另填凭证'
            }}{{ selectedTask.source_line ? ' / ' + selectedTask.source_line : '' }}</strong
          >
          · {{ selectedTask.processor }} · {{ selectedTask.item_code }}
        </p>
        <p v-else role="status">{{ loading ? '正在读取原单…' : '原单身份待核，请勿用其他原单代替。' }}</p>
        <RouterLink
          v-if="sourceId && repairSource"
          :to="{
            path: '/modules/pmc-warehouse/semi-finished-warehouse/exceptions',
            query: { factory: 'huakang-c', view: 'rework', rework_lane: 'history', record: sourceId },
          }"
          >返回本次返修回仓 ↗</RouterLink
        >
        <RouterLink v-else-if="selectedTask" :to="originRoute(taskId, selectedTask.kind === 'REWORK_SEND')"
          >{{ selectedTask.kind === 'REWORK_SEND' ? '返回原送修' : '返回加工原单' }} ↗</RouterLink
        >
        <Button v-if="sourceId" variant="outline" :disabled="loading || busy" class="fee-origin-refresh" @click="load"
          >刷新</Button
        >
      </div>
      <p v-if="disputesOnly" role="status">
        跨月待处理争议 <Button variant="link" @click="emit('full-month')">返回整月账单</Button>
      </p>
      <div v-if="!sourceId" class="fee-filters">
        <slot name="period" />
        <label v-if="!taskId"
          >加工方<select :value="processor" @change="changeProcessor(($event.target as HTMLSelectElement).value)">
            <option value="">全部加工方</option>
            <option v-for="p in parties" :key="p.id" :value="p.id">{{ p.code }} · {{ p.name }}</option>
          </select></label
        >
        <template v-if="canSelectDates && !sourceId"
          ><label
            >起始日期<input
              v-model="from"
              type="date"
              :min="month ? month + '-01' : undefined"
              :max="monthEnd || undefined" /></label
          ><label
            >截止日期<input
              v-model="to"
              type="date"
              :min="month ? month + '-01' : undefined"
              :max="monthEnd || undefined" /></label
        ></template>
        <label v-if="mode !== 'quotes' && !disputesOnly && !sourceId"
          >凭证状态<select v-model="rowFilter">
            <option value="">全部状态</option>
            <option value="pending">待核价或财务核实</option>
            <option value="ready">待确认</option>
            <option value="disputed">争议暂挂</option>
          </select></label
        >
        <Button
          v-if="!sourceId"
          variant="ghost"
          :disabled="!(processor || partyName || from || to || rowFilter || disputesOnly)"
          @click="resetFilters"
          >清空筛选</Button
        >
        <div class="fee-actions">
          <Button variant="outline" :disabled="loading || busy" @click="load">刷新</Button
          ><Button
            v-if="mode !== 'quotes' && !sourceId"
            variant="outline"
            :disabled="!report || loading || report.archive_status === 'LEGACY_NO_SNAPSHOT'"
            @click="download"
            >{{ hasFilter ? '导出所选期间全部费用' : '导出费用明细' }}</Button
          ><Button
            v-if="mayMaintain && mode === 'quotes'"
            :disabled="!quoteBook || !!pendingAny || !!draft"
            @click="start('QUOTE')"
            >新增生效报价</Button
          >
        </div>
      </div>
      <p v-if="pendingAny && !pending" role="status">
        另一原单、账月或筛选有未确认费用请求。请回原办理范围核对，不能在此重发。旧记录若没有原办理范围，只能核查原凭证，不自动重发。
      </p>
      <p v-if="pending" role="status">
        原费用请求结果未明：{{ actionNames[pending.action] }} · {{ pending.business_date }}。不会自动提交。<Button
          size="sm"
          variant="outline"
          :disabled="busy"
          @click="resume"
          >查看原提交 / 重试</Button
        >
      </p>
      <p v-if="status" role="status">{{ status }}</p>
      <p v-if="error" role="alert" class="fee-error">{{ error }}</p>
      <p v-if="loading" role="status">读取费用记录…</p>
      <div v-if="quoteBook" class="fee-table" tabindex="0" role="region" aria-label="加工报价">
        <table class="fee-lines">
          <thead>
            <tr>
              <th>加工方 / 生效日</th>
              <th>产品 / 工序</th>
              <th>单位</th>
              <th class="fee-number">单价（元）</th>
              <th>状态 / 依据</th>
              <th v-if="mayMaintain">操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="q in filteredQuotes" :key="q.id">
              <td data-label="加工方 / 生效日">
                {{ q.processor }}<small>{{ q.effective_date }}</small>
              </td>
              <td data-label="产品 / 工序">
                {{ q.item_code }} · {{ q.process_state }}<small>{{ q.purpose }}</small>
              </td>
              <td data-label="原单位">{{ q.unit }}</td>
              <td class="fee-number" data-label="单价（元）">{{ q.amount }}<small v-if="q.free">明确免费</small></td>
              <td data-label="状态 / 依据">
                {{ q.voided ? '已作废' : q.locked ? '已锁账' : q.referenced ? '已引用' : '未引用'
                }}<small>{{ q.reason }}</small
                ><small v-if="q.voided">{{ q.void_day }} · {{ q.void_actor }} · {{ q.void_reason }}</small>
              </td>
              <td v-if="mayMaintain" data-label="操作">
                <Button
                  v-if="!q.voided && !q.referenced && !q.locked"
                  variant="destructive"
                  size="sm"
                  :disabled="!!pendingAny || !!draft"
                  @click="startVoid(q)"
                  >作废报价</Button
                ><span v-else-if="!q.voided">保留原价</span>
              </td>
            </tr>
          </tbody>
        </table>
        <p v-if="!filteredQuotes.length" class="fee-empty">暂无匹配报价。</p>
      </div>
      <template v-if="report">
        <p v-if="!sourceId && (customCutoff || compareOnly)" class="fee-hint" role="status">
          按实际业务日期核对。确认应付由有权主管办理。
        </p>
        <p v-if="report.archive_status === 'ARCHIVED'" role="status">
          {{ report.archive_current ? '当前有效' : '历史' }}费用签时原件 · {{ report.month }}，金额不可修改。
        </p>
        <p v-else-if="report.archive_status === 'LEGACY_NO_SNAPSHOT'" role="alert">
          旧锁无加工费用签时原件，不能重算冒充。数量原件照常查阅。
        </p>
        <div
          v-if="!hasFilter && mode !== 'quotes' && report.archive_status !== 'LEGACY_NO_SNAPSHOT'"
          class="fee-summary"
        >
          <span
            >加工费净额 <b>{{ report.processing_amount ?? report.known_signed_amount }} 元</b></span
          ><span
            >赔偿扣款净额 <b>{{ report.deduction_amount ?? '—' }} 元</b></span
          ><span
            >合计净额 <b>{{ report.known_signed_amount }} 元</b></span
          ><span
            >待核价 <b>{{ Math.max(0, report.pending_count - pendingFinance) }} 笔</b></span
          ><span v-if="pendingFinance"
            >待财务核实 <b>{{ pendingFinance }} 笔</b></span
          ><span
            >已确认应付 <b>{{ report.confirmed_payable }} 元</b></span
          ><span
            >争议暂挂 <b>{{ report.disputed_amount || '0' }} 元</b
            ><small v-if="Number(report.excess_disputed_amount)"
              >其中多报 {{ report.excess_disputed_amount }} 元，不计应付</small
            ></span
          ><span
            >未确认（不含暂挂）
            <b>{{ report.undisputed_unconfirmed ?? report.remaining_unconfirmed ?? '—' }} 元</b></span
          >
        </div>
        <p
          v-if="repairSource && !repairSource.reversed && repairSource.amount === null && !isLocked(repairSource)"
          class="fee-hint"
          role="status"
        >
          {{ mayMaintain ? '费用谈妥后再选收费或免费。' : '有核价权限的岗位可登记收费或免费。' }}实物已回仓。
        </p>
        <p v-if="!archiveReadOnly && displayRows.some(isLocked)" class="fee-hint" role="status">
          截至 {{ report.locked_through }} 的原凭证已锁账。<template
            v-if="billRows.some((r) => r.carry_credit && isLocked(r))"
            >已谈妥且未收款的历史赔偿可随本期账单抵扣，原签认金额不变。</template
          >
        </p>
        <p v-if="hasFilter && !sourceId" class="fee-summary" role="status">
          {{ disputesOnly ? '未处理争议' : '筛选结果' }} {{ displayRows.length }} 笔
          <span>清空筛选后可查看完整合计和整张账单。</span>
        </p>
        <section
          v-if="!hasFilter && mode !== 'quotes' && !taskId && (mayCompare || report.statements?.length)"
          class="fee-bill"
          aria-label="加工方统一账单"
        >
          <header v-if="mayCompare">
            <strong>整张账单核对</strong>
            <span v-if="!canOpenBill" class="fee-hint">{{ billHint }}</span>
            <Button :disabled="!canOpenBill || !!draft || !!pendingAny" @click="startBill">建立本厂截止日账单</Button>
          </header>
          <SemiStatementHistory
            v-if="report.statements?.length"
            :entries="report.statements"
            :read-only="archiveReadOnly"
            :can-confirm="mayConfirm"
            :blocked="billBlock"
            :caption="pendingCaption"
            :processor-name="statementProcessor"
            :busy="!!draft || !!pendingAny"
            @confirm="startStatement('STATEMENT_CONFIRM', $event)"
            @revoke="startStatement('STATEMENT_REVOKE', $event)"
            @original="downloadSupplier"
          />
        </section>
        <p v-if="taskId && scopeRestricted" role="status">部分筛选结果不能用于整单最低费测算。清除日期筛选后再比较。</p>
        <details
          v-if="
            props.taskId && !hasFilter && !scopeRestricted && mode !== 'quotes' && report.archive_status !== 'ARCHIVED'
          "
        >
          <summary>最低费待审测算（不记账）</summary>
          <p>仅与未筛期间的整单已知加工费净额比较，不含赔偿。未定业务规则，不会产生应付或写入下载表。</p>
          <label>拟测最低费（元）<input v-model.trim="floor" inputmode="decimal" aria-label="拟测最低费" /></label>
          <p v-if="simulation !== undefined" role="status">待审测算差额 {{ simulation }} 元，不记账。</p>
          <p v-else>请输入有效金额，且原单须已有点收、没有待核价。</p>
        </details>
        <div
          class="fee-table"
          data-fee-scroll
          tabindex="0"
          role="region"
          :aria-label="mode === 'quotes' ? '加工报价' : '加工费用明细'"
        >
          <table class="fee-lines">
            <thead>
              <tr>
                <th>原单 / 业务日</th>
                <th>加工方 / 凭证</th>
                <th>费用项目</th>
                <th class="fee-number">数量</th>
                <th class="fee-number">单价</th>
                <th class="fee-number">金额（元）</th>
                <th>状态 / 依据</th>
                <th class="fee-ops">操作</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="line in displayRows" :key="line.id">
                <td data-label="原单／业务日">
                  <RouterLink :to="originRoute(line.task_id, line.anchor_kind === 'REWORK_SEND')">{{
                    line.task_no || '未记录原号'
                  }}</RouterLink
                  ><small>{{ line.business_date }} · {{ line.item_code }}</small>
                </td>
                <td data-label="加工方／凭证">
                  {{ line.processor
                  }}<small
                    >{{ line.source_no || '未另填凭证' }}{{ line.source_line ? ' / ' + line.source_line : '' }}</small
                  >
                </td>
                <td data-label="费用项目">
                  {{ kindLabels[line.kind] || line.kind
                  }}<small v-if="line.applied_credit"
                    >前期约定，已抵扣{{ line.application_date ? ' · 截止 ' + line.application_date : '' }}</small
                  ><small v-else-if="line.carry_credit">前期约定未抵扣，随本厂本次核对</small>
                </td>
                <td class="fee-number" data-label="数量">
                  {{ line.quantity }} {{ line.unit
                  }}<small v-if="line.billable_quantity !== undefined && line.billable_quantity !== line.quantity"
                    >计费 {{ line.billable_quantity }} {{ line.unit }}</small
                  >
                </td>
                <td class="fee-number" data-label="单价">
                  {{
                    line.kind === 'OPENING_FEE' ||
                    line.fee_total_basis ||
                    (line.kind === 'REWORK' && line.free) ||
                    ['DEDUCTION', 'DEDUCTION_REVERSAL'].includes(line.kind)
                      ? pricingType(line)
                      : rateText(line)
                  }}<small v-if="line.kind === 'REVERSAL' && !line.fee_total_basis">{{ pricingType(line) }}</small
                  ><small v-if="line.free && !['OPENING_FEE', 'REWORK', 'REVERSAL'].includes(line.kind)"
                    >明确免费</small
                  >
                </td>
                <td class="fee-number" data-label="金额（元）">
                  {{ amountText(line)
                  }}<small v-if="line.inventory_value != null && line.inventory_value !== line.amount"
                    >原实收按委外单价折算 {{ line.inventory_value }} 元</small
                  ><small v-if="line.supplier_amount != null"
                    >对方报 {{ line.supplier_amount }} / 差 {{ line.supplier_difference ?? '待核价' }}</small
                  >
                </td>
                <td data-label="状态／依据">
                  {{ label(line) }}<small v-if="pricingBasis(line)">{{ pricingBasis(line) }}</small
                  ><small v-if="line.quality_status && line.kind !== 'REWORK'">{{
                    qualityLabels[line.quality_status] || line.quality_status
                  }}</small
                  ><small v-if="line.dispute_reason && line.disputed">争议 · {{ line.dispute_reason }}</small
                  ><small v-if="showBasis(line)">{{ line.price_basis }}</small>
                </td>
                <td class="fee-row-actions" data-label="操作">
                  <span v-if="isLocked(line) && !archiveReadOnly" class="fee-hint">{{
                    line.carry_credit || line.applied_credit ? '原凭证已锁' : '已锁账'
                  }}</span
                  ><template
                    v-else-if="!line.reversed && line.kind !== 'REVERSAL' && line.kind !== 'DEDUCTION_REVERSAL'"
                  >
                    <Button
                      v-if="
                        mayMaintain && !line.confirmed && line.rate === null && ['NORMAL', 'REWORK'].includes(line.kind)
                      "
                      size="sm"
                      variant="outline"
                      :disabled="!!pendingAny || !!draft || priceScopeLocked(line)"
                      @click="start('PRICE', line)"
                      >{{ line.kind === 'REWORK' ? '收费' : '补核单价' }}</Button
                    >
                    <small v-if="mayMaintain && priceScopeLocked(line)"
                      >同一委外明细有待核点收已锁，请先核对原账期。</small
                    >
                    <Button
                      v-if="mayMaintain && !line.confirmed && line.kind === 'REWORK' && line.amount === null"
                      size="sm"
                      variant="outline"
                      :disabled="!!pendingAny || !!draft"
                      @click="start('FREE_REWORK', line)"
                      >免费</Button
                    >
                    <Button
                      v-if="mayCompare && !line.confirmed"
                      size="sm"
                      variant="outline"
                      :disabled="!!pendingAny || !!draft"
                      @click="start('CHECK', line)"
                      >核报账</Button
                    >
                    <Button
                      v-if="mayCompare && !line.confirmed && !line.disputed"
                      size="sm"
                      variant="outline"
                      :disabled="!!pendingAny || !!draft"
                      @click="start('DISPUTE', line)"
                      >暂挂争议</Button
                    >
                    <Button
                      v-if="mayConfirm && line.disputed"
                      size="sm"
                      variant="destructive"
                      :disabled="!!pendingAny || !!draft"
                      @click="start('RESOLVE_DISPUTE', line)"
                      >解除暂挂</Button
                    >

                    <Button
                      v-if="mayConfirm && line.kind === 'DEDUCTION' && !line.confirmed"
                      size="sm"
                      variant="destructive"
                      :disabled="!!pendingAny || !!draft"
                      @click="start('VOID_DEDUCTION', line)"
                      >作废</Button
                    >
                  </template>
                </td>
              </tr>
            </tbody>
          </table>
          <p v-if="!displayRows.length" class="fee-empty">
            {{ sourceId ? '本单尚无对应费用凭证，请查原返修记录。' : '暂无匹配费用凭证。' }}
          </p>
        </div>
        <details v-if="mode !== 'quotes' && !hasFilter && feeHistory.length">
          <summary>费用操作记录</summary>
          <p v-for="e in feeHistory" :key="e.id">
            {{ e.business_date }} · {{ e.actor_name }} · {{ eventLabels[e.kind] || '历史费用操作' }} ·
            {{ e.evidence.reason }}
          </p>
        </details>
      </template>
    </template>
    <WarehouseDetailDialog
      v-if="draft"
      :wide="draft.action === 'STATEMENT_CHECK'"
      :title="draft.action === 'PRICE' && repairPricing ? '登记返修收费' : actionNames[draft.action]"
      :icon="ReceiptText"
      close-label="关闭费用处理"
      @close="close"
    >
      <form id="semi-fee-command" class="fee-form" @submit.prevent="submit">
        <p v-if="draft.action === 'VOID_QUOTE' && targetQuote" class="fee-target">
          作废 {{ targetQuote.processor }} · {{ targetQuote.item_code }} · {{ targetQuote.process_state }} ·
          {{ targetQuote.purpose }} · {{ targetQuote.amount }} 元／{{ targetQuote.unit }}（{{
            targetQuote.effective_date
          }}
          起）。保留原报价和本次原因。
        </p>
        <p v-else-if="draft.action === 'QUOTE'">
          按加工厂、产品、加工状态、原单位和工序匹配委外单。已开单的取价保持不变。
        </p>
        <p v-else-if="repairPricing && targetFee" class="fee-target">
          承修方 {{ targetFee.processor }} · 回仓 {{ targetFee.source_no || targetFee.business_date }} ·
          {{ targetFee.item_name }} {{ targetFee.quantity }} {{ targetFee.unit }}。{{
            draft.action === 'PRICE' ? '按本次总额登记，不乘回仓数量。' : '本次明确免费，金额 0 元。'
          }}原加工费不变。
        </p>
        <p v-else-if="targetFee" class="fee-target">
          {{ targetFee.processor }} · {{ targetFee.task_no }} · {{ targetFee.source_no || '无单号'
          }}{{ targetFee.source_line ? ' / ' + targetFee.source_line : '' }} · {{ targetFee.item_name }}<br />{{
            kindLabels[targetFee.kind]
          }}
          {{ targetFee.amount == null ? pendingCaption(targetFee.id) : targetFee.amount + ' 元'
          }}<span v-if="targetFee.disputed"> · 原争议 {{ targetFee.dispute_reason }}</span>
          <span v-if="targetFee.held_excess"
            >仅解除多报 {{ targetFee.held_excess }} 元的暂挂，不追加应付，原确认金额不变。</span
          >
        </p>
        <p v-else-if="!statementAction && draft.action !== 'STATEMENT_CHECK'">费用单独登记，不改变实物数量。</p>
        <p v-if="draft.action === 'PRICE' && targetFee?.kind === 'NORMAL'" class="fee-target">
          按委外明细 {{ targetFee.task_no }} 统一核价。<template v-if="targetFee.price_scope"
            >覆盖该明细共 {{ targetFee.price_scope.count }} 笔待核点收，含筛选范围外的原单。</template
          >后续普通点收沿用同一单价，返修费单独核对。
        </p>
        <fieldset :disabled="!!pending || busy">
          <label
            >{{
              draft.action === 'QUOTE'
                ? '报价生效日'
                : draft.action === 'STATEMENT_REVOKE' || draft.action === 'UNCONFIRM'
                  ? '本次撤销业务日'
                  : draft.action === 'STATEMENT_CONFIRM' || draft.action === 'CONFIRM'
                    ? '本次确认业务日'
                    : '本次费用处理业务日'
            }}<input v-model="draft.business_date" type="date" required
          /></label>
          <label v-if="draft.action === 'QUOTE' || (draft.action === 'DEDUCTION' && !taskId)"
            >加工方<select
              v-model="draft.processor_id"
              :disabled="!!processor"
              required
              @change="draft.task_id = undefined"
            >
              <option value="">选择加工方</option>
              <option v-for="p in parties" :key="p.id" :value="p.id">{{ p.code }} · {{ p.name }}</option>
            </select></label
          >
          <template v-if="draft.action === 'QUOTE'"
            ><label
              >产出产品<SemiCatalogField
                v-model="draft.item_code"
                label="产出编码"
                by-code
                :records="products"
                required
                @picked="setQuoteUnit" /></label
            ><label
              >加工状态<SemiCatalogField
                v-model="draft.process_state"
                label="产出加工状态"
                :records="states"
                ledger
                required /></label
            ><label
              >原单位<SemiCatalogField
                v-model="draft.unit"
                label="产出原单位"
                :records="units"
                ledger
                required /></label
            ><label
              >工序说明<input
                v-model.trim="draft.purpose"
                placeholder="与委外单工序一致"
                required
                maxlength="255" /></label
          ></template>
          <template v-if="draft.action === 'DEDUCTION'"
            ><p v-if="taskId" class="fee-target">
              原单 {{ selectedTask?.source_no }} · {{ selectedTask?.processor }} · {{ selectedTask?.item_code }}
            </p>
            <label v-else
              >委外原单<select v-model="draft.task_id" required :disabled="!draft.processor_id">
                <option value="">
                  {{ draft.processor_id && !chargeTasks.length ? '该厂暂无有效原单' : '选择原单' }}
                </option>
                <option v-for="t in chargeTasks" :key="t.id" :value="t.id">
                  {{ t.source_no }} / {{ t.source_line || '未登记原行' }} · {{ t.processor }} · {{ t.item_code }}
                </option>
              </select></label
            ><label>独立赔偿凭证号<input v-model="draft.source_no" required /></label
            ><label
              >赔偿处理事实<select v-model="draft.deduction_disposition" required>
                <option value="UNKNOWN">尚待核实，不得抵扣</option>
                <option value="AGREED_UNCOLLECTED">已明确约定抵扣且尚未收到赔款</option>
                <option value="CASH_RECEIVED">已收赔款，不得再抵</option>
              </select></label
            >
            <p>凭可靠依据登记，原已确认应付不回改；下一适用加工方账单核对。</p></template
          >
          <template v-if="['QUOTE', 'PRICE', 'DEDUCTION'].includes(draft.action)">
            <label
              >{{
                draft.action === 'DEDUCTION'
                  ? '扣款金额（元）'
                  : repairPricing
                    ? '本次返修总额（元）'
                    : '每产出原单位人民币单价'
              }}<input v-model.trim="draft.amount" inputmode="decimal" :readonly="!!draft.free" maxlength="32" required
            /></label>
            <label v-if="!repairPricing && draft.action !== 'DEDUCTION'" class="fee-check"
              ><input
                v-model="draft.free"
                type="checkbox"
                @change="draft.free ? (draft.amount = '0') : (draft.amount = '')"
              />明确免费（零价）</label
            >
          </template>
          <template v-if="draft.action === 'CHECK'"
            ><label>供应商报账金额<input v-model.trim="draft.amount" inputmode="decimal" required /></label
            ><label>报账凭证<input v-model.trim="draft.source_no" required /></label
          ></template>
          <template v-if="draft.action === 'STATEMENT_CHECK'"
            ><p class="fee-full">
              加工方：{{ parties.find((p) => p.id === draft?.processor_id)?.name || '原加工厂' }}。{{
                draft.date_from
              }}
              至 {{ draft.date_to }} · 待核 {{ draft.statement_lines?.length }} 笔。未报金额留空，明确免费填 0。
            </p>
            <details class="fee-full supplier-import" aria-label="厂方Excel只读比对">
              <summary>
                从厂方 Excel 带入报账明细 <span v-if="supplierFileName">{{ supplierFileName }}</span
                ><span v-else>（选填）</span>
              </summary>
              <section>
                <p>
                  厂区填「华康 C」，加工方编码填「{{
                    parties.find((p) => p.id === draft?.processor_id)?.code || '请核对往来单位'
                  }}」。按原单、凭证、行号和业务日匹配。
                </p>
                <details>
                  <summary>查看 Excel 格式</summary>
                  <p>
                    用单张工作表的 .xlsx 文件，最多 1,000 笔、256
                    KiB。前两行填账单号和厂方总计，第三行保留表头。凭证号和行号保留前导零，金额填实际数字。
                  </p>
                  <p>
                    抵扣用原抵扣凭证号、实际业务日期和负数金额，无行号时留空。已谈妥未收款的历史赔偿随本厂账单核对。
                  </p>
                </details>
                <Button type="button" variant="outline" @click="downloadSupplier()">下载空白厂方账单模板</Button>
                <p>清除导入可恢复导入前的手填单号、总额和各行报数。</p>
                <p v-if="pending && draft.supplier_import">
                  上次提交的文件 {{ draft.supplier_import.filename }}，按原文件重试，不重新读取或改报数。
                </p>
                <label
                  >选择厂方 Excel<span class="semi-cn-file-picker"
                    ><span>选择 Excel 文件</span
                    ><input
                      aria-label="选择厂方 Excel"
                      type="file"
                      accept=".xlsx"
                      :disabled="importBusy"
                      @change="chooseSupplier" /></span
                  ><span class="semi-cn-file-name" aria-live="polite">{{
                    supplierFileName ? '已选：' + supplierFileName : '尚未选择文件'
                  }}</span></label
                ><Button
                  v-if="imported || importBusy || importError"
                  type="button"
                  variant="outline"
                  @click="clearImport"
                  >清除导入 / 恢复手填</Button
                >
                <p v-if="importBusy" role="status">读取厂方原表，未入账…</p>
                <p v-if="importError" role="alert">{{ importError }}。手填报数已保留。</p>
                <template v-if="imported"
                  ><p role="status">
                    原账单 {{ imported.source_no }} · 厂方总计 {{ imported.supplier_total }} 元 · 明细合计
                    {{ imported.detail_total }} 元
                    <span v-if="imported.total_ok"> · 合计一致</span>
                    <span v-if="imported.unresolved_count">
                      · 未匹配 {{ imported.unresolved_count }} 行，共 {{ imported.unresolved_total }} 元已知金额</span
                    >
                    <span v-if="imported.missing.length"> · 厂方未报 {{ imported.missing.length }} 行</span>
                  </p>
                  <p v-if="!imported.can_save" role="alert">{{ importIssue }} 核实后重新选表，或清除导入恢复手填。</p>
                  <div class="supplier-table" tabindex="0" role="region" aria-label="原表逐行只读比对">
                    <table>
                      <thead>
                        <tr>
                          <th>原表行 / 厂区加工方</th>
                          <th>委外单 / 凭证 / 原行</th>
                          <th>业务日</th>
                          <th>厂方原报</th>
                          <th>系统应核</th>
                          <th>核对情况</th>
                        </tr>
                      </thead>
                      <tbody>
                        <tr v-for="r in imported.rows" :key="r.row">
                          <td>
                            {{ r.row }} · {{ r.factory === 'huakang-c' ? '华康 C' : r.factory }} /
                            {{ r.processor_code }}
                          </td>
                          <td>{{ r.task_no }} / {{ r.source_no }} / {{ r.source_line || '原行未记录' }}</td>
                          <td>{{ r.business_date }}</td>
                          <td>{{ r.supplier_amount ?? '无有效报数' }}</td>
                          <td>{{ r.id ? (r.system_amount ?? pendingCaption(r.id)) : '—' }}</td>
                          <td>
                            {{ r.status === 'UNPRICED' ? pendingCaption(r.id) : previewCaption[r.status]
                            }}<template
                              v-if="
                                r.reason &&
                                r.reason !== previewCaption[r.status] &&
                                !(
                                  r.status === 'UNPRICED' &&
                                  pendingCaption(r.id) === '待财务核实' &&
                                  r.reason === '待核价'
                                )
                              "
                            >
                              · {{ r.reason }}</template
                            >
                          </td>
                        </tr>
                        <tr v-for="r in imported.missing" :key="r.id">
                          <td>厂方未报</td>
                          <td>{{ r.task_no }} / {{ r.source_no }} / {{ r.source_line || '原行未记录' }}</td>
                          <td>{{ r.business_date }}</td>
                          <td>未报</td>
                          <td>{{ r.system_amount ?? pendingCaption(r.id) }}</td>
                          <td>请核对漏报</td>
                        </tr>
                      </tbody>
                    </table>
                  </div></template
                >
              </section>
            </details>
            <label
              >完整供应商账单号<input
                v-model.trim="draft.source_no"
                maxlength="128"
                :readonly="!!draft.supplier_import || importBusy"
                required /></label
            ><label
              >本张供应商报账总额<input
                v-model.trim="draft.supplier_total"
                maxlength="32"
                :readonly="!!draft.supplier_import || importBusy"
                inputmode="decimal"
                required
            /></label>
            <p class="fee-full" role="status">
              厂方明细合计 {{ bill?.total === undefined ? '待核对' : bill.total + ' 元' }} ·
              {{ bill?.held ? '本次认可' : '本次相符' }} {{ bill?.matchedCount }} 笔，共
              {{ bill?.matched }} 元。<template v-if="bill?.held">另挂多报差额 {{ bill.held }} 元，不计应付。</template
              ><template v-else>未报、待核及暂挂行不计入相符金额。</template>
            </p>
            <div v-for="(l, i) in draft.statement_lines" :key="l.id" class="fee-full fee-bill-line">
              <div>
                <strong>{{ i + 1 }} · {{ byId.get(l.id)?.task_no }}</strong
                ><small
                  >{{ byId.get(l.id)?.source_no || '无单号'
                  }}{{ byId.get(l.id)?.source_line ? ' / ' + byId.get(l.id)?.source_line : '' }}</small
                >
              </div>
              <div>
                <span>应核 {{ byId.get(l.id)?.amount ?? pendingCaption(l.id) }}</span
                ><small>{{
                  byId.get(l.id)?.carry_credit ? '历史赔偿抵扣' : kindLabels[byId.get(l.id)?.kind || '']
                }}</small>
              </div>
              <label
                >供应商原报账<input
                  v-model.trim="l.supplier_amount"
                  @input="resetAgreed(l)"
                  :aria-label="'第' + (i + 1) + '行供应商原报账'"
                  :readonly="!!draft.supplier_import || importBusy"
                  inputmode="decimal"
                  maxlength="32"
                  placeholder="未报账请留空"
              /></label>
              <span role="status">{{ comparison(l.id, l.supplier_amount, l.disputed, l.agreed_amount) }}</span>
              <label class="fee-check"
                ><input
                  v-model="l.disputed"
                  @change="resetAgreed(l)"
                  :disabled="byId.get(l.id)?.disputed"
                  type="checkbox"
                />争议暂挂</label
              >
              <label v-if="l.disputed && excessClaim(byId.get(l.id), l.supplier_amount)" class="fee-check fee-full">
                <input type="checkbox" :checked="l.agreed_amount != null" @change="setAgreed(l, $event)" />
                双方已认可原单 {{ byId.get(l.id)?.amount }} 元，只暂挂多报的
                {{ excessClaim(byId.get(l.id), l.supplier_amount) }} 元
              </label>
              <label v-if="l.disputed" class="fee-full"
                >{{ l.agreed_amount ? '双方认可依据及差额原因' : '争议依据'
                }}<input v-model.trim="l.reason" maxlength="1000" :readonly="byId.get(l.id)?.disputed" required /><small
                  v-if="byId.get(l.id)?.disputed"
                  >原争议由主管沿原凭证解除。</small
                ></label
              >
            </div></template
          >
          <template v-if="statementAction">
            <template v-if="statementTarget">
              <div class="fee-full fee-target">
                <strong
                  >原厂方账单 {{ statementTarget.source_no
                  }}<template v-if="statementTarget.statement_version">
                    · 第 {{ statementTarget.statement_version }} 版</template
                  ></strong
                >
                <p>
                  {{ statementProcessor(statementTarget) }} · {{ statementTarget.date_from }} 至
                  {{ statementTarget.date_to }}
                </p>
                <p>
                  厂方原报 {{ statementTarget.supplier_total }} 元　<strong
                    >{{
                      draft.action === 'STATEMENT_REVOKE'
                        ? '撤销原确认 ' + statementTarget.confirmed_amount
                        : '本次确认应付 ' + statementConfirmAmount
                    }}
                    元</strong
                  >
                </p>
                <p v-if="draft.action === 'STATEMENT_REVOKE'">
                  撤销后恢复待核，原账单与历史保留。已付款或已结账请联系财务。
                </p>
                <p v-else-if="statementTarget.lines.some((l) => l.status === 'EXCESS_DISPUTED')">
                  仅确认双方认可的金额，多报差额继续暂挂。
                </p>
                <p v-else-if="statementTarget.lines.some((l) => !['MATCHED', 'EXCESS_RESOLVED'].includes(l.status))">
                  仅确认相符明细，其余留在原单跟进。
                </p>
              </div>
              <SemiStatementBreakdown
                :bill="statementTarget"
                :action="draft.action === 'STATEMENT_CONFIRM' ? 'confirm' : 'revoke'"
                :caption="pendingCaption"
              />
            </template>
            <p v-else class="fee-full fee-error" role="alert">未能核对原账单身份，请返回核对。</p>
          </template>
          <label v-if="draft.action === 'STATEMENT_REVOKE'"
            >财务核实依据（经办人、日期或凭证）<input v-model.trim="draft.source_no" required maxlength="128"
          /></label>
          <label v-if="draft.action === 'UNCONFIRM' || draft.action === 'STATEMENT_REVOKE'" class="fee-check"
            ><input
              v-model="draft.unsettled_unpaid"
              type="checkbox"
              required
            />已向财务核实未结账、未付款，确认撤销整张应付</label
          >
          <label class="fee-full"
            >{{ repairPricing ? '返修费核对依据（必填）' : '依据 / 原因'
            }}<textarea v-model.trim="draft.reason" maxlength="1000" required />
          </label>
        </fieldset>
        <p v-if="error" role="alert" class="fee-error">{{ error }}</p>
      </form>
      <template #actions
        ><template v-if="discardAsked"
          ><span role="alert" class="fee-footer-note">费用处理未保存，放弃本次填写不会改账或付款。</span
          ><Button variant="outline" @click="discardAsked = false">继续填写</Button
          ><Button variant="destructive" @click="finishClose">放弃本次填写</Button></template
        ><template v-else
          ><div class="fee-footer-note" role="status" v-if="feeIssue || (draft.action === 'STATEMENT_CHECK' && bill)">
            <strong v-if="draft.action === 'STATEMENT_CHECK' && bill"
              >{{ bill.held ? '本次认可' : '本次相符' }} {{ bill.matchedCount }} 笔 · {{ bill.matched }} 元</strong
            >
            <span v-if="feeIssue">{{ feeIssue }}</span>
          </div>
          <Button variant="outline" :disabled="busy" @click="close">取消 / 返回核对</Button
          ><Button
            :variant="
              ['VOID_QUOTE', 'VOID_DEDUCTION', 'UNCONFIRM', 'STATEMENT_REVOKE', 'RESOLVE_DISPUTE'].includes(
                draft.action,
              )
                ? 'destructive'
                : 'default'
            "
            form="semi-fee-command"
            type="submit"
            :disabled="
              busy ||
              importBusy ||
              !!feeIssue ||
              (!pending && draft.action === 'DEDUCTION' && !chargeTasks.some((t) => t.id === draft?.task_id)) ||
              (!pending && !!imported && !imported.can_save) ||
              !activeDraft ||
              (!pending && statementAction && !statementTarget)
            "
            >{{
              pending
                ? '用原内容重试'
                : draft.action === 'PRICE' && repairPricing
                  ? '登记返修收费'
                  : actionNames[draft.action]
            }}</Button
          ></template
        ></template
      >
    </WarehouseDetailDialog>
  </section>
</template>
<style scoped>
.semi-fees {
  margin: 0;
  font-size: 13px;
  min-width: 0;
}
.semi-fees header,
.fee-filters,
.fee-summary {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  justify-content: space-between;
}
.semi-fees header p,
.fee-table small {
  font-size: 12px;
  color: var(--muted-foreground);
  display: block;
  overflow-wrap: anywhere;
}
.fee-filters {
  align-items: end;
  justify-content: flex-start;
  margin: 12px 0;
}
.fee-filters label,
.fee-form label {
  display: grid;
  gap: 4px;
  min-width: 0;
}
.fee-filters input,
.fee-filters select,
.fee-form input,
.fee-form select,
.fee-form textarea {
  border: 1px solid var(--border);
  border-radius: 5px;
  padding: 7px;
  min-width: 0;
  min-height: 36px;
  max-width: 100%;
  background: var(--card);
}
.fee-actions {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  margin-left: auto;
}
.fee-summary {
  background: var(--muted);
  border-radius: 6px;
  padding: 9px;
  margin: 8px 0;
  justify-content: flex-start;
}
.fee-summary > span:has(small) {
  display: inline-grid;
  grid-template-columns: auto auto;
  gap: 3px 8px;
  align-items: baseline;
}
.fee-summary > span:has(small) b {
  text-align: right;
}
.fee-summary small {
  grid-column: 1 / -1;
  text-align: right;
  line-height: 1.45;
  color: var(--muted-foreground);
}
.fee-summary b {
  color: var(--primary);
  font-variant-numeric: tabular-nums;
}
.fee-task-label {
  overflow-wrap: anywhere;
}
.fee-table {
  overflow: auto;
  max-width: 100%;
  scroll-margin-block: 6rem 2rem;
}
.fee-table:focus-visible {
  outline: 2px solid var(--primary);
  outline-offset: 2px;
}
.fee-table td a:focus-visible {
  outline: 2px solid var(--primary);
  outline-offset: 2px;
}
.fee-table table {
  border-collapse: collapse;
  width: 100%;
  min-width: 700px;
}
.fee-table th,
.fee-table td {
  padding: 8px;
  border-bottom: 1px solid var(--border);
  vertical-align: top;
  text-align: left;
}
.fee-table th {
  background: var(--muted);
  white-space: nowrap;
}
.fee-table a {
  color: var(--primary);
  text-decoration: underline;
  overflow-wrap: anywhere;
}
.fee-table .fee-number {
  text-align: right;
  white-space: nowrap;
}
.fee-row-actions {
  white-space: nowrap;
}
.fee-row-actions button + button {
  margin-left: 4px;
}
.fee-hint {
  color: var(--muted-foreground);
  font-size: 12px;
}
.fee-filters :slotted(label) {
  display: grid;
  gap: 4px;
}
.fee-task-label {
  display: flex;
  gap: 12px;
  flex-wrap: wrap;
  align-items: center;
  padding-block: 12px;
}
.fee-origin-refresh {
  margin-left: auto;
}
.fee-hint {
  margin-bottom: 10px;
}
.fee-task-label a {
  color: var(--primary);
  text-decoration: underline;
}
.fee-form fieldset {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
  border: 0;
  margin: 12px 0;
}
.fee-form textarea {
  min-height: 70px;
}
.fee-form .fee-check {
  display: flex;
  align-items: center;
}
.fee-error {
  color: var(--destructive);
  overflow-wrap: anywhere;
}
.fee-empty {
  padding: 12px;
  color: var(--muted-foreground);
}
.semi-fees details {
  padding: 8px;
  color: var(--muted-foreground);
}
@media (max-width: 760px) {
  .semi-fees {
    margin: 0;
  }
  .fee-filters label {
    flex: 1 1 130px;
  }
  .fee-actions {
    margin-left: 0;
  }
  .fee-form fieldset {
    grid-template-columns: 1fr;
  }
}
@media (max-width: 760px) {
  .fee-table .fee-lines {
    display: block;
    width: 100%;
    min-width: 0;
  }
  .fee-lines thead {
    position: absolute;
    width: 1px;
    height: 1px;
    clip-path: inset(50%);
    overflow: hidden;
  }
  .fee-lines tbody {
    display: grid;
    gap: 10px;
  }
  .fee-lines tr {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 8px;
    gap: 0 8px;
  }
  .fee-lines td {
    display: block;
    min-width: 0;
    padding: 6px 2px;
    overflow-wrap: anywhere;
    white-space: normal;
    text-align: left;
  }
  .fee-lines td::before {
    content: attr(data-label);
    display: block;
    color: var(--muted-foreground);
    font-size: 12px;
    margin-bottom: 3px;
  }
  .fee-lines td:first-child,
  .fee-lines td:nth-child(2),
  .fee-lines td:nth-child(7),
  .fee-lines td:last-child {
    grid-column: 1/-1;
  }
  .fee-lines td.fee-number {
    text-align: left;
    white-space: normal;
  }
  .fee-lines td.fee-row-actions {
    display: flex;
    gap: 6px;
    flex-wrap: wrap;
    align-items: center;
    border: 0;
  }
  .fee-lines td.fee-row-actions::before {
    flex-basis: 100%;
  }
}
.fee-bill {
  padding: 12px;
  border: 1px solid var(--border);
  border-radius: 8px;
  margin: 10px 0;
}
.fee-bill header {
  justify-content: flex-start;
  gap: 6px 12px;
}
.fee-bill header button {
  margin-left: auto;
}
.fee-bill header .fee-hint {
  margin: 0;
}
.fee-full {
  grid-column: 1/-1;
}
.fee-target {
  padding: 10px;
  border: 1px solid var(--border);
  border-radius: 6px;
  overflow-wrap: anywhere;
  background: var(--muted);
}
.fee-footer-note {
  flex: 1;
  min-width: 0;
  font-size: 12px;
  display: flex;
  align-items: baseline;
  gap: 4px 12px;
  flex-wrap: wrap;
}
.fee-footer-note strong {
  font-size: 13px;
  font-variant-numeric: tabular-nums;
  color: var(--primary);
}
.fee-bill-line {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(120px, 1fr));
  gap: 8px;
  padding: 8px;
  background: var(--muted);
}
.supplier-import summary {
  cursor: pointer;
  color: var(--primary);
  font-weight: 600;
}
.supplier-import > section {
  display: grid;
  gap: 8px;
  min-width: 0;
  margin-top: 10px;
}
.supplier-import {
  padding: 10px;
  border: 1px solid var(--border);
  border-radius: 8px;
  min-width: 0;
  overflow-wrap: anywhere;
}
.supplier-table {
  overflow: auto;
  max-width: 100%;
  min-width: 0;
}
.supplier-table:focus-visible {
  outline: 2px solid var(--primary);
}
.supplier-table table {
  width: 100%;
  min-width: 680px;
  border-collapse: collapse;
}
.supplier-table th,
.supplier-table td {
  padding: 6px;
  text-align: left;
  border-bottom: 1px solid var(--border);
}
.supplier-import input {
  max-width: 100%;
}
</style>

<style scoped>
.semi-cn-file-picker {
  display: inline-flex;
  position: relative;
  width: fit-content;
  max-width: 100%;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--card);
}
.semi-cn-file-picker > span {
  padding: 8px 12px;
  min-height: 36px;
  display: inline-flex;
  align-items: center;
  cursor: pointer;
  color: var(--foreground);
}
.semi-cn-file-picker input[type='file'] {
  position: absolute;
  inset: 0;
  opacity: 0;
  width: 100%;
  height: 100%;
  cursor: pointer;
  padding: 0;
  border: 0;
}
.semi-cn-file-picker:focus-within {
  outline: 2px solid var(--ring);
  outline-offset: 2px;
}
.semi-cn-file-picker:has(input:disabled) {
  opacity: 0.5;
  cursor: not-allowed;
}
.fee-form fieldset select:disabled {
  color: var(--muted-foreground);
  background: var(--muted);
  cursor: default;
}
.fee-table td {
  line-height: 1.55;
}
.fee-table .fee-ops,
.fee-table .fee-row-actions {
  text-align: right;
}
.fee-table td.fee-row-actions:empty::after {
  content: '—';
  color: var(--muted-foreground);
}
.fee-table .fee-row-actions {
  white-space: normal;
  min-width: 148px;
}
.fee-row-actions button {
  margin-block-end: 3px;
}
.fee-filters label,
.fee-filters :slotted(label) {
  max-width: 100%;
  display: grid;
  gap: 4px;
}
.fee-filters :slotted(label) :is(input, select) {
  height: 36px;
}
.fee-bill-line {
  align-items: center;
  overflow-wrap: anywhere;
}
.fee-bill-line small {
  display: block;
  color: var(--muted-foreground);
}
.fee-bill-line input[readonly] {
  background: var(--muted);
  color: var(--muted-foreground);
}
@media (min-width: 800px) {
  .fee-bill-line {
    grid-template-columns: 1.2fr 1fr minmax(120px, 1fr) 1fr auto;
  }
}

.fee-filters select {
  max-width: min(220px, 100%);
}
.semi-cn-file-name {
  overflow-wrap: anywhere;
  font-size: 13px;
  color: var(--muted-foreground);
}
</style>
