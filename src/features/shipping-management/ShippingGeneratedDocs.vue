<script setup lang="ts">
import { factoryAttribution } from './factoryAttribution'
import { HUAXING_SHIPPER } from './contracts'
import { draftShipper } from './shippingShipper'
import { loadingHeaderSections, type LoadingHeaderSlot } from './loadingHeaderSections'
import { draftBooking, draftFields, draftLines, lineContract, mailIdentifiers, matchMailDraft, type MailDraftMatch } from './mailDraftMatch'
import ShippingCountryInput from './ShippingCountryInput.vue'
import ShippingOriginPortInput from './ShippingOriginPortInput.vue'
import { useShippingAddresses } from './useShippingAddresses'
import ShippingScheduleContractPicker from './ShippingScheduleContractPicker.vue'
import { choiceFields, choiceLines, verifyChoice, type MailSheetSource } from './mailScheduleChoice'
import { computed, onActivated, onDeactivated, onMounted, onScopeDispose, reactive, ref, shallowRef, useId, watch } from 'vue'
import { ChevronDown, Download, FileSpreadsheet, RefreshCw, Trash2 } from '@lucide/vue'
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible'
import { getApiErrorMessage, getApiErrorMessageAsync } from '@/lib/http'
import { downloadBlob } from './downloadBlob'
import { useShippingHistoryDownload } from './useShippingHistoryDownload'
import { productNameForCode } from './productName'
import { sourceProductNames } from './cabinetProductNames'
import { formatTruckTableName, manualTruckTableName } from './truckTableName'
import {
  deleteGeneratedDoc,
  downloadGeneratedDocAttachment,
  getGeneratedDoc,
  listGeneratedDocs,
  listSyncedShippingMail,
  type MailReviewTarget,
  type SyncedShippingMail,
  searchScheduleProducts,
  updateGeneratedDoc,
  type GeneratedDoc,
  type GeneratedDocDetail,
  type ProductSearchItem,
  type ShippingScheduleRow,
} from '@/api/shippingMail'

import { w217FilingCode, type W217MailSource } from './w217SourceLines'

const props = defineProps<{ factoryId: string; module: 'so' | 'truck' | 'supplement'; label?: string; heading?: string; compact?: boolean; w217Target?: boolean; initialMailTaskId?: string; initialMailRevision?: number }>()
const emit = defineEmits<{
  'review-mail': [mail: MailReviewTarget]
  'import-cabinet': [payload: MailSheetSource]
  'import-w217': [payload: W217MailSource, onImported?: () => void]
  'import-truck': [payload: MailSheetSource & { mode: 'buzzbee' | 'bulk' }, onImported?: () => void]
}>()

const docs = ref<GeneratedDoc[]>([])
const syncedMails = shallowRef<SyncedShippingMail[]>([])
const syncListError = ref(false)
const syncListLoading = ref(false)
let mailRequest: AbortController | undefined
const showSynced = computed(() => !props.compact && !props.w217Target && (props.module === 'so' || props.module === 'truck'))
const reviewMails = computed(() => {
  if (!showSynced.value) return []
  const represented = new Set(docs.value.map(doc => doc.task_id).filter(Boolean))
  const seen = new Set<string>()
  return syncedMails.value.filter(mail => {
    if (mail.factory_id !== props.factoryId || !mail.id || !mail.batch_id || seen.has(mail.id)) return false
    seen.add(mail.id)
    return mail.status !== 'confirmed' || !mail.task_ids.some(id => represented.has(id))
  })
})
const mailCount = computed(() => docs.value.length + reviewMails.value.length)

function reviewStatus(status: string) {
  switch (status) {
    case 'confirmed': return '已确认'
    case 'pending': return '待确认'
    case 'failed': return '解析失败'
    case 'needs_ocr': return '待识别'
    default: return '待核对'
  }
}

function reviewMail(mail: SyncedShippingMail) {
  if (mail.factory_id !== props.factoryId || !showSynced.value) return
  emit('review-mail', { factoryId: mail.factory_id, batchId: mail.batch_id, id: mail.id })
}

async function loadSyncedMails() {
  mailRequest?.abort()
  syncListError.value = false
  syncListLoading.value = showSynced.value
  if (!showSynced.value) return
  const controller = new AbortController()
  mailRequest = controller
  try {
    const mails = await listSyncedShippingMail(props.factoryId, controller.signal)
    if (!controller.signal.aborted) syncedMails.value = mails
  } catch {
    if (!controller.signal.aborted) {
      syncedMails.value = []
      syncListError.value = true
    }
  } finally {
    if (!controller.signal.aborted) syncListLoading.value = false
  }
}

const docsPanelOpen = ref(true)
const docsListOpen = ref(true)
const docsListId = useId()
const loading = ref(false)
const downloadingDoc = ref(false)
const { href: downloadHref, prepareDownload } = useShippingHistoryDownload('generated', () => props.factoryId)
const message = ref('')
const lookupWarning = ref('')
const pendingId = ref('')
const busyId = ref('')
const selectedDocIds = ref<string[]>([])
const bulkDeleteArmed = ref(false)
const bulkDeleting = ref(false)
const imported = reactive(new Set<string>())
const selectedId = ref('')
const detail = ref<GeneratedDocDetail | null>(null)
const loadingDetail = ref(false)
const saving = ref(false)
let detailRequest = 0
let listRequest = 0
let truckImportRequest = 0
let disposed = false
onScopeDispose(() => {
  mailRequest?.abort()
  disposed = true
  detailRequest++
  listRequest++
  truckImportRequest++
})
const isSo = computed(() => props.module === 'so')
const isCabinetMail = computed(() => isSo.value && !props.w217Target)
const simplifyMailPanel = computed(() => isCabinetMail.value || props.module === 'truck'
  || (props.w217Target && isSo.value && props.factoryId === 'huaxing'))
const panelHeading = computed(() => props.heading || (isSo.value ? '邮件信息资料' : `已自动生成${props.label ? ` · ${props.label}` : ''}`))
const selectedDoc = computed(() => docs.value.find((doc) => doc.id === selectedId.value) ?? null)
const allDocsSelected = computed(() => docs.value.length > 0 && docs.value.every((doc) => selectedDocIds.value.includes(doc.id)))

function toggleDoc(docId: string) {
  selectedDocIds.value = selectedDocIds.value.includes(docId)
    ? selectedDocIds.value.filter((id) => id !== docId)
    : [...selectedDocIds.value, docId]
  bulkDeleteArmed.value = false
}

function onToggleAllDocs(event: Event) {
  selectedDocIds.value = (event.target as HTMLInputElement).checked ? docs.value.map((doc) => doc.id) : []
  bulkDeleteArmed.value = false
}

async function bulkDeleteDocs() {
  if (!selectedDocIds.value.length) return
  if (!bulkDeleteArmed.value) {
    bulkDeleteArmed.value = true
    window.setTimeout(() => { bulkDeleteArmed.value = false }, 5000)
    return
  }
  bulkDeleting.value = true
  try {
    let deleted = 0
    for (const docId of [...selectedDocIds.value]) {
      try {
        await deleteGeneratedDoc(props.factoryId, docId)
        deleted += 1
      } catch {
        // continue with the rest
      }
    }
    selectedDocIds.value = []
    bulkDeleteArmed.value = false
    selectedId.value = ''
    await load()
    message.value = `已删除 ${deleted} 份生成文件。`
  } finally {
    bulkDeleting.value = false
  }
}

type CabinetField = {
  key: string
  label: string
  hint: string
  type?: 'date' | 'select'
  options?: readonly string[]
}

const fields: (CabinetField & { slot: LoadingHeaderSlot })[] = [
  { key: 'number', slot: 'number', label: '柜', hint: '手动' },
  { key: 'shipper', slot: 'shipper', label: '发货商', hint: '邮件识别/默认' },
  { key: 'consignee', slot: 'shipper', label: '收货商', hint: '邮件自动识别' },
  { key: 'cutoff', slot: 'deadlines', label: '到货截止日期', hint: '邮件自动识别' },
  { key: 'contractNo', slot: 'contract', label: '合同号', hint: '邮件自动识别' },
  { key: 'vesselName', slot: 'sailing', label: '船名', hint: '邮件自动识别' },
  { key: 'voyageNo', slot: 'sailing', label: '航次', hint: '邮件自动识别' },
  { key: 'transportCompany', slot: 'carrier', label: '运输公司', hint: '邮件自动识别' },
  { key: 'containerType', slot: 'containerType', label: '柜型', hint: '邮件自动识别' },
  { key: 'tradeTerm', slot: 'route', label: '成交方式', hint: '手动', type: 'select', options: ['FOB', 'EXW', 'CIF'] },
  { key: 'country', slot: 'route', label: '出口国家', hint: '邮件自动识别' },
  { key: 'originPort', slot: 'route', label: '出港口', hint: '邮件自动识别' },
  { key: 'bookingNo', slot: 'booking', label: '订舱号/SO', hint: '邮件自动识别' },
  { key: 'containerNo', slot: 'container', label: '柜号', hint: '邮件自动识别' },
  { key: 'tareWeight', slot: 'container', label: '柜重', hint: '手动' },
  { key: 'brandNote', slot: 'customer', label: '品牌', hint: '邮件识别/合同带出' },
  { key: 'poNo', slot: 'contract', label: 'PO（箱唛）', hint: '邮件识别/合同带出' },
  { key: 'shippingClerk', slot: 'clerk', label: '船务', hint: '手动', type: 'select', options: ['农建壮', '小美'] },
]

const truckFields: CabinetField[] = [
  { key: 'shipper', label: '发货商', hint: '邮件识别/默认' },
  { key: 'consignee', label: '收货商', hint: '邮件自动识别' },
  { key: 'contractNo', label: '合同号', hint: '邮件识别·合同带出' },
  { key: 'bookingNo', label: '订舱号', hint: '邮件自动识别' },
  { key: 'filingCode', label: '备案货号', hint: '手动' },
  { key: 'poNo', label: '箱唛（PO）', hint: '邮件识别·合同带出' },
  { key: 'country', label: '出口国家', hint: '邮件自动识别' },
  { key: 'brandName', label: '品牌', hint: '邮件识别/合同带出' },
  { key: 'vehicle', label: '车头注明（车次）', hint: '手动' },
  { key: 'arrivalCutoff', label: '到货截止日期', hint: '邮件自动识别' },
  { key: 'sailingDate', label: '发车日期', hint: '邮件自动识别', type: 'date' },
  { key: 'transportCompany', label: '运输公司', hint: '邮件自动识别' },
  { key: 'vesselName', label: '船名', hint: '邮件自动识别' },
  { key: 'voyageNo', label: '航次', hint: '邮件自动识别' },
  { key: 'tradeTerm', label: '成交方式', hint: '邮件自动识别', type: 'select', options: ['FOB', 'EXW', 'CIF'] },
  { key: 'originPort', label: '出港口', hint: '邮件自动识别' },
  { key: 'tableName', label: '表格名称', hint: '手动' },
  { key: 'cutoff', label: '截单日期', hint: '邮件自动识别' },
]

const displayFields = computed<(CabinetField & { sectionTitle?: string })[]>(() => {
  if (props.module === 'truck') {
    if (!simplifyMailPanel.value) return truckFields
    const hidden = ['vehicle', 'tradeTerm', 'tableName', 'consignee', 'filingCode', 'poNo', 'arrivalCutoff', 'cutoff']
    return truckFields.filter(field => !hidden.includes(field.key))
  }
  const visible = fields.filter(({ key }) => {
    if (key === 'consignee' && isCabinetMail.value) return false
    if (key === 'shippingClerk') return !simplifyMailPanel.value && !props.w217Target
    return !simplifyMailPanel.value || !['number', 'tradeTerm', 'tareWeight'].includes(key)
  })
  if (!isCabinetMail.value) return visible
  return loadingHeaderSections.flatMap(section => section.slots
    .flatMap(slot => visible.filter(field => field.slot === slot))
    .map((field, index) => index === 0 ? { ...field, sectionTitle: section.title } : field))
})

const form = reactive<Record<string, string>>({})
const detailedAddress = ref(false)
const supportsAddress = computed(() => !props.w217Target && props.module !== 'supplement')
const collectMailAddresses = useShippingAddresses(() => props.factoryId)
watch([() => form.bookingNo, () => form.originPort], () => {
  form.originPortDetail = ''
  detailedAddress.value = false
}, { flush: 'sync' })
const tableNameEdited = ref(false)
const manualPo = ref<string>()
const countryEdited = ref(false)
const pickedRows = shallowRef<ShippingScheduleRow[]>([])
const pickedImported = ref(false)
const originalContract = ref('')
let lookupRevision = 0
let originalFields: Record<string, string> = {}

function fieldHint(field: CabinetField) {
  if (field.key === 'shipper' && props.factoryId !== 'huaxing') return '邮件识别'
  if (field.key === 'filingCode' && pickedRows.value.length) return '排单选取'
  if (field.key === 'number' && detail.value?.module === 'so_dk') return '生成时编号'
  if (field.key === 'poNo' && props.w217Target) return '邮件识别/手动'
  return field.hint
}

function fieldPlaceholder(field: CabinetField) {
  if (field.key === 'filingCode' && pickedRows.value.length) return '多个货号，按明细带入'
  if (field.key === 'transportCompany') return '未识别，可手填'
  if (field.key === 'number' && detail.value?.module === 'so_dk') return '待制单'
  return field.hint === '手动' ? '装柜后补录' : ''
}

function chooseContract(rows: ShippingScheduleRow[]) {
  if (!rows.length || !detail.value || busyId.value) return
  lookupRevision++
  truckImportRequest++
  clearMatch()
  checkingSchedule.value = false
  pickedRows.value = rows
  pickedImported.value = false
  const { contractNo, filingCode, poNo, brandName, brandNote } = choiceFields(rows, originalFields.brandName || '')
  Object.assign(form, { contractNo, filingCode, poNo, brandName, brandNote })
  manualPo.value = undefined
  message.value = lookupWarning.value = ''
}

function restoreMailContract() {
  if (busyId.value || !detail.value) return
  lookupRevision++
  clearMatch()
  pickedRows.value = []
  contractEdited = true
  Object.assign(form, originalFields)
  manualPo.value = undefined
  if (props.w217Target) form.poNo = w217MailPo(detail.value)
  message.value = lookupWarning.value = ''
  previewDraft()
}

function importedKey(factoryId: string, id: string, target: 'cabinet' | 'w217' = 'cabinet') {
  return `shipping-${target}-imported:${factoryId}:${id}`
}

function markImported(factoryId: string, docId: string, target: 'cabinet' | 'w217' = 'cabinet') {
  if (disposed) return
  const key = importedKey(factoryId, docId, target)
  imported.add(key)
  try { window.localStorage.setItem(key, '1') }
  catch { /* The current workspace still remembers the import. */ }
}

function isCabinetImported(doc: GeneratedDoc | null) {
  return Boolean(doc && imported.has(importedKey(props.factoryId, doc.id)))
}

const cabinetImportLabel = computed(() => {
  if (props.w217Target) return '导入 W217 明细'
  const done = pickedRows.value.length ? pickedImported.value : isCabinetImported(selectedDoc.value)
  return done ? '已导入柜表' : '导入柜表'
})

function isImported(doc: GeneratedDoc | null) {
  return isCabinetImported(doc) || Boolean(doc && isSo.value && imported.has(importedKey(props.factoryId, doc.id, 'w217')))
}

function displayName(doc: GeneratedDoc) {
  if (props.module === 'truck' && doc.brand_name?.trim()) return doc.brand_name.trim()
  return doc.email_name?.trim() || doc.filename
}

function attachmentLabel(doc: GeneratedDoc) {
  return doc.email_name?.trim() || doc.filename
}

async function downloadDoc(doc: GeneratedDoc) {
  if (downloadingDoc.value) return
  const customStem = doc.id === selectedId.value ? form.filingCode?.trim() : ''
  const { factoryId, isCurrent } = prepareDownload(doc.id)
  downloadingDoc.value = true
  message.value = `正在下载 ${doc.filename}…`
  try {
    const { blob, filename } = await downloadGeneratedDocAttachment(factoryId, doc.id)
    if (!isCurrent()) return
    const actualName = filename || doc.filename
    const extension = actualName.match(/\.[^.]+$/)?.[0] || ''
    const downloadName = customStem ? `${customStem}${extension}` : actualName
    message.value = await downloadBlob(blob, downloadName, props.module, factoryId, isCurrent)
  } catch (error) {
    message.value = `下载失败：${await getApiErrorMessageAsync(error)}`
  } finally {
    if (!isCurrent()) message.value = ''
    downloadingDoc.value = false
  }
}

function value(value: unknown) {
  return value == null ? '' : String(value)
}

function w217MailPo(doc: GeneratedDocDetail) {
  return manualPo.value ?? value(doc.header?.poNo || doc.header?.po_no || doc.header?.cartonMark)
}

function fillSchedulePo(po: unknown) {
  if (!props.w217Target && !form.poNo?.trim() && po) form.poNo = value(po)
}

function fillScheduleCountry(items: Awaited<ReturnType<typeof searchScheduleProducts>>, query: string) {
  if (countryEdited.value || form.country?.trim()) return
  const key = query.trim().toLowerCase()
  const countries = new Set(items
    .filter(item => [item.so_number, item.contract_no, item.product_code, item.customer_po]
      .some(field => value(field).trim().toLowerCase() === key))
    .map(item => value(item.country).trim())
    .filter(Boolean))
  if (countries.size === 1) form.country = [...countries][0]!
}

function mailCountry(header: Record<string, unknown>) {
  return value(isSo.value ? header.destinationCountry : header.country).trim()
    || value(isSo.value ? header.country : header.destinationCountry).trim()
    || value(header.destination_country).trim()
}

function fillForm(source: GeneratedDocDetail) {
  const header = source.header ?? {}
  manualPo.value = undefined
  countryEdited.value = false
  form.number = value(header.number)
  const shipper = value(header.shipper)
  if (props.factoryId === 'huaxing') form.shipper = shipper || HUAXING_SHIPPER
  else if (!props.w217Target && ['so_dk', 'truck_bulk', 'truck_buzzbee'].includes(source.module)
    && !['transportCompanyName', 'carrierName', 'tableNameEdited', 'transportCompanyEdited'].some(key => key in header)) {
    const kind = source.module === 'truck_bulk' ? 'truck' : source.module === 'truck_buzzbee' ? 'buzzbee' : 'so'
    form.shipper = draftShipper(props.factoryId, kind, shipper, source.shipperFromMail)
  } else form.shipper = shipper
  form.consignee = value(header.consignee) || '华登玩具制品有限公司'
  form.cutoff = value(header.cutoff)
  Object.assign(form, mailIdentifiers(source))
  form.vesselName = value(header.vessel ?? header.vessel_name)
  form.voyageNo = value(header.voyage ?? header.voyage_no)
  if (header.vessel == null && header.voyage == null && !form.vesselName && !form.voyageNo) {
    const combined = value(header.vesselVoyage).trim()
    const slash = combined.lastIndexOf('/')
    form.vesselName = slash < 0 ? combined : combined.slice(0, slash).trim()
    form.voyageNo = slash < 0 ? '' : combined.slice(slash + 1).trim()
  }
  form.containerType = value(header.containerType)
  form.tradeTerm = value(header.tradeTerm) || 'FOB'
  form.originPort = value(header.originPort).trim()
  form.originPortDetail = value(header.originPortDetail).trim()
  detailedAddress.value = header.useDetailedAddress === true && Boolean(form.originPortDetail)
  form.containerNo = value(header.containerNo)
  form.tareWeight = value(header.tareWeight)
  form.shippingClerk = value(header.shippingClerk) || value(header.preparer)
  if (props.w217Target) form.poNo = w217MailPo(source)
  form.orderNo = value(header.orderNo)
  form.productionNo = value(header.productionNo)
  form.sailingDate = value(header.sailingDate) || value(header.sheetDate)
  form.remark = value(header.remark)
  form.brandNote = value(header.brandNote) || value(header.brandName)
  form.brandName = value(header.brandName) || value(header.brandNote)
  form.warehouseNo = value(header.warehouseNo) || value(header.warehouse_no)
  form.country = mailCountry(header)
  form.arrivalCutoff = value(header.arrivalCutoff) || value(header.cutoff)
  form.vehicle = value(header.vehicle)
  form.truckType = value(header.truckType)
  form.carrierName = value(header.transportCompanyName) || value(header.carrierName)
  form.transportCompany = props.module === 'truck'
    ? value(header.transport) || value(header.transportCompany) || value(header.transportCompanyName)
    : value(header.transportCompany) || value(header.transport)
  const manualName = props.module === 'truck'
    ? manualTruckTableName(header.tableName, header.tableNameEdited, form.transportCompany, form.originPort)
    : ''
  tableNameEdited.value = Boolean(manualName)
  form.tableName = manualName || formatTruckTableName(form.transportCompany, form.originPort)
  originalContract.value = form.contractNo
  const { contractNo, filingCode, poNo, brandNote, brandName } = form
  originalFields = { contractNo, filingCode, poNo, brandNote, brandName }
}

type DraftSelection = Extract<MailDraftMatch, { rows: ShippingScheduleRow[] }>
const matched = shallowRef<DraftSelection>()
const checkingSchedule = ref(false)
let contractEdited = false
let derived: Record<string, { before: string; after: string }> = {}

function canMatchDraft(doc: GeneratedDocDetail) {
  // W217 and warehouse delivery orders keep their own line validation.
  return !props.w217Target && (isSo.value || props.module === 'truck')
    && !(doc.header?.booking_format === 'Delivery Order' && new Set((doc.lines ?? []).map(lineContract).filter(Boolean)).size > 1)
}

function draftInput() {
  const fields = { ...form }
  // Auto-filled values are not new evidence. Otherwise an earlier result could
  // hide a second delivery that arrived between preview and the import click.
  for (const [name, { before, after }] of Object.entries(derived)) {
    if (name === 'poNo' && manualPo.value !== undefined || name === 'country' && countryEdited.value) continue
    if (fields[name] === after) fields[name] = before
  }
  return fields
}

function clearMatch() {
  Object.assign(form, draftInput())
  derived = {}
  matched.value = undefined
}

function showMatch(result: DraftSelection) {
  clearMatch()
  const values = draftFields(result, form)
  for (const [name, after] of Object.entries(values)) {
    if (!(name in form) || form[name] === after) continue
    if (name === 'poNo' && manualPo.value !== undefined || name === 'country' && countryEdited.value) continue
    derived[name] = { before: form[name] || '', after }
    form[name] = after
  }
  matched.value = result
}

async function checkDraft(doc: GeneratedDocDetail, importing = false, mode?: 'bulk' | 'buzzbee') {
  const revision = ++lookupRevision
  const { factoryId, module } = props
  const before = { ...form }
  const previous = matched.value
  const isCurrent = () => !disposed && lookupRevision === revision && props.factoryId === factoryId
    && props.module === module && detail.value === doc && selectedId.value === doc.id && !props.w217Target
  if (importing) busyId.value = doc.id
  checkingSchedule.value = true
  lookupWarning.value = message.value = ''
  try {
    const result = await matchMailDraft(factoryId, doc, draftInput(), module === 'truck', contractEdited, manualPo.value)
    if (!isCurrent()) return
    if (importing && Object.entries(before).some(([name, value]) => form[name] !== value)) {
      message.value = '邮件资料已修改，请重新导入。'
      return
    }
    if ('warning' in result) {
      clearMatch()
      if (result.missing && mode && doc.header?.shipment_mode === 'warehouse' && doc.lines?.length && !previous && !contractEdited) {
        // Existing warehouse mail can supply its own cargo without a factory schedule.
        const lines = await fillProductNames(doc.lines, factoryId, mode)
        if (!isCurrent() || Object.entries(before).some(([name, value]) => form[name] !== value)) return
        emit('import-truck', { mode, sourceFactoryId: doc.sourceFactoryId, taskId: doc.task_id, filename: doc.filename,
          header: buildHeader(), lines: applyEditedCountry(lines, form.country) })
        markImported(factoryId, doc.id)
        message.value = '已导入入仓邮件原有明细，请核对。'
      } else lookupWarning.value = result.warning
      return
    }
    showMatch(result)
    if (!importing) return
    if (previous && JSON.stringify(previous.rows) !== JSON.stringify(result.rows)) {
      lookupWarning.value = '工厂排单已更新，请核对本次匹配结果后重新导入。'
      return
    }
    const brand = (isSo.value ? form.brandNote : form.brandName) || ''
    const header = {
      ...buildHeader(), ...draftBooking(doc, form), contract: form.contractNo, contract_no: form.contractNo,
      po_no: form.poNo, cartonMark: form.poNo, brand, brandNote: brand, brandName: brand,
      tradingHouse: choiceFields(result.rows, '').tradingHouse || value(doc.header?.tradingHouse) || (mode ? brand : ''),
    }
    const payload = {
      sourceFactoryId: doc.sourceFactoryId, taskId: doc.task_id, filename: doc.filename, header,
      lines: draftLines(result, { ...form, brandName: brand, brandNote: brand }, manualPo.value,
        mode ?? { countryEdited: countryEdited.value }),
      pickedSchedule: true,
    }
    const onImported = () => {
      if (!isCurrent()) return
      markImported(factoryId, doc.id)
      message.value = '已导入本厂排单 ' + payload.lines.length + ' 行明细。'
    }
    if (mode) emit('import-truck', { ...payload, mode }, onImported)
    else {
      emit('import-cabinet', payload)
      onImported()
    }
  } catch (error) {
    if (isCurrent()) lookupWarning.value = '读取本厂排单失败，请重试。' + getApiErrorMessage(error)
  } finally {
    if (revision === lookupRevision) checkingSchedule.value = false
    if (importing && busyId.value === doc.id) busyId.value = ''
  }
}

function previewDraft() {
  const doc = detail.value
  if (!doc || pickedRows.value.length) return
  if (canMatchDraft(doc)) void checkDraft(doc)
  else if (form.contractNo) void onContractChange()
  else if (form.filingCode && props.w217Target) void onFilingCodeChange()
}

async function loadDetail(doc: GeneratedDoc | null) {
  const request = ++detailRequest
  lookupRevision++
  truckImportRequest++
  pickedRows.value = []
  matched.value = undefined
  derived = {}
  checkingSchedule.value = false
  contractEdited = false
  originalContract.value = ''
  const factoryId = props.factoryId
  detail.value = null
  lookupWarning.value = ''
  loadingDetail.value = Boolean(doc)
  if (!doc) return
  const isCurrent = () => detailRequest === request && props.factoryId === factoryId && selectedId.value === doc.id
  try {
    const loaded = await getGeneratedDoc(factoryId, doc.id, { mailSource: true })
    if (!isCurrent()) return
    if (loaded.sourceFactoryId && loaded.sourceFactoryId !== factoryId) {
      throw new Error('邮件厂区不一致，请重新选择本厂邮件。')
    }
    detail.value = loaded
    fillForm(loaded)
    if (loaded.header?.booking_format === 'Delivery Order' && !form.contractNo) return
    previewDraft()
  } catch (error) {
    if (!isCurrent()) return
    const text = getApiErrorMessage(error)
    if (text.includes('生成文件不存在')) {
      docs.value = docs.value.filter((item) => item.id !== doc.id)
      selectedId.value = props.initialMailTaskId ? '' : docs.value[0]?.id ?? ''
      detail.value = null
    }
    message.value = `读取文件详情失败：${text}`
  } finally {
    if (detailRequest === request) loadingDetail.value = false
  }
}

async function load(keepDraft = false) {
  void loadSyncedMails()
  const request = ++listRequest
  const factoryId = props.factoryId
  const module = props.module
  const isCurrent = () => listRequest === request && props.factoryId === factoryId && props.module === module
  loading.value = true
  try {
    const listed = await listGeneratedDocs(factoryId, module, showSynced.value ? props.initialMailTaskId : undefined)
    if (!isCurrent()) return
    if (supportsAddress.value) collectMailAddresses(listed.map(doc => doc.origin_port_detail))
    docs.value = listed
    const ids = new Set(docs.value.map((doc) => doc.id))
    selectedDocIds.value = selectedDocIds.value.filter((id) => ids.has(id))
    try {
      for (const doc of listed) {
        const key = importedKey(factoryId, doc.id)
        if (window.localStorage.getItem(key) === '1') imported.add(key)
        if (module === 'so') {
          const w217Key = importedKey(factoryId, doc.id, 'w217')
          if (window.localStorage.getItem(w217Key) === '1') imported.add(w217Key)
        }
      }
    } catch { /* Storage restrictions must not block reading the mail data. */ }
    if (!ids.has(selectedId.value)) {
      selectedId.value = props.initialMailTaskId
        ? docs.value.find(doc => doc.task_id === props.initialMailTaskId)?.id ?? ''
        : docs.value[0]?.id ?? ''
    }
    if (keepDraft && detail.value && selectedDoc.value?.id === detail.value.id) return
    await loadDetail(selectedDoc.value)
    if (!isCurrent()) return
    if (!selectedDoc.value && props.initialMailTaskId) {
      message.value = `未找到本次${props.w217Target ? ' W 柜' : ''}的邮件资料，请在列表中选择后导入。`
    }
    else if (detail.value || !selectedId.value) message.value = ''
  } catch (error) {
    if (isCurrent()) message.value = getApiErrorMessage(error)
  } finally {
    if (isCurrent()) loading.value = false
  }
}

async function selectDoc(doc: GeneratedDoc) {
  if (selectedId.value === doc.id) return
  selectedId.value = doc.id
  message.value = ''
  await loadDetail(doc)
}

function buildHeader(): Record<string, unknown> {
  if (!detail.value) return {}
  const source = detail.value.header ?? {}
  // Older mail snapshots stored the recognized number in the header only.
  // form.bookingNo may instead have been inferred from a schedule detail.
  const mailSoNumbers = Array.isArray(source.mailSoNumbers) ? source.mailSoNumbers
    : [value(source.so_number || source.soNo || source.bookingNo || source.booking_no).trim()].filter(Boolean)
  return {
    ...source,
    ...(props.module === 'truck' ? {
      mailSoNumbers,
      ...(source.warehouseAddress && source.warehouseAddress === source.originPort ? { warehouseAddress: form.originPort } : {}),
    } : {}),
    shipper: form.shipper,
    consignee: form.consignee,
    contractNo: form.contractNo,
    vessel: form.vesselName,
    voyage: form.voyageNo,
    cutoff: form.cutoff,
    number: form.number,
    bookingNo: form.bookingNo,
    transportCompany: form.transportCompany,
    containerType: form.containerType,
    tradeTerm: form.tradeTerm,
    destinationCountry: form.country,
    originPort: form.originPort,
    ...(supportsAddress.value ? {
      originPortDetail: form.originPortDetail.trim(), useDetailedAddress: Boolean(form.originPortDetail.trim() && detailedAddress.value),
    } : {}),
    containerNo: form.containerNo,
    tareWeight: form.tareWeight,
    shippingClerk: form.shippingClerk,
    soNo: form.soNo || form.bookingNo,
    poNo: form.poNo,
    orderNo: form.orderNo,
    productionNo: form.productionNo,
    filingCode: form.filingCode,
    carrierName: form.carrierName,
    sailingDate: form.sailingDate,
    remark: form.remark,
    brandNote: form.brandNote,
    brandName: form.brandName,
    country: form.country,
    arrivalCutoff: form.arrivalCutoff,
    vehicle: form.vehicle,
    truckType: form.truckType,
    tableName: form.tableName,
    warehouseNo: form.warehouseNo,
    transportCompanyName: props.module === 'truck' ? form.transportCompany : form.carrierName,
    preparer: form.shippingClerk,
    ...(props.module === 'truck' ? { transport: form.transportCompany, tableNameEdited: tableNameEdited.value } : {}),
  }
}

type ScheduleLookup = { factoryId: string; fields: Record<string, string> }

async function resolveValidatedScheduleLines(
  contractValue: string,
  lines: Array<Record<string, unknown>>,
  fallbackCode: string | undefined,
  lookup: ScheduleLookup,
): Promise<Array<Record<string, unknown>> | null> {
  const contract = String(contractValue || '').trim()
  if (!contract) {
    message.value = '请先填写与厂区总排期一致的合同号再导入'
    return null
  }
  const readCode = w217FilingCode
  const lineCodes = [...new Set(lines.map(readCode).filter(Boolean))]
  const fallback = String(fallbackCode || '').trim()
  const codes = lineCodes.length ? lineCodes : (fallback ? [fallback] : [])
  const exactFallback = !lineCodes.length
  const knownPo = exactFallback ? (lookup.fields.poNo || '').trim() : ''
  const normalized = (value: unknown) => String(value ?? '').trim().toLowerCase()
  const matchesContract = (value: unknown) => normalized(value) === normalized(contract)
  const matchesPo = (value: unknown) => !knownPo || normalized(value) === normalized(knownPo)
  const codeKey = normalized
  const matchesCode = (value: unknown, code: string) => codeKey(value) === codeKey(code)
  try {
    const query = exactFallback ? [contract, fallback, knownPo].filter(Boolean).join(' ') : contract
    const items = await searchScheduleProducts(lookup.factoryId, query)
    const matched = items.filter(item => matchesContract(item.contract_no) && matchesPo(item.customer_po)
      && (!exactFallback || !fallback || matchesCode(item.product_code, fallback)))
    if (!matched.length) {
      message.value = exactFallback && (fallback || knownPo)
        ? `厂区总排期找不到与合同号 ${contract}${fallback ? `、货号 ${fallback}` : ''}${knownPo ? `、PO ${knownPo}` : ''} 匹配的明细，不能导入`
        : `合同号 ${contract} 在厂区总排期不存在，不能导入`
      return null
    }
    const nameByCode = new Map<string, string>()
    for (const item of matched) {
      const code = codeKey(item.product_code)
      if (code && item.product_name && !nameByCode.has(code)) nameByCode.set(code, String(item.product_name))
    }
    if (codes.length) {
      const missing = codes.filter(code => !matched.some(item => matchesCode(item.product_code, code)))
      if (missing.length) {
        const unresolved: string[] = []
        for (const code of missing) {
          const found = await searchScheduleProducts(lookup.factoryId, [contract, code, knownPo].filter(Boolean).join(' '))
          const hit = found.find(item => matchesContract(item.contract_no) && matchesCode(item.product_code, code) && matchesPo(item.customer_po))
          if (hit) {
            if (hit.product_name && !nameByCode.has(codeKey(code))) nameByCode.set(codeKey(code), String(hit.product_name))
          } else {
            unresolved.push(code)
          }
        }
        if (unresolved.length) {
          message.value = `产品编号 ${unresolved.join('、')} 在厂区总排期不存在，不能导入`
          return null
        }
      }
      if (lineCodes.length) {
        return lines.map((line) => {
          const code = readCode(line)
          const productName = String(line.description || line.name || line.product_name || nameByCode.get(codeKey(code)) || '').trim()
          return {
            ...line,
            contract,
            product_name: productName,
            name: productName,
            description: productName,
          }
        })
      }
    }
    const scheduleItems = codes.length
      ? matched.filter(item => codes.some(code => matchesCode(item.product_code, code)))
      : matched.filter((item) => String(item.product_code || '').trim())
    if (!scheduleItems.length) {
      message.value = '该文件没有备案货号/产品编号，不能从厂区总排期导入'
      return null
    }
    const fields = lookup.fields
    if (!fields.filingCode && scheduleItems[0]?.product_code) {
      fields.filingCode = String(scheduleItems[0].product_code)
    }
    return scheduleItems.map((item) => ({
      ...factoryAttribution(item),
      contract: item.contract_no || contract,
      filingCode: item.product_code,
      declareCode: item.declare_code || item.declareCode || item.product_code,
      product_code: item.product_code,
      description: item.product_name || '',
      name: item.product_name || '',
      quantity: item.quantity ?? null,
      cartons: item.cartons ?? null,
      coefficient: item.coefficient ?? null,
      innerPack: item.inner_pack ?? null,
      ...(item.trading_house ? { tradingHouse: item.trading_house } : {}),
      grossWeight: item.gross_weight ?? null,
      netWeight: item.net_weight ?? null,
      cbm: item.cbm ?? null,
      customer: item.customer || '',
      country: fields.country || item.country || item.destination_country || '',
      brand: item.brand || fields.brandName || fields.brandNote || '',
      so: item.so_number || fields.bookingNo || fields.soNo || '',
      po: knownPo || item.customer_po || fields.poNo || '',
      cartonMark: knownPo || item.customer_po || fields.poNo || '',
    }))
  } catch (error) {
    message.value = `校验厂区总排期失败：${getApiErrorMessage(error)}`
    return null
  }
}

async function resolveW217ScheduleLines(
  contract: string,
  lines: Array<Record<string, unknown>>,
  contracts: Set<string>,
  filingCode: string,
  lookup: ScheduleLookup,
) {
  if (contracts.size <= 1 && !lines.some(w217FilingCode)) {
    return resolveValidatedScheduleLines(contract, lines, filingCode, lookup)
  }
  if (lines.some(line => !w217FilingCode(line))) {
    message.value = '邮件明细缺少备案货号，请补齐后再导入。'
    return null
  }
  const groups = new Map<string, number[]>()
  lines.forEach((line, index) => {
    const ownContract = lineContract(line) || contract
    const indices = groups.get(ownContract) ?? []
    indices.push(index)
    groups.set(ownContract, indices)
  })
  const resolved = new Array<Record<string, unknown>>(lines.length)
  for (const [ownContract, indices] of groups) {
    const verified = await resolveValidatedScheduleLines(ownContract, indices.map(index => lines[index]!), undefined, lookup)
    if (!verified) return null
    indices.forEach((index, offset) => { resolved[index] = verified[offset]! })
  }
  return resolved
}

async function fillProductNames(lines: Array<Record<string, unknown>>, factoryId: string, mode?: 'bulk' | 'buzzbee'): Promise<Array<Record<string, unknown>>> {
  const names = new Map<string, ProductSearchItem>()
  for (const line of lines) {
    const code = String(line.product_code || line.filingCode || line.declareCode || '').trim()
    const contract = String(line.contract || line.contract_no || '').trim()
    if (!code) continue
    const found = await searchScheduleProducts(factoryId, code)
    const candidates = found.filter((item) => item.product_name && (String(item.product_code || '').replace(/\s+/g, '') === code.replace(/\s+/g, '') || String(item.product_name).includes(code)))
    const hit = candidates.find((item) => contract && String(item.contract_no || '').trim() === contract) || candidates[0]
    if (hit?.product_name) names.set(`${contract}|${code}`, hit)
  }
  return lines.map((line) => {
    const code = String(line.product_code || line.filingCode || line.declareCode || '').trim()
    const contract = String(line.contract || line.contract_no || '').trim()
    const hit = names.get(`${contract}|${code}`)
    const productName = productNameForCode(line.description || line.name || line.product_name || hit?.product_name || '', code)
    const pair = (isSo.value || mode === 'bulk') && !props.w217Target && !line.productNames && contract && hit?.contract_no?.trim() === contract
      && hit.product_code?.trim() === code && productName === hit.product_name ? sourceProductNames(hit) : undefined
    return { ...line, product_name: productName, name: productName, description: productName, ...(pair ? { productNames: pair } : {}) }
  })
}

// A manual selection replaces the mail cargo for this draft. Keep the mail
// identity for the sheet without writing the selection back to either source.
async function importChoice(doc: GeneratedDocDetail, mode?: 'bulk' | 'buzzbee') {
  const { factoryId, w217Target } = props
  const rows = pickedRows.value
  const fields = { ...form }
  const isCurrent = () => !disposed && props.factoryId === factoryId && props.w217Target === w217Target
    && detail.value === doc && selectedId.value === doc.id && rows === pickedRows.value
  message.value = lookupWarning.value = ''
  busyId.value = doc.id
  try {
    const verified = await verifyChoice(factoryId, rows, !!mode || !!w217Target, isCurrent)
    if (!isCurrent()) return
    if (!verified) {
      lookupWarning.value = '所选排单已变更或不再可用，请重新从排单选择。'
      return
    }
    if (Object.entries(fields).some(([key, before]) => form[key] !== before)) {
      message.value = '邮件资料已修改，请重新导入。'
      return
    }
    const header = buildHeader()
    const brand = (isSo.value ? fields.brandNote : fields.brandName) || ''
    Object.assign(header, {
      contract: fields.contractNo, contract_no: fields.contractNo,
      ...draftBooking(doc, fields),
      cartonMark: fields.poNo, po_no: fields.poNo, brand, brandName: brand, brandNote: brand,
      tradingHouse: choiceFields(rows, '').tradingHouse,
    })
    if (w217Target) {
      if (header.containerSo === doc.header?.bookingNo) header.containerSo = fields.bookingNo
      header.soNo = fields.bookingNo
      if (!displayFields.value.some(field => field.key === 'tradeTerm')) header.tradeTerm = doc.header?.tradeTerm
    }
    const payload = {
      sourceFactoryId: doc.sourceFactoryId, taskId: doc.task_id, filename: doc.filename, header,
      lines: choiceLines(verified, fields, brand, mode !== 'buzzbee' && !w217Target), pickedSchedule: true,
    }
    const onImported = () => {
      if (!isCurrent()) return
      markImported(factoryId, doc.id, w217Target ? 'w217' : 'cabinet')
      if (!w217Target) pickedImported.value = true
      message.value = '已导入合同 ' + fields.contractNo + ' 的 ' + rows.length + ' 行排单明细。'
    }
    if (mode) emit('import-truck', { ...payload, mode }, onImported)
    else if (w217Target) emit('import-w217', payload, onImported)
    else {
      emit('import-cabinet', payload)
      onImported()
    }
  } catch (error) {
    if (isCurrent()) message.value = '核对工厂排单失败，' + getApiErrorMessage(error)
  } finally {
    busyId.value = ''
  }
}

async function importCabinet() {
  const doc = detail.value
  if (!doc || busyId.value) return
  if (pickedRows.value.length) return importChoice(doc)
  if (canMatchDraft(doc)) return checkDraft(doc, true)
  const factoryId = props.factoryId
  const w217Target = props.w217Target
  const lines = doc.lines ?? []
  const header = buildHeader()
  const formAtClick = { ...form }
  const lookup = { factoryId, fields: { ...formAtClick } }
  if (w217Target) {
    // The SO mail editor displays brandNote and bookingNo; use their current values.
    header.brandName = formAtClick.brandNote
    // A separate cabinet S/O survives a booking edit. A default follows the booking.
    if (header.containerSo === doc.header?.bookingNo) header.containerSo = formAtClick.bookingNo
    header.soNo = formAtClick.bookingNo
    if (!displayFields.value.some(field => field.key === 'tradeTerm')) header.tradeTerm = doc.header?.tradeTerm
    lookup.fields.poNo = w217MailPo(doc)
    header.poNo = lookup.fields.poNo
    delete header.po_no
    delete header.cartonMark
  }
  busyId.value = doc.id
  try {
    const contractSet = new Set(lines.map(lineContract).filter(Boolean))
    const mailContract = w217Target && contractSet.size === 1 ? [...contractSet][0] : undefined
    const contract = mailContract || formAtClick.contractNo || String(doc.header?.contractNo || '')
    const resolvedLines = w217Target
      ? await resolveW217ScheduleLines(contract, lines, contractSet, String(doc.header?.filingCode || ''), lookup)
      : await fillProductNames(lines, factoryId)
    if (disposed || props.factoryId !== factoryId || props.w217Target !== w217Target || detail.value?.id !== doc.id || selectedId.value !== doc.id) return
    if (Object.keys(form).length !== Object.keys(formAtClick).length || Object.entries(formAtClick).some(([key, value]) => form[key] !== value)) {
      message.value = '邮件资料已修改，请重新导入。'
      return
    }
    if (!resolvedLines) return
    if (lookup.fields.filingCode !== formAtClick.filingCode) {
      form.filingCode = lookup.fields.filingCode
      header.filingCode = lookup.fields.filingCode
    }
    message.value = ''
    if (contractSet.size > 1 && header.booking_format !== 'Delivery Order') header.contractNo = [...contractSet][0]
    const payload = { sourceFactoryId: doc.sourceFactoryId, taskId: doc.task_id, filename: doc.filename, header, lines: applyEditedCountry(resolvedLines, formAtClick.country) }
    if (w217Target) {
      emit('import-w217', payload, () => markImported(factoryId, doc.id, 'w217'))
    } else {
      emit('import-cabinet', payload)
      markImported(factoryId, doc.id)
      message.value = `已把 ${doc.filename} 的表头与明细导入柜货单。`
    }
  } catch (error) {
    message.value = `导入失败：${getApiErrorMessage(error)}`
  } finally {
    busyId.value = ''
  }
}

async function saveData() {
  const doc = detail.value
  const factoryId = props.factoryId
  if (!doc || selectedId.value !== doc.id || saving.value) return
  saving.value = true
  const isCurrent = () => detail.value === doc && selectedId.value === doc.id && props.factoryId === factoryId
  try {
    const lines = applyEditedCountry(doc.lines ?? [], form.country)
    const saved = await updateGeneratedDoc(factoryId, doc.id, buildHeader(), lines, doc.sourceFactoryId)
    if (!isCurrent()) return
    detail.value = saved
    message.value = `已保存 ${doc.filename} 的资料。`
  } catch (error) {
    if (isCurrent()) message.value = `保存失败：${getApiErrorMessage(error)}`
  } finally {
    saving.value = false
  }
}

function applyEditedCountry(lines: Array<Record<string, unknown>>, country?: string) {
  const edited = country?.trim()
  if (!countryEdited.value || !edited) return lines
  return lines.map((line) => ({
    ...line,
    country: edited,
    ...(line.source && typeof line.source === 'object' ? { source: { ...line.source, country: edited } } : {}),
  }))
}

async function importTruck(mode: 'buzzbee' | 'bulk') {
  const doc = detail.value
  if (!selectedDoc.value || !doc || busyId.value) return
  if (pickedRows.value.length) return importChoice(doc, mode)
  if (canMatchDraft(doc)) return checkDraft(doc, true, mode)
  const factoryId = props.factoryId
  const request = ++truckImportRequest
  const lines = doc.lines ?? []
  const contractSet = new Set(lines.map(lineContract).filter(Boolean))
  const resolvedLines = await fillProductNames(lines, factoryId, mode)
  if (doc !== detail.value || props.factoryId !== factoryId || selectedId.value !== doc.id || request !== truckImportRequest) return
  const header = buildHeader()
  if (contractSet.size > 1 && header.booking_format !== 'Delivery Order') header.contractNo = [...contractSet][0]
  emit('import-truck', {
    mode,
    sourceFactoryId: doc.sourceFactoryId,
    taskId: doc.task_id,
    filename: doc.filename,
    header,
    lines: applyEditedCountry(resolvedLines, form.country),
  })
  markImported(factoryId, doc.id)
  message.value = `已把 ${doc.filename} 导到${mode === 'buzzbee' ? '运输公司派车' : '车单/散货单'}。`
}

function onFieldChange(key: string) {
  if (['contractNo', 'filingCode', 'poNo', 'bookingNo'].includes(key)) previewDraft()
}

function onFieldInput(key: string, event: Event) {
  if (!pickedRows.value.length && ['contractNo', 'filingCode', 'poNo', 'bookingNo'].includes(key)) {
    lookupRevision++
    checkingSchedule.value = false
    clearMatch()
    form[key] = (event.target as HTMLInputElement).value
    if (key === 'contractNo') contractEdited = !!form.contractNo.trim()
  }
  if (key === 'poNo') manualPo.value = (event.target as HTMLInputElement).value
  if (props.module === 'truck' && key === 'tableName') {
    tableNameEdited.value = Boolean((event.target as HTMLInputElement).value.trim())
  }
}

async function onContractChange() {
  if (pickedRows.value.length) return
  const revision = lookupRevision
  const doc = detail.value
  const factoryId = props.factoryId
  const contract = String(form.contractNo || '').trim()
  if (!contract) return
  const isCurrent = () => revision === lookupRevision && detail.value === doc && props.factoryId === factoryId && form.contractNo?.trim() === contract
  lookupWarning.value = ''
  try {
    const items = await searchScheduleProducts(factoryId, contract)
    if (!isCurrent()) return
    const matched = items.find((item) => String(item.contract_no || '').trim().toLowerCase() === contract.toLowerCase())
    if (!matched) {
      lookupWarning.value = `未找到合同号 ${contract} 对应的厂区总排期，可点「从排单选择」改用实际合同。`
      return
    }
    fillSchedulePo(matched.customer_po)
    if (!form.filingCode) form.filingCode = String(matched.product_code || '')
    if (!String(form.brandNote || '').trim() && matched.brand) form.brandNote = String(matched.brand)
    if (!String(form.brandName || '').trim() && matched.brand) form.brandName = String(matched.brand)
    message.value = props.w217Target ? `已按合同号 ${contract} 找到厂区排期。` : `已按合同号 ${contract} 带出 PO（箱唛）和品牌。`
  } catch (error) {
    if (isCurrent()) lookupWarning.value = `合同号 ${contract} 识别失败：${getApiErrorMessage(error)}`
  }
}

async function onFilingCodeChange() {
  if (pickedRows.value.length) return
  const revision = lookupRevision
  const doc = detail.value
  const factoryId = props.factoryId
  const code = String(form.filingCode || '').trim()
  if (!code) return
  try {
    const items = await searchScheduleProducts(factoryId, code)
    if (revision !== lookupRevision || detail.value !== doc || props.factoryId !== factoryId || form.filingCode?.trim() !== code) return
    const item = items[0]
    if (!item) {
      message.value = `未找到备案货号 ${code} 对应的业务排期`
      return
    }
    form.contractNo = String(item.contract_no || '')
    fillSchedulePo(item.customer_po)
    if (!String(form.brandNote || '').trim() && item.brand) form.brandNote = String(item.brand)
    if (!String(form.brandName || '').trim() && item.brand) form.brandName = String(item.brand)
    form.soNo = String(item.so_number || form.soNo || '')
    fillScheduleCountry(items, code)
    message.value = props.w217Target ? `已按备案货号 ${code} 找到厂区排期。` : `已按备案货号 ${code} 带出合同号、PO、SO。`
  } catch (error) {
    if (revision === lookupRevision) message.value = `识别备案货号失败：${getApiErrorMessage(error)}`
  }
}

async function importTruckDoc(doc: GeneratedDoc) {
  if (busyId.value) return
  if (doc.id !== detail.value?.id) await selectDoc(doc)
  if (doc.id === detail.value?.id) await importTruck('bulk')
}

async function exportEmailDoc(doc: GeneratedDoc) {
  const { factoryId, isCurrent } = prepareDownload()
  try {
    const data = await getGeneratedDoc(factoryId, doc.id)
    if (!isCurrent()) return
    const header = data.header ?? {}
    const lines = data.lines ?? []
    const value = (key: string) => String(header[key] ?? '').trim()
    const subject = doc.email_name?.trim() || `Shipment Advice ${value('soNo') || value('contractNo')}`
    const summary = lines.map((line) => {
      const row = line as Record<string, unknown>
      return `- ${String(row.product_code || row.filingCode || '')} | ${String(row.product_name || row.description || '')} | qty ${String(row.quantity ?? '')} | ctns ${String(row.cartons ?? '')}`
    }).join('\n')
    const body = [
      `合同号: ${value('contractNo')}`,
      `订单号: ${value('orderNo')}`,
      `备案货号: ${value('filingCode')}`,
      `PO（箱唛）: ${value('poNo')}`,
      `SO: ${value('soNo')}`,
      `订舱号: ${value('bookingNo')}`,
      `截单日期: ${value('sailingDate') || value('cutoff')}`,
      `出口国家: ${value('destinationCountry') || value('country')}`,
      '', '明细:', summary,
    ].join('\n')
    const eml = [
      `From: ${value('shipper') || 'shipping@example.com'}`,
      `To: ${value('consignee') || 'customer@example.com'}`,
      `Subject: ${subject}`,
      `Date: ${new Date().toUTCString()}`,
      'MIME-Version: 1.0',
      'Content-Type: text/plain; charset=UTF-8',
      '', body,
    ].join('\r\n')
    const blob = new Blob([eml], { type: 'message/rfc822' })
    message.value = await downloadBlob(blob, `${subject}.eml`, props.module, factoryId, isCurrent)
  } catch (error) {
    message.value = `导出邮件失败：${getApiErrorMessage(error)}`
  }
}

function askDelete(doc: GeneratedDoc) {
  pendingId.value = doc.id
  window.setTimeout(() => {
    if (pendingId.value === doc.id) pendingId.value = ''
  }, 5000)
}

async function confirmDelete(doc: GeneratedDoc) {
  busyId.value = doc.id
  try {
    await deleteGeneratedDoc(props.factoryId, doc.id)
    pendingId.value = ''
    selectedId.value = ''
    await load()
  } catch (error) {
    message.value = `删除失败：${getApiErrorMessage(error)}`
  } finally {
    busyId.value = ''
  }
}

onMounted(load)
// Keep the in-progress editor when returning from the mailbox.
let returning = false
onDeactivated(() => { returning = true })
onActivated(() => {
  if (returning && showSynced.value && !props.initialMailTaskId) void load(true)
  returning = false
})
watch([() => props.factoryId, () => props.module], () => {
  docs.value = []
  syncedMails.value = []
  selectedId.value = ''
  void loadDetail(null)
  void load()
})
watch([() => props.initialMailTaskId, () => props.initialMailRevision], ([taskId]) => {
  if (!taskId) return
  selectedId.value = ''
  void loadDetail(null)
  void load()
})
watch(() => props.w217Target, (active) => {
  if (!detail.value || pickedRows.value.length) return
  lookupRevision++
  checkingSchedule.value = false
  clearMatch()
  if (active) form.poNo = w217MailPo(detail.value)
  previewDraft()
})
watch(
  () => `${form.transportCompany || ''}|${form.originPort || ''}`,
  (current, previous) => {
    if (!detail.value || tableNameEdited.value || current === previous) return
    form.tableName = formatTruckTableName(form.transportCompany, form.originPort)
  },
)
</script>

<template>
  <Collapsible v-model:open="docsPanelOpen" as="section" :unmount-on-hide="false" class="rounded-xl border border-emerald-100/80 bg-white" aria-label="自动生成文件">
    <header class="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5" :class="{ 'border-b border-slate-100': docsPanelOpen }">
      <div class="flex items-center gap-2">
        <FileSpreadsheet class="size-4 text-emerald-600" aria-hidden="true" />
        <h3 class="text-[13px] font-bold text-slate-800">{{ panelHeading }}</h3>
        <span class="rounded-full bg-emerald-50 px-2 py-0.5 text-[10px] font-semibold tabular-nums text-emerald-700">{{ mailCount }}</span>
      </div>
      <div class="flex flex-wrap items-center gap-2">
        <template v-if="docsPanelOpen">
          <label v-if="docs.length" class="inline-flex items-center gap-1 text-[10px] font-medium text-slate-500">
            <input type="checkbox" aria-label="全选生成文件" :checked="allDocsSelected" @change="onToggleAllDocs">
            {{ reviewMails.length ? '全选已生成文件' : '全选' }}
          </label>
          <button
            type="button"
            class="inline-flex h-7 items-center gap-1 rounded border px-2 text-[11px] font-semibold transition disabled:cursor-not-allowed disabled:opacity-40"
            :class="bulkDeleteArmed ? 'border-rose-300 bg-rose-50 text-rose-700' : 'border-rose-200 text-rose-600 hover:bg-rose-50'"
            :disabled="!selectedDocIds.length || bulkDeleting"
            @click="bulkDeleteDocs"
          >
            <Trash2 class="size-3" />{{ bulkDeleteArmed ? `确认删除 ${selectedDocIds.length} 份` : `删除${selectedDocIds.length ? ` (${selectedDocIds.length})` : ''}` }}
          </button>
          <button
            v-if="bulkDeleteArmed"
            type="button"
            class="inline-flex h-7 items-center rounded border border-slate-200 px-2 text-[11px] font-semibold text-slate-600 hover:bg-slate-50"
            @click="bulkDeleteArmed = false"
          >取消删除</button>
          <button type="button" class="inline-flex h-7 items-center gap-1 rounded border border-slate-200 px-2 text-[11px] text-slate-600" @click="load()">
            <RefreshCw class="size-3" :class="loading || syncListLoading ? 'animate-spin' : ''" />刷新
          </button>
          <button
            v-if="!compact && mailCount"
            type="button"
            class="inline-flex h-7 items-center gap-1 rounded border border-slate-200 px-2 text-[11px] font-semibold text-slate-600 outline-none hover:bg-slate-50 focus-visible:ring-3 focus-visible:ring-ring/25"
            :aria-controls="docsListId"
            :aria-expanded="docsListOpen"
            @click="docsListOpen = !docsListOpen"
          >
            <ChevronDown class="size-3" :class="{ 'rotate-180': docsListOpen }" aria-hidden="true" />{{ docsListOpen ? '收起邮件列表' : '展开邮件列表' }}
          </button>
        </template>
        <CollapsibleTrigger
          class="inline-flex h-7 items-center gap-1 rounded border border-slate-200 px-2 text-[11px] font-semibold text-slate-600 hover:bg-slate-50"
          :aria-label="`${docsPanelOpen ? '收起' : '展开'}${panelHeading}`"
        >
          <ChevronDown class="size-3" :class="{ 'rotate-180': docsPanelOpen }" aria-hidden="true" />{{ docsPanelOpen ? '收起' : '展开' }}
        </CollapsibleTrigger>
      </div>
    </header>

    <CollapsibleContent>
      <div v-if="message" class="flex flex-wrap items-center gap-x-2 px-4 py-2 text-[11px]">
        <p class="break-all" :class="downloadingDoc ? 'text-slate-600' : message.startsWith('已') ? 'text-emerald-700' : 'text-rose-600'">{{ message }}</p>
        <a v-if="downloadHref" :href="downloadHref" download target="_blank" rel="noopener" class="text-emerald-700 underline">使用浏览器下载</a>
      </div>

      <p v-if="showSynced && syncListError" role="alert" class="px-4 py-2 text-[11px] text-rose-700">
        同步邮件列表读取失败，请点击「刷新」重试。
      </p>
      <template v-if="!compact && mailCount">
        <div v-show="docsListOpen" :id="docsListId" class="flex max-h-44 flex-wrap gap-2 overflow-y-auto border-b border-slate-100 px-4 py-2">
          <button
            v-for="mail in reviewMails" :key="'imap-' + mail.id" type="button"
            class="inline-flex min-w-0 max-w-full items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2 py-1 text-[11px] text-slate-700 hover:border-emerald-400 hover:bg-emerald-50 focus-visible:outline-2 focus-visible:outline-emerald-600"
            :title="`${['pending', 'confirmed'].includes(mail.status) ? '核对邮件并制单' : '核对邮件'} · ${mail.subject || mail.filename || '无主题邮件'}`"
            @click="reviewMail(mail)"
          >
            <span class="shrink-0 rounded px-1 py-0.5 text-[10px] font-medium" :class="mail.status === 'confirmed' ? 'bg-emerald-50 text-emerald-800' : 'bg-amber-50 text-amber-800'">
              {{ reviewStatus(mail.status) }}
            </span>
            <span class="max-w-64 truncate">{{ mail.subject || mail.filename || '无主题邮件' }}</span>
          </button>
          <div v-for="doc in docs" :key="doc.id" class="inline-flex max-w-full items-center gap-1.5 rounded-lg border px-2 py-1 text-[11px]" :class="doc.id === selectedId ? 'border-emerald-400 bg-emerald-50 ring-2 ring-emerald-400/30' : 'border-slate-200'">
            <input type="checkbox" :aria-label="`选择 ${attachmentLabel(doc)}`" :checked="selectedDocIds.includes(doc.id)" @change="toggleDoc(doc.id)">
            <button type="button" class="inline-flex max-w-full items-center gap-1.5" :class="doc.id === selectedId ? 'text-emerald-800' : 'text-slate-600'" @click="selectDoc(doc)">
              <span v-if="!isImported(doc)" role="img" aria-label="待导入邮件" class="size-1.5 shrink-0 rounded-full bg-rose-500"></span>
              <span class="truncate" :title="doc.filename">{{ attachmentLabel(doc) }}</span>
            </button>
          </div>
        </div>

        <div v-if="selectedDoc && detail" class="py-3" :class="isCabinetMail ? '@container px-4' : 'px-3'">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <div class="flex items-center gap-2 text-[11px] font-semibold text-slate-700">
              <input v-if="docs.length === 1" type="checkbox" :aria-label="`选择 ${displayName(selectedDoc)}`" :checked="selectedDocIds.includes(selectedDoc.id)" @change="toggleDoc(selectedDoc.id)">
              <span v-if="!w217Target && !isImported(selectedDoc)" class="size-2 rounded-full bg-rose-500" aria-label="待确认柜货单"></span>
              <span class="truncate" :title="selectedDoc.filename">{{ attachmentLabel(selectedDoc) }}</span>
            </div>
            <span class="text-[10px] text-slate-400 tabular-nums">{{ selectedDoc.created_at.replace('T', ' ') }}</span>
          </div>

          <p v-if="lookupWarning" class="mt-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-[11px] font-semibold text-rose-700" role="alert">
            {{ lookupWarning }}
          </p>
          <p v-if="checkingSchedule" role="status" class="mt-2 text-[11px] text-slate-600">正在核对本厂工厂货期排单…</p>
          <div v-else-if="pickedRows.length || matched" role="status" class="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 rounded-lg bg-emerald-50 px-3 py-2 text-[11px] text-emerald-900">
            <span v-if="matched">已按{{ matched.reason }}匹配本厂排单</span>
            <span v-if="pickedRows.length || form.contractNo !== originalContract">邮件原合同号 {{ originalContract || '未识别' }}</span>
            <strong>本次使用 {{ matched?.reason === '逐行合同号' ? '多份合同' : form.contractNo }} · {{ matched?.rows.length || pickedRows.length }} 行明细</strong>
            <button v-if="pickedRows.length || form.contractNo !== originalContract" type="button" class="ml-auto underline underline-offset-2" :disabled="!!busyId" @click="restoreMailContract">恢复邮件原号</button>
          </div>

          <div class="mt-2 grid gap-y-2" :class="isCabinetMail
            ? 'items-end gap-x-3 @min-[332px]:grid-cols-2 @min-[504px]:grid-cols-3 @min-[676px]:grid-cols-4 @min-[848px]:grid-cols-5'
            : 'gap-x-2 sm:grid-cols-2 xl:grid-cols-4'">
            <template v-for="field in displayFields" :key="field.key">
              <h4 v-if="field.sectionTitle" class="col-span-full mt-1 flex items-center gap-2 text-xs font-semibold text-emerald-900">
                {{ field.sectionTitle }}
                <span aria-hidden="true" class="h-px flex-1 bg-emerald-100" />
              </h4>
              <ShippingCountryInput
                v-if="field.key === 'country'"
                v-model="form.country"
                :hint="field.hint"
                @update:model-value="countryEdited = true"
              />
              <ShippingOriginPortInput v-else-if="field.key === 'originPort'" v-model="form.originPort"
                v-model:detailed="detailedAddress" :detail="supportsAddress ? form.originPortDetail : undefined"
                @update:detail="form.originPortDetail = $event ?? ''" :factory-id="factoryId" compact />
              <div v-else-if="field.key === 'contractNo' && (isSo || module === 'truck')" class="flex min-w-0 items-end gap-1.5"
                :class="{ 'relative @container/mail-contract': isCabinetMail, '@min-[332px]:@max-[848px]:col-span-2': isCabinetMail && simplifyMailPanel }">
                <label class="min-w-0 flex-1">
                  <span class="mb-0.5 flex items-center gap-1 text-[9px] font-medium text-slate-400">
                    合同号
                    <span class="rounded bg-slate-100 px-1 py-0.5 text-[8px] text-slate-500">{{ pickedRows.length ? '排单选取' : matched ? '排单匹配' : field.hint }}</span>
                  </span>
                  <input v-model="form.contractNo" type="text" :readonly="!!pickedRows.length" aria-label="合同号"
                    class="h-8 w-full rounded-md border border-slate-200 bg-slate-50 px-2 text-[11px] text-slate-800 outline-none focus:border-emerald-400"
                    @input="onFieldInput('contractNo', $event)" @change="onFieldChange('contractNo')">
                </label>
                <ShippingScheduleContractPicker v-if="detail" :key="detail.id" :factory-id="factoryId" :mail-contract="originalContract"
                  :disabled="!!busyId || loadingDetail" @select="chooseContract" />
              </div>
              <label v-else class="block">
                <span class="mb-0.5 flex items-center gap-1 text-[9px] font-medium text-slate-400">
                  {{ field.label }}
                  <span class="rounded bg-slate-100 px-1 py-0.5 text-[8px] text-slate-500">{{ fieldHint(field) }}</span>
                </span>
                <select
                  v-if="field.type === 'select'"
                  v-model="form[field.key]"
                  class="h-8 w-full rounded-md border border-slate-200 bg-slate-50 px-2 text-[11px] text-slate-800 outline-none focus:border-emerald-400"
                >
                  <option v-for="option in field.options ?? []" :key="option" :value="option">{{ option }}</option>
                </select>
                <input
                  v-else
                  v-model="form[field.key]"
                  :type="field.type === 'date' ? 'date' : 'text'"
                  :title="isCabinetMail ? form[field.key] : undefined"
                  :readonly="(detail?.module === 'so_dk' && field.key === 'number') || (field.key === 'filingCode' && !!pickedRows.length)"
                  :placeholder="fieldPlaceholder(field)"
                  class="h-8 w-full rounded-md border border-slate-200 bg-slate-50 px-2 text-[11px] text-slate-800 outline-none placeholder:text-slate-300 focus:border-emerald-400"
                  @input="onFieldInput(field.key, $event)"
                  @change="onFieldChange(field.key)"
                >
              </label>
            </template>
          </div>

          <div class="mt-2 flex flex-wrap items-center gap-2 border-t border-slate-100 pt-2">
            <button
              v-if="isSo"
              type="button"
              class="inline-flex h-7 items-center gap-1 rounded-md px-2.5 text-[10px] font-semibold text-white disabled:opacity-50"
              :class="w217Target || isImported(selectedDoc) ? 'bg-emerald-600' : 'bg-rose-600'"
              :disabled="busyId === selectedDoc.id || loadingDetail"
              @click="importCabinet"
            >
              {{ cabinetImportLabel }}
            </button>
            <button
              v-else
              type="button"
              class="inline-flex h-7 items-center gap-1 rounded-md bg-emerald-600 px-3 text-[10px] font-semibold text-white disabled:opacity-50"
              :disabled="!!busyId || loadingDetail"
              @click="importTruck('bulk')"
            >导入车单/散货单</button>
            <span v-if="pickedRows.length && busyId === selectedDoc.id" role="status" class="text-[11px] text-slate-600">正在核对所选排单…</span>
          </div>

        </div>
      </template>

      <template v-else>
        <div v-if="docs.length" class="divide-y divide-slate-100">
          <div v-for="doc in docs" :key="doc.id" class="flex flex-wrap items-center justify-between gap-2 px-4 py-1.5 text-[11px]">
            <span class="flex min-w-0 items-center gap-2">
              <input type="checkbox" :aria-label="`选择 ${displayName(doc)}`" :checked="selectedDocIds.includes(doc.id)" @change="toggleDoc(doc.id)">
              <span class="truncate font-semibold text-slate-700" :title="doc.filename">{{ displayName(doc) }}</span>
            </span>
            <span class="text-slate-400 tabular-nums">{{ doc.created_at.replace('T', ' ') }}</span>
            <div class="flex items-center gap-3">
              <button type="button" :disabled="downloadingDoc" @click="downloadDoc(doc)" class="inline-flex items-center gap-1 font-semibold text-emerald-700 disabled:opacity-50">
                <Download class="size-3" />下载
              </button>
              <button v-if="module === 'truck'" type="button" class="inline-flex items-center gap-1 font-semibold text-emerald-700" @click="importTruckDoc(doc)">导入</button>
              <button v-if="module === 'truck'" type="button" class="inline-flex items-center gap-1 font-semibold text-slate-600" @click="exportEmailDoc(doc)">导出邮件</button>
              <button
                v-if="pendingId === doc.id"
                type="button"
                class="inline-flex items-center gap-1 font-semibold text-rose-700 disabled:opacity-50"
                :disabled="busyId === doc.id"
                @click="confirmDelete(doc)"
              >
                <Trash2 class="size-3" />确认删除
              </button>
              <button v-else type="button" class="inline-flex items-center gap-1 font-semibold text-rose-600" @click="askDelete(doc)">
                <Trash2 class="size-3" />删除
              </button>
            </div>
          </div>
        </div>
        <p v-else-if="!syncListLoading && !syncListError" class="px-4 py-3 text-[11px] text-slate-400">{{ showSynced ? '暂无邮件资料' : '暂无自动生成文件；确认邮件后会自动生成。' }}</p>
      </template>
    </CollapsibleContent>
  </Collapsible>
</template>

<style scoped>
/* Keep the contract readable when five columns leave little room beside the picker. */
@container mail-contract (width < 200px) {
  :deep([data-slot="dialog-trigger"]) {
    position: absolute;
    right: 0;
    bottom: 2.125rem;
    height: 1.125rem;
    padding-inline: 0.25rem;
    font-size: 10px;
  }
}
</style>
