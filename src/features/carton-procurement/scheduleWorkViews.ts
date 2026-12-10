import type { CartonImportPreviewRow } from '@/api/cartonProcurement'
import type { WeeklyCheckRow } from './demoData'
import type { ScheduleOrderReminder } from '@/lib/cartonScheduleDeadline'

export type ScheduleWorkView = 'ATTENTION' | 'FUTURE' | 'ORDERED' | 'ALL'
export type ScheduleSummaryQueue = ScheduleWorkView | 'DATA_ISSUE'
export type ScheduleOrderCategory = 'UNPLACED' | 'CREATED' | 'ORDERED' | 'COMPLETED' | 'REVIEW'

export interface ScheduleWorkItem {
  attention: boolean
  future: boolean
  ordered: boolean
  historical: boolean
  priority: number
  deadline: string
  cancellation?: boolean
  reason: string
}

export interface ScheduleWorkProjection {
  category: ScheduleOrderCategory
  reminder: ScheduleOrderReminder | null
  result: string
  source?: CartonImportPreviewRow
  pendingSplit?: boolean
}

const substantiveReviewResults = new Set(['数量差异', '待人工选择', '匹配不唯一'])
const reviewReminderStates = new Set<ScheduleOrderReminder['state']>(['REVIEW', 'DATE_REVIEW', 'RULE_REVIEW', 'CHANGE_REVIEW'])

/** Read-only queue membership; it never changes source evidence or action eligibility. */
export function scheduleWorkItem(row: WeeklyCheckRow, projection: ScheduleWorkProjection): ScheduleWorkItem {
  const { category, reminder, result, source } = projection
  const ordered = category === 'ORDERED' || category === 'COMPLETED'
  const deadline = reminder?.deadline || ''
  const item = (priority: number, reason: string, attention = true, historical = false): ScheduleWorkItem =>
    ({ attention, future: !attention && !historical && !ordered, ordered: ordered && !attention, historical, priority, deadline, reason,
      cancellation: reminder?.state === 'CHANGE_REVIEW' && (row.scheduleSection === 'CANCELLED' || reminder.label.includes('退单')) })

  if (reminder?.state === 'CHANGE_REVIEW') return item(0, reminder.label)
  if (ordered) return item(6, '已下单 / 已完单', false)
  if (projection.pendingSplit) return item(4, '拆单待仓库确认')
  if (category === 'CREATED') return item(4, '待核对并确认锁定')
  const dateMismatch = result === '交期差异' || source?.match_status === 'DATE_MISMATCH'
  const substantiveReview = substantiveReviewResults.has(result)
    || ['QUANTITY_MISMATCH', 'AMBIGUOUS'].includes(source?.match_status || '')
    || dateMismatch
    || row.identityDuplicate || source?.schedule_identity_duplicate || source?.legacy_match_stale
    || row.scheduleChange === 'REVIEW_REQUIRED'
  if (row.scheduleSection === 'CANCELLED' && ['CANCELLED', 'CANCELLED_AFTER_ORDER'].includes(row.scheduleChange || ''))
    return item(4, '核实退单')
  const historicalSource = row.scheduleSection === 'SHIPPED'
    || row.scheduleSection === 'CANCELLED'
  // The parser labels archived source sections REVIEW_REQUIRED merely to retain them.
  // Neither that label nor an incomplete historical date creates a current procurement task.
  if (historicalSource
    && row.scheduleChange !== 'REOPENED' && !substantiveReview)
    return item(6, row.scheduleSection === 'SHIPPED' ? '已送货排期留存' : '旧退单排期留存', false, true)
  if (reminder?.state === 'OVERDUE') return item(1, '逾期未下单')
  if (reminder?.state === 'DUE_TODAY') return item(2, '今天必须下单')
  if (reminder?.state === 'DUE_SOON') return item(3, '三天内需下单')
  if (row.scheduleChange === 'REOPENED') return item(4, '核实恢复下单')
  if (substantiveReview || category === 'REVIEW' || result === '待人工确认'
    || (reminder && reviewReminderStates.has(reminder.state))) return item(4, '核实排期差异或资料')

  // Legacy evidence without a timing projection remains visible for review rather than guessed as far future.
  if (!reminder && result !== '已匹配' && (!row.scheduleSection || row.scheduleSection === 'PENDING'))
    return item(4, '核实下单与交期')
  if (reminder?.state === 'WAIT') return item(5, '后续未下单', false)
  return item(6, '历史排期记录', false, true)
}

export function scheduleWorkViewMatches(item: ScheduleWorkItem, view: ScheduleWorkView): boolean {
  if (view === 'ATTENTION') return item.attention
  if (view === 'FUTURE') return item.future
  if (view === 'ORDERED') return item.ordered || item.historical
  return true
}

/** Stable tie-breaks are supplied by Array.sort, retaining source order for equal/unknown dates. */
export function compareScheduleWorkPriority(left: ScheduleWorkItem, right: ScheduleWorkItem): number {
  if (left.priority === 0 && right.priority === 0 && !!left.cancellation !== !!right.cancellation) return left.cancellation ? -1 : 1
  if (left.priority !== right.priority) return left.priority - right.priority
  if (left.deadline && right.deadline) return left.deadline.localeCompare(right.deadline)
  return left.deadline ? -1 : right.deadline ? 1 : 0
}
