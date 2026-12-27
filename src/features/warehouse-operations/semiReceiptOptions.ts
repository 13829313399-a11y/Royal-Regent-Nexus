import type { SemiMasterRecord } from '@/api/semiMaster'
import type { WarehouseDocument } from '@/api/warehouseOperations'
import { paperKey } from './semiPaper'

export type ReceiptSelection = {
  id: string
  item_code: string
  item_name: string
  part: string
  unit: string
  process_state: string
}

/** Suggestions are for filling a new paper only. Don't change an old receipt. */
export function receiptOptions(documents: WarehouseDocument[], catalog: SemiMasterRecord[]) {
  const products = new Map<string, SemiMasterRecord[]>()
  const stopped = new Set<string>()
  const available = new Set<string>()
  for (const record of catalog) {
    if (record.kind === 'PRODUCT') {
      const code = paperKey(record.code)
      const rows = products.get(code) || []
      rows.push(record)
      products.set(code, rows)
    }
    const keys =
      record.kind === 'PRODUCT'
        ? [record.code]
        : [record.code, record.name, record.ledger_name, ...(record.aliases || [])]
    const target = record.status === 'ACTIVE' ? available : stopped
    for (const key of keys) if (key) target.add(record.kind + '/' + paperKey(key))
  }
  const inactive = (kind: string, value?: string) => {
    const key = kind + '/' + paperKey(value)
    return stopped.has(key) && !available.has(key)
  }
  const choices = new Map<string, ReceiptSelection>()
  for (const r of documents) {
    if (r.reversed || !['SEMI_RELEASE', 'RECEIPT'].includes(r.kind)) continue
    const { item_code, item_name, unit, process_state } = r.data
    if (inactive('PRODUCT', item_code) || inactive('UNIT', unit) || inactive('PROCESS_STATE', process_state)) continue
    const options = products.get(paperKey(item_code))
    const known = options?.length === 1 ? options[0] : options?.find((p) => p.code === item_code)
    // A superseded label must not displace the maintained name on a new form.
    if (
      known &&
      (known.status !== 'ACTIVE' ||
        paperKey(item_name) !== paperKey(known.name) ||
        (r.data.part && known.part && paperKey(r.data.part) !== paperKey(known.part)))
    )
      continue
    const part = r.data.part || known?.part || ''
    const hash = JSON.stringify([item_code, item_name, part, process_state, unit].map(paperKey))
    if (!choices.has(hash)) choices.set(hash, { id: r.id, item_code, item_name, part, process_state, unit })
  }
  return Array.from(choices.values())
}
