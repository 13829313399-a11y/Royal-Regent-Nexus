import { flushPromises, mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import CartonScheduleHandoffCheck from '../CartonScheduleHandoffCheck.vue'
import { http } from '@/lib/http'

vi.mock('@/lib/http', () => ({ http: { get: vi.fn() }, getApiErrorMessage: () => '网络异常' }))
const get = vi.mocked(http.get)
const response = { data: { scanned: 1, total: 1, offset: 0, counts: { OK: 0, MISSING: 1, HISTORY: 0, CHECK: 0, WAREHOUSE: 0 },
  items: [{ contract_no: 'MOCK-01', item_no: 'X-1', customer_name: '客户', quantity: 10, reason: '未查到收件', status: 'MISSING' }] } }

it('loads only daily counts until requested and clears stale factory results', async () => {
  get.mockReset().mockResolvedValueOnce({ data: { status: 'SUCCESS', checked_at: '2026-12-28T09:03:22+08:00',
    counts: response.data.counts } }).mockResolvedValueOnce(response)
  const view = mount(CartonScheduleHandoffCheck, { props: { factoryId: 'huadeng' } })
  await flushPromises()
  expect(get).toHaveBeenCalledTimes(1)
  expect(get).toHaveBeenCalledWith('/carton-procurement/schedule-summary/handoff-status',
    expect.objectContaining({ params: { factory_id: 'huadeng' } }))
  expect(view.text()).toContain('12-28 09:03 自动核对')
  expect(view.text()).toContain('未查到收件 1 行')
  expect(view.text()).not.toContain('MOCK-01')
  await view.get('button').trigger('click')
  await flushPromises()
  expect(view.text()).toContain('MOCK-01')
  expect(get).toHaveBeenCalledWith('/carton-procurement/schedule-summary/handoff-check',
    expect.objectContaining({ params: expect.objectContaining({ factory_id: 'huadeng', status: 'ISSUES' }) }))
  let finish!: (value: typeof response) => void
  get.mockImplementationOnce(() => new Promise(resolve => { finish = v => resolve(v as Awaited<ReturnType<typeof http.get>>) }))
  await view.get('input').setValue('MOCK')
  await view.get('form').trigger('submit')
  get.mockRejectedValueOnce({ response: { status: 403 } })
  await view.setProps({ factoryId: 'huakang-a' })
  finish(response)
  expect(view.text()).not.toContain('自动核对')
  await flushPromises()
  expect(view.text()).not.toContain('MOCK-01')
  get.mockRejectedValueOnce({ response: { status: 403 } })
  await view.get('button').trigger('click')
  await flushPromises()
  expect(view.get('[role="alert"]').text()).toContain('台账读取权限')
  expect(view.find('li').exists()).toBe(false)
  view.unmount()
})

it('discards delayed daily results on a factory switch and does not imply zero on failure', async () => {
  let finish!: (value: unknown) => void
  get.mockReset().mockImplementationOnce(() => new Promise(resolve => {
    finish = value => resolve(value as Awaited<ReturnType<typeof http.get>>)
  })).mockResolvedValueOnce({ data: { status: 'FAILED', checked_at: '2026-12-28T09:10:00+08:00' } })
  const view = mount(CartonScheduleHandoffCheck, { props: { factoryId: 'huakang-b' } })
  await view.setProps({ factoryId: 'huaxing' })
  finish({ data: { status: 'SUCCESS', counts: response.data.counts } })
  await flushPromises()
  expect(view.text()).toContain('自动核对未完成')
  expect(view.text()).not.toContain('未查到收件')
  view.unmount()
})
