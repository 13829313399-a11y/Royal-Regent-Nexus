import { computed, onBeforeUnmount, shallowRef, watch } from 'vue'
import type { ThreeDPrinter } from '@/types/threeDPrinting'
import { useWorkspaceContext } from '../context'
import { effectiveState, needsAttention, observationTime } from '../printerPresentation'
import { clockTolerance, nextWorkshopDay, observationLifetime, withPrintEstimate, type PrinterSnapshot } from '../printerTiming'

// The modal focus trap deliberately preserves document scroll. If wrapping
// Tab reaches a clipped control, only reveal it inside the current panel.
export function revealFocusedControl(event: FocusEvent) {
  const root = event.currentTarget, target = event.target
  if (!(root instanceof HTMLElement) || !(target instanceof HTMLElement) || root === target) return
  const area = root.getBoundingClientRect(), rect = target.getBoundingClientRect()
  if (rect.top < area.top || rect.bottom > area.bottom)
    target.scrollIntoView?.({ block: 'nearest', inline: 'nearest', behavior: 'instant' })
}

// A missed SSE update must not keep the last observation looking live.
// One timer for the next expiry, never a ticking clock per card. Older feeds
// without status_stale retain the server's connection semantics.
export function usePrinterSnapshots(source: () => ThreeDPrinter[], initial?: () => PrinterSnapshot | undefined) {
  const snapshots = shallowRef<PrinterSnapshot[]>([])
  let timeout: ReturnType<typeof setTimeout> | undefined
  const update = () => {
    clearTimeout(timeout)
    const now = Date.now()
    let next = Infinity
    const previous = new Map(snapshots.value.map(p => [p.id, p]))
    snapshots.value = source().map(printer => {
      if (!printer.connected || printer.status_stale) return printer
      const seen = observationTime(printer.last_seen_at)
      // Server freshness is inclusive at 30 seconds, with 5 seconds of clock tolerance.
      const expires = seen + observationLifetime + 1
      if (printer.status_stale === false && (!Number.isFinite(seen) || expires <= now || seen > now + clockTolerance))
        return { ...printer, status_stale: true, connected: false, state: 'STALE' }
      const snapshot = withPrintEstimate(printer, previous.get(printer.id) ?? initial?.(), now)
      if (expires > now && (printer.status_stale === false || snapshot.finishLabel)) next = Math.min(next, expires)
      if (snapshot.finishAt && snapshot.finishAt > now)
        next = Math.min(next, snapshot.finishAt, nextWorkshopDay(now))
      return snapshot
    })
    if (Number.isFinite(next)) timeout = setTimeout(update, Math.max(1, next - now))
  }
  watch(source, update, { immediate: true, flush: 'sync' })
  onBeforeUnmount(() => clearTimeout(timeout))
  return snapshots
}

export function usePrinterFleet() {
  const { dashboard, printerSnapshots } = useWorkspaceContext()
  const snapshots = printerSnapshots ?? usePrinterSnapshots(() => dashboard.value?.printers ?? [])
  const fleet = computed(() => [...snapshots.value].sort((a, b) => a.machine_no - b.machine_no))
  const attention = computed(() => fleet.value.filter(p => needsAttention(effectiveState(p))))
  const running = computed(() => fleet.value.filter(p => effectiveState(p) === 'RUNNING'))
  const connected = computed(() => fleet.value.filter(p => !['STALE', 'OFFLINE'].includes(effectiveState(p))).length)
  return { fleet, attention, running, connected }
}
