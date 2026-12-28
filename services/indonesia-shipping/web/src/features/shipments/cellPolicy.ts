import { shipmentOptionalNumber } from '../../utils/shipmentDisplay'
import { shipmentDeclarationPrecision } from '../../utils/shipmentDeclaration'
import { formatShipmentPackingLines } from '../../utils/shipmentWeight'
import { shipmentDateOnly } from '../../utils/shipmentDates'
import { shipmentSheetFields } from '../../utils/shipmentSheet'
import { BL_HEAD_LIST, CURR, UNIT_LIST, type ShipmentContext } from './types'
export const dateCellValue = (v: unknown) => shipmentDateOnly(v as string)
export const declarationCellPrecision = (unit?: string) => shipmentDeclarationPrecision(unit)
export const hsLimit = (field: string) => (field === 'snapshot:hs_cn' ? 10 : 8)
export const numericField = (f: string) =>
  ['qty', 'kg', 'price', 'cartons', 'weighing_qty'].includes(f) ||
  (f.startsWith('material:') && f !== 'material:unit_kg')
export const packText = (v: string) => formatShipmentPackingLines(v)
export function choices(vm: ShipmentContext, k: string) {
  if (k === 'material:unit_kg') return UNIT_LIST.map((value) => ({ value, label: value }))
  if (k === 'currency') return CURR
  if (k === 'customs_company') return vm.customsOptions
  if (k === 'bl_head') return BL_HEAD_LIST.map((value) => ({ value, label: value }))
  return null
}
export function changeCategory(vm: ShipmentContext, row: number, category: string) {
  const r = vm.consolidatedItems[row],
    material = vm.matMap.get(r?.material_id!)
  if (vm.readOnly || !material || r.outbound_id) return
  const snapshot = { ...material, category }
  if (!r.material_snapshot) snapshot.shipment_purchase_priced = true
  vm.setItems((old) =>
    old.map((x) => (x._rowKey === r._rowKey ? { ...x, material_snapshot: snapshot } : x)),
  )
  if (r.material_id! < 0)
    vm.setMatMap((old) => {
      const m = new Map(old)
      m.delete(r.material_id!)
      return m
    })
  vm.setEditorDirty(true)
}
export function writeCell(vm: ShipmentContext, row: number, col: number, value: string | number) {
  const field = shipmentSheetFields[col]
  if (vm.readOnly || !field) return false
  return vm.writeMergedCells([{ row, field, value: String(value) }], false, true)
}

export function numberCellValue(vm: ShipmentContext, row: number, field: string) {
  if (field === 'kg' || field === 'qty') return shipmentOptionalNumber(vm.consolidatedItems[row]?.[field])
  const value = vm.mergedCellValue(row, field)
  return value == null || value === '' ? undefined : Number(String(value).replaceAll(',', ''))
}
