<script setup lang="ts">
import IndoButton from '../components/ui/IndoButton.vue'
import { PackageOpen, Inbox, ArrowUp } from '@lucide/vue'
import IndoPageHeader from '../components/ui/IndoPageHeader.vue'
import IndoSkeleton from '../components/ui/IndoSkeleton.vue'
import IndoKpiCard from '../components/ui/IndoKpiCard.vue'
import { useOutboundWorkspace } from '../features/outbound/OutboundView'
import { InventoryTabs } from '../features/outbound/InventoryTabs'
import { BulkOutbound, OutboundEditor } from '../features/outbound/BulkOutbound'
const vm = useOutboundWorkspace()
</script>
<template>
  <section class="orders-page directory-page" data-business-actions>
    <IndoPageHeader
      :icon="PackageOpen"
      title="出库"
      eyebrow="INVENTORY MOVEMENT"
      subtitle="从采购物料核对可出库存，按订单办理出库并追溯流水。"
    />
    <aside v-if="vm.readError" role="alert" class="order-read-error">
      <span>当前列表读取失败 · {{ vm.readError }}</span>
      <IndoButton size="sm" variant="outline" @click="vm.retry">重新读取</IndoButton>
    </aside>
    <IndoSkeleton v-if="vm.loading" :rows="1" label="正在核对汇总指标" />
    <div v-else-if="!vm.readError" class="order-kpis">
      <IndoKpiCard
        label="累计入库"
        tone="blue"
        :icon="Inbox"
        :value="vm.inventoryStats.received"
        hint="已登记入库数量"
      />
      <IndoKpiCard
        label="累计出库"
        tone="amber"
        :icon="ArrowUp"
        :index="1"
        :value="vm.inventoryStats.out"
        hint="已登记出库数量"
      />
      <IndoKpiCard
        label="当前可出"
        tone="emerald"
        :icon="PackageOpen"
        :index="2"
        :value="vm.inventoryStats.available"
        :hint="vm.inventoryStats.materialCount + ' 项物料'"
      />
    </div>
    <InventoryTabs :workspace="vm" />
    <BulkOutbound :workspace="vm" />
    <OutboundEditor :workspace="vm" />
  </section>
</template>
