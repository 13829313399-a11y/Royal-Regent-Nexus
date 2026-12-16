<script setup lang="ts">
import { computed } from 'vue'
import { Factory } from '@lucide/vue'
import type { FabricDashboardSummary } from '@/api/fabricDashboard'
import WarehouseTodoPanel from '@/features/warehouse-foundation/WarehouseTodoPanel.vue'
import { fabricQuantity } from './fabricDisplay'
import { WAREHOUSE_FACTORY, WAREHOUSE_HOME } from './navigation'

const props = defineProps<{ summary?: FabricDashboardSummary['subcontract']; error?: string }>()
const target = (id?: string) => ({
  path: WAREHOUSE_HOME + '/fabric-warehouse/inventory',
  query: { factory: WAREHOUSE_FACTORY, view: 'subcontract', subcontract_scope: 'open', subcontract_id: id },
})
const units = (rows: FabricDashboardSummary['subcontract']['items'][number]['waiting']) =>
  rows.map(row => fabricQuantity(row.quantity) + ' ' + row.unit).join(' · ')

const rows = computed(() => props.summary?.items.map(order => ({
  id: order.id,
  title: order.source_no || order.id,
  context: order.processor + ' · ' + order.process + (order.loss_pending ? ' · 损耗待审' : ''),
  quantity: [
    order.waiting.length && '待点收 ' + units(order.waiting),
    order.undelivered.length && '厂欠 ' + units(order.undelivered),
  ].filter(Boolean).join('\n') || (order.outstanding.length ? '待发原料' : '待结案'),
  date: (order.late ? '逾期 · ' : '交期 ') + order.due_date,
  overdue: order.late,
  to: target(order.id),
})))
</script>

<template>
  <WarehouseTodoPanel class="subcontract-todo" title="委外加工待办" :icon="Factory" :destination="target()"
    all-label="查看全部未结案委外单" action="查看委外单" :rows="rows"
    :count-label="summary ? '未结案 ' + summary.total + ' 张' : undefined"
    :error="error && '委外待办未能读取。' + error"
    empty="当前没有未结案的委外单。" loading-text="正在读取委外进度…">
    <template #beforeRows>
      <dl v-if="summary" class="subcontract-counts">
        <div><dt>在外待回</dt><dd>{{ summary.outside }} 张</dd></div>
        <div><dt>逾期欠料</dt><dd :class="{ late: summary.late > 0 }">{{ summary.late }} 张</dd></div>
        <div><dt>已到待点收</dt><dd>{{ summary.waiting }} 张</dd></div>
      </dl>
    </template>
  </WarehouseTodoPanel>
</template>

<style scoped>
.subcontract-todo { background: var(--card); }
.subcontract-counts { display: flex; flex-wrap: wrap; gap: 6px 18px; color: var(--muted-foreground); font-size: 12px; }
.subcontract-counts div { display: inline-flex; align-items: baseline; gap: 6px; }
.subcontract-counts dd { color: var(--foreground); font-weight: 650; font-variant-numeric: tabular-nums; }
.subcontract-counts .late { color: #b45309; }
.subcontract-todo :deep(.warehouse-todo-quantity) { max-width: none; }
.subcontract-todo :deep(.warehouse-todo-quantity strong) { white-space: pre-line; }
@media (max-width: 639px) {
  .subcontract-todo :deep(.warehouse-todo-row) { min-height: 44px; }
}
</style>
