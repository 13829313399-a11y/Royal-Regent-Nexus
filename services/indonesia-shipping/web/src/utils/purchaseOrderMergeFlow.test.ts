import { createOrderMerge } from '../features/purchase/orderMerge'
import { createContract } from '../features/purchase/contract'
import { hsyLine } from '../features/purchase/PurchaseDomain'
import { describe, expect, it, vi } from 'vitest'
import dayjs from 'dayjs'
function context(overrides: Record<string, unknown> = {}) {
  const sandbox: any = {
    api: {
      post: vi.fn(async () => ({ data: { id: 2, po_no: '20269002', item_count: 2 } })),
      get: vi.fn(async () => ({ data: [] })),
    },
    selectedOrders: [1, 2].map((id) => ({
      id,
      po_no: `2026900${id}`,
      status: 'draft',
      supplier: 'Supplier',
      order_date: `2026-10-${18 + id}`,
    })),
    mergeTarget: 2,
    mergingOrders: false,
    load: vi.fn(),
    loadPurchaseMaterials: async () => new Map(),
    resolveProductCode: (x: string) => x,
    message: { warning: vi.fn(), success: vi.fn() },
    setMergeTarget: vi.fn(),
    setMergeOrdersOpen: vi.fn(),
    setPoSelKeys: vi.fn(),
    setMergingOrders: vi.fn(),
    ...overrides,
  }
  return sandbox
}

describe('purchase merge page flow', () => {
  it('previews the whole-order date and exports it without replacing the original source dates', async () => {
    const lines = [1, 2].map((id) => ({
      product_code: '35874',
      material_name: 'FSC',
      purchase_qty: 10,
      price: 1,
      ship_unit: 'PCE',
      source_po_no: `2026900${id}`,
      source_delivery_date: `2026-10-${22 + id}`,
    }))
    const c = context({
      setApplyDeliveryDateAll: vi.fn(),
      setItems: (apply: (items: typeof lines) => unknown) => {
        c.items = apply(lines)
      },
    })
    createOrderMerge(c).changeWholeDeliveryDate(dayjs('2026-12-01'))
    expect(c.setApplyDeliveryDateAll).toHaveBeenCalledWith(true)
    expect(c.items.map((it: (typeof lines)[number]) => it.source_delivery_date)).toEqual([
      '2026-10-23',
      '2026-10-24',
    ])
    c.order = {
      id: 1,
      po_no: '20269001',
      supplier: 'Supplier',
      order_date: '2026-10-19',
      delivery_date: '2026-12-01',
      items: c.items,
    }
    const { ws } = (await createContract(c).buildContractSheet(c.order))!
    expect(ws.H10.v).toBe('数量：10pcs')
    expect(ws.H11.v).toBe('数量：10pcs')
    expect(ws.A15.v).toContain('2026年12月1日')
    expect(ws.G13.v).toBe(20)
  })
  it('allows different order dates, opens confirmation without writing, then sends the selected target and IDs', async () => {
    const c = context()
    createOrderMerge(c).openOrderMerge()
    expect(c.api.post).not.toHaveBeenCalled()
    expect(c.setMergeOrdersOpen).toHaveBeenCalledWith(true)
    await createOrderMerge(c).mergeOrders()
    expect(c.api.post).toHaveBeenCalledWith('/purchase/merge', { target_id: 2, ids: [1, 2] })
    expect(c.setPoSelKeys).toHaveBeenCalledWith([])
    expect(c.load).toHaveBeenCalledOnce()
  })
  it('retains the selection and confirmation when the server rejects the merge', async () => {
    const c = context({
      api: {
        post: vi.fn(async () => {
          throw new Error('occupied')
        }),
      },
    })
    await createOrderMerge(c).mergeOrders()
    expect(c.setPoSelKeys).not.toHaveBeenCalled()
    expect(c.setMergeOrdersOpen).not.toHaveBeenCalled()
    expect(c.setMergingOrders).toHaveBeenLastCalledWith(false)
  })
  it('does not offer merging sent orders', () => {
    const c = context({
      selectedOrders: [
        { id: 1, status: 'draft' },
        { id: 2, status: 'sent' },
      ],
    })
    createOrderMerge(c).openOrderMerge()
    expect(c.setMergeOrdersOpen).not.toHaveBeenCalled()
    expect(c.message.warning).toHaveBeenCalled()
  })
  it('keeps source rows and amounts but exports quantity-only notes and the whole-order date', async () => {
    const line = {
      product_code: '35874',
      material_name: 'FSC',
      spec: 'same',
      purchase_qty: 20200,
      ship_unit: 'PCE',
    }
    const c = context({
      order: {
        id: 1,
        po_no: '20269001',
        supplier: 'Supplier',
        order_date: '2026-10-19',
        delivery_date: '2026-11-01',
        items: [
          { ...line, price: 0.08, source_po_no: '20269001', source_delivery_date: '2026-10-23' },
          { ...line, price: 0.07, source_po_no: '20269002', source_delivery_date: '2026-10-28' },
        ],
      },
    })
    const { ws } = (await createContract(c).buildContractSheet(c.order))!
    expect(ws.G10.v).toBe(1616)
    expect(ws.G11.v).toBe(1414)
    expect(ws.G13.v).toBe(3030)
    expect(ws.H10.v).toBe('数量：20200pcs')
    expect(ws.H11.v).toBe('数量：20200pcs')
    expect(ws.A15.v).toContain('2026年11月1日')
    expect(ws['!rows']![9].hpt).toBe(45)
  })
})

describe('采购合同主体与币种', () => {
  it.each(['RMB', 'CNY', '人民币', '￥'])('八位旧号保留人民币币种原值 %s，十位号沿用统一格式', (currency) => {
    const line = { id: 1, price: 2, currency }
    expect(hsyLine(line, '20269001')).toBe(line)
    expect(hsyLine(line, '2026900171')).toEqual({ ...line, currency: '¥' })
  })

  it.each([undefined, '', '  '])('自定义编号有非零单价时先拦截缺失币种 %s，不能选择任意买方', async (currency) => {
    const c = context({ askContractEntity: vi.fn(async () => 'HD_GLOBAL') })
    const order = { id: 1, po_no: '2026-1234', items: [{ price: 2, currency }] }
    await expect(createContract(c).buildContractSheet(order)).rejects.toThrow('缺少币种')
    expect(c.askContractEntity).not.toHaveBeenCalled()
    expect(c.api.get).not.toHaveBeenCalled()
  })

  it.each(['单张', '批量'])('%s导出按本次确认的买方生成合同，不修改自定义编号或金额', async (mode) => {
    const order = {
      id: 1, po_no: '2026-1234', supplier: '示例供应商',
      items: [{ material_name: '纸盒', purchase_qty: 80, currency: 'US$', price: 2 }],
    }
    const before = structuredClone(order)
    const c = context({
      form: { getFieldsValue: () => order },
      items: order.items,
      askContractEntity: vi.fn(async () => 'HD_GLOBAL'),
    })
    const contract = await createContract(c).buildContractSheet(mode === '批量' ? order : undefined)
    expect(c.askContractEntity).toHaveBeenCalledWith('2026-1234')
    expect(contract?.entity).toBe('HD_GLOBAL')
    expect(contract?.ws.G6.v).toBe('2026-1234')
    expect(contract?.ws.F9.v).toContain('USD')
    expect(contract?.ws.G10.v).toBe(160)
    expect(order).toEqual(before)
    expect(c.api.post).not.toHaveBeenCalled()
  })

  it('非标准编号可取消，且不允许将采购价按其他币种出具合同', async () => {
    const order = { id: 1, po_no: '2026-1234', items: [{ price: 2, currency: 'USD' }] }
    const c = context({ askContractEntity: vi.fn().mockResolvedValueOnce(null)
      .mockResolvedValueOnce('HSY').mockResolvedValueOnce('HD_INDUSTRY') })
    const { buildContractSheet } = createContract(c)
    await expect(buildContractSheet(order)).resolves.toBeNull()
    await expect(buildContractSheet(order)).rejects.toThrow('外币单价')
    await expect(buildContractSheet({ ...order, items: [{ price: 2, currency: '人民币' }] })).rejects.toThrow('非美元单价')
    expect(c.api.get).not.toHaveBeenCalled()
    expect(c.api.post).not.toHaveBeenCalled()
  })

  it.each(['20269001', ' 2026900171 '])('华胜益新旧编号 %s 均保留人民币校验', async (po_no) => {
    const c = context({ askContractEntity: vi.fn() })
    const { buildContractSheet } = createContract(c)
    await expect(buildContractSheet({ id: 1, po_no, items: [{ price: 2, currency: 'US$' }] })).rejects.toThrow('外币单价')
    const contract = await buildContractSheet({ id: 1, po_no, items: [{ price: 2, currency: '¥' }] })
    expect(contract?.entity).toBe('HSY')
    expect(contract?.ws.F9.v).toContain('RMB')
    expect(c.askContractEntity).not.toHaveBeenCalled()
  })
})
