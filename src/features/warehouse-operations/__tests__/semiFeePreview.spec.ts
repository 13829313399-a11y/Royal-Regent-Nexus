import { describe, it, expect } from 'vitest'
import { estimatedMinimumDifference } from '../semiFeePreview'

describe('最低费仅计算待审差额', () => {
  it('按分计算并拒绝不完整金额', () => {
    expect(estimatedMinimumDifference('30', '23.50')).toBe('6.50')
    expect(estimatedMinimumDifference('30', '16.45')).toBe('13.55')
    expect(estimatedMinimumDifference('10.01', '10.02')).toBe('0.00')
    for (const value of ['', '-1', '1e5', '30.003', '∞'])
      expect(estimatedMinimumDifference(value, '23.50')).toBeUndefined()
  })
})

import type { FeeLine, FeeStatement } from '@/api/semiFees'
import { feeRowLocked, carryOnBill, statementIssue } from '../semiFeeComparison'
describe('已签数量月和下一张适用厂方账单', () => {
  const credit = {
    id: 'pc',
    kind: 'DEDUCTION',
    business_date: '2026-08-31',
    statement_check_id: 'sep',
    amount: '-500.00',
    supplier_amount: '-500.00',
    processor_id: 'P',
    deduction_disposition: 'AGREED_UNCOLLECTED',
    carry_credit: true,
  } as FeeLine
  const bill = {
    id: 'sep',
    processor_id: 'P',
    date_from: '2026-09-01',
    date_to: '2026-09-06',
    status: 'CHECKED',
    lines: [
      { id: 'pc', business_date: '2026-08-31', status: 'MATCHED', amount: '-500.00', supplier_amount: '-500.00' },
    ],
  } as FeeStatement
  const byId = new Map([['pc', credit]])
  it('原凭证仍锁住，本期已匹配的抵扣行可提交整单确认', () => {
    expect(feeRowLocked(credit, '2026-08')).toBe(true)
    expect(carryOnBill(credit, bill.date_from, '2026-08')).toBe(true)
    expect(statementIssue(bill, byId, '2026-08')).toBe('')
    expect(statementIssue(bill, byId, '2026-09')).toContain('锁账')
    expect(statementIssue({ ...bill, date_from: '2026-08-31' }, byId, '2026-08')).toContain('锁账')
    expect(statementIssue({ ...bill, status: 'CONFIRMED' }, byId, '2026-08')).toContain('锁账')
  })
  it('不据此放开旧加工费、已收现金、无抵扣协议、已冲销或已抵扣的行', () => {
    for (const change of [
      { kind: 'NORMAL' as const },
      { reversed: true },
      { confirmed: true },
      { deduction_disposition: 'CASH_RECEIVED' },
      { deduction_disposition: 'UNKNOWN' },
      { amount: '500' },
      { amount: null },
    ]) {
      expect(carryOnBill({ ...credit, ...change }, bill.date_from, '2026-08')).toBe(false)
    }
  })
})
