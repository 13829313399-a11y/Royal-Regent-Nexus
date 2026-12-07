import { type StockRow } from './OutboundDomain'
import { OutboundState } from './OutboundState'
type State = ReturnType<typeof OutboundState>
export function createStock({
  rows,
  editing,
  creating,
  stockRows,
}: {
  rows: State['rows']
  editing: State['editing']
  creating: State['creating']
  stockRows: State['stockRows']
}) {
  const selectedStock = (() => {
    if (!editing?.po_item_id) return undefined
    const original = creating ? undefined : rows.find((row) => row.id === editing.id)
    const originalQty = original?.po_item_id === editing.po_item_id ? Number(original.qty ?? 0) : 0
    const available = stockRows.find((x) => x.po_item_id === editing.po_item_id)
    if (available) {
      return !creating
        ? {
            ...available,
            total_out: Math.max(Number(available.total_out ?? 0) - originalQty, 0),
            available_qty: Number(available.available_qty ?? 0) + originalQty,
          }
        : available
    }
    if (original && original.po_item_id === editing.po_item_id) {
      return {
        po_item_id: editing.po_item_id,
        po_id: 0,
        po_no: editing.po_no,
        supplier: editing.supplier,
        material_id: editing.material_id,
        product_code: editing.product_code,
        material_name: editing.material_name,
        spec: editing.spec,
        received_qty: original.received_qty,
        total_out: Math.max(Number(original.total_out ?? 0) - originalQty, 0),
        available_qty: Number(original.available_qty ?? 0) + originalQty,
      } satisfies StockRow
    }
    return undefined
  })()
  return { selectedStock }
}
