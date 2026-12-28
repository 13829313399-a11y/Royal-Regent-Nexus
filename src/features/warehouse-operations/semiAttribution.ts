import type { WarehouseDocument, WarehouseOperationsWorkspace } from '@/api/warehouseOperations'
import type { OutsideFacts } from './semiOutsideImpact'
import { semiVoucher } from './semiPresentation'
import { receiptMicros, receiptText } from './semiReceiptQuantity'
import { protectedByLock } from './semiPostingWindow'

export type ReceiptMovement = {
  kind: string
  paper: string
  line: string
  day: string
  unit: string
  location: string
  quantity: string
  counterparty?: string
}

export interface ReceiptImpact {
  quantity: string
  unit: string
  outgoing: string
  returned: string
  issued: string
  on_hand: string
  other: string
  movements: ReceiptMovement[]
  balances: ReceiptMovement[]
}

export interface AttributionRequest {
  live_impact?: ReceiptImpact
  id: string
  business_date?: string
  occurred_at?: string
  actor_name?: string
  mine?: boolean
  stale?: boolean
  current_quantities?: { issued: string; on_hand: string }
  decision?: { business_date: string; occurred_at?: string; actor_name: string; reason: string } | null
  data: OutsideFacts & {
    ordinary_impact?: ReceiptImpact
    source_no: string
    source_line: string
    original_id: string
    status: string
    scope?: string
    item_name?: string
    item_code?: string
    counterparty?: string
    before_task_no?: string
    target_task_no?: string
    before_release_id?: string
    before_production_no?: string
    reason: string
    evidence: string
    fee_change_targets?: string[]
    allocations: { release_id: string; quantity: string }[]
  }
}

export function attributionPermission(req: AttributionRequest, workspace: WarehouseOperationsWorkspace) {
  if (req.stale && req.current_quantities) return '领用和结余已变化，请驳回后重新核对'
  if (req.stale && req.data.scope !== 'OUTSIDE') return '原收货的归属、结余或下游单据已变化，请驳回后重新核对'
  if (req.stale) return '原申请的委外单、费用或结余已变化，请驳回后重新核对'
  if (req.mine) return '本人申请，请其他主管审批'
  if (req.data.scope === 'OUTSIDE' && !workspace.permissions.master) return '涉及加工费，请有核价权的主管审批'
  return ''
}

export function originalFacts(row: WarehouseDocument | undefined) {
  const d = row?.data
  if (!d) return ''
  return [
    semiVoucher(d.source_no),
    d.source_line ? '行 ' + d.source_line : '',
    d.production_no,
    d.item_code,
    d.part || row?.semi_part,
  ]
    .filter(Boolean)
    .join(' / ')
}

export function linkedIssueRequest(row: WarehouseDocument | undefined, workspace: WarehouseOperationsWorkspace) {
  if (!row) return ''
  const documents = workspace.documents.filter((doc) => !doc.reversed)
  const byId = new Map(documents.map((doc) => [doc.id, doc]))
  const batches = new Set([row.id])
  // A transfer or a return opens another lot, including a partial
  // return to a different bin. Workspace documents are newest first.
  const next = new Map<string, string[]>()
  for (const doc of documents) {
    const original = doc.kind === 'RETURN' ? byId.get(doc.data.original_id) : undefined
    const id =
      doc.kind === 'TRANSFER'
        ? doc.data.batch_id
        : original && ['ISSUE', 'PACK_SEND', 'PROCESS_SEND'].includes(original.kind)
          ? original.data.batch_id
          : ''
    if (!id) continue
    if (!next.has(id)) next.set(id, [])
    next.get(id)!.push(doc.id)
  }
  for (const batch of batches) for (const key of next.get(batch) ?? []) batches.add(key)
  for (const doc of documents) {
    if (doc.kind !== 'ISSUE' || !doc.data.original_id || !batches.has(doc.data.batch_id)) continue
    const request = byId.get(doc.data.original_id)
    if (request?.kind === 'REQUEST') return semiVoucher(request.data.source_no) || '原领料单'
  }
  return ''
}

export function unavailableRelease(
  r: WarehouseDocument,
  row: WarehouseDocument | undefined,
  workspace: WarehouseOperationsWorkspace,
  issueRequest = '',
) {
  if (!row) return ''
  if (row.data.release_id === r.id) return '当前归属'
  if (row.data.item_name !== r.data.item_name) return '名称规格不同'
  if (row.data.part && row.data.part !== r.data.part) return '部位不同'
  if (issueRequest && (row.data.production_no || '') !== (r.data.production_no || ''))
    return '已按领料申请 ' + issueRequest + ' 发料，请先核对原发料'
  if (r.business_date > row.business_date) return '放产日期晚于原实收日 ' + row.business_date
  if (protectedByLock(workspace.posting_window, r)) return '放产月份已锁账'
  return ''
}

export function changeInProgress(workspace: WarehouseOperationsWorkspace, id: string, delta: bigint) {
  const release = workspace.documents.find((row) => !row.reversed && row.kind === 'SEMI_RELEASE' && row.id === id)
  const progress = workspace.order_progress?.find((row) => row.release_id === id)
  if (!release || !progress) return ''
  const plan = receiptMicros(release.data.quantity, true)
  const before = receiptMicros(progress.received, true)
  if (plan === undefined || before === undefined || before + delta < 0n) return ''
  const after = before + delta
  const label =
    after > plan ? '超收 ' + receiptText(after - plan) : after === plan ? '已收齐' : '待收 ' + receiptText(plan - after)
  return (
    '已收 ' +
    receiptText(before) +
    ' → ' +
    receiptText(after) +
    ' ' +
    release.data.unit +
    '，' +
    label +
    (plan === after ? '' : ' ' + release.data.unit)
  )
}

export function reviewSearch(row: AttributionRequest, workspace: WarehouseOperationsWorkspace, query: string) {
  const d = row.data
  const keys = query.trim().toLocaleLowerCase().split(/\s+/).filter(Boolean)
  if (!keys.length) return true
  const details = new Set(
    [d.before_release_id, d.original_id, ...d.allocations.map((a) => a.release_id)].filter(Boolean),
  )
  const terms = [
    d.source_no,
    d.source_line,
    d.item_code,
    d.item_name,
    d.counterparty,
    d.before_task_no,
    d.target_task_no,
    d.before_production_no,
    d.impact?.product,
    d.impact?.processor,
    d.impact?.item_code,
    ...(d.impact?.movements.map((m) => m.paper) ?? []),
    ...(d.ordinary_impact?.movements.map((m) => [m.paper, m.location, m.counterparty].join(' ')) ?? []),
    d.reason,
    d.evidence,
    row.actor_name,
    row.decision?.reason,
    row.decision?.actor_name,
    ...workspace.documents
      .filter((x) => details.has(x.id))
      .map((x) => [originalFacts(x), x.data.item_name, x.data.counterparty].join(' ')),
  ]
    .join(' ')
    .toLocaleLowerCase()
  return keys.every((key) => terms.includes(key))
}

// Read the actual request targeted by this decision. A receipt can be
// rejected, resubmitted and approved, each with its own evidence.
export function attributionDetail(row: WarehouseDocument, documents: WarehouseDocument[]) {
  const decision = row.kind === 'F2_ATTRIBUTION_DECISION'
  if (!decision && row.kind !== 'F2_ATTRIBUTION_REQUEST') return
  const byId = new Map(documents.map((record) => [record.id, record]))
  const request = decision ? byId.get(row.data.original_id) : row
  if (request?.kind !== 'F2_ATTRIBUTION_REQUEST') return
  const d = request.data
  const source = byId.get(d.original_id)
  const release = (id?: string) => (id ? originalFacts(byId.get(id)) : undefined)
  const before =
    d.before_task_no ||
    release(d.before_release_id) ||
    (d.before_production_no ? '未关联 · 纸单 ' + d.before_production_no : '未关联')
  const unit = d.unit || source?.data.unit || ''
  const targets = d.target_task_no
    ? [d.target_task_no]
    : (d.allocations ?? []).map((a) => {
        const name =
          ('release_id' in a && typeof a.release_id === 'string' && release(a.release_id)) ||
          a.production_no ||
          '原放产明细待核'
        return [name, a.quantity && a.quantity + ' ' + unit].filter(Boolean).join(' · ')
      })
  const rejected = row.data.status === 'REJECTED'
  const outcome = rejected
    ? '已驳回，原归属不变'
    : row.data.status === 'APPROVED'
      ? decision
        ? '已批准，库存数量不变'
        : '已办理，库存数量不变'
      : '待主管审批'
  return { source, request, decision, before, targets, outcome, rejected, external: !!d.before_task_no }
}
