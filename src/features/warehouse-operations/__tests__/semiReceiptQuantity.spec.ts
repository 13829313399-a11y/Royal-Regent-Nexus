import { describe, it, expect } from 'vitest'
import { receiptDifference, receiptMicros, receiptText, packInspection } from '../semiReceiptQuantity'
describe('receipt quantities', () => {
  it('uses exact numerical equality and signed difference', () => {
    expect(receiptDifference('200', '200.0')).toBe(0n)
    expect(receiptText(receiptDifference('200', '198')!)).toBe('-2')
    expect(receiptText(receiptDifference('1.000001', '1.000002')!)).toBe('0.000001')
    expect(receiptText(receiptDifference('999999999999.999999', '999999999999.999998')!)).toBe('-0.000001')
  })
  it('blocks incomplete packs and unconfirmed mismatch and clears after correction', () => {
    expect(packInspection([], '2.0', false).blocking).toBe(false)
    expect(packInspection([{ kind: 'BOX', count: '1', per_pack: '' }], '2.0', false).blocking).toBe(true)
    expect(packInspection([{ kind: 'BOX', count: '1', per_pack: '3' }], '2.0', false).blocking).toBe(true)
    expect(packInspection([{ kind: 'BOX', count: '1', per_pack: '3' }], '2.0', true).blocking).toBe(false)
    expect(packInspection([{ kind: 'BOX', count: '2', per_pack: '1' }], '2.0', false).status).toBe('包装合计相符')
  })
  it('distinguishes empty, invalid, zero and valid numbers', () => {
    for (const raw of ['', 'abc', '1.0000001', '-1', 'Infinity', '1000000000000'])
      expect(receiptMicros(raw, true)).toBeUndefined()
    expect(receiptMicros('0', false)).toBeUndefined()
    expect(receiptMicros('0', true)).toBe(0n)
    expect(receiptMicros('2e2', false)).toBe(200000000n)
  })
})
