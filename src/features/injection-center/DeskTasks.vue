<script setup lang="ts">
import { computed } from 'vue'
import { CalendarClock, ClipboardCheck, CircleAlert, TrendingDown } from '@lucide/vue'
import { usePace } from './pace'
import type { Board } from './model'
import { deliveryRisk, type blockers } from './workflow'

const props = defineProps<{
  board: Board
  issues: ReturnType<typeof blockers>
  busy: boolean
}>()
defineEmits<{ shift: []; delivery: []; pace: []; review: [] }>()
const pace = usePace()
const warnings = computed(
  () => Object.values(pace.value?.lines ?? {}).filter((p) => p.estimate?.warning).length,
)
const shifts = computed(() => props.board.shiftChecks?.length || 0)
const risk = computed(() => deliveryRisk(props.board.rows))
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
</script>
<template>
  <div
    v-if="shifts || risk.lines || warnings || reviewText"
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
      v-if="risk.lines"
      class="ic-task-risk"
      @click="$emit('delivery')"
      title="查看本厂预计迟交订单"
    >
      <CalendarClock />交期风险 {{ risk.orders }} 单 · {{ risk.lines }} 条明细
    </button>
    <button
      v-if="warnings"
      class="ic-task-pace"
      @click="$emit('pace')"
      title="按近期班产推算，可能新增或加重的迟交明细"
    >
      <TrendingDown />班产预警 {{ warnings }} 条
    </button>
    <button v-if="reviewText" class="ic-task-other" @click="$emit('review')">
      <CircleAlert />{{ reviewText }}
    </button>
  </div>
</template>
