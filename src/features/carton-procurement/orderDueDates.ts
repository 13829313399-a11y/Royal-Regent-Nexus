export const DEFAULT_CARTON_SAFETY_LEAD_DAYS = 3

export function dateOffsetIso(value: string, days: number) {
  const parsed = new Date(`${value}T00:00:00Z`)
  if (!Number.isFinite(parsed.getTime())) return ''
  parsed.setUTCDate(parsed.getUTCDate() + days)
  return parsed.toISOString().slice(0, 10)
}

export function calendarDayDifference(fromDate: string, toDate: string) {
  const from = Date.parse(`${fromDate}T00:00:00Z`)
  const to = Date.parse(`${toDate}T00:00:00Z`)
  if (!Number.isFinite(from) || !Number.isFinite(to)) return null
  return Math.round((to - from) / 86_400_000)
}

export function derivePlanDueDate(orderDate: string, customerDueDate: string, lead = DEFAULT_CARTON_SAFETY_LEAD_DAYS) {
  const leadAdjustedDate = dateOffsetIso(customerDueDate, -lead)
  if (!orderDate || !leadAdjustedDate) return ''
  return leadAdjustedDate < orderDate ? orderDate : leadAdjustedDate
}

export function safetyLeadWarning(orderDate: string, customerDueDate: string, lead = DEFAULT_CARTON_SAFETY_LEAD_DAYS) {
  if (!orderDate || !customerDueDate) return ''
  const availableDays = calendarDayDifference(orderDate, customerDueDate)
  if (availableDays === null || availableDays < 0 || availableDays >= lead) return ''
  return `客户交期距下单仅 ${availableDays} 天，不足默认 ${lead} 天安全提前量；计划交期已设为下单当天，请重点跟进。`
}
