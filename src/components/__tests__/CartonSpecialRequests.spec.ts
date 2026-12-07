import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import Component from '../CartonSpecialRequests.vue'
import type { SpecialRequest } from '@/api/cartonSpecialRequests'

const api = vi.hoisted(() => ({ list: vi.fn(), detail: vi.fn(), save: vi.fn(), adjust: vi.fn(), manualReceive: vi.fn(), action: vi.fn(), attach: vi.fn(), download: vi.fn(), markOptions: vi.fn() }))
vi.mock('@/api/cartonSpecialRequests', () => ({ cartonSpecialRequestsApi: api }))
vi.mock('@/stores/auth', () => ({ useAuthStore: () => ({ can: () => false }) }))
function fixture(patch: Partial<SpecialRequest> = {}): SpecialRequest {
  return { id: 'REQ', request_no: 'SP-01', factory_id: 'huaxing', kind: 'SAMPLE', title: '客户确认样板', requester_name: '张同事',
    status: 'SUBMITTED', revision: 1, current_version_id: 'VERSION1', quote_version_id: '', pricing_kind: 'PENDING_QUOTE', promised_date: '',
    customer_code: '', customer_name: '', workshop_id: '', purpose: '打样', required_date: '2026-10-25',
    lines: [{ id: 'L1', packaging_type: '普通箱', paper_quality: 'A=B', specification: '10*20*30', dimension_unit: 'cm', quantity: '10', unit: '个', item_no: '', received_quantity: '0', remaining_quantity: '10' }],
    attachments: [], messages: [], shipments: [], history: [], permissions: {}, ...patch }
}
function setup(props: { supplier?: boolean; receiving?: boolean; requestId?: string } = {}) {
  return mount(Component, { global: { stubs: { CartonQuickAssetLibrary: true } }, props: { factoryId: 'huaxing', requestId: 'REQ', ...props } })
}
beforeEach(() => { vi.resetAllMocks(); api.detail.mockResolvedValue(fixture()) })
describe('历史特殊单只读详情', () => {
  it.each([true, false])('按服务端资源权限显示历史采购单和附件 (%s)', async allowed => {
    api.detail.mockResolvedValue(fixture({ permissions: { can_view_order_resources: allowed, can_edit: true },
      attachments: [{ id: 'file', filename: '图纸.pdf' }] }))
    const wrapper = setup({ receiving: true })
    await flushPromises()
    expect(api.detail).toHaveBeenCalledWith('huaxing', 'REQ', false, expect.any(AbortSignal), true)
    expect(wrapper.text().includes('查看历史采购单')).toBe(allowed)
    const library = wrapper.findComponent({ name: 'CartonQuickAssetLibrary' })
    expect(library.exists()).toBe(allowed)
    if (allowed) expect(library.props()).toMatchObject({ readOnly: true, documentContext: { source: 'ARCHIVE', id: 'REQ', kind: 'SAMPLE', issue_id: 'VERSION1' } })
    expect(wrapper.find('form').exists()).toBe(false)
    expect(api.save).not.toHaveBeenCalled()
    wrapper.unmount()
  })
  it('切厂清空详情并忽略迟到的原厂响应', async () => {
    let resolve!: (value: SpecialRequest) => void
    api.detail.mockImplementationOnce(() => new Promise<SpecialRequest>(complete => { resolve = complete }))
    const wrapper = setup({ supplier: true })
    api.detail.mockResolvedValueOnce(fixture({ request_no: 'SP-NEW', factory_id: 'huadeng' }))
    await wrapper.setProps({ factoryId: 'huadeng' })
    await flushPromises()
    resolve(fixture())
    await flushPromises()
    expect(wrapper.text()).toContain('SP-NEW')
    expect(wrapper.text()).not.toContain('SP-01')
    expect(api.detail).toHaveBeenLastCalledWith('huadeng', 'REQ', true, expect.any(AbortSignal), false)
    wrapper.unmount()
  })
  it('详情失败后可以按原单重试', async () => {
    api.detail.mockRejectedValueOnce(new Error('网络中断'))
    const wrapper = setup()
    await flushPromises()
    await wrapper.get('[role="alert"] button').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('SP-01 · 历史只读')
    expect(api.detail).toHaveBeenCalledTimes(2)
    wrapper.unmount()
  })
})
