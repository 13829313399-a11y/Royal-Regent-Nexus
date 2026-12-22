<script setup lang="ts">
import { computed } from 'vue'
import { CalendarClock, ClipboardCheck, CircleAlert, ListChecks, TrendingDown } from '@lucide/vue'
import { deskCounts } from './attention'
import { usePace } from './pace'
import type { Board } from './model'
import { deliveryRisk, type blockers } from './workflow'

const props = defineProps<{
  board: Board
  issues: ReturnType<typeof blockers>
  busy: boolean
  expanded?: boolean
}>()
defineEmits<{
  shift: []
  delivery: []
  pace: []
  review: []
  agenda: []
  near: []
  waiting: []
  tools: []
  machine: [id: string]
}>()
const pace = usePace()
const warnings = computed(
  () => Object.values(pace.value?.lines ?? {}).filter((p) => p.estimate?.warning).length,
)
const shifts = computed(() => props.board.shiftChecks?.length || 0)
const risk = computed(() => deliveryRisk(props.board.rows))
const counts = computed(() => deskCounts(props.board))
const tools = computed(() => props.board.sharedTools?.length || 0)
const checks = computed(() => props.board.materialChecks || [])
const messages = computed(() => Object.keys(props.board.floorIssues || {}).length)
const reviewText = computed(() => {
  const tasks = props.issues.length,
    feedback = messages.value
  if (!tasks) return feedback ? '现场反馈 ' + feedback + ' 条' : ''
  if (feedback) return '待处理 ' + tasks + ' 类 · 现场反馈 ' + feedback + ' 条'
  const first = props.issues[0]!
  if (tasks === 1 && first.title.length <= 9) return first.title + ' · ' + first.rows.length + ' 条'
  return '待处理 ' + tasks + ' 类'
})
const agenda = computed(
  () =>
    counts.value.near ||
    counts.value.waiting ||
    tools.value ||
    checks.value.length ||
    [shifts.value, risk.value.lines, warnings.value, reviewText.value].filter(Boolean).length > 1,
)
</script>
<template>
  <template v-if="expanded">
    <div class="ic-agenda">
      <button v-if="risk.lines" @click="$emit('delivery')">
        <span
          ><b class="risk">预计迟交</b
          ><small>{{ risk.orders }} 单 · {{ risk.lines }} 条明细</small></span
        >
        查看订单
      </button>
      <button v-if="counts.near" @click="$emit('near')">
        <span
          ><b class="warn">交期余量不足</b
          ><small>{{ counts.near }} 单 · 入库距交期结束不超过 4 小时</small></span
        >
        查最紧明细
      </button>
      <button v-if="shifts" :disabled="busy" @click="$emit('shift')">
        <span
          ><b>上一班待核</b
          ><small>{{ board.shift.day }} {{ board.shift.shift }} · {{ shifts }} 条</small></span
        >
        核对班产
      </button>
      <button v-if="warnings" @click="$emit('pace')">
        <span
          ><b>班产预警</b><small>{{ warnings }} 条按近期班产推算可能新增或加重迟交</small></span
        >
        查看对照
      </button>
      <button v-if="counts.waiting" @click="$emit('waiting')">
        <span
          ><b>待排机</b><small>{{ counts.waiting }} 条任务未安排机台</small></span
        >
        进入待排池
      </button>
      <button v-if="tools" @click="$emit('tools')">
        <span
          ><b>共用实物模具</b><small>{{ tools }} 副模具同时在两台机队首</small></span
        >
        共模比选
      </button>
    </div>
    <template v-if="checks.length">
      <h3>机台限制待核 · {{ checks.length }} 条</h3>
      <small
        >请核对机台备注。属实请填写禁用材料，误记请修正原备注。核实前匹配的任务暂不自动排入或发布。</small
      >
      <div class="ic-agenda">
        <button
          v-for="c in checks"
          :key="c.machine + '/' + c.resin"
          @click="$emit('machine', c.machine)"
        >
          <span
            ><b>{{ c.machine }} · {{ c.resin }}</b
            ><small>{{ c.note }}</small></span
          >
          核对机台
        </button>
      </div>
    </template>
    <div v-if="!agenda && !reviewText && !shifts && !risk.lines && !warnings" class="ic-empty">
      暂无待处理事项
    </div>
  </template>
  <div
    v-else-if="agenda || shifts || risk.lines || warnings || reviewText"
    class="ic-desk-tasks"
    role="group"
    aria-label="本厂需要关注的事项"
  >
    <button
      v-if="shifts"
      :disabled="busy"
      @click="$emit('shift')"
      class="ic-task-shift"
      :title="board.shift.day + ' ' + board.shift.shift + ' · 核对班产'"
    >
      <ClipboardCheck />上一班待核 {{ shifts }} 条
    </button>
    <button
      v-else-if="risk.lines"
      class="ic-task-risk"
      @click="$emit('delivery')"
      title="查看本厂预计迟交订单"
    >
      <CalendarClock />交期风险 {{ risk.orders }} 单 · {{ risk.lines }} 条明细
    </button>
    <button
      v-else-if="warnings"
      class="ic-task-pace"
      @click="$emit('pace')"
      title="按近期班产推算，可能新增或加重的迟交明细"
    >
      <TrendingDown />班产预警 {{ warnings }} 条
    </button>
    <button v-if="agenda" class="ic-task-agenda" @click="$emit('agenda')">
      <ListChecks />今日待处理
    </button>
    <button v-else-if="reviewText" class="ic-task-other" @click="$emit('review')">
      <CircleAlert />{{ reviewText }}
    </button>
  </div>
</template>
