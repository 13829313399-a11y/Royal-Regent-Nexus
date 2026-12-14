import { mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import CartonReasonQuickPicks from '../CartonReasonQuickPicks.vue'
import CartonReceiptPaperSelection from '../CartonReceiptPaperSelection.vue'
import CartonOrderBatchActionDialog from '../CartonOrderBatchActionDialog.vue'
import CartonSelectionSummary from '../CartonSelectionSummary.vue'
import { applyDefaultPaperUnit, defaultUnitForPaperType } from '@/features/carton-procurement/paperCatalog'
import { cartonSpecialRequestsApi } from '@/api/cartonSpecialRequests'

vi.mock('@/api/cartonSpecialRequests', () => ({
  cartonSpecialRequestsApi: { batchAction: vi.fn().mockResolvedValue({}) },
}))

describe('carton UX improvements', () => {
  it('auto-defaults paper units by paper type, prioritizing boxes over boards and preserving custom units', () => {
    expect(defaultUnitForPaperType('外箱')).toBe('个')
    expect(defaultUnitForPaperType('内箱')).toBe('个')
    expect(defaultUnitForPaperType('纸板箱')).toBe('个')
    expect(defaultUnitForPaperType('彩盒')).toBe('个')
    expect(defaultUnitForPaperType('平卡')).toBe('张')
    expect(defaultUnitForPaperType('刀卡')).toBe('张')
    expect(defaultUnitForPaperType('隔板')).toBe('张')
    expect(defaultUnitForPaperType('瓦楞纸板')).toBe('张')
    expect(applyDefaultPaperUnit('个', '平卡', '外箱')).toBe('张')
    expect(applyDefaultPaperUnit('张', '内箱', '平卡')).toBe('个')
    expect(applyDefaultPaperUnit('套', '平卡', '外箱')).toBe('套')
  })

  it('toggles quick-pick reason chips without overwriting custom typed text', async () => {
    const wrapper = mount(CartonReasonQuickPicks, {
      props: { modelValue: '', options: ['供应商报价调整', '录入错误更正'] },
    })
    await wrapper.findAll('button')[0]!.trigger('click')
    expect(wrapper.emitted('update:modelValue')?.[0]).toEqual(['供应商报价调整'])

    const manual = '客户电话确认;  按原单备注\n复核'
    await wrapper.setProps({ modelValue: manual })
    await wrapper.findAll('button')[0]!.trigger('click')
    expect(wrapper.emitted('update:modelValue')?.[1]).toEqual([`${manual}；供应商报价调整`])

    await wrapper.setProps({ modelValue: `${manual}；供应商报价调整` })
    await wrapper.findAll('button')[0]!.trigger('click')
    expect(wrapper.emitted('update:modelValue')?.[2]).toEqual([manual])
    wrapper.unmount()
  })

  it('removes the correct filtered order and closes the summary when cleared', async () => {
    const wrapper = mount(CartonSelectionSummary, {
      props: { rows: [{ id: 'O1', label: '甲单' }, { id: 'O2', label: '乙单' }], visibleIds: ['O1'], unit: '张', dropUp: true },
    })
    expect(wrapper.text()).toContain('其中 1 张不在当前筛选内')
    const details = wrapper.get<HTMLDetailsElement>('details')
    details.element.open = true
    await wrapper.get('button[aria-label="取消选择 乙单"]').trigger('click')
    expect(wrapper.emitted('remove')).toEqual([['O2']])
    await wrapper.setProps({ rows: [{ id: 'O1', label: '甲单' }] })
    expect(wrapper.text()).not.toContain('当前筛选外')
    expect(details.element.open).toBe(true)
    await wrapper.findAll('button').find(button => button.text() === '清空选择')!.trigger('click')
    expect(wrapper.emitted('clear')).toHaveLength(1)
    await wrapper.setProps({ rows: [] })
    expect(details.element.open).toBe(false)
    expect(wrapper.get('summary').attributes('aria-disabled')).toBe('true')
    wrapper.unmount()
  })

  it('allows clicking anywhere on receivable rows and disables rows fully occupied by pending confirmation receipts', async () => {
    const wrapper = mount(CartonReceiptPaperSelection, {
      props: {
        order: {
          order_no: 'CT-001',
          customer_name: '模拟客户',
          contract_no: 'SO-001',
          item_no: 'ITEM-001',
          lines: [
            {
              id: 'line-1',
              packaging_type: '外箱',
              paper_quality: 'A33',
              specification: '40*30*20',
              dimension_unit: 'cm',
              required_quantity: '100',
              received_quantity: '20',
              remaining_quantity: '80',
              unit: '个',
            },
            {
              id: 'line-2',
              packaging_type: '平卡',
              paper_quality: 'H5A',
              specification: '30*20',
              dimension_unit: 'cm',
              required_quantity: '200',
              received_quantity: '100',
              remaining_quantity: '100',
              pending_received_quantity: '100',
              unit: '张',
            },
            {
              id: 'line-3',
              packaging_type: '刀卡',
              paper_quality: 'H5A',
              specification: '20*15',
              dimension_unit: 'cm',
              required_quantity: '50',
              received_quantity: '50',
              remaining_quantity: '0',
              unit: '张',
            },
          ],
        },
        drafts: [
          { id: 'draft-1', orderLineId: 'line-1', selectedForReceipt: false, receivedQuantity: 20, remainingQuantity: 80 },
          { id: 'draft-2', orderLineId: 'line-2', selectedForReceipt: false, receivedQuantity: 100, remainingQuantity: 100 },
        ],
      },
    })
    const rows = wrapper.findAll('tbody tr')
    await rows[0]!.trigger('click')
    expect(wrapper.emitted('select')?.[0]).toEqual(['draft-1', true])
    expect(rows[1]!.text()).toContain('待确认已占满')
    expect(rows[1]!.find('input[type="checkbox"]').exists()).toBe(false)
    await rows[1]!.trigger('click')
    await rows[2]!.trigger('click')
    expect(wrapper.emitted('select')?.length).toBe(1)
    wrapper.unmount()
  })

  it('keeps batch cancel reason optional with quick-picks while keeping batch delete reason mandatory', async () => {
    const entry = {
      kind: 'PURCHASE' as const,
      order: { order_no: 'CT-001', customer_name: '测试客户', revision: 1 },
    } as any
    const stubs = { DialogPortal: { template: '<div><slot /></div>' } }
    const cancelWrapper = mount(CartonOrderBatchActionDialog, {
      props: { open: true, factoryId: 'huaxing', viewerKey: 'u1', action: 'CANCEL', entries: [entry] },
      global: { stubs },
    })
    const cancelBtn = cancelWrapper.findAll('button[type="submit"]')[0]!
    expect(cancelBtn.attributes('disabled')).toBeUndefined()
    await cancelWrapper.get('form').trigger('submit')
    expect(cartonSpecialRequestsApi.batchAction).toHaveBeenCalledTimes(1)
    cancelWrapper.unmount()

    vi.mocked(cartonSpecialRequestsApi.batchAction).mockClear()
    const deleteWrapper = mount(CartonOrderBatchActionDialog, {
      props: { open: true, factoryId: 'huaxing', viewerKey: 'u1', action: 'DELETE', entries: [entry] },
      global: { stubs },
    })
    const deleteBtn = deleteWrapper.findAll('button[type="submit"]')[0]!
    expect(deleteBtn.attributes('disabled')).toBeDefined()
    await deleteWrapper.get('form').trigger('submit')
    expect(cartonSpecialRequestsApi.batchAction).not.toHaveBeenCalled()
    deleteWrapper.unmount()
  })
})
