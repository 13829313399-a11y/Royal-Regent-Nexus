import { shipmentFixture } from '../../tests/fixtures/shipmentFlows'
import { expect, it } from 'vitest'
import { receiptChargeRatio, shipmentPurchaseAmount } from './shipmentPurchase'
import { isPaperRope, shipmentKgWeight, shipmentWeightQuantity } from './shipmentWeight'

// Exercise the actual page builder for both source-outbound and PO-library paths.

it.each([{ purchase_charge_ratio: 3630 / 3667 }, { received_qty: 3630, spare_qty: 37 }])(
  '走货新增路径带入免费备品计费依据，不更改单价或实物数量 %j',
  (basis) => {
    const state = {
      receiptChargeRatio,
      isPaperRope,
      shipmentKgWeight,
      shipmentWeightQuantity,
      material: { id: 979, name_zh: '阿奇密封盒', unit_kg: 'KGM', net_per_pc: 0.137 },
      opts: { poInfo: { po: { po_no: 'IRRIHS0403' }, it: { price: 0.227, ...basis } } },
    }
    const context = shipmentFixture(state)

    const row = context.makeItem(context.material, 3667, context.opts)
    expect(row).toMatchObject({ qty: 3667, kg: 502.379, price: 0.227 })
    expect(shipmentPurchaseAmount(row)).toBeCloseTo(824.01, 9)
  },
)
