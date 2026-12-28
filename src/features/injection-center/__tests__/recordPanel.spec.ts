import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, it, vi } from 'vitest'
import { http } from '@/lib/http'
import RecordPanel from '../RecordPanel.vue'
import type { Board, Line } from '../model'

vi.mock('@/lib/http', () => ({ http: { get: vi.fn() } }))
afterEach(() => vi.resetAllMocks())

const example: Line = {
  id: 'line-1',
  machine: '旧07',
  mold: 'MX-2406',
  tool: 'MX-2406',
  name: '外壳',
  bill: 'P-261213',
  sku: 'RR-8405',
  rank: 1,
  status: '已排',
  qty: 16000,
  done: 1900,
  left: 14100,
  target: 4600,
  source: '仓库原单',
  owner: 'huaxing',
  due: '2026-12-23',
}
function show(values: Partial<Line> = {}, slips: Board['shots'] = []) {
  const line = { ...example, ...values }
  const board: Board = {
    version: 55,
    factory: 'huaxing',
    actor: '测试',
    source: '',
    at: '',
    anchor: '',
    daysOff: [],
    releases: 54,
    shift: { day: '2026-12-17', shift: '白班' },
    rates: {},
    machines: [{ id: '旧07' }],
    rows: [line],
    shots: slips,
    shipments: [],
    tools: { 'MX-2406': { mold: 'MX-2406' } },
    labels: {},
    issues: [],
  }
  const action = vi.fn().mockResolvedValue(true)
  const w = mount(RecordPanel, {
    props: {
      line,
      board,
      tab: '详情',
      day: board.shift.day,
      shift: slips.length ? '' : '白班',
      entries: [],
      busy: false,
      action,
    },
  })
  const button = (label: string) => w.findAll('button').find((b) => b.text() === label)
  const click = async (label: string) => {
    await button(label)!.trigger('click')
    await flushPromises()
  }
  return { w, board, action, button, click }
}
const log = (version: number, stamp: string, status: string) => ({
  kind: 'status',
  actor: '测试排期员',
  version,
  stamp,
  details: { status },
})

it('默认只看当前状态，历史与原单按需互斥展开，排机复用同一版本的适配资料', async () => {
  const logs = [
    log(55, '2026-12-18T10:33:35', '恢复'),
    log(54, '2026-12-18T09:02:00', '待料'),
    log(50, '2026-12-17T08:04:00', '暂停'),
  ]
  vi.mocked(http.get).mockResolvedValue({
    data: { logs, candidates: [{ machine: '旧07', level: '可接', reasons: [] }] },
  })
  const { w, button, click, action } = show()
  expect(w.text()).toContain('2026-12-23')
  expect(w.text()).not.toMatch(/V55|测试排期员|仓库原单/)
  expect(button('暂停')).toBeUndefined()
  expect(button('排期记录')!.attributes('aria-expanded')).toBe('false')
  await click('资料来源与原单')
  expect(w.text()).toContain('仓库原单')
  expect(http.get).not.toHaveBeenCalled()
  await click('排期记录')
  expect(w.text()).not.toContain('仓库原单')
  expect(w.findAll('h4').map((h) => h.text())).toEqual(['2026-12-18', '2026-12-17'])
  expect(w.get('li').text()).toMatch(/10:33.*恢复排期.*测试排期员.*V55/)
  expect(w.text()).toContain('改为待料')
  await click('排期记录')
  expect(w.find('li').exists()).toBe(false)
  await click('排机')
  expect(w.get('[aria-label="目标机台"]').text()).toContain('旧07 · 可接')
  await click('详情')
  expect(button('排期记录')!.attributes('aria-expanded')).toBe('false')
  expect(http.get).toHaveBeenCalledTimes(1)
  expect(action).not.toHaveBeenCalled()
  w.unmount()
})

it('读取失败提供重试，换单时取消旧请求并丢弃晚到的回包', async () => {
  let finish!: (result: unknown) => void
  vi.mocked(http.get)
    .mockRejectedValueOnce(new Error('offline'))
    .mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finish = resolve
        }),
    )
    .mockResolvedValueOnce({ data: { logs: [], candidates: [] } })
  const { w, click, button } = show()
  await click('排期记录')
  expect(w.get('[role=alert]').text()).toContain('加载失败')
  expect(w.text()).not.toContain('暂无排期记录')
  await click('重试')
  expect(w.get('[role=status]').text()).toContain('正在读取')
  await w.setProps({ line: { ...example, id: 'line-2' } })
  expect(button('排期记录')!.attributes('aria-expanded')).toBe('false')
  expect(vi.mocked(http.get).mock.calls[1]?.[1]?.signal?.aborted).toBe(true)
  await click('排期记录')
  finish({ data: { logs: [log(55, '2026-12-18T10:33:00', '暂停')], candidates: [] } })
  await flushPromises()
  expect(http.get).toHaveBeenLastCalledWith(
    '/injection-center/huaxing/history/line-2',
    expect.anything(),
  )
  expect(w.text()).toContain('暂无排期记录')
  expect(w.text()).not.toContain('V55')
  w.unmount()
})

it('状态操作与只读记录分开，已排不重复恢复，待料可以恢复排期', async () => {
  const { w, button, click, action } = show()
  await click('调整状态')
  expect(button('恢复排期')).toBeUndefined()
  expect(button('标记生产中')).toBeUndefined()
  expect(action).not.toHaveBeenCalled()
  await click('待料')
  expect(action).toHaveBeenCalledWith('status', { ids: ['line-1'], status: '待料' })
  await w.setProps({ line: { ...example, status: '待料' } })
  expect(button('待料')).toBeUndefined()
  await click('恢复排期')
  expect(action).toHaveBeenLastCalledWith('status', { ids: ['line-1'], status: '恢复' })
  await w.setProps({ line: { ...example, locked: true } })
  expect(button('调整状态')).toBeUndefined()
  expect(button('暂停')).toBeUndefined()
  expect(button('排期记录')).toBeDefined()
  w.unmount()
})

it('待排和在制都不能手动开啤，在制只允许处理异常，外发和库存待核保留各自入口', async () => {
  const { w, button, click, action } = show({ machine: '', status: '待排' })
  await click('调整状态')
  expect(button('恢复排期')).toBeUndefined()
  expect(button('标记生产中')).toBeUndefined()
  await w.setProps({ line: { ...example, status: '生产中' }, busy: true })
  expect(button('标记生产中')).toBeUndefined()
  expect(button('恢复排期')).toBeUndefined()
  expect(button('暂停')!.attributes('disabled')).toBeDefined()
  await w.setProps({ line: { ...example, status: '外发' }, busy: false })
  expect(button('调整状态')).toBeUndefined()
  await w.setProps({ line: { ...example, status: '待核', inventoryReview: true } })
  expect(button('调整状态')).toBeUndefined()
  expect(button('确认需要生产')).toBeDefined()
  expect(action).not.toHaveBeenCalled()
  w.unmount()
})

it('外壳自动生产中时直接核对产量，选暂停才提交操作', async () => {
  const { w, button, click, action } = show({ status: '生产中' })
  expect(w.get('.ic-order-facts').text()).toContain('生产中')
  expect(w.text()).toContain('1,900')
  expect(w.text()).toContain('14,100')
  expect(button('排机')).toBeUndefined()
  expect(button('外发')).toBeUndefined()
  expect(button('编辑')).toBeUndefined()
  await click('核对产量')
  expect(w.text()).toContain('累计 1,900 啤')
  await click('详情')
  await click('调整状态')
  expect(button('标记生产中')).toBeUndefined()
  expect(button('恢复排期')).toBeUndefined()
  expect(action).not.toHaveBeenCalled()
  await click('暂停')
  expect(action).toHaveBeenCalledWith('status', { ids: ['line-1'], status: '暂停' })
  w.unmount()
})

it.each([
  [16000, '已完工'],
  [16200, '已完工'],
] as const)('完成 %i 啤后，详情与主表状态一致，只需核对产量，无需排机', async (done, status) => {
  const { w, button, click } = show({ done, left: example.qty - done })
  expect(w.get('.ic-order-facts').text()).toContain(status)
  expect(button('调整状态')).toBeUndefined()
  expect(button('排机')).toBeUndefined()
  expect(button('查看可接机台')).toBeUndefined()
  expect(button('补啤')).toBeDefined()
  expect(w.text()).not.toMatch(/待完工|超啤待核对|-200/)
  await click('核对产量')
  expect(w.text()).toContain('累计')
  expect(w.text()).not.toContain('剩余 -')
  w.unmount()
})

it('班产只填本班有效啤数，输入时预告累计足数，确认一次就提交', async () => {
  const { w, action, click } = show({ status: '生产中' })
  await click('核对产量')
  expect(w.text()).toContain('扣除废品')
  const input = w.get('input[type=number]')
  await input.setValue('14099')
  expect(w.get('.ic-slip-preview').text()).toContain('还欠 1 啤')
  await input.setValue('14100')
  expect(w.get('.ic-slip-preview').text()).toContain('自动完工')
  expect(action).not.toHaveBeenCalled()
  await click('确认班产 14100 啤')
  expect(action).toHaveBeenCalledTimes(1)
  expect(action).toHaveBeenCalledWith('progress', {
    entries: [expect.objectContaining({ id: example.id, qty: 14100, mode: 'total' })],
  })
  w.unmount()
})

it('按本厂所选班次区分未登记、待确认、明确报零和更正归零', async () => {
  const slip = {
    line: example.id,
    factory: example.owner,
    qty: 0,
    day: '2026-12-17',
    shift: '白班',
    stamp: '2026-12-17T19:50:00',
    actor: '登记员',
    note: '',
  }
  const { w, click, action } = show({ status: '生产中' }, [
    { ...slip, id: '1' },
    { ...slip, id: '2', shift: '夜班', qty: 100 },
    { ...slip, id: '3', shift: '夜班', qty: -100 },
    { ...slip, id: '4', day: '2026-12-16', factory: 'huakang-a', qty: 300 },
  ])
  await click('核对产量')
  expect(w.text()).toContain('本厂本班已登 0 啤')
  await w.get('select').setValue('夜班')
  expect(w.text()).toContain('本厂本班已登 0 啤')
  await w.get('input[type=date]').setValue('2026-12-16')
  expect(w.text()).toContain('本厂本班尚未登记')
  expect(w.text()).not.toMatch(/本厂本班已登/)
  await w.setProps({
    entries: [{ id: example.id, day: '2026-12-16', shift: '夜班', qty: 0, note: '' }],
  })
  expect(w.text()).toContain('本厂本班产量待确认')
  await w.get('select').setValue('白班')
  expect(w.text()).toContain('本厂本班尚未登记')
  expect(w.text()).not.toMatch(/本厂本班已登/)
  expect(action).not.toHaveBeenCalled()
  w.unmount()
})

it('从完工记录核对最后一笔或手选旧班次，标题、累计和写入的班次一致', async () => {
  const { w, action, click } = show({ status: '已完工', done: 16000, left: 0 }, [
    {
      line: example.id,
      factory: example.owner,
      id: '1',
      qty: 1900,
      day: '2026-12-12',
      shift: '白班',
      stamp: '2026-12-14T10:05:00',
      actor: '登记员',
      note: '',
    },
    {
      line: example.id,
      factory: example.owner,
      id: '2',
      qty: 14100,
      day: '2026-12-16',
      shift: '夜班',
      stamp: '2026-12-17T12:05:00',
      actor: '登记员',
      note: '',
    },
  ])
  await click('核对产量')
  expect(w.text()).toContain('补登或更正 · 2026-12-16 夜班')
  expect(w.text()).toContain('本厂本班已登 14,100 啤')
  await w.get('input[type=date]').setValue('2026-12-12')
  await w.get('select').setValue('白班')
  expect(w.text()).toContain('补登或更正 · 2026-12-12 白班')
  expect(w.text()).toContain('本厂本班已登 1,900 啤')
  await w.get('input[type=number]').setValue('1700')
  const result = w.get('.ic-slip-preview').text()
  expect(result).toContain('2026-12-12 白班')
  expect(result).toContain('恢复欠数 200 啤')
  await click('确认班产 1700 啤')
  expect(action).toHaveBeenCalledWith('progress', {
    entries: [expect.objectContaining({ day: '2026-12-12', shift: '白班', qty: 1700 })],
  })
  w.unmount()
})

it('在完工原单补啤，选择仓库原因和净补啤数，继承原交期，不复制整单数量', async () => {
  const { w, action, click, button } = show({ status: '已完工', done: 16200, left: -200 })
  await click('补啤')
  const submit = button('登记并试排')!
  expect(submit.attributes('disabled')).toBeDefined()
  await click('少件')
  const qty = w.get('input[type=number]')
  for (const value of ['0', '1.5', '-1', '1000000001']) {
    await qty.setValue(value)
    expect(submit.attributes('disabled')).toBeDefined()
  }
  await qty.setValue('30')
  expect(submit.attributes('disabled')).toBeUndefined()
  expect(action).not.toHaveBeenCalled()
  await click('登记并试排')
  expect(action).toHaveBeenCalledWith('supplement', {
    id: example.id,
    reason: '少件',
    qty: 30,
    due: example.due,
  })
  w.unmount()
})

it.each([{ supplementOf: 'original' }, { loan: 'ref', owner: 'huadeng' }])(
  '补啤或承接明细不再派生新的补啤',
  (fields) => {
    const { w, button } = show({ status: '已完工', done: 16000, left: 0, ...fields })
    expect(button('补啤')).toBeUndefined()
    w.unmount()
  },
)
