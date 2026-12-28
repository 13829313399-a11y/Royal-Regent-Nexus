<script setup lang="ts">
import { semiVoucher } from './semiPresentation'
import { computed, onBeforeUnmount, onMounted, reactive, ref, useId, watch } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router'
import { isAxiosError } from 'axios'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { formatBusinessDateTime } from '@/lib/dateTime'
import { getApiErrorMessage } from '@/lib/http'
import { semiReleaseImportApi as api, type ReleaseImportAction, type ReleaseImportBatch,
  type ReleaseImportDefaults, type ReleaseImportPreview, type ReleaseImportRegion } from '@/api/semiReleaseImport'
import { warehouseRequestId } from './requestIdentity'

const file = ref<File>()
const picker = ref<HTMLInputElement>()
const defaults = reactive<ReleaseImportDefaults>({ source_no: '', business_date: '', process_state: '', unit: '' })
const preview = ref<ReleaseImportPreview>()
const regions = ref<ReleaseImportRegion[]>([])
const selectedRegion = ref('')
const regionKey = (region: ReleaseImportRegion) => JSON.stringify([region.sheet,region.header_row,region.start_col])
const regionText = (region: ReleaseImportRegion) => `${region.sheet} · 表头第${region.header_row}行 · 第${region.start_col}–${region.end_col}列 · ${region.row_count}条计划`
watch(selectedRegion,()=>{preview.value=undefined;error.value=''})
const history = ref<Awaited<ReturnType<typeof api.history>>>()
const busy = ref(false), loading = ref(false), message = ref(''), error = ref('')
const frozen = ref<FormData>()
const expanded = ref('')
const statesId = 'semi-release-states-' + useId()
const unitsId = 'semi-release-units-' + useId()
const canOperate = computed(() => !!history.value?.can_operate)
const labels: Record<ReleaseImportAction, string> = { NEW: '新增计划', SKIP: '已登记，跳过', ERROR: '资料有误', CONFLICT: '与原单冲突' }
let generation = 0
const states = computed(() => [...new Set(['裁片回仓', '车缝完成', '充棉完成', '手工完成', '待包装', '返修件',
  ...(history.value?.catalog.filter(item => item.status === 'ACTIVE' && item.kind === 'PROCESS_STATE').map(item => item.name) ?? [])])])
const units = computed(() => history.value?.catalog.filter(item => item.status === 'ACTIVE' && item.kind === 'UNIT') ?? [])
const safe = (text?: string) => semiVoucher(text, '内部编号') || '—'
watch(defaults, () => { preview.value = undefined; error.value = '' })
function choose(event: Event) {
  file.value = (event.target as HTMLInputElement).files?.[0]
  regions.value=[];selectedRegion.value=''
  preview.value = undefined; error.value = ''; message.value = ''
}
async function load() {
  const ticket = ++generation
  loading.value = true
  try { const value = await api.history(); if (ticket === generation) history.value = value }
  catch (exception) { if (ticket === generation) error.value = getApiErrorMessage(exception) }
  finally { if (ticket === generation) loading.value = false }
}
onMounted(load)
function protectLeave() {
  return !busy.value && (!frozen.value || window.confirm('本次导入结果尚未确认。离开后可在导入历史核对是否已经保存。现在离开吗？'))
}
onBeforeRouteLeave(protectLeave)
onBeforeRouteUpdate(protectLeave)
function beforeUnload(event: BeforeUnloadEvent) {
  if (busy.value || frozen.value) { event.preventDefault(); event.returnValue = '' }
}
window.addEventListener('beforeunload', beforeUnload)
onBeforeUnmount(() => { generation++; window.removeEventListener('beforeunload', beforeUnload) })

function form() {
  const body = new FormData()
  if (file.value) body.set('file', file.value)
  body.set('factory_id', 'huakang-c')
  for (const [key, value] of Object.entries(defaults)) body.set(key, value.trim())
  const region=regions.value.find(item=>regionKey(item)===selectedRegion.value)
  if(region){body.set('sheet',region.sheet);body.set('header_row',String(region.header_row));body.set('start_col',String(region.start_col))}
  return body
}
async function download() {
  error.value = ''
  try {
    const href = URL.createObjectURL(await api.template())
    const link = document.createElement('a')
    link.href = href; link.download = '半成品放产明细模板.xlsx'; link.click()
    setTimeout(() => URL.revokeObjectURL(href), 1000)
  } catch (exception) { error.value = getApiErrorMessage(exception) }
}
async function check() {
  if (!file.value || busy.value || frozen.value) return
  busy.value = true; error.value = ''; message.value = ''; preview.value = undefined
  try { const result = await api.preview(form()); regions.value = result.regions ?? []; preview.value = result; if(result.requires_selection) error.value='发现多个放产计划区域，请选定工作表与区域后重新预览。' }
  catch (exception) { error.value = getApiErrorMessage(exception) }
  finally { busy.value = false }
}
async function confirmImport() {
  if (busy.value || !preview.value || preview.value.requires_selection || preview.value.error_count || !preview.value.rows.length) return
  const command = frozen.value ?? form()
  if (!frozen.value) {
    command.set('token', preview.value.token)
    command.set('confirmed', 'true')
    command.set('request_id', warehouseRequestId())
  }
  busy.value = true; error.value = ''; message.value = ''
  try {
    const batch = await api.apply(command)
    frozen.value = undefined; preview.value = undefined; file.value = undefined; regions.value=[];selectedRegion.value=''
    if (picker.value) picker.value.value = ''
    message.value = '导入完成，新增放产 ' + batch.new_count + ' 条，跳过 ' + batch.skip_count + ' 条。'
    await load()
  } catch (exception) {
    const status = isAxiosError(exception) ? exception.response?.status : undefined
    if (!status || status >= 500 || status === 408) {
      frozen.value = command
      error.value = '暂未收到导入结果。请用原内容重试，系统会核对本次是否已保存。'
    } else {
      frozen.value = undefined
      error.value = getApiErrorMessage(exception)
      if (status === 409) preview.value = undefined
    }
  } finally { busy.value = false }
}
function toggleBatch(batch: ReleaseImportBatch) {
  expanded.value = expanded.value === batch.batch_no ? '' : batch.batch_no
}
</script>

<template>
  <div class="semi-release-import warehouse-operations-live">
    <div class="warehouse-table-heading">
      <div><h2>放产表导入</h2><p v-if="canOperate">确认后登记放产计划，实际收货在放产追货办理。</p></div>
      <div class="warehouse-heading-actions">
        <Button variant="outline" :disabled="loading || busy" @click="load">刷新</Button>
        <Button v-if="canOperate" variant="outline" @click="download">下载标准模板</Button>
      </div>
    </div>
    <p v-if="error" class="fabric-row-error mx-6 my-3" role="alert">{{ safe(error) }}</p>
    <p v-if="message" class="fabric-message" role="status">{{ message }}</p>
    <form v-if="canOperate" class="semi-import-form" @submit.prevent="check">
      <label class="semi-import-file">
        放产文件
        <input ref="picker" type="file" aria-label="放产文件" accept=".xlsx,.xls" :disabled="busy || !!frozen" @change="choose">
        <small>支持 .xls 和 .xlsx，单次 5 MiB 以内、最多 1,000 行。</small>
      </label>
      <label v-if="regions.length > 1" class="semi-import-file">选择工作表及放产计划区域
        <select v-model="selectedRegion" aria-label="放产计划区域" :disabled="busy || !!frozen"><option value="">请选择工作表与区域</option><option v-for="region in regions" :key="regionKey(region)" :value="regionKey(region)">{{ regionText(region) }}</option></select>
        <small>按选定区域只登记计划。原表实收、欠数及结存只作参考，不入库存。</small>
      </label>
      <div class="semi-import-defaults">
        <label>默认放产来源单号<Input v-model="defaults.source_no" aria-label="默认放产来源单号" maxlength="128" :disabled="busy || !!frozen" /></label>
        <label>默认放产日期<Input v-model="defaults.business_date" aria-label="默认放产日期" type="date" :disabled="busy || !!frozen" /></label>
        <label>默认加工状态<Input v-model="defaults.process_state" aria-label="默认加工状态" maxlength="64" :list="statesId" :disabled="busy || !!frozen" /></label>
        <label>默认单位<Input v-model="defaults.unit" aria-label="默认单位" maxlength="32" :list="unitsId" :disabled="busy || !!frozen" /></label>
        <datalist :id="statesId"><option v-for="state in states" :key="state" :value="state" /></datalist>
        <datalist :id="unitsId"><option v-for="unit in units" :key="unit.id" :value="unit.name" /></datalist>
      </div>
      <div class="semi-import-actions"><span>表内空白时使用默认资料。</span>
        <Button type="submit" :variant="preview ? 'outline' : 'default'" :disabled="!file || busy || !!frozen">预览核对</Button>
      </div>
    </form>
    <section v-if="preview" class="semi-import-results" aria-label="放产预览">
      <div class="warehouse-table-heading">
        <div><h3>{{ safe(preview.filename) }}</h3>
          <p>{{ preview.region ? regionText(preview.region) : safe(preview.sheet) }} · 新增 {{ preview.new_count }} · 跳过 {{ preview.skip_count }} · 报错 {{ preview.error_count }}</p>
        </div>
        <Button :disabled="busy || !!preview.error_count || !preview.rows.length" @click="confirmImport">
          {{ busy ? '正在处理…' : frozen ? '用原内容重试' : '确认导入' }}
        </Button>
      </div>
      <p v-if="!preview.rows.length" class="fabric-message" role="status">{{ preview.requires_selection ? '请选择明确计划区域后再预览。' : '工作表没有可核对的放产明细。' }}</p>
      <div v-else class="semi-import-scroll">
        <table class="warehouse-records-table">
          <thead><tr><th scope="col">原表行</th><th scope="col">来源与明细</th><th scope="col">生产单 / 产品</th><th scope="col">计划与日期</th><th scope="col">核对结果</th></tr></thead>
          <tbody>
            <tr v-for="row in preview.rows" :key="row.row_number">
              <td>{{ row.row_number }}</td>
              <td>{{ safe(row.data.source_no) }}<small>{{ safe(row.data.source_line) }}</small></td>
              <td>{{ safe(row.data.production_no) }} · {{ safe(row.data.item_code) }} {{ safe(row.data.item_name) }}
                <small>{{ [row.data.part, row.data.label_code, row.data.style_no, row.data.contract_no, row.data.source_department, row.data.processor_name].filter(Boolean).map(safe).join(' · ') }}</small>
              </td>
              <td>{{ safe(row.data.process_state) }} · {{ safe(row.data.quantity) }} {{ safe(row.data.unit) }}
                <small>{{ safe(row.data.business_date) }}<template v-if="row.data.due_date"> · 应收 {{ row.data.due_date }}</template></small>
                <small v-if="Object.keys(row.references).length">原表参考 {{ Object.entries(row.references).map(([key, val]) => key + ' ' + safe(val)).join(' · ') }}</small>
              </td>
              <td><strong :class="{ 'fabric-row-error': row.errors.length }">{{ labels[row.action] }}</strong>
                <small v-for="(reason, index) in row.errors" :key="index">{{ safe(reason) }}</small>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>
    <section class="semi-import-results" aria-label="历史导入批次">
      <div class="warehouse-table-heading"><div><h3>历史导入批次</h3></div></div>
      <p v-if="loading" class="fabric-message" role="status">正在读取导入历史…</p>
      <p v-else-if="history && !history.batches.length" class="fabric-message">暂无导入批次。</p>
      <div v-else-if="history?.batches.length" class="semi-import-scroll">
        <table class="warehouse-records-table">
          <thead><tr><th scope="col">文件 / 工作表</th><th scope="col">导入时间 / 经办人</th><th scope="col">放产计划</th><th scope="col">来源证据</th></tr></thead>
          <tbody>
            <template v-for="batch in history.batches" :key="batch.batch_no">
              <tr>
                <td>{{ safe(batch.filename) }}<small>{{ batch.region ? regionText(batch.region) : safe(batch.sheet) }}</small></td>
                <td>{{ formatBusinessDateTime(batch.imported_at) }}<small>{{ safe(batch.actor_name) }}</small></td>
                <td>新增 {{ batch.new_count }} · 跳过 {{ batch.skip_count }}</td>
                <td><Button variant="outline" size="sm" :aria-expanded="expanded === batch.batch_no" @click="toggleBatch(batch)">
                  {{ expanded === batch.batch_no ? '收起来源' : '查看来源' }}
                </Button></td>
              </tr>
              <tr v-if="expanded === batch.batch_no"><td colspan="4"><ul class="semi-import-evidence">
                <li v-for="row in batch.rows" :key="row.row_number">原表第 {{ row.row_number }} 行 · {{ safe(row.source_no) }} / {{ safe(row.source_line) }} · {{ labels[row.action] }}</li>
              </ul></td></tr>
            </template>
          </tbody>
        </table>
      </div>
    </section>
  </div>
</template>

<style scoped>
.semi-import-form { display: grid; gap: 1rem; padding: 1.25rem 1.5rem; border-block: 1px solid var(--border); background: var(--card); }
.semi-import-file, .semi-import-defaults label { display: grid; gap: .375rem; font-size: .875rem; align-content: start; min-width: 0; }
.semi-import-file input { max-width: 100%; border: 1px solid var(--input); border-radius: .5rem; width: max-content; padding: .5rem; }
.semi-import-file small, .semi-import-actions span, .semi-import-scroll td small { color: var(--muted-foreground); font-size: .8125rem; }
.semi-import-defaults { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 11rem), 1fr)); gap: .75rem; }
.semi-import-actions { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: .75rem; }
.semi-import-results { margin-block: 1rem; }
.semi-import-scroll { overflow-x: auto; }
.semi-import-scroll table { width: 100%; min-width: 43rem; border-collapse: collapse; text-align: left; }
.semi-import-scroll th, .semi-import-scroll td { padding: .75rem 1rem; text-align: left; }
.semi-release-import .semi-import-scroll table.warehouse-records-table > thead > tr > th:last-child { text-align: left; }
.semi-import-scroll th:first-child, .semi-import-scroll td:first-child { padding-inline-start: 1.5rem; }
.semi-import-scroll th { background: var(--muted); color: var(--muted-foreground); font-size: .8125rem; font-weight: 600; white-space: nowrap; }
.semi-import-scroll td { border-bottom: 1px solid var(--border); vertical-align: top; overflow-wrap: anywhere; font-variant-numeric: tabular-nums; }
.semi-import-scroll td small { display: block; margin-top: .25rem; }
.semi-import-evidence { margin: 0; padding-inline-start: 1.25rem; max-height: 20rem; overflow: auto; }
</style>

