<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import CartonDisputeDialog from './CartonDisputeDialog.vue'
import CartonDisputeRecord from './CartonDisputeRecord.vue'
import type { MonthlyReturnContext } from '@/features/carton-procurement/monthlyReturn'
import CartonFilterBar from '@/components/CartonFilterBar.vue'
import CartonDongkangCompare from '@/components/CartonDongkangCompare.vue'
import CartonOrderDetailDialog from '@/components/CartonOrderDetailDialog.vue'
import CartonUnifiedDeliveryNotes from '@/components/CartonUnifiedDeliveryNotes.vue'
import { cartonUnifiedDeliveriesApi, type UnifiedDelivery } from '@/api/cartonUnifiedDeliveries'
import { supplierSettlementApi as api, type MonthlyAction, type MonthlyExportScope, type MonthlyReconciliation, type MonthlySettlementLine } from '@/api/cartonSupplierSettlement'
import { factoryContexts } from '@/data/enterpriseMock'
import { formatBusinessDate } from '@/lib/dateTime'
import { createRandomUuid } from '@/lib/randomUuid'
import { getApiErrorMessage } from '@/lib/http'
import '@/features/carton-procurement/layout.css'

const props = withDefaults(defineProps<{
  factoryId?: string
  factories?: { factory_id: string }[]
  supplier?: boolean
  search?: string
  viewerKey?: string
  readOnly?: boolean
  refreshKey?: number
  returnContext?: MonthlyReturnContext
  moneyReference?: (value: string, currency: string) => string
}>(), { supplier: false, search: '' })
const emit = defineEmits<{
  'update:search': [value: string]
  'open-receipt': [factory: string, receiptId: string, signal: AbortSignal]
  'open-price': [lineId: string]
  'open-return': [factory: string, movementId: string, refundId: string | undefined, context: MonthlyReturnContext]
  'return-restored': []
}>()

const factories = computed(() => props.factories ?? [])
const selectedFactory = defineModel<string>('selectedFactory', { default: '' })
const factory = computed({
  get: () => props.supplier
    ? factories.value.find(item => item.factory_id === selectedFactory.value)?.factory_id ?? factories.value[0]?.factory_id ?? ''
    : props.factoryId ?? '',
  set: value => { selectedFactory.value = value },
})
const period = defineModel<string>('period', { default: () => formatBusinessDate(new Date().toISOString()).slice(0, 7) })
const currency = defineModel<string>('currency', { default: 'CNY' })
const customerKey = ref('')
const data = shallowRef<MonthlyReconciliation | null>(null)
const busy = ref(false)
const error = ref('')
let generation = 0
let actionContext = 0
const view = ref<'summary' | 'detail'>('detail')
const selectedVersion = ref<number>()
const online = ref(navigator.onLine)
const running = ref(false)
const notice = ref('')
const reason = ref('')
const dialog = ref<'dispute' | 'review'>()
const dialogError = ref('')
const confirmTrigger = ref<HTMLButtonElement>()
const disputeTrigger = ref<HTMLButtonElement>()
let opener: HTMLElement | undefined
let navigating = false
const pendingDispute = computed(() => {
  const current = data.value
  const latest = current?.dispute_history?.[0]
  if (!current || !latest || latest.next_version != null) return
  if (current.current_submission?.status === 'DISPUTED' && latest.version === current.current_submission.version) return latest
  if (!latest.version && !current.version && 'disputed_reason' in current && current.disputed_reason) return latest
})
const needsDisputeReview = computed(() => Boolean(data.value?.can_submit && pendingDispute.value))
const availableSources = computed(() => new Set(allLines.value.map(row => row.source_key)))
function openDialog(mode: 'dispute' | 'review') {
  if (blocked.value || dialog.value) return
  opener = mode === 'review' ? confirmTrigger.value : disputeTrigger.value
  navigating = false
  dialogError.value = ''
  dialog.value = mode
}
function restoreDialogFocus(event: Event) {
  event.preventDefault()
  if (!navigating && opener?.isConnected) opener.focus()
  opener = undefined
}
function requestConfirmation() {
  if (needsDisputeReview.value) openDialog('review')
  else void act(data.value?.can_confirm ? 'confirm' : 'submit')
}
function sendDialog(text: string, keys: string[]) {
  if (dialog.value === 'dispute') void act('dispute', text, keys)
  else if (dialog.value === 'review' && pendingDispute.value) void act('submit', text)
}
const showReopen = ref(false)
const canReopen = computed(() => !props.supplier && data.value && 'can_reopen' in data.value && !!data.value.can_reopen)
const reopened = computed(() => data.value && 'reopened_reason' in data.value && data.value.reopened_reason)
const filtered = computed(() => !!(customerKey.value || props.search.trim()))
const blocked = computed(() => running.value || busy.value || !online.value || props.readOnly || filtered.value)
let command: { signature: string; requestId: string } | undefined
function connectivity() { online.value = navigator.onLine }
onMounted(() => {
  window.addEventListener('online', connectivity)
  window.addEventListener('offline', connectivity)
})
onBeforeUnmount(() => {
  window.removeEventListener('online', connectivity)
  window.removeEventListener('offline', connectivity)
})
const minute = (value?: string) => value?.replace('T', ' ').slice(0, 16) || '—'
async function act(action: MonthlyAction, text = '', keys: string[] = []) {
  const current = data.value
  const allowed = action === 'reopen' ? canReopen.value && showReopen.value
    : action === 'submit' ? current?.can_submit : action === 'confirm' ? current?.can_confirm : current?.can_dispute
  if (!allowed || blocked.value || !current?.source_fingerprint || current.version === undefined) return
  const needsReason = action === 'dispute' || action === 'reopen'
  const note = action === 'dispute' ? text : action === 'reopen' ? reason.value.trim() : ''
  if (needsReason && Array.from(note).length < 4) return
  dialogError.value = ''
  const body = { factory_id: factory.value, period: period.value, currency: currency.value,
    expected_version: current.version, source_fingerprint: current.source_fingerprint, reason: note,
    ...(action === 'dispute' && keys.length ? { source_keys: keys } : {}),
    ...(action === 'submit' && text ? { review_note: text } : {}) }
  const token = generation
  const context = actionContext
  running.value = true
  notice.value = ''
  try {
    const signature = JSON.stringify([action, body])
    if (command?.signature !== signature) command = { signature, requestId: createRandomUuid() }
    await api.monthlyAction(action, { ...body, request_id: command.requestId }, props.supplier)
    if (token !== generation) return
    command = undefined
    reason.value = ''; dialog.value = undefined; showReopen.value = false
    const other = props.supplier ? '仓库' : '东康'
    notice.value = { submit: '本方已确认，等待' + other + '确认。', confirm: '双方已确认本版全月对账。', dispute: '已记录异议，请双方核实后重新确认。',
      reopen: '已重开本月对账，原确认版保留。请按实际交接日期补登退货，核完后双方重新确认。' }[action]
    await load()
  } catch (cause) {
    if (token !== generation) return
    notice.value = getApiErrorMessage(cause)
    dialogError.value = notice.value
    if ((cause as {response?: {status: number}})?.response?.status === 409) await load()
  } finally {
    if (context === actionContext) running.value = false
  }
}
async function exportExcel(scope: MonthlyExportScope) {
  if (!data.value?.can_export || !online.value || running.value || busy.value) return
  const token = generation
  running.value = true
  notice.value = ''
  try {
    const params = { factory_id: factory.value, period: period.value, currency: currency.value, scope,
      ...(scope === 'CONFIRMED' ? { version: selectedVersion.value } : {}),
      ...(scope === 'FILTERED' ? { customer_key: customerKey.value || undefined, search: props.search.trim() || undefined } : {}) }
    const blob = await api.monthlyExport(props.supplier, params)
    if (token !== generation) return
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    const label = scope === 'CONFIRMED' ? '已确认第' + selectedVersion.value + '版' : scope === 'FILTERED' ? '筛选明细' : '实时账本'
    link.download = [factoryName(factory.value), period.value, currency.value, label].join('-') + '.xlsx'
    link.click()
    window.setTimeout(() => URL.revokeObjectURL(url), 1000)
  } catch (cause) {
    if (token === generation) notice.value = getApiErrorMessage(cause)
  } finally {
    if (token === generation) running.value = false
  }
}

function clearCustomerSearch() {
  customerKey.value = ''
  emit('update:search', '')
}

function clearOverviewFilters() {
  clearCustomerSearch()
  period.value = formatBusinessDate(new Date().toISOString()).slice(0, 7)
  currency.value = 'CNY'
  if (props.supplier) factory.value = factories.value[0]?.factory_id ?? ''
}

async function load() {
  dialog.value = undefined
  if (showReopen.value) { showReopen.value = false; reason.value = '' }
  const token = ++generation
  const query = { factory: factory.value, period: period.value, currency: currency.value, supplier: props.supplier }
  data.value = null; error.value = ''; busy.value = false
  if (!query.factory) {
    error.value = query.supplier ? '暂无可对账的服务厂区。' : '请选择厂区后查看本月对账。'
    return
  }
  if (!/^\d{4}-(0[1-9]|1[0-2])$/.test(query.period)) { error.value = '请选择有效的对账月份。'; return }
  busy.value = true
  try {
    const read = query.supplier ? api.supplierMonthlyWorkspace : api.monthlyWorkspace
    const result = await read(query.factory, query.period, query.currency)
    if (token !== generation) return
    if (result.factory_id !== query.factory || result.period !== query.period || result.currency !== query.currency) {
      throw new Error('返回的对账数据与当前厂区、月份或币种不一致，请刷新重试。')
    }
    if (!result.customers?.some(customer => customer.key === customerKey.value)) customerKey.value = ''
    data.value = result
    const back = props.returnContext
    if (back) {
      customerKey.value = result.customers?.some(c => c.key === back.customerKey) ? back.customerKey : ''
      emit('return-restored')
      void locateLine(back.sourceKey, true)
    }
    if (!result.confirmed_versions?.includes(selectedVersion.value ?? -1)) selectedVersion.value = result.latest_confirmed?.version
  } catch (cause) {
    if (token === generation) error.value = getApiErrorMessage(cause)
  } finally {
    if (token === generation) busy.value = false
  }
}

const customer = computed(() => data.value?.customers?.find(item => item.key === customerKey.value))
const allLines = computed(() => data.value?.lines ?? [])
const customerLines = computed(() => allLines.value.filter(row => !customerKey.value || row.customer_key === customerKey.value))
const lines = computed(() => {
  const query = props.search.trim().toLowerCase()
  return query ? customerLines.value.filter(row => [row.document_no, row.item_no, row.customer_name, row.contract_no]
    .some(value => value?.toLowerCase().includes(query))) : customerLines.value
})
const issueText = (value: string) => value.replace('，不能完成月结确认', '').replace('，不能提交核对', '')
const rowIssues = (row: MonthlySettlementLine) => row.issues?.length ? row.issues.map(issueText) : row.amount === null
  ? [row.kind === 'RETURN' ? '退货贷项待核实' : '单价待核实'] : []
const issueRows = computed(() => lines.value.filter(row => rowIssues(row).length))
const globalIssues = computed(() => {
  const current = data.value
  if (!current || customer.value) return []
  return (current.global_issues ?? ('blockers' in current ? (current.blockers as string[]) : [])).map(issueText)
})
const historyPanel = ref<HTMLDetailsElement>()
function openHistory() {
  const panel = historyPanel.value
  if (!panel) return
  panel.open = true
  panel.querySelector('summary')?.focus()
  panel.scrollIntoView?.({ block: 'start' })
}
const detailTable = ref<HTMLElement>()
async function locateLine(key?: string, returning = false) {
  const token = generation
  navigating = true
  dialog.value = undefined
  view.value = 'detail'
  if (!returning && filtered.value && (!key || !lines.value.some(item => item.source_key === key))) clearCustomerSearch()
  await nextTick()
  if (token !== generation || !detailTable.value) return
  const row = key && Array.from(detailTable.value.querySelectorAll<HTMLElement>('tr[data-source-key]'))
    .find(el => el.dataset.sourceKey === key)
  if (key && !row) notice.value = '原行已变化或不在当前筛选范围，请核对本月明细。'
  const target = row ? (returning && row.querySelector<HTMLElement>('[data-source-button]')) || row : detailTable.value
  target.focus({ preventScroll: true })
  target.scrollIntoView?.({ block: 'center', inline: 'nearest' })
}
async function locateIssue() {
  view.value = 'detail'
  await nextTick()
  const row = detailTable.value?.querySelector<HTMLElement>('tr[data-issue]')
  row?.focus({ preventScroll: true })
  row?.scrollIntoView({ block: 'center' })
}
function priceLineId(row: MonthlySettlementLine) {
  if (props.supplier || !data.value?.can_review_prices || row.kind !== 'RECEIPT') return ''
  if (row.amount !== null && !(Number(row.unit_price) > 0)) return ''
  return row.source_key.startsWith('RECEIPT:') ? row.source_key.slice(8) : ''
}
const confirmationStatus = computed(() => {
  const current = data.value
  if (!current) return ''
  const pending = current.current_submission
  if (pending) {
    const vendorFirst = pending.first_party === 'SUPPLIER'
    if (pending.status === 'DISPUTED') return (vendorFirst ? '仓库' : '东康') + '有异议，双方待重新确认'
    if (pending.source_fingerprint !== current.source_fingerprint) return '凭证有变，双方待重新确认'
    return vendorFirst ? '东康已确认，待仓库确认' : '仓库已确认，待东康确认'
  }
  if (current.detail_changed || reopened.value || (current.latest_confirmed && 'status' in current && current.status === 'OPEN')) return '待重新核对'
  if (current.latest_confirmed) return '双方已确认'
  return '双方待确认'
})
// A replacement version may have only one signature, or be disputed again.
function disputeResult(version: number | null) {
  const current = data.value
  if (!version || !current) return ''
  if (current.confirmed_versions?.includes(version) || current.latest_confirmed?.version === version) {
    return '双方已重新确认'
  }
  if (current.dispute_history?.some(record => record.version === version)) return '再次提出异议'
  if (current.current_submission?.version === version) return confirmationStatus.value
  return '未完成双方确认'
}
const visibleCounts = computed(() => ({
  receipt: lines.value.filter(row => row.kind === 'RECEIPT').length,
  returns: lines.value.filter(row => row.kind === 'RETURN').length,
  refund: lines.value.filter(row => row.kind === 'RETURN_REFUND').length,
}))
const format = (value: string | null) => value === null ? '待核价' : Number(value).toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
const formatUnitPrice = (value: string) => Number(value).toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 6 })
const currencyName = (code: string) => ({ CNY: '人民币', HKD: '港币', USD: '美元' } as Record<string, string>)[code] || code
const factoryName = (id: string) => factoryContexts.find(item => item.id === id)?.shortName ?? id
const kindLabel = (kind: string) => kind === 'RETURN' ? '退货' : kind === 'RETURN_REFUND' ? '退款' : '送货'
const signedQuantity = (row: MonthlySettlementLine) => row.kind === 'RETURN_REFUND' ? '—'
  : (row.kind === 'RETURN' ? '−' : '') + Number(row.quantity).toLocaleString('zh-CN', { maximumFractionDigits: 4 }) + (row.unit ? ' ' + row.unit : '')
const signedAmount = (row: MonthlySettlementLine) => (row.kind === 'RETURN' && Number(row.amount) > 0 ? '−' : '') + format(row.amount)

const references = computed(() => {
  const current = data.value
  const reference = props.moneyReference
  if (current?.currency !== 'CNY' || !reference) return null
  const { inbound, returns, net } = current.totals
  return {
    inbound: inbound === null ? '' : reference(inbound, current.currency),
    returns: returns === null ? '' : reference(returns, current.currency),
    net: net === null ? '' : reference(net, current.currency),
  }
})
function quantityByUnit(rows: MonthlySettlementLine[]) {
  const byUnit = new Map<string, number>()
  for (const row of rows) byUnit.set(row.unit || '', (byUnit.get(row.unit || '') ?? 0) + Number(row.quantity || 0))
  return [...byUnit].filter(([, value]) => value !== 0).map(([unit, value]) => value.toLocaleString('zh-CN', { maximumFractionDigits: 4 }) + (unit ? ' ' + unit : '')).join(' / ') || '0'
}
const receiptLines = computed(() => allLines.value.filter(row => row.kind === 'RECEIPT'))
function cents(value: string) {
  const [whole, fraction = ''] = value.replace(/^[+-]/, '').split('.')
  const amount = BigInt(whole || '0') * 100n + BigInt(fraction.padEnd(2, '0').slice(0, 2))
  return value.startsWith('-') ? -amount : amount
}
function decimalAmount(value: bigint) {
  const absolute = value < 0n ? -value : value
  return (value < 0n ? '-' : '') + String(absolute / 100n) + '.' + String(absolute % 100n).padStart(2, '0')
}
function groupedLines(by: 'customer' | 'paper') {
  const groups = new Map<string, MonthlySettlementLine[]>()
  for (const row of lines.value) {
    const key = by === 'customer' ? row.customer_key || row.customer_name || '' : row.packaging_type || '纸品类型待补'
    if (!groups.has(key)) groups.set(key, [])
    groups.get(key)!.push(row)
  }
  return [...groups].map(([key, rows]) => ({ key, name: by === 'customer' ? rows[0].customer_name || '未填写客户' : key,
    count: rows.length, quantity: quantityByUnit(rows.filter(r => r.kind === 'RECEIPT')),
    amount: rows.some(row => row.amount === null) ? null : decimalAmount(rows.reduce((net, row) =>
      net + (row.kind === 'RETURN' ? -1n : 1n) * cents(row.amount!), 0n)) }))
}
const byCustomer = computed(() => groupedLines('customer'))
const byPackaging = computed(() => groupedLines('paper'))
const netCredit = computed(() => {
  const totals = data.value?.totals
  return totals && totals.returns !== null && totals.refunds !== null ? decimalAmount(cents(totals.returns) - cents(totals.refunds)) : null
})

const sourceRow = shallowRef<MonthlySettlementLine | null>(null)
const delivery = shallowRef<UnifiedDelivery | null>(null)
const sourceLoading = ref(false), sourceError = ref('')
let sourceOpener: HTMLElement | null = null
let sourceController = new AbortController()
const customerSelect = ref<HTMLSelectElement | null>(null)
const sourceAction = (row: MonthlySettlementLine) => row.reference?.kind === 'RECEIPT' ? '打开原收料单'
  : row.reference?.kind === 'DELIVERY' ? '打开原送货单' : row.kind === 'RETURN_REFUND' ? '查看原退款凭证' : '打开原退货单'

function clearSource() {
  sourceController.abort()
  sourceRow.value = null; delivery.value = null; sourceLoading.value = false; sourceError.value = ''
}
async function openSource(row: MonthlySettlementLine, event: Event) {
  const reference = row.reference
  if (!reference || !factory.value) return
  sourceController.abort()
  sourceController = new AbortController()
  const signal = sourceController.signal, sourceFactory = factory.value
  if (reference.kind === 'RECEIPT') {
    if (!props.supplier) emit('open-receipt', sourceFactory, reference.id, signal)
    return
  }
  if (reference.kind === 'RETURN') {
    emit('open-return', sourceFactory, reference.id, reference.refund_id, {
      sourceKey: row.source_key, customerKey: customerKey.value, search: props.search,
    })
    return
  }
  if (!props.supplier) return
  sourceOpener = event.currentTarget as HTMLElement
  sourceRow.value = row
  sourceLoading.value = true; sourceError.value = ''; delivery.value = null
  try {
    const original = await cartonUnifiedDeliveriesApi.supplierDetail(sourceFactory, reference.id, signal)
    if (signal.aborted) return
    if (original.id !== reference.id || original.factory_id !== sourceFactory) throw new Error('返回的原送货单与当前厂区或凭证不符。')
    delivery.value = original
  } catch (cause) {
    if (!signal.aborted) sourceError.value = getApiErrorMessage(cause)
  } finally {
    if (!signal.aborted) sourceLoading.value = false
  }
}
function restoreSourceFocus(event: Event) {
  const target = sourceOpener?.isConnected ? sourceOpener : customerSelect.value
  if (target?.isConnected) { event.preventDefault(); target.focus() }
  sourceOpener = null
}
watch([factory, () => props.viewerKey, () => props.supplier], () => { customerKey.value = '' }, { flush: 'sync' })
watch([factory, period, currency, () => props.viewerKey, () => props.supplier], () => {
  clearSource()
  view.value = 'detail'
  actionContext++; running.value = false; command = undefined; reason.value = ''; dialog.value = undefined
  selectedVersion.value = undefined; notice.value = ''
  void load()
}, { immediate: true, flush: 'sync' })
watch(customerKey, () => { if (!sourceRow.value) sourceController.abort() }, { flush: 'sync' })
watch(() => props.refreshKey, () => { void load() })
onBeforeUnmount(() => { generation++; sourceController.abort() })
</script>

<template>
  <section class="min-w-0 rounded-xl border border-slate-200 bg-white shadow-sm" :aria-label="supplier ? '供应商本月对账' : '本月对账'">
    <CartonFilterBar class="rounded-t-xl" label="本月对账筛选">
      <label v-if="supplier && factories.length > 1">厂区<select v-model="factory" aria-label="供应商对账厂区"><option v-for="item in factories" :key="item.factory_id" :value="item.factory_id">{{ factoryName(item.factory_id) }}</option></select></label>
      <label>对账月份<input v-model="period" :aria-label="supplier ? '供应商对账月份' : '本月对账月份'" type="month"></label>
      <label>原账币种<select v-model="currency" :aria-label="supplier ? '供应商对账币种' : '本月对账币种'"><option value="CNY">人民币</option><option value="HKD">港币</option><option value="USD">美元</option></select></label>
      <label>客户<select ref="customerSelect" v-model="customerKey" aria-label="本月对账客户" :disabled="!data || busy"><option value="">全部客户</option><option v-for="item in data?.customers" :key="item.key" :value="item.key">{{ item.name }}</option></select></label>
      <template #actions>
        <button type="button" :disabled="busy" @click="clearOverviewFilters">清空筛选</button>
        <button type="button" :disabled="busy || running" @click="load">刷新</button>
        <button v-if="data?.can_export" type="button" :disabled="running || busy || !online" @click="exportExcel(filtered ? 'FILTERED' : 'LIVE')">{{ filtered ? '导出筛选明细 Excel' : '导出实时账本 Excel' }}</button>
      </template>
    </CartonFilterBar>

    <p v-if="error" role="alert" class="rounded-xl border border-red-200 bg-red-50 p-3 text-xs text-red-700">{{ error }}</p>
    <p v-if="notice" role="status" class="rounded-lg border bg-white px-4 py-2 text-sm">{{ notice }}</p>
    <p v-if="busy" role="status" class="rounded-xl border bg-white p-6 text-center text-xs text-slate-500">正在汇总 {{ period }} · {{ currencyName(currency) }} 的收料与退货…</p>

    <template v-else-if="data">
      <section aria-label="本月确认记录" class="space-y-2 border-y border-teal-100 bg-teal-50/40 px-4 py-3 text-xs">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div class="flex flex-wrap items-baseline gap-x-3 gap-y-1">
            <h2 class="font-semibold text-slate-800">全月对账确认</h2>
            <strong :class="data.detail_changed || data.current_submission?.status === 'DISPUTED' ? 'text-amber-800' : 'text-teal-800'">{{ confirmationStatus }}</strong>
            <span v-if="data.current_submission">第 {{ data.current_submission.version }} 版 · 截至 {{ minute(data.current_submission.as_of) }}</span>
            <span v-else-if="data.latest_confirmed && !data.detail_changed">第 {{ data.latest_confirmed.version }} 版 · {{ minute(data.latest_confirmed.confirmed_at) }}</span>
            <span class="text-slate-600">{{ period }} 全厂应结 <b class="tabular-nums text-slate-900">{{ format(data.totals.net) }} {{ currencyName(currency) }}</b></span>
          </div>
          <div class="flex flex-wrap items-center gap-2">
            <button v-if="canReopen" type="button" class="carton-workspace-button" :disabled="blocked"
              :aria-expanded="showReopen" @click="showReopen = !showReopen; reason = ''">{{ showReopen ? '取消重开' : '重开本月对账' }}</button>
            <button v-if="data.can_submit || data.can_confirm" ref="confirmTrigger" class="carton-workspace-button carton-button-primary" type="button" :disabled="blocked || showReopen || !!dialog" :aria-haspopup="needsDisputeReview ? 'dialog' : undefined" @click="requestConfirmation">{{ needsDisputeReview ? '查看异议并核对' : '确认全月对账' }}</button>
            <button v-if="data.can_dispute" ref="disputeTrigger" class="carton-workspace-button" type="button" :disabled="blocked" aria-haspopup="dialog" @click="openDialog('dispute')">提出异议</button>
          </div>
        </div>
        <p v-if="data.same_signer" class="text-amber-800">此账号已代表另一方确认。请由本方另一位有权限的人员核对。</p>
        <p v-else-if="data.can_submit && !pendingDispute" class="text-slate-600">系统按验收和退货凭证自动汇总。仓库和东康都可先确认，双方确认同一版后留档。</p>
        <p v-else-if="data.can_confirm" class="text-slate-600">请核实本版全厂金额和明细，有出入可直接沟通，也可提出异议。</p>
        <p v-if="reopened" class="break-words text-amber-800">重开原因 · {{ reopened }}</p>
        <div v-if="canReopen && showReopen" class="space-y-2 rounded-lg border border-amber-200 bg-amber-50 p-3 text-amber-950">
          <p>将重开{{ factoryName(factory) }} {{ period }} 全厂{{ currencyName(currency) }}对账。原确认版保留，库存锁账不变。补登退货后双方需重新确认。</p>
          <label class="block">重开原因（至少四字）<textarea v-model="reason" maxlength="2000" :disabled="running" class="mt-1 block w-full rounded border bg-white p-2" /></label>
          <button type="button" class="carton-workspace-button" :disabled="blocked || reason.trim().length < 4" @click="act('reopen')">确认重开</button>
        </div>
        <div v-if="pendingDispute" class="flex min-w-0 items-center gap-2 text-amber-900">
          <p class="min-w-0 flex-1 truncate">待核对异议 · {{ pendingDispute.reason }}</p>
          <button class="shrink-0 font-semibold underline underline-offset-2" type="button" @click="openHistory">查看记录</button>
        </div>
        <p v-else-if="data.current_submission?.disputed_reason" class="break-words text-amber-800">异议原因 · {{ data.current_submission.disputed_reason }}</p>
        <p v-if="data.current_submission && data.current_submission.source_fingerprint !== data.source_fingerprint" class="text-amber-800">凭证变更前的确认不再有效。请按新金额和明细重新核对。</p>
        <p v-if="data.latest_confirmed && data.detail_changed" class="font-semibold text-amber-800">原依据已变化（明细有变动） · 净额差 {{ data.snapshot_net_diff ?? '待核价' }}</p>
        <div v-if="filtered" class="flex flex-wrap items-center gap-2 text-xs text-amber-800">
          <p>确认对象为全厂整月，请先清空客户/搜索筛选。</p>
          <button class="carton-workspace-button" type="button" @click="clearCustomerSearch">清空客户/搜索</button>
        </div>
        <p v-if="!online || readOnly" class="text-xs text-amber-800">当前只读，恢复连接后可办理确认。</p>
        <p v-else-if="data.read_only" class="text-xs text-slate-600">{{ data.can_review_prices ? '当前账号可核对价格及查阅月账，无全月签认权限。' : '当前账号只读，可查阅全月对账记录。' }}</p>
        <CartonDisputeDialog v-if="dialog" :context="[factoryName(factory), period, currencyName(currency)].join(' · ')"
          :rows="allLines" :available="availableSources" :currency="currency" :busy="running" :blocked="blocked" :error="dialogError"
          :review="dialog === 'review' ? pendingDispute : undefined" @restore="restoreDialogFocus" @close="dialog = undefined"
          @locate="locateLine" @send="sendDialog" />
      </section>
      <div class="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-slate-200 px-4 py-3">
        <div class="flex flex-wrap items-baseline gap-x-3 gap-y-1">
          <h2 class="text-sm font-bold text-slate-900">{{ data.supplier_name }} · {{ factoryName(factory) }}</h2>
          <span class="text-xs text-slate-600">{{ visibleCounts.receipt }} 行送货 · {{ visibleCounts.returns }} 笔退货 · {{ visibleCounts.refund }} 笔退款</span>
        </div>
        <button v-if="issueRows.length" type="button" class="text-xs font-semibold text-amber-800 underline underline-offset-4"
          @click="locateIssue">待核对 {{ issueRows.length }} 行</button>
        <div class="ml-auto flex gap-1 rounded-lg bg-slate-100 p-1" aria-label="账本视图">
          <button type="button" class="monthly-action" :aria-pressed="view === 'detail'" @click="view = 'detail'">逐笔明细</button>
          <button type="button" class="monthly-action" :aria-pressed="view === 'summary'" @click="view = 'summary'">汇总表</button>
        </div>
      </div>
      <div v-if="globalIssues.length" role="status" class="space-y-1 bg-amber-50 px-4 py-2 text-xs text-amber-900">
        <p v-for="issue in globalIssues" :key="issue">全厂提示 · {{ issue }}</p>
        <p>按单号打开原凭证核对，处理后刷新本月对账。</p>
      </div>
      <p v-else-if="customer && data.global_issues?.length" class="bg-amber-50 px-4 py-2 text-xs text-amber-900">全厂另有凭证待核实，请清空客户筛选查看。</p>
      <article v-if="view === 'detail'" ref="detailTable" tabindex="-1" class="min-w-0" :aria-label="supplier ? '供应商本月对账明细' : '本月对账明细'">
        <div class="ledger-scroll carton-table-wrap"><table class="w-full text-left text-xs carton-table-fit" aria-label="本月对账明细表">
          <thead class="bg-slate-50 text-[11px] font-semibold text-slate-600"><tr><th class="px-3 py-2">类型</th><th class="px-3 py-2">单号</th><th class="px-3 py-2">验收/交接日</th><th class="px-3 py-2">客户</th><th class="px-3 py-2">货号 / 纸品</th><th class="px-3 py-2 text-right">数量</th><th class="px-3 py-2 text-right">结算单价</th><th class="px-3 py-2 text-right">结算金额</th><th class="px-3 py-2">操作</th></tr></thead>
          <tbody class="divide-y divide-slate-100">
            <tr v-for="row in lines" :key="row.source_key" :data-issue="rowIssues(row).length ? '' : undefined"
              :data-source-key="row.source_key" tabindex="-1"
              :class="rowIssues(row).length ? 'bg-amber-50/60' : row.kind === 'RETURN' ? 'bg-rose-50/40' : ''">
              <td data-label="类型" class="px-3 py-2"><span class="rounded px-1.5 py-0.5 text-[10px] font-bold" :class="row.kind === 'RECEIPT' ? 'bg-teal-50 text-teal-800' : 'bg-rose-50 text-rose-700'">{{ kindLabel(row.kind) }}</span></td>
              <td data-label="单号" class="px-3 py-2">
                <span class="font-mono">{{ row.document_no || '无单号' }}</span>
                <p v-if="rowIssues(row).length" class="mt-1 max-w-64 text-xs font-medium text-amber-800">{{ rowIssues(row).join(' · ') }}</p>
              </td>
              <td data-label="验收/交接日" class="px-3 py-2">{{ row.acceptance_date || '待核实' }}</td>
              <td data-label="客户" class="px-3 py-2">{{ row.customer_name || '—' }}</td>
              <td data-label="货号 / 纸品" class="px-3 py-2">{{ row.item_no || '—' }}<span class="text-slate-500"> · {{ row.packaging_type || '纸品待补' }}</span></td>
              <td data-label="数量" class="px-3 py-2 text-right tabular-nums">{{ signedQuantity(row) }}</td>
              <td data-label="结算单价" class="px-3 py-2 text-right tabular-nums">
                {{ row.unit_price === null ? '—' : formatUnitPrice(row.unit_price) }}
                <p v-if="row.supplier_original_price" class="mt-1 text-[11px] text-slate-500">
                  供应商原价 {{ row.supplier_original_price.unit_price === null ? '未提供' : formatUnitPrice(row.supplier_original_price.unit_price) }}
                </p>
              </td>
              <td data-label="结算金额" class="px-3 py-2 text-right tabular-nums">
                <span class="font-semibold" :class="row.amount === null ? 'text-amber-800' : ''">{{ signedAmount(row) }}</span>
                <p v-if="row.supplier_original_price && row.supplier_original_price.reference_amount !== null" class="mt-1 text-[11px] text-slate-500">
                  原价参考 {{ format(row.supplier_original_price.reference_amount) }}
                </p>
              </td>
              <td data-label="操作" class="px-3 py-2">
                <div class="flex flex-wrap items-center gap-2">
                  <button v-if="priceLineId(row)" type="button" class="issue-action" :disabled="readOnly || !online || running"
                    @click="emit('open-price', priceLineId(row))">核价 / 改价</button>
                  <button v-if="row.reference" type="button" class="issue-action"
                    data-source-button @click="openSource(row, $event)">{{ sourceAction(row) }}</button>
                  <span v-else class="text-slate-500">{{ supplier ? '请联系仓库核对原凭证' : '原凭证待定位' }}</span>
                </div>
              </td>
            </tr>
            <tr v-if="!lines.length"><td colspan="9" class="px-4 py-8 text-center text-xs text-slate-500">{{ filtered ? '未找到匹配的对账明细' : '本月暂无已验收送货、退货或退款明细' }}</td></tr>
          </tbody>
        </table></div>
      </article>
      <div v-if="view === 'summary'" class="grid gap-4 p-4 xl:grid-cols-2">
        <article v-for="group in [{ label: '按客户汇总', rows: byCustomer }, { label: '按纸品类型汇总', rows: byPackaging }]" :key="group.label" class="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
          <div class="border-b border-slate-100 px-4 py-3"><h2 class="font-bold text-slate-950">{{ group.label }}</h2></div>
          <table class="w-full text-left text-xs"><thead class="bg-slate-50 text-[10px] font-bold text-slate-500"><tr><th class="px-4 py-2">分类</th><th class="px-4 py-2">行数</th><th class="px-4 py-2">验收数量</th><th class="px-4 py-2 text-right">应结净额</th></tr></thead><tbody class="divide-y divide-slate-100">
            <tr v-for="row in group.rows" :key="row.key"><td class="break-words px-4 py-2 font-semibold">{{ row.name }}</td><td class="px-4 py-2 tabular-nums">{{ row.count }}</td><td class="px-4 py-2 tabular-nums">{{ row.quantity }}</td><td class="px-4 py-2 text-right tabular-nums">{{ format(row.amount) }}</td></tr>
            <tr v-if="!group.rows.length"><td colspan="4" class="px-4 py-4 text-slate-500">当前范围没有对账明细</td></tr>
          </tbody></table>
        </article>
      </div>
      <section v-if="customer" aria-label="所选客户小计" class="space-y-2 border-t border-slate-200 px-4 py-3 text-xs">
        <h2 class="break-words text-sm font-bold">{{ customer.name }} · 客户小计（{{ currencyName(data.currency) }}）</h2>
        <div class="flex flex-wrap gap-x-6 gap-y-2 tabular-nums">
          <span>已验收送货 <b>{{ format(customer.totals.inbound) }}</b></span>
          <span>退货贷项 <b>{{ format(customer.totals.returns) }}</b></span>
          <span>已核实退款 <b>{{ format(customer.totals.refunds) }}</b></span>
          <span :class="customer.totals.net === null ? 'text-amber-800' : 'text-teal-800'">应结 <b>{{ format(customer.totals.net) }}</b></span>
        </div>
        <p v-if="customer.totals.pending_price_lines" class="tabular-nums text-amber-800">
          <span>已核实净额小计 {{ customer.totals.verified_net == null ? '暂无已核实金额' : format(customer.totals.verified_net) }} · </span>待核价 {{ customer.totals.pending_price_lines }} 行
        </p>
      </section>
      <section aria-label="本厂东康总额" class="flex flex-wrap items-center gap-x-6 gap-y-2 border-t border-slate-200 bg-teal-50/60 px-4 py-3 text-xs tabular-nums">
        <div>
          <strong class="text-slate-800">全厂合计 · {{ data.period }}</strong>
          <p v-if="receiptLines.length" class="mt-1 text-slate-600">{{ data.totals.documents }} 张送货单 · {{ data.totals.receipt_lines }} 行 · {{ quantityByUnit(receiptLines) }}</p>
        </div>
        <div class="flex flex-wrap items-baseline gap-x-3 gap-y-1 text-slate-600">
          <span>本月已验收送货 <b class="text-slate-900">{{ format(data.totals.inbound) }}</b></span>
          <span>− 退货贷项 <b class="text-slate-900">{{ format(data.totals.returns) }}</b></span>
          <span>＋ 本月已核实现金退款 <b class="text-slate-900">{{ format(data.totals.refunds) }}</b></span>
        </div>
        <div class="ml-auto text-right">
          <span>本月应结净额</span>
          <strong class="ml-2 text-lg text-teal-800">{{ format(data.totals.net) }} {{ currencyName(data.currency) }}</strong>
          <p v-if="references?.net" class="text-slate-600">{{ references.net }}</p>
          <p v-if="data.totals.pending_price_lines" class="mt-1 text-xs tabular-nums text-amber-800">
            <span>已核实净额小计 {{ data.totals.verified_net == null ? '暂无已核实金额' : format(data.totals.verified_net) }} · </span>待核价 {{ data.totals.pending_price_lines }} 行
          </p>
        </div>
      </section>
      <details v-if="data.latest_confirmed || data.confirmed_versions?.length" class="border-t border-slate-100 px-4 py-3 text-xs">
        <summary class="cursor-pointer font-semibold text-teal-800">历史确认记录</summary>
        <div class="mt-2 flex flex-wrap items-center gap-2">
          <span v-if="data.latest_confirmed" class="mr-auto">最近已确认版 · 第 {{ data.latest_confirmed.version }} 版 · {{ format(data.latest_confirmed.totals.net) }} {{ currencyName(currency) }} · {{ minute(data.latest_confirmed.confirmed_at) }} · {{ data.latest_confirmed.confirmed_by }}</span>
          <template v-if="data.can_export && data.confirmed_versions?.length"><label class="text-xs">确认版次 <select v-model="selectedVersion" class="h-9 rounded-lg border border-slate-200 bg-white px-3 text-xs font-semibold text-slate-700"><option v-for="v in [...data.confirmed_versions].reverse()" :key="v" :value="v">第 {{ v }} 版</option></select></label>
            <button class="carton-workspace-button" type="button" :disabled="!online || running" @click="exportExcel('CONFIRMED')">导出已确认原版 Excel</button></template>
        </div>
      </details>
      <details v-if="data.dispute_history?.length" ref="historyPanel" class="border-t border-slate-100 px-4 py-3 text-xs">
        <summary class="cursor-pointer font-semibold text-teal-800">异议与更正记录（{{ data.dispute_history.length }}）</summary>
        <div class="divide-y divide-slate-200">
          <CartonDisputeRecord v-for="(record, index) in data.dispute_history" :key="record.version + '-' + index" class="py-4"
            :record="record" :result="disputeResult(record.next_version)" :available="availableSources" :currency="currency" @locate="locateLine" />
        </div>
      </details>
      <details class="border-t border-slate-100 px-4 py-3 text-xs text-slate-600">
        <summary class="cursor-pointer font-medium">对账说明与金额参考</summary>
        <p class="my-2">已退现金 {{ format(data.totals.refunds) }} · 净抵货款 {{ format(netCredit) }} {{ currencyName(currency) }}<span v-if="references?.inbound"> · 送货 {{ references.inbound }}</span><span v-if="references?.returns"> · 退货 {{ references.returns }}</span></p>
        <p class="mb-1">金额按原币，退货贷项为扣减，现金退款为正项。原价参考按有效验收数量计算。</p>
        <p class="text-xs leading-relaxed text-slate-600">有效收料按实际验收日归月，已冲销收料排除。已确认退货贷项和现金退款按各自凭证归月。实时账本随凭据重算，已确认原版保留签认时的金额和逐行依据。</p>
      </details>
    </template>

    <details v-if="!supplier && currency === 'CNY' && factory" :key="JSON.stringify([factory, period, currency, viewerKey])"
      class="border-t border-slate-100 text-xs text-slate-600">
      <summary class="cursor-pointer px-4 py-3 font-medium">历史 Excel 核对（可选）</summary>
      <CartonDongkangCompare :ledger="data" :factory-name="factoryName(factory)" :disabled="busy || running || readOnly || !online"
        @reload="load" @receipt="openSource" />
    </details>
    <CartonOrderDetailDialog v-if="sourceRow?.reference" :title="sourceAction(sourceRow) + ' · ' + (sourceRow.document_no || '原凭证')" description="本月对账来源" close-label="关闭原凭证" @close="clearSource" @close-auto-focus="restoreSourceFocus">
      <p v-if="sourceLoading" role="status" class="text-xs text-slate-500">正在读取原送货单…</p>
      <p v-else-if="sourceError" role="alert" class="rounded-lg bg-red-50 p-3 text-xs text-red-700">{{ sourceError }}</p>
      <CartonUnifiedDeliveryNotes v-else-if="delivery" :group="delivery" supplier :viewer-key="viewerKey" />
    </CartonOrderDetailDialog>
  </section>
</template>

<style scoped>
.issue-action { display: inline-flex; align-items: center; justify-content: center; height: 2rem; width: 6.25rem; max-width: 100%; border: 1px solid var(--color-slate-200); border-radius: .375rem; background: white; font-size: .75rem; font-weight: 600; color: var(--color-teal-800); white-space: nowrap; }
.issue-action:hover:enabled { border-color: var(--color-teal-300); background: var(--color-teal-50); }
.issue-action:disabled { opacity: .4; }
.monthly-action { height: 2rem; min-width: 5.25rem; padding-inline: .75rem; border-radius: .375rem; font-size: .75rem; font-weight: 600; color: var(--color-slate-600); }
.monthly-action[aria-pressed="true"] { background: white; color: var(--color-teal-800); box-shadow: 0 1px 3px #0f172a1a; }
.ledger-scroll { overflow: auto; max-height: clamp(18rem, 46vh, 42rem); }
.ledger-scroll th { position: sticky; top: 0; background: var(--color-slate-50); }
.ledger-scroll td { overflow-wrap: anywhere; }
.ledger-scroll tr[data-source-key]:focus { outline: 2px solid var(--color-teal-700); outline-offset: -2px; background: var(--color-teal-50); }
@container (min-width: 901px) {
  .ledger-scroll th:first-child { width: 4.5rem; }
  .ledger-scroll th:last-child { width: 14.5rem; }
  .ledger-scroll th:nth-child(3) { width: 6.75rem; }
}
@media (max-width: 960px) { .ledger-scroll { max-height: none; } }
</style>
