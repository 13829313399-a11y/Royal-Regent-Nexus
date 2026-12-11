import { describe, expect, it } from 'vitest'
import * as XLSX from 'xlsx'
import { computeHkbLedgerFills, fillHkbLedgerWorkbook, scanLedgerMonths } from './hkbLedger.js'
import { invoiceRows } from './invoiceRows.js'

const sheet = '华登（贸易）'
const date = 46300
const row = (no, usd, rightDate, rightNo, rightUsd, cust = 'JP') =>
  [date, cust, no, usd, usd * 7.75, null, null, null, rightDate, rightNo, rightUsd, null, null, null]
const generated = (invNo, total, extra) =>
  ({ invNo, sheet: 'JP', label: 'JP贸易', ledgerTotal: total, ledgerHasDeduct: false, date, ...extra })
function ledger(...rows) {
  const wb = XLSX.utils.book_new()
  const ws = XLSX.utils.aoa_to_sheet([['2026年10月份'], ...rows, ['2026年11月份']])
  rows.forEach((_, index) => {
    const num = index + 2
    ws['L' + num] = { t: 'n', v: 0, f: `+K${num}*7.75`, z: '#,##0.00' }
    ws['N' + num] = { t: 'n', v: 0, f: `E${num}*0.967-L${num}` }
  })
  XLSX.utils.book_append_sheet(wb, ws, sheet)
  return wb
}

describe('Huakang B right side completeness', () => {
  it('fills empty USD for numeric tickets without changing existing ID/date or valid zero', () => {
    const wb = ledger(row(90123, 100, date, 90123), row('DN77', 5, date, 'DN77', 0),
      row('00123', 100, date, '00123'), row('MOLD1', 45, date, 'MOLD1', undefined, '英特'))
    const ws = wb.Sheets[sheet]
    ws.I2.z = 'yyyy/mm/dd'
    const result = computeHkbLedgerFills([{ invoices: [
      generated('90123', 96.7), generated('DN77', 4.84),
      generated('123', 96.7),
      generated('MOLD1', 45, { label: 'INDEX', kind: 'intl_mold' }),
    ] }], wb, new Set([10]))
    expect(scanLedgerMonths(wb, { withInvoices: true })).toEqual([10])
    expect(result.stat[sheet]).toMatchObject({ gen: 2, repaired: 2, kept: 1, skip: 1 })
    expect(result.reviewRows.map(({ invoiceNo, status }) => [invoiceNo, status])).toEqual([
      ['90123', 'repaired'], ['DN77', 'kept'], ['00123', 'blocked'], ['MOLD1', 'repaired'],
    ])
    fillHkbLedgerWorkbook(wb, result.fills)
    const saved = XLSX.read(XLSX.write(wb, { type: 'array', bookType: 'xlsx' })).Sheets[sheet]
    expect(invoiceRows(saved)[1].slice(8, 12)).toEqual([date, 90123, 96.7, 96.7 * 7.75])
    expect(saved.L2.f).toBe('+K2*7.75')
    expect(saved.N2.f).toBe('E2*0.967-L2')
    expect(saved.K3.v).toBe(0)
    expect(saved.K4).toBeUndefined()
    expect(saved.K5.v).toBe(45)
    expect(saved.N5.f).toBe('E5-L5')
  })

  it('reports a prefix candidate but keeps the original number and amount only after fallback selection', () => {
    const wb = ledger(row('CN51', -5.47))
    const files = [{ invoices: [generated('DN51', -5.29)] }]
    const blocked = computeHkbLedgerFills(files, wb)
    expect(blocked.fills).toEqual([])
    expect(blocked.reviewRows[0]).toMatchObject({ invoiceNo: 'CN51', status: 'blocked', reason: expect.stringContaining('DN51') })
    const allowed = computeHkbLedgerFills(files, wb, null, { allowLeftFallback: true })
    expect(allowed.fills[0]).toMatchObject({ J: 'CN51', K: -5.47, nF: 'full' })
    expect(allowed.reviewRows[0]).toMatchObject({ status: 'fallback', needsReview: true })
    // Older empty forms sometimes have a used range only through column K.
    wb.Sheets[sheet]['!ref'] = 'A1:K3'
    delete wb.Sheets[sheet].N2
    fillHkbLedgerWorkbook(wb, allowed.fills)
    const saved = XLSX.read(XLSX.write(wb, { type: 'array', bookType: 'xlsx' })).Sheets[sheet]
    expect(saved.N2.f).toBe('E2-L2')
  })

  it('protects unrelated existing numbers, keeps manual amount, and skips source dates outside the month', () => {
    const wb = ledger(row('DN1', 100, date, 'DN99'), row('DN2', 100, date, null, 83), row('DN3', 100))
    const files = [{ invoices: [generated('DN1', 96.7), generated('DN2', 96.7), generated('DN3', 96.7, { date: date - 120 })] }]
    const result = computeHkbLedgerFills(files, wb)
    expect(result.crossMonth).toHaveLength(1)
    expect(result.reviewRows.map(r => r.status)).toEqual(['blocked', 'repaired', 'blocked'])
    expect(result.reviewRows[1].reason).toContain('已有 USD 金额与本次计算')
    expect(result.fills[0].write).toMatchObject({ I: false, J: true, K: false, N: false })
    const before = structuredClone(wb.Sheets[sheet].N3)
    fillHkbLedgerWorkbook(wb, result.fills)
    expect(wb.Sheets[sheet].K3.v).toBe(83)
    expect(wb.Sheets[sheet].N3).toEqual(before)
    expect(wb.Sheets[sheet].J2.v).toBe('DN99')
  })

  it('preserves a formula with an empty result unless overwrite is selected', () => {
    const wb = ledger(row('DN4', 100, date, 'DN4'))
    wb.Sheets[sheet].K2 = { t: 's', v: '', f: 'IF(A2=0,0,"")' }
    const files = [{ invoices: [generated('DN4', 96.7)] }]
    const skipped = computeHkbLedgerFills(files, wb)
    expect(skipped.reviewRows[0].status).toBe('blocked')
    expect(skipped.fills).toEqual([])
    const overwrite = computeHkbLedgerFills(files, wb, null, { overwrite: true })
    expect(overwrite.fills[0].write.K).toBe(true)
  })

  it('uses the final continuation total without guessing between same-date duplicate tickets', () => {
    const wb = ledger(row('90125', 100), row('90126', 100))
    const files = [{ invoices: [
      generated('90125', null, { pageCnt: 2, pageNo: 0 }),
      generated('90125', 96.7, { pageCnt: 2, pageNo: 1 }),
      generated('90126', 96.7), generated('90126', 95),
    ] }]
    const result = computeHkbLedgerFills(files, wb)
    expect(result.fills.map(fill => fill.J)).toEqual(['90125'])
    expect(result.reviewRows[1]).toMatchObject({ status: 'blocked', reason: expect.stringContaining('同号') })
  })
})
