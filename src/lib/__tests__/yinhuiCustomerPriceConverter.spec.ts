import type { CustomerPricingSettings } from '@/lib/customerPriceConverters/pricingSettings'
import { readFileSync, writeFileSync } from 'node:fs'
import { strFromU8, unzipSync } from 'fflate'
import { describe, expect, it } from 'vitest'
import { buildYinhuiCustomerQuoteFileName, convertYinhuiInternalQuote, convertYinhuiP4InternalQuote, isYinhuiCustomer, validateYinhuiExport, yinhuiMaterialPrice, yinhuiToolMaterialPrice, yinhuiTotals } from '@/lib/customerPriceConverters/yinhui'
import { createYinhuiCustomerQuoteWorkbook, sanitizeYinhuiTemplate, YINHUI_SHEET_NAMES } from '@/lib/customerPriceConverters/yinhuiTemplate'
import { createXlsxWorkbook, parseXlsxWorkbook, type XlsxCellInput } from '@/lib/customerPriceConverters/xlsxLite'
import { P4_SECTION_CODES, type P4InternalQuoteArtifact } from '@/lib/customerPriceConverters/p4Artifact'
import { YINHUI_PROFILES, YINHUI_MAX_ELECTRONIC_ROWS, YINHUI_MAX_MECHANICAL_ROWS, YINHUI_MAX_PACKAGING_ROWS } from '@/lib/customerPriceConverters/yinhuiProfiles'
import { createYinhuiDraft, loadYinhuiDraft, saveYinhuiDraft } from '@/lib/customerPriceConverters/yinhuiDraft'

function buffer(bytes: Uint8Array) { return bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength) as ArrayBuffer }
const template = buffer(readFileSync('public/templates/yinhui-customer-quote-template.bin'))
function legacy(options: { material?: string; internal?: number | string; category?: string; fileModel?: string } = {}) {
  const rows: XlsxCellInput[][] = []
  const row = (r: number, values: Record<number, XlsxCellInput>) => { rows[r - 1] = rows[r - 1] || []; for (const [c, value] of Object.entries(values)) rows[r - 1]![Number(c)] = value }
  row(10, { 0: '#00012 Sample Robot (Window Box) 银辉' })
  row(11, { 2: '名称', 3: '料型', 4: '料重(G)' })
  row(12, { 2: 'Body*1', 3: options.material || 'ABS', 4: 100, 11: 2 })
  row(25, { 3: '出厂价' })
  row(26, { 1: '料价', 2: '料', 3: 1, 10: '彩盒（CM）：', 11: 10, 12: 20, 13: 30 })
  row(27, { 1: '啤工', 2: '啤工', 3: 1, 10: '裝箱尺碼：', 11: 20, 12: 21, 13: 22 })
  row(28, { 1: '装配工', 2: 'Assembly', 3: 3, 4: 3.3, 10: '装箱：', 11: 4 })
  row(29, { 1: options.category || '五金', 2: '螺丝M2(2PCS)', 3: options.internal ?? 1, 4: 1.1, 10: 'MOQ:', 11: 5000 })
  row(30, { 1: '纸箱', 2: 'Outer Carton', 3: 2, 4: 2.2 })
  row(31, { 1: '装配工', 2: '成品包装', 3: 1, 4: 1.1 })
  row(32, { 1: '油漆', 2: '油漆', 3: 2, 4: 2.2 })
  row(33, { 1: '吸塑', 2: '吸塑', 3: 1 })
  row(34, { 2: '×', 3: 1.1 }); row(35, { 2: '÷', 3: 1 })
  row(38, { 1: '电池', 2: 'Battery (2PCS)', 3: 5, 6: 5.25 })
  row(39, { 1: '彩盒/内咭', 2: '彩盒', 3: 1, 6: 1.05 })
  row(40, { 2: '×', 3: 1.05 }); row(41, { 2: '÷', 3: 1 })
  row(43, { 2: '报关费用/文件费/操作费用：', 3: .1 }); row(44, { 4: 'FCL', 5: 'LCL' }); row(45, { 4: 1.2, 5: 2.3 }); row(46, { 2: '出厂价', 3: 30 })
  return buffer(createXlsxWorkbook([
    { name: '明细', rows },
    { name: 'Tool PLan', rows: [[], [], [], ['M01', 'Body', 'PART-001', options.material || 'ABS', '', 1, 1, 100, 30, 30, 2000, 2000, 100]] },
    { name: '供应商报价', rows: [['PRIVATE SUPPLIER', '采购利润', 'contact@example.invalid']] },
  ]))
}
function formulaAndStyle(bytes: ArrayBuffer) {
  const zip = unzipSync(new Uint8Array(bytes))
  return YINHUI_SHEET_NAMES.map((_, i) => {
    const doc = new DOMParser().parseFromString(strFromU8(zip[`xl/worksheets/sheet${i + 1}.xml`]!), 'application/xml')
    const formula = Array.from(doc.getElementsByTagName('c')).filter(c => c.getElementsByTagName('f').length && !(i === 0 && /^(?:J32|[IJK](?:33|35|37))$/.test(c.getAttribute('r') || ''))).map(c => [c.getAttribute('r'), new XMLSerializer().serializeToString(c.getElementsByTagName('f')[0]!)])
    const style = Array.from(doc.getElementsByTagName('c')).filter(c => !(i === 0 && /^(?:[HJ]33|[A-Z]+37)$/.test(c.getAttribute('r') || ''))).map(c => [c.getAttribute('r'), c.getAttribute('s')])
    const geometry = ['cols', 'mergeCells', 'pageMargins', 'pageSetup'].map(name => doc.getElementsByTagName(name)[0]?.outerHTML)
    const heights = Array.from(doc.getElementsByTagName('row')).filter(r => !(i === 0 && r.getAttribute('r') === '37')).map(r => [r.getAttribute('r'), r.getAttribute('ht'), r.getAttribute('customHeight')])
    return { formula, style, geometry, heights }
  })
}
function expectRmbStyleExtension(output: ArrayBuffer, original: ArrayBuffer) {
  const read = (bytes: ArrayBuffer) => new DOMParser().parseFromString(strFromU8(unzipSync(new Uint8Array(bytes))['xl/styles.xml']!), 'application/xml')
  const before = read(original); const after = read(output)
  for (const tag of ['fonts', 'fills', 'borders', 'cellStyleXfs', 'cellStyles']) expect(after.getElementsByTagName(tag)[0]?.outerHTML).toEqual(before.getElementsByTagName(tag)[0]?.outerHTML)
  for (const tag of ['numFmts', 'cellXfs']) {
    const oldItems = Array.from(before.getElementsByTagName(tag)[0]?.children || [])
    const newItems = Array.from(after.getElementsByTagName(tag)[0]?.children || [])
    expect(newItems).toHaveLength(oldItems.length + 1)
    expect(newItems.slice(0, -1).map(n => n.outerHTML)).toEqual(oldItems.map(n => n.outerHTML))
  }
  expect(Array.from(after.getElementsByTagName('numFmt')).at(-1)?.getAttribute('formatCode')).toBe('"RMB "#,##0.000')
}
function changedLegacy(change: (sheets: ReturnType<typeof parseXlsxWorkbook>['sheets']) => void) {
  const parsed = parseXlsxWorkbook(legacy())
  change(parsed.sheets)
  return buffer(createXlsxWorkbook(parsed.sheets))
}
function p4(): P4InternalQuoteArtifact {
  const sections = Object.fromEntries<P4InternalQuoteArtifact['sections']['engineering']>(P4_SECTION_CODES.map(code => [code, {code,name:code,status:'approved',revision:1,calculationStatus:'valid',dependencyStatus:'current',calculationHash:'hash',isRequired:true,payload:{},calculation:{line_breakdown:[],totals:{total_hkd:0}}}])) as P4InternalQuoteArtifact['sections']
  sections.sales.payload = { shipping: { markup_x:1.1,misc_ratio:0 }, cartons:[{length_in:10,width_in:10,height_in:10,qty_per_carton:4}],color_box_size_cm:{length:10,width:10,height:10} }
  sections.sales.calculation = {line_breakdown:[{kind:'carton',per_piece_hkd:2},{kind:'packaging_material',item:'Color Box',quantity:1,amount_hkd:1},{kind:'tax',amount_hkd:12}],totals:{freight_options:[{route_key:'yt40',per_piece_hkd:1},{route_key:'yt_lcl',per_piece_hkd:2}]}}
  sections.molding.calculation = {line_breakdown:[{kind:'injection',item:'Body',mold_no:'M01',material:'ABS',quantity:1,cavity:1,net_weight_g:100,molding_cost_hkd:2,amount_hkd:3}],totals:{total_hkd:3}}
  sections.assembly.calculation = {line_breakdown:[{kind:'assembly_manual_total',category:'assembly',amount_hkd_pcs:2}],totals:{total_hkd:2}}
  sections.engineering.calculation = {line_breakdown:[{kind:'material',category:'hardware',item:'Screw',quantity:2,amount_hkd:1,markup_override:1.2}],totals:{total_hkd:1}}
  return {templateVersion:'internal-quote-p4-v2',structuredDataSchemaVersion:'internal-quote-structured-data-v1',quoteNo:'IQ-1',versionLabel:'V1',customer:'银辉',quantity:5000,productName:'Sample Robot',factoryAndWorkshop:'huaxing/华兴',formulaVersion:'v1',referenceSnapshotId:'ref1',referenceSnapshot:{fx:{rmb_hkd:.85}},sections}
}

describe('Silverlit temporary independent mapping', () => {
  function icLegacy() {
    return changedLegacy(sheets => {
      sheets[0]!.rows[0] = ['汇率']; sheets[0]!.rows[1] = [.84]
      Object.assign(sheets[0]!.rows[37]!, { 1: '电子', 2: 'TX 遥控器*2pcs' })
      sheets.push({ name: '电子报价', cellFillIds: [], rows: [
        ['产品编号：00012-TX'], ['零件名称', '规格', '用量', '单价RMB', '合计RMB'],
        ['IC', 'IC,OTP,BURN,PMS152', 1, .5, .5],
      ] })
    })
  }
  it('splits source IC at its fixed price, keeps totals and exports formula-backed quantity/unit price', () => {
    const result = convertYinhuiInternalQuote(icLegacy(), '银辉00012.xlsx')
    const d = result.quoteData
    expect(d.electronic).toHaveLength(2)
    expect(d.electronic[1]!.quantity).toBe(2)
    expect(d.electronic[1]!.amountHkd).toBeCloseTo(.5 / .84 * 1.08 / .96 * 2, 12)
    expect(yinhuiTotals(d).electronic).toBeCloseTo(5.25, 12)
    const out = parseXlsxWorkbook(buffer(createYinhuiCustomerQuoteWorkbook(result, template)))
    const bom = out.sheets[2]!
    const index = bom.rows.findIndex(row => row[1] === 'IC,OTP,BURN,PMS152')
    expect(bom.rows[index]![7]).toBe(2)
    expect(bom.rows[index]![8]).toBeCloseTo(.5 / .84 * 1.08 / .96, 12)
    expect(bom.rows[index]![9]).toBeCloseTo(.5 / .84 * 1.08 / .96 * 2, 12)
    expect(out.sheets[0]!.rows[31]![9]).toBeCloseTo(yinhuiTotals(d).exFactory, 8)
  }, 15000)
  it('retains full parent cost in a blocked draft when IC FX is missing', () => {
    const sheets = parseXlsxWorkbook(icLegacy()).sheets
    sheets[0]!.rows[1]![0] = ''
    const bytes = buffer(createXlsxWorkbook(sheets))
    const result = convertYinhuiInternalQuote(bytes, '银辉00012.xlsx', { draft: true })
    expect(result.quoteData.electronic).toHaveLength(1)
    expect(result.quoteData.electronic[0]!.amountHkd).toBe(5.25)
    expect(result.quoteData.importIssues?.some(issue => /IC.*汇率|汇率/.test(issue.message))).toBe(true)
    expect(() => createYinhuiCustomerQuoteWorkbook(result, template)).toThrow(/汇率/)
  })
  it('restores reviewed assembly and battery names from drafts that omitted role-specific IC tabs', () => {
    const sheets = parseXlsxWorkbook(icLegacy()).sheets
    sheets.find(sheet => sheet.name === '电子报价')!.name = '电子TX报价'
    sheets[0]!.rows.splice(38, 0, [null, '电池', 'Battery (1PC)', 1, null, null, 1.05])
    const draft = createYinhuiDraft(buffer(createXlsxWorkbook(sheets)), '银辉00012.xlsx')
    const saved = JSON.parse(saveYinhuiDraft(draft))
    saved.review.names.electronic = [{ description: 'Reviewed TX' }, { description: 'Reviewed battery' }]
    expect(loadYinhuiDraft(JSON.stringify(saved)).result.quoteData.electronic.map(row => row.description))
      .toEqual(['Reviewed TX', 'IC,OTP,BURN,PMS152', 'Reviewed battery'])
  })
  function hostTrailerSource(trailerTitle = '拖车（副机*16）') {
    const sheets = parseXlsxWorkbook(icLegacy()).sheets
    const main = sheets[0]!
    main.rows[37]![2] = '毛毛虫（主机）（1pc）'
    main.rows.splice(38, 0, [null, '电子', '拖车（副机*16pcs）', 20, null, null, 21])
    const quotes = sheets.find(s => s.name === '电子报价')!
    const header = quotes.rows[1]!
    // The supplier lists the trailers first; the customer BOM lists the host first.
    quotes.rows = [
      ['产品名称：' + trailerTitle + ' 产品编号：00012'], header, ['IC', 'IC,TRAILER', 1, .35, .35],
      ['产品名称：毛毛虫（主机） 产品编号：00012'], header, ['IC', 'IC,HOST', 1, .6, .6],
    ]
    return buffer(createXlsxWorkbook(sheets))
  }
  it('matches named host and trailer quotes and prices each trailer IC exactly once', () => {
    const draft = createYinhuiDraft(hostTrailerSource(), '银辉00012.xlsx')
    const rows = draft.result.quoteData.electronic
    expect(rows.map(r => [r.description, r.quantity])).toEqual([
      ['毛毛虫（主机）（1pc）', 1], ['IC,HOST', 1], ['拖车（副机*16pcs）', 16], ['IC,TRAILER', 16],
    ])
    expect(rows[3]!.amountHkd / rows[3]!.quantity).toBeCloseTo(.35 / .84 * 1.08 / .96, 10)
    expect(rows[0]!.amountHkd + rows[1]!.amountHkd).toBeCloseTo(5.25, 8)
    expect(rows[2]!.amountHkd + rows[3]!.amountHkd).toBeCloseTo(21, 8)
    const saved = JSON.parse(saveYinhuiDraft(draft))
    saved.review.names.electronic = [{ description: 'Reviewed host' }, { description: 'Reviewed trailer' }]
    const restored = loadYinhuiDraft(JSON.stringify(saved)).result.quoteData.electronic
    expect(restored.map(r => r.description)).toEqual(['Reviewed host', 'IC,HOST', 'Reviewed trailer', 'IC,TRAILER'])
  })
  it.each(['另款拖车（副机*16）', '拖车（主机*16）', '拖车（副机*8）', '毛毛虫（主机）'])(
    'keeps both original group prices when supplier evidence conflicts: %s', title => {
      const result = createYinhuiDraft(hostTrailerSource(title), '银辉00012.xlsx').result
      expect(result.quoteData.importIssues?.some(issue => issue.source.includes('IC 拆分'))).toBe(true)
      expect(result.quoteData.electronic.map(row => row.amountHkd)).toEqual([5.25, 21])
    },
  )
  function icP4() {
    const artifact = p4()
    const tx = [{ kind: 'electronic_component', item: 'IC', specification: 'IC,OTP,TX', quantity: 2,
      unit_price_hkd: .5 / .84, amount_hkd: 1 / .84 }, { kind: 'electronic_component', item: 'PCB', quantity: 1, amount_hkd: 1 }]
    const rx = [{ kind: 'electronic_component', item: 'IC', specification: 'IC,DRIVER,RX', quantity: 4,
      unit_price_hkd: .2 / .84, amount_hkd: .8 / .84 }]
    artifact.sections.electronic.calculation = { totals: { total_hkd: 12 }, line_breakdown: [...tx, ...rx], quote_groups: [
      { id: 'tx', name: 'TX 遥控器', totals: { total_hkd: 4 }, line_breakdown: tx },
      { id: 'rx', name: 'RX 主机电子', totals: { total_hkd: 8 }, line_breakdown: rx },
    ] }
    return artifact
  }
  it('splits approved P4 IC parts from their own group, preserving different group margins and total', () => {
    const result = convertYinhuiP4InternalQuote(icP4(), 'approved.xlsx')
    const rows = result.quoteData.electronic
    expect(rows.map(row => row.description)).toEqual(['TX 遥控器', 'IC,OTP,TX', 'RX 主机电子', 'IC,DRIVER,RX'])
    expect(rows[1]!.amountHkd).toBeCloseTo(.5 / .84 * 1.08 / .96 * 2, 12)
    expect(rows[3]!.amountHkd).toBeCloseTo(.2 / .84 * 1.08 / .96 * 4, 12)
    expect(rows[0]!.amountHkd + rows[1]!.amountHkd).toBeCloseTo(4 * 1.1, 10)
    expect(rows[2]!.amountHkd + rows[3]!.amountHkd).toBeCloseTo(8 * 1.1, 10)
    expect(yinhuiTotals(result.quoteData).electronic).toBeCloseTo(12 * 1.1, 10)
  })
  it('rejects inconsistent approved IC unit prices and group totals', () => {
    const artifact = icP4()
    const groups = artifact.sections.electronic.calculation.quote_groups as Array<{totals:{total_hkd:number};line_breakdown:Array<Record<string,unknown>>}>
    groups[0]!.line_breakdown[0]!.unit_price_hkd = 99
    expect(() => convertYinhuiP4InternalQuote(artifact, 'approved.xlsx')).toThrow(/IC 单价/)
    groups[0]!.totals.total_hkd = 5
    expect(() => convertYinhuiP4InternalQuote(artifact, 'approved.xlsx')).toThrow(/分组总价/)
  })
  it('uses frozen RMB FX before rounding approved IC HKD unit prices', () => {
    const artifact = icP4(); artifact.referenceSnapshot.fx = { rmb_hkd: .84 }
    const groups = artifact.sections.electronic.calculation.quote_groups as Array<{line_breakdown:Array<Record<string,unknown>>}>
    Object.assign(groups[0]!.line_breakdown[0]!, { unit_price_rmb: .5, unit_price_hkd: .5952, amount_hkd: 1.1905 })
    expect(convertYinhuiP4InternalQuote(artifact, 'approved.xlsx').quoteData.electronic[1]!.amountHkd)
      .toBeCloseTo(.5 / .84 * 1.08 / .96 * 2, 12)
    artifact.referenceSnapshot.fx = {}
    expect(() => convertYinhuiP4InternalQuote(artifact, 'approved.xlsx')).toThrow(/汇率/)
  })
  it('does not mark up IC again when customer detail rates change in either import path', () => {
    const definition = JSON.parse(readFileSync('shared/customerPriceDefaults.json', 'utf8')).yinhui
    const pricing: CustomerPricingSettings = { factory_id: 'huaxing', customer_id: 'yinhui', revision: 1,
      snapshot_id: 'ic', materials: definition.materials,
      rates: { ...Object.fromEntries(Object.entries(definition.rates).map(([key, v]) => [key, (v as { value: number }).value])), detail_multiplier: 1.2 },
      texts: {}, updated_at: '', updated_by_name: '' }
    const legacyData = convertYinhuiInternalQuote(icLegacy(), '银辉00012.xlsx', { pricing }).quoteData
    expect(legacyData.electronic[1]!.amountHkd).toBeCloseTo(.5 / .84 * 1.08 / .96 * 2, 12)
    expect(yinhuiTotals(legacyData).electronic).toBeCloseTo(5.25 * 1.2, 10)
    const controlled = convertYinhuiP4InternalQuote(icP4(), 'approved.xlsx', pricing).quoteData
    expect(controlled.electronic[1]!.amountHkd).toBeCloseTo(.5 / .84 * 1.08 / .96 * 2, 12)
    expect(yinhuiTotals(controlled).electronic).toBeCloseTo(12 * 1.1 * 1.2, 10)
  })
  it('preserves battery detail and quantity when an approved IC group also includes batteries', () => {
    const artifact = icP4()
    const groups = artifact.sections.electronic.calculation.quote_groups as Array<{line_breakdown:Array<Record<string,unknown>>}>
    groups[0]!.line_breakdown.push({ item: 'AAA Battery', quantity: 2, amount_hkd: .5 })
    const result = convertYinhuiP4InternalQuote(artifact, 'approved.xlsx')
    expect(result.quoteData.electronic.find(row => row.isBattery)).toMatchObject({ description: 'AAA Battery', quantity: 2 })
    expect(result.quoteData.battery).toContain('AAA Battery')
    expect(yinhuiTotals(result.quoteData).electronic).toBeCloseTo(12 * 1.1, 10)
  })
  it('exports approved IC rows with their specifications and preserved group total', () => {
    const artifact = icP4(); artifact.productName = '#00012 Sample Robot'
    const result = convertYinhuiP4InternalQuote(artifact, 'approved.xlsx')
    const out = parseXlsxWorkbook(buffer(createYinhuiCustomerQuoteWorkbook(result, template)))
    const row = out.sheets[2]!.rows.find(row => row[1] === 'IC,DRIVER,RX')!
    expect(row[7]).toBe(4)
    expect(row[8]).toBeCloseTo(.2 / .84 * 1.08 / .96, 12)
    expect(out.sheets[0]!.rows[14]![7]).toBeCloseTo(12 * 1.1, 10)
  }, 15000)
  it.each(['吹气', '吹氣', '吹塑'])('maps priced %s components as purchased plastic and keeps price cross-checks', category => {
    const source = changedLegacy(sheets => {
      Object.assign(sheets[0]!.rows[28]!, { 1: category, 2: '吹塑圓球 HDPE (2PCS)', 3: .26, 4: .286 })
    })
    const result = convertYinhuiInternalQuote(source, '银辉00012.xlsx')
    expect(result.quoteData.plastic).toMatchObject([{ description: '吹塑圓球 HDPE (2PCS)', quantity: 2, internalHkd: .26, amountHkd: .286, source: '明细!D29' }])
    expect(result.quoteData.tools).toHaveLength(1)
    expect(result.quoteData.mechanical).toHaveLength(0)
    const parsed = parseXlsxWorkbook(source)
    parsed.sheets[0]!.rows[28]![4] = 99
    expect(() => convertYinhuiInternalQuote(buffer(createXlsxWorkbook(parsed.sheets)), '银辉00012.xlsx')).toThrow(/报客|报价/)
  })
  it('imports 33 separate mechanical rows and still blocks unsupported excessive row counts', () => {
    const input = (count: number) => changedLegacy(sheets => {
      sheets[0]!.rows.splice(33, 0, ...Array.from({ length: count - 1 }, (_, i) => [null, '五金', `Part ${i + 2}`, 1, 1.1]))
    })
    const data = convertYinhuiInternalQuote(input(33), '银辉00012.xlsx').quoteData
    expect(data.mechanical).toHaveLength(33)
    expect(yinhuiTotals(data).mechanical).toBeCloseTo(36.3, 8)
    expect(data.importIssues || []).toEqual([])
    const excess = input(YINHUI_MAX_MECHANICAL_ROWS + 1)
    expect(() => convertYinhuiInternalQuote(excess, '银辉00012.xlsx')).toThrow(/五金.*容量/)
    data.mechanical = Array.from({ length: YINHUI_MAX_MECHANICAL_ROWS + 1 }, () => ({ ...data.mechanical[0]! }))
    expect(() => createYinhuiCustomerQuoteWorkbook({ ...convertYinhuiInternalQuote(input(33), '银辉00012.xlsx'), quoteData: data }, template)).toThrow(/五金.*容量/)
  })
  it('exports all 11 imported electronic materials with their mapped quantities, prices and totals', () => {
    const names = ['PCB', 'LED', 'Speaker', 'Slide switch', 'Push button', 'Resistor', 'Capacitor', 'Diode', 'Wire harness', 'Connector', 'Inductor']
    const items = names.map((name, i) => {
      const qty = 1 + Math.floor(i / 4)
      return { description: `${name} (${qty}PCS)`, qty, internal: qty * (i + 1) * .20, unit: (i + 1) * .21 }
    })
    const source = changedLegacy(([main]) => {
      main!.rows[11]![7] = 1
      main!.rows[11]![9] = 2 / 1.1
      main!.rows.splice(37, 1, ...items.map(item => [null, '电子', item.description, item.internal, null, null, item.unit * item.qty]))
    })
    const draft = loadYinhuiDraft(saveYinhuiDraft(createYinhuiDraft(source, '银辉00012.xlsx')))
    expect(draft.result.quoteData.importIssues).toEqual([])
    expect(draft.result.quoteData.electronic).toHaveLength(11)
    const bytes = buffer(createYinhuiCustomerQuoteWorkbook(draft.result, template))
    const [summary, , bom] = parseXlsxWorkbook(bytes, { includeFormulas: true }).sheets
    const lines = bom!.rows.slice(46, 57)
    expect(lines.map(row => row[1])).toEqual(items.map(item => item.description))
    items.forEach(({ qty, unit }, i) => {
      const row = lines[i]!
      expect([row[0], row[6], row[7]]).toEqual([i + 1, 'pc', qty])
      expect(row[8]).toBeCloseTo(unit, 8)
      expect(row[9]).toBeCloseTo(qty * unit, 8)
    })
    expect(bom!.cellFormulas?.J57).toBe('I57*H57')
    expect(bom!.cellFormulas?.H46).toBe('SUM(H47:H57)')
    expect(bom!.cellFormulas?.K46).toBe('SUM(J47:J58)')
    expect(bom!.rows[45]![7]).toBe(21)
    expect(bom!.rows[45]![10]).toBeCloseTo(31.92, 8)
    expect(bom!.rows[58]![1]).toBe('FABRIC COST')
    expect(summary!.rows[14]![7]).toBeCloseTo(31.92, 8)
    expect(summary!.rows[29]![9]).toBeCloseTo(47.535, 8)
    expect(summary!.rows[31]![9]).toBeCloseTo(47.635, 8)
    if (process.env.YINHUI_FEEDBACK_OUTPUT) writeFileSync(`${process.env.YINHUI_FEEDBACK_OUTPUT}/银辉电子材料11条-验证客表.xlsx`, new Uint8Array(bytes))
  })

  it('uses the same electronic material limit at import and export', () => {
    const count = YINHUI_MAX_ELECTRONIC_ROWS
    const source = (length: number) => changedLegacy(([main]) => {
      main!.rows.splice(37, 1, ...Array.from({ length }, (_, i) => [null, '电子', `Part ${i + 1}`, 1, null, null, 1.05]))
    })
    const result = convertYinhuiInternalQuote(source(count), '银辉00012.xlsx')
    const output = parseXlsxWorkbook(buffer(createYinhuiCustomerQuoteWorkbook(result, template)))
    expect(output.sheets[2]!.rows[45 + count]![1]).toBe(`Part ${count}`)
    expect(output.sheets[0]!.rows[14]![7]).toBeCloseTo(count * 1.05, 8)
    expect(() => convertYinhuiInternalQuote(source(count + 1), '银辉00012.xlsx')).toThrow(/电子.*容量/)
    result.quoteData.electronic.push(result.quoteData.electronic[0]!)
    expect(() => createYinhuiCustomerQuoteWorkbook(result, template)).toThrow(/电子.*容量/)
  }, 20000)
  it.each(['ABS', 'PVC80', 'GPPS'])('converts source gram prices for %s without requiring a fixed resin mapping', resin => {
    const source = changedLegacy(sheets => {
      sheets[0]!.rows[10]![5] = '料价(G)'
      sheets[0]!.rows[11]![3] = resin
      sheets[0]!.rows[11]![5] = 7.2 / 454
    })
    const d = convertYinhuiInternalQuote(source, '银辉00012.xlsx').quoteData
    expect(yinhuiToolMaterialPrice(d, d.tools[0]!)).toBeCloseTo(7.2 / 454 * 1000 * 1.1, 10)
    expect(yinhuiTotals(d).plastic).toBeCloseTo(7.2 / 454 * 100 * 1.1, 10)
    expect(yinhuiTotals(d).missingMaterialPrices).toEqual([])
    expect(d.tools[0]!.material).toBe(resin)
  })
  it('imports and restores 23 packaging rows and requires acknowledgement of missing prices', () => {
    const input = (count: number, broken = false) => changedLegacy(sheets => {
      sheets[0]!.rows[11]![9] = 2 / 1.1
      sheets[0]!.rows[11]![7] = 1
      sheets[0]!.rows.splice(33, 0, ...Array.from({ length: count - 2 }, (_, i) => [null, '包装', `胶袋 ${i + 1}`, broken && i === 0 ? null : .1]))
    })
    const draft = createYinhuiDraft(input(23), '银辉MT28.xlsx')
    expect(draft.result.quoteData.packagingRows).toHaveLength(23)
    expect(draft.result.quoteData.importIssues).toEqual([])
    const restored = loadYinhuiDraft(saveYinhuiDraft(draft))
    expect(restored.result.quoteData.packagingRows).toEqual(draft.result.quoteData.packagingRows)
    expect(restored.result.quoteData.importIssues).toEqual([])
    const broken = createYinhuiDraft(input(23, true), '银辉MT28.xlsx')
    expect(broken.result.quoteData.importIssues).toEqual(expect.arrayContaining([expect.objectContaining({ source: '明细!D34' })]))
    expect(broken.result.quoteData.packagingRows).toHaveLength(23)
    expect(() => createYinhuiCustomerQuoteWorkbook(broken.result, template)).toThrow(/确认/)
    expect(() => createYinhuiCustomerQuoteWorkbook(broken.result, template, { reviewNoticesConfirmed: true })).not.toThrow()
    expect(() => convertYinhuiInternalQuote(input(YINHUI_MAX_PACKAGING_ROWS + 1), '银辉MT28.xlsx')).toThrow(/包装材料.*容量/)
    const excess = createYinhuiDraft(input(YINHUI_MAX_PACKAGING_ROWS + 1), '银辉MT28.xlsx')
    expect(excess.result.quoteData.importIssues).toEqual(expect.arrayContaining([expect.objectContaining({ source: '包装材料' })]))
    draft.result.quoteData.packagingRows = Array.from({ length: YINHUI_MAX_PACKAGING_ROWS + 1 }, () => ({ ...draft.result.quoteData.packagingRows[0]! }))
    expect(() => createYinhuiCustomerQuoteWorkbook(draft.result, template)).toThrow(/包装材料.*容量/)
  })

  it.each([12, YINHUI_MAX_PACKAGING_ROWS])('exports %s packaging materials in the gift-box layout with its merged first row', count => {
    const result = convertYinhuiInternalQuote(legacy(), '银辉00012.xlsx')
    result.quoteData.templateId = '88753'
    result.quoteData.packagingRows = Array.from({ length: count }, (_, i) => ({ description: `包装 ${i + 1}`, source: 'test', quantity: 2, amountHkd: .12, internalHkd: .1 }))
    const variant = buffer(readFileSync(`public/templates/${YINHUI_PROFILES['88753'].file}`))
    const output = parseXlsxWorkbook(buffer(createYinhuiCustomerQuoteWorkbook(result, variant)))
    const lines = output.sheets[1]!.rows.filter(r => /^包装 \d+$/.test(String(r[1])))
    expect(lines).toHaveLength(count)
    expect(lines.at(-1)?.[1]).toBe(`包装 ${count}`)
    expect(output.sheets[0]!.rows[31]?.[9]).toBeCloseTo(yinhuiTotals(result.quoteData).exFactory, 8)
  }, 20000)

  it.each(Object.keys(YINHUI_PROFILES) as Array<keyof typeof YINHUI_PROFILES>)('expands packaging, mechanical and electronic materials together in %s with correct totals and styles', profile => {
    const variant = buffer(readFileSync(`public/templates/${YINHUI_PROFILES[profile].file}`))
    const original = new Uint8Array(variant).slice()
    const result = convertYinhuiInternalQuote(legacy(), '银辉MT28.xlsx')
    result.quoteData.templateId = profile
    if (profile === '81283' || profile === '89127') {
      const first = result.quoteData.tools[0]!
      const weights: Record<number, number> = profile === '81283' ? { 0: 152.8, 5: 38.8, 11: 5.8 } : { 0: 197, 4: 164, 6: 108 }
      result.quoteData.tools = Array.from({ length: 25 }, (_, i) => ({ ...first, weightG: weights[i] || 0, laborHkd: i ? 0 : first.laborHkd }))
    }
    result.quoteData.packagingRows = Array.from({ length: 23 }, (_, i) => ({ description: i === 0 ? '彩盒' : `胶袋 ${i + 1}`, source: `明细!D${i + 30}`, quantity: i + 1, amountHkd: (i + 1) * .13, internalHkd: .1 }))
    result.quoteData.mechanical = Array.from({ length: 38 }, (_, i) => ({ description: `Screw ${i}`, source: 'test', quantity: 2, amountHkd: .1, internalHkd: .09 }))
    const electronicCount = profile === '88753' ? 18 : 10
    result.quoteData.electronic = Array.from({ length: electronicCount }, (_, i) => ({
      description: `LED ${i + 1}`, source: 'test', quantity: 2, amountHkd: (i + 1) * .2, internalHkd: (i + 1) * .18,
    }))
    const out = buffer(createYinhuiCustomerQuoteWorkbook(result, variant))
    const parsed = parseXlsxWorkbook(out, { includeFormulas: true })
    const pack = parsed.sheets[1]!
    const doc = (bytes: Uint8Array) => new DOMParser().parseFromString(strFromU8(bytes), 'application/xml')
    const beforeZip = unzipSync(original); const afterZip = unzipSync(new Uint8Array(out))
    const before = doc(beforeZip['xl/worksheets/sheet2.xml']!); const after = doc(afterZip['xl/worksheets/sheet2.xml']!)
    const reserved = Array.from(before.getElementsByTagName('mergeCell')).some(m => m.getAttribute('ref') === 'I33:I34')
    const offset = 11 + (reserved ? 1 : 0)
    const lines = pack.rows.slice(32, 44 + offset).filter((_, i) => !(reserved && i === 1))
    expect(lines.map(r => r[1])).toEqual(result.quoteData.packagingRows.map(r => r.description))
    expect(lines.map(r => r[7])).toEqual(result.quoteData.packagingRows.map(r => r.quantity))
    lines.forEach((r, i) => expect(r[9]).toBeCloseTo(result.quoteData.packagingRows[i]!.amountHkd, 10))
    expect(pack.cellFormulas?.K32).toBe(`SUM(J33:J${47 + offset})`)
    expect(pack.cellFormulas?.K31).toBe(`SUM(K32:K${50 + offset})`)
    expect(pack.cellFormulas?.E32).toBe(`C${47 + offset}*D${47 + offset}*E${47 + offset}/1000000`)
    expect(pack.rows[46 + offset]?.slice(2, 5)).toEqual(result.quoteData.cartonCm)
    expect(pack.rows[48 + offset]?.[10]).toBe(result.quoteData.packagingLaborHkd)
    expect(parsed.sheets[0]?.rows[26]?.[7]).toBeCloseTo(yinhuiTotals(result.quoteData).packaging, 8)
    expect(parsed.sheets[0]?.rows[27]?.[7]).toBe(result.quoteData.packagingLaborHkd)
    expect(parsed.sheets[0]?.cellFormulas?.H28).toBe(`包裝價!K${49 + offset}`)
    expect(parsed.sheets[0]?.rows[31]?.[9]).toBeCloseTo(yinhuiTotals(result.quoteData).exFactory, 8)
    const row = (d: Document, n: number) => Array.from(d.getElementsByTagName('row')).find(r => r.getAttribute('r') === String(n))!
    expect(row(after, 44 + offset).getAttribute('ht')).toBe(row(before, 44).getAttribute('ht'))
    const styles = (r: Element) => Array.from(r.children).map(c => [c.getAttribute('r')!.replace(/\d+$/, ''), c.getAttribute('s')])
    const bom = parsed.sheets[2]!
    const electronic = bom.rows.findIndex(r => r[1] === "ELECTRICAL MAT'L") + 1
    const last = electronic + electronicCount
    expect(bom.rows.slice(electronic, last).map(r => r[1])).toEqual(result.quoteData.electronic.map(line => line.description))
    expect(bom.cellFormulas?.[`J${last}`]).toBe(`I${last}*H${last}`)
    expect(bom.rows[electronic - 1]![7]).toBe(electronicCount * 2)
    expect(parsed.sheets[0]!.rows[14]![7]).toBeCloseTo(electronicCount * (electronicCount + 1) * .1, 8)
    expect(parsed.sheets[0]!.cellFormulas?.H16).toBe(`'BOM (1)'!K${last + 2}`)
    const bomDoc = doc(afterZip['xl/worksheets/sheet3.xml']!)
    const originalBom = doc(beforeZip['xl/worksheets/sheet3.xml']!)
    const originalLast = Array.from(originalBom.getElementsByTagName('row')).find(r => r.textContent?.includes('FABRIC COST'))!
    const originalFabric = Number(originalLast.getAttribute('r'))
    expect(styles(row(bomDoc, last))).toEqual(styles(row(originalBom, originalFabric - 2)))
    expect(styles(row(bomDoc, last + 1))).toEqual(styles(row(originalBom, originalFabric - 1)))
    expect(styles(row(after, 44 + offset))).toEqual(styles(row(before, 44)))
    expect(Array.from(after.getElementsByTagName('mergeCell')).map(m => m.getAttribute('ref'))).toEqual(Array.from(before.getElementsByTagName('mergeCell')).map(m => m.getAttribute('ref')!.replace('A48:C51', `A${48 + offset}:C${51 + offset}`)))
    const printArea = (bytes: Uint8Array) => Array.from(doc(bytes).getElementsByTagName('definedName')).find(n => n.getAttribute('name') === '_xlnm.Print_Area' && n.getAttribute('localSheetId') === '1')!.textContent!
    expect(printArea(afterZip['xl/workbook.xml']!)).toBe(`包裝價!$A$8:$L$${51 + offset}`)
    expect(new Uint8Array(variant)).toEqual(original)

    // Clear both early/shared and expanded detail cells without leaving cached
    // zeroes or orphaning formulas in the surrounding priced rows.
    const pendingLines = [result.quoteData.packagingRows[0]!, result.quoteData.packagingRows[1]!, result.quoteData.packagingRows[22]!, result.quoteData.mechanical[0]!, result.quoteData.electronic[electronicCount - 1]!]
    pendingLines.forEach(line => { line.pricePending = true; line.amountHkd = 0; line.internalHkd = 0 })
    result.quoteData.productName = '待译产品'
    result.quoteData.tools[0]!.description = '待译零件'
    expect(() => createYinhuiCustomerQuoteWorkbook(result, variant)).toThrow(/确认/)
    const pendingBytes = buffer(createYinhuiCustomerQuoteWorkbook(result, variant, { reviewNoticesConfirmed: true }))
    const pending = parseXlsxWorkbook(pendingBytes, { includeFormulas: true })
    const pendingZip = unzipSync(new Uint8Array(pendingBytes))
    let missingCount = 0
    for (const sheetIndex of [1, 2]) {
      const sheet = pending.sheets[sheetIndex]!
      const sheetDoc = doc(pendingZip[`xl/worksheets/sheet${sheetIndex + 1}.xml`]!)
      const cells = new Map(Array.from(sheetDoc.getElementsByTagName('c')).map(c => [c.getAttribute('r'), c]))
      sheet.rows.forEach((r, i) => {
        if (!String(r[1]).includes('[PRICE PENDING]')) return
        missingCount++
        expect(Number(r[7])).toBeGreaterThan(0)
        for (const col of ['I', 'J']) {
          const cell = cells.get(`${col}${i + 1}`)
          expect(cell?.getElementsByTagName('f').length || 0).toBe(0)
          expect(cell?.getElementsByTagName('v').length || 0).toBe(0)
          expect(sheet.cellFormulas?.[`${col}${i + 1}`]).toBeUndefined()
        }
      })
    }
    expect(missingCount).toBe(pendingLines.length)
    expect(pending.sheets[0]?.rows[3]?.[2]).toBe('待译产品')
    expect(pending.sheets[0]?.rows[5]?.[2]).toContain('PRICE PENDING')
    expect(pending.sheets[0]?.rows[31]?.[9]).toBeCloseTo(yinhuiTotals(result.quoteData).exFactory, 8)
    expect(pending.sheets[1]?.rows.filter(r => /^(彩盒|胶袋)/.test(String(r[1])))).toHaveLength(23)
    expect(pending.sheets[2]?.rows.filter(r => /^Screw /.test(String(r[1])))).toHaveLength(38)
  }, 15000)
  it('uses P4 source pound prices with selected MOQ markup and settlement, once', () => {
    const artifact = p4()
    artifact.productName = '#88578 Mini Weenie'
    artifact.sections.sales.payload.shipping = { markup_x: 9, selected_markup_moq: 5000, markup_tiers: [{ moq: 5000, markup_x: 1.15 }], misc_ratio: .04 }
    const line = (artifact.sections.molding.calculation.line_breakdown as Record<string, unknown>[])[0]!
    line.material_price_hkd_lb = 7.2
    const result = convertYinhuiP4InternalQuote(artifact, '银辉88578.xlsx')
    expect(yinhuiToolMaterialPrice(result.quoteData, result.quoteData.tools[0]!)).toBeCloseTo(7.2 / 454 * 1000 * 1.15 / .96, 10)
    const first = parseXlsxWorkbook(buffer(createYinhuiCustomerQuoteWorkbook(result, template)))
    const second = parseXlsxWorkbook(buffer(createYinhuiCustomerQuoteWorkbook(result, template)))
    expect(first.sheets[4]!.rows[7]![14]).toBeCloseTo(18.9977973568, 8)
    expect(second.sheets[0]!.rows[31]![9]).toBe(first.sheets[0]!.rows[31]![9])
    line.material_price_hkd_lb = '#VALUE!'
    expect(() => convertYinhuiP4InternalQuote(artifact, '银辉88578.xlsx')).toThrow(/胶料磅价/)
  }, 15000)
  it.each([['Screw φ2.0x8.0mm PB Fe White Zn Std *16pcs',16], ['Screw M2.6x8.0 PM MS blue Zn*2pcs',2], ['电池片 AAA 镀镍*2',2], ['Screw 2x8mm',1], ['电子(88578)',1], ['轴 φ2*8',1]])('extracts quantity from %s without changing its amount', (name, qty) => {
    const source = changedLegacy(sheets => { sheets[0]!.rows[28]![2] = name })
    const result = convertYinhuiInternalQuote(source, '银辉00012.xlsx')
    expect(result.quoteData.mechanical[0]).toMatchObject({ quantity: qty, amountHkd: 1.1, description: name })
  })
  it('reads new legacy routes and the separately calculated RMB final quote', () => {
    const source = changedLegacy(sheets => {
      const rows = sheets[0]!.rows
      rows[24]![6] = '盐田柜40GP'; rows[24]![7] = '盐田散LCL'; rows[24]![8] = '20FT'; rows[24]![9] = '40HQ'; rows[24]![10] = '内销（RMB）'
      rows[35] = [null, '运费', null, null, null, null, .4, 1, .8, .2, 1]
      rows[45]![10] = 55.615
    })
    const d = convertYinhuiInternalQuote(source, '银辉00012.xlsx').quoteData
    expect(d.freight20FtHkd).toBeCloseTo(.8 * 1.1 - .1, 10)
    expect(d.freight40HqHkd).toBeCloseTo(.2 * 1.1 - .1, 10)
    expect(d.domesticPriceRmb).toBe(55.615)
  })
  it('keeps P4 40FT and 40HQ separate and carries the internal domestic price', () => {
    const artifact = p4()
    artifact.sections.sales.payload.customer_quote_fields = { yinhui: { domestic_price_rmb: 55.615 } }
    artifact.sections.sales.calculation.totals = { freight_options: [
      {route_key:'yt40',per_piece_hkd:1}, {route_key:'yt_lcl',per_piece_hkd:2},
      {route_key:'yt20',per_piece_hkd:.8}, {route_key:'yt40hq',per_piece_hkd:.5},
      {route_key:'hk40',per_piece_hkd:99},
    ] }
    const d = convertYinhuiP4InternalQuote(artifact, '银辉88578.xlsx').quoteData
    expect(d).toMatchObject({freightFclHkd:1.1,freightLclHkd:2.2,freight40HqHkd:.55,domesticPriceRmb:55.615})
    expect(d.freight20FtHkd).toBeCloseTo(.88)
  })
  it.each(['RMB', 'RBM'])('reads adjacent freight headers and the final domestic %s quote, without multiplying quoted freight twice', currency => {
    const source = changedLegacy(sheets => {
      const rows = sheets[0]!.rows
      rows[31] = [null, '报关费', '报关费用/文件费/操作费用：', .1, '40GP', 'LCL', '20FT', '40HQ', `内销（${currency} ）`, null, 'FCL运费', 'LCL运费', '20FT', '40HQ', `内销（${currency} ）`]
      rows[32] = [null, '运费', '运费', null, .3, 1, .8, 0, 1, null, .33, 1.1, .88, 0, 1.1]
      rows[42] = []; rows[43] = []; rows[44] = []
      rows[45]![8] = 56.2087253408366
    })
    const d = convertYinhuiInternalQuote(source, '银辉00012.xlsx').quoteData
    expect(d).toMatchObject({ freightFclHkd: .33, freightLclHkd: 1.1, freight40HqHkd: 0, freightLocalHkd: 1.1, domesticPriceRmb: 56.2087253408366 })
    expect(d.freight20FtHkd).toBeCloseTo(.88, 10)
    expect(yinhuiTotals(d).documentFees).toBeCloseTo(.11, 8)
    const parsed = parseXlsxWorkbook(source)
    parsed.sheets[0]!.rows[32]![12] = 9
    expect(() => convertYinhuiInternalQuote(buffer(createXlsxWorkbook(parsed.sheets)), '银辉00012.xlsx')).toThrow(/运费.*不一致/)
    parsed.sheets[0]!.rows[32]![12] = .88
    parsed.sheets[0]!.rows[32]![6] = null
    expect(() => convertYinhuiInternalQuote(buffer(createXlsxWorkbook(parsed.sheets)), '银辉00012.xlsx')).toThrow(/运费.*缺少/)
    parsed.sheets[0]!.rows[32]![6] = .8
    parsed.sheets[0]!.rows[32]![12] = '#VALUE!'
    expect(() => convertYinhuiInternalQuote(buffer(createXlsxWorkbook(parsed.sheets)), '银辉00012.xlsx')).toThrow(/运费.*缺少/)
    parsed.sheets[0]!.rows[32]![12] = .88
    parsed.sheets[0]!.rows[31]![7] = '20FT'
    expect(() => convertYinhuiInternalQuote(buffer(createXlsxWorkbook(parsed.sheets)), '银辉00012.xlsx')).toThrow(/路线不唯一/)
  })
  it.each(['膠袋 透明PE平袋', '胶袋 透明PE平袋', '膠針-彈性膠針60X6X1.2mm*2pcs', '胶针80X6X1.2mm*2pcs', '包裝線-黑色尼龍鎖帶*2pcs', '包装线-黑色尼龙锁带*2pcs', '拷貝紙 14克', '拷贝纸 14克'])('routes packaging consumable %s out of mechanical without changing its amount', description => {
    const before = convertYinhuiInternalQuote(legacy(), '银辉00012.xlsx').quoteData
    const source = changedLegacy(sheets => { Object.assign(sheets[0]!.rows[28]!, { 1: '其他外购', 2: description }) })
    const result = convertYinhuiInternalQuote(source, '银辉00012.xlsx')
    const line = result.quoteData.packagingRows.find(r => r.source === '明细!D29')!
    expect(line).toMatchObject({ description, internalHkd: 1, amountHkd: 1.1, quantity: description.includes('*2pcs') ? 2 : 1 })
    expect(result.quoteData.mechanical).toHaveLength(0)
    expect(yinhuiTotals(result.quoteData).exFactory).toBeCloseTo(yinhuiTotals(before).exFactory, 8)
    const output = parseXlsxWorkbook(buffer(createYinhuiCustomerQuoteWorkbook(result, template)))
    expect(output.sheets[1]!.rows.flat()).toContain(description)
    expect(output.sheets[2]!.rows.flat()).not.toContain(description)
  })
  it.each(Object.keys(YINHUI_PROFILES) as Array<keyof typeof YINHUI_PROFILES>)('exports 20FT, 40HQ and RMB independently in %s', profile => {
    const result = convertYinhuiInternalQuote(legacy(), '银辉00012.xlsx')
    Object.assign(result.quoteData, {templateId:profile,freight20FtHkd:1.0362,freight40HqHkd:.2235,freightLocalHkd:1.2186,domesticPriceRmb:55.615})
    if (profile === '81283' || profile === '89127') {
      const first = result.quoteData.tools[0]!
      const weights = profile === '81283' ? {0:152.8,5:38.8,11:5.8} : {0:197,4:164,6:108}
      result.quoteData.tools = Array.from({length:25}, (_, i) => ({...first, weightG: (weights as Record<number,number>)[i] || 0, laborHkd: i ? 0 : first.laborHkd}))
    }
    const variant = buffer(readFileSync(`public/templates/${YINHUI_PROFILES[profile].file}`))
    const bytes = buffer(createYinhuiCustomerQuoteWorkbook(result, variant))
    if (process.env.YINHUI_FEEDBACK_OUTPUT) writeFileSync(`${process.env.YINHUI_FEEDBACK_OUTPUT}/${profile}.xlsx`, new Uint8Array(bytes))
    const read = parseXlsxWorkbook(bytes, {includeFormulas:true}); const summary = read.sheets[0]!
    expect(summary.rows[32]![9]).toBe(55.615)
    expect(summary.rows[32]![10]).toBe('')
    expect(summary.cellFormulas?.J33).toBeUndefined()
    expect(summary.rows[34]![9]).toBeCloseTo(yinhuiTotals(result.quoteData).exFactory + 1.0362)
    expect(summary.rows[36]![9]).toBeCloseTo(yinhuiTotals(result.quoteData).exFactory + .2235)
    expect(summary.rows[36]![1]).toBe('FOB YT FCL 40HQ')
    expect(summary.rows[37]![3]).toBe(parseXlsxWorkbook(variant).sheets[0]!.rows[37]![3])
    expectRmbStyleExtension(bytes, variant)
    expect(formulaAndStyle(bytes)).toEqual(formulaAndStyle(variant))
  }, 15000)
  it('exports parsed quantities and divided unit costs with the same row total', () => {
    const source = changedLegacy(sheets => { sheets[0]!.rows[28]![2] = 'Screw 2x8mm *16pcs' })
    const result = convertYinhuiInternalQuote(source, '银辉00012.xlsx')
    const read = parseXlsxWorkbook(buffer(createYinhuiCustomerQuoteWorkbook(result, template)))
    const row = read.sheets[2]!.rows.find(r => r[1] === 'Screw 2x8mm *16pcs')!
    expect(row[7]).toBe(16); expect(row[8]).toBeCloseTo(1.1 / 16); expect(row[9]).toBeCloseTo(1.1)
  })
  it('uses maintained material, labor and detail rates once for each conversion', () => {
    const definition = JSON.parse(readFileSync('shared/customerPriceDefaults.json', 'utf8')).yinhui
    const pricing: CustomerPricingSettings = { factory_id: 'huaxing', customer_id: 'yinhui', revision: 1, snapshot_id: 'y1', materials: definition.materials, rates: Object.fromEntries(Object.entries(definition.rates).map(([k,v]) => [k,(v as {value:number}).value])), texts: {}, updated_at: '', updated_by_name: '' }
    pricing.materials.find(m => m.material === 'ABS')!.price = 20
    pricing.rates.material_multiplier = 1.1; pricing.rates.injection_multiplier = 1.3; pricing.rates.detail_multiplier = 1.2
    const before = convertYinhuiP4InternalQuote(p4(), 'a.xlsx').quoteData
    const after = convertYinhuiP4InternalQuote(p4(), 'a.xlsx', pricing).quoteData
    expect(yinhuiMaterialPrice(after, 'ABS')).toBe(22)
    expect(after.tools[0]!.laborHkd).toBeCloseTo(before.tools[0]!.laborHkd * 1.3)
    expect(after.mechanical[0]!.amountHkd).toBeCloseTo(before.mechanical[0]!.amountHkd * 1.2)
    expect(convertYinhuiP4InternalQuote(p4(), 'b.xlsx').quoteData.mechanical).toEqual(before.mechanical)
  })

  it.each(['legacy', 'P4'])('exports source Chinese Tool Plan names with the existing format and amounts from %s', source => {
    const name = '上蓋 ABS 4.0mm'
    const artifact = p4()
    artifact.productName = '#00012 Sample Robot'
    const baseline = source === 'legacy' ? convertYinhuiInternalQuote(legacy(), '银辉00012.xlsx') : convertYinhuiP4InternalQuote(artifact, '银辉00012.xlsx')
    const lines = artifact.sections.molding.calculation.line_breakdown as Array<Record<string, unknown>>
    lines[0]!.item = name
    const result = source === 'legacy' ? convertYinhuiInternalQuote(changedLegacy(sheets => {
      sheets[0]!.rows[11]![2] = `${name}*1`
      sheets[1]!.rows[3]![1] = name
    }), '银辉00012.xlsx') : convertYinhuiP4InternalQuote(artifact, '银辉00012.xlsx')
    expect(result.quoteData.tools[0]!.description).toBe(name)
    expect(result.quoteData.tools).toEqual(baseline.quoteData.tools.map(row => ({ ...row, description: name })))
    expect(yinhuiTotals(result.quoteData)).toEqual(yinhuiTotals(baseline.quoteData))
    expect(() => validateYinhuiExport(result.quoteData)).not.toThrow()
    const output = buffer(createYinhuiCustomerQuoteWorkbook(result, template))
    expect(formulaAndStyle(output)).toEqual(formulaAndStyle(template))
    const parsed = parseXlsxWorkbook(output)
    expect(parsed.sheets.flatMap(sheet => sheet.rows.flat())).toContain(name)
    expect(parsed.sheets[0]!.rows[31]![9]).toBeCloseTo(yinhuiTotals(baseline.quoteData).exFactory, 6)
  }, 15000)
  it('preserves Chinese BOM descriptions from approved P4 data through export', () => {
    const artifact = p4()
    artifact.productName = '#00012 Sample Robot'
    const lines = artifact.sections.engineering.calculation.line_breakdown as Array<Record<string, unknown>>
    lines[0]!.item = '螺丝 Φ2.0x6PB 黑色（2PCS）'
    const result = convertYinhuiP4InternalQuote(artifact, '银辉00012.xlsx')
    expect(result.quoteData.mechanical[0]).toMatchObject({ description: '螺丝 Φ2.0x6PB 黑色（2PCS）', quantity: 2, amountHkd: 1.2 })
    const output = parseXlsxWorkbook(buffer(createYinhuiCustomerQuoteWorkbook(result, template)))
    expect(output.sheets[2]!.rows.flat()).toContain('螺丝 Φ2.0x6PB 黑色（2PCS）')
    expect(output.sheets[0]!.rows[31]![9]).toBeCloseTo(yinhuiTotals(result.quoteData).exFactory, 6)
  }, 15000)
  it('maps source amounts and quantities, uses Silverlit resin prices, and routes packing separately', () => {
    const result = convertYinhuiInternalQuote(legacy(), '银辉00012.xlsx'); const d = result.quoteData
    expect(d.model).toBe('00012'); expect(d.moq).toBe(5000)
    expect(d.mechanical[0]).toMatchObject({quantity:2,amountHkd:1.1,description:'螺丝M2(2PCS)'})
    expect(d.electronic[0]?.amountHkd).toBe(5.25)
    expect(d.assemblyHkd).toBeCloseTo(3.3,8); expect(d.packagingLaborHkd).toBe(1.1)
    expect(d.packagingRows[0]?.description).toBe('彩盒')
    expect(yinhuiTotals(d).plastic).toBe(1.565)
    expect(d.freightFclHkd).toBe(1.2); expect(d.freightLclHkd).toBe(2.3)
    expect(yinhuiTotals(d).exFactory).toBeCloseTo(20.965, 6)
  })
  it('preserves customer formulas and formatting except the approved H32 fee term in J32', () => {
    const result = convertYinhuiInternalQuote(legacy(), '银辉00012.xlsx')
    const out = buffer(createYinhuiCustomerQuoteWorkbook(result, template))
    expect(formulaAndStyle(out)).toEqual(formulaAndStyle(template))
    expectRmbStyleExtension(out, template)
    const read = parseXlsxWorkbook(out)
    expect(read.sheets.map(s => s.name)).toEqual(YINHUI_SHEET_NAMES)
    expect(read.sheets[2]!.rows.flat()).toContain('螺丝M2(2PCS)')
    expect(read.sheets[1]!.rows[32]!.slice(1, 5)).toEqual(['彩盒', 10, 20, 30])
    expect(read.sheets[0]?.rows[11]?.[0]).toBe(1)
    expect(read.sheets[0]?.rows[43]?.[16]).toBe('in')
    expect(read.sheets[0]?.rows[37]?.[3]).toBe('30 days')
    expect(read.sheets[0]?.rows[31]?.[9]).toBeCloseTo(yinhuiTotals(result.quoteData).exFactory,6)
    expect(parseXlsxWorkbook(out, {includeFormulas:true}).sheets[0]?.cellFormulas?.J32).toBe('J30-J31+H32')
    expect(read.sheets[0]?.rows[31]?.[7]).toBe(.1)
    expect(read.sheets[0]?.rows[29]?.[9]).toBeCloseTo(20.865,6)
    expect(read.sheets[1]?.rows.flat().join(' ')).not.toContain('Documents / Customs Fee')
    expect(read.sheets[0]?.rows[33]?.[9]).toBeCloseTo(yinhuiTotals(result.quoteData).lcl!,6)
    expect(read.sheets[3]?.rows[65]?.[10]).toBe(0)
    expect(read.sheets[0]?.rows[32]?.[8]).toBe('') // missing optional routes stay blank
  }, 15_000)
  it('does not export source supplier sheets, sample product data, comments or external links', () => {
    const result = convertYinhuiInternalQuote(legacy(), '银辉00012.xlsx')
    const out = unzipSync(createYinhuiCustomerQuoteWorkbook(result, template))
    expect(Object.keys(out).join(' ')).not.toMatch(/comments|externalLink|sharedStrings|vmlDrawing|calcChain/)
    const content = Object.values(out).map(bytes => strFromU8(bytes)).join('\n')
    expect(content).not.toMatch(/PRIVATE SUPPLIER|contact@example|Robo Rapidfire|88538|88528|采购利润/)
    expect(sanitizeYinhuiTemplate(template)).toBeTruthy()
  })
  it.each([['missing cache', {internal:'#VALUE!'}],['invalid resin cell', {material:'#VALUE!'}],['unmapped cost', {category:'电镀'}]])('blocks %s instead of silently using zero', (_, options) => {
    expect(() => convertYinhuiInternalQuote(legacy(options), '银辉00012.xlsx')).toThrow()
  })
  it.each([['ABS',15.65],['TPR',18.8],['PP',12.6],['POM',34.07],['C-ABS',24],[' c – abs料 ',24]] as const)('applies the supplied %s price to the material cell and 100g cost', (resin, price) => {
    const result = convertYinhuiInternalQuote(legacy({material:resin}), '银辉00012.xlsx')
    const output = buffer(createYinhuiCustomerQuoteWorkbook(result, template))
    const rows = parseXlsxWorkbook(output).sheets[4]!.rows
    expect(rows[7]?.[14]).toBe(price)
    expect(rows[7]?.[15]).toBeCloseTo(price / 10, 8)
    expect(yinhuiTotals(result.quoteData).missingMaterialPrices).toEqual([])
    expect(buildYinhuiCustomerQuoteFileName(result)).not.toContain('待补料价')
  })
  it.each(['standard','88636','89115','89275'] as const)('exports unpriced resin with an explicit acknowledgement and blank price in %s', profile => {
    const result = convertYinhuiInternalQuote(legacy({material:'PA'}), '银辉00012.xlsx')
    result.quoteData.templateId = profile
    result.quoteData.stage = 'R0'
    const variant = buffer(readFileSync(`public/templates/${YINHUI_PROFILES[profile].file}`))
    expect(result.warnings.join(' ')).toMatch(/缺少银辉报客料价：PA/)
    expect(result.sheets[0]?.name).toContain('待补料价')
    expect(yinhuiMaterialPrice(result.quoteData, 'PA')).toBeNull()
    expect(yinhuiTotals(result.quoteData).exFactory).toBeCloseTo(19.4, 6)
    expect(() => validateYinhuiExport(result.quoteData)).not.toThrow()
    expect(() => createYinhuiCustomerQuoteWorkbook(result, variant)).toThrow(/请确认/)
    const output = buffer(createYinhuiCustomerQuoteWorkbook(result, variant, {missingMaterialPricesConfirmed:true}))
    const parsed = parseXlsxWorkbook(output)
    expect(parsed.sheets[4]?.rows[7]?.[8]).toBe('PA')
    expect(parsed.sheets[4]?.rows[7]?.[14]).toBe('') // unknown is blank, never an internal/other-customer price or a zero price
    const toolXml = new DOMParser().parseFromString(strFromU8(unzipSync(new Uint8Array(output))['xl/worksheets/sheet5.xml']!), 'application/xml')
    const priceCell = Array.from(toolXml.getElementsByTagName('c')).find(cell => cell.getAttribute('r') === 'O8')!
    expect(priceCell.childNodes).toHaveLength(0)
    expect(parsed.sheets[4]?.rows[7]?.[15]).toBe(0) // original formula evaluates the still-blank price
    expect(parsed.sheets[0]?.rows[5]?.[2]).toBe('R0 / PRICE PENDING')
    expect(parsed.sheets[0]?.rows[31]?.[9]).toBeCloseTo(19.4, 6)
    expect(formulaAndStyle(output)).toEqual(formulaAndStyle(variant))
    expectRmbStyleExtension(output, variant)
    expect(buildYinhuiCustomerQuoteFileName(result)).toContain('-待补料价.xlsx')
    result.quoteData.freightLclHkd = null
    expect(() => createYinhuiCustomerQuoteWorkbook(result, variant, {missingMaterialPricesConfirmed:true})).toThrow(/运费/)
  })
  it('keeps known material costs and deduplicates repeated missing resin warnings', () => {
    const input = changedLegacy(sheets => {
      sheets.splice(1,1)
      sheets[0]!.rows[12] = [null,null,'Cover*1','PA',20,null,null,null,null,null,null,1]
      sheets[0]!.rows[13] = [null,null,'Handle*1','PA',30,null,null,null,null,null,null,1]
    })
    const result = convertYinhuiInternalQuote(input, '银辉00012.xlsx')
    expect(yinhuiTotals(result.quoteData)).toMatchObject({plastic:1.565,missingMaterialPrices:['PA']})
    const output = parseXlsxWorkbook(buffer(createYinhuiCustomerQuoteWorkbook(result, template, {missingMaterialPricesConfirmed:true})))
    expect(output.sheets[4]?.rows[7]?.[14]).toBe(15.65)
    expect(output.sheets[4]?.rows[8]?.[14]).toBe('')
    expect(output.sheets[4]?.rows[9]?.[14]).toBe('')
    expect(result.warnings.filter(w => w.startsWith('缺少银辉报客料价：'))).toHaveLength(1)
  })
  it('accepts Chinese BOM names and zero freight while requiring valid names and explicit freight', () => {
    const d = convertYinhuiInternalQuote(legacy(), '银辉00012.xlsx').quoteData
    d.freightLclHkd = null; expect(() => validateYinhuiExport(d)).toThrow(/运费/)
    d.freightLclHkd = 0; expect(() => validateYinhuiExport(d)).not.toThrow()
    d.mechanical[0]!.description = '螺丝（2PCS）'; expect(() => validateYinhuiExport(d)).not.toThrow()
    d.mechanical[0]!.description = '#VALUE!'; expect(() => validateYinhuiExport(d)).toThrow(/BOM 物料名称/)
    d.mechanical[0]!.description = ''; expect(() => validateYinhuiExport(d)).toThrow(/BOM 物料名称/)
  })
  it('uses main-sheet molding groups without inventing part IDs and applies the selected resin table', () => {
    const input = changedLegacy(sheets => {
      sheets.splice(1, 1)
      sheets[0]!.rows[9]![0] = '#88636 Rescue Bear 银辉'
      sheets[0]!.rows[11]![2] = 'Body*1/Cover*2'
      sheets[0]!.rows[11]![3] = 'TPE'
    })
    const d = convertYinhuiInternalQuote(input, '银辉88636.xlsx').quoteData
    expect(d.templateId).toBe('88636')
    expect(d.tools).toMatchObject([
      { moldNo:'',partNo:'',description:'Body',usage:1,weightG:100,laborHkd:2 },
      { moldNo:'',partNo:'',description:'Cover',usage:2,weightG:0,laborHkd:0 },
    ])
    expect(yinhuiTotals(d).plastic).toBe(1.59)
    expect(yinhuiTotals(convertYinhuiInternalQuote(legacy({material:'TPE'}), '银辉00012.xlsx').quoteData).plastic).toBe(1.59)
  })
  it.each(Object.keys(YINHUI_PROFILES) as Array<keyof typeof YINHUI_PROFILES>)('uses the same customer resin prices in layout %s', profile => {
    const d = convertYinhuiInternalQuote(legacy({material:'PVC'}), '银辉00012.xlsx').quoteData
    d.templateId = profile
    expect(yinhuiTotals(d).plastic).toBeCloseTo(1.716, 8)
    d.tools[0]!.material = 'PP'
    expect(yinhuiTotals(d).plastic).toBe(1.26)
  })
  it('selects the window-box sheet independently of order and reconciles duplicate cm/in dimensions', () => {
    const build = (reverse: boolean, ambiguous = false, duplicate = false) => changedLegacy(sheets => {
      const main = sheets[0]!
      main.name = '明细 (开窗盒)'; main.rows[9]![0] = '#89127 MUSCLE CLASH 银辉'
      main.rows[26]![11] = 50.8; main.rows[26]![12] = 53.34; main.rows[26]![13] = 55.88
      main.rows[29]![10] = '裝箱尺碼：'; main.rows[29]![11] = ambiguous ? 999 : 20; main.rows[29]![12] = 21; main.rows[29]![13] = 22
      const closed = structuredClone(main)
      closed.name = duplicate ? '明细（开窗盒）' : '明细（密封盒）'
      closed.rows[28]![11] = 123
      sheets.splice(reverse ? 1 : 0,0,closed)
    })
    const a = convertYinhuiInternalQuote(build(false), '银辉89127.xlsx').quoteData
    const b = convertYinhuiInternalQuote(build(true), '银辉89127.xlsx').quoteData
    expect(a).toEqual(b)
    expect(a).toMatchObject({model:'89127',packaging:'Window Box',moq:5000,cartonCm:[50.8,53.34,55.88]})
    expect(() => convertYinhuiInternalQuote(build(false,true), '银辉89127.xlsx')).toThrow(/外箱尺寸/)
    expect(() => convertYinhuiInternalQuote(build(false,false,true), '银辉89127.xlsx')).toThrow(/唯一确认/)
  })
  it('blocks inconsistent internal quoted columns instead of guessing which amount is right', () => {
    const input = changedLegacy(sheets => { sheets[0]!.rows[28]![4] = 7 })
    expect(() => convertYinhuiInternalQuote(input,'银辉00012.xlsx')).toThrow(/报客金额与内部金额/)
    const injection = changedLegacy(sheets => { sheets[0]!.rows[11]![9] = 2; sheets[0]!.rows[11]![11] = 3 })
    expect(() => convertYinhuiInternalQuote(injection,'银辉00012.xlsx')).toThrow(/报客啤工与内部啤工/)
  })
  it('takes a side-by-side packaging block from carton formula dependencies, including when it is on the right', () => {
    const parsed = parseXlsxWorkbook(legacy())
    const rows: XlsxCellInput[][] = parsed.sheets[0]!.rows
    rows[26]![15] = '裝箱尺碼：'; rows[26]![16] = 15; rows[26]![17] = 16; rows[26]![18] = 17
    rows[27]![15] = '装箱：'; rows[27]![16] = 8
    rows[28]![15] = 'MOQ:'; rows[28]![16] = 6000
    rows[25]![15] = '彩盒（CM）：'; rows[25]![16] = 10; rows[25]![17] = 11; rows[25]![18] = 12
    rows[29]![3] = {formula:'Q27*R27*S27/2040',value:2}
    const input = () => buffer(createXlsxWorkbook([{name:'明细',rows},parsed.sheets[1]!]))
    const d = convertYinhuiInternalQuote(input(),'银辉00012.xlsx').quoteData
    expect(d.cartonCm).toEqual([15,16,17].map(v => v*2.54))
    expect(d.cartonPack).toBe(8); expect(d.moq).toBe(6000); expect(d.colorBoxCm).toEqual([10,11,12])
    rows[29]![3] = 2
    expect(() => convertYinhuiInternalQuote(input(),'银辉00012.xlsx')).toThrow(/并列外箱方案/)
  })
  it('derives piece usage and cavities from a matching mold plan instead of copying fractional sets into cavities', () => {
    const input = changedLegacy(sheets => {
      sheets.splice(1,1)
      sheets[0]!.rows[11]![2] = 'Body*1/Cover*1'; sheets[0]!.rows[11]![7] = .5
      sheets.push({name:'模具报价',cellFillIds:[],rows:[['#00012'],[null,'M01','Body*1/Cover*1',null,null,null,'ABS',2,.5,72000]]})
    })
    const d = convertYinhuiInternalQuote(input,'银辉00012.xlsx').quoteData
    expect(d.tools).toMatchObject([{usage:2,cavity:1,weightG:100,toolingHkd:72000},{usage:2,cavity:1,weightG:0}])
    expect(yinhuiTotals(d).plastic).toBe(1.565)
  })
  it('detects compact Tool Plan columns and splits one two-material mold into separately matched injection lines', () => {
    const input = changedLegacy(sheets => {
      sheets[0]!.rows[11]![2] = 'Body*1'; sheets[0]!.rows[11]![3] = 'ABS'; sheets[0]!.rows[11]![4] = 100
      sheets[0]!.rows[12] = [null,null,'Cover*1','TPR',20,null,null,null,null,null,null,3]
      sheets[1] = {name:'TOOL PLAN',cellFillIds:[],rows:[
        [],[null,'模號','中文名稱','編號',null,'出模量',null,'單個膠件重量 (g)','膠料'],[],
        [null,'Mold No.','Chinese Name',null,null,'Cavity',' / up','Plastic Wt (g)','Material'],[],
        [null,'NA1XXX','Body','P1',null,2,2,100,'ABS'],
        [null,null,'Cover','P2',null,2,2,20,'TPR'],
      ]}
      sheets.push({name:'模具报价',cellFillIds:[],rows:[['#00012'],[],[null,'M01','Body*2/Cover*2',null,null,null,'ABS',4,2,500]]})
    })
    const result = convertYinhuiInternalQuote(input,'银辉00012.xlsx')
    expect(result.quoteData.tools).toMatchObject([
      {moldNo:'NA1XXX',partNo:'P1',description:'Body',usage:1,cavity:2,weightG:100,material:'ABS',toolingHkd:500},
      {moldNo:'',partNo:'P2',description:'Cover',usage:1,cavity:2,weightG:20,material:'TPR',toolingHkd:0},
    ])
    expect(result.warnings.join(' ')).toMatch(/模具报价 M01 与 Tool Plan NA1XXX 编号不同/)
  })
  it('keeps a zero Qty/Toy Tool Plan row used for a plugged mold cavity', () => {
    const input = changedLegacy(sheets => {
      sheets[1]!.rows.push(['Repeated part alias','Plugged cavity','/',null,'',1,0,100,30,30,2000,2000,10])
    })
    const tools = convertYinhuiInternalQuote(input, '银辉00012.xlsx').quoteData.tools
    expect(tools).toMatchObject([
      {description:'Body',usage:1,weightG:100},
      {description:'Plugged cavity',usage:0,weightG:0},
    ])
  })
  it('retains the 89127 constant-multiplier formulas without doubling the already cumulative source weight', () => {
    const result = convertYinhuiInternalQuote(legacy(), '银辉00012.xlsx')
    result.quoteData.templateId = '89127'
    const item = result.quoteData.tools[0]!
    result.quoteData.tools = Array.from({length:25},(_,i) => ({...item,weightG:i === 0 ? 197 : i === 4 ? 164 : i === 6 ? 108 : 0,laborHkd:i ? 0 : 2}))
    const variant = buffer(readFileSync(`public/templates/${YINHUI_PROFILES['89127'].file}`))
    const out = buffer(createYinhuiCustomerQuoteWorkbook(result,variant))
    expect(formulaAndStyle(out)).toEqual(formulaAndStyle(variant))
    const rows = parseXlsxWorkbook(out).sheets[4]!.rows
    expect(rows[7]?.[7]).toBe(197); expect(rows[11]?.[6]).toBe(82); expect(rows[13]?.[6]).toBe(54)
    result.quoteData.tools[0]!.weightG = 198
    expect(() => createYinhuiCustomerQuoteWorkbook(result,variant)).toThrow(/料重公式/)
  })
  it('adds carton components and fabric, preserves individual battery contacts, and retains compound quantities', () => {
    const input = changedLegacy(sheets => {
      const rows = sheets[0]!.rows
      rows[28]![2] = '螺丝M2(2*2PCS)'
      rows[35] = [null,'纸箱','Cutting Guard',.3,null,null,.315]
      rows[36] = [null,'车衣','车缝（89275）',2,null,null,2.1]
      rows[37] = [null,'电子','电子（89275）',5,null,null,5.25]
      rows[31] = [null,'五金','AA电池正片(1PCS)',.1,.11]
      rows[32] = [null,'五金','AA电池负片(1PCS)',.2,.22]
    })
    const d = convertYinhuiInternalQuote(input, '银辉00012.xlsx').quoteData
    expect(d.carton.amountHkd).toBe(2.515)
    expect(d.fabric).toMatchObject([{description:'车缝（89275）',quantity:1,amountHkd:2.1}])
    expect(d.electronic).toMatchObject([{description:'电子（89275）',quantity:1,amountHkd:5.25}])
    expect(d.mechanical[0]?.quantity).toBe(4)
    expect(d.mechanical.filter(r => /AA电池[正负]片/.test(r.description))).toMatchObject([
      {description:'AA电池正片(1PCS)',quantity:1,amountHkd:.11,source:'明细!D32'},
      {description:'AA电池负片(1PCS)',quantity:1,amountHkd:.22,source:'明细!D33'},
    ])
  })
  it('routes PC and PVC sheet parts to mechanical without changing their source amounts', () => {
    const input = changedLegacy(sheets => {
      const rows = sheets[0]!.rows
      rows[28]![1] = '五金'; rows[28]![2] = '磨砂PC片 0.5*14*25 (1PCS)'; rows[28]![3] = .15; rows[28]![4] = .165
      rows[31] = [null,'五金','印花PVC片 0.3*57.8*115MM (1PCS)',.43,.473]
    })
    const d = convertYinhuiInternalQuote(input, '银辉00012.xlsx').quoteData
    expect(d.mechanical).toMatchObject([
      {description:'磨砂PC片 0.5*14*25 (1PCS)',quantity:1,amountHkd:.165},
      {description:'印花PVC片 0.3*57.8*115MM (1PCS)',quantity:1,amountHkd:.473},
    ])
    expect(d.plastic).toEqual([])
  })
  it('separates an in-block customs fee from packaging, applies its multiplier once, and keeps freight unchanged', () => {
    const input = changedLegacy(sheets => {
      const rows = sheets[0]!.rows
      rows[32] = [null,'报关费','报关费用/文件费/操作费用：',.15,.165]
      rows[42] = []
      rows[24]![4] = '盐田柜'; rows[24]![5] = '盐田散'
      rows[25] = [null,'运费','Freight',0,.2,.3]
    })
    const result = convertYinhuiInternalQuote(input,'银辉00012.xlsx')
    expect(result.quoteData.documentFees).toMatchObject([{amountHkd:.165,internalHkd:.15,source:'明细!D33'}])
    expect(result.quoteData.packagingRows.some(r => /Customs/.test(r.description))).toBe(false)
    expect(result.quoteData.freightFclHkd).toBeCloseTo(.22,8)
    const parsed = parseXlsxWorkbook(buffer(createYinhuiCustomerQuoteWorkbook(result,template)))
    expect(parsed.sheets[0]?.rows[31]?.[7]).toBe(.165)
    expect(parsed.sheets[0]?.rows[31]?.[9]).toBeCloseTo(19.93,8)
    expect(parsed.sheets[0]?.rows[29]?.[9]).toBeCloseTo(19.765,8)
    expect(result.sheets[0]?.details.find(r => r.description === 'Documents / Customs Fee')?.customerPriceHkd).toBe(.165)
    result.quoteData.documentFees![0]!.amountHkd = -1
    expect(() => validateYinhuiExport(result.quoteData)).toThrow(/金额/)
  })
  it('uses the 88753 customer layout for 30 mechanical lines and both battery information rows', () => {
    const result = convertYinhuiInternalQuote(legacy(),'银辉00012.xlsx')
    result.quoteData.templateId = '88753'
    result.quoteData.mechanical = Array.from({length:30},(_,i) => ({description:`Part ${i+1}`,source:`test!${i}`,quantity:1,amountHkd:.1,internalHkd:.09}))
    result.quoteData.electronic.push({description:'Rechargeable Battery',source:'test',quantity:1,amountHkd:2,internalHkd:1,isBattery:true})
    result.quoteData.adaptor = 'not included'; result.quoteData.tryMe = 'NO'
    const variant = buffer(readFileSync(`public/templates/${YINHUI_PROFILES['88753'].file}`))
    const out = buffer(createYinhuiCustomerQuoteWorkbook(result,variant))
    const read = parseXlsxWorkbook(out)
    expect(read.sheets[2]?.rows[47]?.[1]).toBe('Part 30')
    expect(read.sheets[2]?.rows[17]?.[10]).toBeCloseTo(3,8)
    expect(read.sheets[0]?.rows[56]?.[5]).toBe('Battery (2PCS)')
    expect(read.sheets[0]?.rows[57]?.[5]).toBe('Rechargeable Battery')
    expect(read.sheets[0]?.rows[58]?.[3]).toBe('not included')
    expect(read.sheets[0]?.rows[59]?.[3]).toBe('NO')
    expect(formulaAndStyle(out)).toEqual(formulaAndStyle(variant))
    expect(() => createYinhuiCustomerQuoteWorkbook(result,template)).not.toThrow()
    const clean = parseXlsxWorkbook(buffer(sanitizeYinhuiTemplate(variant)))
    expect(clean.sheets[0]?.rows[57]?.[5]).not.toContain('Battery 4PCS')
  })
  it('extends mechanical rows with matching styles and updates subtotal, shared and cross-sheet formulas', () => {
    const expanded = buffer(sanitizeYinhuiTemplate(template,{mechanicalCapacity:33}))
    const result = convertYinhuiInternalQuote(legacy(),'银辉00012.xlsx')
    result.quoteData.mechanical = Array.from({length:33},(_,i) => ({description:`Part ${i+1}`,source:'test',quantity:2,amountHkd:.1,internalHkd:.09}))
    const output = buffer(createYinhuiCustomerQuoteWorkbook(result,template))
    const read = parseXlsxWorkbook(output,{includeFormulas:true})
    expect(read.sheets[2]?.rows[17]?.[10]).toBeCloseTo(3.3,8)
    expect(read.sheets[2]?.rows.slice(18,51).map(row => row[1])).toEqual(result.quoteData.mechanical.map(row => row.description))
    expect(read.sheets[2]?.cellFormulas?.K18).toBe('SUM(J19:J51)')
    expect(read.sheets[2]?.cellFormulas?.J51).toBe('I51*H51')
    expect(read.sheets[0]?.cellFormulas?.H15).toBe("'BOM (1)'!K52")
    expect(read.sheets[0]?.rows[31]?.[9]).toBeCloseTo(yinhuiTotals(result.quoteData).exFactory,8)
    expect(formulaAndStyle(output)).toEqual(formulaAndStyle(expanded))
    const beforeZip = unzipSync(new Uint8Array(template))
    const afterZip = unzipSync(new Uint8Array(output))
    const doc = (bytes: Uint8Array) => new DOMParser().parseFromString(strFromU8(bytes), 'application/xml')
    const before = doc(beforeZip['xl/worksheets/sheet3.xml']!)
    const after = doc(afterZip['xl/worksheets/sheet3.xml']!)
    const cells = (document: Document, row: number) => Array.from(document.getElementsByTagName('c')).filter(c => Number(c.getAttribute('r')!.match(/\d+/)![0]) === row).map(c => [c.getAttribute('r')!.replace(/\d+$/, ''), c.getAttribute('s')])
    expect(cells(after, 51)).toEqual(cells(before, 45))
    expect(after.getElementsByTagName('dimension')[0]!.getAttribute('ref')).toBe(before.getElementsByTagName('dimension')[0]!.getAttribute('ref')!.replace(/(\d+)$/, n => String(Number(n) + 6)))
    const printArea = (bytes: Uint8Array) => Array.from(doc(bytes).getElementsByTagName('definedName')).find(n => n.getAttribute('name') === '_xlnm.Print_Area' && n.getAttribute('localSheetId') === '2')!.textContent!
    expect(printArea(afterZip['xl/workbook.xml']!)).toBe(printArea(beforeZip['xl/workbook.xml']!).replace(/(\d+)$/, n => String(Number(n) + 6)))
  })
  it.each(Object.keys(YINHUI_PROFILES) as Array<keyof typeof YINHUI_PROFILES>)('can extend %s mechanical layout beyond its original capacity', profile => {
    const variant = buffer(readFileSync(`public/templates/${YINHUI_PROFILES[profile].file}`))
    const before = parseXlsxWorkbook(variant, { includeFormulas: true })
    const output = buffer(sanitizeYinhuiTemplate(variant, { mechanicalCapacity: 38 }))
    const after = parseXlsxWorkbook(output, { includeFormulas: true })
    const heading = after.sheets[2]!.rows.findIndex(row => row[1] === "MECHANICAL MAT'L") + 1
    const electronic = after.sheets[2]!.rows.findIndex(row => row[1] === "ELECTRICAL MAT'L") + 1
    expect(electronic - heading - 1).toBe(38)
    expect(after.sheets[2]!.cellFormulas?.[`K${heading}`]).toBe(`SUM(J${heading + 1}:J${electronic - 1})`)
    expect(after.sheets[0]!.cellFormulas?.H15).toBe(`'BOM (1)'!K${electronic}`)
    expect(after.sheets[3]!.cellFormulas).toEqual(before.sheets[3]!.cellFormulas)
  })
  it('treats a trailing long parenthesized number as a model reference, not BOM quantity', () => {
    const input = changedLegacy(sheets => {
      sheets[0]!.rows[31] = [null,'电子','TX盒子（88753）',5,5.5]
    })
    expect(convertYinhuiInternalQuote(input, '银辉00012.xlsx').quoteData.electronic).toMatchObject([
      {description:'TX盒子（88753）',quantity:1,amountHkd:5.5},
      {description:'Battery (2PCS)',quantity:2,amountHkd:5.25},
    ])
  })
  it('ignores copied cost aliases and machine-cycle numbers instead of treating them as quoted prices', () => {
    const input = changedLegacy(sheets => {
      const rows = sheets[0]!.rows
      for (let r = 27; r <= 32; r++) rows[r]![4] = rows[r]![3]!
      rows[11]![9] = 2; rows[11]![11] = 86400
    })
    const d = convertYinhuiInternalQuote(input, '银辉00012.xlsx').quoteData
    expect(d.tools[0]?.laborHkd).toBe(2.2)
    expect(d.assemblyHkd).toBeCloseTo(3.3, 8)
    expect(d.carton.amountHkd).toBe(2.2)
  })
  it('rejects a freight amount smaller than the separately included document fee', () => {
    const input = changedLegacy(sheets => {
      const rows = sheets[0]!.rows
      rows[24]![4] = '盐田柜'
      rows[25] = [null,'运费','Freight',0,.01]
    })
    expect(() => convertYinhuiInternalQuote(input, '银辉00012.xlsx')).toThrow(/运费扣除/)
  })
  it('does not mistake a later subtotal and final FCL/LCL prices for document fee and freight', () => {
    const input = changedLegacy(sheets => {
      const rows = sheets[0]!.rows
      rows[24]![4] = '盐田柜'; rows[24]![5] = '盐田散'
      rows[25] = [null,'运费','Freight',0,.2,.3]
      rows[42] = [] // no independently labelled document/customs fee
      rows[43] = [null,null,null,null,'FCL','LCL']
      rows[44] = [null,null,'电子部分小计',33.89,9.8,9.9]
    })
    const d = convertYinhuiInternalQuote(input, '银辉00012.xlsx').quoteData
    expect(d.freightFclHkd).toBeCloseTo(.22, 8)
    expect(d.freightLclHkd).toBeCloseTo(.33, 8)
    expect(d.packagingRows.some(r => r.description === 'Documents / Customs Fee')).toBe(false)
  })
  it.each(['88636','89115','89275'] as const)('retains the %s variant formulas and layout while recalculating changed costs', (profile) => {
    const result = convertYinhuiInternalQuote(legacy(), '银辉00012.xlsx')
    result.quoteData.templateId = profile
    result.quoteData.fabric = [{description:'车缝（89275）',source:'test',quantity:1,amountHkd:2,internalHkd:1}]
    const variant = buffer(readFileSync(`public/templates/${YINHUI_PROFILES[profile].file}`))
    const out = buffer(createYinhuiCustomerQuoteWorkbook(result, variant))
    expect(formulaAndStyle(out)).toEqual(formulaAndStyle(variant))
    expectRmbStyleExtension(out, variant)
    expect(parseXlsxWorkbook(out).sheets[0]?.rows[31]?.[9]).toBeCloseTo(yinhuiTotals(result.quoteData).exFactory, 6)
  })
  it('blocks changed weights when the 81283 reference formula contains a fixed weight constant', () => {
    const result = convertYinhuiInternalQuote(legacy(), '银辉00012.xlsx')
    result.quoteData.templateId = '81283'
    const variant = buffer(readFileSync(`public/templates/${YINHUI_PROFILES['81283'].file}`))
    expect(() => createYinhuiCustomerQuoteWorkbook(result,variant)).toThrow(/料重公式/)
  })
  it('can skip huge formatted-only sheets and cells without moving cached values or formulas', () => {
    const input = buffer(createXlsxWorkbook([
      {name:'明细',rows:[['text',null,{formula:'1+2',value:3}],[],[null,'last']]},
      {name:'Unused',rows:[['private']]},
    ]))
    const selected = parseXlsxWorkbook(input,{sheetNames:['明细'],valuesOnly:true})
    expect(selected.sheets).toEqual(parseXlsxWorkbook(input).sheets.filter(s => s.name === '明细'))
    expect(selected.sheets[0]?.rows[0]?.[2]).toBe(3)
    expect(selected.sheets[0]?.rows[2]?.[1]).toBe('last')
  })
  it('maps approved P4 calculations including manual assembly and detached multipliers', () => {
    const result = convertYinhuiP4InternalQuote(p4(), 'approved.xlsx')
    expect(result.quoteData.mechanical[0]?.amountHkd).toBe(1.2)
    expect(result.quoteData.assemblyHkd).toBe(2.2)
    expect(result.quoteData.freightFclHkd).toBe(1.1)
    expect(result.quoteData.internalTotalHkd).toBeCloseTo(10, 6)
    result.quoteData.model = 'P4-001'
    const output = createYinhuiCustomerQuoteWorkbook(result, template)
    expect(parseXlsxWorkbook(buffer(output)).sheets[0]?.rows[31]?.[9]).toBeCloseTo(yinhuiTotals(result.quoteData).exFactory,6)
  })
  it.each(['C-ABS','PA'])('uses the same priced or unpriced %s flow for approved P4 input', resin => {
    const artifact = p4()
    ;(artifact.sections.molding.calculation.line_breakdown as Array<Record<string,unknown>>)[0]!.material = resin
    const result = convertYinhuiP4InternalQuote(artifact, 'approved.xlsx')
    result.quoteData.model = 'P4-001'
    const missing = resin === 'PA'
    expect(yinhuiTotals(result.quoteData).missingMaterialPrices).toEqual(missing ? ['PA'] : [])
    if (missing) expect(() => createYinhuiCustomerQuoteWorkbook(result, template)).toThrow(/请确认/)
    const output = parseXlsxWorkbook(buffer(createYinhuiCustomerQuoteWorkbook(result, template, {missingMaterialPricesConfirmed:missing})))
    expect(output.sheets[4]?.rows[7]?.[14]).toBe(missing ? '' : 24)
    expect(output.sheets[0]?.rows[31]?.[9]).toBeCloseTo(missing ? 8.9 : 11.3, 6)
  })
  it('applies the corrected sheet and fee mapping to approved P4 quotes in the matching gift-box layout', () => {
    const artifact = p4()
    artifact.productName = 'GOAL GO BOT #88753'
    ;(artifact.sections.engineering.calculation.line_breakdown as unknown[]).push({kind:'material',category:'hardware',item:'Frosted PC Sheet',quantity:1,amount_hkd:.5})
    ;(artifact.sections.sales.calculation.line_breakdown as unknown[]).push({kind:'packaging_material',item:'Documents Fee',quantity:1,amount_hkd:.15})
    const result = convertYinhuiP4InternalQuote(artifact, 'approved.xlsx')
    expect(result.quoteData).toMatchObject({templateId:'88753',packaging:'Gift Box'})
    expect(result.quoteData.mechanical).toContainEqual(expect.objectContaining({description:'Frosted PC Sheet',amountHkd:.55}))
    expect(result.quoteData.documentFees).toMatchObject([{amountHkd:.165,source:'业务/Documents Fee'}])
    expect(yinhuiTotals(result.quoteData).packaging).toBeCloseTo(3.3,8)
    const giftTemplate = buffer(readFileSync('public/templates/yinhui-88753-template.bin'))
    const output = parseXlsxWorkbook(buffer(createYinhuiCustomerQuoteWorkbook(result, giftTemplate)))
    expect(output.sheets[0]?.rows[29]?.[9]).toBeCloseTo(11.015,8)
    expect(output.sheets[0]?.rows[31]?.[7]).toBe(.165)
    expect(output.sheets[0]?.rows[31]?.[9]).toBeCloseTo(11.18,8)
  })
  it('keeps P4 customer, factory and unsupported-cost boundaries explicit', () => {
    const a = p4(); a.customer = 'BuzzBee'; expect(() => convertYinhuiP4InternalQuote(a,'a.xlsx')).toThrow(/客户/)
    a.customer = '银辉'; a.factoryAndWorkshop = 'huakang-a'; expect(() => convertYinhuiP4InternalQuote(a,'a.xlsx')).toThrow(/华兴/)
    a.factoryAndWorkshop = 'huaxing'; a.sections.sewing.calculation.totals = {total_hkd:2}; expect(() => convertYinhuiP4InternalQuote(a,'a.xlsx')).toThrow(/尚未覆盖/)
    a.sections.sewing.calculation.totals = {total_hkd:0}
    ;(a.sections.sales.calculation.line_breakdown as unknown[]).push({kind:'sales_testing_fee',total_usd:500,reference_only:true})
    expect(() => convertYinhuiP4InternalQuote(a,'a.xlsx')).toThrow(/测试费/)
    const b = p4(); b.sections.sales.calculation.totals = {additional_tax_hkd:2}
    expect(() => convertYinhuiP4InternalQuote(b,'b.xlsx')).toThrow(/附加税/)
    expect(isYinhuiCustomer('Silverlit')).toBe(true)
  })
})
