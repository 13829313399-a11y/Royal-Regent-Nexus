import { readFileSync } from 'node:fs'
import { expect, it, vi } from 'vitest'
import * as XLSX from 'xlsx'
import { applyPartition, partitionOf } from '../features/shipments/calculations'
import { computeValidation, customsTemplateName, exportShipmentExcel } from '../features/shipments/customs'
import { readPurchaseBasis } from '../features/shipments/materials'
import type { ShipmentContext, ShipmentItem } from '../features/shipments/types'
import { validateExportSession } from '../auth/validateExportSession'
import * as exporter from './customsExport'
import { buildCustomsWorkbook } from './customsExport'

vi.mock('../auth/validateExportSession', () => ({ validateExportSession: vi.fn(async () => true) }))

function partitionContext(customer: string) {
  const setFieldsValue = vi.fn(),
    warning = vi.fn()
  const ctx = {
    form: { getFieldsValue: () => ({ customer }), setFieldsValue },
    message: { warning },
    partitionOf: (po?: string) => partitionOf(ctx, po),
  } as unknown as ShipmentContext
  return { ctx, setFieldsValue, warning }
}

it.each(['RRI', 'RRM'])(
  'pulling and linking mixed PO prefixes never overwrites selected %s entity',
  (customer) => {
    const { ctx, setFieldsValue, warning } = partitionContext(customer)
    for (const values of [
      [{ po_no: 'IRRIHS01' }],
      [{ po_no: 'IRRMHS02' }],
      [{ po_no: 'IRRIHS01' }, { po_no: 'IRRMHS02' }],
    ]) {
      applyPartition(ctx, values)
    }
    expect(setFieldsValue).not.toHaveBeenCalled()
    expect(warning).not.toHaveBeenCalled()
  },
)

it('an empty mixed-container entity waits for explicit selection instead of choosing an arbitrary PO prefix', () => {
  const { ctx, setFieldsValue, warning } = partitionContext('')
  applyPartition(ctx, [{ po_no: 'IRRIHS01' }, { po_no: 'IRRMHS02' }])
  expect(setFieldsValue).not.toHaveBeenCalled()
  expect(warning).not.toHaveBeenCalled()
  applyPartition(ctx, [{ po_no: 'IRRIHS01' }])
  expect(setFieldsValue).toHaveBeenCalledWith({ customer: 'RRI' })
})

it('export with no selected entity stops before fetching templates or validating line data', async () => {
  const warning = vi.fn(),
    computeValidation = vi.fn()
  const ctx = {
    editing: { id: 1 },
    form: { getFieldsValue: () => ({ customer: ' ' }) },
    editorLoadState: { current: 'ready' },
    sheetWritePending: { current: false },
    message: { warning },
    computeValidation,
  } as unknown as ShipmentContext
  await exportShipmentExcel(ctx)
  expect(warning).toHaveBeenCalledWith('请在“走货基本资料”中选择客户／合同发票主体')
  expect(computeValidation).not.toHaveBeenCalled()
})

it.each([true, false])('混柜导出只读刷新采购计费额度并再次校验会话，新增票 %s', async (creating) => {
  const items = ['IRRIHS01', 'IRRMHS02'].map((po_no, i) => ({
    po_no,
    material_id: i + 1,
    outbound_id: 10 + i,
    qty: 10,
    kg: 1,
    price: 2,
    cartons: 1,
    qty_per_carton: '10',
    supplier: '示例供应商',
    contract_no: 'SYN-C',
    purchase_basis_id: i + 1,
    purchase_charge_limit: 10,
  }))
  const original = structuredClone(items)
  const get = vi.fn(async (path: string) => {
    if (path === '/shipments/purchase-basis') {
      return {
        data: [
          { purchase_basis_id: 1, purchase_charge_limit: 6 },
          { purchase_basis_id: 2, purchase_charge_limit: 7 },
        ],
      }
    }
    return { data: [] }
  })
  const error = vi.fn(),
    setExporting = vi.fn()
  const ctx = {
    editing: { id: 8 },
    creating,
    items,
    matMap: new Map(),
    dirtyMatIds: new Set(),
    consolidatedItems: [],
    form: {
      getFieldsValue: () => ({
        customer: 'RRI',
        container_no: 'SYN',
        ship_date: '2026-12-22',
        load_date: '2026-12-21',
        rate: 7,
      }),
    },
    editorLoadState: { current: 'ready' },
    sheetWritePending: { current: false },
    decimals: () => 0,
    api: { get },
    setExporting,
    message: { warning: vi.fn(), error },
    setValReport: vi.fn(),
    computeValidation: () => computeValidation(ctx),
    readPurchaseBasis: (rows: ShipmentItem[], id?: number) => readPurchaseBasis(ctx, rows, id),
  } as unknown as ShipmentContext
  const build = vi.spyOn(exporter, 'buildCustomsWorkbook').mockResolvedValue(new Blob())
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => ({ ok: true, arrayBuffer: async () => new ArrayBuffer(0) })),
  )
  const session = vi
    .mocked(validateExportSession)
    .mockClear()
    .mockResolvedValueOnce(true)
    .mockResolvedValueOnce(false)
  try {
    expect((await computeValidation(ctx)).hard).toEqual([])
    await exportShipmentExcel(ctx)
    expect(error).not.toHaveBeenCalled()
    expect(get).toHaveBeenCalledWith('/shipments/purchase-basis', {
      params: { ids: '1,2', shipment_id: creating ? undefined : 8 },
    })
    expect(build).toHaveBeenCalledOnce()
    expect(build.mock.calls[0][0].items.map((item) => item.purchase_charge_ratio)).toEqual([0.6, 0.7])
    expect(items).toEqual(original)
    expect(session).toHaveBeenCalledTimes(2)
    expect(setExporting).toHaveBeenLastCalledWith(false)
  } finally {
    build.mockRestore()
    session.mockReset().mockResolvedValue(true)
    vi.unstubAllGlobals()
  }
})

it.each(['RRI', 'RRM'])(
  'mixed PO exports use the selected %s template/entity and retain both purchase sources',
  async (customer) => {
    const templateName = customsTemplateName(customer)
    const items = [1, 2].map((id) => ({
      material_id: id,
      qty: 10,
      kg: 1,
      price: 2,
      currency: 'US$',
      po_no: id === 1 ? 'IRRIHS01' : 'IRRMHS02',
      contract_no: 'SYN-C',
      invoice_no: 'SYN-I',
    }))
    const blob = await buildCustomsWorkbook({
      templateBuffer: Uint8Array.from(readFileSync(new URL('../../public/' + templateName, import.meta.url)))
        .buffer,
      items,
      materials: new Map(
        items.map((item) => [
          item.material_id,
          {
            id: item.material_id,
            product_code: `SYN-${item.material_id}`,
            name_zh: `合成物料${item.material_id}`,
            unit_kg: 'KGM',
          },
        ]),
      ),
      productHs: new Map(),
      images: new Map(),
      form: { customer, containerNo: 'SYN-MIXED', rate: 1 },
    })
    const book = XLSX.read(await blob.arrayBuffer(), { type: 'array' })
    const contract = customer === 'RRI' ? '实业合同' : '全球合同'
    expect(book.SheetNames).toContain(contract)
    expect(book.SheetNames).toContain(customer === 'RRI' ? '实业发票' : '全球发票')
    const text = Object.values(book.Sheets[contract])
      .map((cell) => String(cell?.v || ''))
      .join('\n')
    expect(text).toMatch(
      customer === 'RRI'
        ? /ROYAL REGENT PRODUCTS INDUSTRIES LIMITED/i
        : /Royal Regent \(World\) Co\.? Limited/i,
    )
    expect([book.Sheets['SYN-MIXED'].AN4.v, book.Sheets['SYN-MIXED'].AN5.v]).toEqual(['IRRIHS01', 'IRRMHS02'])
    expect(Number(book.Sheets['SYN-MIXED'].AP4.v) + Number(book.Sheets['SYN-MIXED'].AP5.v)).toBe(40)
  },
  60000,
)
