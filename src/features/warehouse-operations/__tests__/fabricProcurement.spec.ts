import { pendingFabricImports, pendingFabricMasterSaves } from '../pendingFabricRequests'
import { reactive, ref } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import Workspace from '../FabricProcurementWorkspace.vue'
import { purchaseSearchKey } from '../purchaseSearch'
import type { PurchaseDetail, PurchaseFacts, PurchasePreview } from '@/api/fabricProcurement'

const api = vi.hoisted(() => ({ preview: vi.fn(), apply: vi.fn(), groups: vi.fn(), lines: vi.fn(), detail: vi.fn(), imports: vi.fn(), withdrawalPreview: vi.fn(), withdraw: vi.fn(), reviewChanges: vi.fn() }))
vi.mock('@/api/fabricProcurement', () => ({ fabricProcurementApi: api }))
const session = reactive({ currentUser: { id: 'keeper' }, authorizationVersion: 0 })
vi.mock('@/stores/auth', () => ({ useAuthStore: () => session }))
let wrapper: VueWrapper | undefined
afterEach(() => { wrapper?.unmount(); wrapper = undefined; document.body.innerHTML = ''; vi.restoreAllMocks(); vi.unstubAllGlobals() })
beforeEach(() => { pendingFabricImports.clear(); pendingFabricMasterSaves.clear(); session.currentUser = { id: 'keeper' }; session.authorizationVersion = 0; vi.clearAllMocks(); api.groups.mockResolvedValue({ total: 0, line_total: 0, groups: [] }); api.imports.mockResolvedValue({ items: [], can_import: true }); api.lines.mockResolvedValue({ total: 0, items: [] }) })
const counts = { total: 2, new: 1, updated: 0, unchanged: 0, blocked: 1, warnings: 0, pending: 1, returned: 1 }
const preview = { preview_token: 'a'.repeat(64), revision: 0, counts, sheets: ['未回物料', '已回料'], ignored_sheets: [], filtered_total: 2, offset: 0, limit: 100, items: [] } as PurchasePreview
async function open(mode: 'import' | 'pending' | 'orders' | 'returned' = 'import') {
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/:pathMatch(.*)*', component: { template: '<div />' } }] })
  await router.push('/'); await router.isReady()
  wrapper = mount(Workspace, { props: { mode }, attachTo: document.body, global: { plugins: [router] } })
  await flushPromises()
  if (mode === 'pending') { await button('按采购明细').trigger('click'); await flushPromises() }
  return wrapper
}
async function file() {
  const input = wrapper!.get('input[type=file]')
  Object.defineProperty(input.element, 'files', { value: [new File(['source'], '采购.xlsx', { type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' })], configurable: true })
  await input.trigger('change')
}
function button(text: string) { return wrapper!.findAll('button').find(b => b.text() === text)! }
function dialogButton(text: string) { return [...document.querySelectorAll('button')].find(b => b.textContent?.trim() === text)! }

const purchaseFacts: PurchaseFacts = {
  status: 'PENDING', source_line_id: 'source-1', order_no: 'PO-11', supplier: '供货方',
  production_no: '', plan_no: '', material_code: '', old_material_code: '', material_name: '布料', unit: '米',
  contract_no: '', ordered_quantity: '3', reported_received_quantity: '0', unit_price: null,
  order_date: null, order_date_raw: '', delivery_detail: '', delivery_note_no: '', delivery_note_date: null,
  delivery_note_date_raw: '', reported_receipt_date: null, reported_receipt_date_raw: '',
  supplier_reply: '', supplier_reply_date: null, second_reply: '', second_reply_date: null, note: '', warehouse_note: '',
}
const linkedDetail = {
  id: 'source-1', revision: 1, active: true, evidence: [], warehouse_outstanding_quantity: '3',
  facts: purchaseFacts,
} as PurchaseDetail
async function openLinkedPurchase(returnQuery = '') {
  const router = createRouter({ history: createMemoryHistory(), routes: [{
    path: '/receipts', component: Workspace,
    props: route => ({ mode: 'pending', purchaseId: route.query.purchase_id }),
  }, { path: '/modules/pmc-warehouse/fabric-warehouse/inventory', component: { template: '<div />' } }] })
  await router.push('/receipts?factory=huakang-c&view=pending&purchase_id=source-1' + returnQuery)
  wrapper = mount({ template: '<input aria-label="查找采购明细"><router-view />' }, {
    attachTo: document.body,
    global: { plugins: [router], provide: {
      [purchaseSearchKey as symbol]: { search: ref(''), submitted: ref(0), focus: () => wrapper!.get('input').element.focus() },
    } },
  })
  await flushPromises()
  return router
}

describe('real fabric procurement workspace', () => {
  it('shows the link to the original cutover batch and filters inside the open purchase dialog', async () => {
    api.detail.mockResolvedValueOnce(linkedDetail)
    const router = await openLinkedPurchase('&cutover_from=cutover-1&cutover_page=3&cutover_filter=LINKED')
    const back = document.querySelector<HTMLAnchorElement>('[role="dialog"] a.cutover-return')!
    expect(back.textContent).toContain('返回活账切账')
    expect(router.resolve(back.getAttribute('href')!).query).toEqual({
      factory: 'huakang-c', view: 'cutover', cutover_batch: 'cutover-1', cutover_page: '3', cutover_filter: 'LINKED',
    })
  })

  it.each([404, 403, 503])('identifies and copies the original detail on read failure %s, then clears the target on successful retry', async status => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    vi.stubGlobal('navigator', { clipboard: { writeText } })
    api.detail.mockRejectedValueOnce({ isAxiosError: true, response: { status } })
    const router = await openLinkedPurchase()
    expect(wrapper!.get('[aria-label="原采购明细读取目标"]').text()).toContain('source-1')
    await button('复制完整编号').trigger('click'); await flushPromises()
    expect(writeText).toHaveBeenCalledExactlyOnceWith('source-1')
    expect(api.detail).toHaveBeenCalledTimes(1)
    if (status === 404) {
      await button('返回采购列表').trigger('click'); await flushPromises()
      expect(router.currentRoute.value.query.purchase_id).toBeUndefined()
    } else {
      api.detail.mockResolvedValueOnce(linkedDetail)
      await button('重试原采购明细').trigger('click'); await flushPromises()
      expect(document.querySelector('[role="dialog"]')?.textContent).toContain('PO-11')
    }
    expect(wrapper!.find('[aria-label="原采购明细读取目标"]').exists()).toBe(false)
  })

  it('does not attach old copy feedback to another original detail or account', async () => {
    let finish!: () => void
    const writeText = vi.fn(() => new Promise<void>(ok => { finish = ok }))
    vi.stubGlobal('navigator', { clipboard: { writeText } })
    api.detail.mockRejectedValue({ isAxiosError: true, response: { status: 403 } })
    const router = await openLinkedPurchase()
    await button('复制完整编号').trigger('click')
    await router.push('/receipts?factory=huakang-c&view=pending&purchase_id=source-2'); await flushPromises()
    finish(); await flushPromises()
    const target = () => wrapper!.get('[aria-label="原采购明细读取目标"]')
    expect(target().text()).toContain('source-2')
    expect(target().text()).not.toContain('已复制')
    await button('复制完整编号').trigger('click')
    session.currentUser = { id: 'next-keeper' }; await flushPromises()
    finish(); await flushPromises()
    expect(target().text()).not.toContain('已复制')
    expect(writeText.mock.calls).toEqual([['source-1'], ['source-2']])
  })

  it('only offers import history when the scoped import grant is missing', async () => {
    api.imports.mockResolvedValue({ items: [], can_import: false })
    const view = await open()
    expect(view.text()).toContain('最近导入记录')
    expect(view.text()).toContain('当前账号可查看采购导入历史')
    expect(view.find('.fabric-import-controls').exists()).toBe(false)
    expect(view.find('input[type="file"]').exists()).toBe(false)
    expect(view.text()).not.toContain('读取并核对')
    expect(api.preview).not.toHaveBeenCalled()
  })

  it.each([
    [{ isAxiosError: true, code: 'ERR_NETWORK' }, '读取失败'],
    [{ isAxiosError: true, code: 'ECONNABORTED' }, '读取失败'],
    [{ isAxiosError: true, response: { status: 403 } }, '无读取权限'],
  ])('ends the list loading summary on failure and recovers on original-detail retry (%s)', async (failure, label) => {
    let rejectList!: (error: unknown) => void
    api.lines.mockImplementationOnce(() => new Promise((_resolve, reject) => { rejectList = reject }))
    api.detail.mockRejectedValueOnce(failure).mockResolvedValueOnce(linkedDetail)
    await openLinkedPurchase()
    expect(wrapper!.get('.fabric-list-total').text()).toBe('读取中…')
    rejectList(failure); await flushPromises()
    expect(wrapper!.get('.fabric-list-total').text()).toBe(label)
    expect(wrapper!.text()).not.toContain('正在读取…')
    let finishList!: (value: unknown) => void
    api.lines.mockImplementationOnce(() => new Promise(resolve => { finishList = resolve }))
    await button('重试原采购明细').trigger('click'); await flushPromises()
    expect(wrapper!.get('.fabric-list-total').text()).toBe('读取中…')
    finishList({ total: 1, items: [linkedDetail] }); await flushPromises()
    expect(wrapper!.get('.fabric-list-total').text()).toContain('1 条采购明细')
    expect(api.detail.mock.calls).toEqual([['source-1'], ['source-1']])
  })

  it('keeps a successful zero list distinct from a failed or forbidden linked detail', async () => {
    api.detail.mockRejectedValue({ isAxiosError: true, response: { status: 403 } })
    await openLinkedPurchase()
    expect(wrapper!.get('.fabric-list-total').text()).toContain('0 条采购明细')
    expect(wrapper!.get('.fabric-list-total').text()).not.toContain('无读取权限')
  })

  it('ends the list summary independently while the linked detail is still pending', async () => {
    let finishDetail!: (value: PurchaseDetail) => void
    api.detail.mockImplementationOnce(() => new Promise(resolve => { finishDetail = resolve }))
    api.lines.mockRejectedValueOnce({ isAxiosError: true, code: 'ERR_NETWORK' })
    await openLinkedPurchase()
    expect(wrapper!.get('.fabric-list-total').text()).toBe('读取失败')
    finishDetail(linkedDetail); await flushPromises()
    expect(wrapper!.get('.fabric-list-total').text()).toBe('读取失败')
  })

  it('replaces valid counts with the actual background-read failure state', async () => {
    vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('visible')
    api.detail.mockRejectedValue({ isAxiosError: true, response: { status: 404 } })
    api.lines.mockResolvedValueOnce({ total: 1, items: [linkedDetail] })
    await openLinkedPurchase()
    let rejectRead!: (error: unknown) => void
    api.lines.mockImplementationOnce(() => new Promise((_resolve, reject) => { rejectRead = reject }))
    window.dispatchEvent(new Event('focus')); await flushPromises()
    expect(wrapper!.get('.fabric-list-total').text()).toContain('1 条采购明细')
    rejectRead({ isAxiosError: true, response: { status: 403 } }); await flushPromises()
    expect(wrapper!.get('.fabric-list-total').text()).toBe('无读取权限')
  })

  it('does not let an obsolete list failure replace the current successful summary', async () => {
    let rejectOld!: (error: unknown) => void
    api.lines.mockImplementationOnce(() => new Promise((_resolve, reject) => { rejectOld = reject }))
    api.detail.mockResolvedValue(linkedDetail)
    const router = await openLinkedPurchase()
    await router.push('/receipts?factory=huakang-c&view=pending'); await flushPromises()
    expect(wrapper!.get('.fabric-group-total').text()).toContain('0 个物料组 · 0 条采购明细')
    rejectOld({ isAxiosError: true, response: { status: 403 } }); await flushPromises()
    expect(wrapper!.get('.fabric-group-total').text()).toContain('0 个物料组 · 0 条采购明细')
  })

  it('keeps the current pending rows and paging while an automatic refresh is outstanding', async () => {
    vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('visible')
    const line = { ...linkedDetail, facts: { ...linkedDetail.facts, order_no: 'PO-AUTO' } }
    api.lines.mockResolvedValue({ total: 1, items: [line] })
    const view = await open('pending')
    let finish!: (value: unknown) => void
    api.lines.mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
    const tbody = view.get('tbody')
    const originalRow = tbody.get('tr').element
    window.dispatchEvent(new Event('focus')); await flushPromises()
    expect(view.text()).not.toContain('正在查询采购资料')
    expect(view.text()).toContain('共 1 条')
    expect(tbody.get('tr').element).toBe(originalRow)
    finish({ total: 1, items: [{ ...line, warehouse_outstanding_quantity: '2' }] }); await flushPromises()
    expect(tbody.get('tr').element).toBe(originalRow)
    expect(tbody.get('[data-label="剩余待收"]').text()).toContain('2')
  })

  it('returns focus to purchase search when a deep-linked detail closes', async () => {
    api.detail.mockResolvedValueOnce(linkedDetail)
    await openLinkedPurchase()
    const close = document.querySelector<HTMLButtonElement>('[aria-label="关闭采购来源详情"]')!
    expect(document.activeElement).toBe(close)
    close.click()
    await vi.waitFor(() => {
      expect(document.querySelector('[role="dialog"]')).toBeNull()
      expect(document.activeElement).toBe(wrapper!.get('input').element)
    })
  })

  it('returns to the purchase list on a missing detail and preserves the factory and view', async () => {
    api.detail.mockRejectedValueOnce({ isAxiosError: true, response: { status: 404 } })
    const router = await openLinkedPurchase()
    expect(wrapper!.get('[role="alert"]').text()).toContain('找不到该厂区的原采购明细')
    expect(button('重试原采购明细')).toBeUndefined()
    await button('返回采购列表').trigger('click')
    await flushPromises()
    expect(router.currentRoute.value.query).toEqual({ factory: 'huakang-c', view: 'pending' })
    expect(api.detail).toHaveBeenCalledExactlyOnceWith('source-1')
    expect(wrapper!.find('[role="alert"]').exists()).toBe(false)
    expect(document.activeElement).toBe(wrapper!.get('input').element)
  })

  it('retries the same linked detail when the first detail and list reads lose connection', async () => {
    const offline = { isAxiosError: true, code: 'ERR_NETWORK' }
    api.lines.mockRejectedValueOnce(offline)
    api.detail.mockRejectedValueOnce(offline).mockResolvedValueOnce(linkedDetail)
    await openLinkedPurchase()
    expect(button('返回采购列表')).toBeUndefined()
    expect(wrapper!.findAll('[role="alert"]').map(alert => alert.text())).toEqual([expect.stringContaining('无法打开原采购明细')])
    await button('重试原采购明细').trigger('click')
    await flushPromises()
    expect(api.detail.mock.calls).toEqual([['source-1'], ['source-1']])
    expect(api.lines).toHaveBeenCalledTimes(2)
    expect(document.querySelector('[role="dialog"] h2')?.textContent).toBe('采购来源详情')
    expect(wrapper!.find('[role="alert"]').exists()).toBe(false)
  })

  it('keeps the original target after a read timeout and opens it on retry', async () => {
    api.detail.mockRejectedValueOnce({
      isAxiosError: true, code: 'ECONNABORTED', config: { method: 'get' },
    }).mockResolvedValueOnce(linkedDetail)
    await openLinkedPurchase()
    expect(wrapper!.get('[role="alert"]').text()).toContain('读取超时')
    expect(button('返回采购列表')).toBeUndefined()
    await button('重试原采购明细').trigger('click')
    await flushPromises()
    expect(api.detail.mock.calls).toEqual([['source-1'], ['source-1']])
    expect(document.querySelector('[role="dialog"]')?.textContent).toContain('PO-11')
    expect(wrapper!.find('[role="alert"]').exists()).toBe(false)
  })

  it.each([false, true])('preserves retry focus through consecutive forbidden responses (user moved focus: %s)', async (moved) => {
    const forbidden = { isAxiosError: true, response: { status: 403 } }
    api.detail.mockRejectedValue(forbidden)
    await openLinkedPurchase()
    const search = wrapper!.get('input').element
    for (let attempt = 0; attempt < 2; attempt++) {
      let rejectRead!: (error: unknown) => void
      api.detail.mockImplementationOnce(() => new Promise((_resolve, reject) => { rejectRead = reject }))
      const retry = button('重试原采购明细')
      retry.element.focus()
      await retry.trigger('click')
      expect(retry.attributes('disabled')).toBeDefined()
      retry.element.blur()
      if (moved) search.focus()
      rejectRead(forbidden)
      await flushPromises()
      expect(document.activeElement).toBe(moved ? search : button('重试原采购明细').element)
      window.dispatchEvent(new Event('focus'))
      await flushPromises()
      expect(document.activeElement).toBe(moved ? search : button('重试原采购明细').element)
    }
  })

  it('restores retry focus after an authorization refresh replaces the button', async () => {
    const forbidden = { isAxiosError: true, response: { status: 403 } }
    api.groups.mockRejectedValue(forbidden)
    api.detail.mockRejectedValue(forbidden)
    await openLinkedPurchase()
    let rejectRead!: (error: unknown) => void
    api.detail.mockImplementationOnce(() => new Promise((_resolve, reject) => { rejectRead = reject }))
    const retry = button('重试原采购明细')
    retry.element.focus()
    await retry.trigger('click')
    retry.element.blur()
    session.authorizationVersion++
    await flushPromises()
    rejectRead(forbidden)
    await flushPromises()
    expect(document.activeElement).toBe(button('重试原采购明细').element)
    expect(document.querySelector('[role="dialog"]')).toBeNull()
    expect(wrapper!.findAll('[role="alert"]')).toHaveLength(1)
  })

  it.each(['account', 'source'])('cancels pending retry focus when the %s changes', async (changed) => {
    const forbidden = { isAxiosError: true, response: { status: 403 } }
    api.detail.mockRejectedValue(forbidden)
    const router = await openLinkedPurchase()
    let rejectRead!: (error: unknown) => void
    api.detail.mockImplementationOnce(() => new Promise((_resolve, reject) => { rejectRead = reject }))
    const retry = button('重试原采购明细')
    retry.element.focus()
    await retry.trigger('click')
    retry.element.blur()
    if (changed === 'account') session.currentUser = { id: 'other' }
    else await router.push('/receipts?factory=huakang-c&view=pending&purchase_id=source-2')
    await flushPromises()
    rejectRead(forbidden)
    await flushPromises()
    expect(document.activeElement).toBe(document.body)
  })

  it('discards an in-flight detail when authorization changes and the new read is refused', async () => {
    let finish!: (value: PurchaseDetail) => void
    api.detail.mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
      .mockRejectedValue({ isAxiosError: true, response: { status: 403 } })
    await openLinkedPurchase()
    session.authorizationVersion++
    await flushPromises()
    finish(linkedDetail)
    await flushPromises()
    expect(api.detail.mock.calls).toEqual([['source-1'], ['source-1']])
    expect(document.querySelector('[role="dialog"]')).toBeNull()
    expect(wrapper!.text()).not.toContain('PO-11')
    expect(wrapper!.text()).toContain('当前账号没有此操作的权限')
  })

  async function submitUnknownImport(mounted = false) {
    if (!mounted) await open()
    await file(); api.preview.mockResolvedValue(preview)
    await button('读取并核对').trigger('click'); await flushPromises()
    await button('确认导入可用明细（1）').trigger('click'); await flushPromises()
    const checkbox = document.querySelector<HTMLInputElement>('input[type=checkbox]')!
    checkbox.checked = true; checkbox.dispatchEvent(new Event('change', { bubbles: true })); await flushPromises()
    api.apply.mockRejectedValueOnce(new Error('连接中断'))
    dialogButton('保存采购来源').click(); await flushPromises()
  }
  it('protects business navigation but permits login recovery with the same request after remount', async () => {
    const router = createRouter({ history: createMemoryHistory(), routes: [
      { path: '/import', component: Workspace, props: { mode: 'import' } },
      { path: '/other', component: { template: '<div>other page</div>' } },
      { path: '/login', name: 'login', component: { template: '<div>login page</div>' } },
    ] })
    await router.push('/import'); await router.isReady()
    wrapper = mount({ template: '<router-view />' }, { attachTo: document.body, global: { plugins: [router] } })
    await flushPromises(); await submitUnknownImport(true)
    const original = api.apply.mock.calls[0]!
    dialogButton('返回核对').click(); await flushPromises()
    await router.push('/other'); expect(router.currentRoute.value.path).toBe('/import')
    await router.replace({ name: 'login' }); await flushPromises()
    expect(router.currentRoute.value.name).toBe('login')
    session.currentUser = { id: 'other' }
    await router.push('/import'); await flushPromises()
    expect(button('核对原导入结果')).toBeUndefined()
    session.currentUser = { id: 'keeper' }; await flushPromises()
    api.apply.mockResolvedValueOnce({ id: 'B1', counts, stock_posted: false })
    await button('核对原导入结果').trigger('click'); await flushPromises()
    expect(api.apply.mock.calls[1]).toEqual(original)
    await router.push('/other'); expect(router.currentRoute.value.path).toBe('/other')
  })
  it('locks the original file and scope after an unknown result, even when the confirmation is closed', async () => {
    await submitUnknownImport()
    const original = api.apply.mock.calls[0]!
    dialogButton('返回核对').click(); await flushPromises()
    expect(button('读取并核对').attributes('disabled')).toBeDefined()
    expect(wrapper!.get('input[type=file]').attributes('disabled')).toBeDefined()
    expect(wrapper!.get('[aria-label="采购导入范围"]').attributes('disabled')).toBeDefined()
    const unloading = new Event('beforeunload', { cancelable: true })
    window.dispatchEvent(unloading); expect(unloading.defaultPrevented).toBe(true)
    api.apply.mockResolvedValueOnce({ id: 'B1', counts, stock_posted: false })
    await button('核对原导入结果').trigger('click'); await flushPromises()
    expect(api.apply.mock.calls[1]).toEqual(original)
    expect(api.preview).toHaveBeenCalledOnce()
    expect(wrapper!.get('input[type=file]').attributes('disabled')).toBeUndefined()
  })
  it('reloads history when an in-flight import completes after login and remount', async () => {
    const router = createRouter({ history: createMemoryHistory(), routes: [
      { path: '/import', component: Workspace, props: { mode: 'import' } },
      { path: '/login', name: 'login', component: { template: '<div>login page</div>' } },
    ] })
    await router.push('/import'); await router.isReady()
    wrapper = mount({ template: '<router-view />' }, { attachTo: document.body, global: { plugins: [router] } })
    await flushPromises(); await submitUnknownImport(true)
    dialogButton('返回核对').click(); await flushPromises()
    let finish!: (value: unknown) => void
    api.apply.mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
    await button('核对原导入结果').trigger('click')
    await router.push('/login'); await flushPromises()
    await router.push('/import'); await flushPromises()
    api.imports.mockClear()
    const saved = { id: 'B1', source_name: '已保存采购.xlsx', occurred_at: '2026-10-05T10:00:00+08:00', actor_name: '仓管', counts, scope: 'ALL', stock_posted: false }
    api.imports.mockResolvedValueOnce({ items: [saved], can_import: true })
    finish(saved); await flushPromises()
    expect(api.imports).toHaveBeenCalledOnce()
    expect(wrapper!.text()).toContain('已保存采购.xlsx')
  })
  it('keeps an unknown import bound to its submitting account across authorization changes', async () => {
    await submitUnknownImport()
    const original = api.apply.mock.calls[0]!
    session.currentUser = { id: 'other' }; await flushPromises()
    expect(wrapper!.text()).not.toContain('导入结果尚未确认')
    expect(button('核对原导入结果')).toBeUndefined()
    expect(document.querySelector('[role=dialog]')).toBeNull()
    session.currentUser = { id: 'keeper' }; session.authorizationVersion++; await flushPromises()
    api.apply.mockResolvedValueOnce({ id: 'B1', counts, stock_posted: false })
    await button('核对原导入结果').trigger('click'); await flushPromises()
    expect(api.apply.mock.calls[1]).toEqual(original)
  })
  it('discards a late preview after authorization changes', async () => {
    await open(); await file()
    let finish!: (value: PurchasePreview) => void
    api.preview.mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
    await button('读取并核对').trigger('click')
    session.authorizationVersion++; await flushPromises()
    finish(preview); await flushPromises()
    expect(wrapper!.text()).not.toContain('确认导入可用明细')
    expect(api.apply).not.toHaveBeenCalled()
  })
  it('opens a located order in purchase lines including completed sources, and resets on exit', async () => {
    await open('pending')
    await wrapper!.setProps({ tracking: 'OVERDUE', orderNo: 'PO-12' }); await flushPromises()
    expect(api.lines).toHaveBeenLastCalledWith('ALL', '', 0, undefined, expect.objectContaining({ located_order_no: 'PO-12' }))
    expect(wrapper!.get('[aria-label="采购单定位"]').text()).toContain('PO-12')
    expect(wrapper!.find('[aria-label="采购跟进快捷筛选"]').exists()).toBe(false)
    await wrapper!.setProps({ tracking: 'unknown', orderNo: undefined }); await flushPromises()
    expect(api.lines).toHaveBeenLastCalledWith('PENDING', '', 0, 'OUTSTANDING', expect.objectContaining({ order_no: '' }))
    expect(wrapper!.find('[aria-label="采购跟进快捷筛选"]').exists()).toBe(true)
  })
  it('refreshes pending receipts when returning from another tab and removes its focus listener on leave', async () => {
    vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('visible')
    api.lines.mockResolvedValueOnce({ total: 1, items: [{ id: 'L1', revision: 1,
      facts: { order_no: 'PO1', status: 'PENDING', ordered_quantity: '100', unit: '码' },
      starting_chase_quantity: '100', warehouse_received_quantity: '80', warehouse_outstanding_quantity: '20' }] })
    await open('pending')
    expect(wrapper!.findAll('.fabric-pending-table tbody tr')).toHaveLength(1)
    window.dispatchEvent(new Event('focus')); await flushPromises()
    expect(api.lines).toHaveBeenCalledTimes(2)
    expect(wrapper!.findAll('.fabric-pending-table tbody tr')).toHaveLength(0)
    wrapper!.unmount(); wrapper = undefined
    window.dispatchEvent(new Event('focus')); await flushPromises()
    expect(api.lines).toHaveBeenCalledTimes(2)
    expect(api.apply).not.toHaveBeenCalled()
  })
  it('shows ordered and prior quantities alongside chase remaining without treating history as system stock', async () => {
    api.lines.mockResolvedValue({ total: 1, items: [{ id: 'L1', revision: 1,
      facts: { order_no: 'CGDD014333', status: 'PENDING', ordered_quantity: '65', unit: '码' },
      starting_chase_quantity: '12', prior_received_quantity: '53', warehouse_received_quantity: '0', warehouse_outstanding_quantity: '12' }] })
    await open('pending')
    const row = wrapper!.get('.fabric-pending-table tbody tr')
    expect(row.text()).toContain('订单总量 65')
    expect(row.text()).toContain('此前已回 53')
    expect(row.findAll('td')[6]!.text()).toBe('0')
    expect(row.findAll('td')[7]!.text()).toBe('12')
  })
  it.each([
    { received: '0', remaining: '30' },
    { received: '10', remaining: '20' },
  ])('shows the original cutover quantities with $received received in this system', async ({ received, remaining }) => {
    api.lines.mockResolvedValue({ total: 1, items: [{
      id: 'L1', revision: 1,
      facts: { ...purchaseFacts, ordered_quantity: '30', cutover_ordered: '100', cutover_received: '70', unit: '码' },
      starting_chase_quantity: '30', prior_received_quantity: '0',
      warehouse_received_quantity: received, warehouse_outstanding_quantity: remaining,
    }] })
    const view = await open('pending')
    const row = view.get('.fabric-pending-table tbody tr')
    expect(row.get('[data-label="起始待收"]').text()).toMatch(/^30\s*订单总量 100\s*此前已回 70$/)
    expect(row.get('[data-label="本系统已入库"]').text()).toBe(received)
    expect(row.get('[data-label="剩余待收"]').text()).toBe(remaining)
  })
  it('reuses the original request identity after an unknown network outcome', async () => {
    await open(); await file(); api.preview.mockResolvedValue(preview)
    await button('读取并核对').trigger('click'); await flushPromises()
    await button('确认导入可用明细（1）').trigger('click'); await flushPromises()
    const checkbox = document.querySelector<HTMLInputElement>('input[type=checkbox]')!
    checkbox.checked = true; checkbox.dispatchEvent(new Event('change', { bubbles: true })); await flushPromises()
    api.apply.mockRejectedValueOnce(new Error('连接中断'))
    dialogButton('保存采购来源').click(); await flushPromises()
    const request = api.apply.mock.calls[0]![3]
    api.apply.mockResolvedValueOnce({ id: 'B1', source_name: '采购.xlsx', occurred_at: '2026-10-05T10:00:00+08:00', actor_name: '仓管', counts, scope: 'ALL', stock_posted: false })
    dialogButton('保存采购来源').click(); await flushPromises()
    expect(api.apply.mock.calls[1]![3]).toBe(request)
    expect(wrapper!.text()).toContain('库存未增加')
  })
  it('requires file preview and explicit confirmation; saving never labels procurement as stock', async () => {
    await open()
    expect(button('读取并核对').attributes('disabled')).toBeDefined()
    await file(); api.preview.mockResolvedValue(preview)
    await button('读取并核对').trigger('click'); await flushPromises()
    expect(api.apply).not.toHaveBeenCalled()
    expect(wrapper!.text()).toContain('待核对 1')
    await button('确认导入可用明细（1）').trigger('click'); await flushPromises()
    expect(dialogButton('保存采购来源').disabled).toBe(true)
    const checkbox = document.querySelector<HTMLInputElement>('input[type=checkbox]')!
    checkbox.checked = true; checkbox.dispatchEvent(new Event('change', { bubbles: true })); await flushPromises()
    api.apply.mockResolvedValue({ id: 'B1', source_name: '采购.xlsx', occurred_at: '2026-10-05T10:00:00+08:00', actor_name: '仓管', counts, scope: 'ALL', stock_posted: false })
    dialogButton('保存采购来源').click(); await flushPromises()
    expect(api.apply).toHaveBeenCalledOnce()
    expect(api.apply.mock.calls[0]![2]).toBe(preview.preview_token)
    expect(wrapper!.text()).toContain('库存未增加')
  })
  it('invalidates old previews after changing scope or replacing the file', async () => {
    await open(); await file(); api.preview.mockResolvedValue(preview)
    await button('读取并核对').trigger('click'); await flushPromises()
    await wrapper!.get('select[aria-label="采购导入范围"]').setValue('RETURNED')
    expect(wrapper!.get('.import-scope-note').text()).toContain('仅作历史参考')
    expect(wrapper!.text()).not.toContain('确认导入可用明细')
    expect(api.apply).not.toHaveBeenCalled()
    await button('读取并核对').trigger('click'); await flushPromises()
    expect(api.preview.mock.calls.at(-1)![1]).toBe('RETURNED')
    await file(); expect(wrapper!.text()).not.toContain('确认导入可用明细')
  })
  it('ignores late responses when changing the workspace and clears protected data on a denied query', async () => {
    let resolve!: (v: PurchasePreview) => void
    api.preview.mockImplementation(() => new Promise(r => { resolve = r }))
    await open(); await file(); await button('读取并核对').trigger('click')
    await wrapper!.setProps({ mode: 'pending' }); await flushPromises(); await button('按采购明细').trigger('click'); await flushPromises()
    resolve(preview); await flushPromises()
    expect(wrapper!.text()).not.toContain('确认导入可用明细')
    expect(api.lines).toHaveBeenLastCalledWith('PENDING', '', 0, 'OUTSTANDING', expect.any(Object))
    api.lines.mockRejectedValue({ isAxiosError: true, response: { status: 403, data: { detail: '无查看权限' } } })
    await wrapper!.get('input[type=search]').setValue('000123'); await wrapper!.get('form').trigger('submit'); await flushPromises()
    expect(wrapper!.get('[role=alert]').text()).toContain('无查看权限')
    expect(wrapper!.findAll('tbody tr')).toHaveLength(0)
    expect(wrapper!.text()).not.toContain('共 0 条')
  })
  it('defaults to outstanding sources and can separately query reported arrivals and unread changes', async () => {
    api.lines.mockResolvedValue({ total: 0, items: [], summary: { outstanding: 3, not_arrived: 2, partial: 1, arrival_review: 2, changed: 1 } })
    await open('pending')
    expect(api.lines).toHaveBeenLastCalledWith('PENDING', '', 0, 'OUTSTANDING', expect.any(Object))
    await button('采购报到货 · 待核对 2').trigger('click'); await flushPromises()
    expect(api.lines).toHaveBeenLastCalledWith('PENDING', '', 0, 'ARRIVAL_REVIEW', expect.any(Object))
    expect(wrapper!.text()).toContain('不代表仓库已确认')
    const more = button('更多筛选')
    const extra = wrapper!.get('select[aria-label="待收料跟进范围"]')
    expect(extra.isVisible()).toBe(false)
    await more.trigger('click')
    expect(extra.isVisible()).toBe(true)
    await extra.setValue('NOT_ARRIVED'); await flushPromises()
    expect(api.lines).toHaveBeenLastCalledWith('PENDING', '', 0, 'NOT_ARRIVED', expect.any(Object))
    await extra.setValue('CHANGED'); await flushPromises()
    expect(api.lines).toHaveBeenLastCalledWith('PENDING', '', 0, 'CHANGED', expect.any(Object))
    const advanced = wrapper!.get('[aria-label="更多采购筛选"]')
    expect(advanced.findAll('select')).toHaveLength(9)
    expect(advanced.findAll('button').map(button => button.attributes('aria-label'))).toEqual(['选择供应商复期范围'])
    await advanced.get('[aria-label="物料来源"]').setValue('LOCAL'); await flushPromises()
    await advanced.get('[aria-label="采购用途"]').setValue('INDONESIA'); await flushPromises()
    expect(api.lines).toHaveBeenLastCalledWith('PENDING', '', 0, 'CHANGED', expect.objectContaining({ source_type: 'LOCAL', usage: 'INDONESIA' }))
    expect(api.apply).not.toHaveBeenCalled()
  })
  it('uses tracking scope by default and explicitly excludes unrelated returned history', async () => {
    await open(); await file(); api.preview.mockResolvedValue({ ...preview, excluded_history: 42500 })
    await button('读取并核对').trigger('click'); await flushPromises()
    expect(api.preview).toHaveBeenLastCalledWith(expect.any(File), 'TRACKING', 0, 'ALL')
    expect(wrapper!.text()).toContain('已排除 42500 条未关联的已回历史')
  })
  it('previews withdrawal impact and requires reason plus confirmation before rolling back', async () => {
    const batch = { id: 'B1', source_name: '采购.xlsx', occurred_at: '2026-10-05T10:00:00+08:00', actor_name: '仓管', counts, scope: 'TRACKING', can_withdraw: true }
    api.imports.mockResolvedValue({ items: [batch], can_import: true }); api.withdrawalPreview.mockResolvedValue({ id: 'B1', source_name: '采购.xlsx', remove_count: 913, restore_count: 2, preview_token: 'w'.repeat(64) })
    await open(); await button('撤销导入').trigger('click'); await flushPromises()
    expect(document.body.textContent).toContain('移出新增来源 913 条；恢复原有来源 2 条')
    expect(api.withdraw).not.toHaveBeenCalled()
    expect(dialogButton('确认撤销导入').disabled).toBe(true)
    const reason = document.querySelector<HTMLInputElement>('[aria-label="撤销导入原因"]')!
    reason.value = '导错文件'; reason.dispatchEvent(new Event('input', { bubbles: true })); await flushPromises()
    expect(dialogButton('确认撤销导入').disabled).toBe(true)
    const checkbox = document.querySelector<HTMLInputElement>('input[type=checkbox]')!
    checkbox.checked = true; checkbox.dispatchEvent(new Event('change', { bubbles: true })); await flushPromises()
    api.withdraw.mockResolvedValue({}); api.imports.mockResolvedValue({ items: [{ ...batch, can_withdraw: false, withdrawal: { actor_name: '仓管', occurred_at: batch.occurred_at, reason: '导错文件' } }], can_import: true })
    dialogButton('确认撤销导入').click(); await flushPromises()
    expect(api.withdraw).toHaveBeenCalledWith('B1', 'w'.repeat(64), '导错文件')
    expect(wrapper!.text()).toContain('已撤销本次导入')
    expect(wrapper!.text()).toContain('导错文件')
    expect(button('撤销导入')).toBeUndefined()
  })
  it('can reach older import batches after the latest twenty are withdrawn', async () => {
    const batch = { source_name: '采购.xlsx', occurred_at: '2026-10-05T10:00:00+08:00', actor_name: '仓管', counts, scope: 'TRACKING', withdrawal: { actor_name: '仓管', occurred_at: '2026-10-05T10:00:00+08:00', reason: '导错文件' } }
    api.imports.mockResolvedValue({ items: Array.from({ length: 20 }, (_, index) => ({ ...batch, id: String(index) })), can_import: true })
    await open(); api.imports.mockResolvedValue({ items: [{ ...batch, id: 'old', withdrawal: undefined, can_withdraw: true }], can_import: true })
    await button('较早记录').trigger('click'); await flushPromises()
    expect(api.imports).toHaveBeenLastCalledWith(20)
    expect(button('撤销导入').exists()).toBe(true)
  })
  it('marking changes read uses the displayed revision and never calls receiving or import', async () => {
    api.lines.mockResolvedValue({ total: 1, items: [{ id: 'L1', revision: 3, facts: { order_no: 'CGDD1', status: 'RETURNED', ordered_quantity: '100', reported_received_quantity: '100' }, unreviewed_changes: 1, tracking: { arrival_review: true } }] })
    api.detail.mockResolvedValue({ id: 'L1', revision: 3, facts: {}, evidence: [], can_review: true, unreviewed_changes: 1, tracking: { arrival_review: true } })
    await open('pending'); await button('采购详情').trigger('click'); await flushPromises()
    api.reviewChanges.mockResolvedValue({ reviewed: 1, stock_posted: false })
    const history = document.querySelector<HTMLDetailsElement>('details:has(summary .purchase-detail-unread)')!
    expect(history.open).toBe(false)
    history.open = true
    dialogButton('将变更标记已读（不确认收料）').click(); await flushPromises()
    expect(api.reviewChanges).toHaveBeenCalledWith('L1', 3)
    expect(wrapper!.text()).toContain('采购报到货待核对事项继续保留')
    expect(api.apply).not.toHaveBeenCalled()
  })

  it('keeps routine purchase details compact and puts original shortage correction with its evidence', async () => {
    const detail = {
      id: 'L1', revision: 2, active: true, can_review: true, evidence: [], receipt_count: 1,
      starting_chase_quantity: '37', warehouse_received_quantity: '10', warehouse_outstanding_quantity: '27',
      promise_text: '下周交货', facts: { ...purchaseFacts, order_no: 'CGDD1', supplier: '供货方', material_code: '000123', material_name: '白色布', unit: '码' },
    } as PurchaseDetail
    api.lines.mockResolvedValue({ total: 1, items: [detail] })
    api.detail.mockResolvedValue(detail)
    await open('pending')
    const list = wrapper!.get('[aria-label="采购来源列表"]')
    expect(list.findAll('thead th').at(-1)?.text()).toBe('操作')
    expect(list.findAll('tbody a').some(link => link.text() === '入库记录')).toBe(false)
    await button('采购详情').trigger('click'); await flushPromises()

    const dialog = document.querySelector<HTMLElement>('[role="dialog"]')!
    const receiptLink = [...dialog.querySelectorAll<HTMLAnchorElement>('a')].find(link => link.textContent?.trim() === '查看入库记录')
    expect(receiptLink?.getAttribute('href')).toContain('purchase_id=L1')
    expect(dialog.querySelector('[aria-label="待收概览"]')?.textContent).toContain('27 码')
    expect(dialog.querySelector('[aria-label="待收概览"]')?.textContent).toContain('下周交货')
    expect(dialog.querySelector('.purchase-detail-review')).toBeNull()
    expect([...dialog.querySelectorAll<HTMLDetailsElement>('details')].every(section => !section.open)).toBe(true)
    expect(dialogButton('更正原欠数量').closest('details')?.querySelector('summary')?.textContent).toBe('待收计算依据')
    session.currentUser = { id: 'keeper' }
    await flushPromises()
    expect(document.querySelector('[role="dialog"]')).toBe(dialog)
    session.authorizationVersion++
    await flushPromises()
    expect(document.querySelector('[role="dialog"]')).toBeNull()
  })

  it.each([
    { receipt_identity_review_required: false, can_review: true, showConfirmation: true },
    { receipt_identity_review_required: true, can_review: true, showConfirmation: false },
    { receipt_identity_review_required: false, can_review: false, showConfirmation: false },
  ])('shows the applicable purchase exception and keeps confirmation permission-scoped (%j)', async (scenario) => {
    const detail = {
      id: 'L1', revision: 2, active: true, evidence: [], warehouse_received_quantity: '10',
      warehouse_outstanding_quantity: null, receipt_quantity_review_required: true,
      receipt_identity_review_required: scenario.receipt_identity_review_required, can_review: scenario.can_review,
      facts: { ...purchaseFacts, order_no: 'CGDD1', supplier: '供货方', material_name: '白色布', unit: '码' },
    } as PurchaseDetail
    api.lines.mockResolvedValue({ total: 1, items: [detail] })
    api.detail.mockResolvedValue(detail)
    await open('pending'); await button('采购详情').trigger('click'); await flushPromises()

    expect(document.querySelector('[aria-label="待收概览"] dl dd')?.textContent?.trim()).toBe('待核对')
    expect(document.querySelector('.purchase-detail-review')?.textContent).toContain(scenario.receipt_identity_review_required ? '采购来源待核对' : '待收数量需核对')
    expect(Boolean(dialogButton('确认原欠数量'))).toBe(scenario.showConfirmation)
    if (scenario.showConfirmation) {
      dialogButton('确认原欠数量').click(); await flushPromises()
      expect(document.querySelector('[role="dialog"] h2')?.textContent).toBe('确认原欠数量')
      dialogButton('返回采购详情').click(); await flushPromises()
      expect(document.querySelector('[role="dialog"] h2')?.textContent).toBe('采购来源详情')
    }
  })
})
