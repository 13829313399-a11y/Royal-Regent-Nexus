vi.mock('../workspaceApi',()=>import('./workspaceFixtures'))
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mount, flushPromises, type VueWrapper } from '@vue/test-utils'
import { createRouter, createMemoryHistory, RouterView, type Router } from 'vue-router'
import { createPinia } from 'pinia'
import { orderHandling } from '../orderHandling'
import { recommendBom, orderSets } from '../bomRecommendation'
import { cuttingOperationsRoutes } from '../routes'
import { cuttingApi, type MasterRecord } from '../api'
import { ordersApi, type CuttingOrder } from '../ordersApi'
import { directApi } from '../directRequests'
import { materialApi } from '../materialsApi'
vi.mock('../materialsApi',()=>({materialApi:{planSupply:vi.fn(),read:vi.fn(),catalog:vi.fn(),post:vi.fn(),recover:vi.fn()}}))

vi.mock('@/components/layout/AccountMenu.vue', () => ({ default: { template: '<span />' } }))
vi.mock('../api', async original => ({ ...await original<typeof import('../api')>(), cuttingApi: { access: vi.fn(), list: vi.fn(), versions: vi.fn() } }))
vi.mock('../ordersApi', () => ({ ordersApi: { list: vi.fn(), read: vi.fn(), command: vi.fn(), history: vi.fn(), recover: vi.fn(), purchaseCandidates: vi.fn(), purchaseProgress: vi.fn() } }))
const path = '/modules/production/cutting/planning?factory=huakang-c'
const row: CuttingOrder = { line_id: 'line-1', dispatch_id: 'dispatch-1', source_version: 1, needs_receipt: true, received_at: '', current: null,
  snapshot: { customer_name: '合成洋行', reference_no: 'ORDER-001', product_no: 'P001', quantity: '100', status: 'active' } }
const received: CuttingOrder = { ...row, needs_receipt: false, current: { version: 1, actor_id: 'receiver', created_at: '2026-10-09T00:00:00Z', reason: '接单',
  data: { order: row.snapshot, dispatch_id: row.dispatch_id, bom: null, requisition: null, batches: [], purchase_reconciliation_required: false } } }
const bom: MasterRecord = { id: 'bom-1', factory_id: 'huakang-c', kind: 'bom', code: 'B001', status: 'published', version: 2, actor_id: 'engineer', created_at: '2026-10-09T00:00:00Z', reason: '发布',
  data: { name: '配套BOM', item_no: 'P001', style: 'A', color: '蓝', source_reference: '工程', parts: [], requirements: [] } }
const page = <T,>(data: T[]) => ({ data, total: data.length, page: 1, page_size: 50 })
let wrapper: VueWrapper, router: Router
function button(text: string) {
  const b = wrapper.findAll('button').find(b => b.text() === text)
  if (!b) throw new Error(`Missing button: ${text}`)
  return b
}
async function open(record = row, permissions = ['read', 'order_receive', 'bom_write', 'requisition_submit', 'eta_write', 'requisition_reconcile'], attach = false, canLinkPurchase = false) {
  vi.mocked(cuttingApi.access).mockResolvedValue({ enabled: true, schema_ready: true, orders_schema_ready: true, permissions, can_link_purchase: canLinkPurchase, can_read_purchase: canLinkPurchase })
  vi.mocked(ordersApi.list).mockResolvedValue(page([record]))
  vi.mocked(ordersApi.read).mockResolvedValue(record)
  router = createRouter({ history: createMemoryHistory(), routes: [...cuttingOperationsRoutes, { path: '/modules/production', component: { template: '<div>生产部</div>' } }] })
  await router.push(path); await router.isReady()
  wrapper = mount(RouterView, { global: { plugins: [router, createPinia()] }, ...(attach ? { attachTo: document.body } : {}) }); await flushPromises()
  await wrapper.get('.order-detail-link').trigger('click')
}
async function receiptForm() {
  await button('签收订单版本').trigger('click')
  await wrapper.get('form.order-form textarea').setValue('核对来源订单签收')
}
beforeEach(() => { vi.resetAllMocks(); vi.mocked(materialApi.read).mockResolvedValue({revision:0,requests:[]}); vi.spyOn(window, 'confirm').mockReturnValue(false) })
afterEach(() => { wrapper?.unmount(); vi.restoreAllMocks() })

describe('cutting order workflow and save protection', () => {
  it('keeps the ledger focused on order fields and hides unknown style metadata', async () => {
    await open({ ...received, snapshot: { ...received.snapshot, product_name_zh: '普通款小熊', style_category: '未分类' } })
    const ledger = wrapper.get('.order-ledger-table')
    expect(ledger.findAll('th').map(th => th.text())).toEqual(['客户', '订单号', '货号', '货名', '订单数量', '办理状态', '操作'])
    expect(ledger.findAll('tbody td')).toHaveLength(7)
    expect(ledger.text()).toContain('普通款小熊')
    expect(wrapper.text()).not.toContain('款式分类')
    expect(wrapper.text()).not.toContain('未分类')
  })
  it('shows an explicit category only in details and uses the historical snapshot for prior versions', async () => {
    await open({ ...received, snapshot: { ...received.snapshot, style_category: '稀有款' } })
    expect(wrapper.get('.order-ledger-table').text()).not.toContain('稀有款')
    expect(wrapper.text()).toContain('款式分类：稀有款')
    const revision = structuredClone(received.current!)
    revision.data.order.style_category = '普通款'
    vi.mocked(ordersApi.history).mockResolvedValue(page([revision]))
    await button('查看历史版本').trigger('click'); await flushPromises()
    expect(wrapper.get('details').text()).toContain('款式分类：普通款')
    expect(wrapper.get('details').text()).not.toContain('稀有款')
  })
  it('moves focus to the selected order for BOM association on every view without writing', async () => {
    await open(received, undefined, true)
    await flushPromises()
    expect(document.activeElement?.textContent).toContain('ORDER-001 · P001')
    expect(button('工程关联 BOM').element.closest('section')?.contains(document.activeElement)).toBe(true)
    const view = wrapper.get('.order-detail-link')
    ;(view.element as HTMLButtonElement).focus()
    await view.trigger('click')
    await flushPromises()
    expect(document.activeElement?.textContent).toContain('ORDER-001 · P001')
    expect(ordersApi.command).not.toHaveBeenCalled()
  })
  it.each([false,true])('shows the next action after task-only publication from either source (direct=%s)',async direct=>{
    const record:CuttingOrder={...received,workflow_status:'awaiting_submission',snapshot:{...received.snapshot,...(direct?{intake_kind:'cutting-schedule-v1'}:{})},current:{...received.current!,data:{...received.current!.data,bom,planning:{published:{publication_kind:'task_only',version:2,tasks:[],allocated_sets:50,unallocated_sets:0,actor_id:'synthetic',created_at:'2026-11-03',reason:'测试领料任务'}}}}}
    await open(record)
    expect(wrapper.get('.order-ledger-table tbody').text()).toContain('领料任务已发布')
    expect(wrapper.get('.order-ledger-table tbody').text()).toContain('核对进度后申请领料')
  })
  it.each(['awaiting_receipt','cancelled','reconciliation'] as const)('does not hide %s behind intake progress',async workflow=>{
    const record:CuttingOrder={...received,workflow_status:workflow,needs_receipt:workflow==='awaiting_receipt',snapshot:{...received.snapshot,intake_kind:'cutting-schedule-v1',status:workflow==='cancelled'?'cancelled':'active'},current:{...received.current!,data:{...received.current!.data,bom,purchase_reconciliation_required:workflow==='reconciliation',planning:{published:{publication_kind:'task_only',version:2,tasks:[],allocated_sets:50,unallocated_sets:0,actor_id:'synthetic',created_at:'2026-11-03',reason:'测试领料任务'}}}}}
    await open(record)
    const table=wrapper.find('.order-ledger-table tbody').text()
    expect(table).toContain({awaiting_receipt:'待签收新版本',cancelled:'已取消',reconciliation:'旧需求待采购核对'}[workflow])
    expect(table).not.toContain('领料任务已发布')
  })
  it.each([401,403])('keeps an authorization failure explicit and rechecks before retrying (%s)',async status=>{
    await open()
    vi.mocked(ordersApi.list).mockRejectedValueOnce({response:{status,data:{detail:'验收授权边界'}}})
    await router.push(`/modules/production/cutting/planning?factory=huakang-c&auth_case=${status}`);await flushPromises()
    expect(wrapper.text()).toContain(status===401?'登录已失效':'当前账号无权读取裁床订单')
    expect(wrapper.text()).not.toContain('建设中')
    const count=vi.mocked(cuttingApi.access).mock.calls.length
    vi.mocked(ordersApi.list).mockResolvedValue(page([row]))
    await button('重新核验权限').trigger('click');await flushPromises()
    expect(vi.mocked(cuttingApi.access).mock.calls.length).toBeGreaterThan(count)
    expect(wrapper.text()).toContain('ORDER-001')
  })
  it.each(['planning','materials'])('recovers %s from a transient child access read failure without construction text',async workspace=>{
    await open()
    vi.mocked(cuttingApi.access).mockResolvedValue({enabled:true,schema_ready:true,orders_schema_ready:true,permissions:['read']})
    vi.mocked(ordersApi.list).mockRejectedValueOnce(new Error('offline'))
    await router.push(`/modules/production/cutting/${workspace}?factory=huakang-c&retry_case=1`);await flushPromises()
    expect(wrapper.text()).toContain('订单读取失败')
    expect(wrapper.text()).not.toContain('建设中')
    expect(wrapper.text()).not.toContain('尚不能录入、保存或结算')
    vi.mocked(ordersApi.list).mockResolvedValue(page([row]))
    await button('重新读取订单').trigger('click');await flushPromises()
    expect(wrapper.text()).toContain('ORDER-001')
    expect(wrapper.text()).not.toContain('订单读取失败')
  })
  it('uses applied filters for ledger paging and metrics until the next explicit search',async()=>{
    await open()
    vi.mocked(ordersApi.list).mockResolvedValue({data:[row],total:51,page:1,page_size:50})
    await wrapper.get('form.order-toolbar').trigger('submit');await flushPromises()
    await wrapper.get('input[maxlength="80"]').setValue('NEW')
    await wrapper.get('[aria-label="办理状态筛选"]').setValue('pending_confirmation')
    await button('下一页').trigger('click');await flushPromises()
    expect(ordersApi.list).toHaveBeenLastCalledWith(2,'','','')
    await wrapper.get('form.order-toolbar').trigger('submit');await flushPromises()
    expect(ordersApi.list).toHaveBeenLastCalledWith(1,'NEW','pending_confirmation','')
  })

  it.each([false, true])('opens material operations only in the materials workspace (request permission: %s)', async permitted => {
    await open(received, ['read', ...(permitted ? ['material_request'] : [])])
    await router.push({ path: '/modules/production/cutting/planning', query: { factory: 'huakang-c', line_id: received.line_id, month: '2026-10' } })
    await flushPromises()
    expect(materialApi.read).not.toHaveBeenCalled()
    expect(wrapper.text()).not.toContain('领料申请与布料仓回传')
    const link = wrapper.findAll('a').find(a => a.text() === '前往物料库存办理领料')!
    expect(link.attributes('href')).toContain('line_id=line-1')
    expect(link.attributes('href')).toContain('month=2026-10')
    await link.trigger('click'); await flushPromises()
    expect(router.currentRoute.value.path).toBe('/modules/production/cutting/materials')
    expect(ordersApi.read).toHaveBeenLastCalledWith(received.line_id)
    expect(materialApi.read).toHaveBeenCalledWith(received.line_id)
    expect(wrapper.text()).toContain('领料申请与布料仓回传')
    expect(wrapper.findAll('button').some(b => b.text() === '汇总并申请领料')).toBe(permitted)
    expect(wrapper.text()).not.toContain('前往物料库存办理领料')
  })
  it('focuses the selected material details and returns to the same checked order',async()=>{
    const order={...received,current:{...received.current!,data:{...received.current!.data,bom}}}
    await open(order,['read','material_request'],true)
    await router.push('/modules/production/cutting/materials?factory=huakang-c&line_id=line-1')
    await flushPromises()
    const selection='input[name="selected_orders"]'
    await wrapper.get(selection).setValue(true)
    const view=wrapper.get('.order-detail-link')
    await view.trigger('click');await flushPromises()
    expect(document.activeElement?.textContent).toContain('领料申请与布料仓回传')
    await button('返回订单列表').trigger('click');await flushPromises()
    expect(document.activeElement).toBe(view.element)
    expect(wrapper.get(selection).element).toHaveProperty('checked',true)
  })
  it('keeps an unsaved planning-page form when the material jump is cancelled', async () => {
    await open()
    await receiptForm()
    const link = wrapper.findAll('a').find(a => a.text() === '前往物料库存办理领料')!
    await link.trigger('click'); await flushPromises()
    expect(window.confirm).toHaveBeenCalled()
    expect(router.currentRoute.value.path).toBe('/modules/production/cutting/planning')
    expect((wrapper.get('form.order-form textarea').element as HTMLTextAreaElement).value).toBe('核对来源订单签收')
    expect(materialApi.read).not.toHaveBeenCalled()
    vi.mocked(window.confirm).mockReturnValue(true)
    await link.trigger('click'); await flushPromises()
    expect(router.currentRoute.value.path).toBe('/modules/production/cutting/materials')
    expect(ordersApi.read).toHaveBeenLastCalledWith(row.line_id)
  })
  it('sends planning state filters to the server', async () => {
    await open()
    await wrapper.get('[aria-label="排期状态筛选"]').setValue('review')
    await wrapper.get('form.order-toolbar').trigger('submit');await flushPromises()
    expect(ordersApi.list).toHaveBeenLastCalledWith(1,'','','review')
  })
  it('receives explicit source version and shows the new state', async () => {
    await open(); await receiptForm()
    vi.mocked(ordersApi.command).mockResolvedValue(received)
    await wrapper.get('form.order-form').trigger('submit'); await flushPromises()
    expect(ordersApi.command).toHaveBeenCalledWith('line-1', 'receive', expect.objectContaining({ factory_id: 'huakang-c', expected_version: 0, dispatch_id: 'dispatch-1' }))
    expect(wrapper.text()).toContain('待关联 BOM')
    expect(wrapper.text()).toContain('已保存，版本及操作依据已留存')
  })
  it('retains dirty reason when leaving or cancelling is declined', async () => {
    await open(); await receiptForm()
    await button('取消编辑').trigger('click')
    expect(wrapper.get('form.order-form textarea').element).toHaveProperty('value', '核对来源订单签收')
    await router.push('/modules/production?factory=huakang-c')
    expect(router.currentRoute.value.fullPath).toBe(path)
    const event = new Event('beforeunload', { cancelable: true }); window.dispatchEvent(event)
    expect(event.defaultPrevented).toBe(true)
    vi.mocked(window.confirm).mockReturnValue(true)
    await button('取消编辑').trigger('click')
    expect(wrapper.find('form.order-form').exists()).toBe(false)
  })
  it.each([401, 403, 409])('preserves an uncertain command through a subsequent %s and retries unchanged', async status => {
    await open(); await receiptForm()
    vi.mocked(ordersApi.command).mockRejectedValueOnce(new Error('timeout'))
      .mockRejectedValueOnce({ response: { status, data: { detail: '重试被拒绝' } } }).mockResolvedValueOnce(received)
    await wrapper.get('form.order-form').trigger('submit'); await flushPromises()
    const original = vi.mocked(ordersApi.command).mock.calls[0]
    await router.push('/modules/production?factory=huakang-c'); expect(router.currentRoute.value.fullPath).toBe(path)
    await button('重试原操作').trigger('click'); await flushPromises()
    expect(button('重试原操作').exists()).toBe(true)
    await button('重试原操作').trigger('click'); await flushPromises()
    expect(vi.mocked(ordersApi.command).mock.calls[2]).toEqual(original)
    expect(wrapper.text()).toContain('已保存')
  })
  it('can retry after a definitive first 401 without losing the hidden draft', async () => {
    await open(); await receiptForm()
    vi.mocked(ordersApi.command).mockRejectedValueOnce({ response: { status: 401 } }).mockResolvedValueOnce(received)
    await wrapper.get('form.order-form').trigger('submit'); await flushPromises()
    expect(wrapper.find('form.order-form').exists()).toBe(false)
    expect(wrapper.get('a[href="/login"]').attributes('target')).toBe('_blank')
    await button('重试原操作').trigger('click'); await flushPromises()
    expect(vi.mocked(ordersApi.command).mock.calls[1]).toEqual(vi.mocked(ordersApi.command).mock.calls[0])
    expect(wrapper.text()).toContain('ORDER-001')
  })
  it('does not expose actions to read-only users', async () => {
    await open(row, ['read'])
    expect(wrapper.findAll('button').some(b => b.text() === '签收订单版本')).toBe(false)
  })
  it.each([409, 422])('restores the draft after first 401 then a definitive %s on retry', async status => {
    await open(); await receiptForm()
    vi.mocked(ordersApi.command).mockRejectedValueOnce({ response: { status: 401 } }).mockRejectedValueOnce({ response: { status } })
    await wrapper.get('form.order-form').trigger('submit'); await flushPromises()
    await button('重试原操作').trigger('click'); await flushPromises()
    expect(wrapper.get('form.order-form textarea').element).toHaveProperty('value', '核对来源订单签收')
    expect(wrapper.find('a[href="/login"]').exists()).toBe(false)
    expect(wrapper.findAll('button').some(b => b.text() === '重试原操作')).toBe(false)
    vi.mocked(window.confirm).mockReturnValue(true)
    await button('取消编辑').trigger('click')
    expect(wrapper.find('form.order-form').exists()).toBe(false)
  })
  it('recommends a single Kingdee variant without binding before engineering confirmation', async () => {
    const order = { ...row.snapshot, product_no: '92167-4', product_name_zh: '92167-4绿色蝾螈' }
    const variant = { ...bom, code: 'KD-04-08-02892', data: { ...bom.data, item_no: '92167', name: order.product_name_zh + '（手工）' } }
    const other = { ...variant, id: 'wrong', data: { ...variant.data, name: '92167-40绿色蝾螈' } }
    const same = { ...variant, id: 'duplicate' }
    expect(recommendBom(order, [other], 1)).toBeNull()
    expect(recommendBom(order, [variant, same], 2)).toBeNull()
    expect(recommendBom(order, [variant], 51)).toBeNull()
    expect(recommendBom({ ...order, product_name_zh: '92167-4白色蝾螈' }, [variant], 1)).toBeNull()
    expect(recommendBom(order, [{ ...variant, factory_id: 'huakang-a' }], 1)).toBeNull()
    expect(orderSets({quantity: '100', order_unit: '箱'})).toBeNull()
    expect(orderSets({quantity: '1.5'})).toBeNull()
    const target = { ...received, snapshot: order, current: { ...received.current!, data: { ...received.current!.data, order } } }
    await open(target)
    vi.mocked(cuttingApi.list).mockResolvedValue(page([other, variant]))
    await button('关联 BOM').trigger('click'); await flushPromises()
    expect(wrapper.get('dialog[aria-label="工程关联 BOM"] form').text()).toContain('KD-04-08-02892 V2')
    expect(wrapper.find('form.order-form textarea').exists()).toBe(false)
    expect(ordersApi.command).not.toHaveBeenCalled()
    vi.mocked(ordersApi.command).mockResolvedValue(target)
    await wrapper.get('form.order-form').trigger('submit'); await flushPromises()
    expect(ordersApi.command).toHaveBeenCalledWith('line-1', 'bom', expect.objectContaining({
      bom_id: variant.id, target_sets: 100, bom_match_basis: expect.stringContaining('92167-4'),
      quantity_basis: expect.stringContaining('100'), reason: expect.stringContaining(variant.code),
    }))
  })
  it('requires correspondence for an unmatched BOM and never reuses an old choice', async () => {
    await open(received)
    vi.mocked(cuttingApi.list).mockResolvedValue(page([{ ...bom, data: { ...bom.data, item_no: 'other' } }]))
    await button('工程关联 BOM').trigger('click'); await flushPromises()
    await button('选择 V2').trigger('click')
    expect(wrapper.get('[name=bom_match_basis]').attributes('required')).toBeDefined()
    await wrapper.get('form.order-form').trigger('submit')
    expect(ordersApi.command).not.toHaveBeenCalled()
    await button('改选 BOM').trigger('click')
    await wrapper.get('form.order-form').trigger('submit')
    expect(ordersApi.command).not.toHaveBeenCalled()
  })
  it('selects a published historical BOM and sends explicit engineering quantity basis', async () => {
    await open(received)
    vi.mocked(cuttingApi.list).mockResolvedValue(page([{ ...bom, version: 3, status: 'draft' }]))
    vi.mocked(cuttingApi.versions).mockResolvedValue(page([{ ...bom, version: 3, status: 'draft' }, bom]))
    await button('工程关联 BOM').trigger('click'); await flushPromises()
    await button('查找 BOM').trigger('click'); await flushPromises()
    await button('查看发布版本').trigger('click'); await flushPromises()
    expect(wrapper.findAll('button').filter(b => b.text() === '选择此发布版')).toHaveLength(1)
    await button('选择此发布版').trigger('click')
    await wrapper.get('input[type="number"]').setValue('50')
    await wrapper.get('[name=quantity_basis]').setValue('100件按每套2件核为50套')
    expect(wrapper.find('[name=bom_match_basis]').exists()).toBe(false)
    expect(wrapper.find('[name=reason]').exists()).toBe(false)
    vi.mocked(ordersApi.command).mockResolvedValue(received)
    await wrapper.get('form.order-form').trigger('submit'); await flushPromises()
    expect(ordersApi.command).toHaveBeenCalledWith('line-1', 'bom', expect.objectContaining({ bom_version: 2, target_sets: 50, quantity_basis: '100件按每套2件核为50套' }))
  })
  it('ignores a stale BOM search after query changes', async () => {
    await open(received)
    vi.mocked(cuttingApi.list).mockResolvedValue(page([]))
    await button('工程关联 BOM').trigger('click'); await flushPromises()
    let resolve!: (result: ReturnType<typeof page<MasterRecord>>) => void
    vi.mocked(cuttingApi.list).mockReturnValue(new Promise(res => { resolve = res }))
    await button('查找 BOM').trigger('click')
    await wrapper.get('form.order-form input').setValue('另一编码')
    resolve(page([bom])); await flushPromises()
    expect(wrapper.text()).not.toContain('配套BOM')
  })
  it('blocks downstream actions for stale or cancelled source versions', async () => {
    await open({ ...received, needs_receipt: true, snapshot: { ...row.snapshot, status: 'cancelled' } })
    expect(wrapper.text()).toContain('取消待签收')
    expect(wrapper.findAll('button').some(b => b.text() === '工程关联 BOM')).toBe(false)
  })
  it('recovers committed writes and refreshes the current source instead of replaying stale data', async () => {
    await open(); await receiptForm()
    vi.mocked(ordersApi.command).mockRejectedValueOnce(new Error('timeout'))
    vi.mocked(ordersApi.recover).mockResolvedValue({ state: 'committed', result: received })
    await wrapper.get('form.order-form').trigger('submit'); await flushPromises()
    const original = vi.mocked(ordersApi.command).mock.calls[0]!
    await button('核对保存结果／停止未执行操作').trigger('click'); await flushPromises()
    expect(ordersApi.recover).toHaveBeenCalledWith(...original)
    expect(wrapper.text()).toContain('已核实原操作成功')
    expect(ordersApi.list).toHaveBeenCalledTimes(2)
  })
  it('keeps the draft after server-fenced abandonment and uses a fresh operation id', async () => {
    await open(); await receiptForm()
    vi.mocked(ordersApi.command).mockRejectedValueOnce(new Error('timeout')).mockResolvedValueOnce(received)
    vi.mocked(ordersApi.recover).mockResolvedValue({ state: 'abandoned' })
    await wrapper.get('form.order-form').trigger('submit'); await flushPromises()
    await button('核对保存结果／停止未执行操作').trigger('click'); await flushPromises()
    expect(wrapper.get('form.order-form textarea').element).toHaveProperty('value', '核对来源订单签收')
    await wrapper.get('form.order-form').trigger('submit'); await flushPromises()
    expect(vi.mocked(ordersApi.command).mock.calls[0]![2].operation_id).not.toBe(vi.mocked(ordersApi.command).mock.calls[1]![2].operation_id)
  })
  it('does not clear the pending command when recovery itself is uncertain', async () => {
    await open(); await receiptForm()
    vi.mocked(ordersApi.command).mockRejectedValue(new Error('timeout'))
    vi.mocked(ordersApi.recover).mockRejectedValue(new Error('timeout'))
    await wrapper.get('form.order-form').trigger('submit'); await flushPromises()
    await button('核对保存结果／停止未执行操作').trigger('click'); await flushPromises()
    expect(button('重试原操作').exists()).toBe(true)
    await router.push('/modules/production?factory=huakang-c'); expect(router.currentRoute.value.fullPath).toBe(path)
  })
  it('applies the reply status filter server-side and labels passed estimates without claiming receipt', async () => {
    await open({ ...received, workflow_status: 'partial_reply', expected_date_passed: true })
    expect(wrapper.text()).toContain('预计日期已过，实收待核实')
    const filter = wrapper.get('[aria-label="办理状态筛选"]')
    expect(filter.findAll('option').map(option => option.text())).toEqual([
      '全部状态', '待确认', '未建采购需求', '待采购处理', '已回复／无需采购', '已取消',
    ])
    expect(wrapper.find('.order-ledger-table tbody').text()).toContain('采购部分回复')
    await filter.setValue('pending_procurement')
    await wrapper.get('form.order-toolbar').trigger('submit'); await flushPromises()
    expect(ordersApi.list).toHaveBeenLastCalledWith(1, '', 'pending_procurement', '')
  })
  it('refreshes filtered rows and totals after a save changes the workflow status', async () => {
    await open()
    await wrapper.get('[aria-label="办理状态筛选"]').setValue('pending_confirmation')
    await wrapper.get('form.order-toolbar').trigger('submit');await flushPromises()
    await wrapper.get('.order-detail-link').trigger('click')
    await receiptForm()
    vi.mocked(ordersApi.command).mockResolvedValue(received)
    vi.mocked(ordersApi.list).mockResolvedValue(page([]))
    await wrapper.get('form.order-form').trigger('submit'); await flushPromises()
    expect(ordersApi.list).toHaveBeenLastCalledWith(1, '', 'pending_confirmation', '')
    expect(wrapper.text()).not.toContain('ORDER-001')
    expect(wrapper.text()).toContain('共 0 条')
  })
})

const requirement = { material_id: 'm1', material_version: 1, part_codes: ['front'], quantity_per_set: '0.125', unit: '米', required_for_cutting: true, stage: '裁剪', note: '' }
const boundRow: CuttingOrder = { ...received, current: { ...received.current!, version: 2, data: { ...received.current!.data, target_sets: 50, quantity_basis: '工程核定', bom: { ...bom, data: { ...bom.data, requirements: [requirement] } as typeof bom.data, material_references: { 'm1:1': { code: 'M001', name: '测试布料' } } } } } }
const submittedRow: CuttingOrder = { ...boundRow, current: { ...boundRow.current!, version: 3, data: { ...boundRow.current!.data, requisition: { version: 3, actor_id: 'engineering', created_at: '', lines: [{ ...requirement, row: 0, quantity: '7', theoretical_quantity: '6.25', replied_quantity: '0', awaiting_reply_quantity: '7', material: { code: 'M001', name: '测试布料' }, purchase_mode: 'purchase', no_purchase_reason: '' }] } } } }

describe('BOM coverage decisions', () => {
  const checked = (state: 'ready' | 'short' | 'unknown'): CuttingOrder => ({
    ...structuredClone(boundRow), workflow_status:'awaiting_submission',
    stock_check: { state, token:'check-1', lines: [{ row:0, code:'M001', name:'测试布料', unit:'米', required:'6.25',
      covered:state==='ready'?'6.25':state==='short'?'4':null, gap:state==='ready'?'0':state==='short'?'2.25':null,
      reason:state==='unknown'?'单位不符':'', pending_inspection:true }] }
  })
  it.each([
    ['ready', '账面足料', '申请领料'],
    ['short', '待确认缺口', '确认采购缺口'],
    ['unknown', '库存待核实', '核实物料库存'],
  ] as const)('keeps %s consistent in the ledger and selected order', async (state, label, todo) => {
    await open(checked(state))
    const ledger = wrapper.get('.order-ledger-table tbody').text()
    expect(ledger).toContain(label)
    expect(ledger).toContain(todo)
    expect(wrapper.text()).toContain('待办 ' + todo)
    expect(wrapper.text()).not.toContain('工程提交物料需求')
  })
  it('moves from task draft to request and avoids repeating a request already being handled', () => {
    const record = checked('ready')
    const plan = { version:3, tasks:[], allocated_sets:50, unallocated_sets:0, actor_id:'test', created_at:'2026-12-21', reason:'领料' }
    record.current!.data.planning = { draft:plan }
    expect(orderHandling(record).todo).toBe('申请领料')
    record.current!.data.planning = { published:{...plan, publication_kind:'task_only'} }
    expect(orderHandling(record).todo).toBe('申请领料')
    record.stock_check!.has_material_activity = true
    expect(orderHandling(record).todo).toBe('核对领料进度')
    record.planning_summary = { published_stale:true, published_version:4, draft_stale:false, draft_version:null }
    expect(orderHandling(record).todo).toBe('复核已发布计划')
    record.current!.data.bom = null
    record.workflow_status = 'awaiting_bom'
    expect(orderHandling(record)).toEqual({ status:'计划待复核', todo:'重新关联 BOM' })
    record.needs_receipt = true
    expect(orderHandling(record).todo).toBe('确认订单变更')
  })
  it('allows task preparation without a requisition when covered',async()=>{
    vi.mocked(materialApi.planSupply).mockResolvedValue({direct:false,snapshot:'a'.repeat(64),tasks:{}})
    await open(checked('ready'), ['read','plan_write','requisition_submit'])
    expect(wrapper.text()).toContain('账面足料')
    await button('编制任务与日计划').trigger('click')
    expect(ordersApi.command).not.toHaveBeenCalled()
    vi.mocked(ordersApi.command).mockResolvedValue(checked('ready'))
    await wrapper.get('form.order-form').trigger('submit');await flushPromises()
    expect(ordersApi.command).toHaveBeenCalledWith('line-1','plan',expect.objectContaining({stock_check:'check-1'}))
  })
  it('confirms only the net gap with the matching evidence',async()=>{
    await open(checked('short'))
    await button('核对采购缺口').trigger('click')
    expect(ordersApi.command).not.toHaveBeenCalled()
    expect(wrapper.find('form.order-form textarea').exists()).toBe(false)
    vi.mocked(ordersApi.command).mockResolvedValue(submittedRow)
    await wrapper.get('form.order-form').trigger('submit');await flushPromises()
    expect(ordersApi.command).toHaveBeenCalledWith('line-1','requisition',expect.objectContaining({
      stock_check:'check-1',lines:[{row:0, quantity:'2.25',purchase_mode:'purchase',no_purchase_reason:''}],
    }))
  })
  it('does not assume a gap for unverified stock',async()=>{
    await open(checked('unknown'))
    expect(wrapper.text()).toContain('单位不符')
    expect(wrapper.text()).not.toContain('核对采购缺口')
    await button('人工核定用料').trigger('click')
    expect(wrapper.find('[aria-label="需求数量1"]').exists()).toBe(true)
    expect(ordersApi.command).not.toHaveBeenCalled()
  })
})

describe('engineering requisitions and procurement form operations', () => {
  it('shows the no-purchase basis in current and historical demand without asking for a reply', async () => {
    const noPurchase = structuredClone(submittedRow)
    const r = noPurchase.current!.data.requisition!.lines[0]!
    Object.assign(r, { quantity: '0', purchase_mode: 'no_purchase', no_purchase_reason: '客户供料依据001' })
    noPurchase.workflow_status = 'no_purchase'
    await open(noPurchase)
    expect(wrapper.text()).toContain('本次不采购：客户供料依据001')
    expect(wrapper.text()).toContain('无需采购交期')
    expect(wrapper.findAll('button').some(b => b.text() === '采购回复分批交期')).toBe(false)
    vi.mocked(ordersApi.history).mockResolvedValue(page([noPurchase.current!]))
    await button('查看历史版本').trigger('click'); await flushPromises()
    expect(wrapper.findAll('details').find(d=>d.get('summary').text().startsWith('V'))?.text()).toContain('客户供料依据001')
  })
  it('submits an explicit zero no-purchase line with its reason and keeps dirty protection', async () => {
    await open(boundRow)
    await button('人工核定用料').trigger('click')
    await wrapper.get('[aria-label="采购方式1"]').setValue('no_purchase')
    expect(wrapper.get('[aria-label="需求数量1"]').element).toHaveProperty('value', '0')
    await wrapper.get('[aria-label="不采购原因1"]').setValue('客户供料，尚未确认库存')
    await button('取消编辑').trigger('click')
    expect(wrapper.find('form.order-form').exists()).toBe(true)
    await wrapper.get('form.order-form textarea').setValue('工程核定采购范围')
    vi.mocked(ordersApi.command).mockResolvedValue(submittedRow)
    await wrapper.get('form.order-form').trigger('submit'); await flushPromises()
    expect(ordersApi.command).toHaveBeenCalledWith('line-1', 'requisition', expect.objectContaining({ lines: [{ row: 0, quantity: '0', purchase_mode: 'no_purchase', no_purchase_reason: '客户供料，尚未确认库存' }] }))
  })
  it('adds, edits and removes date batches without sending removed rows', async () => {
    await open(submittedRow)
    await button('采购回复分批交期').trigger('click'); await button('增加交期批次').trigger('click')
    const inputs = wrapper.findAll('.eta-row input')
    await inputs[0]!.setValue('3.5'); await inputs[1]!.setValue('2026-10-18'); await inputs[2]!.setValue('供应商A'); await inputs[3]!.setValue('PO001')
    await button('增加交期批次').trigger('click')
    await wrapper.findAll('.eta-row')[1]!.findAll('button').find(b => b.text() === '移除此批次')!.trigger('click')
    await wrapper.get('form.order-form textarea').setValue('供应商确认首批日期')
    vi.mocked(ordersApi.command).mockResolvedValue(submittedRow)
    await wrapper.get('form.order-form').trigger('submit'); await flushPromises()
    expect(ordersApi.command).toHaveBeenCalledWith('line-1', 'eta', expect.objectContaining({ requisition_version: 3, batches: [{ row: 0, quantity: '3.5', expected_date: '2026-10-18', supplier: '供应商A', purchase_reference: 'PO001' }] }))
  })
  it('links only a selected purchase source and clears it when the batch identity changes', async () => {
    await open(submittedRow, undefined, false, true)
    await button('采购回复分批交期').trigger('click')
    await button('增加交期批次').trigger('click')
    const inputs = wrapper.findAll('.eta-row input')
    await inputs[0]!.setValue('3.5')
    await inputs[1]!.setValue('2026-10-18')
    await inputs[2]!.setValue('供应商A')
    await inputs[3]!.setValue('PO001')
    vi.mocked(ordersApi.purchaseCandidates).mockResolvedValue({items: [
      {id: 'source-a', revision: 5, detail_no: 'PA001', production_no: 'P1', quantity: '5', unit: '米'},
      {id: 'source-b', revision: 7, detail_no: 'PA002', production_no: 'P2', quantity: '6', unit: '米'},
    ]})
    await button('查找采购明细').trigger('click')
    await flushPromises()
    expect(ordersApi.purchaseCandidates).toHaveBeenCalledWith('line-1', 0, 'PO001', '供应商A')
    const picker = () => wrapper.get('select[name="batches[0].purchase_source"]')
    expect(picker().element).toHaveProperty('value', '')
    await picker().setValue('source-a')
    await inputs[3]!.setValue('PO002')
    expect(wrapper.text()).not.toContain('source-a')
    expect(wrapper.text()).toContain('匹配条件已改变')
    await button('查找采购明细').trigger('click')
    await flushPromises()
    await picker().setValue('source-b')
    await wrapper.get('form.order-form textarea').setValue('采购明细核对')
    vi.mocked(ordersApi.command).mockResolvedValue(submittedRow)
    await wrapper.get('form.order-form').trigger('submit')
    await flushPromises()
    expect(ordersApi.command).toHaveBeenCalledWith('line-1', 'eta', expect.objectContaining({
      batches: [expect.objectContaining({purchase_reference: 'PO002', purchase_source: {id: 'source-b', revision: 7}})],
    }))
  })
  it('warns before removing an existing association and respects cancelled confirmation', async () => {
    const linked = structuredClone(submittedRow)
    linked.current!.data.batches = [{row: 0, quantity: '3.5', expected_date: '2026-10-18', supplier: '供应商A',
      purchase_reference: 'PO001', purchase_source: {id: 'source-a', revision: 5, detail_no: 'DETAIL-001'} }]
    await open(linked)
    await button('采购回复分批交期').trigger('click')
    expect(wrapper.text()).toContain('采购明细 DETAIL-001')
    expect(wrapper.findAll('a').some(link => link.text() === '打开布料仓原明细')).toBe(false)
    await button('移除关联').trigger('click')
    await wrapper.get('form.order-form textarea').setValue('本次测试验证解除提示')
    expect(wrapper.text()).toContain('本次保存会解除 1 条原采购明细关联')
    await wrapper.get('form.order-form').trigger('submit')
    expect(ordersApi.command).not.toHaveBeenCalled()
    expect(window.confirm).toHaveBeenCalledWith(expect.stringContaining('解除 1 条原采购明细关联'))
    vi.mocked(window.confirm).mockReturnValue(true)
    vi.mocked(ordersApi.command).mockResolvedValue(submittedRow)
    await wrapper.get('form.order-form').trigger('submit')
    await flushPromises()
    expect(ordersApi.command).toHaveBeenCalledWith('line-1', 'eta', expect.objectContaining({
      batches: [{row: 0, quantity: '3.5', expected_date: '2026-10-18', supplier: '供应商A', purchase_reference: 'PO001'}],
    }))
  })
  it('preserves batch edits after a server over-allocation rejection', async () => {
    await open(submittedRow); await button('采购回复分批交期').trigger('click'); await button('增加交期批次').trigger('click')
    await wrapper.get('.eta-row input').setValue('100')
    vi.mocked(ordersApi.command).mockRejectedValue({ response: { status: 422, data: { detail: '分批交期数量合计不能超过需求量' } } })
    await wrapper.get('form.order-form').trigger('submit'); await flushPromises()
    expect(wrapper.get('.eta-row input').element).toHaveProperty('value', '100')
    expect(wrapper.text()).toContain('分批交期数量合计不能超过需求量')
  })
  it('submits engineering withdrawal against the exact requisition version', async () => {
    await open(submittedRow)
    await button('工程申请撤回／修订').trigger('click'); await wrapper.get('form.order-form textarea').setValue('原需求数量需修订')
    vi.mocked(ordersApi.command).mockResolvedValue(submittedRow)
    await wrapper.get('form.order-form').trigger('submit'); await flushPromises()
    expect(ordersApi.command).toHaveBeenCalledWith('line-1', 'withdraw', expect.objectContaining({ requisition_version: 3, expected_version: 3 }))
  })
  it('requires procurement disposition evidence and completion confirmation for the old demand', async () => {
    const pending: CuttingOrder = { ...submittedRow, pending_purchase: submittedRow.current!.data, current: { ...submittedRow.current!, version: 4, data: { ...submittedRow.current!.data, purchase_reconciliation_required: true, pending_requisition_version: 3 } } }
    await open(pending)
    expect(wrapper.findAll('button').some(b => b.text() === '采购回复分批交期')).toBe(false)
    await button('采购核对旧需求').trigger('click')
    await wrapper.get('[name="disposition"]').setValue('cancelled_or_reallocated')
    const fields = wrapper.findAll('form.order-form textarea')
    await fields[0]!.setValue('PO001全部已转用并核对数量'); await fields[1]!.setValue('采购核对完成')
    await wrapper.get('form.order-form input[type="checkbox"]').setValue(true)
    vi.mocked(ordersApi.command).mockResolvedValue(boundRow)
    await wrapper.get('form.order-form').trigger('submit'); await flushPromises()
    expect(ordersApi.command).toHaveBeenCalledWith('line-1', 'reconcile', expect.objectContaining({ requisition_version: 3, disposition: 'cancelled_or_reallocated', all_handled: true, evidence: 'PO001全部已转用并核对数量' }))
  })
  it.each([true, false])('requires an explicit purchase disposition and returns focus (historical evidence: %s)', async hasEvidence => {
    const original = submittedRow.current!.data
    const prior = { revision: 4, batches: [{ row: 0, quantity: '5', expected_date: '2026-11-10', supplier: '原供应商', purchase_reference: 'PO-HISTORY' }] }
    const pending: CuttingOrder = { ...submittedRow, pending_purchase: { ...original, batches: [], has_purchase_evidence: hasEvidence, prior_purchase_reply: hasEvidence ? prior : null },
      current: { ...submittedRow.current!, data: { ...original, purchase_reconciliation_required: true } } }
    await open(pending, undefined, true)
    const trigger = button('采购核对旧需求')
    ;(trigger.element as HTMLElement).focus()
    await trigger.trigger('click'); await flushPromises()
    const select = wrapper.get<HTMLSelectElement>('select[name="disposition"]')
    expect(document.activeElement).toBe(select.element)
    expect(select.element.value).toBe('')
    expect(select.attributes('aria-invalid')).toBe('false')
    expect(wrapper.get('[name="all_handled"]').attributes('aria-invalid')).toBe('false')
    expect(wrapper.get('form.order-form').text()).toContain('本次核对原需求 V3')
    expect(select.get<HTMLOptionElement>('option[value="not_ordered"]').element.disabled).toBe(hasEvidence)
    expect(wrapper.text().includes('原需求已有采购交期记录')).toBe(hasEvidence)
    const details = wrapper.find('form.order-form details')
    expect(details.exists()).toBe(hasEvidence)
    if (hasEvidence) {
      expect(details.get('summary').text()).toBe('查看原交期凭据 · 原需求 V3')
      expect(details.text()).toContain('裁床记录 V4')
      expect(details.text()).toContain('PO-HISTORY')
    }
    await select.trigger('invalid'); await flushPromises()
    expect(select.attributes('aria-invalid')).toBe('true')
    expect(wrapper.get('[name="all_handled"]').attributes('aria-invalid')).toBe('true')
    await wrapper.get('form.order-form').trigger('submit'); await flushPromises()
    expect(ordersApi.command).not.toHaveBeenCalled()
    await select.setValue('cancelled_or_reallocated')
    expect(select.attributes('aria-invalid')).toBe('false')
    await select.setValue('')
    const cancel = button('取消编辑')
    ;(cancel.element as HTMLElement).focus()
    await cancel.trigger('click'); await flushPromises()
    expect(document.activeElement).toBe(button('采购核对旧需求').element)
  })
  it('uses the same Beijing time in note history and its expanded receipt', async () => {
    const created_at = '2026-11-12T08:53:46.645533+00:00'
    const published_at = '2026-11-12T08:51:35.886458+00:00'
    const history = { ...received.current!, version: 8, created_at, reason: '仅备注变更，沿用生产依据',
      data: { ...received.current!.data, receipt: { mode: 'note_only' as const, source_version: 3, received_at: created_at },
        planning: { published: { version: 6, tasks: [], allocated_sets: 20, unallocated_sets: 0, actor_id: 'planner', created_at: published_at, reason: '核对采购交期' } } } }
    await open(received)
    vi.mocked(ordersApi.history).mockResolvedValue(page([history]))
    await button('查看历史版本').trigger('click'); await flushPromises()
    const summary = wrapper.get('details summary time')
    const receiptTime = wrapper.get('details .receipt-evidence time')
    expect(summary.text()).toBe('2026/11/12 16:53:46（北京时间）')
    expect(receiptTime.text()).toBe(summary.text())
    expect(summary.attributes('datetime')).toBe(created_at)
    expect(receiptTime.attributes('datetime')).toBe(created_at)
    expect(wrapper.get('details .plan-summary time').text()).toBe('2026/11/12 16:51:35（北京时间）')
    expect(wrapper.get('details .plan-summary time').attributes('datetime')).toBe(published_at)
    expect(wrapper.get('details .plan-summary time').element.parentElement?.textContent).toBe('计划发布时间：2026/11/12 16:51:35（北京时间）')
  })
})


describe('P2a preplan editor and protection', () => {
  const bound = (): CuttingOrder => ({ ...received, current: { ...received.current!, data: { ...received.current!.data, bom, target_sets: 50 } } })
  const resource: MasterRecord = { id: 'resource-1', factory_id: 'huakang-c', kind: 'resource', code: 'R001', version: 1, status: 'active', actor_id: 'planner', created_at: '', reason: '', data: { name: '本厂一组', execution: 'internal', process: 'cutting', contact: '', source_reference: '主管', calendar: null } }
  const supplyStatus = { ready:true, supported:50, date:'2026-10-12', ids:['r1','r2'], rows:[{row:0,unit:'米',required:'6.25',available:'6.25',shortage:'0'}] }
  beforeEach(()=>{
    vi.mocked(materialApi.planSupply).mockImplementation(async (_id,_version,inputs)=>({
      snapshot:'a'.repeat(64),direct:false,tasks: Object.fromEntries(inputs.map(task=>[task.task_id,supplyStatus]))
    }))
  })
  async function planForm() {
    await open(bound(), ['read', 'plan_write', 'plan_publish'])
    await button('编制任务与日计划').trigger('click')
    vi.mocked(cuttingApi.list).mockResolvedValue(page([resource]))
    await button('查本厂／外发资源').trigger('click'); await flushPromises()
    expect(wrapper.get('button.executor').text()).toContain('本厂一组')
    await wrapper.get('button.executor').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('自动关联 2 笔签收')
    expect(wrapper.text()).not.toContain('数量支持依据')
    expect(wrapper.text()).not.toContain('勾选后带入')
    expect(wrapper.text()).not.toContain('本次操作依据')
  }
  it('opens details from the order number even when there is no permitted action', async () => {
    await open(bound(), ['read'], true)
    await flushPromises()
    await wrapper.get('[aria-label="关闭窗口"]').trigger('click')
    const link = wrapper.get('.order-detail-link')
    expect(link.text()).toBe('ORDER-001')
    expect(wrapper.findAll('td.order-actions button')).toHaveLength(0)
    ;(link.element as HTMLElement).focus()
    await link.trigger('click')
    await flushPromises()
    expect(wrapper.get('dialog.cut-detail').text()).toContain('订单详情')
    await wrapper.get('dialog.cut-detail').trigger('cancel')
    await flushPromises()
    expect(document.activeElement).toBe(link.element)
    expect(ordersApi.command).not.toHaveBeenCalled()
  })
  it('opens the existing request preview for the selected unrequested order without submitting it',async()=>{
    const order=bound()
    order.stock_check={state:'ready',has_material_activity:false,token:'ready',lines:[]}
    await open(order,['read','plan_write','material_request'])
    await wrapper.get('[aria-label="关闭窗口"]').trigger('click')
    const modal=wrapper.get('dialog.direct-modal').element as HTMLDialogElement
    modal.showModal=()=>{modal.open=true}
    modal.close=()=>{modal.open=false}
    const preview=vi.spyOn(directApi,'preview').mockResolvedValue({revision:1,lines:[],fingerprint:'preview'})
    const submit=vi.spyOn(directApi,'submit')
    expect(wrapper.findAll('td.order-actions button').map(b=>b.text())).toEqual(['申请领料'])
    await button('申请领料').trigger('click')
    await flushPromises()
    expect(preview).toHaveBeenCalledWith([{line_id:order.line_id,version:order.current!.version}])
    expect(submit).not.toHaveBeenCalled()
  })
  it('shows only material progress for requested orders and switches to scheduling after receipt',async()=>{
    const order=bound()
    order.stock_check={state:'ready',has_material_activity:true,token:'ready',lines:[]}
    await open(order,['read','material_request','material_receive','plan_write'])
    await wrapper.get('[aria-label="关闭窗口"]').trigger('click')
    const actions=()=>wrapper.findAll('td.order-actions button').map(b=>b.text())
    expect(actions()).toEqual(['查看领料进度'])
    await button('查看领料进度').trigger('click')
    await flushPromises()
    expect(materialApi.read).toHaveBeenCalledWith(order.line_id)
    expect(wrapper.get('dialog.cut-detail').text()).toContain('领料申请与布料仓回传')
    vi.mocked(materialApi.planSupply).mockResolvedValue({snapshot:'a'.repeat(64),direct:true,tasks:{order:supplyStatus}})
    wrapper.getComponent({name:'CuttingMaterialRequests'}).vm.$emit('changed')
    await flushPromises()
    await button('返回订单列表').trigger('click')
    await flushPromises()
    expect(actions()).toEqual(['安排排期'])
    expect(ordersApi.command).not.toHaveBeenCalled()
  })
  it.each(['draft','published'] as const)('opens the single %s action without saving or publishing',async kind=>{
    const order=bound()
    order.current!.data.planning={ [kind]: dailyPlan() }
    vi.mocked(cuttingApi.list).mockResolvedValue(page([resource]))
    await open(order,['read','plan_write','plan_publish'])
    await wrapper.get('[aria-label="关闭窗口"]').trigger('click')
    const label=kind==='draft'?'继续编制':'查看排期'
    expect(wrapper.findAll('td.order-actions button').map(b=>b.text())).toEqual([label])
    await button(label).trigger('click')
    await flushPromises()
    expect(wrapper.get('dialog.cut-detail').text()).toContain(kind==='draft'?'保存草稿':'当前发布计划')
    expect(ordersApi.command).not.toHaveBeenCalled()
  })
  it('opens the scheduler from the ledger, guards edits, and restores the same order', async () => {
    const order = bound()
    order.stock_check = {state:'ready',has_material_activity:true,token:'ready',lines:[]}
    vi.mocked(materialApi.planSupply).mockResolvedValue({snapshot:'a'.repeat(64),direct:true,tasks:{order:supplyStatus}})
    vi.mocked(cuttingApi.list).mockResolvedValue(page([resource]))
    await open(order,['read','plan_write'],true)
    await wrapper.get('[aria-label="关闭窗口"]').trigger('click')
    const schedule = button('安排排期')
    ;(schedule.element as HTMLElement).focus()
    expect(wrapper.get('tbody').text()).toContain('已齐料')
    await schedule.trigger('click'); await flushPromises()
    expect(wrapper.get('dialog.cut-detail').text()).toContain('ORDER-001')
    expect(wrapper.text()).not.toContain('保存并核对发布')
    await wrapper.get('button.executor').trigger('click')
    await flushPromises()
    expect(document.activeElement).toBe(wrapper.get('.plan-task input[type="number"]').element)
    await button('增加日计划').trigger('click');await flushPromises()
    expect(document.activeElement).toBe(wrapper.get('.day-row input[type="date"]').element)
    expect(wrapper.get('.plan-tally').text()).toContain('已排 0')
    await wrapper.get('.day-row input[type="date"]').setValue('2026-10-17')
    expect(wrapper.get('.plan-tally').text()).toContain('已排 50')
    await wrapper.get('dialog.cut-detail').trigger('cancel')
    expect(wrapper.find('.plan-task').exists()).toBe(true)
    vi.mocked(window.confirm).mockReturnValue(true)
    await wrapper.get('[aria-label="关闭窗口"]').trigger('click'); await flushPromises()
    expect(wrapper.find('dialog.cut-detail').exists()).toBe(false)
    expect(document.activeElement).toBe(schedule.element)
    expect(ordersApi.command).not.toHaveBeenCalled()
  })
  it('uses the saved draft for review and requires a second explicit action to publish',async()=>{
    const record=bound()
    record.current!.data.planning={draft:dailyPlan()}
    await open(record,['read','plan_write','plan_publish'],true)
    await button('编制任务与日计划').trigger('click');await flushPromises()
    const returned=bound()
    returned.current!.version=4
    returned.current!.data.planning={draft:{...dailyPlan(),version:4}}
    vi.mocked(ordersApi.command).mockResolvedValue(returned)
    await wrapper.get('form.order-form').trigger('submit',{submitter:button('保存并核对发布').element}); await flushPromises()
    expect(ordersApi.command).toHaveBeenCalledTimes(1)
    expect(wrapper.get('.publish-review').text()).toContain('2026-10-15')
    expect(button('确认发布').attributes('form')).toBe(wrapper.get('form.order-form').attributes('id'))
    await wrapper.get('form.order-form').trigger('submit');await flushPromises()
    expect(ordersApi.command).toHaveBeenLastCalledWith('line-1','plan-publish',expect.objectContaining({draft_version:4,expected_version:4}))
  })
  it('saves explicit task allocation without posting production output', async () => {
    await planForm()
    vi.mocked(ordersApi.command).mockResolvedValue(bound())
    await wrapper.get('form.order-form').trigger('submit'); await flushPromises()
    expect(ordersApi.command).toHaveBeenCalledWith('line-1', 'plan', expect.objectContaining({ tasks: [expect.objectContaining({ resource_id: 'resource-1', resource_version: 1, target_sets: 50, actual_issue_date: null, actual_issue_reference: '', days: [] })] }))
    expect(wrapper.get('a[href*="/materials"]').text()).toContain('物料库存')
  })
  it('protects task drafts on route exit and freezes the original payload after timeout', async () => {
    await planForm()
    await router.push('/modules/production?factory=huakang-c'); expect(router.currentRoute.value.fullPath).toBe(path)
    vi.mocked(ordersApi.command).mockRejectedValueOnce(new Error('lost'))
    await wrapper.get('form.order-form').trigger('submit'); await flushPromises()
    const original = vi.mocked(ordersApi.command).mock.calls[0]
    expect(wrapper.get('form.order-form fieldset').attributes()).toHaveProperty('disabled')
    vi.mocked(ordersApi.command).mockResolvedValueOnce(bound())
    await button('重试原操作').trigger('click'); await flushPromises()
    expect(vi.mocked(ordersApi.command).mock.calls[1]).toEqual(original)
  })
  it('rejects late resource-search success after the query changes', async () => {
    await open(bound(), ['read', 'plan_write']); await button('编制任务与日计划').trigger('click')
    let resolve!: (value: ReturnType<typeof page<MasterRecord>>) => void
    vi.mocked(cuttingApi.list).mockImplementationOnce(() => new Promise(r => { resolve = r }))
    await button('查本厂／外发资源').trigger('click')
    await wrapper.get('.plan-editor input').setValue('other')
    resolve(page([resource])); await flushPromises()
    expect(wrapper.find('button.executor').exists()).toBe(false)
  })
  it('hides preplan editing for read-only users', async () => {
    await open(bound(), ['read'])
    expect(wrapper.text()).not.toContain('编制任务与日计划')
  })
  function dailyPlan() {
    return { version: 3, allocated_sets: 50, unallocated_sets: 0, actor_id: 'planner', created_at: '', reason: '首版', tasks: [{ task_id: 't1', name: '本厂', resource_id: resource.id, resource_version: 1, resource, target_sets: 50, materials: [], readiness_basis: '预计用料', actual_issue_date: '2026-10-12', actual_issue_reference: 'ISSUE-001', prerequisite_date: null, prerequisite_basis: '', days: [{ day: '2026-10-15', sets: 20 }], planned_sets: 20, unplanned_sets: 30, completion_date: null, first_supply_date: '2026-10-15', earliest_supply_date: '2026-10-15' }] }
  }
  it('publishes only the saved draft version and displays incomplete scheduling honestly', async () => {
    const record = bound()
    const plan = dailyPlan()
    record.current!.data.planning = { draft: plan }
    await open(record, ['read', 'plan_publish'])
    expect(wrapper.text()).toContain('计划未排完')
    await button('发布生产预排').trigger('click')
    expect(wrapper.find('form.order-form textarea').exists()).toBe(false)
    vi.mocked(ordersApi.command).mockResolvedValue(record)
    await wrapper.get('form.order-form').trigger('submit'); await flushPromises()
    expect(ordersApi.command).toHaveBeenCalledWith('line-1', 'plan-publish', expect.objectContaining({ draft_version: 3 }))
    wrapper.unmount()
    record.planning_summary = { draft_stale: true, published_stale: false, draft_version: 3, published_version: null }
    await open(record, ['read','plan_write','plan_publish'])
    expect(button('发布生产预排').attributes()).toHaveProperty('disabled')
    await button('编制任务与日计划').trigger('click')
    expect(wrapper.get('.plan-task input[type="date"]').element).toHaveProperty('value','')
    expect(wrapper.text()).toContain('须重新核对填写')
  })
  it('prefills purchase reply dates and submits an advance plan without actual issue evidence', async () => {
    const record = bound()
    record.current!.data.bom = { ...bom, material_references: { 'm1:1': { code: 'M1', name: '蓝布' } }, data: { ...bom.data, requirements: [{ material_id: 'm1', material_version: 1, required_for_cutting: true, part_codes: ['front'], quantity_per_set: '1', unit: '米', stage: '裁剪', note: '' }] } as import('../api').BomData }
    record.current!.data.order.requested_ship_date = '2026-11-06'
    record.current!.data.batches = [{ row: 0, quantity: '50', expected_date: '2026-11-02', supplier: '供应商', purchase_reference: 'PO-001' }]
    await open(record, ['read', 'plan_write'])
    await button('编制任务与日计划').trigger('click')
    vi.mocked(cuttingApi.list).mockResolvedValue(page([resource]))
    await button('查本厂／外发资源').trigger('click'); await flushPromises()
    expect(wrapper.get('button.executor').text()).toContain('本厂一组')
    await wrapper.get('button.executor').trigger('click')
    expect(wrapper.get('.plan-task input[type="date"]').element).toHaveProperty('value','2026-11-02')
    expect(wrapper.get('[aria-label="每日分配"] time').attributes('datetime')).toBe('2026-11-05')
    expect(wrapper.text()).not.toContain('数量支持依据')
    expect(wrapper.text()).not.toContain('本次操作依据')
    await button('增加日计划').trigger('click')
    await wrapper.get('.plan-task .plan-tools input[type="date"]').setValue('2026-11-05')
    vi.mocked(ordersApi.command).mockResolvedValue(record)
    await wrapper.get('form.order-form').trigger('submit'); await flushPromises()
    expect(ordersApi.command).toHaveBeenCalledWith('line-1','plan',expect.objectContaining({ tasks:[expect.objectContaining({ date_basis:'estimated', actual_issue_date:null, actual_issue_reference:'', materials:[{row:0,expected_date:'2026-11-02'}] })] }))
  })
  it('automatically checks the original receipts and submits only the server snapshot', async () => {
    await planForm()
    await wrapper.get('.plan-task select').setValue('actual')
    expect(wrapper.text()).toContain('前置工序实际就绪日期')
    vi.mocked(ordersApi.command).mockResolvedValue(bound())
    await wrapper.get('form.order-form').trigger('submit'); await flushPromises()
    expect(ordersApi.command).toHaveBeenCalledWith('line-1','plan',expect.objectContaining({ receipt_snapshot:'a'.repeat(64),tasks:[expect.objectContaining({ date_basis:'actual', actual_issue_date:null, actual_issue_reference:'', material_receipt_ids:[],readiness_basis:'' })] }))
  })

  it('suggests from signed stock, checks prerequisites and leaves the proposal unsaved', async () => {
    await planForm()
    await wrapper.get('.plan-task select').setValue('actual')
    await flushPromises()
    await wrapper.get('[aria-label="每天套数"]').setValue('20')
    expect(wrapper.get('[aria-label="每日分配"] time').attributes('datetime')).toBe('2026-10-20')
    const field = (label:string) => wrapper.findAll('.task-options label').find(l=>l.text().includes(label))!.get('input')
    await field('前置工序实际就绪日期').setValue('2026-10-21')
    expect(wrapper.text()).toContain('不能晚于今天')
    await field('前置工序实际就绪日期').setValue('2026-10-20')
    expect(wrapper.text()).toContain('请先填写前置工序实际就绪凭据')
    await field('前置工序实际就绪凭据').setValue('已核对贴合交接单')
    expect(wrapper.get('[aria-label="每日分配"] time').attributes('datetime')).toBe('2026-10-23')
    await button('采用建议').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('.day-row input[type="number"]').map(i=>(i.element as HTMLInputElement).value)).toEqual(['20','20','10'])
    expect(wrapper.text()).not.toContain('采用建议')
    expect(ordersApi.command).not.toHaveBeenCalled()
  })
  it('shows shortages, defaults direct requests to actual and rechecks edited targets',async()=>{
    const partial={...supplyStatus,ready:false,supported:32,rows:[{row:0,unit:'米',available:'4',required:'6.25',shortage:'2.25'}]}
    vi.mocked(materialApi.planSupply).mockImplementation(async (_id,_version,inputs)=>({
      direct:true,snapshot:'b'.repeat(64),tasks:inputs.length
        ?Object.fromEntries(inputs.map(t=>[t.task_id,t.target_sets===32?{...supplyStatus,supported:32}:partial]))
        :{order:partial}
    }))
    await planForm()
    expect(wrapper.get('.plan-task select').element).toHaveProperty('value','actual')
    expect(wrapper.get('[aria-label="裁剪物料核算"]').text()).toContain('可支持 32 / 50 套')
    expect(wrapper.text()).toContain('2.25')
    await wrapper.get('.plan-task input[type="number"]').setValue(32)
    await flushPromises()
    expect(wrapper.text()).toContain('已齐料')
    expect(wrapper.text()).toContain('可支持 32 / 32 套')
    vi.mocked(materialApi.planSupply).mockRejectedValueOnce(new Error('network'))
    await button('刷新核算').trigger('click');await flushPromises()
    await wrapper.get('form.order-form').trigger('submit')
    expect(ordersApi.command).not.toHaveBeenCalled()
  })
  it('requires a reason for an already published plan and carries the saved reason into publication', async () => {
    const record=bound()
    const original=dailyPlan()
    record.current!.data.planning={ published:original,baseline:original }
    await open(record,['read','plan_write','plan_publish'])
    await button('编制任务与日计划').trigger('click')
    const reason=wrapper.get('form.order-form textarea[name=reason]')
    expect(reason.attributes()).toHaveProperty('required')
    expect(wrapper.text()).toContain('已发布计划调整原因')
    await reason.setValue('采购延期调整日计划')
    const revised={ ...record, current:{...record.current!,version:4,data:{...record.current!.data,planning:{...record.current!.data.planning,draft:{...original,version:4,reason:'采购延期调整日计划',adjustment_reason:'采购延期调整日计划'}}}} }
    vi.mocked(ordersApi.command).mockResolvedValue(revised)
    await wrapper.get('form.order-form').trigger('submit');await flushPromises()
    expect(ordersApi.command).toHaveBeenCalledWith('line-1','plan',expect.objectContaining({ reason:'采购延期调整日计划' }))
    await button('发布生产预排').trigger('click')
    expect(wrapper.get('form.order-form textarea[name=reason]').element).toHaveProperty('value','采购延期调整日计划')
    expect(wrapper.get('form.order-form textarea[name=reason]').attributes()).toHaveProperty('required')
    await wrapper.get('form.order-form').trigger('submit');await flushPromises()
    expect(ordersApi.command).toHaveBeenLastCalledWith('line-1','plan-publish',expect.objectContaining({ reason:'采购延期调整日计划',draft_version:4 }))
  })

})


it('names and explicitly labels every order filter control',async()=>{
  await open()
  const controls=wrapper.findAll('form.order-filters input,form.order-filters select')
  expect(controls).toHaveLength(3)
  expect(new Set(controls.map(c=>c.attributes('id'))).size).toBe(3)
  for(const control of controls){expect(control.attributes('name')).toBeTruthy();expect(wrapper.findAll('label').some(l=>l.attributes('for')===control.attributes('id'))).toBe(true)}
})
