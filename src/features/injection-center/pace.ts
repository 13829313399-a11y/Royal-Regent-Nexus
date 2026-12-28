import { computed, inject, type ComputedRef, type InjectionKey } from 'vue'
import { format, time, type Board, type Line, type PaceLine, type PaceReport } from './model'
import { hour, wallTime } from './productionTime'
import { trialLabels } from './changeover'

// A new shift, a concurrent edit or an unconfirmed preview must never be
// presented alongside a previous version's pace as if they shared an origin.
export function currentPace(
  board: Board | undefined,
  latest: Board['shift'] | undefined,
  stale: boolean,
) {
  if (stale || !board?.pace || !latest) return
  const { day, shift } = board.shift
  if (day !== latest.day || shift !== latest.shift || !['白班', '夜班'].includes(shift)) return
  const close = Date.parse(day) + hour * (shift === '白班' ? 20 : 32)
  if (wallTime(board.pace.through) === close) return board.pace
}

export const paceKey: InjectionKey<ComputedRef<PaceReport | undefined>> = Symbol('shift pace')
export const usePace = () => inject(paceKey, () => computed(() => undefined), true)

export function paceDate(date: string | undefined, through: string, withTime = false) {
  if (!date) return '—'
  const start = date.slice(0, 4) === through.slice(0, 4) ? 5 : 0
  return date.slice(start, withTime ? 16 : 10).replace('T', ' ')
}

export function progress(value: number, total: number) {
  return total > 0 ? Math.max(0, Math.min(100, (100 * value) / total)) : 0
}
export function percent(value: number, total: number) {
  const n = progress(value, total)
  if (n > 0 && n < 0.1) return '<0.1%'
  if (n < 100 && n > 99.9) return '>99.9%'
  return Math.round(n * 10) / 10 + '%'
}
export function gapText(p: PaceLine) {
  if (p.actual == null || p.planned == null) return ''
  const gap = p.actual - p.planned
  return gap ? (gap > 0 ? '领先 ' : '落后 ') + format(Math.abs(gap)) + ' 啤' : '符合计划'
}
export function planMark(r: Line, report?: PaceReport) {
  const item = report?.lines[r.id]
  // The main grid can include an open shift. Only compare like for like.
  return item?.actual === r.done ? item.planned : undefined
}
export function planTitle(r: Line, report?: PaceReport) {
  const planned = planMark(r, report)
  if (planned == null || !report) return ''
  return (
    '截至 ' +
    time(report.through) +
    ' · 实际 ' +
    format(r.done) +
    ' 啤（' +
    percent(r.done, r.qty) +
    '） · 计划 ' +
    format(planned) +
    ' 啤（' +
    percent(planned, r.qty) +
    '） · ' +
    gapText(report.lines[r.id]!)
  )
}

export function trackable(r: Line, p?: PaceLine) {
  return r.left > 0 && !!r.machine && (!!p || r.status === '生产中')
}

export function unknownReason(p: PaceLine | undefined, report: PaceReport | undefined) {
  if (!report) return '暂时无法读取交班数据，刷新后再看'
  if (!report.release) return '交班时没有已发布的可比排期'
  return p?.reason || '没有可比的本厂发布与班产记录'
}

const machineNames = new Intl.Collator('zh-CN', { numeric: true })

export function shiftChart(target: number, p?: PaceLine) {
  if (!p?.median || !p.samples?.length || !target) return
  const standard = target / 2
  const scale = Math.max(standard, ...p.samples.map((s) => s.qty))
  const bars = p.samples.map((s) => ({
    label: s.day.slice(5) + ' ' + s.shift + ' ' + format(s.qty) + ' 啤',
    height: progress(s.qty, scale) + '%',
  }))
  return {
    bars,
    standard,
    mark: progress(standard, scale) + '%',
    label:
      '虚线为标准班产 ' +
      format(standard) +
      ' 啤，按先后顺序显示各班实报。' +
      bars.map((s) => s.label).join(' · '),
  }
}

// Resolve duplicate names before searching so a filtered row keeps the same
// identity in the list, its accessible name and the quantity drawer.
export function paceLabels(rows: Line[]) {
  const groups = new Map<string, Line[]>()
  for (const r of rows) {
    if (!r.machine || r.left <= 0 || r.status === '已归档') continue
    const key = JSON.stringify([r.machine, r.bill, r.mold, r.name || ''])
    const group = groups.get(key)
    if (group) group.push(r)
    else groups.set(key, [r])
  }
  const labels = new Map<string, string>()
  for (const group of groups.values()) {
    if (group.length < 2) continue
    const marks = trialLabels(group)
    const recipe = (r: Line) => [r.color, r.material].filter(Boolean).join(' ')
    const showRecipe = new Set(group.map(recipe)).size > 1
    const names = group.map((r) =>
      [showRecipe && recipe(r), marks.get(r.id)].filter(Boolean).join(' · '),
    )
    for (const field of ['tool', 'qty', 'due'] as const) {
      if (names.every(Boolean) && new Set(names).size === group.length) break
      if (new Set(group.map((r) => r[field])).size < 2) continue
      group.forEach((r, i) => {
        const text =
          field === 'tool'
            ? '实物 ' + r.tool
            : field === 'qty'
              ? '需啤 ' + format(r.qty)
              : '交期 ' + format(r.due)
        names[i] = [names[i], text].filter(Boolean).join(' · ')
      })
    }
    const distinct = names.every(Boolean) && new Set(names).size === group.length
    // If all business fields coincide, use the shortest unambiguous suffix.
    // The underlying line IDs are unique, even when their last digits match.
    let length = 6
    if (!distinct) {
      const ids = new Set(group.map((r) => r.id))
      while (new Set([...ids].map((id) => id.slice(-length))).size < ids.size) length += 2
    }
    group.forEach((r, i) =>
      labels.set(
        r.id,
        distinct
          ? names[i]!
          : [names[i], '明细 ' + r.id.slice(-length)].filter(Boolean).join(' · '),
      ),
    )
  }
  return labels
}

export function paceRows(
  rows: Line[],
  report: PaceReport | undefined,
  term: string,
  labels?: Map<string, string>,
) {
  const needle = term.trim().toLowerCase()
  return rows
    .flatMap((r) => {
      const p = report?.lines[r.id]
      if (!trackable(r, p)) return []
      if (
        needle &&
        ![
          r.bill,
          r.machine,
          r.sku,
          r.mold,
          r.name,
          r.tool,
          r.color,
          r.material,
          r.powder,
          labels?.get(r.id),
        ]
          .join(' ')
          .toLowerCase()
          .includes(needle)
      )
        return []
      return [{ r, p, chart: shiftChart(r.target, p) }]
    })
    .sort(
      (a, b) =>
        Number(!!b.p?.estimate?.warning) - Number(!!a.p?.estimate?.warning) ||
        machineNames.compare(a.r.machine, b.r.machine) ||
        a.r.rank - b.r.rank,
    )
}
