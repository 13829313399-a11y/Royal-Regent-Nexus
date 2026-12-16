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
import { handoverApi, type PendingDeliveries } from '@/api/materialHandover'
import { warehouseOperationsApi, type PendingIssueSource, type PendingRequestSummary } from '@/api/warehouseOperations'
import HandoverRejectionSummary from '../material-handover/HandoverRejectionSummary.vue'
import FabricSubcontractTodo from './FabricSubcontractTodo.vue'
import FabricReceiptBudgetPanel from './FabricReceiptBudget.vue'
import { WAREHOUSE_FACTORY, WAREHOUSE_HOME } from './navigation'
import { fabricApprovalLink } from './fabricApprovalLinks'

const auth = useAuthStore(), route = useRoute()
const purchases = ref<Awaited<ReturnType<typeof fabricProcurementApi.lines>>>()
const deliveries = ref<PendingDeliveries>()
const pendingRequests = ref<PendingRequestSummary>()
const requestBusy = ref(false)
let requestGeneration = 0
let issueView: { source: PendingIssueSource; page: number } = { source: 'ALL', page: 1 }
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
const deliveryRows = computed(() => deliveries.value?.items.map(row => ({
  id: row.id, title: `送货单 ${row.data.source_no}`,
  context: `${row.data.counterparty} · ${row.data.document_date || '日期未提供'} · ${row.first_item_name}`,
  quantity: `${row.pending_line_count} 项待收`, date: row.processing_status === 'PARTIAL' ? '部分已入库' : row.receipt_rejection ? undefined : '待核实入库',
  to: deliveryLink(row.id),
})))
const deliveryRejections = computed(() => new Map(deliveries.value?.items.map(row => [row.id, row.receipt_rejection])))
const requestRows = computed(() => pendingRequests.value?.items.map(row => {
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
  if (!data || (!data.handover_total && (data.source ?? 'ALL') === 'ALL')) return []
  return [
    { source: 'ALL', label: '全部' },
    { source: 'REQUEST', label: `系统申请 ${data.request_total}` },
    { source: 'HANDOVER', label: `交接领料单 ${data.handover_total}` },
  ] as const
})
const requestCount = computed(() => {
  const data = pendingRequests.value
  if (!data) return undefined
  const prefix = data.source && data.source !== 'ALL' ? '合计待发' : '待发'
  return `${prefix} ${data.total} 张`
})
const requestEmpty = computed(() => pendingRequests.value?.source === 'HANDOVER'
  ? '当前没有待发的交接领料单。' : pendingRequests.value?.source === 'REQUEST'
    ? '当前没有待发的系统申请。' : '当前没有待发的领料申请。')
function turnIssuePage(step: number) {
  const data = pendingRequests.value
  if (requestBusy.value || !data) return
  const next = data.page + step
  if (next >= 1 && next <= data.pages) void readRequests(data.source, next)
}
async function readRequests(source: PendingIssueSource = issueView.source, page = issueView.page) {
  if (route.query.factory !== WAREHOUSE_FACTORY) return
  const ticket = ++requestGeneration
  issueView = { source, page }
  requestBusy.value = true
  try {
    const data = await warehouseOperationsApi.pendingRequests(source, page)
    if (ticket !== requestGeneration) return
    issueView = { source: data.source ?? 'ALL', page: data.page ?? 1 }
    pendingRequests.value = data
    requestError.value = ''
  } catch (error) {
    if (ticket !== requestGeneration) return
    pendingRequests.value = undefined
    requestError.value = getApiErrorMessage(error)
    issueView = { source: 'ALL', page: 1 }
  } finally {
    if (ticket === requestGeneration) requestBusy.value = false
  }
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
  if (reset) {
    requestGeneration++
    issueView = { source: 'ALL', page: 1 }
    requestBusy.value = false
    purchases.value = undefined; deliveries.value = undefined; pendingRequests.value = undefined; dashboard.value = undefined; updatedAt.value = ''
  }
  if (!background) { purchaseError.value = ''; deliveryError.value = ''; requestError.value = ''; dashboardError.value = '' }
  if (route.query.factory !== WAREHOUSE_FACTORY) { loading.value = false; return }
  if (!background) loading.value = true
  const results = await Promise.allSettled([
    fabricProcurementApi.lines('PENDING', '', 0, 'OUTSTANDING', { sort: 'OVERDUE' }),
    handoverApi().pendingDeliveries(0, 3),
    fabricDashboardApi.summary(),
    readRequests(),
  ])
  if (ticket !== generation) return
  const [purchaseResult, deliveryResult, dashboardResult] = results
  if (purchaseResult.status === 'fulfilled') { purchases.value = purchaseResult.value; purchaseError.value = '' }
  else { purchases.value = undefined; purchaseError.value = getApiErrorMessage(purchaseResult.reason) }
  if (deliveryResult.status === 'fulfilled') { deliveries.value = deliveryResult.value; deliveryError.value = '' }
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
  if (loading.value || requestBusy.value || backgroundRead || document.visibilityState !== 'visible') return
  backgroundRead = true
  void load(false, true).finally(() => { backgroundRead = false })
}
watch(() => [route.query.factory, auth.currentUser?.id, auth.authorizationVersion], () => load(true), { immediate: true })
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
      <WarehouseTodoPanel class="chase-panel" title="采购追货" :icon="Clock3" :destination="chaseLink()" action="查看追货"
        :count-label="`待追货 ${summary?.outstanding ?? '—'} 项`" :rows="purchaseRows ?? (purchaseError ? [] : undefined)" loading-text="正在读取采购进度…" attention
        empty="当前没有待追货的采购明细。" :error="purchaseError && `追货数据未能读取。${purchaseError}`">
        <template #beforeRows>
          <div v-if="purchaseRows" class="chase-filters"><RouterLink :to="chaseLink('OVERDUE')">逾期 <b>{{ summary?.overdue ?? '—' }}</b></RouterLink><RouterLink :to="chaseLink('DUE_TODAY')">今日到期 <b>{{ summary?.due_today ?? '—' }}</b></RouterLink><RouterLink :to="chaseLink('AWAITING_DATE')">待确认复期 <b>{{ summary?.awaiting_date ?? '—' }}</b></RouterLink></div>
          <RouterLink v-if="pendingPurchaseCount" class="purchase-reminder" :to="pendingPurchaseLink">
            <span>已入库，待确认采购单</span><strong>{{ pendingPurchaseCount }} 笔</strong><ChevronRight :size="16" aria-hidden="true" />
          </RouterLink>
          <RouterLink v-else-if="dashboardError && auth.can('fabric_warehouse:read', WAREHOUSE_FACTORY, 'pmc-warehouse')
            && auth.can('fabric_operations:read', WAREHOUSE_FACTORY, 'pmc-warehouse')"
            class="purchase-reminder" :to="pendingPurchaseLink">
            <span>待确认采购单数量未能读取，查看入库记录</span><ChevronRight :size="16" aria-hidden="true" />
          </RouterLink>
        </template>
      </WarehouseTodoPanel>
      <WarehouseTodoPanel class="delivery-panel" title="供应商送货待入库" :icon="Truck" :destination="deliveryLink()"
        all-label="查看全部待入库送货单" action="核实入库" :count-label="`待入库 ${deliveries?.total ?? '—'} 张`" :rows="deliveryRows" primary-action
        loading-text="正在读取送货进度…" empty="当前没有待入库的供应商送货单。" :error="deliveryError && `送货及库存数据未能读取。${deliveryError}`">
        <template #rowEvidence="{ id }"><HandoverRejectionSummary v-if="deliveryRejections.get(id)" :summary="deliveryRejections.get(id)!" /></template>
      </WarehouseTodoPanel>
      <WarehouseTodoPanel title="领料申请" :icon="ClipboardList" :destination="requestLink()" action="查看申请"
        :count-label="requestCount" :rows="requestRows"
        loading-text="正在读取领料申请…" :empty="requestEmpty" :error="requestError && `领料申请未能读取。${requestError}`">
        <template v-if="requestError" #headerAction>
          <Button size="sm" variant="outline" :disabled="requestBusy" @click="readRequests()">重新读取</Button>
        </template>
        <template v-else-if="pendingRequests && requestFilters.length" #headerAction>
          <div class="request-filters" role="group" aria-label="待发领料来源">
            <button v-for="option in requestFilters" :key="option.source" type="button"
              :aria-pressed="pendingRequests.source === option.source" :disabled="requestBusy"
              @click="readRequests(option.source, 1)">{{ option.label }}</button>
          </div>
        </template>
        <template v-if="pendingRequests && pendingRequests.pages > 1" #beforeRows>
          <nav class="request-pages" aria-label="待发领料翻页">
            <button type="button" :disabled="requestBusy || pendingRequests.page === 1"
              @click="turnIssuePage(-1)">上一页</button>
            <span aria-live="polite">第 {{ pendingRequests.page }} / {{ pendingRequests.pages }} 页</span>
            <button type="button" :disabled="requestBusy || pendingRequests.page >= pendingRequests.pages"
              @click="turnIssuePage(1)">下一页</button>
          </nav>
        </template>
      </WarehouseTodoPanel>
      <FabricSubcontractTodo :summary="dashboard?.subcontract" :error="dashboardError" />
    </template>

    <FabricReceiptBudgetPanel :key="JSON.stringify([route.query.factory, auth.currentUser?.id, auth.authorizationVersion])"
      :summary="dashboard" :error="dashboardError" :closing="warehouseLink('closing', dashboard?.formal_period ? 'records' : 'monthly')"
      @saved="budgetSaved" @refresh="load(false, true)" />
  </WarehouseDashboard>
</template>

<style scoped>
.fabric-dashboard { gap: 10px; min-width: 0; }
.fabric-dashboard :deep(.warehouse-dashboard-heading) { gap: 8px 18px; padding: 12px 16px; }
.fabric-dashboard :deep(.warehouse-dashboard-title p) { margin-top: 2px; }
.fabric-dashboard :deep(.warehouse-dashboard-todos) { gap: 12px; padding: 14px; }
.fabric-dashboard :deep(.warehouse-dashboard-panels) { gap: 12px; }
.fabric-dashboard :deep(.warehouse-todo) { display: flex; flex-direction: column; min-block-size: 128px; background: var(--card); padding-bottom: 2px; }
.fabric-dashboard :deep(.warehouse-todo header) { padding: 8px 14px; gap: 4px 10px; }
.fabric-dashboard :deep(.warehouse-todo-before) { padding: 8px 14px 0; }
.fabric-dashboard :deep(.warehouse-todo-list > li) { margin-inline: 12px; }
.fabric-dashboard :deep(.warehouse-todo-row) { padding-block: 5px; column-gap: 10px; }
.fabric-dashboard :deep(.warehouse-todo-row small) { margin-top: 1px; line-height: 1.35; }
.fabric-dashboard :deep(.warehouse-todo-quantity) { min-width: 0; }
.fabric-dashboard :deep(.warehouse-todo-empty) { flex: 1; display: grid; place-items: center; padding: 16px 14px; text-align: center; overflow-wrap: anywhere; }
.request-filters, .request-pages { display: flex; align-items: center; flex-wrap: wrap; gap: 4px; font-size: 12px; }
.request-filters { padding: 2px; border-radius: 7px; background: var(--muted); }
.request-filters button, .request-pages button { padding: 4px 8px; min-height: 30px; border-radius: 5px; color: var(--foreground); }
.request-filters button[aria-pressed="true"] { color: var(--primary); background: var(--card); box-shadow: 0 0 0 1px var(--border); font-weight: 600; }
.request-pages { justify-content: flex-end; color: var(--muted-foreground); font-variant-numeric: tabular-nums; }
.request-pages button:enabled { color: var(--primary); }
.request-filters button:enabled:hover, .request-pages button:enabled:hover { background: var(--accent); }
.request-pages button:disabled { opacity: .5; }
.request-filters button:focus-visible, .request-pages button:focus-visible { outline: 2px solid var(--ring); }
@media (max-width: 700px) {
  .request-filters button, .request-pages button { min-height: 44px; }
}
.chase-filters { display: flex; flex-wrap: wrap; gap: 5px; }
.chase-filters a { display: inline-flex; align-items: center; gap: 6px; padding: 2px 7px; border-radius: 5px; background: #fff3d7; color: #774912; font-size: 12px; }
.chase-filters a:hover { text-decoration: underline; }
.purchase-reminder {
  display: flex; gap: 6px; align-items: center; min-height: 36px; margin-top: 7px; padding: 6px 9px;
  color: #92400e; background: #fff7ed; border: 1px solid #fed7aa; border-radius: 6px; font-size: 13px;
}
.purchase-reminder span { flex: 1; min-width: 0; overflow-wrap: anywhere; }
.purchase-reminder strong { font-variant-numeric: tabular-nums; white-space: nowrap; }
.purchase-reminder:hover { background: #ffedd5; }
.purchase-reminder:focus-visible { outline: 2px solid var(--ring); outline-offset: 2px; }
@media (max-width: 700px) { .purchase-reminder { min-height: 44px; } }
.dashboard-stock { display: inline-flex; align-items: center; flex-wrap: wrap; gap: 4px 7px; min-height: 36px; padding-inline: 9px; border-radius: 7px; color: var(--muted-foreground); font-size: 12px; }
.dashboard-stock svg, .dashboard-stock strong { color: var(--primary); }
.dashboard-stock strong { font-size: 13px; white-space: nowrap; font-variant-numeric: tabular-nums; }
.dashboard-stock:hover { background: var(--accent); }
.approval-count { padding: 1px 7px; border-radius: 999px; background: var(--muted); color: var(--muted-foreground); font-size: .75rem; }
.approval-count[data-pending="true"] { color: #9f2331; background: #ffe8ec; }
@media (min-width: 768px) {
  .fabric-dashboard :deep(.warehouse-dashboard-panels) { grid-auto-rows: 1fr; }
  .fabric-dashboard :deep(.warehouse-todo) { min-block-size: clamp(160px, 50svh - 208px, 248px); }
  .fabric-dashboard :deep(.warehouse-todo-before + .warehouse-todo-empty) { padding-block-end: 44px; }
  .delivery-panel :deep(.warehouse-todo-list) { padding-top: 20px; }
}
@media (max-width: 639px) {
  .fabric-dashboard :deep(.warehouse-dashboard-actions) { width: 100%; }
  .dashboard-stock { order: -1; width: 100%; padding-inline: 0; }
  .fabric-dashboard :deep(.warehouse-todo-row) { min-height: 44px; }
}
</style>
