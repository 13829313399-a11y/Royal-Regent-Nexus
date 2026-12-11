import { describe, expect, it } from 'vitest'
import * as XLSX from 'xlsx'
import JSZip from 'jszip'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { generateHddFiles, hddInvoiceTotal, parseHddRecords } from './huadeng.js'
import { generateHddLedger } from './hddLedger.js'
import { mergeHddInvoiceFiles } from './hddPrintOrder.js'

const date = (Date.UTC(2026, 8, 1) - Date.UTC(1899, 11, 30)) / 86400000
function template(names = ['Template']) {
  const wb = XLSX.utils.book_new()
  for (const name of names) {
    const ws = XLSX.utils.aoa_to_sheet(Array.from({ length: 46 }, () => Array(16).fill('')))
    ws['!cols'] = Array.from({ length: 16 }, () => ({ wch: 12 }))
    ws['!margins'] = { left: 0.25, right: 0.25, top: 0.5, bottom: 0.5, header: 0.2, footer: 0.2 }
    XLSX.utils.book_append_sheet(wb, ws, name)
  }
  return XLSX.write(wb, { type: 'array', bookType: 'xlsx' })
}
const invoice = (invNo = 'TEST001', customer = 'JAKKS', count = 1, extra = {}) => ({
  invNo, customer, family: '国际', currency: 'USD', kind: 'goods', date, ym: '2026-09',
  rate: 0.967, ratio: 1, sn: 'PO-000001', row: 3, sheet: customer,
  lines: Array.from({ length: count }, (_, index) => ({ code: `SKU${index}`, text: `SKU${index}`, qty: 2, price: 10, amount: 20 })),
  ...extra,
})
const generate = invoices => generateHddFiles({ invoices, warnings: [] }, {
  '国际USD货款': template(), '国际USD货款PT': template(),
})
const xmlSheet = async (buffer, index = 1) => {
  const zip = await JSZip.loadAsync(buffer)
  const workbook = await zip.file('xl/workbook.xml').async('string')
  const sheet = [...workbook.matchAll(/<sheet\b([^>]+)\/>/g)][index - 1][1]
  const id = sheet.match(/r:id="([^"]+)"/)[1]
  const relationships = await zip.file('xl/_rels/workbook.xml.rels').async('string')
  const relation = [...relationships.matchAll(/<Relationship\b([^>]+)\/>/g)].find(match => match[1].includes(`Id="${id}"`))[1]
  const target = relation.match(/Target="([^"]+)"/)[1]
  return zip.file(target.startsWith('/') ? target.slice(1) : `xl/${target}`).async('string')
}

it('keeps formatted Excel dates numeric, leading zeros and continuation rows while parsing', () => {
  const wb = XLSX.utils.book_new()
  const ws = XLSX.utils.aoa_to_sheet([
    ['客名:Test customer', null, null, '货款', '华登制品国际有限公司'],
    ['发票日期', '发票NO', '合约编号', '货号', '数量', '单价', '项目金额', '应收金额'],
    [date, '000123', 'PO-000001', '000456', 2, 10, 20, 20],
    [null, null, null, '000457', 0, 0, 0, 0],
  ])
  ws.A3.z = 'dd-mmm-yy'
  XLSX.utils.book_append_sheet(wb, ws, 'JAKKS')
  const parsed = parseHddRecords(wb)
  expect(parsed.invoices).toHaveLength(1)
  expect(parsed.invoices[0]).toMatchObject({ invNo: '000123', date, ym: '2026-09', sn: 'PO-000001' })
  expect(parsed.invoices[0].lines.map(line => line.code)).toEqual(['000456', '000457'])
  expect(hddInvoiceTotal(parsed.invoices[0])).toBeCloseTo(19.34)
  expect(ws.A3.z).toBe('dd-mmm-yy')
})

it('keeps one invoice number across three continuation sheets, blank detail rows and one final total', async () => {
  const [file] = await generate([invoice('TEST001', 'JAKKS', 20)])
  const wb = XLSX.read(file.buffer)
  expect(wb.SheetNames).toEqual(['TEST001', 'TEST001-1', 'TEST001-2'])
  expect(file.invoices.map(item => item.ledgerTotal)).toEqual([null, null, expect.closeTo(386.8, 5)])
  expect(wb.Sheets.TEST001.D19.v).toBe('SKU0')
  expect(wb.Sheets.TEST001.D20?.v ?? '').toBe('')
  expect(wb.Sheets.TEST001.D21.v).toBe('SKU1')
  for (let index = 0; index < 3; index++) {
    expect(wb.Sheets[wb.SheetNames[index]].I9.v).toBe('TEST001')
    const xml = await xmlSheet(file.buffer, index + 1)
    expect(xml).toContain('<tabColor rgb="FF1F77B4"/>')
    expect(xml).toContain('fitToWidth="1" fitToHeight="1"')
    expect(xml).not.toContain('/ showGridLines')
  }
  expect(wb.Sheets['TEST001-2'].I45.v).toBeCloseTo(386.8)
  expect(wb.Sheets['TEST001-2'].I45.f).toContain("'TEST001-1'!I36")
  expect(wb.Sheets.TEST001.I45?.v ?? '').toBe('')
})

it('merges customer groups in invoice order and preserves continuation formula ownership for duplicate numbers', async () => {
  const files = await generate([
    invoice('100', 'Goliath', 12), invoice('100', 'JAKKS', 12), invoice('2', 'JAKKS', 1),
  ])
  const merged = await mergeHddInvoiceFiles(files)
  const wb = XLSX.read(merged.buffer)
  expect(wb.SheetNames[0]).toBe('2')
  expect(wb.SheetNames.slice(1, 3)).toEqual(['100-JAKKS', '100-1-JAKKS'])
  expect(wb.SheetNames).toHaveLength(5)
  expect(new Set(wb.SheetNames.map(name => name.toLowerCase())).size).toBe(5)
  const goliathFirst = wb.SheetNames[3], goliathLast = wb.SheetNames[4]
  expect(wb.Sheets[goliathLast].I45.f).toContain(`'${goliathFirst}'!I39`)
  expect(wb.Sheets[goliathLast].I45.v).toBeCloseTo(232.08)
  expect(await xmlSheet(merged.buffer, 4)).toContain('<tabColor rgb="FFE377C2"/>')
})

it('groups customers together and breaks a ledger after 46 invoice rows without duplicating totals', async () => {
  const invoices = Array.from({ length: 47 }, (_, index) => invoice(String(index + 1), 'JAKKS', 1, { row: index + 3 }))
  invoices.splice(2, 0, invoice('900', 'Goliath', 1, { row: 100 }))
  const output = await generateHddLedger({ parsed: { invoices, warnings: [] }, tplBuffer: template(['国际', '华登(制品)', '华登远东']) })
  expect(output.invoiceCount).toBe(48)
  expect(output.sheets[0].pageCount).toBe(2)
  const wb = XLSX.read(output.buffer), ws = wb.Sheets['国际']
  const rows = XLSX.utils.sheet_to_json(ws, { header: 1, defval: null, raw: true })
  const details = rows.filter(row => row[1] === 'JAKKS' || row[1] === 'Goliath')
  expect(details).toHaveLength(48)
  expect(details.slice(0, 47).every(row => row[1] === 'JAKKS')).toBe(true)
  expect(details[47][1]).toBe('Goliath')
  expect(details.filter(row => row[8] === 1)).toHaveLength(2)
  const xml = await xmlSheet(output.buffer)
  expect(xml).toContain('<brk id="49"')
  expect(xml).toContain('fitToHeight="0"')
  expect(xml).not.toContain('tabColor')
  expect(output.sheets[0].months[0].usd).toBeCloseTo(48 * 19.34)
})

it('refuses a monthly ledger when source dates are missing instead of assigning a month', async () => {
  await expect(generateHddLedger({ parsed: { invoices: [invoice('1', 'JAKKS', 1, { date: null, ym: null })] }, tplBuffer: template() }))
    .rejects.toThrow('缺少有效日期')
})

// Private templates remain outside the repository; no original data is copied into Git.
const source = process.env.INVOICE_ACCEPTANCE_SOURCE
const layouts = [
  ['国际USD货款', 'JAKKS', '国际', 'goods'], ['国际USD货款PT', 'Goliath', '国际', 'goods'],
  ['国际USD其它款', 'JAKKS', '国际', 'other'], ['国际USD模款', 'JAKKS', '国际', 'mold'],
  ['制品USD货款', 'Casdon', '制品', 'goods'], ['制品USD模款', 'Casdon', '制品', 'mold'], ['制品USD其它款', 'Casdon', '制品', 'other'],
  ['制品HKD货款', '仙霸', '制品', 'goods'], ['制品HKD模款', '仙霸', '制品', 'mold'], ['制品HKD其它款', '仙霸', '制品', 'other'],
  ['远东USD货款', 'SPIN', '远东', 'goods'], ['远东USD模款', 'SPIN', '远东', 'mold'], ['远东USD其它款', 'SPIN', '远东', 'other'],
]
describe.skipIf(!source)('private template fidelity with synthetic invoice data', () => {
  it.each(layouts)('%s keeps every detail line, original invoice identity and total across pages', async (name, customer, family, kind) => {
    const tpl = readFileSync(join(source, 'public', 'hd-tpl', `华登-${name}.xlsx`))
    const inv = invoice('TEST-0000123456789', customer, 25, { family, kind, sn: 'LONG-PO-REFERENCE-0000123456789', moldNet: 250 })
    if (kind === 'mold') inv.lines = inv.lines.map(line => ({ ...line, full: 20, inst: 10, stage: '模款首期50%' }))
    const [file] = await generateHddFiles({ invoices: [inv] }, { [name]: tpl })
    const wb = XLSX.read(file.buffer)
    expect(file.sheetCount).toBeGreaterThan(1)
    expect(file.invoices.flatMap(page => page.lines)).toHaveLength(25)
    for (const sheet of Object.values(wb.Sheets)) {
      expect(sheet.I9.v).toBe(inv.invNo)
      expect(sheet.I7.v).toBe(inv.sn)
    }
    expect(wb.Sheets[wb.SheetNames.at(-1)].I45.v).toBeCloseTo(kind === 'mold' ? 250 : 483.5)
  })
})
