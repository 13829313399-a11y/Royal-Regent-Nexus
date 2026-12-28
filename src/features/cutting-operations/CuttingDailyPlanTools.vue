<script setup lang="ts">
import { Button } from '@/components/ui/button'
import { computed, ref, watch } from 'vue'
import type { WorkCalendarData } from './api'
import type { PlanTaskInput } from './planning'
import { businessDay } from './workspaceApi'
import { generateDailyPlan, copyDailyPlan, firstSupply, suggestDays } from './planningTools'
const props = defineProps<{ task: PlanTaskInput; calendar?: WorkCalendarData | null; sources: PlanTaskInput[]
  suggestion?: { ready: string; due: string; hint: string }
}>()
const emit = defineEmits<{ applied: [] }>()
const rate = ref('')
const proposed = computed(() => {
  const info = props.suggestion
  const task = props.task
  if (!info || task.days.length) return
  if (info.hint) return { hint: info.hint }
  if (props.calendar === undefined) return { hint: '请先查询执行方日历' }
  try {
    const earliest = firstSupply(info.ready, task.preparation_workdays ?? 3, props.calendar)
    const today = businessDay()
    const from = earliest > today ? earliest : today
    const daily = rate.value.trim() ? Number(rate.value) : undefined
    const days = suggestDays(from, info.due, task.target_sets, props.calendar, daily)
    const finish = days.at(-1)!.day
    return { days, finish, late: !!info.due && finish > info.due }
  } catch (e) {
    return { hint: (e as Error).message }
  }
})
function adopt() {
  const days = proposed.value?.days
  if (!days || props.task.days.length) return
  props.task.days = days.map(day => ({ ...day }))
  rate.value = ''
  emit('applied')
}
const start = ref(''), end = ref(''), sets = ref(1), mode = ref('replace'), source = ref('')
const preview = ref<PlanTaskInput['days']>([]), error = ref('')
const remaining = computed(() => props.task.target_sets - (mode.value === 'append' ? props.task.days.reduce((n, d) => n + d.sets, 0) : 0))
watch(() => JSON.stringify([props.suggestion, props.task.date_basis, props.task.preparation_workdays, props.task.days, props.task.target_sets, props.task.resource_id, props.task.resource_version, props.calendar, start.value, end.value, sets.value, mode.value, source.value, props.sources.find(t => t.task_id === source.value)?.days]), () => { preview.value = []; error.value = '' })
function build(copy = false) {
  try {
    if (props.calendar === undefined) throw new Error('请先查询并确认当前执行方资料／日历')
    const occupied = mode.value === 'append' ? props.task.days.map(d => d.day) : []
    const origin = props.sources.find(t => t.task_id === source.value)
    preview.value = copy ? copyDailyPlan(origin?.days ?? [], start.value, remaining.value, props.calendar, occupied) : generateDailyPlan(start.value, end.value, sets.value, remaining.value, props.calendar, occupied)
    error.value = ''
  } catch (e) { preview.value = []; error.value = (e as Error).message }
}
function apply() {
  if (!preview.value.length) return
  if (mode.value === 'replace' && props.task.days.length && !window.confirm('用已预览的日计划替换本任务草稿中的日计划？历史发布版保留。')) return
  props.task.days = [...(mode.value === 'append' ? props.task.days : []), ...preview.value.map(d => ({ ...d }))].sort((a,b) => a.day.localeCompare(b.day))
  preview.value = []
  emit('applied')
}
</script>
<template>
  <section v-if="proposed" class="suggest" aria-label="建议日计划">
    <div class="proposal-head">
      <strong>{{ rate ? '按每日套数安排' : '按交期均分' }}</strong>
      <label v-if="!suggestion?.hint">每天
        <input v-model="rate" inputmode="numeric" aria-label="每天套数" placeholder="自动" maxlength="10"
          @keydown.enter.prevent /> 套
      </label>
    </div>
    <p v-if="proposed.hint" role="status">{{ proposed.hint }}</p>
    <template v-if="proposed.days">
      <ol aria-label="每日分配">
        <li v-for="d in proposed.days" :key="d.day"><time :datetime="d.day">{{ d.day.slice(5).replace('-', '/') }}</time><span><b>{{ d.sets }}</b> 套</span></li>
      </ol>
      <div class="proposal-foot">
        <span role="status">{{ proposed.days.length }} 个工作日 · {{ proposed.finish }} 完工
          <b v-if="proposed.late" class="late">晚于交期 {{ suggestion?.due }}</b>
        </span>
        <Button type="button" size="sm" @click="adopt">采用建议</Button>
      </div>
    </template>
  </section>
  <details class="daily-tools"><summary>自定日期范围或复制日计划</summary><div class="daily-tools-fields">
    <label>开始日期 <input v-model="start" type="date" /></label><label>结束日期 <input v-model="end" type="date" /></label>
    <label>每日计划套数 <input v-model.number="sets" type="number" min="1" max="1000000000" step="1" /></label>
    <label>应用方式 <select v-model="mode"><option value="replace">替换本任务日计划</option><option value="append">追加并跳过已有日期</option></select></label>
    <Button variant="outline" type="button" @click="build()">生成预览</Button>
    <template v-if="sources.some(t => t.days.length)">
    <label>复制来源 <select v-model="source"><option value="">请选择任务</option><option v-for="t in sources.filter(t => t.days.length)" :key="t.task_id" :value="t.task_id">{{ t.name }}</option></select></label>
    <Button variant="outline" type="button" @click="build(true)">复制到开始日期并预览</Button>
    </template>
    <p v-if="error" role="alert">{{ error }}</p>
    <template v-if="preview.length"><p>新增 {{ preview.length }} 个工作日 · {{ preview.reduce((n,d) => n+d.sets,0) }} 套</p><ul><li v-for="d in preview" :key="d.day">{{ d.day }}：{{ d.sets }} 套</li></ul><Button variant="outline" type="button" @click="apply">确认应用预览</Button></template>
  </div></details>
</template>
<style scoped>
.suggest { display:grid; min-width:0; gap:10px; padding:12px; border-radius:var(--radius); background:color-mix(in srgb,var(--accent) 50%,var(--card)); font-size:14px }
.proposal-head,.proposal-foot,.proposal-head label { display:flex; align-items:center; flex-wrap:wrap; justify-content:space-between; gap:8px }
.proposal-head strong,.suggest b,.daily-tools summary { color:var(--primary) }
.suggest .proposal-head label { flex-direction:row; flex-wrap:nowrap; flex:0 0 auto; width:auto; min-width:0; white-space:nowrap }
.suggest .proposal-head label input { width:6em; max-width:6em; min-width:0; padding:5px 8px; border:1px solid var(--input); background:var(--card); border-radius:6px; text-align:center }
.suggest ol { display:grid; grid-template-columns:repeat(auto-fit,minmax(84px,1fr)); gap:6px; max-height:155px; overflow:auto; padding:0; list-style:none }
.suggest li { display:grid; text-align:center; padding:6px; border-radius:6px; background:var(--card); font-variant-numeric:tabular-nums; overflow-wrap:anywhere }
.suggest time,.suggest p,.proposal-foot span { font-size:13px; color:var(--muted-foreground) }
.suggest li b { font-size:17px }
.suggest .late { display:block; color:var(--destructive) }
.daily-tools summary { cursor:pointer; font-size:14px; font-weight:550 }
.daily-tools-fields { display:grid; grid-template-columns:repeat(auto-fit,minmax(min(100%,180px),1fr)); gap:10px; margin-top:10px; align-items:end }
.daily-tools-fields :is(p,ul) { grid-column:1/-1 }
.daily-tools-fields :is(label,input,select) { min-width:0; width:100% }
.daily-tools-fields :is(input,select) { display:block; border:1px solid var(--input); padding:6px 8px; border-radius:6px; background:var(--card) }
</style>
