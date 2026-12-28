import { type Board, type Published } from './model'
import { shiftDelta, shiftScale } from './desk'
import { positions, publishedPositions } from './overview'
import type { releaseDiff } from './workflow'
import { wallTime } from './productionTime'

export type Publication = ReturnType<typeof releaseDiff>
type Change = Publication['changed'][number]
export type ReviewItem = Change & {
  published?: Published
  route: string
  effect: string
  timing: string
  timeField: 'prepare' | 'start' | 'end'
  moved: boolean
  delta: ReturnType<typeof shiftDelta>
  opening: ReturnType<typeof shiftDelta>
}

const times = new Set(['prepare', 'start', 'end'])

function fieldSummary(fields: Change['fields']) {
  const action = fields.find((f) => f.key === 'change')
  if (action && fields.every((f) => f.key === 'change' || f.key === 'setup'))
    return action.before + ' → ' + action.after
  const only = fields.length === 1 ? fields[0] : undefined
  if (only && only.before.length + only.after.length <= 15)
    return only.label + ' ' + only.before + ' → ' + only.after
  return fields.length ? fields.map((f) => f.label).join('、') + '有变' : ''
}
// The input already contains the complete server-bound selection. Group only
// its display. No status, field diff or publish precondition is recalculated.
export function reviewGroups(board: Board, diff: Publication) {
  const previous = new Map(board.published?.map((r) => [r.id, r]))
  const oldPositions = publishedPositions(board),
    nextPositions = positions(diff.chosen)
  const priority: ReviewItem[] = [],
    running: ReviewItem[] = [],
    local: ReviewItem[] = []
  for (const { row, fields } of diff.changed) {
    const old = previous.get(row.id)
    const delta = shiftDelta(old?.prepare, row.slot?.prepare)
    const opening = shiftDelta(old?.start, row.slot?.start)
    const from = oldPositions.get(row.id),
      to = nextPositions.get(row.id)
    const moved = !!old && (old.machine !== row.machine || from !== to)
    const route = moved
      ? old.machine + ' 第' + (from ?? '—') + '位 → ' + row.machine + ' 第' + (to ?? '—') + '位'
      : ''
    const current = row.status === '生产中' && row.slot?.change === '生产中'
    const other = fields.filter(
      (f) => !times.has(f.key) && !(current && f.key === 'change' && old?.change === '续啤'),
    )
    const effect = fieldSummary(
      other.filter((f) => f.key !== 'machine' && !(moved && f.key === 'rank')),
    )
    const finish = shiftDelta(old?.end, row.slot?.end)
    // A finish can cross a shift even when preparation and start do not.
    // For the folded group, show that boundary instead of two identical starts.
    const when =
      !delta?.changed && !opening?.changed && finish?.changed
        ? fields.find((f) => f.key === 'end')
        : fields.find((f) => times.has(f.key))
    const timeField: ReviewItem['timeField'] =
      when?.key === 'start' || when?.key === 'end' ? when.key : 'prepare'
    const diffTime = { prepare: delta, start: opening, end: finish }[timeField]
    const timing = when && diffTime ? when.label + diffTime.label : '时间待核'
    const item = {
      row,
      fields,
      delta,
      opening,
      published: old,
      moved,
      route,
      effect,
      timing,
      timeField,
    }
    if (moved || other.length || !delta || !opening || !row.slot?.end || !old?.end)
      priority.push(item)
    else if (current) running.push(item)
    else if (delta.changed || opening.changed) priority.push(item)
    else local.push(item)
  }
  priority.sort(
    (a, b) =>
      Number(b.moved) - Number(a.moved) ||
      Number(!!b.effect) - Number(!!a.effect) ||
      Number(!!b.delta?.early) - Number(!!a.delta?.early) ||
      wallTime(a.row.slot?.prepare ?? '') - wallTime(b.row.slot?.prepare ?? ''),
  )
  const scale = shiftScale(priority.flatMap((r) => [r.published?.prepare, r.row.slot?.prepare]))
  return { priority, local, running, scale }
}
