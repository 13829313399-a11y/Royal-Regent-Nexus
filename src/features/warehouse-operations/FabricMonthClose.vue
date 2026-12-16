<script setup lang="ts">
import { vFabricStickyTable } from './fabricStickyTable'
import { fabricQuantity, fabricReference } from './fabricDisplay'
import { fabricRollStock } from './fabricRollIssue'
import { computed, inject, nextTick, ref, watch } from 'vue'
import { RouterLink, onBeforeRouteLeave, onBeforeRouteUpdate, useRoute, useRouter } from 'vue-router'
import { ArrowDownToLine, ArrowUpRight, Banknote, CalendarDays, ChevronDown, LockKeyhole, Settings2, UnlockKeyhole } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import WarehouseDetailDialog from '@/features/warehouse-foundation/WarehouseDetailDialog.vue'
import { BUSINESS_TIME_ZONE, formatBusinessDateTime } from '@/lib/dateTime'
import { getApiErrorMessage, getApiErrorMessageAsync } from '@/lib/http'
import { useAuthStore } from '@/stores/auth'
import {
  amountFields, fabricMonthCloseApi as api, type AffectedVoucher, type CloseRecord, type CloseTab,
  type CutoffCommand, type CutoffPreview, type MonthCommand, type MonthCloseQuery, type MonthCloseResult, type LockFigures, type MonthSettings, type Statement,
} from '@/api/fabricMonthClose'
import { monthlySearchKey } from './inventorySearch'
import { warehouseRequestId } from './requestIdentity'
import { keepPendingMonthControl, readPendingMonthControl, type PendingFabricMonthControl } from './pendingFabricRequests'
import './fabric-month-close.css'

const route = useRoute(), router = useRouter(), auth = useAuthStore()
const headerSearch = inject(monthlySearchKey, undefined)
const labels = { opening: '上月结存', net_inbound: '本月净入库', outbound: '本月出库', adjustment: '本月调整', closing: '本月结存' }
const nav = { summary: '客户库存金额', status: '库存状态更新', supplier: '供应商数量明细', pending: '供应商待补', history: '版本与锁月记录' } as const
const actionLabels = { SETTINGS: '月结参数', LOCK: '锁月', UNLOCK: '解锁' } as const
const lookup = (key: string) => typeof route.query[key] === 'string' ? route.query[key] as string : ''
const month = computed(() => /^20\d{2}-(0[1-9]|1[0-2])$/.test(lookup('month')) ? lookup('month') : new Intl.DateTimeFormat('sv-SE', { timeZone: BUSINESS_TIME_ZONE }).format(new Date()).slice(0, 7))
const tab = computed<CloseTab>(() => lookup('close_tab') === 'customer' || lookup('close_tab') in nav ? lookup('close_tab') as CloseTab : 'summary')
const query = computed<MonthCloseQuery>(() => ({
  month: month.value, view: tab.value, page: Math.max(1, Number(lookup('page')) || 1),
  customer: lookup('customer') || undefined, currency: lookup('currency') || undefined,
  supplier: lookup('supplier') || undefined, from_date: lookup('from_date') || undefined, to_date: lookup('to_date') || undefined,
}))
function update(filters: Record<string, string | undefined>) {
  return router.replace({ path: route.path, query: { ...route.query, ...filters } })
}
function selectTab(view: CloseTab) {
  return update({ close_tab: view === 'summary' ? undefined : view, customer: undefined, currency: undefined, page: undefined })
}
function selectMonth(event: Event) {
  const value = (event.target as HTMLInputElement).value
  if (value) void update({ month: value, from_date: undefined, to_date: undefined, page: undefined })
}
const data = ref<MonthCloseResult>(), loading = ref(false), error = ref(''), notice = ref('')
const pricingGaps = computed(() => data.value?.pricing_gaps)
const gapTotals = computed(() => pricingGaps.value?.totals.map(row => fabricQuantity(row.quantity) + ' ' + row.unit).join('、'))
const gapsOpen = ref(false)
const gapsHeading = ref<HTMLElement>()
watch(month, () => { gapsOpen.value = false })
function showGaps() {
  gapsOpen.value = true
  void nextTick(() => gapsHeading.value?.focus())
}
const includePending = ref(false), exporting = ref(false)
type ExportRange = Pick<MonthCloseQuery, 'month' | 'supplier' | 'from_date' | 'to_date'>
const exportPlan = ref<{ range: ExportRange; pending: boolean }>()
const exportError = ref('')
const exportHeading = ref<HTMLElement>()
const exportDates = computed(() => {
  const range = exportPlan.value?.range
  if (!range) return
  const first = range.month + '-01'
  const last = new Date(Date.UTC(Number(range.month.slice(0, 4)), Number(range.month.slice(5)), 0)).toISOString().slice(0, 10)
  const start = range.from_date || first
  const end = range.to_date || last
  const customDates = start !== first || end !== last
  return { start, end, customDates, filtered: customDates || !!range.supplier }
})
const viewTitle = ref<HTMLElement>()
const periodExpanded = ref(false)
let pendingFocus = lookup('focus_voucher') || ''
let activeRead: AbortController | undefined
async function load() {
  activeRead?.abort()
  const controller = new AbortController()
  activeRead = controller
  loading.value = true
  error.value = ''
  try {
    const result = await api.read(query.value, controller.signal)
    if (!controller.signal.aborted) data.value = result
  } catch (cause) {
    if (!controller.signal.aborted) { error.value = getApiErrorMessage(cause); data.value = undefined }
  } finally {
    if (!controller.signal.aborted) {
      loading.value = false
      await nextTick()
      if (pendingFocus) {
        const anchor = pendingFocus === 'heading' ? null : document.getElementById('m6-voucher-' + pendingFocus)
        const target = anchor || viewTitle.value
        target?.focus()
        pendingFocus = ''
      }
    }
  }
}
watch([query, () => auth.currentUser?.id, () => auth.authorizationVersion], (_, __, onCleanup) => {
  void load()
  onCleanup(() => {
    activeRead?.abort()
    exportPlan.value = undefined
  })
}, { immediate: true })
const amount = new Intl.NumberFormat('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
const money = (value?: string) => value === undefined ? '—' : amount.format(Number(value))
const summary = computed(() => [...(data.value?.warehouse ?? []), ...(data.value?.summary ?? [])])
const listed = computed(() => ({ customer: data.value?.details, status: data.value?.status,
  supplier: data.value?.supplier, pending: data.value?.pending })[tab.value as 'customer' | 'status' | 'supplier' | 'pending'])
const supplierView = computed(() => tab.value === 'supplier' || tab.value === 'pending')
const filteredCustomers = computed({
  get: () => headerSearch?.active.value ? headerSearch.search.value : lookup('customer_search'),
  set: value => {
    if (headerSearch?.active.value) headerSearch.search.value = value
    else void update({ customer_search: value || undefined })
  },
})
const visibleSummary = computed(() => summary.value.filter(row => row.customer === '全仓'
  || row.customer.toLocaleLowerCase().includes(filteredCustomers.value.trim().toLocaleLowerCase())))
function openCustomer(row: Statement) {
  pendingFocus = 'heading'
  void update({ close_tab: 'customer', customer: row.customer === '全仓' ? undefined : row.customer, currency: row.currency, page: undefined, focus_voucher: undefined })
}
function voucher(raw: string, focus?: string) {
  const divider = raw.includes('?') ? '&' : '?'
  const back = router.resolve({ path: route.path, query: { ...route.query, focus_voucher: focus || undefined } }).fullPath
  return raw + divider + 'month_return=' + encodeURIComponent(back)
}
function openExport() {
  const { month, supplier, from_date, to_date } = query.value
  if (loading.value || exporting.value || data.value?.period.month !== month) return
  exportError.value = ''
  exportPlan.value = { range: { month, supplier, from_date, to_date }, pending: includePending.value }
}
function resetExportRange() {
  if (!exportPlan.value || exporting.value) return
  // Only this download changes. Leave the user's reconciliation filters in place.
  exportPlan.value.range = { month: exportPlan.value.range.month }
  exportError.value = ''
  void nextTick(() => exportHeading.value?.focus())
}
function closeExport() {
  if (!exporting.value) exportPlan.value = undefined
}
async function download() {
  const plan = exportPlan.value
  if (!plan || exporting.value) return
  exporting.value = true
  exportError.value = ''
  try {
    const zip = await api.export(plan.range, plan.pending)
    if (exportPlan.value !== plan) return
    const { month } = plan.range
    const url = URL.createObjectURL(zip)
    const anchor = document.createElement('a')
    anchor.href = url
    anchor.download = '布料仓 ' + month + ' 月底交账表.zip'
    anchor.click()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
    exportPlan.value = undefined
  } catch (cause) {
    const message = await getApiErrorMessageAsync(cause)
    if (exportPlan.value === plan) exportError.value = message
  } finally { exporting.value = false }
}

const dialog = ref<'cutoff' | 'lock' | 'unlock'>(), draft = ref<MonthSettings>()
const preview = ref<CutoffPreview>(), saving = ref(false), formError = ref(''), reason = ref('')
const frozenRevision = ref(0), frozenMonth = ref('')
const frozenReview = ref<MonthCloseResult['lock_review']>()
const refreshRequired = ref(false)

function displayCents(raw: bigint | string, currency: string) {
  const value = BigInt(raw)
  const magnitude = value < 0n ? -value : value
  const whole = (magnitude / 100n).toLocaleString('zh-CN')
  const cents = String(magnitude % 100n).padStart(2, '0')
  return (value < 0n ? '−' : '') + whole + '.' + cents + (currency === 'CNY' ? ' 元' : ' ' + currency)
}

function reviewChanges(before: LockFigures, after: LockFigures) {
  const changes: string[] = []
  for (const [key, label] of [['inbound', '入库'], ['outbound', '出库']] as const) {
    const delta = after[key] - before[key]
    if (delta > 0) changes.push('新增 ' + delta + ' 笔' + label)
    else if (delta < 0) changes.push(label + '记录减少 ' + -delta + ' 笔')
  }
  for (const currency of new Set([...Object.keys(before.closing_cents), ...Object.keys(after.closing_cents)])) {
    const delta = BigInt(after.closing_cents[currency] ?? '0') - BigInt(before.closing_cents[currency] ?? '0')
    if (delta) changes.push('已计价结存' + (delta > 0n ? '增加 ' : '减少 ') + displayCents(delta < 0n ? -delta : delta, currency))
  }
  return changes.length ? '核对期间' + changes.join('，') + '。' : '凭证或账期信息已变化，请核对原记录。'
}

async function refreshForLock() {
  if (saving.value || unresolved.value) return
  dialog.value = undefined
  refreshRequired.value = false
  pendingFocus = 'heading'
  notice.value = '本次未锁月。请核对最新结存和原凭证，再点击「锁定本月」。'
  if (month.value !== frozenMonth.value || tab.value !== 'summary') {
    await update({ month: frozenMonth.value, close_tab: undefined, customer: undefined, currency: undefined,
      page: undefined, from_date: undefined, to_date: undefined, supplier: undefined })
  } else await load()
}
const submission = ref<'ready' | 'unknown' | 'retry'>('ready')
const unresolved = computed(() => submission.value !== 'ready')
let pending: MonthCommand | CutoffCommand | undefined
let requestOwner: string | undefined
watch(() => auth.currentUser?.id, actor => {
  if (!actor) return
  if (requestOwner && requestOwner !== actor) {
    dialog.value = undefined
    pending = undefined
    submission.value = 'ready'
  }
  const saved = readPendingMonthControl(actor)
  if (!saved) return
  requestOwner = actor
  frozenReview.value = undefined
  refreshRequired.value = false
  pending = saved.command
  frozenMonth.value = pending.month
  frozenRevision.value = pending.expected_revision
  reason.value = pending.reason || ''
  preview.value = undefined
  draft.value = saved.action === 'cutoff' ? { ...saved.command } : undefined
  formError.value = '上次提交结果待核对。请先查询原请求是否已入账。'
  submission.value = 'unknown'
  dialog.value = saved.action
}, { immediate: true })

function canLeave() { return !dialog.value || (!saving.value && !unresolved.value) }
onBeforeRouteLeave(canLeave)
onBeforeRouteUpdate(canLeave)
function openDialog(action: 'cutoff' | 'lock' | 'unlock') {
  const period = data.value?.period
  if (!period || period.month !== month.value || loading.value || !auth.currentUser?.id) return
  if (action === 'lock' && pricingGaps.value?.count) {
    showGaps()
    return
  }
  frozenReview.value = action === 'lock' ? data.value?.lock_review : undefined
  refreshRequired.value = action === 'lock' && !frozenReview.value
  requestOwner = auth.currentUser.id
  frozenRevision.value = period.revision
  frozenMonth.value = period.month
  draft.value = { inbound_day: period.inbound_day, outbound_day: period.outbound_day,
    hkd_to_cny: period.hkd_to_cny ?? '', budget_amount: period.budget_amount ?? '', budget_currency: period.budget_currency }
  pending = undefined
  preview.value = undefined
  reason.value = ''
  formError.value = refreshRequired.value ? '当前页面缺少锁月核对信息，请刷新并重新核对。' : ''
  submission.value = 'ready'
  dialog.value = action
}
function closeDialog() {
  if (!saving.value && !unresolved.value) dialog.value = undefined
}
function parameters(): CutoffCommand {
  return { ...draft.value!, budget_amount: draft.value!.budget_amount || null, hkd_to_cny: draft.value!.hkd_to_cny || null,
    month: frozenMonth.value, expected_revision: frozenRevision.value, request_id: warehouseRequestId() }
}
async function checkCutoff() {
  if (saving.value) return
  formError.value = ''
  saving.value = true
  try {
    const command = parameters()
    preview.value = await api.preview(command)
    pending = { ...command, preview_token: preview.value.token }
  } catch (cause) { formError.value = getApiErrorMessage(cause) }
  finally { saving.value = false }
}
function clearPreview() {
  if (!saving.value && !unresolved.value) { preview.value = undefined; pending = undefined; formError.value = '' }
}
function uncertain(cause: unknown) {
  const status = (cause as { response?: { status?: number } }).response?.status
  return status === undefined || status === 408 || status >= 500
}
async function finish(action: NonNullable<typeof dialog.value>) {
  if (requestOwner) keepPendingMonthControl(requestOwner)
  submission.value = 'ready'
  dialog.value = undefined
  notice.value = action === 'cutoff' ? '版本已保存，账期和看板预算已更新。' : action === 'lock' ? '已锁定账期。' : '账期已解锁，原因已留档。'
  await load()
}
async function verify() {
  if (!dialog.value || !pending || saving.value || requestOwner !== auth.currentUser?.id) return
  saving.value = true
  formError.value = ''
  try {
    if ((await api.requestStatus(pending.request_id)).committed) {
      await finish(dialog.value)
    } else {
      submission.value = 'retry'
      formError.value = '暂未查到入账结果。可用原请求重试，已有记录时不会重复写入。'
    }
  } catch (cause) { formError.value = getApiErrorMessage(cause) }
  finally { saving.value = false }
}
async function save() {
  const action = dialog.value
  if (!action || saving.value || !requestOwner || requestOwner !== auth.currentUser?.id || submission.value === 'unknown') return
  if (action === 'cutoff' && (!pending || preview.value?.blocked)) return
  if (action === 'unlock' && !reason.value.trim()) return
  if (action === 'lock' && refreshRequired.value) return
  pending ??= { month: frozenMonth.value, expected_revision: frozenRevision.value,
    ...(action === 'lock' ? { review_token: frozenReview.value?.token } : {}),
    request_id: warehouseRequestId(), reason: reason.value.trim() }
  const original: PendingFabricMonthControl = action === 'cutoff'
    ? { action, command: pending as CutoffCommand } : { action, command: pending }
  keepPendingMonthControl(requestOwner, original)
  saving.value = true
  formError.value = ''
  try {
    await api.update(action, pending)
    await finish(action)
  } catch (cause) {
    submission.value = uncertain(cause) ? 'unknown' : 'ready'
    if (submission.value === 'ready') {
      keepPendingMonthControl(requestOwner)
      if (action !== 'cutoff' || !preview.value) pending = undefined
    }
    const response = (cause as { response?: { status?: number; data?: { detail?: { code?: string; message?: string; review?: LockFigures } } } }).response
    const detail = response?.data?.detail
    if (action === 'lock' && response?.status === 409) {
      refreshRequired.value = true
      if (detail?.code === 'FABRIC_MONTH_UNPRICED') {
        formError.value = detail.message || '本账期仍有未核价库存，请刷新后查看明细。'
        gapsOpen.value = true
        return
      }
      if (detail?.code === 'FABRIC_MONTH_CHANGED') {
        const changes = frozenReview.value && detail.review ? reviewChanges(frozenReview.value, detail.review) : ''
        formError.value = '月结数据已发生变化。' + changes + '本次未锁月，请刷新并重新核对。'
        return
      }
    }
    formError.value = submission.value === 'unknown' ? '保存结果待核对。请先查询原请求是否已入账。' : getApiErrorMessage(cause)
  } finally { saving.value = false }
}
function label(row: CloseRecord) { return row.kind_label || row.status || row.name || '' }
const voucherLabels: Record<string, string> = { RECEIPT: '入库', FABRIC_MANUAL_RECEIPT: '手工入库', ISSUE: '实发', CORRECTION: '冲销',
  SUPPLIER_RETURN: '退给供应商', SUPPLIER_REPLACEMENT: '换货补回', RETURN: '车间退料', STOCKTAKE: '盘点', TRANSFER: '调仓', SUB_ACTION: '委外',
  FABRIC_STOCK_POLICY: '库存状态 / 调价', FABRIC_RECEIPT_METADATA: '入库更正' }
function affectedText(row: AffectedVoucher) { return voucherLabels[row.kind] || row.kind }
</script>

<template>
  <section class="fabric-close" aria-label="月底交账">
    <header class="close-header">
      <div class="close-headline">
        <div class="close-mark"><Banknote :size="23" aria-hidden="true" /></div>
        <div><h2>月底交账</h2><p>核对客户结存、供应商数量和库存状态</p></div>
      </div>
      <div class="close-commands">
        <label>归属账期<input type="month" name="accounting_month" :value="month" @change="selectMonth" /></label>
        <Button :disabled="exporting || loading || !data" @click="openExport"><ArrowDownToLine :size="16" />{{ exporting ? '生成中…' : '导出交账套件' }}</Button>
        <label class="close-check"><input v-model="includePending" name="include_pending" type="checkbox" /> 附供应商待补明细</label>
      </div>
    </header>

    <div v-if="data?.period" class="close-period" :data-expanded="periodExpanded">
      <div class="close-period-state" :data-locked="data.period.locked"><component :is="data.period.locked ? LockKeyhole : UnlockKeyhole" :size="17" />
        <strong>{{ data.period.locked ? '已锁月' : '未锁月' }}</strong>
        <small v-if="!data.period.locked && data.period.latest_lock >= month">受 {{ data.period.latest_lock }} 锁月保护</small>
      </div>
      <button type="button" class="close-period-toggle" :aria-expanded="periodExpanded" @click="periodExpanded = !periodExpanded">截账与预算 <ChevronDown :size="15" /></button>
      <dl><div><dt>入库截账</dt><dd>{{ data.period.inbound_day }} 日</dd></div>
        <div><dt>出库截账</dt><dd>{{ data.period.outbound_day }} 日</dd></div>
        <div><dt>港币兑人民币</dt><dd>{{ data.period.hkd_to_cny || '待维护' }}</dd></div>
        <div><dt>入库预算</dt><dd>{{ data.period.budget_amount ? money(data.period.budget_amount) + ' ' + data.period.budget_currency : '未设置' }}</dd></div></dl>
      <div v-if="data.can_manage" class="close-controls">
        <Button v-if="!data.period.locked" variant="outline" size="sm" :disabled="loading || data.period.latest_lock >= month" @click="openDialog('cutoff')">
          <Settings2 :size="15" /> 月结参数
        </Button>
        <Button variant="outline" size="sm" :disabled="loading" @click="openDialog(data.period.locked ? 'unlock' : 'lock')">{{ data.period.locked ? '留痕解锁' : '锁定本月' }}</Button>
      </div>
    </div>

    <p v-if="error" class="close-feedback" role="alert">{{ error }} <button type="button" @click="load">重新读取</button></p>
    <p v-if="notice" class="close-notice" role="status">{{ notice }}</p>

    <section v-if="!loading && pricingGaps?.count" class="close-warning close-impact" aria-label="期末未核价库存">
      <header class="close-subhead">
        <div>
          <h3 ref="gapsHeading" tabindex="-1">{{ month }} 期末有 {{ pricingGaps.count }} 批库存未核价，共 {{ gapTotals }}</h3>
          <p>{{ data?.period.locked ? '该账期已锁定，请核对历史凭证。' : '请先核对单价、币种和计价单位，完成核价后才能锁月。' }}金额表只包含已计价部分。</p>
        </div>
        <div class="close-commands">
          <Button type="button" variant="outline" size="sm" @click="load()">刷新核对</Button>
          <Button type="button" size="sm" :aria-expanded="gapsOpen" @click="gapsOpen ? gapsOpen = false : showGaps()">
            {{ gapsOpen ? '收起明细' : '查看未核价库存' }}
          </Button>
        </div>
      </header>
      <div v-if="gapsOpen" class="close-table" tabindex="0" aria-label="未核价批次明细">
        <table>
          <thead><tr><th>物料 / 编码</th><th>来源 / 批次</th><th>仓位</th><th>缸号 / 卷号</th><th class="close-number">期末待核数量</th><th>原因</th><th>处理</th></tr></thead>
          <tbody>
            <tr v-for="row in pricingGaps.rows" :key="row.batch_id">
              <th scope="row">{{ row.item_name }}<small>{{ row.item_code }}</small></th>
              <td>{{ fabricReference(row.source_no) || '—' }}<small :title="row.batch_id">{{ fabricReference(row.batch_id) }}</small></td>
              <td>{{ row.location || '—' }}</td><td>{{ row.lot || '—' }} / {{ row.roll_no || '—' }}</td>
              <td class="close-number">{{ fabricQuantity(row.quantity) }} {{ row.unit }}</td>
              <td>{{ row.reason }}</td>
              <td><RouterLink class="close-inline-link" :to="fabricRollStock(row.batch_id)" :aria-label="'查看库存批次 ' + row.batch_id">查看批次 <ArrowUpRight :size="14" /></RouterLink></td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <nav class="close-tabs" aria-label="交账表">
      <button v-for="(label, key) in nav" :key="key" type="button" :aria-pressed="tab === key || (tab === 'customer' && key === 'summary')" @click="selectTab(key)">{{ label }}</button>
    </nav>
    <div v-if="loading" class="close-empty" role="status">正在读取 {{ month }}…</div>
    <template v-else-if="data">
      <section v-if="tab === 'summary'" class="close-section">
        <header class="close-subhead"><div><h3 ref="viewTitle" tabindex="-1">按客户结存</h3><p>上月结存 ＋ 本月净入库 − 本月出库 ＋ 本月调整 ＝ 本月结存</p></div>
          <label v-if="!headerSearch?.active.value">筛选客户<input v-model="filteredCustomers" type="search" name="customer_search" placeholder="客户名称" /></label></header>
        <p v-if="summary.some(row => row.currency === 'HKD') && !data.period.hkd_to_cny" class="close-warning" role="status">本月港币汇率待维护，当前显示港币原金额。</p>
        <div v-if="visibleSummary.length" v-fabric-sticky-table class="close-table" tabindex="0" role="region" aria-label="客户库存金额表">
          <table><thead><tr><th>客户</th><th>币种</th><th v-for="field in amountFields" :key="field" class="close-number">{{ labels[field] }}</th><th>平账</th><th class="fabric-table-action">明细</th></tr></thead>
            <tbody><tr v-for="row in visibleSummary" :key="row.customer + row.currency" :class="{ 'close-total': row.customer === '全仓' }">
              <th scope="row">{{ row.customer }}</th><td>{{ row.currency }}</td>
              <td v-for="field in amountFields" :key="field" class="close-number">{{ money(row[field]) }}
                <small v-if="row.converted">¥ {{ money(row.converted[field]) }}</small>
              </td>
              <td><span class="close-checksum">{{ Number(row.check) ? row.check : pricingGaps?.count ? '已计价部分平账' : '平账' }}</span></td>
              <td class="fabric-table-action"><button class="close-inline-link" type="button" :aria-label="'查看' + row.customer + row.currency + '凭证'" @click="openCustomer(row)">凭证 <ArrowUpRight :size="14" /></button></td>
            </tr></tbody>
          </table>
        </div>
        <p v-else class="close-empty">本账期暂无已计价库存流水。</p>
      </section>

      <section v-else-if="tab === 'history'" class="close-section">
        <header class="close-subhead"><h3 ref="viewTitle" tabindex="-1">版本与锁月记录</h3></header>
        <div v-if="data.history?.length" class="close-history">
          <article v-for="item in data.history" :key="item.revision">
            <strong>{{ actionLabels[item.action] }}</strong><span>版本 {{ item.revision }} · {{ item.actor_name }} · {{ formatBusinessDateTime(item.occurred_at) }}</span>
            <p v-if="item.settings">入库 {{ item.settings.inbound_day }} 日 · 出库 {{ item.settings.outbound_day }} 日
              · 港币汇率 {{ item.settings.hkd_to_cny || '未设置' }}
              · 预算 {{ item.settings.budget_amount || '未设置' }} {{ item.settings.budget_amount ? item.settings.budget_currency : '' }}</p>
            <p v-if="item.reason">{{ item.reason }}</p>
            <details v-if="item.affected.length"><summary>{{ item.affected.length }} 笔凭证变动</summary>
              <div v-for="row in item.affected" :key="row.id">{{ affectedText(row) }} · {{ row.date }} · {{ row.before }} → {{ row.after }}
                <RouterLink v-if="row.href" :to="voucher(row.href)">原凭证</RouterLink></div></details>
          </article>
        </div>
        <p v-else class="close-empty">本账期暂无参数变更或锁月记录。</p>
      </section>

      <section v-else class="close-section">
        <header class="close-subhead">
          <div><h3 ref="viewTitle" tabindex="-1">{{ tab === 'customer' ? (query.customer || '全仓') + ' · ' + (query.currency || '') + ' 凭证明细' : nav[tab] }}</h3>
            <p v-if="tab === 'pending'">截至所选截止日期的应补、实补和待补数量</p>
            <p v-if="tab === 'supplier'">按实际收发日期核对。换货补回单列。</p></div>
          <Button v-if="tab === 'customer'" variant="outline" size="sm" @click="selectTab('summary')">返回客户金额</Button>
        </header>
        <div v-if="supplierView" class="close-filters">
          <label>实际起始日期<input type="date" name="from_date" :value="data.from_date" @change="update({ from_date: ($event.target as HTMLInputElement).value || undefined, page: undefined })" /></label>
          <label>实际截止日期<input type="date" name="to_date" :value="data.to_date" @change="update({ to_date: ($event.target as HTMLInputElement).value || undefined, page: undefined })" /></label>
          <label>供应商<select name="supplier" :value="query.supplier || ''" @change="update({ supplier: ($event.target as HTMLSelectElement).value || undefined, page: undefined })">
            <option value="">全部供应商</option><option v-if="query.supplier && !data.suppliers?.includes(query.supplier)">{{ query.supplier }}</option>
            <option v-for="name in data.suppliers" :key="name">{{ name }}</option>
          </select></label>
        </div>
        <div v-if="listed?.records.length" v-fabric-sticky-table class="close-table" tabindex="0" role="region" aria-label="原凭证明细">
          <table><thead><tr><th>实际日期 / 账期</th><th>业务 / 供应商</th><th>物料</th>
            <th class="close-number">数量</th><th v-if="tab === 'customer' || tab === 'status'" class="close-number">原币金额</th>
            <th v-if="tab === 'pending'" class="close-number">已补 / 待补</th><th v-if="tab === 'status'">客户归属</th><th>原凭证</th>
          </tr></thead><tbody>
            <tr v-for="(row, index) in listed.records" :key="row.id + ':' + index">
              <td>{{ row.date }}<small>{{ row.accounting_month }}</small></td>
              <td>{{ label(row) }}<small v-if="row.party_name || row.field">{{ row.party_name || (row.field ? labels[row.field] : '') }}</small></td>
              <td>{{ row.item_name || '—' }}<small>{{ row.item_code }}</small></td>
              <td class="close-number">{{ row.quantity }} {{ row.unit }}</td>
              <td v-if="tab === 'customer'" class="close-number">{{ money(row.amount) }} {{ row.currency }}<small v-if="row.loss_amount">已含损耗 {{ money(row.loss_amount) }}</small><small v-if="row.reference_amount">参考 {{ money(row.reference_amount) }}</small></td>
              <td v-if="tab === 'status'" class="close-number"><span v-for="item in row.amount_rows" :key="item.customer + item.currency">{{ money(item.amount) }} {{ item.currency }}<br /></span></td>
              <td v-if="tab === 'pending'" class="close-number">{{ row.replaced }} / {{ row.pending }}</td>
              <td v-if="tab === 'status'">{{ row.original_customer || '未注明' }} → {{ row.customer || '未注明' }}<small>{{ row.production_no }}</small></td>
              <td><RouterLink :id="'m6-voucher-' + row.id + ':' + index" class="close-inline-link" :to="voucher(row.href, row.id + ':' + index)">查看 <ArrowUpRight :size="14" /></RouterLink></td>
            </tr>
          </tbody></table>
        </div>
        <p v-else class="close-empty">当前筛选暂无凭证。</p>
        <footer v-if="listed && listed.total > 50" class="close-paging"><span>共 {{ listed.total }} 行</span>
          <Button variant="outline" size="sm" :disabled="query.page === 1" @click="update({ page: String(query.page! - 1) })">上一页</Button>
          <span>{{ query.page }} / {{ Math.ceil(listed.total / 50) }}</span>
          <Button variant="outline" size="sm" :disabled="query.page! * 50 >= listed.total" @click="update({ page: String(query.page! + 1) })">下一页</Button>
        </footer>
      </section>
    </template>

    <WarehouseDetailDialog v-if="exportPlan && exportDates" title="确认导出交账套件"
      :description="exportPlan.range.month + ' 账期 · ' + (exportPlan.pending ? '4' : '3') + ' 份 Excel 表格'"
      :icon="ArrowDownToLine" close-label="关闭导出确认" @close="closeExport">
      <div class="fabric-detail-overview" role="status">
        <div class="fabric-detail-identity">
          <h3 ref="exportHeading" tabindex="-1">{{ exportDates.filtered ? '供应商明细将按筛选范围导出' : '整月导出 · 全部供应商' }}</h3>
          <p v-if="exportDates.filtered">清除筛选可恢复整月、全部供应商。只影响本次导出，页面查账条件保留。</p>
          <p v-else>客户库存金额和库存状态按归属账期统计，供应商数量按实际收发日期统计。</p>
        </div>
        <span v-if="exportDates.filtered" class="fabric-detail-badge" data-tone="warning">{{ exportDates.customDates ? '日期范围与整月不同' : '已限定供应商' }}</span>
      </div>
      <section class="fabric-detail-section">
        <h3>完整账期</h3>
        <dl class="fabric-detail-fields">
          <div><dt>客户库存金额表</dt><dd>全部客户，含凭证明细和账期参数</dd></div>
          <div><dt>库存状态更新表</dt><dd>本账期全部状态更新记录</dd></div>
        </dl>
      </section>
      <section class="fabric-detail-section">
        <h3>供应商明细</h3>
        <dl class="fabric-detail-fields">
          <div class="wide"><dt>供应商范围</dt><dd><strong>{{ exportPlan.range.supplier || '全部供应商' }}</strong></dd></div>
          <div><dt>数量明细 · 实际收发日期</dt><dd>{{ exportDates.start }} 至 {{ exportDates.end }}</dd></div>
          <div><dt>供应商待补明细</dt><dd>{{ exportPlan.pending ? '截至 ' + exportDates.end : '本次不附带' }}</dd></div>
        </dl>
      </section>
      <p v-if="exportError" class="close-feedback" role="alert">{{ exportError }}</p>
      <template #actions>
        <Button v-if="exportDates.filtered" type="button" variant="outline" :disabled="exporting" @click="resetExportRange">清除筛选，恢复整月导出</Button>
        <Button type="button" variant="outline" :disabled="exporting" @click="closeExport">取消</Button>
        <Button type="button" :disabled="exporting" @click="download">{{ exporting ? '生成中…' : '确认导出' }}</Button>
      </template>
    </WarehouseDetailDialog>

    <WarehouseDetailDialog v-if="dialog" :title="dialog === 'cutoff' ? '月结参数' : dialog === 'lock' ? '锁定账期' : '留痕解锁'"
      :description="frozenMonth + ' · 版本 ' + frozenRevision" :icon="CalendarDays" close-label="关闭月结操作" @close="closeDialog">
      <form class="close-dialog" @submit.prevent="submission === 'unknown' ? verify() : submission === 'ready' && dialog === 'cutoff' && !preview ? checkCutoff() : save()">
        <fieldset v-if="dialog === 'cutoff' && draft" class="close-parameter-form" :disabled="saving || unresolved" @input="clearPreview" @change="clearPreview">
          <label>入库截账日<input v-model.number="draft.inbound_day" name="inbound_day" type="number" min="1" max="31" required /></label>
          <label>出库截账日<input v-model.number="draft.outbound_day" name="outbound_day" type="number" min="1" max="31" required /></label>
          <label>每 1 港币折人民币<input v-model="draft.hkd_to_cny" name="hkd_to_cny" inputmode="decimal" pattern="[0-9]+(\.[0-9]{1,6})?" /></label>
          <label>本月入库预算<input v-model="draft.budget_amount" name="budget_amount" inputmode="decimal" pattern="[0-9]+(\.[0-9]{1,2})?" /></label>
          <label>预算币种<select v-model="draft.budget_currency" name="budget_currency"><option>CNY</option><option>HKD</option><option>USD</option><option>EUR</option></select></label>
        </fieldset>
        <div v-else-if="dialog === 'lock'" class="close-impact">
          <template v-if="frozenReview && !unresolved && !refreshRequired">
            <strong>全仓已计价结存</strong>
            <span v-for="(cents, currency) in frozenReview.closing_cents" :key="currency">{{ displayCents(cents, String(currency)) }}</span>
            <span v-if="!Object.keys(frozenReview.closing_cents).length">暂无已计价金额</span>
          </template>
          <p v-if="!refreshRequired">确认后，本账期及会影响本账期期初结存的前期凭证将停止改账。</p>
        </div>
        <label v-else>解锁原因<textarea v-model="reason" name="unlock_reason" :disabled="saving || unresolved" required maxlength="500" rows="3" /></label>
        <div v-if="preview" class="close-impact">
          <strong>{{ preview.affected.length }} 笔凭证将变更归属账期</strong>
          <div v-if="preview.affected.length" class="close-table" tabindex="0" aria-label="截账影响明细">
            <table><thead><tr><th>实际日期</th><th>凭证</th><th>调整前</th><th>调整后</th></tr></thead>
              <tbody><tr v-for="row in preview.affected" :key="row.id"><td>{{ row.date }}</td><td>{{ affectedText(row) }}<small :title="row.id">{{ fabricReference(row.id) }}</small></td><td>{{ row.before }}</td><td>{{ row.after }}</td></tr></tbody>
            </table>
          </div>
          <p v-if="preview.blocked" role="alert">{{ preview.blocked }}</p>
        </div>
        <p v-if="formError" class="close-feedback" role="alert">{{ formError }}</p>
        <div class="close-dialog-actions">
          <Button type="button" variant="outline" :disabled="saving || unresolved" @click="closeDialog">取消</Button>
          <Button v-if="refreshRequired" type="button" :disabled="saving" @click="refreshForLock">刷新并重新核对</Button>
          <Button v-else type="submit" :disabled="saving || !!preview?.blocked">{{ saving ? '处理中…' : submission === 'unknown' ? '核对原请求' : submission === 'retry' ? '用原请求重试' : dialog === 'cutoff' ? (preview ? '确认保存版本' : '预览影响') : dialog === 'lock' ? '确认锁月' : '确认解锁' }}</Button>
        </div>
      </form>
    </WarehouseDetailDialog>
  </section>
</template>
