<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { Camera, ChevronDown, Image as ImageIcon, X } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { QA_FACTORY_LABEL } from '../catalog'
import type { ApplicationScope } from './factory'
import { applicationFileName, applicationTime, type ApplicationRecord } from './applicationRecords'
import { applicationOptions } from './applicationOptions'
import ApplicationOptionField from './ApplicationOptionField.vue'
import { photoDocumentProblem, type PhotoDocuments } from './photoDocuments'
import type { ApplicationForm } from './application'
import { encodeTransportPhoto, photoCaptionLimit, photoGroups, photoLimit, photoNoteLimit, readTransportPhoto, validPhotoCaption, validPhotoNotes, type PhotoGroup, type PhotoNotes, type TransportPhoto } from './transportPhotos'
import TransportPhotoReview from './TransportPhotoReview.vue'
import TransportPhoneCapture from './TransportPhoneCapture.vue'
import { localPhoneRelay, setPhonePaused } from './phonePreference'
import { usePhoneInbox } from './usePhoneInbox'

const props = withDefaults(defineProps<{
  remaining: number; pendingReport?: boolean; form: ApplicationForm; numberPreview?: string
  scope?: ApplicationScope; documents?: PhotoDocuments; open?: boolean; standby?: boolean
}>(), { open: true })
const emit = defineEmits<{ close: []; add: [photos: TransportPhoto[], notes?: PhotoNotes]; status: [active: boolean, count: number, message: string, waiting: boolean]
  pause: []; halt: []; started: [] }>()
const groups = ['第一组', '第二组'] as const
type Group = typeof groups[number]
// Untagged photos belong to the first group, including old records.
const batch = computed(() => [
  ...pending.value.第一组,
  ...pending.value.第二组.map(photo => ({ ...photo, group: 2 as const })),
])
const customer = ref('')
const customerOptions = props.scope && applicationOptions(props.scope, 'customer')
const saving = ref(false)
const matches = (value: string) => !customer.value || customerOptions?.idFor(value) === customerOptions?.idFor(customer.value)
const records = computed(() => props.documents?.records.filter(record => matches(record.form.customer)) ?? [])
const problem = (record: ApplicationRecord) => photoDocumentProblem(record, props.documents?.editing, !!props.documents?.dirty)
const current = records.value.find(record => record.workbookId === props.documents?.editing?.workbookId && !problem(record))
const destination = ref(current?.workbookId ?? (props.pendingReport && records.value.some(r => !problem(r)) ? '' : 'draft'))
const draft = computed(() => destination.value === 'draft' && matches(props.form.customer))
const target = computed(() => records.value.find(record => record.workbookId === destination.value && !problem(record)))
const selected = computed(() => target.value?.form ?? (draft.value ? props.form : undefined))
const capacity = computed(() => target.value
  ? photoLimit - (target.value.photoCount ?? target.value.form.transportPhotos?.length ?? 0)
  : draft.value ? props.remaining : 0)
const available = computed(() => capacity.value - batch.value.length)
const { isolated, separate, selectedId, documents: choices, queue, pending, notes, saved, trayFor, draftSaved, resolveMissing } = usePhoneInbox(props, destination, problem)
const recovery = ref<{ id: string; to: string }>()
const newNotes = computed(() => {
  const result: PhotoNotes = {}
  for (const id of photoGroups) {
    const text = notes.value[groups[id - 1]!].trim()
    if (text) result[id] = text
  }
  return result
})
const changedDocument = ref(false)
const hasPendingContent = computed(() => !!(batch.value.length || Object.keys(newNotes.value).length))
const showTips = ref(false)
const gallery = ref<HTMLElement>()
function remainingNoteSpace(id: PhotoGroup, includePending = false) {
  const existing = selected.value?.transportPhotoNotes?.[id]
  const used = [existing, includePending && newNotes.value[id]].filter(Boolean).join('\n')
  return Math.max(0, photoNoteLimit - used.length - (used ? 1 : 0))
}
const phoneNoteLimits = computed(() => ({ 1: remainingNoteSpace(1, true), 2: remainingNoteSpace(2, true) }))
const noteProblem = computed(() => {
  for (const id of photoGroups) {
    const kind = groups[id - 1]!
    const invalid = pending.value[kind].findIndex(photo => !validPhotoCaption(photo.caption ?? ''))
    if (invalid >= 0) return kind + '产品图 ' + (invalid + 1) + ' 备注请控制在 ' + photoCaptionLimit + ' 字以内，并去除特殊控制字符。'
    if (newNotes.value[id] && !pending.value[kind].length) return '请为' + kind + '添加照片或清空该组备注。'
    if ((newNotes.value[id]?.length ?? 0) > remainingNoteSpace(id)) return kind + '备注过长，请缩短。'
  }
  return validPhotoNotes(newNotes.value) ? '' : '请检查照片备注中的特殊字符。'
})
const number = computed(() => selected.value?.reportNumber.trim() || (draft.value ? props.numberPreview || '待生成' : '未填写'))
const draftName = computed(() => [props.form.customer.trim(), [props.form.product.trim(), props.form.sku.trim()].filter(Boolean).join(' / ')].filter(Boolean).join(' · '))
const draftLabel = computed(() => ['当前填写的申请单（草稿）', draftName.value].filter(Boolean).join(' · '))
const files = ref<HTMLInputElement>()
const camera = ref<HTMLInputElement>()
const video = ref<HTMLVideoElement>()
const group = ref<Group>(groups[0])
const phone = ref<Group>()
const phonePanel = ref(false)
const phoneHost = ref<HTMLElement>()
const capture = ref<InstanceType<typeof TransportPhoneCapture>>()
const connected = ref(false)
const waiting = ref(false)
const listening = computed(() => isolated.value && (connected.value || waiting.value))
const ended = ref('')
const catalog = computed(() => isolated.value ? [...choices.value.values()].map(({ doc }) => doc) : undefined)
const phoneResult = ref('')
const dragging = ref<Group>()
const reviewing = ref<{ group: Group; index: number; photo: TransportPhoto }>()
const error = ref('')
const reading = ref(false)
const blocked = computed(() => !selected.value || reading.value || saving.value || !batch.value.length
  || available.value < 0 || !!noteProblem.value)

watch([listening, waiting, queue, ended], () => emit('status', listening.value,
  queue.value.length, ended.value, waiting.value), { flush: 'sync' })
watch(() => props.standby, enabled => {
  if (!enabled || phone.value || !props.documents) return
  separate()
  ended.value = ''
  phone.value = groups[0]
}, { immediate: true })
function stopPhone(message = '') {
  waiting.value = connected.value = phonePanel.value = false
  phone.value = undefined
  ended.value = message
  emit('halt')
}
function closeDialog() {
  if (saving.value || reading.value) return
  if (!listening.value && !props.standby) stopPhone()
  if (filming.value) stopCamera()
  reviewing.value = undefined
  phonePanel.value = false
  emit('close')
}
function selectInbox(key: string) {
  customer.value = ''
  destination.value = key
}
function reviewInbox() {
  phonePanel.value = false
  const next = queue.value.find(item => item.key)
  if (next?.key && !hasPendingContent.value) selectInbox(next.key)
  backToGallery()
}
watch(() => props.open, open => {
  if (open) reviewInbox()
  else phonePanel.value = false
})
function confirmRecovery() {
  if (!recovery.value) return
  const { id, to } = recovery.value
  recovery.value = undefined
  error.value = resolveMissing(id, to) ? '' : '文档已变更或容量不足，请重新核对。'
}
defineExpose({ stopPhone, draftSaved })

function clearRemovedFilter(ids: string[]) {
  if (customerOptions && ids.includes(customerOptions.idFor(customer.value))) customer.value = ''
}

// Changing filters or receiving a storage update must never silently redirect a pending batch.
watch(customer, () => {
  destination.value = ''
  error.value = ''
}, { flush: 'sync' })
watch(hasPendingContent, pending => {
  if (!pending) changedDocument.value = false
})
watch(destination, (value, previous) => {
  recovery.value = undefined
  if (!isolated.value && previous && hasPendingContent.value) changedDocument.value = true
  if (!isolated.value) phone.value = undefined
  phoneResult.value = ''
  if (value) error.value = ''
})
watch(selected, value => {
  if (!value && destination.value && !saving.value) {
    destination.value = ''
    error.value = '文档已变更，请重新选择。'
  }
})
const filming = ref(false)
const ready = ref(false)
let stream: MediaStream | undefined
let request = 0
let disposed = false
let scrollTop = 0

function backToGallery() {
  void nextTick(() => {
    if (gallery.value) gallery.value.scrollTop = scrollTop
  })
}

function stopCamera() {
  request++
  stream?.getTracks().forEach(track => track.stop())
  stream = undefined
  if (video.value) video.value.srcObject = null
  filming.value = ready.value = false
  if (!disposed) backToGallery()
}

onBeforeUnmount(() => {
  disposed = true
  stopCamera()
})

function cameraError() {
  stopCamera()
  error.value = '无法使用相机，请检查相机权限或选择本机照片。'
}

function receiveFromPhone(photos: TransportPhoto[], incoming: PhotoNotes, id?: string) {
  const choice = id && choices.value.get(id)
  if (!phone.value || (saving.value && id === selectedId.value)) return
  if (isolated.value && !choice) return
  if (!choice && !selected.value) return
  if (photos.length > (choice ? choice.doc.limit : available.value)
    || !validPhotoNotes(incoming, choice ? choice.doc.noteLimits : phoneNoteLimits.value)) return
  const tray = trayFor(id ?? '')
  const received: string[] = []
  for (const id of photoGroups) {
    const kind = groups[id - 1]!
    const items = photos.filter(photo => photo.group === id)
    if (!items.length) continue
    tray.pending[kind] = [...tray.pending[kind], ...items.map(({ src, width, height, caption }) =>
      ({ src, width, height, ...(caption && { caption }) }))]
    const note = incoming[id]?.trim()
    if (note) tray.notes[kind] = [tray.notes[kind].trim(), note].filter(Boolean).join('\n')
    received.push(kind + '已收到 ' + items.length + ' 张照片' + (note || items.some(p => p.caption) ? '和备注' : ''))
  }
  if (choice && (phonePanel.value || !props.open)) selectInbox(choice.key)
  phoneResult.value = (choice ? choice.doc.label + ' · ' : '') + received.join('，') + '。'
}

async function openCamera(target: Group, localOnly = false) {
  if (localOnly) stopPhone()
  group.value = target
  error.value = ''
  phoneResult.value = ''
  phonePanel.value = false
  if (camera.value && 'capture' in camera.value && window.matchMedia?.('(pointer: coarse)').matches) {
    camera.value.click()
    return
  }
  scrollTop = gallery.value?.scrollTop ?? 0
  if (!localOnly && props.scope && localPhoneRelay()) {
    const alreadyListening = !!phone.value
    if (!phone.value && setPhonePaused(props.scope, false)) emit('started')
    separate()
    ended.value = ''
    phone.value = target
    phonePanel.value = true
    if (alreadyListening) {
      await nextTick()
      await capture.value?.chooseTarget()
    }
    return
  }
  if (!navigator.mediaDevices?.getUserMedia) return cameraError()
  const id = ++request
  filming.value = true
  try {
    const source = await navigator.mediaDevices.getUserMedia({ video: { facingMode: { ideal: 'environment' } }, audio: false })
    if (id !== request || !video.value) {
      source.getTracks().forEach(track => track.stop())
      return
    }
    stream = source
    video.value.srcObject = source
    await video.value.play()
  } catch {
    if (id === request) cameraError()
  }
}

function takePhoto() {
  const frame = video.value
  if (!frame || !ready.value || available.value < 1) return
  try {
    const photo = encodeTransportPhoto(frame, frame.videoWidth, frame.videoHeight)
    pending.value[group.value] = [...pending.value[group.value], photo]
  } catch {
    error.value = '拍照失败，请重试或选择本机照片。'
  } finally {
    stopCamera()
  }
}

function openFiles(target: Group) {
  group.value = target
  files.value?.click()
}

function selectPhotos(event: Event) {
  const input = event.target as HTMLInputElement
  const selection = Array.from(input.files ?? [])
  input.value = ''
  void addFiles(group.value, selection)
}

async function addFiles(target: Group, selection: File[]) {
  dragging.value = undefined
  if (!selection.length || reading.value || saving.value || filming.value || reviewing.value) return
  if (!selected.value) {
    error.value = '请先选择文档。'
    return
  }
  if (selection.length > available.value) {
    error.value = '本次最多还可添加 ' + Math.max(0, available.value) + ' 张，请重新选择。'
    return
  }
  reading.value = true
  error.value = ''
  let failed = 0
  for (const file of selection) {
    try {
      const photo = await readTransportPhoto(file)
      if (!disposed) pending.value[target] = [...pending.value[target], { ...photo }]
    } catch {
      failed++
    }
    if (disposed) return
  }
  if (failed) error.value = failed + ' 张照片无法读取，请改用 JPG、PNG 或 WebP 图片。'
  reading.value = false
}

function remove(target: Group, index: number) {
  phoneResult.value = ''
  pending.value[target] = pending.value[target].filter((_, i) => i !== index)
  error.value = ''
}

function review(target: Group, index: number, photo: TransportPhoto) {
  scrollTop = gallery.value?.scrollTop ?? 0
  reviewing.value = { group: target, index, photo }
}

function finishReview(photo?: TransportPhoto) {
  if (!reviewing.value) return
  const { group, index } = reviewing.value
  if (photo) pending.value[group] = pending.value[group].map((original, i) => i === index ? photo : original)
  reviewing.value = undefined
  backToGallery()
}

async function confirm() {
  if (blocked.value) return
  const photos = batch.value.map<TransportPhoto>(({ caption, ...image }) => ({
    ...image, fitVersion: 2, ...(caption?.trim() && { caption: caption.trim() }),
  }))
  const id = selectedId.value
  if (target.value && props.documents) {
    saving.value = true
    error.value = ''
    try {
      const updated = await props.documents.save(target.value, photos, newNotes.value)
      saved(id, updated?.workbookId)
      if (updated) destination.value = updated.workbookId
      phoneResult.value = ''
      emit('close')
    } catch (reason) {
      if (!target.value) destination.value = ''
      error.value = reason instanceof Error ? reason.message : '无法保存照片，请重试。'
    } finally {
      saving.value = false
    }
    return
  }
  if (!draft.value) return
  if (Object.keys(newNotes.value).length) emit('add', photos, newNotes.value)
  else emit('add', photos)
  saved(id)
  phoneResult.value = ''
}
</script>

<template>
  <!-- The receiver belongs to this application, not to the modal's lifetime. -->
  <Teleport :to="phoneHost ?? 'body'">
    <TransportPhoneCapture v-if="phone && scope" ref="capture" :background="!phoneHost || !phonePanel" :scope="scope" :group="groups.indexOf(phone) + 1"
      :standby="standby" :limit="available" :note-limits="phoneNoteLimits" :number="number" :documents="catalog" :initial="selectedId || undefined"
      @back="stopPhone(); reviewInbox()" @camera="openCamera(phone, true)" @receive="receiveFromPhone"
      @paired="connected = $event" @waiting="waiting = $event" @pause="emit('pause')" @review="reviewInbox"
      @ended="message => { if (!phonePanel) stopPhone(message); else { waiting = connected = false; emit('halt') } }">
      <div class="space-y-2 rounded-lg border border-teal-100 bg-teal-50 p-3 text-teal-900">
        <p role="status" class="wrap-anywhere">{{ phoneResult }}</p>
        <div v-for="kind in groups" :key="kind" class="flex flex-wrap items-center gap-1.5">
          <span class="w-24 text-xs">{{ kind }} · {{ pending[kind].length }} 张</span>
          <figure v-for="(image, i) in pending[kind]" :key="i" class="flex items-center gap-2" :class="{ 'w-full': image.caption }">
            <img :src="image.src" :alt="kind + '产品图 ' + (i + 1)" class="size-10 shrink-0 rounded border border-teal-100 bg-white object-contain" />
            <figcaption v-if="image.caption" class="min-w-0 text-xs whitespace-pre-wrap wrap-anywhere">{{ image.caption }}</figcaption>
          </figure>
          <p v-if="notes[kind]" class="w-full whitespace-pre-wrap wrap-anywhere text-xs">{{ kind }}备注　{{ notes[kind] }}</p>
        </div>
        <p v-if="queue.length > 1">共 {{ queue.length }} 份文档待核对，请逐份保存。</p>
      </div>
    </TransportPhoneCapture>
  </Teleport>
  <Dialog :open="open" @update:open="value => !value && closeDialog()">
    <DialogContent class="w-[calc(100vw-1.25rem)] max-w-[786px] gap-0 rounded-xl bg-white p-0 text-slate-900 sm:rounded-xl"
      :show-close-button="!saving" @close-auto-focus.prevent @dragover.prevent @drop.prevent>
      <header class="flex shrink-0 items-start justify-between gap-2 px-4 pt-4 pr-14 sm:px-6 sm:pt-5 sm:pr-16">
        <div>
          <p class="text-xs font-bold tracking-[.16em] text-blue-700">QA 工程测试</p>
          <DialogTitle class="mt-1 text-lg leading-7 font-bold sm:text-xl">
            {{ phonePanel ? '手机拍照 · 默认' + phone : filming ? '拍摄' + group + '产品图' : reviewing ? '编辑' + reviewing.group + '产品图' : '上传产品照片' }}
          </DialogTitle>
        </div>
        <span class="shrink-0 rounded-full bg-blue-50 px-3 py-1 text-xs font-semibold text-blue-700">QA 实拍</span>
      </header>
      <DialogDescription class="sr-only">选择 QA 测试申请单，核对产品报告编号，再拍照或选择照片。</DialogDescription>
      <input ref="files" type="file" hidden accept="image/jpeg,image/png,image/webp,image/heic,image/heif" multiple @change="selectPhotos">
      <input ref="camera" type="file" hidden accept="image/*" capture="environment" @change="selectPhotos">
      <div v-if="phonePanel" ref="phoneHost" class="min-h-0 overflow-auto"></div>
      <div v-else-if="filming" class="grid gap-4 overflow-auto p-4 sm:p-6">
        <video ref="video" class="max-h-[54dvh] w-full rounded-lg bg-slate-900" aria-label="相机预览"
          muted playsinline @playing="ready = true" @error="cameraError" />
        <p v-if="!ready" role="status" class="text-sm text-slate-600">正在打开相机，请允许浏览器使用摄像头。</p>
        <div class="flex justify-end gap-2">
          <Button type="button" variant="outline" @click="stopCamera">返回</Button>
          <Button type="button" class="bg-blue-700 text-white hover:bg-blue-800" :disabled="!ready" @click="takePhoto">
            <Camera aria-hidden="true" />拍照
          </Button>
        </div>
      </div>
      <TransportPhotoReview v-else-if="reviewing" :photo="reviewing.photo"
        @close="finishReview()" @apply="finishReview" />
      <template v-else>
        <div ref="gallery" :inert="saving" class="min-h-0 space-y-3 overflow-y-auto overscroll-contain px-4 py-3 text-sm sm:space-y-4 sm:px-6 sm:py-4">
          <div v-if="isolated && (phone || queue.length || ended)" class="space-y-2 rounded-lg border border-teal-200 bg-teal-50 p-3">
            <div class="flex flex-wrap items-center gap-2">
              <strong class="mr-auto text-teal-900">{{ waiting ? '手机待连接' : phone ? '手机接收中' : '接收已停止' }} · {{ queue.length }} 份待核对</strong>
              <Button v-if="phone" size="sm" type="button" variant="outline" @click="phonePanel = true">连接详情</Button>
              <Button v-if="phone" size="sm" type="button" variant="outline" @click="emit('pause')">停止接收</Button>
            </div>
            <p v-if="ended" role="status">{{ ended }}</p>
            <template v-for="item in queue" :key="item.id">
              <button v-if="item.key" type="button" class="block w-full rounded border bg-white p-2 text-left text-xs wrap-anywhere"
                :class="item.id === selectedId ? 'border-teal-600 font-semibold text-teal-800' : 'border-slate-200'"
                :disabled="reading" :aria-pressed="item.id === selectedId" @click="selectInbox(item.key)">
                {{ item.label }} · {{ item.size }} 张
              </button>
              <div v-else class="space-y-2 rounded border border-amber-200 bg-white p-3 text-xs wrap-anywhere">
                <strong>{{ item.label }} · 原文档已变更</strong>
                <div v-for="kind in groups" :key="kind" class="flex flex-wrap items-center gap-2">
                  <span>{{ kind }}</span>
                  <figure v-for="(photo,i) in item.tray.pending[kind]" :key="i" class="flex items-center gap-2" :class="{ 'w-full': photo.caption }">
                    <img :src="photo.src" :alt="kind + '照片 ' + (i+1)" class="size-12 shrink-0 object-contain">
                    <figcaption v-if="photo.caption" class="min-w-0 whitespace-pre-wrap wrap-anywhere">{{ photo.caption }}</figcaption>
                  </figure>
                  <span v-if="item.tray.notes[kind]" class="w-full whitespace-pre-wrap">{{ kind }}备注　{{ item.tray.notes[kind] }}</span>
                </div>
                <template v-if="recovery?.id === item.id">
                  <p>{{ recovery.to ? '将这批照片和备注转入「' + choices.get(recovery.to)?.doc.label + '」待核对？' : '确定放弃这批未保存的照片和备注？此操作无法撤销。' }}</p>
                  <Button size="sm" type="button" variant="outline" @click="recovery = undefined">取消</Button>
                  <Button size="sm" type="button" @click="confirmRecovery">{{ recovery.to ? '确认转入' : '确认放弃' }}</Button>
                </template>
                <template v-else>
                  <p>请在下方选择张数充足且没有待核对照片的文档，再转入并保存。</p>
                  <Button size="sm" type="button" variant="outline" :disabled="!selected || reading || hasPendingContent || item.size > available"
                    @click="recovery = { id: item.id, to: selectedId }">转入所选文档</Button>
                  <Button size="sm" type="button" variant="ghost" @click="recovery = { id: item.id, to: '' }">放弃这批照片</Button>
                </template>
              </div>
            </template>
          </div>
          <p class="rounded-lg border border-blue-100 bg-blue-50 px-4 py-3 leading-5 text-blue-800">
            <template v-if="target">照片将按组追加到所选文档。按页面记录另存新版，原文件和其中的 WPS 修改保留在原处。</template>
            <template v-else-if="!draft">按客户筛选已生成的文档，核对产品报告编号后再添加照片。仅带运输附页的文档可保存照片。</template>
            <template v-else-if="pendingReport">照片先放在本张草稿中。在样办描述中写明「做运输报告」后，照片会按组加入运输报告。</template>
            <template v-else>请核对当前申请单。确认后，照片会按组加入运输报告。</template>
          </p>
          <button type="button" class="flex w-full items-center justify-between rounded-lg border border-blue-100 bg-sky-50/60 px-4 py-2.5 text-sm font-semibold text-blue-700 sm:hidden"
            :aria-expanded="showTips" @click="showTips = !showTips">
            拍摄指引<ChevronDown class="size-4" :class="{ 'rotate-180': showTips }" aria-hidden="true" />
          </button>
          <ol class="gap-3 rounded-lg border border-blue-100 bg-sky-50/60 p-4 sm:grid sm:grid-cols-3 sm:gap-5" :class="showTips ? 'grid' : 'hidden'">
            <li><strong>1. 拍摄产品全貌</strong><p>让整个产品都在画面内，拍清产品外形和测试部位的位置。</p></li>
            <li><strong>2. 拍清测试部位</strong><p>靠近拍摄测试部位的细节。发现异常时，单独补拍特写。</p></li>
            <li><strong>3. 对焦，避开反光</strong><p>保持镜头平稳，避开阴影和强光，确认文字和细节清晰后再添加。</p></li>
          </ol>
          <div class="destinations grid gap-3 sm:grid-cols-[minmax(0,3fr)_minmax(0,5fr)] sm:gap-4">
            <ApplicationOptionField v-if="scope" v-model="customer" :scope="scope" field="customer" customer-filter
              label="客户名称" placeholder="输入客户名称" @removed="clearRemovedFilter" />
            <label class="min-w-0">
              选择文档
              <select v-model="destination" aria-label="选择文档" :disabled="reading" :title="target ? applicationFileName(target) : undefined">
                <option value="" disabled>请选择已生成文档</option>
                <option v-if="matches(form.customer)" value="draft">{{ draftLabel }}</option>
                <optgroup :label="QA_FACTORY_LABEL[form.factoryId ?? 'huaxing'] + '厂区 · 已生成文档'">
                  <option v-for="record in records" :key="record.workbookId" :value="record.workbookId" :disabled="!!problem(record)">
                    {{ applicationFileName(record) }} · {{ record.form.reportNumber || '未填写编号' }} · {{ applicationTime(record.updatedAt) }}
                    {{ problem(record) ? '（' + problem(record) + '）' : '' }}
                  </option>
                  <option v-if="!records.length" disabled>暂无匹配文档</option>
                </optgroup>
              </select>
            </label>
          </div>
          <div class="flex flex-wrap items-center gap-x-4 gap-y-1 rounded-lg border border-dashed border-slate-200 bg-slate-50 px-4 py-2.5 text-[13px] text-slate-600" aria-live="polite">
            <span class="wrap-anywhere">产品报告编号　<b class="text-slate-900">{{ selected ? number : '请选择文档' }}</b></span>
            <span v-if="target" class="ml-auto wrap-anywhere">{{ target.form.customer || '未填写客户' }}</span>
          </div>
          <p v-if="changedDocument && selected" role="status" class="rounded-lg bg-amber-50 px-4 py-2 text-sm text-amber-900">
            已切换文档。两组照片和备注仍保留，请核对是否属于当前文档。
          </p>
          <p v-if="documents?.warning" class="text-xs text-amber-800">{{ documents.warning }}</p>
          <p class="rounded-lg border border-dashed border-blue-200 bg-sky-50/60 px-4 py-2.5 text-[13px] leading-5 text-slate-700">
            第一组放在上方「包装产品图」区，第二组放在测试项目下方。单张备注显示在对应照片下方，整组备注显示在该组最后。
          </p>
          <div class="grid items-start gap-4 sm:grid-cols-2">
            <section v-for="kind in groups" :key="kind" :aria-label="kind + '产品图'"
              class="drop-zone" :class="{ dragging: dragging === kind }"
              @dragover.prevent="dragging = kind" @dragleave="dragging = undefined"
              @drop.prevent="addFiles(kind, Array.from($event.dataTransfer?.files ?? []))">
              <button type="button" class="pick" :disabled="reading || available <= 0" @click="openFiles(kind)">
                <span class="icon"><ImageIcon class="size-5" aria-hidden="true" /></span>
                <span>
                  <span class="flex flex-wrap items-center gap-x-2 gap-y-1">
                    <strong>{{ pending[kind].length ? '已选 ' + pending[kind].length + ' 张产品图' : '选择拍照的产品图片' }}</strong>
                    <span class="rounded bg-blue-50 px-1.5 text-xs leading-5 text-blue-700">{{ kind }}</span>
                  </span>
                  <span class="mt-1 block text-xs leading-5 text-slate-600">产品全貌、测试部位、细节、异常</span>
                  <span class="block text-xs leading-5 text-blue-700">{{ !selected ? '请先选择文档' : available > 0 ? '点击选择或拖放多张产品图到此处' : '本单照片已达上限' }}</span>
                </span>
              </button>
              <ul v-if="pending[kind].length" class="grid gap-3">
                <li v-for="(photo, index) in pending[kind]" :key="index" class="flex items-start gap-3">
                  <div class="relative w-20 shrink-0">
                    <button type="button" class="block w-full rounded-md bg-white" :aria-label="'编辑' + kind + '产品图 ' + (index + 1)"
                      title="预览、旋转或裁剪" :disabled="reading" @click="review(kind, index, photo)">
                      <img :src="photo.src" :alt="kind + '产品图 ' + (index + 1)" class="h-20 w-full rounded-md object-contain">
                    </button>
                    <button type="button" class="absolute -top-1 -right-1 grid size-6 place-items-center rounded-full bg-slate-800/85 text-white hover:bg-red-700"
                      :aria-label="'移除' + kind + '产品图 ' + (index + 1)" :disabled="reading" @click="remove(kind, index)">
                      <X class="size-4" aria-hidden="true" />
                    </button>
                  </div>
                  <label class="min-w-0 flex-1">
                    <span class="flex justify-between gap-1 text-xs leading-5 text-slate-600">
                      <span>第 {{ index + 1 }} 张备注</span>
                      <span class="tabular-nums">{{ photo.caption?.length ?? 0 }}/{{ photoCaptionLimit }}</span>
                    </span>
                    <textarea v-model="photo.caption" :maxlength="photoCaptionLimit" rows="2" placeholder="选填，仅此照片"
                      :aria-label="kind + '产品图 ' + (index + 1) + ' 备注'" :aria-invalid="!validPhotoCaption(photo.caption ?? '')"
                      :disabled="saving || (isolated && !selected)"
                      class="mt-1 block w-full resize-y rounded-md border border-slate-300 bg-white px-2 py-1.5 text-sm outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-100 aria-invalid:border-red-700" />
                  </label>
                </li>
              </ul>
              <div class="flex flex-wrap gap-2">
                <Button type="button" variant="outline" class="h-10 border-blue-200 bg-white px-3 text-blue-700 hover:bg-blue-50"
                  :disabled="reading || available <= 0" @click="openCamera(kind)">
                  <Camera aria-hidden="true" />拍摄产品图
                </Button>
                <Button type="button" variant="outline" class="h-10 bg-white px-3" :disabled="reading || available <= 0"
                  @click="openFiles(kind)">选择产品图</Button>
              </div>
              <label class="block w-full text-sm">
                <span class="font-semibold">{{ kind }}备注</span><span class="text-xs text-slate-600">（选填）</span>
                <textarea v-model="notes[kind]" rows="2" :aria-label="kind + '备注'" :disabled="saving || (isolated && !selected)"
                  :placeholder="'填写' + kind + '照片说明'"
                  class="mt-1.5 block w-full resize-y rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-100" />
              </label>
            </section>
          </div>
        </div>
        <footer class="shrink-0 border-t border-slate-200 px-4 py-3 sm:px-6">
          <p v-if="error" role="alert" class="mb-2 text-sm text-red-700">{{ error }}</p>
          <p v-else-if="phoneResult" role="status" class="mb-2 text-sm text-teal-700">{{ phoneResult }}</p>
          <div class="flex flex-wrap items-center justify-end gap-2">
            <p class="mr-auto text-xs leading-5 text-slate-600" role="status">
              <template v-if="saving">正在保存照片…</template>
              <template v-else-if="!selected">{{ records.length ? '请先选择要添加照片的文档。' : '暂无匹配的已生成文档，请切换客户或先生成运输报告。' }}</template>
              <template v-else-if="available < 0">已超过每份 {{ photoLimit }} 张的上限，请移除 {{ -available }} 张照片。</template>
              <template v-else-if="!capacity">每份报告最多 {{ photoLimit }} 张，请先在本单移除照片。</template>
              <template v-else-if="noteProblem">{{ noteProblem }}</template>
              <template v-else-if="reading">正在处理照片…</template>
              <template v-else>本单已有 {{ photoLimit - capacity }} 张，本次已选 {{ batch.length }} 张，最多 {{ photoLimit }} 张。</template>
            </p>
            <Button type="button" variant="outline" :disabled="saving || reading" @click="closeDialog">{{ isolated && (queue.length || phone) ? '返回申请单' : '取消' }}</Button>
            <Button type="button" class="bg-blue-700 text-white hover:bg-blue-800" :disabled="blocked" @click="confirm">
              {{ draft ? pendingReport ? '添加到草稿' : '添加到报告' : '保存到所选文档' }}
            </Button>
          </div>
        </footer>
      </template>
    </DialogContent>
  </Dialog>
</template>

<style scoped>
ol p { margin-top: 4px; font-size: 12px; line-height: 20px; color: #475569; }
.destinations :deep(.qae-field) { display: block; min-width: 0; }
.destinations :deep(label) { display: block; font-size: 13px; font-weight: 500; line-height: 20px; }
.destinations :deep(.customer-filter), .destinations select {
  display: block; width: 100%; height: 42px; margin-top: 6px; padding: 0 28px 0 12px;
  border: 1px solid #dce6f2; border-radius: 9px; background: white; color: #0f172a; font-size: 14px;
  text-align: left; font-weight: 400; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; cursor: pointer;
}
.destinations :deep(button:focus-visible), .destinations select:focus-visible { outline: 2px solid #2563eb; outline-offset: 1px; }
.drop-zone { display: grid; gap: 14px; padding: 16px 18px; border: 1px dashed #bdd2ed; border-radius: 10px; background: #f8fafc; }
.drop-zone.dragging { background: #eff6ff; border-color: #2563eb; }
.drop-zone button:enabled { cursor: pointer; }
.drop-zone button:focus-visible { outline: 2px solid #2563eb; outline-offset: 2px; }
.pick { display: flex; align-items: center; gap: 12px; width: 100%; text-align: left; }
.icon { display: grid; place-items: center; width: 44px; height: 44px; flex: none; border-radius: 10px; background: white; color: #1d4ed8; }
@media (max-width: 639px) {
  .drop-zone { padding: 14px; }
  ol p { margin-top: 0; }
  footer p { width: 100%; }
}
</style>
