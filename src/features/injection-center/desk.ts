import { format, type Board, type Entry, type Line } from './model'
import { dayMs, hour, productionDay, wallTime } from './productionTime'
import { reportable, recordTotals } from './workflow'
import { stationGroups } from './overview'

export interface LastOutput {
  row: Line
  actual?: number
  pending: boolean
}

// The last shift belongs to a line, not to whichever order inherited its position.
export function lastOutputs(board: Board) {
  const { day, shift } = board.shift
  const totals = new Map<string, number>()
  for (const shot of board.shots) {
    if (shot.factory === board.factory && shot.day === day && shot.shift === shift)
      totals.set(shot.line, (totals.get(shot.line) ?? 0) + shot.qty)
  }
  const missing = new Map(board.shiftChecks?.map((s) => [s.id, s.machines]))
  const cells = new Map<string, LastOutput>()
  for (const row of board.rows) {
    if (!reportable(row)) continue
    const actual = totals.get(row.id)
    const stations = missing.get(row.id)
    const pending = actual == null && stations?.length === 1 && stations[0] === row.machine
    if (actual != null || pending) cells.set(row.id, { row, actual, pending })
  }
  return cells
}

export function quickBatch(board: Board, cell: LastOutput, input: string): Entry[] {
  const raw = input.trim()
  if (!/^\d+$/.test(raw) || Number(raw) > 1_000_000_000) return []
  return recordTotals(
    [],
    [
      {
        id: cell.row.id,
        ...board.shift,
        qty: Number(raw),
        mode: 'total',
        note: '',
      },
    ],
    board,
  )
}

export function shiftOf(value?: string) {
  if (!value) return
  const ms = wallTime(value)
  if (!Number.isFinite(ms)) return
  const day = productionDay(ms)
  const period = ms - Date.parse(day) >= 20 * hour ? '夜班' : '白班'
  return {
    day,
    period,
    label: day.slice(5) + ' ' + period,
    start: Date.parse(day) + (period === '夜班' ? 20 : 8) * hour,
  }
}

export function elapsed(ms: number) {
  if (ms && Math.abs(ms) < 60000) return '不足 1 分钟'
  const mins = Math.round(Math.abs(ms) / 60000)
  const hours = Math.floor(mins / 60)
  return (
    (ms % 60000 ? '约' : '') +
    (hours ? format(hours) + ' 小时' : '') +
    (mins % 60 || !hours ? (hours ? ' ' : '') + (mins % 60) + ' 分钟' : '')
  )
}

export function margin(due?: string, stock?: string) {
  if (!due || !stock) return
  const delta = Date.parse(due) + dayMs - wallTime(stock)
  if (!Number.isFinite(delta)) return
  if (delta === 0) return { label: '跨日迟交', tone: 'risk' }
  if (delta < 0) return { label: '晚 ' + elapsed(delta), tone: 'risk' }
  return {
    label: (delta < hour ? '仅余 ' : '余 ') + elapsed(delta),
    tone: delta < hour ? 'warn' : 'ic-good',
  }
}

export function sameTask(a: Line, b: Line) {
  return (
    a.id === b.id &&
    a.owner === b.owner &&
    a.loan === b.loan &&
    a.shipment === b.shipment &&
    a.machine === b.machine &&
    a.mold === b.mold &&
    a.tool === b.tool &&
    a.bill === b.bill &&
    a.color === b.color &&
    a.material === b.material &&
    a.sku === b.sku &&
    a.powder === b.powder &&
    a.qty === b.qty &&
    a.name === b.name
  )
}

// Shared scale for the shift preview and the published/draft comparison.
export function shiftScale(values: (string | undefined)[]) {
  const points = values.flatMap((s) => (s && Number.isFinite(wallTime(s)) ? [wallTime(s)] : []))
  if (points.length < 2) return
  const period = 12 * hour
  const low = Math.min(...points),
    high = Math.max(...points)
  const start = Math.floor((low - 8 * hour) / period) * period + 8 * hour
  const count = Math.floor((high - start) / period) + 1
  if (count > 6) return
  const bands = Array.from({ length: count }, (_, i) => {
    const at = start + i * period,
      day = productionDay(at)
    const night = at - Date.parse(day) >= 20 * hour
    return { night, label: day.slice(5) + (night ? ' 夜' : ' 白') }
  })
  return {
    bands,
    position: (v: string) => ((wallTime(v) - start) * 100) / (count * period),
  }
}
export type ShiftScale = NonNullable<ReturnType<typeof shiftScale>>

// Reproduce only the verified insertion from the server. Stale neighbours
// must never be used to infer a different position in a preview.
export function trialStations(board: Board, row: Line) {
  const option = board.pace?.lines[row.id]?.suggestion
  if (!option || row.machine === option.machine) return
  const queues = stationGroups(
    board.machines.map((m) => ({ key: m.id, m, rows: [] })),
    board.rows,
  )
  const src = queues.find((g) => g.key === row.machine)
  const dest = queues.find((g) => g.key === option.machine)
  if (!src || !dest || !src.queue.some((r) => r.id === row.id)) return
  const i = option.before ? dest.queue.findIndex((r) => r.id === option.before) : dest.queue.length
  if (i < 0 || (dest.queue[i - 1]?.id ?? '') !== option.after) return
  const proposed = [...dest.queue]
  proposed.splice(i, 0, row)
  const related = [src, dest]
  const project = (g: (typeof queues)[number]) => ({
    machine: g.key,
    stopped: !!g.m?.stopped,
    before: g.queue,
    after: g === src ? g.queue.filter((r) => r.id !== row.id) : g === dest ? proposed : g.queue,
  })
  return {
    related: related.map(project),
    all: queues.map(project),
  }
}

export function shiftDelta(before?: string, after?: string) {
  const a = shiftOf(before),
    b = shiftOf(after)
  if (!a || !b || !before || !after) return
  const difference = wallTime(after) - wallTime(before)
  return {
    from: a,
    to: b,
    changed: a.start !== b.start,
    early: difference < 0,
    label: difference ? (difference < 0 ? '提前 ' : '推迟 ') + elapsed(difference) : '时间不变',
  }
}
