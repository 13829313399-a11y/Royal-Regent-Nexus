import { describe, it, expect } from 'vitest'
import * as XLSX from 'xlsx'
import { createQuoteWorkbook, readQuoteWorkbook, legacyProductCode } from '../src/features/quotes/quoteWorkbook'
import { readMaterialWorkbook, readEngineering } from '../src/features/products/productImport'
const dictionaries = { hs: [], translations: [], suppliers: [] }
function upload(book: XLSX.WorkBook) {
  const bytes = XLSX.write(book, { type: 'array', bookType: 'xlsx' })
  return { arrayBuffer: async () => bytes } as File
}
describe('stage two Excel contracts', () => {
  it('round-trips all nine standard quote fields and omits zero-MOQ imports', async () => {
    const row = {
      supplier: '合成供应商',
      productCode: 'SKU/3',
      matName: '盒',
      spec: '白色',
      minQty: 25,
      unitPrice: 0.1234,
      currency: 'HK$',
      quoteDate: '2026-04-30',
      notes: '单独报价',
    }
    const book = createQuoteWorkbook(XLSX, [row, { ...row, minQty: 0 }])
    expect(XLSX.utils.sheet_to_json<unknown[]>(book.Sheets['报价'], { header: 1 })[0]).toEqual([
      '供应商',
      '货号',
      '物料名',
      '规格',
      '起订量',
      '单价',
      '币种',
      '日期',
      '备注',
    ])
    expect(await readQuoteWorkbook(upload(book))).toEqual({ valid: [row], skippedNoMinQty: 1 })
    expect(legacyProductCode('人工备注 / 货号：X-1')).toBe('X-1')
  })
  it('expands horizontal tiers, recognizes formatted currencies and carries supplier down across rows', async () => {
    const book = XLSX.utils.book_new(),
      sheet = XLSX.utils.aoa_to_sheet([
        ['供应商', '物料名', '规格', '0.5K', '1K'],
        ['海岬', '标准件', 'S', 0.2, 0.15],
        ['', '附件', 'T', 1, 0],
      ])
    sheet.D2.z = '"US$"0.00'
    sheet.E2.z = '"HK$"0.00'
    XLSX.utils.book_append_sheet(book, sheet, '报价')
    const r = await readQuoteWorkbook(upload(book))
    expect(r.valid.map((q) => [q.supplier, q.matName, q.minQty, q.unitPrice, q.currency])).toEqual([
      ['海岬', '标准件', 500, 0.2, 'US$'],
      ['海岬', '标准件', 1000, 0.15, 'HK$'],
      ['海岬', '附件', 500, 1, '¥'],
    ])
  })
  it('keeps displayed material codes, raw weights, leading zeroes and manual English', async () => {
    const book = XLSX.utils.book_new(),
      sheet = XLSX.utils.aoa_to_sheet([
        ['物料编码', '中文名', '英文名', '净重/件', '用量', '单位', '报关公司'],
        [123, '测试件', 'Manual', 0.123456789, 1 / 3, 'SET', '报关甲'],
      ])
    sheet.A2.z = '000000'
    XLSX.utils.book_append_sheet(book, sheet, '物料')
    const [m] = await readMaterialWorkbook(upload(book), 'A/2', dictionaries)
    expect(m).toMatchObject({
      material_code: '000123',
      product_code: 'A/2',
      name_en: 'Manual',
      unit_kg: 'SET',
      net_per_pc: 0.123456789,
      usage_qty: 1 / 3,
      customs_company: '报关甲',
    })
    sheet.D2 = { t: 's', v: '无效重量' }
    await expect(readMaterialWorkbook(upload(book), 'A/2', dictionaries)).rejects.toThrow('不是有效数值')
  })
  it('routes engineering files through the production import with exact molding and purchased-material usage', async () => {
    const book = XLSX.utils.book_new()
    XLSX.utils.book_append_sheet(
      book,
      XLSX.utils.aoa_to_sheet([
        ['产品编号', 'A001'],
        ['类别', '物料名称', '物料编号', '用量'],
        ['五金', '材料甲', '0102', '1/2'],
      ]),
      '外购清单',
    )
    XLSX.utils.book_append_sheet(
      book,
      XLSX.utils.aoa_to_sheet([
        ['产品编号', 'A001'],
        ['工模编号', '工模名称', '物料名称', '用量', '用料名称'],
        ['M1', '测试模具', null, null, 'ABS'],
        [null, null, '零件甲', '1/4'],
      ]),
      '排模表',
    )
    const r = await readEngineering(upload(book), dictionaries)
    expect(r.code).toBe('A001')
    expect(r.materials[0]).toMatchObject({ material_code: '0102', usage_qty: 0.5 })
    expect(r.moldings[0].parts?.[0].usage).toBe(0.25)
  })
})
