import { flushPromises, mount, RouterLinkStub } from '@vue/test-utils'
import { afterEach, expect, it, vi } from 'vitest'
import { http } from '@/lib/http'
import ReadOnlySchedule from '../ReadOnlySchedule.vue'

vi.mock('@/lib/http', () => ({ http: { get: vi.fn() } }))
afterEach(() => vi.resetAllMocks())

const board = {
  factory: 'huaxing', actor: 'ship-test', version: 23, releases: 19,
  rows: [
    { id: 'A', bill: 'HX-201', sku: 'A-562', mold: 'K708', name: '轴套', machine: 'C02',
      done: 250, qty: 500, left: 250, price: 0.4325, value: 108.125, status: '已排',
      slot: { stock: '2027-01-05T08:00:00' } },
    { id: 'B', bill: 'HX-202', sku: 'P-31', mold: 'K742', name: '挡板', machine: 'C06',
      done: 150, qty: 120, left: -30, price: null, value: null, status: '已排' },
  ],
  shots: [{ id: '1', line: 'A', day: '2026-12-30', shift: '白班', qty: 250 }],
}

async function render(changes = {}) {
  vi.mocked(http.get).mockResolvedValueOnce({ data: { ...board, ...changes } })
  const wrapper = mount(ReadOnlySchedule, {
    props: { factory: 'huaxing', userId: 'ship-test', userName: '船务示例' },
    global: { stubs: { RouterLink: RouterLinkStub } },
  })
  await flushPromises()
  return wrapper
}

it('按本厂查单、看班产与金额，保留负欠数和服务端小数，只发送查询', async () => {
  const view = await render()
  expect(http.get).toHaveBeenCalledExactlyOnceWith('/injection-center/huaxing/board')
  expect(view.text()).toContain('2027-01-05 08:00')
  expect(view.text()).toContain('-30')
  expect(view.text()).toContain('0.4325')
  expect(view.text()).toContain('108.125')
  expect(view.text()).not.toMatch(/导入|导出|保存|确认发布/)
  const input = view.get('input[type=search]')
  await input.setValue('a-562')
  expect(view.text()).not.toContain('HX-202')
  await view.get('button[aria-expanded]').trigger('click')
  expect(view.text()).toContain('白班 · 250 啤')
  await input.setValue('')
  await view.get('select').setValue('已完工')
  expect(view.text()).not.toContain('白班')
  expect(view.text()).not.toContain('HX-201')
  expect(view.text()).toContain('HX-202')
  expect(http.get).toHaveBeenCalledTimes(1)
  view.unmount()
})

it.each([{ factory: 'huakang-a' }, { actor: 'other-user' }])('拒绝与当前厂区或账号不符的快照 %o', async changes => {
  const view = await render(changes)
  expect(view.get('[role=alert]').text()).toContain('无法读取')
  expect(view.text()).not.toContain('HX-201')
  view.unmount()
})

it('刷新时失去权限，清空已加载的商业资料', async () => {
  const view = await render()
  vi.mocked(http.get).mockRejectedValueOnce(new Error('403'))
  await view.get('.toolbar button').trigger('click')
  await flushPromises()
  expect(view.get('[role=alert]').text()).toContain('无法读取')
  expect(view.find('table').exists()).toBe(false)
  view.unmount()
})
