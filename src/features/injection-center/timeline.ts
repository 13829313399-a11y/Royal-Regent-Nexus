import type { Line } from './model'
import { dayMs, hour, isoDay, offsetDay, productionDay, wallTime } from './productionTime'

export type TimelineView = { day: string; length?: number; located?: string }

export function shiftWindow(day: string, length: number, daysOff: string[]) {
  const first = Math.min(Date.parse(day), Date.parse('9999-12-31') - (length - 1) * dayMs)
  const start = first + 8 * hour
  const duration = dayMs * length
  const off = new Set(daysOff)
  const days = Array.from({ length }, (_, i) => {
    const date = isoDay(first + i * dayMs)
    return { date, weekday: '日一二三四五六'[new Date(date).getUTCDay()], off: off.has(date) }
  })
  return { start, end: start + duration, days, duration, off }
}
type Window = ReturnType<typeof shiftWindow>
export function axisDay(at: string) {
  return productionDay(wallTime(at))
}
export function inWindow(ms: number, window: Window) {
  return ms >= window.start && ms < window.end
}

export function slotTimes(r: Line) {
  const s = r.slot
  if (
    !s ||
    s.blocked ||
    !s.start ||
    !s.end ||
    !r.machine ||
    r.detached ||
    r.left <= 0 ||
    r.status === '已归档'
  )
    return
  const start = wallTime(s.start),
    end = wallTime(s.end)
  const prepare = s.prepare ? wallTime(s.prepare) : start
  if (prepare <= start && start < end) return { prepare, start, end }
}

// The engine has already calculated setup, tool waits and working time.
// Intersect with the plotted working days only. A day off is never a bar.
export function segments(from: number, until: number, win: Window) {
  const pieces: { from: number; until: number }[] = []
  for (let i = 0; i < win.days.length; i++) {
    if (win.days[i]?.off) continue
    const edge = win.start + dayMs * i
    const begin = Math.max(from, edge)
    const end = Math.min(edge + dayMs, until)
    if (!(begin < end)) continue
    const prior = pieces.at(-1)
    if (prior && prior.until === begin) prior.until = end
    else pieces.push({ from: begin, until: end })
  }
  return pieces.map((part) => ({
    left: ((part.from - win.start) / win.duration) * 100,
    width: ((part.until - part.from) / win.duration) * 100,
    carry: part.from > from,
    continues: part.until < until,
  }))
}

// Search must land on a working period. A task can straddle an entirely
// non-working window even though its elapsed time overlaps that window.
export function firstRunDay(rows: Line[], daysOff: string[]) {
  const off = new Set(daysOff)
  let first: string | undefined
  for (const row of rows) {
    const times = slotTimes(row)
    if (!times) continue
    let date = productionDay(times.start)
    const last = productionDay(times.end - 1)
    while (off.has(date) && date < last) date = offsetDay(date, 1)
    if (!off.has(date) && (!first || date < first)) first = date
  }
  return first
}

// Use the same percentages as the bars. Only show navigation in clear space.
export function visibleGap(
  pieces: { left: number; width: number }[],
  view: { left: number; right: number },
) {
  let before: number | undefined
  let after: number | undefined
  for (const part of pieces) {
    const end = part.left + part.width
    if (end <= view.left) before = Math.max(before ?? 0, end)
    else if (part.left >= view.right) after = Math.min(after ?? 100, part.left)
    else return
  }
  return { before, after }
}

export function timeLane(queue: Line[], matches: Line[], win: Window) {
  const ids = new Set(matches.map((r) => r.id))
  const unscheduled = matches.filter((r) => !slotTimes(r))
  const tracks = []
  let previous: string | undefined, next: string | undefined
  for (const row of queue) {
    const times = slotTimes(row)
    if (!times) continue
    const { prepare, start, end } = times
    const contextual = !ids.has(row.id)
    if (end <= win.start) {
      if (!contextual) previous = offsetDay(productionDay(end - 1), 1 - win.days.length)
      continue
    }
    if (prepare >= win.end) {
      if (!contextual && !next) next = productionDay(prepare)
      continue
    }
    const setup = segments(prepare, start, win)
    const run = segments(start, end, win)
    if (setup.length || run.length) tracks.push({ row, contextual, setup, run })
    else if (!contextual) {
      let prior = offsetDay(win.days[0]!.date, -1)
      let later = offsetDay(win.days.at(-1)!.date, 1)
      const startDate = productionDay(prepare)
      const endDate = productionDay(end - 1)
      while (prior > startDate && win.off.has(prior)) prior = offsetDay(prior, -1)
      while (later < endDate && win.off.has(later)) later = offsetDay(later, 1)
      if (prior >= startDate && !win.off.has(prior))
        previous = offsetDay(prior, 1 - win.days.length)
      if (later <= endDate && !win.off.has(later)) next = later
    }
  }
  return { tracks, unscheduled, previous, next }
}
