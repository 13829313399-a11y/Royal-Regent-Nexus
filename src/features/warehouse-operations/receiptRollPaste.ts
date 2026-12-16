import { newReceiptRow, quantityText, receiptQuantity, type ReceiptRow } from './receiptQuantities'

export interface PasteRoll {
  quantity: string
  rollNo?: string
}

export function parseRollPaste(text: string, capacity: number):
  { rolls: PasteRoll[]; total: string; error?: never } | { error: string; rolls?: never; total?: never } {
  const rolls: PasteRoll[] = []
  const labels = new Set<string>()
  let total = 0n
  for (const [index, line] of text.split(/\r\n?|\n/).entries()) {
    const value = line.trim()
    if (!value) continue
    const columns = line.split('\t').map(column => column.trim())
    if (columns.length > 2 || columns.some(column => !column)) {
      return { error: `第 ${index + 1} 行只需填写数量，或按「卷号、数量」两列粘贴。` }
    }
    const shorthand = columns.length === 1 ? /^([1-9]\d{0,3})\s*[×xX*]\s*(.+)$/.exec(value) : undefined
    const count = shorthand ? Number(shorthand[1]) : 1
    const quantity = receiptQuantity(shorthand?.[2] ?? columns.at(-1)!)
    if (quantity === undefined || quantity <= 0n) {
      return { error: `第 ${index + 1} 行数量须大于 0，最多六位小数。` }
    }
    if (rolls.length + count > capacity) return { error: `现有明细还可录入 ${Math.max(0, capacity)} 支，请分批录入。` }
    const rollNo = columns.length === 2 ? columns[0] : undefined
    if (rollNo) {
      if (rollNo.length > 128) return { error: `第 ${index + 1} 行卷号不能超过 128 个字符。` }
      if (labels.has(rollNo)) return { error: `第 ${index + 1} 行的卷号「${rollNo}」已在本次码单中出现。` }
      labels.add(rollNo)
    }
    total += quantity * BigInt(count)
    for (let roll = 0; roll < count; roll++) rolls.push({ quantity: quantityText(quantity), rollNo })
  }
  const totalText = quantityText(total)
  return receiptQuantity(totalText) !== undefined ? { rolls, total: totalText } : { error: '合计数量超出收料登记范围，请分批录入。' }
}

export function reusableRollRow(row: ReceiptRow, lot: string, location: string) {
  return !row.counted_quantity.trim() && !row.roll_no.trim() && (!row.dye_lot.trim() || row.dye_lot.trim() === lot) &&
    (!row.location_id || row.location_id === location) && receiptQuantity(row.damaged_quantity) === 0n &&
    receiptQuantity(row.rejected_quantity) === 0n && receiptQuantity(row.other_unusable_quantity) === 0n
}

export function appendReceiptRolls(rows: readonly ReceiptRow[], rolls: readonly PasteRoll[], lot: string, location: string,
  nextKey: () => number, requestId: string): ReceiptRow[] {
  const result = [...rows]
  const reusable = rows.flatMap((row, index) => reusableRollRow(row, lot, location) ? [index] : [])
  const prefix = requestId.replaceAll('-', '').slice(-18).toUpperCase()
  for (const [order, roll] of rolls.entries()) {
    const index = reusable[order] ?? result.length
    const row = result[index] ?? newReceiptRow(nextKey())
    result[index] = { ...row, counted_quantity: roll.quantity, dye_lot: lot, location_id: location,
      roll_no: roll.rollNo ?? `R-${prefix}-${String(row.key).padStart(2, '0')}` }
  }
  return result
}
