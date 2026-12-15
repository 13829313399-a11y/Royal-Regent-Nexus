import { sourceDeliveryRoute } from '@/features/carton-procurement/sourceLinks'
import { cartonDimensionParts, formatCartonSpecification, UNORDERED_CUSTOMER_CODE } from '@/lib/cartonDimensions'
import { cartonPositionsApi, type CartonLocation } from '@/api/cartonPositions'
import { computed, onBeforeUnmount, ref, shallowRef, watch, type Ref } from 'vue'
import { useRouter } from 'vue-router'
import { type DateRange } from 'reka-ui'
import { cartonProcurementApi, type CartonOrderResponse, type CartonReceiptResponse } from '@/api/cartonProcurement'
import { type ProductionFactoryContextId } from '@/data/enterpriseMock'
import { useAuthStore } from '@/stores/auth'
import { getApiErrorMessage } from '@/lib/http'
import type { useCartonReceiptForm } from './useCartonReceiptForm'

interface CartonReceiptHistoryOptions {
  form: ReturnType<typeof useCartonReceiptForm>
  factory: () => ProductionFactoryContextId
  viewer: () => string
  scope: 'OWN' | 'ALL'
  canRead: () => boolean
  canCorrect: () => boolean
  canOperate: (receipt: CartonReceiptResponse) => boolean
  activeTab: () => string
  closingView: () => string
  openReturns: () => unknown
  returnSource: Ref<{ id: string; refundId?: string } | null>
  monthlySearch: Ref<string>
  page: Ref<'PENDING' | 'SUPPLIER' | 'HISTORY'>
  customer: Ref<string>
  search: Ref<string>
  orders: () => CartonOrderResponse[]
  updateReceiptReferences: (orders: CartonOrderResponse[], locations: CartonLocation[]) => void
  customerPoForLine: (id: string) => string
  dimensionUnitForLine: (id: string) => CartonOrderResponse['lines'][number]['dimension_unit'] | undefined
  matchesCustomer: (name: string) => boolean
  includesSearch: (values: Array<string | number>) => boolean
  refreshSupplier: () => Promise<void> | undefined
  refreshAfterSavedAction: (message: string, factory: ProductionFactoryContextId) => Promise<unknown>
  reportActionFailure: (message: string, tone?: 'error' | 'warning') => void
}

export function useCartonReceiptHistory(options: CartonReceiptHistoryOptions) {
  const router = useRouter()
  const authStore = useAuthStore()
  const {
    receiptFeedbackMessage, receiptEntryMode, showReceiptDialog, manualReceiptOrderNos, receiptBatchId,
    receiptDeliveryNoteNo, receiptDeliveryDate, receiptAcceptanceDate, currentReceipt,
    legacyReceiptCorrection, receiptRecords, receiptCorrectionNote, receiptLines,
  } = options.form

  const receiptHistoryStatus = ref('ALL')
  const receiptHistoryDateField = ref('ACCEPTANCE'), receiptHistorySort = ref('DESC')

  const openingSupplierReversal = ref(false)
  let supplierReversalGeneration = 0
  function disposeSupplierReceiptReversalOnUnmount() {
    onBeforeUnmount(() => { supplierReversalGeneration++ })
  }
  async function openSupplierReceiptReversal(receiptId: string) {
    if (!options.canCorrect()) { options.reportActionFailure('需要当前厂区的收料及库存操作权限。'); return }
    if (openingSupplierReversal.value) return
    const factory = options.factory(), token = ++supplierReversalGeneration
    const current = () => token === supplierReversalGeneration && factory === options.factory() && options.canCorrect()
    openingSupplierReversal.value = true
    try {
      const receipt = await cartonProcurementApi.receiptDetail(factory, receiptId, options.scope)
      if (!current()) return
      if (!receipt) { options.reportActionFailure('收料单状态已变化，请刷新供应商收货记录。'); await options.refreshSupplier(); return }
      openReceiptCorrection(receipt)
    } catch (cause) { if (current()) options.reportActionFailure(getApiErrorMessage(cause)) }
    finally { if (token === supplierReversalGeneration) openingSupplierReversal.value = false }
  }
  const receiptHistoryDateRange = shallowRef<DateRange>({ start: undefined, end: undefined })
  const receiptDetailTarget = ref<CartonReceiptResponse | null>(null)
  const receiptDetailPinned = ref(false)
  const receiptCorrectionTarget = ref<CartonReceiptResponse | null>(null)
  const receiptCorrectionReason = ref('')
  const receiptCorrectionError = ref('')
  const receiptCorrectionBusy = ref(false)

  const receiptHistoryRows = computed(() => {
    return receiptRecords.value.flatMap((receipt) => receipt.lines.map((line) => ({
      id: `${receipt.id}-${line.id}`,
      receiptId: receipt.id,
      receipt,
      receiptNo: receipt.receipt_no,
      deliveryNoteNo: receipt.delivery_note_no,
      deliveryDate: receipt.delivery_date,
      acceptanceDate: receipt.acceptance_date,
      status: receipt.status,
      sourceType: line.source_type,
      customer: line.customer_name,
      contractNo: line.contract_no,
      customerPo: options.customerPoForLine(line.order_line_id || ''),
      itemNo: line.item_no,
      packagingType: line.packaging_type,
      paperQuality: line.paper_quality,
      paper: `${line.packaging_type} ${line.paper_quality}`.trim(),
      specification: formatCartonSpecification(line.specification, options.dimensionUnitForLine(line.order_line_id || '')),
      effectiveQuantity: Number(line.effective_quantity),
      unit: line.unit,
      location: line.location_allocations?.length ? line.location_allocations.map(a => `${a.label || a.location_id}：${Number(a.quantity)} ${line.unit}`).join('；') : line.location,
      operator: receipt.confirmed_by_name || receipt.created_by_name,
      confirmedAt: receipt.confirmed_at || receipt.created_at,
    }))).filter((row) =>
      options.matchesCustomer(row.customer)
      && (receiptHistoryStatus.value === 'ALL' || row.status === receiptHistoryStatus.value)
      && (!receiptHistoryDateRange.value.start || !!(receiptHistoryDateField.value === 'ACCEPTANCE' ? row.acceptanceDate : row.deliveryDate) && (receiptHistoryDateField.value === 'ACCEPTANCE' ? row.acceptanceDate! : row.deliveryDate) >= receiptHistoryDateRange.value.start.toString())
      && (!receiptHistoryDateRange.value.end || !!(receiptHistoryDateField.value === 'ACCEPTANCE' ? row.acceptanceDate : row.deliveryDate) && (receiptHistoryDateField.value === 'ACCEPTANCE' ? row.acceptanceDate! : row.deliveryDate) <= receiptHistoryDateRange.value.end.toString())
      && options.includesSearch([
        row.receiptNo,
        row.deliveryNoteNo,
        row.customer,
        row.contractNo,
        row.customerPo,
        row.itemNo,
        row.paper,
        row.specification,
      ]),
    ).sort((a, b) => {
      const left = (receiptHistoryDateField.value === 'ACCEPTANCE' ? a.acceptanceDate : a.deliveryDate) || '', right = (receiptHistoryDateField.value === 'ACCEPTANCE' ? b.acceptanceDate : b.deliveryDate) || ''
      return Number(!left) - Number(!right) || (receiptHistorySort.value === 'ASC' ? left.localeCompare(right) : right.localeCompare(left)) || b.confirmedAt.localeCompare(a.confirmedAt) || a.id.localeCompare(b.id)
    })
  })

  function clearReceiptHistoryFilters() {
    receiptHistoryStatus.value = 'ALL'
    receiptHistoryDateRange.value = { start: undefined, end: undefined }
    options.customer.value = '全部客户'
    options.search.value = ''
  }

  function showReceiptDetails(receipt: CartonReceiptResponse, pinned = false) {
    if (receiptDetailPinned.value && !pinned) return
    receiptDetailTarget.value = receipt
    receiptDetailPinned.value = pinned
  }
  let monthlyReceiptGeneration = 0
  function disposeMonthlyReceiptOnUnmount() {
    onBeforeUnmount(() => { monthlyReceiptGeneration++ })
  }
  async function openMonthlyReceipt(factory: string, receiptId: string, signal: AbortSignal) {
    if (factory !== options.factory() || !options.canRead()) return
    const token = ++monthlyReceiptGeneration
    const current = () => token === monthlyReceiptGeneration && !signal.aborted
    try {
      const receipt = await cartonProcurementApi.receiptDetail(factory, receiptId, options.scope, signal)
      if (!current()) return
      if (!receipt || receipt.id !== receiptId || receipt.factory_id !== factory) {
        throw new Error('原收料单已变化或无法读取，请刷新本月对账。')
      }
      showReceiptDetails(receipt, true)
    } catch (cause) {
      if (current()) options.reportActionFailure(getApiErrorMessage(cause))
    }
  }
  async function openMonthlyReturn(factory: string, id: string, refundId?: string) {
    const viewer = options.viewer()
    if (factory !== options.factory()) return
    try {
      await options.openReturns()
      if (factory === options.factory() && viewer === options.viewer()
        && options.activeTab() === 'closing' && options.closingView() === 'RETURNS') {
        options.returnSource.value = { id, refundId }
      }
    } catch (cause) { options.reportActionFailure(getApiErrorMessage(cause)) }
  }
  function watchReceiptClosingView() {
    watch([options.activeTab, options.closingView], ([tab, view]) => {
      if (tab !== 'closing' || view !== 'RETURNS') options.returnSource.value = null
      closeReceiptDetails()
    }, { flush: 'sync' })
  }
  function watchReceiptClosingScope() {
    watch([options.factory, options.viewer], () => {
      options.returnSource.value = null; options.monthlySearch.value = ''
      closeReceiptDetails()
    }, { flush: 'sync' })
  }
  function closeReceiptDetailPreview() {
    if (!receiptDetailPinned.value) receiptDetailTarget.value = null
  }
  function closeReceiptDetails() {
    receiptDetailTarget.value = null
    receiptDetailPinned.value = false
  }
  function continueReceiptDetails() {
    const receipt = receiptDetailTarget.value
    closeReceiptDetails()
    if (receipt) openReceiptHistoryDocument(receipt)
  }
  function watchReceiptDetailFilters() {
    watch([options.factory, options.activeTab, options.customer, options.search, receiptHistoryStatus, receiptHistoryDateRange,
      options.viewer, options.closingView, options.canRead], () => {
      monthlyReceiptGeneration++
      closeReceiptDetails()
    }, { flush: 'sync' })
  }

  function openReceiptCorrection(receipt: CartonReceiptResponse) {
    if (!options.canOperate(receipt)) { options.reportActionFailure('需要当前厂区的收料及库存操作权限。'); return }
    receiptCorrectionTarget.value = receipt
    receiptCorrectionReason.value = receipt.status === 'POSTED' ? '' : '收料登记有误，作废重录'
    receiptCorrectionError.value = ''
  }

  async function openReceiptHistoryDocument(receipt: CartonReceiptResponse, reenter = false) {
    if (reenter && !options.canOperate(receipt)) { options.reportActionFailure('需要当前厂区的收料及库存操作权限后才能重新登记。'); return }
    if (reenter && receipt.status !== 'REVERSED') return
    if (reenter && receipt.delivery_id) {
      legacyReceiptCorrection.value = null
      options.search.value = ''
      options.page.value = 'SUPPLIER'
      void router.replace(sourceDeliveryRoute(options.factory(), receipt.delivery_id))
      return
    }
    const factory = options.factory(), viewer = authStore.currentUser?.id, authorization = authStore.authorizationVersion
    try {
      const [orders, locations] = await Promise.all([
        cartonProcurementApi.listOrders(factory, { responsibilityScope: options.scope, orderKind: 'ALL', receiving: true }), cartonPositionsApi.locations(factory),
      ])
      if (factory !== options.factory() || viewer !== authStore.currentUser?.id || authorization !== authStore.authorizationVersion) return
      options.updateReceiptReferences(orders, locations)
    } catch (cause) { if (factory === options.factory()) options.reportActionFailure(`收料资料读取失败：${getApiErrorMessage(cause)}`); return }
    const linkedOrders = options.orders().filter((order) => order.lines.some((line) =>
      receipt.lines.some((item) => item.order_line_id === line.id)))
    const missingOrderLine = receipt.lines.some((line) => line.order_line_id
      && !linkedOrders.some((order) => order.lines.some((item) => item.id === line.order_line_id)))
    if (reenter && (missingOrderLine || linkedOrders.some((order) => !['PENDING_SUPPLIER', 'PARTIALLY_RECEIVED'].includes(order.status)))) {
      options.reportActionFailure('关联订单当前不能收料，请先核对订单状态。')
      return
    }
    receiptEntryMode.value = receipt.lines.every(line => line.customer_code === UNORDERED_CUSTOMER_CODE) ? 'UNORDERED' : 'MANUAL'
    options.page.value = 'PENDING'
    receiptBatchId.value = ''
    manualReceiptOrderNos.value = linkedOrders.map((order) => order.order_no)
    currentReceipt.value = reenter ? null : receipt
    legacyReceiptCorrection.value = reenter && receipt.lines.some(line => line.source_type === 'AD_HOC') ? { receiptId: receipt.id, supplierId: receipt.supplier_id } : null
    receiptCorrectionNote.value = reenter ? `更正原收料单 ${receipt.receipt_no}；原送货单号 ${receipt.delivery_note_no}；原单已作废或冲销。` : receipt.note.startsWith('更正原收料单') ? receipt.note : ''
    // Keep the original business document immutable; a correction uses an explicit distinct registration identifier.
    const suffix = `-更正-${receipt.receipt_no}`
    receiptDeliveryNoteNo.value = reenter ? `${receipt.delivery_note_no.slice(0, 128 - suffix.length)}${suffix}` : receipt.delivery_note_no
    receiptDeliveryDate.value = receipt.delivery_date
    receiptAcceptanceDate.value = receipt.acceptance_date ?? ''
    receiptLines.splice(0, receiptLines.length, ...receipt.lines.map((line) => ({
      id: `HISTORY-${line.id}`, orderNo: receipt.receipt_no, sourceType: line.source_type || 'FORMAL_ORDER',
      unorderedReceipt: line.customer_code === UNORDERED_CUSTOMER_CODE, dimensionUnit: cartonDimensionParts(line.specification, line.dimension_unit).unit,
      orderLineId: line.order_line_id || '', customerCode: line.customer_code === UNORDERED_CUSTOMER_CODE ? '' : line.customer_code, contractNo: line.contract_no,
      itemNo: line.item_no, description: `${line.packaging_type} ${line.paper_quality}`, packagingType: line.packaging_type,
      paperQuality: line.paper_quality, specification: line.customer_code === UNORDERED_CUSTOMER_CODE ? cartonDimensionParts(line.specification).specification : line.specification, unit: line.unit, currency: line.currency,
      replenishmentIssueId: line.replenishment_issue_id ?? undefined, replacementResponsibility: line.responsibility ?? undefined,
      replacementDocumentNo: line.document_no ?? undefined,
      unitPrice: Number(line.settlement_unit_price ?? line.unit_price), zeroPriceKind: line.zero_price_kind || undefined, deliveryQuantity: Number(line.delivered_quantity),
      receivedQuantity: Number(line.received_quantity), damagedQuantity: Number(line.damaged_quantity),
      rejectedQuantity: Number(line.rejected_quantity), unusableQuantity: Number(line.unusable_quantity), location: line.location, allocations: line.location_allocations?.map(part => ({ ...part })),
      sourceLabel: reenter ? '更正重录' : '历史记录',
      remainingQuantity: Number(linkedOrders.flatMap((order) => order.lines).find((item) => item.id === line.order_line_id)?.remaining_quantity ?? 0),
    })))
    receiptFeedbackMessage.value = ''
    showReceiptDialog.value = true
  }

  async function confirmReceiptCorrection() {
    const target = receiptCorrectionTarget.value
    const factoryId = options.factory()
    if (!target || receiptCorrectionBusy.value || !options.canOperate(target)) return
    const viewer = options.viewer()
    const reason = receiptCorrectionReason.value.trim()
    if (target.status === 'PENDING_CONFIRMATION' && reason.length < 4) {
      receiptCorrectionError.value = '请填写至少 4 个字的原因，说明哪些信息录错了。'
      return
    }
    receiptCorrectionBusy.value = true
    receiptCorrectionError.value = ''
    try {
      const result = await cartonProcurementApi.reverseReceipt(factoryId, target.id, target.revision, reason)
      if (options.factory() !== factoryId || options.viewer() !== viewer) return
      receiptCorrectionTarget.value = null
      if (currentReceipt.value?.id === result.id) currentReceipt.value = result
      const index = receiptRecords.value.findIndex((row) => row.id === result.id)
      if (index >= 0) receiptRecords.value[index] = result
      await options.refreshSupplier()
      await options.refreshAfterSavedAction(`收料单 ${result.receipt_no} 已${target.status === 'POSTED' ? '冲销本次收料' : '作废'}；原单保留，可从历史台账重新登记。`, factoryId)
    } catch (error) {
      if (options.factory() !== factoryId || options.viewer() !== viewer) return
      const message = getApiErrorMessage(error)
      if (receiptCorrectionTarget.value) receiptCorrectionError.value = `未完成：${message}。若提示 Not Found，当前后端尚未启用收料冲销接口。`
      else options.reportActionFailure(`收料单已处理，但刷新失败：${message}。请刷新台账，不要重复操作。`, 'warning')
    } finally {
      receiptCorrectionBusy.value = false
    }
  }

  function receiptStatusLabel(status: CartonReceiptResponse['status']) {
    return ({
      DRAFT: '草稿',
      PENDING_CONFIRMATION: '待确认',
      POSTED: '已入库',
      REVERSED: '已冲销',
    } as const)[status]
  }

  function watchReceiptCorrectionScope() {
    watch([options.factory, options.viewer, options.canCorrect], () => {
      supplierReversalGeneration++
      openingSupplierReversal.value = false
      receiptCorrectionTarget.value = null
    }, { flush: 'sync' })
  }

  return {
    receiptHistoryStatus, receiptHistoryDateField, receiptHistorySort,
    disposeSupplierReceiptReversalOnUnmount, openSupplierReceiptReversal, receiptHistoryDateRange,
    receiptDetailTarget, receiptDetailPinned, receiptCorrectionTarget, receiptCorrectionReason,
    receiptCorrectionError, receiptCorrectionBusy, clearReceiptHistoryFilters, showReceiptDetails,
    disposeMonthlyReceiptOnUnmount, openMonthlyReceipt, openMonthlyReturn, watchReceiptClosingView,
    watchReceiptClosingScope, closeReceiptDetails, continueReceiptDetails, watchReceiptDetailFilters,
    openReceiptCorrection, openReceiptHistoryDocument, confirmReceiptCorrection,
    watchReceiptCorrectionScope,
  }
}
