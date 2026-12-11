import { computed, ref, type Ref } from 'vue'
import {
  cartonProcurementApi,
  type CartonOrderResponse,
  type CartonPurchaseOrderContextResponse,
  type CartonPurchaseOrderIssueResponse,
} from '@/api/cartonProcurement'
import type { ProductionFactoryContextId } from '@/data/enterpriseMock'
import { getApiErrorMessage, getApiErrorMessageAsync } from '@/lib/http'

interface PurchaseDocumentOptions {
  selectedFactoryId: Readonly<Ref<ProductionFactoryContextId>>
  activeTab: Readonly<Ref<string>>
  apiConnected: Readonly<Ref<boolean>>
  canIssuePurchaseOrders: Readonly<Ref<boolean>>
  orderRecords: Readonly<Ref<CartonOrderResponse[]>>
  selectedOrders: Readonly<Ref<CartonOrderResponse[]>>
  selectedOrderNos: Readonly<Ref<string[]>>
  actionMessage: Ref<string>
  responsibleForCustomer: (code: string) => boolean
  businessTodayIso: () => string
  clearActionNotice: () => void
  reportActionFailure: (message: string, tone?: 'error' | 'warning') => void
}

export function downloadWorkbook(blob: Blob, filename: string) {
  if (!(blob instanceof Blob) || blob.size === 0) {
    throw new Error('后端未返回有效的采购单文件')
  }

  const url = window.URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  link.style.display = 'none'
  document.body.appendChild(link)
  try {
    link.click()
  } catch (error) {
    window.URL.revokeObjectURL(url)
    throw error
  } finally {
    link.remove()
  }

  // Chromium may not consume the blob URL until after the click task has
  // completed. Revoking immediately can make the download appear to do
  // nothing, especially inside the in-app browser.
  window.setTimeout(() => window.URL.revokeObjectURL(url), 30_000)
}

function purchaseOrderTypeLabel(type: CartonPurchaseOrderContextResponse['pending_type'] | CartonPurchaseOrderIssueResponse['document_type']) {
  return {
    NONE: '暂无待生成变更',
    LEGACY_BASELINE: '历史累计基线',
    INITIAL: '首次采购单',
    APPEND: '追加采购单',
    REDUCE: '减单通知',
    ADJUSTMENT: '采购变更单',
  }[type]
}

export function useSupplierPurchaseDocuments({
  selectedFactoryId, activeTab, apiConnected, canIssuePurchaseOrders, orderRecords, selectedOrders,
  selectedOrderNos, actionMessage, responsibleForCustomer, businessTodayIso, clearActionNotice, reportActionFailure,
}: PurchaseDocumentOptions) {
  const exportingOrderNo = ref('')
  const exportingSelectedOrders = ref(false)
  const issuingSelectedPurchaseOrders = ref(false)
  const purchaseBatchConfirmation = ref('')
  let resolvePurchaseBatchConfirmation: ((confirmed: boolean) => void) | undefined
  let purchaseBatchActive = true
  function closePurchaseBatchConfirmation(confirmed = false) {
    const resolve = resolvePurchaseBatchConfirmation
    resolvePurchaseBatchConfirmation = undefined
    purchaseBatchConfirmation.value = ''
    resolve?.(confirmed)
  }
  function confirmPurchaseBatch(message: string) {
    purchaseBatchConfirmation.value = message
    return new Promise<boolean>(resolve => { resolvePurchaseBatchConfirmation = resolve })
  }

  const purchaseOrderDialogNo = ref('')
  const purchaseOrderContextRecord = ref<CartonPurchaseOrderContextResponse | null>(null)
  const loadingPurchaseOrderContext = ref(false)
  const issuingPurchaseOrder = ref(false)
  const downloadingPurchaseOrderIssueId = ref('')

  const combinedPurchaseOrderMessage = ref('')
  const combinedPurchaseOrderTone = ref<'progress' | 'success' | 'error'>('progress')

  const purchaseOrderDialogRecord = computed(() =>
    orderRecords.value.find((order) => order.order_no === purchaseOrderDialogNo.value) ?? null,
  )

  function disposePurchaseDocuments() {
    purchaseBatchActive = false
    closePurchaseBatchConfirmation()
  }

  async function exportPurchaseOrder(orderNo: string) {
    if (!apiConnected.value || exportingOrderNo.value) return
    exportingOrderNo.value = orderNo
    const factoryId = selectedFactoryId.value
    try {
      const blob = await cartonProcurementApi.exportPurchaseOrder(factoryId, orderNo)
      if (factoryId !== selectedFactoryId.value) return
      downloadWorkbook(blob, `${orderNo}_纸箱采购单.xlsx`)
      actionMessage.value = `${orderNo} 采购单已生成并开始下载。`
    } catch (error) {
      const reason = await getApiErrorMessageAsync(error)
      if (factoryId === selectedFactoryId.value) reportActionFailure(`采购单导出失败：${reason}`)
    } finally {
      exportingOrderNo.value = ''
    }
  }

  async function loadPurchaseOrderContext(savedMessage = '') {
    if (!purchaseOrderDialogNo.value || !apiConnected.value) return
    loadingPurchaseOrderContext.value = true
    const factoryId = selectedFactoryId.value, orderNo = purchaseOrderDialogNo.value
    try {
      const context = await cartonProcurementApi.getPurchaseOrderContext(
        factoryId,
        orderNo,
      )
      if (factoryId !== selectedFactoryId.value || orderNo !== purchaseOrderDialogNo.value) return
      purchaseOrderContextRecord.value = context
    } catch (error) {
      if (factoryId !== selectedFactoryId.value || orderNo !== purchaseOrderDialogNo.value) return
      reportActionFailure(`${savedMessage}采购单记录读取失败：${getApiErrorMessage(error)}`, savedMessage ? 'warning' : 'error')
      purchaseOrderContextRecord.value = null
    } finally {
      loadingPurchaseOrderContext.value = false
    }
  }

  async function openPurchaseOrderDialog(orderNo: string) {
    clearActionNotice()
    purchaseOrderDialogNo.value = orderNo
    purchaseOrderContextRecord.value = null
    await loadPurchaseOrderContext()
  }

  function closePurchaseOrderDialog() {
    if (issuingPurchaseOrder.value || downloadingPurchaseOrderIssueId.value) return
    purchaseOrderDialogNo.value = ''
    purchaseOrderContextRecord.value = null
  }

  async function issuePendingPurchaseOrder() {
    const order = purchaseOrderDialogRecord.value
    const context = purchaseOrderContextRecord.value
    if (!apiConnected.value || !order || !context?.can_generate || !canIssuePurchaseOrders.value || !responsibleForCustomer(order.customer_code) || issuingPurchaseOrder.value) return
    issuingPurchaseOrder.value = true
    const factoryId = selectedFactoryId.value
    let issuedDocumentNo = ''
    try {
      const result = await cartonProcurementApi.issuePurchaseOrder(factoryId, order)
      issuedDocumentNo = result.documentNo
      if (factoryId !== selectedFactoryId.value) return
      downloadWorkbook(result.blob, `${result.documentNo}_${purchaseOrderTypeLabel(context.pending_type)}.xlsx`)
      actionMessage.value = `${result.documentNo} ${purchaseOrderTypeLabel(context.pending_type)}已固定生成并开始下载。`
      await loadPurchaseOrderContext(`${result.documentNo} 已生成并开始下载。`)
    } catch (error) {
      const reason = await getApiErrorMessageAsync(error)
      if (factoryId === selectedFactoryId.value) reportActionFailure(issuedDocumentNo
        ? `${issuedDocumentNo} 已生成，但文件下载失败：${reason}。请从采购单历史重新下载，勿重复生成。`
        : `供应商采购单生成失败：${reason}`, issuedDocumentNo ? 'warning' : 'error')
    } finally {
      issuingPurchaseOrder.value = false
    }
  }

  async function downloadPurchaseOrderIssue(issue: CartonPurchaseOrderIssueResponse) {
    if (!purchaseOrderDialogNo.value || downloadingPurchaseOrderIssueId.value) return
    downloadingPurchaseOrderIssueId.value = issue.id
    const factoryId = selectedFactoryId.value, orderNo = purchaseOrderDialogNo.value
    try {
      const blob = await cartonProcurementApi.downloadPurchaseOrderIssue(
        factoryId,
        orderNo,
        issue.id,
      )
      if (factoryId !== selectedFactoryId.value || orderNo !== purchaseOrderDialogNo.value) return
      downloadWorkbook(blob, `${issue.document_no}_${(issue.is_replenishment ? '补单采购单' : purchaseOrderTypeLabel(issue.document_type))}.xlsx`)
      actionMessage.value = `${issue.document_no} 已按原生成版本重新下载。`
    } catch (error) {
      const reason = await getApiErrorMessageAsync(error)
      if (factoryId === selectedFactoryId.value && orderNo === purchaseOrderDialogNo.value) reportActionFailure(`采购单历史下载失败：${reason}`)
    } finally {
      downloadingPurchaseOrderIssueId.value = ''
    }
  }

  async function downloadPurchaseOrderBatch(issue: CartonPurchaseOrderIssueResponse) {
    const batch = issue.purchase_order_batch
    if (!batch || downloadingPurchaseOrderIssueId.value) return
    const factoryId = selectedFactoryId.value
    downloadingPurchaseOrderIssueId.value = batch.id
    try {
      const blob = await cartonProcurementApi.downloadPurchaseOrderBatch(factoryId, batch.id)
      if (selectedFactoryId.value !== factoryId) return
      downloadWorkbook(blob, `${batch.document_no}_合并采购单.xlsx`)
      actionMessage.value = `${batch.document_no} 已按原合并采购单重新下载，包含 ${batch.order_count} 张订单。`
    } catch (error) {
      const reason = await getApiErrorMessageAsync(error)
      if (selectedFactoryId.value === factoryId) reportActionFailure(`合并采购单下载失败：${reason}`)
    } finally {
      downloadingPurchaseOrderIssueId.value = ''
    }
  }

  async function exportCumulativePurchaseOrderReference() {
    if (!purchaseOrderDialogNo.value) return
    await exportPurchaseOrder(purchaseOrderDialogNo.value)
  }

  async function exportSelectedPurchaseOrders() {
    const factoryId = selectedFactoryId.value
    if (!selectedOrderNos.value.length || exportingSelectedOrders.value) return
    if (!apiConnected.value) {
      combinedPurchaseOrderTone.value = 'error'
      combinedPurchaseOrderMessage.value = '后端未连接，当前订单不能导出；请刷新页面或重新登录后再试。'
      return
    }

    const orderNos = selectedOrders.value.map((order) => order.order_no)
    if (orderNos.length !== selectedOrderNos.value.length) {
      combinedPurchaseOrderTone.value = 'error'
      combinedPurchaseOrderMessage.value = '所选订单已发生变化，请刷新订单列表后重新勾选。'
      return
    }

    exportingSelectedOrders.value = true
    combinedPurchaseOrderTone.value = 'progress'
    combinedPurchaseOrderMessage.value = `正在合并生成 ${orderNos.length} 张订单的累计对账表，请稍候…`
    try {
      const blob = await cartonProcurementApi.exportPurchaseOrders(factoryId, orderNos)
      if (factoryId !== selectedFactoryId.value) return
      downloadWorkbook(blob, `纸箱累计对账表_${businessTodayIso()}.xlsx`)
      combinedPurchaseOrderTone.value = 'success'
      combinedPurchaseOrderMessage.value = `已将 ${orderNos.length} 张订单合并为累计对账表，文件已开始下载；该文件不代表新增下单。`
      actionMessage.value = `已将 ${orderNos.length} 张订单合并导出为累计对账表。`
    } catch (error) {
      const message = `合并导出失败：${await getApiErrorMessageAsync(error)}`
      if (factoryId !== selectedFactoryId.value) return
      combinedPurchaseOrderTone.value = 'error'
      combinedPurchaseOrderMessage.value = `${message}。请刷新订单列表后重试。`
      reportActionFailure(message)
    } finally {
      exportingSelectedOrders.value = false
    }
  }

  async function issueSelectedPurchaseOrders() {
    if (selectedOrders.value.some(order => !responsibleForCustomer(order.customer_code))) { reportActionFailure('所选订单包含未分配给你的客户，无法生成采购单。'); return }
    if (!selectedOrderNos.value.length || issuingSelectedPurchaseOrders.value) return
    if (!apiConnected.value) {
      combinedPurchaseOrderTone.value = 'error'
      combinedPurchaseOrderMessage.value = '后端未连接，当前订单不能生成供应商采购单。'
      return
    }
    const orders = selectedOrders.value.map(order => ({ ...order }))
    const factoryId = selectedFactoryId.value
    const selection = JSON.stringify(selectedOrderNos.value)
    const isCurrent = () => purchaseBatchActive && selectedFactoryId.value === factoryId && activeTab.value === 'orders' && JSON.stringify(selectedOrderNos.value) === selection
    if (orders.length !== selectedOrderNos.value.length) {
      combinedPurchaseOrderTone.value = 'error'
      combinedPurchaseOrderMessage.value = '所选订单已发生变化，请刷新订单列表后重新勾选。'
      return
    }

    issuingSelectedPurchaseOrders.value = true
    let issuedCount: number | null = null
    combinedPurchaseOrderTone.value = 'progress'
    combinedPurchaseOrderMessage.value = `正在核对 ${orders.length} 张订单，只生成尚未生成的首次、追加或减单净变化…`
    try {
      const contexts = await Promise.all(orders.map((order) =>
        cartonProcurementApi.getPurchaseOrderContext(factoryId, order.order_no),
      ))
      if (!isCurrent()) return
      const nonInitialContexts = contexts.filter((context) =>
        context.can_generate && !['NONE', 'INITIAL'].includes(context.pending_type),
      )
      const reusedContexts = contexts.filter((context) =>
        !context.can_generate && context.issues.length > 0,
      )
      const warningContexts = [
        ...nonInitialContexts.map((context) => ({
          orderNo: context.order_no,
          label: purchaseOrderTypeLabel(context.pending_type),
        })),
        ...reusedContexts.map((context) => ({
          orderNo: context.order_no,
          label: `重新下载 ${context.issues[0]?.document_no}`,
        })),
      ]
      if (warningContexts.length) {
        const preview = warningContexts
          .slice(0, 3)
          .map((context) => `${context.orderNo}（${context.label}）`)
          .join('、')
        const remaining = warningContexts.length - 3
        const warningSummary = [
          nonInitialContexts.length ? `${nonInitialContexts.length} 张将生成非首次采购单` : '',
          reusedContexts.length ? `${reusedContexts.length} 张没有新变化、将重新打包最近一次历史快照` : '',
        ].filter(Boolean).join('；')
        const confirmed = await confirmPurchaseBatch(
          `本次选择包含 ${warningContexts.length} 张非首次或已生成采购单：${preview}${remaining > 0 ? `，另有 ${remaining} 张` : ''}。\n其中${warningSummary}；系统不会重复编号。供应商仍只按各采购单的“本次箱数变化”执行。是否继续生成？`,
        )
        if (!isCurrent()) return
        if (!confirmed) {
          combinedPurchaseOrderTone.value = 'progress'
          combinedPurchaseOrderMessage.value = '已取消批量生成，没有生成新的供应商采购单。'
          return
        }
      }
      combinedPurchaseOrderMessage.value = `正在处理 ${orders.length} 张所选订单${nonInitialContexts.length ? `，其中 ${nonInitialContexts.length} 张生成非首次采购单` : ''}${reusedContexts.length ? `、${reusedContexts.length} 张重新打包历史快照` : ''}…`
      const result = await cartonProcurementApi.issuePurchaseOrders(factoryId, orders)
      issuedCount = result.issueCount
      if (!isCurrent()) return
      downloadWorkbook(result.blob, `供应商采购单批次_${businessTodayIso()}.xlsx`)
      if (!isCurrent()) return
      const skippedCount = Math.max(0, orders.length - result.issueCount)
      const reusedCount = Math.min(reusedContexts.length, result.issueCount)
      const createdCount = Math.max(0, result.issueCount - reusedCount)
      combinedPurchaseOrderTone.value = 'success'
      combinedPurchaseOrderMessage.value = `批次文件包含 ${result.issueCount} 份供应商采购单：新生成 ${createdCount} 份${reusedCount ? `，重新打包历史快照 ${reusedCount} 份` : ''}${skippedCount ? `；跳过 ${skippedCount} 张既无变化也无历史采购单的订单` : ''}。供应商只按“本次箱数变化”执行。`
      actionMessage.value = `已生成 ${result.issueCount} 份不可变供应商采购单的批次文件。`
    } catch (error) {
      if (!isCurrent()) return
      const reason = await getApiErrorMessageAsync(error)
      if (!isCurrent()) return
      const message = issuedCount !== null
        ? `${issuedCount} 份供应商采购单已处理，但批次文件下载失败：${reason}。请从历史采购单重新下载，勿重复生成。`
        : `供应商采购单批量生成失败：${reason}`
      combinedPurchaseOrderTone.value = 'error'
      combinedPurchaseOrderMessage.value = message
      reportActionFailure(message, issuedCount !== null ? 'warning' : 'error')
    } finally {
      issuingSelectedPurchaseOrders.value = false
    }
  }

  return {
    purchaseOrderDialogNo, purchaseOrderContextRecord, loadingPurchaseOrderContext,
    issuingPurchaseOrder, downloadingPurchaseOrderIssueId, exportingOrderNo,
    purchaseBatchConfirmation, closePurchaseBatchConfirmation, disposePurchaseDocuments,
    issuingSelectedPurchaseOrders, exportingSelectedOrders, combinedPurchaseOrderMessage, combinedPurchaseOrderTone,
    openPurchaseOrderDialog, closePurchaseOrderDialog, issuePendingPurchaseOrder,
    downloadPurchaseOrderIssue, downloadPurchaseOrderBatch, exportCumulativePurchaseOrderReference,
    exportSelectedPurchaseOrders, issueSelectedPurchaseOrders,
  }
}
