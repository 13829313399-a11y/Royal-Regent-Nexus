import { afterEach, describe, expect, it, vi } from 'vitest'
import { loadWeightCatalog } from '../shipmentWeightMappings'
import { writeMappingArray } from '../shippingMappingStorage'
import {
  customMappingKey, deletedMappingKey, loadCustomRows, loadDeletedKeys, rowKey, saveImportedMappings, writeCustomRows,
  type CodeRow,
} from '../shippingCodeMappings'

vi.mock('@/api/shippingMail', () => ({
  listGeneratedDocs: async () => [], listLoadingSheets: async () => [], fetchMappingYear: async () => [],
}))

const site = 'huakang-d'
const key = customMappingKey(site)
const deleted = deletedMappingKey(site)

function item(i: number): CodeRow {
  return {
    code: String(i).padStart(8, '0'), name: '积木套装 ' + i, customer: '客户甲', source: '尺码表',
    sizeSpecId: 'size-' + i, category: '塑胶', perCarton: '12 个', cartons: '8', gross: '2.350', net: '2',
    note: '保留原备注 📦', country: '中国', cartonLength: '40', cartonWidth: '25', cartonHeight: '30',
    rawLength: '15.5', rawWidth: '9.5', rawHeight: '11.5', status: '已同步', tone: 'blue',
  }
}

function storageWithLimit(limit: number) {
  const store = new Map<string, string>()
  const setItem = vi.fn((k: string, value: string) => {
    if (value.length > limit) throw new DOMException('full', 'QuotaExceededError')
    store.set(k, value)
  })
  vi.stubGlobal('localStorage', { getItem: (k: string) => store.get(k) ?? null, setItem })
  return { store, setItem }
}

afterEach(() => { vi.unstubAllGlobals() })

describe('shipping mapping browser storage', () => {
  it('appends a workbook to 4805 legacy rows within quota, preserving edits, exclusions, weights and deletions', async () => {
    const old = Array.from({ length: 4805 }, (_, i) => item(i))
    old[0] = { ...old[0]!, noteImages: ['data:image/png;base64,YWJj'], overridesSource: true, originalMappingKey: rowKey(item(9900)) }
    const other = { ...item(9100), sourceFactoryId: 'huadeng' }
    const original = JSON.stringify([...old, other])
    const { store, setItem } = storageWithLimit(original.length)
    store.set(key, original)
    store.set(customMappingKey('huadeng'), JSON.stringify([other]))
    store.set(deleted, JSON.stringify([rowKey(item(9000))]))
    const incoming = Array.from({ length: 2000 }, (_, i) => ({ ...item(i + 4805), sourceFactoryId: site }))
    expect(() => localStorage.setItem(key, JSON.stringify([...incoming, ...old, other]))).toThrow('full')
    const batch = [...incoming, item(0), item(9900), item(9000)]
    expect(saveImportedMappings(site, batch)).toBe(2000)
    expect(store.get(key)!.length).toBeLessThan(original.length)
    const restored = loadCustomRows(site)
    expect(restored).toEqual([...incoming, ...old.map(row => ({ ...row, sourceFactoryId: site }))])
    expect(loadCustomRows('huadeng')).toEqual([other])
    expect(loadDeletedKeys(site)).toEqual([rowKey(item(9000))])
    const weights = await loadWeightCatalog(site)
    expect(weights.byCode.get(incoming[0]!.code)?.[0]).toMatchObject({ grossPerCarton: 2.35, netPerCarton: 2 })
    expect(weights.byCode.has(other.code)).toBe(false)
    setItem.mockClear()
    expect(saveImportedMappings(site, batch)).toBe(0)
    expect(setItem).not.toHaveBeenCalled()
    writeCustomRows(site, [restored[0]!])
    expect(JSON.parse(store.get(key)!)).toEqual([restored[0], other])
  }, 20000)

  it('retries a small write in compact form on a quota error', () => {
    const batch = Array.from({ length: 12 }, (_, i) => item(i))
    const { setItem } = storageWithLimit(1500)
    expect(saveImportedMappings(site, batch)).toBe(batch.length)
    expect(setItem).toHaveBeenCalledTimes(2)
    expect(loadCustomRows(site).map(row => row.code)).toEqual(batch.map(row => row.code))
  })

  it('reads compact deletion markers across imports and refuses a damaged checksum', () => {
    const { store, setItem } = storageWithLimit(30000)
    const markers = Array.from({ length: 1000 }, (_, i) => rowKey(item(i)))
    writeMappingArray(deleted, markers)
    expect(loadDeletedKeys(site)).toEqual(markers)
    expect(saveImportedMappings(site, [item(6), item(1500)])).toBe(1)
    expect(loadCustomRows(site).map(row => row.code)).toEqual([item(1500).code])
    const raw = store.get(deleted)!
    const pos = raw.length - 4
    const damaged = raw.slice(0, pos) + (raw[pos] === 'A' ? 'B' : 'A') + raw.slice(pos + 1)
    store.set(deleted, damaged)
    setItem.mockClear()
    expect(() => saveImportedMappings(site, [item(5)])).toThrow('删除记录')
    expect(setItem).not.toHaveBeenCalled()
  })

  it('never imports records from another factory even into an empty store', () => {
    const { setItem } = storageWithLimit(30000)
    expect(() => saveImportedMappings(site, [item(1), { ...item(2), sourceFactoryId: 'huadeng' }])).toThrow('厂区不一致')
    expect(setItem).not.toHaveBeenCalled()
  })

  it('does not change either key or signal success if the compact value still cannot fit', () => {
    const { store } = storageWithLimit(1)
    store.set(key, JSON.stringify([item(0)]))
    store.set(deleted, '["prior"]')
    const signal = vi.fn()
    window.addEventListener('storage', signal)
    try {
      expect(() => saveImportedMappings(site, [item(1)])).toThrow(/空间不足/)
      expect(store.get(key)).toBe(JSON.stringify([item(0)]))
      expect(store.get(deleted)).toBe('["prior"]')
      expect(signal).not.toHaveBeenCalled()
    } finally { window.removeEventListener('storage', signal) }
  })

  it.each([[key, '[null]', '已有映射'], [deleted, '[null]', '删除记录']] as const)(
    'refuses to replace unreadable history at %s', (k, raw, label) => {
      const { store, setItem } = storageWithLimit(10000)
      store.set(k, raw)
      expect(() => saveImportedMappings(site, [item(1)])).toThrow(label)
      expect(setItem).not.toHaveBeenCalled()
    },
  )

  it('reports denied access separately from a full store', () => {
    vi.stubGlobal('localStorage', { getItem: () => { throw new DOMException('blocked', 'SecurityError') } })
    expect(() => saveImportedMappings(site, [item(1)])).toThrow(/允许.*存储/)
  })
})
