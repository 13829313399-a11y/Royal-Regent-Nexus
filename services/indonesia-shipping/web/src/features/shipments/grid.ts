import { dropFill } from './fillHandle'
import { computed, ref, shallowRef, watch, nextTick, onMounted, onScopeDispose, provide } from 'vue'
import { defaultRangeExtractor, useVirtualizer, type Range } from '@tanstack/vue-virtual'
import { shipmentFrozenColumns, shipmentFrozenRowSpan } from '../../utils/shipmentSheetFreeze'
import { createShipmentHorizontalScroll } from '../../utils/shipmentHorizontalScroll'
import { shipmentSheetFields, type SheetPoint } from '../../utils/shipmentSheet'
import { sheetColumns, sheetPermissions } from './columns'
import {
  sheetFocusOffset,
  sheetColumnWidth,
  sheetViewportHeight,
  sheetHasCell,
} from '../../components/shipmentSheetGeometry'
import { toast } from '../../components/ui/toast'
import { draftRegistry } from './drafts'
import type { ShipmentContext } from './types'
import * as ev from './gridEvents'
const ROW_HEIGHT = 44
const cursor = <T>(current: T) => ({ current })
export function useShipmentGrid(p: { workspace: ShipmentContext; full?: boolean }) {
  const vm = p.workspace
  // 只读视图仅省掉末尾的删除操作，所有业务字段继续使用原索引。
  const fields = computed(() => (vm.readOnly ? shipmentSheetFields.slice(0, -1) : shipmentSheetFields))
  const root = ref<HTMLElement>(),
    viewport = ref<HTMLElement>(),
    rail = ref<HTMLElement>(),
    header = ref<HTMLElement>(),
    headerHeight = ref(34),
    viewportWidth = ref(0),
    winWidth = ref(window.innerWidth),
    winHeight = ref(window.innerHeight)
  const anchor = ref<SheetPoint | null>(null),
    end = ref<SheetPoint | null>(null),
    editing = ref<SheetPoint | null>(null),
    widths = shallowRef<Record<number, number>>({})
  const frozen = shallowRef<{ rows: number; col: number | null }>({ rows: 0, col: null })
  const selectWidth = computed(() => (vm.readOnly ? 0 : 36))
  const height = computed(() => sheetViewportHeight(winHeight.value, p.full ? 350 : 400)),
    rows = computed(() => vm.consolidatedItems),
    permissions = computed(() => sheetPermissions(vm))
  const baseColumns = computed(() =>
    sheetColumns.slice(0, fields.value.length).map((c, i) => ({
      ...c,
      width: sheetColumnWidth(c, widths.value[i]),
      fixed: winWidth.value < 1024 ? undefined : c.fixed,
    })),
  )
  const totalWidth = computed(() => baseColumns.value.reduce((a, c) => a + c.width, selectWidth.value))
  // Keep room for an unfrozen row and column, including after a window resize.
  const rowLimit = computed(() => Math.max(0, Math.floor((height.value - headerHeight.value - 16) / ROW_HEIGHT) - 1))
  const columnLimit = computed(() => {
    let available = (viewportWidth.value || winWidth.value) - selectWidth.value - 120
    for (const c of baseColumns.value) if (c.fixed === 'right') available -= c.width
    let end = -1
    for (const c of baseColumns.value) {
      if (c.fixed === 'right' || c.width > available) break
      available -= c.width
      end++
    }
    return end
  })
  const frozenRows = computed(() =>
    Math.min(frozen.value.rows, Math.max(0, rows.value.length - 1), rowLimit.value),
  )
  const frozenColumn = computed(() =>
    frozen.value.col === null ? null : Math.min(frozen.value.col, columnLimit.value),
  )
  const pinSelection = computed(() =>
    frozenColumn.value === null ? winWidth.value >= 1024 : frozenColumn.value >= 0,
  )
  const columns = computed(() => shipmentFrozenColumns(baseColumns.value, frozenColumn.value))
  const horizontal = createShipmentHorizontalScroll({
    elements: () => ({ header: viewport.value || null, rail: rail.value || null }),
    requestFrame: callback => requestAnimationFrame(callback),
    cancelFrame: frame => cancelAnimationFrame(frame),
  })
  function freeze(event: Event) {
    const menu = event.target as HTMLSelectElement
    const mode = menu.value
    menu.value = ''
    if (mode === 'default' || mode === 'clear') {
      frozen.value = { rows: 0, col: mode === 'default' ? null : -1 }
    } else {
      const selected = anchor.value
      if (!selected) return
      const rows = mode === 'columns' ? frozen.value.rows : selected.row
      const col = mode === 'rows' ? frozen.value.col : selected.col - 1
      if ((mode !== 'columns' && rows > rowLimit.value) ||
        (mode !== 'rows' && col != null && col > columnLimit.value)) {
        toast.warning('冻结范围会挡住可滚动的明细，请选择更靠左或更靠上的单元格')
        return
      }
      frozen.value = { rows, col }
    }
    if (viewport.value) viewport.value.scrollTop = 0
    horizontal.scrollTo(0)
  }
  const rowOrder = computed(() => rows.value.map((r) => r.sources.map((x) => x._rowKey).join('-')).join(','))
  function rangeForGrid(pinned: number) {
    if (!pinned) return defaultRangeExtractor
    const fixed = Array.from({ length: pinned }, (_, i) => i)
    return (range: Range) => [
      ...fixed,
      ...defaultRangeExtractor(range).filter(index => index >= pinned),
    ]
  }
  const virtual = useVirtualizer<HTMLElement, Element>(
    computed(() => ({
      count: rows.value.length,
      getScrollElement: () => viewport.value ?? null,
      estimateSize: () => ROW_HEIGHT,
      scrollMargin: headerHeight.value,
      rangeExtractor: rangeForGrid(frozenRows.value),
      overscan: 5,
      getItemKey: (i: number) => rows.value[i]?._rowKey ?? i,
      initialRect: { width: winWidth.value, height: height.value },
      scrollPaddingStart: headerHeight.value + frozenRows.value * ROW_HEIGHT,
      observeElementRect(
        instance: import('@tanstack/vue-virtual').Virtualizer<HTMLElement, Element>,
        cb: (r: { width: number; height: number }) => void,
      ) {
        const el = instance.scrollElement
        if (!el) return
        const measure = () =>
          cb({ width: el.clientWidth || winWidth.value, height: el.clientHeight || height.value })
        measure()
        const ro = new ResizeObserver(measure)
        ro.observe(el)
        return () => ro.disconnect()
      },
    })),
  )
  const visible = computed(() => virtual.value.getVirtualItems()),
    tableHeight = computed(() => virtual.value.getTotalSize()),
    isPinned = (i: number) => columns.value[i]?.fixed
  function rowStyle(row: { index: number; start: number; size: number }) {
    const pinned = row.index < frozenRows.value
    const top = pinned ? headerHeight.value + row.index * ROW_HEIGHT : row.start - headerHeight.value
    return { top: top + 'px', height: row.size + 'px' }
  }
  const pinnedLeft = computed(() => {
    let left = selectWidth.value
    return columns.value.map((c) => {
      const at = left
      if (c.fixed === 'left') left += c.width
      return at
    })
  })
  function style(i: number) {
    const pin = isPinned(i)
    return {
      width: columns.value[i].width + 'px',
      ...(pin
        ? { position: 'sticky' as const, zIndex: 2, [pin]: pin === 'right' ? '0px' : pinnedLeft.value[i] + 'px' }
        : {}),
    }
  }
  const cellAt = (p: SheetPoint) =>
    root.value?.querySelector<HTMLElement>('[data-sheet-row="' + p.row + '"][data-sheet-col="' + p.col + '"]') ??
    null
  const hasCell = (p: SheetPoint) =>
    sheetHasCell(
      p,
      rows.value.length,
      fields.value.length,
      fields.value[p.col] === 'cartons'
        ? { rowSpan: shipmentFrozenRowSpan(p.row, frozenRows.value, row => vm.consolidatedCartons[row]?.span) }
        : undefined,
    )
  const canEdit = (p: SheetPoint) =>
    !vm.readOnly &&
    hasCell(p) &&
    (permissions.value.extraEditorAt(p.row, p.col) ||
      (!!fields.value[p.col] && permissions.value.editableAt(p.row, fields.value[p.col])))
  const point = (target: EventTarget | null) => {
    const cell = (target as HTMLElement)?.closest?.<HTMLElement>('[data-sheet-row][data-sheet-col]')
    return cell ? { row: Number(cell.dataset.sheetRow), col: Number(cell.dataset.sheetCol) } : null
  }
  let frame = 0
  const pendingFocus = cursor<{ point: SheetPoint; edit: boolean } | null>(null)
  function focus(p: SheetPoint, edit = true) {
    if (!hasCell(p)) return
    const active = document.activeElement as HTMLElement | null,
      was = point(active)
    if (was && (was.row !== p.row || was.col !== p.col || !edit)) active?.blur()
    anchor.value = end.value = p
    editing.value = edit && canEdit(p) ? p : null
    const pending = { point: p, edit }
    pendingFocus.current = pending
    const view = viewport.value
    if (view) {
      const offset = p.row * ROW_HEIGHT + headerHeight.value
      const covered = headerHeight.value + frozenRows.value * ROW_HEIGHT
      if (p.row >= frozenRows.value &&
          (!cellAt(p) || offset < view.scrollTop + covered || offset + ROW_HEIGHT > view.scrollTop + view.clientHeight))
        virtual.value.scrollToIndex(p.row, { align: 'auto' })
      horizontal.scrollTo(sheetFocusOffset(
        columns.value,
        p.col,
        view.scrollLeft,
        view.clientWidth || winWidth.value,
        selectWidth.value,
        {},
        pinSelection.value,
      ))
    }
    let attempts = 0
    void nextTick(function apply() {
      if (pendingFocus.current !== pending) return
      const cell = cellAt(p)
      if (!cell && attempts++ < 30) {
        frame = requestAnimationFrame(apply)
        return
      }
      const input = cell?.querySelector<HTMLElement>(
        'input:not([disabled]):not([readonly]),textarea:not([disabled]):not([readonly]),select:not([disabled])',
      )
      ;(input || cell)?.focus({ preventScroll: true })
      pendingFocus.current = null
    })
  }
  const context: ev.GridContext = {
    get root() {
      return { current: root.value ?? null }
    },
    get topScroll() {
      return { current: rail.value ?? null }
    },
    syncHorizontal: horizontal.headerScroll,
    drafts: cursor(new Set()),
    get latest() {
      return { current: context }
    },
    batchPending: cursor(false),
    pendingFocus,
    selectionGesture: cursor(null),
    suppressClick: cursor(false),
    get readOnly() {
      return vm.readOnly
    },
    get anchor() {
      return anchor.value
    },
    get end() {
      return end.value
    },
    get editingCell() {
      return editing.value
    },
    setAnchor: (p) => (anchor.value = p),
    setEnd: (p) => (end.value = p),
    setEditingCell: (p) => (editing.value = p),
    point,
    hasCell,
    canEdit,
    cellAt,
    focus,
    get count() {
      return rows.value.length
    },
    get fields() {
      return fields.value
    },
    get rowOrder() {
      return rowOrder.value
    },
    valueAt: vm.mergedCellValue,
    editableAt: (i, k) => permissions.value.editableAt(i, k),
    onEdits: vm.editSheetCells,
    displayAt: vm.sheetDisplayValue,
    message: toast,
    runBatch: (builder) => ev.runBatch(context, builder),
    clearSelection: () => ev.clearSelection(context),
    fillDown: () => ev.fillDown(context),
    onUndo: vm.undoSheetEdit,
    onRedo: vm.redoSheetEdit,
    get redoDisabled() {
      return vm.readOnly || !vm.redoCount || vm.saving || vm.sheetEditing
    },
    get undoDisabled() {
      return vm.readOnly || !vm.undoCount || vm.saving || vm.sheetEditing
    },
    finishSelection: () => ev.finishSelection(context),
  }
  provide(draftRegistry, (commit, pending) => ev.registerDraft(context, commit, pending))
  const clearGesture = () => {
    context.selectionGesture.current = null
    context.suppressClick.current = false
  }
  watch(
    [rowOrder, fields],
    () => {
      anchor.value = end.value = editing.value = null
      pendingFocus.current = null
      clearGesture()
    },
    { flush: 'sync' },
  )
  const resize = () => {
    winWidth.value = window.innerWidth
    winHeight.value = window.innerHeight
  }
  function measureGrid() {
    if (!viewport.value) return
    viewportWidth.value = viewport.value.clientWidth
    headerHeight.value = header.value?.offsetHeight || 34
    horizontal.resize()
  }
  let observer: ResizeObserver | undefined
  watch([totalWidth, winWidth, winHeight], measureGrid, { flush: 'post' })
  let endResize = () => {}
  onMounted(() => {
    observer = new ResizeObserver(measureGrid)
    if (viewport.value) observer.observe(viewport.value)
    if (header.value) observer.observe(header.value)
    measureGrid()
    window.addEventListener('resize', resize)
    window.addEventListener('pointerup', context.finishSelection)
    window.addEventListener('pointercancel', clearGesture)
    window.addEventListener('blur', clearGesture)
  })
  onScopeDispose(() => {
    window.removeEventListener('resize', resize)
    window.removeEventListener('pointerup', context.finishSelection)
    window.removeEventListener('pointercancel', clearGesture)
    window.removeEventListener('blur', clearGesture)
    observer?.disconnect()
    horizontal.dispose()
    cancelAnimationFrame(frame)
    pendingFocus.current = null
    endResize()
  })
  function resizeColumn(i: number, e: PointerEvent) {
    if (columns.value[i]?.resizable === false) return
    e.preventDefault()
    e.stopPropagation()
    endResize()
    const initial = columns.value[i].width,
      x = e.clientX,
      others = columns.value.reduce(
        (n, c, j) => n + (j !== i && c.fixed === 'left' ? c.width : 0),
        selectWidth.value,
      )
    const max =
      columns.value[i].fixed === 'left'
        ? Math.max(60, Math.min(600, (viewport.value?.clientWidth || winWidth.value) - others - 300))
        : 600
    const move = (v: PointerEvent) => {
      widths.value = { ...widths.value, [i]: Math.max(60, Math.min(max, initial + v.clientX - x)) }
    }
    endResize = () => {
      window.removeEventListener('pointermove', move)
      window.removeEventListener('pointerup', endResize)
      window.removeEventListener('pointercancel', endResize)
    }
    window.addEventListener('pointermove', move)
    window.addEventListener('pointerup', endResize)
    window.addEventListener('pointercancel', endResize)
  }
  const selected = (r: number, c: number) =>
    anchor.value &&
    end.value &&
    r >= Math.min(anchor.value.row, end.value.row) &&
    r <= Math.max(anchor.value.row, end.value.row) &&
    c >= Math.min(anchor.value.col, end.value.col) &&
    c <= Math.max(anchor.value.col, end.value.col)
  function fill(source: number, target: number, field: string) {
    if (!vm.readOnly && field) ev.fillFrom(context, source, target, field)
  }
  function drop(e: DragEvent, target: number, field: string) {
    if (!vm.readOnly) dropFill(fill, e, target, field)
  }
  function cancelRailGesture(event: Event) {
    if (!(event.target as HTMLElement).closest('.shipment-sheet-top-scroll')) horizontal.cancelPending()
  }
  const bindings = {
    scrollCapture: ev.onScrollCapture.bind(null, context),
    wheelCapture: (event: WheelEvent) => {
      cancelRailGesture(event)
      ev.onWheelCapture(context)
    },
    pointerdownCapture: (event: PointerEvent) => {
      cancelRailGesture(event)
      ev.onPointerDownCapture(context, event)
    },
    pointermoveCapture: ev.onPointerMoveCapture.bind(null, context),
    dragstartCapture: ev.onDragStartCapture.bind(null, context),
    focusCapture: ev.onFocusCapture.bind(null, context),
    compositionstartCapture: ev.onCompositionStartCapture.bind(null, context),
    clickCapture: ev.onClickCapture.bind(null, context),
    dblclickCapture: ev.onDoubleClickCapture.bind(null, context),
    mousedownCapture: ev.onMouseDownCapture.bind(null, context),
    pasteCapture: ev.onPasteCapture.bind(null, context),
    copyCapture: ev.onCopyCapture.bind(null, context),
    keydownCapture: (event: KeyboardEvent) => {
      if (!(event.target as HTMLElement).closest('.sheet-tools')) ev.onKeyDownCapture(context, event)
    },
  }
  return {
    root,
    viewport,
    viewportWidth,
    header,
    rail,
    freeze,
    frozenRows,
    pinSelection,
    rowStyle,
    anchor,
    end,
    editing,
    columns,
    visible,
    tableHeight,
    height,
    totalWidth,
    style,
    rows,
    context,
    resizeColumn,
    selected,
    bindings,
    fill,
    drop,
    selectWidth,
    active: (r: number, c: number) => anchor.value?.row === r && anchor.value?.col === c,
    syncRail() {
      if (rail.value) horizontal.railScroll(rail.value.scrollLeft)
    },
    label: computed(() =>
      anchor.value && end.value
        ? '已选 ' +
          (Math.abs(anchor.value.row - end.value.row) + 1) +
          ' 行 × ' +
          (Math.abs(anchor.value.col - end.value.col) + 1) +
          ' 列'
        : '尚未选择单元格',
    ),
  }
}
