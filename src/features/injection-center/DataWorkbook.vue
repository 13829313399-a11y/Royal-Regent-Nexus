<script setup lang="ts">
import { createRandomUuid } from '@/lib/randomUuid'
import { computed, ref, shallowRef } from 'vue'
import { ArrowDownToLine, FileSpreadsheet, Upload } from '@lucide/vue'
import { http, getApiErrorMessage } from '@/lib/http'
import { api, format, revision, type Board } from './model'
import { productionHistory, standardCheck } from './productionChecks'

type ColumnValue = string | number | boolean | null
type Row = {
  row: number
  code: string
  values: Record<string, ColumnValue>
  errors: Record<string, string>
  state: string
  diff: Record<string, ColumnValue>
}
type Preview = {
  rows: Row[]
  summary: Record<string, number>
  fields: Record<string, string>
  digest: string
}

const p = defineProps<{
  board: Board
  type: 'catalog' | 'machines'
  pending?: number
  ids?: string[]
}>()
const emit = defineEmits<{ saved: [message: string]; preview: [open: boolean] }>()
const root = api(p.board.factory)
const busy = ref(false),
  error = ref(''),
  file = shallowRef<File>(),
  preview = shallowRef<Preview>()
const picker = ref<HTMLInputElement>(),
  filter = ref('全部'),
  limit = ref(100)
const toWrite = computed(
  () => (preview.value?.summary.新增 || 0) + (preview.value?.summary.更新 || 0),
)
const notes = computed(() => {
  const result = new Map<number, string>()
  if (p.type !== 'catalog' || !preview.value || finished.value) return result
  const history = productionHistory(p.board)
  for (const row of preview.value.rows) {
    if (row.state !== '新增' && !(row.state === '更新' && 'target' in row.diff)) continue
    const check = standardCheck(row.code, row.diff.target, row.values.target, history)
    if (check) result.set(row.row, check.reason)
  }
  return result
})
const rows = computed(
  () =>
    preview.value?.rows.filter(
      (row) =>
        filter.value === '全部' ||
        (filter.value === '核对日产量' ? notes.value.has(row.row) : row.state === filter.value),
    ) || [],
)
const snapshot = ref(revision(p.board)),
  requestId = ref(''),
  finished = ref(false)
const stale = computed(
  () =>
    snapshot.value.version !== p.board.version ||
    snapshot.value.catalogVersion !== (p.board.catalogVersion || 0),
)
const machine = computed(() => p.type === 'machines')
const options = ['全部', '新增', '更新', '相同', '待修正']
function show(k: string, x?: ColumnValue) {
  if (k === 'core') return x === true ? '有' : x === false ? '无' : '待核'
  if (k === 'water' && typeof x === 'number') return format(x * 100) + '%'
  return format(x)
}
function download(blob: Blob, name: string) {
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = name + '.xlsx'
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 5000)
}
async function failure(e: unknown) {
  const blob = (e as { response?: { data?: Blob } }).response?.data
  error.value = getApiErrorMessage(e)
  if (blob instanceof Blob) {
    try {
      error.value = JSON.parse(await blob.text()).detail || error.value
    } catch {
      /* Leave the network message visible. */
    }
  }
}
async function exportFile(scope: 'empty' | 'missing' | 'all') {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    const { data } = await http.post(
      root + '/export',
      {
        ...revision(p.board),
        template: p.type,
        scope,
        ids: scope === 'missing' ? p.ids : undefined,
      },
      { responseType: 'blob', timeout: 120000 },
    )
    download(
      data,
      machine.value
        ? '机台校正表'
        : scope === 'empty'
          ? '四厂工模资料模板'
          : scope === 'missing'
            ? '待补工模'
            : '四厂工模资料',
    )
  } catch (e) {
    await failure(e)
  } finally {
    busy.value = false
  }
}
function chooseFilter(value: string) {
  filter.value = value
  limit.value = 100
}
function clear() {
  file.value = undefined
  preview.value = undefined
  error.value = ''
  finished.value = false
  emit('preview', false)
}
async function pick(e: Event) {
  const el = e.target as HTMLInputElement
  const next = el.files?.[0]
  el.value = ''
  if (!next) return
  clear()
  file.value = next
  requestId.value = ''
  snapshot.value = revision(p.board)
  await upload('preview')
}
async function upload(op: 'confirm' | 'preview' | 'corrections') {
  if (busy.value || !file.value) return
  busy.value = true
  error.value = ''
  try {
    if (!requestId.value) requestId.value = createRandomUuid()
    const body = new FormData()
    body.append('file', file.value)
    body.append(
      'options',
      JSON.stringify({
        ...(op === 'corrections' ? revision(p.board) : snapshot.value),
        type: p.type,
        key: requestId.value,
        digest: preview.value?.digest,
        confirm: op === 'confirm',
        corrections: op === 'corrections',
      }),
    )
    const { data } = await http.post(root + '/import', body, {
      headers: { 'Content-Type': undefined },
      responseType: op === 'corrections' ? 'blob' : 'json',
      timeout: 120000,
    })
    if (op === 'corrections') {
      download(data, machine.value ? '待修正机台' : '待修正工模')
    } else if (op === 'confirm') {
      const message = '已写入 ' + toWrite.value + ' 条' + (machine.value ? '机台资料' : '工模资料')
      if (preview.value?.summary.待修正) {
        finished.value = true
        filter.value = '待修正'
      } else clear()
      emit('saved', message)
    } else {
      preview.value = data
      filter.value = '全部'
      limit.value = 100
      emit('preview', true)
    }
  } catch (e) {
    await failure(e)
  } finally {
    busy.value = false
  }
}
</script>
<template>
  <div class="ic-workbook">
    <input
      ref="picker"
      type="file"
      accept=".xlsx"
      hidden
      aria-label="选择资料工作簿"
      @change="pick"
    />
    <div class="ic-inline" v-if="!preview">
      <button
        v-if="!machine && pending"
        class="ic-btn ic-amber-btn"
        :disabled="busy"
        @click="exportFile('missing')"
      >
        <ArrowDownToLine />导出待补工模
      </button>
      <button v-if="!machine" class="ic-btn plain" :disabled="busy" @click="exportFile('empty')">
        <FileSpreadsheet />下载模板
      </button>
      <button class="ic-btn" :disabled="busy" @click="exportFile('all')">
        <ArrowDownToLine />{{ machine ? '导出机台校正表' : '导出工模库' }}
      </button>
      <button class="ic-btn" :disabled="busy" @click="picker?.click()">
        <Upload />{{ busy ? '处理中…' : machine ? '导入校正表' : '批量导入' }}
      </button>
    </div>
    <div v-if="error" class="ic-alert danger" role="alert">{{ error }}</div>
    <template v-if="preview">
      <div class="ic-inline">
        <b>{{ file?.name }}</b>
        <small v-if="finished" class="ic-good">合格资料已保存，剩余行可单独修正。</small>
        <small v-else>{{
          machine
            ? '只校正本厂机台，保留禁令及停用状态。'
            : '保存后四厂生效，空白选填项会清除原值。'
        }}</small>
        <div class="ic-spacer" />
        <button class="ic-btn" :disabled="busy" @click="clear">
          {{ finished ? '返回资料' : '取消导入' }}
        </button>
      </div>
      <div class="ic-inline">
        <div class="ic-switch">
          <button
            v-for="key in options"
            :key="key"
            :class="{ on: filter === key, warn: key === '待修正' && preview.summary[key] }"
            @click="chooseFilter(key)"
          >
            {{ key }} {{ key === '全部' ? preview.rows.length : preview.summary[key] || 0 }}
          </button>
        </div>
        <div class="ic-spacer" />
        <small v-if="!finished && filter !== '全部'">筛选仅供查看</small>
        <button
          v-if="preview.summary.待修正"
          class="ic-btn"
          :disabled="busy"
          @click="upload('corrections')"
        >
          导出待修正行
        </button>
        <button
          v-if="!finished"
          class="ic-btn primary"
          :disabled="busy || !toWrite || stale"
          @click="upload('confirm')"
        >
          {{ filter === '全部' ? '确认写入' : '写入全部合格变更' }} {{ toWrite }} 条
        </button>
      </div>
      <button
        v-if="notes.size && !stale"
        class="ic-check-note ic-check-filter"
        type="button"
        :aria-pressed="filter === '核对日产量'"
        @click="chooseFilter(filter === '核对日产量' ? '全部' : '核对日产量')"
      >
        建议核对 {{ notes.size }} 行日产量 ·
        {{ filter === '核对日产量' ? '显示全部' : '只看这几行' }}
      </button>
      <p class="warn" v-if="!finished && stale">资料已更新，请重新预览文件。</p>
      <div class="ic-table-scroll">
        <table class="ic-list">
          <thead>
            <tr>
              <th>原行</th>
              <th>编号</th>
              <th>结果</th>
              <th>内容与差异</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="r in rows.slice(0, limit)" :key="r.row">
              <td>{{ r.row }}</td>
              <td>
                {{ r.code || '未填写' }}<small>{{ r.values.name || r.values.workshop }}</small>
              </td>
              <td :class="{ 'ic-fill': r.state === '待修正', 'ic-good': r.state === '新增' }">
                {{ r.state }}
              </td>
              <td>
                <small v-if="notes.has(r.row)" class="ic-check-note">{{ notes.get(r.row) }}</small>
                <template v-if="r.state === '待修正'"
                  ><span class="ic-diff warn" v-for="(v, k) in r.errors" :key="k"
                    >{{ preview.fields[k] }} · {{ v }}</span
                  ></template
                >
                <template v-else-if="r.state === '更新'"
                  ><span class="ic-diff" v-for="(v, k) in r.diff" :key="k"
                    >{{ preview.fields[k] }}　<del>{{ show(k, v) }}</del> →
                    <b>{{ show(k, r.values[k]) }}</b></span
                  ></template
                >
                <template v-else
                  >{{ r.values.rating }}　{{
                    r.values.coreRequirement || show('core', r.values.core)
                  }}　{{ r.values.arm }}　{{
                    r.values.target ? format(r.values.target) + ' 啤 / 日' : ''
                  }}</template
                >
              </td>
            </tr>
          </tbody>
        </table>
        <button v-if="limit < rows.length" class="ic-btn" @click="limit += 100">继续查看</button>
      </div>
    </template>
  </div>
</template>
