<script setup lang="ts">
import { useTemplateRef } from 'vue'
import { FileSpreadsheet, Upload } from '@lucide/vue'
import SemiCatalogField from './SemiCatalogField.vue'
import SemiDecisionDialog from './SemiDecisionDialog.vue'
import { semiVoucher } from './semiPresentation'
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router'
import { isAxiosError } from 'axios'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { formatBusinessDateTime } from '@/lib/dateTime'
import { getApiErrorMessage } from '@/lib/http'
import {
  semiReleaseImportApi as api,
  type ReleaseImportAction,
  type ReleaseImportBatch,
  type ReleaseImportDefaults,
  type ReleaseImportPreview,
  type ReleaseImportRegion,
} from '@/api/semiReleaseImport'
import { warehouseRequestId } from './requestIdentity'

const file = ref<File>()
const picker = ref<HTMLInputElement>()
const defaults = reactive<ReleaseImportDefaults>({ source_no: '', business_date: '', process_state: '', unit: '' })
const preview = ref<ReleaseImportPreview>()
const regions = ref<ReleaseImportRegion[]>([])
const selectedRegion = ref('')
const regionKey = (region: ReleaseImportRegion) => JSON.stringify([region.sheet, region.header_row, region.start_col])
const regionText = (region: ReleaseImportRegion) =>
  `${region.sheet} · 表头第${region.header_row}行 · 第${region.start_col}–${region.end_col}列 · ${region.row_count}条计划`

const history = ref<Awaited<ReturnType<typeof api.history>>>()
const busy = ref(false),
  loading = ref(false),
  message = ref(''),
  error = ref('')
const frozen = ref<FormData>()
const pendingAfterSave = ref(0)
const changeEvidence = ref<Record<number, string>>({})
const expanded = ref('')
const canOperate = computed(() => !!history.value?.can_operate)
const labels: Record<ReleaseImportAction, string> = {
  NEW: '新增计划',
  CHANGE: '计划变更（不改实收）',
  SKIP: '已登记，跳过',
  ERROR: '资料有误',
  CONFLICT: '与原单冲突',
}
let generation = 0
const states = computed(
  () => history.value?.catalog.filter((item) => item.status === 'ACTIVE' && item.kind === 'PROCESS_STATE') ?? [],
)
const units = computed(
  () => history.value?.catalog.filter((item) => item.status === 'ACTIVE' && item.kind === 'UNIT') ?? [],
)
const safe = (text?: string) => semiVoucher(text, '内部编号') || '—'
const usedDefaults = computed(() => Object.values(defaults).filter((v) => v.trim()).length)

function outstanding(batch: ReleaseImportBatch) {
  return batch.unprocessed_count ?? batch.rows?.filter((r) => r.applied === false && r.action !== 'SKIP').length ?? 0
}
function batchMessage(batch: ReleaseImportBatch) {
  const parts = [
    batch.new_count && '新增放产 ' + batch.new_count + ' 条',
    batch.change_count && '变更 ' + batch.change_count + ' 条',
    batch.skip_count && '重复跳过 ' + batch.skip_count + ' 条',
  ].filter(Boolean)
  const left = outstanding(batch)
  if (left) {
    const exceptions = (batch.rows || []).filter((r) => r.action === 'ERROR' || r.action === 'CONFLICT')
    const changes = (batch.rows || []).filter((r) => r.action === 'CHANGE' && r.applied === false)
    const details = [
      exceptions.length ? '异常 ' + exceptions.length + ' 条' : '',
      changes.length ? '待单独确认变更 ' + changes.length + ' 条' : '',
    ].filter(Boolean)
    parts.push('另有 ' + left + ' 条未办理' + (details.length ? '（' + details.join('、') + '）' : ''))
    if (exceptions.length) {
      const first = exceptions[0]!
      return (
        parts.join('，') +
        '。原表第 ' +
        first.row_number +
        ' 行' +
        (first.errors?.[0] ? '，' + safe(first.errors[0]) : '，请核对原表') +
        '。'
      )
    }
  }
  return '导入完成，' + parts.join('，') + '。'
}
function invalidatePreview() {
  preview.value = undefined
  message.value = ''
  pendingAfterSave.value = 0
  changeEvidence.value = {}
  error.value = ''
}
watch([selectedRegion, defaults], invalidatePreview, { flush: 'sync', deep: true })
function replaceFile(next?: File) {
  if (frozen.value || busy.value) return
  const switching = !!file.value
  if (switching) Object.assign(defaults, { source_no: '', business_date: '', process_state: '', unit: '' })
  file.value = next
  regions.value = []
  selectedRegion.value = ''
  invalidatePreview()
  message.value = switching && next ? '文件已更换，已清除上一份文件的默认值和变更依据。' : ''
  if (!next && picker.value) picker.value.value = ''
}
function choose(event: Event) {
  const selected = (event.target as HTMLInputElement).files?.[0]
  if (selected) replaceFile(selected)
}
async function load() {
  const ticket = ++generation
  loading.value = true
  try {
    const value = await api.history()
    if (ticket === generation) history.value = value
  } catch (exception) {
    if (ticket === generation) error.value = getApiErrorMessage(exception)
  } finally {
    if (ticket === generation) loading.value = false
  }
}
onMounted(load)
async function protectLeave() {
  return (
    !busy.value &&
    (!frozen.value ||
      !!(await decisionPrompt.value?.ask(
        '离开放产表导入？',
        '本次导入结果还未确认。离开后请先查导入历史，避免重复提交。',
        '离开并稍后核对',
        '留在此页',
      )))
  )
}
onBeforeRouteLeave(protectLeave)
onBeforeRouteUpdate(protectLeave)
function beforeUnload(event: BeforeUnloadEvent) {
  if (busy.value || frozen.value) {
    event.preventDefault()
    event.returnValue = ''
  }
}
window.addEventListener('beforeunload', beforeUnload)
onBeforeUnmount(() => {
  generation++
  window.removeEventListener('beforeunload', beforeUnload)
})

function form() {
  const body = new FormData()
  if (file.value) body.set('file', file.value)
  body.set('factory_id', 'huakang-c')
  for (const [key, value] of Object.entries(defaults)) body.set(key, value.trim())
  const region = regions.value.find((item) => regionKey(item) === selectedRegion.value)
  if (region) {
    body.set('sheet', region.sheet)
    body.set('header_row', String(region.header_row))
    body.set('start_col', String(region.start_col))
  }
  return body
}
async function download() {
  error.value = ''
  try {
    const href = URL.createObjectURL(await api.template())
    const link = document.createElement('a')
    link.href = href
    link.download = '半成品放产明细模板.xlsx'
    link.click()
    setTimeout(() => URL.revokeObjectURL(href), 1000)
  } catch (exception) {
    error.value = getApiErrorMessage(exception)
  }
}
async function check() {
  if (!file.value || busy.value || frozen.value) return
  if (!/\.xlsx?$/i.test(file.value.name) || file.value.size > 5 * 1024 * 1024) {
    error.value = '请选择不超过 5 MiB 的 .xls 或 .xlsx 文件。'
    return
  }
  changeEvidence.value = {}
  busy.value = true
  error.value = ''
  message.value = ''
  preview.value = undefined
  try {
    const result = await api.preview(form())
    regions.value = result.regions ?? []
    preview.value = result
    if (result.requires_selection) error.value = '发现多个放产计划区域，请选定工作表与区域后重新预览。'
  } catch (exception) {
    error.value = getApiErrorMessage(exception)
  } finally {
    busy.value = false
  }
}
async function confirmImport(phase: 'NEW' | 'CHANGE' = 'NEW', row = 0) {
  if (
    busy.value ||
    !preview.value ||
    preview.value.requires_selection ||
    (!frozen.value && (phase === 'NEW' ? !preview.value.new_count : !changeEvidence.value[row]?.trim()))
  )
    return
  const command = frozen.value ?? form()
  if (!frozen.value) {
    command.set('token', preview.value.token)
    command.set('confirmed', 'true')
    command.set('phase', phase)
    if (phase === 'CHANGE') {
      command.set('selected_row', String(row))
      command.set('evidence', changeEvidence.value[row]!.trim())
    }
    command.set('request_id', warehouseRequestId())
  }
  busy.value = true
  error.value = ''
  message.value = ''
  try {
    const batch = await api.apply(command)
    frozen.value = undefined
    changeEvidence.value = {}
    // Keep the same upload and region; remaining change/error rows stay visible.
    pendingAfterSave.value = outstanding(batch)
    message.value = batchMessage(batch)
    await load()
    try {
      const refreshed = await api.preview(form())
      regions.value = refreshed.regions ?? []
      preview.value = refreshed
    } catch {
      preview.value = undefined
      error.value = '已保存。请重新预览本文件核对剩余行。'
    }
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
  } finally {
    busy.value = false
  }
}
function toggleBatch(batch: ReleaseImportBatch) {
  expanded.value = expanded.value === batch.batch_no ? '' : batch.batch_no
}
const decisionPrompt = useTemplateRef<InstanceType<typeof SemiDecisionDialog>>('decisionPrompt')
</script>

<template>
  <div class="semi-release-import warehouse-operations-live">
    <SemiDecisionDialog ref="decisionPrompt" />
    <div class="warehouse-table-heading">
      <div>
        <h2>放产表导入</h2>
        <p v-if="canOperate">只登记放产计划。实际收货请到放产追货办理。</p>
      </div>
      <div class="warehouse-heading-actions">
        <Button variant="outline" :disabled="loading || busy" @click="load">刷新</Button>
        <Button v-if="canOperate" variant="outline" @click="download">下载标准模板</Button>
      </div>
    </div>
    <p v-if="error" class="fabric-row-error mx-6 my-3" role="alert">{{ safe(error) }}</p>
    <p
      v-if="message"
      class="fabric-message import-feedback"
      :class="{ 'has-unfinished': pendingAfterSave > 0 }"
      role="status"
    >
      {{ message }}
    </p>
    <form v-if="canOperate" class="semi-import-form" @submit.prevent="check">
      <div class="semi-import-pick">
        <FileSpreadsheet :size="26" aria-hidden="true" />
        <div class="semi-file-info">
          <strong class="semi-release-file-name" aria-live="polite">{{
            file ? '已选：' + file.name : '尚未选择文件'
          }}</strong>
          <small>支持 .xls 和 .xlsx，单次最多 5 MiB、1,000 行。</small>
        </div>
        <div class="semi-import-actions">
          <Button v-if="file" type="button" variant="ghost" :disabled="busy || !!frozen" @click="replaceFile()"
            >清除文件</Button
          >
          <label class="semi-release-file-picker"
            ><span class="semi-release-file-button"
              ><Upload :size="15" aria-hidden="true" />{{ file ? '更换文件' : '选择 Excel 文件' }}</span
            >
            <input
              ref="picker"
              type="file"
              aria-label="放产文件"
              accept=".xlsx,.xls"
              :disabled="busy || !!frozen"
              @change="choose"
              @click="($event.target as HTMLInputElement).value = ''"
            />
          </label>
          <Button type="submit" :variant="preview ? 'outline' : 'default'" :disabled="!file || busy || !!frozen"
            >预览核对</Button
          >
        </div>
      </div>
      <label v-if="regions.length > 1" class="semi-import-file"
        >选择工作表及放产计划区域
        <select v-model="selectedRegion" aria-label="放产计划区域" :disabled="busy || !!frozen">
          <option value="">请选择工作表与区域</option>
          <option v-for="region in regions" :key="regionKey(region)" :value="regionKey(region)">
            {{ regionText(region) }}
          </option>
        </select>
        <small>按选定区域只登记计划。原表实收、欠数及结存只作参考，不入库存。</small>
      </label>
      <details class="semi-import-optional">
        <summary>表内缺资料时填写默认值{{ usedDefaults ? '（已填 ' + usedDefaults + ' 项）' : '（选填）' }}</summary>
        <div class="semi-import-defaults">
          <label
            >默认放产来源单号<Input
              v-model="defaults.source_no"
              aria-label="默认放产来源单号"
              maxlength="128"
              :disabled="busy || !!frozen"
          /></label>
          <label
            >默认放产日期<Input
              v-model="defaults.business_date"
              aria-label="默认放产日期"
              type="date"
              :disabled="busy || !!frozen"
          /></label>
          <label
            >默认加工状态<SemiCatalogField
              v-model="defaults.process_state"
              label="默认加工状态"
              :records="states"
              :max-length="64"
              allow-paper
              :disabled="busy || !!frozen"
          /></label>
          <label
            >默认单位<SemiCatalogField
              v-model="defaults.unit"
              label="默认单位"
              :records="units"
              :allow-paper="!units.length"
              ledger
              :max-length="32"
              :disabled="busy || !!frozen"
          /></label>
        </div>
      </details>
    </form>
    <section v-if="preview" class="semi-import-results" aria-label="放产预览">
      <div class="warehouse-table-heading">
        <div>
          <h3>{{ message ? '保存后核对' : '导入预览' }}</h3>
          <p>
            {{ preview.region ? regionText(preview.region) : safe(preview.sheet) }} · 新增 {{ preview.new_count }} ·
            跳过 {{ preview.skip_count }} · 变更 {{ preview.change_count || 0 }} · 报错 {{ preview.error_count }}
          </p>
        </div>
        <Button
          :disabled="busy || (!frozen && (!preview.new_count || !!preview.requires_selection))"
          @click="confirmImport()"
        >
          {{ busy ? '正在处理…' : frozen ? '用原内容重试' : preview.new_count ? '确认导入' : '无新增可导入' }}
        </Button>
      </div>
      <p v-if="!preview.rows.length" class="fabric-message" role="status">
        {{ preview.requires_selection ? '请选择明确计划区域后再预览。' : '工作表没有可核对的放产明细。' }}
      </p>
      <div v-else class="semi-import-scroll">
        <p v-if="preview.change_count || preview.error_count" class="fabric-message semi-import-notice">
          <span v-if="preview.new_count">仅导入 {{ preview.new_count }} 条新增计划。</span>
          <span v-if="preview.change_count">请逐行核对上游已批准的变更。仅收到新版表时先保留原计划。</span>
          <span v-if="preview.error_count">异常行保留在原表，修正后可重新导入。</span>
        </p>
        <table class="warehouse-records-table">
          <thead>
            <tr>
              <th scope="col">原表行</th>
              <th scope="col">来源与明细</th>
              <th scope="col">生产单 / 产品</th>
              <th scope="col">计划与日期</th>
              <th scope="col">核对结果</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in preview.rows" :key="row.row_number">
              <td data-label="原表行">{{ row.row_number }}</td>
              <td data-label="来源与明细">
                {{ safe(row.data.source_no) }}<small>{{ safe(row.data.source_line) }}</small>
              </td>
              <td data-label="生产单 / 产品">
                {{ safe(row.data.production_no) }} · {{ safe(row.data.item_code) }} {{ safe(row.data.item_name) }}
                <small>{{
                  [
                    row.data.part,
                    row.data.label_code,
                    row.data.style_no,
                    row.data.contract_no,
                    row.data.source_department,
                    row.data.processor_name,
                  ]
                    .filter(Boolean)
                    .map(safe)
                    .join(' · ')
                }}</small>
              </td>
              <td data-label="计划与日期">
                {{ safe(row.data.process_state) }} · {{ safe(row.data.quantity) }} {{ safe(row.data.unit) }}
                <small
                  >{{ safe(row.data.business_date)
                  }}<template v-if="row.data.due_date"> · 应收 {{ row.data.due_date }}</template></small
                >
                <small v-if="Object.keys(row.references).length"
                  >原表参考
                  {{
                    Object.entries(row.references)
                      .map(([key, val]) => key + ' ' + safe(val))
                      .join(' · ')
                  }}</small
                >
              </td>
              <td data-label="核对结果">
                <strong :class="{ 'fabric-row-error': row.errors.length }">{{ labels[row.action] }}</strong>
                <small v-if="row.before_quantity"
                  >原计划 {{ row.before_quantity }} → {{ row.data.quantity }} · 累计实收 {{ row.received }}。{{
                    row.notice
                  }}</small
                >
                <div v-if="row.action === 'CHANGE'">
                  <label
                    >正式变更依据<Input
                      v-model="changeEvidence[row.row_number]"
                      :disabled="busy || !!frozen"
                      maxlength="255" /></label
                  ><Button
                    size="sm"
                    :disabled="busy || !!frozen || !changeEvidence[row.row_number]?.trim()"
                    :variant="Number(row.data.quantity) === 0 ? 'destructive' : 'default'"
                    @click="confirmImport('CHANGE', row.row_number)"
                    >{{ Number(row.data.quantity) === 0 ? '确认该行正式撤回' : '仅确认该行变更' }}</Button
                  >
                </div>
                <small v-for="(reason, index) in row.errors" :key="index">{{ safe(reason) }}</small>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>
    <section class="semi-import-results" aria-label="历史导入批次">
      <div class="warehouse-table-heading">
        <div>
          <h3>历史导入批次</h3>
          <span v-if="history?.batches.length" class="semi-catalog-count">共 {{ history.batches.length }} 批</span>
        </div>
      </div>
      <p v-if="loading" class="fabric-message" role="status">正在读取导入历史…</p>
      <p v-else-if="history && !history.batches.length" class="semi-import-empty">暂无导入批次。</p>
      <div v-else-if="history?.batches.length" class="semi-import-scroll">
        <table class="warehouse-records-table">
          <thead>
            <tr>
              <th scope="col">文件 / 工作表</th>
              <th scope="col">导入时间 / 经办人</th>
              <th scope="col">放产计划</th>
              <th scope="col">来源证据</th>
            </tr>
          </thead>
          <tbody>
            <template v-for="batch in history.batches" :key="batch.batch_no">
              <tr>
                <td data-label="文件 / 工作表">
                  {{ safe(batch.filename)
                  }}<small>{{ batch.region ? regionText(batch.region) : safe(batch.sheet) }}</small>
                </td>
                <td data-label="导入时间 / 经办人">
                  {{ formatBusinessDateTime(batch.imported_at) }}<small>{{ safe(batch.actor_name) }}</small>
                </td>
                <td data-label="放产计划">
                  新增 {{ batch.new_count }} · 跳过 {{ batch.skip_count }} · 变更 {{ batch.change_count || 0
                  }}<small v-if="outstanding(batch)" class="has-unfinished"
                    >本批未办理 {{ outstanding(batch) }} 条</small
                  >
                </td>
                <td class="import-source">
                  <Button
                    variant="outline"
                    size="sm"
                    :aria-expanded="expanded === batch.batch_no"
                    @click="toggleBatch(batch)"
                  >
                    {{ expanded === batch.batch_no ? '收起来源' : '查看来源' }}
                  </Button>
                </td>
              </tr>
              <tr v-if="expanded === batch.batch_no">
                <td colspan="4">
                  <ul class="semi-import-evidence">
                    <li v-for="row in batch.rows" :key="row.row_number">
                      原表第 {{ row.row_number }} 行 · {{ safe(row.source_no) }} / {{ safe(row.source_line) }} ·
                      {{ labels[row.action] }}{{ row.applied === false && row.action !== 'SKIP' ? '（未办理）' : '' }}
                      {{ row.errors?.join('；') }}
                    </li>
                  </ul>
                </td>
              </tr>
            </template>
          </tbody>
        </table>
      </div>
    </section>
  </div>
</template>

<style scoped>
.import-feedback {
  margin: 10px var(--semi-gutter);
  border-inline-start: 3px solid var(--primary);
  background: var(--accent);
  padding: 10px 14px;
  overflow-wrap: anywhere;
}
.import-feedback.has-unfinished {
  background: #fffaeb;
  border-color: #d97706;
}
.semi-import-results .has-unfinished,
.import-feedback.has-unfinished {
  color: #92400e;
}
.semi-import-notice {
  margin: 0;
  padding: 0 var(--semi-gutter) 12px;
}

.semi-import-form {
  display: grid;
  gap: 10px;
  padding: 16px var(--semi-gutter, 20px) 10px;
  border-block: 1px solid var(--border);
  background: var(--semi-filter-bg, var(--muted));
}
.semi-import-file,
.semi-import-defaults label {
  display: grid;
  gap: 0.375rem;
  font-size: 0.875rem;
  align-content: start;
  min-width: 0;
}
.semi-import-pick {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  min-width: 0;
}
.semi-import-pick > svg {
  color: var(--primary);
  flex: none;
}
.semi-import-pick .semi-file-info {
  flex: 1 1 200px;
  min-width: 0;
  display: grid;
  gap: 3px;
  overflow-wrap: anywhere;
}
.semi-file-info small {
  font-size: 13px;
  color: var(--muted-foreground);
}
.semi-import-file select {
  min-width: 0;
  padding: 7px 10px;
  border: 1px solid var(--border);
  border-radius: 6px;
  background: var(--card);
}
.semi-import-form .semi-import-optional {
  margin: 0;
  font-size: 13px;
}
.semi-import-form .semi-import-defaults {
  margin-block: 6px;
}
.semi-import-empty {
  font-size: 14px;
  color: var(--muted-foreground);
  padding: 22px var(--semi-gutter, 20px) 36px;
  text-align: center;
}
.semi-import-results h3 {
  font-size: 16px;
  font-weight: 600;
  overflow-wrap: anywhere;
}
.semi-import-file small,
.semi-import-actions span,
.semi-import-scroll td small {
  color: var(--muted-foreground);
  font-size: 0.8125rem;
}
.semi-import-defaults {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 11rem), 1fr));
  gap: 0.75rem;
}
.semi-import-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  margin-left: auto;
}
.semi-import-results {
  margin: 0;
  min-width: 0;
}
.semi-import-scroll {
  overflow-x: auto;
}
.semi-import-scroll table {
  width: 100%;
  min-width: 43rem;
  border-collapse: collapse;
  text-align: left;
}
.semi-import-scroll th,
.semi-import-scroll td {
  padding: 0.75rem 1rem;
  text-align: left;
}
.semi-release-import .semi-import-scroll table.warehouse-records-table > thead > tr > th:last-child {
  text-align: left;
}
.semi-import-scroll th:first-child,
.semi-import-scroll td:first-child {
  padding-inline-start: 1.5rem;
}
.semi-import-scroll th {
  background: var(--muted);
  color: var(--muted-foreground);
  font-size: 0.8125rem;
  font-weight: 600;
  white-space: nowrap;
}
.semi-import-scroll td {
  border-bottom: 1px solid var(--border);
  vertical-align: top;
  overflow-wrap: anywhere;
  font-variant-numeric: tabular-nums;
}
.semi-import-scroll td small {
  display: block;
  margin-top: 0.25rem;
}
.semi-import-evidence {
  margin: 0;
  padding-inline-start: 1.25rem;
  max-height: 20rem;
  overflow: auto;
}

.semi-release-file-picker {
  display: inline-flex;
  position: relative;
  width: fit-content;
  max-width: 100%;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--card);
}
.semi-release-file-button {
  padding: 6px 12px;
  min-height: 34px;
  display: inline-flex;
  align-items: center;
  gap: 7px;
  cursor: pointer;
  color: var(--foreground);
}
.semi-release-file-picker input[type='file'] {
  position: absolute;
  inset: 0;
  opacity: 0;
  width: 100%;
  height: 100%;
  cursor: pointer;
  padding: 0;
  border: 0;
}
.semi-release-file-picker:focus-within {
  outline: 2px solid var(--ring);
  outline-offset: 2px;
}
.semi-release-file-picker:has(input:disabled) {
  opacity: 0.5;
  cursor: not-allowed;
}
.semi-release-file-name {
  overflow-wrap: anywhere;
  font-size: 14px;
  font-weight: 600;
}
.semi-release-file-picker:hover {
  background: var(--accent);
}

@media (max-width: 760px) {
  .semi-import-results .semi-import-scroll table {
    min-width: 0;
    width: 100%;
  }
  .semi-import-results .semi-import-scroll table td {
    border: 0;
    padding: 0;
    text-align: left;
  }
  .semi-import-results .semi-import-scroll table td:is(:first-child, [data-label='放产计划']) {
    grid-column: 1 / -1;
  }
  .semi-import-results .semi-import-scroll table td.import-source {
    text-align: right;
  }
  .semi-import-results .semi-import-scroll table td[data-label='原表行'] {
    grid-column: auto;
  }
  .semi-import-results .semi-import-scroll table td[data-label='核对结果'] {
    border-top: 1px solid var(--border);
    padding-top: 8px;
  }
  .semi-import-results .semi-import-scroll small {
    margin-top: 2px;
  }
  .semi-import-results .semi-import-scroll table td[data-label='核对结果'] label {
    display: grid;
    gap: 5px;
    margin: 7px 0;
  }
  .semi-import-actions {
    max-width: 100%;
  }
}
</style>
