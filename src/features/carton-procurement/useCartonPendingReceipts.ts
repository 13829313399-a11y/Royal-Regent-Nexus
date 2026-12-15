import { cartonUnifiedDeliveriesApi } from '@/api/cartonUnifiedDeliveries'
import { formatCartonSpecification } from '@/lib/cartonDimensions'
import { computed, ref, shallowRef, watch, type Ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { deliveryPaperNeedsReceipt, shipmentNeedsReceipt } from '@/features/carton-procurement/receiptDisplay'
import { cartonSupplierPortalApi } from '@/api/cartonSupplierPortal'
import { cartonProcurementApi, type CartonOrderResponse, type CartonReceiptResponse } from '@/api/cartonProcurement'
import { type ProductionFactoryContextId } from '@/data/enterpriseMock'
import { type CartonMaterialLine, type CartonOrderRow } from '@/features/carton-procurement/demoData'
import { getApiErrorMessage } from '@/lib/http'
import type { useCartonReceiptForm, ReceiptReviewLine } from './useCartonReceiptForm'

interface CartonPendingReceiptsOptions {
  form: ReturnType<typeof useCartonReceiptForm>
  factory: () => ProductionFactoryContextId
  viewer: () => string
  customerScope: () => 'OWN' | 'ALL'
  receiptScope: 'OWN' | 'ALL'
  connected: Readonly<Ref<boolean>>
  canReview: () => boolean
  page: Ref<'PENDING' | 'SUPPLIER' | 'HISTORY'>
  customer: Ref<string>
  search: Ref<string>
  orders: () => CartonOrderResponse[]
  matchesCustomer: (name: string) => boolean
  mapOrder: (order: CartonOrderResponse) => CartonOrderRow
  paperProgress: (order: CartonOrderRow, material: CartonMaterialLine) => { unit: string; required: number; received: number }
  pendingQuantity: (lineId: string) => number
  today: () => string
  canLeave: () => boolean
  openOrderSplit: (number: string) => Promise<void>
  openHistory: (orderNumbers: string[]) => Promise<void>
  actionMessage: Ref<string>
  reportActionFailure: (message: string) => void
}

export function useCartonPendingReceipts(options: CartonPendingReceiptsOptions) {
  const route = useRoute()
  const router = useRouter()
  const {
    receiptFeedbackMessage, receiptEntryMode, receiptOrderSort, showReceiptDialog, receiptDialogTrigger,
    manualReceiptOrderNos, expandedReceiptSources, manualReceiptDialogSources,
    receiptContractKey, receiptBusinessKind, receiptDueCalendarValue,
    receiptPlannedDueFrom, receiptPlannedDueTo, selectedReceiptFileName, savingReceipt, receiptBatchId,
    receiptImportBatch, receiptImportRows, receiptDeliveryNoteNo, receiptDeliveryDate,
    receiptAcceptanceDate, currentReceipt, legacyReceiptCorrection, receiptCorrectionNote, receiptLines,
    receiptDialogRows, manualReceiptOrders, fullyReservedReceiptOrders,
    selectedManualReceiptOrders, receiptQuantityLabel, receiptReplacementOptions,
    changeReceiptReplacement,
  } = options.form

  function contractReceiptKey(order: CartonOrderResponse) {
    return JSON.stringify([order.customer_code, order.contract_no])
  }
  const filteredManualReceiptOrders = computed(() => manualReceiptOrders.value.filter((order) => {
    const term = options.search.value.trim().toLowerCase()
    const text = [order.order_no, order.customer_name, order.contract_no, order.customer_po || '', order.item_no, order.product_name,
      ...order.lines.flatMap((line) => [line.packaging_type, line.paper_quality, line.specification])].join(' ').toLowerCase()
    return (receiptBusinessKind.value === 'ALL' || receiptBusinessKind.value === (order.order_kind && order.order_kind !== 'REGULAR' ? order.order_kind : 'PURCHASE')) && options.matchesCustomer(order.customer_name)
      && (!receiptPlannedDueFrom.value || order.due_date >= receiptPlannedDueFrom.value)
      && (!receiptPlannedDueTo.value || order.due_date <= receiptPlannedDueTo.value)
      && (!term || term.split(/\s+/).every((word) => text.includes(word)))
  }))
  const receiptContractOptions = computed(() => {
    const groups = new Map<string, { key: string; label: string; count: number }>()
    for (const order of filteredManualReceiptOrders.value) {
      const key = contractReceiptKey(order)
      const group = groups.get(key)
      if (group) group.count += 1
      else groups.set(key, { key, label: `${order.customer_name} · ${order.contract_no}`, count: 1 })
    }
    return [...groups.values()]
  })
  const visibleManualReceiptOrders = computed(() => filteredManualReceiptOrders.value.filter(order =>
    !receiptContractKey.value || contractReceiptKey(order) === receiptContractKey.value,
  ))

  const receiptLedgerRows = computed(() => {
    const rows = visibleManualReceiptOrders.value.map((order) => ({
      ...options.mapOrder(order),
      productName: order.product_name,
    }))
    if (receiptOrderSort.value === 'DEFAULT') return rows
    return rows.sort((left, right) => {
      if (!left.dueDate) return right.dueDate ? 1 : 0
      if (!right.dueDate) return -1
      const dueComparison = left.dueDate.localeCompare(right.dueDate)
      return (receiptOrderSort.value === 'DUE_DESC' ? -dueComparison : dueComparison)
        || left.id.localeCompare(right.id)
    })
  })

  const pendingReceiptEntries = computed(() => {
    const entries = receiptLedgerRows.value.map(order => ({ order, id: order.id, due: order.dueDate, created: order.orderDate,
      arrival: pendingReceiptProgress(order.materials.map(material => options.paperProgress(order, material))) }))
    return entries.sort((a, b) => receiptOrderSort.value === 'DEFAULT'
      ? b.created.localeCompare(a.created) || a.id.localeCompare(b.id)
      : ((!a.due ? (b.due ? 1 : 0) : !b.due ? -1 : (receiptOrderSort.value === 'DUE_DESC' ? b.due.localeCompare(a.due) : a.due.localeCompare(b.due))) || a.id.localeCompare(b.id)))
  })
  function pendingReceiptProgress(lines: { unit: string; required: number; received: number }[]) {
    const units = new Set<string>()
    let required = 0
    let received = 0
    let remaining = 0
    for (const line of lines) {
      units.add(line.unit.trim() || '单位未填')
      required += line.required
      received += line.received
      remaining += Math.max(0, Math.round((line.required - line.received) * 10_000))
    }
    remaining /= 10_000
    const unit = units.size === 1 ? [...units][0] : '件'
    const percent = required > 0 ? Math.min(remaining > 0 ? 99 : 100, Math.round((required - remaining) * 100 / required)) : 0
    return {
      percent,
      required: lines.length ? `${receiptQuantityLabel(required)} ${unit}` : '',
      received: lines.length ? `${receiptQuantityLabel(received)}/${receiptQuantityLabel(required)} ${unit}` : '',
      remaining: remaining > 0 ? `${receiptQuantityLabel(remaining)} ${unit}` : '',
    }
  }

  const blockedManualReceiptOrders = computed(() => {
    if (!showReceiptDialog.value || receiptEntryMode.value !== 'MANUAL' || currentReceipt.value || receiptDialogRows.value.length) return []
    const orders = selectedManualReceiptOrders.value
    return orders.every(order => fullyReservedReceiptOrders.value.has(order.order_no)) ? orders : []
  })
  const blockedReceiptDocuments = shallowRef<CartonReceiptResponse[]>([])
  const blockedReceiptLoading = ref(false)
  const blockedReceiptIncomplete = ref(false)
  const blockingReceiptPapers = computed(() => {
    const lineIds = new Set(blockedManualReceiptOrders.value.flatMap(order => order.lines
      .filter(line => Number(line.remaining_quantity) > 0).map(line => line.id)))
    return blockedReceiptDocuments.value.map(receipt => ({
      receipt,
      lines: receipt.lines.filter(line => line.order_line_id && lineIds.has(line.order_line_id) && Number(line.effective_quantity) > 0),
    })).filter(document => document.lines.length)
  })
  function watchBlockedReceiptDocuments() {
    watch([blockedManualReceiptOrders, options.factory, options.viewer], async ([orders, factory], _, onCleanup) => {
      blockedReceiptDocuments.value = []
      blockedReceiptIncomplete.value = false
      blockedReceiptLoading.value = orders.length > 0
      if (!orders.length) return
      const controller = new AbortController()
      onCleanup(() => controller.abort())
      // Look up a bounded set of references only on opening the blocked form. History remains paginated.
      const limit = 8
      const orderNumbers = orders.slice(0, limit).map(order => order.order_no)
      const summaries = await Promise.allSettled(orderNumbers.map(search => cartonProcurementApi.receiptHistory(factory, {
        responsibility_scope: options.receiptScope, status_filter: 'PENDING_CONFIRMATION', search, limit,
      })))
      if (controller.signal.aborted) return
      const ids = [...new Set(summaries.flatMap(result => result.status === 'fulfilled' ? result.value.items.map(row => row.id) : []))]
      const details = await Promise.allSettled(ids.slice(0, limit).map(id => cartonProcurementApi.receiptDetail(factory, id, options.receiptScope, controller.signal)))
      if (controller.signal.aborted) return
      blockedReceiptDocuments.value = details.flatMap(result => result.status === 'fulfilled' && result.value.status === 'PENDING_CONFIRMATION' ? [result.value] : [])
      blockedReceiptIncomplete.value = orders.length > limit || ids.length > limit || blockedReceiptDocuments.value.length !== details.length
        || summaries.some(result => result.status === 'rejected' || result.value.total > result.value.items.length)
      blockedReceiptLoading.value = false
    })
  }

  async function openBlockedReceiptHistory() {
    const orderNumbers = blockedManualReceiptOrders.value.map(order => order.order_no)
    if (!orderNumbers.length) return
    showReceiptDialog.value = false
    await options.openHistory(orderNumbers)
  }

  function populateManualReceipt(orderNos: string[]) {
    const previous = new Map((!currentReceipt.value && receiptEntryMode.value === 'MANUAL' ? receiptLines : [])
      .filter(line => line.selectedForReceipt !== undefined)
      .map(line => [`${line.manualSourceKey}:${line.orderLineId}`, line]))
    const fresh = previous.size === 0
    receiptCorrectionNote.value = ''
    const draftSources = new Set([...previous.values()].map(row => row.manualSourceKey))
    const orders = manualReceiptOrders.value.filter(item => orderNos.includes(item.order_no)
      || expandedReceiptSources.value.includes(`REGULAR:${item.order_no}`) || draftSources.has(`REGULAR:${item.order_no}`))
    legacyReceiptCorrection.value = null; currentReceipt.value = null
    receiptEntryMode.value = 'MANUAL'
    receiptLines.splice(0)
    if (!orders.length) {
      options.actionMessage.value = manualReceiptOrders.value.length
        ? '请至少选择一张需要登记收料的正式订单。'
        : '当前没有待收料的正式订单。'
      return
    }
    const lineAvailableToReceive = (line: { id: string; remaining_quantity: string | number; pending_received_quantity?: string | number | null }) => Math.max(0, Number(line.remaining_quantity) - Number(line.pending_received_quantity ?? options.pendingQuantity(line.id)))
    receiptLines.push(...orders.flatMap((order) => order.lines
      .filter((line) => lineAvailableToReceive(line) > 0)
      .map((line): ReceiptReviewLine => previous.get(`REGULAR:${order.order_no}:${line.id}`) ?? ({
          id: `MANUAL-${line.id}`,
          manualSourceKey: `REGULAR:${order.order_no}`,
          selectedForReceipt: orderNos.includes(order.order_no) && order.lines.filter(row => lineAvailableToReceive(row) > 0).length === 1,
          orderNo: `${order.order_no} · ${order.contract_no}-${order.item_no}`,
          description: `${line.packaging_type} ${line.paper_quality}`.trim(),
          specification: formatCartonSpecification(line.specification, line.dimension_unit),
          deliveryQuantity: 0,
          unitPrice: '',
          receivedQuantity: 0,
          damagedQuantity: 0,
          rejectedQuantity: 0,
          unusableQuantity: 0,
          sourceType: 'FORMAL_ORDER' as const,
          materialCorrectionId: line.material_correction_id,
          orderLineId: line.id,
          customerCode: order.customer_code,
          contractNo: order.contract_no,
          itemNo: order.item_no,
          packagingType: line.packaging_type,
          paperQuality: line.paper_quality,
          unit: line.unit,
          currency: line.currency,
          location: '',
          sourceLabel: '人工录入',
          remainingQuantity: Number(line.remaining_quantity),
        }))))
    for (const row of receiptLines) {
      if (!orderNos.some(id => row.manualSourceKey === `REGULAR:${id}`)) row.selectedForReceipt = false
      if (previous.has(`${row.manualSourceKey}:${row.orderLineId}`)) continue
      const options = receiptReplacementOptions(row)
      if (options.length === 1 && Number(options[0]!.remaining_quantity) >= row.remainingQuantity) {
        row.replenishmentIssueId = options[0]!.replenishment_issue_id
      }
      if (options.length) changeReceiptReplacement(row)
    }
    if (fresh) {
      receiptDeliveryNoteNo.value = ''
      receiptDeliveryDate.value = options.today()
      receiptAcceptanceDate.value = options.today()
    }
    options.actionMessage.value = '勾选本次到货纸品，再登记送货数量；实收入库量自动扣减破损、拒收和其他不可用数量。'
  }

  function selectReceiptContract() {
    if (!receiptContractKey.value) return
    for (const order of visibleManualReceiptOrders.value) setReceiptSourceSelection(`REGULAR:${order.order_no}`, true)
  }

  function selectReceiptPaper(id: string, checked: boolean) {
    if (currentReceipt.value || savingReceipt.value) return
    const row = receiptLines.find(line => line.id === id)
    if (row) {
      row.selectedForReceipt = checked
      if (receiptEntryMode.value === 'IMPORT') row.receivedQuantity = checked ? Number(row.deliveryQuantity) : 0
      if (row.manualSourceKey) syncReceiptSourceSelection(row.manualSourceKey)
    }
  }

  function updateReceiptActual(row: ReceiptReviewLine, quantity: number) {
    if (currentReceipt.value || savingReceipt.value || row.selectedForReceipt === false) return
    row.receivedQuantity = quantity
  }

  function receiptSourceState(key: string) {
    const papers = receiptLines.filter(row => row.manualSourceKey === key)
    const selected = papers.filter(row => row.selectedForReceipt === true).length
    return { all: papers.length > 0 && selected === papers.length, some: selected > 0 && selected < papers.length }
  }
  function syncReceiptSourceSelection(key: string) {
    const selected = receiptLines.some(row => row.manualSourceKey === key && row.selectedForReceipt === true)
    const id = key.slice(key.indexOf(':') + 1)
    manualReceiptOrderNos.value = selected ? [...new Set([...manualReceiptOrderNos.value, id])] : manualReceiptOrderNos.value.filter(value => value !== id)
  }
  function setReceiptSourceSelection(key: string, checked: boolean) {
    if (savingReceipt.value) return
    if (currentReceipt.value || receiptEntryMode.value !== 'MANUAL') receiptLines.splice(0)
    currentReceipt.value = null; receiptEntryMode.value = 'MANUAL'
    const id = key.slice(key.indexOf(':') + 1)
    manualReceiptOrderNos.value = [...new Set([...manualReceiptOrderNos.value, id])]
    if (checked && pendingReceiptPaperCount(key) > 1 && !expandedReceiptSources.value.includes(key)) expandedReceiptSources.value.push(key)
    populateManualReceipt(manualReceiptOrderNos.value)
    for (const row of receiptLines) if (row.manualSourceKey === key) row.selectedForReceipt = checked
    syncReceiptSourceSelection(key)
  }
  function pendingReceiptPaperCount(key: string) {
    return manualReceiptOrders.value.find(row => `REGULAR:${row.order_no}` === key)?.lines.filter(line => Number(line.remaining_quantity) > 0).length || 0
  }
  function toggleReceiptSource(key: string) {
    if (savingReceipt.value) return
    if (pendingReceiptPaperCount(key) <= 1) { setReceiptSourceSelection(key, !receiptSourceState(key).all); return }
    expandedReceiptSources.value = expandedReceiptSources.value.includes(key)
      ? expandedReceiptSources.value.filter(value => value !== key) : [...expandedReceiptSources.value, key]
    populateManualReceipt(manualReceiptOrderNos.value)
  }
  function restoreReceiptFocus(event: Event) {
    event.preventDefault()
    receiptDialogTrigger.value?.focus()
  }

  function clearReceiptPlannedDueRange() {
    receiptDueCalendarValue.value = { start: undefined, end: undefined }
  }

  function clearReceiptOrderFilters() {
    receiptOrderSort.value = 'DUE_ASC'
    receiptBusinessKind.value = 'ALL'
    receiptContractKey.value = ''
    options.search.value = ''
    options.customer.value = '全部客户'
    clearReceiptPlannedDueRange()
  }

  function clearManualReceiptSelection() {
    manualReceiptOrderNos.value = []
    for (const row of receiptLines) row.selectedForReceipt = false
  }

  function removeManualReceiptSelection(id: string) {
    if (manualReceiptOrderNos.value.includes(id)) setReceiptSourceSelection(`REGULAR:${id}`, false)
  }
  function toggleVisibleReceiptOrders(checked: boolean) {
    for (const order of visibleManualReceiptOrders.value) setReceiptSourceSelection(`REGULAR:${order.order_no}`, checked)
  }

  function toggleReceiptOrder(orderNo: string) {
    toggleReceiptSource(`REGULAR:${orderNo}`)
  }

  let manualReceiptLookup = 0
  const supplierReceiptFocus = shallowRef<{
    factory: string; viewer: string; shipment: string | undefined; shipmentIds: string | undefined; papers: Record<string, string[]>
  } | null>(null)
  const supplierReceiptEntryPapers = computed(() => {
    const focus = supplierReceiptFocus.value
    if (focus?.factory === options.factory() && focus.viewer === options.viewer()
      && route.query.tab === 'receipts' && route.query.receipt_page === 'supplier'
      && focus.shipment === route.query.shipment && focus.shipmentIds === route.query.shipment_ids) return focus.papers
    return undefined
  })
  function watchSupplierReceiptRoute() {
    watch(() => route.query, () => {
      if (!supplierReceiptEntryPapers.value) supplierReceiptFocus.value = null
    })
  }
  function clearSupplierReceiptFocus() {
    supplierReceiptFocus.value = null
    void router.replace({ query: { ...route.query, shipment: undefined, shipment_ids: undefined } })
  }

  function watchSupplierReceiptScope() {
    watch([options.factory, options.viewer, options.customerScope], () => {
      manualReceiptLookup++
      supplierReceiptFocus.value = null
    })
  }
  async function openManualReceipt(orderNo = '') {
    if (!options.canLeave()) return
    const legacyOrder = options.orders().find(order => (orderNo ? order.order_no === orderNo || order.id === orderNo : manualReceiptOrderNos.value.includes(order.order_no)) && order.split_records?.some(p => p.status !== 'CANCELLED'))
    if (legacyOrder) {
      options.reportActionFailure('此单仍是旧数量分配记录，请先转为独立订单，再分别登记收料。')
      void options.openOrderSplit(legacyOrder.order_no)
      return
    }
    if (!options.connected.value) {
      options.reportActionFailure('后端未连接，不能登记正式收料，请刷新后核对连接状态。')
      return
    }
    const factory = options.factory()
    const viewer = options.viewer()
    const generation = ++manualReceiptLookup
    const sourceRoute = JSON.stringify(route.query)
    async function enterManualReceiptPage() {
      if (sourceRoute !== JSON.stringify(route.query)) return false
      if (route.query.tab !== 'receipts' || route.query.receipt_page !== 'pending' || route.query.shipment || route.query.shipment_ids) {
        const failure = await router.replace({ query: { ...route.query, factory, tab: 'receipts', receipt_page: 'pending', shipment: undefined, shipment_ids: undefined } })
        if (failure) return false
      }
      if (generation !== manualReceiptLookup || factory !== options.factory() || viewer !== options.viewer()) return false
      options.page.value = 'PENDING'
      return true
    }
    const regularOrders = orderNo ? [orderNo] : [...manualReceiptOrderNos.value]
    const selection = orderNo ? [] : receiptLines.filter(line => line.selectedForReceipt === true)
    function matchesPaper(order: string, lineId?: string | null) {
      if (!regularOrders.includes(order)) return false
      const papers = selection.filter(line => line.manualSourceKey === `REGULAR:${order}`)
      return !papers.length || papers.some(line => line.orderLineId === lineId)
    }
    const lookupCurrent = () => generation === manualReceiptLookup && factory === options.factory()
      && viewer === options.viewer() && sourceRoute === JSON.stringify(route.query)
    const fullyReserved = regularOrders.length > 0 && regularOrders.every(no => fullyReservedReceiptOrders.value.has(no))
    if (!fullyReserved && options.canReview() && regularOrders.length) {
      try {
        const matches = new Map<string, string[]>()
        const workspace = await cartonSupplierPortalApi.workspace(factory, true, options.receiptScope)
        if (!lookupCurrent()) return
        for (const shipment of workspace.shipments.filter(shipmentNeedsReceipt)) {
          const papers = shipment.lines.filter(line => deliveryPaperNeedsReceipt(line) && matchesPaper(line.order_no, line.order_line_id))
          if (papers.length) matches.set(shipment.id, papers.map(line => line.id))
        }
        if (matches.size) {
          const ids = [...matches.keys()]
          const shipment = ids.length === 1 ? ids[0] : undefined
          const shipmentIds = ids.length > 1 ? ids.join(',') : undefined
          const focus = { factory, viewer, shipment, shipmentIds, papers: Object.fromEntries(matches) }
          supplierReceiptFocus.value = focus
          showReceiptDialog.value = false
          const failure = await router.replace({ query: { ...route.query, factory, tab: 'receipts', receipt_page: 'supplier', shipment, shipment_ids: shipmentIds } })
          if (failure && supplierReceiptFocus.value === focus) supplierReceiptFocus.value = null
          if (failure || generation !== manualReceiptLookup || factory !== options.factory() || viewer !== options.viewer()) return
          options.page.value = 'SUPPLIER'
          options.actionMessage.value = matches.size === 1 ? '所选纸品在原送货单仍有待收或待更正记录，请核实本次到货。' : '所选纸品涉及多张待收送货单，请选择本次到货的原单。'
          return
        }
      } catch (error) {
        if (lookupCurrent()) options.reportActionFailure(getApiErrorMessage(error) || '查询供应商送货单失败，请重试后登记收料。')
        return
      }
    }
    if (!await enterManualReceiptPage()) return
    const reopensCurrentSelection = !orderNo
      || (manualReceiptOrderNos.value.length === 1 && manualReceiptOrderNos.value[0] === orderNo)
    const canResumeReceipt = !currentReceipt.value || currentReceipt.value.status === 'PENDING_CONFIRMATION'
    if (reopensCurrentSelection && canResumeReceipt && receiptEntryMode.value === 'MANUAL' && (manualReceiptOrderNos.value.length || currentReceipt.value)) {
      showReceiptDialog.value = true
      return
    }
    receiptEntryMode.value = 'MANUAL'
    receiptFeedbackMessage.value = ''
    options.page.value = 'PENDING'
    receiptImportBatch.value = null
    receiptImportRows.value = []
    receiptBatchId.value = ''
    selectedReceiptFileName.value = ''
    const requestedOrderNos = orderNo ? [orderNo] : manualReceiptOrderNos.value
    const remainingSelection = manualReceiptOrders.value
      .filter((order) => requestedOrderNos.includes(order.order_no))
      .map((order) => order.order_no)
    manualReceiptOrderNos.value = remainingSelection.length
      ? remainingSelection
      : manualReceiptOrders.value[0]?.order_no ? [manualReceiptOrders.value[0].order_no] : []
    populateManualReceipt(manualReceiptOrderNos.value)
    if (orderNo && pendingReceiptPaperCount(`REGULAR:${orderNo}`) === 1) {
      for (const row of receiptLines) if (row.manualSourceKey === `REGULAR:${orderNo}`) row.selectedForReceipt = true
    }
    showReceiptDialog.value = true
  }

  function cancelManualReceiptLookup() { manualReceiptLookup++ }

  function resetReceiptScopeSelection() {
    manualReceiptOrderNos.value = []
    options.form.resetWarehouseSubmission()
    expandedReceiptSources.value = []
    manualReceiptDialogSources.value = []
    showReceiptDialog.value = false
    currentReceipt.value = null
    savingReceipt.value = false
    receiptLines.splice(0)
  }

  return {
    filteredManualReceiptOrders, receiptContractOptions,
    pendingReceiptEntries, blockedManualReceiptOrders, blockedReceiptLoading,
    blockedReceiptIncomplete, blockingReceiptPapers, watchBlockedReceiptDocuments,
    openBlockedReceiptHistory, selectReceiptContract, selectReceiptPaper, updateReceiptActual,
    receiptSourceState, setReceiptSourceSelection, pendingReceiptPaperCount, toggleReceiptSource,
    restoreReceiptFocus, clearReceiptPlannedDueRange,
    clearReceiptOrderFilters, clearManualReceiptSelection,
    removeManualReceiptSelection, toggleVisibleReceiptOrders, toggleReceiptOrder,
    supplierReceiptEntryPapers, watchSupplierReceiptRoute, clearSupplierReceiptFocus,
    watchSupplierReceiptScope, openManualReceipt, cancelManualReceiptLookup,
    resetReceiptScopeSelection,
  }
}
