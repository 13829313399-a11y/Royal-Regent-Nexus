// @vitest-environment jsdom
import { mount } from '@vue/test-utils'
import ShipmentLoadNotice from '../components/ShipmentLoadNotice.vue'
import { editorPolicy } from '../features/shipments/editorPolicy'
import { shipmentFixture } from '../../tests/fixtures/shipmentFlows'
import dayjs from 'dayjs'
import { expect, it, vi } from 'vitest'

// Run the real page handlers with deferred read requests; never call a server.

function deferred() {
  let resolve!: (value: any) => void, reject!: (error: Error) => void
  const promise = new Promise<any>((yes, no) => {
    resolve = yes
    reject = no
  })
  return { promise, resolve, reject }
}
function setup() {
  const detail = deferred(),
    metadata = deferred()
  const state = {
    dayjs,
    editorSession: { current: 0 },
    editorLoadState: { current: 'ready' },
    savePending: { current: null },
    unacknowledgedSave: { current: false },
    writtenMaterials: { current: new Map() },
    undoHistory: { current: ['previous shipment edit'] },
    setUndoCount: vi.fn(),
    setEditorLoad: vi.fn(),
    setCreating: vi.fn(),
    setEditing: vi.fn(),
    setItems: vi.fn(),
    setMatMap: vi.fn(),
    setDirtyMatIds: vi.fn(),
    setEditorDirty: vi.fn(),
    form: { resetFields: vi.fn(), setFieldsValue: vi.fn(), validateFields: vi.fn() },
    message: { error: vi.fn(), info: vi.fn() },
    sheetEditing: false,
    api: {
      get: vi.fn((url: string) => (url.startsWith('/shipments/') ? detail.promise : metadata.promise)),
      put: vi.fn(),
      post: vi.fn(),
    },
  }
  const context = shipmentFixture(state)

  const open = (id = 11) => context.openEdit({ id }) as Promise<void>
  const save = () => context.save() as Promise<boolean>
  return { state, detail, metadata, open, save }
}
const record = {
  id: 11,
  customer: 'RRI',
  rate: 0.93,
  ship_date: '2026-11-02',
  items: [{ material_id: 8, qty: 10, kg: 2 }],
}

it('pending detail or material requests cannot validate or save an empty editor', async () => {
  const f = setup(),
    pending = f.open()
  expect(f.state.editorLoadState.current).toBe('loading')
  expect(f.state.undoHistory.current).toEqual([])
  expect(await f.save()).toBe(false)
  f.detail.resolve({ data: record })
  await Promise.resolve()
  await Promise.resolve()
  expect(f.state.api.get).toHaveBeenLastCalledWith('/materials/by-ids', { params: { ids: '8' } })
  expect(await f.save()).toBe(false)
  expect(f.state.form.validateFields).not.toHaveBeenCalled()
  expect(f.state.api.put).not.toHaveBeenCalled()
  expect(f.state.api.post).not.toHaveBeenCalled()
  expect(f.state.setItems).toHaveBeenCalledTimes(1) // reset only
  f.metadata.resolve({ data: [{ id: 8, name_zh: '测试物料' }] })
  await pending
  expect(f.state.editorLoadState.current).toBe('ready')
  expect(f.state.setItems).toHaveBeenLastCalledWith(record.items, false)
  expect(f.state.form.setFieldsValue).toHaveBeenCalledWith(
    expect.objectContaining({ customer: 'RRI', ship_date: '2026-11-02' }),
  )
  expect(f.state.api.get.mock.calls.map((call) => call[0])).toEqual(['/shipments/11', '/materials/by-ids'])
})

it.each(['detail', 'metadata'])('failed %s remains blocked and can be retried without saving', async (failed) => {
  const f = setup(),
    pending = f.open()
  if (failed === 'detail') f.detail.reject(new Error('offline'))
  else {
    f.detail.resolve({ data: record })
    f.metadata.reject(new Error('offline'))
  }
  await pending
  expect(f.state.editorLoadState.current).toBe('error')
  expect(await f.save()).toBe(false)
  expect(f.state.api.put).not.toHaveBeenCalled()
  f.state.api.get.mockImplementation(async (url) => ({
    data: url.startsWith('/shipments/') ? record : [{ id: 8 }],
  }))
  await f.open()
  expect(f.state.editorLoadState.current).toBe('ready')
  expect(f.state.setItems).toHaveBeenLastCalledWith(record.items, false)
})

it.each([{}, { ...record, id: 99 }, { ...record, items: null }])(
  'malformed or wrong-shipment response does not become a savable empty record',
  async (data) => {
    const f = setup(),
      pending = f.open()
    f.detail.resolve({ data })
    await pending
    expect(f.state.editorLoadState.current).toBe('error')
    expect(f.state.form.setFieldsValue).not.toHaveBeenCalled()
    expect(await f.save()).toBe(false)
  },
)

it('missing master material blocks partial records instead of silently dropping columns', async () => {
  const f = setup(),
    pending = f.open()
  f.detail.resolve({ data: record })
  f.metadata.resolve({ data: [] })
  await pending
  expect(f.state.editorLoadState.current).toBe('error')
  expect(f.state.setItems).toHaveBeenCalledTimes(1)
  expect(await f.save()).toBe(false)
})

it('import-only records use saved snapshots and make no outbound or material lookup', async () => {
  const f = setup(),
    pending = f.open()
  const item = {
    material_id: 8,
    qty: 10,
    material_snapshot: JSON.stringify({ name_zh: '导入快照', hs_id: '001234' }),
  }
  f.detail.resolve({ data: { ...record, items: [item] } })
  await pending
  expect(f.state.api.get).toHaveBeenCalledTimes(1)
  expect(f.state.setItems).toHaveBeenLastCalledWith(
    [{ ...item, material_snapshot: { name_zh: '导入快照', hs_id: '001234' } }],
    false,
  )
  expect(f.state.editorLoadState.current).toBe('ready')
})

it('a legitimately empty saved shipment can finish loading', async () => {
  const f = setup(),
    pending = f.open()
  f.detail.resolve({ data: { ...record, items: [] } })
  await pending
  expect(f.state.editorLoadState.current).toBe('ready')
  expect(f.state.api.get).toHaveBeenCalledTimes(1)
})

it.each(['resolve', 'reject'])('closed editor ignores late detail %s', async (result) => {
  const f = setup(),
    pending = f.open()
  f.state.editorSession.current++
  if (result === 'resolve') f.detail.resolve({ data: record })
  else f.detail.reject(new Error('late'))
  await pending
  expect(f.state.form.setFieldsValue).not.toHaveBeenCalled()
  expect(f.state.setItems).toHaveBeenCalledTimes(1)
  expect(f.state.message.error).not.toHaveBeenCalled()
})

it('switching shipments ignores an old master-data response and keeps the new form', async () => {
  const f = setup(),
    old = f.open()
  f.detail.resolve({ data: record })
  await Promise.resolve()
  await Promise.resolve()
  f.state.api.get.mockImplementation(async () => ({ data: { ...record, id: 14, customer: 'RRM', items: [] } }))
  await f.open(14)
  f.metadata.resolve({ data: [{ id: 8 }] })
  await old
  expect(f.state.form.setFieldsValue).toHaveBeenCalledTimes(1)
  expect(f.state.form.setFieldsValue).toHaveBeenLastCalledWith(expect.objectContaining({ customer: 'RRM' }))
  expect(f.state.setItems).toHaveBeenLastCalledWith([], false)
  expect(f.state.editorLoadState.current).toBe('ready')
})

it.each(
  ['ready', 'loading', 'error'].flatMap((editorLoad) =>
    [false, true].map((sheetEditing) => ({ editorLoad, sheetEditing })),
  ),
)('header actions follow actual loading and quantity-validation state: %j', (state) => {
  const p = editorPolicy({ ...state, editorDirty: true })
  expect([p.checkDisabled, p.exportDisabled, p.discardDisabled, p.saveDisabled, p.saveBusy, p.inert]).toEqual([
    state.editorLoad !== 'ready' || state.sheetEditing,
    state.editorLoad !== 'ready' || state.sheetEditing,
    state.sheetEditing,
    state.editorLoad !== 'ready',
    state.sheetEditing,
    state.sheetEditing,
  ])
})

it('pending quantity validation blocks save before form validation or persistence', async () => {
  const f = setup()
  f.state.sheetEditing = true
  expect(await f.save()).toBe(false)
  expect(f.state.form.validateFields).not.toHaveBeenCalled()
  expect(f.state.api.put).not.toHaveBeenCalled()
  expect(f.state.api.post).not.toHaveBeenCalled()
})
it('loading and failure states offer status and retry controls', async () => {
  const view = mount(ShipmentLoadNotice, { props: { state: 'loading' } })
  expect(view.find('[role=status]').exists()).toBe(true)
  await view.setProps({ state: 'error' })
  expect(view.get('[role=alert]').text()).toContain('重新加载')
  await view.get('button').trigger('click')
  expect(view.emitted('retry')).toHaveLength(1)
  view.unmount()
})

it('undo restores a complete previous table edit and keeps later header edits', () => {
  const rawItems = [
    { material_id: -1, qty: 10, outbound_id: 4 },
    { material_id: 8, qty: 3, outbound_id: 5 },
  ]
  const baseMatMap = new Map([[-1, { hs_cn: '012345' }]])
  const dirtyMatIds = new Set<number>()
  const state = {
    Map,
    Set,
    structuredClone,
    latestUndoState: { current: { rawItems, baseMatMap, dirtyMatIds, editorDirty: false } },
    unacknowledgedSave: { current: false },
    writtenMaterials: { current: new Map() },
    undoHistory: { current: [] },
    formRevision: { current: 0 },
    customerRevision: { current: 0 },
    form: { getFieldValue: vi.fn(() => 'RRI'), setFieldsValue: vi.fn() },
    editorLoadState: { current: 'ready' },
    sheetWritePending: { current: false },
    saving: false,
    readOnly: false,
    setUndoCount: vi.fn(),
    setRawItems: vi.fn(),
    setMatMap: vi.fn(),
    setDirtyMatIds: vi.fn(),
    setEditorDirty: vi.fn(),
    setCartonSelection: vi.fn(),
  }
  const context = shipmentFixture(state)

  context.recordSheetUndo()
  const loadedMaterial = { hs_cn: '987654' }
  state.latestUndoState.current.baseMatMap = new Map([...baseMatMap, [8, loadedMaterial]])
  state.formRevision.current++
  state.customerRevision.current++
  state.form.getFieldValue.mockReturnValue('RRM')
  state.sheetWritePending.current = true
  context.undoSheetEdit()
  expect(state.setRawItems).not.toHaveBeenCalled()
  state.sheetWritePending.current = false
  state.readOnly = true
  context.undoSheetEdit()
  expect(state.setRawItems).not.toHaveBeenCalled()
  state.readOnly = false
  context.undoSheetEdit()
  expect(state.setRawItems).toHaveBeenCalledWith(rawItems)
  expect(state.setMatMap).toHaveBeenCalledWith(new Map([...baseMatMap, [8, loadedMaterial]]))
  expect(state.setDirtyMatIds).toHaveBeenCalledWith(dirtyMatIds)
  expect(state.setUndoCount).toHaveBeenLastCalledWith(0)
  expect(state.setEditorDirty).toHaveBeenCalledWith(true)
  expect(state.form.setFieldsValue).not.toHaveBeenCalled()
})
