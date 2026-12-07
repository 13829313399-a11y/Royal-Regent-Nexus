import { toast } from '../../components/ui/toast'
import { type PurchaseItemRow } from './PurchaseDomain'
import { PurchaseState } from './PurchaseState'
type State = ReturnType<typeof PurchaseState>
export function createSupplierReply({
  message,
  supplierReplyPending,
  setSupplierReplySavingIds,
  load,
  api,
}: {
  message: typeof toast
  supplierReplyPending: State['supplierReplyPending']
  setSupplierReplySavingIds: State['setSupplierReplySavingIds']
  load: () => Promise<any>
  api: typeof import('../../api/client').api
}) {
  async function setSupplierReply(row: PurchaseItemRow, reply: string | null) {
    if (supplierReplyPending.value.has(row.id) || reply === (row.supplier_reply_date || null)) return
    supplierReplyPending.value.add(row.id)
    setSupplierReplySavingIds(new Set(supplierReplyPending.value))
    try {
      await api.put(`/purchase/items/${row.id}/supplier-reply`, {
        po_id: row.po_id,
        material_id: row.material_id,
        tomy_po: row.tomy_po,
        supplier: row.supplier,
        expected_date: row.supplier_reply_date || null,
        reply_date: reply,
      })
      message.success(reply ? '已保存供应商复期' : '已清除供应商复期')
    } finally {
      try {
        await load()
      } finally {
        supplierReplyPending.value.delete(row.id)
        setSupplierReplySavingIds(new Set(supplierReplyPending.value))
      }
    }
  }
  return { setSupplierReply }
}
