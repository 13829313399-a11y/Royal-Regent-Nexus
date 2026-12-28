import { beforeEach, describe, expect, it, vi } from 'vitest'
import { loadWeightCatalog } from '../shipmentWeightMappings'
import { fetchMappingYear } from '@/api/shippingMail'
import { advanceAuthenticationGeneration } from '@/lib/authenticationGeneration'
import { loadCustomRows, loadDeletedKeys, rowKey, type CodeRow } from '../shippingCodeMappings'
import { reconcileW217MailLines, w217SourceLine } from '../w217SourceLines'
import { cartonCbmFromDimensions, formatCartonCbm, formatCartonCentimeters, mappedCartonDimensions, mappingDimensionFields } from '../cartonDimensions'
import { shipmentAutomaticCbm } from '../shipmentNumbers'

vi.mock('../shippingCodeMappings', async importOriginal => ({
  ...await importOriginal<typeof import('../shippingCodeMappings')>(),
  loadGeneratedMappingRows: vi.fn().mockResolvedValue([]),
  loadCustomRows: vi.fn(),
  loadDeletedKeys: vi.fn(),
}))
vi.mock('@/api/shippingMail', () => ({ fetchMappingYear: vi.fn().mockResolvedValue([]) }))

function record(code: string, gross: string, net: string, contractNo = '') {
  return { code, gross, net, contractNo, date: '', name: '', perCarton: '', category: '', note: '',
    source: '导入', customer: '', status: '', tone: 'blue' } satisfies CodeRow
}

describe('shipping weight mappings', () => {
  beforeEach(() => {
    advanceAuthenticationGeneration()
    vi.mocked(fetchMappingYear).mockReset().mockResolvedValue([])
    vi.mocked(loadCustomRows).mockReturnValue([])
    vi.mocked(loadDeletedKeys).mockReturnValue([])
  })

  it('isolates cached annual weights and legacy deletion markers for identical filing codes', async () => {
    const base = { ...record('shared', '12', '9'), date: '2026-01-12', quantity: '1', cartons: '1',
      contractNo: 'A', volume: '', country: '', transport: '', containerMode: '', trip: '', containerType: '',
      plate: '', containerNo: '', sealNo: '', port: '', mode: '', po: '' }
    vi.mocked(fetchMappingYear).mockImplementation(async (factory, year) => {
      if (year !== '2026') return []
      if (factory === 'huaxing') return [base, { ...base, code: 'HX-only' }]
      if (factory === 'huadeng') return [{ ...base, gross: '18' }]
      return []
    })
    vi.mocked(loadDeletedKeys).mockImplementation(factory => factory === 'huaxing' ? [rowKey(base)] : [])
    const [hx, hd, hk] = await Promise.all(['huaxing', 'huadeng', 'huakang-a'].map(loadWeightCatalog))
    expect(hx!.byCode.has('shared')).toBe(false)
    expect(hx!.byCode.get('HX-only')?.[0]?.grossPerCarton).toBe(12)
    expect(hd!.byCode.get('shared')?.[0]?.grossPerCarton).toBe(18)
    expect(hd!.byCode.has('HX-only')).toBe(false)
    expect(hk!.byCode.size).toBe(0)
  })

  it('keeps the exact filing code, distinct pairs and zero; omits deleted and empty rows', async () => {
    const removed = record('001-A', '999', '999', 'removed')
    vi.mocked(loadDeletedKeys).mockReturnValue([rowKey(removed)])
    vi.mocked(loadCustomRows).mockImplementation(factory => factory === 'huaxing'
      ? [removed, record(' 001-A ', '2.1', '0', 'c1'), record('001-A', '2.1', '0', 'c2'),
          record('001-A', '2', '-', 'c2'), record('empty', '-', '')]
      : [record('001-A', '3', '1')])
    const { byCode } = await loadWeightCatalog('huaxing')
    expect([...byCode.keys()]).toEqual(['001-A'])
    expect(byCode.get('001-A')?.map(pair => [pair.grossPerCarton, pair.netPerCarton])).toEqual([[2.1, 0], [2, null]])
    for (const other of ['1-A', '001-a', '001', '001A', '001- A', 'empty']) expect(byCode.has(other)).toBe(false)
    expect((await loadWeightCatalog('other')).byCode.get('001-A')?.[0]?.grossPerCarton).toBe(3)
  })

  it('uses unambiguous names and pack sizes, ignoring empty registration labels', async () => {
    vi.mocked(loadCustomRows).mockReturnValue([
      { ...record('01', '5', '4', 'A'), name: '-', perCarton: '10 个' },
      { ...record('01', '6', '5', 'B'), name: 'Blocks', perCarton: '10' },
      { ...record('02', '5', '4', 'C'), name: 'Boxes', perCarton: '12' },
      { ...record('02', '6', '5', 'D'), name: 'Trucks', perCarton: '24' },
    ])
    const { productsByCode } = await loadWeightCatalog('huaxing')
    expect(productsByCode?.get('01')).toEqual({ name: 'Blocks', packing: 10 })
    expect(productsByCode?.get('02')).toEqual({ name: null, packing: null })
  })

  it('reads carton specs by exact filing code and factory, including edited and weightless rows', async () => {
    const fromRegister = {
      ...record('001-A', '', '-', 'A'), sizeSpecId: 'A',
      rawLength: '8.75', rawWidth: '6.5', rawHeight: '8.875',
      cartonLength: '22.86', cartonWidth: '17.145', cartonHeight: '23.8125',
      volume: '', cartons: '', quantity: '', country: '', transport: '', containerMode: '', trip: '', containerType: '',
      plate: '', containerNo: '', sealNo: '', port: '', mode: '', po: '',
    }
    vi.mocked(fetchMappingYear).mockImplementation(async (factory, year) =>
      factory === 'huaxing' && year === '2026' ? [fromRegister] : [])
    const removed = { ...fromRegister, sizeSpecId: 'removed', cartonLength: '99' }
    const edit = { ...fromRegister, overridesSource: true as const, cartonLength: '23.5' }
    const otherSize = { ...fromRegister, sizeSpecId: 'B', cartonLength: '24.1' }
    vi.mocked(loadDeletedKeys).mockReturnValue([rowKey(removed)])
    vi.mocked(loadCustomRows).mockImplementation(factory => factory === 'huaxing' ? [edit, otherSize, removed] : [])

    const [hx, other] = await Promise.all(['huaxing', 'huakang-a'].map(loadWeightCatalog))
    expect(hx!.sizesByCode?.get('001-A')?.map(option => option.dimensions.cartonLength)).toEqual([23.5, 24.1])
    expect(hx!.sizesByCode?.has('001-a')).toBe(false)
    expect(hx!.byCode.has('001-A')).toBe(false)
    expect(other!.sizesByCode?.has('001-A')).toBe(false)
  })

  it('exposes both independent filing codes and keeps conflicting weights for a stripped numeric code', async () => {
    vi.mocked(loadCustomRows).mockReturnValue([
      record('950590-2171173340', '5', '4'), record('0001-7', '2', '1'), record('0001-3', '8', '7'), record('ABC-9', '6', '4'),
    ])
    const catalog = await loadWeightCatalog('huakang-d')
    expect([...catalog.byCode.keys()]).toEqual(['950590', '2171173340', '0001', 'ABC-9'])
    expect(catalog.byCode.get('0001')?.map(option => option.grossPerCarton)).toEqual([2, 8])
  })

  it('keeps historical single-carton volumes available after editing a shared mapping note', async () => {
    const base = { ...record('VOLUME', '12', '9'), date: '2026-01-12', quantity: '80', cartons: '10',
      contractNo: 'A', volume: '1', country: '', transport: '', containerMode: '', trip: '', containerType: '',
      plate: '', containerNo: '', sealNo: '', port: '', mode: '', po: '' }
    vi.mocked(fetchMappingYear).mockImplementation(async (_, year) => year === '2026'
      ? [base, { ...base, contractNo: 'B', volume: '2' }] : [])
    vi.mocked(loadCustomRows).mockReturnValue([{ ...base, note: '备注', overridesSource: true, originalMappingKey: rowKey(base) }])
    const catalog = await loadWeightCatalog('huaxing')
    expect(catalog.byCode.get('VOLUME')).toHaveLength(1)
    expect(catalog.sizesByCode?.get('VOLUME')?.map(option => option.dimensions.cbmPerCarton)).toEqual([0.1, 0.2])
  })

  it('matches the size workbook display and calculates totals at full precision', () => {
    const dimensions = mappedCartonDimensions({ rawLength: '20', rawWidth: '12.5', rawHeight: '15.25' })!
    expect(mappingDimensionFields.map(({ key }) => formatCartonCentimeters(dimensions[key]!)))
      .toEqual(['51.4', '32.4', '40.0'])
    const perCarton = cartonCbmFromDimensions(dimensions)!
    expect(formatCartonCbm(perCarton)).toBe('0.067')
    const total = shipmentAutomaticCbm({ cartons: 60, cartonDimensions: dimensions })!
    expect(total).toBeCloseTo(60 * perCarton, 10)
    expect(total.toFixed(2)).toBe('4.00')
  })

  it('finds volume-only records by filing code even when their weights and dimensions are empty', async () => {
    vi.mocked(loadCustomRows).mockReturnValue([
      { ...record('VOL-01', '', '', '1'), cartons: '100', volume: '8.10' },
      { ...record('VOL-01', '', '', '2'), cartons: '40', volume: '3.24' },
      { ...record('VOL-01', '', '', '3'), volume: '7.10' },
      { ...record('VOL-02', '', ''), sizeSpecId: 'single', volume: '0.067' },
      { ...record('VOL-03', '', ''), cuft: '35.34', cartons: '10' },
      { ...record('VOL-04', '', ''), volume: '4.5' },
    ])
    const { byCode, sizesByCode } = await loadWeightCatalog('huaxing')
    expect(byCode.size).toBe(0)
    expect(sizesByCode?.get('VOL-01')?.map(option => option.dimensions.cbmPerCarton)).toEqual([0.081])
    expect(sizesByCode?.get('VOL-02')?.[0]?.dimensions.cbmPerCarton).toBe(0.067)
    expect(sizesByCode?.get('VOL-03')?.[0]?.dimensions.cbmPerCarton).toBe(0.1)
    expect(sizesByCode?.has('VOL-04')).toBe(false)
    expect(sizesByCode?.has('vol-01')).toBe(false)
  })

  it('does not replace missing or differently cased filing codes with a schedule or declaration code', () => {
    const scheduled = w217SourceLine({ contract: '123', filingCode: 'ABC', quantity: 42 })
    for (const filingCode of ['', 'abc']) {
      const imported = w217SourceLine({ contract: '123', filingCode, declareCode: 'ABC', quantity: 10, grossWeight: 90, cartons: 3 })
      expect(reconcileW217MailLines([imported], [scheduled])[0]).toMatchObject({
        filingCode, quantity: 10, grossPerCarton: null, netPerCarton: null,
      })
    }
  })
})
