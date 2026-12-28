import type { WarehouseDocument } from '@/api/warehouseOperations'
import { receiptMicros, receiptText } from './semiReceiptQuantity'

export type PointAllocation = { send_id: string; consumed_quantity: string; output_quantity: string }

export function allocationsFor(sends: WarehouseDocument[]): PointAllocation[] {
  return sends.map((s) => ({
    send_id: s.id,
    consumed_quantity:
      sends.length === 1 &&
      receiptMicros(s.input_pending_quantity ?? '', true) === 0n &&
      (receiptMicros(s.consumed_quantity ?? '', true) ?? 0n) > 0n
        ? '0'
        : '',
    output_quantity: '',
  }))
}

export function filledAllocations(rows: PointAllocation[]) {
  return rows
    .filter((row) => row.consumed_quantity !== '' || row.output_quantity !== '')
    .map((row) => ({ ...row, output_quantity: row.output_quantity || '0' }))
}

// Check input per source in its own unit. Only outputs can be added across different materials.
// For one delivery with several lines, carry consumption forward in physical posting order.
export function allocationIssue(
  rows: PointAllocation[],
  taskId: string,
  point: bigint | undefined,
  lookup: (id: string) => WarehouseDocument | undefined,
  usedBySend = new Map<string, bigint>(),
  date?: string,
) {
  const active = filledAllocations(rows)
  if (!active.length) return '请填写实际耗用和产出分配'
  const seen = new Set<string>()
  let output = 0n
  for (const row of active) {
    const send = lookup(row.send_id)
    if (!send || send.kind !== 'PROCESS_SEND' || send.reversed || send.data.task_id !== taskId || seen.has(row.send_id))
      return '原发重复或已变化，请重新核对'
    seen.add(row.send_id)
    if (date && send.business_date > date) return '点收日不能早于对应的发出日'
    const pending = receiptMicros(send.input_pending_quantity ?? '', true)
    const consumed = receiptMicros(row.consumed_quantity, true)
    const assigned = receiptMicros(row.output_quantity, true)
    if (consumed === undefined || assigned === undefined) return '请填写有效的原发耗用及产出分配，实际无新增耗用填 0'
    if (!consumed && !assigned) return '未用这笔原发时，请把实耗和产出都留空'
    const prior = usedBySend.get(row.send_id) ?? 0n
    if (pending === undefined || pending < prior) return '原发可核销量已变化，请核对各笔原发'
    if (consumed > pending - prior)
      return '原发累计核销超量，本笔可用 ' + receiptText(pending - prior) + ' ' + send.data.unit
    if (!consumed && (pending > prior || !(prior || receiptMicros(send.consumed_quantity ?? '0', true))))
      return '仅有实际耗用且已核清的原发可填 0 续收'
    usedBySend.set(row.send_id, prior + consumed)
    output += assigned
  }
  if (point !== undefined && point !== output)
    return '产出分配合计 ' + receiptText(output) + '，须等于实际点收量 ' + receiptText(point)
  return ''
}
