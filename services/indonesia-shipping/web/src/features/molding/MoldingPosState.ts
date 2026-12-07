import { shallowRef } from 'vue'
import { currentProductionFactory } from '../../deployment'
import { editable, recordForm } from '../orders/form'
import { type Mpo, type MpoItem, type SchedRow } from './MoldingPosDomain'
export function MoldingPosState() {
  const [rowsRef, setRows] = editable<Mpo[]>([])
  const [filterRef, setFilter] = editable('')
  const [customerFilterRef, setCustomerFilter] = editable('')
  const [statusFilterRef, setStatusFilter] = editable('')
  const [loadingRef, setLoading] = editable(true)
  const [listReadyRef, setListReady] = editable(false)
  const loadRequest = shallowRef(0)
  const [dirtyRef, setDirty] = editable(false)
  const [editingIdxRef, setEditingIdx] = editable<number | null>(null)
  const editingForm = recordForm<Mpo>()
  const [itemsRef, setItems] = editable<MpoItem[]>([])
  const [customersRef, setCustomers] = editable<string[]>([])
  const [drawerFullRef, setDrawerFull] = editable(false)
  const [schedRowsRef, setSchedRows] = editable<SchedRow[]>([])
  const [pickerOpenRef, setPickerOpen] = editable(false)
  const [pickerFilterRef, setPickerFilter] = editable('')
  const [pickerSelRef, setPickerSel] = editable<(string | number)[]>([])
  const [fallbackFactoryRef, setFallbackFactory] = editable(currentProductionFactory())
  const [hidePlacedRef, setHidePlaced] = editable(true)
  const blobVersion = shallowRef<string>('')
  return {
    get rows() {
      return rowsRef.value
    },
    get filter() {
      return filterRef.value
    },
    get customerFilter() {
      return customerFilterRef.value
    },
    get statusFilter() {
      return statusFilterRef.value
    },
    get loading() {
      return loadingRef.value
    },
    get listReady() {
      return listReadyRef.value
    },
    get dirty() {
      return dirtyRef.value
    },
    get editingIdx() {
      return editingIdxRef.value
    },
    get items() {
      return itemsRef.value
    },
    get customers() {
      return customersRef.value
    },
    get drawerFull() {
      return drawerFullRef.value
    },
    get schedRows() {
      return schedRowsRef.value
    },
    get pickerOpen() {
      return pickerOpenRef.value
    },
    get pickerFilter() {
      return pickerFilterRef.value
    },
    get pickerSel() {
      return pickerSelRef.value
    },
    get fallbackFactory() {
      return fallbackFactoryRef.value
    },
    get hidePlaced() {
      return hidePlacedRef.value
    },
    setRows,
    setFilter,
    setCustomerFilter,
    setStatusFilter,
    setLoading,
    setListReady,
    setDirty,
    setEditingIdx,
    setItems,
    setCustomers,
    setDrawerFull,
    setSchedRows,
    setPickerOpen,
    setPickerFilter,
    setPickerSel,
    setFallbackFactory,
    setHidePlaced,
    loadRequest,
    editingForm,
    blobVersion,
  }
}
