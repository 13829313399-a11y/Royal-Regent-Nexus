import { editable, recordForm } from '../orders/form'
import type { Material } from '../../api/client'
import type { ShipmentItem, ShipmentForm, ShipmentDetail, ShipmentSummary, OutByMat } from './types'
export function shipmentState() {
  const [rows, setRows] = editable<ShipmentSummary[]>([])
  const [filter, setFilter] = editable('')
  const [statusFilter, setStatusFilter] = editable('')
  const [customerFilter, setCustomerFilter] = editable('')
  const [loading, setLoading] = editable(false)
  const [editing, setEditing] = editable<ShipmentDetail | null>(null)
  const [creating, setCreating] = editable(false)
  const [editorLoad, setEditorLoad] = editable<'ready' | 'loading' | 'error'>('ready')
  const [rawItems, setRawItems] = editable<ShipmentItem[]>([])
  const [cartonSelection, setCartonSelection] = editable<(string | number)[]>([])
  const [mergeOpen, setMergeOpen] = editable(false)
  const [sharedCartons, setSharedCartons] = editable<number | null>(1)
  const [drawerFull, setDrawerFull] = editable(false)
  const [saving, setSaving] = editable(false)
  const [sheetEditing, setSheetEditing] = editable(false)
  const [editorDirty, setEditorDirty] = editable(false)
  const [customers, setCustomers] = editable<string[]>([])
  const [customsNames, setCustomsNames] = editable<string[]>([])
  const [selKeys, setSelKeys] = editable<(string | number)[]>([])
  const [schedRows, setSchedRows] = editable<any[]>([])
  const [schedPickerOpen, setSchedPickerOpen] = editable(false)
  const [schedPickerFilter, setSchedPickerFilter] = editable('')
  const [schedPickerSel, setSchedPickerSel] = editable<(string | number)[]>([])
  const [outRows, setOutRows] = editable<OutByMat[]>([])
  const [outOpen, setOutOpen] = editable(false)
  const [outFilter, setOutFilter] = editable('')
  const [outSel, setOutSel] = editable<(string | number)[]>([])
  const [outLoading, setOutLoading] = editable(false)
  const [outPulling, setOutPulling] = editable(false)
  const [linkRowKey, setLinkRowKey] = editable<number | null>(null)
  const [linkRows, setLinkRows] = editable<OutByMat[]>([])
  const [linkFilter, setLinkFilter] = editable('')
  const [linkSelected, setLinkSelected] = editable<number[]>([])
  const [linkQuantities, setLinkQuantities] = editable<Record<number, number | null>>({})
  const [linkConfirmed, setLinkConfirmed] = editable(false)
  const [linkBusy, setLinkBusy] = editable(false)
  const [manOpen, setManOpen] = editable(false)
  const [toolOpen, setToolOpen] = editable(false)
  const [toolLoading, setToolLoading] = editable(false)
  const [toolRows, setToolRows] = editable<Material[]>([])
  const [toolQuery, setToolQuery] = editable('')
  const [toolSel, setToolSel] = editable<(string | number)[]>([])
  const [manCode, setManCode] = editable('')
  const [manMats, setManMats] = editable<any[]>([])
  const [manSel, setManSel] = editable<(string | number)[]>([])
  const [productCodes, setProductCodes] = editable<string[]>([])
  const [valOpen, setValOpen] = editable(false)
  const [valReport, setValReport] = editable<{ hard: string[]; warn: string[] }>({ hard: [], warn: [] })
  const [baseMatMap, setMatMap] = editable<Map<number, any>>(new Map())
  const [dirtyMatIds, setDirtyMatIds] = editable<Set<number>>(new Set())
  const [editorLoadError, setEditorLoadError] = editable('')
  const [redoCount, setRedoCount] = editable(0)
  const [undoCount, setUndoCount] = editable(0)
  const [exporting, setExporting] = editable(false)
  const [listError, setListError] = editable('')
  const form = recordForm<ShipmentForm>()
  function cursor<T>(current: T) {
    return { current }
  }
  const editorLoadState = cursor<'ready' | 'loading' | 'error'>('ready')
  const nextRowKey = cursor(0)
  const savePending = cursor<number | null>(null)
  const unacknowledgedSave = cursor(false)
  const writtenMaterials = cursor(new Map<number, Material>())
  const editorSession = cursor(0)
  const outRequest = cursor(0)
  const outPullPending = cursor<number | null>(null)
  const linkRequest = cursor(0)
  const sheetWritePending = cursor(false)
  const formRevision = cursor(0)
  const customerRevision = cursor(0)
  const undo = () => ({
    rawItems: rawItems.value,
    baseMatMap: baseMatMap.value,
    dirtyMatIds: dirtyMatIds.value,
    editorDirty: editorDirty.value,
  })
  const latestUndoState = cursor(undo()),
    undoHistory = cursor<
      Array<ReturnType<typeof undo> & { formRevision: number; customerRevision: number; customer?: string }>
    >([])
  const redoHistory = cursor<typeof undoHistory.current>([])
  const sheetRevision = cursor({ rawItems: rawItems.value, matMap: new Map<number, any>(), session: 0 })
  return {
    form,
    listRequest: cursor(0),
    get listError() {
      return listError.value
    },
    setListError,
    latestUndoState,
    undoHistory, redoHistory,
    get editorLoadError() { return editorLoadError.value },
    setEditorLoadError,
    get redoCount() { return redoCount.value },
    setRedoCount,
    sheetRevision,
    get rows() {
      return rows.value
    },
    setRows,
    get filter() {
      return filter.value
    },
    setFilter,
    get statusFilter() {
      return statusFilter.value
    },
    setStatusFilter,
    get customerFilter() {
      return customerFilter.value
    },
    setCustomerFilter,
    get loading() {
      return loading.value
    },
    setLoading,
    get editing() {
      return editing.value
    },
    setEditing,
    get creating() {
      return creating.value
    },
    setCreating,
    get editorLoad() {
      return editorLoad.value
    },
    setEditorLoad,
    get rawItems() {
      return rawItems.value
    },
    setRawItems,
    get cartonSelection() {
      return cartonSelection.value
    },
    setCartonSelection,
    get mergeOpen() {
      return mergeOpen.value
    },
    setMergeOpen,
    get sharedCartons() {
      return sharedCartons.value
    },
    setSharedCartons,
    get drawerFull() {
      return drawerFull.value
    },
    setDrawerFull,
    get saving() {
      return saving.value
    },
    setSaving,
    get sheetEditing() {
      return sheetEditing.value
    },
    setSheetEditing,
    get editorDirty() {
      return editorDirty.value
    },
    setEditorDirty,
    get customers() {
      return customers.value
    },
    setCustomers,
    get customsNames() {
      return customsNames.value
    },
    setCustomsNames,
    get selKeys() {
      return selKeys.value
    },
    setSelKeys,
    get schedRows() {
      return schedRows.value
    },
    setSchedRows,
    get schedPickerOpen() {
      return schedPickerOpen.value
    },
    setSchedPickerOpen,
    get schedPickerFilter() {
      return schedPickerFilter.value
    },
    setSchedPickerFilter,
    get schedPickerSel() {
      return schedPickerSel.value
    },
    setSchedPickerSel,
    get outRows() {
      return outRows.value
    },
    setOutRows,
    get outOpen() {
      return outOpen.value
    },
    setOutOpen,
    get outFilter() {
      return outFilter.value
    },
    setOutFilter,
    get outSel() {
      return outSel.value
    },
    setOutSel,
    get outLoading() {
      return outLoading.value
    },
    setOutLoading,
    get outPulling() {
      return outPulling.value
    },
    setOutPulling,
    get linkRowKey() {
      return linkRowKey.value
    },
    setLinkRowKey,
    get linkRows() {
      return linkRows.value
    },
    setLinkRows,
    get linkFilter() {
      return linkFilter.value
    },
    setLinkFilter,
    get linkSelected() {
      return linkSelected.value
    },
    setLinkSelected,
    get linkQuantities() {
      return linkQuantities.value
    },
    setLinkQuantities,
    get linkConfirmed() {
      return linkConfirmed.value
    },
    setLinkConfirmed,
    get linkBusy() {
      return linkBusy.value
    },
    setLinkBusy,
    get manOpen() {
      return manOpen.value
    },
    setManOpen,
    get toolOpen() {
      return toolOpen.value
    },
    setToolOpen,
    get toolLoading() {
      return toolLoading.value
    },
    setToolLoading,
    get toolRows() {
      return toolRows.value
    },
    setToolRows,
    get toolQuery() {
      return toolQuery.value
    },
    setToolQuery,
    get toolSel() {
      return toolSel.value
    },
    setToolSel,
    get manCode() {
      return manCode.value
    },
    setManCode,
    get manMats() {
      return manMats.value
    },
    setManMats,
    get manSel() {
      return manSel.value
    },
    setManSel,
    get productCodes() {
      return productCodes.value
    },
    setProductCodes,
    get valOpen() {
      return valOpen.value
    },
    setValOpen,
    get valReport() {
      return valReport.value
    },
    setValReport,
    get baseMatMap() {
      return baseMatMap.value
    },
    setMatMap,
    get dirtyMatIds() {
      return dirtyMatIds.value
    },
    setDirtyMatIds,
    get undoCount() {
      return undoCount.value
    },
    setUndoCount,
    get exporting() {
      return exporting.value
    },
    setExporting,
    editorLoadState,
    nextRowKey,
    savePending,
    unacknowledgedSave,
    writtenMaterials,
    editorSession,
    outRequest,
    outPullPending,
    linkRequest,
    sheetWritePending,
    formRevision,
    customerRevision,
  }
}
