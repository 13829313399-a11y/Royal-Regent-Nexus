import { type Board, type Entry, type Line, shifts } from './model'
import { offsetDay, shiftIndex } from './productionTime'
import { reportable } from './workflow'

export type ShiftAddress = Pick<Entry, 'id' | 'day' | 'shift'>
export type ComparisonLocation = ShiftAddress & { through: string; query: string }
type Cell = {
  confirmed?: number
  draft?: number
  missing?: string
}
type Series = {
  line: Line
  cells: Cell[]
  total?: number
  editable: boolean
}

export function activeDay(closed: Board['shift']) {
  return offsetDay(closed.day, closed.shift === '夜班' ? 1 : 0)
}

// Identical bills, molds or colors can refer to different tasks. Only the
// original line ID and production period identify a quantity on this board.
export function compareShifts(
  board: Board,
  entries: Entry[],
  through: string,
  lastClosed = board.shift,
) {
  const latest = activeDay(lastClosed)
  const end = through && through <= latest ? through : latest
  const closed = shiftIndex(lastClosed.day, lastClosed.shift)
  const days = [...new Set(Array.from({ length: 7 }, (_, i) => offsetDay(end, i - 6)))]
  const columns = days.flatMap((day) =>
    shifts.map((shift) => {
      const index = shiftIndex(day, shift)
      return { day, shift, index, future: index > closed + 1, current: index === closed + 1 }
    }),
  )
  const first = columns[0]!.index
  const records = new Map<string, Cell[]>()
  function cell(id: string, day: string, shift: string) {
    const i = shiftIndex(day, shift) - first
    if (!Number.isInteger(i) || i < 0 || i >= columns.length) return
    let row = records.get(id)
    if (!row) {
      row = columns.map(() => ({}))
      records.set(id, row)
    }
    return row[i]
  }
  // Retain an explicit zero including a correction down to zero. Ignore
  // opening balances and output recorded by the other plant on a loan.
  for (const s of board.shots) {
    if (s.factory !== board.factory) continue
    const c = cell(s.line, s.day, s.shift)
    if (c) c.confirmed = (c.confirmed ?? 0) + s.qty
  }
  // Unsaved rows are in-memory deltas. Never roll them into confirmed totals.
  for (const e of entries) {
    const c = cell(e.id, e.day, e.shift)
    if (c) c.draft = (c.draft ?? c.confirmed ?? 0) + e.qty
  }
  for (const check of board.shiftChecks || []) {
    const c = cell(check.id, board.shift.day, board.shift.shift)
    if (c && c.confirmed == null && c.draft == null) {
      c.missing = check.machines.join('、') + ' · ' + check.source
    }
  }
  const rows: Series[] = []
  for (const line of board.rows) {
    const cells = records.get(line.id)
    if (!cells) continue
    let total: number | undefined
    for (const c of cells) {
      if (c.confirmed == null) continue
      total = (total ?? 0) + c.confirmed
    }
    rows.push({ line, cells, total, editable: reportable(line) })
  }
  const order = new Map(board.machines.map((machine, i) => [machine.id, i]))
  rows.sort(
    (a, b) => (order.get(a.line.machine) ?? order.size) - (order.get(b.line.machine) ?? order.size),
  )
  return { days, columns, rows }
}

export function shiftSummary(rows: Series[], count: number) {
  const byShift = Array<number | undefined>(count).fill(undefined)
  const byDay = Array<number | undefined>(count / 2).fill(undefined)
  let white: number | undefined
  let night: number | undefined
  let total: number | undefined
  let max = 0
  let drafts = 0
  let checks = 0
  for (const row of rows) {
    row.cells.forEach((cell, i) => {
      if (cell.draft != null) drafts++
      if (cell.missing) checks++
      const n = cell.confirmed
      if (n == null) return
      max = Math.max(n, max)
      byShift[i] = (byShift[i] ?? 0) + n
      const index = Math.floor(i / 2)
      byDay[index] = (byDay[index] ?? 0) + n
      if (i % 2) night = (night ?? 0) + n
      else white = (white ?? 0) + n
      total = (total ?? 0) + n
    })
  }
  return { byShift, byDay, white, night, total, drafts, checks, max }
}
