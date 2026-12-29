<script setup lang="ts">
import './shippingSheetFields.css'
import ShippingCargoFactories from './ShippingCargoFactories.vue'
import ShippingCabinetField from './ShippingCabinetField.vue'
import ShippingConsolidationField from './ShippingConsolidationField.vue'
import ShippingOptionMenu from './ShippingOptionMenu.vue'
import ShippingAddressToggle from './ShippingAddressToggle.vue'
import ShippingAddressInput from './ShippingAddressInput.vue'
import ShippingLoadingNotes from './ShippingLoadingNotes.vue'
import { formatBusinessDate, parseBusinessTimestamp } from '@/lib/dateTime'
import { clearFactoryAttribution, factoryAttribution } from './factoryAttribution'
import ShippingCountryInput from './ShippingCountryInput.vue'
import ShippingSpacerButton from './ShippingSpacerButton.vue'
import ShippingPrefixSelect from './ShippingPrefixSelect.vue'
import ShippingDetailScroll from './ShippingDetailScroll.vue'
import ShippingContractMailSo from './ShippingContractMailSo.vue'
import ShippingShipmentMatch from './ShippingShipmentMatch.vue'
import { applyShipmentFill } from './shipmentMatch'
import { createContractMailSo, sameMailContract, type MailSoLink } from './contractMailSo'
import { createPendingMailRows, fillMailHeader, mailCargoAction, validMailCargoImport, type MailCargoImport } from './contractMailCargo'
import ShippingCellMergeMenu from './ShippingCellMergeMenu.vue'
import ShippingExtraRemarkButton from './ShippingExtraRemarkButton.vue'
import ShippingSharedCell from './ShippingSharedCell.vue'
import { columnCells, exportLine, freeWidths, setCellGroup, sharedLabels, type CellRange, type CellSelection } from './cabinetCellMerges'
import { newId } from './ids'
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { FilePlus2, Plus, Trash2, X } from '@lucide/vue'
import ShippingPickupButton from './ShippingPickupButton.vue'
import { getApiErrorMessage } from '@/lib/http'
import {
  draftBulkTruckSheet,
  exportBulkTruckSheet,
  getGeneratedDoc,
  searchScheduleProducts,
  type BulkTruckDraft,
  type BulkTruckHeader,
  type BulkTruckLine,
  type ProductSearchItem,
  type TruckSharedField,
  type ShippingMailLine,
} from '@/api/shippingMail'
import ShippingSheetExportResult from './ShippingSheetExportResult.vue'
import { useSheetGeneration } from './useSheetGeneration'
import { productNameForCode } from './productName'
import ShippingProductNameField from './ShippingProductNameField.vue'
import { applyNameRemoval, productNameGroups, sourceProductNames, syncProductNames, type CabinetNameEdit } from './cabinetProductNames'
import { cartonRateLabel, cartonsFromPacking, editShipmentCartons, initializeShipmentVolume, updateShipmentCartons, updateShipmentVolume, normalizeShipmentLine, shipmentAutomaticCbm, shipmentLineCbm, shippingNumber } from './shipmentNumbers'
import ShippingCbmInput from './ShippingCbmInput.vue'
import { cartonCbmFromSpecification, readCartonDimensions } from './cartonDimensions'
import { commonPackingListHeader, factoryScheduleLineSource } from './shippingLoadingSources'
import { formatTruckTableName, manualTruckTableName } from './truckTableName'
import ShippingBrandField from './ShippingBrandField.vue'
import { packingImportVersion, takePackingLines } from './packingImportQueue'
import ShippingCarrierField from './ShippingCarrierField.vue'
import ShippingContactField from './ShippingContactField.vue'
import { HUAXING_SHIPPER } from './contracts'
import { companyTitles, draftShipper } from './shippingShipper'
import ShippingTradingHouseInput from './ShippingTradingHouseInput.vue'
import { isSimbaHouse } from './shippingTradingHouseOptions'
import { createShipmentLineEdits } from './shipmentLineEdits'
import ShippingWeightOptions from './ShippingWeightOptions.vue'
import { useShipmentWeightMapping, setShipmentWeights } from './useShipmentWeightMapping'
import ShippingScheduleRowFeedback from './ShippingScheduleRowFeedback.vue'
import ShippingTruckExportHistory from './ShippingTruckExportHistory.vue'
import { contractLookupHint, useFactoryScheduleRowLookup } from './useFactoryScheduleRowLookup'

const props = defineProps<{
  factoryId: string
  initialTaskId?: string
  initialTaskRevision?: number
  initialHeader?: Record<string, unknown> | null
  initialLines?: Array<Record<string, unknown>> | null
  pickedSchedule?: boolean
}>()
const emit = defineEmits<{ notify: [message: string]; back: []; 'choice-imported': [] }>()

const selectedTaskId = ref('')
const LAST_TASK_KEY = `shipping-truck-last-task:${props.factoryId}`
const search = ref('')
const searching = ref(false)
const searchMessage = ref('')
const historyVersion = ref(0)
const draft = ref<BulkTruckDraft | null>(null)
const tradingHouseEdits = createShipmentLineEdits('tradingHouse')
const brandEdits = createShipmentLineEdits('brand')
const remarkEdits = createShipmentLineEdits('remark')
const companyTitle = computed(() => companyTitles[props.factoryId] ?? '')
const starterHeader = ref(emptyTruckHeader())
const sheetHeader = computed(() => draft.value?.header ?? starterHeader.value)
const fixedShipper = computed(() => props.factoryId === 'huaxing')
const truckShipper = computed({
  get: () => fixedShipper.value ? HUAXING_SHIPPER : sheetHeader.value.shipper,
  set: (value: string) => {
    if (!fixedShipper.value) sheetHeader.value.shipper = value
  },
})

function truckDigits(value: unknown) {
  const text = String(value ?? '').normalize('NFKC').trim()
  return text ? text.match(/^[A-Za-z]*\s*([0-9]+)\s*车?$/)?.[1] : ''
}

// A historical W-series trip keeps its original value until explicitly replaced.
const vehiclePrefix = ref('D')
const vehiclePrefixKey = computed(() => `truck:${props.factoryId}`)
watch(() => sheetHeader.value.vehicle, (value) => {
  const prefix = /^([A-Za-z]+)\d+/.exec(String(value || '').trim())?.[1]
  if (prefix) vehiclePrefix.value = prefix.toUpperCase()
})
const vehicleDigits = computed(() => truckDigits(sheetHeader.value.vehicle))
function changeTruckNumber(event: Event) {
  const input = event.target as HTMLInputElement
  const digits = truckDigits(input.value)
  if (digits === undefined) {
    input.value = vehicleDigits.value ?? sheetHeader.value.vehicle
    return
  }
  if (input.value !== digits) input.value = digits
  sheetHeader.value.vehicle = digits ? vehiclePrefix.value + digits : ''
}

function draftVehicle(value: unknown) {
  const digits = truckDigits(value)
  return digits ? 'D' + digits : ''
}

// A reopened sheet is a new form. Keep its preparation day independent of the source and shipping dates.
let dayTimer: number | undefined
function refreshPreparedDate() {
  const now = new Date()
  const today = formatBusinessDate(now.toISOString())
  sheetHeader.value.preparedDate = today
  const midnight = parseBusinessTimestamp(today)!
  window.clearTimeout(dayTimer)
  dayTimer = window.setTimeout(refreshPreparedDate, midnight + 86_400_000 - now.getTime())
}
watch(sheetHeader, refreshPreparedDate, { immediate: true })
onUnmounted(() => window.clearTimeout(dayTimer))
const headerTradingHouse = computed({
  get: () => sheetHeader.value.tradingHouse ?? '',
  set: syncHeaderTradingHouse,
})
const DEFAULT_COUNTRY = '中国'
const starterLines = ref([emptyTruckLine()])
const sheetLines = computed(() => draft.value?.lines ?? starterLines.value)
const mailSo = createContractMailSo<BulkTruckLine>(() => sheetLines.value, true)
const headerLinkedLines = computed(() => sheetLines.value.filter(line => !line.mailCargo))
const hasMailCargo = computed(() => headerLinkedLines.value.length !== sheetLines.value.length)
const nameGroups = computed(() => productNameGroups(sheetLines.value))
const sheetSo = computed(() => {
  const numbers = new Map<string, string>()
  function add(source: unknown) {
    if (typeof source !== 'string') return
    for (const part of source.split(/[\r\n,，;；、]+/)) {
      const number = part.trim()
      const key = number.toLowerCase()
      if (number && number !== '看右侧' && !numbers.has(key)) numbers.set(key, number)
    }
  }
  for (const line of sheetLines.value) add(line.so)
  if (!numbers.size) {
    const fromHeader = sheetHeader.value.mailSoNumbers
    if (Array.isArray(fromHeader)) fromHeader.forEach(add)
    for (const line of sheetLines.value) add(line.mailSo)
  }
  return [...numbers.values()]
})
const showShippingNote = ref(false)
const showInnerPack = computed(() => sheetLines.value.some(line => isSimbaHouse(line.tradingHouse)))
const countryColumn = computed(() => showInnerPack.value ? 15 : 14)
const sharedFields = ['country', 'so', 'remark', 'extraRemark'] as const
const endFields = computed(() => sheetHeader.value.includeExtraRemark === true
  ? ['remark', 'extraRemark', 'so'] as const : ['remark', 'so'] as const)
const detailColumnCount = computed(() => countryColumn.value + 8 + Number(showShippingNote.value) + endFields.value.length)
const cells = computed(() => ({
  country: columnCells(sheetLines.value, 'country'),
  so: columnCells(sheetLines.value, 'so'),
  remark: columnCells(sheetLines.value, 'remark'),
  extraRemark: columnCells(sheetLines.value, 'extraRemark'),
}))

function spacerWidths(index: number) {
  const columns = detailColumnCount.value
  return freeWidths([
    cells.value.country[index]!.last > index && countryColumn.value,
    ...endFields.value.map((field, offset) => cells.value[field][index]!.last > index && columns - 2 - endFields.value.length + offset),
  ], columns)
}

// A merged SO may span several contracts. Split it only when the row values diverge.
function splitConflictingSoGroups() {
  const lines = sheetLines.value
  const column = cells.value.so
  for (const [index, row] of lines.entries()) {
    if (!row.sharedCells?.so) continue
    const cell = column[index]!
    if (row.so !== lines[cell.first]!.so) setCellGroup(lines, 'so', cell, false)
  }
}

function inheritMailSo(line: BulkTruckLine, previous?: BulkTruckLine) {
  if (mailSo.inherit(line, previous) && line.sharedCells?.so) splitConflictingSoGroups()
}

function editContract(line: BulkTruckLine) {
  rowLookup.clear(line)
  inheritMailSo(line)
}

function editTradingHouse(line: BulkTruckLine, value: string) {
  tradingHouseEdits.edit(line, value)
  line.tradingHouseEdited = true
}

function editCell(field: TruckSharedField, index: number, value: string) {
  const { first, last } = cells.value[field][index]!
  for (let i = first; i <= last; i++) {
    const line = sheetLines.value[i]!
    if (field === 'remark') remarkEdits.edit(line, value)
    else if (field === 'extraRemark') line.extraRemark = value
    else {
      if (field === 'so' && line.so !== value) mailSo.forget(line)
      line[field] = value
      line[`${field}Edited`] = true
    }
  }
}

function changeGroup(field: TruckSharedField, range: CellRange | CellSelection) {
  const lines = sheetLines.value
  const column = cells.value[field]
  if (range.first < 0 || range.last >= lines.length || range.first >= range.last) return
  // Split any partially selected groups before assigning the new range.
  setCellGroup(lines, field, { first: column[range.first]!.first, last: column[range.last]!.last }, false)
  if ('value' in range) {
    setCellGroup(lines, field, range, true)
    editCell(field, range.first, range.value)
  }
}

function editProductName(line: BulkTruckLine, edit: CabinetNameEdit) {
  line.name = edit.description
  line.productNames = edit.productNames
}

function retainGroupValues(line: BulkTruckLine, mapped: BulkTruckLine) {
  if (line.productNames?.display) {
    mapped.name = line.name
    mapped.productNames = line.productNames
  } else if (line.name === mapped.name && line.filingCode === mapped.filingCode && line.contract === mapped.contract) {
    mapped.productNames ??= line.productNames
  }
  if (line.extraRemark !== undefined) mapped.extraRemark = line.extraRemark
  if (line.sharedCells) {
    mapped.sharedCells = { ...line.sharedCells }
    for (const field of sharedFields) {
      if (!line.sharedCells[field]) continue
      if (field === 'extraRemark') continue
      mapped[field] = line[field]
      if (field !== 'remark') mapped[`${field}Edited`] = true
    }
  }
  mapped.blankAfter ||= line.blankAfter
  tradingHouseEdits.retainEdit(line, mapped)
  return remarkEdits.retainEdit(line, mapped)
}

function restoreGroups(lines: BulkTruckLine[], affected?: BulkTruckLine['sharedCells']) {
  // History stores the original rows even if the renderer declined a conflicting merge.
  for (const field of sharedFields) {
    const column = columnCells(lines, field)
    for (let i = 0; i < lines.length; i = column[i]!.last + 1) {
      const cell = column[i]!
      const first = lines[i]!
      const group = first.sharedCells?.[field]
      if (group === undefined || (affected && affected[field] !== group)) continue
      const members = lines.slice(i, cell.last + 1)
      const validKey = typeof group === 'string' && group.trim() !== ''
      // Protect blank values from header defaults even if a conflicting group is split.
      if (validKey && (field === 'so' || field === 'country')) {
        for (const row of members) row[`${field}Edited`] = true
      }
      if (!validKey || members.length < 2 || members.some(row => row[field] !== first[field])) {
        setCellGroup(lines, field, cell, false)
      }
    }
  }
}

const loading = ref(false)
const exporting = ref(false)
const message = ref('')
let draftLoad = 0
let restoredDraft: BulkTruckDraft | null = null
let pickedDraft: BulkTruckDraft | null = null

// The former header note belongs to the first cargo line, even after that line is edited or removed.
watch([() => sheetHeader.value.remark, () => sheetLines.value[0]], ([legacy, first]) => {
  const note = String(legacy ?? '').trim()
  if (!note || !first) return
  const existing = String(first.remark ?? '').trim()
  editCell('remark', 0, ` / ${existing} / `.includes(` / ${note} / `)
    ? existing : [note, existing].filter(Boolean).join(' / '))
  delete sheetHeader.value.remark
})

const weightMapping = useShipmentWeightMapping(() => props.factoryId, () => sheetLines.value)
const pendingMailRows = createPendingMailRows()
const rowLookup = useFactoryScheduleRowLookup<BulkTruckLine>({
  factoryId: () => props.factoryId,
  lines: () => sheetLines.value,
  async apply(line, row, canApply) {
    const restoreMail = pendingMailRows.beforeLookup(line, row)
    const source = factoryScheduleLineSource(row)
    if (!draft.value) {
      const scheduled = await truckDraft(row.task_id)
      if (!canApply()) return
      const starterFields = Object.fromEntries(Object.entries(starterHeader.value)
        .filter(([key, value]) => key === 'includeConsolidation' || (value && !Array.isArray(value))))
      draft.value = {
        ...scheduled,
        header: {
          ...scheduled.header, mailSoNumbers: [], contractNo: source.contract_no, filingCode: source.product_code,
          poNo: row.customer_po, bookingNo: row.so_number, country: source.country || DEFAULT_COUNTRY,
          brandName: row.brand || scheduled.header.brandName, brandNote: row.brand || scheduled.header.brandNote,
          vehicle: draftVehicle(scheduled.header.vehicle),
          ...starterFields,
        },
        lines: starterLines.value,
      }
      tradingHouseEdits.retainEdit(starterHeader.value, draft.value.header)
      starterLines.value = [emptyTruckLine()]
      starterHeader.value = emptyTruckHeader()
      syncTableName()
    }
    const weights = { grossPerCarton: line.grossPerCarton, netPerCarton: line.netPerCarton }
    const mapped = lineFromSeed(source, {})
    mapped.tradingHouse = tradingHouseEdits.fromSchedule(sheetHeader.value, source.tradingHouse)
    retainGroupValues(line, mapped)
    clearFactoryAttribution(line)
    delete line.mailCargo
    Object.assign(line, mapped, {
      id: line.id, filingCode: line.filingCode.trim() ? line.filingCode : source.product_code, boards: line.boards, manual: line.manual,
      brand: brandEdits.fromSchedule(line, mapped.brand),
      remark: remarkEdits.fromSchedule(line, mapped.remark),
      cartonDimensions: line.cartonDimensions === undefined ? mapped.cartonDimensions : line.cartonDimensions,
      cbmOverride: line.cbmOverride === undefined ? mapped.cbmOverride : line.cbmOverride,
    })
    inheritMailSo(line)
    setShipmentWeights(line, weights)
    restoreMail?.()
  },
})

const mailImportDisabled = computed(() => loading.value || exporting.value || searching.value ||
  rowLookup.pending.value || weightMapping.pending.value ||
  (!!draft.value?.sourceFactoryId && draft.value.sourceFactoryId !== props.factoryId))

function applyManyMailSo(links: readonly MailSoLink[]) {
  if (mailImportDisabled.value) return
  if (mailSo.applyMany(links)) splitConflictingSoGroups()
}

function importMailLines(data: MailCargoImport) {
  const lines = sheetLines.value
  if (mailImportDisabled.value || !validMailCargoImport(lines, props.factoryId, data)) return
  const { targetIndex: index, lines: cargo, replaceCount } = data
  const line = lines[index]
  const first = cargo[0]!

  // Keep only the user's layout and notes. The old product, factory and header defaults do not describe this cargo.
  const replaced = lines.slice(index, index + replaceCount)
  const fill = mailCargoAction(line, first) === 'fill'
  const imported = cargo.map(({ headerOnly: _headerOnly, ...row }, offset): BulkTruckLine => {
    if (line && fill && offset === 0) {
      fillMailHeader(line, first)
      return line
    }
    const previous = replaced[offset]
    const mapped: BulkTruckLine = {
      ...row, id: newId(), manual: true, mailCargo: true, so: '', countryEdited: true,
      boards: previous?.boards ?? '', remark: previous?.remark ?? '', shippingNote: previous?.shippingNote ?? '',
      extraRemark: previous?.extraRemark, blankAfter: previous?.blankAfter,
      sharedCells: previous?.sharedCells && { ...previous.sharedCells },
    }
    if (previous) remarkEdits.retainEdit(previous, mapped)
    return mapped
  })
  ++draftLoad
  startManualSheet()
  replaced.forEach(rowLookup.clear)
  weightMapping.restore(imported.slice(fill ? 1 : 0))
  cargo.forEach((row, i) => { if (row.headerOnly) pendingMailRows.track(imported[i]!) })
  lines.splice(index, replaceCount, ...imported)
  if (mailSo.applyMany(cargo)) splitConflictingSoGroups()
  if (line?.sharedCells) restoreGroups(lines, line.sharedCells)
  searchMessage.value = ''
  message.value = ''
  emit('notify', `已从邮件导入 ${cargo.length} 行车单明细。`)
}

const totals = computed(() => {
  const sum = (key: keyof BulkTruckLine) => sheetLines.value
    .reduce((total, line) => total + (Number(line[key]) || 0), 0)
  return {
    quantity: sum('quantity'), cartons: sum('cartons'), boards: sum('boards'), grossWeight: sum('grossWeight'),
    netWeight: sum('netWeight'),
    cbm: sheetLines.value.reduce((total, line) => total + (shipmentLineCbm(line) ?? 0), 0),
  }
})

async function loadDraft() {
  const load = ++draftLoad
  const taskId = selectedTaskId.value
  if (!taskId) {
    draft.value = null
    loading.value = false
    return
  }
  loading.value = true
  message.value = ''
  try {
    const scheduled = await truckDraft(taskId)
    if (load !== draftLoad) return
    draft.value = scheduled
    draft.value.lines.forEach(normalizeTruckLine)
    const header = draft.value.header
    // Old mail snapshots included a placeholder W218. Only seed real D truck numbers.
    const mailVehicle = matchesImportedTask() ? props.initialHeader?.vehicle : ''
    header.vehicle = draftVehicle(mailVehicle) || draftVehicle(header.vehicle)
    // Seed editable handover values once so that clearing a field leaves it blank.
    header.warehouseName ||= String(header.warehouseNo ?? '').trim()
    header.warehouseAddress ||= header.originPort?.trim() || ''
    header.tableNameEdited = Boolean(manualTruckTableName(header.tableName, header.tableNameEdited, header.transport, header.originPort))
    applyInitialHeader()
    if (!header.country?.trim()) header.country = DEFAULT_COUNTRY
    if (props.pickedSchedule && matchesImportedTask() && props.initialLines?.length) {
      // Retain the normal truck defaults, but never blend the original task's
      // cargo into a manual replacement, including split deliveries of one SKU.
      draft.value.lines = props.initialLines.map(row => lineFromSeed(row))
      pickedDraft = draft.value
      syncTableName()
      emit('choice-imported')
      return
    }
    const defaultCountry = header.country || DEFAULT_COUNTRY
    draft.value.lines.forEach((line) => { line.country = defaultCountry })
    syncTableName()
    await applyImportedOrScheduleLines(true)
    if (load !== draftLoad) return
    dedupeLines()
    await fillMissingNames()
    if (load !== draftLoad) return
    applyHeaderBrandToLines()
  } catch (error) {
    if (load === draftLoad) message.value = `生成失败：${getApiErrorMessage(error)}`
  } finally {
    if (load === draftLoad) loading.value = false
  }
}

async function fillMissingNames(notifyMissing = false) {
  const current = draft.value
  const load = draftLoad
  if (!current) return
  const blank = current.lines.filter((line) => !line.mailCargo && !line.productNames?.display && !String(line.name || '').trim() && String(line.filingCode || '').trim())
  if (!blank.length) return
  const names = new Map<string, ProductSearchItem>()
  for (const line of blank) {
    const code = String(line.filingCode || '').trim()
    const contract = String(line.contract || '').trim()
    try {
      const items = await searchScheduleProducts(props.factoryId, code)
      const candidates = items.filter((item) => item.product_name && (String(item.product_code || '').replace(/\s+/g, '') === code.replace(/\s+/g, '') || String(item.product_name).includes(code)))
      const hit = candidates.find((item) => contract && String(item.contract_no || '').trim() === contract) || candidates[0]
      if (hit?.product_name) {
        names.set(`${contract}|${code}`, hit)
        names.set(`|${code}`, hit)
      }
    } catch {
      // keep names blank when schedule lookup fails
    }
    if (load !== draftLoad) return
  }
  for (const line of current.lines) {
    if (line.mailCargo || line.productNames?.display) continue
    const code = String(line.filingCode || '').trim()
    const contract = String(line.contract || '').trim()
    const hit = names.get(`${contract}|${code}`) || names.get(`|${code}`)
    line.name = productNameForCode(line.name || hit?.product_name, code)
    if (contract && hit?.contract_no?.trim() === contract && hit.product_code?.trim() === code
      && line.name === hit.product_name) line.productNames ??= sourceProductNames(hit)
  }
  if (notifyMissing) {
    const missing = current.lines.filter((line) => !String(line.name || '').trim() && String(line.filingCode || '').trim()).length
    if (missing) emit('notify', `有 ${missing} 行未找到货名，请手工补充后再导出。`)
  }
}

function matchesImportedTask() {
  return !props.initialTaskId || props.initialTaskId === draft.value?.taskId
}

function setTransportCompany(company: string) {
  // Keep the legacy mail header consistent when a selection is replaced or cleared.
  sheetHeader.value.transport = company
  sheetHeader.value.transportCompanyName = company
}

function applyInitialHeader() {
  if (!draft.value || !props.initialHeader || !matchesImportedTask()) return
  const source = props.initialHeader
  const text = (value: unknown) => String(value ?? '').trim()
  const brand = text(source.brandName) || text(source.brandNote) || text(source.brand)
  if (props.pickedSchedule) {
    Object.assign(draft.value.header, {
      brandName: brand, brandNote: brand, tradingHouse: text(source.tradingHouse),
      poNo: text(source.poNo), filingCode: text(source.filingCode),
    })
  }
  if (brand) draft.value.header.brandName = brand
  if (!fixedShipper.value && 'shipper' in source) draft.value.header.shipper = text(source.shipper)
  if (text(source.consignee)) draft.value.header.consignee = text(source.consignee)
  if (text(source.country) || text(source.destinationCountry)) draft.value.header.country = text(source.country) || text(source.destinationCountry)
  if (text(source.contractNo)) draft.value.header.contractNo = text(source.contractNo)
  if (text(source.tradingHouse) && !tradingHouseEdits.isEdited(draft.value.header)) draft.value.header.tradingHouse = text(source.tradingHouse)
  if (text(source.plate)) draft.value.header.plate = text(source.plate)
  if (text(source.truckType)) draft.value.header.truckType = text(source.truckType)
  if (text(source.truckCount)) draft.value.header.truckCount = text(source.truckCount)
  const header = draft.value.header
  if ('vessel' in source || 'voyage' in source) {
    header.vessel = text(source.vessel)
    header.voyage = text(source.voyage)
  }
  if (Array.isArray(source.mailSoNumbers)) header.mailSoNumbers = [...source.mailSoNumbers]
  if (typeof source.includeConsolidation === 'boolean') header.includeConsolidation = source.includeConsolidation
  const warehouseNo = text(source.warehouseNo) || text(source.warehouse_no)
  if (warehouseNo && warehouseNo !== header.warehouseNo) {
    header.warehouseNo = warehouseNo
    header.warehouseName = warehouseNo
  }
  if ('originPort' in source && text(source.originPort) !== header.originPort) {
    header.originPort = text(source.originPort)
    header.warehouseAddress = header.originPort
  }
  if ('originPort' in source) {
    header.originPortDetail = text(source.originPortDetail)
    header.useDetailedAddress = Boolean(header.originPortDetail && source.useDetailedAddress === true)
  }
  for (const key of ['warehouseName', 'warehouseAddress', 'sharedTruck', 'warehouseManager', 'loadingNote', 'consolidator'] as const) {
    if (text(source[key])) header[key] = text(source[key])
  }
  if (source.cargoType === '散货' || source.cargoType === '柜货') draft.value.header.cargoType = source.cargoType
  if (text(source.poNo)) draft.value.header.poNo = text(source.poNo)
  if (text(source.orderNo)) draft.value.header.orderNo = text(source.orderNo)
  if (text(source.filingCode)) draft.value.header.filingCode = text(source.filingCode)
  if (text(source.bookingNo) || text(source.soNo)) draft.value.header.bookingNo = text(source.bookingNo) || text(source.soNo)
  const carrier = text(source.transport) || text(source.transportCompanyName) || text(source.transportCompany)
  if (carrier || 'transport' in source || 'transportCompany' in source) {
    setTransportCompany(carrier)
  }
  const manualName = manualTruckTableName(source.tableName, source.tableNameEdited, carrier, source.originPort)
  if (manualName) {
    draft.value.header.tableName = manualName
    draft.value.header.tableNameEdited = true
  }
  if (text(source.shippingClerk) || text(source.preparer)) draft.value.header.fromName = text(source.shippingClerk) || text(source.preparer)
  if (text(source.tradeTerm)) draft.value.header.tradeTerm = text(source.tradeTerm)
  const arrivalCutoff = text(source.arrivalCutoff) || text(source.cutoff)
  if (arrivalCutoff) draft.value.header.arrivalCutoff = arrivalCutoff
  const sail = text(source.sailingDate) || text(source.sheetDate) || text(source.cutoff)
  if (sail) draft.value.header.sheetDate = sail.slice(0, 10)
  const cutoff = text(source.cutoff) || text(source.sailingDate)
  if (cutoff) draft.value.header.cutoff = cutoff
  if (text(source.remark)) draft.value.header.remark = text(source.remark)
}

function isBlankBulkLine(line: BulkTruckLine) {
  return !String(line.contract || '').trim()
    && !String(line.filingCode || '').trim()
    && (line.quantity == null || Number(line.quantity) === 0)
    && (line.cartons == null || Number(line.cartons) === 0)
    && line.cbmOverride == null
    && line.cartonDimensions == null
}

function lineFromSeed(row: Record<string, unknown>, header: Partial<BulkTruckHeader> = draft.value!.header): BulkTruckLine {
  const quantity = shippingNumber(row.quantity)
  const cartons = shippingNumber(row.cartons) ?? cartonsFromPacking(quantity, row.coefficient)
  const grossWeight = shippingNumber(row.grossWeight ?? row.gross_weight)
  const netWeight = shippingNumber(row.netWeight ?? row.net_weight)
  const cbm = row.cbm == null ? null : Number(row.cbm)
  const code = String(row.filingCode || row.product_code || '').trim()
  const productNames = sourceProductNames(row)
  const grossPerCarton = cartons && grossWeight !== null ? Math.round((grossWeight / cartons) * 1000) / 1000 : null
  const netPerCarton = cartons && netWeight !== null ? Math.round((netWeight / cartons) * 1000) / 1000 : null
  const line: BulkTruckLine = {
    ...factoryAttribution(row),
    id: newId(),
    ...(row.blankAfter === true ? { blankAfter: true } : {}),
    tradingHouse: String(row.tradingHouse || row.trading_house || row.customer || header.tradingHouse || 'ZURU').trim(),
    contract: String(row.contract || row.contract_no || header.contractNo || '').trim(),
    filingCode: code,
    declareCode: String(row.declareCode || code).trim(),
    innerPack: shippingNumber(row.innerPack ?? row.inner_pack),
    coefficient: row.coefficient != null ? Number(row.coefficient) : (cartons && quantity ? Math.round((quantity / cartons) * 1000) / 1000 : null),
    name: productNames?.display && typeof row.name === 'string' ? row.name
      : String(row.name || row.description || row.product_name || productNames?.zh || productNames?.en || '').trim(),
    productNames,
    quantity,
    cartons,
    boards: String(row.boards || ''),
    grossWeight,
    netWeight,
    cbm,
    cbmOverride: shippingNumber(row.cbmOverride),
    cartonDimensions: readCartonDimensions(row.cartonDimensions),
    cartonVolume: shippingNumber(row.cartonVolume),
    country: String(row.country || row.destination_country || header.country || '').trim(),
    grossPerCarton: shippingNumber(row.grossPerCarton) ?? grossPerCarton,
    netPerCarton: shippingNumber(row.netPerCarton) ?? netPerCarton,
    cbmPerCarton: shippingNumber(row.cbmPerCarton),
    brand: String(row.brand ?? header.brandName ?? '').trim(),
    so: String(row.so ?? row.so_number ?? header.bookingNo ?? '').trim(),
    mailSo: String(row.mail_so || row.mailSo || '').trim(),
    po: String(row.po || row.cartonMark || row.customer_po || header.poNo || '').trim(),
    shippingNote: String(row.shippingNote || ''),
    remark: String(row.remark || ''),
  }
  normalizeTruckLine(line)
  return line
}

function insertMappedLine(mapped: BulkTruckLine, blankIndex: number) {
  const lines = sheetLines.value
  const blank = lines[blankIndex]
  if (blank) {
    mapped.id = blank.id
    lines.splice(blankIndex, 1, retainGroupValues(blank, mapped))
  } else {
    lines.push(mapped)
  }
  inheritMailSo(mapped, blank)
}

function mergeBulkLines(incoming: BulkTruckLine[], fromMail = false) {
  if (!draft.value || !incoming.length) return
  const existing = new Map<string, BulkTruckLine>(
    draft.value.lines
      .filter((line) => !isBlankBulkLine(line))
      .map((line) => [`${String(line.contract || '').trim()}|${String(line.filingCode || '').trim()}|${line.actualFactoryId || ''}`, line] as const),
  )
  for (const mapped of incoming) {
    if (!mapped.contract && !mapped.filingCode) continue
    const key = `${mapped.contract}|${mapped.filingCode}|${mapped.actualFactoryId || ''}`
    const previous = existing.get(key)
    if (previous) {
      previous.mailSo ||= mapped.mailSo
      previous.innerPack ??= mapped.innerPack
      if (!previous.productNames?.display && mapped.productNames && (!previous.name || previous.name === mapped.name)) {
        previous.name ||= mapped.name
        previous.productNames = mapped.productNames
      }
      if (mapped.blankAfter) previous.blankAfter = true
      if (fromMail && mapped.country && !previous.sharedCells?.country) previous.country = mapped.country
      if (!previous.remark && !previous.sharedCells?.remark && !remarkEdits.isEdited(previous)) previous.remark = mapped.remark
      continue
    }
    mapped.tradingHouse = tradingHouseEdits.fromSchedule(draft.value.header, mapped.tradingHouse)
    insertMappedLine(mapped, draft.value.lines.findIndex(isBlankBulkLine))
    existing.set(key, mapped)
  }
}

async function applyImportedOrScheduleLines(refreshCountry = false) {
  const current = draft.value
  const load = draftLoad
  if (!current) return
  const seed = (matchesImportedTask() ? props.initialLines ?? [] : [])
    .map(row => lineFromSeed(row))
    .filter((line) => line.contract || line.filingCode)
  if (seed.length) {
    mergeBulkLines(seed, refreshCountry)
  }
  const hasRealLines = current.lines.some((line) => String(line.contract || '').trim() && String(line.filingCode || '').trim())
  if (hasRealLines) return

  const contract = String(current.header.contractNo || '').trim()
  const filingCode = String(current.header.filingCode || '').trim()
  const query = contract || filingCode
  if (!query) return
  try {
    const items = await searchScheduleProducts(props.factoryId, query)
    if (load !== draftLoad || draft.value !== current) return
    const matched = items.filter((item) => {
      if (contract) return String(item.contract_no || '').trim().toLowerCase() === contract.toLowerCase()
      return String(item.product_code || '').trim().toLowerCase() === filingCode.toLowerCase()
    })
    const mapped = matched
      .filter((item) => String(item.product_code || '').trim())
      .map((item) => lineFromSeed(item as unknown as Record<string, unknown>))
    if (mapped.length) mergeBulkLines(mapped)
  } catch {
    // keep draft lines editable when schedule search fails
  }
}

watch(() => [props.initialHeader, props.initialLines] as const, async () => {
  const current = draft.value
  const load = draftLoad
  if (!current || !matchesImportedTask() || props.pickedSchedule || current === pickedDraft) return
  const previousCountry = current.header.country
  applyInitialHeader()
  const country = current.header.country?.trim() || ''
  const refreshCountry = country !== '' && country !== previousCountry
  if (refreshCountry) {
    for (const line of current.lines) {
      if (!line.country?.trim() || line.country === previousCountry) line.country = country
    }
  }
  syncTableName()
  await applyImportedOrScheduleLines(refreshCountry)
  if (load !== draftLoad || draft.value !== current) return
  dedupeLines()
  await fillMissingNames()
  if (load !== draftLoad || draft.value !== current) return
  applyHeaderBrandToLines()
})

function dedupeLines() {
  // Mail can contain several deliveries for a single contract and filing code.
  if (!draft.value || draft.value === pickedDraft || hasMailCargo.value) return 0
  const seen = new Set<string>()
  const before = draft.value.lines.length
  draft.value.lines = draft.value.lines.filter((line) => {
    const contract = String(line.contract || '').trim()
    const code = String(line.filingCode || '').trim()
    if (!contract && !code) return true
    if (code && !contract) return false
    const key = `${contract}|${code}|${line.actualFactoryId || ''}`
    if (seen.has(key)) return false
    seen.add(key)
    return true
  })
  return before - draft.value.lines.length
}

watch([draft, search], () => { searchMessage.value = '' })

async function runSearch() {
  const query = search.value.trim()
  if (!query) return
  startManualSheet()
  const load = draftLoad
  searching.value = true
  searchMessage.value = ''
  message.value = ''
  try {
    dedupeLines()
    const items = await searchScheduleProducts(props.factoryId, query)
    if (load !== draftLoad) return
    if (!draft.value) {
      searchMessage.value = '请先选择工厂排期'
      return
    }
    let added = 0
    let skipped = 0
    const existing = new Set(draft.value.lines.map((line) => `${String(line.contract || '').trim()}|${String(line.filingCode || '').trim()}|${line.actualFactoryId || ''}`))
    for (const item of items) {
      const code = String(item.product_code || '').trim()
      if (!code) continue
      const cartons = shippingNumber(item.cartons) ?? cartonsFromPacking(item.quantity, item.coefficient)
      const productNames = sourceProductNames(item)
      const mapped: BulkTruckLine = {
        ...factoryAttribution(item),
        id: newId(),
        tradingHouse: item.trading_house?.trim() || draft.value.header.tradingHouse || item.customer || 'ZURU',
        contract: String(item.contract_no || ''),
        filingCode: code,
        declareCode: code,
        innerPack: shippingNumber(item.inner_pack),
        coefficient: Number(item.coefficient) || (cartons ? (Number(item.quantity) || 0) / cartons : null),
        name: String(item.product_name || productNames?.zh || productNames?.en || ''),
        productNames,
        quantity: Number(item.quantity) || 0,
        cartons,
        boards: '',
        grossWeight: Number(item.gross_weight) || 0,
        netWeight: Number(item.net_weight) || 0,
        cbm: shippingNumber(item.cbm),
        country: String(item.country || draft.value.header.country || ''),
        grossPerCarton: cartons && item.gross_weight ? Number(item.gross_weight) / cartons : null,
        netPerCarton: cartons && item.net_weight ? Number(item.net_weight) / cartons : null,
        cbmPerCarton: null,
        brand: String(item.brand || draft.value.header.brandName || ''),
        so: String(item.so_number || draft.value.header.bookingNo || ''),
        mailSo: item.mail_so,
        po: String(item.customer_po || draft.value.header.poNo || ''),
        shippingNote: '',
        remark: '',
      }
      if (!String(mapped.contract || '').trim()) {
        skipped += 1
        continue
      }
      const key = `${String(mapped.contract || '').trim()}|${String(mapped.filingCode || '').trim()}|${mapped.actualFactoryId || ''}`
      if (existing.has(key)) {
        skipped += 1
        continue
      }
      normalizeTruckLine(mapped)
      existing.add(key)
      const blankIndex = draft.value.lines.findIndex((line) => !line.mailCargo && !line.filingCode?.trim()
        && (!mailSo.isSelected(line) || sameMailContract(line.contract, mapped.contract))
        && (line.cartons == null || Number(line.cartons) === 0) && line.cbmOverride == null && line.cartonDimensions == null)
      insertMappedLine(mapped, blankIndex)
      added += 1
    }
    if (!added && skipped) searchMessage.value = `合同号 + 备案货号已存在，不能重复导入（跳过 ${skipped} 行）`
    else searchMessage.value = added ? `已找到备案号 ${query} 并填入 ${added} 行` : `未找到备案号 ${query} 对应的业务排期`
  } catch (error) {
    if (load === draftLoad) searchMessage.value = `搜索失败：${getApiErrorMessage(error)}`
  } finally {
    searching.value = false
  }
}

function applyHeaderBrandToLines() {
  const header = sheetHeader.value
  const brand = String(header.brandName || '').trim()
  if (!brand) return
  brandEdits.applyHeader(headerLinkedLines.value, '', brand)
}

function updateHeaderBrand(brand: string) {
  const header = sheetHeader.value
  const previousBrand = header.brandName?.trim()
  header.brandName = brand
  header.brandNote = brand
  brandEdits.applyHeader(headerLinkedLines.value, previousBrand ?? '', brand.trim())
}

function syncHeaderTradingHouse(value: string) {
  const tradingHouse = value.trim()
  // Imported mail and explicit row edits keep their own customer.
  tradingHouseEdits.edit(sheetHeader.value, tradingHouse)
  tradingHouseEdits.applyHeader(headerLinkedLines.value, undefined, tradingHouse)
}

function syncHeaderCountry() {
  const country = sheetHeader.value.country?.trim() || DEFAULT_COUNTRY
  sheetHeader.value.country = country
  sheetLines.value.forEach((line) => { line.country = country })
}

async function importGeneratedDoc(docId: string) {
  const load = ++draftLoad
  loading.value = false
  try {
    const detail = await getGeneratedDoc(props.factoryId, docId)
    if (load !== draftLoad) return
    const header: BulkTruckHeader = { ...emptyTruckHeader(), ...detail.header }
    // Older workbooks displayed the formatted warehouse number when the name was absent.
    const number = String(header.warehouseNo ?? '').trim()
    if (number && !header.warehouseName) header.warehouseName = /^\d+$/.test(number) ? number + '号仓' : number
    const lines = (detail.lines as Array<Record<string, unknown>>)
      // Keep one editable name. The legacy productName alias takes precedence in older Excel renderers.
      .map(({ productName, description, ...row }) => ({ ...emptyTruckLine(header.country), ...row, id: newId(), manual: true,
        name: typeof row.name === 'string' ? row.name : String(productName ?? description ?? ''),
      }))
    restoreDraft({ header, lines, sourceFactoryId: detail.sourceFactoryId, taskId: String(detail.task_id || ''), totals: {} })
    message.value = `已导入 ${detail.filename || '生成的车货表'}，可修改后重新导出。`
    emit('notify', message.value)
  } catch (error) {
    if (load === draftLoad) message.value = `导入失败：${getApiErrorMessage(error)}`
  }
}

function restoreDraft(value: BulkTruckDraft) {
  ++draftLoad
  loading.value = false
  selectedTaskId.value = ''
  restoreGroups(value.lines)
  weightMapping.restore(value.lines)
  for (const line of value.lines) {
    if (line.remark) remarkEdits.markEdited(line)
    if (line.tradingHouseEdited === true) tradingHouseEdits.markEdited(line)
  }
  draft.value = { ...value, sourceFactoryId: value.sourceFactoryId || props.factoryId }
  restoredDraft = draft.value
}

function applyPackingList(lines: ShippingMailLine[], fileName: string) {
  if (!draft.value) return
  const header = draft.value.header
  const defaultTrading = header.tradingHouse || 'ZURU'
  const country = header.country?.trim() || DEFAULT_COUNTRY
  const preferredTrading = header.tradingHouse && header.tradingHouse !== 'ZURU' ? header.tradingHouse : ''
  const imported = lines.map((line) => {
    const code = String(line.product_code || '').trim()
    const contract = String(line.contract_no || line.customer_po || '').trim()
    const tradingHouse = String(line.trading_house || preferredTrading || line.client || defaultTrading).trim()
    const cartons = line.cartons ?? null
    const gross = line.gross_weight ?? null
    const net = line.net_weight ?? null
    const cbm = line.cbm ?? null
    return {
      ...emptyTruckLine(),
      ...factoryAttribution(line),
      tradingHouse,
      contract,
      filingCode: code,
      declareCode: code,
      quantity: line.quantity ?? null,
      innerPack: shippingNumber(line.inner_pack),
      cartons,
      boards: line.boards != null ? String(line.boards) : '',
      country,
      grossWeight: gross,
      netWeight: net,
      cbm,
      grossPerCarton: cartons && gross != null ? gross / cartons : null,
      netPerCarton: cartons && net != null ? net / cartons : null,
      cbmPerCarton: cartons && cbm != null ? cbm / cartons : null,
      brand: '',
      so: String(line.booking_no || '').trim(),
      mailSo: String(line.booking_no || '').trim(),
      po: String(line.customer_po || '').trim(),
      shippingNote: String(line.closing || '').trim(),
      remark: String(line.factory || '').trim(),
      name: String(line.product_name || '').trim(),
      productNames: sourceProductNames(line),
      manual: true,
    }
  })
  draft.value.lines = [
    ...draft.value.lines.filter(line => line.contract || line.filingCode || line.name || line.remark || line.extraRemark || line.cartons != null || line.cbmOverride != null || line.cartonDimensions != null),
    ...imported,
  ]
  const shared = commonPackingListHeader(lines)
  header.bookingNo ||= shared.bookingNo
  header.contractNo ||= shared.contractNo
  header.tradingHouse ||= shared.tradingHouse
  message.value = `已从 ${fileName} 导入 ${imported.length} 行装箱明细。`
  emit('notify', message.value)
  void fillMissingNames(true)
}

function consumeQueuedPackingLines() {
  const lines = takePackingLines(props.factoryId, 'truck')
  if (!lines.length) return
  draftLoad++
  loading.value = false
  selectedTaskId.value = ''
  draft.value = { taskId: '', sourceFactoryId: props.factoryId, lines: [], totals: {}, header: emptyTruckHeader() }
  applyPackingList(lines, '邮件识别的装箱表')
}

async function truckDraft(taskId: string) {
  const factoryId = props.factoryId
  const result = await draftBulkTruckSheet(factoryId, taskId)
  result.header.shipper = draftShipper(factoryId, 'truck', result.header.shipper, result.shipperFromMail)
  return result
}

function emptyTruckHeader(): BulkTruckHeader {
  return {
    shipper: '',
    toNames: [], fromName: '', sheetDate: '', vehicle: '', transport: '', truckType: '',
    tradeTerm: '', tableName: '', cutoff: '', originPort: '',
  }
}

watch(() => packingImportVersion.value, consumeQueuedPackingLines)

function syncTableName() {
  const header = sheetHeader.value
  if (header.tableNameEdited) return
  header.tableName = formatTruckTableName(header.transport, header.originPort)
}

function normalizeTruckLine(line: BulkTruckLine) {
  normalizeShipmentLine(line)
  initializeShipmentVolume(line)
}

function recalcCartons(line: BulkTruckLine, event: Event) {
  editShipmentCartons(line, event)
  const coefficient = shippingNumber(line.coefficient)
  if (line.cartons !== null && coefficient !== null && coefficient > 0) {
    line.quantity = Math.round(line.cartons * coefficient * 1000) / 1000
  }
}

function updatePacking(line: BulkTruckLine) {
  const calculated = cartonsFromPacking(line.quantity, line.coefficient)
  if (calculated != null && calculated >= 0) updateShipmentCartons(line, Math.round(calculated))
}

function volumeProps(line: BulkTruckLine, index: number) {
  return {
    rowNumber: index + 1,
    cartons: line.cartons,
    automatic: shipmentAutomaticCbm(line),
    options: weightMapping.sizes(line),
    loadingSizes: weightMapping.loading.value,
  }
}

function startManualSheet() {
  if (draft.value) return
  draft.value = { taskId: '', sourceFactoryId: props.factoryId, lines: starterLines.value, totals: {}, header: starterHeader.value }
  starterLines.value = [emptyTruckLine()]
  starterHeader.value = emptyTruckHeader()
}

function lookupOrderHeader() {
  startManualSheet()
  void applyImportedOrScheduleLines()
}

function emptyTruckLine(country = DEFAULT_COUNTRY): BulkTruckLine {
  return {
    id: newId(), tradingHouse: 'ZURU', contract: '', filingCode: '', declareCode: '',
    coefficient: null, quantity: null, cartons: null, boards: '', grossWeight: null, netWeight: null,
    cbm: null, country, grossPerCarton: null, netPerCarton: null,
    cbmPerCarton: null, brand: '', so: '', po: '', shippingNote: '', remark: '', manual: true,
  }
}

function addLine() {
  startManualSheet()
  const current = draft.value
  if (!current) return
  const line = emptyTruckLine(current.header.country || DEFAULT_COUNTRY)
  line.tradingHouse = current.header.tradingHouse ?? ''
  current.lines.push(line)
}

function removeLine(index: number) {
  if (!draft.value) return
  for (const field of sharedFields) {
    const cell = cells.value[field][index]!
    if (cell.last === cell.first + 1) setCellGroup(draft.value.lines, field, cell, false)
  }
  draft.value.lines.splice(index, 1)
}

const { filename: generatedFilename, failure: exportFailure, begin: beginExport } = useSheetGeneration(
  () => props.factoryId, () => draft.value,
)
async function generate() {
  if (exporting.value || rowLookup.pending.value || weightMapping.pending.value) return
  startManualSheet()
  if (!draft.value) return
  const invalid = draft.value.lines.findIndex(line => {
    const count = shippingNumber(line.innerPack)
    return isSimbaHouse(line.tradingHouse) && count !== null && (!Number.isSafeInteger(count) || count <= 0)
  })
  if (invalid >= 0) {
    exportFailure.value = `第 ${invalid + 1} 行内装箱请填写每内箱只数（正整数），或留空。`
    return
  }
  message.value = ''
  refreshPreparedDate()
  syncTableName()
  exporting.value = true
  const { factoryId, isCurrent, fail } = beginExport()
  try {
    const sheet = draft.value
    // Keep the original mail intact, but suppress the Excel renderer's legacy number fallback on clear.
    const payload = {
      ...sheet,
      header: {
        ...sheet.header,
        shipper: truckShipper.value,
        ...(sheet.header.warehouseNo && !sheet.header.warehouseName?.trim() ? { warehouseNo: '' } : {}),
      },
      lines: sheet.lines.map(line => ({
        ...exportLine(line, sheet.header.includeExtraRemark),
        tradingHouseEdited: tradingHouseEdits.isEdited(line),
        innerPack: isSimbaHouse(line.tradingHouse) ? shippingNumber(line.innerPack) : undefined,
      })),
    }
    const { filename } = await exportBulkTruckSheet(factoryId, payload)
    if (!isCurrent()) return
    generatedFilename.value = filename
    historyVersion.value += 1
    emit('notify', '发货表已生成。')
  } catch (error) {
    await fail(error)
  } finally {
    exporting.value = false
  }
}

onMounted(async () => {
  consumeQueuedPackingLines()
  if (!draft.value && !props.initialTaskId && !selectedTaskId.value) {
    const last = typeof window !== 'undefined' && window.localStorage
      ? window.localStorage.getItem(LAST_TASK_KEY)
      : ''
    if (last) {
      selectedTaskId.value = last
      await loadDraft()
    }
  }
})
watch(selectedTaskId, (id) => {
  if (typeof window !== 'undefined' && window.localStorage && id) {
    window.localStorage.setItem(LAST_TASK_KEY, id)
  }
})
watch(
  () => `${sheetHeader.value.transport || ''}|${sheetHeader.value.originPort || ''}`,
  (value, previous) => {
    if (value && value !== previous) syncTableName()
  },
)
watch([draft, () => draft.value?.header.brandName], ([current, brand], [previous, previousBrand]) => {
  if (brand === previousBrand || (current !== previous && current === restoredDraft)) return
  applyHeaderBrandToLines()
})

watch([() => props.initialTaskId, () => props.initialTaskRevision, () => props.pickedSchedule ? props.initialLines : null], ([taskId]) => {
  if (!taskId) return
  selectedTaskId.value = taskId
  void loadDraft()
}, { immediate: true })
</script>

<template>
  <section class="space-y-3" aria-label="车单/散货单">
    <p v-if="loading" class="text-xs text-slate-500">正在生成…</p>
    <template v-if="draft || !loading">
      <article aria-label="Goliath 成品出货单" class="truck-sheet shipping-sheet-fields @container overflow-hidden rounded-xl border border-emerald-200 bg-white">
        <div class="border-b border-slate-200 px-3 py-3 text-center text-emerald-950">
          <p class="text-base font-semibold">{{ companyTitle }}</p>
          <h3 class="mt-0.5 text-[15px] font-bold tracking-[0.15em]">成品出货单</h3>
          <p v-if="sheetHeader.customerPickup === true" class="mt-1 text-sm font-bold text-red-600">客上车出货如下：</p>
        </div>
        <div role="region" aria-label="车单资料" class="space-y-2.5 px-4 py-3">
          <section class="truck-form-row">
            <h4>订单与客户</h4>
            <label class="text-[11px] text-slate-500">合同号
              <input v-model="sheetHeader.contractNo" placeholder="" type="text" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]" @change="lookupOrderHeader">
            </label>
            <ShippingContactField v-model="truckShipper" :factory-id="factoryId" kind="shipper" :readonly="fixedShipper" />
            <ShippingTradingHouseInput v-model="headerTradingHouse" :factory-id="factoryId" />
            <ShippingBrandField
              :model-value="sheetHeader.brandName"
              :factory-id="factoryId"
              @update:model-value="updateHeaderBrand"
            />
            <label class="text-[11px] text-slate-500">成交方式
              <select v-model="sheetHeader.tradeTerm" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
                <option value="FOB">FOB</option>
                <option value="EXW">EXW</option>
              </select>
            </label>
          </section>
          <section class="truck-form-row">
            <h4>订舱与出货</h4>
            <label class="text-[11px] font-semibold text-rose-700">出货日期
              <input v-model="sheetHeader.sheetDate" type="date" :class="{ 'sheet-value': sheetHeader.sheetDate }"
                class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
            </label>
            <ShippingCarrierField :model-value="sheetHeader.transport" :factory-id="factoryId" @update:model-value="setTransportCompany" />
            <ShippingCountryInput v-model="sheetHeader.country" @change="syncHeaderCountry" />
            <label class="text-[11px] text-slate-500">船名
              <input v-model="sheetHeader.vessel" placeholder="" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
            </label>
            <label class="text-[11px] text-slate-500">航次
              <input v-model="sheetHeader.voyage" placeholder="" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
            </label>
          </section>
          <section class="truck-form-row">
            <h4>派车与交仓</h4>
            <label class="text-[11px] font-semibold text-rose-700">车编号
              <span class="mt-1 flex h-9 items-center rounded-lg border border-emerald-100 bg-white px-2 text-[13px] font-bold focus-within:ring-2 focus-within:ring-emerald-500">
                <ShippingPrefixSelect v-if="vehicleDigits !== undefined" v-model="vehiclePrefix" :storage-key="vehiclePrefixKey" label="车编号前缀" />
                <input :value="vehicleDigits ?? sheetHeader.vehicle" type="text" inputmode="numeric" aria-label="D车编号"
                  placeholder="填写数字" class="min-w-0 flex-1 px-1 outline-none" @input="changeTruckNumber">
                <span v-if="vehicleDigits !== undefined" aria-hidden="true">车</span>
              </span>
            </label>
            <label class="text-[11px] text-slate-500">车型（吨数）
              <select v-model="sheetHeader.truckType" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
                <option value="3T">3吨</option>
                <option value="5T">5吨</option>
                <option value="8T">8吨</option>
                <option value="10T">10吨</option>
                <option value="12T">12吨</option>
                <option value="15T">15吨</option>
              </select>
            </label>
            <label class="text-[11px] text-slate-500">车牌
              <input v-model="sheetHeader.plate" placeholder="" type="text" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
            </label>
          </section>
          <div class="truck-form-tools flex flex-col gap-3 border-t border-slate-100 pt-2.5 @min-[620px]:flex-row @min-[620px]:items-end @min-[620px]:justify-between">
            <label class="grid min-w-0 grid-cols-[auto_minmax(0,1fr)] items-center gap-3 text-[11px] text-slate-500 @min-[620px]:@max-[880px]:w-5/12">文件名
              <input v-model="sheetHeader.filenameOverride" type="text" placeholder="留空自动命名" class="h-9 w-full min-w-0 rounded-lg border border-emerald-100 px-2 text-[12px]">
            </label>
            <div class="truck-form-actions flex min-w-0 flex-1 items-end justify-end gap-2">
              <div role="search" aria-label="排期搜索" class="min-w-0 flex-1 @min-[620px]:max-w-[260px]">
                <p v-if="searchMessage" role="status" class="mb-2 text-xs wrap-anywhere text-emerald-900">{{ searchMessage }}</p>
                <div class="flex items-center gap-2">
                  <input
                    v-model="search"
                    type="search"
                    aria-label="搜索合同号或备案货号"
                    placeholder="搜索合同号 / 备案货号"
                    class="h-9 min-w-0 flex-1 rounded-lg border border-emerald-200 bg-white px-2.5 text-[12px] @max-[380px]:px-1.5 @max-[380px]:placeholder:text-[11px]"
                    @keyup.enter="runSearch"
                  >
                  <button type="button" class="h-9 rounded-lg bg-emerald-700 px-3 text-[12px] font-semibold text-white disabled:opacity-60" :disabled="searching" @click="runSearch">{{ searching ? '搜索中…' : '搜索' }}</button>
                </div>
              </div>
              <ShippingPickupButton v-model="sheetHeader.customerPickup" class="shrink-0" :disabled="exporting" />
            </div>
          </div>
        </div>
        <p v-if="weightMapping.incomplete.value" class="px-2 py-1 text-[11px] text-amber-800">部分货号映射未能读取。<button type="button" class="underline" :disabled="weightMapping.pending.value" @click="weightMapping.retry">重新读取</button></p>
        <ShippingDetailScroll>
          <table class="w-full border-separate border-spacing-0 text-left text-[11px] text-slate-900" aria-label="Goliath 出货明细">
            <thead class="text-center text-emerald-950">
              <tr>
                <th scope="col" data-pin="number">序号</th>
                <th scope="col" data-pin="customer">客名/洋行</th>
                <th scope="col" data-pin="contract">合同</th>
                <th scope="col">客PO</th><th scope="col">工厂备案货号</th><th scope="col">出货申报货号</th><th scope="col">货物名称</th>
                <th scope="col">数量</th>
                <th v-if="showInnerPack" scope="col" title="每内箱只数，仅供核对">内装箱</th>
                <th scope="col">装箱数</th><th scope="col">箱数</th><th scope="col" class="bg-yellow-100">板货</th><th scope="col">总毛重</th><th scope="col">总净重</th><th scope="col">总体积</th>
                <th scope="col" aria-label="目的国">目的国<ShippingCellMergeMenu field="country" :lines="sheetLines" :cells="cells.country" @change="changeGroup('country', $event)" /></th>
                <th scope="col">外箱尺寸（cm）</th>
                <th scope="col">单箱毛重</th><th scope="col">单箱净重</th><th scope="col" title="ft³">单箱体积</th><th scope="col">品牌</th>
                <th v-if="showShippingNote" scope="col">船期</th>
                <th v-for="field in endFields" :key="field" scope="col" :aria-label="sharedLabels[field]">
                  {{ sharedLabels[field] }}<ShippingCellMergeMenu :field="field" :lines="sheetLines" :cells="cells[field]" @change="changeGroup(field, $event)" />
                  <ShippingExtraRemarkButton v-if="field === 'remark'" v-model="sheetHeader.includeExtraRemark" :disabled="exporting" />
                </th>
                <th scope="col">插入空行</th><th scope="col" aria-label="删除明细"></th>
              </tr>
            </thead>
            <tbody>
            <template v-for="(line, index) in sheetLines" :key="line.id">
              <tr data-shipping-detail class="align-middle hover:bg-emerald-50/40">
                <td data-pin="number" class="px-1 py-1 text-center">{{ index + 1 }}</td>
                <td data-pin="customer" class="w-36 px-1 py-1" :class="index === 0 ? 'bg-yellow-100' : 'bg-white'">
                  <ShippingTradingHouseInput :factory-id="factoryId" :model-value="line.tradingHouse" :row-number="index + 1" @update:model-value="editTradingHouse(line, $event)" />
                </td>
                <td data-pin="contract" class="bg-white px-1 py-1">
                  <input v-model="line.contract" placeholder="" :title="line.contract || contractLookupHint" :aria-label="`第${index + 1}行合同号`" class="h-7 w-32 rounded border border-emerald-100 bg-white px-1"
                    @input="editContract(line)" @change="rowLookup.match(line)" @keydown.enter="rowLookup.enter($event, line, true)"
                    @blur="!line.filingCode.trim() && rowLookup.match(line, true)">
                </td>
                <td class="px-1 py-1"><input :aria-label="`第${index + 1}行客PO`" v-model="line.po" placeholder="" :title="line.po || undefined" :readonly="!line.manual" :class="line.manual ? 'bg-white' : 'bg-slate-50'" class="h-7 w-32 rounded border border-emerald-100 px-1"></td>
                <td class="px-1 py-1">
                  <div class="flex min-w-40 items-center gap-1" :class="{ 'flex-wrap': !line.filingCode.trim() }">
                    <input v-model="line.filingCode" placeholder="" :title="line.filingCode || undefined" :aria-label="`第${index + 1}行工厂备案货号`" class="h-7 w-0 min-w-32 flex-1 rounded border border-emerald-100 bg-white px-1"
                      @input="rowLookup.clear(line)" @change="rowLookup.match(line)" @keydown.enter="rowLookup.enter($event, line)">
                    <ShippingScheduleRowFeedback :compact="!!line.filingCode.trim()" :feedback="rowLookup.feedback(line)" :row-number="index + 1" @choose="rowLookup.choose(line, $event)" />
                    <ShippingWeightOptions compact :key="line.filingCode" :options="weightMapping.options(line)" :weights="line" :unmatched="weightMapping.unmatched(line)" :row-number="index + 1" @choose="weightMapping.choose(line, $event)" />
                  </div>
                </td>
                <td class="px-1 py-1"><input v-model="line.declareCode" placeholder="" :title="line.declareCode || undefined" :aria-label="`第${index + 1}行出货申报货号`" :readonly="!line.manual" :class="line.manual ? 'bg-white' : 'bg-slate-50'" class="h-7 w-40 rounded border border-emerald-100 px-1"></td>
                <td class="px-1 py-1">
                  <ShippingProductNameField placeholder="待补货名" :row-number="index + 1" :description="line.name ?? ''"
                    :lines="sheetLines" @remove-text="applyNameRemoval(sheetLines, $event, sheetHeader.transport)"
                    :names="line.productNames" :carrier="sheetHeader.transport" @edit="editProductName(line, $event)"
                    :group="nameGroups[index]" @sync="syncProductNames(sheetLines, index, $event, sheetHeader.transport)" />
                </td>
                <td class="px-1 py-1"><input :aria-label="`第${index + 1}行数量`" v-model.number="line.quantity" placeholder="" type="number" min="0" @input="updatePacking(line)" class="h-7 w-20 rounded border border-emerald-100 px-1 text-right"></td>
                <td v-if="showInnerPack">
                  <input v-if="isSimbaHouse(line.tradingHouse)" v-model.number="line.innerPack" placeholder="" :aria-label="`第${index + 1}行内装箱`"
                    type="number" min="1" step="1" class="metric" title="每内箱只数，仅供核对">
                </td>
                <td><input v-model.number="line.coefficient" placeholder="" :aria-label="`第${index + 1}行装箱数`" type="number" min="0" step="any" class="metric" @input="updatePacking(line)"></td>
                <td class="px-1 py-1">
                  <input :value="line.cartons ?? ''" placeholder="" :aria-label="`第${index + 1}行箱数`" type="number" min="0" step="1"
                    class="h-7 w-16 rounded border border-emerald-100 px-1 text-right"
                    @focus="initializeShipmentVolume(line)" @input="recalcCartons(line, $event)" @blur="initializeShipmentVolume(line)">
                </td>
                <td class="px-1 py-1"><input v-model="line.boards" placeholder="" :aria-label="`第${index + 1}行板货`" class="h-7 w-16 text-right text-rose-700 rounded border border-emerald-100 px-1"></td>
                <td class="px-1 py-1"><input :aria-label="`第${index + 1}行总毛重`" v-model.number="line.grossWeight" placeholder="" type="number" readonly class="h-7 w-16 rounded border border-emerald-100 bg-slate-50 px-1 text-right"></td>
                <td class="px-1 py-1"><input :aria-label="`第${index + 1}行总净重`" v-model.number="line.netWeight" placeholder="" type="number" readonly class="h-7 w-16 rounded border border-emerald-100 bg-slate-50 px-1 text-right"></td>
                <td class="px-1 py-1">
                  <ShippingCbmInput v-bind="volumeProps(line, index)" v-model="line.cbmOverride" v-model:dimensions="line.cartonDimensions" label="总体积" />
                </td>
                <ShippingSharedCell :cell="cells.country[index]!" :index="index">
                  <ShippingCountryInput :model-value="line.country" :row-number="index + 1" class="min-w-20" @update:model-value="editCell('country', index, $event)" />
                </ShippingSharedCell>
                <td class="px-1 py-1 text-center">
                  <ShippingCbmInput v-bind="volumeProps(line, index)" :model-value="line.cbmOverride" v-model:dimensions="line.cartonDimensions" dimensions-only />
                </td>
                <td class="px-1 py-1"><input :aria-label="`第${index + 1}行单箱毛重`" v-model.number="line.grossPerCarton" placeholder="" type="number" class="h-7 w-16 rounded border border-emerald-100 px-1 text-right" @input="weightMapping.manual(line)"></td>
                <td class="px-1 py-1"><input :aria-label="`第${index + 1}行单箱净重`" v-model.number="line.netPerCarton" placeholder="" type="number" class="h-7 w-16 rounded border border-emerald-100 px-1 text-right" @input="weightMapping.manual(line)"></td>
                <td class="text-right tabular-nums">
                  <span v-if="cartonCbmFromSpecification(line.cartonDimensions) !== null" class="sheet-value">{{ cartonRateLabel(line) }}</span>
                  <input v-else placeholder="" class="metric" type="number" min="0" step="any" :value="line.cartonVolume ?? ''" :aria-label="`第${index + 1}行单箱体积（ft³）`"
                    title="单位为 ft³，已填写的外箱尺寸优先" @input="updateShipmentVolume(line, ($event.target as HTMLInputElement).value)">
                </td>
                <td class="px-1 py-1">
                  <ShippingBrandField :factory-id="factoryId" :row-number="index + 1" :model-value="line.brand"
                    @update:model-value="brandEdits.edit(line, $event)" />
                </td>
                <td v-if="showShippingNote" class="px-1 py-1"><input :aria-label="`第${index + 1}行船期`" v-model="line.shippingNote" placeholder="" class="h-7 w-28 rounded border border-emerald-100 px-1"></td>
                <ShippingSharedCell v-for="field in endFields" :key="field" :cell="cells[field][index]!" :index="index">
                  <input :aria-label="`第${index + 1}行${sharedLabels[field]}`" :value="line[field]" placeholder="" :title="line[field] || undefined"
                    :data-extra-remark="field === 'extraRemark' ? '' : undefined"
                    :readonly="field === 'so' && !line.manual && cells.so[index]!.span === 1"
                    class="h-7 rounded border border-emerald-100 bg-white px-1 read-only:bg-slate-50"
                    :class="field === 'so' ? 'w-32' : 'w-40'"
                    @input="editCell(field, index, ($event.target as HTMLInputElement).value)">
                </ShippingSharedCell>
                <td class="px-1 py-1 text-center">
                  <ShippingSpacerButton :row-number="index + 1" :active="line.blankAfter" @toggle="line.blankAfter = !line.blankAfter" />
                </td>
                <td class="px-1 py-1 text-center"><button v-if="draft" type="button" class="inline-flex size-6 items-center justify-center rounded text-rose-500 hover:bg-rose-50" aria-label="删除明细" @click="removeLine(index)"><Trash2 class="size-3.5" /></button></td>
              </tr>
              <tr v-if="line.blankAfter" aria-label="空白分隔行">
                <td v-for="(width, part) in spacerWidths(index)" :key="part" :colspan="width" class="h-6 bg-slate-100"></td>
              </tr>
            </template>
            <tr class="bg-slate-50 text-right font-bold tabular-nums text-rose-700">
              <td data-pin="summary" colspan="3" class="bg-slate-50 text-left">
                <div class="flex flex-wrap items-center gap-2 whitespace-nowrap">
                  合计
                  <button type="button" class="inline-flex h-7 items-center gap-1.5 rounded-lg border border-emerald-200 bg-white px-3 text-xs font-semibold text-emerald-800 hover:bg-emerald-50 focus-visible:ring-2 focus-visible:ring-emerald-400" @click="addLine">
                    <Plus class="size-3.5" aria-hidden="true" />添加明细
                  </button>
                  <ShippingContractMailSo truck :factory-id="factoryId" :lines="sheetLines" :disabled="mailImportDisabled"
                    @apply-many="applyManyMailSo" @import-lines="importMailLines" />
                  <ShippingShipmentMatch v-if="factoryId === 'huaxing'" :factory-id="factoryId" :lines="sheetLines"
                    :disabled="mailImportDisabled" @apply="applyShipmentFill" />
                </div>
              </td>
              <td colspan="4"></td>
              <td>{{ totals.quantity }}</td><td v-if="showInnerPack"></td><td></td><td>{{ totals.cartons }}</td><td>{{ totals.boards }}</td>
              <td>{{ totals.grossWeight }}</td><td>{{ totals.netWeight }}</td><td>{{ totals.cbm.toFixed(2) }}</td>
              <td :colspan="detailColumnCount - countryColumn"></td>
            </tr>
            </tbody>
          </table>
        </ShippingDetailScroll>
        <div class="flex flex-wrap items-center gap-2 border-b border-slate-200 px-4 py-2">
          <label class="ml-auto flex items-center gap-1.5 text-xs text-slate-600">
            <input v-model="showShippingNote" type="checkbox" class="accent-emerald-700">显示船期
          </label>
        </div>
        <div class="handover grid gap-x-5 gap-y-2 px-4 py-3 sm:grid-cols-2">
          <label>SO号码
            <input :value="sheetSo.length > 1 ? '看右侧' : sheetSo[0] || ''" placeholder="" readonly :title="sheetSo.join('\n')" class="bg-slate-50">
          </label>
          <ShippingConsolidationField v-model="sheetHeader.sharedTruck" v-model:included="sheetHeader.includeConsolidation"
            :factory-id="factoryId" truck />
          <div class="relative sm:col-span-2">
            <label>交仓名称<input v-model="sheetHeader.warehouseName" placeholder="可手填入仓号或交仓名称" class="bg-yellow-50"></label>
            <button v-if="sheetHeader.warehouseName" type="button" aria-label="清空交仓名称" title="清空交仓名称"
              class="handover-clear right-px" @click="sheetHeader.warehouseName = ''">
              <X class="size-3.5" aria-hidden="true" />
            </button>
          </div>
          <div class="flex items-center gap-2 sm:col-span-2">
            <div v-if="sheetHeader.useDetailedAddress" class="flex min-w-0 flex-1 items-center text-xs text-emerald-950">
              <span class="w-[5.5em] shrink-0">交仓地址</span>
              <ShippingAddressInput v-model="sheetHeader.originPortDetail" label="交仓详细地址" :factory-id="factoryId"
                :short-port="sheetHeader.originPort || sheetHeader.warehouseAddress" compact class="flex-1" />
            </div>
            <div v-else class="relative min-w-0 flex-1">
              <label>交仓地址<input v-model="sheetHeader.warehouseAddress" autocomplete="off" aria-label="交仓地址" placeholder="可手填或选择" class="warehouse-address"></label>
              <button v-if="sheetHeader.warehouseAddress" type="button" aria-label="清空交仓地址" title="清空交仓地址"
                class="handover-clear right-8" @click="sheetHeader.warehouseAddress = ''">
                <X class="size-3.5" aria-hidden="true" />
              </button>
              <ShippingOptionMenu v-model="sheetHeader.warehouseAddress" :factory-id="factoryId" kind="warehouseAddress" label="交仓地址" :options="[]" show-delete-all />
            </div>
            <ShippingAddressToggle v-model="sheetHeader.useDetailedAddress" :detail="sheetHeader.originPortDetail" class="h-8 border border-emerald-100 px-2" />
          </div>
          <ShippingLoadingNotes truck class="sm:col-span-2" :factory-id="factoryId"
            :model-value="sheetHeader.loadingNote ?? ''" @update:model-value="sheetHeader.loadingNote = $event" />
        </div>
        <div class="grid gap-3 border-t border-slate-200 px-4 py-3 sm:grid-cols-3">
          <ShippingContactField v-model="sheetHeader.fromName" :factory-id="factoryId" kind="clerk" caption="制表人" />
          <ShippingCabinetField v-model="sheetHeader.warehouseManager" :factory-id="factoryId" kind="warehouseManager" />
          <label class="text-[11px] text-slate-500">制表日期
            <input :value="sheetHeader.preparedDate" type="date" :class="{ 'sheet-value': sheetHeader.preparedDate }"
              readonly title="自动填写北京时间当天日期" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 bg-slate-50 px-2 text-xs text-slate-900">
          </label>
        </div>
      </article>
      <footer class="flex flex-wrap items-center gap-3">
        <button type="button" class="text-xs font-semibold text-emerald-800 hover:underline" @click="emit('back')">← 返回工厂排期单</button>
        <button type="button" class="ml-auto inline-flex h-9 items-center gap-1.5 rounded-lg bg-emerald-700 px-4 text-[12px] font-semibold text-white disabled:opacity-60" :disabled="exporting || rowLookup.pending.value || weightMapping.pending.value" title="只生成文档，可在下方列表下载或复制" @click="generate">
          <FilePlus2 class="size-3.5" />{{ exporting ? '生成中…' : '生成柜货单' }}
        </button>
      </footer>
      <ShippingSheetExportResult :filename="generatedFilename" :failure="exportFailure" />
      <ShippingCargoFactories v-if="draft" suggest-only :factory-id="props.factoryId" :lines="draft.lines" :carrier="hasMailCargo ? undefined : sheetHeader.transport ?? ''" :suggested-carrier="sheetHeader.factoryCarrier"
        @suggestion="sheetHeader.factoryCarrier = $event" @carrier="setTransportCompany" />
    </template>
    <p v-if="message" role="status" class="text-xs text-emerald-900">{{ message }}</p>

    <ShippingTruckExportHistory :factory-id="factoryId" :refresh-key="historyVersion" @notify="emit('notify', $event)" @import-doc="importGeneratedDoc" />
  </section>
</template>

<style scoped>
.truck-sheet { font-family: "Microsoft YaHei", sans-serif; }
.truck-form-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  align-items: end;
  gap: 8px 12px;
}
.truck-form-row h4 {
  grid-column: 1 / -1;
  font-size: 12px;
  font-weight: 600;
  color: var(--color-emerald-900);
}
@container (400px <= width < 880px) {
  .truck-form-row { display: flex; flex-wrap: wrap; }
  .truck-form-row h4 { flex-basis: 100%; }
  .truck-form-row > :not(h4) { flex: 1 0 34%; min-width: 0; }
  /* Keep the second column aligned with the shipper and carrier fields. */
  .truck-form-row > :nth-child(3) { min-width: 220px; }
}
@container (552px <= width < 880px) {
  .truck-form-row > :not(h4) { flex-basis: 25%; }
}
@container (width >= 880px) {
  .truck-form-row, .truck-form-tools {
    display: grid;
    grid-template-columns: 76px minmax(0, 1fr) minmax(220px, 1fr) repeat(3, minmax(0, 1fr));
  }
  .truck-form-tools > label { grid-column: 1 / 4; grid-template-columns: 76px minmax(0, 1fr); }
  .truck-form-actions { grid-column: 4 / -1; }
  .truck-form-row h4 {
    grid-column: auto;
    align-self: center;
    border-right: 1px solid var(--color-emerald-100);
  }
}
.truck-sheet th, .truck-sheet td {
  border: solid #c5d6d0;
  border-width: 0 1px 1px 0;
  padding: 5px;
}
.truck-sheet th { border-top-width: 1px; padding: 5px 8px; white-space: nowrap; font-weight: 600; }
.truck-sheet thead, .truck-sheet th[data-pin] { background: #edf8f4; }
.truck-sheet tr[data-shipping-detail] > td:first-child { background: #f5faf8; }
.truck-sheet td[data-pin="customer"] { min-width: min(142px, 26cqi); }
.truck-sheet table { font-variant-numeric: tabular-nums; }
.truck-sheet td input { scroll-margin-inline: 2.5rem; }
.truck-sheet input[type=number] { appearance: textfield; }
.truck-sheet input::-webkit-inner-spin-button { appearance: none; }
.truck-sheet .metric, .handover input {
  border: 1px solid var(--color-emerald-100);
  border-radius: 4px;
  padding: 0 6px;
}
.truck-sheet .metric { width: 76px; height: 28px; text-align: right; }
.truck-sheet input:focus-visible, .truck-sheet select:focus-visible {
  outline: 2px solid var(--color-emerald-600);
  outline-offset: -1px;
}
.handover label {
  display: grid;
  grid-template-columns: 5.5em minmax(0, 1fr);
  align-items: center;
  color: #244139;
  font-size: 12px;
}
.handover input { height: 32px; }
.handover .relative input { padding-right: 40px; }
.handover .relative input.warehouse-address { padding-right: 72px; }
.handover-clear {
  position: absolute;
  inset-block: 1px;
  width: 32px;
  display: grid;
  place-items: center;
  color: var(--color-slate-500);
}
.handover-clear:hover, .handover-clear:focus-visible { color: var(--color-rose-700); }
</style>
