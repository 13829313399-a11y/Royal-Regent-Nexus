import { computed, ref, watch } from 'vue'
import { cartonProcurementApi, type CartonCustomerResponse, type CartonImportBatchResponse } from '@/api/cartonProcurement'
import { getApiErrorMessage } from '@/lib/http'
import { formatBusinessDate } from '@/lib/dateTime'

interface Options {
  factory: () => string
  user: () => string | undefined
  viewer: () => string
  authorization: () => number
  historySelected: () => boolean
  active: () => boolean
  customers: () => readonly CartonCustomerResponse[]
  openSource: (batchId: string) => void
}

export function useCartonScheduleHistory(options: Options) {
  const HISTORY_PAGE_SIZE = 20
  const historyItems = ref<CartonImportBatchResponse[]>([])
  const historyTotal = ref(0), historyPage = ref(1), historyLoading = ref(false), historyError = ref('')
  const historyType = ref<'ALL' | 'WEEKLY_SCHEDULE' | 'INSPECTION_SCHEDULE'>('ALL')
  const historyStatus = ref<'ALL' | 'ACTIVE' | 'REJECTED'>('ALL')
  const historyDateFrom = ref(''), historyDateTo = ref('')
  const historySearch = ref(''), historyCustomer = ref('全部客户')
  const latestScheduleBatch = ref<CartonImportBatchResponse | null>(null)
  let latestHistoryChecked = false
  const importedCustomerOptions = ref<{ code: string; label: string }[]>([])
  const historyCustomerOptionsError = ref('')
  let historySequence = 0, historySearchTimer: ReturnType<typeof setTimeout> | null = null
  const historyTypeOptions = [{ id: 'ALL', label: '全部类型' }, { id: 'WEEKLY_SCHEDULE', label: '下单排期' }, { id: 'INSPECTION_SCHEDULE', label: '查货排期' }] as const
  const historyStatusOptions = [{ id: 'ALL', label: '全部状态' }, { id: 'ACTIVE', label: '有效' }, { id: 'REJECTED', label: '已撤销' }] as const
  const historyTypeLabel = (value: string) => value === 'INSPECTION_SCHEDULE' ? '查货排期' : '下单排期'
  const historyDateInvalid = computed(() => Boolean(historyDateFrom.value && historyDateTo.value && historyDateFrom.value > historyDateTo.value))
  const historyPageCount = computed(() => Math.max(1, Math.ceil(historyTotal.value / HISTORY_PAGE_SIZE)))
  const latestScheduleHint = computed(() => {
    const batch = latestScheduleBatch.value
    if (!batch) return '本厂尚无下单排期导入'
    const day = (batch.created_at || '').slice(0, 10)
    const today = formatBusinessDate(new Date().toISOString())
    const days = day ? Math.round((Date.parse(today + 'T00:00:00Z') - Date.parse(day + 'T00:00:00Z')) / 86400000) : Number.NaN
    const age = !Number.isFinite(days) ? '日期待核实' : days <= 0 ? '今天' : days === 1 ? '昨天' : `${days} 天前`
    return `本厂最近一次排期导入：${age} · ${batch.parse_summary.schedule_customer?.customer_name || '未绑定客户'}`
  })
  async function loadHistory(propagateError = false) {
    if (!options.historySelected()) return
    const token = ++historySequence, factory = options.factory(), viewer = options.user(), authorization = options.authorization()
    const current = () => token === historySequence && factory === options.factory() && viewer === options.user()
      && authorization === options.authorization() && options.active()
    if (historyDateInvalid.value) {
      historyLoading.value = false; historyError.value = '结束日期不能早于开始日期。'
      return
    }
    historyLoading.value = true; historyError.value = ''
    try {
      const types: ('WEEKLY_SCHEDULE' | 'INSPECTION_SCHEDULE')[] = historyType.value === 'ALL' ? ['WEEKLY_SCHEDULE', 'INSPECTION_SCHEDULE'] : [historyType.value]
      const readPage = (page: number) => cartonProcurementApi.listImportsPage(factory, {
        types, status: historyStatus.value, search: historySearch.value.trim(), customer: historyCustomer.value,
        dateFrom: historyDateFrom.value, dateTo: historyDateTo.value,
        limit: HISTORY_PAGE_SIZE, offset: (page - 1) * HISTORY_PAGE_SIZE,
      })
      let page = await readPage(historyPage.value)
      if (!current()) return
      const lastPage = Math.max(1, Math.ceil(page.total / HISTORY_PAGE_SIZE))
      if (historyPage.value > lastPage) {
        historyPage.value = lastPage
        page = await readPage(lastPage)
        if (!current()) return
      }
      historyItems.value = page.items; historyTotal.value = page.total
      if (propagateError || !latestHistoryChecked) {
        const latest = await cartonProcurementApi.listImportsPage(factory, { types: ['WEEKLY_SCHEDULE'], limit: 1, offset: 0 })
        if (!current()) return
        latestScheduleBatch.value = latest.items[0] ?? null
        latestHistoryChecked = true
        void refreshHistoryCustomerOptions()
      }
    } catch (cause) {
      if (!current()) return
      historyError.value = getApiErrorMessage(cause)
      if (propagateError) throw cause
    } finally {
      if (token === historySequence) historyLoading.value = false
    }
  }
  async function refreshHistoryCustomerOptions() {
    const factory = options.factory(), viewer = options.viewer()
    const current = () => factory === options.factory() && viewer === options.viewer()
      && options.active()
    historyCustomerOptionsError.value = ''
    try {
      const options = await cartonProcurementApi.importCustomerOptions(factory)
      if (current()) importedCustomerOptions.value = options
    } catch (error) {
      if (current()) historyCustomerOptionsError.value = getApiErrorMessage(error)
    }
  }
  function openHistoryBatch(batch: CartonImportBatchResponse) {
    options.openSource(batch.id)
  }
  function goHistoryPage(page: number) {
    historyPage.value = Math.min(Math.max(1, page), historyPageCount.value)
    void loadHistory()
  }
  const historyReviewCount = (batch: CartonImportBatchResponse) => typeof batch.parse_summary.review_count === 'number' ? batch.parse_summary.review_count : null
  const historyAsOf = (batch: CartonImportBatchResponse) => batch.parse_summary.schedule_coverage?.as_of_date || '未声明'
  const scheduleCustomers = computed(() => options.customers().filter(customer => customer.factory_id === options.factory())
    .map(customer => ({ code: customer.customer_code, label: customer.customer_name + (customer.status === 'INACTIVE' ? '（已停用）' : '') }))
    .sort((a, b) => a.label.localeCompare(b.label, 'zh-CN')))
  const scheduleCustomerOptions = computed(() => [{ code: '全部客户', label: '全部客户' }, ...scheduleCustomers.value,
    { code: '__UNBOUND__', label: '未绑定客户' }])
  const historyCustomerOptions = computed(() => {
    const current = new Set(scheduleCustomers.value.map(customer => customer.code))
    const archived = importedCustomerOptions.value.filter(customer => !current.has(customer.code))
      .map(customer => ({ ...customer, label: customer.label + '（历史客户）' }))
    return [...scheduleCustomerOptions.value.slice(0, -1), ...archived, { code: '__UNBOUND__', label: '未绑定客户' }]
  })
  function resetHistory() {
    historySequence++
    if (historySearchTimer) clearTimeout(historySearchTimer)
    historyItems.value = []; historyTotal.value = 0; historyPage.value = 1
    latestScheduleBatch.value = null; latestHistoryChecked = false; historyLoading.value = false; historyError.value = ''
    historyCustomer.value = '全部客户'
    importedCustomerOptions.value = []; historyCustomerOptionsError.value = ''
  }
  function invalidateHistory() { historySequence++ }
  function watchHistoryFilters() {
    watch([historyType, historyStatus, historyDateFrom, historyDateTo, historyCustomer], () => {
      historyPage.value = 1
      if (options.active()) void loadHistory()
    })
    watch(historySearch, () => {
      if (!options.active()) return
      historyPage.value = 1
      if (historySearchTimer) clearTimeout(historySearchTimer)
      historySearchTimer = setTimeout(() => { void loadHistory() }, 250)
    })
  }

  return {
    HISTORY_PAGE_SIZE, historyItems, historyTotal, historyPage, historyLoading, historyError,
    historyType, historyStatus, historyDateFrom, historyDateTo, historySearch, historyCustomer,
    historyCustomerOptionsError, historyTypeOptions, historyStatusOptions, historyTypeLabel,
    historyDateInvalid, historyPageCount, latestScheduleHint, historyCustomerOptions, loadHistory,
    refreshHistoryCustomerOptions, openHistoryBatch, goHistoryPage, historyReviewCount, historyAsOf,
    resetHistory, invalidateHistory, watchHistoryFilters,
  }
}
