<script setup lang="ts">
import { createRandomUuid } from '@/lib/randomUuid'
import { computed, ref, shallowRef, watch, onBeforeUnmount } from 'vue'
import { Printer, ArrowDownToLine, FileSpreadsheet, Upload } from '@lucide/vue'
import { http } from '@/lib/http'
import WarehouseChanges from './WarehouseChanges.vue'
import type { WarehouseReview } from './warehouse'
import {
  api,
  revision,
  format,
  loadPrefs,
  savePrefs,
  paperCols,
  plants,
  raw,
  fieldText,
  sum,
  quantities,
  type Board,
  type Line,
} from './model'
const p = defineProps<{
  kind: string
  board: Board
  rows: Line[]
  selection: string[]
  pending: number
  stale?: boolean
  date: string
  fields: string[]
}>()
const emit = defineEmits<{
  error: [e: unknown]
  imported: [ids: string[], revised: number]
  clear: []
}>()
const print = p.kind === '打印',
  root = api(p.board.factory),
  storage = 'ic1:export:' + p.board.actor + ':' + p.board.factory
type ExportScheme = {
  fields: string[]
  range?: [string, string]
  scope: 'selected' | 'filtered'
}
const scope = ref<ExportScheme['scope']>(p.selection.length ? 'selected' : 'filtered')
const outputRows = computed(() =>
  scope.value === 'selected' ? p.rows.filter((r) => p.selection.includes(r.id)) : p.rows,
)
const fields = ref([...(print ? paperCols : p.fields)]),
  schemes = ref<Record<string, string[] | ExportScheme>>(loadPrefs(storage, {})),
  name = ref('')
const start = ref(p.date),
  end = ref(p.date),
  file = shallowRef<File>(),
  type = ref('warehouse'),
  busy = ref(false)
type ImportRow = Line & {
  row: number
  old: unknown
  field: string
  value: unknown
}
const preview = shallowRef<{
  type: string
  rows: ImportRow[]
  duplicate: boolean
  bills?: string[]
  duplicateBills?: string[]
  review?: WarehouseReview
}>()
const cancel = new AbortController()
onBeforeUnmount(() => cancel.abort())
const includeUpdates = ref(false)
const review = computed(() => preview.value?.review)
const bills = ref<string[]>([])
const incoming = computed(() => preview.value?.bills || [])
const multiple = computed(() => incoming.value.length > 1)
const selected = computed(() => new Set(bills.value))
const available = computed(() =>
  incoming.value.filter((b) => !preview.value?.duplicateBills?.includes(b)),
)
// Clearing the new order selection must never silently opt into revisions.
const updating = computed(
  () => !!review.value?.token && (includeUpdates.value || !available.value.length),
)
const countUpdates = computed(() => (updating.value ? review.value?.count || 0 : 0))
const intake = computed(() => preview.value?.rows.filter((r) => selected.value.has(r.bill)) || [])
const inventory = computed(() => intake.value.filter((r) => r.inventoryReview).length)
const missing = computed(() => [
  ...new Set(intake.value.filter((r) => r.missingMaster).map((r) => r.mold.toUpperCase()) || []),
])
const key = ref('')
const snapshot = ref(revision(p.board))
const actor = p.board.actor
const stale = computed(
  () =>
    p.stale ||
    actor !== p.board.actor ||
    snapshot.value.version !== p.board.version ||
    snapshot.value.catalogVersion !== (p.board.catalogVersion || 0),
)
const view = ref<HTMLElement>()
const title = computed(
  () =>
    plants[p.board.factory] + ' · ' + (name.value || (print ? '注塑生产登记表' : '注塑排期清单')),
)
const totals = computed(() =>
  quantities(
    p.board.shots
      .filter((s) => s.day >= start.value && s.day <= end.value)
      .map((s) => ({ ...s, day: 'range' })),
    'range',
  ),
)
function render(r: Line, k: string) {
  if (k === 'day' || k === 'night') {
    const a = totals.value.get(r.id + (k === 'day' ? '白班' : '夜班'))
    return a ? format(sum(a)) : ''
  }
  if (k === 'workshop') return p.board.machines.find((m) => m.id === r.machine)?.workshop
  return k.startsWith('hand') || k === 'sign' ? '' : fieldText(k, raw(r, k))
}
function pick(k: string) {
  const a = fields.value
  if (a.includes(k)) a.splice(a.indexOf(k), 1)
  else a.push(k)
}
function reorder(i: number, d: number) {
  const a = fields.value
  a.splice(i + d, 0, ...a.splice(i, 1))
}
function save() {
  const n = window.prompt('为这套字段命名', name.value || '现场产量登记表')
  if (n?.trim()) {
    name.value = n
    schemes.value[n] = {
      fields: [...fields.value],
      scope: scope.value,
      range: start.value === p.date && end.value === p.date ? undefined : [start.value, end.value],
    }
    savePrefs(storage, schemes.value)
  }
}
function choose() {
  const saved = schemes.value[name.value]
  const preset = Array.isArray(saved) ? undefined : saved
  fields.value = [
    ...(Array.isArray(saved) ? saved : preset?.fields || (print ? paperCols : p.fields)),
  ]
  start.value = preset?.range?.[0] || p.date
  end.value = preset?.range?.[1] || p.date
  scope.value = preset?.scope || (p.selection.length ? 'selected' : 'filtered')
}
function reset() {
  emit('clear')
  includeUpdates.value = false
  file.value = undefined
  preview.value = undefined
  bills.value = []
  key.value = ''
  snapshot.value = revision(p.board)
}
watch(type, reset)
async function read(e: Event) {
  if (busy.value) return
  reset()
  const input = e.target as HTMLInputElement
  file.value = input.files?.[0]
  input.value = ''
  await upload(false)
}
async function upload(confirm: boolean) {
  if (!file.value || busy.value || (confirm && stale.value)) return
  emit('clear')
  busy.value = true
  try {
    if (!key.value) key.value = createRandomUuid()
    const body = new FormData()
    body.append('file', file.value)
    body.append(
      'options',
      JSON.stringify({
        ...snapshot.value,
        key: key.value,
        type: type.value,
        bills: confirm && multiple.value ? bills.value : undefined,
        reviewToken: confirm && updating.value ? review.value?.token : undefined,
        confirm,
      }),
    )
    const res = await http.post(root + '/import', body, {
      headers: { 'Content-Type': undefined },
      timeout: 60000,
      signal: cancel.signal,
    })
    if (cancel.signal.aborted || actor !== p.board.actor) return
    if (confirm)
      emit('imported', type.value === 'warehouse' ? res.data.ids || [] : [], countUpdates.value)
    else {
      preview.value = res.data
      bills.value = available.value.slice()
    }
  } catch (e) {
    if (!cancel.signal.aborted) emit('error', e)
  } finally {
    busy.value = false
  }
}
async function download(standard: boolean) {
  busy.value = true
  try {
    const { data } = await http.post(
      root + '/export',
      {
        standard,
        ...revision(p.board),
        ids: outputRows.value.map((r) => r.id),
        fields: fields.value,
        start: start.value,
        end: end.value,
      },
      { responseType: 'blob', timeout: 90000 },
    )
    const a = document.createElement('a'),
      url = URL.createObjectURL(data)
    a.href = url
    a.download =
      (standard
        ? plants[p.board.factory] + '四厂统一排期-V' + p.board.version
        : title.value + '-' + start.value) + '.xlsx'
    a.click()
    setTimeout(() => URL.revokeObjectURL(url), 5000)
  } catch (e) {
    const blob = (e as { response?: { data?: Blob } }).response?.data
    if (blob instanceof Blob) {
      try {
        emit('error', JSON.parse(await blob.text()).detail)
      } catch {
        emit('error', e)
      }
    } else emit('error', e)
  } finally {
    busy.value = false
  }
}
function printSheet() {
  if (!view.value) return
  const frame = document.createElement('iframe')
  frame.style.cssText = 'position:fixed;width:1px;height:1px;bottom:0;left:0;border:0'
  document.body.appendChild(frame)
  const doc = frame.contentDocument!,
    win = frame.contentWindow!
  const style = doc.createElement('style')
  style.textContent =
    '@page { size: A4 landscape; margin: 10mm 8mm } body { font: 10pt "Microsoft YaHei", sans-serif; margin:0 } table{border-collapse:collapse;width:100%;table-layout:fixed}th,td{border:1px solid #777;padding:3px;overflow-wrap:anywhere;height:10mm}thead{display:table-header-group}tr{break-inside:avoid}th{background:#eef2f7}th.hand,td.hand{width:24mm} caption{text-align:left;font-weight:600;font-size:13pt;margin-bottom:8px;}'
  doc.head.appendChild(style)
  doc.title = title.value
  doc.body.appendChild(view.value.querySelector('table')!.cloneNode(true))
  win.onafterprint = () => {
    view.value?.closest('dialog')?.querySelector<HTMLButtonElement>('footer .primary')?.focus()
    setTimeout(() => frame.remove(), 500)
  }
  win.focus()
  win.print()
  setTimeout(() => frame.remove(), 120000)
}
</script>
<template>
  <template v-if="kind === '导入'">
    <div class="ic-body">
      <div class="ic-switch">
        <button :disabled="busy" @click="type = 'warehouse'" :class="{ on: type === 'warehouse' }">
          仓库下单表</button
        ><button :disabled="busy" @click="type = 'standard'" :class="{ on: type === 'standard' }">
          四厂统一工作簿回导
        </button>
      </div>
      <p v-if="!review">
        {{
          type === 'warehouse'
            ? '支持《啤机部生产啤货表》和多单明细表。同单号自动对照变化。'
            : '仅回导排期主表蓝字字段。生产流水、实物模具、机台和公式结果以系统为准。'
        }}
      </p>
      <label class="ic-file" :class="{ 'ic-file-selected': review }"
        ><Upload /><span>{{ file?.name || '选择 Excel 文件' }}</span>
        <small v-if="review">重新选择</small>
        <input :key="type" type="file" accept=".xlsx" @change="read" :disabled="busy"
      /></label>
      <p v-if="busy">正在核对工作簿…</p>
      <div v-if="preview && stale" class="ic-alert danger" role="alert">
        排期或工模资料已更新，请重新选取文件核对。
      </div>
      <template v-if="preview">
        <template v-if="type === 'warehouse'">
          <WarehouseChanges v-if="review" :review="review" :at="board.at" :updating="updating" />
          <div v-else-if="preview.duplicate" class="ic-alert">已存在相同单号，不能重复导入。</div>
          <template v-if="available.length">
            <template v-if="multiple">
              <div class="ic-inline">
                <b>选择整张订单</b>
                <button :disabled="busy" class="ic-btn" @click="bills = available.slice()">
                  选中全部新单
                </button>
                <button :disabled="busy" class="ic-btn plain" @click="bills = []">清空</button>
              </div>
              <div class="ic-checks">
                <label v-for="b in available" :key="b"
                  ><input type="checkbox" :disabled="busy" v-model="bills" :value="b" />{{
                    b
                  }}</label
                >
              </div>
            </template>
            <h3>
              {{ multiple ? bills.length + ' 张订单' : preview.rows[0]?.bill }}
              · {{ intake.length }} 条 · {{ format(sum(intake.map((x) => x.qty))) }} 啤
            </h3>
            <p v-if="inventory" class="warn">
              {{ inventory }}
              条原表机号为「库存」，导入后保留待核，确认需要生产后才可排机。
            </p>
            <div v-if="missing.length" class="ic-miss-strip">
              <b>{{ missing.length }} 个工模待补</b>
              <span>{{ missing.slice(0, 8).join('、') }}{{ missing.length > 8 ? ' 等' : '' }}</span>
              <small>已匹配的任务先试排。补齐后自动匹配原单。</small>
            </div>
            <p v-else-if="intake.length" class="ic-good">工模已全部匹配，导入后自动试排。</p>
            <p v-if="intake[0]?.special">{{ intake[0].special }}</p>
            <div class="ic-table-scroll">
              <table class="ic-list">
                <thead>
                  <tr>
                    <th>行</th>
                    <th>工模</th>
                    <th>颜色 / 原料</th>
                    <th>数量 / 套数</th>
                    <th>需啤数</th>
                    <th>交期</th>
                    <th>工模资料</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="r in intake" :key="r.row">
                    <td>{{ r.row }}</td>
                    <td>
                      <b>{{ r.mold }}</b
                      ><small>{{ r.name }}{{ multiple ? ' · ' + r.bill : '' }}</small
                      ><small v-if="r.inventoryReview" class="warn">库存待核</small>
                    </td>
                    <td>
                      {{ r.color || '—' }}<small>{{ r.material || '未填原料' }}</small>
                    </td>
                    <td>{{ format(r.pieces) }} / {{ format(r.sets) }}</td>
                    <td>{{ format(r.qty) }}</td>
                    <td>{{ r.due || '待补' }}</td>
                    <td :class="r.missingMaster ? 'ic-fill' : 'muted'">
                      {{ r.missingMaster ? '待补资料' : '已匹配' }}
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
          </template>
        </template>
        <template v-else
          ><h3>{{ preview.rows.length }} 项变更</h3>
          <div v-for="(r, i) in preview.rows" :key="i" class="ic-line">
            <span>{{ r.bill }} · {{ r.mold }}</span
            >{{ board.labels[r.field] }}　{{ format(r.old) }} →
            {{ format(r.value) }}
          </div></template
        >
      </template>
    </div>
    <footer v-if="!preview?.duplicate || review?.count" class="ic-import-actions">
      <label v-if="review?.count && available.length" class="ic-inline"
        ><input type="checkbox" v-model="includeUpdates" :disabled="busy" />{{
          bills.length ? '同时更新' : '更新'
        }}
        {{ review.count }} 条已有明细</label
      >
      <small v-if="updating">只改草稿，保留原单、已报产量和现场安排。</small>
      <button
        class="ic-btn primary"
        :disabled="
          busy ||
          stale ||
          !preview?.rows.length ||
          (type === 'warehouse' && !bills.length && !updating)
        "
        @click="upload(true)"
      >
        {{
          updating
            ? bills.length
              ? '导入新单并更新 ' + countUpdates + ' 条草稿'
              : '确认更新 ' + countUpdates + ' 条草稿'
            : type === 'warehouse'
              ? '导入并整单试排'
              : '核对并导入'
        }}
      </button>
    </footer>
  </template>
  <template v-else>
    <div class="ic-body">
      <button v-if="!print" class="ic-callout" :disabled="busy" @click="download(true)">
        <FileSpreadsheet />下载四厂标准工作簿 · 本厂全部数据 · 可回导<ArrowDownToLine />
      </button>
      <h3>{{ print ? '纸质登记表' : '自定义字段清单' }} · 当前范围 {{ outputRows.length }} 条</h3>
      <p v-if="pending" class="warn">仅包括已确认的产量，另有 {{ pending }} 笔未确认。</p>
      <div class="ic-inline">
        <select v-model="scope" aria-label="导出范围">
          <option value="selected">仅勾选的 {{ selection.length }} 条</option>
          <option value="filtered">筛选出的 {{ rows.length }} 条</option>
        </select>
        班次统计范围<input type="date" v-model="start" />至<input type="date" v-model="end" />
      </div>
      <details :open="!print" class="ic-print-fields">
        <summary>自定义字段 · {{ fields.length }} 列</summary>
        <div class="ic-inline">
          <select v-model="name" @change="choose">
            <option value="">默认方案</option>
            <option v-for="(_, n) in schemes" :key="n">{{ n }}</option>
          </select>
          <button
            class="ic-btn"
            :disabled="!fields.length || !start || !end || start > end"
            @click="save"
          >
            保存字段方案
          </button>
          <button class="ic-btn" @click="fields = [...paperCols]">手写登记模板</button
          ><button class="ic-btn" @click="fields = []">清空</button>
        </div>
        <div class="ic-chips">
          <div v-for="(k, i) in fields" :key="k">
            <button :disabled="!i" @click="reorder(i, -1)">‹</button>{{ board.labels[k]
            }}<button :disabled="i === fields.length - 1" @click="reorder(i, 1)">›</button>
          </div>
        </div>
        <div class="ic-checks">
          <label v-for="(label, k) in board.labels" :key="k"
            ><input type="checkbox" :checked="fields.includes(k)" @change="pick(k)" />{{
              label
            }}</label
          >
        </div>
      </details>
      <p v-if="fields.length > 12" class="warn">横向字段较多，建议减少字段或导出 Excel。</p>
      <div class="ic-preview" ref="view">
        <table class="ic-list">
          <caption>
            {{
              title
            }}　{{
              start
            }}
            {{
              end !== start ? '至 ' + end : ''
            }}　按草稿 V{{
              board.version
            }}
            打印
          </caption>
          <thead>
            <tr>
              <th v-for="k in fields" :key="k" :class="{ hand: k.startsWith('hand') }">
                {{ board.labels[k] }}
              </th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="r in outputRows" :key="r.id">
              <td v-for="k in fields" :key="k" :class="{ hand: k.startsWith('hand') }">
                {{ render(r, k) }}
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
    <footer>
      <button
        class="ic-btn"
        :disabled="busy || !fields.length || !outputRows.length || !start || !end || start > end"
        @click="download(false)"
      >
        <ArrowDownToLine />导出所选字段</button
      ><button
        class="ic-btn primary"
        :disabled="!fields.length || !outputRows.length || !start || !end || start > end"
        @click="printSheet"
      >
        <Printer />打印 {{ outputRows.length }} 条
      </button>
    </footer>
  </template>
</template>
