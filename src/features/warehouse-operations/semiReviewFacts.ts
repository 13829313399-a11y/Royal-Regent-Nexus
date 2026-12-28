import type { SemiBorrowWindow, WarehouseDocumentInput } from '@/api/warehouseOperations'

export interface ReviewInput {
  item_code: string
  process_state: string
  unit: string
  quantity: string
  source_no?: string
  source_line?: string
}
export interface ReviewFacts {
  review_kind: string
  plan?: Partial<WarehouseDocumentInput> & { release_no?: string; release_line?: string }
  close_facts?: { planned: string; received: string; shortage: string; due_date?: string; inputs: ReviewInput[] }
  close_scope?: string
  approval?: { actor_name: string; business_date: string; reason: string }
  stale?: boolean
  source_no: string
  source_line: string
  requester: string
  requester_id?: string
  original_id: string
  status: string
  item_name: string
  item_code?: string
  quantity: string
  unit: string
  counterparty: string
  reason: string
  issued_quantity?: string
  requested_quantity?: string
  borrow_window?: SemiBorrowWindow
  source_order?: string
  target_order?: string
  result_id?: string
  batch_id?: string
  source_batch_no?: string
  batch_line?: string
  batch_process?: string
  batch_auto_line?: boolean
  batch_lot?: string
  batch_location?: string
  batch_balance?: string
  before_allocations?: {
    send_id: string
    source_no?: string
    source_line?: string
    consumed_quantity: string
    output_quantity: string
    unit?: string
  }[]
  after_allocations?: { send_id: string; consumed_quantity: string; output_quantity: string; unit?: string }[]
}

export function searchReview(d: ReviewFacts) {
  return [
    d.source_no,
    d.source_line,
    d.requester,
    d.reason,
    d.item_code,
    d.item_name,
    d.counterparty,
    d.source_order,
    d.target_order,
    d.approval?.actor_name,
    d.approval?.reason,
    d.source_batch_no,
    d.batch_line,
    d.batch_process,
    d.batch_lot,
    d.batch_location,
    d.plan?.production_no,
    d.plan?.release_no,
    d.plan?.purpose,
    d.plan?.process_state,
    ...(d.plan?.planned_inputs || []).flatMap((r) => [r.item_code, r.process_state]),
    ...(d.close_facts?.inputs || []).flatMap((r) => [r.source_no, r.item_code, r.process_state]),
  ]
    .join(' ')
    .toLocaleLowerCase()
}

export function outstandingIssue(d: ReviewFacts) {
  return d.status === 'APPROVED' && ['BORROW', 'SUPPLEMENT'].includes(d.review_kind) && !d.result_id
}

export function reviewAmount(d: ReviewFacts) {
  if (!d.quantity) return ''
  const label =
    d.review_kind === 'TASK_CLOSE' || d.review_kind === 'REWORK_CLOSE'
      ? '结差 '
      : d.review_kind === 'TASK'
        ? '计划产出 '
        : ''
  return label + d.quantity + ' ' + d.unit
}
