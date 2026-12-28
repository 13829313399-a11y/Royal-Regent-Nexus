import { computed } from 'vue'
import { awaitingSupplierSubmission } from './useCartonOrderLifecycle'
import { projectSplitLedger, type SplitLedgerChild } from '@/features/carton-procurement/splitLedgerProjection'
import { type UnifiedOrderEntry, type SpecialRequest } from '@/api/cartonSpecialRequests'
import { type CartonOrderRow, type CartonMaterialLine } from '@/features/carton-procurement/demoData'
import { type LedgerOrderPresentation } from '@/components/CartonOrderLedgerRow.vue'
import { type CartonOrderResponse } from '@/api/cartonProcurement'
import { type DateRange } from 'reka-ui'
import type { Ref } from 'vue'
import {
  orderDueReminder, mainLedgerKind, specialKindLabels, splitLedgerNumbers, specialDueReminder,
  specialQuantity, specialRemaining, specialProgress, specialStatusLabel, toneClass, orderTone,
  formatNumber, calculateRequiredQuantity, materialDisplayUnit,
} from './orderLedgerPresentation'

type Read<T> = Readonly<Ref<T>>
type LedgerEntry = { order?: CartonOrderRow; special?: SpecialRequest }

interface LedgerOptions {
  localOrders: CartonOrderRow[]
  apiConnected: Read<boolean>
  activeTab: Read<string>
  orderPageNumbers: Read<string[]>
  orderRecords: Read<CartonOrderResponse[]>
  orderStatusFilter: Read<string>
  orderStatusOptions: { id: string; statuses: string[] }[]
  collaborationFilter: Read<string>
  orderDueFilter: Read<string>
  orderDateRange: Read<DateRange>
  matchesCustomer: (customer: string) => boolean
  includesSearch: (values: (string | number)[]) => boolean
  customerPoForOrder: (orderNo: string) => string
  selectedOrderNos: Ref<string[]>
  unifiedEntries: Read<UnifiedOrderEntry[]>
  canIssuePurchaseOrders: Read<boolean>
  pendingAppend: Read<boolean>
  canAppendOrder: (orderNo: string) => boolean
  canCancelUnreceivedOrder: (orderNo: string) => boolean
  canDeleteOrders: Read<boolean>
  responsibleForCustomer: (code: string) => boolean
  deleteOrderTarget: Ref<CartonOrderResponse | null>
  deleteOrderTargets: Ref<CartonOrderResponse[]>
  deleteOrderReason: Ref<string>
  orderSort: Read<string>
  backendLoading: Read<boolean>
  pageReadErrors: Read<Record<string, string>>
  orderStatistics: Read<{ overdue: number; today: number; dueSoon: number; pending: number }>
  upcomingOrderCount: Read<number | null>
  orderDetailRecord: Read<CartonOrderResponse | null | undefined>
  orderDetailRow: Read<CartonOrderRow | null | undefined>
}

export function useCartonOrderLedger(options: LedgerOptions) {
  const {
    localOrders, apiConnected, activeTab, orderPageNumbers, orderRecords, orderStatusFilter,
    orderStatusOptions, collaborationFilter, orderDueFilter, orderDateRange, matchesCustomer,
    includesSearch, customerPoForOrder, selectedOrderNos, unifiedEntries,
    canIssuePurchaseOrders, pendingAppend, canAppendOrder,
    canCancelUnreceivedOrder, canDeleteOrders, responsibleForCustomer,
    deleteOrderTarget, deleteOrderTargets, deleteOrderReason, orderSort, backendLoading,
    pageReadErrors, orderStatistics, upcomingOrderCount, orderDetailRecord, orderDetailRow,
  } = options

  const visibleOrders = computed(() => localOrders.filter((row) => {
    if (apiConnected.value && activeTab.value === 'orders' && !orderPageNumbers.value.includes(row.id)) return false
    const rawOrder = orderRecords.value.find((order) => order.order_no === row.id)
    const acceptance = rawOrder?.supplier_acceptance
    const statusMatches = orderStatusFilter.value === 'ALL'
      || orderStatusOptions.find(option => option.id === orderStatusFilter.value)?.statuses.includes(rawOrder?.status ?? '')
    const collaborationMatches = collaborationFilter.value === 'ALL'
      || (collaborationFilter.value === 'LATE_PROMISE'
        ? (acceptance?.delivery_differences ?? []).some(item => item.difference_days > 0)
        : collaborationFilter.value === 'AWAITING_ACCEPTANCE'
          ? acceptance?.status === 'PENDING' || acceptance?.status === 'PARTIAL'
          : acceptance?.status === collaborationFilter.value)
    const dueMatches = orderDueFilter.value === 'ALL'
      || orderDueReminder(row).level === orderDueFilter.value
    const orderDateMatches = (!orderDateRange.value.start || row.orderDate >= orderDateRange.value.start.toString())
      && (!orderDateRange.value.end || row.orderDate <= orderDateRange.value.end.toString())
    return statusMatches
      && collaborationMatches
      && dueMatches
      && orderDateMatches
      && matchesCustomer(row.customer)
      && includesSearch([
        row.id,
        row.customer,
        row.contractNo,
        customerPoForOrder(row.id),
        rawOrder?.product_name || '',
        ...(rawOrder ? projectSplitLedger(rawOrder).children.flatMap(child => [child.contractNo, child.customerPo]) : []),
        row.itemNo,
        row.status,
        ...row.materials.flatMap((material) => [
          material.packagingType,
          material.paperQuality,
          material.specification,
        ]),
      ])
  }))

  const selectedOrders = computed(() => orderRecords.value.filter((order) =>
    selectedOrderNos.value.includes(order.order_no),
  ))

  const selectedUnifiedEntries = computed(() => selectedOrders.value.map(order => ({ kind: mainLedgerKind(order), order })))
  const unifiedSelectionCount = computed(() => selectedOrderNos.value.length)
  const selectionComplete = computed(() => selectedOrders.value.length === unifiedSelectionCount.value)
  const batchAppendSelection = computed(() => selectedUnifiedEntries.value.map(({ kind, order }) => ({
    kind, id: order.order_no, expected_revision: order.revision,
  })))
  const canBatchAppend = computed(() => apiConnected.value && canIssuePurchaseOrders.value && (pendingAppend.value ||
    (selectionComplete.value && unifiedSelectionCount.value > 0 && unifiedSelectionCount.value <= 100
      && selectedOrders.value.every(order => canAppendOrder(order.order_no)))))
  const selectedUnifiedSummary = computed(() => selectedOrders.value.map(order => ({
    id: `PURCHASE:${order.order_no}`, label: `${order.customer_name} · ${order.contract_no} · ${order.item_no}`,
  })))
  const visibleUnifiedIds = computed(() => displayedUnifiedEntries.value.flatMap(({ order }) => order ? [`PURCHASE:${order.id}`] : []))
  function toggleLedgerSelection(entry: LedgerEntry, checked: boolean) {
    if (!entry.order) return
    const id = entry.order.id
    selectedOrderNos.value = checked ? [...new Set([...selectedOrderNos.value, id])] : selectedOrderNos.value.filter(value => value !== id)
  }

  const splitLedgerByOrder = computed(() => new Map(orderRecords.value.filter(order => order.split_records?.length)
    .map(order => [order.order_no, projectSplitLedger(order)])))

  function ledgerSplitChildren(entry: LedgerEntry) {
    return entry.order ? splitLedgerByOrder.value.get(entry.order.id)?.children ?? [] : []
  }

  function ledgerDisplayRows(entry: LedgerEntry) {
    return [{ key: entry.order?.id || entry.special!.id, child: null as SplitLedgerChild | null },
      ...ledgerSplitChildren(entry).map(child => ({ key: child.key, child }))]
  }

  function splitChildRow(entry: LedgerEntry, child: SplitLedgerChild): LedgerOrderPresentation {
    const original = entry.order!
    const base = ledgerRow(entry)
    const metrics = splitLedgerNumbers(child)
    const preview = child.status === 'PENDING_WAREHOUSE'
    return { ...base, ...metrics, orderNo: child.contractNo, identity: child.contractNo, customerPo: child.customerPo,
      kind: '旧分配 · 待转单', splitHints: [`拆自 ${original.contractNo}`, `来源采购单 ${original.id} · 待转为独立订单`],
      quantityNote: preview ? '预计归属 · 尚未扣原单' : '本子单归属数量',
      productQuantity: child.productQuantity, progressLabel: preview ? '确认后生效' : '本子单到货',
      emptyProgressLabel: '无待到数量', progressPending: preview,
      status: preview ? '待仓库确认' : metrics.remaining <= 0 ? '已收齐' : metrics.received > 0 ? '部分收货' : '待收货',
      tone: preview ? 'bg-amber-50 text-amber-800 ring-amber-200' : 'bg-sky-50 text-sky-800 ring-sky-200',
      due: preview ? '确认后分配' : metrics.remaining <= 0 ? '本子单已收齐' : base.due,
      dueTone: preview || metrics.remaining <= 0 ? 'text-slate-500' : base.dueTone }
  }

  function orderSplitHints(orderNo: string): string[] {
    const order = orderRecords.value.find(candidate => candidate.order_no === orderNo)
    if (!order) return []
    const hints: string[] = []
    if (order.order_split?.source_order_no) hints.push(`拆自 ${order.order_split.source_contract_no} · ${order.order_split.source_order_no}`)
    if (order.order_split?.children.length) hints.push(`拆出 ${order.order_split.children.map(child => child.contract_no).join('、')}`)
    if (order.print_split) hints.push(order.print_split.role === 'CHILD' ? `拆自 ${order.print_split.source_contract_no}` : `拆单 → ${order.print_split.targets.join('、')}${order.print_split.status === 'ACTIVE' ? '（已生效）' : '（待供应商回应）'}`)
    const source = order.schedule_split_source
    if (source && source.current_contract_no === order.contract_no) hints.push(`拆自 ${source.source_contract_no}`)
    const plans = (order.split_records || []).filter(plan => plan.order_id === order.id && plan.factory_id === order.factory_id && plan.customer_code === order.customer_code && plan.item_no === order.item_no)
    for (const plan of plans.filter(plan => plan.status !== 'CANCELLED')) {
      hints.push(`拆至 ${plan.targets.map(target => target.contract_no).join('、')}${plan.status === 'PENDING_WAREHOUSE' ? '（待仓库确认）' : '（已生效）'}`)
    }
    if (plans.some(plan => plan.status === 'CANCELLED')) hints.push('有已取消拆单记录 · 详见明细')
    return hints
  }

  function deliveryLabel(record?: CartonOrderResponse) {
    if (!record || !['PENDING_SUPPLIER', 'PARTIALLY_RECEIVED', 'COMPLETED'].includes(record.status)) return
    if (!record.lines.length || record.lines.some(line => line.in_transit_quantity == null)) return '送货待同步'
    const pending = record.lines.filter(line => Number(line.in_transit_quantity) > 0)
    return pending.length ? `送货待收 ${pending.length} 项` : '暂无待收送货'
  }

  function ledgerRow(entry: LedgerEntry): LedgerOrderPresentation {
    const reminder = entry.special ? specialDueReminder(entry.special) : orderDueReminder(entry.order!)
    const dueTone = ['OVERDUE', 'TODAY'].includes(reminder.level) ? 'text-red-600' : reminder.level === 'DUE_SOON' ? 'text-amber-700' : 'text-slate-500'
    if (entry.special) {
      const row = entry.special
      return { orderNo: row.request_no, orderDate: row.created_at?.slice(0, 10) || '', kind: specialKindLabels[row.kind] || row.kind, customer: row.customer_name || '未关联客户', identity: row.request_no, item: row.lines.map(line => line.item_no).filter(Boolean).join('、') || '未填写', papers: row.lines.map(line => ({ label: line.packaging_type, quantity: Number(line.quantity), unit: line.unit })), quantity: specialQuantity(row), received: specialQuantity(row, true), remaining: specialRemaining(row), progress: specialProgress(row), dates: [{ label: '需', value: row.required_date }], status: specialStatusLabel(row), tone: toneClass(orderTone(['SENT', 'QUOTED', 'READY'].includes(row.status) ? 'PENDING_SUPPLIER' : row.status)), due: reminder.label, dueTone }
    }
    const row = entry.order!
    const record = orderRecords.value.find(order => order.order_no === row.id)
    const base: LedgerOrderPresentation = { orderNo: row.id, orderDate: row.orderDate, kind: specialKindLabels[record?.order_kind || ''] || '正单', customer: row.customer, identity: row.contractNo, splitHints: orderSplitHints(row.id), customerPo: customerPoForOrder(row.id), item: row.itemNo, papers: orderMaterialBreakdown(row).map(line => ({ label: line.packagingType, quantity: line.quantity, unit: line.unit })), quantity: orderPaperItemQuantity(row), received: orderPaperItemReceivedQuantity(row), remaining: orderPaperItemRemainingQuantity(row), progress: orderPaperItemProgress(row), dates: [{ label: '客', value: row.customerDueDate || '' }, { label: '计', value: row.dueDate }], status: row.status, tone: toneClass(row.tone), due: reminder.label, dueTone }
    const split = splitLedgerByOrder.value.get(row.id)
    if (!split?.valid || !split.children.length) return { ...base, quantityNote: split?.errors[0], deliveryLabel: deliveryLabel(record) }
    const active = split.children.some(child => child.status === 'ACTIVE')
    const metrics = splitLedgerNumbers(split.parent)
    const original = splitLedgerNumbers(split.original)
    return { ...base, ...metrics, productQuantity: split.parent.productQuantity,
      quantityNote: active ? `原采购 ${formatNumber(original.quantity)} 件 · 已拆 ${formatNumber(original.quantity - metrics.quantity)} 件` : '有拆分待仓库确认 · 原数量未扣减',
      progressLabel: '本合同到货', emptyProgressLabel: '已全部拆出',
      due: active && metrics.remaining === 0 ? (metrics.quantity === 0 ? '已全部拆出' : '本合同已收齐') : base.due,
      dueTone: active && metrics.remaining === 0 ? 'text-slate-500' : base.dueTone }
  }

  const allVisibleOrdersSelected = computed(() => !!visibleUnifiedIds.value.length && displayedUnifiedEntries.value.every(entry => !entry.order || selectedOrderNos.value.includes(entry.order.id)))

  const selectedSubmittableOrderCount = computed(() => canIssuePurchaseOrders.value ? selectedOrders.value.filter(awaitingSupplierSubmission).length : 0)

  const selectedOrdersCanCancel = computed(() => selectionComplete.value && unifiedSelectionCount.value > 0 && unifiedSelectionCount.value <= 100
    && selectedUnifiedEntries.value.every(entry => canCancelUnreceivedOrder(entry.order.order_no)))

  const selectedOrdersCanDelete = computed(() => apiConnected.value && canDeleteOrders.value && selectionComplete.value && unifiedSelectionCount.value > 0 && unifiedSelectionCount.value <= 100
    && selectedUnifiedEntries.value.every(entry => responsibleForCustomer(entry.order.customer_code) && entry.order.can_delete === true))

  function openBulkDeleteOrders() {
    if (!selectedOrdersCanDelete.value) return
    deleteOrderTarget.value = null; deleteOrderTargets.value = [...selectedOrders.value]; deleteOrderReason.value = '订单录入有误'
  }

  const orderedVisibleOrders = computed(() => [...visibleOrders.value].sort((left, right) => {
    if (orderSort.value === 'DUE_DESC') return right.dueDate.localeCompare(left.dueDate) || left.id.localeCompare(right.id)
    if (orderSort.value === 'ORDER_DESC') return right.orderDate.localeCompare(left.orderDate) || right.id.localeCompare(left.id)
    const leftReminder = orderDueReminder(left)
    const rightReminder = orderDueReminder(right)
    return leftReminder.priority - rightReminder.priority
      || left.dueDate.localeCompare(right.dueDate)
      || left.id.localeCompare(right.id)
  }))

  const displayedUnifiedEntries = computed(() => {
    const regular = new Map(orderedVisibleOrders.value.map(row => [row.id, row]))
    return unifiedEntries.value.map(entry => ({ special: entry.special, order: entry.order ? regular.get(entry.order.order_no) : undefined })).filter(entry => entry.special || entry.order)
  })

  const orderReadPending = computed(() => backendLoading.value && !displayedUnifiedEntries.value.length && !pageReadErrors.value['订单台账'])

  const orderDueSummary = computed(() => apiConnected.value && activeTab.value === 'orders' ? { ...orderStatistics.value, upcoming: upcomingOrderCount.value } : visibleOrders.value.reduce((summary, order) => {
    const level = orderDueReminder(order).level
    if (level === 'OVERDUE') summary.overdue += 1
    if (level === 'TODAY') summary.today += 1
    if (level === 'DUE_SOON') summary.dueSoon += 1
    if (level === 'UPCOMING') summary.upcoming += 1
    return summary
  }, { overdue: 0, today: 0, dueSoon: 0, upcoming: 0 }))

  function orderRowSourceLine(order: CartonOrderRow, material: CartonMaterialLine) {
    return orderRecords.value
      .find((record) => record.order_no === order.id)
      ?.lines.find((line) => line.id === material.id)
  }

  function orderRowMaterialQuantity(order: CartonOrderRow, material: CartonMaterialLine) {
    const sourceLine = orderRowSourceLine(order, material)
    return sourceLine
      ? Number(sourceLine.required_quantity || 0)
      : calculateRequiredQuantity(material.unitsPerCarton, order.orderQuantity)
  }

  function orderRowMaterialReceivedQuantity(order: CartonOrderRow, material: CartonMaterialLine) {
    const sourceLine = orderRowSourceLine(order, material)
    if (sourceLine) return Number(sourceLine.received_quantity || 0)
    return order.status === '已完成' ? orderRowMaterialQuantity(order, material) : 0
  }

  function orderPaperItemQuantity(order: CartonOrderRow) {
    return order.materials
      .reduce((total, material) => total + orderRowMaterialQuantity(order, material), 0)
  }

  function orderPaperItemReceivedQuantity(order: CartonOrderRow) {
    return order.materials
      .reduce((total, material) => total + orderRowMaterialReceivedQuantity(order, material), 0)
  }

  function orderPaperItemRemainingQuantity(order: CartonOrderRow) {
    return Math.max(0, orderPaperItemQuantity(order) - orderPaperItemReceivedQuantity(order))
  }

  function orderPaperItemProgress(order: CartonOrderRow) {
    const required = orderPaperItemQuantity(order)
    if (required <= 0) return 0
    return Math.min(100, Math.round((orderPaperItemReceivedQuantity(order) / required) * 100))
  }

  function orderMaterialBreakdown(order: CartonOrderRow) {
    const grouped = new Map<string, { packagingType: string; quantity: number; unit: string }>()
    for (const material of order.materials) {
      const unit = materialDisplayUnit(material)
      const key = `${material.packagingType}\u0000${unit}`
      const current = grouped.get(key) ?? { packagingType: material.packagingType, quantity: 0, unit }
      current.quantity += orderRowMaterialQuantity(order, material)
      grouped.set(key, current)
    }
    return [...grouped.values()]
  }

  function orderDetailSourceLine(material: CartonMaterialLine) {
    return orderDetailRecord.value?.lines.find((line) => line.id === material.id) ?? null
  }

  function orderDetailRequiredQuantity(material: CartonMaterialLine) {
    const sourceLine = orderDetailSourceLine(material)
    return sourceLine
      ? Number(sourceLine.required_quantity || 0)
      : calculateRequiredQuantity(material.unitsPerCarton, orderDetailRow.value?.orderQuantity ?? 0)
  }

  function orderDetailReceivedQuantity(material: CartonMaterialLine) {
    return Number(orderDetailSourceLine(material)?.received_quantity || 0)
  }

  function orderDetailRemainingQuantity(material: CartonMaterialLine) {
    const sourceLine = orderDetailSourceLine(material)
    return sourceLine
      ? Number(sourceLine.remaining_quantity || 0)
      : Math.max(0, orderDetailRequiredQuantity(material) - orderDetailReceivedQuantity(material))
  }

  function orderDetailProgress(material: CartonMaterialLine) {
    const required = orderDetailRequiredQuantity(material)
    if (required <= 0) return 0
    return Math.min(100, Math.round((orderDetailReceivedQuantity(material) / required) * 100))
  }

  function toggleVisibleOrders(selected: boolean) {
    const visibleOrderNos = displayedUnifiedEntries.value.flatMap(entry => entry.order ? [entry.order.id] : [])
    selectedOrderNos.value = selected
      ? [...new Set([...selectedOrderNos.value, ...visibleOrderNos])]
      : selectedOrderNos.value.filter((orderNo) => !visibleOrderNos.includes(orderNo))
  }

  return {
    selectedOrders, selectedUnifiedEntries, unifiedSelectionCount,
    selectionComplete, batchAppendSelection, canBatchAppend, selectedUnifiedSummary,
    visibleUnifiedIds, toggleLedgerSelection, ledgerSplitChildren, ledgerDisplayRows, splitChildRow,
    ledgerRow, allVisibleOrdersSelected, selectedSubmittableOrderCount, selectedOrdersCanCancel,
    selectedOrdersCanDelete, openBulkDeleteOrders, displayedUnifiedEntries, orderReadPending,
    orderDueSummary, orderRowMaterialQuantity, orderRowMaterialReceivedQuantity,
    orderMaterialBreakdown, orderDetailSourceLine, orderDetailRequiredQuantity,
    orderDetailReceivedQuantity, orderDetailRemainingQuantity, orderDetailProgress,
    toggleVisibleOrders,
  }
}
