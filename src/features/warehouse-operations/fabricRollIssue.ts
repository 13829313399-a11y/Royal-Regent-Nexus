import type { FabricRollIssue, WarehouseBatch, WarehouseDocument } from '@/api/warehouseOperations'
import { quantityText, receiptQuantity } from './receiptQuantities'

export function pendingRollIssue(key: string): FabricRollIssue | undefined {
  try {
    const raw = sessionStorage.getItem(`fabric-roll-issue:${key}`)
    if (raw) return JSON.parse(raw) as FabricRollIssue
  } catch { /* Browsers may disable storage. */ }
}

export function keepPendingRollIssue(key: string, issue?: FabricRollIssue) {
  try {
    if (issue) sessionStorage.setItem(`fabric-roll-issue:${key}`, JSON.stringify(issue))
    else sessionStorage.removeItem(`fabric-roll-issue:${key}`)
  } catch { /* Keep the in-page confirmation when storage is unavailable. */ }
}

export function isPhysicalRoll(batch: WarehouseBatch) {
  return batch.material_category === 'FABRIC' && !!batch.lot && !!batch.roll_no
}

export function canPickRoll(batch: WarehouseBatch) {
  return isPhysicalRoll(batch) && !!batch.location_id && batch.location_verified !== false
    && batch.quality_status !== 'HOLD' && batch.quality_status !== 'REJECTED'
    && (receiptQuantity(batch.available_quantity ?? batch.quantity) ?? 0n) > 0n
}

export function requestRemainder(total: string, issued = '0') {
  const difference = (receiptQuantity(total) ?? 0n) - (receiptQuantity(issued) ?? 0n)
  return quantityText(difference > 0n ? difference : 0n)
}

export function requestExtra(total: string, issued = '0') {
  return requestRemainder(issued, total)
}

export function rollLot(batch: Pick<WarehouseBatch, 'lot' | 'counterparty' | 'id'>) {
  return batch.lot && batch.counterparty ? JSON.stringify([batch.lot, batch.counterparty]) : batch.id
}

export function sameFabricMaterial(batch: WarehouseBatch, identity: WarehouseBatch | WarehouseDocument['data']) {
  return batch.item_code === identity.item_code && batch.item_name === identity.item_name
    && batch.unit === identity.unit && batch.process_state === identity.process_state
    && batch.material_category === identity.material_category
}

export function rollCandidates(stock: WarehouseBatch[], identity?: WarehouseBatch | WarehouseDocument['data'], sameLots = new Set<string>()) {
  return stock.filter(batch => canPickRoll(batch) && (!identity || sameFabricMaterial(batch, identity))).map(batch => {
    const same = sameLots.has(rollLot(batch))
    const common = batch.customer_name?.trim() === '共用'
    return { batch, rank: same ? 0 : common ? 1 : 2, reason: same ? '沿用原发料缸' : common ? '共用布料' : '按入库日期先发老料' }
  }).sort((a, b) => a.rank - b.rank || a.batch.received_on.localeCompare(b.batch.received_on)
    || a.batch.roll_no.localeCompare(b.batch.roll_no) || a.batch.id.localeCompare(b.batch.id))
}

export function rollAllowance(total: string, issued: string, proposed: bigint) {
  const order = receiptQuantity(total) ?? 0n
  const before = receiptQuantity(issued) ?? 0n
  const due = order > before ? order - before : 0n
  const over = proposed > due ? proposed - due : 0n
  const percentage = order > 0n ? quantityText((over * 100_000_000n + order / 2n) / order) : '0'
  return { due, over, percentage, needsApproval: due > 0n && over * 10n > order }
}

export const fabricInventoryPath = '/modules/pmc-warehouse/fabric-warehouse/inventory'

export function fabricRecord(id: string, request = false) {
  return { path: fabricInventoryPath, query: { factory: 'huakang-c', view: request ? 'pending-issues' : 'movements', record: id } }
}

export function fabricRollStock(id: string) {
  return { path: fabricInventoryPath, query: { factory: 'huakang-c', view: 'stock', batch: id } }
}
