<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import { ChevronDown, CloudUpload, RefreshCw, ShieldCheck, Trash2 } from '@lucide/vue'
import { isAxiosError } from 'axios'
import {
  confirmShippingMailBatch,  createShippingMailBatch,
  deleteShippingMailBatch,
  generateShippingDocs,
  getShippingMailAccount,
  getShippingMailBatch,
  importShippingPackingSchedule,
  listShippingMailBatches,
  listShippingMailRuns,
  searchScheduleProducts,
  saveShippingMailAccount,
  syncShippingMailAccount,
  testShippingMailAccount,
  type ShippingMailAccount,
  type ShippingMailBatch,
  type ShippingMailBatchItem,
  type ShippingMailLine,
  type ShippingMailPreview,
  type ShippingMailSyncRun,
} from '@/api/shippingMail'
import { getApiErrorMessage } from '@/lib/http'
import { createRandomUuidHex } from '@/lib/randomUuid'
import { isShippingFactory, SHIPPING_FACTORY_IDS, shippingFactoryProfiles, type ShippingFactoryId } from './contracts'
import { useShippingAddresses } from './useShippingAddresses'
import { queuePackingLines } from './packingImportQueue'
import ShippingCfsImagePreview from './ShippingCfsImagePreview.vue'
import { useShippingAccess } from './useShippingAccess'

const props = defineProps<{
  factoryId: string
  authorizedFactories?: readonly ShippingFactoryId[]
}>()
const { canImport, canConfirm, canWrite, summary: permissionSummary } = useShippingAccess(() => props.factoryId)
const canCreateDocument = computed(() => canConfirm.value && canWrite.value)
const collectMailAddresses = useShippingAddresses(() => props.factoryId)
const emit = defineEmits<{
  notify: [message: string]
  'open-module': [page: 'so' | 'truck' | 'supplement' | 'customs', taskId?: string]
  'open-schedule': [taskIds: string[]]
  'select-factory': [factoryId: string]
  'view-links': [target: { kind: 'mail'; id: string }]
}>()

const acceptedExtensions = '.eml,.pdf,.docx,.xls,.xlsx,.xlsm,.txt,.png,.jpg,.jpeg,.webp'
const supportedExtensions = new Set(acceptedExtensions.split(','))
const clipboardImageExtensions: Record<string, string> = { 'image/png': '.png', 'image/jpeg': '.jpg', 'image/webp': '.webp' }
const ALL_CFS_ROWS = 'all'
const legacyCfsBookingWarnings = new Set([
  '图片含多个订舱号，创建出货单时请按订舱号分别上传。',
  '图片含多个订舱号，请核对明细后按订舱号分别导入出货单。',
])
const selectedFiles = ref<File[]>([])
const duplicateReview = ref<{ factoryId: string; indices: number[]; confirmation: string } | null>(null)
const currentFactoryName = computed(() => isShippingFactory(props.factoryId) ? shippingFactoryProfiles[props.factoryId].label : props.factoryId)
const fileInput = ref<HTMLInputElement | null>(null)
const pasteArea = ref<HTMLDivElement | null>(null)
const readingClipboard = ref(false)
const recordsOpen = ref(!canImport.value)
const recordsLoading = ref(false)
const recordsError = ref('')
const selectedBatchId = ref('')
const selectedBatchItem = ref<ShippingMailBatchItem | null>(null)
const referenceDetails = computed(() => {
  const fields = selectedBatchItem.value?.fields
  if (!fields) return []
  const details: { label: string; value: string }[] = []
  const add = (label: string, value: unknown) => {
    if (typeof value === 'string' && value.trim()) details.push({ label, value: value.trim() })
  }
  if (fields.booking_format === 'Delivery Order') {
    add('客户原抬头', fields.customer)
    add('明细客户', fields.delivery_customer)
    add('入仓参考号', fields.delivery_reference)
  }
  add('货运参考号（Shipment ID）', fields.shipment_id)
  add('其他参考号（Other Reference 2）', fields.other_reference_2)
  add('物流参考号', fields.logistics_reference)
  add('客户参考号', fields.customer_reference)
  if (fields.booking_reference !== fields.booking_no) add('订舱参考号', fields.booking_reference)
  return details
})
const parsedBatchItems = ref<ShippingMailBatchItem[]>([])
const storedImapBatch = ref(false)
const newlyParsedItemIds = ref<Set<string>>(new Set())
const canEditSummary = computed(() => canConfirm.value && selectedBatchItem.value?.status === 'pending'
  && newlyParsedItemIds.value.has(selectedBatchItem.value.id))
const selectedCfsBooking = ref('')
const pendingBatchDelete = ref('')
const deletingBatch = ref(false)
const batchLoading = ref(false)
const selectedBatchIds = ref<string[]>([])
const bulkDeleteArmed = ref(false)
const clearAllArmed = ref(false)
const bulkDeleting = ref(false)
const mailServer = ref('')
const mailAddress = ref('')
const mailFolder = ref('INBOX')
const mailPassword = ref('')
const parsing = ref(false)
const confirming = ref(false)
const creatingModule = ref(false)
const submittingModule = computed(() => confirming.value || creatingModule.value)
const moduleCreationBusy = computed(() => submittingModule.value || parsing.value || batchLoading.value || deletingBatch.value || bulkDeleting.value)
const confirmedTaskId = ref('')
const createError = ref('')
const scheduleSuppliedPo = ref(false)
const editedSummary = new Set<string>()
const previews = ref<ShippingMailPreview[]>([])
const batches = ref<ShippingMailBatch[]>([])
const loadError = ref('')
const account = ref<ShippingMailAccount | null>(null)
const accountError = ref('')
const accountBusy = ref(false)
const syncing = ref(false)
const latestSyncRun = ref<ShippingMailSyncRun | null>(null)
const syncError = ref('')
const syncInProgress = computed(() => syncing.value || latestSyncRun.value?.status === 'running')
let mailboxScope = 0
let batchListRequest = 0
let draftSourceVersion = 0
let syncRunRequest = 0
let syncPollTimer: ReturnType<typeof setTimeout> | undefined

const summary = reactive({
  terminal: '',
  fromPort: '',
  toPort: '',
  country: '',
  voyageNo: '',
  bookingNo: '',
  containerSo: '',
  vesselName: '',
  shipper: '',
  contractNo: '',
  transportCompany: '',
  poNo: '',
  containerType: '',
  bookingDate: '',
  brandName: '',
})

const summaryFields = [
  { key: 'terminal', label: '码头', source: 'terminal' },
  { key: 'country', label: '国家', source: 'destination_country' },
  { key: 'voyageNo', label: '航次', source: 'voyage_no' },
  { key: 'bookingNo', label: '订仓号', source: 'so_number' },
  { key: 'containerSo', label: '柜S/O', source: 'container_so' },
  { key: 'vesselName', label: '船名', source: 'vessel_name' },
  { key: 'contractNo', label: '合同号', source: 'contract_no' },
  { key: 'transportCompany', label: '运输公司', source: 'transport_company' },
  { key: 'containerType', label: '柜型', source: 'container_type' },
  { key: 'bookingDate', label: '截止日期', source: 'cutoff_date' },
  { key: 'brandName', label: '品牌名称', source: 'brand' },
] as const

const statusDot: Record<string, string> = {
  blue: 'bg-blue-500',
  orange: 'bg-amber-500',
  red: 'bg-rose-500',
}

const items = computed<ShippingMailLine[]>(() => previews.value.flatMap(preview => preview.items ?? []))

const recordRows = computed(() => {
  return batches.value.map((batch) => ({
    id: batch.id,
    subject: batch.subject || batch.filename || batch.file_name || batch.id,
    from: `解析 ${batch.parsed_count}/${batch.total_count} 条`,
    time: batch.created_at,
    status: batch.status === 'confirmed' ? '已确认' : batch.status === 'failed' ? '解析失败' : '待确认',
    tone: batch.status === 'confirmed' ? 'blue' : batch.status === 'failed' ? 'red' : 'orange',
  }))
})

const recordPage = ref(1)
const recordPageSize = ref(50)
const pagedRecordRows = computed(() => recordRows.value.slice((recordPage.value - 1) * recordPageSize.value, recordPage.value * recordPageSize.value))
const recordPageCount = computed(() => Math.max(1, Math.ceil(recordRows.value.length / recordPageSize.value)))
watch([recordPageSize], () => { recordPage.value = 1 })

const tableName = computed(() => `${summary.terminal || '待定码头'}SO排期表`)

const recognizedImages = computed(() => previews.value.flatMap(preview =>
  (preview.attachments ?? []).filter(attachment => attachment.kind === 'image' && attachment.text),
))
const cfsTables = computed(() => previews.value.flatMap(preview =>
  (preview.attachments ?? []).filter(attachment => attachment.layout === 'cfs_packing_list')
    .map(attachment => ({ ...attachment, rows: preview.items ?? [] })),
))
const hasCfsTable = computed(() => cfsTables.value.length > 0)
const warnings = computed(() => [...new Set(previews.value.flatMap(preview => preview.warnings ?? []))]
  .filter(warning => !hasCfsTable.value || !legacyCfsBookingWarnings.has(warning)))
const cfsRows = computed(() => cfsTables.value.flatMap(table => table.rows))
const cfsBookings = computed(() => {
  const bookings = new Map<string, ShippingMailLine[]>()
  for (const line of cfsRows.value) {
    const booking = line.booking_no?.trim()
    if (booking) bookings.set(booking, [...(bookings.get(booking) ?? []), line])
  }
  return bookings
})
const selectedCfsLines = computed(() => selectedCfsBooking.value === ALL_CFS_ROWS
  ? cfsRows.value
  : cfsBookings.value.get(selectedCfsBooking.value) ?? [])
const packingScheduleRowCount = computed(() => selectedBatchItem.value?.packing_schedule_rows ?? 0)
const linkedScheduleTaskIds = computed(() => selectedBatchItem.value?.status === 'confirmed'
  ? selectedBatchItem.value.task_ids ?? [] : [])

function previewMessage(title: string) {
  emit('notify', `界面预览：${title}尚未接入后端接口。`)
}

const accountStatus = computed(() => {
  if (!account.value?.configured) return '尚未配置邮箱，保存并连接后可同步邮件。'
  if (account.value.last_status === 'error') return `上次连接或同步失败：${account.value.last_error}`
  if (account.value.last_sync_at) return `上次成功同步：${account.value.last_sync_at.replace('T', ' ')}`
  if (account.value.last_status === 'connected') return '邮箱已连接，等待首次同步。'
  return '邮箱已配置，等待首次同步。'
})

const syncFeedback = computed(() => {
  if (syncInProgress.value) return { tone: 'pending', message: '正在同步邮箱，完成后会在这里显示结果。' }
  if (syncError.value) return { tone: 'error', message: syncError.value }
  const run = latestSyncRun.value
  if (!run) return null
  if (run.status !== 'ok') return { tone: 'error', message: `同步失败。${run.message || '请检查邮箱配置后重试。'}` }
  const result = run.fetched > 0
    ? run.message?.trim() || `拉取 ${run.fetched} 封，新增 ${run.imported} 封，生成 ${run.confirmed} 条 SO 排期。`
    : '没有新邮件。'
  return { tone: 'success', message: `同步完成。${result}` }
})

async function loadAccount() {
  const scope = mailboxScope
  try {
    const result = await getShippingMailAccount(props.factoryId)
    if (scope !== mailboxScope) return
    if (result.factory_id && result.factory_id !== props.factoryId) return
    account.value = result
    mailServer.value = result.port && result.port !== 993 ? `${result.host}:${result.port}` : result.host
    mailAddress.value = result.username
    mailFolder.value = result.folder || 'INBOX'
    accountError.value = ''
  } catch (error) {
    if (scope === mailboxScope) accountError.value = getApiErrorMessage(error)
  }
}

async function saveAndConnect() {
  if (!canImport.value) return
  const factoryId = props.factoryId
  const scope = mailboxScope
  let savedConfig = false
  accountBusy.value = true
  accountError.value = ''
  try {
    if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(mailAddress.value.trim()) || mailAddress.value.trim() === mailServer.value.trim()) {
      throw new Error('邮箱地址应填写完整邮箱，例如 xiaomei89@163.com，不能填写服务器地址')
    }
    if (!mailPassword.value.trim() && !account.value?.has_password) {
      throw new Error('请填写网易邮箱授权码')
    }
    if (!mailPassword.value.trim() && account.value?.username && mailAddress.value.trim() !== account.value.username) {
      throw new Error('更换邮箱地址后必须重新填写新邮箱的授权码')
    }
    const [host, portText] = mailServer.value.trim().split(':')
    const port = Number(portText) || 993
    const saved = await saveShippingMailAccount({
      factory_id: factoryId,
      host: (host ?? '').trim(),
      port,
      username: mailAddress.value.trim(),
      password: mailPassword.value,
      use_ssl: account.value?.use_ssl ?? true,
      folder: mailFolder.value.trim() || 'INBOX',
      enabled: account.value?.enabled ?? false,
    })
    if (scope !== mailboxScope) return
    account.value = saved
    savedConfig = true
    mailPassword.value = ''
    const tested = await testShippingMailAccount(factoryId)
    if (scope !== mailboxScope) return
    await loadAccount()
    if (scope === mailboxScope) emit('notify', tested.message || '邮箱连接成功。')
  } catch (error) {
    if (scope === mailboxScope && savedConfig) await loadAccount()
    if (scope !== mailboxScope) return
    const message = getApiErrorMessage(error)
    accountError.value = message
    emit('notify', `邮箱配置失败：${message}`)
  } finally {
    if (scope === mailboxScope) accountBusy.value = false
  }
}

async function loadLatestSyncRun(scope: number, expectedRunId?: string) {
  if (scope !== mailboxScope) return null
  const request = ++syncRunRequest
  try {
    const runs = (await listShippingMailRuns(props.factoryId)).filter(run => run.factory_id === props.factoryId)
    if (scope !== mailboxScope || request !== syncRunRequest) return null
    const previous = latestSyncRun.value
    const current = expectedRunId
      ? runs.find((run) => run.id === expectedRunId) ?? null
      : runs.find((run) => run.status === 'running') ?? runs[0] ?? null
    if (expectedRunId && !current) return null
    latestSyncRun.value = current
    if (current && current.status !== 'running' && (current.id !== previous?.id || previous?.status === 'running')) {
      await Promise.all([loadBatches(), loadAccount()])
    }
    return current
  } catch {
    return null
  } finally {
    if (scope === mailboxScope && request === syncRunRequest && latestSyncRun.value?.status === 'running') {
      clearTimeout(syncPollTimer)
      syncPollTimer = setTimeout(() => { void loadLatestSyncRun(scope, expectedRunId) }, 3000)
    }
  }
}

async function syncNow() {
  if (!canImport.value) return
  if (syncInProgress.value) return
  const scope = mailboxScope
  const factoryId = props.factoryId
  let expectedRunId = ''
  syncRunRequest++
  clearTimeout(syncPollTimer)
  syncError.value = ''
  syncing.value = true
  try {
    const requestId = createRandomUuidHex()
    expectedRunId = `mailrun-${factoryId}-${requestId}`
    const run = await syncShippingMailAccount(factoryId, { requestId })
    if (scope !== mailboxScope || run.factory_id !== factoryId) return
    latestSyncRun.value = run
    if (run.status === 'running') {
      void loadLatestSyncRun(scope, run.id)
    } else {
      await Promise.all([loadBatches(), loadAccount()])
    }
  } catch (error) {
    if (scope !== mailboxScope) return
    const status = isAxiosError(error) ? error.response?.status : undefined
    const uncertain = isAxiosError(error) && (!status || status === 408 || status >= 500)
    const run = uncertain && expectedRunId
      ? await loadLatestSyncRun(scope, expectedRunId)
      : status === 409 ? await loadLatestSyncRun(scope) : null
    if (scope !== mailboxScope || (run && (run.id === expectedRunId || run.status === 'running'))) return
    syncError.value = uncertain ? '暂未确认同步结果，请刷新页面查看同步记录。' : `同步失败。${getApiErrorMessage(error)}`
  } finally {
    if (scope === mailboxScope) syncing.value = false
  }
}

watch([() => props.factoryId, canImport], () => {
  const scope = ++mailboxScope
  readingClipboard.value = false
  clearTimeout(syncPollTimer)
  latestSyncRun.value = null
  syncError.value = ''
  syncing.value = false
  confirming.value = false
  creatingModule.value = false
  resetDraftSource()
  account.value = null
  accountBusy.value = false
  accountError.value = ''
  mailServer.value = ''
  mailAddress.value = ''
  mailFolder.value = 'INBOX'
  mailPassword.value = ''
  batches.value = []
  selectedBatchIds.value = []
  if (canImport.value) {
    void loadAccount()
    void loadLatestSyncRun(scope)
  } else {
    recordsOpen.value = true
  }
  void loadBatches()
}, { immediate: true, flush: 'sync' })

onMounted(() => window.addEventListener('paste', onPaste))
onUnmounted(() => {
  window.removeEventListener('paste', onPaste)
  mailboxScope++
  draftSourceVersion++
  clearTimeout(syncPollTimer)
})

function onFileChange(event: Event) {
  const input = event.target as HTMLInputElement
  const files = Array.from(input.files ?? [])
  input.value = ''
  setFiles(files)
}

function onDrop(event: DragEvent) {
  setFiles([...(event.dataTransfer?.files ?? [])])
}

function fileExtension(filename: string) {
  return /\.[^.]+$/.exec(filename.toLowerCase())?.[0] ?? ''
}

function importClipboardFiles(files: File[]) {
  setFiles(files.map((file, index) => {
    const extension = clipboardImageExtensions[file.type]
    if (!extension || supportedExtensions.has(fileExtension(file.name))) return file
    return new File([file], `粘贴图片${files.length > 1 ? index + 1 : ''}${extension}`, { type: file.type })
  }))
}

async function pasteClipboardImages() {
  if (submittingModule.value || readingClipboard.value) return
  pasteArea.value?.focus()
  if (!navigator.clipboard?.read) {
    loadError.value = '请在虚线框内按 Ctrl+V 粘贴截图。'
    return
  }

  const scope = mailboxScope
  const source = draftSourceVersion
  readingClipboard.value = true
  loadError.value = ''
  try {
    const items = await navigator.clipboard.read()
    const files = await Promise.all(items.flatMap(item => {
      const type = item.types.find(type => clipboardImageExtensions[type])
      return type ? [item.getType(type).then(blob => new File([blob], 'clipboard', { type }))] : []
    }))
    if (scope !== mailboxScope || source !== draftSourceVersion) return
    if (!files.length) {
      loadError.value = '剪贴板里没有可识别的图片。请复制截图后再粘贴。'
      return
    }
    importClipboardFiles(files)
  } catch {
    if (scope === mailboxScope && source === draftSourceVersion) {
      loadError.value = '浏览器无法通过按钮读取剪贴板，请在虚线框内按 Ctrl+V 粘贴截图。'
    }
  } finally {
    if (scope === mailboxScope) readingClipboard.value = false
  }
}

function onPaste(event: ClipboardEvent) {
  if (!canImport.value) return
  const data = event.clipboardData
  if (!data || event.defaultPrevented || submittingModule.value) return
  if (event.target instanceof Element && event.target.closest('input, textarea, select, [contenteditable]:not([contenteditable="false"]), [role="dialog"]')) return

  let files = Array.from(data.files ?? [])
  if (!files.length) {
    files = Array.from(data.items ?? []).flatMap(item => {
      const file = item.kind === 'file' ? item.getAsFile() : null
      return file ? [file] : []
    })
  }
  if (files.length) {
    event.preventDefault()
    importClipboardFiles(files)
    return
  }

  const text = data.getData('text/plain').trim()
  if (!text) return
  event.preventDefault()
  if (text.split(/\r?\n/).every(line => /^(?:file:\/\/|[a-z]:[\\/]|\\\\)/i.test(line.trim()))) {
    loadError.value = '剪贴板中只有文件路径。请把原文件拖进上传区，或点击上传。'
    return
  }
  const file = new File([text], '粘贴文档.txt', { type: 'text/plain' })
  if (file.size > 1_000_000) {
    loadError.value = '粘贴文字超过 1 MB，请分段复制。'
    return
  }
  setFiles([file])
}

function editSummaryField(key: keyof typeof summary) {
  editedSummary.add(key)
  const item = selectedBatchItem.value
  if (key !== 'bookingNo' || !storedImapBatch.value || item?.status !== 'pending'
    || editedSummary.has('containerSo') || item.fields?.booking_format === 'Delivery Order') return
  const original = String(item.fields?.booking_no || item.fields?.so_number || '').trim()
  const container = String(item.fields?.container_so || item.fields?.so_number || '').trim()
  if (original && original === container) summary.containerSo = summary.bookingNo
}

function resetSummary() {
  editedSummary.clear()
  for (const field of Object.keys(summary) as Array<keyof typeof summary>) summary[field] = ''
}

function resetDraftSource(files: File[] = []) {
  draftSourceVersion++
  duplicateReview.value = null
  selectedFiles.value = files
  previews.value = []
  selectedBatchId.value = ''
  selectedBatchItem.value = null
  parsedBatchItems.value = []
  storedImapBatch.value = false
  newlyParsedItemIds.value = new Set()
  selectedCfsBooking.value = ''
  confirmedTaskId.value = ''
  scheduleSuppliedPo.value = false
  parsing.value = false
  batchLoading.value = false
  createError.value = ''
  resetSummary()
  loadError.value = ''
  return draftSourceVersion
}

function setFiles(files: File[]) {
  if (submittingModule.value || !files.length) return
  if (files.length > 20) {
    loadError.value = '一次最多解析 20 个文件。'
    return
  }
  const unsupported = files.find(file => !supportedExtensions.has(fileExtension(file.name)))
  if (unsupported) {
    loadError.value = `无法解析 ${unsupported.name}。请选择 .eml、PDF、DOCX、Excel、TXT、PNG、JPG 或 WebP。`
    return
  }
  emit('notify', `已选择 ${files.length} 个文件，正在自动解析…`)
  void parseSelected(files)
}

function openFilePicker() {
  if (!submittingModule.value) fileInput.value?.click()
}

async function fillPoFromSchedule() {
  const contract = summary.contractNo.trim().toLowerCase()
  if ((summary.poNo && summary.brandName) || !contract) return
  const source = draftSourceVersion
  try {
    const items = await searchScheduleProducts(props.factoryId, summary.contractNo.trim())
    if (source !== draftSourceVersion || summary.contractNo.trim().toLowerCase() !== contract) return
    const candidates = items.filter(item => String(item.contract_no || '').trim().toLowerCase() === contract)
    const matched = candidates.length === 1 ? candidates[0] : undefined
    if (matched?.customer_po && !summary.poNo) {
      summary.poNo = String(matched.customer_po)
      scheduleSuppliedPo.value = true
    }
    if (!summary.brandName && matched?.brand && !editedSummary.has('brandName')) {
      summary.brandName = String(matched.brand)
    }
  } catch {
    // keep PO/brand empty when schedule lookup fails
  }
}

function applyFields(preview: ShippingMailPreview) {
  if (preview.attachments?.some(attachment => attachment.review_only)) return
  const fields = preview.fields ?? {}
  const str = (key: string) => (typeof fields[key] === 'string' ? (fields[key] as string) : '')
  if (!summary.terminal) summary.terminal = str('terminal')
  if (!summary.fromPort) summary.fromPort = str('from_port')
  if (!summary.toPort) summary.toPort = str('to_port')
  if (!summary.country) summary.country = str('destination_country')
  if (!summary.voyageNo) summary.voyageNo = str('voyage_no')
  if (!summary.bookingNo) summary.bookingNo = str('booking_no') || str('so_number')
  const delivery = str('booking_format') === 'Delivery Order'
  if (!summary.containerSo && !delivery) summary.containerSo = str('container_so') || str('so_number')
  if (!summary.vesselName) summary.vesselName = str('vessel_name')
  if (!summary.shipper) summary.shipper = str('shipper')
  summary.transportCompany = str('transport_company').trim() || str('transportCompany').trim()
  if (!summary.contractNo) {
    // The parser already returned the complete contract. Never append a search suffix a second time.
    summary.contractNo = str('contract_no')
  }
  if (!summary.poNo || scheduleSuppliedPo.value) {
    const lines = preview.items ?? []
    const original = str('po_no') || str('customer_po')
    const values = new Set(lines.map(line => String(line.customer_po || '').trim()).filter(Boolean))
    const po = original || (values.size === 1 ? [...values][0] : '')
    if (po) {
      summary.poNo = po
      scheduleSuppliedPo.value = !original && !!preview.warnings?.some(w => w.startsWith('已按合同号 ') && w.includes('带出'))
    }
  }
  const firstLine = preview.items?.[0]
  if (firstLine) {
    if (!summary.bookingNo) summary.bookingNo = String(firstLine.booking_no || '').trim()
    if (!summary.containerSo && !delivery) summary.containerSo = String(firstLine.booking_no || '').trim()
    if (!summary.contractNo && !delivery) summary.contractNo = String(firstLine.contract_no || '').trim()
  }
  if (!summary.brandName) summary.brandName = str('brand') || str('brand_name')
  if (!summary.containerType) summary.containerType = str('container_type')
  if (!summary.bookingDate) summary.bookingDate = str('cutoff_date')
  void fillPoFromSchedule()
}

function resolveDuplicates(includeDuplicates: boolean) {
  const review = duplicateReview.value
  if (!review || parsing.value || review.factoryId !== props.factoryId) return
  const files = selectedFiles.value
  if (includeDuplicates) void parseSelected(files, review.confirmation)
  else void parseSelected(files.filter((_, index) => !review.indices.includes(index)))
}

function checkMailSource(batch: ShippingMailBatch | null, items: ShippingMailBatchItem[]) {
  if ([batch, ...items].some(row => row?.factory_id && row.factory_id !== props.factoryId)) {
    throw new Error('邮件来源厂区不一致，请刷新后重新选择。')
  }
}

async function parseSelected(files = selectedFiles.value, confirmation?: string) {
  if (!canImport.value) return
  if (submittingModule.value || (parsing.value && files === selectedFiles.value)) return
  if (!files.length) {
    emit('notify', '请先粘贴、拖入或上传邮件、文档或图片。')
    return
  }
  const source = resetDraftSource(files)
  const factoryId = props.factoryId
  parsing.value = true
  try {
    const result = confirmation
      ? await createShippingMailBatch(factoryId, files, confirmation)
      : await createShippingMailBatch(factoryId, files)
    if (source !== draftSourceVersion) return
    const stored = [...result.items, ...(result.existing_items ?? [])]
    checkMailSource(result.batch, stored)
    newlyParsedItemIds.value = new Set(result.items.map(item => item.id))
    setStoredItems(stored, result.batch?.id ?? '')
    if (result.batch) batches.value = [result.batch, ...batches.value.filter(batch => batch.id !== result.batch?.id)]
    await loadBatches()
    if (source !== draftSourceVersion) return
    emit('notify', stored.length ? `解析记录中已有 ${stored.length} 份资料，可打开查看。` : '没有可查看的解析结果。')
  } catch (error) {
    if (source !== draftSourceVersion) return
    const detail = isAxiosError(error) && error.response?.status === 409 ? error.response.data?.detail : null
    if (detail?.code === 'shipping_duplicate_confirmation' && typeof detail.confirmation === 'string'
      && Array.isArray(detail.indices) && detail.indices.length
      && detail.indices.every((index: number) => Number.isInteger(index) && index >= 0 && index < files.length)) {
      duplicateReview.value = { factoryId, confirmation: detail.confirmation, indices: detail.indices }
      emit('notify', '发现其他厂区已收录的原件，请先核对本批文件。')
      return
    }
    loadError.value = getApiErrorMessage(error)
    emit('notify', `解析失败：${loadError.value}`)
  } finally {
    if (source === draftSourceVersion) parsing.value = false
  }
}

function useStoredItem(item: ShippingMailBatchItem) {
  resetSummary()
  scheduleSuppliedPo.value = false
  createError.value = ''
  selectedBatchId.value = item.batch_id || selectedBatchId.value
  selectedBatchItem.value = item
  confirmedTaskId.value = item.status === 'confirmed' ? String(item.task_ids?.[0] || '') : ''
  const rows = (item.items ?? []).map((line, i) => ({ ...line, ...item.factoryAssignments?.[i] }))
  const attachments = item.attachments?.length ? item.attachments : (
    item.status === 'needs_review' && rows.some(line => line.booking_no)
      ? [{ filename: item.filename, kind: 'image', layout: 'cfs_packing_list' as const, review_only: true }]
      : []
  )
  const preview = {
    filename: item.filename, fields: item.fields ?? {}, items: rows, attachments,
    warnings: item.warnings ?? [], status: item.status,
  }
  previews.value = [preview]
  selectedCfsBooking.value = cfsRows.value.length ? ALL_CFS_ROWS : ''
  applyFields(preview)
  const companies = item.factoryMatch?.carriers ?? []
  if (item.status === 'pending' && !summary.transportCompany && companies.length === 1) {
    summary.transportCompany = companies[0]!
  }
}

function setStoredItems(items: ShippingMailBatchItem[], batchId: string, selected = items[0]) {
  collectMailAddresses(items.map(item => item.origin_port_detail))
  selectedBatchId.value = batchId
  parsedBatchItems.value = items
  if (selected) useStoredItem(selected)
}

function selectStoredItem(event: Event) {
  const id = (event.target as HTMLSelectElement).value
  const item = parsedBatchItems.value.find(entry => entry.id === id)
  if (item) {
    draftSourceVersion++
    useStoredItem(item)
  }
}

const missingBooking = computed(() => previews.value.length > 0 && !hasCfsTable.value && !packingScheduleRowCount.value && !summary.bookingNo && !summary.contractNo)

async function ensureConfirmedTask(modules?: string[]): Promise<string | null> {
  if (!canConfirm.value || hasCfsTable.value) return null
  const item = selectedBatchItem.value
  if (!selectedBatchId.value || !item) {
    createError.value = selectedBatchId.value
      ? '请先重新打开有邮件明细的解析记录，再创建单据。'
      : '请先上传并解析邮件或附件，再创建单据。'
    return null
  }
  if (confirmedTaskId.value) return confirmedTaskId.value
  if (item.status !== 'pending') {
    createError.value = '此解析记录暂时无法生成排期，请核对识别结果。'
    return null
  }
  if (!summary.bookingNo.trim()) {
    createError.value = '没有识别到订舱号/订舱信息，无法创建排期；请上传订舱确认邮件，或在上方补填订舱号后再试。'
    return null
  }
  const scope = mailboxScope
  const source = draftSourceVersion
  const factoryId = props.factoryId
  createError.value = ''
  // Fixed display defaults and schedule suggestions are not independent mail evidence.
  const supplied = (field: keyof typeof summary, source: string) =>
    editedSummary.has(field) || item.fields?.[source] ? summary[field].trim() : ''
  const overrides = {
    so_number: summary.bookingNo.trim(),
    contract_no: supplied('contractNo', 'contract_no'),
    transport_company: editedSummary.has('transportCompany') || item.fields?.transport_company || item.fields?.transportCompany
      ? summary.transportCompany.trim() : '',
    po_no: scheduleSuppliedPo.value ? '' : summary.poNo.trim(),
    container_type: summary.containerType.trim(),
    brand: supplied('brandName', 'brand'),
    from_port: summary.fromPort.trim(),
    to_port: summary.toPort.trim(),
    destination_country: summary.country.trim(),
    voyage_no: summary.voyageNo.trim(),
    vessel_name: summary.vesselName.trim(),
    container_so: supplied('containerSo', 'container_so'),
    shipper: supplied('shipper', 'shipper'),
    cutoff_date: supplied('bookingDate', 'cutoff_date'),
    terminal: summary.terminal.trim(),
  }
  confirming.value = true
  try {
    const changes: Record<string, string> = canEditSummary.value ? overrides : {}
    // Reopened IMAP drafts can lack an SO. Never write back unrelated display defaults or suggestions.
    if (storedImapBatch.value) {
      for (const { key, source } of summaryFields) {
        if (key !== 'transportCompany' && editedSummary.has(key) && overrides[source]) {
          changes[source] = overrides[source]
        }
      }
      if (!item.fields?.so_number) changes.so_number = overrides.so_number
      if (changes.so_number && !editedSummary.has('containerSo') && item.fields?.container_so
        && summary.containerSo.trim() === changes.so_number && item.fields.container_so !== changes.so_number) {
        changes.container_so = changes.so_number
      }
    }
    const confirmed = await confirmShippingMailBatch(selectedBatchId.value, factoryId, [item.id], changes, modules)
    if (source !== draftSourceVersion) return null
    const taskId = String((confirmed.tasks?.[0] as { id?: string } | undefined)?.id || '')
    confirmedTaskId.value = taskId
    const confirmedItem = { ...item, status: 'confirmed', task_ids: taskId ? [taskId] : [] }
    selectedBatchItem.value = confirmedItem
    parsedBatchItems.value = parsedBatchItems.value.map(entry => entry.id === item.id ? confirmedItem : entry)
    emit('notify', '已确认该解析记录，可查看排期关联。')
    await loadBatches()
    return taskId || null
  } catch (error) {
    if (source === draftSourceVersion) createError.value = `创建失败：${getApiErrorMessage(error)}`
    return null
  } finally {
    if (scope === mailboxScope) confirming.value = false
  }
}

async function createModule(target: 'so' | 'truck' | 'supplement' | 'customs') {
  if (!canCreateDocument.value || moduleCreationBusy.value) return
  const queueTarget = target === 'so' ? 'cabinet' : target === 'truck' ? 'truck' : null
  if (hasCfsTable.value) {
    const lines = selectedCfsLines.value
    if (!queueTarget || !lines.length) {
      createError.value = queueTarget ? '此记录没有可导入的 CFS 明细。' : '请选择柜货单或车单。'
      return
    }
    queuePackingLines(props.factoryId, lines, queueTarget)
    if (target === 'so' || target === 'truck') emit('open-module', target)
    return
  }
  const scope = mailboxScope
  const source = draftSourceVersion
  const factoryId = props.factoryId
  const module = target
  creatingModule.value = true
  try {
    const taskId = await ensureConfirmedTask()
    if (!taskId || source !== draftSourceVersion || !canCreateDocument.value) return
    if (module !== 'customs') {
      const result = await generateShippingDocs(factoryId, taskId, [module])
      if (source !== draftSourceVersion) return
      emit('notify', result.docs.length ? `已创建 ${result.docs.length} 份文件。` : '文件已存在，正在打开模块。')
    }
    emit('open-module', module, taskId)
  } catch (error) {
    if (source === draftSourceVersion) createError.value = `创建失败：${getApiErrorMessage(error)}`
  } finally {
    if (scope === mailboxScope) creatingModule.value = false
  }
}

async function importFactorySchedule() {
  if (moduleCreationBusy.value) return
  if (linkedScheduleTaskIds.value.length) {
    emit('open-schedule', linkedScheduleTaskIds.value)
    return
  }
  if (!canConfirm.value) return
  const item = selectedBatchItem.value
  if (!packingScheduleRowCount.value || !item || !selectedBatchId.value) {
    const source = draftSourceVersion
    const taskId = await ensureConfirmedTask()
    if (taskId && source === draftSourceVersion) emit('open-schedule', [taskId])
    return
  }

  const scope = mailboxScope
  const source = draftSourceVersion
  const rowCount = packingScheduleRowCount.value
  createError.value = ''
  confirming.value = true
  try {
    const result = await importShippingPackingSchedule(selectedBatchId.value, props.factoryId, item.id)
    if (source !== draftSourceVersion) return
    const taskIds = result.tasks.map(task => String(task.id || '')).filter(Boolean)
    if (!taskIds.length) throw new Error('没有收到工厂排期编号')
    emit('notify', `已导入 ${rowCount} 行明细，共 ${taskIds.length} 组工厂排期。`)
    emit('open-schedule', taskIds)
  } catch (error) {
    if (source === draftSourceVersion) createError.value = `工厂排期导入失败：${getApiErrorMessage(error)}`
  } finally {
    if (scope === mailboxScope) confirming.value = false
  }
}

const draftPanel = ref<HTMLElement>()
async function openBatch(batchId: string, itemId?: string) {
  if (!batchId || submittingModule.value) return
  const source = resetDraftSource()
  selectedBatchId.value = batchId
  batchLoading.value = true
  try {
    const detail = await getShippingMailBatch(props.factoryId, batchId)
    if (source !== draftSourceVersion) return
    checkMailSource(detail.batch, detail.items)
    if (detail.batch.id !== batchId || detail.items.some(item => item.batch_id && item.batch_id !== batchId)) {
      throw new Error('邮件批次不一致，请刷新后重新选择。')
    }
    if (!detail.items.length) {
      loadError.value = '该解析记录没有邮件明细'
      return
    }
    const selected = itemId ? detail.items.find(entry => entry.id === itemId) : undefined
    if (itemId && !selected) {
      loadError.value = '关联邮件不存在，请刷新核对。'
      return
    }
    storedImapBatch.value = detail.batch.source === 'imap'
    setStoredItems(detail.items, batchId, selected)
    if (selected) {
      await nextTick()
      if (source !== draftSourceVersion) return
      draftPanel.value?.scrollIntoView?.({ block: 'start' })
    }
    createError.value = ''
    loadError.value = ''
  } catch (error) {
    if (source === draftSourceVersion) loadError.value = getApiErrorMessage(error)
  } finally {
    if (source === draftSourceVersion) batchLoading.value = false
  }
}

defineExpose({ openBatch })

async function createFromBatch(batchId: string, module: 'so' | 'truck' | 'supplement' | 'customs') {
  if (!batchId || moduleCreationBusy.value) return
  const scope = mailboxScope
  await openBatch(batchId)
  if (scope !== mailboxScope || selectedBatchId.value !== batchId || !selectedBatchItem.value) return
  if (parsedBatchItems.value.length > 1) {
    emit('notify', '请在识别结果中选择文件，再导入出货单。')
    return
  }
  await createModule(module)
}

function onCreateFromRecord(event: Event, batchId: string) {
  const select = event.target as HTMLSelectElement
  const module = select.value as 'so' | 'truck' | 'supplement' | 'customs' | ''
  select.value = ''
  if (module) void createFromBatch(batchId, module)
}

function askDeleteBatch(batchId: string) {
  pendingBatchDelete.value = batchId
  window.setTimeout(() => {
    if (pendingBatchDelete.value === batchId) pendingBatchDelete.value = ''
  }, 5000)
}

async function confirmDeleteBatch(batchId: string) {
  if (!canWrite.value || submittingModule.value) return
  deletingBatch.value = true
  try {
    await deleteShippingMailBatch(props.factoryId, batchId)
    pendingBatchDelete.value = ''
    if (selectedBatchId.value === batchId) resetDraftSource()
    await loadBatches()
    emit('notify', '解析记录已删除。')
  } catch (error) {
    loadError.value = getApiErrorMessage(error)
  } finally {
    deletingBatch.value = false
  }
}

async function loadBatches() {
  const scope = mailboxScope
  const request = ++batchListRequest
  recordsLoading.value = true
  recordsError.value = ''
  try {
    const result = await listShippingMailBatches(props.factoryId)
    if (scope !== mailboxScope || request !== batchListRequest) return
    batches.value = result.filter(batch => !batch.factory_id || batch.factory_id === props.factoryId)
    recordPage.value = Math.min(recordPage.value, recordPageCount.value)
    const ids = new Set(batches.value.map((batch) => batch.id))
    selectedBatchIds.value = selectedBatchIds.value.filter((id) => ids.has(id))
  } catch (error) {
    if (scope === mailboxScope && request === batchListRequest) recordsError.value = getApiErrorMessage(error)
  } finally {
    if (scope === mailboxScope && request === batchListRequest) recordsLoading.value = false
  }
}

const selectableBatchIds = computed(() => recordRows.value.filter((row) => row.id).map((row) => row.id))
const allBatchesSelected = computed(() => selectableBatchIds.value.length > 0 && selectableBatchIds.value.every((id) => selectedBatchIds.value.includes(id)))

function toggleBatch(id: string) {
  selectedBatchIds.value = selectedBatchIds.value.includes(id)
    ? selectedBatchIds.value.filter((value) => value !== id)
    : [...selectedBatchIds.value, id]
  bulkDeleteArmed.value = false
}

function onToggleAll(event: Event) {
  const checked = (event.target as HTMLInputElement).checked
  selectedBatchIds.value = checked ? [...selectableBatchIds.value] : []
  bulkDeleteArmed.value = false
}

async function bulkDeleteBatches() {
  if (!canWrite.value || !selectedBatchIds.value.length || submittingModule.value) return
  if (!bulkDeleteArmed.value) {
    bulkDeleteArmed.value = true
    window.setTimeout(() => { bulkDeleteArmed.value = false }, 5000)
    return
  }
  bulkDeleting.value = true
  try {
    let deleted = 0
    for (const batchId of [...selectedBatchIds.value]) {
      try {
        await deleteShippingMailBatch(props.factoryId, batchId)
        if (selectedBatchId.value === batchId) resetDraftSource()
        deleted += 1
      } catch {
        // continue deleting the rest
      }
    }
    selectedBatchIds.value = []
    bulkDeleteArmed.value = false
    await loadBatches()
    emit('notify', `已删除 ${deleted} 条解析记录。`)
  } finally {
    bulkDeleting.value = false
  }
}

async function deleteAllBatches() {
  if (!canWrite.value || !batches.value.length || submittingModule.value) return
  if (!clearAllArmed.value) {
    clearAllArmed.value = true
    window.setTimeout(() => { clearAllArmed.value = false }, 5000)
    return
  }
  bulkDeleting.value = true
  try {
    let deleted = 0
    for (const batch of [...batches.value]) {
      try {
        await deleteShippingMailBatch(props.factoryId, batch.id)
        deleted += 1
      } catch {
        // continue deleting the rest
      }
    }
    selectedBatchIds.value = []
    resetDraftSource()
    clearAllArmed.value = false
    await loadBatches()
    emit('notify', `已清空 ${deleted} 条解析记录。`)
  } finally {
    bulkDeleting.value = false
  }
}

async function toggleRecords() {
  recordsOpen.value = !recordsOpen.value
  if (recordsOpen.value) await loadBatches()
}

async function refreshRecords() {
  await loadBatches()
  emit('notify', '解析记录已刷新。')
}
</script>

<template>
  <div class="space-y-4">
    <div class="flex flex-wrap items-center justify-between gap-2">
      <div class="min-w-0">
        <h2 class="text-[16px] font-bold tracking-[-0.02em] text-emerald-950">邮件导入</h2>
        <p class="mt-0.5 text-[11px] text-slate-500">{{ canImport ? '识别订舱号、合同号和航次等资料，核对后生成 SO 排期表。' : '打开解析记录，查看本厂区的邮件资料和关联排期。' }}</p>
      </div>
      <span v-if="permissionSummary" class="inline-flex h-8 items-center gap-1.5 rounded-lg border border-emerald-200 bg-emerald-50 px-2.5 text-[11px] font-medium text-emerald-900">
        <ShieldCheck class="size-3.5" aria-hidden="true" />船务权限 · {{ permissionSummary }}
      </span>
    </div>

    <section v-if="canImport" class="rounded-xl border border-emerald-100/80 bg-gradient-to-b from-white to-emerald-50/50 p-4" aria-label="上传邮件">
      <div
        ref="pasteArea"
        class="flex flex-col items-center justify-center rounded-xl border-2 border-dashed border-emerald-300/70 bg-emerald-50/40 px-4 py-6 text-center focus-within:border-emerald-500 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-emerald-600"
        :class="{ 'cursor-pointer': !submittingModule }"
        role="group"
        tabindex="0"
        aria-label="选择、粘贴或拖入邮件、文档和图片"
        :aria-disabled="submittingModule || undefined"
        @click="openFilePicker"
        @keydown.enter.self.prevent="openFilePicker"
        @keydown.space.self.prevent="openFilePicker"
        @dragover.prevent
        @drop.prevent="onDrop"
      >
        <span class="flex size-12 items-center justify-center rounded-full bg-emerald-100 text-emerald-700">
          <CloudUpload class="size-7" aria-hidden="true" />
        </span>
        <p class="mt-3 text-[13px] font-semibold text-emerald-950">点击选择文件，按 Ctrl+V 粘贴文档或截图，也可拖入文件</p>
        <p class="mt-1 text-[11px] text-emerald-800/70">支持 .eml / PDF / DOCX / Excel / TXT / PNG / JPG / WebP</p>
        <div class="mt-3 flex flex-wrap justify-center gap-2">
          <button
            type="button"
            class="h-9 rounded-lg bg-emerald-800 px-3 text-[12px] font-semibold text-white hover:bg-emerald-900 disabled:opacity-60"
            :disabled="readingClipboard || submittingModule"
            @click.stop="pasteClipboardImages"
          >
            {{ readingClipboard ? '读取剪贴板中…' : '粘贴图片' }}
          </button>
          <button
            type="button"
            class="h-9 rounded-lg border border-emerald-200 bg-white px-3 text-[12px] font-semibold text-emerald-900 hover:bg-emerald-50 disabled:opacity-60"
            :disabled="submittingModule"
            @click.stop="openFilePicker"
          >
            选择文件
          </button>
        </div>
        <input ref="fileInput" type="file" :accept="acceptedExtensions" multiple class="hidden" :disabled="submittingModule" @click.stop @change="onFileChange">
      </div>
      <div class="mt-3 flex flex-wrap items-center gap-2">
        <button
          type="button"
          class="inline-flex h-9 items-center gap-1.5 rounded-lg bg-emerald-800 px-4 text-[12px] font-semibold text-white shadow-sm transition hover:bg-emerald-900 disabled:opacity-60"
          :disabled="parsing || submittingModule || !!duplicateReview"
          @click="parseSelected()"
        >
          {{ parsing ? '解析中…' : `解析资料（${selectedFiles.length}个）` }}
        </button>
        <button
          type="button"
          class="inline-flex h-9 items-center gap-1.5 rounded-lg border border-emerald-200 bg-emerald-100 px-4 text-[12px] font-semibold text-emerald-900 shadow-sm transition hover:bg-emerald-200 disabled:opacity-60"
          :disabled="parsing || submittingModule || !!duplicateReview"
          @click="parseSelected()"
        >
          AI自动解析
        </button>
        <span v-if="selectedFiles.length" class="text-[11px] text-slate-500">
          {{ selectedFiles.map((file) => file.name).join('、') }}
        </span>
      </div>
      <div v-if="duplicateReview" role="alert" class="mt-3 rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-950">
        <p class="font-semibold">其他厂区已收录以下 {{ duplicateReview.indices.length }} 份相同原件</p>
        <ul class="my-2 max-h-32 list-disc overflow-y-auto pl-5">
          <li v-for="index in duplicateReview.indices" :key="index" class="break-all">{{ selectedFiles[index]?.name }}</li>
        </ul>
        <p>本批尚未保存。确认后，{{ currentFactoryName }} 将独立收录，其他厂区的记录保持不变。</p>
        <div class="mt-3 flex flex-wrap gap-2">
          <button type="button" class="rounded-md border border-amber-300 bg-white px-3 py-2" @click="resetDraftSource()">取消本批</button>
          <button v-if="selectedFiles.length > duplicateReview.indices.length" type="button"
            class="rounded-md border border-emerald-600 bg-white px-3 py-2 text-emerald-800" @click="resolveDuplicates(false)">
            只收录其余 {{ selectedFiles.length - duplicateReview.indices.length }} 份
          </button>
          <button type="button" class="rounded-md bg-emerald-800 px-3 py-2 font-semibold text-white" @click="resolveDuplicates(true)">
            确认收录到{{ currentFactoryName }}
          </button>
        </div>
      </div>
      <p v-if="loadError" role="alert" class="mt-2 text-[11px] text-rose-600">{{ loadError }}</p>
    </section>

    <section v-if="canImport" class="rounded-xl border border-emerald-100/80 bg-gradient-to-b from-white to-emerald-50/50 p-4" aria-label="从邮箱直接导入">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <h3 class="text-[13px] font-bold text-emerald-950">从邮箱直接导入</h3>
        <label class="flex items-center gap-1.5 text-[11px] text-slate-500">
          厂区
          <select :value="props.factoryId" class="h-7 rounded-lg border border-emerald-200 bg-white px-2 text-[11px] font-semibold text-emerald-900" @change="emit('select-factory', ($event.target as HTMLSelectElement).value)">
            <option v-for="id in authorizedFactories ?? SHIPPING_FACTORY_IDS" :key="id" :value="id">{{ shippingFactoryProfiles[id].label }}</option>
          </select>
        </label>
      </div>
      <div class="mt-3 max-w-2xl space-y-2.5">
        <label class="flex items-center gap-3">
          <span class="w-20 shrink-0 text-right text-[12px] text-slate-600">邮件服务器</span>
          <input v-model="mailServer" type="text" placeholder="imap.example.com" class="h-9 min-w-0 flex-1 rounded-lg border border-emerald-100 bg-white px-3 text-[12px] text-slate-800 outline-none transition placeholder:text-slate-400 focus:border-emerald-500 focus:ring-3 focus:ring-emerald-500/15">
        </label>
        <label class="flex items-center gap-3">
          <span class="w-20 shrink-0 text-right text-[12px] text-slate-600">邮箱地址</span>
          <input v-model="mailAddress" type="email" placeholder="shipping@example.com" class="h-9 min-w-0 flex-1 rounded-lg border border-emerald-100 bg-white px-3 text-[12px] text-slate-800 outline-none transition placeholder:text-slate-400 focus:border-emerald-500 focus:ring-3 focus:ring-emerald-500/15">
        </label>
        <label class="flex items-center gap-3">
          <span class="w-20 shrink-0 text-right text-[12px] text-slate-600">收件夹</span>
          <input v-model="mailFolder" type="text" placeholder="INBOX" class="h-9 min-w-0 flex-1 rounded-lg border border-emerald-100 bg-white px-3 text-[12px] text-slate-800 outline-none focus:border-emerald-500 focus:ring-3 focus:ring-emerald-500/15">
        </label>
        <p class="pl-[92px] text-[11px] text-slate-600">同一邮箱的每个收件夹只能绑定一个厂区。共用邮箱时，请先在邮箱里按厂区分拣邮件。</p>
        <label class="flex items-center gap-3">
          <span class="w-20 shrink-0 text-right text-[12px] text-slate-600">授权码 / 密码</span>
          <input v-model="mailPassword" type="password" :placeholder="account?.has_password ? '已保存，留空不修改' : '网易邮箱请填授权码'" class="h-9 min-w-0 flex-1 rounded-lg border border-emerald-100 bg-white px-3 text-[12px] text-slate-800 outline-none transition placeholder:text-slate-400 focus:border-emerald-500 focus:ring-3 focus:ring-emerald-500/15">
        </label>
      </div>
      <p class="mt-2 text-[11px] text-amber-700">
        网易 163/126 邮箱请填写弹窗上方那串授权码（通常 16 位）；「使用设备」名称最多 10 个字符，不是授权码。
      </p>
      <div class="mt-4 flex flex-wrap items-center gap-2">
        <button type="button" class="inline-flex h-9 items-center gap-1.5 rounded-lg bg-blue-600 px-4 text-[12px] font-semibold text-white shadow-sm transition hover:bg-blue-700 disabled:opacity-60" :disabled="accountBusy || syncInProgress" @click="saveAndConnect">
          {{ accountBusy ? '连接中…' : '保存并连接' }}
        </button>
        <button type="button" class="inline-flex h-9 items-center gap-1.5 rounded-lg border border-emerald-200 bg-emerald-50 px-4 text-[12px] font-semibold text-emerald-900 transition hover:bg-emerald-100 disabled:opacity-60" :disabled="syncInProgress || accountBusy || !account?.configured || !account?.has_password" @click="syncNow">
          <RefreshCw class="size-3.5" :class="syncInProgress ? 'motion-safe:animate-spin' : ''" aria-hidden="true" />{{ syncInProgress ? '同步中…' : '立即同步' }}
        </button>
      </div>
      <p v-if="!canConfirm" class="mt-2 text-xs text-slate-600">手动同步仅收件，需由有确认权限的人员核对后生成排期。</p>
      <p v-else-if="!canWrite" class="mt-2 text-xs text-slate-600">手动同步可生成排期，自动制单需维护权限。</p>
      <div role="status" aria-atomic="true">
        <p v-if="syncFeedback" class="mt-2 w-fit max-w-full rounded-lg border px-3 py-2 text-[12px] font-medium break-words" :class="syncFeedback.tone === 'error' ? 'border-rose-200 bg-rose-50 text-rose-800' : 'border-emerald-200 bg-emerald-50 text-emerald-900'">
          {{ syncFeedback.message }}
        </p>
      </div>
      <p v-if="accountError || !syncInProgress" class="mt-2 text-[11px]" :class="accountError || account?.last_status === 'error' ? 'text-rose-600' : 'text-emerald-800/70'">
        {{ accountError || accountStatus }}
        <button v-if="accountError" type="button" class="ml-2 font-semibold underline underline-offset-2" @click="loadAccount">重试</button>
      </p>
    </section>

    <section class="rounded-xl border border-emerald-100/80 bg-gradient-to-b from-white to-emerald-50/50" aria-label="解析记录">
      <div class="flex items-center justify-between gap-2 px-4 py-2.5">
        <button type="button" class="flex min-w-0 items-center gap-1.5 text-[13px] font-bold text-emerald-950" :aria-expanded="recordsOpen" @click="toggleRecords">
          <ChevronDown class="size-4 transition" :class="recordsOpen ? 'rotate-180' : ''" aria-hidden="true" />
          解析记录（{{ batches.length }}）
        </button>
        <div class="flex items-center gap-2">
          <button
            v-if="canWrite"
            type="button"
            class="inline-flex h-8 items-center gap-1.5 rounded-lg border px-2.5 text-[11px] font-semibold transition disabled:cursor-not-allowed disabled:opacity-50"
            :class="bulkDeleteArmed ? 'border-rose-300 bg-rose-50 text-rose-700' : 'border-rose-200 bg-white text-rose-600 hover:bg-rose-50'"
            :disabled="!selectedBatchIds.length || bulkDeleting"
            @click="bulkDeleteBatches"
          >
            <Trash2 class="size-3.5" aria-hidden="true" />{{ bulkDeleteArmed ? `确认删除 ${selectedBatchIds.length} 条` : `删除${selectedBatchIds.length ? ` (${selectedBatchIds.length})` : ''}` }}
          </button>
          <button
            v-if="canWrite && bulkDeleteArmed"
            type="button"
            class="inline-flex h-8 items-center rounded-lg border border-slate-200 bg-white px-2.5 text-[11px] font-semibold text-slate-600 transition hover:bg-slate-50"
            @click="bulkDeleteArmed = false"
          >取消删除</button>
          <button type="button" class="inline-flex h-8 items-center gap-1.5 rounded-lg border border-emerald-200 bg-white px-2.5 text-[11px] font-semibold text-emerald-800 transition hover:border-emerald-300 hover:bg-emerald-50" @click="refreshRecords">
            <RefreshCw class="size-3.5" aria-hidden="true" />刷新
          </button>
          <button
            v-if="canWrite"
            type="button"
            class="inline-flex h-8 items-center gap-1.5 rounded-lg border px-2.5 text-[11px] font-semibold transition disabled:cursor-not-allowed disabled:opacity-50"
            :class="clearAllArmed ? 'border-rose-300 bg-rose-50 text-rose-700' : 'border-rose-200 bg-white text-rose-600 hover:bg-rose-50'"
            :disabled="!batches.length || bulkDeleting"
            @click="deleteAllBatches"
          >
            <Trash2 class="size-3.5" aria-hidden="true" />{{ clearAllArmed ? '确认清空' : '一键删除' }}
          </button>
          <button v-if="recordsOpen" type="button" class="text-[11px] text-slate-400 hover:text-slate-600" @click="recordsOpen = false">收起</button>
        </div>
      </div>
      <div v-if="recordsOpen" class="overflow-x-auto border-t border-emerald-100 px-4 py-2" :aria-busy="recordsLoading">
        <p v-if="recordsError" role="alert" class="mb-2 text-[11px] text-rose-600">{{ recordsError }}</p>
        <p v-else-if="!recordRows.length" role="status" class="py-6 text-center text-xs text-slate-500">
          {{ recordsLoading ? '正在读取解析记录…' : '当前厂区暂无解析记录' }}
        </p>
        <table v-if="recordRows.length" class="w-full text-left text-[11px]">
          <thead class="text-slate-400">
            <tr>
              <th v-if="canWrite" scope="col" class="w-8 py-1.5 font-medium">
                <input type="checkbox" aria-label="全选解析记录" :checked="allBatchesSelected" @change="onToggleAll">
              </th>
              <th scope="col" class="py-1.5 font-medium">邮件主题</th>
              <th scope="col" class="py-1.5 font-medium">发件人 / 条数</th>
              <th scope="col" class="py-1.5 font-medium">解析时间</th>
              <th scope="col" class="py-1.5 text-right font-medium">状态</th>
              <th v-if="canCreateDocument" scope="col" class="py-1.5 text-right font-medium">操作</th>
            </tr>
          </thead>
          <tbody class="divide-y divide-emerald-50 text-slate-600">
            <tr v-for="record in pagedRecordRows" :key="record.id || record.subject" :class="record.id ? 'cursor-pointer hover:bg-emerald-50/60' : ''" @click="openBatch(record.id)">
              <td v-if="canWrite" class="py-1.5" @click.stop>
                <input
                  v-if="record.id"
                  type="checkbox"
                  :aria-label="`选择 ${record.subject}`"
                  :checked="selectedBatchIds.includes(record.id)"
                  @change="toggleBatch(record.id)"
                >
              </td>
              <td class="max-w-[280px] truncate py-1.5 font-medium" :class="record.id ? 'text-emerald-800 underline decoration-emerald-200 underline-offset-2' : 'text-slate-800'">{{ record.subject }}</td>
              <td class="py-1.5">{{ record.from }}</td>
              <td class="py-1.5 tabular-nums">{{ record.time }}</td>
              <td class="py-1.5 text-right">
                <span class="inline-flex items-center gap-1.5">
                  <span class="size-1.5 rounded-full" :class="statusDot[record.tone]" aria-hidden="true" />
                  {{ record.status }}
                </span>
              </td>
              <td v-if="canCreateDocument" class="py-1.5 text-right" @click.stop>
                <select
                  v-if="record.id"
                  class="mr-1 h-6 rounded border border-emerald-200 bg-white px-1 text-[10px] text-emerald-800"
                  aria-label="从解析记录创建单据"
                  :disabled="moduleCreationBusy"
                  @change="onCreateFromRecord($event, record.id)"
                >
                  <option value="">创建…</option>
                  <option value="so">创建柜货单</option>
                  <option value="truck">创建车的出货单</option>
                  <option value="supplement">创建补料单</option>
                </select>

              </td>
            </tr>
          </tbody>
        </table>
        <footer v-if="recordRows.length" class="mt-2 flex flex-wrap items-center justify-between gap-2 border-t border-emerald-50 pt-2 text-[11px] text-slate-500">
          <span>共 {{ recordRows.length }} 条</span>
          <div class="flex items-center gap-2">
            <label>每页
              <select v-model.number="recordPageSize" aria-label="解析记录每页条数" class="ml-1 h-7 rounded border border-emerald-200 bg-white px-1.5 text-[11px]">
                <option :value="50">50 条</option><option :value="100">100 条</option><option :value="200">200 条</option>
              </select>
            </label>
            <button type="button" class="h-7 rounded border border-emerald-200 px-2 disabled:opacity-40" :disabled="recordPage <= 1" @click="recordPage -= 1">上一页</button>
            <span>{{ recordPage }} / {{ recordPageCount }}</span>
            <button type="button" class="h-7 rounded border border-emerald-200 px-2 disabled:opacity-40" :disabled="recordPage >= recordPageCount" @click="recordPage += 1">下一页</button>
          </div>
        </footer>
      </div>
    </section>

    <section v-if="canImport || selectedBatchId" class="scroll-mt-32 rounded-xl border border-emerald-100/80 bg-gradient-to-b from-white to-emerald-50/50 p-4" ref="draftPanel" aria-label="出货单草稿">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <h3 class="text-[13px] font-bold text-emerald-950">{{ hasCfsTable ? 'CFS 出货表识别结果' : tableName }}</h3>
        <span class="rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-semibold text-emerald-900">{{ items.length }} 行</span>
      </div>

      <label v-if="parsedBatchItems.length > 1" class="mt-3 flex flex-wrap items-center gap-2 text-[12px] text-emerald-950">
        解析文件
        <select :value="selectedBatchItem?.id" :disabled="moduleCreationBusy" class="h-8 min-w-0 max-w-full rounded-lg border border-emerald-200 bg-white px-2" @change="selectStoredItem">
          <option v-for="file in parsedBatchItems" :key="file.id" :value="file.id">{{ file.filename }}</option>
        </select>
      </label>

      <div v-if="selectedBatchItem?.factoryMatch" class="mt-3 flex flex-wrap items-center gap-2 text-xs text-emerald-900">
        <span>工厂映射 · {{ selectedBatchItem.factoryMatch.names.join('、') }}</span>
        <span v-if="selectedBatchItem.fields?.transport_company" class="text-slate-500">优先使用邮件指定的运输公司</span>
        <template v-else-if="canEditSummary && selectedBatchItem.factoryMatch.carriers.length">
          <span class="text-slate-500">{{ selectedBatchItem.factoryMatch.carriers.length > 1 ? '可选运输公司' : '映射建议' }}</span>
          <button v-for="company in selectedBatchItem.factoryMatch.carriers" :key="company" type="button"
            class="rounded-md border border-emerald-200 px-2 py-1 hover:bg-emerald-50" :aria-pressed="summary.transportCompany === company"
            @click="summary.transportCompany = company; editedSummary.add('transportCompany')">{{ company }}</button>
        </template>
      </div>
      <p v-if="selectedBatchItem?.fields?.delivery_date" class="mt-2 text-xs text-emerald-800">
        入仓日期 {{ selectedBatchItem.fields.delivery_date }}，订仓号栏显示送货单号，码头栏显示收货仓库。
      </p>
      <div v-if="!hasCfsTable" class="mt-3 grid gap-3 rounded-lg bg-emerald-50/70 px-3 py-2.5 sm:grid-cols-2 lg:grid-cols-3">
        <label v-for="field in summaryFields" :key="field.key" class="block min-w-0">
          <span class="block text-[10px] font-medium text-emerald-800/70">{{ field.label }}</span>
          <input
            v-model="summary[field.key]"
            @input="editSummaryField(field.key)"
            type="text"
            placeholder="-"
            :aria-label="field.label"
            :readonly="!canConfirm || (field.key === 'transportCompany' && !canEditSummary)"
            class="mt-0.5 h-7 w-full rounded border border-transparent bg-transparent px-0 text-[12px] font-semibold text-emerald-950 outline-none transition placeholder:text-slate-400 hover:border-emerald-200 focus:border-emerald-400 focus:bg-white"
          >
        </label>
      </div>

      <dl v-if="!hasCfsTable && referenceDetails.length" aria-label="原件参考信息" class="mt-2 flex flex-wrap gap-x-6 gap-y-2 px-3 text-xs">
        <div v-for="detail in referenceDetails" :key="detail.label" class="min-w-0">
          <dt class="text-[11px] text-slate-500">{{ detail.label }}</dt>
          <dd class="mt-0.5 break-words font-medium text-emerald-950">{{ detail.value }}</dd>
        </div>
      </dl>
      <details v-if="!hasCfsTable && canEditSummary" :key="selectedBatchItem?.id" class="mt-2 text-[11px] text-emerald-800">
        <summary class="w-fit cursor-pointer font-medium">核对箱唛</summary>
        <label class="mt-1 flex items-center gap-2">
          PO（箱唛）
          <input v-model="summary.poNo" type="text" aria-label="PO（箱唛）" placeholder="可手填" class="h-8 min-w-0 rounded border border-emerald-200 px-2 text-[12px] text-emerald-950" @input="scheduleSuppliedPo = false">
        </label>
      </details>

      <template v-for="(table, index) in cfsTables" :key="index">
        <ShippingCfsImagePreview v-if="table.rows.length" :rows="table.rows" :filename="table.filename" />
      </template>

      <details v-for="(image, index) in recognizedImages" :key="index" class="mt-2 rounded-lg border border-emerald-100 px-3 py-2 text-[12px]">
        <summary class="cursor-pointer break-words font-medium text-emerald-800">识别文字 · {{ image.filename }}</summary>
        <pre class="mt-2 max-h-60 overflow-auto whitespace-pre-wrap break-words text-slate-700">{{ image.text }}</pre>
      </details>

      <div v-if="warnings.length" role="status" class="mt-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-[11px] leading-5 text-amber-900">
        <p v-for="warning in warnings" :key="warning">{{ warning }}</p>
      </div>
      <div v-if="canCreateDocument && hasCfsTable && cfsRows.length" class="mt-3 flex flex-wrap items-center gap-2">
        <label class="flex flex-wrap items-center gap-2 text-[12px] font-semibold text-emerald-950">
          导入范围
          <select v-model="selectedCfsBooking" class="h-8 rounded-lg border border-emerald-200 bg-white px-2 text-[12px]" aria-label="导入范围">
            <option :value="ALL_CFS_ROWS">全部明细 · {{ cfsRows.length }} 行</option>
            <option v-for="[booking, rows] in cfsBookings" :key="booking" :value="booking">{{ booking }} · {{ rows.length }} 行</option>
          </select>
        </label>
        <button type="button" class="h-8 rounded-lg border border-emerald-200 bg-emerald-50 px-2.5 text-[11px] font-semibold text-emerald-800 hover:bg-emerald-100 disabled:opacity-60" :disabled="moduleCreationBusy || !selectedCfsLines.length" @click="createModule('so')">导入柜货单</button>
        <button type="button" class="h-8 rounded-lg border border-emerald-200 bg-emerald-50 px-2.5 text-[11px] font-semibold text-emerald-800 hover:bg-emerald-100 disabled:opacity-60" :disabled="moduleCreationBusy || !selectedCfsLines.length" @click="createModule('truck')">导入车的出货单</button>
      </div>

      <div v-if="(canConfirm && (!hasCfsTable || packingScheduleRowCount)) || linkedScheduleTaskIds.length" class="mt-3 flex flex-wrap items-center justify-between gap-2">
        <div v-if="canCreateDocument && !hasCfsTable" class="flex flex-wrap items-center gap-2">
          <button type="button" class="h-8 rounded-lg border border-emerald-200 bg-emerald-50 px-2.5 text-[11px] font-semibold text-emerald-800 hover:bg-emerald-100 disabled:opacity-60" :disabled="moduleCreationBusy" @click="createModule('so')">创建柜货单</button>
          <button type="button" class="h-8 rounded-lg border border-emerald-200 bg-emerald-50 px-2.5 text-[11px] font-semibold text-emerald-800 hover:bg-emerald-100 disabled:opacity-60" :disabled="moduleCreationBusy" @click="createModule('truck')">创建车的出货单</button>
          <button type="button" class="h-8 rounded-lg border border-emerald-200 bg-emerald-50 px-2.5 text-[11px] font-semibold text-emerald-800 hover:bg-emerald-100 disabled:opacity-60" :disabled="moduleCreationBusy" @click="createModule('supplement')">创建补料单</button>
        </div>
        <button v-if="selectedBatchItem" type="button" class="ml-auto h-8 rounded-lg border border-emerald-200 bg-white px-3 text-xs font-semibold text-teal-800 hover:bg-emerald-50"
          :disabled="moduleCreationBusy" @click="emit('view-links', { kind: 'mail', id: selectedBatchItem.id })">查看关联</button>
        <button
          type="button"
          class="inline-flex h-9 items-center gap-1.5 rounded-lg bg-emerald-700 px-4 text-[12px] font-semibold text-white shadow-sm transition hover:bg-emerald-800 disabled:opacity-60"
          :disabled="moduleCreationBusy"
          @click="importFactorySchedule"
        >
          {{ confirming ? '正在导入…' : linkedScheduleTaskIds.length ? (hasCfsTable ? '查看关联工厂排期' : '查看 SO 排期') : packingScheduleRowCount ? `整表导入工厂排期（${packingScheduleRowCount} 行）` : '导入工厂排期' }}
        </button>
      </div>
      <p v-if="canConfirm && missingBooking" class="mt-2 text-[11px] font-medium text-amber-700">
        未识别到订舱号或合同号。请核对源资料，在上方补填订舱号后再创建排期。
      </p>
      <p v-if="createError" role="alert" class="mt-1 text-[11px] font-medium text-rose-600">{{ createError }}</p>
    </section>
  </div>
</template>
