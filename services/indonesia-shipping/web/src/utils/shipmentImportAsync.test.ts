import { expect, it, vi } from 'vitest'
import { shallowReactive } from 'vue'
import { type ShipmentImportItem, type ShipmentImportRow } from './shipmentImport'
import { applyShipmentImport } from './shipmentImportApply'
import { effectScope } from 'vue'
import { useImportReview } from '../features/shipments/importReview'
function component(parsed: {
  rows: ShipmentImportRow[]
  warnings: string[]
  loadImages?: (rows: ShipmentImportRow[]) => Promise<void>
}) {
  const message = { warning: vi.fn(), success: vi.fn(), error: vi.fn() }
  const imageReview = { confirm: vi.fn() }
  const original = {
    id: 1,
    product_code: 'A',
    name_zh: '合成A',
    supplier: '合成供应商',
    image: 'original-local-image',
  }
  const props = shallowReactive({
    existing: [
      {
        material_id: 1,
        material_snapshot: original,
        outbound_id: 22,
        qty: 7,
        kg: 3,
        price: 5,
        currency: 'US$',
        cartons: 1,
      },
    ],
    materials: new Map([[1, original]]),
    onImport: vi.fn(() => true),
  })
  const api = {
    get: async (url: string) => ({
      data: url === '/dictionaries' ? { hs: [], suppliers: [], translations: [] } : [],
    }),
  }
  const review = effectScope().run(() =>
    useImportReview(props as any, async () => parsed as any, { api, message, modal: imageReview } as any),
  )!
  return {
    render: () => ({
      upload: { beforeUpload: review.read },
      modal: { onOk: review.confirm, open: review.rows !== null },
      table: { rowSelection: { onChange: review.selectRows } },
    }),
    review,
    message,
    imageReview,
    onImport: props.onImport,
    current: () => props,
    changeContext: () => {
      props.materials = new Map(props.materials)
    },
  }
}
const row = (code: string): ShipmentImportRow => ({
  key: code,
  sheet: '合成表',
  row: code.charCodeAt(0),
  imageCol: 5,
  selected: true,
  warnings: [],
  item: {
    material_snapshot: { product_code: code, name_zh: '合成' + code, supplier: '合成供应商' },
    qty: 111,
    price: 999,
    currency: '¥',
  },
})
const tick = () => new Promise((resolve) => setTimeout(resolve, 0))

it('actual upload, selection and confirm events read only selected images and retain the linked stock/PO basis', async () => {
  const images = vi.fn(async (rows: ShipmentImportRow[]) => {
    for (const selected of rows) {
      selected.item.material_snapshot.image = 'selected-image-' + selected.key
      selected.item._fileMaterialFields = [...(selected.item._fileMaterialFields || []), 'image']
    }
  })
  const fixture = component({ rows: ['A', 'B', 'C'].map(row), warnings: [], loadImages: images })
  const reading = fixture.render().upload.beforeUpload(new File([], 'synthetic.xlsx'))
  fixture.render()
  await reading
  let view = fixture.render()
  view.table.rowSelection.onChange(['A', 'C'])
  view = fixture.render()
  await view.modal.onOk()
  expect(images).toHaveBeenCalledOnce()
  expect(images.mock.calls[0][0].map((value) => value.key)).toEqual(['A', 'C'])
  const [imported, targets] = fixture.onImport.mock.calls[0] as unknown as [ShipmentImportItem[], number[]]
  expect(targets).toEqual([0, -1])
  const next = applyShipmentImport(fixture.current().existing, fixture.current().materials, imported, targets)
  expect(next[0]).toMatchObject({
    outbound_id: 22,
    qty: 7,
    kg: 3,
    price: 5,
    currency: 'US$',
    material_snapshot: { id: 1, image: 'selected-image-A' },
  })
  expect(next[1].material_snapshot?.image).toBe('selected-image-C')
  expect(fixture.render().modal.open).toBe(false)
})

it.each(['selection', 'materials'])(
  'an actual %s commit during deferred images prevents stale onImport',
  async (change) => {
    let finish!: () => void
    const fixture = component({
      rows: ['A', 'B'].map(row),
      warnings: [],
      loadImages: () =>
        new Promise<void>((resolve) => {
          finish = resolve
        }),
    })
    await fixture.render().upload.beforeUpload(new File([], 'synthetic.xlsx'))
    let view = fixture.render()
    const pending = view.modal.onOk()
    view = fixture.render()
    if (change === 'selection') view.table.rowSelection.onChange(['A'])
    else fixture.changeContext()
    fixture.render()
    finish()
    await pending
    expect(fixture.onImport).not.toHaveBeenCalled()
    expect(fixture.message.warning).toHaveBeenCalledWith(expect.stringContaining('重新核对'))
    expect(fixture.render().modal.open).toBe(true)
  },
)

it('a context change during the actual upload event cannot publish an old preview', async () => {
  const fixture = component({ rows: [row('A')], warnings: [] })
  const reading = fixture.render().upload.beforeUpload(new File([], 'synthetic.xlsx'))
  fixture.changeContext()
  fixture.render()
  await reading
  await tick()
  expect(fixture.render().modal.open).toBe(false)
  expect(fixture.message.warning).toHaveBeenCalledWith(expect.stringContaining('重新选择文件'))
})

it('image failure locations require explicit acknowledgement and a rejected parent import keeps an unchanged preview for retry', async () => {
  const source = row('A')
  const fixture = component({
    rows: [source],
    warnings: [],
    loadImages: async (rows) => {
      rows[0].warnings.push('图片读取失败')
    },
  })
  await fixture.render().upload.beforeUpload(new File([], 'synthetic.xlsx'))
  fixture.onImport.mockReturnValueOnce(false)
  let confirming = fixture.render().modal.onOk()
  await tick()
  expect(fixture.onImport).not.toHaveBeenCalled()
  expect(fixture.message.success).not.toHaveBeenCalled()
  const firstReview = fixture.imageReview.confirm.mock.calls[0][0]
  expect(firstReview.title).toBe('1 行图片需要核对')
  expect(JSON.stringify(firstReview.content)).toContain('合成表')
  expect(JSON.stringify(firstReview.content)).toContain('65')
  firstReview.onOk()
  await confirming
  expect(fixture.render().modal.open).toBe(true)
  expect(source.warnings).toEqual([])
  expect(fixture.message.success).not.toHaveBeenCalled()
  confirming = fixture.render().modal.onOk()
  await tick()
  fixture.imageReview.confirm.mock.calls[1][0].onOk()
  await confirming
  expect(fixture.message.success).toHaveBeenCalledOnce()
  expect(source.warnings).toEqual([])
})

it('cancelling persistent image review or changing targets while it is open cannot import partial content', async () => {
  const source = row('A')
  const fixture = component({
    rows: [source],
    warnings: [],
    loadImages: async (rows) => {
      rows[0].warnings.push('单张图片原始数据超过 32 MB')
    },
  })
  await fixture.render().upload.beforeUpload(new File([], 'synthetic.xlsx'))
  let confirming = fixture.render().modal.onOk()
  await tick()
  fixture.imageReview.confirm.mock.calls[0][0].onCancel()
  await confirming
  expect(fixture.onImport).not.toHaveBeenCalled()
  expect(fixture.render().modal.open).toBe(true)
  confirming = fixture.render().modal.onOk()
  await tick()
  fixture.changeContext()
  fixture.render()
  fixture.imageReview.confirm.mock.calls[1][0].onOk()
  await confirming
  expect(fixture.onImport).not.toHaveBeenCalled()
  expect(source.warnings).toEqual([])
  expect(fixture.message.warning).toHaveBeenCalledWith(expect.stringContaining('重新核对'))
})

it('keeps shared cartons together, pages to pending matches and rejects oversized batches', async () => {
  const rows = Array.from({length: 503}, (_, i) => row('N' + i))
  rows[499].item.carton_group = rows[500].item.carton_group = 'shared'
  rows[499].item.cartons = rows[500].item.cartons = 1
  rows[502] = row('A')
  const fixture = component({ rows, warnings: [] })
  const { review } = fixture
  const p = fixture.current()
  p.existing = [...p.existing, {...p.existing[0], outbound_id: 23, qty: 13}]
  await review.read(new File([], 'synthetic.xlsx'))
  expect(review.tooManySelected).toBe(true)
  await review.confirm()
  expect(fixture.onImport).not.toHaveBeenCalled()
  expect(review.batches.map(b => b.length)).toEqual([499, 4])
  review.selectBatch(1)
  expect(review.page).toBe(34)
  expect(review.targets).toEqual([-1, -1, -1, -2])
  expect(review.pendingCount).toBe(1)
  review.setPage(1)
  review.jumpPending()
  expect(review.page).toBe(34)
  review.chooseTarget('A', 1)
  expect(review.displayItem(review.selected[3]).qty).toBe(13)
  expect(review.preview.items?.map(item => item.outbound_id)).toEqual([22, undefined, undefined, undefined, 23])
  fixture.changeContext()
  expect(review.pendingCount).toBe(1)
  review.chooseTarget('A', 0)
  expect(review.displayItem(review.selected[3]).qty).toBe(7)
  await review.confirm()
  expect(fixture.onImport).toHaveBeenCalledWith(expect.any(Array), [-1,-1,-1,0], [undefined,undefined,undefined,0])
})

it('changing a manual target while images are pending cancels the stale import', async () => {
  let finish!: () => void
  const fixture = component({ rows: [row('A')], warnings: [], loadImages: () => new Promise(r => { finish = r }) })
  const p = fixture.current()
  p.existing = [...p.existing, { ...p.existing[0], outbound_id: 23 }]
  const { review } = fixture
  await review.read(new File([], 'synthetic.xlsx'))
  review.chooseTarget('A', 1)
  const pending = review.confirm()
  review.chooseTarget('A', 0)
  finish()
  await pending
  expect(fixture.onImport).not.toHaveBeenCalled()
  expect(review.targets).toEqual([0])
})
