<script setup lang="ts">
import type { ApplicationScope } from './factory'
import { computed, nextTick, onBeforeUnmount, onDeactivated, ref, shallowRef, watch } from 'vue'
import { FileSpreadsheet } from '@lucide/vue'
import Button from '@/components/ui/button/Button.vue'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { createEngineeringApplication, downloadApplicationCopy, openEngineeringApplication } from '../ep/localWorkbook'
import { requestsTransportReport, type ApplicationForm } from './application'
import { applicationFileName as fileName, applicationForSave, applicationRecords, applicationTime, type ApplicationRecord } from './applicationRecords'
import { importApplication } from './importApplication'
import ApplicationCover from './ApplicationCover.vue'
import { photoDocumentProblem, withAddedPhotos, type PhotoDocuments } from './photoDocuments'
import type { PhotoNotes, TransportPhoto } from './transportPhotos'

const props = defineProps<{
  scope: ApplicationScope
  editing?: ApplicationRecord
  dirty: boolean
  busy: boolean
}>()
const emit = defineEmits<{
  generate: []
  edit: [record: ApplicationRecord]
  linked: [record: ApplicationRecord]
  photosSaved: [record: ApplicationRecord, previousWorkbookId: string, warning: string]
  removed: [id: string]
}>()
const store = applicationRecords(props.scope)
const records = shallowRef<ApplicationRecord[]>([])
const downloaded = shallowRef(new Set<string>())
const expanded = ref(true)
const query = ref('')
const visible = computed(() => {
  const search = query.value.trim().toLowerCase()
  if (!search) return records.value
  return records.value.filter(record => {
    const { product, sku, department, customer, applicant, reportNumber, stage } = record.form
    return [fileName(record), product, sku, department, customer, applicant, reportNumber, stage]
      .some(value => value.toLowerCase().includes(search))
  })
})
// Select exact revisions. A replacement saved in another tab must be selected again.
const checked = ref(new Set<string>())
const selection = computed(() => visible.value.filter(r => checked.value.has(r.workbookId)))
const single = computed(() => selection.value.length === 1 ? selection.value[0] : undefined)
const allChecked = computed(() => !!visible.value.length && visible.value.length === selection.value.length)
const preview = shallowRef<ApplicationRecord>()
watch(visible, rows => {
  if (preview.value && !rows.some(row => row.workbookId === preview.value?.workbookId)) preview.value = undefined
})
const transportPreview = computed(() => preview.value && requestsTransportReport(preview.value.form.description))
let opener: HTMLElement | undefined
const fileInput = ref<HTMLInputElement>()
const section = ref<HTMLElement>()
const list = ref<HTMLElement>()
const pending = shallowRef<{ kind: 'edit'; record: ApplicationRecord } | { kind: 'remove'; records: ApplicationRecord[] }>()
const reading = ref(false)
const removing = ref(false)
type FileAction = 'save' | 'open' | 'download'
const fileAction = ref<{ id: string; action: FileAction }>()
const loadingPhotos = ref(false)
const working = computed(() => loadingPhotos.value || reading.value || removing.value || !!fileAction.value)
const locked = computed(() => props.busy || working.value)
const notice = ref('')
const error = ref('')
const readWarning = ref('')
let disposed = false

function refresh() {
  try {
    const state = store.list()
    downloaded.value = new Set(state.records.filter(store.wasDownloaded).map(record => record.id))
    records.value = state.records
    checked.value = new Set(selection.value.map(r => r.workbookId))
    readWarning.value = state.unreadable ? `有 ${state.unreadable} 份记录无法读取，已保留原数据。` : ''
  } catch {
    records.value = []
    checked.value.clear()
    preview.value = undefined
    readWarning.value = '无法读取本机申请表，请检查浏览器存储。'
  }
}
function sync(event: StorageEvent) {
  if (!event.key || event.key.startsWith(store.prefix)) refresh()
}
refresh()
window.addEventListener('storage', sync)
onBeforeUnmount(() => {
  disposed = true
  window.removeEventListener('storage', sync)
})
onDeactivated(() => {
  pending.value = undefined
  preview.value = undefined
})

function message(reason: unknown) {
  return reason instanceof Error && !(reason instanceof DOMException)
    ? reason.message : '操作失败，请检查本机浏览器存储空间后重试。'
}

function resetSelection() {
  checked.value.clear()
  preview.value = undefined
  error.value = notice.value = ''
}

function view(record: ApplicationRecord, event: MouseEvent) {
  opener = event.currentTarget as HTMLElement
  return readRecord(record, loaded => { preview.value = loaded })
}

async function readRecord(record: ApplicationRecord, apply: (record: ApplicationRecord) => void) {
  if (!record.photoCount) return apply(record)
  loadingPhotos.value = true
  error.value = ''
  try {
    const loaded = await store.withPhotos(record)
    if (disposed) return
    if (!records.value.some(r => r.workbookId === record.workbookId)) throw new Error('申请表已变更，请重新选择记录。')
    apply(loaded)
  } catch (reason) {
    error.value = message(reason)
  } finally { loadingPhotos.value = false }
}

function restoreFocus() {
  opener?.focus({ preventScroll: true })
  opener = undefined
}

async function showRecord(record: ApplicationRecord, text: string, scroll: boolean) {
  query.value = ''
  expanded.value = true
  resetSelection()
  refresh()
  notice.value = text ? text + '　' + fileName(record) : ''
  await nextTick()
  if (list.value) list.value.scrollTop = 0
  if (scroll && section.value?.isConnected) section.value.scrollIntoView?.({ block: 'start' })
}

function workbook(form: ApplicationForm, workbookId: string, savedAt: number) {
  return applicationForSave(form, props.editing?.createdAt ?? savedAt, workbookId, records.value)
}

function previewReportNumber(day: string, prefix: string) {
  try { return store.nextReportNumber(day, records.value, prefix).number }
  catch { return '' }
}

async function reserveReportNumber(day: string, prefix: string) {
  try { return await store.reserveReportNumber(day, prefix) }
  catch (reason) { throw new Error('无法生成报告编号。' + message(reason)) }
}

async function save(form: ApplicationForm, workbookId: string, savedAt: number, scroll: boolean, path?: string, warning = '') {
  try {
    const record = await store.save(form, props.editing, workbookId, path, savedAt)
    await showRecord(record, warning ? '' : props.editing ? '申请表已保存' : '申请表已生成', scroll)
    error.value = warning
    return record
  } catch (reason) {
    error.value = (path ? `文件已保存到 ${path}，页面记录未保存。` : '') + message(reason)
    refresh()
    throw new Error(error.value)
  }
}
async function savePhotos(target: ApplicationRecord, photos: TransportPhoto[], notes: PhotoNotes) {
  if (locked.value || disposed) throw new Error('申请表正在处理，请稍后重试。')
  loadingPhotos.value = true
  try {
    // Resolve both IDs in this history's account and factory. Names and K4 are not unique.
    const match = store.list().records.find(r => r.id === target.id && r.workbookId === target.workbookId)
    if (!match) throw new Error('文档已修改或删除，请重新选择。')
    const loaded = await store.withPhotos(match)
    const problem = photoDocumentProblem(loaded, props.editing, props.dirty)
    if (problem || disposed) throw new Error(problem || '已离开申请单。')
    const form = withAddedPhotos(loaded, photos, notes)
    // Commit the revision under the store lock before creating its desktop copy.
    let record = await store.save(form, loaded)
    if (disposed) return
    let warning = ''
    try {
      const workbook = applicationForSave(record.form, record.createdAt, record.workbookId, [record])
      const file = await createEngineeringApplication(workbook, record.workbookId, true)
      if (disposed) return
      record = await store.save(record.form, record, record.workbookId, file.path)
    } catch (reason) {
      warning = '照片已保存到页面记录，未能确认桌面文件。' + message(reason)
    }
    if (disposed) return
    await showRecord(record, '', false)
    if (disposed) return
    if (!records.value.some(r => r.id === record.id && r.workbookId === record.workbookId)) {
      throw new Error('保存期间文档已变更或删除。请重新选择并核对已有照片。')
    }
    notice.value = '照片已添加到　' + fileName(record)
    error.value = warning
    emit('photosSaved', record, loaded.workbookId, warning)
    return record
  } catch (reason) {
    refresh()
    throw new Error(message(reason))
  } finally {
    loadingPhotos.value = false
  }
}

const photoDocuments = computed<PhotoDocuments>(() => ({
  records: records.value, editing: props.editing, dirty: props.dirty, warning: readWarning.value, save: savePhotos,
}))
defineExpose({ save, working, workbook, previewReportNumber, reserveReportNumber, photoDocuments })

async function useFile(record: ApplicationRecord, action: FileAction) {
  if (locked.value) return
  fileAction.value = { id: record.id, action }
  error.value = notice.value = ''
  let path = ''
  try {
    if (record.photoCount && action !== 'open') record = await store.withPhotos(record)
    if (disposed) return
    if (action === 'download') {
      await downloadApplicationCopy({ ...record.form, documentName: fileName(record) })
      if (disposed) return
      notice.value = '已请求下载页面副本　' + fileName(record)
      try {
        await store.markDownloaded(record)
      } catch (reason) {
        error.value = '已请求下载，但未能保存下载标记。' + message(reason)
      }
      refresh()
    } else if (action === 'open') {
      notice.value = (await openEngineeringApplication(record.workbookId)).message
    } else {
      const form = applicationForSave(record.form, record.createdAt, record.workbookId, records.value)
      const file = await createEngineeringApplication(form, record.workbookId, true)
      path = file.path
      if (disposed) return
      const linked = await store.save(record.form, record, record.workbookId, path)
      emit('linked', linked)
      refresh()
      notice.value = '申请表文件已保存到 ' + path
    }
  } catch (reason) {
    error.value = (path ? `文件已保存到 ${path}，页面记录未更新。` : '') + message(reason)
    refresh()
  } finally {
    fileAction.value = undefined
  }
}

async function upload(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file || locked.value) return
  reading.value = true
  error.value = notice.value = ''
  try {
    const draft = await importApplication(file, props.scope.factoryId)
    if (disposed) return
    const record = await store.save(draft)
    await showRecord(record, '已导入申请资料和勾选项目，测试结果与签名已留空。', true)
  } catch (reason) {
    error.value = message(reason)
  } finally { reading.value = false }
}

function requestEdit(record: ApplicationRecord) {
  if (props.dirty) pending.value = { kind: 'edit', record }
  else edit(record)
}
function edit(record: ApplicationRecord) {
  // Another tab may have replaced this record while the discard dialog was open.
  refresh()
  const current = records.value.find(r => r.id === record.id && r.workbookId === record.workbookId)
  if (!current) {
    error.value = '申请表已变更或无法读取，已保留上方填写内容。请重新选择记录。'
    return
  }
  preview.value = undefined
  error.value = notice.value = ''
  return readRecord(current, loaded => emit('edit', loaded))
}
async function confirm() {
  if (locked.value || !pending.value) return
  const request = pending.value
  pending.value = undefined
  if (request.kind === 'edit') return edit(request.record)
  removing.value = true
  error.value = notice.value = ''
  let count = 0
  try {
    for (const record of request.records) {
      if (disposed) return
      await store.remove(record)
      count++
      emit('removed', record.id)
    }
    notice.value = `已删除 ${count} 条页面记录，桌面文件已保留。`
  } catch (reason) {
    error.value = `已删除 ${count} 条，共 ${request.records.length} 条。桌面文件已保留。` + message(reason)
  } finally {
    refresh()
    removing.value = false
  }
}
</script>

<template>
  <section ref="section" class="qae-workbench history" aria-labelledby="qa-history-title">
    <header class="bar">
      <h2 id="qa-history-title">申请表记录 <span>{{ visible.length }}/{{ records.length }}</span></h2>
      <div class="tools">
        <input ref="fileInput" type="file" accept=".xlsx" hidden aria-label="选择申请表文件" @change="upload">
        <template v-if="expanded">
          <input v-model="query" type="search" aria-label="搜索申请表" placeholder="搜索文件名 / 产品 / 货号"
            :disabled="locked" @input="resetSelection">
          <button type="button" aria-haspopup="dialog" :disabled="!single || locked" @click="single && view(single, $event)">查看文件</button>
          <button type="button" class="open" :disabled="!single?.filePath || locked"
            :title="single && !single.filePath ? '请先在对应行保存为文件' : '用 WPS 打开所选文件'"
            @click="single && useFile(single, 'open')">打开文件</button>
          <label>
            <input type="checkbox" aria-label="全选当前申请表" :checked="allChecked"
              :indeterminate="selection.length > 0 && !allChecked" :disabled="locked || !visible.length"
              @change="checked = new Set(allChecked ? [] : visible.map(record => record.workbookId))">
            全选
          </label>
          <button type="button" class="danger" :disabled="locked || !selection.length"
            @click="pending = { kind: 'remove', records: selection }">批量删除{{ selection.length ? ' (' + selection.length + ')' : '' }}</button>
        </template>
        <button type="button" :disabled="locked" @click="refresh(); error = notice = ''">刷新</button>
        <button type="button" :disabled="locked" @click="fileInput?.click()">{{ reading ? '正在导入…' : '导入申请表' }}</button>
        <button type="button" class="open" :disabled="locked"
          @click="emit('generate')">{{ editing ? '保存修改' : '生成申请表' }}</button>
        <button type="button" :disabled="locked" :aria-expanded="expanded"
          @click="expanded = !expanded; resetSelection()">{{ expanded ? '收起' : '展开' }}</button>
      </div>
    </header>
    <p v-if="readWarning" class="warning" role="alert">{{ readWarning }}</p>
    <p v-if="error" class="warning" role="alert">{{ error }}</p>
    <p v-else-if="notice" class="notice" role="status">{{ notice }}</p>
    <template v-if="expanded">
      <div v-if="visible.length" ref="list" class="table-wrap">
        <table aria-label="申请表文件列表">
          <thead>
            <tr>
              <th scope="col" class="check"><span class="sr-only">选择</span></th>
              <th scope="col" class="filename">文件名</th>
              <th scope="col" class="product">产品名称</th>
              <th scope="col">货号</th>
              <th scope="col" class="dept">申请部门</th>
              <th scope="col">申请人</th>
              <th scope="col">客户</th>
              <th scope="col" class="time">填表时间（北京）</th>
              <th scope="col" class="time">修改时间</th>
              <th scope="col" class="operations">操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="record in visible" :key="record.workbookId" :class="{ current: checked.has(record.workbookId) }">
              <td class="check">
                <input v-model="checked" type="checkbox" :value="record.workbookId" :disabled="locked"
                  :aria-label="'选择 ' + fileName(record) + ' ' + applicationTime(record.createdAt)">
              </td>
              <td class="filename">
                <button type="button" aria-haspopup="dialog" :title="record.filePath || fileName(record)" :disabled="locked" @click="view(record, $event)">
                  <span v-if="downloaded.has(record.id)" class="download-dot" role="img"
                    aria-label="已点击下载" title="此版本已点击下载"></span>
                  <FileSpreadsheet :size="15" aria-hidden="true" />
                  <span>{{ fileName(record) }}</span>
                </button>
              </td>
              <td data-label="产品名称" :title="record.form.product">{{ record.form.product || '—' }}</td>
              <td data-label="货号" :title="record.form.sku">{{ record.form.sku || '—' }}</td>
              <td data-label="申请部门" :title="record.form.department">{{ record.form.department }}</td>
              <td data-label="申请人" :title="record.form.applicant">{{ record.form.applicant || '—' }}</td>
              <td data-label="客户" :title="record.form.customer">{{ record.form.customer || '—' }}</td>
              <td data-label="填表时间" title="北京时间">{{ applicationTime(record.createdAt) }}</td>
              <td data-label="修改时间">{{ record.updatedAt !== record.createdAt ? applicationTime(record.updatedAt) : '—' }}</td>
              <td class="operations">
                <div class="row-actions">
                  <button type="button" :disabled="locked" @click="useFile(record, 'download')"
                    title="下载页面副本，不含后续 WPS 修改">{{ fileAction?.id === record.id && fileAction.action === 'download' ? '下载中' : '下载' }}</button>
                  <button type="button" aria-haspopup="dialog" :disabled="locked" @click="view(record, $event)">查看</button>
                  <button type="button" :disabled="locked" @click="useFile(record, record.filePath ? 'open' : 'save')"
                    :title="record.filePath ? '用 WPS 打开 ' + record.filePath : '保存为本机 Excel 文件'">
                    {{ fileAction?.id === record.id && fileAction.action !== 'download' ? '处理中' : record.filePath ? '打开' : '保存为文件' }}
                  </button>
                  <button type="button" :disabled="locked" @click="requestEdit(record)">修改</button>
                  <button type="button" class="danger" :disabled="locked" @click="pending = { kind: 'remove', records: [record] }">删除</button>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-else-if="!records.length" class="empty">暂无申请表。填写后点击「生成申请表」，或导入已有的 .xlsx 申请表。</p>
      <p v-else class="empty">没有匹配的申请表。<button type="button" @click="query = ''">清除搜索</button></p>
    </template>
    <Dialog :open="!!preview" @update:open="show => { if (!show) preview = undefined }">
      <DialogContent v-if="preview" class="h-[calc(100dvh-2rem)] gap-3 bg-white p-3 sm:p-4"
        :class="transportPreview ? 'max-w-[1850px]' : 'max-w-[970px]'"
        @close-auto-focus.prevent="restoreFocus">
        <div class="shrink-0 space-y-1 pr-10">
          <DialogTitle class="truncate text-base font-semibold" :title="fileName(preview)">{{ fileName(preview) }}</DialogTitle>
          <DialogDescription class="break-all text-xs">
            {{ preview.filePath || '仅保存在本机浏览器中' }}
            <span v-if="transportPreview && preview.filePath" class="mt-1 block">预览显示保存的申请内容。查看 WPS 中后来添加的图片和记录，请点「打开」。</span>
          </DialogDescription>
        </div>
        <ApplicationCover :key="preview.workbookId" :form="preview.form" />
      </DialogContent>
    </Dialog>
    <Dialog :open="!!pending" @update:open="show => { if (!show) pending = undefined }">
      <DialogContent v-if="pending" class="max-w-sm gap-4 bg-white p-5">
        <DialogTitle class="pr-8 text-base font-semibold">{{ pending.kind === 'edit' ? '切换申请表' : '删除申请表记录' }}</DialogTitle>
        <DialogDescription class="break-words text-sm leading-6">
          <template v-if="pending.kind === 'edit'">
            {{ fileName(pending.record) }} · {{ applicationTime(pending.record.createdAt) }}<br>
            切换后将放弃上方未保存的填写内容。
          </template>
          <template v-else>将删除以下 {{ pending.records.length }} 条页面记录，保留桌面上的 WPS 文件。删除后无法撤销。</template>
        </DialogDescription>
        <ul v-if="pending.kind === 'remove'" class="max-h-[40vh] space-y-2 overflow-y-auto text-sm">
          <li v-for="record in pending.records" :key="record.id" class="break-all">
            {{ fileName(record) }}<br>{{ record.form.product }} {{ record.form.sku }} · {{ applicationTime(record.createdAt) }}
          </li>
        </ul>
        <div class="flex justify-end gap-2">
          <Button type="button" size="sm" variant="outline" @click="pending = undefined">取消</Button>
          <Button type="button" size="sm" :variant="pending.kind === 'edit' ? 'default' : 'destructive'" @click="confirm">
            {{ pending.kind === 'edit' ? '放弃并切换' : '确认删除' }}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  </section>
</template>

<style scoped>
.history {
  min-width: 0;
  scroll-margin-top: 106px;
  font-size: 12px;
  border-color: #c5ebdb;
  --file-green: #00634d;
  --file-mint: #ecfdf5;
}
.bar, .tools, .row-actions, h2, .tools label, .filename button {
  display: flex;
  align-items: center;
  gap: 8px;
}
.bar, .tools { flex-wrap: wrap; }
h2 { color: #063e31; font-size: 14px; font-weight: 700; }
h2 span {
  font: 600 11px/20px Arial, sans-serif;
  color: var(--file-green);
  background: var(--file-mint);
  padding-inline: 8px;
  border-radius: 12px;
}
.tools { margin-left: auto; }
.tools button, .tools input[type="search"] {
  height: 29px;
  padding-inline: 8px;
  border: 1px solid #d7e1e8;
  border-radius: 4px;
  background: white;
}
.tools input[type="search"] { min-width: 0; width: 200px; border-color: #9bdbc8; }
.tools input::placeholder, .tools label, .empty { color: var(--qae-ink-soft); }
.tools label { gap: 4px; cursor: pointer; }
.tools .open { color: var(--file-green); border-color: #ade9d4; font-weight: 600; }
.history .danger, .warning { color: var(--qae-red); }
.tools .danger { border-color: #ffd2d0; }
input[type="checkbox"] { width: 14px; height: 14px; accent-color: var(--file-green); vertical-align: middle; cursor: pointer; }
button:disabled, input:disabled { opacity: .45; cursor: not-allowed; }
button:enabled:hover { text-decoration: underline; }
.tools button:enabled:hover { background: #f4fbf8; text-decoration: none; }
button:focus-visible, input:focus-visible { outline: 2px solid var(--file-green); outline-offset: -2px; }
.notice, .warning, .empty { margin-top: 8px; overflow-wrap: anywhere; }
.notice, .empty button { color: var(--file-green); }
.table-wrap { margin-top: 8px; max-height: 55vh; overflow: auto; }
table { width: 100%; table-layout: fixed; text-align: left; font-variant-numeric: tabular-nums; }
th, td { padding: 5px 7px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
th { position: sticky; top: 0; z-index: 1; height: 30px; color: #305c50; background: var(--file-mint); font-weight: 600; }
.check { width: 30px; }
th.filename { width: 26%; }
th.product { width: 11%; }
.dept { width: 70px; }
.time { width: 144px; }
.operations { width: 226px; text-align: right; }
tbody tr + tr { border-top: 1px solid #deefe8; }
tbody tr:hover, tbody tr.current { background: #f1fbf7; }
.filename button { max-width: 100%; font-weight: 600; color: var(--file-green); text-align: left; gap: 5px; min-height: 27px; }
.filename svg { flex-shrink: 0; }
.download-dot { flex: 0 0 8px; height: 8px; border-radius: 50%; background: #e11d48; }
.filename span { min-width: 0; white-space: normal; overflow-wrap: anywhere; text-wrap: balance; line-height: 1.45; }
.row-actions { justify-content: end; gap: 5px; color: var(--file-green); }
.row-actions button { padding: 5px 3px; }
@media (min-width: 1211px) and (max-width: 1379px) {
  th.filename { width: 20%; }
}
@media (max-width: 1210px) {
  .tools { margin-left: 0; }
  .table-wrap { max-height: 65vh; }
  table, tbody { display: block; }
  thead { position: absolute; clip-path: inset(50%); width: 1px; height: 1px; overflow: hidden; }
  tbody tr { display: grid; grid-template-columns: 30px 1fr minmax(192px, 1fr) 1fr minmax(226px, 1fr); align-items: center; padding-bottom: 6px; }
  td { padding-block: 2px; }
  .filename { grid-column: 2 / 5; }
  .operations { grid-column: 5; grid-row: 1; }
  .check, .filename, .operations { background: var(--file-mint); min-height: 35px; align-self: stretch; display: flex; align-items: center; }
  .row-actions { margin-left: auto; }
  td[data-label]::before { content: attr(data-label); color: var(--qae-ink-soft); margin-right: 6px; }
  td[data-label="产品名称"], td[data-label="客户"] { grid-column: 2; }
  td[data-label="修改时间"] { grid-column: span 2; }
}
@media (min-width: 761px) and (max-width: 940px) {
  .tools input[type="search"] { flex: 1 1 145px; }
  .tools { width: 100%; gap: 5px; }
  .tools button { padding-inline: 6px; }
}
@media (max-width: 760px) {
  .history { scroll-margin-top: 144px; }
  .tools { gap: 6px; }
  .tools input[type="search"] { width: 100%; }
  tbody tr { grid-template-columns: 30px minmax(0, 1fr) minmax(0, 1fr); }
  .filename { grid-column: 2 / -1; }
  .operations { grid-column: 1 / -1; grid-row: auto; width: auto; background: transparent; }
  td[data-label] { grid-column: auto / span 1; }
  td[data-label="产品名称"], td[data-label="申请部门"], td[data-label="客户"] { grid-column: 1 / 3; }
  td[data-label="填表时间"], td[data-label="修改时间"] { grid-column: 1 / -1; }
  .row-actions { flex-grow: 1; justify-content: space-between; }
}
</style>
