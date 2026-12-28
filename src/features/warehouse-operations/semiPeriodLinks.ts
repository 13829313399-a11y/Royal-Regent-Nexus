import type { PeriodCheck } from '@/api/semiClosing'
const base = '/modules/pmc-warehouse/semi-finished-warehouse'
export function periodCheckLink(x: PeriodCheck, month: string, r?: PeriodCheck['refs'][number]) {
  const origin = x.origin_month || month
  const query = { factory: 'huakang-c', return_month: month, month: origin }
  if (x.count_no) return { path: base + '/inventory', query: { ...query, view: 'stocktake', count: x.count_no } }
  if (x.destination === 'monthly' && !r)
    return { path: base + '/closing', query: { ...query, view: 'monthly', search: x.search } }
  if (x.destination === 'damage')
    return {
      path: base + '/closing',
      query: {
        ...query,
        view: 'reconciliation',
        reconcile_lane: 'damage',
        fee_task: r?.id ?? x.refs[0]?.id,
        fee_status: 'pending',
      },
    }
  if (x.destination === 'fees')
    return { path: base + '/closing', query: { ...query, view: 'reconciliation', fee_task: r?.id } }
  if (x.destination === 'opening')
    return { path: base + '/inventory', query: { ...query, view: 'opening', carry: x.search } }
  if (x.destination === 'defect')
    return { path: base + '/exceptions', query: { ...query, view: 'rework', batch: r?.id } }
  if (!r) return { path: base + '/closing', query: { ...query, view: 'records' } }
  if (r.kind === 'TASK')
    return { path: base + '/receipts', query: { ...query, view: 'processing', processing_lane: 'tasks', record: r.id } }
  if (r.kind === 'REQUEST')
    return { path: base + '/inventory', query: { ...query, view: 'pending-issues', record: r.id } }
  if (r.kind === 'CORRECTION')
    return { path: base + '/exceptions', query: { ...query, view: 'differences', record: r.id } }
  if (r.kind === 'SEMI_RELEASE')
    return { path: base + '/receipts', query: { ...query, view: 'pending', release: r.id } }
  if (r.kind === 'PACK_SEND') return { path: base + '/inventory', query: { ...query, view: 'packaging', record: r.id } }
  if (r.kind === 'REWORK_SEND')
    return { path: base + '/exceptions', query: { ...query, view: 'rework', rework_lane: 'sends', record: r.id } }
  if (r.kind === 'PROCESS_LATE_RETURN')
    return {
      path: base + '/receipts',
      query: { ...query, view: 'processing', processing_lane: 'returns', record: r.id },
    }
  if (r.kind === 'PROCESS_ARRIVAL')
    return { path: base + '/receipts', query: { ...query, view: 'processing', record: r.id } }
  return { path: base + '/inventory', query: { ...query, view: 'movements', record: r.id } }
}
