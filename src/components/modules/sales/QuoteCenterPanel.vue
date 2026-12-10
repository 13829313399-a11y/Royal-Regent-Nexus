<script setup lang="ts">
import EduQuoteReview from './EduQuoteReview.vue'
import { http } from '@/lib/http'
import { convertEduQuote, eduIssue, isEduCustomer, type EduQuote } from '@/lib/customerPriceConverters/edu'
import { createEduWorkbook } from '@/lib/customerPriceConverters/eduWorkbook'
import CustomerPricingSettingsPanel from './CustomerPricingSettingsPanel.vue'
import { customerPricingSettingsApi } from '@/api/customerPricingSettings'
import { stampPricingReference } from '@/lib/customerPriceConverters/pricingSettings'
import { buzzBeeTemplateUrl, createBuzzBeeTemplateWorkbook } from '@/lib/customerPriceConverters/buzzbeeTemplate'
import { CheckCircle2, Download, Eye, Search, UploadCloud, Users } from '@lucide/vue'
import { computed, ref, watch } from 'vue'
import SectionPanel from '@/components/common/SectionPanel.vue'
import CustomerPriceArtifactPanel from '@/components/modules/sales/CustomerPriceArtifactPanel.vue'
import type { CustomerPriceInternalQuoteArtifact } from '@/api/customerPriceArtifact'
import {
  buildBuzzBeeCustomerQuoteFileName,
  convertBuzzBeeInternalQuote,
  type BuzzBeeConversionResult,
} from '@/lib/customerPriceConverters/buzzbee'
import {
  DISNEY_CUSTOMER_QUOTE_TEMPLATE_URL,
  buildDisneyCustomerQuoteFileName,
  convertDisneyInternalQuote,
  createDisneyCustomerQuoteWorkbook,
  type DisneyConversionResult,
} from '@/lib/customerPriceConverters/disney'
import {
  DICKY_CUSTOMER_QUOTE_TEMPLATE_URL,
  buildDickyCustomerQuoteFileName,
  convertDickyInternalQuote,
  createDickyCustomerQuoteWorkbook,
  type DickyConversionResult,
} from '@/lib/customerPriceConverters/dicky'
import {
  CAIXING_PLASTIC_CUSTOMER_QUOTE_TEMPLATE_URL,
  CAIXING_PLUSH_CUSTOMER_QUOTE_TEMPLATE_URL,
  buildCaixingCustomerQuoteFileName,
  convertCaixingInternalQuote,
  createCaixingCustomerQuoteWorkbook,
  type CaixingConversionResult,
  type CaixingProductType,
} from '@/lib/customerPriceConverters/caixing'
import {
  THREE_SIXTY_CUSTOMER_QUOTE_TEMPLATE_URL,
  buildThreeSixtyCustomerQuoteFileName,
  convertThreeSixtyInternalQuote,
  createThreeSixtyCustomerQuoteWorkbook,
  type ThreeSixtyConversionResult,
} from '@/lib/customerPriceConverters/threeSixty'
import HuaxingThreeSixtyReview from './HuaxingThreeSixtyReview.vue'
import { convertHuaxing360InternalQuote, huaxing360PreviewSheets, validateHuaxing360Export, type Huaxing360Result } from '@/lib/customerPriceConverters/huaxingThreeSixty'
import { createHuaxing360Workbook } from '@/lib/customerPriceConverters/huaxingThreeSixtyWorkbook'
import YinhuiQuoteReview from '@/components/modules/sales/YinhuiQuoteReview.vue'
import YinhuiDraftReview from '@/components/modules/sales/YinhuiDraftReview.vue'
import { createYinhuiDraft, loadYinhuiDraft, saveYinhuiDraft, type YinhuiDraft } from '@/lib/customerPriceConverters/yinhuiDraft'
import { buildYinhuiCustomerQuoteFileName, isYinhuiCustomer, validateYinhuiExport, type YinhuiConversionResult } from '@/lib/customerPriceConverters/yinhui'
import { combineDickieV2 } from '@/lib/customerPriceConverters/dickieV2'
import { yinhuiTemplateUrl } from '@/lib/customerPriceConverters/yinhuiProfiles'
import { createYinhuiCustomerQuoteWorkbook } from '@/lib/customerPriceConverters/yinhuiTemplate'
import { useAppStore } from '@/stores/app'
import {
  prepareP4CustomerConversion,
  type P4ConfiguredCustomerId,
  type P4PreparedCustomerConversion,
} from '@/lib/customerPriceConverters/p4CustomerAdapter'
import { useAuthStore } from '@/stores/auth'

type ConversionStatus = '待转换' | '待复核' | '已生成'
type DetailCompareStatus = '上调' | '下调' | '持平'

interface CustomerPriceConversionRow {
  id: string
  customerId: string
  customer: string
  workshop: string
  internalPriceHkd: number
  customerPriceHkd: number
  marginBand: string
  status: ConversionStatus
  quoteNo: string
  sourceFileName: string
  updatedAt: string
}

interface CustomerOption {
  id: string
  name: string
  factoryId: string
  department: string
}

interface QuoteSheetDetailRow {
  id: string
  sheetId: string
  sheetName: string
  itemNo: string
  description: string
  internalPriceHkd: number
  customerPriceHkd: number
  previousCustomerPriceHkd: number
  differenceHkd: number
  marginBand: string
  compareStatus: DetailCompareStatus
}

interface ImportedWorkbookSheet {
  id: string
  name: string
  sourceFileName: string
  rowCount: number
  totalInternalHkd: number
  totalCustomerHkd: number
  details: QuoteSheetDetailRow[]
}

interface ExportedQuoteVersion {
  eduPrices?: number[]
  pricingSnapshotId?: string
  id: string
  fileName: string
  customerId: string
  customerName: string
  productType?: CaixingProductType
  createdAt: string
  sheetCount: number
  detailCount: number
  totalCustomerHkd: number
  deltaFromPreviousHkd: number
}

const authStore = useAuthStore()
const appStore = useAppStore()
const activeFactoryId = computed(() => appStore.activeProductionFactory.id)

const customerOptions: CustomerOption[] = [
  {
    id: 'buzzbee',
    name: 'BuzzBee',
    factoryId: 'huaxing',
    department: 'sales-business',
  },
  {
    id: 'disney',
    name: '迪士尼',
    factoryId: 'huaxing',
    department: 'sales-business',
  },
  {
    id: 'dicky',
    name: 'Dickie',
    factoryId: 'huaxing',
    department: 'sales-business',
  },
  {
    id: 'caixing',
    name: '彩星',
    factoryId: 'huaxing',
    department: 'sales-business',
  },
  {
    id: 'yinhui',
    name: '银辉',
    factoryId: 'huaxing',
    department: 'sales-business',
  },
  { id: 'edu', name: 'EDU', factoryId: 'huaxing', department: 'sales-business' },
  { id: 'three-sixty-huaxing', name: '360（华兴临时）', factoryId: 'huaxing', department: 'sales-business' },
  {
    id: 'three-sixty',
    name: '360',
    factoryId: 'huakang-a',
    department: 'sales-business',
  },
]

const selectedCustomerId = ref(
  customerOptions.find((customer) => customer.factoryId === activeFactoryId.value)?.id ?? '',
)
// Maintenance selection never feeds the conversion or its frozen pricing snapshot.
const settingsCustomerId = ref(selectedCustomerId.value)
const caixingProductTypeOptions = [
  { id: 'plastic', label: '塑胶', detail: '塑胶 / 注塑类报客价' },
  { id: 'plush', label: '毛绒', detail: '毛绒 / 车衣车发类报客价' },
] satisfies Array<{ id: CaixingProductType, label: string, detail: string }>
const selectedCaixingProductType = ref<CaixingProductType>('plastic')
const importedCaixingProductType = ref<CaixingProductType | ''>('')
const detailSearchQuery = ref('')
const importedCustomerId = ref('')
const importedFileName = ref('')
const importedFileSize = ref('')
const importedAt = ref('')
const receivedQuoteNo = ref('')
const receivedVersionLabel = ref('')
const importErrorMessage = ref('')
const exportErrorMessage = ref('')
const isImportingInternalQuote = ref(false)
const isExportingCustomerQuote = ref(false)
const selectedSheetId = ref('all')
const selectedExportVersionId = ref('')
const importedWorkbookSheets = ref<ImportedWorkbookSheet[]>([])
const exportedQuoteVersions = ref<ExportedQuoteVersion[]>([])
const buzzBeeConversionResult = ref<BuzzBeeConversionResult | null>(null)
const disneyConversionResult = ref<DisneyConversionResult | null>(null)
const dickyConversionResult = ref<DickyConversionResult | null>(null)
const eduQuote = ref<EduQuote | null>(null)
const dickieBatch = ref<DickyConversionResult[]>([])
let previewedDickieBatch: DickyConversionResult | null = null
function invalidateDickieBatchPreview() {
  if (previewedDickieBatch && dickyConversionResult.value === previewedDickieBatch) {
    dickyConversionResult.value = null
    importedWorkbookSheets.value = []
    importedFileName.value = ''
    importedCustomerId.value = ''
  }
  previewedDickieBatch = null
}
function removeDickieFromBatch(index: number) {
  if (isExportingCustomerQuote.value) return
  invalidateDickieBatchPreview()
  dickieBatch.value.splice(index, 1)
}
function clearDickieBatch() {
  if (isExportingCustomerQuote.value) return
  invalidateDickieBatchPreview()
  dickieBatch.value = []
}
function addDickieToBatch() {
  const result = dickyConversionResult.value
  if (activeFactoryId.value !== 'huaxing' || !canExportCustomerQuote.value || !result?.v2Data || result.v2Data.products.length !== 1) return
  const identity = result.v2Data.products[0]!.identity
  if (dickieBatch.value.some(r => r.v2Data!.products[0]!.identity === identity)) return
  dickieBatch.value.push(result)
}
function previewDickieBatch() {
  if (activeFactoryId.value !== 'huaxing' || selectedCustomerId.value !== 'dicky' || !canExportSelectedCustomer.value || !dickieBatch.value.length || isImportingInternalQuote.value || isExportingCustomerQuote.value) return
  try {
    const result = combineDickieV2(dickieBatch.value)
    dickyConversionResult.value = result
    previewedDickieBatch = dickyConversionResult.value
    receivedQuoteNo.value = ''
    receivedVersionLabel.value = ''
    importedCustomerId.value = 'dicky'
    importedWorkbookSheets.value = result.sheets
    importedFileName.value = result.sourceFileName
    selectedSheetId.value = 'all'
    exportErrorMessage.value = ''
  } catch (error) {
    exportErrorMessage.value = error instanceof Error ? error.message : '合并报价失败'
  }
}
const caixingConversionResult = ref<CaixingConversionResult | null>(null)
const huaxing360Result = ref<Huaxing360Result | null>(null)
function refreshHuaxing360Preview() {
  if (huaxing360Result.value && importedCustomerId.value === 'three-sixty-huaxing') importedWorkbookSheets.value = huaxing360PreviewSheets(huaxing360Result.value)
}
watch(huaxing360Result, refreshHuaxing360Preview, { deep: true })
const threeSixtyConversionResult = ref<ThreeSixtyConversionResult | null>(null)
const yinhuiConversionResult = ref<YinhuiConversionResult | null>(null)
const yinhuiConfirmed = ref(false)
const yinhuiDraft = ref<YinhuiDraft | null>(null)
watch(yinhuiConversionResult, result => { if (yinhuiDraft.value?.result !== result) yinhuiDraft.value = null })
function yinhuiDraftStatus(result: YinhuiConversionResult) {
  const issues = result.quoteData.importIssues || []
  const pending = issues.filter(issue => issue.code === 'blank_amount').length
  const blocking = issues.length - pending
  return ['银辉导入草稿', blocking ? `${blocking} 项原表问题待补正` : '待核对确认', pending ? `${pending} 项待补价，知悉后可确认输出` : ''].filter(Boolean).join(' · ')
}
function updateYinhuiDraft(draft: YinhuiDraft) {
  yinhuiConfirmed.value = false
  yinhuiDraft.value = draft
  yinhuiConversionResult.value = draft.result
  importedWorkbookSheets.value = draft.result.sheets
  if (importedFileSize.value) importedFileSize.value = `${importedFileSize.value.split(' · ')[0]} · ${yinhuiDraftStatus(draft.result)}`
  exportErrorMessage.value = ''
}
function downloadYinhuiDraft() {
  if (!yinhuiDraft.value || !canExportSelectedCustomer.value || isExportingCustomerQuote.value) return
  downloadGeneratedFile(saveYinhuiDraft(yinhuiDraft.value), `银辉-${yinhuiDraft.value.result.quoteData.model}-内部核对草稿.json`, 'application/json;charset=utf-8')
}
const isImportDragActive = ref(false)
let importDragDepth = 0
const XLSX_MIME_TYPE = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
const EXCEL_HTML_MIME_TYPE = 'application/vnd.ms-excel;charset=utf-8'
const preparedP4Conversions = new Map<string, {
  handoff: CustomerPriceInternalQuoteArtifact
  conversion: P4PreparedCustomerConversion
  factoryId: string
  factoryGeneration: number
}>()
let factoryGeneration = 0
let importRequestSequence = 0
let exportRequestSequence = 0

const conversionRows = ref<CustomerPriceConversionRow[]>([
  {
    id: 'QTC-HKA-260707-018',
    customerId: 'buzzbee',
    customer: 'BuzzBee',
    workshop: '啤机车间 A',
    internalPriceHkd: 12.86,
    customerPriceHkd: 15.4,
    marginBand: '19.8%',
    status: '待转换',
    quoteNo: '待生成',
    sourceFileName: '待导入',
    updatedAt: '今天 09:30',
  },
  {
    id: 'QTC-HKA-260707-022',
    customerId: 'disney',
    customer: '迪士尼',
    workshop: '啤机车间 A',
    internalPriceHkd: 8.42,
    customerPriceHkd: 10.2,
    marginBand: '21.1%',
    status: '待转换',
    quoteNo: '待生成',
    sourceFileName: '待导入',
    updatedAt: '今天 10:15',
  },
  {
    id: 'QTC-HKA-260709-041',
    customerId: 'dicky',
    customer: 'Dickie',
    workshop: '啤机车间 A',
    internalPriceHkd: 0,
    customerPriceHkd: 0,
    marginBand: '-',
    status: '待转换',
    quoteNo: '待生成',
    sourceFileName: '待导入',
    updatedAt: '今天 14:30',
  },
  {
    id: 'QTC-HKA-260708-031',
    customerId: 'caixing',
    customer: '彩星',
    workshop: '啤机车间 A',
    internalPriceHkd: 0,
    customerPriceHkd: 0,
    marginBand: '-',
    status: '待转换',
    quoteNo: '待生成',
    sourceFileName: '待导入',
    updatedAt: '今天 11:20',
  },
  {
    id: 'QTC-HKA-360-260728-001',
    customerId: 'three-sixty',
    customer: '360',
    workshop: '华康 A',
    internalPriceHkd: 0,
    customerPriceHkd: 0,
    marginBand: '-',
    status: '待转换',
    quoteNo: '待生成',
    sourceFileName: '待导入',
    updatedAt: '今天',
  },
  {
    id: 'QTC-HKB-260707-011',
    customerId: 'zuru',
    customer: 'Zuru',
    workshop: '啤机车间 B',
    internalPriceHkd: 16.08,
    customerPriceHkd: 19.1,
    marginBand: '18.8%',
    status: '待转换',
    quoteNo: '待生成',
    sourceFileName: '待导入',
    updatedAt: '昨天 17:40',
  },
  {
    id: 'QTC-HD-260707-004',
    customerId: 'spin-master',
    customer: 'Spin Master',
    workshop: '喷油车间',
    internalPriceHkd: 4.35,
    customerPriceHkd: 5.2,
    marginBand: '19.5%',
    status: '已生成',
    quoteNo: 'CQ-HD-260707-002',
    sourceFileName: 'Spin-Master-内部报价-260706.xlsx',
    updatedAt: '昨天 15:20',
  },
])

function isCurrentFactoryTask(factoryId: string, generation: number) {
  return factoryId === activeFactoryId.value && generation === factoryGeneration
}

function resetFactoryTransientState() {
  selectedCustomerId.value = customerOptions.find((customer) => customer.factoryId === activeFactoryId.value)?.id ?? ''
  settingsCustomerId.value = selectedCustomerId.value
  selectedCaixingProductType.value = 'plastic'
  importedCaixingProductType.value = ''
  detailSearchQuery.value = ''
  importedCustomerId.value = ''
  importedFileName.value = ''
  receivedQuoteNo.value = ''
  receivedVersionLabel.value = ''
  importedFileSize.value = ''
  importedAt.value = ''
  importErrorMessage.value = ''
  exportErrorMessage.value = ''
  isImportingInternalQuote.value = false
  isExportingCustomerQuote.value = false
  selectedSheetId.value = 'all'
  selectedExportVersionId.value = ''
  importedWorkbookSheets.value = []
  exportedQuoteVersions.value = []
  buzzBeeConversionResult.value = null
  disneyConversionResult.value = null
  dickyConversionResult.value = null
  dickieBatch.value = []
  caixingConversionResult.value = null
  threeSixtyConversionResult.value = null

  huaxing360Result.value = null
  yinhuiConversionResult.value = null
  yinhuiConfirmed.value = false
  isImportDragActive.value = false
  importDragDepth = 0
  eduQuote.value = null
  preparedP4Conversions.clear()
}

watch(activeFactoryId, () => {
  factoryGeneration += 1
  importRequestSequence += 1
  exportRequestSequence += 1
  resetFactoryTransientState()
})

const visibleCustomers = computed(() => customerOptions.filter(
  (customer) => customer.factoryId === activeFactoryId.value,
))
const artifactCustomerOptions = computed(() => visibleCustomers.value.map(({ id, name }) => ({ id, name })))
const hasConfiguredCustomerMappings = computed(() => visibleCustomers.value.length > 0)

const selectedCustomer = computed<CustomerOption>(() => {
  return visibleCustomers.value.find((customer) => customer.id === selectedCustomerId.value)
    ?? visibleCustomers.value[0]
    ?? {
      id: '',
      name: '未配置客户',
      factoryId: activeFactoryId.value,
      department: 'sales-business',
    }
})

const settingsCustomer = computed(() => visibleCustomers.value.find(customer => customer.id === settingsCustomerId.value)
  ?? visibleCustomers.value[0])

const canImportSelectedCustomer = computed(() => {
  if (!selectedCustomer.value.id) return false
  return authStore.can(
    'customer_price:import_internal_quote',
    selectedCustomer.value.factoryId,
    selectedCustomer.value.department,
  ) && authStore.can('customer_price:settings_read', selectedCustomer.value.factoryId, 'sales-business')
})

watch(() => authStore.can('customer_price:settings_read', activeFactoryId.value, 'sales-business'), allowed => { if (!allowed) resetFactoryTransientState() })

const canExportSelectedCustomer = computed(() => {
  if (!selectedCustomer.value.id) return false
  return authStore.can(
    'customer_price:export_customer_quote',
    selectedCustomer.value.factoryId,
    selectedCustomer.value.department,
  ) && authStore.can('customer_price:settings_read', selectedCustomer.value.factoryId, 'sales-business')
})

const selectedCustomerOperationSummary = computed(() => {
  if (!selectedCustomer.value.id) {
    return { value: '待配置', detail: '当前厂区尚未建立客户报客映射' }
  }
  if (canImportSelectedCustomer.value && canExportSelectedCustomer.value) {
    return { value: '可导入/输出', detail: '全部客户按相同权限操作' }
  }

  if (canImportSelectedCustomer.value) {
    return { value: '仅可导入', detail: '当前账号没有输出权限' }
  }

  if (canExportSelectedCustomer.value) {
    return { value: '仅可输出', detail: '当前账号没有导入权限' }
  }

  return { value: '仅查看', detail: '当前账号没有导入和输出权限' }
})

const selectedCaixingProductTypeOption = computed(() => {
  return caixingProductTypeOptions.find((option) => option.id === selectedCaixingProductType.value)
    ?? caixingProductTypeOptions[0]
})

const selectedImportMatchesCurrentChoice = computed(() => {
  if (importedCustomerId.value !== selectedCustomer.value.id) {
    return false
  }

  if (selectedCustomer.value.id !== 'caixing') {
    return true
  }

  return importedCaixingProductType.value === selectedCaixingProductType.value
})

const visibleConversionRows = computed(() => {
  if (!hasConfiguredCustomerMappings.value) return []
  return conversionRows.value.filter((row) => row.customerId === selectedCustomer.value.id)
})

const existingSelectedSourceFileName = computed(() => {
  if (['edu', 'buzzbee', 'disney', 'dicky', 'caixing', 'three-sixty', 'yinhui'].includes(selectedCustomer.value.id)) {
    return ''
  }

  return visibleConversionRows.value.find((row) => row.sourceFileName !== '待导入')?.sourceFileName ?? ''
})

const selectedImportFileName = computed(() => {
  if (selectedImportMatchesCurrentChoice.value && importedFileName.value) {
    return importedFileName.value
  }

  return existingSelectedSourceFileName.value
})

const selectedImportFileDetail = computed(() => {
  if (importErrorMessage.value && !selectedImportFileName.value) {
    return importErrorMessage.value
  }

  if (!selectedImportFileName.value) {
    return '导入后会锁定到当前选择客户'
  }

  if (selectedImportMatchesCurrentChoice.value) {
    return `${importedFileSize.value} · ${importedAt.value}`
  }

  return '已有内部报价来源'
})

const activeWorkbookSheets = computed(() => {
  return selectedImportMatchesCurrentChoice.value ? importedWorkbookSheets.value : []
})

const activeWorkbookDetailRows = computed(() => {
  return activeWorkbookSheets.value.flatMap((sheet) => sheet.details)
})

const selectedSheetRows = computed(() => {
  const baseRows = selectedSheetId.value === 'all'
    ? activeWorkbookDetailRows.value
    : activeWorkbookDetailRows.value.filter((row) => row.sheetId === selectedSheetId.value)
  const query = detailSearchQuery.value.trim().toLowerCase()

  if (!query) {
    return baseRows
  }

  return baseRows.filter((row) => {
    return row.sheetName.toLowerCase().includes(query)
      || row.itemNo.toLowerCase().includes(query)
      || row.description.toLowerCase().includes(query)
  })
})

const activeExportedVersions = computed(() => {
  return exportedQuoteVersions.value.filter((version) => {
    if (version.customerId !== selectedCustomer.value.id) {
      return false
    }

    if (selectedCustomer.value.id !== 'caixing') {
      return true
    }

    return version.productType === selectedCaixingProductType.value
  })
})

const hasActiveBuzzBeeConversion = computed(() => {
  return selectedCustomer.value.id === 'buzzbee'
    && selectedImportMatchesCurrentChoice.value
    && Boolean(buzzBeeConversionResult.value)
})

const hasActiveDisneyConversion = computed(() => {
  return selectedCustomer.value.id === 'disney'
    && selectedImportMatchesCurrentChoice.value
    && Boolean(disneyConversionResult.value)
})

const hasActiveDickyConversion = computed(() => {
  return selectedCustomer.value.id === 'dicky'
    && selectedImportMatchesCurrentChoice.value
    && Boolean(dickyConversionResult.value)
})

const activeDickieOffers = computed(() => {
  const query = detailSearchQuery.value.trim().toLowerCase()
  const products = hasActiveDickyConversion.value ? dickyConversionResult.value?.v2Data?.products ?? [] : []
  return products.flatMap(p => p.offers.map((offer, index) => ({
    id: `${p.identity}:${index}`, itemNo: p.mapping.item_number, name: p.mapping.item_name.zh,
    label: offer.label.zh, moq: offer.moq, prices: offer.prices,
  }))).filter(row => !query || `${row.itemNo} ${row.name} ${row.label} ${row.moq}`.toLowerCase().includes(query))
})

const hasActiveCaixingConversion = computed(() => {
  return selectedCustomer.value.id === 'caixing'
    && selectedImportMatchesCurrentChoice.value
    && caixingConversionResult.value?.productType === selectedCaixingProductType.value
})

const hasActiveThreeSixtyConversion = computed(() => {
  return selectedCustomer.value.id === 'three-sixty'
    && selectedImportMatchesCurrentChoice.value
    && Boolean(threeSixtyConversionResult.value)
})

const comparisonMetrics = computed(() => {
  const products = hasActiveDickyConversion.value ? dickyConversionResult.value?.v2Data?.products : undefined
  if (products) return [
    { label: '报价产品', value: String(products.length), detail: receivedQuoteNo.value || selectedImportFileName.value },
    { label: '报价方案', value: String(products.reduce((sum, p) => sum + p.offers.length, 0)), detail: '按 MOQ 和运输方式分别报价' },
    { label: '输出模板', value: '中英文', detail: 'Quotation / 总表' },
    { label: '已输出版本', value: String(activeExportedVersions.value.length), detail: activeExportedVersions.value[0]?.fileName ?? '暂无导出' },
  ]
  const totalInternal = activeWorkbookSheets.value.reduce((sum, sheet) => sum + sheet.totalInternalHkd, 0)
  const totalCustomer = activeWorkbookSheets.value.reduce((sum, sheet) => sum + sheet.totalCustomerHkd, 0)
  const delta = activeExportedVersions.value[0]?.deltaFromPreviousHkd ?? 0

  return [
    { label: '导入 Sheet', value: String(activeWorkbookSheets.value.length), detail: `${activeWorkbookDetailRows.value.length} 条明细` },
    { label: '内部价合计', value: formatHkd(totalInternal), detail: selectedImportFileName.value || '等待导入' },
    { label: selectedCustomerId.value === 'three-sixty-huaxing' ? '报客价合计（折合HKD）' : '报客价合计', value: formatHkd(totalCustomer), detail: delta === 0 ? '暂无版本差异' : `较上一版 ${formatSignedHkd(delta)}` },
    { label: '已输出版本', value: String(activeExportedVersions.value.length), detail: activeExportedVersions.value[0]?.fileName ?? '暂无导出' },
  ]
})

const canExportCustomerQuote = computed(() => {
  if (!canExportSelectedCustomer.value) {
    return false
  }

  if (selectedCustomer.value.id === 'edu') {
    return !isImportingInternalQuote.value && selectedImportMatchesCurrentChoice.value && !!eduQuote.value?.confirmed && !eduIssue(eduQuote.value)
  }
  if (selectedCustomer.value.id === 'buzzbee') {
    return hasActiveBuzzBeeConversion.value
  }

  if (selectedCustomer.value.id === 'disney') {
    return hasActiveDisneyConversion.value
  }

  if (selectedCustomer.value.id === 'dicky') {
    return hasActiveDickyConversion.value
  }

  if (selectedCustomer.value.id === 'caixing') {
    return hasActiveCaixingConversion.value
  }

  if (selectedCustomer.value.id === 'three-sixty-huaxing') {
    if (isImportingInternalQuote.value || !selectedImportMatchesCurrentChoice.value || !huaxing360Result.value) return false
    try { validateHuaxing360Export(huaxing360Result.value); return true } catch { return false }
  }
  if (selectedCustomer.value.id === 'three-sixty') {
    return hasActiveThreeSixtyConversion.value
  }
  if (selectedCustomer.value.id === 'yinhui') {
    if (isImportingInternalQuote.value || !selectedImportMatchesCurrentChoice.value || !yinhuiConversionResult.value || !yinhuiConfirmed.value) return false
    try { validateYinhuiExport(yinhuiConversionResult.value.quoteData, { reviewNoticesConfirmed: yinhuiConfirmed.value }); return true } catch { return false }
  }

  return visibleConversionRows.value.length > 0 && Boolean(selectedImportFileName.value)
})

const hasSelectedCustomerImport = computed(() => Boolean(selectedImportFileName.value))

const importOverviewMetrics = computed(() => [
  { label: '当前客户', value: selectedCustomer.value.name, detail: selectedCustomer.value.id === 'caixing' ? selectedCaixingProductTypeOption.value.label : '' },
  { label: '内部报价', value: selectedImportFileName.value ? (receivedQuoteNo.value ? '已接收' : '已导入') : (selectedCustomerId.value === 'three-sixty-huaxing' ? '待导入' : '待接收'), detail: selectedImportFileName.value || (selectedCustomerId.value === 'three-sixty-huaxing' ? '直接上传旧版内部成本明细' : '等待内部报价台输出') },
  {
    label: '操作权限',
    value: selectedCustomerOperationSummary.value.value,
    detail: canExportCustomerQuote.value
      ? '右上角可输出报客价'
      : selectedCustomerOperationSummary.value.detail,
  },
])

function getCompareStatus(differenceHkd: number): DetailCompareStatus {
  if (differenceHkd > 0.01) {
    return '上调'
  }

  if (differenceHkd < -0.01) {
    return '下调'
  }

  return '持平'
}

function createDetailRow(
  sheetId: string,
  sheetName: string,
  itemNo: string,
  description: string,
  internalPriceHkd: number,
  customerPriceHkd: number,
  previousCustomerPriceHkd: number,
): QuoteSheetDetailRow {
  const differenceHkd = Number((customerPriceHkd - previousCustomerPriceHkd).toFixed(2))

  return {
    id: `${sheetId}-${itemNo}`,
    sheetId,
    sheetName,
    itemNo,
    description,
    internalPriceHkd,
    customerPriceHkd,
    previousCustomerPriceHkd,
    differenceHkd,
    marginBand: `${(((customerPriceHkd - internalPriceHkd) / internalPriceHkd) * 100).toFixed(1)}%`,
    compareStatus: getCompareStatus(differenceHkd),
  }
}

function buildMarginBand(internalPriceHkd: number, customerPriceHkd: number) {
  if (!internalPriceHkd) {
    return '-'
  }

  return `${(((customerPriceHkd - internalPriceHkd) / internalPriceHkd) * 100).toFixed(1)}%`
}

function createMockWorkbookSheets(customer: CustomerOption, sourceFileName: string): ImportedWorkbookSheet[] {
  const customerPrefix = customer.id === 'disney' ? 'DSN' : 'BB'
  const sheetSpecs = [
    {
      id: `${customer.id}-injection`,
      name: '注塑件',
      rows: [
        createDetailRow(`${customer.id}-injection`, '注塑件', `${customerPrefix}-INJ-001`, '外壳主件', 12.86, 15.4, 14.8),
        createDetailRow(`${customer.id}-injection`, '注塑件', `${customerPrefix}-INJ-002`, '手柄饰件', 8.42, 10.2, 10.2),
        createDetailRow(`${customer.id}-injection`, '注塑件', `${customerPrefix}-INJ-003`, '透明配件', 6.7, 8.1, 8.4),
      ],
    },
    {
      id: `${customer.id}-spray`,
      name: '喷油加工',
      rows: [
        createDetailRow(`${customer.id}-spray`, '喷油加工', `${customerPrefix}-SPY-001`, '双色喷油', 3.15, 4.05, 3.86),
        createDetailRow(`${customer.id}-spray`, '喷油加工', `${customerPrefix}-SPY-002`, '移印 LOGO', 1.28, 1.65, 1.65),
      ],
    },
    {
      id: `${customer.id}-packing`,
      name: '包装配件',
      rows: [
        createDetailRow(`${customer.id}-packing`, '包装配件', `${customerPrefix}-PKG-001`, '彩盒与说明书', 2.4, 3.1, 2.92),
        createDetailRow(`${customer.id}-packing`, '包装配件', `${customerPrefix}-PKG-002`, '吸塑托盘', 1.82, 2.25, 2.3),
      ],
    },
  ]

  return sheetSpecs.map((sheet) => ({
    id: sheet.id,
    name: sheet.name,
    sourceFileName,
    rowCount: sheet.rows.length,
    totalInternalHkd: Number(sheet.rows.reduce((sum, row) => sum + row.internalPriceHkd, 0).toFixed(2)),
    totalCustomerHkd: Number(sheet.rows.reduce((sum, row) => sum + row.customerPriceHkd, 0).toFixed(2)),
    details: sheet.rows,
  }))
}

function formatHkd(value: number) {
  return new Intl.NumberFormat('zh-HK', {
    style: 'currency',
    currency: 'HKD',
    maximumFractionDigits: 2,
  }).format(value)
}

function formatSignedHkd(value: number) {
  if (value === 0) {
    return formatHkd(0)
  }

  return `${value > 0 ? '+' : ''}${formatHkd(value)}`
}

function formatFileSize(size: number) {
  if (size < 1024 * 1024) {
    return `${Math.max(1, Math.round(size / 1024))} KB`
  }

  return `${(size / 1024 / 1024).toFixed(1)} MB`
}

function readFileAsArrayBuffer(file: File) {
  return file.arrayBuffer()
}

function configuredCustomerId(customerName: string): P4ConfiguredCustomerId | null {
  if (activeFactoryId.value === 'huaxing' && isEduCustomer(customerName)) return 'edu'
  if (activeFactoryId.value === 'huaxing' && isYinhuiCustomer(customerName)) return 'yinhui'
  const normalized = customerName.trim().toLowerCase().replace(/[\s_-]+/g, '')
  if (activeFactoryId.value === 'huaxing' && ['dickie', 'dicky'].includes(normalized)) return 'dicky'
  const matched = visibleCustomers.value.find((customer) => customer.name.trim().toLowerCase().replace(/[\s_-]+/g, '') === normalized)
  return matched && ['buzzbee', 'disney', 'dicky', 'caixing', 'three-sixty'].includes(matched.id)
    ? matched.id as P4ConfiguredCustomerId
    : null
}

function handoffManifestText(handoff: CustomerPriceInternalQuoteArtifact, key: string) {
  const value = handoff.artifact_manifest[key]
  return typeof value === 'string' || typeof value === 'number' ? String(value) : ''
}

function handoffManifestNumber(handoff: CustomerPriceInternalQuoteArtifact, key: string) {
  const value = Number(handoff.artifact_manifest[key])
  return Number.isFinite(value) ? value : 0
}

async function prepareP4Artifact(handoff: CustomerPriceInternalQuoteArtifact, blob: Blob) {
  const requestedFactoryId = activeFactoryId.value
  const requestedFactoryGeneration = factoryGeneration
  if (!hasConfiguredCustomerMappings.value) {
    throw new Error('当前厂区尚未配置客户报客映射')
  }
  if (handoff.factory_id !== requestedFactoryId) {
    throw new Error('交接文件所属厂区与当前厂区不一致')
  }

  const customerId = configuredCustomerId(handoff.customer)
  if (!customerId) {
    throw new Error(`尚未配置“${handoff.customer}”的 P4 客户转换规则`)
  }
  const pricing = await customerPricingSettingsApi.snapshot(requestedFactoryId, customerId)
  const workbook = await blob.arrayBuffer()
  if (!isCurrentFactoryTask(requestedFactoryId, requestedFactoryGeneration)) {
    throw new Error('厂区已切换，请在当前厂区重新接收交接文件')
  }
  const conversion = prepareP4CustomerConversion(
    workbook,
    handoff.file_name,
    customerId,
    {
      ...(customerId === 'edu' ? { quoteDate: handoff.created_at.slice(0,10) } : {}),
      ...(customerId === 'caixing' ? { factoryAndWorkshop: handoff.factory_id } : {}),
      quoteNo: handoff.quote_no,
      versionLabel: handoff.version_label,
      customer: handoff.customer,
      quantity: handoffManifestNumber(handoff, 'qty'),
      productName: handoffManifestText(handoff, 'product_name'),
      formulaVersion: handoffManifestText(handoff, 'formula_version'),
      referenceSnapshotId: handoffManifestText(handoff, 'reference_snapshot_id'),
    },
    pricing,
  )
  preparedP4Conversions.set(handoff.id, {
    handoff,
    conversion,
    factoryId: requestedFactoryId,
    factoryGeneration: requestedFactoryGeneration,
  })
}

function commitP4Artifact(handoffId: string) {
  const prepared = preparedP4Conversions.get(handoffId)
  if (!prepared) return
  preparedP4Conversions.delete(handoffId)
  if (!isCurrentFactoryTask(prepared.factoryId, prepared.factoryGeneration)) return
  const { handoff, conversion } = prepared

  if (conversion.customerId === 'edu') {
    eduQuote.value = conversion.result
    importedWorkbookSheets.value = []
    importedFileSize.value = formatFileSize(handoff.size_bytes) + ' · EDU BOM / 总表'
  } else if (conversion.customerId === 'buzzbee') {
    const result = conversion.result
    const detailCount = result.sheets.reduce((sum, sheet) => sum + sheet.details.length, 0)
    buzzBeeConversionResult.value = result
    disneyConversionResult.value = null
    dickyConversionResult.value = null
    caixingConversionResult.value = null
    threeSixtyConversionResult.value = null

    huaxing360Result.value = null
    yinhuiConversionResult.value = null
    yinhuiConfirmed.value = false
    importedWorkbookSheets.value = result.sheets
    importedFileSize.value = `${formatFileSize(handoff.size_bytes)} · P4 直转 · ${result.sheets.length} Sheet / ${detailCount} 条`
  } else if (conversion.customerId === 'disney') {
    const result = conversion.result
    const detailCount = result.sheets.reduce((sum, sheet) => sum + sheet.details.length, 0)
    buzzBeeConversionResult.value = null
    disneyConversionResult.value = result
    dickyConversionResult.value = null
    caixingConversionResult.value = null
    threeSixtyConversionResult.value = null

    huaxing360Result.value = null
    yinhuiConversionResult.value = null
    yinhuiConfirmed.value = false
    importedWorkbookSheets.value = result.sheets
    importedFileSize.value = `${formatFileSize(handoff.size_bytes)} · P4 直转 · ${result.sheets.length} Sheet / ${detailCount} 条`
  } else if (conversion.customerId === 'dicky') {
    const result = conversion.result
    const detailCount = result.sheets.reduce((sum, sheet) => sum + sheet.details.length, 0)
    buzzBeeConversionResult.value = null
    disneyConversionResult.value = null
    dickyConversionResult.value = result
    caixingConversionResult.value = null
    threeSixtyConversionResult.value = null

    huaxing360Result.value = null
    yinhuiConversionResult.value = null
    yinhuiConfirmed.value = false
    importedWorkbookSheets.value = result.sheets
    importedFileSize.value = `${formatFileSize(handoff.size_bytes)} · P4 直转 · ${result.sheets.length} Sheet / ${detailCount} 条`
  } else if (conversion.customerId === 'caixing') {
    const result = conversion.result
    const detailCount = result.sheets.reduce((sum, sheet) => sum + sheet.details.length, 0)
    buzzBeeConversionResult.value = null
    disneyConversionResult.value = null
    dickyConversionResult.value = null
    caixingConversionResult.value = result
    threeSixtyConversionResult.value = null

    huaxing360Result.value = null
    yinhuiConversionResult.value = null
    yinhuiConfirmed.value = false
    selectedCaixingProductType.value = result.productType
    importedWorkbookSheets.value = result.sheets
    importedFileSize.value = `${formatFileSize(handoff.size_bytes)} · P4 直转 · ${result.sheets.length} Sheet / ${detailCount} 条`
  } else if (conversion.customerId === 'yinhui') {
    yinhuiConversionResult.value = conversion.result
    yinhuiConfirmed.value = false
    buzzBeeConversionResult.value = null
    disneyConversionResult.value = null
    dickyConversionResult.value = null
    caixingConversionResult.value = null
    threeSixtyConversionResult.value = null

    huaxing360Result.value = null
    importedWorkbookSheets.value = conversion.result.sheets
    importedFileSize.value = `${formatFileSize(handoff.size_bytes)} · 银辉 P4 临时映射 · 输出 6 Sheet`
  } else if (conversion.customerId === 'three-sixty') {
    const result = conversion.result
    const detailCount = result.sheets.reduce((sum, sheet) => sum + sheet.details.length, 0)
    buzzBeeConversionResult.value = null
    disneyConversionResult.value = null
    dickyConversionResult.value = null
    caixingConversionResult.value = null
    threeSixtyConversionResult.value = result
    yinhuiConversionResult.value = null
    yinhuiConfirmed.value = false
    importedWorkbookSheets.value = result.sheets
    importedFileSize.value = `${formatFileSize(handoff.size_bytes)} · P4 直转 · ${result.sheets.length} Sheet / ${detailCount} 条`
  }

  importedFileName.value = handoff.file_name
  receivedQuoteNo.value = handoff.quote_no
  receivedVersionLabel.value = handoff.version_label
  importedCustomerId.value = conversion.customerId
  importedCaixingProductType.value = conversion.customerId === 'caixing' ? conversion.result.productType : ''
  importedAt.value = '刚刚'
  importErrorMessage.value = ''
  selectedSheetId.value = 'all'
  selectedExportVersionId.value = ''
  const totalInternalHkd = Number(importedWorkbookSheets.value.reduce((sum, sheet) => sum + sheet.totalInternalHkd, 0).toFixed(3))
  const totalCustomerHkd = Number(importedWorkbookSheets.value.reduce((sum, sheet) => sum + sheet.totalCustomerHkd, 0).toFixed(3))
  if (hasConfiguredCustomerMappings.value) {
    conversionRows.value = conversionRows.value.map((row) => row.customerId !== conversion.customerId
      ? row
      : {
          ...row,
          internalPriceHkd: totalInternalHkd || row.internalPriceHkd,
          customerPriceHkd: totalCustomerHkd || row.customerPriceHkd,
          marginBand: totalInternalHkd && totalCustomerHkd ? buildMarginBand(totalInternalHkd, totalCustomerHkd) : row.marginBand,
          status: row.status === '已生成' ? '待复核' : '待转换',
          sourceFileName: handoff.file_name,
          updatedAt: '刚刚',
        })
  }
}

function resolvePublicAssetUrl(url: string) {
  if (/^(?:[a-z][a-z\d+\-.]*:)?\/\//i.test(url) || url.startsWith('blob:') || url.startsWith('data:')) {
    return url
  }

  const baseUrl = import.meta.env.BASE_URL || '/'
  const normalizedBase = baseUrl.endsWith('/') ? baseUrl : `${baseUrl}/`
  const normalizedPath = url.replace(/^\/+/, '')

  return `${normalizedBase}${normalizedPath}`
}

async function fetchTemplateBuffer(templateUrl: string, label: string) {
  const templateResponse = await fetch(resolvePublicAssetUrl(templateUrl), { cache: 'no-cache' })
  if (!templateResponse.ok) {
    throw new Error(`${label}模板读取失败（${templateResponse.status}）`)
  }

  const templateBuffer = await templateResponse.arrayBuffer()
  const signature = new Uint8Array(templateBuffer.slice(0, 4))
  const isXlsxZip = signature[0] === 0x50 && signature[1] === 0x4b
  if (!isXlsxZip) {
    throw new Error(`${label}模板路径返回的不是 Excel 文件`)
  }

  return templateBuffer
}

function uint8ArrayToArrayBuffer(bytes: Uint8Array) {
  const copy = new Uint8Array(bytes.byteLength)
  copy.set(bytes)
  return copy.buffer
}

function downloadGeneratedFile(content: Uint8Array | ArrayBuffer | string, fileName: string, type: string) {
  const blobPart = content instanceof Uint8Array ? uint8ArrayToArrayBuffer(content) : content
  const blob = new Blob([blobPart], { type })
  const url = window.URL.createObjectURL(blob)
  const anchor = document.createElement('a')

  anchor.href = url
  anchor.download = fileName
  anchor.style.display = 'none'
  document.body.appendChild(anchor)
  anchor.click()
  anchor.remove()
  window.setTimeout(() => window.URL.revokeObjectURL(url), 1000)
}

function compareStatusClass(status: DetailCompareStatus) {
  if (status === '上调') {
    return 'bg-amber-50 text-amber-700 ring-amber-200'
  }

  if (status === '下调') {
    return 'bg-blue-50 text-blue-700 ring-blue-200'
  }

  return 'bg-emerald-50 text-emerald-700 ring-emerald-200'
}

function canGenerateQuote(row: CustomerPriceConversionRow) {
  return canExportSelectedCustomer.value
    && row.customerId === selectedCustomer.value.id
    && row.status !== '已生成'
}

function generateCustomerQuote(rowId: string) {
  const row = conversionRows.value.find((item) => item.id === rowId)
  if (!row || !canGenerateQuote(row)) {
    return
  }

  row.status = '已生成'
  row.quoteNo = row.quoteNo === '待生成' ? `CQ-${row.id.replace('QTC-', '')}` : row.quoteNo
  row.updatedAt = '刚刚'
}

async function importInternalQuoteFile(file: File | undefined) {
  const customer = selectedCustomer.value
  if (!file || !customer || !canImportSelectedCustomer.value) {
    return
  }
  receivedQuoteNo.value = ''
  receivedVersionLabel.value = ''
  const requestId = ++importRequestSequence
  const requestedFactoryId = activeFactoryId.value
  const requestedFactoryGeneration = factoryGeneration
  const isCurrentImportRequest = () => (
    requestId === importRequestSequence
    && isCurrentFactoryTask(requestedFactoryId, requestedFactoryGeneration)
    && selectedCustomerId.value === customer.id
    && canImportSelectedCustomer.value
  )

  importErrorMessage.value = ''
  isImportingInternalQuote.value = true
  huaxing360Result.value = null
  if (customer.id === 'yinhui') yinhuiConfirmed.value = false

  try {
    const pricing = await customerPricingSettingsApi.snapshot(requestedFactoryId, customer.id)
    if (!isCurrentImportRequest()) return
    if (customer.id === 'edu') {
      if (!file.name.toLowerCase().endsWith('.xlsx')) throw new Error('EDU 需要 .xlsx 内部报价')
      const buffer = await readFileAsArrayBuffer(file)
      if (!isCurrentImportRequest()) return
      eduQuote.value = convertEduQuote(buffer, file.name, pricing)
      importedWorkbookSheets.value = []
      importedFileSize.value = formatFileSize(file.size) + ' · EDU BOM / 总表'
    } else if (customer.id === 'buzzbee') {
      if (!file.name.toLowerCase().endsWith('.xlsx')) {
        throw new Error('BuzzBee 当前先支持 .xlsx 内部报价，旧 .xls 请先另存为 .xlsx')
      }

      const buffer = await readFileAsArrayBuffer(file)
      if (!isCurrentImportRequest()) return
      const conversionResult = convertBuzzBeeInternalQuote(buffer, file.name, pricing)
      const detailCount = conversionResult.sheets.reduce((sum, sheet) => sum + sheet.details.length, 0)

      buzzBeeConversionResult.value = conversionResult
      disneyConversionResult.value = null
      dickyConversionResult.value = null
      caixingConversionResult.value = null
      threeSixtyConversionResult.value = null

      huaxing360Result.value = null
      yinhuiConversionResult.value = null
      yinhuiConfirmed.value = false
      importedWorkbookSheets.value = conversionResult.sheets
      importedFileSize.value = `${formatFileSize(file.size)} · ${conversionResult.sheets.length} Sheet / ${detailCount} 条`
    } else if (customer.id === 'disney') {
      if (!file.name.toLowerCase().endsWith('.xlsx')) {
        throw new Error('迪士尼当前先支持 .xlsx 内部报价，旧 .xls 请先另存为 .xlsx')
      }

      const buffer = await readFileAsArrayBuffer(file)
      if (!isCurrentImportRequest()) return
      const conversionResult = convertDisneyInternalQuote(buffer, file.name, pricing)
      const detailCount = conversionResult.sheets.reduce((sum, sheet) => sum + sheet.details.length, 0)

      buzzBeeConversionResult.value = null
      disneyConversionResult.value = conversionResult
      dickyConversionResult.value = null
      caixingConversionResult.value = null
      threeSixtyConversionResult.value = null

      huaxing360Result.value = null
      yinhuiConversionResult.value = null
      yinhuiConfirmed.value = false
      importedWorkbookSheets.value = conversionResult.sheets
      importedFileSize.value = `${formatFileSize(file.size)} · ${conversionResult.sheets.length} Sheet / ${detailCount} 条`
    } else if (customer.id === 'dicky') {
      if (!file.name.toLowerCase().endsWith('.xlsx')) {
        throw new Error('Dickie 当前先支持 .xlsx 内部报价，旧 .xls 请先另存为 .xlsx')
      }

      const buffer = await readFileAsArrayBuffer(file)
      if (!isCurrentImportRequest()) return
      const conversionResult = convertDickyInternalQuote(buffer, file.name, pricing)
      const detailCount = conversionResult.sheets.reduce((sum, sheet) => sum + sheet.details.length, 0)

      buzzBeeConversionResult.value = null
      disneyConversionResult.value = null
      dickyConversionResult.value = conversionResult
      caixingConversionResult.value = null
      threeSixtyConversionResult.value = null

      huaxing360Result.value = null
      yinhuiConversionResult.value = null
      yinhuiConfirmed.value = false
      importedWorkbookSheets.value = conversionResult.sheets
      importedFileSize.value = `${formatFileSize(file.size)} · ${conversionResult.sheets.length} Sheet / ${detailCount} 条`
    } else if (customer.id === 'caixing') {
      if (!file.name.toLowerCase().endsWith('.xlsx')) {
        throw new Error('彩星当前先支持 .xlsx 内部报价，旧 .xls 请先另存为 .xlsx')
      }

      const buffer = await readFileAsArrayBuffer(file)
      if (!isCurrentImportRequest()) return
      const conversionResult = convertCaixingInternalQuote(buffer, file.name, selectedCaixingProductType.value, pricing)
      const detailCount = conversionResult.sheets.reduce((sum, sheet) => sum + sheet.details.length, 0)

      buzzBeeConversionResult.value = null
      disneyConversionResult.value = null
      dickyConversionResult.value = null
      caixingConversionResult.value = conversionResult
      threeSixtyConversionResult.value = null

      huaxing360Result.value = null
      yinhuiConversionResult.value = null
      yinhuiConfirmed.value = false
      importedWorkbookSheets.value = conversionResult.sheets
      importedFileSize.value = `${formatFileSize(file.size)} · ${conversionResult.sheets.length} Sheet / ${detailCount} 条`
    } else if (customer.id === 'three-sixty-huaxing') {
      if (!file.name.toLowerCase().endsWith('.xlsx')) throw new Error('华兴360临时路线支持 .xlsx 旧版内部成本明细')
      const buffer = await readFileAsArrayBuffer(file)
      if (!isCurrentImportRequest()) return
      const result = convertHuaxing360InternalQuote(buffer, file.name, pricing)
      huaxing360Result.value = result
      importedWorkbookSheets.value = huaxing360PreviewSheets(result)
      importedFileSize.value = `${formatFileSize(file.size)} · 旧版内部明细 · ${result.plastic.length} 塑胶 / ${result.costs.length} 费用，待核对`
    } else if (customer.id === 'yinhui') {
      if (!/\.(xlsx|json)$/i.test(file.name)) throw new Error('银辉支持 .xlsx 原内部报价、P4 最终放行文件或已保存的 .json 内部核对草稿')
      const buffer = await readFileAsArrayBuffer(file)
      if (!isCurrentImportRequest()) return
      const draft = file.name.toLowerCase().endsWith('.json') ? loadYinhuiDraft(new TextDecoder().decode(buffer), pricing) : createYinhuiDraft(buffer, file.name, [], [], pricing)
      updateYinhuiDraft(draft)
      const result = draft.result
      yinhuiConfirmed.value = false
      buzzBeeConversionResult.value = null
      disneyConversionResult.value = null
      dickyConversionResult.value = null
      caixingConversionResult.value = null
      threeSixtyConversionResult.value = null

      huaxing360Result.value = null
      importedWorkbookSheets.value = result.sheets
      importedFileSize.value = `${formatFileSize(file.size)} · ${yinhuiDraftStatus(result)}`
    } else if (customer.id === 'three-sixty') {
      if (!file.name.toLowerCase().endsWith('.xlsx')) {
        throw new Error('360 当前支持 .xlsx P4 最终放行文件或原专用多 Sheet 工作簿，旧 .xls 请先另存为 .xlsx')
      }
      const buffer = await readFileAsArrayBuffer(file)
      if (!isCurrentImportRequest()) return
      const conversionResult = convertThreeSixtyInternalQuote(buffer, file.name, pricing)
      const detailCount = conversionResult.sheets.reduce((sum, sheet) => sum + sheet.details.length, 0)

      buzzBeeConversionResult.value = null
      disneyConversionResult.value = null
      dickyConversionResult.value = null
      caixingConversionResult.value = null
      threeSixtyConversionResult.value = conversionResult
      yinhuiConversionResult.value = null
      yinhuiConfirmed.value = false
      importedWorkbookSheets.value = conversionResult.sheets
      importedFileSize.value = `${formatFileSize(file.size)} · P4 上传直转 · ${conversionResult.sheets.length} Sheet / ${detailCount} 条`
    } else {
      buzzBeeConversionResult.value = null
      disneyConversionResult.value = null
      dickyConversionResult.value = null
      caixingConversionResult.value = null
      threeSixtyConversionResult.value = null

      huaxing360Result.value = null
      yinhuiConversionResult.value = null
      yinhuiConfirmed.value = false
      importedWorkbookSheets.value = createMockWorkbookSheets(customer, file.name)
      importedFileSize.value = formatFileSize(file.size)
    }

    if (!isCurrentImportRequest()) return

    importedFileName.value = file.name
    importedCustomerId.value = customer.id
    importedCaixingProductType.value = customer.id === 'caixing' ? selectedCaixingProductType.value : ''
    importedAt.value = '刚刚'
    selectedSheetId.value = 'all'
    selectedExportVersionId.value = ''

    const totalInternalHkd = Number(importedWorkbookSheets.value.reduce((sum, sheet) => sum + sheet.totalInternalHkd, 0).toFixed(3))
    const totalCustomerHkd = Number(importedWorkbookSheets.value.reduce((sum, sheet) => sum + sheet.totalCustomerHkd, 0).toFixed(3))

    if (hasConfiguredCustomerMappings.value) {
      conversionRows.value = conversionRows.value.map((row) => {
        if (row.customerId !== customer.id) {
          return row
        }

        return {
          ...row,
          internalPriceHkd: totalInternalHkd || row.internalPriceHkd,
          customerPriceHkd: totalCustomerHkd || row.customerPriceHkd,
          marginBand: totalInternalHkd && totalCustomerHkd ? buildMarginBand(totalInternalHkd, totalCustomerHkd) : row.marginBand,
          status: row.status === '已生成' ? '待复核' : '待转换',
          quoteNo: row.quoteNo === '待生成' ? '待生成' : row.quoteNo,
          sourceFileName: file.name,
          updatedAt: '刚刚',
        }
      })
    }
  } catch (error) {
    if (!isCurrentImportRequest()) return
    importedFileName.value = ''
    importedFileSize.value = ''
    importedCustomerId.value = ''
    importedCaixingProductType.value = ''
    importedAt.value = ''
    importedWorkbookSheets.value = []
    buzzBeeConversionResult.value = null
    disneyConversionResult.value = null
    dickyConversionResult.value = null
    caixingConversionResult.value = null
    threeSixtyConversionResult.value = null

    huaxing360Result.value = null
    yinhuiConversionResult.value = null
    yinhuiConfirmed.value = false
    importErrorMessage.value = error instanceof Error ? `导入失败：${error.message}` : '导入失败：内部报价解析失败'
  } finally {
    if (isCurrentImportRequest()) {
      isImportingInternalQuote.value = false
    }
  }
}

async function handleInternalQuoteImport(event: Event) {
  const input = event.target as HTMLInputElement
  await importInternalQuoteFile(input.files?.[0])

  input.value = ''
}

function handleInternalQuoteDragEnter() {
  if (!canImportSelectedCustomer.value) {
    return
  }

  importDragDepth += 1
  isImportDragActive.value = true
}

function handleInternalQuoteDragOver(event: DragEvent) {
  if (!canImportSelectedCustomer.value) {
    if (event.dataTransfer) {
      event.dataTransfer.dropEffect = 'none'
    }
    return
  }

  if (event.dataTransfer) {
    event.dataTransfer.dropEffect = 'copy'
  }
  isImportDragActive.value = true
}

function handleInternalQuoteDragLeave() {
  importDragDepth = Math.max(0, importDragDepth - 1)
  if (importDragDepth === 0) {
    isImportDragActive.value = false
  }
}

async function handleInternalQuoteDrop(event: DragEvent) {
  importDragDepth = 0
  isImportDragActive.value = false
  if (!canImportSelectedCustomer.value) {
    return
  }

  await importInternalQuoteFile(event.dataTransfer?.files?.[0])
}

function escapeExcelCell(value: string | number) {
  return String(value)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
}

function sourceVersionFileName(fileName: string) {
  if (!receivedQuoteNo.value || !receivedVersionLabel.value) return fileName
  const identity = `${receivedQuoteNo.value}_${receivedVersionLabel.value}`.replace(/[<>:"/\\|?*\x00-\x1f]/g, '_')
  return fileName.replace(/(\.xlsx?)$/i, `_${identity}$1`)
}

async function exportCustomerQuoteExcel(eduPackage = false) {
  if (!selectedCustomer.value || !canExportSelectedCustomer.value || !canExportCustomerQuote.value || isExportingCustomerQuote.value) {
    return
  }
  const exportCustomerId = selectedCustomerId.value
  const requestId = ++exportRequestSequence
  const requestedFactoryId = activeFactoryId.value
  const requestedFactoryGeneration = factoryGeneration
  const isCurrentExportRequest = () => (
    requestId === exportRequestSequence
    && selectedCustomerId.value === exportCustomerId
    && canExportSelectedCustomer.value
    && isCurrentFactoryTask(requestedFactoryId, requestedFactoryGeneration)
  )

  exportErrorMessage.value = ''
  isExportingCustomerQuote.value = true

  try {
    const conversionResult = ({ edu: eduQuote.value, buzzbee: buzzBeeConversionResult.value, disney: disneyConversionResult.value, dicky: dickyConversionResult.value, caixing: caixingConversionResult.value, 'three-sixty': threeSixtyConversionResult.value, 'three-sixty-huaxing': huaxing360Result.value, yinhui: yinhuiConversionResult.value } as const)[exportCustomerId as 'edu' | 'buzzbee' | 'disney' | 'dicky' | 'caixing' | 'three-sixty' | 'three-sixty-huaxing' | 'yinhui']
    const pricing = conversionResult?.pricing
    if (!pricing?.snapshot_id) throw new Error('请重新接收或导入报价，以记录本次使用的客户参数版本')
    const detailRows = activeWorkbookDetailRows.value
    const date = new Date().toISOString().slice(0, 10).replace(/-/g, '')
    const versionNumber = activeExportedVersions.value.length + 1
    let fileName = `${selectedCustomer.value.name}-报客价-V${versionNumber}-${date}.xls`

    if (selectedCustomer.value.id === 'edu' && eduQuote.value) {
      const quote = eduQuote.value
      const template = await fetchTemplateBuffer('/templates/edu-' + (quote.supplied ? 'supplied' : 'standard') + '-quote.bin', 'EDU 报客')
      if (!isCurrentExportRequest() || quote !== eduQuote.value || !canExportCustomerQuote.value) return
      let workbook: Uint8Array = createEduWorkbook(quote, template, eduPackage)
      if (eduPackage) {
        if (!quote.internalFile) throw new Error('请重新导入内部报价')
        const form = new FormData()
        form.append('internal', new Blob([quote.internalFile]), 'internal.xlsx')
        form.append('customer', new Blob([new Uint8Array(workbook).buffer]), 'edu.xlsx')
        const response = await http.post<ArrayBuffer>('/pricing/edu/internal-package', form, { responseType: 'arraybuffer', timeout: 120000, headers: { 'Content-Type': 'multipart/form-data' } })
        if (!isCurrentExportRequest() || quote !== eduQuote.value || !canExportCustomerQuote.value) return
        workbook = new Uint8Array(response.data)
      }
      fileName = sourceVersionFileName(((eduPackage ? 'EDU-内部报价及附件-' : 'EDU-') + quote.fields.item + '-' + quote.date).replace(/[<>:"/\\|?*]/g, '_') + '.xlsx')
      downloadGeneratedFile(stampPricingReference(workbook, pricing), fileName, XLSX_MIME_TYPE)
      // The internal copy includes costing and source attachments. Only customer exports create a customer version.
      if (eduPackage) return
    } else if (selectedCustomer.value.id === 'buzzbee' && buzzBeeConversionResult.value) {
      const template = await fetchTemplateBuffer(buzzBeeTemplateUrl(buzzBeeConversionResult.value.sheets[0]?.quoteData.templateProfile), 'BuzzBee 原版报客')
      if (!isCurrentExportRequest()) return
      const workbook = createBuzzBeeTemplateWorkbook(buzzBeeConversionResult.value, template)
      fileName = sourceVersionFileName(buildBuzzBeeCustomerQuoteFileName(buzzBeeConversionResult.value))
      downloadGeneratedFile(stampPricingReference(workbook, pricing), fileName, XLSX_MIME_TYPE)
    } else if (selectedCustomer.value.id === 'disney' && disneyConversionResult.value) {
      const templateBuffer = await fetchTemplateBuffer(DISNEY_CUSTOMER_QUOTE_TEMPLATE_URL, '迪士尼报客')
      if (!isCurrentExportRequest()) return
      const workbook = createDisneyCustomerQuoteWorkbook(disneyConversionResult.value, templateBuffer)
      fileName = sourceVersionFileName(buildDisneyCustomerQuoteFileName(disneyConversionResult.value))
      downloadGeneratedFile(stampPricingReference(workbook, pricing), fileName, XLSX_MIME_TYPE)
    } else if (selectedCustomer.value.id === 'dicky' && dickyConversionResult.value) {
      const templateBuffer = dickyConversionResult.value.v2Data ? undefined : await fetchTemplateBuffer(DICKY_CUSTOMER_QUOTE_TEMPLATE_URL, 'Dickie 报客')
      if (!isCurrentExportRequest()) return
      const workbook = createDickyCustomerQuoteWorkbook(dickyConversionResult.value, templateBuffer)
      fileName = sourceVersionFileName(buildDickyCustomerQuoteFileName(dickyConversionResult.value))
      downloadGeneratedFile(stampPricingReference(workbook, pricing), fileName, XLSX_MIME_TYPE)
    } else if (selectedCustomer.value.id === 'caixing' && caixingConversionResult.value) {
      const productType = caixingConversionResult.value.productType
      const templateUrl = productType === 'plush'
        ? CAIXING_PLUSH_CUSTOMER_QUOTE_TEMPLATE_URL
        : CAIXING_PLASTIC_CUSTOMER_QUOTE_TEMPLATE_URL
      const templateLabel = productType === 'plush' ? '彩星毛绒报客' : '彩星塑胶报客'
      const templateBuffer = await fetchTemplateBuffer(templateUrl, templateLabel)
      if (!isCurrentExportRequest()) return
      const workbook = createCaixingCustomerQuoteWorkbook(caixingConversionResult.value, templateBuffer)
      fileName = sourceVersionFileName(buildCaixingCustomerQuoteFileName(caixingConversionResult.value))
      downloadGeneratedFile(stampPricingReference(workbook, pricing), fileName, XLSX_MIME_TYPE)
    } else if (selectedCustomer.value.id === 'yinhui' && yinhuiConversionResult.value) {
      const conversion = yinhuiConversionResult.value
      const templateBuffer = await fetchTemplateBuffer(yinhuiTemplateUrl(conversion.quoteData.templateId), '银辉报客')
      if (!isCurrentExportRequest() || isImportingInternalQuote.value || selectedCustomer.value.id !== 'yinhui' || conversion !== yinhuiConversionResult.value || !yinhuiConfirmed.value) return
      const workbook = createYinhuiCustomerQuoteWorkbook(conversion, templateBuffer, { missingMaterialPricesConfirmed: yinhuiConfirmed.value, reviewNoticesConfirmed: yinhuiConfirmed.value })
      fileName = sourceVersionFileName(buildYinhuiCustomerQuoteFileName(conversion))
      downloadGeneratedFile(stampPricingReference(workbook, pricing), fileName, XLSX_MIME_TYPE)
    } else if (selectedCustomer.value.id === 'three-sixty-huaxing' && huaxing360Result.value) {
      const workbook = createHuaxing360Workbook(huaxing360Result.value)
      const product = huaxing360Result.value.review.productName.replace(/[\\/:*?"<>|]/g, '-')
      fileName = `360-华兴-${product}-${huaxing360Result.value.review.quoteDate}-V${versionNumber}.xlsx`
      downloadGeneratedFile(workbook, fileName, XLSX_MIME_TYPE)
    } else if (selectedCustomer.value.id === 'three-sixty' && threeSixtyConversionResult.value) {
      const templateBuffer = await fetchTemplateBuffer(THREE_SIXTY_CUSTOMER_QUOTE_TEMPLATE_URL, '360 报客')
      if (!isCurrentExportRequest()) return
      const workbook = createThreeSixtyCustomerQuoteWorkbook(threeSixtyConversionResult.value, templateBuffer)
      fileName = sourceVersionFileName(buildThreeSixtyCustomerQuoteFileName(threeSixtyConversionResult.value))
      downloadGeneratedFile(stampPricingReference(workbook, pricing), fileName, XLSX_MIME_TYPE)
    } else {
      const tableRows = detailRows.length > 0
        ? detailRows.map((row) => `
          <tr>
            <td>${escapeExcelCell(row.sheetName)}</td>
            <td>${escapeExcelCell(row.itemNo)}</td>
            <td>${escapeExcelCell(row.description)}</td>
            <td>${escapeExcelCell(row.internalPriceHkd)}</td>
            <td>${escapeExcelCell(row.customerPriceHkd)}</td>
            <td>${escapeExcelCell(row.previousCustomerPriceHkd)}</td>
            <td>${escapeExcelCell(formatSignedHkd(row.differenceHkd))}</td>
            <td>${escapeExcelCell(row.marginBand)}</td>
          </tr>
        `).join('')
        : visibleConversionRows.value.map((row) => `
          <tr>
            <td>${escapeExcelCell(row.sourceFileName)}</td>
            <td>${escapeExcelCell(row.id)}</td>
            <td>${escapeExcelCell(row.customer)}</td>
            <td>${escapeExcelCell(row.internalPriceHkd)}</td>
            <td>${escapeExcelCell(row.customerPriceHkd)}</td>
            <td>${escapeExcelCell(row.customerPriceHkd)}</td>
            <td>${escapeExcelCell(formatHkd(0))}</td>
            <td>${escapeExcelCell(row.marginBand)}</td>
          </tr>
        `).join('')

      const workbookHtml = `
        <html>
          <head>
            <meta charset="UTF-8">
            <style>
              table { border-collapse: collapse; }
              th, td { border: 1px solid #94a3b8; padding: 6px 10px; }
              th { background: #e2e8f0; }
            </style>
          </head>
          <body>
            <table>
              <thead>
                <tr>
                  <th>Sheet</th>
                  <th>项目编号</th>
                  <th>项目名称</th>
                  <th>内部价 HKD</th>
                  <th>报客价 HKD</th>
                  <th>上一版报客价 HKD</th>
                  <th>差异</th>
                  <th>利润带</th>
                </tr>
              </thead>
              <tbody>${tableRows}</tbody>
            </table>
          </body>
        </html>
      `

      downloadGeneratedFile(workbookHtml, fileName, EXCEL_HTML_MIME_TYPE)
    }

    if (!isCurrentExportRequest()) return

    visibleConversionRows.value.forEach((row) => {
      if (row.status !== '已生成') {
        generateCustomerQuote(row.id)
      }
    })

    const totalCustomerHkd = detailRows.length > 0
      ? Number(detailRows.reduce((sum, row) => sum + row.customerPriceHkd, 0).toFixed(2))
      : Number(visibleConversionRows.value.reduce((sum, row) => sum + row.customerPriceHkd, 0).toFixed(2))
    const previousVersion = activeExportedVersions.value[0]
    const exportedVersion: ExportedQuoteVersion = {
      ...(exportCustomerId === 'edu' && eduQuote.value ? { eduPrices: [...eduQuote.value.prices] } : {}),
      pricingSnapshotId: pricing.snapshot_id,
      id: `EXP-${selectedCustomer.value.id}-${Date.now()}`,
      fileName,
      customerId: selectedCustomer.value.id,
      customerName: selectedCustomer.value.name,
      productType: selectedCustomer.value.id === 'caixing' ? selectedCaixingProductType.value : undefined,
      createdAt: '刚刚',
      sheetCount: exportCustomerId === 'edu' ? 2 : activeWorkbookSheets.value.length,
      detailCount: exportCustomerId === 'edu' ? eduQuote.value!.prices.length : detailRows.length || visibleConversionRows.value.length,
      totalCustomerHkd,
      deltaFromPreviousHkd: previousVersion
        ? Number((totalCustomerHkd - previousVersion.totalCustomerHkd).toFixed(2))
        : 0,
    }

    exportedQuoteVersions.value = [exportedVersion, ...exportedQuoteVersions.value]
    selectedExportVersionId.value = exportedVersion.id
  } catch (error) {
    if (!isCurrentExportRequest()) return
    exportErrorMessage.value = error instanceof Error ? `导出失败：${error.message}` : '导出失败：报客价 Excel 生成失败'
  } finally {
    if (isCurrentExportRequest()) isExportingCustomerQuote.value = false
  }
}
</script>

<template>
  <div class="space-y-5">
    <CustomerPricingSettingsPanel
      v-if="settingsCustomer"
      :factory-id="activeFactoryId"
      :customer-id="settingsCustomer.id"
      :customer-name="settingsCustomer.name"
      :customers="artifactCustomerOptions"
      @update:customer-id="settingsCustomerId = $event"
    />
    <CustomerPriceArtifactPanel
      :customers="artifactCustomerOptions.filter(customer => customer.id !== 'three-sixty-huaxing')"
      :selected-customer-id="selectedCustomerId === 'three-sixty-huaxing' ? '' : selectedCustomerId"
      :prepare-artifact="prepareP4Artifact"
      @select-customer="selectedCustomerId = $event"
      @artifact-consumed="commitP4Artifact"
    />

    <SectionPanel
      title="客户报价输出"
      :subtitle="selectedCustomerId === 'three-sixty-huaxing' ? '华兴360临时路线：在下方直接导入旧版内部成本明细，补齐并核对后输出 Breakdown 客表。' : '在上方交接池接收内部报价台已输出的报价，核对后直接输出客户文件。'"
    >
      <template #action>
        <div class="flex flex-wrap items-center justify-end gap-2">
          <button
            v-for="customer in visibleCustomers"
            :key="customer.id"
            type="button"
            :data-testid="`customer-tab-${customer.id}`"
            :aria-pressed="selectedCustomerId === customer.id"
            class="inline-flex h-9 items-center gap-2 rounded-lg border px-3 text-xs font-semibold transition-colors"
            :class="selectedCustomerId === customer.id
              ? 'border-teal-300 bg-teal-50 text-teal-800 shadow-[0_8px_20px_rgba(13,148,136,0.10)]'
              : 'border-slate-200 bg-white text-slate-600 hover:border-teal-200 hover:text-slate-950'"
            @click="selectedCustomerId = customer.id"
          >
            <Users class="size-4" aria-hidden="true" />
            {{ customer.name }}
          </button>

          <button
            v-if="canExportCustomerQuote && selectedCustomerId === 'dicky' && dickyConversionResult?.v2Data?.products.length === 1"
            type="button"
            class="inline-flex h-9 items-center rounded-lg border border-teal-300 px-3 text-xs font-semibold text-teal-800"
            :disabled="isImportingInternalQuote || isExportingCustomerQuote"
            @click="addDickieToBatch"
          >加入 Dickie 合并清单</button>
          <button v-if="canExportCustomerQuote && selectedCustomerId === 'edu'" type="button"
            class="inline-flex h-9 items-center gap-2 rounded-lg border border-teal-300 px-3 text-xs font-semibold text-teal-800"
            :disabled="!canExportSelectedCustomer || isExportingCustomerQuote" @click="exportCustomerQuoteExcel(true)">
            <Download class="size-4" />输出总表、内部报价及附件
          </button>
          <button
            v-if="canExportCustomerQuote"
            type="button"
            class="inline-flex h-9 items-center gap-2 rounded-lg bg-slate-950 px-3 text-xs font-semibold text-white shadow-[0_10px_26px_rgba(15,23,42,0.16)] transition-colors hover:bg-slate-800 disabled:cursor-not-allowed disabled:bg-slate-400"
            :disabled="isExportingCustomerQuote"
            @click="exportCustomerQuoteExcel()"
          >
            <Download class="size-4" aria-hidden="true" />
            {{ isExportingCustomerQuote ? '正在输出...' : '输出报客价 Excel' }}
          </button>
        </div>
      </template>
      <div v-if="selectedCustomerId === 'dicky' && dickieBatch.length" class="mb-4 rounded-lg border border-teal-200 bg-teal-50 p-4 text-sm">
        <p class="font-semibold text-teal-900">Dickie 合并清单 · {{ dickieBatch.length }} 个产品</p>
        <p class="mt-1 text-xs text-slate-600">逐个接收已输出报价后加入清单。公司、客户、联系人、日期、版本及报价类型一致时，可合并输出中英文两页。</p>
        <ul class="my-3 space-y-2"><li v-for="(item, index) in dickieBatch" :key="item.v2Data!.products[0]!.identity" class="flex items-center justify-between gap-3"><span>{{ item.v2Data!.products[0]!.mapping.item_number }} · {{ item.v2Data!.products[0]!.mapping.item_name.zh }}</span><button type="button" class="text-xs underline" :disabled="isExportingCustomerQuote" @click="removeDickieFromBatch(index)">移除</button></li></ul>
        <button type="button" class="rounded-lg bg-teal-800 px-3 py-2 text-xs font-semibold text-white disabled:opacity-50" :disabled="!canExportSelectedCustomer || isImportingInternalQuote || isExportingCustomerQuote" @click="previewDickieBatch">预览合并报价</button>
        <button type="button" class="ml-3 text-xs underline" :disabled="isExportingCustomerQuote" @click="clearDickieBatch">清空清单</button>
      </div>

      <div
        v-if="selectedCustomer.id === 'caixing'"
        class="mb-4 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between"
      >
        <div>
          <p class="text-xs font-semibold uppercase tracking-wide text-teal-700">彩星产品类型</p>
          <p class="mt-1 text-sm text-slate-600">{{ selectedCaixingProductTypeOption.detail }}</p>
        </div>
        <div class="inline-flex w-full rounded-lg border border-teal-200 bg-white p-1 sm:w-auto">
          <button
            v-for="option in caixingProductTypeOptions"
            :key="option.id"
            type="button"
            class="h-9 flex-1 rounded-md px-4 text-sm font-semibold transition-colors sm:w-24"
            :class="selectedCaixingProductType === option.id
              ? 'bg-teal-600 text-white shadow-[0_8px_18px_rgba(13,148,136,0.18)]'
              : 'text-slate-600 hover:bg-slate-50 hover:text-slate-950'"
            @click="selectedCaixingProductType = option.id"
          >
            {{ option.label }}
          </button>
        </div>
      </div>

      <div v-if="hasActiveCaixingConversion && caixingConversionResult?.warnings?.length" class="mb-4 rounded-lg border border-amber-300 bg-amber-50 px-4 py-3 text-sm text-amber-950" role="status">
        <p class="font-semibold">彩星来源资料待核对</p>
        <p v-for="(warning, index) in caixingConversionResult.warnings" :key="index" class="mt-1">{{ warning }}</p>
      </div>
      <YinhuiDraftReview v-if="selectedCustomer.id === 'yinhui' && selectedImportMatchesCurrentChoice && yinhuiDraft" :draft="yinhuiDraft" :disabled="!canExportSelectedCustomer || isExportingCustomerQuote || isImportingInternalQuote" @update:draft="updateYinhuiDraft" @invalidate="yinhuiConfirmed = false" @save="downloadYinhuiDraft" />
      <YinhuiQuoteReview v-if="selectedCustomer.id === 'yinhui' && selectedImportMatchesCurrentChoice && yinhuiConversionResult" v-model:confirmed="yinhuiConfirmed" :result="yinhuiConversionResult" :factory-id="activeFactoryId" :disabled="!canExportSelectedCustomer || isExportingCustomerQuote || isImportingInternalQuote" />

      <div class="grid items-start gap-4 xl:grid-cols-[minmax(0,1fr)_360px]">
        <div>
        <div v-if="selectedCustomerId === 'dicky'" data-testid="dickie-direct-handoff" class="mb-3 rounded-lg border border-teal-200 bg-teal-50 px-5 py-4">
          <p class="font-semibold text-teal-900">{{ receivedQuoteNo && hasSelectedCustomerImport ? `已接收内部报价：${receivedQuoteNo} · ${receivedVersionLabel}` : '从内部报价台接收 Dickie 报价' }}</p>
          <p class="mt-2 text-sm text-slate-600">内部报价台保存并输出 → 上方交接池接收并转换 → 输出 Quotation / 总表。</p>
        </div>
        <component :is="selectedCustomerId === 'dicky' ? 'details' : 'div'">
        <summary v-if="selectedCustomerId === 'dicky'" class="mb-3 cursor-pointer text-xs text-slate-500">历史 Excel 兼容入口</summary>
        <label
          class="flex min-h-[118px] flex-col items-center justify-center rounded-lg border px-6 py-5 text-center transition-colors"
          :class="!canImportSelectedCustomer
            ? 'cursor-not-allowed border-dashed border-slate-300 bg-slate-50 text-slate-500'
            : hasSelectedCustomerImport
              ? 'cursor-pointer border-emerald-800 bg-emerald-900 text-white shadow-[0_16px_32px_rgba(6,78,59,0.22)] hover:bg-emerald-800'
              : isImportDragActive
                ? 'cursor-pointer border-dashed border-teal-500 bg-teal-50 shadow-[0_16px_34px_rgba(13,148,136,0.16)]'
                : 'cursor-pointer border-dashed border-teal-300 bg-[linear-gradient(135deg,#ffffff,#f0fdfa)] shadow-[0_12px_26px_rgba(13,148,136,0.07)] hover:border-teal-500'"
          :aria-disabled="!canImportSelectedCustomer || isImportingInternalQuote"
          @dragenter.prevent="handleInternalQuoteDragEnter"
          @dragover.prevent="handleInternalQuoteDragOver"
          @dragleave.prevent="handleInternalQuoteDragLeave"
          @drop.prevent="handleInternalQuoteDrop"
        >
          <span
            class="flex size-11 items-center justify-center rounded-xl shadow-[0_8px_18px_rgba(13,148,136,0.12)] ring-1 transition-colors"
            :class="!canImportSelectedCustomer
              ? 'bg-white text-slate-500 ring-slate-200'
              : hasSelectedCustomerImport
                ? 'bg-white/15 text-white ring-white/20'
                : isImportDragActive
                  ? 'bg-teal-600 text-white ring-teal-200'
                  : 'bg-white text-teal-700 ring-teal-100'"
          >
            <Eye v-if="!canImportSelectedCustomer" class="size-5" aria-hidden="true" />
            <CheckCircle2 v-else-if="hasSelectedCustomerImport" class="size-5" aria-hidden="true" />
            <UploadCloud v-else class="size-5" aria-hidden="true" />
          </span>
          <span
            class="mt-3 text-base font-semibold"
            :class="canImportSelectedCustomer && hasSelectedCustomerImport ? 'text-white' : 'text-slate-950'"
          >
            {{ !canImportSelectedCustomer ? '当前账号不可导入' : isImportingInternalQuote ? '正在读取并转换…' : hasSelectedCustomerImport ? '已导入内部报价' : isImportDragActive ? '松开导入内部报价' : '导入内部报价 Excel' }}
          </span>
          <span
            class="mt-1 text-sm leading-6"
            :class="canImportSelectedCustomer && hasSelectedCustomerImport ? 'text-emerald-50' : 'text-slate-500'"
          >
            {{ !canImportSelectedCustomer
              ? '当前账号没有导入内部报价权限。'
              : hasSelectedCustomerImport
              ? `${selectedCustomer.name}：${selectedImportFileName}，点击可替换文件。`
              : isImportDragActive
                ? `当前客户：${selectedCustomer.name}。文件会导入到此客户名下。`
                : `当前客户：${selectedCustomer.name}。导入后会锁定客户并生成下方明细对比。`
            }}
          </span>
          <span
            class="mt-2 rounded-full px-3 py-1 text-xs font-medium ring-1"
            :class="!canImportSelectedCustomer
              ? 'bg-white text-slate-500 ring-slate-200'
              : hasSelectedCustomerImport
                ? 'bg-white/15 text-white ring-white/20'
                : isImportDragActive
                  ? 'bg-white text-teal-700 ring-teal-200'
                  : 'bg-white text-slate-500 ring-slate-200'"
          >
            {{ !canImportSelectedCustomer ? '权限限制：不可导入或替换' : isImportingInternalQuote ? '请稍候，正在识别并转换数据' : hasSelectedCustomerImport ? ((selectedCustomer.id === 'edu' && !eduQuote?.confirmed) || (selectedCustomer.id === 'yinhui' && !yinhuiConfirmed) || (selectedCustomer.id === 'three-sixty-huaxing' && !huaxing360Result?.review.confirmed) ? '已导入，待下方核对' : '已就绪，可输出报客价') : isImportDragActive ? '松开鼠标导入 Excel' : selectedCustomer?.id === 'edu' ? '支持 .xlsx 线上受控报价及有明细旧表' : selectedCustomer?.id === 'yinhui' ? '支持 .xlsx 原内部报价 / P4 · 银辉独立映射' : selectedCustomer?.id === 'three-sixty-huaxing' ? '支持 .xlsx 旧版内部成本明细 · 华兴360临时路线' : selectedCustomer?.id === 'three-sixty' ? '支持 .xlsx P4 / 原内部多 Sheet（无需 Breakdown）' : '支持 .xls / .xlsx' }}
          </span>
            <input
              data-testid="quote-import-input"
              class="sr-only"
              type="file"
              :accept="selectedCustomer.id === 'edu' ? '.xlsx' : selectedCustomer.id === 'yinhui' ? '.xlsx,.json' : '.xls,.xlsx,application/vnd.ms-excel,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'"
              :disabled="!canImportSelectedCustomer || isImportingInternalQuote"
              @change="handleInternalQuoteImport"
            >
        </label>
        </component>
        </div>

        <aside class="grid gap-2 sm:grid-cols-2 xl:grid-cols-2">
          <article class="rounded-lg border border-slate-200 bg-slate-50 px-4 py-3">
            <p class="text-xs font-semibold uppercase tracking-wide text-slate-500">报价来源</p>
            <p class="mt-2 truncate text-sm font-semibold text-slate-950">
              {{ selectedImportFileName || (selectedCustomerId === 'three-sixty-huaxing' ? '等待直接导入旧版内部明细' : '等待接收内部报价') }}
            </p>
            <p class="mt-1 break-words text-xs leading-5 text-slate-500">{{ selectedImportFileDetail }}</p>
          </article>

          <article
            v-for="metric in importOverviewMetrics"
            :key="metric.label"
            class="rounded-lg border border-slate-200 bg-white px-4 py-3"
          >
            <p class="text-xs font-medium text-slate-500">{{ metric.label }}</p>
            <p class="mt-2 text-lg font-semibold text-slate-950">{{ metric.value }}</p>
            <p v-if="metric.detail" class="mt-1 truncate text-xs text-slate-500">{{ metric.detail }}</p>
          </article>
        </aside>

        <p
          v-if="importErrorMessage"
          data-testid="quote-import-error"
          class="rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm font-medium text-red-700 xl:col-span-2"
        >
          {{ importErrorMessage }}
        </p>

        <p
          v-if="exportErrorMessage"
          class="rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm font-medium text-red-700 xl:col-span-2"
        >
          {{ exportErrorMessage }}
        </p>
      </div>
    </SectionPanel>

    <EduQuoteReview v-if="selectedCustomer.id === 'edu' && selectedImportMatchesCurrentChoice && eduQuote"
      :quote="eduQuote" :disabled="isImportingInternalQuote || isExportingCustomerQuote || !canImportSelectedCustomer" />
    <SectionPanel v-if="selectedCustomer.id === 'edu' && activeExportedVersions.length" title="EDU 输出记录" subtitle="本次打开转换台后已生成的客户文件。">
      <ul class="space-y-2 text-sm"><li v-for="version in activeExportedVersions" :key="version.id" class="flex flex-wrap gap-x-4">
        <span>{{ version.fileName }}</span><span v-for="(price,i) in version.eduPrices" :key="i">{{ ['3K','5K','10K'][i] }} · HK$ {{ price.toFixed(2) }}</span>
      </li></ul>
    </SectionPanel>
    <HuaxingThreeSixtyReview
      v-if="selectedCustomer.id === 'three-sixty-huaxing' && selectedImportMatchesCurrentChoice && huaxing360Result"
      :result="huaxing360Result" :disabled="isImportingInternalQuote || isExportingCustomerQuote || !canImportSelectedCustomer"
      @changed="refreshHuaxing360Preview"
    />

    <SectionPanel
      v-if="selectedCustomer.id !== 'edu'"
      :title="hasActiveDickyConversion && dickyConversionResult?.v2Data ? 'Dickie 报价方案' : '明细对比区'"
      :subtitle="hasActiveDickyConversion && dickyConversionResult?.v2Data ? '按产品、MOQ 及运输方式核对报客单价（HKD）' : '下方整块区域用于承接 Sheet、报客价版本、明细价格差异和利润带对比'"
    >
      <template #action>
        <label class="relative block min-w-0 lg:w-72">
          <Search class="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-slate-400" aria-hidden="true" />
          <input
            v-model="detailSearchQuery"
            type="search"
            class="h-10 w-full rounded-lg border border-slate-200 bg-white pl-9 pr-3 text-sm text-slate-800 outline-none transition-colors placeholder:text-slate-400 focus:border-teal-400"
            placeholder="搜索 Sheet、项目或编号"
          >
        </label>
      </template>

      <div class="rounded-lg border border-slate-200 bg-white p-4">
        <div class="flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
          <div>
            <h3 class="text-base font-semibold text-slate-950">{{ hasActiveDickyConversion && dickyConversionResult?.v2Data ? '中英文报价输出预览' : '多 Sheet / 多报客价明细对比区' }}</h3>
            <p class="mt-1 text-sm text-slate-500">
              接收内部报价后，核对产品及各档价格，再输出客户报价文件。
            </p>
            <p v-if="selectedCustomerId === 'three-sixty-huaxing'" class="mt-2 text-sm font-medium text-teal-800">
              360实际报客币种为USD，以上方核对区和输出客表为准；本对比区、下方明细及导出版本金额均按本次冻结汇率折合HKD，仅供与内部成本比较。
            </p>
          </div>
          <div class="grid grid-cols-2 gap-2 sm:grid-cols-4 lg:w-[560px]">
            <div
              v-for="metric in comparisonMetrics"
              :key="metric.label"
              class="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2"
            >
              <p class="text-[11px] text-slate-500">{{ metric.label }}</p>
              <p class="mt-1 truncate text-sm font-semibold text-slate-950">{{ metric.value }}</p>
              <p class="mt-1 truncate text-[11px] text-slate-500">{{ metric.detail }}</p>
            </div>
          </div>
        </div>

        <div v-if="activeWorkbookSheets.length > 0" class="mt-5 grid gap-4 xl:grid-cols-[280px_1fr]">
          <div class="space-y-4">
            <div>
              <p class="text-xs font-semibold uppercase text-slate-500">工作簿 Sheet</p>
              <div class="mt-3 space-y-2">
                <button
                  type="button"
                  class="flex w-full items-center justify-between gap-3 rounded-lg border px-3 py-3 text-left text-sm transition-colors"
                  :class="selectedSheetId === 'all'
                    ? 'border-teal-300 bg-teal-50 text-teal-800'
                    : 'border-slate-200 bg-white text-slate-700 hover:border-teal-200'"
                  @click="selectedSheetId = 'all'"
                >
                  <span class="font-semibold">全部 Sheet</span>
                  <span class="rounded-full bg-white px-2 py-0.5 text-xs text-slate-500">{{ activeWorkbookDetailRows.length }} 条</span>
                </button>
                <button
                  v-for="sheet in activeWorkbookSheets"
                  :key="sheet.id"
                  type="button"
                  class="flex w-full items-center justify-between gap-3 rounded-lg border px-3 py-3 text-left text-sm transition-colors"
                  :class="selectedSheetId === sheet.id
                    ? 'border-teal-300 bg-teal-50 text-teal-800'
                    : 'border-slate-200 bg-white text-slate-700 hover:border-teal-200'"
                  @click="selectedSheetId = sheet.id"
                >
                  <span>
                    <span class="block font-semibold">{{ sheet.name }}</span>
                    <span class="mt-1 block text-xs text-slate-500">{{ sheet.sourceFileName }}</span>
                  </span>
                  <span class="rounded-full bg-white px-2 py-0.5 text-xs text-slate-500">{{ sheet.rowCount }} 条</span>
                </button>
              </div>
            </div>

            <div>
              <p class="text-xs font-semibold uppercase text-slate-500">导出版本</p>
              <div class="mt-3 space-y-2">
                <button
                  v-for="version in activeExportedVersions"
                  :key="version.id"
                  type="button"
                  class="w-full rounded-lg border px-3 py-3 text-left text-sm transition-colors"
                  :class="selectedExportVersionId === version.id
                    ? 'border-teal-300 bg-teal-50'
                    : 'border-slate-200 bg-white hover:border-teal-200'"
                  @click="selectedExportVersionId = version.id"
                >
                  <div class="flex items-start justify-between gap-3">
                    <span>
                      <span class="block font-semibold text-slate-950">{{ version.fileName }}</span>
                      <span class="mt-1 block text-xs text-slate-500">{{ version.createdAt }} · {{ version.detailCount }} 条</span>
                    </span>
                    <span v-if="hasActiveDickyConversion && dickyConversionResult?.v2Data" class="text-xs text-slate-500">各 MOQ 单独核对</span>
                    <span
                      v-else
                      class="rounded-full px-2 py-0.5 text-xs ring-1"
                      :class="version.deltaFromPreviousHkd === 0
                        ? 'bg-slate-50 text-slate-500 ring-slate-200'
                        : version.deltaFromPreviousHkd > 0
                          ? 'bg-amber-50 text-amber-700 ring-amber-200'
                          : 'bg-blue-50 text-blue-700 ring-blue-200'"
                    >
                      {{ formatSignedHkd(version.deltaFromPreviousHkd) }}
                    </span>
                  </div>
                </button>
                <div v-if="activeExportedVersions.length === 0" class="rounded-lg border border-dashed border-slate-300 bg-slate-50 px-3 py-4 text-sm text-slate-500">
                  输出报客价 Excel 后，这里会显示多个导出版本。
                </div>
              </div>
            </div>
          </div>

          <div class="overflow-hidden rounded-lg border border-slate-200">
            <div class="overflow-x-auto">
              <table v-if="hasActiveDickyConversion && dickyConversionResult?.v2Data" data-testid="dickie-offer-preview" class="min-w-[800px] w-full text-left text-sm">
                <thead class="bg-slate-50 text-xs text-slate-500"><tr><th class="p-3">产品编号 / 名称</th><th class="p-3">报价方案</th><th class="p-3">MOQ</th><th class="p-3">40 柜 HKD</th><th class="p-3">20 柜 HKD</th><th class="p-3">散货 HKD</th></tr></thead>
                <tbody class="divide-y divide-slate-200 bg-white">
                  <tr v-for="row in activeDickieOffers" :key="row.id"><td class="p-3">{{ row.itemNo }}<br>{{ row.name }}</td><td class="p-3">{{ row.label }}</td><td class="p-3">{{ row.moq }}</td><td v-for="(price, index) in row.prices" :key="index" class="p-3 font-semibold">{{ price.toFixed(1) }}</td></tr>
                  <tr v-if="!activeDickieOffers.length"><td colspan="6" class="p-6 text-center text-slate-500">当前筛选下暂无报价方案。</td></tr>
                </tbody>
              </table>
              <table v-else class="min-w-[940px] w-full text-left text-sm">
                <thead class="bg-slate-50 text-xs font-semibold uppercase text-slate-500">
                  <tr>
                    <th class="px-4 py-3">Sheet</th>
                    <th class="px-4 py-3">项目编号</th>
                    <th class="px-4 py-3">项目名称</th>
                    <th class="px-4 py-3">内部价</th>
                    <th class="px-4 py-3">{{ selectedCustomerId === 'three-sixty-huaxing' ? '报客价（折合HKD）' : '报客价' }}</th>
                    <th class="px-4 py-3">上一版</th>
                    <th class="px-4 py-3">差异</th>
                    <th class="px-4 py-3">利润带</th>
                  </tr>
                </thead>
                <tbody class="divide-y divide-slate-200 bg-white">
                  <tr
                    v-for="row in selectedSheetRows"
                    :key="row.id"
                    class="align-top"
                  >
                    <td class="px-4 py-4 font-medium text-slate-900">{{ row.sheetName }}</td>
                    <td class="px-4 py-4 text-slate-700">{{ row.itemNo }}</td>
                    <td class="px-4 py-4 text-slate-700">{{ row.description }}</td>
                    <td class="px-4 py-4 font-medium text-slate-950">{{ formatHkd(row.internalPriceHkd) }}</td>
                    <td class="px-4 py-4 font-semibold text-slate-950">{{ formatHkd(row.customerPriceHkd) }}</td>
                    <td class="px-4 py-4 text-slate-600">{{ formatHkd(row.previousCustomerPriceHkd) }}</td>
                    <td class="px-4 py-4">
                      <span
                        class="inline-flex rounded-full px-2.5 py-1 text-xs font-medium ring-1"
                        :class="compareStatusClass(row.compareStatus)"
                      >
                        {{ row.compareStatus }} {{ formatSignedHkd(row.differenceHkd) }}
                      </span>
                    </td>
                    <td class="px-4 py-4 text-slate-700">{{ row.marginBand }}</td>
                  </tr>
                  <tr v-if="selectedSheetRows.length === 0">
                    <td colspan="8" class="px-4 py-10 text-center text-sm text-slate-500">
                      当前筛选下暂无明细。
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
          </div>
        </div>

        <div v-else class="mt-5 rounded-lg border border-dashed border-slate-300 bg-slate-50 px-4 py-10 text-center">
          <p class="text-sm font-semibold text-slate-800">等待导入多 Sheet 内部报价 Excel</p>
          <p class="mt-2 text-sm text-slate-500">
            导入后会在这里展示每个 Sheet、每次输出的报客价版本，以及明细价格差异。
          </p>
        </div>
      </div>
    </SectionPanel>
  </div>
</template>
