import { describe, expect, it } from 'vitest'
import type { WarehouseBatch, WarehouseDocument, WarehouseDocumentInput } from '@/api/warehouseOperations'
import { operationsView, receiptCategory, receiptNeedsLink, canReviewReceipt } from '../operations'
import { eligibleIssueStock, borrowHint, packSignChoices, processReceiptIssue, returnEntryIssue, stockEntryIssue } from '../semiStockEntry'
import { semiLaneFor } from '../semiWorkspaceHelpers'

const send = {
  id: 'send',
  kind: 'PACK_SEND',
  business_date: '2026-09-02',
  received_quantity: '800',
  defect_returned_quantity: '30',
  data: { quantity: '900', unit: '只' },
} as WarehouseDocument
const d = {
  kind: 'DEFECT_RETURN',
  original_id: send.id,
  business_date: '2026-09-04',
  quantity: '770',
  location_id: 'A01',
} as WarehouseDocumentInput
const signature = {
  id: 'signed',
  kind: 'PACK_RECEIVE',
  business_date: '2026-09-03',
  data: { original_id: send.id, quantity: '200' },
} as WarehouseDocument
const defect = {
  id: 'old',
  kind: 'DEFECT_RETURN',
  business_date: '2026-09-03',
  data: { original_id: send.id, quantity: '10', pack_sign_id: 'signed' },
} as WarehouseDocument
const notice = {
  id: 'notice',
  kind: 'PACK_RETURN_NOTICE',
  business_date: '2026-09-04',
  actual_returned: '1.7',
  data: { original_id: send.id, quantity: '3.1' },
} as WarehouseDocument

describe('semi warehouse quantities before posting', () => {
  it('收签后不良时同时核本次签收与整张原发余量，不凭猜测消耗某次签收', () => {
    const pack = { ...send, received_quantity: '800', defect_returned_quantity: '790' }
    const existing = { ...defect, data: { ...defect.data, source_no: 'ＴＦ-００１', source_line: '０１' } }
    const all = [pack, existing, signature]
    const signs = packSignChoices(send.id, all)
    expect(signs[0]!.available).toBe('10')
    const input = { ...d, source_no: 'TF-001', source_line: '01', quantity: '10' }
    expect(returnEntryIssue(input, pack, [], signs, all)).toContain('退料凭证行')
    expect(returnEntryIssue({ ...input, source_line: '02' }, pack, [], signs, all)).toBe('')
    expect(returnEntryIssue(input, pack, [], signs, [{ ...existing, reversed: true }])).toBe('')
  })
  it('checks the original hold, actual date and reason before a release', () => {
    const row = {
      id: 'b',
      quantity: '12',
      quality_status: 'HOLD',
      received_on: '2026-09-01',
      last_business_date: '2026-09-03',
    } as WarehouseBatch
    const release = { ...d, kind: 'STOCK_RELEASE', batch_id: row.id, reason: '' } as WarehouseDocumentInput
    const check = (values: Partial<WarehouseDocumentInput>) =>
      stockEntryIssue({ ...release, ...values }, row, undefined, undefined, false)
    expect(check({})).toContain('依据')
    expect(check({ business_date: '2026-09-02', reason: '已确认' })).toContain('2026-09-03')
    expect(check({ kind: 'STOCK_HOLD' })).toContain('限制已变化')
    expect(check({ reason: '主管核实原通知' })).toBe('')
  })
  it('separates unsigned returns, defect returns, and optional evidence without guessing a signature', () => {
    const signs = packSignChoices(send.id, [signature, defect, { ...defect, reversed: true }])
    expect(signs[0]?.available).toBe('190')
    expect(returnEntryIssue(d, send, [notice], signs)).toBe('')
    expect(returnEntryIssue({ ...d, kind: 'RETURN' }, send, [], [])).toContain('100 只')
    expect(returnEntryIssue({ ...d, pack_sign_id: 'signed' }, send, [], signs)).toContain('190 只')
    const both = { ...d, pack_sign_id: 'signed', pack_return_notice_id: 'notice', quantity: '1.400001' }
    expect(returnEntryIssue(both, send, [notice], signs)).toContain('预告待退量 1.4 只')
    expect(returnEntryIssue({ ...both, quantity: '1.4' }, send, [notice], signs)).toBe('')
    expect(returnEntryIssue({ ...both, business_date: '2026-09-03' }, send, [notice], signs)).toContain('预告日')
    expect(returnEntryIssue({ ...d, quantity: '1', pack_sign_id: 'signed' }, send, [], [])).toContain('签次已变化')
    expect(
      returnEntryIssue(
        { ...d, kind: 'REWORK_RETURN', quantity: '2' },
        { ...send, kind: 'REWORK_SEND', received_quantity: '899' },
        [],
        [],
      ),
    ).toContain('在修待回量 1 只')
  })
  it('checks available stock, request, and planned raw material independently with original precision', () => {
    const batch = {
      id: 'b',
      received_on: '2026-09-01',
      item_code: 'F',
      process_state: '裁片',
      unit: '片',
      quantity: '999999999999.990001',
      available_quantity: '999999999999.990000',
    } as WarehouseBatch
    const draft = { ...d, kind: 'ISSUE' as const, batch_id: 'b', quantity: batch.quantity }
    expect(stockEntryIssue(draft, batch, send, undefined, false)).toContain('本批可发量')
    expect(
      stockEntryIssue(
        { ...draft, quantity: '10' },
        batch,
        { ...send, kind: 'REQUEST', issued_quantity: '898' },
        undefined,
        false,
      ),
    ).toContain('原申请待发量 2 片')
    const input = { ...draft, kind: 'PROCESS_SEND' as const, quantity: '9' }
    expect(stockEntryIssue(input, batch, undefined, [{ ...batch, remaining: '8' }], false)).toContain(
      '原计划可发量 8 片',
    )
    expect(stockEntryIssue(input, batch, undefined, [{ ...batch, remaining: '8' }], true)).toBe('')
    expect(
      stockEntryIssue(
        { ...input, kind: 'TRANSFER', location_id: 'A01' },
        { ...batch, location_id: 'A01' },
        undefined,
        undefined,
        false,
      ),
    ).toContain('当前仓位相同')
  })
  it('checks the input cap separately from the actual output and the post-closure balance', () => {
    const task = {
      id: 't',
      kind: 'TASK',
      received_quantity: '22.1',
      data: { quantity: '25', unit: '只' },
    } as WarehouseDocument
    const raw = {
      ...send,
      kind: 'PROCESS_SEND' as const,
      input_pending_quantity: '3.2',
      task_pending_output_quantity: '2.9',
      consumed_quantity: '36.8',
      data: { ...send.data, quantity: '40', unit: '片', task_id: 't' },
    }
    const form = {
      ...d,
      kind: 'PROCESS_RETURN' as const,
      quantity: '3',
      consumed_quantity: '3.200001',
      source_no: 'RK-002',
      source_line: '1',
    }
    const docs = new Map([[task.id, task]])
    expect(processReceiptIssue(form, raw, docs)).toContain('3.2 片')
    expect(processReceiptIssue({ ...form, consumed_quantity: '3.2' }, raw, docs)).toBe('')
    const zero = { ...form, consumed_quantity: '0' }
    expect(processReceiptIssue(zero, raw, docs)).toContain('3.2 片')
    const empty = { ...raw, input_pending_quantity: '0' }
    expect(processReceiptIssue(zero, empty, docs)).toContain('2.9 只')
    expect(processReceiptIssue({ ...zero, quantity: '2.9' }, empty, docs)).toBe('')
    expect(processReceiptIssue({ ...zero, quantity: '2.9', source_line: '' }, empty, docs)).toContain('真实明细行号')
    expect(processReceiptIssue(zero, { ...empty, consumed_quantity: '0' }, docs)).toContain('没有实际耗用')
    const closed = { ...task, closed: true, settled_output_difference: '2.9' }
    const late = { ...zero, kind: 'PROCESS_LATE_RETURN' as const, original_id: task.id }
    expect(processReceiptIssue(late, closed, docs)).toContain('原已结产出差 2.9 只')
    expect(processReceiptIssue({ ...late, quantity: '2.9' }, closed, docs)).toBe('')
    docs.set('close', {
      ...send,
      kind: 'TASK_CLOSE',
      id: 'close',
      business_date: '2026-09-05',
      data: { ...send.data, original_id: task.id },
    })
    expect(processReceiptIssue({ ...late, quantity: '2.9' }, closed, docs)).toContain('结案日')
  })

  it('preserves total consumption and checks each dispatch before requesting a reallocation', () => {
    const first = { send_id: 'a', consumed_quantity: '3.05', output_quantity: '6', unit: '片' }
    const second = { send_id: 'b', consumed_quantity: '6.95', output_quantity: '11', unit: '片' }
    const receipts = {
      ...send,
      kind: 'PROCESS_RETURN' as const,
      data: { ...send.data, processing_allocations: [first, second], arrival_id: 'DC' },
    }
    const raw = {
      ...send,
      kind: 'PROCESS_SEND' as const,
      data: { ...send.data, quantity: '20', unit: '片', source_no: 'FC-1' },
      input_pending_quantity: '2',
    }
    const map = new Map([
      ['a', { ...raw, id: 'a' }],
      ['b', { ...raw, id: 'b' }],
    ])
    const check = (a: string, b: string) =>
      processReceiptIssue(
        {
          ...d,
          kind: 'PROCESS_REALLOCATE',
          reason: '分摊错行',
          processing_allocations: [
            { ...first, consumed_quantity: a },
            { ...second, consumed_quantity: b },
          ],
        },
        receipts,
        map,
      )
    expect(check('3.050', '6.95')).toContain('未变')
    expect(check('5.050001', '4.949999')).toContain('5.05 片')
    expect(check('4', '5.99')).toContain('调增 0.01 片')
    expect(check('4', '6.01')).toContain('调减 0.01 片')
    expect(check('5.05', '4.95')).toBe('')
  })
  it('shows late deliveries and corrected allocations without sending completed repairs back to attribution', () => {
    const history = operationsView('semi', 'receipts', 'history')!
    expect(history.kinds).toContain('PROCESS_LATE_RETURN')
    const processing = operationsView('semi', 'receipts', 'processing')!
    expect(processing.kinds).toEqual(expect.arrayContaining(['PROCESS_LATE_RETURN', 'PROCESS_REALLOCATE']))
    const original = {
      ...send,
      kind: 'RECEIPT' as const,
      data: { ...send.data, receipt_origin: 'PRODUCTION', receipt_class: 'NORMAL' },
    }
    expect(receiptNeedsLink(original)).toBe(true)
    expect(receiptNeedsLink({ ...original, data: { ...original.data, receipt_origin: 'PURCHASE' } })).toBe(false)
    const unlinked = { ...original, data: { ...original.data, receipt_class: 'REWORK_UNLINKED' } }
    expect(receiptNeedsLink(unlinked)).toBe(true)
    expect(receiptCategory(unlinked)).toBe('REWORK_RETURN')
    const linked = { ...original, data: { ...original.data, receipt_class: 'REWORK_LINKED' } }
    expect(receiptNeedsLink(linked)).toBe(false)
    expect(canReviewReceipt(linked)).toBe(false)
    expect(semiLaneFor('rework', linked, new Map())).toBe('history')
    expect(semiLaneFor('rework', original, new Map())).toBeUndefined()
  })
})

it('keeps wrong specifications and same-order variants out of both issue pickers and displays cumulative exceptions', () => {
  const batch = { id:'S',item_code:'X',item_name:'左耳 10cm',unit:'个',quantity:'90',available_quantity:'90',process_state:'缝好',production_no:'A',received_on:'2026-08-01' } as WarehouseBatch
  const request = {id:'Q',data:{...batch,quantity:'1000'}} as unknown as WarehouseDocument
  expect(eligibleIssueStock(batch,request)).toBe(true)
  expect(eligibleIssueStock({...batch,item_name:'左耳 20cm'},request)).toBe(false)
  expect(eligibleIssueStock({...batch,production_no:' Ａ '},request,true)).toBe(false)
  const other = {...batch,production_no:'B'}
  expect(eligibleIssueStock(other,request,true)).toBe(true)
  const win = { demand:'1000',issued:'40',reserved:'0',limit:'50',remaining:'10' }
  expect(borrowHint(win,'个')).toContain('本次最多可借 10 个')
  const cmd = {kind:'ISSUE',business_date:'2026-08-02',batch_id:'S',original_id:'Q',quantity:'11'} as WarehouseDocumentInput
  expect(stockEntryIssue(cmd,other,request,undefined,false,win)).toContain('累计借用剩余额度 10 个')
  expect(stockEntryIssue({...cmd,quantity:'10'},other,request,undefined,false,win)).toBe('')
})
