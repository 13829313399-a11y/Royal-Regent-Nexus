import { shipmentFixture } from '../../tests/fixtures/shipmentFlows'
import { expect, it, vi } from 'vitest'
import { receiptChargeRatio, shipmentPurchaseAmount, withShipmentPurchaseBasis } from './shipmentPurchase'
import { withShipmentInvoicePrices } from './shipmentInvoice'
import { shipmentSaveTestRefs } from './shipmentSaveTestRefs'
import { sheetClearSelectionEdits, sheetFillDownEdits, sheetPasteSelectionEdits, shipmentSheetFields } from './shipmentSheet'
import { sheetPermissions } from '../features/shipments/columns'
import type { ShipmentItem } from '../features/shipments/types'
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

const original: ShipmentItem = {
  _rowKey: 1, material_id: 979, qty: 100, kg: 10, po_no: 'A', price: 2, currency: '¥',
  purchase_unit: '个', purchase_basis_id: 11, purchase_charge_limit: 80, purchase_charge_ratio: 0.8,
}
const line = {
  material_id: 979, purchase_basis_id: 22, purchase_charge_limit: 30, received_qty: 30, spare_qty: 70,
  price: 2, currency: 'US$', purchase_unit: '个',
}
const order = { id: 2, po_no: 'B', supplier: '测试供应商', order_date: '2026-10-12T00:00:00', items: [line] }
function editor(rows = [original]) {
  const matMap = new Map([[979, { id: 979, name_zh: '测试物料', unit_kg: 'KGM', net_per_pc: 0.1 }]])
  const api = {
    get: vi.fn(async (path: string): Promise<{ data: unknown }> => {
      if (path === '/purchase') return { data: [{ id: 2, po_no: 'B' }] }
      if (path === '/purchase/2') return { data: order }
      if (path === '/shipments/purchase-basis') return { data: [line] }
      if (path === '/materials/by-ids') return { data: [...matMap.values()] }
      if (path === '/shipments/9') return { data: { id: 9, items: [{ ...original, po_no: 'B', ...line }] } }
      throw Error(path)
    }),
    put: vi.fn(),
  }
  const ctx = shipmentFixture({
    ...shipmentSaveTestRefs(rows, matMap),
    api, items: structuredClone(rows), matMap, editing: { id: 9 }, outRows: [], dirtyMatIds: new Set(),
    consolidatedItems: rows.map(row => ({ ...row, sources: [row] })),
    editorLoadState: { current: 'ready' }, form: {
      validateFields: async () => ({}), resetFields: vi.fn(), setFieldsValue: vi.fn(),
    },
    load: vi.fn(), resetSheetUndo: vi.fn(), setEditorLoad: vi.fn(), setDirtyMatIds: vi.fn(),
    setSaving: vi.fn(), setEditing: vi.fn(), setCreating: vi.fn(), setSheetEditing: vi.fn(),
    setMatMap: vi.fn(), setEditorDirty: vi.fn(), message: { error: vi.fn(), success: vi.fn() },
    setItems: vi.fn((next: ShipmentItem[]) => {
      ctx.items = withShipmentInvoicePrices(withShipmentPurchaseBasis(next), matMap)
      ctx.consolidatedItems = ctx.items.map((item: ShipmentItem) => ({ ...item, sources: [item] }))
      ctx.sheetRevision.current.rawItems = next
    }),
  })
  return ctx
}

it('自动带入只选择有效采购单，明细加载时已撤销的采购单也不能被带入', async () => {
  const ctx = editor()
  ctx.api.get.mockImplementation(async (path: string) => {
    if (path === '/purchase') return { data: [
      { id: 1, status: 'cancelled' }, { id: 2 }, { id: 3 }, { id: 4, merged_into_id: 2 },
    ] }
    if (path === '/purchase/2') return { data: { ...order, created_at: '2026-10-01' } }
    return { data: { ...order, id: 3, status: 'cancelled', created_at: '2026-10-02' } }
  })
  const sources = await ctx.buildMatToPo()
  expect(sources.get(979).po.id).toBe(2)
  expect(ctx.api.get).toHaveBeenCalledTimes(3)
})

it('同物料换单后保存、导出刷新及重开均使用 B 的 30 件上限，不能再按 A 算 160', async () => {
  const ctx = editor()
  expect(shipmentPurchaseAmount(ctx.items[0])).toBe(160)
  expect(await ctx.patchItem(0, 'po_no', '  B ')).toBe(true)
  expect(ctx.api.get).toHaveBeenCalledWith('/purchase/2', { params: { shipment_id: 9 } })
  expect(ctx.items[0]).toMatchObject({
    po_no: 'B', price: 2, currency: 'US$', supplier: '测试供应商', po_date: '2026-10-12',
    purchase_basis_id: 22, purchase_charge_limit: 30, invoice_price: 6,
  })
  expect(shipmentPurchaseAmount(ctx.items[0])).toBe(60)
  expect(await ctx.save()).toBe(true)
  expect(ctx.api.put.mock.calls[0][1].items[0]).toMatchObject({ po_no: 'B', price: 2, invoice_price: 6 })
  expect(ctx.api.get).toHaveBeenLastCalledWith('/shipments/purchase-basis', { params: { ids: '22', shipment_id: 9 } })
  expect(shipmentPurchaseAmount(ctx.items[0])).toBe(60)
  const exported = await ctx.readPurchaseBasis(ctx.items, 9)
  expect(shipmentPurchaseAmount(exported[0])).toBe(60)
  await ctx.openEdit({ id: 9 })
  expect(shipmentPurchaseAmount(ctx.items[0])).toBe(60)
})

it('有本单照片的库内行仍使用真实物料 ID 和新采购价，申报单价导入行保留原价且无需读采购单', async () => {
  const snapshot = { id: 979, name_zh: '测试物料' }
  const native = editor([{ ...original, material_id: -1, material_snapshot: { ...snapshot, shipment_purchase_priced: true } }])
  native.api.get.mockResolvedValueOnce({ data: [order] }).mockResolvedValueOnce({
    data: { ...order, items: [{ ...line, price: 3 }] },
  })
  expect(await native.patchItem(0, 'po_no', 'B')).toBe(true)
  expect(shipmentPurchaseAmount(native.items[0])).toBe(90)
  const imported = editor([{ ...original, material_id: -1, material_snapshot: snapshot }])
  expect(await imported.patchItem(0, 'po_no', '自由参考号')).toBe(true)
  expect(imported.items[0].purchase_basis_id).toBeUndefined()
  expect(shipmentPurchaseAmount(imported.items[0])).toBe(20)
  expect(imported.api.get).not.toHaveBeenCalled()
})

it('未换单不查采购，清空采购号同时移除单价和计费依据', async () => {
  const ctx = editor()
  expect(await ctx.patchItem(0, 'po_no', 'A')).toBe(true)
  expect(shipmentPurchaseAmount(ctx.items[0])).toBe(160)
  const edits = sheetClearSelectionEdits({ row: 0, col: 29 }, { row: 0, col: 31 }, 1, shipmentSheetFields)
  expect(edits).toEqual([{ row: 0, field: 'po_no', value: '' }])
  expect(await ctx.editSheetCells(edits)).toBe(true)
  expect(ctx.items[0]).toMatchObject({ po_no: '', price: 0, purchase_basis_id: undefined, purchase_charge_limit: undefined })
  expect(ctx.api.get).not.toHaveBeenCalled()
})

it('已关联出库的采购号只可更换批次，粘贴也不能覆盖', async () => {
  const ctx = editor([{ ...original, outbound_id: 7 }])
  expect(sheetPermissions(ctx).editableAt(0, 'po_no')).toBe(false)
  expect(await ctx.editSheetCells([{ row: 0, field: 'po_no', value: 'B' }])).toBe(false)
  expect(ctx.message.error).toHaveBeenCalledWith(expect.stringContaining('更换批次'))
  expect(ctx.api.get).not.toHaveBeenCalled()
  expect(ctx.setItems).not.toHaveBeenCalled()
})

it.each(['paste', 'fill'])('采购单号到币种跨过只读价列，两行只请求同一份采购详情，计费上限仅分配一次 %s', async mode => {
  const ctx = editor([original, { ...original, _rowKey: 2 }])
  const edits = mode === 'paste'
    ? sheetPasteSelectionEdits([['B', ' ', 'USD']], { row: 1, col: 31 }, { row: 0, col: 29 }, 2)
    : sheetFillDownEdits({ row: 0, col: 29 }, { row: 2, col: 31 }, 3, shipmentSheetFields,
        (_, field) => field === 'po_no' ? 'B' : field === 'currency' ? 'USD' : '888')
        .map(edit => ({ ...edit, row: edit.row - 1 }))
  expect(edits).toHaveLength(4)
  expect(edits.every(edit => edit.field !== 'price')).toBe(true)
  expect(await ctx.editSheetCells(edits)).toBe(true)
  expect(ctx.items.map(shipmentPurchaseAmount)).toEqual([60, 0])
  expect(ctx.items[0].currency).toBe('US$')
  expect(ctx.api.get).toHaveBeenCalledTimes(2)
})

it('非空单价不能随粘贴覆盖，单独填充或直接写入也会被拦截', async () => {
  const ctx = editor()
  expect(() => sheetPasteSelectionEdits([['B', '5', 'US$']], { row: 0, col: 29 }, null, 1)).toThrow('受保护')
  expect(() => sheetFillDownEdits({ row: 0, col: 30 }, { row: 1, col: 30 }, 2, shipmentSheetFields, () => 5)).toThrow('可填充')
  expect(await ctx.patchItem(0, 'price', 5)).toBe(false)
  expect(ctx.setItems).not.toHaveBeenCalled()
})

it.each(['缺单', '重复行', '物料不符', '已取消', '单位变化', '币种冲突', '授权不足', '过期'])('换单失败时整批保持原值 %s', async kind => {
  const ctx = editor()
  const items = kind === '重复行' ? [line, line] : [{
    ...line, material_id: kind === '物料不符' ? 42 : 979, purchase_unit: kind === '单位变化' ? '米' : '个',
  }]
  if (kind === '授权不足') ctx.api.get.mockRejectedValueOnce(Error('403'))
  else ctx.api.get.mockResolvedValueOnce({ data: kind === '缺单' ? [] : [order] })
    .mockResolvedValueOnce({ data: { ...order, items, status: kind === '已取消' ? 'cancelled' : 'draft' } })
  const pending = ctx.editSheetCells([
    { row: 0, field: 'contract_no', value: 'SYN-TEST' },
    { row: 0, field: 'po_no', value: 'B' },
    { row: 0, field: 'currency', value: kind === '币种冲突' ? '¥' : 'US$' },
  ])
  if (kind === '过期') ctx.sheetRevision.current.session++
  expect(await pending).toBe(false)
  expect(ctx.setItems).not.toHaveBeenCalled()
  expect(ctx.items).toEqual([original])
  expect(ctx.sheetWritePending.current).toBe(false)
  expect(ctx.setSheetEditing).toHaveBeenLastCalledWith(false)
})
