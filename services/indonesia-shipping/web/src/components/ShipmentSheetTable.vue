<script setup lang="ts">
import { ClipboardX, CornerDownLeft, GripVertical, Redo2, Undo2 } from '@lucide/vue'
import { fillToEnd } from '../features/shipments/fillHandle'
import { shipmentSheetFields } from '../utils/shipmentSheet'
import { useShipmentGrid } from '../features/shipments/grid'
import type { ShipmentContext } from '../features/shipments/types'
import ShipmentGridCell from './ShipmentGridCell.vue'
import IndoButton from './ui/IndoButton.vue'
const p = defineProps<{ workspace: ShipmentContext; full?: boolean }>()
const g = useShipmentGrid(p),
  { root, rail, viewport, header, viewportWidth, columns, visible, rows, tableHeight, totalWidth,
    height, editing, selectWidth, label, frozenRows, pinSelection } = g
function select(key: number, on: boolean) {
  p.workspace.setCartonSelection(
    on
      ? [...new Set([...p.workspace.cartonSelection, key])]
      : p.workspace.cartonSelection.filter((x) => x !== key),
  )
}
function drag(e: DragEvent, row: number, field: string) {
  if (!e.dataTransfer) return
  e.dataTransfer.effectAllowed = 'copy'
  e.dataTransfer.setData('application/x-shipment-fill', JSON.stringify({ row, field }))
}
</script>
<template>
  <section
    :ref="(el) => (root = el as HTMLElement)"
    tabindex="0"
    class="shipment-sheet"
    aria-label="走货明细电子表"
    v-on="g.bindings"
    @pointerup.capture="g.context.finishSelection"
    @focus.self="!g.context.anchor && rows.length && g.context.focus({ row: 0, col: 0 }, false)"
  >
    <header class="sheet-tools">
      <strong>明细电子表</strong>
      <output aria-live="polite">{{ label }}</output>
      <select aria-label="冻结范围" name="shipment-freeze" class="sheet-freeze" @change="g.freeze">
        <option disabled value="" selected>冻结范围</option>
        <option value="both" :disabled="!g.context.anchor">冻结选中格上方行和左侧列</option>
        <option value="rows" :disabled="!g.context.anchor">冻结选中格上方行</option>
        <option value="columns" :disabled="!g.context.anchor">冻结选中格左侧列</option>
        <option value="clear">取消冻结</option>
        <option value="default">恢复默认冻结</option>
      </select>
      <template v-if="!workspace.readOnly">
        <IndoButton
          size="xs"
          variant="outline"
          :disabled="g.context.undoDisabled"
          aria-keyshortcuts="Control+Z Meta+Z"
          @click="g.context.onUndo"
        >
          <Undo2 :size="13" />
          撤销
        </IndoButton>
        <IndoButton
          size="xs"
          variant="outline"
          :disabled="g.context.redoDisabled"
          aria-keyshortcuts="Control+Shift+Z Meta+Shift+Z Control+Y Meta+Y"
          @click="g.context.onRedo"
        >
          <Redo2 :size="13" />
          重做
        </IndoButton>
        <IndoButton size="xs" variant="ghost" :disabled="!g.context.anchor" @click="g.context.fillDown">
          <CornerDownLeft :size="13" />
          向下填充选区
        </IndoButton>
        <IndoButton size="xs" variant="ghost" :disabled="!g.context.anchor" @click="g.context.clearSelection">
          <ClipboardX :size="13" />
          清空选区
        </IndoButton>
      </template>
    </header>
    <div
      :ref="(el) => (rail = el as HTMLElement)"
      class="shipment-sheet-top-scroll"
      :style="{ width: viewportWidth ? viewportWidth + 'px' : '100%' }"
      tabindex="0"
      role="region"
      aria-label="横向滚动走货明细"
      @keydown="$event.key !== 'Escape' && $event.stopPropagation()"
      @scroll="g.syncRail"
    >
      <div :style="{ width: totalWidth + 'px', height: '1px' }"></div>
    </div>
    <div
      :ref="(el) => (viewport = el as HTMLElement)"
      role="grid"
      class="shipment-viewport"
      :class="{ 'pin-selection': pinSelection }"
      :aria-readonly="workspace.readOnly"
      :aria-rowcount="rows.length + 1"
      :aria-colcount="columns.length + Number(!!selectWidth)"
      :style="{ maxHeight: height + 'px' }"
    >
      <div :ref="(el) => (header = el as HTMLElement)" class="sheet-head" role="row" :style="{ width: totalWidth + 'px' }">
        <div v-if="selectWidth" role="columnheader" class="sheet-select" :style="{ width: selectWidth + 'px' }">
          <input
            name="shipment-select-all"
            aria-label="选择全部明细"
            type="checkbox"
            :checked="!!rows.length && workspace.cartonSelection.length === rows.length"
            :indeterminate="workspace.cartonSelection.length > 0 && workspace.cartonSelection.length < rows.length"
            @change="
              workspace.setCartonSelection(
                ($event.target as HTMLInputElement).checked ? rows.map((r) => r._rowKey!) : [],
              )
            "
          />
        </div>
        <div v-for="(col, i) in columns" :key="i" role="columnheader" :style="g.style(i)">
          {{ col.title }}
          <span
            v-if="col.resizable !== false"
            class="sheet-resize"
            role="separator"
            :aria-label="'调整第 ' + (i + 1) + ' 列宽'"
            @pointerdown="g.resizeColumn(i, $event)"
          >
            <GripVertical :size="11" />
          </span>
        </div>
      </div>
      <div
        v-if="rows.length"
        class="sheet-canvas"
        :style="{ width: totalWidth + 'px', height: tableHeight + 'px' }"
      >
        <div
          v-for="v in visible"
          :key="String(v.key)"
          class="sheet-row"
          role="row"
          :aria-rowindex="v.index + 2"
          :class="{ 'frozen-row': v.index < frozenRows }"
          :style="g.rowStyle(v)"
        >
          <div v-if="selectWidth" class="sheet-select" role="gridcell" :style="{ width: selectWidth + 'px' }">
            <input
              name="shipment-selected-line"
              type="checkbox"
              :aria-label="'选择第 ' + (v.index + 1) + ' 行'"
              :checked="workspace.cartonSelection.includes(rows[v.index]._rowKey!)"
              @change="select(rows[v.index]._rowKey!, ($event.target as HTMLInputElement).checked)"
            />
          </div>
          <div
            v-for="(col, i) in columns"
            :key="i"
            role="gridcell"
            tabindex="-1"
            :aria-readonly="!g.context.canEdit({ row: v.index, col: i })"
            :aria-selected="!!g.selected(v.index, i)"
            :aria-label="col.title"
            :data-sheet-row="v.index"
            :data-sheet-col="i"
            :data-sheet-mode="editing?.row === v.index && editing.col === i ? 'edit' : 'navigate'"
            :class="{
              'sheet-active': g.active(v.index, i),
              'sheet-selected': g.selected(v.index, i),
              'sheet-protected': !g.context.canEdit({ row: v.index, col: i }),
              'ship-numeric': [
                0, 3, 13, 14, 16, 17, 18, 19, 25, 26, 30, 32, 35, 39, 40, 41, 43, 44, 45, 46,
              ].includes(i),
            }"
            :style="g.style(i)"
            @dragover="
              $event.dataTransfer?.types.includes('application/x-shipment-fill') && $event.preventDefault()
            "
            @drop.prevent="g.drop($event, v.index, shipmentSheetFields[i])"
          >
            <ShipmentGridCell
              v-if="g.context.hasCell({ row: v.index, col: i })"
              :vm="workspace"
              :row="v.index"
              :col="i"
              :active="g.active(v.index, i)"
              :editable="g.context.canEdit({ row: v.index, col: i })"
            />
            <small v-else>同箱</small>
            <button
              v-if="shipmentSheetFields[i] && g.context.canEdit({ row: v.index, col: i })"
              type="button"
              tabindex="-1"
              draggable="true"
              class="shipment-fill-handle"
              :aria-label="'向下填充' + col.title"
              @dragstart="drag($event, v.index, shipmentSheetFields[i])"
              @click.stop="fillToEnd(g.fill, v.index, rows.length, shipmentSheetFields[i])"
            ></button>
          </div>
        </div>
      </div>
      <p v-else class="sheet-empty">
        暂无走货明细
        <span v-if="!workspace.readOnly">，可从出库分配、导入或加一行。</span>
      </p>
    </div>
  </section>
</template>
