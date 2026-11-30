import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import Component from '../CartonShipmentFilters.vue'
import { emptyShipmentFilters } from '@/features/carton-procurement/queryFilters'

describe('shipment keyword placement', () => {
  it('offers all business types and clears the selection with the other filters', async () => {
    const w = mount(Component, { props: { rows: [], modelValue: emptyShipmentFilters() } })
    expect(w.get('[aria-label="送货单业务类型"]').findAll('option').map(option => option.text())).toEqual(['全部类型', '正单', '样板', '杂单', '历史或无单'])
    await w.get('[aria-label="送货单业务类型"]').setValue('SAMPLE')
    expect(w.props('modelValue').businessKind).toBe('SAMPLE')
    await w.findAll('button').find(button => button.text() === '清空筛选')!.trigger('click')
    expect(w.emitted('update:modelValue')?.[0]).toEqual([emptyShipmentFilters()])
    w.unmount()
  })
  it('keeps local keyword search for existing warehouse callers', async () => {
    const w = mount(Component, { props: { rows: [], modelValue: emptyShipmentFilters() } })
    await w.get('[aria-label="送货单关键字"]').setValue('合同-1')
    expect(w.props('modelValue').search).toBe('合同-1')
    w.unmount()
  })

  it('hides the local field for a header-controlled model and clears its keyword and restores the default date basis and sort', async () => {
    const w = mount(Component, { props: { rows: [], hideSearch: true, modelValue: { ...emptyShipmentFilters(), search: '合同-1', customer: '客户', sort: 'ASC', dateField: 'ACCEPTANCE' } } })
    const more = w.get('button[aria-expanded]')
    expect(more.attributes('aria-expanded')).toBe('false')
    expect(more.text()).toContain('2 项已设置')
    await more.trigger('click')
    expect(more.attributes('aria-expanded')).toBe('true')
    expect(w.find('[aria-label="送货单关键字"]').exists()).toBe(false)
    await w.findAll('button').find(button => button.text() === '清空筛选')!.trigger('click')
    expect(w.emitted('update:modelValue')?.[0]).toEqual([emptyShipmentFilters()])
    expect(w.emitted('clear')).toHaveLength(1)
    w.unmount()
  })
})
