import type { SemiOrderProgress, WarehouseDocument } from '@/api/warehouseOperations'
import { sumQuantities } from './operations'

// Opening quantities are evidence of opening balances, never first receipts.
export function associatedOpening(
  order: SemiOrderProgress,
  release: WarehouseDocument,
  documents: WarehouseDocument[],
) {
  const ids = new Set(order.document_ids)
  const rows = documents.filter(
    (row) =>
      ids.has(row.id) &&
      row.kind === 'OPENING' &&
      !row.reversed &&
      row.data.release_id === release.id &&
      row.data.item_code === release.data.item_code &&
      row.data.process_state === release.data.process_state &&
      row.data.unit === release.data.unit,
  )
  if (!rows.length) return undefined
  return { quantity: sumQuantities(rows.map((row) => row.data.quantity)), rows }
}
