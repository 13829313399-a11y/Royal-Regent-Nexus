<script setup lang="ts">
const readValue = Reflect.get
import { computed, ref, shallowRef, watch } from 'vue'
import { Printer, ArrowDownToLine, FileSpreadsheet, Upload } from '@lucide/vue'
import { http } from '@/lib/http'
import {
  api,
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
  date: string
  fields: string[]
}>()
const emit = defineEmits<{ error: [e: unknown]; imported: [] }>()
const print = p.kind === '打印',
  root = api(p.board.factory),
  storage = 'ic1:export:' + p.board.actor + ':' + p.board.factory
type ExportScheme = { fields: string[]; range?: [string, string]; scope: 'selected' | 'filtered' }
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
  busy = ref(false),
  choices = ref<Record<string, number>>({})
type ImportRow = Line & {
  conflicts: Record<string, (string | number)[]>
  row: number
  old: unknown
  field: string
  value: unknown
}
const preview = shallowRef<{ type: string; rows: ImportRow[]; duplicate: boolean }>()
const issueCount = computed(() =>
  sum(preview.value?.rows.map((x) => Object.keys(x.conflicts || {}).length) || []),
)
const key = ref(crypto.randomUUID())
const view = ref<HTMLElement>()
const title = computed(
  () => plants[p.board.factory] + ' · ' + (name.value || (print ? '注塑生产登记表' : '注塑排期清单')),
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
  fields.value = [...(Array.isArray(saved) ? saved : preset?.fields || (print ? paperCols : p.fields))]
  start.value = preset?.range?.[0] || p.date
  end.value = preset?.range?.[1] || p.date
  scope.value = preset?.scope || (p.selection.length ? 'selected' : 'filtered')
}
function reset() {
  file.value = undefined
  preview.value = undefined
  choices.value = {}
  key.value = crypto.randomUUID()
}
watch(type, reset)
async function read(e: Event) {
  reset()
  file.value = (e.target as HTMLInputElement).files?.[0]
  await upload(false)
}
async function upload(confirm: boolean) {
  if (!file.value || busy.value) return
  busy.value = true
  try {
    const body = new FormData()
    body.append('file', file.value)
    body.append(
      'options',
      JSON.stringify({
        version: p.board.version,
        key: key.value,
        type: type.value,
        confirm,
        choices: choices.value,
      }),
    )
    const res = await http.post(root + '/import', body, {
      headers: { 'Content-Type': undefined },
      timeout: 60000,
    })
    if (confirm) emit('imported')
    else preview.value = res.data
  } catch (e) {
    emit('error', e)
  } finally {
    busy.value = false
  }
}
function all(useSource: boolean) {
  for (const r of preview.value?.rows || [])
    for (const [k, opts] of Object.entries(r.conflicts)) {
      if (useSource || opts.length === 1) choices.value[r.row + '.' + k] = useSource ? -1 : 0
    }
}
async function download(standard: boolean) {
  busy.value = true
  try {
    const { data } = await http.post(
      root + '/export',
      {
        standard,
        version: p.board.version,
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
  win.onafterprint = () => setTimeout(() => frame.remove(), 500)
  win.focus()
  win.print()
  setTimeout(() => frame.remove(), 120000)
}
</script>
<template>
  <template v-if="kind === '导入'">
    <div class="ic-body">
      <div class="ic-switch">
        <button @click="type = 'warehouse'" :class="{ on: type === 'warehouse' }">仓库下单表</button
        ><button @click="type = 'standard'" :class="{ on: type === 'standard' }">
          四厂统一工作簿回导
        </button>
      </div>
      <p>
        {{
          type === 'warehouse'
            ? '自动识别《啤机部生产啤货表》，补齐机安、材料、单价与日产量。'
            : '仅回导排期主表蓝字字段。生产流水、实物模具、机台和公式结果以系统为准。'
        }}
      </p>
      <label class="ic-file"
        ><Upload />{{ file?.name || '选择 Excel 文件'
        }}<input :key="type" type="file" accept=".xlsx" @change="read" :disabled="busy"
      /></label>
      <p v-if="busy">正在核对工作簿…</p>
      <template v-if="preview">
        <div class="ic-alert danger" v-if="preview.duplicate">已存在相同单号，不能重复导入。</div>
        <template v-if="type === 'warehouse'">
          <h3>
            {{ preview.rows[0]?.bill }} · {{ preview.rows.length }} 条 ·
            {{ format(sum(preview.rows.map((x) => x.qty))) }} 啤
          </h3>
          <div v-if="issueCount" class="ic-inline">
            <b class="warn">{{ issueCount }} 项差异</b
            ><button class="ic-btn" @click="all(true)">全部保留下单值</button
            ><button class="ic-btn" @click="all(false)">采用唯一资料值</button>
          </div>
          <p>{{ preview.rows[0]?.special }}</p>
          <table class="ic-list">
            <thead>
              <tr>
                <th>行</th>
                <th>工模</th>
                <th>数量 / 套数 / 啤数</th>
                <th>机安 / 单价</th>
                <th>抽芯要求</th>
                <th>核对字段与来源</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="r in preview.rows" :key="r.row">
                <td>{{ r.row }}</td>
                <td>
                  {{ r.mold }}<small>{{ r.name }}</small>
                </td>
                <td>{{ format(r.pieces) }} / {{ format(r.sets) }} / {{ format(r.qty) }}</td>
                <td>
                  {{ format(r.rating) }} / {{ format(r.price) }}<small>{{ r.master || '未匹配' }}</small>
                </td>
                <td>
                  {{ r.coreRequirement || '尚未确认'
                  }}<small v-if="r.coreEvidence">{{ r.coreEvidence }}</small>
                </td>
                <td>
                  <div v-for="(opts, k) in r.conflicts" :key="k">
                    {{ board.labels[k] || k
                    }}<select :aria-label="String(k)" v-model="choices[r.row + '.' + k]">
                      <option disabled :value="undefined">请选择</option>
                      <option :value="-1">下单 · {{ format(readValue(r, k)) }}</option>
                      <option v-for="(x, i) in opts" :key="i" :value="i">资料 · {{ x }}</option></select
                    ><small>下单 {{ format(readValue(r, k)) }}　资料 {{ opts.join(' / ') }}</small>
                  </div>
                </td>
              </tr>
            </tbody>
          </table>
        </template>
        <template v-else
          ><h3>{{ preview.rows.length }} 项变更</h3>
          <div v-for="(r, i) in preview.rows" :key="i" class="ic-line">
            <span>{{ r.bill }} · {{ r.mold }}</span
            >{{ board.labels[r.field] }}　{{ format(r.old) }} → {{ format(r.value) }}
          </div></template
        >
      </template>
    </div>
    <footer>
      <button
        class="ic-btn primary"
        :disabled="
          busy || !preview?.rows.length || preview.duplicate || Object.keys(choices).length < issueCount
        "
        @click="upload(true)"
      >
        核对并导入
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
        <select v-model="name" @change="choose">
          <option value="">默认方案</option>
          <option v-for="(_, n) in schemes" :key="n">{{ n }}</option>
        </select>
        <button class="ic-btn" :disabled="!fields.length || !start || !end || start > end" @click="save">
          保存字段方案
        </button>
        <button class="ic-btn" @click="fields = [...paperCols]">手写登记模板</button
        ><button class="ic-btn" @click="fields = []">清空</button>
      </div>
      <div class="ic-inline">
        <select v-model="scope" aria-label="导出范围">
          <option value="selected">仅勾选的 {{ selection.length }} 条</option>
          <option value="filtered">筛选出的 {{ rows.length }} 条</option>
        </select>
        班次统计范围<input type="date" v-model="start" />至<input type="date" v-model="end" />
      </div>
      <div class="ic-chips">
        <div v-for="(k, i) in fields" :key="k">
          <button :disabled="!i" @click="reorder(i, -1)">‹</button>{{ board.labels[k]
          }}<button :disabled="i === fields.length - 1" @click="reorder(i, 1)">›</button>
        </div>
      </div>
      <div class="ic-checks">
        <label v-for="(label, k) in board.labels" :key="k"
          ><input type="checkbox" :checked="fields.includes(k)" @change="pick(k)" />{{ label }}</label
        >
      </div>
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
