import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { effectScope, reactive, ref } from 'vue'
import { afterEach, expect, it, vi } from 'vitest'
import * as shipping from '@/api/shippingMail'
import { advanceAuthenticationGeneration } from '@/lib/authenticationGeneration'
import { customMappingKey, loadCustomRows, loadGeneratedMappingRows, saveImportedMappings, type CodeRow } from '../shippingCodeMappings'
import { useShipmentWeightMapping } from '../useShipmentWeightMapping'
import type { CartonDimensions } from '../cartonDimensions'
import ShippingCustomsPanel from '../ShippingCustomsPanel.vue'
import ShippingProductHistoryPanel from '../ShippingProductHistoryPanel.vue'

enableAutoUnmount(afterEach)
afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

function pending<T>() {
  let resolve!: (value: T) => void
  const promise = new Promise<T>(complete => { resolve = complete })
  return { promise, resolve }
}

const props = { factoryId: 'huaxing' }
const other = { factoryId: 'huadeng' }
const doc = (id: string) => ({ id, filename: id + '.xlsx', subject: id } as shipping.CustomsDoc)

function storage() {
  const values = new Map<string, string>()
  vi.stubGlobal('localStorage', {
    getItem: (key: string) => values.get(key) ?? null,
    setItem: (key: string, value: string) => values.set(key, value),
  })
}

function size(factory: string, gross: string, length: string): CodeRow {
  return { sourceFactoryId: factory, sizeSpecId: 'same-spec', code: 'SAME', gross, net: '3', cartonLength: length,
    cartonHeight: '15', cartonWidth: '12', source: '尺码表', note: '', status: '', tone: 'blue',
    category: '', customer: factory, perCarton: '1', name: 'TEST' }
}

it('prevents copied or mixed-site SKU rows from being displayed, saved or blocking a local size', () => {
  storage()
  const hx = size('huaxing', '8', '45')
  const hd = size('huadeng', '12', '20')
  const key = customMappingKey('huadeng')
  localStorage.setItem(key, JSON.stringify([hx, { code: 'LOCAL-LEGACY' }]))
  expect(loadCustomRows('huadeng').map(row => row.code)).toEqual(['LOCAL-LEGACY'])
  expect(() => saveImportedMappings('huadeng', [hd, hx])).toThrow('来源厂区不一致')
  expect(loadCustomRows('huadeng')).toHaveLength(1)
  expect(saveImportedMappings('huadeng', [hd])).toBe(1)
  expect(loadCustomRows('huadeng').map(row => row.code)).toEqual(['SAME', 'LOCAL-LEGACY'])
  expect(loadCustomRows('huadeng')[0]?.gross).toBe('12')
  expect(JSON.parse(localStorage.getItem(key)!)).toContainEqual(hx)
  expect(loadCustomRows('huaxing')).toHaveLength(0)
})

it('recalculates weights and dimensions for a reused line and clears them for all three empty sites', async () => {
  storage()
  advanceAuthenticationGeneration()
  vi.spyOn(shipping, 'listGeneratedDocs').mockResolvedValue([])
  vi.spyOn(shipping, 'listLoadingSheets').mockResolvedValue([])
  const hx = size('huaxing', '8', '45')
  const hd = size('huadeng', '12', '20')
  vi.spyOn(shipping, 'fetchMappingYear').mockImplementation(async (_, year) =>
    year === '2026' ? [hx as shipping.CodeMappingImportRow] : [])
  saveImportedMappings('huaxing', [hx])
  saveImportedMappings('huadeng', [hd])
  const factory = ref('huaxing')
  const line = reactive({
    filingCode: 'SAME', cartons: 2, grossPerCarton: null, netPerCarton: null, grossWeight: null, netWeight: null,
    cartonDimensions: undefined as CartonDimensions | undefined,
  })
  const scope = effectScope()
  scope.run(() => useShipmentWeightMapping(() => factory.value, () => [line]))
  try {
    for (const [site, kg, cm] of [
      ['huaxing', 16, 45], ['huadeng', 24, 20], ['huakang-a', null, undefined],
      ['huakang-b', null, undefined], ['huakang-d', null, undefined], ['huaxing', 16, 45],
    ] as const) {
      factory.value = site
      await flushPromises()
      expect(line.grossWeight, site).toBe(kg)
      expect(line.cartonDimensions?.cartonLength, site).toBe(cm)
    }
  } finally {
    scope.stop()
  }
})

it('does not derive a mapping or weight from a document or cabinet tagged to another site', async () => {
  vi.spyOn(shipping, 'listGeneratedDocs').mockImplementation(async (_, module) =>
    module === 'so' ? ['local', 'foreign'].map(id => ({
      id, module, created_at: '2026-12-17', task_id: id, filename: id + '.xlsx',
    })) : [])
  vi.spyOn(shipping, 'listLoadingSheets').mockResolvedValue([{ id: 'cabinet' } as shipping.LoadingSheetRecord])
  vi.spyOn(shipping, 'getLoadingSheet').mockResolvedValue({
    sourceFactoryId: 'huaxing', lines: [{ filingCode: 'SAME', grossPerCarton: 88 }],
  } as shipping.LoadingSheetDetail)
  vi.spyOn(shipping, 'getGeneratedDoc').mockImplementation(async (_, id) => ({
    id, module: 'so', filename: id + '.xlsx', task_id: id, created_at: '2026-12-17',
    sourceFactoryId: id === 'local' ? 'huadeng' : 'huaxing',
    lines: [{ filingCode: id === 'local' ? 'SAME' : 'HX-ONLY' }], header: {},
  }))
  const rows = await loadGeneratedMappingRows('huadeng')
  expect(rows).toHaveLength(1)
  expect(rows[0]).toMatchObject({ code: 'SAME', sourceFactoryId: 'huadeng' })
  expect(rows[0]!.gross).not.toContain('88')
})

it('resets the native file picker and ignores a completed import from the previous site', async () => {
  const old = pending<Awaited<ReturnType<typeof shipping.importProductHistory>>>()
  vi.spyOn(shipping, 'listProductHistory').mockResolvedValue([])
  const upload = vi.spyOn(shipping, 'importProductHistory').mockReturnValueOnce(old.promise)
  const panel = mount(ShippingProductHistoryPanel, { props })
  const picker = panel.get<HTMLInputElement>('input[type=file]')
  const file = new File(['sample'], '华兴.xlsx')
  Object.defineProperty(picker.element, 'files', { value: [file] })
  await picker.trigger('change')
  const submit = () => panel.findAll('button').find(button => button.text().startsWith('导入 ('))!
  await submit().trigger('click')
  expect(upload).toHaveBeenCalledWith('huaxing', 'ZURU', [file])
  await panel.setProps(other)
  expect(panel.get<HTMLInputElement>('input[type=file]').element.files?.length).toBe(0)
  expect(submit().attributes('disabled')).toBeDefined()
  old.resolve({ records: [{ product_code: 'HX-OLD' } as shipping.ProductHistoryRecord], created: 1, updated: 0, total: 1 })
  await flushPromises()
  expect(panel.text()).not.toContain('HX-OLD')
  expect(panel.emitted('notify')).toBeUndefined()
  expect(upload).toHaveBeenCalledOnce()
})

it('clears customs results and search on change and never marks a late response read', async () => {
  const old = pending<Awaited<ReturnType<typeof shipping.listCustomsDocs>>>()
  vi.spyOn(shipping, 'listCustomsDocs')
    .mockResolvedValueOnce({ docs: [doc('HX-1')], unread: 0 })
    .mockReturnValueOnce(old.promise)
    .mockResolvedValueOnce({ docs: [doc('HK-3')], unread: 0 })
  const read = vi.spyOn(shipping, 'markCustomsDocsRead')
  const panel = mount(ShippingCustomsPanel, { props })
  await flushPromises()
  expect(panel.text()).toContain('HX-1.xlsx')
  await panel.get('input').setValue('HX')
  await panel.setProps(other)
  expect(panel.text()).not.toContain('HX-1')
  expect(panel.get<HTMLInputElement>('input').element.value).toBe('')
  await panel.setProps({ factoryId: 'huakang-b' })
  old.resolve({ docs: [doc('HD-2')], unread: 1 })
  await flushPromises()
  expect(panel.text()).toContain('HK-3.xlsx')
  expect(panel.text()).not.toContain('HD-2')
  expect(read).not.toHaveBeenCalled()
  expect(panel.emitted('notify')).toBeUndefined()
})

it('does not mark a site read after leaving the customs panel', async () => {
  const old = pending<Awaited<ReturnType<typeof shipping.listCustomsDocs>>>()
  vi.spyOn(shipping, 'listCustomsDocs').mockReturnValueOnce(old.promise)
  const read = vi.spyOn(shipping, 'markCustomsDocsRead')
  const panel = mount(ShippingCustomsPanel, { props })
  panel.unmount()
  old.resolve({ docs: [doc('HX-1')], unread: 1 })
  await flushPromises()
  expect(read).not.toHaveBeenCalled()
})
