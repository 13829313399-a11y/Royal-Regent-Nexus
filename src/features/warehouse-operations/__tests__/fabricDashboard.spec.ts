import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { reactive } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import Dashboard from '../FabricDashboard.vue'

const api = vi.hoisted(() => ({ lines: vi.fn(), pendingDeliveries: vi.fn(), pendingRequests: vi.fn() }))
const dashboardApi = vi.hoisted(() => ({ summary: vi.fn(), saveBudget: vi.fn() }))
vi.mock('@/api/fabricDashboard', () => ({ fabricDashboardApi: dashboardApi }))
vi.mock('@/api/fabricProcurement', () => ({ fabricProcurementApi: api }))
vi.mock('@/api/materialHandover', () => ({ handoverApi: () => api }))
vi.mock('@/api/warehouseOperations', () => ({ warehouseOperationsApi: api }))
const auth = reactive({ currentUser: { id: 'staff' }, authorizationVersion: 1, can: () => true })
vi.mock('@/stores/auth', () => ({ useAuthStore: () => auth }))
const procurement = () => ({ summary: { outstanding: 75, overdue: 12, due_today: 3, awaiting_date: 6 }, items: [{ id: 'L1', facts: { order_no: 'PO-01', supplier: '供应商甲', material_name: '测试布料', unit: '码' }, tracking: { overdue: true }, overdue_days: 2, warehouse_outstanding_quantity: null }] })
const delivery = () => ({ total: 8, items: [{ id: 'D1', data: { source_no: 'DN-01', counterparty: '供应商甲', document_date: '2026-10-12' }, pending_line_count: 2, processing_status: 'PARTIAL', first_item_name: '布料甲' }], stock_totals: [{ quantity: '0.3', unit: '米' }, { quantity: '15.75', unit: '码' }], limit: 4, offset: 0 })
const request = { id: 'CUT-1', item_name: '蓝布', order_no: 'O-01', task_name: '', remaining: '1.75', unit: '米' }
const summary = () => ({
  month: '2026-12', can_manage_budget: true, budget_ready: true,
  budget: { month: '2026-12', amount: '1000.00', currency: 'CNY', revision: 1 },
  receipts: { priced: [{ currency: 'CNY', amount: '900.00' }, { currency: 'HKD', amount: '120.00' }],
    unpriced: [{ unit: '码', quantity: '7' }], unpriced_count: 1 },
  subcontract: { total: 4, outside: 2, late: 1, waiting: 1, items: [{
    id: 'WW-ORIGINAL', source_no: '委外纸单001', processor: '加工厂甲', process: '贴合',
    due_date: '2026-12-02', outside: true, late: true, waiting: [],
    outstanding: [{ quantity: '20', unit: '码' }], undelivered: [{ quantity: '20', unit: '码' }],
  }] },
})
let wrapper: VueWrapper | undefined
beforeEach(() => {
  vi.resetAllMocks(); auth.currentUser.id = 'staff'; auth.authorizationVersion = 1
  api.lines.mockResolvedValue(procurement()); api.pendingDeliveries.mockResolvedValue(delivery()); api.pendingRequests.mockResolvedValue({ total: 0, items: [] })
  dashboardApi.summary.mockResolvedValue(summary())
})
afterEach(() => { wrapper?.unmount(); wrapper = undefined; vi.restoreAllMocks() })
async function open() {
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/:pathMatch(.*)*', component: { template: '<div />' } }] })
  await router.push('/modules/pmc-warehouse/fabric-warehouse/overview?factory=huakang-c'); await router.isReady()
  wrapper = mount(Dashboard, { global: { plugins: [router] } }); await flushPromises()
  return router
}

describe('fabric daily dashboard', () => {
  it('opens outstanding purchase attribution even without overdue purchase rows, then hides it on return', async () => {
    vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('visible')
    api.lines.mockResolvedValue({ summary: { outstanding: 0 }, items: [] })
    dashboardApi.summary.mockResolvedValueOnce({ ...summary(), pending_purchase_count: 3 })
    await open()
    const chase = wrapper!.get('.chase-panel')
    expect(chase.get('header').text()).toContain('待追货 0 项')
    const link = chase.get('.purchase-reminder')
    expect(link.text()).toContain('已入库，待确认采购单')
    expect(link.text()).toContain('3 笔')
    expect(link.attributes('href')).toBe('/modules/pmc-warehouse/fabric-warehouse/receipts?factory=huakang-c&view=history&purchase_status=PENDING')
    dashboardApi.summary.mockResolvedValueOnce({ ...summary(), pending_purchase_count: 0 })
    window.dispatchEvent(new Event('focus')); await flushPromises()
    expect(chase.find('.purchase-reminder').exists()).toBe(false)
  })
  it('does not show a stale or zero count when the dashboard read fails or permission is absent', async () => {
    dashboardApi.summary.mockResolvedValueOnce({ ...summary(), pending_purchase_count: 2 })
      .mockRejectedValueOnce(new Error('读取失败'))
    await open()
    expect(wrapper!.get('.purchase-reminder').text()).toContain('2 笔')
    await wrapper!.get('button').trigger('click'); await flushPromises()
    const link = wrapper!.get('.purchase-reminder')
    expect(link.text()).toContain('数量未能读取')
    expect(link.text()).not.toMatch(/\d+ 笔/)
    auth.authorizationVersion++
    await flushPromises()
    expect(wrapper!.find('.purchase-reminder').exists()).toBe(false)
  })
  it('uses whole-result counts, separate units and exact existing receiving destinations', async () => {
    await open()
    expect(wrapper!.get('.chase-panel header').text()).toContain('待追货 75 项')
    expect(wrapper!.get('.delivery-panel header').text()).toContain('待入库 8 张')
    expect(wrapper!.get('.dashboard-stock').findAll('strong').map(amount => amount.text())).toEqual(['0.3 米', '15.75 码'])
    expect(wrapper!.get('.dashboard-stock').attributes('href')).toContain('view=stock')
    expect(wrapper!.text()).toContain('数量待核对')
    expect(wrapper!.text()).toContain('部分已入库')
    expect(wrapper!.find('table').exists()).toBe(false)
    const links = wrapper!.findAll('a')
    expect(links.find(row => row.text() === '扫码入库')!.attributes('href')).toBe('/modules/pmc-warehouse/material-handover?factory=huakang-c&tab=scan')
    expect(wrapper!.get('.delivery-panel .warehouse-todo-row').attributes('href')).toContain('deliveries=pending&document=D1')
    expect(links.find(row => row.text() === '逾期 12')!.attributes('href')).toContain('tracking=OVERDUE')
    expect(wrapper!.get('.chase-panel .warehouse-todo-row').attributes('href')).toContain('order_no=PO-01')
    expect(wrapper!.get('.chase-panel .warehouse-todo-row').attributes('href')).toContain('purchase_id=L1')
  })
  it('opens the exact subcontract and reports same-currency budget use with unpriced evidence', async () => {
    await open()
    const outsourced = wrapper!.get('.subcontract-todo')
    expect(outsourced.text()).toContain('未结案 4 张')
    expect(outsourced.text()).toContain('厂欠 20 码')
    expect(outsourced.get('.warehouse-todo-row').attributes('href')).toContain('subcontract_id=WW-ORIGINAL')
    expect(outsourced.get('header a').attributes('href')).toContain('subcontract_scope=open')
    expect(wrapper!.get('[role="progressbar"]').attributes('aria-valuetext')).toContain('90%')
    expect(wrapper!.get('.budget-amounts').text()).toContain('120 HKD')
    expect(wrapper!.get('.budget-amounts').text()).toContain('7 码')
    expect(wrapper!.get('.receipt-budget header a').attributes('href')).toContain('/closing')
  })
  it('retains a budget draft after a failed save and resends the same request', async () => {
    dashboardApi.saveBudget.mockRejectedValueOnce(new Error('连接中断')).mockResolvedValueOnce({ ...summary().budget, amount: '1200.00', revision: 2 })
    await open()
    await wrapper!.get('.receipt-budget button').trigger('click')
    const input = wrapper!.get<HTMLInputElement>('.receipt-budget input')
    await input.setValue('1200')
    const form = wrapper!.get('.budget-form')
    await form.trigger('submit'); await flushPromises()
    expect(input.element.value).toBe('1200')
    expect(form.get('[role="alert"]').text()).toContain('连接中断')
    await form.trigger('submit'); await flushPromises()
    expect(dashboardApi.saveBudget.mock.calls[1]).toEqual(dashboardApi.saveBudget.mock.calls[0])
    expect(wrapper!.text()).toContain('本月预算已保存')
  })
  it('classifies the budget warning at exactly ninety percent in cents', async () => {
    const exact = summary()
    exact.budget.amount = '1000.20'
    exact.receipts.priced[0]!.amount = '900.18'
    dashboardApi.summary.mockResolvedValue(exact)
    await open()
    expect(wrapper!.get('[role="progressbar"]').attributes('aria-valuetext')).toBe('90% · 接近预算')
  })
  it('keeps a failed source unknown while displaying the independently loaded source', async () => {
    api.pendingDeliveries.mockRejectedValue(new Error('连接中断'))
    await open()
    expect(wrapper!.get('[role="alert"]').text()).toContain('未能读取')
    expect(wrapper!.get('.dashboard-stock strong').text()).toBe('—')
    expect(wrapper!.text()).not.toContain('暂无库存')
    expect(wrapper!.text()).toContain('待追货 75 项')
  })
  it('counts open requests with a positive remainder and shows the three latest with exact links', async () => {
    api.pendingRequests.mockResolvedValue({ total: 4, items: [
      { ...request, id: 'CUT-3', order_no: 'O-02', task_name: '裁床第二批' },
      { ...request, id: 'CUT-2', order_no: 'O-02', task_name: '裁床第一批' },
      request,
    ] })
    await open()
    expect(api.pendingRequests).toHaveBeenCalledOnce()
    const panel = wrapper!.findAll('article').find(panel => panel.find('h3').text() === '领料申请')!
    expect(panel.text()).toContain('待发 4 张')
    const rows = panel.findAll('.warehouse-todo-row')
    expect(rows[0]!.get('.warehouse-todo-identity strong').text()).toBe('蓝布')
    expect(rows[0]!.get('.warehouse-todo-quantity').text()).toBe('待发 1.75 米')
    expect(rows.map(row => row.get('.warehouse-todo-identity small:last-child').text())).toEqual(['订单 O-02', '订单 O-02', '订单 O-01'])
    expect(rows.map(row => row.find('.warehouse-todo-subtitle').exists() ? row.get('.warehouse-todo-subtitle').text() : null))
      .toEqual(['裁床第二批', '裁床第一批', null])
    expect(rows[0]!.get('.warehouse-todo-action').text()).toBe('查看申请')
    expect(rows.map(link => new URL(link.attributes('href')!, 'http://localhost').searchParams.get('record')))
      .toEqual(['CUT-3', 'CUT-2', 'CUT-1'])
    expect(panel.get('header a').attributes('href')).toContain('view=pending-issues')
  })
  it('combines ordinary and confirmed handover requests, filters and links the correct original', async () => {
    const paper = { id: 'DOC-45', source: 'HANDOVER', source_no: 'A45', counterparty: '车间一',
      item_name: '蓝布', unit: '码', pending_line_count: 1, remaining: '30.000000' }
    const combined = { total: 4, request_total: 2, handover_total: 2, source: 'ALL', page: 1, pages: 2,
      items: [{ ...request, source: 'REQUEST' }, paper, { ...paper, id: 'MULTI', source_no: '两种物料', pending_line_count: 2, remaining: null, unit: '' }] }
    api.pendingRequests.mockResolvedValueOnce(combined)
    await open()
    const panel = wrapper!.findAll('article').find(panel => panel.find('h3').text() === '领料申请')!
    expect(panel.text()).toContain('待发 4 张')
    const rows = panel.findAll('.warehouse-todo-row')
    expect(rows[0]!.text()).toContain('系统申请')
    expect(rows[0]!.attributes('href')).toContain('view=pending-issues&record=CUT-1')
    expect(rows[1]!.text()).toContain('A45')
    expect(rows[1]!.text()).toContain('待发 30 码')
    expect(rows[1]!.text()).toContain('交接领料单')
    expect(rows[1]!.attributes('href')).toBe('/modules/pmc-warehouse/material-handover?factory=huakang-c&tab=documents&document=DOC-45')
    expect(rows[2]!.get('.warehouse-todo-quantity').text()).toContain('待发 2 项')
    expect(rows[2]!.text()).not.toContain('30 码')
    const click = async (label: string) => {
      await panel.findAll('button').find(button => button.text() === label)!.trigger('click')
      await flushPromises()
    }
    api.pendingRequests.mockResolvedValueOnce({ ...combined, page: 2, items: [{ ...request, source: 'REQUEST', id: 'OTHER' }] })
    await click('下一页')
    expect(api.pendingRequests).toHaveBeenLastCalledWith('ALL', 2)
    expect(panel.get('.warehouse-todo-row').attributes('href')).toContain('record=OTHER')
    api.pendingRequests.mockResolvedValueOnce({ ...combined, pages: 1, source: 'HANDOVER', items: [paper, combined.items[2]] })
    await click('交接领料单 2')
    expect(api.pendingRequests).toHaveBeenLastCalledWith('HANDOVER', 1)
    expect(panel.findAll('.warehouse-todo-row')).toHaveLength(2)
    expect(panel.text()).not.toContain('O-01')
    expect(panel.find('[aria-label="待发领料翻页"]').exists()).toBe(false)
    expect(api.lines).toHaveBeenCalledOnce()
    expect(api.pendingDeliveries).toHaveBeenCalledOnce()
  })
  it('shows a paper-only pending issue and clears it after a failed queue read', async () => {
    api.pendingRequests.mockResolvedValueOnce({ total: 1, request_total: 0, handover_total: 1, source: 'ALL', page: 1, pages: 1,
      items: [{ id: 'P1', source: 'HANDOVER', source_no: 'A45', counterparty: '车间一', item_name: '布', unit: '码',
        pending_line_count: 1, remaining: '45' }] })
    await open()
    const panel = wrapper!.findAll('article').find(panel => panel.find('h3').text() === '领料申请')!
    expect(panel.text()).toContain('待发 1 张')
    expect(panel.text()).toContain('待发 45 码')
    api.pendingRequests.mockRejectedValueOnce(new Error('无法读取待办'))
    await panel.findAll('button').find(button => button.text() === '交接领料单 1')!.trigger('click')
    await flushPromises()
    expect(panel.get('[role="alert"]').text()).toContain('无法读取待办')
    expect(panel.text()).not.toContain('A45')
    expect(panel.text()).not.toContain('待发 0 张')
  })
  it('distinguishes an empty requisition list from a failed refresh', async () => {
    await open()
    const panel = wrapper!.findAll('article').find(panel => panel.find('h3').text() === '领料申请')!
    expect(panel.text()).toContain('待发 0 张')
    expect(panel.text()).toContain('当前没有待发的领料申请')
    api.pendingRequests.mockRejectedValueOnce(new Error('不能查询'))
    await wrapper!.get('button').trigger('click'); await flushPromises()
    expect(panel.get('[role="alert"]').text()).toContain('不能查询')
    expect(panel.text()).not.toContain('待发 0 张')
    expect(wrapper!.text()).toContain('待追货 75 项')
  })
  it('clears private data and ignores old requests after the viewer changes', async () => {
    let finish!: (value: unknown) => void
    api.pendingDeliveries.mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
    api.pendingRequests.mockResolvedValueOnce({ total: 1, items: [request] })
    await open()
    api.lines.mockResolvedValue({ summary: { outstanding: 0 }, items: [] })
    api.pendingDeliveries.mockRejectedValue(new Error('没有查询权限'))
    auth.currentUser.id = 'another'; auth.authorizationVersion++
    await flushPromises(); finish(delivery()); await flushPromises()
    expect(wrapper!.text()).not.toContain('供应商甲')
    expect(wrapper!.text()).not.toContain('15.75')
    expect(wrapper!.findAll('article').find(panel => panel.find('h3').text() === '领料申请')!.text()).not.toContain('O-01')
    expect(wrapper!.get('.dashboard-stock strong').text()).toBe('—')
  })
  it('refreshes on return and removes its refresh listener on unmount', async () => {
    vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('visible')
    await open(); api.pendingDeliveries.mockResolvedValue({ ...delivery(), total: 0, items: [] })
    window.dispatchEvent(new Event('focus')); await flushPromises()
    expect(wrapper!.text()).toContain('当前没有待入库的供应商送货单')
    expect(api.pendingDeliveries).toHaveBeenCalledTimes(2)
    wrapper!.unmount(); wrapper = undefined
    window.dispatchEvent(new Event('focus'))
    expect(api.pendingDeliveries).toHaveBeenCalledTimes(2)
  })
  it('keeps the panel and manual refresh control stable during a delayed background read', async () => {
    vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('visible')
    api.pendingDeliveries.mockRejectedValueOnce(new Error('稍后重试'))
    await open()
    let finish!: (value: unknown) => void
    api.pendingDeliveries.mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
    window.dispatchEvent(new Event('focus')); await flushPromises()
    expect(wrapper!.get('.delivery-panel [role="alert"]').text()).toContain('稍后重试')
    const refreshButton = wrapper!.get<HTMLButtonElement>('header button')
    expect(refreshButton.text()).toBe('刷新')
    expect(refreshButton.element.disabled).toBe(false)
    finish(delivery()); await flushPromises()
    expect(wrapper!.get('.delivery-panel').text()).toContain('待入库 8 张')
  })
  it('keeps loaded counts in place during refresh, but removes them on a failed refresh', async () => {
    await open()
    let fail!: (reason: unknown) => void
    api.pendingDeliveries.mockImplementationOnce(() => new Promise((_, reject) => { fail = reject }))
    await wrapper!.get('button').trigger('click'); await flushPromises()
    expect(wrapper!.text()).toContain('15.75 码')
    expect(wrapper!.text()).not.toContain('正在读取送货进度')
    fail(new Error('没有查询权限')); await flushPromises()
    expect(wrapper!.text()).not.toContain('15.75 码')
    expect(wrapper!.get('.dashboard-stock strong').text()).toBe('—')
  })
})
