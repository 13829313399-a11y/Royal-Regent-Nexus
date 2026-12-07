import dayjs from 'dayjs'
import { shallowRef } from 'vue'
import { type PurchaseCustomerProduct } from '../../utils/purchaseCustomer'
import { createReceiptSession, type ReceiptSession } from '../../utils/purchaseReceipt'
import { editable, recordForm } from '../orders/form'
import {
  type PoDetail,
  type PoForm,
  type PoItem,
  type PoSummary,
  type PurchaseItemRow,
  type ReceiptRecord,
  type SchedRow,
} from './PurchaseDomain'
export function PurchaseState() {
  const [rowsRef, setRows] = editable<PoSummary[]>([])
  const [itemRowsRef, setItemRows] = editable<PurchaseItemRow[]>([])
  const [filterRef, setFilter] = editable('')
  const [statusFilterRef, setStatusFilter] = editable<string>('')
  const [dateRangeRef, setDateRange] = editable<[string, string]>([
    dayjs().subtract(1, 'month').format('YYYY-MM-DD'),
    dayjs().format('YYYY-MM-DD'),
  ])
  const [statsOpenRef, setStatsOpen] = editable(false)
  const [loadingRef, setLoading] = editable(false)
  const [editingRef, setEditing] = editable<PoDetail | null>(null)
  const [creatingRef, setCreating] = editable(false)
  const [itemsRef, setItems] = editable<PoItem[]>([])
  const [mergeUndoRef, setMergeUndo] = editable<PoItem[] | null>(null)
  const [mergeOpenRef, setMergeOpen] = editable(false)
  const [mergeSelRef, setMergeSel] = editable<(string | number)[]>([])
  const form = recordForm<PoForm>()
  const [applyDeliveryDateAllRef, setApplyDeliveryDateAll] = editable(false)
  const [drawerFullRef, setDrawerFull] = editable(false)
  const [schedRowsRef, setSchedRows] = editable<SchedRow[]>([])
  const [productCodesRef, setProductCodes] = editable<string[]>([])
  const [purchaseProductsRef, setPurchaseProducts] = editable<PurchaseCustomerProduct[]>([])
  const [schedPickerOpenRef, setSchedPickerOpen] = editable(false)
  const [lineScheduleLinkRef, setLineScheduleLink] = editable<{ index: number; original: PoItem } | null>(null)
  const [lineLinkRowsRef, setLineLinkRows] = editable<SchedRow[]>([])
  const [lineLinkLoadingRef, setLineLinkLoading] = editable(false)
  const [lineLinkSelectionRef, setLineLinkSelection] = editable<number | null>(null)
  const [lineLinkSearchRef, setLineLinkSearch] = editable('')
  const [lineLinkRevisionRef, setLineLinkRevision] = editable('')
  const [materialSelectionRef, setMaterialSelection] = editable<{
    mode: 'append' | 'generate' | 'separate'
    schedules?: SchedRow[]
  } | null>(null)
  const [schedPickerFilterRef, setSchedPickerFilter] = editable('')
  const [schedCustomerRef, setSchedCustomer] = editable<string | undefined>(undefined)
  const [pickerSelKeysRef, setPickerSelKeys] = editable<(string | number)[]>([])
  const [placedSetRef, setPlacedSet] = editable<Set<string>>(new Set())
  const [manualPlacedSetRef, setManualPlacedSet] = editable<Set<string>>(new Set())
  const [hidePlacedRef, setHidePlaced] = editable(false)
  const [receiptItemRef, setReceiptItem] = editable<PurchaseItemRow | null>(null)
  const [receiptRowsRef, setReceiptRows] = editable<ReceiptRecord[]>([])
  const [receiptLoadingRef, setReceiptLoading] = editable(false)
  const receiptForm = recordForm()
  const [editingReceiptRef, setEditingReceipt] = editable<ReceiptRecord | null>(null)
  const [receiptEditSavingRef, setReceiptEditSaving] = editable(false)
  const receiptEditForm = recordForm()
  const receiptSession = createReceiptSession()
  const receiptEditOperation = shallowRef<ReceiptSession | null>(null)
  const [bulkReceiptPoRef, setBulkReceiptPo] = editable<PoSummary | null>(null)
  const supplierReplyPending = shallowRef(new Set<number>())
  const [supplierReplySavingIdsRef, setSupplierReplySavingIds] = editable<Set<number>>(new Set())
  const [bulkReceiptQtyRef, setBulkReceiptQty] = editable<Record<number, number>>({})
  const [bulkReceiptSpareQtyRef, setBulkReceiptSpareQty] = editable<Record<number, number>>({})
  const [bulkReceiptDateRef, setBulkReceiptDate] = editable(dayjs())
  const [bulkReceiptBatchRef, setBulkReceiptBatch] = editable('')
  const [bulkReceiptNotesRef, setBulkReceiptNotes] = editable('')
  const [poSelKeysRef, setPoSelKeys] = editable<(string | number)[]>([])
  const [mergeOrdersOpenRef, setMergeOrdersOpen] = editable(false)
  const [mergeTargetRef, setMergeTarget] = editable<number | undefined>(undefined)
  const [mergingOrdersRef, setMergingOrders] = editable(false)
  const [exportingContractsRef, setExportingContracts] = editable(false)
  return {
    get rows() {
      return rowsRef.value
    },
    get itemRows() {
      return itemRowsRef.value
    },
    get filter() {
      return filterRef.value
    },
    get statusFilter() {
      return statusFilterRef.value
    },
    get dateRange() {
      return dateRangeRef.value
    },
    get statsOpen() {
      return statsOpenRef.value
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
    get items() {
      return itemsRef.value
    },
    get mergeUndo() {
      return mergeUndoRef.value
    },
    get mergeOpen() {
      return mergeOpenRef.value
    },
    get mergeSel() {
      return mergeSelRef.value
    },
    get applyDeliveryDateAll() {
      return applyDeliveryDateAllRef.value
    },
    get drawerFull() {
      return drawerFullRef.value
    },
    get schedRows() {
      return schedRowsRef.value
    },
    get productCodes() {
      return productCodesRef.value
    },
    get purchaseProducts() {
      return purchaseProductsRef.value
    },
    get schedPickerOpen() {
      return schedPickerOpenRef.value
    },
    get lineScheduleLink() {
      return lineScheduleLinkRef.value
    },
    get lineLinkRows() {
      return lineLinkRowsRef.value
    },
    get lineLinkLoading() {
      return lineLinkLoadingRef.value
    },
    get lineLinkSelection() {
      return lineLinkSelectionRef.value
    },
    get lineLinkSearch() {
      return lineLinkSearchRef.value
    },
    get lineLinkRevision() {
      return lineLinkRevisionRef.value
    },
    get materialSelection() {
      return materialSelectionRef.value
    },
    get schedPickerFilter() {
      return schedPickerFilterRef.value
    },
    get schedCustomer() {
      return schedCustomerRef.value
    },
    get pickerSelKeys() {
      return pickerSelKeysRef.value
    },
    get placedSet() {
      return placedSetRef.value
    },
    get manualPlacedSet() {
      return manualPlacedSetRef.value
    },
    get hidePlaced() {
      return hidePlacedRef.value
    },
    get receiptItem() {
      return receiptItemRef.value
    },
    get receiptRows() {
      return receiptRowsRef.value
    },
    get receiptLoading() {
      return receiptLoadingRef.value
    },
    get editingReceipt() {
      return editingReceiptRef.value
    },
    get receiptEditSaving() {
      return receiptEditSavingRef.value
    },
    get bulkReceiptPo() {
      return bulkReceiptPoRef.value
    },
    get supplierReplySavingIds() {
      return supplierReplySavingIdsRef.value
    },
    get bulkReceiptQty() {
      return bulkReceiptQtyRef.value
    },
    get bulkReceiptSpareQty() {
      return bulkReceiptSpareQtyRef.value
    },
    get bulkReceiptDate() {
      return bulkReceiptDateRef.value
    },
    get bulkReceiptBatch() {
      return bulkReceiptBatchRef.value
    },
    get bulkReceiptNotes() {
      return bulkReceiptNotesRef.value
    },
    get poSelKeys() {
      return poSelKeysRef.value
    },
    get mergeOrdersOpen() {
      return mergeOrdersOpenRef.value
    },
    get mergeTarget() {
      return mergeTargetRef.value
    },
    get mergingOrders() {
      return mergingOrdersRef.value
    },
    get exportingContracts() {
      return exportingContractsRef.value
    },
    setRows,
    setItemRows,
    setFilter,
    setStatusFilter,
    setDateRange,
    setStatsOpen,
    setLoading,
    setEditing,
    setCreating,
    setItems,
    setMergeUndo,
    setMergeOpen,
    setMergeSel,
    setApplyDeliveryDateAll,
    setDrawerFull,
    setSchedRows,
    setProductCodes,
    setPurchaseProducts,
    setSchedPickerOpen,
    setLineScheduleLink,
    setLineLinkRows,
    setLineLinkLoading,
    setLineLinkSelection,
    setLineLinkSearch,
    setLineLinkRevision,
    setMaterialSelection,
    setSchedPickerFilter,
    setSchedCustomer,
    setPickerSelKeys,
    setPlacedSet,
    setManualPlacedSet,
    setHidePlaced,
    setReceiptItem,
    setReceiptRows,
    setReceiptLoading,
    setEditingReceipt,
    setReceiptEditSaving,
    setBulkReceiptPo,
    setSupplierReplySavingIds,
    setBulkReceiptQty,
    setBulkReceiptSpareQty,
    setBulkReceiptDate,
    setBulkReceiptBatch,
    setBulkReceiptNotes,
    setPoSelKeys,
    setMergeOrdersOpen,
    setMergeTarget,
    setMergingOrders,
    setExportingContracts,
    form,
    receiptForm,
    receiptEditForm,
    receiptSession,
    receiptEditOperation,
    supplierReplyPending,
  }
}
