import { describe, expect, it } from 'vitest'
import * as XLSX from 'xlsx'
import { computeHkdLedgerFills, fillHkdLedgerWorkbook, scanHkdLedgerMonths } from './hkdLedger.js'

const date = Date.UTC(2026, 9, 5) / 86400000 + 25569
const name = '台账'
const invoice = (invNo, fields = {}) => ({
  invNo, date, ym: '2026-10', customer: 'ZURU',
  lines: [{ kind: 'goods', qty: 1, price: 100 }], ...fields,
})
const row = (no, right = []) => [date, '客户', no, 100, 775, '左侧备注', null, null, ...right]

function workbook(rows) {
  const book = XLSX.utils.book_new()
  const headings = ['日期', '客名', '發票 NO.', '金额 USD', '实收 HK$', '备注', null, null, '日期', '发 票 NO：', '金额 USD']
  const sheet = XLSX.utils.aoa_to_sheet([['华康D 2026年10月份'], headings, ...rows])
  XLSX.utils.book_append_sheet(book, sheet, name)
  return { book, sheet }
}

describe('华康D台账补齐及核对', () => {
  it('补齐只有票号的行，保留原备注并刷新右侧金额与对账公式', () => {
    const { book, sheet } = workbook([row(10001, [date, 10001, null, 0, '原备注', 749.425])])
    sheet.L3.f = '+K3*7.75'
    sheet.N3.f = 'E3*0.967-L3'
    const result = computeHkdLedgerFills({ invoices: [invoice('10001')] }, book)
    expect(result.stat[name]).toMatchObject({ gen: 1, repaired: 1, kept: 0 })
    expect(result.reviewRows).toMatchObject([{ row: 3, invoiceNo: '10001', status: 'repaired', amount: 96.7, total: 96.7 }])
    fillHkdLedgerWorkbook(book, result.fills)
    const saved = XLSX.read(XLSX.write(book, { bookType: 'xlsx', type: 'array' })).Sheets[name]
    expect(saved.K3.v).toBe(96.7)
    expect(saved.L3.v).toBeCloseTo(749.425)
    expect(saved.L3.f).toMatch(/^\+?K3\*7\.75$/)
    expect(saved.N3.f).toBe('E3*0.967-L3')
    expect(saved.N3.v).toBeCloseTo(0, 10)
    expect(saved.J3).toMatchObject({ v: 10001, t: 'n' })
    expect(saved.M3.v).toBe('原备注')
  })

  it('保留金额为零的完整行，只补已有原额行的空票号，保持原对账公式', () => {
    const { book, sheet } = workbook([row('TEST-ZERO', [date, 'TEST-ZERO', 0]), row('TEST-PART', [date, null, 77, 596.75, '保留', 178.25])])
    sheet.N4.f = 'E4-L4'
    const result = computeHkdLedgerFills({ invoices: [invoice('TEST-PART')] }, book)
    expect(result.stat[name]).toMatchObject({ gen: 1, repaired: 1, kept: 1 })
    expect(result.reviewRows).toMatchObject([
      { invoiceNo: 'TEST-ZERO', status: 'kept', amount: 0 },
      { invoiceNo: 'TEST-PART', status: 'repaired', amount: 77, needsReview: true },
    ])
    fillHkdLedgerWorkbook(book, result.fills)
    expect(sheet.K3.v).toBe(0)
    expect(sheet.J4.v).toBe('TEST-PART')
    expect(sheet.K4.v).toBe(77)
    expect(sheet.N4).toMatchObject({ v: 178.25, f: 'E4-L4' })
  })

  it('列出无法匹配、票号冲突和无效金额，只有勾选才按左侧原额回填', () => {
    const { book } = workbook([
      row('TEST-MISSING', [date, 'TEST-MISSING']),
      row('TEST-CONFLICT', [date, 'TEST-OTHER']),
      row('TEST-INVALID', [null, 'TEST-INVALID', '待核']),
    ])
    const parsed = { invoices: [invoice('TEST-INVALID')] }
    const blocked = computeHkdLedgerFills(parsed, book)
    expect(blocked.fills).toHaveLength(0)
    expect(blocked.reviewRows).toMatchObject([
      { invoiceNo: 'TEST-MISSING', status: 'blocked', leftUsd: 100 },
      { invoiceNo: 'TEST-CONFLICT', status: 'blocked' },
      { invoiceNo: 'TEST-INVALID', status: 'blocked' },
    ])
    const enabled = computeHkdLedgerFills(parsed, book, null, { allowLeftFallback: true })
    expect(enabled.fills).toMatchObject([{ row: 3, J: 'TEST-MISSING', K: 100, nF: 'full' }])
    expect(enabled.reviewRows[0]).toMatchObject({ status: 'fallback', needsReview: true })
  })

  it('延续思信印尼折率、模款原额和订金票总额', () => {
    const { book } = workbook([row('TEST-INDO'), row('TEST-MOLD'), row('TEST-DEP')])
    const result = computeHkdLedgerFills({ invoices: [
      invoice('TEST-INDO', { customer: '思信(辉捷） (印尼)RRI' }),
      invoice('TEST-MOLD', { lines: [{ kind: 'mold', usd: 100 }] }),
      invoice('TEST-DEP', { depMode: 'depositOnly', lines: [{ kind: 'deposit', usd: 10 }] }),
    ] }, book)
    expect(result.fills).toMatchObject([
      { K: 98, rate: 0.98, nF: 'disc' },
      { K: 100, nF: 'full' },
      { K: 9.67, nF: 'disc' },
    ])
  })

  it('保留右侧结果为空的既有公式，列为待核对', () => {
    const { book, sheet } = workbook([row('TEST-FORMULA', [date, 'TEST-FORMULA'])])
    sheet.K3 = { t: 's', v: '', f: 'IF(1=1,"",100)' }
    sheet['!ref'] = 'A1:K3'
    const parsed = { invoices: [invoice('TEST-FORMULA')] }
    const result = computeHkdLedgerFills(parsed, book)
    expect(result.fills).toHaveLength(0)
    expect(result.reviewRows).toMatchObject([{ invoiceNo: 'TEST-FORMULA', status: 'blocked' }])
    expect(sheet.K3.f).toBe('IF(1=1,"",100)')
    const overwrite = computeHkdLedgerFills(parsed, book, null, { overwrite: true })
    expect(overwrite.fills).toMatchObject([{ K: 96.7, write: { K: true } }])
  })

  it('拒绝其他厂区与 D 混在同一双栏台账，厂区顺序不影响结果', () => {
    const { book, sheet } = workbook([row('TEST-VALID')])
    const wrongFactory = structuredClone(sheet)
    wrongFactory.A1.v = '华康A 2026年10月份'
    XLSX.utils.book_append_sheet(book, wrongFactory, '其他厂区')
    book.SheetNames.reverse()
    expect(scanHkdLedgerMonths(book).factories).toEqual(['A', 'D'])
    expect(() => computeHkdLedgerFills({ invoices: [invoice('TEST-VALID')] }, book)).toThrow('其他厂区')
  })

  it('跳过只有单侧的汇总表，并将双栏新写的 N 公式纳入实际保存范围', () => {
    const { book } = workbook([row('TEST-VALID')])
    const summary = XLSX.utils.aoa_to_sheet([['华康D 2026年12月份'], ['日期', '客户', '发票号', '金额 USD'], row('TEST-SUMMARY')])
    XLSX.utils.book_append_sheet(book, summary, '单侧汇总')
    expect(scanHkdLedgerMonths(book)).toMatchObject({ months: [10], excludedSheets: ['单侧汇总'] })
    const result = computeHkdLedgerFills({ invoices: [invoice('TEST-VALID')] }, book, null, { allowLeftFallback: true })
    expect(result.fills).toMatchObject([{ sheet: name, row: 3, K: 96.7 }])
    fillHkdLedgerWorkbook(book, result.fills)
    const saved = XLSX.read(XLSX.write(book, { bookType: 'xlsx', type: 'array' }))
    expect(saved.Sheets[name].N3.f).toBe('E3*0.967-L3')
    expect(saved.Sheets['单侧汇总'].K3).toBeUndefined()
  })
})
