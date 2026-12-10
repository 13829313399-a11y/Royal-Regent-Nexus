<script setup lang="ts">
import ShippingCountryInput from './ShippingCountryInput.vue'
import ShippingSpacerButton from './ShippingSpacerButton.vue'
import { newId } from './ids'
import { computed, onMounted, ref, useId, watch } from 'vue'
import { ChevronDown, Download, Plus, Trash2 } from '@lucide/vue'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'
import { getApiErrorMessage } from '@/lib/http'
import {
  draftBulkTruckSheet,
  exportBulkTruckSheet,
  getGeneratedDoc,
  searchScheduleProducts,
  type BulkTruckDraft,
  type BulkTruckHeader,
  type BulkTruckLine,
  type ShippingMailLine,
} from '@/api/shippingMail'
import { listShippingTasks, type ShippingScheduleTask } from '@/api/shippingTasks'
import { downloadBlob } from './downloadBlob'
import { productNameForCode } from './productName'
import { cartonsFromPacking, initializeShipmentVolume, updateShipmentVolume, normalizeShipmentLine, recalculateShipmentWeights, roundShippingNumber, shippingNumber } from './shipmentNumbers'
import { commonPackingListHeader, factoryScheduleLineSource } from './shippingLoadingSources'
import { formatTruckTableName, manualTruckTableName } from './truckTableName'
import ShippingBrandField from './ShippingBrandField.vue'
import ShippingPackingListImport from './ShippingPackingListImport.vue'
import { packingImportVersion, takePackingLines } from './packingImportQueue'
import { SHIPPING_TRADING_HOUSE_OPTIONS } from './shippingTradingHouseOptions'
import ShippingTradingHouseInput from './ShippingTradingHouseInput.vue'
import { createShipmentLineEdits } from './shipmentLineEdits'
import ShippingWeightOptions from './ShippingWeightOptions.vue'
import { useShipmentWeightMapping, setShipmentWeights } from './useShipmentWeightMapping'
import ShippingScheduleRowFeedback from './ShippingScheduleRowFeedback.vue'
import ShippingTruckExportHistory from './ShippingTruckExportHistory.vue'
import { scheduleRowLookupHint, useFactoryScheduleRowLookup } from './useFactoryScheduleRowLookup'

const props = defineProps<{
  factoryId: string
  initialTaskId?: string
  initialTaskRevision?: number
  initialHeader?: Record<string, unknown> | null
  initialLines?: Array<Record<string, unknown>> | null
}>()
const emit = defineEmits<{ notify: [message: string]; back: [] }>()
const tradingHouseId = useId()

const showSchedulePicker = computed(() => props.factoryId !== 'huaxing')
const tasks = ref<ShippingScheduleTask[]>([])
const selectedTaskId = ref('')
const LAST_TASK_KEY = `shipping-truck-last-task:${props.factoryId}`
const search = ref('')
const searchField = ref<'all' | 'contract' | 'filing'>('all')
const searching = ref(false)
const historyVersion = ref(0)
const draft = ref<BulkTruckDraft | null>(null)
const tradingHouseEdits = createShipmentLineEdits('tradingHouse')
const brandEdits = createShipmentLineEdits('brand')
const headerTradingHouse = computed({
  get: () => draft.value?.header.tradingHouse ?? '',
  set: syncHeaderTradingHouse,
})
const DEFAULT_COUNTRY = '中国'
const starterLines = ref([emptyTruckLine()])
const sheetLines = computed(() => draft.value?.lines ?? starterLines.value)
const loading = ref(false)
const exporting = ref(false)
const message = ref('')
let draftLoad = 0
let restoredDraft: BulkTruckDraft | null = null

const weightMapping = useShipmentWeightMapping(() => props.factoryId, () => sheetLines.value)
const rowLookup = useFactoryScheduleRowLookup<BulkTruckLine>({
  factoryId: () => props.factoryId,
  lines: () => sheetLines.value,
  async apply(line, row, canApply) {
    const source = factoryScheduleLineSource(row)
    if (!draft.value) {
      const scheduled = await draftBulkTruckSheet(props.factoryId, row.task_id)
      if (!canApply()) return
      draft.value = {
        ...scheduled,
        header: {
          ...scheduled.header, contractNo: source.contract_no, filingCode: source.product_code,
          poNo: row.customer_po, bookingNo: row.so_number, country: source.country || DEFAULT_COUNTRY,
          brandName: row.brand || scheduled.header.brandName, brandNote: row.brand || scheduled.header.brandNote,
        },
        lines: starterLines.value,
      }
      starterLines.value = [emptyTruckLine()]
      syncTableName()
    }
    const weights = { grossPerCarton: line.grossPerCarton, netPerCarton: line.netPerCarton }
    const mapped = lineFromSeed(source, {})
    Object.assign(line, mapped, {
      id: line.id, filingCode: line.filingCode, tradingHouse: tradingHouseEdits.fromSchedule(line, source.tradingHouse), boards: line.boards, manual: line.manual,
      brand: brandEdits.fromSchedule(line, mapped.brand),
    })
    setShipmentWeights(line, weights)
  },
})

const totals = computed(() => {
  const sum = (key: keyof BulkTruckLine) => sheetLines.value
    .reduce((total, line) => total + (Number(line[key]) || 0), 0)
  return {
    quantity: sum('quantity'), cartons: sum('cartons'), grossWeight: sum('grossWeight'),
    netWeight: sum('netWeight'), cbm: sum('cbm'),
  }
})

async function loadTasks() {
  try {
    tasks.value = await listShippingTasks(props.factoryId)
  } catch (error) {
    message.value = `无法读取工厂排期：${getApiErrorMessage(error)}`
  }
}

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
    const scheduled = await draftBulkTruckSheet(props.factoryId, taskId)
    if (load !== draftLoad) return
    draft.value = scheduled
    draft.value.lines.forEach(normalizeTruckLine)
    const header = draft.value.header
    header.tableNameEdited = Boolean(manualTruckTableName(header.tableName, header.tableNameEdited, header.transport, header.originPort))
    applyInitialHeader()
    if (!header.country?.trim()) header.country = DEFAULT_COUNTRY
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
  if (!current) return
  const blank = current.lines.filter((line) => !String(line.name || '').trim() && String(line.filingCode || '').trim())
  if (!blank.length) return
  const names = new Map<string, string>()
  for (const line of blank) {
    const code = String(line.filingCode || '').trim()
    const contract = String(line.contract || '').trim()
    try {
      const items = await searchScheduleProducts(props.factoryId, code)
      const candidates = items.filter((item) => item.product_name && (String(item.product_code || '').replace(/\s+/g, '') === code.replace(/\s+/g, '') || String(item.product_name).includes(code)))
      const hit = candidates.find((item) => contract && String(item.contract_no || '').trim() === contract) || candidates[0]
      if (hit?.product_name) {
        names.set(`${contract}|${code}`, String(hit.product_name))
        names.set(`|${code}`, String(hit.product_name))
      }
    } catch {
      // keep names blank when schedule lookup fails
    }
  }
  for (const line of current.lines) {
    const code = String(line.filingCode || '').trim()
    const contract = String(line.contract || '').trim()
    const name = names.get(`${contract}|${code}`) || names.get(`|${code}`)
    line.name = productNameForCode(line.name || name, code)
  }
  if (notifyMissing) {
    const missing = current.lines.filter((line) => !String(line.name || '').trim() && String(line.filingCode || '').trim()).length
    if (missing) emit('notify', `有 ${missing} 行未找到货名，请手工补充后再导出。`)
  }
}

function matchesImportedTask() {
  return !props.initialTaskId || props.initialTaskId === draft.value?.taskId
}

function applyInitialHeader() {
  if (!draft.value || !props.initialHeader || !matchesImportedTask()) return
  const source = props.initialHeader
  const text = (value: unknown) => String(value ?? '').trim()
  const brand = text(source.brandName) || text(source.brandNote) || text(source.brand)
  if (brand) draft.value.header.brandName = brand
  if (text(source.shipper)) draft.value.header.shipper = text(source.shipper)
  if (text(source.consignee)) draft.value.header.consignee = text(source.consignee)
  if (text(source.country) || text(source.destinationCountry)) draft.value.header.country = text(source.country) || text(source.destinationCountry)
  if (text(source.contractNo)) draft.value.header.contractNo = text(source.contractNo)
  if (text(source.tradingHouse)) draft.value.header.tradingHouse = text(source.tradingHouse)
  if (text(source.plate)) draft.value.header.plate = text(source.plate)
  if (text(source.vehicle)) draft.value.header.vehicle = text(source.vehicle)
  if (text(source.truckType)) draft.value.header.truckType = text(source.truckType)
  if (text(source.truckCount)) draft.value.header.truckCount = text(source.truckCount)
  if (text(source.warehouseNo)) draft.value.header.warehouseNo = text(source.warehouseNo)
  if (text(source.originPort)) draft.value.header.originPort = text(source.originPort)
  if (source.cargoType === '散货' || source.cargoType === '柜货') draft.value.header.cargoType = source.cargoType
  if (text(source.poNo)) draft.value.header.poNo = text(source.poNo)
  if (text(source.orderNo)) draft.value.header.orderNo = text(source.orderNo)
  if (text(source.filingCode)) draft.value.header.filingCode = text(source.filingCode)
  if (text(source.bookingNo) || text(source.soNo)) draft.value.header.bookingNo = text(source.bookingNo) || text(source.soNo)
  const carrier = text(source.transport) || text(source.transportCompanyName) || text(source.transportCompany)
  if (carrier) {
    draft.value.header.transportCompanyName = carrier
    draft.value.header.transport = carrier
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
}

function lineFromSeed(row: Record<string, unknown>, header: Partial<BulkTruckHeader> = draft.value!.header): BulkTruckLine {
  const quantity = shippingNumber(row.quantity)
  const cartons = shippingNumber(row.cartons) ?? cartonsFromPacking(quantity, row.coefficient)
  const grossWeight = shippingNumber(row.grossWeight ?? row.gross_weight)
  const netWeight = shippingNumber(row.netWeight ?? row.net_weight)
  const cbm = row.cbm == null ? null : Number(row.cbm)
  const code = String(row.filingCode || row.product_code || '').trim()
  const grossPerCarton = cartons && grossWeight !== null ? Math.round((grossWeight / cartons) * 1000) / 1000 : null
  const netPerCarton = cartons && netWeight !== null ? Math.round((netWeight / cartons) * 1000) / 1000 : null
  const line: BulkTruckLine = {
    id: newId(),
    ...(row.blankAfter === true ? { blankAfter: true } : {}),
    tradingHouse: String(row.tradingHouse || header.tradingHouse || header.brandName || 'ZURU').trim(),
    contract: String(row.contract || row.contract_no || header.contractNo || '').trim(),
    filingCode: code,
    declareCode: String(row.declareCode || code).trim(),
    coefficient: row.coefficient != null ? Number(row.coefficient) : (cartons && quantity ? Math.round((quantity / cartons) * 1000) / 1000 : null),
    name: String(row.name || row.description || row.product_name || '').trim(),
    quantity,
    cartons,
    boards: String(row.boards || ''),
    grossWeight,
    netWeight,
    cbm,
    cartonVolume: shippingNumber(row.cartonVolume),
    country: String(row.country || row.destination_country || header.country || '').trim(),
    grossPerCarton: shippingNumber(row.grossPerCarton) ?? grossPerCarton,
    netPerCarton: shippingNumber(row.netPerCarton) ?? netPerCarton,
    cbmPerCarton: shippingNumber(row.cbmPerCarton),
    brand: String(row.brand ?? header.brandName ?? '').trim(),
    so: String(row.so || row.so_number || header.bookingNo || '').trim(),
    po: String(row.po || row.cartonMark || row.customer_po || header.poNo || '').trim(),
    shippingNote: String(row.shippingNote || ''),
    remark: String(row.remark || ''),
  }
  normalizeTruckLine(line)
  return line
}

function mergeBulkLines(incoming: BulkTruckLine[], fromMail = false) {
  if (!draft.value || !incoming.length) return
  const existing = new Map<string, BulkTruckLine>(
    draft.value.lines
      .filter((line) => !isBlankBulkLine(line))
      .map((line) => [`${String(line.contract || '').trim()}|${String(line.filingCode || '').trim()}`, line] as const),
  )
  for (const mapped of incoming) {
    if (!mapped.contract && !mapped.filingCode) continue
    const key = `${mapped.contract}|${mapped.filingCode}`
    const previous = existing.get(key)
    if (previous) {
      if (mapped.blankAfter) previous.blankAfter = true
      if (fromMail && mapped.country) previous.country = mapped.country
      continue
    }
    const blankIndex = draft.value.lines.findIndex(isBlankBulkLine)
    if (blankIndex >= 0) {
      const blank = draft.value.lines[blankIndex]!
      mapped.id = blank.id
      mapped.blankAfter ||= blank.blankAfter
      draft.value.lines.splice(blankIndex, 1, mapped)
    } else {
      draft.value.lines.push(mapped)
    }
    existing.set(key, mapped)
  }
}

async function applyImportedOrScheduleLines(refreshCountry = false) {
  const current = draft.value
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
    if (draft.value !== current) return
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
  if (!current || !matchesImportedTask()) return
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
  if (draft.value !== current) return
  dedupeLines()
  await fillMissingNames()
  if (draft.value !== current) return
  applyHeaderBrandToLines()
})

function dedupeLines() {
  if (!draft.value) return 0
  const seen = new Set<string>()
  const before = draft.value.lines.length
  draft.value.lines = draft.value.lines.filter((line) => {
    const contract = String(line.contract || '').trim()
    const code = String(line.filingCode || '').trim()
    if (!contract && !code) return true
    if (code && !contract) return false
    const key = `${contract}|${code}`
    if (seen.has(key)) return false
    seen.add(key)
    return true
  })
  return before - draft.value.lines.length
}

async function runSearch() {
  const query = search.value.trim()
  if (!query) return
  const load = draftLoad
  searching.value = true
  message.value = ''
  try {
    dedupeLines()
    const items = await searchScheduleProducts(props.factoryId, query)
    if (load !== draftLoad) return
    if (!draft.value) {
      message.value = '请先选择工厂排期'
      return
    }
    let added = 0
    let skipped = 0
    const existing = new Set(draft.value.lines.map((line) => `${String(line.contract || '').trim()}|${String(line.filingCode || '').trim()}`))
    for (const item of items) {
      const code = String(item.product_code || '').trim()
      if (!code) continue
      const cartons = shippingNumber(item.cartons) ?? cartonsFromPacking(item.quantity, item.coefficient)
      const mapped: BulkTruckLine = {
        id: newId(),
        tradingHouse: draft.value.header.tradingHouse || String(item.customer || '') || 'ZURU',
        contract: String(item.contract_no || ''),
        filingCode: code,
        declareCode: code,
        coefficient: Number(item.coefficient) || (cartons ? (Number(item.quantity) || 0) / cartons : null),
        name: String(item.product_name || ''),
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
        po: String(item.customer_po || draft.value.header.poNo || ''),
        shippingNote: '',
        remark: '',
      }
      if (!String(mapped.contract || '').trim()) {
        skipped += 1
        continue
      }
      const key = `${String(mapped.contract || '').trim()}|${String(mapped.filingCode || '').trim()}`
      if (existing.has(key)) {
        skipped += 1
        continue
      }
      normalizeTruckLine(mapped)
      existing.add(key)
      const blankIndex = draft.value.lines.findIndex((line) => !line.filingCode?.trim() && (line.cartons == null || Number(line.cartons) === 0))
      if (blankIndex >= 0) {
        const blank = draft.value.lines[blankIndex]!
        draft.value.lines.splice(blankIndex, 1, { ...mapped, id: blank.id })
      } else {
        draft.value.lines.push(mapped)
      }
      added += 1
    }
    if (!added && skipped) message.value = `合同号 + 备案货号已存在，不能重复导入（跳过 ${skipped} 行）`
    else message.value = added ? `已找到备案号 ${query} 并填入 ${added} 行` : `未找到备案号 ${query} 对应的业务排期`
  } catch (error) {
    if (load === draftLoad) message.value = `搜索失败：${getApiErrorMessage(error)}`
  } finally {
    searching.value = false
  }
}

function applyHeaderBrandToLines(previousBrand = '') {
  if (!draft.value) return
  const header = draft.value.header
  const brand = String(header.brandName || '').trim()
  if (!brand) return
  brandEdits.applyHeader(draft.value.lines, previousBrand, brand)
}

function updateHeaderBrand(brand: string) {
  const header = draft.value?.header
  if (!header) return
  const previousBrand = header.brandName?.trim()
  header.brandName = brand
  if (props.factoryId === 'huaxing') {
    header.brandNote = brand
    applyHeaderBrandToLines(previousBrand)
  }
}

function syncHeaderTradingHouse(value: string) {
  const current = draft.value
  if (!current) return
  const tradingHouse = value.trim()
  tradingHouseEdits.applyHeader(current.lines, current.header.tradingHouse ?? '', tradingHouse)
  current.header.tradingHouse = tradingHouse
}

function syncHeaderCountry() {
  const current = draft.value
  if (!current) return
  const country = current.header.country?.trim() || DEFAULT_COUNTRY
  current.header.country = country
  current.lines.forEach((line) => { line.country = country })
}

async function importGeneratedDoc(docId: string) {
  const load = ++draftLoad
  loading.value = false
  try {
    const detail = await getGeneratedDoc(props.factoryId, docId)
    if (load !== draftLoad) return
    const header: BulkTruckHeader = { ...emptyTruckHeader(), ...detail.header }
    const lines = (detail.lines as Array<Record<string, unknown>>)
      .map(row => ({ ...emptyTruckLine(header.country), ...row, id: newId(), manual: true,
        name: typeof row.name === 'string' ? row.name : String(row.productName ?? ''),
      }))
    restoreDraft({ header, lines, taskId: String(detail.task_id || ''), totals: {} })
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
  weightMapping.restore(value.lines)
  draft.value = value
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
    const tradingHouse = String(preferredTrading || line.client || header.tradingHouse || defaultTrading).trim()
    const cartons = line.cartons ?? null
    const gross = line.gross_weight ?? null
    const net = line.net_weight ?? null
    const cbm = line.cbm ?? null
    return {
      ...emptyTruckLine(),
      tradingHouse,
      contract,
      filingCode: code,
      declareCode: code,
      quantity: line.quantity ?? null,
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
      po: String(line.customer_po || '').trim(),
      shippingNote: String(line.closing || '').trim(),
      remark: String(line.factory || '').trim(),
      name: String(line.product_name || '').trim(),
      manual: true,
    }
  })
  draft.value.lines = [
    ...draft.value.lines.filter(line => line.contract || line.filingCode || line.cartons != null),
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
  draft.value = { taskId: '', lines: [], totals: {}, header: emptyTruckHeader() }
  applyPackingList(lines, '邮件识别的装箱表')
}

function emptyTruckHeader(): BulkTruckHeader {
  return {
    toNames: [], fromName: '', sheetDate: '', vehicle: '', transport: '', truckType: '',
    tradeTerm: '', tableName: '', cutoff: '', originPort: '',
  }
}

watch(() => packingImportVersion.value, consumeQueuedPackingLines)

function toggleEndBlank() {
  const lines = draft.value?.lines ?? []
  const last = lines[lines.length - 1]
  if (last) last.blankAfter = !last.blankAfter
}

function toDateTimeLocal(value: unknown) {
  const text = String(value || '').trim()
  if (!text) return ''
  if (/^\d{4}-\d{2}-\d{2}$/.test(text)) return `${text}T00:00`
  return text.slice(0, 16)
}

function syncTableName() {
  if (!draft.value) return
  const header = draft.value.header
  if (header.tableNameEdited) return
  header.tableName = formatTruckTableName(header.transport, header.originPort)
}

function onTableNameInput(event: Event) {
  if (draft.value) draft.value.header.tableNameEdited = Boolean((event.target as HTMLInputElement).value.trim())
}

function normalizeTruckLine(line: BulkTruckLine) {
  normalizeShipmentLine(line)
  initializeShipmentVolume(line)
}

function recalcCartons(line: BulkTruckLine, event: Event) {
  const input = event.target as HTMLInputElement
  const cartons = roundShippingNumber(input.value)
  const coefficient = shippingNumber(line.coefficient)
  line.cartons = cartons
  if (cartons !== null) {
    const value = String(cartons)
    if (input.value !== value) input.value = value
    if (coefficient !== null && coefficient > 0) line.quantity = Math.round(cartons * coefficient * 1000) / 1000
  }
  recalculateShipmentWeights(line)
  initializeShipmentVolume(line)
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
  const current = draft.value
  if (!current) return
  const line = emptyTruckLine(current.header.country || DEFAULT_COUNTRY)
  line.tradingHouse = current.header.tradingHouse ?? ''
  current.lines.push(line)
}

function removeLine(index: number) {
  if (!draft.value) return
  draft.value.lines.splice(index, 1)
}

async function download() {
  if (!draft.value || exporting.value || rowLookup.pending.value || weightMapping.pending.value) return
  syncTableName()
  exporting.value = true
  try {
    const { blob, filename } = await exportBulkTruckSheet(props.factoryId, draft.value)
    emit('notify', await downloadBlob(blob, filename, 'truck'))
    historyVersion.value += 1
  } catch (error) {
    message.value = `导出失败：${getApiErrorMessage(error)}`
  } finally {
    exporting.value = false
  }
}

onMounted(async () => {
  consumeQueuedPackingLines()
  if (showSchedulePicker.value) await loadTasks()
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
  () => draft.value
    ? `${draft.value.header.transport || ''}|${draft.value.header.originPort || ''}`
    : '',
  (value, previous) => {
    if (value && value !== previous) syncTableName()
  },
)
watch([draft, () => draft.value?.header.brandName], ([current, brand], [previous, previousBrand]) => {
  if (brand === previousBrand || (current !== previous && current === restoredDraft)) return
  applyHeaderBrandToLines()
})

watch([() => props.initialTaskId, () => props.initialTaskRevision], ([taskId]) => {
  if (!taskId) return
  selectedTaskId.value = taskId
  void loadDraft()
}, { immediate: true })
</script>

<template>
  <section class="space-y-4" aria-label="盐田散货车货表">
    <div class="rounded-xl border border-emerald-100/80 bg-gradient-to-b from-white to-emerald-50/50 p-4">
      <div class="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h2 class="text-[16px] font-bold text-emerald-950">2026 盐田散货（W 车）</h2>
          <p class="mt-0.5 text-[11px] text-slate-500">散货送仓车货表；数量 = 箱数 × 每箱数量，毛重/净重 = 每箱重量 × 箱数。</p>
        </div>
        <div class="flex flex-wrap items-center gap-2">
          <ShippingPackingListImport
            :factory-id="factoryId"
            @import="applyPackingList"
            @notify="(value: string) => { message = value }"
          />
          <button type="button" class="text-[11px] font-semibold text-emerald-800 hover:underline" @click="emit('back')">← 返回工厂排期单</button>
        </div>
      </div>
      <p v-if="message" class="mt-2 text-[11px] text-rose-600">{{ message }}</p>
      <p v-if="loading" class="mt-2 text-[11px] text-slate-500">正在生成…</p>
      <p v-else-if="!draft && !showSchedulePicker && !message" class="mt-2 text-[11px] text-slate-500">可从上方「邮件信息资料」导入车的出货单，或按下方明细行填写。</p>
      <div v-if="!draft && showSchedulePicker" class="mt-3 flex flex-wrap items-center gap-2">
        <select v-model="selectedTaskId" aria-label="选择工厂排期" class="h-9 rounded-lg border border-emerald-200 bg-white px-2 text-[12px]" @change="loadDraft">
          <option value="">选择工厂排期</option>
          <option v-for="task in tasks" :key="task.id" :value="task.id">
            {{ task.so_number || task.id }} · {{ task.port || '-' }} · {{ task.planned_ship_date || '-' }}
          </option>
        </select>
      </div>
    </div>

    <template v-if="draft">
      <div class="rounded-xl border border-emerald-100/80 bg-white p-4">
        <div class="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <label class="text-[11px] text-slate-500">发货商
            <input v-model="draft.header.shipper" type="text" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
          </label>
          <label class="text-[11px] text-slate-500">收货商
            <input v-model="draft.header.consignee" type="text" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
          </label>
          <label class="text-[11px] text-slate-500">合同号
            <input v-model="draft.header.contractNo" type="text" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]" @change="void applyImportedOrScheduleLines()">
          </label>
          <label class="text-[11px] text-slate-500">订舱号/SO
            <input v-model="draft.header.bookingNo" type="text" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
          </label>
          <label class="text-[11px] text-slate-500">备案货号
            <input v-model="draft.header.filingCode" type="text" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]" @change="void applyImportedOrScheduleLines()">
          </label>
          <label class="text-[11px] text-slate-500">箱唛（PO）
            <input v-model="draft.header.poNo" type="text" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
          </label>
          <ShippingCountryInput v-model="draft.header.country" @change="syncHeaderCountry" />
          <ShippingBrandField
            :model-value="draft.header.brandName"
            :factory-id="factoryId"
            @update:model-value="updateHeaderBrand"
          />
          <div class="min-w-0 text-[11px] text-slate-500">
            <label :for="tradingHouseId">洋行</label>
            <div class="relative mt-1">
              <input :id="tradingHouseId" v-model.trim="headerTradingHouse" type="text" placeholder="可手填或选择"
                class="block h-9 w-full rounded-lg border border-emerald-100 px-2 pr-10 text-[12px]">
              <DropdownMenu>
                <DropdownMenuTrigger as-child>
                  <button type="button" aria-label="选择洋行" class="absolute inset-y-px right-px inline-flex w-8 items-center justify-center rounded-r-lg border-l border-emerald-100 text-emerald-800 hover:bg-emerald-50 focus-visible:ring-2 focus-visible:ring-emerald-400">
                    <ChevronDown class="size-4" aria-hidden="true" />
                  </button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end" :side-offset="4" aria-label="洋行选项" class="rounded-lg border border-emerald-100 bg-white">
                  <DropdownMenuItem v-for="option in SHIPPING_TRADING_HOUSE_OPTIONS" :key="option" class="text-[12px]" @select="syncHeaderTradingHouse(option)">{{ option }}</DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
            </div>
          </div>
          <label class="text-[11px] text-slate-500">车头注明（车次）
            <input v-model="draft.header.vehicle" type="text" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
          </label>
          <label class="text-[11px] text-slate-500">到货截止日期
            <input type="datetime-local" :value="toDateTimeLocal(draft.header.arrivalCutoff)" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]" @input="draft.header.arrivalCutoff = ($event.target as HTMLInputElement).value">
          </label>
          <label class="text-[11px] text-slate-500">发车日期
            <input v-model="draft.header.sheetDate" type="date" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
          </label>
          <label class="text-[11px] text-slate-500">运输公司
            <input v-model="draft.header.transport" type="text" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
          </label>
          <label class="text-[11px] text-slate-500">派车公司
            <input v-model="draft.header.consolidator" type="text" placeholder="自己填" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
          </label>
          <label class="text-[11px] text-slate-500">成交方式
            <select v-model="draft.header.tradeTerm" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
              <option value="FOB">FOB</option>
              <option value="EXW">EXW</option>
            </select>
          </label>
          <label class="text-[11px] text-slate-500">出港口
            <select v-model="draft.header.originPort" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 bg-white px-2 text-[12px]">
              <option value="">请选择</option>
              <option v-if="draft.header.originPort && !['盐田', '蛇口'].includes(draft.header.originPort)" :value="draft.header.originPort">{{ draft.header.originPort }}</option>
              <option value="盐田">盐田</option>
              <option value="蛇口">蛇口</option>
            </select>
          </label>
          <label class="text-[11px] text-slate-500">截单日期
            <input type="datetime-local" :value="toDateTimeLocal(draft.header.cutoff)" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]" @input="draft.header.cutoff = ($event.target as HTMLInputElement).value">
          </label>
          <label class="text-[11px] text-slate-500">车牌
            <input v-model="draft.header.plate" type="text" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
          </label>
          <label v-if="factoryId !== 'huaxing'" class="text-[11px] text-slate-500">备注
            <input v-model="draft.header.remark" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
          </label>
          <label class="text-[11px] text-slate-500">入仓号 <span class="ml-1 rounded bg-slate-100 px-1 text-[9px] text-slate-500">邮件自动识别</span>
            <input v-model="draft.header.warehouseNo" type="text" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
          </label>
          <label key="tableName" class="text-[11px] text-slate-500">表格名称
            <input v-model="draft.header.tableName" placeholder="例如：成隆达运输，出盐田" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]" @input="onTableNameInput">
          </label>
          <label class="text-[11px] text-slate-500">文件名
            <input v-model="draft.header.filenameOverride" type="text" placeholder="留空自动命名" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
          </label>
          <label class="text-[11px] text-slate-500">车型（吨数）
            <select v-model="draft.header.truckType" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
              <option value="3T">3吨</option>
              <option value="5T">5吨</option>
              <option value="8T">8吨</option>
              <option value="10T">10吨</option>
              <option value="12T">12吨</option>
              <option value="15T">15吨</option>
              <option value="客上车">客上车</option>
              <option value="W">客车W车</option>
            </select>
          </label>
          <label key="truckCount" class="text-[11px] text-slate-500">车辆数量
            <input v-model="draft.header.truckCount" type="number" min="1" step="1" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
          </label>
          <label class="text-[11px] text-slate-500">船务
            <select v-model="draft.header.fromName" class="mt-1 h-9 w-full rounded-lg border border-emerald-100 px-2 text-[12px]">
              <option value="农建壮">农建壮</option>
              <option value="小美">小美</option>
            </select>
          </label>
        </div>
      </div>
      <div class="mt-3 flex flex-wrap items-center justify-end gap-2">
        <select v-model="searchField" aria-label="搜索字段" class="h-9 rounded-lg border border-emerald-200 bg-white px-2 text-[12px]">
          <option value="all">全部</option>
          <option value="contract">合同号</option>
          <option value="filing">备案货号</option>
        </select>
        <input
          v-model="search"
          type="search"
          aria-label="搜索合同号或备案货号"
          placeholder="搜索合同号 / 备案货号"
          class="h-9 w-[200px] rounded-lg border border-emerald-200 bg-white px-2.5 text-[12px]"
          @keyup.enter="runSearch"
        >
        <button type="button" class="h-9 rounded-lg bg-emerald-700 px-3 text-[12px] font-semibold text-white disabled:opacity-60" :disabled="searching" @click="runSearch">{{ searching ? '搜索中…' : '搜索' }}</button>
        <select v-if="showSchedulePicker" v-model="selectedTaskId" aria-label="选择工厂排期" class="h-9 rounded-lg border border-emerald-200 bg-white px-2 text-[12px]" @change="loadDraft">
          <option value="">选择工厂排期</option>
          <option v-for="task in tasks" :key="task.id" :value="task.id">
            {{ task.so_number || task.id }} · {{ task.port || '-' }} · {{ task.planned_ship_date || '-' }}
          </option>
        </select>
        <button type="button" class="h-9 rounded-lg border border-emerald-200 bg-white px-3 text-[12px] font-semibold text-emerald-800" @click="emit('back')">← 返回工厂排期</button>
        <button type="button" class="inline-flex h-9 items-center gap-1.5 rounded-lg bg-emerald-700 px-4 text-[12px] font-semibold text-white disabled:opacity-60" :disabled="exporting || rowLookup.pending.value || weightMapping.pending.value" @click="download">
          <Download class="size-3.5" />{{ exporting ? '生成中…' : '导出发货表' }}
        </button>
      </div>
    </template>

    <template v-if="draft || (!showSchedulePicker && !loading)">
      <p class="px-1 text-[11px] text-slate-500">{{ scheduleRowLookupHint }}</p>
      <div class="overflow-x-auto rounded-xl border border-emerald-100/80 bg-white">
        <p v-if="weightMapping.incomplete.value" class="px-2 py-1 text-[11px] text-amber-800">部分货号映射未能读取。<button type="button" class="underline" :disabled="weightMapping.pending.value" @click="weightMapping.retry">重新读取</button></p>
        <table class="w-full min-w-[1600px] text-left text-[11px]">
          <thead class="bg-emerald-50 text-emerald-900/70">
            <tr>
              <th class="px-2 py-2">序号</th><th class="w-36 px-2 py-2">洋行</th><th class="px-2 py-2">合约</th>
              <th class="px-2 py-2">工厂备案货号</th><th class="px-2 py-2">出货申报货号</th><th class="px-2 py-2">货名</th><th class="px-2 py-2">数量</th>
              <th class="px-2 py-2">箱数</th><th class="px-2 py-2">毛重</th><th class="px-2 py-2">净重</th>
              <th class="px-2 py-2">CBM</th><th class="px-2 py-2">出口国家</th><th class="px-2 py-2">每箱毛重</th>
              <th class="px-2 py-2">每箱净重</th><th class="px-2 py-2">每箱体积 (ft³)</th><th class="px-2 py-2">品牌</th>
              <th class="px-2 py-2">SO/订舱号</th><th class="px-2 py-2">PO/箱唛</th><th class="px-2 py-2">船期</th><th class="px-2 py-2">备注</th>
              <th class="px-2 py-2">板数</th><th></th>
            </tr>
          </thead>
          <tbody class="divide-y divide-emerald-50">
            <template v-for="(line, index) in sheetLines" :key="line.id">
              <tr data-shipping-detail class="align-top">
                <td class="px-1 py-1 text-center">{{ index + 1 }}</td>
                <td class="px-1 py-1">
                  <ShippingTradingHouseInput :model-value="line.tradingHouse" :row-number="index + 1" @update:model-value="tradingHouseEdits.edit(line, $event)" />
                </td>
                <td class="px-1 py-1">
                  <input v-model="line.contract" :aria-label="`第${index + 1}行合同号`" class="h-7 w-28 rounded border border-emerald-100 bg-white px-1"
                    @input="rowLookup.clear(line)" @change="rowLookup.match(line)" @keydown.enter="rowLookup.enter($event, line)">
                </td>
                <td class="px-1 py-1">
                  <input v-model="line.filingCode" :aria-label="`第${index + 1}行工厂备案货号`" class="h-7 w-28 rounded border border-emerald-100 bg-white px-1"
                    @input="rowLookup.clear(line)" @change="rowLookup.match(line)" @keydown.enter="rowLookup.enter($event, line)">
                  <ShippingScheduleRowFeedback :feedback="rowLookup.feedback(line)" :row-number="index + 1" @choose="rowLookup.choose(line, $event)" />
                  <ShippingWeightOptions :key="line.filingCode" :options="weightMapping.options(line)" :weights="line" :unmatched="weightMapping.unmatched(line)" :row-number="index + 1" @choose="weightMapping.choose(line, $event)" />
                </td>
                <td class="px-1 py-1"><input v-model="line.declareCode" :aria-label="`第${index + 1}行出货申报货号`" :readonly="!line.manual" :class="line.manual ? 'bg-white' : 'bg-slate-50'" class="h-7 w-28 rounded border border-emerald-100 px-1"></td>
                <td class="px-1 py-1"><input v-model="line.name" placeholder="待补货名" class="h-7 w-36 rounded border border-emerald-100 bg-white px-1"></td>
                <td class="px-1 py-1"><input v-model.number="line.quantity" type="number" class="h-7 w-20 rounded border border-emerald-100 px-1 text-right"></td>
                <td class="px-1 py-1"><input :value="line.cartons ?? ''" type="number" step="1" class="h-7 w-16 rounded border border-emerald-100 px-1 text-right" @input="recalcCartons(line, $event)"></td>
                <td class="px-1 py-1"><input v-model.number="line.grossWeight" type="number" readonly class="h-7 w-16 rounded border border-emerald-100 bg-slate-50 px-1 text-right"></td>
                <td class="px-1 py-1"><input v-model.number="line.netWeight" type="number" readonly class="h-7 w-16 rounded border border-emerald-100 bg-slate-50 px-1 text-right"></td>
                <td class="px-1 py-1"><output :aria-label="`第${index + 1}行CBM`" class="block py-1 text-right tabular-nums">{{ line.cbm?.toFixed(2) }}</output></td>
                <td class="px-1 py-1"><ShippingCountryInput v-model="line.country" :row-number="index + 1" class="w-20" /></td>
                <td class="px-1 py-1"><input v-model.number="line.grossPerCarton" type="number" class="h-7 w-14 rounded border border-emerald-100 px-1 text-right" @input="weightMapping.manual(line)"></td>
                <td class="px-1 py-1"><input v-model.number="line.netPerCarton" type="number" class="h-7 w-14 rounded border border-emerald-100 px-1 text-right" @input="weightMapping.manual(line)"></td>
                <td class="px-1 py-1"><input :value="line.cartonVolume == null ? null : Number(line.cartonVolume.toPrecision(12))" type="number" min="0" step="any" :aria-label="`第${index + 1}行每箱体积`" class="h-7 w-20 rounded border border-emerald-100 px-1 text-right" @input="updateShipmentVolume(line, ($event.target as HTMLInputElement).value)"></td>
                <td class="px-1 py-1"><input v-model.trim="line.brand" :aria-label="`第${index + 1}行品牌`" class="h-7 w-28 rounded border border-emerald-100 bg-white px-1" @input="brandEdits.markEdited(line)"></td>
                <td class="px-1 py-1"><input v-model="line.so" :readonly="!line.manual" :class="line.manual ? 'bg-white' : 'bg-slate-50'" class="h-7 w-28 rounded border border-emerald-100 px-1"></td>
                <td class="px-1 py-1"><input v-model="line.po" :readonly="!line.manual" :class="line.manual ? 'bg-white' : 'bg-slate-50'" class="h-7 w-20 rounded border border-emerald-100 px-1"></td>
                <td class="px-1 py-1"><input v-model="line.shippingNote" class="h-7 w-28 rounded border border-emerald-100 px-1"></td>
                <td class="px-1 py-1"><input v-model="line.remark" class="h-7 w-28 rounded border border-emerald-100 px-1"></td>
                <td class="px-1 py-1"><input v-model="line.boards" aria-label="板数" class="h-7 w-12 rounded border border-emerald-100 px-1"></td>
                <td class="px-1 py-1 text-center"><button v-if="draft" type="button" class="inline-flex size-6 items-center justify-center rounded text-rose-500 hover:bg-rose-50" aria-label="删除明细" @click="removeLine(index)"><Trash2 class="size-3.5" /></button></td>
              </tr>
              <tr v-if="line.blankAfter" aria-label="空白分隔行"><td colspan="22" class="h-6 bg-white"></td></tr>
            </template>
            <tr class="bg-emerald-50/60 font-semibold text-emerald-950">
              <td class="px-2 py-2" colspan="6">
                <div class="flex flex-col items-start gap-2">
                  <span>合计</span>
                  <button v-if="draft" type="button" class="inline-flex h-8 items-center gap-1.5 rounded-lg border border-emerald-300 bg-white px-3 text-[12px] font-semibold text-emerald-800 hover:bg-emerald-50" @click="addLine">
                    <Plus class="size-3.5" />添加明细
                  </button>
                  <ShippingSpacerButton v-if="draft" :row-number="draft.lines.length" :active="!!draft.lines[draft.lines.length - 1]?.blankAfter" @toggle="toggleEndBlank" />
                </div>
              </td>
              <td class="px-2 py-2 text-right">{{ totals.quantity }}</td>
              <td class="px-2 py-2 text-right">{{ totals.cartons }}</td>
              <td class="px-2 py-2 text-right">{{ totals.grossWeight }}</td>
              <td class="px-2 py-2 text-right">{{ totals.netWeight }}</td>
              <td class="px-2 py-2 text-right">{{ totals.cbm.toFixed(2) }}</td>
              <td colspan="11"></td>
            </tr>
          </tbody>
        </table>
      </div>
    </template>

    <ShippingTruckExportHistory :factory-id="factoryId" :refresh-key="historyVersion" @notify="emit('notify', $event)" @import-doc="importGeneratedDoc" />
  </section>
</template>
