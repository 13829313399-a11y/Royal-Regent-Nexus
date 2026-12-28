// @vitest-environment jsdom
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, it, vi } from 'vitest'
import { api } from '../api/client'
import * as authProvider from '../auth/useAuth'
import { DetailView } from '../features/schedules/SchedulesDetails'
import { trackingQuantity } from '../features/schedules/poTracking'
import { createActionGuard } from '../layouts/blockReadOnlyAction'
import SchedulePoTrackingDrawer from './SchedulePoTrackingDrawer.vue'

const selection = { orderNo: '0001', code: '123/456/789', source: 'RRM' }
const summary = {
  schedule_id: 8,
  customer: '示例客户',
  order_no: selection.orderNo,
  code: selection.code,
  source: selection.source,
  product_name: '示例产品',
  as_of: '2026-10-06T12:30:00Z',
  materials: [],
  material_count: 0,
  purchase_order_count: 0,
  completed_count: 0,
  review_count: 0,
  outstanding_count: 0,
}
const item = {
  po_item_id: 71,
  po_id: 7,
  po_no: 'IRRM-1',
  source_po_no: 'IRRM-0',
  material_name: '测试物料',
  unit: 'KGM',
  supplier: '示例供应商',
  purchase_qty: null,
  received_qty: null,
  remaining_qty: null,
  status: 'review',
  reference_totals: { purchase_qty: 2500, received_qty: 950, received_spare_qty: 25, outbound_qty: 880 },
  issues: ['未分配', '未分配'],
  records: [],
}
let unmount: (() => void) | undefined
afterEach(() => {
  unmount?.()
  unmount = undefined
  document.body.innerHTML = ''
  vi.restoreAllMocks()
})
function open() {
  const view = mount(SchedulePoTrackingDrawer, {
    props: { scheduleId: 8, selection },
    attachTo: document.body,
  })
  unmount = () => view.unmount()
  return view
}
function deferred() {
  let resolve!: (response: unknown) => void, reject!: (error: unknown) => void
  const promise = new Promise<any>((ok, fail) => {
    resolve = ok
    reject = fail
  })
  return { promise, resolve, reject }
}
function button(label: string) {
  const target = [...document.querySelectorAll('button')].find(
    (el) => el.textContent?.trim() === label || el.getAttribute('aria-label') === label,
  )
  expect(target, label).toBeDefined()
  return target!
}

function readOnlyAuth() {
  const auth = authProvider.createShippingAuth()
  auth.session.value = {
    token: 'fixture',
    nexus: true,
    identity: 'READER',
    factoryId: 'test',
    displayName: '示例用户',
    userbqrpower: '111111111',
    usereditpower: '000000000',
  }
  vi.spyOn(authProvider, 'useAuth').mockReturnValue(auth)
  return auth
}

it.each(['purchase', 'outbound', 'shipments'] as const)(
  '失去 %s 读取权限后收起追踪、取消旧请求并隐藏入口',
  async (scope) => {
    const auth = readOnlyAuth()
    const pending = deferred()
    const get = vi
      .spyOn(api, 'get')
      .mockImplementation(async (url) => (url.endsWith('/po-tracking') ? pending.promise : { data: [] }))
    const view = mount(DetailView, {
      props: { detail: { id: 8, raw_rows: JSON.stringify([selection]) } },
      attachTo: document.body,
    })
    unmount = () => view.unmount()
    await flushPromises()
    button('查看 0001 的物料走货进度').click()
    await flushPromises()
    expect(document.querySelector('[role=dialog]')).not.toBeNull()
    const pos = { purchase: 4, outbound: 7, shipments: 8 }[scope]
    const bits = '111111111'.split('')
    bits[pos] = '0'
    auth.session.value = { ...auth.session.value!, userbqrpower: bits.join('') }
    await flushPromises()
    expect(get.mock.calls.find(([url]) => url.endsWith('/po-tracking'))?.[1]?.signal?.aborted).toBe(true)
    pending.resolve({ data: summary })
    await flushPromises()
    expect(document.querySelector('[role=dialog]')).toBeNull()
    expect(document.querySelector('[aria-label$="的物料走货进度"]')).toBeNull()
    expect(document.body.textContent).not.toContain('示例产品')
    expect(document.body.textContent).toContain('0001')
  },
)

it('只读排期的订单 PO 按原始编号、完整复合货号与来源读取，本次查询不写入', async () => {
  readOnlyAuth()
  const get = vi
    .spyOn(api, 'get')
    .mockImplementation(async (url) => ({ data: url.endsWith('/po-tracking') ? summary : [] }) as any)
  const guard = createActionGuard(() => ({ readOnly: true, nexus: true, path: '/schedules' }))
  document.addEventListener('click', guard, true)
  try {
    const rows = [selection, { ...selection, orderNo: '无货号', code: ' ' }, { ...selection, orderNo: '' }]
    const view = mount(DetailView, {
      props: {
        detail: {
          id: 8,
          raw_rows: JSON.stringify(rows),
          diff_from_prev: JSON.stringify({ added: [selection], removed: [selection] }),
        },
      },
      attachTo: document.body,
    })
    unmount = () => view.unmount()
    await flushPromises()
    expect(document.querySelectorAll('[aria-label$="的物料走货进度"]')).toHaveLength(1)
    const trigger = button('查看 0001 的物料走货进度')
    trigger.focus()
    trigger.click()
    await flushPromises()
    expect(get).toHaveBeenCalledWith(
      '/schedules/8/po-tracking',
      expect.objectContaining({
        params: { order_no: '0001', code: '123/456/789', source: 'RRM' },
        skipErrorToast: true,
      }),
    )
    expect(document.body.textContent).toContain('尚无可关联的采购物料')
    button('关闭').click()
    await flushPromises()
    expect(document.querySelector('[role=dialog]')).toBeNull()
    for (const [tab, visible] of [
      ['未下单', true],
      ['新增', true],
      ['删除', false],
    ] as const) {
      const target = [...document.querySelectorAll<HTMLElement>('[role=tab]')].find((el) =>
        el.textContent?.includes(tab),
      )
      expect(target).toBeDefined()
      target!.dispatchEvent(new MouseEvent('mousedown', { bubbles: true, button: 0 }))
      target!.click()
      await flushPromises()
      expect(target!.getAttribute('aria-selected')).toBe('true')
      expect(
        !!document.querySelector('[role=tabpanel][data-state=active] [aria-label$="的物料走货进度"]'),
      ).toBe(visible)
    }
  } finally {
    document.removeEventListener('click', guard, true)
  }
})

it.each(['success', 'failure'])('切换订单丢弃上一笔迟到的 %s', async (mode) => {
  const old = deferred(),
    next = deferred()
  const get = vi.spyOn(api, 'get').mockReturnValueOnce(old.promise).mockReturnValueOnce(next.promise)
  const view = open()
  await view.setProps({ selection: { ...selection, orderNo: '0002' } })
  expect(get.mock.calls[0][1]?.signal?.aborted).toBe(true)
  if (mode === 'success') old.resolve({ data: { ...summary, product_name: '旧产品' } })
  else old.reject(new Error('旧请求失败'))
  await flushPromises()
  expect(document.body.textContent).not.toMatch(/旧产品|旧请求失败/)
  expect(document.querySelector('[role=status]')?.textContent).toContain('正在读取')
  next.resolve({ data: { ...summary, order_no: '0002', product_name: '新产品' } })
  await flushPromises()
  expect(document.body.textContent).toContain('新产品')
})

it('关闭抽屉取消在途请求，重新打开时不泄露上次内容', async () => {
  const old = deferred()
  const get = vi.spyOn(api, 'get').mockReturnValueOnce(old.promise)
  const view = open()
  await view.setProps({ selection: null })
  expect(get.mock.calls[0][1]?.signal?.aborted).toBe(true)
  old.resolve({ data: summary })
  await flushPromises()
  expect(document.body.textContent).not.toContain('示例产品')
  expect(get).toHaveBeenCalledTimes(1)
})

it('读取失败不伪造数量，重新加载可恢复', async () => {
  const get = vi
    .spyOn(api, 'get')
    .mockRejectedValueOnce({ response: { data: { error: '排期已变动，请刷新' } } })
    .mockResolvedValueOnce({ data: summary })
  open()
  await flushPromises()
  expect(document.body.textContent).toContain('排期已变动，请刷新')
  expect(document.body.textContent).not.toContain('物料 0 项')
  button('重新加载').click()
  await flushPromises()
  expect(get).toHaveBeenCalledTimes(2)
  expect(document.body.textContent).toContain('物料 0 项')
  expect(document.body.textContent).toContain('手动标记已下单不会建立数量关联')
})

it('采购明细累计仅用于数量未分配时的参考，展开可核对货柜状态、正品、备品与计入口径', async () => {
  const records = ['draft', 'loaded', 'shipped', 'arrived'].map((status, i) => ({
    shipment_item_id: i + 1,
    shipment_id: 31 + i,
    container_no: 'TEST-' + i,
    status,
    counted: i === 1 || i === 2,
    outbound_id: 20 + i,
    ship_date: '2026-11-21T00:00:00Z',
    qty: 10.1256,
    unit: 'KGM',
    regular_qty: 10,
    spare_qty: 0.1256,
    issues: i === 3 ? ['货柜数待核对'] : [],
  }))
  const materials = [
    { ...item, records },
    {
      ...item,
      po_item_id: 72,
      material_name: '已分配',
      purchase_qty: 100,
      received_qty: 0,
      status: 'partial',
      issues: [],
    },
    { ...item, po_item_id: 73, material_name: '空值', reference_totals: { purchase_qty: 0 } },
  ]
  vi.spyOn(api, 'get').mockResolvedValue({
    data: { ...summary, materials, material_count: 3, review_count: 2 },
  })
  open()
  await flushPromises()
  const rows = document.querySelectorAll('tbody tr')
  expect(rows[0].textContent).toContain('采购明细合计 2,500')
  expect(rows[0].textContent).toContain('另有备品 25')
  expect(rows[1].textContent).not.toContain('采购明细合计')
  expect(rows[2].textContent).toContain('采购明细合计 0')
  expect(rows[2].querySelectorAll('td')[4].textContent?.trim()).toBe('—')
  button('测试物料').click()
  await flushPromises()
  expect(document.querySelectorAll('li')).toHaveLength(1)
  for (const label of [
    '草稿，未计入',
    '计入待出运',
    '计入已走货',
    '货柜数待核对',
    'OUT-20',
    '2026-11-21',
    '10.1256 千克',
    '880 千克',
  ])
    expect(document.body.textContent).toContain(label)
  button('刷新').click()
  await flushPromises()
  expect(button('测试物料').getAttribute('aria-expanded')).toBe('false')
  expect(document.body.textContent).not.toContain('OUT-20')
})

it('未知、真实零和小数数量分别列示', () => {
  expect([null, undefined, 0, 1500, 0.1256].map(trackingQuantity)).toEqual(['—', '—', '0', '1,500', '0.1256'])
})
