<script setup lang="ts">
import { applicationHeading, type ApplicationScope } from './factory'
import { computed, nextTick, onActivated, onBeforeUnmount, onDeactivated, onMounted, ref, shallowRef, watch } from 'vue'
import { Camera, FileText, ListChecks, Maximize2, Minimize2, PenLine } from '@lucide/vue'
import { epLayout, loadEpAssets } from '../ep/report'
import { applicationCellColor, applicationValues, extraRows, requestsTransportReport, shiftedRef, testRows, validTransportCount, verdictInk, verdictOptions, type ApplicationForm } from './application'
import { buildApplicationSheet } from './applicationLayout'
import { transportLayout, transportWidth as reportWidth } from './transportLayout'
import { appendPhotoNotes, photoLimit, type PhotoNotes, type TransportPhoto } from './transportPhotos'
import TransportPhotoUpload from './TransportPhotoUpload.vue'
import { localPhoneRelay, phonePaused, phonePreference, rememberedPhones, setPhonePaused } from './phonePreference'
import TransportPreview from './TransportPreview.vue'
import TransportFontColor from './TransportFontColor.vue'

import type { PhotoDocuments } from './photoDocuments'

const props = defineProps<{
  form: ApplicationForm; editable?: boolean; scope?: ApplicationScope; numberPreview?: string; documents?: PhotoDocuments
}>()
const { styles, sheets } = epLayout('02')
const sheet = computed(() => buildApplicationSheet(sheets[0]!, props.form.testPlan))
const extra = computed(() => extraRows(props.form.testPlan))
const tests = computed(() => testRows(props.form.testPlan).flat())
const otherCells = computed(() => new Set(tests.value.filter(row => row.other).map(row => row.titleRef)))
const customCells = computed(() => new Set(tests.value.filter(row => row.custom).map(row => row.titleRef)))
const previewModes = ['左右并排', '申请单', '运输报告'] as const
type PreviewMode = typeof previewModes[number]
const mode = ref<PreviewMode>('左右并排')
const hasReport = computed(() => requestsTransportReport(props.form.description))
const report = computed(() => hasReport.value ? transportLayout(props.form) : undefined)
const appendix = ref<InstanceType<typeof TransportPreview>>()
const fontPicker = ref<InstanceType<typeof TransportFontColor>>()
const invalidCount = computed(() => report.value?.tests.some(row =>
  row.values.slice(2, 5).some(value => !validTransportCount(value))
  || row.splits.slice(2, 5).some(parts => parts.some(value => !validTransportCount(value)))))
const showReport = computed(() => report.value && mode.value !== '申请单')
const showCover = computed(() => !report.value || mode.value !== '运输报告')
// Leave the workbook and record preview on their original column widths.
const coverColumns = props.editable ? [94, 65, 65, 74, 70, 94, 62, 60, 60, 92, 70, 100] : sheet.value.widths
const coverWidth = coverColumns.reduce((a, b) => a + b)
const minReportWidth = computed(() => props.editable && report.value ? report.value.editor.minWidth : 0)
const visibleCoverWidth = computed(() => showCover.value ? coverWidth : 0)
const width = computed(() => visibleCoverWidth.value + (showReport.value ? Math.max(reportWidth, minReportWidth.value) : 0))
const heights = computed(() => {
  const base = sheet.value.heights.slice()
  const rowHeight = base[18]!
  if (props.editable && showCover.value) {
    // Keep the two grids in step when the description or a long caption needs two lines.
    base[9] = 52
    for (const { row, caption, custom } of tests.value) {
      if (caption.length > (custom ? 14 : 24)) base[row - 1] = 46
    }
  }
  const layout = report.value
  if (!layout || !showReport.value) return base
  // Extend past the signatures when a long list also needs space for evidence.
  return Array.from({ length: layout.end + 1 }, (_, i) => {
    const h = base[i] ?? rowHeight
    const footer = i + 1 >= layout.upperFooterStart && i + 1 <= layout.footerEnd
    const note = layout.photoTextRows.some(n => i + 1 >= n.row && i + 1 < n.row + n.span)
    return (i < layout.bodyEnd || footer || note) && h < 24 ? rowHeight : h
  })
})
const reportHeights = computed(() => heights.value.slice(0, -1))
// Use the blank row below the signature border for the editor actions. Keep the full print area in previews.
const height = computed(() => (props.editable ? reportHeights.value : heights.value).reduce((a, b) => a + b))
const columns = coverColumns.map(n => n + 'px').join(' ')
const rows = computed(() => heights.value.slice(0, sheet.value.heights.length).map(n => n + 'px').join(' '))
// The report number can overflow into the blank cell to its right in WPS.
const cells = computed(() => sheet.value.cells.filter(cell => cell.y <= sheet.value.heights.length && cell.ref !== 'L4'))
const values = computed(() => applicationValues(props.form))
const verdictIds = new Set<number>(verdictOptions.map(option => option.id))
const viewport = ref<HTMLElement>()
const tools = ref<HTMLElement>()
const actionRow = ref<HTMLElement>()
const available = ref(width.value)
const availableHeight = ref(height.value)
const wholePage = ref(false)
const zoom = ref<'original' | 'fit'>()
const fullSize = computed(() => zoom.value ? zoom.value === 'original' : props.editable && available.value < 690)
// Size the two panes together so their rows stay aligned at every zoom level.
const paperWidth = computed(() => {
  if (!props.editable || !showReport.value || fullSize.value) return width.value
  return Math.min(width.value, Math.max(visibleCoverWidth.value + minReportWidth.value, available.value))
})
const scale = computed(() => {
  const fit = Math.min(1, available.value / paperWidth.value)
  if (wholePage.value) return Math.min(fit, availableHeight.value / height.value)
  if (fullSize.value) return 1
  return props.editable && !zoom.value ? Math.max(0.82, fit) : fit
})
// Both sheets share one scroll range through the report's final column.
const contentWidth = computed(() => props.editable && showCover.value && showReport.value
  && !wholePage.value && zoom.value !== 'fit' ? width.value : paperWidth.value)
const images = shallowRef<Record<string, string>>({})
let observer: ResizeObserver | undefined
let resizeFrame: number | undefined
let disposed = false

function headerHeight() {
  return viewport.value?.closest('.qae-fullpage')?.querySelector('.qae-modheader')?.getBoundingClientRect().height ?? 0
}

function measureHeight() {
  if (!props.editable && viewport.value) {
    availableHeight.value = viewport.value.clientHeight
    return
  }
  availableHeight.value = Math.max(1, window.innerHeight - headerHeight()
    - (tools.value?.offsetHeight ?? 0) - (actionRow.value?.offsetHeight ?? 0) - 36)
}

function scrollToPart(target?: HTMLElement | null) {
  if (!target) return
  window.scrollBy({ top: target.getBoundingClientRect().top - headerHeight() - 14, behavior: 'instant' })
}

async function togglePage() {
  wholePage.value = !wholePage.value
  await nextTick()
  measureHeight()
  await nextTick()
  if (props.editable) scrollToPart(tools.value)
  else if (viewport.value) viewport.value.scrollTop = viewport.value.scrollLeft = 0
}

function switchPreview(next: PreviewMode) {
  mode.value = next
  wholePage.value = false
  zoom.value = undefined
  if (viewport.value) viewport.value.scrollTop = viewport.value.scrollLeft = 0
}

const uploadTrigger = shallowRef<HTMLElement>()
const uploadOpen = computed(() => !!uploadTrigger.value)
const upload = ref<InstanceType<typeof TransportPhotoUpload>>()
const phoneStatus = ref({ active: false, waiting: false, count: 0, message: '' })
const standby = ref(false)
const paused = ref(false)
let onApplication = false
function updatePhone(active: boolean, count: number, message: string, waiting: boolean) {
  phoneStatus.value = { active, count, message, waiting }
}
function listenForPhones() {
  if (!onApplication || !props.editable || !props.documents || !props.scope || !localPhoneRelay()) return
  if (!rememberedPhones(props.scope).length) return
  paused.value = phonePaused(props.scope)
  if (!paused.value && !phoneStatus.value.active) standby.value = true
}
function pauseChanged(change: StorageEvent) {
  if (!props.scope || change.key !== phonePreference(props.scope) + ':paused') return
  paused.value = phonePaused(props.scope)
  if (paused.value) disconnect()
}
function disconnect() {
  standby.value = false
  upload.value?.stopPhone()
}
function stopPhone() {
  disconnect()
  if (!props.scope) return
  paused.value = !!rememberedPhones(props.scope).length
  if (!setPhonePaused(props.scope, true)) phoneStatus.value.message = '已停止接收，但无法保存停止设置，请检查浏览器存储权限。'
}
function resumePhone() {
  if (!props.scope) return
  if (!setPhonePaused(props.scope, false)) {
    phoneStatus.value.message = '无法恢复自动接收，请检查浏览器存储权限。'
    return
  }
  paused.value = false
  listenForPhones()
}
function activatePhone() {
  if (!props.editable || !localPhoneRelay()) return
  onApplication = true
  window.addEventListener('pageshow', listenForPhones)
  window.addEventListener('storage', pauseChanged)
  listenForPhones()
}
function deactivatePhone() {
  onApplication = false
  window.removeEventListener('pageshow', listenForPhones)
  window.removeEventListener('storage', pauseChanged)
  disconnect()
}
watch(() => !!props.documents, ready => ready ? listenForPhones() : disconnect())
onMounted(activatePhone)
onActivated(activatePhone)
onBeforeUnmount(deactivatePhone)
function draftSaved(key: string) {
  upload.value?.draftSaved(key)
}
const remainingPhotos = computed(() => photoLimit - (props.form.transportPhotos?.length ?? 0))
function openPhotoUpload(event: Event) {
  if (props.editable && event.currentTarget instanceof HTMLElement) uploadTrigger.value = event.currentTarget
}
function closeUpload() {
  const trigger = uploadTrigger.value
  uploadTrigger.value = undefined
  // Wait until the modal has released its focus trap before returning to either toolbar.
  void nextTick(() => trigger?.focus({ preventScroll: true }))
}

async function addPhotos(photos: TransportPhoto[], notes?: PhotoNotes) {
  if (!uploadOpen.value || !props.editable || !photos.length || photos.length > remainingPhotos.value) return
  if (notes) props.form.transportPhotoNotes = appendPhotoNotes(props.form.transportPhotoNotes, notes)
  props.form.transportPhotos = [...(props.form.transportPhotos ?? []), ...photos]
  closeUpload()
  if (!hasReport.value) return
  switchPreview('运输报告')
  await nextTick()
  viewport.value?.querySelector('.photo-strip:last-of-type')?.scrollIntoView?.({ block: 'nearest' })
}

watch([hasReport, () => props.form], () => {
  uploadTrigger.value = undefined
  switchPreview('左右并排')
})
onDeactivated(() => { deactivatePhone(); uploadTrigger.value = undefined })

async function focusField(side: '运输报告' | '申请单', selector: string) {
  if (side === '运输报告' ? !showReport.value : !showCover.value) switchPreview(side)
  await nextTick()
  viewport.value?.querySelector<HTMLElement>(selector)?.focus()
}

defineExpose({ invalidCount, focusField, openPhotoUpload, uploadOpen, phoneStatus, stopPhone, paused, resumePhone, draftSaved })

async function jumpTo(part: 'items' | 'footer') {
  if (!showCover.value) switchPreview('申请单')
  wholePage.value = false
  await nextTick()
  const area = viewport.value
  if (!area) return
  area.scrollLeft = 0
  const target = part === 'items' ? 'A17' : 'A' + (44 + extra.value)
  scrollToPart(area.querySelector(`[data-cell="${target}"]`))
  area.querySelector<HTMLElement>(part === 'items' ? '.test-tables input' : 'textarea[aria-label="备注"]')
    ?.focus({ preventScroll: true })
}

function position([left, top, w, h]: readonly number[]) {
  return { left: left + 'px', top: top + 'px', width: w + 'px', height: h + 'px' }
}

function displayValue(ref: string, text?: string) {
  if (ref === 'A1') return props.form.companyHeading ?? applicationHeading(props.form.factoryId) ?? text?.trim()
  if (ref === 'A3' && report.value) return 'QA 测试申请单    Q.A Test Report'
  // The editor renders the remarks caption as the textarea's clickable label.
  if (props.editable || customCells.value.has(ref)) return ref === shiftedRef('A45', extra.value) ? undefined : text?.trim()
  const value = values.value.cells[ref]
  if (value === undefined) return text?.trim()
  return ref === 'B8' || ref === shiftedRef('J50', extra.value) ? value.replaceAll('-', '/') : value
}

onMounted(async () => {
  if (typeof ResizeObserver !== 'undefined') {
    observer = new ResizeObserver(([entry]) => {
      if (!entry?.contentRect.width) return
      // Reattaching the cached form can change its own height while it scales.
      if (resizeFrame !== undefined) cancelAnimationFrame(resizeFrame)
      resizeFrame = requestAnimationFrame(() => {
        resizeFrame = undefined
        available.value = entry.contentRect.width
        if (!props.editable && entry.contentRect.height) availableHeight.value = entry.contentRect.height
      })
    })
    observer.observe(viewport.value!)
  }
  window.addEventListener('resize', measureHeight)
  if (props.editable) return
  try {
    const { template, variants } = await loadEpAssets('application')
    if (disposed) return
    const urls: Record<string, string> = {}
    for (const { id, media } of sheet.value.controls) {
      for (const flag of [false, true]) {
        const png = (flag ? variants : template)[media]
        if (png) urls[id + '-' + flag] = URL.createObjectURL(new Blob([new Uint8Array(png)], { type: 'image/png' }))
      }
    }
    images.value = urls
  } catch {
    // The labels and check states are also available without the original WPS images.
  }
})
onBeforeUnmount(() => {
  disposed = true
  window.removeEventListener('resize', measureHeight)
  observer?.disconnect()
  if (resizeFrame !== undefined) cancelAnimationFrame(resizeFrame)
  Object.values(images.value).forEach(url => URL.revokeObjectURL(url))
})
</script>

<template>
  <section :class="editable ? 'editor' : 'preview'" :aria-label="editable ? '申请表首页填写' : '申请表首页预览'">
    <header ref="tools">
      <strong v-if="!editable">申请表记录预览</strong>
      <nav v-else aria-label="申请单定位">
        <button type="button" @click="jumpTo('items')"><ListChecks :size="15" aria-hidden="true" />S/S 数量 · Result 结果</button>
        <button type="button" @click="jumpTo('footer')"><PenLine :size="14" aria-hidden="true" />表尾 · 备注与签核</button>
      </nav>
      <div v-if="report" class="modes" role="group" :aria-label="editable ? '填写范围' : '预览范围'">
        <template v-for="option in previewModes" :key="option">
          <button type="button" :aria-pressed="mode === option" @click="switchPreview(option)">{{ option }}</button>
          <button v-if="editable && option === '申请单'" type="button" class="photo-upload" aria-haspopup="dialog"
            :aria-expanded="uploadOpen" @click="openPhotoUpload">
            <Camera :size="15" aria-hidden="true" />拍照上传
          </button>
        </template>
      </div>
      <TransportFontColor v-if="editable && showReport" ref="fontPicker" :target="appendix?.fontTarget"
        @apply="appendix?.applyFont($event)" @column="appendix?.selectColumn()" />
      <span v-if="editable && invalidCount" class="qae-field-error" role="alert">运输报告的缺陷数请填写 0 或正整数。</span>
      <span v-else-if="editable" class="toy-note">
        <output aria-label="测试项目选择提示">已勾选 {{ form.items.length }} 项</output> · 请按订单核对测试标准
      </span>
      <div class="zoom">
        <button type="button" :aria-pressed="wholePage" @click="togglePage">
          <FileText :size="14" aria-hidden="true" />{{ wholePage ? '还原大小' : '查看整页' }}
        </button>
        <button v-if="available < width && !wholePage" type="button" @click="zoom = fullSize ? 'fit' : 'original'">
          <component :is="fullSize ? Minimize2 : Maximize2" :size="14" aria-hidden="true" />
          {{ fullSize ? '适合宽度' : '原始大小' }}
        </button>
      </div>
    </header>
    <TransportPhotoUpload v-if="editable && (standby || uploadOpen || phoneStatus.active || phoneStatus.count)" ref="upload"
      :standby="standby" @pause="stopPhone" @halt="standby = false" @started="paused = false"
      :open="uploadOpen" @status="updatePhone" :remaining="remainingPhotos" :pending-report="!hasReport"
      :form="form" :scope="scope" :documents="documents" :number-preview="numberPreview"
      @close="closeUpload" @add="addPhotos" />
    <div ref="viewport" class="viewport" tabindex="0" aria-label="首页">
      <div class="paper" :style="{ width: contentWidth * scale + 'px', height: height * scale + 'px' }">
        <div v-if="editable || showCover" v-show="showCover" class="sheet"
          @focusin="appendix?.clearSelection()" @pointerdown="appendix?.clearSelection()"
          :style="{ gridTemplateColumns: columns, gridTemplateRows: rows,
          width: coverWidth + 'px', transform: 'scale(' + scale + ')' }">
          <div v-for="cell in cells" :key="cell.ref" class="cell" :data-cell="cell.ref"
            :class="{ named: otherCells.has(cell.ref), note: cell.y === 46 + extra, conclusion: cell.y === 47 + extra }"
            :title="editable ? undefined : values.cells[cell.ref]" :style="[styles[cell.style], {
              gridColumn: cell.x + ' / span ' + (cell.ref === 'K4' ? 2 : cell.w || 1), gridRow: cell.y + ' / span ' + (cell.h || 1),
            }]">
            <slot v-if="editable && cell.ref === 'A1'" name="heading" :defaultHeading="applicationHeading(form.factoryId) ?? cell.text?.trim() ?? ''" />
            <span v-else :style="editable ? undefined : { color: applicationCellColor(cell.ref, values.cells[cell.ref], 'screen', extra) }">{{ displayValue(cell.ref, cell.text) }}</span>
          </div>
          <i v-for="(box, index) in editable ? [] : sheet.lines" :key="index" class="line" :style="position(box)" />
          <slot v-if="editable" />
          <div v-for="control in editable ? [] : sheet.controls" :key="'check-' + control.id" class="control"
            :style="position(control.box)" :title="control.label" role="checkbox" aria-readonly="true"
            :aria-label="control.label" :aria-checked="values.checked.has(control.id)">
            <span v-if="verdictIds.has(control.id)" class="colored-verdict">
              <i class="verdict-box" :style="values.fills[control.id] ? { backgroundColor: values.fills[control.id], color: verdictInk(values.fills[control.id]!) } : undefined"
                aria-hidden="true"></i>{{ control.label }}
            </span>
            <img v-else-if="images[control.id + '-' + values.checked.has(control.id)]"
              :src="images[control.id + '-' + values.checked.has(control.id)]" alt="">
            <span v-else>{{ values.checked.has(control.id) ? '☑' : '☐' }} {{ control.label }}</span>
          </div>
        </div>
        <TransportPreview v-if="report && showReport" ref="appendix" :layout="report" :heights="reportHeights"
          @font-menu="fontPicker?.show($event)"
          :draft="editable ? form : undefined" :scope="scope"
          :heading="displayValue('A1', sheet.cells.find(c => c.ref === 'A1')?.text) ?? ''"
          :style="{ left: visibleCoverWidth * scale + 'px', width: contentWidth - visibleCoverWidth + 'px', transform: 'scale(' + scale + ')' }" />
      </div>
      <div v-if="$slots.actions" ref="actionRow" class="action-row" :style="{ maxWidth: contentWidth * scale + 'px' }">
        <slot name="actions" />
      </div>
    </div>
  </section>
</template>

<style scoped>
.preview {
  display: flex; flex-direction: column; flex: 1; min-height: 0; min-width: 0;
  padding: 0 14px 14px; border-radius: 9px; background: #f2f5f7; font-size: 13px;
}
.preview header { flex-shrink: 0; padding-block: 6px; }
.modes { display: inline-flex; gap: 2px; background: white; border: 1px solid #d7e3e4; border-radius: 8px; padding: 2px; }
.modes button { padding: 5px 10px; border-radius: 6px; line-height: 1.3; }
.modes button[aria-pressed="true"] { color: white; background: #00665c; font-weight: 600; }
.modes button[aria-pressed="false"]:hover { background: #ecf8f6; }
.modes .photo-upload { color: #00665c; background: #e6f7f3; white-space: nowrap; }
.modes .photo-upload:hover { background: #caf1e8; }
.preview .viewport { flex: 1; overflow: auto; overscroll-behavior: contain; }
.editor { min-width: 0; padding: 16px; background: #f1f5f7; border-radius: 8px; margin-top: 14px; }
.editor header { min-height: 30px; padding-bottom: 8px; color: var(--qae-ink); font-size: 14px; font-weight: 600; }
.editor header button { font: inherit; }
.editor .paper {
  --sheet-font: 600 17px/1.2 Arial, var(--font-sans);
  --sheet-blue: #103887;
  font: var(--sheet-font);
  outline: 1px solid #c7d0d5;
}
header, nav, .zoom { display: flex; align-items: center; gap: 4px 10px; flex-wrap: wrap; }
header { min-height: 42px; justify-content: space-between; }
button { display: inline-flex; align-items: center; gap: 5px; padding: 5px 4px; color: var(--qae-teal-deep, #0b3b36); font-size: 12px; }
button:hover, button:focus-visible { text-decoration: underline; }
nav button { font-weight: 600; }
.viewport { overflow-x: auto; min-width: 0; }
.action-row { position: sticky; left: 0; margin-inline: auto; padding-block: 5px; }
.paper { position: relative; overflow: clip; margin-inline: auto; background: white; }
.sheet { display: grid; position: absolute; top: 0; left: 0; transform-origin: top left; color: black; }
.cell {
  display: flex; flex-direction: column; min-width: 0; min-height: 0; overflow: hidden;
  white-space: pre; line-height: 1.12; background: white;
}
.cell > span { padding-inline: 2px; overflow: hidden; text-overflow: ellipsis; }
.cell[data-cell="K4"] { border-right: 2px solid black; }
.editor .cell:not([data-cell="A1"], [data-cell="A3"]) { box-shadow: inset -1px -1px #e5e5e5; }
.editor .cell { user-select: none; }
.preview .cell[data-cell="A10"] span { font-size: 14px; }
.preview .cell.conclusion span { font-size: 13px; }
.editor .cell > span { font: var(--sheet-font); white-space: nowrap; padding-inline: 3px 1px; }
.editor .cell[data-cell="A1"] :deep(.company-heading) {
  font: 700 21px/1.2 Arial, var(--font-sans); color: var(--sheet-blue);
}
.editor .cell[data-cell="A3"] span { font-size: 20px; }
.editor .cell:is([data-cell="A17"], [data-cell="G17"]) span { font-size: 18px; }
.editor .cell:is([data-cell="A5"], [data-cell="D8"], .conclusion) span { font-size: 16px; }
.editor .cell:is([data-cell="E18"], [data-cell="F18"], [data-cell="K18"], [data-cell="L18"]) span {
  font-size: 16px; text-align: center; color: #102a3b; padding-inline: 1px;
}
.cell.named span { margin-left: 126px; text-align: right; white-space: nowrap; }
.preview .cell.note span {
  font-size: 13px; line-height: 14px; white-space: pre-wrap; overflow-wrap: anywhere; overflow: auto;
}
.sheet::after {
  content: ""; position: absolute; inset: 0; grid-area: 1 / 1 / -2 / 13;
  border: 2px solid #000; pointer-events: none;
}
.cell[data-cell="A9"] { overflow: visible; z-index: 1; }
.cell[data-cell="A9"] span { width: max-content; overflow: visible; }
.line, .control { position: absolute; }
.line { border-top: 1px solid black; }
.control { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font: 14px/1.4 SimSun, serif; }
.control img { width: 100%; height: 100%; display: block; }
.colored-verdict { display: flex; align-items: center; gap: 5px; height: 100%; font-size: 15px; }
.sheet :deep(.verdict input.verdict-box), .colored-verdict .verdict-box {
  display: block; appearance: none; flex: none; width: 20px; height: 20px; border-radius: 3px;
  background: white; color: black; box-shadow: inset 0 0 0 1px rgb(15 23 42 / 50%); print-color-adjust: exact;
}
.sheet :deep(.verdict input:checked)::after, .control[aria-checked="true"] .verdict-box::after {
  content: ""; display: block; width: 100%; height: 100%; background: currentColor;
  clip-path: polygon(6% 54%, 19% 41%, 38% 60%, 79% 19%, 91% 31%, 38% 85%);
}
@media (forced-colors: active) {
  .sheet :deep(.verdict input.verdict-box) { appearance: auto; }
  .sheet :deep(.verdict input:checked)::after { display: none; }
}
@media (max-width: 600px) {
  .modes { order: 1; width: 100%; }
  .modes button { flex: 1 0 auto; justify-content: center; padding: 6px 2px; }
  .preview { padding: 0 6px 6px; }
  .editor { padding: 6px 0 0; background: transparent; }
  nav { column-gap: 4px; }
}
</style>
