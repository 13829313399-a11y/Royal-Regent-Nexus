<script setup lang="ts">
import ShippingCountryInput from './ShippingCountryInput.vue'
import { computed, onMounted, onScopeDispose, reactive, ref, useId, watch } from 'vue'
import { ChevronDown, Download, FileSpreadsheet, Mail, RefreshCw, Trash2 } from '@lucide/vue'
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible'
import { getApiErrorMessage, getApiErrorMessageAsync } from '@/lib/http'
import { downloadBlob } from './downloadBlob'
import { useShippingHistoryDownload } from './useShippingHistoryDownload'
import { productNameForCode } from './productName'
import { formatTruckTableName, manualTruckTableName } from './truckTableName'
import {
  deleteGeneratedDoc,
  downloadGeneratedDocAttachment,
  getGeneratedDoc,
  listGeneratedDocs,
  searchScheduleProducts,
  updateGeneratedDoc,
  type GeneratedDoc,
  type GeneratedDocDetail,
} from '@/api/shippingMail'

import { w217FilingCode, type W217MailSource } from './w217SourceLines'

const props = defineProps<{ factoryId: string; module: 'so' | 'truck' | 'supplement'; label?: string; heading?: string; compact?: boolean; w217Target?: boolean; initialMailTaskId?: string; initialMailRevision?: number }>()
const emit = defineEmits<{
  'import-cabinet': [payload: { taskId: string; filename: string; header: Record<string, unknown>; lines: Array<Record<string, unknown>> }]
  'import-w217': [payload: W217MailSource, onImported?: () => void]
  'import-truck': [payload: { mode: 'buzzbee' | 'bulk'; taskId: string; filename: string; header: Record<string, unknown>; lines: Array<Record<string, unknown>> }]
}>()

const docs = ref<GeneratedDoc[]>([])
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
const showDetail = ref(false)
const loadingDetail = ref(false)
const saving = ref(false)
let detailRequest = 0
let listRequest = 0
let truckImportRequest = 0
let disposed = false
onScopeDispose(() => {
  disposed = true
  detailRequest++
  listRequest++
  truckImportRequest++
})
const isSo = computed(() => props.module === 'so')
const simplifyMailPanel = computed(() => props.factoryId === 'huaxing' && (isSo.value || props.module === 'truck'))
const showSelectedMailActions = computed(() => !simplifyMailPanel.value && !props.w217Target)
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

const fields: CabinetField[] = [
  { key: 'number', label: '柜', hint: '手动' },
  { key: 'shipper', label: '发货商', hint: '固定' },
  { key: 'consignee', label: '收货商', hint: '邮件自动识别' },
  { key: 'cutoff', label: '到货截止日期', hint: '邮件自动识别' },
  { key: 'contractNo', label: '合同号', hint: '邮件自动识别' },
  { key: 'vesselName', label: '船名', hint: '邮件自动识别' },
  { key: 'voyageNo', label: '航次', hint: '邮件自动识别' },
  { key: 'transportCompany', label: '运输公司', hint: '邮件自动识别' },
  { key: 'containerType', label: '柜型', hint: '邮件自动识别' },
  { key: 'tradeTerm', label: '成交方式', hint: '手动', type: 'select', options: ['FOB', 'EXW', 'CIF'] },
  { key: 'country', label: '出口国家', hint: '邮件自动识别' },
  { key: 'originPort', label: '出港口', hint: '邮件自动识别', type: 'select', options: ['盐田', '蛇口'] },
  { key: 'bookingNo', label: '订舱号/SO', hint: '邮件自动识别' },
  { key: 'containerNo', label: '柜号', hint: '邮件自动识别' },
  { key: 'tareWeight', label: '柜重', hint: '手动' },
  { key: 'brandNote', label: '品牌', hint: '邮件识别/合同带出' },
  { key: 'poNo', label: 'PO（箱唛）', hint: '邮件识别/合同带出' },
  { key: 'shippingClerk', label: '船务', hint: '手动', type: 'select', options: ['农建壮', '小美'] },
]

const truckFields: CabinetField[] = [
  { key: 'shipper', label: '发货商', hint: '源固定' },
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
  { key: 'tradeTerm', label: '成交方式', hint: '邮件自动识别', type: 'select', options: ['FOB', 'EXW', 'CIF'] },
  { key: 'originPort', label: '出港口', hint: '邮件自动识别' },
  { key: 'tableName', label: '表格名称', hint: '手动' },
  { key: 'cutoff', label: '截单日期', hint: '邮件自动识别' },
]

const displayFields = computed(() => {
  if (props.module === 'truck') {
    return simplifyMailPanel.value ? truckFields.filter(field => !['vehicle', 'tradeTerm', 'tableName'].includes(field.key)) : truckFields
  }
  if (simplifyMailPanel.value) return fields.filter(field => !['number', 'tradeTerm', 'tareWeight', 'shippingClerk'].includes(field.key))
  return props.w217Target ? fields.filter(field => field.key !== 'shippingClerk') : fields
})

const form = reactive<Record<string, string>>({})
const tableNameEdited = ref(false)
const manualPo = ref<string>()
const countryEdited = ref(false)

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
    message.value = await downloadBlob(blob, downloadName, props.module, isCurrent)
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
  form.shipper = value(header.shipper) || '华兴玩具制品（河源）有限公司'
  form.consignee = value(header.consignee) || '华登玩具制品有限公司'
  form.cutoff = value(header.cutoff)
  const lineContracts = [...new Set((source.lines ?? []).map((line) => value(line.contract).trim()).filter(Boolean))]
  form.contractNo = value(header.contractNo).trim() || lineContracts[0] || ''
  form.vesselName = value(header.vessel)
  form.voyageNo = value(header.voyage)
  form.transportCompany = value(header.transportCompany)
  form.containerType = value(header.containerType)
  form.tradeTerm = value(header.tradeTerm) || 'FOB'
  form.originPort = value(header.originPort) || '盐田'
  form.bookingNo = value(header.bookingNo) || value(header.soNo)
  form.containerNo = value(header.containerNo)
  form.tareWeight = value(header.tareWeight)
  form.shippingClerk = value(header.shippingClerk) || value(header.preparer)
  form.soNo = value(header.soNo)
  form.poNo = props.w217Target ? w217MailPo(source) : value(header.poNo)
  form.orderNo = value(header.orderNo)
  form.productionNo = value(header.productionNo)
  form.filingCode = value(header.filingCode)
  form.carrierName = value(header.carrierName)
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
  form.transportCompany = value(header.transport) || value(header.transportCompany)
  if (props.module === 'truck' && !form.transportCompany) {
    form.transportCompany = value(header.transportCompanyName)
  }
  const manualName = props.module === 'truck'
    ? manualTruckTableName(header.tableName, header.tableNameEdited, form.transportCompany, form.originPort)
    : ''
  tableNameEdited.value = Boolean(manualName)
  form.tableName = manualName || formatTruckTableName(form.transportCompany, form.originPort) || value(header.tableName)
}

async function enrichFromSchedule() {
  const doc = detail.value
  const factoryId = props.factoryId
  const query = [form.soNo, form.bookingNo, form.contractNo, form.filingCode, form.poNo]
    .map((item) => String(item || '').trim())
    .find(Boolean)
  if (!query) return
  try {
    const items = await searchScheduleProducts(factoryId, query)
    if (detail.value !== doc || props.factoryId !== factoryId) return
    const item = items[0]
    if (!item) return
    if (!String(form.contractNo || '').trim() && item.contract_no) form.contractNo = String(item.contract_no)
    fillSchedulePo(item.customer_po)
    if (!String(form.filingCode || '').trim() && item.product_code) form.filingCode = String(item.product_code)
    fillScheduleCountry(items, query)
    if (!String(form.brandName || '').trim() && item.brand) form.brandName = String(item.brand)
    if (!String(form.brandNote || '').trim() && item.brand) form.brandNote = String(item.brand)
    form.soNo = String(form.soNo || item.so_number || '')
    if (form.contractNo || form.poNo) lookupWarning.value = ''
  } catch {
    // silent enrichment: manual fields remain editable
  }
}

async function loadDetail(doc: GeneratedDoc | null) {
  const request = ++detailRequest
  const factoryId = props.factoryId
  detail.value = null
  lookupWarning.value = ''
  loadingDetail.value = Boolean(doc)
  if (!doc) return
  const isCurrent = () => detailRequest === request && props.factoryId === factoryId && selectedId.value === doc.id
  try {
    const loaded = await getGeneratedDoc(factoryId, doc.id)
    if (!isCurrent()) return
    detail.value = loaded
    fillForm(loaded)
    void enrichFromSchedule()
    if (!String(form.poNo || '').trim() && String(form.contractNo || '').trim()) {
      void onContractChange()
    } else if (!String(form.contractNo || '').trim() && String(form.filingCode || '').trim()) {
      void onFilingCodeChange()
    } else if (String(form.contractNo || '').trim() && !String(form.brandNote || '').trim()) {
      void onContractChange()
    }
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

async function load() {
  const request = ++listRequest
  const factoryId = props.factoryId
  const module = props.module
  const isCurrent = () => listRequest === request && props.factoryId === factoryId && props.module === module
  loading.value = true
  try {
    const listed = await listGeneratedDocs(factoryId, module)
    if (!isCurrent()) return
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
    await loadDetail(selectedDoc.value)
    if (!isCurrent()) return
    if (!selectedDoc.value && props.initialMailTaskId) {
      message.value = `未找到本次${props.w217Target ? ' W 车' : ''}的邮件资料，请在列表中选择后导入。`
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
  showDetail.value = false
  message.value = ''
  await loadDetail(doc)
}

function buildHeader(): Record<string, unknown> {
  if (!detail.value) return {}
  return {
    ...(detail.value.header ?? {}),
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

type ScheduleLookup = { factoryId: string; fields: Record<string, string>; exactContract?: boolean }

function mailLineCode(line: Record<string, unknown>) {
  return String(line.product_code || line.filingCode || line.declareCode || '').trim()
}

function mailLineContract(line: Record<string, unknown>, exactContract: boolean) {
  const source = exactContract && line.source && typeof line.source === 'object' ? line.source as Record<string, unknown> : {}
  return String(source.contract || line.contract_no || line.contract || '').trim()
}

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
  const readCode = lookup.exactContract ? w217FilingCode : mailLineCode
  const lineCodes = [...new Set(lines.map(readCode).filter(Boolean))]
  const fallback = String(fallbackCode || '').trim()
  const codes = lineCodes.length ? lineCodes : (fallback ? [fallback] : [])
  const exactFallback = lookup.exactContract && !lineCodes.length
  const knownPo = exactFallback ? (lookup.fields.poNo || '').trim() : ''
  const normalized = (value: unknown) => String(value ?? '').trim().toLowerCase()
  const matchesContract = (value: unknown) => normalized(value) === normalized(contract)
  const matchesPo = (value: unknown) => !knownPo || normalized(value) === normalized(knownPo)
  const codeKey = (value: unknown) => lookup.exactContract ? normalized(value) : String(value || '').trim()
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
    const contractByCode = new Map<string, string>()
    for (const item of matched) {
      const code = codeKey(item.product_code)
      if (code && item.product_name && !nameByCode.has(code)) nameByCode.set(code, String(item.product_name))
    }
    if (codes.length) {
      const missing = codes.filter(code => !matched.some(item => matchesCode(item.product_code, code)))
      if (missing.length) {
        const unresolved: string[] = []
        for (const code of missing) {
          const found = await searchScheduleProducts(lookup.factoryId, lookup.exactContract ? [contract, code, knownPo].filter(Boolean).join(' ') : code)
          const hit = found.find(item => {
            if (lookup.exactContract) return matchesContract(item.contract_no) && matchesCode(item.product_code, code) && matchesPo(item.customer_po)
            const itemContract = String(item.contract_no || '').trim()
            const codeMatches = String(item.product_code || '').replace(/\s+/g, '') === code.replace(/\s+/g, '')
            return itemContract && (codeMatches || String(item.product_name || '').includes(code))
          })
          if (hit) {
            contractByCode.set(code, String(hit.contract_no || '').trim())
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
          const lineContract = lookup.exactContract ? contract : String(line.contract || line.contract_no || '').trim()
          const productName = String(line.description || line.name || line.product_name || nameByCode.get(codeKey(code)) || '').trim()
          return {
            ...line,
            contract: lineContract || contractByCode.get(code) || contract,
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
      contract: item.contract_no || contract,
      filingCode: item.product_code,
      declareCode: item.product_code,
      product_code: item.product_code,
      description: item.product_name || '',
      name: item.product_name || '',
      quantity: item.quantity ?? null,
      cartons: item.cartons ?? null,
      coefficient: item.coefficient ?? null,
      grossWeight: item.gross_weight ?? null,
      netWeight: item.net_weight ?? null,
      cbm: item.cbm ?? null,
      country: fields.country || item.country || '',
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
    const ownContract = mailLineContract(line, true) || contract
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

async function fillProductNames(lines: Array<Record<string, unknown>>, factoryId = props.factoryId): Promise<Array<Record<string, unknown>>> {
  const names = new Map<string, string>()
  for (const line of lines) {
    const code = String(line.product_code || line.filingCode || line.declareCode || '').trim()
    const contract = String(line.contract || line.contract_no || '').trim()
    if (!code) continue
    const found = await searchScheduleProducts(factoryId, code)
    const candidates = found.filter((item) => item.product_name && (String(item.product_code || '').replace(/\s+/g, '') === code.replace(/\s+/g, '') || String(item.product_name).includes(code)))
    const hit = candidates.find((item) => contract && String(item.contract_no || '').trim() === contract) || candidates[0]
    if (hit?.product_name) names.set(`${contract}|${code}`, String(hit.product_name))
  }
  return lines.map((line) => {
    const code = String(line.product_code || line.filingCode || line.declareCode || '').trim()
    const contract = String(line.contract || line.contract_no || '').trim()
    const productName = productNameForCode(line.description || line.name || line.product_name || names.get(`${contract}|${code}`) || '', code)
    return { ...line, product_name: productName, name: productName, description: productName }
  })
}

async function importCabinet() {
  const doc = detail.value
  if (!doc || busyId.value) return
  const factoryId = props.factoryId
  const w217Target = props.w217Target
  const lines = doc.lines ?? []
  const header = buildHeader()
  const formAtClick = { ...form }
  const lookup = { factoryId, fields: { ...formAtClick }, exactContract: w217Target }
  if (w217Target) {
    // The SO mail editor displays brandNote and bookingNo; use their current values.
    header.brandName = formAtClick.brandNote
    header.soNo = formAtClick.bookingNo
    if (!displayFields.value.some(field => field.key === 'tradeTerm')) header.tradeTerm = doc.header?.tradeTerm
    lookup.fields.poNo = w217MailPo(doc)
    header.poNo = lookup.fields.poNo
    delete header.po_no
    delete header.cartonMark
  }
  busyId.value = doc.id
  try {
    const contractSet = new Set(lines.map(line => mailLineContract(line, !!w217Target)).filter(Boolean))
    const mailContract = w217Target && contractSet.size === 1 ? [...contractSet][0] : undefined
    const contract = mailContract || formAtClick.contractNo || String(doc.header?.contractNo || '')
    const resolvedLines = w217Target
      ? await resolveW217ScheduleLines(contract, lines, contractSet, String(doc.header?.filingCode || ''), lookup)
      : contractSet.size <= 1
        ? await resolveValidatedScheduleLines(contract, lines, formAtClick.filingCode, lookup)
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
    if (contractSet.size > 1) header.contractNo = [...contractSet][0]
    const payload = { taskId: doc.task_id, filename: doc.filename, header, lines: applyEditedCountry(resolvedLines, formAtClick.country) }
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
    const saved = await updateGeneratedDoc(factoryId, doc.id, buildHeader(), lines)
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
  if (!selectedDoc.value || !doc) return
  const factoryId = props.factoryId
  const request = ++truckImportRequest
  const lookup = { factoryId, fields: { ...form } }
  const lines = doc.lines ?? []
  const contractSet = new Set(lines.map((line) => String((line as Record<string, unknown>).contract_no || (line as Record<string, unknown>).contract || '').trim()).filter(Boolean))
  let resolvedLines: Array<Record<string, unknown>> | null = null
  const warehouseDoc = String(doc.header?.shipment_mode || '').toLowerCase() === 'warehouse'
  if (contractSet.size <= 1) {
    resolvedLines = await resolveValidatedScheduleLines(
      form.contractNo || String(doc.header?.contractNo || ''),
      lines as Array<Record<string, unknown>>,
      form.filingCode,
      lookup,
    )
    if (!resolvedLines) {
      if (!warehouseDoc || doc !== detail.value || props.factoryId !== factoryId || request !== truckImportRequest) return
      resolvedLines = await fillProductNames(lines as Array<Record<string, unknown>>)
      message.value = ''
    }
  } else {
    resolvedLines = await fillProductNames(lines as Array<Record<string, unknown>>)
    message.value = ''
  }
  if (doc !== detail.value || props.factoryId !== factoryId || selectedId.value !== doc.id || request !== truckImportRequest) return
  const header = buildHeader()
  if (contractSet.size > 1) header.contractNo = [...contractSet][0]
  emit('import-truck', {
    mode,
    taskId: doc.task_id,
    filename: doc.filename,
    header,
    lines: applyEditedCountry(resolvedLines, form.country),
  })
  markImported(factoryId, doc.id)
  message.value = `已把 ${doc.filename} 导到${mode === 'buzzbee' ? '运输公司派车' : '盐田散货W车'}。`
}

function onFieldChange(key: string) {
  if (key === 'filingCode') void onFilingCodeChange()
  if (key === 'contractNo') void onContractChange()
}

function onFieldInput(key: string, event: Event) {
  if (key === 'poNo') manualPo.value = (event.target as HTMLInputElement).value
  if (props.module === 'truck' && key === 'tableName') {
    tableNameEdited.value = Boolean((event.target as HTMLInputElement).value.trim())
  }
}

async function onContractChange() {
  const doc = detail.value
  const factoryId = props.factoryId
  const contract = String(form.contractNo || '').trim()
  if (!contract) return
  const isCurrent = () => detail.value === doc && props.factoryId === factoryId && form.contractNo?.trim() === contract
  lookupWarning.value = ''
  try {
    const items = await searchScheduleProducts(factoryId, contract)
    if (!isCurrent()) return
    const matched = items.find((item) => String(item.contract_no || '').trim().toLowerCase() === contract.toLowerCase())
    if (!matched) {
      if (String(form.filingCode || '').trim()) {
        await onFilingCodeChange()
        if (!isCurrent()) return
        if (String(form.contractNo || '').trim()) return
      }
      lookupWarning.value = `未找到合同号 ${contract} 对应的厂区总排期`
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
  const doc = detail.value
  const factoryId = props.factoryId
  const code = String(form.filingCode || '').trim()
  if (!code) return
  try {
    const items = await searchScheduleProducts(factoryId, code)
    if (detail.value !== doc || props.factoryId !== factoryId || form.filingCode?.trim() !== code) return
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
    message.value = `识别备案货号失败：${getApiErrorMessage(error)}`
  }
}

async function importTruckDoc(doc: GeneratedDoc) {
  if (doc.id === detail.value?.id) {
    await importTruck('bulk')
    return
  }
  const factoryId = props.factoryId
  const request = ++truckImportRequest
  const isCurrent = () => request === truckImportRequest && factoryId === props.factoryId
  try {
    const data = await getGeneratedDoc(factoryId, doc.id)
    if (!isCurrent()) return
    const header = data.header ?? {}
    const country = mailCountry(header)
    const fields = {
      country,
      brandName: value(header.brandName),
      brandNote: value(header.brandNote),
      bookingNo: value(header.bookingNo),
      soNo: value(header.soNo),
      poNo: value(header.poNo),
      filingCode: value(header.filingCode),
    }
    const resolvedLines = await resolveValidatedScheduleLines(
      value(header.contractNo),
      (data.lines ?? []) as Array<Record<string, unknown>>,
      fields.filingCode,
      { factoryId, fields },
    )
    if (!isCurrent() || !resolvedLines) return
    emit('import-truck', {
      mode: 'bulk',
      taskId: data.task_id,
      filename: data.filename,
      header: { ...header, country },
      lines: resolvedLines,
    })
    markImported(factoryId, data.id)
    message.value = `已把 ${doc.filename} 导入盐田散货W车。`
  } catch (error) {
    if (isCurrent()) message.value = `导入失败：${getApiErrorMessage(error)}`
  }
}

async function exportEmail() {
  if (!selectedDoc.value || !detail.value) return
  const subject = form.subject || `${props.module === 'truck' ? 'Truck' : 'Shipment'} Advice ${form.soNo || form.contractNo || ''}`.trim()
  const lines = detail.value.lines ?? []
  const summary = lines.map((line) => {
    const row = line as Record<string, unknown>
    return `- ${String(row.product_code || row.filingCode || '')} | ${String(row.product_name || row.description || '')} | qty ${String(row.quantity ?? '')} | ctns ${String(row.cartons ?? '')}`
  }).join('\n')
  const body = [
    `合同号: ${form.contractNo || ''}`,
    `订单号: ${form.orderNo || ''}`,
    `备案货号: ${form.filingCode || ''}`,
    `PO（箱唛）: ${form.poNo || ''}`,
    `SO: ${form.soNo || ''}`,
    `订舱号: ${form.bookingNo || ''}`,
    `船名: ${form.vesselName || ''}`,
    `航次: ${form.voyageNo || ''}`,
    `运输公司: ${form.transportCompany || ''}`,
    `截单日期: ${form.sailingDate || form.cutoff || ''}`,
    `装货港: ${form.originPort || ''}`,
    `出口国家: ${form.country || ''}`,
    '',
    '明细:',
    summary,
  ].join('\n')
  const eml = [
    `From: ${form.shipper || 'shipping@example.com'}`,
    `To: ${form.consignee || 'customer@example.com'}`,
    `Subject: ${subject}`,
    `Date: ${new Date().toUTCString()}`,
    'MIME-Version: 1.0',
    'Content-Type: text/plain; charset=UTF-8',
    '',
    body,
  ].join('\r\n')
  const blob = new Blob([eml], { type: 'message/rfc822' })
  const filename = `${selectedDoc.value.filename.replace(/\.[^.]+$/, '')}_邮件资料.eml`
  try {
    message.value = await downloadBlob(blob, filename, props.module)
  } catch (error) {
    message.value = `导出邮件失败：${getApiErrorMessage(error)}`
  }
}

async function exportEmailDoc(doc: GeneratedDoc) {
  try {
    const data = await getGeneratedDoc(props.factoryId, doc.id)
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
    message.value = await downloadBlob(blob, `${subject}.eml`, props.module)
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
watch(() => props.factoryId, load)
watch([() => props.initialMailTaskId, () => props.initialMailRevision], ([taskId]) => {
  if (!taskId) return
  selectedId.value = ''
  showDetail.value = false
  void loadDetail(null)
  void load()
})
watch(() => props.w217Target, (active) => {
  if (!detail.value) return
  if (active) form.poNo = w217MailPo(detail.value)
  else if (!form.poNo?.trim()) void enrichFromSchedule()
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
        <span class="rounded-full bg-emerald-50 px-2 py-0.5 text-[10px] font-semibold tabular-nums text-emerald-700">{{ docs.length }}</span>
      </div>
      <div class="flex flex-wrap items-center gap-2">
        <template v-if="docsPanelOpen">
          <label v-if="docs.length" class="inline-flex items-center gap-1 text-[10px] font-medium text-slate-500">
            <input type="checkbox" aria-label="全选生成文件" :checked="allDocsSelected" @change="onToggleAllDocs">
            全选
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
          <button type="button" class="inline-flex h-7 items-center gap-1 rounded border border-slate-200 px-2 text-[11px] text-slate-600" @click="load">
            <RefreshCw class="size-3" :class="loading ? 'animate-spin' : ''" />刷新
          </button>
          <button
            v-if="!compact && docs.length"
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

      <template v-if="!compact && docs.length">
        <div v-show="docsListOpen" :id="docsListId" class="flex flex-wrap gap-2 border-b border-slate-100 px-4 py-2">
          <div v-for="doc in docs" :key="doc.id" class="inline-flex max-w-full items-center gap-1.5 rounded-lg border px-2 py-1 text-[11px]" :class="doc.id === selectedId ? 'border-emerald-400 bg-emerald-50 ring-2 ring-emerald-400/30' : 'border-slate-200'">
            <input type="checkbox" :aria-label="`选择 ${attachmentLabel(doc)}`" :checked="selectedDocIds.includes(doc.id)" @change="toggleDoc(doc.id)">
            <button type="button" class="inline-flex max-w-full items-center gap-1.5" :class="doc.id === selectedId ? 'text-emerald-800' : 'text-slate-600'" @click="selectDoc(doc)">
              <span v-if="!isImported(doc)" role="img" aria-label="待导入邮件" class="size-1.5 shrink-0 rounded-full bg-rose-500"></span>
              <span class="truncate" :title="doc.filename">{{ attachmentLabel(doc) }}</span>
            </button>
          </div>
        </div>

        <div v-if="selectedDoc" class="p-3">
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

          <div class="mt-2 grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
            <template v-for="field in displayFields" :key="field.key">
              <ShippingCountryInput
                v-if="field.key === 'country'"
                v-model="form.country"
                :hint="field.hint"
                @update:model-value="countryEdited = true"
              />
              <label v-else class="block">
                <span class="mb-0.5 flex items-center gap-1 text-[9px] font-medium text-slate-400">
                  {{ field.label }}
                  <span class="rounded bg-slate-100 px-1 py-0.5 text-[8px] text-slate-500">{{ detail?.module === 'so_dk' && field.key === 'number' ? '生成时编号' : w217Target && field.key === 'poNo' ? '邮件识别/手动' : field.hint }}</span>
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
                  :readonly="detail?.module === 'so_dk' && field.key === 'number'"
                  :placeholder="detail?.module === 'so_dk' && field.key === 'number' ? '待制单' : field.hint === '手动' ? '装柜后补录' : ''"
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
              {{ w217Target ? '导入 W217 明细' : isCabinetImported(selectedDoc) ? '已导入柜表' : '导入柜表' }}
            </button>
            <button
              v-else
              type="button"
              class="inline-flex h-7 items-center gap-1 rounded-md bg-emerald-600 px-3 text-[10px] font-semibold text-white disabled:opacity-50"
              :disabled="loadingDetail"
              @click="importTruck('bulk')"
            >导入盐田散货W车</button>
            <template v-if="showSelectedMailActions">
              <button type="button" :disabled="downloadingDoc" @click="downloadDoc(selectedDoc)" class="inline-flex h-7 items-center gap-1 rounded-md border border-emerald-200 px-2.5 text-[10px] font-semibold text-emerald-700 disabled:opacity-50">
                <Download class="size-3" />下载
              </button>
              <button type="button" class="inline-flex h-7 items-center gap-1 rounded-md border border-slate-200 px-2.5 text-[10px] font-semibold text-slate-700" :disabled="!detail" @click="exportEmail">
                <Mail class="size-3" />导出邮件
              </button>
              <button type="button" class="inline-flex h-7 items-center gap-1 rounded-md border border-slate-200 px-2.5 text-[10px] font-semibold text-slate-600" @click="showDetail = !showDetail">
                <ChevronDown class="size-3" :class="showDetail ? 'rotate-180' : ''" />打开详情信息
              </button>
            </template>
            <template v-if="!simplifyMailPanel">
              <button
                v-if="pendingId === selectedDoc.id"
                type="button"
                class="inline-flex h-7 items-center gap-1 rounded-md border border-rose-300 px-2.5 text-[10px] font-semibold text-rose-700 disabled:opacity-50"
                :disabled="busyId === selectedDoc.id"
                @click="confirmDelete(selectedDoc)"
              >
                <Trash2 class="size-3" />确认删除
              </button>
              <button v-else type="button" class="inline-flex h-7 items-center gap-1 rounded-md border border-rose-200 px-2.5 text-[10px] font-semibold text-rose-600" @click="askDelete(selectedDoc)">
                <Trash2 class="size-3" />删除
              </button>
            </template>
          </div>

          <dl v-if="showSelectedMailActions && showDetail" class="mt-3 grid gap-2 rounded-lg bg-slate-50 p-3 text-[11px] text-slate-600 sm:grid-cols-2">
            <div><dt class="text-slate-400">文件名</dt><dd class="break-all font-medium text-slate-700">{{ selectedDoc.filename }}</dd></div>
            <div><dt class="text-slate-400">模块</dt><dd class="font-medium text-slate-700">{{ selectedDoc.module }}</dd></div>
            <div><dt class="text-slate-400">任务 ID</dt><dd class="break-all font-medium text-slate-700">{{ selectedDoc.task_id || '—' }}</dd></div>
            <div><dt class="text-slate-400">生成时间</dt><dd class="font-medium text-slate-700">{{ selectedDoc.created_at.replace('T', ' ') }}</dd></div>
            <div><dt class="text-slate-400">明细行数</dt><dd class="font-medium text-slate-700">{{ detail?.lines.length ?? 0 }}</dd></div>
          </dl>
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
        <p v-else class="px-4 py-3 text-[11px] text-slate-400">暂无自动生成文件；确认邮件后会自动生成。</p>
      </template>
    </CollapsibleContent>
  </Collapsible>
</template>
