<script setup lang="ts">
import type { ApplicationScope } from './factory'
import { computed, nextTick, onBeforeUnmount, onDeactivated, onMounted, ref, shallowRef, watch } from 'vue'
import { Camera } from '@lucide/vue'
import Button from '@/components/ui/button/Button.vue'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { shanghaiToday } from '../catalog'
import { createEngineeringApplication, newWorkbookId, type ApplicationFile } from '../ep/localWorkbook'
import { epWorkbookNameError } from '../ep/workbookName'
import {
  applicationSnapshot, blankApplication, hasTransportDetails, otherSafetyId, resultCell, saltFogId, saltWaterId, testRows, toyKey, toyName, toyTestItems,
  requestsTransportReport, validCompanyHeading, type ToyType,
} from './application'
import ApplicationCover from './ApplicationCover.vue'
import TransportPhotos from './TransportPhotos.vue'
import { samePhotoPlacement } from './transportPhotos'
import ApplicationCompanyHeading from './ApplicationCompanyHeading.vue'
import ApplicationSheetFields from './ApplicationSheetFields.vue'
import { applicationOptions } from './applicationOptions'
import { extraToyRows, functionalToyExtras, syncCustomExtras, toyCatalog, type FunctionalExtras } from './functionalToyExtras'
import { customToyTypes } from './customToyTypes'
import { readTestPlan } from './testPlan'
import { preservePickedMeasurements } from './transportEdits'
import ApplicationTestActions from './ApplicationTestActions.vue'
import ApplicationHistory from './ApplicationHistory.vue'
import { applicationFileName, reportNumberParts, type ApplicationRecord } from './applicationRecords'

const props = defineProps<{ scope: ApplicationScope }>()
const departmentOptions = applicationOptions(props.scope, 'department')
const prefixOptions = applicationOptions(props.scope, 'reportPrefix')
function defaultPrefix(preferred = '') {
  let choices = prefixOptions.initial
  try { choices = prefixOptions.read() }
  catch { /* The menu reports unavailable storage. */ }
  return choices.get(prefixOptions.idFor(preferred)) ?? choices.get('qat') ?? choices.values().next().value ?? ''
}

const planReadFailed = ref(false)
const headingReadFailed = ref(false)
const headingKey = 'rr.qa.application-heading.v1:' + props.scope.factoryId + ':' + encodeURIComponent(props.scope.userId)
function freshApplication(preferred?: string) {
  const draft = blankApplication(shanghaiToday(), props.scope.factoryId)
  draft.transportPickMode = true
  try {
    const heading = localStorage.getItem(headingKey)
    if (validCompanyHeading(heading)) draft.companyHeading = heading
    headingReadFailed.value = heading !== null && !draft.companyHeading
  } catch {
    headingReadFailed.value = true
  }
  try {
    const plan = readTestPlan(props.scope)
    if (plan) draft.testPlan = plan
    planReadFailed.value = false
  } catch {
    planReadFailed.value = true
  }
  let choices = departmentOptions.initial
  try {
    choices = departmentOptions.read()
  } catch {
    // The dropdown reports unavailable storage and still offers the built-in options.
  }
  draft.department = choices.get(departmentOptions.idFor(preferred ?? ''))
    ?? choices.get(departmentOptions.idFor(draft.department)) ?? choices.values().next().value ?? ''
  draft.reportDate = draft.date
  return draft
}

const form = ref(freshApplication())
const pendingPhotos = computed(() => !!form.value.transportPhotos?.length && !requestsTransportReport(form.value.description))
const busy = ref(false)
const history = ref<InstanceType<typeof ApplicationHistory>>()
const testActions = ref<InstanceType<typeof ApplicationTestActions>>()
const editor = ref<HTMLFormElement>()
const cover = ref<InstanceType<typeof ApplicationCover>>()
const editing = shallowRef<ApplicationRecord>()
const reportDay = ref(shanghaiToday())
const reservedNumber = ref('')
const autoPrefix = ref(defaultPrefix())
const initialPrefix = ref(autoPrefix.value)
// Keep the suffix of existing numbers, including manual formats such as QA-0001.
const enteredNumber = computed(() => {
  const value = form.value.reportNumber.trim()
  if (!value) return null
  const parts = reportNumberParts(value)
  const prefix = parts?.prefix ?? /^\p{L}*/u.exec(value)![0]
  return { prefix, suffix: value.slice(prefix.length) }
})
const reportPrefix = computed({
  get: () => enteredNumber.value?.prefix ?? autoPrefix.value,
  set: (prefix: string) => {
    if (enteredNumber.value?.suffix) {
      form.value.reportNumber = prefix + enteredNumber.value.suffix
    } else {
      autoPrefix.value = prefix
      form.value.reportNumber = ''
    }
  },
})
function removedPrefixes(ids: string[]) {
  if (!form.value.reportNumber && !reservedNumber.value && ids.includes(prefixOptions.idFor(autoPrefix.value))) {
    autoPrefix.value = defaultPrefix()
  }
}
const numberPreview = computed(() => {
  if (!autoPrefix.value || form.value.reportNumber.trim()) return ''
  return reservedNumber.value || history.value?.previewReportNumber(reportDay.value, autoPrefix.value) || ''
})
// Keep an untouched draft current across Beijing midnight without taking a number.
let midnightTimer: number
function refreshReportDay() {
  reportDay.value = shanghaiToday()
  const tomorrow = Date.parse(reportDay.value + 'T00:00:00+08:00') + 86_400_000
  midnightTimer = window.setTimeout(refreshReportDay, tomorrow - Date.now())
}
onMounted(refreshReportDay)
onBeforeUnmount(() => window.clearTimeout(midnightTimer))
// Compare the image strings separately so a keystroke never serializes megabytes of photos.
const formText = () => JSON.stringify({ ...form.value, transportPhotos: undefined })
const initial = ref(formText())
const photosChanged = computed(() => {
  const saved = editing.value?.form.transportPhotos ?? []
  const current = form.value.transportPhotos ?? []
  return current.length !== saved.length || current.some((photo, i) =>
    photo.src !== saved[i]?.src || (photo.group ?? 1) !== (saved[i]?.group ?? 1)
    || (photo.caption ?? '') !== (saved[i]?.caption ?? '')
    || photo.fitVersion !== saved[i]?.fitVersion
    || !samePhotoPlacement(photo.placement, saved[i]?.placement))
})
const dirty = computed(() => autoPrefix.value !== initialPrefix.value || photosChanged.value || formText() !== initial.value)
const feedback = ref('')
const failed = ref(false)
const confirmReset = ref(false)
const nameInput = ref<HTMLInputElement>()
const nameError = computed(() => epWorkbookNameError(form.value.documentName))

function saveCompanyHeading(value?: string) {
  if (value === undefined) localStorage.removeItem(headingKey)
  else localStorage.setItem(headingKey, value)
  if (value !== form.value.companyHeading) {
    if (value === undefined) delete form.value.companyHeading
    else form.value.companyHeading = value
  }
  headingReadFailed.value = failed.value = false
  feedback.value = value === undefined ? '已恢复默认公司名称。' : '公司名称已保存，本厂区的新申请将沿用该名称。'
  if (editing.value && dirty.value) feedback.value += '如需更新当前记录，请点击「保存修改」。'
}

const available = computed(() => new Set(testRows(form.value.testPlan).flat().map(row => row.id)))
const saltOptions = computed(() => [
  { id: saltWaterId, label: '盐水' }, { id: saltFogId, label: '盐雾' },
].filter(option => available.value.has(option.id)))
const saltPrompt = ref(false)
const saltChoices = ref<HTMLElement>()
const pendingSalt = ref<number[]>([])
onDeactivated(() => { saltPrompt.value = false })
watch(form, () => { saltPrompt.value = false })

function promptSaltTests() {
  if (!saltOptions.value.length) return
  pendingSalt.value = saltOptions.value.map(option => option.id).filter(id => form.value.items.includes(id))
  saltPrompt.value = true
}

// The menu closes after the dialog opens. Keep keyboard focus inside the dialog.
function closeToyMenu(event: Event) {
  if (!saltPrompt.value) return
  event.preventDefault()
  nextTick(() => saltChoices.value?.querySelector('input')?.focus())
}

function restoreSaltFocus() {
  editor.value?.querySelector<HTMLButtonElement>('.toy-picker')?.focus({ preventScroll: true })
}

function applySaltTests(selection: number[]) {
  const items = new Set(form.value.items)
  for (const { id } of saltOptions.value) {
    if (selection.includes(id)) items.add(id)
    else items.delete(id)
  }
  if (items.size !== form.value.items.length || form.value.items.some(id => !items.has(id))) {
    form.value.items = [...items]
  }
  saltPrompt.value = false
}

// Only untouched checks added in this draft may be undone by switching type.
// Saved, imported and manually rechecked items belong to the person filling the sheet.
const autoChecked = new Map<number, string>()
const autoAdded = new Set<number>()
let autoStage = ''
const autoStandards = new Set<string>()
watch([form, () => form.value.items, () => form.value.stage, () => form.value.standards], ([draft, items, stage, standards], [previous, previousItems]) => {
  if (draft !== previous) {
    autoChecked.clear()
    autoAdded.clear()
    autoStage = ''
    autoStandards.clear()
  } else if (items !== previousItems) preservePickedMeasurements(draft, previousItems)
  if (stage !== autoStage) autoStage = ''
  for (const standard of autoStandards) {
    if (!standards.includes(standard)) autoStandards.delete(standard)
  }
  for (const id of autoAdded) {
    if (!items.includes(id)) autoAdded.delete(id)
  }
  for (const id of autoChecked.keys()) {
    if (!items.includes(id)) autoChecked.delete(id)
  }
}, { flush: 'sync' })

function applyToyChoices(extras: FunctionalExtras) {
  const draft = form.value
  if (!draft.stage || autoStage) {
    draft.stage = extras.stage ?? ''
    autoStage = draft.stage
  }
  const selected = draft.standards.filter(name => !autoStandards.has(name))
  autoStandards.clear()
  for (const name of extras.standards ?? []) {
    if (selected.includes(name)) continue
    selected.push(name)
    autoStandards.add(name)
  }
  if (selected.length !== draft.standards.length || selected.some(name => !draft.standards.includes(name))) {
    draft.standards = selected
  }
}

function reportRemovedTypes(count: number) {
  failed.value = false
  feedback.value = `已从下拉菜单删除 ${count} 种玩具类型，当前申请单内容已保留。`
}

function selectToyType(type: ToyType, savedExtras?: FunctionalExtras) {
  const draft = form.value
  const changed = toyKey(draft.toyType) !== toyKey(type)
  let extras: FunctionalExtras = { ids: [], custom: [], hidden: [] }
  let readFailed = false
  if (typeof type !== 'string') {
    try {
      extras = savedExtras ?? customToyTypes(props.scope).tests(type)
    } catch {
      failed.value = true
      feedback.value = '未能读取该玩具类型的测试项目，请重新打开菜单选择。'
      return
    }
  } else {
    try {
      extras = savedExtras ?? functionalToyExtras(props.scope, type).read()
    } catch {
      readFailed = true
    }
  }
  const applyChoices = !readFailed && (changed || savedExtras !== undefined)
  if (applyChoices) applyToyChoices(extras)
  const base = typeof type === 'string' ? toyTestItems[type] : []
  const { existing, skipped } = !readFailed && (extras.custom.length || autoAdded.size)
    ? syncCustomExtras(draft, extras.custom, autoAdded)
    : { existing: [], skipped: [] }
  const additions = [...extraToyRows(extras.ids, extras.hidden, toyCatalog(type)), ...existing]
  const items = new Set(draft.items)
  for (const [id, cell] of autoChecked) {
    // Reopening the same type must respect manual adjustments to the base list.
    if (!changed && (savedExtras === undefined || base.some(([baseId]) => baseId === id))) continue
    const namedTest = id === otherSafetyId && draft.safetyOtherText.trim()
    if (!namedTest && !draft.samples[cell] && !draft.results[resultCell(cell)] && !hasTransportDetails(draft, id)) items.delete(id)
    autoChecked.delete(id)
  }
  for (const [id, , cell] of changed ? [...base, ...additions] : additions) {
    if (items.has(id) || !available.value.has(id)) continue
    items.add(id)
    autoChecked.set(id, cell)
  }
  draft.toyType = type
  if (items.size !== draft.items.length || draft.items.some(id => !items.has(id))) draft.items = [...items]
  if (readFailed) {
    failed.value = true
    feedback.value = '未能读取' + toyName(type) + '加测项目，请核对本次勾选。'
  }
  if (savedExtras !== undefined) {
    failed.value = false
    const label = typeof type === 'string' ? toyName(type) + '加测设置' : '「' + toyName(type) + '」测试项目设置'
    feedback.value = '已保存' + label + '。'
  } else if (type === '功能玩具' || type === '塑胶功能玩具') {
    promptSaltTests()
  }
  if (applyChoices && extras.stage && draft.stage !== extras.stage) {
    feedback.value = (savedExtras ? feedback.value : '') + `已保留申请单的样办阶段「${draft.stage}」，可在表内改选「${extras.stage}」。`
  }
  if (skipped.length) {
    failed.value = true
    feedback.value = '当前申请单项目已满或与现有项目重名，未能添加「' + skipped.join('、') + '」。'
  }
}

// A fresh form for a new factory or account starts at the heading.
onMounted(() => {
  if (document.scrollingElement) document.scrollingElement.scrollTop = 0
})

// Reuse the saved copy on retry. Edits start a new copy.
let workbookId = ''
let savedAt = 0
watch([form, autoPrefix], () => {
  workbookId = ''
  reservedNumber.value = ''
  feedback.value = ''
  confirmReset.value = false
}, { deep: true, flush: 'sync' })

async function save() {
  if (busy.value || history.value?.working) return
  // A cover-only workbook has no photo area. Never silently discard staged photos on save.
  if (pendingPhotos.value) {
    failed.value = true
    feedback.value = '草稿照片尚未加入报告。请在样办描述中写明「做运输报告」，或移除照片后再保存。'
    await cover.value?.focusField('申请单', 'textarea[aria-label="样办描述"]')
    return
  }
  if (nameError.value) {
    nameInput.value?.focus()
    return
  }
  if (!form.value.department.trim()) {
    failed.value = true
    feedback.value = '请先选择申请部门，或在下拉菜单中添加并收录部门。'
    await cover.value?.focusField('申请单', 'button[aria-label="选择申请部门"]')
    return
  }
  if (!editing.value && !form.value.reportNumber.trim() && !autoPrefix.value) {
    failed.value = true
    feedback.value = '请先添加报告编号前缀，或手动填写完整报告编号。'
    await cover.value?.focusField('申请单', 'button[aria-label="选择报告编号前缀"]')
    return
  }
  if (cover.value?.invalidCount) {
    await cover.value.focusField('运输报告', '.appendix input[aria-invalid="true"]')
    return
  }
  busy.value = true
  confirmReset.value = false
  failed.value = false
  feedback.value = ''
  let file: ApplicationFile | undefined
  let warning = ''
  try {
    if (!history.value) return
    const snapshot = applicationSnapshot(form.value)
    // Opening the fill picker can briefly toggle a checkbox before dblclick.
    // A cancelled picker must not create a new revision of an unchanged file.
    if (editing.value && !dirty.value) {
      workbookId = editing.value.workbookId
      savedAt = editing.value.updatedAt
    }
    if (!workbookId) {
      savedAt = Date.now()
      if (autoPrefix.value && !snapshot.reportNumber.trim()) {
        reservedNumber.value = await history.value.reserveReportNumber(shanghaiToday(new Date(savedAt)), autoPrefix.value)
      }
      workbookId = newWorkbookId()
    }
    if (!history.value) return
    if (reservedNumber.value) snapshot.reportNumber = reservedNumber.value
    try {
      const workbook = history.value.workbook(snapshot, workbookId, savedAt)
      file = await createEngineeringApplication(workbook, workbookId, true)
    } catch (error) {
      // A disconnected desktop must not cost the user their page record.
      warning = '页面记录已保存，未能确认桌面文件。' + (error instanceof Error ? error.message : '请重试。')
    }
    if (!history.value) return
    const saved = await history.value.save(snapshot, workbookId, savedAt, true, file?.path, warning)
    if (!editing.value || dirty.value) cover.value?.draftSaved(saved.workbookId)
    loadRecord(saved)
    failed.value = !!warning
    feedback.value = warning || file?.message || ''
  } catch (error) {
    failed.value = true
    const reason = error instanceof Error ? error.message : '申请表保存失败，请重试。'
    feedback.value = file ? file.message + ' 页面记录未保存。' + reason : reason
  } finally {
    busy.value = false
  }
}

function reset() {
  reportDay.value = shanghaiToday()
  autoPrefix.value = defaultPrefix(reportPrefix.value)
  initialPrefix.value = autoPrefix.value
  form.value = freshApplication(form.value.department)
  editing.value = undefined
  initial.value = formText()
}

function loadRecord(record: ApplicationRecord) {
  // Existing records, including imports without K4, keep their exact number.
  autoPrefix.value = ''
  initialPrefix.value = ''
  form.value = applicationSnapshot(record.form)
  editing.value = record
  workbookId = record.workbookId
  savedAt = record.updatedAt
  initial.value = formText()
}

async function edit(record: ApplicationRecord) {
  loadRecord(record)
  await nextTick()
  editor.value?.scrollIntoView?.({ block: 'start' })
  editor.value?.querySelector<HTMLInputElement>('input[placeholder="填写产品名称"]')?.focus({ preventScroll: true })
}

function photosSaved(record: ApplicationRecord, previousWorkbookId: string, warning: string) {
  if (editing.value?.id === record.id && editing.value.workbookId === previousWorkbookId && !dirty.value) loadRecord(record)
  feedback.value = warning || '照片已保存到「' + applicationFileName(record) + '」。'
  failed.value = !!warning
}

function linked(record: ApplicationRecord) {
  if (editing.value?.workbookId !== record.workbookId) return
  editing.value = record
  if (!dirty.value) {
    failed.value = false
    feedback.value = '申请表已保存到 ' + record.filePath
  }
}

function detach(id: string) {
  if (editing.value?.id !== id) return
  editing.value = undefined
  autoPrefix.value = defaultPrefix(reportPrefix.value)
  initialPrefix.value = autoPrefix.value
  form.value.reportNumber = ''
  workbookId = ''
  feedback.value = '已删除页面记录，上方填写内容仍可用于新申请。'
  initial.value = JSON.stringify(freshApplication())
}
</script>

<template>
  <form ref="editor" class="qae-workbench application" aria-labelledby="qae-applications-title" @submit.prevent>
    <fieldset :disabled="busy || history?.working">
      <header class="toolbar">
        <h1 id="qae-applications-title" class="qae-workbench__title">QA 测试申请单</h1>
        <label class="filename">
          <span>文档名称</span>
          <input ref="nameInput" v-model="form.documentName" placeholder="留空自动命名" :aria-invalid="!!nameError"
            :aria-describedby="nameError ? 'qa-application-name-error' : undefined">
          <span>.xlsx</span>
        </label>
        <div class="application-tools">
          <template v-if="cover?.phoneStatus?.active || cover?.phoneStatus?.count">
            <Button type="button" size="sm" class="bg-teal-700 text-white" @click="cover?.openPhotoUpload($event)">
              {{ cover.phoneStatus.waiting ? '手机待连接' : cover.phoneStatus.active ? '手机接收中' : '手机照片' }} · {{ cover.phoneStatus.count }} 份待核对
            </Button>
            <Button v-if="cover.phoneStatus.active" type="button" size="sm" variant="outline" @click="cover?.stopPhone()">停止接收</Button>
          </template>
          <Button v-if="cover?.paused && !cover.phoneStatus.active" type="button" size="sm" variant="outline" @click="cover?.resumePhone()">恢复手机接收</Button>
          <Button type="button" variant="outline" size="sm" aria-haspopup="dialog" :aria-expanded="!!cover?.uploadOpen"
            @click="cover?.openPhotoUpload($event)"><Camera aria-hidden="true" />拍照上传</Button>
          <Button type="button" class="new-application" variant="ghost" size="sm" @click="confirmReset = true">新建申请</Button>
        </div>
        <ApplicationTestActions ref="testActions" :form="form" :scope="scope" />
      </header>
      <p v-if="nameError" id="qa-application-name-error" class="qae-field-error">{{ nameError }}</p>
      <p v-if="editing" class="feedback">当前记录　{{ editing.form.product || editing.form.documentName || editing.form.department }}　{{ dirty ? '修改尚未保存' : '已保存' }}</p>
      <div v-if="confirmReset" class="confirm" role="alert">
        <span>新建申请会清空已填内容，沿用已保存的公司名称和测试项目清单。</span>
        <Button type="button" variant="outline" size="sm" @click="confirmReset = false">继续填写</Button>
        <Button type="button" size="sm" @click="reset">确认新建</Button>
      </div>
      <p v-if="planReadFailed && !editing" role="alert" class="feedback failed">未能读取本机测试项目清单，暂用原始清单。请核对项目后再填写。</p>
      <p v-if="headingReadFailed && !editing" role="alert" class="feedback failed">无法读取已保存的公司名称，已显示厂区默认名称。请核对或点击抬头修改。</p>
      <p v-if="feedback" role="status" class="feedback" :class="{ failed }">{{ feedback }}</p>
      <p v-if="cover?.phoneStatus?.message" role="status" class="feedback failed">{{ cover.phoneStatus.message }}</p>
      <div v-if="pendingPhotos" class="draft-tray">
        <p role="status">草稿照片 {{ form.transportPhotos?.length }} 张 · 在样办描述中写明「做运输报告」后，照片会自动加入运输报告。</p>
        <TransportPhotos :draft="form" />
      </div>

      <ApplicationCover ref="cover" :form="form" :scope="scope" :number-preview="numberPreview"
        :documents="history?.photoDocuments" editable>
        <template #heading="{ defaultHeading }">
          <ApplicationCompanyHeading :heading="form.companyHeading" :default-heading="defaultHeading" :save="saveCompanyHeading" />
        </template>
        <ApplicationSheetFields v-model="form" v-model:report-prefix="reportPrefix" :scope="scope" :number-preview="numberPreview"
          @removed-prefixes="removedPrefixes" @select-toy-type="selectToyType"
          @removed-toy-types="reportRemovedTypes" @close-toy-menu="closeToyMenu" />
        <template #actions>
          <div class="actions">
            <span role="status">{{ testActions?.status || '项目变更会自动保存，后续新申请沿用' }}</span>
            <Button type="button" variant="outline" class="save-application" @click="save">
              {{ busy ? '正在保存…' : editing ? '保存修改' : '生成申请表' }}
            </Button>
          </div>
        </template>
      </ApplicationCover>
    </fieldset>
  </form>
  <Dialog v-model:open="saltPrompt">
    <DialogContent class="max-w-sm gap-4 bg-white p-5" @close-auto-focus.prevent="restoreSaltFocus">
      <DialogTitle class="pr-8 text-base font-semibold">可靠性选测项目</DialogTitle>
      <DialogDescription class="text-sm text-slate-600">
        {{ toyName(form.toyType) }}需要加测哪些项目？{{ saltOptions.length === 2 ? '可多选。' : '' }}
      </DialogDescription>
      <div ref="saltChoices" class="salt-choices">
        <label v-for="option in saltOptions" :key="option.id">
          <input v-model="pendingSalt" type="checkbox" :value="option.id">{{ option.label }}
        </label>
      </div>
      <div class="flex justify-end gap-2">
        <Button type="button" variant="outline" @click="applySaltTests([])">不加测</Button>
        <Button type="button" :disabled="!pendingSalt.length" @click="applySaltTests(pendingSalt)">确认选择</Button>
      </div>
    </DialogContent>
  </Dialog>
  <ApplicationHistory ref="history" :scope="scope" :editing="editing" :dirty="dirty" :busy="busy"
    @generate="save" @edit="edit" @linked="linked" @photos-saved="photosSaved" @removed="detach" />
</template>

<style scoped>
.application fieldset { min-width: 0; margin: 0; padding: 0; border: 0; }
.application { min-width: 0; font-size: 13px; scroll-margin-top: 110px; }
.toolbar, .actions, .filename, .confirm {
  display: flex;
  align-items: center;
  gap: 8px;
}
.toolbar, .confirm { flex-wrap: wrap; }
.toolbar { row-gap: 12px; }
.application h1 { font-size: 16px; }
.application-tools { display: flex; align-items: center; gap: 4px; margin-left: auto; }
.application-tools button { font-size: 12px; gap: 4px; padding-inline: 10px; }
.draft-tray { display: grid; gap: 8px; margin-top: 12px; padding: 10px 12px; color: #075c51; background: #f0faf8; border-radius: 8px; }
.actions span { flex: 1; min-width: 0; font-size: 12px; color: var(--qae-ink-soft); overflow-wrap: anywhere; }
.save-application {
  min-width: 110px;
  border: 1px solid #68bf91;
  background: #c6f5d8;
  color: #08492f;
  font-weight: 700;
}
.save-application:hover:enabled { background: #acf0c6; border-color: #339765; }
.save-application:focus-visible { outline: 2px solid #126440; outline-offset: 2px; }
.filename { flex: 1 1 235px; max-width: 380px; font-size: 12px; color: var(--qae-ink-soft); }
@media (min-width: 901px) {
  .filename { margin-inline: 14px; }
}
.filename span { flex-shrink: 0; }
.filename input {
  flex: 1;
  min-width: 0;
  border: 1px solid var(--qae-line);
  border-radius: 7px;
  height: 32px;
  padding-inline: 9px;
  color: var(--qae-ink);
}
.filename input:focus { outline: 2px solid var(--qae-teal); }
.filename input[aria-invalid="true"] { border-color: var(--qae-red); }
.salt-choices { display: flex; gap: 10px; }
.salt-choices label {
  display: flex;
  align-items: center;
  justify-content: center;
  flex: 1;
  gap: 8px;
  min-height: 44px;
  border: 1px solid #cbdad8;
  border-radius: 8px;
  cursor: pointer;
  font-size: 14px;
}
.salt-choices label:has(:checked) { border-color: #007466; background: #ecf8f5; color: #075c51; }
.salt-choices input { width: 16px; height: 16px; accent-color: #007466; cursor: pointer; }
.feedback, .confirm { margin-top: 12px; color: #075c51; overflow-wrap: anywhere; }
.feedback.failed { color: var(--qae-red); }
@media (max-width: 1020px) {
  .toolbar :deep(.test-actions) { flex-basis: 100%; justify-content: flex-end; }
}
@media (max-width: 560px) {
  .application-tools { order: -1; }
  .application h1 { order: -2; }
  .filename { flex-basis: 100%; max-width: none; }
}
</style>
