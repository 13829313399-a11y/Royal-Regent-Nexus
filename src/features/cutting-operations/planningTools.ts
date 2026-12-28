import type { WorkCalendarData } from './api'
import type { PlanTaskInput } from './planning'

const DAY = 86400000
function timestamp(value: string) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value) || value < '2000-01-01' || value > '2100-12-31') throw new Error('请选择有效日期（2000～2100年）')
  const stamp = Date.parse(`${value}T00:00:00Z`)
  if (!Number.isFinite(stamp) || new Date(stamp).toISOString().slice(0, 10) !== value) throw new Error('日期无效')
  return stamp
}
function workdays(calendar: WorkCalendarData | null) {
  const weekdays = calendar?.weekdays ?? [1, 2, 3, 4, 5, 6]
  if (!weekdays.length) throw new Error('工作周不可为空')
  const exceptions = new Map(calendar?.exceptions.map(e => [e.day, e.working]) ?? [])
  return (date: Date) => exceptions.get(date.toISOString().slice(0, 10)) ?? weekdays.includes(date.getUTCDay() || 7)
}

// Match cutting_planning.first_supply. The server still validates saved plans.
export function firstSupply(ready: string, preparation: number, calendar: WorkCalendarData | null) {
  if (!Number.isInteger(preparation) || preparation < 0 || preparation > 365) throw new Error('准备期请填 0 至 365 个工作日')
  const working = workdays(calendar)
  const start = timestamp(ready) + (preparation ? DAY : 0)
  let count = 0
  const limit = Math.min(timestamp('2100-12-31'), start + 7 * (preparation + (calendar?.exceptions.length ?? 0) + 1) * DAY)
  for (let stamp = start; stamp <= limit; stamp += DAY) {
    const date = new Date(stamp)
    if (working(date) && ++count >= preparation) return date.toISOString().slice(0, 10)
  }
  throw new Error('请核对准备期和工作日历')
}

export function suggestDays(start: string, due: string, target: number, calendar: WorkCalendarData | null, rate?: number) {
  const first = timestamp(start)
  if (rate !== undefined) {
    const last = Math.min(timestamp('2100-12-31'), first + 729 * DAY)
    const days = generateDailyPlan(start, new Date(last).toISOString().slice(0, 10), rate, target, calendar)
    if (days.reduce((n, d) => n + d.sets, 0) !== target) throw new Error('730 天内排不完，请调整每日套数或分段安排')
    return days
  }
  if (!due) throw new Error('订单没有交期，请填写每日套数')
  if (timestamp(due) < first) throw new Error('起排日已晚于交期，请填写每日套数估算完工日')
  if (timestamp(due) >= first + 730 * DAY) throw new Error('距交期超过 730 天，请填写每日套数')
  // One set per workday gives the available slots, capped by the task quantity.
  const slots = generateDailyPlan(start, due, 1, target, calendar)
  const base = Math.floor(target / slots.length)
  return slots.map(({ day }, i) => ({ day, sets: base + Number(i < target % slots.length) }))
}

export function generateDailyPlan(start: string, end: string, sets: number, remaining: number, calendar: WorkCalendarData | null, occupied: string[] = []) {
  const first = timestamp(start), last = timestamp(end)
  if (last < first || (last - first) / DAY >= 730) throw new Error('日期区间须按先后顺序，且最多730天')
  if (!Number.isSafeInteger(sets) || sets < 1 || sets > 1e9 || !Number.isSafeInteger(remaining) || remaining < 1 || remaining > 1e9) throw new Error('每日套数与剩余目标须为有效正整数')
  const working = workdays(calendar)
  const used = new Set(occupied), result: PlanTaskInput['days'] = []
  let left = remaining
  for (let stamp = first; stamp <= last && left; stamp += DAY) {
    const date = new Date(stamp), day = date.toISOString().slice(0, 10)
    if (working(date) && !used.has(day)) {
      const quantity = Math.min(sets, left)
      result.push({ day, sets: quantity }); left -= quantity
    }
  }
  if (!result.length) throw new Error('区间内没有可新增的工作日，请核对日历与已有日期')
  return result
}

export function copyDailyPlan(days: PlanTaskInput['days'], start: string, remaining: number, calendar: WorkCalendarData | null, occupied: string[] = []) {
  if (!days.length) throw new Error('没有可复制的日计划')
  const first = timestamp(start)
  if (!Number.isSafeInteger(remaining) || remaining < 1 || remaining > 1e9) throw new Error('没有可编排的有效剩余套数')
  // Copy quantities in date order while skipping rest/occupied days in the destination.
  const sorted = [...days].sort((a, b) => a.day.localeCompare(b.day))
  const result: PlanTaskInput['days'] = [], used = [...occupied]
  let cursor = first, left = remaining
  for (const day of sorted) {
    if (!left) break
    const end = Math.min(timestamp('2100-12-31'), cursor + 729 * DAY)
    const next = generateDailyPlan(new Date(cursor).toISOString().slice(0, 10), new Date(end).toISOString().slice(0, 10), day.sets, Math.min(day.sets, left), calendar, used)[0]!
    result.push(next); used.push(next.day); left -= next.sets; cursor = timestamp(next.day) + DAY
  }
  return result
}
