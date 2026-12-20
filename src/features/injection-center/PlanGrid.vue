<script setup lang="ts">
import { computed, ref, shallowRef, watch, nextTick, onBeforeUnmount } from 'vue'
import {
  getCoreRowModel,
  getSortedRowModel,
  useVueTable,
  type ColumnDef,
} from '@tanstack/vue-table'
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
  Info,
  X,
} from '@lucide/vue'
import { http } from '@/lib/http'
import {
  type Line,
  type Board,
  type Machine,
  type Shot,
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
  lineStatus,
  pending,
  revision,
} from './model'
import { reportable as canEdit, deliveryDays, needsQueue } from './workflow'
import MachineOverview from './MachineOverview.vue'
import { planMark, planTitle, usePace } from './pace'
import PaceBar from './PaceBar.vue'
import MachineTimeline from './MachineTimeline.vue'
import type { TimelineView } from './timeline'
import {
  changeTitle,
  deliveryText,
  deliveryTitle,
  draftMarks,
  relatedRows,
  transition,
  type LinkKind,
  type Related,
} from './overview'
const pace = usePace()
const props = defineProps<{
  rows: Line[]
  machines: Machine[]
  board: Board
  report: boolean
  overview: boolean
  shiftChecks?: Map<string, NonNullable<Board['shiftChecks']>[number]>
  timeline: boolean
  day: string
  dayQty: Map<string, number[]>
  confirmedQty: Map<string, number[]>
  projection: Map<string, Line>
  identifiers: Map<string, string>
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
  delivery: [rows: Line[]]
  pace: [rows: Line[]]
  output: [row: Line]
  add: [values: Entry[]]
  move: [move: Move]
  error: [text: string]
}>()
const timeView = defineModel<TimelineView>('timeView', { required: true })
const prefs = defineModel<Preferences>('prefs', { required: true })
const expanded = defineModel<Set<string>>('expanded', { required: true })
const wrap = ref<HTMLElement>(),
  collapsed = ref(new Set<string>())
const stationView = computed(() => props.overview || props.timeline)
const machineMap = computed(() => new Map(props.board.machines.map((m) => [m.id, m])))
const planning = computed(() => props.mode === '排单')
const searchKey = computed(() => {
  const { query, filters, state } = prefs.value
  return query.trim() || filters.length || state !== '全部'
    ? JSON.stringify([query.trim(), filters, state])
    : ''
})
const marks = computed(() => draftMarks(props.board, props.identifiers))
const relation = shallowRef<Related>()
const source = computed(() => relation.value && props.projection.get(relation.value.id))
const matches = computed(() =>
  source.value && relation.value
    ? relatedRows(props.board.rows, source.value, relation.value.kind)
    : [],
)
const linked = computed(() => new Set(matches.value.map((r) => r.id)))
const toolCount = computed(() => new Set(matches.value.map((r) => r.tool).filter(Boolean)).size)
let previousFocus: HTMLElement | undefined
function clearLink() {
  relation.value = undefined
  if (previousFocus?.isConnected) previousFocus.focus({ preventScroll: true })
  previousFocus = undefined
}
function relate(r: Line, kind: LinkKind) {
  if (relation.value?.kind === kind && linked.value.has(r.id)) return clearLink()
  previousFocus = document.activeElement instanceof HTMLElement ? document.activeElement : undefined
  relation.value = { kind, id: r.id }
}
watch([() => props.mode, () => props.board.actor, () => props.timeline, () => prefs.value], () => {
  relation.value = undefined
  previousFocus = undefined
})
watch([() => props.overview, () => props.timeline], () => {
  setRange(-1, -1)
  if (wrap.value) wrap.value.scrollLeft = 0
  scroll(0)
})
const narrow = ref(false)
const phoneReport = computed(() => props.report && narrow.value)
function previousStation(row: Line) {
  const check = props.shiftChecks?.get(row.id)
  if (!check) return ''
  const past = check.machines.join('、')
  return past !== row.machine ? past : ''
}
const fields = computed(() => {
  const columns = prefs.value.fields
  if (!phoneReport.value) return columns
  // Keep the entry next to the frozen machine and mold on a phone. Do not
  // change saved column preferences, the paper template, or the row order.
  const front = ['day', 'night', 'left'].filter((c) => columns.includes(c))
  return [...front, ...columns.filter((c) => !front.includes(c))]
})
const defaultWidths: Record<string, number> = {
  machine: 84,
  mold: 190,
  name: 148,
  bill: 138,
  sku: 112,
  status: 110,
  day: 150,
  night: 150,
  material: 170,
  color: 144,
  note: 240,
  qty: 92,
  done: 145,
  left: 90,
  target: 102,
  start: 124,
  end: 124,
  stock: 124,
  due: 94,
  late: 84,
  tool: 152,
  source: 210,
}
const compact = ref(false)
watch(wrap, (element, _, cleanup) => {
  if (!element || typeof ResizeObserver === 'undefined') return
  const observer = new ResizeObserver(() => {
    compact.value = element.clientWidth < 1240
    narrow.value = element.clientWidth <= 600
  })
  observer.observe(element)
  cleanup(() => observer.disconnect())
})
const compactWidths: Record<string, number> = {
  mold: 168,
  bill: 124,
  color: 119,
  target: 85,
  day: 124,
  night: 124,
  done: 119,
  left: 80,
  end: 114,
  due: 92,
  status: 104,
}
// Keep a single editable column and the existing paste, print and tab order.
const companion = computed(() => {
  if (!props.report || phoneReport.value) return ''
  const day = fields.value.includes('day'),
    night = fields.value.includes('night')
  if (day === night) return ''
  const other = day ? '夜班' : '白班'
  return props.rows.some((r) => props.confirmedQty.has(r.id + other)) ? other : ''
})
const isPair = (k: string) => companion.value && (k === 'day' || k === 'night')
const columnWidth = (k: string) =>
  prefs.value.widths[k] || (compact.value && compactWidths[k]) || defaultWidths[k] || 105
const size = (k: string) => columnWidth(k) + (isPair(k) ? 82 : 0)
const indexWidth = computed(() => (phoneReport.value ? 150 : 64))
const width = computed(() => fields.value.reduce((n, k) => n + size(k), indexWidth.value))
const pinned = computed(() => {
  let x = indexWidth.value
  return fields.value.map((k, i) => {
    const pin = !phoneReport.value && i < Math.min(5, prefs.value.freeze)
    const s = { width: size(k) + 'px', left: pin ? x + 'px' : undefined }
    x += size(k)
    return s
  })
})
const shift = (k: string) => (k === 'day' ? '白班' : '夜班')
function value(r: Line, k: string, qty = props.dayQty) {
  if (planning.value && k === 'late') return deliveryDays(r)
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
const finishedList = computed(() => props.mode === '已完工')
const lastReported = computed(() => {
  const last = new Map<string, Shot>()
  if (finishedList.value) {
    for (const shot of props.board.shots) {
      if (shot.shift !== '期初' && (last.get(shot.line)?.stamp || '') <= shot.stamp)
        last.set(shot.line, shot)
    }
  }
  return last
})
const grouped = computed(() => {
  if (finishedList.value) {
    const rows = table.getRowModel().rows.map((r) => r.original)
    if (!prefs.value.sort.length) {
      const last = lastReported.value
      rows.sort((a, b) => (last.get(b.id)?.stamp || '').localeCompare(last.get(a.id)?.stamp || ''))
    }
    return [{ key: '', rows, m: undefined }]
  }
  const bucket = new Map<string, Line[]>()
  // Always show the physical queue in overview. A custom worksheet sort is
  // purely visual and will be restored on returning to the full table.
  const rows = stationView.value ? props.rows : table.getRowModel().rows.map((r) => r.original)
  for (const r of rows) {
    const a = bucket.get(r.machine) || []
    // Only project after filtering and sorting confirmed records.
    a.push(props.projection.get(r.id) ?? r)
    bucket.set(r.machine, a)
  }
  const keys = props.machines.map((m) => m.id)
  if (bucket.has('')) keys.push('')
  return keys
    .filter(
      (k) =>
        bucket.has(k) || (props.showEmpty && (!prefs.value.machine || prefs.value.machine === k)),
    )
    .map((k) => ({
      key: k,
      rows: bucket.get(k) || [],
      m: machineMap.value.get(k),
    }))
})
const flat = computed(() => grouped.value.flatMap((g) => g.rows))
const visibleSelection = computed(() => {
  const selected = new Set(props.selected)
  const ids = flat.value.map((r) => r.id)
  const count = ids.filter((id) => selected.has(id)).length
  return {
    ids,
    all: !!ids.length && count === ids.length,
    some: count > 0 && count < ids.length,
  }
})
function selectVisible() {
  const checked = new Set(props.selected)
  const { ids, all } = visibleSelection.value
  for (const id of ids) {
    if (all) checked.delete(id)
    else checked.add(id)
  }
  emit('select', [...checked])
}
const selectable = computed(
  () => !finishedList.value || props.rows.some((r) => r.status === '已归档'),
)
watch(flat, (a) => emit('sorted', a), { immediate: true })
type Group = (typeof grouped.value)[number]
type Node = { g: Group; r?: Line; idx: number }
const nodes = computed(() => {
  const a: Node[] = []
  let idx = 0
  for (const g of grouped.value) {
    if (!finishedList.value) a.push({ g, idx: -1 })
    if (finishedList.value || !collapsed.value.has(g.key))
      for (const r of g.rows) a.push({ g, r, idx: idx++ })
  }
  return a
})
const visible = computed(() => nodes.value.flatMap((n) => (n.r ? [n.r] : [])))
const moving = shallowRef<Line>()
const virtual = useVirtualizer(
  computed(() => ({
    count: nodes.value.length,
    getScrollElement: () => wrap.value ?? null,
    enabled: !stationView.value,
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
  if (stationView.value) return
  const index = Math.floor((wrap.value?.scrollTop || 0) / 38)
  return nodes.value.slice(index).find((n) => n.r)?.r?.id
}
function restore(id: string | undefined, y: number) {
  if (stationView.value) return scroll(y)
  const i = nodes.value.findIndex((n) => n.r?.id === id && id)
  scroll(i > 0 && y > 0 ? Math.max(0, i * 38 - 38) : y)
}

function toggle(g: Group) {
  if (collapsed.value.has(g.key)) collapsed.value.delete(g.key)
  else collapsed.value.add(g.key)
}
function pick(r: Line) {
  emit(
    'select',
    props.selected.includes(r.id)
      ? props.selected.filter((x) => x !== r.id)
      : [...props.selected, r.id],
  )
}
let fromCol = ''
function dropCol(k: string) {
  const a = [...fields.value]
  if (!a.includes(fromCol) || phoneReport.value) return
  const at = a.indexOf(k)
  a.splice(a.indexOf(fromCol), 1)
  a.splice(at, 0, fromCol)
  prefs.value.fields = a
  fromCol = ''
}
function resize(e: PointerEvent, k: string) {
  const x = e.clientX,
    w = columnWidth(k)
  const handle = (ev: PointerEvent) => {
    prefs.value.widths[k] = Math.max(58, Math.min(480, w + ev.clientX - x))
  }
  window.addEventListener('pointermove', handle)
  window.addEventListener('pointerup', () => window.removeEventListener('pointermove', handle), {
    once: true,
  })
}
const input = ref<Record<string, string>>({})
const invalid = ref<Record<string, string>>({})
const hasInput = computed(() => Object.keys(input.value).length > 0)
const hasInvalid = computed(() => Object.keys(invalid.value).length > 0)
const keyFor = (id: string, k: string) => [props.day, id, k].join('|')
function clearInput(key: string) {
  delete input.value[key]
  delete invalid.value[key]
}
function resetInvalid() {
  for (const key of Object.keys(invalid.value)) clearInput(key)
}
defineExpose({
  hasInvalid,
  hasInput,
  nextBlank,
  focusQuantity,
  scroll,
  locate,
  restore,
  top: () => wrap.value?.scrollTop || 0,
})
function actualQuantity(raw: string) {
  const value = raw.trim()
  if (!/^(?:\d+|\d{1,3}(?:,\d{3})+)$/.test(value)) return
  const qty = Number(value.replaceAll(',', ''))
  if (qty <= 1e9) return qty
}
function fillSelected() {
  const batch: Entry[] = []
  const value = window.prompt('选中单元格的实际班产是多少？填 0 表示本班没有生产。')
  if (!value) return
  const qty = actualQuantity(value)
  if (qty == null || !props.day) {
    emit('error', '请先选择生产日，并输入非负整数')
    return
  }
  visible.value.forEach((r, i) =>
    fields.value.forEach((k, j) => {
      if (chosen(i, j) && canEdit(r) && ['day', 'night'].includes(k))
        batch.push({
          id: r.id,
          day: props.day,
          shift: shift(k),
          qty,
          mode: 'total',
          note: '区域填写',
        })
    }),
  )
  if (batch.length) emit('add', batch)
  else emit('error', '请先选中可录入的白班或夜班区域')
}
function commit(r: Line, k: string) {
  const key = keyFor(r.id, k)
  const s = input.value[key]?.trim()
  if (!s) {
    clearInput(key)
    return true
  }
  const qty = actualQuantity(s)
  if (qty == null || !props.day) {
    invalid.value[key] = [props.day || '未选生产日', shift(k), r.machine, r.mold].join(' · ')
    return false
  }
  clearInput(key)
  emit('add', [
    {
      id: r.id,
      day: props.day,
      shift: shift(k),
      qty,
      mode: 'total',
      note: '纸表登记',
    },
  ])
  return true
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
  window.addEventListener('pointerup', () => (dragging.value = false), {
    once: true,
  })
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
  if (!props.day) {
    emit('error', '请先选择生产日')
    return
  }
  const batch: Entry[] = []
  const lines = txt.split(/\r?\n/)
  for (let i = 0; i < lines.length; i++) {
    const r = visible.value[idx + i],
      cols = lines[i]!.split('\t')
    if (
      !r ||
      !canEdit(r) ||
      cols.length > (k === 'day' && fields.value.includes('night') ? 2 : 1)
    ) {
      emit('error', '粘贴范围超出可录行或白夜班列，整批未写入')
      return
    }
    for (let j = 0; j < cols.length; j++) {
      const s = cols[j]!.trim()
      if (!s) continue
      const qty = actualQuantity(s)
      if (qty == null) {
        emit('error', '第 ' + (i + 1) + ' 行不是有效啤数，整批未写入')
        return
      }
      batch.push({
        id: r.id,
        day: props.day,
        shift: j ? '夜班' : shift(k),
        qty,
        mode: 'total',
        note: '批量粘贴',
      })
    }
  }
  for (const entry of batch) clearInput(keyFor(entry.id, entry.shift === '白班' ? 'day' : 'night'))
  emit('add', batch)
}
async function navigate(e: KeyboardEvent, r: Line, i: number, j: number, k: string) {
  if (e.isComposing || e.target instanceof HTMLButtonElement) return
  const edit = e.target instanceof HTMLInputElement
  if (e.key === 'Escape' && edit) {
    clearInput(keyFor(r.id, k))
    e.preventDefault()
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
    const other = fields.value.indexOf(e.shiftKey ? 'night' : 'day')
    nj = other === -1 ? j : other
  }
  if (edit && ni !== i) {
    while (visible.value[ni] && !canEdit(visible.value[ni]!)) ni += ni > i ? 1 : -1
  }
  if (!visible.value[ni] || !fields.value[nj]) return
  e.preventDefault()
  setRange(ni, nj, e.shiftKey && e.key !== 'Tab')
  await focusCell(visible.value[ni]!.id, ni, nj)
}
let lastEntry = ''
function markEntry(e: FocusEvent, id: string, column: string) {
  lastEntry = keyFor(id, column)
  ;(e.target as HTMLInputElement).select()
}
async function nextBlank(column: 'day' | 'night') {
  await nextTick()
  if (!props.report || hasInvalid.value || !props.day) return
  const rows = flat.value
  const col = fields.value.indexOf(column)
  if (col < 0) return
  const from = rows.findIndex((r) => keyFor(r.id, column) === lastEntry) + 1
  const row = [...rows.slice(from), ...rows.slice(0, from)].find(
    (r) => canEdit(r) && !props.dayQty.has(r.id + shift(column)),
  )
  if (!row) return
  await focusQuantity(row.id, column)
}
async function focusQuantity(id: string, column: 'day' | 'night') {
  const row = flat.value.find((r) => r.id === id)
  const col = fields.value.indexOf(column)
  if (!row || col < 0 || !canEdit(row)) return
  collapsed.value.delete(row.machine)
  await nextTick()
  const idx = visible.value.findIndex((r) => r.id === row.id)
  if (idx < 0) return
  setRange(idx, col)
  await focusCell(row.id, idx, col)
}
async function focusCell(id: string, ni: number, nj: number) {
  const index = nodes.value.findIndex((n) => n.r?.id === id)
  if (index < 0) return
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
  if (
    !e.dataTransfer ||
    props.mode !== '排单' ||
    (!stationView.value && prefs.value.sort.length) ||
    r.status === '生产中' ||
    r.locked ||
    r.left <= 0
  )
    return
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
  feedback.value =
    g.key +
    (r
      ? ' · 插在 ' +
        [r.mold, r.name, props.identifiers.get(r.id), r.color].filter(Boolean).join(' ') +
        ' 前'
      : ' · 队尾')
  const seq = ++dragSeq,
    id = moving.value.id
  clearTimeout(wait)
  wait = window.setTimeout(async () => {
    try {
      const { data: t } = await http.post<Trial>(
        '/injection-center/' + props.board.factory + '/simulate',
        { ...revision(props.board), ids: [id], machine: g.key, before: r?.id },
      )
      if (seq !== dragSeq) return
      const s = t.diff.find((d) => d.id === id)?.new
      feedback.value +=
        '　' +
        (s?.level || '原位') +
        ' · 影响 ' +
        t.diff.length +
        ' 条 · 迟期 ' +
        t.previous[1] +
        ' → ' +
        t.next[1] +
        ' 条'
    } catch (e) {
      if (seq === dragSeq)
        feedback.value +=
          ' · ' +
          String(
            (e as { response?: { data?: { detail?: string } } }).response?.data?.detail ||
              '不可放置',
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
const numeric = new Set(
  'qty done left target kg price value weight pieces sets rank setup'.split(' '),
)
function heading(k: string) {
  if (planning.value && k === 'end' && !fields.value.includes('stock')) return '完工 / 入库'
  if (k === 'mold' && !fields.value.includes('name')) return '工模 / 名称'
  if (k === 'done' && !fields.value.includes('qty')) return '已啤 / 需啤'
  if (k === 'color' && !fields.value.includes('material')) return '颜色 / 原料'
  if (k === 'target' && props.report) return '班产参考'
  if (props.report && ['day', 'night'].includes(k)) return shift(k) + '实际产量'
  return props.board.labels[k]
}
function title(r: Line, k: string) {
  if (planning.value && ['due', 'end', 'stock'].includes(k)) return deliveryTitle(r)
  if (planning.value && marks.value.lines.has(r.id) && ['machine', 'mold'].includes(k))
    return '未发布 · ' + marks.value.lines.get(r.id)
  if (k === 'target' && r.missingMaster) return '工模标准日产量待核'
  if (k === 'target' && props.report)
    return '标准日产量 ' + format(r.target) + ' 啤，班产参考按一半显示'
  if (k === 'color') return [r.color, r.powder, r.material].filter(Boolean).join(' · ')
  if (k === 'mold') return r.mold + ' · ' + (r.name || '')
  if (k === 'status') {
    if (r.status === '生产中' && r.left > 0) return '已确认本机产量，生产中暂不能调机'
    return r.slot?.reasons.join('、') || lineStatus(r)
  }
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
  <div v-if="report && hasInvalid" class="ic-alert danger" role="alert">
    {{ Object.values(invalid)[0] }}　{{ Object.keys(invalid).length }}
    格未录入，请核对生产日并填写非负整数。
    <button @click="resetInvalid">放弃错误输入</button>
  </div>
  <div v-if="!stationView && prefs.sort.length" class="ic-selectbar">
    {{ finishedList ? '已按列排序' : '已按列排序，机台原序未变'
    }}<button @click="prefs.sort = []">
      {{ finishedList ? '最近登记优先' : '恢复排机顺序' }}
    </button>
  </div>
  <div
    v-if="relation && source && matches.length"
    class="ic-related"
    aria-label="关联任务"
    @keydown.esc="clearLink"
  >
    <b
      >{{ relation.kind === 'mold' ? '同模' : '同单' }} {{ source[relation.kind] }} ·
      {{ matches.length }} 条</b
    >
    <span v-if="relation.kind === 'mold' && toolCount > 1">{{ toolCount }} 副实物</span>
    <div>
      <button
        v-for="r in matches"
        :key="r.id"
        :class="{
          risk: deliveryDays(r),
          'ic-linked-source': r.id === source.id,
        }"
        :title="
          [r.bill, r.sku, r.mold, r.name, '实物 ' + r.tool, r.color, r.material, deliveryTitle(r)]
            .filter(Boolean)
            .join(' · ')
        "
        @click="emit('details', r)"
      >
        {{ r.machine || lineStatus(r) }} ·
        {{ relation.kind === 'mold' ? r.bill : r.mold }}
        <b v-if="identifiers.has(r.id)">{{ identifiers.get(r.id) }}</b>
        {{ r.color }}
        {{ r.material }}
        <template v-if="relation.kind === 'mold' && toolCount > 1">
          · 实物 {{ r.tool || '待核' }}</template
        >
        <strong v-if="deliveryDays(r)">{{ deliveryText(r) }}</strong>
        <strong v-else-if="r.left <= 0 || r.status !== '已排'">{{ lineStatus(r) }}</strong>
      </button>
    </div>
    <button aria-label="取消关联高亮" @click="clearLink"><X /></button>
  </div>
  <div
    ref="wrap"
    class="ic-grid"
    :class="{
      'ic-phone-report': phoneReport,
      'ic-overview': overview,
      'ic-time-grid': timeline,
      'has-links': linked.size,
      'ic-planning': planning,
    }"
    :style="{ '--ic-index-width': indexWidth + 'px' }"
    role="grid"
    :aria-label="finishedList ? '完工记录' : timeline ? '机台排期时间轴' : '机台排期表'"
    @copy="!stationView && copy($event)"
    @keydown.esc="relation && clearLink()"
  >
    <MachineTimeline
      v-if="timeline"
      v-model="timeView"
      :board="board"
      :groups="grouped"
      :marks="marks"
      :identifiers="identifiers"
      :selected="selected"
      :moving="moving"
      :over="over"
      :search-key="searchKey"
      @details="(r, t) => emit('details', r, t)"
      @delivery="emit('delivery', $event)"
      @pick="pick"
      @start="startDrag"
      @end="endDrag"
      @hover="hover"
      @drop="drop"
    />
    <MachineOverview
      v-else-if="overview"
      v-model:expanded="expanded"
      :board="board"
      :groups="grouped"
      :marks="marks"
      :identifiers="identifiers"
      :linked="linked"
      :selected="selected"
      :moving="moving"
      :over="over"
      :search-key="searchKey"
      @details="(r, t) => emit('details', r, t)"
      @delivery="emit('delivery', $event)"
      @pace="emit('pace', $event)"
      @output="emit('output', $event)"
      @relate="relate"
      @pick="pick"
      @start="startDrag"
      @end="endDrag"
      @hover="hover"
      @drop="drop"
    />
    <div v-else class="ic-table" :style="{ width: width + 'px' }">
      <div class="ic-head ic-row" role="row">
        <div class="ic-fixed ic-index">
          <input
            v-if="selectable"
            type="checkbox"
            aria-label="选择筛选结果"
            :checked="visibleSelection.all"
            :indeterminate="visibleSelection.some"
            @change="selectVisible"
          />
          <span v-else>序号</span>
          <b v-if="phoneReport">机台 · 工模</b>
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
          :draggable="!phoneReport"
          @dragstart="fromCol = k"
          @dragend="fromCol = ''"
          @dragover.prevent
          @drop.prevent="dropCol(k)"
        >
          <span v-if="isPair(k)" class="ic-mate" :class="{ after: k === 'day' }"
            >{{ companion }}已报</span
          >
          <button @click="table.getColumn(k)?.toggleSorting(undefined, $event.shiftKey)">
            {{ heading(k) }}<ArrowUp v-if="table.getColumn(k)?.getIsSorted() === 'asc'" /><ArrowDown
              v-if="table.getColumn(k)?.getIsSorted() === 'desc'"
            />
          </button>
          <i
            @pointerdown.stop.prevent="resize($event, k)"
            @dragstart.prevent
            @dblclick="delete prefs.widths[k]"
          ></i>
        </div>
      </div>
      <div :style="{ height: virtual.getTotalSize() + 'px', position: 'relative' }">
        <template v-for="{ g, r, idx, v } in rendered" :key="r?.id || 'g' + g.key">
          <div
            v-if="!r"
            class="ic-group"
            :class="{
              drop: over === 'g' + g.key,
              'has-draft': planning && marks.machines.has(g.key),
            }"
            :style="{ top: v.start - 40 + 'px' }"
            :data-group="g.key"
            @dragover="hover($event, g)"
            @drop.prevent="drop(g)"
          >
            <button @click="toggle(g)">
              <ChevronRight v-if="collapsed.has(g.key)" /><ChevronDown v-else />
              <b>{{ g.key ? g.key + ' 机' : '待排池' }}</b
              ><span v-if="g.m">{{
                [g.m.workshop, g.m.rating, g.m.kind].filter(Boolean).join(' · ')
              }}</span>
              <em>{{ g.rows.length }} 条</em
              ><span v-if="board.mounted?.[g.key]?.tool" class="ic-good"
                >在机 {{ board.mounted[g.key]?.tool }}</span
              >
              <span v-if="g.m?.stopped" class="risk">暂停使用</span>
              <span
                v-if="planning && marks.machines.has(g.key)"
                class="ic-draft-note"
                :title="marks.machines.get(g.key)?.join('\n')"
                >未发布调整</span
              >
              <span
                v-if="planning && collapsed.has(g.key) && g.rows.some((r) => deliveryDays(r))"
                class="risk"
                >迟交 {{ g.rows.filter((r) => deliveryDays(r)).length }} 条</span
              >
              <span v-else-if="g.m?.ban || g.m?.only" class="warn">{{
                g.m.ban ? '禁用 ' + g.m.ban : '限用 ' + g.m.only
              }}</span>
              <span v-if="!report && g.key && g.rows.length && !prefs.sort.length" class="ic-end"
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
              'is-linked': linked.has(r.id),
              'has-draft': planning && marks.lines.has(r.id),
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
                :draggable="!r.locked && !prefs.sort.length && r.status !== '生产中' && r.left > 0"
                :title="
                  r.status === '生产中' || r.left <= 0
                    ? lineStatus(r) + '，点击查看订单'
                    : prefs.sort.length
                      ? '清除排序后再调序'
                      : '拖动调序 · 点击选择机台'
                "
                @dragstart="startDrag($event, r)"
                @dragend="endDrag"
                @click="emit('details', r, '排机')"
              >
                <LockKeyhole v-if="r.locked || r.status === '生产中' || r.left <= 0" /><GripVertical
                  v-else
                />
              </button>
              <input
                v-if="selectable"
                type="checkbox"
                :checked="selected.includes(r.id)"
                :aria-label="'选择 ' + r.bill + ' ' + r.mold"
                @change="pick(r)"
              />
              <span v-else class="muted">{{ idx + 1 }}</span>
              <button
                v-if="phoneReport"
                class="ic-phone-identity"
                :id="'ic-report-row-' + idx"
                :title="
                  [
                    previousStation(r) && '上一班 ' + previousStation(r),
                    r.machine,
                    r.mold,
                    r.name,
                    r.color,
                    r.bill,
                    r.sku,
                  ]
                    .filter(Boolean)
                    .join(' · ')
                "
                @click="emit('details', r, '产量')"
              >
                <b
                  ><span :class="{ warn: previousStation(r) }"
                    >{{ previousStation(r) ? '原' + previousStation(r) : r.machine }} ·
                    {{ (r.mold || '').slice(0, -4) }}</span
                  ><span>{{ (r.mold || '').slice(-4) }}</span></b
                >
                <small
                  ><span>{{ r.name }}</span
                  ><span v-if="r.color"> · {{ r.color }}</span></small
                >
              </button>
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
                  risk:
                    (k === 'late' || k === 'due') && (planning ? deliveryDays(r) : r.slot?.late),
                  added:
                    Object.hasOwn(draft, r.id) &&
                    ['done', 'left', 'day', 'night', 'end', 'kg', 'value'].includes(k),
                },
              ]"
              @pointerdown="start(idx, j, $event)"
              @pointerenter="dragging && !moving && setRange(idx, j, true)"
              @keydown="navigate($event, r, idx, j, k)"
              @focus.self="!dragging && setRange(idx, j)"
            >
              <template v-if="k === 'day' || k === 'night'">
                <span
                  v-if="isPair(k)"
                  class="ic-mate"
                  :class="{ after: k === 'day' }"
                  :title="
                    day +
                    ' ' +
                    companion +
                    ' · ' +
                    (parts(confirmedQty.get(r.id + companion)) || '无已确认记录')
                  "
                >
                  {{ format(value(r, k === 'day' ? 'night' : 'day', confirmedQty)) }}
                </span>
                <input
                  v-if="report && canEdit(r)"
                  :key="day + k"
                  class="ic-qty"
                  inputmode="numeric"
                  placeholder="未登记"
                  :aria-invalid="!!invalid[keyFor(r.id, k)]"
                  :aria-label="r.machine + ' ' + r.bill + shift(k)"
                  :aria-describedby="phoneReport ? 'ic-report-row-' + idx : undefined"
                  :value="input[keyFor(r.id, k)] ?? value(r, k) ?? ''"
                  @input="input[keyFor(r.id, k)] = ($event.target as HTMLInputElement).value"
                  @focus="markEntry($event, r.id, k)"
                  @blur="commit(r, k)"
                  @paste="paste($event, idx, k)"
                  @dblclick.stop
                />
                <button
                  class="ic-total"
                  :title="parts(dayQty.get(r.id + shift(k))) || '查看流水'"
                  :aria-label="r.bill + ' ' + shift(k) + '流水'"
                  @click="emit('details', r, '产量', shift(k))"
                >
                  <Info v-if="report && canEdit(r)" /><template v-else>{{
                    format(value(r, k))
                  }}</template>
                </button>
              </template>
              <div v-else-if="planning && (k === 'mold' || k === 'bill')" class="ic-link-row">
                <button
                  class="ic-ref"
                  :aria-label="(k === 'mold' ? '关联工模 ' : '关联单号 ') + r[k]"
                  @click="relate(r, k)"
                >
                  <i
                    v-if="k === 'mold' && marks.lines.has(r.id)"
                    class="ic-draft-dot"
                    :title="marks.lines.get(r.id)"
                    aria-label="未发布调整"
                  />
                  <small v-if="k === 'mold' && r.urgent" class="ic-fast">急</small>
                  <small v-if="k === 'mold' && r.supplementOf" class="ic-extra-tag">补啤</small>
                  {{ r[k] }}
                </button>
                <button
                  class="ic-ref-detail"
                  :aria-label="'查看 ' + r.mold + ' ' + r.name + ' 明细'"
                  v-if="k === 'mold' && !fields.includes('name')"
                  @click="emit('details', r)"
                >
                  {{ r.name || '详情' }}
                </button>
                <button
                  class="ic-ref-detail"
                  v-if="k === 'bill' && !fields.includes('sku')"
                  @click="emit('details', r)"
                >
                  {{ identifiers.get(r.id) || r.sku || '详情' }}
                </button>
              </div>
              <button
                v-else-if="k === 'mold' || k === 'bill' || k === 'done'"
                :title="k === 'done' && !report && !finishedList ? planTitle(r, pace) : undefined"
                :class="[
                  'ic-link',
                  {
                    total: k === 'done',
                    stacked:
                      (k === 'done' && finishedList) ||
                      (k === 'mold' && !fields.includes('name')) ||
                      (k === 'bill' && !fields.includes('sku')),
                  },
                ]"
                @click="emit('details', r, k === 'done' ? '产量' : '详情')"
              >
                <span
                  ><small v-if="k === 'mold' && r.urgent" class="ic-fast">急</small
                  ><small v-if="k === 'mold' && r.supplementOf" class="ic-extra-tag">补啤</small
                  >{{ format(value(r, k))
                  }}<span v-if="k === 'done' && !fields.includes('qty')" class="muted">
                    / {{ format(r.qty) }}</span
                  ></span
                >
                <small v-if="k === 'mold' && !fields.includes('name')">{{ r.name }}</small>
                <small v-if="k === 'bill' && !fields.includes('sku')">{{ r.sku }}</small>
                <PaceBar
                  v-if="k === 'done' && !finishedList && !report && planMark(r, pace) != null"
                  class="ic-grid-pace"
                  :actual="r.done"
                  :total="r.qty"
                  :plan="planMark(r, pace)"
                />
                <i
                  v-else-if="k === 'done' && !finishedList && r.done > 0"
                  class="ic-pct"
                  :style="{
                    width: Math.min(100, (r.done / r.qty) * 100) + '%',
                  }"
                />
                <small
                  v-if="k === 'done' && finishedList && lastReported.has(r.id)"
                  :title="
                    '最近登记 ' + lastReported.get(r.id)!.stamp.slice(0, 16).replace('T', ' ')
                  "
                >
                  {{ lastReported.get(r.id)!.day.slice(5) }}
                  {{ lastReported.get(r.id)!.shift }}
                </small>
              </button>
              <span class="ic-duo" v-else-if="k === 'color' && !fields.includes('material')"
                ><span>{{ [r.color, r.powder].filter(Boolean).join(' ') || '—' }}</span
                ><small>{{ r.material }}</small></span
              >
              <span v-else-if="k === 'target' && report">{{
                !r.missingMaster && r.target ? format(r.target / 2) : '—'
              }}</span>
              <span
                v-else-if="planning && k === 'end' && !r.slot?.blocked && !fields.includes('stock')"
                class="ic-duo"
              >
                {{ time(r.slot?.end)
                }}<small v-if="r.slot?.stock">入库 {{ r.slot.stock.slice(5, 10) }}</small>
              </span>
              <span v-else-if="k === 'due' && deliveryText(r)" class="ic-duo"
                >{{ time(r.due)
                }}<button
                  v-if="planning && deliveryDays(r)"
                  class="ic-late-link risk"
                  :aria-label="r.mold + ' ' + deliveryText(r) + '，查看交期'"
                  @click.stop="emit('delivery', [r])"
                >
                  {{ deliveryText(r) }}</button
                ><small v-else :class="deliveryDays(r) ? 'risk' : 'warn'">{{
                  deliveryText(r)
                }}</small></span
              >
              <span
                v-else-if="
                  planning &&
                  k === 'status' &&
                  transition(r) &&
                  r.status === '已排' &&
                  !pending(r) &&
                  !fields.includes('change')
                "
                class="ic-duo"
                :title="changeTitle(r)"
              >
                {{ lineStatus(r)
                }}<small :class="{ 'ic-good': transition(r) === '续啤' }">{{
                  transition(r)
                }}</small>
              </span>
              <span
                v-else-if="k === 'status'"
                :class="{
                  warn: pending(r),
                  'ic-good': r.status === '生产中' || r.status === '已完工',
                }"
                >{{
                  r.slot?.level === '不可接'
                    ? '机台不符'
                    : pending(r) &&
                        !r.missingMaster &&
                        !r.detached &&
                        ['已排', '待排'].includes(r.status)
                      ? '待核'
                      : value(r, k)
                }}</span
              >
              <span v-else-if="k === 'machine' && finishedList">{{ r.machine || '—' }}</span>
              <button
                v-else-if="k === 'machine'"
                class="ic-station"
                :class="{ 'ic-check-station': shiftChecks?.has(r.id) }"
                @click="emit('details', r, '排机')"
              >
                <i :class="r.slot?.level === '不可接' ? 'no' : pending(r) ? 'check' : ''"></i
                >{{ r.detached && !report && r.left > 0 ? '待重排' : r.machine || '待排' }}
                <small
                  v-if="shiftChecks?.get(r.id)"
                  :title="'上一班机台 ' + shiftChecks.get(r.id)?.machines.join('、')"
                  :class="{ warn: previousStation(r) }"
                  >{{
                    previousStation(r)
                      ? '原' + previousStation(r)
                      : '有' + shiftChecks.get(r.id)?.source
                  }}</small
                >
              </button>
              <button
                v-else-if="k === 'end' && r.slot?.blocked"
                class="warn"
                @click="emit('details', r, '排机')"
              >
                时间待核
              </button>
              <template v-else-if="k === 'left'">
                <b v-if="r.left <= 0 && r.status !== '已归档'">{{
                  report && Object.hasOwn(draft, r.id) ? '确认后完工' : '已完工'
                }}</b>
                <b v-else-if="r.left <= 0">0</b>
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
    <div class="ic-empty" v-if="!nodes.length">
      {{
        finishedList
          ? '当前范围没有完工记录。'
          : planning && prefs.state === '待排' && !prefs.query && !board.rows.some(needsQueue)
            ? '待排池已清空。'
            : '当前范围没有订单，可切换筛选或导入下单表。'
      }}
    </div>
  </div>
  <div v-if="moving" class="ic-drag-hint">
    {{ moving.bill }} · {{ moving.mold }} {{ moving.name }} {{ identifiers.get(moving.id) }}　{{
      feedback || '拖至明细前插单，拖到机台名称排队尾'
    }}
  </div>
</template>
