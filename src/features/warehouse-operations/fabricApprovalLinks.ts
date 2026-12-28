import type { LocationQuery, RouteLocationRaw } from 'vue-router'
import type { FabricApproval, FabricApprovalMode, FabricStockStatus } from '@/api/fabricApprovals'
import { WAREHOUSE_FACTORY, WAREHOUSE_HOME } from './navigation'

const base = `${WAREHOUSE_HOME}/fabric-warehouse`
export const approvalLabels = {
  ROLL_ISSUE: '整卷超发', CORRECTION: '整笔冲销', STOCKTAKE: '盘点差异',
  SUBCONTRACT_LOSS: '委外损耗结案', VALUATION: '价格与归属更正', STATUS: '库存状态变更',
}
export const approvalStatusLabels = {
  PENDING: '待审批', APPROVED: '已生效', RETURNED: '已驳回', INVALIDATED: '需重提',
}
export const stockStatusLabels: Record<FabricStockStatus, string> = {
  NORMAL: '正常', COMMON: '共用', UNASSIGNED: '无单', STALE: '呆滞', IMPAIRMENT: '报减值',
}
export const stockPolicyReasons: Record<string, string> = {
  FINISHED_REMAINDER: '完工尾料', ORDER_CANCELLED: '业务已通知取消', GENERAL_RESERVE: '原通用备料',
  URGENT_BORROWING: '急单借调', OTHER: '其它经核实原因',
}
export const productionStateLabels = {
  IN_PRODUCTION: '原放产单仍在产', UNKNOWN: '原放产单完工状态待核实',
  FINISHED: '已完工', CANCELLED: '已取消', UNASSIGNED: '未挂放产单',
}

export function withApprovalFilters(link: Exclude<RouteLocationRaw, string>, query: LocationQuery) {
  return { ...link, query: { ...link.query, review_type: query.review_type, review_status: query.review_status } }
}

export function fabricApprovalLink(mode: FabricApprovalMode, id?: string, submitted = false) {
  return { path: `${base}/overview`, query: {
    factory: WAREHOUSE_FACTORY, view: 'pending', fabric_approval_mode: mode,
    application: id || undefined, submitted: submitted ? '1' : undefined,
  } }
}

export const fabricOverviewLink = { path: `${base}/overview`, query: { factory: WAREHOUSE_FACTORY, view: 'pending' } }
export const fabricApprovalLog = (id: string) => ({
  path: `${base}/activity`, query: { factory: WAREHOUSE_FACTORY, view: 'all', approval: id },
})

export function fabricApprovalOrigin(item: FabricApproval, mode: FabricApprovalMode, id = item.target_id) {
  const query = { factory: WAREHOUSE_FACTORY, from_approval: item.id, approval_mode: mode }
  if (item.source === 'REQUEST') return { path: `${base}/inventory`, query: { ...query, view: 'pending-issues', record: id } }
  if (item.source === 'COUNT') return { path: `${base}/inventory`, query: { ...query, view: 'stocktake', count: id } }
  if (item.source === 'SUBCONTRACT') return { path: `${base}/inventory`, query: {
    ...query, view: 'subcontract', subcontract_id: id, subcontract_record: item.record_id || undefined,
  } }
  if (item.source === 'RECEIPT' || item.source === 'PURCHASE_LINK' || (item.source === 'METADATA' && item.record_id === 'receipt')) {
    return { path: `${base}/receipts`, query: { ...query, view: 'history', receipt: item.source === 'PURCHASE_LINK' ? item.record_id || id : id } }
  }
  if (item.source === 'MOVEMENT') return { path: `${base}/inventory`, query: { ...query, view: 'movements', record: id } }
  return { path: `${base}/inventory`, query: { ...query, view: 'stock', batch: id } }
}
