import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import InternalQuoteInteractiveDonut from '@/components/modules/sales/internal-quote/InternalQuoteInteractiveDonut.vue'

const entries = [
  { key: 'engineering', label: '工程部', amount: 3, color: '#2563eb', detail: '有效计算' },
  { key: 'assembly', label: '装配部', amount: 7, color: '#8b5cf6', detail: '有效计算' },
  { key: 'painting', label: '喷油部', amount: 0, color: '#ef4444', detail: '未参与', inactive: true },
]

describe('InternalQuoteInteractiveDonut', () => {
  it('summarizes participating departments and keeps zero amounts in the legend only', () => {
    const wrapper = mount(InternalQuoteInteractiveDonut, {
      props: { entries, totalLabel: '部门合计', displayTotal: 10 },
    })

    const ring = wrapper.get('[role="img"]')
    expect(ring.findAll('[role="button"]')).toHaveLength(2)
    expect(ring.find('[aria-label^="喷油部"]').exists()).toBe(false)
    expect(wrapper.get('[aria-live="polite"]').text()).toContain('部门合计')
    expect(wrapper.get('[aria-live="polite"]').text()).toContain('10.0000')
    const inactive = wrapper.get('[role="button"][aria-label^="喷油部"]')
    expect(inactive.text()).toContain('未参与')
    expect(inactive.attributes('aria-label')).toContain('0.0%')
  })

  it('previews a department and restores the total when the pointer leaves', async () => {
    const wrapper = mount(InternalQuoteInteractiveDonut, {
      props: { entries, totalLabel: '部门合计', displayTotal: 10 },
    })
    const engineeringSlice = wrapper.get('[role="img"] [aria-label^="工程部"]')

    await engineeringSlice.trigger('mouseenter')

    const summary = wrapper.get('[aria-live="polite"]')
    expect(summary.text()).toContain('工程部')
    expect(summary.text()).toContain('3.0000')
    expect(summary.text()).toContain('30.0%')

    await engineeringSlice.trigger('mouseleave')
    expect(summary.text()).toContain('部门合计')
  })

  it('links legend hover to its slice and supports click-to-pin details', async () => {
    const wrapper = mount(InternalQuoteInteractiveDonut, {
      props: { entries, totalLabel: '部门合计', displayTotal: 10 },
    })
    const assembly = wrapper.get('dl [aria-label^="装配部"]')
    const engineering = wrapper.get('[role="img"] [aria-label^="工程部"]')
    const summary = wrapper.get('[aria-live="polite"]')
    await assembly.trigger('mouseenter')
    expect(summary.text()).toContain('装配部')
    expect(summary.text()).toContain('70.0%')
    await assembly.trigger('click')
    await assembly.trigger('mouseleave')
    expect(summary.text()).toContain('装配部')

    await engineering.trigger('focus')
    expect(summary.text()).toContain('工程部')
    await engineering.trigger('blur')
    expect(summary.text()).toContain('装配部')
    await assembly.trigger('keydown', { key: 'Enter' })
    expect(summary.text()).toContain('部门合计')
  })
})
