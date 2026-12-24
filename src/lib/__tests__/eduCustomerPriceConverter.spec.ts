import { readFileSync, writeFileSync } from 'node:fs'
import { basename, join } from 'node:path'
import { strFromU8, strToU8, unzipSync, zipSync } from 'fflate'
import { describe, expect, it } from 'vitest'
import {
  addEduCostGroups,
  convertEduQuote,
  eduFileName,
  eduIssue,
  eduTotals,
  isEduCustomer,
  mapEduDeskQuote,
  readEduDeskRoutes,
  eduTransport,
  type EduQuote,
} from '../customerPriceConverters/edu'
import { createEduWorkbook } from '../customerPriceConverters/eduWorkbook'
import {
  parseXlsxWorkbook,
  createXlsxWorkbook,
} from '../customerPriceConverters/xlsxLite'
import { prepareP4CustomerConversion } from '../customerPriceConverters/p4CustomerAdapter'
import { parseP4InternalQuoteArtifact } from '../customerPriceConverters/p4Artifact'
import type { CustomerPricingSettings } from '../customerPriceConverters/pricingSettings'

const settings: CustomerPricingSettings = {
  factory_id: 'huaxing',
  customer_id: 'edu',
  revision: 0,
  materials: [],
  rates: { scrap_rate: 0.02, markup_rate: 0.2, small_order_multiplier: 1.03 },
  texts: {},
  updated_at: '',
  updated_by_name: '',
  snapshot_id: 'edu-test',
}
const bytes = (file: string) => Uint8Array.from(readFileSync(file)).buffer
function workbook(q: EduQuote) {
  return createEduWorkbook(
    q,
    bytes(
      'public/templates/edu-' +
        (q.supplied ? 'supplied' : 'standard') +
        '-quote.bin',
    ),
  )
}
function fixture(): EduQuote {
  return {
    pricing: settings,
    sourceFileName: 'test.xlsx',
    base: 10,
    costs: [{ bucket: 'resin', amount: 10, review: false, label: '胶料' }],
    routePrices: [12.346, 12, 11],
    prices: [12.35, 12, 11],
    fields: { item: '001 测试件', packing: '彩盒' },
    cbm: 0.05,
    date: '2026-04-07',
    supplied: false,
    confirmed: true,
  }
}
describe('华兴 EDU 客表', () => {
  it('reads the HKD cell at each MOQ and its Yantian route even when columns and tiers move', () => {
    const sheet = { name: '报价明细', cellFillIds: [], rows: [
      ['', '运输方案', '', 'YT 20 柜', 'YT 5 吨车', 'YT 40 柜'],
      ['', '报价（MOQ5K）', '', 12.014, 25, 26],
      ['', '', '', 1.54, 2, 3],
      ['', '报价（MOQ10K）', '', 41, 42, 11.909],
      ['', '报价（MOQ3K）', '', 51, 12.0401, 53],
    ] }
    const mapping = { offer_cells: { '3000': ['E5'], '5000': ['D2'], '10000': ['F4'] },
      amount_cells: { E5: 99, D2: 12.014, F4: 11.909 } }
    expect(readEduDeskRoutes(sheet, 0, mapping)).toEqual([12.0401, 12.014, 11.909])
    sheet.rows[1]![3] = ''
    expect(readEduDeskRoutes(sheet, 0, mapping)).toEqual([12.0401, 12.014, 11.909])
    sheet.rows[0]![3] = '盐田小柜'
    expect(readEduDeskRoutes(sheet, 0, mapping)).toEqual([12.0401, 12.014, 11.909])
    mapping.offer_cells['3000'] = ['F4']
    expect(() => readEduDeskRoutes(sheet, 0, mapping)).toThrow('不一致')
  })
  it('includes separately priced packaging and carton costs once, excluding markup and freight', () => {
    const q = fixture()
    const s = { name: '报价明细', cellFillIds: [], rows: [
      ['', '主倍率', '成本', 10], ['', '主倍率报价', '', 12], ['', '纸箱', '外箱', ''],
      ['', '报价（MOQ5K）', '成本', ''], ['', '包材报价', '', 9], ['', '报价（MOQ3K）', '', 21],
    ], cellFormulas: { D4: 'SUM(D3:D3)' } }
    addEduCostGroups(q, s, 1, { D3: 2, D4: 2 })
    expect(q.base).toBe(12)
    expect(eduTotals(q).packaging).toBe(2)
    expect(q.costs[1]?.sourceCell).toBe('D3')
    expect(eduIssue(q)).toBe('')
    expect(() => addEduCostGroups(fixture(), s, 1, {})).toThrow('独立倍率成本')
    expect(() => addEduCostGroups(fixture(), s, 1, { D3: 2, D4: 3 })).toThrow('不一致')
    s.cellFormulas.D4 = 'SUM(D1:D3)'
    expect(() => addEduCostGroups(fixture(), s, 1, { D3: 2, D4: 2 })).toThrow('范围异常')
  })
  it('distinguishes packaging versions on manual exports and preserves the existing handoff suffix', () => {
    const q = fixture()
    q.sourceVersion = 'A-V1'
    q.fields.units = '1/8'
    const first = eduFileName(q, false, false)
    expect(first).toContain('A-V1-装箱1x8')
    q.sourceVersion = 'B-V1'
    expect(eduFileName(q, false, false)).not.toBe(first)
    expect(eduFileName(q, true, true)).toContain('内部报价及附件')
    expect(eduFileName(q, true, true)).not.toContain('B-V1')
  })
  it('shows only the fee in the corresponding package route, with explicit zero distinct from unavailable', () => {
    const sheet = { name: '报价明细', cellFillIds: [], rows: [
      ['', '运输方案', '运输方案', '', 'YT 40 柜', 'YT 20 柜', 'YT 5 吨车'],
      ['', '运费', '运费', '', 0, '', .78],
      ['', '吊柜费', '吊柜费', '', .01, .02, .03],
      ['', '报价（MOQ3K）', '', 3, 4, 5, 6],
      ['', '报价（MOQ5K）', '', 7, 8, 9, 10],
      ['', '报价（MOQ10K）', '', 11, 12, 13, 14],
    ] }
    const cells: string[] = []
    expect(readEduDeskRoutes(sheet, 0, undefined, cells)).toEqual([6, 9, 12])
    expect(eduTransport(sheet, 0, cells, { amount_cells: { F2: .55 } })).toEqual([
      { freight: .78, lift: .03 }, { freight: .55, lift: .02 }, { freight: 0, lift: .01 },
    ])
    expect(eduTransport(sheet, 0, cells)[1]?.freight).toBeNull()
  })
  it('keeps the two original customer sheets, formulas and numeric caches', () => {
    const q = fixture()
    const sheets = parseXlsxWorkbook(Uint8Array.from(workbook(q)).buffer, {
      includeFormulas: true,
    }).sheets
    expect(sheets.map((s) => s.name)).toEqual(['BOM', '总表'])
    expect(sheets[0]?.cellFormulas?.B21).toBe('SUM(B12:B20)')
    expect(sheets[0]?.cellFormulas?.B33).toBe('总表!B14')
    expect(sheets[0]?.rows[24]?.[1]).toBeCloseTo(12.2)
    expect(sheets[1]?.rows[13]?.slice(1, 4)).toEqual(q.prices)
    expect(sheets[0]?.rows[11]?.[3]).toBeFalsy()
  })
  it('links the reviewed category and the three prices to the selected internal sheet', () => {
    const q = fixture()
    q.internalSheet = "报价'明细"
    q.routeCells = ['G41', 'F45', 'E49']
    q.costs[0] = { ...q.costs[0]!, sourceCell: 'D19', bucket: 'packaging' }
    const output = createEduWorkbook(q, bytes('public/templates/edu-standard-quote.bin'), true)
    const [bom, cover] = parseXlsxWorkbook(Uint8Array.from(output).buffer, { includeFormulas: true }).sheets
    expect(bom!.cellFormulas!.B15).toBe("'报价''明细'!D19")
    expect(bom!.cellFormulas!.B12).toBeUndefined()
    expect(cover!.cellFormulas!.B14).toBe("ROUND('报价''明细'!G41,2)")
    expect(cover!.cellFormulas!.D14).toBe("ROUND('报价''明细'!E49,2)")
  })
  it('requires assignment and reconciliation, validates factory and customer', () => {
    expect(isEduCustomer(' EDU-Science ')).toBe(true)
    expect(isEduCustomer('EDU Kids')).toBe(false)
    const q = fixture()
    q.costs[0]!.bucket = ''
    expect(eduIssue(q)).toContain('选择')
    q.costs[0]!.bucket = 'packaging'
    q.base = 11
    expect(() => workbook(q)).toThrow('不一致')
    const blank = Uint8Array.from(
      createXlsxWorkbook([{ name: 'Sheet1', rows: [['test']] }]),
    ).buffer
    expect(() =>
      convertEduQuote(blank, 'x.xlsx', {
        ...settings,
        factory_id: 'huakang-a',
      }),
    ).toThrow('厂区')
    expect(() => convertEduQuote(blank, 'x.xlsx', settings)).toThrow('配对明细')
  })
  for (const [env, priceRow] of [
    ['EDU_KEYS_SAMPLE', 36],
    ['EDU_NET_SAMPLE', 55],
  ] as const) {
    it.skipIf(!process.env[env])('reconciles paired workbook ' + env, () => {
      const path = process.env[env]!
      const data = bytes(path)
      const sheets = parseXlsxWorkbook(data, { valuesOnly: true }).sheets
      const costs = sheets.find((sheet) => sheet.name === 'BOM')!
      const details = sheets.find((sheet) => sheet.name.startsWith('F12-'))!
      const expected = [4, 6, 7].map((col) => Number(Number(details.rows[priceRow - 1]![col]).toFixed(2)))
      const base = Number(costs.rows[20]![1])
      const q = convertEduQuote(data, basename(path), settings)
      expect(eduIssue(q)).toBe('')
      expect(q.prices).toEqual(expected)
      expect(q.base).toBeCloseTo(base, 9)
      expect(
        Object.values(eduTotals(q)).reduce((a, b) => a + b, 0),
      ).toBeCloseTo(base, 9)
      expect(q.picture).toBeDefined()
      expect(!!q.supplyPicture).toBe(env === 'EDU_NET_SAMPLE')
      q.confirmed = true
      const output = workbook(q)
      if (process.env.EDU_SAMPLE_OUTPUT)
        writeFileSync(
          join(
            process.env.EDU_SAMPLE_OUTPUT,
            basename(path).split(' ')[0] + '-EDU报客.xlsx',
          ),
          output,
        )
    })
  }
  it.skipIf(!process.env.EDU_NET_SAMPLE)('retains customer-supplied material notes and pictures together', () => {
    const zip = unzipSync(new Uint8Array(bytes(process.env.EDU_NET_SAMPLE!)))
    const shared = 'xl/sharedStrings.xml'
    const note = '客供以下物料：网布、连接件'
    zip[shared] = strToU8(strFromU8(zip[shared]!).replace('客供以下物料：</', note + '</'))
    const q = convertEduQuote(Uint8Array.from(zipSync(zip)).buffer, 'net.xlsx', settings)
    expect(q.fields.supply).toBe('网布、连接件')
    expect(q.supplyPicture).toBeDefined()
    q.confirmed = true
    const [bom, cover] = parseXlsxWorkbook(Uint8Array.from(workbook(q)).buffer).sheets
    expect(bom?.rows[42]?.[1]).toBe('EDU' + note)
    expect(cover?.rows[16]?.[5]).toBe('EDU' + note)
  })
  it.skipIf(!process.env.EDU_P4_SAMPLE)(
    'receives the online direct-issue workbook and reconciles all cost rows',
    () => {
      const data = bytes(process.env.EDU_P4_SAMPLE!)
      const c = prepareP4CustomerConversion(
        data,
        'online.xlsx',
        'edu',
        { customer: 'EDU', quoteNo: 'EDU-online', quoteDate: '2026-11-30' },
        settings,
      )
      if (c.customerId !== 'edu') throw Error('Wrong converter')
      const q = c.result
      expect(q.base).toBeCloseTo(31.097785714)
      expect(q.prices).toEqual([40.36, 39.35, 38.94])
      expect(eduTotals(q).resin).toBeCloseTo(18.3855)
      q.fields.packing = '测试包装'
      expect(eduIssue(q)).toBe('')
    },
  )
  it.skipIf(!process.env.EDU_RECALCULATED_TRIAL)('projects a recalculated historical quote into the original two EDU sheets', () => {
    const data = bytes(process.env.EDU_RECALCULATED_TRIAL!)
    expect(() => convertEduQuote(data, 'old.xlsx', settings)).toThrow('交接池')
    const source = parseP4InternalQuoteArtifact(data, {}, true)
    const tabs = parseXlsxWorkbook(data, { sheetNames: ['报价明细', '采用价目表', '审批与版本'], valuesOnly: true }).sheets
    const detail = tabs.find((tab) => tab.name === '报价明细')!.rows
    const identity = tabs.find((tab) => tab.name === '采用价目表')!.rows[0]!
    const manifest = tabs.find((tab) => tab.name === '审批与版本')!.rows
    const draft = mapEduDeskQuote(data, 'old.xlsx', settings, {
      ...source, quoteNo: String(identity[1]), productName: String(identity[2]), versionLabel: String(identity[3]),
      quoteDate: String(manifest.find((r) => r?.[0] === 'issued_at')![1]).slice(0, 10),
    })
    const packing = source.sections.sales.payload.packaging_materials as { item: string }[]
    expect(draft.fields).toMatchObject({
      item: [identity[1], identity[2]].join(' '), units: detail[33]![14], packing: packing[0]!.item,
      material1: detail[8]![3], price1: String(detail[1]![5]),
      material2: detail[10]![3], price2: String(detail[1]![3]),
    })
    expect(draft.picture).toBeDefined()
    expect(eduIssue(draft)).toBe('')
    expect(draft.prices).toEqual([detail[40]![6], detail[45]![5], detail[50]![4]].map((v) => Number(Number(v).toFixed(2))))
    draft.confirmed = true
    const [bom, cover] = parseXlsxWorkbook(Uint8Array.from(workbook(draft)).buffer).sheets
    expect(bom?.rows[20]?.[1]).toBeCloseTo(Number(detail[37]![3]), 9)
    expect(cover?.rows[13]?.slice(1, 4)).toEqual(draft.prices)
  })
  it.skipIf(!process.env.EDU_P4_MAPPED_SAMPLE)('uploads a newly issued EDU P4 with its own identity and route coordinates', () => {
    const q = convertEduQuote(bytes(process.env.EDU_P4_MAPPED_SAMPLE!), 'new.xlsx', settings)
    expect(q.prices).toEqual([40.36, 39.35, 38.94])
    expect(q.fields.item).toContain('华兴 EDU')
    expect(q.date).toMatch(/^\d{4}-\d{2}-\d{2}$/)
  })
})
