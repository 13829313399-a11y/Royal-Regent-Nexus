import { reactive } from 'vue'
import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import InternalQuoteSectionForm from '@/components/modules/sales/internal-quote/InternalQuoteSectionForm.vue'
import { normalizeInternalQuotePayload, type SalesPayload } from '@/lib/internalQuoteSectionPayload'

describe('InternalQuoteSectionForm Caixing fields', () => {
  it('initializes each tooling price, retains edits including zero, and restores the default when cleared', async () => {
    const model = reactive(normalizeInternalQuotePayload('engineering', { molds: [
      { mold_no: 'M1', cost_rmb: 84, quantity: 4 },
      { mold_no: 'M2', cost_rmb: 42, caixing_customer_mold_cost_hkd: 65 },
    ] }))
    const wrapper = mount(InternalQuoteSectionForm, { props: {
      code: 'engineering', customer: '彩星', factoryId: 'huaxing', rmbHkdRate: 0.84, modelValue: model,
    } })
    const fields = () => wrapper.findAll<HTMLInputElement>('input[aria-label="报客模价 HKD"]')
    expect(fields().map(field => field.element.value)).toEqual(['100', '65'])
    await fields()[0]!.setValue('0')
    await wrapper.setProps({ rmbHkdRate: 0.8 })
    expect(fields()[0]!.element.value).toBe('0')
    expect(normalizeInternalQuotePayload('engineering', JSON.parse(JSON.stringify(model))).molds[0]).toMatchObject({
      caixing_mold_price_mode: 'manual', caixing_customer_mold_cost_hkd: 0, cost_rmb: 84,
    })
    await fields()[0]!.setValue('')
    expect(fields()[0]!.element.value).toBe('105')
    await wrapper.setProps({ disabled: true })
    expect(fields()[0]!.element.disabled).toBe(true)
    await wrapper.setProps({ customer: '其他客' })
    expect(fields()).toHaveLength(0)
  })

  it('only asks for ambiguous or missing material codes and retains the choice with its source', async () => {
    const payload = reactive(normalizeInternalQuotePayload('molding', {
      injection_lines: [
        { item: '壳', material: 'ABS', grade: '750SW', cavity: '2', sets: 2, target_output: 4800, machine_code: '18A' },
        { item: '手', material: 'PVC', grade: '普通本白', cavity: '2', sets: 2, target_output: 4800, machine_code: '18A' },
      ], blow_lines: [],
    }))
    const wrapper = mount(InternalQuoteSectionForm, { props: { code: 'molding', customer: '彩星', factoryId: 'huaxing',
      modelValue: payload, caixingSales: { product_type: 'plastic', item_number: '0017', item_name: '', quote_date: '', markup_rate_override: null } } })
    expect(wrapper.find('select[aria-label="第 1 行客户材料编号"]').exists()).toBe(false)
    const choice = wrapper.get('select[aria-label="第 2 行客户材料编号"]')
    expect(choice.findAll('option').map(option => option.element.value)).toEqual(['0', '2', '14'])
    await choice.setValue('14')
    const restored = normalizeInternalQuotePayload('molding', JSON.parse(JSON.stringify(payload)))
    expect(restored.injection_lines).toMatchObject([{}, { caixing_material_choice: { code: 14 } }])
    expect(wrapper.text()).toContain('0017')
    await wrapper.setProps({ caixingSales: { product_type: 'plush', item_number: '0018', item_name: '', quote_date: '', markup_rate_override: null } })
    expect((wrapper.get('select[aria-label="第 2 行客户材料编号"]').element as HTMLSelectElement).value).toBe('0')
    expect(wrapper.text()).toContain('0018')
    await wrapper.setProps({ disabled: true })
    expect(wrapper.find('select[aria-label="第 2 行客户材料编号"]').exists()).toBe(false)
  })

  it('offers an unused quote-specific code only when two ABS grades need distinct prices', async () => {
    const model = reactive(normalizeInternalQuotePayload('molding', { injection_lines: [
      { item: '甲', material: 'ABS', grade: 'A' }, { item: '乙', material: 'ABS', grade: 'B' },
    ] }))
    const wrapper = mount(InternalQuoteSectionForm, { props: { code: 'molding', customer: '彩星', factoryId: 'huaxing',
      modelValue: model, referenceSnapshot: { material_prices: { 'ABS|A': '8', 'ABS|B': '9' } } } })
    expect(wrapper.find('select[aria-label="第 1 行客户材料编号"]').exists()).toBe(false)
    const select = wrapper.get('select[aria-label="第 2 行客户材料编号"]')
    expect(select.text()).toContain('同料不同价')
    await select.setValue('3')
    expect(model.injection_lines).toMatchObject([{}, { caixing_material_choice: { material: 'ABS', grade: 'B', code: 3 } }])
  })

  it('keeps only customer-specific metadata and reuses the shared carton and cost sections', () => {
    const payload = normalizeInternalQuotePayload('sales', {
      customer_quote_fields: {
        caixing: {
          product_type: 'plastic',
          item_number: '68963',
          item_name: 'Transforming Power Sword',
          quote_date: '2026-06-27',
          carton_length_in: 13,
          cost_rows: [{ group: 'purchase', description: '旧重复行' }],
        },
      },
    }) as unknown as SalesPayload
    const wrapper = mount(InternalQuoteSectionForm, {
      props: {
        code: 'sales',
        customer: '彩星',
        modelValue: payload as unknown as Record<string, unknown>,
        disabled: false,
      },
    })

    expect(wrapper.text()).toContain('彩星客户报价专属资料')
    expect(wrapper.text()).toContain('外箱资料自动读取上方“基础纸箱”')
    expect(wrapper.find('input[aria-label="彩星 Item Number"]').exists()).toBe(true)
    expect(wrapper.find('input[aria-label="彩星 Item Description"]').exists()).toBe(true)
    expect(wrapper.find('input[aria-label="彩星 Quote Date"]').exists()).toBe(true)
    expect(wrapper.find('input[aria-label="彩星本单加价比例"]').exists()).toBe(true)
    expect(wrapper.find('input[aria-label="彩星 Carton Length"]').exists()).toBe(false)
    expect(wrapper.find('input[aria-label="彩星 Carton CUFT"]').exists()).toBe(false)
    expect(wrapper.find('input[aria-label="彩星 Pcs Per Shipper"]').exists()).toBe(false)
    expect(wrapper.find('input[aria-label="彩星 Carton Price"]').exists()).toBe(false)
    expect(wrapper.find('select[aria-label="彩星 Cost Group"]').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('彩星塑胶/毛绒模板分组部分')
    expect(payload.customer_quote_fields.caixing).toEqual({
      product_type: 'plastic',
      item_number: '68963',
      item_name: 'Transforming Power Sword',
      quote_date: '2026-06-27',
      markup_rate_override: null,
    })
  })
})
