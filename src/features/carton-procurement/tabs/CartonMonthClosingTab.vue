<script setup lang="ts">
import { useMonthlyReturnContext, type MonthlyReturnContext } from '../monthlyReturn'
import CartonFilterBar from '@/components/CartonFilterBar.vue'
import CartonSettlementOverview from '@/components/CartonSettlementOverview.vue'
import CartonSupplierReturns from '@/components/CartonSupplierReturns.vue'
import CartonPayables from '@/components/CartonPayables.vue'
import CartonInventoryMonthReport from './CartonInventoryMonthReport.vue'
import { computed, shallowRef, watch } from 'vue'
import { cartonStocktakeApi, type PendingStocktakeReview } from '@/api/cartonStocktake'
import { getApiErrorMessage } from '@/lib/http'
import type { MonthClosingTabModel } from '@/views/CartonProcurementView.vue'

const props = defineProps<{ model: MonthClosingTabModel }>()
const {
  closingNavigation, closingView, selectClosingView, selectedFactoryId, specialViewerKey,
  moneyReference, monthlyPeriod, monthlyCurrency, monthlySearch, inventoryReportRefreshKey,
  apiConnected, openPriceCorrection, openMonthlyReceipt, openMonthlyReturn, returnSearch,
  monthlyReturnSource, payablesSearch, closingQueryPeriod, openStocktakeDocument, setActiveTab,
  closingStatusFilter, selectedCustomer, globalSearch, customerFilterOptions, closingPeriod,
  closingBusyId, canManageClosingPrices, generateClosingSnapshot, visibleClosings,
  closingQuantityText, formatMoney, closingRecord, toneClass, closingButtonDisabled,
  closingButtonHint, advanceClosing, closingButtonLabel, canFinalizeClosing,
  openClosingDecision, closingRecords, openPriceConfirmation, stocktakePriceLabel, elements,
} = props.model
const { returnContext, clearReturnContext } = useMonthlyReturnContext([
  selectedFactoryId, specialViewerKey, monthlyPeriod, monthlyCurrency,
  () => closingView.value === 'RETURNS' || closingView.value === 'OVERVIEW',
])
async function openReturnFromMonth(factory: string, id: string, refundId?: string, context?: MonthlyReturnContext) {
  if (factory !== selectedFactoryId.value) return
  const viewer = specialViewerKey.value
  const period = monthlyPeriod.value
  const currency = monthlyCurrency.value
  await openMonthlyReturn(factory, id, refundId)
  if (closingView.value === 'RETURNS' && monthlyReturnSource.value?.id === id
    && monthlyReturnSource.value.refundId === refundId && selectedFactoryId.value === factory
    && viewer === specialViewerKey.value && period === monthlyPeriod.value && currency === monthlyCurrency.value) {
    returnContext.value = context
  }
}
function closeReturnSource() {
  clearReturnContext()
  monthlyReturnSource.value = null
}
const reportPeriod = computed(() => closingQueryPeriod.value || monthlyPeriod.value)
function generateReportPeriod() {
  closingPeriod.value = reportPeriod.value
  return generateClosingSnapshot()
}
const stocktakes = shallowRef<PendingStocktakeReview[]>([])
const stocktakeError = shallowRef('')
watch([selectedFactoryId, closingView, closingQueryPeriod, inventoryReportRefreshKey, specialViewerKey], (_, __, onCleanup) => {
  const controller = new AbortController()
  onCleanup(() => controller.abort())
  stocktakes.value = []; stocktakeError.value = ''
  if (closingView.value !== 'INVENTORY') return
  void cartonStocktakeApi.pendingReviews(selectedFactoryId.value, closingQueryPeriod.value, controller.signal).then(rows => {
    if (!controller.signal.aborted) stocktakes.value = rows
  }).catch(error => {
    if (!controller.signal.aborted) stocktakeError.value = getApiErrorMessage(error)
  })
}, { immediate: true })
</script>

<template>
  <section class="space-y-4">
    <nav aria-label="月结对账子页面" class="flex flex-wrap gap-2 rounded-xl border bg-white p-2 text-xs">
      <button v-for="tab in closingNavigation" :key="tab.id" type="button" :aria-pressed="closingView === tab.id"
        class="min-h-9 rounded-md px-3 font-semibold" :class="closingView === tab.id ? 'bg-teal-700 text-white' : 'hover:bg-slate-100'"
        @click="selectClosingView(tab.id)">{{ tab.label }}</button>
      <button type="button" :aria-pressed="closingView === 'INVENTORY'" class="ml-auto min-h-9 rounded-md border px-3 text-slate-700" @click="selectClosingView('INVENTORY')">仓库内部 · 库存成本月结</button>
    </nav>
    <CartonSettlementOverview v-if="closingView === 'OVERVIEW'" :factory-id="selectedFactoryId" :viewer-key="specialViewerKey" :money-reference="moneyReference"
      v-model:period="monthlyPeriod" v-model:currency="monthlyCurrency" v-model:search="monthlySearch" :refresh-key="inventoryReportRefreshKey"
      :read-only="!apiConnected" @open-price="openPriceCorrection" @open-receipt="openMonthlyReceipt" :return-context="returnContext" @return-restored="clearReturnContext"
      @open-return="openReturnFromMonth" />
    <CartonSupplierReturns v-if="closingView === 'RETURNS'" :factory-id="selectedFactoryId" internal :viewer-key="specialViewerKey"
      v-model:search="returnSearch" :source-id="monthlyReturnSource?.id" :refund-id="monthlyReturnSource?.refundId"
      :from-monthly="!!returnContext" @return-monthly="selectClosingView('OVERVIEW')" @close-source="closeReturnSource" />
    <button v-if="closingView === 'PAYABLES'" type="button" class="carton-workspace-button" @click="selectClosingView('OVERVIEW')">返回本月对账</button>
    <CartonPayables :read-only="!apiConnected" :ref="elements.payablesRef" v-if="closingView === 'PAYABLES'" :factory-id="selectedFactoryId" internal :viewer-key="specialViewerKey" v-model:search="payablesSearch" />
    <template v-if="closingView === 'INVENTORY'">
    <p v-if="stocktakeError" role="alert" class="rounded-lg bg-amber-50 p-3 text-sm text-amber-950">盘点复核读取失败。{{ stocktakeError }}</p>
    <section v-else-if="stocktakes.length" aria-label="盘点待核实" class="rounded-lg border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
      <strong>{{ closingQueryPeriod || '全部月份' }}盘点待核实</strong>
      <div v-for="row in stocktakes" :key="row.id" class="mt-2 flex flex-wrap items-center justify-between gap-2 text-xs">
        <span>{{ row.date }} · {{ row.id }} · {{ row.pending_count }} 条差异待复核</span>
        <button type="button" class="carton-workspace-button" :aria-label="`打开盘点单 ${row.id}`" @click="openStocktakeDocument(row.id)">打开盘点单</button>
      </div>
    </section>
    <CartonFilterBar label="月结记录筛选">
      <label>客户<select v-model="selectedCustomer" aria-label="客户筛选" class="h-9 rounded-lg border bg-white px-3 text-xs"><option v-for="customer in customerFilterOptions" :key="customer" :value="customer">{{ customer }}</option></select></label>
      <label>查询月份 <input v-model="closingQueryPeriod" aria-label="月结查询月份" type="month" class="h-9 rounded-lg border px-3"></label>
      <label>快照状态<select v-model="closingStatusFilter" aria-label="月结状态筛选" class="h-9 rounded-lg border px-3"><option value="ALL">全部状态</option><option value="OPEN">待处理</option><option value="LOCKED">已锁账</option></select></label>
      <template #actions>
        <button type="button" @click="closingQueryPeriod = ''; closingStatusFilter = 'ALL'; selectedCustomer = '全部客户'; globalSearch = ''">清空筛选</button>
      </template>
      <template #footer><span class="text-slate-500">{{ closingQueryPeriod || '全部月份' }} · 查询不会生成或修改月结。月份留空时，快照显示全部月份，实时报表显示 {{ reportPeriod }}。</span></template>
    </CartonFilterBar>
    <CartonInventoryMonthReport :factory-id="selectedFactoryId" :viewer-key="specialViewerKey" :connected="apiConnected"
      :period="reportPeriod" :refresh-key="inventoryReportRefreshKey" :customer="selectedCustomer" :search="globalSearch" />
    <div class="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-600">
      <p><strong>期间库存月结核对页</strong> · 当月可以核对确认并继续收发货，月底结束后再由主管锁账。</p>
      <button type="button" class="font-bold text-teal-700" @click="setActiveTab('inventory')">去实时库存台账 →</button>
    </div>
    <div class="grid gap-3 md:grid-cols-[2fr_1fr_1fr]">
      <article class="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <strong class="text-sm">{{ reportPeriod }} · 整厂月结</strong>
          <button type="button" :disabled="Boolean(closingBusyId) || !apiConnected || !canManageClosingPrices || !reportPeriod"
            :title="!apiConnected ? '后端未连接' : !canManageClosingPrices ? '需要月结管理权限' : '按月份生成或更新整厂草稿'"
            class="h-9 rounded-lg bg-teal-700 px-3 text-xs font-bold text-white disabled:cursor-not-allowed disabled:opacity-50"
            @click="generateReportPeriod">{{ closingBusyId === 'generate' ? '生成中…' : '生成月结草稿' }}</button>
        </div>
        <p class="mt-2 text-xs leading-5 text-slate-600">生成范围为整厂所有客户和币种，不受筛选影响。未锁账记录将重置为草稿，需重新核对确认。已锁账记录保留。</p>
      </article>
      <article aria-label="库存月结记录统计" class="rounded-xl border border-slate-200 bg-white p-4 shadow-sm"><div class="text-[11px] text-slate-500">月结记录</div><div class="mt-2 text-2xl font-bold">{{ visibleClosings.length }} 份</div><div class="mt-1 text-[10px] text-slate-400">按月份、客户及币种分别统计</div></article>
      <article aria-label="库存月结待处理统计" class="rounded-xl border border-amber-200 bg-amber-50 p-4 shadow-sm"><div class="text-[11px] font-bold text-amber-800">待处理记录</div><div class="mt-2 text-2xl font-bold text-amber-900">{{ visibleClosings.filter((row) => row.status !== '已锁账').length }} 份</div><div class="mt-1 text-[10px] text-amber-700">草稿、待核对或已核对确认的月结记录</div></article>
    </div>
    <div class="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
      <div class="border-b border-slate-200 px-4 py-3"><h2 class="font-bold text-slate-950">客户月结汇总快照</h2><p class="mt-1 text-[11px] text-slate-500">期末 = 期初 + 入库 − 出库 + 调整；库存金额按移动加权成本计算。缺价或计价异常处理后才能确认、锁账。</p></div>
      <div class="overflow-x-auto carton-table-wrap">
        <table class="min-w-[1220px] w-full text-left carton-table-fit">
          <thead class="bg-slate-50 text-[10px] font-bold text-slate-500"><tr><th class="px-4 py-3">客户</th><th class="px-4 py-3">期间</th><th class="px-4 py-3 text-right">期初</th><th class="px-4 py-3 text-right">入库</th><th class="px-4 py-3 text-right">出库</th><th class="px-4 py-3 text-right">调整</th><th class="px-4 py-3 text-right">期末</th><th class="px-4 py-3 text-right">期末金额</th><th class="px-4 py-3">对账状态</th><th class="px-4 py-3">操作</th></tr></thead>
          <tbody class="divide-y divide-slate-100">
            <tr v-for="row in visibleClosings" :key="row.id" class="hover:bg-slate-50/80">
              <td data-label="客户" class="px-4 py-3 font-bold">{{ row.customer || closingRecord(row.id)?.customer_code || '未标明客户' }}</td><td data-label="期间" class="px-4 py-3">{{ row.period }}</td><td data-label="期初" class="px-4 py-3 text-right tabular-nums"><span class="whitespace-pre-line">{{ closingQuantityText(row.id, 'opening_quantity') }}</span></td><td data-label="入库" class="px-4 py-3 text-right text-emerald-700 tabular-nums"><span class="whitespace-pre-line">{{ closingQuantityText(row.id, 'inbound_quantity') }}</span></td><td data-label="出库" class="px-4 py-3 text-right text-blue-700 tabular-nums"><span class="whitespace-pre-line">{{ closingQuantityText(row.id, 'outbound_quantity') }}</span></td><td data-label="调整" class="px-4 py-3 text-right tabular-nums"><span class="whitespace-pre-line">{{ closingQuantityText(row.id, 'adjustment_quantity') }}</span></td><td data-label="期末" class="px-4 py-3 text-right text-[14px] font-bold tabular-nums"><span class="whitespace-pre-line">{{ closingQuantityText(row.id, 'ending_quantity') }}</span></td><td data-label="期末金额" class="px-4 py-3 text-right"><div class="font-semibold tabular-nums">{{ formatMoney(row.endingAmount, row.currency) }}</div><p v-if="moneyReference(row.endingAmount, row.currency)" class="mt-1 text-xs text-teal-700">{{ moneyReference(row.endingAmount, row.currency) }}</p><div class="mt-0.5 text-[9px] font-bold text-slate-400">{{ row.currency }}</div><div v-if="closingRecord(row.id)?.pricing_issues?.length" class="mt-1 text-xs font-semibold text-amber-700">暂估金额 · 待核价</div></td><td data-label="对账状态" class="px-4 py-3"><span class="rounded-full px-2 py-0.5 text-[10px] font-bold ring-1 ring-inset" :class="toneClass(row.tone)">{{ row.status }}</span></td><td data-label="操作" class="px-4 py-3"><button type="button" :disabled="closingButtonDisabled(row.id)" :title="closingButtonHint(row.id)" class="h-8 rounded-lg border border-teal-200 bg-white px-3 text-[11px] font-bold text-teal-700 disabled:cursor-not-allowed disabled:border-slate-200 disabled:text-slate-400" @click="advanceClosing(row.id)">{{ closingBusyId === row.id ? '处理中…' : closingButtonLabel(row.id) }}</button><button v-if="closingRecord(row.id)?.status === 'LOCKED' && canFinalizeClosing" type="button" :disabled="Boolean(closingBusyId)" class="ml-2 h-8 rounded-lg border border-amber-300 px-3 text-xs font-bold text-amber-800" @click="openClosingDecision(closingRecord(row.id)!, 'UNLOCK')">解锁重核</button><p class="mt-1 max-w-52 text-[10px] text-slate-500">{{ closingButtonHint(row.id) }}</p></td>
            </tr>
            <tr v-if="visibleClosings.length === 0"><td colspan="10" class="px-4 py-12 text-center text-slate-400">没有符合当前筛选条件的月结记录；可先选择期间生成草稿</td></tr>
          </tbody>
        </table>
      </div>
      <div class="border-t border-slate-200 px-4 py-3"><p class="text-[11px] text-slate-500">核对流程：草稿 → 待核对 → 核对确认，期间可以正常收发货。月份结束后由主管最终锁账；误锁需填写原因解锁，并重新核对。</p></div>
    </div>
    <div v-for="closing in closingRecords.filter((row) => visibleClosings.some((visible) => visible.id === row.id) && row.status !== 'LOCKED' && row.pricing_issues?.length)" :key="`pricing-${closing.id}`" class="rounded-xl border border-amber-200 bg-amber-50 p-4">
      <h3 class="text-sm font-bold text-amber-900">{{ closing.customer_name || closing.customer_code || '未标明客户' }} · {{ closing.period }} · {{ closing.currency }} 待核价</h3>
      <p class="mt-1 text-xs text-amber-800">以下记录会影响库存金额，处理完成前不能确认或锁账。补价将保留原始记录，并重新核对相关月结。</p>
      <div v-for="issue in closing.pricing_issues" :key="issue.movement_id + issue.message" class="mt-3 flex flex-wrap items-center justify-between gap-3 rounded-lg bg-white p-3 text-xs">
        <div class="min-w-0 break-all">
          <div class="font-semibold">{{ issue.document_no }} · {{ issue.item_no }} · {{ issue.packaging_type }}</div>
          <div v-if="issue.gain_quantity" class="mt-1 font-medium">{{ stocktakePriceLabel(issue) }}</div>
          <div class="mt-1 text-slate-500">{{ issue.occurred_at.slice(0, 10) }} · {{ issue.message }}</div>
        </div>
        <button v-if="issue.can_price && issue.receipt_line_id" type="button" :disabled="!apiConnected" class="h-8 rounded-lg border px-3 font-semibold disabled:opacity-40" @click="openPriceCorrection(issue.receipt_line_id)">核价 / 改价</button>
        <button v-else-if="issue.can_price && (issue.source_type === 'HISTORY_INVENTORY' || issue.source_type === 'STOCKTAKE')" type="button" :disabled="!apiConnected || !canManageClosingPrices" class="h-8 rounded-lg border border-amber-300 px-3 font-semibold text-amber-800 disabled:opacity-40" @click="openPriceConfirmation(issue)">{{ issue.source_type === 'STOCKTAKE' ? '盘盈补价' : '期初库存补价' }}</button>
      </div>
    </div>
    </template>
  </section>
</template>
