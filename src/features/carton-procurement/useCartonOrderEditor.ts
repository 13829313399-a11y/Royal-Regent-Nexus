import { computed, nextTick, onBeforeUnmount, ref, shallowRef, watch, type Ref } from 'vue'
import type { NavigationFailure } from 'vue-router'
import { masterDueRules, type MasterRecord } from '@/api/cartonMaster'
import { cartonProcurementApi, type CartonCustomerResponse, type CartonImportPreviewRow, type CartonOrderResponse } from '@/api/cartonProcurement'
import type { ProductionFactoryContextId } from '@/data/enterpriseMock'
import { cartonBoxSpecificationError, invalidCartonBoxSpecification, normalizeCartonOrderSpecification } from '@/lib/cartonDimensionPaste'
import { getApiErrorMessage } from '@/lib/http'
import { createRandomUuid } from '@/lib/randomUuid'
import type { DimensionUnit } from './dimensionPreference'
import { orderDraftKey, orderDraftFormFingerprint, readOrderDraft, writeOrderDraft, removeOrderDraft, type OrderDraft, type OrderDraftContext, type OrderDraftMaterial } from './orderDraft'
import { derivePlanDueDate, safetyLeadWarning } from './orderDueDates'
import { orderSubmissionFor, type OrderSubmission } from './orderSubmission'
import { cartonReferenceError, paperDemands, referencesAfterRemoval, ruleForPaperChange } from './paperQuantity'
import { scheduleCustomerPo } from './scheduleDemand'
import { packagingScoped, outerCount, formPackagingLines, paperSignature, packagingChanged, visiblePackagingAction } from './packagingMatch'
import { checkScheduleOrderDraft, frozenSchedulePayload, readScheduleOrderSubmission, scheduleDraftPoint } from './scheduleOrderDraft'
import { hasSchedulePurchaseRisk } from './schedulePurchaseCheck'
import type { ScheduleSourcePoint } from './scheduleSummary'
import { isSupplierOrderSource, type SupplierOrderSource } from './supplierOrderSource'
import type { CartonOrderFormState } from './useCartonOrderFormState'
import { useCartonOrderHistorySuggestions } from './useCartonOrderHistorySuggestions'

type ReadRef<T> = Readonly<Ref<T>>

interface OrderEditorOptions {
  selectedFactoryId: ReadRef<ProductionFactoryContextId>
  apiConnected: Ref<boolean>
  specialViewerKey: ReadRef<string>
  currentOrderDraftContext: ReadRef<OrderDraftContext | null>
  canIssuePurchaseOrders: ReadRef<boolean>
  specialOnlyAccess: ReadRef<boolean>
  canCreateSpecial: ReadRef<boolean>
  canReviewSupplierDeliveries: ReadRef<boolean>
  responsibilityError: ReadRef<string>
  responsibilityLoading: ReadRef<boolean>
  activeCustomers: ReadRef<CartonCustomerResponse[]>
  orderRecords: ReadRef<CartonOrderResponse[]>
  actionMessage: Ref<string>
  openOrderMoreMenu: Ref<string>
  newPaperDimensionUnit: ReadRef<DimensionUnit>
  showScheduleSummary: ReadRef<boolean>
  businessTodayIso: () => string
  currentTab: () => string
  masterRecords: () => MasterRecord[]
  refreshMaster: () => Promise<void>
  refreshResponsibilities: () => Promise<void>
  responsibleForCustomer: (code: string) => boolean
  canEditDraft: (orderNo: string) => boolean
  reportActionFailure: (message: string, tone?: 'error' | 'warning') => void
  replaceOrderState: (order: CartonOrderResponse) => void
  openSubmitSupplierOrder: (orderNo: string) => void
  openOrderDetails: (orderNo: string) => void
  showCurrentSchedule: () => void
  enterScheduleTab: () => Promise<void | NavigationFailure>
  openScheduleSource: (point: ScheduleSourcePoint) => void
  customerCodeForSchedule: (source: CartonImportPreviewRow) => string | undefined
  scheduleIdentifier: (value: string | undefined) => string
  linkScheduleOrder: (source: CartonImportPreviewRow, order: CartonOrderResponse) => void
  resumeSupplierSource: (source: SupplierOrderSource, orderId?: string) => Promise<boolean> | undefined
}

export function useCartonOrderEditor(state: CartonOrderFormState, options: OrderEditorOptions) {
  const {
    selectedFactoryId, apiConnected, specialViewerKey, currentOrderDraftContext,
    canIssuePurchaseOrders, specialOnlyAccess, canCreateSpecial, canReviewSupplierDeliveries,
    responsibilityError, responsibilityLoading, activeCustomers, orderRecords, actionMessage,
    openOrderMoreMenu, newPaperDimensionUnit, showScheduleSummary, businessTodayIso, currentTab,
    masterRecords, refreshMaster, refreshResponsibilities, responsibleForCustomer, canEditDraft,
    reportActionFailure, replaceOrderState, openSubmitSupplierOrder, openOrderDetails,
    showCurrentSchedule, enterScheduleTab, openScheduleSource, customerCodeForSchedule,
    scheduleIdentifier, linkScheduleOrder, resumeSupplierSource,
  } = options
  const {
    savingOrder, showOrderModal, supplierOrderSource, supplierReceiptReturnSource,
    orderFeedbackMessage, orderFeedbackElement, editingOrderNo, copiedOrderNo, scheduleOrderSource,
    purchaseCheckGeneration, orderChangeReason, chosenMaster, autoFilledProductName,
    historyItemSuggestions, historyItemSuggestionsLoading, showHistoryItemSuggestions,
    selectedHistoryItemSource, orderForm, editorKind, specialEditor,
  } = state
  const {
    cancelHistoryItemSearch, invalidateHistoryGeneration, skipHistoryLookupFor,
    watchOrderItemHistory, historyItemMatchLabel, applyHistoryItemSuggestion,
  } = useCartonOrderHistorySuggestions(state, options)

  function confirmSchedulePurchase() {
    const generation = purchaseCheckGeneration.value
    purchaseCheckGeneration.value = null
    if (showOrderModal.value && generation === orderFormContextGeneration) void createLocalOrder(true)
  }

  const orderEditorKinds = computed(() => [
    ...(canIssuePurchaseOrders.value ? [{ value: 'REGULAR', label: '正单' }] : []),
    ...(canCreateSpecial.value ? [{ value: 'SAMPLE', label: '样板单' }, { value: 'WORKSHOP_MISC', label: '杂单' }] : []),
  ])
  const orderEditorKindLocked = computed(() => Boolean(editingOrderNo.value || scheduleOrderSource.value || supplierOrderSource.value || savingOrder.value || pendingOrderSubmission.value))
  const orderCreateLabel = computed(() => ({ REGULAR: '创建正单', SAMPLE: '创建样板单', WORKSHOP_MISC: '创建杂单' }[editorKind.value]))

  let activeOrderDraftContext = currentOrderDraftContext.value

  let orderDraftSessionActive = false
  let suspendOrderDraft = false
  let blankOrderDraftFingerprint = ''
  let orderFormContextGeneration = 0
  const orderDraftStatus = ref('')
  const orderDraftStorageError = ref('')
  const orderDraftNotice = ref('')
  const hasStoredOrderDraft = ref(false)
  const orderDraftCustomerQuery = ref('')
  const pendingOrderSubmission = ref<OrderSubmission | null>(null)
  const singleScheduleDraftVersion = ref(0)
  const singleScheduleDraftBusy = ref(false)
  const scheduleRetryVerified = ref(false)
  const verifiedScheduleDraft = shallowRef<{
    context: OrderDraftContext; viewer: string; raw: string; schedule: NonNullable<OrderDraft['schedule']>
    requestId: string; sourceUnavailable: boolean; deleted?: boolean
  } | null>(null)
  watch(specialViewerKey, () => {
    verifiedScheduleDraft.value = null
    scheduleRetryVerified.value = false
  }, { flush: 'sync' })
  const frozenScheduleSubmission = computed(() => Boolean(scheduleOrderSource.value && pendingOrderSubmission.value))
  const regularDraftContext = computed(() => currentOrderDraftContext.value
    ? { ...currentOrderDraftContext.value, orderKind: 'REGULAR' as const } : null)
  const savedSingleScheduleDraft = computed(() => {
    void singleScheduleDraftVersion.value
    const context = regularDraftContext.value
    const draft = context ? readOrderDraft(window.localStorage, context) : null
    return draft?.schedule ? draft : null
  })
  const waitingScheduleDraftChoice = computed(() => !editingOrderNo.value && !specialEditor.value &&
    !scheduleOrderSource.value && Boolean(savedSingleScheduleDraft.value?.submission))
  let scheduleDraftRaw: string | null | undefined
  let scheduleDraftRead = 0
  let scheduleDraftTabGeneration = 0

  const selectedOrderCustomer = computed(() =>
    activeCustomers.value.find((customer) => customer.customer_code === orderForm.customerCode) ?? null,
  )
  const editingOrderRecord = computed(() =>
    orderRecords.value.find((order) => order.order_no === editingOrderNo.value) ?? null,
  )

  const orderMasterRules = computed(() => masterDueRules(
    masterRecords(), orderForm.customerCode,
  ))
  const orderLeadDays = computed(() => editingOrderRecord.value?.safety_lead_days ?? orderMasterRules.value.lead_days)

  const orderDueDateManual = computed({ get: () => orderForm.planDateManual, set: value => { orderForm.planDateManual = value } })
  const calculatedOrderDueDate = computed(() => {
    if (orderForm.quantityBasis === 'EXPLICIT' || orderDueDateManual.value) return orderForm.dueDate
    return orderForm.customerDueDate ? derivePlanDueDate(orderForm.orderDate, orderForm.customerDueDate, orderLeadDays.value) : orderForm.dueDate
  })
  watch([() => orderForm.orderDate, () => orderForm.customerDueDate, orderLeadDays], () => {
    if (orderDueDateManual.value || orderForm.quantityBasis === 'EXPLICIT') return
    orderForm.dueDate = orderForm.customerDueDate ? derivePlanDueDate(orderForm.orderDate, orderForm.customerDueDate, orderLeadDays.value) : ''
  }, { immediate: true })

  const orderSafetyLeadWarning = computed(() =>
    safetyLeadWarning(orderForm.orderDate, orderForm.customerDueDate, orderLeadDays.value),
  )

  const editingOrderHasPostedReceipts = computed(() =>
    Boolean(editingOrderRecord.value?.lines.some((line) => Number(line.received_quantity) > 0)),
  )
  const editingOrderStructureLocked = computed(() =>
    ['PENDING_SUPPLIER', 'PARTIALLY_RECEIVED', 'COMPLETED'].includes(editingOrderRecord.value?.status ?? '') || editingOrderHasPostedReceipts.value,
  )


  const BUSINESS_IDENTIFIER_RE = /^[0-9A-Za-z\u4e00-\u9fff](?:[0-9A-Za-z\u4e00-\u9fff._/#()（）+& -]*[0-9A-Za-z\u4e00-\u9fff])?$/
  // Keep the source text, including mixed full-width and ASCII parentheses.
  const ITEM_SUFFIX_RE = /^[0-9A-Za-z\u4e00-\u9fff][0-9A-Za-z\u4e00-\u9fff._/#+& -]*(?:[(（][0-9A-Za-z\u4e00-\u9fff._/#+& -]*[0-9A-Za-z\u4e00-\u9fff][)）])+$/

  function orderFormMemoryKey(factoryId = selectedFactoryId.value) {
    return `carton-order-form-memory:${factoryId}`
  }

  function readOrderFormMemory(): Pick<OrderDraftMaterial, 'packagingType' | 'paperQuality' | 'specification' | 'unitsPerCarton' | 'unit'> | null {
    try {
      const raw = window.localStorage.getItem(orderFormMemoryKey())
      if (!raw) return null
      const parsed = JSON.parse(raw) as Partial<OrderDraftMaterial>
      if (!parsed.paperQuality || !parsed.specification) return null
      return {
        packagingType: parsed.packagingType || '外箱',
        paperQuality: parsed.paperQuality,
        specification: parsed.specification,
        unitsPerCarton: Number(parsed.unitsPerCarton || 1),
        unit: parsed.unit || '个',
      }
    } catch {
      return null
    }
  }

  function rememberOrderFormMaterial() {
    if (orderForm.quantityBasis === 'EXPLICIT') return
    const material = orderForm.materials[0]
    if (!material?.paperQuality.trim() || !material.specification.trim()) return
    window.localStorage.setItem(orderFormMemoryKey(), JSON.stringify({
      packagingType: material.packagingType,
      paperQuality: material.paperQuality.trim(),
      specification: material.specification.trim(),
      unitsPerCarton: Number(material.unitsPerCarton),
      unit: material.unit,
    }))
  }

  function persistNewOrderDraft(context = activeOrderDraftContext, recordSubmission = false) {
    if (suspendOrderDraft || !orderDraftSessionActive || editingOrderNo.value || !context) return true
    if (waitingScheduleDraftChoice.value) return true
    if (!recordSubmission && frozenScheduleSubmission.value && scheduleDraftRaw !== undefined) return true
    try {
      if (scheduleOrderSource.value && scheduleDraftRaw !== undefined && window.localStorage.getItem(orderDraftKey(context)) !== scheduleDraftRaw) {
        orderDraftStorageError.value = '另一个页面已更新本机草稿。请重新打开汇总核对，以保留较新的内容。'
        return false
      }
      if (orderDraftFormFingerprint(orderForm) === blankOrderDraftFingerprint && !orderDraftCustomerQuery.value && !copiedOrderNo.value && !scheduleOrderSource.value) {
        if (hasStoredOrderDraft.value) return true
        removeOrderDraft(window.localStorage, context)
        orderDraftStatus.value = ''
      } else {
        writeOrderDraft(window.localStorage, context, {
          form: orderForm,
          customerSearchText: orderDraftCustomerQuery.value,
          copiedOrderNo: copiedOrderNo.value,
          master: chosenMaster.value ? { id: chosenMaster.value.id, revision: chosenMaster.value.revision, code: chosenMaster.value.code, factory_id: context.factoryId } : null,
          history: selectedHistoryItemSource.value,
          schedule: scheduleOrderSource.value,
          supplierDelivery: supplierOrderSource.value,
          ...(pendingOrderSubmission.value ? { submission: pendingOrderSubmission.value } : {}),
        })
        hasStoredOrderDraft.value = false
        if (scheduleOrderSource.value) scheduleDraftRaw = window.localStorage.getItem(orderDraftKey(context))
        singleScheduleDraftVersion.value++
        orderDraftStatus.value = scheduleOrderSource.value
          ? '草稿已保存在本机，可从当前排期汇总继续。'
          : '草稿已保存在本机；关闭、离开或刷新后，点“新建纸箱订单”继续填写。'
      }
      orderDraftStorageError.value = ''
      return true
    } catch (error) {
      orderDraftStorageError.value = `本机草稿未保存：${getApiErrorMessage(error)}。请保持页面打开，或完成订单后再离开。`
      return false
    }
  }

  function closeOrderForm() {
    if (savingOrder.value || singleScheduleDraftBusy.value) return
    if (!persistNewOrderDraft()) return
    hasStoredOrderDraft.value = Boolean(activeOrderDraftContext && readOrderDraft(window.localStorage, activeOrderDraftContext))
    showOrderModal.value = false
    const receiptSource = supplierReceiptReturnSource.value ?? supplierOrderSource.value
    if (receiptSource) void resumeSupplierSource(receiptSource)
  }

  function resumeNewOrderDraft() {
    const context = currentOrderDraftContext.value
    if (!context || !(specialEditor.value ? canCreateSpecial.value : canIssuePurchaseOrders.value)) return false
    const draft = readOrderDraft(window.localStorage, context)
    if (!draft) return false
    if (draft.schedule) {
      void resumeScheduleOrderDraft()
      return true
    }
    restoreNewOrderDraft(draft)
    hasStoredOrderDraft.value = false
    return true
  }

  function clearNewOrderDraft() {
    if (frozenScheduleSubmission.value || (!specialEditor.value && savedSingleScheduleDraft.value?.submission)) return
    if (!specialEditor.value && savedSingleScheduleDraft.value?.schedule && !window.confirm('确定放弃本机的单笔排期草稿？')) return
    try {
      if (activeOrderDraftContext) {
        if (scheduleOrderSource.value && scheduleDraftRaw !== undefined &&
          window.localStorage.getItem(orderDraftKey(activeOrderDraftContext)) !== scheduleDraftRaw) {
          orderDraftStorageError.value = '另一个页面已更新本机草稿，请回到汇总重新核对。'
          return
        }
        removeOrderDraft(window.localStorage, activeOrderDraftContext)
      }
    } catch (error) {
      orderDraftStorageError.value = `本机草稿未清空：${getApiErrorMessage(error)}`
      return
    }
    resetOrderForm(editorKind.value)
    singleScheduleDraftVersion.value++
    hasStoredOrderDraft.value = false
    orderDraftSessionActive = true
  }

  function restoreNewOrderDraft(draft: OrderDraft) {
    suspendOrderDraft = true
    Object.assign(orderForm, { requesterName: '', workshopId: '', masterConfigAction: '' }, draft.form)
    if (specialEditor.value && !draft.submission && orderForm.orderQuantity === 0) orderForm.orderQuantity = ''
    orderDueDateManual.value = Boolean(draft.form.planDateManual)
    // Empty specifications have no source size to relabel. Preserve any in-flight submission.
    if (!draft.submission) {
      for (const material of orderForm.materials) {
        if (!material.dimensionUnit && !material.specification.trim()) material.dimensionUnit = newPaperDimensionUnit.value
      }
    }
    orderDraftCustomerQuery.value = draft.customerSearchText ?? ''
    copiedOrderNo.value = draft.copiedOrderNo
    chosenMaster.value = draft.master
    selectedHistoryItemSource.value = draft.history
    scheduleOrderSource.value = draft.schedule
    if (!draft.submission && draft.schedule
      && scheduleIdentifier(orderForm.contractNo) === scheduleIdentifier(draft.schedule.row.contract_no)
      && scheduleIdentifier(orderForm.itemNo) === scheduleIdentifier(draft.schedule.row.item_no)
      && scheduleIdentifier(orderForm.customerPo) === scheduleIdentifier(draft.schedule.row.source_reference)
      && scheduleIdentifier(orderForm.customerPo) !== scheduleIdentifier(draft.schedule.row.customer_po)) {
      orderForm.customerPo = scheduleCustomerPo(draft.schedule.row)
    }
    supplierOrderSource.value = draft.supplierDelivery ?? null
    pendingOrderSubmission.value = draft.submission ?? null
    // Do not automatically replace a restored product name with a history guess.
    autoFilledProductName.value = ''
    skipHistoryLookupFor(orderForm.itemNo.trim())
    orderDraftStatus.value = '已恢复本机草稿，请核对客户、纸品和交期后再创建订单。'
    orderDraftSessionActive = true
    suspendOrderDraft = false
  }

  async function resumeScheduleOrderDraft() {
    const context = regularDraftContext.value
    if (!context || !apiConnected.value || !canIssuePurchaseOrders.value || savingOrder.value || singleScheduleDraftBusy.value) return
    const key = orderDraftKey(context)
    let raw: string | null
    try { raw = window.localStorage.getItem(key) }
    catch (error) { reportActionFailure(`无法读取本机草稿：${getApiErrorMessage(error)}`); return }
    const draft = readOrderDraft({ getItem: () => raw }, context)
    if (!raw || !draft?.schedule) return
    const read = ++scheduleDraftRead
    const viewer = specialViewerKey.value
    const scopeCurrent = () => read === scheduleDraftRead && viewer === specialViewerKey.value &&
      canIssuePurchaseOrders.value && regularDraftContext.value != null && orderDraftKey(regularDraftContext.value) === key
    let formGeneration = orderFormContextGeneration
    let tabGeneration = scheduleDraftTabGeneration
    const current = () => {
      if (!scopeCurrent() || formGeneration !== orderFormContextGeneration || tabGeneration !== scheduleDraftTabGeneration ||
        currentTab() !== 'weekly-check' || !showScheduleSummary.value) return false
      try { return window.localStorage.getItem(key) === raw }
      catch { return false }
    }
    singleScheduleDraftBusy.value = true
    verifiedScheduleDraft.value = null
    let noSubmittedOrder = false
    const markVerifiedDraft = (sourceUnavailable: boolean, deleted = false) => {
      if ((noSubmittedOrder || deleted) && draft.submission) verifiedScheduleDraft.value = {
        context, viewer, raw, schedule: draft.schedule!, requestId: draft.submission.requestId, sourceUnavailable, deleted,
      }
    }
    try {
      if (currentTab() !== 'weekly-check' || !showScheduleSummary.value) {
        orderDraftSessionActive = false
        showOrderModal.value = false
        showCurrentSchedule()
        const failure = await enterScheduleTab()
        if (failure || !scopeCurrent()) return
        formGeneration = orderFormContextGeneration
        tabGeneration = scheduleDraftTabGeneration
      }
      if (!current()) return
      const result = await checkScheduleOrderDraft(context.factoryId, { ...draft, schedule: draft.schedule }, current,
        () => { noSubmittedOrder = true })
      if (!result || !current()) return
      if ('deleted' in result) {
        scheduleRetryVerified.value = false
        markVerifiedDraft(true, true)
        return
      }
      if ('order' in result && result.order) {
        if (result.order.factory_id !== context.factoryId) throw new Error('提交结果与当前厂区不一致，请核对原提交。')
        orderDraftSessionActive = false
        let draftRemoved = true
        try { removeOrderDraft(window.localStorage, context) }
        catch { draftRemoved = false }
        singleScheduleDraftVersion.value++
        showOrderModal.value = false
        resetOrderForm()
        replaceOrderState(result.order)
        actionMessage.value = `已找到原订单 ${result.order.order_no}。`
        openOrderDetails(result.order.order_no)
        if (!draftRemoved) reportActionFailure(`已找到原订单 ${result.order.order_no}。本机草稿未能清除，请核对原单。`, 'warning')
        return
      }
      if (!result.source) return
      resetOrderForm()
      scheduleDraftRaw = raw
      restoreNewOrderDraft({ ...draft, schedule: { ...result.source, batchId: draft.schedule.batchId } })
      hasStoredOrderDraft.value = false
      scheduleRetryVerified.value = Boolean(draft.submission)
      markVerifiedDraft(false)
      orderDraftStatus.value = draft.submission
        ? '暂未查到原订单，已核对当前排期。可按原提交资料继续。'
        : '已恢复单笔排期草稿，请核对当前排期和纸品资料。'
      showOrderModal.value = true
    } catch (error) {
      if (!current()) return
      markVerifiedDraft(true)
      const message = noSubmittedOrder ? `已核实原提交未建单，原排期无法继续：${getApiErrorMessage(error)}`
        : `本机草稿已保留。无法核实原排期或提交结果：${getApiErrorMessage(error)}`
      if (showOrderModal.value && scheduleOrderSource.value) setOrderFeedback(message)
      else reportActionFailure(message, 'warning')
      if (!draft.submission && draft.schedule.row.source_sheet && draft.schedule.row.source_row) {
        openScheduleSource(scheduleDraftPoint(draft.schedule))
      }
    } finally {
      if (read === scheduleDraftRead) singleScheduleDraftBusy.value = false
    }
  }

  function openVerifiedScheduleDraftSource() {
    const candidate = verifiedScheduleDraft.value
    if (!candidate) return
    try { openScheduleSource(scheduleDraftPoint(candidate.schedule)) }
    catch (error) { reportActionFailure(getApiErrorMessage(error), 'warning') }
  }

  async function discardVerifiedScheduleDraft(correct = false) {
    const candidate = verifiedScheduleDraft.value
    if (!candidate || correct && candidate.sourceUnavailable || !apiConnected.value || !canIssuePurchaseOrders.value
      || singleScheduleDraftBusy.value || savingOrder.value) return
    if (!window.confirm(correct ? '确定放弃原提交资料并重新填写这条排期？' : '确定放弃这份本机单笔排期草稿？')) return
    const key = orderDraftKey(candidate.context)
    const tabGeneration = scheduleDraftTabGeneration
    const current = () => candidate === verifiedScheduleDraft.value && candidate.viewer === specialViewerKey.value
      && tabGeneration === scheduleDraftTabGeneration && canIssuePurchaseOrders.value
      && regularDraftContext.value !== null && orderDraftKey(regularDraftContext.value) === key
      && window.localStorage.getItem(key) === candidate.raw
    singleScheduleDraftBusy.value = true
    try {
      if (!current()) throw new Error('本机草稿已更新，请回到汇总重新核实。')
      const receipt = await readScheduleOrderSubmission(candidate.context.factoryId, candidate.requestId)
      if (!current()) return
      if (receipt.status === 'FOUND') throw new Error('查到原提交已建单，请通过“核实单笔排期提交”查看原订单。')
      if (receipt.status === 'DELETED' && correct) {
        scheduleRetryVerified.value = false
        verifiedScheduleDraft.value = { ...candidate, sourceUnavailable: true, deleted: true }
        return
      }
      const draft = readOrderDraft({ getItem: () => candidate.raw }, candidate.context)
      const result = correct && draft?.schedule
        ? await checkScheduleOrderDraft(candidate.context.factoryId, { ...draft, schedule: draft.schedule, submission: undefined }, current)
        : null
      if (!current()) return
      if (correct && (!draft?.schedule || !result?.source)) throw new Error('原排期暂不能用于重新填写，请查看原行。')
      removeOrderDraft(window.localStorage, candidate.context)
      orderDraftSessionActive = false
      resetOrderForm()
      hasStoredOrderDraft.value = false
      singleScheduleDraftVersion.value++
      verifiedScheduleDraft.value = null
      if (correct && draft?.schedule && result?.source) {
        scheduleDraftRaw = null
        restoreNewOrderDraft({ ...draft, submission: undefined, schedule: { ...result.source, batchId: draft.schedule.batchId } })
        orderDraftStatus.value = '已放弃原提交资料，可以核对并修正本机草稿。'
        showOrderModal.value = true
        persistNewOrderDraft()
      } else {
        showOrderModal.value = false
        actionMessage.value = '已放弃本机单笔排期草稿。'
      }
    } catch (error) {
      if (candidate.viewer === specialViewerKey.value && candidate === verifiedScheduleDraft.value) {
        verifiedScheduleDraft.value = null
        scheduleRetryVerified.value = false
        reportActionFailure(`本机草稿保留：${getApiErrorMessage(error)}`, 'warning')
      }
    } finally {
      if (candidate.viewer === specialViewerKey.value) singleScheduleDraftBusy.value = false
    }
  }

  function prepareOrderFromSource(confirmReplacement = false) {
    if (singleScheduleDraftBusy.value) return false
    const context = currentOrderDraftContext.value && { ...currentOrderDraftContext.value, orderKind: 'REGULAR' as const }
    let replacedDraft = false
    if (context) {
      const prior = readOrderDraft(window.localStorage, context)
      if (prior?.schedule && prior.submission) {
        reportActionFailure('上次排期下单的结果待核实。请在当前排期汇总点「核实单笔排期提交」。', 'warning')
        return false
      }
      replacedDraft = Boolean(prior)
      if (replacedDraft) {
        if (!prior?.schedule && confirmReplacement && !window.confirm('本机已有未完成的订单草稿，确定放弃该草稿并载入这份资料？')) return false
        try { removeOrderDraft(window.localStorage, context) }
        catch (error) {
          orderDraftStorageError.value = `本机旧草稿无法清除：${getApiErrorMessage(error)}。请先清空草稿再载入新资料。`
          return false
        }
      }
    }
    resetOrderForm()
    hasStoredOrderDraft.value = false
    orderDraftNotice.value = replacedDraft ? '已放弃本机旧草稿，并载入本次选择的资料；原草稿未创建订单。' : ''
    orderDraftSessionActive = true
    return true
  }

  function orderFromSupplierDelivery(source: SupplierOrderSource) {
    if (!isSupplierOrderSource(source) || source.factoryId !== selectedFactoryId.value
      || !apiConnected.value || !canIssuePurchaseOrders.value || !canReviewSupplierDeliveries.value || savingOrder.value) {
      reportActionFailure('请先核对当前厂区、订单维护和供应商收料权限，再补建正式订单。')
      return
    }
    supplierReceiptReturnSource.value = source
    if (!prepareOrderFromSource()) return
    supplierOrderSource.value = JSON.parse(JSON.stringify(source)) as SupplierOrderSource
    orderForm.contractNo = source.contractNo
    orderForm.itemNo = source.itemNo
    orderForm.customerPo = source.customerPo
    orderForm.supplierId = source.supplierId
    orderForm.customerCode = source.customerCode && responsibleForCustomer(source.customerCode) ? source.customerCode : ''
    orderForm.quantityBasis = 'EXPLICIT'
    orderForm.orderQuantity = ''
    orderForm.materials.splice(0, orderForm.materials.length, ...source.papers.map((paper, index) => ({
      id: `FORM-DELIVERY-${index + 1}`,
      packagingType: paper.packaging_type,
      paperQuality: paper.paper_quality,
      specification: paper.specification,
      dimensionUnit: paper.dimension_unit || (/(?:inches|inch|in|英寸|[″"])\s*$/i.test(paper.specification) ? 'inch'
        : /(?:mm|毫米)\s*$/i.test(paper.specification) ? 'mm' : 'cm'),
      unitsPerCarton: '' as const,
      requiredQuantity: '' as const,
      unit: paper.unit,
      unitPrice: Number(paper.delivery_unit_price ?? paper.unit_price) || 0,
      currency: paper.currency || 'CNY',
      priceSource: 'supplier_delivery_reference',
      note: `送货单 ${source.deliveryNoteNo} 本次已送 ${paper.quantity} ${paper.unit}；总需求另行核对`,
    })))
    orderForm.note = `补录供应商送货单 ${source.deliveryNoteNo} 的正式需求；来源行 ${source.sourceLineId}。本次送货数量不代表整张订单需求。`
    showOrderModal.value = true
    persistNewOrderDraft()
  }

  async function continueSupplierOrder(source: SupplierOrderSource, orderNo: string) {
    const scope = selectedFactoryId.value, generation = orderFormContextGeneration
    if (source.factoryId !== scope || !canIssuePurchaseOrders.value || !canReviewSupplierDeliveries.value) {
      reportActionFailure(`订单 ${orderNo} 已保存，请核对当前厂区和岗位权限后继续；勿重新创建。`)
      return
    }
    // Create-request replay deliberately returns the first response. Read current state before continuing.
    const current = (await cartonProcurementApi.selectedOrders(scope, [orderNo])).find(order => order.order_no === orderNo)
    if (scope !== selectedFactoryId.value || generation !== orderFormContextGeneration) return
    if (!current || scheduleIdentifier(current.contract_no) !== scheduleIdentifier(source.contractNo)
      || scheduleIdentifier(current.item_no) !== scheduleIdentifier(source.itemNo)) {
      throw new Error(`订单 ${orderNo} 已保存，但当前订单未能重新核实；请查台账，勿重复创建`)
    }
    replaceOrderState(current)
    showOrderModal.value = false
    if (current.status === 'CONFIRMED') openSubmitSupplierOrder(current.order_no)
    else if (['PENDING_SUPPLIER', 'PARTIALLY_RECEIVED'].includes(current.status)) await finishSupplierOrderSource(source, current)
    else reportActionFailure(`订单 ${current.order_no} 当前状态不允许继续关联，请核对原单；勿重新创建。`)
  }

  async function finishSupplierOrderSource(source: SupplierOrderSource, order: CartonOrderResponse) {
    const generation = orderFormContextGeneration
    if (source.factoryId !== selectedFactoryId.value || !canReviewSupplierDeliveries.value) return
    const receiptSource = supplierReceiptReturnSource.value ?? source
    const sameSource = receiptSource.shipmentId === source.shipmentId && receiptSource.sourceLineId === source.sourceLineId
    const resumed = await resumeSupplierSource(receiptSource, sameSource ? order.id : undefined)
    if (generation !== orderFormContextGeneration || source.factoryId !== selectedFactoryId.value
      || supplierOrderSource.value?.sourceLineId !== source.sourceLineId) return
    if (!resumed) throw new Error(`订单 ${order.order_no} 已锁定，原送货单尚未恢复；请从原补建入口继续，勿重新创建`)
    if (activeOrderDraftContext) {
      const draft = readOrderDraft(window.localStorage, activeOrderDraftContext)
      if (draft?.supplierDelivery?.createdOrderNo === order.order_no) removeOrderDraft(window.localStorage, activeOrderDraftContext)
    }
    supplierOrderSource.value = null
    supplierReceiptReturnSource.value = null
    orderDraftSessionActive = false
    actionMessage.value = sameSource
      ? `订单 ${order.order_no} 已确认锁定；请选择本次送货对应纸品并关联，再核实实际收料。当前尚未入库。`
      : `原草稿订单 ${order.order_no} 已确认锁定；当前送货的核实草稿已恢复，原订单请在其对应送货单关联。当前尚未入库。`
  }

  async function createLocalOrder(purchaseChecked = false) {
    if (!apiConnected.value || savingOrder.value || singleScheduleDraftBusy.value || purchaseCheckGeneration.value !== null) return
    if (waitingScheduleDraftChoice.value || (frozenScheduleSubmission.value && !scheduleRetryVerified.value)) {
      await resumeScheduleOrderDraft()
      return
    }
    orderFeedbackMessage.value = ''
    if (!(specialEditor.value ? canCreateSpecial.value : canIssuePurchaseOrders.value)) {
      setOrderFeedback('当前没有本厂区订单维护权限，草稿保留在本机；请刷新权限后再创建订单。')
      return
    }
    if (responsibilityLoading.value || responsibilityError.value) {
      setOrderFeedback(responsibilityLoading.value ? '正在核对客户授权，请稍候再保存。' : `客户责任范围读取失败：${responsibilityError.value}；请重新点选客户后重试。`)
      return
    }
    const supplierSource = !editingOrderRecord.value ? supplierOrderSource.value : null
    if (supplierSource && (!canReviewSupplierDeliveries.value || supplierSource.factoryId !== selectedFactoryId.value)) {
      setOrderFeedback('当前没有本厂供应商收料权限，补建草稿保留；请核对权限后继续。')
      return
    }
    if (supplierSource?.createdOrderNo) {
      const generation = orderFormContextGeneration
      savingOrder.value = true
      try { await continueSupplierOrder(supplierSource, supplierSource.createdOrderNo) }
      catch (error) { if (generation === orderFormContextGeneration) setOrderFeedback(`已保存订单 ${supplierSource.createdOrderNo} 的续办未完成：${getApiErrorMessage(error)}；勿重新创建。`) }
      finally { if (generation === orderFormContextGeneration) savingOrder.value = false }
      return
    }
    if (supplierSource && (orderForm.contractNo !== supplierSource.contractNo || orderForm.itemNo !== supplierSource.itemNo)) {
      setOrderFeedback('补建订单的合同号和货号须对应原送货行；其他合同或货号请分别补建。')
      return
    }
    if (!editingOrderNo.value && !specialEditor.value && orderForm.materials.some(material =>
      invalidCartonBoxSpecification(material.packagingType, material.specification, orderForm.quantityBasis === 'EXPLICIT'))) {
      setOrderFeedback(cartonBoxSpecificationError)
      return
    }
    const validMaterials = orderForm.materials.filter((material) =>
      material.packagingType.trim()
      && (orderForm.quantityBasis === 'EXPLICIT' ? Number(material.requiredQuantity) > 0 : material.paperQuality.trim() && material.specification.trim() && !orderFormDemands.value[orderForm.materials.indexOf(material)]?.error && Number(orderFormDemands.value[orderForm.materials.indexOf(material)]?.actual) > 0),
    )
    const currentOrder = editingOrderRecord.value
    const selectedCustomer = selectedOrderCustomer.value
      ?? (currentOrder && currentOrder.customer_code === orderForm.customerCode ? {
        customer_code: currentOrder.customer_code,
        customer_name: currentOrder.customer_name,
      } : specialEditor.value && !orderForm.customerCode && !orderDraftCustomerQuery.value.trim() ? { customer_code: '', customer_name: '' } : null)
    if (!selectedCustomer) {
      setOrderFeedback('表单核对未通过：请先搜索并选择客户；新客户须由有高级维护权限的人员核对并保存。')
      return
    }
    if (selectedCustomer.customer_code && !specialOnlyAccess.value && !responsibleForCustomer(selectedCustomer.customer_code)) {
      setOrderFeedback('当前未获该客户的操作授权；若负责人已授权，请重新点选客户后重试，否则请联系负责人或主管核对。')
      return
    }
    if (orderForm.materials.some(material => [material.netWeight, material.grossWeight].some(value => value != null && value !== '' && (!Number.isFinite(Number(value)) || Number(value) < 0))
      || material.netWeight != null && material.netWeight !== '' && material.grossWeight != null && material.grossWeight !== '' && Number(material.grossWeight) < Number(material.netWeight))) {
      setOrderFeedback('请核对每条纸品的每箱重量：重量不得为负，毛重不能小于净重。')
      return
    }
    const referenceError = orderForm.quantityBasis === 'CALCULATED' ? cartonReferenceError(orderFormQuantityLines.value) : ''
    if (referenceError) {
      setOrderFeedback(referenceError)
      return
    }
    if ((!specialEditor.value && (!orderForm.contractNo.trim() || !orderForm.itemNo.trim())) || validMaterials.length !== orderForm.materials.length) {
      setOrderFeedback('表单核对未通过：请填写合同号、货号，并补齐每条纸品明细的类型、纸质、规格和每箱个数。')
      return
    }
    if (validMaterials.some(material => !material.dimensionUnit.trim())) {
      setOrderFeedback('原尺寸缺少单位，请在基础资料核实并补齐包装尺寸单位后重新选用；个人尺寸习惯不会覆盖已有规格。')
      return
    }
    if (orderForm.contractNo.trim() && !BUSINESS_IDENTIFIER_RE.test(orderForm.contractNo.trim())) {
      setOrderFeedback('表单核对未通过：合同号仅允许中英文、数字、空格及 - _ . / # ( ) + &，且首尾必须为文字或数字。')
      return
    }
    const itemNo = orderForm.itemNo.trim()
    if (itemNo && !BUSINESS_IDENTIFIER_RE.test(itemNo) && !ITEM_SUFFIX_RE.test(itemNo)) {
      setOrderFeedback('表单核对未通过：请核对货号字符和末尾括号，括号内须有文字或数字。')
      return
    }
    if ((orderForm.quantityBasis !== 'EXPLICIT' || orderForm.orderQuantity !== '') && (!Number.isFinite(Number(orderForm.orderQuantity)) || Number(orderForm.orderQuantity) <= 0)) {
      setOrderFeedback('表单核对未通过：产品订单数量必须大于 0，系统不再预填 3600。')
      return
    }
    if (!orderForm.orderDate) {
      setOrderFeedback('表单核对未通过：请选择下单日期。')
      return
    }
    if (!specialEditor.value && !currentOrder && !orderForm.customerDueDate) {
      setOrderFeedback('表单核对未通过：请选择客户交期，系统会自动生成计划交期。')
      return
    }
    if (orderForm.customerDueDate && orderForm.customerDueDate < orderForm.orderDate) {
      setOrderFeedback('表单核对未通过：客户交期不能早于下单日期。')
      return
    }
    if (!calculatedOrderDueDate.value) {
      setOrderFeedback('表单核对未通过：无法计算计划交期，请检查下单日期和客户交期。')
      return
    }
    const matchingProduct = orderRecords.value.find((order) =>
      order.item_no.trim().toLowerCase() === orderForm.itemNo.trim().toLowerCase() && order.product_name.trim(),
    )
    if (!specialEditor.value && !currentOrder && !orderForm.productName.trim() && !matchingProduct) {
      setOrderFeedback('表单核对未通过：该货号尚无历史产品名称，请先填写产品名称；后续再用同一货号时会自动带出。')
      return
    }

    const scheduleSource = currentOrder ? null : scheduleOrderSource.value
    if (scheduleSource && (!scheduleSource.row.source_sheet || !scheduleSource.row.source_row
        || scheduleIdentifier(scheduleSource.row.contract_no) !== scheduleIdentifier(orderForm.contractNo)
        || scheduleIdentifier(scheduleSource.row.item_no) !== scheduleIdentifier(orderForm.itemNo)
        || scheduleIdentifier(scheduleSource.row.customer_po) !== scheduleIdentifier(orderForm.customerPo)
        || (scheduleSource.row.schedule_customer_code && scheduleSource.row.schedule_customer_code !== selectedCustomer.customer_code))) {
      setOrderFeedback('排期来源的客户、合同、货号和客户 PO 必须与原表一致，请返回对应排期重新打开。')
      return
    }
    const packScoped = packagingScoped(selectedFactoryId.value) && !specialEditor.value && !editingOrderStructureLocked.value
    const payloadMaster = packScoped && orderForm.quantityBasis==='EXPLICIT' ? null : chosenMaster.value
    const currentPack = payloadMaster && masterRecords().find(r=>r.id===payloadMaster.id)
    const packChanged = !!currentPack && packagingChanged(currentPack,formPackagingLines(orderForm.materials),orderForm.productName)
    const packAction = orderForm.quantityBasis==='EXPLICIT' ? 'ONCE' as const : visiblePackagingAction(orderForm.masterConfigAction,!!payloadMaster,packChanged)
    if (packScoped && payloadMaster && (!currentPack || currentPack.status!=='ACTIVE'
        || currentPack.code!==orderForm.itemNo.trim() || currentPack.revision!==payloadMaster.revision
        || outerCount(currentPack.data.lines||[])!==outerCount(formPackagingLines(orderForm.materials)))) {
      setOrderFeedback('所选包装已失效，请重新核对包装资料；本次手填写入保留。')
      return
    }
    const submitPackAction=packAction || (!payloadMaster ? "ONCE" as const : currentOrder?.master_config_action && currentOrder.master_config_action!=="REUSE" ? "REUSE" as const : undefined)
    if(packScoped && packChanged && !packAction) {
      setOrderFeedback('本次包装资料有变化，请重新明确补全、另存或仅本次使用。')
      return
    }
    if (scheduleSource && hasSchedulePurchaseRisk(scheduleSource.row) && !purchaseChecked) {
      purchaseCheckGeneration.value = orderFormContextGeneration
      return
    }
    savingOrder.value = true
    const factoryId = selectedFactoryId.value
    const formGeneration = orderFormContextGeneration
    const savedDraftContext = activeOrderDraftContext
    persistNewOrderDraft()
    let submittedDraftRaw: string | null | undefined
    try { if (savedDraftContext) submittedDraftRaw = window.localStorage.getItem(orderDraftKey(savedDraftContext)) } catch { /* A business save remains available when local storage is unavailable. */ }
    let savedOrderNo = ''
    let draftCleanupError = ''
    let newerDraftPreserved = false
    try {
      const payload = {
        factory_id: factoryId,
        ...(specialEditor.value ? { order_kind: editorKind.value } : {}),
        customer_code: selectedCustomer.customer_code,
        customer_name: selectedCustomer.customer_name,
        supplier_id: orderForm.supplierId || undefined,
        contract_no: orderForm.contractNo.trim(),
        customer_po: orderForm.customerPo.trim(),
        ...(specialEditor.value ? { requester_name: orderForm.requesterName?.trim(), workshop_id: orderForm.workshopId } : {}),
        item_no: orderForm.itemNo.trim(),
        product_name: orderForm.productName.trim(),
        quantity_basis: orderForm.quantityBasis,
        product_order_quantity: orderForm.orderQuantity === '' ? null : Number(orderForm.orderQuantity),
        order_date: orderForm.orderDate,
        customer_due_date: orderForm.customerDueDate || null,
        due_date: calculatedOrderDueDate.value,
        plan_date_manual: orderDueDateManual.value,
        rush: Boolean(orderForm.rush),
        rush_reason: (orderForm.rushReason || '').trim(),
        master_config_id: payloadMaster?.id || '',
        master_config_revision: payloadMaster?.revision || 0,
        ...(packScoped && submitPackAction ? { master_config_action: submitPackAction } : {}),
        note: orderForm.note.trim(),
        lines: validMaterials.map((material) => ({
          net_weight_kg: material.netWeight == null || material.netWeight === '' ? null : Number(material.netWeight),
          gross_weight_kg: material.grossWeight == null || material.grossWeight === '' ? null : Number(material.grossWeight),
          packaging_type: material.packagingType.trim(),
          paper_quality: material.paperQuality.trim(),
          specification: editingOrderNo.value ? material.specification.trim() : normalizeCartonOrderSpecification(material.specification),
          dimension_unit: material.dimensionUnit,
          quantity_rule: orderForm.quantityBasis === 'CALCULATED' ? material.quantityRule ?? null : null,
          usage_quantity: material.quantityRule?.mode === 'PER_CARTON' || material.unitsPerCarton === '' ? null : Number(material.unitsPerCarton),
          ...(orderForm.quantityBasis === 'EXPLICIT' ? { required_quantity: Number(material.requiredQuantity) } : {}),
          unit: material.unit,
          unit_price: Number(material.unitPrice),
          currency: material.currency,
          price_source: material.priceSource,
          note: material.note,
          process_note: material.processNote,
        })),
      }
      const createPayload = { ...payload, status: 'CONFIRMED' as const,
        ...(scheduleSource ? { schedule_source: { batch_id: scheduleSource.batchId,
          source_sheet: scheduleSource.row.source_sheet!, source_row: scheduleSource.row.source_row! } } : {}) }
      let frozenPayload
      if (!currentOrder) {
        const previous = pendingOrderSubmission.value
        if (scheduleSource && previous) {
          if (!savedDraftContext || scheduleDraftRaw === undefined ||
            window.localStorage.getItem(orderDraftKey(savedDraftContext)) !== scheduleDraftRaw) {
            throw new Error('本机原草稿已变化，请先回到汇总重新核对。')
          }
          frozenPayload = frozenSchedulePayload(previous, createPayload)
        } else {
          pendingOrderSubmission.value = orderSubmissionFor(createPayload, previous)
          if (!persistNewOrderDraft(savedDraftContext, true) && scheduleSource) {
            pendingOrderSubmission.value = previous
            return
          }
        }
        if (scheduleSource) {
          scheduleRetryVerified.value = false
          verifiedScheduleDraft.value = null
        }
        if (scheduleSource) submittedDraftRaw = scheduleDraftRaw
        else {
          try { if (savedDraftContext) submittedDraftRaw = window.localStorage.getItem(orderDraftKey(savedDraftContext)) }
          catch { /* Preserve the in-memory request identity. */ }
        }
      }
      const saved = currentOrder
        ? await cartonProcurementApi.updateOrder(currentOrder, {
          ...payload,
          reason: orderChangeReason.value.trim(),
        })
        : await cartonProcurementApi.createOrder(frozenPayload ?? {
          ...createPayload,
          request_id: pendingOrderSubmission.value!.requestId,
        })
      savedOrderNo = saved.order_no
      if (supplierSource && factoryId === selectedFactoryId.value && formGeneration === orderFormContextGeneration) {
        supplierOrderSource.value = { ...supplierSource, createdOrderNo: savedOrderNo }
        persistNewOrderDraft()
      }
      if (!currentOrder && savedDraftContext && !supplierSource) {
        // A late response may clear only the exact draft submitted by this form instance.
        let matchesSubmittedDraft = false
        try {
          const currentRaw = window.localStorage.getItem(orderDraftKey(savedDraftContext))
          if (submittedDraftRaw === undefined) throw new Error('无法确认提交时的本机草稿')
          if (currentRaw !== submittedDraftRaw) newerDraftPreserved = true
          else {
            matchesSubmittedDraft = true
            if (formGeneration === orderFormContextGeneration) { orderDraftSessionActive = false; hasStoredOrderDraft.value = false }
            removeOrderDraft(window.localStorage, savedDraftContext)
            singleScheduleDraftVersion.value++
          }
        }
        catch (error) {
          // If removal is unavailable but replacement is possible, leave a non-restorable marker.
          if (formGeneration === orderFormContextGeneration) orderDraftSessionActive = false
          if (matchesSubmittedDraft) {
            try { window.localStorage.setItem(orderDraftKey(savedDraftContext), JSON.stringify({ submittedOrderNo: savedOrderNo })) }
            catch { draftCleanupError = `本机草稿未能清除：${getApiErrorMessage(error)}。订单已保存，请勿再次提交该草稿。` }
          } else draftCleanupError = `无法核对并清除本机草稿：${getApiErrorMessage(error)}。订单已保存，请核对台账，勿重复提交。`
        }
      }
      if (factoryId !== selectedFactoryId.value || formGeneration !== orderFormContextGeneration) return
      replaceOrderState(saved)
      if (supplierSource) {
        await continueSupplierOrder({ ...supplierSource, createdOrderNo: savedOrderNo }, savedOrderNo)
        return
      }
      if (scheduleSource) {
        linkScheduleOrder(scheduleSource.row, saved)
      }
      void refreshMaster()
      rememberOrderFormMaterial()
      apiConnected.value = true
      showOrderModal.value = newerDraftPreserved && !scheduleSource
      actionMessage.value = currentOrder
        ? `正式纸箱订单 ${saved.order_no} 已按原因完成第 ${saved.revision} 版修订。`
        : `正式纸箱订单 ${saved.order_no} 已进入待发送，含 ${saved.lines.length} 条纸品明细；发送给供应商前仍可修改、追加或取消。`
      if (supplierReceiptReturnSource.value) {
        const receiptSource = supplierReceiptReturnSource.value
        if (await resumeSupplierSource(receiptSource)) supplierReceiptReturnSource.value = null
      }
      if (draftCleanupError) reportActionFailure(`订单 ${savedOrderNo} 已保存。${draftCleanupError}`, 'warning')
      else if (newerDraftPreserved) reportActionFailure(`订单 ${savedOrderNo} 已按提交时的内容保存；提交后修改的本机草稿已保留，请先核对台账，避免重复创建。`, 'warning')
    } catch (error) {
      if (factoryId !== selectedFactoryId.value || formGeneration !== orderFormContextGeneration) return
      if (savedOrderNo) {
        showOrderModal.value = false
        reportActionFailure(`订单 ${savedOrderNo} 已保存，但页面更新或操作日志读取失败：${getApiErrorMessage(error)}。请刷新台账查看，避免重复提交。${draftCleanupError}`, 'warning')
      } else {
        setOrderFeedback(`${currentOrder ? '订单修订' : '新建订单'}未完成（保存到服务器）：${getApiErrorMessage(error)}。${
          scheduleSource && pendingOrderSubmission.value ? '本机原草稿已保留，请先核实原提交。' : '如请求超时，请先核对台账再重试。'}`)
      }
    } finally {
      if (formGeneration === orderFormContextGeneration) savingOrder.value = false
    }
  }

  function setOrderFeedback(message: string) {
    orderFeedbackMessage.value = message
    reportActionFailure(message)
    void nextTick(() => orderFeedbackElement.value?.scrollIntoView?.({ block: 'nearest' }))
  }

  function resetOrderForm(kind: typeof editorKind.value = 'REGULAR') {
    const previousSuspend = suspendOrderDraft
    suspendOrderDraft = true
    orderDraftSessionActive = false
    editorKind.value = kind
    activeOrderDraftContext = currentOrderDraftContext.value
    orderDraftStatus.value = ''
    orderDraftStorageError.value = ''
    orderDraftNotice.value = ''
    orderDraftCustomerQuery.value = ''
    pendingOrderSubmission.value = null
    scheduleRetryVerified.value = false
    scheduleDraftRaw = undefined
    orderFeedbackMessage.value = ''
    chosenMaster.value = null
    orderForm.masterConfigAction = ''
    const remembered = readOrderFormMemory()
    editingOrderNo.value = ''
    copiedOrderNo.value = ''
    scheduleOrderSource.value = null
    supplierOrderSource.value = null
    orderChangeReason.value = ''
    orderForm.customerCode = ''
    orderForm.supplierId = ''
    orderForm.requesterName = ''
    orderForm.workshopId = ''
    orderForm.customerPo = ''
    orderForm.contractNo = ''
    orderForm.itemNo = ''
    orderForm.productName = ''
    orderForm.quantityBasis = kind === 'REGULAR' ? 'CALCULATED' : 'EXPLICIT'
    orderForm.orderQuantity = kind === 'REGULAR' ? 0 : ''
    orderForm.orderDate = businessTodayIso()
    orderForm.customerDueDate = ''
    orderForm.dueDate = ''
    orderDueDateManual.value = kind !== 'REGULAR'
    orderForm.rush = false
    orderForm.rushReason = ''
    orderForm.note = ''
    autoFilledProductName.value = ''
    historyItemSuggestions.value = []
    historyItemSuggestionsLoading.value = false
    showHistoryItemSuggestions.value = false
    selectedHistoryItemSource.value = null
    skipHistoryLookupFor('')
    orderForm.materials.splice(0, orderForm.materials.length, {
      id: 'FORM-MAT-1',
      packagingType: '',
      paperQuality: '',
      specification: '',
      unitsPerCarton: kind === 'REGULAR' && packagingScoped(selectedFactoryId.value) ? '' : remembered?.unitsPerCarton ?? 120,
      unit: remembered?.unit ?? '个',
      dimensionUnit: newPaperDimensionUnit.value,
      unitPrice: 0,
      currency: 'CNY',
      priceSource: 'manual',
      note: '',
    })
    blankOrderDraftFingerprint = orderDraftFormFingerprint(orderForm)
    suspendOrderDraft = previousSuspend
  }

  function openOrderModal(kind: typeof editorKind.value = 'REGULAR') {
    if (savingOrder.value || singleScheduleDraftBusy.value || (kind === 'REGULAR' ? !canIssuePurchaseOrders.value : !canCreateSpecial.value)) return
    const wasOpen = showOrderModal.value
    resetOrderForm(kind)
    orderDraftStatus.value = ''
    orderDraftNotice.value = ''
    const context = currentOrderDraftContext.value
    hasStoredOrderDraft.value = Boolean(context && readOrderDraft(window.localStorage, context))
    if (hasStoredOrderDraft.value) orderDraftStatus.value = waitingScheduleDraftChoice.value
      ? '上次排期下单的结果待核实，请核对原提交。'
      : '本机有未完成的草稿；点“继续上次草稿”恢复，或直接填写新单。'
    orderDraftSessionActive = true
    showOrderModal.value = true
    if (!wasOpen) void refreshResponsibilities()
  }

  function switchNewOrderKind(kind: string) {
    if (orderEditorKindLocked.value || kind === editorKind.value
      || (kind !== 'REGULAR' && kind !== 'SAMPLE' && kind !== 'WORKSHOP_MISC')
      || !orderEditorKinds.value.some(option => option.value === kind) || !persistNewOrderDraft()) return
    openOrderModal(kind)
    if (hasStoredOrderDraft.value) resumeNewOrderDraft()
  }

  function fillOrderFromSchedule(source: CartonImportPreviewRow, batchId: string, filename: string, note = '') {
    const saved = savedSingleScheduleDraft.value?.schedule
    if (saved && source.source_sheet && source.source_row != null && saved.batchId === batchId
      && saved.row.source_sheet === source.source_sheet && saved.row.source_row === source.source_row) {
      void resumeScheduleOrderDraft()
      return
    }
    if (!prepareOrderFromSource(true)) return
    scheduleOrderSource.value = { batchId, filename, row: { ...source } }
    orderForm.customerCode = customerCodeForSchedule(source) ?? ''
    orderForm.customerPo = scheduleCustomerPo(source)
    orderForm.contractNo = source.contract_no || source.reference || ''
    orderForm.itemNo = source.item_no || ''
    orderForm.productName = source.product_name || ''
    autoFilledProductName.value = orderForm.productName
    skipHistoryLookupFor(orderForm.itemNo.trim())
    orderForm.orderQuantity = Number(source.quantity) > 0 ? Number(source.quantity) : ''
    orderForm.customerDueDate = /^\d{4}-\d{2}-\d{2}$/.test(source.customer_due_date || '') ? source.customer_due_date! : ''
    orderForm.note = [note, ['加单', '改单'].includes(source.order_type?.trim() ?? '') ? `业务排期订单类型：${source.order_type!.trim()}` : '',
      `来源业务排期：${filename} · ${source.source_sheet || '来源表'} 第 ${source.source_row ?? ''} 行`,
      source.source_reference ? `业务 SO：${source.source_reference}` : '', source.carton_rule ? `原表装箱：${source.carton_rule}` : '',
      source.split_source ? `拆单来源：${source.split_source}` : '',
      source.source_item_no ? `原表产品编号：${source.source_item_no}` : '',
      source.source_customer_due_date ? `原表走货期：${source.source_customer_due_date}` : ''].filter(Boolean).join('；')
    const packing = (source.carton_rule || '').trim().match(/^(\d+(?:\.\d+)?)(?:\s*[/／]\s*(\d+(?:\.\d+)?))?$/)
    if (packing) {
      const counts = packing[2] === undefined ? [{ type: '外箱', count: Number(packing[1]) }]
        : [{ type: '内箱', count: Number(packing[1]) }, { type: '外箱', count: Number(packing[2]) }]
      const lines = counts.filter(item => item.count > 0).map((item, index) => ({
        ...orderForm.materials[0]!, id: `FORM-SCHEDULE-${index + 1}`, packagingType: item.type,
        unitsPerCarton: item.count, unit: '个',
      }))
      if (lines.length) orderForm.materials.splice(0, orderForm.materials.length, ...lines)
      else orderForm.materials[0]!.unitsPerCarton = ''
    } else orderForm.materials[0]!.unitsPerCarton = ''
    showOrderModal.value = true
  }

  function copyOrderInformation(orderNo: string) {
    if (!apiConnected.value || !canIssuePurchaseOrders.value || savingOrder.value) return
    const order = orderRecords.value.find(item => item.order_no === orderNo && item.factory_id === selectedFactoryId.value)
    if (!order) {
      reportActionFailure('未找到当前厂区需要复制的正式订单，请刷新后重试。')
      return
    }
    if (!responsibleForCustomer(order.customer_code)) {
      reportActionFailure('该客户未分配给你，请联系主管分配后再复制下单。')
      return
    }
    openOrderMoreMenu.value = ''
    if (!prepareOrderFromSource()) return
    copiedOrderNo.value = order.order_no
    orderForm.customerCode = order.customer_code
    orderForm.supplierId = order.supplier_id
    orderForm.requesterName = order.requester_name || ''
    orderForm.workshopId = order.workshop_id || ''
    orderForm.customerPo = order.customer_po || ''
    orderForm.contractNo = order.contract_no
    orderForm.itemNo = order.item_no
    orderForm.productName = order.product_name
    autoFilledProductName.value = order.product_name
    skipHistoryLookupFor(order.item_no.trim())
    orderForm.quantityBasis = order.quantity_basis || 'CALCULATED'
    orderForm.orderQuantity = order.product_order_quantity == null ? '' : Number(order.product_order_quantity)
    orderForm.note = order.note
    orderForm.materials.splice(0, orderForm.materials.length, ...order.lines.map((line, index) => ({
      id: `FORM-COPY-${index + 1}-${Date.now()}`,
      requiredQuantity: Number(line.required_quantity),
      packagingType: line.packaging_type,
      paperQuality: line.paper_quality,
      specification: line.specification,
      quantityRule: line.quantity_rule ? { ...line.quantity_rule } : null,
      unitsPerCarton: line.usage_quantity == null ? '' as const : Number(line.usage_quantity),
      netWeight: line.net_weight_kg == null ? '' as const : Number(line.net_weight_kg),
      grossWeight: line.gross_weight_kg == null ? '' as const : Number(line.gross_weight_kg),
      unit: line.unit,
      dimensionUnit: line.dimension_unit,
      unitPrice: Number(line.unit_price),
      currency: line.currency,
      priceSource: line.price_source,
      note: line.note,
      processNote: line.process_note,
    })))
    showOrderModal.value = true
  }

  function openEditOrderModal(orderNo: string) {
    const order = orderRecords.value.find((item) => item.order_no === orderNo)
    if (!order) {
      reportActionFailure('未找到需要修改的正式订单，请刷新后重试。')
      return
    }
    if (!canEditDraft(orderNo)) {
      reportActionFailure('订单确认并锁定后不能再修改。')
      return
    }
    if (!persistNewOrderDraft()) return
    orderDraftSessionActive = false
    editorKind.value = order.order_kind || 'REGULAR'
    editingOrderNo.value = order.order_no
    chosenMaster.value = packagingScoped(selectedFactoryId.value) && order.master_config_id ? {id:order.master_config_id,revision:order.master_config_revision||0,code:order.item_no} : null
    orderForm.masterConfigAction = order.master_config_action || ''
    orderFeedbackMessage.value = ''
    copiedOrderNo.value = ''
    scheduleOrderSource.value = null
    orderChangeReason.value = '修正订单录入信息'
    orderForm.customerCode = order.customer_code
    orderForm.supplierId = order.supplier_id
    orderForm.requesterName = order.requester_name || ''
    orderForm.workshopId = order.workshop_id || ''
    orderForm.customerPo = order.customer_po || ''
    orderForm.contractNo = order.contract_no
    orderForm.itemNo = order.item_no
    orderForm.productName = order.product_name
    orderForm.quantityBasis = order.quantity_basis || 'CALCULATED'
    orderForm.orderQuantity = order.product_order_quantity == null ? '' : Number(order.product_order_quantity)
    orderForm.orderDate = order.order_date
    orderForm.customerDueDate = order.customer_due_date ?? ''
    orderForm.dueDate = order.due_date
    orderDueDateManual.value = Boolean(order.plan_date_manual) || orderForm.dueDate !== (orderForm.customerDueDate ? derivePlanDueDate(orderForm.orderDate, orderForm.customerDueDate, orderLeadDays.value) : '')
    orderForm.note = order.note
    orderForm.materials.splice(0, orderForm.materials.length, ...order.lines.map((line) => ({
      id: line.id,
      requiredQuantity: Number(line.required_quantity),
      packagingType: line.packaging_type,
      paperQuality: line.paper_quality,
      specification: line.specification,
      quantityRule: line.quantity_rule ? { ...line.quantity_rule } : null,
      unitsPerCarton: line.usage_quantity == null ? '' as const : Number(line.usage_quantity),
      netWeight: line.net_weight_kg == null ? '' as const : Number(line.net_weight_kg),
      grossWeight: line.gross_weight_kg == null ? '' as const : Number(line.gross_weight_kg),
      unit: line.unit,
      dimensionUnit: line.dimension_unit,
      unitPrice: Number(line.unit_price),
      currency: line.currency,
      priceSource: line.price_source,
      note: line.note,
      processNote: line.process_note,
    })))
    showOrderModal.value = true
  }

  const orderFormQuantityLines = computed(() => orderForm.materials.map(line => ({
    packaging_type: line.packagingType, specification: line.specification, usage_quantity: line.unitsPerCarton, quantity_rule: line.quantityRule,
  })))
  const orderFormDemands = computed(() => paperDemands(orderForm.orderQuantity, orderFormQuantityLines.value))
  function suggestOrderQuantityMode(material: OrderDraftMaterial, index: number) {
    if (editingOrderStructureLocked.value || orderForm.quantityBasis === 'EXPLICIT') return
    const rule = ruleForPaperChange(orderFormQuantityLines.value, index)
    if (rule) material.quantityRule = rule
  }
  function manualOrderQuantity(material: OrderDraftMaterial, value: string) {
    material.quantityRule = { mode: 'PACKING', ...material.quantityRule, manual_quantity: value }
  }
  function restoreOrderQuantity(material: OrderDraftMaterial) {
    if (material.quantityRule) material.quantityRule = { ...material.quantityRule, manual_quantity: null }
  }

  function addOrderMaterialLine() {
    orderForm.materials.push({
      id: `FORM-MAT-${createRandomUuid()}`,
      packagingType: '',
      paperQuality: '',
      specification: '',
      requiredQuantity: '',
      unitsPerCarton: orderForm.quantityBasis === 'EXPLICIT' ? '' : 1,
      unit: '张',
      dimensionUnit: newPaperDimensionUnit.value,
      unitPrice: 0,
      currency: 'CNY',
      priceSource: 'manual',
      note: '',
    })
  }

  function removeOrderMaterialLine(index: number) {
    if (orderForm.materials.length === 1) {
      reportActionFailure('一张合同至少需要保留一条纸品明细。')
      return
    }
    orderForm.materials.splice(index, 1)
    orderForm.materials.forEach(line => { line.quantityRule = referencesAfterRemoval(line.quantityRule, index) })
  }

  function getOrderFormGeneration() { return orderFormContextGeneration }

  function invalidateScheduleDraftTab() {
    scheduleDraftTabGeneration++
    verifiedScheduleDraft.value = null
  }

  function resetEditorIdentity(resetSupplierConfirmation: () => void) {
    persistNewOrderDraft()
    orderFormContextGeneration++
    scheduleDraftRead++
    verifiedScheduleDraft.value = null
    singleScheduleDraftBusy.value = false
    savingOrder.value = false
    supplierReceiptReturnSource.value = null
    resetSupplierConfirmation()
    showOrderModal.value = false
    resetOrderForm()
    invalidateHistoryGeneration()
  }

  function watchOrderEditorHeader() {
    watch(showOrderModal, open => { if (open && apiConnected.value) void refreshMaster() })
    watch(() => ({
      open:showOrderModal.value, editing:editingOrderNo.value, factory:selectedFactoryId.value,
      item:orderForm.itemNo.trim(), amount:outerCount(formPackagingLines(orderForm.materials)),basis:orderForm.quantityBasis,
      source:scheduleOrderSource.value ? JSON.stringify([scheduleOrderSource.value.batchId,scheduleOrderSource.value.row.source_sheet,scheduleOrderSource.value.row.source_row]) : '',
      content:JSON.stringify([orderForm.productName.trim(),paperSignature(formPackagingLines(orderForm.materials))]),
      selected:chosenMaster.value?.id||'',
      current:masterRecords().find(r=>r.id===chosenMaster.value?.id),
    }), (now,old) => {
      if (!now.open || frozenScheduleSubmission.value || editingOrderStructureLocked.value) return
      if (!packagingScoped(now.factory) || specialEditor.value) {
        if (chosenMaster.value && chosenMaster.value.code !== now.item) chosenMaster.value=null
        orderForm.masterConfigAction=''
        return
      }
      if(now.basis==='EXPLICIT') {chosenMaster.value=null;orderForm.masterConfigAction='';return}
      const sameEditor=old.open && old.editing===now.editing
      const identityChanged=sameEditor && (old.factory!==now.factory || old.item!==now.item || old.amount!==now.amount || old.source!==now.source)
      if(chosenMaster.value && (chosenMaster.value.code!==now.item
         || (sameEditor && old.factory!==now.factory)
         || (now.current && (now.current.status!=='ACTIVE' || now.current.revision!==chosenMaster.value.revision || outerCount(now.current.data.lines||[])!==now.amount)))) {
        chosenMaster.value=null
        orderForm.masterConfigAction=''
        return
      }
      // A choice is made against a particular set of paper data and scope, not
      // against a permanent radio button. Never clear any typed paper fields.
      if(identityChanged || (sameEditor && (old.content!==now.content || old.selected!==now.selected))) orderForm.masterConfigAction=''
      const changed=!!now.current && packagingChanged(now.current,formPackagingLines(orderForm.materials),orderForm.productName)
      orderForm.masterConfigAction=visiblePackagingAction(orderForm.masterConfigAction,!!chosenMaster.value,changed)
    }, {flush:'post'})
  }

  function watchEditorDraftLifecycle() {
    watch(canIssuePurchaseOrders, allowed => {
      if (!allowed && !specialEditor.value && showOrderModal.value) {
        persistNewOrderDraft()
        orderFormContextGeneration++
        savingOrder.value = false
        showOrderModal.value = false
        resetOrderForm()
      }
    })
    watch([showOrderModal, scheduleOrderSource, selectedFactoryId], () => { purchaseCheckGeneration.value = null }, { flush: 'sync' })
    watch([orderForm, orderDraftCustomerQuery, copiedOrderNo, scheduleOrderSource, chosenMaster, selectedHistoryItemSource], () => {
      const context = currentOrderDraftContext.value
      if (showOrderModal.value && context && activeOrderDraftContext && orderDraftKey(context) === orderDraftKey(activeOrderDraftContext)) persistNewOrderDraft()
    }, { deep: true, flush: 'sync' })
    watch(showOrderModal, open => { if (!open) persistNewOrderDraft() }, { flush: 'sync' })
    function preserveOrderDraftOnPageExit() { persistNewOrderDraft() }
    function updateSingleScheduleDraft(event: StorageEvent) {
      const context = regularDraftContext.value
      if (context && (event.key === null || event.key === orderDraftKey(context))) {
        singleScheduleDraftVersion.value++
        verifiedScheduleDraft.value = null
        scheduleRetryVerified.value = false
      }
    }
    window.addEventListener('pagehide', preserveOrderDraftOnPageExit)
    window.addEventListener('beforeunload', preserveOrderDraftOnPageExit)
    window.addEventListener('storage', updateSingleScheduleDraft)
    onBeforeUnmount(() => {
      persistNewOrderDraft()
      orderFormContextGeneration++
      scheduleDraftRead++
      orderDraftSessionActive = false
      window.removeEventListener('pagehide', preserveOrderDraftOnPageExit)
      window.removeEventListener('beforeunload', preserveOrderDraftOnPageExit)
      window.removeEventListener('storage', updateSingleScheduleDraft)
    })
  }

  return {
    confirmSchedulePurchase, orderEditorKinds, orderEditorKindLocked, orderCreateLabel,
    orderDraftStatus, orderDraftStorageError, orderDraftNotice, hasStoredOrderDraft,
    orderDraftCustomerQuery, singleScheduleDraftBusy, scheduleRetryVerified, verifiedScheduleDraft,
    frozenScheduleSubmission, savedSingleScheduleDraft, waitingScheduleDraftChoice,
    editingOrderRecord, orderMasterRules, orderLeadDays, orderDueDateManual, orderSafetyLeadWarning,
    editingOrderStructureLocked, closeOrderForm, resumeNewOrderDraft, clearNewOrderDraft,
    resumeScheduleOrderDraft, openVerifiedScheduleDraftSource, discardVerifiedScheduleDraft,
    prepareOrderFromSource, orderFromSupplierDelivery, finishSupplierOrderSource, createLocalOrder,
    resetOrderForm, openOrderModal, switchNewOrderKind, fillOrderFromSchedule, copyOrderInformation,
    openEditOrderModal, orderFormQuantityLines, orderFormDemands, suggestOrderQuantityMode,
    manualOrderQuantity, restoreOrderQuantity, addOrderMaterialLine, removeOrderMaterialLine,
    historyItemMatchLabel, applyHistoryItemSuggestion, watchOrderItemHistory,
    cancelHistoryItemSearch, getOrderFormGeneration, invalidateScheduleDraftTab, resetEditorIdentity,
    watchOrderEditorHeader, watchEditorDraftLifecycle,
  }
}
