import type { SemiPostingWindow, WarehouseDocument } from '@/api/warehouseOperations'

export function protectedByLock(window: SemiPostingWindow | null | undefined, row?: WarehouseDocument) {
  if (!window || !row) return false
  const month = row.data.semi_accounting_period || row.business_date.slice(0, 7)
  return month <= window.through
}

export function postingWarning(
  window: SemiPostingWindow | null | undefined,
  day: string,
  kind: string,
  original?: WarehouseDocument,
) {
  if (!window || !day) return ''
  let direction = window.directions[kind] || 'NATURAL'
  if (kind === 'CORRECTION' && original) {
    if (protectedByLock(window, original)) return window.through + ' 已锁账，不能冲销影响该期的原单。'
    const originalDirection = original.data.semi_accounting_direction || window.directions[original.kind]
    direction = originalDirection === 'ISSUE' ? 'RECEIPT' : originalDirection === 'RECEIPT' ? 'ISSUE' : 'NATURAL'
  }
  const first = window.starts[direction]
  return day < first ? window.through + ' 已锁账。' + first + ' 之前发生的这类业务，须先请主管核实原期。' : ''
}
