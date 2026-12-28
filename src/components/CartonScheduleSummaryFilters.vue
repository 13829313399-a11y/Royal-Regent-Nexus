<script setup lang="ts">
import { computed } from 'vue'
import CartonFilterBar from './CartonFilterBar.vue'
import type { ScheduleSummaryFilters } from '@/features/carton-procurement/scheduleSummary'

defineProps<{ customers: Array<{ code: string; name: string }>; invalidDates: boolean }>()
const filters = defineModel<ScheduleSummaryFilters>({ required: true })
const customer = defineModel<string>('customer', { required: true })
const emit = defineEmits<{ clear: [] }>()
const orderTypes = { ALL: '全部类型', FORMAL: '正单 / 正式 PO', ADDITION: '加单', REVISION: '改单', SUPPLEMENT: '补充合同', RESTORED: '已恢复订单', MISSING: '缺少订单类型' }
const sections = { ALL: '全部分区', PENDING: '待下单', SHIPPED: '已走货', CANCELLED: '退单' }
const dateFields = { CUSTOMER_DUE: '客户交期', INSPECTION: '验货日期' }
const sortOptions = { PRIORITY: '处理优先顺序', DUE_ASC: '日期由近到远', DUE_DESC: '日期由远到近' }
const activeMore = computed(() => {
  const f = filters.value
  return [
    f.order_type !== 'ALL' && '订单类型 ' + orderTypes[f.order_type],
    f.schedule_section !== 'ALL' && '排期分区 ' + sections[f.schedule_section],
    f.date_field !== 'CUSTOMER_DUE' && '日期口径 ' + dateFields[f.date_field],
    f.date_from && '开始日期 ' + f.date_from,
    f.date_to && '结束日期 ' + f.date_to,
    f.sort !== 'PRIORITY' && '排序 ' + sortOptions[f.sort],
  ].filter((label): label is string => Boolean(label))
})
</script>

<template>
  <CartonFilterBar class="summary-filter-bar" label="排期筛选" :active-more="activeMore">
    <label><span>客户</span>
      <select v-model="customer" aria-label="筛选排期客户">
        <option value="">全部客户</option>
        <option v-for="item in customers" :key="item.code" :value="item.code">{{ item.name }}</option>
      </select>
    </label>
    <label><span>下单状态</span>
      <select v-model="filters.order_status">
        <option value="ALL">全部状态</option><option value="UNPLACED">未下单</option>
        <option value="REVIEW">待核对 / 冲突</option><option value="ORDERED">已下单 / 已建单</option>
      </select>
    </label>
    <label><span>排期变化</span>
      <select v-model="filters.change_type">
        <option value="ALL">全部变化</option><option value="NEW">新加单 / 漏单提醒</option>
        <option value="MODIFIED">数量 / 交期等变动</option><option value="CANCELLED">退单提醒</option>
        <option value="PROBLEM">资料缺失 / 原表重号</option>
      </select>
    </label>
    <template #actions><button type="button" @click="emit('clear')">清空筛选</button></template>
    <template #more>
      <label>订单类型<select v-model="filters.order_type">
        <template v-for="(label, value) in orderTypes" :key="value"><option :value="value">{{ label }}</option></template>
      </select></label>
      <label>排期分区<select v-model="filters.schedule_section">
        <option v-for="(label, value) in sections" :key="value" :value="value">{{ label }}</option>
      </select></label>
      <label>日期口径<select v-model="filters.date_field">
        <option v-for="(label, value) in dateFields" :key="value" :value="value">{{ label }}</option>
      </select></label>
      <label>开始日期<input v-model="filters.date_from" type="date" :aria-invalid="invalidDates || undefined" :aria-describedby="invalidDates ? 'schedule-summary-date-error' : undefined"></label>
      <label>结束日期<input v-model="filters.date_to" type="date" :aria-invalid="invalidDates || undefined" :aria-describedby="invalidDates ? 'schedule-summary-date-error' : undefined"></label>
      <label>排序<select v-model="filters.sort">
        <option v-for="(label, value) in sortOptions" :key="value" :value="value">{{ label }}</option>
      </select></label>
    </template>
    <template #footer="{ moreOpen }">
      <ul v-if="!invalidDates && !moreOpen && activeMore.length" aria-label="已生效的更多筛选" class="mt-2 flex list-none flex-wrap gap-1.5">
        <li v-for="label in activeMore" :key="label" class="rounded-md border border-teal-200 bg-white px-2 py-1 text-xs text-slate-700">{{ label }}</li>
      </ul>
      <p v-if="invalidDates" id="schedule-summary-date-error" role="alert" class="mt-2 font-medium text-rose-700">结束日期不能早于开始日期</p>
    </template>
  </CartonFilterBar>
</template>

<style scoped>
.summary-filter-bar :deep(.carton-filter-main) { align-items: center; }
.summary-filter-bar :deep(.carton-filter-main > .carton-filter-fields > label) {
  flex-direction: row;
  align-items: center;
  min-height: 36px;
}
.summary-filter-bar :deep(.carton-filter-main > .carton-filter-fields > label > span) { flex-shrink: 0; }
@media (max-width: 639px) {
  .summary-filter-bar :deep(.carton-filter-main > .carton-filter-fields) { grid-template-columns: minmax(0, 1fr); }
  .summary-filter-bar :deep(.carton-filter-main > .carton-filter-fields > label > span) { min-width: 4em; }
}
</style>
