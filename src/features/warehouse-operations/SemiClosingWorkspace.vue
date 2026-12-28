<script setup lang="ts">
import SemiFeeWorkspace from './SemiFeeWorkspace.vue'
import SemiDamageDesk from './SemiDamageDesk.vue'
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter, onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router'
import { ClipboardCheck, Download, RefreshCw, ChevronDown } from '@lucide/vue'
import { isAxiosError } from 'axios'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import { Input } from '@/components/ui/input'
import { Textarea } from '@/components/ui/textarea'
import StatusPill from '@/components/common/StatusPill.vue'
import WarehouseDetailDialog from '@/features/warehouse-foundation/WarehouseDetailDialog.vue'
import { getApiErrorMessage } from '@/lib/http'
import { formatBusinessDateTime } from '@/lib/dateTime'
import { getAuthenticationGeneration } from '@/lib/authenticationGeneration'
import { useAuthStore } from '@/stores/auth'
import {
  semiClosingApi as api,
  type MonthlyReport,
  type PeriodCommand,
  type PeriodReport,
  type ReconciliationReport,
  type SemiClosingView,
  type CutoffCommand,
} from '@/api/semiClosing'
import { warehouseRequestId } from './requestIdentity'
import { useSemiCommandScope, uncertainSemiCommand } from './semiCommandScope'
import { safeInventoryText, shanghaiToday } from './semiInventorySetup'
import SemiClosingReports from './SemiClosingReports.vue'
import SemiClosingSelect from './SemiClosingSelect.vue'
import SemiPeriodChecklist from './SemiPeriodChecklist.vue'
import './semi-closing.css'

const props = defineProps<{ view: SemiClosingView }>()
const auth = useAuthStore()
const route = useRoute()
const router = useRouter()
const taskFeeId = computed(() =>
  props.view === 'reconciliation' && !route.query.archive_version && typeof route.query.fee_task === 'string'
    ? route.query.fee_task
    : '',
)
const archiveVersion = computed(() =>
  typeof route.query.archive_version === 'string' && props.view !== 'records' ? route.query.archive_version : '',
)
const routedMonth = () =>
  typeof route.query.month === 'string' && /^\d{4}-(0[1-9]|1[0-2])$/.test(route.query.month)
    ? route.query.month
    : undefined
const month = ref(routedMonth() ?? shanghaiToday().slice(0, 7))
function reportLink(view: SemiClosingView, archive?: string) {
  return {
    path: route.path,
    query: { factory: 'huakang-c', view, month: month.value, ...(archive ? { archive_version: archive } : {}) },
  }
}
watch(
  () => route.query.month,
  () => {
    if (routedMonth()) month.value = routedMonth()!
  },
)
const warehouse = ref('any'),
  processState = ref('any'),
  bucket = ref('any'),
  unit = ref('any')
const party = ref('any'),
  partyStatus = ref('any'),
  search = ref(typeof route.query.search === 'string' ? route.query.search : '')
const monthly = ref<MonthlyReport>(),
  reconciliation = ref<ReconciliationReport>(),
  records = ref<PeriodReport>()
const monthlyOptions = ref<MonthlyReport['options']>(),
  counterparties = ref<string[]>([])
const error = ref(''),
  success = ref(''),
  loading = ref(false),
  exporting = ref(false),
  saving = ref(false)
const dialog = ref<'lock' | 'unlock'>(),
  checked = ref(false),
  note = ref(''),
  dialogError = ref('')
const checkedEarly = ref(false)
const financialStatus = ref<'UNKNOWN' | 'UNSETTLED' | 'SETTLED'>('UNKNOWN'),
  financialReference = ref(''),
  confirmedUnsettled = ref(false)
const cutoffScope = useSemiCommandScope<CutoffCommand>('semi-cutoff-pending-huakang-c')
const cutoffDialog = ref(false),
  cutoffBusy = ref(false),
  cutoffError = ref(''),
  effectiveMonth = ref(''),
  receiptDay = ref(0),
  issueDay = ref(0),
  ruleReason = ref('')
const cutoffPending = computed(() => cutoffScope.pending.value?.payload)
const firstCutoffMonth = computed(() => records.value?.first_cutoff_month || records.value?.current_month || '')
const invalidCutoff = computed(
  () =>
    !cutoffPending.value &&
    (!/^\d{4}-(0[1-9]|1[0-2])$/.test(effectiveMonth.value) || effectiveMonth.value < firstCutoffMonth.value),
)
function beginCutoff() {
  if (!mayChange.value || !records.value || saving.value || pending.value || dialog.value || cutoffBusy.value) return
  const p = cutoffPending.value
  const last = records.value.cutoff_rules?.reduce(
    (latest, rule) => (rule.effective_month > (latest?.effective_month || '') ? rule : latest),
    records.value.active_cutoff,
  )
  cutoffDialog.value = true
  cutoffError.value = ''
  effectiveMonth.value = p?.effective_month || firstCutoffMonth.value
  receiptDay.value = p?.receipt_day ?? last?.receipt_day ?? 0
  issueDay.value = p?.issue_day ?? last?.issue_day ?? 0
  ruleReason.value = p?.reason || ''
}
async function saveCutoff() {
  const r = records.value
  if (!r || !mayChange.value || cutoffBusy.value || invalidCutoff.value || !ruleReason.value.trim()) return
  const cmd = cutoffPending.value || {
    month: effectiveMonth.value,
    effective_month: effectiveMonth.value,
    receipt_day: receiptDay.value,
    issue_day: issueDay.value,
    reason: ruleReason.value.trim(),
    expected_revision: r.policy_revision ?? -1,
    request_id: warehouseRequestId(),
  }
  const ticket = cutoffScope.start('PERIOD_CUTOFF', cmd, cmd.effective_month)
  if (!ticket) return
  cutoffBusy.value = true
  cutoffError.value = ''
  try {
    await api.cutoff(cmd)
    if (!cutoffScope.valid(ticket)) return
    cutoffScope.finish(ticket)
    cutoffDialog.value = false
    await load()
    if (!cutoffScope.validRead(ticket)) return
    success.value = '截账规则已登记，自指定月份生效；历史不变。'
  } catch (e) {
    if (cutoffScope.valid(ticket)) {
      if (!uncertainSemiCommand(e)) cutoffScope.finish(ticket)
      cutoffError.value = cutoffPending.value
        ? '还没确认是否保存成功。已保留本单，请用原内容重试。'
        : getApiErrorMessage(e)
    }
  } finally {
    if (cutoffScope.validRead(ticket)) cutoffBusy.value = false
  }
}
watch(cutoffScope.identity, () => {
  cutoffDialog.value = false
  cutoffBusy.value = false
  cutoffError.value = ''
})

const pending = ref<PeriodCommand>()
const currentCheck = ref<PeriodReport>(),
  checkingCurrent = ref(false),
  currentCheckError = ref('')
async function checkCurrentWithoutDiscard() {
  if (!pending.value || checkingCurrent.value || !auth.currentUser?.id) return
  const owner = auth.currentUser.id,
    request = pending.value.request_id,
    gen = getAuthenticationGeneration()
  checkingCurrent.value = true
  currentCheckError.value = ''
  try {
    const report = await api.records(pending.value.month)
    if (
      auth.currentUser?.id === owner &&
      pending.value?.request_id === request &&
      getAuthenticationGeneration() === gen
    )
      currentCheck.value = report
  } catch (e) {
    if (auth.currentUser?.id === owner) currentCheckError.value = getApiErrorMessage(e)
  } finally {
    checkingCurrent.value = false
  }
}
watch([() => auth.currentUser?.id, () => auth.authorizationVersion], () => {
  currentCheck.value = undefined
  currentCheckError.value = ''
})

const dialogOwner = ref<string>(),
  reviewedVersion = ref(''),
  reviewedLock = ref(''),
  staleReview = ref(false)
let saveEpoch = 0
const pendingStorageKey = 'semi-closing-pending-huakang-c'
type StoredCommand = { owner: string; action: 'lock' | 'unlock'; command: PeriodCommand }
function readStored(): StoredCommand | undefined {
  try {
    const result = JSON.parse(sessionStorage.getItem(pendingStorageKey) || 'null') as StoredCommand | null
    return result && result.owner && result.command?.request_id && ['lock', 'unlock'].includes(result.action)
      ? result
      : undefined
  } catch {
    return undefined
  }
}
function storeCommand(owner: string, action: 'lock' | 'unlock', command: PeriodCommand) {
  try {
    sessionStorage.setItem(pendingStorageKey, JSON.stringify({ owner, action, command }))
  } catch {
    /* In-memory pending still guards retry. */
  }
}
function clearStored(owner?: string, request?: string) {
  const current = readStored()
  if (current && (!owner || current.owner === owner) && (!request || current.command.request_id === request)) {
    try {
      sessionStorage.removeItem(pendingStorageKey)
    } catch {
      /* Storage disabled. */
    }
  }
}
function restorePending() {
  const owner = auth.currentUser?.id
  if (!owner || auth.isConfirmingSession) return
  const stored = readStored()
  if (!stored) return
  if (stored.owner !== owner) {
    clearStored()
    return
  }
  if (props.view !== 'records' || dialog.value) return
  month.value = stored.command.month
  dialogOwner.value = owner
  dialog.value = stored.action
  pending.value = stored.command
  checked.value = 'confirmed' in stored.command && stored.command.confirmed
  checkedEarly.value = 'confirmed_early' in stored.command && !!stored.command.confirmed_early
  note.value = 'note' in stored.command ? stored.command.note : stored.command.reason
  if ('reason' in stored.command) {
    financialStatus.value = stored.command.financial_status || 'UNKNOWN'
    financialReference.value = stored.command.financial_reference || ''
    confirmedUnsettled.value = !!stored.command.confirmed_unsettled
  }
  reviewedVersion.value = 'expected_version' in stored.command ? stored.command.expected_version : ''
  reviewedLock.value = 'expected_lock_version' in stored.command ? stored.command.expected_lock_version : ''
  staleReview.value = false
  dialogError.value = '上次提交结果未明，请先查看账期状态，或用原内容重试。'
}

const mayReadFee = computed(
  () =>
    !!auth.can?.('semi_operations:read', 'huakang-c', 'pmc-warehouse') &&
    (!!auth.can?.('semi_operations:master', 'huakang-c', 'pmc-warehouse') ||
      !!auth.can?.('semi_operations:correct', 'huakang-c', 'pmc-warehouse') ||
      !!auth.can?.('semi_operations:operate', 'huakang-c', 'pmc-warehouse')),
)
const signedFeeAccess = computed(
  () =>
    !archiveVersion.value ||
    auth.can?.('semi_operations:master', 'huakang-c', 'pmc-warehouse') ||
    auth.can?.('semi_operations:correct', 'huakang-c', 'pmc-warehouse'),
)
const feePane = ref<InstanceType<typeof SemiFeeWorkspace>>()
const damageLane = computed(() => props.view === 'reconciliation' && route.query.reconcile_lane === 'damage')
const feeLane = computed(
  () =>
    props.view === 'reconciliation' &&
    !!(damageLane.value || taskFeeId.value || route.query.reconcile_lane === 'fees' || route.query.fee_open === '1'),
)
const disputesOnly = computed(() => !taskFeeId.value && !archiveVersion.value && route.query.fee_status === 'disputed')
const feeProcessor = ref(typeof route.query.fee_processor === 'string' ? route.query.fee_processor : '')
watch(
  () => route.query.fee_processor,
  (v) => {
    feeProcessor.value = typeof v === 'string' ? v : ''
  },
)
const selectFeeParty = (id: string, name: string) => {
  feeProcessor.value = id
  if (!taskFeeId.value && !disputesOnly.value) party.value = name || 'any'
}
function openDamage() {
  if (feePane.value?.standaloneRepair) return
  void router.replace({
    path: route.path,
    query: {
      ...route.query,
      month: month.value,
      fee_status: undefined,
      fee_open: undefined,
      fee_processor: taskFeeId.value ? undefined : feeProcessor.value || undefined,
      reconcile_lane: 'damage',
    },
  })
}
function chooseLane(fees: boolean) {
  const q = {
    ...route.query,
    month: month.value,
    fee_task: undefined,
    fee_status: undefined,
    fee_open: undefined,
    fee_source: undefined,
    fee_from: undefined,
    fee_processor: fees && !taskFeeId.value && feeProcessor.value ? feeProcessor.value : undefined,
    reconcile_lane: fees ? 'fees' : 'quantity',
  }
  void router.replace({ path: route.path, query: q })
}
const moreMonthFilters = ref(false)
const monthFilterSummary = computed(() =>
  [
    warehouse.value === 'any' ? '' : warehouse.value,
    processState.value === 'any' ? '' : processState.value,
    bucketOptions.find((item) => item.value === bucket.value)?.label,
    unit.value === 'any' ? '' : unit.value,
  ]
    .filter(Boolean)
    .join(' · '),
)
const filterActive = computed(
  () => !!(search.value || [warehouse, unit, processState, bucket, party, partyStatus].some((v) => v.value !== 'any')),
)
function clearFilters() {
  search.value = ''
  warehouse.value = processState.value = bucket.value = unit.value = party.value = partyStatus.value = 'any'
  feeProcessor.value = ''
}
watch(party, () => {
  if (!feeLane.value) feeProcessor.value = ''
})
const titles = { monthly: '收发存月报', reconciliation: '加工交接对账', records: '月结记录' }
const descriptions = {
  monthly: '按原单位核对收发与结存。正常库存含暂停发料的实物。',
  reconciliation: '按实际业务日核对加工投入、回货和返修在外数量。',
  records: '先核对数量，再由主管确认月结。费用另核。',
}
const bucketOptions = [
  { value: 'NORMAL', label: '正常库存' },
  { value: 'DEFECT_PENDING', label: '待处理不良' },
]
const statusOptions = [
  { value: 'OPEN', label: '未结案（含加工收齐）' },
  { value: 'CLOSED', label: '已结案、返修回齐或冲销' },
]
const metricFields = [
  ['open_tasks', '加工在外未回任务'],
  ['pending_pack', '包装待签收单'],
  ['defect_batches', '待处理不良批次'],
  ['documents', '当月业务单据'],
] as const
const selected = computed(() => records.value?.periods.find((period) => period.month === month.value))
const selectedEvents = computed(() => records.value?.history.filter((event) => event.month === month.value) ?? [])
const signNumber = computed(() => {
  let signed = selectedEvents.value.filter((event) => event.locked).length
  return selectedEvents.value.map((event) => (event.locked ? signed-- : null))
})
const laterLock = computed(() => records.value?.periods.find((p) => p.month > month.value && p.locked)?.month)
const early = computed(() =>
  pending.value
    ? 'confirmed_early' in pending.value && !!pending.value.confirmed_early
    : !!records.value?.early_lock_required,
)
const lockCaption = computed(() => (early.value ? '提前锁账' : '确认月结'))
const mayChange = computed(() => !!records.value?.permissions.correct && !!selected.value)
const hasDrafts = computed(
  () => Number(records.value?.metrics.drafts ?? 0) + Number(records.value?.metrics.prior_drafts ?? 0) > 0,
)
const hasBlockers = computed(
  () => hasDrafts.value || Number(records.value?.metrics.anomalies ?? 0) > 0 || records.value?.ready_to_lock === false,
)
const periodBlocked = computed(() => {
  if (!dialog.value || saving.value || staleReview.value || !mayChange.value || cutoffPending.value) return true
  if (pending.value) return false // Always replay the exact submitted command, even when the read model has advanced.
  if (dialog.value === 'lock')
    return !!selected.value?.locked || hasBlockers.value || !checked.value || (early.value && !checkedEarly.value)
  return (
    !selected.value?.locked ||
    !!laterLock.value ||
    !note.value.trim() ||
    financialStatus.value !== 'UNSETTLED' ||
    !confirmedUnsettled.value
  )
})
const showChecks = ref(props.view === 'records' && route.query.check_open === '1')
function openChecks() {
  showChecks.value = true
  void load()
}
watch(
  [month, () => auth.currentUser?.id, () => auth.authorizationVersion, () => props.view],
  () => {
    showChecks.value = false
  },
  { flush: 'sync' },
)
watch(
  [() => route.query.check_open, () => props.view],
  () => {
    if (props.view === 'records' && route.query.check_open === '1') showChecks.value = true
  },
  { flush: 'post' },
)
const hasExport = computed(
  () =>
    !!(
      monthly.value?.rows.length ||
      monthly.value?.deferred_movements?.length ||
      reconciliation.value?.tasks.length ||
      reconciliation.value?.reworks.length
    ),
)
const options = (values?: string[]) => (values ?? []).map((value) => ({ value, label: value }))
const sentValue = (value: string) => (value === 'any' ? undefined : value)
const monthlyQuery = () => ({
  month: month.value,
  ...(archiveVersion.value ? { archive_version: archiveVersion.value } : {}),
  warehouse: sentValue(warehouse.value),
  unit: sentValue(unit.value),
  process_state: sentValue(processState.value),
  batch_bucket: sentValue(bucket.value),
  search: search.value.trim(),
})
const reconciliationQuery = () => ({
  month: month.value,
  ...(archiveVersion.value ? { archive_version: archiveVersion.value } : {}),
  counterparty: sentValue(party.value),
  status: sentValue(partyStatus.value),
  search: search.value.trim(),
})
const basis = computed(() => (monthly.value ?? reconciliation.value ?? records.value)?.basis)
let epoch = 0
let timer: ReturnType<typeof setTimeout> | undefined

function invalidate(keepCurrentRecords = false) {
  epoch++
  clearTimeout(timer)
  monthly.value = undefined
  reconciliation.value = undefined
  if (!keepCurrentRecords) records.value = undefined
  error.value = ''
  exporting.value = false
  loading.value = true
}
async function load() {
  invalidate(showChecks.value && records.value?.month === month.value)
  const ticket = epoch
  // A task-only live fee entry must not query or render the unrelated monthly snapshot.
  if (feeLane.value) {
    loading.value = false
    return
  }
  if (!/^\d{4}-(0[1-9]|1[0-2])$/.test(month.value)) {
    error.value = '请选择有效的核对月份。'
    loading.value = false
    return
  }
  try {
    if (props.view === 'monthly') {
      const result = await api.monthly(monthlyQuery())
      if (ticket === epoch) {
        monthly.value = result
        monthlyOptions.value = result.options
      }
    } else if (props.view === 'reconciliation') {
      const result = await api.reconciliation(reconciliationQuery())
      if (ticket === epoch) {
        reconciliation.value = result
        counterparties.value = result.counterparties
      }
    } else {
      const result = await api.records(month.value)
      if (ticket === epoch) records.value = result
    }
  } catch (failure) {
    if (ticket === epoch) error.value = getApiErrorMessage(failure)
  } finally {
    if (ticket === epoch) loading.value = false
  }
}
watch(
  [
    () => props.view,
    () => auth.currentUser?.id,
    () => auth.authorizationVersion,
    month,
    archiveVersion,
    taskFeeId,
    feeLane,
    warehouse,
    processState,
    bucket,
    unit,
    party,
    partyStatus,
    search,
  ],
  () => {
    success.value = ''
    invalidate()
    timer = setTimeout(load, 140)
  },
  { flush: 'sync' },
)
watch(
  () => props.view,
  () => {
    search.value = ''
    warehouse.value = processState.value = bucket.value = unit.value = party.value = partyStatus.value = 'any'
    moreMonthFilters.value = false
  },
)
watch(
  [() => auth.currentUser?.id, () => auth.authorizationVersion, () => auth.isConfirmingSession, () => props.view],
  () => {
    monthlyOptions.value = undefined
    counterparties.value = []
    // A same-account session renewal must preserve an unresolved command and
    // its original review token; a different actual account must never inherit it.
    const id = auth.currentUser?.id
    if (id && dialogOwner.value && id !== dialogOwner.value) {
      saveEpoch++
      saving.value = false
      dialog.value = undefined
      pending.value = undefined
      dialogOwner.value = undefined
      reviewedVersion.value = ''
      staleReview.value = false
      checked.value = false
      checkedEarly.value = false
      note.value = ''
      dialogError.value = ''
      clearStored()
    }
    restorePending()
  },
  { immediate: true },
)
void load()
function refreshCheck() {
  if (showChecks.value && !loading.value && !saving.value && document.visibilityState === 'visible') void load()
}
let checkTimer: number | undefined
onMounted(() => {
  window.addEventListener('focus', refreshCheck)
  checkTimer = window.setInterval(refreshCheck, 30000)
})
onBeforeUnmount(() => {
  epoch++
  saveEpoch++
  clearTimeout(timer)
  window.clearInterval(checkTimer)
  window.removeEventListener('focus', refreshCheck)
})

async function download() {
  const view = props.view,
    result = monthly.value ?? reconciliation.value
  if (view === 'records' || !result || !hasExport.value || loading.value || exporting.value) return
  const ticket = epoch
  exporting.value = true
  error.value = ''
  try {
    const data = await api.export(view, view === 'monthly' ? monthlyQuery() : reconciliationQuery(), result.version)
    if (ticket !== epoch) return
    const url = URL.createObjectURL(data)
    const link = document.createElement('a')
    link.href = url
    link.download = `${view === 'monthly' ? '半成品收发存月报' : '半成品加工交接对账'}-${result.month}${result.archive_version ? '-签版-' + result.archive_version.slice(0, 8) : result.archive_status === 'LEGACY_NO_SNAPSHOT' ? '-重算非原件' : ''}.xlsx`
    link.click()
    setTimeout(() => URL.revokeObjectURL(url), 30000)
  } catch (failure) {
    if (ticket === epoch)
      error.value =
        isAxiosError(failure) && failure.response?.status === 409
          ? '仓库账本已变化，请刷新核对后再导出。'
          : getApiErrorMessage(failure)
  } finally {
    if (ticket === epoch) exporting.value = false
  }
}
function begin(action: 'lock' | 'unlock') {
  if (
    error.value ||
    !mayChange.value ||
    !auth.currentUser?.id ||
    !records.value?.verification_version ||
    cutoffPending.value ||
    pending.value ||
    cutoffBusy.value ||
    (action === 'lock' ? hasBlockers.value || selected.value?.locked : !selected.value?.locked || laterLock.value)
  )
    return
  showChecks.value = false
  dialogOwner.value = auth.currentUser.id
  reviewedVersion.value = records.value.verification_version
  reviewedLock.value = selected.value?.last_event?.lock_version || ''
  staleReview.value = false
  dialog.value = action
  checked.value = false
  checkedEarly.value = false
  note.value = ''
  financialStatus.value = 'UNKNOWN'
  financialReference.value = ''
  confirmedUnsettled.value = false
  dialogError.value = ''
  pending.value = undefined
}
function mayLeave() {
  return !saving.value && !pending.value && !cutoffBusy.value && !cutoffPending.value
}
onBeforeRouteLeave((to) => to.name === 'login' || !auth.currentUser || !mayChange.value || mayLeave())
onBeforeRouteUpdate(() => !auth.currentUser || mayLeave())
function closeDialog() {
  if (mayLeave() || !mayChange.value) {
    dialog.value = undefined
    pending.value = undefined
    saving.value = false
    saveEpoch++
  }
}
async function save() {
  const action = dialog.value
  if (!action || periodBlocked.value || !auth.currentUser?.id || auth.currentUser.id !== dialogOwner.value) return
  const draft = pending.value ?? {
    month: month.value,
    request_id: warehouseRequestId(),
    ...(action === 'lock'
      ? {
          confirmed: true,
          ...(early.value ? { confirmed_early: true } : {}),
          note: note.value.trim(),
          expected_version: reviewedVersion.value,
        }
      : {
          reason: note.value.trim(),
          expected_lock_version: reviewedLock.value,
          financial_status: financialStatus.value,
          financial_reference: financialReference.value.trim(),
          confirmed_unsettled: confirmedUnsettled.value,
        }),
  }
  const attempt = ++saveEpoch,
    owner = dialogOwner.value!
  const generation = getAuthenticationGeneration()
  storeCommand(owner, action, draft)
  saving.value = true
  dialogError.value = ''
  try {
    const result = await api.changePeriod(action, draft)
    if (attempt !== saveEpoch || auth.currentUser?.id !== owner || getAuthenticationGeneration() !== generation) return
    dialog.value = undefined
    pending.value = undefined
    clearStored(owner, draft.request_id)
    await load()
    if (attempt !== saveEpoch || auth.currentUser?.id !== owner || getAuthenticationGeneration() !== generation) return
    success.value = result.locked ? `${result.month} 已完成月结锁账。` : `${result.month} 已解锁，已保留解锁依据。`
  } catch (failure) {
    if (attempt !== saveEpoch || auth.currentUser?.id !== owner || getAuthenticationGeneration() !== generation) return
    const status = isAxiosError(failure) ? failure.response?.status : undefined
    pending.value = !status || status >= 500 || status === 408 || status === 401 ? draft : undefined
    if (!pending.value) clearStored(owner, draft.request_id)
    if (status === 409) {
      staleReview.value = true
      checked.value = false
      checkedEarly.value = false
    }
    dialogError.value = pending.value ? '暂未收到结果，请使用原内容重试。' : getApiErrorMessage(failure)
  } finally {
    if (attempt === saveEpoch) saving.value = false
  }
}
</script>

<template>
  <section class="semi-closing">
    <header class="warehouse-table-heading semi-closing-heading">
      <div>
        <h2>{{ damageLane ? '损坏与赔偿' : taskFeeId ? '原单加工费用' : titles[view] }}</h2>
        <p>
          {{
            damageLane
              ? archiveVersion
                ? '按签认时的凭证和处理结果查阅。'
                : '沿原委外单登记，主管核实去向。待协商的记录可跨月跟进。'
              : taskFeeId
                ? route.query.fee_source
                  ? '本次回仓按约定总额核对，原加工费不变。'
                  : '按实际点收日期跨月核对原单。'
                : feeLane
                  ? '按加工厂和截止日核对费用。争议行可以暂挂，其余相符部分先确认。'
                  : descriptions[view]
          }}
        </p>
      </div>
      <div v-if="view !== 'records' && !feeLane" class="semi-closing-trace">
        <p
          v-if="!archiveVersion && !taskFeeId && (monthly || reconciliation)"
          class="semi-closing-view-label"
          role="status"
        >
          {{
            (monthly || reconciliation)?.archive_status === 'ARCHIVED'
              ? '当前有效签时原件'
              : (monthly || reconciliation)?.archive_status === 'LEGACY_NO_SNAPSHOT'
                ? '历史锁无快照 · 当前重算，不是签时原件'
                : '实时账 · 未签版'
          }}
        </p>
        <Button v-if="view === 'monthly' && mayReadFee && signedFeeAccess" variant="link" size="sm" as-child
          ><RouterLink
            :to="{
              ...reportLink('reconciliation', archiveVersion || undefined),
              query: { ...reportLink('reconciliation', archiveVersion || undefined).query, fee_open: '1' },
            }"
            >查看加工厂账单 ↗</RouterLink
          ></Button
        >
      </div>
    </header>
    <div
      v-if="view === 'reconciliation' && mayReadFee && signedFeeAccess"
      class="semi-section-tabs"
      role="group"
      aria-label="加工核对范围"
    >
      <button type="button" :aria-pressed="!feeLane" @click="chooseLane(false)">数量核对</button>
      <button type="button" :aria-pressed="feeLane && !damageLane" @click="chooseLane(true)">
        {{ taskFeeId ? '返回加工厂账单' : '加工厂账单' }}
      </button>
      <button v-if="!feePane?.standaloneRepair" type="button" :aria-pressed="damageLane" @click="openDamage">
        损坏与赔偿
      </button>
    </div>
    <div v-if="archiveVersion && !taskFeeId" class="semi-closing-notice" role="status">
      <strong class="semi-archive-title"
        >{{
          feeLane ? '费用签版' : (monthly || reconciliation)?.archive_current ? '当前有效签时原件' : '历史签时原件'
        }}
        · {{ month }}</strong
      >
      <div class="semi-archive-actions">
        <RouterLink :to="reportLink('monthly', archiveVersion)" v-if="view !== 'monthly'"
          >查看该签版收发存月报</RouterLink
        >
        <RouterLink :to="reportLink('reconciliation', archiveVersion)" v-if="view !== 'reconciliation'"
          >查看该签版加工交接对账</RouterLink
        >
        <RouterLink :to="reportLink('records')">返回月结记录</RouterLink>
        <RouterLink :to="reportLink(view)">查看当前账</RouterLink>
      </div>
    </div>

    <div
      v-if="!feeLane"
      class="semi-closing-filters"
      :class="{ 'show-optional-filters': moreMonthFilters }"
      aria-label="月结筛选"
    >
      <label class="semi-closing-field"
        >核对月份<Input
          v-model="month"
          type="month"
          aria-label="月结核对月份"
          :disabled="saving || !!pending || !!archiveVersion"
      /></label>
      <template v-if="view === 'monthly'">
        <Button
          type="button"
          class="semi-more-fields"
          variant="outline"
          :aria-expanded="moreMonthFilters"
          @click="moreMonthFilters = !moreMonthFilters"
        >
          {{ moreMonthFilters ? '收起筛选' : monthFilterSummary || '仓库等筛选' }}
          <ChevronDown :class="{ 'rotate-180': moreMonthFilters }" :size="14" aria-hidden="true" />
        </Button>
        <SemiClosingSelect
          class="semi-extra-field"
          v-model="warehouse"
          label="仓库"
          :options="options(monthlyOptions?.warehouses)"
        />
        <SemiClosingSelect
          class="semi-extra-field"
          v-model="processState"
          label="加工状态"
          :options="options(monthlyOptions?.process_states)"
        />
        <SemiClosingSelect class="semi-extra-field" v-model="bucket" label="库存类型" :options="bucketOptions" />
        <SemiClosingSelect
          class="semi-extra-field"
          v-model="unit"
          label="原单位"
          :options="options(monthlyOptions?.units)"
        />
      </template>
      <template v-else-if="view === 'reconciliation'">
        <SemiClosingSelect v-model="party" label="往来方" :options="options(counterparties)" />
        <SemiClosingSelect v-model="partyStatus" label="办理状态" :options="statusOptions" />
      </template>
      <label v-if="view !== 'records'" class="semi-closing-field semi-closing-search"
        >查找
        <Input
          v-model="search"
          type="search"
          aria-label="查找月结记录"
          maxlength="128"
          :placeholder="view === 'monthly' ? '产品 / 编码' : '凭证 / 产品 / 往来方'"
        />
      </label>
      <div class="semi-closing-actions">
        <RouterLink
          v-if="view !== 'records' && route.query.return_month"
          :to="{
            path: route.path,
            query: { factory: 'huakang-c', view: 'records', month: route.query.return_month, check_open: '1' },
          }"
          >返回原月结</RouterLink
        >
        <Button v-if="view !== 'records'" variant="ghost" :disabled="!filterActive" @click="clearFilters"
          >清空筛选</Button
        >
        <Button variant="outline" :disabled="loading || saving" @click="load"
          ><RefreshCw aria-hidden="true" />刷新</Button
        >
        <Button
          v-if="view !== 'records' && (monthly || reconciliation)"
          :disabled="!hasExport || exporting || loading"
          @click="download"
        >
          <Download aria-hidden="true" />{{ exporting ? '正在导出…' : '导出 Excel' }}
        </Button>
        <Button
          v-if="view === 'records' && mayChange"
          variant="outline"
          :disabled="loading || saving || cutoffBusy"
          @click="beginCutoff"
          >收发截账设置</Button
        ><Button v-if="view === 'records'" :disabled="loading || saving" @click="openChecks">月结检查</Button>
        <Button
          v-if="view === 'records' && mayChange && !selected?.locked && month <= (records?.current_month || '')"
          :variant="early ? 'destructive' : 'default'"
          :disabled="hasBlockers || loading || saving || !!error || !!cutoffPending"
          :aria-describedby="hasDrafts ? 'semi-closing-drafts-notice' : undefined"
          @click="begin('lock')"
          >{{ lockCaption }}</Button
        >
        <Button
          v-else-if="view === 'records' && mayChange && selected?.locked"
          variant="destructive"
          :disabled="!!laterLock || !!cutoffPending || saving || loading || !!error"
          @click="begin('unlock')"
          >留痕解锁</Button
        >
      </div>
    </div>
    <p v-if="error" class="semi-closing-error semi-closing-notice" role="alert">{{ safeInventoryText(error) }}</p>
    <p v-if="success" class="semi-closing-notice" role="status">{{ success }}</p>
    <SemiDamageDesk
      v-if="damageLane && mayReadFee && signedFeeAccess"
      :task-id="taskFeeId || undefined"
      :month="month"
      :archive-version="archiveVersion || undefined"
      :processor-id="feeProcessor"
      :pending-only="route.query.fee_status === 'pending'"
      :repair-id="taskFeeId && typeof route.query.fee_source === 'string' ? route.query.fee_source : undefined"
      @processor="(id) => (feeProcessor = id)"
    />
    <SemiFeeWorkspace
      ref="feePane"
      v-else-if="feeLane && mayReadFee && signedFeeAccess"
      mode="report"
      open-on-entry
      allow-compare
      class="closing-fee-pane"
      :initial-processor="feeProcessor"
      :party-name="taskFeeId ? '' : sentValue(party)"
      :disputes-only="disputesOnly"
      :source-id="typeof route.query.fee_source === 'string' ? route.query.fee_source : ''"
      :month="taskFeeId || disputesOnly ? undefined : month"
      :archive-version="taskFeeId ? undefined : archiveVersion"
      :task-id="taskFeeId || undefined"
      :origin-month="month"
      @processor="selectFeeParty"
      @full-month="chooseLane(true)"
    >
      <template v-if="!taskFeeId && !disputesOnly" #period
        ><label
          >核对月份<Input v-model="month" type="month" aria-label="费用核对月份" :disabled="!!archiveVersion" /></label
      ></template>
    </SemiFeeWorkspace>
    <p v-if="feeLane && (!mayReadFee || !signedFeeAccess)" class="semi-closing-notice" role="status">
      当前岗位无此费用查看权限，可返回数量核对。<Button variant="link" @click="chooseLane(false)">数量核对</Button>
    </p>
    <p v-else-if="!feeLane && loading" class="semi-closing-empty" role="status">正在读取月结数据…</p>
    <SemiClosingReports
      v-else-if="!feeLane && (monthly || reconciliation)"
      :monthly="monthly"
      :reconciliation="reconciliation"
    />
    <template v-else-if="!feeLane && records && selected">
      <section class="semi-closing-section" aria-label="锁账前核对">
        <div class="semi-closing-caption">
          <h3>{{ records.month }} 月结核对</h3>
          <StatusPill
            :label="
              selected.locked
                ? records.archive_status === 'LEGACY_NO_SNAPSHOT'
                  ? '已锁账 · 无历史快照'
                  : '已锁账 · 签版原件'
                : '未锁账'
            "
            :tone="selected.locked ? 'teal' : 'slate'"
          />
        </div>
        <p v-if="laterLock && selected.locked && mayChange" class="semi-closing-notice" role="status">
          {{ laterLock }} 已锁账，后续期初受保护。请先与财务核对后续签版，不能单独重开本月。
        </p>
        <p v-else-if="early && mayChange" class="semi-closing-notice semi-closing-error">
          本期到 {{ records.natural_end }} 结束。提前锁账后，本期不能再登记收发。
        </p>
        <p v-if="records.active_cutoff" class="semi-closing-notice">
          收货 {{ records.active_cutoff.receipt_day || '自然月' }}{{ records.active_cutoff.receipt_day ? '日' : '' }} ·
          发货 {{ records.active_cutoff.issue_day || '自然月' }}{{ records.active_cutoff.issue_day ? '日' : ''
          }}<template v-if="records.active_cutoff.receipt_day || records.active_cutoff.issue_day">
            · 截账当天计入本期，次日起归下期。</template
          >
        </p>
        <details v-if="records.cutoff_rules?.length" class="semi-closing-notice">
          <summary>截账规则历史与未来设置</summary>
          <p v-for="r in records.cutoff_rules" :key="r.effective_month">
            {{ r.effective_month }} 起 · 收 {{ r.receipt_day || '自然月' }} / 发 {{ r.issue_day || '自然月' }} ·
            {{ r.actor_name }} · {{ r.reason }}
          </p>
        </details>
        <dl class="semi-closing-indicators" aria-label="截至本期的数量快照">
          <div v-for="[key, label] in metricFields" :key="key">
            <dt>{{ label }}</dt>
            <dd>{{ records.metrics[key] }}</dd>
          </div>
        </dl>
        <p v-if="records.pending_reviews?.length" class="semi-closing-notice" role="status">
          已过账待跟进 {{ records.pending_reviews.length }} 张，不影响数量月结；锁后仅主管可追加复核结论。
        </p>
        <div
          v-if="hasDrafts"
          id="semi-closing-drafts-notice"
          class="semi-closing-notice semi-closing-error"
          role="status"
        >
          <template v-if="records.metrics.drafts">还有 {{ records.metrics.drafts }} 张原月未完盘点。</template>
          <template v-if="records.metrics.prior_drafts"
            >前期另有 {{ records.metrics.prior_drafts }} 张未完盘点，请先处理原单。</template
          ><template v-if="records.unfinished_counts?.some((d) => d.historical_mismatch)"
            >历史原月仍需核对；不要重复过账或取消已结束原单。</template
          ><template v-else>草稿完成过账、取消或有据延期后才能锁账；待批须先退回才能取消。</template>
        </div>
        <p v-if="records.metrics.anomalies" class="semi-closing-notice semi-closing-error">
          收发存待核对 {{ records.metrics.anomalies }} 项。
        </p>
        <p v-if="records.deferred_counts?.length" class="semi-closing-notice">
          延期 {{ records.deferred_counts.length }} 张 · 涉及
          {{ [...new Set(records.deferred_counts.map((d) => d.from_month + ' → ' + d.to_month))].join('、') }}。
        </p>
        <div class="semi-closing-notice">
          本期检查 · 必须解决
          {{
            records.checks?.filter((x) => x.level === 'REQUIRED').length ??
            records.metrics.drafts + (records.metrics.prior_drafts || 0) + records.metrics.anomalies
          }}
          项 · 继续跟进
          {{ records.checks?.filter((x) => x.level === 'FOLLOWUP').length ?? records.pending_reviews?.length ?? 0 }}
          项。
        </div>
      </section>
      <section class="semi-closing-section" aria-label="各月状态">
        <div class="semi-closing-caption"><h3>各月状态</h3></div>
        <div class="semi-closing-table" tabindex="0" aria-label="历月状态表">
          <table class="semi-report-cards report-periods">
            <thead>
              <tr>
                <th scope="col">月份</th>
                <th scope="col">状态</th>
                <th scope="col">最近操作人</th>
                <th scope="col">北京时间</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="period in records.periods" :key="period.month">
                <td data-label="月份">
                  <Button
                    :variant="period.month === month ? 'secondary' : 'link'"
                    size="sm"
                    :aria-current="period.month === month || undefined"
                    @click="month = period.month"
                    >{{ period.month }}</Button
                  >
                </td>
                <td data-label="状态">{{ period.locked ? '已锁账' : '未锁账' }}</td>
                <td data-label="最近操作人">{{ period.last_event?.actor_name || '—' }}</td>
                <td data-label="北京时间">
                  {{ formatBusinessDateTime(period.last_event?.recorded_at, { fallback: '—' }) }}
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
      <section class="semi-closing-section" aria-label="月结办理记录">
        <div class="semi-closing-caption">
          <h3>{{ month }} 办理记录</h3>
        </div>
        <div v-if="selectedEvents.length" class="semi-closing-table" tabindex="0" aria-label="月结办理记录表">
          <table class="semi-report-cards report-events">
            <thead>
              <tr>
                <th scope="col">操作</th>
                <th scope="col">经办人</th>
                <th scope="col">北京时间</th>
                <th scope="col">依据</th>
                <th scope="col">签时原件</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="(event, index) in selectedEvents" :key="index">
                <td data-label="操作">{{ event.early_lock ? '提前锁账' : event.action }}</td>
                <td data-label="经办人">{{ event.actor_name }}</td>
                <td data-label="北京时间">{{ formatBusinessDateTime(event.recorded_at) }}</td>
                <td data-label="依据">
                  {{ event.note || '—'
                  }}<small v-if="event.financial_reference"
                    >未结依据 {{ event.financial_reference }} · 非财务系统核验</small
                  >
                </td>
                <td data-label="签时原件">
                  <template v-if="event.archive_version">
                    <div class="semi-archive-label">
                      <strong>第 {{ signNumber[index] }} 次签认</strong
                      ><span>{{
                        selected?.locked && selected.last_event?.archive_version === event.archive_version
                          ? '当前有效'
                          : '历史签认'
                      }}</span>
                    </div>
                    <div class="semi-archive-actions">
                      <RouterLink :to="reportLink('monthly', event.archive_version)">收发存月报</RouterLink
                      ><RouterLink :to="reportLink('reconciliation', event.archive_version)">加工交接对账</RouterLink>
                    </div></template
                  ><span v-else-if="event.locked">无签时快照</span><span v-else>—</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <p v-else class="semi-closing-empty" role="status">暂无本月办理记录。</p>
      </section>
    </template>
    <p v-if="basis" class="semi-closing-basis">{{ basis }}</p>

    <WarehouseDetailDialog
      v-if="cutoffDialog"
      title="半成品收发截账设置"
      :icon="ClipboardCheck"
      close-label="关闭截账设置"
      @close="!cutoffBusy && (cutoffDialog = false)"
    >
      <form id="semi-cutoff-form" class="semi-closing-dialog" @submit.prevent="saveCutoff">
        <p>截账当天计入本期，次日起归下期。所选日期超过当月天数时按月末算。实物日期不变。</p>
        <p v-if="!cutoffPending" :class="{ 'semi-closing-error': invalidCutoff }" role="status">
          最早可从 {{ firstCutoffMonth }} 设置。已发生收发、已锁账或已有规则的月份不能覆盖。
        </p>
        <p v-if="cutoffPending" role="status">还没确认设置是否生效，已保留原月份、设定与原因。</p>
        <fieldset class="semi-period-fields" :disabled="cutoffBusy || !!cutoffPending">
          <label
            >生效核算月<input
              v-model="effectiveMonth"
              type="month"
              :min="cutoffPending ? undefined : firstCutoffMonth"
              required
          /></label>
          <label
            >收货截账<select v-model.number="receiptDay">
              <option :value="0">自然月</option>
              <option v-for="n in 31" :key="n" :value="n">{{ n }}日</option>
            </select></label
          >
          <label
            >发货截账<select v-model.number="issueDay">
              <option :value="0">自然月</option>
              <option v-for="n in 31" :key="n" :value="n">{{ n }}日</option>
            </select></label
          >
          <label>设置原因<textarea v-model.trim="ruleReason" required maxlength="1000" /></label>
        </fieldset>
        <p v-if="cutoffError" role="alert">{{ cutoffError }}</p>
      </form>
      <template #actions
        ><Button variant="outline" :disabled="cutoffBusy" @click="cutoffDialog = false">取消／返回</Button
        ><Button
          form="semi-cutoff-form"
          type="submit"
          :disabled="cutoffBusy || !mayChange || !ruleReason.trim() || invalidCutoff"
          >{{ cutoffPending ? '用原内容重试' : '确认新截账规则' }}</Button
        ></template
      >
    </WarehouseDetailDialog>
    <WarehouseDetailDialog
      v-if="showChecks"
      :title="month + ' 月结检查'"
      :icon="ClipboardCheck"
      close-label="关闭月结检查"
      @close="showChecks = false"
    >
      <p v-if="error" role="alert">{{ safeInventoryText(error) }} 请重新检查。</p>
      <p v-else role="status">
        {{
          loading
            ? '重新检查当月账本…'
            : !records
              ? '未取得检查结果'
              : selected?.locked
                ? '数量已锁，仍可跟进'
                : hasBlockers
                  ? '存在必须解决事项'
                  : '数量检查通过，仍需主管确认锁月'
        }}
      </p>
      <SemiPeriodChecklist
        v-if="records"
        :report="records"
        :supervisor="mayChange"
        :refresh-failed="!!error"
        @refresh="load"
      />
      <template #actions
        ><Button variant="outline" :disabled="loading" @click="load">重新检查</Button
        ><Button
          v-if="mayChange && selected && !selected.locked && month <= (records?.current_month || '')"
          :variant="early ? 'destructive' : 'default'"
          :disabled="loading || !!error || hasBlockers || !!cutoffPending"
          @click="begin('lock')"
          >{{ lockCaption }}</Button
        ></template
      >
    </WarehouseDetailDialog>
    <WarehouseDetailDialog
      v-if="dialog"
      :title="dialog === 'lock' ? (early ? '确认提前锁账' : '确认月结锁账') : '留痕解锁'"
      :description="month + ' · 华康 C 半成品仓'"
      :icon="ClipboardCheck"
      close-label="关闭月结操作"
      @close="closeDialog"
    >
      <form id="semi-closing-period-form" class="semi-closing-dialog" @submit.prevent="save">
        <p v-if="dialog === 'lock'">本次仅锁定数量。未核价和争议继续跟进，付款和财务结算另行办理。</p>
        <div v-if="dialog === 'lock' && early" class="semi-closing-notice semi-closing-error">
          <p>本期到 {{ records?.natural_end || '月底' }} 结束，锁账后不能继续登记本期收发、盘点或更正。</p>
          <label class="semi-closing-confirm"
            ><Checkbox
              v-model="checkedEarly"
              :disabled="saving || !!pending"
              aria-label="确认提前锁账的影响"
            />已确认本期收发办完，需要提前锁账</label
          >
        </div>
        <div v-if="dialog === 'unlock'" class="semi-closing-notice semi-period-finance">
          <p>请主管向财务核实本期未结、未付。解锁会重新开放本期登记，先前签版原件保留。</p>
          <label
            >原账财务状态
            <select v-model="financialStatus" :disabled="saving || !!pending" @change="confirmedUnsettled = false">
              <option value="UNKNOWN">未核实（禁止重开）</option>
              <option value="UNSETTLED">已核实未结未付</option>
              <option value="SETTLED">已结或已付（交财务）</option>
            </select>
          </label>
          <template v-if="financialStatus === 'UNSETTLED'">
            <label
              >凭证编号（有则填）<input
                v-model.trim="financialReference"
                :disabled="saving || !!pending"
                maxlength="128"
            /></label>
            <label class="semi-closing-confirm"
              ><input
                type="checkbox"
                v-model="confirmedUnsettled"
                :disabled="saving || !!pending"
              />我已人工核实本期未结、未付</label
            >
          </template>
          <p v-if="financialStatus === 'SETTLED'" class="semi-closing-error">
            已结或已付的账请交财务处理，仓库不能重开。
          </p>
        </div>
        <div v-if="pending" class="semi-closing-notice">
          <Button
            type="button"
            variant="outline"
            :disabled="checkingCurrent || saving"
            @click="checkCurrentWithoutDiscard"
            >{{ checkingCurrent ? '核对中…' : '只读查看当前账与签认结果' }}</Button
          >
          <p>查看账期状态不会再次办理。结果确认前请勿重新建单。</p>
          <div v-if="currentCheck">
            <strong
              >当前 {{ pending.month }}：{{
                currentCheck.periods.find((p) => p.month === pending?.month)?.locked ? '已锁账' : '未锁账'
              }}</strong
            >
            <p>
              最近操作
              {{
                formatBusinessDateTime(
                  currentCheck.periods.find((p) => p.month === pending?.month)?.last_event?.recorded_at,
                  { fallback: '—' },
                )
              }}
              · 本月单据 {{ currentCheck.metrics.documents }} · 草稿 {{ currentCheck.metrics.drafts }} · 勾稽异常
              {{ currentCheck.metrics.anomalies }}
            </p>
            <Button type="button" variant="link" @click="currentCheck = undefined">返回上次提交</Button>
          </div>
          <p v-if="currentCheckError" role="alert">{{ currentCheckError }}</p>
        </div>
        <label class="semi-closing-field"
          >{{ dialog === 'lock' ? '月结备注（选填）' : '解锁原因与核对依据（必填）' }}
          <Textarea
            v-model="note"
            :placeholder="dialog === 'unlock' ? '写明向谁核对、如何确认未结未付、为何需要重开' : undefined"
            rows="3"
            maxlength="1000"
            :aria-label="dialog === 'lock' ? '月结备注' : '解锁依据'"
            :disabled="saving || !!pending"
          />
        </label>
        <label v-if="dialog === 'lock'" class="semi-closing-confirm"
          ><Checkbox
            v-model="checked"
            :disabled="saving || !!pending"
            aria-label="已核对本月账目"
          />已核对本月账目</label
        >
      </form>
      <template #actions>
        <p v-if="dialogError" class="semi-closing-error mr-auto" role="alert">
          {{ safeInventoryText(dialogError) }}<span v-if="staleReview"> 请关闭本框，刷新核对后重新发起。</span>
        </p>
        <Button
          form="semi-closing-period-form"
          type="submit"
          :variant="dialog === 'unlock' || early ? 'destructive' : 'default'"
          :disabled="periodBlocked"
        >
          {{ pending ? '用原内容重试' : dialog === 'lock' ? (early ? '确认提前锁账' : '锁定本月') : '确认解锁' }}
        </Button>
      </template>
    </WarehouseDetailDialog>
  </section>
</template>

<style scoped>
.closing-fee-pane {
  padding: 0 var(--semi-gutter, 20px) 14px;
}
.closing-fee-pane label {
  display: grid;
  gap: 4px;
}
</style>
