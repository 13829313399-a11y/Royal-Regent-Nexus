import { defineComponent, reactive, type Component } from 'vue'
import { createPinia } from 'pinia'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'
import CartonProcurementView from '../CartonProcurementView.vue'
import CartonQuickAssetLibrary from '@/components/CartonQuickAssetLibrary.vue'
import { cartonQuickAssetsApi } from '@/api/cartonQuickAssets'
import { quickAsset } from '@/components/__tests__/cartonQuickAssetFixtures'
import { guardCartonNavigation } from '@/features/carton-procurement/navigationGuard'
import * as quickAccess from '@/features/carton-procurement/quickAssets'
vi.mock('@/components/CartonMaterialsWorkspace.vue', () => ({ default: { template: '<section data-testid="order-materials-entry" />' } }))
vi.mock('@/components/CartonMaterialsSourceButton.vue', () => ({ default: { template: '<button>订单资料</button>' } }))
import CartonActionNotice from '@/components/CartonActionNotice.vue'
import CartonScheduleBatchDialog from '@/components/CartonScheduleBatchDialog.vue'
import CartonOrderLedgerRow from '@/components/CartonOrderLedgerRow.vue'
import CartonOrderReceiptDialog from '@/components/CartonOrderReceiptDialog.vue'
import CartonOrderBatchActionDialog from '@/components/CartonOrderBatchActionDialog.vue'
import CartonSpecialRequests from '@/components/CartonSpecialRequests.vue'
import CartonSpecialOrderActions from '@/components/CartonSpecialOrderActions.vue'
import CartonPriceCorrectionDialog from '@/components/CartonPriceCorrectionDialog.vue'
import { buildBusinessOrderAlerts } from '@/features/carton-procurement/businessAlerts'
import { inventoryMovements } from '@/features/carton-procurement/demoData'
import { scheduleOrderReminder } from '@/lib/cartonScheduleDeadline'
import { scheduleDemandSnapshot, scheduleMarkChanges } from '@/features/carton-procurement/scheduleDemand'
import type { CartonDashboardWorkspace } from '@/api/cartonDashboard'
import type { CartonOrderResponse, CartonExceptionResponse, CartonReceiptResponse } from '@/api/cartonProcurement'
import { cartonMasterApi, emptyMaster } from '@/api/cartonMaster'
import type { CartonImportBatchResponse, CartonImportPreviewRow, CartonScheduleOrderMark } from '@/api/cartonProcurement'
import type { SplitRecord } from '@/api/cartonOrderSplits'
import type { WorkEntry } from '@/features/work-center/types'
import { cartonCustomerResponsibilitiesApi } from '@/api/cartonCustomerResponsibilities'
import type { PendingSupplierShipments } from '@/api/cartonSupplierPortal'
import { orderDraftKey, readOrderDraft, writeOrderDraft } from '@/features/carton-procurement/orderDraft'
import { dimensionPreferenceKey } from '@/features/carton-procurement/dimensionPreference'
import { clearScheduleBatchDraft, writeScheduleBatchDraft } from '@/features/carton-procurement/scheduleBatch'
import { formatBusinessDateTime } from '@/lib/dateTime'
import type { SupplierOrderSource } from '@/features/carton-procurement/supplierOrderSource'
const scheduleMarksApiMock = vi.hoisted(() => ({ get: vi.fn() }))
vi.mock('@/api/cartonScheduleMarks', () => ({ cartonScheduleMarksApi: scheduleMarksApiMock }))

const movementHistoryApiMock = vi.hoisted(() => ({ list: vi.fn() }))
vi.mock('@/api/cartonMovementHistory', () => ({ cartonMovementHistoryApi: movementHistoryApiMock }))

vi.mock('@/api/cartonBatchOrders', () => ({ cartonBatchOrdersApi: { append: vi.fn(), template: vi.fn(), preview: vi.fn(), importDemands: vi.fn() } }))

vi.mock('@/api/cartonCustomerResponsibilities', () => ({ emptyResponsibilities: () => ({ can_manage: false, unrestricted: false, own_customer_codes: [], users: [], customers: [] }), cartonCustomerResponsibilitiesApi: { get: vi.fn(async () => ({ can_manage: true, unrestricted: true, own_customer_codes: [], users: [], customers: [] })) } }))

const dashboardMock = vi.hoisted(() => ({ workspace: vi.fn(), context: vi.fn(), batch: vi.fn() }))
vi.mock('@/api/cartonDashboard', () => ({ cartonDashboardApi: dashboardMock }))

const unifiedApiMock = vi.hoisted(() => ({ ledger: vi.fn(), scheduleDifferences: vi.fn(), list: vi.fn(), selected: vi.fn(), batchAction: vi.fn() }))
vi.mock('@/api/cartonSpecialRequests', () => ({ cartonSpecialRequestsApi: unifiedApiMock }))
const deliveryApiMock = vi.hoisted(() => ({ list: vi.fn(), warehouseReceive: vi.fn() }))
vi.mock('@/api/cartonUnifiedDeliveries', async original => ({ ...await original<typeof import('@/api/cartonUnifiedDeliveries')>(), cartonUnifiedDeliveriesApi: deliveryApiMock }))

const routerReplaceMock = vi.hoisted(() => vi.fn())
const routerPushMock = vi.hoisted(() => vi.fn())
const routeState = vi.hoisted(() => ({
  query: { factory: 'huaxing' } as Record<string, string>,
}))
const appStoreMock = vi.hoisted(() => ({
  activeProductionFactory: { id: 'huaxing', name: '华兴', shortName: '华兴' },
  setActiveFactory: vi.fn(),
}))
const authStoreMock = vi.hoisted(() => ({
  can: vi.fn(() => true),
  currentUser: null as { id: string; authorization_version?: number; identity: { employment_epoch: number; effective_context_key?: string } } | null,
  authorizationVersion: 1,
}))
const authStoreState = reactive(authStoreMock)
const systemApiMock = vi.hoisted(() => ({ listNotifications: vi.fn() }))
const workCenterApiMock = vi.hoisted(() => ({ snapshot: vi.fn<(...args: unknown[]) => Promise<{ items: Partial<WorkEntry>[]; query: { filtered_total: number } }>>() }))
vi.mock('@/api/workCenter', () => ({ workCenterApi: workCenterApiMock }))
const supplierPortalApiMock = vi.hoisted(() => ({ workspace: vi.fn(), pendingShipments: vi.fn<(...args: unknown[]) => Promise<PendingSupplierShipments>>() }))
vi.mock('@/api/cartonSupplierPortal', () => ({ cartonSupplierPortalApi: supplierPortalApiMock }))
const workCenterStoreState = reactive<{ bell: { context: { viewer_key: string }; health: { as_of: string } } | null }>({ bell: null })
vi.mock('@/stores/workCenter', () => ({ useWorkCenterStore: () => workCenterStoreState }))
const cartonApiMock = vi.hoisted(() => ({
  synchronizeBusinessCustomers: vi.fn(),
  listCustomers: vi.fn(),
  createCustomer: vi.fn(),
  updateCustomer: vi.fn(),
  deleteCustomer: vi.fn(),
  listOrders: vi.fn(),
  listOrdersPage: vi.fn(),
  supplierPromiseNotices: vi.fn(),
  acknowledgePromiseNotice: vi.fn(),
  scheduleOrders: vi.fn(), scheduleEvidence: vi.fn(), reviewScheduleChange: vi.fn(), reviewScheduleChanges: vi.fn(), orderScheduleChanges: vi.fn(),
  selectedOrders: vi.fn(),
  listMovements: vi.fn(),
  listInventoryBalances: vi.fn(),
  createInventoryMovement: vi.fn(),
  relocateInventory: vi.fn(),
  createInventoryMovementsBulk: vi.fn(),
  reverseInventoryMovement: vi.fn(),
  listInventorySummary: vi.fn(),
  listAuditEvents: vi.fn(), listAuditEventsPage: vi.fn(), auditDetail: vi.fn(),
  listClosings: vi.fn(),
  listExceptions: vi.fn(),
  createOrder: vi.fn(),
  updateOrder: vi.fn(),
  supplementOrder: vi.fn(),
  submitOrderToSupplier: vi.fn(),
  bulkSubmitOrdersToSupplier: vi.fn(),
  cancelOrder: vi.fn(),
  deleteOrder: vi.fn(),
  bulkDeleteOrders: vi.fn(),
  undoScheduleImport: vi.fn(),
  previewScheduleWithdrawal: vi.fn(),
  bulkUpdateExceptions: vi.fn(),
  appendOrder: vi.fn(),
  adjustOrderDates: vi.fn(),
  replenishOrder: vi.fn(),
  reduceOrder: vi.fn(),
  returnOrder: vi.fn(),
  bulkCancelOrders: vi.fn(),
  uploadHistoryOrders: vi.fn(),
  previewHistoryOrders: vi.fn(),
  searchOrderHistoryItems: vi.fn(),
  uploadHistoryInventory: vi.fn(),
  previewHistoryInventory: vi.fn(),
  exportPurchaseOrder: vi.fn(),
  getPurchaseOrderContext: vi.fn(),
  issuePurchaseOrder: vi.fn(),
  downloadPurchaseOrderIssue: vi.fn(),
  downloadPurchaseOrderBatch: vi.fn(),
  issuePurchaseOrders: vi.fn(),
  exportPurchaseOrders: vi.fn(),
  uploadReceipt: vi.fn(),
  deleteReceiptImport: vi.fn(),
  latestReceiptImport: vi.fn(),
  listImports: vi.fn(),
  listImportsPage: vi.fn(), importCustomerOptions: vi.fn(), importDetail: vi.fn(), receiptHistory: vi.fn(), receiptDetail: vi.fn(),
  listScheduleOrderMarks: vi.fn(),
  setScheduleOrderMark: vi.fn(),
  setScheduleOrderMarks: vi.fn(),
  listReceipts: vi.fn(),
  uploadWeeklySchedule: vi.fn(),
  uploadInspectionSchedule: vi.fn(),
  createReceipt: vi.fn(),
  confirmReceipt: vi.fn(),
  reverseReceipt: vi.fn(),
  generateClosings: vi.fn(),
  updateClosingStatus: vi.fn(),
  unlockClosing: vi.fn(),
  confirmInventoryPrice: vi.fn(),
  updateException: vi.fn(),
}))

const positionsMock = vi.hoisted(() => ({ locations: vi.fn(), create: vi.fn(), transfer: vi.fn() }))
vi.mock('@/api/cartonPositions', () => ({ cartonPositionsApi: positionsMock }))

vi.mock('@/api/cartonProcurement', () => ({
  cartonProcurementApi: cartonApiMock,
}))
vi.mock('@/api/system', () => ({ systemApi: systemApiMock }))

vi.mock('vue-router', () => ({
  onBeforeRouteLeave: vi.fn(),
  onBeforeRouteUpdate: vi.fn(),
  RouterLink: {
    name: 'RouterLink',
    props: ['to'],
    template: '<a><slot /></a>',
  },
  useRoute: () => routeState,
  useRouter: () => ({ replace: routerReplaceMock, push: routerPushMock }),
}))

vi.mock('@/stores/app', () => ({
  useAppStore: () => appStoreMock,
}))

vi.mock('@/stores/auth', () => ({
  useAuthStore: () => authStoreState,
}))

const usageGuideStub = {
  name: 'CartonUsageGuideStub',
  props: ['factoryName', 'canReviewSupplierDeliveries'],
  emits: ['close', 'navigate'],
  template: '<section data-testid="carton-usage-guide" />',
}

// Existing business fixtures now cross the dedicated dashboard transport boundary.
// Production query/aggregation correctness is covered by backend dashboard tests.
async function dashboardFixture(factory: string, filters: { customer?: string; search?: string; status?: string; kind?: string; offset?: number; limit?: number } = {}) {
  const [orders, customers, batches, exceptions, storedMarks, balances] = await Promise.all([
    cartonApiMock.listOrders(factory), cartonApiMock.listCustomers(factory), cartonApiMock.listImports(factory, 'WEEKLY_SCHEDULE'),
    cartonApiMock.listExceptions(factory), cartonApiMock.listScheduleOrderMarks(factory), cartonApiMock.listInventoryBalances(factory),
  ]) as [CartonOrderResponse[], { customer_code: string; customer_name: string }[], CartonImportBatchResponse[], CartonExceptionResponse[], Record<string, { marked: boolean; actor: string; updated_at: string }>, { balance: string; unit: string; customer_name: string; contract_no: string; item_no: string }[]]
  const marks: Record<string, CartonScheduleOrderMark> = { ...storedMarks }
  for (const [i, call] of cartonApiMock.setScheduleOrderMarks.mock.calls.entries()) {
    try {
      const result = await cartonApiMock.setScheduleOrderMarks.mock.results[i]?.value
      for (const item of result?.items ?? []) marks[item.identity] = { marked: item.marked, demand_snapshot: item.demand_snapshot, actor: '', updated_at: '' }
    } catch { /* A failed write must not materialize a mark. */ }
  }
  const match = (r: CartonImportPreviewRow) => orders.filter(o => o.factory_id === factory && o.status !== 'CANCELLED'
    && (r.order_id ? o.id === r.order_id : o.contract_no === (r.contract_no || r.reference) && o.item_no === r.item_no
      && (!r.customer_code || o.customer_code === r.customer_code)
      && (!(r.source_reference || r.customer_po) || o.customer_po === (r.source_reference || r.customer_po))))
  const all = buildBusinessOrderAlerts({ factoryId: factory, batches, exceptions, ordersForSource: match,
    reminder: r => scheduleOrderReminder(r, { today: businessDateOffset(0), leadDays: 3, productionDays: 7,
      marked: Boolean(marks[r.schedule_identity || '']?.marked ?? r.manual_ordered), markChanges: scheduleMarkChanges(r, marks[r.schedule_identity || '']), orderCount: match(r).length, orderStatus: match(r)[0]?.status }) })
  const categoryVisible = all.filter(a => (!filters.customer || a.customerName === filters.customer)
    && (!filters.search || JSON.stringify(a).toLowerCase().includes(filters.search.toLowerCase()))
    && (filters.status === 'ALL' || ['OPEN', 'IN_PROGRESS'].includes(a.status)))
  const visible = categoryVisible.filter(a => !filters.kind || filters.kind === 'ALL'
    || (filters.kind === 'ACTIONABLE' ? ['OPEN', 'IN_PROGRESS'].includes(a.status) && (!a.reminder || a.reminder.attention)
      : filters.kind === 'TIMING' ? ['MISSING_ORDER', 'NEW_ORDER'].includes(a.kind)
      : filters.kind === 'REDUCTION' ? ['QUANTITY_DECREASE', 'SCHEDULE_CANCELLED', 'CANCELLED_AFTER_ORDER'].includes(a.kind)
        : a.kind === filters.kind))
  const actionable = visible.filter(a => ['OPEN', 'IN_PROGRESS'].includes(a.status) && (!a.reminder || a.reminder.attention))
  const categoryActionable = categoryVisible.filter(a => ['OPEN', 'IN_PROGRESS'].includes(a.status) && (!a.reminder || a.reminder.attention))
  const units = new Map<string, number>()
  for (const b of balances) if (Number(b.balance) > 0 && (!filters.customer || b.customer_name === filters.customer)
    && (!filters.search || JSON.stringify(b).toLowerCase().includes(filters.search.toLowerCase()))) units.set(b.unit, (units.get(b.unit) || 0) + Math.round(Number(b.balance) * 10000))
  const result: CartonDashboardWorkspace = { factory_id: factory, business_date: businessDateOffset(0), generated_at: '',
    items: visible.slice(filters.offset || 0, (filters.offset || 0) + (filters.limit || 8)), total: visible.length, offset: filters.offset || 0, limit: filters.limit || 8,
    summary: { total: actionable.length, missing: actionable.filter(a => a.reminder?.attention && a.reminder.state !== 'CHANGE_REVIEW').length,
      increase: actionable.filter(a => a.kind === 'QUANTITY_INCREASE').length, decrease: actionable.filter(a => ['QUANTITY_DECREASE', 'SCHEDULE_CANCELLED', 'CANCELLED_AFTER_ORDER'].includes(a.kind)).length },
    category_summary: { total: categoryActionable.length, missing: categoryActionable.filter(a => a.reminder?.attention && a.reminder.state !== 'CHANGE_REVIEW').length,
      increase: categoryActionable.filter(a => a.kind === 'QUANTITY_INCREASE').length, decrease: categoryActionable.filter(a => ['QUANTITY_DECREASE', 'SCHEDULE_CANCELLED', 'CANCELLED_AFTER_ORDER'].includes(a.kind)).length },
    reminders: actionable.slice(0, 3), pending_order_count: orders.filter(o => !['COMPLETED', 'CANCELLED'].includes(o.status)).length,
    open_exception_count: exceptions.filter(e => ['OPEN', 'IN_PROGRESS'].includes(e.status)).length, weekly_attention_count: actionable.length,
    inventory_by_unit: [...units].map(([unit, value]) => ({ unit, quantity: String(value / 10000) })), recent_orders: orders.slice(0, 3),
    priority_exceptions: exceptions.slice(0, 3), pending_splits: [], pending_split_count: 0 }
  return { result, all, orders, customers, batches, marks, match }
}

enableAutoUnmount(afterEach)

function mountView(tab?: string, extraStubs: Record<string, boolean | Component> = {}, inventoryClosing = true, factory = 'huaxing') {
  routeState.query = reactive(tab
    ? { factory, tab, ...(tab === 'receipts' ? { receipt_page: 'pending' } : {}), ...(tab === 'closing' && inventoryClosing ? { closing_view: 'inventory' } : {}) }
    : { factory })

  return mount(CartonProcurementView, {
    global: {
      stubs: {
        AccountMenu: true,
        NotificationCenter: true,
        CartonSettlementOverview: true,
        CartonSupplierReceiving: true,
        CartonSupplierChangeTasks: true,
        CartonSpecialRequests: true,
        CartonOrderReceiptDialog: true,
        CartonOrderBatchActionDialog: true,
        CartonMarkAssetLibrary: true,
        CartonFeedbackCenter: true,
        PopoverPortal: { template: '<slot />' },
        ComboboxPortal: { template: '<slot />' },
        DropdownMenuPortal: { template: '<slot />' },
        ...extraStubs,
      },
    },
  })
}

it('opens return collaboration from month-end navigation and preserves separate monthly and return searches', async () => {
  routerReplaceMock.mockImplementation(async (target: { query: Record<string, string> }) => { Object.assign(routeState.query, target.query) })
  const w = mountView(undefined, { CartonSupplierReturns: true }); await flushPromises()
  expect(w.findComponent({ name: 'CartonSupplierChangeTasks' }).exists()).toBe(true)
  expect(w.text()).not.toContain('查看退货签收与退款待办 →')
  await findButton(w, '月结对账').trigger('click'); await flushPromises()
  await w.get('[aria-label="月结对账子页面"]').findAll('button').find(item => item.text() === '退货核对')!.trigger('click'); await flushPromises()
  expect(routeState.query).toMatchObject({ factory: 'huaxing', tab: 'closing', closing_view: 'returns' })
  const panel = w.findComponent({ name: 'CartonSupplierReturns' })
  expect(panel.exists()).toBe(true); expect(panel.props('internal')).toBe(true); expect(panel.props('factoryId')).toBe('huaxing')
  await w.get('[aria-label="顶部搜索"]').setValue('RETURN-INTERNAL')
  expect(panel.props('search')).toBe('RETURN-INTERNAL')
  w.unmount()
})

it('keeps the shared pending notification entry in the standalone carton header', async () => {
  const wrapper = mountView('closing', {}, false); await flushPromises()
  expect(wrapper.find('notification-center-stub').exists()).toBe(true)
  wrapper.unmount()
})

it('removes the legacy upload entry while retaining the carton library navigation', async () => {
  const wrapper = mountView('orders'); await flushPromises()
  expect(wrapper.findAll('button').some(button => button.text() === '箱唛资料上传')).toBe(false)
  expect(wrapper.findAll('button').some(button => button.text() === '箱唛资料库')).toBe(true)
  expect(wrapper.find('[aria-label="关闭箱唛资料上传"]').exists()).toBe(false)
  wrapper.unmount()
})

it('opens the carton-mark library under order management and scopes supplier receiving to the selected factory', async () => {
  routerReplaceMock.mockImplementation(async (target: { query: Record<string, string> }) => { Object.assign(routeState.query, target.query) })
  const wrapper = mountView('orders'); await flushPromises()
  await wrapper.get('[aria-label="订单管理子页面"]').findAll('button').find(button => button.text() === '箱唛资料库')!.trigger('click'); await flushPromises()
  expect(wrapper.getComponent(CartonQuickAssetLibrary).props('factoryId')).toBe('huaxing')
  expect(wrapper.findAllComponents({ name: 'CartonMarkAssetLibrary' })).toHaveLength(0)
  expect(wrapper.findComponent(CartonSpecialRequests).exists()).toBe(false)
  expect(wrapper.get('nav[aria-label="纸箱采购协同功能"] [aria-current="page"]').text()).toContain('订单管理')
  routeState.query.tab = 'receipts'; routeState.query.receipt_page = 'supplier'; routeState.query.shipment = 'SHIP-A'
  await flushPromises()
  expect(wrapper.findComponent({ name: 'CartonSupplierReceiving' }).props()).toMatchObject({ factoryId: 'huaxing', shipmentId: 'SHIP-A' })
  expect(wrapper.text()).not.toContain('等待导入并复核送货单')
  expect(wrapper.find('input[aria-label="选择送货单文件"]').exists()).toBe(false)
  wrapper.unmount()
})

it('shows the source library without the removed contract materials workspace', async () => {
  const wrapper = mountView('carton-marks'); await flushPromises()
  expect(wrapper.find('[data-testid="order-materials-entry"]').exists()).toBe(false)
  expect(wrapper.getComponent(CartonQuickAssetLibrary).props()).toMatchObject({ factoryId: 'huaxing', audience: 'warehouse' })
  expect(wrapper.text()).not.toContain('Excel / PDF 内容核对')
  expect(wrapper.findAllComponents({ name: 'CartonMarkAssetLibrary' })).toHaveLength(0)
  wrapper.unmount()
})

it('refreshes the visible warehouse marks from the current factory using the page refresh button', async () => {
  const access = vi.spyOn(quickAccess, 'canQuickAsset').mockImplementation((_auth, factory, department, action) =>
    factory === 'huaxing' && department === 'pmc-warehouse' && action === 'read')
  const original = quickAsset({ id: 'shared', file_name: '复核原件.pdf', kind: 'pdf', can_classify: false })
  const list = vi.spyOn(cartonQuickAssetsApi, 'list').mockResolvedValueOnce({ items: [original], total: 1 })
    .mockResolvedValue({ items: [
      { ...original, workflow: { ...original.workflow, status: 'READY' } },
      quickAsset({ id: 'new', file_name: '复核补件.pdf', kind: 'pdf' }),
    ], total: 2 })
  const wrapper = mountView('carton-marks')
  try {
    await flushPromises()
    await wrapper.get('[aria-label="顶部搜索"]').setValue('复核')
    expect(wrapper.get('[data-quick-asset="shared"] .status-pill').text()).toBe('待确认')
    expect(wrapper.find('[data-quick-asset="new"]').exists()).toBe(false)
    await findButton(wrapper, '刷新').trigger('click')
    await flushPromises()
    expect(list).toHaveBeenCalledTimes(2)
    expect(list).toHaveBeenLastCalledWith('huaxing', 'pmc-warehouse', expect.any(AbortSignal))
    expect(wrapper.get('[data-quick-asset="shared"] .status-pill').text()).toBe('已确认')
    expect(wrapper.get('[data-quick-asset="new"]').text()).toContain('复核补件.pdf')
    expect(wrapper.get<HTMLInputElement>('[aria-label="顶部搜索"]').element.value).toBe('复核')
  } finally {
    wrapper.unmount()
    list.mockRestore()
    access.mockRestore()
  }
})

it('keeps a legacy marks route on the order ledger without source-library read access', async () => {
  authStoreMock.can.mockImplementation((permission: string) => permission !== 'carton_mark:read')
  const wrapper = mountView('carton-marks'); await flushPromises()
  try {
    expect(wrapper.findComponent({ name: 'CartonMarkAssetLibrary' }).exists()).toBe(false)
    expect(wrapper.findComponent(CartonSpecialRequests).exists()).toBe(false)
    expect(wrapper.get('[aria-label="订单管理子页面"] [aria-current="page"]').text()).toBe('订单台账')
    expect(wrapper.get('[aria-label="订单管理子页面"]').text()).not.toContain('箱唛资料库')
    expect(wrapper.findComponent(CartonOrderReceiptDialog).exists()).toBe(false)
    Object.assign(routeState.query, { tab: 'carton-marks', mark_request: 'stale-request', mark_line: 'stale-line' })
    await flushPromises()
    expect(wrapper.findComponent({ name: 'CartonQuickAssetLibrary' }).exists()).toBe(false)
    expect(wrapper.get('[aria-label="订单管理子页面"] [aria-current="page"]').text()).toBe('订单台账')
  } finally { wrapper.unmount() }
})

it('opens the simple monthly overview by default and keeps its state only on its own tab', async () => {
  routerReplaceMock.mockImplementation(async (target: { query: Record<string, string> }) => { Object.assign(routeState.query, target.query) })
  const w = mountView('closing', {}, false); await flushPromises()
  try {
    const tabs = w.get('[aria-label="月结对账子页面"]')
    expect(tabs.findAll('button').map(row => row.text())).toEqual(['本月对账', '退货核对', '仓库内部 · 库存成本月结'])
    const tab = (text: string) => tabs.findAll('button').find(row => row.text() === text)!
    expect(tab('本月对账').attributes('aria-pressed')).toBe('true')
    expect(w.find('carton-settlement-overview-stub').exists()).toBe(true)
    expect(w.findComponent({ name: 'CartonSettlementOverview' }).props()).toMatchObject({
      factoryId: 'huaxing', viewerKey: expect.any(String),
    })
    await tab('仓库内部 · 库存成本月结').trigger('click'); await flushPromises()
    expect(w.find('carton-settlement-overview-stub').exists()).toBe(false)
    await tab('本月对账').trigger('click'); await flushPromises()
    expect(w.find('carton-settlement-overview-stub').exists()).toBe(true)
    expect(routeState.query.closing_view).toBeUndefined()
  } finally { w.unmount() }
})

function findButton(wrapper: ReturnType<typeof mountView>, label: string) {
  const button = wrapper.findAll('button').find((candidate) => candidate.text().includes(label))
  if (!button) throw new Error(`Button not found: ${label}`)
  return button
}

async function scheduleCustomerList(wrapper: ReturnType<typeof mountView>) {
  const toggle = wrapper.get('[aria-label="选择排期客户"]')
  if (toggle.attributes('aria-expanded') !== 'true') await toggle.trigger('click')
  await flushPromises()
  return wrapper.get('[role="listbox"]')
}

async function chooseScheduleCustomer(wrapper: ReturnType<typeof mountView>, label: string) {
  const list = await scheduleCustomerList(wrapper)
  await list.findAll('[role="option"]').find(option => option.text() === label)!.trigger('click')
  await flushPromises()
}

async function openNewRegularOrder(wrapper: ReturnType<typeof mountView>) {
  await wrapper.get('[aria-label="新建订单"]').trigger('click')
  await flushPromises()
  const regular = wrapper.find('[aria-label="新建正单"]')
  if (regular.exists()) await regular.trigger('click')
  await flushPromises()
}

// Explicitly select and enter a full arrival for legacy receipt scenarios.
async function fillAllManualReceiptPapers(wrapper: ReturnType<typeof mountView>, price = '2.5') {
  const dialog = wrapper.get('[role="dialog"]')
  for (const checkbox of dialog.findAll<HTMLInputElement>('input[aria-label^="选择纸品 "]')) {
    await checkbox.setValue(true)
    const quantity = dialog.findAll<HTMLInputElement>('input[aria-label$=" 送货数量"]').find(input => input.element.closest('tr') === checkbox.element.closest('tr'))!
    await quantity.setValue(quantity.attributes('max') || '100')
    const priceInput = dialog.findAll<HTMLInputElement>('input[aria-label$=" 单价"]').find(input => input.element.closest('tr') === checkbox.element.closest('tr'))
    if (priceInput?.element.value === '') await priceInput.setValue(price)
  }
}

async function clickCalendarDate(wrapper: ReturnType<typeof mountView>, date: string) {
  const selector = `[data-reka-calendar-cell-trigger][data-value="${date}"]:not([data-outside-view])`
  for (let attempt = 0; !wrapper.find(selector).exists() && attempt < 24; attempt += 1) {
    const firstVisible = wrapper.get('[data-reka-calendar-cell-trigger]:not([data-outside-view])').attributes('data-value') ?? ''
    await wrapper.get(`button[aria-label="${date < firstVisible ? '上个月' : '下个月'}"]`).trigger('click')
    await flushPromises()
  }
  const day = wrapper.get(selector)
  await day.trigger('mouseenter')
  await day.trigger('click')
  await flushPromises()
}

async function openOrderMoreActions(card: any, orderNo: string) {
  await card.get(`button[aria-label="更多 ${orderNo} 订单操作"]`).trigger('click')
}

async function selectQuantityTab(wrapper: any, orderNo: string, tab: 'append' | 'reduce') {
  await wrapper.get(`[aria-label="加减 ${orderNo} 数量"]`).trigger('click')
  const tabs = wrapper.get('[role="group"][aria-label="加减数量"]')
  const button = tabs.findAll('button').find((item: { text(): string }) => item.text() === (tab === 'append' ? '追加数量' : '减少未入库量'))
  expect(button.attributes('disabled')).toBeUndefined()
  if (button.attributes('aria-pressed') !== 'true') await button.trigger('click')
}
function businessDateOffset(days: number) {
  const parts = new Intl.DateTimeFormat('en', { timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit' }).formatToParts(new Date())
  const part = (kind: string) => parts.find(item => item.type === kind)!.value
  const current = new Date(`${part('year')}-${part('month')}-${part('day')}T00:00:00Z`)
  current.setUTCDate(current.getUTCDate() + days)
  return current.toISOString().slice(0, 10)
}

function dateOffsetFrom(value: string, days: number) {
  const current = new Date(`${value}T00:00:00Z`)
  current.setUTCDate(current.getUTCDate() + days)
  return current.toISOString().slice(0, 10)
}

function orderFixture(orderNo: string, dueDate: string, status = 'CONFIRMED') {
  return {
    id: `ID-${orderNo}`,
    factory_id: 'huaxing',
    order_no: orderNo,
    customer_code: 'DICKIE',
    customer_name: 'Dickie',
    supplier_id: 'CSP-huaxing-HEYUAN-DONGKANG',
    supplier_name: '河源东康纸品有限公司',
    contract_no: `SC-${orderNo}`,
    item_no: `ITEM-${orderNo}`,
    product_name: '',
    product_order_quantity: '100',
    order_date: businessDateOffset(-7),
    customer_due_date: dateOffsetFrom(dueDate, 3),
    safety_lead_days: 3,
    due_date: dueDate,
    status,
    note: '',
    revision: 1,
    created_by: 'admin',
    created_by_name: '系统管理员',
    updated_by: 'admin',
    updated_by_name: '系统管理员',
    created_at: `${businessDateOffset(-7)}T10:00:00+08:00`,
    updated_at: `${businessDateOffset(-7)}T10:00:00+08:00`,
    lines: [{
      id: `LINE-${orderNo}`,
      line_no: 1,
      packaging_type: '外箱',
      paper_quality: 'A33+B',
      specification: '12*11*5',
      dimension_unit: 'in',
      usage_quantity: '1',
      required_quantity: '100',
      received_quantity: status === 'COMPLETED' ? '100' : '0',
      remaining_quantity: status === 'COMPLETED' ? '0' : '100',
      unit: '个',
      unit_price: '3.46',
      currency: 'HKD',
      price_source: 'manual',
      note: '',
    }],
  }
}

function mockReceiptWorkspace(orders: ReturnType<typeof orderFixture>[]) {
  cartonApiMock.listCustomers.mockResolvedValue([{ factory_id: 'huaxing', customer_code: 'DICKIE', customer_name: 'Dickie', status: 'ACTIVE' }])
  cartonApiMock.listOrders.mockResolvedValue(orders)
  cartonApiMock.listMovements.mockResolvedValue([])
  cartonApiMock.listClosings.mockResolvedValue([])
  cartonApiMock.listExceptions.mockResolvedValue([])
}

function splitLedgerFixture(status: SplitRecord['status'] = 'ACTIVE') {
  const order = orderFixture('SPLIT-LEDGER', businessDateOffset(3), 'PARTIALLY_RECEIVED')
  order.lines[0]!.received_quantity = '60'
  order.lines[0]!.remaining_quantity = '40'
  const paper = order.lines[0]!
  const plan: SplitRecord = { id: 'CS-LEDGER', factory_id: order.factory_id, order_id: order.id, order_no: order.order_no,
    item_no: order.item_no, customer_code: order.customer_code, status, revision: 1, reason: '客户拆分',
    created_at: '2026-10-29', created_by_name: '仓管', targets: [{ contract_no: 'DESTINATION-ONLY', customer_po: 'CHILD-PO-ONLY', product_quantity: '30',
      lines: [{ order_line_id: paper.id, target_line_id: 'CSL-LEDGER', packaging_type: paper.packaging_type,
        paper_quality: paper.paper_quality, specification: paper.specification, unit: paper.unit,
        pending_quantity: '20', pending_remaining: status === 'ACTIVE' ? '15' : '20', received_quantity: status === 'ACTIVE' ? '5' : '0',
        stock: [{ location_id: 'LOC-SPLIT', expected_position_revision: 1, quantity: '10' }] }] }] }
  return { ...order, split_records: [plan] }
}



function pendingScheduleFixture(contractNo: string, sourceRow = 4, overrides: Partial<CartonImportPreviewRow> = {}): CartonImportPreviewRow {
  return { template: 'unified-item', source_sheet: 'ITEM表', source_row: sourceRow, order_type: '正单',
    contract_no: contractNo, customer_po: `PO-${contractNo}`, item_no: 'ITEM-SCHEDULE', product_name: '消防车',
    customer_code: 'DICKIE', customer_name: 'Dickie', source_customer_name: 'Dickie',
    source_reference: `PO-${contractNo}`, quantity: 240, carton_rule: '0/12',
    customer_due_date: businessDateOffset(12), source_customer_due_date: overrides.customer_due_date ?? businessDateOffset(12),
    schedule_customer_code: 'DICKIE', schedule_customer_name: 'Dickie',
    schedule_section: 'PENDING', schedule_change: 'BASELINE', schedule_identity: `KEY-${contractNo}`,
    match_status: 'MISSING_ORDER', procurement_state: 'NEEDS_ORDER', ...overrides }
}

function mockWeeklySchedule(rows: CartonImportPreviewRow[]) {
  const batch: CartonImportBatchResponse = { id: 'BATCH-ORDER-ACTIONS', factory_id: 'huaxing', import_type: 'WEEKLY_SCHEDULE',
    original_filename: '业务排期.xlsx', source_sha256: 'source-hash', import_profile: '', content_type: 'application/xlsx',
    source_size_bytes: 1000, status: 'REQUIRES_REVIEW', imported_by: 'business-user', imported_by_name: '业务接单员',
    created_at: `${businessDateOffset(0)}T09:00:00+08:00`, duplicate: false,
    parse_summary: { engine: 'unified-item-header-mapping', row_count: rows.length, rows,
      ...(rows[0]?.schedule_customer_code ? { schedule_customer: { customer_code: rows[0].schedule_customer_code,
        customer_name: rows[0].schedule_customer_name! } } : {}) } }
  cartonApiMock.listImports.mockImplementation(async (_factory: string, type: string) => type === 'WEEKLY_SCHEDULE' ? [batch] : [])
  cartonApiMock.listScheduleOrderMarks.mockResolvedValue(Object.fromEntries(rows.filter(row => row.manual_ordered)
    .map(row => [row.schedule_identity, { marked: true, actor: '', updated_at: '', demand_snapshot: scheduleDemandSnapshot(row),
      decision: { batch_id: batch.id, confirmed: true, order_id: '', changes: row.schedule_change === 'CANCELLED_AFTER_ORDER' ? ['退单'] : [] } }])))
  return batch
}

describe('CartonProcurementView frontend workspace', () => {
  // Reka scrolls the highlighted option into view. jsdom has no layout API for this.
  const needsScrollIntoView = typeof HTMLElement.prototype.scrollIntoView !== 'function'
  beforeAll(() => {
    if (needsScrollIntoView) Object.defineProperty(HTMLElement.prototype, 'scrollIntoView', { configurable: true, value: vi.fn() })
  })
  afterAll(() => {
    if (needsScrollIntoView) Reflect.deleteProperty(HTMLElement.prototype, 'scrollIntoView')
  })

  it.each([
    { paused: true, withMother: true },
    { paused: true, withMother: false },
    { paused: false, withMother: true },
    { paused: false, withMother: false },
  ])('submits a changed row once with the matching purchase risks (paused $paused, mother $withMother)', async ({ paused, withMother }) => {
    mockReceiptWorkspace([])
    cartonApiMock.createOrder.mockClear()
    const source = pendingScheduleFixture('RL-500-2', 8, {
      schedule_change: 'MODIFIED', customer_due_date: businessDateOffset(15),
      note: ['验货改期', paused ? '客户暂停' : '', withMother ? 'RL-500-1拆单' : ''].filter(Boolean).join('；'),
      ...(withMother ? { split_source: 'RL-500-1' } : {}),
    })
    const summary = await import('@/features/carton-procurement/scheduleSummary')
    const read = vi.spyOn(summary, 'readScheduleSource').mockResolvedValue({ row: source, filename: '有效排期.xlsx' })
    let finish!: (value: ReturnType<typeof orderFixture>) => void
    cartonApiMock.createOrder.mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
    const dialogStubs = Object.fromEntries(['DialogRoot', 'DialogOverlay', 'DialogContent', 'DialogTitle', 'DialogDescription', 'DialogClose'].map(name => [name, { template: '<div><slot /></div>' }]))
    const view = mountView('weekly-check', { ...dialogStubs, Teleport: true, CartonScheduleSummary: defineComponent({
      emits: ['order'], setup(_, { emit }) {
        return { open: () => emit('order', {
          batch_id: 'FACTORY-SCHEDULE', source_sheet: source.source_sheet, source_row: source.source_row,
          customer_code: 'DICKIE', can_order: true, paused,
        }) }
      }, template: '<button @click="open">从汇总试下单</button>',
    }) })
    try {
      await flushPromises()
      await findButton(view, '从汇总试下单').trigger('click')
      await flushPromises()
      const form = view.get('[data-testid="order-form-overlay"] form')
      expect(form.get<HTMLInputElement>('[aria-label="客户交期"]').element.value).toBe(businessDateOffset(15))
      await form.get('[aria-label="纸质 1"]').setValue('A33+B')
      await form.get('[aria-label="规格 1"]').setValue('18*12.5*17.25')
      if (paused || withMother) {
        await form.trigger('submit')
        expect(view.text()).toContain('下单前风险核对')
        const rows = view.get('[aria-label="本次采购风险排期"]').findAll('li')
        expect(rows).toHaveLength(1)
        expect(rows[0]!.text()).toContain('排期 RL-500-2')
        expect(rows[0]!.text().includes('客户暂停')).toBe(paused)
        expect(rows[0]!.text().includes('核查母单')).toBe(withMother)
        expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
        const riskButton = (label: string) => view.findAll('form')
          .find(dialog => dialog.find('[aria-label="本次采购风险排期"]').exists())!
          .findAll('button').find(button => button.text() === label)!
        await riskButton('返回核对').trigger('click')
        expect(view.find('[aria-label="本次采购风险排期"]').exists()).toBe(false)
        expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
        await form.trigger('submit')
        const confirm = riskButton('核对后仍然创建')
        await Promise.all([confirm.trigger('click'), confirm.trigger('click')])
      } else {
        await Promise.all([form.trigger('submit'), form.trigger('submit')])
        expect(view.find('[aria-label="本次采购风险排期"]').exists()).toBe(false)
      }
      expect(cartonApiMock.createOrder).toHaveBeenCalledTimes(1)
      expect(cartonApiMock.createOrder).toHaveBeenCalledWith(expect.objectContaining({
        contract_no: 'RL-500-2', customer_due_date: businessDateOffset(15),
        schedule_source: { batch_id: 'FACTORY-SCHEDULE', source_sheet: 'ITEM表', source_row: 8 },
      }))
      finish(orderFixture('CT-SYNTHETIC', businessDateOffset(15), 'CONFIRMED'))
      await flushPromises()
    } finally {
      view.unmount()
      read.mockRestore()
    }
  })

  it('pairs the four connection labels with their tones and disables writes on an offline event', async () => {
    mockReceiptWorkspace([])
    let finish!: () => void
    cartonApiMock.listInventoryBalances.mockImplementationOnce(() => new Promise(resolve => { finish = () => resolve([]) }))
    const online = vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(true)
    const wrapper = mountView('inventory')
    try {
      await flushPromises()
      const badge = wrapper.get('h1 + span')
      expect([badge.text(), ...badge.classes()]).toEqual(expect.arrayContaining(['正在读取', 'bg-slate-100']))
      expect(wrapper.findAll('[data-inventory-balance]')).toHaveLength(0)
      expect(wrapper.get('[aria-label="实时库存数量合计"]').text()).toBe('正在读取库存…')
      expect(wrapper.get('.inventory-balance-table tbody').text()).toBe('正在读取实时库存…')
      finish(); await flushPromises()
      expect(wrapper.findAll('[data-inventory-balance]')).toHaveLength(0)
      expect(wrapper.get('.inventory-balance-table tbody').text()).toBe('没有符合当前筛选条件的实时结存')
      expect([badge.text(), ...badge.classes()]).toEqual(expect.arrayContaining(['正式台账', 'bg-emerald-50']))
      online.mockReturnValue(false)
      window.dispatchEvent(new Event('offline')); await flushPromises()
      expect([badge.text(), ...badge.classes()]).toEqual(expect.arrayContaining(['未连接 · 只读预览', 'bg-amber-50']))
      const statusText = badge.element.parentElement!.parentElement!.textContent
      expect(statusText).toContain('当前仅可查看，恢复连接后可继续办理。')
      expect(statusText).not.toContain('已连接 ')
      expect(findButton(wrapper, '库存盘点').attributes('disabled')).toBeDefined()
      cartonApiMock.listOrders.mockRejectedValueOnce(new Error('订单暂不可读'))
      online.mockReturnValue(true)
      window.dispatchEvent(new Event('online')); await flushPromises()
      expect([badge.text(), ...badge.classes()]).toEqual(expect.arrayContaining(['部分资料待重试', 'bg-amber-50']))
      expect(findButton(wrapper, '库存盘点').attributes('disabled')).toBeUndefined()
    } finally { online.mockRestore(); wrapper.unmount() }
  })

  it('keeps secondary filters discoverable and applies compact due shortcuts to the ledger query', async () => {
    mockReceiptWorkspace([orderFixture('CT-LATE', businessDateOffset(-2)), orderFixture('CT-NEXT', businessDateOffset(8))])
    const wrapper = mountView('orders'); await flushPromises()
    try {
      const filters = wrapper.get('[aria-label="订单筛选与批量操作"]')
      const more = filters.get('button[aria-expanded]')
      expect(more.attributes('aria-expanded')).toBe('false')
      const extra = filters.get('.carton-filter-extra')
      expect((extra.element as HTMLElement).style.display).toBe('none')
      await more.trigger('click')
      expect(more.attributes('aria-expanded')).toBe('true')
      expect((extra.element as HTMLElement).style.display).not.toBe('none')
      expect(extra.get('[aria-label="供应商接单状态筛选"]').exists()).toBe(true)
      expect(filters.get('[aria-label="订单状态筛选"]').element.closest('details')).toBeNull()
      expect(filters.get('[aria-label="订单类型筛选"]').findAll('option').map(option => option.text())).toEqual(['全部类型', '正单', '样板', '杂单'])
      const acceptance = extra.get('[aria-label="供应商接单状态筛选"]')
      expect(acceptance.findAll('option').map(option => option.text())).toEqual(['全部接单状态', '待接单（含部分接单）', '已接单', '承诺晚于计划'])
      expect(wrapper.find('[aria-label="所选订单批量操作"]').exists()).toBe(false)
      const upcoming = wrapper.get('[aria-label="按交期查看：后续交期"]')
      expect(upcoming.text()).toContain('1')
      await upcoming.trigger('click'); await flushPromises()
      expect(unifiedApiMock.ledger).toHaveBeenLastCalledWith('huaxing', expect.objectContaining({ due_filter: 'UPCOMING', offset: 0 }), expect.any(AbortSignal))
      expect(wrapper.find('[data-order-no="CT-LATE"]').exists()).toBe(false)
      await wrapper.get('[aria-label="按交期查看：逾期"]').trigger('click'); await flushPromises()
      expect(unifiedApiMock.ledger).toHaveBeenLastCalledWith('huaxing', expect.objectContaining({ due_filter: 'OVERDUE', offset: 0 }), expect.any(AbortSignal))
      expect(wrapper.get('[aria-label="按交期查看：逾期"]').attributes('aria-pressed')).toBe('true')
      expect(wrapper.find('[aria-label="订单计划交期筛选"]').exists()).toBe(false)
      expect(wrapper.find('[data-order-no="CT-NEXT"]').exists()).toBe(false)
      await extra.get('[aria-label="订单排序"]').setValue('ORDER_DESC'); await flushPromises()
      expect(more.text()).toContain('1 项已设置')
      await more.trigger('click')
      expect((extra.element as HTMLElement).style.display).toBe('none')
      expect(wrapper.get('[aria-label="已设置的更多筛选"]').text()).toContain('下单日期最新')
      await wrapper.get('[aria-label="按交期查看：全部交期"]').trigger('click'); await flushPromises()
      expect(wrapper.find('[data-order-no="CT-NEXT"]').exists()).toBe(true)
      await wrapper.get('[aria-label="选择订单 CT-LATE"]').setValue(true)
      const bulk = wrapper.get('[aria-label="所选订单批量操作"]')
      expect(wrapper.get('[aria-label="订单批量操作栏"]').element.contains(bulk.element)).toBe(true)
      expect(bulk.text()).not.toContain('更多操作')
      expect(findButton(wrapper, '批量取消').element.closest('details')).toBeNull()
      expect(findButton(wrapper, '批量追加').element.closest('details')).toBeNull()
      expect(findButton(wrapper, '导出累计对账表').element.closest('details')).toBeNull()
      expect(findButton(wrapper, '发给供应商').element.closest('details')).toBeNull()
      await wrapper.get('[aria-label="选择订单 CT-LATE"]').setValue(false)
      expect(wrapper.find('[aria-label="所选订单批量操作"]').exists()).toBe(false)
      await more.trigger('click')
      await filters.get('[aria-label="订单状态筛选"]').setValue('LOCKED')
      await acceptance.setValue('AWAITING_ACCEPTANCE'); await flushPromises()
      expect(unifiedApiMock.ledger).toHaveBeenLastCalledWith('huaxing',
        expect.objectContaining({ status_filter: 'LOCKED', collaboration_filter: 'AWAITING_ACCEPTANCE' }), expect.any(AbortSignal))
    } finally { wrapper.unmount() }
  })

  it('loads schedule labels only for pinned order details and applies the optional difference filter on the server', async () => {
    const order = orderFixture('CT-DIFFERENCE', businessDateOffset(15), 'COMPLETED')
    mockReceiptWorkspace([order])
    unifiedApiMock.scheduleDifferences.mockRejectedValueOnce(new Error('timeout')).mockResolvedValue({ [order.id]: '与排期有差异（历史待核）' })
    const wrapper = mountView('orders')
    try {
      await flushPromises()
      expect(unifiedApiMock.scheduleDifferences).not.toHaveBeenCalled()
      const card = wrapper.get('[data-order-no="CT-DIFFERENCE"]')
      const details = card.get('[aria-label="查看 CT-DIFFERENCE 完整订单明细"]')
      await details.trigger('mouseenter')
      await flushPromises()
      expect(unifiedApiMock.scheduleDifferences).not.toHaveBeenCalled()
      await details.trigger('click')
      await flushPromises()
      expect(unifiedApiMock.scheduleDifferences).toHaveBeenCalledExactlyOnceWith('huaxing', expect.any(String), [order.id], expect.any(AbortSignal))
      const section = wrapper.get('[aria-label="订单排期差异"]')
      expect(section.text()).toContain('排期差异暂未载入')
      await findButton(wrapper, '重试加载排期差异').trigger('click')
      await flushPromises()
      expect(section.text()).toContain('与排期有差异（历史待核）')
      expect(card.text()).not.toContain('与排期有差异（历史待核）')
      await wrapper.get('[aria-label="关闭订单明细"]').trigger('click')
      const filter = wrapper.get<HTMLInputElement>('input[type="checkbox"][aria-label="仅看与排期有差异"]')
      expect(filter.element.checked).toBe(false)
      unifiedApiMock.ledger.mockResolvedValueOnce({
        total: 1, can_create: true, statistics: { upcoming: 0 },
        items: [{ kind: 'PURCHASE', order, schedule_difference: '差异筛选已载入的本单变动' }],
      })
      await filter.setValue(true)
      await flushPromises()
      expect(unifiedApiMock.ledger).toHaveBeenLastCalledWith('huaxing', expect.objectContaining({ schedule_difference: 1, offset: 0 }), expect.any(AbortSignal))
      await wrapper.get('[aria-label="查看 CT-DIFFERENCE 完整订单明细"]').trigger('click')
      await flushPromises()
      expect(unifiedApiMock.scheduleDifferences).toHaveBeenCalledTimes(2)
      expect(wrapper.get('[aria-label="订单排期差异"]').text()).toContain('差异筛选已载入的本单变动')
    } finally { wrapper.unmount() }
  })

  it('groups import templates by purpose and opens regular and special creation from the type menu', async () => {
    mockReceiptWorkspace([])
    const wrapper = mountView('orders'); await flushPromises()
    try {
      expect(wrapper.find('a[download="纸箱历史订单导入模板.xlsx"]').exists()).toBe(false)
      expect(wrapper.find('[aria-label="新建订单类型"]').exists()).toBe(false)
      await wrapper.get('[aria-label="订单导入入口"]').trigger('click'); await flushPromises()
      await findButton(wrapper, '导入正单').trigger('click'); await flushPromises()
      expect(findButton(wrapper, '下载正单参考模板').exists()).toBe(true)
      expect(wrapper.text()).toContain('可使用自己的 Excel')
      await wrapper.get('[aria-label="关闭订单导入"]').trigger('click'); await flushPromises()
      await wrapper.get('[aria-label="订单导入入口"]').trigger('click'); await flushPromises()
      await findButton(wrapper, '导入历史订单').trigger('click'); await flushPromises()
      expect(wrapper.get('a[download="纸箱历史订单导入模板.xlsx"]').exists()).toBe(true)
      expect(wrapper.text()).toContain('无需再次发送供应商')
      await wrapper.get('[aria-label="关闭订单导入"]').trigger('click'); await flushPromises()
      await wrapper.get('[aria-label="订单导入入口"]').trigger('click'); await flushPromises()
      await findButton(wrapper, '导入样板／杂单需求').trigger('click'); await flushPromises()
      expect(findButton(wrapper, '新建需求模板').exists()).toBe(true)
      expect(wrapper.find('a[download="纸箱历史订单导入模板.xlsx"]').exists()).toBe(false)
      await wrapper.get('[aria-label="关闭订单导入"]').trigger('click'); await flushPromises()
      await wrapper.get('[aria-label="新建订单"]').trigger('click'); await flushPromises()
      expect(wrapper.get('[aria-label="新建正单"]').exists()).toBe(true)
      await wrapper.get('[aria-label="新建杂单"]').trigger('click'); await flushPromises()
      expect((wrapper.get('[aria-label="申请类型"]').element as HTMLSelectElement).value).toBe('WORKSHOP_MISC')
      expect(wrapper.findComponent({ name: 'CartonOrderEditorForm' }).exists()).toBe(true)
    } finally { wrapper.unmount() }
  })

  it('switches unsaved order kinds in one editor and keeps each draft separate', async () => {
    authStoreState.currentUser = { id: 'ORDER-SWITCH', identity: { employment_epoch: 1 } }
    mockReceiptWorkspace([])
    const wrapper = mountView('orders')
    try {
      await flushPromises()
      await openNewRegularOrder(wrapper)
      await wrapper.get('[aria-label="合同号"]').setValue('SC-UNSAVED')
      const type = () => wrapper.get<HTMLSelectElement>('[aria-label="申请类型"]')
      expect(findButton(wrapper, '创建正单').exists()).toBe(true)
      await type().setValue('SAMPLE')
      expect(findButton(wrapper, '创建样板单').exists()).toBe(true)
      await wrapper.get('[aria-label="提报人"]').setValue('包装组')
      await type().setValue('WORKSHOP_MISC')
      expect(findButton(wrapper, '创建杂单').exists()).toBe(true)
      await type().setValue('REGULAR')
      expect(wrapper.get<HTMLInputElement>('[aria-label="合同号"]').element.value).toBe('SC-UNSAVED')
      await type().setValue('SAMPLE')
      expect(wrapper.get<HTMLInputElement>('[aria-label="提报人"]').element.value).toBe('包装组')
      expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    } finally { wrapper.unmount() }
  })

  it.each([['样板', 'SAMPLE'], ['杂单', 'WORKSHOP_MISC']] as const)(
    'keeps authenticated manual %s creation and its local draft in the selected order kind',
    async (label, kind) => {
      const context = { userId: 'ORDER-KINDS', employmentEpoch: 1, factoryId: 'huaxing' }
      authStoreState.currentUser = { id: context.userId, identity: { employment_epoch: context.employmentEpoch } }
      mockReceiptWorkspace([])
      const saved = { ...orderFixture(`SP-${kind}`, businessDateOffset(5), 'CONFIRMED'), order_kind: kind }
      cartonApiMock.createOrder.mockResolvedValue(saved)
      const wrapper = mountView('orders')
      async function openSpecial() {
        await wrapper.get('[aria-label="新建订单"]').trigger('click')
        await flushPromises()
        await wrapper.get(`[aria-label="新建${label === '样板' ? '样板单' : label}"]`).trigger('click')
        await flushPromises()
      }
      try {
        await flushPromises()
        await openNewRegularOrder(wrapper)
        await wrapper.get('[aria-label="合同号"]').setValue('SC-REGULAR-DRAFT')
        await wrapper.get('[aria-label="关闭新建订单"]').trigger('click')
        const typeFilter = wrapper.get('[aria-label="订单类型筛选"]')
        await typeFilter.setValue(kind === 'SAMPLE' ? 'WORKSHOP_MISC' : 'SAMPLE')
        await flushPromises()
        await openSpecial()
        expect(wrapper.get<HTMLSelectElement>('[aria-label="申请类型"]').element.value).toBe(kind)
        expect(wrapper.get<HTMLInputElement>('[aria-label="订单数量"]').element.value).toBe('')
        expect(wrapper.get('[aria-label="订单资料"]').text()).toContain('客户（选填）')
        expect(wrapper.find('[aria-label="需求日期"]').exists()).toBe(false)
        await wrapper.get('[aria-label="提报人"]').setValue('包装组')
        await wrapper.get('[aria-label="关闭新建订单"]').trigger('click')
        expect(readOrderDraft(window.localStorage, { ...context, orderKind: kind })?.form.requesterName).toBe('包装组')
        await openSpecial()
        await wrapper.get('[aria-label="继续上次新建订单草稿"]').trigger('click')
        expect(wrapper.get<HTMLInputElement>('[aria-label="提报人"]').element.value).toBe('包装组')
        await wrapper.get('[aria-label="清空新建订单草稿"]').trigger('click')
        expect(wrapper.get<HTMLSelectElement>('[aria-label="申请类型"]').element.value).toBe(kind)
        await wrapper.get('[aria-label="计划交期"]').setValue(businessDateOffset(5))
        await wrapper.get('[aria-label="纸品类型 1"]').setValue('外箱')
        await wrapper.get('[aria-label="纸质 1"]').setValue('K=K')
        await wrapper.get('[aria-label="规格 1"]').setValue('30 × 20 × 15')
        await wrapper.get('[aria-label="纸品需求数量 1"]').setValue('8')
        expect(wrapper.get<HTMLFormElement>('[data-testid="order-form-overlay"] form').element.checkValidity()).toBe(true)
        await wrapper.get('[data-testid="order-form-overlay"] form').trigger('submit')
        await flushPromises()
        expect(cartonApiMock.createOrder).toHaveBeenCalledWith(expect.objectContaining({
          order_kind: kind, quantity_basis: 'EXPLICIT', product_order_quantity: null, customer_due_date: null,
          customer_code: '', contract_no: '', item_no: '', lines: [expect.objectContaining({ required_quantity: 8 })],
        }))
        const row = `[data-order-no="SP-${kind}"]`
        expect(wrapper.find(row).exists()).toBe(false)
        unifiedApiMock.ledger.mockResolvedValue({ total: 1, can_create: true, items: [{ kind, order: saved }] })
        await typeFilter.setValue(kind)
        await flushPromises()
        expect(unifiedApiMock.ledger).toHaveBeenCalledWith('huaxing', expect.objectContaining({ kind }), expect.any(AbortSignal))
        expect(wrapper.get(row).text()).toContain(label)
        expect(readOrderDraft(window.localStorage, { ...context, orderKind: kind })).toBeNull()
        expect(readOrderDraft(window.localStorage, context)?.form.contractNo).toBe('SC-REGULAR-DRAFT')
      } finally { wrapper.unmount() }
    },
  )
  it.each(['SUPPLIER_SETTLEMENT', 'ALLOCATION'] as const)('awaits real asynchronous router navigation before focusing price blocker %s', async kind => {
    mockReceiptWorkspace([])
    const actual = await vi.importActual<typeof import('vue-router')>('vue-router')
    const memory = actual.createRouter({ history: actual.createMemoryHistory(), routes: [{ path: '/work', component: defineComponent({ template: '<div />' }) }] })
    await memory.push('/work?factory=huaxing&tab=receipts')
    let release!: (allowed: boolean) => void
    memory.beforeEach(to => to.query.tab === 'closing' ? new Promise<boolean>(done => { release = done }) : true)
    routerReplaceMock.mockImplementation(async (target: { query: Record<string, string> }) => {
      const failure = await memory.replace({ path: '/work', query: target.query })
      if (!failure) { for (const key of Object.keys(routeState.query)) delete routeState.query[key]; Object.assign(routeState.query, memory.currentRoute.value.query) }
      return failure
    })
    const focus = vi.fn()
    const payable = defineComponent({ name: 'CartonPayables', setup(_, { expose }) { expose({ focusAllocation: focus }); return {} }, template: '<section>原核销证据</section>' })
    const w = mountView('receipts', { CartonPriceCorrectionDialog: true, CartonPayables: payable }); await flushPromises()
    try {
      Object.assign(routeState.query, { price_correction: 'PRICE-EXACT-LINE' }); await flushPromises()
      const panel = w.findComponent(CartonPriceCorrectionDialog); expect(panel.props('receiptLineId')).toBe('PRICE-EXACT-LINE')
      panel.vm.$emit('navigate', { kind, code: kind === 'ALLOCATION' ? 'ACTIVE_ALLOCATION' : 'CONFIRMED_SUPPLIER_MONTH', message: '原单据须重核', id: 'EXACT-EVIDENCE', period: '2026-09' }, 'HKD'); await flushPromises()
      expect(focus).not.toHaveBeenCalled(); expect(panel.exists()).toBe(true); expect(routeState.query.tab).toBe('receipts')
      release(true); await flushPromises()
      expect(memory.currentRoute.value.query.tab).toBe('closing'); expect(panel.exists()).toBe(false)
      if (kind === 'ALLOCATION') {
        expect(focus).toHaveBeenCalledWith('EXACT-EVIDENCE', 'HKD')
        expect(routeState.query.closing_view).toBe('payables')
      } else {
        expect(focus).not.toHaveBeenCalled()
        expect(routeState.query.closing_view).toBeUndefined()
        expect(w.findComponent({ name: 'CartonSettlementOverview' }).props()).toMatchObject({ period: '2026-09', currency: 'HKD' })
        expect(w.findComponent({ name: 'CartonActionNotice' }).props('message')).toContain('已定位到受影响月份')
      }
      await w.findAll('button').find(row => row.text() === '本月对账')!.trigger('click'); await flushPromises()
      Object.assign(routeState.query, { price_correction: 'PRICE-EXACT-LINE-2' }); await flushPromises()
      expect(w.findComponent(CartonPriceCorrectionDialog).props('receiptLineId')).toBe('PRICE-EXACT-LINE-2')
    } finally { w.unmount() }
  })
  it('keeps the exact correction open when a real router guard refuses the evidence navigation', async () => {
    mockReceiptWorkspace([])
    const actual = await vi.importActual<typeof import('vue-router')>('vue-router')
    const memory = actual.createRouter({ history: actual.createMemoryHistory(), routes: [{ path: '/work', component: defineComponent({ template: '<div />' }) }] })
    await memory.push('/work?factory=huaxing&tab=receipts'); memory.beforeEach(() => false)
    routerReplaceMock.mockImplementation((target: { query: Record<string, string> }) => memory.replace({ path: '/work', query: target.query }))
    const w = mountView('receipts', { CartonPriceCorrectionDialog: true }); await flushPromises()
    try {
      Object.assign(routeState.query, { price_correction: 'KEEP-EXACT-LINE' }); await flushPromises()
      w.findComponent(CartonPriceCorrectionDialog).vm.$emit('navigate', { kind: 'SUPPLIER_SETTLEMENT', code: 'CONFIRMED_SUPPLIER_MONTH', message: '须重核', id: 'BILL1', period: '2026-09' }, 'CNY'); await flushPromises()
      expect(w.findComponent(CartonPriceCorrectionDialog).props('receiptLineId')).toBe('KEEP-EXACT-LINE'); expect(routeState.query.tab).toBe('receipts')
    } finally { w.unmount() }
  })
  function specialFixture(id: string, kind = 'SAMPLE', status = 'SENT') {
    return { id, request_no: `SP-${id}`, kind, factory_id: 'huaxing', requester_name: '车间需求人', revision: 1,
      customer_name: 'Dickie', customer_code: 'DICKIE', status, title: '', purpose: '',
      required_date: businessDateOffset(2), created_at: `${businessDateOffset(-1)}T10:00:00+08:00`,
      lines: [{ id: `${id}-paper`, packaging_type: '外箱', item_no: `ITEM-${id}`, quantity: '100',
        received_quantity: '20', unit: '个', mark_ready: true }], shipments: [],
      permissions: { can_receive: true, can_confirm: status === 'SUBMITTED', can_edit: status === 'SUBMITTED', can_adjust: status !== 'SUBMITTED' } }
  }

  function nativeReceiptOrder(request: ReturnType<typeof specialFixture>) {
    const order = orderFixture(request.request_no, request.required_date, 'PENDING_SUPPLIER')
    return { ...order, order_kind: request.kind, item_no: '', customer_code: request.customer_code,
      lines: request.lines.map(paper => ({ ...order.lines[0]!, id: paper.id, packaging_type: paper.packaging_type,
        required_quantity: paper.quantity, received_quantity: paper.received_quantity,
        remaining_quantity: String(Number(paper.quantity) - Number(paper.received_quantity)) })) }
  }

  it('opens the payable workspace without replacing goods reconciliation and keeps its keyword separate', async () => {
    routerReplaceMock.mockImplementation(async (target: { query: Record<string, string> }) => { Object.assign(routeState.query, target.query) })
    mockReceiptWorkspace([])
    const w = mountView(undefined, { CartonPayables: true }, false); await flushPromises()
    try {
      routeState.query.closing_view = 'payables'; await flushPromises()
      const panel = w.findComponent({ name: 'CartonPayables' })
      expect(panel.props()).toMatchObject({ factoryId: 'huaxing', internal: true }); expect(routeState.query.closing_view).toBe('payables')
      await w.get('[aria-label="顶部搜索"]').setValue('BANK-OUT1'); expect(panel.props('search')).toBe('BANK-OUT1')
      await findButton(w, '返回本月对账').trigger('click'); await flushPromises()
      expect(w.get<HTMLInputElement>('[aria-label="顶部搜索"]').element.value).toBe('')
      routeState.query.closing_view = 'payables'; await flushPromises()
      expect(w.get<HTMLInputElement>('[aria-label="顶部搜索"]').element.value).toBe('BANK-OUT1')
      expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    } finally { w.unmount() }
  })

  it('已归档样板单在台账仅可查看历史，新动作均由主表订单办理', async () => {
    mockReceiptWorkspace([])
    const historic = specialFixture('draft', 'SAMPLE', 'SUBMITTED')
    unifiedApiMock.ledger.mockResolvedValue({ total: 1, can_create: true, statistics: {}, items: [{ kind: historic.kind, special: historic }] })
    const wrapper = mountView('orders')
    await flushPromises()
    const row = wrapper.get('[data-special-request="draft"]')
    expect(row.findAll('button').map(button => button.text())).toEqual(['历史明细'])
    await row.get('button').trigger('click')
    expect(wrapper.getComponent(CartonSpecialRequests).props('requestId')).toBe(historic.id)
    wrapper.unmount()
  })

  it('selects regular, sample and miscellaneous rows together and sends mixed bulk actions with their real identities', async () => {
    const regular = { ...orderFixture('CT-SELECT', businessDateOffset(2), 'CONFIRMED'), can_delete: true }
    mockReceiptWorkspace([regular])
    const sample = { ...specialFixture('sample-select', 'SAMPLE', 'SUBMITTED'), permissions: { can_confirm: true, can_cancel: true, can_delete: true } }
    const misc = { ...specialFixture('misc-select', 'WORKSHOP_MISC', 'SUBMITTED'), permissions: { can_confirm: true, can_cancel: true, can_delete: true } }
    unifiedApiMock.ledger.mockResolvedValue({ total: 3, can_create: true, statistics: {}, items: [{ kind: 'PURCHASE', order: regular }, { kind: 'SAMPLE', special: sample }, { kind: 'WORKSHOP_MISC', special: misc }] })
    const wrapper = mountView('orders'); await flushPromises()
    await wrapper.findAll('[aria-label="全选当前订单结果"]')[0]!.setValue(true); await flushPromises()
    expect(wrapper.get('[aria-label="选择订单 SP-sample-select"]').element).toHaveProperty('checked', true)
    expect(wrapper.get('[aria-label="选择订单 SP-misc-select"]').element).toHaveProperty('checked', true)
    expect(wrapper.get('[aria-label="选择订单 CT-SELECT"]').element).toHaveProperty('checked', true)
    expect(findButton(wrapper, '发给供应商（3）').attributes('disabled')).toBeUndefined()
    await findButton(wrapper, '发给供应商（3）').trigger('click'); await flushPromises()
    const batch = wrapper.getComponent(CartonOrderBatchActionDialog)
    expect(batch.props('entries').map((entry: { kind: string }) => entry.kind)).toEqual(['PURCHASE', 'SAMPLE', 'WORKSHOP_MISC'])
    expect(findButton(wrapper, '生成供应商采购单').attributes('disabled')).toBeDefined()
    expect(findButton(wrapper, '导出累计对账表').attributes('disabled')).toBeDefined()
    batch.vm.$emit('update:open', false); await flushPromises()
    await findButton(wrapper, '批量取消').trigger('click'); await flushPromises()
    expect(batch.props()).toMatchObject({ open: true, action: 'CANCEL' })
    batch.vm.$emit('update:open', false); await flushPromises()
    await findButton(wrapper, '批量删除订单').trigger('click'); await flushPromises()
    expect(batch.props()).toMatchObject({ open: true, action: 'DELETE' })
    batch.vm.$emit('update:open', false); await flushPromises()
    await findButton(wrapper, '清空选择').trigger('click'); await flushPromises()
    await wrapper.get('[aria-label="选择订单 SP-sample-select"]').setValue(true); await flushPromises()
    expect(findButton(wrapper, '发给供应商（1）').attributes('disabled')).toBeUndefined()
    wrapper.unmount()
  })

  it('previews sample details on hover and focus, pins on click and clears old-scope previews', async () => {
    mockReceiptWorkspace([])
    const special = specialFixture('preview')
    unifiedApiMock.ledger.mockResolvedValue({ total: 1, can_create: true, statistics: {}, items: [{ kind: 'SAMPLE', special }] })
    const wrapper = mountView('orders'); await flushPromises()
    const detail = wrapper.get('[aria-label="查看订单 SP-preview 明细"]')
    await detail.trigger('mouseenter'); await flushPromises()
    expect(wrapper.get('[data-testid="special-order-detail-preview"]').text()).toContain('SP-preview')
    expect(wrapper.getComponent(CartonSpecialRequests).props('previewRequest')).toMatchObject({ id: 'preview' })
    await detail.trigger('mouseleave'); await flushPromises()
    expect(wrapper.find('[data-testid="special-order-detail-preview"]').exists()).toBe(false)
    await detail.trigger('focus'); await flushPromises()
    expect(wrapper.find('[data-testid="special-order-detail-preview"]').exists()).toBe(true)
    await detail.trigger('click'); await detail.trigger('blur'); await flushPromises()
    expect(wrapper.find('[data-testid="special-order-detail-preview"]').exists()).toBe(false)
    expect(wrapper.getComponent(CartonSpecialRequests).props('requestId')).toBe('preview')
    wrapper.getComponent(CartonSpecialRequests).vm.$emit('close'); await flushPromises()
    await detail.trigger('mouseenter'); await flushPromises()
    authStoreState.currentUser = { id: 'new-viewer', identity: { employment_epoch: 2, effective_context_key: 'new-scope' } }; await flushPromises()
    expect(wrapper.find('[data-testid="special-order-detail-preview"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it('按真实主单类型筛选待收订单，排除草稿', async () => {
    const regular = orderFixture('CT-REGULAR', businessDateOffset(4), 'PENDING_SUPPLIER')
    const sample = { ...orderFixture('SP-SAMPLE', businessDateOffset(4), 'PENDING_SUPPLIER'), order_kind: 'SAMPLE' }
    const misc = { ...orderFixture('SP-MISC', businessDateOffset(4), 'PENDING_SUPPLIER'), order_kind: 'WORKSHOP_MISC' }
    mockReceiptWorkspace([regular, sample, misc, { ...sample, order_no: 'SP-DRAFT', status: 'DRAFT' }])
    const wrapper = mountView('receipts')
    await flushPromises()
    expect(cartonApiMock.listOrders).toHaveBeenCalledWith('huaxing', { responsibilityScope: 'ALL', orderKind: 'ALL', receiving: true })
    expect(wrapper.find('[data-receipt-order="SP-DRAFT"]').exists()).toBe(false)
    await wrapper.get('[aria-label="待收订单类型筛选"]').setValue('WORKSHOP_MISC')
    expect(wrapper.findAll('[data-receipt-order]').map(row => row.attributes('data-receipt-order'))).toEqual(['SP-MISC'])
    wrapper.unmount()
  })
  it('closes a pending-order preview when its row is filtered out or the receipt subpage changes', async () => {
    mockReceiptWorkspace([{ ...orderFixture('SP-pending-preview', businessDateOffset(4), 'PENDING_SUPPLIER'), order_kind: 'SAMPLE' }])
    const wrapper = mountView('receipts'); await flushPromises()
    await wrapper.get('[aria-label="查看 SP-pending-preview 完整订单明细"]').trigger('mouseenter'); await flushPromises()
    expect(wrapper.find('[data-testid="order-detail-overlay"]').exists()).toBe(true)
    await wrapper.get('[aria-label="待收订单类型筛选"]').setValue('WORKSHOP_MISC'); await flushPromises()
    expect(wrapper.find('[data-testid="order-detail-overlay"]').exists()).toBe(false)
    await wrapper.get('[aria-label="待收订单类型筛选"]').setValue('ALL'); await flushPromises()
    await wrapper.get('[aria-label="查看 SP-pending-preview 完整订单明细"]').trigger('mouseenter'); await flushPromises()
    await findButton(wrapper, '收料历史').trigger('click'); await flushPromises()
    expect(wrapper.find('[data-testid="order-detail-overlay"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it('receives regular, sample and miscellaneous papers through one atomic command and retains uncertain retries', async () => {
    mockReceiptWorkspace([orderFixture('CT-BATCH', businessDateOffset(4), 'PENDING_SUPPLIER'),
      nativeReceiptOrder(specialFixture('batch-sample')), nativeReceiptOrder(specialFixture('batch-misc', 'WORKSHOP_MISC'))])
    deliveryApiMock.list.mockResolvedValue({ items: [] })
    deliveryApiMock.warehouseReceive.mockRejectedValue(new Error('结果待核实'))
    const wrapper = mountView('receipts'); await flushPromises()
    const sample = wrapper.get('[data-receipt-order="SP-batch-sample"]')
    expect(sample.text()).not.toMatch(/无需合同|需求人|箱唛待补/)
    await wrapper.get('[aria-label="全选待收订单"]').setValue(true)
    await findButton(wrapper, '登记所选订单收料').trigger('click'); await flushPromises()
    await fillAllManualReceiptPapers(wrapper)
    await wrapper.get('[aria-label="人工送货单号"]').setValue('DN-MIXED')
    for (const input of wrapper.findAll('input[aria-label="仓库及仓位"]')) await input.setValue('A-01')
    await findButton(wrapper, '确认入库').trigger('click'); await flushPromises()
    expect(deliveryApiMock.warehouseReceive).toHaveBeenCalledOnce()
    const payload = deliveryApiMock.warehouseReceive.mock.calls[0]![0]
    expect(payload.formal_lines.map((paper: { order_line_id: string }) => paper.order_line_id).sort())
      .toEqual(['LINE-CT-BATCH', 'batch-misc-paper', 'batch-sample-paper'])
    expect(payload.special_requests).toEqual([])
    expect(cartonApiMock.createReceipt).not.toHaveBeenCalled()
    await findButton(wrapper, '确认入库').trigger('click'); await flushPromises()
    expect(deliveryApiMock.warehouseReceive.mock.calls[1]![0].request_id).toBe(payload.request_id)
    wrapper.unmount()
  })

  it('opens a fresh receipt for a selected sample paper when another paper on its own note is pending', async () => {
    mockReceiptWorkspace([])
    const special = specialFixture('paper-scope')
    special.lines.push({ ...special.lines[0]!, id: 'OTHER-SPECIAL-PAPER', packaging_type: '隔板' })
    mockReceiptWorkspace([nativeReceiptOrder(special)])
    deliveryApiMock.list.mockResolvedValue({ items: [{ id: 'SAMPLE-ORIGINAL', lines: [
      { id: 'OLD-SELECTED', source_kind: 'FORMAL',
        order_line_id: special.lines[0]!.id, quantity: '20', remaining_quantity: '0', receivable_quantity: '0' },
      { id: 'OLD-OTHER', source_kind: 'FORMAL',
        order_line_id: 'OTHER-SPECIAL-PAPER', quantity: '30', remaining_quantity: '30', receivable_quantity: '30' },
    ] }] })
    const wrapper = mountView('receipts'); await flushPromises()
    try {
      const row = wrapper.get(`[data-receipt-order="${special.request_no}"]`)
      await row.get('.receipt-order-ledger-grid').trigger('click')
      await row.get(`[aria-label="选择纸品 ${special.lines[0]!.id}"]`).setValue(true)
      await findButton(wrapper, '登记所选订单收料').trigger('click'); await flushPromises()
      expect(wrapper.find('input[aria-label="人工送货单号"]').exists()).toBe(true)
      expect(wrapper.findComponent({ name: 'CartonSupplierReceiving' }).exists()).toBe(false)
    } finally { wrapper.unmount() }
  })

  it.each(['SAMPLE', 'WORKSHOP_MISC'])('uses the same multi-paper selection and cross-filter basket for %s', async kind => {
    const regular = orderFixture('CT-CROSS', businessDateOffset(3), 'PENDING_SUPPLIER')
    const special = specialFixture(`multi-${kind}`, kind)
    special.lines.push({ ...special.lines[0]!, id: `second-${kind}`, packaging_type: '内箱' })
    mockReceiptWorkspace([regular, nativeReceiptOrder(special)])
    const wrapper = mountView('receipts'); await flushPromises()
    const row = wrapper.get(`[data-receipt-order="${special.request_no}"]`)
    await row.get('.receipt-order-ledger-grid').trigger('click')
    const source = row.get<HTMLInputElement>(`[aria-label="选择 ${special.request_no} 待收订单"]`)
    expect(source.element.checked).toBe(false)
    expect(row.find(`[aria-label="展开 ${special.request_no} 收料纸品"]`).exists()).toBe(false)
    expect(row.find(`[aria-label="${special.request_no} 选择收料纸品"]`).exists()).toBe(true)
    await row.get(`[aria-label="选择纸品 ${special.lines[0]!.id}"]`).setValue(true)
    expect(source.element.indeterminate).toBe(true)
    await wrapper.get('[aria-label="待收订单类型筛选"]').setValue('PURCHASE')
    expect(wrapper.find(`[data-receipt-order="${special.request_no}"]`).exists()).toBe(false)
    await wrapper.get('[aria-label="全选待收订单"]').setValue(true)
    await wrapper.get('[aria-label="待收订单类型筛选"]').setValue('ALL')
    expect(wrapper.get<HTMLInputElement>(`[aria-label="选择纸品 ${special.lines[0]!.id}"]`).element.checked).toBe(true)
    expect(wrapper.get<HTMLInputElement>('[aria-label="选择 CT-CROSS 待收订单"]').element.checked).toBe(true)
    await wrapper.get('[aria-label="全选待收订单"]').setValue(true)
    expect(wrapper.get<HTMLInputElement>(`[aria-label="选择 ${special.request_no} 待收订单"]`).element.checked).toBe(true)
    expect(wrapper.get<HTMLInputElement>(`[aria-label="选择纸品 second-${kind}"]`).element.checked).toBe(true)
    await wrapper.get('[aria-label="待收订单类型筛选"]').setValue(kind)
    await wrapper.get('[aria-label="全选待收订单"]').setValue(false)
    await wrapper.get('[aria-label="待收订单类型筛选"]').setValue('ALL')
    expect(wrapper.get<HTMLInputElement>('[aria-label="选择 CT-CROSS 待收订单"]').element.checked).toBe(true)
    expect(wrapper.get<HTMLInputElement>(`[aria-label="选择 ${special.request_no} 待收订单"]`).element.checked).toBe(false)
    wrapper.unmount()
  })

  it.each(['SAMPLE', 'WORKSHOP_MISC'])('directly selects the only remaining %s paper', async kind => {
    mockReceiptWorkspace([])
    const special = specialFixture(`single-${kind}`, kind)
    special.lines.push({ ...special.lines[0]!, id: 'already-received', received_quantity: '100' })
    mockReceiptWorkspace([nativeReceiptOrder(special)])
    const wrapper = mountView('receipts'); await flushPromises()
    const row = wrapper.get(`[data-receipt-order="${special.request_no}"]`)
    expect(row.find('[aria-label$="收料纸品"]').exists()).toBe(false)
    await row.get('.receipt-order-ledger-grid').trigger('click')
    expect(row.get<HTMLInputElement>(`[aria-label="选择 ${special.request_no} 待收订单"]`).element.checked).toBe(true)
    expect(row.find('[aria-label$="选择收料纸品"]').exists()).toBe(false)
    await findButton(wrapper, '登记所选订单收料').trigger('click'); await flushPromises()
    expect(wrapper.get('[role="dialog"]').findAll('[data-label="送货数量"]')).toHaveLength(1)
    expect(wrapper.get('[role="dialog"]').find('[data-label="实收"] input').exists()).toBe(false)
    wrapper.unmount()
  })

  it('deducts defects once from new manual gross quantities across all three order kinds', async () => {
    const regular = orderFixture('CT-NET', businessDateOffset(3), 'PENDING_SUPPLIER')
    const requests = [specialFixture('net-sample'), specialFixture('net-misc', 'WORKSHOP_MISC')]
    for (const request of requests) request.lines[0]!.received_quantity = '0'
    mockReceiptWorkspace([regular, ...requests.map(nativeReceiptOrder)])
    deliveryApiMock.warehouseReceive.mockRejectedValue(new Error('结果待核实'))
    const wrapper = mountView('receipts'); await flushPromises()
    await wrapper.get('[aria-label="全选待收订单"]').setValue(true)
    await findButton(wrapper, '登记所选订单收料').trigger('click'); await flushPromises()
    await wrapper.get('[aria-label="人工送货单号"]').setValue('DN-NET')
    const dialog = wrapper.get('[role="dialog"]')
    expect(dialog.find('input[aria-label$=" 实收"]').exists()).toBe(false)
    for (const row of dialog.findAll('tr.receipt-review-row')) {
      await row.get('input[aria-label$=" 送货数量"]').setValue('100')
      await row.get('input[aria-label$=" 单价"]').setValue('2.5')
      await row.get('input[aria-label$=" 破损"]').setValue('2')
      await row.get('input[aria-label$=" 拒收"]').setValue('3')
      await row.get('input[aria-label$=" 其他不可用"]').setValue('1')
      expect(row.get('[data-label="实收入库"]').text()).toBe('94个')
      await row.get('input[aria-label="仓库及仓位"]').setValue('A-01')
    }
    expect(dialog.text()).toContain('实收入库282')
    await findButton(wrapper, '确认入库').trigger('click'); await flushPromises()
    const payload = deliveryApiMock.warehouseReceive.mock.calls[0]![0]
    expect(payload.formal_lines).toHaveLength(3)
    for (const line of payload.formal_lines) expect(line).toMatchObject({ delivered_quantity: 100, received_quantity: 100, damaged_quantity: 2, rejected_quantity: 3, unusable_quantity: 1,
      location_allocations: [{ location_id: 'LOC-A', quantity: 94 }] })
    expect(payload.special_requests).toEqual([])
    wrapper.unmount()
  })

  it('retains gross receipt evidence with no allocations when every received paper is rejected', async () => {
    mockReceiptWorkspace([orderFixture('CT-REJECTED', businessDateOffset(3), 'PENDING_SUPPLIER')])
    unifiedApiMock.list.mockResolvedValue({ total: 2, items: [specialFixture('rejected-sample'), specialFixture('rejected-misc', 'WORKSHOP_MISC')] })
    deliveryApiMock.warehouseReceive.mockRejectedValue(new Error('结果待核实'))
    const wrapper = mountView('receipts'); await flushPromises()
    await wrapper.get('[aria-label="全选待收订单"]').setValue(true)
    await findButton(wrapper, '登记所选订单收料').trigger('click'); await flushPromises()
    await wrapper.get('[aria-label="人工送货单号"]').setValue('DN-REJECTED')
    for (const row of wrapper.get('[role="dialog"]').findAll('tr.receipt-review-row')) {
      await row.get('input[aria-label$=" 送货数量"]').setValue('50')
      await row.get('input[aria-label$=" 单价"]').setValue('2.5')
      await row.get('input[aria-label$=" 拒收"]').setValue('50')
      expect(row.get('[data-label="实收入库"]').text()).toBe('0个')
      expect(row.find('input[aria-label="仓库及仓位"]').exists()).toBe(false)
    }
    await findButton(wrapper, '确认入库').trigger('click'); await flushPromises()
    const payload = deliveryApiMock.warehouseReceive.mock.calls[0]![0]
    expect(payload.formal_lines[0]).toMatchObject({ received_quantity: 50, rejected_quantity: 50, location_allocations: [] })
    for (const request of payload.special_requests) expect(request.lines[0]).toMatchObject({ received_quantity: 50, rejected_quantity: 50, location_allocations: [] })
    wrapper.unmount()
  })

  it('accepts decimal full rejection using the supported four-decimal quantity precision', async () => {
    mockReceiptWorkspace([orderFixture('CT-DECIMAL', businessDateOffset(3), 'PENDING_SUPPLIER')])
    deliveryApiMock.warehouseReceive.mockRejectedValue(new Error('结果待核实'))
    const wrapper = mountView('receipts'); await flushPromises()
    await wrapper.get('[aria-label="登记 CT-DECIMAL 收料"]').trigger('click'); await flushPromises()
    await wrapper.get('[aria-label="人工送货单号"]').setValue('DN-DECIMAL')
    await wrapper.get('[aria-label="MANUAL-LINE-CT-DECIMAL 送货数量"]').setValue('0.3')
    await wrapper.get('[aria-label="MANUAL-LINE-CT-DECIMAL 单价"]').setValue('2.5')
    await wrapper.get('[aria-label="MANUAL-LINE-CT-DECIMAL 破损"]').setValue('0.1')
    await wrapper.get('[aria-label="MANUAL-LINE-CT-DECIMAL 拒收"]').setValue('0.2')
    expect(wrapper.get('[data-label="实收入库"]').text()).toBe('0个')
    expect(wrapper.get('[role="dialog"]').text()).toContain('实收入库0')
    await wrapper.get('[aria-label="MANUAL-LINE-CT-DECIMAL 送货数量"]').setValue('0.3001')
    expect(wrapper.get('[data-label="实收入库"]').text()).toBe('0.0001个')
    await wrapper.get('[aria-label="MANUAL-LINE-CT-DECIMAL 送货数量"]').setValue('0.3')
    await findButton(wrapper, '确认入库').trigger('click'); await flushPromises()
    expect(deliveryApiMock.warehouseReceive).toHaveBeenCalledWith(expect.objectContaining({ formal_lines: [expect.objectContaining({
      delivered_quantity: 0.3, received_quantity: 0.3, damaged_quantity: 0.1, rejected_quantity: 0.2, location_allocations: [],
    })] }))
    wrapper.unmount()
  })

  it('submits only the direct row after other selected sources have cached drafts', async () => {
    mockReceiptWorkspace(['CT-DIRECT-A', 'CT-DIRECT-B'].map(no => orderFixture(no, businessDateOffset(3), 'PENDING_SUPPLIER')))
    deliveryApiMock.warehouseReceive.mockRejectedValue(new Error('结果待核实'))
    const wrapper = mountView('receipts'); await flushPromises()
    await wrapper.get('[aria-label="全选待收订单"]').setValue(true)
    await findButton(wrapper, '登记所选订单收料').trigger('click'); await flushPromises()
    await fillAllManualReceiptPapers(wrapper)
    await wrapper.get('[aria-label="关闭收料录入"]').trigger('click')
    await wrapper.get('[aria-label="登记 CT-DIRECT-A 收料"]').trigger('click'); await flushPromises()
    const dialog = wrapper.get('[role="dialog"]')
    expect(dialog.findAll('tr.receipt-review-row')).toHaveLength(1)
    expect(dialog.text()).not.toContain('CT-DIRECT-B')
    await wrapper.get('[aria-label="人工送货单号"]').setValue('DN-DIRECT-A')
    await wrapper.get('[aria-label="仓库及仓位"]').setValue('A-01')
    await findButton(wrapper, '确认入库').trigger('click'); await flushPromises()
    expect(deliveryApiMock.warehouseReceive).toHaveBeenCalledWith(expect.objectContaining({ formal_lines: [expect.objectContaining({ order_line_id: 'LINE-CT-DIRECT-A' })] }))
    wrapper.unmount()
  })

  it('rejects invalid gross and defect quantities without clamping them to a valid receipt', async () => {
    mockReceiptWorkspace([orderFixture('CT-INVALID-NET', businessDateOffset(3), 'PENDING_SUPPLIER')])
    const wrapper = mountView('receipts'); await flushPromises()
    await wrapper.get('[aria-label="登记 CT-INVALID-NET 收料"]').trigger('click'); await flushPromises()
    await wrapper.get('[aria-label="人工送货单号"]').setValue('DN-INVALID-NET')
    await wrapper.get('[aria-label="MANUAL-LINE-CT-INVALID-NET 送货数量"]').setValue('100')
    await wrapper.get('[aria-label="MANUAL-LINE-CT-INVALID-NET 拒收"]').setValue('101')
    expect(wrapper.get('[data-label="实收入库"]').text()).toContain('数量待核对')
    await findButton(wrapper, '确认入库').trigger('click')
    expect(wrapper.get('[data-testid="receipt-save-feedback"]').text()).toContain('不能大于本次送货数量')
    await wrapper.get('[aria-label="MANUAL-LINE-CT-INVALID-NET 拒收"]').setValue('-1')
    await findButton(wrapper, '确认入库').trigger('click')
    expect(wrapper.get('[data-testid="receipt-save-feedback"]').text()).toContain('有效数字')
    expect(cartonApiMock.createReceipt).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('opens the unified source library from special receipt navigation without a retired mark-panel target', async () => {
    mockReceiptWorkspace([{ ...orderFixture('SP-linked', businessDateOffset(4), 'PENDING_SUPPLIER'), order_kind: 'SAMPLE' }])
    deliveryApiMock.list.mockResolvedValue({ items: [] })
    const wrapper = mountView('receipts'); await flushPromises()
    await wrapper.get('[aria-label="登记 SP-linked 收料"]').trigger('click'); await flushPromises()
    await findButton(wrapper, '箱唛资料库').trigger('click'); await flushPromises()
    expect(routerReplaceMock).toHaveBeenCalledWith({ query: { factory: 'huaxing', tab: 'carton-marks' } })
    wrapper.unmount()
  })

  it('keeps the shared receipt lookup alive during a same-scope session refresh', async () => {
    mockReceiptWorkspace([{ ...orderFixture('SP-refresh', businessDateOffset(4), 'PENDING_SUPPLIER'), order_kind: 'SAMPLE' }])
    authStoreState.currentUser = { id: 'warehouse', identity: { employment_epoch: 1, effective_context_key: 'same' } }
    let finish!: (result: { shipments: [] }) => void
    supplierPortalApiMock.workspace.mockImplementation(() => new Promise(resolve => { finish = resolve }))
    const wrapper = mountView('receipts'); await flushPromises()
    await wrapper.get('[aria-label="登记 SP-refresh 收料"]').trigger('click')
    authStoreState.currentUser = { id: 'warehouse', identity: { employment_epoch: 1, effective_context_key: 'same' } }
    await flushPromises(); finish({ shipments: [] }); await flushPromises()
    expect(wrapper.get('[role="dialog"]').text()).toContain('SP-refresh')
    wrapper.unmount()
  })

  it('keeps sample customer identity separate from requester and shows actual receipt progress beside regular orders', async () => {
    const regular = orderFixture('CT-MIXED', businessDateOffset(2))
    mockReceiptWorkspace([regular])
    unifiedApiMock.ledger.mockResolvedValue({ total: 2, can_create: true,
      statistics: { pending: 2, overdue: 1, today: 0, dueSoon: 1 },
      items: [{ kind: 'PURCHASE', order: regular }, { kind: 'SAMPLE', special: {
        id: 'sample-row', request_no: 'SP-EXAMPLE', kind: 'SAMPLE', factory_id: 'huaxing',
        requester_name: '装配需求人', customer_name: '', customer_code: '', status: 'PARTIALLY_RECEIVED',
        required_date: businessDateOffset(-2), created_at: `${businessDateOffset(-7)}T10:00:00+08:00`,
        lines: [{ id: 'sample-paper', packaging_type: '外箱', item_no: 'SAMPLE-ITEM', quantity: '123.0000',
          received_quantity: '23.0000', unit: '个', mark_ready: false }], permissions: {},
      } }],
    })
    const wrapper = mountView('orders'); await flushPromises()
    expect(wrapper.find('[data-order-no="CT-MIXED"]').exists()).toBe(true)
    const sample = wrapper.get('[data-special-request="sample-row"]')
    expect(sample.get('[aria-label="SP-EXAMPLE 客户"]').text()).toBe('客户未关联客户')
    expect(sample.get('[aria-label="SP-EXAMPLE 单号"]').text()).toContain('SP-EXAMPLE')
    expect(sample.text()).not.toMatch(/无需合同|装配需求人|箱唛待补|箱唛已明确/)
    expect(sample.get('[aria-label="SP-EXAMPLE 到货进度"]').text()).toContain('23/123')
    expect(sample.get('[aria-label="SP-EXAMPLE 到货进度"]').text()).toContain('待 100 件')
    expect(sample.get('[aria-label="SP-EXAMPLE 交期提醒"]').text()).toContain('已逾期 2 天')
    expect(sample.text()).not.toContain('123.0000')
    expect(sample.get('input[type="checkbox"]').attributes('aria-label')).toBe('选择订单 SP-EXAMPLE')
    expect(sample.get('button[aria-label="查看订单 SP-EXAMPLE 明细"]').text()).toBe('历史明细')
    wrapper.unmount()
  })

  it('replaces the unordered intake shortcut with a separate special receiving workspace', async () => {
    mockReceiptWorkspace([])
    const wrapper = mountView('receipts'); await flushPromises()
    expect(wrapper.findAll('button').some(row => row.text() === '无落单入库')).toBe(false)
    expect(wrapper.findAll('button').some(row => row.text() === '样板与杂单待收')).toBe(false)
    expect(wrapper.findAll('button').some(row => row.text() === '供应商发货待收')).toBe(true)
    expect(cartonApiMock.createReceipt).not.toHaveBeenCalled(); wrapper.unmount()
  })

  it('opens an applicant-only account directly in its own requests without reading normal customers, ledgers or assignments', async () => {
    authStoreMock.can.mockImplementation((permission: string) => permission === 'carton_procurement:special_request_submit')
    authStoreState.currentUser = { id: 'applicant', identity: { employment_epoch: 1 } }
    const wrapper = mountView(); await flushPromises()
    expect(wrapper.get('nav[aria-label="纸箱采购协同功能"]').findAll('button').map(row => row.text())).toEqual(['订单管理'])
    expect(wrapper.find('[aria-label="订单类型筛选"]').exists()).toBe(true)
    expect(unifiedApiMock.ledger).toHaveBeenCalled()
    expect(cartonApiMock.listCustomers).not.toHaveBeenCalled(); expect(cartonApiMock.listOrdersPage).not.toHaveBeenCalled(); expect(dashboardMock.workspace).not.toHaveBeenCalled()
    expect(cartonCustomerResponsibilitiesApi.get).not.toHaveBeenCalled()
    expect(wrapper.get('[aria-label="订单管理子页面"]').text()).not.toContain('箱唛资料库'); expect(wrapper.get('[aria-label="订单管理子页面"]').text()).not.toContain('排期核对')
    expect(wrapper.findComponent(CartonOrderReceiptDialog).exists()).toBe(false)
    routeState.query.tab = 'carton-marks'; routeState.query.mark_request = 'legacy'; routeState.query.mark_line = 'legacy-paper'; await flushPromises()
    expect(wrapper.findComponent({ name: 'CartonMarkAssetLibrary' }).exists()).toBe(false)
    expect(wrapper.findComponent(CartonSpecialRequests).exists()).toBe(false)
    expect(wrapper.get('[aria-label="订单类型筛选"]').exists()).toBe(true)
    expect(wrapper.get('[aria-label="订单管理子页面"] [aria-current="page"]').text()).toBe('订单台账')
    wrapper.unmount()
  })


it('opens existing-order merge from the pending order row More menu only', async () => {
  const order = orderFixture('CT-MERGE', businessDateOffset(5), 'CONFIRMED')
  mockReceiptWorkspace([order])
  const wrapper = mountView('orders', { CartonOrderMergeDialog: true }); await flushPromises()
  expect(wrapper.find('[aria-label="订单更多操作"]').exists()).toBe(false)
  expect(wrapper.text()).not.toContain('合单草稿组')
  await wrapper.get('[aria-label="更多 CT-MERGE 订单操作"]').trigger('click')
  await wrapper.get('[aria-label="合单 CT-MERGE"]').trigger('click')
  expect(wrapper.find('carton-order-merge-dialog-stub').exists()).toBe(true)
  expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
  wrapper.unmount()
})
it('keeps order ownership while allowing factory-wide receiving after switching to all', async () => {
  const own = orderFixture('CT-OWN', businessDateOffset(5), 'PENDING_SUPPLIER')
  const other = { ...orderFixture('CT-OTHER', businessDateOffset(5), 'PENDING_SUPPLIER'), customer_code: 'OTHER', customer_name: 'Other' }
  mockReceiptWorkspace([own, other])
  vi.mocked(cartonCustomerResponsibilitiesApi.get).mockResolvedValue({
    can_manage: true, unrestricted: false, own_customer_codes: ['DICKIE'], blocked_customer_codes: ['OTHER'], users: [], customers: [],
  })
  const wrapper = mountView('orders'); await flushPromises()
  expect(wrapper.get<HTMLSelectElement>('[aria-label="查看客户范围"]').element.value).toBe('OWN')
  expect(cartonApiMock.listOrdersPage).toHaveBeenLastCalledWith('huaxing', expect.objectContaining({ responsibility_scope: 'OWN' }))
  await wrapper.get('[aria-label="查看客户范围"]').setValue('ALL'); await flushPromises()
  expect(cartonApiMock.listOrdersPage).toHaveBeenLastCalledWith('huaxing', expect.objectContaining({ responsibility_scope: 'ALL' }))
  const otherRow = wrapper.get('[data-order-no="CT-OTHER"]')
  expect(otherRow.text()).toContain('Other')
  expect(otherRow.findAll('button').some(button => button.text().includes('登记收料'))).toBe(true)
  await openOrderMoreActions(otherRow, 'CT-OTHER')
  expect(wrapper.find('[aria-label="加减 CT-OTHER 数量"]').exists()).toBe(false)
  expect(wrapper.get('[aria-label="拆单 CT-OTHER"]').exists()).toBe(true)
  expect(cartonApiMock.updateOrder).not.toHaveBeenCalled()
  wrapper.unmount()
})

it('loads all receipt customers without changing the independent order customer filter', async () => {
  routerReplaceMock.mockImplementation(async (target: { query: Record<string, string> }) => { Object.assign(routeState.query, target.query) })
  const other = { ...orderFixture('CT-RECEIVE-OTHER', businessDateOffset(5), 'PENDING_SUPPLIER'), customer_code: 'OTHER', customer_name: 'Other' }
  mockReceiptWorkspace([other])
  vi.mocked(cartonCustomerResponsibilitiesApi.get).mockResolvedValue({ can_manage: true, unrestricted: false,
    own_customer_codes: [], blocked_customer_codes: ['OTHER'], users: [], customers: [] })
  const wrapper = mountView('receipts'); await flushPromises()
  expect(wrapper.get('[aria-label="收料客户范围"]').text()).toContain('本厂全部客户')
  expect(wrapper.find('[aria-label="查看客户范围"]').exists()).toBe(false)
  expect(cartonApiMock.listOrders).toHaveBeenCalledWith('huaxing', { responsibilityScope: 'ALL', orderKind: 'ALL', receiving: true })
  expect(wrapper.find('[aria-label="选择 CT-RECEIVE-OTHER 待收订单"]').exists()).toBe(true)
  await findButton(wrapper, '订单管理').trigger('click'); await flushPromises()
  expect(wrapper.get<HTMLSelectElement>('[aria-label="查看客户范围"]').element.value).toBe('OWN')
  expect(cartonApiMock.listOrdersPage).toHaveBeenLastCalledWith('huaxing', expect.objectContaining({ responsibility_scope: 'OWN' }))
  wrapper.unmount()
})

it.each(['*', 'system'])('shows the split entry inside More for a global administrator bound to %s', async department => {
  const { useAuthStore } = await vi.importActual<typeof import('@/stores/auth')>('@/stores/auth')
  const administrator = useAuthStore(createPinia())
  administrator.authzMode = 'enforce'
  administrator.grants = [{ role_id: 'admin', role_code: 'admin', role_name: '系统管理员',
    factory_id: '*', department, permissions: [], data_scope: 'all' }]
  authStoreMock.can.mockImplementation((permission: string, factory?: string, scope?: string) =>
    administrator.can(permission, factory, scope))
  routeState.query.factory = 'huakang-b'
  const order = { ...orderFixture('CT-SPLIT-ADMIN', businessDateOffset(5), 'PENDING_SUPPLIER'), factory_id: 'huakang-b' }
  mockReceiptWorkspace([order])
  const wrapper = mountView('orders', { CartonOrderSplitDialog: true }); await flushPromises()
  expect(wrapper.find('[aria-label="打开 CT-SPLIT-ADMIN 拆单与记录"]').exists()).toBe(false)
  await wrapper.get('[aria-label="更多 CT-SPLIT-ADMIN 订单操作"]').trigger('click')
  expect(wrapper.get('[aria-label="加减 CT-SPLIT-ADMIN 数量"]').attributes('disabled')).toBeUndefined()
  const split = wrapper.get('[role="menuitem"][aria-label="拆单 CT-SPLIT-ADMIN"]')
  expect(split.attributes('disabled')).toBeUndefined()
  await split.trigger('click')
  const dialog = wrapper.findComponent({ name: 'CartonOrderSplitDialog' })
  expect(dialog.props('canCreate')).toBe(true)
  expect(dialog.props('order').factory_id).toBe('huakang-b')
  wrapper.unmount()
})

it('keeps the split entry only inside More for a read-only account without granting creation', async () => {
  const order = orderFixture('CT-SPLIT-ENTRY', businessDateOffset(5), 'PENDING_SUPPLIER')
  cartonApiMock.listOrders.mockResolvedValue([order])
  cartonApiMock.listCustomers.mockResolvedValue([])
  cartonApiMock.listMovements.mockResolvedValue([])
  cartonApiMock.listClosings.mockResolvedValue([])
  cartonApiMock.listExceptions.mockResolvedValue([])
  authStoreMock.can.mockImplementation(permission => permission === 'carton_procurement:read')
  const wrapper = mountView('orders', { CartonOrderSplitDialog: true }); await flushPromises()
  expect(wrapper.find('[aria-label="打开 CT-SPLIT-ENTRY 拆单与记录"]').exists()).toBe(false)
  expect(wrapper.find('[aria-label="拆单 CT-SPLIT-ENTRY"]').exists()).toBe(false)
  await wrapper.get('[aria-label="更多 CT-SPLIT-ENTRY 订单操作"]').trigger('click')
  await wrapper.get('[role="menuitem"][aria-label="拆单 CT-SPLIT-ENTRY"]').trigger('click')
  expect(wrapper.findComponent({ name: 'CartonOrderSplitDialog' }).props('canCreate')).toBe(false)
  expect(wrapper.findComponent({ name: 'CartonOrderSplitDialog' }).props('order').order_no).toBe('CT-SPLIT-ENTRY')
  wrapper.unmount()
})

it('supplements a missing contract on an issued sample without changing its customer', async () => {
  const order = { ...orderFixture('SP-SUPPLEMENT', businessDateOffset(5), 'PENDING_SUPPLIER'),
    order_kind: 'SAMPLE', contract_no: '', item_no: 'EXISTING' }
  cartonApiMock.listOrders.mockResolvedValue([order])
  cartonApiMock.supplementOrder.mockResolvedValue({ ...order, contract_no: 'CN-2026' })
  authStoreMock.can.mockReturnValue(true)
  const wrapper = mountView('orders')
  try {
    await flushPromises()
    await wrapper.get('[aria-label="查看 SP-SUPPLEMENT 完整订单明细"]').trigger('click')
    const form = wrapper.get('[aria-label="补录合同号"]').element.closest('form')!
    expect(form.querySelector('select')).toBeNull()
    expect(wrapper.find('[aria-label="补录货号"]').exists()).toBe(false)
    await wrapper.get('[aria-label="补录合同号"]').setValue('CN-2026')
    expect(form.querySelector('button')!.disabled).toBe(true)
    await wrapper.get('[aria-label="补录原因"]').setValue('按合同补齐')
    await wrapper.get('form:has([aria-label="补录合同号"])').trigger('submit')
    expect(cartonApiMock.supplementOrder).toHaveBeenCalledWith(expect.objectContaining({ order_no: order.order_no,
      revision: order.revision }), { customer_code: '', contract_no: 'CN-2026', item_no: '' }, '按合同补齐')
  } finally { wrapper.unmount() }
})

it('shows supplier date differences in both the internal ledger and order details', async () => {
  const order = { ...orderFixture('CT-DUE-DIFF', businessDateOffset(5), 'PENDING_SUPPLIER'), supplier_acceptance: {
    status: 'ACCEPTED', label: '供应商已接单', issue_id: 'ISSUE-A', document_no: 'DOC-A', accepted_at: '',
    accepted_line_count: 1, total_line_count: 1, delivery_differences: [{ order_line_id: 'LINE-A', packaging_type: '外箱',
      planned_date: '2026-10-10', promised_date: '2026-10-12', difference_days: 2 }] } }
  cartonApiMock.listOrders.mockResolvedValue([order])
  cartonApiMock.listCustomers.mockResolvedValue([])
  cartonApiMock.listMovements.mockResolvedValue([])
  cartonApiMock.listClosings.mockResolvedValue([])
  cartonApiMock.listExceptions.mockResolvedValue([])
  const wrapper = mountView('orders'); await flushPromises()
  expect(wrapper.get('[data-order-no="CT-DUE-DIFF"]').text()).toContain('外箱承诺 2026-10-12，比计划晚 2 天')
  await wrapper.get('[aria-label="查看 CT-DUE-DIFF 完整订单明细"]').trigger('click')
  expect(wrapper.get('[aria-label="订单供应商接单信息"]').text()).toContain('供应商承诺 2026-10-12，延后 2 天')
  wrapper.unmount()
})


  it('keeps one read-only supplier-change source in a collapsed dashboard disclosure and preserves its query across tabs', async () => {
    mockReceiptWorkspace([])
    const Changes = defineComponent({ name: 'CartonSupplierChangeTasks', props: { factoryId: String, viewerKey: String, internal: Boolean, readOnly: Boolean, embedded: Boolean, showClosed: Boolean },
      emits: ['pending-state', 'update:showClosed'], template: '<div data-testid="supplier-change-source">版本回执内容</div>' })
    const wrapper = mountView('dashboard', { CartonSupplierChangeTasks: Changes }); await flushPromises()
    const panel = wrapper.get('[aria-label="供应商变更通知"]')
    const supplierColumn = wrapper.get('[aria-label="供应商待办"]')
    expect(supplierColumn.find('[aria-label="供应商变更通知"]').exists()).toBe(true)
    expect(supplierColumn.find('[aria-label="供应商送货待核实"]').exists()).toBe(true)
    expect(wrapper.get('[aria-label="业务排期提醒"]').element.parentElement).toBe(supplierColumn.element.parentElement)
    expect(supplierColumn.element.firstElementChild).toBe(panel.element)
    expect(panel.classes()).not.toContain('lg:col-span-2')
    const toggle = panel.get('button[aria-controls="dashboard-supplier-change-content"]')
    expect(toggle.attributes('aria-expanded')).toBe('false')
    const child = wrapper.getComponent(Changes), element = child.element
    expect(child.props()).toMatchObject({ factoryId: 'huaxing', internal: true, readOnly: true, embedded: true, showClosed: false })
    expect(panel.get('#dashboard-supplier-change-content').attributes('style')).toContain('display: none')
    child.vm.$emit('pending-state', { loading: false, error: '', counts: { REGULAR: 2, SPECIAL: 3, REPLENISHMENT: 1 } }); await flushPromises()
    expect(toggle.text()).toContain('6 项待处理')
    await toggle.trigger('click')
    expect(wrapper.getComponent(Changes).element).toBe(element)
    child.vm.$emit('update:showClosed', true); await flushPromises()
    await toggle.trigger('click'); expect(wrapper.getComponent(Changes).element).toBe(element)
    await toggle.trigger('click')
    routeState.query.tab = 'exceptions'; await flushPromises()
    expect(wrapper.findComponent(Changes).exists()).toBe(false)
    expect(wrapper.text()).not.toContain('供应商变更通知')
    routeState.query.tab = 'dashboard'; await flushPromises()
    expect(wrapper.findAllComponents(Changes)).toHaveLength(1)
    expect(wrapper.getComponent(Changes).props('showClosed')).toBe(true)
    expect(wrapper.get('[aria-controls="dashboard-supplier-change-content"]').attributes('aria-expanded')).toBe('true')
    authStoreState.currentUser = { id: 'CHANGE-NOTICE-NEXT', identity: { employment_epoch: 2, effective_context_key: 'NEW-CONTEXT' } }; await flushPromises()
    expect(wrapper.getComponent(Changes).props('showClosed')).toBe(false)
    expect(wrapper.get('[aria-controls="dashboard-supplier-change-content"]').attributes('aria-expanded')).toBe('false')
    expect(wrapper.get('[aria-label="供应商变更通知"]').text()).not.toContain('6 项待处理')
    expect(wrapper.get('[aria-label="供应商变更通知"]').text()).toContain('读取中')
    wrapper.unmount()
  })
  it('shows unknown or failed supplier-change counts distinctly from a successfully empty queue', async () => {
    mockReceiptWorkspace([])
    const Changes = defineComponent({ name: 'CartonSupplierChangeTasks', emits: ['pending-state'], template: '<div />' })
    const wrapper = mountView('dashboard', { CartonSupplierChangeTasks: Changes }); await flushPromises()
    const child = wrapper.getComponent(Changes), panel = wrapper.get('[aria-label="供应商变更通知"]')
    const zero = { REGULAR: 0, SPECIAL: 0, REPLENISHMENT: 0 }
    child.vm.$emit('pending-state', { loading: true, error: '', counts: zero }); await flushPromises()
    expect(panel.text()).toContain('读取中'); expect(panel.text()).not.toContain('0 项待处理')
    child.vm.$emit('pending-state', { loading: false, error: '连接失败', counts: zero }); await flushPromises()
    expect(panel.text()).toContain('暂不可用'); expect(panel.get('[role="alert"]').text()).toContain('通知读取失败')
    expect(panel.text()).not.toContain('0 项待处理')
    child.vm.$emit('pending-state', { loading: false, error: '', counts: zero }); await flushPromises()
    expect(panel.text()).toContain('0 项待处理'); expect(panel.find('[role="alert"]').exists()).toBe(false)
    wrapper.unmount()
  })
  it('does not mount supplier changes without internal procurement read access', async () => {
    mockReceiptWorkspace([])
    authStoreMock.can.mockImplementation(permission => permission !== 'carton_procurement:read')
    const wrapper = mountView('dashboard'); await flushPromises()
    expect(wrapper.find('[aria-label="供应商变更通知"]').exists()).toBe(false)
    expect(wrapper.findComponent({ name: 'CartonSupplierChangeTasks' }).exists()).toBe(false)
    wrapper.unmount()
  })
  it.each(['can_return_stock', 'can_replenish', 'can_undo_replenish'])('历史单即使带有过期 %s 权限也只能查看', async permission => {
    mockReceiptWorkspace([])
    const row = { ...specialFixture('stock-source'), permissions: { [permission]: true } }
    unifiedApiMock.ledger.mockResolvedValue({ total: 1, can_create: false, statistics: {}, items: [{ kind: row.kind, special: row }] })
    const wrapper = mountView('orders', { CartonSpecialStockActionDialog: true })
    await flushPromises()
    const card = wrapper.get('[data-special-request="stock-source"]')
    await card.get('button').trigger('click')
    expect(wrapper.getComponent(CartonSpecialRequests).props('requestId')).toBe(row.id)
    expect(wrapper.findComponent({ name: 'CartonSpecialStockActionDialog' }).exists()).toBe(false)
    wrapper.unmount()
  })

  it('opens the corresponding workspace from each dashboard statistic card', async () => {
    const wrapper = mountView('dashboard'); await flushPromises()
    for (const [label, tab] of [['查看待跟进订单', 'orders'], ['查看本周核对与提醒', 'weekly-check'], ['查看当前库存结存', 'inventory'], ['查看未关闭异常', 'exceptions']]) {
      await wrapper.get(`button[aria-label="${label}"]`).trigger('click')
      expect(routerReplaceMock).toHaveBeenLastCalledWith({ query: { factory: 'huaxing', tab } })
    }
    wrapper.unmount()
  })
  it('opens the exact follow-up scope from the dashboard, clearing stale ledger filters without syncing customers', async () => {
    mockReceiptWorkspace([])
    const wrapper = mountView('orders'); await flushPromises()
    try {
      await wrapper.get('[aria-label="查看客户范围"]').setValue('ALL')
      await wrapper.get('[aria-label="订单类型筛选"]').setValue('WORKSHOP_MISC')
      await wrapper.get('[aria-label="供应商接单状态筛选"]').setValue('ACCEPTED')
      await wrapper.get('[aria-label="订单状态筛选"]').setValue('COMPLETED')
      routeState.query.tab = 'dashboard'; await flushPromises()
      const syncs = cartonApiMock.synchronizeBusinessCustomers.mock.calls.length
      await wrapper.get('select[aria-describedby="dashboard-customer-scope"]').setValue('Dickie')
      await wrapper.get('[aria-label="顶部搜索"]').setValue('SP-021')
      await new Promise(resolve => setTimeout(resolve, 230)); await flushPromises()
      expect(dashboardMock.workspace).toHaveBeenLastCalledWith('huaxing', expect.objectContaining({
        customer: 'Dickie', responsibility_scope: 'ALL', search: 'SP-021',
      }))
      await wrapper.get('[aria-label="查看待跟进订单"]').trigger('click')
      routeState.query.tab = 'orders'; await flushPromises()
      expect(unifiedApiMock.ledger).toHaveBeenLastCalledWith('huaxing', expect.objectContaining({
        kind: 'ALL', responsibility_scope: 'ALL', customer_name: 'Dickie', search: 'SP-021', status_filter: 'FOLLOW_UP',
        collaboration_filter: 'ALL', due_filter: 'ALL', order_from: '', order_to: '', offset: 0,
      }), expect.any(AbortSignal))
      expect(cartonApiMock.synchronizeBusinessCustomers).toHaveBeenCalledTimes(syncs)
    } finally { wrapper.unmount() }
  })
  it('keeps repeated SO rows actionable with separate source keys and pre-fills the actual customer PO', async () => {
    mockReceiptWorkspace([])
    mockWeeklySchedule([
      pendingScheduleFixture('SC-SO-DUP', 4, { source_reference: 'SO-21', customer_po: 'ORIGINAL-PO',
        schedule_identity: 'KEY-SO-4', schedule_identity_duplicate: true,
        schedule_change: 'REVIEW_REQUIRED', match_status: 'REVIEW_REQUIRED' }),
      pendingScheduleFixture('SC-SO-DUP', 5, { source_reference: 'SO-21', customer_po: 'ORIGINAL-PO',
        schedule_identity: 'KEY-SO-5', schedule_identity_duplicate: true,
        schedule_change: 'REVIEW_REQUIRED', match_status: 'REVIEW_REQUIRED' }),
    ])
    const wrapper = mountView('weekly-check'); await flushPromises()
    const actions = wrapper.findAll('[data-schedule-action="SC-SO-DUP ITEM-SCHEDULE"]')
    expect(actions).toHaveLength(2)
    expect(actions.every(action => !action.attributes('disabled'))).toBe(true)
    expect(wrapper.get('table.weekly-schedule-table').text()).toContain('待人工确认')
    await actions[0]!.trigger('click'); await flushPromises()
    expect(wrapper.get<HTMLInputElement>('[aria-label="客户 PO"]').element.value).toBe('ORIGINAL-PO')
    expect(wrapper.get('[data-testid="order-form-overlay"]').text()).toContain('可继续保存本行订单')
    wrapper.unmount()
  })

  it.each(['0004685', ''])('prefills actual source PO %s without substituting the contract or SO', async customer_po => {
    mockReceiptWorkspace([])
    mockWeeklySchedule([pendingScheduleFixture('RL-452547-8', 4, { source_reference: 'RL-452547-8', customer_po })])
    const wrapper = mountView('weekly-check'); await flushPromises()
    await wrapper.get('[data-schedule-action="RL-452547-8 ITEM-SCHEDULE"]').trigger('click'); await flushPromises()
    expect(wrapper.get<HTMLInputElement>('[aria-label="客户 PO"]').element.value).toBe(customer_po)
    expect(wrapper.get<HTMLInputElement>('[aria-label="合同号"]').element.value).toBe('RL-452547-8')
    wrapper.unmount()
  })

  it('uses current order deadlines in the schedule and only puts due/review work on the prominent board', async () => {
    const masterGet = vi.spyOn(cartonMasterApi, 'get').mockResolvedValue(emptyMaster())
    const makeRow = (contract: string, days: number, sourceRow: number, extra: Partial<CartonImportPreviewRow> = {}) =>
      pendingScheduleFixture(contract, sourceRow, { customer_due_date: businessDateOffset(days + 10), ...extra })
    const draft = { ...orderFixture('CT-DRAFT-DEADLINE', businessDateOffset(5), 'CONFIRMED'), contract_no: 'DRAFT-DEADLINE', item_no: 'ITEM-SCHEDULE', customer_po: 'PO-DRAFT-DEADLINE' }
    const placed = { ...orderFixture('CT-PLACED-DEADLINE', businessDateOffset(5), 'PENDING_SUPPLIER'), contract_no: 'PLACED-DEADLINE', item_no: 'ITEM-SCHEDULE', customer_po: 'PO-PLACED-DEADLINE' }
    mockReceiptWorkspace([draft, placed])
    mockWeeklySchedule([
      makeRow('WAIT-DEADLINE', 10, 4), makeRow('SOON-DEADLINE', 2, 5), makeRow('TODAY-DEADLINE', 0, 6),
      makeRow('LATE-DEADLINE', -1, 7), makeRow('ADD-DEADLINE', -1, 8, { order_type: '加单', match_status: 'REVIEW_REQUIRED' }),
      makeRow('DRAFT-DEADLINE', -1, 9), makeRow('PLACED-DEADLINE', -1, 10),
      makeRow('MARKED-DEADLINE', -1, 11, { manual_ordered: true }),
      makeRow('RAW-DEADLINE', -1, 12, { customer_due_date: '', source_customer_due_date: '9/1-10% 9/14-100%', date_review_required: true }),
      makeRow('SHIPPED-DEADLINE', -1, 13, { schedule_section: 'SHIPPED' }),
    ])
    const wrapper = mountView('weekly-check'); await flushPromises()
    const schedule = wrapper.get('table.weekly-schedule-table')
    await wrapper.get('[aria-label="全部排期"]').trigger('click')
    const row = (contract: string) => schedule.findAll('tbody tr').find(tr => tr.findAll('td')[2]?.text().includes(contract))!
    expect(row('WAIT-DEADLINE').text()).toContain('待下单')
    expect(row('WAIT-DEADLINE').text()).not.toContain('疑似漏单')
    const soon = row('SOON-DEADLINE').get('[data-label="核对结果"] span')
    expect(soon.text()).toMatch(/^剩 2 天 · 最迟 \d+ 月 \d+ 日$/)
    expect(soon.attributes('title')).toContain('即将到期 · 剩 2 天')
    expect(soon.attributes('title')).toContain('纸箱需到仓')
    expect(row('TODAY-DEADLINE').text()).toContain('今天下单 · 最迟')
    expect(row('LATE-DEADLINE').text()).toContain('超时 1 天 · 最迟')
    expect(row('ADD-DEADLINE').text()).toContain('超时 1 天 · 最迟')
    expect(row('ADD-DEADLINE').text()).toContain('加单')
    expect(row('DRAFT-DEADLINE').get('[data-label="核对结果"] span').attributes('title')).toContain('待确认下单')
    expect(row('PLACED-DEADLINE').text()).not.toContain('疑似漏单')
    expect(row('MARKED-DEADLINE').text()).not.toContain('疑似漏单')
    expect(row('RAW-DEADLINE').text()).toContain('交期待确认')
    const search = wrapper.get('[aria-label="顶部搜索"]')
    for (const query of ['即将到期', soon.text()]) {
      await search.setValue(query)
      expect(row('SOON-DEADLINE')).toBeDefined()
      expect(row('LATE-DEADLINE')).toBeUndefined()
    }
    await search.setValue('')
    expect(row('RAW-DEADLINE').text()).not.toContain('疑似漏单')
    routeState.query.tab = 'dashboard'; await flushPromises()
    const pending = wrapper.get('[aria-label="工作待办提醒"]')
    expect(wrapper.find('[data-testid="business-order-collaboration-panel"]').exists()).toBe(false)
    expect(pending.text()).not.toContain('WAIT-DEADLINE')
    routeState.query.tab = 'business-alerts'; await flushPromises()
    const board = wrapper.get('[data-testid="business-order-collaboration-panel"]')
    expect(board.text()).toContain('ADD-DEADLINE') // No import exception is required for a time reminder.
    expect(board.text()).toContain('DRAFT-DEADLINE')
    expect(board.text()).not.toContain('PLACED-DEADLINE')
    expect(board.text()).not.toContain('MARKED-DEADLINE')
    expect(board.text()).not.toContain('SHIPPED-DEADLINE')
    expect(board.text()).not.toContain('WAIT-DEADLINE')
    wrapper.unmount()
    masterGet.mockRestore()
  })

  it('recalculates across midnight without reimporting the document', async () => {
    vi.useFakeTimers({ toFake: ['Date', 'setInterval', 'clearInterval'] })
    vi.setSystemTime(new Date('2026-09-29T15:59:00Z')) // 23:59 in Asia/Shanghai.
    const masterGet = vi.spyOn(cartonMasterApi, 'get').mockResolvedValue(emptyMaster())
    mockReceiptWorkspace([])
    mockWeeklySchedule([pendingScheduleFixture('MIDNIGHT-DEADLINE', 4, { customer_due_date: '2026-10-09' })])
    const wrapper = mountView('weekly-check')
    try {
      await flushPromises()
      expect(wrapper.get('table.weekly-schedule-table').text()).toContain('今天下单 · 最迟')
      await vi.advanceTimersByTimeAsync(60_000); await flushPromises()
      expect(wrapper.get('table.weekly-schedule-table').text()).toContain('超时 1 天 · 最迟')
      expect(cartonApiMock.uploadWeeklySchedule).not.toHaveBeenCalled()
    } finally { wrapper.unmount(); masterGet.mockRestore(); vi.useRealTimers() }
  })

  it.each(['PENDING_WAREHOUSE', 'ACTIVE'] as const)('shows the split destination state and opens its records: %s', async (status) => {
    const order = orderFixture('CT-SPLIT-SCHEDULE', businessDateOffset(5), 'PENDING_SUPPLIER')
    const split: SplitRecord = { id: 'CS-SCHEDULE', factory_id: 'huaxing', order_id: order.id, order_no: order.order_no,
      item_no: order.item_no, customer_code: order.customer_code, status, revision: 1, reason: '客户拆单',
      created_at: '2026-09-28', created_by_name: '仓管', targets: [{ contract_no: 'SC-CHILD', customer_po: 'PO-SC-CHILD', product_quantity: '40',
        lines: [{ order_line_id: order.lines[0]!.id, target_line_id: 'CSL-CHILD', packaging_type: '外箱', paper_quality: 'A33',
          specification: '12*11*5', unit: '个', pending_quantity: '40', pending_remaining: '0', received_quantity: '40', stock: [] }] }] }
    mockReceiptWorkspace([{ ...order, split_records: [split] }])
    mockWeeklySchedule([pendingScheduleFixture('SC-CHILD', 4, { item_no: order.item_no, quantity: 40 })])
    const wrapper = mountView('weekly-check', { CartonOrderSplitDialog: true }); await flushPromises()
    if (status === 'ACTIVE') await wrapper.get('[aria-label="已下单 / 历史"]').trigger('click')
    expect(wrapper.get('table').text()).toContain(status === 'ACTIVE' ? '拆单已齐' : '拆单待仓库确认')
    const action = wrapper.get('[data-schedule-action="SC-CHILD ITEM-CT-SPLIT-SCHEDULE"]')
    expect(action.text()).toBe('查看拆单')
    await action.trigger('click')
    expect(wrapper.find('carton-order-split-dialog-stub').exists()).toBe(true)
    expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('split ledger conserves parent and child paper demand and receipts without changing procurement data', async () => {
    const order = splitLedgerFixture()
    mockReceiptWorkspace([order])
    const wrapper = mountView('orders')
    try {
      await flushPromises()
      const parent = wrapper.getComponent(CartonOrderLedgerRow).props('row')
      const child = wrapper.findAllComponents(CartonOrderLedgerRow)[1]!.props('row')
      expect(parent).toMatchObject({ quantity: 70, received: 45, remaining: 25, productQuantity: '70' })
      expect(child).toMatchObject({ identity: 'DESTINATION-ONLY', customerPo: 'CHILD-PO-ONLY', quantity: 30, received: 15, remaining: 15, productQuantity: '30' })
      expect(parent.quantity + child.quantity).toBe(100)
      expect(parent.received + child.received).toBe(60)
      expect(parent.remaining + child.remaining).toBe(40)
      expect(order.lines[0]).toMatchObject({ required_quantity: '100', received_quantity: '60', remaining_quantity: '40' })
      expect(order.product_order_quantity).toBe('100')
      expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    } finally { wrapper.unmount() }
  })

  it('legacy split rows expose conversion without increasing selection or pagination counts', async () => {
    const order = splitLedgerFixture()
    const target = order.split_records[0]!.targets[0]!
    order.split_records[0]!.targets.push({ ...target, customer_po: 'SECOND-CHILD-PO', product_quantity: '10',
      lines: [{ ...target.lines[0]!, target_line_id: 'CSL-LEDGER-SECOND', pending_quantity: '10', pending_remaining: '10', received_quantity: '0', stock: [] }] })
    mockReceiptWorkspace([order])
    const wrapper = mountView('orders', { CartonOrderSplitDialog: true })
    try {
      await flushPromises()
      const children = wrapper.findAll('[data-split-child]')
      expect(children).toHaveLength(2)
      expect(new Set(children.map(row => row.attributes('data-split-child'))).size).toBe(2)
      expect(wrapper.findAll('[data-order-no]')).toHaveLength(1)
      for (const child of children) {
        expect(child.attributes('data-source-order')).toBe(order.order_no)
        expect(child.find('input[type="checkbox"]').exists()).toBe(false)
        expect(child.findAll('button').map(button => button.text())).toEqual(['转为独立订单', '更多', '明细'])
      }
      await wrapper.findAll('[aria-label="全选当前订单结果"]')[0]!.setValue(true)
      expect(wrapper.get('[aria-label="批量已选范围"]').text()).toContain('已选 1')
      expect(wrapper.get('[aria-label="订单分页"]').text()).toContain('共 1 张')
      expect(wrapper.getComponent(CartonOrderLedgerRow).props('row')).toMatchObject({ quantity: 60, received: 45 })
      await children[0]!.findAll('button').find(button => button.text() === '更多')!.trigger('click')
      expect(children[0]!.find('[role="menu"]').exists()).toBe(true)
      expect(children[1]!.find('[role="menu"]').exists()).toBe(false)
      expect(wrapper.get('[data-order-no="SPLIT-LEDGER"]').find('[role="menu"]').exists()).toBe(false)
      await children[0]!.get('[role="menuitem"][aria-label="拆单 SPLIT-LEDGER"]').trigger('click')
      expect(wrapper.getComponent({ name: 'CartonOrderSplitDialog' }).props('order')).toMatchObject({ order_no: order.order_no, product_order_quantity: '100' })
    } finally { wrapper.unmount() }
  })

  it('split ledger opens the real original order from a child detail action', async () => {
    const order = splitLedgerFixture()
    mockReceiptWorkspace([order])
    const wrapper = mountView('orders')
    try {
      await flushPromises()
      await wrapper.get('[data-split-child]').get('[aria-label="查看 SPLIT-LEDGER 完整订单明细"]').trigger('click')
      await flushPromises()
      expect(wrapper.get('[data-testid="order-detail-overlay"]').text()).toContain(order.order_no)
      expect(wrapper.get('[data-testid="order-detail-overlay"]').text()).toContain(order.contract_no)
      const retained = wrapper.get('[aria-label="原合同保留数量"]')
      expect(retained.text()).toContain('70 个，已到 45 个，待到 25 个')
      expect(wrapper.get('[aria-label="拆单来源与去向"]').text().replace(/\s+/g, '')).toContain('30个，已到15个，待到15个')
      expect(wrapper.get('[data-testid="order-detail-overlay"]').text()).toContain('原采购单纸品（含拆出数量）')
      expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
      expect(cartonApiMock.submitOrderToSupplier).not.toHaveBeenCalled()
    } finally { wrapper.unmount() }
  })

  it('legacy child conversion does not open a combined original receipt', async () => {
    const order = splitLedgerFixture()
    mockReceiptWorkspace([order])
    const wrapper = mountView('orders', { CartonOrderSplitDialog: true })
    try {
      await flushPromises()
      const child = wrapper.get('[data-split-child]')
      expect(child.find('[aria-label="登记 SPLIT-LEDGER 收料"]').exists()).toBe(false)
      await child.findAll('button').find(button => button.text() === '转为独立订单')!.trigger('click')
      await flushPromises()
      expect(wrapper.getComponent({ name: 'CartonOrderSplitDialog' }).props('order')).toMatchObject({ order_no: order.order_no })
      expect(wrapper.find('[data-testid="receipt-entry-body"]').exists()).toBe(false)
      expect(cartonApiMock.createReceipt).not.toHaveBeenCalled()
    } finally { wrapper.unmount() }
  })

  it('split ledger pending plans preview without reducing original quantities or posting receipts', async () => {
    const order = splitLedgerFixture('PENDING_WAREHOUSE')
    mockReceiptWorkspace([order])
    const wrapper = mountView('orders')
    try {
      await flushPromises()
      expect(wrapper.getComponent(CartonOrderLedgerRow).props('row')).toMatchObject({ quantity: 100, received: 60, remaining: 40 })
      const child = wrapper.get('[data-split-child]')
      expect(child.text()).toContain('待仓库确认')
      expect(child.text()).toContain('预计归属 · 尚未扣原单')
      expect(child.text()).toContain('尚未计入到货')
      expect(child.text()).not.toContain('0/30')
      expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    } finally { wrapper.unmount() }
  })

  it('split ledger cancelled plans retain original quantities without active child rows', async () => {
    const order = splitLedgerFixture('CANCELLED')
    // Cancelled audit records keep historical allocation values; they must not count again.
    order.split_records[0]!.targets[0]!.lines[0]!.received_quantity = '5'
    mockReceiptWorkspace([order])
    const wrapper = mountView('orders')
    try {
      await flushPromises()
      expect(wrapper.getComponent(CartonOrderLedgerRow).props('row')).toMatchObject({ quantity: 100, received: 60, remaining: 40 })
      expect(wrapper.find('[data-split-child]').exists()).toBe(false)
      expect(wrapper.get('[data-order-no="SPLIT-LEDGER"]').text()).toContain('有已取消拆单记录')
      await wrapper.get('input[placeholder="搜索合同 / PO / 货号 / 单据..."]').setValue('DESTINATION-ONLY')
      await flushPromises()
      expect(wrapper.find('[data-order-no="SPLIT-LEDGER"]').exists()).toBe(false)
    } finally { wrapper.unmount() }
  })

  it('split ledger removes cancelled children and restores the parent on refresh', async () => {
    const order = splitLedgerFixture()
    mockReceiptWorkspace([order])
    const wrapper = mountView('orders')
    try {
      await flushPromises()
      expect(wrapper.getComponent(CartonOrderLedgerRow).props('row').quantity).toBe(70)
      expect(wrapper.findAll('[data-split-child]')).toHaveLength(1)
      cartonApiMock.listOrders.mockResolvedValue([{ ...order,
        split_records: order.split_records.map(plan => ({ ...plan, status: 'CANCELLED', revision: 2 })) }])
      await findButton(wrapper, '刷新').trigger('click'); await flushPromises()
      expect(wrapper.getComponent(CartonOrderLedgerRow).props('row')).toMatchObject({ quantity: 100, received: 60, remaining: 40 })
      expect(wrapper.find('[data-split-child]').exists()).toBe(false)
      expect(wrapper.get('[aria-label="订单分页"]').text()).toContain('共 1 张')
    } finally { wrapper.unmount() }
  })

  it.each(['DESTINATION-ONLY', 'CHILD-PO-ONLY'])('split ledger search keeps the authorized purchase family for child %s', async query => {
    mockReceiptWorkspace([splitLedgerFixture()])
    const wrapper = mountView('orders')
    try {
      await flushPromises()
      await wrapper.get('input[placeholder="搜索合同 / PO / 货号 / 单据..."]').setValue(query)
      await flushPromises()
      expect(wrapper.findAll('[data-order-no]')).toHaveLength(1)
      expect(wrapper.get('[data-order-no="SPLIT-LEDGER"]').text()).toContain('SC-SPLIT-LEDGER')
      expect(wrapper.findAll('[data-split-child]')).toHaveLength(1)
      expect(wrapper.get('[aria-label="订单分页"]').text()).toContain('共 1 张')
    } finally { wrapper.unmount() }
  })

  it('shows unified ITEM provenance, review rows and procurement status separately', async () => {
    mockReceiptWorkspace([])
    cartonApiMock.listImports.mockResolvedValue([{
      id: 'ITEM-BATCH', import_type: 'WEEKLY_SCHEDULE', status: 'REQUIRES_REVIEW',
      original_filename: '统一业务.xlsx', created_at: '2026-09-21',
      parse_summary: {
        engine: 'unified-item-header-mapping', row_count: 2, review_count: 1,
        field_mappings: [{ sheet: '水枪ITEM表', header_row: 3, fields: { contract_no: 'Contract No.', quantity: '數量' } }],
        rows: [
          { template: 'unified-item', source_sheet: '水枪ITEM表', source_row: 4, order_type: '正单',
            contract_no: '53148', item_no: '57520-3', customer_po: '00123', po_numbers: '00123',
            customer_name: 'BUZZ BEE', source_customer_name: 'COOP', quantity: 12624,
            customer_due_date: '2026-10-25', match_status: 'DATE_MISMATCH', procurement_state: 'ORDERED',
            source_inspection_window: '9/1-10% 9/14-100%', inspection_window: '', date_review_required: true,
            order_no: 'CT-TEST', suggestion: '请确认交期' },
          { template: 'unified-item', source_sheet: '水枪ITEM表', source_row: 5, order_type: '样板单',
            item_no: '57520-3', quantity: null, match_status: 'REVIEW_REQUIRED', suggestion: '样板单待确认' },
        ],
      },
    }])
    const wrapper = mountView('weekly-check')
    await flushPromises()
    expect(wrapper.text()).toContain('统一业务模板 · ITEM 表')
    expect(wrapper.text()).toContain('正单 1 行')
    expect(wrapper.text()).toContain('待人工确认 2 行')
    expect(wrapper.text()).toContain('交期差异')
    expect(wrapper.text()).toContain('已下单')
    expect(wrapper.text()).toContain('走货 2026-10-25')
    expect(wrapper.text()).toContain('9/1-10% 9/14-100%')
    expect(wrapper.text()).not.toContain('日期原文待确认')
    expect(wrapper.text()).toContain('水枪ITEM表 · 第 4 行')
    expect(wrapper.text()).toContain('COOP')
    expect(wrapper.text()).toContain('00123')
    expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    wrapper.unmount()
  })
  it('receives supplier-responsible replacements without asking for a payable price', async () => {
    const seed = orderFixture('CT-FREE-REPLACE', businessDateOffset(5), 'PARTIALLY_RECEIVED')
    const row = { ...seed, lines: [{ ...seed.lines[0]!, received_quantity: '90', remaining_quantity: '10',
      replenishment_options: [{ replenishment_issue_id: 'ISSUE-B01', document_no: 'CT-FREE-REPLACE-B01', responsibility: 'SUPPLIER', remaining_quantity: '10' }] }] }
    mockReceiptWorkspace([row])
    deliveryApiMock.warehouseReceive.mockRejectedValueOnce(new Error('测试停止提交'))
    const wrapper = mountView('receipts'); await flushPromises()
    await wrapper.get('button[aria-label="登记 CT-FREE-REPLACE 收料"]').trigger('click'); await flushPromises()
    await fillAllManualReceiptPapers(wrapper)
    expect(wrapper.text()).toContain('供应商责任 · 免费补货')
    expect(wrapper.find(`input[aria-label="MANUAL-${row.lines[0]!.id} 单价"]`).exists()).toBe(false)
    expect(wrapper.get<HTMLSelectElement>(`select[aria-label="MANUAL-${row.lines[0]!.id} 收料来源"]`).element.value).toBe('ISSUE-B01')
    await wrapper.get('input[aria-label="人工送货单号"]').setValue('FREE-DN')
    await wrapper.get('input[aria-label="仓库及仓位"]').setValue('A-01')
    await findButton(wrapper, '确认入库').trigger('click'); await flushPromises()
    expect(deliveryApiMock.warehouseReceive).toHaveBeenCalledWith(expect.objectContaining({ formal_lines: [expect.objectContaining({
      replenishment_issue_id: 'ISSUE-B01', received_quantity: 10, unit_price: undefined,
    })] }))
    wrapper.unmount()
  })

  it('requires a choice when normal stock and replacement stock are both outstanding', async () => {
    const seed = orderFixture('CT-MIX-REPLACE', businessDateOffset(5), 'PARTIALLY_RECEIVED')
    const row = { ...seed, lines: [{ ...seed.lines[0]!, received_quantity: '70', remaining_quantity: '30',
      replenishment_options: [{ replenishment_issue_id: 'ISSUE-B01', document_no: 'CT-MIX-REPLACE-B01', responsibility: 'SUPPLIER', remaining_quantity: '10' }] }] }
    mockReceiptWorkspace([row])
    const wrapper = mountView('receipts'); await flushPromises()
    await wrapper.get('button[aria-label="登记 CT-MIX-REPLACE 收料"]').trigger('click'); await flushPromises()
    await fillAllManualReceiptPapers(wrapper)
    expect(wrapper.find(`input[aria-label="MANUAL-${row.lines[0]!.id} 单价"]`).exists()).toBe(true)
    await wrapper.get(`select[aria-label="MANUAL-${row.lines[0]!.id} 收料来源"]`).setValue('ISSUE-B01')
    expect(wrapper.get<HTMLInputElement>(`input[aria-label="MANUAL-${row.lines[0]!.id} 送货数量"]`).element.value).toBe('10')
    expect(wrapper.text()).toContain('应付 0，不计月结')
    wrapper.unmount()
  })

  it('requires responsibility and posts replacement quantities against the selected physical stock', async () => {
    const row = orderFixture('CT-REPLACE', businessDateOffset(3), 'COMPLETED')
    mockReceiptWorkspace([row])
    cartonApiMock.listInventoryBalances.mockResolvedValue([{
      factory_id: 'huaxing', customer_code: 'DICKIE', customer_name: 'Dickie', contract_no: row.contract_no,
      item_no: row.item_no, order_line_id: row.lines[0]!.id, position_key: 'POS-REPLACE', location_id: 'LOC-A',
      packaging_type: '外箱', paper_quality: 'A33', specification: '12*11*5', unit: '个', balance: '100',
      latest_location: '默认仓／A-01', latest_movement_id: 'MV-1', latest_movement_at: '2026-09-16T10:00:00',
    }])
    cartonApiMock.replenishOrder.mockResolvedValue({ order: row, issue: { document_no: 'CT-REPLACE-B01' } })
    const wrapper = mountView('orders'); await flushPromises()
    await wrapper.get('[aria-label="更多 CT-REPLACE 订单操作"]').trigger('click')
    await wrapper.get('[aria-label="补单 CT-REPLACE"]').trigger('click'); await flushPromises()
    await wrapper.get('[aria-label="补单数量 POS-REPLACE"]').setValue('10')
    await wrapper.get('[aria-label="补单责任方"]').element.closest('form')!.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
    await flushPromises()
    expect(cartonApiMock.replenishOrder).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('请选择责任方')
    await wrapper.get('[aria-label="补单责任方"]').setValue('SUPPLIER')
    await wrapper.get('[aria-label="补单责任方"]').element.closest('form')!.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
    await flushPromises()
    expect(cartonApiMock.replenishOrder).toHaveBeenCalledWith('huaxing', expect.objectContaining({ order_no: 'CT-REPLACE', product_order_quantity: '100' }), 'SUPPLIER', '', [{ order_line_id: row.lines[0]!.id, location_id: 'LOC-A', quantity: 10 }])
    expect(wrapper.text()).toContain('CT-REPLACE-B01')
    expect(wrapper.find('[aria-label="补单责任方"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it('resolves a single exception without a mandatory note', async () => {
    mockReceiptWorkspace([])
    const row = { id: 'EX-ID', exception_no: 'EX-NOTE', factory_id: 'huaxing', source_type: 'WEEKLY_SCHEDULE', source_id: 'S', category: 'MISSING_ORDER', severity: 'MEDIUM', customer_name: 'Dickie', customer_code: 'DICKIE', contract_no: 'SC', item_no: 'ITEM', title: '待核对', description: '', owner_department: '纸箱仓', status: 'IN_PROGRESS', resolution_note: '', revision: 1, created_at: '2026-09-16T10:00:00', updated_at: '2026-09-16T10:00:00' }
    cartonApiMock.listExceptions.mockResolvedValue([row]); cartonApiMock.updateException.mockResolvedValue({ ...row, status: 'RESOLVED', revision: 2 })
    const wrapper = mountView('exceptions'); await flushPromises()
    await wrapper.findAll('button').find(button => button.text() === '标记已解决')!.trigger('click'); await flushPromises()
    expect(cartonApiMock.updateException).toHaveBeenCalledWith('huaxing', expect.objectContaining({ id: row.id }), 'RESOLVED', '')
    wrapper.unmount()
  })

  it('keeps historical stocktake differences visible in monthly records and requires a review conclusion', async () => {
    mockReceiptWorkspace([])
    const row = { id: 'COUNT-ID', exception_no: 'COUNT-REVIEW', factory_id: 'huaxing', source_type: 'STOCKTAKE', source_id: 'PD-1', category: 'STOCKTAKE_REVIEW', severity: 'HIGH', customer_name: 'Dickie', customer_code: 'DICKIE', contract_no: 'COUNT-C', item_no: 'ITEM', title: '盘点差异待复核', description: '历史盘点差异证据', owner_department: '纸箱仓', status: 'IN_PROGRESS', resolution_note: '', revision: 1, created_at: '2026-08-16T10:00:00', updated_at: '2026-08-16T10:00:00' }
    cartonApiMock.listExceptions.mockResolvedValue([row]); cartonApiMock.updateException.mockResolvedValue({ ...row, status: 'RESOLVED', revision: 2 })
    const wrapper = mountView('closing'); await flushPromises()
    await wrapper.get('[aria-label="月结查询月份"]').setValue('2026-08')
    expect(wrapper.text()).toContain('历史盘点差异证据')
    await wrapper.get('[aria-label="月结查询月份"]').setValue('2026-09')
    expect(wrapper.text()).not.toContain('历史盘点差异证据')
    routeState.query.tab = 'exceptions'; await flushPromises()
    const resolve = wrapper.findAll('button').find(button => button.text() === '标记已解决')!
    expect(resolve.attributes('disabled')).toBeDefined()
    await wrapper.get('[aria-label="COUNT-REVIEW 处理说明"]').setValue('主管核对凭证与实物，确认差异原因')
    expect(resolve.attributes('disabled')).toBeUndefined()
    await resolve.trigger('click'); await flushPromises()
    expect(cartonApiMock.updateException).toHaveBeenCalledWith('huaxing', expect.objectContaining({ id: row.id }), 'RESOLVED', '主管核对凭证与实物，确认差异原因')
    wrapper.unmount()
  })

  it('labels legacy and new delivery review exceptions as receipt work', async () => {
    mockReceiptWorkspace([])
    const base = {
      factory_id: 'huaxing', source_type: 'DELIVERY_NOTE', source_id: 'DELIVERY-1',
      severity: 'MEDIUM', customer_name: 'Dickie', customer_code: 'DICKIE',
      contract_no: 'SC', item_no: 'ITEM', description: '请核对纸品', owner_department: '纸箱仓管',
      status: 'OPEN', resolution_note: '', revision: 1,
      created_at: '2026-09-16T10:00:00', updated_at: '2026-09-16T10:00:00',
    }
    cartonApiMock.listExceptions.mockResolvedValue([
      { ...base, id: 'OLD-REVIEW', exception_no: 'EX-OLD-REVIEW', category: 'SCHEDULE_REVIEW_REQUIRED', title: '业务订单类型或字段待人工确认' },
      { ...base, id: 'NEW-REVIEW', exception_no: 'EX-NEW-REVIEW', category: 'RECEIPT_REVIEW_REQUIRED', title: '送货明细待人工确认' },
    ])
    const wrapper = mountView('exceptions'); await flushPromises()
    expect(wrapper.text()).toContain('收料待确认')
    expect(wrapper.text()).toContain('送货明细待人工确认')
    expect(wrapper.text()).not.toContain('业务订单类型或字段待人工确认')
    wrapper.unmount()
  })

  it.each([
    ['closing', 'success'], ['closing', 'failure'],
    ['exceptions', 'success'], ['exceptions', 'failure'],
  ] as const)('ignores a late %s operation %s after switching factories', async (tab, outcome) => {
    mockReceiptWorkspace([])
    const closing = { id: 'OLD-CLOSING', factory_id: 'huaxing', customer_code: 'DICKIE', customer_name: '旧厂区客户', period: '2026-08', currency: 'CNY', status: 'DRAFT', revision: 1, opening_quantity: '0', inbound_quantity: '1', outbound_quantity: '0', adjustment_quantity: '0', ending_quantity: '1', ending_amount: '1', pricing_issues: [] }
    const exception = { id: 'OLD-EX', exception_no: 'EX-OLD', factory_id: 'huaxing', source_type: 'WEEKLY_SCHEDULE', source_id: 'S', category: 'MISSING_ORDER', severity: 'MEDIUM', customer_name: '旧厂区客户', customer_code: 'DICKIE', contract_no: 'SC', item_no: 'ITEM', title: '旧厂区待核对', description: '', owner_department: '纸箱仓', status: 'OPEN', resolution_note: '', revision: 1, created_at: '', updated_at: '' }
    cartonApiMock.listClosings.mockResolvedValue(tab === 'closing' ? [closing] : [])
    cartonApiMock.listExceptions.mockResolvedValue(tab === 'exceptions' ? [exception] : [])
    let resolve!: (value: unknown) => void
    let reject!: (value: unknown) => void
    const operation = tab === 'closing' ? cartonApiMock.updateClosingStatus : cartonApiMock.updateException
    operation.mockReturnValue(new Promise((res, rej) => { resolve = res; reject = rej }))
    const wrapper = mountView(tab, { Teleport: true }); await flushPromises()
    await wrapper.findAll('button').find(button => button.text() === (tab === 'closing' ? '提交核对' : '开始处理'))!.trigger('click')
    expect(operation.mock.calls[0]?.[0]).toBe('huaxing')
    cartonApiMock.listClosings.mockResolvedValue([])
    cartonApiMock.listExceptions.mockResolvedValue([])
    routeState.query.factory = 'huadeng'; await flushPromises()
    if (outcome === 'failure') reject({ isAxiosError: true, response: { status: 409, data: { detail: '旧厂区记录版本已改变' } } })
    else resolve({ ...(tab === 'closing' ? closing : exception), status: tab === 'closing' ? 'PENDING' : 'IN_PROGRESS', revision: 2 })
    await flushPromises()
    expect(wrapper.text()).not.toContain('旧厂区')
    expect(wrapper.findComponent(CartonActionNotice).props('message')).toBe('')
    wrapper.unmount()
  })

  it('selects filtered exceptions while preserving hidden selections and submits all selected records', async () => {
    mockReceiptWorkspace([])
    const records = ['A', 'B'].map((id, index) => ({
      id, exception_no: `EX-${id}`, factory_id: 'huaxing', source_type: 'WEEKLY_SCHEDULE', source_id: id,
      category: index ? 'QUANTITY_MISMATCH' : 'MISSING_ORDER', severity: 'MEDIUM',
      customer_code: 'DICKIE', customer_name: 'Dickie', contract_no: id, item_no: id,
      title: `异常 ${id}`, description: '', owner_department: '纸箱仓', status: 'OPEN',
      resolution_note: '', revision: 1, created_at: '2026-09-10T10:00:00', updated_at: '2026-09-10T10:00:00',
    }))
    cartonApiMock.listExceptions.mockResolvedValue(records)
    cartonApiMock.bulkUpdateExceptions.mockResolvedValue(records.map(row => ({ ...row, status: 'IN_PROGRESS', revision: 2 })))
    const wrapper = mountView('exceptions'); await flushPromises()
    await wrapper.get('[aria-label="选择异常 EX-A"]').setValue(true)
    expect((wrapper.get('[aria-label="全选当前筛选异常"]').element as HTMLInputElement).indeterminate).toBe(true)
    await wrapper.get('[aria-label="异常类型筛选"]').setValue('数量差异')
    expect(wrapper.text()).toContain('其中 1 条不在当前筛选内')
    await wrapper.get('[aria-label="全选当前筛选异常"]').setValue(true)
    expect(wrapper.get('[aria-label="批量已选范围"]').text()).toContain('已选 2 条')
    await wrapper.findAll('button').find(b => b.text() === '批量开始处理')!.trigger('click')
    await flushPromises()
    expect(cartonApiMock.bulkUpdateExceptions).toHaveBeenCalledWith('huaxing', records, 'IN_PROGRESS', '')
    expect(wrapper.get('[aria-label="批量已选范围"]').text()).toContain('已选 0 条')
    wrapper.unmount()
  })

  it.each(['CONFIRMED', 'CANCELLED'] as const)('offers %s ordinary-order deletion in More with confirmation and disables it once receipt evidence exists', async (status) => {
    const row = { ...orderFixture('CT-HISTORY', businessDateOffset(3), status), can_delete: true, can_delete_history: false }
    mockReceiptWorkspace([row])
    cartonApiMock.deleteOrder.mockResolvedValue(undefined)
    const wrapper = mountView('orders'); await flushPromises()
    expect(wrapper.find('[aria-label="删除订单 CT-HISTORY"]').exists()).toBe(false)
    await wrapper.get('[aria-label="更多 CT-HISTORY 订单操作"]').trigger('click')
    await wrapper.get('[aria-label="删除订单 CT-HISTORY"]').trigger('click')
    await flushPromises()
    expect(cartonApiMock.deleteOrder).not.toHaveBeenCalled()
    const reason = document.querySelector('[aria-label="订单删除原因"]') as HTMLTextAreaElement | null
    // Reka renders a controlled dialog in the mounted wrapper.
    const input = wrapper.find('[aria-label="订单删除原因"]')
    expect(input.exists() || Boolean(reason)).toBe(true)
    cartonApiMock.listOrders.mockResolvedValue([{ ...row, can_delete: false }])
    if (input.exists()) {
      await input.setValue('重复导入需重新整理')
      await input.element.closest('form')!.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
    } else {
      reason!.value = '重复导入需重新整理'
      reason!.dispatchEvent(new Event('input', { bubbles: true }))
      reason!.closest('form')!.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
    }
    await flushPromises()
    expect(cartonApiMock.deleteOrder).toHaveBeenCalledWith('huaxing', expect.objectContaining({ order_no: row.order_no }), '重复导入需重新整理')
    await wrapper.get('[aria-label="更多 CT-HISTORY 订单操作"]').trigger('click')
    expect(wrapper.find('[aria-label="删除订单 CT-HISTORY"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it.each(['mixed', 'cancelled'] as const)('deletes a %s selection including cancelled orders only after confirmation and rejects blocked orders', async (selection) => {
    const rows = ['H-A', 'H-B'].map((id, index) => ({
      ...orderFixture(id, businessDateOffset(3), selection === 'cancelled' || index === 1 ? 'CANCELLED' : 'CONFIRMED'),
      can_delete: true,
    }))
    const ordinary = orderFixture('NORMAL', businessDateOffset(3))
    mockReceiptWorkspace([...rows, ordinary])
    const wrapper = mountView('orders'); await flushPromises()
    await wrapper.get('[aria-label="选择订单 H-A"]').setValue(true)
    await wrapper.get('[aria-label="选择订单 NORMAL"]').setValue(true)
    const deleteButton = findButton(wrapper, '批量删除订单')
    expect(deleteButton.attributes('disabled')).toBeDefined()
    expect(deleteButton.attributes('title')).toContain('已发布订单须先取消并由供应商确认收到停止通知')
    expect(wrapper.get('[aria-label="所选订单批量操作"]').text()).not.toContain('停止通知')
    await wrapper.get('[aria-label="选择订单 NORMAL"]').setValue(false)
    if (selection === 'cancelled') {
      await wrapper.get('[aria-label="订单状态筛选"]').setValue('CANCELLED')
      expect(wrapper.get('[aria-label="已取消订单删除说明"]').text()).toContain('须完成供应商停止通知回执后才可删除')
      expect(wrapper.get('[aria-label="已取消订单删除说明"]').text()).toContain('历史保留')
    }
    await wrapper.get('[aria-label="选择订单 H-B"]').setValue(true)
    expect(findButton(wrapper, '批量删除订单').attributes('disabled')).toBeUndefined()
    await findButton(wrapper, '批量删除订单').trigger('click'); await flushPromises()
    expect(cartonApiMock.bulkDeleteOrders).not.toHaveBeenCalled()
    const reason = wrapper.get('[aria-label="订单删除原因"]')
    await reason.setValue('历史导入整批重复')
    cartonApiMock.bulkDeleteOrders.mockImplementation(async () => {
      cartonApiMock.listOrders.mockResolvedValue([ordinary])
    })
    await reason.element.closest('form')!.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
    await flushPromises()
    expect(cartonApiMock.bulkDeleteOrders).toHaveBeenCalledExactlyOnceWith('huaxing', rows, '历史导入整批重复')
    expect(wrapper.find('[aria-label="所选订单批量操作"]').exists()).toBe(false)
    expect(wrapper.find('[aria-label="选择订单 H-A"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it.each(['single', 'bulk'])('supersedes an in-flight refresh after %s history deletion and ignores its late response', async (mode) => {
    const row = { ...orderFixture('H-STALE', businessDateOffset(3), 'CANCELLED'), can_delete: true }
    mockReceiptWorkspace([row])
    const wrapper = mountView('orders'); await flushPromises()
    let releaseOld!: (rows: typeof row[]) => void
    const oldResponse = new Promise<typeof row[]>(resolve => { releaseOld = resolve })
    cartonApiMock.listOrders.mockReturnValueOnce(oldResponse)
    await findButton(wrapper, '刷新').trigger('click'); await flushPromises()
    await findButton(wrapper, '刷新').trigger('click'); await flushPromises()
    expect(cartonApiMock.listOrders).toHaveBeenCalledTimes(2) // Ordinary refreshes still coalesce.
    if (mode === 'single') {
      await wrapper.get('[aria-label="更多 H-STALE 订单操作"]').trigger('click')
      await wrapper.get('[aria-label="删除订单 H-STALE"]').trigger('click')
    } else {
      await wrapper.get('[aria-label="选择订单 H-STALE"]').setValue(true)
      await findButton(wrapper, '批量删除订单').trigger('click')
    }
    await flushPromises()
    const deleted = async () => { cartonApiMock.listOrders.mockResolvedValue([]) }
    cartonApiMock.deleteOrder.mockImplementation(deleted)
    cartonApiMock.bulkDeleteOrders.mockImplementation(deleted)
    await wrapper.get('[aria-label="订单删除原因"]').element.closest('form')!.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
    await flushPromises()
    expect(cartonApiMock.listOrders).toHaveBeenCalledTimes(3)
    expect(wrapper.text()).toContain('1 张订单已删除')
    expect(wrapper.find('[aria-label="选择订单 H-STALE"]').exists()).toBe(false)
    releaseOld([row]); await flushPromises()
    expect(wrapper.find('[aria-label="选择订单 H-STALE"]').exists()).toBe(false)
    expect(wrapper.text()).toContain('1 张订单已删除')
    expect(wrapper.find('[aria-label="所选订单批量操作"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it.each(['WEEKLY_SCHEDULE', 'INSPECTION_SCHEDULE'])('supersedes an in-flight refresh after %s undo without reviving results or exceptions', async (kind) => {
    mockReceiptWorkspace([])
    const batch = { id: 'B-STALE', factory_id: 'huaxing', import_type: kind, status: 'REQUIRES_REVIEW', original_filename: '旧响应排期.xlsx',
      schedule_withdraw: kind === 'WEEKLY_SCHEDULE' ? { source_kind: 'UPLOADED', row_count: 1, effective_rows: 1, represented_sources: 1,
        later_generated: false, blockers: [], automatic_exceptions: 1 } : null,
      created_at: '2026-09-17T10:00:00', imported_by_name: '业务员', parse_summary: { row_count: 1, rows: [{
        source_sheet: '排期', source_row: 2, reference: 'SC-STALE-RESULT', contract_no: 'SC-STALE-RESULT',
        customer_name: 'Dickie', item_no: 'ITEM-STALE', product_name: '旧排期产品', quantity: 120,
        match_status: 'MISSING_ORDER', reminder_status: 'MISSING_ORDER', suggestion: '请复核旧结果',
      }] } }
    const exception = { id: 'EX-ID-STALE', exception_no: 'EX-STALE', factory_id: 'huaxing', source_type: kind,
      source_id: batch.id, category: 'MISSING_ORDER', severity: 'MEDIUM', customer_name: 'Dickie', customer_code: 'DICKIE',
      contract_no: 'SC-STALE-RESULT', item_no: 'ITEM-STALE', title: '旧排期待办', description: '', owner_department: '纸箱仓',
      status: 'OPEN', resolution_note: '', revision: 1, created_at: batch.created_at, updated_at: batch.created_at }
    cartonApiMock.listExceptions.mockResolvedValue([exception])
    cartonApiMock.listImports.mockImplementation(async (_factory: string, type: string) => type === kind ? [batch] : [])
    const wrapper = mountView('weekly-check'); await flushPromises()
    if (kind === 'INSPECTION_SCHEDULE') {
      await findButton(wrapper, '下周查货提醒').trigger('click'); await flushPromises()
    }
    if (kind === 'WEEKLY_SCHEDULE') {
      expect(wrapper.find('[data-testid="carton-schedule-summary"]').exists()).toBe(true)
      await findButton(wrapper, '核对历史').trigger('click'); await flushPromises()
    } else {
      expect(wrapper.text()).toContain('SC-STALE-RESULT')
    }
    let releaseOld!: (page: { items: typeof batch[]; total: number }) => void
    const oldResponse = new Promise<{ items: typeof batch[]; total: number }>(resolve => { releaseOld = resolve })
    cartonApiMock.listImportsPage.mockReturnValueOnce(oldResponse)
    const pageReads = cartonApiMock.listImportsPage.mock.calls.length
    await findButton(wrapper, '刷新').trigger('click'); await flushPromises()
    expect(cartonApiMock.listImportsPage).toHaveBeenCalledTimes(pageReads + 1)
    expect(cartonApiMock.listImportsPage).toHaveBeenLastCalledWith('huaxing', expect.objectContaining({ types: expect.arrayContaining([kind]) }))
    if (kind === 'INSPECTION_SCHEDULE') {
      await findButton(wrapper, '核对历史').trigger('click'); await flushPromises()
    }
    if (kind === 'WEEKLY_SCHEDULE') {
      cartonApiMock.previewScheduleWithdrawal.mockResolvedValue({ ...batch.schedule_withdraw, filename: batch.original_filename,
        unique_count: 1, resurfaced_count: 0, replacement_count: 0, net_difference: -1, preview_fingerprint: 'checked' })
      await findButton(wrapper, '预演退回').trigger('click'); await flushPromises()
      await wrapper.get('#schedule-withdraw-confirmation textarea').setValue('确认撤回错误排期')
      await wrapper.get('#schedule-withdraw-confirmation input[type=checkbox]').setValue(true)
    } else {
      await wrapper.get('[aria-label="撤销本次导入 旧响应排期.xlsx"]').trigger('click'); await flushPromises()
    }
    cartonApiMock.undoScheduleImport.mockImplementation(async () => {
      const updated = { ...batch, status: 'REJECTED' }
      cartonApiMock.listExceptions.mockResolvedValue([])
      cartonApiMock.listImports.mockImplementation(async (_factory: string, type: string) => type === kind ? [updated] : [])
      return updated
    })
    const readsBeforeUndo = cartonApiMock.listImportsPage.mock.calls.length
    const form = kind === 'WEEKLY_SCHEDULE' ? wrapper.get('#schedule-withdraw-confirmation').element :
      wrapper.get('[aria-label="导入批次撤销原因"]').element.closest('form')!
    form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
    await flushPromises()
    expect(cartonApiMock.listImportsPage.mock.calls.length).toBeGreaterThan(readsBeforeUndo)
    releaseOld({ items: [batch], total: 1 }); await flushPromises()
    expect(wrapper.text()).toContain('已整批撤销 旧响应排期.xlsx 的核对结果和异常工作项')
    expect(wrapper.text()).not.toContain('SC-STALE-RESULT')
    expect(wrapper.find('[aria-label="撤销本次导入 旧响应排期.xlsx"]').exists()).toBe(false)
    expect(wrapper.findAll('button').some(button => button.text() === '查看结果')).toBe(false)
    await findButton(wrapper, '异常处理').trigger('click'); await flushPromises()
    expect(wrapper.text()).not.toContain('旧排期待办')
    expect(wrapper.find('[aria-label="选择异常 EX-STALE"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it('retains selection after the server blocks an atomic history deletion', async () => {
    const row = { ...orderFixture('H-BLOCKED', businessDateOffset(3), 'PENDING_SUPPLIER'), can_delete: true }
    mockReceiptWorkspace([row])
    cartonApiMock.bulkDeleteOrders.mockRejectedValue(new Error('已有收料记录'))
    const wrapper = mountView('orders'); await flushPromises()
    await wrapper.get('[aria-label="选择订单 H-BLOCKED"]').setValue(true)
    await findButton(wrapper, '批量删除订单').trigger('click'); await flushPromises()
    await wrapper.get('[aria-label="订单删除原因"]').element.closest('form')!.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
    await flushPromises()
    expect(wrapper.text()).toContain('订单未删除')
    expect(wrapper.get('[aria-label="批量已选范围"]').text()).toContain('已选 1 张')
    expect(wrapper.find('[aria-label="订单删除原因"]').exists()).toBe(true)
    wrapper.unmount()
  })

  it.each(['WEEKLY_SCHEDULE', 'INSPECTION_SCHEDULE'])('confirms whole %s undo once and shows the retained inactive batch', async (kind) => {
    mockReceiptWorkspace([])
    const batch = { id: 'B-UNDO', factory_id: 'huaxing', import_type: kind, status: 'REQUIRES_REVIEW', original_filename: '待撤销排期.xlsx',
      schedule_withdraw: kind === 'WEEKLY_SCHEDULE' ? { source_kind: 'UPLOADED', row_count: 2, effective_rows: 1, represented_sources: 2,
        later_generated: false, blockers: [], automatic_exceptions: 1 } : null,
      created_at: '2026-09-17T10:00:00', imported_by_name: '业务员', parse_summary: { row_count: 2, rows: [] } }
    cartonApiMock.listImports.mockImplementation(async (_factory: string, type: string) => type === kind ? [batch] : [])
    const wrapper = mountView('weekly-check'); await flushPromises()
    if (kind === 'INSPECTION_SCHEDULE') {
      await findButton(wrapper, '下周查货提醒').trigger('click'); await flushPromises()
    }
    await findButton(wrapper, '核对历史').trigger('click'); await flushPromises()
    if (kind === 'WEEKLY_SCHEDULE') {
      cartonApiMock.previewScheduleWithdrawal.mockResolvedValue({ ...batch.schedule_withdraw, filename: batch.original_filename,
        unique_count: 1, resurfaced_count: 0, replacement_count: 0, net_difference: -1, preview_fingerprint: 'checked' })
      await findButton(wrapper, '预演退回').trigger('click'); await flushPromises()
      expect(wrapper.text()).toContain('本次退回会移除 1 条独有有效行')
      expect((findButton(wrapper, '确认退回').element as HTMLButtonElement).disabled).toBe(true)
      await wrapper.get('#schedule-withdraw-confirmation input[type=checkbox]').setValue(true)
    } else {
      await wrapper.get('[aria-label="撤销本次导入 待撤销排期.xlsx"]').trigger('click'); await flushPromises()
      expect(wrapper.text()).toContain('不支持单条删除')
    }
    expect(cartonApiMock.undoScheduleImport).not.toHaveBeenCalled()
    const reason = wrapper.get(kind === 'WEEKLY_SCHEDULE' ? '#schedule-withdraw-confirmation textarea' : '[aria-label="导入批次撤销原因"]')
    await reason.setValue('本次文件上传错误')
    cartonApiMock.undoScheduleImport.mockImplementation(async () => {
      const updated = { ...batch, status: 'REJECTED' }
      cartonApiMock.listImports.mockImplementation(async (_factory: string, type: string) => type === kind ? [updated] : [])
      return updated
    })
    await reason.element.closest('form')!.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
    await flushPromises()
    if (kind === 'WEEKLY_SCHEDULE') {
      expect(cartonApiMock.undoScheduleImport).toHaveBeenCalledExactlyOnceWith('huaxing', batch.id, '本次文件上传错误',
        expect.objectContaining({ confirmed: true, preview_fingerprint: 'checked', request_id: expect.any(String) }))
    } else {
      expect(cartonApiMock.undoScheduleImport).toHaveBeenCalledExactlyOnceWith('huaxing', batch.id, '本次文件上传错误')
    }
    expect(wrapper.text()).toContain('已整批撤销')
    expect(wrapper.find('[aria-label="撤销本次导入 待撤销排期.xlsx"]').exists()).toBe(false)
    expect(wrapper.findAll('button').some(button => button.text() === '查看结果')).toBe(false)
    wrapper.unmount()
  })

  it('filters schedule history by the factory customer code and supports unbound batches', async () => {
    const weeklyBatch = mockWeeklySchedule([pendingScheduleFixture('SC-HISTORY-BOUND')])
    const bound = { ...weeklyBatch, original_filename: '客户有编号.xlsx', detail_loaded: false,
      parse_summary: { row_count: 1, schedule_customer: { customer_code: 'BIZ-42', customer_name: '展示用客户名' } } }
    const unbound = { ...bound, id: 'CIB-UNBOUND', original_filename: '未绑定排期.xlsx', parse_summary: { row_count: 1 } }
    const archived = { ...bound, id: 'CIB-ARCHIVED', original_filename: '旧客户排期.xlsx',
      parse_summary: { row_count: 1, schedule_customer: { customer_code: 'ARCHIVED', customer_name: '旧客户' } } }
    cartonApiMock.listCustomers.mockResolvedValue([{ id: 'customer-42', factory_id: 'huaxing', customer_code: 'BIZ-42', customer_name: '展示用客户名', status: 'ACTIVE' }])
    cartonApiMock.listImports.mockImplementation(async (_factory: string, kind: string) => kind === 'WEEKLY_SCHEDULE' ? [bound, unbound, archived] : [])
    cartonApiMock.importCustomerOptions.mockResolvedValue([{ code: 'ARCHIVED', label: '旧客户' }])
    cartonApiMock.importDetail.mockResolvedValue(weeklyBatch)
    const view = mountView('weekly-check')
    try {
      await flushPromises()
      expect(view.text()).toContain('默认展示本厂最近一次导入的单个客户批次')
      expect(cartonApiMock.listExceptions).not.toHaveBeenCalled()
      expect(cartonApiMock.synchronizeBusinessCustomers).not.toHaveBeenCalled()
      await findButton(view, '核对历史').trigger('click'); await flushPromises()
      const field = view.get('[aria-label="核对历史客户"]')
      expect(field.text()).toContain('展示用客户名')
      expect(field.text()).toContain('旧客户（历史客户）')
      await field.setValue('ARCHIVED'); await flushPromises()
      expect(view.get('[aria-label="核对历史批次"]').text()).toContain('旧客户排期.xlsx')
      await field.setValue('BIZ-42'); await flushPromises()
      expect(cartonApiMock.listImportsPage).toHaveBeenLastCalledWith('huaxing', expect.objectContaining({ customer: 'BIZ-42' }))
      expect(view.get('[aria-label="核对历史批次"]').text()).toContain('客户有编号.xlsx')
      expect(view.get('[aria-label="核对历史批次"]').text()).not.toContain('未绑定排期.xlsx')
      await field.setValue('__UNBOUND__'); await flushPromises()
      expect(view.get('[aria-label="核对历史批次"]').text()).toContain('未绑定排期.xlsx')
    } finally { view.unmount() }
  })

  it('opens the schedule history page with type, status filters and restores a batch result', async () => {
    mockReceiptWorkspace([])
    const weeklyBatch = mockWeeklySchedule([pendingScheduleFixture('SC-HISTORY-W')])
    const weeklySummary = { ...weeklyBatch, detail_loaded: false, original_filename: '周排期.xlsx', created_at: '2026-09-17T10:00:00', imported_by_name: '业务员甲',
      parse_summary: { row_count: 3, review_count: 4, schedule_customer: { customer_code: 'DICKIE', customer_name: 'Dickie' }, schedule_coverage: { as_of_date: '2026-09-15' } } }
    const inspectionBatch = { ...weeklyBatch, id: 'B-HIST-INSPECTION', import_type: 'INSPECTION_SCHEDULE', original_filename: '查货.xlsx',
      created_at: '2026-09-10T09:00:00', status: 'REJECTED', parse_summary: { row_count: 2, issue_count: 1, advance_days: 3 } }
    cartonApiMock.listImports.mockImplementation(async (_factory: string, type: string) => type === 'WEEKLY_SCHEDULE' ? [weeklySummary] : [inspectionBatch])
    cartonApiMock.importDetail.mockResolvedValue(weeklyBatch)
    const w = mountView('weekly-check'); await flushPromises()
    try {
      await findButton(w, '核对历史').trigger('click'); await flushPromises()
      const list = () => w.get('[aria-label="核对历史批次"]')
      expect(w.get('h1 + span').text()).toBe('正式台账')
      expect(w.text()).not.toContain('核对历史读取失败')
      expect(w.get('[data-testid="latest-schedule-hint"]').text()).toContain('本厂最近一次排期导入')
      expect(w.get('[data-testid="latest-schedule-hint"]').text()).toContain('Dickie')
      expect(list().text()).toContain('周排期.xlsx')
      expect(list().text()).toContain('业务员甲')
      expect(list().text()).toContain('待人工确认 4')
      expect(list().text()).toContain('排期版本 2026-09-15')
      expect(list().text()).toContain('查货.xlsx')
      expect(list().text()).toContain('已整批撤销')

      await w.get('[aria-label="核对历史类型"]').setValue('WEEKLY_SCHEDULE'); await flushPromises()
      expect(list().text()).toContain('周排期.xlsx')
      expect(list().text()).not.toContain('查货.xlsx')
      await w.get('[aria-label="核对历史类型"]').setValue('ALL')
      await w.get('[aria-label="核对历史状态"]').setValue('REJECTED'); await flushPromises()
      expect(list().text()).toContain('查货.xlsx')
      expect(list().text()).not.toContain('周排期.xlsx')
      await w.get('[aria-label="核对历史状态"]').setValue('ALL'); await flushPromises()

      await findButton(w, '查看结果').trigger('click'); await flushPromises()
      expect(w.find('[aria-label="核对历史批次"]').exists()).toBe(false)
      expect(w.get('[aria-label="业务排期明细"]').text()).toContain('SC-HISTORY-W')
      expect(cartonApiMock.importDetail).toHaveBeenCalledWith('huaxing', weeklyBatch.id)
    } finally { w.unmount() }
  })

  it('protects history on a real read failure, reconnects on retry and handles filter errors within history', async () => {
    mockReceiptWorkspace([])
    mockWeeklySchedule([pendingScheduleFixture('SC-HISTORY-RETRY')])
    const w = mountView('weekly-check'); await flushPromises()
    try {
      cartonApiMock.listImportsPage.mockRejectedValueOnce(new Error('排期服务暂不可用'))
      await findButton(w, '核对历史').trigger('click'); await flushPromises()
      expect(w.get('h1 + span').text()).toBe('未连接 · 只读预览')
      expect(w.text()).toContain('核对历史读取失败：排期服务暂不可用')

      await findButton(w, '重试').trigger('click'); await flushPromises()
      expect(w.get('h1 + span').text()).toBe('正式台账')
      expect(w.text()).not.toContain('核对历史读取失败')
      expect(w.get('[aria-label="核对历史批次"]').text()).toContain('业务排期.xlsx')

      cartonApiMock.listImportsPage.mockRejectedValueOnce(new Error('筛选读取失败'))
      await w.get('[aria-label="核对历史状态"]').setValue('ACTIVE'); await flushPromises()
      expect(w.get('[aria-label="核对历史批次"] [role="alert"]').text()).toBe('筛选读取失败')
      expect(w.get('h1 + span').text()).toBe('正式台账')
    } finally { w.unmount() }
  })

  it('shows and filters new additions only in the latest effective customer batch until issue or a current manual mark', async () => {
    const rows = [
      'UNPLACED', 'DRAFT', 'CONFIRMED', 'ISSUED', 'DONE', 'MARKED', 'MARK-REVIEW', 'SPLIT-ACTIVE', 'SPLIT-PENDING',
    ].map((name, i) => pendingScheduleFixture(`SC-NEW-${name}`, i + 4, { schedule_change: 'NEW', manual_ordered: name.startsWith('MARK') }))
    const findRow = (name: string) => rows.find(row => row.contract_no === `SC-NEW-${name}`)!
    const orderFor = (name: string, status: string) => ({ ...orderFixture(name, businessDateOffset(10), status),
      contract_no: findRow(name).contract_no!, item_no: findRow(name).item_no!, customer_po: findRow(name).customer_po! })
    const splitFor = (name: string, state: SplitRecord['status']) => {
      const order = splitLedgerFixture(state)
      const row = findRow(name)
      order.id = `ID-${name}`
      order.order_no = name
      order.item_no = row.item_no!
      const plan = order.split_records[0]!
      Object.assign(plan, { id: `PLAN-${name}`, order_id: order.id, order_no: order.order_no, item_no: row.item_no })
      Object.assign(plan.targets[0]!, { contract_no: row.contract_no, customer_po: row.customer_po })
      return order
    }
    const pending = orderFor('CONFIRMED', 'CONFIRMED')
    mockReceiptWorkspace([orderFor('DRAFT', 'DRAFT'), pending, orderFor('ISSUED', 'PENDING_SUPPLIER'), orderFor('DONE', 'COMPLETED'),
      splitFor('SPLIT-ACTIVE', 'ACTIVE'), splitFor('SPLIT-PENDING', 'PENDING_WAREHOUSE')])
    const batch = mockWeeklySchedule(rows)
    const old = { ...batch, id: 'OLDER-NEW', original_filename: '旧排期.xlsx', parse_summary: {
      ...batch.parse_summary, rows: [pendingScheduleFixture('SC-HISTORICAL-NEW', 4, { schedule_change: 'NEW' })], row_count: 1,
    } }
    const rejected = { ...batch, id: 'REJECTED-NEW', status: 'REJECTED', original_filename: '撤销的排期.xlsx' }
    cartonApiMock.listImports.mockImplementation(async (_factory: string, kind: string) => kind === 'WEEKLY_SCHEDULE'
      ? [rejected, batch, { ...old, detail_loaded: false }] : [])
    let resolveOld!: (batch: CartonImportBatchResponse) => void
    cartonApiMock.importDetail.mockReturnValue(new Promise(resolve => { resolveOld = resolve }))
    cartonApiMock.listScheduleOrderMarks.mockResolvedValue(Object.fromEntries(['MARKED', 'MARK-REVIEW'].map(name => {
      const row = findRow(name)
      return [row.schedule_identity, { marked: true, actor: '', updated_at: '', demand_snapshot: scheduleDemandSnapshot(
        name === 'MARK-REVIEW' ? { ...row, quantity: Number(row.quantity) - 1 } : row,
      ) }]
    })))
    const w = mountView('weekly-check'); await flushPromises()
    const table = () => w.get('[aria-label="业务排期明细"]')
    const badge = (name: string) => table().get(`tr:has(input[aria-label="选择排期 ${name} ITEM-SCHEDULE"]) [data-label="排期区 变化"]`)
    try {
      await w.get('[aria-label="全部排期"]').trigger('click'); await flushPromises()
      for (const name of ['UNPLACED', 'DRAFT', 'CONFIRMED', 'MARK-REVIEW', 'SPLIT-PENDING']) expect(badge(`SC-NEW-${name}`).text(), name).toContain('新加单')
      for (const name of ['ISSUED', 'DONE', 'MARKED', 'SPLIT-ACTIVE']) expect(badge(`SC-NEW-${name}`).text(), name).not.toContain('新加单')
      await w.get('[aria-label="排期变化筛选"]').setValue('NEW')
      expect(table().findAll('tbody input[aria-label^="选择排期"]')).toHaveLength(5)

      pending.status = 'PENDING_SUPPLIER'
      await findButton(w, '刷新').trigger('click'); await flushPromises()
      expect(table().text()).not.toContain('SC-NEW-CONFIRMED')
      expect(table().findAll('tbody input[aria-label^="选择排期"]')).toHaveLength(4)
      await w.get('[aria-label="排期变化筛选"]').setValue('ALL')
      expect(badge('SC-NEW-CONFIRMED').text()).not.toContain('新加单')

      await findButton(w, '核对历史').trigger('click'); await flushPromises()
      const oldResult = w.get('[aria-label="核对历史批次"]').findAll('button').find(button => button.text() === '查看结果'
        && button.element.parentElement?.parentElement?.textContent?.includes('旧排期.xlsx'))
      await oldResult!.trigger('click'); await flushPromises()
      resolveOld(old); await flushPromises()
      await w.get('[aria-label="全部排期"]').trigger('click')
      expect(badge('SC-HISTORICAL-NEW').text()).not.toContain('新加单')
      await w.get('[aria-label="排期变化筛选"]').setValue('NEW')
      expect(table().text()).not.toContain('SC-HISTORICAL-NEW')
      expect(batch.parse_summary.rows?.[0]?.schedule_change).toBe('NEW')
      expect(old.parse_summary.rows[0]?.schedule_change).toBe('NEW')
    } finally { w.unmount() }
  })

  it('hides deletion and undo controls without their scoped permissions', async () => {
    mockReceiptWorkspace([{ ...orderFixture('H-NO-PERM', businessDateOffset(3)), can_delete: true }])
    authStoreMock.can.mockImplementation(((permission: string) => !['carton_procurement:order_write', 'carton_procurement:import'].includes(permission)) as () => boolean)
    cartonApiMock.listImports.mockResolvedValue([{ id: 'B', status: 'REQUIRES_REVIEW', import_type: 'WEEKLY_SCHEDULE', original_filename: 'read-only.xlsx', created_at: '', parse_summary: { rows: [] } }])
    const orders = mountView('orders'); await flushPromises()
    expect(orders.text()).not.toContain('批量删除订单')
    orders.unmount()
    const weekly = mountView('weekly-check'); await flushPromises()
    await findButton(weekly, '核对历史').trigger('click'); await flushPromises()
    expect(weekly.find('[aria-label="撤销本次导入 read-only.xlsx"]').exists()).toBe(false)
    weekly.unmount()
  })

  it.each(['single', 'bulk'])('allows warehouse %s deletion with confirmation and a reason without supervisor adjustment permission', async mode => {
    const row = { ...orderFixture('ORD-OPERATOR', businessDateOffset(3)), can_delete: true }
    mockReceiptWorkspace([row])
    authStoreMock.can.mockImplementation(((permission: string) => permission !== 'carton_procurement:order_adjust') as () => boolean)
    const wrapper = mountView('orders'); await flushPromises()
    await wrapper.get('[aria-label="更多 ORD-OPERATOR 订单操作"]').trigger('click')
    expect(wrapper.get('[aria-label="删除订单 ORD-OPERATOR"]').attributes('disabled')).toBeUndefined()
    if (mode === 'single') await wrapper.get('[aria-label="删除订单 ORD-OPERATOR"]').trigger('click')
    else {
      await wrapper.get('[aria-label="选择订单 ORD-OPERATOR"]').setValue(true)
      await findButton(wrapper, '批量删除订单').trigger('click')
    }
    await flushPromises()
    expect(cartonApiMock.deleteOrder).not.toHaveBeenCalled()
    expect(cartonApiMock.bulkDeleteOrders).not.toHaveBeenCalled()
    await wrapper.get('[aria-label="订单删除原因"]').setValue('仓管清理重复订单')
    await wrapper.get('[aria-label="订单删除原因"]').element.closest('form')!.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
    await flushPromises()
    if (mode === 'single') expect(cartonApiMock.deleteOrder).toHaveBeenCalledWith('huaxing', row, '仓管清理重复订单')
    else expect(cartonApiMock.bulkDeleteOrders).toHaveBeenCalledWith('huaxing', [row], '仓管清理重复订单')
    wrapper.unmount()
  })

  it('blocks warehouse single and batch deletion outside customer responsibility', async () => {
    const own = { ...orderFixture('ORD-OWN', businessDateOffset(3)), can_delete: true }
    const other = { ...orderFixture('ORD-OTHER', businessDateOffset(3)), customer_code: 'OTHER', can_delete: true }
    mockReceiptWorkspace([own, other])
    authStoreMock.can.mockImplementation(((permission: string) => permission !== 'carton_procurement:order_adjust') as () => boolean)
    vi.mocked(cartonCustomerResponsibilitiesApi.get).mockResolvedValue({
      can_manage: false, unrestricted: false, own_customer_codes: ['DICKIE'], blocked_customer_codes: ['OTHER'], users: [], customers: [],
    })
    const wrapper = mountView('orders'); await flushPromises()
    await wrapper.get('[aria-label="查看客户范围"]').setValue('ALL'); await flushPromises()
    await wrapper.get('[aria-label="更多 ORD-OTHER 订单操作"]').trigger('click')
    expect(wrapper.find('[aria-label="删除订单 ORD-OTHER"]').exists()).toBe(false)
    await wrapper.get('[aria-label="选择订单 ORD-OWN"]').setValue(true)
    expect(findButton(wrapper, '批量删除订单').attributes('disabled')).toBeUndefined()
    await wrapper.get('[aria-label="选择订单 ORD-OTHER"]').setValue(true)
    expect(findButton(wrapper, '批量删除订单').attributes('disabled')).toBeDefined()
    expect(cartonApiMock.deleteOrder).not.toHaveBeenCalled()
    expect(cartonApiMock.bulkDeleteOrders).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it.each(['order_only', 'inventory_only', 'foreign_inventory', 'other_department'])('hides deletion for an incomplete warehouse scope: %s', async scope => {
    mockReceiptWorkspace([{ ...orderFixture('ORD-NO-DELETE', businessDateOffset(3)), can_delete: true }])
    authStoreMock.can.mockImplementation(((permission: string, factory: string, department: string) => {
      if (permission === 'carton_procurement:read') return true
      if (permission === 'carton_procurement:order_write') return scope !== 'inventory_only' && factory === 'huaxing' && department === 'pmc-warehouse'
      if (permission === 'carton_procurement:inventory_write') return scope !== 'order_only'
        && factory === (scope === 'foreign_inventory' ? 'huadeng' : 'huaxing')
        && department === (scope === 'other_department' ? 'qc' : 'pmc-warehouse')
      return false
    }) as () => boolean)
    const wrapper = mountView('orders'); await flushPromises()
    expect(wrapper.findAll('button').some(button => button.text().includes('批量删除订单'))).toBe(false)
    const moreActions = wrapper.find('[aria-label="更多 ORD-NO-DELETE 订单操作"]')
    if (scope === 'inventory_only') expect(moreActions.exists()).toBe(false)
    else await moreActions.trigger('click')
    expect(wrapper.find('[aria-label="删除订单 ORD-NO-DELETE"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it('shows the backend deletion-block reason and never opens deletion for a received order', async () => {
    mockReceiptWorkspace([{ ...orderFixture('ORD-RECEIVED', businessDateOffset(3), 'PARTIALLY_RECEIVED'),
      can_delete: false, deletion_block_reason: '已有收料或库存记录（含待确认、作废或已冲销），不能删除' }])
    const wrapper = mountView('orders'); await flushPromises()
    await wrapper.get('[aria-label="更多 ORD-RECEIVED 订单操作"]').trigger('click')
    expect(wrapper.find('[aria-label="删除订单 ORD-RECEIVED"]').exists()).toBe(false)
    expect(wrapper.find('[aria-label="订单删除原因"]').exists()).toBe(false)
    expect(cartonApiMock.deleteOrder).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('opens the common order return dialog for a received regular order with inventory permission', async () => {
    const order = orderFixture('CT-RETURN-ACCESS', businessDateOffset(3), 'COMPLETED')
    mockReceiptWorkspace([order])
    let wrapper = mountView('orders', { CartonSpecialStockActionDialog: true }); await flushPromises()
    await openOrderMoreActions(wrapper.get(`[data-order-no="${order.order_no}"]`), order.order_no)
    await wrapper.get(`[aria-label="订单退货 ${order.order_no}"]`).trigger('click')
    expect(wrapper.getComponent({ name: 'CartonSpecialStockActionDialog' }).props()).toMatchObject({
      factoryId: 'huaxing', requestId: order.order_no, requestNo: order.order_no, action: 'RETURN', regularOrder: true,
    })
    expect(wrapper.find('[aria-label="订单取消退单原因"]').exists()).toBe(false)
    expect(cartonApiMock.returnOrder).not.toHaveBeenCalled()
    wrapper.unmount()
    authStoreMock.can.mockImplementation(permission => permission !== 'carton_procurement:inventory_write')
    wrapper = mountView('orders'); await flushPromises()
    await openOrderMoreActions(wrapper.get(`[data-order-no="${order.order_no}"]`), order.order_no)
    expect(wrapper.find(`[aria-label="订单退货 ${order.order_no}"]`).exists()).toBe(false)
    wrapper.unmount()
  })

  it('changes only delivery dates on a locked order and preserves its lead snapshot', async () => {
    const order = { ...orderFixture('CT-DATES-ONLY', businessDateOffset(4), 'PENDING_SUPPLIER'), safety_lead_days: 5 }
    mockReceiptWorkspace([order])
    cartonApiMock.adjustOrderDates.mockResolvedValue({ ...order, customer_due_date: businessDateOffset(15), due_date: businessDateOffset(10), revision: 2 })
    const wrapper = mountView('orders'); await flushPromises()
    await openOrderMoreActions(wrapper.get(`[data-order-no="${order.order_no}"]`), order.order_no)
    await wrapper.get(`[aria-label="调整 ${order.order_no} 交期"]`).trigger('click')
    await wrapper.get('[aria-label="调整客户交期"]').setValue(businessDateOffset(15))
    expect(wrapper.get<HTMLInputElement>('[aria-label="调整计划交期"]').element.value).toBe(businessDateOffset(10))
    await wrapper.get('[data-testid="date-order-form"]').trigger('submit'); await flushPromises()
    expect(cartonApiMock.adjustOrderDates).toHaveBeenCalledWith('huaxing', expect.objectContaining({ order_no: order.order_no, product_order_quantity: '100' }), '客户调整交期', businessDateOffset(15), undefined)
    expect(cartonApiMock.appendOrder).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('请在采购单中生成交期变更单')
    wrapper.unmount()
  })

  it('changes a historical planned date without inventing an unknown customer deadline', async () => {
    const order = { ...orderFixture('CT-HISTORY-DATE', businessDateOffset(4), 'PENDING_SUPPLIER'), customer_due_date: null }
    mockReceiptWorkspace([order] as ReturnType<typeof orderFixture>[])
    cartonApiMock.adjustOrderDates.mockResolvedValue({ ...order, due_date: businessDateOffset(8), revision: 2 })
    const wrapper = mountView('orders'); await flushPromises()
    await openOrderMoreActions(wrapper.get(`[data-order-no="${order.order_no}"]`), order.order_no)
    await wrapper.get(`[aria-label="调整 ${order.order_no} 交期"]`).trigger('click')
    expect(wrapper.get('[aria-label="调整计划交期"]').attributes('readonly')).toBeUndefined()
    await wrapper.get('[aria-label="调整计划交期"]').setValue(businessDateOffset(8))
    await wrapper.get('[data-testid="date-order-form"]').trigger('submit'); await flushPromises()
    expect(cartonApiMock.adjustOrderDates).toHaveBeenCalledWith('huaxing', expect.objectContaining({ customer_due_date: null }), '客户调整交期', '', businessDateOffset(8))
    wrapper.unmount()
  })

  it('restores the same blank-PO create request after a timeout and gives an intentional later order a new request', async () => {
    authStoreState.currentUser = { id: 'warehouse-retry', identity: { employment_epoch: 2 } }
    const source = { ...orderFixture('CT-RETRY-SOURCE', businessDateOffset(3), 'COMPLETED'), product_name: '纸箱重试产品' }
    mockReceiptWorkspace([source])
    cartonApiMock.createOrder.mockRejectedValueOnce(new Error('网络超时'))
      .mockResolvedValue({ ...source, order_no: 'CT-CREATED-ONCE', status: 'CONFIRMED' })
    let wrapper = mountView('orders'); await flushPromises()
    async function prepareCopy() {
      await openOrderMoreActions(wrapper.get(`[data-order-no="${source.order_no}"]`), source.order_no)
      await wrapper.get(`[aria-label="复制 ${source.order_no} 订单信息"]`).trigger('click')
      await wrapper.get('[aria-label="客户 PO"]').setValue('')
      await wrapper.get('[aria-label="客户交期"]').setValue(businessDateOffset(12))
      await flushPromises()
    }
    await prepareCopy()
    await wrapper.get('[data-testid="order-form-overlay"] form').trigger('submit'); await flushPromises()
    expect(cartonApiMock.createOrder).toHaveBeenCalledTimes(1)
    const firstId = cartonApiMock.createOrder.mock.calls[0]![0].request_id
    expect(firstId).toMatch(/^[A-Za-z0-9_-]{16,96}$/)
    wrapper.unmount()
    wrapper = mountView('orders'); await flushPromises()
    await openNewRegularOrder(wrapper); await flushPromises()
    await wrapper.get('[aria-label="继续上次新建订单草稿"]').trigger('click'); await flushPromises()
    await wrapper.get('[data-testid="order-form-overlay"] form').trigger('submit'); await flushPromises()
    expect(cartonApiMock.createOrder.mock.calls[1]![0].request_id).toBe(firstId)
    expect(readOrderDraft(window.localStorage, { userId: 'warehouse-retry', employmentEpoch: 2, factoryId: 'huaxing' })).toBeNull()
    await prepareCopy()
    await wrapper.get('[data-testid="order-form-overlay"] form').trigger('submit'); await flushPromises()
    expect(cartonApiMock.createOrder.mock.calls[2]![0].request_id).not.toBe(firstId)
    wrapper.unmount()
  })

  it('queries full movement pages and resets the offset on search rather than filtering the newest 500 rows', async () => {
    mockReceiptWorkspace([])
    movementHistoryApiMock.list.mockResolvedValue({ factory_id: 'huaxing', total: 650, limit: 100, offset: 0,
      items: [{ id: 'HISTORY-OLD', document_no: 'OLD-DOC', customer_name: 'Dickie', contract_no: 'SC-OLD', item_no: 'OLD-ITEM',
        packaging_type: '外箱', paper_quality: 'A33', specification: '30*20*15', movement_type: 'OUTBOUND', source_type: 'MANUAL',
        occurred_at: '2026-09-30T16:30:00Z', quantity: '-1', balance: '12', location: 'A-01', actor_name: '仓管', reason: '', is_reversed: true }] })
    const wrapper = mountView('inventory-movements'); await flushPromises()
    expect(wrapper.get('[aria-label="库存流水分页"]').text()).toContain('共 650 笔')
    expect(wrapper.text()).toContain(formatBusinessDateTime('2026-09-30T16:30:00Z'))
    expect(wrapper.text()).toContain('已冲销')
    await findButton(wrapper.get('[aria-label="库存流水分页"]'), '下一页').trigger('click'); await flushPromises()
    expect(movementHistoryApiMock.list).toHaveBeenLastCalledWith(expect.objectContaining({ offset: 100, limit: 100 }))
    await wrapper.get('input[placeholder="搜索合同 / PO / 货号 / 单据..."]').setValue('OLD-DOC'); await flushPromises()
    expect(movementHistoryApiMock.list).toHaveBeenLastCalledWith(expect.objectContaining({ offset: 0, search: 'OLD-DOC' }))
    movementHistoryApiMock.list.mockRejectedValueOnce(new Error('读取失败'))
    await wrapper.get('[aria-label="库存流水类型"]').setValue('OUTBOUND'); await flushPromises()
    expect(wrapper.text()).toContain('库存流水查询失败')
    expect(wrapper.text()).not.toContain('没有符合当前筛选条件的库存流水')
    wrapper.unmount()
  })

  it('focuses a 900-row schedule on current work while retaining shipped, future and old cancellation evidence', async () => {
    const masterGet = vi.spyOn(cartonMasterApi, 'get').mockResolvedValue(emptyMaster())
    const created = { ...orderFixture('CT-FAR-CREATED', businessDateOffset(60)), contract_no: 'FAR-CREATED', item_no: 'ITEM-SCHEDULE', customer_po: 'PO-FAR-CREATED' }
    const completed = { ...orderFixture('CT-DATE-MISMATCH-DONE', businessDateOffset(5), 'COMPLETED'),
      contract_no: 'DATE-MISMATCH-DONE', item_no: 'ITEM-SCHEDULE', customer_po: 'PO-DATE-MISMATCH-DONE', product_order_quantity: '240' }
    mockReceiptWorkspace([created, completed])
    const rows = [
      pendingScheduleFixture('LATE-NOW', 4, { customer_due_date: businessDateOffset(9) }),
      pendingScheduleFixture('FAR-CREATED', 5, { order_id: created.id, customer_due_date: businessDateOffset(70) }),
      pendingScheduleFixture('UNKNOWN-DATE', 6, { customer_due_date: '', source_customer_due_date: '年底分批', date_review_required: true }),
      pendingScheduleFixture('PLACED-CHANGED', 7, { manual_ordered: true, customer_due_date: businessDateOffset(70), match_status: 'QUANTITY_MISMATCH' }),
      pendingScheduleFixture('LIVE-CANCELLATION', 8, { manual_ordered: true, schedule_section: 'CANCELLED', schedule_change: 'CANCELLED_AFTER_ORDER', match_status: 'REVIEW_REQUIRED' }),
      pendingScheduleFixture('OLD-CANCELLATION', 9, { order_type: '取消单', schedule_section: 'CANCELLED', schedule_change: 'NOT_TRACKED', match_status: 'REVIEW_REQUIRED', procurement_state: undefined }),
      pendingScheduleFixture('DATE-MISMATCH-DONE', 10, { order_id: completed.id, match_status: 'DATE_MISMATCH', procurement_state: 'COMPLETED' }),
      ...Array.from({ length: 621 }, (_, index) => pendingScheduleFixture(`SHIPPED-${index}`, index + 11,
        { schedule_section: 'SHIPPED', match_status: 'REVIEW_REQUIRED', procurement_state: undefined })),
      ...Array.from({ length: 272 }, (_, index) => pendingScheduleFixture(`FUTURE-${index}`, index + 632,
        { customer_due_date: businessDateOffset(40 + index) })),
    ]
    mockWeeklySchedule(rows)
    const wrapper = mountView('weekly-check')
    try {
      await flushPromises()
      const attentionView = wrapper.get('[aria-label="当前需处理"]')
      expect(attentionView.attributes('aria-pressed')).toBe('true')
      expect(attentionView.text()).toContain('4')
      const table = wrapper.get('.weekly-schedule-table')
      expect(table.findAll('tbody tr')).toHaveLength(4)
      expect(table.text()).toContain('FAR-CREATED')
      expect(table.text()).toContain('UNKNOWN-DATE')
      expect(table.text()).not.toContain('PLACED-CHANGED')
      expect(table.findAll('tbody tr')[0]!.text()).toContain('LIVE-CANCELLATION')
      expect(table.text()).not.toContain('SHIPPED-0')
      expect(table.text()).not.toContain('FUTURE-0')
      expect(table.text()).not.toContain('OLD-CANCELLATION')
      expect(table.text()).not.toContain('DATE-MISMATCH-DONE')
      expect(wrapper.get('[aria-label="全部排期"]').text()).toContain('900')
      const pager = wrapper.get('[aria-label="排期分页"]').element
      expect(Boolean(table.element.compareDocumentPosition(pager) & Node.DOCUMENT_POSITION_FOLLOWING)).toBe(true)
      await wrapper.get('[aria-label="后续待安排"]').trigger('click')
      expect(wrapper.get('[aria-label="排期分页"]').text()).toContain('共 272 条')
      await wrapper.get('[aria-label="排期下一页"]').trigger('click')
      expect(wrapper.get('[aria-label="排期分页"]').text()).toContain('第 2 / 6 页')
      await wrapper.get('[aria-label="已下单 / 历史"]').trigger('click')
      expect(wrapper.get('[aria-label="排期分页"]').text()).toContain('第 1 /')
      expect(table.text()).toContain('SHIPPED-0')
      expect(table.get('tr:has([data-schedule-action="DATE-MISMATCH-DONE ITEM-SCHEDULE"])').text()).toContain('已完单')
      await wrapper.get('[aria-label="全部排期"]').trigger('click')
      expect(wrapper.get('[aria-label="排期分页"]').text()).toContain('共 900 条')
      await wrapper.get('[aria-label="顶部搜索"]').setValue('FUTURE-271')
      expect(table.text()).toContain('FUTURE-271')
      expect(table.findAll('tbody tr')).toHaveLength(1)
      expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
      expect(cartonApiMock.setScheduleOrderMark).not.toHaveBeenCalled()
    } finally { wrapper.unmount(); masterGet.mockRestore() }
  })

  it.each([
    ['carton-marks', 'CartonQuickAssetLibrary'], ['master-data', 'CartonMasterWorkspace'],
  ])('connects %s search to the page header and clears it through the embedded component', async (tab, component) => {
    routerReplaceMock.mockImplementation(async (target: { query: Record<string, string> }) => { Object.assign(routeState.query, target.query) })
    mockReceiptWorkspace([])
    authStoreState.currentUser = { id: 'SEARCH-USER', identity: { employment_epoch: 1 } }
    const wrapper = mountView(tab, { CartonMasterWorkspace: true }, false)
    try {
      await flushPromises()
      await wrapper.get('[aria-label="顶部搜索"]').setValue('CONTRACT-SEARCH')
      const child = wrapper.findComponent({ name: component })
      expect(child.props('search')).toBe('CONTRACT-SEARCH')
      authStoreState.currentUser = { id: 'SEARCH-USER', identity: { employment_epoch: 1 } }; await flushPromises()
      expect(wrapper.get<HTMLInputElement>('[aria-label="顶部搜索"]').element.value).toBe('CONTRACT-SEARCH')
      child.vm.$emit('update:search', ''); await flushPromises()
      expect(wrapper.get<HTMLInputElement>('[aria-label="顶部搜索"]').element.value).toBe('')
      await wrapper.get('[aria-label="顶部搜索"]').setValue('OLD-FACTORY-QUERY')
      routeState.query.factory = 'huadeng'; await flushPromises()
      expect(wrapper.get<HTMLInputElement>('[aria-label="顶部搜索"]').element.value).toBe('')
      await wrapper.get('[aria-label="顶部搜索"]').setValue('OLD-ACCOUNT-QUERY')
      authStoreState.currentUser = { id: 'SEARCH-OTHER', identity: { employment_epoch: 1 } }; await flushPromises()
      expect(wrapper.get<HTMLInputElement>('[aria-label="顶部搜索"]').element.value).toBe('')
    } finally { wrapper.unmount() }
  })

  it('keeps separate top search values for marks, master data and audit', async () => {
    mockReceiptWorkspace([])
    authStoreState.currentUser = { id: 'SEARCH-USER', identity: { employment_epoch: 1 } }
    const wrapper = mountView('carton-marks', { CartonMasterWorkspace: true })
    try {
      await flushPromises()
      await wrapper.get('[aria-label="顶部搜索"]').setValue('MARK-QUERY')
      routeState.query.tab = 'master-data'; await flushPromises()
      expect(wrapper.get<HTMLInputElement>('[aria-label="顶部搜索"]').element.value).toBe('')
      await wrapper.get('[aria-label="顶部搜索"]').setValue('MASTER-QUERY')
      routeState.query.tab = 'audit'; await flushPromises()
      await wrapper.get('[aria-label="顶部搜索"]').setValue('AUDIT-QUERY')
      await new Promise(resolve => setTimeout(resolve, 250)); await flushPromises()
      expect(cartonApiMock.listAuditEventsPage).toHaveBeenLastCalledWith('huaxing', expect.objectContaining({ search: 'AUDIT-QUERY' }))
      expect(wrapper.find('[aria-label="查找操作日志"]').exists()).toBe(false)
      authStoreState.currentUser = { id: 'SEARCH-USER', identity: { employment_epoch: 1 } }; await flushPromises()
      expect(wrapper.get<HTMLInputElement>('[aria-label="顶部搜索"]').element.value).toBe('AUDIT-QUERY')
      routeState.query.tab = 'carton-marks'; await flushPromises()
      expect(wrapper.get<HTMLInputElement>('[aria-label="顶部搜索"]').element.value).toBe('MARK-QUERY')
    } finally { wrapper.unmount() }
  })

  const deliveryOrderSource = (): SupplierOrderSource => ({
    factoryId: 'huaxing', shipmentId: 'DELIVERY-A', sourceLineId: 'SOURCE-836', deliveryNoteNo: 'DN-836',
    supplierId: '', contractNo: 'SC-836', itemNo: 'ITEM-836', customerPo: '', customerCode: 'DICKIE',
    papers: [{ id: 'SOURCE-836', order_line_id: null, source_type: 'AD_HOC_REVIEW', order_no: '',
      contract_no: 'SC-836', item_no: 'ITEM-836', customer_po: '', customer_name: '', child_no: '',
      packaging_type: '普通箱', paper_quality: 'A33', specification: '19.875*11.25*15.375inch',
      unit: '个', quantity: '836', delivery_unit_price: '3.22', currency: 'CNY' }],
  })

  it.each([false, true])('supplements full demand before linking the original delivery, with uncertain locking=%s', async (uncertainLock) => {
    mockReceiptWorkspace([])
    authStoreState.currentUser = { id: 'DELIVERY-OPERATOR', identity: { employment_epoch: 1 } }
    const resumeOrderSource = vi.fn(async () => true)
    const Receiving = defineComponent({ name: 'CartonSupplierReceiving', setup(_props, { expose }) {
      expose({ refresh: vi.fn(async () => {}), resumeOrderSource }); return () => null
    } })
    let current: CartonOrderResponse | null = null
    cartonApiMock.createOrder.mockImplementation(async (payload) => {
      current = { ...orderFixture('CT-SUPPLEMENT', payload.due_date), customer_code: payload.customer_code,
        contract_no: payload.contract_no, item_no: payload.item_no, customer_po: payload.customer_po,
        quantity_basis: 'EXPLICIT', product_order_quantity: null, revision: 1,
        lines: payload.lines.map((paper: Record<string, unknown>, index: number) => ({
          ...orderFixture('CT-SUPPLEMENT', payload.due_date).lines[0]!, ...paper,
          id: `SUPPLEMENT-PAPER-${index}`, line_no: index + 1, required_quantity: String(paper.required_quantity),
          received_quantity: '0', remaining_quantity: String(paper.required_quantity),
        })) }
      return current
    })
    cartonApiMock.selectedOrders.mockImplementation(async () => current ? [current] : [])
    cartonApiMock.submitOrderToSupplier.mockImplementation(async () => {
      current = { ...current!, status: 'PENDING_SUPPLIER', revision: 2 }
      if (uncertainLock) throw new Error('确认锁定响应超时')
      return current
    })
    const wrapper = mountView('receipts', { CartonSupplierReceiving: Receiving })
    try {
      await flushPromises()
      await findButton(wrapper, '供应商发货待收').trigger('click')
      await flushPromises()
      const source = deliveryOrderSource()
      if (uncertainLock) source.papers[0]!.specification = '19.875*11.25*15.375 in'
      wrapper.findComponent({ name: 'CartonSupplierReceiving' }).vm.$emit('create-order', source); await flushPromises()
      const form = wrapper.get('[data-testid="order-form-overlay"] form')
      expect(form.get('[aria-label="送货单补建订单来源"]').text()).toContain('836')
      expect(form.get<HTMLInputElement>('[aria-label="订单数量"]').element.value).toBe('')
      expect(form.get<HTMLInputElement>('[aria-label="纸品需求数量 1"]').element.value).toBe('')
      expect(form.get<HTMLInputElement>('[aria-label="纸品类型 1"]').element.value).toBe('普通箱')
      await form.get('[aria-label="产品名称"]').setValue('实际正式产品')
      await form.get('[aria-label="客户交期"]').setValue(businessDateOffset(10))
      await form.get('[aria-label="计划交期"]').setValue(businessDateOffset(7))
      await form.get('[aria-label="纸品需求数量 1"]').setValue(1000)
      await form.findAll('button').find(button => button.text() === '新增纸品明细')!.trigger('click')
      for (const [label, value] of [['纸品类型 2', '内箱'], ['纸质 2', 'A33'], ['规格 2', '20*10*10'], ['纸品需求数量 2', 2000]] as const)
        await form.get(`[aria-label="${label}"]`).setValue(value)
      await form.trigger('submit'); await flushPromises()
      expect(cartonApiMock.createOrder).toHaveBeenCalledTimes(1)
      expect(cartonApiMock.createOrder).toHaveBeenCalledWith(expect.objectContaining({ quantity_basis: 'EXPLICIT', product_order_quantity: null,
        lines: [expect.objectContaining({ packaging_type: '普通箱', required_quantity: 1000, dimension_unit: 'inch' }),
          expect.objectContaining({ packaging_type: '内箱', required_quantity: 2000 })] }))
      const context = { userId: 'DELIVERY-OPERATOR', employmentEpoch: 1, factoryId: 'huaxing' }
      expect(readOrderDraft(window.localStorage, context)?.supplierDelivery?.createdOrderNo).toBe('CT-SUPPLEMENT')
      await wrapper.get('[aria-label="执行发送订单给供应商"]').trigger('click'); await flushPromises()
      if (uncertainLock) {
        expect(readOrderDraft(window.localStorage, context)?.supplierDelivery?.createdOrderNo).toBe('CT-SUPPLEMENT')
        await wrapper.get('[aria-label="执行发送订单给供应商"]').trigger('click'); await flushPromises()
      }
      expect(cartonApiMock.createOrder).toHaveBeenCalledTimes(1)
      expect(cartonApiMock.submitOrderToSupplier).toHaveBeenCalledTimes(1)
      expect(resumeOrderSource).toHaveBeenCalledWith(expect.objectContaining({ shipmentId: 'DELIVERY-A', sourceLineId: 'SOURCE-836' }), current!.id)
      expect(readOrderDraft(window.localStorage, context)).toBeNull()
    } finally { wrapper.unmount() }
  })

  it('replaces an existing ordinary draft with the delivery that opened supplementation and returns to it', async () => {
    mockReceiptWorkspace([])
    authStoreState.currentUser = { id: 'DELIVERY-DRAFT', identity: { employment_epoch: 1 } }
    const resumeOrderSource = vi.fn(async () => true)
    const Receiving = defineComponent({ name: 'CartonSupplierReceiving', setup(_props, { expose }) {
      expose({ refresh: vi.fn(async () => {}), resumeOrderSource }); return () => null
    } })
    const wrapper = mountView('orders', { CartonSupplierReceiving: Receiving })
    try {
      await flushPromises()
      await openNewRegularOrder(wrapper)
      await wrapper.get('[aria-label="合同号"]').setValue('UNFINISHED-OTHER-ORDER')
      await wrapper.get('[aria-label="关闭新建订单"]').trigger('click')
      routeState.query.tab = 'receipts'; await flushPromises()
      await findButton(wrapper, '供应商发货待收').trigger('click'); await flushPromises()
      const source = deliveryOrderSource()
      wrapper.findComponent({ name: 'CartonSupplierReceiving' }).vm.$emit('create-order', source); await flushPromises()
      expect(wrapper.get<HTMLInputElement>('[aria-label="合同号"]').element.value).toBe(source.contractNo)
      expect(wrapper.get('[data-testid="order-form-overlay"]').text()).toContain('已放弃本机旧草稿，并载入本次选择的资料')
      expect(wrapper.find('[aria-label="送货单补建订单来源"]').exists()).toBe(true)
      await wrapper.get('[aria-label="关闭新建订单"]').trigger('click'); await flushPromises()
      expect(resumeOrderSource).toHaveBeenCalledWith(source)
      expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    } finally { wrapper.unmount() }
  })

  it('loads master data without downloading orders, schedules, inventory or logs', async () => {
    cartonApiMock.listCustomers.mockResolvedValue([])
    const wrapper = mountView('master-data', { CartonMasterWorkspace: true }); await flushPromises()
    for (const name of ['listOrders', 'listMovements', 'listInventoryBalances', 'listImports', 'listImportsPage', 'listAuditEvents', 'listReceipts'] as const) expect(cartonApiMock[name], name).not.toHaveBeenCalled()
    expect(wrapper.find('carton-master-workspace-stub').exists()).toBe(true)
    expect(wrapper.text()).not.toContain('后端不可用')
    wrapper.unmount()
  })
  it('keeps orders usable when only customer lookup fails', async () => {
    mockReceiptWorkspace([orderFixture('CT-PARTIAL-READ', businessDateOffset(5), 'CONFIRMED')])
    cartonApiMock.listCustomers.mockRejectedValue(new Error('客户查询超时'))
    const wrapper = mountView('orders'); await flushPromises()
    expect(wrapper.text()).toContain('客户资料读取失败：客户查询超时')
    expect(wrapper.get('[data-order-no="CT-PARTIAL-READ"]').text()).toContain('待发送')
    expect(wrapper.get('[aria-label="发送订单 CT-PARTIAL-READ 给供应商"]').attributes('disabled')).toBeUndefined()
    expect(wrapper.text()).not.toContain('后端不可用')
    expect(cartonApiMock.listAuditEvents).not.toHaveBeenCalled()
    wrapper.unmount()
  })
  it('loads audit details on expansion and leaves summaries available after a detail failure', async () => {
    const row = { sequence: 1, id: 'EVENT-READ', factory_id: 'huaxing', event_type: 'ORDER_UPDATED', entity_type: 'carton_order', entity_id: 'O1', detail: {}, detail_loaded: false, actor_user_id: 'u', actor_name: '仓管', created_at: '2026-10-16T08:00:00' }
    cartonApiMock.listAuditEventsPage.mockResolvedValue({ items: [row], total: 1, event_types: {}, actors: [] })
    cartonApiMock.auditDetail.mockRejectedValueOnce(new Error('详情读取超时')).mockResolvedValueOnce({ ...row, detail_loaded: true, detail: { reason: '改期原因' } })
    const wrapper = mountView('audit'); await flushPromises()
    expect(cartonApiMock.auditDetail).not.toHaveBeenCalled()
    const detail = wrapper.get('details'); (detail.element as HTMLDetailsElement).open = true
    await detail.trigger('toggle'); await flushPromises()
    expect(wrapper.text()).toContain('详情读取超时'); expect(wrapper.text()).toContain('仓管')
    ;(detail.element as HTMLDetailsElement).open = false; await detail.trigger('toggle')
    ;(detail.element as HTMLDetailsElement).open = true; await detail.trigger('toggle'); await flushPromises()
    expect(wrapper.text()).toContain('改期原因')
    expect(cartonApiMock.listOrders).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  const realMasterGet = cartonMasterApi.get
  beforeEach(() => {
    vi.resetAllMocks()
    unifiedApiMock.scheduleDifferences.mockResolvedValue({})
    vi.spyOn(cartonMasterApi, 'get').mockImplementation((factory, rulesOnly) => rulesOnly ? Promise.resolve(emptyMaster()) : realMasterGet(factory))
    cartonApiMock.importCustomerOptions.mockResolvedValue([])
    scheduleMarksApiMock.get.mockImplementation(async (factory_id: string, batch_id: string) => ({ factory_id, batch_id, rows: [], assets: [] }))
    cartonApiMock.supplierPromiseNotices.mockResolvedValue({ late: [], changes: [], acknowledged: [] })
    deliveryApiMock.list.mockResolvedValue({ items: [] })
    unifiedApiMock.list.mockResolvedValue({ items: [], total: 0, can_create: true })
    movementHistoryApiMock.list.mockImplementation(async (query: { factory_id: string; offset?: number; limit?: number; date_from?: string; date_to?: string; search?: string; movement_type?: string; customer_code?: string }) => {
      const all = await cartonApiMock.listMovements(query.factory_id) || []
      const filtered = all.filter((row: { occurred_at: string; movement_type: string; customer_code: string }) => {
        const day = formatBusinessDateTime(row.occurred_at).slice(0, 10)
        return (!query.date_from || day >= query.date_from) && (!query.date_to || day <= query.date_to)
          && (!query.movement_type || row.movement_type === query.movement_type)
          && (!query.customer_code || row.customer_code === query.customer_code)
          && (!query.search || JSON.stringify(row).toLowerCase().includes(query.search.toLowerCase()))
      })
      return { factory_id: query.factory_id, total: filtered.length, limit: query.limit || 100, offset: query.offset || 0,
        items: filtered.slice(query.offset || 0, (query.offset || 0) + (query.limit || 100))
          .map((row: { id: string }) => ({ ...row, is_reversed: all.some((other: { reversal_of_movement_id: string }) => other.reversal_of_movement_id === row.id) })) }
    })
    window.localStorage.clear()
    authStoreState.currentUser = null
    authStoreState.authorizationVersion = 1
    dashboardMock.workspace.mockImplementation(async (factory: string, filters) => (await dashboardFixture(factory, filters)).result)
    dashboardMock.context.mockImplementation(async (factory: string, id: string) => {
      const evidence = await dashboardFixture(factory)
      const alert = evidence.all.find(a => a.id === id)!
      return { alert, batch: evidence.batches.find(b => b.id === alert.batchId), orders: alert.order ? evidence.orders.filter(o => o.id === alert.order!.id) : [],
        matching_orders: alert.sourceRow ? evidence.match(alert.sourceRow) : [], marks: evidence.marks }
    })
    cartonApiMock.scheduleOrders.mockImplementation((factory: string) => cartonApiMock.listOrders(factory))
    unifiedApiMock.ledger.mockImplementation(async (factory: string, filters: Record<string, string | number>) => {
      if (!['carton', 'pmc-warehouse'].some(dept => authStoreMock.can('carton_procurement:read', factory, dept))) return { items: [], total: 0, can_create: true, statistics: { pending: 0, overdue: 0, today: 0, dueSoon: 0 } }
      const result = await cartonApiMock.listOrdersPage(factory, filters)
      if (filters.sort === 'DUE_ASC') {
        const today = businessDateOffset(0), soon = businessDateOffset(3)
        const level = (row: CartonOrderResponse) => ['COMPLETED', 'CANCELLED'].includes(row.status) ? 5 : !row.due_date ? 4 : row.due_date < today ? 0 : row.due_date === today ? 1 : row.due_date <= soon ? 2 : 3
        result.items.sort((a: CartonOrderResponse, b: CartonOrderResponse) => level(a) - level(b) || a.due_date.localeCompare(b.due_date) || a.order_no.localeCompare(b.order_no))
      }
      return { ...result, can_create: true, items: result.items.map((order: CartonOrderResponse) => ({ kind: 'PURCHASE', order })) }
    })
    cartonApiMock.listOrdersPage.mockImplementation(async (factory: string, filters: Record<string, string | number>) => {
      const all = await cartonApiMock.listOrders(factory) as ReturnType<typeof orderFixture>[]
      const items = all.filter(row => (!filters.customer_name || row.customer_name === filters.customer_name)
        && (!filters.status_filter || row.status === filters.status_filter)
        && (!filters.order_from || row.order_date >= String(filters.order_from))
        && (!filters.order_to || row.order_date <= String(filters.order_to))
        && (!filters.search || JSON.stringify(row).toLowerCase().includes(String(filters.search).toLowerCase()))
        && (filters.due_filter === 'ALL' || !filters.due_filter || (() => {
          if (['COMPLETED', 'CANCELLED'].includes(row.status)) return false
          const today = businessDateOffset(0), soon = businessDateOffset(3)
          if (filters.due_filter === 'OVERDUE') return row.due_date < today
          if (filters.due_filter === 'TODAY') return row.due_date === today
          if (filters.due_filter === 'DUE_SOON') return row.due_date > today && row.due_date <= soon
          return row.due_date > soon
        })()))
      const pending = items.filter(row => !['COMPLETED', 'CANCELLED'].includes(row.status))
      return { items: items.slice(Number(filters.offset), Number(filters.offset) + Number(filters.limit)), total: items.length,
        statistics: { pending: pending.length, overdue: pending.filter(row => row.due_date < businessDateOffset(0)).length,
          today: pending.filter(row => row.due_date === businessDateOffset(0)).length,
          dueSoon: pending.filter(row => row.due_date > businessDateOffset(0) && row.due_date <= businessDateOffset(3)).length } }
    })
    cartonApiMock.selectedOrders.mockImplementation(async (factory: string, numbers: string[]) =>
      (await cartonApiMock.listOrders(factory) as ReturnType<typeof orderFixture>[]).filter(row => numbers.includes(row.order_no)))
    positionsMock.locations.mockResolvedValue([{ id: 'LOC-A', factory_id: 'huaxing', warehouse: '默认仓', bin_code: 'A-01', label: 'A-01' }, { id: 'LOC-B', factory_id: 'huaxing', warehouse: '默认仓', bin_code: 'B-02', label: 'B-02' }])
    appStoreMock.activeProductionFactory = { id: 'huaxing', name: '华兴', shortName: '华兴' }
    authStoreMock.can.mockReturnValue(true)
    systemApiMock.listNotifications.mockResolvedValue([])
    workCenterApiMock.snapshot.mockResolvedValue({ items: [], query: { filtered_total: 0 } })
    supplierPortalApiMock.workspace.mockResolvedValue({ orders: [], shipments: [] })
    supplierPortalApiMock.pendingShipments.mockResolvedValue({ factory_id: 'huaxing', items: [], total: 0 })
    workCenterStoreState.bell = null
    cartonApiMock.listCustomers.mockRejectedValue(new Error('offline test'))
    cartonApiMock.listOrders.mockRejectedValue(new Error('offline test'))
    cartonApiMock.listMovements.mockRejectedValue(new Error('offline test'))
    cartonApiMock.listInventoryBalances.mockResolvedValue([])
    cartonApiMock.listInventorySummary.mockResolvedValue([])
    cartonApiMock.listAuditEvents.mockResolvedValue([])
    cartonApiMock.listAuditEventsPage.mockResolvedValue({ items: [], total: 0, limit: 50, offset: 0, event_types: {}, actors: [] })
    cartonApiMock.listImports.mockResolvedValue([])
    cartonApiMock.listImportsPage.mockImplementation(async (factory: string, filters: { types?: string[]; status?: string; search?: string; customer?: string; dateFrom?: string; dateTo?: string; limit?: number; offset?: number } = {}) => {
      const kinds = filters.types?.length ? filters.types : ['WEEKLY_SCHEDULE']
      const all = (await Promise.all(kinds.map((kind: string) => cartonApiMock.listImports(factory, kind)))).flat()
        .filter((row: { original_filename: string; status?: string; created_at?: string; parse_summary: { schedule_customer?: { customer_code: string } } }) =>
          (!filters.search || row.original_filename.includes(filters.search))
          && (!filters.customer || filters.customer === '全部客户' || (row.parse_summary.schedule_customer?.customer_code || '__UNBOUND__') === filters.customer)
          && (!filters.status || filters.status === 'ALL' || (filters.status === 'REJECTED') === (row.status === 'REJECTED'))
          && (!filters.dateFrom || (row.created_at || '').slice(0, 10) >= filters.dateFrom)
          && (!filters.dateTo || (row.created_at || '').slice(0, 10) <= filters.dateTo))
      const offset = filters.offset ?? 0, limit = filters.limit ?? 20
      return { items: all.slice(offset, offset + limit), total: all.length }
    })
    cartonApiMock.importDetail.mockImplementation(async (factory: string, id: string) => (await cartonApiMock.listImports(factory, 'WEEKLY_SCHEDULE')).find((row: { id: string }) => row.id === id))
    cartonApiMock.receiptDetail.mockImplementation(async (factory: string, id: string) => (await cartonApiMock.listReceipts(factory)).find((row: { id: string }) => row.id === id))
    cartonApiMock.receiptHistory.mockImplementation(async (factory: string, filters: Record<string, string | number>) => {
      const all = (await cartonApiMock.listReceipts(factory)).filter((row: CartonReceiptResponse) =>
        (!filters.search || JSON.stringify(row).includes(String(filters.search))) && (!filters.status_filter || row.status === filters.status_filter)
        && (!filters.date_from || (filters.date_field === 'DELIVERY' ? row.delivery_date : row.acceptance_date || '') >= String(filters.date_from))
        && (!filters.date_to || (filters.date_field === 'DELIVERY' ? row.delivery_date : row.acceptance_date || '') <= String(filters.date_to)))
      return { total: all.length, items: all.map((row: CartonReceiptResponse) => ({ ...row, lines: undefined, line_count: row.lines.length,
        customers: [...new Set(row.lines.map(line => line.customer_name))].join('、'), contracts: [...new Set(row.lines.map(line => line.contract_no))].join('、'), operator: row.confirmed_by_name || row.created_by_name })) }
    })
    cartonApiMock.listScheduleOrderMarks.mockResolvedValue({})
    cartonApiMock.orderScheduleChanges.mockResolvedValue([])
    cartonApiMock.scheduleEvidence.mockImplementation(async (factory: string) => {
      const [orders, marks] = await Promise.all([cartonApiMock.scheduleOrders(factory), cartonApiMock.listScheduleOrderMarks(factory)])
      return { orders, marks }
    })
    cartonApiMock.listReceipts.mockResolvedValue([])
    cartonApiMock.listClosings.mockRejectedValue(new Error('offline test'))
    cartonApiMock.listExceptions.mockRejectedValue(new Error('offline test'))
    cartonApiMock.latestReceiptImport.mockResolvedValue(null)
    cartonApiMock.deleteReceiptImport.mockResolvedValue(undefined)
    cartonApiMock.exportPurchaseOrder.mockResolvedValue(new Blob(['xlsx']))
    cartonApiMock.getPurchaseOrderContext.mockResolvedValue({
      factory_id: 'huaxing',
      order_no: 'CT-DEFAULT',
      order_revision: 1,
      pending_type: 'NONE',
      pending_product_quantity: '0',
      pending_line_count: 0,
      can_generate: false,
      latest_document_no: '',
      historical_baseline: false,
      issues: [],
    })
    cartonApiMock.issuePurchaseOrder.mockResolvedValue({
      blob: new Blob(['issued-xlsx']),
      documentNo: 'CT-DEFAULT-P00',
    })
    cartonApiMock.downloadPurchaseOrderIssue.mockResolvedValue(new Blob(['issued-xlsx']))
    cartonApiMock.downloadPurchaseOrderBatch.mockResolvedValue(new Blob(['merged-purchase-xlsx']))
    cartonApiMock.issuePurchaseOrders.mockResolvedValue({
      blob: new Blob(['issued-batch-xlsx']),
      issueCount: 1,
    })
    cartonApiMock.exportPurchaseOrders.mockResolvedValue(new Blob(['combined-xlsx']))
    cartonApiMock.searchOrderHistoryItems.mockResolvedValue([])
    Object.defineProperty(window.URL, 'createObjectURL', {
      configurable: true,
      value: vi.fn(() => 'blob:carton-purchase-order'),
    })
    Object.defineProperty(window.URL, 'revokeObjectURL', {
      configurable: true,
      value: vi.fn(),
    })
    cartonApiMock.createOrder.mockImplementation(async (payload: any) => ({
      id: 'CTO-TEST',
      factory_id: payload.factory_id,
      order_no: 'CT-260805-ABC123',
      customer_code: payload.customer_code || 'CUST-AUTO',
      customer_name: payload.customer_name,
      supplier_id: 'CSP-huaxing-HEYUAN-DONGKANG',
      supplier_name: '河源东康纸品有限公司',
      contract_no: payload.contract_no,
      customer_po: payload.customer_po || '',
      item_no: payload.item_no,
      product_name: payload.product_name || '',
      product_order_quantity: String(payload.product_order_quantity),
      order_date: payload.order_date,
      customer_due_date: payload.customer_due_date,
      safety_lead_days: 3,
      due_date: payload.due_date,
      status: 'CONFIRMED',
      note: payload.note,
      revision: 1,
      created_by: 'user-test',
      created_by_name: '测试用户',
      updated_by: 'user-test',
      updated_by_name: '测试用户',
      created_at: '2026-08-05T10:00:00+08:00',
      updated_at: '2026-08-05T10:00:00+08:00',
      lines: payload.lines.map((line: any, index: number) => ({
        id: `CTL-${index + 1}`,
        line_no: index + 1,
        packaging_type: line.packaging_type,
        paper_quality: line.paper_quality,
        specification: line.specification,
        dimension_unit: line.dimension_unit,
        usage_quantity: String(line.usage_quantity),
        required_quantity: String(Math.ceil(payload.product_order_quantity / line.usage_quantity)),
        received_quantity: '0',
        remaining_quantity: String(Math.ceil(payload.product_order_quantity / line.usage_quantity)),
        unit: line.unit,
        unit_price: '0',
        currency: 'CNY',
        price_source: 'manual',
        note: '',
      })),
    }))
  })

  const emptyDashboard = (factory = 'huaxing'): CartonDashboardWorkspace => ({ factory_id: factory, business_date: '2026-10-02', generated_at: '2026-10-02T10:00:00+08:00',
    items: [], total: 0, offset: 0, limit: 8, summary: { total: 0, missing: 0, increase: 0, decrease: 0 }, reminders: [],
    category_summary: { total: 0, missing: 0, increase: 0, decrease: 0 },
    pending_order_count: 0, weekly_attention_count: 0, open_exception_count: 0, inventory_by_unit: [], recent_orders: [], priority_exceptions: [], pending_splits: [], pending_split_count: 0 })

  it('opens full business reminders from the dashboard card without adding a business-reminder navigation tab', async () => {
    routerReplaceMock.mockImplementation(async (target: { query: Record<string, string> }) => { Object.assign(routeState.query, target.query) })
    mockReceiptWorkspace([])
    mockWeeklySchedule([pendingScheduleFixture('BOARD-SHORTCUT', 4, { customer_due_date: businessDateOffset(9) })])
    const wrapper = mountView('dashboard'); await flushPromises()
    expect(wrapper.find('[data-testid="business-order-collaboration-panel"]').exists()).toBe(false)
    expect(wrapper.find('[aria-label="业务提醒处理状态"]').exists()).toBe(false)
    expect(wrapper.find('[aria-label="业务提醒类型"]').exists()).toBe(false)
    const pending = wrapper.get('[aria-label="工作待办提醒"]')
    await pending.findAll('button, a').find(button => button.text() === '查看全部')!.trigger('click'); await flushPromises()
    expect(routerReplaceMock).toHaveBeenLastCalledWith({ query: { factory: 'huaxing', tab: 'business-alerts' } })
    expect(routeState.query.tab).toBe('business-alerts')
    expect(wrapper.get('[data-testid="business-order-collaboration-panel"]').text()).toContain('BOARD-SHORTCUT')
    expect(wrapper.get('nav[aria-label="纸箱采购协同功能"] [aria-current="page"]').text()).toBe('订单管理')
    expect(wrapper.get('[aria-label="订单管理子页面"] [aria-current="page"]').text()).toBe('排期核对与交期提醒')
    expect(dashboardMock.workspace).toHaveBeenLastCalledWith('huaxing', expect.objectContaining({ kind: 'ACTIONABLE', status: 'OPEN', offset: 0 }))
    expect(wrapper.findAll('button').some(button => button.text().trim() === '业务提醒')).toBe(false)
    expect(wrapper.find('[aria-label="当前待处理"]').exists()).toBe(false)
    await findButton(wrapper, '返回工作看板').trigger('click'); await flushPromises()
    expect(routeState.query.tab).toBeUndefined()
    expect(wrapper.find('[data-testid="business-order-collaboration-panel"]').exists()).toBe(false)
    await wrapper.get('[aria-label="查看本周核对与提醒"]').trigger('click'); await flushPromises()
    expect(routeState.query.tab).toBe('weekly-check')
    for (const label of ['下单防漏核对', '下周查货提醒', '核对历史']) expect(wrapper.findAll('button').some(button => button.text().trim() === label)).toBe(true)
    expect(wrapper.findAll('button').some(button => button.text().trim() === '业务提醒')).toBe(false)
    wrapper.unmount()
  })

  it('places complete category badges above the dashboard previews and opens the corresponding actionable details', async () => {
    routerReplaceMock.mockImplementation(async (target: { query: Record<string, string> }) => { Object.assign(routeState.query, target.query) })
    mockReceiptWorkspace([])
    mockWeeklySchedule([pendingScheduleFixture('REMINDER-CATEGORIES', 4, { customer_due_date: businessDateOffset(9) })])
    const evidence = await dashboardFixture('huaxing')
    const original = evidence.all[0]!
    const kinds = ['MISSING_ORDER', 'QUANTITY_INCREASE', 'QUANTITY_DECREASE', 'SCHEDULE_CANCELLED', 'CANCELLED_AFTER_ORDER'] as const
    const alerts = kinds.map((kind, index) => ({ ...original, id: `CATEGORY-${index}`, alertNo: `EX-CATEGORY-${index}`, kind,
      contractNo: `CATEGORY-${kind}`, reminder: kind === 'MISSING_ORDER' ? original.reminder : null }))
    alerts.push({ ...original, id: 'CATEGORY-WAIT', alertNo: 'EX-CATEGORY-WAIT', kind: 'MISSING_ORDER', contractNo: 'FUTURE-WAIT',
      reminder: { ...original.reminder!, state: 'WAIT', attention: false } })
    const categories = { total: 5, missing: 1, increase: 1, decrease: 3 }
    dashboardMock.workspace.mockImplementation(async (_factory: string, filters: { kind: string }) => {
      const filtered = alerts.filter(alert => filters.kind === 'ALL'
        || (filters.kind === 'ACTIONABLE' ? ['OPEN', 'IN_PROGRESS'].includes(alert.status) && (!alert.reminder || alert.reminder.attention)
          : filters.kind === 'TIMING' ? ['MISSING_ORDER', 'NEW_ORDER'].includes(alert.kind)
          : filters.kind === 'REDUCTION' ? ['QUANTITY_DECREASE', 'SCHEDULE_CANCELLED', 'CANCELLED_AFTER_ORDER'].includes(alert.kind)
            : alert.kind === filters.kind))
      return { ...emptyDashboard(), items: filtered, total: filtered.length, reminders: filtered.slice(0, 3),
        summary: { total: filtered.length, missing: filtered.filter(alert => alert.reminder?.attention).length,
          increase: filtered.filter(alert => alert.kind === 'QUANTITY_INCREASE').length,
          decrease: filtered.filter(alert => ['QUANTITY_DECREASE', 'SCHEDULE_CANCELLED', 'CANCELLED_AFTER_ORDER'].includes(alert.kind)).length },
        category_summary: categories }
    })
    const wrapper = mountView('dashboard'); await flushPromises()
    const assertCounts = () => {
      const card = wrapper.get('[aria-label="业务排期提醒"]')
      expect(card.get('[aria-label="当前待处理"]').text()).toContain('5')
      expect(card.get('[aria-label="下单时限待处理"]').text()).toContain('1')
      expect(card.get('[aria-label="需追加"]').text()).toContain('1')
      expect(card.get('[aria-label="需减单 / 退单变化"]').text()).toContain('3')
      const firstBadge = card.get('[aria-label="当前待处理"]').element
      const firstAction = card.findAll('button').find(button => button.text() === '按提醒新建')!.element
      expect(firstBadge.compareDocumentPosition(firstAction) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    }
    assertCounts()
    expect(dashboardMock.workspace).toHaveBeenLastCalledWith('huaxing', expect.objectContaining({ kind: 'ALL', status: 'OPEN', offset: 0 }))
    await wrapper.get('[aria-label="需追加"]').trigger('click'); await flushPromises()
    expect(routerReplaceMock).toHaveBeenLastCalledWith({ query: { factory: 'huaxing', tab: 'business-alerts' } })
    expect(dashboardMock.workspace).toHaveBeenLastCalledWith('huaxing', expect.objectContaining({ kind: 'QUANTITY_INCREASE', status: 'OPEN', offset: 0 }))
    expect(wrapper.get('[data-testid="business-order-collaboration-panel"]').text()).toContain('CATEGORY-QUANTITY_INCREASE')
    expect(wrapper.get('[data-testid="business-order-collaboration-panel"]').text()).not.toContain('CATEGORY-QUANTITY_DECREASE')
    expect(wrapper.find('[aria-label="当前待处理"]').exists()).toBe(false)
    await findButton(wrapper, '返回工作看板').trigger('click'); await flushPromises()
    assertCounts()
    await wrapper.get('[aria-label="下单时限待处理"]').trigger('click'); await flushPromises()
    expect(dashboardMock.workspace).toHaveBeenLastCalledWith('huaxing', expect.objectContaining({ kind: 'TIMING', status: 'OPEN', offset: 0 }))
    expect(wrapper.get('[data-testid="business-order-collaboration-panel"]').text()).toContain('CATEGORY-MISSING_ORDER')
    await findButton(wrapper, '返回工作看板').trigger('click'); await flushPromises()
    assertCounts()
    await wrapper.get('[aria-label="需减单 / 退单变化"]').trigger('click'); await flushPromises()
    expect(dashboardMock.workspace).toHaveBeenLastCalledWith('huaxing', expect.objectContaining({ kind: 'REDUCTION', status: 'OPEN', offset: 0 }))
    const panel = wrapper.get('[data-testid="business-order-collaboration-panel"]')
    for (const kind of ['QUANTITY_DECREASE', 'SCHEDULE_CANCELLED', 'CANCELLED_AFTER_ORDER']) expect(panel.text()).toContain(`CATEGORY-${kind}`)
    expect(panel.text()).not.toContain('CATEGORY-QUANTITY_INCREASE')
    await findButton(wrapper, '返回工作看板').trigger('click'); await flushPromises()
    assertCounts()
    await wrapper.get('[aria-label="当前待处理"]').trigger('click'); await flushPromises()
    expect(dashboardMock.workspace).toHaveBeenLastCalledWith('huaxing', expect.objectContaining({ kind: 'ACTIONABLE', status: 'OPEN', offset: 0 }))
    expect(wrapper.get('[data-testid="business-order-collaboration-panel"]').text()).toContain('CATEGORY-QUANTITY_INCREASE')
    expect(wrapper.get('[data-testid="business-order-collaboration-panel"]').text()).not.toContain('FUTURE-WAIT')
    await findButton(wrapper, '返回工作看板').trigger('click'); await flushPromises()
    expect(dashboardMock.workspace).toHaveBeenLastCalledWith('huaxing', expect.objectContaining({ kind: 'ALL', status: 'OPEN', offset: 0 }))
    expect(wrapper.find('[data-testid="business-order-collaboration-panel"]').exists()).toBe(false)
    assertCounts()
    wrapper.unmount()
  })

  it('discards reminder context and workspace responses after leaving for the weekly schedule', async () => {
    routerReplaceMock.mockImplementation(async (target: { query: Record<string, string> }) => { Object.assign(routeState.query, target.query) })
    mockReceiptWorkspace([])
    const batch = mockWeeklySchedule([pendingScheduleFixture('LEAVE-REMINDER', 4, { customer_due_date: businessDateOffset(9) })])
    const evidence = await dashboardFixture('huaxing'), alert = evidence.all[0]!
    const wrapper = mountView('business-alerts'); await flushPromises()
    let releaseContext!: (value: unknown) => void
    dashboardMock.context.mockReturnValueOnce(new Promise(resolve => { releaseContext = resolve }))
    await wrapper.get(`[aria-label="按提醒新建 ${alert.alertNo}"]`).trigger('click'); await flushPromises()
    routeState.query.tab = 'weekly-check'; await flushPromises()
    expect(routeState.query.tab).toBe('weekly-check')
    releaseContext({ alert, batch, orders: [], matching_orders: [], marks: {} }); await flushPromises()
    expect(wrapper.find('[aria-label="合同号"]').exists()).toBe(false)
    expect(wrapper.get('table.weekly-schedule-table').text()).toContain('LEAVE-REMINDER')
    let releaseWorkspace!: (value: CartonDashboardWorkspace) => void
    dashboardMock.workspace.mockReturnValueOnce(new Promise(resolve => { releaseWorkspace = resolve }))
    routeState.query.tab = 'business-alerts'; await flushPromises()
    routeState.query.tab = 'weekly-check'; await flushPromises()
    releaseWorkspace({ ...emptyDashboard(), total: 99999, category_summary: { total: 99999, missing: 99999, increase: 0, decrease: 0 } }); await flushPromises()
    dashboardMock.workspace.mockResolvedValue({ ...emptyDashboard(), total: 7, category_summary: { total: 7, missing: 7, increase: 0, decrease: 0 } })
    routeState.query.tab = 'business-alerts'; await flushPromises()
    expect(wrapper.get('[data-testid="business-order-collaboration-panel"]').text()).toContain('共 7 条')
    expect(wrapper.text()).not.toContain('99999')
    wrapper.unmount()
  })

  it('discards previous-account reminder workspace and action responses', async () => {
    mockReceiptWorkspace([])
    const batch = mockWeeklySchedule([pendingScheduleFixture('ACCOUNT-REMINDER', 4, { customer_due_date: businessDateOffset(9) })])
    const evidence = await dashboardFixture('huaxing'), alert = evidence.all[0]!
    authStoreState.currentUser = { id: 'keeper-a', identity: { employment_epoch: 1 } }
    const wrapper = mountView('business-alerts'); await flushPromises()
    let releaseContext!: (value: unknown) => void
    dashboardMock.context.mockReturnValueOnce(new Promise(resolve => { releaseContext = resolve }))
    await wrapper.get(`[aria-label="按提醒新建 ${alert.alertNo}"]`).trigger('click'); await flushPromises()
    let releaseOld!: (value: CartonDashboardWorkspace) => void
    dashboardMock.workspace.mockReturnValueOnce(new Promise(resolve => { releaseOld = resolve }))
    await wrapper.findAll('button').find(button => button.text() === '刷新')!.trigger('click'); await flushPromises()
    dashboardMock.workspace.mockResolvedValue({ ...emptyDashboard(), total: 6, category_summary: { total: 6, missing: 6, increase: 0, decrease: 0 } })
    authStoreState.currentUser = { id: 'keeper-b', identity: { employment_epoch: 2 } }; await flushPromises()
    releaseContext({ alert, batch, orders: [], matching_orders: [], marks: {} })
    releaseOld({ ...emptyDashboard(), category_summary: { total: 99999, missing: 99999, increase: 0, decrease: 0 } }); await flushPromises()
    expect(wrapper.find('[aria-label="合同号"]').exists()).toBe(false)
    expect(wrapper.get('[data-testid="business-order-collaboration-panel"]').text()).toContain('共 6 条')
    expect(wrapper.text()).not.toContain('99999')
    wrapper.unmount()
  })

  it('cold-loads bounded reminder details and resets prior status and page when opening a dashboard badge or view-all', async () => {
    routerReplaceMock.mockImplementation(async (target: { query: Record<string, string> }) => { Object.assign(routeState.query, target.query) })
    mockReceiptWorkspace([])
    const source = pendingScheduleFixture('SERVER-ONLY')
    const batch = mockWeeklySchedule([source])
    const evidence = await dashboardFixture('huaxing')
    const alert = evidence.all[0]!
    cartonApiMock.listOrders.mockClear(); cartonApiMock.listImports.mockClear(); cartonApiMock.listExceptions.mockClear()
    const response = { ...emptyDashboard(), items: [alert], reminders: [alert], total: 5000, summary: { total: 5000, missing: 5000, increase: 0, decrease: 0 }, category_summary: { total: 5000, missing: 5000, increase: 0, decrease: 0 } }
    dashboardMock.workspace.mockResolvedValue(response)
    const wrapper = mountView('business-alerts'); await flushPromises()
    expect(dashboardMock.workspace).toHaveBeenCalledWith('huaxing', expect.objectContaining({ status: 'OPEN', kind: 'ACTIONABLE', offset: 0, limit: 8 }))
    expect(cartonApiMock.listOrders).not.toHaveBeenCalled()
    expect(cartonApiMock.listImports).not.toHaveBeenCalled()
    expect(cartonApiMock.listExceptions).not.toHaveBeenCalled()
    expect(cartonApiMock.listAuditEvents).not.toHaveBeenCalled()
    expect(cartonApiMock.listMovements).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('第 1 / 625 页 · 共 5000 条')
    await findButton(wrapper, '下一页提醒').trigger('click'); await flushPromises()
    expect(dashboardMock.workspace).toHaveBeenLastCalledWith('huaxing', expect.objectContaining({ offset: 8, limit: 8 }))
    expect(wrapper.text()).toContain('第 2 / 625 页')
    let release!: (v: unknown) => void
    dashboardMock.context.mockReturnValueOnce(new Promise(resolve => { release = resolve }))
    await wrapper.get(`[aria-label="按提醒新建 ${alert.alertNo}"]`).trigger('click'); await flushPromises()
    await findButton(wrapper, '下一页提醒').trigger('click'); await flushPromises()
    release({ alert, batch, orders: [], matching_orders: [], marks: {} }); await flushPromises()
    expect(wrapper.find('[aria-label="合同号"]').exists()).toBe(false)
    await wrapper.get('[aria-label="业务提醒处理状态"]').setValue('ALL')
    await wrapper.get('[aria-label="业务提醒类型"]').setValue('ALL')
    await new Promise(resolve => setTimeout(resolve, 230)); await flushPromises()
    await findButton(wrapper, '下一页提醒').trigger('click'); await flushPromises()
    expect(dashboardMock.workspace).toHaveBeenLastCalledWith('huaxing', expect.objectContaining({ status: 'ALL', kind: 'ALL', offset: 8 }))
    await findButton(wrapper, '返回工作看板').trigger('click'); await flushPromises()
    await wrapper.get('[aria-label="需追加"]').trigger('click'); await flushPromises()
    expect(routerReplaceMock).toHaveBeenLastCalledWith({ query: { factory: 'huaxing', tab: 'business-alerts' } })
    expect(dashboardMock.workspace).toHaveBeenLastCalledWith('huaxing', expect.objectContaining({ status: 'OPEN', kind: 'QUANTITY_INCREASE', offset: 0 }))
    expect(wrapper.get('[aria-label="业务提醒处理状态"]').element.value).toBe('ACTIONABLE')
    expect(wrapper.get('[aria-label="业务提醒类型"]').element.value).toBe('QUANTITY_INCREASE')
    await findButton(wrapper, '下一页提醒').trigger('click'); await flushPromises()
    await findButton(wrapper, '返回工作看板').trigger('click'); await flushPromises()
    const card = wrapper.get('[aria-label="业务排期提醒"]')
    await card.findAll('button').find(button => button.text() === '查看全部')!.trigger('click'); await flushPromises()
    expect(dashboardMock.workspace).toHaveBeenLastCalledWith('huaxing', expect.objectContaining({ status: 'OPEN', kind: 'ACTIONABLE', offset: 0 }))
    expect(wrapper.get('[aria-label="业务提醒类型"]').element.value).toBe('ACTIONABLE')
    wrapper.unmount()
  })

  it('discards an older factory business reminder response and resets filter pagination', async () => {
    mockReceiptWorkspace([])
    let release!: (v: CartonDashboardWorkspace) => void
    dashboardMock.workspace.mockReturnValueOnce(new Promise(resolve => { release = resolve }))
    const wrapper = mountView('business-alerts'); await flushPromises()
    dashboardMock.workspace.mockResolvedValue({ ...emptyDashboard('huakang-b'), category_summary: { total: 7, missing: 7, increase: 0, decrease: 0 } })
    routeState.query.factory = 'huakang-b'; await flushPromises()
    release({ ...emptyDashboard(), category_summary: { total: 99999, missing: 99999, increase: 0, decrease: 0 } }); await flushPromises()
    expect(wrapper.text()).not.toContain('99999')
    expect(dashboardMock.workspace).toHaveBeenLastCalledWith('huakang-b', expect.objectContaining({ offset: 0 }))
    await wrapper.get('input[placeholder="搜索合同 / PO / 货号 / 单据..."]').setValue('SEARCH-NEW')
    await new Promise(resolve => setTimeout(resolve, 230)); await flushPromises()
    expect(dashboardMock.workspace).toHaveBeenLastCalledWith('huakang-b', expect.objectContaining({ search: 'SEARCH-NEW', offset: 0 }))
    wrapper.unmount()
  })

  it('opens the exact reminder batch even when the latest 50 imports belong to another customer', async () => {
    mockReceiptWorkspace([])
    routerReplaceMock.mockImplementation(async (target: { query: Record<string, string> }) => { Object.assign(routeState.query, target.query) })
    const target = mockWeeklySchedule([pendingScheduleFixture('SC-EXACT-TARGET')])
    const evidence = await dashboardFixture('huaxing')
    const alert = evidence.all[0]!
    dashboardMock.workspace.mockResolvedValue(evidence.result)
    dashboardMock.batch.mockResolvedValue(target)
    authStoreMock.can.mockImplementation(((permission: string) => permission !== 'carton_procurement:import') as () => boolean)
    const newer = { ...target, id: 'NEWER-OTHER', original_filename: '其他客户排期.xlsx', parse_summary: {
      schedule_customer: { customer_code: 'OTHER', customer_name: 'OTHER' },
      rows: [pendingScheduleFixture('SC-WRONG-BATCH', 4, { schedule_customer_code: 'OTHER', schedule_customer_name: 'OTHER' })],
    } }
    cartonApiMock.listImports.mockImplementation(async (_factory: string, type: string) => type === 'WEEKLY_SCHEDULE' ? [newer] : [])
    const wrapper = mountView('business-alerts'); await flushPromises()
    await wrapper.get(`[aria-label="查看提醒 ${alert.alertNo}"]`).trigger('click'); await flushPromises()
    expect(dashboardMock.batch).toHaveBeenCalledWith('huaxing', target.id)
    expect(wrapper.get('table').text()).toContain('SC-EXACT-TARGET')
    expect(wrapper.get('table').text()).not.toContain('SC-WRONG-BATCH')
    wrapper.unmount()
  })

  it('keeps the latest split selection and ignores late results after closing or leaving', async () => {
    mockReceiptWorkspace([])
    const a = orderFixture('SPLIT-A', businessDateOffset(3)), b = orderFixture('SPLIT-B', businessDateOffset(3))
    dashboardMock.workspace.mockResolvedValue({ ...emptyDashboard(), pending_splits: [a, b], pending_split_count: 2 })
    let releaseA!: (value: CartonOrderResponse[]) => void
    let releaseB!: (value: CartonOrderResponse[]) => void
    cartonApiMock.selectedOrders.mockReturnValueOnce(new Promise(resolve => { releaseA = resolve }))
      .mockReturnValueOnce(new Promise(resolve => { releaseB = resolve }))
    const wrapper = mountView('dashboard', { CartonOrderSplitDialog: true }); await flushPromises()
    const actions = wrapper.findAll('button').filter(button => button.text() === '核对拆单')
    await actions[0]!.trigger('click'); await actions[1]!.trigger('click')
    releaseB([b]); await flushPromises()
    releaseA([a]); await flushPromises()
    expect(wrapper.getComponent({ name: 'CartonOrderSplitDialog' }).props('order').order_no).toBe('SPLIT-B')
    let afterClose!: (value: CartonOrderResponse[]) => void
    cartonApiMock.selectedOrders.mockReturnValueOnce(new Promise(resolve => { afterClose = resolve }))
    await actions[0]!.trigger('click')
    wrapper.getComponent({ name: 'CartonOrderSplitDialog' }).vm.$emit('close'); await flushPromises()
    afterClose([a]); await flushPromises()
    expect(wrapper.findComponent({ name: 'CartonOrderSplitDialog' }).exists()).toBe(false)
    let reject!: (error: Error) => void
    cartonApiMock.selectedOrders.mockReturnValueOnce(new Promise((_resolve, fail) => { reject = fail }))
    await actions[0]!.trigger('click'); routeState.query.tab = 'orders'; await flushPromises()
    reject(new Error('old split failure')); await flushPromises()
    expect(wrapper.text()).not.toContain('old split failure')
    wrapper.unmount()
  })

  it('refreshes server reminders after Shanghai midnight without uploading again', async () => {
    vi.useFakeTimers({ toFake: ['Date', 'setInterval', 'clearInterval'] })
    try {
      vi.setSystemTime(new Date('2026-10-02T15:59:30Z'))
      mockReceiptWorkspace([])
      dashboardMock.workspace.mockResolvedValue(emptyDashboard())
      const wrapper = mountView('dashboard'); await flushPromises()
      expect(dashboardMock.workspace).toHaveBeenCalledTimes(1)
      vi.advanceTimersByTime(60_000); await flushPromises()
      expect(dashboardMock.workspace).toHaveBeenCalledTimes(2)
      expect(cartonApiMock.uploadWeeklySchedule).not.toHaveBeenCalled()
      wrapper.unmount()
    } finally { vi.useRealTimers() }
  })

  it('shows the dashboard while customer discovery is pending and keeps partial-read errors through filtering', async () => {
    mockReceiptWorkspace([])
    let rejectCustomerRead!: (error: Error) => void
    cartonApiMock.listCustomers.mockReturnValueOnce(new Promise((_resolve, reject) => { rejectCustomerRead = reject }))
    dashboardMock.workspace.mockResolvedValue({ ...emptyDashboard(), pending_order_count: 27 })
    const wrapper = mountView('dashboard'); await flushPromises()
    expect(wrapper.text()).toContain('客户资料读取中')
    expect(wrapper.get('[aria-label="查看待跟进订单"]').text()).toContain('27')
    expect(wrapper.find('[aria-label="纸箱协同流程"]').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('车间领料通知')
    rejectCustomerRead(new Error('客户读取超时')); await flushPromises()
    const searches = cartonApiMock.synchronizeBusinessCustomers.mock.calls.length
    dashboardMock.workspace.mockRejectedValueOnce(new Error('看板读取超时'))
    await wrapper.get('input[placeholder="搜索合同 / PO / 货号 / 单据..."]').setValue('NEW')
    expect(wrapper.text()).toContain('业务排期提醒读取中')
    expect(wrapper.get('[aria-label="查看待跟进订单"]').text()).not.toContain('27')
    await new Promise(resolve => setTimeout(resolve, 230)); await flushPromises()
    expect(wrapper.text()).toContain('客户资料读取失败：客户读取超时')
    expect(wrapper.text()).toContain('业务排期提醒暂不可用')
    expect(wrapper.text()).not.toContain('当前没有待处理的业务排期提醒')
    expect(wrapper.get('[aria-label="看板库存数量合计"]').text()).toBe('—')
    expect(cartonApiMock.synchronizeBusinessCustomers).toHaveBeenCalledTimes(searches)
    wrapper.unmount()
  })

  it('supersedes an in-flight dashboard read after a same-scope split write', async () => {
    mockReceiptWorkspace([])
    const split = orderFixture('SPLIT-WRITE', businessDateOffset(3))
    dashboardMock.workspace.mockResolvedValue({ ...emptyDashboard(), pending_splits: [split], pending_split_count: 1 })
    cartonApiMock.selectedOrders.mockResolvedValue([split])
    const wrapper = mountView('dashboard', { CartonOrderSplitDialog: true }); await flushPromises()
    await findButton(wrapper, '核对拆单').trigger('click'); await flushPromises()
    let release!: (value: CartonDashboardWorkspace) => void
    dashboardMock.workspace.mockReturnValueOnce(new Promise(resolve => { release = resolve }))
    await findButton(wrapper, '刷新').trigger('click'); await flushPromises()
    const firstSignal = dashboardMock.workspace.mock.lastCall?.[1].signal as AbortSignal
    expect(firstSignal.aborted).toBe(false)
    dashboardMock.workspace.mockResolvedValue({ ...emptyDashboard(), pending_order_count: 37 })
    wrapper.getComponent({ name: 'CartonOrderSplitDialog' }).vm.$emit('changed'); await flushPromises()
    expect(firstSignal.aborted).toBe(true)
    expect(wrapper.get('[aria-label="查看待跟进订单"]').text()).toContain('37')
    release({ ...emptyDashboard(), pending_order_count: 99 }); await flushPromises()
    expect(wrapper.get('[aria-label="查看待跟进订单"]').text()).toContain('37')
    expect(wrapper.get('[aria-label="查看待跟进订单"]').text()).not.toContain('99')
    wrapper.unmount()
  })

  it('opens and closes the guide without changing the current workspace or posting business records', async () => {
    const wrapper = mountView('weekly-check', { CartonUsageGuide: usageGuideStub })
    await flushPromises()
    await wrapper.get('button[aria-label="打开纸箱使用教程"]').trigger('click')
    await flushPromises()
    expect(wrapper.findComponent('[data-testid="carton-usage-guide"]').props('factoryName')).toBe('华兴')
    wrapper.findComponent('[data-testid="carton-usage-guide"]').vm.$emit('close')
    await flushPromises()
    expect(wrapper.find('[data-testid="carton-usage-guide"]').exists()).toBe(false)
    expect(wrapper.get('nav[aria-label="订单管理子页面"] [aria-current="page"]').text()).toBe('排期核对与交期提醒')
    expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    expect(cartonApiMock.uploadWeeklySchedule).not.toHaveBeenCalled()
    expect(cartonApiMock.createReceipt).not.toHaveBeenCalled()
    expect(cartonApiMock.createInventoryMovement).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('opens the actual opening workspace and routes supplier receiving to the current factory', async () => {
    routerReplaceMock.mockImplementation(async (target: { query: Record<string, string> }) => {
      Object.assign(routeState.query, target.query)
    })
    const wrapper = mountView('orders', { CartonUsageGuide: usageGuideStub })
    await flushPromises()
    await wrapper.get('button[aria-label="打开纸箱使用教程"]').trigger('click')
    await flushPromises()
    wrapper.findComponent('[data-testid="carton-usage-guide"]').vm.$emit('navigate', 'opening-inventory')
    await flushPromises()
    expect(wrapper.find('input[aria-label="选择历史库存文件"]').exists()).toBe(true)
    expect(cartonApiMock.uploadHistoryInventory).not.toHaveBeenCalled()
    await wrapper.get('button[aria-label="打开纸箱使用教程"]').trigger('click')
    await flushPromises()
    routeState.query.factory = 'huadeng'
    await flushPromises()
    wrapper.findComponent('[data-testid="carton-usage-guide"]').vm.$emit('navigate', 'supplier-receiving')
    await flushPromises()
    expect(routerPushMock).toHaveBeenCalledWith({ path: '/modules/pmc-warehouse/carton-procurement', query: { factory: 'huadeng', tab: 'receipts', receipt_page: 'supplier' } })
    expect(cartonApiMock.confirmReceipt).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('opens supplier receiving from a guide opened on the dashboard', async () => {
    routerReplaceMock.mockImplementation(async (target: { query: Record<string, string> }) => {
      Object.assign(routeState.query, target.query)
    })
    const wrapper = mountView('dashboard', { CartonUsageGuide: usageGuideStub })
    await flushPromises()
    await wrapper.get('button[aria-label="打开纸箱使用教程"]').trigger('click')
    await flushPromises()
    wrapper.findComponent('[data-testid="carton-usage-guide"]').vm.$emit('navigate', 'receipts')
    await flushPromises()
    expect(wrapper.get('nav[aria-label="收料入库子页面"] [aria-current="page"]').text()).toBe('供应商发货待收')
    expect(cartonApiMock.createReceipt).not.toHaveBeenCalled()
    expect(cartonApiMock.confirmReceipt).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('keeps customer PO but exposes no offline supplement action', async () => {
    mockReceiptWorkspace([orderFixture('CT-PO-NORMAL', businessDateOffset(3))])
    const wrapper = mountView('orders'); await flushPromises()
    await openOrderMoreActions(wrapper.get('[data-order-no="CT-PO-NORMAL"]'), 'CT-PO-NORMAL')
    expect(wrapper.text()).not.toContain('补单')
    wrapper.unmount()
  })

  it('manual receipt navigation passes its guard before opening and releases the guard when returning', async () => {
    mockReceiptWorkspace([orderFixture('GUARD-RECEIPT', businessDateOffset(3), 'PENDING_SUPPLIER')])
    const navigationChecks: boolean[] = []
    const fullPath = (query: Record<string, unknown>) => '/carton?' + new URLSearchParams(Object.entries(query)
      .filter(([, value]) => value != null).map(([key, value]) => [key, String(value)])).toString()
    routerReplaceMock.mockImplementation(async (target: { query: Record<string, string> }) => {
      const allowed = guardCartonNavigation({ fullPath: fullPath(target.query) }, { fullPath: fullPath(routeState.query) })
      navigationChecks.push(allowed)
      if (!allowed) return { type: 4 }
      Object.assign(routeState.query, target.query)
    })
    const wrapper = mountView('orders', { Teleport: true })
    try {
      routeState.query.receipt_page = 'supplier'; await flushPromises()
      const away = { fullPath: '/carton?factory=huaxing&tab=inventory' }
      expect(guardCartonNavigation(away, { fullPath: fullPath(routeState.query) })).toBe(true)
      await wrapper.get('[data-order-no="GUARD-RECEIPT"] [aria-label="登记 GUARD-RECEIPT 收料"]').trigger('click')
      await flushPromises()
      expect(navigationChecks).toEqual([true])
      expect(routeState.query).toMatchObject({ tab: 'receipts', receipt_page: 'pending' })
      expect(wrapper.get('[aria-label="人工送货单号"]').exists()).toBe(true)
      expect(wrapper.findComponent(CartonActionNotice).text()).not.toContain('请先保存或关闭')
      expect(guardCartonNavigation(away, { fullPath: fullPath(routeState.query) })).toBe(false)
      await wrapper.get('[aria-label="人工送货单号"]').setValue('DN-GUARD-KEEP')
      await findButton(wrapper, '返回待收订单').trigger('click'); await flushPromises()
      expect(wrapper.find('[aria-label="人工送货单号"]').exists()).toBe(false)
      expect(guardCartonNavigation(away, { fullPath: fullPath(routeState.query) })).toBe(true)
      await wrapper.get('[aria-label="登记 GUARD-RECEIPT 收料"]').trigger('click'); await flushPromises()
      expect(wrapper.get<HTMLInputElement>('[aria-label="人工送货单号"]').element.value).toBe('DN-GUARD-KEEP')
      expect(cartonApiMock.createReceipt).not.toHaveBeenCalled()
    } finally { wrapper.unmount() }
  })

  it('manual receipt navigation does not open or change local receipt mode after route rejection', async () => {
    mockReceiptWorkspace([orderFixture('GUARD-REJECT', businessDateOffset(3), 'PENDING_SUPPLIER')])
    const checked: boolean[] = []
    routerReplaceMock.mockImplementation(async () => {
      checked.push(guardCartonNavigation({ fullPath: '/carton?tab=receipts&receipt_page=pending' }, { fullPath: '/carton?tab=orders' }))
      return { type: 4 }
    })
    const wrapper = mountView('orders', { Teleport: true })
    try {
      routeState.query.receipt_page = 'supplier'; await flushPromises()
      await wrapper.get('[aria-label="登记 GUARD-REJECT 收料"]').trigger('click'); await flushPromises()
      expect(checked).toEqual([true])
      expect(wrapper.find('[aria-label="人工送货单号"]').exists()).toBe(false)
      expect(routeState.query).toMatchObject({ tab: 'orders', receipt_page: 'supplier' })
      expect((wrapper.vm as unknown as { receiptPage: string }).receiptPage).toBe('SUPPLIER')
      expect(guardCartonNavigation({ fullPath: '/carton?tab=inventory' }, { fullPath: '/carton?tab=orders' })).toBe(true)
      expect(cartonApiMock.createReceipt).not.toHaveBeenCalled()
    } finally { wrapper.unmount() }
  })

  it.each(['success', 'failure'] as const)('manual receipt navigation ignores a late supplier lookup %s after leaving', async outcome => {
    mockReceiptWorkspace([orderFixture('GUARD-LATE', businessDateOffset(3), 'PENDING_SUPPLIER')])
    let resolve!: (value: { orders: never[]; shipments: never[] }) => void
    let reject!: (cause: Error) => void
    supplierPortalApiMock.workspace.mockReturnValueOnce(new Promise((done, fail) => { resolve = done; reject = fail }))
    const wrapper = mountView('orders', { Teleport: true })
    try {
      await flushPromises()
      await wrapper.get('[aria-label="登记 GUARD-LATE 收料"]').trigger('click')
      routeState.query.tab = 'inventory'; await flushPromises()
      routerReplaceMock.mockClear()
      if (outcome === 'success') resolve({ orders: [], shipments: [] })
      else reject(new Error('过期收料查询失败'))
      await flushPromises()
      expect(routeState.query.tab).toBe('inventory')
      expect(routerReplaceMock).not.toHaveBeenCalled()
      expect(wrapper.find('[aria-label="人工送货单号"]').exists()).toBe(false)
      expect(wrapper.findComponent(CartonActionNotice).text()).not.toContain('过期收料查询失败')
      expect(guardCartonNavigation({ fullPath: '/carton?tab=orders' }, { fullPath: '/carton?tab=inventory' })).toBe(true)
      expect(cartonApiMock.createReceipt).not.toHaveBeenCalled()
    } finally { wrapper.unmount() }
  })

    it('defaults to supplier receiving and routes an existing shipment instead of duplicating manual intake', async () => {
    mockReceiptWorkspace([orderFixture('KEEP', businessDateOffset(3), 'PENDING_SUPPLIER')])
    supplierPortalApiMock.workspace.mockResolvedValue({ orders: [], shipments: [{ id: 'SHIP-KEEP', status: 'SENT',
      lines: [{ id: 'SHIP-PAPER', order_no: 'KEEP', order_line_id: 'LINE-KEEP', quantity: '20', remaining_quantity: '20', receivable_quantity: '20' }] }] })
    const wrapper = mountView('orders'); await flushPromises()
    await findButton(wrapper, '收料入库').trigger('click'); routeState.query.tab = 'receipts'; await flushPromises()
    expect(wrapper.get('nav[aria-label="收料入库子页面"] [aria-current="page"]').text()).toBe('供应商发货待收')
    await findButton(wrapper, '待收订单（手动收料）').trigger('click'); await flushPromises()
    await wrapper.get('button[aria-label="登记 KEEP 收料"]').trigger('click'); await flushPromises()
    expect(wrapper.find('input[aria-label="人工送货单号"]').exists()).toBe(false)
    expect(routerReplaceMock).toHaveBeenLastCalledWith({ query: expect.objectContaining({ receipt_page: 'supplier', shipment: 'SHIP-KEEP' }) })
    expect(cartonApiMock.createReceipt).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('opens a fresh receipt when the selected paper was already processed and another paper is pending correction', async () => {
    const order = orderFixture('PARTIAL-MIX', businessDateOffset(3), 'PARTIALLY_RECEIVED')
    order.lines[0]!.received_quantity = '20'
    order.lines[0]!.remaining_quantity = '80'
    mockReceiptWorkspace([order])
    supplierPortalApiMock.workspace.mockResolvedValue({ orders: [], shipments: [{ id: 'SHIP-MIX', status: 'SENT', requires_correction: true, lines: [
      { id: 'POSTED-PAPER', order_no: 'PARTIAL-MIX', order_line_id: 'LINE-PARTIAL-MIX', quantity: '20', received_quantity: '20', remaining_quantity: '0', receivable_quantity: '0', reserved_quantity: '0' },
      { id: 'OTHER-PAPER', order_no: '', quantity: '30', remaining_quantity: '0', receivable_quantity: '30', reserved_quantity: '30' },
    ] }] })
    routerReplaceMock.mockImplementation(async (target: { query: Record<string, string> }) => { Object.assign(routeState.query, target.query) })
    const wrapper = mountView('orders', { Teleport: true }); await flushPromises()
    try {
      await wrapper.get('button[aria-label="登记 PARTIAL-MIX 收料"]').trigger('click'); await flushPromises()
      expect(routerReplaceMock).toHaveBeenLastCalledWith({ query: expect.objectContaining({ receipt_page: 'pending', shipment: undefined, shipment_ids: undefined }) })
      expect(wrapper.get<HTMLInputElement>('input[aria-label="人工送货单号"]').element.value).toBe('')
      expect(wrapper.text()).toContain('80')
      expect(cartonApiMock.createReceipt).not.toHaveBeenCalled()
    } finally { wrapper.unmount() }
  })

  it('passes only relevant note and paper IDs when several original notes protect the selected order', async () => {
    mockReceiptWorkspace([orderFixture('MULTI', businessDateOffset(3), 'PARTIALLY_RECEIVED')])
    const source = { order_no: 'MULTI', order_line_id: 'LINE-MULTI', quantity: '20' }
    supplierPortalApiMock.workspace.mockResolvedValue({ orders: [], shipments: [
      { id: 'NOTE-A', status: 'SENT', lines: [{ ...source, id: 'PAPER-A', remaining_quantity: '10', receivable_quantity: '10' }] },
      { id: 'NOTE-B', status: 'RECEIPT_REVERSED', lines: [{ ...source, id: 'PAPER-B', remaining_quantity: '0', receivable_quantity: '0', reserved_quantity: '12' }] },
      { id: 'UNRELATED', status: 'SENT', lines: [{ ...source, id: 'OLD-PAPER', remaining_quantity: '0', receivable_quantity: '0' },
        { id: 'UNRELATED-PAPER', order_no: 'OTHER-ORDER', remaining_quantity: '5', receivable_quantity: '5' }] },
    ] })
    routerReplaceMock.mockImplementation(async (target: { query: Record<string, string> }) => { Object.assign(routeState.query, target.query) })
    const wrapper = mountView('orders', { Teleport: true }); await flushPromises()
    try {
      await wrapper.get('button[aria-label="登记 MULTI 收料"]').trigger('click'); await flushPromises()
      expect(routerReplaceMock).toHaveBeenLastCalledWith({ query: expect.objectContaining({ receipt_page: 'supplier', shipment: undefined, shipment_ids: 'NOTE-A,NOTE-B' }) })
      expect(wrapper.getComponent({ name: 'CartonSupplierReceiving' }).props('receiptEntryPapers')).toEqual({ 'NOTE-A': ['PAPER-A'], 'NOTE-B': ['PAPER-B'] })
      expect(wrapper.find('input[aria-label="人工送货单号"]').exists()).toBe(false)
    } finally { wrapper.unmount() }
  })

  it('keeps manual receipt closed when the current original-note lookup fails', async () => {
    mockReceiptWorkspace([orderFixture('LOOKUP-FAILURE', businessDateOffset(3), 'PENDING_SUPPLIER')])
    supplierPortalApiMock.workspace.mockRejectedValue(new Error('原送货单读取失败'))
    const wrapper = mountView('orders'); await flushPromises()
    try {
      await wrapper.get('button[aria-label="登记 LOOKUP-FAILURE 收料"]').trigger('click'); await flushPromises()
      expect(wrapper.find('input[aria-label="人工送货单号"]').exists()).toBe(false)
      expect(wrapper.getComponent(CartonActionNotice).props('message')).toContain('原送货单读取失败')
      expect(cartonApiMock.createReceipt).not.toHaveBeenCalled()
    } finally { wrapper.unmount() }
  })

it('switches receipt ledgers without stacking them or discarding manual entry', async () => {
    mockReceiptWorkspace([orderFixture('KEEP', businessDateOffset(3), 'PENDING_SUPPLIER')])
    const wrapper = mountView('receipts'); await flushPromises()
    const pages = wrapper.get('nav[aria-label="收料入库子页面"]')
    expect(pages.findAll('button').map(b => b.text())).toEqual(['供应商发货待收', '待收订单（手动收料）', '收料历史'])
    expect(wrapper.find('table[aria-label="收料历史台账摘要"]').exists()).toBe(false)
    await wrapper.get('button[aria-label="登记 KEEP 收料"]').trigger('click'); await flushPromises()
    await fillAllManualReceiptPapers(wrapper)
    await wrapper.get('input[aria-label="人工送货单号"]').setValue('DN-KEEP')
    await findButton(wrapper, '返回待收订单').trigger('click'); await flushPromises()
    await pages.findAll('button')[2]!.trigger('click'); await flushPromises()
    expect(wrapper.find('table[aria-label="收料历史台账摘要"]').exists()).toBe(true)
    expect(wrapper.find('[data-receipt-order="KEEP"]').exists()).toBe(false)
    await pages.findAll('button')[0]!.trigger('click'); await flushPromises()
    expect(wrapper.find('input[aria-label="选择送货单文件"]').exists()).toBe(false)
    expect(wrapper.findComponent({ name: 'CartonSupplierReceiving' }).exists()).toBe(true)
    expect(wrapper.find('table[aria-label="收料历史台账摘要"]').exists()).toBe(false)
    await pages.findAll('button')[1]!.trigger('click'); await flushPromises()
    await wrapper.get('button[aria-label="登记 KEEP 收料"]').trigger('click'); await flushPromises()
    await fillAllManualReceiptPapers(wrapper)
    expect(wrapper.get<HTMLInputElement>('input[aria-label="人工送货单号"]').element.value).toBe('DN-KEEP')
    wrapper.unmount()
  })

  it('exposes eight grouped work areas and clearly labels the offline fallback', async () => {
    const wrapper = mountView()
    await flushPromises()

    expect(wrapper.text()).toContain('工作看板')
    expect(wrapper.text()).toContain('订单管理')
    expect(wrapper.get('nav[aria-label="纸箱采购协同功能"]').findAll('button').map(button => button.text())).toEqual(['工作看板', '订单管理', '收料入库', '库存管理', '异常处理', '月结对账', '基础资料', '操作日志'])
    expect(wrapper.text()).toContain('收料入库')
    expect(wrapper.text()).toContain('库存管理')
    expect(wrapper.text()).toContain('月结对账')
    expect(wrapper.text()).toContain('异常处理')
    expect(wrapper.text()).toContain('未连接 · 只读预览')
    expect(wrapper.text()).not.toContain('后端不可用')
    expect(wrapper.text()).not.toContain('周排期核对漏单；下周查货合同倒推纸箱最迟交货日')

    await findButton(wrapper, '订单管理').trigger('click')
    expect(routerReplaceMock).toHaveBeenCalledWith({
      query: {
        factory: 'huaxing',
        tab: 'orders',
      },
    })
  })

  it('separates missing-order checks from advance delivery reminders', async () => {
    cartonApiMock.listCustomers.mockResolvedValue([])
    cartonApiMock.listOrders.mockResolvedValue([])
    cartonApiMock.listMovements.mockResolvedValue([])
    cartonApiMock.listInventoryBalances.mockResolvedValue([])
    cartonApiMock.listClosings.mockResolvedValue([])
    cartonApiMock.listExceptions.mockResolvedValue([])
    cartonApiMock.uploadInspectionSchedule.mockResolvedValue({
      id: 'CIB-INSPECTION-1',
      factory_id: 'huaxing',
      import_type: 'INSPECTION_SCHEDULE',
      import_profile: '{"advance_days":3}',
      original_filename: '下周查货合同.xlsx',
      source_sha256: 'hash',
      status: 'REQUIRES_REVIEW',
      duplicate: false,
      parse_summary: {
        row_count: 1,
        matched_count: 1,
        issue_count: 0,
        reminder_count: 1,
        overdue_count: 0,
        due_soon_count: 0,
        rows: [{
          source_sheet: '排期',
          source_row: 2,
          reference: 'SC700145365',
          po_numbers: 'PO-001',
          customer_name: 'Dickie',
          item_no: '203302044',
          product_name: '多文盒',
          quantity: 3600,
          inspection_window: '8月10日-8月13日',
          inspection_start_date: '2026-08-10',
          required_delivery_date: '2026-08-07',
          advance_days: 3,
          days_until_delivery: 2,
          reminder_status: 'UPCOMING',
          match_status: 'MATCHED',
          order_status: 'CONFIRMED',
          order_no: 'CT-260805-006',
          suggestion: '请在 2026-08-07 前完成纸箱交货，距最迟交货日 2 天',
        }],
      },
    })

    const wrapper = mountView('weekly-check')
    await flushPromises()

    expect(wrapper.text()).toContain('下单防漏核对')
    expect(wrapper.text()).toContain('下周查货提醒')
    expect(wrapper.text()).toContain('导入业务排期')

    await findButton(wrapper, '下周查货提醒').trigger('click')
    await wrapper.get('input[aria-label="提前交货天数"]').setValue('3')
    const input = wrapper.get('input[aria-label="选择下周查货合同文件"]')
    const file = new File(['xlsx'], '下周查货合同.xlsx', {
      type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    })
    Object.defineProperty(input.element, 'files', { configurable: true, value: [file] })
    await input.trigger('change')
    await flushPromises()

    expect(cartonApiMock.uploadInspectionSchedule).toHaveBeenCalledWith('huaxing', file, 3)
    expect(wrapper.text()).toContain('最迟交货日')
    expect(wrapper.text()).toContain('2026-08-07')
    expect(wrapper.text()).toContain('待提前交货')
    expect(wrapper.text()).toContain('不会修改订单或库存')
  })

  it('highlights order due dates and sorts urgent open orders first', async () => {
    cartonApiMock.listCustomers.mockResolvedValue([])
    cartonApiMock.listOrders.mockResolvedValue([
      orderFixture('CT-FUTURE', businessDateOffset(8)),
      orderFixture('CT-COMPLETED', businessDateOffset(-5), 'COMPLETED'),
      orderFixture('CT-CANCELLED', businessDateOffset(-4), 'CANCELLED'),
      orderFixture('CT-SOON', businessDateOffset(2)),
      orderFixture('CT-OVERDUE', businessDateOffset(-2)),
    ])
    cartonApiMock.listMovements.mockResolvedValue([])
    cartonApiMock.listInventoryBalances.mockResolvedValue([])
    cartonApiMock.listClosings.mockResolvedValue([])
    cartonApiMock.listExceptions.mockResolvedValue([])

    const wrapper = mountView('orders')
    await flushPromises()

    const sort = wrapper.get<HTMLSelectElement>('select[aria-label="订单排序"]')
    expect(sort.element.value).toBe('DUE_ASC')
    expect(sort.findAll('option').map((option) => option.text())).toEqual(['交期由近到远', '交期由远到近', '下单日期最新'])
    await sort.setValue('DUE_DESC')
    await sort.setValue('DUE_ASC')
    await flushPromises()

    const summary = wrapper.get('[aria-label="订单交期提醒汇总"]')
    const filterToolbar = wrapper.get('[aria-label="订单筛选与批量操作"]')
    expect(summary.element.parentElement).toBe(filterToolbar.element.parentElement)
    expect(summary.element.nextElementSibling).toBe(filterToolbar.element)
    expect(filterToolbar.element.parentElement).toBe(wrapper.get('[aria-label="订单批量选择"]').element.parentElement)
    expect(summary.text()).toContain('逾期 1')
    expect(summary.text()).toContain('今日 0')
    expect(summary.text()).toContain('未来 3 天 1')
    expect(wrapper.get('[data-order-no="CT-OVERDUE"]').text()).toContain('已逾期 2 天')
    expect(wrapper.get('[data-order-no="CT-SOON"]').text()).toContain('剩 2 天')
    expect(wrapper.get('[data-order-no="CT-FUTURE"]').text()).toContain('距交期 8 天')
    expect(wrapper.get('[data-order-no="CT-COMPLETED"]').text()).toContain('交付已完成')
    expect(wrapper.get('[aria-label="CT-COMPLETED 到货进度"]').text()).toContain('100/100')
    expect(wrapper.get('[aria-label="CT-COMPLETED 到货进度"]').text()).toContain('已齐')
    expect(wrapper.findAll('[data-order-no]').map((card) => card.attributes('data-order-no'))).toEqual([
      'CT-OVERDUE',
      'CT-SOON',
      'CT-FUTURE',
      'CT-COMPLETED',
      'CT-CANCELLED',
    ])
  })

  it.each([
    ['PENDING', '供应商待接单', 0],
    ['PARTIAL', '供应商部分接单', 1],
    ['ACCEPTED', '供应商已接单', 2],
    ['NOT_REQUIRED', '无需供应商接单', 0],
    ['PENDING_CHANGE', '变更待生成', 0],
    ['NOT_ISSUED', '尚未发送供应商', 0],
  ])('shows current supplier acknowledgement %s independently of internal locking', async (status, label, accepted) => {
    const order = { ...orderFixture('CT-ACK', businessDateOffset(8), 'PENDING_SUPPLIER'),
      supplier_acceptance: { status, label, issue_id: 'ISSUE-ACK', document_no: 'CT-ACK-P00',
        total_line_count: 2, accepted_line_count: accepted, accepted_at: accepted ? '2026-09-28T04:00:00+00:00' : '' } }
    cartonApiMock.listCustomers.mockResolvedValue([])
    cartonApiMock.listOrders.mockResolvedValue([order])
    cartonApiMock.listMovements.mockResolvedValue([])
    cartonApiMock.listClosings.mockResolvedValue([])
    cartonApiMock.listExceptions.mockResolvedValue([])
    const wrapper = mountView('orders')
    await flushPromises()
    const card = wrapper.get('[data-order-no="CT-ACK"]')
    const acknowledgement = card.find('[aria-label="CT-ACK 供应商接单状态"]')
    if (status === 'ACCEPTED' || status === 'NOT_REQUIRED') expect(acknowledgement.exists()).toBe(false)
    else expect(acknowledgement.text()).toContain(label)
    expect(card.text()).toContain('已确认锁定')
    if (status === 'PARTIAL') expect(acknowledgement.text()).toContain('1/2')
    await card.get('[aria-label="查看 CT-ACK 完整订单明细"]').trigger('click')
    const detail = wrapper.get('[aria-label="订单供应商接单信息"]')
    expect(detail.text()).toContain(label)
    if (accepted) {
      expect(detail.text()).toContain(`已接单 ${accepted}/2 项纸品`)
      expect(detail.text()).toContain('CT-ACK-P00')
      expect(detail.text()).toContain('最近接单')
    }
    if (status === 'PENDING_CHANGE') expect(detail.text()).toContain('需要供应商重新确认')
    wrapper.unmount()
  })

  it('refreshes supplier confirmation from the order API after the supplier accepts', async () => {
    const order = { ...orderFixture('CT-ACK-REFRESH', businessDateOffset(8), 'PENDING_SUPPLIER'),
      supplier_acceptance: { status: 'PENDING', label: '供应商待接单', issue_id: 'ACK-REFRESH',
        document_no: 'CT-ACK-REFRESH-P00', total_line_count: 1, accepted_line_count: 0, accepted_at: '' } }
    cartonApiMock.listCustomers.mockResolvedValue([])
    cartonApiMock.listOrders.mockResolvedValue([order])
    cartonApiMock.listMovements.mockResolvedValue([])
    cartonApiMock.listClosings.mockResolvedValue([])
    cartonApiMock.listExceptions.mockResolvedValue([])
    const wrapper = mountView('orders')
    await flushPromises()
    expect(wrapper.get('[aria-label="CT-ACK-REFRESH 供应商接单状态"]').text()).toContain('供应商待接单')
    cartonApiMock.listOrders.mockResolvedValue([{ ...order, supplier_acceptance: {
      ...order.supplier_acceptance, status: 'ACCEPTED', label: '供应商已接单',
      accepted_line_count: 1, accepted_at: '2026-09-28T04:00:00+00:00' } }])
    await findButton(wrapper, '刷新').trigger('click')
    await flushPromises()
    expect(wrapper.find('[aria-label="CT-ACK-REFRESH 供应商接单状态"]').exists()).toBe(false)
    await wrapper.get('[aria-label="查看 CT-ACK-REFRESH 完整订单明细"]').trigger('click')
    expect(wrapper.get('[aria-label="订单供应商接单信息"]').text()).toContain('供应商已接单')
    wrapper.unmount()
  })

  it('keeps order due reminders numeric when the browser formats locale dates with slashes', async () => {
    const dueDate = businessDateOffset(3)
    cartonApiMock.listCustomers.mockResolvedValue([])
    cartonApiMock.listOrders.mockResolvedValue([orderFixture('CT-LOCALE-DATE', dueDate)])
    cartonApiMock.listMovements.mockResolvedValue([])
    cartonApiMock.listClosings.mockResolvedValue([])
    cartonApiMock.listExceptions.mockResolvedValue([])
    const localeDate = vi.spyOn(Date.prototype, 'toLocaleDateString').mockReturnValue('2026/9/23')
    let wrapper: ReturnType<typeof mountView> | undefined
    try {
      wrapper = mountView('orders')
      await flushPromises()
      expect(wrapper.get('[data-order-no="CT-LOCALE-DATE"]').text()).toContain('剩 3 天')
      expect(wrapper.text()).not.toContain('NaN 天')
    } finally {
      wrapper?.unmount()
      localeDate.mockRestore()
    }
  })

  it('filters orders by an inclusive range after consecutive calendar clicks', async () => {
    cartonApiMock.listCustomers.mockResolvedValue([])
    cartonApiMock.listOrders.mockResolvedValue([
      { ...orderFixture('CT-START', businessDateOffset(8)), order_date: businessDateOffset(3) },
      { ...orderFixture('CT-MIDDLE', businessDateOffset(8)), order_date: businessDateOffset(4) },
      { ...orderFixture('CT-END', businessDateOffset(8)), order_date: businessDateOffset(5) },
      { ...orderFixture('CT-OUTSIDE', businessDateOffset(8)), order_date: businessDateOffset(6) },
    ])
    cartonApiMock.listMovements.mockResolvedValue([])
    cartonApiMock.listInventoryBalances.mockResolvedValue([])
    cartonApiMock.listClosings.mockResolvedValue([])
    cartonApiMock.listExceptions.mockResolvedValue([])

    const wrapper = mountView('orders')
    await flushPromises()
    const dateFilter = wrapper.get('button[aria-label="订单下单日期筛选"]')
    await dateFilter.trigger('click')
    await flushPromises()
    await clickCalendarDate(wrapper, businessDateOffset(3))
    expect(wrapper.text()).toContain('请选择结束日期')
    expect(wrapper.findAll('[data-order-no]')).toHaveLength(4)
    await clickCalendarDate(wrapper, businessDateOffset(5))
    expect(wrapper.find('[data-testid="date-range-calendar"]').exists()).toBe(false)
    expect(wrapper.findAll('[data-order-no]').map((card) => card.attributes('data-order-no')).sort()).toEqual([
      'CT-END', 'CT-MIDDLE', 'CT-START',
    ])
    expect(dateFilter.text()).toContain(`${businessDateOffset(3)} 至 ${businessDateOffset(5)}`)

    await dateFilter.trigger('click')
    await flushPromises()
    await clickCalendarDate(wrapper, businessDateOffset(4))
    await dateFilter.trigger('click')
    await flushPromises()
    expect(wrapper.findAll('[data-order-no]')).toHaveLength(3)
    expect(dateFilter.text()).toContain(`${businessDateOffset(3)} 至 ${businessDateOffset(5)}`)

    await dateFilter.trigger('click')
    await flushPromises()
    await clickCalendarDate(wrapper, businessDateOffset(4))
    await clickCalendarDate(wrapper, businessDateOffset(4))
    expect(wrapper.findAll('[data-order-no]').map((card) => card.attributes('data-order-no'))).toEqual(['CT-MIDDLE'])
    await dateFilter.trigger('click')
    await flushPromises()
    await findButton(wrapper, '清除日期').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('[data-order-no]')).toHaveLength(4)
    expect(wrapper.find('[data-testid="date-range-calendar"]').exists()).toBe(false)
    expect(dateFilter.text()).toContain('选择日期范围')
  })

  it('places an enlarged bulk selector directly above enlarged order selectors', async () => {
    mockReceiptWorkspace([orderFixture('CT-SELECTOR', businessDateOffset(3))])
    const wrapper = mountView('orders')
    await flushPromises()

    const selectionToolbar = wrapper.get('[aria-label="订单批量选择"]')
    const firstOrder = wrapper.get('[data-order-no]')
    const selectAll = wrapper.get('input[aria-label="全选当前订单结果"]')
    const orderSelector = firstOrder.get('input[aria-label^="选择订单 "]')

    expect(selectionToolbar.element.nextElementSibling).toBe(firstOrder.element)
    expect(selectionToolbar.get('.order-ledger-grid').exists()).toBe(true)
    expect(firstOrder.get('.order-ledger-grid').exists()).toBe(true)
    expect(selectAll.classes()).toContain('size-5')
    expect(orderSelector.classes()).toContain('size-5')
    expect(orderSelector.element.parentElement?.tagName).toBe('DIV')
  })

  it('derives the plan due date from the customer due date and warns on short lead time', async () => {
    mockReceiptWorkspace([])
    const wrapper = mountView('orders')
    await flushPromises()
    await openNewRegularOrder(wrapper)
    expect((wrapper.get('input[aria-label="订单客户"]').element as HTMLInputElement).value).toBe('')
    await wrapper.get('input[aria-label="订单客户"]').trigger('focus')
    await wrapper.get('[aria-label="选择客户 Dickie"]').trigger('click')

    const orderDate = wrapper.get('input[aria-label="下单日期"]')
    const customerDueDate = wrapper.get('input[aria-label="客户交期"]')
    const planDueDate = wrapper.get('input[aria-label="计划交期"]')
    expect(planDueDate.attributes('readonly')).toBeUndefined()
    expect(wrapper.text()).toContain('默认按客户交期减')

    await customerDueDate.setValue(dateOffsetFrom((orderDate.element as HTMLInputElement).value, 10))
    expect((planDueDate.element as HTMLInputElement).value).toBe(
      dateOffsetFrom((orderDate.element as HTMLInputElement).value, 7),
    )
    expect(wrapper.text()).not.toContain('不足默认 3 天安全提前量')

    await customerDueDate.setValue(dateOffsetFrom((orderDate.element as HTMLInputElement).value, 1))
    expect((planDueDate.element as HTMLInputElement).value).toBe((orderDate.element as HTMLInputElement).value)
    expect(wrapper.get('[role="alert"]').text()).toContain('不足默认 3 天安全提前量')
  })

  it('preserves the manual flag in a saved new-order draft', async () => {
    authStoreState.currentUser = { id: 'MANUAL-DRAFT', identity: { employment_epoch: 1 } }
    mockReceiptWorkspace([])
    const wrapper = mountView('orders'); await flushPromises()
    try {
      await openNewRegularOrder(wrapper)
      const date = wrapper.get<HTMLInputElement>('[aria-label="下单日期"]').element.value
      await wrapper.get('[aria-label="客户交期"]').setValue(dateOffsetFrom(date, 10))
      await wrapper.get('[aria-label="计划交期"]').setValue(dateOffsetFrom(date, 3))
      await findButton(wrapper, '保存草稿并离开').trigger('click')
      const draft = readOrderDraft(window.localStorage, { userId: 'MANUAL-DRAFT', employmentEpoch: 1, factoryId: 'huaxing' })
      expect(draft?.form.dueDate).toBe(dateOffsetFrom(date, 3))
      expect(draft?.form.planDateManual).toBe(true)
    } finally { wrapper.unmount() }
  })
  it('preserves the manually entered date after resuming a draft', async () => {
    authStoreState.currentUser = { id: 'MANUAL-DRAFT', identity: { employment_epoch: 1 } }
    mockReceiptWorkspace([])
    const wrapper = mountView('orders'); await flushPromises()
    try {
      await openNewRegularOrder(wrapper)
      const date = wrapper.get<HTMLInputElement>('[aria-label="下单日期"]').element.value
      await wrapper.get('[aria-label="客户交期"]').setValue(dateOffsetFrom(date, 10))
      await wrapper.get('[aria-label="计划交期"]').setValue(dateOffsetFrom(date, 3))
      await findButton(wrapper, '保存草稿并离开').trigger('click')
      await openNewRegularOrder(wrapper)
      await wrapper.get('[aria-label="继续上次新建订单草稿"]').trigger('click')
      await flushPromises()
      expect(wrapper.get<HTMLInputElement>('[aria-label="计划交期"]').element.value).toBe(dateOffsetFrom(date, 3))
      await wrapper.get('[aria-label="客户交期"]').setValue(dateOffsetFrom(date, 12))
      expect(wrapper.get<HTMLInputElement>('[aria-label="计划交期"]').element.value).toBe(dateOffsetFrom(date, 3))
    } finally { wrapper.unmount() }
  })
  it('identifies each replenishment promise by B document and acknowledges its own evidence', async () => {
    mockReceiptWorkspace([])
    const base = { source_kind: 'REPLENISHMENT', document_no: 'PO-B01', order_no: 'ORDER-1',
      packaging_type: '外箱', customer_name: '客户甲', planned_date: '2026-10-20', promised_date: '2026-10-28' }
    cartonApiMock.supplierPromiseNotices.mockResolvedValue({
      late: [{ ...base, key: 'B_LATE:EVENT-1', difference_days: 8 },
        { ...base, document_no: 'PO-B02', key: 'B_LATE:EVENT-2', difference_days: 8 }],
      changes: [{ ...base, id: 'EVENT-1', previous_promised_date: '2026-10-25' }],
      acknowledged: [], total: 3, has_more: false,
    })
    const wrapper = mountView('dashboard'); await flushPromises()
    try {
      const panel = wrapper.get('[aria-label="供应商变更通知"]')
      await panel.get('[aria-controls="dashboard-supplier-change-content"]').trigger('click')
      expect(panel.text()).toContain('补单 PO-B01')
      expect(panel.text()).toContain('补单 PO-B02')
      expect(panel.text()).toContain('计划 2026-10-20，承诺 2026-10-28')
      expect(panel.text()).toContain('从 2026-10-25 改到 2026-10-28')
      expect(panel.text()).not.toContain('筛选普通订单承诺晚于计划')
      cartonApiMock.supplierPromiseNotices.mockResolvedValue({ late: [], changes: [], acknowledged: [], total: 0, has_more: false })
      await panel.findAll('button').find(button => button.text() === '确认收到')!.trigger('click'); await flushPromises()
      expect(cartonApiMock.acknowledgePromiseNotice).toHaveBeenLastCalledWith('huaxing', 'B_LATE:EVENT-1')
      expect(panel.text()).not.toContain('补单 PO-B01')
    } finally { wrapper.unmount() }
  })

  it('shows the complete promise count and reloads pending pagination after acknowledgement', async () => {
    mockReceiptWorkspace([])
    const acknowledged = new Set<string>()
    const rows = Array.from({ length: 21 }, (_, index) => ({ id: `CHANGE-${index + 1}`,
      key: `CHANGE:CHANGE-${index + 1}`, order_no: `ORDER-${index + 1}`, packaging_type: '外箱',
      previous_promised_date: '2026-10-20', promised_date: '2026-10-30' }))
    cartonApiMock.supplierPromiseNotices.mockImplementation(async (_factory, limit, offset) => {
      const pending = rows.filter(row => !acknowledged.has(row.key))
      return { late: [], changes: pending.slice(offset, offset + limit), acknowledged: [...acknowledged],
        total: pending.length, has_more: offset + limit < pending.length }
    })
    cartonApiMock.acknowledgePromiseNotice.mockImplementation(async (_factory, key) => { acknowledged.add(key) })
    const wrapper = mountView('dashboard'); await flushPromises()
    try {
      const panel = wrapper.get('[aria-label="供应商变更通知"]')
      await panel.get('[aria-controls="dashboard-supplier-change-content"]').trigger('click')
      expect(panel.text()).toContain('承诺与改期 · 21 项待确认收到')
      expect(panel.findAll('button').filter(button => button.text() === '确认收到')).toHaveLength(20)
      await findButton(wrapper, '加载更多承诺与改期提醒').trigger('click'); await flushPromises()
      expect(cartonApiMock.supplierPromiseNotices).toHaveBeenLastCalledWith('huaxing', 20, 20)
      expect(panel.findAll('button').filter(button => button.text() === '确认收到')).toHaveLength(21)
      await panel.findAll('button').find(button => button.text() === '确认收到')!.trigger('click'); await flushPromises()
      expect(cartonApiMock.supplierPromiseNotices).toHaveBeenLastCalledWith('huaxing', 20, 0)
      expect(panel.text()).toContain('承诺与改期 · 20 项待确认收到')
      expect(panel.text()).toContain('ORDER-21')
      expect(panel.findAll('button').filter(button => button.text() === '确认收到')).toHaveLength(20)
    } finally { wrapper.unmount() }
  })

  it('keeps a manually changed plan date when the customer date changes afterwards', async () => {
    mockReceiptWorkspace([])
    cartonApiMock.listCustomers.mockResolvedValue([{ customer_code: 'DICKIE', customer_name: 'Dickie', factory_id: 'huaxing', status: 'ACTIVE' }])
    const wrapper = mountView('orders')
    await flushPromises()
    await openNewRegularOrder(wrapper)
    await wrapper.get('input[aria-label="订单客户"]').trigger('focus')
    await wrapper.get('[aria-label="选择客户 Dickie"]').trigger('click')
    const orderDate = wrapper.get<HTMLInputElement>('input[aria-label="下单日期"]').element.value
    const customerDueDate = wrapper.get('input[aria-label="客户交期"]')
    const planDueDate = wrapper.get('input[aria-label="计划交期"]')
    await customerDueDate.setValue(dateOffsetFrom(orderDate, 10))
    expect((planDueDate.element as HTMLInputElement).value).toBe(dateOffsetFrom(orderDate, 7))
    await planDueDate.setValue(dateOffsetFrom(orderDate, 3))
    await customerDueDate.setValue(dateOffsetFrom(orderDate, 12))
    expect((planDueDate.element as HTMLInputElement).value).toBe(dateOffsetFrom(orderDate, 3))
    expect(wrapper.text()).toContain('已手动调整')
    wrapper.unmount()
  })

  it.each(['CONFIRMED', 'PENDING_SUPPLIER', 'PARTIALLY_RECEIVED', 'COMPLETED', 'CANCELLED'] as const)('keeps rush action only on open orders: %s', async status => {
    const order = {
      ...orderFixture('CT-RUSH-001', businessDateOffset(5), status),
      rush: true, rush_reason: '客户临时确认', rush_acknowledged: false,
    }
    mockReceiptWorkspace([order])
    const wrapper = mountView('orders')
    await flushPromises()
    const card = wrapper.get('[data-order-no="CT-RUSH-001"]')
    expect(card.text()).toContain('急单')
    expect(card.text()).toContain('客户临时确认')
    expect(card.text()).toContain('待供应商确认')
    await openOrderMoreActions(card, 'CT-RUSH-001')
    if (status === 'COMPLETED' || status === 'CANCELLED') {
      expect(wrapper.findAll('button').some(button => button.text() === '催货（急单）')).toBe(false)
      expect(wrapper.find('[data-testid="rush-order-overlay"]').exists()).toBe(false)
      wrapper.unmount(); return
    }
    await findButton(wrapper, '催货（急单）').trigger('click')
    await flushPromises()
    const dialog = wrapper.get('[data-testid="rush-order-overlay"]')
    expect(dialog.text()).toContain('取消催货标记')
    expect(dialog.text()).toContain('客户临时确认')
    wrapper.unmount()
  })

  it('groups cartons by packaging type and the original purchase unit', async () => {
    const order = orderFixture('CT-ORIGINAL-UNIT', businessDateOffset(5))
    order.lines.push({ ...order.lines[0]!, id: 'LINE-BOX-UNIT', line_no: 2, unit: '箱', required_quantity: '5', remaining_quantity: '5' })
    mockReceiptWorkspace([order])
    const wrapper = mountView('orders')
    try {
      await flushPromises()
      const papers = wrapper.get('[aria-label="CT-ORIGINAL-UNIT 纸品明细"]')
      expect(papers.text()).toContain('外箱 100个')
      expect(papers.text()).toContain('外箱 5箱')
    } finally {
      wrapper.unmount()
    }
  })

  it('groups multiple paper items under one contract and keeps paper quality separate from specification', async () => {
    const order = orderFixture('CT-260805-006', '2026-08-12')
    order.order_date = '2026-08-05'
    order.contract_no = 'SC700145365'
    order.item_no = '203302044'
    order.lines = ([
      ['外箱', '30', '个'],
      ['内箱', '120', '个'],
      ['滑板纸', '3600', '张'],
      ['卡纸', '3600', '张'],
    ] as const).map(([packaging, quantity, unit], index) => ({
      ...order.lines[0]!, id: `LINE-${index + 1}`, line_no: index + 1,
      packaging_type: packaging, required_quantity: quantity, remaining_quantity: quantity, unit: unit,
    }))
    mockReceiptWorkspace([order])
    const wrapper = mountView('orders')
    await flushPromises()

    expect(wrapper.findAll('select[aria-label="客户筛选"]')).toHaveLength(1)
    expect(wrapper.get('[aria-label="订单筛选与批量操作"]').find('select[aria-label="客户筛选"]').exists()).toBe(true)
    const filters = wrapper.get('[aria-label="订单筛选与批量操作"]')
    for (const label of ['订单类型筛选', '客户筛选', '订单状态筛选']) {
      expect(filters.get(`[aria-label="${label}"]`).element.closest('details'), label).toBeNull()
    }


    const firstOrder = wrapper.get('[data-order-no="CT-260805-006"]')
    expect(firstOrder.text()).not.toContain('CT-260805-006')
    expect(firstOrder.text()).toContain('08/05')
    expect(firstOrder.text()).not.toContain('2026-08-05')
    expect(wrapper.get('[aria-label="订单批量选择"]').text()).toContain('纸品明细')
    expect(wrapper.get('[aria-label="订单批量选择"]').text()).not.toContain('产品数量')
    const materialSummary = firstOrder.get('[aria-label="CT-260805-006 纸品明细"]')
    expect(materialSummary.text()).toContain('纸品合计 7,350 件')
    expect(materialSummary.text()).toContain('外箱 30个')
    expect(materialSummary.text()).toContain('内箱 120个')
    expect(materialSummary.text()).toContain('滑板纸 3,600张')
    expect(materialSummary.text()).toContain('卡纸 3,600张')
    const arrivalProgress = firstOrder.get('[aria-label="CT-260805-006 到货进度"]')
    expect(arrivalProgress.text()).toContain('0/7,350')
    expect(arrivalProgress.text()).toContain('待 7,350 件')
    const detailButton = firstOrder.get('[aria-label="CT-260805-006 操作"]').get('button[aria-label="查看 CT-260805-006 完整订单明细"]')
    expect(detailButton.text()).toBe('明细')
    expect(detailButton.attributes('title')).toContain('悬停预览完整明细')
    const actionGroup = firstOrder.get('[aria-label="CT-260805-006 操作"]').get('div')
    expect(actionGroup.classes()).toContain('justify-start')
    expect(actionGroup.classes()).toContain('gap-1')
    expect((detailButton.element as HTMLButtonElement).disabled).toBe(false)
    expect(detailButton.classes()).toContain('col-start-3')
    expect(firstOrder.find('[aria-label="CT-260805-006 展开纸品明细"]').exists()).toBe(false)
    await detailButton.trigger('mouseenter')
    expect(wrapper.get('[data-testid="order-detail-overlay"]').classes()).toContain('pointer-events-none')
    expect(wrapper.text()).toContain('悬停预览 · 单击明细可固定')
    await detailButton.trigger('mouseleave')
    expect(wrapper.find('[data-testid="order-detail-overlay"]').exists()).toBe(false)
    await detailButton.trigger('click')
    await detailButton.trigger('mouseleave')
    expect(wrapper.get('[data-testid="order-detail-overlay"]').classes()).toContain('pointer-events-auto')
    expect(wrapper.get('[role="dialog"]').attributes('aria-modal')).toBe('true')
    expect(wrapper.text()).toContain('已固定显示')
    expect(wrapper.text()).toContain('订单明细 — SC700145365 / 203302044')
    expect(wrapper.text()).toContain('共 4 项纸品')
    expect(wrapper.text()).toContain('纸品类型')
    expect(wrapper.text()).toContain('纸质')
    expect(wrapper.text()).toContain('规格')
    expect(wrapper.text()).toContain('每箱个数')
    expect(wrapper.text()).toContain('纸品数量')
    expect(wrapper.text()).toContain('已入库')
    expect(wrapper.text()).toContain('待入库')
    expect(wrapper.text()).toContain('入库进度')
    expect(wrapper.text()).toContain('滑板纸')
    expect(wrapper.text()).toContain('卡纸')
    await wrapper.get('button[aria-label="关闭订单明细"]').trigger('click')

    mockReceiptWorkspace([])
    await findButton(wrapper, '刷新').trigger('click'); await flushPromises()
    await openNewRegularOrder(wrapper)
    expect((wrapper.get('input[aria-label="订单客户"]').element as HTMLInputElement).value).toBe('')
    await wrapper.get('input[aria-label="订单客户"]').trigger('focus')
    await wrapper.get('[aria-label="选择客户 Dickie"]').trigger('click')
    expect(wrapper.get('input[aria-label="纸箱供应商"]').attributes('disabled')).toBeDefined()
    await wrapper.get('input[aria-label="合同号"]').setValue('SC-DEMO-001')
    await wrapper.get('input[aria-label="客户 PO"]').setValue('PO-CUSTOMER-001')
    await wrapper.get('input[aria-label="货号"]').setValue('203399999')
    await wrapper.get('input[aria-label="产品名称"]').setValue('新产品')
    for (const label of ['纸品类型 1', '纸质 1', '规格 1']) expect(wrapper.get<HTMLInputElement>(`input[aria-label="${label}"]`).element.value).toBe('')
    await wrapper.get('input[aria-label="纸品类型 1"]').setValue('外箱')
    await wrapper.get('input[aria-label="纸质 1"]').setValue('A33+B')
    await wrapper.get('input[aria-label="规格 1"]').setValue('30 × 20 × 15 cm')
    expect((wrapper.get('input[aria-label=\"纸箱数量 1\"]').element as HTMLInputElement).value).toBe('0')
    await wrapper.get('input[aria-label="订单数量"]').setValue('3601')
    expect((wrapper.get('input[aria-label=\"纸箱数量 1\"]').element as HTMLInputElement).value).toBe('31')
    await wrapper.get('input[aria-label="订单数量"]').setValue('3600')
    await wrapper.get('input[aria-label="客户交期"]').setValue(businessDateOffset(8))
    expect((wrapper.get('input[aria-label="计划交期"]').element as HTMLInputElement).value).toBe(businessDateOffset(5))
    await findButton(wrapper, '新增纸品明细').trigger('click')
    expect(wrapper.get<HTMLInputElement>('input[aria-label="纸品类型 2"]').element.value).toBe('')
    await wrapper.get('input[aria-label="纸品类型 2"]').setValue('滑板纸')
    await wrapper.get('input[aria-label="纸质 2"]').setValue('A9A')
    await wrapper.get('input[aria-label="规格 2"]').setValue('29 × 19')
    await wrapper.get('[aria-label="纸品尺寸单位 2"]').setValue('mm')
    await wrapper.get('input[aria-label="每箱个数 2"]').setValue('2')
    expect((wrapper.get('input[aria-label=\"纸箱数量 2\"]').element as HTMLInputElement).value).toBe('1800')
    await wrapper.get('select[aria-label="数量计算 2"]').setValue('PER_CARTON')
    await wrapper.get('input[aria-label="每箱配套用量 2"]').setValue('3')
    expect(wrapper.get<HTMLInputElement>('input[aria-label="纸箱数量 2"]').element.value).toBe('90')
    await wrapper.get('input[aria-label="纸箱数量 2"]').setValue('100')
    await wrapper.get('input[aria-label="订单数量"]').setValue('4800')
    expect(wrapper.get<HTMLInputElement>('input[aria-label="纸箱数量 2"]').element.value).toBe('100')
    await findButton(wrapper, '恢复自动').trigger('click')
    expect(wrapper.get<HTMLInputElement>('input[aria-label="纸箱数量 2"]').element.value).toBe('120')
    await wrapper.get('select[aria-label="数量计算 2"]').setValue('PACKING')
    await wrapper.get('input[aria-label="订单数量"]').setValue('3600')

    await wrapper.get('[data-testid="order-form-overlay"]').trigger('click')
    expect((wrapper.get('input[aria-label="合同号"]').element as HTMLInputElement).value).toBe('SC-DEMO-001')
    expect((wrapper.get('input[aria-label="纸质 2"]').element as HTMLInputElement).value).toBe('A9A')
    await wrapper.get('form').trigger('submit')
    await flushPromises()

    expect(wrapper.text()).toContain('SC-DEMO-001')
    expect(wrapper.text()).toContain('203399999')
    const createdOrder = wrapper.get('[data-order-no="CT-260805-ABC123"]')
    await createdOrder.get('button[aria-label="查看 CT-260805-ABC123 完整订单明细"]').trigger('click')
    expect(wrapper.text()).toContain('共 2 项纸品')
    expect(wrapper.text()).toContain('A9A')
    await wrapper.get('button[aria-label="关闭订单明细"]').trigger('click')
    expect(cartonApiMock.createOrder).toHaveBeenCalledWith(expect.objectContaining({
      status: 'CONFIRMED', customer_po: 'PO-CUSTOMER-001',
      lines: [expect.objectContaining({ dimension_unit: 'cm' }),
        expect.objectContaining({ specification: '29 × 19', dimension_unit: 'mm' })],
    }))
    expect(wrapper.text()).toContain('已进入待发送')
    expect(wrapper.text()).toContain('含 2 条纸品明细')
    expect(wrapper.text()).toContain('发送给供应商前仍可修改、追加或取消')

    expect(createdOrder.find('button[aria-label="管理 CT-260805-ABC123 采购单"]').exists()).toBe(false)
    await openOrderMoreActions(wrapper.get('[data-order-no="CT-260805-ABC123"]'), 'CT-260805-ABC123')
    await wrapper.get('[role="group"][aria-label="订单资料"] button[aria-label="管理 CT-260805-ABC123 采购单"]').trigger('click')
    await flushPromises()
    await findButton(wrapper, '导出累计参考').trigger('click')
    await flushPromises()
    expect(cartonApiMock.exportPurchaseOrder).toHaveBeenCalledWith('huaxing', 'CT-260805-ABC123')
    expect(wrapper.text()).toContain('CT-260805-ABC123 采购单已生成并开始下载')
  })

  it('refreshes a colleague grant before choosing a customer in an already-open order', async () => {
    mockReceiptWorkspace([])
    vi.spyOn(cartonMasterApi, 'get').mockResolvedValue(emptyMaster())
    const scope = { can_manage: false, unrestricted: false, own_customer_codes: [], blocked_customer_codes: ['DICKIE'], users: [], customers: [] }
    vi.mocked(cartonCustomerResponsibilitiesApi.get).mockResolvedValue(scope)
    const wrapper = mountView('orders')
    try {
      await flushPromises()
      await openNewRegularOrder(wrapper); await flushPromises()
      // Another employee authorizes this already-open form; IAM is unchanged.
      vi.mocked(cartonCustomerResponsibilitiesApi.get).mockResolvedValue({ ...scope, own_customer_codes: ['DICKIE'], blocked_customer_codes: [] })
      await wrapper.get('[aria-label="订单客户"]').trigger('focus'); await flushPromises()
      await wrapper.get('[aria-label="订单客户"]').setValue('Dickie')
      await wrapper.get('[aria-label="订单客户"]').trigger('focusout')
      expect(wrapper.findComponent({ name: 'CartonCustomerPicker' }).props('modelValue')).toBe('DICKIE')
      await wrapper.get('[aria-label="合同号"]').setValue('GRANTED-ORDER')
      await wrapper.get('[aria-label="货号"]').setValue('ITEM-GRANTED')
      await wrapper.get('[aria-label="产品名称"]').setValue('测试产品')
      await wrapper.get('[aria-label="订单数量"]').setValue('100')
      await wrapper.get('[aria-label="客户交期"]').setValue(businessDateOffset(8))
      await wrapper.get('[aria-label="纸品类型 1"]').setValue('外箱')
      await wrapper.get('[aria-label="纸质 1"]').setValue('K3K')
      await wrapper.get('[aria-label="规格 1"]').setValue('30*20*15')
      await wrapper.get('[data-testid="order-form-overlay"] form').trigger('submit'); await flushPromises()
      expect(cartonApiMock.createOrder).toHaveBeenCalledWith(expect.objectContaining({ customer_code: 'DICKIE', contract_no: 'GRANTED-ORDER' }))
    } finally { wrapper.unmount() }
  })

  it('refreshes responsibility inside an open draft and rejects revoked or unavailable grants', async () => {
    mockReceiptWorkspace([])
    vi.spyOn(cartonMasterApi, 'get').mockResolvedValue(emptyMaster())
    const scope = { can_manage: false, unrestricted: false, own_customer_codes: ['DICKIE'], blocked_customer_codes: [], users: [], customers: [] }
    vi.mocked(cartonCustomerResponsibilitiesApi.get).mockResolvedValue(scope)
    const wrapper = mountView('orders')
    try {
      await flushPromises()
      await openNewRegularOrder(wrapper); await flushPromises()
      await wrapper.get('[aria-label="订单客户"]').setValue('Dickie')
      await wrapper.get('[aria-label="订单客户"]').trigger('focusout')
      await wrapper.get('[aria-label="合同号"]').setValue('KEEP-DRAFT')
      vi.mocked(cartonCustomerResponsibilitiesApi.get).mockResolvedValue({ ...scope, own_customer_codes: [], blocked_customer_codes: ['DICKIE'] })
      expect(wrapper.find('[aria-label="刷新订单客户授权"]').exists()).toBe(false)
      await wrapper.get('[aria-label="订单客户"]').trigger('focus'); await flushPromises()
      expect(wrapper.get<HTMLInputElement>('[aria-label="合同号"]').element.value).toBe('KEEP-DRAFT')
      await wrapper.get('[data-testid="order-form-overlay"] form').trigger('submit'); await flushPromises()
      expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
      expect(wrapper.get('[data-testid="order-save-feedback"]').text()).toContain('授权')
      vi.mocked(cartonCustomerResponsibilitiesApi.get).mockRejectedValueOnce(new Error('授权服务暂不可用'))
      await wrapper.get('[aria-label="订单客户"]').trigger('focus'); await flushPromises()
      expect(wrapper.text()).toContain('客户责任范围读取失败：授权服务暂不可用')
      await wrapper.get('[data-testid="order-form-overlay"] form').trigger('submit'); await flushPromises()
      expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    } finally { wrapper.unmount() }
  })

  it('does not offer to recreate an existing customer excluded by responsibility', async () => {
    mockReceiptWorkspace([])
    vi.spyOn(cartonMasterApi, 'get').mockResolvedValue({ ...emptyMaster(), can_manage: true })
    vi.mocked(cartonCustomerResponsibilitiesApi.get).mockResolvedValue({ can_manage: false, unrestricted: false, own_customer_codes: [], blocked_customer_codes: ['DICKIE'], users: [], customers: [] })
    const wrapper = mountView('orders')
    try {
      await flushPromises()
      await openNewRegularOrder(wrapper); await flushPromises()
      await wrapper.get('[aria-label="订单客户"]').setValue('Dickie')
      expect(wrapper.get('[aria-label="客户候选"]').text()).toContain('已有此客户')
      expect(wrapper.get('[aria-label="客户候选"]').text()).not.toContain('新增客户：')
      expect(wrapper.find('[aria-label="选择客户 Dickie"]').exists()).toBe(false)
    } finally { wrapper.unmount() }
  })

  it('blocks saving during a window-return authorization check and ignores its late result after a factory change', async () => {
    mockReceiptWorkspace([])
    vi.spyOn(cartonMasterApi, 'get').mockResolvedValue(emptyMaster())
    const scope = { can_manage: false, unrestricted: false, own_customer_codes: ['DICKIE'], blocked_customer_codes: [], users: [], customers: [] }
    vi.mocked(cartonCustomerResponsibilitiesApi.get).mockResolvedValue(scope)
    const wrapper = mountView('orders')
    try {
      await flushPromises()
      await openNewRegularOrder(wrapper); await flushPromises()
      await wrapper.get('[aria-label="订单客户"]').setValue('Dickie')
      await wrapper.get('[aria-label="订单客户"]').trigger('focusout')
      let finish!: (value: typeof scope) => void
      const pending = new Promise<typeof scope>(resolve => { finish = resolve })
      vi.mocked(cartonCustomerResponsibilitiesApi.get).mockReturnValue(pending)
      window.dispatchEvent(new Event('focus')); await flushPromises()
      expect(wrapper.get('[data-testid="order-form-overlay"]').text()).toContain('正在核对客户授权')
      await wrapper.get('[data-testid="order-form-overlay"] form').trigger('submit'); await flushPromises()
      expect(wrapper.get('[data-testid="order-save-feedback"]').text()).toContain('正在核对客户授权')
      expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
      vi.mocked(cartonCustomerResponsibilitiesApi.get).mockResolvedValue({ ...scope, own_customer_codes: [], blocked_customer_codes: ['DICKIE'] })
      routeState.query.factory = 'huadeng'; await flushPromises()
      finish(scope); await flushPromises()
      expect(wrapper.find('[data-testid="order-form-overlay"]').exists()).toBe(false)
      await openNewRegularOrder(wrapper); await flushPromises()
      expect(wrapper.findComponent({ name: 'CartonCustomerPicker' }).props('customers')).toEqual([])
      await wrapper.get('[aria-label="订单客户"]').setValue('Dickie')
      expect(wrapper.find('[aria-label="选择客户 Dickie"]').exists()).toBe(false)
      expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    } finally { wrapper.unmount() }
  })

  it('keeps incomplete new-order drafts after closing, unloading and refreshing, without creating an order', async () => {
    authStoreState.currentUser = { id: 'DRAFT-USER', identity: { employment_epoch: 1 } }
    mockReceiptWorkspace([])
    const context = { userId: 'DRAFT-USER', employmentEpoch: 1, factoryId: 'huaxing' }
    let wrapper = mountView('orders'); await flushPromises()
    await openNewRegularOrder(wrapper)
    await wrapper.get('[aria-label="关闭新建订单"]').trigger('click')
    expect(window.localStorage.getItem(orderDraftKey(context))).toBeNull()
    await openNewRegularOrder(wrapper)
    await wrapper.get('[aria-label="合同号"]').setValue('SC-UNFINISHED')
    await wrapper.get('[aria-label="订单客户"]').setValue('客户资料待核对')
    await wrapper.get('[aria-label="客户 PO"]').setValue('PO-DRAFT')
    await wrapper.get('[aria-label="规格 1"]').setValue('30*20*15')
    await wrapper.get('[aria-label="纸品每箱净重 1"]').setValue('0')
    await wrapper.get('[aria-label="订单备注"]').setValue('尚未核对客户，留待补齐')
    await findButton(wrapper, '保存草稿并离开').trigger('click')
    expect(wrapper.find('[data-testid="order-form-overlay"]').exists()).toBe(false)
    await openNewRegularOrder(wrapper)
    expect(wrapper.get<HTMLInputElement>('[aria-label="合同号"]').element.value).toBe('')
    expect(wrapper.get('[data-testid="order-draft-status"]').text()).toContain('本机有未完成的草稿')
    await wrapper.get('[aria-label="继续上次新建订单草稿"]').trigger('click')
    expect(wrapper.get<HTMLInputElement>('[aria-label="合同号"]').element.value).toBe('SC-UNFINISHED')
    expect(wrapper.get('[data-testid="order-draft-status"]').text()).toContain('已恢复本机草稿')
    window.dispatchEvent(new Event('beforeunload'))
    wrapper.unmount()
    wrapper = mountView('orders'); await flushPromises()
    await openNewRegularOrder(wrapper)
    expect(wrapper.find('[aria-label="继续上次新建订单草稿"]').exists()).toBe(true)
    await wrapper.get('[aria-label="继续上次新建订单草稿"]').trigger('click')
    expect(wrapper.get<HTMLInputElement>('[aria-label="客户 PO"]').element.value).toBe('PO-DRAFT')
    expect(wrapper.get<HTMLInputElement>('[aria-label="订单客户"]').element.value).toBe('客户资料待核对')
    expect(wrapper.findComponent({ name: 'CartonCustomerPicker' }).props('modelValue')).toBe('')
    expect(wrapper.get<HTMLInputElement>('[aria-label="规格 1"]').element.value).toBe('30*20*15')
    expect(wrapper.get<HTMLInputElement>('[aria-label="纸品每箱净重 1"]').element.value).toBe('0')
    expect(wrapper.get<HTMLTextAreaElement>('[aria-label="订单备注"]').element.value).toBe('尚未核对客户，留待补齐')
    expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    await wrapper.get('[aria-label="清空新建订单草稿"]').trigger('click')
    expect(window.localStorage.getItem(orderDraftKey(context))).toBeNull()
    expect(wrapper.get<HTMLInputElement>('[aria-label="合同号"]').element.value).toBe('')
    expect(wrapper.get<HTMLInputElement>('[aria-label="订单客户"]').element.value).toBe('')
    wrapper.unmount()
  })

  it('replaces an unfinished local draft with the clicked schedule row and says so', async () => {
    authStoreState.currentUser = { id: 'DRAFT-REPLACE', identity: { employment_epoch: 1 } }
    mockReceiptWorkspace([])
    const source = pendingScheduleFixture('SC-DRAFT-REPLACE', 4)
    mockWeeklySchedule([source])
    const wrapper = mountView('weekly-check'); await flushPromises()
    await wrapper.get('[data-schedule-action="SC-DRAFT-REPLACE ITEM-SCHEDULE"]').trigger('click'); await flushPromises()
    await wrapper.get('[aria-label="订单备注"]').setValue('OLD-DRAFT-NOTE')
    await wrapper.get('[aria-label="关闭新建订单"]').trigger('click'); await flushPromises()
    expect(Object.keys(window.localStorage).filter(key => key.includes('carton-order-draft'))).toHaveLength(1)
    await wrapper.get('[data-schedule-action="SC-DRAFT-REPLACE ITEM-SCHEDULE"]').trigger('click'); await flushPromises()
    expect(wrapper.get<HTMLInputElement>('[aria-label="合同号"]').element.value).toBe(source.contract_no)
    expect(wrapper.get<HTMLTextAreaElement>('[aria-label="订单备注"]').element.value).not.toBe('OLD-DRAFT-NOTE')
    expect(wrapper.get('[data-testid="order-form-overlay"]').text()).toContain('已放弃本机旧草稿，并载入本次选择的资料')
    wrapper.unmount()
  })

  it('isolates new-order drafts by account, employment epoch and factory, while preserving same-account refresh', async () => {
    authStoreState.currentUser = { id: 'DRAFT-A', identity: { employment_epoch: 1 } }
    mockReceiptWorkspace([])
    const wrapper = mountView('orders'); await flushPromises()
    await openNewRegularOrder(wrapper)
    await wrapper.get('[aria-label="合同号"]').setValue('FACTORY-A')
    authStoreState.currentUser = { id: 'DRAFT-A', identity: { employment_epoch: 1 } }; await flushPromises()
    expect(wrapper.get<HTMLInputElement>('[aria-label="合同号"]').element.value).toBe('FACTORY-A')
    routeState.query.factory = 'huadeng'; await flushPromises()
    expect(wrapper.find('[data-testid="order-form-overlay"]').exists()).toBe(false)
    await openNewRegularOrder(wrapper)
    expect(wrapper.get<HTMLInputElement>('[aria-label="合同号"]').element.value).toBe('')
    await wrapper.get('[aria-label="合同号"]').setValue('FACTORY-B')
    authStoreState.currentUser = { id: 'DRAFT-B', identity: { employment_epoch: 1 } }; await flushPromises()
    expect(wrapper.find('[data-testid="order-form-overlay"]').exists()).toBe(false)
    await openNewRegularOrder(wrapper)
    expect(wrapper.get<HTMLInputElement>('[aria-label="合同号"]').element.value).toBe('')
    authStoreState.currentUser = { id: 'DRAFT-A', identity: { employment_epoch: 1 } }
    routeState.query.factory = 'huaxing'; await flushPromises()
    await openNewRegularOrder(wrapper)
    await wrapper.get('[aria-label="继续上次新建订单草稿"]').trigger('click')
    expect(wrapper.get<HTMLInputElement>('[aria-label="合同号"]').element.value).toBe('FACTORY-A')
    authStoreState.currentUser = { id: 'DRAFT-A', identity: { employment_epoch: 2 } }; await flushPromises()
    await openNewRegularOrder(wrapper)
    expect(wrapper.get<HTMLInputElement>('[aria-label="合同号"]').element.value).toBe('')
    wrapper.unmount()
  })

  it('keeps copied-order provenance when a different formal order is edited', async () => {
    authStoreState.currentUser = { id: 'DRAFT-SOURCE', identity: { employment_epoch: 1 } }
    const source = orderFixture('CT-DRAFT-COPY', businessDateOffset(5), 'COMPLETED')
    const editable = orderFixture('CT-DRAFT-EDIT', businessDateOffset(5), 'CONFIRMED')
    mockReceiptWorkspace([source, editable])
    const wrapper = mountView('orders'); await flushPromises()
    await openOrderMoreActions(wrapper.get(`[data-order-no="${source.order_no}"]`), source.order_no)
    await wrapper.get(`[aria-label="复制 ${source.order_no} 订单信息"]`).trigger('click')
    await wrapper.get('[aria-label="关闭新建订单"]').trigger('click')
    await openOrderMoreActions(wrapper.get(`[data-order-no="${editable.order_no}"]`), editable.order_no)
    await wrapper.get(`[aria-label="修改 ${editable.order_no} 订单"]`).trigger('click')
    await wrapper.get('[aria-label="订单备注"]').setValue('修订正式订单，不修改新建草稿')
    await wrapper.get('[aria-label="关闭修改订单"]').trigger('click')
    await openNewRegularOrder(wrapper)
    await wrapper.get('[aria-label="继续上次新建订单草稿"]').trigger('click')
    expect(wrapper.get('[data-testid="order-form-overlay"]').text()).toContain(`复制自订单 ${source.order_no}`)
    expect(wrapper.get<HTMLTextAreaElement>('[aria-label="订单备注"]').element.value).toBe(source.note)
    wrapper.unmount()
  })

  it('retains a newer draft if an old create request completes after leaving and reopening the module', async () => {
    authStoreState.currentUser = { id: 'DRAFT-INFLIGHT', identity: { employment_epoch: 1 } }
    const source = { ...orderFixture('CT-DRAFT-INFLIGHT', businessDateOffset(5), 'COMPLETED'), product_name: '在途测试产品' }
    mockReceiptWorkspace([source])
    let finish!: (order: ReturnType<typeof orderFixture>) => void
    cartonApiMock.createOrder.mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
    let wrapper = mountView('orders'); await flushPromises()
    await openOrderMoreActions(wrapper.get(`[data-order-no="${source.order_no}"]`), source.order_no)
    await wrapper.get(`[aria-label="复制 ${source.order_no} 订单信息"]`).trigger('click')
    await wrapper.get('[aria-label="合同号"]').setValue('SUBMITTED-CONTRACT')
    await wrapper.get('[aria-label="客户交期"]').setValue(businessDateOffset(10))
    await wrapper.get('[data-testid="order-form-overlay"] form').trigger('submit')
    expect(cartonApiMock.createOrder).toHaveBeenCalledTimes(1)
    expect(wrapper.get('[aria-label="关闭新建订单"]').attributes('disabled')).toBeDefined()
    expect(wrapper.get('[data-testid="order-form-overlay"] fieldset').attributes('disabled')).toBeDefined()
    wrapper.unmount()
    wrapper = mountView('orders'); await flushPromises()
    await openNewRegularOrder(wrapper)
    await wrapper.get('[aria-label="合同号"]').setValue('NEWER-UNSUBMITTED')
    finish({ ...source, order_no: 'CT-CREATED-LATE', status: 'CONFIRMED', contract_no: 'SUBMITTED-CONTRACT' }); await flushPromises()
    const context = { userId: 'DRAFT-INFLIGHT', employmentEpoch: 1, factoryId: 'huaxing' }
    expect(readOrderDraft(window.localStorage, context)?.form.contractNo).toBe('NEWER-UNSUBMITTED')
    expect(wrapper.get<HTMLInputElement>('[aria-label="合同号"]').element.value).toBe('NEWER-UNSUBMITTED')
    wrapper.unmount()
  })

  it('marks a submitted draft as complete when removal fails, without turning a saved order into a failure', async () => {
    authStoreState.currentUser = { id: 'DRAFT-CLEANUP', identity: { employment_epoch: 1 } }
    const source = { ...orderFixture('CT-DRAFT-CLEANUP', businessDateOffset(5), 'COMPLETED'), product_name: '清理测试产品' }
    mockReceiptWorkspace([source])
    const context = { userId: 'DRAFT-CLEANUP', employmentEpoch: 1, factoryId: 'huaxing' }
    const wrapper = mountView('orders'); await flushPromises()
    await openOrderMoreActions(wrapper.get(`[data-order-no="${source.order_no}"]`), source.order_no)
    await wrapper.get(`[aria-label="复制 ${source.order_no} 订单信息"]`).trigger('click')
    await wrapper.get('[aria-label="合同号"]').setValue('CLEANUP-SUBMITTED')
    await wrapper.get('[aria-label="客户交期"]').setValue(businessDateOffset(10))
    const originalRemove = Storage.prototype.removeItem
    const remove = vi.spyOn(Storage.prototype, 'removeItem').mockImplementation(function (this: Storage, key: string) {
      if (key === orderDraftKey(context)) throw new Error('草稿删除暂不可用')
      originalRemove.call(this, key)
    })
    try {
      await wrapper.get('[data-testid="order-form-overlay"] form').trigger('submit'); await flushPromises()
      expect(cartonApiMock.createOrder).toHaveBeenCalledTimes(1)
      expect(wrapper.find('[data-testid="order-form-overlay"]').exists()).toBe(false)
      expect(readOrderDraft(window.localStorage, context)).toBeNull()
      expect(JSON.parse(window.localStorage.getItem(orderDraftKey(context))!)).toEqual({ submittedOrderNo: 'CT-260805-ABC123' })
    } finally { wrapper.unmount(); remove.mockRestore() }
  })

  it('allows an unclaimed customer to be copied and received without assignment', async () => {
    vi.mocked(cartonCustomerResponsibilitiesApi.get).mockResolvedValue({ can_manage: true, unrestricted: false, own_customer_codes: [], blocked_customer_codes: [], users: [], customers: [] })
    const source = orderFixture('CT-UNASSIGNED', businessDateOffset(2), 'PENDING_SUPPLIER')
    mockReceiptWorkspace([source])
    const wrapper = mountView('orders'); await flushPromises()
    const row = wrapper.get(`[data-order-no="${source.order_no}"]`)
    expect(row.text()).toContain('登记收料')
    await openOrderMoreActions(row, source.order_no)
    await wrapper.get(`[aria-label="复制 ${source.order_no} 订单信息"]`).trigger('click')
    expect(wrapper.find('[data-testid="order-form-overlay"]').exists()).toBe(true)
    expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('copies a completed order into an editable draft and saves a separate pending order with all paper information', async () => {
    const source = {
      ...orderFixture('CT-COPY-COMPLETED', businessDateOffset(-3), 'COMPLETED'),
      customer_po: 'PO-OLD', product_name: '消防车', product_order_quantity: '240',
      revision: 4, master_config_id: 'SOURCE-CONFIG', master_config_revision: 4, note: '复用合同备注',
      net_weight_kg: '8.125', gross_weight_kg: '9.25',
      lines: [
        { ...orderFixture('CT-COPY-COMPLETED', businessDateOffset(-3), 'COMPLETED').lines[0]!,
          usage_quantity: '120', required_quantity: '2', received_quantity: '2',
          dimension_unit: 'cm', net_weight_kg: '8.125', gross_weight_kg: '9.25', note: '外箱资料' },
        { ...orderFixture('CT-COPY-COMPLETED', businessDateOffset(-3), 'COMPLETED').lines[0]!,
          id: 'SOURCE-LINE-2', line_no: 2, packaging_type: '卡纸', paper_quality: 'A9A',
          specification: '29*19', usage_quantity: '2', required_quantity: '120', received_quantity: '120',
          dimension_unit: 'cm', unit: '张', unit_price: '0.5', currency: 'CNY',
          price_source: 'supplier', net_weight_kg: '0.4', gross_weight_kg: '0.5', note: '卡纸资料' },
      ],
    }
    const originalSource = JSON.stringify(source)
    mockReceiptWorkspace([source])
    const wrapper = mountView('orders'); await flushPromises()
    const completed = wrapper.get(`[data-order-no="${source.order_no}"]`)
    const purchaseOrder = `button[aria-label="管理 ${source.order_no} 采购单"]`
    expect(completed.get(purchaseOrder).text()).toBe('采购单')
    await openOrderMoreActions(completed, source.order_no)
    expect(wrapper.get('[role="group"][aria-label="订单资料"]').find(purchaseOrder).exists()).toBe(false)
    await wrapper.get(`[aria-label="复制 ${source.order_no} 订单信息"]`).trigger('click')
    const form = wrapper.get('[data-testid="order-form-overlay"] form')
    expect(form.text()).toContain('复制自订单 CT-COPY-COMPLETED')
    expect(form.text()).toContain('已带入 2 条纸品资料')
    expect(form.text()).toContain('新建纸箱订单')
    expect(form.find('[aria-label="订单修改原因"]').exists()).toBe(false)
    expect(wrapper.find(`[role="menuitem"][aria-label="复制 ${source.order_no} 订单信息"]`).exists()).toBe(false)
    for (const [label, value] of [
      ['订单客户', 'Dickie'], ['客户 PO', 'PO-OLD'], ['合同号', source.contract_no],
      ['货号', source.item_no], ['产品名称', '消防车'], ['订单数量', '240'],
      ['下单日期', businessDateOffset(0)], ['客户交期', ''], ['计划交期', ''],
      ['纸品每箱净重 1', '8.125'], ['纸品每箱毛重 1', '9.25'],
      ['纸质 2', 'A9A'], ['规格 2', '29*19'], ['每箱个数 2', '2'],
    ]) expect(form.get<HTMLInputElement>(`input[aria-label="${label}"]`).element.value).toBe(value)
    expect(form.find('input[aria-label="纸品每箱净重 2"]').exists()).toBe(false)
    expect(form.find('input[aria-label="纸品每箱毛重 2"]').exists()).toBe(false)
    expect(form.get('input[aria-label="合同号"]').attributes('disabled')).toBeUndefined()
    expect(form.get('input[aria-label="每箱个数 2"]').attributes('disabled')).toBeUndefined()
    expect(form.get<HTMLTextAreaElement>('[aria-label="订单备注"]').element.value).toBe(source.note)
    expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    expect(cartonApiMock.updateOrder).not.toHaveBeenCalled()
    await form.trigger('submit')
    expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    expect(form.get('[data-testid="order-save-feedback"]').text()).toContain('客户交期')

    await form.get('input[aria-label="合同号"]').setValue('SC-NEW-COPY')
    await form.get('input[aria-label="客户 PO"]').setValue('PO-NEW')
    await form.get('input[aria-label="订单数量"]').setValue('360')
    await form.get('input[aria-label="纸质 2"]').setValue('A8A')
    await form.get('input[aria-label="客户交期"]').setValue(businessDateOffset(10))
    await form.get('input[aria-label="纸品每箱毛重 1"]').setValue('7')
    await form.trigger('submit')
    expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    expect(form.get('[data-testid="order-save-feedback"]').text()).toContain('毛重不能小于净重')
    await form.get('input[aria-label="纸品每箱毛重 1"]').setValue('9.25')
    expect((form.get('input[aria-label=\"纸箱数量 1\"]').element as HTMLInputElement).value).toBe('3')
    expect((form.get('input[aria-label=\"纸箱数量 2\"]').element as HTMLInputElement).value).toBe('180')
    await form.trigger('submit'); await flushPromises()
    expect(cartonApiMock.createOrder).toHaveBeenCalledTimes(1)
    expect(cartonApiMock.createOrder).toHaveBeenCalledWith({
      request_id: expect.any(String),
      factory_id: 'huaxing', customer_code: 'DICKIE', customer_name: 'Dickie',
      supplier_id: source.supplier_id, contract_no: 'SC-NEW-COPY', customer_po: 'PO-NEW',
      item_no: source.item_no, product_name: '消防车', quantity_basis: 'CALCULATED',
      product_order_quantity: 360, order_date: businessDateOffset(0),
      customer_due_date: businessDateOffset(10), due_date: businessDateOffset(7),
      plan_date_manual: false, rush: false, rush_reason: '',
      master_config_id: '', master_config_revision: 0, note: source.note, status: 'CONFIRMED',
      lines: [
        { packaging_type: '外箱', paper_quality: 'A33+B', specification: '12*11*5',
          dimension_unit: 'cm', usage_quantity: 120, quantity_rule: null, unit: '个', unit_price: 3.46,
          currency: 'HKD', price_source: 'manual', net_weight_kg: 8.125, gross_weight_kg: 9.25, note: '外箱资料' },
        { packaging_type: '卡纸', paper_quality: 'A8A', specification: '29*19',
          dimension_unit: 'cm', usage_quantity: 2, quantity_rule: null, unit: '张', unit_price: 0.5,
          currency: 'CNY', price_source: 'supplier', net_weight_kg: 0.4, gross_weight_kg: 0.5, note: '卡纸资料' },
      ],
    })
    expect(cartonApiMock.updateOrder).not.toHaveBeenCalled()
    expect(cartonApiMock.submitOrderToSupplier).not.toHaveBeenCalled()
    expect(JSON.stringify(source)).toBe(originalSource)
    expect(wrapper.find('[data-testid="order-form-overlay"]').exists()).toBe(false)
    expect(wrapper.get('[data-order-no="CT-260805-ABC123"]').text()).toContain('SC-NEW-COPY')
    expect(wrapper.get(`[data-order-no="${source.order_no}"]`).text()).toContain('已完成')
    wrapper.unmount()
  })

  it('preserves explicit paper demand and unknown product and packing quantities when copying a historical order', async () => {
    const seed = orderFixture('CT-COPY-EXPLICIT', businessDateOffset(-2), 'PARTIALLY_RECEIVED')
    const source = { ...seed, quantity_basis: 'EXPLICIT', product_name: '历史产品', product_order_quantity: null,
      lines: [{ ...seed.lines[0]!, usage_quantity: null, required_quantity: '125.5', received_quantity: '25.5', remaining_quantity: '100' }] }
    const originalSource = JSON.stringify(source)
    mockReceiptWorkspace([])
    cartonApiMock.listOrders.mockResolvedValue([source])
    cartonApiMock.createOrder.mockResolvedValue({ ...source, id: 'ID-NEW-EXPLICIT', order_no: 'CT-NEW-EXPLICIT',
      status: 'CONFIRMED', order_date: businessDateOffset(0), customer_due_date: businessDateOffset(9),
      due_date: businessDateOffset(6), lines: [{ ...source.lines[0], id: 'NEW-EXPLICIT-LINE', received_quantity: '0', remaining_quantity: '125.5' }] })
    const wrapper = mountView('orders'); await flushPromises()
    await openOrderMoreActions(wrapper.get(`[data-order-no="${source.order_no}"]`), source.order_no)
    await wrapper.get(`[aria-label="复制 ${source.order_no} 订单信息"]`).trigger('click')
    const form = wrapper.get('[data-testid="order-form-overlay"] form')
    expect(form.get<HTMLInputElement>('input[aria-label="订单数量"]').element.value).toBe('')
    expect(form.get<HTMLInputElement>('input[aria-label="每箱个数 1"]').element.value).toBe('')
    expect(form.get<HTMLInputElement>('input[aria-label="纸品需求数量 1"]').element.value).toBe('125.5')
    expect(form.get('input[aria-label="计划交期"]').attributes('readonly')).toBeUndefined()
    await form.get('input[aria-label="客户交期"]').setValue(businessDateOffset(9))
    await form.get('input[aria-label="计划交期"]').setValue(businessDateOffset(6))
    await form.trigger('submit'); await flushPromises()
    expect(cartonApiMock.createOrder).toHaveBeenCalledWith(expect.objectContaining({
      status: 'CONFIRMED', quantity_basis: 'EXPLICIT', product_order_quantity: null,
      order_date: businessDateOffset(0), customer_due_date: businessDateOffset(9), due_date: businessDateOffset(6),
      lines: [expect.objectContaining({ usage_quantity: null, required_quantity: 125.5 })],
    }))
    expect(JSON.stringify(source)).toBe(originalSource)
    expect(cartonApiMock.updateOrder).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('allows an authorized operator to copy a cancelled order and discards the draft on a factory change', async () => {
    authStoreMock.can.mockImplementation((permission: string, factory?: string, scope?: string) =>
      factory === 'huaxing' && scope === 'carton'
      && ['carton_procurement:read', 'carton_procurement:order_write'].includes(permission))
    const source = orderFixture('CT-COPY-CANCELLED', businessDateOffset(5), 'CANCELLED')
    mockReceiptWorkspace([source])
    const wrapper = mountView('orders'); await flushPromises()
    await openOrderMoreActions(wrapper.get(`[data-order-no="${source.order_no}"]`), source.order_no)
    await wrapper.get(`[aria-label="复制 ${source.order_no} 订单信息"]`).trigger('click')
    expect(wrapper.get('[data-testid="order-form-overlay"]').text()).toContain(`复制自订单 ${source.order_no}`)
    routeState.query.factory = 'huadeng'
    await flushPromises()
    expect(wrapper.find('[data-testid="order-form-overlay"]').exists()).toBe(false)
    expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    expect(cartonApiMock.updateOrder).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('binds a complete customer name on leaving the field and distinguishes a saved order from a log refresh failure', async () => {
    mockReceiptWorkspace([])
    authStoreState.currentUser = { id: 'DRAFT-SAVE', identity: { employment_epoch: 1 } }
    const draftContext = { userId: 'DRAFT-SAVE', employmentEpoch: 1, factoryId: 'huaxing' }
    const wrapper = mountView('orders'); await flushPromises()
    await openNewRegularOrder(wrapper)
    const form = wrapper.get('[data-testid="order-form-overlay"] form')
    await form.trigger('submit')
    expect(wrapper.get('[data-testid="order-save-feedback"]').text()).toContain('表单核对未通过：请先搜索并选择客户')
    expect(cartonApiMock.createOrder).not.toHaveBeenCalled()

    await wrapper.get('input[aria-label="订单客户"]').setValue('Dickie')
    await wrapper.get('input[aria-label="订单客户"]').trigger('focusout')
    expect(form.text()).not.toContain('请从候选中选择')
    await wrapper.get('input[aria-label="合同号"]').setValue('SC-ERR-001')
    await wrapper.get('input[aria-label="货号"]').setValue('203399998')
    await wrapper.get('input[aria-label="产品名称"]').setValue('测试产品')
    await wrapper.get('input[aria-label="订单数量"]').setValue('100')
    await wrapper.get('input[aria-label="客户交期"]').setValue(businessDateOffset(8))
    await wrapper.get('input[aria-label="纸品类型 1"]').setValue('外箱')
    await wrapper.get('input[aria-label="纸质 1"]').setValue('A33+B')
    await wrapper.get('input[aria-label="规格 1"]').setValue('30 × 20 × 15 cm')
    cartonApiMock.createOrder.mockRejectedValueOnce(new Error('合同号与现有订单重复'))
    await form.trigger('submit'); await flushPromises()
    expect(cartonApiMock.createOrder).toHaveBeenCalledWith(expect.objectContaining({ customer_code: 'DICKIE' }))
    expect(wrapper.get('[data-testid="order-save-feedback"]').text()).toContain('新建订单未完成（保存到服务器）：合同号与现有订单重复')
    expect(wrapper.get('input[aria-label="合同号"]').element).toHaveProperty('value', 'SC-ERR-001')
    expect(wrapper.find('[data-testid="order-form-overlay"]').exists()).toBe(true)
    expect(readOrderDraft(window.localStorage, draftContext)?.form.contractNo).toBe('SC-ERR-001')

    cartonApiMock.listAuditEvents.mockRejectedValueOnce(new Error('操作日志暂不可用'))
    await form.trigger('submit'); await flushPromises()
    expect(wrapper.find('[data-testid="order-form-overlay"]').exists()).toBe(false)
    expect(cartonApiMock.listAuditEvents).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('CT-260805-ABC123 已进入待发送')
    expect(cartonApiMock.createOrder).toHaveBeenCalledTimes(2)
    expect(readOrderDraft(window.localStorage, draftContext)).toBeNull()
    await openNewRegularOrder(wrapper)
    expect(wrapper.get<HTMLInputElement>('[aria-label="合同号"]').element.value).toBe('')
    wrapper.unmount()
  })
  it('uses base customers instead of business buyer labels and saves a manual ordered mark', async () => {
    mockReceiptWorkspace([])
    cartonApiMock.listImports.mockImplementation(async (_factory: string, type: string) => type === 'WEEKLY_SCHEDULE' ? [{
      id: 'BATCH-TRACK', import_type: 'WEEKLY_SCHEDULE', status: 'REQUIRES_REVIEW',
      original_filename: '排期.xlsx', created_at: '2026-09-25', parse_summary: { schedule_customer: { customer_code: 'DICKIE', customer_name: 'Dickie' }, rows: [
        { template: 'unified-item', source_sheet: 'ITEM表', source_row: 4, order_type: '正单',
          source_customer_name: '客户甲', customer_name: 'Dickie', schedule_customer_code: 'DICKIE', schedule_customer_name: 'Dickie', contract_no: '53135', item_no: '100',
          schedule_section: 'PENDING', schedule_change: 'NEW', schedule_identity: 'KEY1',
          match_status: 'MISSING_ORDER', quantity: 10 },
        { template: 'unified-item', source_sheet: 'ITEM表', source_row: 5, order_type: '正单',
          source_customer_name: '客户乙', customer_name: 'Dickie', schedule_customer_code: 'DICKIE', schedule_customer_name: 'Dickie', contract_no: '53136', item_no: '200',
          schedule_section: 'CANCELLED', schedule_change: 'CANCELLED_AFTER_ORDER', schedule_identity: 'KEY2',
          match_status: 'REVIEW_REQUIRED', quantity: 20 },
      ] },
    }] : [])
    cartonApiMock.setScheduleOrderMark.mockResolvedValue({ identity: 'KEY1', marked: true,
      demand_snapshot: scheduleDemandSnapshot({ quantity: 10 }) })
    const wrapper = mountView('weekly-check'); await flushPromises()
    const customerGroup = await scheduleCustomerList(wrapper)
    expect(customerGroup.text()).not.toContain('客户甲')
    expect(customerGroup.text()).not.toContain('客户乙')
    await chooseScheduleCustomer(wrapper, 'Dickie')
    await wrapper.get('[aria-label="排期分区筛选"]').setValue('PENDING')
    expect(wrapper.find('table').text()).toContain('53135')
    expect(wrapper.find('table').text()).not.toContain('53136')
    await wrapper.find('[aria-label="标记已下单 53135 100"]').trigger('click'); await flushPromises()
    expect(cartonApiMock.setScheduleOrderMark).toHaveBeenCalledWith('huaxing', 'BATCH-TRACK', 'ITEM表', 4, true)
    expect(wrapper.find('[aria-label="取消已下单标记 53135 100"]').exists()).toBe(false)
    await wrapper.get('[aria-label="已下单 / 历史"]').trigger('click')
    expect(wrapper.find('[aria-label="取消已下单标记 53135 100"]').exists()).toBe(true)
    wrapper.unmount()
  })

  it('requires an active factory master customer and uploads its code while preserving source buyer evidence', async () => {
    mockReceiptWorkspace([])
    cartonApiMock.listCustomers.mockResolvedValue([
      { factory_id: 'huaxing', customer_code: 'DICKIE', customer_name: 'Dickie', status: 'ACTIVE' },
      { factory_id: 'huaxing', customer_code: 'OLD', customer_name: '停用客户', status: 'INACTIVE' },
      { factory_id: 'huadeng', customer_code: 'OTHER-FACTORY', customer_name: '外厂客户', status: 'ACTIVE' },
    ])
    const source = pendingScheduleFixture('SC-IMPORT-BOUND', 4, { source_customer_name: 'ABU ISSA' })
    const batch = mockWeeklySchedule([source])
    cartonApiMock.listImports.mockResolvedValue([])
    cartonApiMock.uploadWeeklySchedule.mockResolvedValue(batch)
    const wrapper = mountView('weekly-check'); await flushPromises()
    const importButton = wrapper.findAll('button').find(button => button.text() === '导入业务排期')!
    expect(importButton.attributes('disabled')).toBeDefined()
    const select = wrapper.get('[aria-label="业务排期导入客户"]')
    expect(select.findAll('option').map(option => option.text())).toEqual(['请选择基础客户', 'Dickie'])
    expect((await scheduleCustomerList(wrapper)).text()).toContain('停用客户（已停用）')
    expect((await scheduleCustomerList(wrapper)).text()).not.toContain('外厂客户')
    const file = new File(['schedule-bytes'], '供应商业务排期.xlsx')
    const fileInput = wrapper.get<HTMLInputElement>('[aria-label="选择每周排期文件"]')
    Object.defineProperty(fileInput.element, 'files', { configurable: true, value: [file] })
    await fileInput.trigger('change'); await flushPromises()
    expect(cartonApiMock.uploadWeeklySchedule).not.toHaveBeenCalled()
    await select.setValue('DICKIE')
    expect(importButton.attributes('disabled')).toBeUndefined()
    expect(wrapper.find('[aria-label="客户交期覆盖开始"]').exists()).toBe(false)
    expect(wrapper.find('[aria-label="客户交期覆盖结束"]').exists()).toBe(false)
    await wrapper.get('[aria-label="业务排期日期"]').setValue('')
    expect(importButton.attributes('disabled')).toBeDefined()
    await wrapper.get('[aria-label="业务排期日期"]').setValue('2026-09-01')
    expect(importButton.attributes('disabled')).toBeUndefined()
    await fileInput.trigger('change'); await flushPromises()
    expect(cartonApiMock.uploadWeeklySchedule).toHaveBeenCalledWith('huaxing', file, 'DICKIE', { scope_mode: 'INCREMENTAL', as_of_date: '2026-09-01', coverage_start: '', coverage_end: '', full_scope_confirmed: false })
    expect(wrapper.get('table').text()).toContain('业务客名：ABU ISSA')
    expect((await scheduleCustomerList(wrapper)).text()).not.toContain('ABU ISSA')
    await wrapper.get('[data-schedule-action="SC-IMPORT-BOUND ITEM-SCHEDULE"]').trigger('click')
    expect(wrapper.get('[aria-label="订单客户"]').element).toHaveProperty('value', 'Dickie')
    expect(wrapper.get('[aria-label="合同号"]').element).toHaveProperty('value', 'SC-IMPORT-BOUND')
    expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('schedule import keeps only the incremental declaration without a hidden full mode', async () => {
    mockReceiptWorkspace([]); mockWeeklySchedule([pendingScheduleFixture('SC-SCOPE')])
    cartonApiMock.listCustomers.mockResolvedValue(['DICKIE', 'BUZZ'].map(code => ({ factory_id: 'huaxing', customer_code: code, customer_name: code, status: 'ACTIVE' })))
    const w = mountView('weekly-check'); await flushPromises()
    try {
      const disclosure = w.get<HTMLDetailsElement>('details[data-testid="warehouse-schedule-import"]')
      expect(disclosure.element.open).toBe(false)
      expect(disclosure.get('[aria-label="统一业务模板核对摘要"]').exists()).toBe(true)
      expect(w.find('[aria-label="只看需要处理的核对结果"]').exists()).toBe(false)
      disclosure.element.open = true; await disclosure.trigger('toggle')
      await w.get('[aria-label="业务排期导入客户"]').setValue('DICKIE')
      expect(w.find('[aria-label="排期导入方式"]').exists()).toBe(false)
      expect(w.get('[data-testid="carton-schedule-import-mode"]').text()).toBe('增量 · 只更新出现的记录')
      expect(w.find('[aria-label="客户交期覆盖开始"]').exists()).toBe(false)
      expect(w.find('[aria-label="客户交期覆盖结束"]').exists()).toBe(false)
      expect(w.find('[aria-label="确认全量排期完整性"]').exists()).toBe(false)
      await w.get('[aria-label="业务排期日期"]').setValue('2026-09-01')
      expect(findButton(w, '导入业务排期').attributes('disabled')).toBeUndefined()
      await w.get('[aria-label="业务排期导入客户"]').setValue('BUZZ')
      expect(w.get<HTMLInputElement>('[aria-label="业务排期日期"]').element.value).toBe('2026-09-01')
      disclosure.element.open = false; await disclosure.trigger('toggle')
      disclosure.element.open = true; await disclosure.trigger('toggle')
      expect(w.get<HTMLSelectElement>('[aria-label="业务排期导入客户"]').element.value).toBe('BUZZ')
      expect(w.get<HTMLInputElement>('[aria-label="业务排期日期"]').element.value).toBe('2026-09-01')
      expect(findButton(w, '导入业务排期').attributes('disabled')).toBeUndefined()
      expect(cartonApiMock.uploadWeeklySchedule).not.toHaveBeenCalled()
    } finally { w.unmount() }
  })

  it('schedule import surfaces the recoverable server error and keeps the entered business date', async () => {
    mockReceiptWorkspace([]); mockWeeklySchedule([pendingScheduleFixture('SC-SCOPE-EMPTY')])
    cartonApiMock.uploadWeeklySchedule.mockRejectedValueOnce(new Error('排期文件无法识别，请核对原始表格'))
    const w = mountView('weekly-check', { Teleport: true }); await flushPromises()
    try {
      await w.get('[aria-label="业务排期导入客户"]').setValue('DICKIE')
      await w.get('[aria-label="业务排期日期"]').setValue('2026-09-01')
      const input = w.get<HTMLInputElement>('[aria-label="选择每周排期文件"]')
      Object.defineProperty(input.element, 'files', { value: [new File(['xlsx'], '排期.xlsx')] })
      await input.trigger('change'); await flushPromises()
      expect(w.get('[data-testid="carton-action-notice"]').text()).toContain('排期文件无法识别')
      expect(w.get<HTMLInputElement>('[aria-label="业务排期日期"]').element.value).toBe('2026-09-01')
      expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    } finally { w.unmount() }
  })

  it('keeps the schedule coverage views hidden while the schedule detail stays available', async () => {
    mockReceiptWorkspace([]); mockWeeklySchedule([pendingScheduleFixture('SC-COVERAGE-VIEW')])
    const w = mountView('weekly-check'); await flushPromises()
    try {
      expect(w.find('[aria-label="排期核对工作区"]').exists()).toBe(false)
      expect(w.findAll('button').some(button => ['缺行待核实', '客户排期覆盖总览'].includes(button.text().trim()))).toBe(false)
      expect(w.get('[aria-label="业务排期明细"]').text()).toContain('SC-COVERAGE-VIEW')
    } finally { w.unmount() }
  })

  it.each([false, true])('schedule coverage only narrows prior source eligibility (can_operate_source=%s)', async canOperate => {
    mockReceiptWorkspace([])
    mockWeeklySchedule([pendingScheduleFixture('SC-COVERAGE-GUARD', 4, { can_operate_source: canOperate, order_type: canOperate ? '备料单' : '正单', missing_review: { id: 'CASE1', status: 'PENDING', can_operate_source: canOperate, reason: '完整排期缺行待核实' } })])
    const w = mountView('weekly-check'); await flushPromises()
    try {
      expect(w.get('[data-schedule-action="SC-COVERAGE-GUARD ITEM-SCHEDULE"]').attributes('disabled')).toBeDefined()
      if (!canOperate) expect(w.get('[aria-label="标记已下单 SC-COVERAGE-GUARD ITEM-SCHEDULE"]').attributes('disabled')).toBeDefined()
      expect(w.text()).toContain('完整排期缺行待核实')
      expect(cartonApiMock.createOrder).not.toHaveBeenCalled(); expect(cartonApiMock.setScheduleOrderMarks).not.toHaveBeenCalled()
    } finally { w.unmount() }
  })

  it('schedule coverage blocks new marks but preserves explicit removal of an existing manual mark', async () => {
    mockReceiptWorkspace([])
    const row = pendingScheduleFixture('SC-COVERAGE-UNMARK', 4, { can_operate_source: false, manual_ordered: true })
    const batch = mockWeeklySchedule([row])
    cartonApiMock.setScheduleOrderMark.mockResolvedValue({ identity: row.schedule_identity, marked: false })
    const w = mountView('weekly-check'); await flushPromises()
    try {
      await w.get('[aria-label="已下单 / 历史"]').trigger('click'); await flushPromises()
      const button = w.get('[aria-label="取消已下单标记 SC-COVERAGE-UNMARK ITEM-SCHEDULE"]')
      expect(button.attributes('disabled')).toBeUndefined()
      await button.trigger('click'); await flushPromises()
      expect(cartonApiMock.setScheduleOrderMark).toHaveBeenCalledWith('huaxing', batch.id, 'ITEM表', 4, false)
      expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    } finally { w.unmount() }
  })

  it.each(['request', 'refresh', 'empty', 'reimport'] as const)('explains schedule import %s outcomes and keeps saved batches', async (stage) => {
    mockReceiptWorkspace([])
    const batch = mockWeeklySchedule([pendingScheduleFixture('SC-IMPORT-FAILURE')])
    cartonApiMock.listImports.mockResolvedValue([])
    if (stage === 'empty') Object.assign(batch.parse_summary, { rows: [], row_count: 0, warnings: ['缺少 Contract No. 表头'] })
    if (stage === 'reimport') batch.parse_summary.reimported_from_batch_id = 'CIB-WITHDRAWN'
    cartonApiMock.uploadWeeklySchedule.mockResolvedValue(batch)
    const wrapper = mountView('weekly-check', { Teleport: true }); await flushPromises()
    await wrapper.get('[aria-label="业务排期导入客户"]').setValue('DICKIE')
    await wrapper.get('[aria-label="业务排期日期"]').setValue('2026-09-01')
    if (stage === 'request') cartonApiMock.uploadWeeklySchedule.mockRejectedValueOnce({
      isAxiosError: true, message: 'Request failed with status code 422', response: { status: 422, data: { detail: '工作表缺少订单数量列' } },
    })
    if (stage === 'refresh') cartonApiMock.listExceptions.mockRejectedValueOnce(new Error('异常列表暂不可用'))
    const input = wrapper.get<HTMLInputElement>('[aria-label="选择每周排期文件"]')
    Object.defineProperty(input.element, 'files', { configurable: true, value: [new File(['xlsx'], '原排期.xlsx')] })
    await input.trigger('change'); await flushPromises()
    if (stage === 'reimport') {
      expect(wrapper.text()).toContain('已重新导入为新批次，原撤销记录保留')
      expect(wrapper.get('table').text()).toContain('SC-IMPORT-FAILURE')
    } else {
      const notice = wrapper.get('[data-testid="carton-action-notice"]')
      if (stage === 'request') expect(notice.text()).toContain('排期导入失败：工作表缺少订单数量列')
      if (stage === 'refresh') {
        expect(notice.text()).toContain('已保存为批次')
        expect(notice.text()).toContain('异常列表暂不可用')
        expect(notice.text()).not.toContain('排期导入失败')
        expect(wrapper.get('table').text()).toContain('SC-IMPORT-FAILURE')
      }
      if (stage === 'empty') expect(notice.text()).toContain('未识别到有效明细：缺少 Contract No. 表头')
    }
    expect(cartonApiMock.uploadWeeklySchedule).toHaveBeenCalledTimes(1)
    expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('opens the latest batch for each master customer and keeps legacy imports unbound', async () => {
    mockReceiptWorkspace([])
    const newBatch = mockWeeklySchedule([pendingScheduleFixture('SC-CUSTOMER-LATEST')])
    const oldBatch = { ...newBatch, id: 'BATCH-CUSTOMER-OLD', original_filename: '旧文件.xlsx',
      created_at: '2026-09-01T10:00:00', parse_summary: { ...newBatch.parse_summary,
        rows: [pendingScheduleFixture('SC-CUSTOMER-OLD')] } }
    const buzzBatch = { ...newBatch, id: 'BATCH-BUZZ', original_filename: 'BUZZ.xlsx',
      parse_summary: { ...newBatch.parse_summary, schedule_customer: { customer_code: 'BUZZ', customer_name: 'BUZZ' },
        rows: [pendingScheduleFixture('SC-BUZZ', 4, { customer_code: 'BUZZ', customer_name: 'BUZZ',
          schedule_customer_code: 'BUZZ', schedule_customer_name: 'BUZZ', source_customer_name: 'WMU', order_type: '备料单' })] } }
    const legacyBatch = { ...newBatch, id: 'BATCH-LEGACY', original_filename: '旧排期.xlsx',
      parse_summary: { ...newBatch.parse_summary, schedule_customer: undefined,
        rows: [pendingScheduleFixture('SC-LEGACY', 4, { schedule_customer_code: undefined, schedule_customer_name: undefined })] } }
    cartonApiMock.listCustomers.mockResolvedValue(['DICKIE', 'BUZZ', 'EMPTY'].map(code => ({
      factory_id: 'huaxing', customer_code: code, customer_name: code === 'DICKIE' ? 'Dickie' : code, status: 'ACTIVE' })))
    cartonApiMock.listImports.mockImplementation(async (_factory: string, type: string) =>
      type === 'WEEKLY_SCHEDULE' ? [newBatch, buzzBatch, legacyBatch, oldBatch] : [])
    const wrapper = mountView('weekly-check'); await flushPromises()

    await wrapper.get('[aria-label="排期订单类型筛选"]').setValue('正单')
    await chooseScheduleCustomer(wrapper, 'BUZZ'); await flushPromises()
    expect(wrapper.get<HTMLSelectElement>('[aria-label="排期订单类型筛选"]').element.value).toBe('ALL')
    expect(wrapper.get('[aria-label="排期订单类型筛选"]').text()).toContain('备料单')
    expect(wrapper.get('table').text()).toContain('SC-BUZZ')
    expect(wrapper.get('table').text()).not.toContain('SC-CUSTOMER-LATEST')
    expect((await scheduleCustomerList(wrapper)).text()).not.toContain('WMU')
    await chooseScheduleCustomer(wrapper, 'Dickie'); await flushPromises()
    expect(wrapper.get('table').text()).toContain('SC-CUSTOMER-LATEST')
    expect(wrapper.get('table').text()).not.toContain('SC-CUSTOMER-OLD')
    await chooseScheduleCustomer(wrapper, '未绑定客户'); await flushPromises()
    expect(wrapper.get('table').text()).toContain('SC-LEGACY')
    expect(wrapper.text()).toContain('此旧批次尚未绑定基础客户')
    await chooseScheduleCustomer(wrapper, 'EMPTY'); await flushPromises()
    expect(wrapper.get('table').text()).not.toContain('SC-LEGACY')
    expect(wrapper.text()).not.toContain('当前文件：')
    expect(wrapper.get('[aria-label="排期订单类型筛选"]').findAll('option').map(button => button.text()))
      .toEqual(['全部类型', '正单', '备料单', '样板单', '正式PO'])
    await wrapper.get('[aria-label="排期订单类型筛选"]').setValue('正单')
    expect(wrapper.get('table').text()).toContain('没有符合当前筛选条件的核对记录')
    expect(cartonApiMock.uploadWeeklySchedule).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('combines order state, changes and inclusive date filters without guessing uncertain dates', async () => {
    const created = { ...orderFixture('CT-SCHEDULE-CREATED', '2026-10-02'), contract_no: 'SC-CREATED', item_no: 'ITEM-SCHEDULE', customer_po: 'PO-SC-CREATED', product_order_quantity: '300' }
    const completed = { ...orderFixture('CT-SCHEDULE-COMPLETED', '2026-10-03', 'COMPLETED'), contract_no: 'SC-COMPLETED', item_no: 'ITEM-SCHEDULE', customer_po: 'PO-SC-COMPLETED', product_order_quantity: '200' }
    mockReceiptWorkspace([created, completed])
    const rows = [
      pendingScheduleFixture('SC-NEW', 4, { schedule_change: 'NEW', customer_due_date: '2026-09-30', inspection_window: '2026-09-27' }),
      pendingScheduleFixture('SC-MARKED', 5, { manual_ordered: true, customer_due_date: '2026-10-01', inspection_window: '2026-09-28' }),
      pendingScheduleFixture('SC-CREATED', 6, { order_id: created.id, customer_due_date: '2026-10-02', inspection_window: '' }),
      pendingScheduleFixture('SC-COMPLETED', 7, { order_id: completed.id, customer_due_date: '2026-10-03', inspection_window: '2026-09-29' }),
      pendingScheduleFixture('SC-CANCELLED', 8, { manual_ordered: true, schedule_section: 'CANCELLED', schedule_change: 'CANCELLED_AFTER_ORDER',
        customer_due_date: '2026-10-04', inspection_window: '2026-09-28' }),
      pendingScheduleFixture('SC-NONFORMAL', 9, { order_type: '配件', schedule_change: 'NOT_TRACKED',
        customer_due_date: '', source_customer_due_date: '', inspection_window: '' }),
      pendingScheduleFixture('SC-UNCERTAIN', 10, { customer_due_date: '', source_customer_due_date: '9/30、10/2 分批',
        date_review_required: true, inspection_window: '', source_inspection_window: '10月初' }),
      pendingScheduleFixture('SC-REOPENED', 11, { schedule_change: 'REOPENED', customer_due_date: '2026-10-05', inspection_window: '2026-09-28' }),
      pendingScheduleFixture('SC-INVALID-DATE', 12, { customer_due_date: '', source_customer_due_date: '2026-09-31',
        date_review_required: true, inspection_window: '' }),
    ]
    mockWeeklySchedule(rows)
    const wrapper = mountView('weekly-check'); await flushPromises()
    await wrapper.get('[aria-label="全部排期"]').trigger('click')
    await wrapper.get('[aria-label="排期日期排序"]').setValue('SOURCE')
    const contracts = () => wrapper.get('table tbody').findAll('tr').filter(row => row.find('input').exists())
      .map(row => row.findAll('td')[2]!.find('div').text())
    const state = wrapper.get('[aria-label="排期下单状态筛选"]')
    for (const [value, expected] of [
      ['UNPLACED', ['SC-NEW', 'SC-REOPENED']], ['CREATED', ['SC-CREATED']],
      ['ORDERED', ['SC-MARKED', 'SC-CANCELLED']], ['COMPLETED', ['SC-COMPLETED']],
      ['REVIEW', ['SC-NONFORMAL', 'SC-UNCERTAIN', 'SC-INVALID-DATE']],
    ] as const) {
      await state.setValue(value); expect(contracts()).toEqual(expected)
    }
    await state.setValue('ALL')
    await wrapper.get('[aria-label="排期变化筛选"]').setValue('CANCELLED')
    expect(contracts()).toEqual(['SC-CANCELLED'])
    await wrapper.get('[aria-label="排期变化筛选"]').setValue('REOPENED')
    expect(contracts()).toEqual(['SC-REOPENED'])
    const filters = wrapper.get('[aria-label="排期筛选"]')
    expect(filters.find('[aria-label="客户筛选"]').exists()).toBe(false)
    expect(filters.find('[aria-label="排期数量变化筛选"]').exists()).toBe(false)
    await filters.get('[aria-label="排期变化筛选"]').setValue('QUANTITY_DECREASE')
    expect(contracts()).toEqual(['SC-CREATED'])
    await filters.get('[aria-label="排期变化筛选"]').setValue('QUANTITY_INCREASE')
    expect(contracts()).toEqual(['SC-COMPLETED'])
    await wrapper.get('[aria-label="排期变化筛选"]').setValue('ALL')
    const dates = filters.get('button[aria-expanded]')
    expect(dates.attributes('aria-expanded')).toBe('false')
    await dates.trigger('click')
    await wrapper.get('[aria-label="排期开始日期"]').setValue('2026-09-30')
    await wrapper.get('[aria-label="排期结束日期"]').setValue('2026-10-01')
    expect(contracts()).toEqual(['SC-NEW', 'SC-MARKED'])
    await wrapper.get('[aria-label="排期日期排序"]').setValue('DATE_DESC')
    expect(contracts()).toEqual(['SC-MARKED', 'SC-NEW'])
    await wrapper.get('[aria-label="排期开始日期"]').setValue('2026-10-02')
    expect(wrapper.text()).toContain('结束日期不能早于开始日期')
    expect(contracts()).toEqual([])
    await wrapper.get('[aria-label="排期筛选"] .carton-filter-actions').findAll('button').find(button => button.text() === '清空筛选')!.trigger('click')
    expect(wrapper.get<HTMLSelectElement>('[aria-label="排期日期排序"]').element.value).toBe('WORK_PRIORITY')
    expect(contracts()[0]).toBe('SC-CANCELLED')
    expect(contracts()).toHaveLength(rows.length)
    await wrapper.get('[aria-label="排期日期排序"]').setValue('SOURCE')
    await wrapper.get('[aria-label="排期日期字段"]').setValue('INSPECTION')
    await wrapper.get('[aria-label="排期开始日期"]').setValue('2026-09-28')
    await wrapper.get('[aria-label="排期结束日期"]').setValue('2026-09-28')
    expect(contracts()).toEqual(['SC-MARKED', 'SC-CANCELLED', 'SC-REOPENED'])
    await wrapper.get('[aria-label="排期分区筛选"]').setValue('CANCELLED')
    expect(contracts()).toEqual(['SC-CANCELLED'])
    expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    expect(cartonApiMock.setScheduleOrderMarks).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('filters actual source order types together with sections and dates while preserving selections', async () => {
    mockReceiptWorkspace([])
    const rows = [
      pendingScheduleFixture('SC-FORMAL', 4),
      pendingScheduleFixture('SC-PREPARE', 5, { order_type: '备料单', customer_due_date: '2026-09-30' }),
      pendingScheduleFixture('SC-PREPARE-SHIPPED', 6, { order_type: '备料单', schedule_section: 'SHIPPED', customer_due_date: '2026-10-01' }),
      pendingScheduleFixture('SC-SAMPLE', 7, { order_type: '样板单' }),
      pendingScheduleFixture('SC-ACCESSORY', 8, { order_type: '配件' }),
      pendingScheduleFixture('SC-UNTYPED', 9, { order_type: undefined }),
      pendingScheduleFixture('SC-ADDITIONAL', 10, { order_type: '加单' }),
      pendingScheduleFixture('SC-AMENDED', 11, { order_type: '改单' }),
    ]
    mockWeeklySchedule(rows)
    const wrapper = mountView('weekly-check'); await flushPromises()
    await wrapper.get('[aria-label="全部排期"]').trigger('click')
    await wrapper.get('[aria-label="排期日期排序"]').setValue('SOURCE')
    const group = wrapper.get<HTMLSelectElement>('[aria-label="排期订单类型筛选"]')
    const chooseType = (label: string) => group.setValue(group.findAll('option').find(option => option.text() === label)!.element.value)
    const contracts = () => wrapper.get('table tbody').findAll('tr').filter(row => row.find('input').exists())
      .map(row => row.findAll('td')[2]!.find('div').text())
    expect(group.findAll('option').map(option => option.text())).toEqual(['全部类型', '正单', '备料单', '样板单', '正式PO', '未记录类型', '配件'])
    await chooseType('正单')
    expect(contracts()).toEqual(['SC-FORMAL', 'SC-ADDITIONAL', 'SC-AMENDED'])
    expect(wrapper.get('[aria-label="选择排期 SC-AMENDED ITEM-SCHEDULE"]').attributes('disabled')).toBeUndefined()
    expect(wrapper.get('[data-schedule-action="SC-AMENDED ITEM-SCHEDULE"]').attributes('disabled')).toBeUndefined()
    expect(wrapper.get('[aria-label="加单提醒 SC-ADDITIONAL ITEM-SCHEDULE"]').text()).toBe('加单')
    expect(wrapper.find('[aria-label="加单提醒 SC-FORMAL ITEM-SCHEDULE"]').exists()).toBe(false)
    await wrapper.get('[aria-label="选择排期 SC-FORMAL ITEM-SCHEDULE"]').setValue(true)
    await chooseType('备料单')
    expect(contracts()).toEqual(['SC-PREPARE', 'SC-PREPARE-SHIPPED'])
    expect(wrapper.get('[aria-label="排期多选下单标记"]').text()).toContain('1 条不在主表当前页')
    expect(wrapper.get('[aria-label="选择排期 SC-PREPARE ITEM-SCHEDULE"]').attributes('disabled')).toBeDefined()
    await wrapper.get('[aria-label="排期开始日期"]').setValue('2026-10-01')
    await wrapper.get('[aria-label="排期结束日期"]').setValue('2026-10-01')
    expect(contracts()).toEqual(['SC-PREPARE-SHIPPED'])
    await wrapper.get('[aria-label="排期分区筛选"]').setValue('PENDING')
    expect(contracts()).toEqual([])
    expect(group.findAll('option').map(option => option.text())).toContain('样板单')
    await wrapper.get('[aria-label="排期筛选"] .carton-filter-actions').findAll('button').find(button => button.text() === '清空筛选')!.trigger('click')
    expect(wrapper.get<HTMLSelectElement>('[aria-label="排期日期排序"]').element.value).toBe('WORK_PRIORITY')
    expect(contracts()).toHaveLength(rows.length)
    await wrapper.get('[aria-label="排期日期排序"]').setValue('SOURCE')
    expect(contracts()).toEqual(rows.map(row => row.contract_no))
    expect(group.element.value).toBe('ALL')
    expect(wrapper.get('[aria-label="选择排期 SC-FORMAL ITEM-SCHEDULE"]').element).toHaveProperty('checked', true)
    await chooseType('样板单'); expect(contracts()).toEqual(['SC-SAMPLE'])
    await chooseType('配件'); expect(contracts()).toEqual(['SC-ACCESSORY'])
    await chooseType('未记录类型'); expect(contracts()).toEqual(['SC-UNTYPED'])
    expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    expect(cartonApiMock.setScheduleOrderMarks).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('discards an in-flight schedule import response after changing factory', async () => {
    mockReceiptWorkspace([])
    const batch = mockWeeklySchedule([pendingScheduleFixture('SC-STALE-IMPORT')])
    cartonApiMock.listImports.mockResolvedValue([])
    let resolveUpload!: (batch: CartonImportBatchResponse) => void
    cartonApiMock.uploadWeeklySchedule.mockImplementation(() => new Promise<CartonImportBatchResponse>(resolve => { resolveUpload = resolve }))
    const wrapper = mountView('weekly-check'); await flushPromises()
    expect(cartonApiMock.scheduleOrders).toHaveBeenCalledTimes(1)
    expect(wrapper.text()).not.toContain("Cannot access 'scheduleEvidenceGeneration'")
    await wrapper.get('[aria-label="业务排期导入客户"]').setValue('DICKIE')
    await wrapper.get('[aria-label="业务排期日期"]').setValue('2026-09-01')
    const input = wrapper.get<HTMLInputElement>('[aria-label="选择每周排期文件"]')
    Object.defineProperty(input.element, 'files', { value: [new File(['bytes'], '旧厂排期.xlsx')] })
    await input.trigger('change'); await flushPromises()
    expect(cartonApiMock.uploadWeeklySchedule).toHaveBeenCalledTimes(1)
    routeState.query.factory = 'huadeng'; await flushPromises()
    resolveUpload(batch); await flushPromises()
    expect(wrapper.text()).not.toContain('SC-STALE-IMPORT')
    expect(wrapper.text()).not.toContain('当前文件：')
    expect(wrapper.get('[aria-label="业务排期导入客户"]').element).toHaveProperty('value', '')
    expect(wrapper.findAll('button').find(button => button.text() === '导入业务排期')!.attributes('disabled')).toBeDefined()
    wrapper.unmount()
  })

  it('marks multiple schedule rows across change filters and excludes cancellations from selection', async () => {
    mockReceiptWorkspace([])
    const first = pendingScheduleFixture('SC-PENDING-A', 4, { schedule_change: 'NEW' })
    const second = pendingScheduleFixture('SC-PENDING-B', 5)
    const cancelled = pendingScheduleFixture('SC-CANCELLED', 6, { schedule_section: 'CANCELLED', schedule_change: 'CANCELLED_AFTER_ORDER' })
    const batch = mockWeeklySchedule([first, second, cancelled])
    cartonApiMock.setScheduleOrderMarks.mockResolvedValue({ items: [first, second].map(row => ({ identity: row.schedule_identity, marked: true, demand_snapshot: scheduleDemandSnapshot(row) })), changed_count: 2 })
    const wrapper = mountView('weekly-check'); await flushPromises()
    expect(wrapper.get('[aria-label="选择排期 SC-CANCELLED ITEM-SCHEDULE"]').attributes('disabled')).toBeDefined()
    await wrapper.get('[aria-label="选择排期 SC-PENDING-A ITEM-SCHEDULE"]').setValue(true)
    await wrapper.get('[aria-label="排期变化筛选"]').setValue('UNCHANGED')
    await wrapper.get('[aria-label="选择排期 SC-PENDING-B ITEM-SCHEDULE"]').setValue(true)
    expect(wrapper.get('[aria-label="排期多选下单标记"]').text()).toContain('1 条不在主表当前页')
    await wrapper.get('[aria-label="批量标记排期已下单"]').trigger('click'); await flushPromises()
    expect(cartonApiMock.setScheduleOrderMarks).toHaveBeenCalledWith('huaxing', batch.id,
      [{ source_sheet: 'ITEM表', source_row: 4 }, { source_sheet: 'ITEM表', source_row: 5 }], true)
    expect(wrapper.get('[aria-label="排期多选下单标记"]').text()).toContain('已选 0 条')
    await wrapper.get('[aria-label="已下单 / 历史"]').trigger('click')
    expect(wrapper.get('[data-schedule-action="SC-PENDING-B ITEM-SCHEDULE"]').attributes('disabled')).toBeDefined()
    expect(wrapper.get('[aria-label="统一业务模板核对摘要"]').text()).toContain('已下单 2')
    expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('keeps view order for linked schedules and only marks unlinked rows singly or in bulk', async () => {
    const linked = pendingScheduleFixture('SC-LINKED-MARK', 4, { match_status: 'DATE_MISMATCH', procurement_state: 'ORDERED', manual_ordered: true })
    const first = pendingScheduleFixture('SC-EXTERNAL-SINGLE', 5)
    const second = pendingScheduleFixture('SC-EXTERNAL-BULK', 6)
    const order = { ...orderFixture('CT-LINKED-MARK', businessDateOffset(3), 'PENDING_SUPPLIER'),
      contract_no: linked.contract_no!, item_no: linked.item_no!, customer_po: linked.customer_po, product_order_quantity: '240' }
    mockReceiptWorkspace([order])
    const batch = mockWeeklySchedule([linked, first, second])
    cartonApiMock.listScheduleOrderMarks.mockResolvedValue({
      [linked.schedule_identity!]: { marked: true, actor: '', updated_at: '', matching_order_ids: [order.id] },
    })
    cartonApiMock.setScheduleOrderMark.mockResolvedValue({
      identity: first.schedule_identity, marked: true, demand_snapshot: scheduleDemandSnapshot(first),
    })
    cartonApiMock.setScheduleOrderMarks.mockResolvedValue({
      items: [first, second].map(row => ({ identity: row.schedule_identity, marked: true, demand_snapshot: scheduleDemandSnapshot(row) })), changed_count: 1,
    })
    const wrapper = mountView('weekly-check'); await flushPromises()
    try {
      await wrapper.get('[aria-label="全部排期"]').trigger('click')
      const cell = wrapper.get('[data-schedule-action="SC-LINKED-MARK ITEM-SCHEDULE"]')
      expect(cell.text()).toBe('查看订单')
      expect(cell.attributes('disabled')).toBeUndefined()
      const linkedRow = wrapper.get('tr:has([data-schedule-action="SC-LINKED-MARK ITEM-SCHEDULE"])')
      expect(linkedRow.find('td[data-label="人工已下单"] button').exists()).toBe(false)
      const linkedCheck = linkedRow.get<HTMLInputElement>('input[type="checkbox"]')
      expect(linkedCheck.element.disabled).toBe(true)

      await wrapper.get('[aria-label="标记已下单 SC-EXTERNAL-SINGLE ITEM-SCHEDULE"]').trigger('click'); await flushPromises()
      expect(cartonApiMock.setScheduleOrderMark).toHaveBeenCalledWith('huaxing', batch.id, 'ITEM表', 5, true)
      await wrapper.get('[aria-label="全选本页可办理排期"]').setValue(true)
      expect(linkedCheck.element.checked).toBe(false)
      await wrapper.get('[aria-label="批量标记排期已下单"]').trigger('click'); await flushPromises()
      expect(cartonApiMock.setScheduleOrderMarks).toHaveBeenCalledWith('huaxing', batch.id,
        [{ source_sheet: 'ITEM表', source_row: 5 }, { source_sheet: 'ITEM表', source_row: 6 }], true)
    } finally { wrapper.unmount() }
  })

  it('keeps ambiguous legacy and split candidates eligible for external marking', async () => {
    const legacy = pendingScheduleFixture('SC-LEGACY-MARK', 4, { schedule_customer_code: undefined, source_reference: '', customer_po: '' })
    const legacyOrders = ['CT-LEGACY-A', 'CT-LEGACY-B'].map(number => ({
      ...orderFixture(number, businessDateOffset(3), 'PENDING_SUPPLIER'),
      contract_no: legacy.contract_no!, item_no: legacy.item_no!,
    }))
    const parent = splitLedgerFixture()
    const target = parent.split_records[0]!.targets[0]!
    const split = pendingScheduleFixture(target.contract_no, 5, {
      item_no: parent.item_no, customer_po: target.customer_po, source_reference: '', match_status: 'AMBIGUOUS',
    })
    const direct = { ...orderFixture('CT-SPLIT-CONFLICT', businessDateOffset(3), 'PENDING_SUPPLIER'),
      contract_no: target.contract_no, item_no: parent.item_no, customer_po: target.customer_po }
    mockReceiptWorkspace([...legacyOrders, parent, direct])
    mockWeeklySchedule([legacy, split])
    cartonApiMock.listScheduleOrderMarks.mockResolvedValue({
      [split.schedule_identity!]: { marked: false, actor: '', updated_at: '',
        order_ids: [parent.id], matching_order_ids: [direct.id] },
    })
    const wrapper = mountView('weekly-check'); await flushPromises()
    try {
      await wrapper.get('[aria-label="全部排期"]').trigger('click')
      expect(wrapper.get('[aria-label="标记已下单 SC-LEGACY-MARK ITEM-SCHEDULE"]').attributes('disabled')).toBeUndefined()
      expect(wrapper.get(`[aria-label="标记已下单 ${target.contract_no} ${parent.item_no}"]`).attributes('disabled')).toBeUndefined()
    } finally { wrapper.unmount() }
  })

  it('opens groups with no selection, disables mixed batch creation and replaces it only after continuing', async () => {
    mockReceiptWorkspace([])
    mockWeeklySchedule([pendingScheduleFixture('SC-A', 4), pendingScheduleFixture('SC-B', 5),
      pendingScheduleFixture('SC-OTHER', 6, { item_no: 'OTHER-ITEM' }),
      pendingScheduleFixture('SC-FOREIGN', 7, { schedule_customer_code: 'OTHER', schedule_customer_name: 'Other' }),
      pendingScheduleFixture('SC-STOPPED', 8, { schedule_section: 'CANCELLED' }),
      pendingScheduleFixture('SC-NO-PACKING', 9, { carton_rule: '' })])
    const wrapper = mountView('weekly-check', { CartonScheduleBatchDialog: true }); await flushPromises()
    try {
      await wrapper.get('[aria-label="全部排期"]').trigger('click')
      const create = wrapper.get('[aria-label="批量创建排期订单"]')
      const dialog = wrapper.findComponent(CartonScheduleBatchDialog)
      expect(create.text()).toContain('（0）')
      await create.trigger('click')
      await wrapper.get('[aria-label="查找货号组"]').setValue('ITEM-SCHEDULE')
      expect(wrapper.find('[aria-label="选择分组 Dickie OTHER-ITEM"]').exists()).toBe(false)
      await wrapper.get('[aria-label="选择分组 Dickie ITEM-SCHEDULE"]').trigger('click')
      const picker = wrapper.get('[role="dialog"]')
      expect(dialog.props('open')).toBe(false)
      expect(picker.findAll('input[type="checkbox"]:checked')).toHaveLength(0)
      expect(findButton(wrapper, '下一步，去填纸箱资料（已选 0 条）').attributes('disabled')).toBeDefined()
      await findButton(wrapper, '返回分组列表').trigger('click')
      expect(wrapper.get<HTMLInputElement>('[aria-label="查找货号组"]').element.value).toBe('ITEM-SCHEDULE')
      await wrapper.get('[aria-label="选择分组 Dickie ITEM-SCHEDULE"]').trigger('click')
      await findButton(wrapper, '全选（最多 100 条）').trigger('click')
      await findButton(wrapper, '下一步，去填纸箱资料（已选 2 条）').trigger('click')
      expect(dialog.props('selection').map(row => row.source.contract_no)).toEqual(['SC-A', 'SC-B'])
      dialog.vm.$emit('update:open', false); await flushPromises()
      await wrapper.get('[aria-label="选择排期 SC-OTHER OTHER-ITEM"]').setValue(true)
      expect(wrapper.text()).toContain('已选排期跨客户或跨货号')
      expect(wrapper.get('[aria-label="选择排期 SC-STOPPED ITEM-SCHEDULE"]').attributes('disabled')).toBeDefined()
      expect(create.attributes('disabled')).toBeDefined()
      await create.trigger('click')
      expect(wrapper.find('[aria-label="查找货号组"]').exists()).toBe(false)
      await findButton(wrapper, '按货号重新选择').trigger('click')
      const choose = wrapper.get('[aria-label="选择分组 Dickie OTHER-ITEM"]')
      await choose.trigger('click')
      expect(dialog.props('open')).toBe(false)
      expect(wrapper.text()).toContain('确认下一步后将替换主表当前选择')
      await findButton(wrapper, '全选（最多 100 条）').trigger('click')
      await findButton(wrapper, '下一步，去填纸箱资料（已选 1 条）').trigger('click')
      expect(dialog.props('selection').map(row => row.source.contract_no)).toEqual(['SC-OTHER'])
      dialog.vm.$emit('update:open', false); await flushPromises()
      await findButton(wrapper, '清空排期选择').trigger('click')
      await wrapper.get('[aria-label="选择排期 SC-A ITEM-SCHEDULE"]').setValue(true)
      await wrapper.get('[aria-label="选择排期 SC-FOREIGN ITEM-SCHEDULE"]').setValue(true)
      expect(wrapper.text()).toContain('已选排期跨客户或跨货号')
      expect(create.attributes('disabled')).toBeDefined()
      await findButton(wrapper, '清空排期选择').trigger('click')
      const missingPacking = wrapper.get('[aria-label="选择排期 SC-NO-PACKING ITEM-SCHEDULE"]')
      expect(missingPacking.attributes('disabled')).toBeUndefined()
      await missingPacking.setValue(true)
      expect(wrapper.text()).toContain('数量或内外箱装箱数需要先核对')
      expect(create.attributes('disabled')).toBeDefined()
      expect(cartonApiMock.setScheduleOrderMarks).not.toHaveBeenCalled()
      expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    } finally { wrapper.unmount() }
  })

  it('unchecks only the source removed from the batch dialog', async () => {
    mockReceiptWorkspace([])
    mockWeeklySchedule([pendingScheduleFixture('SC-KEEP', 4), pendingScheduleFixture('SC-REMOVE', 5)])
    const wrapper = mountView('weekly-check', { CartonScheduleBatchDialog: true }); await flushPromises()
    try {
      await wrapper.get('[aria-label="全部排期"]').trigger('click')
      const keep = wrapper.get<HTMLInputElement>('[aria-label="选择排期 SC-KEEP ITEM-SCHEDULE"]')
      const remove = wrapper.get<HTMLInputElement>('[aria-label="选择排期 SC-REMOVE ITEM-SCHEDULE"]')
      await keep.setValue(true); await remove.setValue(true)
      const create = wrapper.get('[aria-label="批量创建排期订单"]')
      await create.trigger('click')
      const dialog = wrapper.getComponent(CartonScheduleBatchDialog)
      const source = dialog.props('selection').find(row => row.source.contract_no === 'SC-REMOVE')!
      dialog.vm.$emit('remove-source', source); await flushPromises()
      expect(keep.element.checked).toBe(true)
      expect(remove.element.checked).toBe(false)
      expect(create.text()).toContain('（1）')
    } finally { wrapper.unmount() }
  })

  it('opens a row picker with only the anchor selected and carries choices through search and sorting', async () => {
    mockReceiptWorkspace([])
    mockWeeklySchedule([pendingScheduleFixture('IN-VIEW', 4, { inspection_window: '09/18', carton_rule: '2/12' }),
      pendingScheduleFixture('HIDDEN', 5, { order_type: '加单', customer_po: 'PO-CUSTOMER-ONLY', source_reference: 'SO-BUSINESS-ONLY', customer_due_date: businessDateOffset(4) }),
      pendingScheduleFixture('NO-DUE', 6, { customer_due_date: '', source_customer_due_date: '' }),
      pendingScheduleFixture('REVIEW', 7, { date_review_required: true }),
      pendingScheduleFixture('ORDERED', 8, { order_no: 'CT-ORDERED' })])
    const wrapper = mountView('weekly-check', { CartonScheduleBatchDialog: true }); await flushPromises()
    try {
      await wrapper.get('[aria-label="全部排期"]').trigger('click')
      await wrapper.get('[aria-label="顶部搜索"]').setValue('IN-VIEW')
      await wrapper.get('[aria-label="同货号批下 IN-VIEW"]').trigger('click')
      const picker = wrapper.get('[role="dialog"]')
      const dialog = wrapper.findComponent(CartonScheduleBatchDialog)
      expect(dialog.props('open')).toBe(false)
      const rows = () => picker.findAll('tbody tr')
      expect(rows().map(row => row.get('td:nth-child(2)').text())).toEqual(['IN-VIEW当前点入', 'HIDDEN筛选外'])
      expect(rows()[0]!.text()).toContain('2/12')
      expect(rows()[0]!.text()).toContain('09/18')
      expect(rows()[1]!.text()).toContain('加单')
      expect(picker.text()).toContain('已排除 3 条')
      expect(picker.text()).toContain('缺少完整客户交期')
      expect(picker.text()).toContain('来源资料需要先核对')
      expect(picker.text()).toContain('已下单或当前来源不可下单')
      const check = (contract: string) => picker.get<HTMLInputElement>(`input[aria-label^="勾选排期 ${contract} ·"]`)
      expect(check('IN-VIEW').element.checked).toBe(true)
      expect(check('HIDDEN').element.checked).toBe(false)
      await check('HIDDEN').setValue(true)
      await picker.get('input[type="search"]').setValue('so-business-only')
      expect(rows()).toHaveLength(1)
      expect(check('HIDDEN').element.checked).toBe(true)
      expect(findButton(wrapper, '下一步，去填纸箱资料（已选 2 条）').exists()).toBe(true)
      await picker.get('input[type="search"]').setValue('po-customer-only')
      expect(check('HIDDEN').element.checked).toBe(true)
      await picker.get('input[type="search"]').setValue('IN-VIEW')
      expect(check('IN-VIEW').element.checked).toBe(true)
      await picker.get('input[type="search"]').setValue('')
      await picker.get('select').setValue('SHIPPING')
      expect(rows()[0]!.text()).toContain('HIDDEN')
      expect(check('IN-VIEW').element.checked).toBe(true)
      expect(check('HIDDEN').element.checked).toBe(true)
      await findButton(wrapper, '仅勾筛选内').trigger('click')
      expect(check('HIDDEN').element.checked).toBe(false)
      await picker.findAll('button').find(button => button.text() === '清空')!.trigger('click')
      expect(findButton(wrapper, '下一步，去填纸箱资料（已选 0 条）').attributes('disabled')).toBeDefined()
      await findButton(wrapper, '全选（最多 100 条）').trigger('click')
      await findButton(wrapper, '下一步，去填纸箱资料（已选 2 条）').trigger('click')
      expect(dialog.props('open')).toBe(true)
      expect(dialog.props('selection').map(row => row.source.contract_no)).toEqual(['IN-VIEW', 'HIDDEN'])
    } finally { wrapper.unmount() }
  })

  it('cancels a row picker without replacing the main-table selection', async () => {
    mockReceiptWorkspace([])
    mockWeeklySchedule([pendingScheduleFixture('SELECTED', 4), pendingScheduleFixture('ANOTHER', 5, { item_no: 'OTHER' })])
    const wrapper = mountView('weekly-check', { CartonScheduleBatchDialog: true }); await flushPromises()
    try {
      await wrapper.get('[aria-label="全部排期"]').trigger('click')
      const prior = wrapper.get<HTMLInputElement>('[aria-label="选择排期 SELECTED ITEM-SCHEDULE"]')
      const other = wrapper.get<HTMLInputElement>('[aria-label="选择排期 ANOTHER OTHER"]')
      await prior.setValue(true)
      await wrapper.get('[aria-label="同货号批下 ANOTHER"]').trigger('click')
      expect(wrapper.get('[role="dialog"]').text()).toContain('确认下一步后将替换主表当前选择')
      expect(prior.element.checked).toBe(true)
      expect(other.element.checked).toBe(false)
      await wrapper.get('[aria-label="关闭同货号排期选择"]').trigger('click')
      expect(wrapper.find('[role="dialog"]').exists()).toBe(false)
      expect(prior.element.checked).toBe(true)
      expect(other.element.checked).toBe(false)
      expect(wrapper.findComponent(CartonScheduleBatchDialog).props('open')).toBe(false)
    } finally { wrapper.unmount() }
  })

  it('prevents starting a row batch when the connection is lost', async () => {
    mockReceiptWorkspace([])
    mockWeeklySchedule([pendingScheduleFixture('OFFLINE-BATCH', 4)])
    const online = vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(true)
    const wrapper = mountView('weekly-check', { CartonScheduleBatchDialog: true })
    try {
      await flushPromises()
      await wrapper.get('[aria-label="全部排期"]').trigger('click')
      const shortcut = wrapper.get('[aria-label="同货号批下 OFFLINE-BATCH"]')
      expect(shortcut.attributes('disabled')).toBeUndefined()
      await shortcut.trigger('click')
      online.mockReturnValue(false)
      window.dispatchEvent(new Event('offline')); await flushPromises()
      expect(findButton(wrapper, '下一步，去填纸箱资料（已选 1 条）').attributes('disabled')).toBeDefined()
      await wrapper.get('[aria-label="关闭同货号排期选择"]').trigger('click')
      expect(wrapper.find('button[aria-label="同货号批下 OFFLINE-BATCH"]:enabled').exists()).toBe(false)
      expect(wrapper.get('[aria-label="批量创建排期订单"]').attributes('disabled')).toBeDefined()
      expect(wrapper.findComponent(CartonScheduleBatchDialog).props('open')).toBe(false)
    } finally { online.mockRestore(); wrapper.unmount() }
  })

  it('collects eligible authorized rows across pages and caps a shortcut at 100 including its originating row', async () => {
    mockReceiptWorkspace([])
    const rows = Array.from({ length: 102 }, (_, index) => pendingScheduleFixture('GROUP-' + index, index + 4))
    rows[101]!.item_no = 'ｉｔｅｍ-SCHEDULE'
    rows.push(pendingScheduleFixture('BLOCKED', 106, { date_review_required: true }))
    rows.push(pendingScheduleFixture('DENIED', 107, { can_operate_source: false }))
    rows.push(pendingScheduleFixture('OTHER-CUSTOMER', 108, { schedule_customer_code: 'OTHER', schedule_customer_name: 'Other' }))
    const ambiguous = pendingScheduleFixture('AMBIGUOUS', 109)
    rows.push(ambiguous)
    mockWeeklySchedule(rows)
    cartonApiMock.listScheduleOrderMarks.mockResolvedValue({
      [ambiguous.schedule_identity!]: { marked: false, actor: '', updated_at: '', matching_order_ids: [], ambiguous_order_ids: ['NEEDS-REVIEW'] },
    })
    const wrapper = mountView('weekly-check', { CartonScheduleBatchDialog: true }); await flushPromises()
    try {
      await wrapper.get('[aria-label="全部排期"]').trigger('click')
      await wrapper.get('[aria-label="选择排期 GROUP-0 ITEM-SCHEDULE"]').setValue(true)
      const range = wrapper.get('[aria-label="排期所选范围"]')
      await range.findAll('button').find(button => button.text().includes('一键带上同货号其余 101 条'))!.trigger('click')
      expect(wrapper.get('[aria-label="批量创建排期订单"]').text()).toContain('（100）')
      await wrapper.findAll('button').find(button => button.text() === '清空排期选择')!.trigger('click')
      await wrapper.get('[aria-label="全选本页可办理排期"]').setValue(true)
      await wrapper.get('[aria-label="排期下一页"]').trigger('click')
      await wrapper.get('[aria-label="全选本页可办理排期"]').setValue(true)
      await wrapper.get('[aria-label="排期下一页"]').trigger('click')
      await wrapper.get('[aria-label="全选本页可办理排期"]').setValue(true)
      expect(wrapper.text()).toContain('每批最多 100 条')
      expect(wrapper.get('[aria-label="批量创建排期订单"]').attributes('disabled')).toBeDefined()
      await findButton(wrapper, '清空排期选择').trigger('click')
      await wrapper.get('[aria-label="同货号批下 GROUP-101"]').trigger('click')
      const picker = wrapper.get('[role="dialog"]')
      expect(picker.text()).toContain('可下单 102 条')
      expect(picker.get<HTMLInputElement>('input[type="checkbox"]:checked').attributes('aria-label')).toContain('GROUP-101')
      expect(picker.text()).toContain('当前点入')
      const pagination = picker.get('[aria-label="选单排期分页"]')
      await pagination.findAll('button').find(button => button.text() === '上一页')!.trigger('click')
      expect(picker.text()).toContain('8 / 9 页')
      expect(findButton(wrapper, '下一步，去填纸箱资料（已选 1 条）').exists()).toBe(true)
      await findButton(wrapper, '全选（最多 100 条）').trigger('click')
      expect(picker.text()).toContain('本次其余 2 条请分批办理')
      await picker.get('input[type="search"]').setValue('GROUP-101')
      expect(picker.get<HTMLInputElement>('input[type="checkbox"]').element.checked).toBe(true)
      await findButton(wrapper, '下一步，去填纸箱资料（已选 100 条）').trigger('click')
      const selected = wrapper.findComponent(CartonScheduleBatchDialog).props('selection')
      expect(selected).toHaveLength(100)
      expect(selected.some(row => row.source.contract_no === 'GROUP-101')).toBe(true)
      expect(selected.every(row => row.source.customer_code === 'DICKIE' && row.source.contract_no?.startsWith('GROUP-'))).toBe(true)
    } finally { wrapper.unmount() }
  })

  it('offers a saved batch draft after remount only to the same identity and factory', async () => {
    mockReceiptWorkspace([])
    const source = pendingScheduleFixture('GROUP-DRAFT', 4)
    const batch = mockWeeklySchedule([source, pendingScheduleFixture('GROUP-NEW', 5, { item_no: 'OTHER' })])
    authStoreState.currentUser = { id: 'batch-draft-test', identity: { employment_epoch: 1, effective_context_key: 'scope' } }
    const key = JSON.stringify(['batch-draft-test', 1, 'scope'])
    writeScheduleBatchDraft(window.localStorage, key, 'huaxing', { preview: [{ batchId: batch.id, source }],
      papers: [{ packaging_type: '外箱', paper_quality: '', specification: '', dimension_unit: 'cm', unit: '个' }],
      planned: '', configId: '', configRevision: 0, note: '', rush: false, rushReason: '', overrides: {} })
    try {
      const wrapper = mountView('weekly-check', { CartonScheduleBatchDialog: true }); await flushPromises()
      expect(findButton(wrapper, '继续上次草稿').exists()).toBe(true)
      await wrapper.get('[aria-label="全部排期"]').trigger('click')
      await wrapper.get('[aria-label="选择排期 GROUP-DRAFT ITEM-SCHEDULE"]').setValue(true)
      await wrapper.get('[aria-label="选择排期 GROUP-NEW OTHER"]').setValue(true)
      expect(wrapper.get('[aria-label="批量创建排期订单"]').attributes('disabled')).toBeDefined()
      await wrapper.get('[aria-label="同货号批下 GROUP-NEW"]').trigger('click')
      expect(wrapper.text()).not.toContain('还有一份未提交的批量草稿')
      await findButton(wrapper, '下一步，去填纸箱资料（已选 1 条）').trigger('click')
      expect(wrapper.text()).toContain('还有一份未提交的批量草稿')
      await wrapper.findAll('button').find(button => button.text() === '继续旧草稿')!.trigger('click')
      expect(wrapper.findComponent(CartonScheduleBatchDialog).props('open')).toBe(true)
      wrapper.unmount()
      const remounted = mountView('weekly-check', { CartonScheduleBatchDialog: true }); await flushPromises()
      expect(findButton(remounted, '继续上次草稿').exists()).toBe(true)
      authStoreState.currentUser = { id: 'other-user', identity: { employment_epoch: 1, effective_context_key: 'scope' } }; await flushPromises()
      expect(remounted.get('[aria-label="批量创建排期订单"]').text()).toContain('同货号批量下单（0）')
      authStoreState.currentUser = { id: 'batch-draft-test', identity: { employment_epoch: 1, effective_context_key: 'scope' } }; await flushPromises()
      await remounted.get('[aria-label="全部排期"]').trigger('click')
      await remounted.get('[aria-label="同货号批下 GROUP-NEW"]').trigger('click')
      await findButton(remounted, '下一步，去填纸箱资料（已选 1 条）').trigger('click')
      await remounted.findAll('button').find(button => button.text() === '放弃旧草稿，按这次选的排期重开')!.trigger('click')
      expect(remounted.findComponent(CartonScheduleBatchDialog).props('selection')[0]!.source.item_no).toBe('OTHER')
      expect(remounted.findComponent(CartonScheduleBatchDialog).props('open')).toBe(true)
      remounted.unmount()
    } finally {
      clearScheduleBatchDraft(window.localStorage, key, 'huaxing')
      authStoreState.currentUser = null
    }
  })

  it('refreshes the saved batch source marks and updates the same schedule page', async () => {
    mockReceiptWorkspace([])
    const source = pendingScheduleFixture('SC-BATCH-REFRESH')
    mockWeeklySchedule([source])
    cartonApiMock.listScheduleOrderMarks.mockResolvedValue({ [source.schedule_identity!]: {
      marked: false, actor: '', updated_at: '', matching_order_ids: [], ambiguous_order_ids: ['OBSOLETE'],
    } })
    const wrapper = mountView('weekly-check', { CartonScheduleBatchDialog: true }); await flushPromises()
    const action = '[data-schedule-action="SC-BATCH-REFRESH ITEM-SCHEDULE"]'
    expect(wrapper.get(action).text()).not.toBe('查看订单')
    const placed = { ...orderFixture('CT-BATCH-NEW', businessDateOffset(6)), contract_no: source.contract_no,
      customer_po: source.customer_po, item_no: source.item_no, customer_code: source.customer_code }
    cartonApiMock.scheduleOrders.mockResolvedValue([placed])
    cartonApiMock.listScheduleOrderMarks.mockResolvedValue({ [source.schedule_identity!]: {
      marked: false, actor: '', updated_at: '', matching_order_ids: [placed.id], explicit_order_ids: [placed.id], ambiguous_order_ids: [],
    } })
    cartonApiMock.listScheduleOrderMarks.mockClear()
    wrapper.findComponent(CartonScheduleBatchDialog).vm.$emit('saved', [placed]); await flushPromises()
    expect(cartonApiMock.listScheduleOrderMarks).toHaveBeenCalledOnce()
    expect(wrapper.get(action).text()).toBe('查看订单')
    wrapper.unmount()
  })

  it.each(['review', 'mark'])('keeps the other Huakang A selection when the %s group is processed', async (first) => {
    const placed = pendingScheduleFixture('SC-PLACED-A', 4)
    const pending = pendingScheduleFixture('SC-UNPLACED-A', 5, { order_type: '加单', match_status: 'REVIEW_REQUIRED' })
    const order = { ...orderFixture('CT-PLACED-A', businessDateOffset(8), 'COMPLETED'), factory_id: 'huakang-a',
      contract_no: placed.contract_no!, item_no: placed.item_no!, customer_po: placed.source_reference! }
    mockReceiptWorkspace([order])
    cartonApiMock.scheduleOrders.mockResolvedValue([order])
    const batch = mockWeeklySchedule([placed, pending])
    batch.factory_id = 'huakang-a'
    const review = { batch_id: batch.id, order_id: order.id, changes: ['数量'], confirmed: true,
      review_fingerprint: 'a'.repeat(64), review_fields: [{ field: '数量', before: '7000', after: '4920' }] }
    let changes = true, marked = false
    cartonApiMock.listScheduleOrderMarks.mockImplementation(async () => ({
      [placed.schedule_identity!]: { marked: false, matching_order_ids: [order.id], explicit_order_ids: [order.id],
        decision: changes ? review : { ...review, changes: [], review_fields: [] } },
      [pending.schedule_identity!]: { marked },
    }))
    cartonApiMock.setScheduleOrderMarks.mockImplementation(async () => { marked = true; return { items: [{
      identity: pending.schedule_identity, marked, demand_snapshot: scheduleDemandSnapshot(pending),
    }] } })
    cartonApiMock.reviewScheduleChanges.mockImplementation(async () => { changes = false; return { reviewed_count: 1 } })
    const w = mountView('weekly-check', {}, true, 'huakang-a'); await flushPromises()
    const toolbar = '[aria-label="排期多选下单标记"]'
    const reviewButton = '[aria-label="批量确认排期已核对"]', markButton = '[aria-label="批量标记排期已下单"]'
    const placedCheckbox = '[aria-label="选择排期 SC-PLACED-A ITEM-SCHEDULE"]'
    try {
      await w.get('[aria-label="全部排期"]').trigger('click')
      const row = w.get(placedCheckbox).element.closest('tr')!
      const quantity = row.querySelector<HTMLElement>('td[data-label="数量"]')!
      row.querySelector('summary')!.click()
      const dragSelection = vi.spyOn(window, 'getSelection').mockReturnValueOnce({ isCollapsed: false } as Selection)
      try {
        quantity.click(); await flushPromises()
        expect(w.find(toolbar).exists()).toBe(false)
      } finally { dragSelection.mockRestore() }
      quantity.click(); await flushPromises()
      expect(w.get(reviewButton).text()).toContain('确认已核对（1）')
      expect(w.find(markButton).exists()).toBe(false)
      quantity.click(); await flushPromises()
      expect(w.find(toolbar).exists()).toBe(false)
      await w.get(placedCheckbox).setValue(true)
      await w.get('[aria-label="选择排期 SC-UNPLACED-A ITEM-SCHEDULE"]').setValue(true)
      expect(w.get(markButton).text()).toContain('标记已下单（1）')
      expect(w.get(reviewButton).text()).toContain('确认已核对（1）')
      async function finishReview() {
        await w.get(reviewButton).trigger('click')
        expect(w.get('[role="dialog"]').text()).toContain('7,000')
        expect(w.get('[role="dialog"]').text()).toContain('4,920')
        expect(cartonApiMock.reviewScheduleChanges).not.toHaveBeenCalled()
        await findButton(w, '保存核对结果').trigger('click'); await flushPromises()
        expect(cartonApiMock.reviewScheduleChanges).toHaveBeenCalledWith('huakang-a', [
          { batch_id: batch.id, source_sheet: 'ITEM表', source_row: 4, expected_fingerprint: 'a'.repeat(64) },
        ])
      }
      async function finishMark() {
        await w.get(markButton).trigger('click'); await flushPromises()
        expect(cartonApiMock.setScheduleOrderMarks).toHaveBeenCalledWith('huakang-a', batch.id, [{ source_sheet: 'ITEM表', source_row: 5 }], true)
      }
      if (first === 'review') {
        await finishReview()
        expect(w.get(toolbar).text()).toContain('已选 1 条'); expect(w.find(reviewButton).exists()).toBe(false)
        await finishMark()
      } else {
        await finishMark()
        expect(w.get(toolbar).text()).toContain('已选 1 条'); expect(w.find(markButton).exists()).toBe(false)
        await finishReview()
      }
      expect(w.find(toolbar).exists()).toBe(false)
      expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    } finally { window.getSelection()?.removeAllRanges(); w.unmount() }
  })

  it('keeps changed Huakang A external purchases in their original reconfirmation with evidence and a reason', async () => {
    const prior = pendingScheduleFixture('SC-EXTERNAL-A', 4, { quantity: 7000, manual_ordered: true })
    const current = { ...prior, quantity: 4920 }
    mockReceiptWorkspace([])
    const batch = mockWeeklySchedule([current]); batch.factory_id = 'huakang-a'
    cartonApiMock.listScheduleOrderMarks.mockResolvedValue({
      [current.schedule_identity!]: { marked: true, demand_snapshot: scheduleDemandSnapshot(prior),
        decision: { batch_id: batch.id, confirmed: true, order_id: '', changes: ['数量'] } },
    })
    cartonApiMock.setScheduleOrderMark.mockResolvedValue({ identity: current.schedule_identity, marked: true, demand_snapshot: scheduleDemandSnapshot(current) })
    const w = mountView('weekly-check', {}, true, 'huakang-a'); await flushPromises()
    try {
      expect(w.get('[aria-label="选择排期 SC-EXTERNAL-A ITEM-SCHEDULE"]').attributes('disabled')).toBeDefined()
      await w.get('[aria-label="重新确认已下单 SC-EXTERNAL-A ITEM-SCHEDULE"]').trigger('click')
      expect(w.get('[role="dialog"]').text()).toContain('7000 → 4920')
      expect(w.find('[aria-label="复核后改为待下单"]').exists()).toBe(true)
      await w.get('[aria-label="排期下单复核理由"]').setValue('已与供应商复核新数量')
      await w.get('[aria-label="确认复核排期已下单"]').trigger('click'); await flushPromises()
      expect(cartonApiMock.setScheduleOrderMark).toHaveBeenCalledWith('huakang-a', batch.id, 'ITEM表', 4, true, '已与供应商复核新数量')
      expect(cartonApiMock.setScheduleOrderMarks).not.toHaveBeenCalled()
      expect(cartonApiMock.reviewScheduleChanges).not.toHaveBeenCalled()
    } finally { w.unmount() }
  })

  it('opens read-only Huakang A candidates even for one ambiguous order and keeps cancellation independent', async () => {
    const rows = [pendingScheduleFixture('SC-MAYBE-A', 4), pendingScheduleFixture('SC-MARKED-MAYBE-A', 5, { manual_ordered: true })]
    const candidate = { ...orderFixture('CT-CANDIDATE-A', businessDateOffset(7), 'COMPLETED'), factory_id: 'huakang-a' }
    mockReceiptWorkspace([candidate]); cartonApiMock.scheduleOrders.mockResolvedValue([candidate])
    cartonApiMock.selectedOrders.mockResolvedValue([candidate])
    cartonApiMock.orderScheduleChanges.mockResolvedValue({ items: [] })
    const batch = mockWeeklySchedule(rows); batch.factory_id = 'huakang-a'
    cartonApiMock.listScheduleOrderMarks.mockResolvedValue(Object.fromEntries(rows.map(row => [
      row.schedule_identity, { marked: Boolean(row.manual_ordered), matching_order_ids: [], ambiguous_order_ids: [candidate.id] },
    ])))
    cartonApiMock.setScheduleOrderMark.mockResolvedValue({ identity: rows[1]!.schedule_identity, marked: false })
    const w = mountView('weekly-check', {}, true, 'huakang-a'); await flushPromises()
    try {
      await w.get('[aria-label="全部排期"]').trigger('click')
      for (const row of rows) expect(w.get('[aria-label="选择排期 ' + row.contract_no + ' ITEM-SCHEDULE"]').attributes('disabled')).toBeDefined()
      await w.get('[aria-label="先核对候选订单 SC-MAYBE-A ITEM-SCHEDULE"]').trigger('click')
      expect(w.get('[role="dialog"]').text()).toContain(candidate.order_no)
      expect(w.find('[aria-label="排期多选下单标记"]').exists()).toBe(false)
      expect(cartonApiMock.createOrder).not.toHaveBeenCalled(); expect(cartonApiMock.setScheduleOrderMark).not.toHaveBeenCalled()
      expect(w.get('[role="dialog"]').text()).toContain('PO-SC-MAYBE-A')
      await w.get('[aria-label="查看候选订单 CT-CANDIDATE-A 明细"]').trigger('click'); await flushPromises()
      expect(cartonApiMock.selectedOrders).toHaveBeenCalledWith('huakang-a', [candidate.order_no])
      await w.get('button[aria-label="关闭订单明细"]').trigger('click')
      await w.get('[aria-label="取消已下单标记 SC-MARKED-MAYBE-A ITEM-SCHEDULE"]').trigger('click'); await flushPromises()
      expect(cartonApiMock.setScheduleOrderMark).toHaveBeenCalledWith('huakang-a', batch.id, 'ITEM表', 5, false)
    } finally { w.unmount() }
  })

  it('opens the existing Huakang A confirmation entry without acknowledging or editing the pending order, while the completed row stays in history', async () => {
    const open = pendingScheduleFixture('SC-OPEN-A', 5)
    const finished = pendingScheduleFixture('SC-CLOSED-A', 6)
    const orderFor = (row: CartonImportPreviewRow, status: string) => ({
      ...orderFixture('CT-' + row.contract_no!, '2026-12-06', status), factory_id: 'huakang-a',
      contract_no: row.contract_no!, customer_po: row.source_reference!, item_no: row.item_no!,
    })
    const placed = orderFor(open, 'PENDING_SUPPLIER')
    const closed = orderFor(finished, 'COMPLETED')
    mockReceiptWorkspace([placed, closed])
    cartonApiMock.scheduleOrders.mockResolvedValue([closed])
    const batch = mockWeeklySchedule([open, finished])
    batch.factory_id = 'huakang-a'
    cartonApiMock.listScheduleOrderMarks.mockResolvedValue({
      [open.schedule_identity!]: { marked: false, matching_order_ids: [], explicit_order_ids: [],
        decision: { batch_id: batch.id, order_id: placed.id, changes: ['验货日期'], confirmed: true,
          review_fingerprint: 'a'.repeat(64), review_fields: [{ field: '验货日期', before: '2026-12-09', after: '2026-12-05' }],
          inspection_review: { fingerprint: 'e'.repeat(64), direction: 'EARLIER', previous_inspection: '2026-12-09', inspection: '2026-12-05',
            required_arrival: '2026-12-02', planned_arrival: '2026-12-06', late_days: 4, rush: false,
            remaining_lines: [{ packaging_type: '外箱', unit: '个', remaining_quantity: '12' }], order_no: placed.order_no, order_revision: 1 } } },
      [finished.schedule_identity!]: { marked: false, matching_order_ids: [closed.id], explicit_order_ids: [closed.id],
        decision: { batch_id: batch.id, order_id: closed.id, changes: [], confirmed: true } },
    })
    const w = mountView('weekly-check', {}, true, 'huakang-a'); await flushPromises()
    try {
      expect(w.get('table.weekly-schedule-table').text()).not.toContain('SC-CLOSED-A')
      await findButton(w, '确认已核对').trigger('click'); await flushPromises()
      expect(w.text()).toContain('外箱 12 个')
      expect(w.text()).toContain('按原定到仓日会晚 4 天')
      expect(cartonApiMock.reviewScheduleChange).not.toHaveBeenCalled()
      await findButton(w, '保存核对结果').trigger('click'); await flushPromises()
      expect(cartonApiMock.reviewScheduleChanges).toHaveBeenCalledWith('huakang-a', [{
        batch_id: batch.id, source_sheet: 'ITEM表', source_row: 5, expected_fingerprint: 'a'.repeat(64),
        inspection_action: { order_no: placed.order_no, expected_revision: 1, expected_fingerprint: 'e'.repeat(64) },
      }])
      await w.get('[aria-label="已下单 / 历史"]').trigger('click')
      expect(w.get('table.weekly-schedule-table').text()).toContain('SC-CLOSED-A')
    } finally { w.unmount() }
  })

  it('shows effective manual demand after a withdrawal and clears the change immediately on reconfirmation', async () => {
    mockReceiptWorkspace([])
    const before = pendingScheduleFixture('SC-REVIEW', 4, { quantity: 360, carton_rule: '6' })
    const current = { ...before, quantity: 408, carton_rule: '12', inspection_window: 'TBD', manual_ordered: true }
    const batch = mockWeeklySchedule([current])
    cartonApiMock.listScheduleOrderMarks.mockResolvedValue({ [current.schedule_identity!]: {
      marked: true, actor: '仓管', updated_at: '', demand_snapshot: scheduleDemandSnapshot({ ...before, quantity: 720 }),
      effective_snapshot: scheduleDemandSnapshot(before), decision: { changes: ['数量', '装箱'], batch_id: batch.id, order_id: '', confirmed: true } } })
    cartonApiMock.setScheduleOrderMark.mockResolvedValue({ identity: current.schedule_identity, marked: true, demand_snapshot: scheduleDemandSnapshot(current) })
    const wrapper = mountView('weekly-check'); await flushPromises()
    expect(wrapper.get('table.weekly-schedule-table').text()).toContain('排期有新变动待核')
    await wrapper.get('[aria-label="重新确认已下单 SC-REVIEW ITEM-SCHEDULE"]').trigger('click'); await flushPromises()
    expect(wrapper.text()).toContain('产品数量：360 → 408')
    expect(wrapper.text()).toContain('装箱：6 → 12')
    expect(wrapper.text()).not.toContain('产品数量：720')
    expect(wrapper.text()).not.toContain('验货日期：')
    expect(wrapper.get('[aria-label="确认复核排期已下单"]').attributes('disabled')).toBeUndefined()
    expect(cartonApiMock.setScheduleOrderMark).not.toHaveBeenCalled()
    await wrapper.get('[aria-label="排期下单复核理由"]').setValue('供应商已确认新增需求')
    await wrapper.get('[aria-label="确认复核排期已下单"]').trigger('click'); await flushPromises()
    expect(cartonApiMock.setScheduleOrderMark).toHaveBeenCalledWith('huaxing', batch.id, 'ITEM表', 4, true, '供应商已确认新增需求')
    expect(wrapper.find('[aria-label="重新确认已下单 SC-REVIEW ITEM-SCHEDULE"]').exists()).toBe(false)
    await wrapper.get('[aria-label="已下单 / 历史"]').trigger('click')
    expect(wrapper.get('[aria-label="取消已下单标记 SC-REVIEW ITEM-SCHEDULE"]').text()).toContain('已下单')
    expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('does not reuse a linked order whose PO conflicts with the fallback source PO', async () => {
    const placed = { ...orderFixture('CT-PO-A', businessDateOffset(5), 'PENDING_SUPPLIER'),
      contract_no: 'SC-PO-FALLBACK', item_no: 'ITEM-SCHEDULE', customer_po: 'PO-A' }
    mockReceiptWorkspace([placed])
    const current = pendingScheduleFixture('SC-PO-FALLBACK', 4, { source_reference: '', customer_po: 'PO-B', order_id: placed.id })
    mockWeeklySchedule([current])
    cartonApiMock.listScheduleOrderMarks.mockResolvedValue({ [current.schedule_identity!]: { marked: false, actor: '', updated_at: '', order_ids: [placed.id] } })
    const wrapper = mountView('weekly-check'); await flushPromises()
    const button = wrapper.get('[data-schedule-action="SC-PO-FALLBACK ITEM-SCHEDULE"]')
    expect(button.text()).toBe('按此下单')
    await button.trigger('click'); await flushPromises()
    expect(wrapper.get<HTMLInputElement>('[aria-label="客户 PO"]').element.value).toBe('PO-B')
    expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it.each([false, true])('consumes current PO-less proof and keeps ambiguity safe: %s', async ambiguous => {
    const source = pendingScheduleFixture('SC-NO-PO-PROOF', 4, { match_basis: 'CONTRACT_ITEM_QUANTITY_PACKING',
      match_status: 'AMBIGUOUS', procurement_state: 'REVIEW', order_id: 'OLD-SNAPSHOT' })
    const placed = { ...orderFixture('CT-NO-PO-PROOF', businessDateOffset(5), 'CONFIRMED'),
      contract_no: source.contract_no!, item_no: source.item_no!, customer_po: '', product_order_quantity: '240',
      schedule_quantity_matches: [{ version: 1 as const, basis: 'CONTRACT_ITEM_QUANTITY_PACKING' as const,
        factory_id: 'huaxing', customer_code: 'dickie', contract_no: 'sc-no-po-proof', item_no: 'item-schedule',
        schedule_identity: source.schedule_identity!, source_identity: 'CURRENT-BUSINESS', source_batch_id: 'BATCH-ORDER-ACTIONS',
        source_sheet: 'ITEM表', source_row: 4, quantity: '240', carton_rule: '0/12', ambiguous, reason: '当前证明' }] }
    mockReceiptWorkspace([placed]); mockWeeklySchedule([source])
    const wrapper = mountView('weekly-check'); await flushPromises()
    const action = wrapper.get('[data-schedule-action="SC-NO-PO-PROOF ITEM-SCHEDULE"]')
    if (ambiguous) {
      expect(action.text()).toBe('先核对候选订单')
      expect(action.attributes('disabled')).toBeDefined()
      expect(wrapper.text()).toContain('数量及装箱匹配待核对')
      expect(wrapper.find('[aria-label="发送排期订单 SC-NO-PO-PROOF 给供应商"]').exists()).toBe(false)
    } else {
      expect(action.text()).toBe('查看订单')
      expect(action.attributes('aria-label')).toBe('查看订单 SC-NO-PO-PROOF ITEM-SCHEDULE')
      expect(wrapper.text()).toContain('已建单 · 待确认')
      expect(wrapper.get('[aria-label="发送排期订单 SC-NO-PO-PROOF 给供应商"]').attributes('disabled')).toBeUndefined()
      await action.trigger('click'); await flushPromises()
      expect(wrapper.get('[data-testid="order-detail-overlay"]').text()).toContain('CT-NO-PO-PROOF')
    }
    expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('refreshes PO-less proof after importing a new source without a page reload', async () => {
    const source = pendingScheduleFixture('SC-IMPORT-PROOF', 4, { match_basis: 'CONTRACT_ITEM_QUANTITY_PACKING', match_status: 'MATCHED' })
    const plain = { ...orderFixture('CT-IMPORT-PROOF', businessDateOffset(5), 'CONFIRMED'),
      contract_no: source.contract_no!, item_no: source.item_no!, customer_po: '', product_order_quantity: '240' }
    const current = { ...plain, schedule_quantity_matches: [{ version: 1 as const, basis: 'CONTRACT_ITEM_QUANTITY_PACKING' as const,
      factory_id: 'huaxing', customer_code: 'dickie', contract_no: 'sc-import-proof', item_no: 'item-schedule',
      schedule_identity: source.schedule_identity!, source_identity: 'CURRENT-BUSINESS', source_batch_id: 'BATCH-ORDER-ACTIONS',
      source_sheet: 'ITEM表', source_row: 4, quantity: '240', carton_rule: '0/12', ambiguous: false, reason: '当前证明' }] }
    mockReceiptWorkspace([plain])
    const batch = mockWeeklySchedule([source])
    cartonApiMock.listImports.mockResolvedValue([])
    cartonApiMock.uploadWeeklySchedule.mockResolvedValue(batch)
    let finishRead!: (orders: typeof current[]) => void
    cartonApiMock.scheduleOrders.mockResolvedValueOnce([plain])
      .mockImplementationOnce(() => new Promise(resolve => { finishRead = resolve }))
    const wrapper = mountView('weekly-check'); await flushPromises()
    await wrapper.get('[aria-label="业务排期导入客户"]').setValue('DICKIE')
    const input = wrapper.get<HTMLInputElement>('[aria-label="选择每周排期文件"]')
    Object.defineProperty(input.element, 'files', { configurable: true, value: [new File(['schedule'], 'new-proof.xlsx')] })
    await input.trigger('change'); await flushPromises()
    expect(cartonApiMock.scheduleOrders).toHaveBeenCalledTimes(2)
    expect(wrapper.get('[data-schedule-action="SC-IMPORT-PROOF ITEM-SCHEDULE"]').attributes('disabled')).toBeDefined()
    finishRead([current]); await flushPromises()
    expect(wrapper.get('[data-schedule-action="SC-IMPORT-PROOF ITEM-SCHEDULE"]').text()).toBe('查看订单')
    expect(wrapper.text()).toContain('CT-IMPORT-PROOF')
    expect(wrapper.text()).toContain('已建单 · 待确认')
    expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('opens schedule placement from loaded details when history contains only summaries', async () => {
    mockReceiptWorkspace([])
    const source = pendingScheduleFixture('SC-SUMMARY-DETAIL', 5)
    const batch = mockWeeklySchedule([source])
    const summary = { ...batch, detail_loaded: false, parse_summary: { ...batch.parse_summary, rows: [] } }
    cartonApiMock.listImportsPage.mockImplementation(async (_factory: string, filters: { types?: string[] } = {}) => {
      const weekly = (filters.types ?? []).includes('WEEKLY_SCHEDULE')
      return { items: weekly ? [summary] : [], total: weekly ? 1 : 0 }
    })
    cartonApiMock.importDetail.mockResolvedValue(batch)
    const wrapper = mountView('weekly-check'); await flushPromises()
    expect(cartonApiMock.importDetail).toHaveBeenCalledWith('huaxing', batch.id)
    const action = wrapper.get('[data-schedule-action="SC-SUMMARY-DETAIL ITEM-SCHEDULE"]')
    expect(action.attributes('disabled')).toBeUndefined()
    await action.trigger('click'); await flushPromises()
    const form = wrapper.get('[data-testid="order-form-overlay"] form')
    expect(form.get<HTMLInputElement>('[aria-label="合同号"]').element.value).toBe(source.contract_no)
    expect(form.get<HTMLInputElement>('[aria-label="客户 PO"]').element.value).toBe(source.customer_po || '')
    expect(form.get<HTMLInputElement>('[aria-label="订单数量"]').element.value).toBe(String(source.quantity))
    expect(form.text()).toContain('ITEM表 第 5 行')
    expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('retains live evidence when a reminder-mode switch supersedes the initial batch list', async () => {
    mockReceiptWorkspace([])
    let finish!: (value: { items: CartonImportBatchResponse[]; total: number }) => void
    cartonApiMock.listImportsPage.mockReturnValueOnce(new Promise(resolve => { finish = resolve }))
    const wrapper = mountView('weekly-check'); await flushPromises()
    await findButton(wrapper, '下周查货提醒').trigger('click'); await flushPromises()
    expect(cartonApiMock.scheduleEvidence).toHaveBeenCalledWith('huaxing', undefined)
    finish({ items: [], total: 0 }); await flushPromises()
    expect(wrapper.text()).not.toContain('未连接 · 只读预览')
    wrapper.unmount()
  })

  it('disables schedule sending as soon as combined evidence fails while details are still reading', async () => {
    const order = { ...orderFixture('SEND-SCHEDULE', businessDateOffset(3)), item_no: 'ITEM-SCHEDULE', customer_po: 'PO-SC-SEND-SCHEDULE' }
    mockReceiptWorkspace([order])
    const batch = mockWeeklySchedule([pendingScheduleFixture(order.contract_no, 4, { order_id: order.id })])
    const wrapper = mountView('weekly-check')
    let finish!: (result: CartonImportBatchResponse) => void
    try {
      await flushPromises()
      await wrapper.get('[aria-label="全部排期"]').trigger('click')
      const send = '[aria-label="发送排期订单 SC-SEND-SCHEDULE 给供应商"]'
      expect(wrapper.find(send).exists()).toBe(true)
      cartonApiMock.listImportsPage.mockResolvedValueOnce({ items: [{ ...batch, detail_loaded: false }], total: 1 })
      cartonApiMock.scheduleEvidence.mockRejectedValueOnce(new Error('排期关联读取超时'))
      cartonApiMock.importDetail.mockReturnValueOnce(new Promise(resolve => { finish = resolve }))
      await findButton(wrapper, '刷新').trigger('click')
      await flushPromises()
      expect(cartonApiMock.importDetail).toHaveBeenCalledWith('huaxing', batch.id)
      expect(wrapper.text()).toContain('SC-SEND-SCHEDULE')
      expect(wrapper.find(send).exists()).toBe(false)
      finish(batch)
      await flushPromises()
      expect(wrapper.text()).toContain('排期关联读取超时')
      expect(wrapper.text()).toContain('未连接 · 只读预览')
    } finally { wrapper.unmount() }
  })

  it('falls back to the requested import detail when combined evidence contains a different batch', async () => {
    mockReceiptWorkspace([])
    const batch = mockWeeklySchedule([pendingScheduleFixture('SC-CURRENT-ONLY', 4)])
    cartonApiMock.listImportsPage.mockImplementation(async (_factory: string, filters: { types?: string[] } = {}) =>
      filters.types?.includes('WEEKLY_SCHEDULE') ? { items: [{ ...batch, detail_loaded: false }], total: 1 } : { items: [], total: 0 })
    cartonApiMock.scheduleEvidence.mockResolvedValue({ orders: [], marks: {}, batch: { ...batch, id: 'OTHER-BATCH' } })
    cartonApiMock.importDetail.mockResolvedValue(batch)
    const wrapper = mountView('weekly-check')
    try {
      await flushPromises()
      expect(cartonApiMock.scheduleEvidence).toHaveBeenCalledWith('huaxing', batch.id)
      expect(cartonApiMock.importDetail).toHaveBeenCalledWith('huaxing', batch.id)
      expect(wrapper.text()).toContain('SC-CURRENT-ONLY')
    } finally { wrapper.unmount() }
  })

  it('loads mark coordinates for the visible page and refreshes them after paging', async () => {
    mockReceiptWorkspace([])
    const rows = Array.from({ length: 51 }, (_, index) => pendingScheduleFixture('SC-MARK-' + String(index).padStart(2, '0'), index + 4))
    const batch = mockWeeklySchedule(rows)
    cartonApiMock.listImportsPage.mockImplementation(async (_factory: string, filters: { types?: string[] } = {}) =>
      filters.types?.includes('WEEKLY_SCHEDULE') ? { items: [{ ...batch, detail_loaded: false }], total: 1 } : { items: [], total: 0 })
    cartonApiMock.scheduleEvidence.mockResolvedValue({ orders: [], marks: {}, batch })
    const wrapper = mountView('weekly-check'); await flushPromises()
    expect(cartonApiMock.scheduleEvidence).toHaveBeenCalledWith('huaxing', batch.id)
    expect(cartonApiMock.importDetail).not.toHaveBeenCalled()
    expect(scheduleMarksApiMock.get.mock.lastCall?.[3]).toHaveLength(50)
    const first = scheduleMarksApiMock.get.mock.lastCall?.[3]
    await wrapper.get('[aria-label="排期下一页"]').trigger('click')
    await flushPromises()
    const second = scheduleMarksApiMock.get.mock.lastCall?.[3]
    expect(second).toHaveLength(1)
    expect(first).not.toContainEqual(second[0])
    wrapper.unmount()
  })

  it.each(['MISSING', 'REVIEW', 'ERROR'])('shows %s carton-mark hints without blocking ordering', async status => {
    mockReceiptWorkspace([])
    mockWeeklySchedule([pendingScheduleFixture('SC-MARK-HINT', 4)])
    if (status === 'ERROR') scheduleMarksApiMock.get.mockRejectedValue(new Error('箱唛连接失败'))
    else scheduleMarksApiMock.get.mockImplementation(async (factory_id: string, batch_id: string) => ({ factory_id, batch_id,
      rows: [{ source_sheet: 'ITEM表', source_row: 4, status, asset_ids: [] }], assets: [] }))
    const wrapper = mountView('weekly-check'); await flushPromises()
    expect(wrapper.get('[aria-label="排期箱唛状态 SC-MARK-HINT ITEM-SCHEDULE"]').text()).toContain(
      status === 'MISSING' ? '暂无已确认箱唛' : status === 'REVIEW' ? '关联待核' : '读取失败')
    expect(wrapper.get('[data-schedule-action="SC-MARK-HINT ITEM-SCHEDULE"]').attributes('disabled')).toBeUndefined()
    const rules = wrapper.get('button[aria-controls="carton-schedule-rules"]')
    expect(rules.attributes('aria-expanded')).toBe('false')
    await rules.trigger('click')
    expect(rules.attributes('aria-expanded')).toBe('true')
    expect(wrapper.get('[aria-label="排期箱唛提示"]').text()).toContain('没有已确认箱唛也可下单')
    wrapper.unmount()
  })

  it('opens uploaded pre-order carton marks as exact read-only originals', async () => {
    mockReceiptWorkspace([])
    mockWeeklySchedule([pendingScheduleFixture('SC-MARK-HINT', 4)])
    scheduleMarksApiMock.get.mockImplementation(async (factory_id: string, batch_id: string) => ({ factory_id, batch_id,
      rows: [{ source_sheet: 'ITEM表', source_row: 4, source_fingerprint: 'a'.repeat(64), status: 'UPLOADED', asset_ids: ['FILE-1'] }],
      assets: [{ id: 'FILE-1', file_name: '箱唛原件.pdf', usage_status: 'READY' }] }))
    const wrapper = mountView('weekly-check'); await flushPromises()
    expect(wrapper.get('[aria-label="查看排期箱唛 SC-MARK-HINT ITEM-SCHEDULE"]').text()).toContain('已确认（1）')
    await wrapper.get('[aria-label="查看排期箱唛 SC-MARK-HINT ITEM-SCHEDULE"]').trigger('click'); await flushPromises()
    expect(wrapper.getComponent(CartonQuickAssetLibrary).props()).toMatchObject({ factoryId: 'huaxing', documentContext: {source: 'SCHEDULE', sheet: 'ITEM表', row: 4, fingerprint: 'a'.repeat(64)}, readOnly: true })
    expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('does not fetch carton-mark data for a schedule reader without mark permission', async () => {
    mockReceiptWorkspace([])
    mockWeeklySchedule([pendingScheduleFixture('SC-MARK-HINT', 4)])
    authStoreMock.can.mockImplementation((permission: string) => permission !== 'carton_mark:read')
    const wrapper = mountView('weekly-check'); await flushPromises()
    expect(scheduleMarksApiMock.get).not.toHaveBeenCalled()
    expect(wrapper.get('[aria-label="排期箱唛状态 SC-MARK-HINT ITEM-SCHEDULE"]').text()).toContain('无查看权限')
    expect(wrapper.get('[data-schedule-action="SC-MARK-HINT ITEM-SCHEDULE"]').attributes('disabled')).toBeUndefined()
    wrapper.unmount()
  })

  it('opens the department library using asset read without legacy mark permission', async () => {
    mockReceiptWorkspace([])
    authStoreMock.can.mockImplementation((permission: string) => permission !== 'carton_mark:read')
    const access = vi.spyOn(quickAccess, 'canQuickAsset').mockImplementation((_auth, factory, department, action) => factory === 'huaxing' && department === 'pmc-warehouse' && action === 'read')
    const wrapper = mountView('carton-marks', { CartonQuickAssetLibrary: true })
    try {
      await flushPromises()
      expect(wrapper.getComponent(CartonQuickAssetLibrary).props()).toMatchObject({ factoryId: 'huaxing', audience: 'warehouse' })
      expect(wrapper.findComponent({ name: 'CartonMarkAssetLibrary' }).exists()).toBe(false)
      expect(wrapper.find('[data-testid="order-materials-entry"]').exists()).toBe(false)
      expect(wrapper.get('[aria-label="订单管理子页面"]').text()).toContain('箱唛资料库')
    } finally { wrapper.unmount(); access.mockRestore() }
  })

  it('refreshes v1 hints on focus without schedule upload buttons and opens exact read-only originals', async () => {
    mockReceiptWorkspace([])
    mockWeeklySchedule([pendingScheduleFixture('SC-QUICK-HINT', 4)])
    authStoreMock.can.mockImplementation((permission: string) => permission !== 'carton_mark:read')
    const access = vi.spyOn(quickAccess, 'canQuickAsset').mockImplementation((_auth, factory, department, action) => factory === 'huaxing' && department === 'pmc-warehouse' && action === 'read')
    scheduleMarksApiMock.get.mockImplementation(async (factory_id: string, batch_id: string) => ({ factory_id, batch_id, source_policy: 'ASSET_V1',
      rows: [{ source_sheet: 'ITEM表', source_row: 4, status: 'MISSING', asset_ids: [] }], assets: [] }))
    const wrapper = mountView('weekly-check', { CartonQuickAssetLibrary: true })
    try {
      await flushPromises()
      for (const label of ['快速上传', '上传箱唛资料', '刷新箱唛状态']) expect(wrapper.findAll('button').some(button => button.text() === label)).toBe(false)
      const previousReads = scheduleMarksApiMock.get.mock.calls.length
      scheduleMarksApiMock.get.mockImplementation(async (factory_id: string, batch_id: string) => ({ factory_id, batch_id, source_policy: 'ASSET_V1',
        rows: [{ source_sheet: 'ITEM表', source_row: 4, source_fingerprint: 'a'.repeat(64), status: 'UPLOADED', status_label: '待确认（1）', asset_ids: ['QUICK-1'] }],
        assets: [{ id: 'QUICK-1', file_name: '快速资料.pdf', usage_status: 'PENDING' }] }))
      window.dispatchEvent(new Event('focus')); await flushPromises()
      expect(scheduleMarksApiMock.get.mock.calls.length).toBeGreaterThan(previousReads)
      const preview = wrapper.get('[aria-label="查看排期箱唛 SC-QUICK-HINT ITEM-SCHEDULE"]')
      expect(preview.text()).toContain('箱唛')
      expect(preview.text()).toContain('待确认（1）')
      await preview.trigger('click'); await flushPromises()
      expect(wrapper.getComponent(CartonQuickAssetLibrary).props()).toMatchObject({ factoryId: 'huaxing', documentContext: {source: 'SCHEDULE', sheet: 'ITEM表', row: 4, fingerprint: 'a'.repeat(64)}, readOnly: true })
      expect(wrapper.get('[data-schedule-action="SC-QUICK-HINT ITEM-SCHEDULE"]').attributes('disabled')).toBeUndefined()
      expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    } finally { wrapper.unmount(); access.mockRestore() }
  })

  it('refreshes schedule hints when returning from the document library without a manual refresh button', async () => {
    mockReceiptWorkspace([])
    mockWeeklySchedule([pendingScheduleFixture('SC-MARK-HINT', 4)])
    scheduleMarksApiMock.get.mockImplementation(async (factory_id: string, batch_id: string) => ({ factory_id, batch_id,
      rows: [{ source_sheet: 'ITEM表', source_row: 4, status: 'MISSING', asset_ids: [] }], assets: [] }))
    const wrapper = mountView('weekly-check'); await flushPromises()
    try {
      expect(wrapper.findAll('button').some(button => button.text() === '刷新箱唛状态')).toBe(false)
      routeState.query.tab = 'carton-marks'; await flushPromises()
      scheduleMarksApiMock.get.mockImplementation(async (factory_id: string, batch_id: string) => ({ factory_id, batch_id,
        rows: [{ source_sheet: 'ITEM表', source_row: 4, source_fingerprint: 'a'.repeat(64), status: 'UPLOADED', asset_ids: ['NEW'] }], assets: [] }))
      routeState.query.tab = 'weekly-check'; await flushPromises()
      expect(wrapper.get('[aria-label="查看排期箱唛 SC-MARK-HINT ITEM-SCHEDULE"]').text()).toContain('已确认（1）')
      expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    } finally { wrapper.unmount() }
  })

  it.each(['正单', '加单', '改单'])('prefills a %s order from schedule information and reuses the saved draft instead of placing it twice', async (orderType) => {
    mockReceiptWorkspace([])
    cartonApiMock.scheduleOrders.mockImplementation(async () => {
      const saved = cartonApiMock.createOrder.mock.results.at(-1)
      return saved?.type === 'return' ? [await saved.value] : []
    })
    const source = pendingScheduleFixture('SC-SCHEDULE-NEW', 4, { order_type: orderType,
      split_source: 'SC-ORIGINAL', source_item_no: '10218840069' })
    mockWeeklySchedule([source])
    const wrapper = mountView('weekly-check'); await flushPromises()
    await wrapper.get('[data-schedule-action="SC-SCHEDULE-NEW ITEM-SCHEDULE"]').trigger('click')
    const form = wrapper.get('[data-testid="order-form-overlay"] form')
    for (const [label, value] of [['订单客户', 'Dickie'], ['合同号', source.contract_no!], ['客户 PO', source.customer_po!],
      ['货号', 'ITEM-SCHEDULE'], ['产品名称', '消防车'], ['订单数量', '240'], ['客户交期', businessDateOffset(12)],
      ['计划交期', businessDateOffset(9)], ['纸品类型 1', '外箱'], ['每箱个数 1', '12']]) {
      expect(form.get<HTMLInputElement>(`input[aria-label="${label}"]`).element.value).toBe(value)
    }
    expect(form.find('input[aria-label="纸品类型 2"]').exists()).toBe(false)
    expect((form.get('input[aria-label=\"纸箱数量 1\"]').element as HTMLInputElement).value).toBe('20')
    expect(form.get<HTMLTextAreaElement>('[aria-label="订单备注"]').element.value).toContain(source.source_reference)
    expect(form.get<HTMLTextAreaElement>('[aria-label="订单备注"]').element.value).toContain('拆单来源：SC-ORIGINAL')
    expect(form.get<HTMLTextAreaElement>('[aria-label="订单备注"]').element.value).toContain('原表产品编号：10218840069')
    expect(form.find('[aria-label="业务排期加单提示"]').exists()).toBe(orderType === '加单')
    expect(form.get<HTMLTextAreaElement>('[aria-label="订单备注"]').element.value.includes('业务排期订单类型：加单')).toBe(orderType === '加单')
    expect(form.get<HTMLTextAreaElement>('[aria-label="订单备注"]').element.value.includes('业务排期订单类型：改单')).toBe(orderType === '改单')
    expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    await form.get('input[aria-label="纸质 1"]').setValue('A33+B')
    await form.get('input[aria-label="规格 1"]').setValue('18*12.5')
    await form.trigger('submit'); await flushPromises()
    expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    expect(form.text()).toContain('请按 长*宽*高 填写三组正数，例如 25*20*15')
    await form.get('input[aria-label="规格 1"]').setValue('18 12.5 17.25')
    await form.trigger('submit'); await flushPromises()
    expect(cartonApiMock.createOrder).toHaveBeenCalledWith(expect.objectContaining({ status: 'CONFIRMED',
      schedule_source: { batch_id: 'BATCH-ORDER-ACTIONS', source_sheet: 'ITEM表', source_row: 4 },
      contract_no: 'SC-SCHEDULE-NEW', customer_po: source.customer_po, item_no: source.item_no,
      customer_code: 'DICKIE', product_order_quantity: 240, customer_due_date: businessDateOffset(12),
      lines: [expect.objectContaining({ packaging_type: '外箱', specification: '18*12.5*17.25', usage_quantity: 12 })] }))
    expect(wrapper.find('[data-testid="order-form-overlay"]').exists()).toBe(false)
    expect(wrapper.text()).toContain('已建单 · 待确认')
    expect(wrapper.get('[data-schedule-action="SC-SCHEDULE-NEW ITEM-SCHEDULE"]').text()).toBe('查看订单')
    cartonApiMock.selectedOrders.mockResolvedValue([await cartonApiMock.createOrder.mock.results[0]!.value])
    await wrapper.get('[data-schedule-action="SC-SCHEDULE-NEW ITEM-SCHEDULE"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('[data-testid="order-detail-overlay"]').exists()).toBe(true)
    expect(wrapper.get('[data-testid="order-detail-overlay"]').text().includes('业务排期订单类型：加单')).toBe(orderType === '加单')
    expect(cartonApiMock.createOrder).toHaveBeenCalledTimes(1)
    expect(cartonApiMock.setScheduleOrderMarks).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('remembers the source order after choosing a differently named carton customer and reloading', async () => {
    mockReceiptWorkspace([])
    cartonApiMock.scheduleOrders.mockImplementation(async () => {
      const saved = cartonApiMock.createOrder.mock.results.at(-1)
      return saved?.type === 'return' ? [await saved.value] : []
    })
    const source = pendingScheduleFixture('SC-CUSTOMER-CHOICE', 4, {
      schedule_customer_code: undefined, schedule_customer_name: undefined,
      customer_code: '', customer_name: 'ABU ISSA', source_customer_name: 'ABU ISSA',
    })
    mockWeeklySchedule([source])
    const wrapper = mountView('weekly-check'); await flushPromises()
    await wrapper.get('[data-schedule-action="SC-CUSTOMER-CHOICE ITEM-SCHEDULE"]').trigger('click')
    const form = wrapper.get('[data-testid="order-form-overlay"] form')
    expect(form.get<HTMLInputElement>('[aria-label="订单客户"]').element.value).toBe('')
    await form.get('[aria-label="订单客户"]').trigger('focus')
    await wrapper.get('[aria-label="选择客户 Dickie"]').trigger('click')
    await form.get('input[aria-label="纸质 1"]').setValue('A33+B')
    await form.get('input[aria-label="规格 1"]').setValue('18*12.5*17.25')
    await form.trigger('submit'); await flushPromises()
    expect(cartonApiMock.createOrder, form.text()).toHaveBeenCalledTimes(1)
    expect(wrapper.get('[data-schedule-action="SC-CUSTOMER-CHOICE ITEM-SCHEDULE"]').text()).toBe('查看订单')
    const saved = await cartonApiMock.createOrder.mock.results[0]!.value
    wrapper.unmount()
    cartonApiMock.listOrders.mockResolvedValue([saved])
    cartonApiMock.listScheduleOrderMarks.mockResolvedValue({
      [source.schedule_identity!]: { marked: false, actor: '', updated_at: '', order_ids: [saved.id] },
    })
    const reloaded = mountView('weekly-check'); await flushPromises()
    expect(reloaded.get('[data-schedule-action="SC-CUSTOMER-CHOICE ITEM-SCHEDULE"]').text()).toBe('查看订单')
    await reloaded.get('[data-schedule-action="SC-CUSTOMER-CHOICE ITEM-SCHEDULE"]').trigger('click')
    expect(reloaded.find('[data-testid="order-detail-overlay"]').exists()).toBe(true)
    expect(cartonApiMock.createOrder).toHaveBeenCalledTimes(1)
    expect(cartonApiMock.setScheduleOrderMarks).not.toHaveBeenCalled()
    reloaded.unmount()
  })

  it('discards a late bulk mark response after changing factory', async () => {
    mockReceiptWorkspace([])
    const source = pendingScheduleFixture('SC-LATE-MARK')
    const batch = mockWeeklySchedule([source])
    const otherBatch = { ...batch, id: 'BATCH-HUADENG', factory_id: 'huadeng',
      parse_summary: { ...batch.parse_summary, rows: [pendingScheduleFixture('SC-HUADENG-MARK')] } }
    cartonApiMock.listImports.mockImplementation(async (factory: string, type: string) =>
      type === 'WEEKLY_SCHEDULE' ? [factory === 'huadeng' ? otherBatch : batch] : [])
    let resolveMark!: (result: { items: Array<{ identity: string; marked: boolean }>; changed_count: number }) => void
    cartonApiMock.setScheduleOrderMarks.mockImplementation(() => new Promise(resolve => { resolveMark = resolve }))
    const wrapper = mountView('weekly-check'); await flushPromises()
    await wrapper.get('[aria-label="选择排期 SC-LATE-MARK ITEM-SCHEDULE"]').setValue(true)
    await wrapper.get('[aria-label="批量标记排期已下单"]').trigger('click')
    routeState.query.factory = 'huadeng'; await flushPromises()
    resolveMark({ items: [{ identity: source.schedule_identity!, marked: true }], changed_count: 1 })
    await flushPromises()
    expect(wrapper.text()).not.toContain('已标记 1 条业务排期')
    expect(wrapper.get('[aria-label="统一业务模板核对摘要"]').text()).toContain('已下单 0')
    expect(wrapper.get('[aria-label="排期多选下单标记"]').text()).toContain('已选 0 条')
    wrapper.unmount()
  })

  it('keeps uncertain source dates and packing visible without guessing order inputs', async () => {
    mockReceiptWorkspace([])
    mockWeeklySchedule([pendingScheduleFixture('SC-UNCERTAIN', 4, { customer_due_date: '',
      source_customer_due_date: '9/21-50% 9/30-100%', date_review_required: true, carton_rule: '0/12/1' })])
    const wrapper = mountView('weekly-check'); await flushPromises()
    await wrapper.get('[data-schedule-action="SC-UNCERTAIN ITEM-SCHEDULE"]').trigger('click')
    const form = wrapper.get('[data-testid="order-form-overlay"] form')
    expect(form.get<HTMLInputElement>('input[aria-label="客户交期"]').element.value).toBe('')
    expect(form.get<HTMLInputElement>('input[aria-label="每箱个数 1"]').element.value).toBe('')
    expect(form.text()).toContain('9/21-50% 9/30-100%')
    expect(form.get<HTMLTextAreaElement>('[aria-label="订单备注"]').element.value).toContain('原表装箱：0/12/1')
    await form.trigger('submit')
    expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    routeState.query.factory = 'huadeng'; await flushPromises()
    expect(wrapper.find('[data-testid="order-form-overlay"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it.each(['read-only', 'other-factory'])('blocks schedule marks and creation for %s access', async access => {
    authStoreMock.can.mockImplementation((permission: string, factory?: string) => permission === 'carton_procurement:read'
      || (access === 'other-factory' && factory === 'huadeng'))
    mockReceiptWorkspace([])
    mockWeeklySchedule([pendingScheduleFixture('SC-DENIED')])
    const wrapper = mountView('weekly-check'); await flushPromises()
    expect(wrapper.get('[aria-label="选择排期 SC-DENIED ITEM-SCHEDULE"]').attributes('disabled')).toBeDefined()
    expect(wrapper.get('[data-schedule-action="SC-DENIED ITEM-SCHEDULE"]').attributes('disabled')).toBeDefined()
    await wrapper.get('[data-schedule-action="SC-DENIED ITEM-SCHEDULE"]').trigger('click')
    expect(wrapper.find('[data-testid="order-form-overlay"]').exists()).toBe(false)
    expect(cartonApiMock.setScheduleOrderMarks).not.toHaveBeenCalled()
    expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('suggests approximate historical item numbers and reuses the selected order snapshot', async () => {
    cartonApiMock.listCustomers.mockResolvedValue([{
      id: 'CC-DICKIE',
      factory_id: 'huaxing',
      customer_code: 'DICKIE',
      customer_name: 'Dickie',
      status: 'ACTIVE',
    }])
    cartonApiMock.listOrders.mockResolvedValue([])
    cartonApiMock.listMovements.mockResolvedValue([])
    cartonApiMock.listInventoryBalances.mockResolvedValue([])
    cartonApiMock.listClosings.mockResolvedValue([])
    cartonApiMock.listExceptions.mockResolvedValue([])
    cartonApiMock.searchOrderHistoryItems.mockResolvedValue([{
      item_no: '203302044',
      customer_code: 'DICKIE',
      customer_name: 'Dickie',
      product_name: '消防车套装',
      latest_order_no: 'HIST-2025-ITEM-001',
      latest_contract_no: 'SC-HIST-LATEST',
      latest_order_date: '2025-08-05',
      latest_product_order_quantity: '3600',
      order_count: 3,
      match_type: 'PREFIX',
      match_score: 899,
      lines: [
        {
          line_no: 1,
          packaging_type: '外箱',
          paper_quality: 'A33+B',
          specification: '31.5 × 11.125 × 11.25',
          dimension_unit: 'in',
          usage_quantity: '120',
          unit: '个',
          unit_price: '3.46',
          currency: 'CNY',
          price_source: '历史合同',
          note: '主箱',
        },
        {
          line_no: 2,
          packaging_type: '内箱',
          paper_quality: 'B3B',
          specification: '15.5 × 10.625 × 5.25',
          dimension_unit: 'in',
          usage_quantity: '30',
          unit: '个',
          unit_price: '0.96',
          currency: 'CNY',
          price_source: '历史合同',
          note: '内盒',
        },
      ],
    }])

    const wrapper = mountView('orders')
    await flushPromises()
    await openNewRegularOrder(wrapper)
    expect((wrapper.get('input[aria-label="订单客户"]').element as HTMLInputElement).value).toBe('')
    await wrapper.get('input[aria-label="订单客户"]').trigger('focus')
    await wrapper.get('[aria-label="选择客户 Dickie"]').trigger('click')
    await wrapper.get('input[aria-label="合同号"]').setValue('SC-NEW-ORDER')
    await wrapper.get('input[aria-label="订单数量"]').setValue('888')
    await wrapper.get('input[aria-label="货号"]').setValue('20330204')
    await new Promise((resolve) => setTimeout(resolve, 260))
    await flushPromises()

    expect(cartonApiMock.searchOrderHistoryItems).toHaveBeenCalledWith(
      'huaxing',
      '20330204',
      'DICKIE',
    )
    expect(wrapper.get('[aria-label="历史货号候选"]').text()).toContain('前缀匹配')
    await wrapper.get('button[aria-label="复用历史货号 203302044 Dickie"]').trigger('mousedown')
    await flushPromises()

    expect((wrapper.get('input[aria-label="货号"]').element as HTMLInputElement).value).toBe('203302044')
    expect((wrapper.get('input[aria-label="产品名称"]').element as HTMLInputElement).value).toBe('消防车套装')
    expect((wrapper.get('input[aria-label="订单客户"]').element as HTMLInputElement).value).toBe('Dickie')
    expect((wrapper.get('input[aria-label="合同号"]').element as HTMLInputElement).value).toBe('SC-NEW-ORDER')
    expect((wrapper.get('input[aria-label="订单数量"]').element as HTMLInputElement).value).toBe('888')
    expect((wrapper.get('input[aria-label="纸质 1"]').element as HTMLInputElement).value).toBe('A33+B')
    expect((wrapper.get('input[aria-label="规格 2"]').element as HTMLInputElement).value).toBe('15.5 × 10.625 × 5.25')
    expect((wrapper.get('input[aria-label="每箱个数 2"]').element as HTMLInputElement).value).toBe('30')
    expect(wrapper.text()).toContain('本次合同、数量和日期仍需单独填写')
  })

  it('exports selected orders as one cumulative reconciliation workbook', async () => {
    const first = orderFixture('CT-COMBINE-001', businessDateOffset(4), 'CONFIRMED')
    const second = orderFixture('CT-COMBINE-002', businessDateOffset(6), 'PENDING_SUPPLIER')
    cartonApiMock.listCustomers.mockResolvedValue([])
    cartonApiMock.listOrders.mockResolvedValue([first, second])
    cartonApiMock.listMovements.mockResolvedValue([])
    cartonApiMock.listInventoryBalances.mockResolvedValue([])
    cartonApiMock.listClosings.mockResolvedValue([])
    cartonApiMock.listExceptions.mockResolvedValue([])
    let downloadedFilename = ''
    const downloadSpy = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
      downloadedFilename = this.download
    })

    const wrapper = mountView('orders')
    await flushPromises()
    await wrapper.get('input[aria-label="选择订单 CT-COMBINE-001"]').setValue(true)
    await wrapper.get('input[aria-label="选择订单 CT-COMBINE-002"]').setValue(true)
    await findButton(wrapper, '导出累计对账表').trigger('click')
    await flushPromises()

    expect(cartonApiMock.exportPurchaseOrders).toHaveBeenCalledWith(
      'huaxing',
      expect.arrayContaining(['CT-COMBINE-001', 'CT-COMBINE-002']),
    )
    expect(downloadedFilename).toMatch(/^纸箱累计对账表_\d{4}-\d{2}-\d{2}\.xlsx$/)
    expect(downloadedFilename).not.toContain('.zip')
    expect(wrapper.text()).toContain('已将 2 张订单合并导出为累计对账表')
    expect(wrapper.get('[role="status"]').text()).toContain('已将 2 张订单合并为累计对账表，文件已开始下载')
    expect(wrapper.get('[role="status"]').text()).toContain('不代表新增下单')
    downloadSpy.mockRestore()
  })

  it('issues a selected batch using only orders with pending supplier changes', async () => {
    const first = orderFixture('CT-BATCH-ISSUE-001', businessDateOffset(4), 'PENDING_SUPPLIER')
    const second = orderFixture('CT-BATCH-ISSUE-002', businessDateOffset(6), 'COMPLETED')
    cartonApiMock.listCustomers.mockResolvedValue([])
    cartonApiMock.listOrders.mockResolvedValue([first, second])
    cartonApiMock.listMovements.mockResolvedValue([])
    cartonApiMock.listInventoryBalances.mockResolvedValue([])
    cartonApiMock.listClosings.mockResolvedValue([])
    cartonApiMock.listExceptions.mockResolvedValue([])
    cartonApiMock.issuePurchaseOrders.mockResolvedValue({
      blob: new Blob(['issued-batch-xlsx']),
      issueCount: 1,
    })
    let downloadedFilename = ''
    const downloadSpy = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
      downloadedFilename = this.download
    })

    const wrapper = mountView('orders')
    await flushPromises()
    await wrapper.get('input[aria-label="选择订单 CT-BATCH-ISSUE-001"]').setValue(true)
    await wrapper.get('input[aria-label="选择订单 CT-BATCH-ISSUE-002"]').setValue(true)
    await findButton(wrapper, '生成供应商采购单（2）').trigger('click')
    await flushPromises()

    expect(cartonApiMock.issuePurchaseOrders).toHaveBeenCalledWith(
      'huaxing',
      expect.arrayContaining([
        expect.objectContaining({ order_no: 'CT-BATCH-ISSUE-001', revision: 1 }),
        expect.objectContaining({ order_no: 'CT-BATCH-ISSUE-002', revision: 1 }),
      ]),
    )
    expect(downloadedFilename).toMatch(/^供应商采购单批次_\d{4}-\d{2}-\d{2}\.xlsx$/)
    expect(wrapper.get('[role="status"]').text()).toContain('批次文件包含 1 份供应商采购单')
    expect(wrapper.get('[role="status"]').text()).toContain('跳过 1 张既无变化也无历史采购单的订单')
    downloadSpy.mockRestore()
  })

  it('soft-confirms a selected batch that contains a non-initial supplier document', async () => {
    const initialOrder = orderFixture('CT-BATCH-INITIAL', businessDateOffset(4), 'PENDING_SUPPLIER')
    const appendOrder = orderFixture('CT-BATCH-APPEND', businessDateOffset(6), 'PARTIALLY_RECEIVED')
    cartonApiMock.listCustomers.mockResolvedValue([])
    cartonApiMock.listOrders.mockResolvedValue([initialOrder, appendOrder])
    cartonApiMock.listMovements.mockResolvedValue([])
    cartonApiMock.listInventoryBalances.mockResolvedValue([])
    cartonApiMock.listClosings.mockResolvedValue([])
    cartonApiMock.listExceptions.mockResolvedValue([])
    cartonApiMock.getPurchaseOrderContext.mockImplementation(async (_factoryId: string, orderNo: string) => ({
      factory_id: 'huaxing',
      order_no: orderNo,
      order_revision: 1,
      pending_type: orderNo === appendOrder.order_no ? 'APPEND' : 'INITIAL',
      pending_product_quantity: orderNo === appendOrder.order_no ? '100' : '1000',
      pending_line_count: 1,
      can_generate: true,
      latest_document_no: orderNo === appendOrder.order_no ? `${orderNo}-P00` : '',
      historical_baseline: false,
      issues: [],
    }))
    const confirmSpy = vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValueOnce(true)

    const wrapper = mountView('orders')
    await flushPromises()
    await wrapper.get(`input[aria-label="选择订单 ${initialOrder.order_no}"]`).setValue(true)
    await wrapper.get(`input[aria-label="选择订单 ${appendOrder.order_no}"]`).setValue(true)
    const issueButton = findButton(wrapper, '生成供应商采购单（2）')

    await issueButton.trigger('click')
    await flushPromises()
    expect(confirmSpy).not.toHaveBeenCalled()
    let confirmation = wrapper.get('[aria-label="批量采购单确认"]')
    expect(confirmation.text()).toContain('包含 1 张非首次或已生成采购单')
    expect(confirmation.text()).toContain(`${appendOrder.order_no}（追加采购单）`)
    expect(cartonApiMock.issuePurchaseOrders).not.toHaveBeenCalled()
    await confirmation.findAll('button').find(button => button.text() === '取消')!.trigger('click')
    await flushPromises()
    expect(wrapper.get('[role="status"]').text()).toContain('已取消批量生成')

    await issueButton.trigger('click')
    await flushPromises()
    confirmation = wrapper.get('[aria-label="批量采购单确认"]')
    await confirmation.findAll('button').find(button => button.text() === '确认并下载')!.trigger('click')
    await flushPromises()
    expect(cartonApiMock.issuePurchaseOrders).toHaveBeenCalledWith(
      'huaxing',
      expect.arrayContaining([initialOrder, appendOrder]),
    )
    confirmSpy.mockRestore()
  })

  it('soft-confirms and re-batches latest immutable snapshots when selected orders have no new change', async () => {
    const first = orderFixture('CT-BATCH-REUSE-001', businessDateOffset(4), 'COMPLETED')
    const second = orderFixture('CT-BATCH-REUSE-002', businessDateOffset(6), 'COMPLETED')
    cartonApiMock.listCustomers.mockResolvedValue([])
    cartonApiMock.listOrders.mockResolvedValue([first, second])
    cartonApiMock.listMovements.mockResolvedValue([])
    cartonApiMock.listInventoryBalances.mockResolvedValue([])
    cartonApiMock.listClosings.mockResolvedValue([])
    cartonApiMock.listExceptions.mockResolvedValue([])
    cartonApiMock.getPurchaseOrderContext.mockImplementation(async (_factoryId: string, orderNo: string) => ({
      factory_id: 'huaxing',
      order_no: orderNo,
      order_revision: 1,
      pending_type: 'NONE',
      pending_product_quantity: '0',
      pending_line_count: 0,
      can_generate: false,
      latest_document_no: `${orderNo}-P00`,
      historical_baseline: false,
      issues: [{
        id: `ISSUE-${orderNo}`,
        factory_id: 'huaxing',
        order_no: orderNo,
        document_no: `${orderNo}-P00`,
        document_type: 'INITIAL',
        issue_sequence: 1,
        source_order_revision: 1,
        before_product_quantity: '0',
        after_product_quantity: '100',
        product_quantity_delta: '100',
        generated_by: 'admin',
        generated_by_name: '系统管理员',
        generated_at: '2026-09-04T10:00:00+08:00',
      }],
    }))
    cartonApiMock.issuePurchaseOrders.mockResolvedValue({
      blob: new Blob(['reused-batch-xlsx']),
      issueCount: 2,
    })
    const confirmSpy = vi.spyOn(window, 'confirm').mockReturnValue(true)

    const wrapper = mountView('orders')
    await flushPromises()
    await wrapper.get(`input[aria-label="选择订单 ${first.order_no}"]`).setValue(true)
    await wrapper.get(`input[aria-label="选择订单 ${second.order_no}"]`).setValue(true)
    await findButton(wrapper, '生成供应商采购单（2）').trigger('click')
    await flushPromises()

    expect(confirmSpy).not.toHaveBeenCalled()
    const confirmation = wrapper.get('[aria-label="批量采购单确认"]')
    expect(confirmation.text()).toContain('2 张没有新变化、将重新打包最近一次历史快照')
    expect(cartonApiMock.issuePurchaseOrders).not.toHaveBeenCalled()
    await confirmation.findAll('button').find(button => button.text() === '确认并下载')!.trigger('click')
    await flushPromises()
    expect(cartonApiMock.issuePurchaseOrders).toHaveBeenCalledWith('huaxing', expect.arrayContaining([first, second]))
    expect(wrapper.get('[role="status"]').text()).toContain('重新打包历史快照 2 份')
    confirmSpy.mockRestore()
  })

  it('dismisses batch confirmation without issuing when leaving the orders page', async () => {
    const order = orderFixture('CT-BATCH-LEAVE', businessDateOffset(4), 'PARTIALLY_RECEIVED')
    cartonApiMock.listCustomers.mockResolvedValue([])
    cartonApiMock.listMovements.mockResolvedValue([])
    cartonApiMock.listInventoryBalances.mockResolvedValue([])
    cartonApiMock.listClosings.mockResolvedValue([])
    cartonApiMock.listExceptions.mockResolvedValue([])
    cartonApiMock.listOrders.mockResolvedValue([order])
    cartonApiMock.getPurchaseOrderContext.mockResolvedValue({
      factory_id: 'huaxing', order_no: order.order_no, order_revision: 1,
      pending_type: 'APPEND', pending_product_quantity: '100', pending_line_count: 1,
      can_generate: true, latest_document_no: '', historical_baseline: false, issues: [],
    })
    const wrapper = mountView('orders')
    await flushPromises()
    await wrapper.get(`input[aria-label="选择订单 ${order.order_no}"]`).setValue(true)
    await findButton(wrapper, '生成供应商采购单（1）').trigger('click')
    await flushPromises()
    expect(wrapper.find('[aria-label="批量采购单确认"]').exists()).toBe(true)
    routeState.query.tab = 'inventory'
    await flushPromises()
    expect(wrapper.find('[aria-label="批量采购单确认"]').exists()).toBe(false)
    expect(cartonApiMock.issuePurchaseOrders).not.toHaveBeenCalled()
  })

  it('issues only the pending supplier delta and keeps immutable purchase-order history', async () => {
    const order = orderFixture('CT-ISSUE-001', businessDateOffset(6), 'PENDING_SUPPLIER')
    cartonApiMock.listCustomers.mockResolvedValue([])
    cartonApiMock.listOrders.mockResolvedValue([order])
    cartonApiMock.listMovements.mockResolvedValue([])
    cartonApiMock.listInventoryBalances.mockResolvedValue([])
    cartonApiMock.listClosings.mockResolvedValue([])
    cartonApiMock.listExceptions.mockResolvedValue([])
    const initialIssue = {
      id: 'CPI-INITIAL',
      factory_id: 'huaxing',
      order_no: order.order_no,
      document_no: `${order.order_no}-P00`,
      document_type: 'INITIAL',
      issue_sequence: 1,
      source_order_revision: 1,
      before_product_quantity: '0',
      after_product_quantity: '2100',
      product_quantity_delta: '2100',
      generated_by: 'admin',
      generated_by_name: '系统管理员',
      generated_at: '2026-09-04T10:00:00+08:00',
    }
    const pendingContext = {
      factory_id: 'huaxing',
      order_no: order.order_no,
      order_revision: 1,
      pending_type: 'APPEND',
      pending_product_quantity: '1000',
      pending_line_count: 1,
      can_generate: true,
      latest_document_no: initialIssue.document_no,
      historical_baseline: true,
      issues: [initialIssue],
    }
    cartonApiMock.getPurchaseOrderContext
      .mockResolvedValueOnce(pendingContext)
      .mockResolvedValueOnce({
        ...pendingContext,
        pending_type: 'NONE',
        pending_product_quantity: '0',
        pending_line_count: 0,
        can_generate: false,
        latest_document_no: `${order.order_no}-A01`,
        issues: [{
          ...initialIssue,
          id: 'CPI-APPEND',
          document_no: `${order.order_no}-A01`,
          document_type: 'APPEND',
          issue_sequence: 2,
          before_product_quantity: '2100',
          after_product_quantity: '3100',
          product_quantity_delta: '1000',
        }, initialIssue],
      })
    cartonApiMock.issuePurchaseOrder.mockResolvedValue({
      blob: new Blob(['append-xlsx']),
      documentNo: `${order.order_no}-A01`,
    })

    const wrapper = mountView('orders')
    await flushPromises()
    await openOrderMoreActions(wrapper.get(`[data-order-no="${order.order_no}"]`), order.order_no)
    await wrapper.get(`button[aria-label="管理 ${order.order_no} 采购单"]`).trigger('click')
    await flushPromises()

    expect(wrapper.text()).toContain('历史已下单数量已登记为历史基线')
    expect(wrapper.text()).toContain('追加采购单')
    expect(wrapper.text()).toContain('产品数量变化 +1,000')
    expect(wrapper.text()).toContain(initialIssue.document_no)
    await findButton(wrapper, '生成并下载追加采购单').trigger('click')
    await flushPromises()

    expect(cartonApiMock.issuePurchaseOrder).toHaveBeenCalledWith('huaxing', order)
    expect(wrapper.text()).toContain(`${order.order_no}-A01 追加采购单已固定生成并开始下载`)
    expect(wrapper.text()).toContain('当前累计数量与最近一次采购单快照一致')
  })

  it('disables batch export for a selected order after the ledger disconnects', async () => {
    mockReceiptWorkspace([orderFixture('CT-OFFLINE', businessDateOffset(3))])
    const wrapper = mountView('orders')
    await flushPromises()
    await wrapper.get('input[aria-label="选择订单 CT-OFFLINE"]').setValue(true)
    unifiedApiMock.ledger.mockRejectedValue(new Error('连接中断'))
    await findButton(wrapper, '刷新').trigger('click')
    await flushPromises()

    const exportButton = findButton(wrapper, '导出累计对账表')
    expect(exportButton.attributes('disabled')).toBeDefined()
    expect(wrapper.get('[role="status"]').text()).toContain('后端未连接，当前订单不能导出')
    expect(cartonApiMock.exportPurchaseOrders).not.toHaveBeenCalled()
  })

  it('shows a batch export failure beside the button at the current scroll position', async () => {
    const order = orderFixture('CT-EXPORT-FAIL', businessDateOffset(4), 'CONFIRMED')
    cartonApiMock.listCustomers.mockResolvedValue([])
    cartonApiMock.listOrders.mockResolvedValue([order])
    cartonApiMock.listMovements.mockResolvedValue([])
    cartonApiMock.listInventoryBalances.mockResolvedValue([])
    cartonApiMock.listClosings.mockResolvedValue([])
    cartonApiMock.listExceptions.mockResolvedValue([])
    cartonApiMock.exportPurchaseOrders.mockRejectedValue(new Error('订单已不存在'))

    const wrapper = mountView('orders')
    await flushPromises()
    await wrapper.get('input[aria-label="选择订单 CT-EXPORT-FAIL"]').setValue(true)
    await findButton(wrapper, '导出累计对账表').trigger('click')
    await flushPromises()

    expect(wrapper.get('[role="status"]').text()).toContain('合并导出失败：订单已不存在')
    expect(wrapper.get('[role="status"]').text()).toContain('请刷新订单列表后重试')
  })

  it('edits and cancels formal orders through reasoned revision controls', async () => {
    const order = orderFixture('CT-CONTROLLED', businessDateOffset(5))
    cartonApiMock.listCustomers.mockResolvedValue([{
      id: 'CUSTOMER-DICKIE',
      factory_id: 'huaxing',
      customer_code: 'DICKIE',
      customer_name: 'Dickie',
      country_region: '',
      contact_name: '',
      contact_phone: '',
      note: '',
      status: 'ACTIVE',
      revision: 1,
      created_by: 'admin',
      created_by_name: '系统管理员',
      updated_by: 'admin',
      updated_by_name: '系统管理员',
      created_at: '2026-08-05T10:00:00+08:00',
      updated_at: '2026-08-05T10:00:00+08:00',
    }])
    cartonApiMock.listOrders.mockResolvedValue([order])
    cartonApiMock.listMovements.mockResolvedValue([])
    cartonApiMock.listInventoryBalances.mockResolvedValue([])
    cartonApiMock.listClosings.mockResolvedValue([])
    cartonApiMock.listExceptions.mockResolvedValue([])
    cartonApiMock.updateOrder.mockImplementation(async (current: any, payload: any) => ({
      ...current,
      contract_no: payload.contract_no,
      customer_due_date: payload.customer_due_date,
      due_date: payload.due_date,
      note: payload.note,
      revision: current.revision + 1,
    }))
    cartonApiMock.cancelOrder.mockImplementation(async (_factoryId: string, current: any) => {
      const cancelled = {
        ...current,
        status: 'CANCELLED',
        revision: current.revision + 1,
      }
      cartonApiMock.listOrders.mockResolvedValue([cancelled])
      return cancelled
    })

    const wrapper = mountView('orders')
    await flushPromises()

    await openOrderMoreActions(wrapper.get('[data-order-no="CT-CONTROLLED"]'), 'CT-CONTROLLED')
    await wrapper.get('button[aria-label="修改 CT-CONTROLLED 订单"]').trigger('click')
    expect(wrapper.text()).toContain('修改纸箱合同订单 CT-CONTROLLED')
    expect(wrapper.get('input[aria-label="合同号"]').attributes('disabled')).toBeUndefined()
    await wrapper.get('input[aria-label="客户交期"]').setValue(businessDateOffset(10))
    await wrapper.get('textarea[aria-label="订单修改原因"]').setValue('客户确认调整计划交期')
    await wrapper.get('form').trigger('submit')
    await flushPromises()

    expect(cartonApiMock.updateOrder).toHaveBeenCalledWith(
      expect.objectContaining({ order_no: 'CT-CONTROLLED', revision: 1 }),
      expect.objectContaining({
        contract_no: 'SC-CT-CONTROLLED',
        customer_due_date: businessDateOffset(10),
        due_date: businessDateOffset(7),
        reason: '客户确认调整计划交期',
      }),
    )
    expect(wrapper.text()).toContain('已按原因完成第 2 版修订')

    await openOrderMoreActions(wrapper.get('[data-order-no="CT-CONTROLLED"]'), 'CT-CONTROLLED')
    await wrapper.get('button[aria-label="取消 CT-CONTROLLED"]').trigger('click')
    await wrapper.get('textarea[aria-label="订单取消退单原因"]').setValue('客户正式取消该合同')
    await wrapper.get('form').trigger('submit')
    await flushPromises()

    expect(cartonApiMock.cancelOrder).toHaveBeenCalledWith(
      'huaxing',
      expect.objectContaining({ order_no: 'CT-CONTROLLED', revision: 2 }),
      '客户正式取消该合同',
    )
    expect(wrapper.text()).toContain('已取消并保留审计记录')
    expect(wrapper.get('[data-order-no="CT-CONTROLLED"]').text()).toContain('已取消')
  })

  it('corrects an editable order paper unit without converting its specification or another paper', async () => {
    const seed = orderFixture('CT-UNIT-CORRECTION', businessDateOffset(5))
    const order = { ...seed, product_name: '粉色机械手', lines: [
      { ...seed.lines[0]!, specification: '11.875*9*12.625', dimension_unit: 'cm' },
      { ...seed.lines[0]!, id: 'UNIT-CARD', line_no: 2, packaging_type: '平卡', specification: '10*20', dimension_unit: 'mm' },
    ] }
    const original = JSON.stringify(order)
    mockReceiptWorkspace([order])
    cartonApiMock.updateOrder.mockResolvedValue({ ...order, revision: 2 })
    const wrapper = mountView('orders')
    try {
      await flushPromises()
      await openOrderMoreActions(wrapper.get('[data-order-no="CT-UNIT-CORRECTION"]'), order.order_no)
      await wrapper.get(`[aria-label="修改 ${order.order_no} 订单"]`).trigger('click')
      const form = wrapper.get('[data-testid="order-form-overlay"] form')
      expect(form.find('[aria-label="订单尺寸显示"]').exists()).toBe(false)
      expect(form.get<HTMLSelectElement>('[aria-label="纸品尺寸单位 1"]').element.value).toBe('cm')
      await form.get('[aria-label="纸品尺寸单位 1"]').setValue('in')
      expect(form.get<HTMLInputElement>('[aria-label="规格 1"]').element.value).toBe('11.875*9*12.625')
      expect(form.element.querySelector('[aria-label="纸品尺寸显示 1"]')?.textContent || '').not.toMatch(/^inch(?:\s|$)/)
      expect(form.get<HTMLSelectElement>('[aria-label="纸品尺寸单位 1"]').element.value).toBe('in')
      expect(form.get<HTMLSelectElement>('[aria-label="纸品尺寸单位 2"]').element.value).toBe('mm')
      await form.get('[aria-label="订单修改原因"]').setValue('核对原资料，规格实际单位为inch')
      await form.trigger('submit'); await flushPromises()
      expect(cartonApiMock.updateOrder).toHaveBeenCalledWith(expect.objectContaining({ revision: 1 }), expect.objectContaining({
        reason: '核对原资料，规格实际单位为inch',
        lines: [expect.objectContaining({ specification: '11.875*9*12.625', dimension_unit: 'in' }),
          expect.objectContaining({ specification: '10*20', dimension_unit: 'mm' })],
      }))
      expect(JSON.stringify(order)).toBe(original)
    } finally { wrapper.unmount() }
  })

  it.each(['in', 'inch', 'mm'])('preserves an existing %s paper unit without the removed header selector', async unit => {
    const seed = orderFixture('CT-ORIGINAL-UNIT', businessDateOffset(5))
    const order = { ...seed, lines: [{ ...seed.lines[0]!, dimension_unit: unit }] }
    mockReceiptWorkspace([order])
    const wrapper = mountView('orders')
    try {
      await flushPromises()
      await openOrderMoreActions(wrapper.get(`[data-order-no="${order.order_no}"]`), order.order_no)
      await wrapper.get(`[aria-label="修改 ${order.order_no} 订单"]`).trigger('click')
      const form = wrapper.get('[data-testid="order-form-overlay"] form')
      expect(form.get<HTMLSelectElement>('[aria-label="纸品尺寸单位 1"]').element.value).toBe(unit)
      expect(form.get<HTMLSelectElement>('[aria-label="纸品尺寸单位 1"]').element.value).toBe(unit)
      expect(form.get<HTMLInputElement>('[aria-label="规格 1"]').element.value).toBe(seed.lines[0]!.specification)
      expect(cartonApiMock.updateOrder).not.toHaveBeenCalled()
    } finally { wrapper.unmount() }
  })

  it('keeps paper unit correction disabled when an editable order has posted receipts', async () => {
    const seed = orderFixture('CT-UNIT-LOCKED', businessDateOffset(5))
    mockReceiptWorkspace([{ ...seed, lines: [{ ...seed.lines[0]!, received_quantity: '1' }] }])
    const wrapper = mountView('orders')
    try {
      await flushPromises()
      await openOrderMoreActions(wrapper.get(`[data-order-no="${seed.order_no}"]`), seed.order_no)
      await wrapper.get(`[aria-label="修改 ${seed.order_no} 订单"]`).trigger('click')
      expect(wrapper.get('[aria-label="纸品尺寸单位 1"]').attributes('disabled')).toBeDefined()
      expect(cartonApiMock.updateOrder).not.toHaveBeenCalled()
    } finally { wrapper.unmount() }
  })

  it('submits a confirmed order to the supplier, locks actions, and opens receipt entry', async () => {
    const confirmedOrder = orderFixture('CT-SUBMIT', businessDateOffset(5), 'CONFIRMED')
    cartonApiMock.listCustomers.mockResolvedValue([])
    cartonApiMock.listOrders.mockResolvedValue([confirmedOrder])
    cartonApiMock.listMovements.mockResolvedValue([])
    cartonApiMock.listInventoryBalances.mockResolvedValue([])
    cartonApiMock.listClosings.mockResolvedValue([])
    cartonApiMock.listExceptions.mockResolvedValue([])
    cartonApiMock.submitOrderToSupplier.mockImplementation(async (_factoryId: string, current: any) => ({
      ...current,
      status: 'PENDING_SUPPLIER',
      revision: current.revision + 1,
    }))

    const wrapper = mountView('orders')
    await flushPromises()
    const orderCard = () => wrapper.get('[data-order-no="CT-SUBMIT"]')

    expect(orderCard().find('button[aria-label="登记 CT-SUBMIT 收料"]').exists()).toBe(false)
    await orderCard().get('button[aria-label="发送订单 CT-SUBMIT 给供应商"]').trigger('click')
    expect(wrapper.text()).toContain('锁定普通编辑')
    await wrapper.get('button[aria-label="执行发送订单给供应商"]').trigger('click')
    await flushPromises()

    expect(cartonApiMock.submitOrderToSupplier).toHaveBeenCalledWith(
      'huaxing',
      expect.objectContaining({ order_no: 'CT-SUBMIT', revision: 1 }),
    )
    expect(orderCard().text()).toContain('已确认锁定')
    expect(orderCard().find('button[aria-label="修改 CT-SUBMIT 订单"]').exists()).toBe(false)
    await openOrderMoreActions(orderCard(), 'CT-SUBMIT')
    expect(orderCard().find('button[aria-label="加减 CT-SUBMIT 数量"]').exists()).toBe(true)
    expect(orderCard().find('button[aria-label="加减 CT-SUBMIT 数量"]').exists()).toBe(true)
    expect(orderCard().find('button[aria-label="取消 CT-SUBMIT"]').exists()).toBe(true)
    expect(orderCard().find('button[aria-label="登记 CT-SUBMIT 收料"]').exists()).toBe(true)
  })

  it('lets an issued unreceived order request cancellation while explaining the supplier stop receipt', async () => {
    routerReplaceMock.mockImplementation(async (target: { query: Record<string, string> }) => { Object.assign(routeState.query, target.query) })
    const order = orderFixture('CT-STOP', businessDateOffset(5), 'PENDING_SUPPLIER')
    mockReceiptWorkspace([order])
    cartonApiMock.cancelOrder.mockImplementation(async () => {
      const stopped = { ...order, status: 'CANCELLED', revision: order.revision + 1, can_delete: false,
        deletion_block_reason: '须等待供应商确认收到停止通知' }
      cartonApiMock.listOrders.mockResolvedValue([stopped])
      return stopped
    })
    const wrapper = mountView('orders'); await flushPromises()
    await openOrderMoreActions(wrapper.get('[data-order-no="CT-STOP"]'), 'CT-STOP')
    await wrapper.get('[aria-label="取消 CT-STOP"]').trigger('click')
    expect(wrapper.text()).toContain('供应商确认收到后才可删除')
    await wrapper.get('[aria-label="订单取消退单原因"]').setValue('客户明确停止未到货需求')
    await wrapper.get('[aria-label="订单取消退单原因"]').element.closest('form')!.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
    await flushPromises()
    expect(cartonApiMock.cancelOrder).toHaveBeenCalledWith('huaxing',
      expect.objectContaining({ order_no: 'CT-STOP', revision: order.revision }), '客户明确停止未到货需求')
    expect(cartonApiMock.deleteOrder).not.toHaveBeenCalled()
    expect(wrapper.findComponent({ name: 'CartonSupplierChangeTasks' }).exists()).toBe(false)
    expect(wrapper.text()).not.toContain('查看退货签收与退款待办 →')
    await findButton(wrapper, '异常处理').trigger('click'); await flushPromises()
    expect(wrapper.findComponent({ name: 'CartonSupplierChangeTasks' }).exists()).toBe(false)
    await findButton(wrapper, '工作看板').trigger('click'); await flushPromises()
    expect(wrapper.getComponent({ name: 'CartonSupplierChangeTasks' }).props()).toMatchObject({
      internal: true, readOnly: true, factoryId: 'huaxing',
    })
    wrapper.unmount()
  })

  it.each(['request', 'refresh'] as const)('shows the exact single confirmation %s failure above the open operation', async (stage) => {
    const order = orderFixture('CT-FAIL-SUBMIT', businessDateOffset(5), 'CONFIRMED')
    mockReceiptWorkspace([order])
    cartonApiMock.submitOrderToSupplier.mockResolvedValue({ ...order, revision: 2, status: 'PENDING_SUPPLIER' })
    const wrapper = mountView('orders', { Teleport: true }); await flushPromises()
    const failure = { isAxiosError: true, message: 'Request failed with status code 409', response: {
      status: 409, data: { detail: stage === 'request' ? '供应商未配置，无法下单' : '操作日志暂不可用' },
    } }
    if (stage === 'request') cartonApiMock.submitOrderToSupplier.mockRejectedValueOnce(failure)
    else cartonApiMock.listAuditEvents.mockRejectedValueOnce(failure)
    await wrapper.get('[aria-label="发送订单 CT-FAIL-SUBMIT 给供应商"]').trigger('click')
    await wrapper.get('[aria-label="执行发送订单给供应商"]').trigger('click'); await flushPromises()
    if (stage === 'request') {
      const notice = wrapper.get('[data-testid="carton-action-notice"]')
      expect(notice.attributes('role')).toBe('alert')
      expect(notice.text()).toContain('确认锁定失败：供应商未配置，无法下单')
      expect(wrapper.find('[aria-label="执行发送订单给供应商"]').exists()).toBe(true)
    } else {
      expect(cartonApiMock.listAuditEvents).not.toHaveBeenCalled()
      expect(wrapper.get('[data-order-no="CT-FAIL-SUBMIT"]').text()).toContain('已确认锁定')
      expect(wrapper.text()).not.toContain('操作日志暂不可用')
    }
    wrapper.unmount()
  })

  it('edits imported demand without deriving missing product or packing quantities or replacing the planned date', async () => {
    const seed = orderFixture('CT-HISTORY-EDIT', businessDateOffset(8))
    const order = { ...seed, quantity_basis: 'EXPLICIT', product_order_quantity: null,
      lines: [{ ...seed.lines[0], usage_quantity: null, required_quantity: '100' }] }
    cartonApiMock.listOrders.mockResolvedValue([order])
    cartonApiMock.listCustomers.mockResolvedValue([])
    cartonApiMock.listMovements.mockResolvedValue([])
    cartonApiMock.listClosings.mockResolvedValue([])
    cartonApiMock.listExceptions.mockResolvedValue([])
    cartonApiMock.updateOrder.mockResolvedValue({ ...order, revision: 2 })
    const wrapper = mountView('orders'); await flushPromises()
    await openOrderMoreActions(wrapper.get('[data-order-no="CT-HISTORY-EDIT"]'), 'CT-HISTORY-EDIT')
    await wrapper.get('button[aria-label="修改 CT-HISTORY-EDIT 订单"]').trigger('click')
    expect((wrapper.get('input[aria-label="订单数量"]').element as HTMLInputElement).value).toBe('')
    expect((wrapper.get('input[aria-label="每箱个数 1"]').element as HTMLInputElement).value).toBe('')
    await wrapper.get('input[aria-label="纸品需求数量 1"]').setValue(110)
    await wrapper.get('textarea[aria-label="订单修改原因"]').setValue('按原表核实箱数')
    await wrapper.get('form').trigger('submit'); await flushPromises()
    expect(cartonApiMock.updateOrder).toHaveBeenCalledWith(expect.anything(), expect.objectContaining({
      quantity_basis: 'EXPLICIT', product_order_quantity: null, due_date: order.due_date,
      lines: [expect.objectContaining({ usage_quantity: null, required_quantity: 110 })],
    }))
  })

  it('adjusts explicit paper demand without inventing a product delta and protects pending receipts', async () => {
    const seed = orderFixture('CT-EXPLICIT', businessDateOffset(5), 'PARTIALLY_RECEIVED')
    const order = { ...seed, quantity_basis: 'EXPLICIT', product_order_quantity: null,
      lines: [{ ...seed.lines[0], usage_quantity: null, required_quantity: '100', received_quantity: '20', pending_received_quantity: '10', remaining_quantity: '80', maximum_reducible_quantity: '70' }] }
    cartonApiMock.listOrders.mockResolvedValue([order])
    cartonApiMock.listCustomers.mockResolvedValue([])
    cartonApiMock.listMovements.mockResolvedValue([])
    cartonApiMock.listClosings.mockResolvedValue([])
    cartonApiMock.listExceptions.mockResolvedValue([])
    cartonApiMock.appendOrder.mockResolvedValue(order)
    cartonApiMock.reduceOrder.mockResolvedValue(order)
    const wrapper = mountView('orders'); await flushPromises()
    await openOrderMoreActions(wrapper.get('[data-order-no="CT-EXPLICIT"]'), 'CT-EXPLICIT')
    await selectQuantityTab(wrapper, 'CT-EXPLICIT', 'append')
    expect(wrapper.find('input[aria-label="追加订单数量"]').exists()).toBe(false)
    await wrapper.get(`input[aria-label="追加后纸品需求 ${order.lines[0]!.id}"]`).setValue(120)
    await wrapper.get('[data-testid="append-order-form"]').trigger('submit'); await flushPromises()
    expect(cartonApiMock.appendOrder).toHaveBeenCalledWith('huaxing', expect.anything(), null, '客人追加订单', order.due_date, order.customer_due_date,
      [{ order_line_id: order.lines[0]!.id, required_quantity: 120 }])
    await openOrderMoreActions(wrapper.get('[data-order-no="CT-EXPLICIT"]'), 'CT-EXPLICIT')
    await selectQuantityTab(wrapper, 'CT-EXPLICIT', 'reduce')
    expect(wrapper.find('input[aria-label="减单数量"]').exists()).toBe(false)
    const input = wrapper.get(`input[aria-label="减少后纸品需求 ${order.lines[0]!.id}"]`)
    await input.setValue(25)
    await wrapper.get('[data-testid="reduce-order-form"]').trigger('submit'); await flushPromises()
    expect(cartonApiMock.reduceOrder).not.toHaveBeenCalled()
    await input.setValue(30)
    await wrapper.get('[data-testid="reduce-order-form"]').trigger('submit'); await flushPromises()
    expect(cartonApiMock.reduceOrder).toHaveBeenCalledWith('huaxing', expect.anything(), null, '客人退单',
      [{ order_line_id: order.lines[0]!.id, required_quantity: 30 }])
  })

  it('uses the server reduction floor while replacement goods are still outstanding', async () => {
    const seed = orderFixture('CT-REPLACE-FLOOR', businessDateOffset(5), 'PARTIALLY_RECEIVED')
    const order = { ...seed, quantity_basis: 'EXPLICIT', product_order_quantity: null,
      lines: [{ ...seed.lines[0], usage_quantity: null, required_quantity: '100', received_quantity: '70', pending_received_quantity: '0', remaining_quantity: '30', maximum_reducible_quantity: '20' }] }
    mockReceiptWorkspace([order as ReturnType<typeof orderFixture>])
    const wrapper = mountView('orders'); await flushPromises()
    await openOrderMoreActions(wrapper.get('[data-order-no="CT-REPLACE-FLOOR"]'), 'CT-REPLACE-FLOOR')
    await selectQuantityTab(wrapper, 'CT-REPLACE-FLOOR', 'reduce')
    const input = wrapper.get(`input[aria-label="减少后纸品需求 ${order.lines[0]!.id}"]`)
    expect(input.attributes('min')).toBe('80')
    await input.setValue(70)
    await wrapper.get('[data-testid="reduce-order-form"]').trigger('submit'); await flushPromises()
    expect(cartonApiMock.reduceOrder).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('allows a supervisor to append, reduce, and fully return a submitted order', async () => {
    const submitted = orderFixture('CT-ADJUST', businessDateOffset(5), 'PENDING_SUPPLIER')
    const appended = { ...submitted, product_order_quantity: '4200', revision: 2 }
    const reduced = { ...appended, product_order_quantity: '3600', revision: 3 }
    const returned = {
      ...reduced,
      status: 'CANCELLED',
      revision: 4,
    }
    cartonApiMock.listCustomers.mockResolvedValue([])
    cartonApiMock.listOrders
      .mockResolvedValueOnce([submitted])
      .mockResolvedValueOnce([appended])
      .mockResolvedValueOnce([reduced])
      .mockResolvedValueOnce([returned])
    cartonApiMock.listMovements.mockResolvedValue([])
    cartonApiMock.listInventoryBalances.mockResolvedValue([])
    cartonApiMock.listClosings.mockResolvedValue([])
    cartonApiMock.listExceptions.mockResolvedValue([])
    cartonApiMock.appendOrder.mockResolvedValue(appended)
    cartonApiMock.reduceOrder.mockResolvedValueOnce(reduced).mockResolvedValueOnce(returned)

    const wrapper = mountView('orders')
    await flushPromises()

    await openOrderMoreActions(wrapper.get('[data-order-no="CT-ADJUST"]'), 'CT-ADJUST')
    await selectQuantityTab(wrapper, 'CT-ADJUST', 'append')
    expect((wrapper.get('textarea[aria-label="追加订单原因"]').element as HTMLTextAreaElement).value).toBe('客人追加订单')
    await wrapper.get('input[aria-label="追加订单数量"]').setValue(600)
    await wrapper.get('[data-testid="append-order-form"]').trigger('submit')
    await flushPromises()
    expect(cartonApiMock.appendOrder).toHaveBeenCalledWith(
      'huaxing',
      expect.objectContaining({ order_no: 'CT-ADJUST', status: 'PENDING_SUPPLIER' }),
      600,
      '客人追加订单',
      submitted.due_date,
      submitted.customer_due_date,
    )

    await openOrderMoreActions(wrapper.get('[data-order-no="CT-ADJUST"]'), 'CT-ADJUST')
    await selectQuantityTab(wrapper, 'CT-ADJUST', 'reduce')
    expect((wrapper.get('textarea[aria-label="减单原因"]').element as HTMLTextAreaElement).value).toBe('客人退单')
    await wrapper.get('input[aria-label="减单数量"]').setValue(600)
    await wrapper.get('[data-testid="reduce-order-form"]').trigger('submit')
    await flushPromises()
    expect(cartonApiMock.reduceOrder).toHaveBeenNthCalledWith(
      1,
      'huaxing',
      expect.objectContaining({ order_no: 'CT-ADJUST', revision: 2 }),
      600,
      '客人退单',
    )
    expect(wrapper.text()).toContain('已减少 600 件')

    await openOrderMoreActions(wrapper.get('[data-order-no="CT-ADJUST"]'), 'CT-ADJUST')
    await selectQuantityTab(wrapper, 'CT-ADJUST', 'reduce')
    await wrapper.get('input[aria-label="减单数量"]').setValue(3600)
    await wrapper.get('textarea[aria-label="减单原因"]').setValue('主管确认客户整张订单退单')
    await wrapper.get('[data-testid="reduce-order-form"]').trigger('submit')
    await flushPromises()
    expect(cartonApiMock.reduceOrder).toHaveBeenNthCalledWith(
      2,
      'huaxing',
      expect.objectContaining({ order_no: 'CT-ADJUST', revision: 3 }),
      3600,
      '主管确认客户整张订单退单',
    )
    expect(wrapper.get('[data-order-no="CT-ADJUST"]').text()).toContain('已取消')
  })

  it('sends paper-only adjustments without changing a calculated order product quantity', async () => {
    const order = orderFixture('CT-MANUAL-PAPER', businessDateOffset(5), 'PENDING_SUPPLIER')
    cartonApiMock.listCustomers.mockResolvedValue([])
    cartonApiMock.listOrders.mockResolvedValue([order])
    cartonApiMock.listMovements.mockResolvedValue([])
    cartonApiMock.listInventoryBalances.mockResolvedValue([])
    cartonApiMock.listClosings.mockResolvedValue([])
    cartonApiMock.listExceptions.mockResolvedValue([])
    cartonApiMock.appendOrder.mockResolvedValue(order)
    cartonApiMock.reduceOrder.mockResolvedValue(order)
    const wrapper = mountView('orders')
    await flushPromises()
    await openOrderMoreActions(wrapper.get('[data-order-no="CT-MANUAL-PAPER"]'), 'CT-MANUAL-PAPER')
    await selectQuantityTab(wrapper, 'CT-MANUAL-PAPER', 'append')
    await wrapper.get('[aria-label="追加只调整纸品数量"]').setValue(true)
    expect(wrapper.find('[aria-label="追加订单数量"]').exists()).toBe(false)
    await wrapper.get(`[aria-label="追加后纸品需求 ${order.lines[0]!.id}"]`).setValue(110)
    await wrapper.get('[data-testid="append-order-form"]').trigger('submit')
    await flushPromises()
    expect(cartonApiMock.appendOrder.mock.calls[0]![2]).toBeNull()
    expect(cartonApiMock.appendOrder.mock.calls[0]![6]).toEqual([{ order_line_id: order.lines[0]!.id, required_quantity: 110 }])
    await openOrderMoreActions(wrapper.get('[data-order-no="CT-MANUAL-PAPER"]'), 'CT-MANUAL-PAPER')
    await selectQuantityTab(wrapper, 'CT-MANUAL-PAPER', 'reduce')
    await wrapper.get('[aria-label="减少只调整纸品数量"]').setValue(true)
    await wrapper.get(`[aria-label="减少后纸品需求 ${order.lines[0]!.id}"]`).setValue(90)
    await wrapper.get('[data-testid="reduce-order-form"]').trigger('submit')
    await flushPromises()
    expect(cartonApiMock.reduceOrder.mock.calls[0]![2]).toBeNull()
    expect(cartonApiMock.reduceOrder.mock.calls[0]![4]).toEqual([{ order_line_id: order.lines[0]!.id, required_quantity: 90 }])
    wrapper.unmount()
  })

  it('allows supervisor append after receipt or completion and exposes only reducible balance', async () => {
    const partial = {
      ...orderFixture('CT-PARTIAL-APPEND', businessDateOffset(5), 'PARTIALLY_RECEIVED'),
      lines: [{
        ...orderFixture('CT-PARTIAL-APPEND', businessDateOffset(5), 'PARTIALLY_RECEIVED').lines[0],
        received_quantity: '40',
        remaining_quantity: '60',
      }],
    }
    const completed = orderFixture('CT-COMPLETED-APPEND', businessDateOffset(6), 'COMPLETED')
    const reopened = {
      ...completed,
      status: 'PARTIALLY_RECEIVED',
      product_order_quantity: '160',
      revision: 2,
      lines: [{
        ...completed.lines[0],
        required_quantity: '160',
        received_quantity: '100',
        remaining_quantity: '60',
      }],
    }
    cartonApiMock.listCustomers.mockResolvedValue([])
    cartonApiMock.listOrders
      .mockResolvedValueOnce([partial, completed])
      .mockResolvedValueOnce([partial, reopened])
    cartonApiMock.listMovements.mockResolvedValue([])
    cartonApiMock.listInventoryBalances.mockResolvedValue([])
    cartonApiMock.listClosings.mockResolvedValue([])
    cartonApiMock.listExceptions.mockResolvedValue([])
    cartonApiMock.appendOrder.mockResolvedValue(reopened)

    const wrapper = mountView('orders')
    await flushPromises()

    const partialCard = wrapper.get('[data-order-no="CT-PARTIAL-APPEND"]')
    const completedCard = wrapper.get('[data-order-no="CT-COMPLETED-APPEND"]')
    await openOrderMoreActions(partialCard, 'CT-PARTIAL-APPEND')
    expect(partialCard.find('button[aria-label="加减 CT-PARTIAL-APPEND 数量"]').exists()).toBe(true)
    expect(partialCard.get('button[aria-label="加减 CT-PARTIAL-APPEND 数量"]').text()).toContain('减少尚未入库')
    await openOrderMoreActions(completedCard, 'CT-COMPLETED-APPEND')
    expect(completedCard.find('button[aria-label="加减 CT-COMPLETED-APPEND 数量"]').exists()).toBe(true)
    expect(completedCard.find('button[aria-label="减单 CT-COMPLETED-APPEND"]').exists()).toBe(false)

    await selectQuantityTab(wrapper, 'CT-COMPLETED-APPEND', 'append')
    expect(wrapper.get('[data-testid="append-order-form"]').text()).toContain('追加后会自动恢复为“部分到货”')
    await wrapper.get('input[aria-label="追加订单数量"]').setValue(60)
    await wrapper.get('input[aria-label="追加订单客户交期"]').setValue(businessDateOffset(12))
    expect((wrapper.get('input[aria-label="追加订单计划交期"]').element as HTMLInputElement).value).toBe(businessDateOffset(9))
    await wrapper.get('textarea[aria-label="追加订单原因"]').setValue('全部到货后客户追加六十套')
    await wrapper.get('[data-testid="append-order-form"]').trigger('submit')
    await flushPromises()

    expect(cartonApiMock.appendOrder).toHaveBeenCalledWith(
      'huaxing',
      expect.objectContaining({ order_no: 'CT-COMPLETED-APPEND', status: 'COMPLETED' }),
      60,
      '全部到货后客户追加六十套',
      businessDateOffset(9),
      businessDateOffset(12),
    )
    expect(wrapper.text()).toContain('已恢复为“部分到货”')
    expect(wrapper.get('[data-order-no="CT-COMPLETED-APPEND"]').text()).toContain('部分收料')
    await openOrderMoreActions(wrapper.get('[data-order-no="CT-COMPLETED-APPEND"]'), 'CT-COMPLETED-APPEND')
    expect(wrapper.get('[data-order-no="CT-COMPLETED-APPEND"]').find('button[aria-label="加减 CT-COMPLETED-APPEND 数量"]').exists()).toBe(true)
  })

  it('reserves pending receipt quantity when calculating the maximum reduction', async () => {
    const submitted = orderFixture('CT-PENDING-RECEIPT', businessDateOffset(5), 'PENDING_SUPPLIER')
    cartonApiMock.listCustomers.mockResolvedValue([])
    cartonApiMock.listOrders.mockResolvedValue([{ ...submitted, maximum_reducible_quantity: '60',
      lines: submitted.lines.map(line => ({ ...line, pending_received_quantity: '40', maximum_reducible_quantity: '60' })) }])
    cartonApiMock.listMovements.mockResolvedValue([])
    cartonApiMock.listInventoryBalances.mockResolvedValue([])
    cartonApiMock.listClosings.mockResolvedValue([])
    cartonApiMock.listExceptions.mockResolvedValue([])
    cartonApiMock.listReceipts.mockResolvedValue([{
      id: 'RECEIPT-PENDING',
      status: 'PENDING_CONFIRMATION',
      lines: [{ order_line_id: submitted.lines[0].id, effective_quantity: '40' }],
    }])

    const wrapper = mountView('orders')
    await flushPromises()
    const card = wrapper.get('[data-order-no="CT-PENDING-RECEIPT"]')
    await openOrderMoreActions(card, 'CT-PENDING-RECEIPT')
    expect(card.find('button[aria-label="加减 CT-PENDING-RECEIPT 数量"]').exists()).toBe(true)
    await selectQuantityTab(wrapper, 'CT-PENDING-RECEIPT', 'reduce')
    const quantityInput = wrapper.get('input[aria-label="减单数量"]')
    expect(quantityInput.attributes('max')).toBe('60')
    expect(wrapper.get('[data-testid="reduce-order-form"]').text()).toContain('最大可减60')
  })

  it('reduces the unreceived balance and closes a partially received order', async () => {
    const partial = {
      ...orderFixture('CT-PARTIAL-REDUCE', businessDateOffset(5), 'PARTIALLY_RECEIVED'),
      lines: [{
        ...orderFixture('CT-PARTIAL-REDUCE', businessDateOffset(5), 'PARTIALLY_RECEIVED').lines[0],
        received_quantity: '40',
        remaining_quantity: '60',
      }],
    }
    const completed = {
      ...partial,
      status: 'COMPLETED',
      product_order_quantity: '40',
      revision: 2,
      lines: [{
        ...partial.lines[0],
        required_quantity: '40',
        remaining_quantity: '0',
      }],
    }
    cartonApiMock.listCustomers.mockResolvedValue([])
    cartonApiMock.listOrders
      .mockResolvedValueOnce([partial])
      .mockResolvedValueOnce([completed])
    cartonApiMock.listMovements.mockResolvedValue([])
    cartonApiMock.listInventoryBalances.mockResolvedValue([])
    cartonApiMock.listClosings.mockResolvedValue([])
    cartonApiMock.listExceptions.mockResolvedValue([])
    cartonApiMock.reduceOrder.mockResolvedValue(completed)

    const wrapper = mountView('orders')
    await flushPromises()
    await openOrderMoreActions(wrapper.get('[data-order-no="CT-PARTIAL-REDUCE"]'), 'CT-PARTIAL-REDUCE')
    await selectQuantityTab(wrapper, 'CT-PARTIAL-REDUCE', 'reduce')
    const form = wrapper.get('[data-testid="reduce-order-form"]')
    expect(form.text()).toContain('减少未入库量')
    expect(form.text()).toContain('最大可减60')
    await wrapper.get('input[aria-label="减单数量"]').setValue(60)
    await wrapper.get('textarea[aria-label="减单原因"]').setValue('客户取消全部未入库数量')
    await form.trigger('submit')
    await flushPromises()

    expect(cartonApiMock.reduceOrder).toHaveBeenCalledWith(
      'huaxing',
      expect.objectContaining({ order_no: 'CT-PARTIAL-REDUCE', status: 'PARTIALLY_RECEIVED' }),
      60,
      '客户取消全部未入库数量',
    )
    expect(wrapper.text()).toContain('状态转为“全部到货”')
    const completedCard = wrapper.get('[data-order-no="CT-PARTIAL-REDUCE"]')
    expect(completedCard.text()).toContain('已完成')
    expect(completedCard.find('button[aria-label="减单 CT-PARTIAL-REDUCE"]').exists()).toBe(false)
  })

  it.each(['carton', 'pmc-warehouse'])('shows warehouse order operations with scoped permissions in %s', async (department) => {
    authStoreMock.can.mockImplementation((permission: string, factory?: string, scope?: string) =>
      factory === 'huaxing' && scope === department
      && ['carton_procurement:read', 'carton_procurement:order_write', 'carton_procurement:inventory_write'].includes(permission))
    const rows = ['CONFIRMED', 'PENDING_SUPPLIER', 'PARTIALLY_RECEIVED', 'COMPLETED']
      .map(status => orderFixture(`CT-${status}`, businessDateOffset(5), status))
    mockReceiptWorkspace(rows)
    const wrapper = mountView('orders'); await flushPromises()
    for (const row of rows) {
      const card = wrapper.get(`[data-order-no="${row.order_no}"]`)
      await openOrderMoreActions(card, row.order_no)
      expect(card.find(`[aria-label="加减 ${row.order_no} 数量"]`).exists()).toBe(true)
      expect(card.find(`[aria-label="减单 ${row.order_no}"]`).exists()).toBe(false)
      expect(card.find(`[aria-label="补单 ${row.order_no}"]`).exists())
        .toBe(['PARTIALLY_RECEIVED', 'COMPLETED'].includes(row.status))
    }
    wrapper.unmount()
  })

  it('hides submitted-order adjustments and replenishment without inventory or supervisor permission', async () => {
    const submitted = orderFixture('CT-NO-ADJUST', businessDateOffset(5), 'PARTIALLY_RECEIVED')
    authStoreMock.can.mockImplementation((permission: string) =>
      !['carton_procurement:order_adjust', 'carton_procurement:inventory_write'].includes(permission))
    cartonApiMock.listCustomers.mockResolvedValue([])
    cartonApiMock.listOrders.mockResolvedValue([submitted])
    cartonApiMock.listMovements.mockResolvedValue([])
    cartonApiMock.listInventoryBalances.mockResolvedValue([])
    cartonApiMock.listClosings.mockResolvedValue([])
    cartonApiMock.listExceptions.mockResolvedValue([])

    const wrapper = mountView('orders')
    await flushPromises()
    const card = wrapper.get('[data-order-no="CT-NO-ADJUST"]')
    await openOrderMoreActions(card, 'CT-NO-ADJUST')
    expect(card.find('button[aria-label="管理 CT-NO-ADJUST 采购单"]').exists()).toBe(true)
    expect(card.find('button[aria-label="加减 CT-NO-ADJUST 数量"]').exists()).toBe(false)
    expect(card.find('button[aria-label="减单 CT-NO-ADJUST"]').exists()).toBe(false)
    expect(card.find('button[aria-label="补单 CT-NO-ADJUST"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it.each(['foreign-factory', 'other-department', 'read-only'])('hides order operations for %s access', async (access) => {
    authStoreMock.can.mockImplementation((permission: string, factory?: string, department?: string) => {
      if (permission === 'carton_procurement:read') return true
      return access !== 'read-only' && factory === (access === 'foreign-factory' ? 'huadeng' : 'huaxing')
        && department === (access === 'other-department' ? 'qc' : 'pmc-warehouse')
    })
    mockReceiptWorkspace(['CONFIRMED', 'PARTIALLY_RECEIVED'].map(status => orderFixture(`CT-${status}`, businessDateOffset(5), status)))
    const wrapper = mountView('orders'); await flushPromises()
    for (const status of ['CONFIRMED', 'PARTIALLY_RECEIVED']) {
      const card = wrapper.get(`[data-order-no="CT-${status}"]`)
      const more = card.find(`[aria-label="更多 CT-${status} 订单操作"]`)
      if (more.exists()) await more.trigger('click')
      expect(card.find(`[aria-label="加减 CT-${status} 数量"]`).exists()).toBe(false)
      expect(card.find(`[aria-label="减单 CT-${status}"]`).exists()).toBe(false)
      expect(card.find(`[aria-label="补单 CT-${status}"]`).exists()).toBe(false)
      expect(card.find(`[aria-label="复制 CT-${status} 订单信息"]`).exists()).toBe(false)
    }
    wrapper.unmount()
  })

  it('bulk submits only pending orders and keeps skipped selections', async () => {
    const pendingOrder = orderFixture('CT-BULK-PENDING', businessDateOffset(5), 'CONFIRMED')
    const submittedOrder = orderFixture('CT-BULK-SUBMITTED', businessDateOffset(6), 'PENDING_SUPPLIER')
    cartonApiMock.listCustomers.mockResolvedValue([])
    cartonApiMock.listOrders.mockResolvedValue([pendingOrder, submittedOrder])
    cartonApiMock.listMovements.mockResolvedValue([])
    cartonApiMock.listInventoryBalances.mockResolvedValue([])
    cartonApiMock.listClosings.mockResolvedValue([])
    cartonApiMock.listExceptions.mockResolvedValue([])
    cartonApiMock.bulkSubmitOrdersToSupplier.mockResolvedValue([{
      ...pendingOrder,
      status: 'PENDING_SUPPLIER',
      revision: pendingOrder.revision + 1,
    }])

    const wrapper = mountView('orders')
    await flushPromises()
    await wrapper.get('input[aria-label="选择订单 CT-BULK-PENDING"]').setValue(true)
    await wrapper.get('input[aria-label="选择订单 CT-BULK-SUBMITTED"]').setValue(true)

    await findButton(wrapper, '发给供应商（1）').trigger('click')
    expect(wrapper.text()).toContain('批量发送 1 张待发送订单')
    await wrapper.get('button[aria-label="执行发送订单给供应商"]').trigger('click')
    await flushPromises()

    expect(cartonApiMock.bulkSubmitOrdersToSupplier).toHaveBeenCalledWith(
      'huaxing',
      expect.arrayContaining([
        expect.objectContaining({ order_no: 'CT-BULK-PENDING' }),
        expect.objectContaining({ order_no: 'CT-BULK-SUBMITTED' }),
      ]),
    )
    expect(wrapper.text()).toContain('已确认并锁定 1 张订单，首次采购单已自动生成到供应商协同；跳过 1 张非待发送订单')
    expect(wrapper.get('[data-order-no="CT-BULK-PENDING"]').text()).toContain('已确认锁定')
    expect((wrapper.get('input[aria-label="选择订单 CT-BULK-SUBMITTED"]').element as HTMLInputElement).checked).toBe(true)
  })

  it.each([
    { downloadFails: false, auditFails: false },
    { downloadFails: true, auditFails: false },
    { downloadFails: false, auditFails: true },
  ])('preserves confirmed batches with download failure=$downloadFails and audit failure=$auditFails', async ({ downloadFails, auditFails }) => {
    const orders = ['CT-MERGE-A', 'CT-MERGE-B'].map(orderNo => orderFixture(orderNo, businessDateOffset(5)))
    mockReceiptWorkspace(orders)
    const batch = { id: 'CPB-TEST', document_no: 'CG-260929-BATCH', order_count: 2, generated_at: '2026-09-29T08:00:00+08:00' }
    cartonApiMock.bulkSubmitOrdersToSupplier.mockResolvedValue(orders.map(order => ({
      ...order, status: 'PENDING_SUPPLIER', revision: order.revision + 1, purchase_order_batch: batch,
    })))
    if (downloadFails) cartonApiMock.downloadPurchaseOrderBatch.mockRejectedValueOnce(new Error('下载连接断开'))
    const wrapper = mountView('orders'); await flushPromises()
    if (auditFails) cartonApiMock.listAuditEvents.mockRejectedValueOnce(new Error('操作记录连接断开'))
    for (const order of orders) await wrapper.get(`input[aria-label="选择订单 ${order.order_no}"]`).setValue(true)
    await findButton(wrapper, '发给供应商（2）').trigger('click')
    expect(wrapper.text()).toContain('本批订单自动合并为一张采购单并下载')
    await wrapper.get('button[aria-label="执行发送订单给供应商"]').trigger('click'); await flushPromises()
    expect(cartonApiMock.downloadPurchaseOrderBatch).toHaveBeenCalledTimes(1)
    expect(cartonApiMock.downloadPurchaseOrderBatch).toHaveBeenCalledWith('huaxing', batch.id)
    expect(wrapper.text()).toContain('已确认并锁定 2 张订单，合并为 1 张采购单并生成到供应商协同')
    for (const order of orders) expect(wrapper.get(`[data-order-no="${order.order_no}"]`).text()).toContain('已确认锁定')
    expect(wrapper.text()).not.toContain('批量确认锁定失败')
    expect(wrapper.text()).toContain(downloadFails ? '合并单下载失败' : '合并采购单已下载')
    expect(cartonApiMock.listAuditEvents).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it.each(['download'])('ignores old-factory confirmation results during %s refresh', async (phase) => {
    const orders = ['CT-SCOPE-A', 'CT-SCOPE-B'].map(orderNo => orderFixture(orderNo, businessDateOffset(5)))
    mockReceiptWorkspace(orders)
    const batch = { id: 'CPB-SCOPE', document_no: 'CG-260929-SCOPE', order_count: 2, generated_at: '2026-09-29T08:00:00+08:00' }
    cartonApiMock.bulkSubmitOrdersToSupplier.mockResolvedValue(orders.map(order => ({
      ...order, status: 'PENDING_SUPPLIER', revision: order.revision + 1, purchase_order_batch: batch,
    })))
    const wrapper = mountView('orders'); await flushPromises()
    const switchFactory = () => { routeState.query.factory = 'huadeng' }
    cartonApiMock.downloadPurchaseOrderBatch.mockImplementationOnce(async () => { switchFactory(); return new Blob(['xlsx']) })
    for (const order of orders) await wrapper.get(`input[aria-label="选择订单 ${order.order_no}"]`).setValue(true)
    await findButton(wrapper, '发给供应商（2）').trigger('click')
    await wrapper.get('button[aria-label="执行发送订单给供应商"]').trigger('click'); await flushPromises()
    expect(cartonApiMock.downloadPurchaseOrderBatch).toHaveBeenCalledTimes(1)
    expect(window.URL.createObjectURL).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('downloads the mapping template and imports grouped history orders', async () => {
    const importedOrder = {
      id: 'CTO-HISTORY',
      factory_id: 'huaxing',
      order_no: 'HIST-2025-001',
      customer_code: 'DICKIE',
      customer_name: 'Dickie',
      supplier_id: 'CSP-huaxing-HEYUAN-DONGKANG',
      supplier_name: '河源东康纸品有限公司',
      contract_no: 'SC700145365',
      item_no: '203302044',
      product_name: '产品示例',
      product_order_quantity: '3600',
      order_date: '2025-08-05',
      due_date: '2025-08-12',
      status: 'CONFIRMED',
      note: '历史订单补录',
      revision: 1,
      created_by: 'warehouse_keeper',
      created_by_name: '仓管员',
      updated_by: 'warehouse_keeper',
      updated_by_name: '仓管员',
      created_at: '2026-08-10T10:00:00+08:00',
      updated_at: '2026-08-10T10:00:00+08:00',
      lines: [{
        id: 'CTL-HISTORY-1',
        line_no: 1,
        packaging_type: '外箱',
        paper_quality: 'A33+B',
        specification: '31.5 × 11.125 × 11.25',
        dimension_unit: 'in',
        usage_quantity: '120',
        required_quantity: '30',
        received_quantity: '0',
        remaining_quantity: '30',
        unit: '个',
        unit_price: '3.46',
        currency: 'CNY',
        price_source: '历史合同',
        note: '',
      }],
    }
    cartonApiMock.listCustomers.mockResolvedValue([{ customer_code: 'DICKIE', customer_name: 'Dickie', status: 'ACTIVE' }])
    cartonApiMock.listOrders.mockResolvedValueOnce([]).mockResolvedValueOnce([importedOrder])
    cartonApiMock.listMovements.mockResolvedValue([])
    cartonApiMock.listClosings.mockResolvedValue([])
    cartonApiMock.listExceptions.mockResolvedValue([])
    cartonApiMock.uploadHistoryOrders.mockResolvedValue({
      factory_id: 'huaxing',
      original_filename: '历史订单.xlsx',
      row_count: 4,
      group_count: 1,
      imported_count: 1,
      imported_line_count: 4,
      skipped_count: 0,
      imported_orders: ['HIST-2025-001'],
      skipped_orders: [],
      warnings: [],
    })

    const wrapper = mountView('orders')
    await flushPromises()

    await wrapper.get('[aria-label="订单导入入口"]').trigger('click'); await flushPromises()
    expect(findButton(wrapper, '导入历史订单').attributes('disabled')).toBeUndefined()
    await findButton(wrapper, '导入历史订单').trigger('click'); await flushPromises()
    const template = wrapper.get('a[download="纸箱历史订单导入模板.xlsx"]')
    expect(template.text()).toContain('下载历史订单模板')
    expect(template.attributes('href')).toBe('/templates/carton-history-order-import-template.xlsx?v=carton-history-guide-v4')

    const input = wrapper.get('input[aria-label="选择历史订单文件"]')
    const file = new File(['xlsx'], '历史订单.xlsx', {
      type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    })
    Object.defineProperty(input.element, 'files', { configurable: true, value: [file] })
    await input.trigger('change')
    await flushPromises()

    expect(cartonApiMock.uploadHistoryOrders).not.toHaveBeenCalled()
    wrapper.getComponent({ name: 'CartonHistoryImportDialog' }).vm.$emit('imported', await cartonApiMock.uploadHistoryOrders())
    await flushPromises()
    expect(wrapper.text()).toContain('已导入 1 张、4 条纸品')
    expect(wrapper.find('[data-order-no="HIST-2025-001"]').exists()).toBe(true)
    expect(wrapper.get('[data-order-no="HIST-2025-001"]').text()).not.toContain('HIST-2025-001')
  })

  it('expands multi-paper rows without selecting them and preserves selected papers while collapsing', async () => {
    const orders = ['CT-ROW-A', 'CT-ROW-B'].map(no => {
      const order = orderFixture(no, businessDateOffset(3), 'PENDING_SUPPLIER')
      order.lines.push({ ...order.lines[0]!, id: `INNER-${no}`, line_no: 2, packaging_type: '内箱' })
      return order
    })
    mockReceiptWorkspace(orders)
    const wrapper = mountView('receipts'); await flushPromises()
    const first = wrapper.get('[data-receipt-order="CT-ROW-A"]')
    const second = wrapper.get('[data-receipt-order="CT-ROW-B"]')
    await first.get('[aria-label="CT-ROW-A 纸品明细"]').trigger('click')
    expect(first.get<HTMLInputElement>('input[aria-label="选择 CT-ROW-A 待收订单"]').element.checked).toBe(false)
    expect(first.find('[aria-label="展开 CT-ROW-A 收料纸品"]').exists()).toBe(false)
    expect(first.find('[aria-label="CT-ROW-A 选择收料纸品"]').exists()).toBe(true)
    const paper = first.get<HTMLInputElement>('input[aria-label="选择纸品 LINE-CT-ROW-A"]')
    await paper.setValue(true)
    expect(first.get<HTMLInputElement>('input[aria-label="选择 CT-ROW-A 待收订单"]').element.indeterminate).toBe(true)
    await second.get('.receipt-order-ledger-grid').trigger('click')
    expect(second.find('[aria-label="CT-ROW-B 选择收料纸品"]').exists()).toBe(true)
    expect(paper.element.checked).toBe(true)
    await first.get('.receipt-order-ledger-grid').trigger('click')
    expect(first.find('[aria-label="CT-ROW-A 选择收料纸品"]').exists()).toBe(false)
    await first.get('.receipt-order-ledger-grid').trigger('click')
    expect(first.get<HTMLInputElement>('input[aria-label="选择纸品 LINE-CT-ROW-A"]').element.checked).toBe(true)
    expect(wrapper.find('[role="dialog"]').exists()).toBe(false)
    expect(cartonApiMock.createReceipt).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('directly selects the only pending paper without an expander and keeps row actions independent', async () => {
    const order = orderFixture('CT-ROW', businessDateOffset(3), 'PENDING_SUPPLIER')
    order.lines.push({ ...order.lines[0]!, id: 'COMPLETE-ROW', received_quantity: '100', remaining_quantity: '0' })
    mockReceiptWorkspace([order])
    const wrapper = mountView('receipts'); await flushPromises()
    const row = wrapper.get('[data-receipt-order="CT-ROW"]')
    const checkbox = row.get<HTMLInputElement>('input[aria-label="选择 CT-ROW 待收订单"]')
    await row.get('.receipt-order-ledger-grid').trigger('click')
    expect(checkbox.element.checked).toBe(true)
    expect(row.find('[aria-label="展开 CT-ROW 收料纸品"]').exists()).toBe(false)
    expect(row.find('[aria-label="CT-ROW 选择收料纸品"]').exists()).toBe(false)
    await checkbox.setValue(false)
    expect(checkbox.element.checked).toBe(false)
    await row.get('button[aria-label="查看 CT-ROW 完整订单明细"]').trigger('click')
    expect(wrapper.find('[data-testid="order-detail-overlay"]').exists()).toBe(true)
    expect(checkbox.element.checked).toBe(false)
    await wrapper.get('button[aria-label="关闭订单明细"]').trigger('click')
    await row.get('button[aria-label="登记 CT-ROW 收料"]').trigger('click'); await flushPromises()
    expect(wrapper.get('[role="dialog"]').text()).toContain('CT-ROW')
    expect(wrapper.find('input[aria-label="MANUAL-LINE-CT-ROW 实收"]').exists()).toBe(false)
    expect(wrapper.get('input[aria-label="MANUAL-LINE-CT-ROW 送货数量"]').exists()).toBe(true)
    expect(row.find('[aria-label="CT-ROW 选择收料纸品"]').exists()).toBe(false)
    expect(cartonApiMock.createReceipt).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('selects a customer contract and posts only checked paper lines across distinct POs without completing unreceived siblings', async () => {
    const first = { ...orderFixture('PAPER-A', businessDateOffset(3), 'PENDING_SUPPLIER'), contract_no: 'SC-SHARED', customer_po: 'PO-A', item_no: 'SAME-ITEM' }
    first.lines.push({ ...first.lines[0]!, id: 'INNER-A', line_no: 2, packaging_type: '内箱', specification: '8*6*3' },
      { ...first.lines[0]!, id: 'CARD-A', line_no: 3, packaging_type: '平卡', unit: '张', paper_quality: '', specification: '', unit_price: '0' })
    const second = { ...orderFixture('PAPER-B', businessDateOffset(3), 'PENDING_SUPPLIER'), contract_no: 'SC-SHARED', customer_po: 'PO-B', item_no: 'SAME-ITEM' }
    const otherCustomer = { ...orderFixture('PAPER-C', businessDateOffset(3), 'PENDING_SUPPLIER'), contract_no: 'SC-SHARED', customer_code: 'BETA', customer_name: 'Beta' }
    mockReceiptWorkspace([first, second, otherCustomer])
    deliveryApiMock.warehouseReceive.mockResolvedValue({ delivery_id: 'CUD-PAPER', receipts: [{ id: 'RC-PAPER', receipt_no: 'RC-PAPER', status: 'POSTED', revision: 2, lines: [] }] })
    const wrapper = mountView('receipts'); await flushPromises()
    await wrapper.get('select[aria-label="选择收料合同"]').setValue(JSON.stringify(['DICKIE', 'SC-SHARED']))
    expect(wrapper.findAll('[data-receipt-order]')).toHaveLength(2)
    expect(wrapper.find('[aria-label="PAPER-C 选择收料纸品"]').exists()).toBe(false)
    const firstGroup = wrapper.get('[aria-label="PAPER-A 选择收料纸品"]')
    expect(firstGroup.text()).toContain('客户 PO：PO-A')
    expect(wrapper.get('[data-receipt-order="PAPER-B"]').text()).toContain('PO-B')
    expect(wrapper.find('[aria-label="PAPER-B 选择收料纸品"]').exists()).toBe(false)
    expect(firstGroup.get<HTMLInputElement>('input[aria-label="选择纸品 LINE-PAPER-A"]').element.checked).toBe(true)
    expect(firstGroup.find('input[type=number]').exists()).toBe(false)
    await firstGroup.get('input[aria-label="选择纸品 CARD-A"]').setValue(false)
    await findButton(wrapper, '登记所选订单收料').trigger('click'); await flushPromises()
    const dialog = wrapper.get('[role="dialog"]')
    expect(dialog.text()).not.toContain('全部收齐，确认后自动完成')
    await dialog.get('input[aria-label="MANUAL-LINE-PAPER-A 送货数量"]').setValue('100')
    await dialog.get('input[aria-label="选择纸品 INNER-A"]').setValue(true)
    await dialog.get('input[aria-label="MANUAL-INNER-A 送货数量"]').setValue('25')
    await dialog.get('input[aria-label="选择纸品 LINE-PAPER-B"]').setValue(true)
    await dialog.get('input[aria-label="MANUAL-LINE-PAPER-B 送货数量"]').setValue('15')
    await wrapper.get('input[aria-label="人工送货单号"]').setValue('DN-PAPERS')
    for (const price of dialog.findAll('input[aria-label$=" 单价"]:enabled')) await price.setValue('2.5')
    for (const picker of dialog.findAll('input[aria-label="仓库及仓位"]')) await picker.setValue('A-01')
    const review = dialog.get('[data-testid="receipt-review-table"]')
    expect(review.text()).toContain('PO-A'); expect(review.text()).toContain('PO-B')
    expect(review.text()).toContain('平卡')
    expect(review.get<HTMLInputElement>('input[aria-label="选择纸品 CARD-A"]').element.checked).toBe(false)
    expect(review.get('input[aria-label="MANUAL-CARD-A 送货数量"]').attributes('disabled')).toBeDefined()
    expect(dialog.find('[aria-label$="选择收料纸品"]').exists()).toBe(false)
    expect(dialog.find('input[aria-label$="本次实际收到"]').exists()).toBe(false)
    expect(review.findAll('input[aria-label="MANUAL-INNER-A 送货数量"]')).toHaveLength(1)
    await findButton(wrapper, '确认入库').trigger('click'); await flushPromises()
    expect(deliveryApiMock.warehouseReceive).toHaveBeenCalledTimes(1)
    expect(deliveryApiMock.warehouseReceive).toHaveBeenCalledWith(expect.objectContaining({

      formal_lines: [expect.objectContaining({ order_line_id: 'LINE-PAPER-A', received_quantity: 100, delivered_quantity: 100 }),
        expect.objectContaining({ order_line_id: 'INNER-A', received_quantity: 25, delivered_quantity: 25 }),
        expect.objectContaining({ order_line_id: 'LINE-PAPER-B', received_quantity: 15, delivered_quantity: 15 })],
    }))
    expect(dialog.text()).not.toContain('全部明细已收齐并自动完成')
    expect(cartonApiMock.confirmReceipt).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('preserves paper inputs when adding contracts and excludes unchecked values from all receipt validation', async () => {
    const orders = ['KEEP-A', 'KEEP-B'].map(no => orderFixture(no, businessDateOffset(3), 'PENDING_SUPPLIER'))
    mockReceiptWorkspace(orders)
    deliveryApiMock.warehouseReceive.mockResolvedValue({ delivery_id: 'CUD-KEEP', receipts: [{ id: 'RC-KEEP', receipt_no: 'RC-KEEP', status: 'POSTED', revision: 2, lines: [] }] })
    const wrapper = mountView('receipts'); await flushPromises()
    await wrapper.get('select[aria-label="选择收料合同"]').setValue(JSON.stringify(['DICKIE', 'SC-KEEP-A']))
    await findButton(wrapper, '登记所选订单收料').trigger('click'); await flushPromises()
    await wrapper.get('input[aria-label="MANUAL-LINE-KEEP-A 送货数量"]').setValue('12')
    await wrapper.get('input[aria-label="MANUAL-LINE-KEEP-A 单价"]').setValue('2.5')
    await wrapper.get('input[aria-label="人工送货单号"]').setValue('DN-KEEP-PAPERS')
    await wrapper.get('input[aria-label="实际验收日期"]').setValue('2026-09-20')
    await wrapper.get('button[aria-label="关闭收料录入"]').trigger('click')
    await wrapper.get('select[aria-label="选择收料合同"]').setValue(JSON.stringify(['DICKIE', 'SC-KEEP-B']))
    await findButton(wrapper, '登记所选订单收料').trigger('click'); await flushPromises()
    expect(wrapper.get<HTMLInputElement>('input[aria-label="MANUAL-LINE-KEEP-A 送货数量"]').element.value).toBe('12')
    expect(wrapper.get<HTMLInputElement>('input[aria-label="人工送货单号"]').element.value).toBe('DN-KEEP-PAPERS')
    expect(wrapper.get<HTMLInputElement>('input[aria-label="实际验收日期"]').element.value).toBe('2026-09-20')
    await wrapper.get('input[aria-label="选择纸品 LINE-KEEP-B"]').setValue(true)
    await wrapper.get('input[aria-label="MANUAL-LINE-KEEP-B 送货数量"]').setValue('999')
    await wrapper.get('input[aria-label="MANUAL-LINE-KEEP-B 单价"]').setValue('0')
    await wrapper.get('input[aria-label="选择纸品 LINE-KEEP-B"]').setValue(false)
    await wrapper.get('input[aria-label="仓库及仓位"]').setValue('A-01')
    await findButton(wrapper, '确认入库').trigger('click'); await flushPromises()
    expect(deliveryApiMock.warehouseReceive).toHaveBeenCalledWith(expect.objectContaining({
      formal_lines: [expect.objectContaining({ order_line_id: 'LINE-KEEP-A', received_quantity: 12 })],
    }))
    wrapper.unmount()
  })

  it('requires positive entered quantities and retains a failed manual paper submission for correction', async () => {
    mockReceiptWorkspace([orderFixture('VALIDATE', businessDateOffset(3), 'PENDING_SUPPLIER')])
    deliveryApiMock.warehouseReceive.mockRejectedValue(new Error('当前订单待收数量已变更，请刷新核对'))
    const wrapper = mountView('receipts'); await flushPromises()
    await wrapper.get('button[aria-label="登记 VALIDATE 收料"]').trigger('click'); await flushPromises()
    await wrapper.get('input[aria-label="选择纸品 LINE-VALIDATE"]').setValue(true)
    await wrapper.get('input[aria-label="人工送货单号"]').setValue('DN-VALIDATE')
    await findButton(wrapper, '确认入库').trigger('click')
    expect(wrapper.get('[data-testid="receipt-save-feedback"]').text()).toContain('大于 0 的本次实际收到数量')
    expect(deliveryApiMock.warehouseReceive).not.toHaveBeenCalled()
    await wrapper.get('input[aria-label="MANUAL-LINE-VALIDATE 送货数量"]').setValue('101')
    await findButton(wrapper, '确认入库').trigger('click')
    expect(wrapper.get('[data-testid="receipt-save-feedback"]').text()).toContain('不能大于该订单明细当前待收数量')
    expect(deliveryApiMock.warehouseReceive).not.toHaveBeenCalled()
    await wrapper.get('input[aria-label="MANUAL-LINE-VALIDATE 送货数量"]').setValue('30')
    await wrapper.get('input[aria-label="MANUAL-LINE-VALIDATE 单价"]').setValue('2.5')
    await wrapper.get('input[aria-label="仓库及仓位"]').setValue('A-01')
    await findButton(wrapper, '确认入库').trigger('click'); await flushPromises()
    expect(wrapper.get('[data-testid="receipt-save-feedback"]').text()).toContain('入库未完成（提交收料并过账）')
    expect(wrapper.get('[data-testid="receipt-save-feedback"]').text()).toContain('当前订单待收数量已变更')
    expect(wrapper.get<HTMLInputElement>('input[aria-label="MANUAL-LINE-VALIDATE 送货数量"]').element.value).toBe('30')
    expect(wrapper.get('input[aria-label="MANUAL-LINE-VALIDATE 送货数量"]').attributes('disabled')).toBeUndefined()
    expect(cartonApiMock.confirmReceipt).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('keeps imported paper selection and independent partial physical receipt quantities', async () => {
    mockReceiptWorkspace([orderFixture('CT-IMPORT-COMPAT', businessDateOffset(3), 'PENDING_SUPPLIER')])
    const wrapper = mountView('receipts'); await flushPromises()
    // The retired upload entry still supports historical import continuation.
    const state = wrapper.vm as unknown as { applyReceiptImport: (batch: CartonImportBatchResponse) => void; showReceiptDialog: boolean }
    const batch = { id: 'IMPORT-COMPAT', parse_summary: { rows: [{ match_status: 'MATCHED', order_line_id: 'LINE-CT-IMPORT-COMPAT',
      order_no: 'CT-IMPORT-COMPAT', delivery_note_no: 'DN-IMPORT-COMPAT', delivered_quantity: '100', customer_code: 'DICKIE',
      contract_no: 'SC-CT-IMPORT-COMPAT', item_no: 'ITEM-CT-IMPORT-COMPAT', packaging_type: '外箱', paper_quality: 'A33',
      specification: '12*11*5', unit_price: '2.5', unit: '个' }] } } as CartonImportBatchResponse
    state.applyReceiptImport(batch); state.showReceiptDialog = true; await flushPromises()
    const dialog = wrapper.get('[role="dialog"]')
    const checkbox = dialog.get<HTMLInputElement>('[aria-label="选择纸品 LINE-CT-IMPORT-COMPAT"]')
    expect(checkbox.element.checked).toBe(false)
    await checkbox.setValue(true)
    const received = dialog.get('input[aria-label$=" 实收"]')
    await received.setValue('80')
    await dialog.get('input[aria-label$=" 破损"]').setValue('2')
    expect(dialog.get('[data-label="送货数量"] > .tabular-nums').text()).toBe('100')
    expect(dialog.get('[data-label="实收入库"]').text()).toBe('78个')
    expect(cartonApiMock.createReceipt).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('reloads receipt bins on entry even when the page cache has no candidates', async () => {
    mockReceiptWorkspace([orderFixture('CT-RELOAD-BINS', businessDateOffset(3), 'PENDING_SUPPLIER')])
    positionsMock.locations.mockResolvedValue([])
    const wrapper = mountView('receipts', { Teleport: true }); await flushPromises()
    positionsMock.locations.mockClear().mockResolvedValue([{ id: 'LOC-NEW', factory_id: 'huaxing', warehouse: '一仓', bin_code: 'A01', label: '一仓／A01', status: 'ACTIVE' }])
    await wrapper.get('button[aria-label="登记 CT-RELOAD-BINS 收料"]').trigger('click'); await flushPromises()
    expect(positionsMock.locations).toHaveBeenCalledWith('huaxing')
    await fillAllManualReceiptPapers(wrapper)
    await wrapper.get('input[aria-label="仓库及仓位"]').trigger('click'); await flushPromises()
    expect(wrapper.findAll('[role="listbox"] [role="option"]').map(row => row.text())).toContain('一仓／A01')
    expect(cartonApiMock.createReceipt).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('retries failed receipt bins without discarding entered quantities', async () => {
    mockReceiptWorkspace([orderFixture('CT-RETRY-BINS', businessDateOffset(3), 'PENDING_SUPPLIER')])
    const wrapper = mountView('receipts', { Teleport: true }); await flushPromises()
    positionsMock.locations.mockRejectedValueOnce(new Error('仓位查询超时'))
    await wrapper.get('button[aria-label="登记 CT-RETRY-BINS 收料"]').trigger('click'); await flushPromises()
    await fillAllManualReceiptPapers(wrapper)
    const amount = wrapper.get('input[aria-label="MANUAL-LINE-CT-RETRY-BINS 送货数量"]')
    await amount.setValue('55')
    expect(wrapper.get('[data-testid="receipt-location-status"]').text()).toContain('仓位查询超时')
    expect(wrapper.get('input[aria-label="仓库及仓位"]').attributes('disabled')).toBeDefined()
    await wrapper.get('button[aria-label="刷新本单入库仓位"]').trigger('click'); await flushPromises()
    expect((amount.element as HTMLInputElement).value).toBe('55')
    expect(wrapper.get('input[aria-label="仓库及仓位"]').attributes('disabled')).toBeUndefined()
    await wrapper.get('input[aria-label="仓库及仓位"]').trigger('click'); await flushPromises()
    expect(wrapper.findAll('[role="listbox"] [role="option"]').length).toBeGreaterThan(0)
    expect(cartonApiMock.createReceipt).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('discards old receipt bin responses after closing and reopening the dialog', async () => {
    mockReceiptWorkspace([orderFixture('CT-LATE-BINS', businessDateOffset(3), 'PENDING_SUPPLIER')])
    const wrapper = mountView('receipts', { Teleport: true }); await flushPromises()
    let finish!: (rows: unknown[]) => void
    positionsMock.locations.mockReturnValueOnce(new Promise(resolve => { finish = resolve }))
    await wrapper.get('button[aria-label="登记 CT-LATE-BINS 收料"]').trigger('click'); await flushPromises()
    expect(wrapper.get('[data-testid="receipt-location-status"]').text()).toContain('正在读取')
    await wrapper.get('button[aria-label="关闭收料录入"]').trigger('click'); await flushPromises()
    await wrapper.get('button[aria-label="登记 CT-LATE-BINS 收料"]').trigger('click'); await flushPromises()
    finish([{ id: 'STALE', factory_id: 'huaxing', label: '过期仓位', status: 'ACTIVE' }]); await flushPromises()
    await fillAllManualReceiptPapers(wrapper)
    await wrapper.get('input[aria-label="仓库及仓位"]').trigger('click'); await flushPromises()
    expect(wrapper.findAll('[role="listbox"] [role="option"]').map(row => row.text())).not.toContain('过期仓位')
    expect(wrapper.findAll('[role="listbox"] [role="option"]').map(row => row.text())).toContain('A-01')
    wrapper.unmount()
  })

  it('clears receipt bins on an authorization change and ignores the old request', async () => {
    mockReceiptWorkspace([orderFixture('CT-AUTH-BINS', businessDateOffset(3), 'PENDING_SUPPLIER')])
    const wrapper = mountView('receipts', { Teleport: true }); await flushPromises()
    let finish!: (rows: unknown[]) => void
    positionsMock.locations.mockReturnValueOnce(new Promise(resolve => { finish = resolve }))
    await wrapper.get('button[aria-label="登记 CT-AUTH-BINS 收料"]').trigger('click'); await flushPromises()
    authStoreState.authorizationVersion++; await flushPromises()
    finish([{ id: 'OLD-AUTH', factory_id: 'huaxing', label: '旧授权仓位', status: 'ACTIVE' }]); await flushPromises()
    await wrapper.get('button[aria-label="登记 CT-AUTH-BINS 收料"]').trigger('click'); await flushPromises()
    await fillAllManualReceiptPapers(wrapper)
    await wrapper.get('input[aria-label="仓库及仓位"]').trigger('click'); await flushPromises()
    expect(wrapper.findAll('[role="listbox"] [role="option"]').map(row => row.text())).not.toContain('旧授权仓位')
    expect(wrapper.findAll('[role="listbox"] [role="option"]').map(row => row.text())).toContain('A-01')
    wrapper.unmount()
  })

  it('shows an empty receipt bin catalogue without creating a location or a receipt', async () => {
    mockReceiptWorkspace([orderFixture('CT-EMPTY-BINS', businessDateOffset(3), 'PENDING_SUPPLIER')])
    const wrapper = mountView('receipts'); await flushPromises()
    positionsMock.locations.mockResolvedValue([])
    await wrapper.get('button[aria-label="登记 CT-EMPTY-BINS 收料"]').trigger('click'); await flushPromises()
    expect(wrapper.get('[data-testid="receipt-location-status"]').text()).toContain('当前厂区暂无可用仓位')
    expect(positionsMock.create).not.toHaveBeenCalled()
    expect(cartonApiMock.createReceipt).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('posts the selected receipt bin with an empty inventory cache and returns to the list', async () => {
    mockReceiptWorkspace([orderFixture('CT-POSTED-BINS', businessDateOffset(3), 'PENDING_SUPPLIER')])
    positionsMock.locations.mockResolvedValue([])
    deliveryApiMock.warehouseReceive.mockResolvedValue({ delivery_id: 'CUD-TEST', receipts: [{ id: 'RC-POSTED-BINS', receipt_no: 'RC-POSTED-BINS', status: 'POSTED', revision: 2, lines: [] }] })
    const wrapper = mountView('receipts'); await flushPromises()
    positionsMock.locations.mockResolvedValueOnce([{ id: 'LOC-POSTED', factory_id: 'huaxing', warehouse: '一仓', bin_code: 'A01', label: '一仓／A01', status: 'ACTIVE' }])
    await wrapper.get('button[aria-label="登记 CT-POSTED-BINS 收料"]').trigger('click'); await flushPromises()
    await fillAllManualReceiptPapers(wrapper)
    await wrapper.get('input[aria-label="人工送货单号"]').setValue('DN-POSTED-BINS')
    await wrapper.get('input[aria-label="仓库及仓位"]').setValue('一仓／A01')
    await findButton(wrapper, '确认入库').trigger('click'); await flushPromises()
    expect(deliveryApiMock.warehouseReceive).toHaveBeenCalledTimes(1)
    expect(deliveryApiMock.warehouseReceive.mock.calls[0]![0].formal_lines[0]?.location_allocations).toEqual([
      { location_id: 'LOC-POSTED', quantity: 100 },
    ])
    expect(wrapper.find('[data-testid="receipt-entry-body"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it('calculates effective receipts in the dialog without posting inventory', async () => {
    mockReceiptWorkspace([orderFixture('CT-DAMAGE', businessDateOffset(3), 'PENDING_SUPPLIER')])
    const wrapper = mountView('receipts')
    await flushPromises()
    expect(wrapper.find('[role="dialog"]').exists()).toBe(false)
    await wrapper.get('button[aria-label="登记 CT-DAMAGE 收料"]').trigger('click')
    await flushPromises()
    await fillAllManualReceiptPapers(wrapper)
    expect(wrapper.get('[role="dialog"]').text()).toContain('收料反馈明细')
    await wrapper.get('input[aria-label="MANUAL-LINE-CT-DAMAGE 破损"]').setValue('2')
    await wrapper.get('input[aria-label="MANUAL-LINE-CT-DAMAGE 拒收"]').setValue('3')
    expect(wrapper.get('[role="dialog"]').text()).toContain('实收入库95')
    expect(cartonApiMock.createReceipt).not.toHaveBeenCalled()
    expect(cartonApiMock.confirmReceipt).not.toHaveBeenCalled()
    await findButton(wrapper, '确认入库').trigger('click')
    expect(wrapper.get('[data-testid="receipt-save-feedback"]').text()).toContain('请先填写送货单号')
    expect(cartonApiMock.createReceipt).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('keeps actual acceptance independent from September order/delivery dates through reopening and posting', async () => {
    const order = { ...orderFixture('CT-ACCEPTANCE', businessDateOffset(3), 'PENDING_SUPPLIER'), order_date: '2026-09-30' }
    mockReceiptWorkspace([order])
    deliveryApiMock.warehouseReceive.mockImplementation(async (payload) => ({ delivery_id: 'CUD-TEST', receipts: [{ ...payload,
      id: 'CTR-ACCEPTANCE', receipt_no: 'RC-ACCEPTANCE', status: 'POSTED', revision: 2, lines: [],
    }] }))
    const wrapper = mountView('receipts')
    await flushPromises()
    await wrapper.get('button[aria-label="登记 CT-ACCEPTANCE 收料"]').trigger('click')
    await flushPromises()
    await fillAllManualReceiptPapers(wrapper)
    expect(wrapper.get<HTMLInputElement>('input[aria-label="实际验收日期"]').element.value).toBe(businessDateOffset(0))
    await wrapper.get('input[aria-label="人工送货单号"]').setValue('DN-ACCEPTANCE')
    await wrapper.get('input[aria-label="人工送货日期"]').setValue('2026-09-30')
    await wrapper.get('input[aria-label="实际验收日期"]').setValue('2026-10-02')
    await wrapper.get('input[aria-label="仓库及仓位"]').setValue('A-01')
    await wrapper.get('button[aria-label="关闭收料录入"]').trigger('click')
    await findButton(wrapper, '收料历史').trigger('click'); await flushPromises()
    await findButton(wrapper, '待收订单').trigger('click'); await flushPromises()
    await wrapper.get('button[aria-label="登记 CT-ACCEPTANCE 收料"]').trigger('click')
    await flushPromises()
    await fillAllManualReceiptPapers(wrapper)
    expect(wrapper.get<HTMLInputElement>('input[aria-label="实际验收日期"]').element.value).toBe('2026-10-02')
    await findButton(wrapper, '确认入库').trigger('click')
    await flushPromises()
    expect(deliveryApiMock.warehouseReceive).toHaveBeenCalledWith(expect.objectContaining({
      delivery_date: '2026-09-30', acceptance_date: '2026-10-02',
    }))
    expect(wrapper.find('[data-testid="receipt-entry-body"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it('creates a manual receipt and confirms a fully received order', async () => {
    const openOrder = {
      id: 'CTO-MANUAL-001',
      factory_id: 'huaxing',
      order_no: 'CT-260805-76C698',
      customer_code: 'DICKIE',
      customer_name: 'Dickie',
      supplier_id: 'CSP-huaxing-HEYUAN-DONGKANG',
      supplier_name: '河源东康纸品有限公司',
      contract_no: '3722111',
      item_no: '20330022444',
      product_name: '',
      product_order_quantity: '3600',
      order_date: '2026-08-05',
      due_date: '2026-08-12',
      status: 'PENDING_SUPPLIER',
      note: '',
      revision: 1,
      created_by: 'admin',
      created_by_name: '系统管理员',
      updated_by: 'admin',
      updated_by_name: '系统管理员',
      created_at: '2026-08-05T10:00:00+08:00',
      updated_at: '2026-08-05T10:00:00+08:00',
      lines: [{
        id: 'CTL-MANUAL-001',
        line_no: 1,
        packaging_type: '外箱',
        paper_quality: 'A33+B',
        specification: '12*11*5',
        dimension_unit: 'in',
        usage_quantity: '1',
        required_quantity: '3600',
        received_quantity: '0',
        remaining_quantity: '3600',
        unit: '个',
        unit_price: '3.46',
        currency: 'HKD',
        price_source: 'manual',
        note: '',
      }],
    }
    cartonApiMock.listCustomers.mockResolvedValue([{
      customer_code: 'DICKIE',
      customer_name: 'Dickie',
      status: 'ACTIVE',
    }])
    cartonApiMock.listOrders.mockResolvedValue([openOrder])
    cartonApiMock.listMovements.mockResolvedValue([])
    cartonApiMock.listInventoryBalances.mockResolvedValue([])
    cartonApiMock.listClosings.mockResolvedValue([])
    cartonApiMock.listExceptions.mockResolvedValue([])
    cartonApiMock.latestReceiptImport.mockResolvedValue(null)
    deliveryApiMock.warehouseReceive.mockResolvedValue({ delivery_id: 'CUD-TEST', receipts: [{
      id: 'CTR-MANUAL-001',
      receipt_no: 'RC-260811-ABC123',
      status: 'PENDING_CONFIRMATION',
      revision: 1,
      lines: [],
    }] })
    deliveryApiMock.warehouseReceive.mockImplementation(async () => {
      cartonApiMock.listOrders.mockResolvedValue([{
        ...openOrder,
        status: 'COMPLETED',
        revision: 2,
        lines: openOrder.lines.map((line) => ({
          ...line,
          received_quantity: '3600',
          remaining_quantity: '0',
        })),
      }])
      return { delivery_id: 'CUD-TEST', receipts: [{
        id: 'CTR-MANUAL-001',
        receipt_no: 'RC-260811-ABC123',
        status: 'POSTED',
        revision: 2,
        lines: [],
      }] }
    })

    const wrapper = mountView('receipts')
    await flushPromises()
    expect(wrapper.text()).toContain('待收订单 1 张')
    expect(wrapper.text()).not.toContain('收料反馈明细')
    expect(wrapper.find('input[aria-label="人工送货单号"]').exists()).toBe(false)
    expect(wrapper.get('[data-receipt-order="CT-260805-76C698"]').text()).toContain('3722111')
    expect(wrapper.get('[data-receipt-order="CT-260805-76C698"]').text()).toContain('纸品合计')
    expect(wrapper.get('[data-receipt-order="CT-260805-76C698"]').text()).toContain('3,600')
    await wrapper.get('button[aria-label="查看 CT-260805-76C698 完整订单明细"]').trigger('click')
    expect(wrapper.get('[role="dialog"]').text()).toContain('12*11*5')
    await wrapper.get('button[aria-label="关闭订单明细"]').trigger('click')
    await findButton(wrapper, '供应商发货待收').trigger('click')
    await flushPromises()
    expect(wrapper.text()).not.toContain('人工录入订单收料')
    expect(wrapper.text()).not.toContain('等待导入并复核送货单')
    expect(wrapper.findComponent({ name: 'CartonSupplierReceiving' }).exists()).toBe(true)
    await wrapper.get('[aria-label="收料入库子页面"]').findAll('button').find(button => button.text().includes('待收订单'))!.trigger('click')
    await flushPromises()
    expect(wrapper.findAll('button').some((button) => button.text() === '人工录入收料')).toBe(false)
    expect(wrapper.findAll('button').some((button) => button.text() === '导入送货单')).toBe(false)
    expect(wrapper.find('[role="dialog"]').exists()).toBe(false)
    await wrapper.get('button[aria-label="登记 CT-260805-76C698 收料"]').trigger('click')
    await flushPromises()
    await fillAllManualReceiptPapers(wrapper, '')

    expect(wrapper.text()).toContain('人工录入订单收料')
    const receiptTable = wrapper.get('[data-testid="receipt-review-table"]')
    expect(receiptTable.text()).toContain('CT-260805-76C698')
    expect(receiptTable.text()).toContain('3722111')
    expect(receiptTable.text()).toContain('人工录入')
    expect(wrapper.text()).toContain('全部收齐，确认后自动完成')
    await findButton(wrapper, '确认入库').trigger('click')
    expect(deliveryApiMock.warehouseReceive).not.toHaveBeenCalled()
    expect(wrapper.get('[data-testid="receipt-save-feedback"]').attributes('role')).toBe('alert')
    expect(wrapper.get('[data-testid="receipt-save-feedback"]').text()).toContain('请先填写送货单号')
    expect(wrapper.get('input[aria-label="人工送货单号"]').attributes('aria-invalid')).toBe('true')

    await wrapper.get('input[aria-label="人工送货单号"]').setValue('DN-MANUAL-260811-001')
    await wrapper.get('input[aria-label="仓库及仓位"]').setValue('A-01')
    const receiptPrice = wrapper.get<HTMLInputElement>('input[aria-label="MANUAL-CTL-MANUAL-001 单价"]')
    const zeroPriceChoice = 'select[aria-label="MANUAL-CTL-MANUAL-001 零价处理"]'
    expect(receiptPrice.element.value).toBe('')
    expect(wrapper.find(zeroPriceChoice).exists()).toBe(false)
    expect(receiptPrice.element.closest('td')?.textContent).toContain('HKD / 个')
    for (const price of ['', '-1', '1.1234567', '1000000000000']) {
      await receiptPrice.setValue(price)
      await findButton(wrapper, '确认入库').trigger('click')
      expect(deliveryApiMock.warehouseReceive).not.toHaveBeenCalled()
      expect(wrapper.get('[data-testid="receipt-save-feedback"]').text()).toContain('单价')
    }
    await receiptPrice.setValue('0')
    expect(receiptPrice.element.closest('td')?.textContent).toContain('暂未定价')
    expect(receiptPrice.element.closest('td')?.textContent).toContain('建议免费')
    await findButton(wrapper, '确认入库').trigger('click')
    expect(deliveryApiMock.warehouseReceive).not.toHaveBeenCalled()
    expect(wrapper.get('[data-testid="receipt-save-feedback"]').text()).toContain('单价为 0，请选择')
    await wrapper.get(zeroPriceChoice).setValue('FREE')
    await receiptPrice.setValue('')
    expect(wrapper.find(zeroPriceChoice).exists()).toBe(false)
    await receiptPrice.setValue('0')
    expect(wrapper.get<HTMLSelectElement>(zeroPriceChoice).element.value).toBe('')
    await receiptPrice.setValue('2.567891')
    expect(wrapper.find(zeroPriceChoice).exists()).toBe(false)

    await wrapper.get('button[aria-label="关闭收料录入"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('[role="dialog"]').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('收料反馈明细')
    await findButton(wrapper, '登记所选订单收料').trigger('click')
    await flushPromises()
    expect(wrapper.get<HTMLInputElement>('input[aria-label="人工送货单号"]').element.value).toBe('DN-MANUAL-260811-001')
    expect(wrapper.get<HTMLInputElement>('input[aria-label="仓库及仓位"]').element.value).toBe('A-01')
    await findButton(wrapper, '确认入库').trigger('click')
    await flushPromises()

    expect(deliveryApiMock.warehouseReceive).toHaveBeenCalledWith(expect.objectContaining({
      factory_id: 'huaxing',
      delivery_note_no: 'DN-MANUAL-260811-001',

      formal_lines: [expect.objectContaining({
        order_line_id: 'CTL-MANUAL-001',
        delivered_quantity: 3600,
        received_quantity: 3600,
        location_allocations: [{ location_id: 'LOC-A', quantity: 3600 }],
        unit_price: 2.567891,
        currency: 'HKD',
        unit: '个',
      })],
    }))
    expect(wrapper.find('[data-testid="receipt-entry-body"]').exists()).toBe(false)
    expect(openOrder.lines[0]?.unit_price).toBe('3.46')
    expect(wrapper.getComponent(CartonActionNotice).props('tone')).toBe('success')
    expect(wrapper.getComponent(CartonActionNotice).props('message')).toContain('入库成功')
    expect(cartonApiMock.confirmReceipt).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('全部明细已收齐并自动完成')
  })

  it('reports posted receipt success separately from a failed ledger refresh', async () => {
    mockReceiptWorkspace([orderFixture('CT-REFRESH', businessDateOffset(3), 'PENDING_SUPPLIER')])
    deliveryApiMock.warehouseReceive.mockResolvedValue({ delivery_id: 'CUD-TEST', receipts: [{
      id: 'CTR-REFRESH', receipt_no: 'RC-REFRESH', status: 'POSTED', revision: 2, lines: [],
    }] })
    const wrapper = mountView('receipts'); await flushPromises()
    await wrapper.get('button[aria-label="登记 CT-REFRESH 收料"]').trigger('click'); await flushPromises()
    await fillAllManualReceiptPapers(wrapper)
    await wrapper.get('input[aria-label="人工送货单号"]').setValue('DN-REFRESH')
    await wrapper.get('input[aria-label="仓库及仓位"]').setValue('A-01')
    await wrapper.get('input[aria-label="MANUAL-LINE-CT-REFRESH 单价"]').setValue('0')
    await wrapper.get('select[aria-label="MANUAL-LINE-CT-REFRESH 零价处理"]').setValue('PENDING')
    cartonApiMock.listOrders.mockRejectedValueOnce(new Error('台账暂不可用'))
    await findButton(wrapper, '确认入库').trigger('click'); await flushPromises()
    expect(wrapper.find('[data-testid="receipt-entry-body"]').exists()).toBe(false)
    const feedback = wrapper.getComponent(CartonActionNotice)
    expect(feedback.props('tone')).toBe('warning')
    expect(feedback.props('message')).toContain('入库成功')
    expect(feedback.props('message')).toContain('台账刷新失败：')
    expect(feedback.props('message')).toContain('台账暂不可用')
    expect(deliveryApiMock.warehouseReceive).toHaveBeenCalledTimes(1)
    expect(deliveryApiMock.warehouseReceive.mock.calls[0]![0].formal_lines[0]).toMatchObject({ unit_price: 0, zero_price_kind: 'PENDING' })
    wrapper.unmount()
  })

  it('explains a fully reserved receipt and opens history filtered to its pending records', async () => {
    const order = orderFixture('CT-RESERVED', businessDateOffset(3), 'PARTIALLY_RECEIVED')
    const paper = { ...order.lines[0]!, received_quantity: '26', remaining_quantity: '74', pending_received_quantity: '74' }
    mockReceiptWorkspace([{ ...order, lines: [paper] }])
    routerReplaceMock.mockImplementation(async (target: { query: Record<string, string> }) => { Object.assign(routeState.query, target.query) })
    const summary = { id: 'PENDING-ENTRY', receipt_no: 'RC-RESERVED', delivery_note_no: 'DN-RESERVED', status: 'PENDING_CONFIRMATION' }
    cartonApiMock.receiptHistory.mockResolvedValue({ items: [summary], total: 1 })
    cartonApiMock.receiptDetail.mockResolvedValue({ ...summary, lines: [
      { id: 'RESERVED-PAPER', order_line_id: paper.id, packaging_type: '外箱', effective_quantity: '74', unit: '个' },
      { id: 'UNRELATED-PAPER', order_line_id: 'OTHER-ORDER', packaging_type: '内箱', effective_quantity: '100', unit: '个' },
    ] })
    const wrapper = mountView('receipts'); await flushPromises()
    expect(wrapper.text()).toContain('待确认已占满')
    expect(cartonApiMock.receiptHistory).not.toHaveBeenCalled()
    await wrapper.get('button[aria-label="登记 CT-RESERVED 收料"]').trigger('click'); await flushPromises()
    const dialog = wrapper.get('[role="dialog"]')
    expect(dialog.text()).toContain('当前所选订单的剩余待收数量已全部被待确认收料单占用')
    expect(dialog.text()).toContain('送货单 DN-RESERVED')
    expect(dialog.text()).toContain('收料单 RC-RESERVED')
    expect(dialog.text()).toContain('外箱 74 个')
    expect(dialog.text()).not.toContain('内箱 100 个')
    expect(dialog.find('[data-testid="receipt-review-table"]').exists()).toBe(false)
    expect(dialog.findAll('button').map(button => button.text())).not.toContain('确认入库')
    await findButton(wrapper, '前往收料历史处理').trigger('click'); await flushPromises()
    expect(wrapper.find('[role="dialog"]').exists()).toBe(false)
    expect(routeState.query).toMatchObject({ receipt_page: 'history' })
    expect(wrapper.get<HTMLSelectElement>('[aria-label="收料历史状态"]').element.value).toBe('PENDING_CONFIRMATION')
    expect(cartonApiMock.receiptHistory).toHaveBeenLastCalledWith('huaxing', expect.objectContaining({
      search: order.order_no, status_filter: 'PENDING_CONFIRMATION', limit: 25,
    }))
    expect(deliveryApiMock.warehouseReceive).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('leaves partially reserved orders eligible for manual receiving', async () => {
    const order = orderFixture('CT-PARTLY-RESERVED', businessDateOffset(3), 'PENDING_SUPPLIER')
    const paper = { ...order.lines[0]!, pending_received_quantity: '74' }
    mockReceiptWorkspace([{ ...order, lines: [paper] }])
    const wrapper = mountView('receipts'); await flushPromises()
    expect(wrapper.text()).not.toContain('待确认已占满')
    await wrapper.get('button[aria-label="登记 CT-PARTLY-RESERVED 收料"]').trigger('click'); await flushPromises()
    expect(wrapper.get('[data-testid="receipt-review-table"]').text()).toContain('CT-PARTLY-RESERVED')
    expect(wrapper.get('[role="dialog"]').findAll('button').map(button => button.text())).toContain('确认入库')
    expect(cartonApiMock.receiptHistory).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it.each(['row', 'selected'] as const)('starts the remaining receipt batch from %s after direct posting', async (entry) => {
    const orders = ['CT-BATCH-A', 'CT-BATCH-B'].map((number) => orderFixture(number, businessDateOffset(3), 'PENDING_SUPPLIER'))
    mockReceiptWorkspace(orders)
    deliveryApiMock.warehouseReceive.mockResolvedValue({ delivery_id: 'CUD-TEST', receipts: [{
      id: 'CTR-BATCH-FIRST', receipt_no: 'RC-BATCH-FIRST', status: 'PENDING_CONFIRMATION', revision: 1, lines: [],
    }] })
    deliveryApiMock.warehouseReceive.mockImplementation(async () => {
      cartonApiMock.listOrders.mockResolvedValue(orders.map((order) => ({
        ...order, status: 'PARTIALLY_RECEIVED', revision: 2,
        lines: order.lines.map((line) => ({ ...line, received_quantity: '70', remaining_quantity: '30' })),
      })))
      return { delivery_id: 'CUD-TEST', receipts: [{ id: 'CTR-BATCH-FIRST', receipt_no: 'RC-BATCH-FIRST', status: 'POSTED', revision: 2, lines: [] }] }
    })
    const wrapper = mountView('receipts')
    await flushPromises()
    const selected = entry === 'row' ? orders.slice(0, 1) : orders
    const open = async () => {
      if (entry === 'row') await wrapper.get('button[aria-label="登记 CT-BATCH-A 收料"]').trigger('click')
      else await findButton(wrapper, '登记所选订单收料').trigger('click')
      await flushPromises()
      await fillAllManualReceiptPapers(wrapper)
    }
    if (entry === 'selected') {
      await wrapper.get('input[aria-label="全选待收订单"]').setValue(true)
    }
    await open()
    await wrapper.get('input[aria-label="人工送货单号"]').setValue('DN-FIRST')
    for (const picker of wrapper.findAll('input[aria-label="仓库及仓位"]')) await picker.setValue('A-01')
    for (const order of selected) {
      await wrapper.get(`input[aria-label="MANUAL-LINE-${order.order_no} 送货数量"]`).setValue('70')
      await wrapper.get(`input[aria-label="MANUAL-LINE-${order.order_no} 单价"]`).setValue('2.5')
    }
    await findButton(wrapper, '确认入库').trigger('click')
    await flushPromises()
    expect(deliveryApiMock.warehouseReceive).toHaveBeenCalledTimes(1)
    expect(cartonApiMock.confirmReceipt).not.toHaveBeenCalled()
    expect(wrapper.find('[data-testid="receipt-entry-body"]').exists()).toBe(false)
    await open()
    expect(wrapper.get<HTMLInputElement>('input[aria-label="人工送货单号"]').element.value).toBe('')
    expect(wrapper.get('[role="dialog"]').text()).not.toContain('RC-BATCH-FIRST')
    expect(wrapper.get('[role="dialog"]').text()).toContain(`已选订单 ${selected.length} 张`)
    for (const order of selected) {
      const quantity = wrapper.get<HTMLInputElement>(`input[aria-label="MANUAL-LINE-${order.order_no} 送货数量"]`)
      expect(quantity.element.value).toBe('30')
      expect(quantity.attributes('disabled')).toBeUndefined()
      expect(wrapper.get<HTMLInputElement>(`input[aria-label="MANUAL-LINE-${order.order_no} 送货数量"]`).element.value).toBe('30')
    }
    await wrapper.get('input[aria-label="人工送货单号"]').setValue('DN-SECOND')
    for (const picker of wrapper.findAll('input[aria-label="仓库及仓位"]')) await picker.setValue('A-01')
    await findButton(wrapper, '确认入库').trigger('click')
    await flushPromises()
    expect(deliveryApiMock.warehouseReceive).toHaveBeenLastCalledWith(expect.objectContaining({
      delivery_note_no: 'DN-SECOND',
      formal_lines: selected.map((order) => expect.objectContaining({ order_line_id: `LINE-${order.order_no}`, received_quantity: 30, delivered_quantity: 30 })),
    }))
    wrapper.unmount()
  })

  it('sorts pending receipts by planned due date while preserving selection', async () => {
    mockReceiptWorkspace([
      { ...orderFixture('CT-LATER', businessDateOffset(8), 'PENDING_SUPPLIER'), customer_due_date: businessDateOffset(1) },
      orderFixture('CT-OVERDUE', businessDateOffset(-2), 'PENDING_SUPPLIER'),
      orderFixture('CT-SOON', businessDateOffset(2), 'PARTIALLY_RECEIVED'),
    ])
    const wrapper = mountView('receipts')
    await flushPromises()
    const orderNos = () => wrapper.findAll('[data-receipt-order]').map((row) => row.attributes('data-receipt-order'))
    expect(orderNos()).toEqual(['CT-OVERDUE', 'CT-SOON', 'CT-LATER'])
    await wrapper.get('input[aria-label="选择 CT-SOON 待收订单"]').setValue(true)
    await wrapper.get('select[aria-label="待收订单排序"]').setValue('DUE_DESC')
    expect(orderNos()).toEqual(['CT-LATER', 'CT-SOON', 'CT-OVERDUE'])
    expect(wrapper.get<HTMLInputElement>('input[aria-label="选择 CT-SOON 待收订单"]').element.checked).toBe(true)
    await wrapper.get('select[aria-label="待收订单排序"]').setValue('DEFAULT')
    expect(orderNos()).toEqual(['CT-LATER', 'CT-OVERDUE', 'CT-SOON'])
    expect(cartonApiMock.createReceipt).not.toHaveBeenCalled()
  })

  it('combines pending order quantities and keeps the receipt form totals separate by unit', async () => {
    const order = orderFixture('CT-PENDING-UNITS', businessDateOffset(3), 'PARTIALLY_RECEIVED')
    order.lines.push({ ...order.lines[0]!, id: 'UNITS-CARD', line_no: 2, packaging_type: '滑板纸',
      unit: '张', required_quantity: '60', received_quantity: '10', remaining_quantity: '50' })
    mockReceiptWorkspace([order])
    const wrapper = mountView('receipts'); await flushPromises()
    const papers = wrapper.get('[aria-label="CT-PENDING-UNITS 纸品明细"]')
    expect(papers.text()).toContain('纸品合计 160 件')
    expect(papers.text()).toContain('滑板纸 60张')
    const progress = wrapper.get('[aria-label="CT-PENDING-UNITS 到货进度"]')
    expect(progress.findAll('[role="progressbar"]')).toHaveLength(1)
    expect(progress.get('[role="progressbar"]').attributes('aria-valuenow')).toBe('6')
    expect(progress.text()).toContain('10/160 件')
    expect(progress.text()).toContain('待 150 件')
    await wrapper.get('input[aria-label="全选待收订单"]').setValue(true)
    await findButton(wrapper, '登记所选订单收料').trigger('click'); await flushPromises()
    await wrapper.get('[aria-label="MANUAL-LINE-CT-PENDING-UNITS 送货数量"]').setValue('5')
    await wrapper.get('[aria-label="MANUAL-UNITS-CARD 送货数量"]').setValue('8')
    expect(wrapper.get('.receipt-review-totals').text()).toContain('5 个 · 8 张')
    wrapper.unmount()
  })

  it('filters pending order cards and opens all selected orders in the receipt dialog', async () => {
    mockReceiptWorkspace([
      orderFixture('CT-ALPHA', businessDateOffset(3), 'PENDING_SUPPLIER'),
      { ...orderFixture('CT-BETA', businessDateOffset(4), 'PARTIALLY_RECEIVED'), customer_code: 'BETA', customer_name: 'Beta' },
      orderFixture('CT-UNSUBMITTED', businessDateOffset(3)),
    ])
    const wrapper = mountView('receipts')
    await flushPromises()
    expect(wrapper.findAll('[data-receipt-order]')).toHaveLength(2)
    await wrapper.get('select[aria-label="待收订单客户筛选"]').setValue('Beta')
    expect(wrapper.find('select[aria-label="客户筛选"]').exists()).toBe(false)
    expect(wrapper.get('[data-receipt-order]').attributes('data-receipt-order')).toBe('CT-BETA')
    await wrapper.get('button[aria-label="选择计划交期范围"]').trigger('click')
    await flushPromises()
    await clickCalendarDate(wrapper, businessDateOffset(0))
    expect(wrapper.text()).toContain('请选择结束日期')
    expect(wrapper.findAll('[data-receipt-order]')).toHaveLength(1)
    await clickCalendarDate(wrapper, businessDateOffset(3))
    expect(wrapper.find('[data-testid="date-range-calendar"]').exists()).toBe(false)
    expect(wrapper.findAll('[data-receipt-order]')).toHaveLength(0)
    await findButton(wrapper, '清空筛选').trigger('click')
    await wrapper.get('button[aria-label="选择计划交期范围"]').trigger('click')
    await flushPromises()
    await clickCalendarDate(wrapper, businessDateOffset(3))
    await clickCalendarDate(wrapper, businessDateOffset(3))
    expect(wrapper.find('[data-testid="date-range-calendar"]').exists()).toBe(false)
    expect(wrapper.findAll('[data-receipt-order]')).toHaveLength(1)
    expect(wrapper.get('[data-receipt-order]').attributes('data-receipt-order')).toBe('CT-ALPHA')
    await wrapper.get('input[aria-label="全选待收订单"]').setValue(true)
    await findButton(wrapper, '登记所选订单收料').trigger('click')
    await flushPromises()
    expect(wrapper.get('[role="dialog"]').text()).toContain('CT-ALPHA')
    expect(wrapper.get('[role="dialog"]').text()).not.toContain('CT-BETA')
    await wrapper.get('button[aria-label="关闭收料录入"]').trigger('click')
    await flushPromises()
    await wrapper.get('button[aria-label="选择计划交期范围"]').trigger('click')
    await flushPromises()
    await clickCalendarDate(wrapper, businessDateOffset(4))
    expect(wrapper.findAll('[data-receipt-order]')).toHaveLength(1)
    await clickCalendarDate(wrapper, businessDateOffset(3))
    expect(wrapper.find('[data-testid="date-range-calendar"]').exists()).toBe(false)
    expect(wrapper.findAll('[data-receipt-order]')).toHaveLength(2)
    await findButton(wrapper, '清空筛选').trigger('click')
    expect(wrapper.findAll('[data-receipt-order]')).toHaveLength(2)
    await wrapper.get('input[aria-label="全选待收订单"]').setValue(true)
    expect(wrapper.find('[role="dialog"]').exists()).toBe(false)
    await wrapper.get('input[placeholder="搜索合同 / PO / 货号 / 单据..."]').setValue('ITEM-CT-ALPHA')
    expect(wrapper.findAll('[data-receipt-order]')).toHaveLength(1)
    expect(wrapper.get('[data-receipt-order]').attributes('data-receipt-order')).toBe('CT-ALPHA')
    await findButton(wrapper, '登记所选订单收料').trigger('click')
    await flushPromises()
    expect(wrapper.get('[role="dialog"]').text()).toContain('CT-ALPHA')
    expect(wrapper.get('[role="dialog"]').text()).toContain('CT-BETA')
    expect(cartonApiMock.createReceipt).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('uses Chinese audit action labels for both filter choices and log rows', async () => {
    const actions = {
      NEW_ORDER_IMPORTED: '导入新订单', WAREHOUSE_BATCH_RECEIVED: '按送货单批量收料',
      SUPPLIER_RUSH_ACKNOWLEDGED: '供应商确认收到催货',
    }
    const items = Object.keys(actions).map((event_type, index) => ({
      id: `event-${index}`, factory_id: 'huaxing', sequence: index + 1, event_type,
      entity_type: 'carton_order', entity_id: 'CT-001', detail: {}, detail_loaded: false,
      actor_user_id: 'keeper', actor_name: '仓管员', created_at: '2026-10-01T09:00:00+08:00',
    }))
    cartonApiMock.listAuditEventsPage.mockResolvedValue({ items, total: 3, event_types: actions, actors: [] })
    const wrapper = mountView('audit')
    await flushPromises()
    const choices = wrapper.get('select[aria-label="操作日志操作"]')
    for (const [code, label] of Object.entries(actions)) {
      expect(choices.get(`option[value="${code}"]`).text()).toBe(label)
      expect(wrapper.get('tbody').text()).toContain(label)
      expect(wrapper.get('tbody').text()).not.toContain(code)
    }
    wrapper.unmount()
  })

  it('separates realtime inventory operations from period-end reconciliation', () => {
    const inventoryWrapper = mountView('inventory')
    expect(inventoryWrapper.find('[role="dialog"]').exists()).toBe(false)
    expect(inventoryWrapper.find('input[aria-label="库存作业数量"]').exists()).toBe(false)
    expect(inventoryWrapper.find('a[download="纸箱历史库存导入模板.xlsx"]').exists()).toBe(false)
    expect(inventoryWrapper.text()).toContain('实时库存结存台账')
    expect(inventoryWrapper.text()).not.toContain('逐笔交易流水')
    expect(inventoryWrapper.get('[aria-label="库存管理子页面"]').text()).toContain('库存流水')
    expect(inventoryWrapper.text()).toContain('纸品类型')
    expect(inventoryWrapper.text()).toContain('纸质')

    const closingWrapper = mountView('closing')
    expect(closingWrapper.text()).toContain('期间库存月结核对页')
    expect(closingWrapper.text()).toContain('客户月结汇总快照')
    expect(closingWrapper.text()).toContain('当月可以核对确认并继续收发货')
    expect(closingWrapper.text()).not.toContain('逐笔交易流水')
  })

  it('filters realtime inventory balances using header search and the selection toolbar', async () => {
    mockReceiptWorkspace([])
    cartonApiMock.listInventoryBalances.mockResolvedValue(inventoryMovements.map(row => ({
      customer_name: row.customer, contract_no: row.poNumber, item_no: row.itemNo,
      packaging_type: row.packagingType, paper_quality: row.paperQuality, specification: row.specification,
      unit: '个', balance: String(row.balance), latest_location: row.location, latest_movement_id: row.id,
      latest_document_no: row.documentNo, latest_movement_at: row.date,
      latest_inbound_at: row.movementType === '入库' ? row.date : null,
    })))
    const wrapper = mountView('inventory')
    await flushPromises()
    const balanceTable = wrapper.findAll('table').find((table) => table.classes().includes('inventory-balance-table'))
    if (!balanceTable) throw new Error('Inventory balance table not found')

    expect(balanceTable.findAll('tbody tr')).toHaveLength(4)
    expect(balanceTable.html()).toContain('OUT-260805-008')

    await wrapper.get('input[placeholder="搜索合同 / PO / 货号 / 单据..."]').setValue('OUT-260805-008')
    expect(balanceTable.findAll('tbody tr')).toHaveLength(1)
    expect(balanceTable.text()).toContain('SC700140444')

    await wrapper.get('input[placeholder="搜索合同 / PO / 货号 / 单据..."]').setValue('')
    await wrapper.get('input[placeholder="搜索合同 / PO / 货号 / 单据..."]').setValue('300g 白卡')
    expect(balanceTable.findAll('tbody tr')).toHaveLength(1)
    expect(balanceTable.text()).toContain('203302038')
    expect(wrapper.find('input[aria-label="结存台账单号筛选"]').exists()).toBe(false)
    expect(wrapper.find('input[aria-label="结存台账物料筛选"]').exists()).toBe(false)
    await wrapper.get('button[aria-label="清空筛选"]').trigger('click')
    expect(wrapper.get<HTMLInputElement>('input[placeholder="搜索合同 / PO / 货号 / 单据..."]').element.value).toBe('')
    expect(balanceTable.findAll('tbody tr')).toHaveLength(4)

    await wrapper.get('input[placeholder="搜索合同 / PO / 货号 / 单据..."]').setValue('')
    await wrapper.get('button[aria-label="结存台账最近入库日期范围"]').trigger('click')
    await flushPromises()
    await clickCalendarDate(wrapper, '2026-08-05')
    await clickCalendarDate(wrapper, '2026-08-05')
    expect(balanceTable.findAll('tbody tr')).toHaveLength(1)
    expect(balanceTable.text()).toContain('SC700142616')

    await wrapper.get('button[aria-label="清空筛选"]').trigger('click')
    expect(balanceTable.findAll('tbody tr')).toHaveLength(4)
  })

  it('filters inventory by genuine order types together with customer, paper and unit, then clears the type', async () => {
    mockReceiptWorkspace([])
    cartonApiMock.listInventoryBalances.mockResolvedValue([
      { id: 'REG', types: ['PURCHASE'], customer: 'Dickie', paper: '外箱', quantity: '10' },
      { id: 'SAMPLE', types: ['SAMPLE'], customer: 'Dickie', paper: '外箱', quantity: '20' },
      { id: 'MISC', types: ['WORKSHOP_MISC'], customer: 'BUZZ', paper: '卡纸', quantity: '30' },
      { id: 'MIX', types: ['SAMPLE', 'WORKSHOP_MISC'], customer: 'Dickie', paper: '外箱', quantity: '40' },
    ].map(({ id, types, customer, paper, quantity }) => ({
      position_key: id, business_kinds: types, factory_id: 'huaxing', customer_code: customer,
      customer_name: customer, contract_no: '', item_no: id, order_line_id: null, packaging_type: paper,
      paper_quality: 'A33', specification: '30 × 20 × 15 cm', unit: '个', balance: quantity,
      latest_location: 'A-01', latest_movement_id: `MV-${id}`, latest_document_no: `DN-${id}`,
      latest_movement_at: '2026-10-01T10:00:00+08:00', latest_inbound_at: '2026-10-01T10:00:00+08:00',
    })))
    const wrapper = mountView('inventory'); await flushPromises()
    const visible = () => wrapper.findAll('[data-inventory-balance]').map(row => row.attributes('data-inventory-balance'))
    await wrapper.get('[aria-label="库存订单类型筛选"]').setValue('SAMPLE')
    expect(visible()).toEqual(['SAMPLE', 'MIX'])
    expect(wrapper.get('[aria-label="实时库存数量合计"]').text()).toContain('60 个')
    await wrapper.get('[aria-label="库存台账客户筛选"]').setValue('BUZZ')
    expect(visible()).toEqual([])
    await wrapper.get('[aria-label="清空筛选"]').trigger('click')
    expect(visible()).toHaveLength(4)
    expect(wrapper.get<HTMLSelectElement>('[aria-label="库存订单类型筛选"]').element.value).toBe('ALL')
    await wrapper.get('[aria-label="库存订单类型筛选"]').setValue('WORKSHOP_MISC')
    await wrapper.get('[aria-label="库存纸品类型"]').setValue('外箱')
    expect(visible()).toEqual(['MIX'])
    expect(wrapper.text()).toContain('类型筛选保留整项结存')
    wrapper.unmount()
  })

  it('keeps mixed inventory units separate on the ledger and dashboard and follows visible filters', async () => {
    mockReceiptWorkspace([])
    cartonApiMock.listInventoryBalances.mockResolvedValue([
      { contract: 'MIX-A', quantity: '100.0001', unit: '个' },
      { contract: 'MIX-B', quantity: '164.9999', unit: '个' },
      { contract: 'MIX-C', quantity: '90', unit: '张' },
      { contract: 'ZERO', quantity: '0', unit: '套' },
    ].map(({ contract, quantity, unit }) => ({
      factory_id: 'huaxing', customer_code: 'DICKIE', customer_name: 'Dickie',
      contract_no: contract, item_no: contract, order_line_id: null,
      packaging_type: unit === '张' ? '卡纸' : '外箱', paper_quality: 'A33',
      specification: '30 × 20 × 15 cm', unit, balance: quantity,
      latest_location: 'A-01', latest_movement_id: `MV-${contract}`,
      latest_document_no: `DOC-${contract}`, latest_movement_at: '2026-09-01T10:00:00+08:00',
      latest_inbound_at: '2026-09-01T10:00:00+08:00',
    })))
    const wrapper = mountView('inventory')
    await flushPromises()
    expect(wrapper.get('[aria-label="实时库存数量合计"]').text()).toBe('当前结存 265 个 · 90 张 · 显示 3 / 4 条')
    await wrapper.get('input[placeholder="搜索合同 / PO / 货号 / 单据..."]').setValue('MIX-A')
    expect(wrapper.get('[aria-label="实时库存数量合计"]').text()).toBe('当前结存 100.0001 个 · 显示 1 / 4 条')
    routeState.query.tab = 'dashboard'
    await flushPromises()
    expect(wrapper.get('[aria-label="看板库存数量合计"]').text()).toBe('100.0001 个')
    await wrapper.get('input[placeholder="搜索合同 / PO / 货号 / 单据..."]').setValue('')
    await new Promise(resolve => setTimeout(resolve, 230)); await flushPromises()
    expect(wrapper.get('[aria-label="看板库存数量合计"]').text()).toBe('265 个 · 90 张')
    await wrapper.get('input[placeholder="搜索合同 / PO / 货号 / 单据..."]').setValue('NO-MATCH')
    await new Promise(resolve => setTimeout(resolve, 230)); await flushPromises()
    expect(wrapper.get('[aria-label="看板库存数量合计"]').text()).toBe('暂无库存')
    wrapper.unmount()
  })

  it('counts month-end records rather than customers across months and currencies', async () => {
    mockReceiptWorkspace([])
    cartonApiMock.listClosings.mockResolvedValue([
      { id: 'MONTH-9', period: '2026-09', status: 'LOCKED', currency: 'CNY' },
      { id: 'MONTH-10', period: '2026-10', status: 'DRAFT', currency: 'CNY' },
      { id: 'MONTH-10-HKD', period: '2026-10', status: 'DRAFT', currency: 'HKD' },
    ].map(row => ({ ...row, factory_id: 'huaxing', customer_code: 'DICKIE', customer_name: 'Dickie',
      revision: 1, opening_quantity: '0', inbound_quantity: '1', outbound_quantity: '0',
      adjustment_quantity: '0', ending_quantity: '1', ending_amount: '1', pricing_issues: [],
    })))
    const wrapper = mountView('closing')
    await flushPromises()
    expect(wrapper.get('[aria-label="库存月结记录统计"]').text()).toContain('月结记录3 份')
    expect(wrapper.get('[aria-label="库存月结待处理统计"]').text()).toContain('待处理记录2 份')
    await wrapper.get('[aria-label="月结查询月份"]').setValue('2026-09')
    expect(wrapper.get('[aria-label="库存月结记录统计"]').text()).toContain('月结记录1 份')
    expect(wrapper.get('[aria-label="库存月结待处理统计"]').text()).toContain('待处理记录0 份')
    wrapper.unmount()
  })

  it('filters balances by inbound time even after later movements and excludes unknown inbound dates', async () => {
    cartonApiMock.listCustomers.mockResolvedValue([])
    cartonApiMock.listOrders.mockResolvedValue([])
    cartonApiMock.listMovements.mockResolvedValue([])
    cartonApiMock.listClosings.mockResolvedValue([])
    cartonApiMock.listExceptions.mockResolvedValue([])
    cartonApiMock.listInventoryBalances.mockResolvedValue([
      { contract: 'IN-RANGE', inbound: '2026-08-05T10:00:00+08:00' },
      { contract: 'OUTSIDE-RANGE', inbound: '2026-08-04T10:00:00+08:00' },
      { contract: 'NO-INBOUND', inbound: null },
    ].map(({ contract, inbound }) => ({
      factory_id: 'huaxing', customer_code: '360', customer_name: '360',
      contract_no: contract, item_no: 'ITEM-1', order_line_id: null,
      packaging_type: '外箱', paper_quality: 'A33', specification: '1 × 1 × 1', unit: '个',
      balance: '10', latest_location: 'A-01', latest_movement_id: `MV-${contract}`,
      latest_document_no: `OUT-${contract}`, latest_movement_at: '2026-08-10T12:00:00+08:00',
      latest_inbound_at: inbound,
    })))
    const wrapper = mountView('inventory')
    await flushPromises()
    const table = wrapper.findAll('table').find((candidate) => candidate.classes().includes('inventory-balance-table'))!
    expect(table.findAll('tbody tr')).toHaveLength(3)
    expect(wrapper.text()).toContain('最近入库日期')
    expect(wrapper.text()).not.toContain('最近变动日期')
    await wrapper.get('button[aria-label="结存台账最近入库日期范围"]').trigger('click')
    await flushPromises()
    await clickCalendarDate(wrapper, '2026-08-05')
    await clickCalendarDate(wrapper, '2026-08-05')
    expect(table.findAll('tbody tr')).toHaveLength(1)
    expect(table.text()).toContain('IN-RANGE')
    expect(table.text()).not.toContain('OUTSIDE-RANGE')
    expect(table.text()).not.toContain('NO-INBOUND')
    expect(table.html()).toContain('2026-08-10 12:00')
    await wrapper.get('button[aria-label="清空筛选"]').trigger('click')
    expect(table.findAll('tbody tr')).toHaveLength(3)
  })

  it('shows a unified operation log and filters it by time, operator, and action', async () => {
    const events = [
      { sequence: 4, id: 'CAE-4', factory_id: 'huaxing', event_type: 'ORDER_UPDATED', entity_type: 'carton_order', entity_id: 'CTO-4', detail: { order_no: 'CT-004', reason: '修改交期' }, actor_user_id: 'keeper', actor_name: '仓管员', created_at: '2026-08-05T10:00:00+08:00' },
      { sequence: 3, id: 'CAE-3', factory_id: 'huaxing', event_type: 'ORDER_SUBMITTED_SUPPLIER', entity_type: 'carton_order', entity_id: 'CTO-3', detail: { order_no: 'CT-003', status: 'PENDING_SUPPLIER' }, actor_user_id: 'manager', actor_name: '纸箱主管', created_at: '2026-08-04T09:00:00+08:00' },
      { sequence: 2, id: 'CAE-2', factory_id: 'huaxing', event_type: 'ORDER_APPENDED', entity_type: 'carton_order', entity_id: 'CTO-2', detail: { order_no: 'CT-002', additional_quantity: 600 }, actor_user_id: 'keeper', actor_name: '仓管员', created_at: '2026-08-03T08:00:00+08:00' },
      { sequence: 1, id: 'CAE-1', factory_id: 'huaxing', event_type: 'ORDER_RETURNED', entity_type: 'carton_order', entity_id: 'CTO-1', detail: { order_no: 'CT-001', reason: '客户退单' }, actor_user_id: 'manager', actor_name: '纸箱主管', created_at: '2026-08-02T07:00:00+08:00' },
    ]
    cartonApiMock.listCustomers.mockResolvedValue([])
    cartonApiMock.listOrders.mockResolvedValue([])
    cartonApiMock.listMovements.mockResolvedValue([])
    cartonApiMock.listInventoryBalances.mockResolvedValue([])
    cartonApiMock.listClosings.mockResolvedValue([])
    cartonApiMock.listExceptions.mockResolvedValue([])
    cartonApiMock.listAuditEvents.mockResolvedValue(events)
    cartonApiMock.auditDetail.mockImplementation(async (_factory: string, id: string) => events.find(row => row.id === id))
    cartonApiMock.listAuditEventsPage.mockImplementation(async (_factory: string, filters: Record<string, string | number>) => {
      const items = events.filter(row => (!filters.event_type || row.event_type === filters.event_type) && (!filters.actor_user_id || row.actor_user_id === filters.actor_user_id) && (!filters.date_from || row.created_at.slice(0, 10) >= String(filters.date_from)))
      return { items, total: items.length, limit: 50, offset: 0, event_types: Object.fromEntries(events.map(row => [row.event_type, row.event_type])), actors: [{ id: 'keeper', name: '仓管员' }, { id: 'manager', name: '纸箱主管' }] }
    })

    const wrapper = mountView('audit')
    await flushPromises()
    const logTable = wrapper.findAll('table').find((table) => table.text().includes('变更内容'))
    if (!logTable) throw new Error('Unified operation log table not found')

    expect(logTable.findAll('thead th').map((cell) => cell.text())).toEqual(['时间', '操作人', '操作', '业务对象', '变更内容'])
    expect(logTable.findAll('tbody tr')).toHaveLength(4)
    expect(logTable.text()).toContain('CT-004')
    expect(logTable.text()).toContain('发送供应商')
    expect(logTable.text()).toContain('追加订单')
    expect(logTable.text()).toContain('订单退单')

    await wrapper.get('select[aria-label="操作日志操作人"]').setValue('keeper')
    await vi.waitFor(() => expect(cartonApiMock.listAuditEventsPage).toHaveBeenLastCalledWith('huaxing', expect.objectContaining({ actor_user_id: 'keeper', offset: 0 }))); await flushPromises()
    expect(logTable.findAll('tbody tr')).toHaveLength(2)
    expect(logTable.text()).not.toContain('纸箱主管')

    await wrapper.get('select[aria-label="操作日志操作"]').setValue('ORDER_UPDATED')
    await vi.waitFor(() => expect(cartonApiMock.listAuditEventsPage).toHaveBeenLastCalledWith('huaxing', expect.objectContaining({ event_type: 'ORDER_UPDATED' }))); await flushPromises()
    expect(logTable.findAll('tbody tr')).toHaveLength(1)
    const detail = logTable.get('details'); (detail.element as HTMLDetailsElement).open = true
    await detail.trigger('toggle'); await flushPromises()
    expect(logTable.text()).toContain('修改交期')

    await wrapper.get('button[aria-label="清空筛选"]').trigger('click')
    await wrapper.get('input[aria-label="操作日志开始日期"]').setValue('2026-08-04')
    await vi.waitFor(() => expect(cartonApiMock.listAuditEventsPage).toHaveBeenLastCalledWith('huaxing', expect.objectContaining({ date_from: '2026-08-04' }))); await flushPromises()
    expect(logTable.findAll('tbody tr')).toHaveLength(2)

    await wrapper.get('button[aria-label="清空筛选"]').trigger('click')
    await vi.waitFor(() => expect(cartonApiMock.listAuditEventsPage).toHaveBeenLastCalledWith('huaxing', expect.objectContaining({ actor_user_id: '', event_type: '', date_from: '' }))); await flushPromises()
    expect(logTable.findAll('tbody tr')).toHaveLength(4)

    const sort = wrapper.get<HTMLSelectElement>('[aria-label="操作日志排序"]')
    await sort.setValue('ASC')
    const clear = wrapper.get('button[aria-label="清空筛选"]')
    expect(clear.attributes('disabled')).toBeUndefined()
    await clear.trigger('click')
    expect(sort.element.value).toBe('DESC')
    await vi.waitFor(() => expect(cartonApiMock.listAuditEventsPage).toHaveBeenLastCalledWith('huaxing', expect.objectContaining({ sort: 'DESC', offset: 0 })))
  })

  it('exposes opening-stock template and import in its own subpage without writing on entry', async () => {
    mockReceiptWorkspace([])
    const wrapper = mountView('inventory')
    await flushPromises()
    expect(findButton(wrapper, '库存盘点').exists()).toBe(true)
    expect(wrapper.findAll('button').some(button => button.text() === '仓位维护')).toBe(false)
    expect(wrapper.find('[aria-label="库存更多操作"]').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('库存数量调整')
    expect(wrapper.text()).not.toContain('期初库存管理')
    expect(wrapper.find('input[aria-label="选择历史库存文件"]').exists()).toBe(false)
    await findButton(wrapper, '期初库存').trigger('click')
    expect(wrapper.text()).toContain('期初库存管理')
    expect(wrapper.get('a[download="纸箱期初库存导入模板.xlsx"]').text()).toContain('下载期初库存模板')
    expect(wrapper.find('input[aria-label="选择历史库存文件"]').exists()).toBe(true)
    expect(findButton(wrapper, '导入期初库存').attributes('disabled')).toBeUndefined()
    expect(wrapper.text()).toContain('可以先选择文件')
    expect(wrapper.text()).toContain('预览前还需填写：尺寸单位')
    expect(wrapper.text()).not.toContain('期初基准日期')
    expect(wrapper.text()).toContain('入库时间按文件每行填写')
    expect(findButton(wrapper, '期初库存').attributes('aria-current')).toBe('page')
    expect(findButton(wrapper, '实时库存').attributes('aria-current')).toBeUndefined()
    expect(cartonApiMock.uploadHistoryInventory).not.toHaveBeenCalled()
    await findButton(wrapper, '返回库存台账').trigger('click')
    expect(wrapper.text()).not.toContain('期初库存管理')
    expect(findButton(wrapper, '实时库存').attributes('aria-current')).toBe('page')
  })

  it('switches inventory workspaces repeatedly without replacing their shared URL', async () => {
    mockReceiptWorkspace([])
    const wrapper = mountView('inventory', { CartonStocktakeWorkspace: true, CartonOpeningInventoryImport: true })
    try {
      await flushPromises()
      // Vue Router resolves an unchanged URL to a truthy duplicated failure.
      routerReplaceMock.mockResolvedValue({ type: 16 })
      routerReplaceMock.mockClear()
      for (const label of ['库存盘点', '期初库存', '实时库存', '期初库存', '库存盘点', '实时库存']) {
        await findButton(wrapper, label).trigger('click'); await flushPromises()
        expect(findButton(wrapper, label).attributes('aria-current')).toBe('page')
        expect(wrapper.findComponent({ name: 'CartonStocktakeWorkspace' }).exists()).toBe(label === '库存盘点')
        expect(wrapper.findComponent({ name: 'CartonOpeningInventoryImport' }).exists()).toBe(label === '期初库存')
      }
      expect(routerReplaceMock).not.toHaveBeenCalled()
      expect(cartonApiMock.uploadHistoryInventory).not.toHaveBeenCalled()
    } finally { wrapper.unmount() }
  })

  it('requires successful navigation before opening an inventory workspace from another route', async () => {
    mockReceiptWorkspace([])
    const wrapper = mountView('inventory-summary', { CartonInventorySummary: true, CartonStocktakeWorkspace: true, CartonOpeningInventoryImport: true })
    try {
      await flushPromises()
      routerReplaceMock.mockResolvedValue({ type: 4 })
      for (const label of ['库存盘点', '期初库存']) {
        await findButton(wrapper, label).trigger('click'); await flushPromises()
        expect(findButton(wrapper, label).attributes('aria-current')).toBeUndefined()
        expect(wrapper.findComponent({ name: 'CartonStocktakeWorkspace' }).exists()).toBe(false)
        expect(wrapper.findComponent({ name: 'CartonOpeningInventoryImport' }).exists()).toBe(false)
      }
      routerReplaceMock.mockImplementation(async (target: { query: Record<string, string> }) => { Object.assign(routeState.query, target.query) })
      await findButton(wrapper, '期初库存').trigger('click'); await flushPromises()
      expect(routeState.query.tab).toBe('inventory')
      expect(wrapper.findComponent({ name: 'CartonOpeningInventoryImport' }).exists()).toBe(true)
    } finally { wrapper.unmount() }
  })

  it.each([['库存盘点', 'CartonStocktakeWorkspace'], ['期初库存', 'CartonOpeningInventoryImport']])('allows leaving the clean %s page but protects its active work', async (label, name) => {
    mockReceiptWorkspace([])
    const state = reactive({ blocked: false, reason: `${label}有未完成的操作，请先处理。` })
    const workspace = defineComponent({ name, setup(_, { expose }) {
      expose({ get navigationBlocked() { return state.blocked }, get navigationBlockMessage() { return state.reason } }); return () => null
    } })
    const wrapper = mountView('inventory', { [name]: workspace })
    try {
      await flushPromises(); await findButton(wrapper, label!).trigger('click'); await flushPromises()
      const from = { fullPath: '/carton?tab=inventory' }, to = { fullPath: '/carton?tab=orders' }
      expect(guardCartonNavigation(to, from)).toBe(true)
      state.blocked = true; await flushPromises(); routerReplaceMock.mockClear()
      await findButton(wrapper, label!).trigger('click'); await flushPromises()
      expect(wrapper.getComponent(CartonActionNotice).props('message')).toBe('')
      await findButton(wrapper, '实时库存').trigger('click')
      expect(routerReplaceMock).not.toHaveBeenCalled()
      expect(guardCartonNavigation(to, from)).toBe(false)
      await flushPromises()
      expect(wrapper.getComponent(CartonActionNotice).props('message')).toBe(state.reason)
      const firstReason = state.reason
      state.reason = `${label}正在保存，请等待完成。`; await flushPromises()
      expect(wrapper.getComponent(CartonActionNotice).props('message')).toBe(state.reason)
      expect(wrapper.text()).not.toContain(firstReason)
      state.blocked = false; await flushPromises()
      expect(wrapper.getComponent(CartonActionNotice).props('message')).toBe('')
      expect(wrapper.text()).not.toContain(state.reason)
      await findButton(wrapper, '实时库存').trigger('click'); await flushPromises()
      expect(wrapper.findComponent({ name }).exists()).toBe(false)
      expect(guardCartonNavigation(to, from)).toBe(true)
      await findButton(wrapper, '订单管理').trigger('click')
      expect(routerReplaceMock).toHaveBeenLastCalledWith(expect.objectContaining({ query: expect.objectContaining({ tab: 'orders' }) }))
    } finally { wrapper.unmount() }
  })
  it('历史单只读明细不注册编辑离开拦截', async () => {
    mockReceiptWorkspace([])
    const wrapper = mountView('orders')
    try {
      await flushPromises()
      routeState.query.special_request = 'SPECIAL-1'
      await flushPromises()
      expect(wrapper.getComponent(CartonSpecialRequests).props('requestId')).toBe('SPECIAL-1')
      expect(guardCartonNavigation({ fullPath: '/carton?tab=inventory' }, { fullPath: '/carton?tab=orders' })).toBe(true)
    } finally { wrapper.unmount() }
  })
  it('passes the selected physical position directly into the stocktake workspace', async () => {
    mockReceiptWorkspace([])
    cartonApiMock.listInventoryBalances.mockResolvedValue([{
      factory_id: 'huaxing', customer_code: 'C', customer_name: '客户', contract_no: 'SC1', item_no: 'I1',
      order_line_id: 'LINE1', packaging_type: '外箱', paper_quality: 'A33', specification: '1*1*1', unit: '个',
      balance: '3', latest_location: 'A', latest_movement_id: 'M1', latest_movement_at: '2026-09-08',
      position_key: '["LINE1","LOC-A"]', location_id: 'LOC-A', position_revision: 1,
    }])
    const wrapper = mountView('inventory', { CartonStocktakeWorkspace: true })
    await flushPromises()
    await wrapper.get('[aria-label="全选库存筛选结果"]').setValue(true)
    await findButton(wrapper, '库存盘点').trigger('click')
    expect(wrapper.findComponent({ name: 'CartonStocktakeWorkspace' }).props('initialPositionKeys')).toEqual(['["LINE1","LOC-A"]'])
    await wrapper.get('[aria-label="顶部搜索"]').setValue('HEADER-STOCK')
    expect(wrapper.findComponent({ name: 'CartonStocktakeWorkspace' }).props('search')).toBe('HEADER-STOCK')
    wrapper.unmount()
  })

  it('shows position stock separately from exact paper-line arrivals, including split and standalone stock', async () => {
    const order = orderFixture('PROGRESS', businessDateOffset(4), 'PARTIALLY_RECEIVED')
    order.lines[0]!.received_quantity = '60'
    order.lines[0]!.remaining_quantity = '40'
    mockReceiptWorkspace([order])
    const balance = {
      factory_id: 'huaxing', customer_code: order.customer_code, customer_name: order.customer_name,
      contract_no: order.contract_no, item_no: order.item_no, order_line_id: order.lines[0]!.id,
      packaging_type: '外箱', paper_quality: 'A33+B', specification: '12*11*5', unit: '个',
      balance: '15', latest_location: 'A', latest_movement_id: 'M1', latest_movement_at: '2026-09-08',
      position_key: 'POS-A', location_id: 'A', position_revision: 1,
      inbound_quantity: '40', outbound_quantity: '30', opening_quantity: '10', transfer_quantity: '-7', adjustment_quantity: '2',
    }
    cartonApiMock.listInventoryBalances.mockResolvedValue([
      balance, { ...balance, position_key: 'POS-B', balance: '25', location_id: 'B' },
      { ...balance, position_key: 'POS-ADHOC', order_line_id: null },
      { ...balance, position_key: 'POS-UNKNOWN', order_line_id: 'UNKNOWN' },
    ])
    const wrapper = mountView('inventory')
    await flushPromises()
    const first = wrapper.get('[data-inventory-balance="POS-A"]')
    const second = wrapper.get('[data-inventory-balance="POS-B"]')
    const stockTable = first.element.closest('table')!
    expect(stockTable.querySelector('thead')?.textContent).toContain('累计入库累计出库当前结余')
    expect(stockTable.querySelector('thead')?.textContent).not.toContain('当前结存')
    expect(first.findAll('td')).toHaveLength(11)
    expect(first.findAll('td')[6]!.text()).toBe('40 个')
    expect(first.findAll('td')[7]!.text()).toBe('30 个')
    expect(first.findAll('td')[8]!.text()).toContain('15 个')
    expect(first.text()).toContain('期初 10 个')
    expect(first.text()).toContain('调仓净额 -7 个')
    expect(first.text()).toContain('调整 +2 个')
    expect(wrapper.get('[data-inventory-balance="POS-ADHOC"]').text()).toContain('15 个')
    expect(wrapper.get('[data-inventory-balance="POS-UNKNOWN"]').text()).toContain('15 个')
    expect(first.find('[role="progressbar"]').exists()).toBe(false)
    expect(second.text()).toContain('25 个')
    for (const row of [first, second]) {
      expect(row.text()).toContain('需求 100 个')
      expect(row.text()).toContain('已到 60 / 需求 100 个')
      expect(row.text()).toContain('还差 40 个')
    }
    expect(wrapper.get('[data-inventory-balance="POS-ADHOC"]').text()).toContain('无单库存')
    expect(wrapper.get('[data-inventory-balance="POS-UNKNOWN"]').find('[role="progressbar"]').exists()).toBe(false)
    // Receipt progress stays complete after stock has been issued out.
    cartonApiMock.listOrders.mockResolvedValue([{ ...order, lines: [{ ...order.lines[0], received_quantity: '100', remaining_quantity: '0' }] }])
    await findButton(wrapper, '刷新').trigger('click')
    await flushPromises()
    expect(first.text()).toContain('已到齐')
    expect(first.find('[role="progressbar"]').exists()).toBe(false)
  })

  it('lets an authorized carton supervisor maintain factory customer data', async () => {
    const masterGet = vi.spyOn(cartonMasterApi, 'get').mockResolvedValue({ ...emptyMaster(), can_manage: true })
    cartonApiMock.listCustomers.mockResolvedValue([])
    cartonApiMock.listOrders.mockResolvedValue([])
    cartonApiMock.listMovements.mockResolvedValue([])
    cartonApiMock.listClosings.mockResolvedValue([])
    cartonApiMock.listExceptions.mockResolvedValue([])
    cartonApiMock.createCustomer.mockImplementation(async (payload: any) => ({
      id: 'CCU-NEW',
      ...payload,
      revision: 1,
      created_by: 'supervisor',
      created_by_name: '纸箱部主管',
      updated_by: 'supervisor',
      updated_by_name: '纸箱部主管',
      created_at: '2026-08-05T10:00:00+08:00',
      updated_at: '2026-08-05T10:00:00+08:00',
    }))

    const ordersWrapper = mountView('orders')
    await flushPromises()
    expect(ordersWrapper.findAll('button').some(button => button.text().includes('客户资料维护'))).toBe(false)
    await findButton(ordersWrapper, '基础资料').trigger('click')
    expect(routerReplaceMock).toHaveBeenCalledWith(expect.objectContaining({ query: expect.objectContaining({ tab: 'master-data' }) }))
    ordersWrapper.unmount()
    const wrapper = mountView('master-data')
    await flushPromises()
    await findButton(wrapper, '新增客户').trigger('click')

    expect(wrapper.text()).toContain('仅维护 华兴 客户')
    await wrapper.get('input[aria-label="客户名称"]').setValue('新客户')
    await wrapper.get('input[aria-label="客户国家地区"]').setValue('德国')
    await wrapper.get('form').trigger('submit')
    await flushPromises()

    expect(cartonApiMock.createCustomer).toHaveBeenCalledWith(expect.objectContaining({
      factory_id: 'huaxing',
      customer_code: '',
      customer_name: '新客户',
      country_region: '德国',
      status: 'ACTIVE',
    }))
    expect(wrapper.text()).toContain('客户 新客户 已加入 华兴 客户主数据')
    expect(wrapper.text()).not.toContain('NEW-CUSTOMER')
    masterGet.mockRestore()
  })

  it('marks business customers and requires a second click before deleting one', async () => {
    const masterGet = vi.spyOn(cartonMasterApi, 'get').mockResolvedValue({ ...emptyMaster(), can_manage: true })
    const customer = { id: 'BIZ1', factory_id: 'huaxing', customer_code: 'BIZ-1', customer_name: '仓库简称',
      business_customer_code: 'dickie', business_customer_name: 'Dickie', status: 'ACTIVE', revision: 1,
      contact_name: '', contact_phone: '', country_region: '', note: '' }
    cartonApiMock.listCustomers.mockResolvedValue([customer])
    cartonApiMock.deleteCustomer.mockResolvedValue(undefined)
    const wrapper = mountView('master-data'); await flushPromises()
    expect(cartonApiMock.synchronizeBusinessCustomers).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('来自业务')
    await wrapper.get('[aria-label="编辑客户 仓库简称"]').trigger('click')
    expect(wrapper.get('[aria-label="编辑客户资料"]').text()).toContain('业务原名：Dickie')
    await findButton(wrapper, '删除客户').trigger('click')
    expect(cartonApiMock.deleteCustomer).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('不会自动重新带入')
    await findButton(wrapper, '取消删除').trigger('click')
    expect(cartonApiMock.deleteCustomer).not.toHaveBeenCalled()
    await findButton(wrapper, '删除客户').trigger('click')
    await findButton(wrapper, '确认删除客户').trigger('click'); await flushPromises()
    expect(cartonApiMock.deleteCustomer).toHaveBeenCalledWith('huaxing', 'BIZ1')
    expect(wrapper.find('[aria-label="编辑客户资料"]').exists()).toBe(false)
    wrapper.unmount(); masterGet.mockRestore()
  })

  it('discards old-factory customer responses while starting the new-factory load immediately', async () => {
    const masterGet = vi.spyOn(cartonMasterApi, 'get').mockResolvedValue({ ...emptyMaster(), can_manage: true })
    for (const method of ['listOrders', 'listMovements', 'listClosings', 'listExceptions'] as const) cartonApiMock[method].mockResolvedValue([])
    let finishOld!: (rows: any[]) => void
    const oldRequest = new Promise<any[]>(resolve => { finishOld = resolve })
    const makeCustomer = (factory: string, name: string) => ({ id: factory, factory_id: factory, customer_code: name, customer_name: name, status: 'ACTIVE', revision: 1 })
    cartonApiMock.listCustomers.mockImplementation((factory: string) => factory === 'huaxing' ? oldRequest : Promise.resolve([makeCustomer(factory, 'B厂客户')]))
    const wrapper = mountView('master-data')
    routeState.query.factory = 'huakang-a'
    await flushPromises()
    expect(cartonApiMock.listCustomers).toHaveBeenCalledWith('huakang-a')
    expect(wrapper.text()).toContain('B厂客户')
    finishOld([makeCustomer('huaxing', 'A厂旧客户')]); await flushPromises()
    expect(wrapper.text()).not.toContain('A厂旧客户')
    expect(wrapper.text()).toContain('B厂客户')
    wrapper.unmount(); masterGet.mockRestore()
  })

  it('closes customer editing on factory change and ignores a late save result', async () => {
    const masterGet = vi.spyOn(cartonMasterApi, 'get').mockResolvedValue({ ...emptyMaster(), can_manage: true })
    for (const method of ['listOrders', 'listMovements', 'listClosings', 'listExceptions'] as const) cartonApiMock[method].mockResolvedValue([])
    const c = { id: 'A', factory_id: 'huaxing', customer_code: 'A', customer_name: 'A厂客户', status: 'ACTIVE', revision: 1, contact_name: '', contact_phone: '', country_region: '', note: '' }
    cartonApiMock.listCustomers.mockImplementation(async (factory: string) => factory === 'huaxing' ? [c] : [])
    let finishSave!: (value: any) => void
    cartonApiMock.updateCustomer.mockImplementation(() => new Promise(resolve => { finishSave = resolve }))
    const wrapper = mountView('master-data'); await flushPromises()
    await wrapper.get('[aria-label="编辑客户 A厂客户"]').trigger('click')
    await wrapper.get('[aria-label="客户状态"]').setValue('INACTIVE')
    await wrapper.get('form').trigger('submit'); await flushPromises()
    expect(cartonApiMock.updateCustomer).toHaveBeenCalledWith(c, expect.objectContaining({ factory_id: 'huaxing', status: 'INACTIVE' }))
    routeState.query.factory = 'huakang-a'; await flushPromises()
    expect(wrapper.find('[aria-label="编辑客户资料"]').exists()).toBe(false)
    finishSave({ ...c, status: 'INACTIVE', revision: 2 }); await flushPromises()
    expect(wrapper.text()).not.toContain('A厂客户')
    expect(cartonApiMock.createCustomer).not.toHaveBeenCalled()
    wrapper.unmount(); masterGet.mockRestore()
  })

  it('switches to formal ledger state when the backend responds', async () => {
    cartonApiMock.listCustomers.mockResolvedValue([{
      id: 'CCU-DICKIE',
      factory_id: 'huaxing',
      customer_code: 'DICKIE',
      customer_name: 'Dickie',
      country_region: '德国',
      contact_name: '',
      contact_phone: '',
      note: '',
      status: 'ACTIVE',
      revision: 1,
      created_by: 'admin',
      created_by_name: '管理员',
      updated_by: 'admin',
      updated_by_name: '管理员',
      created_at: '2026-08-05T10:00:00+08:00',
      updated_at: '2026-08-05T10:00:00+08:00',
    }])
    cartonApiMock.listOrders.mockResolvedValue([])
    cartonApiMock.listMovements.mockResolvedValue([])
    cartonApiMock.listClosings.mockResolvedValue([])
    cartonApiMock.listExceptions.mockResolvedValue([])

    const wrapper = mountView('orders')
    await flushPromises()

    expect(wrapper.text()).toContain('正式台账')
    expect(wrapper.text()).not.toContain('订单、收料导入、库存流水和月结均由后端保存')
    expect(wrapper.text()).not.toContain('CT-260805-006')
  })

  it('keeps balances for different contracts and specifications instead of taking only the latest item row', async () => {
    cartonApiMock.listCustomers.mockResolvedValue([{
      customer_code: 'DICKIE',
      customer_name: 'Dickie',
      status: 'ACTIVE',
    }])
    cartonApiMock.listOrders.mockResolvedValue([])
    cartonApiMock.listMovements.mockResolvedValue([])
    cartonApiMock.listInventoryBalances.mockResolvedValue([
      {
        factory_id: 'huaxing',
        customer_code: 'DICKIE',
        customer_name: 'Dickie',
        contract_no: 'SC700144661/900',
        item_no: '203307002',
        order_line_id: null,
        packaging_type: '外箱',
        paper_quality: 'A33+B',
        specification: '30.375*9.125*17.25',
        unit: '个',
        balance: '96',
        latest_location: 'B1',
        latest_movement_at: '2026-08-05T00:00:00+08:00',
      },
      {
        factory_id: 'huaxing',
        customer_code: 'DICKIE',
        customer_name: 'Dickie',
        contract_no: 'SC700144592/100',
        item_no: '203307002',
        order_line_id: null,
        packaging_type: '外箱',
        paper_quality: 'A33+B',
        specification: '30.375*9.125*0',
        unit: '个',
        balance: '80',
        latest_location: 'B1',
        latest_movement_at: '2026-08-05T00:00:00+08:00',
      },
    ])
    cartonApiMock.listClosings.mockResolvedValue([])
    cartonApiMock.listExceptions.mockResolvedValue([])

    const wrapper = mountView('inventory')
    await flushPromises()

    expect(wrapper.text()).toContain('当前结存 176')
    expect(wrapper.text()).toContain('SC700144661/900')
    expect(wrapper.text()).toContain('SC700144592/100')
    expect(wrapper.text()).toContain('30.375*9.125*17.25')
    expect(wrapper.text()).toContain('30.375*9.125*0')
    expect(wrapper.text()).toContain('收、发、存按本仓位累计；结余 = 期初 + 入库 − 出库 + 调仓净额 + 调整。冲销抵减原收发数量。')
  })

  it('renders month-end amounts with the currency returned by the backend', async () => {
    cartonApiMock.listCustomers.mockResolvedValue([{
      customer_code: 'DICKIE',
      customer_name: 'Dickie',
      status: 'ACTIVE',
    }])
    cartonApiMock.listOrders.mockResolvedValue([])
    cartonApiMock.listMovements.mockResolvedValue([])
    cartonApiMock.listInventoryBalances.mockResolvedValue([])
    cartonApiMock.listClosings.mockResolvedValue([{
      id: 'CCL-HKD-202608',
      factory_id: 'huaxing',
      period: '2026-08',
      customer_code: 'DICKIE',
      customer_name: 'Dickie',
      opening_quantity: '0',
      inbound_quantity: '0',
      outbound_quantity: '0',
      adjustment_quantity: '1852',
      ending_quantity: '1852',
      ending_amount: '4400.89',
      currency: 'HKD',
      status: 'LOCKED',
      revision: 4,
      generated_by: 'warehouse_keeper',
      generated_at: '2026-08-05T10:35:00+08:00',
      confirmed_by: 'warehouse_keeper',
      confirmed_at: '2026-08-05T10:40:00+08:00',
      locked_by: 'warehouse_keeper',
      locked_at: '2026-08-05T10:45:00+08:00',
    }])
    cartonApiMock.listExceptions.mockResolvedValue([])

    const wrapper = mountView('closing')
    await flushPromises()

    expect(wrapper.text()).toContain('HK$4,400.89')
    expect(wrapper.text()).toContain('HKD')
    expect(wrapper.text()).not.toContain('¥4,400.89')
  })

  it('shows closing quantities by unit and blocks legacy snapshots without unit evidence', async () => {
    mockReceiptWorkspace([])
    cartonApiMock.listInventoryBalances.mockResolvedValue([])
    const base = { id: 'CLOSE-UNITS', factory_id: 'huaxing', period: '2026-08', customer_code: 'DICKIE',
      customer_name: 'Dickie', opening_quantity: '0', inbound_quantity: '110', outbound_quantity: '0',
      adjustment_quantity: '0', ending_quantity: '110', ending_amount: '220', currency: 'CNY', status: 'PENDING', revision: 2 }
    cartonApiMock.listClosings.mockResolvedValue([{ ...base, quantities_by_unit: [
      { unit: '个', opening_quantity: '0', inbound_quantity: '10', outbound_quantity: '0', adjustment_quantity: '0', ending_quantity: '10' },
      { unit: '张', opening_quantity: '0', inbound_quantity: '100', outbound_quantity: '0', adjustment_quantity: '0', ending_quantity: '100' },
    ], quantity_snapshot_missing: false }])
    const wrapper = mountView('closing')
    await flushPromises()
    expect(wrapper.text()).toContain('10 个')
    expect(wrapper.text()).toContain('100 张')
    expect(wrapper.text()).not.toContain('110 个')
    wrapper.unmount()
    cartonApiMock.listClosings.mockResolvedValue([{ ...base, quantities_by_unit: [], quantity_snapshot_missing: true }])
    const legacy = mountView('closing')
    await flushPromises()
    expect(legacy.text()).toContain('旧月结未保存分单位数量，请重新生成草稿')
    expect(findButton(legacy, '核对确认').attributes('disabled')).toBeDefined()
  })

  it('blocks an unpriced closing and requires explicit free-price evidence before saving', async () => {
    mockReceiptWorkspace([])
    cartonApiMock.listInventoryBalances.mockResolvedValue([])
    const row = {
      id: 'CLOSING-PRICE', factory_id: 'huaxing', period: '2026-08', customer_code: 'DICKIE',
      customer_name: 'Dickie', opening_quantity: '0', inbound_quantity: '10', outbound_quantity: '0',
      adjustment_quantity: '0', ending_quantity: '10', ending_amount: '0', currency: 'CNY',
      status: 'PENDING', revision: 2,
      pricing_issues: [{ movement_id: 'MISSING-PRICE', source_type: 'HISTORY_INVENTORY', document_no: 'DN-PRICE', item_no: 'ITEM-PRICE',
        packaging_type: '外箱', occurred_at: '2026-08-05T09:00:00+08:00', unit: '个', currency: 'CNY',
        message: '入库单价待核实（原单价为 0）', can_price: true }],
    }
    cartonApiMock.listClosings.mockResolvedValue([row])
    const wrapper = mountView('closing')
    await flushPromises()
    expect(wrapper.text()).toContain('DN-PRICE')
    expect(findButton(wrapper, '核对确认').attributes('disabled')).toBeDefined()
    await findButton(wrapper, '期初库存补价').trigger('click')
    const dialog = wrapper.get('[role="dialog"]')
    await dialog.trigger('submit')
    expect(dialog.text()).toContain('请输入有效的单价')
    await dialog.get('input[aria-label="核实入库单价"]').setValue('0')
    await dialog.trigger('submit')
    expect(dialog.text()).toContain('零单价需要明确勾选')
    expect(cartonApiMock.confirmInventoryPrice).not.toHaveBeenCalled()
    await dialog.get('input[aria-label="确认免费物料"]').setValue(true)
    await dialog.get('textarea[aria-label="核价依据"]').setValue('期初原始凭证确认免费')
    cartonApiMock.confirmInventoryPrice.mockResolvedValue(undefined)
    cartonApiMock.listClosings.mockResolvedValue([{ ...row, pricing_issues: [], status: 'DRAFT', revision: 3 }])
    await dialog.trigger('submit')
    await flushPromises()
    expect(cartonApiMock.confirmInventoryPrice).toHaveBeenCalledWith('MISSING-PRICE', {
      factory_id: 'huaxing', unit_price: '0', zero_price_confirmed: true, reason: '期初原始凭证确认免费',
    })
    expect(wrapper.find('[role="dialog"]').exists()).toBe(false)
    expect(wrapper.text()).toContain('提交核对')
    expect(cartonApiMock.updateClosingStatus).not.toHaveBeenCalled()
  })

  it('opens selected inventory in a bulk dialog and submits only after confirmation', async () => {
    const balance = {
      factory_id: 'huaxing', customer_code: 'DICKIE', customer_name: 'Dickie', contract_no: 'SC-001',
      item_no: 'ITEM-001', order_line_id: 'LINE-1', packaging_type: '外箱', paper_quality: 'A33+B',
      specification: '12*11*5', unit: '个', balance: '100', latest_location: 'A-01',
      latest_movement_id: 'CIM-IN-1', latest_movement_at: '2026-08-11T09:00:00+08:00',
    }
    cartonApiMock.listCustomers.mockResolvedValue([])
    cartonApiMock.listOrders.mockResolvedValue([])
    cartonApiMock.listMovements.mockResolvedValue([])
    cartonApiMock.listInventoryBalances.mockResolvedValue([balance, { ...balance, contract_no: 'SC-002', order_line_id: 'LINE-2', balance: '50' }, { ...balance, order_line_id: 'LINE-ZERO', balance: '0' }])
    cartonApiMock.listClosings.mockResolvedValue([])
    cartonApiMock.listExceptions.mockResolvedValue([])
    cartonApiMock.createInventoryMovementsBulk.mockResolvedValue([])
    const wrapper = mountView('inventory')
    await flushPromises()
    await wrapper.get('input[aria-label="全选库存筛选结果"]').setValue(true)
    await findButton(wrapper, '登记所选库存出库').trigger('click')
    await flushPromises()
    const dialog = wrapper.get('[role="dialog"]')
    expect(dialog.text()).toContain('批量出库')
    expect(dialog.text()).toContain('100 个')
    expect(wrapper.find('input[aria-label="库存作业数量"]').exists()).toBe(false)
    expect(cartonApiMock.createInventoryMovementsBulk).not.toHaveBeenCalled()
    await dialog.get('form').trigger('submit')
    expect(dialog.text()).toContain('批量出库前请填写来源单据号')
    expect(cartonApiMock.createInventoryMovementsBulk).not.toHaveBeenCalled()
    await wrapper.get('input[aria-label="库存作业单据号"]').setValue('OUT-BULK-001')
    const firstQuantity = dialog.get<HTMLInputElement>('[aria-label="本次出库数量 LINE-1"]')
    const secondQuantity = dialog.get<HTMLInputElement>('[aria-label="本次出库数量 LINE-2"]')
    expect(dialog.findAll('input[aria-label^="本次出库数量"]').length).toBe(2)
    expect([firstQuantity.element.value, secondQuantity.element.value]).toEqual(['', ''])
    const firstRow = dialog.findAll('tr').find(row => row.find('[aria-label="本次出库数量 LINE-1"]').exists())!
    await firstRow.findAll('button').find(button => button.text() === '全发')!.trigger('click')
    expect([firstQuantity.element.value, secondQuantity.element.value]).toEqual(['100', ''])
    expect(cartonApiMock.createInventoryMovementsBulk).not.toHaveBeenCalled()
    for (const invalid of ['', '0', '-1', '101', '1.00001']) {
      await firstQuantity.setValue(invalid)
      await dialog.get('form').trigger('submit')
      expect(cartonApiMock.createInventoryMovementsBulk).not.toHaveBeenCalled()
    }
    await firstQuantity.setValue('20')
    await secondQuantity.setValue('7.5')
    expect(dialog.text()).toContain('80 个')
    expect(dialog.text()).toContain('42.5 个')
    await dialog.get('form').trigger('submit')
    await flushPromises()
    expect(cartonApiMock.createInventoryMovementsBulk).toHaveBeenCalledWith({
      factory_id: 'huaxing', document_no: 'OUT-BULK-001', reason: '客户要货', issue_kind: 'USAGE', workshop_id: '',
      items: [
        { order_line_id: 'LINE-1', reference_movement_id: null, quantity: 20, location: 'A-01', location_id: undefined, workshop_id: '' },
        { order_line_id: 'LINE-2', reference_movement_id: null, quantity: 7.5, location: 'A-01', location_id: undefined, workshop_id: '' },
      ],
    })
    expect(cartonApiMock.createInventoryMovement).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('已按填写数量批量出库 2 条记录')
    expect(wrapper.find('button[aria-label="关闭库存作业"]').exists()).toBe(false)
    expect(wrapper.find('[aria-label="库存更多操作"]').exists()).toBe(false)
  })

  it('uses the same bulk outflow on mobile across searches and preserves the draft on return', async () => {
    vi.spyOn(cartonMasterApi, 'get').mockResolvedValue(emptyMaster())
    const order = { ...orderFixture('1', '2026-08-11'), customer_po: 'CUSTOMER-0007' }
    cartonApiMock.listOrders.mockResolvedValue([order])
    const stock = {
      factory_id: 'huaxing', customer_code: 'DICKIE', customer_name: 'Dickie', contract_no: 'SC-001',
      item_no: 'ITEM-001', order_line_id: 'LINE-1', packaging_type: '外箱', paper_quality: 'A33',
      specification: '12*11*5', unit: '个', balance: '10', latest_location: 'A-01',
      latest_movement_id: 'CIM-IN-1', latest_movement_at: '2026-08-11T09:00:00+08:00',
    }
    cartonApiMock.listInventoryBalances.mockResolvedValue([
      stock, { ...stock, item_no: 'ITEM-002', order_line_id: 'LINE-2', latest_location: 'B-02' },
    ])
    cartonApiMock.createInventoryMovementsBulk.mockResolvedValue([])
    const wrapper = mountView('inventory')
    Object.assign(routeState.query, { view: 'mobile' })
    await flushPromises()
    const search = wrapper.get('input[type="search"]')
    await search.setValue('CUSTOMER-0007')
    expect(wrapper.get('[aria-pressed="false"]').text()).toContain('客户 PO CUSTOMER-0007')
    await wrapper.get('[aria-pressed="false"]').trigger('click')
    await search.setValue('ITEM-002')
    await wrapper.get('[aria-pressed="false"]').trigger('click')
    await findButton(wrapper, '已选 2 项 · 去发料').trigger('click')
    await flushPromises()
    const amount = (line: string) => wrapper.get<HTMLInputElement>(`[aria-label="本次出库数量 ${line}"]`)
    expect(amount('LINE-1').element.value).toBe('')
    await amount('LINE-1').setValue('4')
    await amount('LINE-2').setValue('11')
    await wrapper.get('[aria-label="库存作业单据号"]').setValue('PHONE-ISSUE-001')
    await wrapper.get('[role="dialog"] form').trigger('submit')
    expect(wrapper.get('[role="dialog"]').text()).toContain('ITEM-002 · 外箱 · B-02')
    expect(cartonApiMock.createInventoryMovementsBulk).not.toHaveBeenCalled()
    await wrapper.get('button[aria-label="关闭库存作业"]').trigger('click')
    await findButton(wrapper, '已选 2 项 · 去发料').trigger('click')
    await flushPromises()
    expect(amount('LINE-1').element.value).toBe('4')
    expect(amount('LINE-2').element.value).toBe('11')
    await amount('LINE-2').setValue('3')
    await wrapper.get('[role="dialog"] form').trigger('submit')
    await flushPromises()
    expect(cartonApiMock.createInventoryMovementsBulk).toHaveBeenCalledTimes(1)
    expect(cartonApiMock.createInventoryMovementsBulk).toHaveBeenCalledWith(expect.objectContaining({
      factory_id: 'huaxing', document_no: 'PHONE-ISSUE-001',
      items: [
        expect.objectContaining({ order_line_id: 'LINE-1', location: 'A-01', quantity: 4 }),
        expect.objectContaining({ order_line_id: 'LINE-2', location: 'B-02', quantity: 3 }),
      ],
    }))
    expect(cartonApiMock.createInventoryMovement).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('已按填写数量批量出库 2 条记录。')
    wrapper.unmount()
  })

  it.each([false, true])('requires the actual handover date for supplier return outbound (bulk=%s)', async (bulk) => {
    const balance = { factory_id: 'huaxing', customer_code: 'DICKIE', customer_name: 'Dickie', contract_no: 'RET-001',
      item_no: 'ITEM-RETURN', order_line_id: 'LINE-1', packaging_type: '外箱', paper_quality: 'A33',
      specification: '12*11*5', unit: '个', balance: '10', latest_location: 'A-01', latest_movement_id: 'CIM-IN-1',
      latest_movement_at: '2026-08-01T09:00:00+08:00' }
    cartonApiMock.listOrders.mockResolvedValue([]); cartonApiMock.listInventoryBalances.mockResolvedValue([balance])
    cartonApiMock.createInventoryMovement.mockResolvedValue({}); cartonApiMock.createInventoryMovementsBulk.mockResolvedValue([])
    const wrapper = mountView('inventory'); await flushPromises()
    if (bulk) {
      await wrapper.get('input[aria-label="全选库存筛选结果"]').setValue(true)
      await findButton(wrapper, '登记所选库存出库').trigger('click')
    } else await wrapper.get('button[aria-label="出库 LINE-1"]').trigger('click')
    await flushPromises()
    await wrapper.get('select[aria-label="出库用途"]').setValue('RETURN')
    await wrapper.get('input[aria-label="库存作业单据号"]').setValue('RET-HANDOVER')
    await findButton(wrapper, '全发').trigger('click')
    const form = wrapper.get('[aria-label="出库实际退货日期"]').element.closest('form')!
    await wrapper.findAll('form').find(item => item.element === form)!.trigger('submit'); await flushPromises()
    expect(cartonApiMock.createInventoryMovement).not.toHaveBeenCalled()
    expect(cartonApiMock.createInventoryMovementsBulk).not.toHaveBeenCalled()
    await wrapper.get('[aria-label="出库实际退货日期"]').setValue('2026-08-01')
    await wrapper.findAll('form').find(item => item.element === form)!.trigger('submit'); await flushPromises()
    expect(bulk ? cartonApiMock.createInventoryMovementsBulk : cartonApiMock.createInventoryMovement).toHaveBeenCalledWith(
      expect.objectContaining({ issue_kind: 'RETURN', return_date: '2026-08-01', document_no: 'RET-HANDOVER' }))
    wrapper.unmount()
  })

  it('relocates a balance through a dedicated dialog without submitting a quantity movement', async () => {
    const balance = {
      factory_id: 'huaxing', customer_code: '360', customer_name: '360', contract_no: 'SC-001',
      item_no: 'ITEM-001', order_line_id: 'LINE-1', packaging_type: '外箱', paper_quality: 'A33',
      specification: '1*1*1', unit: '个', balance: '17', latest_location: 'A-01',
      latest_movement_id: 'IN-1', latest_document_no: 'DN-1', latest_movement_at: '2026-09-04T09:00:00+08:00',
      latest_inbound_at: '2026-09-04T09:00:00+08:00', location_revision: 4, position_revision: 4, location_id: 'LOC-A', position_key: 'LINE-1',
    }
    cartonApiMock.listCustomers.mockResolvedValue([])
    cartonApiMock.listOrders.mockResolvedValue([])
    cartonApiMock.listMovements.mockResolvedValue([])
    cartonApiMock.listClosings.mockResolvedValue([])
    cartonApiMock.listExceptions.mockResolvedValue([])
    cartonApiMock.listInventoryBalances.mockResolvedValue([balance])
    positionsMock.transfer.mockImplementation(async () => {
      const relocated = { ...balance, latest_location: 'B-02', location_revision: 5 }
      cartonApiMock.listInventoryBalances.mockResolvedValue([relocated])
      return relocated
    })
    const wrapper = mountView('inventory')
    await flushPromises()
    expect(wrapper.find('button[aria-label="调整 LINE-1"]').exists()).toBe(false)
    await wrapper.get('button[aria-label="调仓 LINE-1"]').trigger('click')
    await flushPromises()
    const dialog = wrapper.get('[role="dialog"]')
    expect(dialog.text()).toContain('库存调仓')
    expect(dialog.text()).toContain('A-01')
    expect(dialog.text()).toContain('17 个')
    expect(dialog.find('input[aria-label="库存作业数量"]').exists()).toBe(false)
    await dialog.get('form').trigger('submit')
    expect(dialog.text()).toContain('请填写目标仓位')
    await dialog.get('input[aria-label="仓库及仓位"]').setValue('A-01')
    await dialog.get('form').trigger('submit')
    expect(dialog.text()).toContain('目标仓位与当前仓位相同')
    expect(positionsMock.transfer).not.toHaveBeenCalled()
    await dialog.get('input[aria-label="仓库及仓位"]').setValue('B-02')
    await dialog.get('textarea[aria-label="调仓备注"]').setValue('整理库位')
    await dialog.get('form').trigger('submit')
    await flushPromises()
    expect(positionsMock.transfer).toHaveBeenCalledWith({
      factory_id: 'huaxing', position_key: 'LINE-1', expected_position_revision: 4,
      location_id: 'LOC-B', quantity: 17, note: '整理库位',
    })
    expect(cartonApiMock.createInventoryMovement).not.toHaveBeenCalled()
    expect(wrapper.find('[role="dialog"]').exists()).toBe(false)
    expect(wrapper.get('[data-inventory-balance="LINE-1"]').text()).toContain('B-02')
    expect(wrapper.get('[data-inventory-balance="LINE-1"]').text()).toContain('17 个')
    expect(wrapper.text()).toContain('调仓完成')
  })

  it.each([false, true])('registers outbound inventory without misreporting a refresh failure (%s)', async (refreshFails) => {
    const inbound = {
      id: 'CIM-IN-1', factory_id: 'huaxing', order_line_id: 'LINE-1', customer_code: 'DICKIE',
      customer_name: 'Dickie', contract_no: 'SC-001', item_no: 'ITEM-001', packaging_type: '外箱',
      paper_quality: 'A33+B', specification: '12*11*5', movement_type: 'INBOUND', quantity: '100',
      balance: '100', unit: '个', unit_price: '3.46', currency: 'HKD', location: 'A-01',
      document_no: 'DN-001', source_type: 'RECEIPT', source_id: 'RC-001', source_line_id: 'RCL-001',
      reversal_of_movement_id: null, reason: '确认收料', actor_user_id: 'keeper', actor_name: '仓管员',
      occurred_at: '2026-08-11T09:00:00+08:00',
    }
    const outbound = {
      ...inbound,
      id: 'CIM-OUT-1',
      movement_type: 'OUTBOUND',
      quantity: '-10',
      balance: '90',
      document_no: 'OUT-001',
      source_type: 'MANUAL',
      source_id: 'CIM-OUT-1',
      source_line_id: 'CIM-OUT-1',
      reason: '生产领料',
      occurred_at: '2026-08-11T10:00:00+08:00',
    }
    const balance = {
      cost_status: '已计价', cost_currency: 'HKD', cost_amount: '346.00', cost_unit_price: '3.46',
      factory_id: 'huaxing', customer_code: 'DICKIE', customer_name: 'Dickie', contract_no: 'SC-001',
      item_no: 'ITEM-001', order_line_id: 'LINE-1', packaging_type: '外箱', paper_quality: 'A33+B',
      specification: '12*11*5', unit: '个', balance: '100', latest_location: 'A-01',
      latest_movement_id: 'CIM-IN-1', latest_movement_at: '2026-08-11T09:00:00+08:00',
    }
    cartonApiMock.listCustomers.mockResolvedValue([{ customer_code: 'DICKIE', customer_name: 'Dickie', status: 'ACTIVE' }])
    cartonApiMock.listOrders.mockResolvedValue([])
    cartonApiMock.listMovements.mockResolvedValueOnce([inbound]).mockResolvedValueOnce([outbound, inbound]).mockResolvedValueOnce([])
    cartonApiMock.listInventoryBalances.mockResolvedValueOnce([balance]).mockResolvedValueOnce([{ ...balance, balance: '90', latest_movement_id: 'CIM-OUT-1' }]).mockResolvedValueOnce([balance])
    cartonApiMock.listClosings.mockResolvedValue([])
    cartonApiMock.listExceptions.mockResolvedValue([])
    cartonApiMock.createInventoryMovement.mockResolvedValue(outbound)
    cartonApiMock.reverseInventoryMovement.mockResolvedValue({
      ...outbound,
      id: 'CIM-REV-1',
      movement_type: 'REVERSAL',
      quantity: '10',
      balance: '100',
      reversal_of_movement_id: 'CIM-OUT-1',
    })

    const wrapper = mountView('inventory')
    await flushPromises()
    expect(wrapper.find('[role="dialog"]').exists()).toBe(false)
    expect(wrapper.find('[aria-label="库存金额汇总"]').exists()).toBe(false)
    const moneyToggle = wrapper.findAll('label').find(label => label.text() === '显示金额')
    expect(moneyToggle).toBeTruthy()
    await moneyToggle!.get('input').setValue(true)
    expect(wrapper.get('[aria-label="库存金额汇总"]').text()).toContain('HKD 346.00')

    await wrapper.get('button[aria-label="出库 LINE-1"]').trigger('click')
    await flushPromises()
    expect(wrapper.get<HTMLSelectElement>('select[aria-label="库存作业记录"]').element.value).toBe('LINE-1')
    const outboundQuantity = wrapper.get<HTMLInputElement>('input[aria-label="库存作业数量"]')
    expect(outboundQuantity.element.value).toBe('')
    await findButton(wrapper, '全发').trigger('click')
    expect(outboundQuantity.element.value).toBe('100')
    expect(cartonApiMock.createInventoryMovement).not.toHaveBeenCalled()
    const outboundTarget = wrapper.get('select[aria-label="库存作业记录"]')
    await outboundTarget.setValue('')
    await outboundTarget.setValue('LINE-1')
    expect(outboundQuantity.element.value).toBe('')
    await wrapper.get('input[aria-label="库存作业数量"]').setValue('10')
    expect(wrapper.get('[aria-label="出库预估成本"]').text()).toContain('HKD 34.60')
    await wrapper.get('input[aria-label="库存作业单据号"]').setValue('OUT-001')
    const outboundReason = wrapper.get('select[aria-label="库存作业原因"]')
    expect(outboundReason.element.value).toBe('客户要货')
    expect(outboundReason.findAll('option').map((option) => option.text())).toEqual([
      '客户要货',
      '补货',
      '生产领用',
    ])
    await wrapper.get('select[aria-label="出库用途"]').setValue('LOAN')
    expect(outboundReason.element.value).toBe('借出')
    expect(wrapper.text()).not.toContain('库存调整')
    const inventoryForm = wrapper.findAll('form').find((form) => form.text().includes('登记出库'))
    if (!inventoryForm) throw new Error('Inventory form not found')
    if (refreshFails) cartonApiMock.listInventoryBalances.mockReset().mockRejectedValue(new Error('refresh failed'))
    await inventoryForm.trigger('submit')
    await flushPromises()

    expect(cartonApiMock.createInventoryMovement).toHaveBeenCalledWith(expect.objectContaining({
      order_line_id: 'LINE-1',
      reference_movement_id: null,
      movement_type: 'OUTBOUND',
      quantity: 10,
      document_no: 'OUT-001',
      reason: '借出', issue_kind: 'LOAN',
    }))
    expect(wrapper.text()).toContain('出库已登记')

    if (refreshFails) {
      expect(wrapper.text()).toContain('结存刷新失败：实时库存读取失败：refresh failed')
      expect(wrapper.text()).not.toContain('出库失败')
      expect(wrapper.find('input[aria-label="库存作业数量"]').exists()).toBe(false)
      expect(cartonApiMock.createInventoryMovement).toHaveBeenCalledTimes(1)
      return
    }

    expect(wrapper.find('button[aria-label="关闭库存作业"]').exists()).toBe(false)
    movementHistoryApiMock.list.mockResolvedValue({ factory_id: 'huaxing', total: 2, limit: 100, offset: 0,
      items: [{ ...outbound, is_reversed: false }, { ...inbound, is_reversed: false }] })
    routeState.query.tab = 'inventory-movements'
    await flushPromises()
    await findButton(wrapper, '冲销').trigger('click')
    await wrapper.get('textarea[aria-label="库存冲销原因"]').setValue('领料单作废')
    const reversalForm = wrapper.findAll('form').find((form) => form.text().includes('冲销库存流水'))
    if (!reversalForm) throw new Error('Reversal form not found')
    await reversalForm.trigger('submit')
    await flushPromises()
    expect(cartonApiMock.reverseInventoryMovement).toHaveBeenCalledWith('huaxing', 'CIM-OUT-1', '领料单作废')
  })

  it('restores persisted weekly reconciliation results and exposes import history', async () => {
    const weeklyBatch = {
      id: 'CIB-WEEKLY-1', factory_id: 'huaxing', import_type: 'WEEKLY_SCHEDULE',
      original_filename: '每周排期-第32周.xlsx', source_sha256: 'sha', import_profile: '', content_type: 'application/xlsx',
      source_size_bytes: 1024, status: 'REQUIRES_REVIEW', imported_by: 'keeper', imported_by_name: '仓管员',
      created_at: '2026-08-11T09:30:00+08:00', duplicate: false,
      parse_summary: { row_count: 1, matched_count: 0, issue_count: 1, rows: [{
        source_sheet: '排期', source_row: 2, reference: 'SC-MISSING', customer_name: 'Dickie',
        item_no: 'ITEM-MISSING', product_name: '消防车', quantity: 120, match_status: 'MISSING_ORDER',
        suggestion: '请补建正式纸箱订单',
      }] },
    }
    cartonApiMock.listCustomers.mockResolvedValue([{ customer_code: 'DICKIE', customer_name: 'Dickie', status: 'ACTIVE' }])
    cartonApiMock.listOrders.mockResolvedValue([])
    cartonApiMock.listMovements.mockResolvedValue([])
    cartonApiMock.listInventoryBalances.mockResolvedValue([])
    cartonApiMock.listClosings.mockResolvedValue([])
    cartonApiMock.listExceptions.mockResolvedValue([])
    cartonApiMock.listImports.mockImplementation(async (_factory: string, type: string) => type === 'WEEKLY_SCHEDULE' ? [weeklyBatch] : [])

    const wrapper = mountView('weekly-check')
    await flushPromises()
    expect(wrapper.find('a[download="纸箱每周排期核对导入模板.xlsx"]').exists()).toBe(false)
    expect(wrapper.text()).toContain('按所选基础客户、合同号、货号和SO#/Reference')
    expect(wrapper.text()).toContain('下单的客户 PO 只取原表 P/O#:，不以 SO 代替')
    expect(wrapper.text()).toContain('SO 空白时用 P/O#:')
    expect(wrapper.text()).toContain('不按装箱数换算')
    expect(wrapper.findAll('button').some(button => button.text().trim() === '核对历史')).toBe(true)
    expect(wrapper.text()).toContain('每周排期-第32周.xlsx')
    expect(wrapper.text()).toContain('交期待确认')
    expect(wrapper.text()).not.toContain('疑似漏单')
    expect(wrapper.text()).toContain('SC-MISSING')
  })

  it('loads dashboard auxiliary cards after the main read', async () => {
    const original = dashboardMock.workspace.getMockImplementation()!
    let release!: () => void
    const gate = new Promise<void>(resolve => { release = resolve })
    dashboardMock.workspace.mockImplementation(async (...args) => {
      await gate
      return original(...args)
    })
    const wrapper = mountView('dashboard'); await flushPromises()
    expect(dashboardMock.workspace).toHaveBeenCalled()
    expect(supplierPortalApiMock.pendingShipments).not.toHaveBeenCalled()
    expect(cartonApiMock.supplierPromiseNotices).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('正在读取本厂区送货提醒')
    release(); await flushPromises()
    expect(supplierPortalApiMock.pendingShipments).toHaveBeenCalledWith('huaxing', 3)
    expect(cartonApiMock.supplierPromiseNotices).toHaveBeenCalled()
    wrapper.unmount()
  })

  it('puts authorized, factory-scoped supplier delivery reminders at the top of the dashboard', async () => {
    const shipmentId = `CSS-${'a'.repeat(32)}`
    const shipment = (id: string) => ({ id, delivery_note_no: id, delivery_date: '2026-09-24', requires_correction: false })
    supplierPortalApiMock.pendingShipments.mockResolvedValue({ factory_id: 'huaxing', items: [shipment(shipmentId)], total: 1 })

    const wrapper = mountView('dashboard')
    await flushPromises()
    const pending = wrapper.get('[aria-label="工作待办提醒"]')
    expect(wrapper.find('[data-testid="business-order-collaboration-panel"]').exists()).toBe(false)
    expect(pending.text()).toContain('业务排期提醒')
    expect(pending.text()).toContain('供应商送货 1')
    expect(pending.text()).toContain(shipmentId)
    expect(pending.text()).not.toContain(`CSS-${'b'.repeat(32)}`)
    expect(pending.text()).not.toContain(`CSS-${'c'.repeat(32)}`)
    const action = pending.findAllComponents({ name: 'RouterLink' }).find((link) => link.text() === '核实收料')
    expect(action?.props('to')).toEqual({ path: '/modules/pmc-warehouse/carton-procurement', query: { factory: 'huaxing', tab: 'receipts', receipt_page: 'supplier', shipment: shipmentId } })
    expect(supplierPortalApiMock.pendingShipments).toHaveBeenCalledWith('huaxing', 3)
    expect(workCenterApiMock.snapshot).not.toHaveBeenCalled()

    supplierPortalApiMock.pendingShipments.mockResolvedValue({ factory_id: 'huaxing', items: [], total: 0 })
    await wrapper.findAll('button').find((button) => button.text() === '刷新')!.trigger('click')
    await flushPromises()
    expect(pending.text()).toContain('供应商送货 0')
    expect(pending.text()).not.toContain(shipmentId)

    supplierPortalApiMock.pendingShipments.mockResolvedValue({ factory_id: 'huakang-a', items: [shipment(`CSS-${'b'.repeat(32)}`)], total: 1 })
    routeState.query.factory = 'huakang-a'
    await flushPromises()
    expect(pending.text()).toContain(`CSS-${'b'.repeat(32)}`)
    expect(pending.text()).not.toContain(shipmentId)
    wrapper.unmount()
  })

  it('does not load supplier delivery reminders without warehouse receipt permission', async () => {
    authStoreMock.can.mockImplementation((permission: string) => permission !== 'carton_procurement:receipt_write')
    const wrapper = mountView('dashboard')
    await flushPromises()
    expect(wrapper.get('[aria-label="工作待办提醒"]').text()).toContain('业务排期提醒')
    expect(wrapper.find('[aria-label="供应商待办"]').exists()).toBe(true)
    expect(wrapper.find('[aria-label="供应商变更通知"]').exists()).toBe(true)
    expect(wrapper.get('[aria-label="工作待办提醒"]').text()).not.toContain('供应商送货待核实')
    expect(workCenterApiMock.snapshot).not.toHaveBeenCalled()
    expect(supplierPortalApiMock.pendingShipments).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('shows reversed supplier delivery reminders with the exact correction link and full queue count', async () => {
    supplierPortalApiMock.pendingShipments.mockResolvedValue({ factory_id: 'huaxing', total: 5, items: [{
      id: 'CSS-REVERSED', delivery_note_no: '121345661', delivery_date: '2026-09-24', requires_correction: true,
    }] })
    const wrapper = mountView('dashboard'); await flushPromises()
    const pending = wrapper.get('[aria-label="工作待办提醒"]')
    expect(pending.text()).toContain('供应商送货 5')
    expect(pending.text()).toContain('121345661 · 待更正验收')
    expect(pending.text()).toContain('原收料已冲销，请重新核实')
    expect(pending.text()).toContain('另有 2 张待核实送货单')
    const link = pending.findAllComponents({ name: 'RouterLink' }).find(row => row.text() === '更正验收')
    expect(link?.props('to')).toEqual({ path: '/modules/pmc-warehouse/carton-procurement', query: { factory: 'huaxing', tab: 'receipts', receipt_page: 'supplier', shipment: 'CSS-REVERSED' } })
    wrapper.unmount()
  })

  it('shows supplier delivery reminder query failures without claiming an empty receiving queue', async () => {
    supplierPortalApiMock.pendingShipments.mockRejectedValue(new Error('送货队列暂时不可用'))
    const wrapper = mountView('dashboard'); await flushPromises()
    const pending = wrapper.get('[aria-label="工作待办提醒"]')
    expect(pending.text()).toContain('供应商送货 暂不可用')
    expect(pending.text()).toContain('送货队列暂时不可用')
    expect(pending.text()).not.toContain('本厂区当前没有待核实')
    supplierPortalApiMock.pendingShipments.mockResolvedValue({ factory_id: 'huaxing', total: 0, items: [] })
    await pending.findAll('button').find(row => row.text() === '重试')!.trigger('click'); await flushPromises()
    expect(pending.text()).toContain('本厂区当前没有待核实')
    expect(pending.text()).not.toContain('送货队列暂时不可用')
    wrapper.unmount()
  })

  it('discards late supplier delivery reminders from a previous factory', async () => {
    let releaseOld!: (value: PendingSupplierShipments) => void
    const oldResponse = new Promise<PendingSupplierShipments>(resolve => { releaseOld = resolve })
    supplierPortalApiMock.pendingShipments.mockImplementation(async factory => factory === 'huaxing' ? oldResponse : {
      factory_id: 'huakang-a', total: 1, items: [{ id: 'CSS-NEW', delivery_note_no: 'NEW-NOTE', delivery_date: '2026-09-25', requires_correction: false }],
    })
    const wrapper = mountView('dashboard'); await flushPromises()
    routeState.query.factory = 'huakang-a'; await flushPromises()
    releaseOld({ factory_id: 'huaxing', total: 99, items: [{ id: 'CSS-OLD', delivery_note_no: 'OLD-NOTE', delivery_date: '2026-09-24', requires_correction: false }] })
    await flushPromises()
    const pending = wrapper.get('[aria-label="工作待办提醒"]')
    expect(pending.text()).toContain('NEW-NOTE')
    expect(pending.text()).toContain('供应商送货 1')
    expect(pending.text()).not.toContain('OLD-NOTE')
    wrapper.unmount()
  })

  it('refreshes supplier delivery reminders when the shared bell observes a source update', async () => {
    const wrapper = mountView('dashboard'); await flushPromises()
    workCenterStoreState.bell = { context: { viewer_key: 'admin' }, health: { as_of: '2026-09-30T10:00:00+08:00' } }
    await flushPromises()
    supplierPortalApiMock.pendingShipments.mockResolvedValue({ factory_id: 'huaxing', total: 1, items: [{
      id: 'CSS-BELL', delivery_note_no: 'AFTER-UPDATE', delivery_date: '2026-09-24', requires_correction: false,
    }] })
    workCenterStoreState.bell.health.as_of = '2026-09-30T10:01:00+08:00'
    await flushPromises()
    expect(wrapper.get('[aria-label="工作待办提醒"]').text()).toContain('AFTER-UPDATE')
    wrapper.unmount()
  })

  it('shows persisted business order alerts with direct create, append, and return entry points', async () => {
    const increasedOrder = {
      ...orderFixture('CT-BUSINESS-ADD', businessDateOffset(5), 'CONFIRMED'),
      contract_no: 'SC-BUSINESS-ADD',
      item_no: 'ITEM-ADD',
      product_name: '追加产品',
      product_order_quantity: '100',
    }
    const returnedOrder = {
      ...orderFixture('CT-BUSINESS-RETURN', businessDateOffset(-2), 'COMPLETED'),
      contract_no: 'SC-BUSINESS-RETURN',
      item_no: 'ITEM-RETURN',
      product_name: '退单产品',
      product_order_quantity: '100',
    }
    const weeklyBatch = {
      id: 'CIB-BUSINESS-1', factory_id: 'huaxing', import_type: 'WEEKLY_SCHEDULE',
      original_filename: '业务接单员-第35周排期.xlsx', source_sha256: 'business-sha', import_profile: '', content_type: 'application/xlsx',
      source_size_bytes: 2048, status: 'REQUIRES_REVIEW', imported_by: 'sales-clerk', imported_by_name: '业务接单员-小陈',
      created_at: '2026-08-29T09:30:00+08:00', duplicate: false,
      parse_summary: { row_count: 3, matched_count: 0, issue_count: 3, rows: [
        { source_sheet: '排期', source_row: 2, reference: 'SC-BUSINESS-MISSING', customer_code: 'DICKIE', customer_name: 'Dickie', item_no: 'ITEM-MISSING', product_name: '漏单产品', quantity: 120, match_status: 'MISSING_ORDER', suggestion: '未找到正式纸箱订单，仅生成异常待办' },
        { source_sheet: '排期', source_row: 3, reference: 'SC-BUSINESS-ADD', contract_no: 'SC-BUSINESS-ADD', customer_code: 'DICKIE', customer_name: 'Dickie', item_no: 'ITEM-ADD', product_name: '追加产品', quantity: 160, match_status: 'QUANTITY_MISMATCH', order_id: increasedOrder.id, order_no: increasedOrder.order_no, order_status: 'CONFIRMED', suggestion: '排期数量 160 与订单数量 100 不一致，请人工确认' },
        { source_sheet: '排期', source_row: 4, reference: 'SC-BUSINESS-RETURN', contract_no: 'SC-BUSINESS-RETURN', customer_code: 'DICKIE', customer_name: 'Dickie', item_no: 'ITEM-RETURN', product_name: '退单产品', quantity: 0, match_status: 'QUANTITY_MISMATCH', order_id: returnedOrder.id, order_no: returnedOrder.order_no, order_status: 'COMPLETED', suggestion: '客户排期已取消，请核对退单' },
      ] },
    }
    const exception = (id: string, category: string, contractNo: string, itemNo: string, createdAt: string) => ({
      id: `ID-${id}`, factory_id: 'huaxing', exception_no: id, source_type: 'WEEKLY_SCHEDULE', source_id: weeklyBatch.id,
      category, severity: category === 'MISSING_ORDER' ? 'HIGH' : 'MEDIUM', customer_code: 'DICKIE', customer_name: 'Dickie',
      contract_no: contractNo, item_no: itemNo, title: category === 'MISSING_ORDER' ? '周排期未找到正式纸箱订单' : '排期数量与纸箱订单数量不一致',
      description: '请人工复核业务排期', owner_department: '纸箱下单', status: 'OPEN', resolution_note: '', revision: 1,
      created_at: createdAt, updated_at: createdAt,
    })

    cartonApiMock.listCustomers.mockResolvedValue([{
      id: 'CUS-DICKIE', factory_id: 'huaxing', customer_code: 'DICKIE', customer_name: 'Dickie', country_region: '',
      contact_name: '', contact_phone: '', note: '', status: 'ACTIVE', revision: 1, created_by: 'admin', created_by_name: '管理员',
      updated_by: 'admin', updated_by_name: '管理员', created_at: '2026-08-01T08:00:00+08:00', updated_at: '2026-08-01T08:00:00+08:00',
    }])
    cartonApiMock.listOrders.mockResolvedValue([increasedOrder, returnedOrder])
    cartonApiMock.listMovements.mockResolvedValue([])
    cartonApiMock.listInventoryBalances.mockResolvedValue([])
    cartonApiMock.listClosings.mockResolvedValue([])
    cartonApiMock.listExceptions.mockResolvedValue([
      exception('EX-MISSING', 'MISSING_ORDER', 'SC-BUSINESS-MISSING', 'ITEM-MISSING', '2026-08-29T09:31:00+08:00'),
      exception('EX-INCREASE', 'QUANTITY_MISMATCH', 'SC-BUSINESS-ADD', 'ITEM-ADD', '2026-08-29T09:32:00+08:00'),
      exception('EX-DECREASE', 'QUANTITY_MISMATCH', 'SC-BUSINESS-RETURN', 'ITEM-RETURN', '2026-08-29T09:33:00+08:00'),
    ])
    cartonApiMock.listImports.mockImplementation(async (_factory: string, type: string) => type === 'WEEKLY_SCHEDULE' ? [weeklyBatch] : [])

    const wrapper = mountView('business-alerts')
    await flushPromises()
    const panel = wrapper.get('[data-testid="business-order-collaboration-panel"]')
    expect(panel.text()).not.toContain('业务下单协同面板')
    expect(panel.text()).toContain('业务接单员-小陈')
    expect(panel.text()).toContain('业务接单员-第35周排期.xlsx')
    expect(panel.text()).toContain('交期待确认')
    expect(panel.text()).not.toContain('疑似漏单')
    expect(panel.text()).toContain('订单增加')
    expect(panel.text()).toContain('订单减少 / 退单')
    expect(panel.text()).toContain('订单 100 → 排期 160 （+60）')

    await panel.get('button[aria-label="处理数量变化 EX-INCREASE"]').trigger('click')
    await flushPromises()
    expect(wrapper.get('input[aria-label="追加订单数量"]').element.value).toBe('60')
    expect(wrapper.get('textarea[aria-label="追加订单原因"]').element.value).toContain('EX-INCREASE')
    await wrapper.get('button[aria-label="关闭追加订单"]').trigger('click')

    await panel.get('button[aria-label="按提醒新建 EX-MISSING"]').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('新建纸箱订单')
    expect(wrapper.get('input[aria-label="合同号"]').element.value).toBe('SC-BUSINESS-MISSING')
    expect(wrapper.get('input[aria-label="货号"]').element.value).toBe('ITEM-MISSING')
    expect(wrapper.get('input[aria-label="订单数量"]').element.value).toBe('120')
    expect(wrapper.get('textarea[aria-label="订单备注"]').element.value).toContain('EX-MISSING')
    await wrapper.get('button[aria-label="关闭新建订单"]').trigger('click')

    await panel.get('button[aria-label="处理数量变化 EX-DECREASE"]').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('当前没有可直接减少的未入库量')
    expect(wrapper.find('textarea[aria-label="订单取消退单原因"]').exists()).toBe(false)
  })

  it('surfaces an ordered business cancellation as a review action on the business reminder tab', async () => {
    routerReplaceMock.mockImplementation(async (target: { query: Record<string, string> }) => { Object.assign(routeState.query, target.query) })
    mockReceiptWorkspace([])
    cartonApiMock.listImports.mockImplementation(async (_factory: string, type: string) => type === 'WEEKLY_SCHEDULE' ? [{
      id: 'BATCH-CANCELLED', import_type: 'WEEKLY_SCHEDULE', status: 'REQUIRES_REVIEW',
      original_filename: '客户排期.xlsx', created_at: '2026-09-25T09:00:00+08:00', parse_summary: { rows: [{
        source_sheet: 'ITEM表', source_row: 12, customer_name: 'Dickie', source_customer_name: 'Dickie',
        contract_no: '53135', item_no: '100', quantity: 10, order_type: '正单',
        schedule_section: 'CANCELLED', schedule_change: 'CANCELLED_AFTER_ORDER', schedule_identity: 'KEY-CANCELLED',
        match_status: 'REVIEW_REQUIRED', suggestion: '请核实已下单后退单',
      }] },
    }] : [])
    cartonApiMock.listExceptions.mockResolvedValue([{
      id: 'ID-CANCELLED', factory_id: 'huaxing', exception_no: 'EX-CANCELLED',
      source_type: 'WEEKLY_SCHEDULE', source_id: 'BATCH-CANCELLED', category: 'SCHEDULE_CANCELLED_AFTER_ORDER',
      severity: 'HIGH', customer_code: 'DICKIE', customer_name: 'Dickie', contract_no: '53135', item_no: '100',
      title: '已下单业务订单转入取消单区', description: '请人工核实', owner_department: '纸箱下单',
      status: 'OPEN', resolution_note: '', revision: 1, created_at: '2026-09-25T09:00:00+08:00', updated_at: '2026-09-25T09:00:00+08:00',
    }])
    const wrapper = mountView('business-alerts'); await flushPromises()
    const panel = wrapper.get('[data-testid="business-order-collaboration-panel"]')
    expect(panel.text()).toContain('已下单后退单')
    expect(panel.text()).not.toContain('开始处理')
    expect(wrapper.text()).not.toContain('已下单业务订单转入取消单区')
    await panel.get('button[aria-label="核实退单 EX-CANCELLED"]').trigger('click')
    await flushPromises()
    expect(routeState.query.tab).toBe('exceptions')
    expect(wrapper.text()).toContain('已下单业务订单转入取消单区')
    wrapper.unmount()
  })

  it('replaces missing-order processing with a persisted ordered mark while keeping cancellation alerts', async () => {
    mockReceiptWorkspace([])
    const pending = pendingScheduleFixture('SC-BOARD-MARK')
    const cancelled = pendingScheduleFixture('SC-BOARD-CANCELLED', 5, {
      schedule_section: 'CANCELLED', schedule_change: 'CANCELLED_AFTER_ORDER', manual_ordered: true,
    })
    const batch = mockWeeklySchedule([pending, cancelled])
    cartonApiMock.listExceptions.mockResolvedValue([pending, cancelled].map((row, index) => ({
      id: `ID-BOARD-${index}`, factory_id: 'huaxing', exception_no: `EX-BOARD-${index}`,
      source_type: 'WEEKLY_SCHEDULE', source_id: batch.id, category: index ? 'SCHEDULE_CANCELLED_AFTER_ORDER' : 'MISSING_ORDER',
      severity: 'HIGH', customer_code: 'DICKIE', customer_name: 'Dickie', contract_no: row.contract_no, item_no: row.item_no,
      title: index ? '已下单后退单' : '待下单', description: '请核实', owner_department: '纸箱下单',
      status: 'OPEN', resolution_note: '', revision: 1, created_at: batch.created_at, updated_at: batch.created_at,
    })))
    cartonApiMock.setScheduleOrderMarks.mockResolvedValue({ items: [{ identity: pending.schedule_identity, marked: true, demand_snapshot: scheduleDemandSnapshot(pending) }], changed_count: 1 })
    const wrapper = mountView('business-alerts'); await flushPromises()
    const panel = wrapper.get('[data-testid="business-order-collaboration-panel"]')
    expect(panel.text()).not.toContain('开始处理')
    await panel.get('[aria-label="标记提醒已下单 EX-BOARD-0"]').trigger('click'); await flushPromises()
    expect(cartonApiMock.setScheduleOrderMarks).toHaveBeenCalledWith('huaxing', batch.id, [{ source_sheet: 'ITEM表', source_row: 4 }], true)
    expect(panel.text()).not.toContain('SC-BOARD-MARK')
    expect(panel.text()).toContain('SC-BOARD-CANCELLED')
    expect(panel.text()).toContain('已下单后退单')
    expect(cartonApiMock.updateException).not.toHaveBeenCalled()
    expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('shows persisted receipt history and filters it with the receipt search', async () => {
    cartonApiMock.listCustomers.mockResolvedValue([{ customer_code: 'DICKIE', customer_name: 'Dickie', status: 'ACTIVE' }])
    cartonApiMock.listOrders.mockResolvedValue([])
    cartonApiMock.listMovements.mockResolvedValue([])
    cartonApiMock.listInventoryBalances.mockResolvedValue([])
    cartonApiMock.listClosings.mockResolvedValue([])
    cartonApiMock.listExceptions.mockResolvedValue([])
    cartonApiMock.listReceipts.mockResolvedValue([{
      id: 'CTR-1', factory_id: 'huaxing', receipt_no: 'RC-260811-001', delivery_note_no: 'DN-260811-001',
      delivery_date: '2026-08-11', supplier_id: 'SUP-1', supplier_name: '河源东康纸品有限公司', import_batch_id: null,
      status: 'POSTED', note: '', revision: 2, created_by: 'keeper', created_by_name: '仓管员',
      confirmed_by: 'keeper', confirmed_by_name: '仓管员', created_at: '2026-08-11T09:00:00+08:00',
      updated_at: '2026-08-11T09:05:00+08:00', confirmed_at: '2026-08-11T09:05:00+08:00',
      lines: [{ id: 'CRL-1', line_no: 1, order_line_id: 'LINE-1', customer_code: 'DICKIE', customer_name: 'Dickie',
        contract_no: 'SC-HISTORY-001', item_no: 'ITEM-HISTORY-001', packaging_type: '外箱', paper_quality: 'A33+B',
        specification: '12*11*5', delivered_quantity: '50', received_quantity: '50', damaged_quantity: '0',
        rejected_quantity: '0', unusable_quantity: '0', effective_quantity: '50', unit: '个', unit_price: '3.46',
        currency: 'HKD', location: 'A-01', feedback_note: '' }],
    }])

    const wrapper = mountView('receipts')
    await flushPromises()
    await findButton(wrapper, '收料历史').trigger('click'); await flushPromises()
    expect(wrapper.text()).toContain('收料历史台账')
    expect(wrapper.text()).toContain('DN-260811-001')
    expect(wrapper.get('table[aria-label="收料历史台账摘要"]').text()).not.toContain('RC-260811-001')
    expect(wrapper.get('table[aria-label="收料历史台账摘要"]').text()).toContain('历史未记录')
    expect(wrapper.text()).toContain('SC-HISTORY-001')
    await wrapper.get('input[placeholder="搜索合同 / PO / 货号 / 单据..."]').setValue('ITEM-HISTORY-001'); await flushPromises()
    expect(wrapper.text()).toContain('DN-260811-001')
    expect(cartonApiMock.receiptHistory).toHaveBeenLastCalledWith('huaxing', expect.objectContaining({ search: 'ITEM-HISTORY-001' }))
  })
  it('opens supplier receipt reversal with the fresh revision and discards a response across a factory round trip', async () => {
    mockReceiptWorkspace([])
    authStoreMock.can.mockImplementation((permission?: string, factory?: string, department?: string) => {
      if (permission === 'carton_procurement:receipt_write' || permission === 'carton_procurement:inventory_write') {
        return factory === 'huaxing' && department === 'pmc-warehouse'
      }
      return true
    })
    const doc = { id: 'CTR-SUPPLIER', factory_id: 'huaxing', receipt_no: 'RC-SUPPLIER', delivery_note_no: 'DN-SUPPLIER',
      status: 'POSTED', revision: 9, lines: [] }
    cartonApiMock.listReceipts.mockResolvedValue([doc])
    const wrapper = mountView('receipts'); await flushPromises()
    routeState.query.receipt_page = 'supplier'; await flushPromises()
    const child = () => wrapper.findComponent({ name: 'CartonSupplierReceiving' })
    child().vm.$emit('reverse', doc.id); await flushPromises()
    expect(wrapper.get('form[aria-label="收料纠错确认"]').text()).toContain('RC-SUPPLIER')
    expect(cartonApiMock.reverseReceipt).not.toHaveBeenCalled()
    await findButton(wrapper, '取消').trigger('click')
    let finish: (rows: object[]) => void = () => {}
    cartonApiMock.listReceipts.mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
    child().vm.$emit('reverse', doc.id); await flushPromises()
    routeState.query.factory = 'huakang-a'; await flushPromises()
    routeState.query.factory = 'huaxing'; await flushPromises()
    finish([doc]); await flushPromises()
    expect(wrapper.find('form[aria-label="收料纠错确认"]').exists()).toBe(false)
    expect(cartonApiMock.reverseReceipt).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('opens inventory cost verification for the exact unpriced receipt line', async () => {
    mockReceiptWorkspace([])
    const line = { id: 'CRL-PRICE', source_type: 'REGULAR', contract_no: 'C-PRICE', item_no: 'PRICE-ITEM',
      packaging_type: '外箱', paper_quality: 'A33', specification: '1*1*1', delivered_quantity: '10',
      received_quantity: '10', damaged_quantity: '0', rejected_quantity: '0', unusable_quantity: '0',
      effective_quantity: '10', unit: '个', unit_price: '0', currency: 'CNY', zero_price_kind: 'PENDING',
      pending_cost_movement_id: 'EXACT-MOVEMENT' }
    const doc = { id: 'CTR-PRICE', factory_id: 'huaxing', receipt_no: 'RC-PRICE', delivery_note_no: 'DN-PRICE',
      status: 'POSTED', revision: 1, delivery_date: '2026-08-11', lines: [line, {
        ...line, id: 'CRL-FREE', item_no: 'FREE-ITEM', zero_price_kind: 'FREE', pending_cost_movement_id: null,
      }] }
    cartonApiMock.listReceipts.mockResolvedValue([doc])
    cartonApiMock.receiptDetail.mockResolvedValue(doc)
    cartonApiMock.confirmInventoryPrice.mockResolvedValue(undefined)
    const wrapper = mountView('receipts', { CartonPriceCorrectionDialog: true }); await flushPromises()
    await findButton(wrapper, '收料历史').trigger('click'); await flushPromises()
    await wrapper.get('button[aria-label="查看收料单 RC-PRICE"]').trigger('click'); await flushPromises()
    await wrapper.get('[aria-label="核价 / 改价 CRL-PRICE"]').trigger('click')
    await flushPromises()
    expect(wrapper.findComponent(CartonPriceCorrectionDialog).props()).toMatchObject({ open: true, receiptLineId: 'CRL-PRICE' })
    expect(cartonApiMock.confirmInventoryPrice).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('filters receipt history and permits whole-document reversal without a reason, then permits reentry', async () => {
    mockReceiptWorkspace([])
    const doc = {
      id: 'CTR-FIX', factory_id: 'huaxing', receipt_no: 'RC-FIX', delivery_note_no: 'DN-FIX',
      supplier_id: 'ORIGINAL-SUPPLIER', supplier_name: '原供应商',
      delivery_date: '2026-08-11', acceptance_date: '2026-08-12', status: 'POSTED', revision: 2, note: '',
      created_by_name: '仓管', created_at: '2026-08-11T09:00:00', confirmed_at: '2026-08-11T10:00:00',
      lines: [{ id: 'CRL-FIX', source_type: 'AD_HOC', order_line_id: null, customer_code: 'DICKIE', customer_name: 'Dickie',
        contract_no: 'C-FIX', item_no: 'ITEM-FIX', packaging_type: '外箱', paper_quality: 'A33', specification: '1*1*1',
        delivered_quantity: '12', received_quantity: '10', damaged_quantity: '0', rejected_quantity: '0', unusable_quantity: '0',
        effective_quantity: '10', unit: '个', unit_price: '2.5', currency: 'CNY', location: 'A-01' }],
    }
    cartonApiMock.listReceipts.mockResolvedValue([doc])
    cartonApiMock.listCustomers.mockResolvedValue([{ customer_code: 'DICKIE', customer_name: 'Dickie', status: 'ACTIVE' }])
    const wrapper = mountView('receipts')
    await flushPromises()
    await findButton(wrapper, '收料历史').trigger('click'); await flushPromises()
    const search = wrapper.get('input[placeholder="搜索合同 / PO / 货号 / 单据..."]')
    await search.setValue('not-matching'); await flushPromises()
    expect(wrapper.text()).toContain('没有符合条件的收料历史')
    await search.setValue('C-FIX'); await flushPromises()
    expect(wrapper.text()).toContain('DN-FIX')
    await wrapper.get('select[aria-label="收料历史状态"]').setValue('PENDING_CONFIRMATION'); await flushPromises()
    expect(wrapper.text()).toContain('没有符合条件的收料历史')
    await findButton(wrapper, '清空筛选').trigger('click'); await flushPromises()
    await wrapper.get('button[aria-label="收料历史验收日期范围"]').trigger('click')
    await clickCalendarDate(wrapper, '2026-08-12')
    await clickCalendarDate(wrapper, '2026-08-12')
    expect(wrapper.text()).toContain('DN-FIX')
    await wrapper.get('[aria-label="收料历史日期口径"]').setValue('DELIVERY'); await flushPromises()
    expect(wrapper.text()).toContain('没有符合条件的收料历史')
    await findButton(wrapper, '清空筛选').trigger('click'); await flushPromises()
    const detail = wrapper.get('button[aria-label="查看收料单 RC-FIX"]')
    expect(detail.text()).toBe('明细')
    expect(wrapper.find('button[aria-label="更正收料单 RC-FIX"]').exists()).toBe(true)
    expect(wrapper.find('button[aria-label="收料单 RC-FIX 更多操作"]').exists()).toBe(false)
    expect(cartonApiMock.receiptDetail).not.toHaveBeenCalled()
    await detail.trigger('click'); await flushPromises()
    expect(wrapper.get('[aria-label="收料整单明细"]').text()).toContain('2.5')
    expect(wrapper.get('[data-testid="receipt-detail-overlay"]').text()).toContain('实际验收日期 2026-08-12')
    expect(wrapper.get('[data-testid="receipt-detail-overlay"] [role="dialog"]').attributes('aria-modal')).toBe('true')
    expect(wrapper.get('[data-testid="receipt-detail-overlay"]').findAll('input')).toHaveLength(0)
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))
    await flushPromises()
    expect(wrapper.find('[data-testid="receipt-detail-overlay"]').exists()).toBe(false)
    expect(cartonApiMock.createReceipt).not.toHaveBeenCalled()
    expect(cartonApiMock.confirmReceipt).not.toHaveBeenCalled()
    expect(wrapper.get('button[aria-label="更正收料单 RC-FIX"]').text()).toBe('冲销')
    await wrapper.get('button[aria-label="更正收料单 RC-FIX"]').trigger('click'); await flushPromises()
    expect(wrapper.get<HTMLTextAreaElement>('textarea[aria-label="收料纠错原因"]').element.value).toBe('')
    expect(wrapper.get('form[aria-label="收料纠错确认"]').text()).toContain('冲销原因（选填）')
    cartonApiMock.reverseReceipt.mockRejectedValueOnce(new Error('库存不足'))
    await wrapper.get('form[aria-label="收料纠错确认"]').trigger('submit')
    await flushPromises()
    expect(wrapper.get('form[aria-label="收料纠错确认"]').text()).toContain('库存不足')
    const reversed = { ...doc, status: 'REVERSED', revision: 3 }
    cartonApiMock.reverseReceipt.mockResolvedValueOnce(reversed)
    cartonApiMock.listReceipts.mockResolvedValue([reversed])
    await wrapper.get('form[aria-label="收料纠错确认"]').trigger('submit')
    await flushPromises()
    expect(cartonApiMock.reverseReceipt).toHaveBeenLastCalledWith('huaxing', 'CTR-FIX', 2, '')
    expect(wrapper.find('form[aria-label="收料纠错确认"]').exists()).toBe(false)
    await findButton(wrapper, '重新登记').trigger('click'); await flushPromises()
    expect(wrapper.get<HTMLInputElement>('input[aria-label="人工送货单号"]').element.value).toBe('DN-FIX-更正-RC-FIX')
    expect(wrapper.get<HTMLInputElement>('input[aria-label="HISTORY-CRL-FIX 实收"]').element.value).toBe('10')
    expect(wrapper.get('input[aria-label="HISTORY-CRL-FIX 单价"]').attributes('disabled')).toBeUndefined()
    expect(wrapper.text()).toContain('更正原收料单 RC-FIX')
    expect(wrapper.get<HTMLInputElement>('input[aria-label="实际验收日期"]').element.value).toBe('2026-08-12')
    wrapper.findComponent({ name: 'CartonReceiptAllocations' }).vm.$emit('update:modelValue', [{ location_id: 'LOC-A', quantity: 10 }])
    cartonApiMock.createReceipt.mockResolvedValue({ ...reversed, id: 'REPLACEMENT', receipt_no: 'RC-REPLACEMENT', status: 'POSTED' })
    await findButton(wrapper, '确认入库').trigger('click'); await flushPromises()
    expect(cartonApiMock.createReceipt).toHaveBeenCalledWith(expect.objectContaining({ legacy_correction_receipt_id: 'CTR-FIX', supplier_id: 'ORIGINAL-SUPPLIER', lines: [expect.objectContaining({ delivered_quantity: 12, received_quantity: 10 })] }))
    wrapper.unmount()
  })

  it('separates review from final locking and requires a supervisor confirmation and unlock reason', async () => {
    mockReceiptWorkspace([])
    const row = { id: 'CLOSE-STEPS', factory_id: 'huaxing', customer_code: 'DICKIE', customer_name: 'Dickie',
      period: businessDateOffset(0).slice(0, 7), status: 'CONFIRMED', revision: 3, currency: 'CNY',
      opening_quantity: '0', inbound_quantity: '10', outbound_quantity: '0', adjustment_quantity: '0',
      ending_quantity: '10', ending_amount: '20', snapshot_stale: false, pricing_issues: [] }
    cartonApiMock.listClosings.mockResolvedValue([row])
    const current = mountView('closing')
    await flushPromises()
    expect(findButton(current, '最终锁账').attributes('disabled')).toBeDefined()
    expect(current.text()).toContain('月份尚未结束，可继续正常收发货')
    current.unmount()
    const past = { ...row, period: businessDateOffset(-40).slice(0, 7) }
    cartonApiMock.listClosings.mockResolvedValue([past])
    const wrapper = mountView('closing')
    await flushPromises()
    await findButton(wrapper, '最终锁账').trigger('click')
    expect(cartonApiMock.updateClosingStatus).not.toHaveBeenCalled()
    expect(wrapper.get('form[aria-label="月结最终操作确认"]').text()).toContain('最终锁账后')
    cartonApiMock.updateClosingStatus.mockResolvedValue({ ...past, status: 'LOCKED', revision: 4 })
    await wrapper.get('form[aria-label="月结最终操作确认"]').trigger('submit')
    await flushPromises()
    expect(cartonApiMock.updateClosingStatus).toHaveBeenCalledWith('huaxing', past, 'LOCKED')
    await findButton(wrapper, '解锁重核').trigger('click')
    await wrapper.get('form[aria-label="月结最终操作确认"]').trigger('submit')
    expect(cartonApiMock.unlockClosing).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('请填写至少 4 个字的解锁原因')
    await wrapper.get('textarea[aria-label="月结解锁原因"]').setValue('月份未结束，误锁账')
    cartonApiMock.unlockClosing.mockResolvedValue({ ...past, status: 'DRAFT', revision: 5 })
    await wrapper.get('form[aria-label="月结最终操作确认"]').trigger('submit')
    await flushPromises()
    expect(cartonApiMock.unlockClosing).toHaveBeenCalledWith('huaxing', expect.objectContaining({ revision: 4 }), '月份未结束，误锁账')
    expect(wrapper.text()).toContain('已解锁并退回草稿')
    expect(findButton(wrapper, '提交核对').attributes('disabled')).toBeUndefined()
  })

  it('lets warehouse users review but reserves final lock and unlock for supervisors', async () => {
    mockReceiptWorkspace([])
    authStoreMock.can.mockImplementation((permission?: string) => permission !== 'carton_procurement:order_adjust')
    cartonApiMock.listClosings.mockResolvedValue([
      { id: 'PENDING', period: '2026-08', status: 'PENDING', revision: 2, customer_name: 'Dickie', currency: 'CNY', pricing_issues: [] },
      { id: 'CONFIRMED', period: '2026-08', status: 'CONFIRMED', revision: 3, customer_name: 'Dickie', currency: 'HKD', pricing_issues: [] },
      { id: 'LOCKED', period: '2026-07', status: 'LOCKED', revision: 4, customer_name: 'Dickie', currency: 'CNY', pricing_issues: [] },
    ])
    const wrapper = mountView('closing')
    await flushPromises()
    expect(findButton(wrapper, '核对确认').attributes('disabled')).toBeUndefined()
    expect(findButton(wrapper, '最终锁账').attributes('disabled')).toBeDefined()
    expect(wrapper.text()).not.toContain('解锁重核')
    expect(wrapper.text()).toContain('最终锁账须由有权限的主管执行')
  })

  it('renders schedule pages of 50 rows from the lightweight order index', async () => {
    mockReceiptWorkspace([])
    mockWeeklySchedule(Array.from({ length: 101 }, (_, i) => pendingScheduleFixture(`LARGE-${i}`, i + 4)))
    const wrapper = mountView('weekly-check'); await flushPromises()
    expect(wrapper.findAll('.weekly-schedule-table tbody tr')).toHaveLength(50)
    expect(cartonApiMock.scheduleOrders).toHaveBeenCalledWith('huaxing')
    expect(cartonApiMock.listReceipts).not.toHaveBeenCalled()
    await wrapper.get('[aria-label="排期下一页"]').trigger('click')
    expect(wrapper.findAll('.weekly-schedule-table tbody tr')).toHaveLength(50)
    await wrapper.get('[aria-label="排期下一页"]').trigger('click')
    expect(wrapper.findAll('.weekly-schedule-table tbody tr')).toHaveLength(1)
    wrapper.unmount()
  })

  it('does not replace a newer schedule detail with an older response', async () => {
    const orders = ['DETAIL-A', 'DETAIL-B'].map(number => ({ ...orderFixture(number, businessDateOffset(3)),
      item_no: 'ITEM-SCHEDULE', customer_po: `PO-SC-${number}` }))
    mockReceiptWorkspace(orders)
    mockWeeklySchedule(orders.map((order, i) => pendingScheduleFixture(order.contract_no, i + 4,
      { order_id: order.id, match_status: 'MATCHED' })))
    let resolveA!: (rows: typeof orders) => void
    cartonApiMock.selectedOrders.mockImplementation((_factory: string, numbers: string[]) => numbers[0] === 'DETAIL-A'
      ? new Promise(resolve => { resolveA = resolve }) : Promise.resolve([orders[1]]))
    const wrapper = mountView('weekly-check'); await flushPromises()
    await wrapper.get('[data-schedule-action="SC-DETAIL-A ITEM-SCHEDULE"]').trigger('click')
    await wrapper.get('[data-schedule-action="SC-DETAIL-B ITEM-SCHEDULE"]').trigger('click'); await flushPromises()
    expect(wrapper.get('[data-testid="order-detail-overlay"]').text()).toContain('DETAIL-B')
    resolveA([orders[0]!]); await flushPromises()
    expect(wrapper.get('[data-testid="order-detail-overlay"]').text()).toContain('DETAIL-B')
    expect(wrapper.get('[data-testid="order-detail-overlay"]').text()).not.toContain('DETAIL-A')
    wrapper.unmount()
  })

  it('schedule supplier shortcut reads the linked order and opens confirmation without sending or changing pages', async () => {
    const order = { ...orderFixture('SEND-SCHEDULE', businessDateOffset(3)), item_no: 'ITEM-SCHEDULE', customer_po: 'PO-SC-SEND-SCHEDULE' }
    mockReceiptWorkspace([order])
    mockWeeklySchedule([pendingScheduleFixture(order.contract_no, 4, { order_id: order.id, match_status: 'MATCHED' })])
    const wrapper = mountView('weekly-check', { CartonOrderActionDialog: true, Teleport: true })
    try {
      await flushPromises()
      await wrapper.get('[aria-label="全部排期"]').trigger('click')
      await wrapper.get('[aria-label="发送排期订单 SC-SEND-SCHEDULE 给供应商"]').trigger('click')
      await flushPromises()
      expect(cartonApiMock.selectedOrders).toHaveBeenCalledWith('huaxing', ['SEND-SCHEDULE'])
      expect(wrapper.getComponent({ name: 'CartonOrderActionDialog' }).props('title')).toBe('发送订单 SEND-SCHEDULE 给供应商')
      expect(cartonApiMock.submitOrderToSupplier).not.toHaveBeenCalled()
      expect(cartonApiMock.bulkSubmitOrdersToSupplier).not.toHaveBeenCalled()
      expect(routeState.query.tab).toBe('weekly-check')
      expect(routerReplaceMock).not.toHaveBeenCalled()
      expect(wrapper.find('[data-testid="order-form-overlay"]').exists()).toBe(false)
    } finally { wrapper.unmount() }
  })

  it.each(['issued', 'ambiguous', 'permission'] as const)('schedule supplier shortcut is absent for %s orders', async reason => {
    const order = { ...orderFixture('SEND-SCHEDULE', businessDateOffset(3), reason === 'issued' ? 'PENDING_SUPPLIER' : 'CONFIRMED'), item_no: 'ITEM-SCHEDULE', customer_po: 'PO-SC-SEND-SCHEDULE' }
    mockReceiptWorkspace(reason === 'ambiguous' ? [order, { ...order, id: 'OTHER-SCHEDULE-ORDER', order_no: 'OTHER-SCHEDULE-ORDER' }] : [order])
    mockWeeklySchedule([pendingScheduleFixture(order.contract_no)])
    if (reason === 'permission') authStoreMock.can.mockImplementation((permission: string) => permission !== 'carton_procurement:order_write')
    const wrapper = mountView('weekly-check', { CartonOrderActionDialog: true, Teleport: true })
    try {
      await flushPromises()
      await wrapper.get('[aria-label="全部排期"]').trigger('click')
      expect(wrapper.get('table.weekly-schedule-table').text()).toContain('SC-SEND-SCHEDULE')
      expect(wrapper.find('[aria-label="发送排期订单 SC-SEND-SCHEDULE 给供应商"]').exists()).toBe(false)
      expect(cartonApiMock.submitOrderToSupplier).not.toHaveBeenCalled()
    } finally { wrapper.unmount() }
  })

  it.each(['read-error', 'issued', 'wrong-factory'] as const)('schedule supplier shortcut refuses a fresh %s response', async reason => {
    const order = { ...orderFixture('SEND-SCHEDULE', businessDateOffset(3)), item_no: 'ITEM-SCHEDULE', customer_po: 'PO-SC-SEND-SCHEDULE' }
    mockReceiptWorkspace([order])
    mockWeeklySchedule([pendingScheduleFixture(order.contract_no, 4, { order_id: order.id })])
    const wrapper = mountView('weekly-check', { CartonOrderActionDialog: true, Teleport: true })
    try {
      await flushPromises()
      await wrapper.get('[aria-label="全部排期"]').trigger('click')
      if (reason === 'read-error') cartonApiMock.selectedOrders.mockRejectedValueOnce(new Error('读取订单失败测试'))
      else cartonApiMock.selectedOrders.mockResolvedValueOnce([{ ...order, ...(reason === 'issued' ? { status: 'PENDING_SUPPLIER' } : { factory_id: 'huadeng' }) }])
      await wrapper.get('[aria-label="发送排期订单 SC-SEND-SCHEDULE 给供应商"]').trigger('click')
      await flushPromises()
      expect(wrapper.findComponent({ name: 'CartonOrderActionDialog' }).exists()).toBe(false)
      expect(wrapper.findComponent(CartonActionNotice).text()).toContain(reason === 'read-error' ? '读取订单失败测试' : '订单状态或权限已变化')
      expect(cartonApiMock.submitOrderToSupplier).not.toHaveBeenCalled()
      expect(routeState.query.tab).toBe('weekly-check')
    } finally { wrapper.unmount() }
  })

  it.each(['factory', 'viewer', 'permission', 'mode', 'customer-scope', 'leave-and-return'] as const)('schedule supplier shortcut discards an in-flight response after %s changes', async context => {
    const order = { ...orderFixture('SEND-SCHEDULE', businessDateOffset(3)), item_no: 'ITEM-SCHEDULE', customer_po: 'PO-SC-SEND-SCHEDULE' }
    mockReceiptWorkspace([order])
    mockWeeklySchedule([pendingScheduleFixture(order.contract_no, 4, { order_id: order.id })])
    const wrapper = mountView('weekly-check', { CartonOrderActionDialog: true, Teleport: true })
    let resolve!: (orders: typeof order[]) => void
    try {
      await flushPromises()
      await wrapper.get('[aria-label="全部排期"]').trigger('click')
      cartonApiMock.selectedOrders.mockReturnValueOnce(new Promise(done => { resolve = done }))
      await wrapper.get('[aria-label="发送排期订单 SC-SEND-SCHEDULE 给供应商"]').trigger('click')
      if (context === 'factory') routeState.query.factory = 'huadeng'
      else if (context === 'viewer') authStoreState.currentUser = { id: 'NEXT-SCHEDULE-USER', identity: { employment_epoch: 2 } }
      else if (context === 'mode') await findButton(wrapper, '下周查货提醒').trigger('click')
      else if (context === 'customer-scope') (wrapper.vm as unknown as { customerViewScope: 'OWN' | 'ALL' }).customerViewScope = 'ALL'
      else if (context === 'leave-and-return') {
        routeState.query.tab = 'orders'; await flushPromises()
        routeState.query.tab = 'weekly-check'; await flushPromises()
      }
      else {
        authStoreMock.can.mockImplementation((permission: string) => permission !== 'carton_procurement:order_write')
        authStoreState.authorizationVersion++
      }
      await flushPromises()
      resolve([order]); await flushPromises()
      expect(wrapper.findComponent({ name: 'CartonOrderActionDialog' }).exists()).toBe(false)
      expect(cartonApiMock.submitOrderToSupplier).not.toHaveBeenCalled()
      expect(cartonApiMock.bulkSubmitOrdersToSupplier).not.toHaveBeenCalled()
    } finally { wrapper.unmount() }
  })

  it('schedule supplier shortcut keeps a new request busy when an abandoned request finishes', async () => {
    const order = { ...orderFixture('SEND-SCHEDULE', businessDateOffset(3)), item_no: 'ITEM-SCHEDULE', customer_po: 'PO-SC-SEND-SCHEDULE' }
    mockReceiptWorkspace([order])
    mockWeeklySchedule([pendingScheduleFixture(order.contract_no, 4, { order_id: order.id })])
    const wrapper = mountView('weekly-check', { CartonOrderActionDialog: true, Teleport: true })
    let resolveOld!: (orders: typeof order[]) => void
    let resolveNew!: (orders: typeof order[]) => void
    const sendSelector = '[aria-label="发送排期订单 SC-SEND-SCHEDULE 给供应商"]'
    try {
      await flushPromises()
      await wrapper.get('[aria-label="全部排期"]').trigger('click')
      cartonApiMock.selectedOrders.mockReturnValueOnce(new Promise(done => { resolveOld = done }))
      await wrapper.get(sendSelector).trigger('click')
      routeState.query.tab = 'orders'; await flushPromises()
      routeState.query.tab = 'weekly-check'; await flushPromises()
      await wrapper.get('[aria-label="全部排期"]').trigger('click')
      expect(wrapper.get<HTMLButtonElement>(sendSelector).element.disabled).toBe(false)
      cartonApiMock.selectedOrders.mockReturnValueOnce(new Promise(done => { resolveNew = done }))
      await wrapper.get(sendSelector).trigger('click')
      resolveOld([order]); await flushPromises()
      expect(wrapper.findComponent({ name: 'CartonOrderActionDialog' }).exists()).toBe(false)
      expect(wrapper.get<HTMLButtonElement>(sendSelector).element.disabled).toBe(true)
      expect(wrapper.get(sendSelector).text()).toContain('正在读取')
      resolveNew([order]); await flushPromises()
      expect(wrapper.getComponent({ name: 'CartonOrderActionDialog' }).props('title')).toBe('发送订单 SEND-SCHEDULE 给供应商')
      expect(cartonApiMock.submitOrderToSupplier).not.toHaveBeenCalled()
      expect(cartonApiMock.bulkSubmitOrdersToSupplier).not.toHaveBeenCalled()
    } finally { wrapper.unmount() }
  })

  it.each([
    { empty: false, fromReceipts: false },
    { empty: true, fromReceipts: false },
    { empty: false, fromReceipts: true },
  ])('keeps the first order read free of sample and out-of-scope rows (empty=$empty, fromReceipts=$fromReceipts)', async ({ empty, fromReceipts }) => {
    const order = orderFixture('CT-REAL-LEDGER', businessDateOffset(3))
    const receipt = orderFixture('CT-RECEIPT-ONLY', businessDateOffset(3), 'CONFIRMED')
    mockReceiptWorkspace(fromReceipts ? [receipt] : [])
    let finishRead!: () => void
    unifiedApiMock.ledger.mockImplementationOnce(async () => {
      await new Promise<void>(resolve => { finishRead = resolve })
      return { total: empty ? 0 : 1, can_create: false, items: empty ? [] : [{ kind: 'PURCHASE', order }] }
    })
    if (fromReceipts) routerReplaceMock.mockImplementation(async (target: { query: Record<string, string> }) => {
      Object.assign(routeState.query, target.query)
    })
    const wrapper = mountView(fromReceipts ? 'receipts' : 'orders')
    try {
      await flushPromises()
      if (fromReceipts) {
        expect(cartonApiMock.listOrders).toHaveBeenCalledWith('huaxing', expect.objectContaining({ receiving: true }))
        await findButton(wrapper, '订单管理').trigger('click')
        await flushPromises()
      }
      expect(wrapper.findAll('[data-order-no]')).toHaveLength(0)
      expect(wrapper.text()).toContain('正在读取订单台账')
      expect(wrapper.find('[aria-label="订单分页"]').exists()).toBe(false)
      finishRead()
      await flushPromises()
      expect(wrapper.findAll('[data-order-no]').map(row => row.attributes('data-order-no'))).toEqual(empty ? [] : [order.order_no])
      expect(wrapper.get('[aria-label="订单分页"]').text()).toContain(`共 ${empty ? 0 : 1} 张`)
      expect(wrapper.text().includes('没有符合当前筛选条件的订单')).toBe(empty)
    } finally { wrapper.unmount() }
  })

  it('loads 50 orders at a time and preserves a selected order across pages without loading other ledgers', async () => {
    mockReceiptWorkspace(Array.from({ length: 51 }, (_, i) => orderFixture(`PAGE-${i}`, businessDateOffset(i === 50 ? 8 : 3))))
    const wrapper = mountView('orders'); await flushPromises()
    expect(wrapper.findAll('[data-order-no]')).toHaveLength(50)
    expect(wrapper.get('[aria-label="按交期查看：后续交期"]').text()).toContain('1')
    expect(unifiedApiMock.ledger).toHaveBeenCalledWith('huaxing', expect.objectContaining({ due_filter: 'UPCOMING', limit: 1, offset: 0 }), expect.any(AbortSignal))
    expect(cartonApiMock.listReceipts).not.toHaveBeenCalled()
    expect(cartonApiMock.listMovements).not.toHaveBeenCalled()
    await wrapper.get('[aria-label="选择订单 PAGE-0"]').setValue(true)
    await wrapper.get('[aria-label="订单分页"]').findAll('button')[1]!.trigger('click'); await flushPromises()
    expect(wrapper.findAll('[data-order-no]')).toHaveLength(1)
    expect(wrapper.find('[data-order-no="PAGE-50"]').exists()).toBe(true)
    expect(wrapper.get('[aria-label="批量已选范围"]').text()).toContain('已选 1')
    expect(cartonApiMock.selectedOrders).toHaveBeenCalledWith('huaxing', ['PAGE-0'], expect.any(AbortSignal))
    await wrapper.get('[aria-label="订单分页"]').findAll('button')[0]!.trigger('click'); await flushPromises()
    expect(wrapper.get<HTMLInputElement>('[aria-label="选择订单 PAGE-0"]').element.checked).toBe(true)
    wrapper.unmount()
  })

  it('keeps hidden order selections explicit and supports product search and clearing', async () => {
    mockReceiptWorkspace([{ ...orderFixture('FILTER-A', businessDateOffset(3)), product_name: '消防车' }, orderFixture('FILTER-B', businessDateOffset(4))])
    const wrapper = mountView('orders'); await flushPromises()
    await wrapper.get('[aria-label="选择订单 FILTER-B"]').setValue(true)
    await wrapper.get('input[placeholder="搜索合同 / PO / 货号 / 单据..."]').setValue('消防车')
    expect(wrapper.find('[data-order-no="FILTER-A"]').exists()).toBe(true)
    expect(wrapper.find('[data-order-no="FILTER-B"]').exists()).toBe(false)
    expect(wrapper.get('[aria-label="批量已选范围"]').text()).toContain('其中 1 张不在当前筛选内')
    await wrapper.get('[aria-label="清空筛选"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('[data-order-no="FILTER-B"]').exists()).toBe(true)
    await findButton(wrapper, '清空选择').trigger('click')
    expect(wrapper.find('[aria-label="所选订单批量操作"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it('debounces order searches, cancels superseded reads, and avoids customer synchronization on a read-only refresh', async () => {
    mockReceiptWorkspace([orderFixture('SEARCH-A', businessDateOffset(3))])
    const wrapper = mountView('orders')
    try {
      await flushPromises(); vi.useFakeTimers()
      const syncs = cartonApiMock.synchronizeBusinessCustomers.mock.calls.length
      const calls = unifiedApiMock.ledger.mock.calls.length
      const previousSignal = unifiedApiMock.ledger.mock.calls.at(-1)![2] as AbortSignal
      await wrapper.get('[aria-label="顶部搜索"]').setValue('S')
      await wrapper.get('[aria-label="顶部搜索"]').setValue('SEA')
      await wrapper.get('[aria-label="顶部搜索"]').setValue('SEARCH-A')
      expect(unifiedApiMock.ledger).toHaveBeenCalledTimes(calls)
      await vi.advanceTimersByTimeAsync(251); await flushPromises()
      expect(unifiedApiMock.ledger).toHaveBeenCalledTimes(calls + 1)
      expect(previousSignal.aborted).toBe(true)
      expect(unifiedApiMock.ledger).toHaveBeenLastCalledWith('huaxing', expect.objectContaining({ search: 'SEARCH-A' }), expect.any(AbortSignal))
      expect(cartonApiMock.synchronizeBusinessCustomers).toHaveBeenCalledTimes(syncs)
      await findButton(wrapper, '刷新').trigger('click'); await flushPromises()
      expect(cartonApiMock.synchronizeBusinessCustomers).toHaveBeenCalledTimes(syncs)
      const activeSignal = unifiedApiMock.ledger.mock.calls.at(-1)![2] as AbortSignal
      wrapper.unmount(); expect(activeSignal.aborted).toBe(true)
    } finally { wrapper.unmount(); vi.useRealTimers() }
  })

  it('retains customer results from page entry when an order filter completes first', async () => {
    mockReceiptWorkspace([orderFixture('LATE-CUSTOMERS', businessDateOffset(3))])
    const customers = await cartonApiMock.listCustomers('huaxing')
    let finish!: (value: typeof customers) => void
    cartonApiMock.listCustomers.mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
    const wrapper = mountView('orders')
    try {
      await flushPromises(); vi.useFakeTimers()
      const syncs = cartonApiMock.synchronizeBusinessCustomers.mock.calls.length
      await wrapper.get('[aria-label="顶部搜索"]').setValue('LATE')
      await vi.advanceTimersByTimeAsync(251); await flushPromises()
      finish(customers); await flushPromises()
      expect(cartonApiMock.synchronizeBusinessCustomers).toHaveBeenCalledTimes(syncs)
      expect(wrapper.findAll('option').some(option => option.text().includes('Dickie'))).toBe(true)
    } finally { wrapper.unmount(); vi.useRealTimers() }
  })

  it('includes the full ending day in movement filters and clears them together', async () => {
    mockReceiptWorkspace([])
    const date = businessDateOffset(0)
    cartonApiMock.listMovements.mockResolvedValue([0, 1].map(index => ({ id: `DATE-${index}`, factory_id: 'huaxing', movement_type: 'INBOUND', quantity: '1', balance_after: '1', unit: '个', customer_name: 'Dickie', contract_no: 'DATE', item_no: 'ITEM', packaging_type: '外箱', paper_quality: 'A33', specification: '1', location: 'A', source_type: 'MANUAL', document_no: `END-DAY-${index}`, occurred_at: `${index ? dateOffsetFrom(date, 1) : date}T23:59:00+08:00`, actor_name: '仓管' })))
    const wrapper = mountView('inventory-movements'); await flushPromises()
    await wrapper.get('[aria-label="库存流水记账时间范围"]').trigger('click')
    await clickCalendarDate(wrapper, date); await clickCalendarDate(wrapper, date)
    await flushPromises()
    expect(wrapper.text()).toContain('END-DAY-0')
    expect(wrapper.text()).not.toContain('END-DAY-1')
    await wrapper.get('[aria-label="清空筛选"]').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('END-DAY-1')
    wrapper.unmount()
  })

  it('queries closing months without generating and rejects stale factory generation results', async () => {
    mockReceiptWorkspace([])
    const make = (id: string, period: string) => ({ id, factory_id: 'huaxing', customer_code: 'DICKIE', customer_name: 'Dickie', period, currency: 'CNY', status: 'DRAFT', revision: 1, opening_quantity: '0', inbound_quantity: '1', outbound_quantity: '0', adjustment_quantity: '0', ending_quantity: '1', ending_amount: '1', pricing_issues: [] })
    const rows = [make('MONTH-7', '2026-07'), make('MONTH-8', '2026-08')]
    cartonApiMock.listClosings.mockResolvedValue(rows)
    const wrapper = mountView('closing'); await flushPromises()
    await wrapper.get('[aria-label="月结查询月份"]').setValue('2026-07')
    expect(wrapper.find('table')!.text()).toContain('2026-07')
    expect(wrapper.find('table')!.text()).not.toContain('2026-08')
    expect(cartonApiMock.generateClosings).not.toHaveBeenCalled()
    let finish!: (value: unknown) => void
    cartonApiMock.generateClosings.mockReturnValue(new Promise(resolve => { finish = resolve }))
    await findButton(wrapper, '生成月结草稿').trigger('click')
    cartonApiMock.listClosings.mockResolvedValue([])
    routeState.query.factory = 'huakang'; await flushPromises()
    finish([make('OLD-FACTORY', '2026-06')]); await flushPromises()
    expect(wrapper.find('table')!.text()).not.toContain('2026-06')
    wrapper.unmount()
  })

  it('routes the top search to audit and disables closing generation for read-only users', async () => {
    mockReceiptWorkspace([])
    let wrapper = mountView('audit'); await flushPromises()
    expect(wrapper.find('input[placeholder="搜索合同 / PO / 货号 / 单据..."]').exists()).toBe(false)
    expect(wrapper.get('[aria-label="顶部搜索"]').attributes('placeholder')).toContain('原因 / 变更内容')
    expect(wrapper.find('[aria-label="查找操作日志"]').exists()).toBe(false)
    expect(wrapper.find('[aria-label="客户筛选"]').exists()).toBe(false)
    wrapper.unmount()
    authStoreMock.can.mockReturnValue(false)
    wrapper = mountView('closing'); await flushPromises()
    expect(findButton(wrapper, '生成月结草稿').attributes('disabled')).toBeDefined()
    await findButton(wrapper, '生成月结草稿').trigger('click')
    expect(cartonApiMock.generateClosings).not.toHaveBeenCalled()
    wrapper.unmount()
  })

})


it('creates a customer through explicit review while retaining the order form', async () => {
  authStoreMock.can.mockReturnValue(true)
  const masterGet = vi.spyOn(cartonMasterApi, 'get').mockResolvedValue({ ...emptyMaster(), can_manage: true })
  cartonApiMock.createCustomer.mockImplementation(async (payload: any) => ({ ...payload, id: 'NEW-CUSTOMER', customer_code: 'NEW-CODE', status: 'ACTIVE' }))
  const wrapper = mountView('orders'); await flushPromises()
  await openNewRegularOrder(wrapper)
  await wrapper.get('input[aria-label="合同号"]').setValue('KEEP-ORDER')
  await wrapper.get('input[aria-label="订单客户"]').setValue('新客户甲')
  expect(cartonApiMock.createCustomer).not.toHaveBeenCalled()
  await findButton(wrapper, '新增客户：新客户甲').trigger('click')
  expect((wrapper.get('input[aria-label="客户名称"]').element as HTMLInputElement).value).toBe('新客户甲')
  await wrapper.get('form[aria-label="编辑客户资料"]').trigger('submit'); await flushPromises()
  expect(cartonApiMock.createCustomer).toHaveBeenCalledTimes(1)
  expect((wrapper.get('input[aria-label="订单客户"]').element as HTMLInputElement).value).toBe('新客户甲')
  expect((wrapper.get('input[aria-label="合同号"]').element as HTMLInputElement).value).toBe('KEEP-ORDER')
  wrapper.unmount(); masterGet.mockRestore()
})

 it.each([['weekly-check', '订单管理', '订单管理子页面'], ['business-alerts', '订单管理', '订单管理子页面'], ['inventory-summary', '库存管理', '库存管理子页面'], ['inventory-movements', '库存管理', '库存管理子页面']])('keeps deep link %s under the right parent navigation', async (tab, label, childLabel) => {
    const wrapper = mountView(tab)
    await flushPromises()
    expect(wrapper.get('nav[aria-label="纸箱采购协同功能"] [aria-current="page"]').text()).toBe(label)
    expect(wrapper.get(`nav[aria-label="${childLabel}"] [aria-current="page"]`).exists()).toBe(true)
    if (tab === 'inventory-movements') {
      expect(wrapper.text()).toContain('逐笔交易流水')
      expect(wrapper.find('.inventory-balance-table').exists()).toBe(false)
    }
    wrapper.unmount()
  })


it('brings each paper weight from master data into its own order row and clears it on new rows', async () => {
  authStoreMock.can.mockReturnValue(true)
  mockReceiptWorkspace([])
  cartonApiMock.listOrdersPage.mockResolvedValue({ items: [], total: 0, statistics: { pending: 0, overdue: 0, today: 0, dueSoon: 0 } })
  const master = { id: 'PAPER-WEIGHTS', kind: 'CONFIG' as const, code: 'WEIGHT-ITEM', customer_code: '',
    status: 'ACTIVE' as const, revision: 1, preferred: false, maintained: true, updated_at: '', sources: [],
    data: { product_name: '纸品重量产品', net_weight_kg: '77', gross_weight_kg: '88', lines: [
      { packaging_type: '外箱', paper_quality: 'A33', specification: '30*20*15', dimension_unit: 'cm', unit: '个', usage_quantity: '24', net_weight_kg: '8.125', gross_weight_kg: '9.25' },
      { packaging_type: '内箱', paper_quality: 'A33', specification: '10*10*10', dimension_unit: 'cm', unit: '个', usage_quantity: '6', net_weight_kg: '0.4', gross_weight_kg: '0.5' },
    ] } }
  const get = vi.spyOn(cartonMasterApi, 'get').mockResolvedValue({ ...emptyMaster(), records: [master] })
  const wrapper = mountView('orders')
  try {
    await flushPromises()
    await openNewRegularOrder(wrapper)
    await flushPromises()
    await wrapper.get('input[aria-label="货号"]').setValue('WEIGHT-ITEM')
    await wrapper.get('[aria-label="带出基础资料 WEIGHT-ITEM PAPER-WEIGHTS"]').trigger('click')
    const form = wrapper.get('[data-testid="order-form-overlay"] form')
    expect(form.get<HTMLInputElement>('[aria-label="纸品每箱净重 1"]').element.value).toBe('8.125')
    expect(form.get<HTMLInputElement>('[aria-label="纸品每箱毛重 1"]').element.value).toBe('9.25')
    expect(form.get<HTMLInputElement>('[aria-label="纸品每箱净重 2"]').element.value).toBe('0.4')
    expect(form.get<HTMLInputElement>('[aria-label="纸品每箱毛重 2"]').element.value).toBe('0.5')
    expect(form.find('[aria-label="每箱净重"]').exists()).toBe(false)
    await findButton(wrapper, '新增纸品明细').trigger('click')
    expect(form.get<HTMLInputElement>('[aria-label="纸品每箱净重 3"]').element.value).toBe('')
    expect(form.get<HTMLInputElement>('[aria-label="纸品每箱毛重 3"]').element.value).toBe('')
    await form.get('[aria-label="纸品类型 3"]').setValue('平卡')
    expect(form.find('[aria-label="纸品每箱净重 3"]').exists()).toBe(false)
    await form.get('[aria-label="数量计算 3"]').setValue('PACKING')
    expect(form.find('[aria-label="纸品每箱毛重 3"]').exists()).toBe(false)
    await form.get('[aria-label="纸品类型 3"]').setValue('自定义纸品')
    expect(form.find('[aria-label="纸品每箱净重 3"]').exists()).toBe(true)
    await form.get('[aria-label="数量计算 3"]').setValue('PER_CARTON')
    expect(form.find('[aria-label="纸品每箱净重 3"]').exists()).toBe(false)
    expect(form.get<HTMLInputElement>('[aria-label="纸品每箱净重 1"]').element.value).toBe('8.125')
  } finally { wrapper.unmount(); get.mockRestore() }
})

it('adds paper rows without randomUUID on an HTTP origin and preserves entered details', async () => {
  mockReceiptWorkspace([])
  const wrapper = mountView('orders'); await flushPromises()
  await openNewRegularOrder(wrapper); await flushPromises()
  const form = wrapper.get('[data-testid="order-form-overlay"] form')
  await form.get('[aria-label="纸质 1"]').setValue('A33+B')
  await form.get('[aria-label="规格 1"]').setValue('30*20*15')
  vi.stubGlobal('crypto', { getRandomValues: crypto.getRandomValues.bind(crypto) })
  try {
    await findButton(wrapper, '新增纸品明细').trigger('click')
    await form.get('[aria-label="纸质 2"]').setValue('B33')
    await findButton(wrapper, '新增纸品明细').trigger('click')
    expect(form.get<HTMLInputElement>('[aria-label="纸质 1"]').element.value).toBe('A33+B')
    expect(form.get<HTMLInputElement>('[aria-label="规格 1"]').element.value).toBe('30*20*15')
    expect(form.get<HTMLInputElement>('[aria-label="纸质 2"]').element.value).toBe('B33')
    expect(form.get<HTMLInputElement>('[aria-label="纸质 3"]').element.value).toBe('')
    expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
  } finally { wrapper.unmount(); vi.unstubAllGlobals() }
})

it('prefers master paper units and allows per-order overrides without changing master data or personal defaults', async () => {
  authStoreMock.can.mockReturnValue(true)
  const previousUser = authStoreState.currentUser
  authStoreState.currentUser = { id: 'dimension-user', identity: { employment_epoch: 1 } }
  const context = { userId: 'dimension-user', employmentEpoch: 1, factoryId: 'huaxing' }
  window.localStorage.setItem(dimensionPreferenceKey(context), 'inch')
  mockReceiptWorkspace([])
  cartonApiMock.listOrdersPage.mockResolvedValue({ items: [], total: 0, statistics: { pending: 0, overdue: 0, today: 0, dueSoon: 0 } })
  const master = { id: 'DIMENSIONS', kind: 'CONFIG' as const, code: 'DIM-ITEM', customer_code: '',
    status: 'ACTIVE' as const, revision: 1, preferred: false, maintained: true, updated_at: '', sources: [],
    data: { product_name: '产品', lines: [{ packaging_type: '普通箱', paper_quality: 'A33', specification: '25.4*50.8', dimension_unit: 'cm', unit: '个', usage_quantity: '4', process_note: '沿长方向压线' }] } }
  const get = vi.spyOn(cartonMasterApi, 'get').mockResolvedValue({ ...emptyMaster(), records: [master] })
  const wrapper = mountView('orders')
  try {
    await flushPromises()
    expect(wrapper.findAll('button').some(button => button.text() === '配卡下单')).toBe(false)
    await openNewRegularOrder(wrapper); await flushPromises()
    const form = wrapper.get('[data-testid="order-form-overlay"] form')
    expect(form.find('[aria-label="订单尺寸显示"]').exists()).toBe(false)
    expect(form.find('[aria-label="纸品尺寸显示 1"]').exists()).toBe(false)
    await wrapper.get('input[aria-label="货号"]').setValue('DIM-ITEM')
    await wrapper.get('[aria-label="带出基础资料 DIM-ITEM DIMENSIONS"]').trigger('click')
    expect(form.get('[aria-label="纸品 1 工艺备注"]').attributes('aria-expanded')).toBe('true')
    expect(form.get<HTMLTextAreaElement>('[aria-label="纸品工艺备注 1"]').element.value).toBe('沿长方向压线')
    expect(form.get('[aria-label="纸品尺寸显示 1"]').text()).toContain('10 × 20 inch（换算参考）')
    expect(form.get('[aria-label="纸品尺寸显示 1"]').get('span').attributes('title')).toBe('10 × 20 inch（换算参考）')
    expect(form.get<HTMLInputElement>('[aria-label="规格 1"]').element.value).toBe('25.4*50.8')
    expect(window.localStorage.getItem(dimensionPreferenceKey(context))).toBe('inch')
    expect(form.get<HTMLSelectElement>('[aria-label="纸品尺寸单位 1"]').element.value).toBe('cm')
    await form.get('[aria-label="纸品尺寸单位 1"]').setValue('mm')
    expect(form.get<HTMLInputElement>('[aria-label="规格 1"]').element.value).toBe('25.4*50.8')
    expect(master.data.lines[0]!.dimension_unit).toBe('cm')
    expect(window.localStorage.getItem(dimensionPreferenceKey(context))).toBe('inch')
    await wrapper.get('[aria-label="订单备注"]').setValue('保留合同来源')
    expect(form.find('[aria-label="纸品尺寸显示 2"]').exists()).toBe(false)
    await findButton(wrapper, '新增纸品明细').trigger('click')
    expect(form.find('[aria-label="纸品工艺备注 2"]').exists()).toBe(false)
    await form.get('[aria-label="纸品 2 工艺备注"]').trigger('click')
    await form.get('[aria-label="纸品工艺备注 2"]').setValue('沿短边对折')
    expect(form.find('[aria-label="纸品尺寸显示 2"]').exists()).toBe(false)
    await form.get<HTMLInputElement>('[aria-label="规格 2"]').setValue('10*20')
    expect(form.find('[aria-label="纸品尺寸显示 2"]').exists()).toBe(false)
    expect(form.get<HTMLInputElement>('[aria-label="规格 2"]').element.value).toBe('10*20')
    await wrapper.get('[aria-label="关闭新建订单"]').trigger('click'); await flushPromises()
    const draft = readOrderDraft(window.localStorage, context)!
    expect(draft.form.materials.map(line => [line.packagingType, line.dimensionUnit])).toEqual([['普通箱', 'mm'], ['', 'inch']])
    expect(draft.form.note).toBe('保留合同来源')
    expect(draft.form.materials.map(line => line.processNote)).toEqual(['沿长方向压线', '沿短边对折'])
    draft.form.materials[0]!.dimensionUnit = ''
    draft.form.materials[0]!.specification = ''
    writeOrderDraft(window.localStorage, context, draft)
    await openNewRegularOrder(wrapper); await flushPromises()
    await wrapper.get('[aria-label="继续上次新建订单草稿"]').trigger('click'); await flushPromises()
    expect(wrapper.find('[aria-label="订单尺寸显示"]').exists()).toBe(false)
    expect(wrapper.get<HTMLSelectElement>('[aria-label="纸品尺寸单位 1"]').element.value).toBe('inch')
    expect(wrapper.get<HTMLTextAreaElement>('[aria-label="订单备注"]').element.value).toBe('保留合同来源')
  } finally {
    wrapper.unmount(); get.mockRestore()
    window.localStorage.removeItem(dimensionPreferenceKey(context)); window.localStorage.removeItem(orderDraftKey(context))
    authStoreState.currentUser = previousUser
  }

}, 15_000)
