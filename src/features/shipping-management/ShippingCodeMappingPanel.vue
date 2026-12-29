<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, shallowRef, watch } from 'vue'
import { ChevronDown, Download, FileDown, Info, Plus, RefreshCw, Search, Trash2, Upload } from '@lucide/vue'
import { fetchMappingYear, importCodeMappingFile } from '@/api/shippingMail'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { getAuthenticationGeneration } from '@/lib/authenticationGeneration'
import { getApiErrorMessage } from '@/lib/http'
import { formatBusinessDate } from '@/lib/dateTime'

import codeMappingTemplateUrl from './assets/code-mapping-template.xlsx?url'
import { isShippingFactory, shippingFactoryProfiles } from './contracts'
import { saveShippingDownload, type ShippingDownloadReceipt } from './downloadBlob'
import { CUBIC_FEET_PER_CBM } from './shipmentNumbers'
import ShippingDownloadFeedback from './ShippingDownloadFeedback.vue'
import ShippingMappingPreview from './ShippingMappingPreview.vue'
import ShippingToyCategoryField from './ShippingToyCategoryField.vue'
import {
  customMappingKey, deletedMappingKey, distinctMappings, expandMappingRows, isMappingSource, loadCustomRows, loadDeletedKeys,
  loadGeneratedMappingRows, loadMappingRegistrations, mappingDimensionFields as dimensionFields, mappingIdentity, normalizeMappingRow,
  expandedKeys, readMappingHistory, rowKey, saveImportedMappings, splitMappingEdit, writeCustomRows, yearOptions, type CodeRow,
} from './shippingCodeMappings'
import { MappingStorageError, writeMappingArray } from './shippingMappingStorage'
import { mappingFilingCodes } from './mappingFilingCodes'
import { centimetersFromInches as cartonCentimetersFromInches, formatCartonCentimeters } from './cartonDimensions'
import { useShippingAccess } from './useShippingAccess'

const props = defineProps<{ factoryId: string }>()
const { canWrite, canWriteAt } = useShippingAccess(() => props.factoryId)
const emit = defineEmits<{ notify: [message: string] }>()

const factoryName = computed(() => isShippingFactory(props.factoryId) ? shippingFactoryProfiles[props.factoryId].label : props.factoryId)
const rows = ref<CodeRow[]>([])
const keyword = ref('')
const appliedKeyword = ref('')
const activeCustomer = ref<string>('全部')
const page = ref(1)
const pageSize = 50
const selectedKeys = ref<string[]>([])
const viewedRow = ref<CodeRow | null>(null)
const deletedKeys = ref<Set<string>>(new Set(loadDeletedKeys(props.factoryId)))
const fileInput = ref<HTMLInputElement | null>(null)
const importingFile = ref(false)
const importResult = ref<{ message: string; warning: boolean }>()
const exporting = ref(false)
const downloadingTemplate = ref(false)
const templateFilename = '货号映射管理-空白计算模板.xlsx'
const downloadReceipt = shallowRef<{ result: ShippingDownloadReceipt; count?: number }>()
const exportOpen = ref(false)
const exportYear = ref<string>(yearOptions[0])
const exportMonth = ref('')
const exportCustomer = ref('')
const exportRegistrations = shallowRef<CodeRow[] | null>(null)
const exportCatalogLoading = ref(false)
const exportCatalogError = ref('')
const exportMonths = Array.from({ length: 12 }, (_, index) => String(index + 1).padStart(2, '0'))
let exportCatalogRequest = 0
let catalogPending: Promise<void> | undefined
let disposed = false
// ShippingManagementView remounts this editor for each site. Keep every write bound to that instance.
const editorFactory = props.factoryId

const customRows = ref<CodeRow[]>(loadCustomRows(props.factoryId))
type DimensionField = typeof dimensionFields[number]
type MappingDimensions = Pick<CodeRow, DimensionField['key' | 'rawKey'] | 'volume' | 'cuft'>
type DimensionRecord = MappingDimensions & Pick<CodeRow, 'sizeSpecId'>

function notifyStorageFailure(error: unknown) {
  const reason = error instanceof MappingStorageError ? error.message : '请检查浏览器存储权限后重试。'
  emit('notify', `${factoryName.value}的货号映射保存失败，${reason}`)
}

function historyForEdit() {
  if (!canWrite.value || disposed || props.factoryId !== editorFactory) return
  try {
    return readMappingHistory(editorFactory)
  } catch (error) {
    notifyStorageFailure(error)
  }
}

function storeMappingData(records: CodeRow[] | undefined, deleted?: Set<string>) {
  if (!canWrite.value || disposed || props.factoryId !== editorFactory) return false
  const deletedKey = deletedMappingKey(editorFactory)
  const key = records ? customMappingKey(editorFactory) : deletedKey
  try {
    const before = deleted ? window.localStorage.getItem(deletedKey) : null
    if (deleted) writeMappingArray(deletedKey, [...deleted])
    try {
      if (records) writeCustomRows(editorFactory, records)
    } catch (error) {
      // Never hide the original when the edited copy cannot be stored.
      if (deleted && before === null) window.localStorage.removeItem(deletedKey)
      else if (deleted && before !== null) window.localStorage.setItem(deletedKey, before)
      throw error
    }
  } catch (error) {
    notifyStorageFailure(error)
    return false
  }
  window.dispatchEvent(new StorageEvent('storage', { key }))
  return true
}
const customers = computed(() => ['全部', ...new Set(rows.value.map((row) => row.customer).filter(Boolean))])

function matchesMappingSearch(row: CodeRow, search: string) {
  return !search || [row.code, row.name, row.contractNo, row.transport, row.plate, row.trip, row.containerType, row.containerNo, row.sealNo]
    .some(field => String(field || '').toLowerCase().includes(search))
}

const filteredRows = computed(() => {
  const search = appliedKeyword.value.trim().toLowerCase()
  // Match the shipment metadata of every occurrence before collapsing a spec.
  const matches = search && registrationReady.value
    ? mappingsWithRegistrations(importedRows.value, (row, source) =>
      matchesMappingSearch({ ...source, code: row.code, name: row.name }, search))
    : rows.value
  return matches.filter(row => activeCustomer.value === '全部' || row.customer === activeCustomer.value)
})

const pageCount = computed(() => Math.max(1, Math.ceil(filteredRows.value.length / pageSize)))
const pagedRows = computed(() => filteredRows.value.slice((page.value - 1) * pageSize, page.value * pageSize))

watch([appliedKeyword, activeCustomer], () => { page.value = 1 })
watch(activeCustomer, customer => { exportCustomer.value = customer === '全部' ? '' : customer })

const statusDot: Record<CodeRow['tone'], string> = {
  blue: 'bg-blue-500',
  orange: 'bg-amber-500',
  red: 'bg-rose-500',
}

const selectedYear = ref<string>(yearOptions[0])
const generatedRows = ref<CodeRow[]>([])
const importedRows = ref<CodeRow[]>([])
const loadingYear = ref(false)
const loadingGenerated = ref(true)
const loading = computed(() => loadingYear.value || loadingGenerated.value)
const registrationReady = ref(false)
const loadError = ref('')
const yearCache = new Map<string, CodeRow[]>()

function modeLabel(row: CodeRow) {
  const mode = String(row.mode || row.containerMode || '-').trim()
  const customer = String(row.customer || '').trim()
  if (customer && customer !== '-' && mode.startsWith(customer)) {
    return mode.slice(customer.length).replace(/^出/, '').trim() || '-'
  }
  return mode || '-'
}

const allPageSelected = computed(() => pagedRows.value.length > 0 && pagedRows.value.every((row) => selectedKeys.value.includes(rowKey(row))))
const somePageSelected = computed(() => pagedRows.value.some((row) => selectedKeys.value.includes(rowKey(row))))

function toggleRow(row: CodeRow) {
  const key = rowKey(row)
  selectedKeys.value = selectedKeys.value.includes(key) ? selectedKeys.value.filter((item) => item !== key) : [...selectedKeys.value, key]
}

function togglePage() {
  const keys = pagedRows.value.map(rowKey)
  if (allPageSelected.value) {
    selectedKeys.value = selectedKeys.value.filter((key) => !keys.includes(key))
  } else {
    selectedKeys.value = [...new Set([...selectedKeys.value, ...keys])]
  }
}

function deleteRows(keys: string[]) {
  if (!keys.length) return
  const history = historyForEdit()
  if (!history) return
  const { custom: current, deleted } = history
  const removing = new Set(keys)
  for (const key of keys) deleted.add(key)
  // Only store resolved specification keys. A legacy shipment key could
  // suppress unrelated packages from the same shipment.
  for (const row of rows.value) {
    if (row.originalMappingKey && removing.has(rowKey(row))) deleted.add(row.originalMappingKey)
  }
  const kept = current.filter(row => {
    if (!removing.has(rowKey(row))) return true
    const id = mappingIdentity(row)
    if (id.replaces?.startsWith('spec:')) deleted.add(id.replaces)
    if (row.sizeSpecId) deleted.add(id.legacyKey)
    return false
  })
  if (!storeMappingData(kept.length < current.length ? kept : undefined, deleted)) return
  selectedKeys.value = selectedKeys.value.filter((key) => !removing.has(key))
  page.value = Math.min(page.value, pageCount.value)
  emit('notify', `已删除 ${keys.length} 条货号映射`)
}

function deleteSelected() {
  deleteRows(selectedKeys.value)
}

function mappingEntries(records: CodeRow[]) {
  return records.filter(row => isMappingSource(editorFactory, row))
    .map(row => ({ ...mappingIdentity(row), row: normalizeMappingRow(row) }))
}

function mappingsWithRegistrations(registrations: CodeRow[], filter?: (row: CodeRow, source: CodeRow) => boolean) {
  return distinctMappings(
    [mappingEntries(generatedRows.value), mappingEntries(registrations)], mappingEntries(customRows.value),
    deletedKeys.value, { include: filter ? (entry, source) => filter(entry.row, source.row) : undefined },
  ).map(entry => entry.replaces ? { ...entry.row, originalMappingKey: entry.replaces } : entry.row)
}

function mergeRows() {
  rows.value = registrationReady.value ? mappingsWithRegistrations(importedRows.value) : []
  page.value = 1
}

const exportRows = computed(() => exportRegistrations.value ? mappingsWithRegistrations(exportRegistrations.value) : [])
const exportCustomers = computed(() => {
  const names = new Set(exportRows.value.map(row => row.customer).filter(name => name && name !== '-'))
  if (exportCustomer.value) names.add(exportCustomer.value)
  return [...names].sort((a, b) => a.localeCompare(b, 'zh-CN'))
})
const filteredExportRows = computed(() => {
  const year = exportYear.value
  const month = exportMonth.value
  const customer = exportCustomer.value
  const search = appliedKeyword.value.trim().toLowerCase()
  if (!exportRegistrations.value) return []
  return mappingsWithRegistrations(exportRegistrations.value, (row, source) => {
    if ((customer && row.customer !== customer) || !matchesMappingSearch({ ...source, code: row.code, name: row.name }, search)) return false
    if (!year && !month) return true
    const date = /^([0-9]{4})[-/.年](0?[1-9]|1[0-2])[-/.月][0-9]{1,2}(?:\D|$)/.exec(source.date?.trim() || '')
    return !!date && (!year || date[1] === year) && (!month || date[2]?.padStart(2, '0') === month)
  })
})

async function importMappingFile(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file || importingFile.value || !canWrite.value) return
  const factoryId = props.factoryId
  const generation = getAuthenticationGeneration()
  const isCurrent = mappingContext()
  importingFile.value = true
  importResult.value = undefined
  try {
    const result = await importCodeMappingFile(factoryId, file)
    const sessionActive = () => generation === getAuthenticationGeneration() && canWriteAt(factoryId)
    if (!sessionActive()) return
    if (!result.rows.length) {
      if (isCurrent()) importResult.value = {
        message: `${file.name} 未读到有效货号。使用下载模板时，请从第 4 行起在 A 列填写备案货号，保存后重新导入。`,
        warning: true,
      }
      return
    }
    // An upload can finish after switching panels. Finish only for its
    // captured site and session, and read the latest browser rows at commit.
    const registrations = exportRegistrations.value ?? await loadMappingRegistrations(factoryId, sessionActive, yearCache)
    if (!registrations || !sessionActive()) return
    if (isCurrent()) exportRegistrations.value = registrations
    const incoming = expandMappingRows(result.rows)
    const added = saveImportedMappings(factoryId, incoming, [...generatedRows.value, ...registrations])
    if (!isCurrent()) return
    if (!added) {
      importResult.value = { message: `${file.name} 没有新增记录。识别到的 ${incoming.length} 条映射已存在或此前已删除。`, warning: true }
      return
    }
    keyword.value = appliedKeyword.value = ''
    activeCustomer.value = '全部'
    selectedKeys.value = []
    const skipped = incoming.length - added
    const summary = skipped ? `已跳过 ${skipped} 条重复或此前已删除的记录。` : ''
    importResult.value = { message: `${file.name} 已为${factoryName.value}新增 ${added} 条货号映射。${summary}`, warning: false }
  } catch (error) {
    if (isCurrent()) importResult.value = { message: `文件导入失败，${getApiErrorMessage(error)}`, warning: true }
  } finally {
    importingFile.value = false
  }
}

function loadExportCatalog() {
  if (exportRegistrations.value) return
  if (catalogPending) return catalogPending
  const request = ++exportCatalogRequest
  const factoryId = props.factoryId
  const generation = getAuthenticationGeneration()
  const isCurrent = () => !disposed && request === exportCatalogRequest && factoryId === props.factoryId && generation === getAuthenticationGeneration()
  exportCatalogLoading.value = true
  exportCatalogError.value = ''
  catalogPending = loadMappingRegistrations(factoryId, isCurrent, yearCache)
    .then(records => {
      if (isCurrent() && records) exportRegistrations.value = records
    })
    .catch(() => {
      if (isCurrent()) exportCatalogError.value = '读取历年出货登记失败，请重试。'
    })
    .finally(() => {
      if (request === exportCatalogRequest) {
        catalogPending = undefined
        exportCatalogLoading.value = false
      }
    })
  return catalogPending
}

function toggleExport(open: boolean) {
  exportOpen.value = open
  if (open) void loadExportCatalog()
}

function mappingContext() {
  const factoryId = props.factoryId
  const generation = getAuthenticationGeneration()
  return () => !disposed && props.factoryId === factoryId && getAuthenticationGeneration() === generation
}

async function downloadTemplate() {
  if (downloadingTemplate.value || exporting.value) return
  const isCurrent = mappingContext()
  downloadingTemplate.value = true
  downloadReceipt.value = undefined
  try {
    const response = await fetch(codeMappingTemplateUrl)
    if (!response.ok) throw new Error('无法读取下载模板')
    const blob = await response.blob()
    if (!isCurrent()) return
    const result = await saveShippingDownload(blob, templateFilename, 'codeMapping', props.factoryId, isCurrent)
    if (isCurrent()) downloadReceipt.value = { result }
  } catch (error) {
    if (isCurrent()) emit('notify', `下载模板失败：${error instanceof Error ? error.message : String(error)}`)
  } finally {
    downloadingTemplate.value = false
  }
}

async function exportMappingWorkbook(scope: 'filtered' | 'all') {
  if (!canWrite.value) return
  const mappings = scope === 'all' ? exportRows.value : filteredExportRows.value
  if (loading.value || exportCatalogLoading.value || exporting.value || downloadingTemplate.value || !mappings.length) return
  const factoryId = props.factoryId
  const matchesContext = mappingContext()
  const isCurrent = () => matchesContext() && canWriteAt(factoryId)
  const period = [exportYear.value, exportMonth.value && `${exportMonth.value}月`].filter(Boolean).join('-')
  const scopeLabel = scope === 'all' ? '全部' : period || '筛选'
  const filename = `货号映射-${factoryName.value}-${scopeLabel}-${formatBusinessDate(new Date().toISOString())}.xlsx`
  exportOpen.value = false
  exporting.value = true
  downloadReceipt.value = undefined
  try {
    const [response, { createCodeMappingWorkbook }] = await Promise.all([
      fetch(codeMappingTemplateUrl), import('./shippingCodeMappingWorkbook'),
    ])
    if (!response.ok) throw new Error('无法读取下载模板')
    const template = new Uint8Array(await response.arrayBuffer())
    if (!isCurrent()) return
    const workbook = createCodeMappingWorkbook(template, mappings)
    const result = await saveShippingDownload(workbook, filename, 'codeMapping', props.factoryId, isCurrent)
    if (isCurrent()) downloadReceipt.value = { result, count: mappings.length }
  } catch (error) {
    if (isCurrent()) emit('notify', `导出失败：${error instanceof Error ? error.message : String(error)}`)
  } finally {
    exporting.value = false
  }
}

async function loadYear(year: string) {
  loadError.value = ''
  const cached = yearCache.get(year)
  if (cached) {
    loadingYear.value = false
    registrationReady.value = true
    importedRows.value = cached
    mergeRows()
    return
  }
  registrationReady.value = false
  rows.value = []
  loadingYear.value = true
  const isCurrent = mappingContext()
  try {
    const data = expandMappingRows(await fetchMappingYear(props.factoryId, year))
    if (!isCurrent() || year !== selectedYear.value) return
    yearCache.set(year, data)
    registrationReady.value = true
    importedRows.value = data
    mergeRows()
  } catch (error) {
    if (!isCurrent() || year !== selectedYear.value) return
    importedRows.value = []
    mergeRows()
    loadError.value = `读取${factoryName.value} ${year} 年出货登记失败，请刷新重试。`
    emit('notify', `${loadError.value} ${String(error)}`)
  } finally {
    if (isCurrent() && year === selectedYear.value) loadingYear.value = false
  }
}

async function changeYear() {
  selectedKeys.value = []
  await loadYear(selectedYear.value)
}

async function loadGeneratedRows() {
  const isCurrent = mappingContext()
  loadingGenerated.value = true
  try {
    const generated = await loadGeneratedMappingRows(editorFactory)
    if (!isCurrent()) return
    generatedRows.value = generated
    mergeRows()
  } finally {
    if (isCurrent()) loadingGenerated.value = false
  }
}

async function loadMappings() {
  const isCurrent = mappingContext()
  exportCatalogRequest += 1
  catalogPending = undefined
  exportCatalogLoading.value = false
  exportRegistrations.value = null
  yearCache.clear()
  try {
    await Promise.all([loadGeneratedRows(), loadYear(selectedYear.value)])
  } catch (error) {
    if (isCurrent()) emit('notify', `货号映射自动导入失败：${String(error)}`)
  }
}

function onRowsStored(event: StorageEvent) {
  if (disposed || props.factoryId !== editorFactory) return
  if (event.key !== customMappingKey(editorFactory) && event.key !== deletedMappingKey(editorFactory)) return
  customRows.value = loadCustomRows(props.factoryId)
  deletedKeys.value = new Set(loadDeletedKeys(props.factoryId))
  mergeRows()
}

onMounted(() => {
  window.addEventListener('storage', onRowsStored)
  void loadMappings()
})
onBeforeUnmount(() => {
  disposed = true
  window.removeEventListener('storage', onRowsStored)
})

const showAdd = ref(false)
const duplicateWarning = ref('')
const addForm = reactive({
  code: '', name: '', customer: '', perCarton: '', category: '塑胶',
  gross: '', net: '', volume: '', cuft: '', port: '盐田', note: '',
  cartonLength: '', cartonWidth: '', cartonHeight: '', rawLength: '', rawWidth: '', rawHeight: '',
})
const addSaving = ref(false)

const noteRow = ref<CodeRow | null>(null)
const noteDraft = ref('')
const noteImages = ref<string[]>([])
const noteFileInput = ref<HTMLInputElement | null>(null)
const noteRows = computed(() => Math.min(24, Math.max(6, noteDraft.value.split('\n').length + Math.ceil(noteDraft.value.length / 70))))
const showEdit = ref(false)
watch(canWrite, allowed => {
  if (allowed) return
  showEdit.value = showAdd.value = exportOpen.value = false
  noteRow.value = null
  selectedKeys.value = []
})
const editingRow = ref<CodeRow | null>(null)
const editForm = reactive({
  code: '', name: '', customer: '', perCarton: '', category: '',
  gross: '', net: '', volume: '', cuft: '', port: '', note: '',
  cartonLength: '', cartonWidth: '', cartonHeight: '', rawLength: '', rawWidth: '', rawHeight: '',
  sizeSpecId: '',
})

function dimensionInputValue(dimensions: MappingDimensions, field: DimensionField) {
  const raw = dimensions[field.rawKey]
  if (raw) return raw
  const inches = Number(dimensions[field.key]) / 2.54 - field.inchAllowance
  return Number.isFinite(inches) && inches >= 0.0005 ? inches.toFixed(3) : ''
}

function centimetersFromInches(input: string, field: DimensionField) {
  const inches = Number(input)
  return /^\d*\.?\d+$/.test(input.trim()) && inches > 0 ? (cartonCentimetersFromInches(inches, field) ?? 0) : 0
}

function effectiveCentimeters(dimensions: DimensionRecord, field: DimensionField) {
  const saved = Number(dimensions[field.key])
  const savedCentimeters = Number.isFinite(saved) && saved > 0 ? saved : 0
  if (dimensions.sizeSpecId) return savedCentimeters
  return centimetersFromInches(dimensions[field.rawKey] ?? '', field) || savedCentimeters
}

function displayCentimeters(dimensions: DimensionRecord, key: DimensionField['key']) {
  const value = dimensions[key]
  if (!value) return '—'
  const centimeters = Number(value)
  return dimensions.sizeSpecId && Number.isFinite(centimeters) ? formatCartonCentimeters(centimeters) : value
}

function updateDimension(dimensions: DimensionRecord, field: DimensionField, input: string) {
  const previouslyComplete = dimensionFields.every(item => effectiveCentimeters(dimensions, item) > 0)
  dimensions[field.rawKey] = input
  const centimeters = centimetersFromInches(input, field)
  dimensions[field.key] = centimeters ? (dimensions.sizeSpecId ? String(centimeters) : centimeters.toFixed(1)) : ''
  const cbm = dimensionFields.reduce((volume, item) => volume * effectiveCentimeters(dimensions, item), 1) / 1_000_000
  if (cbm > 0 && Number.isFinite(cbm * CUBIC_FEET_PER_CBM)) {
    dimensions.volume = cbm.toFixed(6)
    dimensions.cuft = (cbm * CUBIC_FEET_PER_CBM).toFixed(3)
  } else if (previouslyComplete) {
    dimensions.volume = ''
    dimensions.cuft = ''
  }
}

function formatCuft(value: string | undefined, volume: string | undefined) {
  const cbm = Number(volume)
  return Number.isFinite(cbm) && cbm > 0 ? (cbm * CUBIC_FEET_PER_CBM).toFixed(3) : value
}

function formatCbm(value: string | undefined) {
  if (!value) return value
  const numeric = Number(value)
  return Number.isFinite(numeric) && numeric > 0 && numeric < 0.001 ? numeric.toFixed(6) : (Number.isFinite(numeric) ? numeric.toFixed(3) : value)
}

function validDimension(input: string, field: DimensionField) {
  if (!input || centimetersFromInches(input, field) > 0) return true
  emit('notify', `请输入大于 0 的 ${field.shortLabel}（inch），或留空。`)
  return false
}

function validDimensions(form: Pick<typeof addForm, DimensionField['rawKey']>) {
  return dimensionFields.every(field => validDimension(form[field.rawKey].trim(), field))
}

function dimensionsForSave(form: Required<MappingDimensions>): MappingDimensions {
  return {
    cartonLength: form.cartonLength,
    cartonWidth: form.cartonWidth,
    cartonHeight: form.cartonHeight,
    rawLength: form.rawLength.trim(),
    rawWidth: form.rawWidth.trim(),
    rawHeight: form.rawHeight.trim(),
    volume: form.volume || '-',
    cuft: form.cuft || '-',
  }
}

function openAdd() {
  duplicateWarning.value = ''
  Object.assign(addForm, { code: '', name: '', customer: '', perCarton: '', category: '塑胶', gross: '', net: '', volume: '', cuft: '', port: '盐田', note: '', cartonLength: '', cartonWidth: '', cartonHeight: '', rawLength: '', rawWidth: '', rawHeight: '' })
  showAdd.value = true
}

function hasDuplicate(row: CodeRow, custom: CodeRow[], originalKey?: string) {
  duplicateWarning.value = ''
  const key = rowKey(row)
  if (key === originalKey) return false
  const matches = (item: CodeRow) => {
    const savedKey = rowKey(item)
    return savedKey !== originalKey && (savedKey === key || !!item.originalMappingKey && expandedKeys(item.originalMappingKey).includes(key))
  }
  const matchesHistory = (item: CodeRow) => String(item.code).trim() === row.code.trim() && matches(item)
  if (!custom.some(matches) && !rows.value.some(matches)
    && (deletedKeys.value.has(key) || !exportRegistrations.value?.some(matchesHistory))) return false
  duplicateWarning.value = `备案货号 ${row.code} 已有相同规格，已保留原记录和备注。`
  emit('notify', duplicateWarning.value)
  return true
}

async function saveAdd() {
  const code = addForm.code.trim()
  if (!code) {
    emit('notify', '请填写货号')
    return
  }
  if (!validDimensions(addForm)) return
  addSaving.value = true
  try {
    const row: CodeRow = {
      code,
      name: addForm.name.trim() || '-',
      perCarton: addForm.perCarton.trim() || '-',
      category: addForm.category.trim() || '塑胶',
      note: addForm.note.trim() || '-',
      gross: addForm.gross.trim() || '-',
      net: addForm.net.trim() || '-',
      source: '手工',
      customer: addForm.customer.trim() || '-',
      ...dimensionsForSave(addForm),
      date: new Date().toISOString().slice(0, 10),
      port: addForm.port.trim() || '盐田',
      status: '已同步',
      tone: 'blue',
    }
    const isCurrent = mappingContext()
    await loadExportCatalog()
    if (!isCurrent() || !showAdd.value) return
    if (!exportRegistrations.value) {
      duplicateWarning.value = '未能核对历年登记，请重试。'
      return
    }
    const history = historyForEdit()
    if (!history) return
    const { custom, deleted } = history
    const additions = expandMappingRows([row]).filter(item => !hasDuplicate(item, custom))
    if (!additions.length) return
    const before = deleted.size
    for (const item of additions) deleted.delete(rowKey(item))
    if (!storeMappingData([...additions, ...custom], deleted.size !== before ? deleted : undefined)) return
    showAdd.value = false
    emit('notify', `已新增货号映射 ${additions.map(item => item.code).join('、')}`)
  } finally {
    addSaving.value = false
  }
}

function openEdit(row: CodeRow) {
  duplicateWarning.value = ''
  editingRow.value = row
  Object.assign(editForm, {
    code: row.code,
    name: row.name === '-' ? '' : row.name,
    customer: row.customer === '-' ? '' : row.customer,
    perCarton: row.perCarton === '-' ? '' : row.perCarton,
    category: row.category === '-' ? '' : row.category,
    gross: row.gross === '-' ? '' : row.gross,
    net: row.net === '-' ? '' : row.net,
    volume: row.volume && row.volume !== '-' ? row.volume : '',
    cuft: row.cuft && row.cuft !== '-' ? row.cuft : '',
    cartonLength: row.cartonLength || '',
    cartonWidth: row.cartonWidth || '',
    cartonHeight: row.cartonHeight || '',
    rawLength: row.rawLength || '',
    rawWidth: row.rawWidth || '',
    rawHeight: row.rawHeight || '',
    sizeSpecId: row.sizeSpecId || '',
    port: row.port === '-' ? '' : (row.port || ''),
    note: row.note === '-' ? '' : row.note,
  })
  showEdit.value = true
}

async function saveEdit() {
  const original = editingRow.value
  const code = editForm.code.trim()
  if (!original) return
  if (!code) {
    emit('notify', '请填写货号')
    return
  }
  if (!validDimensions(editForm)) return
  const edited: CodeRow = {
    ...original,
    code,
    name: editForm.name.trim() || '-',
    perCarton: editForm.perCarton.trim() || '-',
    category: editForm.category.trim() || (original.sizeSpecId ? '-' : '塑胶'),
    note: editForm.note.trim() || '-',
    gross: editForm.gross.trim() || '-',
    net: editForm.net.trim() || '-',
    customer: editForm.customer.trim() || '-',
    ...dimensionsForSave(editForm),
    port: editForm.port.trim() || '-',
    status: '已同步',
    tone: 'blue',
  }
  if (rowKey(original) !== rowKey(edited)) {
    const isCurrent = mappingContext()
    await loadExportCatalog()
    if (!isCurrent() || !showEdit.value || editingRow.value !== original) return
    if (!exportRegistrations.value) {
      duplicateWarning.value = '未能核对历年登记，请重试。'
      return
    }
  }
  if (persistEditedMapping(original, edited)) showEdit.value = false
}

function persistEditedMapping(original: CodeRow, edited: CodeRow, message?: string) {
  const currentPage = page.value
  const history = historyForEdit()
  if (!history) return false
  const { custom, deleted } = history
  const originalKey = rowKey(original)
  const codes = mappingFilingCodes(edited.code)
  const parts = codes.length > 1 ? splitMappingEdit(edited, codes, original.code) : [{ ...edited, code: codes[0]! }]
  if (parts.some(item => hasDuplicate(item, custom, originalKey))) return false
  edited = parts[0]!
  const editedKey = rowKey(edited)
  // Match the visible representative chosen by distinctMappings, including
  // old duplicate rows where only a later occurrence has a saved correction.
  const displayed = mappingIdentity(original)
  let index = -1
  for (const [i, row] of custom.entries()) {
    if (row.code !== original.code) continue
    const candidate = mappingIdentity(row)
    if (candidate.key === originalKey && candidate.priorKey === displayed.priorKey && !!candidate.replaces === !!displayed.replaces) {
      index = i
      if (!candidate.replaces) break
    }
  }
  if (original.source !== '手工' || original.overridesSource || index < 0
    || custom.some((row, i) => i !== index && rowKey(row) === originalKey)) {
    edited.originalMappingKey = mappingIdentity(original).replaces ?? originalKey
    edited.overridesSource = true
  }
  const next = [...custom]
  if (index < 0) next.unshift(...parts)
  else next.splice(index, 1, ...parts)
  const before = deleted.size
  for (const item of parts) deleted.delete(rowKey(item))
  if (!storeMappingData(next, deleted.size !== before ? deleted : undefined)) return false
  selectedKeys.value = selectedKeys.value.map(key => key === originalKey ? editedKey : key)
  page.value = Math.min(currentPage, pageCount.value)
  emit('notify', message ?? `已更新货号映射 ${parts.map(item => item.code).join('、')}`)
  return true
}

async function saveInlineChange(row: CodeRow, change: (edited: CodeRow) => void) {
  if (!exportRegistrations.value) {
    const isCurrent = mappingContext()
    const stableKey = row.originalMappingKey || rowKey(row)
    await loadExportCatalog()
    if (!isCurrent()) return
    if (!exportRegistrations.value) {
      emit('notify', '未能核对历年登记，货号映射未修改，请重试。')
      return
    }
    // Multiple fields can lose focus while waiting for the first lookup.
    // Apply each change to the current version, never recreate a removed row.
    const current = rows.value.find(item => (item.originalMappingKey || rowKey(item)) === stableKey)
    if (!current) return
    row = current
  }
  const edited = { ...row }
  change(edited)
  persistEditedMapping(row, edited)
}

function saveCategory(row: CodeRow, category: string) {
  if (category !== row.category) void saveInlineChange(row, edited => { edited.category = category })
}

function saveDimension(row: CodeRow, field: DimensionField, event: Event) {
  const input = event.target as HTMLInputElement
  const previous = dimensionInputValue(row, field)
  const value = input.value.trim()
  input.value = previous
  if (value === previous || !validDimension(value, field)) return

  void saveInlineChange(row, edited => updateDimension(edited, field, value))
}

function cancelDimension(row: CodeRow, field: DimensionField, event: KeyboardEvent) {
  const input = event.target as HTMLInputElement
  input.value = dimensionInputValue(row, field)
  input.blur()
}

function openNote(row: CodeRow) {
  noteRow.value = row
  noteDraft.value = row.note && row.note !== '-' ? row.note : ''
  noteImages.value = [...(row.noteImages ?? [])]
}

async function addNoteImage(file: File) {
  if (!file.type.startsWith('image/')) return
  const isCurrent = mappingContext()
  const original = noteRow.value
  const dataUrl = await new Promise<string>((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result || ''))
    reader.onerror = () => reject(reader.error)
    reader.readAsDataURL(file)
  })
  if (!dataUrl || !isCurrent() || original !== noteRow.value) return
  noteImages.value = [...noteImages.value, dataUrl]
}

async function pasteNoteImage(event: ClipboardEvent) {
  const files = Array.from(event.clipboardData?.items ?? [])
    .filter(item => item.kind === 'file' && item.type.startsWith('image/'))
    .map(item => item.getAsFile())
    .filter((file): file is File => !!file)
  if (!files.length) return
  event.preventDefault()
  for (const file of files) await addNoteImage(file)
}

async function importNoteImage(event: Event) {
  const input = event.target as HTMLInputElement
  for (const file of Array.from(input.files ?? [])) await addNoteImage(file)
  input.value = ''
}

function saveNote() {
  const original = noteRow.value
  if (!original) return
  const edited: CodeRow = { ...original, note: noteDraft.value.trim() || '-', noteImages: [...noteImages.value] }
  if (persistEditedMapping(original, edited, '备注已更新')) noteRow.value = null
}

function applySearch() {
  appliedKeyword.value = keyword.value
  page.value = 1
}

</script>

<template>
  <section class="space-y-3" aria-label="货号映射管理">
    <div class="rounded-xl border border-emerald-100/80 bg-gradient-to-b from-white to-emerald-50/50 p-4">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div class="flex min-w-0 items-center gap-2">
          <h2 class="text-[16px] font-bold tracking-[-0.02em] text-emerald-950">{{ factoryName }} · 货号映射管理</h2>
          <span v-if="!canWrite" class="shrink-0 text-xs text-slate-600">仅查看</span>
          <span class="rounded-full bg-emerald-100 px-2 py-0.5 text-[11px] font-semibold tabular-nums text-emerald-900">{{ rows.length }}</span>
        </div>
        <div class="flex flex-wrap items-center gap-2">
          <label class="relative">
            <span class="sr-only">搜索货号、柜号或车牌</span>
            <Search class="pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-emerald-700/50" aria-hidden="true" />
            <input
              v-model="keyword"
              type="search"
              aria-label="搜索合同号或备案货号"
              placeholder="搜索备案货号 / 柜号 / 车牌"
              class="h-8 w-[220px] rounded-lg border border-emerald-100 bg-white pl-8 pr-2.5 text-[12px] text-slate-800 outline-none transition placeholder:text-slate-400 focus:border-emerald-500 focus:ring-3 focus:ring-emerald-500/15"
              @keydown.enter="applySearch"
            >
          </label>
          <button
            type="button"
            class="inline-flex h-8 items-center gap-1.5 rounded-lg bg-emerald-800 px-3 text-[12px] font-semibold text-white shadow-sm transition hover:bg-emerald-900"
            @click="applySearch"
          >
            <Search class="size-3.5" aria-hidden="true" />搜索
          </button>
          <button
            type="button"
            class="inline-flex h-8 items-center gap-1.5 rounded-lg border border-emerald-200 bg-white px-3 text-[12px] font-semibold text-emerald-900 transition hover:bg-emerald-50"
            :disabled="loading"
            @click="loadMappings"
          >
            <RefreshCw class="size-3.5" aria-hidden="true" />刷新
          </button>
          <button
            v-if="canWrite"
            type="button"
            class="inline-flex h-8 items-center gap-1.5 rounded-lg border border-emerald-200 bg-white px-3 text-[12px] font-semibold text-emerald-900 transition hover:bg-emerald-50 disabled:opacity-60"
            :title="factoryId === 'huaxing' ? '可导入下载模板、出货登记、尺码表或排期文件中的「尺码」页' : '可导入下载模板、出货登记或分别标有英寸和厘米的尺码表'"
            :disabled="importingFile || !registrationReady || loadingGenerated"
            @click="fileInput?.click()"
          >
            <Upload class="size-3.5" aria-hidden="true" />{{ importingFile ? '识别中…' : '导入文件' }}
          </button>
          <input v-if="canWrite" ref="fileInput" type="file" accept=".xlsx,.xlsm,.xls" class="hidden" @change="importMappingFile">
          <Popover v-if="canWrite" :open="exportOpen" @update:open="toggleExport">
            <PopoverTrigger as-child>
              <button
                type="button"
                class="inline-flex h-8 items-center gap-1.5 rounded-lg border border-emerald-200 bg-white px-3 text-[12px] font-semibold text-emerald-900 transition hover:bg-emerald-50 focus-visible:outline-2 focus-visible:outline-emerald-600 disabled:opacity-60"
                :disabled="loading || exporting || downloadingTemplate"
              >
                <FileDown class="size-3.5" aria-hidden="true" />{{ exporting ? '导出中…' : '导出文档' }}
                <ChevronDown class="size-3" aria-hidden="true" />
              </button>
            </PopoverTrigger>
            <PopoverContent
              align="end" aria-label="货号映射导出"
              class="w-80 max-w-[calc(100vw-2rem)] space-y-3 rounded-xl border border-emerald-100 bg-white text-[12px]"
            >
              <div class="grid grid-cols-2 gap-2.5">
                <label class="min-w-0 space-y-1 text-slate-600">
                  <span>年份</span>
                  <select v-model="exportYear" class="h-8 w-full rounded-lg border border-emerald-200 bg-white px-2 text-slate-900 focus-visible:outline-2 focus-visible:outline-emerald-600">
                    <option value="">全部年份</option>
                    <option v-for="year in yearOptions" :key="year" :value="year">{{ year }} 年</option>
                  </select>
                </label>
                <label class="min-w-0 space-y-1 text-slate-600">
                  <span>月份</span>
                  <select v-model="exportMonth" class="h-8 w-full rounded-lg border border-emerald-200 bg-white px-2 text-slate-900 focus-visible:outline-2 focus-visible:outline-emerald-600">
                    <option value="">全部月份</option>
                    <option v-for="month in exportMonths" :key="month" :value="month">{{ Number(month) }} 月</option>
                  </select>
                </label>
                <label class="col-span-2 min-w-0 space-y-1 text-slate-600">
                  <span>客户</span>
                  <select v-model="exportCustomer" class="h-8 w-full rounded-lg border border-emerald-200 bg-white px-2 text-slate-900 focus-visible:outline-2 focus-visible:outline-emerald-600">
                    <option value="">全部客户</option>
                    <option v-for="customer in exportCustomers" :key="customer" :value="customer">{{ customer }}</option>
                  </select>
                </label>
              </div>
              <p v-if="appliedKeyword.trim()" class="truncate text-slate-600" :title="appliedKeyword">沿用列表搜索「{{ appliedKeyword.trim() }}」</p>
              <div v-if="exportCatalogError" class="flex flex-wrap items-center gap-2 text-rose-700" role="alert">
                {{ exportCatalogError }}
                <button type="button" class="rounded font-semibold underline focus-visible:outline-2" @click="loadExportCatalog">重试</button>
              </div>
              <p v-else class="text-slate-600" role="status">
                {{ exportCatalogLoading ? '正在读取历年出货登记…' : `筛选结果 ${filteredExportRows.length} 条 · 本厂全部 ${exportRows.length} 条` }}
              </p>
              <div class="flex flex-wrap justify-end gap-2 border-t border-emerald-100 pt-2.5">
                <button
                  type="button" class="h-8 rounded-lg border border-emerald-200 px-2.5 font-semibold text-emerald-900 hover:bg-emerald-50 focus-visible:outline-2 focus-visible:outline-emerald-600 disabled:opacity-50"
                  :disabled="exportCatalogLoading || !exportRows.length || exporting || downloadingTemplate"
                  @click="exportMappingWorkbook('all')"
                >下载全部</button>
                <button
                  type="button" class="h-8 rounded-lg bg-emerald-800 px-2.5 font-semibold text-white hover:bg-emerald-900 focus-visible:outline-2 focus-visible:outline-emerald-600 disabled:opacity-50"
                  :disabled="exportCatalogLoading || !filteredExportRows.length || exporting || downloadingTemplate"
                  @click="exportMappingWorkbook('filtered')"
                >下载筛选结果</button>
              </div>
            </PopoverContent>
          </Popover>
          <a
            :href="codeMappingTemplateUrl"
            :download="templateFilename"
            :aria-disabled="downloadingTemplate || exporting"
            class="inline-flex h-8 items-center gap-1.5 rounded-lg border border-emerald-200 bg-white px-3 text-[12px] font-semibold text-emerald-900 transition hover:bg-emerald-50 focus-visible:outline-2 focus-visible:outline-emerald-600 aria-disabled:opacity-60"
            @click.prevent="downloadTemplate"
          >
            <Download class="size-3.5" aria-hidden="true" />{{ downloadingTemplate ? '正在下载…' : '下载模板' }}
          </a>
          <button
            v-if="canWrite"
            type="button"
            class="inline-flex h-8 items-center gap-1.5 rounded-lg border border-rose-200 bg-white px-3 text-[12px] font-semibold text-rose-600 transition hover:bg-rose-50 disabled:cursor-not-allowed disabled:opacity-40"
            :disabled="!selectedKeys.length"
            @click="deleteSelected"
          >
            <Trash2 class="size-3.5" aria-hidden="true" />删除选中{{ selectedKeys.length ? `（${selectedKeys.length}）` : '' }}
          </button>
          <button
            v-if="canWrite"
            type="button"
            class="inline-flex h-8 items-center gap-1.5 rounded-lg bg-emerald-700 px-3 text-[12px] font-semibold text-white shadow-sm transition hover:bg-emerald-800"
            :disabled="!registrationReady || loadingGenerated"
            @click="openAdd"
          >
            <Plus class="size-3.5" aria-hidden="true" />新增
          </button>
        </div>
      </div>

      <div class="mt-3 flex flex-wrap items-center gap-3">
        <span v-if="loading" class="text-[11px] text-emerald-700">读取中…</span>
        <span class="text-[11px] text-slate-600">客户筛选</span>
        <Select v-model="activeCustomer">
          <SelectTrigger size="sm" aria-label="客户筛选" :title="activeCustomer" class="h-8 w-56 max-w-full border-emerald-200 bg-white text-[12px] text-emerald-900 hover:border-emerald-400">
            <SelectValue>{{ activeCustomer }}</SelectValue>
          </SelectTrigger>
          <SelectContent align="start" aria-label="客户选项" class="max-w-[min(24rem,calc(100vw-2rem))] border border-emerald-100 bg-white">
            <SelectItem v-for="customer in customers" :key="customer" :value="customer" class="whitespace-normal break-words text-[12px]">
              {{ customer }}
            </SelectItem>
          </SelectContent>
        </Select>
        <p v-if="importResult" role="status" class="min-w-0 flex-1 break-words text-xs"
          :class="importResult.warning ? 'text-amber-800' : 'text-emerald-800'">{{ importResult.message }}</p>
      </div>
    </div>

    <ShippingDownloadFeedback v-if="downloadReceipt" :receipt="downloadReceipt.result" :count="downloadReceipt.count" />

    <p class="flex items-start gap-2 rounded-lg border border-emerald-100 bg-emerald-50/70 px-3 py-2 text-[11px] leading-5 text-emerald-900/80">
      <Info class="mt-0.5 size-3.5 shrink-0 text-emerald-700" aria-hidden="true" />
      同厂相同规格只收录一次，保留原备注。客户、国家、箱数或每箱数量不同时分行显示。L、W、H 按英寸输入，长、宽、高按厘米显示。
    </p>

    <div class="overflow-hidden rounded-xl border border-emerald-100/80 bg-gradient-to-b from-white to-emerald-50/40">
      <div class="max-h-[68vh] overflow-auto">
        <table class="w-full min-w-[1360px] border-collapse text-left text-[11px]">
          <thead class="sticky top-0 z-10 bg-emerald-50/95 text-[11px] font-semibold text-emerald-900/75 backdrop-blur-sm">
            <tr>
              <th v-if="canWrite" scope="col" class="w-9 px-2 py-2 text-center">
                <input type="checkbox" aria-label="全选当前页" :checked="allPageSelected" :indeterminate="somePageSelected && !allPageSelected" @change="togglePage">
              </th>
              <th scope="col" class="whitespace-nowrap px-2 py-2">备案货号</th>
              <th scope="col" class="whitespace-nowrap px-2 py-2 text-right">箱数</th>
              <th scope="col" class="whitespace-nowrap px-2 py-2 text-right">数量</th>
              <th v-for="field in dimensionFields" :key="field.rawKey" scope="col" :title="`${field.shortLabel}（inch）`" class="w-16 whitespace-nowrap px-2 py-2 text-center">{{ field.shortLabel }}</th>
              <th scope="col" class="whitespace-nowrap px-2 py-2 text-center">产品名称</th>
              <th scope="col" class="whitespace-nowrap px-2 py-2">玩具类别</th>
              <th scope="col" class="whitespace-nowrap px-2 py-2 text-right">每箱毛重（kg）</th>
              <th scope="col" class="whitespace-nowrap px-2 py-2 text-right">每箱净重（kg）</th>
              <th scope="col" class="whitespace-nowrap px-2 py-2">来源</th>
              <th scope="col" class="whitespace-nowrap px-2 py-2">国家</th>
              <th scope="col" class="whitespace-nowrap px-2 py-2">客户</th>
              <th v-for="field in dimensionFields" :key="`display-${field.key}`" scope="col" class="w-16 whitespace-nowrap px-2 py-2 text-right">{{ field.label }}</th>
              <th scope="col" class="whitespace-nowrap px-2 py-2 text-right">CBM / 体积</th>
              <th scope="col" class="whitespace-nowrap px-2 py-2 text-right">CUFT</th>
              <th scope="col" class="whitespace-nowrap px-2 py-2 text-center">表格</th>
              <th v-if="canWrite" scope="col" class="whitespace-nowrap px-2 py-2 text-right">操作</th>
              <th scope="col" class="whitespace-nowrap px-2 py-2">备注</th>
              <th v-if="canWrite" scope="col" class="whitespace-nowrap px-2 py-2 text-right">删除</th>
            </tr>
          </thead>
          <tbody class="divide-y divide-emerald-50/80">
            <tr v-for="row in pagedRows" :key="row.originalMappingKey || rowKey(row)" class="bg-white/70 hover:bg-emerald-50/50" :class="selectedKeys.includes(rowKey(row)) ? 'bg-emerald-50/70' : ''">
              <td v-if="canWrite" class="px-2 py-2 text-center">
                <input type="checkbox" :aria-label="`选择 ${row.code}`" :checked="selectedKeys.includes(rowKey(row))" @change="toggleRow(row)">
              </td>
              <td class="whitespace-nowrap px-2 py-2 font-semibold tabular-nums text-emerald-800">{{ row.code }}</td>
              <td class="whitespace-nowrap px-2 py-2 text-right tabular-nums text-slate-600">{{ row.cartons || '-' }}</td>
              <td class="whitespace-nowrap px-2 py-2 text-right tabular-nums text-slate-600">{{ row.perCarton }}</td>
              <td v-for="field in dimensionFields" :key="field.rawKey" class="px-2 py-1 text-right">
                <input
                  v-if="canWrite"
                  type="text"
                  inputmode="decimal"
                  :aria-label="`${row.code} ${field.shortLabel}（inch）`"
                  :value="dimensionInputValue(row, field)"
                  placeholder="—"
                  class="h-7 w-14 rounded border border-emerald-100 bg-white px-1 text-right tabular-nums text-slate-700 placeholder:text-slate-400 focus:border-emerald-500 focus:outline-2 focus:outline-emerald-100"
                  @blur="saveDimension(row, field, $event)"
                  @keydown.enter.prevent="($event.currentTarget as HTMLInputElement).blur()"
                  @keydown.esc.prevent="cancelDimension(row, field, $event)"
                >
                <span v-else>{{ dimensionInputValue(row, field) || '-' }}</span>
              </td>
              <td class="max-w-[180px] truncate px-2 py-2 text-slate-700" :title="row.name">{{ row.name || '-' }}</td>
              <td class="whitespace-nowrap px-2 py-1 text-slate-600">
                <ShippingToyCategoryField v-if="canWrite && factoryId === 'huaxing'" mode="mapping" :prefix="`${row.code} `"
                  :model-value="row.category" @update:model-value="saveCategory(row, $event)" />
                <template v-else>{{ row.category }}</template>
              </td>
              <td class="whitespace-nowrap px-2 py-2 text-right tabular-nums text-slate-700">{{ row.gross }}</td>
              <td class="whitespace-nowrap px-2 py-2 text-right tabular-nums text-slate-700">{{ row.net }}</td>
              <td class="whitespace-nowrap px-2 py-2">
                <span class="rounded-full border border-emerald-200 bg-emerald-50 px-1.5 py-0.5 text-[10px] font-medium text-emerald-800">{{ row.source }}</span>
              </td>
              <td class="whitespace-nowrap px-2 py-2 text-slate-700">{{ row.country || '-' }}</td>
              <td class="max-w-[140px] truncate px-2 py-2 text-slate-700" :title="row.customer">{{ row.customer }}</td>
              <td v-for="field in dimensionFields" :key="`display-${field.key}`" class="whitespace-nowrap px-2 py-2 text-right tabular-nums text-slate-700">{{ displayCentimeters(row, field.key) }}</td>
              <td class="whitespace-nowrap px-2 py-2 text-right tabular-nums text-slate-700">{{ formatCbm(row.volume) || '-' }}</td>
              <td class="whitespace-nowrap px-2 py-2 text-right tabular-nums text-slate-700">{{ formatCuft(row.cuft, row.volume) || '-' }}</td>
              <td class="whitespace-nowrap px-2 py-1 text-center">
                <button
                  type="button"
                  aria-haspopup="dialog"
                  :aria-label="`查看 ${row.code} 的表格`"
                  class="rounded px-1.5 py-1 font-semibold text-emerald-700 hover:bg-emerald-50 focus-visible:outline-2 focus-visible:outline-emerald-600"
                  @click="viewedRow = row"
                >查看</button>
              </td>
              <td v-if="canWrite" class="whitespace-nowrap px-2 py-2 text-right">
                <button type="button" class="text-[11px] font-semibold text-emerald-700 hover:text-emerald-900" @click="openEdit(row)">编辑</button>
              </td>
              <td class="max-w-[220px] px-2 py-2">
                <button v-if="canWrite" type="button" class="text-left text-[11px] font-semibold text-emerald-700 hover:text-emerald-900" @click="openNote(row)">
                  {{ row.noteImages?.length || (row.note && row.note !== '-') ? '修改备注' : '添加备注' }}
                </button>
                <span v-if="row.note && row.note !== '-'" class="mt-0.5 block max-w-[200px] truncate text-[10px] text-slate-400">{{ row.note }}</span>
                <span v-if="row.noteImages?.length" class="mt-0.5 block text-[10px] text-slate-400">图片 {{ row.noteImages.length }} 张</span>
              </td>
              <td v-if="canWrite" class="whitespace-nowrap px-2 py-2 text-right">
                <button type="button" class="text-[11px] font-semibold text-rose-500 hover:text-rose-700" @click="deleteRows([rowKey(row)])">删除</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <div v-if="filteredRows.length" class="flex flex-wrap items-center justify-between gap-2 border-t border-emerald-100 px-3 py-2 text-[11px] text-slate-600">
        <span>共 {{ filteredRows.length }} 条，第 {{ page }} / {{ pageCount }} 页</span>
        <div class="flex items-center gap-2">
          <button type="button" class="rounded border border-emerald-200 px-2 py-1 font-semibold text-emerald-800 disabled:opacity-40" :disabled="page <= 1" @click="page = Math.max(1, page - 1)">上一页</button>
          <button type="button" class="rounded border border-emerald-200 px-2 py-1 font-semibold text-emerald-800 disabled:opacity-40" :disabled="page >= pageCount" @click="page = Math.min(pageCount, page + 1)">下一页</button>
        </div>
      </div>
      <p v-if="!filteredRows.length" role="status" class="px-4 py-10 text-center text-[12px] text-slate-500">
        {{ loadError || (loading ? `正在读取${factoryName}的货号映射…` : rows.length ? '没有匹配的货号映射' : `${factoryName}暂无货号映射`) }}
      </p>
    </div>
    <ShippingMappingPreview
      v-if="viewedRow" :row="viewedRow" :factory-id="factoryId"
      @close="viewedRow = null"
    />
    <div v-if="showAdd" class="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4" @click.self="showAdd = false">
      <div class="w-full max-w-lg rounded-xl bg-white p-4 shadow-xl" role="dialog" aria-label="新增货号映射">
        <div class="flex items-center justify-between">
          <h3 class="text-[14px] font-bold text-emerald-950">新增货号映射</h3>
          <button type="button" class="text-slate-400 hover:text-slate-600" @click="showAdd = false">关闭</button>
        </div>
        <p v-if="duplicateWarning" role="alert" class="mt-2 text-xs text-amber-800">{{ duplicateWarning }}</p>
        <div class="mt-3 grid gap-2 sm:grid-cols-2">
          <label class="text-[11px] text-slate-500">备案货号 *<input v-model="addForm.code" class="mt-1 h-8 w-full rounded border border-emerald-200 px-2 text-[12px]"></label>
          <label class="text-[11px] text-slate-500">货名<input v-model="addForm.name" class="mt-1 h-8 w-full rounded border border-emerald-200 px-2 text-[12px]"></label>
          <label class="text-[11px] text-slate-500">客户<input v-model="addForm.customer" class="mt-1 h-8 w-full rounded border border-emerald-200 px-2 text-[12px]"></label>
          <label class="text-[11px] text-slate-500">数量<input v-model="addForm.perCarton" class="mt-1 h-8 w-full rounded border border-emerald-200 px-2 text-[12px]"></label>
          <ShippingToyCategoryField v-if="factoryId === 'huaxing'" v-model="addForm.category" mode="form" />
          <label v-else class="text-[11px] text-slate-500">类别<input v-model="addForm.category" class="mt-1 h-8 w-full rounded border border-emerald-200 px-2 text-[12px]"></label>
          <label class="text-[11px] text-slate-500">港口<input v-model="addForm.port" class="mt-1 h-8 w-full rounded border border-emerald-200 px-2 text-[12px]"></label>
          <label class="text-[11px] text-slate-500">每箱毛重<input v-model="addForm.gross" class="mt-1 h-8 w-full rounded border border-emerald-200 px-2 text-[12px]"></label>
          <label class="text-[11px] text-slate-500">每箱净重<input v-model="addForm.net" class="mt-1 h-8 w-full rounded border border-emerald-200 px-2 text-[12px]"></label>
          <div class="grid grid-cols-3 gap-2 sm:col-span-2">
            <label v-for="field in dimensionFields" :key="field.rawKey" class="text-[11px] text-slate-500">{{ field.shortLabel }}（inch）
              <input :value="dimensionInputValue(addForm, field)" inputmode="decimal" class="mt-1 h-8 w-full rounded border border-emerald-200 px-2 text-[12px]" @input="updateDimension(addForm, field, ($event.target as HTMLInputElement).value)">
            </label>
          </div>
          <p class="text-[10px] text-slate-500 sm:col-span-2">换算：长 {{ addForm.cartonLength || '—' }} cm · 宽 {{ addForm.cartonWidth || '—' }} cm · 高 {{ addForm.cartonHeight || '—' }} cm</p>
          <label class="text-[11px] text-slate-500">CBM / 体积<input :value="addForm.volume" readonly class="mt-1 h-8 w-full rounded border border-emerald-100 bg-slate-50 px-2 text-[12px]"></label><label class="text-[11px] text-slate-500">CUFT<input :value="addForm.cuft" readonly class="mt-1 h-8 w-full rounded border border-emerald-100 bg-slate-50 px-2 text-[12px]"></label><p class="text-[10px] text-slate-500 sm:col-span-2">CBM = 长 × 宽 × 高 ÷ 1,000,000 · CUFT = CBM × 35.34</p>
          <label class="text-[11px] text-slate-500 sm:col-span-2">备注<textarea v-model="addForm.note" rows="3" class="mt-1 w-full rounded border border-emerald-200 px-2 py-1 text-[12px]"></textarea></label>
        </div>
        <div class="mt-4 flex justify-end gap-2">
          <button type="button" class="h-8 rounded-lg border border-emerald-200 px-3 text-[12px] font-semibold text-emerald-800" @click="showAdd = false">取消</button>
          <button type="button" class="h-8 rounded-lg bg-emerald-700 px-4 text-[12px] font-semibold text-white disabled:opacity-60" :disabled="addSaving" @click="saveAdd">保存</button>
        </div>
      </div>
    </div>
    <div v-if="noteRow" class="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4" @click.self="noteRow = null">
      <div class="flex max-h-[90vh] w-full max-w-3xl flex-col rounded-xl bg-white p-4 shadow-xl" role="dialog" aria-label="编辑备注">
        <div class="flex items-center justify-between">
          <div>
            <h3 class="text-[14px] font-bold text-emerald-950">编辑备注</h3>
            <p class="mt-0.5 text-[11px] text-slate-500">{{ noteRow.code }}</p>
          </div>
          <button type="button" class="text-slate-400 hover:text-slate-600" @click="noteRow = null">关闭</button>
        </div>
        <textarea v-model="noteDraft" :rows="noteRows" placeholder="输入备注，可直接 Ctrl+V 粘贴图片" class="mt-3 min-h-[180px] w-full resize-y rounded-lg border border-slate-200 px-3 py-2 text-[12px] leading-6 text-slate-700 outline-none focus:border-slate-400" style="field-sizing: content" @paste="pasteNoteImage"></textarea>
        <div v-if="noteImages.length" class="mt-2 flex flex-wrap gap-2">
          <div v-for="(image, index) in noteImages" :key="index" class="relative">
            <img :src="image" alt="备注图片" class="h-24 w-24 rounded border border-slate-200 object-cover">
            <button type="button" class="absolute -right-1.5 -top-1.5 flex size-5 items-center justify-center rounded-full bg-rose-600 text-[11px] text-white" @click="noteImages.splice(index, 1)">×</button>
          </div>
        </div>
        <div class="mt-3 flex flex-wrap items-center justify-between gap-2">
          <div class="flex items-center gap-2">
            <button type="button" class="h-8 rounded-lg border border-slate-200 px-3 text-[12px] font-semibold text-slate-700" @click="noteFileInput?.click()">导入图片</button>
            <span class="text-[10px] text-slate-400">或粘贴图片到备注框</span>
            <input ref="noteFileInput" type="file" accept="image/*" multiple class="hidden" @change="importNoteImage">
          </div>
          <div class="flex gap-2">
            <button type="button" class="h-8 rounded-lg border border-slate-200 px-3 text-[12px] font-semibold text-slate-600" @click="noteRow = null">取消</button>
            <button type="button" class="h-8 rounded-lg bg-emerald-700 px-4 text-[12px] font-semibold text-white" @click="saveNote">保存备注</button>
          </div>
        </div>
      </div>
    </div>
    <div v-if="showEdit" class="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4" @click.self="showEdit = false">
      <div class="w-full max-w-lg rounded-xl bg-white p-4 shadow-xl" role="dialog" aria-label="编辑货号映射">
        <div class="flex items-center justify-between">
          <h3 class="text-[14px] font-bold text-emerald-950">编辑货号映射</h3>
          <button type="button" class="text-slate-400 hover:text-slate-600" @click="showEdit = false">关闭</button>
        </div>
        <p v-if="duplicateWarning" role="alert" class="mt-2 text-xs text-amber-800">{{ duplicateWarning }}</p>
        <p class="mt-1 text-[11px] text-slate-500">保存后会覆盖当前行的映射值，并用于后续导出。</p>
        <div class="mt-3 grid gap-2 sm:grid-cols-2">
          <label class="text-[11px] text-slate-500">备案货号 *<input v-model="editForm.code" class="mt-1 h-8 w-full rounded border border-emerald-200 px-2 text-[12px]"></label>
          <label class="text-[11px] text-slate-500">货名<input v-model="editForm.name" class="mt-1 h-8 w-full rounded border border-emerald-200 px-2 text-[12px]"></label>
          <label class="text-[11px] text-slate-500">客户<input v-model="editForm.customer" class="mt-1 h-8 w-full rounded border border-emerald-200 px-2 text-[12px]"></label>
          <label class="text-[11px] text-slate-500">数量<input v-model="editForm.perCarton" class="mt-1 h-8 w-full rounded border border-emerald-200 px-2 text-[12px]"></label>
          <ShippingToyCategoryField v-if="factoryId === 'huaxing'" v-model="editForm.category" mode="form" />
          <label v-else class="text-[11px] text-slate-500">类别<input v-model="editForm.category" class="mt-1 h-8 w-full rounded border border-emerald-200 px-2 text-[12px]"></label>
          <label class="text-[11px] text-slate-500">港口<input v-model="editForm.port" class="mt-1 h-8 w-full rounded border border-emerald-200 px-2 text-[12px]"></label>
          <label class="text-[11px] text-slate-500">每箱毛重<input v-model="editForm.gross" class="mt-1 h-8 w-full rounded border border-emerald-200 px-2 text-[12px]"></label>
          <label class="text-[11px] text-slate-500">每箱净重<input v-model="editForm.net" class="mt-1 h-8 w-full rounded border border-emerald-200 px-2 text-[12px]"></label>
          <div class="grid grid-cols-3 gap-2 sm:col-span-2">
            <label v-for="field in dimensionFields" :key="field.rawKey" class="text-[11px] text-slate-500">{{ field.shortLabel }}（inch）
              <input :value="dimensionInputValue(editForm, field)" inputmode="decimal" class="mt-1 h-8 w-full rounded border border-emerald-200 px-2 text-[12px]" @input="updateDimension(editForm, field, ($event.target as HTMLInputElement).value)">
            </label>
          </div>
          <p class="text-[10px] text-slate-500 sm:col-span-2">换算：长 {{ displayCentimeters(editForm, 'cartonLength') }} cm · 宽 {{ displayCentimeters(editForm, 'cartonWidth') }} cm · 高 {{ displayCentimeters(editForm, 'cartonHeight') }} cm</p>
          <label class="text-[11px] text-slate-500">CBM / 体积<input :value="editForm.volume" readonly class="mt-1 h-8 w-full rounded border border-emerald-100 bg-slate-50 px-2 text-[12px]"></label><label class="text-[11px] text-slate-500">CUFT<input :value="editForm.cuft" readonly class="mt-1 h-8 w-full rounded border border-emerald-100 bg-slate-50 px-2 text-[12px]"></label><p class="text-[10px] text-slate-500 sm:col-span-2">CBM = 长 × 宽 × 高 ÷ 1,000,000 · CUFT = CBM × 35.34</p>
          <label class="text-[11px] text-slate-500 sm:col-span-2">备注<textarea v-model="editForm.note" rows="3" class="mt-1 w-full rounded border border-emerald-200 px-2 py-1 text-[12px]"></textarea></label>
        </div>
        <div class="mt-4 flex justify-end gap-2">
          <button type="button" class="h-8 rounded-lg border border-emerald-200 px-3 text-[12px] font-semibold text-emerald-800" @click="showEdit = false">取消</button>
          <button type="button" class="h-8 rounded-lg bg-emerald-700 px-4 text-[12px] font-semibold text-white" @click="saveEdit">保存</button>
        </div>
      </div>
    </div>
  </section>
</template>
