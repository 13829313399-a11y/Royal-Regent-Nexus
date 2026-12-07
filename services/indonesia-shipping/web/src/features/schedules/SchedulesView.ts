import { computed, onMounted, onScopeDispose, watch as watchState } from 'vue'
import { api } from '../../api/client'
import { useNavigationDraft } from '../../auth/navigationState'
import { useAuth } from '../../auth/useAuth'
import { toast } from '../../components/ui/toast'
import { useLoadState } from '../orders/loadState'
import { scheduleCustomerView } from './customers'
import { type ScheduleDetail, type ScheduleSummary } from './SchedulesDomain'
import { SchedulesState } from './SchedulesState'
import { createUpload } from './upload'
export function useSchedulesWorkspace() {
  const state = SchedulesState()
  const fetchState = useLoadState()
  const auth = useAuth()
  const view = computed(() => {
    const {
      rows,
      loading,
      openId,
      drawerFull,
      detail,
      showUpload,
      weekLabel,
      uploadRows,
      customerFilter,
      uploadCustomer,
      uploadSessionId,
      parsing,
      uploading,
      customers,
      setRows,
      setLoading,
      setOpenId,
      setDrawerFull,
      setDetail,
      setShowUpload,
      setWeekLabel,
      setUploadRows,
      setCustomerFilter,
      setUploadCustomer,
      setUploadSessionId,
      setParsing,
      setUploading,
      setCustomers,
      uploadDraftRef,
      catalogueRequest,
      fileRef,
      detailRequest,
    } = state
    const message = toast
    const canReadCustomers = auth.canAccess('customers')
    const { customerNames, customerOptions, selectedUploadName, activeFilter, visibleRows } = scheduleCustomerView(
      canReadCustomers,
      customers,
      rows,
      customerFilter,
      uploadCustomer,
    )
    const loadCustomers = async () => {
      if (!canReadCustomers) return
      const request = ++catalogueRequest.value
      try {
        const { data } = await api.get<string[]>('/customers')
        if (request !== catalogueRequest.value) return
        setCustomers(data)
        setCustomerFilter((previous) => (previous && data.includes(previous) ? previous : undefined))
      } catch {
        if (request === catalogueRequest.value) setCustomers([])
      }
    }
    const load = fetchState.wrap(readList)
    async function readList() {
      setLoading(true)
      try {
        const { data } = await api.get<ScheduleSummary[]>('/schedules')
        setRows(Array.isArray(data) ? data : [])
      } finally {
        setLoading(false)
      }
    }
    async function openDetail(id: number) {
      const request = ++detailRequest.value
      setOpenId(id)
      setDetail(null)
      try {
        const { data } = await api.get<ScheduleDetail>(`/schedules/${id}`)
        if (detailRequest.value === request) setDetail(data)
      } catch (e: any) {
        message.error('加载失败: ' + (e?.message ?? e))
      }
    }
    const { openUpload, closeUpload, changeUploadCustomer, changeUploadWeekLabel, parseFile, upload } =
      createUpload({
        message,
        setShowUpload,
        weekLabel,
        setWeekLabel,
        uploadRows,
        setUploadRows,
        uploadCustomer,
        setUploadCustomer,
        uploadSessionId,
        setUploadSessionId,
        setParsing,
        setUploading,
        uploadDraftRef,
        customerNames,
        activeFilter,
        load,
        api,
      })
    return {
      readError: fetchState.error.value,
      retry: () => load().catch(() => undefined),
      visibleRows,
      activeFilter,
      customerOptions,
      setCustomerFilter,
      load,
      loadCustomers,
      openUpload,
      loading,
      openDetail,
      openId,
      drawerFull,
      detail,
      setOpenId,
      setDetail,
      setDrawerFull,
      showUpload,
      closeUpload,
      upload,
      uploading,
      parsing,
      uploadRows,
      selectedUploadName,
      changeUploadCustomer,
      uploadCustomer,
      weekLabel,
      changeUploadWeekLabel,
      fileRef,
      parseFile,
      catalogueRequest,
      uploadDraftRef,
      canReadCustomers,
    }
  })
  onMounted(() => {
    void view.value.retry()
  })
  watchState(
    () => view.value.canReadCustomers,
    (_value, _previous, cleanup) => {
      void view.value.loadCustomers()
      cleanup(() => {
        state.catalogueRequest.value++
      })
    },
    { immediate: true },
  )
  onScopeDispose(() => {
    state.uploadDraftRef.value.open = false
    state.uploadDraftRef.value.request++
    state.detailRequest.value++
  })
  useNavigationDraft(
    () => {
      const { showUpload, weekLabel, uploadRows } = view.value
      return showUpload && (uploadRows.length > 0 || !!weekLabel)
    },
    () => {
      const { parsing, uploading } = view.value
      return uploading || parsing
    },
  )
  return view
}
export type SchedulesWorkspace = ReturnType<typeof useSchedulesWorkspace>['value']
