<script setup lang="ts">
import { computed } from 'vue'
import CartonFilterBar from './CartonFilterBar.vue'
import type { ScheduleSummaryFilters } from '@/features/carton-procurement/scheduleSummary'

defineProps<{ customers: Array<{ code: string; name: string }>; invalidDates: boolean }>()
const filters = defineModel<ScheduleSummaryFilters>({ required: true })
const customer = defineModel<string>('customer', { required: true })
const emit = defineEmits<{ clear: [] }>()
const activeMore = computed(() => [
  filters.value.order_type !== 'ALL', filters.value.schedule_section !== 'ALL',
  filters.value.date_field !== 'CUSTOMER_DUE', filters.value.date_from,
  filters.value.date_to, filters.value.sort !== 'PRIORITY',
])
</script>

<template>
  <CartonFilterBar label="排期筛选" :active-more="activeMore">
    <label>客户
      <select v-model="customer" aria-label="筛选排期客户">
        <option value="">全部客户</option>
        <option v-for="item in customers" :key="item.code" :value="item.code">{{ item.name }}</option>
      </select>
    </label>
    <label>下单状态
      <select v-model="filters.order_status">
        <option value="ALL">全部状态</option><option value="UNPLACED">未下单</option>
        <option value="REVIEW">待核对 / 冲突</option><option value="ORDERED">已下单 / 已建单</option>
      </select>
    </label>
    <label>排期变化
      <select v-model="filters.change_type">
        <option value="ALL">全部变化</option><option value="NEW">新加单 / 漏单提醒</option>
        <option value="MODIFIED">数量 / 交期等变动</option><option value="CANCELLED">退单提醒</option>
        <option value="PROBLEM">缺类型 / 重号等异常</option>
      </select>
    </label>
    <template #actions><button type="button" @click="emit('clear')">清空筛选</button></template>
    <template #more>
      <label>订单类型<select v-model="filters.order_type">
        <option value="ALL">全部类型</option><option value="FORMAL">正单 / 正式 PO</option>
        <option value="ADDITION">加单</option><option value="REVISION">改单</option><option value="MISSING">未填类型</option>
      </select></label>
      <label>排期分区<select v-model="filters.schedule_section">
        <option value="ALL">全部分区</option><option value="PENDING">待下单</option>
        <option value="SHIPPED">已走货</option><option value="CANCELLED">退单</option>
      </select></label>
      <label>日期口径<select v-model="filters.date_field">
        <option value="CUSTOMER_DUE">客户交期</option><option value="INSPECTION">验货日期</option>
      </select></label>
      <label>开始日期<input v-model="filters.date_from" type="date" :aria-invalid="invalidDates || undefined" :aria-describedby="invalidDates ? 'schedule-summary-date-error' : undefined"></label>
      <label>结束日期<input v-model="filters.date_to" type="date" :aria-invalid="invalidDates || undefined" :aria-describedby="invalidDates ? 'schedule-summary-date-error' : undefined"></label>
      <label>排序<select v-model="filters.sort">
        <option value="PRIORITY">处理优先顺序</option>
        <option value="DUE_ASC">日期由近到远</option><option value="DUE_DESC">日期由远到近</option>
      </select></label>
    </template>
    <template #footer><p v-if="invalidDates" id="schedule-summary-date-error" role="alert" class="mt-2 font-medium text-rose-700">结束日期不能早于开始日期</p></template>
  </CartonFilterBar>
</template>
