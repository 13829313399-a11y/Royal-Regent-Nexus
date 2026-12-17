<script setup lang="ts">
import { computed, ref, shallowRef, watch, nextTick, onBeforeUnmount } from 'vue'
import { getCoreRowModel, getSortedRowModel, useVueTable, type ColumnDef } from '@tanstack/vue-table'
import { useVirtualizer, defaultRangeExtractor } from '@tanstack/vue-virtual'
import {
  GripVertical,
  ChevronRight,
  ChevronDown,
  ArrowUp,
  ArrowDown,
  LockKeyhole,
  Layers,
  Timer,
  CalendarRange,
  Info,
} from '@lucide/vue'
import { http } from '@/lib/http'
import {
  type Line,
  type Board,
  type Machine,
  type Entry,
  type Preferences,
  type Move,
  type Trial,
  fieldText,
  time,
  raw,
  parts,
  sum,
  format,
  pending,
} from './model'
const props = defineProps<{
  rows: Line[]
  machines: Machine[]
  board: Board
  report: boolean
  timeline: boolean
  day: string
  dayQty: Map<string, number[]>
  confirmedQty: Map<string, number[]>
  projection: Map<string, Line>
  draft: Record<string, number>
  showEmpty: boolean
  mode: string
  selected: string[]
  active: string
}>()
const emit = defineEmits<{
  select: [ids: string[]]
  details: [row: Line, tab?: string, shift?: string]
  sorted: [rows: Line[]]
  add: [values: Entry[]]
  move: [move: Move]
  error: [text: string]
}>()
const prefs = defineModel<Preferences>('prefs', { required: true })
const wrap = ref<HTMLElement>(),
  collapsed = ref(new Set<string>()),
  zoom = ref(96)
const machineMap = computed(() => new Map(props.board.machines.map((m) => [m.id, m])))
const fields = computed(() =>
  props.timeline ? ['machine', 'mold', 'name', 'left', 'axis'] : prefs.value.fields,
)
const defaultWidths: Record<string, number> = {
  machine: 84,
  mold: 148,
  name: 148,
  bill: 118,
  sku: 112,
  status: 90,
  day: 125,
  night: 125,
  material: 170,
  color: 84,
  note: 240,
  qty: 92,
  done: 92,
  left: 90,
  target: 102,
  start: 124,
  end: 124,
  stock: 124,
  due: 87,
  late: 84,
  tool: 152,
  source: 210,
}
const size = (k: string) =>
  k === 'axis' ? zoom.value * 30 : prefs.value.widths[k] || defaultWidths[k] || 105
const width = computed(() => fields.value.reduce((n, k) => n + size(k), 64))
const pinned = computed(() => {
  let x = 64
  return fields.value.map((k, i) => {
    const pin = i < Math.min(5, props.timeline ? 3 : prefs.value.freeze)
    const s = { width: size(k) + 'px', left: pin ? x + 'px' : undefined }
    x += size(k)
    return s
  })
})
const shift = (k: string) => (k === 'day' ? '白班' : '夜班')
function value(r: Line, k: string, qty = props.dayQty) {
  if (k === 'workshop') return machineMap.value.get(r.machine)?.workshop
  if (k === 'day' || k === 'night') {
    const a = qty.get(r.id + shift(k))
    return a ? sum(a) : undefined
  }
  return raw(r, k)
}
const columns = computed<ColumnDef<Line>[]>(() =>
  fields.value.map((key) => ({
    id: key,
    accessorFn: (r) => value(r, key, props.confirmedQty),
    enableSorting: true,
  })),
)
const table = useVueTable({
  get data() {
    return props.rows
  },
  get columns() {
    return columns.value
  },
  state: {
    get sorting() {
      return prefs.value.sort
    },
  },
  getRowId: (r) => r.id,
  getCoreRowModel: getCoreRowModel(),
  getSortedRowModel: getSortedRowModel(),
  onSortingChange: (u) => {
    prefs.value.sort = typeof u === 'function' ? u(prefs.value.sort) : u
  },
})
// A filtered queue must still show when the entire machine will be free.
const machineEnds = computed(() => {
  const ends = new Map<string, string>()
  for (const row of props.projection.values()) {
    const s = row.slot
    if (!row.machine || !s) continue
    const prior = ends.get(row.machine)
    if (prior === '') continue
    if (!s.end || !prior || s.end > prior) ends.set(row.machine, s.end || '')
  }
  return ends
})
const grouped = computed(() => {
  const bucket = new Map<string, Line[]>()
  for (const r of table.getRowModel().rows) {
    const a = bucket.get(r.original.machine) || []
    // Only project after filtering and sorting confirmed records.
    a.push(props.projection.get(r.original.id) ?? r.original)
    bucket.set(r.original.machine, a)
  }
  const keys = props.machines.map((m) => m.id)
  if (bucket.has('')) keys.push('')
  return keys
    .filter(
      (k) => bucket.has(k) || (props.showEmpty && (!prefs.value.machine || prefs.value.machine === k)),
    )
    .map((k) => ({ key: k, rows: bucket.get(k) || [], m: machineMap.value.get(k) }))
})
const flat = computed(() => grouped.value.flatMap((g) => g.rows))
watch(flat, (a) => emit('sorted', a), { immediate: true })
type Group = (typeof grouped.value)[number]
type Node = { g: Group; r?: Line; idx: number }
const nodes = computed(() => {
  const a: Node[] = []
  let idx = 0
  for (const g of grouped.value) {
    a.push({ g, idx: -1 })
    if (!collapsed.value.has(g.key)) for (const r of g.rows) a.push({ g, r, idx: idx++ })
  }
  return a
})
const visible = computed(() => nodes.value.flatMap((n) => (n.r ? [n.r] : [])))
const moving = shallowRef<Line>()
const virtual = useVirtualizer(
  computed(() => ({
    count: nodes.value.length,
    getScrollElement: () => wrap.value ?? null,
    estimateSize: () => 38,
    overscan: 10,
    scrollMargin: 40,
    rangeExtractor: (range: Parameters<typeof defaultRangeExtractor>[0]) => {
      const a = defaultRangeExtractor(range)
      const i = moving.value ? nodes.value.findIndex((n) => n.r === moving.value) : -1
      return i >= 0 && !a.includes(i) ? [...a, i].sort((a, b) => a - b) : a
    },
  })),
)
const rendered = computed(() =>
  virtual.value.getVirtualItems().flatMap((v) => {
    const node = nodes.value[v.index]
    return node ? [{ ...node, v }] : []
  }),
)
watch(
  () => [prefs.value.state, prefs.value.query, prefs.value.machine, prefs.value.workshop],
  () => scroll(0),
)
function scroll(y: number) {
  if (wrap.value) wrap.value.scrollTop = y
}
function locate() {
  const index = Math.floor((wrap.value?.scrollTop || 0) / 38)
  return nodes.value.slice(index).find((n) => n.r)?.r?.id
}
function restore(id: string | undefined, y: number) {
  const i = nodes.value.findIndex((n) => n.r?.id === id && id)
  scroll(i > 0 && y > 0 ? Math.max(0, i * 38 - 38) : y)
}
defineExpose({ scroll, locate, restore, top: () => wrap.value?.scrollTop || 0 })
function toggle(g: Group) {
  if (collapsed.value.has(g.key)) collapsed.value.delete(g.key)
  else collapsed.value.add(g.key)
}
function pick(r: Line) {
  emit(
    'select',
    props.selected.includes(r.id) ? props.selected.filter((x) => x !== r.id) : [...props.selected, r.id],
  )
}
let fromCol = ''
function dropCol(k: string) {
  const a = [...fields.value]
  if (!a.includes(fromCol) || props.timeline) return
  const at = a.indexOf(k)
  a.splice(a.indexOf(fromCol), 1)
  a.splice(at, 0, fromCol)
  prefs.value.fields = a
  fromCol = ''
}
function resize(e: PointerEvent, k: string) {
  const x = e.clientX,
    w = size(k)
  const handle = (ev: PointerEvent) => {
    prefs.value.widths[k] = Math.max(58, Math.min(480, w + ev.clientX - x))
  }
  window.addEventListener('pointermove', handle)
  window.addEventListener('pointerup', () => window.removeEventListener('pointermove', handle), {
    once: true,
  })
}
const input = ref<Record<string, string>>({})
function fillSelected() {
  const batch: Entry[] = []
  const value = window.prompt('在选中的白班或夜班格中，每格新增多少啤？')
  if (!value) return
  if (!/^\d+$/.test(value) || +value <= 0 || +value > 1e9) {
    emit('error', '请输入正整数')
    return
  }
  visible.value.forEach((r, i) =>
    fields.value.forEach((k, j) => {
      if (chosen(i, j) && canEdit(r) && ['day', 'night'].includes(k))
        batch.push({ id: r.id, day: props.day, shift: shift(k), qty: +value, note: '区域填写' })
    }),
  )
  if (batch.length) emit('add', batch)
  else emit('error', '请先选中可录入的白班或夜班区域')
}
function commit(r: Line, k: string) {
  const key = r.id + k,
    s = input.value[key]?.trim()
  if (!s) return true
  if (!/^\d+$/.test(s) || +s <= 0 || +s > 1e9 || !props.day) {
    emit('error', '请填写有效的生产日和正整数啤数')
    return false
  }
  emit('add', [{ id: r.id, day: props.day, shift: shift(k), qty: +s, note: '纸表登记' }])
  input.value[key] = ''
  return true
}
function canEdit(r: Line) {
  return r.machine && !['待核', '外发', '已归档', '等模'].includes(r.status)
}
const origin = ref([-1, -1]),
  cursor = ref([-1, -1]),
  dragging = ref(false)
function setRange(i: number, j: number, extend = false) {
  cursor.value = [i, j]
  if (!extend) origin.value = [i, j]
}
function start(i: number, j: number, e: PointerEvent) {
  if (e.button !== 0 || e.pointerType === 'touch') return
  setRange(i, j, e.shiftKey)
  dragging.value = true
  window.addEventListener('pointerup', () => (dragging.value = false), { once: true })
}
function chosen(i: number, j: number) {
  return (
    i >= Math.min(origin.value[0]!, cursor.value[0]!) &&
    j >= Math.min(origin.value[1]!, cursor.value[1]!) &&
    i <= Math.max(origin.value[0]!, cursor.value[0]!) &&
    j <= Math.max(origin.value[1]!, cursor.value[1]!)
  )
}
function copy(e: ClipboardEvent) {
  if (cursor.value[0]! < 0 || window.getSelection()?.toString()) return
  const lines = visible.value
    .map((r, i) =>
      fields.value
        .filter((_, j) => chosen(i, j))
        .map((k) => value(r, k) ?? '')
        .join('\t'),
    )
    .filter(Boolean)
  e.preventDefault()
  e.clipboardData?.setData('text/plain', lines.join('\n'))
}
function paste(e: ClipboardEvent, idx: number, k: string) {
  if (!props.report) return
  e.preventDefault()
  const txt = e.clipboardData?.getData('text/plain').trimEnd()
  if (!txt) return
  const batch: Entry[] = []
  const lines = txt.split(/\r?\n/)
  for (let i = 0; i < lines.length; i++) {
    const r = visible.value[idx + i],
      cols = lines[i]!.split('\t')
    if (!r || !canEdit(r) || cols.length > (k === 'day' ? 2 : 1)) {
      emit('error', '粘贴范围超出可录行或白夜班列，整批未写入')
      return
    }
    for (let j = 0; j < cols.length; j++) {
      const s = cols[j]!.trim().replaceAll(',', '')
      if (!s || s === '0') continue
      if (!/^\d+$/.test(s) || +s > 1e9) {
        emit('error', '第 ' + (i + 1) + ' 行不是有效啤数，整批未写入')
        return
      }
      batch.push({ id: r.id, day: props.day, shift: j ? '夜班' : shift(k), qty: +s, note: '批量粘贴' })
    }
  }
  emit('add', batch)
}
async function navigate(e: KeyboardEvent, r: Line, i: number, j: number, k: string) {
  if (e.isComposing) return
  const edit = e.target instanceof HTMLInputElement
  if (e.key === 'Escape' && edit) {
    input.value[r.id + k] = ''
    return
  }
  if (!['ArrowDown', 'ArrowUp', 'ArrowLeft', 'ArrowRight', 'Enter', 'Tab'].includes(e.key)) return
  if (e.key === 'Enter' && !edit) {
    emit('details', r)
    return
  }
  if (edit && !commit(r, k)) {
    e.preventDefault()
    return
  }
  let ni = i,
    nj = j
  if (e.key === 'ArrowUp') ni--
  else if (e.key === 'ArrowDown' || e.key === 'Enter') ni++
  else if (e.key === 'ArrowLeft' || (e.key === 'Tab' && e.shiftKey)) nj--
  else nj++
  if (edit && e.key === 'Tab' && !['day', 'night'].includes(fields.value[nj] || '')) {
    ni += e.shiftKey ? -1 : 1
    nj = fields.value.indexOf(e.shiftKey ? 'night' : 'day')
  }
  if (edit && ni !== i) {
    while (visible.value[ni] && !canEdit(visible.value[ni]!)) ni += ni > i ? 1 : -1
  }
  if (!visible.value[ni] || !fields.value[nj]) return
  e.preventDefault()
  setRange(ni, nj, e.shiftKey && e.key !== 'Tab')
  const id = visible.value[ni]!.id,
    index = nodes.value.findIndex((n) => n.r?.id === id)
  if (!wrap.value?.querySelector('[data-cell="' + ni + '-' + nj + '"]')) {
    virtual.value.scrollToIndex(index, { align: 'center' })
    await new Promise(requestAnimationFrame)
  }
  await nextTick()
  const resolved = visible.value.findIndex((row) => row.id === id)
  if (resolved < 0) return
  const cell = wrap.value?.querySelector<HTMLElement>('[data-cell="' + resolved + '-' + nj + '"]')
  if (cell?.closest<HTMLElement>('[data-line]')?.dataset.line === id) {
    ;(cell.querySelector('input') || cell).focus({ preventScroll: true })
    cell.scrollIntoView({ block: 'nearest', inline: 'nearest' })
  }
}
const over = ref(''),
  feedback = ref(''),
  pendingDrag = ref(false)
let wait = 0,
  dragSeq = 0,
  edge = 0,
  raf = 0
function startDrag(e: DragEvent, r: Line) {
  if (!e.dataTransfer || props.mode !== '排单') return
  e.dataTransfer.setData('text/plain', r.id)
  e.dataTransfer.effectAllowed = 'move'
  moving.value = r
  dragging.value = false
  window.addEventListener('dragend', endDrag)
  window.addEventListener('drop', endDrag)
  window.addEventListener('keydown', stopByKey)
  window.addEventListener('blur', endDrag)
  window.addEventListener('dragover', stopEdge)
  const tick = () => {
    if (!moving.value) return
    if (edge && wrap.value) wrap.value.scrollTop += edge
    raf = requestAnimationFrame(tick)
  }
  tick()
}
function stopByKey(e: KeyboardEvent) {
  if (e.key === 'Escape') endDrag()
}
function stopEdge(e: DragEvent) {
  if (!wrap.value?.contains(e.target as HTMLElement)) edge = 0
}
function endDrag() {
  window.removeEventListener('dragend', endDrag)
  window.removeEventListener('drop', endDrag)
  window.removeEventListener('keydown', stopByKey)
  window.removeEventListener('blur', endDrag)
  window.removeEventListener('dragover', stopEdge)
  moving.value = undefined
  over.value = ''
  feedback.value = ''
  clearTimeout(wait)
  cancelAnimationFrame(raf)
  edge = 0
  dragSeq++
}
onBeforeUnmount(endDrag)
function hover(e: DragEvent, g: Group, r?: Line) {
  if (!moving.value || !g.key || moving.value.id === r?.id) return
  e.preventDefault()
  const rect = wrap.value!.getBoundingClientRect()
  edge = e.clientY < rect.top + 83 ? -10 : e.clientY > rect.bottom - 75 ? 10 : 0
  const anchor = r?.id || 'g' + g.key
  if (over.value === anchor) return
  over.value = anchor
  feedback.value = g.key + (r ? ' · 插在 ' + r.bill + ' 前' : ' · 队尾')
  const seq = ++dragSeq,
    id = moving.value.id
  clearTimeout(wait)
  wait = window.setTimeout(async () => {
    try {
      const { data: t } = await http.post<Trial>(
        '/injection-center/' + props.board.factory + '/simulate',
        { version: props.board.version, ids: [id], machine: g.key, before: r?.id },
      )
      if (seq !== dragSeq) return
      const s = t.diff.find((d) => d.id === id)?.new
      feedback.value +=
        '　' +
        (s?.level || '原位') +
        ' · 影响 ' +
        t.diff.length +
        ' 单 · 迟期 ' +
        t.previous[1] +
        ' → ' +
        t.next[1] +
        ' 单'
    } catch (e) {
      if (seq === dragSeq)
        feedback.value +=
          ' · ' +
          String(
            (e as { response?: { data?: { detail?: string } } }).response?.data?.detail || '不可放置',
          )
    }
  }, 95)
}
function drop(g: Group, r?: Line) {
  if (!moving.value) return
  if (g.key && moving.value.id !== r?.id)
    emit('move', { machine: g.key, ids: [moving.value.id], before: r?.id })
  endDrag()
}
const anchor = computed(() => Date.parse(props.board.at.slice(0, 10) + 'T00:00:00Z'))
const dates = computed(() =>
  Array.from({ length: 30 }, (_, i) => new Date(anchor.value + i * 86400000).toISOString().slice(5, 10)),
)
function bar(r: Line, setup = false) {
  const x = (v?: string) => (v ? (Date.parse(v + 'Z') - anchor.value) / 86400000 : 0)
  if (setup)
    return {
      left: x(r.slot?.prepare) * zoom.value + 'px',
      width: Math.max(2, (x(r.slot?.start) - x(r.slot?.prepare)) * zoom.value) + 'px',
    }
  return {
    left: x(r.slot?.start) * zoom.value + 'px',
    width: Math.max(3, (x(r.slot?.end) - x(r.slot?.start)) * zoom.value) + 'px',
  }
}
const numeric = new Set('qty done left target kg price value weight pieces sets rank setup'.split(' '))
function title(r: Line, k: string) {
  return k === 'end' && r.slot?.blocked ? r.slot.issues.join('、') : String(value(r, k) ?? '')
}
</script>

<template>
  <div
    v-if="report && origin[0] !== -1 && (cursor[0] !== origin[0] || cursor[1] !== origin[1])"
    class="ic-selectbar"
  >
    已选择单元格区域 <button @click="fillSelected">批量填写产量</button
    ><button @click="setRange(-1, -1)">取消选区</button>
  </div>
  <div v-if="prefs.sort.length" class="ic-selectbar">
    已按列排序，机台原序未变<button @click="prefs.sort = []">恢复排机顺序</button>
  </div>
  <div v-if="timeline" class="ic-zoom">
    <CalendarRange />{{ board.at.slice(0, 10) }} 起 30 天　<i class="ic-key setup" />准备
    <i class="ic-key" />生产 <i class="ic-key late" />迟期　缩放<input
      aria-label="时间轴缩放"
      type="range"
      min="45"
      max="240"
      v-model.number="zoom"
    />
  </div>
  <div ref="wrap" class="ic-grid" role="grid" aria-label="机台排期表" @copy="copy">
    <div class="ic-table" :style="{ width: width + 'px' }">
      <div class="ic-head ic-row" role="row">
        <div class="ic-fixed ic-index">
          <input
            type="checkbox"
            aria-label="选择筛选结果"
            :checked="!!flat.length && selected.length === flat.length"
            @change="emit('select', selected.length === flat.length ? [] : flat.map((r) => r.id))"
          />
        </div>
        <div
          v-for="(k, j) in fields"
          :key="k"
          role="columnheader"
          :style="pinned[j]"
          :class="[
            'ic-cell',
            {
              pinned: pinned[j]?.left,
              number: numeric.has(k),
              inputCol: report && ['day', 'night'].includes(k),
            },
          ]"
          :draggable="!timeline"
          @dragstart="fromCol = k"
          @dragend="fromCol = ''"
          @dragover.prevent
          @drop.prevent="dropCol(k)"
        >
          <template v-if="k === 'axis'"
            ><span v-for="d in dates" :key="d" :style="{ width: zoom + 'px' }" class="ic-tick">{{
              d
            }}</span></template
          >
          <template v-else>
            <button @click="table.getColumn(k)?.toggleSorting(undefined, $event.shiftKey)">
              {{ board.labels[k]
              }}<ArrowUp v-if="table.getColumn(k)?.getIsSorted() === 'asc'" /><ArrowDown
                v-if="table.getColumn(k)?.getIsSorted() === 'desc'"
              />
            </button>
            <i
              @pointerdown.stop.prevent="resize($event, k)"
              @dragstart.prevent
              @dblclick="delete prefs.widths[k]"
            ></i
          ></template>
        </div>
      </div>
      <div :style="{ height: virtual.getTotalSize() + 'px', position: 'relative' }">
        <template v-for="{ g, r, idx, v } in rendered" :key="r?.id || 'g' + g.key">
          <div
            v-if="!r"
            class="ic-group"
            :class="{ drop: over === 'g' + g.key }"
            :style="{ top: v.start - 40 + 'px' }"
            :data-group="g.key"
            @dragover="hover($event, g)"
            @drop.prevent="drop(g)"
          >
            <button @click="toggle(g)">
              <ChevronRight v-if="collapsed.has(g.key)" /><ChevronDown v-else />
              <b>{{ g.key ? g.key + ' 机' : '待排池' }}</b
              ><span v-if="g.m"
                >{{ g.m.workshop }}　{{ g.m.spec || g.m.rating }} · {{ g.m.kind }}　{{ g.m.arm }}</span
              >
              <em>{{ g.rows.length }} 单</em>
              <span v-if="g.m?.stopped" class="risk">暂停使用</span>
              <span v-else-if="g.m?.ban || g.m?.only" class="warn">{{
                g.m.ban ? '禁用 ' + g.m.ban : '限用 ' + g.m.only
              }}</span>
              <span v-if="g.key && g.rows.length && !prefs.sort.length" class="ic-end"
                ><Timer />{{
                  machineEnds.get(g.key) ? '预计空闲 ' + time(machineEnds.get(g.key)) : '时间待核'
                }}</span
              >
            </button>
          </div>
          <div
            v-else
            class="ic-row ic-line-row"
            :data-line="r.id"
            role="row"
            :class="{
              selected: selected.includes(r.id) || active === r.id,
              drop: over === r.id,
              dragging: moving?.id === r.id,
            }"
            :style="{ top: v.start - 40 + 'px' }"
            @dragover="hover($event, g, r)"
            @drop.prevent="drop(g, r)"
            @dblclick="emit('details', r)"
          >
            <div class="ic-fixed ic-index">
              <button
                v-if="mode === '排单'"
                :draggable="!r.locked && !prefs.sort.length && r.status !== '生产中'"
                :title="prefs.sort.length ? '清除排序后再调序' : '拖动调序 · 点击选择机台'"
                @dragstart="startDrag($event, r)"
                @dragend="endDrag"
                @click="emit('details', r, '排机')"
              >
                <LockKeyhole v-if="r.locked" /><GripVertical v-else />
              </button>
              <input
                type="checkbox"
                :checked="selected.includes(r.id)"
                :aria-label="'选择 ' + r.bill + ' ' + r.mold"
                @change="pick(r)"
              />
            </div>
            <div
              v-for="(k, j) in fields"
              :key="k"
              role="gridcell"
              :tabindex="idx === 0 && j === 0 ? 0 : -1"
              :data-cell="idx + '-' + j"
              :title="title(r, k)"
              :style="pinned[j]"
              :class="[
                'ic-cell',
                {
                  pinned: pinned[j]?.left,
                  number: numeric.has(k),
                  pick: chosen(idx, j),
                  ink: k === 'left',
                  risk: ((k === 'late' || k === 'due') && r.slot?.late) || (k === 'left' && r.left < 0),
                  added:
                    draft[r.id] && ['done', 'left', 'day', 'night', 'end', 'kg', 'value'].includes(k),
                },
              ]"
              @pointerdown="start(idx, j, $event)"
              @pointerenter="dragging && !moving && setRange(idx, j, true)"
              @keydown="navigate($event, r, idx, j, k)"
              @focus.self="!dragging && setRange(idx, j)"
            >
              <template v-if="k === 'axis'"
                ><div class="ic-axis" :style="{ backgroundSize: zoom + 'px 100%' }">
                  <i
                    class="ic-setup"
                    v-if="r.slot?.start && r.slot.prepare && r.slot.setup"
                    :style="bar(r, true)"
                    :title="r.slot.change + ' ' + r.slot.setup + ' 分钟'"
                  />
                  <button
                    v-if="r.slot?.start"
                    :style="bar(r)"
                    :class="{ late: r.slot?.late }"
                    :title="r.bill + ' · ' + time(r.slot.start) + ' → ' + time(r.slot.end)"
                    @click="emit('details', r, '排机')"
                  >
                    {{ r.bill }}
                  </button>
                  <span v-else> {{ r.slot?.issues.join('、') || r.status }}</span>
                </div></template
              >
              <template v-else-if="k === 'day' || k === 'night'">
                <button
                  class="ic-total"
                  :title="parts(dayQty.get(r.id + shift(k))) || '查看流水'"
                  @click="emit('details', r, '产量', shift(k))"
                >
                  {{ format(value(r, k)) }}
                </button>
                <input
                  v-if="report && canEdit(r)"
                  class="ic-qty"
                  inputmode="numeric"
                  placeholder="+ 录入"
                  :aria-label="r.machine + ' ' + r.bill + shift(k)"
                  v-model="input[r.id + k]"
                  @blur="commit(r, k)"
                  @paste="paste($event, idx, k)"
                  @dblclick.stop
                />
              </template>
              <button
                v-else-if="k === 'mold' || k === 'bill' || k === 'done'"
                :class="['ic-link', { total: k === 'done' }]"
                @click="emit('details', r, k === 'done' ? '产量' : '详情')"
              >
                {{ format(value(r, k)) }}
              </button>
              <button v-else-if="k === 'machine'" class="ic-station" @click="emit('details', r, '排机')">
                <i :class="r.slot?.level === '不可接' ? 'no' : pending(r) ? 'check' : ''"></i
                >{{ r.machine || '待排' }}
              </button>
              <button
                v-else-if="k === 'end' && r.slot?.blocked"
                class="warn"
                @click="emit('details', r, '排机')"
              >
                时间待核
              </button>
              <template v-else-if="k === 'left'"
                ><div
                  class="ic-pct"
                  :style="{ width: Math.min(100, (r.done / r.qty) * 100) + '%' }"
                ></div>
                <b v-if="r.left === 0 && r.status !== '已归档'">待完工</b>
                <b v-else-if="r.left < 0" :title="'欠数 ' + format(r.left)"
                  >超啤 {{ format(-r.left) }}</b
                >
                <b v-else>{{ format(value(r, k)) }}</b></template
              >
              <template v-else
                ><small v-if="k === 'name' && r.urgent" class="ic-fast">急</small
                ><span :class="{ muted: !value(r, k) && value(r, k) !== 0 }">{{
                  fieldText(k, value(r, k))
                }}</span></template
              >
            </div>
          </div>
        </template>
      </div>
    </div>
    <div class="ic-empty" v-if="!nodes.length">当前范围没有订单，可切换筛选或导入下单表。</div>
  </div>
  <div v-if="moving" class="ic-drag-hint">
    {{ moving.bill }}　{{ feedback || '拖至订单前方或机台标题，松手查看影响' }}
  </div>
</template>
