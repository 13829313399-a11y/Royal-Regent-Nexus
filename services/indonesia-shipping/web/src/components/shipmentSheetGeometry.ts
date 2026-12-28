import type { SheetPoint } from '../utils/shipmentSheet'

/** Framework-independent viewport contract for the phase 4 sheet. */
export interface SheetColumn {
  width?: number
  fixed?: 'left' | 'right'
}
export const sheetViewportHeight = (height: number, offset = 400) => Math.max(200, height - offset)
export const sheetColumnWidth = (column: SheetColumn, overridden?: number) =>
  overridden || Number(column.width) || 120
export function sheetFocusOffset(
  columns: SheetColumn[],
  col: number,
  current: number,
  viewport: number,
  selectionWidth = 0,
  widths: Record<number, number> = {},
  pinSelection = true,
) {
  if (!columns[col] || columns[col].fixed) return current
  const sizes = columns.map((c, i) => sheetColumnWidth(c, widths[i]))
  const left = sizes.slice(0, col).reduce((n, w) => n + w, selectionWidth)
  const pinned = (side: 'left' | 'right') =>
    sizes.reduce((n, w, i) => n + (columns[i].fixed === side ? w : 0), side === 'left' && pinSelection ? selectionWidth + 8 : 8)
  if (left < current + pinned('left')) return Math.max(0, left - pinned('left'))
  const right = left + sizes[col] - viewport + pinned('right')
  return Math.max(current, right)
}
export function sheetEditorAt(p: SheetPoint, anchor: SheetPoint | null, editing: SheetPoint | null) {
  const active = editing ?? anchor
  return p.row === active?.row && p.col === active.col
}
export function sheetHasCell(
  p: SheetPoint,
  rows: number,
  cols: number,
  span?: { rowSpan?: number; colSpan?: number },
) {
  return p.row >= 0 && p.row < rows && p.col >= 0 && p.col < cols && span?.rowSpan !== 0 && span?.colSpan !== 0
}
export function sheetCopyRange(a: SheetPoint, b: SheetPoint, value: (row: number, col: number) => string) {
  const lines: string[] = []
  for (let row = Math.min(a.row, b.row); row <= Math.max(a.row, b.row); row++) {
    const line: string[] = []
    for (let col = Math.min(a.col, b.col); col <= Math.max(a.col, b.col); col++) {
      const text = value(row, col)
      line.push(/[\t\n\r"]/.test(text) ? '"' + text.replaceAll('"', '""') + '"' : text)
    }
    lines.push(line.join('\t'))
  }
  return lines.join('\n')
}
