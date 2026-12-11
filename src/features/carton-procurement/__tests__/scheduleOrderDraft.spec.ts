import { afterEach, describe, expect, it, vi } from 'vitest'
import { cartonProcurementApi, type CartonOrderCreateRequest, type CartonOrderResponse } from '@/api/cartonProcurement'
import { checkScheduleOrderDraft, frozenSchedulePayload, type ScheduleOrderDraft } from '../scheduleOrderDraft'
import { readScheduleSource } from '../scheduleSummary'
import { orderSubmissionFor } from '../orderSubmission'

vi.mock('@/api/cartonProcurement', () => ({ cartonProcurementApi: { submittedScheduleOrder: vi.fn() } }))
vi.mock('../scheduleSummary', () => ({ readScheduleSource: vi.fn() }))

const factory = 'huakang-a'
const source = { batch_id: 'original-batch', source_sheet: '需求', source_row: 42 }
const payload: CartonOrderCreateRequest = {
  factory_id: factory, customer_code: 'DICKIE', customer_name: 'Dickie', contract_no: 'CT-1',
  item_no: 'ITEM-1', product_order_quantity: 60, order_date: '2026-12-09', due_date: '2026-12-20',
  status: 'CONFIRMED', note: '', lines: [], schedule_source: source,
}
const submission = orderSubmissionFor(payload, { requestId: 'original-request-id', payloadFingerprint: '' })
const draft = {
  schedule: { batchId: source.batch_id, filename: 'original.xlsx', row: {
    source_sheet: source.source_sheet, source_row: source.source_row,
  } },
  form: { customerCode: 'DICKIE' },
  submission,
} as ScheduleOrderDraft
const current = {
  filename: 'original.xlsx',
  row: { source_sheet: source.source_sheet, source_row: source.source_row, schedule_section: 'PENDING',
    schedule_customer_code: 'DICKIE', note: '暂停，先核母单', split_source: '母单' },
} as Awaited<ReturnType<typeof readScheduleSource>>
afterEach(() => vi.resetAllMocks())

describe('single schedule draft recovery', () => {
  it('returns the original order before querying a possibly superseded schedule row', async () => {
    const order = { order_no: 'EXISTING', factory_id: factory } as CartonOrderResponse
    vi.mocked(cartonProcurementApi.submittedScheduleOrder).mockResolvedValue(order)
    expect(await checkScheduleOrderDraft(factory, draft, () => true)).toEqual({ order })
    expect(cartonProcurementApi.submittedScheduleOrder).toHaveBeenCalledWith(factory, submission.requestId)
    expect(readScheduleSource).not.toHaveBeenCalled()
  })

  it('checks the exact current source after a missing receipt and keeps new risk evidence', async () => {
    vi.mocked(cartonProcurementApi.submittedScheduleOrder).mockResolvedValue(null)
    vi.mocked(readScheduleSource).mockResolvedValue(current)
    expect(await checkScheduleOrderDraft(factory, draft, () => true)).toEqual({ source: current })
    expect(readScheduleSource).toHaveBeenCalledWith(factory, source)
    vi.mocked(readScheduleSource).mockRejectedValueOnce(new Error('来源排期已更新'))
    await expect(checkScheduleOrderDraft(factory, draft, () => true)).rejects.toThrow('来源排期已更新')
    expect(draft.schedule.row.note).toBeUndefined()
  })

  it('discards a late response after a viewer change or replacement of the draft', async () => {
    vi.mocked(cartonProcurementApi.submittedScheduleOrder).mockResolvedValue(null)
    let valid = true
    vi.mocked(readScheduleSource).mockImplementation(async () => { valid = false; return current })
    expect(await checkScheduleOrderDraft(factory, draft, () => valid)).toBeNull()
  })

  it('retries the frozen payload with the same request ID and rejects a different source', () => {
    expect(frozenSchedulePayload(submission, { ...payload, due_date: '2026-12-22' }))
      .toEqual({ ...payload, request_id: submission.requestId })
    expect(() => frozenSchedulePayload(submission, { ...payload, schedule_source: { ...source, source_row: 43 } }))
      .toThrow('本机原提交资料与当前排期不一致')
  })
})
