import { afterEach, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { internalQuoteApi, type ApiInternalQuoteSeriesRow as Row } from '@/api/internalQuote'
import type { InternalQuoteBatchProduct } from '@/types/internalQuoteDesk'
import InternalQuoteSeriesOverview from '../InternalQuoteSeriesOverview.vue'

const base: Row = {
  quote_id: 'a', header_revision: 2, product_name: '小熊', region_code: 'mainland', customer: 'JustPlay',
  scenario_name: '普通包装', version_label: 'V1', position: 1, qty: 3000, frozen: false, archived: false,
  quote_hkd: '23.4', indonesia_freight_hkd: '0', additional_tax_hkd: '0',
  target_text: 'USD 3', cost_hkd: '18.50', quote_usd: '3', target_usd: '3.0000', difference_usd: '0',
  blockers: [], parts: [
    { name: '小熊', kind: 'main', cost_hkd: '12.5000', markup: '1.2' },
    { name: '星星', kind: 'accessory', cost_hkd: '0', markup: '1.1850' },
    { name: '共用包装', kind: 'packaging', cost_hkd: '6', markup: '1.15' },
  ],
}
const rows: Row[] = [
  base,
  { ...base, quote_id: 'b', position: 2, region_code: 'indonesia', quote_usd: '3.01', difference_usd: '0.01',
    target_text: 'HKD 23.4', frozen: true },
  { ...base, quote_id: 'c', position: 3, product_name: '兔子', region_code: 'indonesia', parts: [],
    quote_usd: null, difference_usd: null, cost_hkd: null, blockers: [
      { section_code: 'sales', section_name: '业务部', reason: '印尼运费待确认', state: 'freight' },
      { section_code: 'painting', section_name: '喷油部', reason: '尚未填写并保存', state: 'empty' },
    ] },
  { ...base, quote_id: 'd', position: 4, product_name: '小猫', parts: [], target_text: 'USD 1,2',
    difference_usd: null, target_usd: null },
]
const products = rows.map(row => ({ quoteId: row.quote_id, headerRevision: row.header_revision })) as InternalQuoteBatchProduct[]
const refreshProducts = vi.fn(async () => products)
function open(canPrice = true) {
  return mount(InternalQuoteSeriesOverview, { props: {
    products, readOnly: !canPrice, quoteId: 'a', batchNo: 'IQ-23', factoryName: '测试厂', canPrice, directOutput: true, refreshProducts,
  } })
}
afterEach(() => { vi.restoreAllMocks(); refreshProducts.mockClear() })

it('separates unmet targets, incomparable text, zero and pending prices and opens the selected version', async () => {
  vi.spyOn(internalQuoteApi, 'seriesOverview').mockResolvedValue(rows)
  const wrapper = open()
  await flushPromises()
  expect(wrapper.findAll('tbody')).toHaveLength(4)
  expect(wrapper.get('tbody.current').text()).toContain('达标')
  expect(wrapper.findAll('tbody')[2]!.text()).not.toContain('0.0000')
  expect(wrapper.text()).toContain('原文 USD 1,2')
  await wrapper.get('button.over').trigger('click')
  expect(wrapper.findAll('tbody')).toHaveLength(1)
  expect(wrapper.text()).toContain('已冻结')
  expect(wrapper.text()).toContain('+0.0100')
  expect(wrapper.text()).toContain('HKD 23.4')
  await wrapper.get('button.name').trigger('click')
  expect(wrapper.emitted('open')).toEqual([['b']])
  await wrapper.get('select').setValue('mainland')
  expect(wrapper.text()).toContain('没有符合条件的产品')
  await wrapper.get('.notice button').trigger('click')
  expect(wrapper.findAll('tbody')).toHaveLength(4)
  wrapper.unmount()
})

it('reveals every blocking department and navigates to that product and section', async () => {
  vi.spyOn(internalQuoteApi, 'seriesOverview').mockResolvedValue(rows)
  const wrapper = open(false)
  await flushPromises()
  expect(wrapper.text()).not.toContain('批量调价')
  await wrapper.get('.filters .pending').trigger('click')
  expect(wrapper.findAll('li')).toHaveLength(2)
  expect(wrapper.text()).toContain('印尼运费待确认')
  expect(wrapper.get('li button').text()).toBe('查看详情')
  await wrapper.findAll('li button')[1]!.trigger('click')
  expect(wrapper.emitted('locate')).toEqual([['c', 'painting']])
  wrapper.unmount()
})

it('uses the persisted JustPlay breakdown and reuses the existing batch tools', async () => {
  vi.spyOn(internalQuoteApi, 'seriesOverview').mockResolvedValue(rows)
  const wrapper = open()
  await flushPromises()
  await wrapper.get('tbody.current .disclosure').trigger('click')
  expect(wrapper.findAll('.part')).toHaveLength(3)
  expect(wrapper.get('.detail').text()).toContain('0.0000')
  expect(wrapper.get('.detail').text()).toContain('×1.185')
  expect(wrapper.get('.detail').text()).toContain('共用包装')
  for (const label of ['双地区对比', '批量调价', '输出前检查']) {
    await wrapper.findAll('button').find(button => button.text() === label)!.trigger('click')
  }
  expect(wrapper.emitted('tool')).toEqual([['compare'], ['pricing'], ['check']])
  await wrapper.get('dialog').trigger('cancel')
  expect(wrapper.emitted('close')).toHaveLength(1)
  wrapper.unmount()
})

it('does not expose old rows or enable old bulk actions after a failed refresh or a version change', async () => {
  const request = vi.spyOn(internalQuoteApi, 'seriesOverview').mockResolvedValueOnce(rows)
    .mockRejectedValueOnce(new Error('读取失败')).mockResolvedValueOnce([{...base, header_revision: 4}])
    .mockResolvedValue(rows)
  const wrapper = open()
  await flushPromises()
  await wrapper.get('.tools button').trigger('click')
  await flushPromises()
  expect(wrapper.get('[role=alert]').text()).toContain('读取失败')
  expect(wrapper.find('tbody').exists()).toBe(false)
  expect(wrapper.get('.actions .primary').attributes('disabled')).toBeDefined()
  await wrapper.get('.notice button').trigger('click')
  await flushPromises()
  expect(refreshProducts).toHaveBeenCalledOnce()
  expect(wrapper.text()).toContain('版本已变更')
  await wrapper.get('.notice button').trigger('click')
  await flushPromises()
  expect(request).toHaveBeenCalledTimes(4)
  expect(wrapper.findAll('tbody')).toHaveLength(4)
  wrapper.unmount()
})

it('ignores a slow reply after switching products', async () => {
  let finish!: (rows: Row[]) => void
  vi.spyOn(internalQuoteApi, 'seriesOverview')
    .mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
    .mockResolvedValueOnce(rows)
  const wrapper = open()
  await wrapper.setProps({ quoteId: 'b' })
  await flushPromises()
  finish(rows.map(row => ({ ...row, product_name: '过期原单' })))
  await flushPromises()
  expect(wrapper.text()).not.toContain('过期原单')
  expect(wrapper.get('tbody.current').text()).toContain('印尼价')
  wrapper.unmount()
})
