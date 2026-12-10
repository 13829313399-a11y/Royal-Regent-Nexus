import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import ShippingBillManagementPanel from '../ShippingBillManagementPanel.vue'

const api = vi.hoisted(() => ({
  getShippingMailAccount: vi.fn(),
  listShippingBillMailCandidates: vi.fn(),
}))
vi.mock('@/api/shippingMail', () => api)

enableAutoUnmount(afterEach)

beforeEach(() => {
  vi.resetAllMocks()
  api.getShippingMailAccount.mockResolvedValue({
    username: 'shipping@example.com', configured: true, has_password: true,
    last_status: 'ok', last_sync_at: '2026-12-06T16:55:12',
  })
})

it('searches synced candidates and provides the existing mail import entry', async () => {
  api.listShippingBillMailCandidates.mockResolvedValue({ rows: [{
    id: 'mail-1', subject: 'Draft B/L ABC', sender: 'carrier@example.com',
    customer: 'Customer', contract_no: 'ABC-012', attachment: '', cartons: null, cbm: 0,
  }], truncated: false })
  const wrapper = mount(ShippingBillManagementPanel, { props: { factoryId: 'huaxing' }, attachTo: document.body })
  await flushPromises()

  expect(api.listShippingBillMailCandidates).toHaveBeenCalledWith('huaxing')
  expect(wrapper.get('tbody').text()).toContain('Draft B/L ABC')
  expect(wrapper.get('tbody').text()).toContain('0.00')
  await wrapper.get('input[aria-label="邮件主题"]').setValue('missing')
  await wrapper.get('form').trigger('submit')
  expect(wrapper.get('tbody').text()).toContain('没有符合条件的邮件')
  await wrapper.findAll('button').find((button) => button.text() === '重置')!.trigger('click')
  expect(wrapper.get('tbody').text()).toContain('Draft B/L ABC')
  await wrapper.findAll('button').find((button) => button.text() === '前往邮件导入')!.trigger('click')
  expect(wrapper.emitted('open-mail')).toHaveLength(1)
})

it('distinguishes a failed candidate request from a successful empty list on retry', async () => {
  api.listShippingBillMailCandidates
    .mockRejectedValueOnce(new Error('service unavailable'))
    .mockResolvedValueOnce({ rows: [], truncated: false })
  const wrapper = mount(ShippingBillManagementPanel, { props: { factoryId: 'huaxing' }, attachTo: document.body })
  await flushPromises()

  expect(wrapper.get('[role="alert"]').text()).toContain('读取提单邮件失败')
  expect(wrapper.text()).not.toContain('暂无已同步的提单候选')
  await wrapper.findAll('button').find((button) => button.text() === '刷新列表')!.trigger('click')
  await flushPromises()
  expect(wrapper.text()).toContain('暂无已同步的提单候选')
})
