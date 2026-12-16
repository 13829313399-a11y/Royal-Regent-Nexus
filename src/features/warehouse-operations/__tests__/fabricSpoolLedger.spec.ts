import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { SpoolEntry, SpoolEntryCreate, SpoolLedger } from '@/api/fabricSpools'
import FabricSpoolLedger from '../FabricSpoolLedger.vue'

const api = vi.hoisted(() => ({ ledger: vi.fn(), post: vi.fn(), export: vi.fn() }))
vi.mock('@/api/fabricSpools', () => ({ fabricSpoolApi: api }))
vi.mock('@/stores/auth', () => ({ useAuthStore: () => ({ currentUser: { id: 'keeper-test' } }) }))

const storageKey = 'fabric-spool:huakang-c:keeper-test'
const sample = {
  factory_id: 'huakang-c', business_date: '2026-07-21', revision: 2, outstanding: 10, can_operate: true,
  parties: [
    { party_key: 'supplier', party_type: 'SUPPLIER', party_name: '线厂 0007', lent: 12, returned: 4, outstanding: 8 },
    { party_key: 'workshop', party_type: 'WORKSHOP', party_name: '配线车间', lent: 2, returned: 0, outstanding: 2 },
  ],
  entries: [
    { party_key: 'supplier', party_type: 'SUPPLIER', party_name: '线厂 0007', business_date: '2026-07-21', request_id: 'existing-supplier',
      quantity: 4, direction: 'RETURN', lent: 0, returned: 4, outstanding: 8, note: '送回 4 筒', actor_name: '仓管甲', occurred_at: '2026-07-21T14:00:00+08:00' },
    { party_key: 'workshop', party_type: 'WORKSHOP', party_name: '配线车间', business_date: '2026-07-20', request_id: 'existing-workshop',
      quantity: 2, direction: 'LEND', lent: 2, returned: 0, outstanding: 2, note: '', actor_name: '仓管乙', occurred_at: '2026-07-20T14:00:00+08:00' },
  ],
} satisfies SpoolLedger

let wrapper: VueWrapper
function open(canOperate?: boolean) {
  wrapper = mount(FabricSpoolLedger, { props: { factoryId: 'huakang-c', canOperate }, attachTo: document.body })
  return flushPromises()
}
function submit() { return wrapper.get('form').trigger('submit') }
async function fill(quantity = '5') {
  await wrapper.get('input[name="party_name"]').setValue('线厂 0007')
  await wrapper.get('input[value="RETURN"]').setValue(true)
  await wrapper.get('input[name="quantity"]').setValue(quantity)
  await wrapper.get('textarea[name="note"]').setValue('回仓核对 0007')
}
function saved(command: SpoolEntryCreate): SpoolEntry {
  return { ...command, party_key: 'supplier', lent: 0, returned: command.quantity, actor_name: '仓管甲', occurred_at: '2026-07-21T15:00:00+08:00' }
}

beforeEach(() => {
  vi.resetAllMocks()
  sessionStorage.removeItem(storageKey)
  api.ledger.mockResolvedValue(sample)
})
afterEach(() => { wrapper?.unmount(); sessionStorage.removeItem(storageKey) })

describe('线筒借还小本', () => {
  it('按往来对象核对逐笔记录并复用对象', async () => {
    await open()
    expect(wrapper.get('[aria-label="欠筒合计"]').text()).toContain('10')
    const supplier = wrapper.findAll('button').find(button => button.text().includes('线厂 0007'))!
    await supplier.trigger('click')
    expect(supplier.attributes('aria-pressed')).toBe('true')
    expect(wrapper.get('tbody').text()).toContain('送回 4 筒')
    expect(wrapper.get('tbody').text()).not.toContain('配线车间')
    await wrapper.findAll('button').find(button => button.text() === '给该对象记一笔')!.trigger('click')
    expect(wrapper.get<HTMLInputElement>('input[name="party_name"]').element.value).toBe('线厂 0007')
    expect(document.activeElement).toBe(wrapper.get('input[name="quantity"]').element)
    await wrapper.findAll('button').find(button => button.text() === '全部往来')!.trigger('click')
    expect(wrapper.get('tbody').text()).toContain('配线车间')
  })

  it('冲突后更新余额、保留表单并允许复核重填', async () => {
    const conflict = Object.assign(new Error('conflict'), { isAxiosError: true, response: { status: 409, data: { detail: '该日仅欠 3 筒' } } })
    api.post.mockRejectedValueOnce(conflict).mockImplementationOnce(async (command: SpoolEntryCreate) => saved(command))
    await open()
    await fill()
    await submit()
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toBe('该日仅欠 3 筒')
    expect(wrapper.get<HTMLInputElement>('input[name="quantity"]').element.value).toBe('5')
    expect(wrapper.get<HTMLTextAreaElement>('textarea').element.value).toBe('回仓核对 0007')
    expect(api.ledger).toHaveBeenCalledTimes(2)
    await wrapper.get('input[name="quantity"]').setValue('3')
    await submit()
    await flushPromises()
    expect(api.post.mock.calls[1]![0]).toMatchObject({ direction: 'RETURN', quantity: 3, party_name: '线厂 0007' })
    expect(wrapper.get('[role="status"]').text()).toContain('已登记归还 3 筒')
    expect(wrapper.get<HTMLInputElement>('input[name="quantity"]').element.value).toBe('')
  })

  it('提交结果未知时跨页面重用原记录的请求号', async () => {
    const expired = Object.assign(new Error('expired session'), { isAxiosError: true, response: { status: 401 } })
    api.post.mockRejectedValueOnce(new Error('network disconnected')).mockRejectedValueOnce(expired)
      .mockImplementationOnce(async (command: SpoolEntryCreate) => saved(command))
    await open()
    await fill()
    await submit()
    await flushPromises()
    const original = api.post.mock.calls[0]![0]
    expect(JSON.parse(sessionStorage.getItem(storageKey)!)).toEqual(original)
    expect(wrapper.get('fieldset').attributes('disabled')).toBeDefined()
    wrapper.unmount()
    await open()
    expect(wrapper.get('button[type="submit"]').text()).toBe('按原记录重试')
    expect(wrapper.get<HTMLInputElement>('input[name="quantity"]').element.value).toBe('5')
    await submit()
    await flushPromises()
    expect(api.post.mock.calls[1]![0]).toEqual(original)
    expect(JSON.parse(sessionStorage.getItem(storageKey)!)).toEqual(original)
    await submit()
    await flushPromises()
    expect(api.post.mock.calls[2]![0]).toEqual(original)
    expect(sessionStorage.getItem(storageKey)).toBeNull()
  })

  it('服务端只读时仍可核对余额并使用导出入口', async () => {
    api.ledger.mockResolvedValue({ ...sample, can_operate: false })
    await open(true)
    expect(wrapper.find('form').exists()).toBe(false)
    expect(wrapper.text()).toContain('当前账号可查看和导出台账')
    const button = wrapper.findAll('button').find(item => item.text() === '导出台账')!
    expect(button.attributes('disabled')).toBeUndefined()
  })
})
