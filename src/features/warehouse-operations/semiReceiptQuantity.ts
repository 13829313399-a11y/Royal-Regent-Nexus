// Match the existing receipt quantity contract (positive / nonnegative, < 1e12,
// up to six decimal places). Use exact millionths for presentation, never stock writes.
export function receiptMicros(raw: string, allowZero: boolean): bigint | undefined {
  const m = /^\+?(?:(\d+)(?:\.(\d*))?|\.(\d+))(?:[eE]([+-]?\d+))?$/.exec(raw.trim())
  if (!m || raw.length > 32) return
  const fraction = m[2] ?? m[3] ?? ''
  const exponent = Number(m[4] ?? '0') - fraction.length
  if (!Number.isSafeInteger(exponent) || exponent < -6 || exponent > 18) return
  const n = BigInt((m[1] ?? '0') + fraction) * 10n ** BigInt(exponent + 6)
  if (n >= 1000000000000000000n || (!allowZero && n === 0n)) return
  return n
}
export function receiptText(n: bigint): string {
  const negative = n < 0n
  const digits = (negative ? -n : n).toString().padStart(7, '0')
  return (negative ? '-' : '') + (digits.slice(0, -6) + '.' + digits.slice(-6)).replace(/0+$/, '').replace(/\.$/, '')
}
export function receiptDifference(reported: string, actual: string) {
  const a = receiptMicros(actual, false),
    r = receiptMicros(reported, true)
  return a === undefined || r === undefined ? undefined : a - r
}
import type { SemiPacking } from '@/api/warehouseOperations'
export type { SemiPacking }
export const packNames: Record<SemiPacking['kind'], string> = {
  BOX: '箱',
  CARTON: '纸箱',
  CRATE: '胶箱',
  BAG: '袋',
  LOOSE: '散数',
}
export function packInspection(rows: SemiPacking[], actual: string, confirmed: boolean) {
  let total = 0n
  for (const row of rows) {
    const amount = receiptMicros(row.per_pack, false)
    const count = row.kind === 'LOOSE' ? 1000000n : receiptMicros(row.count, false)
    if (amount === undefined || count === undefined || count % 1000000n !== 0n)
      return { status: '包装明细不完整或数量无效', blocking: true, total: undefined }
    total += (count / 1000000n) * amount
    if (total >= 1000000000000000000n)
      return { status: '包装合计超过可登记的数量范围', blocking: true, total: undefined }
  }
  if (!rows.length) return { status: '', blocking: false, total: undefined }
  const n = receiptMicros(actual, false)
  if (n === undefined) return { status: '包装已填，待实点', blocking: false, total }
  if (total !== n)
    return { status: confirmed ? '包装差异已核' : '包装合计与实点不同，请核对', blocking: !confirmed, total }
  return { status: '包装合计相符', blocking: false, total }
}
