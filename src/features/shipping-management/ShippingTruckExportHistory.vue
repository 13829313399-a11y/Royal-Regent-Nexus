<script setup lang="ts">
import { useShippingWorkbookPreview } from './useShippingWorkbookPreview'
import { computed, onDeactivated, onMounted, reactive, ref, watch } from 'vue'
import { AlertTriangle, Copy, Download, Trash2, X } from '@lucide/vue'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { getApiErrorMessage, getApiErrorMessageAsync } from '@/lib/http'
import { shippingHistoryDownloadUrl } from '@/api/shippingDownload'
import {
  deleteGeneratedDoc,
  downloadGeneratedDocAttachment,
  getGeneratedDoc,
  listGeneratedDocs,
  previewGeneratedDoc,
  updateGeneratedDocHeader,
  type GeneratedDoc,
  type TruckCargoType,
} from '@/api/shippingMail'
import ShippingWorkbookPreviewModal from './ShippingWorkbookPreviewModal.vue'
import ShippingDownloadFeedback from './ShippingDownloadFeedback.vue'
import { useShippingHistoryDownload } from './useShippingHistoryDownload'
import { useShippingDocumentCopy } from './useShippingDocumentCopy'
import ShippingCopySetup from './ShippingCopySetup.vue'

const props = defineProps<{ factoryId: string; refreshKey?: number }>()
const emit = defineEmits<{ notify: [message: string]; 'import-doc': [docId: string] }>()

const docs = ref<GeneratedDoc[]>([])
const loading = ref(false)
const busy = ref(false)
const message = ref('')
const { href: downloadHref, receipt: downloadReceipt, prepareDownload, clearDownload } = useShippingHistoryDownload('generated', () => props.factoryId)
const selected = ref<string[]>([])
const { copyDocuments, copySetup } = useShippingDocumentCopy('truck', () => props.factoryId, busy, message, clearDownload)
const viewedDocs = ref<Record<string, string>>({})
const exceptionDoc = ref<GeneratedDoc | null>(null)
const exceptionType = ref<'short' | 'damaged' | ''>('')
const exceptionStep = ref<'exchange' | 'material' | 'carton' | ''>('')
const exceptionNote = ref('')
const exceptionQuantities = reactive({ exchange: '', material: '', carton: '' })
const exceptionRemark = ref('')
const exceptionQuantity = computed({
  get: () => exceptionQuantities[exceptionStep.value as 'exchange' | 'material' | 'carton'] ?? '',
  set: (value: string) => { if (exceptionStep.value) exceptionQuantities[exceptionStep.value] = value },
})
const exceptionContractNo = ref('')
const exceptionPlate = ref('')
const exceptionSaving = ref(false)
const exceptionStatuses = ref<Record<string, { type: string; step: string; note: string; quantity?: string; quantities?: Record<string, string>; remark?: string; contractNo?: string; plate?: string }>>({})
const { preview, showPreview, closePreview } = useShippingWorkbookPreview<GeneratedDoc>(() => props.factoryId)
const renameDoc = ref<GeneratedDoc | null>(null)
const renameForm = ref<{ filenameOverride: string; cargoType: TruckCargoType } | null>(null)
const renameError = ref('')
const renameSaving = ref(false)
let renameRequest = 0
onDeactivated(() => {
  renameRequest++
  renameDoc.value = null
})
let renameTrigger: HTMLElement | null = null

async function openRename(doc: GeneratedDoc, event: MouseEvent) {
  if (renameSaving.value) return
  const request = ++renameRequest
  renameTrigger = event.currentTarget as HTMLElement
  renameForm.value = null
  renameError.value = ''
  renameDoc.value = doc
  try {
    const { header } = await getGeneratedDoc(props.factoryId, doc.id)
    if (request !== renameRequest) return
    renameForm.value = {
      filenameOverride: String(header.filenameOverride ?? ''),
      cargoType: header.cargoType === '柜货' ? '柜货' : '散货',
    }
  } catch (error) {
    if (request === renameRequest) renameError.value = `读取失败：${getApiErrorMessage(error)}`
  }
}

function closeRename() {
  if (renameSaving.value) return
  renameRequest += 1
  renameDoc.value = null
}

function restoreRenameFocus(event: Event) {
  if (renameTrigger?.isConnected) {
    event.preventDefault()
    renameTrigger.focus({ preventScroll: true })
  }
  renameTrigger = null
}

async function saveRename() {
  const doc = renameDoc.value
  const form = renameForm.value
  if (!doc || !form || renameSaving.value) return
  const request = renameRequest
  renameSaving.value = true
  renameError.value = ''
  try {
    const { filename } = await updateGeneratedDocHeader(props.factoryId, doc.id, { ...form })
    docs.value = docs.value.map(record => record.id === doc.id ? { ...record, filename } : record)
    if (request === renameRequest) renameDoc.value = null
    clearDownload()
    message.value = `已保存 ${filename}`
    emit('notify', message.value)
  } catch (error) {
    if (request === renameRequest) renameError.value = `保存失败：${getApiErrorMessage(error)}`
  } finally {
    renameSaving.value = false
  }
}

function viewedKey(id: string) {
  return `shipping-truck-export-viewed:${props.factoryId}:${id}`
}

function knownKey() {
  return `shipping-truck-export-known:${props.factoryId}`
}

function isNewDoc(doc: GeneratedDoc) {
  return viewedDocs.value[doc.id] !== doc.created_at
}

function markViewed(doc: GeneratedDoc) {
  window.localStorage.setItem(viewedKey(doc.id), doc.created_at)
  viewedDocs.value = { ...viewedDocs.value, [doc.id]: doc.created_at }
}

function exceptionKey(id: string) {
  return `shipping-truck-exception:${props.factoryId}:${id}`
}

function loadExceptionStatuses() {
  const next: Record<string, { type: string; step: string; note: string }> = {}
  for (const doc of docs.value) {
    try {
      const raw = window.localStorage.getItem(exceptionKey(doc.id))
      if (raw) next[doc.id] = JSON.parse(raw)
    } catch {
      // ignore malformed status
    }
  }
  exceptionStatuses.value = next
}

const exceptionQuantityLabel = computed(() => exceptionStep.value === 'exchange' ? '换货数量' : exceptionStep.value === 'material' ? '补料数量' : exceptionStep.value === 'carton' ? '补纸箱数量' : '数量')

function exceptionLabel(doc: GeneratedDoc) {
  const status = exceptionStatuses.value[doc.id]
  if (!status) return ''
  const type = status.type === 'short' ? '少货' : status.type === 'damaged' ? '破损' : '异常'
  const step = status.step === 'exchange' ? '进行换货' : status.step === 'material' ? '补料' : status.step === 'carton' ? '补纸箱' : ''
  const quantityValue = status.quantities?.[status.step] || status.quantity || ''
  const quantity = quantityValue ? ` · 数量 ${quantityValue}` : ''
  return step ? `${type} → ${step}${quantity}` : `${type}${quantity}`
}

async function openException(doc: GeneratedDoc) {
  exceptionDoc.value = doc
  const status = exceptionStatuses.value[doc.id]
  exceptionType.value = (status?.type as 'short' | 'damaged' | undefined) || ''
  exceptionStep.value = (status?.step as 'exchange' | 'material' | 'carton' | undefined) || ''
  exceptionNote.value = status?.note || ''
  exceptionRemark.value = status?.remark || ''
  exceptionQuantities.exchange = String(status?.quantities?.exchange || (status?.step === 'exchange' ? status?.quantity : '') || '')
  exceptionQuantities.material = String(status?.quantities?.material || (status?.step === 'material' ? status?.quantity : '') || '')
  exceptionQuantities.carton = String(status?.quantities?.carton || (status?.step === 'carton' ? status?.quantity : '') || '')
  exceptionContractNo.value = ''
  exceptionPlate.value = ''
  try {
    const detail = await getGeneratedDoc(props.factoryId, doc.id)
    exceptionContractNo.value = String(detail.header?.contractNo || '')
    exceptionPlate.value = String(detail.header?.plate || '')
  } catch {
    // leave fields blank if detail cannot be loaded
  }
}

async function saveException() {
  if (!exceptionDoc.value || (!exceptionType.value && !exceptionContractNo.value && !exceptionPlate.value)) return
  exceptionSaving.value = true
  try {
    const stepLabel = exceptionStep.value === 'exchange' ? '换货' : exceptionStep.value === 'material' ? '补料' : exceptionStep.value === 'carton' ? '补纸箱' : ''
    const quantityValue = exceptionQuantity.value.trim()
    const remark = exceptionRemark.value.trim() || `${stepLabel}${quantityValue}`
    const result = await updateGeneratedDocHeader(props.factoryId, exceptionDoc.value.id, {
      contractNo: exceptionContractNo.value,
      plate: exceptionPlate.value,
      remark,
    })
    const status = {
      type: exceptionType.value,
      step: exceptionStep.value,
      note: exceptionNote.value.trim(),
      quantity: exceptionQuantity.value.trim(),
      quantities: { ...exceptionQuantities },
      remark,
      contractNo: exceptionContractNo.value,
      plate: exceptionPlate.value,
    }
    window.localStorage.setItem(exceptionKey(exceptionDoc.value.id), JSON.stringify(status))
    exceptionStatuses.value = { ...exceptionStatuses.value, [exceptionDoc.value.id]: status }
    await load()
    message.value = `已保存 ${result.filename} 的异常处理`
    emit('notify', message.value)
    exceptionDoc.value = null
  } catch (error) {
    message.value = `保存失败：${getApiErrorMessage(error)}`
  } finally {
    exceptionSaving.value = false
  }
}

async function load() {
  loading.value = true
  clearDownload()
  try {
    docs.value = await listGeneratedDocs(props.factoryId, 'truck_export')
    selected.value = selected.value.filter((id) => docs.value.some((doc) => doc.id === id))
    loadExceptionStatuses()
    const firstVisit = window.localStorage.getItem(knownKey()) === null
    if (firstVisit) {
      const recentCutoff = Date.now() - 30 * 60 * 1000
      for (const doc of docs.value) {
        const created = Date.parse(doc.created_at)
        if (Number.isFinite(created) && created < recentCutoff) {
          window.localStorage.setItem(viewedKey(doc.id), doc.created_at)
        }
      }
      viewedDocs.value = Object.fromEntries(docs.value.map((doc) => {
        const stored = window.localStorage.getItem(viewedKey(doc.id))
        return [doc.id, stored || '']
      }))
      window.localStorage.setItem(knownKey(), '1')
    } else {
      viewedDocs.value = Object.fromEntries(docs.value.map((doc) => {
        const stored = window.localStorage.getItem(viewedKey(doc.id))
        if (!stored || stored === '1') {
          window.localStorage.setItem(viewedKey(doc.id), doc.created_at)
          return [doc.id, doc.created_at]
        }
        return [doc.id, stored]
      }))
    }
  } catch (error) {
    message.value = getApiErrorMessage(error)
  } finally {
    loading.value = false
  }
}

async function download(doc: GeneratedDoc) {
  if (busy.value) return
  busy.value = true
  message.value = `正在下载 ${doc.filename}…`
  const { factoryId, isCurrent, save } = prepareDownload(doc.id)
  try {
    const { blob, filename } = await downloadGeneratedDocAttachment(factoryId, doc.id)
    if (!isCurrent()) return
    const result = await save(blob, filename || doc.filename, 'truck')
    message.value = ''
    if (isCurrent()) emit('notify', result.message)
  } catch (error) {
    message.value = `下载失败：${await getApiErrorMessageAsync(error)}`
  } finally {
    if (!isCurrent()) message.value = ''
    busy.value = false
  }
}

function open(doc: GeneratedDoc) {
  if (busy.value) return
  message.value = ''
  clearDownload()
  return showPreview(doc, doc.filename, () => previewGeneratedDoc(props.factoryId, doc.id), () => markViewed(doc))
}

async function remove(doc: GeneratedDoc) {
  busy.value = true
  try {
    await deleteGeneratedDoc(props.factoryId, doc.id)
    await load()
    emit('notify', `已删除 ${doc.filename}`)
  } catch (error) {
    message.value = getApiErrorMessage(error)
  } finally {
    busy.value = false
  }
}

async function removeSelected() {
  if (!selected.value.length) return
  busy.value = true
  try {
    for (const id of [...selected.value]) {
      try { await deleteGeneratedDoc(props.factoryId, id) } catch { /* keep deleting */ }
    }
    selected.value = []
    await load()
    emit('notify', '已批量删除生成的车货表。')
  } finally {
    busy.value = false
  }
}

function toggleAll(event: Event) {
  selected.value = (event.target as HTMLInputElement).checked ? docs.value.map((doc) => doc.id) : []
}

watch(() => props.refreshKey, () => { void load() })
onMounted(load)
defineExpose({ refresh: load })
</script>

<template>
  <section class="rounded-xl border border-emerald-100/80 bg-white" aria-label="已生成车的出货单">
    <header class="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 px-4 py-2.5">
      <div class="flex items-center gap-2">
        <h3 class="text-[13px] font-bold text-slate-800">已生成车的出货单</h3>
        <span class="rounded-full bg-emerald-50 px-2 py-0.5 text-[10px] font-semibold text-emerald-700">{{ docs.length }}</span>
      </div>
      <div class="flex flex-wrap items-center gap-2">
        <label v-if="docs.length" class="inline-flex items-center gap-1 text-[10px] text-slate-500">
          <input type="checkbox" aria-label="全选已生成车表" :checked="docs.length > 0 && selected.length === docs.length" @change="toggleAll">
          全选
        </label>
        <button type="button" class="inline-flex h-7 items-center gap-1 rounded border border-emerald-200 px-2 text-[11px] font-semibold text-emerald-700 hover:bg-emerald-50 disabled:opacity-40"
          :disabled="!selected.length || busy || loading" title="复制勾选的 Excel 文件到剪贴板" @click="copyDocuments(selected)">
          <Copy class="size-3" />复制文档{{ selected.length ? ` (${selected.length})` : '' }}
        </button>
        <button type="button" class="h-7 rounded border border-rose-200 px-2 text-[11px] text-rose-600 disabled:opacity-40" :disabled="!selected.length || busy" @click="removeSelected">批量删除</button>
        <button type="button" class="h-7 rounded border border-slate-200 px-2 text-[11px] text-slate-600" :disabled="loading || busy" @click="load">刷新</button>
      </div>
    </header>
    <ShippingCopySetup v-if="copySetup" :reason="copySetup" class="mx-4" @close="copySetup = ''" />
    <ShippingDownloadFeedback v-if="downloadReceipt" :receipt="downloadReceipt" class="mx-4 mt-2" />
    <div v-if="message || downloadHref" class="flex flex-wrap items-center gap-x-2 px-4 py-1.5 text-[11px]">
      <p v-if="message" role="status" :class="busy ? 'text-slate-600' : message.startsWith('已') ? 'text-emerald-700' : 'text-rose-600'">{{ message }}</p>
      <a v-if="downloadHref" :href="downloadHref" download target="_blank" rel="noopener" class="text-emerald-700 underline">使用浏览器下载</a>
    </div>
    <div v-if="docs.length" class="divide-y divide-slate-100">
      <div v-for="doc in docs" :key="doc.id" class="flex flex-wrap items-center justify-between gap-2 px-4 py-2 text-[11px]">
        <label class="flex min-w-0 flex-1 items-center gap-2">
          <input type="checkbox" :aria-label="`选择 ${doc.filename}`" :checked="selected.includes(doc.id)" @change="selected.includes(doc.id) ? selected = selected.filter((id) => id !== doc.id) : selected = [...selected, doc.id]">
          <span v-if="isNewDoc(doc)" class="size-2 shrink-0 rounded-full bg-rose-500" :data-doc-id="doc.id" aria-label="新文件"></span>
          <span class="truncate font-semibold text-slate-700">{{ doc.filename }}</span>
          <span v-if="exceptionLabel(doc)" class="shrink-0 rounded-full bg-amber-50 px-1.5 py-0.5 text-[9px] font-semibold text-amber-700">{{ exceptionLabel(doc) }}</span>
        </label>
        <span class="tabular-nums text-slate-400">{{ doc.created_at.replace('T', ' ').slice(0, 16) }}</span>
        <div class="flex items-center gap-3">
          <button type="button" class="text-teal-700 disabled:opacity-40" :disabled="busy" :title="`将 ${doc.filename} 导入上方表格`" :aria-label="`导入 ${doc.filename} 到上方表格`" @click="emit('import-doc', doc.id)">导入</button>
          <button type="button" class="inline-flex items-center gap-1 text-emerald-700 disabled:opacity-40" :disabled="busy" @click="download(doc)"><Download class="size-3" />下载</button>
          <button type="button" class="text-emerald-700 disabled:opacity-40" :disabled="busy" @click="open(doc)">打开</button>
          <button type="button" class="text-teal-700 disabled:opacity-40" :disabled="busy || renameSaving" @click="openRename(doc, $event)">改名</button>
          <button type="button" class="text-emerald-700 hover:underline disabled:opacity-40" :disabled="busy || loading" :aria-label="`复制文档 ${doc.filename}`" title="复制此 Excel 文件到剪贴板" @click="copyDocuments([doc.id])">复制</button>
          <button type="button" class="inline-flex max-w-[180px] items-center gap-1 truncate text-amber-700 disabled:opacity-40" :class="exceptionStatuses[doc.id] ? 'font-semibold' : ''" :disabled="busy" :title="exceptionLabel(doc) || '异常处理'" @click="openException(doc)"><AlertTriangle class="size-3 shrink-0" /><span class="truncate">{{ exceptionLabel(doc) || '异常' }}</span></button>
          <button type="button" class="inline-flex items-center gap-1 text-rose-600 disabled:opacity-40" :disabled="busy" @click="remove(doc)"><Trash2 class="size-3" />删除</button>
        </div>
      </div>
    </div>
    <p v-else class="px-4 py-3 text-[11px] text-slate-400">暂无生成记录；导出一份车货表后会出现在这里。</p>

    <Dialog :open="Boolean(renameDoc)" @update:open="open => { if (!open) closeRename() }">
      <DialogContent class="gap-2" :show-close-button="!renameSaving" @close-auto-focus="restoreRenameFocus">
        <DialogTitle>修改车货单文件名</DialogTitle>
        <DialogDescription class="break-all">{{ renameDoc?.filename }}</DialogDescription>
        <form class="mt-2 space-y-4" @submit.prevent="saveRename">
          <template v-if="renameForm">
            <label class="block text-xs font-medium text-slate-700">货类
              <select v-model="renameForm.cargoType" :disabled="renameSaving" class="mt-1 h-9 w-full rounded-lg border border-slate-200 bg-white px-2 text-sm">
                <option value="散货">散货</option>
                <option value="柜货">柜货</option>
              </select>
            </label>
            <label class="block text-xs font-medium text-slate-700">文件名
              <input v-model="renameForm.filenameOverride" :disabled="renameSaving" type="text" placeholder="留空恢复自动命名" class="mt-1 h-9 w-full rounded-lg border border-slate-200 bg-white px-2 text-sm">
            </label>
          </template>
          <p v-else-if="!renameError" role="status" class="text-xs text-slate-600">正在读取车货单…</p>
          <p v-if="renameError" role="alert" class="text-xs text-rose-700">{{ renameError }}</p>
          <div class="flex justify-end gap-2">
            <button type="button" :disabled="renameSaving" class="h-8 rounded-lg border border-slate-200 px-3 text-xs font-semibold disabled:opacity-40" @click="closeRename">取消</button>
            <button type="submit" :disabled="!renameForm || renameSaving" class="h-8 rounded-lg bg-emerald-700 px-3 text-xs font-semibold text-white disabled:opacity-40">{{ renameSaving ? '保存中…' : '保存' }}</button>
          </div>
        </form>
      </DialogContent>
    </Dialog>

    <div v-if="exceptionDoc" class="fixed inset-0 z-50 flex items-start justify-center bg-slate-900/40 p-4 pt-16" @click.self="exceptionDoc = null">
      <section class="w-full max-w-lg rounded-xl border border-amber-200 bg-white shadow-2xl" aria-label="车的异常处理">
        <header class="flex items-center justify-between border-b border-amber-100 bg-amber-50 px-4 py-2.5">
          <div>
            <h3 class="text-[13px] font-bold text-amber-900">车的异常处理</h3>
            <p class="mt-0.5 truncate text-[10px] text-amber-700">{{ exceptionDoc.filename }}</p>
          </div>
          <button type="button" class="text-slate-500" aria-label="关闭" @click="exceptionDoc = null"><X class="size-4" /></button>
        </header>
        <div class="space-y-4 p-4">
          <div class="grid grid-cols-2 gap-2">
            <label class="block text-[11px] font-semibold text-slate-600">合同号<input v-model="exceptionContractNo" class="mt-1 h-9 w-full rounded-lg border border-slate-200 px-2 text-[12px]"></label>
            <label class="block text-[11px] font-semibold text-slate-600">车牌<input v-model="exceptionPlate" class="mt-1 h-9 w-full rounded-lg border border-slate-200 px-2 text-[12px]"></label>
          </div>
          <div>
            <p class="text-[11px] font-semibold text-slate-600">异常情况</p>
            <div class="mt-1 flex flex-wrap gap-2">
              <button type="button" class="rounded-lg border px-3 py-1.5 text-[11px] font-semibold" :class="exceptionType === 'short' ? 'border-amber-400 bg-amber-50 text-amber-800' : 'border-slate-200 text-slate-600'" @click="exceptionType = 'short'">少货（漏装货）</button>
              <button type="button" class="rounded-lg border px-3 py-1.5 text-[11px] font-semibold" :class="exceptionType === 'damaged' ? 'border-amber-400 bg-amber-50 text-amber-800' : 'border-slate-200 text-slate-600'" @click="exceptionType = 'damaged'">纸箱有破损</button>
            </div>
          </div>
          <div>
            <p class="text-[11px] font-semibold text-slate-600">处理流程</p>
            <div class="mt-1 flex flex-wrap gap-2">
              <button type="button" class="rounded-lg border px-3 py-1.5 text-[11px] font-semibold" :class="exceptionStep === 'exchange' ? 'border-emerald-400 bg-emerald-50 text-emerald-800' : 'border-slate-200 text-slate-600'" @click="exceptionStep = 'exchange'">1. 进行换货</button>
              <button type="button" class="rounded-lg border px-3 py-1.5 text-[11px] font-semibold" :class="exceptionStep === 'material' ? 'border-emerald-400 bg-emerald-50 text-emerald-800' : 'border-slate-200 text-slate-600'" @click="exceptionStep = 'material'">2. 补料</button>
              <button type="button" class="rounded-lg border px-3 py-1.5 text-[11px] font-semibold" :class="exceptionStep === 'carton' ? 'border-emerald-400 bg-emerald-50 text-emerald-800' : 'border-slate-200 text-slate-600'" @click="exceptionStep = 'carton'">3. 补纸箱</button>
            </div>
          </div>
          <label v-if="exceptionStep" class="block text-[11px] font-semibold text-slate-600">{{ exceptionQuantityLabel }}
            <input v-model="exceptionQuantity" type="number" min="0" step="1" placeholder="请输入数量" class="mt-1 h-9 w-full rounded-lg border border-slate-200 px-2 text-[12px]">
          </label>
          <label class="block text-[11px] font-semibold text-slate-600">表格备注
            <input v-model="exceptionRemark" :placeholder="`${exceptionStep === 'exchange' ? '换货' : exceptionStep === 'material' ? '补料' : exceptionStep === 'carton' ? '补纸箱' : ''}${exceptionQuantity}`" class="mt-1 h-9 w-full rounded-lg border border-slate-200 px-2 text-[12px]">
          </label>
          <label class="block text-[11px] font-semibold text-slate-600">备注
            <input v-model="exceptionNote" placeholder="异常数量、补料说明" class="mt-1 h-9 w-full rounded-lg border border-slate-200 px-2 text-[12px]">
          </label>
          <div class="flex justify-end gap-2">
            <button type="button" class="h-8 rounded-lg border border-slate-200 px-3 text-[11px] font-semibold text-slate-600" @click="exceptionDoc = null">取消</button>
            <button type="button" class="h-8 rounded-lg bg-amber-600 px-3 text-[11px] font-semibold text-white disabled:opacity-40" :disabled="exceptionSaving" @click="saveException">{{ exceptionSaving ? '保存中…' : '保存异常处理' }}</button>
          </div>
        </div>
      </section>
    </div>

    <ShippingWorkbookPreviewModal
      v-if="preview"
      :filename="preview.filename"
      :sheets="preview.sheets"
      :loading="preview.loading"
      :preview-error="preview.error"
      can-download
      :download-busy="busy"
      :status-message="message"
      :download-receipt="downloadReceipt"
      :browser-download-href="shippingHistoryDownloadUrl('generated', factoryId, preview.record.id)"
      @close="closePreview"
      @download="download(preview.record)"
    />
  </section>
</template>
