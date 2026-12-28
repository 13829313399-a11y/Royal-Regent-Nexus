import { isCartonSite } from '@/features/carton-procurement/cartonSites'
import { computed, nextTick, ref, shallowRef, watch } from 'vue'
import type { CartonReviewDialogRow } from '@/components/CartonInspectionReviewDialog.vue'
import { cartonProcurementApi, type CartonImportPreviewRow, type CartonOrderResponse } from '@/api/cartonProcurement'
import { getApiErrorMessage } from '@/lib/http'
import { readScheduleSource, readScheduleSources, schedulePoint, schedulePointKey, type ScheduleCandidateOrder, type SchedulePoint, type ScheduleSummaryRow } from './scheduleSummary'
import { readScheduleBatchDraft, scheduleBatchDraftKey, scheduleSourceKey, SCHEDULE_BATCH_LIMIT, type ScheduleBatchPreview } from './scheduleBatch'

interface SummaryActions {
  scope: () => { factory: string; viewer: string; revision: number; active: boolean; draftIdentity: string }
  canOrder: (customer: string) => boolean
  canMark: (customer: string) => boolean
  canReadOrders?: () => boolean
  openOrderForm: (row: CartonImportPreviewRow, batchId: string, filename: string) => void
  openBatchForm: (preview: ScheduleBatchPreview[], raw: string | null) => void
  resumeBatch: (raw: string | null) => void
  openLinkedOrder: (order: CartonOrderResponse) => void
  saved: (message: string) => void
  failure: (message: string, tone?: 'error' | 'warning') => void
}

export function useCartonScheduleSummaryActions(actions: SummaryActions) {
  const busy = ref(false)
  const reviewRows = shallowRef<ScheduleSummaryRow[]>([])
  const manualRows = shallowRef<ScheduleSummaryRow[]>([])
  const candidateRow = shallowRef<ScheduleSummaryRow | null>(null)
  const completed = shallowRef<string[]>([])
  const dialogError = ref('')
  let trigger: HTMLElement | null = null

  const dialogOpen = computed(() => Boolean(reviewRows.value.length || manualRows.value.length || candidateRow.value))
  watch(() => {
    const { factory, viewer, active, revision } = actions.scope()
    return [factory, viewer, active, revision] as const
  }, closeDialog)

  function rememberTrigger(event?: MouseEvent) {
    trigger = event?.currentTarget instanceof HTMLElement ? event.currentTarget : null
  }

  function closeDialog() {
    const previous = trigger
    trigger = null
    reviewRows.value = []
    manualRows.value = []
    candidateRow.value = null
    dialogError.value = ''
    if (previous) void nextTick(() => {
      if (previous.isConnected && actions.scope().active && !dialogOpen.value) previous.focus()
    })
  }

  function saved(message: string, ids: string[] = []) {
    completed.value = ids
    closeDialog()
    actions.saved(message)
  }

  function consumeCompleted() {
    const ids = completed.value
    completed.value = []
    return ids
  }

  async function run(action: (factory: string, current: () => boolean) => Promise<void>) {
    if (busy.value) return
    const initial = actions.scope()
    if (!initial.active) return
    const current = () => {
      const scope = actions.scope()
      return scope.active && scope.factory === initial.factory && scope.viewer === initial.viewer && scope.revision === initial.revision
    }
    busy.value = true
    dialogError.value = ''
    try {
      await action(initial.factory, current)
    } catch (cause) {
      if (current()) {
        const message = getApiErrorMessage(cause)
        if (dialogOpen.value) dialogError.value = message
        else actions.failure(message)
      }
    } finally {
      busy.value = false
    }
  }

  function order(row: ScheduleSummaryRow) {
    const point = schedulePoint(row)
    if (!point || !row.can_order || !actions.canOrder(row.customer_code)) return
    return run(async (factory, current) => {
      const source = await readScheduleSource(factory, point)
      if (current() && actions.canOrder(row.customer_code)) actions.openOrderForm(source.row, point.batch_id, source.filename)
    })
  }

  function batch(rows: ScheduleSummaryRow[]) {
    if (!rows.length || rows.length > SCHEDULE_BATCH_LIMIT || rows.some(row => !row.can_order || !actions.canOrder(row.customer_code))) return
    return run(async (factory, current) => {
      const { draftIdentity: identity } = actions.scope()
      const raw = window.localStorage.getItem(scheduleBatchDraftKey(identity, factory))
      const saved = readScheduleBatchDraft({ getItem: () => raw }, identity, factory)
      const points = rows.map(schedulePoint)
      if (points.some(point => !point)) throw new Error('选中的排期缺少原表行号')
      const evidence = await readScheduleSources(factory, points as SchedulePoint[])
      if (!current() || rows.some(row => !actions.canOrder(row.customer_code))) return
      const preview = evidence.map((result, index) => ({ batchId: rows[index]!.batch_id,
        source: { ...result.row, customer_code: result.row.schedule_customer_code || result.row.customer_code } }))
      const sameSources = saved?.preview.length === preview.length &&
        saved.preview.every(old => preview.some(row => scheduleSourceKey(row) === scheduleSourceKey(old)))
      if (saved && (saved.attempt || !sameSources)) {
        actions.resumeBatch(raw)
        actions.failure('已打开本机原草稿。请先办完原草稿，再提交当前勾选。', 'warning')
        return
      }
      actions.openBatchForm(preview, raw)
    })
  }

  function mark(row: ScheduleSummaryRow) {
    const point = schedulePoint(row)
    if (!point || !row.can_order || !actions.canMark(row.customer_code)) return
    return run(async (factory, current) => {
      await cartonProcurementApi.setScheduleOrderMark(factory, point.batch_id, point.source_sheet, point.source_row, true)
      if (current()) saved('已标记该排期下单。', [schedulePointKey(row)])
    })
  }

  function bulkMark(rows: ScheduleSummaryRow[], event?: MouseEvent) {
    const { factory, active } = actions.scope()
    if (!active || busy.value || dialogOpen.value || !rows.length || rows.length > SCHEDULE_BATCH_LIMIT ||
      rows.some(row => row.factory_id !== factory || !schedulePoint(row) || !actions.canMark(row.customer_code))) return
    if (!isCartonSite(factory) && rows.some(row => row.manual_mark_action === 'CORRECT')) {
      if (!rows.every(row => row.can_order || (row.manual_ordered && row.manual_mark_action === 'CORRECT'))) return
      if (rows.some(row => row.batch_id !== rows[0]!.batch_id)) {
        actions.failure('复核人工标记时，请选择同一个原批次的排期。', 'warning')
        return
      }
      rememberTrigger(event)
      manualRows.value = rows
      return
    }
    if (!rows.every(row => row.can_order)) return
    return run(async (factory, current) => {
      const points = rows.map(schedulePoint)
      if (points.some(point => !point)) throw new Error('选中的排期缺少原表行号')
      const result = await cartonProcurementApi.setEffectiveScheduleOrderMarks(factory, points as SchedulePoint[])
      if (current()) saved(`已标记 ${result.changed_count} 条排期下单。`, rows.map(schedulePointKey))
    })
  }

  function review(row: ScheduleSummaryRow, event?: MouseEvent) {
    const point = schedulePoint(row)
    if (!point || !row.can_review || !actions.canMark(row.customer_code)) return
    if (row.review_decision) return bulkReview([row], event)
    return run(async (factory, current) => {
      await cartonProcurementApi.reviewScheduleChange(factory, point.batch_id, point.source_sheet, point.source_row, undefined, row.review_fingerprint || undefined)
      if (current()) saved('已确认核对。', [schedulePointKey(row)])
    })
  }

  function bulkReview(rows: ScheduleSummaryRow[], event?: MouseEvent) {
    const { active, factory } = actions.scope()
    if (!active || !isCartonSite(factory) || busy.value || dialogOpen.value || !rows.length ||
      rows.length > SCHEDULE_BATCH_LIMIT || rows.some(row => !scheduleReviewDialogRow(row, false, false) ||
        !actions.canMark(row.customer_code))) return
    rememberTrigger(event)
    reviewRows.value = rows
  }

  function openManualMark(row: ScheduleSummaryRow, event?: MouseEvent) {
    const { active, factory } = actions.scope()
    if (!active || row.factory_id !== factory || busy.value || dialogOpen.value || !row.manual_ordered ||
      !row.manual_mark_action || !schedulePoint(row) || !actions.canMark(row.customer_code)) return
    if (row.manual_mark_action === 'REVOKE') {
      const point = schedulePoint(row)!
      return run(async (factory, current) => {
        await cartonProcurementApi.setEffectiveScheduleOrderMarks(factory, [point], false)
        if (current()) saved('已撤销人工已下单标记。', [schedulePointKey(row)])
      })
    }
    rememberTrigger(event)
    manualRows.value = [row]
  }

  function submitManualMark(marked: boolean, reason: string) {
    const rows = manualRows.value
    const first = rows[0]
    const { factory } = actions.scope()
    if (!first || rows.some(row => row.factory_id !== factory || row.batch_id !== first.batch_id ||
      !actions.canMark(row.customer_code) || !schedulePoint(row))) return
    const points = rows.map(row => schedulePoint(row)!)
    return run(async (factory, current) => {
      if (rows.length > 1) {
        const sources = points.map(({ source_sheet, source_row }) => ({ source_sheet, source_row }))
        await cartonProcurementApi.setScheduleOrderMarks(factory, first.batch_id, sources, marked, reason.trim(), true)
      } else if (marked) {
        const point = points[0]!
        if (!first.review_fingerprint) return
        await cartonProcurementApi.reviewScheduleChange(factory, point.batch_id, point.source_sheet, point.source_row,
          undefined, first.review_fingerprint, reason.trim())
      } else {
        await cartonProcurementApi.setEffectiveScheduleOrderMarks(factory, points, false, reason.trim())
      }
      if (current()) saved(marked ? '已核对当前需求，保留人工已下单标记。' : '已撤销人工已下单标记。', rows.map(schedulePointKey))
    })
  }

  function openCandidates(row: ScheduleSummaryRow, event?: MouseEvent) {
    if (!actions.scope().active || busy.value || dialogOpen.value || row.candidate_orders == null ||
      actions.canReadOrders?.() === false) return
    rememberTrigger(event)
    candidateRow.value = row
  }

  function selectCandidate(candidate: ScheduleCandidateOrder) {
    if (actions.canReadOrders?.() === false || !candidateRow.value?.candidate_orders?.includes(candidate)) return
    return run(async (factory, current) => {
      const [order] = await cartonProcurementApi.selectedOrders(factory, [candidate.order_no])
      if (!current() || actions.canReadOrders?.() === false) return
      if (!order || order.id !== candidate.id || order.factory_id !== factory || order.customer_code !== candidate.customer_code ||
        order.status === 'CANCELLED') throw new Error('候选订单已变化，请刷新排期后查看。')
      closeDialog()
      actions.openLinkedOrder(order)
    })
  }

  function linked(orderNo: string) {
    if (actions.canReadOrders?.() === false) return
    return run(async (factory, current) => {
      const [order] = await cartonProcurementApi.selectedOrders(factory, [orderNo])
      if (!current() || actions.canReadOrders?.() === false) return
      if (!order) throw new Error('找不到关联采购单，请刷新排期后核对')
      actions.openLinkedOrder(order)
    })
  }

  return { busy, order, batch, mark, bulkMark, review, linked, bulkReview, openManualMark, openCandidates,
    dialogOpen, dialogError, reviewRows, manualRows, candidateRow, closeDialog, submitManualMark, selectCandidate,
    finishReview: saved, consumeCompleted }
}

export type CartonScheduleSummaryActions = ReturnType<typeof useCartonScheduleSummaryActions>

export function scheduleReviewDialogRow(row: ScheduleSummaryRow, canRush: boolean, canAdjust: boolean): CartonReviewDialogRow | null {
  const point = schedulePoint(row)
  if (!point || !row.schedule_identity || !row.review_decision || row.review_decision.batch_id !== row.batch_id) return null
  return {
    id: schedulePointKey(row), batchId: point.batch_id, identity: row.schedule_identity,
    sourceSheet: point.source_sheet, sourceRow: point.source_row,
    reference: row.contract_no || '', itemNo: row.item_no || '', decision: row.review_decision,
    orderNo: row.review_decision.inspection_review?.order_no || row.orders[0]?.order_no || '',
    canRush, canAdjust,
  }
}
