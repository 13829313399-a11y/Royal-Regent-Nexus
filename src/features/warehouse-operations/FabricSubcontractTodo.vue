<script setup lang="ts">
import FabricTodoFilters from './FabricTodoFilters.vue'
import { computed, ref } from 'vue'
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

const status = ref<'' | 'outside' | 'late' | 'waiting'>('')
const filters = computed(() => props.summary ? [
  { value: 'outside', label: '在外待回', count: props.summary.outside },
  { value: 'late', label: '逾期欠料', count: props.summary.late },
  { value: 'waiting', label: '已到待点收', count: props.summary.waiting },
] as const : [])
const incomplete = computed(() => props.summary && props.summary.items.length !== props.summary.total)
const rows = computed(() => incomplete.value ? undefined : props.summary?.items.filter(order => {
  const key = status.value
  return !key || (key === 'waiting' ? order.waiting.length > 0 : order[key])
}).map(order => ({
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
  <WarehouseTodoPanel class="subcontract-todo" :scroll-key="status" title="委外加工待办" :icon="Factory" :destination="target()"
    all-label="查看全部未结案委外单" action="查看委外单" :rows="rows"
    :count-label="summary ? '未结案 ' + summary.total + ' 张' : undefined"
    :error="incomplete ? '委外明细不完整，请刷新后重试。' : error && '委外待办未能读取。' + error"
    :empty="status ? '当前筛选下没有未结案的委外单。' : '当前没有未结案的委外单。'" loading-text="正在读取委外进度…">
    <template #beforeRows>
      <FabricTodoFilters v-model="status" label="委外加工状态" :options="filters" />
    </template>
  </WarehouseTodoPanel>
</template>

<style scoped>
.subcontract-todo { background: var(--card); }
.subcontract-todo :deep(.warehouse-todo-quantity) { max-width: none; }
.subcontract-todo :deep(.warehouse-todo-quantity strong) { white-space: pre-line; }
@media (max-width: 639px) {
  .subcontract-todo :deep(.warehouse-todo-row) { min-height: 44px; }
}
</style>
