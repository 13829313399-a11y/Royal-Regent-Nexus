import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, expect, it, vi } from 'vitest'
import ShippingPackingListImport from '../ShippingPackingListImport.vue'

const previewShippingMailMock = vi.hoisted(() => vi.fn())

vi.mock('@/api/shippingMail', () => ({
  previewShippingMail: previewShippingMailMock,
}))

beforeEach(() => {
  previewShippingMailMock.mockReset()
})

it('uploads a packing list and emits every recognized line', async () => {
  previewShippingMailMock.mockResolvedValue({
    filename: '裝箱表 CFS WMU (11 DEC 26).xlsx',
    fields: {},
    items: [
      { product_code: '42661', contract_no: '53629', booking_no: 'SBK0005312632', client: 'WMC', cartons: 600, cbm: 22.8 },
      { product_code: '56210', contract_no: '53172', booking_no: 'SBK0005098793', client: 'WMU', cartons: 46, cbm: 103.04 },
    ],
    attachments: [],
    warnings: [],
  })
  const wrapper = mount(ShippingPackingListImport, { props: { factoryId: 'huaxing' } })
  const input = wrapper.get('input[type="file"]')
  const file = new File(['packing'], '裝箱表 CFS WMU (11 DEC 26).xlsx')
  Object.defineProperty(input.element, 'files', { configurable: true, value: [file] })

  await input.trigger('change')
  await flushPromises()

  expect(previewShippingMailMock).toHaveBeenCalledWith('huaxing', file)
  const emitted = wrapper.emitted('import') as unknown[][] | undefined
  expect(emitted?.[0]?.[0]).toHaveLength(2)
  expect(emitted?.[0]?.[0]).toEqual(expect.arrayContaining([
    expect.objectContaining({ product_code: '42661', booking_no: 'SBK0005312632', contract_no: '53629', client: 'WMC' }),
  ]))
})
