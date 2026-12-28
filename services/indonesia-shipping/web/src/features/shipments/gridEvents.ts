import {
  parseSheetClipboard,
  sheetPasteSelectionEdits,
  sheetFillDownEdits,
  sheetClearSelectionEdits,
  type SheetPoint,
  type SheetEdit,
} from '../../utils/shipmentSheet'
import { sheetArrowKeys, sheetArrowPoint, sheetArrowUsesEditor } from '../../utils/shipmentSheetNavigation'
import { formatShipmentPallet } from '../../utils/shipmentDisplay'
import type { toast } from '../../components/ui/toast'
export type DraftCommit = () => Promise<boolean> | boolean
type Cursor<T> = { current: T }
export interface GridValues {
  rowOrder: string
  valueAt: (row: number, field: string) => string | number | undefined
  editableAt?: (row: number, field: string) => boolean
  onEdits: (edits: SheetEdit[]) => unknown
}
export interface GridContext extends GridValues {
  readOnly: boolean
  document?: Document
  root: Cursor<HTMLElement | null>
  topScroll: Cursor<HTMLElement | null>
  syncHorizontal?: (left: number) => void
  drafts: Cursor<Set<DraftCommit>>
  latest: Cursor<GridValues>
  batchPending: Cursor<boolean>
  pendingFocus: Cursor<{ point: SheetPoint; edit: boolean } | null>
  selectionGesture: Cursor<{ anchor: SheetPoint; end: SheetPoint; dragged: boolean } | null>
  suppressClick: Cursor<boolean>
  anchor: SheetPoint | null
  end: SheetPoint | null
  editingCell: SheetPoint | null
  setEnd: (p: SheetPoint | null) => void
  setAnchor: (p: SheetPoint | null) => void
  setEditingCell: (p: SheetPoint | null) => void
  point: (target: EventTarget | null) => SheetPoint | null
  hasCell: (p: SheetPoint) => boolean
  canEdit: (p: SheetPoint) => boolean
  cellAt: (p: SheetPoint) => HTMLElement | null
  focus: (p: SheetPoint, edit?: boolean) => void
  count: number
  fields: readonly string[]
  displayAt: (row: number, col: number) => string | number | undefined
  message: typeof toast
  runBatch: (builder: (v: GridValues) => SheetEdit[]) => Promise<void>
  fillDown: () => void
  clearSelection: () => void
  onRedo: () => void
  redoDisabled: boolean
  onUndo: () => void
  undoDisabled: boolean
  finishSelection: () => void
}

const quote = (v: string) => (/[\t\n\r"]/.test(v) ? '"' + v.replaceAll('"', '""') + '"' : v)
function cellText(cell: HTMLElement | null) {
  return cell?.innerText?.trim() || ''
}
export function registerDraft(ctx: GridContext, commit: DraftCommit, pending: () => Promise<boolean> | null) {
  const { drafts } = ctx

  drafts.current.add(commit)
  return () => {
    // Wheel scrolling may unmount a number while its capacity check is in
    // flight. A subsequent batch must still await that existing commit.
    const task = pending()
    const remove = () => {
      drafts.current.delete(commit)
    }
    if (task) void task.then(remove, remove)
    else remove()
  }
}
export function finishSelection(ctx: GridContext) {
  const { root, pendingFocus, selectionGesture, suppressClick, setEnd, setAnchor, setEditingCell } = ctx

  const gesture = selectionGesture.current
  if (!gesture) return
  if (gesture.dragged) {
    // Focus the grid, never an endpoint input: focus must not collapse the
    // range or start editing the last cell when the mouse is released.
    pendingFocus.current = null
    suppressClick.current = true
    root.current?.focus({ preventScroll: true })
    setEditingCell(null)
    setAnchor(gesture.anchor)
    setEnd(gesture.end)
  }
  selectionGesture.current = null
}
export async function runBatch(ctx: GridContext, build: (values: GridValues) => SheetEdit[]) {
  const { drafts, latest, batchPending, message } = ctx
  if (ctx.readOnly) return

  if (batchPending.current) return
  batchPending.current = true
  const originalOrder = latest.current.rowOrder
  try {
    // Finish the source before applying the batch, using its latest committed value.
    for (const commit of [...drafts.current]) if (!(await commit())) return
    if (latest.current.rowOrder !== originalOrder) {
      message.info('明细顺序已变化，当前输入已保留，请重新选择范围后操作')
      return
    }
    await latest.current.onEdits(build(latest.current))
  } catch (error) {
    message.error((error as Error).message)
  } finally {
    batchPending.current = false
  }
}
export function fillDown(ctx: GridContext) {
  const { anchor, end, count, fields, runBatch } = ctx
  void runBatch((values) => sheetFillDownEdits(anchor, end, count, fields, values.valueAt))
}
export function clearSelection(ctx: GridContext) {
  const { anchor, end, hasCell, count, fields, runBatch } = ctx
  void runBatch((values) =>
    sheetClearSelectionEdits(
      anchor,
      end,
      count,
      fields,
      (row, field) => values.editableAt?.(row, field) !== false && hasCell({ row, col: fields.indexOf(field) }),
    ),
  )
}
export function fillFrom(ctx: GridContext, source: number, target: number, field: string) {
  const { count, fields, runBatch } = ctx
  void runBatch((values) => {
    if (target <= source) throw new Error('请把复制点向下拖动到目标行')
    const col = fields.indexOf(field)
    return sheetFillDownEdits({ row: source, col }, { row: target, col }, count, fields, values.valueAt)
  })
}
export function onScrollCapture(ctx: GridContext, event: Event) {
  const { root } = ctx
  const holder = event.target as HTMLElement
  if (!holder.matches('.shipment-viewport')) return
  ctx.syncHorizontal?.(holder.scrollLeft)
  const active = (ctx.document ?? document).activeElement as HTMLElement | null
  if (
    !root.current?.contains(active) ||
    !active?.matches('input,textarea') ||
    active.closest('select,input[type="date"],[data-sheet-picker]')
  )
    return
  const cell = active.closest<HTMLElement>('[data-sheet-col]')
  if (!cell) return
  const box = cell.getBoundingClientRect(),
    viewport = holder.getBoundingClientRect()
  // Scrollbars, touch and programmatic scrolls do not emit wheel. Commit
  // before the virtual list removes the active row, without blurring a
  // newly focused visible editor during keyboard navigation.
  if (box.bottom <= viewport.top || box.top >= viewport.bottom) active.blur()
}
export function onWheelCapture(ctx: GridContext) {
  const { root } = ctx

  // Flush drafts before wheel scrolling can unmount a virtual row.
  const active = (ctx.document ?? document).activeElement as HTMLElement | null
  if (
    root.current?.contains(active) &&
    active?.matches('input,textarea') &&
    !active.closest('select,input[type="date"],[data-sheet-picker]')
  )
    active.blur()
}
export function onPointerDownCapture(ctx: GridContext, event: PointerEvent) {
  const {
    root,
    batchPending,
    pendingFocus,
    selectionGesture,
    suppressClick,
    anchor,
    editingCell,
    setEnd,
    point,
    hasCell,
  } = ctx

  suppressClick.current = false
  if (batchPending.current) {
    event.preventDefault()
    event.stopPropagation()
    return
  }
  const p = point(event.target)
  if (!p) {
    const active = (ctx.document ?? document).activeElement as HTMLElement | null
    if (
      root.current?.contains(active) &&
      active?.matches('input,textarea') &&
      !active.closest('select,input[type="date"],[data-sheet-picker]')
    )
      active.blur()
    return
  }
  if (event.button !== 0 || event.pointerType === 'touch' || !hasCell(p)) return
  const target = event.target as HTMLElement
  if (
    target.closest('button,a,[role="button"],input[type="checkbox"],.shipment-fill-handle,.shipment-sheet-resize')
  )
    return
  if (!event.shiftKey && target.closest('select,input[type="date"],[data-sheet-picker]')) return
  const isEditing = editingCell?.row === p.row && editingCell.col === p.col
  if (
    !event.shiftKey &&
    isEditing &&
    target.closest('input,textarea,select,input[type="date"],[data-sheet-picker],[contenteditable="true"]')
  )
    return
  event.preventDefault()
  pendingFocus.current = null
  const start = event.shiftKey && anchor ? anchor : p
  selectionGesture.current = { anchor: start, end: p, dragged: !!event.shiftKey && !!anchor }
  if (event.shiftKey && anchor) {
    setEnd(p)
    root.current?.focus({ preventScroll: true })
  }
}
export function onPointerMoveCapture(ctx: GridContext, event: PointerEvent) {
  const { root, batchPending, pendingFocus, selectionGesture, setEnd, setAnchor, setEditingCell, point, hasCell } =
    ctx

  const gesture = selectionGesture.current
  if (!gesture || !(event.buttons & 1) || batchPending.current) return
  const p = point(event.target)
  if (!p || !hasCell(p) || (p.row === gesture.end.row && p.col === gesture.end.col)) return
  event.preventDefault()
  gesture.end = p
  gesture.dragged = true
  pendingFocus.current = null
  root.current?.focus({ preventScroll: true })
  setEditingCell(null)
  setAnchor(gesture.anchor)
  setEnd(p)
}
export function onDragStartCapture(ctx: GridContext, event: Event) {
  const { selectionGesture } = ctx
  if (selectionGesture.current) event.preventDefault()
}
export function onFocusCapture(ctx: GridContext, event: Event) {
  const { selectionGesture, suppressClick, setEnd, setAnchor, point } = ctx

  if (selectionGesture.current?.dragged || suppressClick.current) return
  const p = point(event.target)
  if (p) {
    setAnchor(p)
    setEnd(p)
  }
}
export function onCompositionStartCapture(ctx: GridContext, event: Event) {
  const { editingCell, setEditingCell, point, canEdit } = ctx

  const p = point(event.target)
  if (p && canEdit(p) && (editingCell?.row !== p.row || editingCell.col !== p.col)) setEditingCell(p)
}
export function onClickCapture(ctx: GridContext, event: MouseEvent) {
  const { root, batchPending, pendingFocus, suppressClick, anchor, setEnd, setAnchor, point, canEdit, focus } = ctx

  if (suppressClick.current) {
    suppressClick.current = false
    event.preventDefault()
    event.stopPropagation()
    return
  }
  if (batchPending.current) {
    event.preventDefault()
    event.stopPropagation()
    return
  }
  const p = point(event.target)
  if (!p) return
  if (event.shiftKey && anchor) {
    pendingFocus.current = null
    event.preventDefault()
    event.stopPropagation()
    setEnd(p)
    // A virtualized anchor can be offscreen. Keep keyboard events within
    // the grid without focusing another cell and collapsing the range.
    if (!root.current?.contains((ctx.document ?? document).activeElement))
      root.current?.focus({ preventScroll: true })
  } else {
    setAnchor(p)
    setEnd(p)
    if ((event.target as HTMLElement).closest('input,textarea,select,input[type="date"],[data-sheet-picker]')) {
      // Pointer-down selection prevents native focus. Explicitly restore
      // it when a click is intended to edit the already mounted input.
      if (canEdit(p)) focus(p)
      return
    }
    // Plain/read-only cells must receive focus too, not only their inputs.
    if (
      !(event.target as HTMLElement).closest(
        'input,textarea,button,[role="button"],a,select,[contenteditable="true"],select,input[type="date"],[data-sheet-picker]',
      )
    )
      focus(p, false)
  }
}
export function onDoubleClickCapture(ctx: GridContext, event: Event) {
  const { point, canEdit, focus } = ctx

  const p = point(event.target)
  if (p && canEdit(p)) focus(p)
}
export function onMouseDownCapture(ctx: GridContext, event: MouseEvent) {
  const { selectionGesture, anchor, point } = ctx
  if (selectionGesture.current || (event.shiftKey && anchor && point(event.target))) event.preventDefault()
}
export function onPasteCapture(ctx: GridContext, event: ClipboardEvent) {
  const { batchPending, anchor, end, point, count, fields, message, runBatch } = ctx

  if (ctx.readOnly) {
    event.preventDefault()
    return
  }
  if ((event.target as HTMLElement).closest('.shipment-sheet-top-scroll')) return
  if (batchPending.current) {
    event.preventDefault()
    event.stopPropagation()
    return
  }
  const multiple = !!anchor && !!end && (anchor.row !== end.row || anchor.col !== end.col)
  const start = multiple ? anchor : point(event.target) || anchor
  if (!start) return
  const text = event.clipboardData!.getData('text/plain')
  // Quoted Excel multiline cells are parsed as one value, not unrelated rows.
  const nativeEditor = (event.target as HTMLElement).closest(
    'input:not([readonly]):not([disabled]),textarea:not([readonly]):not([disabled])',
  )
  if (!multiple && !text.includes('\t') && !text.includes('\n') && nativeEditor) return
  event.preventDefault()
  event.stopPropagation()
  try {
    const matrix = parseSheetClipboard(text)
    void runBatch(() => sheetPasteSelectionEdits(matrix, start, multiple ? end : null, count, fields))
  } catch (error) {
    message.error((error as Error).message)
  }
}
export function onCopyCapture(ctx: GridContext, event: ClipboardEvent) {
  const { anchor, end, cellAt, fields, valueAt, displayAt } = ctx

  if ((event.target as HTMLElement).closest('.shipment-sheet-top-scroll')) return
  if (!anchor || !end) return
  const editor = (event.target as HTMLElement).closest<HTMLInputElement | HTMLTextAreaElement>('input,textarea')
  if (anchor.row === end.row && anchor.col === end.col && editor && editor.selectionStart !== editor.selectionEnd)
    return
  event.preventDefault()
  const values: string[] = []
  for (let row = Math.min(anchor.row, end.row); row <= Math.max(anchor.row, end.row); row++) {
    const cells: string[] = []
    for (let col = Math.min(anchor.col, end.col); col <= Math.max(anchor.col, end.col); col++) {
      const input = Array.from(
        cellAt({ row, col })?.querySelectorAll<HTMLInputElement | HTMLTextAreaElement>(
          'input:not([readonly]),textarea:not([readonly])',
        ) || [],
      ).find((editor) => !editor.closest('select,input[type="date"],[data-sheet-picker]'))
      const text =
        input?.value ??
        (fields[col]
          ? String(valueAt(row, fields[col]) ?? '')
          : String(displayAt(row, col) ?? cellText(cellAt({ row, col }))))
      cells.push(quote(fields[col] === 'pallet' ? formatShipmentPallet(text) : text))
    }
    values.push(cells.join('\t'))
  }
  event.clipboardData!.setData('text/plain', values.join('\n'))
}
export function onKeyDownCapture(ctx: GridContext, event: KeyboardEvent) {
  const {
    batchPending,
    anchor,
    end,
    editingCell,
    setEditingCell,
    point,
    hasCell,
    canEdit,
    cellAt,
    focus,
    count,
    fields,
    fillDown,
    clearSelection,
    onUndo,
    undoDisabled,
    onRedo,
    redoDisabled,
  } = ctx

  if ((event.target as HTMLElement).closest('.shipment-sheet-top-scroll')) return
  if (batchPending.current) {
    event.preventDefault()
    event.stopPropagation()
    return
  }
  // Never intercept the first key of an IME session or recreate its input.
  if (event.isComposing || event.keyCode === 229) {
    if (event.key === 'Escape') event.stopPropagation()
    const composingPoint = point(event.target)
    if (
      composingPoint &&
      canEdit(composingPoint) &&
      (editingCell?.row !== composingPoint.row || editingCell.col !== composingPoint.col)
    )
      setEditingCell(composingPoint)
    return
  }
  if ((event.ctrlKey || event.metaKey) && !event.altKey && event.key.toLowerCase() === 'd') {
    event.preventDefault()
    event.stopPropagation()
    if (!event.repeat) fillDown()
    return
  }
  const p = point(event.target) || anchor
  const target = event.target as HTMLElement
  const isEditing = !!p && editingCell?.row === p.row && editingCell.col === p.col
  const key = event.key.toLowerCase()
  const redo = (key === 'y' && !event.shiftKey) || (key === 'z' && event.shiftKey)
  if ((event.ctrlKey || event.metaKey) && !event.altKey && (redo || key === 'z')) {
    const textEditor = target.closest('input:not([readonly]),textarea:not([readonly]),[contenteditable="true"]')
    if (textEditor && (isEditing || !point(target))) return
    event.preventDefault()
    event.stopPropagation()
    if (!event.repeat) {
      if (redo && !redoDisabled) onRedo()
      if (!redo && !undoDisabled) onUndo()
    }
    return
  }
  if (!p) return
  // A selected input stays mounted: native typing/selection, including the
  // very first character, starts editing without forwarding synthetic keys.
  if (!isEditing && !event.ctrlKey && !event.metaKey && !event.altKey && event.key.length === 1 && canEdit(p))
    setEditingCell(p)
  // Existing pickers in protected columns (new-row material selection,
  // category selection) keep their own keyboard behaviour.
  const protectedControl = target.closest('input,textarea,button,[role="combobox"]')
  const readOnlyDisplay =
    target.closest('input[readonly],textarea[readonly]') &&
    !target.closest('select,input[type="date"],[data-sheet-picker]')
  if (!fields[p.col] && protectedControl && !(sheetArrowKeys.has(event.key) && readOnlyDisplay)) return
  if (event.key === 'Escape') {
    if (!isEditing) return
    event.preventDefault()
    event.stopPropagation()
    // Commit the draft by blurring, then return to four-arrow navigation.
    focus(p, false)
    return
  }
  if (
    target.getAttribute('aria-expanded') === 'true' ||
    target.closest('[aria-expanded="true"]') ||
    cellAt(p)?.querySelector('[aria-expanded="true"]')
  )
    return
  if (
    (event.key === 'Delete' || event.key === 'Backspace') &&
    !event.ctrlKey &&
    !event.metaKey &&
    !event.altKey &&
    (!isEditing || (anchor && end && (anchor.row !== end.row || anchor.col !== end.col))) &&
    !target.closest('button,a,select,[contenteditable="true"]')
  ) {
    event.preventDefault()
    event.stopPropagation()
    if (!event.repeat) clearSelection()
    return
  }
  // Batch-protected columns can still contain their own material/category
  // picker. F2 may focus that enabled control without opening batch edits.
  if (event.key === 'F2' && canEdit(p)) {
    event.preventDefault()
    event.stopPropagation()
    focus(p)
    return
  }
  if (sheetArrowKeys.has(event.key)) {
    if (
      event.ctrlKey ||
      event.metaKey ||
      event.altKey ||
      (event.shiftKey && target.closest('input,textarea')) ||
      (isEditing &&
        (!!target.closest('select,input[type="date"],[data-sheet-picker]') ||
          sheetArrowUsesEditor(target, event.key)))
    )
      return
    event.preventDefault()
    event.stopPropagation()
    const next = sheetArrowPoint(p, event.key, count, fields.length, hasCell)
    // Focus the cell, so following arrow presses keep navigating the grid.
    // Leaving a numeric editor still triggers its normal blur/commit flow.
    if (next) focus(next, false)
    return
  }
  if (event.key === 'Enter' && (event.target as HTMLElement).closest('input[type="date"]')) return
  if (event.key !== 'Tab' && event.key !== 'Enter') return
  if (event.key === 'Enter' && (event.altKey || event.ctrlKey || event.metaKey)) return
  const delta = event.shiftKey ? -1 : 1
  let next: SheetPoint | null = null
  if (event.key === 'Enter') {
    for (let row = p.row + delta; row >= 0 && row < count; row += delta)
      if (hasCell({ row, col: p.col })) {
        next = { row, col: p.col }
        break
      }
  } else {
    for (let idx = p.row * fields.length + p.col + delta; idx >= 0 && idx < count * fields.length; idx += delta) {
      const candidate = { row: Math.floor(idx / fields.length), col: idx % fields.length }
      if (canEdit(candidate) && hasCell(candidate)) {
        next = candidate
        break
      }
    }
  }
  if (next) {
    event.preventDefault()
    event.stopPropagation()
    focus(next)
  }
}
