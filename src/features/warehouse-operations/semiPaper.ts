import type { WarehouseDocument, WarehouseOperationKind } from '@/api/warehouseOperations'

import type { SemiMasterRecord } from '@/api/semiMaster'

// Normalize only for comparison. Never rewrite the paper number in a form or on an export.
export const paperKey = (value?: string) => value?.normalize('NFKC').replace(/\s+/g, '').toLowerCase() || ''
const receiptKinds = new Set(['RECEIPT', 'REWORK_RETURN', 'PROCESS_LATE_RETURN', 'PROCESS_ARRIVAL', 'PROCESS_RETURN'])

type Partner = Pick<SemiMasterRecord, 'id' | 'kind' | 'code' | 'name' | 'aliases'>

function partnerIds(label: string | undefined, records: Partner[], exactId?: string) {
  if (exactId) return new Set([exactId])
  const key = paperKey(label)
  return new Set(
    records
      .filter(
        (r) =>
          r.kind === 'PARTNER' &&
          key &&
          [r.code, r.name, ...(r.aliases || [])].some((spelling) => paperKey(spelling) === key),
      )
      .map((r) => r.id),
  )
}

// Ambiguous names cannot establish that identical signed papers are different.
// Associating a receipt to a dispatch requires an unambiguous match instead.
export function samePaperParty(
  left?: string,
  right?: string,
  records: Partner[] = [],
  priorId?: string,
  currentId?: string,
) {
  const prior = partnerIds(left, records, priorId),
    current = partnerIds(right, records, currentId)
  if (prior.size && current.size) return [...prior].some((id) => current.has(id))
  return !paperKey(left) || !paperKey(right) || paperKey(left) === paperKey(right)
}
export function matchesHandover(
  left: string | undefined,
  right: string | undefined,
  records: Partner[] = [],
  priorId?: string,
) {
  if (!paperKey(left) || !paperKey(right)) return false
  if (left === right) return true
  const prior = partnerIds(left, records, priorId),
    current = partnerIds(right, records)
  return prior.size === 1 && current.size === 1 && [...prior].some((id) => current.has(id))
}

function paperIssuer(row: WarehouseDocument, documents: WarehouseDocument[]) {
  const data = row.data
  if (row.kind === 'REWORK_RETURN' || row.kind === 'PROCESS_LATE_RETURN')
    return documents.find((d) => d.id === data.original_id)?.data || data
  if (row.kind === 'PROCESS_ARRIVAL' || row.kind === 'PROCESS_RETURN') {
    const source = row.kind === 'PROCESS_RETURN' && documents.find((d) => d.id === data.original_id)?.data
    const taskId = (source && source.task_id) || data.task_id
    return (taskId && documents.find((d) => d.id === taskId)?.data) || source || data
  }
  return data
}

type PaperLookup = {
  records?: Partner[]
  kind: WarehouseOperationKind
  paper?: string
  line?: string
  party?: string
  processorId?: string
  taskId?: string
  arrivalId?: string
}
export function previousReceipt(documents: WarehouseDocument[], input: PaperLookup) {
  const paper = paperKey(input.paper)
  const line = paperKey(input.line)
  const party = paperKey(input.party)
  if (!paper || !party || !receiptKinds.has(input.kind)) return
  return documents.find((row) => {
    const d = row.data
    if (!receiptKinds.has(row.kind) || row.reversed || paperKey(d.source_no) !== paper) return false
    const issuer = paperIssuer(row, documents)
    if (
      !samePaperParty(
        issuer.counterparty || d.counterparty,
        input.party,
        input.records,
        issuer.processor_snapshot?.id || issuer.semi_processor_id,
        input.processorId,
      )
    )
      return false
    // A grouped handover is a single paper, even if a clerk invents another line.
    if (input.kind === 'RECEIPT' || d.receipt_group_id) return true
    if (line && d.source_line && paperKey(d.source_line) !== line) return false
    if (
      ['REWORK_RETURN', 'PROCESS_LATE_RETURN'].includes(input.kind) ||
      ['REWORK_RETURN', 'PROCESS_LATE_RETURN'].includes(row.kind)
    )
      return true
    if (row.kind === 'RECEIPT') return !!input.processorId
    if (input.kind === 'PROCESS_RETURN' && row.kind === 'PROCESS_RETURN') {
      if (input.processorId && d.arrival_id) return true
      const original = documents.find((r) => r.id === d.original_id)
      return !!input.taskId && input.taskId === (original?.data.task_id || d.task_id)
    }
    if (input.kind === 'PROCESS_ARRIVAL' && row.kind === 'PROCESS_RETURN') return !!d.arrival_id
    if (input.kind === 'PROCESS_RETURN' && row.kind === 'PROCESS_ARRIVAL') {
      // Only the actual source arrival may share a line with its count.
      return input.arrivalId !== undefined && input.arrivalId !== row.id
    }
    return row.kind === input.kind
  })
}

export function receiptPaperIssue(documents: WarehouseDocument[], input: PaperLookup) {
  const old = previousReceipt(documents, input)
  if (!old) return ''
  const paper = old.data.source_no + (old.data.source_line ? ' / ' + old.data.source_line : '')
  const status = old.kind === 'PROCESS_ARRIVAL' ? '已有到厂记录，请沿原到厂凭证点收' : '已登记，请核对原入库记录'
  return paper + '（' + old.business_date + '）' + status
}

export function stockPaperIssue(
  documents: WarehouseDocument[],
  input: {
    kind: string
    source_no?: string
    source_line?: string
    batch_id?: string
    original_id?: string
    counterparty?: string
    business_date: string
  },
  records: Partner[] = [],
) {
  const defect = input.kind === 'DEFECT_RETURN'
  const link = input.kind === 'ISSUE' ? 'batch_id' : input.kind === 'RETURN' || defect ? 'original_id' : undefined
  const paper = paperKey(input.source_no),
    line = paperKey(input.source_line)
  const independent = defect && !input.original_id
  if (!link || !paper || (!independent && !input[link])) return ''
  for (const row of documents) {
    const data = row.data
    if (row.kind !== input.kind || paperKey(data.source_no) !== paper) continue
    const registered = paperKey(data.source_line)
    if (line && registered && registered !== line) continue
    if (defect && (independent || !data.original_id)) {
      const partyFor = (ref?: string, fallback?: string) =>
        paperKey((ref && documents.find((d) => d.id === ref)?.data.counterparty) || fallback)
      const party = partyFor(input.original_id, input.counterparty),
        prior = partyFor(data.original_id, data.counterparty)
      if (!samePaperParty(party, prior, records)) continue
    } else if (data[link] !== input[link]) continue
    if (row.reversed) {
      const reversal = documents.find((doc) => doc.kind === 'CORRECTION' && doc.data.original_id === row.id)
      if (reversal && reversal.business_date > input.business_date)
        return '重办日期不能早于原行冲销日 ' + reversal.business_date
      continue
    }
    const label = input.kind === 'ISSUE' ? '本批次领料' : defect ? '不良退回' : '该笔原发的退料'
    const existing = label + '凭证 ' + data.source_no
    if (!registered) return existing + ' 已登记，原记录无行号，请先核对原单'
    return existing + ' 第 ' + data.source_line + ' 行已登记。如为另一行，请在「更多凭证信息」填写纸单行号。'
  }
  return ''
}
