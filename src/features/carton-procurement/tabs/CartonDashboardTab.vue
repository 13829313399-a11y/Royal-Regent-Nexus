<script setup lang="ts">
import CartonSupplierChangeTasks from '@/components/CartonSupplierChangeTasks.vue'
import { AlertTriangle, Bell, Boxes, CalendarClock, ClipboardCheck, ChevronDown } from '@lucide/vue'
import { RouterLink } from 'vue-router'
import type { DashboardTabModel } from '@/views/CartonProcurementView.vue'

const props = defineProps<{ model: DashboardTabModel }>()
const {
  pendingSplitOrders, dashboardActive, dashboardData, openOrderSplit, setActiveTab,
  businessAlertSummary, dashboardReadStatus, canReviewSupplierDeliveries, dashboardAuxReady,
  supplierReminderLoading, pendingSupplierReminders, supplierReminderError,
  supplierReminderTotal, canReadRegularCarton, openBusinessAlertDetails,
  businessAlertCategories, backendLoading, apiConnected, businessAlertCategorySummary,
  dashboardBusinessReminders, businessAlertLabel, businessAlertActionBusy,
  openBusinessAlertOrder, businessAlertActionLabel, supplierChangeOpen,
  supplierChangeCountLabel, openSupplierNotices, supplierNoticeChips, supplierNoticeFilter,
  supplierNoticeCount, supplierChangeState, promiseChangeError, promiseNotices,
  promiseChangeLoading, promiseNoticeTotal, promiseNoticeMore, openPromiseOrder,
  promiseAcking, canUseSharedCartonActions, acknowledgePromise, promiseLate, openLatePromiseOrders, loadPromiseChanges,
  supplierChangeContext, supplierChangeShowClosed, selectedFactoryId, supplierTaskFilter,
  supplierChangePendingHandler, loadSupplierReminders, supplierReminderRoute,
  openFollowUpOrders, pendingOrderCount, openDashboardSchedule, weeklyAttentionCount,
  inventoryBalanceSummary, stocktakeReviewCount, openStocktakeDocument, elements,
} = props.model
</script>

<template>
  <section class="flex min-w-0 flex-1 flex-col gap-4">
    <article v-if="pendingSplitOrders.length" class="rounded-xl border-2 border-amber-300 bg-amber-50 p-4">
      <h2 class="font-bold text-amber-900">拆单待仓库确认 · {{ dashboardActive ? dashboardData!.pending_split_count : pendingSplitOrders.length }} 张原订单</h2>
      <p class="mt-1 text-xs text-amber-800">核对尚未领用的库存及新合同去向后确认归属。待确认方案会阻止相关订单继续入库。</p>
      <div v-for="order in pendingSplitOrders" :key="order.id" class="mt-3 flex flex-wrap items-center justify-between gap-3 text-sm"><span>{{ order.customer_name }} · {{ order.contract_no }} · {{ order.item_no }}</span><button type="button" class="rounded-lg bg-amber-700 px-4 py-2 text-xs font-bold text-white" @click="openOrderSplit(order.order_no)">核对拆单</button></div>
      <button v-if="dashboardActive && dashboardData!.pending_split_count > 3" type="button" class="mt-2 text-xs font-bold text-amber-800" @click="setActiveTab('orders')">前往订单台账查看全部待确认拆单</button>
    </article>
    <section aria-label="工作待办提醒" class="flex flex-1 flex-col overflow-hidden rounded-xl border-2 border-amber-300 bg-white shadow-[0_8px_24px_-16px_rgba(180,83,9,0.45)]">
      <div class="flex flex-wrap items-center justify-between gap-3 bg-gradient-to-r from-amber-100 via-amber-50 to-teal-50 px-4 py-3 sm:px-5">
        <div class="flex items-center gap-3">
          <span class="flex size-10 shrink-0 items-center justify-center rounded-xl bg-amber-600 text-white"><Bell class="size-5" aria-hidden="true" /></span>
          <div>
            <h2 class="text-base font-bold text-slate-950">今日待办 · 先看这里</h2>
            <p id="dashboard-customer-scope" class="text-[11px] text-slate-600">客户筛选适用于排期、订单和库存。供应商待办及盘点待复核按当前厂区汇总。</p>
          </div>
        </div>
        <div class="flex flex-wrap items-center gap-2 text-[11px] font-bold" aria-live="polite">
          <span class="rounded-full bg-red-600 px-3 py-1 text-white">业务排期 {{ dashboardActive ? businessAlertSummary.total : dashboardReadStatus }}</span>
          <span v-if="canReviewSupplierDeliveries" class="rounded-full bg-teal-700 px-3 py-1 text-white">供应商送货 {{ (!dashboardAuxReady || supplierReminderLoading) && !pendingSupplierReminders.length ? '读取中' : supplierReminderError && !pendingSupplierReminders.length ? '暂不可用' : supplierReminderTotal }}</span>
        </div>
      </div>
      <div class="grid flex-1 gap-3 p-3 sm:p-4" :class="{ 'lg:grid-cols-2': canReadRegularCarton || canReviewSupplierDeliveries }">
        <div aria-label="业务排期提醒" class="min-w-0 rounded-xl border border-amber-200 bg-amber-50/50 p-3">
          <div class="flex items-center justify-between gap-2">
            <h3 class="font-bold text-amber-950">业务排期提醒</h3>
            <button type="button" class="text-[11px] font-bold text-amber-800 hover:underline" @click="openBusinessAlertDetails()">查看全部</button>
          </div>
          <div role="group" aria-label="业务提醒分类" class="mt-3 flex flex-wrap gap-2">
            <button v-for="category in businessAlertCategories" :key="category.kind" type="button" :aria-label="category.label" :disabled="backendLoading || !apiConnected" class="inline-flex items-center gap-1.5 whitespace-nowrap rounded-md bg-amber-100/80 px-2.5 py-1.5 text-[11px] text-amber-800 transition hover:bg-amber-200 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-amber-700 disabled:cursor-wait" @click="openBusinessAlertDetails(category.kind)">
              <span>{{ category.label }}</span>
              <strong class="text-[12px] tabular-nums">{{ dashboardActive ? businessAlertCategorySummary[category.key] : '—' }}</strong>
            </button>
          </div>
          <p v-if="!dashboardActive" role="status" class="mt-3 text-xs text-slate-500">业务排期提醒{{ dashboardReadStatus }}</p>
          <p v-else-if="!dashboardBusinessReminders.length" class="mt-3 text-xs text-slate-500">当前没有待处理的业务排期提醒。</p>
          <div v-else class="mt-2 divide-y divide-amber-100">
            <div v-for="alert in dashboardBusinessReminders.slice(0, 3)" :key="alert.id" class="flex flex-wrap items-center justify-between gap-2 py-2">
              <div class="min-w-0 flex-1"><div class="truncate text-xs font-semibold text-slate-900">{{ businessAlertLabel(alert) }} · {{ alert.customerName }} · {{ alert.contractNo || '合同待识别' }}</div><div class="truncate text-[10px] text-slate-600">{{ alert.itemNo || '货号待识别' }} · {{ alert.reminder?.deadline ? `最迟下单 ${alert.reminder.deadline}` : alert.alertNo }}</div></div>
              <button type="button" :disabled="businessAlertActionBusy" class="rounded-lg border border-amber-300 bg-white px-2.5 py-1.5 text-[11px] font-bold text-amber-900 hover:bg-amber-100 disabled:opacity-40" @click="openBusinessAlertOrder(alert)">{{ businessAlertActionLabel(alert) }}</button>
            </div>
          </div>
          <p v-if="businessAlertSummary.total > 3" class="mt-2 text-[10px] text-amber-800">另有 {{ businessAlertSummary.total - 3 }} 条，点击“查看全部”查看明细。</p>
        </div>
        <div v-if="canReadRegularCarton || canReviewSupplierDeliveries" aria-label="供应商待办" class="min-w-0 rounded-xl border border-teal-200 bg-teal-50/50 p-3">
          <section v-if="canReadRegularCarton" aria-label="供应商变更通知" class="min-w-0">
            <div class="flex flex-wrap items-start justify-between gap-2">
              <button type="button" aria-controls="dashboard-supplier-change-content" :aria-expanded="supplierChangeOpen" class="flex min-w-0 flex-1 flex-wrap items-center justify-between gap-2 text-left focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-700" @click="supplierChangeOpen = !supplierChangeOpen">
                <span class="font-bold text-teal-950">供应商变更通知</span>
                <span class="inline-flex items-center gap-2 text-[11px] font-semibold text-teal-800"><span aria-live="polite">{{ supplierChangeCountLabel }}</span><ChevronDown class="size-4 transition-transform motion-reduce:transition-none" :class="{ 'rotate-180': supplierChangeOpen }" aria-hidden="true" /></span>
              </button>
              <button type="button" aria-controls="dashboard-supplier-change-content" class="shrink-0 text-[11px] font-bold text-teal-800 hover:underline" @click="openSupplierNotices()">查看全部</button>
            </div>
            <div role="group" aria-label="变更通知分类" class="mt-3 flex flex-wrap gap-2">
              <button v-for="chip in supplierNoticeChips" :key="chip.filter" type="button" aria-controls="dashboard-supplier-change-content" :aria-pressed="supplierChangeOpen && supplierNoticeFilter === chip.filter" class="inline-flex items-center gap-1.5 rounded-md border border-transparent px-2.5 py-1.5 text-[11px] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-700" :class="supplierChangeOpen && supplierNoticeFilter === chip.filter ? 'border-teal-800 bg-teal-700 text-white' : 'bg-teal-100/80 text-teal-800 hover:border-teal-500'" @click="openSupplierNotices(chip.filter)">
                <span>{{ chip.label }}</span><strong class="text-[12px] tabular-nums">{{ supplierNoticeCount(chip.filter) }}</strong>
              </button>
            </div>
            <p v-if="(supplierChangeState.error || promiseChangeError) && !supplierChangeOpen" role="alert" class="py-2 text-xs text-red-700">部分通知读取失败，请展开后刷新核对。</p>
            <div id="dashboard-supplier-change-content" v-show="supplierChangeOpen" class="mt-3 border-t border-teal-100 pt-3">
              <div v-if="(!supplierNoticeFilter || supplierNoticeFilter === 'promise') && (supplierNoticeFilter === 'promise' || promiseNotices.length || promiseChangeError || promiseChangeLoading)" class="mb-3 space-y-2 rounded-lg border border-amber-200 bg-amber-50 p-2" aria-label="承诺与改期提醒">
                <p class="text-[11px] font-bold text-amber-900">承诺与改期 · {{ supplierNoticeCount('promise') }}<template v-if="!promiseChangeError && promiseNoticeTotal !== null"> 项待确认收到<span v-if="promiseNoticeMore" class="ml-2 font-normal">已显示 {{ promiseNotices.length }} 项</span></template></p>
                <p v-if="promiseChangeError" role="alert" class="text-[11px] text-red-700">读取失败：{{ promiseChangeError }}</p>
                <p v-else-if="!promiseChangeLoading && !promiseNotices.length" class="text-[11px] text-slate-600">当前没有待确认收到的承诺提醒。</p>
                <template v-if="!promiseChangeError">
                <div v-for="notice in promiseNotices" :key="notice.key" class="flex flex-wrap items-center justify-between gap-2 rounded bg-white px-2 py-1.5 text-[11px]">
                  <span class="min-w-0 break-words [overflow-wrap:anywhere]"><b>{{ notice.text }}</b><span class="ml-2 text-slate-600">{{ notice.detail }}</span></span>
                  <span class="flex shrink-0 items-center gap-2"><button type="button" class="underline" @click="openPromiseOrder(notice.orderNo)">查看订单</button><button v-if="canUseSharedCartonActions" type="button" :disabled="promiseAcking === notice.key" class="rounded bg-amber-700 px-2 py-1 font-bold text-white disabled:opacity-40" @click="acknowledgePromise(notice)">确认收到</button></span>
                </div>
                <button v-if="promiseLate.some(row => row.source_kind !== 'REPLENISHMENT')" type="button" class="text-[10px] font-bold text-amber-800 underline" @click="openLatePromiseOrders">筛选普通订单承诺晚于计划</button>
                <button v-if="promiseNoticeMore" type="button" :disabled="promiseChangeLoading || Boolean(promiseAcking)" class="ml-3 rounded border border-amber-300 bg-white px-2 py-1 text-[11px] font-semibold text-amber-900 disabled:opacity-40" @click="loadPromiseChanges(true)">{{ promiseChangeLoading ? '正在读取…' : '加载更多承诺与改期提醒' }}</button>
                </template>
                <button v-if="supplierNoticeFilter === 'promise' || promiseChangeError" type="button" :disabled="promiseChangeLoading || Boolean(promiseAcking)" class="ml-3 text-[11px] font-bold text-amber-800 underline disabled:opacity-40" @click="loadPromiseChanges()">重新读取提醒</button>
              </div>
              <CartonSupplierChangeTasks v-if="dashboardAuxReady" v-show="supplierNoticeFilter !== 'promise'" :key="supplierChangeContext" :ref="elements.supplierChangeTasksRef" v-model:show-closed="supplierChangeShowClosed" internal read-only embedded :factory-id="selectedFactoryId" :viewer-key="supplierChangeContext" :task-filter="supplierTaskFilter" @pending-state="supplierChangePendingHandler" />
            </div>
          </section>
          <div v-if="canReviewSupplierDeliveries" aria-label="供应商送货待核实" class="min-w-0" :class="{ 'mt-3 border-t border-teal-100 pt-3': canReadRegularCarton }">
            <div class="flex items-center justify-between gap-2">
              <h3 class="font-bold text-teal-950">供应商送货待核实</h3>
              <RouterLink :to="{ path: '/modules/pmc-warehouse/carton-procurement', query: { factory: selectedFactoryId, tab: 'receipts', receipt_page: 'supplier' } }" class="text-[11px] font-bold text-teal-800 hover:underline">查看全部</RouterLink>
            </div>
            <p v-if="supplierReminderError" role="alert" class="mt-3 text-xs text-red-700">送货提醒暂未更新：{{ supplierReminderError }} <button type="button" class="font-bold underline" @click="loadSupplierReminders">重试</button></p>
            <p v-if="(!dashboardAuxReady || supplierReminderLoading) && !pendingSupplierReminders.length" class="mt-3 text-xs text-slate-500">正在读取本厂区送货提醒…</p>
            <p v-else-if="!supplierReminderError && !pendingSupplierReminders.length" class="mt-3 text-xs text-slate-500">本厂区当前没有待核实的供应商送货单。</p>
            <div v-if="pendingSupplierReminders.length" class="mt-2 divide-y divide-teal-100">
              <div v-for="shipment in pendingSupplierReminders.slice(0, 3)" :key="shipment.id" class="flex flex-wrap items-center justify-between gap-2 py-2">
                <div class="min-w-0 flex-1"><div class="truncate text-xs font-semibold text-slate-900">送货单 {{ shipment.delivery_note_no }} · {{ shipment.requires_correction ? '待更正验收' : '待核实收料' }}</div><div class="truncate text-[10px] text-slate-600">送货日期 {{ shipment.delivery_date }}{{ shipment.requires_correction ? ' · 原收料已冲销，请重新核实' : ' · 请核对本厂区实际到货' }}</div></div>
                <RouterLink :to="supplierReminderRoute(shipment)" class="rounded-lg bg-teal-700 px-2.5 py-1.5 text-[11px] font-bold text-white hover:bg-teal-800">{{ shipment.requires_correction ? '更正验收' : '核实收料' }}</RouterLink>
              </div>
            </div>
            <p v-if="supplierReminderTotal > 3" class="mt-2 text-[10px] text-teal-800">另有 {{ supplierReminderTotal - 3 }} 张待核实送货单。</p>
          </div>
        </div>
      </div>
    </section>
    <div class="grid gap-3 sm:grid-cols-2 xl:grid-cols-4 xl:gap-4">
      <button type="button" aria-label="查看待跟进订单" class="rounded-xl border border-slate-200 bg-white p-4 text-left shadow-sm hover:border-teal-300 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-700" @click="openFollowUpOrders">
        <div class="flex items-center justify-between text-[11px] font-semibold text-slate-500">
          待跟进订单
          <ClipboardCheck class="size-4 text-teal-600" aria-hidden="true" />
        </div>
        <div class="mt-2 text-3xl font-bold tabular-nums text-slate-950">{{ dashboardActive ? pendingOrderCount : '—' }}</div>
        <p class="mt-1 text-[11px] text-slate-400">查看当前客户范围内仍需跟进的订单</p>
      </button>
      <button type="button" aria-label="查看本周核对与提醒" class="rounded-xl border border-slate-200 bg-white p-4 text-left shadow-sm hover:border-teal-300 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-700" @click="openDashboardSchedule">
        <div class="flex items-center justify-between text-[11px] font-semibold text-slate-500">
          本周核对与提醒
          <CalendarClock class="size-4 text-amber-600" aria-hidden="true" />
        </div>
        <div class="mt-2 text-3xl font-bold tabular-nums text-slate-950">{{ !canReadRegularCarton ? '无权查看' : dashboardActive ? weeklyAttentionCount : dashboardReadStatus }}</div>
        <p class="mt-1 text-[11px] text-slate-400">查看当前筛选范围内需处理的有效排期</p>
      </button>
      <button type="button" aria-label="查看当前库存结存" class="rounded-xl border border-slate-200 bg-white p-4 text-left shadow-sm hover:border-teal-300 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-700" @click="setActiveTab('inventory')">
        <div class="flex items-center justify-between text-[11px] font-semibold text-slate-500">
          当前库存结存
          <Boxes class="size-4 text-blue-600" aria-hidden="true" />
        </div>
        <div aria-label="看板库存数量合计" class="mt-2 break-words text-2xl font-bold tabular-nums text-slate-950">{{ dashboardActive ? inventoryBalanceSummary : '—' }}</div>
        <p class="mt-1 text-[11px] text-slate-400">后端在线时取自不可变库存流水</p>
      </button>
      <button type="button" aria-label="查看库存盘点" class="rounded-xl border border-slate-200 bg-white p-4 text-left shadow-sm hover:border-teal-300 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-700" @click="openStocktakeDocument()">
        <div class="flex items-center justify-between text-[11px] font-semibold text-slate-500">
          盘点待复核
          <AlertTriangle class="size-4 text-red-600" aria-hidden="true" />
        </div>
        <div class="mt-2 text-3xl font-bold tabular-nums text-slate-950">{{ stocktakeReviewCount ?? '—' }}</div>
        <p class="mt-1 text-[11px] text-slate-400">已入账且仍有差异待复核的盘点单</p>
      </button>
    </div>

  </section>
</template>
