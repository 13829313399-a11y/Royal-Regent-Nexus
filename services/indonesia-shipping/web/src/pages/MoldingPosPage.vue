<script setup lang="ts">
import IndoButton from '../components/ui/IndoButton.vue'
import { Factory } from '@lucide/vue'
import IndoPageHeader from '../components/ui/IndoPageHeader.vue'
import { useMoldingPosWorkspace } from '../features/molding/MoldingPosView'
import { ProductionList } from '../features/molding/ProductionList'
import { ProductionEditor, ProductionSchedules } from '../features/molding/ProductionEditor'
const vm = useMoldingPosWorkspace()
</script>
<template>
  <section class="orders-page directory-page" data-business-actions>
    <IndoPageHeader
      :icon="Factory"
      title="生产单"
      eyebrow="PRODUCTION ORDERS"
      subtitle="按客户、承接厂区与生产类别核对排产及单价。"
    />
    <aside v-if="vm.readError" role="alert" class="order-read-error">
      <span>当前列表读取失败 · {{ vm.readError }}</span>
      <IndoButton size="sm" variant="outline" @click="vm.retry">重新读取</IndoButton>
    </aside>
    <div v-if="vm.dirty" class="notice-amber" role="status">有未保存的生产单，请核对后保存全部。</div>
    <ProductionList :workspace="vm" />
    <ProductionEditor :workspace="vm" />
    <ProductionSchedules :workspace="vm" />
  </section>
</template>
