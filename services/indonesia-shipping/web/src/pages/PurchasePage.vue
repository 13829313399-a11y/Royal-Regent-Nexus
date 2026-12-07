<script setup lang="ts">
import IndoButton from '../components/ui/IndoButton.vue'
import { ClipboardList, Inbox, Clock, CircleCheck } from '@lucide/vue'
import IndoPageHeader from '../components/ui/IndoPageHeader.vue'
import IndoSkeleton from '../components/ui/IndoSkeleton.vue'
import IndoKpiCard from '../components/ui/IndoKpiCard.vue'
import { OrderPrompts } from '../features/orders/prompts'
import { usePurchaseWorkspace } from '../features/purchase/PurchaseView'
import { PurchaseList, PurchaseStatistics } from '../features/purchase/PurchaseList'
import { PurchaseEditor, MaterialMerge } from '../features/purchase/PurchaseEditor'
import {
  PurchaseMerge,
  ScheduleSelection,
  ScheduleLink,
  MaterialSelection,
} from '../features/purchase/PurchaseMerge'
import { BulkReceipts, ReceiptHistory, ReceiptEdit } from '../features/purchase/BulkReceipts'
const vm = usePurchaseWorkspace()
</script>
<template>
  <section class="orders-page directory-page" data-business-actions>
    <IndoPageHeader
      :icon="ClipboardList"
      title="采购订单"
      eyebrow="PURCHASE OPERATIONS"
      subtitle="按采购单管理物料、供应商复期、收货批次与购销合同。"
    />
    <aside v-if="vm.readError" role="alert" class="order-read-error">
      <span>当前列表读取失败 · {{ vm.readError }}</span>
      <IndoButton size="sm" variant="outline" @click="vm.retry">重新读取</IndoButton>
    </aside>
    <IndoSkeleton v-if="vm.loading" :rows="1" label="正在核对汇总指标" />
    <div v-else-if="!vm.readError" class="order-kpis">
      <IndoKpiCard
        label="采购单"
        tone="blue"
        :icon="Inbox"
        :value="vm.visiblePurchaseOrders.length"
        hint="当前筛选"
      />
      <IndoKpiCard
        label="待供应商复期"
        tone="amber"
        :icon="Clock"
        :index="1"
        :value="vm.filteredItems.filter((r) => Number(r.shortage_qty) > 0 && !r.supplier_reply_date).length"
        hint="欠交且未登记复期的物料行"
      />
      <IndoKpiCard
        label="已登记复期"
        tone="emerald"
        :icon="CircleCheck"
        :index="2"
        :value="vm.filteredItems.filter((r) => r.supplier_reply_date).length"
        hint="当前筛选的物料行"
      />
    </div>
    <PurchaseList :workspace="vm" />
    <PurchaseMerge :workspace="vm" />
    <PurchaseEditor :workspace="vm" />
    <MaterialSelection :workspace="vm" />
    <BulkReceipts :workspace="vm" />
    <ReceiptHistory :workspace="vm" />
    <ReceiptEdit :workspace="vm" />
    <ScheduleSelection :workspace="vm" />
    <ScheduleLink :workspace="vm" />
    <PurchaseStatistics :workspace="vm" />
    <MaterialMerge :workspace="vm" />
    <OrderPrompts />
  </section>
</template>
