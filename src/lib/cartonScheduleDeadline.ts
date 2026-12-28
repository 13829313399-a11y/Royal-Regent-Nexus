import type { CartonImportPreviewRow } from '@/api/cartonProcurement'
import type { CartonTone } from '@/features/carton-procurement/demoData'

export interface ScheduleOrderReminder {
  quantityMatchReview?: boolean
  state: 'WAIT' | 'DUE_SOON' | 'DUE_TODAY' | 'OVERDUE' | 'ORDERED' | 'REVIEW' | 'DATE_REVIEW' | 'RULE_REVIEW' | 'CHANGE_REVIEW'
  label: string
  tone: CartonTone
  attention: boolean
  deadline: string
  arrivalDate: string
  days: number | null
  detail: string
}

export function compactScheduleResult(result: string, reminder: ScheduleOrderReminder | null) {
  if (!reminder?.deadline) return result
  const [, month, day] = reminder.deadline.split('-')
  let status = result
  if (result === reminder.label && reminder.days !== null) {
    if (reminder.state === 'DUE_SOON') status = `剩 ${reminder.days} 天`
    else if (reminder.state === 'OVERDUE') status = `超时 ${-reminder.days} 天`
    else if (reminder.state === 'DUE_TODAY') status = '今天下单'
    else if (reminder.state === 'WAIT') status = '待下单'
  }
  return `${status} · 最迟 ${Number(month)} 月 ${Number(day)} 日`
}

export function completeScheduleDate(value?: string) {
  if (!value || value.startsWith('0000-') || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return ''
  const date = new Date(`${value}T00:00:00Z`)
  return Number.isFinite(date.getTime()) && date.toISOString().slice(0, 10) === value ? value : ''
}

export function scheduleDates(value?: string) {
  const tokens = (value || '').match(/(?<![0-9])[0-9]{4}-[0-9]{2}-[0-9]{2}(?![0-9])/g) || []
  return [...new Set(tokens.filter(token => !!completeScheduleDate(token)))].sort()
}

function offsetDate(value: string, days: number) {
  return new Date(Date.parse(`${value}T00:00:00Z`) + days * 86_400_000).toISOString().slice(0, 10)
}

/** Current procurement timing, kept separate from immutable import matching evidence. */
export function scheduleOrderReminder(source: CartonImportPreviewRow, options: {
  today: string
  leadDays: number
  productionDays: number | null
  marked: boolean
  markChanges?: string[]
  orderStatus?: string
  orderCount: number
  identityReview?: boolean
}): ScheduleOrderReminder | null {
  const result = (state: ScheduleOrderReminder['state'], label: string, tone: CartonTone, detail: string): ScheduleOrderReminder =>
    ({ state, label, tone, detail, attention: state !== 'WAIT' && state !== 'ORDERED', deadline: '', arrivalDate: '', days: null })
  const changes = (options.markChanges || []).filter(change => change !== '原下单依据待核实')
  if (changes.length) return result('CHANGE_REVIEW', changes.includes('退单') ? '退单待核对' : '排期有新变动待核',
    'amber', changes.join('、') + '在下单后有变化，请按最新排期核对。')
  if (options.marked || options.orderCount === 1 && ['PENDING_SUPPLIER', 'PARTIALLY_RECEIVED', 'COMPLETED'].includes(options.orderStatus ?? '')) {
    return result('ORDERED', options.marked ? '人工已下单' : options.orderStatus === 'COMPLETED' ? '已完单' : '已下单', 'green', '下单时已确认的差异留在历史，业务新变动另行核对。')
  }
  if (source.schedule_section && source.schedule_section !== 'PENDING') return null
  if (source.template === 'unified-item' && !['正单', '加单', '改单', '正式PO', '补充合同', '已恢复订单'].includes(source.order_type?.trim() ?? '')) return null
  if (options.orderCount > 1 || options.identityReview || source.match_status === 'AMBIGUOUS')
    return result('REVIEW', '待人工确认', 'amber', '订单身份或关联不唯一，请核实后判断是否已下单。')
  if (!source.item_no?.trim() || !(source.contract_no || source.reference)?.trim() || Number(source.quantity ?? 0) <= 0) {
    return result('REVIEW', '待人工确认', 'amber', '合同、货号或数量不完整，请核实后计算下单时限。')
  }
  if (source.schedule_identity_duplicate) return result('REVIEW', '待人工确认', 'amber',
    '合同、货号和 SO#/Reference 相同，请核实是否重复或分批；核实前暂停下单和标记。')
  if (source.schedule_change === 'REVIEW_REQUIRED')
    return result('REVIEW', '待人工确认', 'amber', '订单身份或关联不唯一，请核实后判断是否已下单。')
  const dates = [...scheduleDates(source.inspection_window), ...scheduleDates(source.customer_due_date),
    ...scheduleDates(source.source_inspection_window), ...scheduleDates(source.source_customer_due_date)].sort()
  if (!dates.length || !completeScheduleDate(options.today)) {
    return result('DATE_REVIEW', '交期待确认', 'amber', '验货期和走货期均缺少完整有效日期。')
  }
  if (options.productionDays === null || !Number.isInteger(options.productionDays) || options.productionDays < 0
    || !Number.isInteger(options.leadDays) || options.leadDays < 0) {
    return result('RULE_REVIEW', '交期规则待确认', 'amber', '请先加载或设置供应商生产送货周期和安全提前量。')
  }
  // Do not clamp to today: a missed order deadline must remain overdue.
  const arrivalDate = offsetDate(dates[0]!, -options.leadDays)
  const deadline = offsetDate(arrivalDate, -options.productionDays)
  const days = Math.round((Date.parse(`${deadline}T00:00:00Z`) - Date.parse(`${options.today}T00:00:00Z`)) / 86_400_000)
  const state = days < 0 ? 'OVERDUE' : days === 0 ? 'DUE_TODAY' : days <= 3 ? 'DUE_SOON' : 'WAIT'
  const created = ['DRAFT', 'CONFIRMED'].includes(options.orderStatus ?? '')
  const label = state === 'OVERDUE' ? `疑似漏单 · 超时 ${-days} 天`
    : state === 'DUE_TODAY' ? '今天必须下单' : state === 'DUE_SOON' ? `即将到期 · 剩 ${days} 天` : '待下单'
  return { state, label: created ? `${label} · 待确认下单` : label,
    tone: state === 'OVERDUE' || state === 'DUE_TODAY' ? 'red' : state === 'DUE_SOON' ? 'amber' : 'blue',
    attention: state !== 'WAIT', deadline, arrivalDate, days,
    detail: `最迟下单 ${deadline}；纸箱需到仓 ${arrivalDate}（验货/走货较早日期 ${dates[0]}－安全提前 ${options.leadDays} 天）；生产送货 ${options.productionDays} 天。${created ? '已建单但未确认锁定，仍需完成下单。' : ''}` }
}
