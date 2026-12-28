import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, it, vi } from 'vitest'
import { internalQuoteApi, type ApiInternalQuote, type ApiInternalQuoteSeriesRow } from '@/api/internalQuote'
import { compareTargetPrice, parseTargetPrice } from '@/features/internal-quote/priceInputs'
import type { InternalQuoteBatchProduct } from '@/types/internalQuoteDesk'
import ProductTools from '../InternalQuoteProductTools.vue'

const products = ['mainland', 'indonesia'].map((regionCode, i) => ({
  quoteId: 'p' + i, productName: '熊', position: i + 1, headerRevision: i + 2, status: 'drafting', isBaseline: !i, regionCode,
})) as InternalQuoteBatchProduct[]

const save = vi.fn(async () => {})
const open = (mode: 'check' | 'compare' | 'pricing' | 'copy') => mount(ProductTools, {
  props: { products, currentId: 'p1', mode, justPlay: true, save },
})
afterEach(() => { vi.restoreAllMocks(); save.mockClear() })

it('parses complete currency amounts without truncating thousands or guessing partial numbers', () => {
  expect(parseTargetPrice('USD 1,200.00')).toMatchObject({currency: 'USD', amount: 1200})
  expect(parseTargetPrice('1，200.25 HK$')).toMatchObject({currency: 'HKD', amount: 1200.25})
  expect(parseTargetPrice('￥3.60')).toMatchObject({currency: 'RMB', amount: 3.6})
  for (const raw of ['USD 1,2', 'USD 1.2.3', 'USD 3-5', '无', '12']) expect(parseTargetPrice(raw)).toBeNull()
})

it('requires an explicit opt-in before copying independent product fields', async () => {
  vi.spyOn(window, 'confirm').mockReturnValue(true)
  const wrapper = open('copy')
  const fields = wrapper.findAll('fieldset')[1]!.findAll('input')
  expect(fields.map(field => field.element.disabled)).toEqual([true, false, true, false])
  await wrapper.setProps({ canEditHeader: true })
  expect(fields.every(field => !field.element.disabled)).toBe(true)
  await wrapper.get('footer button').trigger('click')
  expect(save).toHaveBeenCalledWith({ kind: 'copy', patch: expect.objectContaining({
    baseline_revision: 2, copy_images: false, copy_additional_tax: false, copy_target_price: false, copy_quantity: false, copy_departments: false,
  }) })
})

it('validates rates, only applies populated fields to the selected version, and keeps the form on conflict', async () => {
  vi.spyOn(window, 'confirm').mockReturnValue(true)
  save.mockRejectedValueOnce(new Error('版本冲突'))
  const wrapper = open('pricing')
  await wrapper.findAll('input[type=checkbox]')[1]!.setValue(true)
  const inputs = wrapper.findAll('.fields input')
  await inputs[0]!.setValue('116')
  await wrapper.get('footer button').trigger('click')
  expect(save).not.toHaveBeenCalled()
  await inputs[0]!.setValue('1.16')
  await inputs[1]!.setValue('0')
  await wrapper.get('footer button').trigger('click')
  await flushPromises()
  expect(save).toHaveBeenCalledWith({ kind: 'pricing', patch: {targets: [{quote_id: 'p1',revision: 3}], markup: 1.16, misc_ratio: 0} })
  expect(wrapper.text()).toContain('版本冲突')
  expect(wrapper.emitted('close')).toBeUndefined()
})

const saved: ApiInternalQuoteSeriesRow[] = products.map((p, i) => ({
  quote_id: p.quoteId, header_revision: p.headerRevision, frozen: !i, blockers: [],
  position: i + 1, product_name: p.productName, customer: 'JustPlay', scenario_name: '原方案', version_label: 'V1',
  region_code: p.regionCode, qty: 1000, archived: false, target_text: '无', target_usd: null, quote_usd: null,
  difference_usd: null, parts: [],
  cost_hkd: i ? '5.25' : '2', quote_hkd: i ? '7' : '3', indonesia_freight_hkd: i ? '3.25' : '0', additional_tax_hkd: '0',
}))

it('compares authoritative regional prices and freight side by side', async () => {
  vi.spyOn(internalQuoteApi, 'seriesOverview').mockResolvedValue(saved)
  const wrapper = open('compare')
  await flushPromises()
  expect(wrapper.text()).toContain('+3.2500')
  expect(wrapper.text()).toContain('+4.0000')
})

it('uses the overview snapshot and rejects a missing freight amount or mismatched revision', async () => {
  const request = vi.spyOn(internalQuoteApi, 'seriesOverview')
  const rows = [saved[0]!, { ...saved[1]!, blockers: [
    { section_code: 'sales', section_name: '业务部', state: 'freight', reason: '运费待确认' },
  ] }]
  const overview = { rows, refresh: vi.fn(async () => {}) }
  const props = { products, currentId: 'p1', justPlay: true, save, overview }
  const compare = mount(ProductTools, { props: { ...props, mode: 'compare' } })
  await flushPromises()
  expect(compare.find('table').exists()).toBe(false)
  expect(compare.text()).toContain('未完成的核价')
  expect(request).not.toHaveBeenCalled()
  compare.unmount()
  const check = mount(ProductTools, { props: { ...props, mode: 'check' } })
  await flushPromises()
  expect(overview.refresh).toHaveBeenCalledOnce()
  expect(check.text()).toContain('使用冻结文件')
  expect(check.text()).toContain('运费待确认')
  expect(check.text()).not.toContain('已就绪')
  check.unmount()
  const pricing = mount(ProductTools, { props: { ...props, mode: 'pricing' } })
  expect(pricing.get('input[type=checkbox]').attributes('disabled')).toBeDefined()
  pricing.unmount()
  request.mockResolvedValue([{...saved[0]!, header_revision: 100}, saved[1]!])
  const changed = open('compare')
  await flushPromises()
  expect(changed.text()).toContain('版本已变更')
  expect(changed.find('table').exists()).toBe(false)
  changed.unmount()
})

it('uses the same blockers for standalone series checks without treating a damaged frozen file as ready', async () => {
  vi.spyOn(internalQuoteApi, 'seriesOverview').mockResolvedValueOnce([{ ...saved[0]!, blockers: [
    { section_code: '', section_name: '核价', state: 'incomplete', reason: '冻结资料不完整' },
  ] }, saved[1]!]).mockResolvedValueOnce([saved[1]!])
  const check = mount(ProductTools, { props: { products, currentId: 'p1', mode: 'check', justPlay: true, save, canCheckSeries: true } })
  await flushPromises()
  expect(check.text()).toContain('冻结资料不完整')
  expect(check.text()).not.toContain('使用冻结文件')
  await check.get('footer button').trigger('click')
  await flushPromises()
  expect(check.text()).toContain('未读取到本组')
  expect(check.text()).not.toContain('已就绪')
  check.unmount()
})

it('locates the specific product and department, distinguishing explicit free freight', async () => {
  vi.spyOn(internalQuoteApi, 'get').mockImplementation(async id => ({
    id, region_code: 'indonesia', readiness: { blockers: [] },
    sections: [{department: 'sales', payload: {indonesia_freight_hkd: 0, indonesia_freight_confirmed: id === 'p0'}}],
  }) as unknown as ApiInternalQuote)
  const wrapper = open('check')
  await flushPromises()
  expect(wrapper.findAll('.issue')).toHaveLength(1)
  await wrapper.get('.issue button').trigger('click')
  expect(wrapper.emitted('locate')).toEqual([['p1','sales']])
})

it('shows both tax amounts and clears consent if sales is deselected', async () => {
  const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true)
  const taxed = products.map((p, i) => ({ ...p, additionalTaxHkd: i ? '1.5700' : '0.0000' }))
  const wrapper = mount(ProductTools, { props: { products: taxed, currentId: 'p1', mode: 'copy', canEditSales: true, justPlay: false, save } })
  const tax = wrapper.findAll('label').find(l => l.text().includes('附加税 HKD 1.5700 → 0.0000'))!.get('input')
  const sales = wrapper.findAll('fieldset')[0]!.findAll('input')[2]!
  await tax.setValue(true)
  await sales.setValue(false)
  expect(tax.element.checked).toBe(false)
  expect(tax.element.disabled).toBe(true)
  await sales.setValue(true)
  await tax.setValue(true)
  await wrapper.get('footer button').trigger('click')
  expect(confirm).toHaveBeenCalledWith(expect.stringContaining('附加税 HKD 1.5700 → 0.0000'))
  expect(save).toHaveBeenCalledWith({ kind: 'copy', patch: expect.objectContaining({ copy_additional_tax: true }) })
})

it('compares the displayed four-place USD amounts consistently across currencies', () => {
  for (const value of ['USD 0.6951', 'USD 0.6951499999999999999', 'HKD 5.4215', 'RMB 4.6084']) {
    expect(compareTargetPrice(parseTargetPrice(value)!, 5.4218, 7.8, .85)).toEqual({
      currency: 'USD', targetAmount: .6951, previewAmount: .6951, difference: 0,
    })
  }
  expect(compareTargetPrice({ currency: 'USD', amount: .6951 }, 5.42217, 7.8, .85)?.difference).toBe(-.0001)
  expect(compareTargetPrice({ currency: 'USD', amount: .6951 }, 5.4218, 0, .85)).toBeNull()
  expect(compareTargetPrice({ currency: 'RMB', amount: 5 }, 6, 7.8, .85)?.difference).toBe(-.1)
})

it('shows the source status before copy, excludes unfilled groups and preserves target FX', async () => {
  const sections = [{ code: 'sales', name: '业务部', state: 'empty' as const },
    { code: 'assembly', name: '装配部', state: 'ready' as const }]
  const rows = products.map((p, i) => ({ ...p, copySections: sections, referenceFx: {
    rmb_hkd: i ? '0.99' : '0.84', hkd_usd: i ? '7.10' : '7.80' } }))
  const wrapper = mount(ProductTools, { props: { products: rows, currentId: 'p1', mode: 'copy', justPlay: false, save } })
  expect(wrapper.text()).toContain('业务部未填写')
  expect(wrapper.text()).toContain('保留目标款 0.99、7.10')
  const business = wrapper.findAll<HTMLInputElement>('fieldset input')[2]!
  expect(business.element.checked).toBe(false)
  await business.setValue(true)
  expect(wrapper.get('footer button').attributes('disabled')).toBeDefined()
  wrapper.unmount()
})

it('shows only selected JustPlay followers and prioritizes explicit packaging changes', async () => {
  const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
  const wrapper = mount(ProductTools, { props: { products: products.map((p,i) => ({ ...p,
    markupFollowers: [i ? '发夹' : '王冠'], packagingFollowsMarkup: true })), currentId: 'p1', mode: 'pricing', justPlay: true, save } })
  await wrapper.findAll('input[type=checkbox]')[1]!.setValue(true)
  await wrapper.findAll('.fields input')[0]!.setValue('1.6')
  const scope = wrapper.get('section[aria-label="倍率调整范围"]')
  expect(scope.text()).toContain('主体、发夹、共用包装 → 1.6')
  expect(scope.text()).not.toContain('王冠')
  await wrapper.findAll('.fields input')[3]!.setValue('1.3')
  await wrapper.get('footer button').trigger('click')
  expect(confirm).toHaveBeenCalledWith(expect.stringContaining('主体、发夹 → 1.6，共用包装 → 1.3'))
  expect(save).not.toHaveBeenCalled()
  wrapper.unmount()
})

it('compares the selected MOQ, quantity, markup, both FX rates and USD per product', async () => {
  vi.spyOn(internalQuoteApi, 'seriesOverview').mockResolvedValue(saved.map((p, i) => ({ ...p,
    qty: i ? 8100 : 3000, active_markup_moq: i ? '5000.0000' : '3000.0000', markup: i ? '1.31' : '1.2',
    rmb_hkd: i ? '0.99' : '0.84', hkd_usd: i ? '7.1' : '7.8', quote_usd: i ? '1.08' : '0.82' })))
  const wrapper = open('compare')
  await flushPromises()
  for (const item of ['出货数量', '+5100', '采用 MOQ', '+2000', '采用档倍率', 'RMB / HKD', 'HKD / USD', '出厂报价 USD', '+0.2600']) {
    expect(wrapper.text()).toContain(item)
  }
  wrapper.unmount()
})
