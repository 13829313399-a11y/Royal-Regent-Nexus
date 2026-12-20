import type { Move, Trial } from './model'

type Forecast = { worst: number; late: number }
type Baseline = Forecast & { at: string; unknown: number }
type Delta = { id: string; before: number; after: number }
export type DeliveryOption = Forecast & {
  type: 'steady' | 'tradeoff'
  move: Move
  diff: Trial['diff']
  recheck: (Forecast & { changes: Delta[] }) | null
}
export type DeliveryPreview = Baseline & {
  checked: number
  partial: boolean
  eligible: number
  recheck: Baseline | null
  options: DeliveryOption[]
}

export function delayText(days?: number) {
  return days == null ? '待核' : days ? '晚 ' + days + ' 天' : '按期'
}

export function lostDays(d: Trial['diff'][number]) {
  return d.old?.late != null && d.new?.late != null ? d.new.late - d.old.late : 0
}

// Separate a later finish from an increase in days past the promised date.
// A task that gets worse only when checked from now must also be visible.
export function effects(o: DeliveryOption) {
  const current = new Map(o.recheck?.changes.map((d) => [d.id, d]))
  const pushed = o.diff.filter((d) => d.old?.end && d.new?.end && d.new.end > d.old.end)
  const first = new Map(o.diff.filter((d) => lostDays(d) > 0).map((d) => [d.id, d]))
  const ids = new Set([
    ...first.keys(),
    ...[...current.values()].filter((d) => d.after > d.before).map((d) => d.id),
  ])
  const losses = Array.from(ids, (id) => ({
    id,
    original: first.get(id),
    now: current.get(id),
  }))
  const diff = [...o.diff].sort((a, b) => lostDays(b) - lostDays(a))
  return { pushed, losses, diff }
}
