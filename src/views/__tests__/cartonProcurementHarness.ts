import { defineComponent, reactive, type Component } from 'vue'
import { createPinia } from 'pinia'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'
import CartonProcurementView from '../CartonProcurementView.vue'
import CartonQuickAssetLibrary from '@/components/CartonQuickAssetLibrary.vue'
import { cartonStocktakeApi } from '@/api/cartonStocktake'
import { cartonQuickAssetsApi } from '@/api/cartonQuickAssets'
import { quickAsset } from '@/components/__tests__/cartonQuickAssetFixtures'
import { guardCartonNavigation } from '@/features/carton-procurement/navigationGuard'
import * as quickAccess from '@/features/carton-procurement/quickAssets'
vi.mock('@/components/CartonMaterialsWorkspace.vue', () => ({ default: { template: '<section data-testid="order-materials-entry" />' } }))
vi.mock('@/components/CartonMaterialsSourceButton.vue', () => ({ default: { template: '<button>订单资料</button>' } }))
import CartonActionNotice from '@/components/CartonActionNotice.vue'
import CartonScheduleBatchDialog from '@/components/CartonScheduleBatchDialog.vue'
import CartonOrderLedgerRow from '@/components/CartonOrderLedgerRow.vue'
import CartonSpecialRequests from '@/components/CartonSpecialRequests.vue'
import CartonSpecialOrderActions from '@/components/CartonSpecialOrderActions.vue'
import CartonPriceCorrectionDialog from '@/components/CartonPriceCorrectionDialog.vue'
import { buildBusinessOrderAlerts } from '@/features/carton-procurement/__tests__/dashboardAlertFixture'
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
import { orderDraftKey, readOrderDraft, writeOrderDraft, type OrderDraft } from '@/features/carton-procurement/orderDraft'
import { dimensionPreferenceKey } from '@/features/carton-procurement/dimensionPreference'
import { clearScheduleBatchDraft, writeScheduleBatchDraft } from '@/features/carton-procurement/scheduleBatch'
import { formatBusinessDateTime } from '@/lib/dateTime'
import { http } from '@/lib/http'
import * as summaryApi from '@/features/carton-procurement/scheduleSummary'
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
  can: vi.fn((_permission: string, _factory?: string, _department?: string) => true),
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
  setEffectiveScheduleOrderMarks: vi.fn(), scheduleOrders: vi.fn(), scheduleEvidence: vi.fn(), submittedScheduleOrder: vi.fn(),
  reviewScheduleChange: vi.fn(), reviewScheduleChanges: vi.fn(), orderScheduleChanges: vi.fn(),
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

function findButton(wrapper: Pick<ReturnType<typeof mountView>, 'findAll'>, label: string) {
  const button = wrapper.findAll('button').find((candidate) => candidate.text().includes(label))
  if (!button) throw new Error(`Button not found: ${label}`)
  return button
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

function mockReceiptWorkspace<T extends { order_no: string }>(orders: T[]) {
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

function mountCurrentScheduleSource(source: CartonImportPreviewRow) {
  const point = { batch_id: 'BATCH-ORDER-ACTIONS', source_sheet: source.source_sheet, source_row: source.source_row }
  const read = vi.spyOn(summaryApi, 'readScheduleSource').mockResolvedValue({ row: source, filename: '有效排期.xlsx' })
  const current = defineComponent({
    props: { singleDraftLabel: String },
    emits: ['order', 'linked', 'resumeSingle'],
    setup(_, { emit }) {
      return {
        open: () => emit('order', { ...point, customer_code: 'DICKIE', can_order: true }),
        openNext: () => emit('order', { ...point, source_row: (point.source_row ?? 0) + 1, customer_code: 'DICKIE', can_order: true }),
        linked: (orderNo: string) => emit('linked', orderNo),
      }
    },
    template: '<div><button @click="open">从当前汇总下单</button><button @click="openNext">打开另一条排期</button><button v-if="singleDraftLabel" @click="$emit(\'resumeSingle\')">{{ singleDraftLabel }}</button><button @click="linked(\'DETAIL-A\')">查看采购单 A</button><button @click="linked(\'DETAIL-B\')">查看采购单 B</button></div>',
  })
  return { view: mountView('weekly-check', { CartonScheduleSummary: current, Teleport: true }), read }
}

import type { ScheduleSummaryRow } from '@/features/carton-procurement/scheduleSummary'
function summaryRow(source: CartonImportPreviewRow, overrides: Partial<ScheduleSummaryRow> = {}): ScheduleSummaryRow {
  return {
    factory_id: 'huaxing', batch_id: 'BATCH-ORDER-ACTIONS', filename: '业务排期.xlsx',
    source_sheet: source.source_sheet ?? null, source_row: source.source_row ?? null,
    customer_code: source.schedule_customer_code ?? 'DICKIE', customer_name: source.schedule_customer_name ?? 'Dickie',
    contract_no: source.contract_no ?? null, item_no: source.item_no ?? null, product_name: source.product_name ?? null,
    source_reference: source.source_reference ?? null, customer_po: source.customer_po ?? null,
    quantity: source.quantity ?? null, carton_rule: source.carton_rule ?? null, customer_due_date: source.customer_due_date ?? null,
    label: '待下单', queue: 'ATTENTION', can_order: true, can_review: false, orders: [], changes: [], ...overrides,
  }
}

function summaryPage(...items: ScheduleSummaryRow[]) {
  const count = (key: ScheduleSummaryRow['queue']) => items.filter(row => row.queue === key).length
  return { items, counts: { ALL: items.length, ATTENTION: count('ATTENTION'),
    ORDERED: count('ORDERED'), FUTURE: count('FUTURE') }, customers: [{ code: 'DICKIE', name: 'Dickie' }], version: 'test-version' }
}

function setupCartonWorkspace() {
  // Reka scrolls the highlighted option into view. jsdom has no layout API for this.
  const needsScrollIntoView = typeof HTMLElement.prototype.scrollIntoView !== 'function'
  beforeAll(() => {
    if (needsScrollIntoView) Object.defineProperty(HTMLElement.prototype, 'scrollIntoView', { configurable: true, value: vi.fn() })
  })
  afterAll(() => {
    if (needsScrollIntoView) Reflect.deleteProperty(HTMLElement.prototype, 'scrollIntoView')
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
}

export {
  scheduleMarksApiMock, movementHistoryApiMock, dashboardMock, unifiedApiMock, deliveryApiMock,
  routerReplaceMock, routerPushMock, routeState, appStoreMock, authStoreMock,
  authStoreState, systemApiMock, workCenterApiMock, supplierPortalApiMock, workCenterStoreState,
  cartonApiMock, positionsMock, usageGuideStub, dashboardFixture, mountView,
  findButton, openNewRegularOrder, fillAllManualReceiptPapers, clickCalendarDate, openOrderMoreActions,
  selectQuantityTab, businessDateOffset, dateOffsetFrom, orderFixture, mockReceiptWorkspace,
  splitLedgerFixture, pendingScheduleFixture, mockWeeklySchedule, mountCurrentScheduleSource, summaryRow,
  summaryPage, setupCartonWorkspace,
}
