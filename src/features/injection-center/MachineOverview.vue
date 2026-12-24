<script setup lang="ts">
import { computed, inject, nextTick, onBeforeUnmount, ref, watch, type ObjectDirective } from 'vue'
import { jointHintKey } from './joint'
import {
  ChevronDown,
  ChevronRight,
  LockKeyhole,
  GripVertical,
  AlertTriangle,
  ArrowRight,
  CircleHelp,
} from '@lucide/vue'
import { format, pending, time, type Board, type Line } from './model'
import { needsQueue, deliveryDays } from './workflow'
import { deliveryWindow, tightest } from './attention'
import { planMark, planTitle, usePace } from './pace'
import { lastOutputs } from './desk'
import PaceBar from './PaceBar.vue'
import {
  availability,
  changeTitle,
  changeTime,
  shortChangeTime,
  deliveryText,
  deliveryTitle,
  queueState,
  stationGroups,
  transition,
  type DraftMarks,
  type LinkKind,
  type StationGroup,
} from './overview'
import StationTask from './StationTask.vue'
const props = defineProps<{
  board: Board
  groups: StationGroup[]
  marks: DraftMarks
  identifiers: Map<string, string>
  linked: Set<string>
  selected: string[]
  moving?: Line
  over: string
  searchKey: string
}>()
const emit = defineEmits<{
  details: [row: Line, tab?: string]
  relate: [row: Line, kind: LinkKind]
  delivery: [rows: Line[]]
  pace: [rows: Line[]]
  output: [row: Line]
  pick: [row: Line]
  start: [event: DragEvent, row: Line]
  hover: [event: DragEvent, group: StationGroup, row?: Line]
  drop: [group: StationGroup, row?: Line]
  end: []
}>()
const expanded = defineModel<Set<string>>('expanded', { required: true })
const folded = ref(new Set<string>())
// 同一机台可能同时有迟交、待核和班产预警，展开后的队列标题要贴着实际行高。
const headerObserver =
  typeof ResizeObserver === 'undefined'
    ? undefined
    : new ResizeObserver((entries) => {
        for (const { target, borderBoxSize } of entries) {
          const height = borderBoxSize?.[0]?.blockSize ?? target.getBoundingClientRect().height
          target.parentElement?.style.setProperty('--ic-rack-height', height + 'px')
        }
      })
const vRackHeight: ObjectDirective<HTMLElement, boolean> = {
  mounted(el, { value }) {
    if (value) headerObserver?.observe(el)
  },
  updated(el, { value, oldValue }) {
    if (value === oldValue) return
    if (value) headerObserver?.observe(el)
    else headerObserver?.unobserve(el)
  },
  beforeUnmount(el) {
    headerObserver?.unobserve(el)
  },
}
onBeforeUnmount(() => headerObserver?.disconnect())
const pace = usePace()
const joint = inject(jointHintKey, null)
const transfers = computed(() => new Map(joint?.plan.value?.changes.map((c) => [c.id, c])))
const output = computed(() => lastOutputs(props.board))
const shiftName = computed(() => props.board.shift.day.slice(5) + ' ' + props.board.shift.shift)
const groups = computed(() =>
  stationGroups(props.groups, props.board.rows).map((g) => {
    const changed = props.marks.machines.get(g.key)
    const risk = g.late.map((r) => taskName(r) + ' · ' + deliveryText(r))
    const checks = g.checks.map((r) => taskName(r) + ' · ' + queueState(r))
    const machine = g.m
    const cell = g.first && output.value.get(g.first.id)
    const options = g.queue.filter((r) => transfers.value.has(r.id))
    const group = options[0] && transfers.value.get(options[0].id)
    const suggested =
      !joint?.computing.value && !transfers.value.size
        ? g.queue.find((r) => pace.value?.lines[r.id]?.suggestion)
        : undefined
    const run = pace.value && props.board.deadlines?.runs[g.key]
    const installed = props.board.mounted?.[g.key]?.tool
    const limits =
      machine &&
      [
        machine.id,
        machine.workshop,
        machine.rating,
        machine.kind,
        machine.spec,
        machine.arm,
        machine.screw,
        machine.fixture,
        machine.limits,
        machine.ban && '禁用 ' + machine.ban,
        machine.only && '限用 ' + machine.only,
        installed && '在机 ' + installed,
      ]
        .filter(Boolean)
        .join(' · ')
    return {
      ...g,
      changed,
      limits,
      warnings: g.queue.filter((r) => pace.value?.lines[r.id]?.estimate?.warning).length,
      cell,
      suggested,
      group,
      options,
      offer: suggested && pace.value?.lines[suggested.id]?.suggestion?.machine,
      gap: run?.required ? Math.max(0, run.required - run.best) : 0,
      riskText: [...risk, ...checks].join('\n'),
      queued: new Map(g.queue.map((r, i) => [r.id, i + 1])),
      window: tightest(g.queue),
      pool: !machine && g.rows.every(needsQueue),
      related: g.rows.filter((r) => props.linked.has(r.id)).length,
      selected: g.rows.filter((r) => props.selected.includes(r.id)).length,
    }
  }),
)
type Group = (typeof groups.value)[number]
function opened(g: Group) {
  return (
    !g.m ||
    expanded.value.has(g.key) ||
    ((!!props.searchKey || g.selected > 0) && !folded.value.has(g.key))
  )
}
async function toggle(g: Group, event: MouseEvent) {
  if (!g.m || !(g.rows.length || g.changed)) return
  const keys = new Set(expanded.value)
  const closing = opened(g)
  const header = (event.currentTarget as HTMLElement).closest<HTMLElement>('.ic-rack-row')
  if (closing) {
    keys.delete(g.key)
    folded.value.add(g.key)
  } else {
    keys.add(g.key)
    folded.value.delete(g.key)
  }
  expanded.value = keys
  await nextTick()
  if (!header?.isConnected) return
  const grid = header.closest<HTMLElement>('.ic-grid')
  if (!grid) return
  // When a long queue folds its sticky header returns to its original
  // position. Keep that machine visible instead of jumping to another one.
  const bounds = grid.getBoundingClientRect()
  const top = bounds.top + (grid.querySelector<HTMLElement>('.ic-rack-head')?.offsetHeight || 0)
  const row = header.getBoundingClientRect()
  if (row.top < top) grid.scrollTop -= top - row.top
  else if (!closing) {
    const body = header.nextElementSibling
    const target = body?.querySelector('.ic-queued') ?? body?.querySelector('details')
    if (!target) return
    const extra = target.getBoundingClientRect().bottom - bounds.bottom
    if (extra > 0) grid.scrollTop += Math.min(extra + 6, row.top - top)
  }
}
function taskName(r: Line) {
  return [r.mold, r.name, props.identifiers.get(r.id)].filter(Boolean).join(' ')
}
function canMove(r: Line) {
  return !r.locked && r.status !== '生产中' && r.left > 0 && (!!r.slot || needsQueue(r))
}
watch([() => props.searchKey, () => props.board.actor], () => folded.value.clear())
</script>
<template>
  <div class="ic-rack-head ic-rack-layout" role="row">
    <span role="columnheader">机台 / 机安</span>
    <span role="columnheader">当前 / 首单</span>
    <span
      role="columnheader"
      class="ic-right ic-last-head"
      :title="'当前明细 · ' + board.shift.day + ' ' + board.shift.shift + '本厂实报（啤）'"
      >实报（啤）<small>{{ shiftName }}</small></span
    >
    <span role="columnheader" class="ic-right">欠数（啤）</span>
    <span role="columnheader" class="ic-middle">生产准备</span>
    <span role="columnheader">下一单</span>
    <span
      role="columnheader"
      class="ic-middle"
      title="下一单之后的数量和第三单名称，展开时显示完整队列总数"
      >队列</span
    >
    <span role="columnheader">预计空闲</span>
    <span role="columnheader" title="首单交期。若排期有风险，优先显示整台机的异常"
      >交期 / 关注</span
    >
  </div>
  <section
    v-for="g in groups"
    :key="g.key"
    class="ic-rack"
    role="rowgroup"
    :data-group="g.key"
    :class="{
      'is-open': opened(g),
      'has-draft': g.changed,
      'has-related': g.related,
    }"
  >
    <div
      v-if="g.m"
      v-rack-height="opened(g)"
      class="ic-rack-layout ic-rack-row"
      role="row"
      :class="{
        drop: over === 'g' + g.key,
        'can-expand': g.rows.length || g.changed,
      }"
      @click="toggle(g, $event)"
      @dragover="emit('hover', $event, g)"
      @drop.prevent="emit('drop', g)"
    >
      <div class="ic-rack-station" role="gridcell">
        <button
          @click.stop="toggle(g, $event)"
          type="button"
          :aria-expanded="opened(g)"
          :title="[g.limits, ...(g.changed || [])].filter(Boolean).join('\n')"
          :aria-label="
            (opened(g) ? '收起' : '展开') +
            g.key +
            '机排期，共 ' +
            g.queue.length +
            ' 条' +
            (g.changed ? '，有未发布调整' : '')
          "
          :disabled="!g.rows.length && !g.changed"
        >
          <ChevronDown v-if="opened(g)" /><ChevronRight v-else />
          <strong>{{ g.key }}</strong>
          <span class="ic-rating">{{ g.m.rating || '—' }}</span>
          <small v-if="g.m.kind?.includes('高速')">高速</small>
        </button>
      </div>
      <div role="gridcell" class="ic-rack-first">
        <StationTask
          v-if="g.first"
          :row="g.first"
          :identifier="identifiers.get(g.first.id)"
          current
          :changed="marks.lines.get(g.first.id)"
          :linked="linked.has(g.first.id)"
          @detail="emit('details', $event)"
          @relate="(r, k) => emit('relate', r, k)"
        />
        <span v-else class="ic-empty-slot">{{
          g.m.stopped ? '—' : g.rows.length ? '暂无在排任务' : '未排单'
        }}</span>
      </div>
      <div role="gridcell" class="ic-shift-cell ic-right">
        <button
          v-if="g.cell"
          type="button"
          :disabled="!pace"
          :class="{ 'is-empty': g.cell.pending }"
          :title="
            g.cell.row.bill +
            ' · ' +
            g.cell.row.mold +
            ' · ' +
            shiftName +
            ' · ' +
            (g.cell.pending ? '待补有效啤数' : '查看或更正本班实报')
          "
          :aria-label="
            g.key +
            ' ' +
            taskName(g.cell.row) +
            ' ' +
            shiftName +
            ' ' +
            (g.cell.pending ? '补录产量' : '实报 ' + format(g.cell.actual) + ' 啤，核对产量')
          "
          @click.stop="emit('output', g.cell.row)"
        >
          <small>{{ board.shift.shift }}</small
          >{{ g.cell.pending ? '待补' : format(g.cell.actual) }}
        </button>
        <span
          v-else-if="g.first"
          class="ic-empty-slot"
          title="这条明细没有上一班实报或没有唯一对应的待核机台"
          >—</span
        >
      </div>
      <div
        role="gridcell"
        class="ic-first-left ic-right"
        :class="{ 'is-long': g.first && g.first.left >= 10000000 }"
      >
        <template v-if="g.first">
          <button
            :title="
              '已啤 ' +
              format(g.first.done) +
              ' / 需啤 ' +
              format(g.first.qty) +
              ' · 点击核对产量' +
              (planTitle(g.first, pace) ? '\n' + planTitle(g.first, pace) : '')
            "
            :aria-label="g.first.mold + ' 欠 ' + format(g.first.left) + ' 啤，核对产量'"
            @click.stop="emit('details', g.first, '产量')"
          >
            <PaceBar
              v-if="(g.first.done > 0 || planMark(g.first, pace) != null) && g.first.left < 1000000"
              :actual="g.first.done"
              :total="g.first.qty"
              :plan="planMark(g.first, pace)"
            />
            {{ format(g.first.left) }}
          </button>
          <small>{{ g.first.slot?.end ? '完工 ' + time(g.first.slot.end) : '时间待核' }}</small>
        </template>
      </div>
      <div role="gridcell" class="ic-connection ic-middle">
        <span
          v-if="g.next"
          :class="{ 'is-run': transition(g.next) === '续啤' }"
          :title="changeTitle(g.next)"
        >
          {{ transition(g.next) }}<ArrowRight />
        </span>
        <small
          v-if="g.next && transition(g.next) && transition(g.next) !== '续啤'"
          :title="changeTitle(g.next)"
          >{{ shortChangeTime(g.next) }}</small
        >
      </div>
      <div role="gridcell" class="ic-rack-next">
        <StationTask
          v-if="g.next"
          :row="g.next"
          :identifier="identifiers.get(g.next.id)"
          :changed="marks.lines.get(g.next.id)"
          :linked="linked.has(g.next.id)"
          @detail="emit('details', $event)"
          @relate="(r, k) => emit('relate', r, k)"
        />
        <span v-else-if="g.first" class="ic-empty-slot">—</span>
      </div>
      <div role="gridcell" class="ic-count ic-middle">
        <span v-if="g.queue.length && (opened(g) || searchKey || g.selected || g.related)"
          >共 {{ g.queue.length }} 条</span
        >
        <span v-else-if="g.queue.length > 2" :title="'完整排期 ' + g.queue.length + ' 条'"
          >后续 {{ g.queue.length - 2 }}</span
        >
        <span v-else-if="g.queue.length" class="ic-no-tail" title="展开完整队列"
          >{{ g.queue.length }} 条</span
        >
        <small v-if="g.selected" class="ic-chosen-count">选中 {{ g.selected }}</small>
        <small v-else-if="g.related" class="ic-chosen-count">关联 {{ g.related }}</small>
        <button
          v-else-if="g.queue[2]"
          class="ic-third-job"
          :title="'第 3 单 · ' + taskName(g.queue[2]) + ' · ' + g.queue[2].bill"
          :aria-label="g.key + ' 第 3 单 ' + taskName(g.queue[2]) + '，查看排期'"
          @click.stop="emit('details', g.queue[2])"
        >
          {{ g.queue[2].name || g.queue[2].mold }}
        </button>
      </div>
      <div
        role="gridcell"
        class="ic-station-end"
        :data-timed="Boolean(g.end && !g.m.stopped)"
        :class="{ warn: g.queue.length && !g.end }"
      >
        {{ availability(g.m, g) }}
      </div>
      <div role="gridcell" class="ic-attention" :title="g.riskText">
        <button
          v-if="g.late.length"
          class="risk ic-late-link"
          :aria-label="g.key + '机迟交 ' + g.late.length + ' 条，查看交期'"
          @click.stop="emit('delivery', g.late)"
        >
          <AlertTriangle />迟交 {{ g.late.length }} 条
        </button>
        <button
          v-if="g.checks.length === 1"
          class="warn"
          :aria-label="g.key + '机待核 1 条，查看明细'"
          @click.stop="emit('details', g.checks[0]!)"
        >
          <CircleHelp />待核 1 条
        </button>
        <span v-else-if="g.checks.length" class="warn"
          ><CircleHelp />待核 {{ g.checks.length }} 条</span
        >
        <button
          v-if="g.warnings && !g.m.stopped"
          class="ic-pace-link"
          :aria-label="g.key + '机班产预警 ' + g.warnings + ' 条，查看计划对照'"
          :title="
            g.offer && g.suggested
              ? '试排 ' + taskName(g.suggested) + ' → ' + g.offer + '，仅预览'
              : '按近期班产推算，可能影响交期。查看本机计划对照'
          "
          @click.stop="emit('pace', g.queue)"
        >
          <b>班产预警 {{ g.warnings }}</b>
          <small v-if="!g.late.length && !g.checks.length && g.offer" class="ic-preview-target"
            ><span>{{ g.suggested?.name || '试排' }}</span
            >→{{ g.offer }}</small
          >
          <small
            v-else-if="!g.group && !g.late.length && !g.checks.length && g.gap"
            :title="'按期所需班产比近期最高还差 ' + format(g.gap) + ' 啤'"
            >较最高差 {{ format(g.gap) }} 啤</small
          >
        </button>
        <button
          v-if="g.group && !g.checks.length && (!g.late.length || !g.warnings)"
          class="ic-joint-route"
          :title="g.key + ' · 查看联合试排，未改草稿'"
          :aria-label="
            g.key +
            '机联合试排 ' +
            g.options.map((r) => taskName(r) + ' 调至 ' + transfers.get(r.id)?.machine).join('、')
          "
          @click.stop="joint?.open()"
        >
          <template v-if="g.options.length === 1"
            ><span>{{ g.options[0]?.name || '联排' }}</span
            >→{{ g.group.machine }}</template
          >
          <template v-else>联排 {{ g.options.length }} 条</template>
        </button>
        <button
          v-if="g.window && !g.late.length && !g.warnings && !g.checks.length && !g.m.stopped"
          class="ic-tight"
          :class="{ critical: g.window.critical }"
          :title="
            g.window.row.bill +
            ' · ' +
            g.window.row.mold +
            ' · 预计入库 ' +
            time(g.window.row.slot?.stock)
          "
          @click.stop="emit('delivery', [g.window.row])"
        >
          第{{ g.queued.get(g.window.row.id) }}单 · {{ g.window.label }}
        </button>
        <button
          v-else-if="g.first && !g.late.length && !g.warnings && !g.checks.length && !g.m.stopped"
          class="ic-first-due"
          :title="deliveryTitle(g.first)"
          :aria-label="
            g.key +
            ' ' +
            taskName(g.first) +
            ' 交期 ' +
            (g.first.due || '待核') +
            '，查看入库与交期'
          "
          @click.stop="emit('details', g.first)"
        >
          {{ g.first.due ? time(g.first.due) : '交期待核' }}
        </button>
        <span v-if="!g.late.length && !g.checks.length && g.m.stopped && g.m.reason" class="warn">{{
          g.m.reason
        }}</span>
      </div>
    </div>
    <div v-else class="ic-open-pool">
      {{ g.pool ? '待排池' : '未排机明细' }} · {{ g.rows.length }} 条
    </div>

    <div class="ic-rack-expanded" v-if="opened(g)">
      <div v-if="g.m" class="ic-station-note">
        <span
          >{{ g.key }}机 · {{ searchKey ? '筛选结果 ' + g.rows.length + ' 条' : '完整排期' }}</span
        >
        <small v-if="g.limits">{{ g.limits }}</small>
        <details v-if="g.changed">
          <summary>未发布调整 {{ g.changed.length }} 条</summary>
          <p v-for="(s, i) in g.changed" :key="i">{{ s }}</p>
        </details>
      </div>
      <div v-if="g.rows.length" class="ic-queue-cols ic-queue-legend" role="row">
        <span role="columnheader">顺序</span>
        <span role="columnheader">工模 / 单号</span>
        <span role="columnheader">颜色 / 原料</span>
        <span role="columnheader" class="ic-right">已啤 / 需啤</span>
        <span role="columnheader" class="ic-right">欠数</span>
        <span role="columnheader">准备</span>
        <span role="columnheader">完工 / 入库</span>
        <span role="columnheader">交期</span>
        <span role="columnheader">状态</span>
      </div>
      <div
        v-for="r in g.rows"
        :key="r.id"
        role="row"
        class="ic-queue-cols ic-queued"
        :class="{
          drop: over === r.id,
          dragging: moving?.id === r.id,
          'is-linked': linked.has(r.id),
          selected: selected.includes(r.id),
        }"
        :data-line="r.id"
        @dblclick="emit('details', r)"
        @dragover="r.slot && emit('hover', $event, g, r)"
        @drop.prevent="r.slot && emit('drop', g, r)"
      >
        <div role="gridcell" class="ic-queue-control">
          <button
            :draggable="canMove(r)"
            :title="canMove(r) ? '拖动调序 · 点击排机' : '查看排机'"
            :aria-label="taskName(r) + ' 排机'"
            @dragstart="emit('start', $event, r)"
            @dragend="emit('end')"
            @click="emit('details', r, '排机')"
          >
            <GripVertical v-if="canMove(r)" /><LockKeyhole v-else />{{ g.queued.get(r.id) || '—' }}
          </button>
          <input
            type="checkbox"
            :checked="selected.includes(r.id)"
            :aria-label="'选择 ' + r.bill + ' ' + taskName(r)"
            @change="emit('pick', r)"
          />
        </div>
        <div role="gridcell" class="ic-queued-task">
          <StationTask
            :row="r"
            :identifier="identifiers.get(r.id)"
            :changed="marks.lines.get(r.id)"
            @detail="emit('details', $event)"
            @relate="(r, k) => emit('relate', r, k)"
          />
        </div>
        <div
          role="gridcell"
          :title="[r.color, r.powder, r.material].filter(Boolean).join(' · ')"
          class="ic-queued-color"
        >
          {{ [r.color, r.powder].filter(Boolean).join(' ') || '—' }}<small>{{ r.material }}</small>
        </div>
        <div
          role="gridcell"
          class="ic-queued-done ic-right"
          :title="planTitle(r, pace)"
          :class="{ 'is-long': r.qty >= 10000000 }"
        >
          <button
            @click="emit('details', r, '产量')"
            :aria-label="r.mold + ' 已啤 ' + format(r.done) + '，需啤 ' + format(r.qty)"
          >
            <span>{{ format(r.done) }} /</span><span>{{ format(r.qty) }}</span>
          </button>
          <PaceBar :actual="r.done" :total="r.qty" :plan="planMark(r, pace)" />
        </div>
        <b
          role="gridcell"
          class="ic-queued-left ic-right"
          :class="{ 'is-long': r.left >= 10000000 }"
          >{{ format(r.left) }}</b
        >
        <div
          role="gridcell"
          class="ic-queued-change"
          :class="{ 'has-transition': transition(r) }"
          :title="changeTitle(r)"
        >
          {{ transition(r) || '—' }}<small v-if="transition(r)">{{ changeTime(r) }}</small>
        </div>
        <div role="gridcell" class="ic-queued-end" :title="deliveryTitle(r)">
          {{ r.slot?.blocked ? '时间待核' : time(r.slot?.end)
          }}<small v-if="r.slot?.stock">入库 {{ r.slot.stock.slice(5, 10) }}</small>
        </div>
        <div role="gridcell" class="ic-queued-due" :title="deliveryTitle(r)">
          {{ time(r.due)
          }}<button
            v-if="deliveryDays(r)"
            class="ic-late-link risk"
            :aria-label="r.mold + ' ' + deliveryText(r) + '，查看交期'"
            @click="emit('delivery', [r])"
          >
            {{ deliveryText(r) }}
          </button>
          <button
            v-else-if="deliveryWindow(r)"
            class="ic-tight"
            :class="{ critical: deliveryWindow(r)?.critical }"
            @click.stop="emit('delivery', [r])"
          >
            {{ deliveryWindow(r)?.label }}
          </button>
          <small v-else-if="deliveryText(r)" class="warn">{{ deliveryText(r) }}</small>
        </div>
        <div role="gridcell" class="ic-queue-state">
          <button
            @click="emit('details', r, needsQueue(r) ? '排机' : '详情')"
            :class="{
              warn: pending(r),
              risk: r.slot?.level === '不可接',
              'ic-good': r.status === '生产中',
            }"
          >
            {{ queueState(r) }}
          </button>
        </div>
      </div>
    </div>
  </section>
</template>
