<script setup lang="ts">
import CartonFilterBar from '@/components/CartonFilterBar.vue'
import type { BusinessAlertsTabModel } from '@/views/CartonProcurementView.vue'

const props = defineProps<{ model: BusinessAlertsTabModel }>()
const {
  setActiveTab, selectedFactoryId, selectedCustomer, globalSearch, businessAlertStatusFilter,
  businessAlertKindFilter, dashboardActive, dashboardAlertTotal, dashboardReadStatus,
  visibleBusinessOrderAlerts, businessAlertClass, businessAlertLabel,
  businessAlertStatusLabel, orderStatusLabel, formatNumber, businessAlertActionBusy,
  businessAlertActionLabel, openBusinessAlertOrder, openAlertSource,
  dashboardPageCount, dashboardPage, backendLoading,
} = props.model
</script>

<template>
  <section class="space-y-4">
    <div class="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white px-4 py-3">
      <h2 class="text-[14px] font-bold text-slate-950">业务排期提醒明细</h2>
      <button type="button" class="rounded-lg border border-slate-200 px-3 py-2 text-xs font-semibold text-slate-600 hover:border-teal-300 hover:text-teal-700" @click="setActiveTab('dashboard')">返回工作看板</button>
    </div>
    <article id="business-order-alerts" aria-label="业务排期提醒明细" data-testid="business-order-collaboration-panel" class="scroll-mt-32 overflow-hidden rounded-xl border border-teal-200 bg-white shadow-sm">
      <CartonFilterBar label="业务排期提醒筛选">
        <label class="space-y-1"><span class="block text-[9px] font-bold text-slate-500">处理状态</span><select v-model="businessAlertStatusFilter" aria-label="业务提醒处理状态" class="h-8 rounded-lg border border-slate-200 bg-white px-2.5 text-[10px] font-semibold"><option value="ACTIONABLE">待处理 / 处理中</option><option value="ALL">全部状态</option></select></label>
        <label class="space-y-1"><span class="block text-[9px] font-bold text-slate-500">提醒类型</span><select v-model="businessAlertKindFilter" aria-label="业务提醒类型" class="h-8 rounded-lg border border-slate-200 bg-white px-2.5 text-[10px] font-semibold"><option value="ALL">全部类型</option><option value="ACTIONABLE">当前待处理</option><option value="TIMING">下单时限待处理</option><option v-if="selectedFactoryId === 'huakang-b'" value="SCHEDULE_HOLD">排期待核对</option><option value="REDUCTION">需减单 / 退单变化</option><option value="MISSING_ORDER">未下单</option><option value="NEW_ORDER">新加单</option><option value="QUANTITY_INCREASE">需追加</option><option value="QUANTITY_DECREASE">需减单</option><option value="SCHEDULE_CANCELLED">业务退单</option><option value="CANCELLED_AFTER_ORDER">已下单后退单</option></select></label>
        <template #actions><button type="button" @click="selectedCustomer = '全部客户'; globalSearch = ''; businessAlertStatusFilter = 'ACTIONABLE'; businessAlertKindFilter = 'ALL'">清空筛选</button></template>
        <template #footer><span class="ml-auto text-[10px] text-slate-500">{{ dashboardActive ? `共 ${dashboardAlertTotal} 条 · 按最新有效业务排期核对` : `业务提醒${dashboardReadStatus}` }}</span></template>
      </CartonFilterBar>

      <div v-if="visibleBusinessOrderAlerts.length" class="divide-y divide-slate-100">
        <div v-for="alert in visibleBusinessOrderAlerts.slice(0, 8)" :key="alert.id" class="grid gap-3 px-4 py-3 lg:grid-cols-[minmax(0,1.2fr)_minmax(240px,0.8fr)_auto] lg:items-center">
          <div class="min-w-0">
            <div class="flex flex-wrap items-center gap-2">
              <span class="rounded-full px-2 py-0.5 text-[9px] font-bold ring-1 ring-inset" :class="businessAlertClass(alert)">{{ businessAlertLabel(alert) }}</span>
              <span class="font-mono text-[9px] text-slate-400">{{ alert.alertNo }}</span>
              <span class="rounded-full bg-slate-100 px-2 py-0.5 text-[9px] font-bold text-slate-600">{{ businessAlertStatusLabel(alert.status) }}</span>
            </div>
            <div class="mt-1.5 truncate text-[12px] font-bold text-slate-950">{{ alert.customerName }} · {{ alert.contractNo || '合同待识别' }} · {{ alert.itemNo || '货号待识别' }}</div>
            <div class="mt-1 truncate text-[10px] text-slate-500">{{ alert.productName || '产品名称待补充' }}<template v-if="alert.orderNo"> · 纸箱订单 {{ alert.orderNo }}（{{ orderStatusLabel(alert.orderStatus) }}）</template></div>
          </div>
          <div class="min-w-0">
            <div class="text-[11px] font-semibold text-slate-700">
              <template v-if="alert.kind === 'SCHEDULE_HOLD'">暂停下单 · 原排期数量 {{ formatNumber(alert.scheduleQuantity) }}</template>
              <template v-else-if="alert.reminder?.state === 'CHANGE_REVIEW'">原下单依据待复核 · 当前排期 {{ formatNumber(alert.scheduleQuantity) }}</template>
              <template v-else-if="alert.kind === 'MISSING_ORDER' || alert.kind === 'NEW_ORDER'">排期数量 {{ formatNumber(alert.scheduleQuantity) }}</template>
              <template v-else-if="alert.kind === 'CANCELLED_AFTER_ORDER' || alert.kind === 'SCHEDULE_CANCELLED'">来源排期已转入退单区，等待核实</template>
              <template v-else>订单 {{ formatNumber(alert.orderQuantity) }} → 排期 {{ formatNumber(alert.scheduleQuantity) }} <span :class="alert.differenceQuantity > 0 ? 'text-amber-700' : 'text-violet-700'">（{{ alert.differenceQuantity > 0 ? '+' : '' }}{{ formatNumber(alert.differenceQuantity) }}）</span></template>
            </div>
            <div class="mt-1 truncate text-[9px] text-slate-400">{{ alert.sourceOperatorName }} · {{ alert.sourceFilename }} · {{ alert.sourceCreatedAt.replace('T', ' ').slice(0, 16) }}</div>
            <div class="mt-1 truncate text-[9px] text-slate-500" :title="alert.suggestion">{{ alert.suggestion }}</div>
          </div>
          <div class="flex flex-wrap justify-start gap-2 lg:justify-end">
            <button type="button" :disabled="businessAlertActionBusy" :aria-label="`${businessAlertActionLabel(alert)} ${alert.alertNo}`" class="h-8 rounded-lg bg-teal-700 px-3 text-[10px] font-bold text-white hover:bg-teal-800 disabled:cursor-not-allowed disabled:bg-slate-300" @click="openBusinessAlertOrder(alert)">{{ businessAlertActionLabel(alert) }}</button>
            <button v-if="alert.batchId" type="button" class="carton-workspace-button" @click="openAlertSource(alert)">查看来源</button>
          </div>
        </div>
        <div v-if="dashboardPageCount > 1" class="flex items-center justify-between border-t border-slate-100 px-4 py-3 text-xs">
          <button type="button" :disabled="dashboardPage <= 1 || backendLoading" class="rounded border px-3 py-1 disabled:opacity-40" @click="dashboardPage--">上一页提醒</button>
          <span>第 {{ dashboardPage }} / {{ dashboardPageCount }} 页 · 共 {{ dashboardAlertTotal }} 条</span>
          <button type="button" :disabled="dashboardPage >= dashboardPageCount || backendLoading" class="rounded border px-3 py-1 disabled:opacity-40" @click="dashboardPage++">下一页提醒</button>
        </div>
      </div>
      <div v-else-if="dashboardActive" class="px-4 py-10 text-center text-[11px] text-slate-400">当前没有符合条件的下单时限或订单更新提醒；可导入最新客户排期进行核对。</div>
    </article>
  </section>
</template>
