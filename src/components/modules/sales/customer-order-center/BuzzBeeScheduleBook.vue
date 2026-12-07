<script lang="ts">
import { getAuthenticationGeneration } from '@/lib/authenticationGeneration'

type RememberedEdit = {
  generation: number
  sheet: BuzzBeeSheet
  scope: string
  q: string
  edits: WorkbookChange[]
  draft: string
}
// The SPA can switch factories or modules without a full navigation. Keep the
// unfinished cell in this session only; another login must never inherit it.
const draftsByBook = new Map<string, RememberedEdit>()
</script>
<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef } from 'vue'
import { isAxiosError } from 'axios'
import { Maximize2, Minimize2, Download, FileSpreadsheet, Search, Upload } from '@lucide/vue'
import { buzzbeeSchedule, customerWorkbook, importSummary, type BuzzBeeSheet, type ImportReport, type WorkbookChange, type WorkbookColumn, type WorkbookPage, type WorkbookRow } from '@/api/buzzbeeSchedule'
import { getApiErrorMessage, getApiErrorMessageAsync } from '@/lib/http'

const props = withDefaults(defineProps<{ factoryId?: string; customerCode?: string; customerName?: string }>(), {
  factoryId: 'huaxing', customerCode: 'buzzbee', customerName: 'BuzzBee',
})
const emit = defineEmits<{ ready: [initialized: boolean] }>()
const scope = props.factoryId + '/' + props.customerCode
const api = scope === 'huaxing/buzzbee' ? buzzbeeSchedule : customerWorkbook(props.factoryId, props.customerCode)
const sheet = ref<BuzzBeeSheet>('order')
const search = ref('')
const applied = ref('')
const result = shallowRef<WorkbookPage | null>(null)
const busy = ref(false)
const loading = ref(false)
const notice = ref('')
const error = ref('')
const generation = getAuthenticationGeneration()
const report = ref<ImportReport | null>(null)
const file = ref<HTMLInputElement>()
const grid = ref<HTMLDivElement>()
const input = ref<HTMLInputElement>()
const edits = ref<WorkbookChange[]>([])
const draft = ref('')
const conflict = ref<{ row_id: string; field: string; current: string; version: number } | null>(null)
const columns = computed(() => result.value?.sheets.find(s => s.key === sheet.value)?.columns ?? [])
const conflictAddress = computed(() => {
  const problem = conflict.value
  if (!problem) return ''
  const spec = result.value?.sheets.find(s => s.key === sheet.value)
  const row = result.value?.rows.find(r => r.id === problem.row_id)
  const col = spec?.columns.find(c => c.key === problem.field)
  return [spec?.label, col && row ? col.letter + row.position : '', col?.label].filter(Boolean).join(' · ')
})
const lastReport = computed(() => report.value ?? result.value?.last_import)
const active = computed(() => edits.value[0])
const pending = computed(() => new Map(edits.value.map(e => [e.row_id + '/' + e.field, e.value])))
const locked = computed(() => busy.value || edits.value.length > 0)
const rowHeight = 31
const scrollTop = ref(0)
const viewHeight = ref(720)
const expanded = ref(false)
const address = ref('')
const selected = ref({ y: 0, x: 0 })
const anchor = ref({ y: 0, x: 0 })
const rows = computed(() => result.value?.rows ?? [])
const startIndex = computed(() => Math.min(Math.max(0, rows.value.length - 1), Math.max(0, Math.floor((scrollTop.value - 40) / rowHeight) - 6)))
const stopIndex = computed(() => Math.min(rows.value.length, startIndex.value + Math.ceil(viewHeight.value / rowHeight) + 14))
const visibleRows = computed(() => rows.value.slice(startIndex.value, stopIndex.value))
const formulaValue = computed(() => {
  const row = rows.value[selected.value.y], col = columns.value[selected.value.x]
  return active.value && edits.value.length === 1 ? draft.value : (row && col ? row.values[col.key] ?? '' : '')
})
function editSelected() {
  const row = rows.value[selected.value.y], col = columns.value[selected.value.x]
  if (row && col && !locked.value) void start(row,col)
}
const rectangle = computed(() => ({
  top: Math.min(anchor.value.y,selected.value.y), bottom: Math.max(anchor.value.y,selected.value.y),
  left: Math.min(anchor.value.x,selected.value.x), right: Math.max(anchor.value.x,selected.value.x),
}))
const rangeSize = computed(() => (rectangle.value.bottom-rectangle.value.top+1)*(rectangle.value.right-rectangle.value.left+1))
let observer: ResizeObserver | undefined
function revealTab() {
  const currentTab = panel.value?.querySelector<HTMLElement>('.bb-sheets [aria-pressed="true"]')
  const rail = currentTab?.parentElement
  if (currentTab && rail) {
    const frame = rail.getBoundingClientRect(), box = currentTab.getBoundingClientRect()
    if (box.left < frame.left) rail.scrollLeft -= frame.left-box.left
    else if (box.right > frame.right) rail.scrollLeft += box.right-frame.right
  }
}
function measure() {
  if (grid.value) { scrollTop.value = grid.value.scrollTop; viewHeight.value = grid.value.clientHeight || 720 }
}
function place(y: number, x: number, extend = false) {
  const row = rows.value[y], col = columns.value[x]
  if (!row || !col) return
  selected.value = {y,x}
  if (!extend) anchor.value = {y,x}
  address.value = col.letter + row.position
}
async function reveal(y: number, x: number, extend = false) {
  const scroller = grid.value
  if (!scroller || !rows.value[y] || !columns.value[x]) return
  place(y,x,extend)
  const top = y * rowHeight
  if (top < scroller.scrollTop) scroller.scrollTop = top
  else if (top + rowHeight + 42 > scroller.scrollTop + viewHeight.value)
    scroller.scrollTop = top + rowHeight + 42 - viewHeight.value
  measure()
  await nextTick()
  const cell = scroller.querySelector<HTMLButtonElement>(`button[data-index="${y}"][data-col="${x}"]`)
  cell?.focus({preventScroll:true})
  if (cell) {
    const box = cell.getBoundingClientRect(), frame = scroller.getBoundingClientRect()
    if (box.left < frame.left + 44) scroller.scrollLeft -= frame.left + 44 - box.left
    else if (box.right > frame.right) scroller.scrollLeft += box.right - frame.right
  }
}
function jump() {
  const match = /^([a-z]+)([1-9]\d*)$/i.exec(address.value.trim())
  const y = match ? rows.value.findIndex(row => row.position === Number(match[2])) : -1
  const x = match ? columns.value.findIndex(col => col.letter === match[1]!.toUpperCase()) : -1
  if (y < 0 || x < 0) { error.value = '当前位置没有这个单元格，请检查地址或清除查找条件。'; return }
  error.value = ''; void reveal(y,x)
}
function copyRange(e: ClipboardEvent) {
  if (!e.clipboardData || (e.target instanceof HTMLInputElement) || !rows.value.length) return
  const {top,bottom,left,right} = rectangle.value
  const text = rows.value.slice(top,bottom+1).map(row => columns.value.slice(left,right+1)
    .map(col => row.values[col.key] ?? '').join('\t')).join('\n')
  e.clipboardData.setData('text/plain',text); e.preventDefault()
}
const expandButton = ref<HTMLButtonElement>()
const panel = ref<HTMLElement>()
let restorePage: (() => void) | undefined
function isolatePage() {
  const app = document.getElementById('app')
  const overflow = document.body.style.overflow, inert = app?.inert ?? false
  document.body.style.overflow = 'hidden'
  if (app && !app.contains(panel.value!)) app.inert = true
  restorePage = () => { if (app) app.inert = inert; document.body.style.overflow = overflow; restorePage = undefined }
}
function containFocus(event: KeyboardEvent) {
  if (!expanded.value || event.key !== 'Tab' || event.defaultPrevented || !panel.value) return
  const controls = Array.from(panel.value.querySelectorAll<HTMLElement>('button:not(:disabled),input:not(:disabled),summary,[tabindex="0"]'))
    .filter(el => el.tabIndex >= 0 && el.getClientRects().length > 0)
  const end = event.shiftKey ? controls[0] : controls.at(-1)
  if (document.activeElement === end) {
    event.preventDefault(); (event.shiftKey ? controls.at(-1) : controls[0])?.focus()
  }
}
async function toggleExpanded() {
  const top = grid.value?.scrollTop ?? 0, left = grid.value?.scrollLeft ?? 0
  if (expanded.value) restorePage?.()
  expanded.value = !expanded.value
  await nextTick()
  if (expanded.value && live) isolatePage()
  if (grid.value) { grid.value.scrollTop = top; grid.value.scrollLeft = left; measure() }
  expandButton.value?.focus({preventScroll:true})
}
function exitExpanded(event: KeyboardEvent) {
  if (event.key === 'Escape' && expanded.value && !event.defaultPrevented) { event.preventDefault(); void toggleExpanded() }
}
let sequence = 0
let live = true
let timer: ReturnType<typeof setInterval>
let polling = false

async function read(background = false) {
  const token = ++sequence
  if (!background) { loading.value = true; error.value = '' }
  try {
    const next = await api.read(sheet.value, 1, applied.value)
    if (live && token === sequence) {
      const previousRows = rows.value
      const oldY = selected.value.y
      const oldSelection = previousRows[oldY]?.id
      const oldAnchor = previousRows[anchor.value.y]?.id
      result.value = next
      emit('ready',next.initialized)
      if (!background) void nextTick(revealTab)
      if (background && oldSelection) {
        const y = next.rows.findIndex(row => row.id === oldSelection)
        const a = next.rows.findIndex(row => row.id === oldAnchor)
        if (y >= 0) {
          place(y, Math.min(selected.value.x, columns.value.length-1), true)
          if (a >= 0 && y-oldY === a-anchor.value.y) anchor.value = {...anchor.value,y:a}
          else anchor.value = {...selected.value}
        } else {
          address.value = ''; place(0,0)
        }
      }
      if (next.initialized && next.sheets.length && !next.sheets.some(s => s.key === sheet.value)) {
        sheet.value = next.sheets[0]!.key
        await read(background)
      } else if (active.value && !background) {
        const y = rows.value.findIndex(r => r.id === active.value?.row_id)
        const x = columns.value.findIndex(c => c.key === active.value?.field)
        if (y >= 0 && x >= 0) { await reveal(y,x); input.value?.focus({preventScroll:true}) }
      } else if (!background && rows.value.length && !active.value) place(0, 0)
    }
  } catch (e) {
    if (live && token === sequence) error.value = getApiErrorMessage(e)
  } finally { if (token === sequence) loading.value = false }
}
async function poll() {
  if (polling || locked.value || loading.value || document.hidden) return
  polling = true
  try {
    const rev = await api.revision()
    if (live && !locked.value && !loading.value && (rev !== result.value?.revision || error.value)) await read(true)
  } catch (e) { if (live && !locked.value) error.value = getApiErrorMessage(e) }
  finally { polling = false }
}
function navigate(key: BuzzBeeSheet, query = applied.value) {
  if (locked.value) return
  sheet.value = key; applied.value = query; scrollTop.value = 0; address.value = ''
  result.value = result.value ? {...result.value, rows: []} : null
  if (grid.value) { grid.value.scrollLeft = 0; grid.value.scrollTop = 0 }
  notice.value = ''
  void read()
}
function changeFor(row: WorkbookRow, col: WorkbookColumn, value: string): WorkbookChange {
  return {row_id:row.id, sheet:sheet.value, field:col.key, base_version:row.versions[col.key] ?? 0,
    base_value:row.values[col.key] ?? '', value}
}
function focusCell(id: string, field: string) {
  const y = rows.value.findIndex(r => r.id === id), x = columns.value.findIndex(c => c.key === field)
  if (y >= 0 && x >= 0) void reveal(y,x)
}
function cancel() {
  const old = active.value
  edits.value = []; conflict.value = null; error.value = ''
  if (old) focusCell(old.row_id, old.field)
}
async function clickCell(e: MouseEvent,row: WorkbookRow,col: WorkbookColumn,y: number,x: number) {
  if (busy.value || conflict.value || edits.value.length > 1) return
  if (e.shiftKey) {
    if (active.value && draft.value !== active.value.base_value) { notice.value = '请先保存当前编辑再扩选。'; return }
    if (active.value) { edits.value = []; conflict.value = null }
    void reveal(y,x,true); return
  }
  if (!result.value?.can_write) { place(y,x); return }
  await start(row,col)
}
async function start(row: WorkbookRow, col: WorkbookColumn) {
  if (busy.value || conflict.value || edits.value.length > 1 || loading.value || !result.value?.can_write) return
  if (active.value) {
    await save()
    if (active.value) return
    row = result.value?.rows.find(r => r.id === row.id) ?? row
  }
  place(rows.value.findIndex(r => r.id === row.id), columns.value.findIndex(c => c.key === col.key))
  draft.value = row.values[col.key] ?? ''
  edits.value = [changeFor(row, col, draft.value)]
  error.value = ''; notice.value = ''
  await nextTick(); input.value?.focus(); input.value?.select()
}
function setInput(el: unknown) { input.value = el instanceof HTMLInputElement ? el : undefined }
async function save(move = 0, down = 0) {
  if (!active.value || busy.value || conflict.value) return
  const original = {...active.value}
  if (edits.value.length === 1) edits.value[0]!.value = draft.value
  const changes = edits.value.filter(e => e.value !== e.base_value)
  if (!changes.length) {
    cancel()
    const at = columns.value.findIndex(c => c.key === original.field)
    moveAfterSave(original, at, move, down)
    return
  }
  busy.value = true; error.value = ''
  try {
    const saved = await api.save(changes)
    edits.value = []; conflict.value = null
    notice.value = `已保存 ${saved.updated} 格（含关联表）` + (saved.preserved ? `；${saved.preserved} 格原有差异已保留` : '')
    const remembered = draftsByBook.get(scope)
    if (!live && remembered?.generation === generation &&
        remembered.edits[0]?.row_id === original.row_id && remembered.edits[0]?.field === original.field &&
        remembered.draft === draft.value) draftsByBook.delete(scope)
    if (!live) return
    await read(true)
    const i = columns.value.findIndex(c => c.key === original.field)
    moveAfterSave(original, i, move, down)
  } catch (e) {
    const detail = isAxiosError(e) ? e.response?.data?.detail : null
    if (detail?.code === 'cell_conflict') conflict.value = detail
    error.value = detail?.message ?? getApiErrorMessage(e)
  } finally { busy.value = false }
}
function moveAfterSave(original: WorkbookChange, column: number, across: number, down: number) {
  const y = rows.value.findIndex(r => r.id === original.row_id)
  if (y < 0) return
  void reveal(Math.max(0, Math.min(rows.value.length-1,y+down)), Math.max(0,Math.min(columns.value.length-1,column+across)))
}
async function resolveConflict(useMine: boolean) {
  const c = conflict.value
  if (!c) return
  const target = edits.value.find(e => e.row_id === c.row_id && e.field === c.field)
  if (!target) return
  target.base_value = c.current; target.base_version = c.version
  if (!useMine) target.value = c.current
  if (edits.value.length === 1) draft.value = target.value
  conflict.value = null
  if (edits.value.every(e => e.base_value === e.value)) { cancel(); await read(true); return }
  await save()
}
function paste(event: ClipboardEvent, row: WorkbookRow, col: WorkbookColumn) {
  if (busy.value || !result.value?.can_write) return
  const text = event.clipboardData?.getData('text/plain')
  if (!text || conflict.value || (event.target instanceof HTMLInputElement && !/[\t\n]/.test(text))) return
  event.preventDefault()
  const rows = result.value.rows
  const startRow = rows.findIndex(r => r.id === row.id), startCol = columns.value.indexOf(col)
  const matrix = text.replace(/\r\n?/g, '\n').replace(/\n$/, '').split('\n').map(line => line.split('\t'))
  if (matrix.reduce((n,r) => n+r.length,0) > 500 || matrix.length + startRow > rows.length ||
      matrix.some(r => r.length + startCol > columns.value.length)) {
    error.value = '请在当前工作表的有效单元格内粘贴，每次最多 500 格。'; return
  }
  if (matrix.some((_, offset) => rows[startRow + offset]!.position !== row.position + offset)) {
    error.value = '粘贴范围跨过了隐藏或空白行。请清除查找条件，或分段粘贴到连续行。'; return
  }
  edits.value = matrix.flatMap((line, y) => line.map((v, x) => changeFor(rows[startRow+y]!, columns.value[startCol+x]!, v)))
  draft.value = edits.value[0]!.value; conflict.value = null; error.value = ''
  notice.value = `待保存 ${edits.value.length} 个单元格`
}
function arrow(event: KeyboardEvent, rowIndex: number, columnIndex: number) {
  const delta: Record<string, [number,number]> = {ArrowLeft:[0,-1], ArrowRight:[0,1], ArrowUp:[-1,0], ArrowDown:[1,0]}
  if (locked.value || event.isComposing) return
  if (event.key === 'F2') { event.preventDefault(); editSelected(); return }
  const edge = event.ctrlKey || event.metaKey
  let y = rowIndex, x = columnIndex
  if (event.key === 'Home' || event.key === 'End') {
    x = event.key === 'Home' ? 0 : columns.value.length-1
    if (edge) y = event.key === 'Home' ? 0 : rows.value.length-1
  } else if (event.key === 'PageUp' || event.key === 'PageDown') {
    y += (event.key === 'PageUp' ? -1 : 1)*Math.max(1,Math.floor((viewHeight.value-42)/rowHeight))
  } else if (delta[event.key]) {
    const [dy,dx] = delta[event.key]!
    y += dy; x += dx
  } else if (event.key === 'Tab' && (event.shiftKey ? x > 0 : x < columns.value.length-1)) {
    x += event.shiftKey ? -1 : 1
  } else return
  event.preventDefault()
  void reveal(Math.max(0,Math.min(rows.value.length-1,y)), Math.max(0,Math.min(columns.value.length-1,x)), event.shiftKey && event.key !== 'Tab')
}
function extendFromEditor(event: KeyboardEvent, y: number, x: number) {
  if (event.shiftKey && event.key.startsWith('Arrow') && !event.isComposing && !busy.value && !conflict.value &&
      active.value && draft.value === active.value.base_value) {
    edits.value = []; arrow(event,y,x)
  }
}
async function importFile(e: Event) {
  const element = e.target as HTMLInputElement
  const selected = element.files?.[0]; element.value = ''
  if (!selected || locked.value) return
  busy.value = true; error.value = ''; notice.value = '正在核对 Excel 与线上排期…'; report.value = null
  try {
    const next = await api.importFile(selected, result.value?.import_token, result.value?.revision)
    report.value = next; notice.value = importSummary(next)
    await read(true)
  } catch (err) { notice.value = ''; error.value = getApiErrorMessage(err) }
  finally { busy.value = false }
}
async function download() {
  if (!result.value || locked.value) return
  busy.value = true; error.value = ''
  try { await api.download(result.value.filename); notice.value = '已输出完整 Excel 工作簿' }
  catch (e) { error.value = await getApiErrorMessageAsync(e) }
  finally { busy.value = false }
}
function guard(e: BeforeUnloadEvent) {
  if (locked.value) { e.preventDefault(); e.returnValue = '' }
}
defineExpose({ hasPending: () => locked.value })
onMounted(() => {
  const remembered = draftsByBook.get(scope)
  if (grid.value && typeof ResizeObserver !== 'undefined') {
    observer = new ResizeObserver(() => { measure(); revealTab() }); observer.observe(grid.value)
  }
  if (remembered?.generation === generation) {
    sheet.value = remembered.sheet; applied.value = search.value = remembered.q
    edits.value = remembered.edits; draft.value = remembered.draft; notice.value = '已恢复本次登录未保存的编辑'
  }
  draftsByBook.delete(scope)
  window.addEventListener('keydown',exitExpanded)
  void read(); timer = setInterval(poll, 8000); window.addEventListener('focus', poll); window.addEventListener('beforeunload', guard) })
onBeforeUnmount(() => {
  if (active.value && generation === getAuthenticationGeneration()) {
    draftsByBook.set(scope, {generation, scope, sheet:sheet.value, q:applied.value, edits:edits.value.map(e => ({...e})), draft:draft.value})
  }
  restorePage?.(); observer?.disconnect(); window.removeEventListener('keydown',exitExpanded)
  live = false; sequence++; clearInterval(timer); window.removeEventListener('focus',poll); window.removeEventListener('beforeunload',guard) })
</script>

<template>
  <Teleport to="body" :disabled="!expanded"><section ref="panel" class="bb-book" :role="expanded ? 'dialog' : undefined" :aria-modal="expanded || undefined" @keydown="containFocus" :class="{expanded}" :aria-label="customerName + ' 在线排期'">
    <header class="bb-head"><div class="bb-title"><FileSpreadsheet :size="23" /><h3>{{ customerName }} 在线排期</h3></div>
      <div class="bb-tools">
        <button ref="expandButton" :aria-pressed="expanded" @click="toggleExpanded"><component :is="expanded ? Minimize2 : Maximize2" :size="15"/>{{ expanded ? '收起工作区' : '展开工作区' }}</button>
        <button v-if="result?.can_write && result.import_enabled" :disabled="locked" title="按上传文件更新可匹配的排期数据" @click="file?.click()"><Upload :size="15"/>导入排期</button>
        <input v-if="result?.can_write && result.import_enabled" ref="file" hidden type="file" accept=".xlsx" @change="importFile">
        <button v-if="result?.can_export" class="bb-primary" :disabled="locked || !result.initialized" @click="download"><Download :size="15"/>输出排期</button>
      </div>
    </header>
    <div v-if="result" class="bb-sheets" aria-label="排期工作表">
      <button v-for="s in result.sheets" :key="s.key" :aria-pressed="sheet===s.key" :disabled="locked" @click="navigate(s.key)">{{ s.label }}</button>
    </div>
    <div v-if="result?.initialized" class="bb-bar">
      <label class="bb-address" title="定位到单元格"><input v-model="address" aria-label="单元格地址" title="输入地址后按 Enter，例如 G120" placeholder="A1" :disabled="locked" @focus="($event.target as HTMLInputElement).select()" @keydown.enter.prevent="jump"></label>
      <button class="bb-formula" :title="formulaValue || '单元格内容'" aria-label="编辑所选单元格内容" :disabled="locked || !result.can_write" @click="editSelected"><b>ƒx</b><span>{{ formulaValue || '单元格内容' }}</span></button>
      <label><Search :size="15"/><input v-model="search" aria-label="搜索当前工作表" placeholder="合同、PO、货号或品名" type="search" :disabled="locked" @keydown.enter.prevent="navigate(sheet,search.trim())"></label>
      <button :disabled="locked" @click="navigate(sheet,search.trim())">查找</button>
      <span>{{ result.can_write ? 'Shift 扩选 · Ctrl+C 复制 · Enter 保存' : '只读' }}</span>
    </div>
    <div v-if="active" class="bb-actions">
      <span>{{ edits.length > 1 ? `已选 ${edits.length} 格` : '正在编辑' }}</span>
      <button class="bb-primary" :disabled="busy || !!conflict" @click="save()">保存</button>
      <button :disabled="busy" @click="cancel">放弃本次编辑</button>
    </div>
    <p v-if="error" role="alert" class="bb-error">{{ error }} <button v-if="!active" @click="read()">重新读取</button></p>
    <div v-if="conflict" class="bb-conflict" role="alert">
      <strong>同事已更新 {{ conflictAddress }}</strong>
      <div>线上值：{{ conflict.current || '（空）' }}</div>
      <div>我的输入：{{ edits.find(e=>e.row_id===conflict?.row_id && e.field===conflict?.field)?.value || '（空）' }}</div>
      <button :disabled="busy" @click="resolveConflict(false)">采用线上值</button><button :disabled="busy" @click="resolveConflict(true)">保留我的输入</button>
    </div>
    <p v-if="notice" role="status" class="bb-status">{{ notice }}</p>
    <details v-if="lastReport?.issues.length" class="bb-report"><summary>查看导入差异（最多列出 100 项）</summary><ul><li v-for="(i,n) in lastReport.issues" :key="n">{{ i.sheet }} · 第 {{ i.row }} 行 {{ i.column ?? i.field }} · {{ ({ambiguous:'身份重复',unmatched:'未匹配',conflicts:'需要核对'} as Record<string,string>)[i.kind] }}</li></ul></details>
    <div ref="grid" class="bb-scroll" :aria-busy="loading" @scroll.passive="measure" @copy="copyRange">
      <table v-if="result?.initialized && columns.length" aria-label="在线排期单元格"><colgroup><col style="width:44px"><col v-for="c in columns" :key="c.key" :style="{width: /name|note|packaging/.test(c.key) ? '185px' : '108px'}"></colgroup><thead><tr><th scope="col">行</th><th v-for="c in columns" :key="c.key" scope="col"><small>{{ c.letter }}</small>{{ c.label }}</th></tr></thead>
        <tbody><tr v-if="startIndex" aria-hidden="true" class="bb-spacer"><td :colspan="columns.length+1" :style="{height:startIndex*rowHeight+'px'}"></td></tr><tr v-for="(r,y) in visibleRows" :key="r.id"><th scope="row" :title="r.linked ? '已关联其他工作表' : '本表独立行'">{{ r.position }}</th>
          <td v-for="(c,x) in columns" :key="c.key" :class="{selected: y+startIndex >= rectangle.top && y+startIndex <= rectangle.bottom && x >= rectangle.left && x <= rectangle.right, editing:pending.has(r.id + '/' + c.key), 'bb-conflicted':conflict?.row_id===r.id && conflict?.field===c.key}">
            <input v-if="edits.length===1 && active?.row_id===r.id && active?.field===c.key" :ref="setInput" v-model="draft" @keydown="extendFromEditor($event,y+startIndex,x)" :aria-label="`${c.label} 第${r.position}行`" :disabled="busy || !!conflict" @paste="paste($event,r,c)" @keydown.enter.prevent="!$event.isComposing && save(0,$event.shiftKey ? -1 : 1)" @keydown.esc.prevent="cancel" @keydown.tab.prevent="save($event.shiftKey ? -1 : 1)">
            <button v-else  :data-row="r.id" :data-key="c.key" :data-index="y+startIndex" :data-col="x" :tabindex="selected.y===y+startIndex && selected.x===x ? 0 : -1" :title="r.values[c.key]?.startsWith('=') && r.display[c.key] === undefined ? '在 Excel 中重算：' + r.values[c.key] : r.values[c.key]" :aria-label="`${c.label} 第${r.position}行 ${r.values[c.key] || '空白'}`" :aria-readonly="!result.can_write" @click="clickCell($event,r,c,y+startIndex,x)" @keydown="arrow($event,y+startIndex,x)" @paste="!locked && paste($event,r,c)">{{ pending.get(r.id + '/' + c.key) ?? r.display[c.key] ?? r.values[c.key] ?? '' }}</button>
          </td></tr><tr v-if="stopIndex < rows.length" aria-hidden="true" class="bb-spacer"><td :colspan="columns.length+1" :style="{height:(rows.length-stopIndex)*rowHeight+'px'}"></td></tr></tbody>
      </table>
    </div>
    <p v-if="loading && !result?.rows.length" class="bb-empty">正在读取工作表…</p>
    <p v-else-if="result && !result.initialized" class="bb-empty">{{ customerName }} 尚未上传在线排期。请导入含接单表、正单评审表或 ITEM 表的 XLSX。</p>
    <p v-else-if="result && !result.rows.length" class="bb-empty">当前工作表没有符合条件的行。</p>
    <footer v-if="result?.initialized"><span><strong>{{ result.sheets.find(s => s.key === sheet)?.label }}</strong> · {{ result.filename }}</span><span>{{ rangeSize > 1 ? '已选 ' + rangeSize + ' 格 · ' : '' }}{{ result.total }} 行 · {{ columns.length }} 列</span></footer>
  </section></Teleport>
</template>

<style scoped>
.bb-book{--line:#cfddda;--green:#086759;min-width:0;background:#fff;border:1px solid var(--line);border-radius:12px;overflow:hidden;color:#172e2d;margin:12px 0 24px}.bb-head,.bb-title,.bb-tools,.bb-bar,.bb-actions,.bb-book footer{display:flex;align-items:center;gap:8px}.bb-head{justify-content:space-between;padding:16px 18px;flex-wrap:wrap}.bb-title{color:var(--green)}.bb-title h3{margin:0;color:#122c29;font-size:20px}.bb-book button{cursor:pointer;font:inherit}.bb-tools button,.bb-actions button,.bb-bar button,.bb-conflict button,.bb-book footer button,.bb-error button{display:inline-flex;align-items:center;gap:6px;border:1px solid var(--line);background:white;color:var(--green);padding:6px 11px;border-radius:6px;font-size:13px;font-weight:600}.bb-book button.bb-primary{background:var(--green);border-color:var(--green);color:white}.bb-book button:disabled{opacity:.5;cursor:default}.bb-book :focus-visible{outline:2px solid #168371;outline-offset:-2px}.bb-sheets{display:flex;overflow-x:auto;border-block:1px solid var(--line);background:#f3f8f6}.bb-sheets button{flex:none;padding:10px 14px;border:0;border-bottom:3px solid transparent;color:#49615b;background:none;font-size:14px}.bb-sheets button[aria-pressed=true]{background:#fff;border-bottom-color:var(--green);color:var(--green);font-weight:700}.bb-bar,.bb-actions{padding:9px 14px;flex-wrap:wrap}.bb-bar label{display:flex;align-items:center;gap:7px;border:1px solid var(--line);border-radius:6px;padding:5px 8px;color:#447368}.bb-bar input{border:0;min-width:0;font:inherit;font-size:13px}.bb-bar span,.bb-actions span,.bb-book footer{font-size:12px;color:#4a635d}.bb-bar span{margin-left:auto}.bb-actions,.bb-status{background:#edf7f3}.bb-status,.bb-error,.bb-conflict,.bb-report,.bb-empty{padding:10px 14px;margin:0;font-size:13px;overflow-wrap:anywhere}.bb-error,.bb-conflict{background:#fff3e5;color:#793c0b}.bb-conflict button{margin:6px 6px 0 0}.bb-scroll{max-height:60vh;overflow:auto}.bb-scroll table{border-spacing:0;border-collapse:separate;width:max-content;font-size:13px;line-height:1.35}.bb-scroll th,.bb-scroll td{padding:0;border-right:1px solid var(--line);border-bottom:1px solid var(--line)}.bb-scroll thead th{position:sticky;top:0;z-index:2;background:#eaf3ef;text-align:left;padding:6px 8px;font-weight:650;white-space:nowrap}.bb-scroll th small{display:block;font:10px ui-monospace,monospace;color:#526f65}.bb-scroll tr>th:first-child{position:sticky;left:0;z-index:1;min-width:42px;padding:4px;background:#f0f6f3;color:#49645b;text-align:center}.bb-scroll thead tr>th:first-child{z-index:3}.bb-scroll td button,.bb-scroll td input{display:block;width:100%;min-width:88px;max-width:225px;min-height:30px;padding:5px 8px;text-align:left;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;border:0;background:transparent;color:inherit;font:inherit}.bb-scroll tr:hover td{background:#f5faf8}.bb-scroll td.editing{outline:2px solid var(--green);outline-offset:-2px;background:#f2fcf7}.bb-scroll td.bb-conflicted{outline:3px solid #a74d0b;outline-offset:-3px;background:#fff0d9}.bb-book footer{justify-content:flex-end;padding:7px 12px}.bb-book footer span:first-child{margin-right:auto}.bb-empty{padding:28px 16px}.bb-report ul{max-height:150px;overflow:auto}@media(max-width:640px){.bb-head{padding:12px}.bb-bar span{margin-left:0}.bb-scroll{max-height:55vh}.bb-tools button{padding:5px 8px}}

.bb-book.expanded{position:fixed;inset:0;z-index:9999;margin:0;border-radius:0;display:flex;flex-direction:column;height:100dvh}
.bb-book.expanded .bb-scroll{flex:1;min-height:0;max-height:none}
.bb-scroll{max-height:clamp(360px,78dvh,1200px);overscroll-behavior:contain;scrollbar-gutter:stable}
.bb-scroll table{table-layout:fixed;width:max-content;min-width:100%}
.bb-scroll tbody tr:not(.bb-spacer){height:31px}
.bb-scroll td button,.bb-scroll td input{box-sizing:border-box;height:30px;min-width:0;min-height:0;max-width:none}
.bb-scroll .bb-spacer td{padding:0;border:0}.bb-scroll td.selected{background:#e6f5ed;box-shadow:inset 0 0 0 1px #6fa995}
.bb-address input{width:65px;font-family:ui-monospace,monospace}.bb-sheets,.bb-bar,.bb-head,footer{flex-shrink:0}
.bb-book footer span:first-child{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;min-width:0}
.bb-book footer span:last-child{white-space:nowrap}
@media(max-width:640px){.bb-bar{gap:5px}.bb-bar span{display:none}.bb-head{gap:8px}.bb-scroll{max-height:72dvh}}
.bb-bar .bb-formula{flex:1 1 120px;min-width:0;max-width:400px;text-align:left;font-weight:400;color:#263e37}
.bb-formula b{color:var(--green);font:italic 15px Georgia,serif}.bb-bar .bb-formula span{display:block;margin:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
</style>
