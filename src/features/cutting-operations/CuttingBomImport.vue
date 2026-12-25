<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, useId, watch } from 'vue'
import { openStyle, selectionOf, uncovered, type EditableStyle } from './kingdeeEditor'
import { Button } from '@/components/ui/button'
import { errorMessage, type MasterRecord } from './api'
import { bomImportApi, type BomImportCommand, type BomImportResult, type BomPreview } from './bomImportApi'
import { CUTTING_FACTORY } from './navigation'
import CuttingKingdeePreview from './CuttingKingdeePreview.vue'
import type { KingdeeCommand, KingdeePreview, KingdeeResult } from './bomImportApi'

const emit = defineEmits<{ imported: [record: MasterRecord]; batchImported: [] }>()
const kingdee = ref(false)
const batch = ref<KingdeePreview>()
const styles = ref<EditableStyle[]>([])
const editing = ref(false)
const selection = computed(() => selectionOf(styles.value))
const selectedCount = computed(() => styles.value.filter(s => s.chosen).length)
const incomplete = computed(() => styles.value.some(s => s.chosen && uncovered(s).length))
const verified = ref('')
const originalSelection = ref('')
const review = computed(() => verified.value === selection.value ? batch.value : undefined)
const batchResult = ref<KingdeeResult>()
const createMaterials = ref(false)
const id = `cutting-bom-${useId()}`
const open = ref(false)
const file = ref<File>()
const fileInput = ref<HTMLInputElement>()
const preview = ref<BomPreview>()
const result = ref<BomImportResult>()
const reason = ref('')
const acknowledged = ref(false)
const error = ref('')
const busy = ref(false)
const pending = ref<{ file: File; command: BomImportCommand | KingdeeCommand }>()
const uncertain = ref(false)
const unsettled = computed(() => busy.value || !!pending.value)
watch(selection, () => {
  verified.value = ''
  acknowledged.value = createMaterials.value = false
  error.value = ''
})
async function verifySelection() {
  if (!file.value || !batch.value || unsettled.value || editing.value || incomplete.value || !selectedCount.value) return
  busy.value = true
  error.value = ''
  acknowledged.value = createMaterials.value = false
  verified.value = ''
  try {
    const response = await bomImportApi.previewKingdee(file.value, selection.value)
    if (!alive) return
    if (response.file_sha256 !== batch.value.file_sha256 ||
        response.styles.map(s => s.code).join('|') !== styles.value.filter(s => s.chosen).map(s => s.source.code).join('|')) {
      error.value = '文件或所选款式已变化，请重新读取原表。'
      return
    }
    batch.value = response
    verified.value = selection.value
    originalSelection.value = ''
  } catch (e) {
    if (alive) error.value = errorMessage(e)
  } finally { busy.value = false }
}
const canConfirm = computed(() => !!(acknowledged.value && reason.value.trim() && (kingdee.value
  ? !editing.value && selectedCount.value && !incomplete.value && review.value?.fingerprint &&
    (!review.value.missing.length || createMaterials.value)
  : preview.value?.candidate && preview.value.fingerprint)))
let alive = true
// Refreshing the parent list can unmount the importer if access/list fails.
let refreshOnClose = false

function discard() {
  if (unsettled.value) {
    error.value = '请先等待读取完成或核对原导入结果。'
    return false
  }
  return !file.value || window.confirm('有尚未导入的 BOM，确定放弃本次预览？')
}
defineExpose({ discard, unsettled })
function beforeUnload(event: BeforeUnloadEvent) {
  if (file.value || unsettled.value) event.preventDefault()
}
onMounted(() => window.addEventListener('beforeunload', beforeUnload))
onBeforeUnmount(() => {
  alive = false
  window.removeEventListener('beforeunload', beforeUnload)
})

function invalidatePreview() {
  preview.value = undefined
  batch.value = undefined
  styles.value = []
  editing.value = false
  verified.value = originalSelection.value = ''
  createMaterials.value = false
  acknowledged.value = false
}
async function start(isKingdee: boolean) {
  kingdee.value = isKingdee
  result.value = undefined
  batchResult.value = undefined
  open.value = true
  await nextTick()
  fileInput.value?.focus()
}
function choose(event: Event) {
  if (batch.value && !discard()) {
    ;(event.target as HTMLInputElement).value = ''
    return
  }
  file.value = (event.target as HTMLInputElement).files?.[0]
  error.value = ''
  result.value = undefined
  batchResult.value = undefined
  reason.value = ''
  invalidatePreview()
  if (file.value && (!file.value.name.toLowerCase().endsWith('.xlsx') || file.value.size > 5 * 1024 * 1024)) {
    file.value = undefined
    error.value = '请选择不超过 5 MB 的 .xlsx 文件。'
  }
}
function close() {
  if (!discard()) return
  open.value = false
  file.value = undefined
  reason.value = ''
  error.value = ''
  invalidatePreview()
  if (refreshOnClose) {
    refreshOnClose = false
    emit('batchImported')
  }
}
async function download() {
  busy.value = true
  error.value = ''
  try {
    const blob = await bomImportApi.template()
    if (!alive) return
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = '工程BOM导入模板.xlsx'
    link.click()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  } catch (e) {
    if (alive) error.value = errorMessage(e)
  } finally { busy.value = false }
}
async function read() {
  if (!file.value || unsettled.value || (batch.value && !discard())) return
  busy.value = true
  error.value = ''
  invalidatePreview()
  try {
    if (kingdee.value) {
      const response = await bomImportApi.previewKingdee(file.value)
      if (!alive) return
      if (!response.styles.every(s => Array.isArray(s.lines))) {
        error.value = '当前服务尚未启用逐行编辑，请刷新或联系管理员更新服务。'
        return
      }
      styles.value = response.styles.map(openStyle)
      await nextTick()
      batch.value = response
      originalSelection.value = selection.value
      if (!response.styles.some(s => s.exists)) verified.value = selection.value
      else error.value = '同编码 BOM 已存在，已取消勾选。可校验剩余款式。'
    } else {
      const response = await bomImportApi.preview(file.value)
      if (alive) preview.value = response
    }
  } catch (e) {
    if (alive) error.value = errorMessage(e)
  } finally { busy.value = false }
}
function complete(response: BomImportResult | KingdeeResult) {
  pending.value = undefined
  uncertain.value = false
  busy.value = false
  if ('codes' in response && styles.value.some(s => !s.source.exists && !response.codes.includes(s.source.code))) {
    batchResult.value = response
    styles.value = styles.value.filter(s => !response.codes.includes(s.source.code))
    verified.value = originalSelection.value = ''
    reason.value = ''
    acknowledged.value = createMaterials.value = false
    refreshOnClose = true
    return
  }
  file.value = undefined
  reason.value = ''
  invalidatePreview()
  if (fileInput.value) fileInput.value.value = ''
  if ('codes' in response) {
    batchResult.value = response
    refreshOnClose = false
    open.value = false
    emit('batchImported')
  } else {
    result.value = response
    emit('imported', response.record)
  }
}
async function confirmDraft() {
  if (busy.value) return
  if (!pending.value) {
    const current = batch.value ?? preview.value
    if (!canConfirm.value || !file.value || !current?.fingerprint) return
    const command: BomImportCommand = { factory_id: CUTTING_FACTORY, operation_id: crypto.randomUUID(),
      expected_version: preview.value?.candidate?.expected_version ?? 0, reason: reason.value.trim(), fingerprint: current.fingerprint,
      file_name: current.file_name, file_sha256: current.file_sha256 }
    pending.value = { file: file.value, command: kingdee.value ? { ...command, create_materials: createMaterials.value,
      ...(originalSelection.value === selection.value ? {} : { selection: selection.value }) } : command }
  }
  busy.value = true
  error.value = ''
  try {
    const { file: original, command } = pending.value
    const response = 'create_materials' in command
      ? await bomImportApi.confirmKingdee(original, command)
      : await bomImportApi.confirm(original, command)
    if (alive) complete(response)
  } catch (e) {
    if (!alive) return
    const status = (e as { response?: { status?: number } }).response?.status
    error.value = errorMessage(e)
    if (uncertain.value || !status || status >= 500 || status === 408 || status === 401) {
      uncertain.value = true
      error.value += ' 结果尚未确认，请重试或核对原操作。'
    } else {
      pending.value = undefined
      if (kingdee.value) verified.value = ''
      else invalidatePreview()
      error.value += ' 请重新校验并确认。'
    }
  } finally { busy.value = false }
}
async function recover() {
  if (!pending.value || busy.value) return
  busy.value = true
  error.value = ''
  try {
    const { command } = pending.value
    const response = 'create_materials' in command
      ? await bomImportApi.recoverKingdee(command) : await bomImportApi.recover(command)
    if (!alive) return
    if (response.state === 'committed') complete(response.result)
    else {
      pending.value = undefined
      uncertain.value = false
      if (kingdee.value) verified.value = ''
      else invalidatePreview()
      error.value = '原导入未执行并已终止，请重新校验。'
    }
  } catch (e) {
    if (alive) error.value = errorMessage(e)
  } finally { busy.value = false }
}
</script>

<template>
  <section aria-label="工程 BOM Excel 导入">
      <div v-if="!open" class="cutting-master-actions">
        <Button @click="start(true)">批量导入金蝶 BOM</Button>
        <Button variant="outline" @click="start(false)">导入工程 BOM</Button>
      </div>
      <Button v-else variant="outline" :disabled="unsettled" @click="close">收起导入</Button>
    <div v-if="open" class="bom-import-body">
      <p v-if="kingdee">上传金蝶五／六列简表或十三列层级表。工作表名作为货号，每个 04-08 成品单独建款。预览不会写入系统。</p>
      <template v-else>
        <p>每个文件填写一张 BOM，保留「产品与版本」「裁片组成」「物料用量」三张表。多个适用部件编码用逗号分隔，裁剪必需填“是”或“否”。</p>
        <div class="cutting-master-actions"><Button variant="outline" :disabled="unsettled" @click="download">下载 BOM 模板</Button></div>
      </template>
      <div class="cutting-master-toolbar">
        <label :for="`${id}-file`">{{ kingdee ? '金蝶 BOM 原表' : '工程 BOM 文件' }}<input :id="`${id}-file`" ref="fileInput" type="file" name="cutting_bom_file" accept=".xlsx" :disabled="unsettled" @change="choose" /></label>
        <Button :disabled="!file || unsettled" @click="read">预览并校验</Button>
      </div>
      <p v-if="busy" role="status">正在处理，请稍候。</p>
      <p v-if="error" role="alert" class="cutting-error">{{ error }}</p>
      <div v-if="preview?.issues.length" role="alert" class="cutting-error">
        <h3>校验未通过，请修正文件后重新预览</h3>
        <ul><li v-for="(issue, index) in preview.issues" :key="index">{{ issue.sheet }}{{ issue.row ? ` · 第 ${issue.row} 行` : '' }}：{{ issue.message }}</li></ul>
      </div>
      <template v-if="preview?.candidate">
        <p role="status">校验通过 · {{ preview.candidate.existing_id ? `从系统 V${preview.candidate.expected_version} 生成修订草稿` : '新增 BOM 草稿' }}</p>
        <p>{{ preview.candidate.code }} · {{ preview.candidate.data.item_no }} · {{ preview.candidate.data.name }} · {{ preview.candidate.data.style }} / {{ preview.candidate.data.color }} · 工程来源 {{ preview.candidate.data.source_reference }}</p>
        <div class="cutting-table-scroll" role="region" aria-label="裁片组成预览，可横向滚动" tabindex="0">
          <table><caption>裁片组成</caption><thead><tr><th>部件编码</th><th>部件名称</th><th>每套裁片数</th></tr></thead>
            <tbody><tr v-for="part in preview.candidate.data.parts" :key="part.code"><td>{{ part.code }}</td><td>{{ part.name }}</td><td>{{ part.pieces_per_set }}</td></tr></tbody>
          </table>
        </div>
        <div class="cutting-table-scroll" role="region" aria-label="物料用量预览，可横向滚动" tabindex="0">
          <table><caption>物料用量与匹配版本</caption><thead><tr><th>行号</th><th>物料与版本</th><th>适用部件</th><th>每套净用量</th><th>阶段／必需</th><th>备注</th></tr></thead>
            <tbody><tr v-for="row in preview.candidate.material_rows" :key="row.row"><td>{{ row.row }}</td><td>{{ row.material_code }} · {{ row.material_name }} · V{{ row.material_version }}</td><td>{{ row.part_codes.join('、') }}</td><td>{{ row.quantity_per_set }} {{ row.unit }}</td><td>{{ row.stage }}／{{ row.required_for_cutting ? '是' : '否' }}</td><td>{{ row.note || '—' }}</td></tr></tbody>
          </table>
        </div>
      </template>
      <template v-if="batch && styles.length">
        <p v-if="batchResult" role="status">上次已保存 {{ batchResult.codes.length }} 款草稿。请继续勾选并校验剩余款式，完成或收起导入后刷新列表。</p>
        <CuttingKingdeePreview :styles="styles" :locked="unsettled" @editing="editing = $event" />
        <div class="cutting-master-actions">
          <Button v-if="!review?.fingerprint" :disabled="unsettled || editing || !selectedCount || incomplete" @click="verifySelection">校验所选 {{ selectedCount }} 款</Button>
          <span v-if="!selectedCount">请勾选要生成草稿的款式。</span>
          <span v-else-if="incomplete">所选款中有裁片缺少用料，请补齐或取消勾选该款。</span>
          <span v-else-if="review?.fingerprint" role="status">校验通过 · {{ selectedCount }} 款 · {{ Object.keys(review.materials).length }} 种裁床物料</span>
        </div>
        <ul v-if="review?.errors.length" class="cutting-error" role="alert"><li v-for="msg in review.errors" :key="msg">{{ msg }}</li></ul>
        <details v-if="review?.missing.length">
          <summary>待新增裁床物料（{{ review.missing.length }}）</summary>
          <ul><li v-for="m in review.missing" :key="m.code">{{ m.code }} · {{ m.name }}（{{ m.unit }}）</li></ul>
        </details>
        <details v-if="review?.fingerprint">
          <summary>核对所选款式的裁床用量及物料版本</summary>
          <section v-for="s in review.styles" :key="s.code">
            <strong>{{ s.name }} · {{ s.code }}</strong>
            <ul><li v-for="m in s.materials" :key="m.code">{{ m.code }} · {{ review.materials[m.code]?.name }} · {{ review.materials[m.code]?.version ? 'V' + review.materials[m.code]?.version : '待新增' }} · {{ m.total }} {{ m.unit }}／套 · {{ m.rows.map(n => n || '新增').join('、') }}</li></ul>
          </section>
        </details>
      </template>
        <form v-if="preview?.candidate || review?.fingerprint" class="cutting-master-form" @submit.prevent="confirmDraft">
          <label :for="`${id}-reason`">导入依据<input :id="`${id}-reason`" v-model="reason" name="cutting_bom_import_reason" maxlength="500" required :disabled="unsettled" /></label>
          <label v-if="batch?.missing.length" class="cutting-master-checkbox"><input v-model="createMaterials" type="checkbox" :disabled="unsettled" />同时新增 {{ batch.missing.length }} 种有效裁床物料，不创建仓库库存</label>
          <label class="cutting-master-checkbox"><input v-model="acknowledged" type="checkbox" :disabled="unsettled || editing" />{{ batch ? '已核对所选款、物料调整和每套用量，仅生成草稿' : '已核对裁片、物料版本及用量，本次保存为草稿' }}</label>
          <div v-if="!pending" class="cutting-master-actions"><Button type="submit" :disabled="!canConfirm || busy">{{ batch ? `确认生成 ${batch.styles.length} 款草稿` : '确认生成 BOM 草稿' }}</Button></div>
        </form>
      <div v-if="pending" class="cutting-master-actions">
        <Button :disabled="busy" @click="confirmDraft">重试原导入</Button><Button variant="outline" :disabled="busy" @click="recover">核对原导入结果</Button>
        <a href="/login" target="_blank" rel="noopener noreferrer">在新标签页重新登录</a>
      </div>
    </div>
    <p v-if="result" role="status" class="cutting-notice">已生成 BOM 草稿 {{ result.record.code }} V{{ result.record.version }}。工程核对后，可在 BOM 列表单独发布。</p>
    <p v-if="batchResult && !open" role="status" class="cutting-notice">已生成 {{ batchResult.codes.length }} 款金蝶 BOM 草稿，新增 {{ batchResult.created_materials }} 种裁床物料。请在下方按成品编码核对并逐款发布，再到生产工作台导入业务排期。</p>
  </section>
</template>

<style scoped>
.bom-import-body { display: grid; gap: 14px; min-width: 0; overflow-wrap: anywhere; }
.bom-import-body input[type=file] { max-width: 100%; }
.bom-import-body label { min-width: 0; max-width: 100%; }
.bom-import-body form { display:grid; gap:12px; }
.bom-import-body td { padding: 10px 14px; }
</style>
