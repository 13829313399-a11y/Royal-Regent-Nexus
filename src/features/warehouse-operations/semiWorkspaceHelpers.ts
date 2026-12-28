import { paperKey } from './semiPaper'
import { periodCheckLink } from './semiPeriodLinks'
import type { LocationQuery } from 'vue-router'
import type { WarehouseDocument, WarehouseDocumentInput, WarehouseOperationKind } from '@/api/warehouseOperations'
import { WAREHOUSE_FACTORY, WAREHOUSE_HOME } from './navigation'

type Kind = WarehouseOperationKind
type Documents = ReadonlyMap<string, WarehouseDocument>
export const paperLineKinds: readonly Kind[] = ['RECEIPT', 'REQUEST', 'TASK', 'SEMI_RELEASE']

type PaperSource = Pick<WarehouseDocumentInput, 'kind' | 'source_system' | 'source_no'>
function sameDocument(draft: PaperSource, row: WarehouseDocument) {
  return (
    row.kind === draft.kind &&
    paperKey(row.data.source_no) === paperKey(draft.source_no) &&
    paperKey(row.data.source_system || 'MANUAL') === paperKey(draft.source_system || 'MANUAL')
  )
}

export function existingPaperLine(draft: PaperSource & { source_line?: string }, rows: WarehouseDocument[]) {
  if (!draft.source_no || !draft.source_line || !paperLineKinds.includes(draft.kind)) return
  const line = paperKey(draft.source_line)
  return rows.find((row) => !row.reversed && sameDocument(draft, row) && paperKey(row.data.source_line) === line)
}

export function nextPaperLine(draft: PaperSource, rows: WarehouseDocument[]) {
  if (!paperLineKinds.includes(draft.kind)) return ''
  let highest = 0n
  for (const row of rows) {
    if (row.reversed || !sameDocument(draft, row)) continue
    const line = paperKey(row.data.source_line)
    if (!/^\d+$/.test(line)) continue
    const number = BigInt(line)
    if (number > highest) highest = number
  }
  return String(highest + 1n)
}

export function semiChoiceLabels<T extends { id: string }>(
  rows: T[],
  label: (row: T) => string,
  evidence: (row: T) => string,
) {
  const counts = (values: string[]) => {
    const result = new Map<string, number>()
    for (const value of values) result.set(value, (result.get(value) ?? 0) + 1)
    return result
  }
  const names = rows.map(label)
  const repeated = counts(names)
  const detailed = rows.map((row, i) =>
    repeated.get(names[i]!) === 1 ? names[i]! : [names[i], evidence(row)].filter(Boolean).join(' · '),
  )
  const duplicates = counts(detailed)
  const occurrences = new Map<string, number>()
  return new Map(
    rows.map((row, i) => {
      const text = detailed[i]!
      const number = (occurrences.get(text) ?? 0) + 1
      occurrences.set(text, number)
      return [row.id, duplicates.get(text) === 1 ? text : text + ' · 第 ' + number + ' 项']
    }),
  )
}

export type HandoffDesk = 'processing' | 'packaging' | 'rework'
interface Lane {
  id: string
  label: string
  kinds: Kind[]
}
export const semiLanes: Record<HandoffDesk, Lane[]> = {
  processing: [
    { id: 'tasks', label: '加工任务', kinds: ['TASK'] },
    { id: 'sends', label: '加工发出与在外', kinds: ['PROCESS_SEND'] },
    {
      id: 'returns',
      label: '加工回货与退料',
      kinds: ['PROCESS_RETURN', 'PROCESS_LATE_RETURN', 'PROCESS_REALLOCATE', 'RETURN'],
    },
    { id: 'settlements', label: '结差记录', kinds: ['TASK_CLOSE'] },
  ],
  packaging: [
    { id: 'sends', label: '包装交接单', kinds: ['PACK_SEND'] },
    { id: 'history', label: '签收、退回与结案', kinds: ['PACK_RECEIVE', 'PACK_CLOSE', 'RETURN', 'PACK_RETURN_NOTICE'] },
  ],
  rework: [
    { id: 'batches', label: '仓内待处理', kinds: [] },
    { id: 'sends', label: '送修在外与进度', kinds: ['REWORK_SEND'] },
    {
      id: 'history',
      label: '办理记录',
      kinds: ['DEFECT_RETURN', 'REWORK_RETURN', 'REWORK_CLOSE', 'DEFECT_TO_NORMAL', 'DEFECT_SCRAP'],
    },
  ],
}
export function semiLaneFor(desk: HandoffDesk, row: WarehouseDocument, documents: Documents) {
  if (row.kind === 'RECEIPT' && desk === 'rework' && row.data.receipt_class === 'REWORK_LINKED') return 'history'
  if (row.kind === 'DEFECT_RETURN' && desk === 'packaging') {
    return documents.get(row.data.original_id)?.kind === 'PACK_SEND' ? 'history' : undefined
  }
  if (row.kind === 'RETURN') {
    const original = documents.get(row.data.original_id)?.kind
    if (desk === 'processing' && original === 'PROCESS_SEND') return 'returns'
    if (desk === 'packaging' && original === 'PACK_SEND') return 'history'
    return undefined
  }
  return semiLanes[desk].find((lane) => lane.kinds.includes(row.kind))?.id
}
export function resolveSemiLane(desk: HandoffDesk, query: LocationQuery, documents: Documents) {
  const lanes = semiLanes[desk]
  const row = typeof query.record === 'string' && documents.get(query.record)
  const linked = row && semiLaneFor(desk, row, documents)
  const requested =
    typeof query.batch === 'string' && desk === 'rework'
      ? 'batches'
      : linked || query[desk + '_lane'] || (desk !== 'packaging' && query.followup === 'pending' ? 'sends' : '')
  return lanes.find((lane) => lane.id === requested) ?? lanes[0]!
}

export function semiBusinessRoute(row: WarehouseDocument, documents: Documents) {
  function target(section: string, view: string, extra: Record<string, string> = {}, id = row.id) {
    return {
      path: WAREHOUSE_HOME + '/semi-finished-warehouse/' + section,
      query: { factory: WAREHOUSE_FACTORY, view, record: id, ...extra },
    }
  }
  const destination = (source: WarehouseDocument) => {
    if (source.data.source_meta) {
      const ref = source.data.source_meta.reference
      const kind = source.kind
      if (kind.startsWith('STOCKTAKE_')) return target('inventory', 'stocktake', { count: ref }, '')
      if (kind === 'PERIOD_CHECK_ASSIGN') {
        const m = source.data.source_meta,
          month = m.origin_month || ref
        return periodCheckLink(
          {
            id: m.check_id || '',
            level: 'FOLLOWUP',
            title: ref,
            reason: '',
            action: '',
            assignee_id: '',
            assignee: '',
            assignee_username: '',
            count_no: '',
            refs: m.refs || [],
            search: m.search || '',
            destination: m.destination || '',
            origin_month: month,
          },
          month,
          m.refs?.[0],
        )
      }
      if (kind.startsWith('F3_REVIEW_'))
        return target('exceptions', 'differences', { review: source.data.source_meta.review_id || '' }, '')
      if (kind === 'F3_LATE_REVIEW')
        return target(
          'receipts',
          'processing',
          { processing_lane: 'returns' },
          source.data.source_meta.late_receipt_id || '',
        )
      if (kind === 'F3_PROCESS_GROUP')
        return target(
          'receipts',
          'processing',
          { processing_lane: 'returns' },
          source.data.source_meta.group_point_ids?.[0] || '',
        )
      if (kind.startsWith('PERIOD_')) return target('closing', 'records', { month: ref }, '')
      if (kind === 'SEMI_RELEASE_IMPORT') return target('receipts', 'import-review', {}, '')
      if (kind.startsWith('F3_CARRY_') || kind === 'F3_OPEN_FEE')
        return target('inventory', 'opening', { carry: source.data.source_meta.opening_record_id || '' }, '')
      if (kind === 'OPENING_IMPORT')
        return target('inventory', 'opening', { opening_batch: source.data.source_meta.opening_batch_no || ref }, '')
      if (kind === 'UNFINISHED_OPENING' || kind === 'UNFINISHED_VOID')
        return target(
          'inventory',
          'opening',
          { opening_lane: 'clues', clue: source.data.source_meta.clue_id || '' },
          '',
        )
      if (kind.startsWith('MASTER_')) {
        const ids = source.data.source_meta.master_targets?.map((r) => r.id).filter(Boolean) || []
        return target(
          'master',
          kind === 'MASTER_UNIT'
            ? 'units'
            : kind === 'MASTER_PARTNER'
              ? 'partners'
              : kind.startsWith('MASTER_LOCATION')
                ? 'locations'
                : 'items',
          ids.length ? { master_ids: ids.join(',') } : { master_unresolved: '1' },
          '',
        )
      }
    }
    const desks: HandoffDesk[] = ['processing', 'rework', 'packaging']
    for (const desk of desks) {
      const lane = semiLaneFor(desk, source, documents)
      if (lane)
        return target(
          desk === 'processing' ? 'receipts' : desk === 'packaging' ? 'inventory' : 'exceptions',
          desk,
          { [desk + '_lane']: lane },
          source.id,
        )
    }
    if (source.kind === 'RETURN' && source.data.original_id && !documents.has(source.data.original_id)) return undefined
    switch (source.kind) {
      case 'F2_PLAN_CHANGE':
      case 'SEMI_RELEASE_CHANGE':
        return target('receipts', 'pending', { release: source.data.original_id }, source.data.original_id)
      case 'F2_ATTRIBUTION_REQUEST':
      case 'F2_ATTRIBUTION_DECISION':
        return target(
          'exceptions',
          'differences',
          {
            review_lane: 'attributions',
            review: source.kind === 'F2_ATTRIBUTION_REQUEST' ? source.id : source.data.original_id,
          },
          '',
        )
      case 'F2_OUTSIDE_ATTRIBUTION':
        return target('receipts', 'processing', { processing_lane: 'returns' }, source.data.original_id)
      case 'F2_ATTRIBUTION':
      case 'F2_SPLIT':
      case 'F2_REWORK_LINK':
        return target('receipts', 'history', {}, source.data.original_id)
      case 'F2_DELIVERY':
        return target(
          'receipts',
          'history',
          {},
          (source.data as unknown as { document_ids?: string[] }).document_ids?.[0] || '',
        )
      case 'PROCESS_ARRIVAL':
        return target('receipts', 'processing', { processing_lane: 'tasks' }, source.id)
      case 'SEMI_RELEASE':
        return target('receipts', 'pending', source.reversed ? {} : { release: source.id }, source.id)
      case 'RECEIPT':
        return target('receipts', 'history', {}, source.id)
      case 'REQUEST_CLOSE':
        return target('inventory', 'pending-issues', {}, source.data.original_id)
      case 'REQUEST':
        return target('inventory', 'pending-issues', {}, source.id)
      case 'STOCK_HOLD':
      case 'STOCK_RELEASE':
        return target('exceptions', 'holds', { holds_lane: 'history' }, source.id)
      case 'CORRECTION':
        return target('exceptions', 'differences', {}, source.id)
      case 'ISSUE':
      case 'TRANSFER':
      case 'STOCKTAKE':
      case 'OPENING':
      case 'RETURN':
      case 'LOCATION_BIND':
      case 'QUALITY':
        return target('inventory', 'movements', {}, source.id)
    }
    return undefined
  }
  if (row.kind !== 'RELEASE_LINK') return destination(row)
  const original = documents.get(row.data.original_id)
  if (original) return destination(original)
  return row.data.release_id
    ? target('receipts', 'pending', { release: row.data.release_id }, row.data.release_id)
    : undefined
}

export function semiRecordAllowed(
  section: string,
  view: string,
  row: WarehouseDocument,
  documents: Documents,
  kinds: readonly Kind[],
) {
  if (section === 'inventory' && view === 'movements')
    return kinds.includes(row.kind) || row.kind === 'LOCATION_BIND' || row.kind === 'QUALITY'
  if (view === 'processing' || view === 'packaging' || view === 'rework')
    return (view === 'processing' && row.kind === 'PROCESS_ARRIVAL') || !!semiLaneFor(view, row, documents)
  if (section === 'exceptions' && view === 'holds') return row.kind === 'STOCK_HOLD' || row.kind === 'STOCK_RELEASE'
  return kinds.includes(row.kind)
}

export function referencePlaceholder(kind: Kind) {
  switch (kind) {
    case 'ISSUE':
      return '不关联申请，直接出库'
    case 'CORRECTION':
      return '请选择需要冲销的原单'
    case 'REQUEST_CLOSE':
      return '请选择原领料申请'
    case 'PROCESS_RETURN':
      return '请选择原加工发出单'
    case 'PACK_RECEIVE':
      return '请选择原包装发出单'
    default:
      return '请选择原发出单'
  }
}
