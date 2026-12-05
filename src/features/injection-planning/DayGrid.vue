<script setup lang="ts">
import { computed, ref, nextTick, watch } from 'vue'
import { useVirtualizer } from '@tanstack/vue-virtual'
import { ChevronRight, Cpu, LockKeyhole } from '@lucide/vue'
import { shown, stateName, type DayResponse, type DayRow, type Layout } from './dailyTypes'
const props = defineProps<{
  page: DayResponse
  layout: Layout[]
  analysis: boolean
  selected: string
}>()
const emit = defineEmits<{
  inspect: [row: DayRow]
  select: [row: DayRow]
  edit: [row: DayRow, key: string]
  paste: [text: string]
  filter: [key: string]
  resize: [key: string, width: number]
}>()
const viewport = ref<HTMLElement>()
const cols = computed(() =>
  props.layout
    .filter((c) => c.visible)
    .sort((a, b) => Number(b.frozen) - Number(a.frozen))
    .map((c) => ({
      ...props.page.columns.find((v) => v.key === c.key)!,
      ...c,
    })),
)
const items = computed(() => {
  const all: { type: 'group' | 'row'; row: DayRow }[] = []
  let machine: string | null | undefined = undefined
  for (const row of props.page.data) {
    if (!props.analysis && row.machine_id !== machine) {
      all.push({ type: 'group', row })
      machine = row.machine_id
    }
    all.push({ type: 'row', row })
  }
  return all
})
const virtual = useVirtualizer(
  computed(() => ({
    count: items.value.length,
    getScrollElement: () => viewport.value ?? null,
    estimateSize: (i: number) => (items.value[i]?.type === 'group' ? 31 : 34),
    overscan: 8,
    paddingStart: 0,
  })),
)
const visible = computed(() => virtual.value.getVirtualItems())
const total = computed(() => cols.value.reduce((s, c) => s + c.width, 0) + 76)
function style(c: Layout, i: number) {
  return {
    width: c.width + 'px',
    minWidth: c.width + 'px',
    maxWidth: c.width + 'px',
    left: c.frozen
      ? 76 +
        cols.value
          .slice(0, i)
          .filter((x) => x.frozen)
          .reduce((s, v) => s + v.width, 0) +
        'px'
      : undefined,
  }
}
const active = ref({ i: 0, j: 0 }),
  anchor = ref<{ i: number; j: number }>(),
  extend = ref(false)
function selectedCell(i: number, j: number) {
  const a = anchor.value,
    b = active.value
  return (
    !!a &&
    i >= Math.min(a.i, b.i) &&
    i <= Math.max(a.i, b.i) &&
    j >= Math.min(a.j, b.j) &&
    j <= Math.max(a.j, b.j)
  )
}
function cellText(row: DayRow, key: string) {
  return key === 'order_no' && !row[key] ? row.demand_code + ' · 需求号' : shown(row[key], key)
}
function compactOrder(row: DayRow) {
  const code = String(row.order_no || row.demand_code)
  return code.length > 9 ? code.slice(0, 3) + '…' + code.slice(-4) : code
}
function copy(e: ClipboardEvent) {
  const a = anchor.value ?? active.value,
    b = active.value
  const lines = items.value
    .slice(Math.min(a.i, b.i), Math.max(a.i, b.i) + 1)
    .filter((x) => x.type === 'row')
    .map((x) =>
      cols.value
        .slice(Math.min(a.j, b.j), Math.max(a.j, b.j) + 1)
        .map((c) => cellText(x.row, c.key))
        .join('\t'),
    )
  if (e.clipboardData) {
    e.preventDefault()
    e.clipboardData.setData('text/plain', lines.join('\n'))
  }
}
function edit(i: number, j: number) {
  const row = items.value[i]?.row,
    col = cols.value[j]
  if (row && col) emit('edit', row, col.key)
}
function focusCell(i: number, j: number) {
  const item = items.value[i]
  if (!item || item.type !== 'row') return
  active.value = { i, j }
  virtual.value.scrollToIndex(i, { align: 'auto' })
  void nextTick(() =>
    requestAnimationFrame(() => {
      viewport.value?.querySelector<HTMLElement>(`[data-cell="${i}-${j}"]`)?.focus({ preventScroll: false })
    }),
  )
}
function focusMachine(machineId: string | null) {
  const index = items.value.findIndex((item) => item.type === 'row' && item.row.machine_id === machineId)
  if (index >= 0) focusCell(index, 0)
}
function focusDemand(id: string) {
  const index = items.value.findIndex((item) => item.type === 'row' && item.row.id === id)
  if (index >= 0) focusCell(index, active.value.j)
}
defineExpose({ focusMachine, focusDemand })
function focusRow(i: number, j: number) {
  active.value = { i, j }
  const item = items.value[i]
  if (item?.type === 'row') emit('inspect', item.row)
}
function progress(row: DayRow) {
  if (row.completed == null || row.required == null || Number(row.required) <= 0) return undefined
  return Math.max(0, Math.min(100, (Number(row.completed) * 100) / Number(row.required))) + '%'
}
function keys(e: KeyboardEvent, i: number, j: number) {
  if (e.key === 'F2') {
    e.preventDefault()
    edit(i, j)
    return
  }
  if (e.key === 'Enter') {
    e.preventDefault()
    emit('select', items.value[i]!.row)
    return
  }
  if (!['ArrowRight', 'ArrowLeft', 'ArrowDown', 'ArrowUp', 'Home', 'End'].includes(e.key)) return
  e.preventDefault()
  extend.value = e.shiftKey
  if (e.shiftKey) {
    anchor.value ??= { i, j }
  } else {
    anchor.value = undefined
  }
  if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
    const step = e.key === 'ArrowDown' ? 1 : -1
    do {
      i += step
    } while (items.value[i]?.type === 'group')
  } else if (e.key === 'Home') j = 0
  else if (e.key === 'End') j = cols.value.length - 1
  else j += e.key === 'ArrowRight' ? 1 : -1
  focusCell(i, Math.min(cols.value.length - 1, Math.max(0, j)))
}
function resize(e: PointerEvent, c: Layout) {
  const grip = e.currentTarget as HTMLElement,
    start = e.clientX,
    initial = c.width
  grip.setPointerCapture(e.pointerId)
  const move = (ev: PointerEvent) =>
    emit('resize', c.key, Math.max(64, Math.min(640, initial + ev.clientX - start)))
  const stop = () => {
    grip.removeEventListener('pointermove', move)
    grip.removeEventListener('lostpointercapture', stop)
  }
  grip.addEventListener('pointermove', move)
  grip.addEventListener('lostpointercapture', stop)
}
watch(
  () => props.page,
  () => {
    anchor.value = undefined
    if (viewport.value) viewport.value.scrollTop = 0
    active.value = {
      i: Math.max(
        0,
        items.value.findIndex((x) => x.type === 'row'),
      ),
      j: 0,
    }
  },
  { immediate: true },
)
watch(
  () => cols.value.map((c) => c.key).join('|'),
  () => {
    anchor.value = undefined
    active.value = { i: active.value.i, j: 0 }
  },
)
</script>
<template>
  <div
    ref="viewport"
    class="day-scroll"
    role="region"
    tabindex="0"
    @copy="copy"
    @paste.prevent="emit('paste', $event.clipboardData?.getData('text/plain') ?? '')"
    @keydown.self.down.prevent="
      focusCell(
        Math.max(
          0,
          items.findIndex((x) => x.type === 'row'),
        ),
        0,
      )
    "
    @keydown.self.enter.prevent="
      focusCell(
        Math.max(
          0,
          items.findIndex((x) => x.type === 'row'),
        ),
        0,
      )
    "
    aria-label="按机台分组的生产日计划，使用方向键移动，Enter 打开详情"
  >
    <div
      role="grid"
      :aria-rowcount="items.length + 1"
      :aria-colcount="cols.length + 1"
      :style="{ minWidth: total + 'px' }"
    >
      <div role="row" class="day-head">
        <div role="columnheader" class="position sticky-cell">
          <span class="wide-rank">工位队列</span><span class="mobile-identity">队位 / 单号</span>
        </div>
        <div
          v-for="(col, j) in cols"
          :key="col.key"
          role="columnheader"
          :class="{ 'sticky-cell': col.frozen }"
          :style="style(col, j)"
        >
          <button type="button" :title="col.source + ' · 筛选' + col.label" @click="emit('filter', col.key)">
            {{ col.label }}<small v-if="col.unit && col.type === 'number'">{{ col.unit }}</small
            ><small v-if="col.key === 'stock_in'">预计</small>
          </button>
          <span
            class="grip"
            role="separator"
            tabindex="0"
            :aria-label="'调整' + col.label + '列宽'"
            aria-orientation="vertical"
            aria-valuemin="64"
            aria-valuemax="640"
            :aria-valuenow="col.width"
            @pointerdown.prevent="resize($event, col)"
            @keydown.left.prevent="emit('resize', col.key, Math.max(64, col.width - 12))"
            @keydown.right.prevent="emit('resize', col.key, Math.min(640, col.width + 12))"
          ></span>
        </div>
      </div>
      <div class="day-body" :style="{ height: virtual.getTotalSize() + 'px' }">
        <template v-for="v in visible" :key="String(v.key)"
          ><div
            v-if="items[v.index]"
            role="row"
            :aria-rowindex="v.index + 2"
            class="virtual-row"
            :class="{
              group: items[v.index]!.type === 'group',
              selected: items[v.index]!.type === 'row' && items[v.index]!.row.id === selected,
              running: items[v.index]!.type === 'row' && items[v.index]!.row.actual === 'running',
            }"
            :style="{
              height: v.size + 'px',
              transform: 'translateY(' + v.start + 'px)',
            }"
          >
            <div
              v-if="items[v.index]!.type === 'group'"
              role="gridcell"
              :aria-colspan="cols.length + 1"
              class="group-title"
            >
              <Cpu :size="16" /><b>{{ items[v.index]!.row.machine || '待分配机台' }}</b
              ><span>{{ items[v.index]!.row.workshop || '车间待核' }}</span>
              <span>机安 {{ shown(items[v.index]!.row.capability.machine_a) }} A</span
              ><span>机械手 {{ shown(items[v.index]!.row.capability.robot_arm) }}</span>
            </div>
            <template v-else>
              <button
                class="position sticky-cell row-position"
                type="button"
                :aria-label="'查看 ' + items[v.index]!.row.demand_code"
                @click="emit('select', items[v.index]!.row)"
              >
                <span class="rank-text"
                  ><LockKeyhole v-if="items[v.index]!.row.locked" aria-label="已锁定" :size="11" /><span
                    v-if="items[v.index]!.row.actual === 'running'"
                    class="text-primary"
                    >在机</span
                  >{{ items[v.index]!.row.queue_kind === 'candidate' ? '候选 ' : ''
                  }}{{ items[v.index]!.row.sequence ?? '—' }}<ChevronRight :size="12"
                /></span>
                <span
                  class="mobile-identity"
                  :title="shown(items[v.index]!.row.order_no || items[v.index]!.row.demand_code)"
                  >{{ compactOrder(items[v.index]!.row) }}</span
                >
              </button>
              <div
                v-for="(c, j) in cols"
                :key="c.key"
                role="gridcell"
                class="data-cell"
                :data-cell="v.index + '-' + j"
                :class="{
                  'sticky-cell': c.frozen,
                  numeric: c.type === 'number',
                  range: selectedCell(v.index, j),
                  unknown: items[v.index]!.row[c.key] == null,
                  forecast: c.source === '预测',
                  identity: c.key === 'order_no',
                  'mold-cell': c.key === 'mold',
                  'last-frozen': c.frozen && !cols[j + 1]?.frozen,
                  'late-value':
                    c.key === 'slack' &&
                    items[v.index]!.row.slack != null &&
                    Number(items[v.index]!.row.slack) < 0,
                }"
                :tabindex="active.i === v.index && active.j === j ? 0 : -1"
                :style="style(c, j)"
                :title="shown(items[v.index]!.row[c.key], c.key)"
                @focus="focusRow(v.index, j)"
                @click="emit('inspect', items[v.index]!.row)"
                @pointerdown="anchor = $event.shiftKey ? (anchor ?? { ...active }) : undefined"
                @keydown="keys($event, v.index, j)"
                @dblclick="edit(v.index, j)"
              >
                <span
                  v-if="c.key === 'machine'"
                  class="activity"
                  :title="stateName[items[v.index]!.row.actual]"
                  :data-live="items[v.index]!.row.actual === 'running'"
                ></span
                ><span :class="{ 'order-code': c.key === 'order_no' }">{{
                  cellText(items[v.index]!.row, c.key)
                }}</span>
                <span v-if="c.key === 'order_no'" class="order-state">
                  <b :data-state="items[v.index]!.row.actual">{{
                    stateName[items[v.index]!.row.actual] || '状态待核'
                  }}</b>
                  <span :data-ready="items[v.index]!.row.ready">{{
                    items[v.index]!.row.ready === true
                      ? '已齐料'
                      : items[v.index]!.row.ready === false
                        ? '未确认齐料'
                        : '齐料待核'
                  }}</span>
                  <em v-if="items[v.index]!.row.hold">暂停</em>
                </span>
                <span
                  v-if="c.key === 'completed' && progress(items[v.index]!.row)"
                  class="cell-meter"
                  aria-hidden="true"
                  ><i :style="{ width: progress(items[v.index]!.row) }"
                /></span>
                <small
                  v-if="
                    c.key === 'slack' &&
                    items[v.index]!.row.slack != null &&
                    Number(items[v.index]!.row.slack) < 0
                  "
                  >逾期</small
                >
                <small v-if="c.key === 'balance' && Number(items[v.index]!.row.excess) > 0"
                  >超啤 {{ items[v.index]!.row.excess }}</small
                >
              </div>
            </template>
          </div></template
        >
      </div>
    </div>
  </div>
</template>
<style scoped>
.day-scroll {
  overflow: auto;
  max-height: clamp(270px, 63dvh, 780px);
  min-width: 0;
  scrollbar-gutter: stable;
  isolation: isolate;
  border-block: 1px solid var(--border);
  background: var(--card);
  overscroll-behavior: contain;
}
.day-body {
  position: relative;
}
.day-head,
.virtual-row {
  display: flex;
  align-items: stretch;
  width: 100%;
}
.day-head {
  position: sticky;
  top: 0;
  z-index: 5;
  background: var(--secondary);
  height: 38px;
  font-size: 12px;
  font-weight: 600;
}
.day-head > div {
  display: flex;
  align-items: center;
  position: relative;
  padding: 0 9px;
  border-right: 1px solid var(--border);
}
.day-head button {
  text-align: left;
  white-space: nowrap;
}
.grip {
  position: absolute;
  inset: 0 -2px 0 auto;
  width: 7px;
  cursor: col-resize;
  touch-action: none;
}
.grip:focus-visible,
.grip:hover {
  background: var(--primary);
}
.day-head .sticky-cell,
.sticky-cell {
  position: sticky;
  z-index: 2;
  background: inherit;
}
.position {
  width: 76px;
  min-width: 76px;
  left: 0;
  justify-content: center;
}
.virtual-row {
  position: absolute;
  inset: 0 auto auto 0;
  background: var(--card);
  border-bottom: 1px solid var(--border);
  font-size: 13px;
}
.virtual-row:hover,
.virtual-row.selected {
  background: color-mix(in srgb, var(--primary) 6%, var(--card));
}
.virtual-row.group {
  background: color-mix(in srgb, var(--primary) 10%, var(--card));
}
.group-title {
  position: sticky;
  left: 0;
  display: flex;
  gap: 12px;
  align-items: center;
  padding: 0 12px;
  color: var(--foreground);
  font-size: 12px;
}
.group-title svg,
.identity,
.activity {
  color: var(--primary);
}
.group-title span,
.unknown,
.row-position,
small {
  color: var(--muted-foreground);
}
.row-position {
  display: flex;
  align-items: center;
  gap: 3px;
  font-variant-numeric: tabular-nums;
}
.data-cell {
  display: block;
  line-height: 37px;
  padding: 0 9px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  border-right: 1px solid color-mix(in srgb, var(--border) 60%, transparent);
}
.numeric {
  text-align: right;
  font-variant-numeric: tabular-nums;
}
.forecast {
  font-variant-numeric: tabular-nums;
}
.identity {
  font-weight: 600;
}
.data-cell:focus-visible {
  outline: 2px solid var(--ring);
  outline-offset: -2px;
}
.activity {
  display: inline-block;
  vertical-align: middle;
  width: 5px;
  height: 5px;
  margin-right: 5px;
  border: 1px solid currentColor;
  border-radius: 50%;
}
.activity[data-live='true'] {
  background: currentColor;
}
small {
  margin-left: 5px;
  font-size: 10px;
}
.data-cell.range {
  background: color-mix(in srgb, var(--primary) 14%, var(--card));
}
@media (max-width: 640px) {
  .data-cell.sticky-cell:not([data-cell$='-0']),
  .day-head .sticky-cell:nth-child(n + 3) {
    position: static;
  }
  .group-title {
    gap: 6px;
  }
}

.day-scroll {
  flex: 1 1 0;
  min-height: 100px;
  max-height: none;
  scrollbar-color: #94aaa9 #edf3f2;
  scrollbar-width: thin;
}
.day-head {
  height: 35px;
  background: #eaf1f1;
  color: #38515b;
}
.virtual-row {
  background: #fff;
  border-bottom-color: #e2eaea;
}
.virtual-row:nth-child(even) {
  background: #f7fafa;
}
.virtual-row.group {
  background: #e2edeb;
  border-block: 1px solid #c4d7d2;
  color: #29483f;
}
.group-title {
  gap: 12px;
  font-size: 12px;
}
.group-title b,
.identity,
.numeric,
.forecast {
  font-variant-numeric: tabular-nums;
}
.group-title b {
  font: 650 13px var(--station-mono);
}
.data-cell {
  line-height: 33px;
  border-right-color: #eaf0ef;
  font-size: 13px;
}
.data-cell.sticky-cell,
.row-position {
  background: #f0f5f3;
}
.data-cell.mold-cell {
  color: #385b58;
}
.data-cell.identity {
  font-weight: 650;
  color: #133e3a;
}
.last-frozen {
  box-shadow: inset -1px 0 #acc2bc;
}
.virtual-row:hover .data-cell,
.virtual-row:hover .row-position {
  background: #e8f2ee;
}
.virtual-row.selected .data-cell,
.virtual-row.selected .row-position {
  background: #d7eee6;
}
.virtual-row.running .row-position {
  border-left: 3px solid var(--station-live);
  font-weight: 650;
}
.virtual-row .data-cell.range {
  background: #c4e3d8;
}
.forecast {
  color: var(--station-forecast);
}
.data-cell.late-value,
.late-value small {
  color: var(--station-danger);
  font-weight: 650;
}
.data-cell.unknown {
  color: #607277;
}
.data-cell:has(.cell-meter) {
  position: relative;
}
.data-cell.sticky-cell:has(.cell-meter) {
  position: sticky;
}
.cell-meter {
  position: absolute;
  inset: auto 9px 3px;
  height: 2px;
  background: #dce8e3;
  pointer-events: none;
}
.cell-meter i {
  display: block;
  height: 100%;
  background: #148370;
}
.data-cell:focus-visible {
  outline-offset: -2px;
}
@media (max-width: 640px) {
  .day-scroll {
    min-height: 105px;
  }
  .group-title {
    font-size: 11px;
    gap: 7px;
  }
  .data-cell {
    font-size: 12px;
  }
}
.data-cell.identity {
  line-height: 1.1;
  padding-block: 2px;
  background: #e6eeec;
}
.order-code {
  display: block;
  overflow: hidden;
  text-overflow: ellipsis;
  font: 650 13px/16px var(--station-mono);
}
.order-state {
  display: flex;
  gap: 6px;
  white-space: nowrap;
  align-items: center;
  height: 12px;
  font:
    10px/12px 'Microsoft YaHei',
    sans-serif;
  color: #52666a;
}
.order-state b {
  font-weight: 500;
}
.order-state b[data-state='running'],
.order-state [data-ready='true'] {
  color: #006751;
}
.order-state [data-ready='false'] {
  color: #805719;
}
.order-state em,
.order-state b[data-state='downtime'] {
  color: #9d332a;
  font-style: normal;
}
.last-frozen {
  box-shadow: inset -2px 0 #9db7ad;
}
.data-cell.identity.sticky-cell {
  background: #e5eeeb;
}
.virtual-row.selected .identity.sticky-cell {
  background: #c7e5d9;
}
.rank-text {
  display: inline-flex;
  align-items: center;
  gap: 3px;
}
.mobile-identity {
  display: none;
}
@media (max-width: 640px) {
  .day-scroll .row-position {
    display: flex;
    flex-direction: column;
    align-items: flex-start;
    justify-content: center;
    gap: 0;
    padding: 0 5px;
  }
  .rank-text {
    font-size: 10px;
    line-height: 12px;
  }
  .rank-text svg:last-child {
    display: none;
  }
  .mobile-identity {
    display: block;
    max-width: 100%;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    line-height: 15px;
    color: #183f36;
    font: 600 10px/14px var(--station-mono);
  }
  .day-scroll .wide-rank {
    display: none;
  }
  .day-scroll .day-head .mobile-identity {
    font-family: inherit;
    font-weight: 600;
    font-size: 10px;
    line-height: 14px;
  }
}
</style>
