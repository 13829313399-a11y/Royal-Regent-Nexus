// Schedule timestamps are Shanghai wall times without an offset. Keep them on
// one fixed scale independent of the browser's locale and daylight saving time.
export const hour = 3_600_000
export const dayMs = 24 * hour
export const wallTime = (v: string) => Date.parse(v + 'Z')
export function isoDay(ms: number) {
  return new Date(ms).toISOString().slice(0, 10)
}
export function productionDay(ms: number) {
  return isoDay(ms - 8 * hour)
}
export function shiftIndex(day: string, shift: string) {
  if (!['白班', '夜班'].includes(shift) || !/^\d{4}-\d\d-\d\d$/.test(day)) return NaN
  return (Date.parse(day) / dayMs) * 2 + Number(shift === '夜班')
}
export function offsetDay(day: string, delta: number) {
  // Date pickers allow navigating to the extremes of the calendar.
  const d = Date.parse(day) + delta * dayMs
  return isoDay(Math.max(Date.parse('0001-01-01'), Math.min(d, Date.parse('9999-12-31'))))
}
