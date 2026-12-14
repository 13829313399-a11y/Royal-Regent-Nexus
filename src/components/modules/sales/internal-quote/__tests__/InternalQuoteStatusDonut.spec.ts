import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import InternalQuoteStatusDonut from '@/components/modules/sales/internal-quote/InternalQuoteStatusDonut.vue'

const rows = [
  { key: 'in_progress' as const, label: '进行中', count: 6, percentage: 60, color: '#2563eb' },
  { key: 'completed' as const, label: '已完成', count: 3, percentage: 30, color: '#14b8a6' },
  { key: 'canceled' as const, label: '已取消', count: 1, percentage: 10, color: '#f87171' },
]

describe('InternalQuoteStatusDonut', () => {
  it('exposes counts, shares and keyboard controls for each status', () => {
    const wrapper = mount(InternalQuoteStatusDonut, { props: { rows, total: 10, periodLabel: '本月' } })

    const segments = wrapper.findAll('[role="button"][aria-pressed]')
    expect(segments).toHaveLength(rows.length)
    for (const row of rows) {
      const control = segments.find(segment => segment.attributes('aria-label')?.startsWith(row.label))!
      expect(control.attributes('aria-label')).toContain(row.count + ' 份')
      expect(control.attributes('aria-label')).toContain(row.percentage.toFixed(1) + '%')
      expect(control.attributes('tabindex')).toBe('0')
    }
    const summary = wrapper.get('[aria-live="polite"]')
    expect(summary.text()).toContain('10')
    expect(summary.text()).toContain('总报价')
    expect(wrapper.get('[aria-label="滑动查看报价状态"]').attributes('max')).toBe(String(rows.length))
  })

  it('previews, locks and slides between status details', async () => {
    const wrapper = mount(InternalQuoteStatusDonut, { props: { rows, total: 10, periodLabel: '本月' } })
    const ongoing = wrapper.get('[role="button"][aria-label^="进行中"]')
    const completed = wrapper.get('[role="button"][aria-label^="已完成"]')
    const summary = wrapper.get('[aria-live="polite"]')
    await ongoing.trigger('click')
    expect(ongoing.attributes('aria-pressed')).toBe('true')
    await completed.trigger('mouseenter')
    expect(summary.text()).toContain('已完成')
    expect(summary.text()).toContain('30.0%')
    await completed.trigger('mouseleave')
    expect(summary.text()).toContain('进行中')
    expect(summary.text()).toContain('60.0%')

    await completed.trigger('keydown', { key: 'Enter' })
    expect(completed.attributes('aria-pressed')).toBe('true')
    expect(ongoing.attributes('aria-pressed')).toBe('false')
    await wrapper.get('[aria-label="滑动查看报价状态"]').setValue('1')
    expect(summary.text()).toContain('进行中')
    await wrapper.get('button[aria-label="查看下一个报价状态"]').trigger('click')
    expect(summary.text()).toContain('已完成')
    expect(summary.text()).toContain('3')

    await wrapper.setProps({ rows: [{ ...rows[0]!, percentage: 100 }], total: 6 })
    expect(summary.text()).toContain('总报价')
    expect(summary.text()).toContain('6')
    expect(ongoing.attributes('aria-pressed')).toBe('false')
  })
})
