import { describe, expect, it } from 'vitest'
import { previousReceipt, receiptPaperIssue, paperKey, stockPaperIssue } from '../semiPaper'
import type { WarehouseDocument } from '@/api/warehouseOperations'

const party = '星禾工厂'
function row(kind: WarehouseDocument['kind'], extra: Record<string, unknown> = {}): WarehouseDocument {
  return {
    kind,
    id: 'a',
    business_date: '2026-12-15',
    data: { source_no: 'ＲＫ-０１２', source_line: '01', counterparty: party, ...extra },
  } as WarehouseDocument
}
const current = { party: '星禾 工厂', paper: 'rk- 012', line: '０１', processorId: 'factory-a', taskId: 'task-a' }

describe('Original handover papers', () => {
  it('blocks the same paper across handovers, keeping leading zeros and the unedited number', () => {
    const old = row('REWORK_RETURN')
    expect(paperKey(current.paper)).toBe('rk-012')
    expect(receiptPaperIssue([old], { kind: 'PROCESS_LATE_RETURN', ...current })).toContain('ＲＫ-０１２ / 01')
    expect(previousReceipt([old], { kind: 'RECEIPT', ...current, line: '2' })).toBe(old)
    expect(previousReceipt([old], { kind: 'RECEIPT', ...current, paper: 'rk-12' })).toBeUndefined()
    expect(previousReceipt([old], { kind: 'RECEIPT', ...current, party: '另一厂' })).toBeUndefined()
    expect(previousReceipt([old], { kind: 'REWORK_RETURN', ...current, line: '2' })).toBeUndefined()
    expect(previousReceipt([{ ...old, reversed: true }], { kind: 'REWORK_RETURN', ...current })).toBeUndefined()
  })
  it('allows a first point count to reference the arrival, and distinguishes a later partial count', () => {
    const arrival = row('PROCESS_ARRIVAL')
    const point = row('PROCESS_RETURN', { arrival_id: 'a', task_id: 'task-a' })
    expect(previousReceipt([arrival], { kind: 'PROCESS_ARRIVAL', ...current })).toBe(arrival)
    expect(previousReceipt([arrival], { kind: 'PROCESS_RETURN', ...current, arrivalId: 'a' })).toBeUndefined()
    expect(previousReceipt([arrival], { kind: 'PROCESS_RETURN', ...current, arrivalId: 'b' })).toBe(arrival)
    expect(previousReceipt([point], { kind: 'PROCESS_ARRIVAL', ...current })).toBe(point)
    expect(previousReceipt([arrival, point], { kind: 'PROCESS_RETURN', ...current })).toBe(point)
    expect(previousReceipt([arrival, point], { kind: 'PROCESS_RETURN', ...current, line: '02' })).toBeUndefined()
  })
  it('blocks a second line invented after saving a grouped delivery', () => {
    const old = row('RECEIPT', { receipt_group_id: 'group-a' })
    expect(previousReceipt([old], { kind: 'REWORK_RETURN', ...current, line: '2' })).toBe(old)
    expect(previousReceipt([old], { kind: 'PROCESS_ARRIVAL', ...current, line: '2' })).toBe(old)
  })
})

it('同一签收行只拦同批实发或同一原发的退料，完整冲销后仍能按真实日期重办', () => {
  for (const kind of ['ISSUE', 'RETURN'] as const) {
    const origin = kind === 'ISSUE' ? 'batch_id' : 'original_id'
    const saved = row(kind, { [origin]: 'B' })
    const draft = { kind, [origin]: 'B', source_no: 'rk-012', source_line: '０１', business_date: '2026-12-16' }
    expect(stockPaperIssue([saved], draft)).toContain('已登记')
    expect(stockPaperIssue([saved], { ...draft, source_line: '' })).toContain('已登记')
    expect(stockPaperIssue([row(kind, { [origin]: 'B', source_line: '' })], draft)).toContain('无行号')
    expect(stockPaperIssue([saved], { ...draft, [origin]: 'D' })).toBe('')
    expect(stockPaperIssue([saved], { ...draft, source_line: '02' })).toBe('')
    expect(stockPaperIssue([saved], { ...draft, source_no: '' })).toBe('')
    const corrected = [
      { ...saved, reversed: true },
      { ...row('CORRECTION', { original_id: saved.id }), id: 'void', business_date: '2026-12-17' },
    ]
    expect(stockPaperIssue(corrected, draft)).toContain('冲销日')
    expect(stockPaperIssue(corrected, { ...draft, business_date: '2026-12-17' })).toBe('')
  }
})

it('无原单不良按交接方和真实纸单查重，不能清空行号规避', () => {
  const saved = row('DEFECT_RETURN', { counterparty: '包装甲', original_id: '' })
  const draft = {
    kind: 'DEFECT_RETURN',
    source_no: 'rk-012',
    source_line: '０１',
    counterparty: '包装 甲',
    business_date: '2026-12-16',
  }
  expect(stockPaperIssue([saved], draft)).toContain('已登记')
  expect(stockPaperIssue([saved], { ...draft, source_line: '' })).toContain('已登记')
  expect(stockPaperIssue([saved], { ...draft, counterparty: '包装乙' })).toBe('')
  expect(stockPaperIssue([saved], { ...draft, source_line: '02' })).toBe('')
})

it('不良纸单在无原发与包装签后都查重，按真实交接方区分并保留跨批实发', () => {
  const sent = { ...row('PACK_SEND', { counterparty: '包装甲' }), id: 'SEND' }
  const saved = row('DEFECT_RETURN', { counterparty: '包装甲', original_id: '' })
  const linked = row('DEFECT_RETURN', { counterparty: '包装甲', original_id: sent.id })
  const draft = {
    kind: 'DEFECT_RETURN',
    source_no: 'rk-012',
    source_line: '０１',
    counterparty: '包装甲',
    business_date: '2026-12-16',
  }
  expect(stockPaperIssue([saved, sent], { ...draft, original_id: sent.id, counterparty: '录入时未选择' })).toContain(
    '已登记',
  )
  expect(stockPaperIssue([linked, sent], draft)).toContain('已登记')
  expect(stockPaperIssue([linked, sent], { ...draft, counterparty: '另一个组' })).toBe('')
  expect(stockPaperIssue([linked, sent], { ...draft, original_id: 'SECOND' })).toBe('')
})

it('同方更名、历史旧名和单位代码不产生第二张入库或不良退回', () => {
  const records = [
    { kind: 'PARTNER' as const, id: 'pk', code: 'PK001', name: '包装甲一组', aliases: ['包装甲', '包装甲组'] },
    { kind: 'PARTNER' as const, id: 'pk2', code: 'PK002', name: '包装乙组' },
  ]
  const issue = { ...row('PACK_SEND', { counterparty: '包装甲' }), id: 'SEND' }
  const linked = row('DEFECT_RETURN', { counterparty: '包装甲', original_id: 'SEND' })
  const draft = {
    kind: 'DEFECT_RETURN',
    source_no: 'RK-012',
    source_line: '01',
    counterparty: '包装甲一组',
    business_date: '2026-12-16',
  }
  const receipt = row('RECEIPT', { counterparty: '包装甲组' })
  for (const counterparty of ['PK001', 'ＰＫ ００１', '包装甲一组', '包装甲组', '包装甲']) {
    const another = row('DEFECT_RETURN', { counterparty })
    expect(stockPaperIssue([linked, issue], { ...draft, counterparty }, records)).toContain('已登记')
    expect(stockPaperIssue([another, issue], { ...draft, original_id: 'SEND' }, records)).toContain('已登记')
    expect(previousReceipt([receipt], { kind: 'RECEIPT', paper: draft.source_no, party: counterparty, records })).toBe(
      receipt,
    )
  }
  expect(
    previousReceipt([receipt], { kind: 'RECEIPT', paper: draft.source_no, party: 'PK002', records }),
  ).toBeUndefined()
  expect(stockPaperIssue([linked, issue], { ...draft, counterparty: 'PK002' }, records)).toBe('')
  expect(stockPaperIssue([linked, issue], { ...draft, original_id: 'ANOTHER' }, records)).toBe('')
})
