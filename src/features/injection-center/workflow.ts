import { wallTime as instant } from './productionTime'
import {
  format,
  pending,
  rateCode,
  preparationMinutes,
  type Board,
  type Line,
  type Trial,
  type Entry,
  type Published,
} from './model'

export function reportable(row: Line) {
  return Boolean(
    !row.inventoryReview && row.machine && !['外发', '等模', '已归档', '待核'].includes(row.status),
  )
}

export function roster(board: Board, day: string, shift: string) {
  const ids = new Set<string>()
  if (!/^\d{4}-\d{2}-\d{2}$/.test(day)) return ids
  const start = instant(day + (shift === '夜班' ? 'T20:00' : 'T08:00'))
  const end = start + 12 * 3600000
  const inShift = (v?: string) => v && instant(v) >= start && instant(v) < end
  if (board.shift.day === day && board.shift.shift === shift)
    for (const check of board.shiftChecks || []) ids.add(check.id)
  for (const shot of board.shots) {
    if (shot.factory === board.factory && shot.day === day && shot.shift === shift)
      ids.add(shot.line)
  }
  // Events arrive newest first. A mount can span several shifts even if
  // a later release has already replaced its planned time.
  const downAt = new Map<string, number>()
  for (const event of board.handoverLog || []) {
    if (event.operation === 'down') downAt.set(event.machine, instant(event.stamp))
    if (event.operation === 'up' && event.nextId) {
      if (instant(event.stamp) < end && (downAt.get(event.machine) ?? end) > start)
        ids.add(event.nextId)
      downAt.delete(event.machine)
    }
    if (event.operation === 'issue' || !inShift(event.stamp)) continue
    if (event.operation === 'down') for (const id of event.ids) if (id !== event.nextId) ids.add(id)
  }
  const schedule = board.published?.length
    ? board.published
    : board.rows.map((r) => ({ ...r, ...r.slot }))
  for (const r of schedule) {
    if (r.start && r.end && instant(r.start) < end && instant(r.end) > start) ids.add(r.id)
  }
  for (const r of board.rows) {
    const mount = board.mounted?.[r.machine]
    if (
      inShift(r.detached) ||
      (mount?.line === r.id && (!mount.upAt || instant(mount.upAt) < end)) ||
      (r.status === '生产中' && board.shift.day === day && board.shift.shift === shift)
    )
      ids.add(r.id)
  }
  return ids
}

export function sameCell(a: Entry, b: Entry) {
  return a.id === b.id && a.day === b.day && a.shift === b.shift
}

// Count cells in the filtered list, not units produced. Zero is a recorded shift.
export function shiftCoverage(
  rows: Line[],
  day: string,
  shift: string,
  confirmed: Map<string, number[]>,
  entries: Entry[],
) {
  const edits = new Set(entries.filter((e) => e.day === day && e.shift === shift).map((e) => e.id))
  let saved = 0,
    staged = 0,
    blank = 0
  for (const row of rows) {
    if (!reportable(row)) continue
    if (edits.has(row.id)) staged++
    else if (confirmed.has(row.id + shift)) saved++
    else blank++
  }
  return { saved, staged, blank, total: saved + staged + blank }
}

// The browser keeps deltas for immediate projection. The server recalculates them under the version lock.
export function recordTotals(original: Entry[], input: Entry[], board: Board) {
  const result = original.slice()
  for (const item of input) {
    if (item.mode !== 'total') {
      result.push(item)
      continue
    }
    let confirmed = 0
    let recorded = false
    for (const s of board.shots) {
      if (
        s.factory === board.factory &&
        s.line === item.id &&
        s.day === item.day &&
        s.shift === item.shift
      ) {
        recorded = true
        confirmed += s.qty
      }
    }
    const i = result.findIndex((a) => a.mode === 'total' && sameCell(a, item))
    if (i !== -1) result.splice(i, 1)
    const actual = item.qty
    if (!recorded || confirmed !== actual) result.push({ ...item, actual, qty: actual - confirmed })
  }
  return result
}

export function submission(entries: Entry[]) {
  return entries.map(({ actual, ...e }) => ({ ...e, qty: actual ?? e.qty }))
}

export function needsQueue(r: Line) {
  return (
    !r.inventoryReview &&
    r.left > 0 &&
    (!r.machine || !!r.detached) &&
    ['已排', '待排'].includes(r.status)
  )
}

export function exception(r: Line) {
  return pending(r) || Boolean(r.left > 0 && r.slot?.late)
}

// The timeline keeps explicit matches separate from the rest of a machine's
// occupancy. Hidden tasks must not be silently added to a checked release.
export function conciseRows(rows: Line[]) {
  const seen = new Map<string, number>()
  return rows.filter((r) => {
    if (!r.machine || r.detached) return needsQueue(r)
    if (r.left <= 0 || !r.slot) return false
    const count = (seen.get(r.machine) || 0) + 1
    seen.set(r.machine, count)
    return count <= 2
  })
}

// Missing or blocked estimates cannot count as on-time or late.
export function deliveryDays(r: Line) {
  if (r.left <= 0 || pending(r) || !r.machine || r.status === '外发' || r.status === '等模')
    return undefined
  return r.slot?.late ?? undefined
}

// Counts always cover the factory's active orders. A view/filter or a collapsed
// machine affects the table, never the set opened by the delivery shortcut.
export function deliveryRisk(rows: Line[]) {
  const bills = new Set<string>()
  let lines = 0
  for (const row of rows) {
    if (row.status === '已归档' || !deliveryDays(row)) continue
    bills.add(row.owner + '|' + row.bill)
    lines++
  }
  return { orders: bills.size, lines }
}

export type Estimate = Pick<Line, 'done' | 'left' | 'slot' | 'kg' | 'value' | 'status'> & {
  beforeSlot?: Line['slot'] | null
}

export function priorSlot(row: Line | undefined, result?: Estimate) {
  return result && Object.hasOwn(result, 'beforeSlot')
    ? (result.beforeSlot ?? undefined)
    : row?.slot
}

// A later clock can move unrelated machines across midnight. Keep only
// same-clock regressions which are also present in the confirmed result.
export function confirmedDelays(
  prior: Map<string, Line>,
  saved: Map<string, Line>,
  preview: Record<string, Estimate>,
) {
  const delays = new Map<string, number>()
  for (const [id, result] of Object.entries(preview)) {
    const row = prior.get(id),
      current = saved.get(id)
    if (!row || !current || current.left <= 0 || !result.beforeSlot || current.done !== result.done)
      continue
    const before = deliveryDays({ ...row, slot: result.beforeSlot })
    const after = deliveryDays({ ...row, ...result })
    if (before != null && (after == null || after > before) && deliveryDays(current) === after)
      delays.set(id, before)
  }
  return delays
}

// The preview contains changed tasks across the entire draft, including other
// machines and rows hidden by a shift or text filter. Count each task once.
export function productionImpact(
  rows: Map<string, Line>,
  preview: Record<string, Estimate>,
  entered: Record<string, number>,
) {
  let finished = 0,
    reopened = 0
  const following = []
  for (const [id, result] of Object.entries(preview)) {
    const source = rows.get(id)
    if (!source) continue
    const row = { ...source, slot: priorSlot(source, result) }
    if (Object.hasOwn(entered, id)) {
      if (row.left > 0 && result.left <= 0) finished++
      else if (row.left <= 0 && result.left > 0) reopened++
      continue
    }
    const from = row.slot?.end,
      to = result.slot?.end
    const before = deliveryDays(row),
      after = deliveryDays({ ...row, ...result })
    const change = from && to ? instant(to) - instant(from) : undefined
    const lost = before != null && after != null && after > before
    const gained = before != null && after != null && after < before
    const uncertain = before != null && after == null
    const priority = lost ? 0 : uncertain ? 1 : change && change > 0 ? 2 : gained ? 3 : 4
    following.push({
      row,
      from,
      to,
      before,
      after,
      lost,
      gained,
      uncertain,
      change,
      priority,
      slot: result.slot,
    })
  }
  following.sort(
    (a, b) =>
      a.priority - b.priority ||
      (a.to || '~').localeCompare(b.to || '~') ||
      a.row.id.localeCompare(b.row.id),
  )
  return {
    finished,
    reopened,
    following,
    later: following.filter((d) => d.change != null && d.change > 0).length,
    earlier: following.filter((d) => d.change != null && d.change < 0).length,
    risk: following.filter((d) => d.lost || d.uncertain).length,
    onTime: following.filter((d) => d.gained && d.after === 0).length,
  }
}

export function orders(rows: Line[]) {
  const groups = new Map<string, Line[]>()
  for (const row of rows) {
    // Archiving a finished domestic line must not shrink the bill's total.
    // Returned loans and external receipts never stand in for produced quantities.
    if (row.status === '已归档' && (row.loan || row.left > 0)) continue
    const key = row.owner + '|' + row.bill
    if (!groups.has(key)) groups.set(key, [])
    groups.get(key)!.push(row)
  }
  return Array.from(groups)
    .filter(([, lines]) => lines.some((r) => r.status !== '已归档'))
    .map(([key, lines]) => {
      let qty = 0,
        done = 0,
        additional = 0,
        left = 0,
        unknown = 0
      const lateLines: Line[] = []
      let lastPart: Line | undefined
      for (const row of lines) {
        qty += row.qty
        if (row.supplementOf) additional += row.qty
        done += row.done
        left += Math.max(0, row.left)
        const days = deliveryDays(row)
        if (row.left > 0 && days == null) unknown++
        if (row.left > 0 && row.slot?.stock && row.slot.stock > (lastPart?.slot?.stock ?? ''))
          lastPart = row
        if (days) lateLines.push(row)
      }
      lateLines.sort(
        (a, b) => b.slot!.late! - a.slot!.late! || (a.due || '').localeCompare(b.due || ''),
      )
      return {
        key,
        lines,
        bill: lines[0]!.bill,
        qty,
        additional,
        done,
        left,
        late: lateLines[0]?.slot?.late || 0,
        lateLines,
        unknown,
        due: lines
          .map((r) => r.due)
          .filter(Boolean)
          .sort()[0],
        finalDue: lines
          .map((r) => r.due)
          .filter(Boolean)
          .sort()
          .at(-1),
        stock: lastPart?.slot?.stock,
        lastPart: !unknown && lines.length > 1 ? lastPart : undefined,
        waiting: lines.filter(needsQueue),
      }
    })
}

const releaseFields = [
  'machine',
  'rank',
  'tool',
  'mold',
  'name',
  'bill',
  'sku',
  'qty',
  'color',
  'powder',
  'material',
  'note',
  'special',
  'limits',
  'fixture',
  'arm',
  'coreRequirement',
  'rating',
  'kind',
  'screw',
  'needsCore',
  'change',
  'setup',
  'prepare',
  'start',
  'end',
] as const satisfies readonly (keyof Published)[]
const extraLabels: Partial<Record<keyof Published, string>> = {
  special: '特别注明',
  needsCore: '原单抽芯',
  prepare: '准备开始',
}
const timingFields = new Set(['prepare', 'start', 'end'])
function releaseChanges(labels: Board['labels'], old: Published, live: Published) {
  return releaseFields.flatMap((key) => {
    const from = old[key] ?? '',
      to = live[key] ?? ''
    if (from === to) return []
    const show = (value: typeof from | typeof to) => {
      if (key === 'needsCore') return value ? '需要抽芯' : '未注明'
      if (timingFields.has(key) && value) {
        const a = String(from),
          b = String(to)
        const start = a.slice(0, 4) === b.slice(0, 4) ? 5 : 0
        const end = a.slice(0, 16) === b.slice(0, 16) ? undefined : 16
        return String(value).slice(start, end).replace('T', ' ')
      }
      return format(value)
    }
    const before = show(from),
      after = show(to)
    return before === after
      ? []
      : [{ key, label: labels[key] || extraLabels[key] || key, before, after }]
  })
}

export function publicationStatus(board: Board) {
  if (!board.releases) return '尚未发布'
  const diff = releaseDiff(board, [])
  if (
    board.releaseHolds?.length ||
    diff.added.length ||
    diff.removed.length ||
    diff.changed.some((c) => c.fields.some((f) => !timingFields.has(f.key)))
  )
    return '有未发布调整'
  return diff.changed.length ? '预计时间有变' : '已发布'
}
export function releaseDiff(board: Board, selected: string[]) {
  const ids = new Set(selected)
  const chosen = board.rows.filter((r) => r.slot && (!ids.size || ids.has(r.id)))
  const included = new Set(chosen.map((r) => r.id))
  const prior = new Map((board.published || []).map((r) => [r.id, r]))
  const removed = Array.from(prior.values()).filter((r) => !included.has(r.id))
  const added = chosen.filter((r) => !prior.has(r.id))
  const changed: { row: Line; fields: ReturnType<typeof releaseChanges> }[] = []
  const unready: { row: Line; reason: string }[] = []
  const gap = new Set<string>()
  for (const r of board.rows) {
    if (!r.slot) continue
    if (!included.has(r.id)) {
      gap.add(r.machine)
      continue
    }
    if (gap.has(r.machine)) unready.push({ row: r, reason: '从机台队首连续选择' })
    else if (pending(r))
      unready.push({
        row: r,
        reason: [...r.slot.reasons, ...r.slot.issues].join('、') || '任务待核',
      })
    const old = prior.get(r.id)
    if (old) {
      const fields = releaseChanges(board.labels, old, {
        ...r,
        ...r.slot,
        setup: preparationMinutes(r.slot),
      })
      if (fields.length) changed.push({ row: r, fields })
    }
  }
  // Keep a material or process change visible even when many finish times have moved.
  const timeOnly = (item: (typeof changed)[number]) =>
    Number(item.fields.every((field) => timingFields.has(field.key)))
  changed.sort((a, b) => timeOnly(a) - timeOnly(b))
  return {
    chosen,
    late: chosen.filter((r) => deliveryDays(r)),
    added,
    changed,
    removed,
    unready,
    missing: selected.filter((id) => !included.has(id)),
  }
}

export function proposal(board: Board, trial: Trial) {
  const index = new Map(board.rows.map((r) => [r.id, r]))
  const queues = new Map<string, string[]>()
  for (const r of board.rows) {
    const mid = r.detached ? '' : r.machine
    if (!queues.has(mid)) queues.set(mid, [])
    queues.get(mid)!.push(r.id)
  }
  const byId = new Map(board.rows.map((r) => [r.id, r.detached ? '' : r.machine]))
  const moved = new Set<string>()
  for (const move of trial.moves) {
    for (const id of move.ids) {
      moved.add(id)
      const list = queues.get(byId.get(id) || '')
      if (list && list.includes(id)) list.splice(list.indexOf(id), 1)
      byId.set(id, move.machine)
    }
    if (!queues.has(move.machine)) queues.set(move.machine, [])
    const dest = queues.get(move.machine)!
    const pos = move.before ? dest.indexOf(move.before) : -1
    dest.splice(pos === -1 ? dest.length : pos, 0, ...move.ids)
  }
  const changed = new Map(trial.diff.map((d) => [d.id, d.new]))
  const lines: Line[] = []
  for (const mid of [...board.machines.map((m) => m.id), '']) {
    for (const id of queues.get(mid) || []) {
      const r = index.get(id)!
      const slot = changed.has(id) ? changed.get(id) : r.slot
      lines.push({
        ...r,
        ...(moved.has(id) ? { detached: undefined, status: '已排' } : {}),
        ...(slot?.change === '生产中' ? { status: '生产中' } : {}),
        machine: mid,
        slot,
      })
    }
  }
  return lines
}

type Issue = {
  title: string
  action: '工模库' | '日历' | '机台' | '详情' | '试排' | '产量' | '发布'
  key: string
  rows: Line[]
}

export function blockers(board: Board) {
  const items = new Map<string, Issue>()
  const held = new Set(board.releaseHolds || [])
  function add(r: Line, title: string, action: Issue['action'], key = '') {
    const id = action + key + title
    if (!items.has(id)) items.set(id, { title, action, key, rows: [] })
    items.get(id)!.rows.push(r)
  }
  for (const r of board.rows) {
    if (['已归档', '外发', '等模'].includes(r.status)) continue
    if (r.left <= 0) {
      if (held.has(r.id)) add(r, '现场安排已撤下，需核对后重新发布', '发布')
      continue
    }
    if (r.inventoryReview) {
      add(r, '原表标注库存，待确认需求', '详情')
      continue
    }
    if (r.missingMaster) {
      add(r, '工模资料待补', '工模库')
      continue
    }
    if (!r.material || !r.due) {
      add(r, !r.material ? '缺原料' : '缺交期', '详情')
      continue
    }
    if (['待通知', '待料', '暂停', '改模'].includes(r.status)) {
      add(r, r.status + '，待恢复生产', '详情')
      continue
    }
    if (r.detached) {
      add(r, '已下模，仍有欠数', '试排')
      continue
    }
    if (r.rating && !board.rates[rateCode(r.rating)]) {
      const code = rateCode(r.rating)
      add(r, code + ' 缺转模、转色时长', '日历', code)
      continue
    }
    if (r.slot?.level === '不可接') {
      add(r, r.slot.reasons[0] || '机台不适配', '试排', r.machine)
      continue
    }
    if (r.slot?.reasons.length) {
      add(r, r.slot.reasons[0]!, '机台', r.machine)
      continue
    }
    if (r.slot?.blocked && r.slot.issues.every((i) => i === '上单时间待核')) continue
    if (pending(r)) {
      add(r, r.slot?.issues[0] || '任务待核', '详情')
      continue
    }
    if (held.has(r.id)) {
      add(r, '现场安排已撤下，需核对后重新发布', '发布')
      continue
    }
  }
  return Array.from(items.values())
}
