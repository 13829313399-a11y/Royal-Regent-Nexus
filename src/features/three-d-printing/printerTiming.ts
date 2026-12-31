import type { ThreeDPrinter } from '@/types/threeDPrinting'
import { effectiveState, hasProgress, hasRemaining, observationTime, remainingText } from './printerPresentation'

// Presentation only. Neither this estimate nor the order of the cards changes a run or its schedule.
export type PrinterSnapshot = ThreeDPrinter & {
  finishAt?: number
  finishLabel?: string
}

const minute = 60_000
const day = 24 * 60 * minute
const workshopOffset = 8 * 60 * minute
export const observationLifetime = 30_000
export const clockTolerance = 5_000
const validMinutes = (m: unknown): m is number => hasRemaining(m) && Number.isInteger(m) && m <= 100_000
const workshopDay = (time: number) => Math.floor((time + workshopOffset) / day)
export const nextWorkshopDay = (now: number) => (workshopDay(now) + 1) * day - workshopOffset

function finishLabel(time: number, now: number) {
  const local = new Date(time + workshopOffset).toISOString()
  const days = workshopDay(time) - workshopDay(now)
  const date = days === 0 ? '今天' : days === 1 ? '明天' : local.slice(5, 10).replace('-', '月') + '日'
  return date + ' ' + local.slice(11, 16)
}

export function withPrintEstimate(p: ThreeDPrinter, previous: PrinterSnapshot | undefined, now: number): PrinterSnapshot {
  // The connector also uses 0 when a new job has not reported its first duration.
  const seen = observationTime(p.last_seen_at)
  if (effectiveState(p) !== 'RUNNING' || !validMinutes(p.remaining_minutes) || p.remaining_minutes === 0 ||
      !Number.isFinite(seen) || seen < now - observationLifetime || seen > now + clockTolerance) return p

  // A temperature-only report updates last_seen_at but carries the old remaining minutes.
  // Keep the first estimate until a changed reading or a new task actually arrives.
  const continuing = previous?.id === p.id && previous.current_file === p.current_file &&
    previous.remaining_minutes === p.remaining_minutes && effectiveState(previous) === 'RUNNING' &&
    !(hasProgress(previous.progress_percent) && hasProgress(p.progress_percent) &&
      p.progress_percent < previous.progress_percent)
  const finishAt = continuing && previous.finishAt !== undefined ? previous.finishAt : seen + p.remaining_minutes * minute
  return { ...p, finishAt, finishLabel: finishAt > now ? finishLabel(finishAt, now) : undefined }
}

export function completionLabel(p: PrinterSnapshot, compact = false) {
  if (effectiveState(p) === 'PAUSE') return '恢复后更新'
  if (!p.finishLabel) return '待设备更新'
  return compact ? p.finishLabel.replace(/^(\d\d)月(\d\d)日/, '$1/$2') : p.finishLabel
}

export function remainingLabel(p: PrinterSnapshot, short = false) {
  const m = p.remaining_minutes
  if (!validMinutes(m)) return '余时待上报'
  if (p.finishAt !== undefined && !p.finishLabel) return '余时待更新'
  if (m === 0) return short ? '余时待确认' : '剩余 0 分钟（待确认）'
  if (!short) return '剩余 ' + remainingText(m)
  if (m < 60) return '剩余 ' + m + ' 分钟'
  return '剩余 ' + Math.floor(m / 60) + '小时' + (m % 60 ? (m % 60) + '分' : '')
}

export type FleetOrder = 'machine' | 'shortest' | 'longest'

export function orderByRemaining(rows: PrinterSnapshot[], order: FleetOrder) {
  if (order === 'machine') return rows
  return [...rows].sort((a, b) => {
    const timed = Number(!!b.finishLabel) - Number(!!a.finishLabel)
    if (timed) return timed
    const delta = a.finishLabel && b.finishLabel ? a.remaining_minutes - b.remaining_minutes : 0
    return (order === 'shortest' ? delta : -delta) || a.machine_no - b.machine_no
  })
}
