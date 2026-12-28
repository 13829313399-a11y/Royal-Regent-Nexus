import { createPinia, setActivePinia } from 'pinia'
import { mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it } from 'vitest'
import InternalQuoteActivityPanel from '@/components/modules/sales/internal-quote/InternalQuoteActivityPanel.vue'
import { useInternalQuoteDeskStore } from '@/stores/internalQuoteDesk'
import type { InternalQuote } from '@/types/internalQuoteDesk'

function savedPricingQuote(markup = 1.2): InternalQuote {
  return {
    id: 'edu-pricing', moduleVersion: 'v4', factoryId: 'huaxing', customer: 'EDU',
    quantity: 10000, headerRevision: 1, factoryPriceHkd: 10, fxRmbHkd: .85, fxHkdUsd: 7.8,
    activities: [], comments: [], viewRecords: [], targetCustomerPrice: '无',
    rr2CostSummary: { shippingPricing: { markup, miscRatio: .02,
      markupTiers: [3000, 5000, 10000].map(moq => ({ moq, markup, isActive: moq === 10000, includeInOutput: true })),
    } },
    sections: [{ code: 'sales', revision: 1, payload: { shipping: { markup_x: markup, misc_ratio: .02 } } }],
  } as unknown as InternalQuote
}

describe('EDU pricing preview', () => {
  beforeEach(() => setActivePinia(createPinia()))

  it('uses only the current EDU route offer and waits for a matching preview after switching tiers', async () => {
    const q = savedPricingQuote()
    Object.assign(q, { factoryId: 'huaxing', customer: ' EDU-Science ', authoritativeFactoryQuoteHkd: 20 })
    const shipping = q.rr2CostSummary!.shippingPricing
    shipping.activeMarkupMoq = 10000
    shipping.freightEnabled = true
    shipping.markupTiers[0]!.includeInOutput = false
    shipping.eduOffers = [
      { moq: 3000, routeKey: 'yt5t', freightHkd: .9, liftHkd: .3, quoteHkd: 21.505 },
      { moq: 5000, routeKey: 'yt20', freightHkd: .4, liftHkd: .2, quoteHkd: 2.45497959 },
      { moq: 10000, routeKey: 'yt40', freightHkd: .3, liftHkd: .1, quoteHkd: 20 },
    ]
    const wrapper = mount(InternalQuoteActivityPanel, { props: { quote: q, canEditMarkup: true } })
    expect(wrapper.get('[data-testid="live-quote-hkd"]').text()).toBe('HKD 20.00')
    expect(wrapper.get('tr.adopted').text()).toContain('40 柜')
    expect(wrapper.get('table').text()).toContain('2.45')
    expect(wrapper.get('[data-testid="output-quote-markup-tier-0"]').attributes('disabled')).toBeDefined()
    expect(wrapper.get<HTMLInputElement>('[data-testid="output-quote-markup-tier-0"]').element.checked).toBe(true)
    await wrapper.get('[data-testid="select-quote-markup-tier-0"]').trigger('click')
    expect(wrapper.find('[data-testid="live-quote-hkd"]').exists()).toBe(false)
    const store = useInternalQuoteDeskStore()
    store.livePreviewQuoteId = q.id
    store.liveCostPreview = { pricing_complete: true, calculations: { sales: { status: 'valid' } }, authoritative_factory_quote_hkd: '21.5050' } as never
    store.liveCostPreviewSummary = { shippingPricing: { ...shipping, activeMarkupMoq: 3000 } } as never
    await wrapper.vm.$nextTick()
    expect(wrapper.get('[data-testid="live-quote-hkd"]').text()).toBe('HKD 21.51')
    expect(wrapper.get('tr.adopted').text()).toContain('21.51')
    expect(wrapper.get('tr.adopted').text()).toContain('0.9000')
    await wrapper.get('[data-testid="live-quote-markup-0"]').setValue('1.25')
    expect(wrapper.find('tr.adopted').exists()).toBe(false)
    await wrapper.get('[data-testid="save-quote-markup"]').trigger('click')
    expect(wrapper.emitted('updateMarkup')?.[0]?.[0]).toMatchObject({
      selectedMoq: '3000', markupTiers: [3000, 5000, 10000].map(moq => ({ moq: String(moq), includeInOutput: true })),
    })
  })

  it('restores only missing EDU tiers, requiring explicit rates and retaining the adopted tier', async () => {
    const q = savedPricingQuote(1.3)
    Object.assign(q, { factoryId: 'huaxing', customer: 'EDU' })
    q.rr2CostSummary!.shippingPricing.markupTiers = [{ moq: 5000, markup: 1.3, isActive: true, includeInOutput: true }]
    const wrapper = mount(InternalQuoteActivityPanel, { props: { quote: q, canEditMarkup: true } })
    await wrapper.findAll('button').find(b => b.text() === '补齐 EDU 三档')!.trigger('click')
    const save = wrapper.get('[data-testid="save-quote-markup"]')
    expect(save.attributes('disabled')).toBeDefined()
    expect(wrapper.get<HTMLInputElement>('[data-testid="live-quote-markup-1"]').element.value).toBe('1.30')
    await wrapper.get('[data-testid="live-quote-markup-0"]').setValue('1.35')
    await wrapper.get('[data-testid="live-quote-markup-2"]').setValue('1.2')
    await save.trigger('click')
    expect(wrapper.emitted('updateMarkup')?.[0]?.[0]).toMatchObject({ selectedMoq: '5000' })
  })
})
