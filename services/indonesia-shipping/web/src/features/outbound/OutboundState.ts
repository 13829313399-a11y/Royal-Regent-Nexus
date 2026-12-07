import dayjs from 'dayjs'
import { editable } from '../orders/form'
import { type AuditRow, type LedgerRow, type OutboundRow, type StockRow, type SummaryRow } from './OutboundDomain'
export function OutboundState() {
  const [rowsRef, setRows] = editable<OutboundRow[]>([])
  const [summaryRef, setSummary] = editable<SummaryRow[]>([])
  const [filterRef, setFilter] = editable('')
  const [poFilterRef, setPoFilter] = editable('')
  const [loadingRef, setLoading] = editable(false)
  const [editingRef, setEditing] = editable<OutboundRow | null>(null)
  const [creatingRef, setCreating] = editable(false)
  const [stockRowsRef, setStockRows] = editable<StockRow[]>([])
  const [ledgerRowsRef, setLedgerRows] = editable<LedgerRow[]>([])
  const [auditRowsRef, setAuditRows] = editable<AuditRow[]>([])
  const [bulkPoRef, setBulkPo] = editable<{
    po_id: number
    po_no?: string
    supplier?: string
    items: StockRow[]
  } | null>(null)
  const [bulkQtyRef, setBulkQty] = editable<Record<number, number>>({})
  const [bulkOutDateRef, setBulkOutDate] = editable(dayjs())
  const [bulkNotesRef, setBulkNotes] = editable('')
  return {
    get rows() {
      return rowsRef.value
    },
    get summary() {
      return summaryRef.value
    },
    get filter() {
      return filterRef.value
    },
    get poFilter() {
      return poFilterRef.value
    },
    get loading() {
      return loadingRef.value
    },
    get editing() {
      return editingRef.value
    },
    get creating() {
      return creatingRef.value
    },
    get stockRows() {
      return stockRowsRef.value
    },
    get ledgerRows() {
      return ledgerRowsRef.value
    },
    get auditRows() {
      return auditRowsRef.value
    },
    get bulkPo() {
      return bulkPoRef.value
    },
    get bulkQty() {
      return bulkQtyRef.value
    },
    get bulkOutDate() {
      return bulkOutDateRef.value
    },
    get bulkNotes() {
      return bulkNotesRef.value
    },
    setRows,
    setSummary,
    setFilter,
    setPoFilter,
    setLoading,
    setEditing,
    setCreating,
    setStockRows,
    setLedgerRows,
    setAuditRows,
    setBulkPo,
    setBulkQty,
    setBulkOutDate,
    setBulkNotes,
  }
}
