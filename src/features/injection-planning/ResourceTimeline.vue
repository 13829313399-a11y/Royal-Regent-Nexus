<script setup lang="ts">
import { computed, ref } from 'vue'
import { Cpu, Box, LockKeyhole, ChevronRight, TriangleAlert } from '@lucide/vue'
import {
  hourMinute,
  layerName,
  periodKey,
  periodName,
  shanghaiDateTime,
  type Period,
  type Timeline,
} from './assistTypes'
const props = defineProps<{ data: Timeline; selected: string; selectedPeriod?: Period; editable: boolean }>()
const emit = defineEmits<{
  pick: [id: string]
  inspect: [period: Period]
  move: [demand: string, machine: string, before: string | null]
  resource: [id: string]
}>()
const dragging = ref(''),
  over = ref('')
const from = computed(() => Date.parse(props.data.start)),
  to = computed(() => Date.parse(props.data.end))
const percent = (x: number) => ((x - from.value) / (to.value - from.value)) * 100
const ticks = computed(() =>
  Array.from({ length: 9 }, (_, i) => {
    const t = from.value + ((to.value - from.value) * i) / 8
    const text = shanghaiDateTime(new Date(t))
    return { x: i * 12.5, day: text.slice(5, 10), hour: text.slice(11) }
  }),
)
const nowX = computed(() => percent(Date.parse(props.data.as_of)))
const periods = computed(() => {
  const groups = new Map<string, Period[]>()
  for (const b of props.data.bars) {
    const lane = groups.get(b.lane) ?? []
    lane.push(b)
    groups.set(b.lane, lane)
  }
  return groups
})
const gaps = computed(() => {
  const windows = props.data.shifts
  if (!windows?.length) return []
  const minutes = (s: string) => {
    const [h, m] = s.split(':').map(Number)
    return h * 60 + m
  }
  const pieces = windows
    .flatMap((w) => {
      const a = minutes(w.start),
        b = minutes(w.end)
      return a < b
        ? [[a, b]]
        : [
            [0, b],
            [a, 1440],
          ]
    })
    .sort((a, b) => a[0] - b[0])
  let cursor = 0
  const breaks: number[][] = []
  for (const [a, b] of pieces) {
    if (a > cursor) breaks.push([cursor, a])
    cursor = Math.max(cursor, b)
  }
  if (cursor < 1440) breaks.push([cursor, 1440])
  const bands: { left: number; width: number }[] = []
  const first = Date.parse(shanghaiDateTime(props.data.start).slice(0, 10) + 'T00:00:00+08:00')
  for (let day = first; breaks.length && day < to.value; day += 86400000) {
    for (const [a, b] of breaks) {
      const g = geometry(day + a * 60000, day + b * 60000)
      if (g.width > 0) bands.push(g)
    }
  }
  return bands
})
const deadline = computed(() => {
  const job = props.data.tasks.find((x) => x.demand_id === props.selected) || props.data.focused
  const due = props.selectedPeriod ? props.selectedPeriod.due : job?.due
  if (!due) return null
  const x = percent(Date.parse(due + 'T00:00:00+08:00') + 86400000)
  return x >= 0 && x <= 100
    ? {
        x,
        lane: props.selectedPeriod?.lane || (props.data.axis === 'machine' ? job?.machine_id : job?.mold_id),
        due,
      }
    : null
})
const holidays = computed(() =>
  (props.data.calendar ?? [])
    .map((d) => {
      const left = Date.parse(d + 'T00:00:00+08:00')
      return geometry(left, left + 86400000)
    })
    .filter((x) => x.width > 0),
)
function geometry(begin: number, end: number) {
  const left = Math.max(0, percent(begin)),
    right = Math.min(100, percent(end))
  return { left, width: Math.max(0, right - left) }
}
function position(b: Period) {
  const g = geometry(Date.parse(b.start), Date.parse(b.end || props.data.as_of))
  return { left: g.left + '%', width: g.width + '%' }
}
function title(b: Period) {
  return [
    b.order_no,
    layerName[b.layer],
    periodName[b.kind],
    hourMinute(b.start) + ' → ' + (b.end ? hourMinute(b.end) : '未释放'),
    b.locked ? '锁定' : '',
    b.risk === 'late' ? '预计逾期' : '',
  ]
    .filter(Boolean)
    .join(' · ')
}
function chosen(b: Period) {
  return props.selectedPeriod
    ? periodKey(props.selectedPeriod) === periodKey(b)
    : props.selected === b.demand_id
}
function select(b: Period) {
  emit('pick', b.demand_id)
  emit('inspect', b)
}
function finishDrag() {
  dragging.value = ''
  over.value = ''
}
function drag(e: DragEvent, b: Period) {
  if (!props.editable || b.protected || b.layer !== 'plan') {
    e.preventDefault()
    return
  }
  dragging.value = b.demand_id
  e.dataTransfer?.setData('text/plain', b.demand_id)
  if (e.dataTransfer) e.dataTransfer.effectAllowed = 'move'
}
function drop(machine: string, before: string | null) {
  if (dragging.value && props.editable && props.data.axis === 'machine' && dragging.value !== before)
    emit('move', dragging.value, machine, before)
  dragging.value = ''
  over.value = ''
}
function keyMove(b: Period) {
  if (props.editable && !b.protected && b.layer === 'plan') emit('move', b.demand_id, b.machine_id, null)
}
</script>
<template>
  <div class="p3-axis-scroll" tabindex="0" aria-label="资源与时间轴">
    <div class="p3-plot" :class="{ 'has-compare': data.bars.some((b) => b.layer === 'published') }">
      <div class="p3-axis-head">
        <div class="p3-axis-label">
          {{ data.axis === 'machine' ? '机台 / 当前占用' : '实体工模 / 当前占用' }}
        </div>
        <div class="p3-scale">
          <span v-for="(t, i) in ticks" :key="t.x" :style="{ left: t.x + '%' }" :class="{ last: i === 8 }"
            ><b>{{ t.day }}</b
            >{{ t.hour }}</span
          >
        </div>
      </div>
      <div
        v-for="asset in data.resources"
        :key="asset.id"
        class="p3-lane"
        :class="{ 'drop-zone': over === asset.id }"
        @dragover="
          dragging && editable && data.axis === 'machine' && ($event.preventDefault(), (over = asset.id))
        "
        @drop.prevent="drop(asset.id, null)"
      >
        <button
          class="p3-lane-label"
          @click="emit('resource', asset.id)"
          :aria-label="'查看' + asset.code + '占用'"
        >
          <component :is="data.axis === 'machine' ? Cpu : Box" :size="17" /><span
            ><strong>{{ asset.code }}</strong>
            <small>{{
              data.occupancy.find((x) => (data.axis === 'machine' ? x.machine_id : x.mold_id) === asset.id)
                ?.code ||
              asset.name ||
              '无已登记占用'
            }}</small></span
          ><ChevronRight :size="12" />
        </button>
        <div class="p3-track">
          <i
            v-for="(h, i) in holidays"
            :key="i"
            class="p3-holiday"
            :style="{ left: h.left + '%', width: h.width + '%' }"
            title="已确认厂休日"
          />
          <i
            v-for="(gap, i) in gaps"
            :key="'gap' + i"
            class="p3-holiday"
            :style="{ left: gap.left + '%', width: gap.width + '%' }"
            title="已确认班次外时段"
          />
          <i
            v-if="deadline?.lane === asset.id"
            class="p3-due-mark"
            :style="{ left: deadline.x + '%' }"
            :title="'内部交期 ' + deadline.due + ' 日末'"
          />
          <i
            v-if="nowX >= 0 && nowX < 100"
            class="p3-now"
            :style="{ left: nowX + '%' }"
            title="服务端快照时刻"
          />
          <button
            v-for="b in periods.get(asset.id)"
            :key="[b.demand_id, b.layer, b.kind, b.start].join('/')"
            class="p3-timebar"
            :class="[
              b.layer,
              b.kind,
              { chosen: chosen(b), late: b.risk === 'late', locked: b.locked, open: !b.end },
            ]"
            :style="position(b)"
            :title="title(b)"
            :aria-label="title(b)"
            :aria-pressed="chosen(b)"
            :draggable="editable && !b.protected && data.axis === 'machine' && b.layer === 'plan'"
            @click="select(b)"
            @keydown.m.prevent="keyMove(b)"
            @dragstart="drag($event, b)"
            @dragend="finishDrag"
            @drop.stop.prevent="drop(asset.id, b.demand_id)"
          >
            <LockKeyhole v-if="b.locked" :size="11" /><TriangleAlert
              v-else-if="b.risk === 'late'"
              :size="11"
            />
            <span
              >{{ b.kind === 'production' ? b.order_no : periodName[b.kind]
              }}<template v-if="!b.end"> · 未释放</template></span
            >
          </button>
        </div>
      </div>
      <p v-if="!data.resources.length" class="p3-empty">本厂尚无此类已登记资源。</p>
    </div>
  </div>
</template>
