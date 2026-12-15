import type { PortalOrder, PortalShipment, ShipmentLine } from '@/api/cartonSupplierPortal'

const amount = (value: unknown) => {
  if (value == null || !/^\d+(?:\.\d{1,4})?$/.test(String(value))) return
  const [whole, fraction = ''] = String(value).split('.')
  return BigInt(whole! + fraction.padEnd(4, '0'))
}
const format = (value: bigint) => (value / 10000n).toString() +
  ('.' + (value % 10000n).toString().padStart(4, '0')).replace(/\.?0+$/, '')

type Entry = { source: Pick<ShipmentLine, 'order_line_id' | 'unit'>; inbound: bigint | undefined }

// The portal's received_quantity already includes prior effective receipts and opening balances.
// remaining_to_ship excludes shipments in transit and is not the purchase balance.
export function purchasePending(orders: PortalOrder[], entries: Entry[]) {
  const inbound = new Map<string, bigint | undefined>()
  const units = new Map<string, string>()
  for (const { source, inbound: qty } of entries) {
    const id = source.order_line_id
    if (!id) continue
    const prior = inbound.has(id) ? inbound.get(id) : 0n
    const unit = units.get(id) ?? source.unit
    units.set(id, unit)
    inbound.set(id, unit !== source.unit || prior == null || qty == null || qty < 0n ? undefined : prior + qty)
  }
  const result = new Map<string, string>()
  for (const order of orders) {
    if (order.awaiting_issue) continue
    for (const line of order.lines) {
      const qty = inbound.get(line.id)
      if (qty == null || !line.unit || units.get(line.id) !== line.unit) continue
      const required = amount(line.required_quantity), received = amount(line.received_quantity)
      if (required == null || received == null) continue
      const balance = required - received - qty
      result.set(line.id, format(balance > 0n ? balance : 0n) + ' ' + line.unit)
    }
  }
  return result
}

export function receiptTotal(lines: { effective_quantity: string; unit: string }[]) {
  const totals = new Map<string, bigint>()
  for (const line of lines) {
    const qty = amount(line.effective_quantity)
    if (!line.unit || qty == null) return ''
    totals.set(line.unit, (totals.get(line.unit) ?? 0n) + qty)
  }
  return [...totals].map(([unit, qty]) => format(qty) + ' ' + unit).join('、')
}

// Only use posted sibling batches from the same shipment. Missing evidence is not a zero balance.
export function retainedReceipts(shipment: PortalShipment, receiptId: string) {
  if (!shipment.acceptance_history?.some(h => h.receipt_id === receiptId && h.status === 'POSTED')) return ''
  const lines = []
  const seen = new Set([receiptId])
  for (const batch of shipment.acceptance_history ?? []) {
    if (batch.status !== 'POSTED' || batch.receipt_id === receiptId) continue
    if (!batch.receipt_id || seen.has(batch.receipt_id) || !batch.lines.length) return ''
    seen.add(batch.receipt_id)
    for (const row of batch.lines) {
      const source = shipment.lines.find(line => line.id === row.shipment_line_id)
      const received = amount(row.received_quantity), damaged = amount(row.damaged_quantity)
      const rejected = amount(row.rejected_quantity), unusable = amount(row.unusable_quantity)
      if (!source || received == null || damaged == null || rejected == null || unusable == null) return ''
      const effective = received - damaged - rejected - unusable
      if (effective < 0n) return ''
      lines.push({ effective_quantity: format(effective), unit: source.unit })
    }
  }
  return receiptTotal(lines)
}
