import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { cartonProcurementApi, type CartonAuditEventResponse } from '@/api/cartonProcurement'
import { getApiErrorMessage } from '@/lib/http'

interface Options {
  factory: () => string
  user: () => string | undefined
  tab: () => string
  orderNumber: (orderId: string) => string | undefined
}

export function useCartonAuditLog(options: Options) {
  const auditRecords = ref<CartonAuditEventResponse[]>([])
  const auditSearch = ref('')
  const auditEventFilter = ref('ALL')
  const auditActorFilter = ref('ALL')
  const auditDateFrom = ref('')
  const auditDateTo = ref('')
  const auditPage = ref(1), auditTotal = ref(0), auditSort = ref('DESC'), auditLoading = ref(false), auditError = ref('')
  const auditPageRows = ref<CartonAuditEventResponse[]>([]), auditLabels = ref<Record<string, string>>({}), auditActors = ref<{ id: string; name: string }[]>([])
  const auditDetails = ref<Record<string, CartonAuditEventResponse>>({}), auditDetailErrors = ref<Record<string, string>>({}), auditDetailBusy = ref<Record<string, boolean>>({})
  async function expandAudit(row: CartonAuditEventResponse, event: Event) {
    if (!(event.target as HTMLDetailsElement).open) { delete auditDetailErrors.value[row.id]; return }
    if (auditDetails.value[row.id] || auditDetailBusy.value[row.id] || auditDetailErrors.value[row.id]) return
    const token = auditSequence, factory = options.factory()
    auditDetailBusy.value[row.id] = true; delete auditDetailErrors.value[row.id]
    try {
      const detail = await cartonProcurementApi.auditDetail(factory, row.id)
      if (token === auditSequence && factory === options.factory()) auditDetails.value[row.id] = detail
    } catch (cause) { if (token === auditSequence) auditDetailErrors.value[row.id] = getApiErrorMessage(cause) }
    finally { if (token === auditSequence) auditDetailBusy.value[row.id] = false }
  }
  let auditSequence = 0, auditTimer: ReturnType<typeof setTimeout> | undefined
  async function loadAuditPage() {
    if (options.tab() !== 'audit') return
    const token = ++auditSequence, factory = options.factory(), viewer = options.user()
    auditDetails.value = {}; auditDetailErrors.value = {}; auditDetailBusy.value = {}
    auditLoading.value = true; auditError.value = ''; auditPageRows.value = []
    try {
      const result = await cartonProcurementApi.listAuditEventsPage(factory, { search: auditSearch.value.trim(), event_type: auditEventFilter.value === 'ALL' ? '' : auditEventFilter.value, actor_user_id: auditActorFilter.value === 'ALL' ? '' : auditActorFilter.value, date_from: auditDateFrom.value, date_to: auditDateTo.value, sort: auditSort.value, limit: 50, offset: (auditPage.value - 1) * 50 })
      if (token !== auditSequence || factory !== options.factory() || viewer !== options.user()) return
      auditPageRows.value = result.items; auditTotal.value = result.total; auditLabels.value = result.event_types; auditActors.value = result.actors
    } catch (cause) { if (token === auditSequence) auditError.value = getApiErrorMessage(cause) }
    finally { if (token === auditSequence) auditLoading.value = false }
  }
  watch([auditSearch, auditEventFilter, auditActorFilter, auditDateFrom, auditDateTo, auditSort], () => {
    auditSequence++; auditPage.value = 1; auditPageRows.value = []
    if (auditTimer) clearTimeout(auditTimer)
    if (options.tab() === 'audit') auditTimer = setTimeout(() => void loadAuditPage(), 200)
  })
  onBeforeUnmount(() => { auditSequence++; if (auditTimer) clearTimeout(auditTimer) })
  const auditEventOptions = computed(() => [...new Set([...Object.keys(auditLabels.value), ...auditRecords.value.map(row => row.event_type)])].sort())
  const auditActorOptions = computed(() => auditActors.value)
  const visibleAuditRecords = computed(() => auditPageRows.value)
  const hasAuditFilters = computed(() => Boolean(
    auditPage.value > 1
    || auditSort.value !== 'DESC'
    || auditSearch.value
    || auditEventFilter.value !== 'ALL'
    || auditActorFilter.value !== 'ALL'
    || auditDateFrom.value
    || auditDateTo.value,
  ))

  function auditEventLabel(eventType: string) {
    const serverLabel = auditLabels.value[eventType]
    return ({
      ORDER_DATES_CHANGED: '订单交期调整', ORDER_RUSH_MARKED: '标记催货', ORDER_RUSH_CLEARED: '取消催货', SUPPLIER_CANCELLATION_ACKNOWLEDGED: '供应商收到取消通知',
      SUPPLIER_SHIPMENT_DEFERRED: '暂未到货，继续待收', SUPPLIER_SHIPMENT_NON_ARRIVAL_REOPENED: '更正未到货，重新待收',
      CARTON_MARK_ASSOCIATIONS_SAVED: '箱唛资料关联订单', CARTON_MARK_REQUEST_SAVED: '箱唛资料请求留证', CARTON_MARK_ASSET_CREATED: '箱唛原文件上传', CARTON_MARK_ASSET_BOUND: '箱唛关联订单', CARTON_MARK_ASSET_RESTORED: '箱唛资料恢复', CARTON_MARK_ASSET_ARCHIVED: '箱唛资料归档', CARTON_MARK_ASSET_CLASSIFIED: '箱唛分类与版本确认',
      FEEDBACK_CREATED: '员工问题反馈', FEEDBACK_REPLIED: '管理员回复反馈', FEATURE_UPDATE_PUBLISHED: '发布功能变动',
      SUPPLIER_PAPER_ACCEPTED: '供应商纸品接单', SUPPLIER_SHIPMENT_CREATED: '供应商确认发货', SUPPLIER_SHIPMENT_RECEIVED: '仓库核实收货', SUPPLIER_SHIPMENT_NOT_RECEIVED: '仓库未收到', SUPPLIER_SHIPMENT_RECEIPT_REVERSED: '收料冲销待更正', SUPPLIER_SHIPMENT_LINE_LINKED: '无单纸品关联订单',
      MASTER_DATA_SAVED: '基础资料维护',
      MASTER_LOCATION_UPDATED: '仓位资料维护',
      INVENTORY_LOCATION_CREATED: '仓位建档',
      ORDER_CONTRACT_MERGED: '订单归入新合同', CONTRACT_MERGE_CREATED: '合单新建合同',
      ORDER_CREATED: '订单创建确认',
      ORDER_SUBMITTED_SUPPLIER: '发送供应商',
      PURCHASE_ORDER_ISSUED: '供应商采购单生成',
      PURCHASE_ORDER_BASELINE_BACKFILLED: '既有订单供应商历史基线补录',
      HISTORY_ORDER_PLACED: '历史已下单转待收料',
      HISTORY_ORDER_MATERIAL_COMPLETED: '收料补齐历史纸品资料',
      ORDER_UPDATED: '订单修改',
      ORDER_APPENDED: '追加订单',
      ORDER_REPLENISHED: '补单并出库',
      HISTORY_ORDER_DELETED: '删除历史订单',
      ORDER_DELETED: '删除订单',
      ORDER_REDUCED: '订单减单 / 退单',
      ORDER_CANCELLED: '订单取消',
      ORDER_RETURNED: '订单退单',
      RETURN_DATE_RECORDED: '实际退货日期记录',
      RETURN_DATE_CORRECTED: '实际退货日期更正',
      RECEIPT_CREATED: '收料单创建',
      RECEIPT_DRAFT_CREATED: '收料草稿创建',
      RECEIPT_CONFIRMED: '收料确认入库',
      RECEIPT_REPLENISHMENT_LINKED: '补货关联补单及计费责任',
      RECEIPT_ORDINARY_CLASSIFIED: '收料确认为普通采购',
      RECEIPT_REVERSED: '收料作废 / 冲销',
      INVENTORY_MOVEMENT_CREATED: '库存流水登记',
      INVENTORY_PRICE_CONFIRMED: '入库单价核实',
      INVENTORY_LOCATION_CHANGED: '库存调仓',
      STOCKTAKE_CREATED: '生成盘点单',
      STOCKTAKE_SAVE: '盘点草稿保存',
      STOCKTAKE_CONFIRM: '盘点确认提交并入账',
      STOCKTAKE_SUBMIT: '盘点提交复核',
      STOCKTAKE_APPROVE: '盘点复核入账',
      STOCKTAKE_RETURN: '盘点退回重盘',
      STOCKTAKE_CANCEL: '盘点取消',
      INVENTORY_BULK_OUTBOUND_CREATED: '批量出库',
      INVENTORY_MOVEMENT_REVERSED: '库存流水冲销',
      OPENING_RETURN_SOURCE_VERIFIED: '核实期初库存退货来源',
      HISTORY_INVENTORY_IMPORTED: '历史库存导入',
      HISTORY_INVENTORY_BATCH_REVERSED: '期初库存整批撤销',
      IMPORT_BATCH_CREATED: '导入批次创建',
      SCHEDULE_IMPORT_UNDONE: '整批撤销排期导入',
      UNMATCHED_DELIVERY_IMPORT_DELETED: '未匹配送货导入删除',
      EXCEPTION_STATUS_UPDATED: '异常状态更新',
      CLOSING_GENERATED: '月结草稿生成',
      CLOSING_PENDING: '月结提交核对',
      CLOSING_CONFIRMED: '月结确认',
      CLOSING_LOCKED: '最终锁账',
      CLOSING_UNLOCKED: '主管解锁月结',
      CARTON_MARK_TEMPLATE_CREATED: '唛头模板创建',
      CARTON_MARK_TEMPLATE_RECHECKED: '唛头模板复核',
    } as Record<string, string>)[eventType] ?? (serverLabel && serverLabel !== eventType ? serverLabel : '其他纸箱操作')
  }

  function auditEntityLabel(row: CartonAuditEventResponse) {
    const detail = row.detail
    const orderNo = row.entity_type === 'carton_order'
      ? options.orderNumber(row.entity_id)
      : ''
    return String(detail.order_no || orderNo || detail.receipt_no || detail.document_no || row.entity_id)
  }

  function clearAuditFilters() {
    auditPage.value = 1
    auditSort.value = 'DESC'
    auditSearch.value = ''
    auditEventFilter.value = 'ALL'
    auditActorFilter.value = 'ALL'
    auditDateFrom.value = ''
    auditDateTo.value = ''
  }

  function auditDetailSummary(detail: Record<string, unknown>) {
    if (typeof detail.to_location === 'string') {
      return `${detail.customer_name || ''} · 合同 ${detail.contract_no || '—'} · 货号 ${detail.item_no || '—'} · 仓位：${detail.from_location || '未设置'} → ${detail.to_location} · ${detail.reason || ''}`
    }
    const preferredKeys = ['reason', 'change_reason', 'additional_quantity', 'reduction_quantity', 'before_quantity', 'after_quantity', 'old_quantity', 'new_quantity', 'status', 'receipt_no', 'document_no', 'count']
    const entries = preferredKeys
      .filter((key) => detail[key] !== undefined && detail[key] !== null && detail[key] !== '')
      .map((key) => `${({
        reason: '原因',
        change_reason: '修改原因',
        additional_quantity: '追加数量',
        reduction_quantity: '减少数量',
        before_quantity: '调整前数量',
        after_quantity: '调整后数量',
        old_quantity: '原数量',
        new_quantity: '新数量',
        status: '状态',
        receipt_no: '收料单',
        document_no: '单据号',
        count: '条数',
      } as Record<string, string>)[key] ?? key}：${String(detail[key])}`)
    const before = detail.before && typeof detail.before === 'object' ? detail.before as Record<string, unknown> : null
    const after = detail.after && typeof detail.after === 'object' ? detail.after as Record<string, unknown> : null
    if (before && after) {
      const changeLabels: Record<string, string> = {
        customer_code: '客户',
        contract_no: '合同号',
        item_no: '货号',
        product_order_quantity: '产品数量',
        order_date: '下单日期',
        customer_due_date: '客户交期',
        due_date: '计划交期',
        note: '备注',
        lines: '纸品明细',
      }
      const changes = Object.keys(changeLabels)
        .filter((key) => JSON.stringify(before[key]) !== JSON.stringify(after[key]))
        .map((key) => key === 'lines'
          ? `${changeLabels[key]}已变更`
          : `${changeLabels[key]}：${String(before[key] ?? '—')} → ${String(after[key] ?? '—')}`)
      if (changes.length) entries.push(`变更：${changes.join('；')}`)
    }
    return entries.join(' · ') || JSON.stringify(detail)
  }

  function watchAuditPage() {
    watch([options.tab, auditPage], () => { void loadAuditPage() }, { immediate: true })
  }
  function resetAuditScope() {
    auditSearch.value = ''
    auditSequence++; auditPageRows.value = []; auditLabels.value = {}; auditActors.value = []; auditTotal.value = 0; auditPage.value = 1
  }
  function invalidateAudit() { auditSequence++ }

  return {
    auditRecords, auditSearch, auditEventFilter, auditActorFilter, auditDateFrom, auditDateTo, auditPage,
    auditTotal, auditSort, auditLoading, auditError, auditDetails, auditDetailErrors, auditDetailBusy,
    expandAudit, loadAuditPage, auditEventOptions, auditActorOptions, visibleAuditRecords, hasAuditFilters,
    auditEventLabel, auditEntityLabel, clearAuditFilters, auditDetailSummary, watchAuditPage,
    resetAuditScope, invalidateAudit,
  }
}
