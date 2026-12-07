import { expect, it } from 'vitest'
import {
  sheetColumnWidth,
  sheetCopyRange,
  sheetEditorAt,
  sheetFocusOffset,
  sheetHasCell,
  sheetViewportHeight,
  type SheetColumn,
} from '../components/shipmentSheetGeometry'
import { parseSheetClipboard, sheetFillDownEdits, sheetPasteSelectionEdits } from './shipmentSheet'

it('68 × 47 logical cells have no inactive editors and retain exactly one active editor', () => {
  const grid = Array.from({ length: 68 * 47 }, (_, i) => ({ row: Math.floor(i / 47), col: i % 47 }))
  const last = { row: 67, col: 46 }
  expect(grid.filter((p) => sheetEditorAt(p, null, null))).toHaveLength(0)
  expect(grid.filter((p) => sheetEditorAt(p, null, last))).toEqual([last])
  expect(grid.filter((p) => sheetEditorAt(p, last, null))).toEqual([last])
  expect(grid.filter((p) => sheetEditorAt(p, last, { row: 1, col: 0 }))).toEqual([{ row: 1, col: 0 }])
})
it('addresses unmounted rows, skips merged cells and bounds-checks row and column', () => {
  expect(sheetHasCell({ row: 67, col: 0 }, 68, 1)).toBe(true)
  expect(sheetHasCell({ row: 40, col: 0 }, 68, 1, { rowSpan: 0 })).toBe(false)
  expect(sheetHasCell({ row: 0, col: 0 }, 68, 1, { colSpan: 0 })).toBe(false)
  expect(sheetHasCell({ row: 68, col: 0 }, 68, 1)).toBe(false)
})
it('uses numeric viewport height, resized and default widths and clears the pinned columns when focusing offscreen', () => {
  const columns: SheetColumn[] = Array.from({ length: 47 }, (_, i) => ({
    width: 100,
    fixed: [0, 4, 5].includes(i) ? 'left' : i === 46 ? 'right' : undefined,
  }))
  expect(sheetViewportHeight(768)).toBe(368)
  expect(sheetViewportHeight(320)).toBe(200)
  expect(sheetColumnWidth({})).toBe(120)
  expect(sheetColumnWidth({ width: 90 }, 160)).toBe(160)
  expect(sheetFocusOffset(columns, 21, 0, 1000, 32)).toBe(1340)
  expect(sheetFocusOffset(columns, 21, 0, 1000, 32, { 1: 180 })).toBe(1420)
  expect(sheetFocusOffset(columns, 0, 200, 1000, 32)).toBe(200)
  expect(sheetFocusOffset(columns, 1, 800, 1000, 32)).toBe(0)
})
it('copies protected and editable offscreen values and fills down all 68 logical rows', () => {
  const copied = sheetCopyRange({ row: 0, col: 0 }, { row: 67, col: 1 }, (r, c) =>
    c ? 'CONTRACT-' + (r + 1) : '物料' + (r + 1),
  )
  expect(copied.split('\n')).toHaveLength(68)
  expect(copied.split('\n')[0]).toBe('物料1\tCONTRACT-1')
  expect(copied.split('\n').at(-1)).toBe('物料68\tCONTRACT-68')
  expect(
    sheetFillDownEdits({ row: 0, col: 0 }, { row: 67, col: 0 }, 68, ['contract_no'], () => 'TOP'),
  ).toHaveLength(67)
})
it('preserves leading zeros, tabs, quotes and line breaks when tiling a copied selection', () => {
  const values = [
      ['00123', 'A\tB'],
      ['第一行\n第二行', 'say "Hi"'],
    ],
    fields = ['contract_no', 'invoice_no']
  const matrix = parseSheetClipboard(
    sheetCopyRange({ row: 1, col: 1 }, { row: 0, col: 0 }, (r, c) => values[r][c]),
  )
  expect(matrix).toEqual(values)
  const edits = sheetPasteSelectionEdits(matrix, { row: 2, col: 0 }, { row: 5, col: 1 }, 6, fields)
  expect(
    Array.from({ length: 4 }, (_, i) =>
      fields.map((field) => edits.find((e) => e.row === i + 2 && e.field === field)?.value),
    ),
  ).toEqual([...values, ...values])
})
it('pastes into an inactive cell or an entire multirow selection', () => {
  expect(sheetPasteSelectionEdits([['VALUE']], { row: 67, col: 0 }, null, 68, ['contract_no'])).toEqual([
    { row: 67, field: 'contract_no', value: 'VALUE' },
  ])
  expect(sheetPasteSelectionEdits([['NEW']], { row: 0, col: 0 }, { row: 2, col: 0 }, 3, ['contract_no'])).toEqual(
    [0, 1, 2].map((row) => ({ row, field: 'contract_no', value: 'NEW' })),
  )
})
