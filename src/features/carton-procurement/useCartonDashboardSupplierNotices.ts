import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { cartonProcurementApi, type CartonSupplierPromiseChange, type CartonSupplierPromiseLate } from '@/api/cartonProcurement'
import { cartonSupplierPortalApi, type PendingSupplierShipment } from '@/api/cartonSupplierPortal'
import type { SupplierChangeFilter, SupplierChangePendingState } from '@/api/cartonSupplierChanges'
import { getApiErrorMessage } from '@/lib/http'

interface Options {
  factory: () => string
  viewer: () => string
  user: () => string | undefined
  authorization: () => number
  employmentEpoch: () => number | undefined
  tab: () => string
  responsibilityScope: () => 'OWN' | 'ALL'
  canReadCarton: () => boolean
  canAcknowledgePromise: () => boolean
  canReviewSupplierDeliveries: () => boolean
  bellViewer: () => string | undefined
  bellDate: () => string | undefined
  reportFailure: (message: string) => void
}

export function useCartonDashboardSupplierNotices(options: Options) {
  const pendingSupplierReminders = ref<PendingSupplierShipment[]>([])
  const supplierReminderTotal = ref(0)
  const supplierReminderLoading = ref(false)
  const supplierReminderError = ref('')
  let supplierReminderGeneration = 0
  const supplierChangeTasksRef = ref<{ refresh: () => Promise<void> } | null>(null)
  const supplierChangeOpen = ref(false), supplierChangeShowClosed = ref(false)
  type SupplierNoticeFilter = SupplierChangeFilter | 'promise'
  const supplierNoticeFilter = ref<SupplierNoticeFilter>()
  const supplierChangeState = ref<SupplierChangePendingState>({ loading: true, error: '', counts: { REGULAR: 0, SPECIAL: 0, REPLENISHMENT: 0, PRINT: 0 }, stats: { pending: 0, read: 0, cancellation: 0, disputed: 0, overdue: 0 } })
  const promiseChanges = ref<CartonSupplierPromiseChange[]>([])
  const promiseLate = ref<CartonSupplierPromiseLate[]>([])
  const promiseAcks = ref<Set<string>>(new Set())
  const promiseChangeLoading = ref(false)
  const promiseChangeError = ref('')
  const promiseAcking = ref('')
  const promiseNoticeOffset = ref(0), promiseNoticeTotal = ref<number | null>(null), promiseNoticeMore = ref(false)
  const promiseNoticeCount = computed(() => promiseNoticeTotal.value ?? promiseNotices.value.length)
  const promiseNoticeContext = () => JSON.stringify([options.factory(), options.user(),
    options.authorization(), options.employmentEpoch(), options.canReadCarton()])
  let promiseChangeGeneration = 0
  let promiseNoticesDisposed = false
  onBeforeUnmount(() => { promiseNoticesDisposed = true; promiseChangeGeneration++ })
  interface PromiseNotice { key: string; orderNo: string; text: string; detail: string }
  const promiseNotices = computed<PromiseNotice[]>(() => {
    const items: PromiseNotice[] = []
    for (const row of promiseLate.value) {
      if (promiseAcks.value.has(row.key)) continue
      const document = row.source_kind === 'REPLENISHMENT' ? `补单 ${row.document_no}` : row.order_no
      items.push({ key: row.key, orderNo: row.order_no, text: `${document} · ${row.customer_name}`,
        detail: `${row.packaging_type}${row.planned_date ? `计划 ${row.planned_date}，` : ''}承诺 ${row.promised_date}，比计划晚 ${row.difference_days} 天` })
    }
    for (const change of promiseChanges.value) {
      const key = `CHANGE:${change.id}`
      if (promiseAcks.value.has(key)) continue
      const document = change.source_kind === 'REPLENISHMENT' ? `补单 ${change.document_no}` : change.order_no
      items.push({ key, orderNo: change.order_no, text: `${document} · ${change.packaging_type}`,
        detail: `${change.planned_date ? `计划 ${change.planned_date}；` : ''}供应商把承诺从 ${change.previous_promised_date} 改到 ${change.promised_date}` })
    }
    return items
  })
  const supplierNoticeChips: { filter: SupplierNoticeFilter; label: string }[] = [
    { filter: 'pending', label: '待确认' },
    { filter: 'read', label: '已读未回' },
    { filter: 'cancellation', label: '停止通知待确认' },
    { filter: 'disputed', label: '有异议' },
    { filter: 'promise', label: '承诺晚到/改期' },
  ]
  const supplierTaskFilter = computed(() => supplierNoticeFilter.value === 'promise' ? undefined : supplierNoticeFilter.value)
  function supplierNoticeCount(filter: SupplierNoticeFilter) {
    if (filter === 'promise') {
      if (promiseChangeError.value) return '暂不可用'
      return (!dashboardAuxReady.value || promiseChangeLoading.value) && promiseNoticeTotal.value === null ? '读取中' : promiseNoticeCount.value
    }
    if (supplierChangeState.value.error) return '暂不可用'
    if (supplierChangeState.value.loading) return '读取中'
    const state = supplierChangeState.value
    return state.stats?.[filter] ?? (filter === 'pending' ? Object.values(state.counts).reduce((sum, count) => sum + count, 0) : 0)
  }
  function openSupplierNotices(filter?: SupplierNoticeFilter) {
    const showPromises = !filter || filter === 'promise'
    if (showPromises && filter !== supplierNoticeFilter.value && promiseNoticeOffset.value > 0) void loadPromiseChanges()
    supplierNoticeFilter.value = filter
    supplierChangeOpen.value = true
  }
  const supplierChangeCountLabel = computed(() => {
    const state = supplierChangeState.value
    if (state.loading || promiseChangeLoading.value) return '读取中…'
    if (state.error || promiseChangeError.value) return '暂不可用'
    const pending = state.stats?.pending ?? Object.values(state.counts).reduce((sum, value) => sum + value, 0)
    return `${pending + promiseNoticeCount.value} 项待处理`
  })
  async function loadPromiseChanges(more = false) {
    if (!options.canReadCarton() || promiseNoticesDisposed) return
    const factory = options.factory(), context = promiseNoticeContext(), token = ++promiseChangeGeneration
    const offset = more ? promiseNoticeOffset.value + 20 : 0
    promiseChangeLoading.value = true; promiseChangeError.value = ''
    try {
      const result = await cartonProcurementApi.supplierPromiseNotices(factory, 20, offset)
      if (token === promiseChangeGeneration && context === promiseNoticeContext()) {
        promiseChanges.value = more ? [...promiseChanges.value, ...result.changes] : result?.changes ?? []
        promiseLate.value = more ? [...promiseLate.value, ...result.late] : result?.late ?? []
        promiseAcks.value = new Set(result?.acknowledged ?? [])
        promiseNoticeOffset.value = offset
        promiseNoticeTotal.value = result?.total ?? null
        promiseNoticeMore.value = Boolean(result?.has_more)
      }
    } catch (error) {
      if (token === promiseChangeGeneration && context === promiseNoticeContext()) promiseChangeError.value = getApiErrorMessage(error)
    } finally {
      if (token === promiseChangeGeneration) promiseChangeLoading.value = false
    }
  }
  async function acknowledgePromise(notice: PromiseNotice) {
    if (!options.canAcknowledgePromise() || promiseAcking.value) return
    const factory = options.factory(), context = promiseNoticeContext()
    promiseAcking.value = notice.key
    try {
      await cartonProcurementApi.acknowledgePromiseNotice(factory, notice.key)
      if (promiseNoticesDisposed || context !== promiseNoticeContext()) return
      const next = new Set(promiseAcks.value)
      next.add(notice.key)
      promiseAcks.value = next
      if (promiseNoticeTotal.value !== null) promiseNoticeTotal.value = Math.max(0, promiseNoticeTotal.value - 1)
      // Acknowledgements change the pending queue's offsets; restart from its first page.
      await loadPromiseChanges()
    } catch (error) {
      if (context === promiseNoticeContext()) options.reportFailure(`确认收到失败：${getApiErrorMessage(error)}`)
    } finally {
      if (context === promiseNoticeContext()) promiseAcking.value = ''
    }
  }
  const supplierChangeContext = computed(() => JSON.stringify([options.factory(), options.viewer(), options.responsibilityScope(), options.canReadCarton()]))
  const supplierChangePendingHandler = computed(() => {
    const context = supplierChangeContext.value
    return (state: SupplierChangePendingState) => {
      if (context === supplierChangeContext.value) supplierChangeState.value = state
    }
  })
  function watchSupplierChangeContext() {
    watch(supplierChangeContext, () => {
      supplierChangeOpen.value = false; supplierChangeShowClosed.value = false; supplierNoticeFilter.value = undefined
      supplierChangeState.value = { loading: true, error: '', counts: { REGULAR: 0, SPECIAL: 0, REPLENISHMENT: 0, PRINT: 0 }, stats: { pending: 0, read: 0, cancellation: 0, disputed: 0, overdue: 0 } }
    }, { flush: 'sync' })
  }
  function supplierReminderRoute(shipment: PendingSupplierShipment) {
    return { path: '/modules/pmc-warehouse/carton-procurement', query: { factory: options.factory(), tab: 'receipts', receipt_page: 'supplier', shipment: shipment.id } }
  }

  const dashboardAuxWorkspace = ref('')
  const dashboardAuxReady = computed(() => options.tab() === 'dashboard' && dashboardAuxWorkspace.value === supplierChangeContext.value)


  async function loadSupplierReminders() {
    if (!dashboardAuxReady.value || !options.canReviewSupplierDeliveries() || supplierReminderLoading.value) return
    const factoryId = options.factory()
    const generation = ++supplierReminderGeneration
    supplierReminderLoading.value = true
    supplierReminderError.value = ''
    try {
      const result = await cartonSupplierPortalApi.pendingShipments(factoryId, 3)
      if (generation !== supplierReminderGeneration || factoryId !== options.factory() || options.tab() !== 'dashboard') return
      pendingSupplierReminders.value = result.items
      supplierReminderTotal.value = result.total
    } catch (error) {
      if (generation !== supplierReminderGeneration || factoryId !== options.factory() || options.tab() !== 'dashboard') return
      supplierReminderError.value = getApiErrorMessage(error)
    } finally {
      if (generation === supplierReminderGeneration) supplierReminderLoading.value = false
    }
  }

  function watchDashboardSupplierNotices() {
    watch(options.tab, tab => { if (tab !== 'dashboard') dashboardAuxWorkspace.value = '' })
    watch([dashboardAuxReady, options.factory, options.tab, options.canReviewSupplierDeliveries, options.user, options.bellViewer], () => {
      supplierReminderGeneration++
      pendingSupplierReminders.value = []
      supplierReminderError.value = ''
      supplierReminderLoading.value = false

      supplierReminderTotal.value = 0
      if (options.tab() !== 'dashboard' || !options.canReviewSupplierDeliveries()) return
      void loadSupplierReminders()

    }, { immediate: true })

    watch(options.bellDate, () => { void loadSupplierReminders() })
    watch([dashboardAuxReady, options.tab, options.factory, options.canReadCarton, options.user,
      options.authorization, options.employmentEpoch], () => {
      promiseChangeGeneration++
      promiseChanges.value = []; promiseLate.value = []; promiseAcks.value = new Set()
      promiseNoticeOffset.value = 0; promiseNoticeTotal.value = null; promiseNoticeMore.value = false
      promiseChangeLoading.value = false; promiseChangeError.value = ''; promiseAcking.value = ''
      if (!dashboardAuxReady.value || !options.canReadCarton()) return
      void loadPromiseChanges()
    }, { immediate: true })
  }
  function enableDashboardSupplierNotices() {
    dashboardAuxWorkspace.value = supplierChangeContext.value
  }
  function invalidateSupplierReminders() { supplierReminderGeneration++ }
  function refreshDashboardSupplierNotices(reload: () => Promise<unknown>) {
    const dashboardContext = dashboardAuxReady.value ? supplierChangeContext.value : ''
    void reload().then(() => {
      if (!dashboardAuxReady.value || supplierChangeContext.value !== dashboardContext) return
      void loadSupplierReminders()
      void supplierChangeTasksRef.value?.refresh?.()
      void loadPromiseChanges()
    })
  }

  return {
    supplierChangeTasksRef, supplierChangeOpen, supplierChangeShowClosed, supplierNoticeFilter,
    supplierChangeState, promiseChangeLoading, promiseChangeError, promiseAcking, promiseNoticeTotal,
    promiseNoticeMore, promiseLate, promiseNotices, supplierNoticeChips, supplierTaskFilter,
    supplierNoticeCount, openSupplierNotices, supplierChangeCountLabel, loadPromiseChanges,
    acknowledgePromise, supplierChangeContext, supplierChangePendingHandler, supplierReminderRoute,
    dashboardAuxReady, pendingSupplierReminders, supplierReminderTotal, supplierReminderLoading,
    supplierReminderError, loadSupplierReminders, watchSupplierChangeContext,
    watchDashboardSupplierNotices, enableDashboardSupplierNotices, refreshDashboardSupplierNotices,
    invalidateSupplierReminders,
  }
}
