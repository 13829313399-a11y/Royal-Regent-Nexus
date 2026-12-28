import type { ShipmentContext } from './types'
import { shipmentWeightQuantity, shipmentGrossPerPc, shipmentNetTotalKg, shipmentCbmPerCarton, shipmentCbmTotal } from '../../utils/shipmentWeight'
import { shipmentPurchaseTotal } from '../../utils/shipmentPurchase'
export function shipmentTotals(ctx: ShipmentContext) {
  const { matMap, items, consolidatedItems, cartonRows, effectiveWeighingQty } = ctx
  return (() => {
    let cbm = 0,
      gross = 0,
      net = 0
    // A newly split outbound link keeps the original physical cartons on every
    // source row. Count that packing once, while legacy rows retain their basis.
    const repeatedPacking = new Set(
      consolidatedItems
        .filter((group) => !!group.material_snapshot?.shipment_outbound_link_group)
        .flatMap((group) => group.sources.slice(1).map((source) => source._rowKey)),
    )
    for (const [index, it] of items.entries()) {
      const m = it.material_id != null ? matMap.get(it.material_id) : null
      if (!repeatedPacking.has(it._rowKey))
        cbm += shipmentCbmTotal(shipmentCbmPerCarton(m?.length, m?.width, m?.height), cartonRows[index]?.count ?? it.cartons)
      const weightQty = shipmentWeightQuantity(m?.name_zh, it.qty)
      gross += shipmentGrossPerPc(m?.weight_per_carton, effectiveWeighingQty(it, m)) * weightQty
      net += shipmentNetTotalKg(it, m)
    }
    return {
      rows: items.length,
      qty: items.reduce((s, it) => s + (it.qty ?? 0), 0),
      kg: items.reduce((s, it) => s + (it.kg ?? 0), 0),
      cartons: cartonRows.reduce((s, row) => s + row.count, 0),
      amount: shipmentPurchaseTotal(consolidatedItems),
      cbm,
      gross,
      net,
    }
  })()
}
