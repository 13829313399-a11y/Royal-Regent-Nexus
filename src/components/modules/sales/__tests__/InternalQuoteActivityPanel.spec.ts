import { createPinia, setActivePinia } from 'pinia'
import { mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import InternalQuoteActivityPanel from '@/components/modules/sales/internal-quote/InternalQuoteActivityPanel.vue'
import { useInternalQuoteDeskStore } from '@/stores/internalQuoteDesk'
import type { InternalQuote } from '@/types/internalQuoteDesk'

function quote(): InternalQuote {
  return {
    id: 'quote-fx-1',
    headerRevision: 1,
    fxRmbHkd: 0.85,
    fxHkdUsd: 7.8,
    fxRmbUsd: 7.75,
    factoryPriceHkd: 100,
    quantity: 10000,
    targetCustomerPrice: '无',
    formulaVersion: 'rr2-2026-v1',
    referenceSnapshotId: 'IQREF-1',
    activities: [],
    comments: [],
    viewRecords: [],
  } as InternalQuote
}

function savedPricingQuote(markup = 1.2, revision = 1, packagingRemark = '原包装'): InternalQuote {
  return {
    ...quote(),
    rr2CostSummary: { shippingPricing: { markup, miscRatio: .02,
      markupTiers: [3000, 5000, 10000].map(moq => ({ moq, markup, isActive: moq === 10000, includeInOutput: true })),
    } } as never,
    sections: [{ code: 'sales', revision, payload: { remark: packagingRemark, shipping: { markup_x: markup, misc_ratio: .02 } } }] as never,
  }
}

describe('InternalQuoteActivityPanel reference FX editor', () => {
  beforeEach(() => setActivePinia(createPinia()))

  it('lets an authorized business user edit and emits normalized quote-scoped FX values', async () => {
    const wrapper = mount(InternalQuoteActivityPanel, {
      props: { quote: quote(), readOnly: true, canEditFx: true },
    })

    await wrapper.get('[data-testid="edit-reference-fx"]').trigger('click')
    expect(wrapper.get<HTMLInputElement>('[data-testid="fx-rmb-hkd"]').element.value).toBe('0.85')
    expect(wrapper.get<HTMLInputElement>('[data-testid="fx-hkd-usd"]').element.value).toBe('7.80')
    expect(wrapper.get('[data-testid="fx-rmb-hkd"]').attributes('step')).toBe('0.01')
    await wrapper.get('[data-testid="fx-rmb-hkd"]').setValue('0.9')
    await wrapper.get('[data-testid="fx-hkd-usd"]').setValue('7.9')
    await wrapper.get('[data-testid="save-reference-fx"]').trigger('click')

    expect(wrapper.emitted('updateFx')).toEqual([[{ revision: 1, rmbHkd: '0.90', hkdUsd: '7.90' }]])
  })

  it('hides editing from read-only users and rejects non-positive rates', async () => {
    const readOnly = mount(InternalQuoteActivityPanel, { props: { quote: quote(), readOnly: true } })
    expect(readOnly.find('[data-testid="edit-reference-fx"]').exists()).toBe(false)

    const editable = mount(InternalQuoteActivityPanel, { props: { quote: quote(), canEditFx: true } })
    await editable.get('[data-testid="edit-reference-fx"]').trigger('click')
    await editable.get('[data-testid="fx-rmb-hkd"]').setValue('0')
    expect(editable.text()).toContain('RMB→HKD汇率必须大于 0')
    expect(editable.get('[data-testid="save-reference-fx"]').attributes('disabled')).toBeDefined()
    await editable.get('[data-testid="fx-rmb-hkd"]').setValue('0.851')
    expect(editable.text()).toContain('RMB→HKD汇率最多保留 2 位小数')
  })

  it('includes edited FX in whole-product save without requiring a separate FX save', async () => {
    const wrapper = mount(InternalQuoteActivityPanel, { props: { quote: { ...savedPricingQuote(), headerRevision: 7 }, canEditFx: true, canEditMarkup: true } })
    await wrapper.get('[data-testid="edit-reference-fx"]').trigger('click')
    await wrapper.get('[data-testid="fx-rmb-hkd"]').setValue('0.84')
    await wrapper.get('[data-testid="live-quote-markup-2"]').setValue('1.15')
    expect(wrapper.vm.getPricingDraft()).toMatchObject({ activeMarkup: 1.15 })
    expect(wrapper.vm.getFxDraft()).toEqual({ revision: 7, rmbHkd: '0.84', hkdUsd: '7.80' })
    await wrapper.get('[data-testid="fx-rmb-hkd"]').setValue('0')
    expect(() => wrapper.vm.getFxDraft()).toThrow('必须大于 0')
    wrapper.unmount()
  })

  it('retains newer FX input and acknowledges a save even if the detail refresh is unavailable', async () => {
    const wrapper = mount(InternalQuoteActivityPanel, { props: { quote: { ...quote(), headerRevision: 7 }, canEditFx: true } })
    await wrapper.get('[data-testid="edit-reference-fx"]').trigger('click')
    await wrapper.get('[data-testid="fx-rmb-hkd"]').setValue('0.84')
    const submitted = wrapper.vm.getFxDraft()!
    await wrapper.get('[data-testid="fx-rmb-hkd"]').setValue('0.83')
    await wrapper.setProps({ quote: { ...quote(), fxRmbHkd: .84, headerRevision: 8, referenceSnapshotId: 'REF-2' } })
    wrapper.vm.acceptSavedFx(submitted, 8)
    expect(wrapper.vm.getFxDraft()).toEqual({ revision: 8, rmbHkd: '0.83', hkdUsd: '7.80' })
    wrapper.vm.acceptSavedFx(wrapper.vm.getFxDraft()!, 9)
    expect(wrapper.vm.hasUnsavedChanges()).toBe(false)
    expect(wrapper.vm.getFxDraft()).toBeUndefined()
    wrapper.unmount()
  })

  it('keeps the original header revision when another user changes FX during local editing', async () => {
    const wrapper = mount(InternalQuoteActivityPanel, { props: { quote: { ...quote(), headerRevision: 7 }, canEditFx: true } })
    await wrapper.get('[data-testid="edit-reference-fx"]').trigger('click')
    await wrapper.get('[data-testid="fx-rmb-hkd"]').setValue('0.84')
    await wrapper.setProps({ quote: { ...quote(), fxRmbHkd: .88, headerRevision: 8, referenceSnapshotId: 'REF-2' } })
    expect(wrapper.vm.getFxDraft()).toEqual({ revision: 7, rmbHkd: '0.84', hkdUsd: '7.80' })
    wrapper.unmount()
  })

  it('shows live quote price, editable markup, saved cost baseline, and proximity color depth', async () => {
    const store = useInternalQuoteDeskStore()
    store.livePreviewQuoteId = 'quote-fx-1'
    store.livePreviewSectionCode = 'engineering'
    store.liveCostPreview = {
      quote_id: 'quote-fx-1',
      calculations: { engineering: { status: 'valid', totals: { total_hkd: '117.0000' } } },
      warnings: [],
      saved_factory_price_hkd: '100.0000',
      preview_factory_price_hkd: '117.0000',
      delta_hkd: '17.0000',
      components_hkd: { hardware_hkd: '117.0000' },
      rr2_cost_summary: {} as never,
      formula_version: 'rr2-2026-v1',
      reference_snapshot_id: 'IQREF-1',
      generated_at: '2026-07-19 12:00:00',
    }
    const liveQuote = quote()
    liveQuote.targetCustomerPrice = 'USD 20'

    const wrapper = mount(InternalQuoteActivityPanel, { props: { quote: liveQuote, canEditMarkup: true } })

    expect(wrapper.get('[data-testid="live-quote-hkd"]').text()).toBe('HKD 143.27')
    expect(wrapper.get('[data-testid="live-cost-hkd"]').text()).toBe('HKD 117.00')
    expect(wrapper.get<HTMLInputElement>('[data-testid="live-quote-markup-moq-0"]').element.value).toBe('3000')
    expect(wrapper.get<HTMLInputElement>('[data-testid="live-quote-markup-moq-1"]').element.value).toBe('5000')
    expect(wrapper.get<HTMLInputElement>('[data-testid="live-quote-markup-moq-2"]').element.value).toBe('10000')
    expect(wrapper.get<HTMLInputElement>('[data-testid="live-quote-markup-2"]').element.value).toBe('1.20')
    expect(wrapper.get('.quote-markup-tier-row.active').text()).toContain('本单采用')
    expect(wrapper.get<HTMLInputElement>('[data-testid="live-quote-misc"]').element.value).toBe('2.00')
    expect(wrapper.get('[data-testid="live-quote-settlement"]').text()).toBe('0.9800')
    expect(wrapper.text()).toContain('实时试算 · 未保存')
    expect(wrapper.text()).toContain('RMB 121.78')
    expect(wrapper.text()).toContain('USD 18.37')
    expect(wrapper.get('[data-testid="target-price-gap"]').text()).toContain('目标余量 USD 1.6327')
    expect(wrapper.text()).toContain('已保存成本 HKD 100.00 · 成本变化 +17.00')

    await wrapper.get('[data-testid="live-quote-markup-2"]').setValue('1.33')
    expect(wrapper.emitted('previewMarkup')?.at(-1)).toEqual([1.33])
    expect(wrapper.get('[data-testid="live-quote-hkd"]').text()).toBe('HKD 158.79')
    expect(wrapper.get('[data-testid="target-price-gap"]').text()).toContain('已超目标 USD 0.3571')
    expect(wrapper.get('.quote-live-cost').classes()).toContain('proximity-4')

    await wrapper.get('[data-testid="live-quote-markup-moq-2"]').setValue('12000')
    expect(wrapper.get('[data-testid="live-quote-hkd"]').text()).toBe('HKD 158.79')
    expect(wrapper.findAll('.quote-markup-tier-row')[2]!.classes()).toContain('active')
    await wrapper.get('[data-testid="select-quote-markup-tier-1"]').trigger('click')
    expect(wrapper.get('[data-testid="live-quote-hkd"]').text()).toBe('HKD 143.27')
    expect(wrapper.findAll('.quote-markup-tier-row')[1]!.classes()).toContain('active')
    await wrapper.get('[data-testid="live-quote-markup-1"]').setValue('1.50')
    expect(wrapper.get('[data-testid="target-price-gap"]').text()).toContain('已超目标 USD 2.9592')
    expect(wrapper.get('.quote-live-cost').classes()).toContain('over')
    expect(wrapper.text()).toContain('跟客可主动选择本单采用的 MOQ 档')
  })

  it('saves normalized markup and misc ratio together for authorized users', async () => {
    const wrapper = mount(InternalQuoteActivityPanel, {
      props: { quote: quote(), readOnly: true, canEditMarkup: true },
    })
    const saveButton = wrapper.get('[data-testid="save-quote-markup"]')
    expect(saveButton.attributes('disabled')).toBeDefined()

    await wrapper.get('[data-testid="select-quote-markup-tier-0"]').trigger('click')
    await wrapper.get('[data-testid="output-quote-markup-tier-1"]').setValue(false)
    await wrapper.get('[data-testid="live-quote-markup-0"]').setValue('1.15')
    await wrapper.get('[data-testid="live-quote-misc"]').setValue('3.5')
    expect(wrapper.get('[data-testid="live-quote-settlement"]').text()).toBe('0.9650')
    expect(saveButton.attributes('disabled')).toBeUndefined()
    await saveButton.trigger('click')

    expect(wrapper.emitted('updateMarkup')).toEqual([[
      {
        markupTiers: [
          { moq: '3000', markup: '1.15', includeInOutput: true },
          { moq: '5000', markup: '1.20', includeInOutput: false },
          { moq: '10000', markup: '1.20', includeInOutput: true },
        ],
        selectedMoq: '3000',
        miscRatio: '0.0350',
      },
    ]])
  })

  it('does not present the Hape subtotal without molding as a complete quotation', () => {
    const incomplete = {
      ...quote(), factoryPriceHkd: 18.032, pricingComplete: false,
      incompleteSections: [{ sectionCode: 'molding', sectionName: '啤机部', reason: '工程资料已更新，需重新核价' }],
    }
    const wrapper = mount(InternalQuoteActivityPanel, { props: { quote: incomplete } })
    expect(wrapper.find('[data-testid="live-quote-hkd"]').exists()).toBe(false)
    expect(wrapper.text()).toContain('报价待核完整')
    expect(wrapper.text()).toContain('啤机部：工程资料已更新，需重新核价')
    expect(wrapper.text()).toContain('已核算部分成本')
    expect(wrapper.get('[data-testid="live-cost-hkd"]').text()).toBe('HKD 18.03')
  })

  it('uses the authoritative complete factory quotation including molding', () => {
    const wrapper = mount(InternalQuoteActivityPanel, { props: {
      quote: { ...quote(), factoryPriceHkd: 45.28, pricingComplete: true, authoritativeFactoryQuoteHkd: 51.7486 },
    } })
    expect(wrapper.get('[data-testid="live-quote-hkd"]').text()).toBe('HKD 51.75')
  })

  it('keeps invalid markup visible on blur and confirms large rates before either save', async () => {
    const wrapper = mount(InternalQuoteActivityPanel, { props: { quote: quote(), canEditMarkup: true } })
    const input = wrapper.get<HTMLInputElement>('[data-testid="live-quote-markup-2"]')
    for (const value of ['116', '1.167', '0']) {
      await input.setValue(value)
      await input.trigger('blur')
      expect(input.element.value).toBe(value)
      expect(wrapper.get('[data-testid="save-quote-markup"]').attributes('disabled')).toBeDefined()
      expect(() => wrapper.vm.getPricingDraft()).toThrow()
    }
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    await input.setValue('3.10')
    await wrapper.get('[data-testid="save-quote-markup"]').trigger('click')
    expect(wrapper.emitted('updateMarkup')).toBeUndefined()
    expect(() => wrapper.vm.getPricingDraft()).toThrow('已取消保存')
    confirm.mockRestore()
    wrapper.unmount()
  })

  it('exposes sidebar changes to the whole-product save and rejects invalid inputs', async () => {
    const wrapper = mount(InternalQuoteActivityPanel, { props: { quote: quote(), canEditMarkup: true } })
    await wrapper.get('[data-testid="live-quote-markup-2"]').setValue('1.12')
    expect(wrapper.vm.hasUnsavedChanges()).toBe(true)
    expect(wrapper.text()).toContain('报价设置试算 · 未保存')
    expect(wrapper.vm.getPricingDraft()).toMatchObject({ activeMarkup: 1.12, selectedMoq: 10000, miscRatio: .02 })
    await wrapper.get('[data-testid="live-quote-markup-2"]').setValue('')
    expect(wrapper.vm.hasUnsavedChanges()).toBe(true)
    expect(() => wrapper.vm.getPricingDraft()).toThrow('码数')
  })

  it('preserves historical two-tier quotations and validates edits without inserting a third tier', async () => {
    const historical = savedPricingQuote()
    historical.rr2CostSummary!.shippingPricing.markupTiers = historical.rr2CostSummary!.shippingPricing.markupTiers!.slice(1)
    const wrapper = mount(InternalQuoteActivityPanel, { props: { quote: historical, canEditMarkup: true } })
    expect(wrapper.vm.hasUnsavedChanges()).toBe(false)
    expect(wrapper.vm.getPricingDraft()).toBeUndefined()
    await wrapper.get('[data-testid="live-quote-markup-0"]').setValue('1.33')
    expect(wrapper.vm.hasUnsavedChanges()).toBe(true)
    expect(wrapper.vm.getPricingDraft()?.markupTiers).toEqual([
      { moq: 5000, markup_x: 1.33, include_in_output: true },
      { moq: 10000, markup_x: 1.2, include_in_output: true },
    ])
    await wrapper.get('[data-testid="live-quote-markup-0"]').setValue('0')
    expect(() => wrapper.vm.getPricingDraft()).toThrow('码数')
    await wrapper.get('[data-testid="live-quote-markup-0"]').setValue('1.20')
    expect(wrapper.vm.hasUnsavedChanges()).toBe(false)
    await wrapper.setProps({ quote: savedPricingQuote(1.3, 2) })
    expect(wrapper.get<HTMLInputElement>('[data-testid="live-quote-markup-2"]').element.value).toBe('1.30')
    expect(wrapper.vm.getPricingDraft()).toBeUndefined()
    wrapper.unmount()
  })

  it.each([1, 4, 10, 11])('validates %i ordinary MOQ tiers against the server limit', async count => {
    const current = savedPricingQuote()
    current.rr2CostSummary!.shippingPricing.markupTiers = Array.from({ length: count }, (_, i) => ({
      moq: 1000 * (i + 1), markup: 1.2, includeInOutput: true, isActive: i === 0,
    }))
    const wrapper = mount(InternalQuoteActivityPanel, { props: { quote: current, canEditMarkup: true } })
    await wrapper.get('[data-testid="live-quote-markup-0"]').setValue('1.25')
    if (count > 10) expect(() => wrapper.vm.getPricingDraft()).toThrow('1 至 10 档')
    else expect(wrapper.vm.getPricingDraft()?.markupTiers).toHaveLength(count)
    wrapper.unmount()
  })

  it('refreshes clean inputs and the conflict baseline when saved pricing changes', async () => {
    const wrapper = mount(InternalQuoteActivityPanel, { props: { quote: savedPricingQuote(), canEditMarkup: true } })
    await wrapper.setProps({ quote: savedPricingQuote(1.3, 2, '服务端新包装') })
    expect(wrapper.get<HTMLInputElement>('[data-testid="live-quote-markup-2"]').element.value).toBe('1.30')
    expect(wrapper.vm.hasUnsavedChanges()).toBe(false)
    expect(wrapper.vm.getPricingDraft()).toBeUndefined()
    expect(wrapper.vm.getPricingBaseline()).toMatchObject({ revision: 2, payload: { remark: '服务端新包装' } })
  })

  it('refreshes the clean baseline after a non-pricing Sales save before a new pricing edit', async () => {
    const wrapper = mount(InternalQuoteActivityPanel, { props: { quote: savedPricingQuote(), canEditMarkup: true } })
    await wrapper.setProps({ quote: savedPricingQuote(1.2, 2, '本人已保存包装') })
    expect(wrapper.vm.hasUnsavedChanges()).toBe(false)
    await wrapper.get('[data-testid="live-quote-markup-2"]').setValue('1.12')
    expect(wrapper.vm.getPricingDraft()).toMatchObject({ activeMarkup: 1.12 })
    expect(wrapper.vm.getPricingBaseline()).toMatchObject({ revision: 2, payload: { remark: '本人已保存包装' } })
  })

  it('preserves actual local pricing and its original baseline on concurrent Sales refresh', async () => {
    const wrapper = mount(InternalQuoteActivityPanel, { props: { quote: savedPricingQuote(), canEditMarkup: true } })
    await wrapper.get('[data-testid="live-quote-markup-2"]').setValue('1.15')
    await wrapper.setProps({ quote: savedPricingQuote(1.3, 2, '别人已保存包装') })
    expect(wrapper.get<HTMLInputElement>('[data-testid="live-quote-markup-2"]').element.value).toBe('1.15')
    expect(wrapper.vm.hasUnsavedChanges()).toBe(true)
    expect(wrapper.vm.getPricingBaseline()).toMatchObject({ revision: 1, payload: { remark: '原包装' } })
    expect(() => wrapper.vm.getPricingDraft()).toThrow('业务资料已有新版本')
    const save = wrapper.get('[data-testid="save-quote-markup"]')
    expect(save.attributes('disabled')).toBeDefined()
    await save.trigger('click')
    expect(wrapper.emitted('updateMarkup')).toBeUndefined()
    await wrapper.get('.quote-markup-feedback button').trigger('click')
    expect(wrapper.get<HTMLInputElement>('[data-testid="live-quote-markup-2"]').element.value).toBe('1.30')
    expect(wrapper.vm.hasUnsavedChanges()).toBe(false)
    expect(wrapper.vm.getPricingBaseline().revision).toBe(2)
  })

  it('acknowledges its own save while retaining newer pricing typed during the request', async () => {
    const wrapper = mount(InternalQuoteActivityPanel, { props: { quote: savedPricingQuote(), canEditMarkup: true } })
    await wrapper.get('[data-testid="live-quote-markup-2"]').setValue('1.15')
    const submitted = wrapper.vm.getPricingDraft()!
    await wrapper.get('[data-testid="live-quote-markup-2"]').setValue('1.17')
    const saved = savedPricingQuote(1.2, 2)
    saved.rr2CostSummary!.shippingPricing.markup = 1.15
    saved.rr2CostSummary!.shippingPricing.markupTiers[2]!.markup = 1.15
    await wrapper.setProps({ quote: saved })
    wrapper.vm.acceptSavedPricing(submitted)
    expect(wrapper.get<HTMLInputElement>('[data-testid="live-quote-markup-2"]').element.value).toBe('1.17')
    expect(wrapper.vm.hasUnsavedChanges()).toBe(true)
    expect(wrapper.vm.getPricingBaseline().revision).toBe(2)
    await wrapper.get('[data-testid="live-quote-markup-2"]').setValue('1.15')
    expect(wrapper.vm.hasUnsavedChanges()).toBe(false)
  })

  it('clears the emitted trial after an unchanged submitted pricing draft is acknowledged', async () => {
    const wrapper = mount(InternalQuoteActivityPanel, { props: { quote: savedPricingQuote(), canEditMarkup: true } })
    await wrapper.get('[data-testid="live-quote-markup-2"]').setValue('1.15')
    const submitted = wrapper.vm.getPricingDraft()!
    const saved = savedPricingQuote(1.2, 2)
    saved.rr2CostSummary!.shippingPricing.markup = 1.15
    saved.rr2CostSummary!.shippingPricing.markupTiers[2]!.markup = 1.15
    await wrapper.setProps({ quote: saved })
    wrapper.vm.acceptSavedPricing(submitted)
    await wrapper.vm.$nextTick()
    expect(wrapper.vm.hasUnsavedChanges()).toBe(false)
    expect(wrapper.emitted('pricingDraft')?.at(-1)).toEqual([undefined])
  })

  it('hides a partial live preview even when its edited department alone is valid', () => {
    const store = useInternalQuoteDeskStore()
    store.livePreviewQuoteId = 'quote-fx-1'
    store.liveCostPreview = {
      quote_id: 'quote-fx-1', calculations: { sales: { status: 'valid' } }, pricing_complete: false,
      incomplete_sections: [{ section_code: 'molding', section_name: '啤机部', reason: '材料料型未匹配' }],
      saved_factory_price_hkd: '18.032', preview_factory_price_hkd: '18.032',
    } as never
    const wrapper = mount(InternalQuoteActivityPanel, { props: { quote: quote() } })
    expect(wrapper.find('[data-testid="live-quote-hkd"]').exists()).toBe(false)
    expect(wrapper.text()).toContain('啤机部：材料料型未匹配')
  })

  it('validates markup precision, explains locked sales states, and hides persistence from viewers', async () => {
    const wrapper = mount(InternalQuoteActivityPanel, {
      props: { quote: quote(), canEditMarkup: true },
    })
    await wrapper.get('[data-testid="live-quote-markup-2"]').setValue('1.155')
    expect(wrapper.text()).toContain('码数最多保留 2 位小数')
    expect(wrapper.get('[data-testid="save-quote-markup"]').attributes('disabled')).toBeDefined()

    await wrapper.get('[data-testid="live-quote-markup-2"]').setValue('1.20')
    await wrapper.get('[data-testid="live-quote-misc"]').setValue('2.555')
    expect(wrapper.text()).toContain('杂项率最多保留 2 位小数')
    expect(wrapper.get('[data-testid="save-quote-markup"]').attributes('disabled')).toBeDefined()

    await wrapper.get('[data-testid="live-quote-misc"]').setValue('101')
    expect(wrapper.text()).toContain('杂项率必须大于等于 0% 且小于 100%')
    expect(wrapper.get('[data-testid="live-quote-settlement"]').text()).toBe('—')

    await wrapper.get('[data-testid="live-quote-misc"]').setValue('100')
    expect(wrapper.text()).toContain('杂项率必须大于等于 0% 且小于 100%')
    expect(wrapper.get('[data-testid="save-quote-markup"]').attributes('disabled')).toBeDefined()

    await wrapper.get('[data-testid="live-quote-misc"]').setValue('2.00')
    await wrapper.setProps({ markupBlockedReason: '请先重开业务部分段。' })
    await wrapper.get('[data-testid="live-quote-markup-2"]').setValue('1.15')
    expect(wrapper.text()).toContain('请先重开业务部分段')
    expect(wrapper.get('[data-testid="save-quote-markup"]').attributes('disabled')).toBeDefined()

    const viewer = mount(InternalQuoteActivityPanel, { props: { quote: quote() } })
    expect(viewer.find('[data-testid="save-quote-markup"]').exists()).toBe(false)
    for (const testId of ['live-quote-markup-moq-0', 'live-quote-markup-0', 'select-quote-markup-tier-0', 'live-quote-misc']) {
      expect(viewer.get(`[data-testid="${testId}"]`).attributes('disabled')).toBeDefined()
    }
  })

  it('acknowledges JustPlay equal multipliers without re-submitting the old hidden MOQ tier', async () => {
    const product = savedPricingQuote()
    product.sections = [{ code: 'sales', revision: 4, payload: {
      pricing_mode: 'component',
      pricing_components: [{ id: 'component-01', name: '主体' }, { id: 'component-02', name: '配件1' }],
    } }] as InternalQuote['sections']
    const wrapper = mount(InternalQuoteActivityPanel, { props: { quote: product, canEditMarkup: true } })
    for (const index of [0, 1, 2]) {
      await wrapper.get('[data-testid="live-quote-component-markup-' + index + '"]').setValue('1.16')
    }
    const draft = wrapper.vm.getPricingDraft()!
    expect(draft.markupTiers.map(row => row.markup_x)).toEqual([1.2, 1.2, 1.16])
    await wrapper.get('[data-testid="save-quote-markup"]').trigger('click')
    expect(wrapper.emitted('updateMarkup')?.[0]?.[0]).toMatchObject({
      markupTiers: [{ markup: '1.20' }, { markup: '1.20' }, { markup: '1.16' }],
    })
    const saved = JSON.parse(JSON.stringify(product)) as InternalQuote
    saved.sections[0]!.revision++
    saved.sections[0]!.payload = { pricing_mode: 'component',
      pricing_components: [{ id: 'component-01', name: '主体', markup_x: 1.16 }, { id: 'component-02', name: '配件1', markup_x: 1.16 }],
      shipping: { packaging_markup_x: 1.16 } }
    saved.rr2CostSummary.shippingPricing.markupTiers[2]!.markup = 1.16
    await wrapper.setProps({ quote: saved })
    wrapper.vm.acceptSavedPricing(draft)
    expect(wrapper.vm.getPricingDraft()).toBeUndefined()
    expect(wrapper.get<HTMLInputElement>('[data-testid="live-quote-component-markup-1"]').element.value).toBe('1.16')
    wrapper.unmount()
  })

  it('replaces MOQ editing with JustPlay component multipliers', async () => {
    const componentQuote = quote()
    componentQuote.sections = [{ code: 'sales', payload: {
      pricing_mode: 'component',
      pricing_components: [
        { id: 'component-01', name: '主体', markup_x: 1.15 },
        { id: 'component-02', name: '镜子' },
      ],
      shipping: { markup_x: 1.15, packaging_markup_x: 1.25 },
    } }] as InternalQuote['sections']
    componentQuote.rr2CostSummary = {
      shippingPricing: {
        markup: 1.15,
        miscRatio: .03,
        markupTiers: [],
        activeMarkupMoq: 10000,
        pricingMode: 'component',
        pricingGroups: [
          { id: 'component-01', name: '主体', costHkd: 60, pricingBaseHkd: 60, markup: 1.15, settlement: .97, quotedHkd: 71.134, inheritsMainMarkup: false },
          { id: 'component-02', name: '镜子', costHkd: 40, pricingBaseHkd: 40, markup: 1.15, settlement: .97, quotedHkd: 47.423, inheritsMainMarkup: true },
        ],
        globalPricing: { costHkd: 15, pricingBaseHkd: 15, markup: 1.25, settlement: .97, quotedHkd: 19.33 },
        customerSuppliedHkd: 1.234,
      },
    } as InternalQuote['rr2CostSummary']

    const wrapper = mount(InternalQuoteActivityPanel, { props: { quote: componentQuote, canEditMarkup: true } })
    expect(wrapper.get('[data-testid="live-quote-hkd"]').text()).toBe(`HKD ${((60 * 1.15 + 40 * 1.15 + 15 * 1.25) / .97 + 1.234).toFixed(2)}`)
    expect(wrapper.find('[data-testid="live-quote-markup-moq-0"]').exists()).toBe(false)
    expect(wrapper.text()).toContain('JustPlay 分项倍率')
    expect(wrapper.get<HTMLInputElement>('[data-testid="live-quote-component-markup-1"]').element.value).toBe('1.15')
    expect(wrapper.text()).toContain('业务部包装')
    expect(wrapper.get<HTMLInputElement>('[data-testid="live-quote-component-markup-2"]').element.value).toBe('1.25')

    const invalid = wrapper.get<HTMLInputElement>('[data-testid="live-quote-component-markup-1"]')
    await invalid.setValue('116')
    await invalid.trigger('blur')
    expect(invalid.element.value).toBe('116')
    expect(() => wrapper.vm.getPricingDraft()).toThrow('9.99')
    await wrapper.get('[data-testid="live-quote-component-markup-1"]').setValue('1.05')
    await wrapper.get('[data-testid="live-quote-component-markup-2"]').setValue('1.30')
    expect(wrapper.get('[data-testid="live-quote-hkd"]').text()).toBe(`HKD ${((60 * 1.15 + 40 * 1.05 + 15 * 1.30) / .97 + 1.234).toFixed(2)}`)
    await wrapper.get('[data-testid="save-quote-markup"]').trigger('click')
    expect(wrapper.emitted('updateMarkup')?.[0]?.[0]).toMatchObject({
      miscRatio: '0.0300',
      componentMarkups: [
        { id: 'component-01', markup: '1.15' },
        { id: 'component-02', markup: '1.05' },
        { id: 'sales-packaging', markup: '1.30' },
      ],
    })
  })
})
