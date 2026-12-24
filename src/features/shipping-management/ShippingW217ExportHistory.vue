<script setup lang="ts">
import { useShippingWorkbookPreview } from './useShippingWorkbookPreview'
import { computed, onDeactivated, onMounted, onUnmounted, ref, watch } from 'vue'
import {
  deleteW217Exports, downloadW217Export, listW217Exports, previewW217Export, renameW217Export, setW217ExportException,
  type W217ExportRecord,
} from '@/api/shippingMail'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { getApiErrorMessage, getApiErrorMessageAsync } from '@/lib/http'
import { shippingHistoryDownloadUrl } from '@/api/shippingDownload'
import { useAuthStore } from '@/stores/auth'
import ShippingDownloadFeedback from './ShippingDownloadFeedback.vue'
import { useShippingHistoryDownload } from './useShippingHistoryDownload'
import ShippingExportRenameAction from './ShippingExportRenameAction.vue'
import ShippingWorkbookPreviewModal from './ShippingWorkbookPreviewModal.vue'

const props = defineProps<{ factoryId: string; importDisabled?: boolean; archiveOnly?: boolean }>()
const emit = defineEmits<{ import: [id: string, filename: string] }>()
const auth = useAuthStore()
const records = ref<W217ExportRecord[]>([])
const viewedKeys = ref(new Set<string>())
const viewPrefix = computed(() => `shipping-w217-viewed:${props.factoryId}:${auth.currentUser?.id ?? 'preview'}:`)
const search = ref('')
const expanded = ref(true)
const selectedIds = ref<string[]>([])
const viewingId = ref('')
const confirmingDelete = ref(false)
const editing = ref<W217ExportRecord | null>(null)
onDeactivated(() => { editing.value = null })
const reason = ref('')
const loading = ref(false)
const listError = ref('')
const busy = ref(false)
const feedback = ref<{ text: string; error: boolean } | null>(null)
const { href: downloadHref, receipt: downloadReceipt, prepareDownload, clearDownload } = useShippingHistoryDownload('w217', () => props.factoryId)
const { preview, showPreview, closePreview } = useShippingWorkbookPreview<W217ExportRecord>(() => props.factoryId)
let loadRequest = 0

const filtered = computed(() => {
  const query = search.value.trim().toLowerCase()
  if (!query) return records.value
  return records.value.filter(record => [
    record.filename, record.title, record.truckHead, ...record.filingCodes, ...record.soNos, ...record.contractNos,
  ].some(value => value.toLowerCase().includes(query)))
})
const allSelected = computed(() => filtered.value.length > 0 && filtered.value.every(record => selectedIds.value.includes(record.id)))
const selected = computed(() => selectedIds.value.length === 1 ? records.value.find(record => record.id === selectedIds.value[0]) : undefined)
const viewing = computed(() => records.value.find(record => record.id === viewingId.value))
const createdTimes = computed(() => {
  const perSecond = new Map<string, number>()
  const perTimestamp = new Map<string, number>()
  for (const { createdAt } of records.value) {
    const second = createdAt.slice(0, 19)
    perSecond.set(second, (perSecond.get(second) ?? 0) + 1)
    perTimestamp.set(createdAt, (perTimestamp.get(createdAt) ?? 0) + 1)
  }
  return new Map(records.value.map(({ id, createdAt }) => {
    const second = createdAt.slice(0, 19)
    const time = ((perSecond.get(second) ?? 0) > 1 ? createdAt : second).replace('T', ' ')
    const label = (perTimestamp.get(createdAt) ?? 0) > 1 ? `${time} · ${id}` : time
    return [id, label]
  }))
})

watch(search, () => { selectedIds.value = [] })
watch(selectedIds, () => { confirmingDelete.value = false })

async function refresh() {
  const request = ++loadRequest
  loading.value = true
  listError.value = ''
  clearDownload()
  try {
    const next = await listW217Exports(props.factoryId)
    if (request !== loadRequest) return
    records.value = next
    const liveIds = new Set(next.map(record => record.id))
    selectedIds.value = selectedIds.value.filter(id => liveIds.has(id))
    if (!liveIds.has(viewingId.value)) viewingId.value = ''
  } catch (error) {
    if (request === loadRequest) listError.value = `读取导出记录失败：${getApiErrorMessage(error)}`
  } finally {
    if (request === loadRequest) loading.value = false
  }
}

function viewKey(record: W217ExportRecord) {
  return viewPrefix.value + record.id
}

watch([records, viewPrefix], () => {
  try {
    for (const record of records.value) {
      const key = viewKey(record)
      if (record.trackViews && window.localStorage.getItem(key) === '1') viewedKeys.value.add(key)
    }
  } catch { /* Keep the in-memory read state when storage is unavailable. */ }
}, { flush: 'sync' })

function markViewed(key: string) {
  viewedKeys.value.add(key)
  try { window.localStorage.setItem(key, '1') } catch { /* The current page still remembers the view. */ }
}

function syncViewed(event: StorageEvent) {
  if (event.newValue === '1' && event.key?.startsWith(viewPrefix.value)) viewedKeys.value.add(event.key)
}

onMounted(() => {
  window.addEventListener('storage', syncViewed)
  void refresh()
})
onUnmounted(() => window.removeEventListener('storage', syncViewed))
defineExpose({ refresh })

function joined(values: string[]) {
  return values.join(' / ') || '—'
}

function toggleRecord(id: string, event: Event) {
  const checked = (event.target as HTMLInputElement).checked
  selectedIds.value = checked ? [...selectedIds.value, id] : selectedIds.value.filter(value => value !== id)
}

function toggleAll(event: Event) {
  const checked = (event.target as HTMLInputElement).checked
  selectedIds.value = checked ? filtered.value.map(record => record.id) : []
}

function viewRecord(record: W217ExportRecord) {
  viewingId.value = record.id
  expanded.value = true
  if (record.trackViews) markViewed(viewKey(record))
}

async function runAction(failure: string, action: () => Promise<string | void>) {
  if (busy.value) return
  busy.value = true
  feedback.value = null
  clearDownload()
  try {
    const message = await action()
    feedback.value = message ? { text: message, error: false } : null
  } catch (error) {
    feedback.value = { text: `${failure}：${await getApiErrorMessageAsync(error)}`, error: true }
  } finally {
    busy.value = false
  }
}

function downloadRecord(record: W217ExportRecord) {
  return runAction('下载失败', async () => {
    const { factoryId, isCurrent, save } = prepareDownload(record.id)
    feedback.value = { text: `正在下载 ${record.filename}…`, error: false }
    const { blob, filename } = await downloadW217Export(factoryId, record.id)
    if (!isCurrent()) return
    await save(blob, filename || record.filename, 'w217')
  })
}

function showRenamedRecord(recordId: string, filename: string) {
  records.value = records.value.map(record => record.id === recordId ? { ...record, filename } : record)
  clearDownload()
  feedback.value = { text: `已改名为 ${filename}`, error: false }
}

function openRecord(record: W217ExportRecord) {
  if (busy.value) return
  feedback.value = null
  clearDownload()
  return showPreview(record, record.filename, () => previewW217Export(props.factoryId, record.id), () => { if (record.trackViews) markViewed(viewKey(record)) })
}

function removeSelected() {
  if (!selectedIds.value.length || busy.value) return
  if (!confirmingDelete.value) {
    confirmingDelete.value = true
    return
  }
  const ids = [...selectedIds.value]
  confirmingDelete.value = false
  return runAction('删除失败', async () => {
    const { deleted } = await deleteW217Exports(props.factoryId, ids)
    records.value = records.value.filter(record => !ids.includes(record.id))
    selectedIds.value = []
    await refresh()
    return `已删除 ${deleted} 份 W217 导出记录`
  })
}

function editException(record: W217ExportRecord) {
  feedback.value = null
  clearDownload()
  reason.value = record.exceptionReason
  editing.value = record
}

function saveException() {
  const record = editing.value
  if (!record) return
  return runAction('保存异常失败', async () => {
    const { exceptionReason } = await setW217ExportException(props.factoryId, record.id, reason.value)
    records.value = records.value.map(item => item.id === record.id ? { ...item, exceptionReason } : item)
    editing.value = null
    await refresh()
    return exceptionReason ? '已保存异常记录' : '已清除异常记录'
  })
}
</script>

<template>
  <section class="rounded-xl border border-emerald-100/80 bg-white p-3" aria-label="已导出 W 柜出货单">
    <div class="flex flex-wrap items-center justify-between gap-2">
      <div class="flex items-center gap-2">
        <h3 class="text-[13px] font-bold text-emerald-950">已导出 W 柜出货单</h3>
        <span class="rounded-full bg-emerald-50 px-2 py-0.5 text-[10px] font-semibold text-emerald-700">{{ filtered.length }}/{{ records.length }}</span>
      </div>
      <div class="flex flex-wrap items-center gap-2">
        <input v-model="search" type="search" aria-label="搜索 W217 导出记录" placeholder="搜索备案货号 / 文件名" class="h-7 w-[190px] rounded border border-emerald-200 bg-white px-2 text-[11px] text-slate-700 placeholder:text-slate-400 focus-visible:outline-2 focus-visible:outline-emerald-500">
        <button type="button" :disabled="!selected" class="h-7 rounded border border-slate-200 px-2 text-[11px] text-slate-600 disabled:opacity-40" @click="selected && viewRecord(selected)">查看文件</button>
        <button type="button" :disabled="!selected || busy" class="h-7 rounded border border-emerald-200 px-2 text-[11px] font-semibold text-emerald-700 disabled:opacity-40" @click="selected && openRecord(selected)">打开文件</button>
        <label v-if="!archiveOnly" class="inline-flex items-center gap-1 text-[10px] font-medium text-slate-500">
          <input type="checkbox" aria-label="全选 W217 导出记录" :checked="allSelected" :disabled="busy || !filtered.length" @change="toggleAll">
          全选
        </label>
        <button v-if="!archiveOnly" type="button" :disabled="!selectedIds.length || busy" class="h-7 rounded border border-rose-200 px-2 text-[11px] font-semibold text-rose-600 disabled:opacity-40" :class="{ 'bg-rose-50': confirmingDelete }" @click="removeSelected">
          {{ confirmingDelete ? `确认删除 ${selectedIds.length} 份` : '批量删除' }}
        </button>
        <button v-if="confirmingDelete" type="button" class="text-[11px] text-slate-600" @click="confirmingDelete = false">取消</button>
        <button type="button" :disabled="busy || loading" class="h-7 rounded border border-slate-200 px-2 text-[11px] text-slate-600 disabled:opacity-40" @click="refresh">刷新</button>
        <button type="button" :aria-expanded="expanded" aria-controls="w217-export-history" class="h-7 rounded border border-slate-200 px-2 text-[11px] text-slate-600" @click="expanded = !expanded">{{ expanded ? '收起' : '展开' }}</button>
      </div>
    </div>

    <p v-if="listError" role="alert" class="mt-2 text-[11px] text-rose-700">{{ listError }}</p>
    <ShippingDownloadFeedback v-if="downloadReceipt && !editing" :receipt="downloadReceipt" class="mt-2" />
    <div v-if="!editing && (feedback || downloadHref)" class="mt-2 flex flex-wrap items-center gap-x-2 text-[11px]">
      <p v-if="feedback" :role="feedback.error ? 'alert' : 'status'" :class="feedback.error ? 'text-rose-700' : busy ? 'text-slate-600' : 'text-emerald-700'">{{ feedback.text }}</p>
      <a v-if="downloadHref" :href="downloadHref" download target="_blank" rel="noopener" class="text-emerald-700 underline">使用浏览器下载</a>
    </div>

    <div v-show="expanded" id="w217-export-history" :aria-busy="loading">
      <div v-if="filtered.length" class="mt-2 overflow-x-auto" role="region" aria-label="W217 导出文件列表" tabindex="0">
        <table class="w-full min-w-[760px] text-left text-[11px]">
          <thead class="bg-emerald-50 text-emerald-900/70">
            <tr>
              <th scope="col" class="w-8 px-2 py-1.5"><span class="sr-only">选择</span></th>
              <th scope="col" class="px-2 py-1.5">文件名</th>
              <th scope="col" class="px-2 py-1.5">备案货号</th>
              <th scope="col" class="px-2 py-1.5">车号</th>
              <th scope="col" class="px-2 py-1.5">建表时间</th>
              <th scope="col" class="px-2 py-1.5">SO</th>
              <th scope="col" class="px-2 py-1.5">合同号</th>
              <th scope="col" class="px-2 py-1.5 text-right">操作</th>
            </tr>
          </thead>
          <tbody class="divide-y divide-emerald-50">
            <tr v-for="record in filtered" :key="record.id" class="hover:bg-emerald-50/50">
              <td class="px-2 py-1.5"><input type="checkbox" :aria-label="`选择 ${record.filename} ${createdTimes.get(record.id)}`" :checked="selectedIds.includes(record.id)" :disabled="busy" @change="toggleRecord(record.id, $event)"></td>
              <td class="max-w-[300px] px-2 py-1.5">
                <button type="button" :title="record.filename" class="inline-flex max-w-full items-center gap-1.5 font-semibold text-emerald-800 hover:underline" @click="viewRecord(record)">
                  <span v-if="record.trackViews && !viewedKeys.has(viewKey(record))" role="img" aria-label="新文件" title="新文件" class="size-2 shrink-0 rounded-full bg-rose-500"></span>
                  <span class="truncate">{{ record.filename }}</span>
                </button>
              </td>
              <td :title="joined(record.filingCodes)" class="max-w-[200px] truncate px-2 py-1.5 text-slate-600">{{ joined(record.filingCodes) }}</td>
              <td class="whitespace-nowrap px-2 py-1.5">{{ record.truckHead || '—' }}</td>
              <td class="whitespace-nowrap px-2 py-1.5 tabular-nums">{{ createdTimes.get(record.id) }}</td>
              <td :title="joined(record.soNos)" class="max-w-[180px] truncate px-2 py-1.5">{{ joined(record.soNos) }}</td>
              <td :title="joined(record.contractNos)" class="max-w-[180px] truncate px-2 py-1.5">{{ joined(record.contractNos) }}</td>
              <td class="whitespace-nowrap px-2 py-1.5 text-right">
                <button v-if="!archiveOnly" type="button" :disabled="busy || importDisabled" class="mr-2 text-emerald-700 disabled:opacity-40" @click="emit('import', record.id, record.filename)">导入</button>
                <button type="button" :disabled="busy" class="mr-2 text-emerald-700 disabled:opacity-40" @click="downloadRecord(record)">下载</button>
                <button type="button" class="mr-2 text-emerald-700" @click="viewRecord(record)">查看</button>
                <button type="button" :disabled="busy" class="mr-2 text-emerald-700 disabled:opacity-40" @click="openRecord(record)">打开</button>
                <ShippingExportRenameAction v-if="!archiveOnly" :filename="record.filename" :disabled="busy || loading"
                  :rename="filename => renameW217Export(factoryId, record.id, filename)" @renamed="showRenamedRecord(record.id, $event)" />
                <button v-if="!archiveOnly" type="button" :disabled="busy" :title="record.exceptionReason || '异常处理'" class="max-w-[100px] truncate rounded border border-rose-200 px-1.5 py-0.5 align-middle text-[10px] text-rose-600 disabled:opacity-40" @click="editException(record)">{{ record.exceptionReason || '异常' }}</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-else-if="loading" role="status" class="mt-2 text-[11px] text-slate-500">正在读取导出记录…</p>
      <p v-else-if="!listError" class="mt-2 text-[11px] text-slate-500">{{ records.length ? '没有符合搜索条件的记录。' : '暂无 W217 导出记录。' }}</p>

      <div v-if="viewing" class="mt-3 rounded-lg border border-emerald-100 bg-emerald-50/40 p-3 text-[11px]" aria-label="W217 导出文件详情" role="region">
        <dl class="grid gap-2 sm:grid-cols-3">
          <div><dt class="inline text-slate-500">文件名 </dt><dd class="inline">{{ viewing.filename }}</dd></div>
          <div><dt class="inline text-slate-500">表格名称 </dt><dd class="inline">{{ viewing.title || '—' }}</dd></div>
          <div><dt class="inline text-slate-500">车号 </dt><dd class="inline">{{ viewing.truckHead || '—' }}</dd></div>
          <div><dt class="inline text-slate-500">出货日期 </dt><dd class="inline">{{ viewing.sheetDate || '—' }}</dd></div>
          <div><dt class="inline text-slate-500">建表时间 </dt><dd class="inline break-all">{{ createdTimes.get(viewing.id) }}</dd></div>
          <div><dt class="inline text-slate-500">明细行数 </dt><dd class="inline">{{ viewing.lineCount }}</dd></div>
          <div><dt class="inline text-slate-500">备案货号 </dt><dd class="inline break-all">{{ joined(viewing.filingCodes) }}</dd></div>
          <div><dt class="inline text-slate-500">SO </dt><dd class="inline break-all">{{ joined(viewing.soNos) }}</dd></div>
          <div><dt class="inline text-slate-500">合同号 </dt><dd class="inline break-all">{{ joined(viewing.contractNos) }}</dd></div>
        </dl>
        <button type="button" class="mt-2 text-[11px] text-slate-600 hover:underline" @click="viewingId = ''">关闭查看</button>
      </div>
    </div>

    <ShippingWorkbookPreviewModal
      v-if="preview"
      :filename="preview.filename"
      :sheets="preview.sheets"
      :loading="preview.loading"
      :preview-error="preview.error"
      can-download
      :download-busy="busy"
      :status-message="feedback?.text"
      :download-receipt="downloadReceipt"
      :browser-download-href="shippingHistoryDownloadUrl('w217', factoryId, preview.record.id)"
      @close="closePreview"
      @download="downloadRecord(preview.record)"
    />

    <Dialog :open="!!editing" @update:open="!$event && !busy && (editing = null)">
      <DialogContent class="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>W217 异常处理</DialogTitle>
          <DialogDescription>{{ editing?.filename }}</DialogDescription>
        </DialogHeader>
        <form class="space-y-4" @submit.prevent="saveException">
          <label class="grid gap-1.5 text-sm">异常原因
            <textarea v-model="reason" :disabled="busy" maxlength="120" rows="3" class="rounded-md border border-emerald-200 px-2 py-1.5" />
          </label>
          <p v-if="feedback?.error" role="alert" class="text-[11px] text-rose-700">{{ feedback.text }}</p>
          <DialogFooter>
            <button type="button" :disabled="busy" class="rounded-md border border-slate-200 px-3 py-1.5 text-sm" @click="editing = null">取消</button>
            <button type="submit" :disabled="busy" class="rounded-md bg-emerald-700 px-3 py-1.5 text-sm font-medium text-white disabled:opacity-50">保存</button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  </section>
</template>
