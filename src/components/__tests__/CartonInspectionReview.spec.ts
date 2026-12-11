import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, it, vi } from 'vitest'
import Dialog, { type CartonReviewDialogRow } from '../CartonInspectionReviewDialog.vue'
import History from '../CartonOrderScheduleHistory.vue'
import { cartonProcurementApi as api, type CartonInspectionReview } from '@/api/cartonProcurement'

vi.mock('@/api/cartonProcurement', () => ({ cartonProcurementApi: {
  reviewScheduleChanges: vi.fn(), scheduleEvidence: vi.fn(), orderScheduleChanges: vi.fn(),
} }))

const initial: CartonInspectionReview = {
  fingerprint: 'c'.repeat(64), direction: 'EARLIER', previous_inspection: '2026-12-08', inspection: '2026-12-05',
  required_arrival: '2026-12-02', planned_arrival: '2026-12-04', late_days: 2, order_no: 'CT-TEST',
  remaining_lines: [{ packaging_type: '外箱', remaining_quantity: '302', unit: '个' }], order_revision: 3, rush: false,
}
const inspectionRow: CartonReviewDialogRow = {
  id: '1', identity: 'identity', sourceSheet: '需求', sourceRow: 8, reference: 'RL-01', itemNo: '00048', orderNo: 'CT-TEST',
  decision: { batch_id: 'batch', order_id: 'order-id', confirmed: true, changes: ['验货日期'],
    review_fields: [{ field: '验货日期', before: initial.previous_inspection, after: initial.inspection }],
    review_fingerprint: 'e'.repeat(64), inspection_review: initial }, canAdjust: true, canRush: true,
}
const quantityRow: CartonReviewDialogRow = { ...inspectionRow, id: '2', identity: 'qty', sourceRow: 9, reference: 'RL-02',
  orderNo: 'CT-QTY', decision: { batch_id: 'batch', order_id: 'qty-id', changes: ['数量'], confirmed: true,
    review_fields: [{ field: '数量', before: '7000', after: '4920' }], review_fingerprint: 'f'.repeat(64) } }
const shell = { template: '<div><slot/><slot name="footer"/></div>' }
const open = (rows = [inspectionRow]) => mount(Dialog, {
  props: { rows, factoryId: 'huakang-a', batchId: 'batch' }, global: { stubs: { CartonOrderDetailDialog: shell } },
})
afterEach(() => { vi.resetAllMocks() })

it.each([[false, false], [true, false], [false, true], [true, true]])(
  'batches old/new quantities with only explicit inspection edits plan=%s and rush=%s', async (adjust, rush) => {
    const w = open([quantityRow, inspectionRow])
    expect(w.text()).toContain('7,000')
    expect(w.text()).toContain('4,920')
    expect(w.text()).toContain('外箱 302 个')
    expect(w.text()).toContain('晚 2 天')
    expect(api.reviewScheduleChanges).not.toHaveBeenCalled()
    if (adjust) {
      await w.get('input[type="radio"][value="true"]').setValue()
      await w.get('input[type="date"]').setValue('2026-12-01')
    }
    if (rush) await w.get('input[type="checkbox"]').setValue()
    let complete!: (value: { reviewed_count: number }) => void
    vi.mocked(api.reviewScheduleChanges).mockReturnValueOnce(new Promise(resolve => { complete = resolve }))
    await w.get('button').trigger('click')
    await w.get('button').trigger('click')
    expect(api.reviewScheduleChanges).toHaveBeenCalledTimes(1)
    expect(api.reviewScheduleChanges).toHaveBeenCalledWith('huakang-a', [
      { batch_id: 'batch', source_sheet: '需求', source_row: 9, expected_fingerprint: quantityRow.decision.review_fingerprint },
      { batch_id: 'batch', source_sheet: '需求', source_row: 8, expected_fingerprint: inspectionRow.decision.review_fingerprint,
        inspection_action: { order_no: initial.order_no, expected_revision: 3, expected_fingerprint: initial.fingerprint,
          ...(adjust ? { planned_arrival: '2026-12-01' } : {}), ...(rush ? { mark_rush: true } : {}) } },
    ])
    expect(w.emitted('done')).toBeUndefined()
    complete({ reviewed_count: 2 }); await flushPromises()
    expect(w.emitted('done')?.[0]?.[1]).toEqual(['2', '1'])
    w.unmount()
  })

it('shows unknowns and keeps plan and rush choices scoped to their order and permissions', async () => {
  const filled = { ...initial, direction: 'FILLED' as const, planned_arrival: null, late_days: null }
  const undecided = { ...inspectionRow, canAdjust: false, canRush: false,
    decision: { ...inspectionRow.decision, inspection_review: filled,
      review_fields: [{ field: '验货日期', before: null, after: filled.inspection }] } }
  const prompt = open([undecided])
  expect(prompt.text()).toContain('未填')
  expect(prompt.text()).toContain('请向供应商确认')
  expect(prompt.find('input').exists()).toBe(false)
  prompt.unmount()
  const timely = { ...inspectionRow, id: 'timely', identity: 'timely', sourceRow: 10, decision: {
    ...inspectionRow.decision, order_id: 'ontime', inspection_review: { ...initial, order_no: 'CT-OTHER', late_days: 0 } } }
  const w = open([inspectionRow, timely])
  const [lateRow, onTimeRow] = w.findAll('li')
  expect(onTimeRow!.text()).toContain('可以赶上')
  expect(onTimeRow!.find('input[type="checkbox"]').exists()).toBe(false)
  await lateRow!.get('input[type="radio"][value="true"]').setValue()
  expect(onTimeRow!.find('input[type="date"]').exists()).toBe(false)
  await w.get('button').trigger('click')
  expect(api.reviewScheduleChanges).not.toHaveBeenCalled()
  expect(w.get('[role=alert]').text()).toContain('RL-01')
  w.unmount()
  const noLines = open([{ ...inspectionRow, decision: { ...inspectionRow.decision, inspection_review: { ...initial, remaining_lines: [] } } }])
  expect(noLines.text()).toContain('待核实')
  expect(noLines.find('input[type="checkbox"]').exists()).toBe(false)
  noLines.unmount()
})

it('rechecks rows from their own batches after an unknown result and preserves the active draft', async () => {
  const w = open([inspectionRow, { ...quantityRow, batchId: 'other-batch',
    decision: { ...quantityRow.decision, batch_id: 'other-batch' } }])
  await w.get('input[type="radio"][value="true"]').setValue()
  await w.get('input[type="date"]').setValue('2026-12-01')
  await w.get('input[type="checkbox"]').setValue()
  vi.mocked(api.reviewScheduleChanges).mockRejectedValueOnce(new Error('断线'))
  await w.get('button').trigger('click'); await flushPromises()
  expect(w.get('button').text()).toBe('重新核对当前状态')
  vi.mocked(api.scheduleEvidence).mockResolvedValueOnce({ orders: [], marks: {
    identity: { actor: '', updated_at: '', marked: false, decision: { ...inspectionRow.decision, review_fingerprint: 'n'.repeat(64),
      inspection_review: { ...initial, order_revision: 4, rush: true, fingerprint: 'd'.repeat(64) } } },
  } }).mockResolvedValueOnce({ orders: [], marks: {
    qty: { actor: '', updated_at: '', marked: false, decision: { ...quantityRow.decision, batch_id: 'other-batch', changes: [] } },
  } })
  await w.get('button').trigger('click'); await flushPromises()
  expect(api.scheduleEvidence).toHaveBeenNthCalledWith(1, 'huakang-a', 'batch')
  expect(api.scheduleEvidence).toHaveBeenNthCalledWith(2, 'huakang-a', 'other-batch')
  expect(vi.mocked(api.reviewScheduleChanges).mock.calls[0]?.[1].map(row => row.batch_id)).toEqual(['batch', 'other-batch'])
  expect(api.reviewScheduleChanges).toHaveBeenCalledTimes(1)
  expect(w.findAll('li')).toHaveLength(1)
  expect(w.get('input[type="date"]').element).toHaveProperty('value', '2026-12-01')
  expect(w.find('input[type="checkbox"]').exists()).toBe(false)
  await w.get('button').trigger('click'); await flushPromises()
  expect(vi.mocked(api.reviewScheduleChanges).mock.lastCall?.[1]).toEqual([{ batch_id: 'batch', source_sheet: '需求', source_row: 8,
    expected_fingerprint: 'n'.repeat(64), inspection_action: { order_no: initial.order_no, expected_revision: 4,
    expected_fingerprint: 'd'.repeat(64), planned_arrival: '2026-12-01' } }])
  expect(w.emitted('done')?.[0]?.[1]).toEqual(['2', '1'])
  w.unmount()
})

it('drops a stale history response and shows the imported time and exact field changes of the selected order', async () => {
  let complete!: (items: Awaited<ReturnType<typeof api.orderScheduleChanges>>) => void
  vi.mocked(api.orderScheduleChanges).mockReturnValueOnce(new Promise(resolve => { complete = resolve }))
    .mockResolvedValueOnce([{ batch_id: 'x', imported_at: '2026-11-27T06:48:28Z',
      changes: [{ field: '验货日期', before: null, after: '2026-12-07' }, { field: '数量', before: '100', after: '80' }] }])
  const w = mount(History, { props: { orderNo: 'ORDER-OLD', factoryId: 'huakang-a' } })
  await w.setProps({ orderNo: 'ORDER-NEW' }); await flushPromises()
  complete([]); await flushPromises()
  expect(w.findAll('li')).toHaveLength(1)
  expect(w.text()).toContain('2026-11-27 14:48')
  expect(w.text()).toContain('验货日期补填为 2026-12-07')
  expect(w.text()).toContain('数量：100 → 80')
  expect(vi.mocked(api.orderScheduleChanges).mock.calls[0]?.[2]?.aborted).toBe(true)
  w.unmount()
})
