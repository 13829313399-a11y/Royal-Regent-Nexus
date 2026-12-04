<script setup lang="ts">
import { ref, computed, watch } from 'vue'
import type { PlanningApi } from '@/api/injectionPlanning'
import { stateName, type Detail } from './dailyTypes'
import { usePlanCommand, shanghaiInput } from './usePlanCommand'
const props = defineProps<{
  api: PlanningApi
  actions: string[]
  detail: Detail
  initialShift?: string
  businessDate?: string
}>()
const emit = defineEmits<{ changed: []; dirty: [value: boolean] }>()
const { send, error, busy, receipt } = usePlanCommand(props.api)
const groups: Record<string, string[]> = {
  material_ready: ['material_ready', 'material_withdrawn'],
  quality_confirm: ['sample_pass', 'sample_fail', 'trial_pass', 'trial_fail'],
  execution_write: [
    'setup',
    'color_change',
    'trial',
    'start',
    'downtime',
    'resume',
    'finish',
    'hold',
    'release_hold',
  ],
  report_write: ['report'],
  report_correct: ['correct'],
}
const available = computed(() =>
  Object.entries(groups)
    .filter(([a]) => props.actions.includes(a))
    .flatMap(([, values]) => values),
)
const action = ref(
    props.initialShift && available.value.includes('report') ? 'report' : (available.value[0] ?? ''),
  ),
  reason = ref(''),
  at = ref(shanghaiInput()),
  day = ref(props.businessDate || shanghaiInput().slice(0, 10)),
  shift = ref(props.initialShift || '白班'),
  shots = ref(''),
  record = ref(''),
  delta = ref(''),
  response = ref('')
const original = computed(() => props.detail.reports.find((r) => r.id === record.value))
const names = {
  ...stateName,
  report: '登记班次报工',
  correct: '更正原班次报工',
  material_ready: '确认齐料',
  material_withdrawn: '撤销齐料',
  finish: '确认完工并释放资源',
  setup: '登记换模准备',
  start: '开始批量生产',
  downtime: '登记停机',
  trial: '登记试啤',
  hold: '暂停生产',
}
const dirty = computed(() => reason.value !== '' || shots.value !== '' || delta.value !== '')
function changeAction(event: Event) {
  const control = event.target as HTMLSelectElement
  if (control.value === action.value) return
  if (dirty.value && !window.confirm('切换操作将放弃当前未登记的依据或数量，继续？')) {
    control.value = action.value
    return
  }
  action.value = control.value
  record.value = ''
  reason.value = ''
  shots.value = ''
  delta.value = ''
  response.value = ''
  error.value = ''
  receipt.value = ''
}
watch(dirty, (value) => emit('dirty', value))
const valid = computed(
  () =>
    reason.value.trim() &&
    (action.value === 'report'
      ? day.value && /^\d+$/.test(shots.value)
      : action.value === 'correct'
        ? original.value && /^-?\d+$/.test(delta.value) && Number(delta.value) !== 0
        : at.value),
)
async function submit() {
  if (!valid.value || !action.value) return
  const submittedAction = action.value
  const d = props.detail.row
  let path = '/execution/' + d.id,
    payload: Record<string, unknown> = {
      event: action.value,
      at: at.value + ':00+08:00',
      expected_task_id: d.task_id,
    }
  if (action.value === 'report') {
    path = '/reports/' + d.id
    payload = {
      business_date: day.value,
      shift: shift.value,
      effective_shots: Number(shots.value),
      expected_task_id: d.task_id,
    }
  }
  if (action.value === 'correct' && original.value) {
    path = '/reports/' + original.value.id + '/corrections'
    payload = {
      delta: Number(delta.value),
      expected_version: original.value.version,
    }
  }
  const result = await send(path, {
    ...payload,
    expected_revision: props.detail.revision,
    reason: reason.value.trim(),
  })
  if (result) {
    response.value = '已登记 · ' + names[submittedAction as keyof typeof names]
    reason.value = ''
    shots.value = ''
    delta.value = ''
    emit('dirty', false)
    emit('changed')
  }
}
</script>
<template>
  <div v-if="available.length" class="op-form">
    <label
      >操作<select :value="action" :disabled="busy" @change="changeAction">
        <option v-for="v in available" :value="v" :key="v">
          {{ names[v as keyof typeof names] }}
        </option>
      </select></label
    >
    <template v-if="action === 'report'"
      ><label>上海业务日<input v-model="day" type="date" /></label
      ><label
        >班次<select v-model="shift">
          <option>白班</option>
          <option>夜班</option>
        </select></label
      ><label
        >有效啤数<input
          v-model="shots"
          inputmode="numeric"
          type="text"
          min="0"
          step="1"
          placeholder="有效啤，允许明确登记 0" /></label
    ></template>
    <template v-else-if="action === 'correct'"
      ><label
        >原始班次报工<select v-model="record">
          <option value="">选择原报工</option>
          <option v-for="r in detail.reports" :value="r.id" :key="r.id">
            {{ r.business_date }} {{ r.shift }} · 原报 {{ r.initial }} · 现有 {{ r.net }} 啤
          </option>
        </select></label
      ><label>有符号差额（啤）<input v-model="delta" inputmode="numeric" type="text" step="1" /></label
    ></template>
    <label v-else>实际发生时间（上海）<input v-model="at" type="datetime-local" /></label>
    <label
      >操作依据<textarea
        v-model.trim="reason"
        rows="2"
        maxlength="600"
        placeholder="填入实际交接、异常或核准凭据"
      /></label
    ><button class="action" :disabled="!valid || busy" @click="submit">
      {{ names[action as keyof typeof names] }}
    </button>
    <p v-if="error" role="alert" class="p2-error">{{ error }}</p>
    <p v-if="receipt" role="status">{{ response }} · 回执 {{ receipt }}</p>
  </div>
  <p v-else>当前岗位可查阅该需求。</p>
</template>
<style scoped>
.op-form {
  display: grid;
  gap: 10px;
}
.op-form > label {
  display: grid;
  gap: 3px;
}
</style>
