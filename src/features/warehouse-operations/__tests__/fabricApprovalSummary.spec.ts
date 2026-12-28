import { expect, it, vi } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'
import { flushPromises, mount } from '@vue/test-utils'
import Workspace from '../FabricApprovalsWorkspace.vue'

vi.mock('@/api/fabricApprovals', () => ({ fabricApprovalsApi: { list: async () => ({
  can_review: false, items: [{
    id: 'FA-1', target_id: 'FB-022226458d1947cca9eb', source: 'COUNT', category: 'STOCKTAKE',
    status: 'RETURNED', reason: '核对盘点实物差异', decision_note: '实盘待重新核实',
    count_summary: { line_count: 1, difference_count: 1, note: '货架复盘', book: '100', actual: '95',
      unit: '码', difference: '-5', percent: '5', triggers: ['单批差异达到 5%'], amount_cny: '54.35' },
    impact: { changes: [{ before: { item_name: '米色布', item_code: '001' } }], dependencies: [{ reason: '卷尾短少' }] },
  }],
}) } }))

it('finds a returned count by material, note, line reason or tail without losing the rejection', async () => {
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/', component: Workspace }] })
  await router.push('/')
  const wrapper = mount(Workspace, { props: { mode: 'mine' }, global: { plugins: [router] } })
  await flushPromises()
  expect(wrapper.text()).toContain('盘亏 5 码（5%）')
  expect(wrapper.text()).toContain('54.35 元')
  expect(wrapper.text()).toContain('货架复盘')
  for (const term of ['米色布', '001', '货架复盘', '卷尾短少', 'CCA9EB', '重新核实']) {
    await wrapper.get('input[type=search]').setValue(term)
    expect(wrapper.text()).toContain('实盘待重新核实')
  }
  await wrapper.get('input[type=search]').setValue('另一张单')
  expect(wrapper.find('li').exists()).toBe(false)
  wrapper.unmount()
})
