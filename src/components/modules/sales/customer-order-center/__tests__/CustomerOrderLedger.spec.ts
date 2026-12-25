import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import CustomerOrderLedger from '../CustomerOrderLedger.vue'
import CustomerOrderHistoryImport from '../CustomerOrderHistoryImport.vue'

vi.mock('@/components/CartonMaterialsSourceButton.vue', () => ({ default: { template: '<span>订单资料</span>' } }))

const api = vi.hoisted(() => ({
  capabilities: vi.fn(), list: vi.fn(), exportHeyuan: vi.fn(), detail: vi.fn(), importIndonesia: vi.fn(), amend: vi.fn(), cancel: vi.fn(), restore: vi.fn(), dispatch: vi.fn(), confirmShipment: vi.fn(), reverseShipment: vi.fn(),
}))
const historyApi = vi.hoisted(() => ({ customers: vi.fn(), preview: vi.fn(), confirm: vi.fn(), correctOpening: vi.fn() }))
vi.mock('@/api/customerOrderLedger', () => ({ customerOrderLedgerApi: api, customerOrderLedgerSourceUrl: vi.fn(() => '/api/customer-order-ledger/sources/source-1?factory_id=huaxing') }))
vi.mock('@/api/customerOrderHistory', () => ({ customerOrderHistoryApi: historyApi }))

const line = {
  id: 'line-1', factory_id: 'huaxing', customer_code: 'buzzbee', customer_name: 'BuzzBee', reference_no: '0009382481', product_no: '00123', quantity: '0100', shipped_quantity: '0020', remaining_quantity: '0080', status: 'active' as const, version: 2, revision: 4, dispatch_status: 'unsent' as const, data: { requested_ship_date: '2026-10-01' }, created_at: '', updated_at: '',
}

function mountLedger() {
  api.capabilities.mockResolvedValue({ read: true, write: true, dispatch: true, shipment_confirm: true, inbox_read: false, inbox_receive: false })
  api.list.mockResolvedValue({ items: [line], total: 1, page: 1, page_size: 50, customers: [{ code: 'buzzbee', name: 'BuzzBee' }] })
  api.detail.mockResolvedValue({ line, versions: [], dispatches: [], shipments: [], sources: [] })
  return mount(CustomerOrderLedger, { props: { factoryId: 'huaxing', factoryName: '华兴厂' } })
}

describe('CustomerOrderLedger', () => {
  beforeEach(() => { vi.clearAllMocks() })
  it('exports the current non-B ledger scope only with the dedicated capability', async () => {
    const wrapper = mountLedger()
    await flushPromises()
    api.capabilities.mockResolvedValue({ read: true, ledger_export: true })
    api.list.mockResolvedValue({ items: [{ ...line, factory_id: 'huadeng' }], total: 76, customers: [] })
    await wrapper.setProps({ factoryId: 'huadeng', factoryName: '华登' })
    await flushPromises()
    const button = '[data-testid="ledger-export-heyuan"]'
    api.exportHeyuan.mockRejectedValueOnce(new Error('请分批导出'))
    await wrapper.get(button).trigger('click')
    await flushPromises()
    expect(api.exportHeyuan).toHaveBeenCalledWith('huadeng',
      { customerCode: '', view: 'all', q: '' }, expect.any(AbortSignal))
    expect(wrapper.text()).toContain('请分批导出')
    await wrapper.setProps({ displayMode: 'schedule' })
    await flushPromises()
    expect(wrapper.find(button).exists()).toBe(false)
    wrapper.unmount()
  })

  it('downloads all matched B ledger entries, ignores pending searches and cancels stale downloads', async () => {
    const wrapper = mountLedger()
    const button = '[data-testid="ledger-export-heyuan"]'
    await flushPromises()
    expect(wrapper.find(button).exists()).toBe(false)
    api.capabilities.mockResolvedValue({ read: true, jp_enquiries: true, huakang_b_export: true })
    api.list.mockResolvedValue({ items: [{ ...line, factory_id: 'huakang-b' }], total: 75, customers: [] })
    await wrapper.setProps({ factoryId: 'huakang-b' })
    await flushPromises()
    const search = wrapper.get('input[type=search]')
    await search.setValue(' 0007 ')
    expect(wrapper.get(button).attributes('disabled')).toBeDefined()
    await wrapper.get('select[aria-label="筛选走货状态"]').setValue('enquiries')
    await flushPromises()
    api.exportHeyuan.mockRejectedValueOnce(new Error('请分批导出'))
    await wrapper.get(button).trigger('click')
    await flushPromises()
    expect(api.exportHeyuan).toHaveBeenCalledWith('huakang-b',
      { customerCode: '', view: 'enquiries', q: '0007' }, expect.any(AbortSignal))
    expect(wrapper.text()).toContain('请分批导出')
    api.exportHeyuan.mockReturnValueOnce(new Promise(() => {}))
    await wrapper.get(button).trigger('click')
    expect(wrapper.get(button).attributes('disabled')).toBeDefined()
    const signal = api.exportHeyuan.mock.calls.at(-1)?.[2]
    await wrapper.setProps({ displayMode: 'schedule' })
    await flushPromises()
    expect(signal.aborted).toBe(true)
    expect(wrapper.find(button).exists()).toBe(false)
    wrapper.unmount()
  })

  it('lists partial JP enquiries alongside orders only in the Huakang B ledger', async () => {
    const wrapper = mountLedger()
    await flushPromises()
    api.capabilities.mockResolvedValue({ read: true, jp_enquiries: true })
    const order = { ...line, factory_id: 'huakang-b' }
    const enquiry = {
      id: 'jp-1', factory_id: 'huakang-b', status: 'enquiry', reference_no: '0126-1001',
      customer_name: '', product_no: '', quantity: '', data: {
        order_number: '0126-1001', po_no: '0007', unit_price_hkd: '0', source_hash: 'private',
      },
    }
    api.list.mockResolvedValue({ items: [enquiry, order], total: 2, customers: [] })
    await wrapper.setProps({ factoryId: 'huakang-b', factoryName: '华康 B' })
    await flushPromises()
    expect(api.list).toHaveBeenLastCalledWith('huakang-b', expect.objectContaining({ jpEnquiries: 'include' }))
    expect(wrapper.text()).toContain('上传排期识别')
    expect(wrapper.text()).toContain('新建导入')
    expect(wrapper.findAll('tbody tr')).toHaveLength(2)
    const row = wrapper.get('tbody tr')
    expect(row.findAll('td').map(td => td.text())).toEqual([
      '—JP 问单', '0126-10010007', '—', '—', '—', '—', '—', 'JP 问单', '—', '—', '详情',
    ])
    await row.get('button').trigger('click')
    const panel = wrapper.get('[role="dialog"]')
    expect(panel.text()).toContain('单价（HKD）0')
    expect(panel.text()).toContain('问单单价待核对')
    expect(panel.text()).toContain('客户要求交期（截数期）—')
    expect(panel.text()).not.toContain('private')
    expect(panel.findAll('button')).toHaveLength(1)
    expect(api.detail).not.toHaveBeenCalled()
    await panel.get('button').trigger('click')
    await wrapper.get('select[aria-label="筛选走货状态"]').setValue('enquiries')
    await flushPromises()
    expect(api.list).toHaveBeenLastCalledWith('huakang-b', expect.objectContaining({ jpEnquiries: 'only', view: 'all' }))
    expect(wrapper.findAll('tbody tr')).toHaveLength(1)
    await wrapper.get('select[aria-label="筛选走货状态"]').setValue('shipped')
    await flushPromises()
    expect(api.list.mock.calls.at(-1)?.[1]).not.toHaveProperty('jpEnquiries')
    expect(wrapper.get('tbody').text()).not.toContain('JP 问单')
    api.capabilities.mockResolvedValue({ read: true, jp_enquiries: false })
    await wrapper.get('select[aria-label="筛选走货状态"]').setValue('all')
    await flushPromises()
    expect(wrapper.text()).not.toContain('JP 问单')
    api.capabilities.mockResolvedValue({ read: true, jp_enquiries: true })
    await wrapper.setProps({ displayMode: 'schedule' })
    await flushPromises()
    expect(wrapper.text()).not.toContain('JP 问单')
    expect(api.list.mock.calls.at(-1)?.[1]).not.toHaveProperty('jpEnquiries')
    await wrapper.setProps({ factoryId: 'huaxing', displayMode: 'ledger' })
    await flushPromises()
    expect(wrapper.text()).not.toContain('JP 问单')
    wrapper.unmount()
  })

  it('shows the original JP record inside its single converted order without overwriting formal values', async () => {
    const order = { ...line, factory_id: 'huakang-b', reference_no: '0126-21615', jp_converted: true }
    const original = {
      status: 'enquiry', customer_name: '问单客户', created_at: '2026-10-13T11:22:33',
      data: { order_number: order.reference_no, po_no: '000112', quantity: '648', unit_price_hkd: '0', private: 'secret' },
      jp_schedule: { stage: '正单', as_of: '2026-12-15' },
    }
    api.capabilities.mockResolvedValue({ read: true, jp_enquiries: true })
    api.list.mockResolvedValue({ items: [order], total: 1, customers: [] })
    api.detail.mockResolvedValue({ line: order, jp_enquiry: original, versions: [], sources: [], dispatches: [], shipments: [] })
    const wrapper = mount(CustomerOrderLedger, { props: { factoryId: 'huakang-b', factoryName: '华康 B' } })
    await flushPromises()
    const rows = wrapper.findAll('tbody tr')
    expect(rows).toHaveLength(1)
    expect(rows[0]!.text()).toContain('问单已转正')
    expect(rows[0]!.findAll('td')[3]!.text()).toBe(order.quantity)
    await rows[0]!.get('button').trigger('click')
    await flushPromises()
    const panel = wrapper.get('[role="dialog"] details')
    expect(panel.get('summary').text()).toContain('原 JP 问单 · 0126-21615')
    expect(panel.text()).toContain('2026-12-15 排期显示「正单」')
    expect(panel.text()).toContain('客户 P/O000112')
    expect(panel.text()).toContain('订单数量648')
    expect(panel.text()).toContain('单价（HKD）0')
    expect(panel.text()).not.toContain('secret')
    expect(panel.findAll('input,button')).toHaveLength(0)
    wrapper.unmount()
  })

  it('shows saved CNY money with currency labels and its source evidence', async () => {
    const wrapper = mountLedger()
    api.detail.mockResolvedValue({ line: { ...line, customer_code: 'zuru', data: {
      unit_price_cny: '322.9279', amount_cny: '775026.90', unit_price_usd: '', amount_usd: '',
      lineage: { unit_price_cny: 'domestic.pdf · Price CNY', amount_cny: 'domestic.pdf · Total CNY' },
    } }, versions: [], dispatches: [], shipments: [], sources: [] })
    await flushPromises()
    await wrapper.get('button.ledger__link').trigger('click')
    await flushPromises()
    const detail = wrapper.get('[role="dialog"]').text()
    expect(detail).toContain('单价（CNY）')
    expect(detail).toContain('322.9279')
    expect(detail).toContain('金额（CNY）')
    expect(detail).toContain('775026.90')
    expect(detail).toContain('domestic.pdf · Price CNY')
    expect(detail).toContain('单价（USD）—')
    expect(detail).toContain('金额（USD）—')
    wrapper.unmount()
  })

  it('reviews eligible cutting orders once, sends the chosen versions and reports partial success', async () => {
    const first = { ...line, factory_id: 'huakang-c', cutting_dispatched: false }
    const second = { ...first, id: 'other', revision: 7, dispatch_status: 'sent' }
    api.capabilities.mockResolvedValue({ read: true, dispatch: true, cutting_dispatch_enabled: true })
    api.list.mockResolvedValue({ items: [first, second, { ...first, id: 'sent', cutting_dispatched: true },
      { ...first, id: 'cancel', status: 'cancelled' }, { ...first, id: 'nodate', data: {} },
      { ...first, id: 'shipped', remaining_quantity: '0' }], total: 6, customers: [] })
    const w = mount(CustomerOrderLedger, { props: { factoryId: 'huakang-c', factoryName: '华康C' }, global: { stubs: { teleport: true } } })
    await flushPromises()
    expect(w.findAll('tbody input[type=checkbox]')).toHaveLength(2)
    await w.get('thead input').setValue(true)
    await w.get('.batch-bar button').trigger('click')
    expect(w.get('[role=dialog]').text()).toContain('共 2 笔')
    expect(api.dispatch).not.toHaveBeenCalled()
    api.dispatch.mockResolvedValueOnce({ ...first, cutting_dispatched: true })
      .mockRejectedValueOnce({ response: { status: 409, data: { detail: '版本冲突' } } })
    await w.get('[role=dialog] footer button:last-child').trigger('click')
    await flushPromises()
    expect(api.dispatch.mock.calls).toEqual([[first.id, 'huakang-c', { expected_revision: 4, recipients: ['cutting'] }],
      ['other', 'huakang-c', { expected_revision: 7, recipients: ['cutting'] }]])
    expect(w.get('[role=dialog]').text()).toContain('已下发 1 / 2')
    expect(w.get('[role=dialog]').text()).toContain('版本冲突')
    await w.get('[role=dialog] footer button').trigger('click')
    await flushPromises()
    expect(w.get('.batch-bar').text()).toContain('已选 0')
    await w.setProps({ factoryId: 'huaxing' })
    await flushPromises()
    expect(w.find('.batch-bar').exists()).toBe(false)
    w.unmount()
  })
  it('imports only the selected order after choosing its Indonesia source', async () => {
    api.capabilities.mockResolvedValue({ read: true, indonesia_schedule_import: true })
    api.list.mockResolvedValue({ items: [line], total: 1, customers: [] })
    api.detail.mockResolvedValue({ line, versions: [], dispatches: [], shipments: [], sources: [] })
    api.importIndonesia.mockResolvedValue({ id: 12 })
    const wrapper = mount(CustomerOrderLedger, { props: { factoryId: 'huaxing', factoryName: '华兴' } })
    await flushPromises()
    await wrapper.get('button.ledger__link').trigger('click')
    await flushPromises()
    const panel = wrapper.findAll('section').find(section => section.find('h4').exists() && section.find('h4').text() === '印尼接单排期')!
    expect(panel.get('button').attributes('disabled')).toBeDefined()
    await panel.get('select').setValue('RRM')
    await panel.get('button').trigger('click')
    await flushPromises()
    expect(api.importIndonesia).toHaveBeenCalledWith(line.id, 'huaxing', line.revision, 'RRM')
    expect(wrapper.text()).toContain('已导入印尼接单排期')
    wrapper.unmount()
  })

  it('shows an undated saved order and allows dispatch only after the amended date is saved', async () => {
    api.capabilities.mockResolvedValue({ read: true, write: true, dispatch: true })
    const undated = { ...line, data: { requested_ship_date: '' } }
    api.list.mockResolvedValue({ items: [undated], total: 1, page: 1, page_size: 50, customers: [] })
    api.detail.mockResolvedValue({ line: undated, versions: [], dispatches: [], shipments: [], sources: [] })
    const wrapper = mount(CustomerOrderLedger, { props: { factoryId: 'huaxing', factoryName: '华兴厂' } })
    await flushPromises()
    expect(wrapper.get('tbody').text()).toContain('待补')
    await wrapper.get('button.ledger__link').trigger('click')
    await flushPromises()
    expect(wrapper.get('[data-testid=pending-delivery-date]').text()).toContain('订单已保留')
    const dispatch = wrapper.findAll('button').find(button => button.text() === '发送订单')!
    expect(dispatch.attributes('disabled')).toBeDefined()
    const amend = wrapper.findAll('section').find(section => section.find('h4').text() === '修改订单')!
    await amend.get('input[type=date]').setValue('2027-01-01')
    expect(dispatch.attributes('disabled')).toBeDefined()
    dispatch.element.dispatchEvent(new Event('click'))
    await flushPromises()
    expect(api.dispatch).not.toHaveBeenCalled()
    await amend.findAll('textarea')[1]!.setValue('客户已确认交期')
    api.amend.mockResolvedValue(line)
    const dated = { ...line, revision: 5, data: { requested_ship_date: '2027-01-01' } }
    api.detail.mockResolvedValue({ line: dated, versions: [], dispatches: [], shipments: [], sources: [] })
    await amend.findAll('button').find(button => button.text() === '保存修改')!.trigger('click')
    await flushPromises()
    expect(api.amend).toHaveBeenCalledWith(line.id, 'huaxing', expect.objectContaining({ requested_ship_date: '2027-01-01', expected_revision: 4 }))
    expect(wrapper.find('[data-testid=pending-delivery-date]').exists()).toBe(false)
    expect(dispatch.attributes('disabled')).toBeUndefined()
    wrapper.unmount()
  })
  it('opens a linked record outside the current list and keeps keyboard focus inside its detail', async () => {
    api.capabilities.mockResolvedValue({ read: true, write: false, dispatch: false, shipment_confirm: false })
    api.list.mockResolvedValue({ items: [], total: 70, page: 1, page_size: 50, customers: [] })
    api.detail.mockResolvedValue({ line, versions: [], dispatches: [], shipments: [], sources: [] })
    const wrapper = mount(CustomerOrderLedger, { attachTo: document.body,
      props: { factoryId: 'huaxing', factoryName: '华兴厂', focusLineId: line.id } })
    await flushPromises()
    expect(api.detail).toHaveBeenCalledWith(line.id, 'huaxing')
    const dialog = wrapper.get('[role="dialog"]')
    expect(dialog.text()).toContain(line.reference_no)
    expect(dialog.element.contains(document.activeElement)).toBe(true)
    await dialog.trigger('keydown', { key: 'Escape' })
    expect(wrapper.emitted('close-detail')).toHaveLength(1)
    expect(wrapper.find('[role="dialog"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it('clears linked detail on factory changes and ignores an old factory response', async () => {
    api.capabilities.mockResolvedValue({ read: true, write: false })
    api.list.mockResolvedValue({ items: [], total: 0, page: 1, page_size: 50, customers: [] })
    let finishOld: ((value: unknown) => void) | undefined
    api.detail.mockImplementationOnce(() => new Promise(resolve => { finishOld = resolve }))
    const wrapper = mount(CustomerOrderLedger, { props: { factoryId: 'huaxing', factoryName: '华兴厂', focusLineId: line.id } })
    await flushPromises()
    api.detail.mockRejectedValueOnce(new Error('当前厂区中没有此订单'))
    await wrapper.setProps({ factoryId: 'huakang-a', factoryName: '华康A' })
    await flushPromises()
    finishOld?.({ line, versions: [], dispatches: [], shipments: [], sources: [] })
    await flushPromises()
    expect(wrapper.get('[role="dialog"]').text()).toContain('当前厂区中没有此订单')
    expect(wrapper.text()).not.toContain(line.reference_no)
    wrapper.unmount()
  })

  it('requires a second identity confirmation for business cancellation', async () => {
    const wrapper = mountLedger()
    await flushPromises()
    await wrapper.get('button.ledger__link').trigger('click')
    await flushPromises()
    const cancel = wrapper.findAll('section').find((section) => section.find('h4').exists() && section.find('h4').text() === '取消订单')!
    await cancel.get('textarea').setValue('用户误点取消')
    await cancel.get('button').trigger('click')
    expect(api.cancel).not.toHaveBeenCalled()
    expect(wrapper.get('[role="alertdialog"]').text()).toContain('0009382481')
    await wrapper.get('[role="alertdialog"]').findAll('button')[0]!.trigger('click')
    expect(api.cancel).not.toHaveBeenCalled()
    await cancel.get('button').trigger('click')
    api.cancel.mockResolvedValue({ ...line, status: 'cancelled' })
    await wrapper.get('[role="alertdialog"]').findAll('button')[1]!.trigger('click')
    await flushPromises()
    expect(api.cancel).toHaveBeenCalledWith('line-1', 'huaxing', { expected_revision: 4, reason: '用户误点取消' })
    wrapper.unmount()
  })

  it('restores the original order only after confirming, prevents double clicks and refreshes schedule detail', async () => {
    const cancelled = { ...line, status: 'cancelled' as const, remaining_quantity: '0' }
    api.capabilities.mockResolvedValue({ read: true, write: true, dispatch: false })
    api.detail.mockResolvedValue({ line: cancelled, versions: [], dispatches: [], shipments: [], sources: [] })
    const wrapper = mount(CustomerOrderLedger, { props: { factoryId: 'huaxing', factoryName: '华兴厂', detailOnly: true, focusLineId: line.id } })
    await flushPromises()
    const restore = wrapper.findAll('section').find((section) => section.find('h4').exists() && section.find('h4').text() === '恢复已取消订单')!
    await restore.get('button').trigger('click')
    expect(wrapper.text()).toContain('4 至 500')
    await restore.get('textarea').setValue('用户确认误取消恢复')
    await restore.get('button').trigger('click')
    expect(api.restore).not.toHaveBeenCalled()
    expect(wrapper.get('[role="alertdialog"]').text()).toContain('实际已走货：0020')
    let finishRestore: (() => void) | undefined
    api.restore.mockImplementationOnce(() => new Promise<void>((resolve) => { finishRestore = resolve }))
    await wrapper.get('[role="alertdialog"]').findAll('button')[1]!.trigger('click')
    await restore.get('button').trigger('click')
    expect(api.restore).toHaveBeenCalledTimes(1)
    expect(api.restore).toHaveBeenCalledWith('line-1', 'huaxing', {
      expected_revision: 4, reason: '用户确认误取消恢复', confirmed: true, notify_recipients: false,
    })
    expect(wrapper.get<HTMLButtonElement>('[aria-label="关闭详情"]').element.disabled).toBe(true)
    api.detail.mockResolvedValue({ line: { ...line, version: 3, revision: 5 }, versions: [], dispatches: [], shipments: [], sources: [] })
    finishRestore?.()
    await flushPromises()
    expect(wrapper.emitted('changed')).toHaveLength(1)
    expect(wrapper.text()).toContain('V3')
    expect(wrapper.text()).not.toContain('恢复已取消订单')
    wrapper.unmount()
  })

  it('does not expose restore to read-only users and requires dispatch permission for sent orders', async () => {
    const cancelled = { ...line, status: 'cancelled' as const, dispatch_status: 'sent' as const }
    api.capabilities.mockResolvedValue({ read: true, write: false, dispatch: false })
    api.detail.mockResolvedValue({ line: cancelled, versions: [], dispatches: [], shipments: [], sources: [] })
    const wrapper = mount(CustomerOrderLedger, { props: { factoryId: 'huaxing', factoryName: '华兴厂', detailOnly: true, focusLineId: line.id } })
    await flushPromises()
    expect(wrapper.text()).not.toContain('恢复已取消订单')
    api.capabilities.mockResolvedValue({ read: true, write: true, dispatch: false })
    api.detail.mockResolvedValue({ line: { ...cancelled, id: 'line-2' }, versions: [], dispatches: [], shipments: [], sources: [] })
    await wrapper.setProps({ focusLineId: 'line-2' })
    await flushPromises()
    const button = wrapper.findAll('button').find((button) => button.text() === '恢复该订单明细')!
    expect(button.element.disabled).toBe(true)
    expect(wrapper.text()).toContain('还需发送权限')
    wrapper.unmount()
  })

  it('acknowledges original-recipient notification and leaves stale failures unmodified', async () => {
    const cancelled = { ...line, status: 'cancelled' as const, dispatch_status: 'sent' as const }
    api.capabilities.mockResolvedValue({ read: true, write: true, dispatch: true })
    api.detail.mockResolvedValue({ line: cancelled, versions: [], dispatches: [], shipments: [], sources: [] })
    const wrapper = mount(CustomerOrderLedger, { props: { factoryId: 'huaxing', factoryName: '华兴厂', detailOnly: true, focusLineId: line.id } })
    await flushPromises()
    const restore = wrapper.findAll('section').find((section) => section.find('h4').exists() && section.find('h4').text() === '恢复已取消订单')!
    await restore.get('textarea').setValue('用户确认误取消恢复')
    await restore.get('button').trigger('click')
    expect(wrapper.get('[role="alertdialog"]').text()).toContain('原接收部门')
    api.restore.mockRejectedValueOnce(new Error('订单已被其他操作更新，请刷新后重试'))
    await wrapper.get('[role="alertdialog"]').findAll('button')[1]!.trigger('click')
    await flushPromises()
    expect(api.restore).toHaveBeenCalledWith('line-1', 'huaxing', expect.objectContaining({ notify_recipients: true }))
    expect(wrapper.emitted('changed')).toBeUndefined()
    expect(wrapper.text()).toContain('请刷新后重试')
    wrapper.unmount()
  })

  it('clears pending restore confirmation on factory change', async () => {
    api.capabilities.mockResolvedValue({ read: true, write: true })
    api.detail.mockResolvedValue({ line: { ...line, status: 'cancelled' }, versions: [], dispatches: [], shipments: [], sources: [] })
    const wrapper = mount(CustomerOrderLedger, { props: { factoryId: 'huaxing', factoryName: '华兴厂', detailOnly: true, focusLineId: line.id } })
    await flushPromises()
    const restore = wrapper.findAll('section').find((section) => section.find('h4').exists() && section.find('h4').text() === '恢复已取消订单')!
    await restore.get('textarea').setValue('用户确认误取消恢复')
    await restore.get('button').trigger('click')
    await wrapper.setProps({ factoryId: 'huakang-a', factoryName: '华康A厂', focusLineId: '' })
    await flushPromises()
    expect(wrapper.find('[role="alertdialog"]').exists()).toBe(false)
    expect(api.restore).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('offers cutting only when explicitly enabled and sends it with other recipients', async () => {
    api.capabilities.mockResolvedValue({ read: true, dispatch: true, cutting_dispatch_enabled: true })
    const localLine = { ...line, factory_id: 'huakang-c' }
    api.detail.mockResolvedValue({ line: localLine, versions: [], dispatches: [{ id: 'dispatch-cutting', recipient: 'cutting', version: 2, created_at: '2026-10-09', received_at: '' }], shipments: [], sources: [] })
    api.dispatch.mockResolvedValue(localLine)
    const wrapper = mount(CustomerOrderLedger, { props: { factoryId: 'huakang-c', factoryName: '华康C', detailOnly: true, focusLineId: 'line-1' } })
    await flushPromises()
    expect(wrapper.text()).toContain('裁床部')
    await wrapper.get('input[value="cutting"]').setValue(true)
    await wrapper.get('input[value="pmc"]').setValue(true)
    await wrapper.findAll('button').find(b => b.text() === '发送订单')!.trigger('click')
    await flushPromises()
    expect(api.dispatch).toHaveBeenLastCalledWith('line-1', 'huakang-c', { expected_revision: 4, recipients: ['cutting', 'pmc'] })
    wrapper.unmount()
  })
  it('does not offer the cutting recipient when its feature is disabled', async () => {
    const wrapper = mountLedger(); await flushPromises()
    await wrapper.get('button.ledger__link').trigger('click'); await flushPromises()
    expect(wrapper.find('input[value="cutting"]').exists()).toBe(false)
    wrapper.unmount()
  })
  it('opens only the focused order and notifies its schedule after saving', async () => {
    const wrapper = mountLedger()
    await flushPromises()
    api.list.mockClear()
    await wrapper.setProps({ detailOnly: true, focusLineId: 'line-1' })
    await flushPromises()
    expect(api.list).not.toHaveBeenCalled()
    expect(api.detail).toHaveBeenLastCalledWith('line-1', 'huaxing')
    let finishShipment: (() => void) | undefined
    api.confirmShipment.mockImplementationOnce(() => new Promise<void>((resolve) => { finishShipment = resolve }))
    await wrapper.findAll('.ledger__form input')[4]!.setValue('DN-FOCUSED-1')
    await wrapper.findAll('button').find((button) => button.text() === '确认走货')!.trigger('click')
    expect(wrapper.get<HTMLButtonElement>('[aria-label="关闭详情"]').element.disabled).toBe(true)
    finishShipment?.()
    await flushPromises()
    expect(wrapper.emitted('changed')).toHaveLength(1)
    expect(api.list).not.toHaveBeenCalled()
    expect(wrapper.find('[role="dialog"]').exists()).toBe(true)
    wrapper.unmount()
  })

  it('keeps a closed focused detail closed while permissions are still loading', async () => {
    let resolveCapabilities: ((value: Record<string, boolean>) => void) | undefined
    api.capabilities.mockImplementationOnce(() => new Promise((resolve) => { resolveCapabilities = resolve }))
    api.detail.mockClear()
    const wrapper = mount(CustomerOrderLedger, { props: { factoryId: 'huaxing', factoryName: '华兴厂', detailOnly: true, focusLineId: 'line-1' } })
    await wrapper.get('[aria-label="关闭详情"]').trigger('click')
    resolveCapabilities?.({ read: true })
    await flushPromises()
    expect(api.detail).not.toHaveBeenCalled()
    expect(wrapper.find('[role="dialog"]').exists()).toBe(false)
    expect(wrapper.emitted('close-detail')).toHaveLength(1)
    wrapper.unmount()
  })

  it('rejects a detail that does not match the selected order', async () => {
    api.capabilities.mockResolvedValue({ read: true })
    api.detail.mockResolvedValue({ line: { ...line, id: 'wrong-line' }, versions: [], dispatches: [], shipments: [], sources: [] })
    const wrapper = mount(CustomerOrderLedger, { props: { factoryId: 'huaxing', factoryName: '华兴厂', detailOnly: true, focusLineId: 'line-1' } })
    await flushPromises()
    expect(wrapper.text()).toContain('返回的订单与当前选择不一致')
    expect(wrapper.text()).not.toContain('0009382481')
    wrapper.unmount()
  })

  it('loads only the active factory and opens persisted line detail', async () => {
    const wrapper = mountLedger()
    await flushPromises()
    expect(api.list).toHaveBeenCalledWith('huaxing', expect.objectContaining({ view: 'all' }))
    expect(wrapper.text()).toContain('0009382481')
    expect(wrapper.text()).toContain('00123')
    await wrapper.get('button.ledger__link').trigger('click')
    await flushPromises()
    expect(api.detail).toHaveBeenCalledWith('line-1', 'huaxing')
    expect(wrapper.text()).toContain('修订 4')
  })

  it('keeps PO identifiers as strings when confirming shipment', async () => {
    const wrapper = mountLedger()
    await flushPromises()
    await wrapper.get('button.ledger__link').trigger('click')
    await flushPromises()
    api.confirmShipment.mockResolvedValue(line)
    const inputs = wrapper.findAll('.ledger__form input')
    await inputs[2]!.setValue('0007')
    await inputs[3]!.setValue('2026-10-02')
    await inputs[4]!.setValue('DN-0009')
    const shipmentButton = wrapper.findAll('button').find((button) => button.text() === '确认走货')
    await shipmentButton!.trigger('click')
    await flushPromises()
    expect(api.confirmShipment).toHaveBeenCalledWith('line-1', 'huaxing', expect.objectContaining({ quantity: '0007', document_no: 'DN-0009', expected_revision: 4, idempotency_key: expect.any(String) }))
  })

  it('shows customer fields, source lineage, versions and recipients in business language', async () => {
    const detailedLine = {
      ...line,
      data: {
        requested_ship_date: '2026-10-01', packaging: '彩盒', carton_mark: '外箱唛头', barcode: '6900000000012',
        source_kind: 'formal', import_controls: { preview_fingerprint: 'hidden' }, issues: [{ code: 'hidden' }],
        lineage: { carton_mark: '客户 PO 第 2 页', barcode: '客户条码资料' },
        history_migration: { cutoff_date: '2026-09-30', opening_shipped_quantity: '0020', sheet: 'ITEM表', row: 8, section: 'shipped', reason: '历史排期迁入', actor: '业务员', confirmed_at: '2026-10-01' },
        history_fields: [{ column: 'AZ', header: '客户自定义包装说明', value: '请使用蓝色内托' }], history_review: { sheet: '正单评审表', row: 18 },
      },
    }
    const wrapper = mountLedger()
    api.detail.mockResolvedValue({
      line: detailedLine,
      versions: [{ version: 1, data: { quantity: '0100', requested_ship_date: '2026-10-01', carton_mark: '旧箱唛', lineage: { carton_mark: '初始 PO' } }, reason: '初始确认', actor: '业务员', created_at: '2026-09-14' }],
      dispatches: [{ id: 'dispatch-1', recipient: 'pmc', version: 1, status: 'received', created_at: '2026-09-14', received_at: '2026-09-15', received_by: '王工' }],
      shipments: [], sources: [{ id: 'source-1', file_name: '正式订单.pdf', kind: 'formal' }],
    })
    await flushPromises()
    await wrapper.get('button.ledger__link').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('包装')
    expect(wrapper.text()).toContain('彩盒')
    expect(wrapper.text()).toContain('箱唛')
    expect(wrapper.text()).toContain('条码')
    expect(wrapper.text()).toContain('正式 PO')
    expect(wrapper.text()).toContain('字段来源说明')
    expect(wrapper.text()).toContain('PMC')
    expect(wrapper.text()).toContain('历史排期迁入期初')
    expect(wrapper.text()).toContain('期初已走货数量')
    expect(wrapper.text()).toContain('0020')
    expect(wrapper.text()).toContain('历史排期原始字段')
    const originalFields = wrapper.findAll('details').find((details) => details.text().includes('展开原排期字段'))!
    await originalFields.trigger('toggle')
    expect(originalFields.text()).toContain('客户自定义包装说明（AZ列）')
    expect(originalFields.text()).toContain('请使用蓝色内托')
    expect(originalFields.text()).toContain('ITEM表 · 第 8 行')
    expect(originalFields.text()).not.toContain('正单评审表')
    expect(wrapper.text()).toContain('V1 · 初始确认')
    expect(wrapper.text()).not.toContain('[object Object]')
    expect(wrapper.text()).not.toContain('import_controls')
  })

  it('paginates persisted lines and closes a stale detail before requesting the next page', async () => {
    api.capabilities.mockResolvedValue({ read: true, write: true, dispatch: true, shipment_confirm: true, inbox_read: false, inbox_receive: false })
    api.list
      .mockResolvedValueOnce({ items: [line], total: 51, page: 1, page_size: 50, customers: [] })
      .mockResolvedValueOnce({ items: [], total: 51, page: 2, page_size: 50, customers: [] })
    api.detail.mockResolvedValue({ line, versions: [], dispatches: [], shipments: [], sources: [] })
    const wrapper = mount(CustomerOrderLedger, { props: { factoryId: 'huaxing', factoryName: '华兴厂' } })
    await flushPromises()
    await wrapper.get('button.ledger__link').trigger('click')
    await flushPromises()
    expect(wrapper.find('[role="dialog"]').exists()).toBe(true)
    await wrapper.get('.ledger__pagination button:last-child').trigger('click')
    await flushPromises()
    expect(api.list).toHaveBeenLastCalledWith('huaxing', expect.objectContaining({ page: 2 }))
    expect(wrapper.find('[role="dialog"]').exists()).toBe(false)
  })

  it('clears an in-flight old-factory detail when the active factory changes', async () => {
    api.capabilities.mockResolvedValue({ read: true, write: true, dispatch: true, shipment_confirm: true, inbox_read: false, inbox_receive: false })
    api.list.mockResolvedValue({ items: [line], total: 1, page: 1, page_size: 50, customers: [] })
    let resolveDetail: ((value: { line: typeof line; versions: never[]; dispatches: never[]; shipments: never[]; sources: never[] }) => void) | undefined
    api.detail.mockImplementationOnce(() => new Promise((resolve) => { resolveDetail = resolve }))
    const wrapper = mount(CustomerOrderLedger, { props: { factoryId: 'huaxing', factoryName: '华兴厂' } })
    await flushPromises()
    await wrapper.get('button.ledger__link').trigger('click')
    expect(wrapper.find('[role="dialog"]').exists()).toBe(true)
    await wrapper.setProps({ factoryId: 'huakang-a', factoryName: '华康A厂' })
    await flushPromises()
    expect(wrapper.find('[role="dialog"]').exists()).toBe(false)
    resolveDetail?.({ line, versions: [], dispatches: [], shipments: [], sources: [] })
    await flushPromises()
    expect(wrapper.find('[role="dialog"]').exists()).toBe(false)
    expect(api.list).toHaveBeenLastCalledWith('huakang-a', expect.any(Object))
  })

  it('opens the independent history migration flow and refreshes the ledger after it saves', async () => {
    const wrapper = mountLedger()
    await flushPromises()
    await wrapper.findAll('button').find((button) => button.text() === '上传排期识别')!.trigger('click')
    const historyImport = wrapper.findComponent(CustomerOrderHistoryImport)
    expect(historyImport.exists()).toBe(true)
    api.list.mockClear()
    historyImport.vm.$emit('saved')
    await flushPromises()
    expect(api.list).toHaveBeenCalledWith('huaxing', expect.objectContaining({ page: 1 }))
    expect(wrapper.findComponent(CustomerOrderHistoryImport).exists()).toBe(false)
  })

  it('corrects a historical opening with the current revision, then refreshes persisted detail and list', async () => {
    const wrapper = mountLedger()
    await flushPromises()
    const historicalLine = {
      ...line,
      data: { ...line.data, history_migration: { cutoff_date: '2026-09-30', opening_shipped_quantity: '0020', sheet: '已走货', row: 8, section: 'shipped', reason: '历史排期迁入', actor: '业务员', confirmed_at: '2026-10-01' } },
    }
    api.detail.mockResolvedValue({ line: historicalLine, versions: [], dispatches: [], shipments: [], sources: [] })
    await wrapper.get('button.ledger__link').trigger('click')
    await flushPromises()
    const correction = wrapper.get('.ledger__history-correction')
    await correction.get('input').setValue('0015')
    await correction.get('textarea').setValue('核对原排期')
    historyApi.correctOpening.mockResolvedValue(historicalLine)
    await correction.get('button').trigger('click')
    await flushPromises()
    expect(historyApi.correctOpening).toHaveBeenCalledWith('line-1', 'huaxing', {
      expected_revision: 4, opening_shipped_quantity: '0015', reason: '核对原排期',
    })
    expect(api.list).toHaveBeenLastCalledWith('huaxing', expect.objectContaining({ page: 1 }))
    expect(api.detail).toHaveBeenLastCalledWith('line-1', 'huaxing')
  })

  it('ignores an in-flight historical-opening correction after the active factory changes', async () => {
    const wrapper = mountLedger()
    await flushPromises()
    const historicalLine = {
      ...line,
      data: { ...line.data, history_migration: { cutoff_date: '2026-09-30', opening_shipped_quantity: '0020', sheet: '已走货', row: 8, section: 'shipped', reason: '历史排期迁入', actor: '业务员', confirmed_at: '2026-10-01' } },
    }
    api.detail.mockResolvedValue({ line: historicalLine, versions: [], dispatches: [], shipments: [], sources: [] })
    await wrapper.get('button.ledger__link').trigger('click')
    await flushPromises()
    const correction = wrapper.get('.ledger__history-correction')
    await correction.get('input').setValue('0015')
    await correction.get('textarea').setValue('核对原排期')
    let resolveCorrection: ((value: typeof historicalLine) => void) | undefined
    historyApi.correctOpening.mockImplementationOnce(() => new Promise((resolve) => { resolveCorrection = resolve }))
    await correction.get('button').trigger('click')
    await wrapper.setProps({ factoryId: 'huakang-a', factoryName: '华康A厂' })
    resolveCorrection?.(historicalLine)
    await flushPromises()
    expect(wrapper.find('[role="dialog"]').exists()).toBe(false)
    expect(api.list).toHaveBeenLastCalledWith('huakang-a', expect.any(Object))
  })
})

describe('CustomerOrderLedger local trial options', () => {
  beforeEach(() => { vi.clearAllMocks() })
  it('preserves history import by default and closes it when the capability becomes unavailable', async () => {
    historyApi.customers.mockResolvedValue({ items: [] })
    const wrapper = mountLedger()
    await flushPromises()
    await wrapper.findAll('button').find(button => button.text() === '上传排期识别')!.trigger('click')
    await flushPromises()
    expect(wrapper.findComponent(CustomerOrderHistoryImport).exists()).toBe(true)
    await wrapper.setProps({ historyImportEnabled: false })
    expect(wrapper.findComponent(CustomerOrderHistoryImport).exists()).toBe(false)
    expect(wrapper.text()).not.toContain('上传排期识别')
    await wrapper.setProps({ historyImportEnabled: true })
    expect(wrapper.findComponent(CustomerOrderHistoryImport).exists()).toBe(false)
    wrapper.unmount()
  })
  it('shows local delivery boundaries inside the detail only when explicitly enabled', async () => {
    const wrapper = mountLedger()
    await flushPromises()
    await wrapper.get('button.ledger__link').trigger('click')
    await flushPromises()
    expect(wrapper.get('[role="dialog"]').text()).not.toContain('本机试用：发送')
    await wrapper.setProps({ localOnly: true })
    expect(wrapper.get('[role="dialog"]').text()).toContain('发送只写入这台电脑的部门收件记录')
    expect(wrapper.get('[role="dialog"]').text()).not.toContain('反馈此订单的问题')
    wrapper.unmount()
  })
})

it('opens the Justplay workflow from the Huakang B ledger and refreshes after import', async () => {
  const wrapper = mountLedger()
  await wrapper.setProps({ factoryId: 'huakang-b', factoryName: '华康B' })
  await flushPromises()
  await wrapper.findAll('button').find(button => button.text() === '上传排期识别')!.trigger('click')
  expect(wrapper.findComponent(CustomerOrderHistoryImport).exists()).toBe(false)
  const dialog = wrapper.getComponent({ name: 'CartonHuakangBScheduleDialog' })
  expect(dialog.props('origin')).toBe('business')
  expect(dialog.props('readOnly')).toBe(false)
  expect(wrapper.text()).toContain('导出河源统一表')
  api.list.mockClear()
  dialog.vm.$emit('imported', {})
  await flushPromises()
  expect(api.list).toHaveBeenCalledOnce()
  await wrapper.setProps({ factoryId: 'huaxing' })
  await flushPromises()
  expect(wrapper.text()).not.toContain('导出河源统一表')
  wrapper.unmount()
})
