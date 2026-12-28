import { lineStatus, type Line, type Board } from './model'
import { hour, dayMs, wallTime } from './productionTime'
import { deliveryDays, needsQueue, type orders } from './workflow'

export function deliveryWindow(row: Line) {
  if (
    row.status === '已归档' ||
    row.inventoryReview ||
    deliveryDays(row) !== 0 ||
    !row.slot?.stock ||
    !row.due
  )
    return
  const ms = Date.parse(row.due) + dayMs - wallTime(row.slot.stock)
  if (!(ms > 0 && ms <= 4 * hour)) return
  const mins = Math.floor(ms / 60000)
  const h = Math.floor(mins / 60)
  const m = mins % 60
  const label = mins === 0 ? '不足1分钟' : '余' + (h ? h + '小时' : '') + (m ? m + '分' : '')
  return { row, ms, label, critical: ms <= hour }
}

export function tightest(rows: Line[]) {
  let best: ReturnType<typeof deliveryWindow>
  for (const row of rows) {
    const item = deliveryWindow(row)
    if (item && (!best || item.ms < best.ms)) best = item
  }
  return best
}

export function obstacle(row: Line) {
  if (row.left <= 0 || row.status === '已归档') return ''
  if (row.inventoryReview) return '库存待核'
  if (['待料', '暂停', '改模', '待通知', '等模', '外发'].includes(row.status)) return row.status
  if (row.missingMaster) return '工模资料待补'
  if (!row.due) return '缺交期'
  if (!row.material) return '缺用料'
  if (row.detached) return '已下模待重排'
  if (needsQueue(row)) return '待排机'
  if (row.slot?.reasons.length) return row.slot.reasons[0]!
  if (row.slot?.blocked) return row.slot.issues[0] || '时间待核'
  return row.status === '待核' ? lineStatus(row) : '入库时间待核'
}

export function diagnosis(group: ReturnType<typeof orders>[number]) {
  const reasons = new Map<string, Line[]>()
  const machines = new Set<string>()
  for (const r of group.lines) {
    if (r.machine && !r.detached) machines.add(r.machine)
    if (r.left <= 0 || deliveryDays(r) != null) continue
    const reason = obstacle(r)
    if (reason) {
      const prior = reasons.get(reason) || []
      prior.push(r)
      reasons.set(reason, prior)
    }
  }
  return {
    stations: machines.size,
    window: tightest(group.lines),
    blockers: [...reasons].map(([reason, rows]) => {
      const locations = new Map<string, Line>()
      for (const row of rows) {
        const key = row.machine || row.mold
        if (!locations.has(key)) locations.set(key, row)
      }
      return { reason, count: rows.length, locations: [...locations] }
    }),
  }
}

export function deskCounts(board: Board) {
  const near = new Set<string>()
  let waiting = 0
  for (const row of board.rows) {
    if (deliveryWindow(row)) near.add(JSON.stringify([row.owner, row.bill]))
    if (needsQueue(row)) waiting++
  }
  return { near: near.size, waiting }
}
