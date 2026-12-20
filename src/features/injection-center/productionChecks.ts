import { format, type Board, type Entry, type Line } from './model'
import { shiftIndex as period } from './productionTime'

// Advisory comparisons never participate in the engine, quantities or release eligibility.
const largeFactor = 8
const span = 30
const positive = (n: number) => Number.isFinite(n) && n > 0
// Match catalog.numeric for pasted Excel numbers. Do not interpret "1,5" as 15.
function quantity(value: unknown) {
  if (typeof value === 'number') return value
  if (typeof value !== 'string') return NaN
  const text = value.trim()
  if (text.includes(',') && !/^[+-]?\d{1,3}(?:,\d{3})+(?:\.\d+)?$/.test(text)) return NaN
  return Number(text.replaceAll(',', ''))
}
export function largeChange(before: unknown, after: unknown) {
  const a = quantity(before),
    b = quantity(after)
  return positive(a) && positive(b) && Math.max(a, b) >= largeFactor * Math.min(a, b)
}
type Sample = { value: number; count: number }
function typical(values: number[]): Sample | undefined {
  if (values.length < 5) return
  const sorted = values.slice().sort((a, b) => a - b)
  const i = Math.floor(sorted.length / 2)
  const value = sorted.length % 2 ? sorted[i]! : (sorted[i - 1]! + sorted[i]!) / 2
  // A run of short partial shifts should not make an ordinary shift look exceptional.
  if (values.filter((n) => n >= value * 0.65 && n <= value * 1.5).length < values.length * 0.75)
    return
  return { value, count: values.length }
}
type Totals = Map<number, number>
const physical = (r: Line) => JSON.stringify([r.mold, r.tool])
function local(b: Board, r?: Line): r is Line {
  return !!(r && r.owner === b.factory && r.mold && r.tool && !r.loan && !r.shipment)
}
export function productionHistory(b: Board) {
  // The production day belongs to the start of the shift, including the overnight shift.
  // Anchor dates may be backdated. Only the server knows the latest closed shift.
  const closed = period(b.shift?.day, b.shift?.shift)
  const rows = new Map(b.rows.filter((r) => local(b, r)).map((r) => [r.id, r]))
  const byTool = new Map<string, Totals>()
  const byLine = new Map<string, Totals>()
  const molds = new Map<string, Set<string>>()
  function sum(map: Map<string, Totals>, key: string, slot: number, qty: number) {
    let totals = map.get(key)
    if (!totals) map.set(key, (totals = new Map()))
    totals.set(slot, (totals.get(slot) || 0) + qty)
  }
  for (const s of b.shots) {
    if (s.factory !== b.factory) continue
    const r = rows.get(s.line)
    if (!r) continue
    const slot = period(s.day, s.shift)
    if (!Number.isFinite(slot) || !Number.isFinite(s.qty)) continue
    const key = physical(r)
    sum(byLine, r.id, slot, s.qty)
    sum(byTool, key, slot, s.qty)
    if (slot > closed || slot <= closed - 2 * span) continue
    let tools = molds.get(r.mold)
    if (!tools) molds.set(r.mold, (tools = new Set()))
    tools.add(key)
  }
  function priorShifts(r: Line, slot: number) {
    const totals = byTool.get(physical(r))
    if (!totals || !Number.isFinite(closed)) return
    const values: number[] = []
    for (let i = Math.min(closed, slot - 1); i >= slot - span * 2 && values.length < 12; i--) {
      const n = totals.get(i)
      if (n && n > 0) values.push(n)
    }
    return typical(values)
  }
  function daily(mold: string) {
    const tools = molds.get(mold)
    if (tools?.size !== 1 || !Number.isFinite(closed)) return
    const totals = byTool.get([...tools][0]!)!
    const values: number[] = []
    for (
      let i = Math.floor((closed - 1) / 2) * 2;
      i > closed - span * 2 && values.length < 10;
      i -= 2
    ) {
      const day = totals.get(i),
        night = totals.get(i + 1)
      if (day && day > 0 && night && night > 0) values.push(day + night)
    }
    return typical(values)
  }
  function priorTotal(id: string, slot: number) {
    return byLine.get(id)?.get(slot) || 0
  }
  return { rows, priorShifts, priorTotal, daily }
}
type History = ReturnType<typeof productionHistory>
export type Check = { mold: string; reason: string }
export function standardCheck(
  mold: string,
  before: unknown,
  after: unknown,
  history?: History,
): Check | undefined {
  const target = quantity(after)
  mold = mold.trim().toUpperCase()
  if (!mold || !positive(target) || quantity(before) === target) return
  if (largeChange(before, target))
    return {
      mold,
      reason:
        '标准日产量从 ' +
        format(quantity(before)) +
        ' 改为 ' +
        format(target) +
        ' 啤，请核对位数。',
    }
  const sample = history?.daily(mold)
  if (sample && largeChange(sample.value, target))
    return {
      mold,
      reason:
        '标准日产量 ' +
        format(target) +
        ' 啤，本厂近 ' +
        sample.count +
        ' 个白夜班都有产量的生产日，中位数为 ' +
        format(sample.value) +
        ' 啤。',
    }
}
export function releaseChecks(history: History, chosen: Line[]) {
  const seen = new Set<string>()
  const checks: Check[] = []
  for (const r of chosen) {
    if (!history.rows.has(r.id) || r.missingMaster || r.left <= 0 || seen.has(r.mold)) continue
    seen.add(r.mold)
    const check = standardCheck(r.mold, undefined, r.target, history)
    if (check) checks.push(check)
  }
  return checks
}
export type OutputCheck = Check & { entry: Entry; row: Line; total: number }
export function outputChecks(history: History, entries: Entry[]) {
  // Follow the existing total/add submission contract, in order. A correction replaces
  // the line's actual quantity, never the total of every order on this mold.
  const cells = new Map<
    string,
    { entry: Entry; row: Line; slot: number; prev: number; total: number }
  >()
  for (const e of entries) {
    const r = history.rows.get(e.id)
    const slot = period(e.day, e.shift)
    if (!r || !Number.isFinite(slot)) continue
    const key = JSON.stringify([e.id, slot])
    const prev = history.priorTotal(e.id, slot)
    const total = e.mode === 'total' ? (e.actual ?? e.qty) : (cells.get(key)?.total ?? prev) + e.qty
    cells.set(key, { entry: e, row: r, slot, prev, total })
  }
  const checks: OutputCheck[] = []
  for (const { entry, row, slot, prev, total } of cells.values()) {
    if (
      !positive(total) ||
      total <= prev ||
      !positive(row.target) ||
      row.missingMaster ||
      total <= row.target
    )
      continue
    const sample = history.priorShifts(row, slot)
    let reason = ''
    if (sample && total >= sample.value * 4) {
      reason =
        '本厂同一副模近 ' + sample.count + ' 班有效产量中位数为 ' + format(sample.value) + ' 啤。'
    } else if (!sample && total >= row.target * largeFactor) {
      reason = '工模标准日产量为 ' + format(row.target) + ' 啤。'
    }
    if (reason) checks.push({ entry, row, total, mold: row.mold, reason })
  }
  return checks
}
