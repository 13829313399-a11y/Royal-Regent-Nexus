import { createPurchaseSave } from '../features/purchase/purchaseSave'
import { applyQuotePrices } from '../features/purchase/PurchaseDomain'
import { describe, expect, it, vi } from 'vitest'
const original = {
  product_code: 'SYNTHETIC-A',
  material_name: 'Synthetic material',
  spec: 'S1',
  qty: 12,
  purchase_qty: 12,
  price: 0.12345678,
  net_per_pc: 0.25,
  ship_unit: 'KGM',
  notes: 'retain',
}
const material = {
  id: 42,
  product_code: original.product_code,
  name_zh: original.material_name,
  spec: original.spec,
  supplier: 'Synthetic supplier',
  net_per_pc: 99,
}

async function saveWithLookup(failure?: { status: number; path: string }, materialId?: number) {
  const items = [{ ...original, ...(materialId == null ? {} : { material_id: materialId }) }]
  const api = {
    get: vi.fn(async (path: string) => {
      if (path === failure?.path)
        throw Object.assign(new Error('Synthetic lookup failure'), {
          response: { status: failure.status },
        })
      if (path === '/materials') return { data: [material] }
      if (path === '/dictionaries') return { data: { suppliers: [] } }
      if (path === '/quotes/blob') return { data: [] }
      throw new Error(`Unexpected synthetic request: ${path}`)
    }),
    post: vi.fn(async () => ({ data: { id: 1 } })),
  }
  const message = { info: vi.fn(), warning: vi.fn(), error: vi.fn(), success: vi.fn() }
  const setItems = vi.fn()
  const context = {
    api,
    message,
    items,
    setItems,
    productCodes: [original.product_code],
    form: {
      validateFields: async () => ({
        po_no: 'SYNTHETIC-PO',
        supplier: material.supplier,
        order_date: '2026-10-13',
        delivery_date: '2026-10-28',
      }),
    },
    creating: true,
    editing: { id: 0 },
    setCreating: vi.fn(),
    setEditing: vi.fn(),
    load: vi.fn(),
    applyDeliveryDateAll: false,
    setApplyDeliveryDateAll: vi.fn(),
  }
  await createPurchaseSave(context as any).save()
  return { api, message, setItems, items }
}

describe('purchase save with optional material lookup permissions', () => {
  it('matches the full screw name and specification before selecting a price tier', () => {
    const context: any = {}
    const line = {
      product_code: 'SKU-A',
      material_name: 'PB螺丝2.6*8不锈钢',
      spec: '2.6*8PB',
      purchase_qty: 18900,
      price: 0,
      currency: 'USD',
    }
    const quote = {
      productCode: '共用',
      matName: line.material_name,
      spec: '2.6×8PB',
      supplier: 'Supplier',
      unitPrice: 0.00209,
      currency: 'USD',
      minQty: 1,
    }
    const partial = { ...quote, matName: 'PB螺丝', unitPrice: 0.00058 }
    const mismatch = { ...quote, productCode: 'SKU-A', spec: '2.6*10PB', unitPrice: 0.00058 }
    context.items = [line]
    context.quotes = [quote, partial, mismatch]
    const apply = (overwrite: boolean) => applyQuotePrices(context.items, context.quotes, 'Supplier', overwrite)
    expect(apply(false).items[0].price).toBe(0.00209)
    context.items = [{ ...line, price: 0.00058 }]
    expect(apply(false).items[0].price).toBe(0.00058)
    context.quotes = [quote, partial]
    expect(apply(true).items[0].price).toBe(0.00209)
    context.quotes = [mismatch]
    expect(apply(true).hit).toBe(0)
    context.quotes = [partial]
    expect(apply(true).hit).toBe(0)
  })
  it.each([false, true])(
    'only applies qualifying price tiers in the line currency (overwrite=%s)',
    (overwrite) => {
      const line = {
        product_code: 'A',
        material_name: 'PB 螺丝',
        spec: ' 2.6×8 PB ',
        currency: 'US$',
        purchase_qty: 99,
        price: 0,
      }
      const quote = {
        productCode: 'A',
        supplier: 'S',
        matName: 'pb螺丝',
        spec: '2.6*8pb',
        currency: 'USD',
        unitPrice: 2,
        minQty: 100,
      }
      const apply = (quotes: (typeof quote)[]) => applyQuotePrices([line], quotes, 'S', overwrite)
      expect(apply([quote]).hit).toBe(0)
      line.purchase_qty = 100
      expect(apply([{ ...quote, currency: '¥' }]).hit).toBe(0)
      expect(apply([quote, { ...quote, unitPrice: 12, currency: '¥' }]).items[0]).toEqual({
        ...line,
        price: 2,
      })
      line.purchase_qty = 250
      const bulk = { ...quote, minQty: 200, unitPrice: 1 }
      expect(apply([bulk, quote]).items[0].price).toBe(1)
      expect(
        apply([
          { ...quote, productCode: '共用', unitPrice: 3 },
          { ...quote, productCode: '', unitPrice: 4 },
        ]).items[0].price,
      ).toBe(3)
    },
  )

  it('uses full SKU quotes without borrowing another pack or the family-code price', () => {
    const code = '94704/1099803/6077834'
    const sibling = '94704/1099803/6077835'
    const context: any = {}
    context.items = [{ product_code: code, material_name: 'Box', spec: 'S1', purchase_qty: 10, price: 0 }]
    context.quotes = ['94704', sibling, code].map((productCode, index) => ({
      productCode,
      matName: 'Box',
      spec: 'S1',
      supplier: 'Supplier',
      unitPrice: index + 1,
      minQty: 0,
    }))
    context.codes = [code, sibling, '94704']
    const result = applyQuotePrices(context.items, context.quotes, 'Supplier', true, context.codes)
    expect(result.hit).toBe(1)
    expect(result.items[0].price).toBe(3)
    context.quotes = context.quotes.slice(0, 2)
    expect(applyQuotePrices(context.items, context.quotes, 'Supplier', true, context.codes).hit).toBe(0)
  })
  it('links a unique material with access while preserving quantities, price and saved values', async () => {
    const result = await saveWithLookup()
    expect(result.api.post).toHaveBeenCalledTimes(1)
    const [path, payload] = result.api.post.mock.calls[0] as unknown as [string, { items: unknown[] }]
    expect(path).toBe('/purchase')
    expect(payload.items).toEqual([{ ...original, material_id: material.id }])
    expect(result.items).toEqual([original])
    expect(result.message.error).not.toHaveBeenCalled()
  })

  it.each(['/materials', '/dictionaries'])(
    'preserves the original items and saves when %s returns 403',
    async (path) => {
      const result = await saveWithLookup({ status: 403, path })
      expect(result.api.post).toHaveBeenCalledTimes(1)
      const [endpoint, payload] = result.api.post.mock.calls[0] as unknown as [string, { items: unknown[] }]
      expect(endpoint).toBe('/purchase')
      expect(payload.items).toEqual([original])
      expect(payload.items[0]).toBe(result.items[0])
      expect(result.setItems).not.toHaveBeenCalled()
      expect(result.message.warning).toHaveBeenCalledWith(expect.stringContaining('权限'))
      expect(result.message.error).not.toHaveBeenCalled()
    },
  )

  it('retains an existing material ID when the by-ID lookup returns 403', async () => {
    const result = await saveWithLookup({ status: 403, path: '/materials/by-ids' }, 42)
    expect(result.api.post).toHaveBeenCalledTimes(1)
    const [, payload] = result.api.post.mock.calls[0] as unknown as [string, { items: unknown[] }]
    expect(payload.items).toEqual([{ ...original, material_id: 42 }])
    expect(payload.items[0]).toBe(result.items[0])
    expect(result.setItems).not.toHaveBeenCalled()
    expect(result.message.warning).toHaveBeenCalledWith(expect.stringContaining('权限'))
    expect(result.message.error).not.toHaveBeenCalled()
  })

  it('still blocks saving on a non-permission lookup failure', async () => {
    const result = await saveWithLookup({ status: 500, path: '/materials' })
    expect(result.api.post).not.toHaveBeenCalled()
    expect(result.setItems).not.toHaveBeenCalled()
    expect(result.message.error).toHaveBeenCalledWith(expect.stringContaining('尚未保存'))
    expect(result.message.warning).not.toHaveBeenCalled()
    expect(result.items).toEqual([original])
  })
})
