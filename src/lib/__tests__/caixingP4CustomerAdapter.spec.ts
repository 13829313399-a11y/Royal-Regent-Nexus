import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'
import { strFromU8, unzipSync } from 'fflate'
import {
  convertCaixingP4InternalQuote,
  createCaixingCustomerQuoteWorkbook,
  buildCaixingCustomerQuoteFileName,
} from '@/lib/customerPriceConverters/caixing'
import type { CustomerPricingSettings } from '@/lib/customerPriceConverters/pricingSettings'
import type { P4InternalQuoteArtifact, P4SectionCode } from '@/lib/customerPriceConverters/p4Artifact'
import { prepareP4CustomerConversion } from '@/lib/customerPriceConverters/p4CustomerAdapter'
import { createXlsxWorkbook, excelDateSerial, parseXlsxWorkbook, type XlsxCellInput } from '@/lib/customerPriceConverters/xlsxLite'

function asArrayBuffer(bytes: Uint8Array) {
  return bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength) as ArrayBuffer
}

function receiveUnifiedQuote(source: P4InternalQuoteArtifact) {
  const rows: XlsxCellInput[][] = [[], ['结构版本', source.structuredDataSchemaVersion],
    ['记录类型', '分段代码', '分段名称', '状态', 'revision', '计算状态', '依赖状态', '计算hash', '分片序号', '分片总数', 'JSON分片', '是否参与'],
    ['reference_snapshot', 'quote', '参考快照', '', 1, '', '', '', 1, 1, JSON.stringify(source.referenceSnapshot), '否']]
  for (const section of Object.values(source.sections)) {
    for (const key of ['payload', 'calculation'] as const) rows.push([key, section.code, section.name, section.status,
      section.revision, section.calculationStatus, section.dependencyStatus, section.calculationHash, 1, 1, JSON.stringify(section[key]), '是'])
  }
  const bytes = createXlsxWorkbook([
    { name: '报价明细', rows: [[source.productName]] },
    { name: '审批与版本', rows: [[], ['模板版本', source.templateVersion, '公式版本', source.formulaVersion],
      ['参考快照', source.referenceSnapshotId], ['导出阶段', 'P4 最终业务放行'], ['边界说明', '最终业务放行完成，可交接客价转换台']] },
    { name: '结构化数据', rows },
  ])
  const conversion = prepareP4CustomerConversion(asArrayBuffer(bytes), 'released.xlsx', 'caixing',
    { customer: source.customer, quoteNo: source.quoteNo, factoryAndWorkshop: 'huaxing' })
  if (conversion.customerId !== 'caixing') throw new Error('Unexpected customer')
  return conversion.result
}

function caixingPricing(): CustomerPricingSettings {
  const definitions = JSON.parse(readFileSync('shared/customerPriceDefaults.json', 'utf8')).caixing.rates as Record<string, { value: number }>
  return { factory_id: 'huaxing', customer_id: 'caixing', revision: 0, materials: [],
    rates: Object.fromEntries(Object.entries(definitions).map(([key, row]) => [key, row.value])),
    texts: {}, updated_at: '', updated_by_name: '', snapshot_id: 'caixing-test-snapshot' }
}

function artifact(productType: 'plastic' | 'plush' = 'plastic'): P4InternalQuoteArtifact {
  const itemNumber = productType === 'plastic' ? '68963' : '40636'
  const toolCost = productType === 'plastic' ? 53_623.53 : 14_220
  const processType = productType === 'plastic' ? 'IN' : 'RC'
  const section = (
    code: P4SectionCode,
    payload: Record<string, unknown>,
    calculation: Record<string, unknown> = {},
  ) => ({
    code, name: code, status: 'approved', revision: 2, calculationStatus: 'valid', dependencyStatus: 'current', calculationHash: `${code}-hash`, isRequired: true, payload,
    calculation: { ...calculation, calculation_hash: `${code}-hash`, formula_version: 'rr2-2026-v1', reference_snapshot_id: 'IQREF-L5-4' },
  })
  return {
    templateVersion: 'internal-quote-p4-v2',
    structuredDataSchemaVersion: 'internal-quote-structured-data-v1',
    quoteNo: `IQ-L5-4-${productType}`,
    versionLabel: 'V1',
    customer: '彩星',
    quantity: 3000,
    productName: productType === 'plastic' ? 'Transforming Power Sword' : 'Bijou Big Beats',
    factoryAndWorkshop: 'huaxing/华兴',
    formulaVersion: 'rr2-2026-v1',
    referenceSnapshotId: 'IQREF-L5-4',
    referenceSnapshot: { fx: { hkd_usd: 7.8 } },
    sections: {
      sales: section('sales', {
        paper_price_factor: 2.75,
        testing_fee_total_usd: 1500,
        testing_fee_moqs: [3000, 5000, 10000],
        packaging_materials: [
          { item: '彩盒', specification: '四彩印刷', category: 'color_box_inner_card', quantity: 1, unit_price_hkd: 1.2, unit_price_source_currency: 'HKD', tax_rate_percent: 13 },
        ],
        cartons: [{
          item: '主纸箱',
          length_in: productType === 'plastic' ? 13 : 10.5,
          width_in: productType === 'plastic' ? 11 : 8.375,
          height_in: productType === 'plastic' ? 9.5 : 9.25,
          qty_per_carton: 4,
          flat_cards: [],
        }],
        shipping: {
          markup_tiers: [
            { moq: 3000, markup_x: 1.18 },
            { moq: 5000, markup_x: 1.17 },
            { moq: 10000, markup_x: 1.15 },
          ],
          selected_markup_moq: 5000,
          misc_ratio: .02,
        },
        freight_calc: {
          enabled: true,
          hk40: 8000,
          hk20: 7100,
        },
        customer_quote_fields: {
          caixing: {
            product_type: productType,
            item_number: itemNumber,
            item_name: productType === 'plastic' ? 'Transforming Power Sword' : 'Bijou Big Beats',
            quote_date: productType === 'plastic' ? '2026-06-27' : '2026-06-02',
          },
        },
      }, {
        line_breakdown: [
          { kind: 'packaging_material', item: '彩盒', specification: '四彩印刷', category: 'color_box_inner_card', tax_rate_percent: 13, amount_hkd: 1.2 },
          { kind: 'carton', item: '主纸箱', carton_price_hkd: productType === 'plastic' ? 3.913 : 2.426, cuft: productType === 'plastic' ? .786 : .471, qty_per_carton: 4 },
        ],
        totals: { packaging_material_hkd: 1.2, carton_hkd: productType === 'plastic' ? .97825 : .6065 },
      }),
      engineering: section('engineering', {
        materials: [{ item: '标准五金', category: 'hardware', auxiliary_category: '五金', specification: '', quantity: 1, unit_price_hkd: .4, tax_rate_percent: 13 }], cartons: [], amortization_qty: 3000, customer_mold_subsidy_usd: 0,
        molds: [{ item: '客户模具', quantity: 1, cost_rmb: toolCost, caixing_tool_plan_ref: '1', caixing_mold_cost_hkd: toolCost * .94, caixing_customer_mold_cost_hkd: toolCost }],
      }, {
        line_breakdown: [{ kind: 'material', item: '标准五金', category: 'hardware', auxiliary_category: '五金', specification: '', tax_rate_percent: 13, amount_hkd: .4 }],
        totals: { hardware_hkd: .4, total_hkd: .4 },
      }),
      molding: section('molding', {
        injection_lines: [], blow_lines: [],
        caixing_tool_plan_rows: [{ ref_no: '1', process_type: processType, tool_no: 'T-01', tooling_cost_hkd: toolCost, description: productType === 'plastic' ? '剑柄上盖' : '公仔头', sku_no: itemNumber, cavities: productType === 'plastic' ? 2 : 12, up: productType === 'plastic' ? 2 : 12, net_weight_g: productType === 'plastic' ? 120 : 7, material_code: productType === 'plastic' ? 1 : 14, material: productType === 'plastic' ? 'ABS' : 'PVC', color: '', material_cost_hkd: productType === 'plastic' ? 1.98 : .125, machine_size: productType === 'plastic' ? '14' : 'RC', cycle_time_seconds: productType === 'plastic' ? 26 : 155, process_cost_hkd: productType === 'plastic' ? .229 : .36 }],
      }),
      electronic: section('electronic', {}, { line_breakdown: [], totals: { total_hkd: 0 } }),
      painting: section('painting', {}, { line_breakdown: [], totals: { total_hkd: 0 } }),
      slush: section('slush', {}),
      sewing: section('sewing', {}),
      hair: section('hair', {}),
      assembly: section('assembly', {}, { line_breakdown: [], totals: { assembly_hkd: 0, packaging_hkd: 0, total_hkd: 0 } }),
    },
  }
}

describe('Caixing P4 customer adapter', () => {
  it('respects explicit manual references when different molds share a name', () => {
    const source = artifact()
    const rows = source.sections.molding.payload.caixing_tool_plan_rows as Record<string, unknown>[]
    Object.assign(rows[0]!, { ref_no: 'A', tool_no: '', description: '车轮' })
    rows.push({ ...rows[0], ref_no: 'B' })
    source.sections.engineering.payload.molds = ['B', 'A'].map((ref, i) => ({
      mold_id: ref, item: '车轮', caixing_tool_plan_ref: ref, caixing_mold_price_mode: 'manual', caixing_customer_mold_cost_hkd: 200 - 100 * i,
    }))
    const readPrices = () => receiveUnifiedQuote(source).sheets[0].quoteData.injectionRows.map(row => row.customerMoldCostHkd)
    expect(readPrices()).toEqual([100, 200])
    // Older hand-filled plans may carry a shared mold number and unique part names.
    const molds = source.sections.engineering.payload.molds as Record<string, unknown>[]
    Object.assign(molds[0]!, { caixing_tool_plan_ref: '', mold_no: 'X', item: '后轮' })
    Object.assign(molds[1]!, { caixing_tool_plan_ref: '', mold_no: 'X', item: '前轮' })
    Object.assign(rows[0]!, { tool_no: 'X', description: '前轮' })
    Object.assign(rows[1]!, { tool_no: 'X', description: '后轮' })
    expect(readPrices()).toEqual([100, 200])
  })

  it.each(['plastic', 'plush'] as const)('writes the saved engineering amount once in %s Tool Plan E, including waived tooling', (profile) => {
    const source = artifact(profile)
    const toolRows = source.sections.molding.payload.caixing_tool_plan_rows as Record<string, unknown>[]
    toolRows.push({ ...toolRows[0], ref_no: '2' }, { ...toolRows[0], ref_no: '3', tool_no: 'T-02' })
    source.sections.engineering.payload.molds = [
      { mold_no: 'T-02', caixing_mold_price_mode: 'manual', caixing_customer_mold_cost_hkd: '0.0000', caixing_mold_cost_hkd: 999 },
      { mold_no: 'T-01', caixing_mold_price_mode: 'manual', caixing_customer_mold_cost_hkd: '987.6543', cost_rmb: 84 },
    ]
    const template = readFileSync(`public/templates/caixing-${profile}-customer-quote-template.bin`)
    const result = receiveUnifiedQuote(source)
    const book = parseXlsxWorkbook(asArrayBuffer(createCaixingCustomerQuoteWorkbook(result, template)))
    const tool = book.sheets.find(sheet => sheet.name === 'Tool Plan')!
    expect(tool.rows.slice(13, 16).map(row => row[4])).toEqual([987.6543, '', 0])
    const fallback = parseXlsxWorkbook(asArrayBuffer(createCaixingCustomerQuoteWorkbook(result)))
    expect(fallback.sheets.find(sheet => sheet.name === 'Tool Plan')!.rows.slice(5, 8).map(row => row[4])).toEqual([987.6543, '', 0])
  })

  it.each([['plastic', 4], ['plush', 8]] as const)('derives %s Tool Plan from the released molding quotation', (profile, peCode) => {
    const source = artifact(profile)
    const itemNo = '000721'
    const savedHeader = { product_type: profile, item_number: itemNo, item_name: 'Teddy with Cap', quote_date: '2026-12-01' }
    source.sections.sales.payload.customer_quote_fields = { caixing: savedHeader }
    const molding = source.sections.molding
    const injection = { line_id: 'line-a', engineering_mold_id: 'm1', item: '外壳', mold_no: 'T01', material: 'PE', grade: 'A',
      color: '白', cavity: '1出4', sets: 2, net_weight_g: 4.5, target_output: 4800, machine_code: '4A-6A' }
    const blow = { item: '瓶身', material: 'ABS', grade: '750SW', daily_capacity: '6600', output_count: '1出3', estimated_weight_g: 8, labor_hkd: 0.2, burr_hkd: 0.1 }
    molding.payload = { injection_lines: [injection], blow_lines: [blow], caixing_tool_plan_rows: [] }
    source.sections.engineering.payload.molds = [{ mold_id: 'm1', item: '外壳', caixing_tool_plan_ref: 'old-ref',
      caixing_customer_mold_cost_hkd: 2500, caixing_mold_cost_hkd: 1800 },
      { mold_no: 'B02', item: '瓶身', caixing_mold_price_mode: 'auto', caixing_customer_mold_cost_hkd: '1234.5678' }]
    molding.calculation.line_breakdown = [
      { ...injection, kind: 'injection', material_price_hkd_lb: 8, machine_shift_price_hkd: 940 },
      { ...blow, kind: 'blow', material_price_hkd_lb: 8.5, labor_hkd: 0.2, burr_hkd: 0.1 },
    ]
    const secondBlow = { ...blow, item: '盖', daily_capacity: '7200', quantity: 2, labor_hkd: 0.4, burr_hkd: 0.07 }
    molding.payload.blow_lines = [blow, secondBlow]
    ;(molding.calculation.line_breakdown as Record<string, unknown>[]).push({ ...secondBlow, kind: 'blow', material_price_hkd_lb: 8.5 })
    const result = receiveUnifiedQuote(source)
    const template = readFileSync(`public/templates/caixing-${profile}-customer-quote-template.bin`)
    const workbook = parseXlsxWorkbook(asArrayBuffer(createCaixingCustomerQuoteWorkbook(result, template)), { includeFormulas: true })
    const tool = workbook.sheets.find(sheet => sheet.name === 'Tool Plan')!
    const summary = workbook.sheets.find(sheet => sheet.name === 'Summary')!
    expect(summary.rows[2]?.[1]).toBe(itemNo)
    expect(summary.rows[4]?.[1]).toBe(savedHeader.item_name)
    expect(summary.rows[4]?.[6]).toBe(excelDateSerial(new Date(2026, 11, 1)))
    expect(tool.rows[13]?.slice(0, 13)).toEqual([1, 'IN', 'T01', '', 2500, '外壳', itemNo, 4, 2, 4.5, peCode, 'PE', '白'])
    expect(tool.rows[13]?.slice(14, 16)).toEqual([4, 18])
    expect(tool.rows[14]?.slice(5, 12)).toEqual(['瓶身', itemNo, 3, 3, 8, 1, 'ABS'])
    expect(tool.rows[14]?.[4]).toBe(1234.5678)
    expect(tool.rows[14]?.[0]).toBe(2)
    expect(tool.rows[14]?.[1]).toBe('BL')
    expect(tool.rows[14]?.slice(14, 16)).toEqual(['BL', 36])
    expect(tool.rows[14]?.[16]).toBeCloseTo(0.3 / .98)
    expect(tool.rows[15]?.[16]).toBeCloseTo(0.94 / .98)
    expect(tool.cellFormulas?.N16).toContain('*2')
    expect(summary.rows.find(row => row[0] === 'Blow Molding')?.[4]).toBeCloseTo(1.24 / .98)
    expect(summary.rows.some(row => row[6] === 4 && Number(row[7]) > 0)).toBe(true)
    injection.material = 'PVC'
    ;(molding.calculation.line_breakdown as Record<string, unknown>[])[0]!.material = 'PVC'
    expect(() => convertCaixingP4InternalQuote(source, 'released.xlsx')).toThrow('选择')
  })

  it.each([
    ['plastic', 'public/templates/caixing-plastic-customer-quote-template.bin'],
    ['plush', 'public/templates/caixing-plush-customer-quote-template.bin'],
  ] as const)('maps %s metadata and derives the carton from the shared sales section', (productType, templatePath) => {
    const result = convertCaixingP4InternalQuote(artifact(productType), `IQ-L5-4-${productType}.xlsx`)
    expect(result.productType).toBe(productType)
    expect(result.sheets[0].quoteData.metadata.itemNo).toBe(productType === 'plastic' ? '68963' : '40636')
    expect(result.sheets[0].quoteData.metadata.carton).toMatchObject({
      length: productType === 'plastic' ? 13 : 10.5,
      width: productType === 'plastic' ? 11 : 8.375,
      height: productType === 'plastic' ? 9.5 : 9.25,
      cube: productType === 'plastic' ? .786 : .471,
      pcsPerCarton: 4,
      cartonPrice: (productType === 'plastic' ? 3.913 : 2.426) / .98,
    })
    expect(result.sheets[0].quoteData.injectionRows[0]).toMatchObject({
      processType: productType === 'plastic' ? 'IN' : 'RC',
      cycleSeconds: productType === 'plastic' ? 26 : 155,
      customerMoldCostHkd: productType === 'plastic' ? 53_623.53 : 14_220,
    })

    const output = createCaixingCustomerQuoteWorkbook(result, readFileSync(templatePath))
    const workbook = parseXlsxWorkbook(asArrayBuffer(output), { includeFormulas: true })
    const summary = workbook.sheets.find((sheet) => sheet.name === 'Summary')
    const toolPlan = workbook.sheets.find((sheet) => sheet.name === 'Tool Plan')
    const toolRow = toolPlan?.rows.find((row) => row?.[5] === (productType === 'plastic' ? '剑柄上盖' : '公仔头'))
    expect(summary?.rows[2]?.[1]).toBe(productType === 'plastic' ? '68963' : '40636')
    expect(toolRow?.[1]).toBe(productType === 'plastic' ? 'IN' : 'RC')
    expect(toolRow?.[4]).toBe(productType === 'plastic' ? 53_623.53 : 14_220)
    expect(toolRow?.[15]).toBe(productType === 'plastic' ? 26 : 155)
    const customerText = workbook.sheets
      .flatMap((sheet) => sheet.rows)
      .flat()
      .map((value) => String(value ?? ''))
      .join('\n')
    expect(customerText).not.toMatch(/测试费用|吊柜费|报价（MOQ|杂项/)
  }, 30_000)

  it('applies the Caixing process and material output classifications while preserving Packing column B', () => {
    const source = artifact('plastic')
    const toolRows = source.sections.molding.payload.caixing_tool_plan_rows as Array<Record<string, unknown>>
    toolRows.push({
      ref_no: 'B1',
      process_type: 'BL',
      tool_no: '',
      tooling_cost_hkd: 0,
      description: '剑身',
      sku_no: '68963',
      cavities: 1,
      up: 1,
      net_weight_g: 50,
      material_code: 11,
      material: 'LDPE',
      color: '',
      material_cost_hkd: .722,
      machine_size: 'BL',
      cycle_time_seconds: 45,
      process_cost_hkd: 1.4286,
    })
    source.sections.sales.payload.packaging_materials = [
      { item: '利宝', specification: '', category: 'leaflet_manual', quantity: 1, unit_price_hkd: .2353, unit_price_source_currency: 'HKD', tax_rate_percent: 13 },
      { item: '锡线', specification: '', category: 'other_purchase', quantity: 1, unit_price_hkd: .1412, unit_price_source_currency: 'HKD', tax_rate_percent: 0 },
      { item: '胶纸', specification: '', category: 'other_purchase', quantity: 1, unit_price_hkd: .1, unit_price_source_currency: 'HKD', tax_rate_percent: 0 },
      { item: '胶针', specification: '', category: 'other_purchase', quantity: 1, unit_price_hkd: .048, unit_price_source_currency: 'HKD', tax_rate_percent: 0 },
      { item: '彩盒', specification: '', category: 'color_box_inner_card', quantity: 1, unit_price_hkd: 1.2, unit_price_source_currency: 'HKD', tax_rate_percent: 13 },
    ]
    source.sections.sales.calculation.line_breakdown = [
      { kind: 'packaging_material', item: '利宝', category: 'leaflet_manual', tax_rate_percent: 13, amount_hkd: .2353 },
      { kind: 'packaging_material', item: '锡线', category: 'other_purchase', tax_rate_percent: 0, amount_hkd: .1412 },
      { kind: 'packaging_material', item: '胶纸', category: 'other_purchase', tax_rate_percent: 0, amount_hkd: .1 },
      { kind: 'packaging_material', item: '胶针', category: 'other_purchase', tax_rate_percent: 0, amount_hkd: .048 },
      { kind: 'packaging_material', item: '彩盒', category: 'color_box_inner_card', tax_rate_percent: 13, amount_hkd: 1.2 },
      { kind: 'carton', item: '主纸箱', carton_price_hkd: 3.913, cuft: .786, qty_per_carton: 4 },
    ]

    const engineeringMaterials = source.sections.engineering.payload.materials as Array<Record<string, unknown>>
    engineeringMaterials.push({ item: '3A碳性电池', category: 'auxiliary', auxiliary_category: '电池', specification: '', quantity: 1, unit_price_hkd: .84, unit_price_source_currency: 'HKD', tax_rate_percent: 0 })
    const engineeringBreakdown = source.sections.engineering.calculation.line_breakdown as Array<Record<string, unknown>>
    engineeringBreakdown.push({ kind: 'material', item: '3A碳性电池', category: 'auxiliary', auxiliary_category: '电池', specification: '', tax_rate_percent: 0, amount_hkd: .84 })

    source.sections.electronic.payload = {
      quote_mode: 'detail',
      components: [
        { item: 'IC', specification: '', quantity: 1, unit_price_hkd: .6942, tax_rate_percent: 13, children: [] },
        { item: '电子套装含喇叭', specification: '', quantity: 1, unit_price_hkd: 4.337, tax_rate_percent: 13, children: [] },
      ],
    }
    source.sections.electronic.calculation.line_breakdown = [
      { kind: 'electronic_component', item: 'IC', specification: '', tax_rate_percent: 13, amount_hkd: .6942 },
      { kind: 'electronic_component', item: '电子套装含喇叭', specification: '', tax_rate_percent: 13, amount_hkd: 4.337 },
    ]
    source.sections.electronic.calculation.totals = { total_hkd: 5.1339 }

    source.sections.painting.payload = { quote_mode: 'quick', rows: [{ operations: { spray: { quantity: 1, unit_price_hkd: .1 } } }], quick_quote: { spray_labor_hkd: 1.4082, paint_hkd: .2959 } }
    source.sections.painting.calculation.line_breakdown = [
      { kind: 'painting_quick_paint', item: '油漆', amount_hkd: .2959 },
      { kind: 'painting_quick_labor', item: '喷油工', amount_hkd: 1.4082 },
    ]
    source.sections.painting.calculation.totals = { total_hkd: 1.7041 }

    source.sections.assembly.payload = { groups: [] }
    source.sections.assembly.calculation.line_breakdown = [
      { kind: 'assembly_process', group: '主产品', category: 'assembly', process: '装配人工', amount_hkd_pcs: 1.97 },
    ]
    source.sections.assembly.calculation.totals = { assembly_hkd: 1.97, packaging_hkd: 0, total_hkd: 1.97 }

    const result = convertCaixingP4InternalQuote(source, 'classification.xlsx')
    const summaryData = result.sheets[0].quoteData.summary
    expect(summaryData.process.moldingCasting).toBeCloseTo(.229, 6)
    expect(summaryData.process.blowMolding).toBeCloseTo(1.4286, 6)
    expect(summaryData.process.spraying).toBeCloseTo(1.7041 / .98, 4)
    expect(summaryData.process.tampo).toBe(0)
    expect(summaryData.material.specialMaterial).toBeCloseTo(.7084 * 1.02 / .98, 4)
    expect(summaryData.material.electronicMaterial).toBeCloseTo(4.4255 * 1.02 / .98, 4)
    expect(summaryData.material.purchasePart).toBeCloseTo(1.24 * 1.02 / .98, 4)
    expect(summaryData.material.packagingMaterial).toBeCloseTo((.2353 + .1412 + .1 + .048 + 1.2 + 3.913 / 4) * 1.02 / .98, 4)

    const template = readFileSync('public/templates/caixing-plastic-customer-quote-template.bin')
    const output = createCaixingCustomerQuoteWorkbook(result, template)
    const workbook = parseXlsxWorkbook(asArrayBuffer(output), { includeFormulas: true })
    const templateWorkbook = parseXlsxWorkbook(asArrayBuffer(template))
    const summary = workbook.sheets.find((sheet) => sheet.name === 'Summary')
    const elect = workbook.sheets.find((sheet) => sheet.name === 'Elect')
    const purchase = workbook.sheets.find((sheet) => sheet.name === 'purchase')
    const packing = workbook.sheets.find((sheet) => sheet.name === 'Packing')
    const templatePacking = templateWorkbook.sheets.find((sheet) => sheet.name === 'Packing')

    expect(summary?.rows[18]?.[4]).toBeCloseTo(.229, 6)
    expect(summary?.rows[19]?.[4]).toBeCloseTo(1.7041 / .98, 4)
    expect(summary?.rows[19]?.[2]).toBe(1)
    expect(summary?.rows[19]?.[3]).toBeCloseTo(1.7041 / .98, 4)
    expect(summary?.cellFormulas?.E20).toBe('C20*D20')
    expect(summary?.rows[21]?.[4]).toBeCloseTo(1.4286, 6)
    expect(summary?.cellFormulas?.E22).toContain('"BL"')
    expect(elect?.rows[7]?.[1]).toBe('IC')
    expect(elect?.rows[20]?.[1]).toBe('电子套装含喇叭')
    expect(purchase?.rows[8]?.[1]).toBe('3A碳性电池')
    expect(packing?.rows.slice(6, 53).map((row) => row?.[1])).toEqual(
      templatePacking?.rows.slice(6, 53).map((row) => row?.[1]),
    )
    expect(packing?.rows[30]?.[2]).toBe('利宝')
    expect(packing?.rows[33]?.[2]).toBe('胶针')
    expect(packing?.rows[39]?.[2]).toBe('胶纸')
    expect(packing?.rows[42]?.[2]).toBe('锡线')
  }, 30_000)

  it.each(['plastic', 'plush'] as const)('links split operations, groups, rates and expanded %s totals', profile => {
    const source = artifact(profile)
    const { molding, engineering, painting, assembly, sewing } = source.sections
    const line = { line_id: '1', engineering_mold_id: 'm', item: '笔身上下盖', mold_no: 'A1', material: 'ABS',
      grade: '750SW', color: '', cavity: '4', sets: 1, net_weight_g: 16, target_output: 3800, machine_code: '7A-9A' }
    molding.payload = { injection_lines: [line], blow_lines: [] }
    molding.calculation.line_breakdown = [{ ...line, kind: 'injection', material_price_hkd_lb: 7.2, machine_shift_price_hkd: 1050 }]
    engineering.payload.molds = [{ mold_id: 'm', cost_rmb: 840, caixing_customer_mold_cost_hkd: 0 }]
    source.referenceSnapshot = { fx: { rmb_hkd: .84 }, machine_prices: [{ range: '4A-6A', shift_price_hkd: 940 }] }
    const op = (quantity: number, unit_price_hkd: number) => ({ quantity, unit_price_hkd })
    painting.payload = { rows: [
      { operations: { spray: op(7, .1), clamp: op(2, .12), edge: op(1, .13) } },
      { operations: { clamp: op(2, .15), pad_print: op(3, .05), uv: op(1, .2) } },
    ] }
    painting.calculation.totals = { total_hkd: 1.72 }
    const extra = profile === 'plush' ? 5 : 0
    assembly.calculation.group_summaries = [
      { category: 'assembly', group: '笔半成品', amount_hkd_pcs: .57 },
      { category: 'assembly', group: '笔记本半成品', amount_hkd_pcs: 1.14 },
      { category: 'packaging', group: '包装', amount_hkd_pcs: 2.755 },
      ...Array.from({ length: extra }, (_, n) => ({ category: 'packaging', group: '附件' + n, amount_hkd_pcs: .1 })),
    ]
    assembly.calculation.totals = { total_hkd: 4.465 + extra * .1, assembly_hkd: 1.71, packaging_hkd: 2.755 + extra * .1 }
    sewing.calculation.line_breakdown = Array.from({ length: 38 }, (_, index) => ({
      kind: 'sewing_material', category: 'clothes', cost_kind: 'material', item: '胶纸朴' + index, amount_hkd: 1,
    }))
    sewing.calculation.totals = { clothes_hkd: 38 }
    const pricing = caixingPricing()
    const divisor = profile === 'plush' ? .98 : .95
    pricing.rates.machine_utilization_factor = divisor
    pricing.rates.plastic_markup_rate = .18
    const result = convertCaixingP4InternalQuote(source, 'split.xlsx', pricing)
    const bytes = createCaixingCustomerQuoteWorkbook(result, readFileSync('public/templates/caixing-' + profile + '-customer-quote-template.bin'))
    const { sheets } = parseXlsxWorkbook(asArrayBuffer(bytes), { includeFormulas: true })
    const summary = sheets.find(sheet => sheet.name === 'Summary')!
    const tool = sheets.find(sheet => sheet.name === 'Tool Plan')!
    const fabric = sheets.find(sheet => sheet.name === 'Fabric')!
    expect(summary.rows[10]?.[5]).toBe(profile === 'plush' ? .16 : .18)
    expect(summary.rows.slice(19, 24).map(row => row[2])).toEqual([7, 4, 1, 3, 1])
    expect(summary.rows[20]?.[3]).toBeCloseTo(.135 / divisor, 7)
    expect(summary.rows[23]?.[4]).toBeCloseTo(.2 / divisor, 7)
    expect(summary.rows[24]?.[2]).toBeCloseTo(.57 / divisor / 24, 8)
    expect(summary.rows[25]?.[3]).toBe(24)
    expect(summary.rows[26]?.[4]).toBeCloseTo(2.755 / divisor, 7)
    expect(summary.cellFormulas?.F25).toBe('$F$11')
    const factory = 30 + extra
    for (const freight of [factory + 3, factory + 5]) {
      expect(summary.cellFormulas?.['H' + freight]).toContain('G' + freight + '/G$' + factory)
      expect(summary.cellFormulas?.['G' + freight]).toContain('F' + freight + '*B6/B7')
    }
    expect(strFromU8(unzipSync(bytes)['xl/workbook.xml']!)).not.toContain('>#REF!<')
    expect(summary.cellFormulas?.E16).toBe('Fabric!I46')
    expect(fabric.cellFormulas?.I46).toBe('SUM(I8:I45)')
    expect(summary.rows[factory - 3]?.[4]).toBeCloseTo((1.72 + 4.465 + extra * .1 + 1050 / 3800) / divisor, 3)
    expect(tool.rows[13]?.[4]).toBe(1000)
    expect(tool.rows[13]?.slice(7, 11)).toEqual([4, 1, 16, 1])
    expect(tool.rows[13]?.[14]).toBe(7)
    expect(tool.rows[13]?.[15]).toBeCloseTo(86400 / 3800, 7)
    expect(tool.rows[13]?.[16]).toBeCloseTo(1050 / 3800 / divisor, 6)
    expect(tool.cellFormulas?.Q14).toContain(profile === 'plastic' ? 'Summary!$G$41:$H$50' : 'Summary!$G$46:$H$55')
    expect(summary.rows.find(row => row[6] === 4)?.[7]).toBeCloseTo(940 / 24 / divisor, 5)
    painting.calculation.totals = { total_hkd: 1.71 }
    expect(() => convertCaixingP4InternalQuote(source, 'inconsistent.xlsx', pricing)).toThrow('内部核算金额不一致')
  }, 30_000)

  it('keeps historical adopted assembly amounts separately from grouped packaging amounts', () => {
    const source = artifact()
    source.sections.assembly.calculation.line_breakdown = [
      { kind: 'assembly_manual_total', group: '笔', category: 'assembly', amount_hkd_pcs: .57 },
      { kind: 'assembly_process', group: '包装', category: 'packaging', amount_hkd_pcs: .4 },
      { kind: 'assembly_process', group: '包装', category: 'packaging', amount_hkd_pcs: .3 },
    ]
    source.sections.assembly.calculation.totals = { assembly_hkd: .57, packaging_hkd: .7, total_hkd: 1.27 }
    const quote = convertCaixingP4InternalQuote(source, 'manual-group.xlsx').sheets[0]!.quoteData
    expect(quote.summary.process.assemblyLabor).toBeCloseTo(.57 / .98, 4)
    expect(quote.summary.process.packoutLabor).toBeCloseTo(.7 / .98, 4)
    expect(quote.costRows.filter(row => row.customerGroup === 'packout')).toHaveLength(1)
  })

  it('rejects mismatched customer mold prices before consumption', () => {
    const source = artifact()
    const molds = source.sections.engineering.payload.molds as Array<Record<string, unknown>>
    molds[0].caixing_customer_mold_cost_hkd = 1
    expect(() => convertCaixingP4InternalQuote(source, 'bad.xlsx')).toThrow('客户模价不一致')
  })

  it('uses separate plush scrap and markup rules for materials, electronics and sewing labor', () => {
    const source = artifact('plush')
    source.sections.electronic.calculation.line_breakdown = [
      { kind: 'electronic_component', item: 'IC', amount_hkd: 1 },
      { kind: 'electronic_component', item: 'Speaker', amount_hkd: 2 },
    ]
    source.sections.electronic.calculation.totals = { total_hkd: 3 }
    source.sections.sewing.calculation.line_breakdown = [
      { kind: 'sewing_material', category: 'clothes', cost_kind: 'material', item: 'Dress fabric', amount_hkd: 2 },
    ]
    source.sections.sewing.calculation.pricing_breakdown = [
      { kind: 'sewing_labor', category: 'clothes', cost_kind: 'labor', item: 'Sewing labor', amount_hkd: 1 },
    ]
    source.sections.sewing.calculation.totals = { clothes_hkd: 3, hair_hkd: 0 }
    const pricing = caixingPricing()
    const result = convertCaixingP4InternalQuote(source, 'plush.xlsx', pricing)
    const summaryData = result.sheets[0].quoteData.summary
    expect(summaryData.material.specialMaterial).toBeCloseTo(1.02 / .98, 4)
    expect(summaryData.material.electronicMaterial).toBeCloseTo(2.04 / .98, 4)
    expect(summaryData.material.fabric).toBeCloseTo(3.04 / .98, 4)
    const output = createCaixingCustomerQuoteWorkbook(result, readFileSync('public/templates/caixing-plush-customer-quote-template.bin'))
    const workbook = parseXlsxWorkbook(asArrayBuffer(output))
    const summary = workbook.sheets.find((sheet) => sheet.name === 'Summary')!
    const fabric = workbook.sheets.find((sheet) => sheet.name === 'Fabric')!
    expect(summary.rows[11]?.[5]).toBe(0)
    expect(summary.rows[12]?.[5]).toBe(0)
    expect(summary.rows[15]?.[5]).toBe(.16)
    expect(summary.rows[11]?.[6]).toBeCloseTo(1.02 / .98, 4)
    expect(summary.rows[12]?.[6]).toBeCloseTo(2.04 / .98, 4)
    expect(fabric.rows[7]?.[7]).toBe(.02)
    expect(fabric.rows[8]?.[7]).toBe(0)
    expect(summary.rows[32]?.[6]).toBe(summaryData.exFactoryHkd)
  }, 30_000)

  it('converts raw material and machine tariffs once and keeps the template lookup tables in sync', () => {
    const source = artifact('plastic')
    const toolRow = (source.sections.molding.payload.caixing_tool_plan_rows as Array<Record<string, unknown>>)[0]
    toolRow.material_price_hkd_lb = 7.2
    toolRow.machine_daily_hkd = 1000
    toolRow.material_cost_hkd = 0
    toolRow.process_cost_hkd = 0
    ;(source.sections.sales.payload.customer_quote_fields as Record<string, Record<string, unknown>>).caixing.markup_rate_override = .18
    const pricing = caixingPricing()
    const result = convertCaixingP4InternalQuote(source, 'raw.xlsx', pricing)
    const row = result.sheets[0].quoteData.injectionRows[0]
    expect(row.materialUnitPriceHkdKg).toBeCloseTo(7.2 / 454 * 1000 * 1.02, 6)
    expect(row.materialCostHkd).toBeCloseTo(.12 * 7.2 / 454 * 1000 * 1.02 * 1.02, 4)
    expect(row.moldingCostHkd).toBeCloseTo(26 / 3600 * (1000 / 24 / .98) / 2, 4)
    expect(result.sheets[0].quoteData.summary.markupRate).toBe(.18)
    expect(buildCaixingCustomerQuoteFileName(result)).toContain('_V1_')
    const template = readFileSync('public/templates/caixing-plastic-customer-quote-template.bin')
    const output = createCaixingCustomerQuoteWorkbook(result, template)
    const workbook = parseXlsxWorkbook(asArrayBuffer(output), { includeFormulas: true })
    const summary = workbook.sheets.find((sheet) => sheet.name === 'Summary')!
    const toolPlan = workbook.sheets.find((sheet) => sheet.name === 'Tool Plan')!
    expect(summary.rows[10]?.[5]).toBe(.18)
    expect(summary.cellFormulas?.E20).toBe('C20*D20')
    expect(summary.rows[39]?.[5]).toBeCloseTo(row.materialUnitPriceHkdKg!, 5)
    expect(summary.rows[43]?.[7]).toBeCloseTo(row.machineHourlyHkd!, 5)
    expect(toolPlan.rows[13]?.[13]).toBeCloseTo(row.materialCostHkd, 4)
    expect(toolPlan.rows[13]?.[16]).toBeCloseTo(row.moldingCostHkd, 4)
    expect(toolPlan.cellFormulas?.N14).toContain('VLOOKUP(K14,Summary!$C$40:$F$53,4)')
    expect(toolPlan.cellFormulas?.Q14).toContain('VLOOKUP(O14,Summary!$G$40:$H$49,2,FALSE)')
    const firstZip = unzipSync(output)
    const repeatedZip = unzipSync(createCaixingCustomerQuoteWorkbook(result, template))
    expect(Object.keys(repeatedZip)).toEqual(Object.keys(firstZip))
    Object.keys(firstZip).forEach((path) => expect(repeatedZip[path]).toEqual(firstZip[path]))
  }, 30_000)

  it('asks for raw prices when changed conversion factors cannot be applied to manually entered totals', () => {
    const pricing = caixingPricing()
    pricing.rates.material_price_uplift_rate = .03
    expect(() => convertCaixingP4InternalQuote(artifact(), 'missing-raw.xlsx', pricing)).toThrow('缺少内部材料磅价')
    pricing.rates.material_price_uplift_rate = .02
    pricing.rates.machine_utilization_factor = .95
    expect(() => convertCaixingP4InternalQuote(artifact(), 'missing-raw.xlsx', pricing)).toThrow('缺少内部啤机日价')
  })

  it.each(['plush', 'plastic'] as const)('exports whole slush cost once and keeps the selected Fabric breakdown in %s', (profile) => {
    const source = artifact(profile)
    const { engineering, molding, sewing, slush, sales } = source.sections
    engineering.payload.molds = [{ mold_no: 'RC-01', item: '公仔头', caixing_mold_price_mode: 'manual', caixing_customer_mold_cost_hkd: 800 }]
    molding.payload.caixing_tool_plan_rows = []
    source.factoryAndWorkshop = 'huaxing'
    slush.calculation.line_breakdown = [
      { kind: 'slush', item: '公仔头', material: 'PVC', weight_g: 8, quantity: 2, unit_price_hkd: 4.5, amount_hkd: 9 },
    ]
    const common = { kind: 'sewing_material', category: 'clothes', group: '帽子', caixing_plan: '方案 A', caixing_group_en: 'Hat' }
    sewing.calculation.line_breakdown = [
      { ...common, item: '布', caixing_description: 'Cloth', caixing_unit: 'Yd', usage: 2.35, unit_price_hkd: 10, markup: 1.02, amount_hkd: 23.97 },
      { ...common, item: '扣', caixing_description: 'Buttons', caixing_unit: 'Pc', usage: 6, unit_price_hkd: 0, markup: 1.02, amount_hkd: 0 },
      { ...common, item: '人工', cost_kind: 'labor', usage: 1, unit_price_hkd: 9, markup: 1, amount_hkd: 9 },
    ]
    sewing.calculation.totals = { clothes_hkd: 32.97 }
    engineering.calculation.line_breakdown = Array.from({ length: 26 }, (_, i) => ({
      kind: 'material', category: 'auxiliary', item: '配件' + i, quantity: 2, unit: 'Set', amount_hkd: .09,
    }))
    sales.calculation.line_breakdown = [
      { kind: 'packaging_material', category: 'other_purchase', item: '包装胶针', quantity: 5, amount_hkd: .45 },
      { kind: 'packaging_material', item: '窗口盒', specification: '15*22*3“', amount_hkd: .9 },
      { kind: 'carton', item: '主纸箱', qty_per_carton: 4, carton_price_hkd: 9, flat_card_price_hkd: 1.8 },
    ]
    const pricing = caixingPricing()
    pricing.rates.machine_utilization_factor = .9
    const result = convertCaixingP4InternalQuote(source, '58430.xlsx', pricing)
    const { summary } = result.sheets[0].quoteData
    expect(summary.process.moldingCasting).toBe(10)
    expect(summary.material.plasticParts).toBe(0)
    expect(summary.material.specialMaterial).toBe(0)
    expect(summary.material.fabric).toBeCloseTo(32.97 / .9, 4)
    const template = readFileSync(`public/templates/caixing-${profile}-customer-quote-template.bin`)
    const book = parseXlsxWorkbook(asArrayBuffer(createCaixingCustomerQuoteWorkbook(result, template)), { includeFormulas: true })
    const sheet = (name: string) => book.sheets.find(item => item.name.toLowerCase() === name.toLowerCase())!
    const tool = sheet('Tool Plan')
    expect(tool.rows[13]?.[1]).toBe('RC')
    expect(tool.rows[13]?.[4]).toBe(800)
    expect(tool.rows[13]?.[10]).toBe(14)
    expect(tool.rows[13]?.[13]).toBe('')
    expect(tool.rows[13]?.[16]).toBe(10)
    expect(tool.cellFormulas?.N14).toBeUndefined()
    expect(tool.cellFormulas?.Q14).toBeUndefined()
    const fabric = sheet('Fabric')
    expect(fabric.rows[7]?.[1]).toBe('Hat')
    expect(fabric.rows[8]?.slice(1, 6)).toEqual(['Cloth', '', '', 2.35, 'Yd'])
    expect(fabric.rows[8]?.[6]).toBeCloseTo(10 / .9, 6)
    expect(fabric.rows[8]?.[7]).toBeCloseTo(.02)
    expect(fabric.rows[9]?.[6]).toBe(0)
    expect(fabric.rows[10]?.slice(6, 9)).toEqual([10, 0, 10])
    expect(sheet('Purchase').rows[32]?.slice(4, 7)).toEqual([2, 'Set', .05])
    expect(sheet('Summary').cellFormulas?.E14).toContain('!I34')
    expect(sheet('Packing').rows[13]?.slice(6, 10)).toEqual([15, 22, 3, 1])
    expect(sheet('Packing').rows.find(row => row?.[2] === '包装胶针')?.[9]).toBe(5)
    expect(sheet('Packing').rows.find(row => String(row?.[2]).startsWith('平卡'))?.[9]).toBe(.25)
  })

  it('does not guess a fabric scrap allowance from an unsplit sewing total', () => {
    const source = artifact('plush')
    source.sections.sewing.calculation.totals = { clothes_hkd: 3 }
    expect(() => convertCaixingP4InternalQuote(source, 'sewing-total.xlsx', caixingPricing())).toThrow('缺少逐项材料与人工明细')
  })

  it('uses the approved molding calculation raw prices when a Tool Plan row matches one internal part', () => {
    const source = artifact('plastic')
    source.sections.molding.calculation.line_breakdown = [
      { kind: 'injection', item: '剑柄上盖', mold_no: 'T-01', material: 'ABS', net_weight_g: 120,
        material_price_hkd_lb: 7.2, machine_shift_price_hkd: 1000 },
    ]
    const pricing = caixingPricing()
    pricing.rates.material_price_uplift_rate = .03
    pricing.rates.machine_utilization_factor = .95
    const result = convertCaixingP4InternalQuote(source, 'approved-source.xlsx', pricing)
    expect(result.warnings).toEqual([])
    const row = result.sheets[0].quoteData.injectionRows[0]
    expect(row.materialCostHkd).toBeCloseTo(.12 * 7.2 / 454 * 1000 * 1.03 * 1.02, 4)
    expect(row.moldingCostHkd).toBeCloseTo(26 / 3600 * (1000 / 24 / .95) / 2, 4)
  })

  it('calls out a Tool Plan part that cannot be uniquely tied to approved molding prices', () => {
    const source = artifact('plastic')
    source.sections.molding.calculation.line_breakdown = [
      { kind: 'injection', item: '另一零件', mold_no: 'T-02', material: 'ABS', net_weight_g: 10,
        material_price_hkd_lb: 7.2, machine_shift_price_hkd: 1000 },
    ]
    const result = convertCaixingP4InternalQuote(source, 'unmatched.xlsx', caixingPricing())
    expect(result.warnings?.[0]).toContain('未唯一匹配内部啤机明细')
  })

  it('does not use an injection price for an RC tooling row with the same part name', () => {
    const source = artifact('plush')
    source.sections.molding.calculation.line_breakdown = [
      { kind: 'injection', item: '公仔头', mold_no: 'T-01', material: 'PVC', net_weight_g: 7,
        material_price_hkd_lb: 7.2, machine_shift_price_hkd: 1000 },
    ]
    const result = convertCaixingP4InternalQuote(source, 'rc.xlsx', caixingPricing())
    const row = result.sheets[0].quoteData.injectionRows[0]
    expect(row.materialUnitPriceHkdKg).toBeUndefined()
    expect(row.machineHourlyHkd).toBeUndefined()
    expect(row.materialCostHkd).toBe(.125)
    expect(row.moldingCostHkd).toBe(.36)
    expect(result.warnings?.[0]).toContain('未唯一匹配内部啤机明细')
  })

  it('blocks a Tool Plan row whose SKU differs from this quote item', () => {
    const source = artifact('plastic')
    ;(source.sections.molding.payload.caixing_tool_plan_rows as Array<Record<string, unknown>>)[0].sku_no = '68972'
    expect(() => convertCaixingP4InternalQuote(source, 'wrong-sku.xlsx')).toThrow('SKU No. 与本单 Item No. 不一致')
  })

  it('flags sample-specific layouts that are not yet represented by the two base templates', () => {
    const source = artifact('plastic')
    ;(source.sections.sales.payload.customer_quote_fields as Record<string, Record<string, unknown>>).caixing.item_number = '68972'
    ;(source.sections.molding.payload.caixing_tool_plan_rows as Array<Record<string, unknown>>)[0].sku_no = '68972'
    const result = convertCaixingP4InternalQuote(source, '68972.xlsx')
    expect(result.warnings).toEqual([expect.stringContaining('独立行位与说明区')])
  })

  it('requires an integer material code before generating spreadsheet references', () => {
    const source = artifact('plastic')
    ;(source.sections.molding.payload.caixing_tool_plan_rows as Array<Record<string, unknown>>)[0].material_code = 1.5
    expect(() => convertCaixingP4InternalQuote(source, 'fractional-code.xlsx')).toThrow('Material Code 必须是 1 至 14 的整数')
  })

  it('blocks manual amounts that a shared material or machine rate cannot recalculate', () => {
    const source = artifact('plastic')
    const rows = source.sections.molding.payload.caixing_tool_plan_rows as Array<Record<string, unknown>>
    rows.push({ ...rows[0], ref_no: '2', tool_no: 'T-02', tooling_cost_hkd: 0, material_cost_hkd: 1.99 })
    const template = readFileSync('public/templates/caixing-plastic-customer-quote-template.bin')
    const changedMaterial = convertCaixingP4InternalQuote(source, 'changed-material.xlsx')
    expect(() => createCaixingCustomerQuoteWorkbook(changedMaterial, template)).toThrow('料金额与材料编号 1 共用单价重算不一致')
    rows[1].material_cost_hkd = 1.98
    rows[1].process_cost_hkd = .23
    const changedProcess = convertCaixingP4InternalQuote(source, 'changed-process.xlsx')
    expect(() => createCaixingCustomerQuoteWorkbook(changedProcess, template)).toThrow('啤工与机型 14 共用小时价重算不一致')
  })

  it('writes the current material name next to its customer material code', () => {
    const source = artifact('plastic')
    const toolRow = (source.sections.molding.payload.caixing_tool_plan_rows as Array<Record<string, unknown>>)[0]
    toolRow.material_code = 3
    toolRow.material = 'C-ABS'
    toolRow.material_price_hkd_lb = 7.2
    toolRow.machine_size = '18'
    toolRow.machine_daily_hkd = 1000
    const result = convertCaixingP4InternalQuote(source, 'material-code.xlsx', caixingPricing())
    const output = createCaixingCustomerQuoteWorkbook(result, readFileSync('public/templates/caixing-plastic-customer-quote-template.bin'))
    const workbook = parseXlsxWorkbook(asArrayBuffer(output), { includeFormulas: true })
    const summary = workbook.sheets.find((sheet) => sheet.name === 'Summary')!
    const toolPlan = workbook.sheets.find((sheet) => sheet.name === 'Tool Plan')!
    expect(summary.rows[41]?.[3]).toBe('C-ABS')
    expect(summary.rows.slice(39, 49).some((row) => row?.[6] === 18 && Math.abs(Number(row?.[7]) - 1000 / 24 / .98) < .001)).toBe(true)
    expect(toolPlan.cellFormulas?.Q14).toContain('VLOOKUP(O14,Summary!$G$40:$H$49,2,FALSE)')
  })

  it('keeps the original picture anchors for the current product and removes sample product media', () => {
    const template = readFileSync('public/templates/caixing-plastic-customer-quote-template.bin')
    const result = convertCaixingP4InternalQuote(artifact(), 'image.xlsx')
    const png = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/lXcAAAAASUVORK5CYII=', 'base64')
    result.sheets[0].quoteData.image = { bytes: png, extension: 'png' }
    const zip = unzipSync(createCaixingCustomerQuoteWorkbook(result, template))
    expect(Array.from(zip['xl/media/caixing-product.png']!)).toEqual(Array.from(png))
    expect(zip['xl/media/image1.png']).toBeUndefined()
    expect(zip['xl/media/image2.png']).toBeUndefined()
    expect(zip['xl/media/image3.png']).toBeUndefined()
    expect(zip['xl/media/image4.png']).toBeDefined()
    const deco = strFromU8(zip['xl/drawings/drawing1.xml']!)
    const summary = strFromU8(zip['xl/drawings/drawing2.xml']!)
    expect((deco.match(/<xdr:pic>/g) || []).length).toBe(3)
    expect((summary.match(/<xdr:pic>/g) || []).length).toBe(4)
    expect(strFromU8(zip['xl/drawings/_rels/drawing1.xml.rels']!)).toContain('caixing-product.png')
    const withoutImage = convertCaixingP4InternalQuote(artifact(), 'no-image.xlsx')
    const cleanZip = unzipSync(createCaixingCustomerQuoteWorkbook(withoutImage, template))
    expect((strFromU8(cleanZip['xl/drawings/drawing1.xml']!).match(/<xdr:pic>/g) || []).length).toBe(0)
    expect((strFromU8(cleanZip['xl/drawings/drawing2.xml']!).match(/<xdr:pic>/g) || []).length).toBe(1)
  }, 30_000)

  it('extends the plastic Tool Plan without dropping the 68972-size part list', () => {
    const source = artifact('plastic')
    const toolRows = source.sections.molding.payload.caixing_tool_plan_rows as Array<Record<string, unknown>>
    for (let index = 2; index <= 61; index += 1) {
      toolRows.push({ ...toolRows[0], ref_no: String(index), tool_no: '', tooling_cost_hkd: 0,
        description: `Part ${index}`, up: 1, cavities: 1, net_weight_g: 10,
        material_cost_hkd: .165, process_cost_hkd: .458 })
    }
    const result = convertCaixingP4InternalQuote(source, 'many-parts.xlsx', caixingPricing())
    const output = createCaixingCustomerQuoteWorkbook(result, readFileSync('public/templates/caixing-plastic-customer-quote-template.bin'))
    const workbook = parseXlsxWorkbook(asArrayBuffer(output), { includeFormulas: true })
    const tool = workbook.sheets.find((sheet) => sheet.name === 'Tool Plan')!
    const summary = workbook.sheets.find((sheet) => sheet.name === 'Summary')!
    expect(tool.rows[75]?.[5]).toBe('Part 61')
    expect(tool.rows[76]?.[13]).toBeCloseTo(.165 * 17, 4)
    expect(tool.rows[77]?.[13]).toBeCloseTo(result.sheets[0].quoteData.summary.material.plasticParts, 4)
    expect(tool.cellFormulas?.N77).toBe('SUM(N60:N76)')
    expect(tool.cellFormulas?.N78).toBe('N58+N77')
    expect(summary.cellFormulas?.E11).toBe("'Tool Plan'!N78")
    const zip = unzipSync(output)
    expect(strFromU8(zip['xl/workbook.xml']!)).toContain("'Tool Plan'!$A$1:$Q$78")
    const toolXml = strFromU8(zip['xl/worksheets/sheet3.xml']!)
    const rowStyle = (number: number) => toolXml.match(new RegExp(`<c\\b[^>]*r="A${number}"[^>]*s="(\\d+)"`))?.[1]
    expect(rowStyle(76)).toBe(rowStyle(67))
  }, 30_000)
})
