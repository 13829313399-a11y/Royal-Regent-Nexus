import { api } from '../../api/client'
import type { PoSummary, PurchaseItemRow } from './PurchaseDomain'
export function createPurchaseList({
  api: gateway,
  setRows,
  setItemRows,
  setLoading,
}: {
  api: typeof api
  setRows: (v: PoSummary[]) => void
  setItemRows: (v: PurchaseItemRow[]) => void
  setLoading: (v: boolean) => void
}) {
  async function load() {
    setLoading(true)
    try {
      const [{ data }, { data: detailRows }] = await Promise.all([
        gateway.get<PoSummary[]>('/purchase'),
        gateway.get<PurchaseItemRow[]>('/purchase/items'),
      ])
      setRows(Array.isArray(data) ? data : [])
      setItemRows(Array.isArray(detailRows) ? detailRows : [])
      return Array.isArray(detailRows) ? detailRows : []
    } finally {
      setLoading(false)
    }
  }
  return load
}
