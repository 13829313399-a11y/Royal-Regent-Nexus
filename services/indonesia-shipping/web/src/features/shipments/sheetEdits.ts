import { shipmentDeclarationPrice } from '../../utils/shipmentPurchase'
import { formatShipmentDeclaration } from '../../utils/shipmentDeclaration'
import { shipmentDateOnly, shipmentPurchaseDates } from '../../utils/shipmentDates'
import { formatShipmentPallet, shipmentOptionalNumber } from '../../utils/shipmentDisplay'
import {
  applyMergedShipmentEdits,
  mergedFieldEditable,
  sharedPackingReadOnlyHint,
  supplementSourceReadOnlyHint,
} from '../../utils/shipmentMergedEditor'
import { shipmentSheetFields, type SheetEdit } from '../../utils/shipmentSheet'
import { type ShipmentImportItem } from '../../utils/shipmentImport'
import { applyShipmentImport } from '../../utils/shipmentImportApply'
import { isPaperRope, shipmentGrossPerPc, shipmentKgWeight } from '../../utils/shipmentWeight'
import { type ShipmentItem, type OutByMat, type ShipmentContext } from './types'
import { resolveEditedPurchaseOrders } from './materials'
export function patchItem(ctx: ShipmentContext, i: number, k: keyof ShipmentItem, v: any) {
  const { setEditorDirty, readOnly, consolidatedItems, setItems, writeMergedCells } = ctx

  if (readOnly) return
  if (k === 'material_id') {
    const source = consolidatedItems[i]?.sources[0]
    if (!source || consolidatedItems[i].sources.length !== 1) return
    setItems((current) =>
      current.map((it) =>
        it._rowKey === source._rowKey ? { ...it, material_id: v, carton_group: undefined } : it,
      ),
    )
    setEditorDirty(true)
    return
  }
  return writeMergedCells([{ row: i, field: k, value: String(v ?? '') }], false, true)
}

export function editSheetCells(ctx: ShipmentContext, edits: SheetEdit[]) {
  const { writeMergedCells } = ctx

  return writeMergedCells(edits, true)
}

export function mergedCellValue(ctx: ShipmentContext, row: number, field: string): string | number | undefined {
  const { matMap, consolidatedItems, effectiveWeighingQty } = ctx

  const item = consolidatedItems[row]
  const material = item?.material_id != null ? matMap.get(item.material_id) : undefined
  if (field === 'price') return item ? shipmentDeclarationPrice(item).toFixed(4) : ''
  if (field === 'currency') return item?.currency || '¥'
  if (field === 'material:unit_kg') return material?.unit_kg || 'KGM'
  if (field === 'material:net_per_pc' && item?.packing_source)
    return [...new Set(item.sources.map((source) => matMap.get(source.material_id!)?.net_per_pc ?? ''))].join(
      ' / ',
    )
  if (field === 'kg')
    return shipmentOptionalNumber(item?.kg) == null
      ? undefined
      : formatShipmentDeclaration(item?.kg, material?.unit_kg)
  if (field === 'qty') return shipmentOptionalNumber(item?.qty)
  if (field === 'pallet') return formatShipmentPallet(item?.pallet)
  if (field === 'weighing_qty') return shipmentOptionalNumber(effectiveWeighingQty(item, material))
  if (['material:length', 'material:width', 'material:height', 'material:weight_per_carton'].includes(field))
    return shipmentOptionalNumber(material?.[field.slice(9)])
  if (item?.sources.length > 1 && field === 'po_date') return shipmentPurchaseDates(item.sources).join(' / ')
  if (field === 'po_date' || field === 'contract_date' || field === 'invoice_date')
    return shipmentDateOnly(item?.[field])
  return field.startsWith('material:') || field.startsWith('snapshot:')
    ? material?.[field.slice(9)]
    : (item?.[field as keyof ShipmentItem] as string | number | undefined)
}

export function sheetDisplayValue(ctx: ShipmentContext, row: number, col: number): string | number | undefined {
  const { matMap, consolidatedItems, calc, effectiveWeighingQty, mergedCellValue } = ctx

  const item = consolidatedItems[row]
  if (!item) return ''
  const material = matMap.get(item.material_id!)
  const field = shipmentSheetFields[col]
  if (field) return mergedCellValue(row, field)
  const calculated = calc(item, ctx.consolidatedCartons[row]?.count ?? ctx.num(item.cartons))
  switch (col) {
    case 0:
      return row + 1
    case 1:
      return item.outbound_ids.map((id) => `OUT-${id}`).join(' / ') || '未关联'
    case 3:
      return item.material_snapshot?.id || (item.material_snapshot ? '导入' : item.material_id)
    case 4:
      return material?.name_zh
    case 5:
      return material?.product_code
    case 9:
      return material?.name_en
    case 10:
      return material?.spec
    case 11:
      return material?.category
    case 15:
      return item.purchase_unit || (isPaperRope(material?.name_zh) ? '米' : '个')
    case 16:
      return calculated.grossTotal ? calculated.grossTotal.toFixed(2) : ''
    case 17:
      return calculated.netTotal ? calculated.netTotal.toFixed(2) : ''
    case 18:
      return calculated.cbmEach ? calculated.cbmEach.toFixed(2) : ''
    case 19:
      return calculated.cbmTotal ? calculated.cbmTotal.toFixed(2) : ''
    case 25:
      return item.invoice_price?.toFixed(4)
    case 26:
      return calculated.invoiceAmount ? calculated.invoiceAmount.toFixed(2) : ''
    case 32:
      return calculated.purchaseAmount.toFixed(2)
    case 42:
      return material?.material_code ?? ''
    case 45:
      return shipmentGrossPerPc(material?.weight_per_carton, effectiveWeighingQty(item, material)).toFixed(6)
    default:
      return ''
  }
}

export async function writeMergedCells(
  ctx: ShipmentContext,
  edits: SheetEdit[],
  batch: boolean,
  _synchronous = false,
) {
  const {
    editing,
    setSheetEditing,
    setEditorDirty,
    outRows,
    setOutRows,
    setMatMap,
    setDirtyMatIds,
    sheetWritePending,
    sheetRevision,
    message,
    readOnly,
    api,
    matMap,
    items,
    consolidatedItems,
    customsOptions,
    setItems,
  } = ctx

  if (readOnly) return false
  if (!edits.length || sheetWritePending.current) return false
  sheetWritePending.current = true
  const checksQuantity = edits.some((edit) => edit.field === 'qty')
  const checksPurchase = edits.some((edit) => edit.field === 'po_no')
  if (checksQuantity || checksPurchase) setSheetEditing(true)
  try {
    if (edits.some(edit => edit.field === 'price'))
      throw new Error('采购单价按采购金额÷申报数量自动计算，请在采购来源中核对原单价')
    for (const edit of edits)
      if (
        edit.field === 'customs_company' &&
        edit.value.trim() &&
        !customsOptions.some((option) => option.value === edit.value.trim())
      )
        throw new Error(`第 ${edit.row + 1} 行：报关出口公司不在可选名单中，请先维护供应商资料`)
    const original = { ...sheetRevision.current }
    const checkCurrent = () => {
      if (ctx.readOnly || sheetRevision.current.rawItems !== original.rawItems ||
        sheetRevision.current.matMap !== original.matMap || sheetRevision.current.session !== original.session)
        throw new Error('明细已变化，请重新选择编辑位置')
    }
    const calculate = (balances = outRows) => {
      checkCurrent()
      return applyMergedShipmentEdits(items, matMap, consolidatedItems, edits, balances, {
        preserveTextWhitespace: !batch,
      })
    }
    const calculateQuantity = async () => {
      const { data } = await api.get<OutByMat[]>('/outbound/allocatable', {
        params: editing?.id ? { shipment_id: editing.id } : {},
      })
      const balances = Array.isArray(data) ? data : []
      setOutRows(balances)
      return calculate(balances)
    }
    const apply = (result: ReturnType<typeof applyMergedShipmentEdits<ShipmentItem>>) => {
      const commit = () => {
        setItems(result.items)
        if (result.dirtyMaterials.size || edits.some((edit) => edit.field.startsWith('snapshot:'))) {
          setMatMap(result.materials)
        }
        if (result.dirtyMaterials.size) {
          setDirtyMatIds((current) => new Set([...current, ...result.dirtyMaterials]))
        }
        setEditorDirty(true)
      }
      // Batch actions await the draft, then must read the newly rendered row model.
      commit()
    }

    const result = checksQuantity ? await calculateQuantity() : calculate()
    if (checksPurchase) {
      const currencyEdits = new Set(edits.filter(edit => edit.field === 'currency')
        .flatMap(edit => consolidatedItems[edit.row].sources.map(source => source._rowKey)))
      await resolveEditedPurchaseOrders(ctx, items, result.items, currencyEdits, checkCurrent)
      checkCurrent()
    }
    // Paste and fill update the editor immediately; persistence still requires Save.
    apply(result)
    return true
  } catch (error) {
    message.error((error as Error).message)
    return false
  } finally {
    sheetWritePending.current = false
    if (checksQuantity || checksPurchase) setSheetEditing(false)
  }
}

export function kgForItem(_ctx: ShipmentContext, it: ShipmentItem, m: any): number {
  return shipmentKgWeight(m?.unit_kg, it.qty, m?.net_per_pc, m?.name_zh)
}

export function patchQtyOrPack(ctx: ShipmentContext, i: number, k: 'qty' | 'qty_per_carton', v: any) {
  const { patchItem } = ctx

  return patchItem(i, k, v)
}

export function patchMatDim(ctx: ShipmentContext, materialId: number | undefined, field: string, value: any) {
  const {
    setEditorDirty,
    setMatMap,
    setDirtyMatIds,
    message,
    readOnly,
    matMap,
    consolidatedItems,
    recordSheetUndo,
    setItems,
    writeMergedCells,
    kgForItem,
  } = ctx

  if (readOnly) return
  if (materialId == null) return
  const group = consolidatedItems.find((item) => item.material_id === materialId)
  if (group && !mergedFieldEditable(group, `material:${field}`)) {
    message.error(
      ['unit_kg', 'net_per_pc'].includes(field) ? supplementSourceReadOnlyHint : sharedPackingReadOnlyHint,
    )
    return
  }
  if (field === 'unit_kg') {
    const row = consolidatedItems.findIndex((item) => item.material_id === materialId)
    if (row >= 0)
      return writeMergedCells([{ row, field: 'material:unit_kg', value: String(value || 'KGM') }], false)
    return
  }
  recordSheetUndo()
  setEditorDirty(true)
  const newM = { ...(matMap.get(materialId) || {}), [field]: value }
  setMatMap((prev) => new Map(prev).set(materialId, newM))
  setDirtyMatIds((prev) => new Set(prev).add(materialId))
  if (field === 'net_per_pc')
    setItems(
      (its) => its.map((it) => (it.material_id === materialId ? { ...it, kg: kgForItem(it, newM) } : it)),
      false,
    )
}

export function addItem(ctx: ShipmentContext) {
  const { setEditorDirty, setItems } = ctx

  if (ctx.readOnly || ctx.saving || ctx.sheetEditing) return
  setItems((its) => [...its, { seq: its.length + 1, qty: 0, kg: 0, cartons: 0, currency: 'US$' }])
  setEditorDirty(true)
}

export function delItem(ctx: ShipmentContext, i: number) {
  const { setEditorDirty, consolidatedItems, setItems } = ctx

  const keys = new Set(consolidatedItems[i]?.sources.map((source) => source._rowKey))
  if (ctx.readOnly || ctx.saving || ctx.sheetEditing) return
  setItems((its) => its.filter((it) => !keys.has(it._rowKey)).map((it, idx) => ({ ...it, seq: idx + 1 })))
  setEditorDirty(true)
}

export function fillItemDown(
  ctx: ShipmentContext,
  sourceIndex: number,
  targetIndex: number,
  field: keyof ShipmentItem,
) {
  const { message, editSheetCells, mergedCellValue } = ctx

  if (targetIndex <= sourceIndex) {
    message.warning('请把复制点向下拖动到目标行')
    return
  }
  editSheetCells(
    Array.from({ length: targetIndex - sourceIndex }, (_, offset) => ({
      row: sourceIndex + offset + 1,
      field,
      value: String(mergedCellValue(sourceIndex, field) ?? ''),
    })),
  )
}

export function runImport(ctx: ShipmentContext, imported: ShipmentImportItem[], targets: number[], reviewedTargets?: readonly (number | undefined)[]) {
  const { setEditorDirty, setMatMap, editorLoadState, sheetWritePending, message, matMap, items, setItems } = ctx

  try {
    if (ctx.readOnly || ctx.saving) return false
    if (sheetWritePending.current || editorLoadState.current !== 'ready') {
      message.info('资料正在加载或校验，请完成后再导入')
      return false
    }
    const nextItems = applyShipmentImport(items, matMap, imported, targets, reviewedTargets)
    setItems(nextItems)
    setMatMap((current) => {
      const next = new Map(current)
      targets
        .filter((target) => target >= 0)
        .forEach((target) => {
          const id = items[target].material_id
          if (id != null && id < 0) next.delete(id)
        })
      return next
    })
    setEditorDirty(true)
    return true
  } catch (error) {
    message.error((error as Error).message)
    return false
  }
}
