<script setup lang="ts">
import { RouterLink } from 'vue-router'
import type { FabricOrderDetail } from '@/api/warehouseOperations'
import { receiptHistory } from './fabricReceiptLinks'
import { fabricRecord, fabricRollStock } from './fabricRollIssue'

defineProps<{ row: FabricOrderDetail }>()
</script>

<template>
  <small v-if="row.issue_id || row.stock_batch_id || row.receipt_record_id || row.packaging_receipt_id" class="order-links">
    <RouterLink v-if="row.issue_id" :to="fabricRecord(row.issue_id)">实发凭证</RouterLink>
    <RouterLink v-if="row.stock_batch_id" :to="fabricRollStock(row.stock_batch_id)">原批次</RouterLink>
    <RouterLink v-if="row.packaging_receipt_id" :to="receiptHistory(row.packaging_receipt_id, row.packaging_group_id)">
      原收货包装<template v-if="row.packaging_reversed"> · 已冲销</template>
    </RouterLink>
    <RouterLink v-else-if="row.receipt_record_id" :to="receiptHistory(row.receipt_record_id)">原入库</RouterLink>
  </small>
</template>

<style scoped>
small.order-links { display: flex; flex-wrap: wrap; gap: 2px 10px; }
.order-links a { color: var(--primary); text-decoration: underline; white-space: nowrap; }
</style>
