<script setup lang="ts">
import { computed, onActivated, onBeforeUnmount, onDeactivated, ref, shallowRef, watch } from 'vue'
import { Archive, RefreshCw, Search, Trash2, Upload } from '@lucide/vue'
import Button from '@/components/ui/button/Button.vue'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { applicationFileName, applicationRecords, applicationTime, type ApplicationRecord } from './applications/applicationRecords'
import type { ApplicationScope } from './applications/factory'
import { QA_FACTORY_LABEL, QA_TEST_STAGES, displayStatusMeta, testTypeName } from './catalog'
import { epWorkbookName } from './ep/workbookName'
import { openLocalWorkbook } from './ep/localWorkbook'
import { emptyReport } from './ep/report'
import { archiveStore, type ArchiveChange } from './archiveStore'
import { prepareArchiveFile, readArchiveWorkbook, type ArchiveSheet } from './archiveWorkbook'
import ArchivePreview from './ArchivePreview.vue'
import type { QaEngineeringTest, WorkbookFile } from './types'

const props = defineProps<{
  scope: ApplicationScope
  records: QaEngineeringTest[]
  files: Record<string, WorkbookFile>
  refreshReports: () => Promise<void>
}>()

const groups = [
  { id: 'all', label: '全部记录' },
  { id: 'archived', label: '已归档报告' },
  { id: 'open', label: '未归档报告' },
  { id: 'application', label: '申请表记录' },
] as const
type Group = typeof groups[number]['id']
const saltLabel = '盐雾测试报告'
const paperLabel = '水溶模胶纸老化/跌落'
const transportLabel = '运输报告'
const categories = [
  { id: 'all', label: '全部分类', types: null },
  { id: 'stage', label: 'EP/FEP/PP', types: QA_TEST_STAGES },
  { id: 'salt', label: saltLabel, types: [saltLabel] },
  { id: 'paper', label: paperLabel, types: [paperLabel, testTypeName('aging'), testTypeName('drop')] },
  { id: 'transport', label: transportLabel, types: [transportLabel] },
] as const
type Category = typeof categories[number]

interface Entry {
  key: string
  group: Exclude<Group, 'all'>
  type: string
  documentName: string
  searchAliases: string[]
  product: string
  sku: string
  customer: string
  status: string
  date: string
  archived: string
  warning?: string
  application?: ApplicationRecord
  report?: QaEngineeringTest
  filename?: string
}

// The parent remounts both the application and this view on a factory/account change.
const store = applicationRecords(props.scope)
const archive = archiveStore(props.scope)
const changes = shallowRef<ArchiveChange[]>([])
const pending = shallowRef<{ rows: Entry[] }>()
const preview = shallowRef<{ application: ApplicationRecord } | { filename: string; sheets: ArchiveSheet[]; bytes: Uint8Array }>()
const picker = ref<HTMLInputElement>()
const notice = ref('')
const failure = ref('')
const storageError = ref('')
const busy = ref('')
const ready = ref(false)
let session: AbortController
let revision = 0
const applications = shallowRef<Entry[]>([])
const warning = ref('')
function readApplications() {
  try {
    const result = store.list()
    applications.value = result.records.map(row => ({
      key: 'application:' + row.id + ':' + row.workbookId, group: 'application', type: '部门申请表', application: row,
      documentName: epWorkbookName(row.form.documentName) || epWorkbookName(applicationFileName(row)),
      searchAliases: [applicationFileName(row), row.form.reportNumber],
      product: row.form.product, sku: row.form.sku, customer: row.form.customer,
      status: row.filePath ? '已关联文件' : store.wasDownloaded(row) ? '已下载' : '仅页面记录',
      date: applicationTime(row.createdAt).slice(0, 10), archived: '',
    }))
    warning.value = result.unreadable ? `有 ${result.unreadable} 份申请表无法读取，未计入统计。` : ''
  } catch {
    applications.value = []
    warning.value = '本机申请表读取失败，当前仅显示报告统计。'
  }
}
function syncApplications(event: StorageEvent) {
  if (!event.key || event.key.startsWith(store.prefix)) readApplications()
}
async function readArchive() {
  const current = ++revision
  const { signal } = session
  try {
    const list = await archive.list(signal)
    if (signal.aborted || current !== revision) return
    changes.value = list
    storageError.value = ''
    ready.value = true
  } catch {
    if (signal.aborted || current !== revision) return
    ready.value = false
    storageError.value = '无法读取本机归档存储，请检查浏览器存储权限后刷新。'
  }
}
function syncLocal() {
  readApplications()
  void readArchive()
}
onActivated(() => {
  session = new AbortController()
  syncLocal()
  window.addEventListener('storage', syncApplications)
  window.addEventListener('focus', syncLocal)
})
function stop() {
  session?.abort()
  pending.value = preview.value = undefined
  busy.value = failure.value = notice.value = storageError.value = ''
  ready.value = false
  window.removeEventListener('storage', syncApplications)
  window.removeEventListener('focus', syncLocal)
}
onDeactivated(stop)
onBeforeUnmount(stop)

function reportType(record: QaEngineeringTest) {
  if (record.epReport?.kind === 'paper') return paperLabel
  if (record.epReport?.kind === 'salt-spray' || record.type === 'salt-spray') return saltLabel
  if (record.type === 'ep') return record.stage
  if (record.type === 'transport') return transportLabel
  return testTypeName(record.type)
}
const entries = computed<Entry[]>(() => {
  if (!ready.value) return []
  const reports = new Map<string, Entry>()
  for (const record of props.records) {
    const id = record.epWorkbookId
    if (!id || record.disabled || record.sample.factoryId !== props.scope.factoryId || reports.has(id)) continue
    const archived = record.status === 'archived'
    const file = props.files[id]
    const changed = file?.digest && record.epReviewDigest && file.digest !== record.epReviewDigest
    const documentName = epWorkbookName(record.epReport?.documentName) || epWorkbookName(record.documentName)
    reports.set(id, {
      key: 'report:' + id, report: record, group: archived ? 'archived' : 'open', type: reportType(record),
      documentName, searchAliases: [record.id, record.reportNo || '', documentName ? documentName + '.xlsx' : ''],
      product: record.sample.name, sku: record.sample.sku,
      customer: record.sample.customer, status: displayStatusMeta(record).label,
      date: record.createdAt.slice(0, 10), archived: archived ? record.archivedAt?.slice(0, 10) ?? '' : '',
      warning: file?.error || (changed ? '送审后文件有修改' : ''),
    })
  }
  const removed = new Set<string>()
  const copies: Entry[] = []
  for (const item of changes.value) {
    if ('filename' in item) {
      copies.push({ ...item, searchAliases: [item.filename, item.number], archived: '', status: item.group === 'application' ? '已导入' : '未归档' })
    } else removed.add(item.key)
  }
  return [...copies, ...reports.values(), ...applications.value].filter(row => !removed.has(row.key))
    .sort((a, b) => b.date.localeCompare(a.date))
})

const group = ref<Group>('all')
const category = shallowRef<Category>(categories[0])
const query = ref('')
const type = ref('')
const month = ref('')
const page = ref(1)
const pageSize = 10
const periodLabel = computed(() => group.value === 'archived' ? '归档月份' : '登记月份')
const period = (row: Entry) => (group.value === 'archived' ? row.archived : row.date).slice(0, 7)
const selected = computed(() => {
  if (group.value === 'all') return entries.value
  const list = entries.value.filter(row => row.group === group.value)
  return group.value === 'archived' ? list.sort((a, b) => b.archived.localeCompare(a.archived)) : list
})
const months = computed(() => [...new Set(selected.value.map(period).filter(Boolean))].sort().reverse())
function inCategory(row: Entry, option: Category) {
  return !option.types || option.types.some(label => label === row.type)
}
function chooseCategory(option: Category) {
  category.value = option
  type.value = ''
}
const types = computed(() => {
  const totals = new Map<string, number>()
  for (const row of selected.value) {
    if (inCategory(row, category.value)) totals.set(row.type, (totals.get(row.type) ?? 0) + 1)
  }
  return Array.from(totals)
})
const searchResults = computed(() => {
  const search = query.value.trim().toLowerCase()
  return selected.value.filter(row => (!month.value || month.value === period(row))
    && (!search || [row.documentName, ...row.searchAliases, row.product, row.sku, row.customer].some(text => text.toLowerCase().includes(search))))
})
const categoryCounts = computed(() => categories.map(option =>
  searchResults.value.filter(row => inCategory(row, option)).length))
const matches = computed(() => searchResults.value.filter(row =>
  inCategory(row, category.value) && (!type.value || type.value === row.type)))
const pageCount = computed(() => Math.max(1, Math.ceil(matches.value.length / pageSize)))
const visible = computed(() => matches.value.slice((page.value - 1) * pageSize, page.value * pageSize))
const filtered = computed(() => Boolean(category.value.id !== 'all' || month.value || type.value || query.value.trim()))
function resetDetailFilters() {
  type.value = ''
  month.value = ''
  query.value = ''
}
function resetFilters() {
  group.value = 'all'
  category.value = categories[0]
  resetDetailFilters()
}
watch(group, value => {
  if (value === 'application') category.value = categories[0]
  resetDetailFilters()
})
watch(months, options => { if (ready.value && month.value && !options.includes(month.value)) month.value = '' })
watch(types, options => { if (ready.value && type.value && !options.some(([label]) => label === type.value)) type.value = '' })
watch([query, type, month, group, category], () => { page.value = 1 })
watch([pageCount, ready], ([count, loaded]) => { if (loaded) page.value = Math.min(page.value, count) })

function explanation(reason: unknown) {
  if (reason instanceof DOMException) {
    if (reason.name === 'QuotaExceededError') return '本机浏览器存储空间不足。'
    if (reason.name === 'ConstraintError') return '相同文件已收录。'
  }
  return reason instanceof Error ? reason.message : '请检查文件及本机存储后重试。'
}

async function run(action: string, task: (signal: AbortSignal) => Promise<void>) {
  if (busy.value || session.signal.aborted) return
  const { signal } = session
  busy.value = action
  failure.value = notice.value = ''
  try {
    await task(signal)
  } catch (reason) {
    if (!signal.aborted) failure.value = action + '失败。' + explanation(reason)
  } finally {
    if (!signal.aborted) busy.value = ''
  }
}

function refresh() {
  void run('刷新', async signal => {
    readApplications()
    await Promise.all([props.refreshReports(), readArchive()])
    if (!signal.aborted && ready.value) notice.value = '已重读本机记录，文件同步异常会在状态栏显示。'
  })
}

function view(row: Entry) {
  void run('查看文件', async signal => {
    if (row.application) {
      const application = await store.withPhotos(row.application)
      if (!signal.aborted) preview.value = { application }
    } else if (row.filename) {
      const bytes = await archive.load(row.key, signal)
      if (signal.aborted) return
      const { sheets } = readArchiveWorkbook(bytes, row.filename, props.scope)
      preview.value = { filename: row.filename, sheets, bytes }
    } else if (row.report?.epWorkbookId) {
      const record = row.report
      const result = await openLocalWorkbook(row.report.epWorkbookId, record.epReport ?? emptyReport(props.scope.factoryId),
        true, true, record.epReviewDigest)
      if (!signal.aborted) notice.value = result.message
    }
  })
}

function upload(event: Event) {
  const input = event.target as HTMLInputElement
  const files = Array.from(input.files ?? [])
  input.value = ''
  if (!files.length || !ready.value) return
  void run('导入', async signal => {
    let added = 0
    const issues: string[] = []
    for (const file of files) {
      if (signal.aborted) return
      try {
        const { entry, buffer } = await prepareArchiveFile(file, props.scope)
        await archive.add(entry, buffer, signal)
        added++
      } catch (reason) {
        issues.push(file.name + '：' + explanation(reason))
      }
    }
    if (signal.aborted) return
    if (added) {
      resetFilters()
      page.value = 1
      notice.value = '已导入 ' + added + ' 份文件，副本保存在本机浏览器。'
    }
    failure.value = issues.join('　')
    await readArchive()
  })
}

function confirmRemove() {
  const request = pending.value
  if (!request || !ready.value || busy.value) return
  pending.value = undefined
  void run('删除', async signal => {
    // Only the keys shown when the dialog opened may be removed.
    const current = new Map(matches.value.map(row => [row.key, row]))
    if (request.rows.some(row => {
      const latest = current.get(row.key)
      return !latest || latest.documentName !== row.documentName || latest.status !== row.status
    })) throw new Error('记录已发生变化，请刷新后重新选择。')
    await archive.remove(request.rows.map(row => row.key), signal)
    if (signal.aborted) return
    notice.value = '已从归档列表删除 ' + request.rows.length + ' 条记录，来源记录和桌面文件已保留。'
    await readArchive()
  })
}
</script>

<template>
  <section class="qae-workbench archive" aria-labelledby="qae-files-title">
    <div class="filters">
      <div class="heading">
        <h2 id="qae-files-title" class="qae-workbench__title">文件明细 <span v-if="ready" aria-live="polite">{{ matches.length }} 条</span></h2>
        <div v-if="group !== 'application'" class="categories" role="group" aria-label="报告分类">
          <button v-for="(option, index) in categories" :key="option.id" type="button"
            class="qae-subtab" :class="{ 'is-active': category.id === option.id }"
            :aria-pressed="category.id === option.id" @click="chooseCategory(option)">
            {{ option.label }}<span v-if="ready"> {{ categoryCounts[index] }}<span class="sr-only"> 条</span></span>
          </button>
        </div>
      </div>
      <div class="tools">
        <label class="search">
          <Search :size="14" aria-hidden="true" />
          <input v-model="query" aria-label="搜索归档记录" type="search" placeholder="名称、编号、产品、货号、客户">
        </label>
        <select v-model="group" aria-label="归档状态">
          <option v-for="option in groups" :key="option.id" :value="option.id">{{ option.label }}</option>
        </select>
        <select v-if="group !== 'application' && (!category.types || category.types.length > 1)" v-model="type" aria-label="文件类型">
          <option value="">{{ category.id === 'stage' ? '全部阶段' : '全部类型' }}</option>
          <option v-for="[label, count] in types" :key="label" :value="label">{{ label }}（{{ count }}）</option>
        </select>
        <select v-model="month" :aria-label="periodLabel">
          <option value="">全部{{ periodLabel }}</option>
          <option v-for="item in months" :key="item" :value="item">{{ item }}</option>
        </select>
        <div class="actions">
          <input ref="picker" type="file" accept=".xlsx" multiple hidden aria-label="选择归档文件" @change="upload">
          <Button variant="outline" size="sm" :disabled="!!busy || !ready" title="可多选 .xlsx 文件，副本只保存在本机浏览器"
            @click="picker?.click()"><Upload />{{ busy === '导入' ? '导入中…' : '导入文件' }}</Button>
          <Button variant="outline" size="sm" :disabled="!!busy" @click="refresh"><RefreshCw />{{ busy === '刷新' ? '刷新中…' : '刷新' }}</Button>
        </div>
      </div>
    </div>
    <p v-if="warning" class="feedback warning" role="alert">{{ warning }}</p>
    <p v-if="notice" role="status" class="feedback">{{ notice }}</p>
    <p v-if="failure" role="alert" class="feedback warning">{{ failure }}</p>
    <p v-if="!ready" class="empty" :role="storageError ? 'alert' : 'status'">{{ storageError || '正在读取归档记录…' }}</p>
    <div v-else-if="visible.length" class="table-wrap">
      <table aria-label="文件归档明细">
        <thead><tr>
          <th>文档名称</th><th>类型</th><th>产品 / 货号</th><th>客户</th><th>状态</th><th>登记日期</th><th>归档日期</th><th>操作</th>
        </tr></thead>
        <tbody>
          <tr v-for="row in visible" :key="row.key">
            <td>{{ row.documentName || '未命名文档' }}</td>
            <td data-label="类型">{{ row.type }}</td>
            <td data-label="产品 / 货号">{{ row.product || '—' }}<small>{{ row.sku }}</small></td>
            <td data-label="客户">{{ row.customer || '—' }}</td>
            <td><span class="status" :data-state="row.group">{{ row.status }}</span><small v-if="row.warning" class="warning">{{ row.warning }}</small></td>
            <td data-label="登记日期">{{ row.date }}</td>
            <td data-label="归档日期">{{ row.archived || '—' }}</td>
            <td class="row-actions">
              <button type="button" :disabled="!!busy" :aria-label="'查看文件 ' + row.documentName" @click="view(row)">查看文件</button>
              <button type="button" class="danger" :disabled="!!busy || !ready" :aria-label="'删除 ' + row.documentName"
                @click="pending = { rows: [row] }">删除</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <div v-else class="empty" role="status">
      <Archive :size="26" aria-hidden="true" />
      <strong>{{ filtered ? '没有符合筛选条件的文件' : group === 'all' ? '暂无文件记录' : '暂无' + groups.find(option => option.id === group)?.label }}</strong>
      <p v-if="!filtered && group === 'all'">导入 .xlsx 文件、生成申请表或登记 WPS 报告后，记录会显示在这里。</p>
    </div>
    <nav v-if="pageCount > 1" class="pages" aria-label="文件明细分页">
      <Button size="sm" variant="outline" :disabled="page === 1" @click="page--">上一页</Button>
      {{ page }} / {{ pageCount }}
      <Button size="sm" variant="outline" :disabled="page === pageCount" @click="page++">下一页</Button>
    </nav>
    <ArchivePreview v-if="preview" :preview="preview" @close="preview = undefined" />
    <Dialog :open="!!pending" @update:open="open => { if (!open) pending = undefined }">
      <DialogContent v-if="pending" class="max-w-md gap-4 bg-white p-5">
        <DialogTitle class="pr-8 text-base font-semibold">删除归档记录</DialogTitle>
        <DialogDescription class="text-sm leading-6">
          确认从当前账号的{{ QA_FACTORY_LABEL[scope.factoryId] }}归档列表删除所选 {{ pending.rows.length }} 条记录？
          导入的本机副本会被删除。原测试单、申请表记录和电脑上的原文件都会保留。
        </DialogDescription>
        <ul class="max-h-[35vh] space-y-2 overflow-y-auto text-sm">
          <li v-for="row in pending.rows" :key="row.key" class="break-all">{{ row.documentName || '未命名文档' }} · {{ row.type }} · {{ row.date }}</li>
        </ul>
        <div class="flex justify-end gap-2">
          <Button size="sm" variant="outline" @click="pending = undefined">取消</Button>
          <Button size="sm" class="bg-red-700 text-white hover:bg-red-800" :disabled="!!busy || !ready" @click="confirmRemove">确认删除</Button>
        </div>
      </DialogContent>
    </Dialog>
  </section>
</template>

<style scoped>
.archive { min-width: 0; color: #23394c; font-size: 12px; }
small, .empty p { color: #597085; }
.warning { margin-top: 6px; }
.filters, .tools, .pages, .search, .actions { display: flex; align-items: center; gap: 8px; }
.tools { flex: 1 1 830px; min-width: 0; justify-content: flex-end; }
.actions { flex-wrap: wrap; }
.actions button { font-size: 12px; gap: 5px; height: 34px; padding: 0 10px; }
.actions :deep(svg) { width: 14px; height: 14px; }
.row-actions { white-space: nowrap; width: 136px; }
.row-actions button { font-weight: 600; color: #006859; cursor: pointer; padding: 6px 0; }
.row-actions button + button { margin-left: 16px; }
.row-actions button:disabled { opacity: .5; cursor: default; }
.row-actions button:hover { text-decoration: underline; }
.actions .danger, .row-actions .danger { color: #b42318; }
.actions .danger { border-color: #efc5c1; }
.feedback { margin-bottom: 10px; color: #006859; overflow-wrap: anywhere; }
.filters { flex-wrap: wrap; margin-bottom: 12px; }
.heading, .categories { display: flex; align-items: center; flex-wrap: wrap; }
.heading { margin-right: auto; gap: 10px 16px; }
.categories { gap: 6px; }
.categories button { display: inline-flex; align-items: center; gap: 6px; padding: 0 10px; min-height: 30px; font-size: 12px; }
.categories span { font-size: 11px; font-variant-numeric: tabular-nums; font-weight: 500; }
.filters h2 { white-space: nowrap; }
.filters h2 span { font-size: 12px; font-weight: 500; color: #52697b; margin-left: 6px; }
.search, select { min-width: 0; height: 34px; border: 1px solid #d8e2ea; border-radius: 7px; padding: 0 10px; background: white; }
.search { flex: 1; max-width: 480px; color: #547086; }
.search input { min-width: 0; width: 100%; border: 0; outline: none; background: transparent; color: #15293d; text-overflow: ellipsis; }
.search:focus-within, select:focus-visible { outline: 2px solid #008578; outline-offset: 2px; }
.table-wrap { overflow-x: auto; }
table { width: 100%; min-width: 920px; border-collapse: collapse; text-align: left; }
th, td { padding: 11px 12px; }
th { color: #4d6076; background: #f4f7fa; white-space: nowrap; font-weight: 600; }
td { max-width: 260px; overflow-wrap: anywhere; border-bottom: 1px solid #e7edf2; }
td:first-child { font-weight: 600; }
td:nth-child(6), td:nth-child(7) { white-space: nowrap; font-variant-numeric: tabular-nums; }
small { display: block; margin-top: 3px; font-size: 11px; font-weight: 400; }
.status { display: inline-block; white-space: nowrap; border-radius: 5px; padding: 3px 7px; color: #41556f; background: #eff3f8; }
.status[data-state="archived"] { background: #e0f6ed; color: #086649; }
.status[data-state="open"] { background: #fff4dc; color: #875007; }
.warning { color: #a4450f; }
.empty { display: grid; justify-items: center; gap: 7px; padding: 45px 10px; color: #53687d; }
.pages { justify-content: flex-end; margin-top: 12px; }
@media (max-width: 920px) {
  .tools { flex-wrap: wrap; }
  .search { flex-basis: 100%; max-width: none; }
  select { flex: 1 1 108px; }
  .actions { width: 100%; }
  .actions button { flex: 1; padding-inline: 6px; }
}
@media (max-width: 990px) {
  table, tbody { display: block; min-width: 0; }
  thead { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }
  tr {
    display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px;
    padding: 12px 0; border-top: 1px solid #e1eaf0;
  }
  td { padding: 0; max-width: none; border: 0; }
  td:first-child { grid-column: 1 / -1; padding-right: 90px; grid-row: 1; }
  td:nth-child(5) { grid-column: 2; grid-row: 1; text-align: right; justify-self: end; max-width: 86px; }
  td:nth-child(2) { grid-column: 1 / -1; color: #597085; }
  td[data-label]::before { content: attr(data-label); display: block; font-size: 11px; color: #597085; }
  td:nth-child(2)::before { display: none; }
  .row-actions { grid-column: 1 / -1; width: auto; text-align: right; }
  .row-actions button { padding: 8px 4px; }
}
</style>
