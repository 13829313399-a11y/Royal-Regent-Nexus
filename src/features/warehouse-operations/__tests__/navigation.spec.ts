import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'
import { mount, flushPromises, DOMWrapper, type VueWrapper } from '@vue/test-utils'
import { createMemoryHistory, createRouter, RouterView } from 'vue-router'
import { createPinia } from 'pinia'
import { reactive } from 'vue'
import { warehouseOperationsRoutes } from '../routes'
import { WAREHOUSES, WAREHOUSE_HOME, warehousePath } from '../navigation'
import {http} from '@/lib/http'
import { warehouseOperationsApi, type WarehouseDocument, type WarehouseOperationsWorkspace } from '@/api/warehouseOperations'
const readonlyPermissions = { read: true, operate: false, correct: false, quality: false }

vi.mock('@/api/semiClosing', () => ({ semiClosingApi: {
  monthly: vi.fn().mockResolvedValue({ rows: [], totals: [], options: {}, version: 'test' }),
  reconciliation: vi.fn().mockResolvedValue({ tasks: [], reworks: [], counterparties: [], version: 'test' }),
  records: vi.fn().mockImplementation(async month => ({
    month, periods: [{ month, locked: false, last_event: null }], history: [], permissions: { correct: false },
    metrics: { open_tasks: 0, pending_pack: 0, defect_batches: 0, documents: 0, drafts: 0, anomalies: 0 },
  })),
} }))
vi.mock('@/api/semiReleaseImport', () => ({ semiReleaseImportApi: { history: vi.fn().mockResolvedValue({ batches: [], can_operate: false }) } }))
vi.mock('@/api/semiInventorySetup', () => ({ semiInventorySetupApi: { workspace: vi.fn().mockResolvedValue({
  openings: [], counts: [], batches: [], permissions: { read: true, operate: false, correct: false },
}) } }))

vi.mock('@/components/layout/AccountMenu.vue', () => ({ default: { template: '<span>当前账号</span>' } }))
const can = vi.hoisted(() => vi.fn((_code: string, _factory: string, _department: string) => true))
const shellAuth=reactive({ currentUser: { id: 'warehouse' }, authorizationVersion: 1, isConfirmingSession:false, can })
vi.mock('@/stores/auth', () => ({ useAuthStore: () => shellAuth }))
const catalogApi = vi.hoisted(() => ({
  catalog: vi.fn().mockResolvedValue({ records: [], locations: [], can_manage: false }),
  save: vi.fn(),
}))
const api = vi.hoisted(() => ({
  lines: vi.fn().mockResolvedValue({ total: 0, items: [] }),
  groups: vi.fn().mockResolvedValue({ total: 0, line_total: 0, groups: [] }),
  imports: vi.fn().mockResolvedValue({ items: [], can_import: true }),
  apply: vi.fn(),
}))
vi.mock('@/api/fabricProcurement', () => ({ fabricProcurementApi: api }))
vi.mock('@/api/fabricReasons', () => ({
  reasonApi: {
    choices: vi.fn().mockResolvedValue({}),
    list: vi.fn().mockResolvedValue({
      month: '2026-12', revision: 0, categories: [], reasons: [], pages: {}, usage: [], can_manage: true, can_track: true,
    }),
  },
}))
vi.mock('@/api/materialHandover', () => ({ handoverApi: () => ({ deliveryQueue: vi.fn().mockResolvedValue({ total: 0, items: [], stock_totals: [] }) }) }))
const receivingApi = vi.hoisted(() => ({ receipts: vi.fn().mockResolvedValue({ total: 0, items: [] }), stock: vi.fn().mockResolvedValue({ total: 0, items: [] }) }))
vi.mock('@/api/fabricMaster', () => ({ fabricMasterApi: { list: vi.fn().mockResolvedValue({ items: [], total: 0, can_manage: true }), candidates: vi.fn().mockResolvedValue([]) } }))
vi.mock('@/api/semiMaster', () => ({ semiMasterApi: catalogApi }))
vi.mock('@/api/fabricReceiving', () => ({ fabricReceivingApi: receivingApi, materialCategoryLabels: { FABRIC: '布料', ACCESSORY: '辅料', THREAD: '线' } }))
vi.mock('@/api/warehouseOperations', () => ({ warehouseOperationsApi: { pendingRequests: vi.fn().mockResolvedValue({ total: 0, items: [] }), orderSummary: vi.fn().mockResolvedValue({ rows: [], details: [], totals: [], suppliers: [], basis: '仅已记收发', version: 'test' }), monthly: vi.fn().mockResolvedValue({ parties: [], summary: [], totals: [], details: [], basis: '按业务月份核对', version: 'test' }), workspace: vi.fn().mockResolvedValue({ revision: 0, stock: [], documents: [], order_progress: [], permissions: { read: true, operate: true, quality: false, correct: false } }), semiDocuments: vi.fn(), post: vi.fn() } }))
vi.mock('@/api/fabricMonthClose', async importOriginal => {
  const actual = await importOriginal<typeof import('@/api/fabricMonthClose')>()
  return { ...actual, fabricMonthCloseApi: {
    ...actual.fabricMonthCloseApi,
    read: vi.fn().mockImplementation(async ({ month }: { month: string }) => ({
      period: { month, revision: 0, locked: false, latest_lock: '', available: true,
        inbound_day: 28, outbound_day: 28, hkd_to_cny: null, budget_amount: null, budget_currency: 'CNY' },
      can_manage: false, summary: [], warehouse: [], from_date: month + '-01', to_date: month + '-28', version: 'test',
    })),
  } }
})
vi.mock('@/api/fabricCutover', async importOriginal => {
  const actual = await importOriginal<typeof import('@/api/fabricCutover')>()
  return { ...actual, fabricCutoverApi: {
    ...actual.fabricCutoverApi,
    history: vi.fn().mockResolvedValue({ can_import: true, history: [] }),
    batch: vi.fn().mockResolvedValue({ source_no: '原始清单', missing: [], rows: [], visible_total: 0 }),
  } }
})
vi.mock('@/api/fabricInventorySetup', () => ({ fabricInventorySetupApi: { workspace: vi.fn().mockResolvedValue({ openings: [], counts: [], permissions: { read: true, operate: true, correct: false } }) } }))
vi.mock('@/api/fabricSpoolFlow', () => ({ flowApi: {
  monthly: vi.fn().mockResolvedValue({ suppliers: { rows: [] }, recipients: { rows: [] } }),
  load: vi.fn().mockResolvedValue({ totals: { full: 0, outside: 0, empty: 0, due: 0 }, entries: [], recipients: [], suppliers: [], can_operate: true }),
} }))
vi.mock('@/api/fabricSpools', () => ({ fabricSpoolApi: {
  ledger: vi.fn().mockResolvedValue({ revision: 0, outstanding: 0, entries: [], parties: [], can_operate: true }),
} }))
vi.mock('@/api/fabricCustomerInventory', () => ({ unassignedCustomer: '未注明客户', fabricCustomerInventoryApi: {
  report: vi.fn().mockResolvedValue({ groups: [], units: [], options: { customers: [], currencies: [], locations: [], warehouses: [] }, batch_count: 0, version: 'test' }),
} }))
let wrapper: VueWrapper | undefined
beforeAll(async () => {
  await Promise.all([import('../WarehouseShell.vue'), import('../WarehousePage.vue')])
}, 60_000)
beforeEach(() => {
  can.mockReset().mockReturnValue(true)
  shellAuth.currentUser={id:'warehouse'}
  shellAuth.authorizationVersion=1
  vi.spyOn(http, 'get').mockImplementation(async (url: string) => ({
    data: url.endsWith('/fabric/dashboard-summary') ? {
      month:'2026-12', budget:null, budget_ready:false, can_manage_budget:false,
      receipts:{priced:[],unpriced:[],unpriced_count:0},
      subcontract:{total:0,outside:0,late:0,waiting:0,items:[]},
    } : url.endsWith('/approvals') ? {items:[]} : {revision:0,requests:[],deliveries:[]}
  }))
  vi.mocked(warehouseOperationsApi.workspace).mockReset().mockResolvedValue({ revision:0,stock:[],documents:[],order_progress:[],permissions:{ read:true,operate:true,quality:false,correct:false } })
  vi.spyOn(window, 'scrollTo').mockImplementation(() => {})
  vi.mocked(warehouseOperationsApi.post).mockClear()
  vi.mocked(warehouseOperationsApi.semiDocuments).mockReset().mockResolvedValue({
    page: 1, page_size: 50, revision: 0, rows: [], related: [], total: 0, actors: [], permissions: readonlyPermissions,
  })
})
afterEach(() => { wrapper?.unmount(); wrapper = undefined; document.body.innerHTML = ''; vi.restoreAllMocks() })

async function open(path: string) {
  const router = createRouter({ history: createMemoryHistory(), routes: [
    ...warehouseOperationsRoutes,
    { path: WAREHOUSE_HOME, component: { template: '<div>仓管首页</div>' } },
  ] })
  await router.push(path)
  await router.isReady()
  wrapper = mount(RouterView, { attachTo: document.body, global: { plugins: [router,createPinia()] } })
  await flushPromises()
  return router
}

async function chooseMenu(row: DOMWrapper<Element>, label: string, absent?: string) {
  await row.get('[aria-haspopup="menu"]').trigger('keydown', { key: 'ArrowDown' })
  await flushPromises()
  const body = new DOMWrapper(document.body)
  const options = body.findAll('[role="menuitem"]')
  if (absent) expect(options.map(option => option.text())).not.toContain(absent)
  const item = options.find(option => option.text() === label)
  expect(item, label).toBeDefined()
  await item!.trigger('click')
  await flushPromises()
}

describe('warehouse framework navigation', () => {
  const inventory = WAREHOUSE_HOME + '/fabric-warehouse/inventory?factory=huakang-c&view='
  it('keeps both initialization links and switches without leaking the previous batch', async () => {
    const router = await open(inventory + 'cutover')
    expect(wrapper!.get('.warehouse-tabs [aria-pressed=true]').text()).toBe('初始化管理')
    expect(wrapper!.get('[aria-label="初始化管理"] [aria-pressed=true]').text()).toBe('活账切账')
    await wrapper!.get('.warehouse-tabs [aria-pressed=true]').trigger('click')
    await flushPromises()
    expect(router.currentRoute.value.query.view).toBe('cutover')
    await wrapper!.get('[aria-label="初始化管理"] button').trigger('click')
    await flushPromises()
    expect(wrapper!.get('.setup-heading h2').text()).toBe('期初库存')
    expect(wrapper!.find('.fabric-cutover').exists()).toBe(false)
    await router.push(inventory + 'opening&opening=source-1')
    await wrapper!.get('[aria-label="初始化管理"]').findAll('button')[1]!.trigger('click')
    await flushPromises()
    expect(router.currentRoute.value.query.opening).toBeUndefined()
    expect(wrapper!.get('.fabric-cutover h2').text()).toBe('活账切账')
  })
  it('hides initialization on desktop, mobile and in help for daily operators and blocks old management URLs', async () => {
    can.mockImplementation(code => ['fabric_operations:read', 'fabric_operations:operate', 'fabric_warehouse:read'].includes(code))
    const router = await open(inventory + 'opening')
    for (const id of ['opening','cutover']) {
      await router.push(inventory + id)
      await flushPromises()
      expect(router.currentRoute.value.query.view).toBe('stock')
      expect(wrapper!.find('.fabric-cutover, .inventory-setup').exists()).toBe(false)
      for (const selector of ['.warehouse-tabs', '[aria-label="选择业务分区"]']) {
        expect(wrapper!.get(selector).text()).not.toMatch(/初始化管理|期初库存|活账切账/)
        expect(wrapper!.get(selector).text()).toContain('库存盘点')
      }
    }
    await wrapper!.get('[aria-label="打开仓库使用说明"]').trigger('click')
    await flushPromises()
    expect(document.body.textContent).not.toMatch(/打开期初库存|打开活账切账/)
  })
  it('limits setup to the permission granted in Huakang C and leaves linked records read-only', async () => {
    can.mockImplementation((code, factory, department) => factory === 'huakang-c' && department === 'pmc-warehouse' && code !== 'fabric_operations:master')
    const router = await open(inventory + 'opening')
    expect(wrapper!.get('.warehouse-tabs [aria-pressed=true]').text()).toBe('初始化管理')
    expect(wrapper!.find('[aria-label="初始化管理"]').exists()).toBe(false)
    await router.push(inventory + 'cutover')
    await flushPromises()
    expect(router.currentRoute.value.query.view).toBe('stock')
  })
  it('opens only the linked record for readers without offering initialization tools', async () => {
    can.mockImplementation(code => code === 'fabric_operations:read')
    const router = await open(inventory + 'opening&opening=existing')
    await flushPromises()
    expect(wrapper!.get('.inventory-setup').text()).toContain('仅查看原始导入凭证')
    expect(wrapper!.find('input[type=file]').exists()).toBe(false)
    expect(wrapper!.text()).not.toContain('下载期初模板')
    await router.push(inventory + 'cutover&cutover_batch=existing')
    await flushPromises()
    expect(wrapper!.get('.cutover-results').text()).toContain('原始清单')
    expect(wrapper!.text()).not.toMatch(/下载四类模板|返回切账|提交工作簿预览/)
    expect(wrapper!.get('.warehouse-tabs').text()).not.toContain('初始化管理')
  })

  it('isolates fabric activity search from the semi-finished shell search', async () => {
    const router = await open(`${WAREHOUSE_HOME}/fabric-warehouse/activity?factory=huakang-c&view=all`)
    expect(wrapper!.get('h1').classes()).toContain('sr-only')
    expect(wrapper!.find('.warehouse-page-heading').exists()).toBe(false)
    expect(wrapper!.find('.fabric-activity-log input[type=search]').exists()).toBe(false)
    await wrapper!.get('[aria-label="查找布料仓操作日志"]').setValue('查找原单')
    await router.push(`${WAREHOUSE_HOME}/fabric-warehouse/exceptions?factory=huakang-c`); await flushPromises()
    expect(wrapper!.get<HTMLInputElement>('[aria-label="查找异常单据与物料"]').element.value).toBe('')
    await router.push(`${WAREHOUSE_HOME}/fabric-warehouse/activity?factory=huakang-c`); await flushPromises()
    expect(wrapper!.get<HTMLInputElement>('[aria-label="查找布料仓操作日志"]').element.value).toBe('查找原单')
    await router.push(`${WAREHOUSE_HOME}/semi-finished-warehouse/activity?factory=huakang-c`); await flushPromises()
    expect(wrapper!.find('.fabric-activity-log').exists()).toBe(false)
    expect(wrapper!.find('[aria-label="搜索半成品仓"]').exists()).toBe(true)
    expect(wrapper!.find('[aria-label="查找仓库收发"]').exists()).toBe(false)
  }, 20000)
  it('distinguishes review of posted differences from approval and receipt correction', async () => {
    const router = await open(`${WAREHOUSE_HOME}/fabric-warehouse/exceptions?factory=huakang-c&view=count-reviews`)
    const help = () => wrapper!.get('.fabric-receiving-help-content').text()
    expect(help()).toContain('复核不再调整库存')
    expect(help()).not.toContain('录错入库')
    await router.push(`${WAREHOUSE_HOME}/fabric-warehouse/exceptions?factory=huakang-c&view=differences`)
    await flushPromises()
    expect(help()).toContain('录错入库')
    expect(help()).not.toContain('已入账的盘差')
  })
  it('falls back from the retired fabric missing-data view and keeps exception search separate from inventory', async () => {
    const router = await open(`${WAREHOUSE_HOME}/fabric-warehouse/exceptions?factory=huakang-c&view=missing`)
    expect(wrapper!.findAll('.warehouse-tabs button').map(button => button.text())).toEqual(['单据更正', '盘差复核', '受限库存'])
    expect(wrapper!.get('.warehouse-tabs button[aria-pressed=true]').text()).toBe('单据更正')
    expect(wrapper!.find('[aria-label="查找仓库收发"]').exists()).toBe(false)
    await wrapper!.get('[aria-label="查找异常单据与物料"]').setValue('冲销原因')
    await router.push(`${WAREHOUSE_HOME}/fabric-warehouse/exceptions?factory=huakang-c&view=holds`); await flushPromises()
    expect(wrapper!.find('.stock-search').exists()).toBe(false)
    expect(wrapper!.get<HTMLInputElement>('[aria-label="查找异常单据与物料"]').element.value).toBe('冲销原因')
    await router.push(`${WAREHOUSE_HOME}/fabric-warehouse/inventory?factory=huakang-c&view=stock`); await flushPromises()
    expect(wrapper!.get<HTMLInputElement>('[aria-label="查找库存物料与单据"]').element.value).toBe('')
    await router.push(`${WAREHOUSE_HOME}/semi-finished-warehouse/exceptions?factory=huakang-c&view=missing`); await flushPromises()
    expect(wrapper!.findAll('.warehouse-tabs button').map(button => button.text())).toEqual(['单据更正', '不良与返修', '受限库存'])
    expect(router.currentRoute.value.query.view).toBe('differences')
  })
  it('restores the mobile view after cancelling a dirty master dialog navigation', async () => {
    const router = await open(`${WAREHOUSE_HOME}/fabric-warehouse/master?factory=huakang-c&view=locations`)
    await wrapper!.findAll('button').find(button => button.text().includes('添加仓库'))!.trigger('click'); await flushPromises()
    const body = new DOMWrapper(document.body)
    await body.get('[aria-label="仓库名称"]').setValue('未保存仓库')
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    await wrapper!.get('[aria-label="选择业务分区"]').setValue('partners'); await flushPromises()
    expect(confirm).toHaveBeenCalled()
    expect(router.currentRoute.value.query.view).toBe('locations')
    expect(wrapper!.get<HTMLSelectElement>('[aria-label="选择业务分区"]').element.value).toBe('locations')
    confirm.mockReturnValue(true)
    await body.findAll('button').find(button => button.text() === '关闭')!.trigger('click'); await flushPromises()
    await wrapper!.get('[aria-label="选择业务分区"]').setValue('partners'); await flushPromises()
    expect(wrapper!.get('fieldset').attributes('disabled')).toBeUndefined()
  })
  it.each(['invalid', 'delivery-scan'])('keeps the fabric header search aligned with fallback and remembered receipt views: %s', async view => {
    const router = await open(`${WAREHOUSE_HOME}/fabric-warehouse/receipts?factory=huakang-c&view=${view}`)
    expect(wrapper!.find('.fabric-header-search input').exists()).toBe(true)
    expect(wrapper!.get('.warehouse-tabs button[aria-pressed=true]').text()).toBe('待收料')
    expect(wrapper!.find('input[aria-label="采购单号筛选"]').exists()).toBe(false)
    await router.push(`${WAREHOUSE_HOME}/fabric-warehouse/receipts?factory=huakang-c&view=history`); await flushPromises()
    expect(wrapper!.get('.fabric-header-search input').attributes('aria-label')).toBe('查找实际入库记录')
    expect(wrapper!.find('.receipt-records-search').exists()).toBe(false)
    await router.push(`${WAREHOUSE_HOME}/fabric-warehouse/receipts?factory=huakang-c`); await flushPromises()
    expect(wrapper!.get('.fabric-header-search input').attributes('aria-label')).toBe('查找实际入库记录')
    await router.push(`${WAREHOUSE_HOME}/fabric-warehouse/receipts?factory=huakang-c&view=import-review&source=all`); await flushPromises()
    expect(wrapper!.find('.fabric-header-search input').exists()).toBe(true)
    await router.push(`${WAREHOUSE_HOME}/semi-finished-warehouse/receipts?factory=huakang-c`); await flushPromises()
    expect(wrapper!.get('.fabric-header-search input').attributes('aria-label')).toBe('搜索半成品仓')
  })
  it('serves all fabric closing searches from the shell and carries the customer filter in the records URL', async () => {
    const path = WAREHOUSE_HOME + '/fabric-warehouse/closing'
    const router = await open(path + '?factory=huakang-c')
    const search = () => wrapper!.get<HTMLInputElement>('.fabric-header-search input')
    expect(search().attributes('placeholder')).toBe('物料 / 往来方 / 单据')
    await search().setValue('旧收发单号')

    for (const view of ['reconciliation', 'recipients', 'customer-inventory']) {
      await router.push({ path, query: { factory: 'huakang-c', view } })
      await flushPromises()
      expect(search().attributes('placeholder')).toBe(view === 'customer-inventory' ? '物料编码或名称' : '物料 / 往来方 / 单据')
      expect(search().element.value).toBe('')
      await search().setValue('不同查询口径')
    }
    expect(wrapper!.find('.customer-filters input[type=search]').exists()).toBe(false)

    await router.push({ path, query: { factory: 'huakang-c', view: 'records', customer_search: '凭证回跳客户' } })
    await flushPromises()
    expect(search().attributes('placeholder')).toBe('客户名称')
    expect(search().element.value).toBe('凭证回跳客户')
    expect(wrapper!.find('input[name=customer_search]').exists()).toBe(false)
    await search().setValue('新客户')
    await flushPromises()
    expect(router.currentRoute.value.query.customer_search).toBe('新客户')

    await router.push({ path, query: { ...router.currentRoute.value.query, view: 'monthly' } })
    await flushPromises()
    expect(search().element.value).toBe('')
    await router.push(WAREHOUSE_HOME + '/semi-finished-warehouse/closing?factory=huakang-c')
    await flushPromises()
    expect(wrapper!.find('.fabric-header-search input').exists()).toBe(false)
    expect(wrapper!.get('.warehouse-table-heading h2').text()).toBe('收发存月报')
  })

  it('shows fabric dashboard counting rules in the guide and keeps document previews off the dashboard', async () => {
    await open(`${WAREHOUSE_HOME}/fabric-warehouse/overview?factory=huakang-c&view=pending`)
    expect(wrapper!.get('[data-yl-help="fabric-warehouse.guide"]').attributes('aria-label')).toBe('打开仓库使用说明')
    const dashboard = wrapper!.get('.fabric-dashboard')
    expect(dashboard.findAll('article h3').map(title => title.text())).toEqual(['采购追货', '供应商送货待入库', '领料申请', '委外加工待办'])
    expect(dashboard.text()).toContain('当前库存结存')
    expect(dashboard.text()).not.toContain('从采购追货到收发对账')
    expect(dashboard.text()).not.toMatch(/统计口径|查看单据字段样式|预览收料单|预览发料单|预览库存详情/)
    const trigger = wrapper!.get<HTMLButtonElement>('[aria-label="打开仓库使用说明"]')
    trigger.element.focus()
    await trigger.trigger('click')
    const body = new DOMWrapper(document.body)
    await vi.waitFor(() => expect(body.find('.fabric-guide-dialog').exists()).toBe(true))
    const dialog = body.get('.fabric-guide-dialog[role="dialog"]')
    await dialog.get('[aria-label="查找教程步骤"]').setValue('统计口径')
    expect(dialog.text()).toContain('每天先看工作看板')
    expect(dialog.text()).toContain('工作看板统计口径')
    expect(dialog.text()).toContain('两项不能相加作为订单总数')
    expect(dialog.findAll('.fabric-guide-chapter')).toHaveLength(1)
    await dialog.get('[aria-label="关闭使用教程"]').trigger('click')
    await flushPromises()
    expect(body.find('.fabric-guide-dialog').exists()).toBe(false)
    expect(document.activeElement).toBe(trigger.element)
  })

  it('routes the fabric guide and keeps all 22 semi destinations searchable by the job on hand', async () => {
    const router = await open(`${WAREHOUSE_HOME}/fabric-warehouse/overview?factory=huakang-c`)
    const body = new DOMWrapper(document.body)
    await wrapper!.get('[aria-label="打开仓库使用说明"]').trigger('click')
    await vi.waitFor(() => expect(body.find('.fabric-guide-dialog').exists()).toBe(true))
    await body.findAll('#fabric-guide-monthly .fabric-guide-destinations button').find(b=>b.text().includes('打开客户库存汇总'))!.trigger('click')
    await flushPromises()
    expect(body.find('.fabric-guide-dialog').exists()).toBe(false)
    expect(router.currentRoute.value.path).toBe(`${WAREHOUSE_HOME}/fabric-warehouse/closing`)
    expect(router.currentRoute.value.query).toMatchObject({ factory: 'huakang-c', view: 'customer-inventory' })
    await router.push(`${WAREHOUSE_HOME}/semi-finished-warehouse/overview?factory=huakang-c`)
    await flushPromises()
    await wrapper!.get('[aria-label="打开仓库使用说明"]').trigger('click')
    await flushPromises()
    const guide=body.get('.warehouse-guide[role="dialog"]')
    expect(guide.text()).toContain('半成品仓使用说明')
    expect(guide.text()).not.toMatch(/尚待建设|尚未开放|查看单据字段样式/)
    expect(guide.findAll('a')).toHaveLength(22)
    await guide.get('[aria-label="查找仓库使用说明"]').setValue('费用 争议')
    expect(guide.get('[aria-expanded=true]').text()).toContain('账单')
    await guide.get('[aria-label="查找仓库使用说明"]').setValue('月结 锁账')
    expect(guide.findAll('a').some(link=>link.text().includes('月结记录'))).toBe(true)
    await guide.get('[aria-label="查找仓库使用说明"]').setValue('领料 关闭未发')
    expect(guide.findAll('a')).toHaveLength(1)
    expect(guide.get('a').text()).toContain('领料申请')
    expect(guide.get('[aria-expanded=true]').text()).toContain('余量')
    await guide.get('a').trigger('click')
    await flushPromises()
    expect(router.currentRoute.value.query.view).toBe('pending-issues')
    expect(body.find('.semi-guide').exists()).toBe(false)
    await wrapper!.get('[aria-label="打开仓库使用说明"]').trigger('click')
    await flushPromises()
    const next=body.get('.semi-guide')
    expect(next.get('[aria-expanded=true]').text()).toContain('余量')
    expect(next.get('[aria-current=page]').text()).toContain('领料申请')
    expect(next.get<HTMLInputElement>('[aria-label="查找仓库使用说明"]').element.value).toBe('')
    await next.get('[aria-label="关闭使用说明"]').trigger('click')
    await flushPromises()
    expect(body.find('.fabric-guide-dialog').exists()).toBe(false)
  })

  it('previews entered receipt details without posting, protects dismissal and clears discarded values', async () => {
    await open(`${WAREHOUSE_HOME}/fabric-warehouse/receipts?factory=huakang-c`)
    const body = new DOMWrapper(document.body)
    const previewButton = () => wrapper!.findAll('button').find(button => button.text() === '预览收料单')!
    await previewButton().trigger('click'); await flushPromises()
    await body.get('input[aria-label="物料编码"]').setValue('000123')
    await body.get('input[aria-label="本次实收数量"]').setValue('12.5')
    await body.findAll('button').find(button => button.text() === '查看填写内容')!.trigger('click')
    expect(body.get('[role="dialog"]').text()).toContain('000123')
    expect(body.get('[role="dialog"]').text()).toContain('12.5')
    expect(body.get('[role="dialog"]').text()).toContain('不生成正式单据')
    expect(api.apply).not.toHaveBeenCalled()
    await body.get('[aria-label="关闭单据预览"]').trigger('click')
    expect(body.get('[role="alert"]').text()).toContain('清空')
    await body.findAll('button').find(button => button.text() === '继续查看')!.trigger('click')
    expect(body.get('[role="dialog"]').text()).toContain('000123')
    await body.get('[aria-label="关闭单据预览"]').trigger('click')
    await body.findAll('button').find(button => button.text() === '关闭并清空')!.trigger('click'); await flushPromises()
    expect(body.find('[role="dialog"]').exists()).toBe(false)
    await previewButton().trigger('click'); await flushPromises()
    expect(body.get<HTMLInputElement>('input[aria-label="物料编码"]').element.value).toBe('')
  })

  it('guards a filled fabric preview and opens the real semi-finished receipt form after leaving', async () => {
    const router = await open(`${WAREHOUSE_HOME}/fabric-warehouse/receipts?factory=huakang-c`)
    const body = new DOMWrapper(document.body)
    await wrapper!.findAll('button').find(button => button.text() === '预览收料单')!.trigger('click'); await flushPromises()
    await body.get('input[aria-label="物料编码"]').setValue('FAB-001')
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    const destination = `${WAREHOUSE_HOME}/semi-finished-warehouse/receipts?factory=huakang-c&view=history`
    await router.push(destination); await flushPromises()
    expect(router.currentRoute.value.path).toContain('/fabric-warehouse/receipts')
    expect(body.get<HTMLInputElement>('input[aria-label="物料编码"]').element.value).toBe('FAB-001')
    confirm.mockReturnValue(true)
    await router.push(destination); await flushPromises()
    expect(body.find('[role="dialog"]').exists()).toBe(false)
    expect(wrapper!.text()).not.toContain('查看单据字段样式')
    await wrapper!.findAll('button').find(button => button.text() === '无单入库')!.trigger('click'); await flushPromises()
    const form = body.get('#f2-flow-form')
    expect(form.get<HTMLInputElement>('input[aria-label="第 1 行产品编码"]').element.value).toBe('')
    expect(form.get('input[aria-label="第 1 行工序"]').exists()).toBe(true)
    expect(api.apply).not.toHaveBeenCalled()
  })

  it('guards route changes when only a repeatable receipt batch row is filled', async () => {
    const router = await open(`${WAREHOUSE_HOME}/fabric-warehouse/receipts?factory=huakang-c`)
    const body = new DOMWrapper(document.body)
    await wrapper!.findAll('button').find(button => button.text() === '预览收料单')!.trigger('click'); await flushPromises()
    await body.get('fieldset[aria-label="分仓明细 1"] input[aria-label="批次编号"]').setValue('LOT-0001')
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    const destination = `${WAREHOUSE_HOME}/fabric-warehouse/inventory?factory=huakang-c`
    await router.push(destination); await flushPromises()
    expect(confirm).toHaveBeenCalledOnce()
    expect(router.currentRoute.value.path).toContain('/receipts')
    expect(body.get<HTMLInputElement>('input[aria-label="批次编号"]').element.value).toBe('LOT-0001')
    confirm.mockReturnValue(true)
    await router.push(destination); await flushPromises()
    expect(body.find('[role="dialog"]').exists()).toBe(false)
    expect(api.apply).not.toHaveBeenCalled()
  })

  it('retains an explicitly entered zero and protects a numeric-only preview from accidental dismissal', async () => {
    await open(`${WAREHOUSE_HOME}/fabric-warehouse/receipts?factory=huakang-c`)
    const body = new DOMWrapper(document.body)
    await wrapper!.findAll('button').find(button => button.text() === '预览收料单')!.trigger('click'); await flushPromises()
    await body.get('input[aria-label="本次实收数量"]').setValue('0')
    await body.findAll('button').find(button => button.text() === '查看填写内容')!.trigger('click')
    const term = body.findAll('dt').find(row => row.text() === '本次实收数量')!
    expect(term.element.nextElementSibling?.textContent).toBe('0')
    await body.get('[aria-label="关闭单据预览"]').trigger('click')
    expect(body.get('[role="alert"]').text()).toContain('清空')
    expect(api.apply).not.toHaveBeenCalled()
  })

  it.each(WAREHOUSES)('$title opens all sections and subviews without implying posted business data', async warehouse => {
    const router = await open(`${WAREHOUSE_HOME}/${warehouse.id}?factory=huakang-c`)
    expect(router.currentRoute.value.path).toBe(warehousePath(warehouse))
    expect(router.currentRoute.value.meta.requiresAuth).toBe(true)
    expect(wrapper!.findAll('.warehouse-rail a')).toHaveLength(warehouse.sections.length)
    for (const section of warehouse.sections) {
      await wrapper!.findAll('.warehouse-rail a').find(link => link.text() === section.title)!.trigger('click')
      await flushPromises()
      expect(wrapper!.get('h1').text()).toBe(section.title)
      for (const [index, view] of section.views.entries()) {
        if (wrapper!.find('.fabric-dashboard, .semi-dashboard').exists()) {
          expect(wrapper!.text()).toContain('今日待办')
          expect(wrapper!.find('.warehouse-operations-live').exists()).toBe(false)
          continue
        }
        if (section.views.length > 1) {
          if (view.id === 'cutover') await wrapper!.get('[aria-label="初始化管理"]').findAll('button').find(b => b.text() === view.title)!.trigger('click')
          else if (warehouse.id === 'fabric-warehouse' && ['inventory','master'].includes(section.path)) await wrapper!.get('[aria-label="选择业务分区"]').setValue(view.id)
          else await wrapper!.findAll('.warehouse-tabs button')[index]!.trigger('click')
          await flushPromises()
        }
        if (wrapper!.find('.fabric-procurement').exists()) {
          if (view.id === 'pending') {
            expect(wrapper!.text()).toContain('按供应商和物料查看待收与复期')
            expect(wrapper!.get('[aria-label="采购常用操作"]').text()).toContain('快捷入库')
          } else {
            expect(wrapper!.text()).toContain('采购历史不增加库存')
          }
          expect(wrapper!.find('fieldset[disabled]').exists()).toBe(false)
          continue
        }
        if (wrapper!.find('.fabric-subcontract').exists()) {
          expect(wrapper!.get('.fabric-subcontract').attributes('aria-label')).toBe(view.id === 'processors' ? '加工厂资料' : '布料仓委外加工')
          continue
        }
        if (wrapper!.find('.fabric-activity-log').exists()) {
          expect(wrapper!.get('.activity-heading h2').text()).toBe('操作日志')
          expect(wrapper!.text()).toContain('暂无操作日志')
          continue
        }
        if (wrapper!.find('.semi-closing').exists()) {
          expect(wrapper!.get('.semi-closing h2').text()).toBe(view.title)
          expect(wrapper!.find('[aria-label="月结核对月份"]').exists()).toBe(true)
          expect(wrapper!.find('fieldset[disabled]').exists()).toBe(false)
          continue
        }
        if (wrapper!.find('.warehouse-operations-live').exists()) {
          expect(wrapper!.text()).toMatch(/暂无|还没有实际入库记录/)
          expect(wrapper!.find('tbody tr').exists()).toBe(false)
          continue
        }
        if (wrapper!.find('.fabric-receiving-records').exists()) {
          expect(wrapper!.text()).toContain('期初、退料、调仓和盘点不计入本页')
          expect(wrapper!.text()).toContain('还没有实际入库记录')
          continue
        }
        if (warehouse.id === 'fabric-warehouse' && view.id === 'reasons') {
          const settings = wrapper!.get('.fc-settings')
          expect(settings.get('h2').text()).toBe(view.title)
          expect(settings.text()).toContain('暂无匹配原因')
          expect(settings.text()).toContain('新增原因')
          expect(settings.findAll('tbody tr')).toHaveLength(0)
          continue
        }
        if (wrapper!.find('.reference-book').exists()) {
          expect(wrapper!.get('.reference-book h2').text()).toBe(view.title)
          continue
        }
        if (wrapper!.find('.fabric-master-workspace').exists()) {
          expect(wrapper!.text()).toContain('基础资料已启用')
          expect(wrapper!.findAll('button').some(button => button.text().includes(view.id === 'locations' ? '添加仓库' : '新增资料'))).toBe(true)
          continue
        }
        if (wrapper!.find('.fabric-source-placeholder').exists()) {
          expect(wrapper!.text()).toContain('待接入')
          continue
        }
        if (wrapper!.find('.semi-catalog').exists()) {
          expect(wrapper!.get('.semi-catalog h2').text()).toBe(view.id==='items'?'产品资料':view.title)
          expect(wrapper!.get('.semi-catalog').text()).toContain('暂无')
          // Operating permission alone must not permit master-data changes.
          expect(wrapper!.findAll('.semi-catalog button').some(button => button.text().startsWith('新增'))).toBe(false)
          continue
        }
        if (wrapper!.find('.inventory-setup').exists()) {
          expect(wrapper!.get('.setup-heading h2').text()).toBe(view.id === 'stocktake' ? '盘点记录' : view.title)
          expect(wrapper!.text()).not.toContain('当前栏目尚待建设')
          continue
        }
        if (wrapper!.find('.fabric-order-summary').exists()) {
          expect(wrapper!.get('.fabric-order-summary h2').text()).toBe(view.title)
          expect(wrapper!.text()).toContain('当前条件下没有已登记记录')
          expect(wrapper!.get('.order-modes').text()).toContain('调整明细')
          continue
        }
        if (view.id === 'cutover') {
          expect(warehouse.id).toBe('fabric-warehouse')
          expect(wrapper!.get('.fabric-cutover h2').text()).toBe(view.title)
          expect(wrapper!.findAll('button').map(button => button.text())).toContain('下载四类模板')
          expect(wrapper!.text()).toContain('暂无已入账批次')
          expect(wrapper!.find('input[type=file]').exists()).toBe(true)
          continue
        }
        if (view.id === 'spools') {
          expect(warehouse.id).toBe('fabric-warehouse')
          expect(wrapper!.get('[aria-label="线筒借还"] h2').text()).toBe('线筒借还')
          expect(wrapper!.text()).toContain('暂无收线记录')
          expect(wrapper!.find('form[aria-label="登记线筒借还"]').exists()).toBe(false)
          continue
        }
        if (view.id === 'spool-monthly') {
          expect(warehouse.id).toBe('fabric-warehouse')
          expect(wrapper!.get('[aria-label="线筒月报"] h2').text()).toBe('线筒月报')
          expect(wrapper!.text()).toContain('本月没有线筒往来或结余')
          expect(wrapper!.text()).not.toContain('对账说明')
          expect(wrapper!.get('.fabric-header-search input').attributes('placeholder')).toBe('供应商 / 领用方')
          continue
        }
        if (wrapper!.find('.fabric-monthly').exists()) {
          expect(wrapper!.get('.fabric-monthly h2').text()).toBe(view.title)
          expect(wrapper!.text()).toContain('本账期实时数量核对')
          expect(wrapper!.text()).toContain('已纳入裁床领料实发')
          expect(wrapper!.find('.warehouse-empty').exists()).toBe(false)
          continue
        }
        if (wrapper!.find('.customer-inventory').exists()) {
          expect(warehouse.id).toBe('fabric-warehouse')
          expect(wrapper!.get('.customer-inventory h2').text()).toBe(view.title)
          expect(wrapper!.text()).toContain('当前筛选没有在库批次')
          continue
        }
        if (warehouse.id === 'fabric-warehouse' && view.id === 'records') {
          expect(wrapper!.find('input[placeholder="月结记录搜索 · 待接入"]').exists()).toBe(false)
          const close = wrapper!.get('section[aria-label="月底交账"]')
          expect(close.get('h2').text()).toBe('月底交账')
          expect(close.text()).toContain('本账期暂无已计价库存流水')
          const fx = close.get('select[name="report_currency"]')
          expect(fx.findAll('option').map(o => o.attributes('value'))).toEqual(['', 'HKD', 'USD'])
          await fx.setValue('USD')
          expect(close.text()).toContain('填写本月美元汇率')
          expect(close.findAll('button').find(button => button.text() === '导出交账套件')!.attributes('disabled')).toBeUndefined()
          expect(close.findAll('button').some(button => button.text() === '锁定本月')).toBe(false)
          continue
        }
        expect(wrapper!.get('.warehouse-table-heading h2, .stock-heading h2').text()).toBe(view.title)
        expect(wrapper!.findAll('th').map(th => th.text())).toEqual(view.columns)
        expect(wrapper!.get('.warehouse-empty').text()).toContain('不代表实际数量为零')
        for (const button of wrapper!.findAll('.warehouse-actions button')) expect(button.attributes('disabled')).toBeDefined()
      }
    }
    await wrapper!.get('.warehouse-back').trigger('click')
    await flushPromises()
    expect(router.currentRoute.value.fullPath).toBe(`${WAREHOUSE_HOME}?factory=huakang-c`)
  })

  it('concentrates fabric receiving in four tabs with optional scanning from pending receipts', async () => {
    await open(`${WAREHOUSE_HOME}/fabric-warehouse/receipts?factory=huakang-c`)
    expect(wrapper!.findAll('.warehouse-rail a')).toHaveLength(7)
    expect(wrapper!.findAll('.warehouse-rail a').map(link => link.text())).not.toContain('订单管理')
    expect(wrapper!.findAll('.warehouse-tabs button').map(button => button.text())).toEqual(['订单导入', '待收料', '入库记录', '采购接口'])
    expect(wrapper!.get('.warehouse-tabs button[aria-pressed=true]').text()).toBe('待收料')
    const menuTrigger = wrapper!.findAll('button').find(button => button.text() === '快捷入库')!
    expect(menuTrigger.attributes('aria-expanded')).toBe('false')
    await menuTrigger.trigger('keydown', { key: 'ArrowDown' }); await flushPromises()
    const entryLinks = new DOMWrapper(document.body).findAll('a[role="menuitem"]')
    expect(entryLinks.map(link => [link.text(), link.attributes('href')])).toEqual([
      ['扫码入库', '/modules/pmc-warehouse/material-handover?factory=huakang-c&tab=scan'],
      ['送货单入库', '/modules/pmc-warehouse/material-handover?factory=huakang-c&tab=documents'],
    ])
    expect(api.apply).not.toHaveBeenCalled()
    expect(api.lines).toHaveBeenLastCalledWith('PENDING', '', 0, 'OUTSTANDING', expect.objectContaining({ sort: 'OVERDUE' }))
    await wrapper!.findAll('.warehouse-tabs button').find(button => button.text() === '订单导入')!.trigger('click')
    await flushPromises()
    expect(wrapper!.find('input[type=file]').exists()).toBe(true)
    expect(wrapper!.find('[aria-label="采购常用操作"]').exists()).toBe(false)
    expect(wrapper!.text()).not.toContain('查看未齐料与变更提醒')
    expect(wrapper!.get('.fabric-import-archive').attributes('open')).toBeUndefined()
    await wrapper!.get('.fabric-import-archive summary').trigger('click')
    await wrapper!.findAll('.fabric-import-lookups a').find(link => link.text() === '查找全部采购资料')!.trigger('click')
    await flushPromises()
    expect(wrapper!.get('.warehouse-table-heading h2, .stock-heading h2').text()).toBe('已导入采购订单')
    expect(api.lines).toHaveBeenLastCalledWith('ALL', '', 0, undefined, expect.any(Object))
    await wrapper!.findAll('.warehouse-tabs button').find(button => button.text() === '订单导入')!.trigger('click')
    await flushPromises()
    expect(wrapper!.find('input[type=file]').exists()).toBe(true)
    await wrapper!.get('.fabric-import-archive summary').trigger('click')
    await wrapper!.findAll('.fabric-import-lookups a').find(link => link.text() === '采购表已回料记录')!.trigger('click')
    await flushPromises()
    expect(api.lines).toHaveBeenLastCalledWith('RETURNED', '', 0, undefined, expect.any(Object))
    expect(wrapper!.get('.warehouse-table-heading h2, .stock-heading h2').text()).toBe('采购表已回料记录')
    expect(wrapper!.get('.warehouse-table-heading p').text()).toContain('不代表仓库实际入库或当前库存')
    await wrapper!.findAll('.warehouse-tabs button').find(button => button.text() === '入库记录')!.trigger('click')
    await flushPromises()
    expect(wrapper!.find('.fabric-procurement').exists()).toBe(false)
    expect(wrapper!.get('.fabric-receiving-records').text()).toContain('实际入库记录')
    expect(receivingApi.receipts).toHaveBeenLastCalledWith('', 0, expect.objectContaining({ sort: 'RECEIPT_DESC' }))
  })

  it.each([
    ['demand', 'pending', undefined, '采购待收料'],
    ['purchases', 'import-review', 'all', '已导入采购订单'],
    ['purchase-history', 'import-review', 'returned', '采购表已回料记录'],
  ])('redirects the former fabric orders view %s to receiving', async (oldView, view, source, title) => {
    const router = await open(`${WAREHOUSE_HOME}/fabric-warehouse/orders?factory=huakang-c&view=${oldView}`)
    expect(router.currentRoute.value.path).toBe(`${WAREHOUSE_HOME}/fabric-warehouse/receipts`)
    expect(router.currentRoute.value.query.factory).toBe('huakang-c')
    expect(router.currentRoute.value.query.view).toBe(view)
    expect(router.currentRoute.value.query.source).toBe(source)
    expect(wrapper!.get('.warehouse-table-heading h2, .stock-heading h2').text()).toBe(title)
  })

  it('keeps the former orders redirect inside the explicit warehouse factory boundary', async () => {
    const router = await open(`${WAREHOUSE_HOME}/fabric-warehouse/orders?factory=huakang-d&view=purchases`)
    expect(router.currentRoute.value.path).toBe(WAREHOUSE_HOME)
    expect(wrapper!.find('.warehouse-shell').exists()).toBe(false)
  })

  it('switches warehouses and resets the selected inventory view', async () => {
    const router = await open(`${WAREHOUSE_HOME}/fabric-warehouse/inventory?factory=huakang-c`)
    await wrapper!.findAll('.warehouse-tabs button').find(button => button.text() === '收发记录')!.trigger('click')
    await flushPromises()
    await wrapper!.get('[aria-label="收发业务类型"]').setValue('ISSUE')
    await flushPromises()
    expect(wrapper!.get('.warehouse-table-heading h2, .stock-heading h2').text()).toBe('收发记录')
    await wrapper!.get(`.warehouse-switch a[href="${WAREHOUSE_HOME}/semi-finished-warehouse/overview?factory=huakang-c"]`).trigger('click')
    await flushPromises()
    expect(wrapper!.get('.warehouse-brand').text()).toContain('半成品仓')
    await router.push(`${WAREHOUSE_HOME}/semi-finished-warehouse/inventory?factory=huakang-c`)
    await flushPromises()
    expect(wrapper!.get('.warehouse-table-heading h2, .stock-heading h2').text()).toBe('库存台账')
    expect(wrapper!.findAll('.warehouse-tabs button').map(item => item.text())).toEqual(['库存台账', '包装交接', '领料申请', '收发记录', '期初库存', '库存盘点'])
    expect(wrapper!.text()).toContain('包装交接')
    expect(wrapper!.findAll('th').map(th => th.text())).toContain('加工状态')
  })

  it('uses one record list while retaining deep links and one header search across views', async () => {
    const router = await open(`${WAREHOUSE_HOME}/fabric-warehouse/inventory?factory=huakang-c&view=transfers`)
    const filters = [
      wrapper!.get('.fabric-header-search input'),
      wrapper!.get('[aria-label="收发业务类型"]'),
      wrapper!.get('[aria-label="收发单据状态"]'),
      wrapper!.get('[aria-label="收发记录排序"]'),
      wrapper!.get('[aria-label="选择业务分区"]'),
    ]
    const filterIds = filters.map(field => field.attributes('id'))
    expect(filterIds.every(Boolean)).toBe(true)
    expect(new Set(filterIds).size).toBe(filters.length)
    expect(filters.map(field => field.attributes('name'))).toEqual(['inventory_q', 'record_kind', 'record_state', 'record_sort', 'warehouse_view'])
    expect(wrapper!.findAll('.warehouse-tabs button').map(button => button.text())).toEqual(['库存台账', '领料申请', '委外加工', '线筒借还', '收发记录', '订单收发汇总', '库存盘点', '初始化管理'])
    expect(wrapper!.get('.warehouse-tabs button[aria-pressed=true]').text()).toBe('收发记录')
    expect(wrapper!.find('.fabric-inventory-record-tabs').exists()).toBe(false)
    expect(wrapper!.get<HTMLSelectElement>('[aria-label="收发业务类型"]').element.value).toBe('TRANSFER')
    expect(wrapper!.get('.warehouse-table-heading h2').text()).toBe('收发记录')
    expect(wrapper!.findAll('[aria-label="选择业务分区"] option').map(option => option.text())).toEqual(['库存台账', '领料申请', '委外加工', '线筒借还', '收发记录', '订单收发汇总', '库存盘点', '初始化管理'])
    expect(wrapper!.find('[aria-label="查找仓库收发"]').exists()).toBe(false)
    await wrapper!.get('.fabric-header-search input').setValue('布料')
    await router.push(`${WAREHOUSE_HOME}/fabric-warehouse/inventory?factory=huakang-c&view=stock`); await flushPromises()
    expect(wrapper!.find('.stock-search').exists()).toBe(false)
    expect(wrapper!.get<HTMLInputElement>('.fabric-header-search input').element.value).toBe('布料')
    expect(wrapper!.find('.fabric-inventory-record-tabs').exists()).toBe(false)
    await router.push(`${WAREHOUSE_HOME}/fabric-warehouse/inventory?factory=huakang-c&view=order-summary`); await flushPromises()
    expect(wrapper!.find('[aria-label="订单收发关键字"]').exists()).toBe(false)
    expect(wrapper!.get<HTMLInputElement>('.fabric-header-search input').element.value).toBe('布料')
    await router.push(`${WAREHOUSE_HOME}/fabric-warehouse/inventory?factory=huakang-c&view=pending-issues`); await flushPromises()
    const heading = wrapper!.get('.warehouse-table-heading')
    expect(wrapper!.get('.warehouse-operation-toolbar .fabric-list-actions').findAll('button').map(button => button.text())).toEqual(['刷新', '同订单配套发料'])
    expect(wrapper!.find('.warehouse-operation-toolbar a[href*="fabric_approval_mode"]').exists()).toBe(false)
    expect(heading.find('a[href*="fabric_approval_mode"]').exists()).toBe(false)
    expect(heading.text()).toContain('多张领料单统一选缸，确认后分别更新进度。')
  })

  it('keeps supervisor approvals off the material request toolbar', async () => {
    vi.mocked(warehouseOperationsApi.workspace).mockResolvedValueOnce({
      revision: 0, stock: [], documents: [], order_progress: [],
      permissions: { read: true, operate: true, quality: false, correct: true, approve_issue: true },
    })
    await open(`${WAREHOUSE_HOME}/fabric-warehouse/inventory?factory=huakang-c&view=pending-issues`)
    const heading = wrapper!.get('.warehouse-table-heading')
    expect(wrapper!.get('.warehouse-operation-toolbar .fabric-list-actions').findAll('button').map(button => button.text())).toEqual(['刷新', '同订单配套发料'])
    expect(wrapper!.find('.warehouse-operation-toolbar a[href*="fabric_approval_mode"]').exists()).toBe(false)
    expect(heading.find('a[href*="fabric_approval_mode=review"]').exists()).toBe(false)
    expect(heading.find('a[href*="fabric_approval_mode=mine"]').exists()).toBe(false)
  })

  it.each([['issues', 'ISSUE'], ['transfers', 'TRANSFER'], ['returns', 'RETURN']])('opens legacy %s as a filter and allows clearing or sharing the selected type', async (oldView, kind) => {
    const router = await open(`${WAREHOUSE_HOME}/fabric-warehouse/inventory?factory=huakang-c&view=${oldView}`)
    expect(wrapper!.get<HTMLSelectElement>('[aria-label="收发业务类型"]').element.value).toBe(kind)
    expect(wrapper!.get('.warehouse-tabs button[aria-pressed=true]').text()).toBe('收发记录')
    await wrapper!.get('[aria-label="收发业务类型"]').setValue('RECEIPT'); await flushPromises()
    expect(router.currentRoute.value.query).toMatchObject({factory:'huakang-c',view:'movements',kind:'RECEIPT'})
    await router.push(`${WAREHOUSE_HOME}/fabric-warehouse/inventory?factory=huakang-c&view=movements&kind=RETURN`); await flushPromises()
    expect(wrapper!.get<HTMLSelectElement>('[aria-label="收发业务类型"]').element.value).toBe('RETURN')
    const reset = wrapper!.findAll('button').find(button => button.text() === '清空筛选')!
    const inventorySearch = wrapper!.get<HTMLInputElement>('[aria-label="查找库存物料与单据"]')
    await inventorySearch.setValue('布料')
    reset.element.focus()
    await reset.trigger('click'); await flushPromises()
    expect(router.currentRoute.value.query.kind).toBeUndefined()
    expect(wrapper!.get<HTMLSelectElement>('[aria-label="收发业务类型"]').element.value).toBe('')
    expect(inventorySearch.element.value).toBe('')
    expect(document.activeElement).toBe(inventorySearch.element)
  })

  it('restores a section view after navigating away and supports refresh, shared URLs and browser back', async () => {
    const router = await open(`${WAREHOUSE_HOME}/semi-finished-warehouse/inventory?factory=huakang-c&view=packaging`)
    expect(wrapper!.get('.warehouse-main h2').text()).toBe('包装交接')
    await wrapper!.findAll('.warehouse-rail a').find(link => link.text() === '收料入库')!.trigger('click')
    await flushPromises()
    await wrapper!.findAll('.warehouse-rail a').find(link => link.text() === '库存管理')!.trigger('click')
    await flushPromises()
    expect(router.currentRoute.value.query.view).toBe('packaging')
    expect(wrapper!.get('.warehouse-main h2').text()).toBe('包装交接')
    await wrapper!.get('.warehouse-mobile-view select').setValue('movements')
    await flushPromises()
    expect(router.currentRoute.value.query.view).toBe('movements')
    router.back()
    await flushPromises()
    expect(wrapper!.get('.warehouse-main h2').text()).toBe('包装交接')
    const sharedUrl = router.currentRoute.value.fullPath
    wrapper!.unmount()
    wrapper = undefined
    await open(sharedUrl)
    expect(wrapper!.get('.warehouse-main h2').text()).toBe('包装交接')
  })

  it('redirects retired order views and clears old records while loading the selected view', async () => {
    const base = `${WAREHOUSE_HOME}/semi-finished-warehouse`
    const document = { id: 'SF-aab123', kind: 'SEMI_RELEASE', business_date: '2026-11-20', sequence: 1, actor_name: '经办',
      data: { source_no: 'FC-01', source_line: '1', production_no: '旧进度生产号', part: '头', item_code: 'AAA', item_name: '车衣头', quantity: '10', unit: '件' } } as WarehouseDocument
    const empty: WarehouseOperationsWorkspace = { revision: 1, stock: [], documents: [], permissions: { read: true, operate: false, quality: false, correct: false } }
    const request = vi.mocked(warehouseOperationsApi.workspace)
    request.mockResolvedValueOnce({ ...empty, documents: [document],
      order_progress: [{ release_id: document.id, received: '0', pending_receipt: '10', extra_received: '0', stock: [], processing: [], packaging: [], document_ids: [] }] })
    const router = await open(`${base}/orders?factory=huakang-c&view=progress`)
    expect(wrapper!.text()).toContain('旧进度生产号')
    let complete!: (value: WarehouseOperationsWorkspace) => void
    request.mockImplementationOnce(() => new Promise(resolve => { complete = resolve }))
    await router.push(`${base}/orders?factory=huakang-c&view=tasks`); await flushPromises()
    expect(wrapper!.text()).toContain('正在读取')
    expect(wrapper!.text()).not.toContain('旧进度生产号')
    complete(empty); await flushPromises()
    expect(wrapper!.text()).toContain('暂无加工任务')
    await router.push(`${base}/orders?factory=huakang-c&view=outsourcing`); await flushPromises()
    expect(router.currentRoute.value.query).toMatchObject({ view: 'processing', processing_lane: 'tasks' })
    expect(wrapper!.findAll('.warehouse-tabs button').map(element => element.text())).toEqual(['放产追货', '放产表导入', '加工交接', '入库记录'])
  })

  it.each([
    ['orders', '', 'receipts', { view: 'pending' }],
    ['orders', '&view=progress', 'receipts', { view: 'pending', receipt_progress: 'all' }],
    ['orders', '&view=progress&receipt_progress=extra', 'receipts', { view: 'pending', receipt_progress: 'extra' }],
    ['orders', '&view=tasks', 'receipts', { view: 'processing', processing_lane: 'tasks' }],
    ['orders', '&view=purchases', 'receipts', { view: 'processing', processing_lane: 'tasks' }],
    ['orders', '&view=outsourcing', 'receipts', { view: 'processing', processing_lane: 'tasks' }],
    ['inventory', '&view=processing', 'receipts', { view: 'processing' }],
    ['receipts', '&view=processing-returns', 'receipts', { view: 'processing', processing_lane: 'returns' }],
    ['inventory', '&view=issues', 'inventory', { view: 'movements', kind: 'ISSUE' }],
    ['inventory', '&view=transfers', 'inventory', { view: 'movements', kind: 'TRANSFER' }],
    ['inventory', '&view=returns', 'inventory', { view: 'movements', kind: 'RETURN' }],
  ])('keeps the old semi bookmark %s%s working', async (section, search, target, query) => {
    const base = `${WAREHOUSE_HOME}/semi-finished-warehouse`
    const router = await open(`${base}/${section}?factory=huakang-c${search}&release=0001&record=0002&followup=pending#anchor`)
    expect(router.currentRoute.value.path).toBe(`${base}/${target}`)
    expect(router.currentRoute.value.query).toEqual({ factory: 'huakang-c', release: '0001', record: '0002', followup: 'pending', ...query })
    expect(router.currentRoute.value.hash).toBe('#anchor')
    expect(wrapper!.findAll('.warehouse-rail a').map(link => link.text()))
      .toEqual(['工作看板', '收料入库', '库存管理', '异常处理', '月结对账', '基础资料', '操作日志'])
  })

  it('defaults to pending, broadens the same search, and opens a fulfilled release from a bookmark', async () => {
    const base = `${WAREHOUSE_HOME}/semi-finished-warehouse`
    const first = { id: 'first', kind: 'SEMI_RELEASE', sequence: 1, business_date: '2026-11-20',
      data: { production_no: '00051', source_no: '00052', source_line: '0001', item_code: '00015', item_name: '校验车衣', quantity: '10', unit: '件', part: '头' } } as WarehouseDocument
    const second = { ...first, id: 'second', data: { ...first.data, production_no: '00053', part: '身' } }
    const progress = { release_id: first.id, received: '2', pending_receipt: '8', extra_received: '0',
      stock: [], processing: [], packaging: [], document_ids: [] }
    const data = { revision: 4, stock: [], permissions: readonlyPermissions, documents: [first, second],
      order_progress: [progress, { ...progress, release_id: second.id, received: '10', pending_receipt: '0' }] }
    const request = vi.mocked(warehouseOperationsApi.workspace)
    request.mockResolvedValueOnce(data)
    const router = await open(`${base}/receipts?factory=huakang-c`)
    const search = wrapper!.get<HTMLInputElement>('[aria-label="搜索半成品仓"]')
    expect(wrapper!.get('[aria-label="放产实收进度"] [aria-pressed="true"]').text()).toBe('待收货 1')
    expect(wrapper!.findAll('article[aria-label^="放产进度"]')).toHaveLength(1)
    await search.setValue('校验车衣')
    expect(wrapper!.get('[role="status"]').text()).toContain('「全部放产」还有 1 条匹配')
    await search.setValue('00053')
    const hint = wrapper!.get('[role="status"]')
    expect(hint.text()).toContain('当前「待收货」中无匹配，但在「全部放产」中查到 1 条')
    await hint.get('button').trigger('click'); await flushPromises()
    expect(search.element.value).toBe('00053')
    expect(router.currentRoute.value.query.receipt_progress).toBe('all')
    expect(wrapper!.get('article[aria-label^="放产进度"]').text()).toContain('已收齐')
    await router.push(`${base}/receipts?factory=huakang-c&view=pending&release=second`); await flushPromises()
    expect(wrapper!.get('[aria-label="放产实收进度"] [aria-pressed="true"]').text()).toBe('待收货 0')
    expect(new DOMWrapper(document.body).get('[role="dialog"]').text()).toContain('放产追货 · 00053')
  })

  it('routes the old issue bookmark into the paged filter and opens a return against the exact issue', async () => {
    const issue = { id: 'SF-a123', kind: 'ISSUE', sequence: 1, business_date: '2026-11-20',
      data: { source_no: '出库-0001', item_code: '00015', item_name: '演练车衣', counterparty: '手工组', quantity: '10', unit: '件' }, returned_quantity: '2' } as WarehouseDocument
    const permissions = { ...readonlyPermissions, operate: true }
    vi.mocked(warehouseOperationsApi.semiDocuments).mockResolvedValue({ revision: 4, rows: [issue], related: [], total: 1, page: 1, page_size: 50, actors: [], permissions })
    vi.mocked(warehouseOperationsApi.workspace).mockResolvedValueOnce({ revision: 4, stock: [], documents: [issue], permissions })
    const router = await open(`${WAREHOUSE_HOME}/semi-finished-warehouse/inventory?factory=huakang-c&view=issues`)
    expect(router.currentRoute.value.query).toMatchObject({ view: 'movements', kind: 'ISSUE' })
    expect(warehouseOperationsApi.semiDocuments).toHaveBeenLastCalledWith(expect.objectContaining({ view: 'movements', kind: 'ISSUE' }))
    expect(wrapper!.get<HTMLSelectElement>('[aria-label="收发记录业务类型"]').element.value).toBe('ISSUE')
    const row = wrapper!.get('tbody tr')
    await row.findAll('button').find(btn => btn.text() === '退料')!.trigger('click'); await flushPromises()
    const form = new DOMWrapper(document.body).get('[role="dialog"]')
    expect(form.text()).toContain('已退 2')
    expect(form.find('[aria-label="关联原单"]').exists()).toBe(false)
    expect(form.text()).toContain('出库-0001')
  })

  it('resolves an exact legacy issue bookmark outside the first movement page', async () => {
    const issue = { id: 'SF-000a', kind: 'ISSUE', sequence: 1, business_date: '2026-10-01',
      data: { source_no: '出库-0001', item_name: '旧出库车衣', quantity: '10', unit: '件' } } as WarehouseDocument
    vi.mocked(warehouseOperationsApi.semiDocuments).mockResolvedValue({ revision: 4, rows: [], related: [], total: 51,
      page: 1, page_size: 50, actors: [], permissions: readonlyPermissions })
    vi.mocked(warehouseOperationsApi.workspace).mockResolvedValueOnce({ revision: 4, stock: [], documents: [issue], permissions: readonlyPermissions })
    await open(`${WAREHOUSE_HOME}/semi-finished-warehouse/inventory?factory=huakang-c&view=issues&record=${issue.id}`)
    expect(new DOMWrapper(document.body).get('[role="dialog"]').text()).toContain('出库-0001')
    expect(warehouseOperationsApi.workspace).toHaveBeenLastCalledWith('semi')
  })

  it('keeps read-only inventory free of write controls and folds trace identifiers', async () => {
    const restricted = { id: 'SF-00aabbcc001122334455', item_code: 'P001', item_name: '受限车衣', unit: '件', process_state: '冲棉完成',
      location: 'A01', location_verified: true, lot: 'LOT-G', roll_no: 'HIDDEN-ROLL', quantity: '4',
      received_on: '2026-11-01', source_no: 'SF-00aabbcc001122334455', source_document: 'SF-00aabbcc001122334455', available_quantity: '0',
      quality_status: 'HOLD' as const, counterparty: '加工组', production_no: '', material_category: 'FABRIC' }
    const request = vi.mocked(warehouseOperationsApi.workspace)
    request.mockResolvedValueOnce({ revision: 1, documents: [], stock: [restricted, { ...restricted, id: 'SF-00aabbcd', item_name: '普通库存', quality_status: 'QUALIFIED' }],
      permissions: { read: true, operate: false, correct: false, quality: false } })
    await open(`${WAREHOUSE_HOME}/semi-finished-warehouse/exceptions?factory=huakang-c&view=holds`)
    expect(wrapper!.text()).toContain('受限车衣')
    expect(wrapper!.text()).not.toMatch(/普通库存|SF-00aabbcc001122334455|HIDDEN-ROLL|缸号|卷号/)
    expect(wrapper!.text()).toContain('冲棉完成')
    expect(wrapper!.findAll('input[type="checkbox"]')).toHaveLength(0)
    expect(wrapper!.findAll('button').some(button => ['出库', '调仓', '核实仓位', '登记所选库存出库', '清空选择'].includes(button.text()))).toBe(false)
    const trigger = wrapper!.findAll('button').find(btn => btn.text() === '详情')!
    trigger.element.focus()
    await trigger.trigger('click'); await flushPromises()
    const dialog = new DOMWrapper(document.body).get('[role="dialog"]')
    expect(dialog.text()).toContain('LOT-G')
    expect(dialog.text()).not.toContain(restricted.id)
    await dialog.get('[aria-label="关闭库存批次详情"]').trigger('click')
    await vi.waitFor(() => expect(document.activeElement).toBe(trigger.element))

    await trigger.trigger('click'); await flushPromises()
    const reopened = new DOMWrapper(document.body).get('[role="dialog"]')
    reopened.element.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
    await flushPromises()
    expect(document.body.querySelector('[role="dialog"]')).toBeNull()
    await vi.waitFor(() => expect(document.activeElement).toBe(trigger.element))
  })

  it.each([
    [409, '所选业务日或后续日期的批次结余不足，请核对日期和数量'],
    [422, '业务日期不能晚于今天'],
  ])('shows a %i posting error next to save in the semi dialog footer', async (status, detail) => {
    vi.mocked(warehouseOperationsApi.post).mockRejectedValueOnce({ isAxiosError: true, response: { status, data: { detail } } })
    await open(`${WAREHOUSE_HOME}/semi-finished-warehouse/orders?factory=huakang-c&view=progress`)
    await wrapper!.findAll('button').find(button => button.text() === '登记放产明细')!.trigger('click')
    const form = new DOMWrapper(document.body).get('form[role="dialog"]')
    await form.trigger('submit'); await flushPromises()
    expect(form.get('footer [role="alert"]').text()).toBe(detail)
    expect(form.get('footer button[type="submit"]').text()).toBe('登记放产计划（不入库）')
    expect(form.findAll('[role="alert"]')).toHaveLength(1)
  })

  it.each([false, undefined])('keeps normal release entry without an effective catalog grant (%s)', async manage_master => {
    vi.mocked(warehouseOperationsApi.workspace).mockResolvedValueOnce({
      revision: 1, stock: [], documents: [], order_progress: [], master_records: [],
      permissions: { read: true, operate: true, master: false, manage_master, quality: false, correct: false },
    })
    await open(`${WAREHOUSE_HOME}/semi-finished-warehouse/orders?factory=huakang-c&view=progress`)
    await wrapper!.findAll('button').find(row => row.text() === '登记放产明细')!.trigger('click')
    await flushPromises()
    const form = new DOMWrapper(document.body).get('form[role="dialog"]')
    expect(form.find('[aria-label="原单位"]').exists()).toBe(true)
    expect(form.find('[aria-label^="快捷新增"]').exists()).toBe(false)
    expect(form.get('footer button[type="submit"]').text()).toBe('登记放产计划（不入库）')
  })

  it.each([true, false])('shows authorized quick-create and feeds a saved unit back into the same form (master=%s)', async master => {
    const workspace = vi.mocked(warehouseOperationsApi.workspace)
    workspace.mockResolvedValueOnce({ revision: 1, stock: [], documents: [], order_progress: [], master_records: [],
      permissions: { read: true, operate: true, master, manage_master: true, quality: false, correct: false } })
    catalogApi.save.mockResolvedValueOnce({ kind: 'UNIT', id: 'SM-1', code: 'QA-U', name: '组', status: 'ACTIVE', revision: 1 })
    await open(`${WAREHOUSE_HOME}/semi-finished-warehouse/orders?factory=huakang-c&view=progress`)
    const button = wrapper!.findAll('button').find(row => row.text() === '登记放产明细')!
    await button.trigger('click'); await flushPromises()
    const body = new DOMWrapper(document.body)
    const original = body.get('form[role="dialog"]')
    await original.get('input[aria-label="合同号"]').setValue('00067')
    expect(['来单部门', '合同号', '货号 / 款号', '默认加工厂'].every(field => original.find(`[aria-label="${field}"]`).exists())).toBe(true)
    const quickAdd = original.get<HTMLButtonElement>('[aria-label="快捷新增原单位"]')
    quickAdd.element.focus()
    await quickAdd.trigger('click'); await flushPromises()
    const editor = body.get('.semi-editor-fields')
    await editor.findAll('input')[0]!.setValue('QA-U')
    await editor.findAll('input')[1]!.setValue('组')
    await editor.trigger('submit'); await flushPromises()
    expect(catalogApi.save).toHaveBeenCalledWith(expect.objectContaining({ kind: 'UNIT', code: 'QA-U', name: '组' }))
    expect(original.get<HTMLInputElement>('[aria-label="原单位"]').element.value).toBe('组')
    expect(original.get<HTMLInputElement>('[aria-label="合同号"]').element.value).toBe('00067')
    await vi.waitFor(() => expect(document.activeElement).toBe(quickAdd.element))
  })

  it.each(['not-a-view', 'packaging&view=stock'])('falls back safely for an unknown or ambiguous view: %s', async view => {
    await open(`${WAREHOUSE_HOME}/semi-finished-warehouse/inventory?factory=huakang-c&view=${view}`)
    expect(wrapper!.get('.warehouse-table-heading h2, .stock-heading h2').text()).toBe('库存台账')
  })

  it('makes the dashboard links to same-paper same-name unlinked receipts distinct before clicking',async()=>{
    const base={sequence:1,business_date:'2026-12-10',occurred_at:'',actor_name:'仓管',reversed:false,kind:'RECEIPT',data:{item_name:'同名件',item_code:'PT-01',source_no:'RK-1204',source_line:'01',quantity:'5',unit:'片'}}
    const docs=[{...base,id:'R1'},{...base,id:'R2',sequence:2,data:{...base.data,item_code:'PT-02',source_line:'02'}}] as WarehouseDocument[]
    vi.mocked(warehouseOperationsApi.workspace).mockResolvedValue({revision:1,documents:docs,stock:[],permissions:{read:true,operate:true,quality:false,correct:false}} as WarehouseOperationsWorkspace)
    await open(`${WAREHOUSE_HOME}/semi-finished-warehouse/overview?factory=huakang-c`)
    await wrapper!.findAll('button').find(b => b.text().includes('无单入库待关联'))!.trigger('click')
    const links=wrapper!.findAll('a').filter(a=>a.text().includes('RK-1204'))
    expect(links.map(a=>a.text())).toEqual(expect.arrayContaining([expect.stringContaining('行 01 · PT-01'),expect.stringContaining('行 02 · PT-02')]))
    expect(new Set(links.map(a=>a.attributes('aria-label'))).size).toBe(2)
  })
  it('routes delivered external work directly to its pending count, not dispatch or a generic detail', async ({ onTestFinished }) => {
    // jsdom has no native scrolling. Keep this stub local to this navigation case,
    // where the real route watcher scrolls to the selected task, and restore it afterwards.
    if (typeof HTMLElement.prototype.scrollIntoView !== 'function') {
      const originalScrollIntoView = Object.getOwnPropertyDescriptor(HTMLElement.prototype, 'scrollIntoView')
      Object.defineProperty(HTMLElement.prototype, 'scrollIntoView', { configurable: true, writable: true, value: vi.fn() })
      onTestFinished(() => {
        if (originalScrollIntoView) Object.defineProperty(HTMLElement.prototype, 'scrollIntoView', originalScrollIntoView)
        else Reflect.deleteProperty(HTMLElement.prototype, 'scrollIntoView')
      })
    }
    const base={sequence:1,business_date:'2026-12-10',occurred_at:'',actor_name:'仓管',reversed:false,data:{item_name:'小熊套',item_code:'BEAR',source_no:'OUT-1',source_line:'01',quantity:'25',unit:'只',process_state:'待包装',counterparty:'虚构加工厂',task_origin:'EXTERNAL',planned_inputs:[{item_code:'RAW',process_state:'车缝完成',unit:'片',quantity:'40'}],allocations:[]}}
    const task={...base,id:'TASK-BEAR',kind:'TASK',received_quantity:'7',pending_output_quantity:'18',data:{...base.data,semi_processor_id:'DING'}} as WarehouseDocument
    const send={...base,id:'SEND-BEAR',kind:'PROCESS_SEND',input_pending_quantity:'0',consumed_quantity:'40',task_pending_output_quantity:'18',data:{...base.data,task_id:task.id,item_code:'RAW',process_state:'车缝完成',unit:'片',quantity:'40'}} as WarehouseDocument
    const arrival={...base,id:'ARR-BEAR',kind:'PROCESS_ARRIVAL',received_quantity:'0',data:{...base.data,task_id:task.id,source_no:'TRUCK-2',quantity:'18'}} as WarehouseDocument
    const ws={revision:5,documents:[task,send,arrival],stock:[],permissions:{read:true,operate:true,quality:false,correct:false}} as WarehouseOperationsWorkspace
    vi.mocked(warehouseOperationsApi.workspace).mockResolvedValue(ws)
    const router=await open(`${WAREHOUSE_HOME}/semi-finished-warehouse/overview?factory=huakang-c`)
    const panel=wrapper!.findAll('[data-todo-panel]').find(x=>x.text().includes('小熊套'))!
    expect(panel.text()).toContain('已到未点 18 只')
    expect(panel.text()).toContain('尚未送到 0 只')
    expect(panel.text()).not.toContain('待回 18 只')
    const row=panel.findAll('a').find(a=>a.text()==='续办加工')!
    expect(router.resolve(row.attributes('href')!).query).toMatchObject({processing_lane:'tasks',task_focus:task.id})
    await router.push(router.resolve(row.attributes('href')!).fullPath); await flushPromises()
    expect(wrapper!.text()).toContain('TRUCK-2')
    expect(wrapper!.text()).toContain('实发 40 片')
    expect(wrapper!.text()).toContain('实耗 40 片')
    expect(wrapper!.text()).toContain('投入已核清')
    expect(wrapper!.findAll('button').filter(b=>b.text()==='刷新')).toHaveLength(1)
    expect(wrapper!.findAll('button').filter(b=>b.text()==='导出本单收发量')).toHaveLength(1)
    expect(wrapper!.text()).toContain('实际点收（入库）')
    expect(wrapper!.findAll('button').map(b=>b.text())).not.toContain('登记内部加工回货')
    expect(document.body.querySelector('[role="dialog"]')).toBeNull()
    expect(wrapper!.findAll('.outside-task')).toHaveLength(1)
    await wrapper!.findAll('button').find(b=>b.text()==='实际点收（入库）')!.trigger('click'); await flushPromises()
    const body=new DOMWrapper(document.body)
    expect(body.get<HTMLInputElement>('[aria-label="外发本次凭证号"]').element.value).toBe('TRUCK-2')
    expect(body.get<HTMLInputElement>('[aria-label="原发核销量1"]').element.value).toBe('0')
    await body.get('[aria-label="外发本次数量"]').setValue('19')
    expect(body.text()).toContain('超过到厂待点量 18')
    expect(body.get<HTMLButtonElement>('button[form="semi-outside-command"]').element.disabled).toBe(true)
    await body.get('[aria-label="外发本次数量"]').setValue('18')
    expect(body.text()).not.toContain('超过到厂待点量')
    expect(body.get<HTMLInputElement>('[aria-label="原发产出分配1"]').element.value).toBe('18')
    await body.get('[aria-label="关闭外发操作"]').trigger('click');await flushPromises()
    expect(body.text()).toContain('本次填写未保存')
    await body.findAll('button').find(b=>b.text()==='继续填写')!.trigger('click')
    expect(body.get<HTMLInputElement>('[aria-label="外发本次数量"]').element.value).toBe('18')
    await body.get('[aria-label="关闭外发操作"]').trigger('click');await flushPromises()
    await body.findAll('button').find(b=>b.text()==='放弃本次填写')!.trigger('click');await flushPromises()
    const send2={...send,id:'SEND-SECOND',input_pending_quantity:'20',consumed_quantity:'0',data:{...send.data,source_no:'SEND-SECOND',quantity:'20'}}
    vi.mocked(warehouseOperationsApi.workspace).mockResolvedValue({...ws,revision:6,documents:[task,send,send2,arrival]})
    await wrapper!.findAll('button').find(b=>b.text()==='刷新')!.trigger('click');await flushPromises()
    await wrapper!.findAll('button').find(b=>b.text()==='实际点收（入库）')!.trigger('click');await flushPromises()
    expect(body.get<HTMLInputElement>('[aria-label="原发核销量1"]').element.value).toBe('')
    expect(body.get<HTMLInputElement>('[aria-label="原发核销量2"]').element.value).toBe('')
    expect(body.get<HTMLInputElement>('[aria-label="原发产出分配1"]').element.readOnly).toBe(false)
    await body.get('[aria-label="外发本次数量"]').setValue('18')
    await body.get('[aria-label="只用原发1"]').trigger('click')
    expect(body.get<HTMLInputElement>('[aria-label="原发核销量1"]').element.value).toBe('0')
    expect(body.get<HTMLInputElement>('[aria-label="原发产出分配1"]').element.value).toBe('18')
    expect(body.get<HTMLInputElement>('[aria-label="原发产出分配1"]').element.readOnly).toBe(true)
    expect(body.find('[aria-label="原发核销量2"]').exists()).toBe(false)
    await body.get('[aria-label="改为多笔分配"]').trigger('click')
    expect(body.get<HTMLInputElement>('[aria-label="原发核销量2"]').element.value).toBe('')
    await body.get('[aria-label="只用原发2"]').trigger('click')
    await body.get('[aria-label="原发核销量2"]').setValue('20')
    await body.get('[aria-label="外发本次数量"]').setValue('17')
    expect(body.get<HTMLInputElement>('[aria-label="原发产出分配2"]').element.value).toBe('17')
    await body.get('[aria-label="关闭外发操作"]').trigger('click'); await flushPromises()
    await body.findAll('button').find(b=>b.text()==='放弃本次填写')!.trigger('click');await flushPromises()
    vi.mocked(warehouseOperationsApi.workspace).mockResolvedValue({...ws,revision:7,documents:[task,send]})
    await wrapper!.findAll('button').find(b=>b.text()==='刷新')!.trigger('click');await flushPromises()
    await wrapper!.findAll('button').find(b=>b.text()==='当场点收')!.trigger('click');await flushPromises()
    const group=body.get('#f3-processing-group')
    expect(group.findAll('select')[0]!.element.value).toBe('DING')
    expect(group.findAll('select')[1]!.element.value).toBe(task.id)
    expect(group.text()).toContain('OUT-1 / 01')
    await body.get('[aria-label="关闭集中点收"]').trigger('click');await flushPromises()
    await wrapper!.findAll('button').find(b=>b.text()==='查看全部加工任务')!.trigger('click');await flushPromises()
    const direct=wrapper!.findAll('button').find(b=>b.text()==='当场点收')!
    expect(direct.exists()).toBe(true)
    await direct.trigger('click');await flushPromises()
    expect(body.get('#f3-processing-group').findAll('select')[0]!.element.value).toBe('DING')
    expect(body.get('#f3-processing-group').findAll('select')[1]!.element.value).toBe(task.id)
    await body.get('[aria-label="关闭集中点收"]').trigger('click');await flushPromises()
    await wrapper!.findAll('button').find(b=>b.text()==='查看加工原单')!.trigger('click');await flushPromises()
    await body.findAll('button').find(b=>b.text()==='当场点收'&&b.element.closest('[role="dialog"]'))!.trigger('click');await flushPromises()
    const same=body.get('#f3-processing-group')
    expect(same.findAll('select')[0]!.element.value).toBe('DING')
    expect(same.findAll('select')[1]!.element.value).toBe(task.id)
    expect(body.findAll('[role="dialog"]')).toHaveLength(1)
    await body.get('[aria-label="关闭集中点收"]').trigger('click');await flushPromises()
    vi.mocked(warehouseOperationsApi.workspace).mockResolvedValue({...ws,revision:8,documents:[task,send,arrival]})
    await wrapper!.findAll('button').find(b=>b.text()==='刷新')!.trigger('click');await flushPromises()
    expect(wrapper!.findAll('button').map(b=>b.text())).not.toContain('当场点收')
    expect(wrapper!.text()).toContain('实际点收（入库）')
  })

  it('opens exact semi dashboard sources and counts only outstanding handoffs', async () => {
    const released = {
      id: 'RELEASE-1', sequence: 1, kind: 'SEMI_RELEASE', business_date: '2026-11-10', occurred_at: '', actor_name: '仓库',
      data: { item_name: '测试头部', item_code: 'ITEM-1', production_no: 'PLAN-1', part: '头', label_code: '2606HK',
        source_no: '原放产单', source_line: '2', unit: '件', quantity: '20', allocations: [] },
    } as WarehouseDocument
    const extraRelease = { ...released, id: 'RELEASE-2', data: { ...released.data, item_name: '测试身体', part: '身体' } }
    const sent = {
      ...released, id: 'SEND-1', kind: 'PROCESS_SEND', consumed_quantity: '12', returned_quantity: '3',
      data: { ...released.data, source_no: '原加工发出单', counterparty: '加工组' },
      batch_snapshot: { unit: '件' },
    } as WarehouseDocument
    const pack = {
      ...released, id: 'PACK-1', kind: 'PACK_SEND', received_quantity: '3.4', returned_quantity: '1.1',
      data: { ...released.data, source_no: '原包装交接单', counterparty: '包装组', quantity: '6.5', unit: '对' },
    } as WarehouseDocument
    const row = { release_id: released.id, received: '10', pending_receipt: '10', extra_received: '0', stock: [], processing: [], packaging: [], document_ids: [] }
    const data: WarehouseOperationsWorkspace = {
      revision: 8, stock: [], permissions: { read: true, operate: true, quality: false, correct: false },
      documents: [pack, { ...pack, id: 'PACK-CLOSED', received_quantity: '5.4' }, { ...pack, id: 'PACK-VOID', reversed: true }, sent, released, extraRelease],
      order_progress: [row, { ...row, release_id: extraRelease.id, received: '23', pending_receipt: '0', extra_received: '3' }],
    }
    const workspace = vi.mocked(warehouseOperationsApi.workspace)
    workspace.mockResolvedValueOnce({ ...data, order_progress: undefined })
    const router = await open(`${WAREHOUSE_HOME}/semi-finished-warehouse/overview?factory=huakang-c`)
    const cards = () => wrapper!.findAll('a.semi-overview-card')
    expect(wrapper!.get('[data-todo-panel="待收货"]').text()).toContain('暂不可用')
    expect(cards()[0]!.get('strong').text()).toContain('—')
    workspace.mockResolvedValueOnce(data)
    await wrapper!.findAll('.warehouse-dashboard-actions button').find(button => button.text() === '刷新')!.trigger('click')
    await flushPromises()
    expect(cards().map(card => card.get('.semi-overview-title').text())).toEqual(['待收货', '加工在外', '包装待签收', '实收超计划', '待处理不良', '返修在外'])
    expect(cards().map(card => card.get('strong').text())).toEqual(['1项', '1任务', '1笔', '1项', '0批', '0笔'])
    const destinations = cards().map(card => router.resolve(card.attributes('href')!))
    expect(destinations.map(to => to.query)).toEqual([
      { factory: 'huakang-c', view: 'pending' }, { factory: 'huakang-c', view: 'processing', followup: 'pending' },
      { factory: 'huakang-c', view: 'packaging', followup: 'pending' }, { factory: 'huakang-c', view: 'pending', receipt_progress: 'extra' },
      { factory: 'huakang-c', view: 'rework' }, { factory: 'huakang-c', view: 'rework', rework_lane: 'sends', followup: 'pending' },
    ])
    expect(destinations.map(to => to.path.split('/').pop())).toEqual(['receipts', 'receipts', 'inventory', 'receipts', 'exceptions', 'exceptions'])
    const body = new DOMWrapper(document.body)
    for (const [index, entry] of destinations.entries()) {
      workspace.mockResolvedValueOnce(data)
      await router.push(entry.fullPath); await flushPromises()
      if (index === 0) {
        await wrapper!.findAll('button').find(b => b.text() === '查看进度')!.trigger('click'); await flushPromises()
        expect(body.get('[role="dialog"]').text()).toContain('原放产单 / 2')
      } else if (index === 1) {
        expect(wrapper!.get('article').text()).toContain('待核销投入 8 件')
      } else if (index === 2) {
        const axis = wrapper!.get('article')
        expect(axis.text()).toContain('待签 2.0 对')
        expect(axis.findAll('button').map(b=>b.text())).not.toContain('代录签收')
        await chooseMenu(axis,'实收未签退料'); await flushPromises()
        expect(body.find('form [aria-label="关联原单"]').exists()).toBe(false)
        expect(body.get('form[role=dialog]').text()).toContain('原包装交接单')
        await body.get('form[role="dialog"]').findAll('button').find(b => b.text() === '关闭')!.trigger('click')
      } else if (index === 3) {
        expect(wrapper!.get('article').text()).toContain('超收 3 件')
      } else {
        expect(wrapper!.get('[aria-label="返修记录范围"] [aria-pressed="true"]').text()).toContain(index === 4 ? '仓内待处理' : '送修在外')
      }
    }
    expect(warehouseOperationsApi.post).not.toHaveBeenCalled()
  })

  it.each(['', '?factory=group', '?factory=huakang-d', '?factory=huaxing', '?factory=huakang-c&factory=huakang-d'])(
    'does not open a Huakang C warehouse for missing or ambiguous context: %s', async query => {
      const router = await open(`${WAREHOUSE_HOME}/fabric-warehouse/receipts${query}`)
      expect(router.currentRoute.value.path).toBe(WAREHOUSE_HOME)
      expect(wrapper!.find('.warehouse-shell').exists()).toBe(false)
    },
  )
  it('按包装原单核对签后与未签退料，预告只带入来源，实数由仓管登记', async()=>{
    const pack = { id:'P-001',kind:'PACK_SEND',business_date:'2026-10-02',sequence:1,actor_name:'仓管',received_quantity:'18',returned_quantity:'6',defect_returned_quantity:'2',
      data:{source_no:'BZ-38',source_line:'01',item_code:'A',item_name:'小兔鞋套',quantity:'25',unit:'只',counterparty:'包装一组'}} as WarehouseDocument
    const rows=[pack,...['RETURN','DEFECT_RETURN','PACK_RETURN_NOTICE'].map((kind,i)=>({...pack,kind,id:'R-'+i,sequence:i+2,
      data:{...pack.data,source_no:['WT-037','TF-037','TG-037'][i],original_id:pack.id,quantity:i===2?'3':'2',
      pack_return_class: i===2?'DEFECT':undefined}} as WarehouseDocument)),
      {...pack,kind:'DEFECT_RETURN',id:'NO-PACK',data:{...pack.data,original_id:'',source_no:'无原单'}} as WarehouseDocument]
    vi.mocked(warehouseOperationsApi.workspace).mockResolvedValue({revision:5,stock:[],documents:rows,
      permissions:{read:true,operate:true,quality:false,correct:false},
      locations:[{id:'A1',warehouse:'一仓',code:'A01',label:'一仓／A01',status:'ACTIVE',revision:1}]})
    await open(`${WAREHOUSE_HOME}/semi-finished-warehouse/inventory?factory=huakang-c&view=packaging`)
    await wrapper!.findAll('button').find(b=>b.text()==='签收、退回与结案')!.trigger('click')
    await flushPromises()
    const list=wrapper!.get('tbody')
    expect(list.findAll('tr')).toHaveLength(3)
    expect(list.text()).toContain('未签退回')
    expect(list.text()).toContain('签后不良退回')
    expect(list.text()).not.toContain('无原单')
    expect(wrapper!.text()).not.toContain('登记包装发出')
    await list.findAll('button').find(b=>b.text()==='BZ-38 / 01')!.trigger('click');await flushPromises()
    const body=new DOMWrapper(document.body)
    expect(body.get('[role="dialog"]').text()).toContain('待签 1 只')
    expect(body.get('[role="dialog"]').text()).toContain('净签 16 只')
    await body.get('[aria-label="关闭详情"]').trigger('click');await flushPromises()
    await wrapper!.get('[aria-label="包装交接事项"]').setValue('PACK_RETURN_NOTICE');await flushPromises()
    expect(list.findAll('tr')).toHaveLength(1)
    await list.findAll('button').find(b=>b.text()==='按预告实收')!.trigger('click');await flushPromises()
    const form=body.get('form[role="dialog"]')
    expect(form.get<HTMLInputElement>('[aria-label="本次数量"]').element.value).toBe('')
    expect(form.text()).toContain('签后不良退回')
    await form.get('[aria-label="来源单号"]').setValue('TF-037-A')
    expect(form.get<HTMLInputElement>('[aria-label="退料凭证行号"]').element.value).toBe('1')
    await form.get('[aria-label="退料凭证行号"]').setValue('02')
    await form.get('[aria-label="本次数量"]').setValue('4')
    expect(form.text()).toContain('超过预告待退量 3 只')
    await form.get('[aria-label="本次数量"]').setValue('3')
    await form.get('[aria-label="目标仓位"]').setValue('A1')
    await form.trigger('submit');await flushPromises()
    expect(warehouseOperationsApi.post).toHaveBeenCalledWith('semi',expect.objectContaining({
      kind:'DEFECT_RETURN',original_id:pack.id,pack_return_notice_id:'R-2',quantity:'3',source_line:'02'
    }))
  })
  it('keeps signed defects separate from the outstanding packaging quantity and pins their original', async () => {
    const pack = { id: 'SF-d23bf', kind: 'PACK_SEND', business_date: '2026-10-28', sequence: 2, actor_name: '仓管', received_quantity: '100',
      data: { source_no: 'BZ-27', original_id: '', item_code: 'A', item_name: '已签收车衣', quantity: '100', unit: '件', counterparty: '包装一组' } } as WarehouseDocument
    vi.mocked(warehouseOperationsApi.workspace).mockResolvedValueOnce({ revision: 3, stock: [], documents: [pack],
      permissions: { read: true, operate: true, quality: false, correct: false },
      locations: [{ id: 'A1', warehouse: '一仓', code: 'A01', label: '一仓／A01', status: 'ACTIVE', revision: 1 }] })
    await open(`${WAREHOUSE_HOME}/semi-finished-warehouse/inventory?factory=huakang-c&view=packaging`)
    expect(wrapper!.get('article').text()).not.toContain('未签退回')
    await chooseMenu(wrapper!.get('article'), '不良退回', '未签退回')
    const form = new DOMWrapper(document.body).get('form[role="dialog"]')
    expect(form.text()).toContain('已签收 100 件')
    expect(form.text()).not.toContain(pack.id)
    await form.get('[aria-label="本次数量"]').setValue('10')
    await form.get('[aria-label="目标仓位"]').setValue('A1')
    await form.trigger('submit'); await flushPromises()
    expect(warehouseOperationsApi.post).toHaveBeenCalledWith('semi', expect.objectContaining({ kind: 'DEFECT_RETURN', original_id: pack.id, location_id: 'A1', quantity: '10' }))
  })

  it('offers repair and release linking for operators and hides every new write entry for read-only users', async () => {
    const plan = { id: 'REL-1', kind: 'SEMI_RELEASE', business_date: '2026-10-28', sequence: 1, data: { item_code: 'A', item_name: '小熊', unit: '件', process_state: '车缝完成', production_no: 'P-1', quantity: '10' } } as WarehouseDocument
    const defect = { id: 'SF-c1a', kind: 'DEFECT_RETURN', business_date: '2026-11-02', sequence: 2, actor_name: '仓管', data: { ...plan.data, release_id: '', original_id: '', source_no: 'MA-01' } } as WarehouseDocument
    const send = { ...defect, id: 'SF-c2a', kind: 'REWORK_SEND' as const, sequence: 3, received_quantity: '8' }
    const batch = { id: defect.id, item_name: '小熊', item_code: 'A', process_state: '车缝完成', unit: '件', quantity: '3', available_quantity: '0', rework_available_quantity: '3', location_verified: true, batch_bucket: 'DEFECT_PENDING' } as const
    const state = { revision: 3, stock: [batch], documents: [send, defect, plan],
      permissions: { read: true, operate: true, quality: false, correct: false } } as unknown as WarehouseOperationsWorkspace
    const request = vi.mocked(warehouseOperationsApi.workspace)
    request.mockResolvedValueOnce(state)
    await open(`${WAREHOUSE_HOME}/semi-finished-warehouse/exceptions?factory=huakang-c&view=rework`)
    expect(wrapper!.get('[aria-label="待处理不良批次"]').text()).toContain('3 件')
    await wrapper!.findAll('button').find(button => button.text() === '送修')!.trigger('click'); await flushPromises()
    const body = new DOMWrapper(document.body)
    expect(body.get('[role="dialog"]').text()).toContain('最多可送修 3 件')
    await body.get('form[role="dialog"]').trigger('keydown', { key: 'Escape' }); await flushPromises()
    await wrapper!.findAll('button').find(button => button.text().startsWith('送修在外与进度'))!.trigger('click'); await flushPromises()
    await wrapper!.findAll('button').find(button => button.text() === '登记返修回仓')!.trigger('click'); await flushPromises()
    expect(body.get('form[role="dialog"] [aria-label="回仓结果"]').text()).toContain('仍不良')
    await body.get('form[role="dialog"]').trigger('keydown', { key: 'Escape' }); await flushPromises()
    await wrapper!.findAll('button').find(button => button.text() === '办理记录')!.trigger('click'); await flushPromises()
    await wrapper!.findAll('button').find(button => button.text() === '补挂放产明细')!.trigger('click'); await flushPromises()
    await body.get('form[role="dialog"] [aria-label="关联放产明细"]').setValue(plan.id)
    await body.get('form[role="dialog"]').trigger('submit'); await flushPromises()
    expect(warehouseOperationsApi.post).toHaveBeenCalledWith('semi', expect.objectContaining({ kind: 'RELEASE_LINK', original_id: defect.id, release_id: plan.id, quantity: '' }))
    request.mockResolvedValueOnce({ ...state, permissions: { ...state.permissions, operate: false } })
    await wrapper!.findAll('button').find(button => button.text() === '刷新')!.trigger('click'); await flushPromises()
    const writes = ['无原单不良退回（例外）', '登记返修回仓', '返修结案', '送修', '调仓', '补挂放产明细', '冲销']
    expect(wrapper!.findAll('button').some(button => writes.includes(button.text()))).toBe(false)
  })

  it('filters semi operation history by kind, actor and reversal and distinguishes the two dates', async () => {
    const row = { id: 'a', kind: 'REWORK_SEND', business_date: '2026-10-27', sequence: 2, actor_name: '仓管一', occurred_at: '2026-11-26T14:30:00+08:00',
      data: { source_no: 'RW-01', item_name: '待送修车衣', quantity: '10', unit: '件' } } as WarehouseDocument
    const other = { ...row, id: 'b', actor_name: '仓管二', kind: 'REWORK_RETURN' as const, reversed: true }
    const request = vi.mocked(warehouseOperationsApi.semiDocuments)
    request.mockImplementation(async query => {
      const rows = [row, other].filter(record => (!query.kind || query.kind === record.kind) &&
        (!query.actor || query.actor === record.actor_name) &&
        (!query.state || Boolean(record.reversed) === (query.state === 'REVERSED')))
      return { revision: 3, page: query.page, page_size: 50, rows, related: [], total: rows.length,
        actors: ['仓管一','仓管二'], permissions: readonlyPermissions }
    })
    await open(`${WAREHOUSE_HOME}/semi-finished-warehouse/activity?factory=huakang-c&view=all`)
    expect(wrapper!.text()).not.toContain('展开')
    expect(wrapper!.get('tbody [data-label="业务 / 日期"]').text()).toContain('2026-10-27')
    expect(wrapper!.get('tbody [data-label="经办人 / 登记时间"]').text()).toContain('2026-11-26 14:30')
    expect(wrapper!.text()).not.toContain('+08:00')
    await wrapper!.get('[aria-label="操作日志业务类型"]').setValue('REWORK_RETURN')
    await wrapper!.get('[aria-label="操作日志经办人"]').setValue('仓管二')
    await wrapper!.get('[aria-label="操作日志是否冲销"]').setValue('REVERSED')
    await vi.waitFor(() => expect(wrapper!.findAll('tbody tr')).toHaveLength(1))
    await wrapper!.findAll('button').find(button => button.text() === '刷新')!.trigger('click'); await flushPromises()
    expect(request).toHaveBeenLastCalledWith(expect.objectContaining({ view: 'activity', kind: 'REWORK_RETURN', actor: '仓管二', state: 'REVERSED', page: 1 }))
    expect(wrapper!.findAll('tbody tr')).toHaveLength(1)
    expect(wrapper!.get('tbody').text()).toContain('仓管二')
    await wrapper!.findAll('button').find(button => button.text() === '清空筛选')!.trigger('click')
    await vi.waitFor(() => expect(wrapper!.findAll('tbody tr')).toHaveLength(2))
  })

  it('keeps common task fields above the collapsed more section and carries release defaults', async () => {
    const plan = { id: 'R', kind: 'SEMI_RELEASE', business_date: '2026-10-28', sequence: 1,
      data: { source_no: 'FC-01', source_line: '03', part: '头', production_no: 'PR-01', processor_name: '车间一' } } as WarehouseDocument
    const internal={id:'SM-0123456789abcdef0123456789abcdef',kind:'PARTNER' as const,code:'IN-01',name:'车间一',status:'ACTIVE' as const,revision:1,partner_type:'INTERNAL_WORKSHOP' as const}
    const external={...internal,id:'SM-1123456789abcdef0123456789abcdef',code:'EXT-01',partner_type:'EXTERNAL_PROCESSOR' as const}
    vi.mocked(warehouseOperationsApi.workspace).mockResolvedValueOnce({ revision: 1, documents: [plan], stock: [], master_records:[internal,external],
      permissions: { read: true, operate: true, quality: false, correct: false } })
    await open(`${WAREHOUSE_HOME}/semi-finished-warehouse/orders?factory=huakang-c&view=tasks`)
    await wrapper!.findAll('button').find(button => button.text() === '登记加工任务')!.trigger('click'); await flushPromises()
    const form = new DOMWrapper(document.body).get('form[role="dialog"]')
    await form.get('[aria-label="关联放产明细"]').setValue(plan.id)
    expect(form.get<HTMLInputElement>('[aria-label="来源单号"]').element.value).toBe('FC-01')
    expect(form.get<HTMLSelectElement>('[aria-label="往来单位"]').element.value).toBe(internal.id)
    expect(form.get<HTMLSelectElement>('[aria-label="往来单位"]').element.selectedOptions[0]?.textContent).toContain('车间一')
    expect(form.get('[aria-label="往来单位"]').text()).not.toContain('EXT-01')
    expect(form.get<HTMLInputElement>('[aria-label="物料产品编码"]').element.value).toBe('')
    expect(form.get('details').attributes('open')).toBeUndefined()
    expect(form.get('[aria-label="纸单行号"]').element).toHaveProperty('value', '1')
    expect(form.get('[aria-label="本次数量"]').element.closest('details')).toBeNull()
  })

  it('allows an archived print from a read-only account and keeps popup errors in the dialog', async () => {
    const pack = { id: 'SF-1ab', kind: 'PACK_SEND', sequence: 6, reversed: true,
      business_date: '2026-11-26', actor_name: '仓管', data: { item_name: '包装品', quantity: '2', unit: '件',
        source_no: 'BZ-08', counterparty: '包装一组', task_id: '', original_id: '' } } as WarehouseDocument
    vi.mocked(warehouseOperationsApi.workspace).mockResolvedValueOnce({ revision: 7, stock: [], documents: [pack],
      permissions: readonlyPermissions })
    await open(`${WAREHOUSE_HOME}/semi-finished-warehouse/inventory?factory=huakang-c&view=packaging`)
    const popup = vi.spyOn(window, 'open').mockReturnValue(null)
    await wrapper!.findAll('button').find(button => button.text() === '打印交接单')!.trigger('click')
    expect(wrapper!.text()).toContain('浏览器拦截了打印窗口')
    expect(wrapper!.findAll('button').map(button => button.text())).not.toContain('代录签收')
    await wrapper!.findAll('button').find(button => button.text() === '详情')!.trigger('click'); await flushPromises()
    const dialog = new DOMWrapper(document.body).get('[role="dialog"]')
    await dialog.findAll('button').find(button => button.text() === '打印交接单')!.trigger('click')
    expect(dialog.text()).toContain('浏览器拦截了打印窗口')
    expect(popup).toHaveBeenCalledTimes(2)
    expect(warehouseOperationsApi.post).not.toHaveBeenCalled()
  })

  it('offers only other active locations for a stock transfer', async () => {
    const batch = { id: 'N', item_name: '配套耳片', item_code: 'PT-01', process_state: '车缝完成', unit: '片',
      quantity: '36', available_quantity: '36', quality_status: 'PENDING_INSPECTION', location_verified: true,
      received_on: '2026-10-27', location_id: 'A1', location: '一仓／A01' } as WarehouseOperationsWorkspace['stock'][number]
    const state: WarehouseOperationsWorkspace = { revision: 3, stock: [batch], documents: [],
      permissions: { ...readonlyPermissions, operate: true },
      locations: ['A1', 'A2', 'A3'].map((id, i) => ({
        id, warehouse: '一仓', code: id, label: '一仓／' + id, status: i === 2 ? 'INACTIVE' : 'ACTIVE', revision: 1,
      })) }
    vi.mocked(warehouseOperationsApi.workspace).mockResolvedValue(state)
    await open(WAREHOUSE_HOME + '/semi-finished-warehouse/inventory?factory=huakang-c&view=stock')
    await wrapper!.get('tbody tr').findAll('button').find(b => b.text() === '调仓')!.trigger('click')
    await flushPromises()
    const form = new DOMWrapper(document.body).get('form[role="dialog"]')
    const target = form.get<HTMLSelectElement>('[aria-label="目标仓位"]')
    expect(Array.from(target.element.options).map(o => o.value)).toEqual(['', 'A2'])
    await form.get('[aria-label="本次数量"]').setValue('6')
    expect(form.get('button[type="submit"]').attributes('disabled')).toBeDefined()
    await target.setValue('A2')
    await form.trigger('submit')
    await flushPromises()
    expect(warehouseOperationsApi.post).toHaveBeenCalledWith('semi', expect.objectContaining({
      kind: 'TRANSFER', quantity: '6', batch_id: batch.id, location_id: 'A2',
    }))
  })

  it('checks a paper request before registration and keeps optional context off the daily path', async () => {
    const record = { status: 'ACTIVE' as const, revision: 1 }
    const permissions = { ...readonlyPermissions, operate: true }
    const request = { id:'req', kind:'REQUEST', issued_quantity:'0', business_date:'2026-11-02', sequence:1,
      data:{ item_code:'PT-01', item_name:'配套耳片', process_state:'车缝完成', unit:'片', quantity:'5', counterparty:'车间一',
        source_no:'LL-2706', source_line:'1', source_system:'MANUAL' } } as WarehouseDocument
    vi.mocked(warehouseOperationsApi.workspace).mockResolvedValue({ revision: 3, stock: [], documents: [request],
      permissions, master_records: [
        { ...record, id: 'item', kind:'PRODUCT', code:'PT-01', name:'配套耳片', part:'左耳', unit_code:'P' },
        { ...record, id: 'state', kind:'PROCESS_STATE', code:'J', name:'车缝完成' },
        { ...record, id: 'unit', kind:'UNIT', code:'P', name:'片' },
        { ...record, id: 'party', kind:'PARTNER', code:'D', name:'车间一', partner_type:'INTERNAL_WORKSHOP' },
      ] })
    await open(WAREHOUSE_HOME + '/semi-finished-warehouse/inventory?factory=huakang-c&view=pending-issues')
    await wrapper!.findAll('button').find(b => b.text() === '登记领料申请')!.trigger('click')
    await flushPromises()
    const form = new DOMWrapper(document.body).get('form[role="dialog"]')
    const field = (label: string) => form.get<HTMLInputElement>('[aria-label="' + label + '"]')
    const submit = form.get('button[type="submit"]')
    expect(submit.attributes('disabled')).toBeDefined()
    await field('来源单号').setValue('LL-2706')
    expect(field('纸单行号').element.value).toBe('2')
    await field('物料产品编码').setValue('PT-01')
    expect(field('原单位').element.value).toBe('片')
    await field('加工状态').setValue('车缝完成')
    await field('往来单位').setValue('车间一')
    expect(field('本次数量').element.closest('details')).toBeNull()
    expect(field('来单部门').element.closest('details')?.open).toBe(false)
    await field('本次数量').setValue('0')
    expect(submit.attributes('disabled')).toBeDefined()
    await field('本次数量').setValue('8')
    expect(submit.attributes('disabled')).toBeUndefined()
    await field('纸单行号').setValue('1')
    expect(submit.attributes('disabled')).toBeDefined()
    await field('纸单行号').setValue('2')
    await form.trigger('submit')
    await flushPromises()
    expect(warehouseOperationsApi.post).toHaveBeenCalledWith('semi', expect.objectContaining({
      kind:'REQUEST',source_no:'LL-2706',source_line:'2',item_code:'PT-01',item_name:'配套耳片',
      process_state:'车缝完成',quantity:'8',unit:'片',counterparty:'车间一',
    }))
  })

  it('sends notice hold and permits disposition through correct rather than operate', async () => {
    const normal = { id: 'N', item_name: '车衣', item_code: 'A', process_state: '车缝完成', unit: '件',
      quantity: '4', available_quantity: '4', quality_status: 'PENDING_INSPECTION', location_verified: true,
      location_id: 'A1', location: '一仓／A01' } as WarehouseOperationsWorkspace['stock'][number]
    const held = { ...normal, id: 'H', quality_status: 'HOLD' as const, available_quantity: '0' }
    const bad = { ...normal, id: 'D', batch_bucket: 'DEFECT_PENDING' as const, available_quantity: '0' }
    const state: WarehouseOperationsWorkspace = { revision: 2, stock: [normal, held, bad], documents: [],
      permissions: { ...readonlyPermissions, correct: true },
      locations: [{ id: 'A1', warehouse: '一仓', code: 'A01', label: '一仓／A01', status: 'ACTIVE', revision: 1 }] }
    const workspace = vi.mocked(warehouseOperationsApi.workspace)
    workspace.mockResolvedValueOnce(state)
    const router = await open(`${WAREHOUSE_HOME}/semi-finished-warehouse/inventory?factory=huakang-c&view=stock`)
    const body = new DOMWrapper(document.body)
    async function record(label: string, kind: string, amount = '', place = false) {
      const rows = wrapper!.findAll('tbody tr')
      await chooseMenu(rows[kind === 'STOCK_RELEASE' ? 1 : 0]!, label)
      const dialog = body.get('form[role="dialog"]')
      await dialog.get('[aria-label="业务依据"]').setValue('按通知办理')
      await dialog.get('[aria-label="确认人"]').setValue('确认甲')
      if (amount) await dialog.get('[aria-label="本次数量"]').setValue(amount)
      if (place) await dialog.get('[aria-label="目标仓位"]').setValue('A1')
      workspace.mockResolvedValueOnce(state)
      await dialog.trigger('submit'); await flushPromises()
      expect(warehouseOperationsApi.post).toHaveBeenLastCalledWith('semi',
        expect.objectContaining({ kind, reason: '按通知办理', responsible_person: '确认甲', quantity: amount }))
    }
    await record('暂停发料', 'STOCK_HOLD')
    expect(wrapper!.text()).toContain('已按通知暂停发料')
    await record('解除暂停', 'STOCK_RELEASE')
    expect(wrapper!.text()).toContain('已解除暂停')
    workspace.mockResolvedValueOnce(state)
    await router.push(`${WAREHOUSE_HOME}/semi-finished-warehouse/exceptions?factory=huakang-c&view=rework`); await flushPromises()
    await record('转回正常库存', 'DEFECT_TO_NORMAL', '2', true)
    await record('不良报废结案', 'DEFECT_SCRAP', '1')
    expect(wrapper!.findAll('button').some(button => button.text() === '送修')).toBe(false)
  })

  it('keeps the supervisor log and corrections read-only, follows the exact hold and corrects it there', async () => {
    const base = WAREHOUSE_HOME + '/semi-finished-warehouse'
    const hold = { id: 'SF-12af', kind: 'STOCK_HOLD', sequence: 4, actor_name: '仓甲', business_date: '2026-11-02',
      batch_snapshot: {id:'batch-13',location_label:'成品一仓／A01',lot:'批13',quantity:'3',unit:'件'},
      data: { source_no: '通知-009', responsible_person: '李主管', reason: '复检通知', item_name: '小熊', unit:'件', quantity:'0', original_id:'' } } as WarehouseDocument
    const undo = { ...hold, id: 'SF-13af', kind: 'CORRECTION' as const, data: { ...hold.data, original_id: hold.id, reversed_kind: hold.kind, reason:'通知更正' } }
    const permissions = { ...readonlyPermissions, operate: true, correct: true }
    const state = { revision: 10, stock: [], documents: [hold,undo], permissions }
    vi.mocked(warehouseOperationsApi.semiDocuments).mockResolvedValue({ revision:10,rows:[hold,undo],related:[],actors:['仓甲'],page:1,page_size:50,total:2,permissions })
    const router = await open(base + '/activity?factory=huakang-c')
    const body = new DOMWrapper(document.body)
    const log = wrapper!.get('tbody tr')
    expect(log.findAll('button').map(b => b.text())).toEqual(['详情'])
    expect(log.text()).toContain('涉及 3 件')
    expect(log.text()).toContain('成品一仓／A01')
    expect(log.text()).not.toContain('0 件')
    await log.get('button').trigger('click'); await flushPromises()
    let dialog = body.get('[role=dialog]')
    expect(dialog.findAll('button').some(b => ['冲销','退料','办理出库'].includes(b.text()))).toBe(false)
    vi.mocked(warehouseOperationsApi.workspace).mockResolvedValueOnce(state)
    await dialog.get('a').trigger('click'); await flushPromises()
    expect(router.currentRoute.value.query).toMatchObject({ view:'holds',holds_lane:'history',record:hold.id })
    dialog = body.get('[role=dialog]')
    expect(dialog.text()).toContain('复检通知')
    expect(dialog.text()).toContain('涉及 3 件')
    expect(dialog.text()).toContain('库存数量不变')
    expect(dialog.text()).not.toContain('0 件')
    expect(wrapper!.get('tbody').text()).toContain('涉及 3 件')
    await dialog.findAll('button').find(b => b.text() === '冲销')!.trigger('click'); await flushPromises()
    const locked=body.get('form[role=dialog] [aria-label="锁定的关联原单"]')
    expect(locked.text()).toContain('通知-009')
    expect(locked.text()).toContain('涉及 3 件')
    expect(locked.text()).not.toContain('0 件')
    expect(locked.text()).toContain('2026-11-02')
    expect(body.find('form[role=dialog] select[aria-label="关联原单"]').exists()).toBe(false)
    await body.get('form[role=dialog]').trigger('keydown',{ key:'Escape' }); await flushPromises()
    vi.mocked(warehouseOperationsApi.workspace).mockResolvedValueOnce(state)
    await router.push(base + '/exceptions?factory=huakang-c&view=differences&record=' + undo.id); await flushPromises()
    expect(body.get('[role=dialog]').text()).toContain('通知更正')
    await body.get('[aria-label="关闭详情"]').trigger('click'); await flushPromises()
    const row = wrapper!.get('tbody tr')
    expect(wrapper!.findAll('tbody tr')).toHaveLength(1)
    expect(row.text()).toContain('暂停发料')
    expect(row.findAll('button').map(b => b.text())).toEqual(['详情'])
    expect(row.get('a').attributes('href')).toContain('record=' + hold.id)
    await wrapper!.get('[aria-label="更正原业务"]').setValue('STOCK_RELEASE')
    expect(wrapper!.findAll('tbody tr')).toHaveLength(0)
    await wrapper!.findAll('button').find(b => b.text() === '清空筛选')!.trigger('click')
    expect(wrapper!.findAll('tbody tr')).toHaveLength(1)
    expect(warehouseOperationsApi.post).not.toHaveBeenCalled()
  })

  it('loads actual stock when a movement detail leads back to a partly issued request', async () => {
    const request = { id:'req',kind:'REQUEST',issued_quantity:'2',business_date:'2026-11-02',sequence:1,actor_name:'仓甲',
      data:{original_id:'',item_code:'P',item_name:'小熊',process_state:'缝好',unit:'件',quantity:'5',counterparty:'包装组',source_no:'申领纸单'} } as WarehouseDocument
    const issue = { ...request,id:'iss',kind:'ISSUE' as const,data:{...request.data,original_id:request.id,quantity:'2'} }
    const batch = { ...request.data,id:'real',quantity:'3',available_quantity:'3',quality_status:'QUALIFIED',
      location_verified:true,location:'A01',lot:'唯一可发批' } as WarehouseOperationsWorkspace['stock'][number]
    const permissions = { ...readonlyPermissions,operate:true }
    vi.mocked(warehouseOperationsApi.semiDocuments).mockResolvedValue({revision:2,rows:[issue],related:[request],actors:[],page:1,page_size:50,total:1,permissions})
    await open(WAREHOUSE_HOME + '/semi-finished-warehouse/inventory?factory=huakang-c&view=movements')
    vi.mocked(warehouseOperationsApi.workspace).mockResolvedValue({revision:2,documents:[issue,request],stock:[batch],permissions})
    const body = new DOMWrapper(document.body)
    await wrapper!.get('tbody tr').findAll('button').find(b => b.text() === '详情')!.trigger('click'); await flushPromises()
    await body.get('[role=dialog] dd button').trigger('click'); await flushPromises()
    await body.get('[role=dialog]').findAll('button').find(b => b.text() === '办理出库')!.trigger('click'); await flushPromises()
    const form = body.get('form[role=dialog]')
    expect(form.get('[aria-label="已关联领料申请"]').text()).toContain('申领纸单')
    expect(form.get('[aria-label="出库批次"]').text()).toContain('唯一可发批')
  })

  it('follows a correction through an off-page raw return to its processing history', async () => {
    const base = WAREHOUSE_HOME + '/semi-finished-warehouse'
    const send = { id:'send', kind:'PROCESS_SEND', business_date:'2026-11-02', sequence:1, actor_name:'仓管',
      data:{ original_id:'', source_no:'发出纸单', item_name:'待加工件', quantity:'6', unit:'件' } } as WarehouseDocument
    const returned = { ...send, id:'returned', kind:'RETURN' as const, data:{ ...send.data, original_id:send.id, source_no:'加工退回纸单' } }
    const undo = { ...send, id:'undo', kind:'CORRECTION' as const, data:{ ...send.data, original_id:returned.id, reversed_kind:'RETURN', source_no:'退回更正纸单' } }
    vi.mocked(warehouseOperationsApi.semiDocuments).mockResolvedValue({ revision:11, rows:[undo], related:[returned], actors:[],
      page:1, page_size:50, total:1, permissions:readonlyPermissions })
    const router = await open(base + '/activity?factory=huakang-c')
    const state = { revision:11, documents:[send,returned,undo], stock:[], permissions:readonlyPermissions }
    vi.mocked(warehouseOperationsApi.workspace).mockResolvedValue(state)
    await wrapper!.get('tbody tr button').trigger('click'); await flushPromises()
    const body = new DOMWrapper(document.body)
    await body.get('[role=dialog] dd button').trigger('click'); await flushPromises()
    const link = body.get('[role=dialog] a')
    expect(link.attributes('href')).toContain('processing_lane=returns')
    await link.trigger('click'); await flushPromises()
    expect(router.currentRoute.value.query).toMatchObject({ view:'processing',processing_lane:'returns',record:returned.id })
    expect(body.get('[role=dialog]').text()).toContain('加工退回纸单')
  })

  it('preserves the log search across an unchanged session refresh and clears it on an actual access change', async () => {
    await open(WAREHOUSE_HOME+'/semi-finished-warehouse/activity?factory=huakang-c&view=all')
    const search=()=>wrapper!.get<HTMLInputElement>('[aria-label="搜索半成品仓"]')
    await search().setValue('出库单 GS-04')
    shellAuth.currentUser={...shellAuth.currentUser}
    await flushPromises()
    expect(search().element.value).toBe('出库单 GS-04')
    shellAuth.authorizationVersion++
    await flushPromises()
    expect(search().element.value).toBe('')
    await search().setValue('另一笔')
    shellAuth.currentUser={id:'other'}
    await flushPromises()
    expect(search().element.value).toBe('')
  })

  it('clears semi search between business views and hides it on pages with their own lookup', async () => {
    const base = WAREHOUSE_HOME + '/semi-finished-warehouse'
    const router = await open(base + '/receipts?factory=huakang-c&view=history')
    await wrapper!.get('[aria-label="搜索半成品仓"]').setValue('旧单')
    await router.push(base + '/receipts?factory=huakang-c&view=processing'); await flushPromises()
    expect(wrapper!.get<HTMLInputElement>('[aria-label="搜索半成品仓"]').element.value).toBe('')
    for (const [section,view] of [['receipts','import-review'],['inventory','opening'],['inventory','stocktake']]) {
      await router.push(base + '/' + section + '?factory=huakang-c&view=' + view); await flushPromises()
      expect(wrapper!.find('[aria-label="搜索半成品仓"]').exists()).toBe(false)
    }
  })

  it('uses the server page for semi movements and clears prior rows while moving between pages', async () => {
    const row = { id: 'Q', kind: 'RECEIPT', sequence: 5, business_date: '2026-11-26', actor_name: '仓管',
      data: { item_name: '前页收货', item_code: 'A', unit: '件', quantity: '1' } } as WarehouseDocument
    const request = vi.mocked(warehouseOperationsApi.semiDocuments)
    const state = { page: 1, page_size: 50, revision: 5, total: 51, actors: ['仓管'], permissions: readonlyPermissions,
      rows: [row], related: [] }
    request.mockResolvedValueOnce(state)
    const workspace = vi.mocked(warehouseOperationsApi.workspace)
    const priorCount = workspace.mock.calls.length
    await open(`${WAREHOUSE_HOME}/semi-finished-warehouse/inventory?factory=huakang-c&view=movements`)
    expect(wrapper!.text()).toContain('前页收货')
    let loaded: (page: typeof state) => void = () => {}
    request.mockImplementationOnce(() => new Promise(resolve => { loaded = resolve }))
    await wrapper!.findAll('button').find(button => button.text() === '下一页')!.trigger('click')
    expect(wrapper!.text()).not.toContain('前页收货')
    expect(request).toHaveBeenLastCalledWith(expect.objectContaining({ view: 'movements', page: 2 }))
    loaded({ ...state, page: 2, rows: [{ ...row, id: 'P', data: { ...row.data, item_name: '次页收货' } }] })
    await flushPromises()
    expect(wrapper!.text()).toContain('次页收货')
    expect(workspace.mock.calls).toHaveLength(priorCount)
  })

  it('rechecks factory changes on the mounted workspace', async () => {
    const router = await open(`${WAREHOUSE_HOME}/semi-finished-warehouse/inventory?factory=huakang-c`)
    await router.push(`${WAREHOUSE_HOME}/semi-finished-warehouse/inventory?factory=huakang-d`)
    await flushPromises()
    expect(router.currentRoute.value.fullPath).toBe(`${WAREHOUSE_HOME}?factory=huakang-d`)
    expect(wrapper!.find('.warehouse-shell').exists()).toBe(false)
  })
})

describe('半成品仓授权边界',()=>{
  it('其他厂区的同名职责不显示本仓办理按钮，也不预取仓库资料',async()=>{
    can.mockImplementation((code,factory,department)=>code==='semi_operations:read'&&factory==='huakang-a'&&department==='pmc-warehouse')
    await open(WAREHOUSE_HOME+'/semi-finished-warehouse/inventory?factory=huakang-c&view=stock')
    expect(can).toHaveBeenCalledWith('semi_operations:read','huakang-c','pmc-warehouse')
    expect(wrapper!.text()).toContain('当前账号无权查看华康 C 半成品仓')
    expect(wrapper!.text()).toContain('返回仓管首页')
    expect(wrapper!.find('[aria-label="搜索半成品仓"]').exists()).toBe(false)
    expect(wrapper!.text()).not.toContain('登记直接出库')
    expect(warehouseOperationsApi.workspace).not.toHaveBeenCalled()
  })
})
