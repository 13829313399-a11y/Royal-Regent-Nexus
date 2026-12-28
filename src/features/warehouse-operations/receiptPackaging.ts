import type { WarehouseBatch } from '@/api/warehouseOperations'
import type { ReceiptPackagingInput, MaterialCategory } from '@/api/fabricReceiving'
import { quantityText, receiptQuantity, type ReceiptRow } from './receiptQuantities'

// Convert just this live stock row. Never split or sum a receipt group's original counted quantity.
export function remainingBundles(batch: Pick<WarehouseBatch, 'quantity' | 'unit' | 'bundle_standard' | 'packaging_reversed'>) {
  if (batch.packaging_reversed) return ''
  const standard = receiptQuantity(batch.bundle_standard ?? '')
  const remaining = receiptQuantity(batch.quantity)
  if (!standard || remaining === undefined || !batch.unit) return '未记整捆标准'
  if (!remaining) return '按标准剩余：0整捆'
  const whole = remaining / standard
  const tail = remaining % standard
  return '按标准剩余：' + [whole ? whole + '整捆' : '', tail ? quantityText(tail) + batch.unit + '尾料' : '']
    .filter(Boolean).join('＋')
}

export function newReceiptPackaging(): ReceiptPackagingInput {
  return { standard_quantity: '', note: '' }
}

export function receiptPackagingDirty(draft: ReceiptPackagingInput) {
  return Boolean(draft.standard_quantity || draft.note)
}

export function validReceiptPackaging(draft: ReceiptPackagingInput, category: MaterialCategory | '') {
  return category !== 'FABRIC' || !receiptPackagingDirty(draft) || (receiptQuantity(draft.standard_quantity) ?? 0n) > 0n
}

export function packagingPayload(draft: ReceiptPackagingInput, category: MaterialCategory | '') {
  return category === 'FABRIC' && draft.standard_quantity.trim() ? {
    packaging: { standard_quantity: draft.standard_quantity.trim(), note: draft.note.trim() },
  } : {}
}

export function packagingPreview(rows: ReceiptRow[], standard: string) {
  const base = receiptQuantity(standard)
  if (!base) return []
  const groups = new Map<string, { lot: string; location: string; counted: bigint }>()
  for (const row of rows) {
    const counted = receiptQuantity(row.counted_quantity)
    const lot = row.dye_lot.trim()
    if (!counted || !lot || !row.location_id) continue
    const key = JSON.stringify([lot, row.location_id])
    const group = groups.get(key)
    if (group) group.counted += counted
    else groups.set(key, { lot, location: row.location_id, counted })
  }
  return [...groups.entries()].map(([key, { lot, location, counted }]) => ({
    key, lot, location, counted: quantityText(counted), whole: String(counted / base),
    tail: counted % base ? quantityText(counted % base) : undefined,
  }))
}
