<script setup lang="ts">
import IndoButton from '../components/ui/IndoButton.vue'
import { CalendarDays } from '@lucide/vue'
import IndoPageHeader from '../components/ui/IndoPageHeader.vue'
import { useSchedulesWorkspace } from '../features/schedules/SchedulesView'
import { WeekDirectory } from '../features/schedules/WeekDirectory'
import { WeekDetail, WeekUpload } from '../features/schedules/WeekDetail'
const vm = useSchedulesWorkspace()
</script>
<template>
  <section class="orders-page directory-page" data-business-actions>
    <IndoPageHeader
      :icon="CalendarDays"
      title="排期"
      eyebrow="WEEKLY SCHEDULE"
      subtitle="按厂区客户核对周次、订单变化与采购及生产进度。"
    />
    <aside v-if="vm.readError" role="alert" class="order-read-error">
      <span>当前列表读取失败 · {{ vm.readError }}</span>
      <IndoButton size="sm" variant="outline" @click="vm.retry">重新读取</IndoButton>
    </aside>
    <div class="order-context schedule-legend">
      <b>周次比对</b>
      <span data-tone="emerald">新增订单</span>
      <span data-tone="amber">数量或交期改动</span>
      <span data-tone="red">上传超过 7 天未下采购单</span>
      <span>已下单或无变化</span>
    </div>
    <WeekDirectory :workspace="vm" />
    <WeekDetail :workspace="vm" />
    <WeekUpload :workspace="vm" />
  </section>
</template>
