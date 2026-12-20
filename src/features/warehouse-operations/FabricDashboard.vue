<script setup lang="ts">
import { fabricQuantity } from './fabricDisplay'
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import { Boxes, ChevronRight, ClipboardList, ClipboardCheck, Clock3, ScanLine, Truck } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import WarehouseDashboard from '@/features/warehouse-foundation/WarehouseDashboard.vue'
import WarehouseTodoPanel from '@/features/warehouse-foundation/WarehouseTodoPanel.vue'
import { useAuthStore } from '@/stores/auth'
import { getApiErrorMessage } from '@/lib/http'
import { fabricProcurementApi, type PurchaseLine } from '@/api/fabricProcurement'
import { fabricDashboardApi, type FabricDashboardSummary, type FabricReceiptBudget } from '@/api/fabricDashboard'
import { handoverApi } from '@/api/materialHandover'
import { warehouseOperationsApi, type PendingIssueSource, type PendingRequestSummary } from '@/api/warehouseOperations'
import HandoverRejectionSummary from '../material-handover/HandoverRejectionSummary.vue'
import FabricTodoFilters from './FabricTodoFilters.vue'
import FabricSubcontractTodo from './FabricSubcontractTodo.vue'
import FabricReceiptBudgetPanel from './FabricReceiptBudget.vue'
import { WAREHOUSE_FACTORY, WAREHOUSE_HOME } from './navigation'
import { fabricApprovalLink } from './fabricApprovalLinks'

const auth = useAuthStore(), route = useRoute()
const purchases = ref<Awaited<ReturnType<typeof fabricProcurementApi.lines>>>()
type Progress = 'PENDING' | 'PARTIAL'
const deliveries = ref<Awaited<ReturnType<ReturnType<typeof handoverApi>['deliveryQueue']>>>()
const deliveryStatus = ref<Progress | ''>('')
const requestStatus = ref<Progress | ''>('')
const source = ref<PendingIssueSource>('ALL')
function statusOptions(items: { processing_status?: Progress }[], pending: string, partial: string) {
  return [
    { value: 'PENDING', label: pending, count: items.filter(item => item.processing_status === 'PENDING').length },
    { value: 'PARTIAL', label: partial, count: items.filter(item => item.processing_status === 'PARTIAL').length },
  ] as const
}
const pendingRequests = ref<PendingRequestSummary>()
const requestBusy = ref(false)
let requestGeneration = 0
const dashboard = ref<FabricDashboardSummary>(), dashboardError = ref('')
const purchaseError = ref(''), deliveryError = ref(''), requestError = ref(''), loading = ref(false), updatedAt = ref('')
let generation = 0, backgroundRead = false
const base = `${WAREHOUSE_HOME}/fabric-warehouse`
const warehouseLink = (section: string, view: string, extra: Record<string, string> = {}) => ({ path: `${base}/${section}`, query: { factory: WAREHOUSE_FACTORY, view, ...extra } })
const chaseLink = (tracking = 'OUTSTANDING', orderNo = '', purchaseId = '') => warehouseLink('receipts', 'pending', {
  tracking, ...(orderNo ? { order_no: orderNo } : {}), ...(purchaseId ? { purchase_id: purchaseId } : {}),
})
const deliveryLink = (document?: string) => ({ path: `${WAREHOUSE_HOME}/material-handover`, query: { factory: WAREHOUSE_FACTORY, tab: 'documents', deliveries: 'pending', ...(document ? { document } : {}) } })
const requestLink = (record?: string) => warehouseLink('inventory', 'pending-issues', record ? { record } : {})
const scanLink = { path: `${WAREHOUSE_HOME}/material-handover`, query: { factory: WAREHOUSE_FACTORY, tab: 'scan' } }
const pendingPurchaseLink = warehouseLink('receipts', 'history', { purchase_status: 'PENDING' })
const pendingPurchaseCount = computed(() => dashboard.value?.pending_purchase_count)
const summary = computed(() => purchases.value?.summary)
const purchaseRows = computed(() => purchases.value?.items.map(line => ({
  id: line.id, title: line.facts.material_name || line.facts.material_code,
  context: `${line.facts.order_no || '未提供采购单号'} · ${line.facts.supplier}`,
  quantity: line.warehouse_outstanding_quantity == null ? '数量待核对' : `待收 ${fabricQuantity(line.warehouse_outstanding_quantity)} ${line.facts.unit}`,
  date: chaseReason(line), overdue: line.tracking?.overdue, to: chaseLink('OUTSTANDING', line.facts.order_no, line.id),
})))
const deliveryRows = computed(() => deliveries.value?.items
  .filter(row => !deliveryStatus.value || row.processing_status === deliveryStatus.value)
  .map(row => ({
  id: row.id, title: `送货单 ${row.data.source_no}`,
  context: `${row.data.counterparty} · ${row.data.document_date || '日期未提供'} · ${row.first_item_name}`,
  quantity: `${row.pending_line_count} 项待收`, date: row.processing_status === 'PARTIAL' ? '部分已入库' : row.receipt_rejection ? undefined : '待核实入库',
  to: deliveryLink(row.id),
})))
const deliveryRejections = computed(() => new Map(deliveries.value?.items.map(row => [row.id, row.receipt_rejection])))
const sourceItems = computed(() => pendingRequests.value?.items.filter(row =>
  source.value === 'ALL' || row.source === source.value))
const requestRows = computed(() => sourceItems.value?.filter(row =>
  !requestStatus.value || row.processing_status === requestStatus.value).map(row => {
  if (row.source === 'HANDOVER') {
    const multiple = row.pending_line_count > 1
    return {
      id: 'handover:' + row.id, title: row.source_no, date: '交接领料单',
      context: [row.counterparty, row.item_name + (multiple ? '等' : '')].filter(Boolean).join(' · '),
      quantity: multiple ? `待发 ${row.pending_line_count} 项` : `待发 ${fabricQuantity(row.remaining)} ${row.unit}`,
      to: { path: `${WAREHOUSE_HOME}/material-handover`, query: { factory: WAREHOUSE_FACTORY, tab: 'documents', document: row.id } },
      action: '查看原单',
    }
  }
  return {
    id: 'request:' + row.id, title: row.item_name, subtitle: row.task_name, date: '系统申请',
    context: row.order_no ? `订单 ${row.order_no}` : '未填订单号',
    quantity: `待发 ${fabricQuantity(row.remaining)} ${row.unit}`, to: requestLink(row.id),
  }
}))
const requestFilters = computed(() => {
  const data = pendingRequests.value
  if (!data || (source.value === 'ALL' && (!data.request_total || !data.handover_total))) return []
  return [
    { source: 'ALL', label: '全部来源' },
    { source: 'REQUEST', label: `系统申请 ${data.request_total}` },
    { source: 'HANDOVER', label: `交接领料单 ${data.handover_total}` },
  ] as const
})
const requestCount = computed(() => {
  const data = pendingRequests.value
  if (!data) return undefined
  const prefix = source.value !== 'ALL' ? '合计待发' : '待发'
  return `${prefix} ${data.total} 张`
})
const requestEmpty = computed(() => requestStatus.value ? '当前筛选下没有待发的领料单。'
  : source.value === 'HANDOVER' ? '当前没有待发的交接领料单。'
    : source.value === 'REQUEST' ? '当前没有待发的系统申请。' : '当前没有待发的领料申请。')
async function readRequests() {
  if (route.query.factory !== WAREHOUSE_FACTORY) return
  const ticket = ++requestGeneration
  requestBusy.value = true
  try {
    const data = await warehouseOperationsApi.pendingRequests('ALL', 1, true)
    if (ticket !== requestGeneration) return
    if (data.items.length !== data.total || data.items.some(row => !row.processing_status)) {
      throw new Error('待发明细不完整，请刷新后重试。')
    }
    pendingRequests.value = data
    requestError.value = ''
  } catch (error) {
    if (ticket !== requestGeneration) return
    pendingRequests.value = undefined
    requestError.value = getApiErrorMessage(error)
    source.value = 'ALL'; requestStatus.value = ''
  } finally {
    if (ticket === requestGeneration) requestBusy.value = false
  }
}
const purchasePage = (offset: number) => fabricProcurementApi.lines('PENDING', '', offset, 'OUTSTANDING', { sort: 'OVERDUE' })
const purchaseMoreError = ref(false)
let purchaseMoreBusy = false

// Restore the loaded portion on a background refresh, without fetching the whole queue on entry.
async function readPurchases(ticket: number, target: number, initial?: NonNullable<typeof purchases.value>) {
  const page = initial ?? await purchasePage(0)
  const items = [...page.items]
  const ids = new Set(items.map(row => row.id))
  while (ticket === generation && items.length < Math.min(target, page.total)) {
    const next = await purchasePage(items.length)
    if (next.offset !== items.length || !next.items.length || next.total !== page.total) {
      throw new Error('采购追货清单有变动，请刷新后重试。')
    }
    for (const row of next.items) {
      if (ids.has(row.id)) throw new Error('采购追货清单有变动，请刷新后重试。')
      ids.add(row.id)
      items.push(row)
    }
  }
  return { ...page, items }
}

async function morePurchases() {
  const data = purchases.value
  if (!data || data.items.length >= data.total || purchaseMoreBusy || loading.value || backgroundRead) return
  const ticket = generation
  purchaseMoreBusy = true
  try {
    // A retry must also recover when a receipt has changed the queue between pages.
    const result = await readPurchases(ticket, data.items.length + 1, purchaseMoreError.value ? undefined : data)
    if (ticket === generation) { purchases.value = result; purchaseMoreError.value = false }
  } catch {
    if (ticket === generation) purchaseMoreError.value = true
  } finally {
    if (ticket === generation) purchaseMoreBusy = false
  }
}
function onChaseScroll(event: Event) {
  const list = event.target
  if (list instanceof HTMLUListElement && !purchaseMoreError.value &&
    list.scrollHeight - list.scrollTop <= list.clientHeight * 2) void morePurchases()
}
function chaseReason(line: PurchaseLine) {
  if (line.tracking?.overdue) return `逾期 ${line.overdue_days} 天`
  if (line.tracking?.due_today) return '今日到期'
  if (line.tracking?.quantity_review) return '数量待核对'
  if (line.tracking?.awaiting_date) return '待确认复期'
  return line.promise_date ? `复期 ${line.promise_date}` : '待跟进'
}
async function load(reset = false, background = false) {
  const ticket = ++generation
  purchaseMoreBusy = false
  purchaseMoreError.value = false
  if (reset) {
    requestGeneration++
    deliveryStatus.value = ''
    source.value = 'ALL'; requestStatus.value = ''
    requestBusy.value = false
    purchases.value = undefined; deliveries.value = undefined; pendingRequests.value = undefined; dashboard.value = undefined; updatedAt.value = ''
  }
  if (!background) { purchaseError.value = ''; deliveryError.value = ''; requestError.value = ''; dashboardError.value = '' }
  if (route.query.factory !== WAREHOUSE_FACTORY) { loading.value = false; return }
  if (!background) loading.value = true
  const results = await Promise.allSettled([
    readPurchases(ticket, purchases.value?.items.length ?? 0),
    handoverApi().deliveryQueue(),
    fabricDashboardApi.summary(true),
    readRequests(),
  ])
  if (ticket !== generation) return
  const [purchaseResult, deliveryResult, dashboardResult] = results
  if (purchaseResult.status === 'fulfilled') { purchases.value = purchaseResult.value; purchaseError.value = '' }
  else { purchases.value = undefined; purchaseError.value = getApiErrorMessage(purchaseResult.reason) }
  if (deliveryResult.status === 'fulfilled' && deliveryResult.value.items.length !== deliveryResult.value.total) {
    deliveries.value = undefined; deliveryError.value = '送货明细不完整，请刷新后重试。'
  } else if (deliveryResult.status === 'fulfilled') { deliveries.value = deliveryResult.value; deliveryError.value = '' }
  else { deliveries.value = undefined; deliveryError.value = getApiErrorMessage(deliveryResult.reason) }
  if (dashboardResult.status === 'fulfilled') { dashboard.value = dashboardResult.value; dashboardError.value = '' }
  else { dashboard.value = undefined; dashboardError.value = getApiErrorMessage(dashboardResult.reason) }
  updatedAt.value = new Intl.DateTimeFormat('zh-CN', { timeZone: 'Asia/Shanghai', hour: '2-digit', minute: '2-digit' }).format(new Date())
  loading.value = false
}
function budgetSaved(budget: FabricReceiptBudget) {
  if (dashboard.value?.month === budget.month && (dashboard.value.budget?.revision ?? 0) <= budget.revision) {
    dashboard.value = { ...dashboard.value, budget }
  }
  void load(false, true)
}
function refreshWhenVisible() {
  if (loading.value || requestBusy.value || purchaseMoreBusy || backgroundRead || document.visibilityState !== 'visible') return
  backgroundRead = true
  void load(false, true).finally(() => { backgroundRead = false })
}
watch([() => route.query.factory, () => auth.currentUser?.id, () => auth.authorizationVersion], () => load(true), { immediate: true })
const timer = setInterval(refreshWhenVisible, 60_000)
window.addEventListener('focus', refreshWhenVisible)
document.addEventListener('visibilitychange', refreshWhenVisible)
onBeforeUnmount(() => { generation++; requestGeneration++; clearInterval(timer); window.removeEventListener('focus', refreshWhenVisible); document.removeEventListener('visibilitychange', refreshWhenVisible) })
</script>

<template>
  <WarehouseDashboard class="fabric-dashboard" subtitle="采购追货、送货入库与领料申请" :loading="loading" :updated-at="updatedAt" @refresh="load()">
    <template #primary>
      <RouterLink :to="warehouseLink('inventory', 'stock')" class="dashboard-stock">
        <Boxes :size="16" aria-hidden="true" /><span>当前库存结存</span>
        <strong v-for="row in deliveries?.stock_totals" :key="row.unit">{{ fabricQuantity(row.quantity) }} {{ row.unit }}</strong>
        <strong v-if="!deliveries?.stock_totals.length">{{ deliveries ? '暂无库存' : '—' }}</strong>
      </RouterLink>
      <Button v-if="dashboard?.approval_entry?.can_review" as-child variant="outline">
        <RouterLink :to="fabricApprovalLink('review')"><ClipboardCheck :size="16" aria-hidden="true" />待我审批
          <span class="approval-count" :data-pending="dashboard.approval_entry.pending > 0" :aria-label="`${dashboard.approval_entry.pending} 笔待审`">{{ dashboard.approval_entry.pending }}</span>
        </RouterLink>
      </Button>
      <Button v-else-if="dashboard?.approval_entry?.can_submit" as-child variant="outline"><RouterLink :to="fabricApprovalLink('mine')"><ClipboardCheck :size="16" aria-hidden="true" />我提交的申请</RouterLink></Button>
      <Button v-if="dashboard?.approval_entry?.can_submit || (!dashboard?.approval_entry && auth.can('fabric_operations:operate', WAREHOUSE_FACTORY, 'pmc-warehouse'))" as-child><RouterLink :to="scanLink"><ScanLine :size="16" aria-hidden="true" />扫码入库</RouterLink></Button>
    </template>
    <template #todos>
      <WarehouseTodoPanel class="chase-panel" scroll-key="OUTSTANDING" @scroll.capture="onChaseScroll"
        title="采购追货" :icon="Clock3" :destination="chaseLink()" action="查看追货"
        :count-label="`待追货 ${summary?.outstanding ?? '—'} 项`" :rows="purchaseRows ?? (purchaseError ? [] : undefined)" loading-text="正在读取采购进度…"
        empty="当前没有待追货的采购明细。" :error="purchaseError && `追货数据未能读取。${purchaseError}`">
        <template #beforeRows>
          <div v-if="purchaseRows" class="chase-filters"><RouterLink :to="chaseLink('OVERDUE')">逾期 <b>{{ summary?.overdue ?? '—' }}</b></RouterLink><RouterLink :to="chaseLink('DUE_TODAY')">今日到期 <b>{{ summary?.due_today ?? '—' }}</b></RouterLink><RouterLink :to="chaseLink('AWAITING_DATE')">待确认复期 <b>{{ summary?.awaiting_date ?? '—' }}</b></RouterLink></div>
          <button v-if="purchaseMoreError" type="button" class="purchase-reminder" @click="morePurchases">后续明细未能读取，重试</button>
          <RouterLink v-if="pendingPurchaseCount" class="purchase-reminder" :to="pendingPurchaseLink">
            <span>已入库待关联</span><strong>{{ pendingPurchaseCount }} 笔</strong>
          </RouterLink>
          <RouterLink v-else-if="dashboardError && auth.can('fabric_warehouse:read', WAREHOUSE_FACTORY, 'pmc-warehouse')
            && auth.can('fabric_operations:read', WAREHOUSE_FACTORY, 'pmc-warehouse')"
            class="purchase-reminder" :to="pendingPurchaseLink">
            <span>待确认采购单数量未能读取，查看入库记录</span><ChevronRight :size="16" aria-hidden="true" />
          </RouterLink>
        </template>
      </WarehouseTodoPanel>
      <WarehouseTodoPanel class="delivery-panel" :scroll-key="deliveryStatus" title="供应商送货待入库" :icon="Truck" :destination="deliveryLink()"
        all-label="查看全部待入库送货单" action="核实入库" :count-label="`待入库 ${deliveries?.total ?? '—'} 张`" :rows="deliveryRows" primary-action
        loading-text="正在读取送货进度…" :empty="deliveryStatus ? '当前筛选下没有待入库的送货单。' : '当前没有待入库的供应商送货单。'" :error="deliveryError && `送货及库存数据未能读取。${deliveryError}`">
        <template #beforeRows>
          <FabricTodoFilters v-if="deliveries" v-model="deliveryStatus" label="送货入库状态"
            :options="statusOptions(deliveries.items, '待核实入库', '部分已入库')" />
        </template>
        <template #rowEvidence="{ id }"><HandoverRejectionSummary v-if="deliveryRejections.get(id)" :summary="deliveryRejections.get(id)!" /></template>
      </WarehouseTodoPanel>
      <WarehouseTodoPanel :scroll-key="source + requestStatus" title="领料申请" :icon="ClipboardList" :destination="requestLink()" action="查看申请"
        :count-label="requestCount" :rows="requestRows"
        loading-text="正在读取领料申请…" :empty="requestEmpty" :error="requestError && `领料申请未能读取。${requestError}`">
        <template v-if="requestError" #headerAction>
          <Button size="sm" variant="outline" :disabled="requestBusy" @click="readRequests()">重新读取</Button>
        </template>
        <template #beforeRows>
          <div v-if="sourceItems" class="request-status">
            <FabricTodoFilters v-model="requestStatus" label="领料发料状态"
              :options="statusOptions(sourceItems, '尚未发料', '部分已发')" />
            <select v-if="requestFilters.length" v-model="source" aria-label="待发领料来源" @change="requestStatus = ''">
              <option v-for="option in requestFilters" :key="option.source" :value="option.source">{{ option.label }}</option>
            </select>
          </div>
        </template>
      </WarehouseTodoPanel>
      <FabricSubcontractTodo :key="JSON.stringify([route.query.factory, auth.currentUser?.id, auth.authorizationVersion])" :summary="dashboard?.subcontract" :error="dashboardError" />
    </template>

    <FabricReceiptBudgetPanel :key="JSON.stringify([route.query.factory, auth.currentUser?.id, auth.authorizationVersion])"
      :summary="dashboard" :error="dashboardError" :closing="warehouseLink('closing', dashboard?.formal_period ? 'records' : 'monthly')"
      @saved="budgetSaved" @refresh="load(false, true)" />
  </WarehouseDashboard>
</template>

<style scoped>
.fabric-dashboard { min-width: 0; }
.request-status, .chase-filters { display: flex; align-items: center; flex-wrap: wrap; gap: 5px; font-size: 12px; }
.request-status select { margin-inline-start: auto; min-height: 24px; padding-inline: 6px; color: var(--primary); background: var(--card); border: 1px solid var(--border); border-radius: 5px; }
.request-status select:focus-visible { outline: 2px solid var(--ring); outline-offset: 2px; }
.chase-panel :deep(.warehouse-todo-before) { display: flex; flex-wrap: wrap; align-items: center; gap: 5px 19px; }
.chase-filters a, .purchase-reminder { display: inline-flex; align-items: center; gap: 6px; min-height: 24px; padding: 2px 7px; border-radius: 5px; background: #fff3d7; color: #774912; font-size: 12px; }
.purchase-reminder { position: relative; font-variant-numeric: tabular-nums; }
.chase-filters a:hover, .purchase-reminder:hover { text-decoration: underline; }
@media (min-width: 1100px) {
  .purchase-reminder::before { content: ''; position: absolute; height: 14px; left: -10px; border-left: 1px solid var(--border); }
}
@media (pointer: coarse), (max-width: 700px) {
  .request-status select, .chase-filters a, .purchase-reminder { min-height: 44px; }
}
.dashboard-stock { display: inline-flex; align-items: center; flex-wrap: wrap; gap: 4px 7px; min-height: 36px; padding-inline: 9px; border-radius: 7px; color: var(--muted-foreground); font-size: 12px; }
.dashboard-stock svg, .dashboard-stock strong { color: var(--primary); }
.dashboard-stock strong { font-size: 13px; white-space: nowrap; font-variant-numeric: tabular-nums; }
.dashboard-stock:hover { background: var(--accent); }
.approval-count { padding: 1px 7px; border-radius: 999px; background: var(--muted); color: var(--muted-foreground); font-size: .75rem; }
.approval-count[data-pending="true"] { color: #9f2331; background: #ffe8ec; }
@media (max-width: 639px) {
  .fabric-dashboard :deep(.warehouse-dashboard-actions) { width: 100%; }
  .dashboard-stock { order: -1; width: 100%; padding-inline: 0; }
  .fabric-dashboard :deep(.warehouse-todo-row) { min-height: 44px; }
}
</style>

<style>
/* Shared panel internals, scoped to the fabric dashboard only. */
.fabric-warehouse-presentation #warehouse-main .warehouse-page:has(.fabric-dashboard) { padding-block: 12px 16px; }
#warehouse-main .fabric-dashboard {
  --todo-edge: 14px;
  --board-edge: 16px;
  gap: 12px;
  .warehouse-dashboard-heading { padding: 10px var(--board-edge); gap: 8px 18px; }
  .warehouse-dashboard-title p { margin-top: 2px; }
  .warehouse-dashboard-todos { padding: 10px var(--board-edge) 14px; gap: 9px; }
  .warehouse-dashboard-todos > h2 { padding: 0; }
  .warehouse-dashboard-panels { gap: 12px; grid-auto-rows: auto; }
  .warehouse-todo { min-block-size: 148px; padding-bottom: 3px; border: 1px solid #dce6e9; border-radius: 10px; background: var(--card); }
  .warehouse-todo > header { padding: 5px var(--todo-edge); gap: 4px 10px; min-height: 44px; background: #f7fafb; border-radius: 10px 10px 0 0; border-bottom: 1px solid #dce6e9; }
  .warehouse-todo-before { padding: 7px var(--todo-edge) 2px; }
  .warehouse-todo-before :is(.todo-filters button, .chase-filters a, .purchase-reminder, select) {
    font-size: var(--fabric-meta-size, 12px);
    line-height: 20px;
    font-variant-numeric: tabular-nums;
  }
  .warehouse-todo-list { padding: 0; min-width: 0; }
  .warehouse-todo-list > li { margin-inline: var(--todo-edge); }
  .warehouse-todo-row { padding: 5px 8px; margin: 0 -8px; column-gap: 12px; line-height: 1.45; }
  .warehouse-todo-row small { line-height: 1.4; margin-top: 2px; }
  .warehouse-todo-row:hover { background: #eff8f6; }
  .warehouse-todo-row strong { font-weight: 600; font-size: 14px; }
  .warehouse-todo-quantity { min-width: 0; font-variant-numeric: tabular-nums; }
  .warehouse-todo-action { justify-content: flex-end; gap: 5px; }
  .warehouse-todo-action.primary { padding: 5px 8px; justify-content: center; }
  .warehouse-todo-action:not(.primary) { padding-inline: 0; }
  .warehouse-todo-empty { display: grid; place-items: center; padding: 14px; text-align: center; overflow-wrap: anywhere; }
  .receipt-budget { padding: 10px var(--board-edge); border-radius: 12px; }
  .scroll-list { --todo-row: 54px; overflow-y: auto; max-block-size: calc(3 * var(--todo-row)); scrollbar-width: thin; align-self: start; scroll-snap-type: y proximity; }
  .scroll-list > li { display: grid; grid-template-columns: minmax(0, 1fr); min-height: var(--todo-row); scroll-snap-align: start; }
  .scroll-list:focus-visible { outline: 2px solid var(--ring); outline-offset: -2px; }

  @media (min-width: 1024px) {
    .warehouse-todo-row { grid-template-columns: minmax(0, 1fr) minmax(100px, max-content) 84px; }
    .warehouse-todo-action.primary { min-width: 84px; }
    .warehouse-todo-identity .warehouse-todo-subtitle, .warehouse-todo-identity .warehouse-todo-subtitle + small { display: inline; line-height: 1.45; }
    .warehouse-todo-subtitle + small::before { content: ' · '; }
  }
  @media (max-width: 1023px) {
    --board-edge: 12px; --todo-edge: 11px;
    .warehouse-todo-row { column-gap: 6px; }
    .scroll-list { --todo-row: 88px; }
  }
  @supports (grid-template-rows: subgrid) {
    @media (min-width: 768px) {
      .warehouse-dashboard-panels { row-gap: 0; }
      .warehouse-todo { display: grid; grid-row: span 3; grid-template-rows: subgrid; grid-template-columns: minmax(0, 1fr); }
      .warehouse-todo:nth-child(n+3) { margin-top: 12px; }
      .warehouse-todo-before { grid-row: 2; align-self: start; }
      .warehouse-todo-empty, .warehouse-todo-list { grid-row: 3; }
    }
  }
  @media (min-width: 1160px) and (max-height: 805px) {
    gap: 9px;
    .warehouse-dashboard-todos { padding-block: 8px; gap: 7px; }
    .warehouse-todo { min-block-size: 134px; }
    .warehouse-todo:nth-child(n+3) { margin-top: 9px; }
    .warehouse-todo > header { min-height: 40px; padding-block: 4px; }
    .warehouse-dashboard-heading, .receipt-budget { padding-block: 8px; }
    .warehouse-todo-row { padding-block: 4px; }
    .scroll-list { --todo-row: 49px; }
  }
}
</style>
