<script setup lang="ts">
import './shippingSheetFields.css'
import ShippingCargoFactories from './ShippingCargoFactories.vue'
import { clearFactoryAttribution, factoryAttribution } from './factoryAttribution'
import { useShippingWorkbookPreview } from './useShippingWorkbookPreview'
import ShippingSpacerButton from './ShippingSpacerButton.vue'
import ShippingPrefixSelect from './ShippingPrefixSelect.vue'
import ShippingDetailScroll from './ShippingDetailScroll.vue'
import ShippingLoadingHeaderLayout from './ShippingLoadingHeaderLayout.vue'
import ShippingPickupButton from './ShippingPickupButton.vue'
import ShippingLoadingNotes from './ShippingLoadingNotes.vue'
import { newId } from './ids'
import { computed, nextTick, onDeactivated, onMounted, reactive, ref, useId, watch, watchEffect } from 'vue'
import { Copy, FilePlus2, Plus, Trash2 } from '@lucide/vue'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { getApiErrorMessage, getApiErrorMessageAsync } from '@/lib/http'
import {
  deleteLoadingSheet,
  downloadLoadingSheet,
  draftLoadingSheet,
  exportLoadingSheet,
  getLoadingSheet,
  listLoadingSheets,
  lookupScheduleLines,
  previewLoadingSheet,
  renameLoadingSheet,
  updateLoadingSheetHeader,
  searchScheduleProducts,
  type CabinetSharedField,
  type LoadingDraft,
  type LoadingHeader,
  type LoadingLine,
  type LoadingSheetDetail,
  type LoadingSheetRecord,
  type ProductSearchItem,
  type ShippingMailLine,
} from '@/api/shippingMail'
import type { ShippingScheduleTask } from '@/api/shippingTasks'
import { productNameForCode } from './productName'
import ShippingProductNameField from './ShippingProductNameField.vue'
import ShippingCellMergeMenu from './ShippingCellMergeMenu.vue'
import ShippingExtraRemarkButton from './ShippingExtraRemarkButton.vue'
import ShippingSharedCell from './ShippingSharedCell.vue'
import ShippingContractMailSo from './ShippingContractMailSo.vue'
import ShippingShipmentMatch from './ShippingShipmentMatch.vue'
import { applyShipmentFill } from './shipmentMatch'
import { createContractMailSo, sameMailContract, type MailSoLink } from './contractMailSo'
import { createPendingMailRows, fillMailHeader, mailCargoAction, validMailCargoImport, type MailCargoImport } from './contractMailCargo'
import {
  cabinetCells, cabinetRemark, cellValue, exportLine, retainSharedCells, setCellGroup, spacerWidths, usesWholeRemark,
  type CellRange, type CellSelection,
} from './cabinetCellMerges'
import { applyNameRemoval, productNameGroups, sourceProductNames, syncProductNames } from './cabinetProductNames'
import { cartonRateLabel, cartonsFromPacking, editShipmentCartons, initializeShipmentVolume, updateShipmentCartons, normalizeShipmentLine, recalculateShipmentWeights, roundShippingNumber, shipmentAutomaticCbm, shipmentLineCbm, shippingNumber } from './shipmentNumbers'
import ShippingCbmInput from './ShippingCbmInput.vue'
import { commonPackingListHeader, factoryScheduleLineSource, findLoadingProducts, listLoadingSchedules, loadingScheduleLabel as scheduleOptionLabel, matchesLoadingSchedule } from './shippingLoadingSources'
import ShippingBrandField from './ShippingBrandField.vue'
import { packingImportVersion, takePackingLines } from './packingImportQueue'
import ShippingTradingHouseInput from './ShippingTradingHouseInput.vue'
import { isSimbaHouse } from './shippingTradingHouseOptions'
import ShippingCarrierField from './ShippingCarrierField.vue'
import ShippingContactField from './ShippingContactField.vue'
import { HUAXING_SHIPPER } from './contracts'
import { draftShipper } from './shippingShipper'
import ShippingCabinetField from './ShippingCabinetField.vue'
import ShippingConsolidationField from './ShippingConsolidationField.vue'
import ShippingToyCategoryField from './ShippingToyCategoryField.vue'
import { createShipmentLineEdits } from './shipmentLineEdits'
import ShippingCountryInput from './ShippingCountryInput.vue'
import ShippingOptionMenu from './ShippingOptionMenu.vue'
import { destinationCountryKey } from './shippingCountryOptions'
import { useCabinetCountries } from './useCabinetCountries'
import ShippingOriginPortInput from './ShippingOriginPortInput.vue'
import { formatTruckTableName as formatTableName } from './truckTableName'
import ShippingSheetExportResult from './ShippingSheetExportResult.vue'
import { useSheetGeneration } from './useSheetGeneration'
import { shippingHistoryDownloadUrl } from '@/api/shippingDownload'
import { useShippingHistoryDownload } from './useShippingHistoryDownload'
import { useShippingDocumentCopy } from './useShippingDocumentCopy'
import ShippingCopySetup from './ShippingCopySetup.vue'
import ShippingDownloadFeedback from './ShippingDownloadFeedback.vue'
import ShippingWeightOptions from './ShippingWeightOptions.vue'
import { useShipmentWeightMapping, setShipmentWeights } from './useShipmentWeightMapping'
import ShippingScheduleRowFeedback from './ShippingScheduleRowFeedback.vue'
import ShippingExportRenameAction from './ShippingExportRenameAction.vue'
import ShippingWorkbookPreviewModal from './ShippingWorkbookPreviewModal.vue'
import { contractLookupHint, scheduleRowLookupHint, useFactoryScheduleRowLookup } from './useFactoryScheduleRowLookup'

const props = defineProps<{
  factoryId: string
  initialDraft?: LoadingDraft | null
  pickedSchedule?: boolean
  initialTaskId?: string
  initialTaskRevision?: number
  searchQuery?: string
  variant?: 'dk' | 'hq'
  exportInToolbar?: boolean
}>()
const emit = defineEmits<{ notify: [message: string]; back: [] }>()

const tasks = ref<ShippingScheduleTask[]>([])
const selectedTaskId = ref('')
let schedulePickedForImport = false
const LAST_TASK_KEY = `shipping-so-last-task:${props.factoryId}`

function saveLastTask(id: string) {
  if (typeof window === 'undefined' || !window.localStorage || !id) return
  window.localStorage.setItem(LAST_TASK_KEY, id)
}
const search = ref('')
const searching = ref(false)
const draft = ref<LoadingDraft | null>(null)
const starterLines = ref([emptyCabinetLine()])
const starterOptions = ref<Pick<LoadingHeader, 'includeExtraRemark'>>({})
const remarkOptions = computed(() => draft.value?.header ?? starterOptions.value)
const sheetLines = computed(() => draft.value?.lines ?? starterLines.value)
const nameGroups = computed(() => productNameGroups(sheetLines.value))
const tableNameEdited = ref(false)
const loadedTaskId = ref('')
const loading = ref(false)
let draftLoad = 0
const exporting = ref(false)
const canExport = computed(() => !!draft.value && !exporting.value && !rowLookup.pending.value && !weightMapping.pending.value)
const recognizing = ref(false)
const message = ref('')
const sheets = ref<LoadingSheetRecord[]>([])
const editingSheetId = ref('')
const importedSheet = computed(() => sheets.value.find(sheet => sheet.id === editingSheetId.value))
const draftHeading = ref<HTMLElement | null>(null)
const selectedSheetIds = ref<string[]>([])
const viewedSheetIds = ref<Record<string, boolean>>({})
const sheetDetail = ref<LoadingSheetDetail | null>(null)
let sheetDetailTrigger: HTMLElement | null = null
let sheetDetailRequest = 0
onDeactivated(() => {
  sheetDetailRequest++
  sheetDetail.value = null
})
const sheetMessage = ref('')
const sheetActionId = ref('')
const { href: sheetDownloadHref, receipt: sheetDownloadReceipt, prepareDownload, clearDownload } = useShippingHistoryDownload('loading', () => props.factoryId)
const sheetLoading = ref(false)
const sheetBusy = ref(false)
const sheetDeleteArmed = ref(false)
const { copyDocuments, copySetup } = useShippingDocumentCopy('loading', () => props.factoryId, sheetBusy, sheetMessage, clearDownload)
const EXCEPTION_KEY = `shipping-loading-exceptions:${props.factoryId}`
const exceptionReasons = ['约不到仓', '仓库临时取消收货', '入仓号失效', '入仓件数不符', '外箱破损', '体积超申报', '超重', '截仓后送到', '危险品未申报', '其他']
function loadExceptions(): Record<string, string> {
  if (typeof window === 'undefined' || !window.localStorage) return {}
  try { return JSON.parse(window.localStorage.getItem(EXCEPTION_KEY) || '{}') as Record<string, string> } catch { return {} }
}
const exceptions = ref<Record<string, string>>(loadExceptions())
const exceptionSheet = ref<LoadingSheetRecord | null>(null)
const exceptionSaving = ref(false)
const exceptionForm = reactive({
  reason: '', contractNo: '', soNo: '', vessel: '', voyage: '',
  plate: '', containerNo: '', sealNo: '', tareWeight: '',
})

async function openException(sheet: LoadingSheetRecord) {
  if (sheetBusy.value) return
  clearDownload()
  sheetActionId.value = ''
  exceptionSheet.value = sheet
  exceptionForm.reason = exceptions.value[sheet.id] || ''
  sheetBusy.value = true
  try {
    const detail = await getLoadingSheet(props.factoryId, sheet.id)
    const header = detail.header || {}
    exceptionForm.contractNo = String(header.contractNo || '')
    exceptionForm.soNo = String(header.soNo || '')
    exceptionForm.vessel = String(header.vessel || '')
    exceptionForm.voyage = String(header.voyage || '')
    exceptionForm.plate = String(header.plate || '')
    exceptionForm.containerNo = String(header.containerNo || '')
    exceptionForm.sealNo = String(header.sealNo || '')
    exceptionForm.tareWeight = String(header.tareWeight || '')
  } catch (error) {
    sheetMessage.value = `读取失败：${getApiErrorMessage(error)}`
    exceptionSheet.value = null
  } finally {
    sheetBusy.value = false
  }
}

async function saveException() {
  if (!exceptionSheet.value) return
  exceptionSaving.value = true
  try {
    const result = await updateLoadingSheetHeader(props.factoryId, exceptionSheet.value.id, {
      contractNo: exceptionForm.contractNo,
      soNo: exceptionForm.soNo,
      vessel: exceptionForm.vessel,
      voyage: exceptionForm.voyage,
      plate: exceptionForm.plate,
      containerNo: exceptionForm.containerNo,
      sealNo: exceptionForm.sealNo,
      tareWeight: exceptionForm.tareWeight,
    })
    const next = { ...exceptions.value }
    if (exceptionForm.reason) next[exceptionSheet.value.id] = exceptionForm.reason
    else delete next[exceptionSheet.value.id]
    exceptions.value = next
    if (typeof window !== 'undefined' && window.localStorage) {
      window.localStorage.setItem(EXCEPTION_KEY, JSON.stringify(next))
    }
    await loadSheets()
    sheetMessage.value = `已更新记录 ${result.filename}`
    exceptionSheet.value = null
    emit('notify', `已保存 ${result.filename} 的异常处理`)
  } catch (error) {
    sheetMessage.value = `保存失败：${getApiErrorMessage(error)}`
  } finally {
    exceptionSaving.value = false
  }
}
const sheetPanelOpen = ref(true)
const sheetSearch = ref('')
const { preview, showPreview, closePreview } = useShippingWorkbookPreview<LoadingSheetRecord>(() => props.factoryId)

function changeShippingClerk(value: string) {
  if (!draft.value) return
  draft.value.header.shippingClerk = value
  draft.value.header.preparer = value
}
const isHq = computed(() => props.variant === 'hq')
const isHuaxingDk = computed(() => props.factoryId === 'huaxing' && !isHq.value)

async function cabinetDraft(taskId: string) {
  if (isHq.value) return draftLoadingSheet(props.factoryId, taskId, 'hq')
  const factoryId = props.factoryId
  const scheduled = await draftLoadingSheet(factoryId, taskId)
  scheduled.header.shipper = draftShipper(factoryId, 'so', scheduled.header.shipper, scheduled.shipperFromMail)
  return scheduled
}
// Saved W-series sheets keep their original number. New cabinets never take
// the legacy daily W preview from a schedule or a mail draft.
const cabinetInput = ref<HTMLInputElement>()
const cabinetEntry = ref<string | null>(null)
const cabinetPrefix = ref('D')
const cabinetPrefixKey = computed(() => `cabinet:${props.factoryId}`)
const cabinetError = ref('')
const legacyCabinet = computed(() => !isHq.value && Boolean(editingSheetId.value) && !/^D\d+$/i.test(draft.value?.number ?? ''))
const cabinetDigits = computed(() => cabinetEntry.value ?? /^D(\d+)$/i.exec(draft.value?.header.number ?? '')?.[1] ?? '')
watch(draft, () => {
  cabinetEntry.value = null
  cabinetError.value = ''
  const prefix = /^([A-Za-z]+)\d+/.exec(draft.value?.header.number ?? '')?.[1]
  if (prefix && editingSheetId.value) cabinetPrefix.value = prefix.toUpperCase()
}, { flush: 'sync' })

function changeCabinetNumber(event: Event) {
  const input = event.target as HTMLInputElement
  const value = input.value.trim()
  cabinetEntry.value = legacyCabinet.value ? value : /^D?(\d+)柜?$/i.exec(value)?.[1] ?? value
  input.value = cabinetEntry.value
  cabinetError.value = ''
}

const showSchedulePicker = computed(() => isHq.value && props.factoryId !== 'huaxing')
const tradingCompanyLabel = computed(() => isHq.value ? '洋行' : '洋行/客名')
const detailLabels = computed(() => isHq.value ? {
  declareCode: '走货申报货号', description: '产品名称', gross: '毛重', net: '净重', volume: '体积CBM',
  grossPerCarton: 'KG/箱（毛重）', netPerCarton: 'KG/箱（净重）',
} : {
  declareCode: '出货申报货号', description: '货物名称', gross: '总毛重', net: '总净重', volume: '总体积',
  grossPerCarton: '单箱毛重', netPerCarton: '单箱净重',
})
const showInnerPack = computed(() => !isHq.value && sheetLines.value.some(line => isSimbaHouse(line.tradingCompany)))
const showExtraRemark = computed(() => !isHq.value && remarkOptions.value.includeExtraRemark === true)
const detailColumns = computed(() => isHq.value ? 18 : 25 + Number(showInnerPack.value) + Number(showExtraRemark.value))
const sharedFields = ['contract', 'country', 'remark', 'extraRemark', 'so'] as const
const tradingHouseEdits = createShipmentLineEdits('tradingCompany')
// A loaded header may describe mixed customers. Only a user choice applies to later schedule results.
let selectedCabinetCompany: string | undefined
const brandEdits = createShipmentLineEdits('brand')
const countryEdits = createShipmentLineEdits('country')
const wholeRemark = ref(false)
const cells = computed(() => cabinetCells(sheetLines.value, wholeRemark.value))
const { collect, options: countryOptions, notice: countryNotice } = useCabinetCountries(() => props.factoryId)

function collectCountries(values: (string | undefined)[] = []) {
  const source = draft.value?.sourceFactoryId
  if (!isHq.value && (!source || source === props.factoryId)) collect(values)
}

// Collect complete imports, never the intermediate keystrokes of a country name.
function lineCountry(line: LoadingLine) {
  return line.country?.trim() || line.source?.country
}
function countryPlaceholder(line: LoadingLine, index: number) {
  return cells.value.country[index]!.sourceCountry || (line.mailCargo ? undefined : draft.value?.header.destinationCountry)
}
function lineSo(line: LoadingLine) {
  return line.so ?? line.source?.so
}

function showSharedRowSo(line: LoadingLine, index: number) {
  const cell = cells.value.contract[index]!
  if (cell.span === 1) return false
  const shown = isHq.value ? draft.value?.header.soNo : lineSo(sheetLines.value[cell.first]!)
  return !!lineSo(line) && lineSo(line) !== shown
}

const mailSo = createContractMailSo<LoadingLine>(() => sheetLines.value)

function appendLine(line: LoadingLine) {
  if (!draft.value) return
  if (!isHq.value) mailSo.inherit(line)
  draft.value.lines.push(line)
}

function setLineContract(line: LoadingLine, contract: string) {
  if (line.contract === contract) return
  rowLookup.clear(line)
  line.contract = contract
  if (!isHq.value) mailSo.inherit(line)
}

// A mail selection may update just one contract inside a merged SO. Inspect
// the completed update so a divergent number never stays behind a rowspan.
watchEffect(() => {
  if (isHq.value) return
  const lines = sheetLines.value
  const column = cells.value.so
  for (let i = 0; i < lines.length; i = column[i]!.last + 1) {
    const first = lines[i]!
    const group = first.sharedCells?.so
    if (group === undefined) continue
    const cell = column[i]!
    if (typeof group !== 'string' || !group.trim() || cell.last === i
      || lines.slice(i + 1, cell.last + 1).some(row => lineSo(row) !== lineSo(first))) {
      setCellGroup(lines, 'so', cell, false)
    }
  }
})

function editTradingCompany(line: LoadingLine, value: string) {
  tradingHouseEdits.edit(line, value)
  if (!isHq.value) line.tradingCompanyEdited = true
}

function retainRowCells(line: LoadingLine, replacement: LoadingLine) {
  const scheduleSo = replacement.so
  retainSharedCells(line, replacement)
  if (isHq.value) return replacement
  const selected = mailSo.isSelected(line)
  if (selected && !sameMailContract(line.contract, replacement.contract)) {
    // Search can reuse an empty row for a different contract. Keep the incoming schedule SO.
    replacement.so = scheduleSo
    mailSo.inherit(replacement)
  } else if (selected || line.so === undefined) mailSo.inherit(replacement, line)
  return replacement
}

watch(draft, current => {
  selectedCabinetCompany = undefined
  starterOptions.value = {}
  wholeRemark.value = !isHq.value && !!current && usesWholeRemark(current.lines, current.header)
  if (!current || isHq.value) return
  for (const line of current.lines) {
    if (line.tradingCompanyEdited) tradingHouseEdits.markEdited(line)
  }
  // The header on a grouped history record is the Excel summary, never a new line's value.
  if (!wholeRemark.value && current.header.remark) current.header = { ...current.header, remark: '' }
  collectCountries([current.header.destinationCountry, ...current.lines.map(lineCountry)])
})

function commitCountry(event: KeyboardEvent, line: LoadingLine) {
  if (event.isComposing || event.keyCode === 229) return
  event.preventDefault()
  collectCountries([line.country])
}

function retainLineEdits(line: LoadingLine, replacement: LoadingLine) {
  tradingHouseEdits.retainEdit(line, replacement)
  brandEdits.retainEdit(line, replacement)
  if (line.productNames?.display) {
    replacement.description = line.description
    replacement.productNames = line.productNames
  } else if (line.productNames && !replacement.productNames && line.description === replacement.description) {
    replacement.productNames = line.productNames
  }
  return retainRowCells(line, countryEdits.retainEdit(line, replacement))
}

const headerTradingCompany = computed({
  get: () => draft.value?.header.tradingCompany ?? 'DK',
  set: syncHeaderTradingCompany,
})
const weightMapping = useShipmentWeightMapping(() => isHq.value ? '' : props.factoryId, () => sheetLines.value)
const pendingMailRows = createPendingMailRows()
const rowLookup = useFactoryScheduleRowLookup<LoadingLine>({
  includeWeightsInSnapshot: () => isHq.value,
  factoryId: () => props.factoryId,
  lines: () => sheetLines.value,
  async apply(line, row, canApply) {
    const restoreMail = pendingMailRows.beforeLookup(line, row)
    const source = factoryScheduleLineSource(row)
    if (!draft.value) {
      const scheduled = await cabinetDraft(row.task_id)
      if (!canApply()) return
      draft.value = {
        ...scheduled,
        header: {
          ...scheduled.header, ...starterOptions.value, contractNo: source.contract_no, filingCode: source.product_code,
          poNo: row.customer_po, cartonMark: row.customer_po,
          tradingCompany: isHq.value ? scheduled.header.tradingCompany
            : source.tradingHouse || scheduled.header.tradingCompany,
        },
        lines: starterLines.value,
      }
      editingSheetId.value = ''
      starterLines.value = [emptyCabinetLine()]
      loadedTaskId.value = scheduled.taskId
      ensureTableName()
    }
    const weights = { grossPerCarton: line.grossPerCarton, netPerCarton: line.netPerCarton }
    const editedCartons = line.cartonsEdited ? line.cartons : null
    const mapped = retainSharedCells(line, lineFromSchedule(source))
    clearFactoryAttribution(line)
    delete line.mailCargo
    Object.assign(line, mapped, {
      id: line.id, filingCode: isHq.value || !line.filingCode.trim() ? source.product_code : line.filingCode, declareCode: source.declareCode,
      pallet: line.pallet, tradingCompany: tradingHouseEdits.fromSchedule(line, mapped.tradingCompany),
      brand: brandEdits.fromSchedule(line, mapped.brand ?? ''),
      country: countryEdits.fromSchedule(line, mapped.country ?? ''),
      category: !isHq.value && line.category ? line.category : mapped.category,
    })
    if (editedCartons !== null) updateShipmentCartons(line, editedCartons)
    if (!isHq.value) setShipmentWeights(line, weights)
    restoreMail?.()
  },
})

const mailImportDisabled = computed(() => isHq.value || loading.value || exporting.value || searching.value
  || recognizing.value || sheetBusy.value || rowLookup.pending.value || weightMapping.pending.value
  || (!!draft.value?.sourceFactoryId && draft.value.sourceFactoryId !== props.factoryId))

function applyManyMailSo(links: readonly MailSoLink[]) {
  if (mailImportDisabled.value) return
  mailSo.applyMany(links)
}

function importMailLines(data: MailCargoImport) {
  const current = sheetLines.value
  if (mailImportDisabled.value || !validMailCargoImport(current, props.factoryId, data)) return
  const { targetIndex: index, lines, replaceCount } = data
  const line = current[index]
  const first = lines[0]!

  const replaced = current.slice(index, index + replaceCount)
  const fill = mailCargoAction(line, first) === 'fill'
  const imported = lines.map(({ tradingHouse, name, po, so: _so, headerOnly: _headerOnly, ...cargo }, offset): LoadingLine => {
    if (line && fill && offset === 0) {
      fillMailHeader(line, first)
      return line
    }
    const old = replaced[offset]
    return {
      ...cargo, mailCargo: true, tradingCompany: tradingHouse, description: name, cartonMark: po,
      id: newId(), category: old?.category ?? '塑胶', department: old?.department ?? 'W',
      pallet: old?.pallet ?? null, cabinetRemark: old?.cabinetRemark, extraRemark: old?.extraRemark, blankAfter: old?.blankAfter,
    }
  })

  // Keep compatible shared cells. A changed value or an insertion inside a group
  // must remain visible, with the original values retained on surrounding rows.
  const anchor = imported[0]!
  for (const field of sharedFields) {
    if (!line?.sharedCells?.[field] || (field === 'remark' && wholeRemark.value)) continue
    const cell = cells.value[field][index]!
    if (replaceCount === 0) {
      // Inserting before a group leaves the entire group intact. Inside a group,
      // split at the insertion point and retain both original parts.
      if (index > cell.first) {
        changeGroup(field, cell)
        if (index > cell.first + 1) setCellGroup(current, field, { first: cell.first, last: index - 1 }, true)
        if (cell.last > index) setCellGroup(current, field, { first: index, last: cell.last }, true)
      }
      continue
    }
    const split = imported.length > replaceCount && cell.last > index
    if (fill && !split) continue
    if (split || ((field === 'contract' || field === 'country') && anchor[field] !== cellValue(line, field, cell, draft.value?.header))) {
      changeGroup(field, cell)
      if (index > cell.first + 1) setCellGroup(current, field, { first: cell.first, last: index - 1 }, true)
      if (cell.last > index + 1) setCellGroup(current, field, { first: index + 1, last: cell.last }, true)
    } else {
      // The shared fallback may come from the source of the row being replaced.
      if (field === 'country' && !line.country && anchor.country) editCell(field, index, anchor.country)
      anchor.sharedCells = { ...anchor.sharedCells, [field]: line.sharedCells[field] }
    }
  }

  // Discard any pending enrichment of the previous draft before replacing rows.
  ++draftLoad
  replaced.forEach(rowLookup.clear)
  weightMapping.restore(imported.slice(fill ? 1 : 0))
  lines.forEach((cargo, i) => { if (cargo.headerOnly) pendingMailRows.track(imported[i]!) })
  current.splice(index, replaceCount, ...imported)
  if (!draft.value) {
    startBlankCabinet(current, starterOptions.value)
    starterLines.value = [emptyCabinetLine()]
  }
  mailSo.applyMany(lines)
  collectCountries(imported.map(lineCountry))
  message.value = ''
  emit('notify', `已从邮件导入 ${imported.length} 行柜货明细。`)
}

const filteredTasks = computed(() => tasks.value.filter(task => matchesLoadingSchedule(task, props.searchQuery?.trim() || search.value)))

function editCell(field: CabinetSharedField, index: number, value: string) {
  const { first, last } = cells.value[field][index]!
  for (let i = first; i <= last; i++) {
    const line = sheetLines.value[i]!
    if (field === 'country') countryEdits.edit(line, value)
    else if (field === 'remark') line.cabinetRemark = value
    else if (field === 'extraRemark') line.extraRemark = value
    else if (field === 'so') {
      if (lineSo(line) !== value.trim()) mailSo.forget(line)
      line.so = value.trim()
    }
    else setLineContract(line, value)
  }
}

function cellInput(field: CabinetSharedField, index: number, event: Event) {
  if ((event as InputEvent).isComposing) return
  const value = (event.target as HTMLInputElement).value
  editCell(field, index, field === 'country' ? value.trim() : value)
}

function matchContract(index: number, event?: KeyboardEvent) {
  if (event?.isComposing) return
  event?.preventDefault()
  const { first, last } = cells.value.contract[index]!
  for (let i = first; i <= last; i++) {
    void rowLookup.match(sheetLines.value[i]!, !!event && !isHq.value && i === first)
  }
}

function changeGroup(field: CabinetSharedField, range: CellRange | CellSelection) {
  const current = draft.value
  if (isHq.value || !current || range.first < 0 || range.last >= current.lines.length || range.first >= range.last) return
  const column = cells.value[field]
  if (field === 'remark' && wholeRemark.value) {
    for (const line of current.lines) line.cabinetRemark = current.header.remark
    current.header.remark = ''
    wholeRemark.value = false
  }
  // Any partly selected previous groups become independent cells, keeping their values.
  const first = column[range.first]!.first
  const last = column[range.last]!.last
  if (field === 'country') {
    // Preserve a shared placeholder when splitting lines that have different source countries.
    for (let i = first; i <= last; i = column[i]!.last + 1) {
      const line = current.lines[i]!
      if (column[i]!.span > 1 && !line.country) editCell(field, i, cellValue(line, field, column[i]!, current.header))
    }
  }
  setCellGroup(current.lines, field, { first, last }, false)
  if (!('value' in range)) return
  setCellGroup(current.lines, field, range, true)
  editCell(field, range.first, range.value)
  if (field === 'country') collectCountries([range.value])
}

function cartonSizeLabel(line: LoadingLine) {
  const dims = line.cartonDimensions
  return dims?.cartonLength && dims.cartonWidth && dims.cartonHeight
    ? [dims.cartonLength, dims.cartonWidth, dims.cartonHeight].join(' × ') : '—'
}

const totals = computed(() => {
  const sum = (key: keyof LoadingLine) => sheetLines.value
    .reduce((total, line) => total + (Number(line[key]) || 0), 0)
  return {
    quantity: sum('quantity'),
    cartons: sum('cartons'),
    grossWeight: sum('grossWeight'),
    netWeight: sum('netWeight'),
    cbm: sheetLines.value.reduce((total, line) => total + (shipmentLineCbm(line) ?? 0), 0),
    pallet: Math.round(sum('pallet') * 1000) / 1000,
  }
})

const allContracts = computed(() => [...new Set(
  (draft.value?.lines ?? []).map((line) => String(line.contract || '').trim()).filter(Boolean),
)])

async function runSearch() {
  const query = search.value.trim()
  if (!query) return
  const load = draftLoad
  searching.value = true
  message.value = ''
  try {
    const matched = await findLoadingProducts(props.factoryId, query)
    if (load !== draftLoad) return
    if (!matched.length) {
      message.value = `合同号与备案货号未同时匹配：${query}`
      return
    }
    if (!draft.value) {
      message.value = showSchedulePicker.value
        ? `已匹对 ${query}，请先选择工厂排期或导入柜货单`
        : '请先从邮件信息资料导入柜货单，再搜索添加明细。'
      return
    }
    const alreadyAdded = scheduledLineFilter(draft.value.lines)
    let added = 0
    for (const item of matched) {
      const code = String(item.product_code || '').trim()
      if (!code) continue
      if (alreadyAdded(item)) continue
      const mapped = lineFromSchedule(item as unknown as Record<string, unknown>)
      const blankIndex = draft.value.lines.findIndex((line) =>
        !line.mailCargo && !line.filingCode?.trim()
        && !line.declareCode?.trim()
        && (!mailSo.isSelected(line) || sameMailContract(line.contract, mapped.contract))
        && (!line.sharedCells?.contract || line.contract.trim().toLowerCase() === mapped.contract.trim().toLowerCase())
        && (line.quantity == null || Number(line.quantity) === 0),
      )
      if (blankIndex >= 0) {
        const blank = draft.value.lines[blankIndex]!
        const replacement = countryEdits.retainEdit(blank, { ...mapped, id: blank.id, blankAfter: blank.blankAfter })
        if (!isHq.value) tradingHouseEdits.retainEdit(blank, replacement)
        draft.value.lines.splice(blankIndex, 1, retainRowCells(blank, replacement))
      } else {
        appendLine(mapped)
      }
      added += 1
    }
    if (!draft.value.header.poNo && matched[0]?.customer_po) {
      draft.value.header.poNo = String(matched[0].customer_po)
    }
    if (added) {
      message.value = `已匹对 ${query}，填入 ${added} 行`
      await loadTasks()
      return
    }
    message.value = `合同号/备案货号 ${query} 对应数据已在明细中`
  } catch (error) {
    if (load === draftLoad) message.value = `搜索失败：${getApiErrorMessage(error)}`
  } finally {
    searching.value = false
  }
}

async function loadTasks() {
  if (!showSchedulePicker.value) return
  try {
    tasks.value = await listLoadingSchedules(props.factoryId)
  } catch (error) {
    message.value = `无法读取工厂排期：${getApiErrorMessage(error)}`
  }
}

// Keep distinct split cargo from a single search. Repeating the search must
// not add the same cargo again after DK drops the factory fields.
function scheduledLineFilter(lines: LoadingLine[]) {
  const existing = new Set(lines.map(line =>
    JSON.stringify([line.contract, line.filingCode, isHq.value ? line.actualFactoryId || '' : ''])))
  const seen = new Set<string>()
  return (item: { contract_no?: unknown; product_code?: unknown; actualFactoryId?: unknown }) => {
    const pair = [String(item.contract_no || ''), String(item.product_code || '').trim()]
    const owner = item.actualFactoryId || ''
    const key = JSON.stringify([...pair, owner])
    if (existing.has(isHq.value ? key : JSON.stringify([...pair, ''])) || seen.has(key)) return true
    seen.add(key)
    return false
  }
}

function lineFromSchedule(item: Record<string, unknown>): LoadingLine {
  const productNames = isHq.value ? undefined : sourceProductNames(item)
  const quantity = shippingNumber(item.quantity)
  const coefficient = shippingNumber(item.coefficient)
  const cartons = shippingNumber(item.cartons) ?? cartonsFromPacking(quantity, coefficient)
  const grossWeight = shippingNumber(item.gross_weight)
  const netWeight = shippingNumber(item.net_weight)
  const line: LoadingLine = {
    ...(isHq.value ? factoryAttribution(item) : { so: String(item.so || item.so_number || item.mail_so || '').trim() }),
    id: newId(),
    tradingCompany: isHq.value ? 'DK' : selectedCabinetCompany ?? String(item.trading_house || item.trading_company || item.tradingHouse
      || item.tradingCompany || item.customer || item.client || draft.value?.header.tradingCompany || 'DK').trim(),
    country: String(item.country || item.destination_country || '').trim(),
    brand: String(item.brand || '').trim(),
    contract: String(item.contract_no || ''),
    filingCode: String(item.product_code || ''),
    declareCode: String(item.declare_code || item.declareCode || item.product_code || ''),
    coefficient: coefficient || (quantity && cartons ? quantity / cartons : null),
    innerPack: shippingNumber(item.inner_pack ?? item.innerPack),
    quantity,
    cartons,
    grossWeight,
    netWeight,
    cbm: shippingNumber(item.cbm),
    cartonVolume: shippingNumber(item.cartonVolume),
    category: '塑胶',
    grossPerCarton: cartons && grossWeight !== null ? grossWeight / cartons : null,
    netPerCarton: cartons && netWeight !== null ? netWeight / cartons : null,
    description: String(item.product_name || productNames?.zh || productNames?.en || ''),
    productNames,
    department: 'W',
    pallet: null,
    cartonMark: String(item.customer_po || ''),
  }
  normalizeLine(line)
  collectCountries([line.country])
  return line
}

function applyScheduledSailing(target: LoadingHeader, source: LoadingHeader, rebooked = false) {
  // A partial sailing must never inherit the other half from a different booking.
  if (!rebooked && (target.vessel?.trim() || target.voyage?.trim())) return
  target.vessel = source.vessel || ''
  target.voyage = source.voyage || ''
}

async function recognizeContract() {
  const current = draft.value
  if (!current) return
  const query = current.header.contractNo?.trim() || current.header.soNo.trim()
  if (!query) return
  const load = draftLoad
  recognizing.value = true
  message.value = ''
  try {
    const items = await lookupScheduleLines(props.factoryId, query)
    if (load !== draftLoad || current !== draft.value) return
    if (!items.length) {
      syncLineContracts()
      if (!draft.value.lines.length) addLine()
      message.value = `提示：未找到 ${query} 对应的工厂排期，可直接按邮件信息资料补录明细，合同号沿用上方柜货单。`
      return
    }
    const alreadyAdded = scheduledLineFilter(draft.value.lines)
    let added = 0
    for (const item of items) {
      if (alreadyAdded(item)) continue
      appendLine(lineFromSchedule(item))
      added += 1
    }
    if (!draft.value.header.contractNo && items[0].contract_no) {
      draft.value.header.contractNo = String(items[0].contract_no)
    }
    if (!draft.value.header.soNo && items[0].so_number) {
      draft.value.header.soNo = String(items[0].so_number)
    }
    if (!draft.value.header.poNo && items[0].customer_po) {
      draft.value.header.poNo = String(items[0].customer_po)
    }
    if (selectedTaskId.value) {
      try {
        const scheduled = await cabinetDraft(selectedTaskId.value)
        if (load !== draftLoad || current !== draft.value) return
        const target = draft.value.header as unknown as Record<string, string>
        const source = scheduled.header as unknown as Record<string, string>
        applyScheduledSailing(draft.value.header, scheduled.header)
        for (const key of ['bookingNo', 'cutoff', 'consignee']) {
          if (!target[key] && source[key]) target[key] = source[key]
        }
      } catch {
        // header fields from the imported document remain authoritative
      }
    }
    if (load === draftLoad) message.value = added ? `已从工厂排期识别并填入 ${added} 行产品` : '对应产品已在明细中'
  } catch (error) {
    if (load === draftLoad) message.value = `识别失败：${getApiErrorMessage(error)}`
  } finally {
    recognizing.value = false
  }
}

async function loadDraft(picked = false) {
  schedulePickedForImport = picked && Boolean(selectedTaskId.value)
  const current = ++draftLoad
  if (!selectedTaskId.value) {
    loading.value = false
    draft.value = null
    editingSheetId.value = ''
    return
  }
  loading.value = true
  message.value = ''
  tableNameEdited.value = false
  try {
    const sameTask = Boolean(draft.value && loadedTaskId.value === selectedTaskId.value)
    const previousHeader = sameTask
      ? JSON.parse(JSON.stringify(draft.value!.header)) as LoadingHeader
      : null
    const scheduled = await cabinetDraft(selectedTaskId.value)
    if (current !== draftLoad) return
    const recognizedTableName = String(scheduled.header.tableName || '').trim()
    if (previousHeader) {
      scheduled.header = previousHeader
    }
    if (!tableNameEdited.value) {
      scheduled.header.tableName = recognizedTableName || scheduled.header.tableName
    }
    scheduled.lines.forEach(normalizeLine)
    draft.value = scheduled
    editingSheetId.value = ''
    loadedTaskId.value = selectedTaskId.value
    ensureTableName()
    if (!draft.value.header.shippingClerk) draft.value.header.shippingClerk = draft.value.header.preparer || '农建壮'
    if (!draft.value.header.tradeTerm) draft.value.header.tradeTerm = 'FOB'
    if (draft.value.lines.length === 0) addLine()
  } catch (error) {
    if (current === draftLoad) message.value = `生成柜单失败：${getApiErrorMessage(error)}`
  } finally {
    if (current === draftLoad) loading.value = false
  }
}

function emptyCabinetLine(contract = ''): LoadingLine {
  return {
    id: newId(), tradingCompany: draft.value?.header.tradingCompany ?? 'DK', contract,
    filingCode: '', declareCode: '', coefficient: null, quantity: null, cartons: null, grossWeight: null, netWeight: null,
    cbm: null, category: '塑胶', grossPerCarton: null, netPerCarton: null, description: '', department: 'W', pallet: null,
  }
}

function addLine() {
  if (!draft.value) return
  const contract = draft.value.header.contractNo?.trim() || draft.value.lines[0]?.contract || ''
  appendLine(emptyCabinetLine(contract))
}

function ensureTableName() {
  if (!draft.value) return
  if (!String(draft.value.header.tableName || '').trim()) syncTableName()
}

function clearAddressDetail() {
  if (!draft.value) return
  draft.value.header.originPortDetail = ''
  draft.value.header.useDetailedAddress = false
}

function changeOriginPort(port: string) {
  if (!draft.value) return
  const header = draft.value.header
  const autoTitle = !header.tableName || header.tableName === formatTableName(header.transportCompany, header.originPort)
  if (header.originPort !== port) clearAddressDetail()
  header.originPort = port
  if (autoTitle) syncTableName()
}

function syncTableName() {
  if (!draft.value) return
  draft.value.header.tableName = formatTableName(draft.value.header.transportCompany, draft.value.header.originPort)
}

function applyFactoryCarrier(company: string) {
  if (!draft.value) return
  const header = draft.value.header
  const generated = !header.tableName || header.tableName === formatTableName(header.transportCompany, header.originPort)
  header.transportCompany = company
  if (generated) syncTableName()
}

function applyPackingList(lines: ShippingMailLine[], fileName: string) {
  if (!draft.value) return
  const header = draft.value.header
  const companyOf = (line: ShippingMailLine) => line.trading_house?.trim() || line.client?.trim() || ''
  const firstCompany = lines[0] && companyOf(lines[0])
  if (firstCompany && lines.every(line => companyOf(line) === firstCompany)) header.tradingCompany = firstCompany
  const imported = lines.map((line) => {
    const code = String(line.product_code || '').trim()
    const contract = String(line.contract_no || line.customer_po || '').trim()
    const tradingHouse = companyOf(line)
    const cartons = line.cartons ?? null
    const gross = line.gross_weight ?? null
    const net = line.net_weight ?? null
    const cbm = line.cbm ?? null
    return {
      ...emptyCabinetLine(contract),
      ...(isHq.value ? factoryAttribution(line) : {}),
      tradingCompany: tradingHouse,
      contract,
      filingCode: code,
      declareCode: code,
      quantity: line.quantity ?? null,
      cartons,
      pallet: line.boards ?? null,
      grossWeight: gross,
      netWeight: net,
      cbm,
      grossPerCarton: cartons && gross != null ? gross / cartons : null,
      cartonMark: String(line.customer_po || '').trim(),
      description: String(line.product_name || '').trim(),
      productNames: isHq.value ? undefined : sourceProductNames(line),
      source: {
        contract,
        tradingHouse,
        country: '',
        brand: '',
        so: String(line.booking_no || '').trim(),
        shippingNote: String(line.closing || '').trim(),
        remark: String(line.factory || '').trim(),
        grossWeight: gross,
        netWeight: net,
        cbm,
      },
    }
  })
  draft.value.lines = [
    ...draft.value.lines.filter(line => line.contract || line.filingCode || line.so || line.cabinetRemark || line.extraRemark || line.sharedCells
      || line.cartons != null || line.cbmOverride != null || line.cartonDimensions != null),
    ...imported,
  ]
  const shared = commonPackingListHeader(lines)
  header.bookingNo ||= shared.bookingNo
  header.soNo ||= shared.bookingNo
  header.contractNo ||= shared.contractNo
  message.value = `已从 ${fileName} 导入 ${imported.length} 行装箱明细。`
  emit('notify', message.value)
}

function consumeQueuedPackingLines() {
  const lines = takePackingLines(props.factoryId, 'cabinet')
  if (!lines.length) return
  ++draftLoad
  startBlankCabinet([])
  applyPackingList(lines, '邮件识别的装箱表')
}

function startBlankCabinet(lines: LoadingLine[], options: Pick<LoadingHeader, 'includeExtraRemark'> = {}) {
  loading.value = false
  selectedTaskId.value = loadedTaskId.value = editingSheetId.value = ''
  draft.value = {
    number: '', taskId: '', sourceFactoryId: props.factoryId, lines, totals: {},
    header: blankCabinetHeader({
      ...options,
      number: '', shipper: '', consignee: '', tradingCompany: '', soNo: '', vessel: '', voyage: '',
      containerType: '', cutoff: '', sheetDate: '', preparer: '', brandNote: '', originPort: '',
      transportCompany: '', plate: '', containerNo: '', sealNo: '', tareWeight: '', destinationCountry: '',
      bookingDate: '', photoNote: '', department: 'W',
    }),
  }
}

function syncHeaderTradingCompany(tradingCompany: string) {
  const current = draft.value
  if (!current) return
  if (!isHq.value) selectedCabinetCompany = tradingCompany
  const lines = isHq.value ? current.lines : current.lines.filter(line => !line.mailCargo)
  tradingHouseEdits.applyHeader(lines, isHq.value ? headerTradingCompany.value : undefined, tradingCompany)
  current.header.tradingCompany = tradingCompany
}

watch(() => packingImportVersion.value, consumeQueuedPackingLines)

function toDateTimeLocal(value: unknown) {
  const text = String(value || '').trim()
  if (!text) return ''
  if (/^\d{4}-\d{2}-\d{2}$/.test(text)) return `${text}T00:00`
  return text.slice(0, 16)
}

const sailingFields = [
  { key: 'etd', id: useId(), label: '预计开船', code: 'ETD' },
  { key: 'eta', id: useId(), label: '预计到港', code: 'ETA' },
] as const
// Date-only mail values need a time to render in the picker. Keep the original until edited.
const sailingPickers = computed(() => sailingFields.map(field => {
  const original = String(draft.value?.header[field.key] ?? '').trim()
  const local = original.replaceAll('/', '-').replace(' ', 'T')
  const value = toDateTimeLocal(local)
  if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(value)) return { ...field, value: '', hint: original && `原值：${original}` }
  return { ...field, value, hint: local.length === 10 ? '时间待补' : '' }
}))

function applyBrandToAll(value: string) {
  if (!draft.value) return
  if (!isHq.value) return brandEdits.applyHeader(draft.value.lines.filter(line => !line.mailCargo), undefined, value)
  for (const line of draft.value.lines) line.brand = value
}

function syncLineContracts() {
  const contract = draft.value?.header.contractNo?.trim()
  if (!contract || !draft.value) return
  for (const line of draft.value.lines) {
    if (!line.contract?.trim()) setLineContract(line, contract)
  }
}

function sheetDateTime(value: string, createdAt?: string) {
  const time = String(createdAt || '').match(/(\d{1,2}:\d{2})/)?.[1] || ''
  return time ? `${value} ${time}` : value
}

function applyHeaderContract() {
  const contract = draft.value?.header.contractNo?.trim()
  if (!contract || !draft.value) return
  for (const line of draft.value.lines) setLineContract(line, contract)
}

function removeLine(index: number) {
  const lines = draft.value?.lines
  if (!lines) return
  for (const field of sharedFields) {
    const cell = cells.value[field][index]!
    if (cell.last - cell.first === 1) setCellGroup(lines, field, cell, false)
  }
  lines.splice(index, 1)
}

function normalizeLine(line: LoadingLine) {
  if (!isHq.value) clearFactoryAttribution(line)
  line.brand ??= line.source?.brand ?? ''
  line.cartons = shippingNumber(line.cartons) ?? cartonsFromPacking(line.quantity, line.coefficient)
  normalizeShipmentLine(line)
  if (!isHq.value) initializeShipmentVolume(line)
}

function recalcLine(line: LoadingLine) {
  if (line.cartonsEdited) return
  const cartons = roundShippingNumber(cartonsFromPacking(line.quantity, line.coefficient))
  if (isHq.value) {
    line.cartons = cartons
    recalculateShipmentWeights(line)
  } else {
    updateShipmentCartons(line, cartons)
  }
}

function editCartons(line: LoadingLine, event: Event) {
  editShipmentCartons(line, event)
  line.cartonsEdited = line.cartons !== null
}

function finishCartonEdit(line: LoadingLine) {
  if (isHq.value) return
  if (line.cartons === null) recalcLine(line)
  initializeShipmentVolume(line)
}

const { filename: generatedFilename, failure: exportFailure, begin: beginExport } = useSheetGeneration(
  () => props.factoryId, () => draft.value,
)
async function generate() {
  if (!draft.value || !canExport.value) return
  exportFailure.value = ''
  let cabinetNumberOverride: string | undefined
  if (!isHq.value) {
    if (legacyCabinet.value) {
      cabinetNumberOverride = cabinetEntry.value || undefined
    } else {
      if (!/^[1-9][0-9]{0,8}$/.test(cabinetDigits.value)) {
        cabinetError.value = '请填写 1 至 9 位正整数，例如 115。'
        cabinetInput.value?.focus()
        cabinetInput.value?.scrollIntoView?.({ block: 'center' })
        return
      }
      cabinetNumberOverride = cabinetPrefix.value + cabinetDigits.value
    }
    const invalid = draft.value.lines.findIndex(line => {
      const count = shippingNumber(line.innerPack)
      return isSimbaHouse(line.tradingCompany) && count !== null && (!Number.isSafeInteger(count) || count <= 0)
    })
    if (invalid >= 0) {
      exportFailure.value = `第 ${invalid + 1} 行内装箱请填写每内箱只数（正整数），或留空。`
      return
    }
  }
  const submittedDraft = draft.value
  const submittedId = editingSheetId.value
  const { factoryId, isCurrent, fail } = beginExport()
  exporting.value = true
  try {
    const { filename, number } = await exportLoadingSheet(factoryId, {
      ...submittedDraft,
      header: isHq.value ? submittedDraft.header : {
        ...submittedDraft.header,
        remark: cabinetRemark(submittedDraft.lines, submittedDraft.header.remark),
      },
      lines: isHq.value ? submittedDraft.lines : submittedDraft.lines.map((line, index) => ({
        ...exportLine(line, submittedDraft.header.includeExtraRemark),
        tradingCompanyEdited: tradingHouseEdits.isEdited(line),
        country: line.sharedCells?.country
          ? cellValue(line, 'country', cells.value.country[index]!, submittedDraft.header) : line.country,
        innerPack: isSimbaHouse(line.tradingCompany) ? shippingNumber(line.innerPack) : undefined,
      })),
      cabinetNumberOverride,
    }, props.variant === 'hq' ? 'hq' : 'dk', submittedId)
    if (!isCurrent()) return
    generatedFilename.value = filename
    emit('notify', number ? `柜单 ${number} 已生成。` : '柜货单已生成。')
    if (!isHq.value && submittedId && editingSheetId.value === submittedId && number) {
      submittedDraft.number = number
      submittedDraft.header.number = number
      cabinetEntry.value = null
    }
    await loadTasks()
    await loadSheets()
  } catch (error) {
    await fail(error)
  } finally {
    exporting.value = false
  }
}

async function loadSheets() {
  sheetLoading.value = true
  clearDownload()
  try {
    sheets.value = await listLoadingSheets(props.factoryId, props.variant === 'hq' ? 'hq' : 'dk')
    const ids = new Set(sheets.value.map((sheet) => sheet.id))
    selectedSheetIds.value = selectedSheetIds.value.filter((id) => ids.has(id))
    const known = loadKnownSheetIds()
    if (known === null) {
      // First visit: current files are historical; only files generated after this point get a dot.
      for (const sheet of sheets.value) {
        window.localStorage.setItem(viewedSheetKey(sheet.id), '1')
      }
      viewedSheetIds.value = Object.fromEntries(sheets.value.map((sheet) => [sheet.id, true]))
      saveKnownSheetIds([...ids])
    } else {
      viewedSheetIds.value = Object.fromEntries(sheets.value.map((sheet) => [sheet.id, window.localStorage.getItem(viewedSheetKey(sheet.id)) === '1']))
      saveKnownSheetIds([...known, ...ids])
    }
  } catch (error) {
    sheetActionId.value = ''
    sheetMessage.value = `读取导出记录失败：${getApiErrorMessage(error)}`
  } finally {
    sheetLoading.value = false
  }
}

function toggleSheet(id: string) {
  selectedSheetIds.value = selectedSheetIds.value.includes(id)
    ? selectedSheetIds.value.filter((value) => value !== id)
    : [...selectedSheetIds.value, id]
  sheetDeleteArmed.value = false
}

function viewedSheetKey(id: string) {
  return `shipping-sheet-viewed:${props.factoryId}:${id}`
}

function knownSheetsKey() {
  return `shipping-sheet-known:${props.factoryId}`
}

function loadKnownSheetIds(): Set<string> | null {
  const raw = window.localStorage.getItem(knownSheetsKey())
  if (!raw) return null
  try {
    const parsed = JSON.parse(raw)
    return new Set(Array.isArray(parsed) ? parsed.map((id) => String(id)) : [])
  } catch {
    return new Set()
  }
}

function saveKnownSheetIds(ids: string[]) {
  window.localStorage.setItem(knownSheetsKey(), JSON.stringify([...new Set(ids)]))
}

function isNewSheet(sheet: LoadingSheetRecord) {
  return !viewedSheetIds.value[sheet.id]
}

function markSheetViewed(sheet: LoadingSheetRecord) {
  viewedSheetIds.value = { ...viewedSheetIds.value, [sheet.id]: true }
  try {
    window.localStorage.setItem(viewedSheetKey(sheet.id), '1')
  } catch {
    // When browser storage is unavailable the current page still tracks read state.
  }
}

async function runSheetAction(sheet: LoadingSheetRecord, action: string, run: () => Promise<string | void>) {
  if (sheetBusy.value) return
  clearDownload()
  sheetBusy.value = true
  sheetActionId.value = sheet.id
  sheetMessage.value = `正在${action} ${sheet.filename || sheet.number}…`
  try {
    sheetMessage.value = await run() ?? ''
  } catch (error) {
    sheetMessage.value = `${action}失败：${await getApiErrorMessageAsync(error)}`
  } finally {
    sheetBusy.value = false
  }
}

function importSheet(sheet: LoadingSheetRecord) {
  return runSheetAction(sheet, '导入', async () => {
    const load = ++draftLoad
    loading.value = false
    const detail = await getLoadingSheet(props.factoryId, sheet.id)
    if (load !== draftLoad) return ''
    restoreDraft({
      sourceFactoryId: detail.sourceFactoryId,
      number: detail.number || sheet.number,
      header: { ...detail.header, number: detail.number || sheet.number },
      lines: (detail.lines ?? []).map(line => ({ ...line, brand: line.brand ?? line.source?.brand ?? '' })),
      totals: detail.totals ?? {},
      taskId: detail.task_id || '',
    }, sheet.id)
    message.value = ''
    await nextTick()
    draftHeading.value?.scrollIntoView?.({ block: 'start' })
    draftHeading.value?.focus({ preventScroll: true })
    return `已导入 ${sheet.filename || sheet.number}（${sheet.number}）`
  })
}

function restoreDraft(value: LoadingDraft, sheetId = '') {
  ++draftLoad
  loading.value = false
  selectedTaskId.value = ''
  loadedTaskId.value = value.taskId
  editingSheetId.value = sheetId
  tableNameEdited.value = !!value.header.tableName?.trim()
  weightMapping.restore(value.lines)
  draft.value = { ...value, sourceFactoryId: value.sourceFactoryId || props.factoryId }
}

function viewSheet(sheet: LoadingSheetRecord, event: MouseEvent) {
  const trigger = event.currentTarget as HTMLElement | null
  return runSheetAction(sheet, '查看', async () => {
    const request = ++sheetDetailRequest
    const detail = await getLoadingSheet(props.factoryId, sheet.id)
    if (request !== sheetDetailRequest) return
    sheetDetailTrigger = trigger
    sheetDetail.value = detail
    markSheetViewed(sheet)
  })
}

function restoreSheetDetailFocus(event: Event) {
  if (sheetDetailTrigger?.isConnected) {
    event.preventDefault()
    sheetDetailTrigger.focus({ preventScroll: true })
  }
  sheetDetailTrigger = null
}

function downloadSheet(sheet: LoadingSheetRecord) {
  return runSheetAction(sheet, '下载', async () => {
    const { factoryId, isCurrent, save } = prepareDownload(sheet.id)
    const { blob, filename } = await downloadLoadingSheet(factoryId, sheet.id)
    if (!isCurrent()) return
    await save(blob, filename || sheet.filename || `${sheet.number}.xls`, 'so')
    if (isCurrent()) markSheetViewed(sheet)
  })
}

function openSheet(sheet: LoadingSheetRecord) {
  if (sheetBusy.value) return
  sheetMessage.value = ''
  clearDownload()
  return showPreview(sheet, sheet.filename || (sheet.number + '.xls'), () => previewLoadingSheet(props.factoryId, sheet.id), () => markSheetViewed(sheet))
}

function showRenamedSheet(sheetId: string, filename: string) {
  sheets.value = sheets.value.map(sheet => sheet.id === sheetId ? { ...sheet, filename } : sheet)
  clearDownload()
  sheetActionId.value = sheetId
  sheetMessage.value = `已改名为 ${filename}`
}

async function bulkDeleteSheets() {
  if (!selectedSheetIds.value.length) return
  if (!sheetDeleteArmed.value) {
    sheetDeleteArmed.value = true
    window.setTimeout(() => { sheetDeleteArmed.value = false }, 5000)
    return
  }
  sheetBusy.value = true
  sheetActionId.value = ''
  try {
    let deleted = 0
    for (const sheetId of [...selectedSheetIds.value]) {
      try {
        await deleteLoadingSheet(props.factoryId, sheetId)
        deleted += 1
      } catch {
        // continue with the remaining records
      }
    }
    selectedSheetIds.value = []
    sheetDeleteArmed.value = false
    sheetDetail.value = null
    await loadSheets()
    sheetMessage.value = `已删除 ${deleted} 份柜货单。`
  } finally {
    sheetBusy.value = false
  }
}

function firstSelectedSheet() {
  return sheets.value.find((sheet) => sheet.id === selectedSheetIds.value[0]) ?? null
}

const filteredSheets = computed(() => {
  const query = sheetSearch.value.trim().toLowerCase()
  if (!query) return sheets.value
  return sheets.value.filter((sheet) => {
    const haystack = [
      ...(sheet.filingCodes ?? []),
      sheet.filename,
      sheet.soNo,
      sheet.contractNo,
      sheet.number,
      sheet.transportCompany,
      sheet.originPort,
    ].join(' ').toLowerCase()
    return haystack.includes(query)
  })
})

const allVisibleSheetsSelected = computed(
  () => filteredSheets.value.length > 0 && filteredSheets.value.every((sheet) => selectedSheetIds.value.includes(sheet.id)),
)

const visibleCopyIds = computed(() => filteredSheets.value.map(sheet => sheet.id).filter(id => selectedSheetIds.value.includes(id)))

function copySheets(sheet?: LoadingSheetRecord) {
  if (sheetLoading.value || sheetBusy.value) return
  sheetDeleteArmed.value = false
  sheetActionId.value = sheet?.id ?? ''
  return copyDocuments(sheet ? [sheet.id] : visibleCopyIds.value)
}

function toggleAllVisibleSheets(event: Event) {
  const checked = (event.target as HTMLInputElement).checked
  selectedSheetIds.value = checked ? filteredSheets.value.map((sheet) => sheet.id) : []
  sheetDeleteArmed.value = false
}

async function viewSelectedSheet(event: MouseEvent) {
  const sheet = firstSelectedSheet()
  if (sheet) await viewSheet(sheet, event)
}

async function openSelectedSheet() {
  const sheet = firstSelectedSheet()
  if (sheet) await openSheet(sheet)
}

watch(selectedTaskId, (id) => saveLastTask(id))
watch([() => props.initialTaskId, () => props.initialTaskRevision], ([taskId]) => {
  if (taskId) {
    selectedTaskId.value = taskId
    void loadDraft()
  }
}, { immediate: true })

onMounted(async () => {
  consumeQueuedPackingLines()
  await loadTasks()
  void loadSheets()
  if (!draft.value && !props.initialDraft && !selectedTaskId.value) {
    const last = typeof window !== 'undefined' && window.localStorage
      ? window.localStorage.getItem(LAST_TASK_KEY)
      : ''
    if (last) {
      selectedTaskId.value = last
      await loadDraft()
    }
  }
})

function blankCabinetHeader(scheduled: LoadingHeader): LoadingHeader {
  return {
    ...scheduled,
    plannedShipDate: '',
    dischargePort: '',
    terminal: '',
    boxRange: '',
    consolidation: '',
    siDeadline: '',
    customsCutoff: '',
    etd: '',
    eta: '',
    warehouseManager: '',
    remark: '',
    destination: '',
    paymentTerms: '',
    shipper: isHuaxingDk.value ? HUAXING_SHIPPER : scheduled.shipper,
    soNo: '',
    contractNo: '',
    bookingNo: '',
    vessel: '',
    voyage: '',
    containerType: '',
    cutoff: '',
    originPort: '',
    destinationCountry: '',
    transportCompany: '',
    tableName: '',
    consignee: '',
    plate: '',
    containerNo: '',
    sealNo: '',
    tareWeight: '',
    filingCode: '',
    truckHead: '',
    cartonMark: '',
    tradingCompany: '',
    brandNote: '',
    tradeTerm: 'FOB',
    shippingClerk: '农建壮',
    preparer: '农建壮',
  }
}

function lineCode(line: LoadingLine) {
  return isHq.value ? (line.filingCode || line.declareCode || '').trim().toUpperCase() : line.filingCode.trim()
}

function mergeScheduleLines(imported: LoadingLine[], scheduled: LoadingLine[], contract: string) {
  const byCode = new Map<string, LoadingLine[]>()
  for (const line of scheduled) {
    const code = lineCode(line)
    if (!code) continue
    byCode.set(code, [...(byCode.get(code) ?? []), line])
  }
  const merged: LoadingLine[] = []
  const emitted = new Set<LoadingLine>()
  for (const line of imported) {
    if (line.factoryReview || line.cartonsEdited || line.cbmOverride != null) {
      merged.push(line)
      continue
    }
    const matches = (byCode.get(lineCode(line)) ?? []).filter(match =>
      !line.actualFactoryId || !match.actualFactoryId || match.actualFactoryId === line.actualFactoryId)
    if (!matches.length) {
      const replacement = retainLineEdits(line, { ...line, id: newId() })
      if (contract && !line.sharedCells?.contract) setLineContract(replacement, contract)
      merged.push(replacement)
      continue
    }
    const groupStart = merged.length
    for (const match of matches) {
      if (emitted.has(match)) continue
      emitted.add(match)
      merged.push(retainLineEdits(line, {
        ...match, ...(isHq.value ? factoryAttribution(line) : {}), id: newId(), contract: match.contract || contract, brand: line.brand || match.brand,
        tradingCompany: line.tradingCompany || match.tradingCompany,
        innerPack: matches.length === 1 ? line.innerPack ?? match.innerPack : match.innerPack,
        category: !isHq.value && line.category ? line.category : match.category,
        ...(matches.length === 1 && line.cartonDimensions !== undefined ? { cartonDimensions: line.cartonDimensions } : {}),
      }))
    }
    if (line.blankAfter && merged.length > groupStart) merged[merged.length - 1]!.blankAfter = true
  }
  if (!merged.length) {
    for (const line of scheduled) {
      emitted.add(line)
      merged.push({ ...line, id: newId(), contract: line.contract || contract })
    }
  }
  return { merged, matched: [...emitted] }
}

async function fillMissingDescriptions(load: number) {
  const currentDraft = draft.value
  if (!currentDraft) return
  const blank = currentDraft.lines.filter((line) => !line.productNames?.display && !String(line.description || '').trim() && String(line.filingCode || line.declareCode || '').trim())
  if (!blank.length) return
  const names = new Map<string, ProductSearchItem>()
  for (const line of blank) {
    if (load !== draftLoad) return
    const code = String(line.filingCode || line.declareCode || '').trim()
    const contract = String(line.contract || '').trim()
    try {
      const items = await searchScheduleProducts(props.factoryId, code)
      const candidates = items.filter((item) => item.product_name && (String(item.product_code || '').replace(/\s+/g, '') === code.replace(/\s+/g, '') || String(item.product_name).includes(code)))
      const hit = candidates.find((item) => contract && String(item.contract_no || '').trim() === contract) || candidates[0]
      if (hit?.product_name) names.set(`${contract}|${code}`, hit)
    } catch {
      // keep descriptions blank when schedule lookup fails
    }
  }
  if (load !== draftLoad || draft.value !== currentDraft) return
  for (const line of currentDraft.lines) {
    if (line.productNames?.display) continue
    const code = String(line.filingCode || line.declareCode || '').trim()
    const contract = String(line.contract || '').trim()
    const hit = names.get(`${contract}|${code}`) || names.get(`|${code}`)
    line.description = productNameForCode(line.description || hit?.product_name, code)
    if (!isHq.value && contract && hit?.contract_no?.trim() === contract && hit.product_code?.trim() === code
      && line.description === hit.product_name) line.productNames ??= sourceProductNames(hit)
  }
}

watch(() => props.initialDraft, async (value) => {
  if (!value) return
  const load = ++draftLoad
  loading.value = false
  draft.value = JSON.parse(JSON.stringify(value)) as LoadingDraft
  if (isHuaxingDk.value) draft.value.header.shipper = HUAXING_SHIPPER
  draft.value.sourceFactoryId ||= props.factoryId
  const mailDraft = draft.value
  editingSheetId.value = ''
  draft.value.lines.forEach(normalizeLine)
  ensureTableName()
  if (!draft.value.header.shippingClerk) draft.value.header.shippingClerk = draft.value.header.preparer || '农建壮'
  if (!draft.value.header.tradeTerm) draft.value.header.tradeTerm = 'FOB'
  // Only a schedule explicitly chosen for this import can override the incoming mail's task.
  if (props.pickedSchedule || !schedulePickedForImport || !selectedTaskId.value) selectedTaskId.value = value.taskId
  schedulePickedForImport = false
  loadedTaskId.value = value.taskId
  message.value = ''
  // Hand-picked schedule rows already contain the complete cargo for this draft.
  if (props.pickedSchedule) return
  const importedContract = (draft.value.header.contractNo || '').trim()
  const importedContracts = new Set(draft.value.lines.map((line) => String(line.contract || '').trim()).filter(Boolean))
  const multiContract = importedContracts.size > 1
  const scheduleTaskId = selectedTaskId.value || value.taskId
  if (scheduleTaskId && !multiContract) {
    try {
      const scheduled = await cabinetDraft(scheduleTaskId)
      if (load !== draftLoad || draft.value !== mailDraft) return
      const importedSo = (draft.value.header.soNo || '').trim()
      const scheduledSo = (scheduled.header.soNo || '').trim()
      const importedContractKey = String(draft.value.header.contractNo || '').replace(/\/\d+$/, '').trim().toLowerCase()
      const scheduledContractKey = String(scheduled.header.contractNo || '').replace(/\/\d+$/, '').trim().toLowerCase()
      const contractMatches = !importedContractKey || !scheduledContractKey || importedContractKey === scheduledContractKey
      const rebooked = Boolean(importedSo && scheduledSo && importedSo !== scheduledSo && contractMatches)
      const target = draft.value.header as unknown as Record<string, string>
      const source = scheduled.header as unknown as Record<string, string>
      const autoTitle = target.tableName === formatTableName(target.transportCompany, target.originPort)
      applyScheduledSailing(draft.value.header, scheduled.header, rebooked)
      if (rebooked) {
        for (const key of ['soNo', 'contractNo', 'bookingNo', 'cutoff', 'containerType']) {
          if (source[key]) target[key] = source[key]
        }
        const originalPort = target.originPort === value.header.originPort
        if (originalPort && source.originPort) target.originPort = source.originPort
        draft.value.header.originPortDetail = originalPort && source.originPort ? source.originPortDetail || '' : ''
        draft.value.header.useDetailedAddress = false
      } else {
        if (!importedContract && scheduled.header.contractNo) {
          draft.value.header.contractNo = scheduled.header.contractNo
        }
        for (const key of ['bookingNo', 'cutoff', 'consignee']) {
          if (!target[key] && source[key]) target[key] = source[key]
        }
      }
      const sameCountrySource = scheduleTaskId === value.taskId
        || (Boolean(importedContractKey) && importedContractKey === scheduledContractKey)
      const incomingCountry = sameCountrySource && !target.destinationCountry?.trim() ? source.destinationCountry : undefined
      if (incomingCountry) target.destinationCountry = incomingCountry
      const contract = (draft.value.header.contractNo || '').trim()
      const { merged, matched } = mergeScheduleLines(draft.value.lines, scheduled.lines, contract)
      if (selectedCabinetCompany !== undefined) tradingHouseEdits.applyHeader(merged, undefined, selectedCabinetCompany)
      draft.value.lines = merged
      if (!scheduled.sourceFactoryId || scheduled.sourceFactoryId === props.factoryId) {
        collectCountries([incomingCountry, ...matched.map(lineCountry)])
      }
      draft.value.lines.filter(line => !line.cartonsEdited).forEach(normalizeLine)
      if (contract && !multiContract) {
        for (const line of draft.value.lines) if (!line.sharedCells?.contract) setLineContract(line, contract)
      }
      if (!draft.value.header.poNo) {
        draft.value.header.poNo = String(
          scheduled.header.poNo
          || scheduled.header.cartonMark
          || draft.value.header.cartonMark
          || draft.value.lines.find((line) => line.cartonMark)?.cartonMark
          || '',
        ).trim()
      }
      if (autoTitle) syncTableName()
      else ensureTableName()
      if (rebooked) {
        message.value = '已按产品编号匹配新排期，合同号 / SO / 订舱号 / 截单日已更新为新排期。'
      }
      await fillMissingDescriptions(load)
      return
    } catch {
      // fall back to the imported document's own lines
    }
  }
  if (load !== draftLoad) return
  await fillMissingDescriptions(load)
  if (load !== draftLoad || draft.value !== mailDraft) return
  syncLineContracts()
  ensureTableName()
  if (!draft.value.header.poNo) {
    draft.value.header.poNo = String(
      draft.value.header.cartonMark
      || draft.value.lines.find((line) => line.cartonMark)?.cartonMark
      || '',
    ).trim()
  }
  if (!draft.value.lines.length) addLine()
}, { immediate: true })
</script>

<template>
  <section class="space-y-4" aria-label="柜货单">
    <div class="rounded-xl border border-emerald-100/80 bg-gradient-to-b from-white to-emerald-50/50 p-4">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div>
          <div class="flex flex-wrap items-center gap-x-3">
            <h2 ref="draftHeading" tabindex="-1" class="scroll-mt-20 text-[16px] font-bold text-emerald-950">柜货单</h2>
            <span v-if="!isHq && draft?.header.customerPickup === true" class="text-sm font-bold text-red-600">客上车出货如下：</span>
          </div>
          <p v-if="isHq" class="mt-0.5 text-[11px] text-slate-500">按 ZURU 盐田柜货模板生成；数量 = 箱数 × 装箱数，毛重/净重 = 每箱重量 × 箱数。</p>
          <p v-else class="mt-0.5 text-[11px] text-slate-500">Casdon 版式 · 新柜单只填数字，例如输入 115 生成 D115柜。</p>
          <p v-if="allContracts.length" class="mt-0.5 text-[11px] font-medium text-emerald-700">合同号：{{ allContracts.join(' / ') }}</p>
        </div>
        <div v-if="!draft" class="flex flex-wrap items-center gap-2">
          <input
            v-model="search"
            type="search"
            aria-label="搜索合同号或备案货号"
            placeholder="合同号 + 备案货号"
            class="h-9 w-[190px] rounded-lg border border-emerald-200 bg-white px-2.5 text-[12px] text-slate-800 outline-none placeholder:text-slate-400 focus:border-emerald-500"
            @keyup.enter="runSearch"
          >
          <button type="button" class="h-9 rounded-lg bg-emerald-700 px-3 text-[12px] font-semibold text-white disabled:opacity-60" :disabled="searching" @click="runSearch">{{ searching ? '同步中…' : '搜索' }}</button>
          <button type="button" class="h-9 rounded-lg border border-emerald-200 bg-white px-3 text-[12px] font-semibold text-emerald-800 hover:bg-emerald-50" @click="emit('back')">← 返回工厂排期</button>
          <button v-if="exportInToolbar" type="button" disabled class="inline-flex h-9 items-center gap-1.5 rounded-lg bg-emerald-700 px-3 text-[12px] font-semibold text-white disabled:opacity-60">
            <FilePlus2 class="size-3.5" aria-hidden="true" />生成柜货单
          </button>
          <select v-if="showSchedulePicker" v-model="selectedTaskId" aria-label="选择工厂排期" class="h-9 max-w-[320px] rounded-lg border border-emerald-200 bg-white px-2 text-[12px]" @change="loadDraft(true)">
            <option value="">选择工厂排期</option>
            <option v-for="task in filteredTasks" :key="task.id" :value="task.id">
              {{ scheduleOptionLabel(task) }}
            </option>
          </select>
        </div>
      </div>
      <p v-if="importedSheet" role="status" class="mt-2 text-[11px] font-medium text-emerald-800">
        已导入 {{ importedSheet.filename }}（{{ importedSheet.number }}）。修改后导出会覆盖这份柜货单。
      </p>
      <p v-if="message" class="mt-2 text-[11px]" :class="message.startsWith('提示：') ? 'text-amber-700' : 'text-rose-600'">{{ message }}</p>
      <p v-if="loading" class="mt-2 text-[11px] text-slate-500">正在按排期生成…</p>
      <p v-else-if="!draft && !showSchedulePicker && !message" class="mt-2 text-[11px] text-slate-500">可从上方「邮件信息资料」导入柜货单，或按下方明细行填写。</p>
    </div>

    <template v-if="draft">
      <div class="shipping-sheet-fields rounded-xl border border-emerald-100/80 bg-white p-4" :class="{ 'mb-1!': exportInToolbar, '@container': !isHq }">
        <ShippingLoadingHeaderLayout :hq="isHq">
          <template #number>
            <label v-if="!isHq && !legacyCabinet" class="min-w-0 text-[11px] font-semibold text-rose-700">D 柜编号
              <span class="mt-1 flex h-9 items-center rounded-lg border bg-white px-2 text-[12px] font-semibold focus-within:ring-2 focus-within:ring-emerald-500"
                :class="cabinetError ? 'border-rose-400' : 'border-emerald-100'">
                <ShippingPrefixSelect v-model="cabinetPrefix" :storage-key="cabinetPrefixKey" label="柜编号前缀"
                  class="text-slate-800 [&>select]:text-rose-700" />
                <input ref="cabinetInput" :value="cabinetDigits" type="text" inputmode="numeric" required
                  aria-label="D 柜编号" :aria-invalid="!!cabinetError" placeholder="填写数字" :disabled="exporting"
                  class="min-w-0 flex-1 px-1 text-slate-800 outline-none" @input="changeCabinetNumber">
                <span aria-hidden="true">柜</span>
              </span>
              <span v-if="cabinetError" role="alert" class="mt-1 block text-rose-700">{{ cabinetError }}</span>
            </label>
            <label v-else class="text-[11px] text-slate-500">柜
              <input v-if="legacyCabinet" :value="cabinetEntry ?? draft.number" placeholder="" maxlength="10" title="当前导入的柜货单编号" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px] font-semibold" @input="changeCabinetNumber">
              <input v-else v-model="draft.header.number" placeholder="" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px] font-semibold">
            </label>
          </template>
          <template #contract>
            <label class="text-[11px] text-slate-500">合同号
              <span class="mt-1 flex gap-1">
                <input v-model="draft.header.contractNo" placeholder="" class="h-9 min-w-0 flex-1 rounded-lg border border-emerald-100 px-2 text-[12px]" @change="applyHeaderContract">
                <button type="button" class="shrink-0 rounded-lg border border-emerald-200 px-2 text-[10px] font-semibold text-emerald-700 disabled:opacity-50" :disabled="recognizing" @click="recognizeContract">
                  {{ recognizing ? '识别中…' : '识别填入' }}
                </button>
              </span>
            </label>
          </template>
          <template #customer>
            <ShippingTradingHouseInput v-model="headerTradingCompany" :factory-id="factoryId" :label="tradingCompanyLabel" />
            <ShippingBrandField v-model="draft.header.brandNote" :factory-id="factoryId" @update:model-value="applyBrandToAll" />
          </template>
          <template #shipper>
            <ShippingContactField v-model="draft.header.shipper" :factory-id="factoryId" kind="shipper"
              :class="{ 'cabinet-shipper': !isHq }" />
            <ShippingContactField v-if="isHq" v-model="draft.header.consignee" :factory-id="factoryId" kind="consignee" />
          </template>
          <template #route>
            <label class="text-[11px] text-slate-500">成交方式
              <select v-model="draft.header.tradeTerm" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
                <option value="FOB">FOB</option>
                <option value="EXW">EXW</option>
                <option value="CIF">CIF</option>
              </select>
            </label>
            <ShippingCountryInput v-model="draft.header.destinationCountry" @change="collectCountries([draft.header.destinationCountry])" />
            <ShippingOriginPortInput :factory-id="factoryId" :model-value="draft.header.originPort" @update:model-value="changeOriginPort"
              :detail="isHq ? undefined : draft.header.originPortDetail || ''" @update:detail="draft.header.originPortDetail = $event"
              v-model:detailed="draft.header.useDetailedAddress" />
          </template>
          <template #containerType>
            <label class="text-[11px] text-slate-500">柜型
              <input v-model="draft.header.containerType" placeholder="" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
            </label>
          </template>
          <template #shipDate>
            <label class="text-[11px] text-slate-500">出货日期
              <input v-model="draft.header.plannedShipDate" type="date" :class="{ 'sheet-value': draft.header.plannedShipDate }"
                class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
            </label>
          </template>
          <template #booking>
            <label class="text-[11px] text-slate-500">订仓号
              <input v-model="draft.header.bookingNo" placeholder="" @input="clearAddressDetail" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
            </label>
          </template>
          <template #so>
            <label class="text-[11px] text-slate-500">SO号码
              <input v-model="draft.header.soNo" placeholder="" type="text" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
            </label>
          </template>
          <template #carrier>
            <ShippingCarrierField :factory-id="factoryId" :model-value="draft.header.transportCompany" @update:model-value="applyFactoryCarrier" />
          </template>
          <template #sailing>
            <label class="text-[11px] text-slate-500">船名
              <input v-model="draft.header.vessel" placeholder="" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
            </label>
            <label class="text-[11px] text-slate-500">航次
              <input v-model="draft.header.voyage" placeholder="" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
            </label>
          </template>
          <template #cutoff>
            <label class="text-[11px] text-slate-500">到货截止日期
              <input type="datetime-local" :value="toDateTimeLocal(draft.header.cutoff)" :class="{ 'sheet-value': toDateTimeLocal(draft.header.cutoff) }"
                class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]" @input="draft.header.cutoff = ($event.target as HTMLInputElement).value">
            </label>
          </template>
          <template #deadlines>
            <label class="text-[11px] text-slate-500">SI 时间
              <input v-model="draft.header.siDeadline" type="datetime-local" :class="{ 'sheet-value': draft.header.siDeadline }"
                class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
            </label>
            <label class="text-[11px] text-slate-500">截关时间
              <input v-model="draft.header.customsCutoff" type="datetime-local" :class="{ 'sheet-value': draft.header.customsCutoff }"
                class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
            </label>
            <div v-for="picker in sailingPickers" :key="picker.key" class="min-w-0 text-[11px] text-slate-500">
              <div class="flex items-center gap-1">
                <label :for="picker.id" class="shrink-0">{{ picker.label }} {{ picker.code }}</label>
                <span v-if="picker.hint" :id="`${picker.id}-hint`" class="truncate text-amber-700" :title="picker.hint">{{ picker.hint }}</span>
                <button v-if="!picker.value && picker.hint" type="button" :aria-label="`清除原${picker.label}时间`" class="shrink-0 text-emerald-700 hover:underline" @click="draft.header[picker.key] = ''">清除</button>
              </div>
              <input :id="picker.id" type="datetime-local" :value="picker.value" :class="{ 'sheet-value': picker.value }"
                :aria-describedby="picker.hint ? `${picker.id}-hint` : undefined"
                class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]" @input="draft.header[picker.key] = ($event.target as HTMLInputElement).value">
            </div>
          </template>
          <template #consolidation>
            <ShippingConsolidationField v-model="draft.header.consolidation" v-model:included="draft.header.includeConsolidation" :factory-id="factoryId" />
          </template>
          <template #container>
            <label v-if="isHq" class="text-[11px] text-slate-500">柜号
              <input v-model="draft.header.containerNo" placeholder="" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
            </label>
            <ShippingCabinetField v-else v-model="draft.header.containerNo" :factory-id="factoryId" kind="containerNo" />
            <label class="text-[11px] text-slate-500">柜重
              <input v-model="draft.header.tareWeight" placeholder="" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
            </label>
          </template>
          <template #seal>
            <label class="text-[11px] text-slate-500">封条号
              <input v-model="draft.header.sealNo" placeholder="" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
            </label>
          </template>
          <template #boxRange>
            <label class="text-[11px] text-slate-500">箱号
              <input v-model="draft.header.boxRange" placeholder="" type="text" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
            </label>
          </template>
          <template #plate>
            <label class="text-[11px] text-slate-500">车牌
              <input v-model="draft.header.plate" placeholder="" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
            </label>
          </template>
          <template #manager>
            <ShippingCabinetField v-model="draft.header.warehouseManager" :factory-id="factoryId" kind="warehouseManager" />
          </template>
          <template #clerk>
            <ShippingContactField :model-value="draft.header.shippingClerk" :factory-id="factoryId"
              kind="clerk" @update:model-value="changeShippingClerk" />
          </template>
          <template #tableName>
            <label class="text-[11px] text-slate-500">表格名称
              <input v-model="draft.header.tableName" placeholder="" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]" @input="tableNameEdited = true">
            </label>
          </template>
          <template #hqDetails>
            <label class="text-[11px] text-slate-500">备案货号
              <input v-model="draft.header.filingCode" placeholder="" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
            </label>
            <label class="text-[11px] text-slate-500">车头注明
              <input v-model="draft.header.truckHead" placeholder="留空使用柜编号" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
            </label>
          </template>
          <template #hqPo>
            <label class="text-[11px] text-slate-500">PO（箱唛）
              <input v-model="draft.header.poNo" placeholder="" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
            </label>
          </template>
        </ShippingLoadingHeaderLayout>
      </div>

      <div class="grid items-center px-1" :class="exportInToolbar
        ? 'mb-1! gap-x-3 gap-y-1 md:grid-cols-[minmax(0,1fr)_auto]'
        : 'gap-y-4'">
        <div class="flex min-w-0 flex-wrap items-center justify-end gap-2" :class="{ 'order-last': exportInToolbar }">
          <input
            v-model="search"
            type="search"
            aria-label="搜索合同号或备案货号"
            placeholder="合同号 + 备案货号"
            class="h-9 w-[190px] rounded-lg border border-emerald-200 bg-white px-2.5 text-[12px] text-slate-800 outline-none placeholder:text-slate-400 focus:border-emerald-500"
            @keyup.enter="runSearch"
          >
          <button type="button" class="h-9 rounded-lg bg-emerald-700 px-3 text-[12px] font-semibold text-white disabled:opacity-60" :disabled="searching" @click="runSearch">{{ searching ? '同步中…' : '搜索' }}</button>
          <ShippingPickupButton v-if="!isHq" v-model="draft.header.customerPickup" :disabled="exporting" />
          <button type="button" class="inline-flex h-9 items-center gap-1.5 rounded-lg bg-emerald-700 px-3 text-[12px] font-semibold text-white transition hover:bg-emerald-800 focus-visible:outline-2 focus-visible:outline-emerald-500 disabled:opacity-60" :disabled="!canExport" title="只生成文档，可在下方列表下载或复制" @click="generate">
            <FilePlus2 class="size-3.5" aria-hidden="true" />{{ exporting ? '生成中…' : '生成柜货单' }}
          </button>
          <button type="button" class="h-9 rounded-lg border border-emerald-200 bg-white px-3 text-[12px] font-semibold text-emerald-800 transition hover:bg-emerald-50" @click="emit('back')">← 返回工厂排期</button>
        </div>

        <div :class="exportInToolbar ? 'flex min-w-0 flex-wrap items-center gap-x-3' : 'contents'">
          <p v-if="allContracts.length" class="min-w-0 break-words text-[11px] font-medium text-emerald-800">合同号：{{ allContracts.join(' / ') }}</p>
          <p class="text-[11px] text-slate-500">{{ isHq ? scheduleRowLookupHint : contractLookupHint }}</p>
        </div>
      </div>
      <ShippingSheetExportResult :filename="generatedFilename" :failure="exportFailure" />
    </template>

    <template v-if="draft || (!showSchedulePicker && !loading)">
      <ShippingCargoFactories v-if="isHq && draft" :factory-id="props.factoryId" :lines="draft.lines" :carrier="draft.header.transportCompany ?? ''" :suggested-carrier="draft.header.factoryCarrier"
        @suggestion="draft.header.factoryCarrier = $event" @carrier="applyFactoryCarrier" />
      <p v-if="!draft" class="px-1 text-[11px] text-slate-500">{{ isHq ? scheduleRowLookupHint : contractLookupHint }}</p>
      <ShippingDetailScroll class="overflow-hidden rounded-xl border border-emerald-100/80 bg-white [container-type:inline-size]">
        <p v-if="weightMapping.incomplete.value" class="px-2 py-1 text-[11px] text-amber-800">部分货号映射未能读取。<button type="button" class="underline" :disabled="weightMapping.pending.value" @click="weightMapping.retry">重新读取</button></p>
        <table class="shipping-sheet-fields w-full min-w-[1260px] text-left text-[11px]">
          <thead class="bg-emerald-50 text-emerald-900/70">
            <tr>
              <th v-if="!isHq" data-pin="number" class="whitespace-nowrap bg-emerald-50 px-2 py-2">序号</th>
              <th data-pin="customer" class="whitespace-nowrap bg-emerald-50 px-2 py-2">{{ tradingCompanyLabel }}</th>
              <th data-pin="contract" scope="col" aria-label="合同号" class="whitespace-nowrap bg-emerald-50 px-2 py-2">合同号<ShippingCellMergeMenu
                v-if="!isHq" field="contract" :lines="sheetLines" :header="draft?.header" :cells="cells.contract"
                @change="changeGroup('contract', $event)" /></th>
              <th class="whitespace-nowrap px-2 py-2">客 PO（箱唛）</th>
              <th class="whitespace-nowrap px-2 py-2">备案货号</th>
              <th class="whitespace-nowrap px-2 py-2">{{ detailLabels.declareCode }}</th>
              <th class="whitespace-nowrap px-2 py-2">{{ detailLabels.description }}</th>
              <th class="whitespace-nowrap px-2 py-2">数量</th>
              <th v-if="showInnerPack" class="whitespace-nowrap px-2 py-2" title="每内箱只数，仅供核对">内装箱</th>
              <th v-if="!isHq" class="whitespace-nowrap px-2 py-2">装箱数</th>
              <th class="whitespace-nowrap px-2 py-2">箱数</th>
              <th class="whitespace-nowrap px-2 py-2" title="单位 kg">{{ detailLabels.gross }}</th>
              <th class="whitespace-nowrap px-2 py-2" title="单位 kg">{{ detailLabels.net }}</th>
              <th class="whitespace-nowrap px-2 py-2" title="单位 m³（CBM）">{{ detailLabels.volume }}</th>
              <th v-if="!isHq" scope="col" aria-label="目的国" class="whitespace-nowrap px-2 py-2">目的国<ShippingCellMergeMenu
                field="country" :lines="sheetLines" :header="draft?.header" :cells="cells.country"
                @change="changeGroup('country', $event)" /></th>
              <th v-if="!isHq" class="whitespace-nowrap px-2 py-2">外箱尺寸（cm）</th>
              <th class="whitespace-nowrap px-2 py-2" title="单位 kg/箱">{{ detailLabels.grossPerCarton }}</th>
              <th class="whitespace-nowrap px-2 py-2" title="单位 kg/箱">{{ detailLabels.netPerCarton }}</th>
              <th v-if="!isHq" class="whitespace-nowrap px-2 py-2 text-center">单箱体积（ft³）</th>
              <th v-if="!isHq" class="whitespace-nowrap px-2 py-2">品牌</th>
              <th v-if="!isHq" scope="col" aria-label="备注" class="whitespace-nowrap px-2 py-2">
                备注<ShippingCellMergeMenu field="remark" :lines="sheetLines" :header="draft?.header" :cells="cells.remark"
                  @change="changeGroup('remark', $event)" />
                <ShippingExtraRemarkButton v-model="remarkOptions.includeExtraRemark" :disabled="exporting" />
              </th>
              <th v-if="showExtraRemark" scope="col" aria-label="备注2" class="whitespace-nowrap px-2 py-2">
                备注2<ShippingCellMergeMenu field="extraRemark" :lines="sheetLines" :header="draft?.header" :cells="cells.extraRemark"
                  @change="changeGroup('extraRemark', $event)" />
              </th>
              <th class="whitespace-nowrap px-2 py-2">玩具类别</th>
              <th v-if="isHq" class="whitespace-nowrap px-2 py-2">部门</th>
              <th class="whitespace-nowrap px-2 py-2">卡板数量</th>
              <th v-if="!isHq" scope="col" aria-label="SO" class="whitespace-nowrap px-2 py-2" title="单个号码在表尾打印。多个号码或手动合并时显示右侧 SO 列，该列不打印。">SO<ShippingCellMergeMenu
                field="so" :lines="sheetLines" :header="draft?.header" :cells="cells.so"
                @change="changeGroup('so', $event)" /></th>
              <th scope="col" class="whitespace-nowrap px-2 py-2 text-center">插入空行</th><th scope="col" aria-label="删除明细"></th>
            </tr>
          </thead>
          <tbody class="divide-y divide-emerald-50">
            <template v-for="(line, index) in sheetLines" :key="line.id">
              <tr data-shipping-detail class="align-top">
                <td v-if="!isHq" data-pin="number" class="bg-white px-2 py-1 tabular-nums">{{ index + 1 }}</td>
                <td data-pin="customer" class="bg-white px-2 py-1">
                  <ShippingTradingHouseInput :label="tradingCompanyLabel" :factory-id="factoryId" :model-value="line.tradingCompany" :row-number="index + 1" @update:model-value="editTradingCompany(line, $event)" />
                </td>
                <ShippingSharedCell data-pin="contract" :class="cells.contract[index]!.span > 1 ? 'bg-emerald-50!' : 'bg-white'" :cell="cells.contract[index]!" :index="index">
                  <input :value="line.contract" placeholder="" :aria-label="`第${index + 1}行合同号`" class="h-7 w-40 rounded border border-emerald-100 px-1"
                    @input="cellInput('contract', index, $event)" @change="matchContract(index)" @keydown.enter="matchContract(index, $event)"
                    @blur="!isHq && !line.filingCode.trim() && rowLookup.match(line, true)">
                  <span v-if="isHq && cells.contract[index]!.span === 1 && lineSo(line) && lineSo(line) !== draft?.header.soNo" class="mt-0.5 block break-all text-[10px] text-slate-600">SO {{ lineSo(line) }}</span>
                </ShippingSharedCell>
                <td class="px-2 py-1"><input v-model="line.cartonMark" :placeholder="line.mailCargo ? '' : draft?.header.poNo ?? ''" :aria-label="`第${index + 1}行客PO`" class="h-7 w-24 rounded border border-emerald-100 px-1"></td>
                <td class="px-2 py-1">
                  <input v-model="line.filingCode" placeholder="" :aria-label="`第${index + 1}行备案货号`" class="h-7 w-28 rounded border border-emerald-100 px-1"
                    @input="rowLookup.clear(line)" @change="rowLookup.match(line)" @keydown.enter="rowLookup.enter($event, line)">
                  <span v-if="showSharedRowSo(line, index)" class="mt-0.5 block break-all text-[10px] text-slate-600">SO {{ lineSo(line) }}</span>
                  <ShippingScheduleRowFeedback :feedback="rowLookup.feedback(line)" :row-number="index + 1" @choose="rowLookup.choose(line, $event)" />
                  <ShippingWeightOptions v-if="!isHq" :key="line.filingCode" :options="weightMapping.options(line)" :weights="line" :unmatched="weightMapping.unmatched(line)" :row-number="index + 1" @choose="weightMapping.choose(line, $event)" />
                </td>
                <td class="px-2 py-1"><input v-model="line.declareCode" placeholder="" :aria-label="`第${index + 1}行${detailLabels.declareCode}`" class="h-7 w-28 rounded border border-emerald-100 px-1"></td>
                <td class="px-2 py-1">
                  <input v-if="isHq" v-model="line.description" placeholder="" class="h-7 w-40 rounded border border-emerald-100 px-1">
                  <ShippingProductNameField v-else :row-number="index + 1" :description="line.description"
                    :lines="sheetLines" @remove-text="applyNameRemoval(sheetLines, $event, draft?.header.transportCompany)"
                    :names="line.productNames" :carrier="draft?.header.transportCompany" @edit="Object.assign(line, $event)"
                    :group="nameGroups[index]" @sync="syncProductNames(sheetLines, index, $event, draft?.header.transportCompany)" />
                </td>
                <td class="px-2 py-1"><input v-model.number="line.quantity" placeholder="" type="number" class="h-7 w-20 rounded border border-emerald-100 px-1 text-right" @input="recalcLine(line)"></td>
                <td v-if="showInnerPack" class="px-2 py-1">
                  <input v-if="isSimbaHouse(line.tradingCompany)" v-model.number="line.innerPack"
                    :aria-label="`第${index + 1}行内装箱`" type="number" min="1" step="1"
                    title="每内箱只数，仅供核对，不参与箱数与重量、体积计算" placeholder="只/箱"
                    class="h-7 w-16 rounded border border-emerald-100 px-1 text-right">
                </td>
                <td v-if="!isHq" class="px-2 py-1">
                  <input v-model.number="line.coefficient" placeholder="" :aria-label="`第${index + 1}行装箱数`" type="number" min="0" class="h-7 w-16 rounded border border-emerald-100 px-1 text-right" @input="recalcLine(line)">
                </td>
                <td class="px-2 py-1">
                  <input :value="line.cartons ?? ''" placeholder="" :aria-label="`第${index + 1}行箱数`" type="number" min="0" step="1"
                    :readonly="isHq" :class="{ 'bg-slate-50': isHq }" class="h-7 w-16 rounded border border-emerald-100 px-1 text-right"
                    :title="isHq ? '数量 ÷ 出箱数，四舍五入取整' : '填写实箱数，清空后按数量和出箱数计算'"
                    @focus="!isHq && initializeShipmentVolume(line)" @input="editCartons(line, $event)" @blur="finishCartonEdit(line)">
                </td>
                <td class="px-2 py-1"><input v-model.number="line.grossWeight" placeholder="" :aria-label="`第${index + 1}行${detailLabels.gross}`" type="number" class="h-7 w-20 rounded border border-emerald-100 bg-slate-50 px-1 text-right" readonly :title="`${detailLabels.grossPerCarton} × 箱数，四舍五入取整`"></td>
                <td class="px-2 py-1"><input v-model.number="line.netWeight" placeholder="" :aria-label="`第${index + 1}行${detailLabels.net}`" type="number" class="h-7 w-20 rounded border border-emerald-100 bg-slate-50 px-1 text-right" readonly :title="`${detailLabels.netPerCarton} × 箱数，四舍五入取整`"></td>
                <td class="px-2 py-1">
                  <input v-if="isHq" v-model.number="line.cbm" placeholder="" type="number" class="h-7 w-16 rounded border border-emerald-100 px-1 text-right">
                  <ShippingCbmInput v-else v-model="line.cbmOverride" v-model:dimensions="line.cartonDimensions" :label="detailLabels.volume"
                    :automatic="shipmentAutomaticCbm(line)" :cartons="line.cartons" :row-number="index + 1"
                    :options="weightMapping.sizes(line)" :loading-sizes="weightMapping.loading.value" />
                </td>
                <ShippingSharedCell v-if="!isHq" :cell="cells.country[index]!" :index="index">
                  <div class="grid w-26 grid-cols-[minmax(0,1fr)_1.5rem]">
                    <input v-model.trim="line.country" :placeholder="countryPlaceholder(line, index) ?? ''" :title="line.country || countryPlaceholder(line, index)"
                      :aria-label="`第${index + 1}行目的国`" autocomplete="off"
                      class="h-7 min-w-0 rounded-l border border-r-0 border-emerald-100 px-1 focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-emerald-500"
                      @input="cellInput('country', index, $event)" @change="collectCountries([line.country])" @keydown.enter="commitCountry($event, line)">
                    <ShippingOptionMenu :model-value="line.country" :factory-id="factoryId" :row-number="index + 1"
                      kind="destinationCountry" label="目的国" :options="countryOptions" :option-key="destinationCountryKey" :notice="countryNotice"
                      @open="collectCountries()" @update:model-value="editCell('country', index, $event)" />
                  </div>
                </ShippingSharedCell>
                <td v-if="!isHq" :class="{ 'sheet-value': cartonSizeLabel(line) !== '—' }"
                  class="whitespace-nowrap px-2 py-1 text-right tabular-nums" title="在总体积栏选择或编辑外箱尺寸">
                  {{ cartonSizeLabel(line) }}
                </td>
                <td class="px-2 py-1"><input v-model.number="line.grossPerCarton" placeholder="" :aria-label="`第${index + 1}行${detailLabels.grossPerCarton}`" type="number" class="h-7 w-20 rounded border border-emerald-100 px-1 text-right" @input="isHq ? recalculateShipmentWeights(line) : weightMapping.manual(line)"></td>
                <td class="px-2 py-1"><input v-model.number="line.netPerCarton" placeholder="" :aria-label="`第${index + 1}行${detailLabels.netPerCarton}`" type="number" class="h-7 w-20 rounded border border-emerald-100 px-1 text-right" @input="isHq ? recalculateShipmentWeights(line) : weightMapping.manual(line)"></td>
                <td v-if="!isHq" class="px-2 py-1">
                  <span :class="{ 'sheet-value': cartonRateLabel(line) !== '—' }"
                    class="flex h-7 min-w-20 items-center justify-center rounded border border-emerald-100 px-1 tabular-nums">{{ cartonRateLabel(line) }}</span>
                </td>
                <td v-if="!isHq" class="px-2 py-1">
                  <ShippingBrandField :factory-id="factoryId" :row-number="index + 1" :model-value="line.brand"
                    @update:model-value="brandEdits.edit(line, $event)" />
                </td>
                <ShippingSharedCell v-if="!isHq" :cell="cells.remark[index]!" :index="index" :whole-remark="wholeRemark">
                  <input v-if="draft && wholeRemark" v-model="draft.header.remark" placeholder="" aria-label="备注" title="整柜共用"
                    class="h-7 w-40 rounded border border-emerald-100 px-1">
                  <input v-else v-model="line.cabinetRemark" placeholder="" :aria-label="`第${index + 1}行备注`"
                    class="h-7 w-40 rounded border border-emerald-100 px-1" @input="cellInput('remark', index, $event)">
                </ShippingSharedCell>
                <ShippingSharedCell v-if="showExtraRemark" :cell="cells.extraRemark[index]!" :index="index">
                  <input v-model="line.extraRemark" data-extra-remark placeholder="" :aria-label="`第${index + 1}行备注2`" :title="line.extraRemark || undefined"
                    class="h-7 w-40 rounded border border-emerald-100 px-1" @input="cellInput('extraRemark', index, $event)">
                </ShippingSharedCell>
                <td class="px-2 py-1">
                  <ShippingToyCategoryField v-if="!isHq" v-model="line.category" mode="line" :prefix="`第${index + 1}行`" />
                  <input v-else v-model="line.category" placeholder="" class="h-7 w-16 rounded border border-emerald-100 px-1">
                </td>
                <td v-if="isHq" class="px-2 py-1"><input v-model="line.department" placeholder="" class="h-7 w-10 rounded border border-emerald-100 px-1"></td>
                <td class="px-2 py-1"><input v-model.number="line.pallet" type="number" min="0" step="0.5" placeholder="0" aria-label="卡板数量" :title="isHq ? '仅用于页面记录与卡板统计' : '同步写入柜单，按原版隐藏'" class="h-7 w-16 rounded border border-emerald-100 px-1 text-right tabular-nums"></td>
                <ShippingSharedCell v-if="!isHq" :cell="cells.so[index]!" :index="index">
                  <input :value="lineSo(line)" :aria-label="`第${index + 1}行SO`" placeholder="明细 SO"
                    class="h-7 w-36 rounded border border-emerald-100 px-1" @input="cellInput('so', index, $event)">
                </ShippingSharedCell>
                <td class="px-2 py-1 text-center">
                  <ShippingSpacerButton v-if="draft" :row-number="index + 1" :active="line.blankAfter" @toggle="line.blankAfter = !line.blankAfter" />
                </td>
                <td class="px-2 py-1 text-center">
                  <button v-if="draft" type="button" class="text-rose-500 hover:text-rose-700" aria-label="删除明细" @click="removeLine(index)"><Trash2 class="size-3.5" /></button>
                </td>
              </tr>
              <tr v-if="line.blankAfter" aria-label="空白分隔行">
                <td v-for="(width, position) in spacerWidths(cells, index, detailColumns, showExtraRemark)" :key="position" :colspan="width" class="h-6 bg-white"></td>
              </tr>
            </template>
            <tr v-if="draft && !isHq">
              <td :colspan="detailColumns" class="p-0">
                <ShippingLoadingNotes v-model="draft.header.photoNote" :factory-id="factoryId" />
              </td>
            </tr>
            <tr class="bg-emerald-50/60 font-semibold text-emerald-950">
              <td data-pin="summary" class="bg-emerald-50 px-2 py-1" :colspan="isHq ? 2 : 3">
                <div class="flex flex-wrap items-center gap-2 whitespace-nowrap">
                  合计
                  <button v-if="draft" type="button" class="inline-flex h-7 items-center gap-1.5 rounded-lg border border-emerald-200 bg-white px-3 text-xs font-semibold text-emerald-800 hover:bg-emerald-50 focus-visible:ring-2 focus-visible:ring-emerald-400" @click="addLine">
                    <Plus class="size-3.5" aria-hidden="true" />添加明细
                  </button>
                  <ShippingContractMailSo v-if="!isHq" :factory-id="factoryId" :lines="sheetLines" :disabled="mailImportDisabled"
                    @apply-many="applyManyMailSo" @import-lines="importMailLines" />
                  <ShippingShipmentMatch v-if="isHuaxingDk" :factory-id="factoryId" :lines="sheetLines"
                    :country-fallback="draft?.header.destinationCountry" :disabled="mailImportDisabled" @apply="applyShipmentFill" />
                </div>
              </td>
              <td colspan="4"></td>
              <td class="px-2 py-2 text-right">{{ totals.quantity }}</td>
              <td v-if="showInnerPack"></td>
              <td v-if="!isHq"></td>
              <td class="px-2 py-2 text-right">{{ totals.cartons }}</td>
              <td class="px-2 py-2 text-right">{{ totals.grossWeight }}</td>
              <td class="px-2 py-2 text-right">{{ totals.netWeight }}</td>
              <td class="px-2 py-2 text-right">{{ totals.cbm.toFixed(2) }}</td>
              <td :colspan="isHq ? 4 : 8 + Number(showExtraRemark)"></td>
              <td class="px-2 py-2 text-right tabular-nums">{{ totals.pallet }}</td>
              <td :colspan="isHq ? 2 : 3"></td>
            </tr>
          </tbody>
        </table>
      </ShippingDetailScroll>
    </template>

    <div class="rounded-xl border border-emerald-100/80 bg-white p-3">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="flex items-center gap-2">
          <h3 class="text-[13px] font-bold text-emerald-950">{{ isHq ? '已导出HQ柜出货' : '已导出柜货单' }}</h3>
          <span class="rounded-full bg-emerald-50 px-2 py-0.5 text-[10px] font-semibold text-emerald-700">{{ filteredSheets.length }}/{{ sheets.length }}</span>
        </div>
        <div class="flex flex-wrap items-center gap-2">
          <input
            v-model="sheetSearch"
            type="search"
            aria-label="搜索备案货号或文件名"
            placeholder="搜索备案货号 / 文件名"
            class="h-7 w-[190px] rounded border border-emerald-200 bg-white px-2 text-[11px] text-slate-700 outline-none placeholder:text-slate-400 focus:border-emerald-500"
          >
          <button type="button" class="h-7 rounded border border-slate-200 px-2 text-[11px] text-slate-600 disabled:opacity-40" :disabled="selectedSheetIds.length !== 1 || sheetBusy" @click="viewSelectedSheet">查看文件</button>
          <button type="button" class="h-7 rounded border border-emerald-200 px-2 text-[11px] font-semibold text-emerald-700 disabled:opacity-40" :disabled="selectedSheetIds.length !== 1 || sheetBusy" @click="openSelectedSheet">打开文件</button>
          <label class="inline-flex items-center gap-1 text-[10px] font-medium text-slate-500">
            <input type="checkbox" aria-label="全选已导出柜货单" :checked="allVisibleSheetsSelected" @change="toggleAllVisibleSheets">
            全选
          </label>
          <button type="button" class="inline-flex h-7 items-center gap-1 rounded border border-emerald-200 px-2 text-[11px] font-semibold text-emerald-700 hover:bg-emerald-50 disabled:opacity-40"
            :disabled="!visibleCopyIds.length || sheetBusy || sheetLoading" title="复制当前列表勾选的 Excel 文件到剪贴板" @click="copySheets()">
            <Copy class="size-3" />复制文档{{ visibleCopyIds.length ? ` (${visibleCopyIds.length})` : '' }}
          </button>
          <button
            type="button"
            class="h-7 rounded border px-2 text-[11px] font-semibold disabled:opacity-40"
            :class="sheetDeleteArmed ? 'border-rose-300 bg-rose-50 text-rose-700' : 'border-rose-200 text-rose-600'"
            :disabled="!selectedSheetIds.length || sheetBusy"
            @click="bulkDeleteSheets"
          >{{ sheetDeleteArmed ? `确认删除 ${selectedSheetIds.length} 份` : `批量删除${selectedSheetIds.length ? ` (${selectedSheetIds.length})` : ''}` }}</button>
          <button type="button" class="h-7 rounded border border-slate-200 px-2 text-[11px] text-slate-600" :disabled="sheetLoading || sheetBusy" @click="loadSheets">刷新</button>
          <button type="button" class="h-7 rounded border border-slate-200 px-2 text-[11px] text-slate-600" :aria-expanded="sheetPanelOpen" @click="sheetPanelOpen = !sheetPanelOpen">{{ sheetPanelOpen ? '收起' : '展开' }}</button>
        </div>
      </div>

      <template v-if="!sheetActionId || !sheetPanelOpen || !filteredSheets.some(sheet => sheet.id === sheetActionId)">
        <ShippingDownloadFeedback v-if="sheetDownloadReceipt" :receipt="sheetDownloadReceipt" class="mt-2" />
        <p v-else-if="sheetMessage" role="status" class="mt-2 text-[11px]" :class="sheetBusy ? 'text-slate-600' : sheetMessage.startsWith('已') ? 'text-emerald-700' : 'text-rose-600'">{{ sheetMessage }}</p>
        <ShippingCopySetup v-else-if="copySetup" :reason="copySetup" @close="copySetup = ''" />
      </template>

      <template v-if="sheetPanelOpen">

      <div v-if="sheets.length" class="mt-2 overflow-x-auto">
        <table class="w-full min-w-[760px] text-left text-[11px]">
          <thead class="bg-emerald-50 text-emerald-900/70">
            <tr>
              <th class="w-8 px-2 py-1.5"></th>
              <th class="px-2 py-1.5">文件名</th>
              <th class="px-2 py-1.5">备案货号</th>
              <th class="px-2 py-1.5">柜号</th>
              <th class="px-2 py-1.5">建表时间</th>
              <th class="px-2 py-1.5">SO</th>
              <th class="px-2 py-1.5">合同号</th>
              <th class="px-2 py-1.5 text-right">操作</th>
            </tr>
          </thead>
          <tbody class="divide-y divide-emerald-50">
            <template v-for="sheet in filteredSheets" :key="sheet.id">
            <tr class="hover:bg-emerald-50/50">
              <td class="px-2 py-1.5"><input type="checkbox" :aria-label="`选择 ${sheet.filename}`" :checked="selectedSheetIds.includes(sheet.id)" @change="toggleSheet(sheet.id)"></td>
              <td class="max-w-[300px] px-2 py-1.5"><button type="button" class="inline-flex max-w-full items-center gap-1.5 font-semibold text-emerald-800 hover:underline" :title="sheet.filename" :aria-disabled="sheetBusy" @click="viewSheet(sheet, $event)"><span v-if="isNewSheet(sheet)" class="size-2 shrink-0 rounded-full bg-rose-500" :data-sheet-id="sheet.id" aria-label="新文件"></span><span class="truncate">{{ sheet.filename || `${sheet.number}.xls` }}</span></button></td>
              <td class="px-2 py-1.5 tabular-nums text-slate-600">{{ (sheet.filingCodes ?? []).join(' / ') || '—' }}</td>
              <td class="px-2 py-1.5 tabular-nums">{{ sheet.number }}</td>
              <td class="px-2 py-1.5 tabular-nums">{{ sheetDateTime(sheet.sheetDate, sheet.createdAt) }}</td>
              <td class="px-2 py-1.5">{{ sheet.soNo || '—' }}</td>
              <td class="px-2 py-1.5">{{ sheet.contractNo || '—' }}</td>
              <td class="px-2 py-1.5 text-right whitespace-nowrap [&_button[aria-disabled=true]]:opacity-50">
                <button type="button" class="mr-2 text-teal-700" :aria-disabled="sheetBusy" @click="importSheet(sheet)">导入</button>
                <button type="button" class="mr-2 text-emerald-700" :aria-disabled="sheetBusy" @click="downloadSheet(sheet)">下载</button>
                <button v-if="isHq" type="button" class="mr-2 text-emerald-700" :aria-disabled="sheetBusy" @click="viewSheet(sheet, $event)">查看</button>
                <button type="button" class="mr-2 text-emerald-700" :aria-disabled="sheetBusy" @click="openSheet(sheet)">打开</button>
                <ShippingExportRenameAction v-if="!isHq" :filename="sheet.filename || `${sheet.number}.xls`" :disabled="sheetBusy || sheetLoading || exporting"
                  :rename="filename => renameLoadingSheet(factoryId, sheet.id, filename)" @renamed="showRenamedSheet(sheet.id, $event)" />
                <button type="button" class="mr-2 text-emerald-700 hover:underline disabled:opacity-40" :disabled="sheetBusy || sheetLoading" :aria-label="`复制文档 ${sheet.filename}`" title="复制此 Excel 文件到剪贴板" @click="copySheets(sheet)">复制</button>
                <button type="button" class="max-w-[110px] truncate rounded border border-rose-200 px-1.5 py-0.5 text-[10px] text-rose-600" :aria-disabled="sheetBusy" :title="exceptions[sheet.id] || '异常处理'" @click="openException(sheet)">{{ exceptions[sheet.id] || '异常' }}</button>
              </td>
            </tr>
            <tr v-if="(sheetDownloadReceipt || sheetMessage || copySetup) && sheetActionId === sheet.id">
              <td colspan="8" class="px-2 py-1.5 text-right">
                <ShippingDownloadFeedback v-if="sheetDownloadReceipt" :receipt="sheetDownloadReceipt" />
                <p v-else-if="sheetMessage" role="status" class="whitespace-normal break-all" :class="sheetBusy ? 'text-slate-600' : sheetMessage.startsWith('已') ? 'text-emerald-700' : 'text-rose-600'">{{ sheetMessage }}</p>
                <ShippingCopySetup v-else-if="copySetup" :reason="copySetup" @close="copySetup = ''" />
                <a v-if="sheetDownloadHref" :href="sheetDownloadHref" download target="_blank" rel="noopener" class="text-emerald-700 underline">使用浏览器下载</a>
              </td>
            </tr>
            </template>
          </tbody>
        </table>
      </div>
      <p v-else class="mt-2 text-[11px] text-slate-400">暂无导出记录；导出一份柜货单后会出现在这里。</p>

      </template>
    </div>

    <Dialog :open="Boolean(sheetDetail)" @update:open="open => { if (!open) sheetDetail = null }">
      <DialogContent class="max-w-lg gap-3" @close-auto-focus="restoreSheetDetailFocus">
        <DialogTitle>柜货单详情</DialogTitle>
        <DialogDescription>{{ sheetDetail?.filename }}</DialogDescription>
        <div v-if="sheetDetail" class="grid gap-2 text-[12px] sm:grid-cols-2">
          <p><span class="text-slate-400">柜号：</span>{{ sheetDetail.number }}</p>
          <p><span class="text-slate-400">建表时间：</span>{{ sheetDateTime(sheetDetail.sheetDate, sheetDetail.createdAt) }}</p>
          <p><span class="text-slate-400">SO：</span>{{ sheetDetail.header.soNo || '—' }}</p>
          <p><span class="text-slate-400">合同号：</span>{{ sheetDetail.header.contractNo || '—' }}</p>
          <p><span class="text-slate-400">运输公司：</span>{{ sheetDetail.header.transportCompany || '—' }}</p>
          <p><span class="text-slate-400">明细行数：</span>{{ sheetDetail.lines.length }}</p>
          <p><span class="text-slate-400">数量：</span>{{ sheetDetail.totals.quantity ?? 0 }}</p>
          <p><span class="text-slate-400">CBM：</span>{{ sheetDetail.totals.cbm ?? 0 }}</p>
          <p><span class="text-slate-400">卡板数量：</span>{{ sheetDetail.lines.reduce((acc, item) => acc + (Number(item.pallet) || 0), 0) }}</p>
        </div>
      </DialogContent>
    </Dialog>

    <ShippingWorkbookPreviewModal
      v-if="preview"
      :filename="preview.filename"
      :sheets="preview.sheets"
      :loading="preview.loading"
      :preview-error="preview.error"
      can-download
      :download-busy="sheetBusy"
      :status-message="sheetMessage"
      :download-receipt="sheetDownloadReceipt"
      :browser-download-href="shippingHistoryDownloadUrl('loading', factoryId, preview.record.id)"
      @close="closePreview"
      @download="downloadSheet(preview.record)"
    />
      <div v-if="exceptionSheet" class="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4" @click.self="exceptionSheet = null">
        <div class="max-h-[90vh] w-full max-w-xl overflow-y-auto rounded-xl bg-white p-4 shadow-xl" role="dialog" aria-label="柜货单异常处理">
          <div class="flex items-center justify-between">
            <h3 class="text-[14px] font-bold text-emerald-950">异常处理 · {{ exceptionSheet.filename }}</h3>
            <button type="button" class="text-slate-400 hover:text-slate-600" @click="exceptionSheet = null">关闭</button>
          </div>
          <div class="mt-3 grid gap-2 sm:grid-cols-2">
            <label class="text-[11px] text-slate-500">异常原因<select v-model="exceptionForm.reason" class="mt-1 h-8 w-full rounded border border-rose-200 px-2 text-[12px]"><option value="">无</option><option v-for="reason in exceptionReasons" :key="reason" :value="reason">{{ reason }}</option></select></label>
            <label class="text-[11px] text-slate-500">合同号<input v-model="exceptionForm.contractNo" class="mt-1 h-8 w-full rounded border border-emerald-200 px-2 text-[12px]"></label>
            <label class="text-[11px] text-slate-500">柜 S/O<input v-model="exceptionForm.soNo" class="mt-1 h-8 w-full rounded border border-emerald-200 px-2 text-[12px]"></label>
            <label class="text-[11px] text-slate-500">船名<input v-model="exceptionForm.vessel" class="mt-1 h-8 w-full rounded border border-emerald-200 px-2 text-[12px]"></label>
            <label class="text-[11px] text-slate-500">航次<input v-model="exceptionForm.voyage" class="mt-1 h-8 w-full rounded border border-emerald-200 px-2 text-[12px]"></label>
            <label class="text-[11px] text-slate-500">车牌<input v-model="exceptionForm.plate" class="mt-1 h-8 w-full rounded border border-emerald-200 px-2 text-[12px]"></label>
            <label class="text-[11px] text-slate-500">柜号<input v-model="exceptionForm.containerNo" class="mt-1 h-8 w-full rounded border border-emerald-200 px-2 text-[12px]"></label>
            <label class="text-[11px] text-slate-500">封条号<input v-model="exceptionForm.sealNo" class="mt-1 h-8 w-full rounded border border-emerald-200 px-2 text-[12px]"></label>
            <label class="text-[11px] text-slate-500">空柜重<input v-model="exceptionForm.tareWeight" class="mt-1 h-8 w-full rounded border border-emerald-200 px-2 text-[12px]"></label>
          </div>
          <div class="mt-4 flex justify-end gap-2">
            <button type="button" class="h-8 rounded-lg border border-emerald-200 px-3 text-[12px] font-semibold text-emerald-800" @click="exceptionSheet = null">取消</button>
            <button type="button" class="h-8 rounded-lg bg-emerald-700 px-4 text-[12px] font-semibold text-white disabled:opacity-60" :disabled="exceptionSaving" @click="saveException">{{ exceptionSaving ? '保存中…' : '保存异常处理' }}</button>
          </div>
        </div>
      </div>
  </section>
</template>
