import type { CuttingOrder } from './ordersApi'

// Filters use the persisted procurement workflow. The next action also depends on
// the current stock check and the plan, neither of which is a procurement state.
export const workflowLabels: Record<string, string> = {
  awaiting_receipt: '待签收新版本', cancelled_receipt: '取消待签收', cancelled: '已取消',
  reconciliation: '旧需求待采购核对', awaiting_bom: '待关联 BOM', awaiting_submission: '已关联 BOM／未建采购需求',
  awaiting_reply: '待采购回复', partial_reply: '采购部分回复', complete_reply: '采购全部回复', no_purchase: '本次无需采购',
}

function step(status: string, todo = '') {
  return { status, todo }
}

export function orderHandling(row: CuttingOrder) {
  const data = row.current?.data
  const workflow = row.workflow_status
  const summary = row.planning_summary
  const cancelled = row.snapshot.status === 'cancelled'
  if (row.needs_receipt || workflow === 'awaiting_receipt' || workflow === 'cancelled_receipt') {
    if (cancelled || workflow === 'cancelled_receipt') return step(workflowLabels.cancelled_receipt, '签收取消通知')
    return step(workflowLabels.awaiting_receipt, row.current ? '确认订单变更' : '签收订单')
  }
  if (data?.purchase_reconciliation_required || workflow === 'reconciliation') {
    return step(workflowLabels.reconciliation, '核对原采购需求')
  }
  if (cancelled || workflow === 'cancelled') return step(workflowLabels.cancelled)
  if (summary?.published_stale) return step('计划待复核', data?.bom ? '复核已发布计划' : '重新关联 BOM')
  if (workflow === 'awaiting_reply' || workflow === 'partial_reply') return step(workflowLabels[workflow], '跟进采购交期')
  const published = data?.planning?.published
  const draft = data?.planning?.draft
  const hasPlan = !!(published || summary?.published_version)
  const awaitingActual = summary?.states?.includes('pending_actual')
  if (data?.requisition || workflow === 'complete_reply' || workflow === 'no_purchase') {
    const status = (workflow && workflowLabels[workflow]) || '已提交需求'
    return step(status, awaitingActual ? '核定实际执行条件' : hasPlan ? '' : '编制任务与日计划')
  }
  if (!data?.bom || workflow === 'awaiting_bom') return step(workflowLabels.awaiting_bom, '关联 BOM')

  const direct = row.snapshot.intake_kind === 'cutting-schedule-v1'
  const check = row.stock_check
  if (!direct) {
    if (check?.state === 'short') return step('待确认缺口', '确认采购缺口')
    if (check?.state === 'unknown') return step('库存待核实', '核实物料库存')
    if (!check && !hasPlan) return step('待核对用料', '核实物料库存')
  }
  if (published?.publication_kind === 'task_only') {
    if (!check) return step('领料任务已发布', '核对进度后申请领料')
    return step('领料任务已发布', check.has_material_activity ? '核对领料进度' : '申请领料')
  }
  if (hasPlan) return step('已发布计划', awaitingActual ? '核定实际执行条件' : '')
  if (summary?.draft_stale) return step('草稿待复核', '复核计划草稿')
  if (draft?.tasks.some(task => task.days.length)) return step('预排待发布', '发布生产预排')
  if (check?.has_material_activity) return step('已申请领料', '核对领料进度')
  return step(direct ? '已关联 BOM' : '账面足料', '申请领料')
}
