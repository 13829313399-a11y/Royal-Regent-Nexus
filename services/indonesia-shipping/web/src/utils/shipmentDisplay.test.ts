import { numberCellValue } from '../features/shipments/cellPolicy'
import { shipmentFixture } from '../../tests/fixtures/shipmentFlows'
import { expect, it, vi } from 'vitest'
import { formatShipmentPallet, shipmentOptionalNumber } from './shipmentDisplay'
import { parseSheetClipboard, shipmentSheetFields } from './shipmentSheet'
import { formatShipmentDeclaration } from './shipmentDeclaration'

it.each([undefined, null, '', 0, '0', NaN])('可选尺寸/称重数量 %s 显示空白', (value) => {
  expect(shipmentOptionalNumber(value)).toBeUndefined()
})
it.each([0.0001, 4.12, 13, '36'])('可选尺寸/称重数量的非零值 %s 不隐藏', (value) => {
  expect(shipmentOptionalNumber(value)).toBe(Number(value))
})

function setup() {
  const item = { material_id: 1, kg: 0, qty: 0, weighing_qty: 0, pallet: '1-3/4卡 8-9/9卡', sources: [] }
  const material = { length: 0, width: 0, height: 0, weight_per_carton: 0 }
  const context = shipmentFixture({
    consolidatedItems: [item],
    matMap: new Map([[1, material]]),
    shipmentSheetFields,
    formatShipmentPallet,
    shipmentOptionalNumber,
    formatShipmentDeclaration,
    effectiveWeighingQty: (row: typeof item) => row.weighing_qty,
  })

  return { context, item, material }
}

it.each(['material:length', 'material:width', 'material:height', 'material:weight_per_carton', 'weighing_qty'])(
  '实际页面 %s 未激活的预览及复制值留空，不改动原值',
  (field) => {
    const { context, item, material } = setup()
    context.field = field
    context.col = shipmentSheetFields.indexOf(field as (typeof shipmentSheetFields)[number])
    expect(context.mergedCellValue(0, context.field)).toBeUndefined()
    expect(context.sheetDisplayValue(0, context.col)).toBeUndefined()
    expect(item.weighing_qty).toBe(0)
    expect(material).toEqual({ length: 0, width: 0, height: 0, weight_per_carton: 0 })
    if (field === 'weighing_qty') item.weighing_qty = 25
    else Object.assign(material, { [field.slice(9)]: 25 })
    expect(context.sheetDisplayValue(0, context.col)).toBe(25)
  },
)

it('实际页面卡板空格分组显示换行，编辑中的原输入不被修改', () => {
  const { context, item } = setup()
  context.col = shipmentSheetFields.indexOf('pallet')
  expect(context.mergedCellValue(0, 'pallet')).toBe('1-3/4卡\n8-9/9卡')
  expect(context.sheetDisplayValue(0, context.col)).toBe('1-3/4卡\n8-9/9卡')
  expect(item.pallet).toBe('1-3/4卡 8-9/9卡')
})

it.each(['kg', 'qty'] as const)('实际页面 %s 缺失或为零时预览及复制留空，不改原始数量', (field) => {
  const { context, item } = setup()
  context.field = field
  context.col = shipmentSheetFields.indexOf(field)
  expect(context.mergedCellValue(0, context.field)).toBeUndefined()
  expect(context.sheetDisplayValue(0, context.col)).toBeUndefined()
  expect(item[field]).toBe(0)
  for (const value of [undefined, null, '0.0000']) {
    Object.assign(item, { [field]: value })
    expect(context.sheetDisplayValue(0, context.col)).toBeUndefined()
  }
  item[field] = 9
  expect(String(context.sheetDisplayValue(0, context.col))).toBe('9')
})

it('非零公斤、吨和件数的精度保持不变，已激活的数量输入框同样隐藏占位零', () => {
  const { context, item, material } = setup()
  item.kg = 1.2345
  Object.assign(material, { unit_kg: 'KGM' })
  expect(context.mergedCellValue(0, 'kg')).toBe('1.23')
  Object.assign(material, { unit_kg: 'TNE' })
  expect(context.mergedCellValue(0, 'kg')).toBe('1.2345')
  Object.assign(material, { unit_kg: 'PCE' })
  item.kg = 9
  expect(context.mergedCellValue(0, 'kg')).toBe('9')
  expect(numberCellValue(context, 0, 'kg')).toBe(9)
  expect(numberCellValue(context, 0, 'qty')).toBeUndefined()
})

it('实际多格复制包括已挂载的卡板输入框，也按分行复制而非泄漏原始空格', () => {
  const { context, item } = setup()

  const setData = vi.fn()
  Object.assign(context, {
    anchor: { row: 0, col: 0 },
    end: { row: 0, col: 1 },
    fields: ['pallet', 'material:length'],
    cellAt: ({ col }: { col: number }) =>
      col === 0 ? { querySelectorAll: () => [{ value: item.pallet, closest: () => null }] } : null,
    event: { target: { closest: () => null }, preventDefault: vi.fn(), clipboardData: { setData } },
  })
  context.valueAt = context.mergedCellValue
  context.onCopyCapture(context.event)
  expect(parseSheetClipboard(setData.mock.calls[0][1])).toEqual([['1-3/4卡\n8-9/9卡', '']])
  expect(item.pallet).toBe('1-3/4卡 8-9/9卡')
})
