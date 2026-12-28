import { format, type Line, type Move, type Trial } from './model'

export type Saving = { molds: number; colors: number; minutes: number }
export type RunOption = Saving & {
  sameTool: boolean
  partner: string
  move: Move
  pushed: number
  before: Saving
  after: Saving
  diff: Trial['diff']
  recheck?: { at: string; minutes: number; pushed: number }
}
export type RunResult = {
  at: string
  partial: boolean
  checked: number
  option?: RunOption
}
export function savedText(v: Saving) {
  return [
    v.molds && '少转模 ' + v.molds + ' 次',
    v.colors && '少转色 ' + v.colors + ' 次',
    '预计省 ' + format(v.minutes) + ' 分钟',
  ]
    .filter(Boolean)
    .join(' · ')
}

// Keep a short, stable identifier when two lines would look identical after
// joining a run. Never use a position that changes when the planner drags a row.
export function trialLabels(rows: Line[], { skuVisible = false } = {}) {
  const groups = new Map<string, Line[]>()
  const labels = new Map<string, string>()
  for (const r of rows) {
    const key = JSON.stringify([
      r.bill,
      r.mold,
      r.color || '',
      r.material || '',
      skuVisible ? r.sku || '' : '',
    ])
    const group = groups.get(key)
    if (group) group.push(r)
    else groups.set(key, [r])
  }
  for (const group of groups.values()) {
    if (group.length < 2) continue
    for (const label of [
      (r: Line) => r.sku && '货号 ' + r.sku,
      (r: Line) => r.original?.warehouseId && '明细 ' + r.original.warehouseId,
      (r: Line) => r.powder && '色粉 ' + r.powder,
      (r: Line) => r.original?.row && '原单第 ' + r.original.row + ' 行',
    ]) {
      const names = group.map(label)
      if (!names.every(Boolean) || new Set(names).size !== group.length) continue
      group.forEach((r, index) => labels.set(r.id, names[index]!))
      break
    }
  }
  return labels
}

export function runPositions(rows: Line[], option: RunOption) {
  const id = option.move.ids[0]
  const task = rows.find((r) => r.id === id)
  if (!task) return []
  const { machine, before } = option.move
  const ids = new Set([id, option.partner, before, ...option.diff.map((d) => d.id)])
  return [...new Set([task.machine, machine])].map((mid) => {
    const old = rows.filter((r) => r.machine === mid && r.slot && ids.has(r.id))
    const next = old.filter((r) => r.id !== id)
    if (mid === machine) {
      const index = next.findIndex((r) => r.id === before)
      next.splice(index < 0 ? next.length : index, 0, task)
    }
    return { mid, old, next }
  })
}
