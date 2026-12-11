import { cartonUnifiedDeliveriesApi } from '@/api/cartonUnifiedDeliveries'
import { cartonDimensionParts } from '@/lib/cartonDimensions'
import { createRandomUuid } from '@/lib/randomUuid'
import { cartonPositionsApi, type CartonLocation, type LocationAllocation } from '@/api/cartonPositions'
import { computed, nextTick, reactive, ref, shallowRef, type Ref } from 'vue'
import { type DateRange } from 'reka-ui'
import {
  cartonProcurementApi,
  type CartonCustomerResponse,
  type CartonImportBatchResponse,
  type CartonImportPreviewRow,
  type CartonOrderResponse,
  type CartonReceiptResponse,
} from '@/api/cartonProcurement'
import { type ProductionFactoryContextId } from '@/data/enterpriseMock'
import { receiptSeed, type ReceiptLineSeed } from '@/features/carton-procurement/demoData'
import { getApiErrorMessage } from '@/lib/http'

export interface ReceiptReviewLine extends Omit<ReceiptLineSeed, 'unitPrice'> {
  unitPrice: number | ''
  manualSourceKey?: string
  unorderedReceipt?: boolean
  dimensionUnit?: string
  zeroPriceKind?: 'FREE' | 'PENDING'
  materialCorrectionId?: string
  selectedForReceipt?: boolean
  deliveryUnitPrice?: number
  orderUnitPrice?: number
  replenishmentIssueId?: string
  replacementResponsibility?: string
  replacementDocumentNo?: string
  allocations?: LocationAllocation[]
  sourceType: 'FORMAL_ORDER' | 'AD_HOC'
  orderLineId: string
  customerCode: string
  contractNo: string
  itemNo: string
  packagingType: string
  paperQuality: string
  unit: string
  currency: string
  location: string
  sourceLabel: string
  remainingQuantity: number
}

interface CartonReceiptFormOptions {
  factory: () => ProductionFactoryContextId
  viewer: () => string
  receiptPage: Ref<'PENDING' | 'SUPPLIER' | 'HISTORY'>
  activeCustomers: () => CartonCustomerResponse[]
  orders: () => CartonOrderResponse[]
  stockLocations: () => CartonLocation[]
  businessIdentity: (value: string | undefined) => string
  businessToday: () => string
  search: Ref<string>
  actionMessage: Ref<string>
  notifyPosted: (message: string) => void
  refreshAfterSavedAction: (message: string, factory: ProductionFactoryContextId) => Promise<{ success: boolean; error: string } | undefined>
  reportActionFailure: (message: string, tone?: 'warning' | 'error') => void
}

export function useCartonReceiptForm(options: CartonReceiptFormOptions) {
  const receiptFeedbackMessage = ref('')
  const receiptFeedbackTone = ref<'error' | 'warning'>('error')
  const manualDeliveryNoteInput = ref<HTMLInputElement | null>(null)
  const manualDeliveryDateInput = ref<HTMLInputElement | null>(null)
  const manualAcceptanceDateInput = ref<HTMLInputElement | null>(null)
  const receiptEntryMode = ref<'IMPORT' | 'MANUAL' | 'UNORDERED'>('MANUAL')

  const receiptOrderSort = ref<'DUE_ASC' | 'DUE_DESC' | 'DEFAULT'>('DUE_ASC')
  const showReceiptDialog = ref(false)
  const receiptDialogTrigger = ref<HTMLButtonElement | null>(null)
  const manualReceiptOrderNos = ref<string[]>([])
  const expandedReceiptSources = ref<string[]>([])
  const manualReceiptDialogSources = ref<string[]>([])
  let pendingWarehouseSubmission: { fingerprint: string; requestId: string } | null = null
  const receiptContractKey = ref('')
  const receiptBusinessKind = ref('ALL')
  const receiptDueCalendarValue = shallowRef<DateRange>({ start: undefined, end: undefined })
  const receiptPlannedDueFrom = computed(() => receiptDueCalendarValue.value.start?.toString() ?? '')
  const receiptPlannedDueTo = computed(() => receiptDueCalendarValue.value.end?.toString() ?? '')
  const receiptFileInput = ref<HTMLInputElement | null>(null)
  const selectedReceiptFileName = ref('')

  const importingReceipt = ref(false)
  const deletingReceiptImport = ref(false)
  const savingReceipt = ref(false)
  const confirmingReceipt = ref(false)
  const receiptBatchId = ref('')
  const receiptImportBatch = ref<CartonImportBatchResponse | null>(null)
  const receiptImportRows = ref<CartonImportPreviewRow[]>([])
  const receiptDeliveryNoteNo = ref('DN26061301')
  const receiptDeliveryDate = ref(options.businessToday())
  const receiptAcceptanceDate = ref(options.businessToday())
  const currentReceipt = ref<CartonReceiptResponse | null>(null)
  const legacyReceiptCorrection = ref<{ receiptId: string; supplierId: string } | null>(null)
  const receiptRecords = ref<CartonReceiptResponse[]>([])

  const receiptCorrectionNote = ref('')

  const receiptLines = reactive<ReceiptReviewLine[]>(receiptSeed.map((line) => ({
    ...line,
    sourceType: 'FORMAL_ORDER',
    orderLineId: '',
    customerCode: '',
    contractNo: '',
    itemNo: '',
    packagingType: '',
    paperQuality: '',
    unit: '个',
    currency: 'CNY',
    location: '',
    sourceLabel: '只读演示',
    remainingQuantity: 0,
  })))

  const selectedReceiptLines = computed(() => receiptLines.filter(row => row.selectedForReceipt !== false))
  const hasManualPaperSelection = computed(() => receiptLines.some(row => row.selectedForReceipt !== undefined))
  const manualReceiptDialogSelection = computed(() => hasManualPaperSelection.value && !currentReceipt.value)
  const receiptDialogRows = computed(() => manualReceiptDialogSelection.value
    ? receiptEntryMode.value === 'MANUAL'
      ? receiptLines.filter(row => manualReceiptDialogSources.value.includes(row.manualSourceKey || ''))
      : receiptLines
    : visibleReceiptLines.value)
  const receiptLocations = ref<CartonLocation[]>([])
  const receiptLocationsLoading = ref(false)
  const receiptLocationsError = ref('')
  let receiptLocationGeneration = 0
  const availableReceiptLocations = computed(() => receiptLocations.value.filter(row => row.factory_id === options.factory() && row.status !== 'INACTIVE'))
  const receiptDialogLocations = computed(() => {
    if (!currentReceipt.value) return receiptLocations.value
    const rows = new Map(options.stockLocations().filter(row => row.factory_id === options.factory()).map(row => [row.id, row]))
    for (const row of receiptLocations.value) rows.set(row.id, row)
    return [...rows.values()]
  })
  async function loadReceiptLocations() {
    if (!showReceiptDialog.value || currentReceipt.value || receiptLocationsLoading.value) return
    const factory = options.factory(), viewer = options.viewer(), generation = ++receiptLocationGeneration
    const current = () => generation === receiptLocationGeneration && factory === options.factory()
      && viewer === options.viewer() && showReceiptDialog.value && !currentReceipt.value
    receiptLocationsLoading.value = true; receiptLocationsError.value = ''
    try {
      const rows = await cartonPositionsApi.locations(factory)
      if (current()) receiptLocations.value = rows.filter(row => row.factory_id === factory)
    } catch (cause) {
      if (current()) receiptLocationsError.value = getApiErrorMessage(cause)
    } finally { if (current()) receiptLocationsLoading.value = false }
  }

  const visibleReceiptLines = computed(() => {
    if (showReceiptDialog.value) return selectedReceiptLines.value
    const term = options.search.value.trim().toLowerCase()
    if (!term) return selectedReceiptLines.value
    return selectedReceiptLines.value.filter((row) => [
      receiptDeliveryNoteNo.value,
      row.orderNo,
      row.description,
      row.specification,
    ].join(' ').toLowerCase().includes(term))
  })

  const manualReceiptOrders = computed(() => options.orders().filter((order) =>
    ['PENDING_SUPPLIER', 'PARTIALLY_RECEIVED'].includes(order.status)
    && order.lines.some((line) => Number(line.remaining_quantity) > 0),
  ))
  const fullyReservedReceiptOrders = computed(() => new Set(manualReceiptOrders.value.filter(order =>
    order.lines.every(line => Number(line.remaining_quantity) <= Number(line.pending_received_quantity ?? 0)),
  ).map(order => order.order_no)))

  const receiptUnsubmittedOrderNos = computed(() => {
    const lineIds = new Set(selectedReceiptLines.value
      .filter((line) => line.sourceType === 'FORMAL_ORDER')
      .map((line) => line.orderLineId)
      .filter(Boolean))
    return options.orders()
      .filter((order) => order.status === 'CONFIRMED' && order.lines.some((line) => lineIds.has(line.id)))
      .map((order) => order.order_no)
  })
  const adHocReceiptLineCount = computed(() => receiptLines.filter((line) => line.sourceType === 'AD_HOC').length)
  const hasAdHocReceiptLines = computed(() => adHocReceiptLineCount.value > 0)

  const manualReceiptSelection = computed(() => selectedManualReceiptOrders.value.map(row => ({ id: row.order_no, label: `${row.customer_name} · ${row.contract_no} · ${row.item_no}${row.customer_po ? ' · PO ' + row.customer_po : ''}` })))
  const usesWarehouseReceipt = computed(() => selectedReceiptLines.value.length > 0 && selectedReceiptLines.value.every(derivedManualReceipt))
  const selectedManualReceiptOrders = computed(() => manualReceiptOrders.value.filter((order) =>
    manualReceiptOrderNos.value.includes(order.order_no),
  ))

  function receiptLineEffectiveQuantity(row: ReceiptReviewLine) {
    const values = [receiptLineGrossQuantity(row), row.damagedQuantity, row.rejectedQuantity, row.unusableQuantity].map(Number)
    if (values.some(value => !Number.isFinite(value) || value < 0)) return Number.NaN
    const units = values.map(value => Math.round(value * 10000))
    const effective = units[0]! - units[1]! - units[2]! - units[3]!
    return effective < 0 ? Number.NaN : effective / 10000
  }
  function derivedManualReceipt(row: ReceiptReviewLine) {
    return receiptEntryMode.value === 'MANUAL' && row.id.startsWith('MANUAL-') && !legacyReceiptCorrection.value
  }
  function receiptLineGrossQuantity(row: ReceiptReviewLine) {
    return Number(derivedManualReceipt(row) ? row.deliveryQuantity : row.receivedQuantity)
  }
  function receiptEffectiveLabel(row: ReceiptReviewLine) {
    return receiptQuantityLabel(receiptLineEffectiveQuantity(row))
  }
  function receiptQuantityLabel(quantity: number) {
    return Number.isFinite(quantity) ? new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 4 }).format(quantity) : '数量待核对'
  }

  const manualReceiptWillCompleteOrder = computed(() =>
    receiptEntryMode.value === 'MANUAL'
    && manualReceiptSelection.value.length > 0
    && selectedManualReceiptOrders.value.every(order => order.lines.every(line => {
      const remaining = Number(line.remaining_quantity)
      const draft = selectedReceiptLines.value.find(row => row.orderLineId === line.id)
      return remaining <= 0 || Boolean(draft && receiptLineEffectiveQuantity(draft) >= remaining)
    }))
  )
  const receiptConfirmButtonLabel = computed(() => {
    if (currentReceipt.value?.status === 'REVERSED') return '已作废 / 冲销'
    if (currentReceipt.value?.status === 'POSTED') return '已确认入库'
    if (confirmingReceipt.value) return '正在入库…'
    if (hasAdHocReceiptLines.value) return '确认入库并计入月结'
    if (manualReceiptWillCompleteOrder.value) return '确认入库并完成订单'
    if (receiptEntryMode.value === 'MANUAL') return '确认入库（订单转部分收料）'
    return '人工确认并入库'
  })

  const importedDeliveryNumbers = computed(() => [...new Set(receiptImportRows.value.map(row => row.delivery_note_no).filter((value): value is string => Boolean(value)))])

  function applyReceiptImport(batch: CartonImportBatchResponse, requestedDeliveryNo?: string) {
    const preserveAcceptanceDate = receiptBatchId.value === batch.id && !currentReceipt.value
    const rows = batch.parse_summary.rows ?? []
    receiptEntryMode.value = 'IMPORT'
    receiptFeedbackMessage.value = ''
    options.receiptPage.value = 'SUPPLIER'
    manualReceiptOrderNos.value = []
    receiptImportBatch.value = batch
    receiptImportRows.value = rows
    const matched = rows.filter((row) => row.match_status === 'MATCHED' && row.order_line_id)
    const deliveryNumbers = [...new Set(rows.map((row) => row.delivery_note_no).filter(Boolean))] as string[]
    const selectedDeliveryNo = (requestedDeliveryNo && deliveryNumbers.includes(requestedDeliveryNo) ? requestedDeliveryNo : deliveryNumbers[0])
      ?? batch.parse_summary.document?.delivery_note_no
      ?? `IMPORT-${batch.id.slice(-8).toUpperCase()}`
    const selectedRows = matched.filter((row) => !row.delivery_note_no || row.delivery_note_no === selectedDeliveryNo)
    receiptLines.splice(0, receiptLines.length, ...selectedRows.map((row, index) => ({
      id: receiptImportLineId(batch.id, row, index),
      orderNo: `${row.order_no ?? ''} · ${row.contract_no ?? ''}-${row.item_no ?? ''}`,
      description: `${row.packaging_type ?? '待复核'} ${row.paper_quality ?? ''}`.trim(),
      specification: row.specification ?? '',
      deliveryQuantity: Number(row.delivered_quantity ?? 0),
      unitPrice: Number(row.template === 'dongkang-delivery'
        ? (Number(row.unit_price) > 0 && (row.order_currency ?? 'CNY').toUpperCase() === 'CNY' ? row.unit_price : (row.order_unit_price ?? 0))
        : (row.unit_price ?? 0)),
      deliveryUnitPrice: row.template === 'dongkang-delivery' ? Number(row.unit_price ?? 0) : undefined,
      orderUnitPrice: row.template === 'dongkang-delivery' ? Number(row.order_unit_price ?? 0) : undefined,
      receivedQuantity: 0,
      selectedForReceipt: false,
      damagedQuantity: 0,
      rejectedQuantity: 0,
      unusableQuantity: 0,
      sourceType: 'FORMAL_ORDER' as const,
      orderLineId: row.order_line_id ?? '',
      customerCode: row.customer_code ?? '',
      contractNo: row.contract_no ?? row.reference ?? '',
      itemNo: row.item_no ?? '',
      packagingType: row.packaging_type ?? '',
      paperQuality: row.paper_quality ?? '',
      unit: row.unit ?? '个',
      currency: row.order_currency ?? 'CNY',
      location: row.location ?? '',
      sourceLabel: `${row.source_sheet ?? 'OCR'} 第 ${row.source_row ?? index + 1} 行`,
      remainingQuantity: 0,
    })))
    if (!preserveAcceptanceDate) receiptAcceptanceDate.value = options.businessToday()
    receiptBatchId.value = batch.id
    receiptDeliveryNoteNo.value = selectedDeliveryNo
    receiptDeliveryDate.value = selectedRows.find((row) => row.delivery_date)?.delivery_date
      ?? batch.parse_summary.document?.delivery_date
      ?? options.businessToday()
    legacyReceiptCorrection.value = null; currentReceipt.value = null
    const extraDocuments = Math.max(0, deliveryNumbers.length - 1)
    options.actionMessage.value = `送货单识别完成：共 ${batch.parse_summary.row_count ?? rows.length} 行，已匹配 ${batch.parse_summary.matched_count ?? matched.length} 行，${batch.parse_summary.issue_count ?? 0} 行需要人工处理。${extraDocuments ? `本次还包含 ${extraDocuments} 张其他送货单，可切换单号逐张核实。` : ''}`
  }

  function selectImportedDeliveryNote(noteNo: string) {
    if (!receiptImportBatch.value || noteNo === receiptDeliveryNoteNo.value) return
    if (receiptLines.some(row => row.selectedForReceipt) && !window.confirm('切换送货单会清除当前未提交的验收勾选，确定继续吗？')) return
    applyReceiptImport(receiptImportBatch.value, noteNo)
    showReceiptDialog.value = false
  }

  function selectAllImportedArrival() {
    if (receiptEntryMode.value !== 'IMPORT' || currentReceipt.value || savingReceipt.value) return
    for (const row of receiptLines) {
      row.selectedForReceipt = Number(row.deliveryQuantity) > 0
      row.receivedQuantity = row.selectedForReceipt ? Number(row.deliveryQuantity) : 0
    }
  }

  function receiptImportLineId(batchId: string, row: CartonImportPreviewRow, index: number) {
    return `${batchId}-${row.source_sheet ?? 'ROW'}-${row.source_row ?? index + 1}`
  }

  function receiptImportRowAdded(row: CartonImportPreviewRow, index: number) {
    if (!receiptImportBatch.value) return false
    return receiptLines.some((line) => line.id === receiptImportLineId(receiptImportBatch.value!.id, row, index))
  }

  function addAdHocReceiptLine(row: CartonImportPreviewRow, index: number, unordered = false) {
    const batch = receiptImportBatch.value
    if (!batch || row.match_status !== 'MISSING_ORDER' || row.template === 'dongkang-delivery'
      || (row.delivery_note_no && row.delivery_note_no !== receiptDeliveryNoteNo.value)) return
    const id = receiptImportLineId(batch.id, row, index)
    if (receiptLines.some((line) => line.id === id)) return
    const matchedCustomer = options.activeCustomers().find((customer) =>
      (row.customer_code && customer.customer_code === row.customer_code)
      || (row.customer_name && options.businessIdentity(customer.customer_name) === options.businessIdentity(row.customer_name)),
    )
    receiptLines.push({
      id,
      orderNo: unordered ? '无落单入库' : '非正式 / 打板收料',
      unorderedReceipt: unordered,
      dimensionUnit: cartonDimensionParts(row.specification ?? '', row.dimension_unit).unit,
      description: `${row.packaging_type ?? ''} ${row.paper_quality ?? ''}`.trim(),
      specification: unordered ? cartonDimensionParts(row.specification ?? '', row.dimension_unit).specification : row.specification ?? '',
      deliveryQuantity: Number(row.delivered_quantity ?? row.quantity ?? 0),
      unitPrice: Number(row.unit_price ?? 0),
      receivedQuantity: Number(row.delivered_quantity ?? row.quantity ?? 0),
      damagedQuantity: 0,
      rejectedQuantity: 0,
      unusableQuantity: 0,
      sourceType: 'AD_HOC',
      orderLineId: '',
      customerCode: unordered ? '' : matchedCustomer?.customer_code ?? '',
      contractNo: row.contract_no ?? row.reference ?? '',
      itemNo: row.item_no ?? '',
      packagingType: row.packaging_type ?? '',
      paperQuality: row.paper_quality ?? '',
      unit: row.unit ?? '个',
      currency: 'CNY',
      location: row.location ?? '',
      sourceLabel: `${unordered ? '无落单入库' : '非正式收料'} · ${row.source_sheet ?? '文件'} 第 ${row.source_row ?? index + 1} 行`,
      remainingQuantity: 0,
    })
    legacyReceiptCorrection.value = null; currentReceipt.value = null
    receiptFeedbackMessage.value = ''
    showReceiptDialog.value = true
    options.actionMessage.value = unordered
      ? '已加入无落单入库；客户、合同、货号可空，请核对物料、数量、单价及仓位，确认后计入供应商月结。'
      : '已把未匹配明细加入非正式/打板收料；请补齐客户与物料信息，核对无误后点击“确认入库”即可入库并计入月结。'
  }

  function removeAdHocReceiptLine(lineId: string) {
    const index = receiptLines.findIndex((line) => line.id === lineId && line.sourceType === 'AD_HOC')
    if (index < 0 || currentReceipt.value) return
    receiptLines.splice(index, 1)
    receiptFeedbackMessage.value = ''
  }

  function receiptReplacementOptions(row: ReceiptReviewLine) {
    return options.orders().flatMap(order => order.lines).find(line => line.id === row.orderLineId)?.replenishment_options ?? []
  }
  function receiptReplacementNeedsReview(row: ReceiptReviewLine) {
    return options.orders().flatMap(order => order.lines).find(line => line.id === row.orderLineId)?.replenishment_review_required
  }
  function receiptReplacement(row: ReceiptReviewLine) {
    return receiptReplacementOptions(row).find(option => option.replenishment_issue_id === row.replenishmentIssueId)
  }
  function freeReplacement(row: ReceiptReviewLine) {
    return (receiptReplacement(row)?.responsibility ?? row.replacementResponsibility) === 'SUPPLIER'
  }
  function hasExplicitZeroReceiptPrice(row: ReceiptReviewLine) {
    return row.unitPrice !== '' && Number(row.unitPrice) === 0
  }
  function clearReceiptZeroPriceChoice(row: ReceiptReviewLine, event: Event) {
    if ((event.target as HTMLInputElement).valueAsNumber !== 0) row.zeroPriceKind = undefined
  }
  function changeReceiptReplacement(row: ReceiptReviewLine) {
    const option = receiptReplacement(row)
    row.replacementResponsibility = option?.responsibility
    row.replacementDocumentNo = option?.document_no
    const original = options.orders().flatMap(order => order.lines).find(line => line.id === row.orderLineId)
    const ordinary = Math.max(0, Number(original?.remaining_quantity ?? row.remainingQuantity) - Number(original?.pending_received_quantity ?? 0)
      - receiptReplacementOptions(row).reduce((sum, item) => sum + Number(item.remaining_quantity), 0))
    row.remainingQuantity = option ? Number(option.remaining_quantity) : ordinary
    row.deliveryQuantity = Math.min(row.deliveryQuantity, row.remainingQuantity)
    row.receivedQuantity = Math.min(row.receivedQuantity, row.deliveryQuantity)
    row.damagedQuantity = 0; row.rejectedQuantity = 0; row.unusableQuantity = 0; row.allocations = []
    row.unitPrice = freeReplacement(row) ? 0 : derivedManualReceipt(row) ? '' : Number(original?.unit_price ?? 0)
    if (derivedManualReceipt(row)) row.zeroPriceKind = undefined
  }

  function setReceiptFeedback(message: string, tone: 'error' | 'warning' = 'error') {
    receiptFeedbackMessage.value = message
    receiptFeedbackTone.value = tone
    options.reportActionFailure(message, tone)
  }

  async function finishPostedReceipt(message: string, factoryId: ProductionFactoryContextId) {
    const viewerKey = options.viewer()
    receiptFeedbackMessage.value = ''
    options.actionMessage.value = message
    options.notifyPosted(message)
    const closeManualEntry = receiptEntryMode.value === 'MANUAL'
    if (closeManualEntry) showReceiptDialog.value = false
    let refreshError: string | undefined
    try {
      const refresh = await options.refreshAfterSavedAction(message, factoryId)
      if (refresh && !refresh.success) refreshError = refresh.error
    } catch (error) {
      if (factoryId !== options.factory() || viewerKey !== options.viewer()) return
      refreshError = getApiErrorMessage(error)
      options.reportActionFailure(`${message} 台账刷新失败：${refreshError}。请刷新页面查看，勿重复入库。`, 'warning')
    }
    if (!closeManualEntry && refreshError && factoryId === options.factory() && viewerKey === options.viewer()) {
      setReceiptFeedback(`${message} 台账刷新失败：${refreshError}。请刷新页面查看，勿重复入库。`, 'warning')
    }
  }

  function focusReceiptField(field: HTMLInputElement | null) {
    void nextTick(() => {
      field?.focus()
      field?.scrollIntoView?.({ behavior: 'smooth', block: 'center' })
    })
  }

  async function saveWarehouseReceipt(payload: Parameters<typeof cartonProcurementApi.createReceipt>[0]) {
    const body = {
      factory_id: payload.factory_id, delivery_note_no: payload.delivery_note_no, delivery_date: payload.delivery_date,
      acceptance_date: payload.acceptance_date, split_confirmation: payload.split_confirmation,
      order_revisions: Object.fromEntries(selectedManualReceiptOrders.value.map(order => [order.order_no, order.revision])),
      formal_lines: payload.lines,
    }
    const fingerprint = JSON.stringify(body)
    if (pendingWarehouseSubmission?.fingerprint !== fingerprint) pendingWarehouseSubmission = { fingerprint, requestId: createRandomUuid() }
    const result = await cartonUnifiedDeliveriesApi.warehouseReceive({ ...body, request_id: pendingWarehouseSubmission.requestId })
    if (!result.receipts.length) throw new Error('入库结果未能确认，请先核对收料历史')
    return result.receipts[0]!
  }

  async function saveReceiptFeedback() {
    const factoryId = options.factory()
    const viewerKey = options.viewer()
    if (savingReceipt.value || currentReceipt.value) return
    receiptFeedbackMessage.value = ''
    if (receiptLocationsLoading.value || receiptLocationsError.value) {
      setReceiptFeedback(receiptLocationsLoading.value ? '入库未完成：正在读取仓位，请稍后再确认。' : '入库未完成：仓位资料读取失败，请先刷新仓位后再确认。')
      return
    }
    const candidateLines = selectedReceiptLines.value
    if (!candidateLines.length) {
      setReceiptFeedback(receiptEntryMode.value === 'MANUAL'
        ? '请先勾选本次到货的纸品，并填写本次实际收到数量。'
        : '当前没有已复核的送货明细；导入文件后须先完成字段匹配，才能提交正式收料反馈。')
      return
    }
    if (receiptEntryMode.value === 'IMPORT' && !receiptBatchId.value) {
      setReceiptFeedback('入库未完成：请先导入送货单并完成订单纸品匹配。')
      return
    }
    if (candidateLines.some((row) => row.sourceType === 'FORMAL_ORDER' && !row.orderLineId)) {
      setReceiptFeedback('入库未完成：正式订单收料必须先完成订单纸品匹配。')
      return
    }
    const incompleteAdHocLine = candidateLines.find((row) => row.sourceType === 'AD_HOC' && [
      ...(row.unorderedReceipt ? [row.dimensionUnit ?? ''] : [row.customerCode, row.itemNo]),
      row.packagingType,
      row.paperQuality,
      row.specification,
      row.unit,
    ].some((value) => !value.trim()))
    if (incompleteAdHocLine) {
      setReceiptFeedback(incompleteAdHocLine.unorderedReceipt ? '入库未完成：无落单入库必须补齐纸品类型、纸质、规格、尺寸单位和计数单位。' : '入库未完成：非正式/打板收料必须补齐客户、货号、纸品类型、纸质、规格和单位。')
      return
    }
    if (candidateLines.some(row => row.sourceType === 'FORMAL_ORDER' && (Number(row.deliveryQuantity) > 0 || Number(row.receivedQuantity) > 0) && (!row.paperQuality.trim() || !row.specification.trim()))) {
      setReceiptFeedback('入库未完成：请补齐本次收料纸品的纸质和规格。')
      return
    }
    if (receiptUnsubmittedOrderNos.value.length) {
      setReceiptFeedback(`入库未完成：订单 ${receiptUnsubmittedOrderNos.value.join('、')} 尚未发送给供应商，必须先发送给供应商后才能登记收料。`)
      return
    }
    if (!receiptDeliveryNoteNo.value.trim()) {
      setReceiptFeedback('入库未完成：请先填写送货单号（送货单当前显示“待识别”）。')
      focusReceiptField(manualDeliveryNoteInput.value)
      return
    }
    if (!receiptDeliveryDate.value) {
      setReceiptFeedback('入库未完成：请先填写送货日期。')
      focusReceiptField(manualDeliveryDateInput.value)
      return
    }
    if (!receiptAcceptanceDate.value) {
      setReceiptFeedback('入库未完成：请填写实际验收日期，用于供应商对账月份。')
      focusReceiptField(manualAcceptanceDateInput.value)
      return
    }
    if (candidateLines.some(row => [row.deliveryQuantity, receiptLineGrossQuantity(row), row.damagedQuantity, row.rejectedQuantity, row.unusableQuantity].some(value => !Number.isFinite(Number(value)) || Number(value) < 0))) {
      setReceiptFeedback('入库未完成：收料数量必须是大于或等于 0 的有效数字。')
      return
    }
    if (candidateLines.some(row => !Number.isFinite(receiptLineEffectiveQuantity(row)))) {
      setReceiptFeedback(receiptEntryMode.value === 'MANUAL'
        ? '入库未完成：破损、拒收和其他不可用数量之和不能大于本次送货数量。'
        : '入库未完成：破损、拒收和其他不可用数量之和不能大于实收数量。')
      return
    }
    if (candidateLines.some((row) => receiptLineGrossQuantity(row) > Number(row.deliveryQuantity))) {
      setReceiptFeedback('入库未完成：实收数量不能大于送货数量。')
      return
    }
    if (receiptEntryMode.value === 'MANUAL' && candidateLines.some((row) => (row.sourceType === 'FORMAL_ORDER' || derivedManualReceipt(row))
      && (receiptLineEffectiveQuantity(row) > row.remainingQuantity || derivedManualReceipt(row) && receiptLineGrossQuantity(row) > row.remainingQuantity))) {
      setReceiptFeedback('入库未完成：人工录入的送货数量或实收入库量不能大于该订单明细当前待收数量。')
      return
    }
    if (receiptEntryMode.value === 'MANUAL' && candidateLines.some(row => row.selectedForReceipt === true && receiptLineGrossQuantity(row) <= 0)) {
      setReceiptFeedback('入库未完成：请为每条勾选纸品填写大于 0 的本次实际收到数量；未到货纸品请取消勾选。')
      return
    }
    const linesToSubmit = candidateLines.filter((row) => Number(row.deliveryQuantity) > 0 || receiptLineGrossQuantity(row) > 0)
    if (linesToSubmit.some(receiptReplacementNeedsReview)) {
      setReceiptFeedback('历史补单收料尚未关联，请核对原收料后通过冲销重录关联补单，再继续入库。')
      return
    }
    if (!linesToSubmit.length) {
      setReceiptFeedback('入库未完成：请至少填写一条大于 0 的送货或实收数量。')
      return
    }
    const missingPrice = linesToSubmit.find(row => derivedManualReceipt(row) && !freeReplacement(row) && row.unitPrice === '')
    if (missingPrice) {
      setReceiptFeedback(`入库未完成：${missingPrice.orderNo} · ${missingPrice.description} 请填写单价。价格未定时，填 0 并选择「暂未定价」。`)
      return
    }
    const invalidPriceLine = linesToSubmit.find((row) => {
      if (freeReplacement(row)) return false
      const price = String(row.unitPrice ?? '').trim()
      return (row.unorderedReceipt && Number(price) <= 0) || !/^\d{1,12}(\.\d{1,6})?$/.test(price)
    })
    if (invalidPriceLine) {
      setReceiptFeedback('入库未完成：无落单入库单价须大于 0；其他收料单价须为大于或等于 0 的数字，最多 12 位整数和 6 位小数。零价请选择免费赠送或暂未定价。')
      return
    }
    const missingZeroChoice = linesToSubmit.find(row => derivedManualReceipt(row) && !freeReplacement(row) && hasExplicitZeroReceiptPrice(row) && !row.zeroPriceKind)
    if (missingZeroChoice) {
      setReceiptFeedback(`入库未完成：${missingZeroChoice.orderNo} · ${missingZeroChoice.description} 单价为 0，请选择「暂未定价」或「建议免费」。`)
      return
    }
    savingReceipt.value = true
    const willCompleteOrder = manualReceiptWillCompleteOrder.value
    const includesAdHoc = hasAdHocReceiptLines.value
    const targetOrderNos = manualReceiptOrderNos.value.join('、')
    let receiptStep = '核对入库仓位'
    try {
      for (const row of candidateLines) {
        const effective = receiptLineEffectiveQuantity(row)
        if (effective > 0 && (!row.allocations?.length || row.allocations.some(part => !part.location_id || !Number.isFinite(Number(part.quantity)) || Number(part.quantity) <= 0) || Math.abs(row.allocations.reduce((sum, part) => sum + Number(part.quantity), 0) - effective) > 0.00001)) {
          throw new Error(`${row.contractNo} ${row.itemNo}：请选择入库仓位，分仓合计须等于有效入库数量。`)
        }
      }
      receiptStep = '提交收料并过账'
      const receiptPayload: Parameters<typeof cartonProcurementApi.createReceipt>[0] = {
        ...(legacyReceiptCorrection.value ? { legacy_correction_receipt_id: legacyReceiptCorrection.value.receiptId, supplier_id: legacyReceiptCorrection.value.supplierId } : {}),
        post_immediately: true,
        split_confirmation: splitReceiptConfirmation.value,
        factory_id: factoryId,
        delivery_note_no: receiptDeliveryNoteNo.value.trim(),
        delivery_date: receiptDeliveryDate.value,
        acceptance_date: receiptAcceptanceDate.value,
        import_batch_id: receiptEntryMode.value === 'IMPORT' ? receiptBatchId.value : null,
        note: receiptCorrectionNote.value || (receiptEntryMode.value === 'UNORDERED' ? '供应商送货，无落单入库' : receiptEntryMode.value === 'MANUAL'
          ? `人工批量录入订单收料：${manualReceiptOrderNos.value.join('、')}`
          : `来源文件：${selectedReceiptFileName.value}；已逐行人工复核；非正式/打板明细 ${adHocReceiptLineCount.value} 行`),
        lines: linesToSubmit.map((row) => ({
          source_type: row.sourceType,
          unordered_receipt: row.unorderedReceipt || false,
          ...(row.unorderedReceipt ? { dimension_unit: row.dimensionUnit as 'cm' | 'in' } : {}),
          replenishment_issue_id: row.replenishmentIssueId || undefined,
          material_correction_id: row.materialCorrectionId,
          order_line_id: row.orderLineId || null,
          customer_code: row.customerCode,
          contract_no: row.contractNo,
          item_no: row.itemNo,
          packaging_type: row.packagingType,
          paper_quality: row.paperQuality,
          specification: row.specification,
          unit: row.unit,
          currency: row.currency,
          delivered_quantity: Number(row.deliveryQuantity),
          received_quantity: receiptLineGrossQuantity(row),
          damaged_quantity: Number(row.damagedQuantity),
          rejected_quantity: Number(row.rejectedQuantity),
          unusable_quantity: Number(row.unusableQuantity),
          unit_price: freeReplacement(row) || row.unitPrice === '' ? undefined : Number(row.unitPrice),
          zero_price_kind: !freeReplacement(row) && hasExplicitZeroReceiptPrice(row) ? row.zeroPriceKind || 'PENDING' : undefined,
          location: row.location,
          location_allocations: receiptLineEffectiveQuantity(row) > 0 ? row.allocations : [],
          feedback_note: row.unorderedReceipt ? '供应商送货，无落单入库，人工复核' : row.sourceType === 'AD_HOC'
            ? '送货单未匹配正式订单，作为非正式/打板收料人工复核'
            : receiptEntryMode.value === 'MANUAL' ? '仓管人工录入收料' : '导入识别后人工复核',
        })),
      }
      const savedReceipt = usesWarehouseReceipt.value ? await saveWarehouseReceipt(receiptPayload) : await cartonProcurementApi.createReceipt(receiptPayload)
      if (factoryId !== options.factory() || viewerKey !== options.viewer()) return
      legacyReceiptCorrection.value = null
      currentReceipt.value = savedReceipt
      receiptAcceptanceDate.value = currentReceipt.value.acceptance_date ?? ''
      if (currentReceipt.value.status !== 'POSTED') {
        setReceiptFeedback(currentReceipt.value.status === 'REVERSED'
          ? '原入库单已被冲销，本次重试没有再次入库，请到收料历史查看原记录。'
          : '此单尚未入库，请继续确认原单；不要另建一张重复收料单。')
        return
      }
      const message = includesAdHoc
        ? `入库成功：送货单 ${receiptDeliveryNoteNo.value} 已生成独立入库流水，并纳入对应月份月结。`
        : willCompleteOrder
        ? `入库成功：订单 ${targetOrderNos} 的全部明细已收齐并自动完成。`
        : `入库成功：送货单 ${receiptDeliveryNoteNo.value} 已生成库存流水，未收齐订单保持“部分收料”。`
      await finishPostedReceipt(message, factoryId)
    } catch (error) {
      if (factoryId !== options.factory() || viewerKey !== options.viewer()) return
      setReceiptFeedback(`入库未完成（${receiptStep}）：${getApiErrorMessage(error)}${receiptStep === '提交收料并过账' ? '。如请求超时，请先核对收料历史再重试。' : ''}`)
    } finally {
      if (factoryId === options.factory() && viewerKey === options.viewer()) savingReceipt.value = false
    }
  }

  async function confirmCurrentReceipt() {
    if (!currentReceipt.value || confirmingReceipt.value || currentReceipt.value.status !== 'PENDING_CONFIRMATION') return
    confirmingReceipt.value = true
    const factoryId = options.factory()
    const viewerKey = options.viewer()
    try {
      const willCompleteOrder = manualReceiptWillCompleteOrder.value
      const includesAdHoc = hasAdHocReceiptLines.value
      const targetOrderNos = manualReceiptOrderNos.value.join('、')
      const savedReceipt = await cartonProcurementApi.confirmReceipt(
        factoryId,
        currentReceipt.value.id,
        currentReceipt.value.revision,
        splitReceiptConfirmation.value,
      )
      if (factoryId !== options.factory() || viewerKey !== options.viewer()) return
      currentReceipt.value = savedReceipt
      receiptAcceptanceDate.value = currentReceipt.value.acceptance_date ?? ''
      if (savedReceipt.status !== 'POSTED') {
        setReceiptFeedback('此单尚未确认入库，请核对收料历史。')
        return
      }
      const confirmedReceiptNo = currentReceipt.value.receipt_no
      const message = includesAdHoc
        ? `收料单 ${confirmedReceiptNo} 已人工确认；非正式/打板明细已生成独立入库流水，并纳入对应月份月结。`
        : willCompleteOrder
        ? `收料单 ${confirmedReceiptNo} 已确认入库，订单 ${targetOrderNos} 的全部明细已收齐并自动完成。`
        : `收料单 ${confirmedReceiptNo} 已确认入库；后端已生成库存流水，未收齐订单保持“部分收料”。`
      await finishPostedReceipt(message, factoryId)
    } catch (error) {
      if (factoryId !== options.factory() || viewerKey !== options.viewer()) return
      setReceiptFeedback(`确认入库未完成（提交确认并过账）：${getApiErrorMessage(error)}。如请求超时，请先核对收料历史再重试。`)
    } finally {
      confirmingReceipt.value = false
    }
  }

  const splitReceiptConfirmation = ref('')

  function invalidateReceiptLocations() { receiptLocationGeneration++ }
  function resetWarehouseSubmission() { pendingWarehouseSubmission = null }

  return {
    receiptFeedbackMessage, receiptFeedbackTone, manualDeliveryNoteInput, manualDeliveryDateInput,
    manualAcceptanceDateInput, receiptEntryMode, receiptOrderSort, showReceiptDialog,
    receiptDialogTrigger, manualReceiptOrderNos, expandedReceiptSources,
    manualReceiptDialogSources, receiptContractKey, receiptBusinessKind,
    receiptDueCalendarValue, receiptPlannedDueFrom, receiptPlannedDueTo, receiptFileInput,
    selectedReceiptFileName, importingReceipt, deletingReceiptImport, savingReceipt,
    confirmingReceipt, receiptBatchId, receiptImportBatch, receiptImportRows, receiptDeliveryNoteNo,
    receiptDeliveryDate, receiptAcceptanceDate, currentReceipt, legacyReceiptCorrection,
    receiptRecords, receiptCorrectionNote, receiptLines, selectedReceiptLines,
    manualReceiptDialogSelection, receiptDialogRows, receiptLocations, receiptLocationsLoading,
    receiptLocationsError, availableReceiptLocations, receiptDialogLocations, loadReceiptLocations,
    visibleReceiptLines, manualReceiptOrders, fullyReservedReceiptOrders,
    manualReceiptSelection, usesWarehouseReceipt,
    selectedManualReceiptOrders, receiptLineEffectiveQuantity, derivedManualReceipt,
    receiptLineGrossQuantity, receiptEffectiveLabel, receiptQuantityLabel,
    manualReceiptWillCompleteOrder, receiptConfirmButtonLabel, applyReceiptImport,
    selectAllImportedArrival, removeAdHocReceiptLine, receiptReplacementOptions,
    receiptReplacementNeedsReview, freeReplacement, hasExplicitZeroReceiptPrice,
    clearReceiptZeroPriceChoice, changeReceiptReplacement, saveReceiptFeedback, confirmCurrentReceipt,
    splitReceiptConfirmation, invalidateReceiptLocations, resetWarehouseSubmission,
  }
}
