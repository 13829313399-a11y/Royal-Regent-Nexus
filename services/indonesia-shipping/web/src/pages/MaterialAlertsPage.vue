<script setup lang="ts">
import IndoButton from '../components/ui/IndoButton.vue'
import { Activity, CircleAlert, Clock, Inbox, CircleCheck } from '@lucide/vue'
import IndoPageHeader from '../components/ui/IndoPageHeader.vue'
import IndoSkeleton from '../components/ui/IndoSkeleton.vue'
import IndoKpiCard from '../components/ui/IndoKpiCard.vue'
import { OrderPrompts } from '../features/orders/prompts'
import { useMaterialAlertsWorkspace } from '../features/material-alerts/MaterialAlertsView'
import { TrackingActions, TrackingList } from '../features/material-alerts/TrackingActions'
import { TrackingOrders, TrackingAdjustment, TrackingAudit } from '../features/material-alerts/TrackingOrders'
import { LeadMatrix, LeadEditor, LeadImport } from '../features/material-alerts/LeadMatrix'
const vm = useMaterialAlertsWorkspace()
</script>
<template>
  <section class="orders-page directory-page" data-business-actions>
    <IndoPageHeader
      :icon="Activity"
      title="物料追踪"
      eyebrow="MATERIAL CONTROL"
      subtitle="按接单日、交货周期与供应商复期核对需求和欠数。"
    >
      <template #actions><TrackingActions :workspace="vm" /></template>
    </IndoPageHeader>
    <aside v-if="vm.readError" role="alert" class="order-read-error">
      <span>当前列表读取失败 · {{ vm.readError }}</span>
      <IndoButton size="sm" variant="outline" @click="vm.retry">重新读取</IndoButton>
    </aside>
    <IndoSkeleton v-if="vm.loading" :rows="1" label="正在核对汇总指标" />
    <div v-else-if="!vm.readError" class="order-kpis">
      <IndoKpiCard
        label="超急 / 逾期"
        tone="red"
        :icon="CircleAlert"
        :value="vm.stats.critical"
        :pulse="vm.stats.critical > 0"
        hint="已超过预计或承诺日期"
      />
      <IndoKpiCard
        label="7 天内到期"
        tone="amber"
        :icon="Clock"
        :value="vm.stats.warning"
        :index="1"
        hint="按交货周期跟进"
      />
      <IndoKpiCard
        label="待追踪"
        tone="blue"
        :icon="Inbox"
        :value="vm.stats.pending"
        :index="2"
        :hint="'常规跟进 · ' + vm.stats.unconfigured + ' 项未配置'"
      />
      <IndoKpiCard
        label="已完成"
        tone="emerald"
        :icon="CircleCheck"
        :value="vm.stats.covered"
        :index="3"
        :percent="vm.data.items.length ? (vm.stats.covered / vm.data.items.length) * 100 : 0"
        :hint="
          vm.data.items.length
            ? '完成率 ' + Math.round((vm.stats.covered / vm.data.items.length) * 100) + '%'
            : '暂无追踪项目'
        "
      />
    </div>
    <div class="order-context">
      总欠出库
      <strong>{{ vm.stats.shortage.toLocaleString() }}</strong>
      · 当前范围 {{ vm.data.items.length }} 项物料 · {{ vm.stats.orders }} 张关联订单
    </div>
    <TrackingList :workspace="vm" />
    <TrackingOrders :workspace="vm" />
    <TrackingAdjustment :workspace="vm" />
    <TrackingAudit :workspace="vm" />
    <LeadMatrix :workspace="vm" />
    <LeadEditor :workspace="vm" />
    <LeadImport :workspace="vm" />
    <OrderPrompts />
  </section>
</template>
