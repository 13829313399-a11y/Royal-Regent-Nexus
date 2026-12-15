import { computed, onBeforeUnmount, ref, watch, type Ref } from 'vue'
import { cartonProcurementApi, type CartonInventoryBalanceResponse, type CartonOrderResponse } from '@/api/cartonProcurement'
import type { ProductionFactoryContextId } from '@/data/enterpriseMock'
import { getApiErrorMessage, getApiErrorMessageAsync } from '@/lib/http'
import { createRandomUuid } from '@/lib/randomUuid'
import type { SupplierOrderSource } from './supplierOrderSource'
import type { InventoryBalanceRow } from './useCartonInventoryWorkspace'
import { downloadWorkbook } from './useSupplierPurchaseDocuments'

type ReadRef<T> = Readonly<Ref<T>>

interface OrderLifecycleOptions {
  viewerKey: ReadRef<string>
  selectedFactoryId: ReadRef<ProductionFactoryContextId>
  apiConnected: ReadRef<boolean>
  canIssuePurchaseOrders: ReadRef<boolean>
  canDeleteOrders: ReadRef<boolean>
  canWriteCartonInventory: ReadRef<boolean>
  canReviewSupplierDeliveries: ReadRef<boolean>
  orderRecords: Ref<CartonOrderResponse[]>
  localInventoryBalances: readonly InventoryBalanceRow[]
  selectedOrderNos: Ref<string[]>
  selection: {
    selectedOrders: () => CartonOrderResponse[]
    selectedSubmittableOrderCount: () => number
    selectedOrdersCanCancel: () => boolean
  }
  openOrderMoreMenu: Ref<string>
  actionMessage: Ref<string>
  showOrderModal: Ref<boolean>
  supplierOrderSource: ReadRef<SupplierOrderSource | null>
  responsibleForOrder: (orderNo: string) => boolean
  responsibleForCustomer: (customerCode: string) => boolean
  rawOrderStatus: (orderNo: string) => string
  pendingReceiptQuantity: (orderLineId: string) => number
  clearActionNotice: () => void
  reportActionFailure: (message: string, tone?: 'error' | 'warning') => void
  syncLedgerRows: () => void
  applyInventoryBalances: (balances: CartonInventoryBalanceResponse[]) => void
  openRegularReturn: (orderNo: string) => void
  refreshMaster: () => Promise<void>
  replaceOrderState: (order: CartonOrderResponse) => void
  refreshAfterSavedAction: (message: string, factoryId: ProductionFactoryContextId) => Promise<{ success: boolean; error: string } | undefined>
  getOrderFormGeneration: () => number
  finishSupplierOrderSource: (source: SupplierOrderSource, order: CartonOrderResponse) => Promise<void>
}

export function awaitingSupplierSubmission(order: Pick<CartonOrderResponse, 'order_kind' | 'status'>) {
  if (order.order_kind === 'SAMPLE' || order.order_kind === 'WORKSHOP_MISC') return order.status === 'DRAFT'
  return order.status === 'CONFIRMED'
}

export function useCartonOrderLifecycle({
  viewerKey, selectedFactoryId, apiConnected, canIssuePurchaseOrders, canDeleteOrders,
  canWriteCartonInventory, canReviewSupplierDeliveries, orderRecords, localInventoryBalances,
  selectedOrderNos, selection, openOrderMoreMenu, actionMessage,
  showOrderModal, supplierOrderSource, responsibleForOrder, responsibleForCustomer, rawOrderStatus,
  pendingReceiptQuantity, clearActionNotice, reportActionFailure, syncLedgerRows,
  applyInventoryBalances, openRegularReturn, refreshMaster, replaceOrderState,
  refreshAfterSavedAction, getOrderFormGeneration, finishSupplierOrderSource,
}: OrderLifecycleOptions) {
  const deleteOrderTarget = ref<CartonOrderResponse | null>(null)
  const deleteOrderTargets = ref<CartonOrderResponse[]>([])
  const deleteOrderReason = ref('订单录入有误')
  const deletingOrders = ref(false)

  const replenishTarget = ref<CartonOrderResponse | null>(null)
  const replenishResponsibility = ref<'' | 'OWN' | 'SUPPLIER'>('')
  const replenishReason = ref('')
  const replenishQuantities = ref<Record<string, number | string>>({})
  const replenishing = ref(false)
  const replenishError = ref('')

  const submitSupplierOrderNo = ref('')
  const bulkSubmitSupplierOrderNos = ref<string[]>([])
  const submittingSupplierOrder = ref(false)
  let sendGeneration = 0
  watch([selectedFactoryId, viewerKey], () => {
    sendGeneration++
    submitSupplierOrderNo.value = ''
    bulkSubmitSupplierOrderNos.value = []
    submittingSupplierOrder.value = false
  }, { flush: 'sync' })
  onBeforeUnmount(() => { sendGeneration++ })
  const cancelOrderNo = ref('')

  const cancelOrderReason = ref('')

  const cancellingOrder = ref(false)

  const undoOrder = ref<CartonOrderResponse | null>(null)
  const undoIssue = ref('')
  const undoReason = ref('')
  const undoBusy = ref(false)
  let undoRequestId = ''

  function canCancelUnreceivedOrder(orderNo: string) {
    const order = orderRecords.value.find(item => item.order_no === orderNo)
    return Boolean(order && canIssuePurchaseOrders.value && responsibleForOrder(orderNo)
      && ['CONFIRMED', 'PENDING_SUPPLIER'].includes(order.status)
      && order.lines.every(line => Number(line.received_quantity || 0) === 0 && pendingReceiptQuantity(line.id) === 0))
  }

  const replenishPositions = computed(() => {
    const ids = new Set(replenishTarget.value?.lines.map(line => line.id) || [])
    return localInventoryBalances.filter(row => row.orderLineId && ids.has(row.orderLineId) && row.balance > 0 && row.locationId)
  })
  function canReplenishOrder(orderNo: string) {
    return responsibleForOrder(orderNo) && canIssuePurchaseOrders.value && canWriteCartonInventory.value
      && ['PARTIALLY_RECEIVED', 'COMPLETED'].includes(rawOrderStatus(orderNo))
  }
  async function openReplenishOrder(orderNo: string) {
    if (!canReplenishOrder(orderNo)) return
    replenishTarget.value = orderRecords.value.find(row => row.order_no === orderNo) || null
    replenishResponsibility.value = ''; replenishReason.value = ''; replenishQuantities.value = {}; replenishError.value = ''
    const factory = selectedFactoryId.value
    try {
      const balances = await cartonProcurementApi.listInventoryBalances(factory)
      if (factory === selectedFactoryId.value && replenishTarget.value?.order_no === orderNo) {
        applyInventoryBalances(balances)
      }
    } catch (error) {
      if (factory === selectedFactoryId.value && replenishTarget.value?.order_no === orderNo) replenishError.value = `库存读取失败：${getApiErrorMessage(error)}`
    }
  }
  async function submitReplenishment() {
    const order = replenishTarget.value
    if (!order || replenishing.value || !apiConnected.value) return
    if (!replenishResponsibility.value) { replenishError.value = '请选择责任方：我方问题或供应商问题。'; return }
    const positions = replenishPositions.value.filter(row => Number(replenishQuantities.value[row.id]) > 0)
    if (!positions.length || replenishPositions.value.some(row => {
      const value = Number(replenishQuantities.value[row.id] || 0)
      return !Number.isFinite(value) || value < 0 || value > row.balance
    })) { replenishError.value = '请填写至少一项补单数量，且不能超过对应仓位库存。'; return }
    const factoryId = selectedFactoryId.value
    replenishing.value = true; replenishError.value = ''
    try {
      const result = await cartonProcurementApi.replenishOrder(factoryId, order, replenishResponsibility.value, replenishReason.value.trim(), positions.map(row => ({
        order_line_id: row.orderLineId!, location_id: row.locationId!, quantity: Number(replenishQuantities.value[row.id]),
      })))
      if (selectedFactoryId.value !== factoryId) return
      replenishTarget.value = null
      await refreshAfterSavedAction(`补单 ${result.issue.document_no} 已生成并自动出库；原订单数量不变，补货到仓后在收料入库登记。采购单中可下载补单。`, factoryId)
    } catch (error) {
      if (selectedFactoryId.value === factoryId) {
        if (replenishTarget.value) replenishError.value = getApiErrorMessage(error)
        else reportActionFailure(`补单已提交，列表刷新失败：${getApiErrorMessage(error)}。请点击刷新；不要重复下单。`, 'warning')
      }
    } finally { replenishing.value = false }
  }

  function canDeleteOrder(orderNo: string) {
    return responsibleForOrder(orderNo) && canDeleteOrders.value && orderRecords.value.find(order => order.order_no === orderNo)?.can_delete === true
  }

  function showDeleteOrder(orderNo: string) {
    const order = orderRecords.value.find(item => item.order_no === orderNo)
    return !!order && ['DRAFT', 'CONFIRMED', 'CANCELLED'].includes(order.status) && canDeleteOrder(orderNo)
  }

  function orderDeleteHint(orderNo: string) {
    if (!responsibleForOrder(orderNo)) return '未获授权操作该客户，不能删除此订单'
    return orderRecords.value.find(order => order.order_no === orderNo)?.deletion_block_reason
      || '主管或仓管可在客户授权范围内删除符合条件的订单，删除前需确认原因'
  }

  function openDeleteOrder(orderNo: string) {
    if (!apiConnected.value || !canDeleteOrder(orderNo) || deletingOrders.value) return
    openOrderMoreMenu.value = ''
    deleteOrderTargets.value = []
    deleteOrderReason.value = '订单录入有误'
    deleteOrderTarget.value = orderRecords.value.find(order => order.order_no === orderNo) || null
  }

  async function deleteOrder() {
    const orders = deleteOrderTarget.value ? [deleteOrderTarget.value] : deleteOrderTargets.value
    if (!apiConnected.value || !orders.length || !canDeleteOrders.value || deletingOrders.value || deleteOrderReason.value.trim().length < 4) return
    if (!orders.every(order => canDeleteOrder(order.order_no))) {
      reportActionFailure('所选订单的客户授权或可删除状态已变化，请刷新后重试。')
      return
    }
    const factoryId = selectedFactoryId.value
    deletingOrders.value = true
    try {
      if (deleteOrderTarget.value) await cartonProcurementApi.deleteOrder(factoryId, orders[0]!, deleteOrderReason.value.trim())
      else await cartonProcurementApi.bulkDeleteOrders(factoryId, orders, deleteOrderReason.value.trim())
      if (selectedFactoryId.value !== factoryId) return
      deleteOrderTarget.value = null
      deleteOrderTargets.value = []
      selectedOrderNos.value = selectedOrderNos.value.filter(id => !orders.some(order => order.order_no === id))
      orderRecords.value = orderRecords.value.filter(order => !orders.some(deleted => deleted.id === order.id))
      syncLedgerRows()
      await refreshAfterSavedAction(`${orders.length} 张订单已删除，删除前明细已保留在操作日志。`, factoryId)
    } catch (error) {
      if (selectedFactoryId.value === factoryId) reportActionFailure(`订单未删除：${getApiErrorMessage(error)}`)
    } finally { deletingOrders.value = false }
  }

  function canReturnOrder(orderNo: string) {
    return canIssuePurchaseOrders.value && canWriteCartonInventory.value && responsibleForOrder(orderNo)
      && ['PARTIALLY_RECEIVED', 'COMPLETED'].includes(rawOrderStatus(orderNo))
  }

  function openSubmitSupplierOrder(orderNo: string) {
    const order = orderRecords.value.find((item) => item.order_no === orderNo)
    if (!canIssuePurchaseOrders.value || !order || !awaitingSupplierSubmission(order)) {
      reportActionFailure('只有待发送且尚未确认的订单可以执行此操作。')
      return
    }
    bulkSubmitSupplierOrderNos.value = []
    submitSupplierOrderNo.value = orderNo
  }

  function openBulkSubmitSupplierOrders() {
    if (selection.selectedOrders().some(order => !responsibleForCustomer(order.customer_code))) { reportActionFailure('所选订单包含未分配给你的客户，请重新勾选。'); return }
    if (!selection.selectedOrders().length) {
      reportActionFailure('请先勾选需要确认并锁定的订单。')
      return
    }
    if (!selection.selectedSubmittableOrderCount()) {
      reportActionFailure('所选订单中没有“待发送”订单。')
      return
    }
    submitSupplierOrderNo.value = ''
    bulkSubmitSupplierOrderNos.value = selection.selectedOrders().map((order) => order.order_no)
  }

  function closeSubmitSupplierDialog() {
    submitSupplierOrderNo.value = ''
    bulkSubmitSupplierOrderNos.value = []
    if (supplierOrderSource.value?.createdOrderNo && !submittingSupplierOrder.value) showOrderModal.value = true
  }

  async function confirmSubmitSupplierOrder() {
    if (!apiConnected.value || !canIssuePurchaseOrders.value || submittingSupplierOrder.value) return
    const generation = sendGeneration
    const current = () => generation === sendGeneration
    clearActionNotice()
    if (bulkSubmitSupplierOrderNos.value.length) {
      const selected = orderRecords.value.filter((order) => bulkSubmitSupplierOrderNos.value.includes(order.order_no))
      const pending = selected.filter(awaitingSupplierSubmission)
      if (!pending.length) {
        reportActionFailure('所选订单状态已变化，请刷新后重试。')
        closeSubmitSupplierDialog()
        return
      }
      submittingSupplierOrder.value = true
      const factoryId = selectedFactoryId.value
      try {
        const savedOrders = await cartonProcurementApi.bulkSubmitOrdersToSupplier(factoryId, pending)
        if (!current()) return
        savedOrders.forEach(order => replaceOrderState(order))
        const submittedOrderNos = new Set(savedOrders.map((order) => order.order_no))
        selectedOrderNos.value = selectedOrderNos.value.filter((orderNo) => !submittedOrderNos.has(orderNo))
        const skippedCount = selected.length - savedOrders.length
        closeSubmitSupplierDialog()
        const batches = new Map<string, NonNullable<CartonOrderResponse['purchase_order_batch']>>()
        for (const saved of savedOrders) {
          if (saved.purchase_order_batch) batches.set(saved.purchase_order_batch.id, saved.purchase_order_batch)
        }
        const singleCount = savedOrders.filter(saved => !saved.purchase_order_batch).length
        const documentMessage = batches.size
          ? (singleCount ? `生成 ${batches.size + singleCount} 张采购单，其中 ${batches.size} 张为合并采购单` : `合并为 ${batches.size} 张采购单`)
          : '首次采购单已自动生成'
        const confirmedMessage = `已确认并锁定 ${savedOrders.length} 张订单，${documentMessage}${batches.size ? '并生成' : ''}到供应商协同${skippedCount ? `；跳过 ${skippedCount} 张非待发送订单` : ''}。`
        actionMessage.value = confirmedMessage
        void refreshMaster()
        const refreshWarning = ''
        if (batches.size) {
          try {
            for (const batch of batches.values()) {
              const blob = await cartonProcurementApi.downloadPurchaseOrderBatch(factoryId, batch.id)
              if (!current()) return
              downloadWorkbook(blob, `${batch.document_no}_合并采购单.xlsx`)
            }
            actionMessage.value = `${confirmedMessage}合并采购单已下载，可从采购单历史重新下载。${refreshWarning}`
          } catch (error) {
            const reason = await getApiErrorMessageAsync(error)
            if (current()) reportActionFailure(`${confirmedMessage}合并单下载失败：${reason}，可从采购单历史重试。${refreshWarning}`, 'warning')
          }
        }
      } catch (error) {
        if (current()) reportActionFailure(`批量确认锁定失败：${getApiErrorMessage(error)}`)
      } finally {
        if (current()) submittingSupplierOrder.value = false
      }
      return
    }

    let order = orderRecords.value.find((item) => item.order_no === submitSupplierOrderNo.value)
    const source = supplierOrderSource.value?.createdOrderNo === order?.order_no ? supplierOrderSource.value : null
    if (!order || (!awaitingSupplierSubmission(order) && !source)) {
      reportActionFailure('订单状态已变化，请刷新后重试。')
      closeSubmitSupplierDialog()
      return
    }
    submittingSupplierOrder.value = true
    const factoryId = selectedFactoryId.value
    const confirmationGeneration = getOrderFormGeneration()
    let confirmedOrderNo = ''
    try {
      if (source) {
        if (!canReviewSupplierDeliveries.value || source.factoryId !== factoryId) throw new Error('当前厂区或供应商收料权限已变化')
        const fresh = (await cartonProcurementApi.selectedOrders(factoryId, [order.order_no])).find(item => item.order_no === order!.order_no)
        if (!current() || confirmationGeneration !== getOrderFormGeneration()
          || supplierOrderSource.value?.sourceLineId !== source.sourceLineId) return
        if (!fresh) throw new Error('已创建订单未能重新核实，请查台账，勿重新创建')
        order = fresh
        replaceOrderState(fresh)
        if (['PENDING_SUPPLIER', 'PARTIALLY_RECEIVED'].includes(fresh.status)) {
          confirmedOrderNo = fresh.order_no
          closeSubmitSupplierDialog()
          await finishSupplierOrderSource(source, fresh)
          return
        }
        if (!awaitingSupplierSubmission(fresh)) throw new Error('已创建订单的当前状态不允许锁定或关联，请核对原单')
      }
      const saved = await cartonProcurementApi.submitOrderToSupplier(factoryId, order)
      confirmedOrderNo = saved.order_no
      if (!current() || source && (confirmationGeneration !== getOrderFormGeneration()
        || supplierOrderSource.value?.sourceLineId !== source.sourceLineId)) return
      replaceOrderState(saved)
      closeSubmitSupplierDialog()
      actionMessage.value = `订单 ${saved.order_no} 已确认并锁定，首次采购单已自动生成到供应商协同；有权限的仓管或主管可追加或减单。`
      if (source) await finishSupplierOrderSource(source, saved)
      if (!current() || source && confirmationGeneration !== getOrderFormGeneration()) return
      void refreshMaster()
    } catch (error) {
      if (!current() || source && confirmationGeneration !== getOrderFormGeneration()) return
      reportActionFailure(confirmedOrderNo
        ? `订单 ${confirmedOrderNo} 已确认并锁定，采购单已生成；${source ? '后续关联或页面恢复' : '操作日志刷新'}失败：${getApiErrorMessage(error)}。请刷新后查看，勿重复下单。`
        : `确认锁定失败：${getApiErrorMessage(error)}`, confirmedOrderNo ? 'warning' : 'error')
    } finally {
      if (current() && (!source || confirmationGeneration === getOrderFormGeneration())) submittingSupplierOrder.value = false
    }
  }

  function openOrderStockReturn(orderNo: string) {
    if (!canReturnOrder(orderNo)) {
      reportActionFailure('当前订单状态或权限不允许退货，请刷新核对。')
      return
    }
    openRegularReturn(orderNo)
  }

  function openCancelOrder(orderNo: string) {
    if (!canCancelUnreceivedOrder(orderNo)) {
      reportActionFailure('当前订单状态或权限不允许取消，请刷新核对。')
      return
    }
    cancelOrderNo.value = orderNo
    cancelOrderReason.value = ''
  }

  async function confirmCancelOrder() {
    if (!apiConnected.value) return
    clearActionNotice()
    const factoryId = selectedFactoryId.value
    const isBulk = cancelOrderNo.value === '__BULK__'
    const orders = isBulk
      ? selection.selectedOrders()
      : orderRecords.value.filter((item) => item.order_no === cancelOrderNo.value)
    if (!orders.every(order => canCancelUnreceivedOrder(order.order_no))) {
      reportActionFailure('订单状态、客户授权或库存操作权限已变化，请刷新后重试。')
      return
    }
    if (!orders.length) {
      reportActionFailure('未找到需要取消的正式订单，请刷新后重试。')
      return
    }
    cancellingOrder.value = true
    try {
      const cancelledOrders = isBulk
        ? await cartonProcurementApi.bulkCancelOrders(factoryId, orders, cancelOrderReason.value.trim())
        : [await cartonProcurementApi.cancelOrder(factoryId, orders[0], cancelOrderReason.value.trim())]
      if (factoryId !== selectedFactoryId.value) return
      cancelledOrders.forEach(order => replaceOrderState(order))
      cancelOrderNo.value = ''
      cancelOrderReason.value = ''
      selectedOrderNos.value = selectedOrderNos.value.filter((orderNo) =>
        !cancelledOrders.some((order) => order.order_no === orderNo),
      )
      const message = isBulk
        ? `已批量取消 ${cancelledOrders.length} 张尚未发生收发的订单，并保留审计记录。`
        : `正式纸箱订单 ${cancelledOrders[0].order_no} 已取消并保留审计记录。`
      await refreshAfterSavedAction(message, factoryId)
    } catch (error) {
      if (factoryId === selectedFactoryId.value) reportActionFailure(`订单取消失败：${getApiErrorMessage(error)}`)
    } finally {
      cancellingOrder.value = false
    }
  }

  function openBulkCancelOrders() {
    if (!selection.selectedOrdersCanCancel()) {
      actionMessage.value = selection.selectedOrders().length
        ? '批量取消只允许选择尚无收料及在途送货的订单；已发布订单须由供应商确认收到停止通知。'
        : '请先勾选需要批量取消的订单。'
      return
    }
    cancelOrderNo.value = '__BULK__'
    cancelOrderReason.value = ''
  }

  function openUndoReplenishment(number: string) {
    const order = orderRecords.value.find(item => item.order_no === number)
    if (!order?.undoable_replenishments?.length || !canIssuePurchaseOrders.value || !canWriteCartonInventory.value || !responsibleForOrder(number)) return
    undoOrder.value = order
    undoIssue.value = order.undoable_replenishments[0]!.issue_id
    undoReason.value = ''
    undoRequestId = createRandomUuid()
    openOrderMoreMenu.value = ''
  }
  async function confirmUndoReplenishment() {
    const order = undoOrder.value
    if (!apiConnected.value || !order || undoBusy.value || order.factory_id !== selectedFactoryId.value
      || !canIssuePurchaseOrders.value || !canWriteCartonInventory.value || !responsibleForOrder(order.order_no)) return
    undoBusy.value = true
    try {
      await cartonProcurementApi.undoReplenishment(order, undoIssue.value, undoReason.value.trim(), undoRequestId)
      undoOrder.value = null
      await refreshAfterSavedAction('补单已撤销，原坏损库存已回补，已通知东康停供。', order.factory_id)
    } catch (error) { reportActionFailure(getApiErrorMessage(error)) }
    finally { undoBusy.value = false }
  }

  return {
    deleteOrderTarget, deleteOrderTargets, deleteOrderReason, deletingOrders, replenishTarget,
    replenishResponsibility, replenishReason, replenishQuantities, replenishing, replenishError,
    submitSupplierOrderNo, bulkSubmitSupplierOrderNos, submittingSupplierOrder, cancelOrderNo,
    cancelOrderReason, cancellingOrder, canCancelUnreceivedOrder, replenishPositions,
    canReplenishOrder, openReplenishOrder, submitReplenishment, canDeleteOrder, showDeleteOrder,
    orderDeleteHint, openDeleteOrder, deleteOrder, canReturnOrder, openSubmitSupplierOrder,
    openBulkSubmitSupplierOrders, closeSubmitSupplierDialog, confirmSubmitSupplierOrder,
    openOrderStockReturn, openCancelOrder, confirmCancelOrder, openBulkCancelOrders, undoOrder,
    undoIssue, undoReason, undoBusy, openUndoReplenishment, confirmUndoReplenishment,
  }
}
