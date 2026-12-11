import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, expect, it, vi } from 'vitest'
import CartonOpeningPurchaseImport from '../CartonOpeningPurchaseImport.vue'
import { readOpeningPurchaseFile } from '@/api/cartonOpeningPurchases'

vi.mock('@/api/cartonOpeningPurchases', () => ({ readOpeningPurchaseFile: vi.fn(), downloadOpeningPurchaseTemplate: vi.fn() }))

const receipt = {
  rows: [{ order_no: 'ORIG-001', item_no: 'IT01', packaging_type: '外箱', ordered_quantity: '30', received_quantity: '18', remaining_quantity: '12', unit: '个' }],
  order_count: 1, fingerprint: 'source-version', errors: [], warnings: ['请核对交期'],
}
const dialog = { template: '<div><slot/><slot name="footer"/></div>' }
function mountImport() {
  return mount(CartonOpeningPurchaseImport, { props: { factoryId: 'huakang-a', connected: true }, global: { stubs: { CartonOrderDetailDialog: dialog } } })
}
async function choose(wrapper: ReturnType<typeof mountImport>, file: File) {
  const input = wrapper.get('input[type=file]')
  Object.defineProperty(input.element, 'files', { configurable: true, value: [file] })
  await input.trigger('change')
  await flushPromises()
}
beforeEach(() => vi.resetAllMocks())

it('confirms exactly the displayed file, factory and preview fingerprint once, then reports the server count', async () => {
  vi.mocked(readOpeningPurchaseFile).mockResolvedValueOnce(receipt)
  let finish!: (value: typeof receipt & { imported_count: number }) => void
  vi.mocked(readOpeningPurchaseFile).mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
  const w = mountImport()
  const file = new File(['synthetic'], 'opening.xlsx')
  await choose(w, file)
  expect(w.get('tbody tr').text()).toContain('ORIG-001')
  expect(w.findAll('tbody td').map(td => td.text())).toEqual(expect.arrayContaining(['30', '18', '12', '个']))
  expect(w.text()).toContain('请核对交期')
  const submit = w.findAll('button').find(b => b.text().includes('确认导入'))!
  await submit.trigger('click')
  expect(submit.attributes('disabled')).toBeDefined()
  await submit.trigger('click')
  expect(readOpeningPurchaseFile).toHaveBeenCalledTimes(2)
  expect(readOpeningPurchaseFile).toHaveBeenLastCalledWith('huakang-a', file, 'source-version')
  finish({ ...receipt, imported_count: 1 })
  await flushPromises()
  expect(w.emitted('imported')).toEqual([[1, 'huakang-a']])
  w.unmount()
})

it('clears the accepted fingerprint on file replacement and keeps an invalid preview from confirming', async () => {
  vi.mocked(readOpeningPurchaseFile).mockResolvedValueOnce(receipt).mockResolvedValueOnce({ ...receipt, errors: ['原采购单号重复'] })
  const w = mountImport()
  await choose(w, new File(['ok'], 'first.xlsx'))
  await choose(w, new File(['invalid'], 'second.xlsx'))
  expect(w.get('[role=alert]').text()).toContain('原采购单号重复')
  const submit = w.findAll('button').find(b => b.text().includes('确认导入'))!
  expect(submit.attributes('disabled')).toBeDefined()
  await submit.trigger('click')
  expect(readOpeningPurchaseFile).toHaveBeenCalledTimes(2)
  expect(w.emitted('imported')).toBeUndefined()
  w.unmount()
})

it('shows the original import warning without resubmitting an already posted workbook', async () => {
  vi.mocked(readOpeningPurchaseFile).mockResolvedValue({ ...receipt, rows: [], warnings: ['这份在途期初已导入'] })
  const w = mountImport()
  await choose(w, new File(['same'], 'opening.xlsx'))
  expect(w.text()).toContain('这份在途期初已导入')
  expect(w.findAll('button').find(b => b.text().includes('确认导入'))!.attributes('disabled')).toBeDefined()
  w.unmount()
})
