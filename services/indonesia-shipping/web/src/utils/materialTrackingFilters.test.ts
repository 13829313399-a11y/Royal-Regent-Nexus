import { expect, it } from 'vitest'
import {
  filterTrackingMaterials,
  materialTrackingCompletion,
  trackingRangeActive,
  type FilterableTrackingMaterial,
} from './materialTrackingFilters'

const base: FilterableTrackingMaterial = {
  product_code: 'E73917C',
  material_name: 'PB螺丝',
  category: '其他',
  lead_category: '五金',
  supplier: '港正',
  order_nos: ['10141224'],
  status: 'critical',
  tracking_type: 'purchase',
  workflow_status: '未下单',
  due_date: '2026-12-04',
}
const rows = [
  base,
  { ...base, status: 'warning', workflow_status: '已下单·待入库', due_date: '2026-12-10' },
  { ...base, status: 'covered', workflow_status: '已完成(含手动确认)' },
  {
    ...base,
    supplier: '车间A',
    tracking_type: 'plastic',
    status: 'normal',
    lead_category: '塑胶',
    workflow_status: '欠排产·部分入库',
  },
  { ...base, supplier: '', status: 'unconfigured', lead_category: '', category: '', due_date: undefined },
]

it('combines independent filters, while multiple choices in one field match either value', () => {
  const original = structuredClone(rows)
  expect(
    filterTrackingMaterials(rows, {
      risks: ['critical', 'warning'],
      suppliers: ['港正'],
      categories: ['五金'],
      steps: ['未下单', '待入库'],
      dueFrom: '2026-12-04',
      dueTo: '2026-12-10',
      keyword: '10141224',
    }),
  ).toEqual(rows.slice(0, 2))
  expect(filterTrackingMaterials(rows, { risks: ['warning'], steps: ['未下单'] })).toEqual([])
  expect(rows).toEqual(original)
})
it('keeps existing material type and completion scopes effective together with new filters', () => {
  expect(filterTrackingMaterials(rows, { scope: '待处理' })).toHaveLength(4)
  expect(filterTrackingMaterials(rows, { scope: '已完成' })).toEqual([rows[2]])
  expect(filterTrackingMaterials(rows, { scope: '未配置', suppliers: [''] })).toEqual([rows[4]])
  expect(filterTrackingMaterials(rows, { typeScope: '塑胶件', steps: ['部分入库'] })).toEqual([rows[3]])
  expect(filterTrackingMaterials(rows, { typeScope: '外购物料', steps: ['部分入库'] })).toEqual([])
})
it('includes date boundaries, excludes undated records from date searches and searches literal full orders/SKUs', () => {
  expect(filterTrackingMaterials(rows, { dueFrom: '2026-12-04', dueTo: '2026-12-04' })).toEqual([
    rows[0],
    rows[2],
    rows[3],
  ])
  expect(filterTrackingMaterials(rows, { keyword: ' e73917c ', risks: ['warning'] })).toEqual([rows[1]])
  expect(filterTrackingMaterials(rows, { keyword: '五金', risks: ['critical'] })).toEqual([rows[0]])
  expect(filterTrackingMaterials(rows, { keyword: '99999' })).toEqual([])
  expect(filterTrackingMaterials(rows, {})).toEqual(rows)
})
it('filters product and order columns separately, including orders outside the abbreviated list', () => {
  const row = { ...base, order_details: [{ order_no: 'HIDDEN-ORDER-99' }] }
  expect(
    filterTrackingMaterials([row], { columns: { productKeyword: '港正', orderKeyword: 'hidden-order' } }),
  ).toEqual([row])
  expect(filterTrackingMaterials([row], { columns: { productKeyword: '10141224' } })).toEqual([])
  expect(filterTrackingMaterials([row], { columns: { orderKeyword: 'E73917C' } })).toEqual([])
  expect(filterTrackingMaterials([row], { keyword: 'HIDDEN-ORDER-99' })).toEqual([row])
})
it('combines accepted/due dates, order counts, lead times, capacity and quantity ranges with inclusive bounds', () => {
  const row = {
    ...base,
    accepted_date: '2026-11-01',
    order_count: 4,
    lead_days: 20,
    capacity_per_day: 250,
    required_qty: 100,
    ordered_qty: 50,
    received_qty: 25,
    outbound_qty: 25,
    available_qty: 0.125,
    purchase_shortage_qty: 50,
    receipt_shortage_qty: 75,
    outbound_shortage_qty: 75,
  }
  const filters = {
    dueFrom: '2026-12-04',
    dueTo: '2026-12-04',
    columns: {
      acceptedRange: ['2026-11-01', '2026-11-01'] as [string, string],
      ranges: {
        order_count: { min: 4, max: 4 },
        lead_days: { min: 20 },
        capacity_per_day: { max: 250 },
        completion: { min: 25, max: 25 },
        required_qty: { min: 100 },
        ordered_qty: { max: 50 },
        received_qty: { min: 25 },
        outbound_qty: { max: 25 },
        available_qty: { min: 0.125, max: 0.125 },
        purchase_shortage_qty: { min: 50 },
        receipt_shortage_qty: { max: 75 },
        outbound_shortage_qty: { min: 75 },
      },
    },
  }
  const original = structuredClone(row)
  expect(filterTrackingMaterials([row], filters)).toEqual([row])
  expect(filterTrackingMaterials([{ ...row, accepted_date: undefined }], filters)).toEqual([])
  expect(filterTrackingMaterials([{ ...row, available_qty: 0.126 }], filters)).toEqual([])
  expect(filterTrackingMaterials([{ ...row, order_count: 3 }], filters)).toEqual([])
  expect(row).toEqual(original)
})
it('keeps true zero ranges distinct from unknown values and derives completion exactly as the table displays it', () => {
  expect(trackingRangeActive({ min: 0, max: 0 })).toBe(true)
  expect(trackingRangeActive({})).toBe(false)
  expect(
    filterTrackingMaterials([{ ...base, ordered_qty: 0 }, base], {
      columns: { ranges: { ordered_qty: { min: 0, max: 0 } } },
    }),
  ).toEqual([{ ...base, ordered_qty: 0 }])
  expect(
    filterTrackingMaterials([{ ...base, ordered_qty: 10 }], {
      columns: { ranges: { ordered_qty: { min: 20, max: 10 } } },
    }),
  ).toEqual([])
  expect(materialTrackingCompletion({ ...base, required_qty: 200, outbound_shortage_qty: 99 })).toBe(51)
  expect(materialTrackingCompletion({ ...base, required_qty: 0 })).toBe(100)
  expect(materialTrackingCompletion(base)).toBeUndefined()
})
