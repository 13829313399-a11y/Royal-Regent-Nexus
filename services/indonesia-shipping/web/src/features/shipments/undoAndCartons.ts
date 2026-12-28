import { cartonGroupKey, shipmentScope } from '../../utils/shipmentOrder'
import { createCartonGroupId } from '../../utils/cartonGroupId'
import { type ShipmentItem, type ShipmentContext } from './types'
export function recordSheetUndo(ctx: ShipmentContext) {
  const { setUndoCount, formRevision, customerRevision, latestUndoState, undoHistory, form } = ctx

  ctx.redoHistory.current = []
  ctx.setRedoCount(0)
  const history = undoHistory.current
  history.push({
    ...structuredClone(latestUndoState.current),
    formRevision: formRevision.current,
    customerRevision: customerRevision.current,
    customer: form.getFieldValue('customer'),
  })
  if (history.length > 30) history.shift()
  setUndoCount(history.length)
}

export function resetSheetUndo(ctx: ShipmentContext) {
  const { setUndoCount, unacknowledgedSave, writtenMaterials, undoHistory } = ctx

  undoHistory.current = []
  ctx.redoHistory.current = []
  ctx.setRedoCount(0)
  unacknowledgedSave.current = false
  writtenMaterials.current = new Map()
  setUndoCount(0)
}

export function undoSheetEdit(ctx: ShipmentContext) { restoreHistory(ctx, false) }
export function redoSheetEdit(ctx: ShipmentContext) { restoreHistory(ctx, true) }
function restoreHistory(ctx: ShipmentContext, redo: boolean) {
  const {
    setRawItems,
    setCartonSelection,
    saving,
    setEditorDirty,
    setMatMap,
    setDirtyMatIds,
    setUndoCount,
    editorLoadState,
    unacknowledgedSave,
    writtenMaterials,
    sheetWritePending,
    formRevision,
    customerRevision,
    latestUndoState,
    undoHistory,
    form,
    message,
    readOnly,
  } = ctx

  if (readOnly) return
  if (saving || sheetWritePending.current || editorLoadState.current !== 'ready') return
  const history = redo ? ctx.redoHistory.current : undoHistory.current
  const destination = redo ? undoHistory.current : ctx.redoHistory.current
  const previous = history.at(-1)
  if (!previous) return
  const materials = new Map(previous.baseMatMap)
  // A material lookup may have completed after the snapshot was taken.
  const current = latestUndoState.current
  for (const { material_id: id } of previous.rawItems) {
    if (
      id != null &&
      id > 0 &&
      !materials.has(id) &&
      !writtenMaterials.current.has(id) &&
      !current.dirtyMatIds.has(id) &&
      current.baseMatMap.has(id)
    )
      materials.set(id, current.baseMatMap.get(id))
  }
  // A partial save may already have written these master dimensions. A local
  // undo must keep their restored values pending for the next explicit Save.
  for (const id of writtenMaterials.current.keys()) {
    if (!materials.has(id)) {
      message.info('部分物料已保存，当前步骤缺少原始物料资料，无法完整撤回。请先重试保存，或保留草稿后重新打开。')
      return
    }
  }
  destination.push({ ...structuredClone(current), formRevision: formRevision.current,
    customerRevision: customerRevision.current, customer: form.getFieldValue('customer') })
  if (destination.length > 30) destination.shift()
  history.pop()
  ctx.setRedoCount(ctx.redoHistory.current.length)
  setUndoCount(undoHistory.current.length)
  setRawItems(previous.rawItems)
  setMatMap(materials)
  setDirtyMatIds(new Set([...previous.dirtyMatIds, ...writtenMaterials.current.keys()]))
  if (
    customerRevision.current === previous.customerRevision &&
    form.getFieldValue('customer') !== previous.customer
  )
    form.setFieldsValue({ customer: previous.customer })
  setEditorDirty(
    previous.editorDirty || formRevision.current !== previous.formRevision || unacknowledgedSave.current,
  )
  setCartonSelection([])
  if (unacknowledgedSave.current) message.info('本次保存尚未完整确认，撤回后需再次保存。')
}

export function setItems(
  ctx: ShipmentContext,
  update: ShipmentItem[] | ((current: ShipmentItem[]) => ShipmentItem[]),
  trackUndo = true,
) {
  const { setRawItems, nextRowKey, orderedItems, recordSheetUndo } = ctx

  if (trackUndo) recordSheetUndo()
  setRawItems((current) => {
    const next = typeof update === 'function' ? update(orderedItems(current)) : update
    return next.map((it) => {
      const rowKey = it._rowKey ?? ++nextRowKey.current
      return { ...it, _rowKey: rowKey, material_id: it.material_snapshot ? -rowKey : it.material_id }
    })
  })
}

export function requestMergeCartons(ctx: ShipmentContext) {
  const { setMergeOpen, setSharedCartons, message, matMap, items, selectedSourceKeys } = ctx

  const keys = selectedSourceKeys()
  const selected = items.filter((it) => keys.has(it._rowKey!))
  if (selected.length < 2) {
    message.warning('请勾选至少两条明细')
    return
  }
  if (new Set(selected.map((it) => shipmentScope(it, matMap))).size !== 1) {
    message.warning('仅能合并同一报关公司、同一供应商的明细')
    return
  }
  if (selected.some((it) => it.carton_group)) {
    message.warning('请先取消已有箱数组合，再重新选择')
    return
  }
  setSharedCartons(selected[0].cartons || 1)
  setMergeOpen(true)
}

export function mergeCartons(ctx: ShipmentContext) {
  const { setCartonSelection, setMergeOpen, sharedCartons, setEditorDirty, setItems, selectedSourceKeys } = ctx

  if (!sharedCartons || !Number.isInteger(sharedCartons) || sharedCartons < 1) return
  const group = createCartonGroupId()
  const keys = selectedSourceKeys()
  setItems((current) =>
    current.map((it) => (keys.has(it._rowKey!) ? { ...it, carton_group: group, cartons: sharedCartons } : it)),
  )
  setEditorDirty(true)
  setMergeOpen(false)
  setCartonSelection([])
}

export function unmergeCartons(ctx: ShipmentContext) {
  const { setCartonSelection, setEditorDirty, message, matMap, items, setItems, selectedSourceKeys } = ctx

  const keys = selectedSourceKeys()
  const groups = new Set(
    items
      .filter((it) => keys.has(it._rowKey!))
      .map((it) => cartonGroupKey(it, matMap))
      .filter(Boolean),
  )
  if (!groups.size) {
    message.warning('请勾选已合并的明细')
    return
  }
  ctx.prompt.confirm({
    title: '取消箱数合并？',
    content: '拆开后每行保留当前箱数，并分别计入合计；请核对各行实际箱数。',
    onOk: () => {
      setItems((current) =>
        current.map((it) => (groups.has(cartonGroupKey(it, matMap)) ? { ...it, carton_group: undefined } : it)),
      )
      setEditorDirty(true)
      setCartonSelection([])
    },
  })
}

export function selectedSourceKeys(ctx: ShipmentContext) {
  const { cartonSelection, consolidatedItems } = ctx

  return new Set(
    consolidatedItems
      .filter((row) => cartonSelection.includes(row._rowKey!))
      .flatMap((row) => row.sources.map((source) => source._rowKey!)),
  )
}
