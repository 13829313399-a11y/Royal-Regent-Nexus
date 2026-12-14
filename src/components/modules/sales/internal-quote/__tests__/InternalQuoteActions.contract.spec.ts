import { enableAutoUnmount, flushPromises, mount, shallowMount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { normalizeInternalQuotePayload } from '@/lib/internalQuoteSectionPayload'
import { useInternalQuoteDeskStore } from '@/stores/internalQuoteDesk'
import InternalQuoteSectionEditor from '../InternalQuoteSectionEditor.vue'
import InternalQuoteSectionForm from '../InternalQuoteSectionForm.vue'

enableAutoUnmount(afterEach)

function editor(code: string, customer = '示例', factoryId = 'huaxing') {
  const pinia = createPinia()
  setActivePinia(pinia)
  const store = useInternalQuoteDeskStore()
  const quote = { ...store.placeholderQuote, id: 'fixture-quote', customer, factoryId }
  const section = quote.sections.find(item => item.code === code)!
  const download = vi.spyOn(store, 'downloadImportTemplate').mockResolvedValue(undefined)
  const wrapper = shallowMount(InternalQuoteSectionEditor, {
    props: { quote, section, canEdit: true, canReview: false, canRemove: false },
    global: { plugins: [pinia] },
  })
  const action = (label: string) => wrapper.findAll('button').find(b => b.text() === label)
  return { wrapper, action, download }
}

describe('内部报价台办理行为', () => {
  it('opens the attachment picker for an editable section and respects read-only access', async () => {
    const { wrapper, action } = editor('sewing')
    const picker = wrapper.get<HTMLInputElement>('input[type="file"]').element
    const open = vi.spyOn(picker, 'click')
    const upload = action('上传附件')!
    expect(upload.isVisible()).toBe(true)
    await upload.trigger('click')
    expect(open).toHaveBeenCalledOnce()
    await wrapper.setProps({ canEdit: false })
    expect(upload.element.disabled).toBe(true)
    await upload.trigger('click')
    expect(open).toHaveBeenCalledOnce()
  })

  it('keeps the section attachment picker out of sales', () => {
    const { wrapper, action } = editor('sales')
    expect(action('上传附件')).toBeUndefined()
    expect(wrapper.find('input[type="file"]').exists()).toBe(false)
  })

  it.each([
    ['engineering', 'mold', '展兴模具--工模报价表.xlsx', '模具报价单 / 合同'],
    ['engineering', 'hardware', '五金1.xlsx', '五金报价单'],
    ['assembly', 'assembly', '装工.xlsx'],
    ['painting', 'painting', '同系列喷油报价单.xlsx'],
    ['electronic', 'electronic', '电子报价单.xlsx'],
    ['sewing', 'sewing', '车缝报价单.xlsx'],
    ['sewing', 'sewing', '彩星车缝报价单.xlsx', '', '彩星', 'huaxing'],
    ['sewing', 'sewing', '车缝报价单.xlsx', '', '彩星', 'huadeng'],
  ])('selects the correct workbook for %s / %s / %s', async (...args) => {
    const [code, type, file, choice, customer, factory] = args
    const { action, download } = editor(code, customer, factory)
    await action('下载模板')!.trigger('click')
    if (choice) {
      expect(download).not.toHaveBeenCalled()
      await action(choice)!.trigger('click')
    }
    await flushPromises()
    expect(download).toHaveBeenCalledExactlyOnceWith('fixture-quote', type, file)
  })

  it('announces baseline changes and keeps section submission out of whole-quote review', async () => {
    const { wrapper, action } = editor('engineering')
    expect(wrapper.text()).not.toContain('与基准款不同')
    expect(action('申请不适用')).toBeDefined()
    await wrapper.setProps({ differsFromBaseline: true, wholeQuoteReview: true })
    expect(wrapper.text()).toContain('与基准款不同')
    expect(action('申请不适用')).toBeUndefined()
    expect(wrapper.text()).not.toContain('最后更新')
  })

  it('keeps hardware classification and tax fixed while allowing mold cost allocation changes', async () => {
    const modelValue = normalizeInternalQuotePayload('engineering', {
      materials: [{ category: 'hardware', item: '螺丝' }], mold_allocation_enabled: true,
    })
    const form = mount(InternalQuoteSectionForm, { props: { code: 'engineering', modelValue } })
    for (const [field, value] of [['五金类别', '五金'], ['五金税点', '13%']]) {
      const display = form.get('[aria-label="' + field + '"]')
      expect(display.text()).toBe(value)
      expect(display.element.matches('input:enabled, select:enabled, [contenteditable=true]')).toBe(false)
    }
    await form.get('[aria-label="模费分摊套数"]').setValue('1200')
    await form.get('[aria-label="测试费分摊套数"]').setValue('800')
    expect(modelValue).toMatchObject({ amortization_qty: 1200, testing_amortization_qty: 800 })
    await form.get('[aria-label="启用生产模具费用分摊"]').setValue(false)
    expect(modelValue).toMatchObject({ mold_allocation_enabled: false })
    expect(form.find('[aria-label="模费分摊套数"]:enabled').exists()).toBe(false)
  })

  it('identifies costs, taxes and both currencies in the electronic breakdown', () => {
    const modelValue = normalizeInternalQuotePayload('electronic', {})
    const form = mount(InternalQuoteSectionForm, { props: { code: 'electronic', modelValue } })
    const summary = form.findAll('table').find(table => table.text().includes('含税报价 HKD'))!
    const headers = summary.findAll('th').map(cell => cell.text())
    expect(headers).toEqual(expect.arrayContaining([
      '零件成本', '成本合计（不含税）', '含利润价', '抵税差额', '应交税负', '含税报价 RMB', '含税报价 HKD',
    ]))
    const values = summary.get('tbody tr').findAll('td')
    expect(values).toHaveLength(headers.length)
    expect(values.every(cell => cell.text().length > 0)).toBe(true)
  })

  it('identifies the sewing section and adds a group from its header', async () => {
    const modelValue = normalizeInternalQuotePayload('sewing', {})
    const wrapper = mount(InternalQuoteSectionForm, { props: { code: 'sewing', modelValue } })
    const header = wrapper.findAll('header').find(h => h.text().includes('车缝部分'))!
    const add = header.findAll('button').find(b => b.text() === '新增产品组')!
    const products = () => wrapper.findAll('input[aria-label="车缝产品名称"]')
    const before = products().length
    expect(add.isVisible()).toBe(true)
    await add.trigger('click')
    expect(products()).toHaveLength(before + 1)
  })

  it('preserves fractional sewing yardage and rejects negative values at the input', async () => {
    const modelValue = normalizeInternalQuotePayload('sewing', { groups: [{ materials: [{ item: '面料' }] }] })
    const wrapper = mount(InternalQuoteSectionForm, { props: { code: 'sewing', modelValue } })
    const yardage = wrapper.get<HTMLInputElement>('input[aria-label="车缝用量每码"]')
    await yardage.setValue('0.375')
    expect(yardage.element.validity.valid).toBe(true)
    expect(modelValue).toMatchObject({ groups: [{ materials: [{ usage: 0.375 }] }] })
    await yardage.setValue('-1')
    expect(yardage.element.validity.rangeUnderflow).toBe(true)
  })
})
