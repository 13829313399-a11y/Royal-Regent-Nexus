import { readFileSync, writeFileSync, mkdirSync } from 'node:fs'
import { expect, it } from 'vitest'
import * as XLSX from 'xlsx'
import JSZip from 'jszip'
import { DOMParser } from '@xmldom/xmldom'
import { buildCustomsWorkbook } from './customsExport'

it.each([1, 2, 3])('印尼发票仅保留实际的 %i 份单据，没有空抬头或尾部边框', async count => {
  const buffer = (file: string) => Uint8Array.from(readFileSync(new URL(`../../public/${file}`, import.meta.url))).buffer
  const items = Array.from({ length: count * 4 }, (_, i) => ({ material_id: i + 1, qty: 2, kg: 2,
    price: 3, currency: 'US$', bl_head: 'PT. ROYAL REGENT MANUFACTURING',
    contract_no: `YN-C-${Math.floor(i / 4)}`, invoice_no: `YN-I-${Math.floor(i / 4)}` }))
  const blob = await buildCustomsWorkbook({ templateBuffer: buffer('template-customs-rrm.xlsx'),
    indonesiaTemplateBuffer: buffer('template-customs.xlsx'), items,
    materials: new Map(items.map(item => [item.material_id, { id: item.material_id, name_zh: `Synthetic ${item.material_id}`, unit_kg: 'PCE', net_per_pc: 1 }])),
    images: new Map(), productHs: new Map(), form: { customer: 'RRM', containerNo: 'SYN-INVOICE' } })
  const bytes = await blob.arrayBuffer(), book = XLSX.read(bytes, { type: 'array' }), sheet = book.Sheets['印尼发票']
  if (process.env.RR_INVOICE_QA_DIR) {
    mkdirSync(process.env.RR_INVOICE_QA_DIR, { recursive: true }); writeFileSync(`${process.env.RR_INVOICE_QA_DIR}/${count}.xlsx`, new Uint8Array(bytes))
  }
  const cells = Object.entries(sheet).filter(([a]) => !a.startsWith('!'))
  expect(cells.filter(([, c]) => /COMMERCIAL INVOICE/.test(String(c.v)))).toHaveLength(count)
  const words = cells.filter(([, c]) => /总值大写/.test(String(c.v))).map(([a]) => XLSX.utils.decode_cell(a).r + 1)
  expect(words).toHaveLength(count)
  const last = Math.max(...words)
  expect(cells.filter(([a]) => XLSX.utils.decode_cell(a).r + 1 > last)).toEqual([])
  expect((sheet['!merges'] || []).every(m => m.e.r < last)).toBe(true)
  expect(XLSX.utils.decode_range(sheet['!ref']!).e.r + 1).toBe(last)
  const serials = cells.filter(([a, c]) => /^A\d+$/.test(a) && typeof c.v === 'number').map(([, c]) => c.v)
  expect(serials).toEqual(items.map((_, i) => i + 1))
  expect(cells.filter(([a, c]) => /^I\d+$/.test(a) && /^SUM\(J\d+:J\d+\)$/.test(c.f || ''))).toHaveLength(count)
  expect(items.reduce((sum, _, i) => sum + Number(book.Sheets['SYN-INVOICE'][`AP${i + 4}`].v), 0)).toBe(count * 24)
  const zip = await JSZip.loadAsync(bytes)
  expect(await zip.file('xl/workbook.xml')!.async('string')).not.toContain('·续')
  expect(book.Workbook?.Names?.find(n => n.Name === '_xlnm.Print_Area' && n.Sheet === book.SheetNames.indexOf('印尼发票'))?.Ref)
    .toBe(`'印尼发票'!$A$1:$J$${last}`)
  const ns = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
  const parse = (text: string) => new DOMParser().parseFromString(text, 'application/xml')
  const styles = parse(await zip.file('xl/styles.xml')!.async('string'))
  const xfs = styles.getElementsByTagNameNS(ns, 'cellXfs')[0].getElementsByTagNameNS(ns, 'xf')
  const borders = styles.getElementsByTagNameNS(ns, 'borders')[0].getElementsByTagNameNS(ns, 'border')
  for (const path of Object.keys(zip.files).filter(path => /worksheets\/sheet\d+\.xml$/.test(path))) {
    const doc = parse(await zip.file(path)!.async('string'))
    if (!doc.documentElement?.textContent?.includes('COMMERCIAL INVOICE')) continue
    for (const col of Array.from(doc.getElementsByTagNameNS(ns, 'col'))) {
      if (!col.hasAttribute('style')) continue
      const xf = xfs[Number(col.getAttribute('style'))]
      expect(xf).toBeDefined()
      const border = borders[Number(xf.getAttribute('borderId') || 0)]
      for (const edge of ['left', 'right', 'top', 'bottom'])
        expect(border.getElementsByTagNameNS(ns, edge)[0]?.getAttribute('style') || '').toBe('')
    }
  }
}, 60000)
