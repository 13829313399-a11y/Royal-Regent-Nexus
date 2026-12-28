import type { ReceiptCounts } from '@/api/fabricReceiving'

export const receiptCountFields = [
  { key: 'counted_quantity', label: '实点数量' },
  { key: 'damaged_quantity', label: '破损数量' },
  { key: 'rejected_quantity', label: '拒收数量' },
  { key: 'other_unusable_quantity', label: '其他不可用' },
] as const

export function newReceiptCounts(countedQuantity = ''): ReceiptCounts {
  return { counted_quantity: countedQuantity, damaged_quantity: '0', rejected_quantity: '0', other_unusable_quantity: '0' }
}

export const newReceiptRow = (key: number) => ({
  key, ...newReceiptCounts(), location_id: '', dye_lot: '', roll_no: '',
})
export type ReceiptRow = ReturnType<typeof newReceiptRow>

export function receiptRowDirty(row: ReceiptRow) {
  return row.counted_quantity || row.location_id || row.dye_lot || row.roll_no ||
    receiptCountFields.slice(1).some(({ key }) => row[key] !== '0')
}

export function receiptRowTotal(rows: readonly ReceiptRow[]) {
  function sum(values: (bigint | undefined)[]) {
    if (values.some(value => value === undefined)) return undefined
    const result = quantityText(values.reduce<bigint>((total, value) => total + value!, 0n))
    return receiptQuantity(result) === undefined ? undefined : result
  }
  const counted = sum(rows.map(row => receiptQuantity(row.counted_quantity)))
  const accepted = sum(rows.map(receiptNetQuantity))
  const damaged = sum(rows.map(row => receiptQuantity(row.damaged_quantity)))
  const rejected = sum(rows.map(row => receiptQuantity(row.rejected_quantity)))
  const other = sum(rows.map(row => receiptQuantity(row.other_unusable_quantity)))
  return { counted, accepted, damaged, rejected, other, returned: sum([damaged, rejected, other].map(value => receiptQuantity(value ?? ''))) }
}

export function receiptRowPayload(row: ReceiptRow, fabric: boolean, location: string) {
  return { quantity: quantityText(receiptNetQuantity(row)!), location, location_id: row.location_id,
    dye_lot: fabric ? row.dye_lot : '', roll_no: fabric ? row.roll_no : '',
    counted_quantity: row.counted_quantity.trim(), damaged_quantity: row.damaged_quantity.trim(),
    rejected_quantity: row.rejected_quantity.trim(), other_unusable_quantity: row.other_unusable_quantity.trim() }
}

export function receiptNetQuantity(counts: ReceiptCounts): bigint | undefined {
  const counted = receiptQuantity(counts.counted_quantity)
  const damaged = receiptQuantity(counts.damaged_quantity)
  const rejected = receiptQuantity(counts.rejected_quantity)
  const other = receiptQuantity(counts.other_unusable_quantity)
  if (counted === undefined || damaged === undefined || rejected === undefined || other === undefined) return undefined
  const net = counted - damaged - rejected - other
  return net >= 0n ? net : undefined
}

export function duplicateReceiptSplitMessage(rows: readonly { dye_lot: string; roll_no: string; location_id: string }[]) {
  const firstRowByRoll = new Map<string, number>()
  for (const [index, row] of rows.entries()) {
    const keyParts = [row.dye_lot.trim(), row.roll_no.trim(), row.location_id]
    if (keyParts.some(value => !value)) continue
    const key = JSON.stringify(keyParts)
    const first = firstRowByRoll.get(key)
    if (first !== undefined) return `第 ${first} 项和第 ${index + 1} 项的缸号、卷号和仓位相同，请合并核对。`
    firstRowByRoll.set(key, index + 1)
  }
}

// Six decimal places in the backend contract; avoid floating point in receipt previews.
const scale = 1_000_000n
export function receiptQuantity(value: string): bigint | undefined {
  if (!/^\d{1,12}(\.\d{1,6})?$/.test(value.trim())) return undefined
  const [whole, fraction = ''] = value.trim().split('.')
  const result = BigInt(whole!) * scale + BigInt(fraction.padEnd(6, '0'))
  return result < 1_000_000_000_000n * scale ? result : undefined
}
export function quantityText(value: bigint): string {
  const whole = value / scale, fraction = String(value % scale).padStart(6, '0').replace(/0+$/, '')
  return fraction ? `${whole}.${fraction}` : String(whole)
}
export function receiptTotal(values: string[]): string | undefined {
  const amounts = values.map(receiptQuantity)
  if (!amounts.length || !amounts.every(value => value !== undefined && value > 0n)) return undefined
  const total = amounts.reduce<bigint>((sum, value) => sum + value!, 0n)
  return total < 1_000_000_000_000n * scale ? quantityText(total) : undefined
}

export function quotaQuantity(value: string) {
  const clean = value.trim().replace(/^\+/, '').replace(/^0+(?=\d)/, '')
  return receiptQuantity(clean.includes('.') ? clean.replace(/0+$/, '').replace(/\.$/, '') : clean)
}

export type ReceiptValuationSplit = { priced: string; free: string } | 'unavailable'

export function receiptValuationSplit(quantity: string | undefined, ordered: string | null | undefined, occupied: string | undefined,
  customerSupply = false): ReceiptValuationSplit | undefined {
  const total = receiptQuantity(quantity ?? '')
  if (total === undefined) return
  if (customerSupply) return { priced: '0', free: quantityText(total) }
  if (!ordered) return
  const order = quotaQuantity(ordered)
  const used = quotaQuantity(occupied ?? '0')
  if (order === undefined || used === undefined) return 'unavailable'
  const available = order > used ? order - used : 0n
  const priced = total < available ? total : available
  return { priced: quantityText(priced), free: quantityText(total - priced) }
}
// Round the complete receipt once to cents, matching Decimal HALF_UP.
export function receiptAmount(quantity: string, price: string): string | undefined {
  const count = receiptQuantity(quantity), rate = receiptQuantity(price)
  if (count === undefined || rate === undefined) return undefined
  const cents = (count * rate + 5_000_000_000n) / 10_000_000_000n
  return `${cents / 100n}.${String(cents % 100n).padStart(2, '0')}`
}
export function receiptAmountTotals(rows: { amount?: string; currency: string }[]): { currency: string; amount: string }[] {
  const groups = new Map<string, bigint>()
  for (const row of rows) {
    if (!row.currency || row.amount === undefined) continue
    const [whole, cents] = row.amount.split('.')
    groups.set(row.currency, (groups.get(row.currency) ?? 0n) + BigInt(whole! + cents!))
  }
  return [...groups].map(([currency, cents]) => ({ currency, amount: `${cents / 100n}.${String(cents % 100n).padStart(2, '0')}` }))
}
