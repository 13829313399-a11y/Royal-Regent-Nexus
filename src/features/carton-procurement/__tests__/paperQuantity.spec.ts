import { describe, it, expect } from 'vitest'
import { mount } from '@vue/test-utils'
import CartonQuantityRuleInput from '@/components/CartonQuantityRuleInput.vue'
import { cartonReferenceError, ruleForPaperChange, paperDemands, referencesAfterRemoval, reusableQuantityRule, type QuantityPaper } from '../paperQuantity'

const papers = (): QuantityPaper[] => [
  { packaging_type: '普通箱', usage_quantity: 12 },
  { packaging_type: '刀卡', usage_quantity: null, quantity_rule: { mode: 'PER_CARTON', carton_line_no: 1, per_carton_quantity: 3 } },
]
describe('paper demand', () => {
  it('never guesses between two parent boxes or silently uses another card as parent', () => {
    const lines = [
      { packaging_type: '外箱', usage_quantity: 20 },
      { packaging_type: '内箱', usage_quantity: 10 },
      { packaging_type: '平卡', usage_quantity: 20 },
      { packaging_type: '压线卡', usage_quantity: null, quantity_rule: { mode: 'PACKING' as const } },
    ]
    expect(ruleForPaperChange(lines, 3)).toEqual({ mode: 'PER_CARTON', carton_line_no: null, per_carton_quantity: 1 })
    expect(ruleForPaperChange(lines.slice(1), 2)?.carton_line_no).toBe(1)
    expect(ruleForPaperChange(papers(), 1)).toBeUndefined()
    expect(ruleForPaperChange(papers(), 0)).toBeUndefined()
  })
  it('keeps row numbers and requires correction of a historical card-to-card link', async () => {
    const lines: QuantityPaper[] = [
      { packaging_type: '外箱', usage_quantity: 20 },
      { packaging_type: '平卡', usage_quantity: 10 },
      { packaging_type: '啤卡', usage_quantity: null, quantity_rule: { mode: 'PER_CARTON', carton_line_no: 2, per_carton_quantity: 2, manual_quantity: 20 } },
      { packaging_type: '内箱', usage_quantity: 5 },
    ]
    const child = lines[2]!
    const wrapper = mount(CartonQuantityRuleInput, { props: { lines, index: 2, modelValue: child.quantity_rule } })
    const selector = wrapper.get<HTMLSelectElement>('select[aria-label="对应纸箱 3"]')
    expect(Array.from(selector.element.options, item => item.value)).toEqual(['', '1', '4'])
    expect(selector.element.value).toBe('')
    expect(wrapper.emitted('update:modelValue')).toBeUndefined()
    expect(cartonReferenceError(lines)).toContain('第 3 条')
    expect(paperDemands(100, lines)[2]).toEqual({ automatic: 0, actual: 0, error: '请选择对应纸箱' })
    await selector.setValue('1')
    expect(wrapper.emitted('update:modelValue')?.[0]?.[0]).toEqual({ ...child.quantity_rule, carton_line_no: 1 })
    child.quantity_rule = { ...child.quantity_rule!, carton_line_no: 1, manual_quantity: null }
    await wrapper.setProps({ modelValue: child.quantity_rule })
    expect(cartonReferenceError(lines)).toBe('')
    expect(paperDemands(100, lines).map(row => row.actual)).toEqual([5, 10, 10, 20])
    lines[0]!.packaging_type = '刀卡'
    await wrapper.setProps({ lines: [...lines] })
    expect(selector.element.value).toBe('')
    expect(cartonReferenceError(lines)).toContain('第 3 条')
    expect(child.quantity_rule.carton_line_no).toBe(1)
    wrapper.unmount()
  })
  it('retains three-dimensional custom cartons while excluding flat papers from parents', () => {
    const [box, card] = papers()
    for (const name of ['Z型箱', 'A 型 箱', '内盒']) {
      const custom = { ...box!, packaging_type: name, usage_quantity: 24, specification: '30 × 20 × 15 cm' }
      expect(paperDemands(100, [custom, card!]).map(row => row.actual)).toEqual([5, 15])
      expect(cartonReferenceError([{ ...custom, specification: '30*20' }, card!])).toContain('第 2 条')
      expect(cartonReferenceError([{ ...custom, packaging_type: '外箱用啤卡' }, card!])).toContain('第 2 条')
    }
  })
  it('rounds the parent carton first, then multiplies each carton kit', () => {
    expect(paperDemands(1001, papers()).map(line => line.actual)).toEqual([84, 252])
    expect(paperDemands('1.000001', [{ usage_quantity: '1' }])[0]!.actual).toBe(2)
    expect(paperDemands('0.3', [{ usage_quantity: '0.1' }])[0]!.actual).toBe(3)
  })
  it('keeps manual values until restored, including a manually adjusted parent', () => {
    const lines = papers()
    lines[0]!.quantity_rule = { mode: 'PACKING', manual_quantity: 85 }
    expect(paperDemands(1001, lines).map(line => line.actual)).toEqual([85, 255])
    lines[1]!.quantity_rule!.manual_quantity = 260
    expect(paperDemands(2000, lines).map(line => line.actual)).toEqual([85, 260])
    lines[0]!.quantity_rule!.manual_quantity = null
    expect(paperDemands(2000, lines).map(line => line.actual)).toEqual([167, 260])
    lines[1]!.quantity_rule!.manual_quantity = null
    expect(paperDemands(2000, lines).map(line => line.actual)).toEqual([167, 501])
  })
  it('does not silently turn a removed reference into a different carton', () => {
    const line = papers()[1]!
    expect(referencesAfterRemoval(line.quantity_rule, 0)?.carton_line_no).toBeNull()
    expect(referencesAfterRemoval({ mode: 'PER_CARTON', carton_line_no: 3 }, 0)?.carton_line_no).toBe(2)
    line.quantity_rule!.carton_line_no = 2
    expect(paperDemands(1001, papers().slice(1))[0]!.error).toBeTruthy()
    expect(paperDemands(1001, [papers()[0]!, line])[1]!.error).toBeTruthy()
  })
  it('rejects cleared manual quantities and strips overrides from reusable packaging', () => {
    const lines = papers()
    lines[1]!.quantity_rule!.manual_quantity = ''
    expect(paperDemands(1001, lines)[1]!.error).toBeTruthy()
    expect(reusableQuantityRule({ mode: 'PACKING', manual_quantity: 310 })?.manual_quantity).toBeNull()
  })
})
