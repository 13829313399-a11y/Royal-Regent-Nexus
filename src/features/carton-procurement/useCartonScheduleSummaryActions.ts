import { ref } from 'vue'
import { cartonProcurementApi, type CartonImportPreviewRow, type CartonOrderResponse } from '@/api/cartonProcurement'
import { getApiErrorMessage } from '@/lib/http'
import { readScheduleSource, readScheduleSources, schedulePoint, type SchedulePoint, type ScheduleSummaryRow } from './scheduleSummary'
import { readScheduleBatchDraft, scheduleBatchDraftKey, scheduleSourceKey, SCHEDULE_BATCH_LIMIT, type ScheduleBatchPreview } from './scheduleBatch'

interface SummaryActions {
  scope: () => { factory: string; viewer: string; revision: number; active: boolean; draftIdentity: string }
  canOrder: (customer: string) => boolean
  canMark: (customer: string) => boolean
  openOrderForm: (row: CartonImportPreviewRow, batchId: string, filename: string) => void
  openBatchForm: (preview: ScheduleBatchPreview[], raw: string | null) => void
  resumeBatch: (raw: string | null) => void
  openLinkedOrder: (order: CartonOrderResponse) => void
  saved: (message: string) => void
  failure: (message: string, tone?: 'error' | 'warning') => void
}

export function useCartonScheduleSummaryActions(actions: SummaryActions) {
  const busy = ref(false)

  async function run(action: (factory: string, current: () => boolean) => Promise<void>) {
    if (busy.value) return
    const initial = actions.scope()
    if (!initial.active) return
    const current = () => {
      const scope = actions.scope()
      return scope.active && scope.factory === initial.factory && scope.viewer === initial.viewer && scope.revision === initial.revision
    }
    busy.value = true
    try {
      await action(initial.factory, current)
    } catch (cause) {
      if (current()) actions.failure(getApiErrorMessage(cause))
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
      if (current()) actions.saved('已标记该排期下单。')
    })
  }

  function bulkMark(rows: ScheduleSummaryRow[]) {
    if (!rows.length || rows.length > SCHEDULE_BATCH_LIMIT || rows.some(row => !row.can_order || !actions.canMark(row.customer_code))) return
    return run(async (factory, current) => {
      const points = rows.map(schedulePoint)
      if (points.some(point => !point)) throw new Error('选中的排期缺少原表行号')
      const result = await cartonProcurementApi.setEffectiveScheduleOrderMarks(factory, points as SchedulePoint[])
      if (current()) actions.saved(`已标记 ${result.changed_count} 条排期下单。`)
    })
  }

  function review(row: ScheduleSummaryRow) {
    const point = schedulePoint(row)
    if (!point || !row.can_review || !actions.canMark(row.customer_code)) return
    return run(async (factory, current) => {
      await cartonProcurementApi.reviewScheduleChange(factory, point.batch_id, point.source_sheet, point.source_row, undefined, row.review_fingerprint || undefined)
      if (current()) actions.saved('已确认核对。')
    })
  }

  function linked(orderNo: string) {
    return run(async (factory, current) => {
      const [order] = await cartonProcurementApi.selectedOrders(factory, [orderNo])
      if (!current()) return
      if (!order) throw new Error('找不到关联采购单，请刷新排期后核对')
      actions.openLinkedOrder(order)
    })
  }

  return { busy, order, batch, mark, bulkMark, review, linked }
}
