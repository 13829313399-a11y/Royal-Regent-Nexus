import { beforeEach, describe, expect, it, vi } from 'vitest'
import { loadWeightCatalog } from '../shipmentWeightMappings'
import { fetchMappingYear } from '@/api/shippingMail'
import { advanceAuthenticationGeneration } from '@/lib/authenticationGeneration'
import { loadCustomRows, loadDeletedKeys, rowKey, type CodeRow } from '../shippingCodeMappings'
import { reconcileW217MailLines, w217SourceLine } from '../w217SourceLines'

vi.mock('../shippingCodeMappings', async importOriginal => ({
  ...await importOriginal<typeof import('../shippingCodeMappings')>(),
  loadGeneratedMappingRows: vi.fn().mockResolvedValue([]),
  loadCustomRows: vi.fn(),
  loadDeletedKeys: vi.fn(),
}))
vi.mock('@/api/shippingMail', () => ({ fetchMappingYear: vi.fn().mockResolvedValue([]) }))

function record(code: string, gross: string, net: string, contractNo = ''): CodeRow {
  return { code, gross, net, contractNo, date: '', name: '', perCarton: '', category: '', note: '',
    source: '导入', customer: '', status: '', tone: 'blue' }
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
