import dayjs from 'dayjs'
import { toast } from '../../components/ui/toast'
import { parseScheduleWorkbook, scheduleCustomer } from '../../utils/scheduleImport'
import { suggestWeekLabel } from './SchedulesDomain'
import { SchedulesState } from './SchedulesState'
type State = ReturnType<typeof SchedulesState>
export function createUpload({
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
}: {
  message: typeof toast
  setShowUpload: State['setShowUpload']
  weekLabel: State['weekLabel']
  setWeekLabel: State['setWeekLabel']
  uploadRows: State['uploadRows']
  setUploadRows: State['setUploadRows']
  uploadCustomer: State['uploadCustomer']
  setUploadCustomer: State['setUploadCustomer']
  uploadSessionId: State['uploadSessionId']
  setUploadSessionId: State['setUploadSessionId']
  setParsing: State['setParsing']
  setUploading: State['setUploading']
  uploadDraftRef: State['uploadDraftRef']
  customerNames: string[]
  activeFilter: string | undefined
  load: () => Promise<any>
  api: typeof import('../../api/client').api
}) {
  function resetUploadContext(open: boolean, customer = '') {
    const session = uploadDraftRef.value.session + 1
    uploadDraftRef.value = { session, request: 0, open, phase: 'idle', rows: [], customer, weekLabel: '' }
    setUploadSessionId(session)
    setShowUpload(open)
    setUploadRows([])
    setUploadCustomer(customer)
    setWeekLabel('')
    setParsing(false)
    setUploading(false)
  }
  function openUpload() {
    if (uploadDraftRef.value.phase !== 'uploading') resetUploadContext(true, activeFilter || '')
  }
  function closeUpload() {
    const draft = uploadDraftRef.value
    if (draft.session === uploadSessionId && draft.phase !== 'uploading') resetUploadContext(false)
  }
  function changeUploadCustomer(value?: string) {
    const draft = uploadDraftRef.value
    if (!draft.open || draft.session !== uploadSessionId || draft.phase === 'uploading') return
    draft.request++
    draft.phase = 'idle'
    draft.rows = []
    draft.customer = value || ''
    setUploadCustomer(draft.customer)
    setUploadRows([])
    setParsing(false)
  }
  function changeUploadWeekLabel(value: string) {
    const draft = uploadDraftRef.value
    if (!draft.open || draft.session !== uploadSessionId || draft.phase === 'uploading') return
    draft.weekLabel = value
    setWeekLabel(value)
  }
  async function parseFile(file: File) {
    const draft = uploadDraftRef.value
    if (!draft.open || draft.session !== uploadSessionId || draft.phase === 'uploading') return
    const session = draft.session,
      request = ++draft.request,
      customer = draft.customer
    const current = () =>
      uploadDraftRef.value.open &&
      uploadDraftRef.value.session === session &&
      uploadDraftRef.value.request === request
    draft.phase = 'parsing'
    draft.rows = []
    setUploadRows([])
    setParsing(true)
    try {
      const XLSX = await import('xlsx')
      const bytes = await file.arrayBuffer()
      if (!current()) return
      const wb = XLSX.read(bytes, { type: 'array', cellDates: false })
      const tomyCustomer = customerNames.find((name) => scheduleCustomer(name) === 'TOMY')
      const parsed = parseScheduleWorkbook(wb, XLSX.utils, customer, tomyCustomer ?? '')
      if (!current()) return
      draft.phase = 'ready'
      draft.rows = parsed.rows
      draft.customer = parsed.customer
      setUploadRows(parsed.rows)
      setUploadCustomer(parsed.customer)
      if (!draft.weekLabel) {
        draft.weekLabel = suggestWeekLabel()
        setWeekLabel(draft.weekLabel)
      }
      message.success(`已识别 ${parsed.customer} 排期 ${parsed.rows.length} 条；仅导入总排期主表`)
    } catch (e: any) {
      if (!current()) return
      draft.phase = 'idle'
      message.error('解析失败: ' + (e?.message ?? e))
    } finally {
      if (current()) setParsing(false)
    }
  }
  async function upload() {
    const draft = uploadDraftRef.value
    // The visible confirmation must still describe this session's parsed draft.
    // An old modal callback cannot submit a later session or a replacement file.
    if (!draft.open || draft.session !== uploadSessionId || draft.phase === 'uploading') return
    if (
      draft.phase !== 'ready' ||
      draft.rows !== uploadRows ||
      draft.customer !== uploadCustomer ||
      draft.weekLabel !== weekLabel
    )
      return
    if (!draft.weekLabel.trim()) {
      message.warning('请填写周次标签')
      return
    }
    if (!draft.rows.length) {
      message.warning('请先选 Excel')
      return
    }
    const session = draft.session,
      request = draft.request
    const current = () =>
      uploadDraftRef.value.open &&
      uploadDraftRef.value.session === session &&
      uploadDraftRef.value.request === request
    draft.phase = 'uploading'
    setUploading(true)
    try {
      await api.post('/schedules', {
        customer: draft.customer,
        week_label: draft.weekLabel.trim(),
        upload_date: dayjs().format('YYYY-MM-DD'),
        raw_rows: draft.rows,
      })
      if (!current()) return
      message.success(`已上传 ${draft.rows.length} 行`)
      resetUploadContext(false)
      load()
    } catch (e: any) {
      if (!current()) return
      draft.phase = 'ready'
      message.error('上传失败: ' + (e?.message ?? e))
    } finally {
      if (current()) setUploading(false)
    }
  }
  return {
    resetUploadContext,
    openUpload,
    closeUpload,
    changeUploadCustomer,
    changeUploadWeekLabel,
    parseFile,
    upload,
  }
}
