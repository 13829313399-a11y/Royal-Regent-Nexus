// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { api } from '../api/client'
import { toast } from '../components/ui/toast'
import { orderPrompt } from '../features/orders/prompts'
import { usePurchaseWorkspace } from '../features/purchase/PurchaseView'
import { ordersForExport } from '../features/purchase/PurchaseDomain'

let vm: ReturnType<typeof usePurchaseWorkspace>
let unmount: () => void
function pending<T>() {
  let resolve!: (value: T) => void
  const promise = new Promise<T>((done) => {
    resolve = done
  })
  return { promise, resolve }
}
beforeEach(async () => {
  vi.spyOn(api, 'get').mockResolvedValue({ data: [] })
  vi.spyOn(orderPrompt, 'confirm').mockImplementation(() => {})
  const view = mount(
    defineComponent({
      setup() {
        vm = usePurchaseWorkspace()
        return () => null
      },
    }),
  )
  unmount = () => view.unmount()
  await flushPromises()
})
afterEach(() => {
  unmount()
  vi.restoreAllMocks()
})

describe('purchase draft protection', () => {
  it('closes unchanged and reverted drafts, and keeps edits until explicit discard', () => {
    vm.value.openCreate()
    vm.value.form.setFieldValue('notes', 'draft')
    vm.value.requestClosePurchase()
    const confirm = vi.mocked(orderPrompt.confirm)
    expect(confirm).toHaveBeenCalledTimes(1)
    expect(vm.value.creating).toBe(true)
    confirm.mock.calls[0][0].onCancel?.()
    vm.value.form.setFieldValue('notes', '')
    vm.value.requestClosePurchase()
    expect(vm.value.editing).toBeNull()
    expect(confirm).toHaveBeenCalledTimes(1)
    vm.value.openCreate()
    vm.value.addItem()
    vm.value.requestClosePurchase()
    expect(confirm).toHaveBeenCalledTimes(2)
    confirm.mock.calls[1][0].onOk?.()
    expect(vm.value.editing).toBeNull()
  })

  it('prevents closing or saving twice during a write and updates the snapshot only on success', async () => {
    const response = pending<any>()
    const post = vi.spyOn(api, 'post').mockReturnValue(response.promise)
    vm.value.openCreate()
    vm.value.form.setFieldValue('po_no', 'IRRIHS0501')
    const save = vm.value.save()
    await vm.value.save()
    vm.value.requestClosePurchase()
    expect(vm.value.creating).toBe(true)
    expect(vm.value.saving).toBe(true)
    response.resolve({ data: { id: 7 } })
    await save
    expect(post).toHaveBeenCalledTimes(1)
    expect(vm.value.editing?.id).toBe(7)
    vm.value.requestClosePurchase()
    expect(vm.value.editing).toBeNull()
    post.mockRejectedValueOnce(new Error('test failure'))
    vm.value.openCreate()
    vm.value.form.setFieldValue('po_no', 'IRRIHS0502')
    await vm.value.save()
    vm.value.requestClosePurchase()
    expect(orderPrompt.confirm).toHaveBeenCalledTimes(1)
    expect(vm.value.creating).toBe(true)
  })

  it('ignores late detail and quote responses after the active purchase changes', async () => {
    const original = pending<any>()
    vi.mocked(api.get).mockReturnValueOnce(original.promise)
    const load = vm.value.openEdit({ id: 2 })
    expect(vm.value.opening).toBe(true)
    vm.value.requestClosePurchase()
    vm.value.openCreate()
    original.resolve({ data: { id: 2, po_no: 'IRRIHK0021', items: [{ price: 9 }] } })
    await load
    expect(vm.value.creating).toBe(true)
    expect(vm.value.items).toEqual([])
    vm.value.form.setFieldValue('supplier', 'S')
    vm.value.addItem()
    const response = pending<any>()
    vi.mocked(api.get).mockReturnValueOnce(response.promise)
    const quotes = vm.value.applyQuotes()
    vm.value.requestClosePurchase()
    vi.mocked(orderPrompt.confirm).mock.calls[0][0].onOk?.()
    vm.value.openCreate()
    response.resolve({ data: [] })
    await quotes
    expect(vm.value.items).toEqual([])
  })
})

it('only repairs unpriced HSY rows or rows matched to a CNY quote', async () => {
  const lines = ['A', 'B', 'C'].map((material_name, price) => ({
    material_name,
    price,
    qty: 10,
    purchase_qty: 10,
    currency: 'US$',
    spec: 'S',
  }))
  const order = { id: 7, supplier: 'S', po_no: '2026900219', items: lines }
  vi.mocked(api.get).mockResolvedValueOnce({ data: order })
  await vm.value.openEdit(order)
  const quote = { supplier: 'S', spec: 'S', productCode: '共用', minQty: 1, currency: '¥', unitPrice: 0.07 }
  vi.mocked(api.get).mockResolvedValueOnce({
    data: [
      { ...quote, matName: 'A' },
      { ...quote, matName: 'B' },
      { ...quote, matName: 'C', currency: 'USD' },
    ],
  })
  await vm.value.applyQuotes()
  expect(vm.value.items.map(({ currency, price }) => [currency, price])).toEqual([
    ['¥', 0.07],
    ['¥', 0.07],
    ['US$', 2],
  ])
  const put = vi.spyOn(api, 'put').mockResolvedValue({ data: {} })
  await vm.value.save()
  expect(put).not.toHaveBeenCalled()
  const fail = vi.spyOn(toast, 'error')
  await vm.value.printContract()
  expect(fail).toHaveBeenCalledWith(expect.stringContaining('未核对的外币单价'))
})

it('requires explicit proof for an HSY currency correction and keeps unrelated edits dirty', async () => {
  const line = {
    id: 25,
    material_id: 12,
    material_name: 'Bolt',
    qty: 10,
    purchase_qty: 10,
    price: 5,
    currency: 'US$',
  }
  const order = { id: 7, supplier: 'S', po_no: '2026900219', items: [line] }
  const mat = { id: 12, name_zh: 'Bolt', customs_company: '华胜益' }
  vi.mocked(api.get).mockImplementation(
    async (path) => ({ data: path === '/purchase/7' ? order : path === '/materials/by-ids' ? [mat] : [] }) as any,
  )
  const patch = vi.spyOn(api, 'patch').mockResolvedValue({ data: {} })
  await vm.value.openEdit(order)
  vm.value.form.setFieldValue('notes', 'unrelated')
  await vm.value.correctHsyNumber()
  const confirm = vi.mocked(orderPrompt.confirm).mock.calls.at(-1)![0]
  expect(confirm.okText).toContain('确认原单价为人民币')
  expect(patch).not.toHaveBeenCalled()
  await confirm.onOk?.()
  expect(patch).toHaveBeenCalledWith('/purchase/7', {
    expected_po_no: order.po_no,
    po_no: order.po_no,
    confirmed_hsy_prices: [{ id: 25, price: 5, currency: 'US$' }],
  })
  expect(vm.value.items[0].currency).toBe('¥')
  vm.value.requestClosePurchase()
  expect(vi.mocked(orderPrompt.confirm).mock.calls.at(-1)![0].title).toContain('尚未保存')
})

it('sorts PO numbers naturally without reordering the live list and aborts a changed export', async () => {
  const orders = ['PO10', '', 'PO2', 'PO3', 'PO5', 'PO4', 'PO7', 'PO6'].map((po_no, id) => ({
    po_no,
    id,
    order_date: new Date().toISOString(),
  }))
  expect(ordersForExport(orders).map((o) => o.po_no)).toEqual([
    'PO2',
    'PO3',
    'PO4',
    'PO5',
    'PO6',
    'PO7',
    'PO10',
    '',
  ])
  expect(orders[0].po_no).toBe('PO10')
  const paths: string[] = []
  vi.mocked(api.get).mockImplementation(async (path) => {
    if (path === '/purchase') return { data: orders } as any
    if (path === '/purchase/items') return { data: [] } as any
    paths.push(path)
    const id = Number(path.split('/').pop())
    return { data: { ...orders[id], items: [], po_no: id === 0 ? 'CHANGED' : orders[id].po_no } } as any
  })
  const fail = vi.spyOn(toast, 'error')
  await vm.value.load()
  await vm.value.exportContractsByEntity()
  expect(paths).toEqual([2, 3, 5, 4, 7, 6, 0, 1].map((i) => '/purchase/' + i))
  expect(fail).toHaveBeenCalledWith(expect.stringContaining('单号已变化'))
  expect(vm.value.filtered[0].po_no).toBe('PO10')
})
