import { afterEach, describe, expect, it, vi } from 'vitest'
import * as api from '@/api/shippingMail'
import { http } from '@/lib/http'
import { mailCargoReplaceCount, previewMailCargo } from '../contractMailCargo'
import * as mappings from '../shipmentWeightMappings'
import { cartonRateLabel, shipmentLineCbm } from '../shipmentNumbers'

afterEach(() => vi.restoreAllMocks())
const candidate: api.ShippingMailSoCandidate = {
  id: 'mail-1', batch_id: 'batch', source: 'upload', created_at: '', received_at: '', filename: 'test.xlsx',
  subject: 'test', status: 'pending', contract_no: '001/A', so_number: '0001/X',
}
const signal = new AbortController().signal
const schedule = (code: string, extra: Partial<api.ShippingScheduleRow> = {}) => ({
  contract_no: '001/A', product_code: code, so_number: '', quantity: 100, cartons: 10, packing: 10, gross_weight: 70,
  net_weight: 62, cbm: 8, customer_po: 'PO1', product_name: '排期商品', trading_house: '排期洋行',
  destination_country: '美国', status: 'pending', brand: '排期品牌', ...extra,
}) as api.ShippingScheduleRow
const sizes = [{ customer: '', perCarton: '', dimensions: { cartonLength: 50, cartonWidth: 40, cartonHeight: 30 } }]
function prepare(items: api.ShippingMailCargoFields[], rows: api.ShippingScheduleRow[], fields: api.ShippingMailCargoFields = {}) {
  vi.spyOn(api, 'getShippingMailCargo').mockResolvedValue({ ...candidate, sourceFactoryId: 'huadeng', items, fields })
  vi.spyOn(api, 'getMailScheduleCandidates').mockResolvedValue(rows)
  vi.spyOn(mappings, 'loadWeightCatalog').mockResolvedValue({
    byCode: new Map([['01', [{ grossPerCarton: 5.5, netPerCarton: 4.1, source: '登记', date: '' }]]]),
    sizesByCode: new Map([['01', sizes]]), productsByCode: new Map([['01', { name: '映射商品', packing: 10 }]]), incomplete: false,
  })
}
const preview = () => previewMailCargo('huadeng', [candidate], 'OTHER', true, signal)

describe('所选合同的整组邮件明细', () => {
  it.each(['01-9', '01-1', '01-7/-8', '01-1/-2'])('按清理后的数字货号查询映射，保留邮件明细原号 %s', async code => {
    prepare([{ product_code: code, cartons: 2 }], [])
    const { lines } = await preview()
    expect(lines[0]).toMatchObject({ filingCode: code, name: '映射商品', grossPerCarton: 5.5, coefficient: 10 })
  })

  it('用批次、邮件、合同和 SO 核验响应，越厂或过期直接拒绝', async () => {
    const { batch_id, contract_no, so_number } = candidate
    const get = vi.spyOn(http, 'get')
    for (const changed of [{ sourceFactoryId: 'huaxing' }, { id: 'other' }, { batch_id: 'b' }, { so_number: 'x' }, { contract_no: 'x' }]) {
      get.mockResolvedValueOnce({ data: { ...candidate, sourceFactoryId: 'huadeng', items: [], fields: {}, ...changed } })
      await expect(api.getShippingMailCargo('huadeng', candidate, signal)).rejects.toThrow('不一致')
    }
    expect(get).toHaveBeenCalledWith('/shipping/mail/so-candidates/mail-1', { params: {
      factory_id: 'huadeng', batch_id, contract_no, so_number,
    }, signal })
  })

  it('邮件列出的货号优先，只补本厂同合同同货号和 PO 的空字段，不借用另一货号或另一批数量', async () => {
    prepare([
      { product_code: '01', customer_po: 'PO1', quantity: 20, product_name: '邮件商品', brand: '邮件品牌', country: '英国' },
      { product_code: 'Z', customer_po: '0002', quantity: 0, cartons: 0, coefficient: 24, gross_weight: 0, net_weight: 0 },
    ], [schedule('01', { contract_no: '1/A' }), schedule('01', { customer_po: 'PO2' }),
      schedule('01', { declare_code: 'D-01' }), schedule('02')], { trading_house: '邮件洋行', cbm: 888 })
    const result = await preview()
    expect(result.lines).toHaveLength(2)
    expect(result.lines[0]).toMatchObject({
      so: '0001/X', contract: '001/A', filingCode: '01', name: '邮件商品', declareCode: 'D-01',
      brand: '邮件品牌', po: 'PO1', country: '英国', tradingHouse: '邮件洋行', quantity: 20, coefficient: 10, cartons: 2,
      grossWeight: 11, netWeight: 8, grossPerCarton: 5.5, netPerCarton: 4.1, cartonDimensions: sizes[0]!.dimensions,
    })
    expect(shipmentLineCbm(result.lines[0]!)).toBeCloseTo(0.12)
    expect(cartonRateLabel(result.lines[0]!)).toBe('2.12')
    expect(result.lines[1]).toMatchObject({ filingCode: 'Z', po: '0002', quantity: 0, cartons: 0, grossWeight: 0, netWeight: 0, cbm: null })
    expect(api.getMailScheduleCandidates).toHaveBeenCalledWith('huadeng', expect.objectContaining({ contract_no: '001/A', truck: true }), signal)
    expect(mappings.loadWeightCatalog).toHaveBeenCalledWith('huadeng')
  })

  it('邮件只有合同和 PO 时展开排期，保留同合同分批行并排除错 PO、空 PO、已取消或已完成的明细', async () => {
    prepare([], [schedule('01'), schedule('01'), schedule('02', { customer_po: '' }), schedule('03', { customer_po: 'PO2' }),
      schedule('04', { status: 'cancelled' }), schedule('05', { status: 'completed' })], { po_no: 'PO1' })
    const result = await preview()
    expect(result.lines.map(line => line.filingCode)).toEqual(['01', '01'])
    expect(result.lines[0]).toMatchObject({ tradingHouse: '排期洋行', name: '排期商品', country: '美国', brand: '排期品牌' })
  })

  it('仅靠合同和货号补齐时，排期参考号不同会提示核对，仍采用邮件 SO', async () => {
    prepare([{ product_code: '01', coefficient: 10 }], [schedule('01', { so_number: 'other', packing: null })])
    const { lines, warnings } = await preview()
    expect(lines[0]).toMatchObject({ so: '0001/X', quantity: 100, coefficient: 10 })
    expect(warnings.join('')).toContain('排期参考号与邮件 SO 不同')
  })

  it('一票分行不能重复补入整票数量、箱数及总重，其他合同的排期不能借用', async () => {
    prepare([{ product_code: '01', cartons: 2 }, { product_code: '01', quantity: 30 }, { product_code: 'B' }],
      [schedule('01'), schedule('B', { contract_no: 'OTHER' })])
    const { lines } = await preview()
    expect(lines.map(row => [row.quantity, row.cartons, row.grossWeight])).toEqual([[20, 2, 11], [30, 3, 17], [null, null, null]])
    expect(lines[2]!.name).toBe('')
  })

  it('保留邮件单箱体积和总重，只有箱数时按装箱数补件数，冲突尺寸不覆盖邮件', async () => {
    prepare([{ product_code: '01', cartons: 2, carton_volume: 3.534, net_weight: 72, gross_per_carton: 51 }], [schedule('01')])
    const { lines, warnings } = await preview()
    expect(lines[0]).toMatchObject({ quantity: 20, grossWeight: 102, netWeight: 72 })
    expect(shipmentLineCbm(lines[0]!)).toBeCloseTo(0.2)
    expect(cartonRateLabel(lines[0]!)).toBe('3.53')
    expect(warnings.join('')).toContain('映射尺寸')
  })

  it('无排期也能读取独立邮件明细及映射，邮件整体体积与外箱计算不同时保留邮件值', async () => {
    prepare([{ product_code: '01', cartons: 4, cbm: 0.55, carton_length: 40, carton_width: 25, carton_height: 20 }], [])
    const { lines } = await preview()
    expect(lines[0]).toMatchObject({ name: '映射商品', quantity: 40, cbmOverride: 0.55 })
    expect(shipmentLineCbm(lines[0]!)).toBe(0.55)
  })

  it.each([[], [{ customer_po: 'P1' }]].map(items => ({ items })))('只有汇总数值的订舱通知仍按待补处理，不能用汇总数清空既有货物 $items', async ({ items }) => {
    prepare(items, [], { gross_weight: 10, cartons: 4 })
    const { lines } = await preview()
    expect(lines[0]).toMatchObject({ headerOnly: true, grossWeight: 10, cartons: 4 })
    expect(mailCargoReplaceCount([{ contract: 'OTHER', filingCode: 'K1', quantity: 37 }], 0, lines)).toBe(0)
  })

  it('订舱通知只有合同与 SO 时可以直接预览，不借用其他合同、不同 PO 或已完成的货物', async () => {
    prepare([], [schedule('01', { contract_no: 'OTHER' }), schedule('02', { status: 'completed' }),
      schedule('03', { customer_po: 'different' })], { customer_po: '007' })
    const result = await preview()
    expect(result.lines).toMatchObject([{
      headerOnly: true, contract: '001/A', so: '0001/X', po: '007', tradingHouse: '', name: '', filingCode: '',
      quantity: null, coefficient: null, cartons: null, grossWeight: null, netWeight: null, cbm: null,
      grossPerCarton: null, netPerCarton: null, brand: '', country: '',
    }])
    expect(mappings.loadWeightCatalog).not.toHaveBeenCalled()
  })

  it('多封邮件共用排期时，保留分别列出的货物，不能把同一批次的总数补给每一封', async () => {
    const second = { ...candidate, id: 'second' }
    prepare([], [schedule('01')])
    vi.mocked(api.getShippingMailCargo).mockImplementation(async (factory, mail) => ({
      ...mail, sourceFactoryId: factory, fields: {},
      items: [{ product_code: '01', ...(mail.id === 'second' ? { quantity: 30 } : {}) }],
    }))
    const result = await previewMailCargo('huadeng', [candidate, second], '', true, signal)
    expect(result.lines.map(line => [line.quantity, line.cartons])).toEqual([[null, null], [30, 3]])
    expect(result.warnings.join('')).toContain('合同和 SO 相同')
    vi.mocked(api.getShippingMailCargo).mockImplementation(async (factory, mail) => ({
      ...mail, sourceFactoryId: factory, fields: {}, items: [],
    }))
    await expect(previewMailCargo('huadeng', [candidate, second], '', true, signal)).rejects.toThrow('重复匹配')
  })

  it('多选时无合同邮件不能借用当前行，排期补合同后也不能覆盖同合同的不同 SO', async () => {
    const unknown = { ...candidate, id: 'unknown', contract_no: '', so_number: 'other' }
    prepare([], [schedule('01')])
    vi.mocked(api.getShippingMailCargo).mockImplementation(async (factory, mail) => ({
      ...mail, sourceFactoryId: factory, fields: {}, items: [{ product_code: '01' }],
    }))
    const batch = () => previewMailCargo('huadeng', [candidate, unknown], '001/A', false, signal)
    await expect(batch()).rejects.toThrow('没有明确合同号')
    vi.mocked(api.getMailScheduleCandidates).mockResolvedValue([schedule('01', { so_number: 'other' })])
    await expect(batch()).rejects.toThrow('只能对应一个 SO')
    expect(mappings.loadWeightCatalog).not.toHaveBeenCalled()
  })

  it('只复用后续连续空白行，已有合同、单独填写的目的国或 SO 和数量为零仍保留', () => {
    const current = { contract: 'OLD', country: '中国', so: 'X' }
    for (const row of [{ contract: 'OLD' }, { contract: '', tradingCompany: 'DK', country: '中国' },
      { contract: '', quantity: 0 }, { contract: '', so: 'X' }, { contract: '', brand: 'B' }]) {
      expect(mailCargoReplaceCount([current, { contract: 'NEW' }, row, { contract: '' }], 0, Array(4).fill({ contract: 'NEW' }))).toBe(2)
    }
    const next = [{ contract: 'A' }, { contract: 'B' }]
    expect(mailCargoReplaceCount([current, { contract: 'A' }], 0, next)).toBe(1)
    expect(mailCargoReplaceCount([current, { contract: 'B' }], 0, next)).toBe(2)
  })
})
