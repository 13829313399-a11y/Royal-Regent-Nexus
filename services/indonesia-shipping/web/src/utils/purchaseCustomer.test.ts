import { createSelection } from '../features/purchase/selection'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { assertPurchaseCustomer, purchaseLineCustomers, purchaseScheduleCustomer } from './purchaseCustomer'
import {
  purchaseMaterialBucket,
  purchaseMaterialChoices,
  purchaseScheduleMaterialGroups,
  pickScheduleRows,
  selectedPurchaseMaterials,
} from './purchaseMaterialSelection'
import { linkPurchaseLine } from './purchaseScheduleLink'

const fullCode = '94704/1099803/6077834'
const spin = { code: fullCode, customer: 'Spin Master', source: 'Spin Master', orderNo: 'SPIN-1', qty: 100 }
const tomy = { code: '47712A', customer: 'TOMY', source: 'KIK', orderNo: 'TOMY-1', qty: 200 }
const products = [spin, tomy].map((row) => ({ code: row.code, customer: row.customer }))

// Exercise the real batch/append handlers with a mocked API: never submit a
// synthetic order to the user's database, and do not duplicate page logic.
function harness(schedules = [spin, tomy], mode = 'generate') {
  const api = { get: vi.fn(async () => ({ data: [] })), post: vi.fn(async () => ({ data: {} })) }
  const message = { warning: vi.fn(), success: vi.fn() }
  const setItems = vi.fn()
  const materialGroups = purchaseScheduleMaterialGroups(schedules, mode !== 'separate')
  const context: any = {
    api,
    message,
    creating: false,
    rows: [],
    items: [],
    schedRows: schedules,
    purchaseProducts: products,
    productCodes: products.map((p) => p.code),
    materialSelection: { mode, schedules },
    materialGroups,
    resolveProductCode: (code: string) => code,
    askPurchaseEntity: vi.fn(async () => 'HD_INDUSTRY'),
    confirmBatchOrder: vi.fn(async () => 'HS'),
    form: { getFieldValue: (key: string) => (key === 'supplier' ? 'Same Supplier' : 'IRRIHS0405') },
    setItems,
    setMergeUndo: vi.fn(),
    setSchedPickerOpen: vi.fn(),
    setPickerSelKeys: vi.fn(),
    pickerSelKeys: schedules.map((_, i) => String(i)),
    requestClosePurchase: vi.fn(),
    setEditing: vi.fn(),
    setCreating: vi.fn(),
    setDrawerFull: vi.fn(),
    load: vi.fn(),
  }
  context.choices = materialGroups.map((group, index) => ({
    key: String(index),
    groupKey: group.key,
    productCode: group.code,
    quantity: group.quantity,
    material: {
      id: index + 1,
      supplier: 'Same Supplier',
      name_zh: 'Box',
      spec: 'S1',
      usage_qty: 2,
      category: '彩盒',
    },
  }))
  return { context, api, message, setItems }
}

describe('purchase customer isolation', () => {
  it('selects each material once for three same-SKU schedules and posts all source orders', async () => {
    const schedules = [1896, 402, 834].map((qty, i) => ({
      ...spin,
      qty,
      orderNo: `SELECT-${i}`,
      eta: i === 2 ? '2027-03-01' : '2027-02-26',
    }))
    const { context, api } = harness(schedules)
    const materials = [
      { id: 101, supplier: 'Same Supplier', name_zh: 'Need A', usage_qty: 2, category: '耗材' },
      { id: 102, supplier: 'Another Supplier', name_zh: 'Need B', usage_qty: 1, category: '耗材' },
      { id: 103, supplier: 'Unchecked Supplier', name_zh: 'Do not order', usage_qty: 1 },
    ]
    const options = purchaseScheduleMaterialGroups(schedules).flatMap((group) =>
      purchaseMaterialChoices(materials, group.code, group),
    )
    context.choices = selectedPurchaseMaterials(options, ['0:101', '0:102'], {})
    expect(await createSelection(context).generateBySupplier(context.choices)).toBe(true)
    expect(api.post).toHaveBeenCalledTimes(2)
    const payloads = api.post.mock.calls.map((call) => (call as unknown as [string, any])[1])
    expect(payloads.map((p) => p.supplier)).toEqual(['Same Supplier', 'Another Supplier'])
    expect(payloads[0].items).toHaveLength(1)
    expect(payloads[0].items[0]).toMatchObject({
      material_id: 101,
      ordered_qty: 3132,
      material_qty: 6264,
      purchase_qty: 6264,
      tomy_po: 'SELECT-0; SELECT-1; SELECT-2',
      eta: '2027-02-26',
    })
    expect(payloads[1].items[0]).toMatchObject({ material_id: 102, ordered_qty: 3132, material_qty: 3132 })
  })
  it('appends one aggregated material row and retains every order and customer PO', async () => {
    const schedules = [1896, 402, 834].map((qty, i) => ({
      ...spin,
      qty,
      orderNo: `APPEND-${i}`,
      customerPO: `CUST-${i}`,
      eta: i === 2 ? '2027-03-01' : '2027-02-26',
    }))
    const { context, api, setItems } = harness(schedules, 'append')
    context.choices[0].material.category = '耗材'
    expect(await createSelection(context).confirmMaterials(context.choices)).toBe(true)
    expect(api.post).not.toHaveBeenCalled() // existing PO is still saved explicitly
    const updater = setItems.mock.calls[0][0] as (rows: unknown[]) => any[]
    const added = updater([])
    expect(added).toHaveLength(1)
    expect(added[0]).toMatchObject({
      ordered_qty: 3132,
      material_qty: 6264,
      purchase_qty: 6264,
      tomy_po: 'APPEND-0; APPEND-1; APPEND-2',
      notes: 'CUST PO CUST-0; CUST-1; CUST-2',
      eta: '2027-02-26',
    })
  })
  it('still creates separate orders when per-schedule splitting is explicitly selected', async () => {
    const schedules = [1896, 402, 834].map((qty, i) => ({ ...spin, qty, orderNo: `SEPARATE-${i}` }))
    const { context, api } = harness(schedules, 'separate')
    expect(await createSelection(context).generateBySupplier(context.choices)).toBe(true)
    expect(api.post).toHaveBeenCalledTimes(3)
    expect(api.post.mock.calls.map((call) => (call as unknown as [string, any])[1].items[0].ordered_qty)).toEqual([
      1896, 402, 834,
    ])
  })
  it('row-level material selection includes checked matching SKUs, but never unrelated or unchecked rows', () => {
    const schedules = [spin, { ...spin, orderNo: 'SPIN-2' }, { ...spin, orderNo: 'SPIN-3' }, tomy]
    const { context } = harness(schedules)
    expect(pickScheduleRows(context.schedRows[0], 0, context.schedRows, context.pickerSelKeys)).toEqual(
      schedules.slice(0, 3),
    )
    context.pickerSelKeys = ['1', '2', '3']
    expect(pickScheduleRows(context.schedRows[0], 0, context.schedRows, context.pickerSelKeys)).toEqual([
      schedules[0],
    ])
  })
  it('keeps a zero-quantity cancellation out of the positive group, its PO links and its ship date', async () => {
    const schedules = [
      { ...spin, qty: 100, orderNo: 'LIVE-1', eta: '2027-02-12' },
      { ...spin, qty: 0, orderNo: 'CANCELLED', eta: '2027-01-01' },
      { ...spin, qty: 20, orderNo: 'LIVE-2', eta: '2027-02-15' },
    ]
    const { context, api } = harness(schedules)
    const choices = context.materialGroups
    expect(choices.map((g: { quantity: number }) => g.quantity)).toEqual([120, 0])
    expect(pickScheduleRows(context.schedRows[0], 0, context.schedRows, context.pickerSelKeys)).toEqual([
      schedules[0],
      schedules[2],
    ])
    expect(pickScheduleRows(context.schedRows[1], 1, context.schedRows, context.pickerSelKeys)).toEqual([
      schedules[1],
    ])
    expect(await createSelection(context).generateBySupplier([context.choices[0]])).toBe(true)
    expect(api.post).toHaveBeenCalledTimes(1)
    const payload = (api.post.mock.calls[0] as unknown as [string, any])[1]
    expect(payload.items[0]).toMatchObject({ ordered_qty: 120, tomy_po: 'LIVE-1; LIVE-2', eta: '2027-02-12' })
  })
  it('normalizes Spin aliases while preserving legacy TOMY sources', () => {
    expect(purchaseScheduleCustomer({ customer: ' SPIN MASTER ' })).toBe('Spin Master')
    expect(purchaseScheduleCustomer({ source: 'spin' })).toBe('Spin Master')
    for (const source of [undefined, 'RRI', 'KIK', 'RRM'])
      expect(purchaseScheduleCustomer({ source })).toBe('TOMY')
    expect(purchaseMaterialBucket('Spin Master', 'S')).not.toBe(purchaseMaterialBucket('KIK', 'S'))
    expect(purchaseMaterialBucket('RRI', 'S', undefined, 'SPIN')).not.toBe(
      purchaseMaterialBucket('RRI', 'S', undefined, 'TOMY'),
    )
    expect(purchaseMaterialBucket('Spin Master', 'S')).toBe(
      purchaseMaterialBucket('spin', 'S', undefined, 'spin master'),
    )
  })
  it('uses linked order customer, or catalogue customer when the old order is absent from latest schedules', () => {
    expect(purchaseLineCustomers([{ product_code: fullCode, tomy_po: 'SPIN-1' }], [spin], products)).toEqual([
      'Spin Master',
    ])
    expect(purchaseLineCustomers([{ product_code: fullCode, tomy_po: 'OLD' }], [], products)).toEqual([
      'Spin Master',
    ])
    expect(purchaseLineCustomers([{ product_code: 'LEGACY' }], [], [{ code: 'LEGACY' }])).toEqual(['TOMY'])
    expect(purchaseLineCustomers([{ product_code: fullCode + ' / 47712A' }], [], products)).toEqual([
      'Spin Master',
      'TOMY',
    ])
    expect(purchaseLineCustomers([{ product_code: 'unknown' }], [], products)).toEqual([undefined])
  })
  it('refuses mixed or unidentified customers without guessing from the PO prefix', () => {
    expect(assertPurchaseCustomer(['SPIN', 'Spin Master'], ['spin master'])).toBe('Spin Master')
    expect(() => assertPurchaseCustomer(['Spin Master', 'TOMY'])).toThrow('不同客户')
    expect(() => assertPurchaseCustomer(['Spin Master'], ['TOMY'])).toThrow('客户不一致')
    expect(() => assertPurchaseCustomer(['TOMY'], [undefined])).toThrow('未能确认')
    expect(() => assertPurchaseCustomer(['TOMY'], ['Spin Master', 'TOMY'])).toThrow('包含不同客户')
  })
  it('generates two supplier orders for mixed customers and keeps same-customer rows together', async () => {
    const { context, api } = harness([spin, tomy, { ...spin, orderNo: 'SPIN-2', qty: 50 }])
    expect(await createSelection(context).generateBySupplier(context.choices)).toBe(true)
    expect(api.post).toHaveBeenCalledTimes(2)
    const payloads = api.post.mock.calls.map((call) => (call as unknown as [string, any])[1])
    expect(payloads.map((p) => p.po_no)).toEqual(['IRRIHS0405', 'IRRIHS0406'])
    expect(payloads[0].items).toHaveLength(1)
    expect(payloads[0].items[0]).toMatchObject({
      product_code: fullCode,
      ordered_qty: 150,
      material_qty: 300,
      purchase_qty: 303,
      tomy_po: 'SPIN-1; SPIN-2',
    })
    expect(payloads[1].items[0]).toMatchObject({
      product_code: '47712A',
      ordered_qty: 200,
      material_qty: 400,
      purchase_qty: 404,
    })
  })
  it('rounds half-integer usage products up when generating a supplier order', async () => {
    const { context, api } = harness([spin])
    context.choices[0].material = { ...context.choices[0].material, usage_qty: 0.145, category: '耗材' }
    expect(await createSelection(context).generateBySupplier(context.choices)).toBe(true)
    const payload = (api.post.mock.calls[0] as unknown as [string, any])[1]
    expect(payload.items[0]).toMatchObject({
      ordered_qty: 100,
      material_qty: 100 * 0.145,
      qty: 15,
      purchase_qty: 15,
    })
  })
  it('blocks cross-customer append before changing items or sending an API request', async () => {
    const { context, api, setItems, message } = harness([spin], 'append')
    context.items = [{ product_code: tomy.code, tomy_po: 'OLD-TOMY' }]
    expect(await createSelection(context).confirmMaterials(context.choices)).toBe(false)
    expect(setItems).not.toHaveBeenCalled()
    expect(api.post).not.toHaveBeenCalled()
    expect(message.warning).toHaveBeenCalledWith(expect.stringContaining('客户不一致'))
  })
  it('allows same-customer append even when its old schedule is no longer latest', async () => {
    const { context, setItems } = harness([spin], 'append')
    context.items = [{ product_code: spin.code, tomy_po: 'OLD-SPIN' }]
    expect(await createSelection(context).confirmMaterials(context.choices)).toBe(true)
    expect(setItems).toHaveBeenCalledTimes(1)
  })
  it('also separates material-library batches using catalogue customers', async () => {
    const { context, api } = harness()
    context.materialSelection = { mode: 'generate' }
    context.choices = context.choices.map((choice: any) => ({ ...choice, groupKey: undefined }))
    expect(await createSelection(context).generateBySupplier(context.choices)).toBe(true)
    expect(api.post).toHaveBeenCalledTimes(2)
  })
  it('refuses append when the existing customer cannot be recovered', async () => {
    const { context, setItems, message } = harness([spin], 'append')
    context.items = [{ product_code: 'unknown', tomy_po: 'OLD' }]
    expect(await createSelection(context).confirmMaterials(context.choices)).toBe(false)
    expect(setItems).not.toHaveBeenCalled()
    expect(message.warning).toHaveBeenCalledWith(expect.stringContaining('未能确认'))
  })
  it('prevents relinking one row into another customer order', () => {
    const target = { product_code: spin.code }
    const existing = { product_code: tomy.code, tomy_po: tomy.orderNo }
    expect(() => linkPurchaseLine(target, spin, [spin, tomy], [target, existing], 'IRRIHS0405', products)).toThrow(
      '客户不一致',
    )
  })
})

describe('new draft numbering after appending selected materials', () => {
  afterEach(() => vi.useRealTimers())
  function draft(source = 'Spin Master', currentNo = '', creating = true, customs = '') {
    const { context, ...rest } = harness([{ ...spin, source }], 'append')
    const fields: Record<string, string> = { supplier: '', po_no: currentNo }
    context.creating = creating
    context.rows = [
      { po_no: 'IRRIHS0500', merged_po_numbers: ['IRRIHS0503'] },
      { po_no: 'IRRMHS0075' },
      { po_no: '2026900202' },
    ]
    context.form = {
      getFieldValue: (key: string) => fields[key],
      setFieldValue: vi.fn((key: string, value: string) => {
        fields[key] = value
      }),
    }
    context.askWcode = vi.fn(() => 'HS')
    context.choices[0].material.customs_company = customs
    return { context, fields, ...rest }
  }

  it.each([
    ['Spin Master', '', 'IRRIHS0504', 'US$'],
    ['RRM', '', 'IRRMHS0076', 'US$'],
    ['RRM', '深圳市华胜益出口贸易有限公司', '2026900203', '¥'],
  ])(
    'fills a blank new PO using %s and %s, including consumed merged numbers',
    async (source, customs, expected, currency) => {
      vi.useFakeTimers({ toFake: ['Date'] })
      vi.setSystemTime(new Date('2026-12-05T03:00:00Z'))
      const { context, fields, setItems, api } = draft(source, '', true, customs)
      expect(await createSelection(context).confirmMaterials(context.choices)).toBe(true)
      expect(fields.po_no).toBe(expected)
      expect(fields.supplier).toBe('Same Supplier')
      expect(context.askWcode).toHaveBeenCalledTimes(currency === '¥' ? 0 : 1)
      expect(context.askPurchaseEntity).not.toHaveBeenCalled()
      expect(setItems.mock.calls[0][0]([])[0].currency).toBe(currency)
      expect(api.post).not.toHaveBeenCalled()
    },
  )

  it.each([
    [true, 'IRRIHS0888'],
    [false, 'IRRIHS0123'],
    [false, ''],
  ])('preserves an existing number or historical blank: %s %s', async (creating, number) => {
    const { context, fields } = draft('Spin Master', number, creating)
    expect(await createSelection(context).confirmMaterials(context.choices)).toBe(true)
    expect(fields.po_no).toBe(number)
    expect(context.askWcode).not.toHaveBeenCalled()
  })

  it('cancelling the workshop prompt leaves both materials and fields unchanged', async () => {
    const { context, fields, setItems } = draft()
    context.askWcode.mockReturnValue(null)
    expect(await createSelection(context).confirmMaterials(context.choices)).toBe(false)
    expect(fields).toEqual({ supplier: '', po_no: '' })
    expect(setItems).not.toHaveBeenCalled()
    expect(context.setSchedPickerOpen).not.toHaveBeenCalled()
  })

  it('does not allocate one number to mixed customs entities', async () => {
    const { context, fields, setItems } = draft()
    context.choices.push({
      ...context.choices[0],
      key: 'other',
      material: {
        ...context.choices[0].material,
        id: 2,
        customs_company: '华胜益',
      },
    })
    expect(await createSelection(context).confirmMaterials(context.choices)).toBe(false)
    expect(fields.po_no).toBe('')
    expect(context.askWcode).not.toHaveBeenCalled()
    expect(setItems).not.toHaveBeenCalled()
  })

  it.each([
    ['HD_INDUSTRY', 'IRRIHS0504', 'US$'],
    ['HD_GLOBAL', 'IRRMHS0076', 'US$'],
    ['HSY', '2026900203', '¥'],
  ])(
    'uses the explicitly selected library purchasing entity %s before the workshop',
    async (entity, expected, currency) => {
      vi.useFakeTimers({ toFake: ['Date'] })
      vi.setSystemTime(new Date('2026-12-05T03:00:00Z'))
      const { context, fields, setItems } = draft()
      context.choices[0].groupKey = undefined
      const sequence: string[] = []
      context.askPurchaseEntity = vi.fn(async () => {
        sequence.push('entity')
        return entity
      })
      context.askWcode = vi.fn(() => {
        sequence.push('workshop')
        return 'HS'
      })
      expect(await createSelection(context).confirmMaterials(context.choices)).toBe(true)
      expect(sequence).toEqual(entity === 'HSY' ? ['entity'] : ['entity', 'workshop'])
      expect(fields.po_no).toBe(expected)
      expect(setItems.mock.calls[0][0]([])[0].currency).toBe(currency)
    },
  )

  it('cancelling library entity selection does not prompt a workshop or change the draft', async () => {
    const { context, fields, setItems } = draft()
    context.choices[0].groupKey = undefined
    context.askPurchaseEntity = vi.fn(async () => null)
    expect(await createSelection(context).confirmMaterials(context.choices)).toBe(false)
    expect(context.askWcode).not.toHaveBeenCalled()
    expect(fields).toEqual({ supplier: '', po_no: '' })
    expect(setItems).not.toHaveBeenCalled()
  })

  it('library append to an existing numbered draft does not choose a new purchasing entity', async () => {
    const { context, fields } = draft('Spin Master', 'IRRMHS0088')
    context.choices[0].groupKey = undefined
    context.askPurchaseEntity = vi.fn()
    expect(await createSelection(context).confirmMaterials(context.choices)).toBe(true)
    expect(fields.po_no).toBe('IRRMHS0088')
    expect(context.askPurchaseEntity).not.toHaveBeenCalled()
    expect(context.askWcode).not.toHaveBeenCalled()
  })

  it('separates automatic HSY from global lines even for the same library supplier', async () => {
    const { context, api } = draft()
    context.materialSelection = { mode: 'generate' }
    context.choices[0].groupKey = undefined
    context.choices.push({
      ...context.choices[0],
      key: 'other',
      material: {
        ...context.choices[0].material,
        id: 2,
        customs_company: '华胜益',
      },
    })
    const sequence: string[] = []
    context.askPurchaseEntity = vi.fn(async () => {
      sequence.push('entity')
      return 'HD_GLOBAL'
    })
    context.confirmBatchOrder = vi.fn(async () => {
      sequence.push('workshop')
      return 'HS'
    })
    expect(await createSelection(context).confirmMaterials(context.choices)).toBe(true)
    expect(sequence).toEqual(['entity', 'workshop'])
    const orders = api.post.mock.calls.map((call) => (call as unknown as [string, any])[1])
    expect(orders).toHaveLength(2)
    expect(orders[0].po_no).toBe('IRRMHS0076')
    expect(orders[1].po_no).toMatch(/^\d{10}$/)
    expect(orders.map((o) => o.items[0].currency)).toEqual(['US$', '¥'])
    expect(context.askPurchaseEntity).toHaveBeenCalledWith(1)
    expect(context.confirmBatchOrder).toHaveBeenCalledWith(['Same Supplier'], 2, 2, 1)
  })

  it('routes HSY-only library batches without entity selection and retains confirmation', async () => {
    const { context, api } = draft('Spin Master', '', true, '深圳市华胜益出口贸易有限公司')
    context.choices[0].groupKey = undefined
    context.materialSelection = { mode: 'generate' }
    context.confirmBatchOrder.mockResolvedValue('')
    expect(await createSelection(context).confirmMaterials(context.choices)).toBe(true)
    expect(context.askPurchaseEntity).not.toHaveBeenCalled()
    expect(context.confirmBatchOrder).toHaveBeenCalledWith(['Same Supplier'], 1, 1, 1)
    expect(api.post).toHaveBeenCalledWith(
      '/purchase',
      expect.objectContaining({
        po_no: expect.stringMatching(/^\d{10}$/),
        items: [expect.objectContaining({ currency: '¥' })],
      }),
      expect.anything(),
    )
  })

  it('auto-numbers a new HSY library draft and protects existing USD drafts', async () => {
    for (const no of ['', 'IRRIHS0123']) {
      const { context, fields, setItems } = draft('Spin Master', no, true, '华胜益')
      context.choices[0].groupKey = undefined
      expect(await createSelection(context).confirmMaterials(context.choices)).toBe(!no)
      expect(context.askPurchaseEntity).not.toHaveBeenCalled()
      expect(context.askWcode).not.toHaveBeenCalled()
      if (no) expect(setItems).not.toHaveBeenCalled()
      else expect(fields.po_no).toMatch(/^\d{10}$/)
    }
  })

  it('automatically uses only quotes in the chosen currency for a new library PO', async () => {
    const { context, api } = draft()
    context.materialSelection = { mode: 'generate' }
    context.choices[0].groupKey = undefined
    context.askPurchaseEntity = vi.fn(async () => 'HD_GLOBAL')
    const material = context.choices[0].material
    const quote = {
      supplier: material.supplier,
      productCode: context.choices[0].productCode,
      matName: material.name_zh,
      spec: material.spec,
      minQty: 0,
    }
    const otherCurrency = { ...quote, currency: '¥', unitPrice: 84 }
    const check = async (quotes: unknown[], price: number) => {
      context.api.get = vi.fn(async () => ({ data: quotes }))
      expect(await createSelection(context).confirmMaterials(context.choices)).toBe(true)
      const payload = (api.post.mock.calls.at(-1) as unknown as [string, any])[1]
      expect(payload.items[0]).toMatchObject({ currency: 'US$', price })
    }
    await check([otherCurrency], 0)
    await check([{ ...quote, currency: 'USD', unitPrice: 12 }, otherCurrency], 12)
  })

  it('does not convert an unnumbered USD draft into HSY by appending a material', async () => {
    const { context, setItems, fields } = draft('Spin Master', '', true, '华胜益')
    context.choices[0].groupKey = undefined
    context.items = [{ product_code: spin.code, currency: 'US$', price: 2 }]
    expect(await createSelection(context).confirmMaterials(context.choices)).toBe(false)
    expect(fields.po_no).toBe('')
    expect(setItems).not.toHaveBeenCalled()
  })

  it('keeps the editor and reports one supplier after splitting one supplier into two schedule drafts', async () => {
    const { context, api, message } = draft()
    context.materialSelection.mode = 'generate'
    context.choices.push({
      ...context.choices[0],
      key: 'second',
      material: {
        ...context.choices[0].material,
        id: 2,
        customs_company: '华胜益',
      },
    })
    expect(await createSelection(context).confirmMaterials(context.choices)).toBe(true)
    expect(api.post).toHaveBeenCalledTimes(2)
    expect(context.setEditing).not.toHaveBeenCalled()
    expect(context.requestClosePurchase).toHaveBeenCalledOnce()
    expect(message.success).toHaveBeenCalledWith(expect.stringContaining('2 张 PO（1 个供应商'))
  })

  it('reserves the number of an unsaved HSY draft when ordering another batch', async () => {
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(new Date('2026-12-05T03:00:00Z'))
    const { context, api } = draft('Spin Master', '2026900203', true, '华胜益')
    context.choices[0].groupKey = undefined
    expect(await createSelection(context).generateBySupplier(context.choices)).toBe(true)
    expect(api.post).toHaveBeenCalledWith(
      '/purchase',
      expect.objectContaining({ po_no: '2026900204' }),
      expect.anything(),
    )
    expect(context.requestClosePurchase).not.toHaveBeenCalled()
  })

  it('splits a schedule supplier across different purchasing entities', async () => {
    const { context, api } = draft()
    context.materialSelection.mode = 'generate'
    context.choices.push({
      ...context.choices[0],
      key: 'second',
      material: {
        ...context.choices[0].material,
        id: 2,
        customs_company: '华胜益',
      },
    })
    expect(await createSelection(context).confirmMaterials(context.choices)).toBe(true)
    const orders = api.post.mock.calls.map((call) => (call as unknown as [string, any])[1])
    expect(orders).toHaveLength(2)
    expect(orders.map((o) => o.items[0].currency)).toEqual(['US$', '¥'])
    expect(context.askPurchaseEntity).not.toHaveBeenCalled()
  })

  it('cancelling entity selection for a library batch creates no orders', async () => {
    const { context, api } = draft()
    context.materialSelection = { mode: 'generate' }
    context.choices[0].groupKey = undefined
    context.askPurchaseEntity = vi.fn(async () => null)
    expect(await createSelection(context).confirmMaterials(context.choices)).toBe(false)
    expect(context.confirmBatchOrder).not.toHaveBeenCalled()
    expect(api.post).not.toHaveBeenCalled()
  })

  it('does not request a number when no material is selected', async () => {
    const { context } = draft()
    expect(await createSelection(context).confirmMaterials([])).toBe(false)
    expect(context.askWcode).not.toHaveBeenCalled()
  })
})
