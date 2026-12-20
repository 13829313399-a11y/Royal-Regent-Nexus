import {
  format,
  lineStatus,
  pending,
  preparationMinutes,
  time,
  type Board,
  type Line,
  type Machine,
} from './model'
import { deliveryDays, releaseDiff } from './workflow'

export type LinkKind = 'mold' | 'bill'
export type Related = { kind: LinkKind; id: string }
export function relatedRows(rows: Line[], source: Line, kind: LinkKind) {
  return rows.filter(
    (r) =>
      r.status !== '已归档' &&
      (kind === 'bill'
        ? !!source.bill && r.owner === source.owner && r.bill === source.bill
        : !!source.mold && r.mold.trim().toUpperCase() === source.mold.trim().toUpperCase()),
  )
}

export function transition(row?: Line) {
  const slot = row?.slot
  if (!slot || slot.change === '生产中') return ''
  return slot.change === '转模转色' ? '转模＋转色' : slot.change
}
export function changeTitle(row: Line) {
  return transition(row) + ' · ' + changeTime(row)
}
export function changeTime(row: Line) {
  const n = preparationMinutes(row.slot)
  return n == null ? '时长待核' : format(n) + ' 分钟'
}
// Only the glanceable summary is rounded. Keep exact minutes in the expanded queue.
export function shortChangeTime(row: Line) {
  const n = preparationMinutes(row.slot)
  if (n == null) return '时长待核'
  if (n > 0 && n < 1) return '不足1分钟'
  const whole = Math.round(n),
    hours = Math.floor(whole / 60),
    mins = whole % 60
  return (
    (n === whole ? '' : '约') + (hours ? hours + '小时' : '') + (mins || !hours ? mins + '分' : '')
  )
}
export function deliveryText(row: Line) {
  const { slot, due } = row
  const delay = deliveryDays(row)
  if (!slot?.stock || !due || delay == null) return ''
  if (delay) return '晚 ' + delay + ' 天'
  if (slot.stock.slice(0, 10) === due) return '当天入库'
  return ''
}
export function deliveryTitle(row: Line) {
  const { slot, due } = row
  if (slot?.blocked) return slot.issues.join('、') || '时间待核'
  if (!slot?.end || !slot.stock) return due ? '交期 ' + due + ' · 预计入库待核' : '交期待核'
  return [
    '完工 ' + time(slot.end),
    '预计入库 ' + time(slot.stock) + '（完工后 3 天）',
    due ? '交期 ' + due : '交期待核',
    deliveryText(row),
  ]
    .filter(Boolean)
    .join(' · ')
}

export type DraftMarks = {
  lines: Map<string, string>
  machines: Map<string, string[]>
}
// Stored ranks can have gaps after a completion or a transfer. Show positions
// among active jobs, using the same order as the expanded machine queue.
export function positions(rows: Pick<Line, 'id' | 'machine'>[]) {
  const count = new Map<string, number>()
  return new Map(
    rows.map((r) => {
      const at = (count.get(r.machine) || 0) + 1
      count.set(r.machine, at)
      return [r.id, at] as const
    }),
  )
}
export function publishedPositions(board: Board) {
  const live = new Map(board.rows.map((r) => [r.id, r]))
  return positions(
    [...(board.published ?? [])]
      .filter((r) => (live.get(r.id)?.left ?? 1) > 0)
      .sort((a, b) => (a.rank ?? 0) - (b.rank ?? 0)),
  )
}
// Compare against the whole release. A filtered display or a partial publication
// selection must never make other machines look as though they were edited.
export function draftMarks(board: Board, identifiers: Map<string, string> = new Map()): DraftMarks {
  const name = (r: Pick<Line, 'id' | 'mold'>) =>
    [r.mold, identifiers.get(r.id)].filter(Boolean).join(' ')
  const lines = new Map<string, string>(),
    machines = new Map<string, string[]>()
  if (!board.releases) return { lines, machines }
  const diff = releaseDiff(board, [])
  const prior = new Map(board.published?.map((r) => [r.id, r]))
  const live = new Map(board.rows.map((r) => [r.id, r]))
  const before = publishedPositions(board)
  const after = positions(diff.chosen)
  function mark(machine: string, text: string) {
    if (!machine) return
    if (!machines.has(machine)) machines.set(machine, [])
    machines.get(machine)!.push(text)
  }
  for (const r of diff.added) {
    const text = '新增至 ' + r.machine + ' 第 ' + after.get(r.id) + ' 位'
    lines.set(r.id, text)
    mark(r.machine, name(r) + ' · ' + text)
  }
  for (const { row: r, fields } of diff.changed) {
    const old = prior.get(r.id)!
    const started = r.status === '生产中' && r.slot?.change === '生产中'
    const changes = fields.filter(
      (f) =>
        !['prepare', 'start', 'end', 'rank', 'machine'].includes(f.key) &&
        !(started && (f.key === 'setup' || f.key === 'change')),
    )
    const moved = old.machine !== r.machine || before.get(r.id) !== after.get(r.id)
    if (!moved && !changes.length) continue
    const position = old.machine + ' 第 ' + (before.get(r.id) ?? '—') + ' 位'
    const text = [
      moved ? position + ' → ' + r.machine + ' 第 ' + after.get(r.id) + ' 位' : position,
      ...changes.map((f) => f.label + ' ' + f.before + ' → ' + f.after),
    ].join(' · ')
    lines.set(r.id, text)
    mark(r.machine, name(r) + ' · ' + text)
    if (old.machine !== r.machine) mark(old.machine, name(r) + ' · ' + text)
  }
  for (const r of diff.removed) {
    const current = live.get(r.id)
    if (current && current.left <= 0) continue
    const text = '已从 ' + r.machine + ' 第 ' + (before.get(r.id) ?? '—') + ' 位撤下'
    lines.set(r.id, text)
    mark(r.machine, name(r) + ' · ' + text)
  }
  return { lines, machines }
}

export function queueInfo(rows: Line[]) {
  const queue = rows.filter((r) => r.slot && !r.detached)
  const late = queue.filter((r) => deliveryDays(r))
  const checks = rows.filter((r) => pending(r) || r.inventoryReview)
  const end = queue.every((r) => r.slot?.end && !r.slot.blocked)
    ? queue.at(-1)?.slot?.end
    : undefined
  return { queue, late, checks, end }
}

export function availability(machine: Machine, info: ReturnType<typeof queueInfo>) {
  if (machine.stopped) return '暂停使用'
  if (info.queue.length) return info.end ? time(info.end) : '时间待核'
  if (machine.available) return '可用 ' + time(machine.available)
  return '—'
}

export function queueState(row: Line) {
  if (row.slot?.level === '不可接') return '机台不符'
  if (row.slot?.blocked) return '时间待核'
  if (pending(row) && lineStatus(row) === '已排') return '待核'
  return lineStatus(row)
}

export type StationGroup = {
  key: string
  rows: Line[]
  m: Machine | undefined
}
// The first and next jobs are always the real ones, even if a search matches
// only the fifth job. Unscheduled jobs and holds never occupy those positions.
export function stationGroups(groups: StationGroup[], rows: Line[]) {
  const all = new Map<string, Line[]>()
  for (const r of rows) {
    if (r.left <= 0 || r.status === '已归档' || !r.machine) continue
    if (!all.has(r.machine)) all.set(r.machine, [])
    all.get(r.machine)!.push(r)
  }
  return groups.map((g) => {
    const info = queueInfo(all.get(g.key) || [])
    return { ...g, ...info, first: info.queue[0], next: info.queue[1] }
  })
}
