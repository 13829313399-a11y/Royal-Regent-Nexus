import { format } from './model'
import { hour, wallTime, productionDay, shiftIndex } from './productionTime'

type CapacityPeriod = { median: number | null; count: number }
export type CapacitySample = {
  day: string
  shift: string
  qty: number
  id: string
  bill: string
}
export type CapacityGroup = {
  machine: string
  mold: string
  name: string
  tool: string
  material: string
  color: string
  powder: string
  standard: number | null
  samples: CapacitySample[]
  recent: CapacityPeriod
  prior: CapacityPeriod
}
export type CapacityReport = {
  through: string
  groups: CapacityGroup[]
  omitted: Record<string, number>
}
export function reason(period: CapacityPeriod) {
  if (period.median != null) return format(period.median)
  return period.count ? (period.count < 3 ? '样本不足' : '波动较大') : '无样本'
}
export function percent(n: number) {
  const ratio = n * 100
  if (ratio && Math.abs(ratio) < 0.05) return ratio < 0 ? '略低' : '略高'
  return (ratio > 0 ? '+' : '') + format(Math.round(ratio * 10) / 10) + '%'
}
export function buildCapacity(report: CapacityReport) {
  const end = wallTime(report.through)
  const slots = Array.from({ length: 28 }, (_, i) => {
    const start = end - (28 - i) * 12 * hour
    const day = productionDay(start)
    const shift = start - Date.parse(day) >= 20 * hour ? '夜班' : '白班'
    return { index: shiftIndex(day, shift), day, shift }
  })
  let ceiling = 1.25
  const rows = report.groups
    .map((g) => {
      const samples = new Map(g.samples.map((s) => [shiftIndex(s.day, s.shift), s]))
      const series = slots.map((t) => {
        const sample = samples.get(t.index)
        const ratio = sample && g.standard ? sample.qty / g.standard : null
        if (ratio != null && t.index >= slots[14]!.index)
          ceiling = Math.max(ceiling, Math.ceil(ratio * 4) / 4)
        return { ...t, sample, ratio }
      })
      const delta =
        g.standard && g.recent.median != null ? (g.recent.median - g.standard) / g.standard : null
      const trend =
        g.prior.median && g.recent.median != null
          ? (g.recent.median - g.prior.median) / g.prior.median
          : null
      const identity = [g.machine, g.mold, g.tool, g.color, g.powder, g.material]
      const allBelow =
        delta !== null &&
        delta < 0 &&
        series.slice(-14).every((t) => t.ratio === null || t.ratio < 1)
      return {
        ...g,
        key: JSON.stringify(identity),
        delta,
        trend,
        allBelow,
        series,
        query: [...identity, g.name, ...g.samples.map((s) => s.bill)].join(' ').toLocaleLowerCase(),
      }
    })
    .sort(
      (a, b) =>
        (a.delta ?? Infinity) - (b.delta ?? Infinity) ||
        b.recent.count - a.recent.count ||
        a.machine.localeCompare(b.machine, 'zh-CN', { numeric: true }),
    )
  return {
    rows,
    ceiling,
    slots,
    lower: rows.filter((r) => r.delta != null && r.delta < 0).length,
  }
}
