<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { ChevronLeft, ChevronRight, ChevronDown, LockKeyhole, GripVertical } from '@lucide/vue'
import { type Board, type Line, format, time, pending, lineStatus } from './model'
import {
  stationGroups,
  queueState,
  changeTitle,
  deliveryTitle,
  deliveryText,
  availability,
  type DraftMarks,
  type StationGroup,
} from './overview'
import { deliveryDays, needsQueue } from './workflow'
import {
  type TimelineView,
  axisDay,
  inWindow,
  shiftWindow,
  slotTimes,
  visibleGap,
  firstRunDay,
  timeLane,
} from './timeline'
import { hour, offsetDay, productionDay } from './productionTime'
import './timeline.css'

const props = defineProps<{
  board: Board
  groups: StationGroup[]
  marks: DraftMarks
  identifiers: Map<string, string>
  selected: string[]
  moving?: Line
  over: string
  searchKey: string
}>()
const emit = defineEmits<{
  details: [row: Line, tab?: string]
  delivery: [rows: Line[]]
  pick: [row: Line]
  start: [event: DragEvent, row: Line]
  hover: [event: DragEvent, group: StationGroup, row?: Line]
  drop: [group: StationGroup, row?: Line]
  end: []
}>()
const container = ref<HTMLElement>()
const viewport = ref(0)
const view = defineModel<TimelineView>({ required: true })
const count = computed(
  () => view.value.length ?? (viewport.value < 520 ? 1 : viewport.value < 840 ? 3 : 7),
)
const base = computed(() => axisDay(props.board.at))
const day = computed(() => view.value.day)
const win = computed(() => shiftWindow(day.value || base.value, count.value, props.board.daysOff))
const startDay = computed(() => win.value.days[0]!.date)
const nameWidth = computed(() => (viewport.value < 520 ? 108 : viewport.value < 850 ? 134 : 155))
const dayWidth = computed(() => Math.max(92, (viewport.value - nameWidth.value) / count.value))
const axisWidth = computed(() => dayWidth.value * count.value)
const minimum = computed(() => axisWidth.value + nameWidth.value)
const expanded = ref(new Set<string>())
const resultOpen = ref<string>()
const isOpen = (key: string) => expanded.value.has(key) || resultOpen.value === key
const scrollLeft = ref(0)
const visible = computed(() => ({
  left: (scrollLeft.value * 100) / axisWidth.value,
  right: ((scrollLeft.value + viewport.value - nameWidth.value) * 100) / axisWidth.value,
}))
const now = ref(Date.now() + 8 * hour)
const today = computed(() => productionDay(now.value))
const clock = computed(() => {
  const line = now.value
  return inWindow(line, win.value)
    ? ((line - win.value.start) * 100) / win.value.duration + '%'
    : ''
})
const stations = computed(() => stationGroups(props.groups, props.board.rows))
const lanes = computed(() =>
  stations.value.map((g) => {
    const lane = timeLane(g.queue, g.rows, win.value)
    const hidden = lane.tracks.some((t) => t.contextual)
    return { ...g, ...lane, hidden, selected: g.rows.some((r) => props.selected.includes(r.id)) }
  }),
)
const more = computed(() => lanes.value.some((l) => l.hidden))
const display = computed(() =>
  lanes.value.map((g) => ({
    ...g,
    gap:
      g.tracks.length && minimum.value > viewport.value + 1
        ? visibleGap(
            g.tracks.flatMap((t) => [...t.setup, ...t.run]),
            visible.value,
          )
        : undefined,
  })),
)
const selected = computed(() => new Set(props.selected))
const tip = shallowRef<{ row: Line; left: number; top: number; below: boolean }>()
function showTip(e: Event, row: Line) {
  if (props.moving || tip.value?.row === row || window.matchMedia?.('(pointer:coarse)').matches)
    return
  const box = (e.currentTarget as HTMLElement).getBoundingClientRect()
  if (box.top < 0 || box.bottom > innerHeight) return
  const below = box.top < 192
  tip.value = {
    row,
    left: Math.max(6, Math.min(box.left, innerWidth - 346)),
    top: below ? box.bottom + 6 : box.top - 6,
    below,
  }
}
function clearTip() {
  tip.value = undefined
}
function toggle(mid: string) {
  if (isOpen(mid)) {
    expanded.value.delete(mid)
    if (resultOpen.value === mid) resultOpen.value = undefined
  } else expanded.value.add(mid)
}
function trackScroll() {
  clearTip()
  scrollLeft.value = container.value?.parentElement?.scrollLeft ?? 0
}
function pan(percent: number) {
  const root = container.value?.parentElement
  if (!root) return
  const width = viewport.value - nameWidth.value
  root.scrollLeft = (percent * axisWidth.value) / 100 - width / 2
  trackScroll()
}
function jump(d: string, end = false) {
  if (!/^\d{4}-\d\d-\d\d$/.test(d) || d < '0001-01-01') return
  view.value = { ...view.value, day: d === base.value ? '' : d, located: props.searchKey }
  pan(end ? 100 : 0)
}
function pickDay(e: Event) {
  const input = e.target as HTMLInputElement
  jump(input.value)
  input.value = startDay.value
}
function jumpTo(r: Line) {
  const target = firstRunDay([r], props.board.daysOff)
  if (target) jump(target)
}
function firstMatch() {
  clearTip()
  if (!props.searchKey) return
  const bars = lanes.value.flatMap((g) =>
    g.tracks.filter((t) => !t.contextual).flatMap((t) => t.run),
  )
  if (bars.length) {
    const { left, right } = visible.value
    const width = right - left
    if (bars.some((s) => s.left >= left && s.left + Math.min(s.width, width / 2) <= right)) return
    const target = bars.find((s) => s.left < right && s.left + s.width > left) ?? bars[0]!
    pan(target.left + Math.min(target.width / 2, width / 4))
    return
  }
  const target = firstRunDay(
    props.groups.flatMap((g) => g.rows),
    props.board.daysOff,
  )
  if (target) jump(target)
}
function search() {
  clearTip()
  const single = lanes.value.length === 1 && lanes.value[0]?.rows.length === 1
  resultOpen.value = props.searchKey && single ? lanes.value[0]?.key : undefined
  if (props.searchKey === (view.value.located || '')) return
  view.value = { ...view.value, located: props.searchKey }
  firstMatch()
}
async function span(length: number) {
  view.value = { ...view.value, length }
  await nextTick()
  pan(0)
  firstMatch()
}
watch(() => props.searchKey, search, { flush: 'post' })
watch([() => props.board, () => props.moving, win], clearTip)
let observer: ResizeObserver | undefined, timer: number | undefined
function tick() {
  window.clearTimeout(timer)
  if (document.hidden) return
  now.value = Date.now() + 8 * hour
  timer = window.setTimeout(tick, 60_000 - (Date.now() % 60_000))
}
onMounted(() => {
  const node = container.value!.parentElement!
  const measure = () => {
    viewport.value = node.clientWidth
    clearTip()
  }
  measure()
  if (typeof ResizeObserver !== 'undefined') {
    observer = new ResizeObserver(measure)
    observer.observe(node)
  }
  node.addEventListener('scroll', trackScroll, { passive: true })
  document.addEventListener('visibilitychange', tick)
  tick()
  trackScroll()
  search()
})
onBeforeUnmount(() => {
  observer?.disconnect()
  container.value?.parentElement?.removeEventListener('scroll', trackScroll)
  document.removeEventListener('visibilitychange', tick)
  window.clearTimeout(timer)
})
const barStyle = (s: { left: number; width: number }) => ({
  left: s.left + '%',
  width: s.width + '%',
})
function identity(r: Line) {
  return [r.mold, r.name, props.identifiers.get(r.id), r.color, r.material]
    .filter(Boolean)
    .join(' ')
}
function status(r: Line) {
  return [queueState(r), deliveryText(r)].filter(Boolean).join(' · ')
}
function describe(r: Line) {
  return [
    r.machine,
    r.bill,
    identity(r),
    status(r),
    r.slot?.setup ? changeTitle(r) : '',
    r.slot?.start && '开啤 ' + time(r.slot.start),
    deliveryTitle(r),
    '欠 ' + format(r.left) + ' 啤',
    props.marks.lines.has(r.id) && '未发布',
  ]
    .filter(Boolean)
    .join(' · ')
}
function draggable(r: Line) {
  return !r.locked && r.status !== '生产中' && (!!r.slot || needsQueue(r)) && r.left > 0
}
function open(r: Line) {
  clearTip()
  emit('details', r, r.status === '生产中' || (!r.slot && !needsQueue(r)) ? '详情' : '排机')
}
function stationEnd(g: (typeof lanes.value)[number]) {
  if (!g.m) return '未占用机台'
  if (g.m.stopped || !g.queue.length) return availability(g.m, g)
  if (!g.end) return '时间待核'
  return (g.queue.some(pending) ? '试算 ' : '空闲 ') + time(g.end)
}
function shortLabel(r: Line) {
  if (deliveryDays(r)) return '晚' + deliveryDays(r) + '天'
  if (pending(r)) return '待核'
  return r.name || r.mold
}
function description(r: Line, pixels: number) {
  if (pixels < 106) return deliveryDays(r) || pending(r) || r.status === '生产中' ? '' : r.name
  return [r.color, r.material, pixels > 185 && '· ' + r.bill].filter(Boolean).join(' ')
}
</script>
<template>
  <div
    ref="container"
    class="ic-time"
    :style="{
      '--viewport': viewport + 'px',
      '--machine': nameWidth + 'px',
      '--track': axisWidth + 'px',
      '--total': minimum + 'px',
      '--unit': dayWidth + 'px',
      '--tick': clock,
    }"
    @keydown.esc="clearTip"
  >
    <div class="ic-time-tools">
      <div class="ic-when">
        <button
          class="ic-icon"
          aria-label="上一段排期"
          :disabled="startDay === '0001-01-01'"
          @click="jump(offsetDay(startDay, -count))"
        >
          <ChevronLeft />
        </button>
        <input
          type="date"
          aria-label="时间轴起始生产日"
          :value="startDay"
          min="0001-01-01"
          max="9999-12-31"
          @change="pickDay"
        />
        <button
          class="ic-icon"
          aria-label="下一段排期"
          :disabled="win.days.at(-1)?.date === '9999-12-31'"
          @click="jump(offsetDay(startDay, count))"
        >
          <ChevronRight />
        </button>
        <button v-if="day" class="ic-time-back" @click="jump(base)">回基准</button>
        <button v-if="today !== startDay && !clock" class="ic-time-back" @click="jump(today)">
          今天
        </button>
      </div>
      <div class="ic-time-legend">
        <span class="producing">在制</span><span>已排</span><span class="preparing">准备</span
        ><span class="late">迟交</span><span v-if="more" class="context">其他占用</span>
      </div>
      <div class="ic-switch" role="group" aria-label="时间跨度">
        <button
          v-for="n in [1, 3, 7, 14]"
          :key="n"
          :class="{ on: count === n }"
          :aria-pressed="count === n"
          @click="span(n)"
        >
          {{ n }}天
        </button>
      </div>
    </div>
    <div class="ic-time-head" role="row">
      <div class="ic-time-name" role="columnheader">
        <strong>机台</strong>
        <small>预计空闲</small>
      </div>
      <div class="ic-time-dates">
        <div
          v-for="d in win.days"
          :key="d.date"
          role="columnheader"
          :class="{ off: d.off, today: today === d.date }"
          :title="d.date + ' 08:00 至次日 08:00' + (d.off ? ' · 休息日' : '')"
        >
          <strong
            >{{ d.date.slice(5) }}
            <span>{{
              d.off
                ? '休息'
                : today === d.date
                  ? dayWidth > 136
                    ? '现在 ' + new Date(now).toISOString().slice(11, 16)
                    : '本班'
                  : '周' + d.weekday
            }}</span></strong
          >
          <div v-if="!d.off" class="ic-half">
            <span>{{ dayWidth > 165 ? '08:00 ' : '08 ' }}白{{ dayWidth > 128 ? '班' : '' }}</span
            ><span>{{ dayWidth > 165 ? '20:00 ' : '20 ' }}夜{{ dayWidth > 128 ? '班' : '' }}</span>
          </div>
          <small v-else>停排</small>
        </div>
        <div
          v-if="clock"
          class="ic-time-now"
          :title="'当前北京时间 ' + time(new Date(now).toISOString())"
        ></div>
      </div>
    </div>
    <section
      v-for="g in display"
      :key="g.key"
      :data-group="g.key"
      class="ic-time-lane"
      :class="{ 'is-open': isOpen(g.key), 'is-selected': g.selected }"
      role="rowgroup"
    >
      <div class="ic-track-row" role="row">
        <button
          type="button"
          class="ic-time-name"
          :class="{ drop: over === 'g' + g.key, changed: marks.machines.has(g.key) }"
          :aria-expanded="isOpen(g.key)"
          :aria-label="
            (g.key || '待排池') +
            ' · ' +
            g.rows.length +
            ' 条 · ' +
            stationEnd(g) +
            (g.unscheduled.length ? ' · ' + g.unscheduled.length + ' 条未计时' : '') +
            ' · ' +
            (isOpen(g.key) ? '收起明细' : '展开明细')
          "
          :title="
            [
              g.m?.workshop,
              g.key,
              g.m?.rating,
              g.m?.kind,
              g.m?.reason,
              marks.machines.get(g.key)?.join('；'),
            ]
              .filter(Boolean)
              .join(' · ')
          "
          @click="toggle(g.key)"
          @dragover="emit('hover', $event, g)"
          @drop.prevent="emit('drop', g)"
        >
          <ChevronDown v-if="isOpen(g.key)" /><ChevronRight v-else />
          <span
            ><strong
              >{{ g.key || '待排池' }}
              <em class="ic-untimed" v-if="g.tracks.length && g.unscheduled.length"
                >未计时 {{ g.unscheduled.length }}</em
              >
              <em v-else>{{ g.m?.rating }}</em></strong
            >
            <small>{{ stationEnd(g) }}</small></span
          >
        </button>
        <div class="ic-time-track" role="gridcell">
          <template v-if="g.key">
            <div
              class="ic-axis-day"
              v-for="d in win.days"
              :key="d.date"
              :class="{ off: d.off }"
            ></div>
            <template v-for="t in g.tracks" :key="t.row.id">
              <i
                v-for="(s, index) in t.setup"
                :key="'setup' + index"
                class="ic-prep-piece"
                :class="{ context: t.contextual }"
                :style="barStyle(s)"
                :title="changeTitle(t.row)"
                @mousemove="showTip($event, t.row)"
                @mouseleave="clearTip"
              />
              <template v-for="(s, index) in t.run" :key="'run' + index">
                <span
                  v-if="t.contextual"
                  class="ic-time-bar context"
                  :style="barStyle(s)"
                  :title="'其他占用 · ' + describe(t.row)"
                  @mousemove="showTip($event, t.row)"
                  @mouseleave="clearTip"
                >
                  <b v-if="s.width * axisWidth > 5200">{{ t.row.mold }} {{ t.row.name }}</b>
                </span>
                <button
                  v-else
                  class="ic-time-bar"
                  :data-line="t.row.id"
                  :style="barStyle(s)"
                  :class="{
                    producing: t.row.status === '生产中',
                    late: deliveryDays(t.row),
                    check: pending(t.row),
                    changed: marks.lines.has(t.row.id),
                    picked: selected.has(t.row.id),
                    carry: s.carry,
                    continues: s.continues,
                    drop: over === t.row.id,
                    dragging: moving?.id === t.row.id,
                    short: s.width * axisWidth < 3800,
                  }"
                  :aria-label="describe(t.row)"
                  :draggable="draggable(t.row)"
                  @click="open(t.row)"
                  @mousemove="showTip($event, t.row)"
                  @mouseleave="clearTip"
                  @focus="showTip($event, t.row)"
                  @blur="clearTip"
                  @dragstart="emit('start', $event, t.row)"
                  @dragend="emit('end')"
                  @dragover="emit('hover', $event, g, t.row)"
                  @drop.prevent="emit('drop', g, t.row)"
                >
                  <template v-if="s.width * axisWidth >= 6600">
                    <b>{{
                      [
                        t.row.mold,
                        s.width * axisWidth >= 10600 && t.row.name,
                        identifiers.get(t.row.id),
                      ]
                        .filter(Boolean)
                        .join(' ')
                    }}</b>
                    <span>
                      <strong v-if="deliveryDays(t.row)">{{ deliveryText(t.row) }}</strong>
                      <strong v-else-if="pending(t.row)">待核</strong>
                      <strong v-else-if="t.row.status === '生产中'">在制</strong>
                      {{ description(t.row, (s.width * axisWidth) / 100) }}
                    </span>
                  </template>
                  <b v-else-if="s.width * axisWidth >= 3800">{{ shortLabel(t.row) }}</b>
                </button>
              </template>
            </template>
            <div v-if="clock" class="ic-time-now"></div>
          </template>
          <div v-if="!g.tracks.length" class="ic-track-message">
            <button v-if="g.previous" @click="jump(g.previous, true)">
              <ChevronLeft />前段有排期
            </button>
            <button v-if="g.next" @click="jump(g.next)">后段有排期<ChevronRight /></button>
            <button v-if="g.unscheduled.length" @click="toggle(g.key)">
              {{ g.key ? (g.unscheduled[0]?.slot?.blocked ? '时间待核' : '未计时') : '待排' }}
              {{ g.unscheduled.length }} 条 <ChevronDown />
            </button>
            <span v-else-if="!g.next && !g.previous">{{
              g.m?.stopped ? '暂停使用' : g.queue.length ? '本段无生产' : '暂无排期'
            }}</span>
          </div>
          <div v-else-if="g.gap" class="ic-track-message">
            <button v-if="g.gap.before != null" @click="pan(g.gap.before)">
              <ChevronLeft />前段有排期
            </button>
            <button v-if="g.gap.after != null" @click="pan(g.gap.after)">
              后段有排期<ChevronRight />
            </button>
          </div>
        </div>
      </div>
      <div v-if="isOpen(g.key)" class="ic-time-breakdown">
        <div v-if="!g.rows.length">当前范围暂无任务</div>
        <div
          v-for="r in g.rows"
          :key="r.id"
          :data-task="r.id"
          :class="{ drop: over === r.id }"
          @dragover="emit('hover', $event, g, r)"
          @drop.prevent="emit('drop', g, r)"
        >
          <button
            class="ic-time-grip"
            :disabled="!draggable(r)"
            :draggable="draggable(r)"
            @dragstart="emit('start', $event, r)"
            @dragend="emit('end')"
            @click="open(r)"
            :aria-label="'调整 ' + identity(r)"
          >
            <GripVertical v-if="draggable(r)" /><LockKeyhole v-else />
          </button>
          <input
            type="checkbox"
            :checked="selected.has(r.id)"
            :aria-label="'选择 ' + r.bill + ' ' + identity(r)"
            @change="emit('pick', r)"
          />
          <button class="ic-time-task" @click="open(r)" :title="describe(r)">
            <b>{{ identity(r) }}</b
            ><small
              >{{ r.bill }} · 欠 {{ format(r.left) }} 啤
              <span v-if="marks.lines.has(r.id)">· 未发布</span></small
            >
          </button>
          <div class="ic-time-setup" v-if="slotTimes(r)">
            <span>{{ r.slot?.setup ? changeTitle(r) : '无需准备' }}</span>
            <small v-if="r.slot?.setup">准备 {{ time(r.slot.prepare) }}</small>
          </div>
          <button v-if="slotTimes(r)" class="ic-time-range" @click="jumpTo(r)" title="在时间轴定位">
            {{ time(r.slot?.start) }} → {{ time(r.slot?.end) }}
            <small
              ><span>入库 {{ time(r.slot?.stock) }}</span>
              <span>· 交期 {{ r.due?.slice(5) || '—' }}</span></small
            >
          </button>
          <span class="ic-time-block" v-else>{{ r.slot?.issues.join('、') || lineStatus(r) }}</span>
          <button
            v-if="deliveryDays(r)"
            class="risk"
            :title="deliveryTitle(r)"
            @click="emit('delivery', [r])"
          >
            {{ deliveryText(r) }}
          </button>
          <span v-else :class="{ warn: pending(r) }">{{ queueState(r) }}</span>
        </div>
      </div>
    </section>
    <div
      v-if="tip"
      class="ic-time-tip"
      :class="{ below: tip.below }"
      :style="{ left: tip.left + 'px', top: tip.top + 'px' }"
      aria-hidden="true"
    >
      <b>{{ tip.row.machine }} · {{ identity(tip.row) }}</b>
      <span>{{ tip.row.bill }} · 欠 {{ format(tip.row.left) }} 啤 · {{ status(tip.row) }}</span>
      <span v-if="tip.row.slot?.setup"
        >{{ changeTitle(tip.row) }} · {{ time(tip.row.slot.prepare) }} 开始</span
      >
      <span>开啤 {{ time(tip.row.slot?.start) }} → 完工 {{ time(tip.row.slot?.end) }}</span>
      <span>入库 {{ time(tip.row.slot?.stock) }} · 交期 {{ format(tip.row.due) }}</span>
      <span v-if="marks.lines.has(tip.row.id)">未发布 · {{ marks.lines.get(tip.row.id) }}</span>
    </div>
  </div>
</template>
