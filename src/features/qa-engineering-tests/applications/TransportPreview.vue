<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { ArrowDown, ArrowUp, Ellipsis, Plus, Trash2 } from '@lucide/vue'
import { applicationCellColor, sampleQuantity, validTransportCount, type ApplicationForm, type TransportColumn } from './application'
import ApplicationOptionField from './ApplicationOptionField.vue'
import type { ApplicationScope } from './factory'
import { firstPhotoRow, transportGrid as grid, transportMergeCells, type transportLayout } from './transportLayout'
import { addTransportRow, pickTransportDescription, pickTransportItem, pickTransportRowItem, restoreTransportCheck, setTransportColor } from './transportEdits'
import { canDeleteTransportRow, type TransportArea } from './transportStructure'
import TransportCellMenu from './TransportCellMenu.vue'
import TransportPhotos from './TransportPhotos.vue'

const props = defineProps<{
  layout: ReturnType<typeof transportLayout>
  heading: string
  heights: number[]
  draft?: ApplicationForm
  scope?: ApplicationScope
}>()
const columns = grid.widths.map(n => n + 'fr').join(' ')
const emit = defineEmits<{ fontMenu: [anchor: HTMLElement] }>()
const blank = Array<string>(grid.columns.length).fill('')
const cellMenu = ref<InstanceType<typeof TransportCellMenu>>()
const appendix = ref<HTMLElement>()
async function restoreCheck() {
  if (!props.draft) return
  restoreTransportCheck(props.draft)
  await nextTick()
  appendix.value?.querySelector<HTMLInputElement>('.item.picker input[readonly]')?.focus({ preventScroll: true })
}

async function addCells(area: TransportArea) {
  if (!props.draft) return
  const key = addTransportRow(props.draft, area)
  await nextTick()
  const index = props.layout.tests.findIndex(row => row.key === key)
  if (index < 0) return
  const number = props.layout.rowNumber(index)
  const input = appendix.value?.querySelector<HTMLInputElement>(`[data-cell="M${number}"] input`)
  input?.focus({ preventScroll: true })
  input?.scrollIntoView?.({ block: 'nearest', inline: 'nearest' })
}

const pickers = [
  'transportItem', 'transportSample', 'transportCritical', 'transportMajor', 'transportMinor', 'description', 'result',
] as const
async function fillChoice(column: 'M' | 'R', key: string, part: number, text: string) {
  if (!props.draft) return
  if (column === 'M' && key === 'check') return pickTransportItem(props.draft, text)
  typing.value = undefined
  const pick = column === 'M' ? pickTransportRowItem : pickTransportDescription
  const target = pick(props.draft, key, part, text)
  if (!target) return
  await nextTick()
  const index = props.layout.tests.findIndex(row => row.key === target)
  if (index < 0) return
  const address = column + props.layout.rowNumber(index) + (part ? '-' + (part + 1) : '')
  appendix.value?.querySelector(`[data-cell="${address}"]`)?.scrollIntoView?.({ block: 'nearest', inline: 'nearest' })
}

const body = computed(() => {
  const { captionRow, tests, end, rowNumber, shortcuts } = props.layout
  const merged = transportMergeCells(props.layout)
  const indices = new Map(tests.map((_, index) => [rowNumber(index), index]))
  return Array.from({ length: end - firstPhotoRow }, (_, offset) => {
    const number = firstPhotoRow + offset + Number(firstPhotoRow + offset >= captionRow)
    const actions = shortcuts.filter(item => number === item.buttonRow)
      .map(item => ({
        ...item,
        label: `${number < captionRow ? '图片区' : '表尾'}向${item.above ? '上' : '下'}添加单元格`,
      }))
    const i = indices.get(number) ?? -1
    const row = props.layout.tests[i]
    const note = props.layout.photoTextRows.find(n => number >= n.row && number < n.row + n.span)
    const cells = (note ? [] : row?.values ?? blank).flatMap((_, j) => {
      const address = grid.columns[j] + String(number)
      const span = merged.get(address)
      if (span === null) return []
      const style = span ? {
        gridColumn: (j + 1) + ' / span ' + span.colspan,
        gridRow: number + ' / span ' + span.rowspan,
      } : undefined
      const owner = tests[span?.sourceRow ?? i]
      const parts = [owner?.values[j] ?? '', ...(owner?.splits[j] ?? [])]
      return parts.map((text, part) => {
        const divided = parts.length > 1
        const label = grid.titles[j]! + (divided ? ' 第' + (part + 1) + '格' : '')
        const inputLabel = '运输报告 ' + (owner?.name || '新增行 ' + number) + ' ' + label
        const manualItem = owner?.key.startsWith('extra:') && !owner.name
        const field = j === 0 && !manualItem && (part || owner?.key !== 'check') ? null : pickers[j]
        return {
          j, owner, part, text, label, inputLabel, field, i,
          id: owner ? owner.key + '/' + j + '/' + part : '',
          color: owner?.colors[j]?.[part] ?? undefined,
          address: address + (part ? '-' + (part + 1) : ''),
          style: divided ? {
            gridColumn: String(j + 1), gridRow: String(number), justifySelf: 'start',
            width: (100 / parts.length) + '%', marginLeft: (part * 100 / parts.length) + '%',
          } : style,
        }
      })
    })
    return { row, cells, number, i, actions, note }
  })
})
// Track the underlying cell, not its displayed worksheet address, as photo rows can grow.
const entries = computed(() => body.value.flatMap(line => line.cells.filter(c => c.owner)))
const selection = ref<string[]>([])
const selected = computed(() => new Set(selection.value))
const targets = computed(() => selection.value.length ? entries.value.filter(c => selected.value.has(c.id)) : [])
const fontTarget = computed(() => {
  const first = targets.value[0]
  if (!first) return
  const label = targets.value.length > 1 ? targets.value.length + ' 个单元格' : first.address + ' · ' + first.label
  const color = targets.value.every(c => c.color === first.color) ? first.color : null
  return { label, color, column: grid.titles[first.j]! }
})
function selectColumn() {
  const first = targets.value[0]
  if (first) selection.value = entries.value.filter(c => c.j === first.j).map(c => c.id)
}
function applyFont(color?: string) {
  if (!props.draft || appendix.value?.closest('fieldset:disabled')) return
  for (const cell of targets.value) {
    setTransportColor(props.draft, cell.owner!.key, grid.columns[cell.j] as TransportColumn, cell.part, color)
  }
}
function selectCell(id: string, extend = false) {
  if (!props.draft || !id) return
  const first = extend && entries.value.find(c => c.id === selection.value[0])
  const last = extend && entries.value.find(c => c.id === id)
  if (!first || !last || first === last) {
    selection.value = [id]
    return
  }
  const inside = (n: number, a: number, b: number) => n >= Math.min(a, b) && n <= Math.max(a, b)
  const range = entries.value.filter(c => inside(c.i, first.i, last.i) && inside(c.j, first.j, last.j)
    && (first.j !== last.j || inside(c.part, first.part, last.part)))
  selection.value = [first.id, ...range.filter(c => c !== first).map(c => c.id)]
}
let dragging = false
function startSelection(event: MouseEvent, id: string) {
  if (!id || !props.draft || (event.target as HTMLElement).closest('button')) return
  // A right click inside a range must not focus just one input before the menu opens.
  if (event.button !== 0) {
    if (event.button === 2 && selected.value.has(id)) event.preventDefault()
    return
  }
  if (event.shiftKey) event.preventDefault()
  dragging = true
  selectCell(id, event.shiftKey)
}
function showMenu(event: Event, id: string, row: number, col: number, part: number) {
  if (!selected.value.has(id)) selectCell(id)
  cellMenu.value?.show(event, row, col, part)
}
function clearSelection() {
  dragging = false
  if (selection.value.length) selection.value = []
}
watch(() => props.draft, clearSelection)
defineExpose({ fontTarget, applyFont, selectColumn, clearSelection })

type Line = typeof props.layout.tests[number]
const typing = ref<{ key: string; index: number; text: string }>()
watch(() => props.draft, () => { typing.value = undefined })

function valueFor(row: Line, index: number, text: string) {
  const edit = typing.value
  return edit?.key === row.key && edit.index === index ? edit.text : text
}

function change(line: Line, index: number, text: string, part: number) {
  const draft = props.draft
  if (!draft) return
  const column = grid.columns[index] as TransportColumn
  if (part) {
    const values = draft.transport?.[line.key]?.splits?.[column]
    if (values && part <= values.length) values[part - 1] = text
    return
  }
  if (column === 'N' && line.sampleKey) {
    typing.value = { key: line.key, index, text }
    draft.samples[line.sampleKey] = sampleQuantity(text)
    return
  }
  if (column === 'S' && line.resultKey) {
    draft.results[line.resultKey] = text
    return
  }
  // Keep the field empty while retyping a label. Clearing it restores the standard name.
  if (column === 'M') typing.value = { key: line.key, index, text }
  if (text.trim() && !(column === 'M' && text === line.name)) {
    draft.transport ??= {}
    draft.transport[line.key] ??= {}
    draft.transport[line.key]![column] = text
  } else if (draft.transport?.[line.key]) {
    const row = draft.transport[line.key]!
    delete row[column]
    if (!Object.keys(row).length) delete draft.transport[line.key]
    if (!Object.keys(draft.transport).length) delete draft.transport
  }
}

</script>

<template>
  <section ref="appendix" class="appendix" aria-label="运输报告附页" @mouseup="dragging = false" @mouseleave="dragging = false"
    @pointerdown="!($event.target as Element).closest('.entry') && clearSelection()"
    :class="{ editing: draft }"
    :style="{ '--action-width': layout.editor.actionWidth + 'px',
      gridTemplateColumns: draft ? layout.editor.columns : columns, gridTemplateRows: heights.map(h => h + 'px').join(' ') }">
    <div data-cell="M1" class="wide company">{{ heading }}</div>
    <div data-cell="M3" class="wide english">{{ grid.title }}</div>
    <div data-cell="M4" class="wide subtitle">{{ grid.subtitle }}</div>
    <template v-for="(label, index) in grid.headings" :key="index">
      <div v-if="label" :data-cell="grid.columns[index] + '5'" :style="{ gridColumn: index === 2 ? 'span 3' : undefined }">
        {{ label }}
      </div>
    </template>
    <div v-for="(label, index) in grid.titles" :key="label" :data-cell="grid.columns[index] + '6'">{{ label }}</div>
    <template v-for="{ row, cells, number, i, actions, note } in body" :key="row?.key ?? number">
      <div v-if="number === layout.captionRow + 1"
        :data-cell="'M' + (number - 1)" class="wide photo-caption add-cell">
        <span>{{ grid.caption }}</span>
        <button v-if="draft?.transportOmitted?.includes('check')" type="button" class="restore-check"
          title="重新添加空白测试前检查行" @click="restoreCheck">
          <Plus :size="16" aria-hidden="true" />恢复测试前检查
        </button>
      </div>
      <template v-if="note && number === note.row">
        <div v-if="'captions' in note" class="wide photo-captions" :data-cell="'M' + number" :style="{ gridRow: 'span ' + note.span }">
          <span v-for="(text, index) in note.captions" :key="index" :title="text">{{ text }}</span>
        </div>
        <div v-else class="wide photo-note" :data-cell="'M' + number" :data-note-group="note.group"
          :style="{ gridRow: 'span ' + note.span }" :title="note.text">{{ note.text }}</div>
      </template>
      <div v-for="{ owner, text, j, part, address, style, label, inputLabel, field, id, color } in cells" :key="j + '-' + part" :data-cell="address"
        :style="[style, { color }]" :title="text"
        :class="{ item: j === 0, description: j === 5, entry: draft && row, picker: field && scope, selected: selected.has(id) }"
        @focusin="($event.target as HTMLElement).tagName === 'INPUT' && selectCell(id)"
        @mousedown.capture="startSelection($event, id)" @click.shift.capture.stop.prevent
        @mouseenter="dragging && $event.buttons === 1 && selectCell(id, true)"
        @contextmenu="showMenu($event, id, i, j, part)" @keydown.shift.f10="showMenu($event, id, i, j, part)"
        @blur.capture="typing = undefined">
        <template v-if="draft && owner">
          <ApplicationOptionField v-if="field && scope" :field="field" :label="j === 6 ? '测试结果' : label"
            :scope="scope" :model-value="part ? text : valueFor(owner, j, text)" :input-label="inputLabel" :placeholder="j === 5 ? '' : '填写' + label"
            :color="color ?? (j === 6 ? applicationCellColor(owner.resultKey ?? 'S', text) : undefined)"
            :require-input="field !== 'transportItem'" :append-description="field === 'description'"
            :editable-item="field === 'transportItem' && owner.key !== 'check'"
            @pick-description="fillChoice('R', owner.key, part, $event)"
            @pick-item="fillChoice('M', owner.key, part, $event)"
            @update:model-value="change(owner, j, $event, part)" />
          <input v-else type="text" maxlength="32767" autocomplete="off" :style="{ color }"
            :aria-label="inputLabel"
            :placeholder="j === 5 ? '' : undefined"
            :inputmode="j >= 2 && j <= 4 ? 'numeric' : 'text'"
            :aria-invalid="j >= 2 && j <= 4 && !validTransportCount(text)"
            :value="part ? text : valueFor(owner, j, text)"
            @input="change(owner, j, ($event.target as HTMLInputElement).value, part)"
            @keydown.enter="!$event.isComposing && $event.preventDefault()">
          <button type="button" class="cell-actions" tabindex="-1" aria-haspopup="menu"
            :aria-label="address + ' 单元格操作'" title="单元格操作（右键或 Shift+F10）"
            @click="showMenu($event, id, i, j, part)"><Ellipsis :size="16" aria-hidden="true" /></button>
        </template>
        <template v-else>{{ text }}</template>
      </div>
      <span v-if="draft && actions.length" class="add-cell row-add" :class="{ shared: row }"
        :style="{ gridRow: number + ' / span 1' }">
        <button v-for="shortcut in actions" :key="shortcut.area" type="button" :data-add-area="shortcut.area"
          :aria-label="shortcut.label" :title="shortcut.label" @click="addCells(shortcut.area)">
          <component :is="shortcut.above ? ArrowUp : ArrowDown" :size="16" aria-hidden="true" />
          <span v-if="actions.length === 1">添加</span>
        </button>
      </span>
      <button v-if="draft && row && canDeleteTransportRow(row.key)" type="button" class="delete-row"
        :style="{ gridRow: number + ' / span 1' }"
        :aria-label="'删除单元格 第' + number + '行'" title="删除单元格（整行）"
        @click="cellMenu?.deleteRow($event, i, row.key)">
        <Trash2 :size="14" aria-hidden="true" /><span v-if="!actions.length">删除</span>
      </button>
    </template>
    <TransportPhotos :draft="draft" :layout="layout" :heights="heights" />
    <TransportCellMenu v-if="draft" ref="cellMenu" :draft="draft" :layout="layout" @font-menu="emit('fontMenu', $event)" />
  </section>
</template>

<style scoped>
.appendix {
  position: absolute; top: 0; display: grid; transform-origin: top left; background: white;
  color: black; font: 14px/1.15 SimSun, '宋体', serif; text-align: center;
}
.appendix.editing {
  box-sizing: border-box; padding-right: var(--action-width); font: var(--sheet-font);
}
.editing .company { color: var(--sheet-blue); }
.editing :is([data-cell="N5"], [data-cell="O6"], [data-cell="P6"], [data-cell="Q6"]) { font-size: 16px; }
.appendix::after { content: ''; position: absolute; inset: 0; border: 2px solid black; pointer-events: none; }
/* Anchor row actions to the grid lines even when the result cells are merged. */
.editing::after { right: var(--action-width); }
.row-add, .delete-row {
  position: absolute; grid-column: 1 / -1; left: calc(100% + 4px); top: 50%; transform: translateY(-50%);
  display: inline-flex; align-items: center; justify-content: center; gap: 4px;
  width: 52px; height: min(24px, 100%); padding: 0;
}
.row-add.shared + .delete-row { left: calc(100% + 60px); width: 24px; }
.delete-row {
  border: 1px solid #f4bdc6; border-radius: 5px; background: #fff5f6; color: #ab213d;
  font: 600 13px/1.2 Arial, "Microsoft YaHei", sans-serif; white-space: nowrap; cursor: pointer;
}
.delete-row:is(:hover, :focus-visible) { background: #ffe7eb; color: #981b36; }
.delete-row:focus-visible { outline: 2px solid currentColor; outline-offset: -2px; }
.appendix > div {
  box-sizing: border-box; min-width: 0;
  align-content: center; padding-inline: 3px; white-space: pre; overflow: hidden;
  text-overflow: ellipsis; border-right: 1px solid black; border-bottom: 1px solid black;
}
.wide { grid-column: 1 / -1; }
.appendix > :is(.photo-note, .photo-captions) { font-weight: 600; }
.appendix > .photo-note {
  white-space: pre-wrap; overflow-wrap: anywhere; text-align: left; overflow: auto;
  padding-inline: 6px;
}
.appendix > .photo-captions { display: flex; padding: 0; }
.photo-captions span {
  flex: 1; min-width: 0; align-content: center; padding-inline: 6px; overflow: auto;
  white-space: pre-wrap; overflow-wrap: anywhere;
}
.photo-captions span + span { border-left: 1px solid black; }
.photo-caption { position: relative; }
.restore-check { position: absolute; top: 50%; left: 5px; transform: translateY(-50%); }
.add-cell button {
  display: inline-flex; align-items: center; justify-content: center; gap: 4px;
  height: min(24px, 100%); padding-inline: 12px; border: 1px solid #8ecdc1;
  border-radius: 5px; background: #e4f7f1; color: #00594d;
  font: 600 14px/1.2 Arial, "Microsoft YaHei", sans-serif; cursor: pointer; vertical-align: middle;
}
.row-add button { flex: 1; min-width: 0; padding: 0; gap: 2px; font-size: 13px; white-space: nowrap; }
.add-cell button:hover { background: #c5efe3; }
.add-cell button:focus-visible { outline: 2px solid #007568; outline-offset: -2px; }
.company { grid-row: 1 / 3; font-size: 21px; font-weight: bold; color: #1704d4; }
.english { font-size: 21px; }
.subtitle { font-size: 18px; }
.item, .description { text-align: left; }
.appendix > .entry { position: relative; padding: 0; background: #f6f9ff; min-width: 0; }
.appendix > .entry.selected { background: #e0f5ef; box-shadow: inset 0 0 0 2px #007568; }
.cell-actions {
  position: absolute; right: 2px; top: 50%; transform: translateY(-50%);
  display: grid; place-items: center; width: 21px; height: min(22px, 100%);
  border-radius: 4px; background: #def2ef; color: #005b51; cursor: pointer;
  opacity: 0; pointer-events: none;
}
.entry.picker { container-type: inline-size; }
.picker .cell-actions { right: 21px; width: 19px; }
.entry.picker:is(:hover, :focus-within) :deep(input) { padding-right: 43px; }
.picker.description .cell-actions { right: 26px; width: 19px; }
.entry.picker.description:is(:hover, :focus-within) :deep(input) { padding-right: 48px; }
.entry:not(.picker):is(:hover, :focus-within) input { padding-right: 26px; }
.entry:is(:hover, :focus-within) .cell-actions { opacity: 1; pointer-events: auto; }
.entry .cell-actions:hover { background: #007568; color: white; }
.entry :deep(.result) { height: 100%; }
.entry.description :deep(.qae-field), .entry.description :deep(.qae-field > div) { height: 100%; }
.entry.description :deep(.qae-field > label) { display: none; }
.entry.description :deep(.qae-field input) { min-height: 0; padding-right: 22px; font: inherit; border-radius: 0; }
.entry.description :deep(.qae-field button) { width: 21px; }
@container (width < 138px) {
  .picker .cell-actions { right: 19px; width: 17px; }
  .entry.picker:is(:hover, :focus-within) :deep(input) { padding-right: 38px; }
  .picker.description .cell-actions { right: 20px; }
  .entry.description :deep(.qae-field button) { width: 17px; }
  .entry.description :deep(.qae-field input) { font-size: clamp(12px, 20cqi - 9px, 1em); }
  .entry.picker.description:is(:hover, :focus-within) :deep(input) { padding-right: 39px; }
}
@container (width < 90px) {
  .entry.picker:is(:hover, :focus-within) :deep(input[role="combobox"]) { font-size: clamp(12px, (100cqi - 42px) / 3, 1em); }
}
.entry :deep(input) {
  display: block; width: 100%; height: 100%; min-width: 0; min-height: 0;
  border: 0; border-radius: 0; padding: 1px 4px; color: var(--sheet-blue); text-align: inherit;
  font: inherit; background: transparent; scroll-margin-block: 115px 48px;
}
.entry :deep(input[role="combobox"]) { padding-right: 16px; }
.entry.item :deep(input) { color: black; }
.entry :deep(input:focus) { outline: 2px solid #007568; outline-offset: -2px; background: white; }
.entry :deep(input[aria-invalid="true"]) { color: #a61919; background: #fff1f1; box-shadow: inset 0 0 0 2px #c52222; }
</style>
