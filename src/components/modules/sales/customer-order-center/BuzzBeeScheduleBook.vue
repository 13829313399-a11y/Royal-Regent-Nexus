<script lang="ts">
import { getAuthenticationGeneration } from '@/lib/authenticationGeneration'

type RememberedEdit = {
  generation: number
  sheet: BuzzBeeSheet
  page: number
  q: string
  edits: WorkbookChange[]
  draft: string
}
// The SPA can switch factories or modules without a full navigation. Keep the
// unfinished cell in this session only; another login must never inherit it.
let remembered: RememberedEdit | undefined
</script>
<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { isAxiosError } from 'axios'
import { ChevronLeft, ChevronRight, Download, FileSpreadsheet, Search, Upload } from '@lucide/vue'
import { buzzbeeSchedule as api, importSummary, type BuzzBeeSheet, type ImportReport, type WorkbookChange, type WorkbookColumn, type WorkbookPage, type WorkbookRow } from '@/api/buzzbeeSchedule'
import { getApiErrorMessage, getApiErrorMessageAsync } from '@/lib/http'

const sheet = ref<BuzzBeeSheet>('order')
const page = ref(1)
const search = ref('')
const applied = ref('')
const result = ref<WorkbookPage | null>(null)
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
const totalPages = computed(() => Math.max(1, Math.ceil((result.value?.total ?? 0) / 50)))
let sequence = 0
let live = true
let timer: ReturnType<typeof setInterval>
let polling = false

async function read(background = false) {
  const token = ++sequence
  if (!background) { loading.value = true; error.value = '' }
  try {
    const next = await api.read(sheet.value, page.value, applied.value)
    if (live && token === sequence) result.value = next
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
function navigate(key: BuzzBeeSheet, n: number, query = applied.value) {
  if (locked.value) return
  sheet.value = key; page.value = n; applied.value = query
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
  void nextTick(() => Array.from(grid.value?.querySelectorAll<HTMLButtonElement>('button[data-row]') ?? []).find(b => b.dataset.row === id && b.dataset.key === field)?.focus())
}
function cancel() {
  const old = active.value
  edits.value = []; conflict.value = null; error.value = ''
  if (old) focusCell(old.row_id, old.field)
}
async function start(row: WorkbookRow, col: WorkbookColumn) {
  if (busy.value || conflict.value || edits.value.length > 1 || loading.value || !result.value?.can_write) return
  if (active.value) {
    await save()
    if (active.value) return
    row = result.value?.rows.find(r => r.id === row.id) ?? row
  }
  draft.value = row.values[col.key] ?? ''
  edits.value = [changeFor(row, col, draft.value)]
  error.value = ''; notice.value = ''
  await nextTick(); input.value?.focus(); input.value?.select()
}
function setInput(el: unknown) { input.value = el instanceof HTMLInputElement ? el : undefined }
async function save(move = 0) {
  if (!active.value || busy.value || conflict.value) return
  const original = {...active.value}
  if (edits.value.length === 1) edits.value[0]!.value = draft.value
  const changes = edits.value.filter(e => e.value !== e.base_value)
  if (!changes.length) {
    cancel()
    const at = columns.value.findIndex(c => c.key === original.field)
    focusCell(original.row_id, columns.value[at + move]?.key ?? original.field)
    return
  }
  busy.value = true; error.value = ''
  try {
    const saved = await api.save(changes)
    edits.value = []; conflict.value = null
    notice.value = `已保存 ${saved.updated} 格（含关联表）` + (saved.preserved ? `；${saved.preserved} 格原有差异已保留` : '')
    if (!live && remembered?.generation === generation &&
        remembered.edits[0]?.row_id === original.row_id && remembered.edits[0]?.field === original.field &&
        remembered.draft === draft.value) remembered = undefined
    if (!live) return
    await read(true)
    const i = columns.value.findIndex(c => c.key === original.field)
    focusCell(original.row_id, columns.value[i + move]?.key ?? original.field)
  } catch (e) {
    const detail = isAxiosError(e) ? e.response?.data?.detail : null
    if (detail?.code === 'cell_conflict') conflict.value = detail
    error.value = getApiErrorMessage(e)
  } finally { busy.value = false }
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
  if (!text || !/[\t\n]/.test(text)) return
  event.preventDefault()
  const rows = result.value.rows
  const startRow = rows.findIndex(r => r.id === row.id), startCol = columns.value.indexOf(col)
  const matrix = text.replace(/\r\n?/g, '\n').replace(/\n$/, '').split('\n').map(line => line.split('\t'))
  if (matrix.reduce((n,r) => n+r.length,0) > 500 || matrix.length + startRow > rows.length ||
      matrix.some(r => r.length + startCol > columns.value.length)) {
    error.value = '请在当前页的有效单元格内粘贴，每次最多 500 格。'; return
  }
  edits.value = matrix.flatMap((line, y) => line.map((v, x) => changeFor(rows[startRow+y]!, columns.value[startCol+x]!, v)))
  draft.value = edits.value[0]!.value; conflict.value = null; error.value = ''
  notice.value = `待保存 ${edits.value.length} 个单元格`
}
function arrow(event: KeyboardEvent, rowIndex: number, columnIndex: number) {
  const delta: Record<string, [number,number]> = {ArrowLeft:[0,-1], ArrowRight:[0,1], ArrowUp:[-1,0], ArrowDown:[1,0]}
  const direction = delta[event.key]
  if (!direction || locked.value) return
  event.preventDefault()
  const row = result.value?.rows[rowIndex+direction[0]], col = columns.value[columnIndex+direction[1]]
  if (row && col) focusCell(row.id, col.key)
}
async function importFile(e: Event) {
  const element = e.target as HTMLInputElement
  const selected = element.files?.[0]; element.value = ''
  if (!selected || locked.value) return
  busy.value = true; error.value = ''; notice.value = '正在核对 Excel 与线上排期…'; report.value = null
  try {
    const next = await api.importFile(selected, result.value?.import_token)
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
  if (remembered?.generation === generation) {
    sheet.value = remembered.sheet; page.value = remembered.page; applied.value = search.value = remembered.q
    edits.value = remembered.edits; draft.value = remembered.draft; notice.value = '已恢复本次登录未保存的编辑'
  }
  remembered = undefined
  void read(); timer = setInterval(poll, 8000); window.addEventListener('focus', poll); window.addEventListener('beforeunload', guard) })
onBeforeUnmount(() => {
  if (active.value && generation === getAuthenticationGeneration()) {
    remembered = {generation, sheet:sheet.value, page:page.value, q:applied.value, edits:edits.value.map(e => ({...e})), draft:draft.value}
  }
  live = false; sequence++; clearInterval(timer); window.removeEventListener('focus',poll); window.removeEventListener('beforeunload',guard) })
</script>

<template>
  <section class="bb-book" aria-label="BuzzBee 在线排期">
    <header class="bb-head"><div class="bb-title"><FileSpreadsheet :size="23" /><h3>BuzzBee 在线排期</h3></div>
      <div class="bb-tools">
        <button v-if="result?.can_write && result.import_enabled" :disabled="locked" @click="file?.click()"><Upload :size="15"/>导入排期</button>
        <input ref="file" hidden type="file" accept=".xlsx" @change="importFile">
        <button v-if="result?.can_export" class="bb-primary" :disabled="locked || !result.initialized" @click="download"><Download :size="15"/>输出排期</button>
      </div>
    </header>
    <div v-if="result" class="bb-sheets" aria-label="排期工作表">
      <button v-for="s in result.sheets" :key="s.key" :aria-pressed="sheet===s.key" :disabled="locked" @click="navigate(s.key,1)">{{ s.label }}</button>
    </div>
    <div v-if="result?.initialized" class="bb-bar">
      <label><Search :size="15"/><input v-model="search" aria-label="搜索当前工作表" placeholder="合同、PO、货号或品名" type="search" :disabled="locked" @keydown.enter.prevent="navigate(sheet,1,search.trim())"></label>
      <button :disabled="locked" @click="navigate(sheet,1,search.trim())">查找</button>
      <span>{{ result.can_write ? '点选编辑 · Enter 保存 · 可粘贴多格' : '只读' }}</span>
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
    <div ref="grid" class="bb-scroll" :aria-busy="loading">
      <table v-if="result?.initialized && columns.length" aria-label="在线排期单元格"><thead><tr><th scope="col">行</th><th v-for="c in columns" :key="c.key" scope="col"><small>{{ c.letter }}</small>{{ c.label }}</th></tr></thead>
        <tbody><tr v-for="(r,y) in result.rows" :key="r.id"><th scope="row" :title="r.linked ? '已关联其他工作表' : '本表独立行'">{{ r.position }}</th>
          <td v-for="(c,x) in columns" :key="c.key" :class="{editing:pending.has(r.id + '/' + c.key), 'bb-conflicted':conflict?.row_id===r.id && conflict?.field===c.key}">
            <input v-if="edits.length===1 && active?.row_id===r.id && active?.field===c.key" :ref="setInput" v-model="draft" :aria-label="`${c.label} 第${r.position}行`" :disabled="busy || !!conflict" @paste="paste($event,r,c)" @keydown.enter.prevent="!$event.isComposing && save()" @keydown.esc.prevent="cancel" @keydown.tab.prevent="save($event.shiftKey ? -1 : 1)">
            <button v-else :data-row="r.id" :data-key="c.key" :title="r.values[c.key]?.startsWith('=') && r.display[c.key] === undefined ? '在 Excel 中重算：' + r.values[c.key] : r.values[c.key]" :aria-label="`${c.label} 第${r.position}行 ${r.values[c.key] || '空白'}`" :aria-readonly="!result.can_write" @click="start(r,c)" @keydown="arrow($event,y,x)" @paste="!locked && paste($event,r,c)">{{ pending.get(r.id + '/' + c.key) ?? r.display[c.key] ?? r.values[c.key] ?? '' }}</button>
          </td></tr></tbody>
      </table>
    </div>
    <p v-if="loading && !result?.rows.length" class="bb-empty">正在读取工作表…</p>
    <p v-else-if="result && !result.initialized" class="bb-empty">尚未初始化 BuzzBee 排期，请由有写入权限的跟客导入当前 Excel。</p>
    <p v-else-if="result && !result.rows.length" class="bb-empty">当前工作表没有符合条件的行。</p>
    <footer v-if="result?.initialized"><span>{{ result.total }} 行</span><button aria-label="上一页工作表" :disabled="locked || loading || page <= 1" @click="navigate(sheet,page-1)"><ChevronLeft :size="15"/></button><span>{{ page }} / {{ totalPages }}</span><button aria-label="下一页工作表" :disabled="locked || loading || page >= totalPages" @click="navigate(sheet,page+1)"><ChevronRight :size="15"/></button></footer>
  </section>
</template>

<style scoped>
.bb-book{--line:#cfddda;--green:#086759;min-width:0;background:#fff;border:1px solid var(--line);border-radius:12px;overflow:hidden;color:#172e2d;margin:12px 0 24px}.bb-head,.bb-title,.bb-tools,.bb-bar,.bb-actions,.bb-book footer{display:flex;align-items:center;gap:8px}.bb-head{justify-content:space-between;padding:16px 18px;flex-wrap:wrap}.bb-title{color:var(--green)}.bb-title h3{margin:0;color:#122c29;font-size:20px}.bb-book button{cursor:pointer;font:inherit}.bb-tools button,.bb-actions button,.bb-bar button,.bb-conflict button,.bb-book footer button,.bb-error button{display:inline-flex;align-items:center;gap:6px;border:1px solid var(--line);background:white;color:var(--green);padding:6px 11px;border-radius:6px;font-size:13px;font-weight:600}.bb-book button.bb-primary{background:var(--green);border-color:var(--green);color:white}.bb-book button:disabled{opacity:.5;cursor:default}.bb-book :focus-visible{outline:2px solid #168371;outline-offset:-2px}.bb-sheets{display:flex;overflow-x:auto;border-block:1px solid var(--line);background:#f3f8f6}.bb-sheets button{flex:none;padding:10px 14px;border:0;border-bottom:3px solid transparent;color:#49615b;background:none;font-size:14px}.bb-sheets button[aria-pressed=true]{background:#fff;border-bottom-color:var(--green);color:var(--green);font-weight:700}.bb-bar,.bb-actions{padding:9px 14px;flex-wrap:wrap}.bb-bar label{display:flex;align-items:center;gap:7px;border:1px solid var(--line);border-radius:6px;padding:5px 8px;color:#447368}.bb-bar input{border:0;min-width:0;font:inherit;font-size:13px}.bb-bar span,.bb-actions span,.bb-book footer{font-size:12px;color:#4a635d}.bb-bar span{margin-left:auto}.bb-actions,.bb-status{background:#edf7f3}.bb-status,.bb-error,.bb-conflict,.bb-report,.bb-empty{padding:10px 14px;margin:0;font-size:13px;overflow-wrap:anywhere}.bb-error,.bb-conflict{background:#fff3e5;color:#793c0b}.bb-conflict button{margin:6px 6px 0 0}.bb-scroll{max-height:60vh;overflow:auto}.bb-scroll table{border-spacing:0;border-collapse:separate;width:max-content;font-size:13px;line-height:1.35}.bb-scroll th,.bb-scroll td{padding:0;border-right:1px solid var(--line);border-bottom:1px solid var(--line)}.bb-scroll thead th{position:sticky;top:0;z-index:2;background:#eaf3ef;text-align:left;padding:6px 8px;font-weight:650;white-space:nowrap}.bb-scroll th small{display:block;font:10px ui-monospace,monospace;color:#526f65}.bb-scroll tr>th:first-child{position:sticky;left:0;z-index:1;min-width:42px;padding:4px;background:#f0f6f3;color:#49645b;text-align:center}.bb-scroll thead tr>th:first-child{z-index:3}.bb-scroll td button,.bb-scroll td input{display:block;width:100%;min-width:88px;max-width:225px;min-height:30px;padding:5px 8px;text-align:left;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;border:0;background:transparent;color:inherit;font:inherit}.bb-scroll tr:hover td{background:#f5faf8}.bb-scroll td.editing{outline:2px solid var(--green);outline-offset:-2px;background:#f2fcf7}.bb-scroll td.bb-conflicted{outline:3px solid #a74d0b;outline-offset:-3px;background:#fff0d9}.bb-book footer{justify-content:flex-end;padding:7px 12px}.bb-book footer span:first-child{margin-right:auto}.bb-empty{padding:28px 16px}.bb-report ul{max-height:150px;overflow:auto}@media(max-width:640px){.bb-head{padding:12px}.bb-bar span{margin-left:0}.bb-scroll{max-height:55vh}.bb-tools button{padding:5px 8px}}
</style>
