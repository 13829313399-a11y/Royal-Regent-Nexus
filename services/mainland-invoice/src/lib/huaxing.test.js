import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import * as XLSX from 'xlsx'
import { HXG_CUSTOMERS, HXG_NOHEAD_CUSTOMERS, HXG_PREPRINTED_TPL, HXG_TPL_SHEETS, parseHxgFeed, generateHxgFiles, hxgInvoiceTotal } from './huaxing.js'

const book = (sheets) => {
  const wb = XLSX.utils.book_new()
  for (const [name, rows] of Object.entries(sheets)) XLSX.utils.book_append_sheet(wb, XLSX.utils.aoa_to_sheet(rows), name)
  return wb
}
const header = ['出票日期', '发票号', '產品編號', '數量', '单价HK$', '金额', '预备单号', 'O/C NO', 'PO.NO']
const row = (code, qty, price, amt, ref = 'TEST-01', po = 'TEST-PO') => [46295, 'TEST-INV', code, qty, price, amt, ref, 'TEST-OC', po]
const parse = (rows) => parseHxgFeed('SEASONS.xls', book({ 出货发票: [header, ...rows] }))

describe('HuaXing source facts in the online reader', () => {
  it('retains date serials with formatted SheetJS cells', () => {
    const wb = book({ 出货发票: [header, row('ITEM1', 10, 5, 50)] })
    wb.Sheets.出货发票.A2.z = 'dd-mmm-yy'
    const parsed = parseHxgFeed('SEASONS.xls', wb)
    expect(parsed.invoices[0].date).toBe(46295)
    expect(parsed.invoices[0].ym).toBe('2026-09')
    expect(wb.Sheets.出货发票.A2.z).toBe('dd-mmm-yy')
  })
  it('preserves a zero-price standalone item and zero quantity instead of guessing one', () => {
    const parsed = parse([row('ITEM1', 10, 5, 50), row('FREEITEM', 5, 0, 0), row('ZEROQTY', 0, 20, 0)])
    expect(parsed.invoices[0].lines.map(line => [line.code, line.qty, line.price])).toEqual([
      ['ITEM1', 10, 5], ['FREEITEM', 5, 0], ['ZEROQTY', 0, 20],
    ])
  })
  it('keeps an identified zero child as a note without overwriting its priced parent', () => {
    const parsed = parse([row('W83462混装', 10, 5, 50), row('W83462-01', 0, 0, 0, 'TEST-02')])
    expect(parsed.invoices[0].lines[0]).toMatchObject({ qty: 10, price: 5, amt: 50 })
    expect(parsed.invoices[0].lines[1]).toMatchObject({ kind: 'note', code: 'W83462-01', qty: null, price: null })
    expect(hxgInvoiceTotal(parsed.invoices[0])).toBeCloseTo(48.35, 8)
  })
  it('does not apply a mixed parent relation across different purchase orders', () => {
    const parsed = parse([row('W80230混装', 10, 5, 50), row('Z28288-01-A', 10, 0, 0, 'TEST-02', 'OTHER-PO')])
    expect(parsed.invoices[0].lines).toHaveLength(2)
    expect(parsed.warnings.some(warning => warning.type === 'mixZeroDrop')).toBe(false)
  })
})

// Optional private templates stay outside this public repository. All inputs
// below are synthetic; setting this variable does not upload any source files.
const source = process.env.INVOICE_ACCEPTANCE_SOURCE
describe.skipIf(!source)('HuaXing private template generation', () => {
  it('keeps every automatic preprinted customer free of fixed headings, with complete business values', async () => {
    const templates = Object.fromEntries([...Object.keys(HXG_TPL_SHEETS), HXG_PREPRINTED_TPL].map(name =>
      [name, readFileSync(join(source, 'public/hx-tpl', name))]))
    for (const customer of HXG_NOHEAD_CUSTOMERS) {
      const variant = customer === '思信' ? 'sxstd' : HXG_CUSTOMERS[customer].variant
      const inv = { customer, variant, invNo: 'TEST0001', date: 46295, contract: 'TEST-CONTRACT-00001',
        lines: [{ code: 'TEST-ITEM-00001', qty: 2, price: 10 }], refTotal: 20 }
      const [file] = await generateHxgFiles({ invoices: [inv] }, templates, { noHead: 'auto' })
      const ws = XLSX.read(file.buffer).Sheets.TEST0001
      const texts = Object.entries(ws).filter(([key, cell]) => !key.startsWith('!') && cell.t === 's').map(([, cell]) => cell.v).join('\n')
      expect(texts, customer).not.toMatch(/S\/N|INVOICE|DATE:|ROYAL REGENT|CONRY LIMITED|华兴玩具|合约号码|发票号码|货品名称|DESCRIPTION OF GOODS|QUANTITY|UNIT PRICE|AMOUNT|CTN NO/i)
      expect(ws.J7.v).toBe(inv.contract)
      expect(ws.J9.v).toBe(inv.invNo)
      expect(ws.J13.v).toBe(inv.date)
      expect(ws.E22.v).toBe(inv.lines[0].code)
      expect(ws.K46.v).toBeCloseTo(hxgInvoiceTotal(inv), 8)
    }
  })
  it('splits long invoices while preserving invoice number and totaling only the final page', async () => {
    const template = readFileSync(join(source, 'public/hx-tpl', HXG_PREPRINTED_TPL))
    const inv = { customer: '思信', variant: 'sxstd', invNo: 'TEST25', date: 46295, contract: 'TEST-OC',
      lines: [...Array.from({ length: 24 }, (_, i) => ({ code: `ITEM${i + 1}`, qty: 2, price: 10 })),
        { code: '附属说明', kind: 'note', qty: null, price: null }], refTotal: 480 }
    const [file] = await generateHxgFiles({ invoices: [inv] }, { [HXG_PREPRINTED_TPL]: template }, { noHead: true })
    const wb = XLSX.read(file.buffer)
    expect(wb.SheetNames).toEqual(['TEST25', 'TEST25-1'])
    expect(wb.Sheets.TEST25.J9.v).toBe('TEST25')
    expect(wb.Sheets['TEST25-1'].J9.v).toBe('TEST25')
    expect(wb.Sheets.TEST25.K46?.v).toBeUndefined()
    expect(wb.Sheets['TEST25-1'].F22?.v).toBeUndefined()
    expect(wb.Sheets['TEST25-1'].K46.v).toBeCloseTo(464.16, 8)
  })
})
