<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { ChevronDown, Download, FileSpreadsheet, ImagePlus, Minus, Plus, X } from '@lucide/vue'
import EpSheetGrid from './EpSheetGrid.vue'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import Button from '@/components/ui/button/Button.vue'
import type { EpReportData } from '../types'
import {
  cellKey,
  currentEpReport,
  reportFieldText,
  epLayout,
  exportEpReport,
  fitPhoto,
  initialCheck,
  invalidCount,
  loadEpAssets,
  sampleQuantity,
  setReportCell,
  toggleControl,
  type EpAssets,
  type EpCell,
  type EpPicture,
} from './report'

const props = defineProps<{
  initial: EpReportData
  existing: boolean
  readonly: boolean
}>()
const emit = defineEmits<{ close: []; save: [data: EpReportData] }>()
const initial = currentEpReport(props.initial)
const data = ref<EpReportData>({
  ...initial,
  cells: { ...initial.cells },
  checks: { ...initial.checks },
  photos: { ...initial.photos },
})
const { sheets, styles: cellStyles } = epLayout(props.initial.format)
const active = ref(0)
const editingIssuer = ref(false)
const sheet = computed(() => sheets[active.value]!)
const viewport = ref<HTMLElement>()
const available = ref(0)
const zoomBySheet = ref<(number | null)[]>(sheets.map(() => 100))
const selectedRefs = ref(sheets.map(() => 'A1'))
const scrollPositions = sheets.map(() => ({ top: 0, left: 0 }))
const selection = computed(
  () => sheet.value.cells.find((c) => c.ref === selectedRefs.value[active.value])!,
)
const address = ref('A1')
const expandedBar = ref(false)
const formulaReadonly = computed(
  () =>
    props.readonly ||
    !selection.value.label ||
    (active.value === 2 && selection.value.ref === 'A1'),
)
const width = computed(() => sheet.value.widths.reduce((sum, n) => sum + n, 0))
const height = computed(() => sheet.value.heights.reduce((sum, n) => sum + n, 0))
const scale = computed(
  () =>
    (zoomBySheet.value[active.value] ?? (100 * (available.value || width.value)) / width.value) /
    100,
)
const percent = computed(() => Math.round(scale.value * 100))
const rowGutter = 38
const assets = shallowRef<EpAssets>()
const pictures = shallowRef<Record<string, string>>({})
const loadError = ref(false)
const error = ref('')
const dirty = ref(false)
const confirmClose = ref(false)
const photoBusy = ref(false)
let disposed = false
let observer: ResizeObserver | undefined

onMounted(loadAssets)
watch(viewport, (element) => {
  observer?.disconnect()
  if (!element) return
  const update = () => {
    available.value = Math.max(1, element.clientWidth - rowGutter)
  }
  update()
  if (typeof ResizeObserver !== 'undefined') {
    observer = new ResizeObserver(update)
    observer.observe(element)
  }
})
onBeforeUnmount(() => {
  disposed = true
  observer?.disconnect()
  Object.values(pictures.value).forEach((url) => URL.revokeObjectURL(url))
})
async function loadAssets() {
  loadError.value = false
  try {
    const loaded = await loadEpAssets(data.value.format)
    if (disposed) return
    const urls: Record<string, string> = {}
    for (const page of sheets)
      for (const control of page.controls) {
        for (const checked of [false, true]) {
          const bytes = (checked === initialCheck(control.id) ? loaded.template : loaded.variants)[
            control.media
          ]!
          urls[`${control.id}-${checked}`] = URL.createObjectURL(
            new Blob([new Uint8Array(bytes)], { type: 'image/png' }),
          )
        }
      }
    pictures.value = urls
    assets.value = loaded
  } catch {
    if (!disposed) loadError.value = true
  }
}
function chooseSheet(index: number) {
  if (index === active.value) return
  if (viewport.value)
    scrollPositions[active.value] = {
      top: viewport.value.scrollTop,
      left: viewport.value.scrollLeft,
    }
  editingIssuer.value = false
  active.value = index
  address.value = selectedRefs.value[index]!
  void nextTick(() => viewport.value?.scrollTo?.(scrollPositions[index]!))
}
function selectCell(cell: EpCell) {
  selectedRefs.value[active.value] = cell.ref
  address.value = cell.ref
}
function goToAddress(event: Event) {
  const input = event.target as HTMLInputElement
  const match = /^([A-Z])([1-9]\d*)$/.exec(address.value.trim().toUpperCase())
  const column = match ? match[1]!.charCodeAt(0) - 64 : 0
  const row = Number(match?.[2] ?? 0)
  const target = sheet.value.cells.find(
    (c) => column >= c.x && column < c.x + (c.w ?? 1) && row >= c.y && row < c.y + (c.h ?? 1),
  )
  if (!target) {
    input.setCustomValidity('请输入本页已有单元格的地址，图片区域可直接点选')
    input.reportValidity()
    return
  }
  selectCell(target)
  const cell = viewport.value?.querySelector<HTMLElement>(`[data-cell="${target.ref}"]`)
  cell?.scrollIntoView?.({ block: 'nearest', inline: 'nearest' })
  const focusTarget = cell?.querySelector<HTMLElement>('input, textarea, button') ?? cell
  focusTarget?.focus({ preventScroll: true })
}
function setZoom(value: number) {
  if (Number.isFinite(value))
    zoomBySheet.value[active.value] = Math.max(10, Math.min(400, Math.round(value)))
}
function commitZoom(event: Event) {
  const input = event.target as HTMLInputElement
  setZoom(input.valueAsNumber)
  input.value = String(percent.value)
}
function cellValue(cell: EpCell) {
  const value = cell.label ? data.value.cells[cellKey(active.value, cell.ref)] : undefined
  if (value === undefined) return cell.text ?? ''
  return props.readonly ? reportFieldText(cell, value) : value
}
function singleLine(cell: EpCell) {
  return (
    Boolean(cell.kind) ||
    (sheet.value.heights[cell.y - 1]! < 44 &&
      (cell.h ?? 1) === 1 &&
      !cellStyles[cell.style]?.whiteSpace)
  )
}
function inputType(cell: EpCell) {
  return cell.kind === 'date' ? 'date' : cell.kind === 'count' ? 'number' : 'text'
}
async function startIssuerEdit() {
  editingIssuer.value = true
  await nextTick()
  viewport.value?.querySelector<HTMLElement>('[data-cell=A1] textarea')?.focus()
}
function edit(cell: EpCell, event: Event) {
  if (props.readonly || !cell.label || (active.value === 2 && cell.ref === 'A1')) return
  dirty.value = true
  error.value = ''
  setReportCell(
    data.value,
    cellKey(active.value, cell.ref),
    (event.target as HTMLInputElement).value,
  )
}
function check(id: number) {
  if (props.readonly) return
  dirty.value = true
  toggleControl(data.value, id)
}
function position(box: number[]) {
  return {
    left: box[0] + 'px',
    top: box[1] + 'px',
    width: box[2] + 'px',
    height: box[3] + 'px',
  }
}
async function upload(photo: EpPicture, e: Event) {
  const input = e.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file || props.readonly) return
  photoBusy.value = true
  try {
    data.value.photos[photo.media] = await fitPhoto(file, photo)
    dirty.value = true
    error.value = ''
  } catch {
    error.value = '图片读取失败，请选择 JPG、PNG 或 WebP 图片。'
  } finally {
    photoBusy.value = false
    input.value = ''
  }
}
function requestClose() {
  if (dirty.value) confirmClose.value = true
  else emit('close')
}
async function fieldError(sheetIndex: number, ref: string, message: string) {
  chooseSheet(sheetIndex)
  error.value = message
  await nextTick()
  viewport.value?.querySelector<HTMLElement>(`[data-cell="${ref}"] :is(input,textarea)`)?.focus()
}
function checkCounts() {
  const cell = invalidCount(data.value)
  if (cell) void fieldError(1, cell.ref, '缺陷数须为零或正整数')
  return !cell
}
function save() {
  if (props.readonly || photoBusy.value) return
  for (const [key, title] of [
    ['B6', '产品名称'],
    ['E6', '货号'],
    ['E8', '交办数量（正整数）'],
  ] as const) {
    const value = data.value.cells['1!' + key]?.trim() ?? ''
    if (!value || (key === 'E8' && !sampleQuantity(value))) {
      void fieldError(0, key, '请填写' + title)
      return
    }
  }
  if (checkCounts()) emit('save', data.value)
}
function download() {
  if (!assets.value || photoBusy.value || !checkCounts()) return
  try {
    const out = exportEpReport(data.value, assets.value)
    const url = URL.createObjectURL(
      new Blob([new Uint8Array(out)], {
        type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
      }),
    )
    const a = document.createElement('a')
    a.href = url
    a.download = (props.initial.documentName || props.initial.format ||
      [
        data.value.cells['1!H6'],
        data.value.cells['1!E6'],
        data.value.cells['1!B6'],
        'EP全面测试报告',
      ]
        .filter(Boolean)
        .join(' ')
        .replace(/[\\/:*?"<>|]/g, '_')) + '.xlsx'
    a.click()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
    error.value = ''
  } catch {
    error.value = '导出失败，请检查填写内容后重试。'
  }
}
</script>

<template>
  <Dialog
    :open="true"
    @update:open="
      (value) => {
        if (!value) requestClose()
      }
    "
  >
    <DialogContent class="ep-editor" :show-close-button="false">
      <header class="ep-head">
        <div class="ep-brand">
          <FileSpreadsheet :size="23" aria-hidden="true" />
          <div>
            <DialogTitle>{{
              readonly ? '查看 EP 报告' : existing ? '编辑 EP 报告' : '创建 EP 报告'
            }}</DialogTitle>
            <DialogDescription>银辉全面测试报告 · 格式 {{ data.format ?? '01' }}</DialogDescription>
          </div>
        </div>
        <button type="button" aria-label="关闭 EP 报告" @click="requestClose">
          <X :size="19" />
        </button>
      </header>
      <div
        class="ep-formula"
        :class="{ expanded: expandedBar && !singleLine(selection) }"
        role="group"
        aria-label="编辑栏"
      >
        <input
          v-model="address"
          class="ep-address"
          aria-label="单元格地址"
          title="输入地址后按 Enter 定位"
          spellcheck="false"
          @focus="($event.target as HTMLInputElement).select()"
          @input="($event.target as HTMLInputElement).setCustomValidity('')"
          @keydown.enter.prevent="goToAddress"
          @blur="address = selection.ref"
        />
        <span class="ep-fx" aria-hidden="true">ƒx</span>
        <input
          v-if="singleLine(selection)"
          :type="inputType(selection)"
          :min="selection.kind === 'count' ? 0 : undefined"
          aria-label="公式栏"
          :readonly="formulaReadonly"
          :value="cellValue(selection)"
          @input="edit(selection, $event)"
        />
        <textarea
          v-else
          aria-label="公式栏"
          :readonly="formulaReadonly"
          :rows="expandedBar ? 3 : 1"
          :value="cellValue(selection)"
          spellcheck="false"
          @input="edit(selection, $event)"
        />
        <button
          type="button"
          :aria-label="expandedBar ? '收起公式栏' : '展开公式栏'"
          :aria-expanded="expandedBar && !singleLine(selection)"
          :disabled="singleLine(selection)"
          @click="expandedBar = !expandedBar"
        >
          <ChevronDown :size="15" />
        </button>
      </div>
      <div
        ref="viewport"
        class="ep-viewport"
        :aria-label="sheet.name"
        :style="{ '--ep-row-gutter': rowGutter + 'px' }"
      >
        <EpSheetGrid
          :widths="sheet.widths"
          :heights="sheet.heights"
          :scale="scale"
          :selected="selection"
        >
          <div
            class="ep-frame"
            :style="{
              width: width * scale + 'px',
              height: height * scale + 'px',
            }"
          >
            <div
              class="ep-sheet"
              :style="{
                width: width + 'px',
                height: height + 'px',
                transform: 'scale(' + scale + ')',
                gridTemplateColumns: sheet.widths.map((n) => n + 'px').join(' '),
                gridTemplateRows: sheet.heights.map((n) => n + 'px').join(' '),
              }"
            >
              <div
                v-for="cell in sheet.cells"
                :key="active + '-' + cell.ref"
                class="ep-cell"
                :data-cell="cell.ref"
                :class="{ 'ep-selected': selection.ref === cell.ref }"
                tabindex="-1"
                @click="selectCell(cell)"
                @focusin="selectCell(cell)"
                :style="[
                  cellStyles[cell.style],
                  {
                    gridColumn: cell.x + ' / span ' + (cell.w || 1),
                    gridRow: cell.y + ' / span ' + (cell.h || 1),
                  },
                ]"
              >
                <span v-if="cell.ref === 'A1' && active === 2">{{ cellValue(cell) }}</span>
                <button
                  v-else-if="cell.ref === 'A1' && !readonly && !editingIssuer"
                  class="ep-issuer"
                  type="button"
                  aria-label="编辑报告出具单位"
                  @click="startIssuerEdit"
                >
                  {{ cellValue(cell) || '填写报告出具单位' }}
                </button>
                <template v-else-if="cell.label && !readonly">
                  <input
                    v-if="singleLine(cell)"
                    :type="inputType(cell)"
                    :min="cell.kind === 'count' ? 0 : undefined"
                    :aria-label="cell.label"
                    :value="cellValue(cell)"
                    @input="edit(cell, $event)"
                  />
                  <textarea
                    v-else
                    @blur="editingIssuer = false"
                    :aria-label="cell.label"
                    :value="cellValue(cell)"
                    spellcheck="false"
                    @input="edit(cell, $event)"
                  />
                </template>
                <span v-else>{{ cellValue(cell) }}</span>
              </div>
              <span
                v-for="(box, index) in sheet.lines"
                :key="'line' + index"
                class="ep-line"
                :style="position(box)"
              />
              <button
                v-for="control in sheet.controls"
                :key="control.id"
                type="button"
                class="ep-check"
                :aria-label="control.label"
                :aria-pressed="data.checks[control.id] ?? initialCheck(control.id)"
                :disabled="readonly"
                :style="position(control.box)"
                @click="check(control.id)"
              >
                <img
                  v-if="assets"
                  :src="
                    pictures[
                      control.id + '-' + (data.checks[control.id] ?? initialCheck(control.id))
                    ]
                  "
                  alt=""
                />
                <span v-else
                  >{{ (data.checks[control.id] ?? initialCheck(control.id)) ? '☑' : '☐' }}
                  {{ control.label }}</span
                >
              </button>
              <div
                v-for="photo in sheet.photos"
                :key="photo.media"
                class="ep-photo"
                :style="position(photo.box)"
              >
                <img
                  v-if="data.photos[photo.media]"
                  :src="data.photos[photo.media]"
                  :alt="photo.label"
                />
                <label
                  v-if="!readonly"
                  :class="{ filled: !!data.photos[photo.media] }"
                  :title="'更换' + photo.label"
                >
                  <ImagePlus :size="19" aria-hidden="true" />{{ photo.label }}
                  <input
                    type="file"
                    accept="image/jpeg,image/png,image/webp"
                    :aria-label="'上传' + photo.label"
                    :disabled="photoBusy"
                    @change="upload(photo, $event)"
                  />
                </label>
              </div>
            </div>
          </div>
        </EpSheetGrid>
      </div>
      <div v-if="confirmClose" class="ep-alert" role="alert">
        <span>放弃尚未保存的填写内容？</span><button @click="confirmClose = false">继续填写</button
        ><button @click="emit('close')">放弃并关闭</button>
      </div>
      <div v-if="loadError || error" class="ep-alert" role="alert">
        {{ loadError ? '模板加载失败。' : error }}
        <button v-if="loadError" @click="loadAssets">重试</button>
      </div>
      <div class="ep-status">
        <div role="group" aria-label="工作表" class="ep-tabs">
          <button
            v-for="(page, index) in sheets"
            :key="page.name"
            type="button"
            :aria-pressed="active === index"
            @click="chooseSheet(index)"
          >
            {{ page.name }}
          </button>
        </div>
        <div class="ep-zoom" role="group" aria-label="工作表缩放">
          <button
            type="button"
            class="ep-fit"
            :aria-pressed="zoomBySheet[active] == null"
            @click="zoomBySheet[active] = null"
          >
            适合宽度
          </button>
          <label class="ep-percent"
            ><input
              aria-label="缩放百分比"
              type="number"
              min="10"
              max="400"
              :value="percent"
              @change="commitZoom"
              @keydown.enter.prevent="commitZoom"
            />%</label
          >
          <button
            type="button"
            aria-label="缩小"
            :disabled="percent <= 10"
            @click="setZoom(percent - 10)"
          >
            <Minus :size="15" />
          </button>
          <input
            type="range"
            min="10"
            max="400"
            step="1"
            :value="percent"
            aria-label="缩放滑块"
            @input="setZoom(($event.target as HTMLInputElement).valueAsNumber)"
          />
          <button
            type="button"
            aria-label="放大"
            :disabled="percent >= 400"
            @click="setZoom(percent + 10)"
          >
            <Plus :size="15" />
          </button>
        </div>
      </div>
      <footer class="ep-footer">
        <span>{{ readonly ? '建单资料预览 · 最新填写内容保存在本机 WPS 文件中' : '当前页面保存，刷新前请导出' }}</span>
        <Button variant="outline" size="sm" :disabled="!assets || photoBusy" @click="download"
          ><Download :size="15" />{{ readonly ? '导出建单资料' : '导出 Excel' }}</Button
        >
        <Button v-if="!readonly" size="sm" :disabled="photoBusy" @click="save">{{
          existing ? '保存更改' : '创建测试单'
        }}</Button>
      </footer>
    </DialogContent>
  </Dialog>
</template>

<style scoped>
:global([data-slot='dialog-content'].ep-editor) {
  width: calc(100% - 24px);
  max-width: none;
  height: min(96dvh, 1080px);
  max-height: 96dvh;
  padding: 0;
  gap: 0;
  background: #f9faf8;
  color: #182c29;
}
.ep-head,
.ep-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 12px 20px;
  background: white;
  flex: none;
}
.ep-head {
  padding-block: 15px;
  border-bottom: 1px solid #d9e2de;
}
.ep-brand {
  display: flex;
  align-items: center;
  gap: 12px;
}
.ep-brand > svg {
  color: #087665;
}
.ep-brand h2 {
  font-size: 18px;
  font-weight: 700;
  line-height: 1.3;
}
.ep-brand p,
.ep-footer > span {
  font-size: 12px;
  color: #566863;
}
.ep-head > button {
  padding: 7px;
  cursor: pointer;
}
.ep-formula {
  display: grid;
  grid-template-columns: 76px 36px minmax(0, 1fr) 28px;
  align-items: start;
  gap: 0;
  padding: 5px 10px;
  background: #f3f5f4;
  border-bottom: 1px solid #c7cecb;
}
.ep-formula input,
.ep-formula textarea,
.ep-formula button,
.ep-fx {
  min-width: 0;
  height: 28px;
  padding: 3px 7px;
  background: white;
  border: 1px solid #c2cbc6;
  font-family: inherit;
  font-size: 15px;
  line-height: 20px;
}
.ep-address {
  text-align: center;
  border-radius: 4px;
  font-variant-numeric: tabular-nums;
}
.ep-formula textarea {
  resize: none;
  white-space: pre-wrap;
  border-right: 0;
}
.ep-formula.expanded textarea {
  height: 70px;
}
.ep-formula :is(input, textarea):focus-visible {
  outline: 2px solid #087959;
  outline-offset: -2px;
}
.ep-formula .ep-fx {
  border: 0;
  align-self: start;
  background: transparent;
  text-align: center;
  font:
    italic 17px/22px Georgia,
    serif;
  color: #53675c;
}
.ep-formula button {
  display: grid;
  place-items: center;
  border-left: 0;
  border-radius: 0 4px 4px 0;
  cursor: pointer;
}
.ep-formula.expanded button svg {
  transform: rotate(180deg);
}
.ep-status {
  display: flex;
  flex: none;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 3px 12px;
  padding: 0 10px;
  background: #f4f6f5;
  border-top: 1px solid #c6cec9;
}
.ep-tabs {
  display: flex;
}
.ep-tabs button {
  font-size: 13px;
  padding: 7px 12px;
  cursor: pointer;
}
.ep-tabs button[aria-pressed='true'] {
  background: white;
  box-shadow: inset 0 -2px #087959;
  color: #075e52;
  font-weight: 700;
}
.ep-zoom {
  display: flex;
  align-items: center;
  gap: 4px;
  font-size: 12px;
}
.ep-zoom button {
  display: grid;
  place-items: center;
  min-width: 25px;
  min-height: 26px;
  border-radius: 4px;
  cursor: pointer;
}
.ep-zoom button:disabled {
  opacity: 0.4;
}
.ep-zoom button:hover,
.ep-tabs button:hover {
  background: #e3eae6;
}
.ep-zoom .ep-fit {
  padding-inline: 7px;
}
.ep-fit[aria-pressed='true'] {
  color: #075e52;
  background: #dcebe4;
}
.ep-zoom input[type='range'] {
  width: clamp(65px, 8vw, 145px);
  accent-color: #087959;
}
.ep-percent {
  display: flex;
  align-items: center;
  font-variant-numeric: tabular-nums;
}
.ep-percent input {
  width: 4ch;
  min-height: 25px;
  text-align: right;
  appearance: textfield;
}
.ep-percent input::-webkit-inner-spin-button {
  appearance: none;
}
.ep-viewport {
  overflow: auto;
  scrollbar-gutter: stable;
  min-height: 0;
  flex: 1;
  scroll-padding: 25px 0 0 var(--ep-row-gutter);
  background: #c7cac8;
  overscroll-behavior: contain;
}
.ep-frame {
  position: relative;
  overflow: clip;
  grid-area: 2 / 2;
  background: white;
  box-shadow: 0 1px 5px #233c2b29;
}
.ep-sheet {
  display: grid;
  position: absolute;
  inset: 0;
  transform-origin: top left;
  background: white;
  isolation: isolate;
}
.ep-cell {
  display: flex;
  flex-direction: column;
  min-width: 0;
  min-height: 0;
  overflow: hidden;
  white-space: pre;
  line-height: 1.12;
  background: white;
}
.ep-cell > span {
  padding-inline: 2px;
  overflow: hidden;
}
.ep-selected {
  outline: 2px solid #087959;
  outline-offset: -2px;
}
/* Excel lets this single-line heading extend across the empty cells to its right. */
.ep-viewport[aria-label='首页'] [data-cell='A9'] {
  z-index: 1;
  overflow: visible;
}
.ep-viewport[aria-label='首页'] [data-cell='A9'] > span {
  width: max-content;
  overflow: visible;
}
.ep-issuer {
  white-space: pre-line;
  font: inherit;
  color: inherit;
  text-align: inherit;
  cursor: text;
  padding-inline: 2px;
}
.ep-cell :is(input, textarea) {
  color: inherit;
  font: inherit;
  line-height: inherit;
  text-align: inherit;
  min-height: 0;
  width: 100%;
  background: transparent;
  border: 0;
  border-radius: 0;
  padding: 1px 2px;
  resize: none;
  outline-offset: -2px;
}
.ep-cell input {
  height: 100%;
}
.ep-cell textarea {
  height: 100%;
  white-space: pre-wrap;
}
.ep-cell :is(input, textarea):hover {
  box-shadow: inset 0 0 0 1px #87aa9f;
}
.ep-cell :is(input, textarea):focus,
.ep-check:focus-visible,
.ep-photo:focus-within {
  outline: 2px solid #00856c;
  outline-offset: -2px;
  background-color: #effcf6;
}
.ep-line,
.ep-check,
.ep-photo {
  position: absolute;
}
.ep-line {
  border-top: 1px solid #000;
  pointer-events: none;
}
.ep-check {
  padding: 0;
  border: 0;
  text-align: left;
  cursor: pointer;
}
.ep-check:focus-visible {
  z-index: 2;
}
.ep-check img,
.ep-photo > img {
  width: 100%;
  height: 100%;
  display: block;
}
.ep-photo label {
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  border: 1px dashed #8caaa0;
  background: #f4f8f5;
  color: #36554a;
  cursor: pointer;
  font: 15px sans-serif;
}
.ep-photo label.filled {
  opacity: 0;
}
.ep-photo:hover label.filled,
.ep-photo:focus-within label.filled {
  opacity: 0.88;
}
.ep-photo input {
  position: absolute;
  inset: 0;
  width: 100%;
  opacity: 0;
  cursor: pointer;
}
.ep-footer {
  border-top: 1px solid #d9e2de;
  justify-content: flex-end;
}
.ep-footer > span {
  margin-right: auto;
}
.ep-alert {
  display: flex;
  gap: 12px;
  align-items: center;
  flex-wrap: wrap;
  padding: 8px 20px;
  background: #fff3d9;
  color: #654716;
  font-size: 13px;
}
.ep-alert button {
  text-decoration: underline;
}
@media (max-width: 640px) {
  :global([data-slot='dialog-content'].ep-editor) {
    width: 100vw;
    height: 100dvh;
    max-height: 100dvh;
    border-radius: 0;
  }
  .ep-head,
  .ep-footer {
    padding: 9px 10px;
    gap: 6px;
  }
  .ep-tabs button {
    padding: 6px 8px;
  }
  .ep-status {
    padding: 2px 5px;
  }
  .ep-formula {
    grid-template-columns: 61px 30px minmax(0, 1fr) 26px;
  }
  .ep-footer > span {
    max-width: 100px;
    font-size: 11px;
  }
}
</style>
