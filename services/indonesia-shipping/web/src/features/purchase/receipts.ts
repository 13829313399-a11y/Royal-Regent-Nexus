import dayjs from 'dayjs'
import { toast } from '../../components/ui/toast'
import { bulkReceiptLines } from '../../utils/purchaseReceipt'
import { type PoSummary, type PurchaseItemRow, type ReceiptRecord } from './PurchaseDomain'
import { PurchaseState } from './PurchaseState'
type State = ReturnType<typeof PurchaseState>
export function createReceipts({
  message,
  itemRows,
  receiptItem,
  setReceiptItem,
  receiptRows,
  setReceiptRows,
  setReceiptLoading,
  receiptForm,
  editingReceipt,
  setEditingReceipt,
  setReceiptEditSaving,
  receiptEditForm,
  receiptSession,
  receiptEditOperation,
  bulkReceiptPo,
  setBulkReceiptPo,
  bulkReceiptQty,
  setBulkReceiptQty,
  bulkReceiptSpareQty,
  setBulkReceiptSpareQty,
  bulkReceiptDate,
  setBulkReceiptDate,
  bulkReceiptBatch,
  setBulkReceiptBatch,
  bulkReceiptNotes,
  setBulkReceiptNotes,
  load,
  itemsByPo,
  api,
}: {
  message: typeof toast
  itemRows: State['itemRows']
  receiptItem: State['receiptItem']
  setReceiptItem: State['setReceiptItem']
  receiptRows: State['receiptRows']
  setReceiptRows: State['setReceiptRows']
  setReceiptLoading: State['setReceiptLoading']
  receiptForm: State['receiptForm']
  editingReceipt: State['editingReceipt']
  setEditingReceipt: State['setEditingReceipt']
  setReceiptEditSaving: State['setReceiptEditSaving']
  receiptEditForm: State['receiptEditForm']
  receiptSession: State['receiptSession']
  receiptEditOperation: State['receiptEditOperation']
  bulkReceiptPo: State['bulkReceiptPo']
  setBulkReceiptPo: State['setBulkReceiptPo']
  bulkReceiptQty: State['bulkReceiptQty']
  setBulkReceiptQty: State['setBulkReceiptQty']
  bulkReceiptSpareQty: State['bulkReceiptSpareQty']
  setBulkReceiptSpareQty: State['setBulkReceiptSpareQty']
  bulkReceiptDate: State['bulkReceiptDate']
  setBulkReceiptDate: State['setBulkReceiptDate']
  bulkReceiptBatch: State['bulkReceiptBatch']
  setBulkReceiptBatch: State['setBulkReceiptBatch']
  bulkReceiptNotes: State['bulkReceiptNotes']
  setBulkReceiptNotes: State['setBulkReceiptNotes']
  load: () => Promise<PurchaseItemRow[]>
  itemsByPo: Map<number, PurchaseItemRow[]>
  api: typeof import('../../api/client').api
}) {
  async function loadReceipts(itemId: number, session = receiptSession.current(itemId)) {
    if (!receiptSession.isCurrent(session)) return
    setReceiptLoading(true)
    try {
      const { data } = await api.get<ReceiptRecord[]>(`/purchase/items/${itemId}/receipts`)
      if (receiptSession.isCurrent(session)) setReceiptRows(Array.isArray(data) ? data : [])
    } finally {
      if (receiptSession.isCurrent(session)) setReceiptLoading(false)
    }
  }
  function closeReceipt() {
    receiptSession.close()
    receiptEditOperation.value = null
    setReceiptEditSaving(false)
    setEditingReceipt(null)
    setReceiptItem(null)
    setReceiptRows([])
    setReceiptLoading(false)
    receiptForm.resetFields()
  }
  async function openReceipt(item: PurchaseItemRow) {
    const session = receiptSession.open(item.id)
    receiptEditOperation.value = null
    setReceiptEditSaving(false)
    setEditingReceipt(null)
    setReceiptRows([])
    setReceiptItem(item)
    receiptForm.resetFields()
    receiptForm.setFieldsValue({
      receipt_date: dayjs(),
      qty: Number(item.shortage_qty ?? 0),
      spare_qty: 0,
      batch_no: '',
      notes: '',
    })
    await loadReceipts(item.id, session)
  }
  async function saveReceipt() {
    if (!receiptItem) return
    const session = receiptSession.current(receiptItem.id)
    if (!session) return
    const values = await receiptForm.validateFields()
    if (!receiptSession.isCurrent(session)) return
    const nextShortage = Math.max(Number(receiptItem.shortage_qty ?? 0) - Number(values.qty ?? 0), 0)
    const nextReceived = Number(receiptItem.received_qty ?? 0) + Number(values.qty ?? 0)
    const nextSpare = Number(receiptItem.spare_qty ?? 0) + Number(values.spare_qty ?? 0)
    await api.post(`/purchase/items/${receiptItem.id}/receipts`, {
      receipt_date: values.receipt_date?.format('YYYY-MM-DD'),
      qty: values.qty,
      spare_qty: values.spare_qty,
      batch_no: values.batch_no,
      notes: values.notes,
    })
    message.success('本批入库已登记，欠数已自动更新')
    await load()
    await loadReceipts(receiptItem.id, session)
    if (!receiptSession.isCurrent(session)) return
    setReceiptItem({
      ...receiptItem,
      received_qty: nextReceived,
      spare_qty: nextSpare,
      shortage_qty: nextShortage,
    })
    receiptForm.setFieldsValue({ qty: nextShortage, spare_qty: 0, batch_no: '', notes: '' })
  }
  function editReceipt(record: ReceiptRecord) {
    if (!receiptItem || !receiptSession.current(receiptItem.id) || record.po_item_id !== receiptItem.id) {
      message.warning('入库记录与当前物料不一致，请重新打开入库明细')
      return
    }
    if (receiptEditOperation.value) return
    setEditingReceipt(record)
    receiptEditForm.setFieldsValue({ qty: Number(record.qty), spare_qty: Number(record.spare_qty ?? 0) })
  }
  async function saveReceiptEdit() {
    if (!editingReceipt || !receiptItem || receiptEditOperation.value) return
    const session = receiptSession.current(receiptItem.id)
    if (!session || editingReceipt.po_item_id !== receiptItem.id) {
      message.warning('入库记录与当前物料不一致，请重新打开入库明细')
      return
    }
    receiptEditOperation.value = session
    setReceiptEditSaving(true)
    try {
      const values = await receiptEditForm.validateFields()
      if (!receiptSession.isCurrent(session)) return
      await api.put(`/purchase/receipts/${editingReceipt.id}`, {
        qty: values.qty,
        spare_qty: values.spare_qty,
        expected_qty: Number(editingReceipt.qty),
        expected_spare_qty: Number(editingReceipt.spare_qty ?? 0),
      })
      if (receiptSession.isCurrent(session)) setEditingReceipt(null)
      message.success('入库数量已修改，修改前后记录已保留')
      const [latest] = await Promise.all([load(), loadReceipts(receiptItem.id, session)])
      if (!receiptSession.isCurrent(session)) return
      const item = latest.find((row) => row.id === receiptItem.id)
      if (item) {
        setReceiptItem(item)
        receiptForm.setFieldsValue({ qty: Number(item.shortage_qty ?? 0), spare_qty: 0 })
      }
    } finally {
      if (receiptEditOperation.value === session) {
        receiptEditOperation.value = null
        setReceiptEditSaving(false)
      }
    }
  }
  async function deleteReceipt(receiptId: number) {
    if (!receiptItem) return
    const session = receiptSession.current(receiptItem.id)
    if (!session) return
    const deletedQty = Number(receiptRows.find((x) => x.id === receiptId)?.qty ?? 0)
    const deletedSpareQty = Number(receiptRows.find((x) => x.id === receiptId)?.spare_qty ?? 0)
    await api.delete(`/purchase/receipts/${receiptId}`)
    message.success('入库记录已删除，欠数已重新计算')
    if (!receiptSession.isCurrent(session)) {
      await load()
      return
    }
    setReceiptItem({
      ...receiptItem,
      received_qty: Math.max(Number(receiptItem.received_qty ?? 0) - deletedQty, 0),
      spare_qty: Math.max(Number(receiptItem.spare_qty ?? 0) - deletedSpareQty, 0),
      shortage_qty: Number(receiptItem.shortage_qty ?? 0) + deletedQty,
    })
    await Promise.all([load(), loadReceipts(receiptItem.id, session)])
  }
  function openBulkReceipt(po: PoSummary) {
    const poItems = itemRows.filter((x) => x.po_id === po.id)
    setBulkReceiptPo(po)
    setBulkReceiptQty(Object.fromEntries(poItems.map((x) => [x.id, 0])))
    setBulkReceiptSpareQty(Object.fromEntries(poItems.map((x) => [x.id, 0])))
    setBulkReceiptDate(dayjs())
    setBulkReceiptBatch('')
    setBulkReceiptNotes('')
  }
  async function saveBulkReceipt() {
    if (!bulkReceiptPo) return
    let items
    try {
      items = bulkReceiptLines(itemsByPo.get(bulkReceiptPo.id) || [], bulkReceiptQty, bulkReceiptSpareQty)
    } catch (error) {
      message.warning((error as Error).message)
      return
    }
    if (!items.length) {
      message.warning('请至少填写一项本批入库数量或备品入数')
      return
    }
    await api.post(`/purchase/${bulkReceiptPo.id}/receipts/bulk`, {
      receipt_date: bulkReceiptDate.format('YYYY-MM-DD'),
      batch_no: bulkReceiptBatch,
      notes: bulkReceiptNotes,
      items,
    })
    message.success(`采购单 ${bulkReceiptPo.po_no || ''} 已统一入库 ${items.length} 项`)
    setBulkReceiptPo(null)
    await load()
  }
  return {
    loadReceipts,
    closeReceipt,
    openReceipt,
    saveReceipt,
    editReceipt,
    saveReceiptEdit,
    deleteReceipt,
    openBulkReceipt,
    saveBulkReceipt,
  }
}
