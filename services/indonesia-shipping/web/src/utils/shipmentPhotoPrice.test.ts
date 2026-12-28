import { expect, it } from 'vitest'
import { replaceShipmentRowImages } from './shipmentImages'
import { rebaseShipmentDeclaration } from './shipmentDeclaration'
import { shipmentPurchaseAmount, withShipmentPurchaseBasis } from './shipmentPurchase'
import { applyShipmentImport } from './shipmentImportApply'

const native = { _rowKey: 1, material_id: 8, price: 2, qty: 100, kg: 10, po_no: 'TEST',
  purchase_basis_id: 4, purchase_charge_limit: 80 }
const material = { id: 8, name_zh: '纸箱', product_code: 'A-1', unit_kg: 'KGM' }
const materials = new Map([[8, material]])
const amount = (row: typeof native) => shipmentPurchaseAmount(withShipmentPurchaseBasis([row])[0])

it('native photos and category snapshots retain the PO price and paid limit across reload and unit change', () => {
  const [updated] = replaceShipmentRowImages([native], materials, new Set([1]), ['photo'])
  const reopened = JSON.parse(JSON.stringify(updated))
  expect(amount(native)).toBe(160)
  expect(amount(reopened)).toBe(160)
  expect(rebaseShipmentDeclaration(reopened, 100).price).toBe(2)
  expect(amount({ ...native, material_snapshot: { ...material, import_source: {} } } as any)).toBe(20)
})

it('a photo-only import does not turn a per-piece PO price into a per-kg declaration price', () => {
  const [updated] = applyShipmentImport([native], materials, [
    { material_snapshot: { ...material, image: 'updated' }, _fileMaterialFields: ['image'], _fileFields: [] },
  ], [0], [0])
  expect(updated.material_snapshot?.image).toBe('updated')
  expect(amount(updated as typeof native)).toBe(160)
})
