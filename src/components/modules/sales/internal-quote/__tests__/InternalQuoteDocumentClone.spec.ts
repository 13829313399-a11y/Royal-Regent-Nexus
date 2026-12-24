import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, expect, it, vi } from 'vitest'
import { internalQuoteApi, type ApiInternalQuote } from '@/api/internalQuote'
import { useInternalQuoteDeskStore } from '@/stores/internalQuoteDesk'
import type { InternalQuoteCreatePayload } from '@/types/internalQuoteDesk'
import InternalQuoteCreateDialog from '../InternalQuoteCreateDialog.vue'

afterEach(() => vi.restoreAllMocks())
function setup(customer = 'Just Play', factoryId = 'huakang-b', ids = ['p1', 'p2', 'p3']) {
  setActivePinia(createPinia())
  const source = { ...useInternalQuoteDeskStore().placeholderQuote, id: 'p1', factoryId, customer,
    quoteNo: '75595', batchQuoteNo: '75595', businessOwnerId: 'sales-owner' }
  const apiQuote = (id: string) => ({ id, product_name: `产品${id}`, qty: 10000, region_code: id === 'p1' ? 'indonesia' : 'mainland',
    target_customer_price: id.includes('v2') ? 'USD 0.45' : id === 'p1' ? 'USD 1.20' : 'USD 0.60', header_revision: id.includes('v2') ? 12 : 4,
    version_label: id.includes('v2') ? 'A-V2' : 'V1.0', sections: [{ department: 'sales', payload: customer === 'Just Play' ? { pricing_mode: 'component',
      pricing_components: [{ id: 'component-01', name: '主体' }, { id: 'component-02', name: '包装盘' }] } : { packaging_materials: [] } }] } as unknown as ApiInternalQuote)
  vi.spyOn(internalQuoteApi, 'listBatchProducts').mockResolvedValue(ids.map(id => ({ quote_id: id, scenario_name: '原方案', version_label: 'V1.0', quote_type: ids.length === 1 ? 'single' : 'series' })) as never)
  vi.spyOn(internalQuoteApi, 'get').mockImplementation(async id => apiQuote(id))
  vi.spyOn(internalQuoteApi, 'listAlternatives').mockImplementation(async id => ({ items: [
    { quote_id: id, scenario_name: '原方案', version_label: 'V1.0' },
    { quote_id: `${id}-v2`, scenario_name: '原方案', version_label: 'A-V2' },
  ] } as never))
  const wrapper = mount(InternalQuoteCreateDialog, { props: { open: true, mode: 'clone', sourceQuote: source,
    factoryId, customers: [customer], businessOwners: [{ id: 'sales-owner', displayName: '业务负责人', username: 'owner' }] },
    global: { stubs: { Teleport: true } } })
  return wrapper
}

it.each([['Just Play', 'huakang-b'], ['普通客', 'huakang-b'], ['Mattel', 'huaxing']])('%s / %s loads all products and appends a blank product', async (customer, factoryId) => {
  const wrapper = setup(customer, factoryId)
  try {
    await flushPromises()
    expect(wrapper.findAll('.quote-product-name')).toHaveLength(3)
    expect(wrapper.findAll('.quote-remove-product')).toHaveLength(0)
    expect(wrapper.find('.quote-optional-segments').exists()).toBe(false)
    await wrapper.get('[aria-label="第 2 款复制来源版本"]').setValue('p2-v2'); await flushPromises()
    await wrapper.findAll('button').find(b => b.text() === '新增空白产品')!.trigger('click')
    expect(wrapper.findAll('.quote-product-name')).toHaveLength(4)
    expect((wrapper.get('[aria-label="第 4 款报价地区"]').element as HTMLSelectElement).value).toBe('indonesia')
    await wrapper.get('[aria-label="第 4 款报价地区"]').setValue('mainland')
    await wrapper.findAll('.quote-product-name input')[3]!.setValue('新增产品')
    await wrapper.get('.quote-primary-button').trigger('click')
    const payload = wrapper.emitted('confirm')![0]![0] as InternalQuoteCreatePayload
    expect(payload.products?.map(p => p.cloneSourceQuoteId)).toEqual(['p1', 'p2-v2', 'p3', undefined])
    expect(payload.products?.[1]?.cloneSourceRevision).toBe(12)
    expect(payload.products?.map(p => p.targetCustomerPrice)).toEqual(['USD 1.20', 'USD 0.45', 'USD 0.60', '无'])
    expect(payload.products?.[3]?.regionCode).toBe('mainland')
    expect(payload.products?.[3]?.pricingComponents).toEqual(customer === 'Just Play' ? ['主体', '包装盘'] : undefined)
    if (customer !== 'Just Play') expect(wrapper.find('.quote-product-components').exists()).toBe(false)
    expect(payload.quoteNo).toBe('75595-COPY')
  } finally { wrapper.unmount() }
})

it('requires explicit confirmation for a same-name blank product and resets it after edits', async () => {
  const wrapper = setup('Just Play', 'huakang-b', ['p1'])
  try {
    await flushPromises()
    expect(wrapper.find('.quote-blank-notice').exists()).toBe(false)
    await wrapper.findAll('button').find(b => b.text() === '新增空白产品')!.trigger('click')
    expect(wrapper.get('.quote-blank-notice').text()).toContain('若只需加配件')
    expect(wrapper.text()).not.toContain('引用历史配件')
    expect(wrapper.text()).not.toContain('选择历史分项')
    expect(wrapper.find('.quote-product-components input[type=file]').exists()).toBe(false)
    expect(wrapper.get('.quote-product-components').text()).toContain('只保留分项名称和个数')
    const input = wrapper.findAll('.quote-product-name input')[1]!
    await input.setValue(' 产品P1 ')
    expect(wrapper.get('.quote-clone-recap').text()).toContain('复制 1 款，另建 1 款空白产品')
    const confirm = wrapper.get('.quote-primary-button')
    expect(confirm.attributes('disabled')).toBeDefined()
    await wrapper.get('.quote-clone-recap input').setValue(true)
    expect(confirm.attributes('disabled')).toBeUndefined()
    await input.setValue('产品p2')
    await input.setValue('产品p1')
    expect(confirm.attributes('disabled')).toBeDefined()
    const removal = vi.spyOn(window, 'confirm').mockReturnValue(true)
    await wrapper.get('.quote-remove-product').trigger('click')
    expect(removal).toHaveBeenCalledWith(expect.stringContaining('产品p1'))
    await confirm.trigger('click')
    const payload = wrapper.emitted('confirm')![0]![0] as InternalQuoteCreatePayload
    expect(payload.products?.map(product => product.cloneSourceQuoteId)).toEqual(['p1'])
  } finally { wrapper.unmount() }
})

it('blocks confirmation when any source version cannot be loaded', async () => {
  const wrapper = setup()
  try {
    await flushPromises()
    vi.mocked(internalQuoteApi.get).mockRejectedValueOnce(new Error('来源版本读取失败'))
    await wrapper.get('[aria-label="第 2 款复制来源版本"]').setValue('p2-v2'); await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('来源版本读取失败')
    expect(wrapper.get('.quote-primary-button').attributes('disabled')).toBeDefined()
    await wrapper.get('.quote-primary-button').trigger('click')
    expect(wrapper.emitted('confirm')).toBeUndefined()

    await wrapper.get('[aria-label="第 1 款复制来源版本"]').setValue('p1-v2')
    await flushPromises()
    const retry = wrapper.get<HTMLSelectElement>('[aria-label="第 2 款复制来源版本"]')
    expect(retry.element.value).toBe('')
    expect(wrapper.get('.quote-primary-button').attributes('disabled')).toBeDefined()
    await retry.setValue('p2-v2')
    await flushPromises()
    expect(wrapper.get('.quote-primary-button').attributes('disabled')).toBeUndefined()
    await wrapper.get('.quote-primary-button').trigger('click')
    const payload = wrapper.emitted('confirm')![0]![0] as InternalQuoteCreatePayload
    expect(payload.products?.map(row => row.cloneSourceQuoteId)).toEqual(['p1-v2', 'p2-v2', 'p3'])
  } finally { wrapper.unmount() }
})


it('copies a single ordinary-customer product without requiring JustPlay components', async () => {
  const wrapper = setup('Mattel', 'huaxing', ['p1'])
  try {
    await flushPromises()
    await wrapper.get('.quote-primary-button').trigger('click')
    const payload = wrapper.emitted('confirm')![0]![0] as InternalQuoteCreatePayload
    expect(payload.quoteType).toBe('single')
    expect(payload.products).toHaveLength(1)
    expect(payload.products?.[0]).toMatchObject({ cloneSourceQuoteId: 'p1', cloneSourceRevision: 4 })
    expect(payload.products?.[0]?.pricingComponents).toBeUndefined()
    expect(wrapper.find('.quote-product-components').exists()).toBe(false)
  } finally { wrapper.unmount() }
})

it('only applies a common target after opting in and restores per-product values when unchecked', async () => {
  const wrapper = setup()
  try {
    await flushPromises()
    await wrapper.get('.clone-target-choice input[type=checkbox]').setValue(true)
    await wrapper.get('[aria-label="统一客人目标价币种"]').setValue('USD')
    await wrapper.get('[aria-label="统一客人目标价"]').setValue('0.75')
    await wrapper.get('.quote-primary-button').trigger('click')
    const payload = wrapper.emitted('confirm')![0]![0] as InternalQuoteCreatePayload
    expect(payload.products?.map(row => row.targetCustomerPrice)).toEqual(['USD 0.75', 'USD 0.75', 'USD 0.75'])
    await wrapper.get('.clone-target-choice input[type=checkbox]').setValue(false)
    expect((wrapper.get('[aria-label="第 1 款目标价"]').element as HTMLInputElement).value).toBe('1.20')
  } finally { wrapper.unmount() }
})

it('keeps manually edited product fields across repeated version switches', async () => {
  const wrapper = setup()
  try {
    await flushPromises()
    const row = wrapper.findAll('.quote-product-row')[1]!
    await row.get('.quote-product-name input').setValue('小熊节日新版')
    await row.get('input[type=number]').setValue('8200')
    await row.get('[aria-label="第 2 款目标价"]').setValue('0.55')
    for (const id of ['p2-v2', 'p2', 'p2-v2']) {
      await row.get('select[aria-label="第 2 款复制来源版本"]').setValue(id)
      await flushPromises()
    }
    await wrapper.get('.quote-primary-button').trigger('click')
    const payload = wrapper.emitted('confirm')![0]![0] as InternalQuoteCreatePayload
    expect(payload.products![1]).toMatchObject({ productName: '小熊节日新版', quantity: 8200,
      targetCustomerPrice: 'USD 0.55', cloneSourceQuoteId: 'p2-v2', cloneSourceRevision: 12 })
  } finally { wrapper.unmount() }
})

it('requires an explicit version when a removed group member falls back to the original', async () => {
  const wrapper = setup('普通客', 'huakang-b', ['p1', 'p2'])
  try {
    await flushPromises()
    await wrapper.setProps({ open: false })
    vi.mocked(internalQuoteApi.listBatchProducts).mockResolvedValueOnce([
      { quote_id: 'p1', quote_type: 'series' },
      { quote_id: 'p2', quote_type: 'series', working_version_warning: '组内版本已删除，请重新选择方案' },
    ] as never)
    await wrapper.setProps({ open: true })
    await flushPromises()
    expect(wrapper.get('.quote-primary-button').attributes('disabled')).toBeDefined()
    const select = wrapper.get<HTMLSelectElement>('[aria-label="第 2 款复制来源版本"]')
    expect(select.element.value).toBe('')
    await select.setValue('p2')
    await flushPromises()
    await wrapper.get('.quote-primary-button').trigger('click')
    const payload = wrapper.emitted('confirm')![0]![0] as InternalQuoteCreatePayload
    expect(payload.products![1]!.cloneSourceQuoteId).toBe('p2')
  } finally { wrapper.unmount() }
})
