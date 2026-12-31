import { addDays, formatMonthDay } from './catalog'
import type { QaEngineeringTest } from './types'

export type PeriodKind = 'week' | 'month'

export function daysInMonth(month: string) {
  return new Date(Date.UTC(Number(month.slice(0, 4)), Number(month.slice(5, 7)), 0)).getUTCDate()
}

// The anchor is the last day of a rolling week or any day in the requested calendar month.
export function buildPeriodReport(kind: PeriodKind, anchor: string, records: QaEngineeringTest[], today: string) {
  const month = anchor.slice(0, 7)
  const start = kind === 'week' ? addDays(anchor, -6) : month + '-01'
  const end = kind === 'week' ? anchor : month + '-' + daysInMonth(month)
  const items = records.filter(row => !row.disabled && row.createdAt >= start && row.createdAt <= end)
  return summarize(kind, 'period', items, start, end, today)
}

export function buildSelectionReport(kind: PeriodKind, records: QaEngineeringTest[], ids: Set<string>, today: string) {
  const items = records.filter(row => !row.disabled && ids.has(row.id))
    .sort((a, b) => b.createdAt.localeCompare(a.createdAt))
  if (!items.length) return null
  return summarize(kind, 'selection', items, items[items.length - 1]!.createdAt, items[0]!.createdAt, today)
}

function summarize(kind: PeriodKind, mode: 'period' | 'selection', items: QaEngineeringTest[],
  start: string, end: string, today: string) {
  const archived = items.filter(row => row.status === 'archived')
  const passed = archived.filter(row => row.verdict === 'pass').length
  return {
    kind, mode, start, end, records: items,
    range: `${formatMonthDay(start)} 至 ${formatMonthDay(end)}`,
    total: items.length,
    inProgress: items.filter(row => row.status === 'pending' || row.status === 'testing').length,
    review: items.filter(row => row.status === 'review').length,
    archived: archived.length,
    passed,
    failed: archived.filter(row => row.verdict === 'fail').length,
    passRate: archived.length ? `${Math.round(passed / archived.length * 100)}%` : '—',
    overdue: items.filter(row => row.status !== 'archived' && row.dueDate < today).length,
  }
}

export type PeriodReport = ReturnType<typeof buildPeriodReport>
