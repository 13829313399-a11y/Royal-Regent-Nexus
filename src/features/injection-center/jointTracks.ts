import { dayMs, hour, isoDay, wallTime } from './productionTime'
import type { JointChange, JointTrack, TrackSlot } from './joint'

// Both lanes use one continuous production clock, including non-working gaps.
// A production day changes at 08:00 and never depends on the browser timezone.
export function trackScale(tracks: JointTrack[]) {
  let min = Infinity,
    max = -Infinity
  for (const track of tracks)
    for (const slot of [...track.before, ...track.after]) {
      min = Math.min(min, wallTime(slot.prepare))
      max = Math.max(max, wallTime(slot.end))
    }
  if (!Number.isFinite(min) || !Number.isFinite(max)) return
  const start = Math.floor((min - 8 * hour) / dayMs) * dayMs + 8 * hour
  const days = Math.max(1, Math.ceil((max - start) / dayMs))
  const step = Math.ceil(days / 8)
  const ticks = Array.from({ length: Math.ceil(days / step) }, (_, i) => {
    const day = isoDay(start + i * step * dayMs)
    return { day, label: day.slice(5), left: (100 * i * step) / days + '%' }
  })
  const percent = (milliseconds: number) => (100 * milliseconds) / (days * dayMs) + '%'
  function bar(slot: TrackSlot) {
    const from = wallTime(slot.prepare)
    return { left: percent(from - start), width: percent(wallTime(slot.end) - from) }
  }
  return { ticks, bar }
}

// Keep a transfer and its destination adjacent whenever possible.
export function trackOrder(tracks: JointTrack[], changes: JointChange[], active = '') {
  const byMachine = new Map(tracks.map((t) => [t.machine, t]))
  const sorted: JointTrack[] = []
  for (const c of changes) {
    if (active && c.id !== active) continue
    for (const m of [c.from, c.machine]) {
      const t = byMachine.get(m)
      if (t) {
        sorted.push(t)
        byMachine.delete(m)
      }
    }
  }
  return sorted
}
