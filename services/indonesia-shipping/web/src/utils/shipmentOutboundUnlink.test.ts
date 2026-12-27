import { readFileSync } from 'node:fs'
import { expect, it } from 'vitest'
import * as XLSX from 'xlsx'
import { remainingOutboundQuantity, unlinkShipmentOutbound } from './shipmentOutboundLink'
import { detachedShipmentPackingTotals, linkShipmentOutboundBatches } from './shipmentOutboundBatchLink'
import { consolidateShipmentItems } from './shipmentConsolidation'
import { cartonLayout } from './shipmentOrder'
import { shipmentPurchaseAmount, withShipmentPurchaseBasis } from './shipmentPurchase'
import { buildCustomsWorkbook } from './customsExport'

const material = { id: 66, name_zh: '测试彩盒', product_code: 'UNLINK', material_code: '00017', unit_kg: 'KGM',
  length: 35, width: 20, height: 10, image: 'local-image', shipment_images: ['local-image'],
  shipment_outbound_link_group: 'physical', net_per_pc: .1, supplier: 'A', customs_company: '测试报关公司' }
const rows = [1, 2].map(index => ({ _rowKey: index, id: index, material_id: -index, material_snapshot: { ...material },
  outbound_id: 6 + index, qty: 5, kg: .0001, cartons: 1, carton_group: 'shared', qty_per_carton: '1/10',
  carton_no: '1', pallet: '1/1卡', price: 2, invoice_price: 10, po_no: `PO-${index}`, po_date: '2026-11-30',
  purchase_unit: '个', currency: 'US$', purchase_charge_ratio: .5, purchase_basis_id: index, purchase_charge_limit: 5,
  contract_no: 'CONTRACT', invoice_no: 'INVOICE', supplier: 'A', customs_company: '测试报关公司' }))
const materials = new Map(rows.map(row => [row.material_id, row.material_snapshot]))

it('只解除选中的原始分配，保留物料、数量重量、图片、编码、合同和全部装箱资料', () => {
  const before = structuredClone(rows)
  const next = unlinkShipmentOutbound(rows, 1)
  expect(next).toHaveLength(2); expect(next[1]).toBe(rows[1])
  const cleared = ['outbound_id', 'po_no', 'po_date', 'price', 'invoice_price', 'purchase_charge_ratio', 'purchase_basis_id', 'purchase_charge_limit']
  for (const field of Object.keys(rows[0]) as (keyof typeof rows[0])[])
    if (!cleared.includes(field)) expect(next[0][field]).toEqual(rows[0][field])
  expect(next[0]).toMatchObject({ po_no: '', po_date: '', price: 0 })
  for (const field of ['outbound_id', 'invoice_price', 'purchase_charge_ratio', 'purchase_basis_id', 'purchase_charge_limit'] as const)
    expect(next[0][field]).toBeUndefined()
  expect(shipmentPurchaseAmount(next[0])).toBe(0)
  expect(shipmentPurchaseAmount(withShipmentPurchaseBasis(next)[0])).toBe(0)
  expect(rows).toEqual(before)
})

it('解除同一 OUT 的一笔分配时，其他分配继续占用余额', () => {
  const same = rows.map(row => ({ ...row, outbound_id: 7 }))
  const source = { outbound_id: 7, allocatable_qty: 10 }
  expect(remainingOutboundQuantity(same, 999, source)).toBe(0)
  const detached = unlinkShipmentOutbound(same, 1)
  expect(remainingOutboundQuantity(detached, 999, source)).toBe(5)
  expect(detached[1].outbound_id).toBe(7)
})

it('拆掉多批中的一笔关联后，物理箱数及分段装箱数量仍只算原包装一次', () => {
  const detached = unlinkShipmentOutbound(rows, 1)
  const totals = detachedShipmentPackingTotals(detached, materials)
  expect(totals.get(1)).toEqual({ qty: 10, kg: .0002 })
  expect(totals.get(2)).toEqual({ qty: 10, kg: .0002 })
  expect(cartonLayout(consolidateShipmentItems(detached, materials), materials).reduce((sum, row) => sum + row.count, 0)).toBe(1)
  expect(detachedShipmentPackingTotals(rows, materials).size).toBe(0)
  expect(detachedShipmentPackingTotals([detached[0], { ...detached[1], carton_group: 'other' }], materials).size).toBe(0)
})

it('解除后的明细仍可重新关联同一物料的新批次，采用新价格而非原采购计费基准', () => {
  const detached = unlinkShipmentOutbound(rows, 1)
  const source = { outbound_id: 9, material_id: 66, allocatable_qty: 5, price: 3, po_no: 'NEW-PO', purchase_unit: '个', supplier: 'A' }
  const linked = linkShipmentOutboundBatches(detached, 1, [{ source, qty: 5 }], material, materials, 'new')
  expect(linked[0]).toMatchObject({ outbound_id: 9, po_no: 'NEW-PO', price: 3, qty: 5, kg: .0001, cartons: 1 })
  expect(linked[0].purchase_basis_id).toBeUndefined()
  expect(shipmentPurchaseAmount(linked[0])).toBe(15)
})

it('明细消失或已经取消时拒绝再次解除，不影响其余行', () => {
  expect(() => unlinkShipmentOutbound(rows, 999)).toThrow('关联已变化')
  const next = unlinkShipmentOutbound(rows, 1)
  expect(() => unlinkShipmentOutbound(next, 1)).toThrow('关联已变化')
  expect(rows[0].outbound_id).toBe(7)
})

it('保存回读及报关导出中，取消的 OUT/PO 不再出现，编码数量和零采购金额保留', async () => {
  const [detached] = JSON.parse(JSON.stringify(unlinkShipmentOutbound(rows.map(row => ({ ...row, kg: .5 })), 1))) as ReturnType<typeof unlinkShipmentOutbound<typeof rows[number]>>
  const blob = await buildCustomsWorkbook({
    templateBuffer: Uint8Array.from(readFileSync(new URL('../../public/template-customs-rri.xlsx', import.meta.url))).buffer,
    items: [detached], materials, productHs: new Map(), images: new Map(),
    form: { containerNo: 'UNLINK-EXPORT', customer: 'RRI', rate: 7.2 }, mainOnly: true,
  })
  const workbook = XLSX.read(await blob.arrayBuffer(), { type: 'array' })
  const sheet = workbook.Sheets['UNLINK-EXPORT']
  expect(sheet.AN4?.v || '').toBe('')
  expect(sheet.AP4.v).toBe(0)
  expect(sheet.AX4.v).toBe('00017')
  expect(sheet.L4.v).toBe(5)
  expect(sheet.K4.v).toBe(.5)
}, 60000)
