import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import type { InternalQuoteSection } from '@/types/internalQuoteDesk'
import InternalQuoteSectionRail from '../InternalQuoteSectionRail.vue'

const salesSection: InternalQuoteSection = {
  code: 'sales',
  label: '业务部',
  owner: '业务部',
  status: 'draft',
  isRequired: true,
  revision: 2,
  totalHkd: 0,
  updatedAt: '2026-08-17 16:00:00',
  formulaHint: '',
  dependencies: [],
  warnings: [],
  lines: [],
  attachments: [],
  payload: {},
  calculation: {},
  calculationStatus: 'pending',
  dependencyStatus: 'current',
  filledAt: '',
}

describe('internal quote baseline difference navigation', () => {
  it('shows section readiness and routes department and whole-quote actions separately', async () => {
    const wrapper = mount(InternalQuoteSectionRail, {
      props: {
        sections: [salesSection],
        activeCode: 'sales',
        wholeQuoteReview: true,
        differentSectionCodes: ['sales'],
        blockProgress: {
          sales: [{ id: 'testing-fee', title: '测试费部分', requirement: 'optional', status: 'optional', criteria: '可选' }],
        },
      },
    })

    const departmentButton = wrapper.findAll('button').find(button => button.text().includes('业务部'))!
    expect(departmentButton.text()).toContain('与基准款不同')
    expect(wrapper.get('[role="status"]').text()).toContain('业务部填写状态')
    expect(wrapper.get('[role="status"]').text()).toContain('测试费部分')
    await departmentButton.trigger('click')
    expect(wrapper.emitted('select')).toEqual([['sales']])
    await wrapper.findAll('button').find(button => button.text().includes('整单操作'))!.trigger('click')
    expect(wrapper.emitted('select-page')).toEqual([['actions']])
    await wrapper.setProps({ differentSectionCodes: [] })
    expect(departmentButton.text()).not.toContain('与基准款不同')
  })
})
