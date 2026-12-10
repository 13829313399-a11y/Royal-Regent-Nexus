import { shallowRef } from 'vue'
import { editable } from '../orders/form'
import {
  type SchedRow,
  type ScheduleDetail,
  type ScheduleSummary,
  type ScheduleUploadDraft,
} from './SchedulesDomain'
export function SchedulesState() {
  const [rowsRef, setRows] = editable<ScheduleSummary[]>([])
  const [loadingRef, setLoading] = editable(false)
  const [openIdRef, setOpenId] = editable<number | null>(null)
  const [drawerFullRef, setDrawerFull] = editable(false)
  const [detailRef, setDetail] = editable<ScheduleDetail | null>(null)
  const [showUploadRef, setShowUpload] = editable(false)
  const [weekLabelRef, setWeekLabel] = editable('')
  const [uploadRowsRef, setUploadRows] = editable<SchedRow[]>([])
  const [customerFilterRef, setCustomerFilter] = editable<string | undefined>(undefined)
  const [uploadCustomerRef, setUploadCustomer] = editable('')
  const [uploadSessionIdRef, setUploadSessionId] = editable(0)
  const [parsingRef, setParsing] = editable(false)
  const [uploadingRef, setUploading] = editable(false)
  const uploadDraftRef = shallowRef<ScheduleUploadDraft>({
    session: 0,
    request: 0,
    open: false,
    phase: 'idle',
    rows: [],
    customer: '',
    weekLabel: '',
  })
  const [customersRef, setCustomers] = editable<string[]>([])
  const catalogueRequest = shallowRef(0)
  const fileRef = shallowRef<HTMLInputElement | null>(null)
  const detailRequest = shallowRef(0)
  return {
    get rows() {
      return rowsRef.value
    },
    get loading() {
      return loadingRef.value
    },
    get openId() {
      return openIdRef.value
    },
    get drawerFull() {
      return drawerFullRef.value
    },
    get detail() {
      return detailRef.value
    },
    get showUpload() {
      return showUploadRef.value
    },
    get weekLabel() {
      return weekLabelRef.value
    },
    get uploadRows() {
      return uploadRowsRef.value
    },
    get customerFilter() {
      return customerFilterRef.value
    },
    get uploadCustomer() {
      return uploadCustomerRef.value
    },
    get uploadSessionId() {
      return uploadSessionIdRef.value
    },
    get parsing() {
      return parsingRef.value
    },
    get uploading() {
      return uploadingRef.value
    },
    get customers() {
      return customersRef.value
    },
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
  }
}
