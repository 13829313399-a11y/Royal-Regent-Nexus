<script setup lang="ts">
import { ref, computed, onMounted, watch, onBeforeUnmount } from 'vue'
import { MoonStar, ArrowLeft, ClipboardCheck, ListOrdered } from '@lucide/vue'
import type { PlanningApi } from '@/api/injectionPlanning'
import { type DayResponse, type DayRow, failure, shown, stateName } from './dailyTypes'
import { usePlanCommand, shanghaiInput } from './usePlanCommand'
const props = defineProps<{ api: PlanningApi; businessDate?: string }>(),
  emit = defineEmits<{ close: []; dirty: [v: boolean]; changed: [] }>()
const rows = ref<DayRow[]>([]),
  search = ref(''),
  day = ref(props.businessDate || shanghaiInput().slice(0, 10)),
  shift = ref('白班'),
  reason = ref('')
const team = ref(''),
  teams = ref<string[]>([])
const counts = ref<Record<string, string>>({}),
  reasons = ref<Record<string, string[]>>({}),
  selected = ref<Record<string, DayRow>>({}),
  rev = ref(0),
  note = ref(''),
  error = ref(''),
  offset = ref(0),
  total = ref(0)
const cmd = usePlanCommand(props.api)
const choices = ['转模', '转色', '调色', '机坏', '模坏', '无料', '无色粉', '待单', '立式机待单', '啤版', '其他']
const entries = computed(() => Object.entries(counts.value).filter(([, v]) => v !== '')),
  dirty = computed(() => entries.value.length > 0 || reason.value !== '')
watch(dirty, (v) => emit('dirty', v))
const valid = computed(
  () =>
    !!day.value &&
    !!reason.value.trim() &&
    entries.value.length > 0 &&
    entries.value.every(([, v]) => /^\d+$/.test(v) && Number(v) <= 2147483647),
)
const loading = ref(false)
let serial = 0
onBeforeUnmount(() => {
  serial++
})
async function load(start = 0) {
  const n = ++serial
  loading.value = true
  try {
    const res = await props.api.post<DayResponse>('/daily/query', {
      business_date: day.value || null,
      search: search.value,
      exact: false,
      limit: 40,
      offset: start,
    })
    if (n !== serial) return
    teams.value = res.meta.shift_teams ?? []
    rows.value = res.data.filter((r) => r.task_id)
    total.value = res.pagination.total
    offset.value = start
    if (!entries.value.length) rev.value = res.meta.factory_revision
    error.value = ''
  } catch (e) {
    if (n === serial) {
      error.value = failure(e)
      const s = (e as { response?: { status: number } }).response?.status
      if (s === 401 || s === 403 || s === 503) {
        rows.value = []
        counts.value = {}
        reasons.value = {}
        selected.value = {}
        teams.value = []
        total.value = 0
      }
    }
  } finally {
    if (n === serial) loading.value = false
  }
}
onMounted(() => {
  void load()
})
function close() {
  if (!dirty.value || window.confirm('放弃未提交的班次登记？')) {
    emit('dirty', false)
    emit('close')
  }
}
function set(r: DayRow, v: string) {
  if (cmd.busy.value) return
  if (v === '') {
    delete counts.value[r.id]
    delete reasons.value[r.id]
    delete selected.value[r.id]
    return
  }
  counts.value[r.id] = v
  selected.value[r.id] = r
}
async function submit() {
  if (!valid.value) return
  const submitted = entries.value.map(([id, v]) => [id, v] as const)
  const result = await cmd.send<{ operation_id: string; count: number }>('/shift-reports/batch', {
    reason: reason.value,
    expected_revision: rev.value,
    entries: entries.value.map(([id, v]) => ({
      demand_id: id,
      expected_task_id: selected.value[id]!.task_id,
      business_date: day.value,
      shift: shift.value,
      team: team.value || null,
      effective_shots: Number(v),
      shortfall_reasons: reasons.value[id] ?? [],
    })),
  })
  if (result) {
    note.value = '已一次登记 ' + result.count + ' 项 · 回执 ' + result.operation_id
    for (const [id, v] of submitted) {
      if (counts.value[id] === v) {
        delete counts.value[id]
        delete reasons.value[id]
        delete selected.value[id]
      }
    }
    if (!entries.value.length) {
      reason.value = ''
      emit('dirty', false)
    }
    emit('changed')
    await load(offset.value)
  }
}
async function recheck() {
  try {
    const q = await props.api.post<DayResponse>('/daily/query', { limit: 1 })
    rev.value = q.meta.factory_revision
    await load(offset.value)
    if (!error.value) note.value = '已更新厂区版本，请核对本批需求与班次后再次提交。'
  } catch (e) {
    error.value = failure(e)
  }
}
</script>
<template>
  <dialog open class="station-page sheet-desk shift-desk" aria-labelledby="shift-title" @cancel.prevent="close">
    <header class="desk-heading">
      <MoonStar :size="18" />
      <h2 id="shift-title">班次有效啤登记</h2>
      <button aria-label="关闭班次登记" @click="close"><ArrowLeft :size="15" />返回日计划</button>
    </header>
    <div class="shift-content">
      <div class="shift-scope">
        <div class="shift-tools">
          <label
            >上海业务日<input
              v-model="day"
              :disabled="entries.length > 0"
              type="date"
              @change="load(0)" /></label
          ><label
            >班组<select v-model="team" :disabled="!teams.length || entries.length > 0">
              <option value="">班组待核实</option>
              <option v-for="g in teams" :key="g">{{ g }}</option>
            </select></label
          ><label
            >班次<select v-model="shift" :disabled="entries.length > 0">
              <option>白班</option>
              <option>夜班</option>
            </select></label
          >
        </div>
      </div>
      <div class="shift-columns">
        <section class="shift-entry">
          <h3><ListOrdered :size="17" />已发布生产任务</h3>
          <form class="shift-tools" @submit.prevent="load(0)">
            <input v-model="search" aria-label="搜索已发布任务" placeholder="单号、货号、工模或机号" /><button>
              查找任务
            </button>
          </form>
          <div v-for="r in rows" :key="r.id" class="shift-line">
            <div>
              <b>{{ r.machine }} · {{ r.mold }}</b>
              <p>
                {{ r.demand_code }} · {{ stateName[r.actual] }} · 本班现报
                {{ shown(r[shift === '白班' ? 'day_shots' : 'night_shots'], 'day_shots') }}
              </p>
            </div>
            <label
              >有效啤数<input
                min="0"
                step="1"
                type="number"
                :aria-label="r.demand_code + '有效啤数'"
                :disabled="cmd.busy.value"
                :value="counts[r.id] ?? ''"
                @input="set(r, ($event.target as HTMLInputElement).value)"
            /></label>
            <details v-if="counts[r.id]">
              <summary>未达标原因</summary>
              <label v-for="item in choices" :key="item"
                ><input
                  type="checkbox"
                  :checked="reasons[r.id]?.includes(item)"
                  :disabled="cmd.busy.value"
                  @change="
                    reasons[r.id] = ($event.target as HTMLInputElement).checked
                      ? [...(reasons[r.id] ?? []), item]
                      : (reasons[r.id] ?? []).filter((x) => x !== item)
                  "
                />
                {{ item }}</label
              >
            </details>
          </div>
          <p v-if="loading" role="status">正在读取已发布任务…</p>
          <p v-else-if="!rows.length && !error">本页没有已发布任务。</p>
          <div class="shift-tools">
            <button :disabled="!offset" @click="load(offset - 40)">上一页</button
            ><button :disabled="offset + 40 >= total" @click="load(offset + 40)">下一页</button>
          </div>
        </section>
        <aside class="shift-batch">
          <h3><ClipboardCheck :size="17" />本批交接</h3>
          <label
            >本批交接依据<input
              v-model.trim="reason"
              :disabled="cmd.busy.value"
              placeholder="填写登记来源或交班单号"
          /></label>
          <details v-if="entries.length" open>
            <summary>本批 {{ entries.length }} 项</summary>
            <p v-for="([id, v], i) in entries" :key="id">
              第 {{ i + 1 }} 行 · {{ selected[id]?.demand_code }} · {{ v }} 啤
            </p>
          </details>
          <button class="action" :disabled="!valid || cmd.busy.value" @click="submit">
            确认提交 {{ entries.length }} 项
          </button>
          <div v-if="error || cmd.error.value" class="p2-error" role="alert">
            {{ error || cmd.error.value }}
            <button @click="recheck">重读厂区版本</button>
          </div>
          <p v-if="note" role="status">{{ note }}</p>
        </aside>
      </div>
    </div>
  </dialog>
</template>
<style scoped>
.shift-tools,
.shift-line {
  display: flex;
  align-items: end;
  flex-wrap: wrap;
  gap: 8px;
}
.shift-line {
  padding: 9px 0;
  border-bottom: 1px solid var(--border);
}
.shift-line > div {
  flex: 1;
  min-width: 145px;
}
.shift-line p {
  color: var(--muted-foreground);
}
.shift-line input[type='number'] {
  width: 100px;
}
.shift-line details label {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  min-height: 26px;
  margin-inline-end: 8px;
  white-space: nowrap;
}
</style>
