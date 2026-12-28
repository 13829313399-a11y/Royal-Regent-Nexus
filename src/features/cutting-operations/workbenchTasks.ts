import type { TaskRow, WorkOrder, TaskView } from './workspaceApi'

export type BatchKind = 'daily' | 'handover'
export type BatchItem = TaskRow | WorkOrder
export const missingReport = '已结束业务日未填报'
export const waitingAcceptance = '外发收回待验收'
export const stalePlan = '计划依据已变更'
export const pendingReadiness = '物料及前置条件待实际核定'
export const planReasons = [pendingReadiness, stalePlan, '计划已逾期未完成']

export function orderBlock(order:WorkOrder) {
  if (order.needs_receipt) return '待接单'
  if (order.reconciliation) return '待采购复核'
  if (!order.has_bom || !order.target_sets) return '待关联 BOM'
  if (order.stale) return '待复核'
  return ''
}

export function remaining(row:TaskRow) {
  return row.unhanded ?? Math.max(0, row.completed - (row.handed ?? 0))
}

export function reasonLabel(reason:string, row?:TaskRow) {
  if (reason===missingReport) return row?.missing_day ? row.missing_day+' 未填报' : '已结束业务日未填报'
  return reason
}

export function batchItems(view:TaskView, kind:BatchKind):BatchItem[] {
  if (kind==='handover') return view.data.filter(row =>
    row.version && row.settlement_version && row.mode && remaining(row)>0 && !row.handover_draft_id)
  const rows:BatchItem[] = []
  for (const order of view.orders ?? []) {
    if (orderBlock(order) || !order.version) continue
    if (!order.task_rows.length && !order.scheduled && order.completed < (order.target_sets ?? 0)) {
      rows.push(order)
      continue
    }
    for (const row of order.task_rows) {
      if (!row.version || !row.plan_version || row.historical || row.reported || row.daily_document_id ||
          row.mode==='parts' || row.finished_early || row.completed>=row.target_sets || row.reasons.includes(stalePlan)) continue
      rows.push(row)
    }
  }
  return rows
}
