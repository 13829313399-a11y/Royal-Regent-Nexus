import { openOutboundLink, requestCancelOutboundLink } from '../features/shipments/allocation'
import { expect, it, vi } from 'vitest'
import { replaceShipmentOutboundBatches } from './shipmentOutboundBatchLink'
import { consolidateShipmentItems } from './shipmentConsolidation'
import { cartonLayout } from './shipmentOrder'
import { shipmentPurchaseAmount } from './shipmentPurchase'
import type { Material } from '../api/client'

const master: Material = { id: 66, product_code: 'REPLACE-TEST', name_zh: '测试彩盒', spec: 'A4',
  material_code: '00017', unit_kg: 'KGM', net_per_pc: .1, supplier: '供应商A', customs_company: '报关A' }
const snapshot = { ...master, length: 35, width: 20, height: 10, weight_per_carton: 5,
  hs_cn: '0012345678', image: 'local-photo', shipment_outbound_link_group: 'old-physical' }
const row = { _rowKey: 1, id: 11, material_id: -1, material_snapshot: snapshot,
  outbound_id: 7, qty: 10, kg: 1.0001, cartons: 2, qty_per_carton: '1/4 2/6', carton_no: '1-2',
  carton_group: 'shared', pallet: '1/1卡', weighing_qty: 5,
  supplier: '供应商A', customs_company: '报关A', contract_no: 'CONTRACT-A', invoice_no: 'INVOICE-A',
  po_no: 'OLD-PO', price: 99, currency: 'US$', purchase_unit: '个',
  purchase_charge_ratio: .5, purchase_basis_id: 1, purchase_charge_limit: 1 }
const source = { outbound_id: 8, material_id: 66, allocatable_qty: 20, po_no: 'NEW-PO',
  po_date: '2026-11-30', price: 2, currency: 'US$', purchase_unit: '个',
  supplier: '供应商A', customs_company: '报关A', purchase_charge_ratio: .9, purchase_basis_id: 2, purchase_charge_limit: 18 }
const materials = new Map([[-1, snapshot]])

it('替换原始分配并重新计价，装箱、图片、编码及合同不变，其他批次不被替换', () => {
  const other = { ...row, _rowKey: 2, id: 12, outbound_id: 9, qty: 5, kg: .5 }
  const before = structuredClone([row, other])
  const result = replaceShipmentOutboundBatches([row, other], 1, [{ source, qty: 10 }], master, materials, 'new-group')
  expect(result).toHaveLength(2)
  expect(result[1]).toBe(other)
  expect(result[0]).toMatchObject({ ...row, outbound_id: 8, po_no: 'NEW-PO', po_date: source.po_date,
    price: 2, purchase_charge_ratio: .9, purchase_basis_id: 2, purchase_charge_limit: 18 })
  expect(shipmentPurchaseAmount(result[0])).toBe(18)
  expect([row, other]).toEqual(before)
  expect(result[0].material_snapshot).toMatchObject(snapshot)
})

it('允许重用当前批次的额度，但仍扣除本柜其他分配，不重复释放其他行', () => {
  const reused = { ...source, outbound_id: 7, allocatable_qty: 12 }
  const other = { ...row, _rowKey: 2, outbound_id: 7, qty: 2 }
  expect(replaceShipmentOutboundBatches([row, other], 1, [{ source: reused, qty: 10 }], master, materials, 'G')[0].outbound_id).toBe(7)
  expect(() => replaceShipmentOutboundBatches([row, { ...other, qty: 3 }], 1,
    [{ source: reused, qty: 10 }], master, materials, 'G')).toThrow('超过')
})

it.each([0, .0001, 1.0001])('一笔换成多笔时，原重量 %s 精确保留，保存回读后箱数只计一次', kg => {
  const input = { ...row, kg }
  const second = { ...source, outbound_id: 9, po_no: 'NEW-PO-2', price: 3, purchase_charge_ratio: 1 }
  const result = replaceShipmentOutboundBatches([input], 1,
    [{ source, qty: 4 }, { source: second, qty: 6 }], master, materials, 'new-group')
  expect(result.map(item => [item.outbound_id, item.qty])).toEqual([[8, 4], [9, 6]])
  expect(result.reduce((sum, item) => sum + item.kg!, 0)).toBeCloseTo(kg, 8)
  expect(result[1].id).toBeUndefined()
  const reopened = JSON.parse(JSON.stringify(result)).map((item: typeof row, index: number) => ({ ...item, _rowKey: index + 1, material_id: -index - 1 })) as typeof result
  const map = new Map(reopened.map(item => [item.material_id!, item.material_snapshot!]))
  expect(cartonLayout(reopened, map).reduce((sum, item) => sum + item.count, 0)).toBe(2)
  const display = consolidateShipmentItems(reopened, map)
  expect(display).toHaveLength(1)
  expect(display[0]).toMatchObject({ qty: 10, kg, cartons: 2, carton_no: row.carton_no, pallet: row.pallet, contract_no: row.contract_no })
  expect(display[0].outbound_ids).toEqual([8, 9])
})

it('已有共箱分配再次拆成两个批次，保存回读后整组仍共用一份装箱明细', () => {
  const sibling = { ...row, _rowKey: 2, id: 12, material_id: -2, outbound_id: 11 }
  const shared = { ...row, qty: 6, kg: .6 }
  const rows = [shared, { ...sibling, qty: 4, kg: .4 }]
  const before = new Map(rows.map(item => [item.material_id, item.material_snapshot]))
  const replaced = replaceShipmentOutboundBatches(rows, 1, [
    { source, qty: 2 }, { source: { ...source, outbound_id: 10 }, qty: 4 },
  ], master, before, 'second-split')
  const reopened = replaced.map((item, i) => ({ ...item, _rowKey: i + 1, material_id: -i - 1 }))
  const materials = new Map(reopened.map(item => [item.material_id, item.material_snapshot]))
  const display = consolidateShipmentItems(reopened, materials)
  expect(display).toHaveLength(1)
  expect(display[0]).toMatchObject({ qty: 10, kg: 1, cartons: 2, qty_per_carton: '1/4 2/6' })
  expect(display[0].outbound_ids).toEqual([8, 10, 11])
})

it('禁止更换成另一物料、缺价、超余额、数量不符或破坏共箱范围的来源，失败不改原数据', () => {
  const before = structuredClone(row)
  expect(() => replaceShipmentOutboundBatches([row], 1, [{ source, qty: 10 }], { ...master, id: 67 }, materials, 'G')).toThrow('同一物料')
  expect(() => replaceShipmentOutboundBatches([row], 1, [{ source: { ...source, price: undefined }, qty: 10 }], master, materials, 'G')).toThrow('缺少采购单价')
  expect(() => replaceShipmentOutboundBatches([row], 1, [{ source: { ...source, allocatable_qty: 9 }, qty: 10 }], master, materials, 'G')).toThrow('超过')
  expect(() => replaceShipmentOutboundBatches([row], 1, [{ source, qty: 9 }], master, materials, 'G')).toThrow('必须等于')
  expect(() => replaceShipmentOutboundBatches([row], 1, [{ source: { ...source, supplier: 'B' }, qty: 10 }], master, materials, 'G')).toThrow('合并箱数')
  expect(row).toEqual(before)
})

it('普通库内物料的更换也必须有新单价，允许明确的零单价', () => {
  const native = { ...row, material_id: 66, material_snapshot: undefined }
  expect(() => replaceShipmentOutboundBatches([native], 1, [{ source: { ...source, price: undefined }, qty: 10 }], master, new Map([[66, master]]), 'G')).toThrow('缺少采购单价')
  expect(replaceShipmentOutboundBatches([native], 1, [{ source: { ...source, price: 0 }, qty: 10 }], master, new Map([[66, master]]), 'G')[0].price).toBe(0)
})

it('实际更换窗口预选当前 OUT 和原分配数量，确认勾选仍需重新核对', async () => {
  const state = { linkRequest: { current: 0 }, editing: { id: 11 }, matMap: materials,
    setLinkRowKey: vi.fn(), setLinkRows: vi.fn(), setLinkSelected: vi.fn(), setLinkQuantities: vi.fn(),
    setLinkConfirmed: vi.fn(), setLinkBusy: vi.fn(), setLinkFilter: vi.fn(), row,
    api: { get: vi.fn(async () => ({ data: [{ ...source, outbound_id: 7 }, source] })) } }
  await openOutboundLink({ ...state, sheetWritePending: { current: false }, editorLoadState: { current: 'ready' } } as any, row)
  expect(state.setLinkSelected).toHaveBeenLastCalledWith([7])
  expect(state.setLinkQuantities).toHaveBeenLastCalledWith({ 7: 10 })
  expect(state.setLinkConfirmed).toHaveBeenCalledWith(false)
  expect(state.api.get).toHaveBeenCalledWith('/outbound/allocatable', { params: { shipment_id: 11 } })
})

it('解除关联前重新核对编辑版本，只读时不发起操作', () => {
  const confirm = vi.fn()
  const ctx: any = {
    readOnly: true, sheetWritePending: { current: false }, editorLoadState: { current: 'ready' },
    prompt: { confirm }, sheetRevision: { current: { session: 1, rawItems: [row], matMap: materials } },
    message: { error: vi.fn(), success: vi.fn() }, items: [row], setItems: vi.fn(), setEditorDirty: vi.fn()
  }
  requestCancelOutboundLink(ctx, row)
  expect(confirm).not.toHaveBeenCalled()
  ctx.readOnly = false
  requestCancelOutboundLink(ctx, row)
  ctx.sheetRevision.current.session++
  confirm.mock.calls[0][0].onOk()
  expect(ctx.setItems).not.toHaveBeenCalled()
  requestCancelOutboundLink(ctx, row)
  confirm.mock.calls[1][0].onOk()
  expect(ctx.setItems).toHaveBeenCalledOnce()
  const updated = ctx.setItems.mock.calls[0][0][0]
  expect(updated.outbound_id).toBeFalsy()
  expect(updated.purchase_basis_id).toBeFalsy()
  expect(updated.qty).toBe(row.qty)
  expect(ctx.setEditorDirty).toHaveBeenCalledWith(true)
})
