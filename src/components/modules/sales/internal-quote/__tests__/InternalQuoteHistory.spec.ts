import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { internalQuoteApi, type ApiInternalQuoteHistoryProduct } from '@/api/internalQuote'
import type { InternalQuoteCreatePayload } from '@/types/internalQuoteDesk'
import { normalizeInternalQuotePayload } from '@/lib/internalQuoteSectionPayload'
import InternalQuoteCreateDialog from '../InternalQuoteCreateDialog.vue'
import InternalQuoteHistoryPicker from '../InternalQuoteHistoryPicker.vue'

let wrapper: VueWrapper
afterEach(() => { wrapper?.unmount(); vi.restoreAllMocks() })
function source(id: string, jp = true): ApiInternalQuoteHistoryProduct {
  return { quote_id: id, quote_no: `OLD-${id}`, batch_quote_no: 'OLD-BATCH', product_name: `${id}款`, customer: jp ? 'JustPlay' : '普通客',
    region_code: 'indonesia', version_label: 'V2', status: 'fully_approved', qty: 5000, fingerprint: 'a'.repeat(64), is_justplay: jp,
    components: jp ? [{ id: 'main', name: '主体' }, { id: 'phone', name: '电话' }, { id: 'mirror', name: '镜子' }] : [],
    participating_sections: ['engineering', 'assembly', 'sales', 'electronic'], updated_at: '2026-09-02' }
}
async function createDialog(jp = true) {
  vi.spyOn(internalQuoteApi, 'historyProducts').mockResolvedValue({ items: [source('A', jp), source('B', jp)], total: 2 })
  wrapper = mount(InternalQuoteCreateDialog, { props: { open: true, mode: 'create', factoryId: 'huakang-b',
    customers: jp ? ['JustPlay', '普通客'] : ['普通客', 'JustPlay'], businessOwners: [{ id: 'owner', username: 'owner', displayName: '业务主管' }] },
    global: { stubs: { Teleport: true } } })
  await flushPromises()
  await wrapper.get('input[placeholder="例如 IQ-HX-2026-0716-06"]').setValue('NEW-HISTORY')
}
const button = (text: string) => wrapper.findAll('button').find(b => b.text() === text)!
const picker = () => wrapper.findComponent(InternalQuoteHistoryPicker)
async function submit() { await wrapper.get('.quote-primary-button').trigger('click'); return wrapper.emitted('confirm')?.at(-1)?.[0] as InternalQuoteCreatePayload }

describe('history product and component reuse', () => {
  it.each([true, false])('preserves the second product’s history and confirms exclusions, JP=%s', async jp => {
    await createDialog(jp)
    const second = source('B', jp)
    second.participating_sections.push('painting')
    vi.mocked(internalQuoteApi.historyProducts).mockResolvedValue({ items: [source('A', jp), second], total: 2 })
    await button('引用历史产品').trigger('click')
    await flushPromises()
    for (const item of picker().findAll('.history-product input')) await item.setValue(true)
    await picker().get('.primary').trigger('click')
    const payload = await submit()
    expect(payload.products![0]!.participatingSections).not.toContain('painting')
    expect(payload.products![1]!.participatingSections).toContain('painting')
    await wrapper.get('.quote-department-product select').setValue('1')
    await wrapper.get('.quote-optional-segments input[value="painting"]').setValue(false)
    const confirm = vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValueOnce(true)
    await submit()
    expect(confirm).toHaveBeenCalledWith(expect.stringContaining('第 2 款「B款」'))
    expect(wrapper.emitted('confirm')).toHaveLength(1)
    const excluded = await submit()
    expect(excluded.products![1]!.excludedHistorySections).toEqual(['painting'])
    expect(excluded.products![1]!.participatingSections).not.toContain('painting')
  })

  it('adds only the selected accessory’s department to the second product', async () => {
    await createDialog()
    await wrapper.get('input[value="series"]').setValue(true)
    await wrapper.get('.quote-product-name input').setValue('A')
    await button('新增产品').trigger('click')
    await wrapper.findAll('.quote-product-name input')[1]!.setValue('B')
    vi.mocked(internalQuoteApi.historyProducts).mockResolvedValue({ items: [{
      ...source('C'), component_sections: { phone: ['hair'] },
    }], total: 1 })
    await wrapper.findAll('button').filter(b => b.text() === '引用历史配件')[1]!.trigger('click')
    await flushPromises()
    await picker().findAll('.history-components input')[1]!.setValue(true)
    await picker().get('.primary').trigger('click')
    const rows = (await submit()).products!
    expect(rows[0]!.participatingSections).not.toContain('hair')
    expect(rows[1]!.participatingSections).toContain('hair')
    expect(rows[1]!.participatingSections).not.toContain('electronic')
  })

  it('starts with a blank target date, compares paper prices and rejects missing current keys', async () => {
    await createDialog(false)
    expect(wrapper.get<HTMLInputElement>('input[type="date"]').element.value).toBe('')
    const row = { ...source('A', false), paper_fingerprint: 'a'.repeat(64), paper_options: [
      { key: 'ab', source: { name: 'A=B', factor: '2.60' }, current: { name: 'A=B', factor: '3.50' } },
      { key: 'bb', source: { name: 'B3B', factor: '1.94' }, current: null },
    ] }
    vi.mocked(internalQuoteApi.historyProducts).mockResolvedValueOnce({ items: [row], total: 1 })
    await button('引用历史产品').trigger('click'); await flushPromises()
    await picker().findAll('.history-product input')[0]!.setValue(true)
    await picker().get('.primary').trigger('click')
    const prices = wrapper.get('.history-paper-prices')
    expect(prices.text()).toContain('历史 2.60 / 当前 3.50')
    expect(prices.text()).toContain('当前 缺失')
    await prices.get('select').setValue('current')
    expect(await submit()).toBeUndefined()
    expect(wrapper.text()).toContain('当前纸材价目不完整')
    await prices.get('select').setValue('source')
    const payload = await submit()
    expect(payload.targetDate).toBe('')
    expect(payload.products?.[0]?.historyPaperMode).toBe('source')
    expect(payload.products?.[0]?.historySource?.paper_fingerprint).toBe(row.paper_fingerprint)
  })

  it.each([false, true])('references multiple whole products and appends a manual product (JustPlay=%s)', async jp => {
    await createDialog(jp)
    await button('引用历史产品').trigger('click'); await flushPromises()
    const checkboxes = picker().findAll('.history-product input')
    await checkboxes[0]!.setValue(true); await checkboxes[1]!.setValue(true)
    await picker().get('.primary').trigger('click')
    expect(wrapper.findAll('.quote-product-row')).toHaveLength(2)
    await button('新增产品').trigger('click')
    await wrapper.findAll('.quote-product-name input')[2]!.setValue('手动F')
    const payload = await submit()
    expect(payload.quoteType).toBe('series')
    expect(payload.products?.map(p => p.productName)).toEqual(['A款', 'B款', '手动F'])
    expect(payload.products?.[0]?.regionCode).toBe('indonesia')
    expect(payload.products?.[0]?.historySource?.quote_id).toBe('A')
    expect(payload.products?.[2]?.historySource).toBeUndefined()
    expect(payload.products?.[2]?.componentSources).toBeUndefined()
    expect(payload.products?.[2]?.participatingSections).toContain('electronic')
    expect(payload.products?.[2]?.participatingSections).toEqual(payload.products?.[0]?.participatingSections)
    if (jp) expect(payload.products?.[0]?.componentSources?.map(s => s?.component_id)).toEqual(['main', 'phone', 'mirror'])
    else expect(payload.products?.[0]?.componentSources).toBeUndefined()
  })

  it('replaces the main component, combines accessories from another product, then removes the correct source', async () => {
    await createDialog()
    await wrapper.get('.quote-product-name input').setValue('组合X')
    await wrapper.get('[aria-label="第 1 款配件个数"]').setValue('0')
    await button('选择历史分项').trigger('click'); await flushPromises()
    await picker().findAll('.history-components input')[1]!.setValue(true)
    await picker().get('.primary').trigger('click')
    await button('引用历史配件').trigger('click'); await flushPromises()
    await picker().findAll('.history-components input')[4]!.setValue(true)
    await picker().findAll('.history-components input')[5]!.setValue(true)
    await picker().get('.primary').trigger('click')
    vi.spyOn(window, 'confirm').mockReturnValueOnce(true)
    await wrapper.get('[aria-label="移除第 1 款配件 1"]').trigger('click')
    const payload = await submit()
    expect(payload.products?.[0]?.pricingComponents).toEqual(['电话', '镜子'])
    expect(payload.products?.[0]?.componentSources?.map(s => [s?.quote_id, s?.component_id])).toEqual([['A', 'phone'], ['B', 'mirror']])
    expect(payload.products?.[0]?.historySource).toBeUndefined()
  })

  it('allows whole JustPlay copy followed by accessory replacement without replacing shared packaging source', async () => {
    await createDialog()
    await button('引用历史产品').trigger('click'); await flushPromises()
    await picker().findAll('.history-product input')[0]!.setValue(true)
    await picker().get('.primary').trigger('click')
    await wrapper.findAll('button').filter(b => b.text() === '替换历史配件')[1]!.trigger('click'); await flushPromises()
    await picker().findAll('.history-components input')[4]!.setValue(true)
    await picker().get('.primary').trigger('click')
    const payload = await submit()
    expect(payload.products?.[0]?.historySource?.quote_id).toBe('A')
    expect(payload.products?.[0]?.componentSources?.map(s => s?.quote_id)).toEqual(['A', 'B', 'A'])
  })

  it('isolates sources and local files by customer and restores them on return', async () => {
    await createDialog()
    await button('引用历史产品').trigger('click'); await flushPromises()
    await picker().findAll('.history-product input')[0]!.setValue(true)
    await picker().get('.primary').trigger('click')
    const customer = wrapper.findAll('select').find(s => s.find('option[value="普通客"]').exists())!
    const file = new File(['test'], '配件.png', { type: 'image/png' })
    const image = wrapper.findAll('.quote-product-components input[type=file]')[1]!
    Object.defineProperty(image.element, 'files', { value: [file] })
    await image.trigger('change')
    const confirm = vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValue(true)
    await customer.setValue('普通客')
    expect(confirm).toHaveBeenCalledWith(expect.stringContaining('切回可恢复'))
    expect(customer.element.value).toBe('JustPlay')
    await customer.setValue('普通客')
    const payload = await submit()
    expect(payload.customer).toBe('普通客')
    expect(payload.products?.[0]?.componentImageFiles).toBeUndefined()
    expect(payload.products?.[0]?.historySource).toBeUndefined()
    expect(payload.products?.[0]?.componentSources).toBeUndefined()
    expect(payload.products?.[0]?.pricingComponents).toBeUndefined()
    await customer.setValue('JustPlay')
    const restored = (await submit()).products![0]!
    expect(restored.historySource?.quote_id).toBe('A')
    expect(restored.pricingComponents).toEqual(['主体', '电话', '镜子'])
    expect(restored.componentImageFiles?.[1]).toBe(file)
    await wrapper.setProps({ open: false })
    await wrapper.setProps({ open: true })
    expect(wrapper.text()).not.toContain('配件.png')
    expect(wrapper.text()).not.toContain('OLD-A')
  })

  it('ignores stale requests after factory changes', async () => {
    let resolveOld!: (value: { items: ApiInternalQuoteHistoryProduct[]; total: number }) => void
    const old = new Promise<{ items: ApiInternalQuoteHistoryProduct[]; total: number }>(resolve => { resolveOld = resolve })
    vi.spyOn(internalQuoteApi, 'historyProducts').mockReturnValueOnce(old).mockResolvedValue({ items: [source('NEW')], total: 1 })
    wrapper = mount(InternalQuoteHistoryPicker, { props: { open: true, factoryId: 'huakang-b', customer: 'JustPlay', isJustPlay: true, kind: 'product', multiple: true }, global: { stubs: { Teleport: true } } })
    await wrapper.setProps({ factoryId: 'huaxing' }); await flushPromises()
    resolveOld({ items: [source('STALE')], total: 1 }); await flushPromises()
    expect(wrapper.text()).toContain('NEW款')
    expect(wrapper.text()).not.toContain('STALE款')
  })

  it('keeps selections from earlier pages when adding another historical product', async () => {
    vi.spyOn(internalQuoteApi, 'historyProducts').mockResolvedValueOnce({ items: [source('A')], total: 11 })
      .mockResolvedValueOnce({ items: [source('B')], total: 11 })
    wrapper = mount(InternalQuoteHistoryPicker, { props: { open: true, factoryId: 'huakang-b', customer: 'JustPlay', isJustPlay: true, kind: 'product', multiple: true }, global: { stubs: { Teleport: true } } })
    await flushPromises()
    await wrapper.get('.history-product input').setValue(true)
    await button('下一页').trigger('click'); await flushPromises()
    await wrapper.get('.history-product input').setValue(true)
    await wrapper.get('.primary').trigger('click')
    const chosen = wrapper.emitted('confirm')![0]![0] as Array<{ product: ApiInternalQuoteHistoryProduct }>
    expect(chosen.map(item => item.product.quote_id)).toEqual(['A', 'B'])
  })

  it('retains historical quick-paint allocation when normalizing editable department inputs', () => {
    const normalized = normalizeInternalQuotePayload('painting', { rows: [{ name: '快捷喷油', cost_allocation: 'direct',
      operations: { spray: { quantity: 1, unit_price_hkd: 2 }, paint: { quantity: 1, unit_price_hkd: 3.39 } } }] })
    expect(normalized).toMatchObject({ rows: [{ cost_allocation: 'direct', operations: { paint: { unit_price_hkd: 3.39 } } }] })
  })

  it('only selects departments that belong to the chosen component', async () => {
    await createDialog()
    vi.mocked(internalQuoteApi.historyProducts).mockResolvedValue({ items: [{ ...source('A'),
      participating_sections: ['engineering', 'assembly', 'sales', 'painting', 'electronic'],
      component_sections: { phone: ['electronic'] } }], total: 1 })
    await wrapper.get('.quote-product-name input').setValue('组合X')
    await button('引用历史配件').trigger('click'); await flushPromises()
    await picker().findAll('.history-components input')[1]!.setValue(true)
    await picker().get('.primary').trigger('click')
    const payload = await submit()
    expect(payload.participatingSections).toContain('electronic')
    expect(payload.participatingSections).not.toContain('painting')
  })
})

it.each([true, false])('keeps the intended Indonesian quote when referencing a mainland product, JP=%s', async jp => {
  await createDialog(jp)
  vi.mocked(internalQuoteApi.historyProducts).mockResolvedValue({items: [{ ...source('A', jp), region_code: 'mainland' }], total: 1})
  await wrapper.get('.quote-product-name input').setValue('定制小熊')
  await button('同时报印尼价').trigger('click')
  await wrapper.get('[aria-label="第 2 款目标价币种"]').setValue('USD')
  await wrapper.get('[aria-label="第 2 款目标价"]').setValue('0.60')
  await wrapper.findAll('.quote-product-row')[1]!.get('input[type=number]').setValue('3600')
  const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true)
  await wrapper.findAll('button').filter(b => b.text() === '引用整款到本产品')[1]!.trigger('click')
  await flushPromises()
  await picker().get('.history-product input').setValue(true)
  await picker().get('.primary').trigger('click')
  if (jp) expect(confirm).toHaveBeenCalledWith(expect.stringContaining('电话'))
  const payload = await submit()
  expect(payload.products![1]).toMatchObject({ regionCode: 'indonesia', targetCustomerPrice: 'USD 0.60',
    productName: '定制小熊', quantity: 3600, historySource: { quote_id: 'A' } })
})

it('retains the selected component image when replacement is cancelled', async () => {
  await createDialog()
  await wrapper.get('.quote-product-name input').setValue('组合X')
  const file = new File(['sample'], '本地主体.png', { type: 'image/png' })
  const input = wrapper.get('[aria-label="第 1 款主体图片"]')
  Object.defineProperty(input.element, 'files', { value: [file] })
  await input.trigger('change')
  const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
  await button('选择历史分项').trigger('click')
  await flushPromises()
  await picker().findAll('.history-components input')[1]!.setValue(true)
  await picker().get('.primary').trigger('click')
  expect(confirm).toHaveBeenCalledWith(expect.stringContaining('本地主体.png'))
  picker().vm.$emit('close')
  await flushPromises()
  const payload = await submit()
  expect(payload.products![0]!.componentImageFiles![0]).toBe(file)
  expect(payload.products![0]!.pricingComponents![0]).toBe('主体')
})
