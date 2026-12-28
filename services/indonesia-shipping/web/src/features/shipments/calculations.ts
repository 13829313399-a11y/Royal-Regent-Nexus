import { shipmentPurchaseLineAmount } from '../../utils/shipmentPurchase'
import {
  shipmentCbmPerCarton, shipmentCbmTotal, shipmentNetTotalKg,
  shipmentGrossPerPc,
  shipmentPackingAverageQty,
  shipmentWeightQuantity,
} from '../../utils/shipmentWeight'
import { type ShipmentItem, type ShipmentContext } from './types'
export function calc(
  ctx: ShipmentContext,
  it: ShipmentItem & { sources?: ShipmentItem[] },
  physicalCartons = ctx.num(it.cartons),
): {
  m: any
  grossTotal: number
  netTotal: number
  cbmEach: number
  cbmTotal: number
  invoiceAmount: number
  purchaseAmount: number
} {
  const { matMap, num, effectiveWeighingQty } = ctx

  const m = it.material_id != null ? matMap.get(it.material_id) : null
  const weightQty = shipmentWeightQuantity(m?.name_zh, it.qty)
  const sourceTotals = it.sources?.map((source) => calc(ctx, source))
  const grossTotal = sourceTotals
    ? sourceTotals.reduce((total, source) => total + source.grossTotal, 0)
    : shipmentGrossPerPc(m?.weight_per_carton, effectiveWeighingQty(it, m)) * weightQty
  const netTotal = sourceTotals
    ? sourceTotals.reduce((total, source) => total + source.netTotal, 0)
    : shipmentNetTotalKg(it, m)
  const cbmEach = shipmentCbmPerCarton(m?.length, m?.width, m?.height)
  const cbmTotal = shipmentCbmTotal(cbmEach, physicalCartons)
  const invoiceAmount = num(it.invoice_price) * num(it.kg)
  const purchaseAmount = shipmentPurchaseLineAmount(it)
  return { m, grossTotal, netTotal, cbmEach, cbmTotal, invoiceAmount, purchaseAmount }
}

export function effectiveWeighingQty(_ctx: ShipmentContext, it: ShipmentItem, material: any): number {
  if (it.weighing_qty != null) return Number(it.weighing_qty) || 0
  return shipmentWeightQuantity(material?.name_zh, shipmentPackingAverageQty(it.qty_per_carton))
}

export function partitionOf(_ctx: ShipmentContext, poNo?: string): '' | 'RRI' | 'RRM' {
  const s = (poNo || '').toUpperCase().trim()
  if (s.startsWith('IRRI')) return 'RRI'
  if (s.startsWith('IRRM')) return 'RRM'
  return ''
}

export function applyPartition(ctx: ShipmentContext, merged: ShipmentItem[]) {
  const { form, partitionOf } = ctx
  if (String(form.getFieldsValue().customer || '').trim()) return
  const parts = new Set(merged.map(it => partitionOf(it.po_no)).filter(Boolean))
  if (parts.size === 1) form.setFieldsValue({ customer: [...parts][0] })
}
