import { mount, flushPromises } from '@vue/test-utils'
import { it, expect, vi } from 'vitest'
import CartonWorkshopReturnDialog from '../CartonWorkshopReturnDialog.vue'
import type { InventoryMovementViewRow } from '@/features/carton-procurement/useCartonInventoryWorkspace'

const submit = vi.hoisted(() => vi.fn())
vi.mock('@/api/cartonProcurement', () => ({ cartonProcurementApi: { returnWorkshopIssue: submit } }))

it.each(['huaxing', 'huakang-a', 'huakang-b', 'huadeng'])('checks actual return, blocks duplicates and retains failed input in %s', async factoryId => {
  submit.mockReset()
  const issue: InventoryMovementViewRow = {
    id: 'M1', documentNo: 'LL-01', itemNo: '57520', quantity: -1000, returned: '0', returnable: '1000.0000',
    movementType: '出库', unit: '个', location: '一仓 A', workshopName: '包装车间', customer: '模拟客户',
    date: '', poNumber: 'PO', packagingType: '外箱', paperQuality: 'A', specification: '', balance: 100, operator: '', source: '',
  }
  const wrapper = mount(CartonWorkshopReturnDialog, {
    props: { factoryId, issue },
    global: { stubs: { DialogPortal: { template: '<slot />' }, DialogOverlay: true, DialogContent: { template: '<section><slot /></section>' } } },
  })
  const input = wrapper.get('input')
  const form = wrapper.get('form')
  await input.setValue('150')
  expect(wrapper.text()).toContain('库存增加 150 个，本单净领用 850 个')
  await form.trigger('submit')
  await wrapper.get('textarea').setValue('剩余退回')
  for (const qty of ['1001', '0', '-1', '0.00001']) {
    await input.setValue(qty)
    await form.trigger('submit')
  }
  expect(submit).not.toHaveBeenCalled()
  await input.setValue('150')
  submit.mockRejectedValueOnce(new Error('剩余数量变化'))
  await form.trigger('submit')
  await flushPromises()
  expect(wrapper.find('[role="alert"]').exists()).toBe(true)
  expect(input.element.value).toBe('150')
  expect(wrapper.emitted('saved')).toBeUndefined()
  submit.mockResolvedValueOnce({ document_no: 'TL-1' })
  await Promise.all([form.trigger('submit'), form.trigger('submit')])
  await flushPromises()
  expect(submit).toHaveBeenCalledTimes(2)
  expect(submit).toHaveBeenLastCalledWith(factoryId, 'M1', '1000.0000', '150', '剩余退回')
  expect(wrapper.emitted('saved')).toEqual([[factoryId, 'TL-1']])
  wrapper.unmount()
})
