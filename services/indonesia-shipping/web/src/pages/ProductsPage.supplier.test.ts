// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { api, type Dictionaries, type Material, type SupplierDict } from '../api/client'
import {
  productDictionary,
  linkSavedProfile,
  materialPayload,
  saveProductDetail,
} from '../features/products/productSupplierSync'
import { materialCustomsCompany } from '../utils/supplierProfiles'
import { activeConfirm, finishConfirm } from '../components/ui/confirm'
const supplier: SupplierDict = {
  id: 7,
  keyword: 'fixture-supplier',
  full: 'Fixture Supplier',
  customs: 'Previous Customs',
}
const dict = (...suppliers: SupplierDict[]): Dictionaries => ({ suppliers, hs: [], translations: [] })
const originalAdapter = api.defaults.adapter
afterEach(() => {
  api.defaults.adapter = originalAdapter
  vi.restoreAllMocks()
})
describe('product supplier-profile save boundary', () => {
  it.each([true, false])('syncs a changed supplier with explicit conflict confirmation %s', async (accept) => {
    const requests: Array<{ method: string; url: string; data: any }> = []
    api.defaults.adapter = async (config) => {
      const data = JSON.parse(config.data)
      requests.push({ method: config.method!, url: config.url!, data })
      return {
        config,
        data:
          config.url === '/dictionaries/suppliers/sync' && !data.confirmChanges
            ? { conflicts: [{ keyword: '新档', savedFull: '旧全称', enteredFull: '新全称' }] }
            : { updated: 1 },
        status: 200,
        statusText: 'OK',
        headers: {},
      }
    }
    const saved = saveProductDetail(
      'A/0',
      { code: 'A/1' },
      [],
      [{ id: 7, supplier: '新档', customs_company: '新公司' }],
      [{ id: 7, supplier: '旧档', customs_company: '旧公司' }],
      [],
      () => {},
    )
    await vi.waitFor(() => expect(activeConfirm.value?.description).toContain('旧全称 → 新全称'))
    finishConfirm(accept)
    await saved
    const sync = requests.filter((r) => r.url === '/dictionaries/suppliers/sync')
    expect(sync.map((r) => r.data.confirmChanges)).toEqual(accept ? [false, true] : [false])
    expect(sync[0].data.entries).toEqual([
      { supplier: '新档', previousSupplier: '旧档', customs: '新公司', previousCustoms: '旧公司' },
    ])
    expect(requests[0].url).toBe('/products/by-code?code=A%2F0')
    expect(requests[1].url).toBe('/materials/bulk/by-code?code=A%2F1')
  })
  it('writes slash-containing SKU and complete material values to the two real query endpoints in order', async () => {
    const code = 'SYNTHETIC/200/300',
      rows: Material[] = [
        {
          id: 42,
          item_no: '01',
          name_zh: 'Edited',
          spec: 'S1',
          supplier: supplier.keyword,
          unit_kg: 'KGM',
          net_per_pc: 0.123456789,
          usage_qty: 1 / 3,
          active: false,
        },
      ]
    const before = structuredClone(rows),
      calls: Array<{ url: string; data: any }> = []
    api.defaults.adapter = async (config) => {
      calls.push({ url: config.url!, data: JSON.parse(config.data) })
      return { config, data: {}, status: 200, statusText: 'OK', headers: {} }
    }
    await saveProductDetail(code, { code, name: 'Edited product' }, [], rows, before, [supplier], () => {})
    expect(calls.map((c) => c.url)).toEqual([
      '/products/by-code?code=' + encodeURIComponent(code),
      '/materials/bulk/by-code?code=' + encodeURIComponent(code),
    ])
    expect(new URL(calls[1].url, 'http://fixture.invalid').searchParams.get('code')).toBe(code)
    expect(calls[1].data.materials).toEqual([
      {
        id: 42,
        itemNo: '01',
        nameZh: 'Edited',
        nameEn: '',
        spec: 'S1',
        category: '',
        materialCode: '',
        hsCN: '',
        hsID: '',
        supplier: supplier.keyword,
        customsCompany: supplier.customs,
        unitKg: 'KGM',
        grossPerPc: 0,
        netPerPc: 0.123456789,
        length: 0,
        width: 0,
        height: 0,
        qtyPerCarton: 0,
        weightPerCarton: 0,
        imageId: null,
        active: false,
        usage_qty: 1 / 3,
      },
    ])
    expect(rows).toEqual(before)
  })
  it('links the saved profile before refresh and preserves the namesake, manual name, unit and weight', () => {
    const load = vi.fn(() => new Promise<Dictionaries>(() => {})),
      state = productDictionary(load)
    const other = { ...supplier, id: 8, keyword: 'other', customs: 'Other' },
      updated = { ...supplier, customs: 'New Customs' }
    const source: Material = {
      id: 1,
      supplier: supplier.keyword,
      name_zh: 'Manual',
      unit_kg: 'TNE',
      net_per_pc: 0.1234,
    }
    state.dictionaries.value = dict(supplier, other)
    const linked = linkSavedProfile(source, updated)
    void state.committed(updated)
    expect(load).toHaveBeenCalledOnce()
    expect(state.dictionaries.value.suppliers[1]).toBe(other)
    expect(linked.customs_company).toBe(updated.customs)
    expect(materialPayload([linked], state.dictionaries.value.suppliers)[0]).toMatchObject({
      customsCompany: 'New Customs',
      nameZh: 'Manual',
      unitKg: 'TNE',
      netPerPc: 0.1234,
    })
  })
  it('appends new profiles and updates the same keyword without replacing other archives', () => {
    const state = productDictionary(() => new Promise(() => {}))
    state.dictionaries.value = dict(supplier)
    const created = { keyword: 'new-supplier', full: 'New', customs: 'Customs' }
    void state.committed(created)
    expect(state.dictionaries.value.suppliers).toEqual([supplier, created])
    void state.committed({ ...created, keyword: 'NEW-SUPPLIER', customs: 'Edited' })
    expect(state.dictionaries.value.suppliers).toHaveLength(2)
    expect(state.dictionaries.value.suppliers[1].customs).toBe('Edited')
  })
  it('preserves ambiguous and unknown fallback values and all input objects', () => {
    const profiles = [
      { keyword: 'one', full: 'Same', customs: 'One' },
      { keyword: 'two', full: 'Same', customs: 'Two' },
    ]
    const rows: Material[] = [
      {
        id: 1,
        supplier: 'Same',
        customs_company: 'Explicit',
        name_zh: 'Edited',
        unit_kg: 'SET',
        net_per_pc: 0.15,
      },
      { id: 2, supplier: 'Unknown', customs_company: '  Retained  ', name_en: 'Manual English' },
    ]
    const before = JSON.stringify({ rows, profiles }),
      payload = materialPayload(rows, profiles)
    expect(payload[0].customsCompany).toBe('Explicit')
    expect(payload[1]).toMatchObject({ customsCompany: 'Retained', nameEn: 'Manual English' })
    expect(JSON.stringify({ rows, profiles })).toBe(before)
  })
  it('uses delayed dictionaries on save without mutating material rows during display', async () => {
    const row = { id: 1, supplier: supplier.full, customs_company: '', name_zh: 'Edited' },
      before = { ...row }
    const state = productDictionary(async () => dict(supplier))
    expect(materialCustomsCompany(row, state.dictionaries.value.suppliers)).toBe('')
    await state.refresh()
    expect(materialPayload([row], state.dictionaries.value.suppliers)[0].customsCompany).toBe(supplier.customs)
    expect(row).toEqual(before)
  })
  it.each(['old-before-fresh', 'fresh-before-old', 'fresh-fails'])(
    'ignores stale responses when %s',
    async (order) => {
      const pending: Array<{ resolve: (d: Dictionaries) => void; reject: (e: Error) => void }> = []
      const state = productDictionary(
        () => new Promise<Dictionaries>((resolve, reject) => pending.push({ resolve, reject })),
      )
      const old = state.refresh(),
        updated = { ...supplier, customs: 'Committed' },
        fresh = state.committed(updated)
      if (order === 'old-before-fresh') {
        pending[0].resolve(dict(supplier))
        await old
        expect(state.dictionaries.value.suppliers[0].customs).toBe('Committed')
        pending[1].resolve(dict(updated))
      } else {
        if (order === 'fresh-fails') pending[1].reject(new Error('Synthetic refresh unavailable'))
        else pending[1].resolve(dict(updated))
        await fresh
        pending[0].resolve(dict(supplier))
      }
      await Promise.all([old, fresh])
      expect(
        materialPayload([{ supplier: supplier.keyword }], state.dictionaries.value.suppliers)[0].customsCompany,
      ).toBe('Committed')
    },
  )
})
