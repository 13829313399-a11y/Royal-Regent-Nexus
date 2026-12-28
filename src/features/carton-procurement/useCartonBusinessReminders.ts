import { computed, ref, shallowRef, watch } from 'vue'
import { useCartonLiveRead } from './useCartonLiveRead'
import { cartonDashboardApi, type CartonDashboardWorkspace } from '@/api/cartonDashboard'
import { cartonProcurementApi, type CartonExceptionResponse, type CartonOrderResponse } from '@/api/cartonProcurement'
import { getApiErrorMessage } from '@/lib/http'
import type { CartonTone } from './demoData'
import type { BusinessOrderAlert, BusinessOrderAlertKind } from './businessAlerts'
import type { ScheduleHistorySource } from './useCartonScheduleNavigation'
import { readScheduleSummaryLocation, type ScheduleSummaryLocation } from './scheduleSummary'

interface Options {
  factory: () => string
  viewer: () => string
  tab: () => string
  customer: () => string
  search: () => string
  responsibilityScope: () => 'OWN' | 'ALL'
  businessDate: () => string
  readErrors: () => Record<string, string>
  loading: () => boolean
  editing: () => boolean
  canLeave: () => boolean
  reload: () => void
  beginFilteredRead: () => void
  openList: () => void
  openOrder: (order: CartonOrderResponse) => void
  openCurrentSchedule: () => void
  openSource: (point: ScheduleHistorySource) => void
  locateSchedule: (location: ScheduleSummaryLocation) => Promise<void>
  reportFailure: (message: string) => void
  toneClass: (tone: CartonTone) => string
}
interface DashboardRequest { key: string; controller: AbortController }

export function useCartonBusinessReminders(options: Options) {
  const businessAlertStatusFilter = ref<'ACTIONABLE' | 'ALL'>('ACTIONABLE')
  const businessAlertKindFilter = ref<'ALL' | 'ACTIONABLE' | 'TIMING' | 'REDUCTION' | BusinessOrderAlertKind>('ACTIONABLE')
  let dashboardFilterTimer: ReturnType<typeof setTimeout> | undefined
  let dashboardRead: DashboardRequest | undefined
  const dashboardData = shallowRef<CartonDashboardWorkspace | null>(null)
  const usesDashboardWorkspace = computed(() => ['dashboard', 'business-alerts'].includes(options.tab()))
  const dashboardPage = ref(1)
  const dashboardActionBusy = ref(false)
  const dashboardPageCount = computed(() => Math.max(1, Math.ceil((dashboardData.value?.total ?? 0) / 8)))
  const dashboardActive = computed(() => usesDashboardWorkspace.value && dashboardData.value?.factory_id === options.factory())
  const dashboardReadStatus = computed(() => options.readErrors()[options.tab() === 'dashboard' ? '工作看板' : '业务提醒'] ? '暂不可用' : '读取中')
  const dashboardFilters = computed(() => {
    const isDashboard = options.tab() === 'dashboard'
    return {
      customer: options.customer() === '全部客户' ? '' : options.customer(),
      responsibility_scope: options.responsibilityScope(),
      search: options.search().trim(),
      status: isDashboard || businessAlertStatusFilter.value !== 'ALL' ? 'OPEN' : 'ALL',
      kind: isDashboard ? 'ALL' : businessAlertKindFilter.value,
      offset: isDashboard ? 0 : (dashboardPage.value - 1) * 8,
      limit: 8,
    }
  })
  function dashboardReadKey(factoryId: string) {
    return JSON.stringify([factoryId, options.tab(), options.viewer(), options.businessDate(), dashboardFilters.value])
  }
  function cancelDashboardRead() {
    dashboardRead?.controller.abort()
    dashboardRead = undefined
  }
  const dashboardAlertTotal = computed(() => dashboardActive.value ? dashboardData.value!.total : visibleBusinessOrderAlerts.value.length)
  const businessAlertCategories = [
    { kind: 'ACTIONABLE' as const, key: 'total' as const, label: '当前待处理' },
    { kind: 'TIMING' as const, key: 'missing' as const, label: '下单时限待处理' },
    { kind: 'QUANTITY_INCREASE' as const, key: 'increase' as const, label: '需追加' },
    { kind: 'REDUCTION' as const, key: 'decrease' as const, label: '需减单 / 退单变化' },
  ]
  let dashboardActionGeneration = 0

  const visibleBusinessOrderAlerts = computed(() => dashboardActive.value ? dashboardData.value!.items : [])
  const dashboardBusinessReminders = computed(() => dashboardActive.value ? dashboardData.value!.reminders : [])
  const businessAlertSummary = computed(() => dashboardActive.value ? dashboardData.value!.summary : { total: 0 })
  const businessAlertCategorySummary = computed(() => dashboardActive.value
    ? dashboardData.value!.category_summary ?? dashboardData.value!.summary
    : { total: 0, missing: 0, increase: 0, decrease: 0 })
  function openBusinessAlertDetails(kind: 'ACTIONABLE' | 'TIMING' | 'QUANTITY_INCREASE' | 'REDUCTION' = 'ACTIONABLE') {
    businessAlertStatusFilter.value = 'ACTIONABLE'
    businessAlertKindFilter.value = kind
    dashboardPage.value = 1
    options.openList()
  }

  function businessAlertKindLabel(kind: BusinessOrderAlertKind) {
    return ({
      SCHEDULE_HOLD: '排期待核对',
      MISSING_ORDER: '漏下单',
      NEW_ORDER: '新加单待下',
      QUANTITY_INCREASE: '订单增加',
      QUANTITY_DECREASE: '订单减少 / 退单',
      QUANTITY_REVIEW: '数量待复核',
      SCHEDULE_CANCELLED: '业务退单',
      CANCELLED_AFTER_ORDER: '已下单后退单',
    } as Record<BusinessOrderAlertKind, string>)[kind]
  }

  function businessAlertLabel(alert: BusinessOrderAlert) {
    return alert.reminder?.label || businessAlertKindLabel(alert.kind)
  }

  function businessAlertClass(alert: BusinessOrderAlert) {
    return alert.reminder ? options.toneClass(alert.reminder.tone) : businessAlertKindClass(alert.kind)
  }

  function businessAlertKindClass(kind: BusinessOrderAlertKind) {
    return ({
      SCHEDULE_HOLD: 'bg-amber-50 text-amber-800 ring-amber-200',
      MISSING_ORDER: 'bg-red-50 text-red-700 ring-red-200',
      NEW_ORDER: 'bg-amber-50 text-amber-800 ring-amber-200',
      QUANTITY_INCREASE: 'bg-amber-50 text-amber-800 ring-amber-200',
      QUANTITY_DECREASE: 'bg-violet-50 text-violet-700 ring-violet-200',
      QUANTITY_REVIEW: 'bg-slate-100 text-slate-600 ring-slate-200',
      SCHEDULE_CANCELLED: 'bg-violet-50 text-violet-700 ring-violet-200',
      CANCELLED_AFTER_ORDER: 'bg-red-50 text-red-700 ring-red-200',
    } as Record<BusinessOrderAlertKind, string>)[kind]
  }

  function businessAlertStatusLabel(status: CartonExceptionResponse['status']) {
    return ({
      OPEN: '待处理',
      IN_PROGRESS: '处理中',
      RESOLVED: '已解决',
      CLOSED: '已关闭',
    } as Record<CartonExceptionResponse['status'], string>)[status]
  }

  function alertOpensPurchase(alert: BusinessOrderAlert) {
    return Boolean(alert.orderNo && ['QUANTITY_INCREASE', 'QUANTITY_DECREASE', 'CANCELLED_AFTER_ORDER'].includes(alert.kind)
      && alert.reminder?.state !== 'CHANGE_REVIEW')
  }
  function businessAlertActionLabel(alert: BusinessOrderAlert) {
    if (alertOpensPurchase(alert)) return '查看原采购单'
    return '查看当前排期'
  }
  const businessAlertActionBusy = computed(() => options.loading() || dashboardActionBusy.value)
  function openAlertSource(alert: BusinessOrderAlert) {
    if (!alert.batchId || !options.canLeave()) return
    options.openSource({ batch_id: alert.batchId, source_sheet: alert.sourceRow?.source_sheet,
      source_row: alert.sourceRow?.source_row, candidateSearch: alert.contractNo || alert.itemNo })
  }
  async function openBusinessAlertOrder(alert: BusinessOrderAlert) {
    if (businessAlertActionBusy.value || !options.canLeave()) return
    const factory = options.factory(), viewer = options.viewer(), tab = options.tab()
    const workspaceKey = dashboardReadKey(factory)
    const generation = ++dashboardActionGeneration
    const current = () => factory === options.factory() && viewer === options.viewer()
      && tab === options.tab() && generation === dashboardActionGeneration && workspaceKey === dashboardReadKey(factory)
    dashboardActionBusy.value = true
    try {
      if (alertOpensPurchase(alert)) {
        const [order] = await cartonProcurementApi.selectedOrders(factory, [alert.orderNo])
        if (!current()) return
        if (!order || order.factory_id !== factory || order.order_no !== alert.orderNo) {
          options.reportFailure('找不到关联采购单，请核对提醒来源。')
          return
        }
        options.openOrder(order)
        return
      }
      const source = alert.sourceRow
      if (source?.source_sheet && source.source_row && alert.batchId) {
        const result = await readScheduleSummaryLocation(factory, {
          batch_id: alert.batchId, source_sheet: source.source_sheet, source_row: source.source_row,
        })
        if (!current()) return
        if (result.status === 'CURRENT' && result.location) {
          await options.locateSchedule(result.location)
          return
        }
      }
      if (alert.batchId) openAlertSource(alert)
      else if (alert.exception) options.openCurrentSchedule()
      else options.reportFailure('这条提醒未留存排期来源，请按原单核实。')
    } catch (error) {
      if (current()) {
        if (alert.batchId) openAlertSource(alert)
        options.reportFailure(getApiErrorMessage(error))
      }
    } finally {
      if (generation === dashboardActionGeneration) dashboardActionBusy.value = false
    }
  }

  function beginDashboardAction() { return ++dashboardActionGeneration }
  function isCurrentDashboardAction(generation: number) { return generation === dashboardActionGeneration }
  function invalidateDashboardAction() {
    dashboardActionGeneration++
    dashboardActionBusy.value = false
  }
  function clearDashboardFilterTimer() {
    if (!dashboardFilterTimer) return
    clearTimeout(dashboardFilterTimer)
    dashboardFilterTimer = undefined
  }
  function disposeDashboard() {
    clearDashboardFilterTimer()
    cancelDashboardRead()
    invalidateDashboardAction()
  }
  function hasDashboardRead(key: string) { return dashboardRead?.key === key }
  function beginDashboardRead(key: string) {
    if (!key) return undefined
    dashboardRead = { key, controller: new AbortController() }
    dashboardData.value = null
    return dashboardRead
  }
  function finishDashboardRead(request: DashboardRequest | undefined) {
    if (request && dashboardRead === request) dashboardRead = undefined
  }
  function fetchDashboardWorkspace(factory: string, request: DashboardRequest) {
    return cartonDashboardApi.workspace(factory, { ...dashboardFilters.value, signal: request.controller.signal })
  }
  const appliedScope = ref('')
  function applyDashboardWorkspace(factory: string, data: CartonDashboardWorkspace) {
    if (data.factory_id !== factory) throw new Error('服务器返回的看板厂区与当前选择不一致，请重试')
    appliedScope.value = dashboardReadKey(factory)
    dashboardData.value = data
  }
  const dashboardNotice = useCartonLiveRead({
    factory: options.factory,
    scope: () => dashboardReadKey(options.factory()),
    revision: () => dashboardActive.value && appliedScope.value === dashboardReadKey(options.factory())
      ? dashboardData.value?.live_revision : undefined,
    blocked: () => !dashboardActive.value || businessAlertActionBusy.value || !!dashboardRead || options.editing(),
    load: async signal => {
      const factory = options.factory()
      const next = await cartonDashboardApi.workspace(factory, { ...dashboardFilters.value, signal })
      return () => {
        applyDashboardWorkspace(factory, next)
        if (dashboardPage.value > dashboardPageCount.value) dashboardPage.value = dashboardPageCount.value
      }
    },
    denied: () => {
      dashboardData.value = null
      options.readErrors()[options.tab() === 'dashboard' ? '工作看板' : '业务提醒'] = '查看权限已变化，请重新进入。'
    },
  })
  function watchDashboardFilters() {
    watch(options.factory, factory => {
      if (factory !== 'huakang-b' && businessAlertKindFilter.value === 'SCHEDULE_HOLD') {
        businessAlertKindFilter.value = 'ACTIONABLE'
      }
    })
    watch([options.customer, () => options.search().trim(), businessAlertStatusFilter, businessAlertKindFilter], ([customer, search], [previousCustomer, previousSearch]) => {
      if (!usesDashboardWorkspace.value) return
      if (options.tab() === 'dashboard' && customer === previousCustomer && search === previousSearch) return
      if (dashboardRead?.key === dashboardReadKey(options.factory())) return
      if (dashboardFilterTimer) clearTimeout(dashboardFilterTimer)
      cancelDashboardRead()
      dashboardData.value = null
      options.beginFilteredRead()
      invalidateDashboardAction()
      dashboardFilterTimer = setTimeout(() => {
        if (!usesDashboardWorkspace.value) return
        if (options.tab() === 'business-alerts' && dashboardPage.value !== 1) dashboardPage.value = 1
        else options.reload()
      }, 200)
    })
    watch(options.businessDate, () => { if (usesDashboardWorkspace.value) options.reload() })
    watch(dashboardPage, () => { if (options.tab() === 'business-alerts') options.reload() })
  }

  return {
    dashboardData, dashboardNotice, usesDashboardWorkspace, dashboardPage, dashboardPageCount, dashboardActive,
    dashboardReadStatus, dashboardAlertTotal, businessAlertCategories, visibleBusinessOrderAlerts,
    dashboardBusinessReminders, businessAlertSummary, businessAlertCategorySummary,
    businessAlertStatusFilter, businessAlertKindFilter, businessAlertLabel, businessAlertClass,
    businessAlertStatusLabel, businessAlertActionLabel, businessAlertActionBusy, openAlertSource,
    openBusinessAlertOrder, openBusinessAlertDetails, beginDashboardAction,
    isCurrentDashboardAction, invalidateDashboardAction, disposeDashboard, watchDashboardFilters,
    cancelDashboardRead, clearDashboardFilterTimer, dashboardReadKey, hasDashboardRead,
    beginDashboardRead, finishDashboardRead, fetchDashboardWorkspace, applyDashboardWorkspace,
  }
}
