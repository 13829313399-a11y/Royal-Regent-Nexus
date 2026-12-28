<script setup lang="ts">
import { Clock3, Route, TriangleAlert } from '@lucide/vue'
import type { MachineAdvice } from '../scheduleAdvice'

defineProps<{ advice: MachineAdvice }>()
const format = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
})
function estimate(value: string) {
  const date = new Date(value)
  return Number.isFinite(date.getTime()) ? format.format(date) : '待核实'
}
</script>
<template>
  <div class="schedule-hint">
    <div class="advice-top">
      <b v-if="!advice.assigned && advice.machine_no"><Route :size="14" aria-hidden="true"/>推荐 {{ advice.machine_no }} 号机</b>
      <b v-else-if="!advice.machine_no">暂不推荐</b>
      <span v-if="advice.eta"><Clock3 :size="13" aria-hidden="true"/>预计 {{ estimate(advice.eta) }}</span>
      <strong v-if="advice.late"><TriangleAlert :size="13" aria-hidden="true"/>预计超期</strong>
    </div>
    <p>{{ advice.reason }}</p>
    <p v-for="warning in advice.warnings" :key="warning" class="advice-warning">{{ warning }}</p>
  </div>
</template>
<style scoped>
.schedule-hint { color: #465974; font-size: 12px; line-height: 1.55; text-align: left; overflow-wrap: anywhere; }
.advice-top { display: flex; align-items: center; flex-wrap: wrap; gap: 4px 10px; margin-bottom: 3px; font-size: 13px; }
.advice-top :is(b,span,strong) { display: inline-flex; align-items: center; gap: 4px; }
.advice-top b { color: #4445aa; }
.advice-top strong { color: #b22e42; }
.advice-warning { color: #8b4b05; }
</style>
