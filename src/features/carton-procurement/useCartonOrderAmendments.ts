import { computed, reactive, ref, type Ref } from 'vue'
import { cartonProcurementApi, type CartonOrderResponse } from '@/api/cartonProcurement'
import type { ProductionFactoryContextId } from '@/data/enterpriseMock'
import { getApiErrorMessage } from '@/lib/http'
import { DEFAULT_CARTON_SAFETY_LEAD_DAYS, derivePlanDueDate, safetyLeadWarning } from './orderDueDates'

interface OrderAmendmentOptions {
  selectedFactoryId: Readonly<Ref<ProductionFactoryContextId>>
  orderRecords: Readonly<Ref<CartonOrderResponse[]>>
  apiConnected: Readonly<Ref<boolean>>
  canIssuePurchaseOrders: Readonly<Ref<boolean>>
  canAdjustSubmittedOrders: Readonly<Ref<boolean>>
  openOrderMoreMenu: Ref<string>
  responsibleForOrder: (orderNo: string) => boolean
  pendingReceiptQuantity: (lineId: string) => number
  formatNumber: (value: number) => string
  clearActionNotice: () => void
  reportActionFailure: (message: string, tone?: 'error' | 'warning') => void
  replaceOrderState: (order: CartonOrderResponse) => void
  refreshAfterSavedAction: (message: string, factoryId: ProductionFactoryContextId) => Promise<{ success: boolean; error: string } | undefined>
}

export function useCartonOrderAmendments({
  selectedFactoryId, orderRecords, apiConnected, canIssuePurchaseOrders, canAdjustSubmittedOrders,
  openOrderMoreMenu, responsibleForOrder, pendingReceiptQuantity, formatNumber, clearActionNotice,
  reportActionFailure, replaceOrderState, refreshAfterSavedAction,
}: OrderAmendmentOptions) {
  const dateAdjustmentOrder = ref<CartonOrderResponse | null>(null)
  const dateAdjustmentCustomerDue = ref('')
  const dateAdjustmentDue = ref('')
  const dateAdjustmentReason = ref('客户调整交期')
  const dateAdjustmentBusy = ref(false)
  const dateAdjustmentManualPlan = computed(() => Boolean(dateAdjustmentOrder.value
    && (dateAdjustmentOrder.value.quantity_basis === 'EXPLICIT'
      || (!dateAdjustmentOrder.value.customer_due_date && !dateAdjustmentCustomerDue.value))))
  const dateAdjustmentPlan = computed(() => {
    const order = dateAdjustmentOrder.value
    return !order ? '' : dateAdjustmentManualPlan.value ? dateAdjustmentDue.value
      : dateAdjustmentCustomerDue.value ? derivePlanDueDate(order.order_date, dateAdjustmentCustomerDue.value,
        order.safety_lead_days ?? DEFAULT_CARTON_SAFETY_LEAD_DAYS) : order.due_date
  })

  const appendOrderNo = ref('')
  const appendOrderQuantity = ref(0)
  const appendLineTargets = reactive<Record<string, number | string>>({})
  const reduceLineTargets = reactive<Record<string, number | string>>({})
  const DEFAULT_APPEND_ORDER_REASON = '客人追加订单'
  const DEFAULT_REDUCE_ORDER_REASON = '客人退单'
  const appendOrderReason = ref(DEFAULT_APPEND_ORDER_REASON)
  const appendOrderCustomerDueDate = ref('')
  const appendOrderDueDate = ref('')
  const appendingOrder = ref(false)
  const reduceOrderNo = ref('')
  const reduceOrderQuantity = ref(0)
  const reduceOrderReason = ref(DEFAULT_REDUCE_ORDER_REASON)
  const reducingOrder = ref(false)

  const appendByPaper = ref(false), reduceByPaper = ref(false)

  const appendingOrderRecord = computed(() =>
    orderRecords.value.find((order) => order.order_no === appendOrderNo.value) ?? null,
  )

  const appendLeadDays = computed(() => appendingOrderRecord.value?.safety_lead_days ?? DEFAULT_CARTON_SAFETY_LEAD_DAYS)

  const calculatedAppendOrderDueDate = computed(() =>
    appendOrderCustomerDueDate.value && appendingOrderRecord.value && appendingOrderRecord.value.quantity_basis !== 'EXPLICIT'
      ? derivePlanDueDate(appendingOrderRecord.value.order_date, appendOrderCustomerDueDate.value, appendLeadDays.value)
      : appendOrderDueDate.value,
  )
  const appendSafetyLeadWarning = computed(() =>
    appendingOrderRecord.value?.quantity_basis === 'EXPLICIT' ? '' : safetyLeadWarning(
      appendingOrderRecord.value?.order_date ?? '',
      appendOrderCustomerDueDate.value, appendLeadDays.value,
    ),
  )
  const appendOrderGuidance = computed(() => {
    if (appendingOrderRecord.value?.status === 'COMPLETED') {
      return '该订单已经全部到货；追加后会自动恢复为“部分到货”，新增差额可继续登记入库。'
    }
    if (appendingOrderRecord.value?.status === 'PARTIALLY_RECEIVED') {
      return '该订单已有入库记录；追加只增加需求量，不修改既有入库流水，追加后仍为“部分到货”。'
    }
    if (appendingOrderRecord.value?.quantity_basis === 'EXPLICIT') return '逐纸品填写追加后的总需求，产品数量保持原记录；采购单只生成本次增加的纸品差额。'
    return '系统会沿用原订单纸品规则重新计算需求量，并生成追加订单复核提醒和操作记录。'
  })
  const reducingOrderRecord = computed(() =>
    orderRecords.value.find((order) => order.order_no === reduceOrderNo.value) ?? null,
  )

  const reduceOrderMaximumQuantity = computed(() => (
    reducingOrderRecord.value ? maximumReducibleProductQuantity(reducingOrderRecord.value) : 0
  ))
  const reduceOrderRemainingQuantity = computed(() => Math.max(
    0,
    Number(reducingOrderRecord.value?.product_order_quantity ?? 0) - Number(reduceOrderQuantity.value || 0),
  ))

  const rushDialogOrder = ref<CartonOrderResponse | null>(null)
  const rushDialogReason = ref('')
  const rushDialogBusy = ref(false)
  function canManageRush(orderNo: string) {
    const status = rawOrderStatus(orderNo)
    return canIssuePurchaseOrders.value && Boolean(status) && !['COMPLETED', 'CANCELLED'].includes(status!)
  }
  function openRushDialog(orderNo: string) {
    const order = orderRecords.value.find(item => item.order_no === orderNo)
    if (!order || !canManageRush(orderNo)) return
    rushDialogOrder.value = order
    rushDialogReason.value = order.rush_reason || ''
  }
  async function saveRush() {
    const order = rushDialogOrder.value
    if (!order || rushDialogBusy.value || !canManageRush(order.order_no)) return
    rushDialogBusy.value = true
    try {
      const next = !order.rush
      await cartonProcurementApi.setOrderRush(selectedFactoryId.value, order.order_no, next, rushDialogReason.value.trim())
      rushDialogOrder.value = null
      await refreshAfterSavedAction(`订单 ${order.order_no} ${next ? '已发出催货提醒，供应商会在订单页优先看到' : '已取消催货标记'}。`, selectedFactoryId.value)
    } catch (error) {
      reportActionFailure(`催货标记保存失败：${getApiErrorMessage(error)}`)
    } finally {
      rushDialogBusy.value = false
    }
  }

  function rawOrderStatus(orderNo: string) {
    return orderRecords.value.find((order) => order.order_no === orderNo)?.status ?? ''
  }

  function canAppendOrder(orderNo: string) {
    const status = rawOrderStatus(orderNo)
    return responsibleForOrder(orderNo) && (['DRAFT', 'CONFIRMED'].includes(status) ? canIssuePurchaseOrders.value
      : ['PENDING_SUPPLIER', 'PARTIALLY_RECEIVED', 'COMPLETED'].includes(status) && canAdjustSubmittedOrders.value)
  }

  function canAdjustOrderDates(orderNo: string) {
    const status = rawOrderStatus(orderNo)
    return canIssuePurchaseOrders.value && responsibleForOrder(orderNo) && (status === 'CONFIRMED' ? true
      : ['PENDING_SUPPLIER', 'PARTIALLY_RECEIVED'].includes(status) && canAdjustSubmittedOrders.value)
  }

  function openDateAdjustment(orderNo: string) {
    if (!canAdjustOrderDates(orderNo)) return
    const order = orderRecords.value.find(row => row.order_no === orderNo)
    if (!order) return
    dateAdjustmentOrder.value = order
    dateAdjustmentCustomerDue.value = order.customer_due_date || ''
    dateAdjustmentDue.value = order.due_date
    dateAdjustmentReason.value = '客户调整交期'
    openOrderMoreMenu.value = ''
  }

  async function confirmDateAdjustment() {
    const order = dateAdjustmentOrder.value
    if (!order || dateAdjustmentBusy.value) return
    const factory = selectedFactoryId.value
    if (order.factory_id !== factory || !canAdjustOrderDates(order.order_no)) return
    if (dateAdjustmentCustomerDue.value === (order.customer_due_date || '') && dateAdjustmentPlan.value === order.due_date) {
      reportActionFailure('交期没有变化，请修改日期后再保存。'); return
    }
    dateAdjustmentBusy.value = true
    let saved = false
    try {
      const updated = await cartonProcurementApi.adjustOrderDates(factory, order, dateAdjustmentReason.value.trim(),
        dateAdjustmentCustomerDue.value, dateAdjustmentManualPlan.value ? dateAdjustmentDue.value : undefined)
      saved = true
      if (factory !== selectedFactoryId.value || dateAdjustmentOrder.value !== order) return
      replaceOrderState(updated)
      dateAdjustmentOrder.value = null
      await refreshAfterSavedAction(`订单 ${updated.order_no} 交期已更新；数量保持原值。${order.status === 'CONFIRMED' ? '' : '请在采购单中生成交期变更单，由供应商重新确认。'}`, factory)
    } catch (error) {
      if (factory === selectedFactoryId.value) reportActionFailure(saved
        ? `交期已保存，页面刷新失败：${getApiErrorMessage(error)}。请刷新查看。`
        : `交期调整失败：${getApiErrorMessage(error)}`, saved ? 'warning' : 'error')
    } finally { dateAdjustmentBusy.value = false }
  }

  function maximumReducibleProductQuantity(order: CartonOrderResponse) {
    if (order.quantity_basis === 'EXPLICIT') return order.lines.reduce((sum, line) => sum + Math.max(0, Number(line.maximum_reducible_quantity ?? Number(line.required_quantity) - Number(line.received_quantity) - pendingReceiptQuantity(line.id))), 0)
    if (order.maximum_reducible_quantity !== undefined) {
      return Math.max(0, Number(order.maximum_reducible_quantity))
    }
    const protectedProductQuantity = order.lines.reduce((maximum, line) => {
      const protectedPaperQuantity = Number(line.received_quantity || 0) + pendingReceiptQuantity(line.id)
      if (protectedPaperQuantity <= 0) return maximum
      const unitsPerCarton = Number(line.usage_quantity || 0)
      return Math.max(maximum, protectedPaperQuantity * unitsPerCarton)
    }, 0)
    return Math.max(0, Number(order.product_order_quantity) - protectedProductQuantity)
  }

  function canReduceSubmittedOrder(orderNo: string) {
    const order = orderRecords.value.find((item) => item.order_no === orderNo)
    return Boolean(
      order
      && ['PENDING_SUPPLIER', 'PARTIALLY_RECEIVED'].includes(order.status)
      && responsibleForOrder(orderNo) && canAdjustSubmittedOrders.value
      && (maximumReducibleProductQuantity(order) > 0 || order.lines.some(line => Number(line.maximum_reducible_quantity ?? 0) > 0)),
    )
  }

  function paperProtectedQuantity(line: CartonOrderResponse['lines'][number]) {
    if (line.maximum_reducible_quantity != null) return Math.max(0, Number(line.required_quantity) - Number(line.maximum_reducible_quantity))
    return Number(line.received_quantity) + Number(line.pending_received_quantity ?? pendingReceiptQuantity(line.id))
  }
  function validatePaperTargets(order: CartonOrderResponse, targets: Record<string, number | string>, increasing: boolean) {
    let changed = false
    for (const line of order.lines) {
      const target = targets[line.id], value = Number(target), current = Number(line.required_quantity)
      if (target === '' || target == null || !Number.isFinite(value) || value < 0 || Math.abs(value * 10000 - Math.round(value * 10000)) > 0.00001 || (increasing ? value < current : value > current || value < paperProtectedQuantity(line))) {
        reportActionFailure(increasing ? '请填写每条纸品的调整后需求量，追加不能低于当前需求。' : '减单目标不能超过当前需求，也不能低于已收和待确认数量。')
        return false
      }
      if (value !== current) changed = true
    }
    if (!changed) reportActionFailure('纸品需求数量没有变化。')
    return changed
  }

  function switchQuantityTab(orderNo: string, tab: 'append' | 'reduce') {
    if (!apiConnected.value || appendingOrder.value || reducingOrder.value) return
    if (tab === 'append' && canAppendOrder(orderNo)) {
      reduceOrderNo.value = ''
      openAppendOrder(orderNo)
    } else if (tab === 'reduce' && canReduceSubmittedOrder(orderNo)) {
      appendOrderNo.value = ''
      openReduceOrder(orderNo)
    }
  }

  function openAppendOrder(orderNo: string) {
    const order = orderRecords.value.find((item) => item.order_no === orderNo)
    if (!order || !canAppendOrder(orderNo)) {
      reportActionFailure(['PENDING_SUPPLIER', 'PARTIALLY_RECEIVED', 'COMPLETED'].includes(order?.status ?? '')
        ? '你没有当前厂区已锁定订单的追加权限。'
        : '该订单当前不能追加。')
      return
    }
    appendOrderNo.value = orderNo
    appendOrderQuantity.value = 0
    appendByPaper.value = order.quantity_basis === 'EXPLICIT'
    Object.keys(appendLineTargets).forEach(key => delete appendLineTargets[key])
    order.lines.forEach(line => { appendLineTargets[line.id] = Number(line.required_quantity) })
    appendOrderReason.value = DEFAULT_APPEND_ORDER_REASON
    appendOrderCustomerDueDate.value = order.customer_due_date ?? ''
    appendOrderDueDate.value = order.due_date
  }

  async function confirmAppendOrder() {
    if (!apiConnected.value || !canAppendOrder(appendOrderNo.value)) return
    clearActionNotice()
    const factoryId = selectedFactoryId.value
    const order = orderRecords.value.find((item) => item.order_no === appendOrderNo.value)
    if (!order || (!appendByPaper.value && appendOrderQuantity.value <= 0)) {
      reportActionFailure('追加数量必须大于 0。')
      return
    }
    if (appendOrderCustomerDueDate.value && appendOrderCustomerDueDate.value < order.order_date) {
      reportActionFailure('追加订单的客户交期不能早于原订单的下单日期。')
      return
    }
    if (appendByPaper.value && !validatePaperTargets(order, appendLineTargets, true)) return
    appendingOrder.value = true
    try {
      const wasCompleted = order.status === 'COMPLETED'
      const saved = await cartonProcurementApi.appendOrder(
        factoryId,
        order,
        appendByPaper.value ? null : appendOrderQuantity.value,
        appendOrderReason.value.trim() || DEFAULT_APPEND_ORDER_REASON,
        calculatedAppendOrderDueDate.value,
        appendOrderCustomerDueDate.value,
        ...(appendByPaper.value ? [order.lines.map(line => ({ order_line_id: line.id, required_quantity: Number(appendLineTargets[line.id]) }))] : []),
      )
      if (factoryId !== selectedFactoryId.value) return
      replaceOrderState(saved)
      appendOrderNo.value = ''
      const message = appendByPaper.value ? `订单 ${saved.order_no} 已按逐纸品目标数量追加，新增需求可继续收料。` : wasCompleted
        ? `订单 ${saved.order_no} 已追加 ${formatNumber(appendOrderQuantity.value)} 件，并已恢复为“部分到货”，可继续登记新增数量。`
        : `订单 ${saved.order_no} 已追加 ${formatNumber(appendOrderQuantity.value)} 件，追加订单复核提醒和操作记录已生成。`
      await refreshAfterSavedAction(message, factoryId)
    } catch (error) {
      if (factoryId === selectedFactoryId.value) reportActionFailure(`订单追加失败：${getApiErrorMessage(error)}`)
    } finally {
      appendingOrder.value = false
    }
  }

  function openReduceOrder(orderNo: string) {
    const order = orderRecords.value.find((item) => item.order_no === orderNo)
    if (!order || !canReduceSubmittedOrder(orderNo)) {
      reportActionFailure(['PENDING_SUPPLIER', 'PARTIALLY_RECEIVED'].includes(order?.status ?? '')
        ? '减单需要当前厂区的订单调整权限或订单与库存操作权限，且不能低于已入库及待确认收料数量。'
        : '当前订单状态不能减单。')
      return
    }
    reduceOrderNo.value = orderNo
    reduceOrderQuantity.value = 0
    reduceByPaper.value = order.quantity_basis === 'EXPLICIT'
    Object.keys(reduceLineTargets).forEach(key => delete reduceLineTargets[key])
    order.lines.forEach(line => { reduceLineTargets[line.id] = Number(line.required_quantity) })
    reduceOrderReason.value = DEFAULT_REDUCE_ORDER_REASON
  }

  async function confirmReduceOrder() {
    if (!apiConnected.value || !canReduceSubmittedOrder(reduceOrderNo.value)) return
    clearActionNotice()
    const factoryId = selectedFactoryId.value
    const order = orderRecords.value.find((item) => item.order_no === reduceOrderNo.value)
    const maximumReduction = order ? maximumReducibleProductQuantity(order) : 0
    if (!order || (!reduceByPaper.value && (reduceOrderQuantity.value <= 0 || reduceOrderQuantity.value > maximumReduction))) {
      reportActionFailure(`减单数量必须大于 0，且不能超过可减数量 ${formatNumber(maximumReduction)}。`)
      return
    }
    if (reduceByPaper.value && !validatePaperTargets(order, reduceLineTargets, false)) return
    const reductionQuantity = reduceOrderQuantity.value
    reducingOrder.value = true
    try {
      const wasPartiallyReceived = order.status === 'PARTIALLY_RECEIVED'
      const saved = await cartonProcurementApi.reduceOrder(
        factoryId,
        order,
        reduceByPaper.value ? null : reductionQuantity,
        reduceOrderReason.value.trim() || DEFAULT_REDUCE_ORDER_REASON,
        ...(reduceByPaper.value ? [order.lines.map(line => ({ order_line_id: line.id, required_quantity: Number(reduceLineTargets[line.id]) }))] : []),
      )
      if (factoryId !== selectedFactoryId.value) return
      replaceOrderState(saved)
      reduceOrderNo.value = ''
      const message = saved.status === 'CANCELLED'
        ? `订单 ${saved.order_no} 已减至 0 并转为已取消（退单），操作记录已保存。`
        : wasPartiallyReceived && saved.status === 'COMPLETED'
          ? `订单 ${saved.order_no} 已退掉全部未入库数量，现有入库量已满足调整后订单，状态转为“全部到货”。`
          : reduceByPaper.value ? `订单 ${saved.order_no} 已按逐纸品目标数量减单；已收料及待确认数量保持不变。` : `订单 ${saved.order_no} 已减少 ${formatNumber(reductionQuantity)} 件，纸箱需求量已重新计算并留痕。`
      await refreshAfterSavedAction(message, factoryId)
    } catch (error) {
      if (factoryId === selectedFactoryId.value) reportActionFailure(`订单减单失败：${getApiErrorMessage(error)}`)
    } finally {
      reducingOrder.value = false
    }
  }

  return {
    dateAdjustmentOrder, dateAdjustmentCustomerDue, dateAdjustmentDue, dateAdjustmentReason, dateAdjustmentBusy,
    dateAdjustmentManualPlan, dateAdjustmentPlan, canAdjustOrderDates, openDateAdjustment, confirmDateAdjustment,
    rushDialogOrder, rushDialogReason, rushDialogBusy, canManageRush, openRushDialog, saveRush,
    appendOrderNo, appendOrderQuantity, appendOrderReason, appendOrderCustomerDueDate, appendOrderDueDate,
    appendingOrder, appendingOrderRecord, appendByPaper, appendLineTargets, appendLeadDays,
    calculatedAppendOrderDueDate, appendSafetyLeadWarning, appendOrderGuidance,
    reduceOrderNo, reduceOrderQuantity, reduceOrderReason, reducingOrder, reducingOrderRecord,
    reduceByPaper, reduceLineTargets, reduceOrderMaximumQuantity, reduceOrderRemainingQuantity,
    rawOrderStatus, paperProtectedQuantity, canAppendOrder, canReduceSubmittedOrder, switchQuantityTab,
    openAppendOrder, confirmAppendOrder, openReduceOrder, confirmReduceOrder,
  }
}
