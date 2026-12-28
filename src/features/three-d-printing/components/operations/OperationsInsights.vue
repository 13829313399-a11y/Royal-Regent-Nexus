<script setup lang="ts">
import ScheduleHint from '../ScheduleHint.vue';
import { Route } from '@lucide/vue';
import { useOperationsContext } from "../../operationsContext";

const {
  canOperate,
  advice,
  adviceMessage,
  adviceError,
  calculating,
  metricsBusy,
  metricsError,
  metrics,
  percent,
  analyze,
  analyzing,
  prepare,
  applyAdvice,
  loading,
} = useOperationsContext();
</script>
<template>
  <div class="panel-card p-5 insights-panel">
    <div class="section-heading">
      <div><h2><Route :size="18" aria-hidden="true"/>排程建议与运行统计</h2>
        <p v-if="canOperate">查看建议不会写入。采用机台只分配计划，不启动打印。调整后仍需保存。</p>
        <p v-else>当前为只读，可核对交期、推荐依据及风险。建议不会自动分配机台。</p></div>
      <button class="action-button secondary" :disabled="loading || analyzing" :aria-busy="analyzing" @click="analyze">{{ analyzing ? '正在计算…' : '重新计算' }}</button>
    </div>
    <p v-if="calculating" role="status" class="tdp-empty">正在读取排程建议…</p>
    <p v-else-if="adviceError" class="advice-notice" role="alert">建议读取失败，请重新计算。{{ adviceError }}</p>
    <p v-else-if="adviceMessage" class="advice-notice" role="status">{{ adviceMessage }}</p>
    <p v-else-if="!advice.length" class="tdp-empty">当前没有排程建议</p>
    <article
      v-for="item in advice"
      :key="item.schedule_id"
      class="advice-row"
    >
      <div class="advice-job">
        <strong>{{ item.product_name }} · {{ item.quantity }}件</strong>
        <span>交期 {{ item.due_date }}</span>
        <b v-if="item.assigned">已分配 · {{ item.schedule.machine_no }} 号机</b>
        <b v-else class="unassigned">待分配</b>
      </div>
      <ScheduleHint :advice="item" />
      <div v-if="canOperate" class="advice-actions">
      <button
        v-if="item.machine_no && canOperate && !item.assigned"
        class="action-button"
        :disabled="loading || calculating"
        @click="applyAdvice(item)"
      >
        采用机台
      </button>
      <button
        v-if="item.machine_no && canOperate"
        class="action-button secondary"
        :disabled="loading || calculating" @click="prepare(item)"
      >
        调整计划
      </button>
      </div>
    </article>
    <p class="my-4 text-sm text-slate-500">
      最多近30日估算（重编号后从新编号启用日开始）：可用率按24小时日历窗口内任务经过时间计算（含暂停），性能采用已记录工时，质量按成功任务数计算；缺少时间或费率的数据不推测。保养小时统计上次维护日期之后的完整任务；缺失时间不补造，观测间隔超过120秒不推测暂停或等待。
    </p>
    <div class="table-wrap">
      <table>
        <thead>
          <tr>
            <th>机台</th>
            <th>可用率</th>
            <th>性能</th>
            <th>质量</th>
            <th>估算 OEE</th>
            <th>已观测暂停 / 等待</th>
            <th>异常事件</th>
            <th>保养累计</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="metricsBusy"><td colspan="8" role="status">正在汇总设备历史，记录较多时需要稍候。</td></tr>
          <tr v-else-if="metricsError"><td colspan="8" role="alert">运行统计读取失败，请重新计算。{{ metricsError }}</td></tr>
          <tr v-else-if="!metrics.length"><td colspan="8">暂无设备运行统计</td></tr>
          <tr v-for="m in metricsBusy ? [] : metrics" :key="m.machine_no">
            <td>{{ m.machine_no }}号</td>
            <td>{{ percent(m.availability) }}</td>
            <td>{{ percent(m.performance) }}</td>
            <td>{{ percent(m.quality) }}</td>
            <td>{{ percent(m.oee) }}</td>
            <td>{{ m.pause_hours }}h / {{ m.waiting_hours }}h</td>
            <td>
              {{ m.error_events }} · {{ m.maintenance_reasons.join(", ") }}
            </td>
            <td :class="{ 'text-rose-700': m.maintenance_due }">
              {{ m.lifetime_hours_since_service }}h
              {{ m.maintenance_due ? "到期提醒" : "" }}
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>
