import { computed, onBeforeUnmount, shallowReactive, watch } from 'vue'
import { cartonScheduleMarksApi, type ScheduleMarkCoordinate, type ScheduleMarkRow, type ScheduleMarksWorkspace } from '@/api/cartonScheduleMarks'
import { getApiErrorMessage } from '@/lib/http'
import type { SchedulePoint } from './scheduleSummary'

interface MarkScope {
  factory: string
  viewer: string
  enabled: boolean
  points: SchedulePoint[]
}

interface BatchMarks {
  error?: string
  policy?: ScheduleMarksWorkspace['source_policy']
  rows?: Map<string, ScheduleMarkRow>
}

export interface ScheduleMarkPreview {
  contract: string
  policy?: ScheduleMarksWorkspace['source_policy']
  context: { source: 'SCHEDULE'; kind: 'SCHEDULE'; id: string; sheet: string; row: number; fingerprint: string }
}

const coordinateKey = (sheet: string, row: number) => JSON.stringify([sheet, row])

export function useScheduleMarks(scope: () => MarkScope) {
  const batches = shallowReactive(new Map<string, BatchMarks>())
  const page = computed(scope)
  const context = computed(() => JSON.stringify(page.value))
  let controller: AbortController | undefined

  async function refresh() {
    controller?.abort()
    batches.clear()
    const { enabled, factory, points } = page.value
    if (!enabled || !points.length) return
    const original = context.value
    controller = new AbortController()
    const { signal } = controller
    const groups = new Map<string, ScheduleMarkCoordinate[]>()
    for (const { batch_id, source_sheet, source_row } of points) {
      if (!batch_id || !source_sheet || !source_row) continue
      const coordinates = groups.get(batch_id) ?? []
      coordinates.push({ source_sheet, source_row })
      groups.set(batch_id, coordinates)
    }
    // A page can span many imports. Keep independent results and bound simultaneous reads.
    const pending = groups.entries()
    const current = () => !signal.aborted && context.value === original
    async function readNext() {
      while (current()) {
        const next = pending.next()
        if (next.done) return
        const [batch, coordinates] = next.value
        try {
          const result = await cartonScheduleMarksApi.get(factory, batch, signal, coordinates)
          if (!current()) return
          if (result.factory_id !== factory || result.batch_id !== batch) throw new Error('箱唛资料范围与当前排期不一致，请重新读取。')
          const rows = new Map(result.rows.map(row => [coordinateKey(row.source_sheet, row.source_row), row]))
          batches.set(batch, { rows, policy: result.source_policy })
        } catch (cause) {
          if (current()) batches.set(batch, { error: getApiErrorMessage(cause) })
        }
      }
    }
    await Promise.all(Array.from({ length: Math.min(groups.size, 4) }, readNext))
  }

  watch(context, refresh, { immediate: true })
  const focus = () => { if (page.value.enabled) void refresh() }
  window.addEventListener('focus', focus)
  onBeforeUnmount(() => { controller?.abort(); window.removeEventListener('focus', focus) })

  function hint(batch: string, sheet?: string | null, row?: number | null) {
    const status = batches.get(batch)
    const available = !!(sheet && row && batch)
    return {
      batch, loading: available && page.value.enabled && !status, error: status?.error, policy: status?.policy,
      row: sheet && row ? status?.rows?.get(coordinateKey(sheet, row)) : undefined,
    }
  }
  return { batches, refresh, hint }
}

export type ScheduleMarkHint = ReturnType<ReturnType<typeof useScheduleMarks>['hint']>
