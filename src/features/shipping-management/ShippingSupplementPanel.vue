<script setup lang="ts">
import { factoryAttribution } from './factoryAttribution'
import { useShippingWorkbookPreview } from './useShippingWorkbookPreview'
import ShippingSpacerButton from './ShippingSpacerButton.vue'
import ShippingExportRenameAction from './ShippingExportRenameAction.vue'
import { newId } from './ids'
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { Check, ChevronDown, Download, Plus, Trash2 } from '@lucide/vue'
import { isAxiosError } from 'axios'
import { getApiErrorMessage, getApiErrorMessageAsync } from '@/lib/http'
import { shippingHistoryDownloadUrl } from '@/api/shippingDownload'
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuGroup, DropdownMenuItem, DropdownMenuLabel, DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import {
  draftSupplementSheet,
  exportSupplementSheet,
  deleteGeneratedDoc,
  downloadGeneratedDocAttachment,
  importSupplementTruckSource,
  listSupplementTruckSources,
  lookupSupplementPurchaseOrders,
  getLoadingSheet,
  getGeneratedDoc,
  listGeneratedDocs,
  listLoadingSheets,
  previewGeneratedDoc,
  updateGeneratedDocHeader,
  type GeneratedDoc,
  type LoadingSheetRecord,
  type SupplementDraft,
  type SupplementLine,
  type SupplementTruckSource,
} from '@/api/shippingMail'
import type { LoadingSheetDetail } from '@/api/shippingMail'
import { filingCodeFilename } from './contracts'
import { downloadBlob, validateShippingDownload } from './downloadBlob'
import { useShippingHistoryDownload } from './useShippingHistoryDownload'
import { shipmentLineCbm, shippingNumber } from './shipmentNumbers'
import ShippingWorkbookPreviewModal from './ShippingWorkbookPreviewModal.vue'

const props = defineProps<{ factoryId: string; canRename?: boolean }>()
const emit = defineEmits<{ notify: [message: string]; back: [] }>()

const sheets = ref<LoadingSheetRecord[]>([])
const truckSheets = ref<SupplementTruckSource[]>([])
const sourceListError = ref('')
let importVersion = 0
let historyLoadRequest = 0
let importedSource = ''
const LAST_TASK_KEY = `shipping-supplement-last-task:${props.factoryId}`
const LAST_SOURCE_KEY = `shipping-supplement-last-source:${props.factoryId}`
const selectedSheetId = ref('')
const sheetSearch = ref('')
const generatedDocs = ref<GeneratedDoc[]>([])
const generatedSearch = ref('')
const generatedViewed = ref<Record<string, string>>({})
const generatedDeleteArmed = ref(false)
const selectedGenerated = ref<string[]>([])
const draft = ref<SupplementDraft | null>(null)
const importedDocId = ref('')
const filenameEdited = ref(false)
const lastLine = computed(() => draft.value?.lines.at(-1))
const loading = ref(false)
const exporting = ref(false)
const message = ref('')
const { preview, showPreview, closePreview } = useShippingWorkbookPreview<GeneratedDoc>(() => props.factoryId)
const historyBusy = ref(false)
const historyMessage = ref('')
const historyLoadError = ref('')
const { href: downloadHref, prepareDownload } = useShippingHistoryDownload('generated', () => props.factoryId)

const sourceGroups = computed(() => {
  const cabinets = sheets.value.map(sheet => ({
    key: `dk:${sheet.id}`, filename: sheet.filename, created: sheet.createdAt || '',
    codes: [sheet.contractNo, ...(sheet.filingCodes ?? []), sheet.soNo], detail: sheet.contractNo,
  }))
  const trucks = truckSheets.value.map(sheet => ({
    key: `truck:${sheet.id}`, kind: sheet.kind, filename: sheet.filename, created: sheet.createdAt,
    codes: [...sheet.contractNos, ...sheet.filingCodes, ...sheet.soNos, sheet.vehicle],
    detail: sheet.contractNos[0] || sheet.soNos[0] || sheet.vehicle,
  }))
  return [
    { type: 'dk', label: 'DK柜货单', options: cabinets },
    { type: 'truck', label: 'SO 出货单 · W217 车', options: trucks.filter(sheet => sheet.kind === 'w217') },
    { type: 'truck', label: '车的出货单 · 盐田散货 W 柜', options: trucks.filter(sheet => sheet.kind === 'bulk') },
  ]
})

const selectedSource = computed(() => sourceGroups.value.flatMap(group => group.options)
  .find(sheet => sheet.key === selectedSheetId.value))

const sourceMenus = computed(() => {
  const query = sheetSearch.value.trim().toLowerCase()
  return [{ type: 'dk', label: 'DK柜货单' }, { type: 'truck', label: 'W柜单' }].map(menu => ({
    ...menu,
    groups: sourceGroups.value.filter(group => group.type === menu.type).map(group => ({
      ...group, options: group.options.filter(sheet => [sheet.filename, ...sheet.codes].join(' ').toLowerCase().includes(query)),
    })).filter(group => group.options.length),
  }))
})

const filteredGenerated = computed(() => {
  const query = generatedSearch.value.trim().toLowerCase()
  return query ? generatedDocs.value.filter((doc) => doc.filename.toLowerCase().includes(query)) : generatedDocs.value
})

function currentSupplement(doc: GeneratedDoc) {
  if (importedDocId.value) return importedDocId.value === doc.id
  return Boolean(doc.task_id && draft.value?.taskId === doc.task_id)
}

function restoreSourceName(next: SupplementDraft) {
  importedDocId.value = ''
  filenameEdited.value = false
  const saved = next.taskId ? generatedDocs.value.find(doc => doc.task_id === next.taskId) : undefined
  if (saved?.filename_override) next.header.filenameOverride = saved.filename_override
}

function containerKey(value: string) {
  return String(value || '').replace(/\s+/g, '').toUpperCase()
}

const containerFields = [
  { key: 'containerNo', label: '柜号', width: 'w-24' },
  { key: 'sealNo', label: '封条号', width: 'w-24' },
  { key: 'size', label: '柜型', width: 'w-14' },
] as const
type DetailField = typeof containerFields[number]['key'] | 'booking'
const shipmentCell = 'border border-emerald-100 bg-white text-center align-middle text-black'
const shipmentInput = 'h-7 bg-transparent px-1 text-center focus-visible:outline focus-visible:outline-1 focus-visible:outline-emerald-600'

const detailSpans = computed(() => {
  const lines = draft.value?.lines ?? []
  const keys = lines.map(line => containerKey(line.containerNo))
  const multipleContainers = new Set(keys.filter(Boolean)).size > 1
  const spans: Record<DetailField, number[]> = { containerNo: [], sealNo: [], size: [], booking: [] }
  for (const field of ['containerNo', 'sealNo', 'size', 'booking'] as const) {
    const values = field === 'containerNo' ? keys : lines.map(line => String(line[field] ?? '').trim())
    for (let start = 0; start < lines.length;) {
      const key = keys[start]
      let end = start + 1
      while ((key || !multipleContainers) && end < lines.length && !lines[end - 1]?.blankAfter
        && keys[end] === key && values[end] === values[start]) end++
      spans[field][start] = end - start
      start = end
    }
  }
  return spans
})

const weightKeys = computed(() => {
  const keys = (draft.value?.lines ?? []).map(line => containerKey(line.containerNo))
  const named = new Set(keys.filter(Boolean))
  const fallback = named.size === 1 ? [...named][0]! : ''
  return keys.map(key => key || fallback)
})

const containerWeights = computed(() => {
  const groups = new Map<string, number[]>()
  for (const [index, key] of weightKeys.value.entries()) {
    const indices = groups.get(key) ?? []
    indices.push(index)
    groups.set(key, indices)
  }
  const lines = draft.value?.lines ?? []
  const stored = draft.value?.header.containerTares ?? {}
  return new Map([...groups].map(([key, indices]) => {
    const legacy = new Set(indices.map(index => shippingNumber(lines[index]?.tare))
      .filter((value): value is number => value !== null && value > 0))
    const provided = Object.hasOwn(stored, key)
      ? shippingNumber(stored[key])
      : legacy.size === 1 ? [...legacy][0]! : null
    const assignable = Boolean(key) || groups.size === 1
    const tare = assignable && provided !== null && provided > 0 ? provided : null
    const gross = indices.map(index => shippingNumber(lines[index]?.gw))
    const vgm = tare !== null && gross.every((weight): weight is number => weight !== null && weight >= 0)
      ? tare + gross.reduce((sum, weight) => sum + weight, 0)
      : null
    return [key, { first: indices[0], tare, vgm, assignable, conflicting: !Object.hasOwn(stored, key) && legacy.size > 1 }] as const
  }))
})

const weightCells = computed(() => {
  const keys = weightKeys.value
  const lines = draft.value?.lines ?? []
  const cells: Array<{ key: string; span: number; showValues: boolean } | undefined> = []
  for (let start = 0; start < keys.length;) {
    const key = keys[start]!
    let end = start + 1
    while (end < keys.length && keys[end] === key && !lines[end - 1]?.blankAfter) end++
    cells[start] = { key, span: end - start, showValues: containerWeights.value.get(key)?.first === start }
    start = end
  }
  return cells
})

function setTare(key: string, event: Event) {
  if (!draft.value) return
  const value = shippingNumber((event.target as HTMLInputElement).value)
  const header = draft.value.header
  header.containerTares = { ...header.containerTares, [key]: value !== null && value > 0 ? value : null }
}

function updateDetailField(field: DetailField, index: number, event: Event) {
  const span = detailSpans.value[field][index] ?? 1
  const lines = draft.value?.lines.slice(index, index + span) ?? []
  const value = (event.target as HTMLInputElement).value
  if (field === 'containerNo') updateContainerNo(lines, index, value)
  else for (const line of lines) line[field] = value
}

function updateContainerNo(lines: SupplementLine[], index: number, value: string) {
  const header = draft.value?.header
  const previous = weightKeys.value[index] ?? ''
  const previousWeight = containerWeights.value.get(previous)
  for (const line of lines) line.containerNo = value
  const next = weightKeys.value[index] ?? ''
  const stored = header?.containerTares
  if (previous !== next && previousWeight && !previousWeight.assignable) {
    for (const line of lines) line.tare = null
    return
  }
  if (header && previous && previous !== next) {
    if (previousWeight?.tare != null && !Object.hasOwn(stored ?? {}, previous)) {
      header.containerTares = { ...stored, [previous]: previousWeight.tare }
    }
    for (const line of lines) line.tare = null
    return
  }
  if (header && stored && previous === '' && next && !weightKeys.value.includes(previous)
    && Object.hasOwn(stored, previous) && !Object.hasOwn(stored, next)) {
    header.containerTares = { ...stored, [next]: stored[previous] ?? null }
    delete header.containerTares[previous]
  }
}

const weightFormat = new Intl.NumberFormat('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })

function formatWeight(value?: number | null) {
  return value == null ? '' : weightFormat.format(Number(value.toFixed(9)))
}

const totals = computed(() => {
  const sum = (key: keyof SupplementLine) => (draft.value?.lines ?? [])
    .reduce((total, line) => total + (Number(line[key]) || 0), 0)
  const weights = [...containerWeights.value.values()]
  const tare = weights.length > 0 && weights.every(weight => weight.tare !== null)
    ? weights.reduce((total, weight) => total + (weight.tare ?? 0), 0) : null
  return { ctns: sum('ctns'), pallet: sum('pallet'), qty: sum('qty'), cbm: sum('cbm'), gw: sum('gw'), tare }
})

const summary = computed(() => {
  const map = new Map<string, { itemNo: string; salesConf: string; pcs: number; ctns: number }>()
  for (const line of draft.value?.lines ?? []) {
    const key = JSON.stringify([line.itemNo, line.salesConf])
    const entry = map.get(key) ?? { itemNo: line.itemNo, salesConf: line.salesConf, pcs: 0, ctns: 0 }
    entry.pcs += Number(line.qty) || 0
    entry.ctns += Number(line.ctns) || 0
    map.set(key, entry)
  }
  return [...map.values()]
})

async function loadSheets() {
  const [cabinets, trucks] = await Promise.allSettled([
    listLoadingSheets(props.factoryId, 'dk'), listSupplementTruckSources(props.factoryId),
  ])
  const errors = []
  if (cabinets.status === 'fulfilled') {
    sheets.value = [...cabinets.value].sort((a, b) => String(b.createdAt || '').localeCompare(String(a.createdAt || '')))
  } else errors.push(`读取柜货单失败：${getApiErrorMessage(cabinets.reason)}`)
  if (trucks.status === 'fulfilled') truckSheets.value = trucks.value
  else errors.push(`读取 W 柜出货单失败：${getApiErrorMessage(trucks.reason)}`)
  sourceListError.value = errors.join('；')
}

function generatedKey(id: string) {
  return `supplement-generated-viewed:${props.factoryId}:${id}`
}

function isGeneratedUnread(doc: GeneratedDoc) {
  return generatedViewed.value[doc.id] !== doc.created_at
}

function markGeneratedViewed(doc: GeneratedDoc) {
  generatedViewed.value = { ...generatedViewed.value, [doc.id]: doc.created_at }
  try { window.localStorage.setItem(generatedKey(doc.id), doc.created_at) }
  catch { /* Keep the in-memory read state when storage is unavailable. */ }
}

async function loadGeneratedDocs() {
  const request = ++historyLoadRequest
  historyLoadError.value = ''
  try {
    const records = await listGeneratedDocs(props.factoryId, 'supplement')
    if (request !== historyLoadRequest) return
    generatedDocs.value = records
    const current = records.find(currentSupplement)
    if (draft.value && current && !filenameEdited.value) {
      draft.value.header.filenameOverride = current.filename_override || ''
    }
    selectedGenerated.value = selectedGenerated.value.filter((id) => generatedDocs.value.some((doc) => doc.id === id))
  } catch (error) {
    if (request === historyLoadRequest) historyLoadError.value = `读取补料单记录失败：${getApiErrorMessage(error)}`
    return
  }
  try {
    const cutoff = Date.now() - 30 * 60 * 1000
    for (const doc of generatedDocs.value) {
      if (!window.localStorage.getItem(generatedKey(doc.id)) && Date.parse(doc.created_at || '') < cutoff) {
        window.localStorage.setItem(generatedKey(doc.id), doc.created_at)
      }
    }
    generatedViewed.value = Object.fromEntries(generatedDocs.value.map((doc) => [doc.id, window.localStorage.getItem(generatedKey(doc.id)) || '']))
  } catch {
    // Keep the download records available when the browser blocks read-history storage.
  }
}

function toggleGenerated(doc: GeneratedDoc) {
  selectedGenerated.value = selectedGenerated.value.includes(doc.id)
    ? selectedGenerated.value.filter((id) => id !== doc.id)
    : [...selectedGenerated.value, doc.id]
}

async function removeSelectedGenerated() {
  if (!selectedGenerated.value.length) return
  for (const id of [...selectedGenerated.value]) {
    try { await deleteGeneratedDoc(props.factoryId, id) } catch { /* continue */ }
  }
  selectedGenerated.value = []
  await loadGeneratedDocs()
}

async function removeAllGenerated() {
  if (!generatedDocs.value.length) return
  if (!generatedDeleteArmed.value) {
    generatedDeleteArmed.value = true
    window.setTimeout(() => { generatedDeleteArmed.value = false }, 5000)
    return
  }
  for (const doc of [...generatedDocs.value]) {
    try { await deleteGeneratedDoc(props.factoryId, doc.id) } catch { /* continue */ }
  }
  generatedDeleteArmed.value = false
  await loadGeneratedDocs()
}

async function importGenerated(doc: GeneratedDoc) {
  const version = ++importVersion
  loading.value = true
  try {
    const detail = await getGeneratedDoc(props.factoryId, doc.id)
    if (version !== importVersion) return
    importedDocId.value = doc.id
    filenameEdited.value = false
    selectedSheetId.value = importedSource
    const lines = (detail.lines as Array<Record<string, unknown>>).map(line => ({
      ...line,
      id: String(line.id || newId()),
    })) as unknown as SupplementLine[]
    draft.value = {
      sourceFactoryId: detail.sourceFactoryId || props.factoryId,
      taskId: String(detail.task_id || ''),
      header: detail.header as unknown as SupplementDraft['header'],
      lines: lines.length ? lines : [],
      totals: {},
    }
    message.value = `已导入 ${detail.filename || doc.filename}，可修改后重新导出覆盖。`
    emit('notify', message.value)
  } catch (error) {
    if (version === importVersion) {
      selectedSheetId.value = importedSource
      message.value = `导入失败：${getApiErrorMessage(error)}`
    }
  } finally {
    if (version === importVersion) loading.value = false
  }
}

function renamedSupplement(doc: GeneratedDoc, filename: string) {
  historyLoadRequest++
  const record = generatedDocs.value.find(item => item.id === doc.id)
  const stem = filename.replace(/\.xlsx$/i, '')
  if (record) {
    record.filename = filename
    record.filename_override = stem
  }
  if (draft.value && currentSupplement(doc)) {
    draft.value.header.filenameOverride = stem
    filenameEdited.value = false
    message.value = ''
  }
  downloadHref.value = ''
  historyMessage.value = `已改名为 ${filename}`
  emit('notify', historyMessage.value)
}

async function downloadGenerated(doc: GeneratedDoc) {
  if (historyBusy.value) return
  const { factoryId, isCurrent } = prepareDownload(doc.id)
  historyBusy.value = true
  historyMessage.value = `正在下载 ${doc.filename}…`
  try {
    const { blob, filename } = await downloadGeneratedDocAttachment(factoryId, doc.id)
    if (!isCurrent()) return
    historyMessage.value = await downloadBlob(blob, filename || doc.filename, 'supplement', factoryId, isCurrent)
    if (isCurrent()) emit('notify', historyMessage.value)
  } catch (error) {
    historyMessage.value = `下载失败：${await getApiErrorMessageAsync(error)}`
  } finally {
    if (!isCurrent()) historyMessage.value = ''
    historyBusy.value = false
  }
}

function openGenerated(doc: GeneratedDoc) {
  if (historyBusy.value) return
  historyMessage.value = ''
  downloadHref.value = ''
  return showPreview(doc, doc.filename, () => previewGeneratedDoc(props.factoryId, doc.id), () => markGeneratedViewed(doc))
}

async function removeGenerated(doc: GeneratedDoc) {
  try {
    await deleteGeneratedDoc(props.factoryId, doc.id)
    await loadGeneratedDocs()
  } catch (error) {
    message.value = `删除失败：${getApiErrorMessage(error)}`
  }
}

async function loadSheet(key: string) {
  selectedSheetId.value = key
  const version = ++importVersion
  message.value = ''
  loading.value = true
  try {
    const id = key.slice(key.indexOf(':') + 1)
    const next = key.startsWith('dk:')
      ? await importCabinet(await getLoadingSheet(props.factoryId, id))
      : await importSupplementTruckSource(props.factoryId, id)
    if (version !== importVersion) return
    const poWarning = await fillMissingPurchaseOrders(next)
    if (version !== importVersion) return
    restoreSourceName(next)
    draft.value = { ...next, sourceFactoryId: next.sourceFactoryId || props.factoryId }
    message.value = poWarning
    importedSource = key
    try { window.localStorage.setItem(LAST_SOURCE_KEY, key) }
    catch { /* The current form still retains the imported source. */ }
    emit('notify', `已从 ${selectedSource.value?.filename || '出货单'} 导入补料单。`)
  } catch (error) {
    if (version !== importVersion) return
    selectedSheetId.value = importedSource
    message.value = `导入出货单失败：${getApiErrorMessage(error)}`
    if (isAxiosError(error) && [404, 409].includes(error.response?.status ?? 0)) await loadSheets()
  } finally {
    if (version === importVersion) loading.value = false
  }
}

function shipmentPair(contract: string | undefined, filingCode: string | undefined): [string, string] {
  return [String(contract ?? '').trim().toLowerCase(), String(filingCode ?? '').trim().toLowerCase()]
}

async function fillMissingPurchaseOrders(source: SupplementDraft) {
  const byPair = new Map<string, { pair: [string, string]; missing: SupplementLine[]; known: Set<string> }>()
  for (const [index, line] of source.lines.entries()) {
    const sourcePair = source.purchaseOrderPairs?.[index]
    if (!sourcePair) continue
    const pair = shipmentPair(...sourcePair)
    if (!pair.every(Boolean)) continue
    const key = JSON.stringify(pair)
    const group = byPair.get(key) ?? { pair, missing: [], known: new Set<string>() }
    const po = String(line.po ?? '').trim()
    if (po) group.known.add(po)
    else group.missing.push(line)
    byPair.set(key, group)
  }
  const groups = [...byPair.values()].filter(group => group.missing.length && group.known.size <= 1)
  if (!groups.length) return ''

  try {
    const purchaseOrders = await lookupSupplementPurchaseOrders(props.factoryId, groups.map(group => group.pair))
    for (const [index, group] of groups.entries()) {
      const po = purchaseOrders[index]
      if (po && (!group.known.size || group.known.has(po))) {
        for (const line of group.missing) line.po = po
      }
    }
    return ''
  } catch (error) {
    return `工厂排期 PO 回填失败：${getApiErrorMessage(error)}`
  }
}

async function importCabinet(detail: LoadingSheetDetail) {
  if (detail.sourceFactoryId && detail.sourceFactoryId !== props.factoryId) throw new Error('请重新选择本厂柜货单')
  if (!detail.task_id) throw new Error('该柜货单没有关联船务排期，无法导入')
  const base = await draftSupplementSheet(props.factoryId, detail.task_id)
  base.header.to = detail.header.consignee || base.header.to
  base.header.vessel = detail.header.vessel || base.header.vessel
  base.header.portOfLoading = detail.header.originPort || base.header.portOfLoading
  base.header.portOfDischarge = detail.header.destinationCountry || base.header.portOfDischarge
  const exportCountry = String(detail.header.destinationCountry || '').trim()
  // DK prints the market in the workbook. Keep the customer separately for automatic filenames.
  const brands = new Set(detail.lines.map(line => line.brand?.trim()).filter(Boolean))
  base.header.brandName = detail.header.brandNote?.trim() || (brands.size === 1 ? [...brands][0] : '')
    || base.header.brandName || base.header.customerMarket
  const sourceSo = detail.header.soNo?.trim() || ''
  base.header.bookingNo = detail.header.bookingNo?.trim()
    || (sourceSo === base.header.sourceSoNo ? base.header.bookingNo : '') || sourceSo
  base.header.sourceSoNo = sourceSo
  if (exportCountry) base.header.customerMarket = exportCountry
  base.header.etd = detail.sheetDate || base.header.etd
  base.header.date = detail.sheetDate || base.header.date
  const savedTare = shippingNumber(String(detail.header.tareWeight || '').replaceAll(',', '').replace(/\s*kgs?\.?\s*$/i, '').trim())
  if (savedTare !== null && savedTare > 0) {
    base.header.containerTares = { [containerKey(detail.header.containerNo)]: savedTare }
  }
  const contracts = [...new Set([
    String(detail.header.contractNo || '').trim(),
    ...(detail.lines ?? []).map((line) => String(line.contract || '').trim()),
  ].filter(Boolean))]
  if (contracts.length) base.header.invoice = contracts.join(' / ')
  const headerPair = shipmentPair(detail.header.contractNo, detail.header.filingCode)
  const headerPo = String(detail.header.poNo ?? '').trim() || String(detail.header.cartonMark ?? '').trim()
  const sourcePairs = detail.lines.map(line => shipmentPair(line.contract, line.filingCode))
  const matchesHeader = (pair: [string, string]) => headerPair.every(Boolean)
    && headerPair[0] === pair[0] && headerPair[1] === pair[1]
  const contradictsHeader = detail.lines.some((line, index) => {
    const linePo = String(line.cartonMark ?? '').trim()
    return linePo && linePo !== headerPo && matchesHeader(sourcePairs[index]!)
  })
  base.purchaseOrderPairs = sourcePairs
  base.lines = detail.lines.map((line, index) => {
    const cbm = shipmentLineCbm(line)
    const pair = sourcePairs[index]!
    const matchingHeaderPo = !contradictsHeader && matchesHeader(pair) ? headerPo : ''
    return {
      ...factoryAttribution(line),
      id: newId(),
      blankAfter: line.blankAfter,
      mixNo: '',
      containerNo: detail.header.containerNo || '',
      sealNo: detail.header.sealNo || '',
      size: detail.header.containerType || '',
      itemNo: line.filingCode || line.declareCode || '',
      description: line.description || '',
      salesConf: line.contract || '',
      po: String(line.cartonMark ?? '').trim() || matchingHeaderPo,
      ctns: line.cartons ?? null,
      pallet: '',
      qty: line.quantity ?? null,
      booking: detail.header.soNo || '',
      deliveryDate: detail.sheetDate || '',
      cbmPerCarton: cbm !== null && line.cartons ? cbm / Number(line.cartons) : null,
      cbm,
      gwPerCarton: line.grossWeight && line.cartons ? Number(line.grossWeight) / Number(line.cartons) : null,
      gw: line.grossWeight ?? null,
      pack: line.coefficient != null ? String(line.coefficient) : '',
      tare: null,
      vgm: null,
    }
  })
  return base
}

function updateCartonTotals(line: SupplementLine) {
  const cartons = shippingNumber(line.ctns)
  if (line.cbmPerCarton != null) {
    line.cbm = cartons === null ? null : Math.round(cartons * line.cbmPerCarton * 1000) / 1000
  }
  if (line.gwPerCarton != null) {
    line.gw = cartons === null ? null : Math.round(cartons * line.gwPerCarton * 1000) / 1000
  }
}

function addLine() {
  if (!draft.value) return
  const previous = draft.value.lines.at(-1)
  draft.value.lines.push({
    id: newId(), mixNo: '', containerNo: previous?.containerNo ?? '', sealNo: previous?.sealNo ?? '', size: previous?.size ?? '',
    itemNo: '', description: '', salesConf: '', po: '', ctns: null, pallet: '', qty: null,
    booking: previous?.blankAfter ? '' : previous?.booking ?? '', deliveryDate: '',
    cbmPerCarton: null, cbm: null, gwPerCarton: null, gw: null,
    pack: '', tare: null, vgm: null,
  })
}

async function download() {
  if (!draft.value || exporting.value || historyBusy.value) return
  const { factoryId, isCurrent } = prepareDownload()
  const customName = draft.value.header.filenameOverride?.trim().replace(/(?:\.xlsx?)+$/i, '')
  const fallbackName = customName ? `${customName}.xlsx` : filingCodeFilename(draft.value.lines, '.xlsx', '补料单')
  exporting.value = true
  message.value = ''
  historyMessage.value = ''
  let historyRefresh: Promise<void> | undefined
  try {
    const containerTares = Object.fromEntries([...containerWeights.value].map(([key, weight]) => [key, weight.tare]))
    const header = { ...draft.value.header, containerTares }
    if (!filenameEdited.value) delete header.filenameOverride
    const { blob, filename } = await exportSupplementSheet(factoryId, { ...draft.value, header })
    if (!isCurrent()) return
    validateShippingDownload(blob)
    filenameEdited.value = false
    historyRefresh = loadGeneratedDocs()
    message.value = await downloadBlob(blob, filename || fallbackName, 'supplement', factoryId, isCurrent)
    if (isCurrent()) emit('notify', message.value)
  } catch (error) {
    if (isCurrent()) {
      const detail = await getApiErrorMessageAsync(error)
      message.value = historyRefresh
        ? `补料单已生成，本地保存失败：${detail}。可从「已生成补料单」重新下载。`
        : `导出失败：${detail}`
    }
  } finally {
    await historyRefresh
    exporting.value = false
  }
}

onMounted(async () => {
  await Promise.all([loadSheets(), loadGeneratedDocs()])
  if (importVersion) return
  let source: string | null
  let lastTask: string | null
  try {
    source = window.localStorage.getItem(LAST_SOURCE_KEY)
    lastTask = window.localStorage.getItem(LAST_TASK_KEY)
  } catch {
    return
  }
  if (source) {
    if (sourceGroups.value.some(group => group.options.some(sheet => sheet.key === source))) {
      await loadSheet(source)
    }
    return
  }
  if (!lastTask) return
  const version = ++importVersion
  loading.value = true
  try {
    const previous = await draftSupplementSheet(props.factoryId, lastTask)
    if (version === importVersion) {
      restoreSourceName(previous)
      draft.value = previous
    }
  } catch (error) {
    if (version === importVersion) message.value = `生成补料单失败：${getApiErrorMessage(error)}`
  } finally {
    if (version === importVersion) loading.value = false
  }
})
onBeforeUnmount(() => {
  importVersion++
  historyLoadRequest++
})
</script>

<template>
  <section class="space-y-4" aria-label="补料单">
    <div class="rounded-xl border border-emerald-100/80 bg-gradient-to-b from-white to-emerald-50/50 p-4">
      <div class="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h2 class="text-[16px] font-bold text-emerald-950">补料单 / SHIPMENT ADVICE</h2>
          <p class="mt-0.5 text-[11px] text-slate-500">选择已导出的柜货单或 W 柜出货单，核对明细后导出补料单。</p>
        </div>
        <div class="flex items-center gap-3">
          <button type="button" class="text-[13px] font-semibold text-emerald-800 hover:underline" @click="emit('back')">← 返回工厂排期单</button>
        </div>
      </div>
      <div class="mt-3 flex flex-wrap items-center gap-2">
        <input v-model="sheetSearch" type="search" placeholder="搜索合同号 / 备案货号" class="h-9 w-36 rounded-lg border border-emerald-200 px-2 text-[11px]">
        <DropdownMenu v-for="menu in sourceMenus" :key="menu.type" :modal="false">
          <DropdownMenuTrigger
            :aria-label="menu.label" :disabled="exporting"
            class="inline-flex h-9 max-w-full items-center gap-2 rounded-lg border border-emerald-200 bg-white px-3 text-xs font-semibold text-emerald-900 hover:bg-emerald-50 focus-visible:outline-2 focus-visible:outline-emerald-600 data-[state=open]:bg-emerald-50"
          >
            <span class="shrink-0">{{ menu.label }}</span>
            <span v-if="selectedSource?.key.startsWith(menu.type + ':')" class="max-w-32 truncate text-[11px] font-normal">{{ selectedSource.filename }}</span>
            <ChevronDown aria-hidden="true" class="size-3.5 shrink-0" />
          </DropdownMenuTrigger>
          <DropdownMenuContent align="start" :collision-padding="8" :aria-label="menu.label" class="w-80 max-w-[calc(100vw-1rem)] border border-emerald-100 bg-white">
            <DropdownMenuGroup v-for="group in menu.groups" :key="group.label" :aria-label="group.label">
              <DropdownMenuLabel v-if="menu.type === 'truck'" class="text-[11px] text-slate-500">{{ group.label }}</DropdownMenuLabel>
              <DropdownMenuItem
                v-for="sheet in group.options" :key="sheet.key" class="justify-between focus:bg-emerald-50"
                @select="sheet.key !== selectedSheetId && loadSheet(sheet.key)"
              >
                <span class="min-w-0">
                  <span class="block break-all text-xs font-semibold">{{ sheet.filename }}</span>
                  <span class="block break-words text-[11px] text-slate-600">{{ sheet.created.replace('T', ' ') }}{{ sheet.detail ? ' · ' + sheet.detail : '' }}</span>
                </span>
                <Check v-if="sheet.key === selectedSheetId" aria-label="已选" class="size-4 text-emerald-700" />
              </DropdownMenuItem>
            </DropdownMenuGroup>
            <DropdownMenuItem v-if="!menu.groups.length" disabled>
              {{ sheetSearch.trim() ? '没有匹配的单据' : '暂无已导出的' + menu.label }}
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
        <div class="ml-auto flex flex-wrap items-center gap-2">
          <button type="button" class="h-9 rounded-lg border border-emerald-200 bg-white px-3 text-[12px] font-semibold text-emerald-800" @click="emit('back')">← 返回工厂排期</button>
          <button type="button" class="inline-flex h-9 items-center gap-1.5 rounded-lg bg-emerald-700 px-4 text-[12px] font-semibold text-white disabled:opacity-60" :disabled="!draft || loading || exporting || historyBusy" @click="download">
            <Download class="size-3.5" />{{ exporting ? '生成中…' : '导出补料单' }}
          </button>
        </div>
      </div>
      <p v-if="sourceListError" class="mt-2 text-[11px] text-rose-600">{{ sourceListError }}</p>
      <p v-if="message" role="status" class="mt-2 text-[11px]" :class="message.startsWith('已') ? 'text-emerald-700' : 'text-rose-600'">{{ message }}</p>
      <p v-if="loading" class="mt-2 text-[11px] text-slate-500">正在生成…</p>
    </div>

    <template v-if="draft">
      <div class="rounded-xl border border-emerald-100/80 bg-white p-4">
        <div class="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <label class="text-[11px] text-slate-500">To / 收件人
            <input v-model="draft.header.to" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
          </label>
          <label class="text-[11px] text-slate-500">From / 发件人
            <input v-model="draft.header.from" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
          </label>
          <label class="text-[11px] text-slate-500">Subject / 主题
            <input v-model="draft.header.subject" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
          </label>
          <label class="text-[11px] text-slate-500">REF# / 参考号
            <input v-model="draft.header.ref" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
          </label>
          <label class="text-[11px] text-slate-500">Date / 日期
            <input v-model="draft.header.date" type="date" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
          </label>
          <label class="text-[11px] text-slate-500">Customer / Market（客户 / 市场）
            <input v-model="draft.header.customerMarket" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
          </label>
          <label class="text-[11px] text-slate-500">Name of Vessel / 船名
            <input v-model="draft.header.vessel" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
          </label>
          <label class="text-[11px] text-slate-500">Port of Loading / 装货港
            <input v-model="draft.header.portOfLoading" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
          </label>
          <label class="text-[11px] text-slate-500">Port of Discharge / 卸货港
            <input v-model="draft.header.portOfDischarge" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
          </label>
          <label class="text-[11px] text-slate-500">E.T.D. / 预计开船日
            <input v-model="draft.header.etd" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
          </label>
          <label class="text-[11px] text-slate-500">Invoice No./Date / 发票号及日期
            <input v-model="draft.header.invoice" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
          </label>
          <label class="text-[11px] text-slate-500">Country of Origin / 原产国
            <input v-model="draft.header.origin" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
          </label>
          <label class="text-[11px] text-slate-500">Place of receipt / 收货地
            <input v-model="draft.header.receipt" placeholder="自己填写" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]"
              @input="draft.header.receiptManual = true">
          </label>
          <label class="text-[11px] text-slate-500">Total no. of cartons / 总箱数
            <input :value="totals.ctns" readonly class="mt-1 h-9 w-full rounded-lg border border-emerald-100 bg-slate-50 px-2 text-[12px]">
          </label>
          <label class="text-[11px] text-slate-500 sm:col-span-2">文件名
            <span class="ml-1 text-slate-500">自动命名格式为 客户名-卸货港-订舱号.xlsx</span>
            <input v-model="draft.header.filenameOverride" type="text" placeholder="留空自动命名，后缀为 .xlsx"
              :disabled="exporting" @input="filenameEdited = true"
              class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
          </label>
        </div>
      </div>

      <div class="overflow-x-auto rounded-xl border border-emerald-100/80 bg-white">
        <div class="flex justify-end gap-2 border-b border-emerald-100 px-3 py-2">
          <button type="button" class="h-9 rounded-lg border border-emerald-200 bg-white px-3 text-[11px] font-semibold text-emerald-800" @click="emit('back')">← 返回工厂排期</button>
          <button type="button" class="inline-flex h-9 items-center gap-1 rounded-lg bg-emerald-700 px-3 text-[11px] font-semibold text-white disabled:opacity-60" :disabled="!draft || loading || exporting || historyBusy" @click="download">
            <Download class="size-3.5" />{{ exporting ? '生成中…' : '导出补料单' }}
          </button>
        </div>
        <table class="w-full min-w-[1700px] text-left text-[11px]">
          <thead class="bg-emerald-50 text-emerald-900/70">
            <tr>
              <th class="px-2 py-2">No.<span class="block text-[9px] font-normal text-emerald-700/60">序号</span></th>
              <th class="px-2 py-2">Mix#<span class="block text-[9px] font-normal text-emerald-700/60">混装号</span></th>
              <th scope="col" class="px-2 py-2 text-center">Container#<span class="block text-[9px] font-normal text-emerald-700/60">柜号</span></th>
              <th scope="col" class="px-2 py-2 text-center">Seal#<span class="block text-[9px] font-normal text-emerald-700/60">封条号</span></th>
              <th scope="col" class="px-2 py-2 text-center">Size<span class="block text-[9px] font-normal text-emerald-700/60">柜型</span></th>
              <th class="px-2 py-2">Item#<span class="block text-[9px] font-normal text-emerald-700/60">货号</span></th>
              <th class="px-2 py-2">Description<span class="block text-[9px] font-normal text-emerald-700/60">品名</span></th>
              <th class="px-2 py-2">Sales Conf#<span class="block text-[9px] font-normal text-emerald-700/60">销售合同号</span></th>
              <th class="px-2 py-2">P.O. No.#<span class="block text-[9px] font-normal text-emerald-700/60">订单号</span></th>
              <th class="px-2 py-2">Ctns<span class="block text-[9px] font-normal text-emerald-700/60">箱数</span></th>
              <th class="px-2 py-2">pallet<span class="block text-[9px] font-normal text-emerald-700/60">卡板数</span></th>
              <th class="px-2 py-2">Qty (Pcs)<span class="block text-[9px] font-normal text-emerald-700/60">数量</span></th>
              <th scope="col" class="px-2 py-2 text-center">Booking#<span class="block text-[9px] font-normal text-emerald-700/60">订舱号</span></th>
              <th class="px-2 py-2">Delivery Date<span class="block text-[9px] font-normal text-emerald-700/60">交货日期</span></th>
              <th class="px-2 py-2">cbm<span class="block text-[9px] font-normal text-emerald-700/60">体积</span></th>
              <th class="px-2 py-2">G.W (kgs)<span class="block text-[9px] font-normal text-emerald-700/60">毛重</span></th>
              <th class="px-2 py-2">pack (pcs)<span class="block text-[9px] font-normal text-emerald-700/60">每箱数量</span></th>
              <th scope="col" class="min-w-[112px] border-x border-yellow-300 bg-yellow-200 px-2 py-2 text-center text-slate-900">Container Tare Weight (kgs)<span class="block text-[9px] font-normal">运输公司提供</span></th>
              <th scope="col" class="min-w-[132px] border-r border-yellow-300 bg-yellow-200 px-2 py-2 text-center text-slate-900">
                核实总重 VGM (kgs)
                <span class="block text-[9px] font-normal">货物总毛重＋空柜重量</span>
              </th>
              <th scope="col" class="whitespace-nowrap px-2 py-2 text-center">插入空行</th><th scope="col" aria-label="删除明细"></th>
            </tr>
          </thead>
          <tbody class="divide-y divide-emerald-50">
            <template v-for="(line, index) in draft.lines" :key="line.id">
              <tr data-shipping-detail>
                <td class="px-1 py-1 text-center">{{ index + 1 }}</td>
                <td class="px-1 py-1"><input v-model="line.mixNo" class="h-7 w-12 rounded border border-emerald-100 px-1"></td>
                <template v-for="field in containerFields" :key="field.key">
                  <td v-if="detailSpans[field.key][index]" :rowspan="detailSpans[field.key][index]" :class="shipmentCell" class="px-1 py-1">
                    <input :value="line[field.key]" :aria-label="`第${index + 1}行${field.label}`" :class="[shipmentInput, field.width]"
                      @change="updateDetailField(field.key, index, $event)">
                  </td>
                </template>
                <td class="px-1 py-1"><input v-model="line.itemNo" class="h-7 w-20 rounded border border-emerald-100 px-1"></td>
                <td class="px-1 py-1"><input v-model="line.description" class="h-7 w-52 rounded border border-emerald-100 px-1"></td>
                <td class="px-1 py-1"><input v-model="line.salesConf" class="h-7 w-24 rounded border border-emerald-100 px-1"></td>
                <td class="px-1 py-1"><input v-model="line.po" :aria-label="`第${index + 1}行 PO（箱唛）`" class="h-7 w-20 rounded border border-emerald-100 px-1"></td>
                <td class="px-1 py-1"><input v-model.number="line.ctns" :aria-label="`第${index + 1}行箱数`" type="number" class="h-7 w-16 rounded border border-emerald-100 px-1 text-right" @input="updateCartonTotals(line)"></td>
                <td class="px-1 py-1"><input v-model="line.pallet" class="h-7 w-10 rounded border border-emerald-100 px-1"></td>
                <td class="px-1 py-1"><input v-model.number="line.qty" type="number" class="h-7 w-16 rounded border border-emerald-100 px-1 text-right"></td>
                <td v-if="detailSpans.booking[index]" :rowspan="detailSpans.booking[index]" :class="shipmentCell" class="px-1 py-1">
                  <input :value="line.booking" :aria-label="`第${index + 1}行订舱号`" :class="shipmentInput" class="w-24" @change="updateDetailField('booking', index, $event)">
                </td>
                <td class="px-1 py-1"><input v-model="line.deliveryDate" class="h-7 w-24 rounded border border-emerald-100 px-1"></td>
                <td class="px-1 py-1"><input v-model.number="line.cbm" type="number" class="h-7 w-14 rounded border border-emerald-100 px-1 text-right"></td>
                <td class="px-1 py-1"><input v-model.number="line.gw" :aria-label="`第${index + 1}行毛重`" type="number" class="h-7 w-16 rounded border border-emerald-100 px-1 text-right"></td>
                <td class="px-1 py-1"><input v-model="line.pack" class="h-7 w-10 rounded border border-emerald-100 px-1"></td>
                <template v-if="weightCells[index]">
                  <td :rowspan="weightCells[index].span" class="border border-lime-500 px-2 text-center align-middle" :class="{ 'bg-[#92D050]': weightCells[index].showValues && containerWeights.get(weightCells[index].key)?.assignable }">
                    <template v-if="weightCells[index].showValues">
                      <input
                        v-if="containerWeights.get(weightCells[index].key)?.assignable"
                        :value="containerWeights.get(weightCells[index].key)?.tare ?? ''"
                        :aria-label="weightCells[index].key ? `柜重 ${weightCells[index].key}` : '柜重'"
                        type="number" min="0.01" step="any" inputmode="decimal"
                        class="w-full min-w-20 rounded border border-transparent bg-transparent px-1 py-1 text-center font-semibold text-red-800 tabular-nums focus-visible:outline-2 focus-visible:outline-emerald-900"
                        @input="setTare(weightCells[index].key, $event)"
                      >
                      <span v-else class="text-[10px] text-slate-600">请先填写柜号</span>
                      <span v-if="containerWeights.get(weightCells[index].key)?.assignable && containerWeights.get(weightCells[index].key)?.conflicting" class="block pb-1 text-[10px] text-slate-900">请核对原柜重</span>
                    </template>
                  </td>
                  <td :rowspan="weightCells[index].span" class="border border-emerald-400 bg-white px-2 text-center align-middle text-emerald-950">
                    <output v-if="weightCells[index].showValues" :aria-label="weightCells[index].key ? `VGM ${weightCells[index].key}` : 'VGM'" class="font-semibold tabular-nums">{{ formatWeight(containerWeights.get(weightCells[index].key)?.vgm) }}</output>
                  </td>
                </template>
                <td class="px-1 py-1 text-center">
                  <ShippingSpacerButton :row-number="index + 1" :active="line.blankAfter" @toggle="line.blankAfter = !line.blankAfter" />
                </td>
                <td class="px-1 py-1 text-center">
                  <button type="button" class="text-rose-500" aria-label="删除明细" @click="draft.lines.splice(index, 1)"><Trash2 class="size-3.5" /></button>
                </td>
              </tr>
              <tr v-if="line.blankAfter" aria-label="空白分隔行"><td colspan="21" class="h-6 bg-white"></td></tr>
            </template>
            <tr class="bg-emerald-50/60 font-semibold text-emerald-950">
              <td class="px-2 py-2" colspan="9">合计</td>
              <td class="px-2 py-2 text-right">{{ totals.ctns }}</td>
              <td class="px-2 py-2 text-right">{{ totals.pallet }}</td>
              <td class="px-2 py-2 text-right">{{ totals.qty }}</td>
              <td colspan="2"></td>
              <td class="px-2 py-2 text-right">{{ totals.cbm.toFixed(2) }}</td>
              <td class="px-2 py-2 text-right">{{ totals.gw.toFixed(2) }}</td>
              <td></td>
              <td class="px-2 py-2 text-center tabular-nums">{{ formatWeight(totals.tare) }}</td>
              <td></td>
              <td colspan="2"></td>
            </tr>
          </tbody>
        </table>
        <div class="flex flex-wrap items-center gap-2 p-3">
          <button type="button" class="inline-flex h-8 items-center gap-1.5 rounded-lg border border-emerald-200 px-3 text-[12px] font-semibold text-emerald-800" @click="addLine">
            <Plus class="size-3.5" />添加明细
          </button>
          <ShippingSpacerButton v-if="lastLine" :active="lastLine.blankAfter" @toggle="lastLine.blankAfter = !lastLine.blankAfter" />
        </div>
      </div>

      <div v-if="summary.length" class="rounded-xl border border-emerald-100/80 bg-white p-4">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <h3 class="text-[13px] font-bold text-slate-800">补料表</h3>
        </div>
        <table class="mt-2 w-full max-w-2xl text-left text-[11px]">
          <thead class="bg-slate-50 text-slate-500">
            <tr>
              <th class="px-2 py-1.5">Item#<span class="block text-[9px] font-normal text-slate-400">货号</span></th>
              <th class="px-2 py-1.5 text-right">Pcs<span class="block text-[9px] font-normal text-slate-400">数量</span></th>
              <th class="px-2 py-1.5 text-right">Ctns<span class="block text-[9px] font-normal text-slate-400">箱数</span></th>
              <th class="px-2 py-1.5">Sales Conf#<span class="block text-[9px] font-normal text-slate-400">销售合同号</span></th>
            </tr>
          </thead>
          <tbody class="divide-y divide-slate-100">
            <tr v-for="entry in summary" :key="`${entry.itemNo}-${entry.salesConf}`">
              <td class="px-2 py-1.5 font-semibold text-slate-800">{{ entry.itemNo }}</td>
              <td class="px-2 py-1.5 text-right tabular-nums">{{ entry.pcs }}</td>
              <td class="px-2 py-1.5 text-right tabular-nums">{{ entry.ctns }}</td>
              <td class="px-2 py-1.5">{{ entry.salesConf }}</td>
            </tr>
          </tbody>
        </table>
      </div>

    </template>
      <div v-if="generatedDocs.length || historyLoadError" class="rounded-xl border border-emerald-100/80 bg-white p-4">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <h3 class="text-[13px] font-bold text-slate-800">已生成补料单</h3>
          <div class="flex flex-wrap items-center gap-2">
            <input v-model="generatedSearch" type="search" placeholder="搜索补料单文件名" class="h-8 w-48 rounded-lg border border-emerald-200 px-2 text-[11px]">
            <button type="button" class="rounded-lg border border-rose-200 px-2 py-1 text-[11px] font-semibold text-rose-600 disabled:opacity-40" :disabled="!selectedGenerated.length" @click="removeSelectedGenerated">删除选中{{ selectedGenerated.length ? ` (${selectedGenerated.length})` : '' }}</button>
            <button type="button" class="rounded-lg border px-2 py-1 text-[11px] font-semibold" :class="generatedDeleteArmed ? 'border-rose-300 bg-rose-50 text-rose-700' : 'border-rose-200 text-rose-600'" @click="removeAllGenerated">{{ generatedDeleteArmed ? '确认一键删除' : '一键删除' }}</button>
            <button type="button" class="text-[11px] text-emerald-700" @click="loadGeneratedDocs">刷新</button>
          </div>
        </div>
        <p v-if="historyLoadError" role="alert" class="mt-2 text-[11px] text-rose-600">{{ historyLoadError }}</p>
        <div v-if="historyMessage || downloadHref" class="mt-2 flex flex-wrap items-center gap-x-2 text-[11px]">
          <p v-if="historyMessage" role="status" :class="historyBusy ? 'text-slate-600' : historyMessage.startsWith('下载失败') ? 'text-rose-600' : 'text-emerald-700'">{{ historyMessage }}</p>
          <a v-if="downloadHref" :href="downloadHref" download target="_blank" rel="noopener" class="text-emerald-700 underline">使用浏览器下载</a>
        </div>
        <div class="mt-2 divide-y divide-slate-100">
          <div v-for="doc in filteredGenerated" :key="doc.id" class="flex flex-wrap items-center justify-between gap-2 py-1.5 text-[11px]">
            <span class="flex min-w-0 flex-1 items-center gap-1.5">
              <input type="checkbox" :aria-label="`选择 ${doc.filename}`" :checked="selectedGenerated.includes(doc.id)" @change="toggleGenerated(doc)">
              <span v-if="isGeneratedUnread(doc)" role="img" aria-label="新文件" class="size-1.5 shrink-0 rounded-full bg-rose-500"></span>
              <span :title="doc.filename" class="truncate font-semibold text-emerald-700">{{ doc.filename }}</span>
            </span>
            <span class="tabular-nums text-slate-400">{{ String(doc.created_at || '').replace('T', ' ').slice(0, 16) }}</span>
            <span class="flex gap-3">
              <button type="button" class="text-teal-700 hover:underline" @click="importGenerated(doc)">导入</button>
              <button type="button" :disabled="historyBusy || exporting" class="text-emerald-700 hover:underline disabled:opacity-40" @click="downloadGenerated(doc)">下载</button>
              <button type="button" :disabled="historyBusy" class="text-emerald-700 hover:underline disabled:opacity-40" @click="openGenerated(doc)">打开</button>
              <ShippingExportRenameAction v-if="canRename" :filename="doc.filename" :disabled="historyBusy || exporting || loading"
                :rename="filename => updateGeneratedDocHeader(factoryId, doc.id, { filenameOverride: filename })"
                @renamed="renamedSupplement(doc, $event)" />
              <button type="button" class="text-rose-600 hover:underline" @click="removeGenerated(doc)">删除</button>
            </span>
          </div>
        </div>
      </div>

    <ShippingWorkbookPreviewModal
      v-if="preview"
      :filename="preview.filename"
      :sheets="preview.sheets"
      :loading="preview.loading"
      :preview-error="preview.error"
      can-download
      :download-busy="historyBusy || exporting"
      :status-message="historyMessage"
      :browser-download-href="shippingHistoryDownloadUrl('generated', factoryId, preview.record.id)"
      @close="closePreview"
      @download="downloadGenerated(preview.record)"
    />
  </section>
</template>
