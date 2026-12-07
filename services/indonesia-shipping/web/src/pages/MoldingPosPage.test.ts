import { expect, it, vi } from 'vitest'
import { createProduction, productionUnavailable } from '../features/molding/production'
it('allows creation only after loading and ignores an older list response after drafting', async () => {
  const pending: ((response: unknown) => void)[] = []
  const state = { loading: true, ready: false, rows: [] as string[] }
  const bindings = {
    loadRequest: { value: 0 },
    blobVersion: { value: '' },
    setLoading: (v: boolean) => {
      state.loading = v
    },
    setListReady: (v: boolean) => {
      state.ready = v
    },
    setRows: (v: string[]) => {
      state.rows = v
    },
    setDirty: vi.fn(),
    api: { get: () => new Promise((resolve) => pending.push(resolve)) },
  }
  const { load } = createProduction(bindings as any)
  const disabled = productionUnavailable
  const earlier = load(),
    latest = load()
  expect(disabled(state.loading, state.ready)).toBe(true)
  pending[1]({ data: [], headers: {} })
  await latest
  expect(disabled(state.loading, state.ready)).toBe(false)
  state.rows.push('local draft')
  pending[0]({ data: [], headers: {} })
  await earlier
  expect(state.rows).toEqual(['local draft'])
  expect(disabled(false, false)).toBe(true)
})

it('generates and saves separate factory/customer drafts without changing a historical workshop', async () => {
  const oldOrder = {
    no: 'OLD/A',
    workshop: '兴信A车间',
    category: '车缝',
    items: [{ moldId: 'X', qty: 3, unitPrice: 9 }],
  }
  let rows: any[] = [oldOrder]
  const moldings = [
    { moldId: 'X', moldName: 'X', workshop: '兴信B车间' },
    { moldId: 'Y', moldName: 'Y', workshop: '华康D' },
  ]
  const api = { get: vi.fn(async () => ({ data: { moldings } })), put: vi.fn(async () => ({ headers: {} })) }
  const render = () => {
    const bindings = {
      rows,
      setRows: (update: (value: any[]) => any[]) => {
        rows = update(rows)
      },
      pickerSel: [0, 1],
      schedRows: [
        { code: 'X', customer: 'A', qty: 3 },
        { code: 'X', customer: 'B', qty: 4 },
      ],
      fallbackFactory: '华兴',
      blobVersion: { value: 'previous' },
      api,
      message: { success: vi.fn(), warning: vi.fn(), error: vi.fn() },
      setDirty: vi.fn(),
      setPickerOpen: vi.fn(),
      setPickerSel: vi.fn(),
      setLoading: vi.fn(),
    }
    return createProduction(bindings as any)
  }
  await render().generateFromPicked()
  expect(rows.slice(0, 4).map((row) => [row.customer, row.workshop, row.items[0].qty])).toEqual([
    ['A', '华兴', 3],
    ['A', '华康D', 3],
    ['B', '华兴', 4],
    ['B', '华康D', 4],
  ])
  expect(new Set(rows.map((row) => row.no)).size).toBe(5)
  expect(rows[0].items[0].unitPrice).toBeUndefined()
  expect(rows[4]).toEqual(oldOrder)
  await render().saveAll()
  expect(api.put).toHaveBeenCalledWith('/molding-pos/blob', rows, {
    headers: { 'X-Expected-Version': 'previous' },
  })
})
