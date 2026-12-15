import { flushPromises, mount } from '@vue/test-utils'
import { it, expect, vi } from 'vitest'
import Report from '@/features/carton-procurement/tabs/CartonInventoryMonthReport.vue'
import { readInventoryMonth, type InventoryMonthRow } from '@/api/cartonInventoryMonth'

vi.mock('@/api/cartonInventoryMonth', () => ({ readInventoryMonth: vi.fn() }))
const props = { factoryId: 'huaxing', viewerKey: 'keeper', period: '2026-09', customer: '全部客户', search: '', refreshKey: 0, connected: true }
const unit = { unit: '个', opening_quantity: '10', inbound_quantity: '2', outbound_quantity: '-3', adjustment_quantity: '-1', ending_quantity: '14' }
const row: InventoryMonthRow = {
  customer_code: '', customer_name: '', currency: 'CNY', ending_amount: null, quantities_by_unit: [unit],
}

it('reads immediately, labels missing customers and prices, and refreshes without losing unit distinctions', async () => {
  const read = vi.mocked(readInventoryMonth)
  read.mockResolvedValueOnce([row]).mockResolvedValueOnce([{
    ...row, customer_name: '甲', ending_amount: '58', quantities_by_unit: [unit, { ...unit, unit: '张' }],
  }])
  const wrapper = mount(Report, { props })
  await flushPromises()
  expect(read).toHaveBeenCalledWith('huaxing', '2026-09', expect.any(AbortSignal))
  expect(wrapper.text()).toContain('未标明客户')
  expect(wrapper.text()).toContain('待核价')
  expect(wrapper.text()).toContain('+3（净冲销）')
  await wrapper.get('button').trigger('click')
  await flushPromises()
  expect(wrapper.findAll('tbody tr')).toHaveLength(2)
  expect(wrapper.text()).toContain('58.00')
  expect(wrapper.text()).toContain('张')
  await wrapper.setProps({ customer: '乙' })
  expect(wrapper.find('table').exists()).toBe(false)
  wrapper.unmount()
})

it('ignores a late previous factory response and clears amounts on errors and disconnect', async () => {
  let resolve!: (rows: InventoryMonthRow[]) => void
  vi.mocked(readInventoryMonth)
    .mockReturnValueOnce(new Promise(done => { resolve = done }))
    .mockResolvedValueOnce([{ ...row, customer_name: '新厂客户' }])
    .mockRejectedValueOnce(new Error('失败'))
  const wrapper = mount(Report, { props })
  await wrapper.setProps({ factoryId: 'huadeng', period: '2026-10' })
  await flushPromises()
  resolve([{ ...row, customer_name: '旧厂客户' }])
  await flushPromises()
  expect(wrapper.text()).toContain('新厂客户')
  expect(wrapper.text()).not.toContain('旧厂客户')
  await wrapper.setProps({ refreshKey: 1 })
  await flushPromises()
  expect(wrapper.get('[role=alert]').text()).toContain('读取失败')
  expect(wrapper.find('table').exists()).toBe(false)
  await wrapper.setProps({ connected: false })
  expect(wrapper.get('button').attributes('disabled')).toBeDefined()
  wrapper.unmount()
})
