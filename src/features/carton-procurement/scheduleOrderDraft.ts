import { isAxiosError } from 'axios'
import { cartonProcurementApi, type CartonOrderCreateRequest } from '@/api/cartonProcurement'
import type { OrderDraft } from './orderDraft'
import type { OrderSubmission } from './orderSubmission'
import { readScheduleSource, type SchedulePoint } from './scheduleSummary'

export type ScheduleOrderDraft = OrderDraft & { schedule: NonNullable<OrderDraft['schedule']> }

export function scheduleDraftPoint(schedule: ScheduleOrderDraft['schedule']): SchedulePoint {
  const { source_sheet, source_row } = schedule.row
  if (!source_sheet || !source_row) throw new Error('本机排期草稿缺少原表坐标。')
  return { batch_id: schedule.batchId, source_sheet, source_row }
}

export async function readScheduleOrderSubmission(factory: string, requestId: string) {
  try {
    const order = await cartonProcurementApi.submittedScheduleOrder(factory, requestId)
    return order ? { status: 'FOUND', order } as const : { status: 'ABSENT' } as const
  } catch (error) {
    if (isAxiosError(error) && error.response?.status === 410) return { status: 'DELETED' } as const
    throw error
  }
}

export async function checkScheduleOrderDraft(factory: string, draft: ScheduleOrderDraft, isCurrent: () => boolean,
  onNoSubmittedOrder?: () => void) {
  if (draft.submission) {
    const receipt = await readScheduleOrderSubmission(factory, draft.submission.requestId)
    if (!isCurrent()) return null
    if (receipt.status === 'FOUND') return { order: receipt.order } as const
    if (receipt.status === 'DELETED') return { deleted: true } as const
    onNoSubmittedOrder?.()
  }
  const point = scheduleDraftPoint(draft.schedule)
  const source = await readScheduleSource(factory, point)
  if (!isCurrent()) return null
  const customer = source.row.schedule_customer_code || source.row.customer_code
  if (source.row.source_sheet !== point.source_sheet || source.row.source_row !== point.source_row ||
    source.row.schedule_section !== 'PENDING' || customer !== draft.form.customerCode ||
    source.row.manual_ordered || source.row.order_no || source.row.schedule_identity_duplicate || source.row.legacy_match_stale ||
    source.row.match_status === 'AMBIGUOUS') {
    throw new Error('当前排期已不能按本机草稿下单，请核实原行和现行排期。')
  }
  return { source } as const
}

export function frozenSchedulePayload(submission: OrderSubmission, current: CartonOrderCreateRequest): CartonOrderCreateRequest {
  const payload = JSON.parse(submission.payloadFingerprint) as CartonOrderCreateRequest | null
  const source = current.schedule_source
  if (payload?.status !== 'CONFIRMED' || !source || payload.factory_id !== current.factory_id ||
    payload.customer_code !== current.customer_code || payload.contract_no !== current.contract_no ||
    payload.item_no !== current.item_no || payload.customer_po !== current.customer_po || !Array.isArray(payload.lines) ||
    payload.schedule_source?.batch_id !== source.batch_id || payload.schedule_source.source_sheet !== source.source_sheet ||
    payload.schedule_source.source_row !== source.source_row) {
    throw new Error('本机原提交资料与当前排期不一致，请核对原单。')
  }
  return { ...payload, request_id: submission.requestId }
}
