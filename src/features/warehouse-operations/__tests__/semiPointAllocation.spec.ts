import { describe, expect, it } from 'vitest'
import type { WarehouseDocument } from '@/api/warehouseOperations'
import { allocationIssue, allocationsFor, filledAllocations } from '../semiPointAllocation'
import { receiptMicros } from '../semiReceiptQuantity'

const send = (id: string, balance: string, used: string, unit = '片') =>
  ({
    id,
    kind: 'PROCESS_SEND',
    business_date: '2026-12-02',
    input_pending_quantity: balance,
    consumed_quantity: used,
    data: { task_id: 'T', unit },
  }) as WarehouseDocument
const sources = [send('a', '20', '0'), send('b', '2.123456', '2', '米'), send('c', '0', '38'), send('d', '0', '0')]
const find = (id: string) => sources.find((s) => s.id === id)
const row = (send_id: string, consumed_quantity: string, output_quantity: string) => ({
  send_id,
  consumed_quantity,
  output_quantity,
})
const quantity = (value: string) => receiptMicros(value, false)!
describe('委外原单核销与产出独立计算', () => {
  it('requires a deliberate consumption and never estimates it from the output', () => {
    const partial = [row('a', '', '3'), row('b', '', '')]
    expect(filledAllocations(partial)).toEqual([row('a', '', '3')])
    expect(allocationIssue(partial, 'T', quantity('3'), find)).toContain('请填写有效')
    expect(allocationIssue([row('a', '0', '3')], 'T', quantity('3'), find)).toContain('核清')
    expect(allocationIssue([row('a', '3', '0')], 'T', quantity('3'), find)).toContain('产出分配合计')
    expect(allocationIssue([row('a', '0', '0')], 'T', quantity('3'), find)).toContain('留空')
  })
  it('only supplies zero for a single previously consumed, fully cleared source', () => {
    expect(allocationsFor([find('c')!])[0]?.consumed_quantity).toBe('0')
    expect(allocationsFor([find('d')!])[0]?.consumed_quantity).toBe('')
    expect(allocationsFor(sources).every((a) => !a.consumed_quantity)).toBe(true)
    expect(allocationIssue([row('c', '0', '7')], 'T', quantity('7'), find)).toBe('')
    expect(allocationIssue([row('d', '0', '7')], 'T', quantity('7'), find)).toContain('核清')
  })
  it('rejects wrong sources, duplicates, and consumption before dispatch', () => {
    const a = row('a', '1', '2')
    expect(allocationIssue([a, a], 'T', quantity('4'), find)).toContain('重复')
    expect(allocationIssue([a], 'T2', quantity('2'), find)).toContain('变化')
    expect(allocationIssue([a], 'T', quantity('2'), find, undefined, '2026-12-01')).toContain('发出日')
  })
  it('accumulates by original send across the entire truck and uses exact millionths', () => {
    const used = new Map<string, bigint>()
    expect(
      allocationIssue([row('a', '12', '4'), row('b', '2.123455', '1.000001')], 'T', quantity('5.000001'), find, used),
    ).toBe('')
    expect(allocationIssue([row('b', '.000002', '2')], 'T', quantity('2'), find, used)).toContain('0.000001 米')
    expect(allocationIssue([row('a', '9', '7')], 'T', quantity('7'), find, used)).toContain('8 片')
    expect(allocationIssue([row('a', '8', '7'), row('b', '0.000001', '1')], 'T', quantity('8'), find, used)).toBe('')
    expect(allocationIssue([row('a', '0', '2')], 'T', quantity('2'), find, used)).toBe('')
  })
})
