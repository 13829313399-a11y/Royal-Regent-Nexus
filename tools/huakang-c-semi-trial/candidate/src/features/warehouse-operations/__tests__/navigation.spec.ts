import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mount, flushPromises, DOMWrapper, type VueWrapper } from '@vue/test-utils'
import { createMemoryHistory, createRouter, RouterView } from 'vue-router'
import { createPinia } from 'pinia'
import { warehouseOperationsRoutes } from '../routes'
import { WAREHOUSES, WAREHOUSE_HOME, warehousePath } from '../navigation'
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
vi.mock('@/stores/auth', () => ({ useAuthStore: () => ({ currentUser: { id: 'warehouse' }, authorizationVersion: 1, isConfirmingSession:false }) }))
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
vi.mock('@/api/materialHandover', () => ({ handoverApi: () => ({ pendingDeliveries: vi.fn().mockResolvedValue({ total: 0, items: [], stock_totals: [] }) }) }))
const receivingApi = vi.hoisted(() => ({ receipts: vi.fn().mockResolvedValue({ total: 0, items: [] }), stock: vi.fn().mockResolvedValue({ total: 0, items: [] }) }))
vi.mock('@/api/fabricMaster', () => ({ fabricMasterApi: { list: vi.fn().mockResolvedValue({ items: [], total: 0, can_manage: true }), candidates: vi.fn().mockResolvedValue([]) } }))
vi.mock('@/api/semiMaster', () => ({ semiMasterApi: catalogApi }))
vi.mock('@/api/fabricReceiving', () => ({ fabricReceivingApi: receivingApi, materialCategoryLabels: { FABRIC: '布料', ACCESSORY: '辅料', THREAD: '线' } }))
vi.mock('@/api/warehouseOperations', () => ({ warehouseOperationsApi: { pendingRequests: vi.fn().mockResolvedValue({ total: 0, items: [] }), orderSummary: vi.fn().mockResolvedValue({ rows: [], details: [], totals: [], suppliers: [], basis: '仅已记收发', version: 'test' }), monthly: vi.fn().mockResolvedValue({ parties: [], summary: [], totals: [], details: [], basis: '按业务月份核对', version: 'test' }), workspace: vi.fn().mockResolvedValue({ revision: 0, stock: [], documents: [], order_progress: [], permissions: { read: true, operate: true, quality: false, correct: false } }), semiDocuments: vi.fn(), post: vi.fn() } }))
vi.mock('@/api/fabricInventorySetup', () => ({ fabricInventorySetupApi: { workspace: vi.fn().mockResolvedValue({ openings: [], counts: [], permissions: { read: true, operate: true, correct: false } }) } }))
vi.mock('@/api/fabricCustomerInventory', () => ({ unassignedCustomer: '未注明客户', fabricCustomerInventoryApi: {
  report: vi.fn().mockResolvedValue({ groups: [], units: [], options: { customers: [], currencies: [], locations: [], warehouses: [] }, batch_count: 0, version: 'test' }),
} }))
let wrapper: VueWrapper | undefined
beforeEach(() => {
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
  it('falls back from the retired fabric missing-data view and keeps exception search separate from inventory', async () => {
    const router = await open(`${WAREHOUSE_HOME}/fabric-warehouse/exceptions?factory=huakang-c&view=missing`)
    expect(wrapper!.findAll('.warehouse-tabs button').map(button => button.text())).toEqual(['单据更正', '受限库存'])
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
  it('shows fabric dashboard counting rules in the guide and keeps document previews off the dashboard', async () => {
    await open(`${WAREHOUSE_HOME}/fabric-warehouse/overview?factory=huakang-c&view=pending`)
    const dashboard = wrapper!.get('.fabric-dashboard')
    expect(dashboard.findAll('.stat-card')).toHaveLength(4)
    expect(dashboard.text()).not.toMatch(/统计口径|查看单据字段样式|预览收料单|预览发料单|预览库存详情/)
    const trigger = wrapper!.get<HTMLButtonElement>('[aria-label="打开仓库使用说明"]')
    trigger.element.focus()
    await trigger.trigger('click')
    const body = new DOMWrapper(document.body)
    await vi.waitFor(() => expect(body.find('.fabric-guide-dialog').exists()).toBe(true))
    const dialog = body.get('.fabric-guide-dialog[role="dialog"]')
    await dialog.get('[aria-label="查找教程步骤"]').setValue('采购追货 按明细')
    expect(dialog.text()).toContain('每天先看工作看板')
    expect(dialog.text()).toContain('两项分别看，不能相加')
    await dialog.get('[aria-label="关闭使用教程"]').trigger('click')
    await flushPromises()
    expect(body.find('.fabric-guide-dialog').exists()).toBe(false)
    expect(document.activeElement).toBe(trigger.element)
  })

  it('passes the guide destination to the router and keeps the original semi guide', async () => {
    const router = await open(`${WAREHOUSE_HOME}/fabric-warehouse/overview?factory=huakang-c`)
    const body = new DOMWrapper(document.body)
    await wrapper!.get('[aria-label="打开仓库使用说明"]').trigger('click')
    await vi.waitFor(() => expect(body.find('.fabric-guide-dialog').exists()).toBe(true))
    await body.get('#fabric-guide-monthly .fabric-guide-destinations button:last-child').trigger('click')
    await flushPromises()
    expect(body.find('.fabric-guide-dialog').exists()).toBe(false)
    expect(router.currentRoute.value.path).toBe(`${WAREHOUSE_HOME}/fabric-warehouse/closing`)
    expect(router.currentRoute.value.query).toMatchObject({ factory: 'huakang-c', view: 'customer-inventory' })
    await router.push(`${WAREHOUSE_HOME}/semi-finished-warehouse/overview?factory=huakang-c`)
    await flushPromises()
    await wrapper!.get('[aria-label="打开仓库使用说明"]').trigger('click')
    await flushPromises()
    expect(body.get('.warehouse-guide[role="dialog"]').text()).toContain('半成品仓使用说明')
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
    const destination = `${WAREHOUSE_HOME}/semi-finished-warehouse/receipts?factory=huakang-c`
    await router.push(destination); await flushPromises()
    expect(router.currentRoute.value.path).toContain('/fabric-warehouse/receipts')
    expect(body.get<HTMLInputElement>('input[aria-label="物料编码"]').element.value).toBe('FAB-001')
    confirm.mockReturnValue(true)
    await router.push(destination); await flushPromises()
    expect(body.find('[role="dialog"]').exists()).toBe(false)
    expect(wrapper!.text()).not.toContain('查看单据字段样式')
    await wrapper!.findAll('button').find(button => button.text() === '登记实收')!.trigger('click'); await flushPromises()
    const form = body.get('form[role="dialog"]')
    expect(form.get<HTMLInputElement>('input[aria-label="物料产品编码"]').element.value).toBe('')
    expect(form.get('input[aria-label="加工状态"]').exists()).toBe(true)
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
          if (warehouse.id === 'fabric-warehouse' && section.path === 'inventory') await wrapper!.get('[aria-label="选择业务分区"]').setValue(view.id)
          else await wrapper!.findAll('.warehouse-tabs button')[index]!.trigger('click')
          await flushPromises()
        }
        if (wrapper!.find('.fabric-procurement').exists()) {
          if (view.id === 'pending') {
            expect(wrapper!.text()).toContain('按供应商和物料查看待收与复期')
            expect(wrapper!.findAll('a').map(link => link.text())).toContain('送货单入库')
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
          expect(wrapper!.get('.semi-catalog h2').text()).toBe(view.title)
          expect(wrapper!.get('.semi-catalog').text()).toContain('暂无')
          // Operating permission alone must not permit master-data changes.
          expect(wrapper!.findAll('.semi-catalog button').some(button => button.text().startsWith('新增'))).toBe(false)
          continue
        }
        if (wrapper!.find('.inventory-setup').exists()) {
          expect(wrapper!.get('.setup-heading h2').text()).toBe(view.title)
          expect(wrapper!.text()).not.toContain('当前栏目尚待建设')
          continue
        }
        if (wrapper!.find('.fabric-order-summary').exists()) {
          expect(wrapper!.get('.fabric-order-summary h2').text()).toBe(view.title)
          expect(wrapper!.text()).toContain('当前条件下没有已登记记录')
          expect(wrapper!.get('.order-modes').text()).toContain('调整明细')
          continue
        }
        if (wrapper!.find('.fabric-monthly').exists()) {
          expect(wrapper!.get('.fabric-monthly h2').text()).toBe(view.title)
          expect(wrapper!.text()).toContain('实时数量核对 · 未关账')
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
        if (wrapper!.find('.fabric-closing-pending').exists()) {
          expect(wrapper!.text()).toContain('正式月结确认与历史版本尚未开放')
          expect(wrapper!.find('.warehouse-list-toolbar').exists()).toBe(false)
          expect(wrapper!.get('[aria-label="月结记录关键字筛选"]').attributes('disabled')).toBeDefined()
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
    const entryLinks = wrapper!.findAll('.fabric-receiving-actions a')
    expect(entryLinks.map(link => [link.text(), link.attributes('href')])).toEqual([
      ['送货单入库', '/modules/pmc-warehouse/material-handover?factory=huakang-c&tab=documents'],
      ['扫码入库', '/modules/pmc-warehouse/material-handover?factory=huakang-c&tab=scan'],
    ])
    expect(api.apply).not.toHaveBeenCalled()
    expect(api.lines).toHaveBeenLastCalledWith('PENDING', '', 0, 'OUTSTANDING', expect.objectContaining({ sort: 'OVERDUE' }))
    await wrapper!.findAll('.warehouse-tabs button').find(button => button.text() === '订单导入')!.trigger('click')
    await flushPromises()
    expect(wrapper!.find('input[type=file]').exists()).toBe(true)
    expect(wrapper!.find('.fabric-receiving-actions').exists()).toBe(false)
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
    expect(wrapper!.findAll('.warehouse-tabs button').map(button => button.text())).toEqual(['库存台账', '领料申请', '委外加工', '收发记录', '订单收发汇总', '库存盘点', '期初库存'])
    expect(wrapper!.get('.warehouse-tabs button[aria-pressed=true]').text()).toBe('收发记录')
    expect(wrapper!.find('.fabric-inventory-record-tabs').exists()).toBe(false)
    expect(wrapper!.get<HTMLSelectElement>('[aria-label="收发业务类型"]').element.value).toBe('TRANSFER')
    expect(wrapper!.get('.warehouse-table-heading h2').text()).toBe('收发记录')
    expect(wrapper!.findAll('[aria-label="选择业务分区"] option').map(option => option.text())).toEqual(['库存台账', '领料申请', '委外加工', '收发记录', '订单收发汇总', '库存盘点', '期初库存'])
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
    expect(heading.findAll('button').map(button => button.text())).toEqual(['刷新', '同订单配套发料'])
    expect(heading.text()).toContain('多张领料单统一选缸，确认后分别更新进度。')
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
    expect(wrapper!.get('.warehouse-table-heading h2, .stock-heading h2').text()).toBe('包装交接')
    await wrapper!.findAll('.warehouse-rail a').find(link => link.text() === '收料入库')!.trigger('click')
    await flushPromises()
    await wrapper!.findAll('.warehouse-rail a').find(link => link.text() === '库存管理')!.trigger('click')
    await flushPromises()
    expect(router.currentRoute.value.query.view).toBe('packaging')
    expect(wrapper!.get('.warehouse-table-heading h2, .stock-heading h2').text()).toBe('包装交接')
    await wrapper!.get('.warehouse-mobile-view select').setValue('movements')
    await flushPromises()
    expect(router.currentRoute.value.query.view).toBe('movements')
    router.back()
    await flushPromises()
    expect(wrapper!.get('.warehouse-table-heading h2, .stock-heading h2').text()).toBe('包装交接')
    const sharedUrl = router.currentRoute.value.fullPath
    wrapper!.unmount()
    wrapper = undefined
    await open(sharedUrl)
    expect(wrapper!.get('.warehouse-table-heading h2, .stock-heading h2').text()).toBe('包装交接')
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
    expect(form.get<HTMLSelectElement>('[aria-label="关联原单"]').element.value).toBe(issue.id)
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
    expect(form.get('footer button[type="submit"]').text()).toBe('确认保存')
    expect(form.findAll('[role="alert"]')).toHaveLength(1)
  })

  it('shows the authorized quick-create entry and feeds a saved unit back into the same form', async () => {
    const workspace = vi.mocked(warehouseOperationsApi.workspace)
    workspace.mockResolvedValueOnce({ revision: 1, stock: [], documents: [], order_progress: [], master_records: [],
      permissions: { read: true, operate: true, master: true, quality: false, correct: false } })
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
    expect(cards()[0]!.text()).toContain('暂不可用')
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
        await axis.findAll('button').find(b => b.text() === '代录签收')!.trigger('click'); await flushPromises()
        const original = body.get<HTMLSelectElement>('form [aria-label="关联原单"]')
        expect(original.element.value).toBe(pack.id)
        expect(original.element.disabled).toBe(true)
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
    await form.get('[aria-label="目标仓位"]').setValue('一仓／A01')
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
    const writes = ['登记无原单不良退回', '登记返修回仓', '返修结案', '送修', '调仓', '补挂放产明细', '冲销']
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
    expect(wrapper!.text()).toContain('业务日期 2026-10-27')
    expect(wrapper!.text()).toContain('登记时间 2026-11-26 14:30')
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
    expect(form.get('details [aria-label="纸单行号"]').element).toHaveProperty('value', '1')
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
      if (place) await dialog.get('[aria-label="目标仓位"]').setValue('一仓／A01')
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
      data: { source_no: '通知-009', responsible_person: '李主管', reason: '复检通知', item_name: '小熊', unit:'件', quantity:'3', original_id:'' } } as WarehouseDocument
    const undo = { ...hold, id: 'SF-13af', kind: 'CORRECTION' as const, data: { ...hold.data, original_id: hold.id, reversed_kind: hold.kind, reason:'通知更正' } }
    const permissions = { ...readonlyPermissions, operate: true, correct: true }
    const state = { revision: 10, stock: [], documents: [hold,undo], permissions }
    vi.mocked(warehouseOperationsApi.semiDocuments).mockResolvedValue({ revision:10,rows:[hold,undo],related:[],actors:['仓甲'],page:1,page_size:50,total:2,permissions })
    const router = await open(base + '/activity?factory=huakang-c')
    const body = new DOMWrapper(document.body)
    const log = wrapper!.get('tbody tr')
    expect(log.findAll('button').map(b => b.text())).toEqual(['详情'])
    await log.get('button').trigger('click'); await flushPromises()
    let dialog = body.get('[role=dialog]')
    expect(dialog.findAll('button').some(b => ['冲销','退料','办理出库'].includes(b.text()))).toBe(false)
    vi.mocked(warehouseOperationsApi.workspace).mockResolvedValueOnce(state)
    await dialog.get('a').trigger('click'); await flushPromises()
    expect(router.currentRoute.value.query).toMatchObject({ view:'holds',holds_lane:'history',record:hold.id })
    dialog = body.get('[role=dialog]')
    expect(dialog.text()).toContain('复检通知')
    await dialog.findAll('button').find(b => b.text() === '冲销')!.trigger('click'); await flushPromises()
    expect(body.get<HTMLSelectElement>('form[role=dialog] [aria-label="关联原单"]').element.value).toBe(hold.id)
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
