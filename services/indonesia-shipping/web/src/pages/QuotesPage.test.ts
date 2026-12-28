// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import { api } from '../api/client'
import QuotesPage from './QuotesPage.vue'

vi.mock('../auth/useAuth', () => ({ useAuth: () => ({ canEdit: () => true }) }))
afterEach(() => {
  vi.restoreAllMocks()
})
it('keeps typing and drag-filled rows visible until the filter changes without saving filter state', async () => {
  const data = ['Alpha', 'Beta', 'Alpha'].map((supplier) => ({ supplier, matName: 'Cable' }))
  vi.spyOn(api, 'get').mockResolvedValue({ headers: { 'x-blob-version': '7' }, data })
  const save = vi.spyOn(api, 'put').mockResolvedValue({ headers: { 'x-blob-version': '8' } })
  const wrapper = mount(QuotesPage, { global: { stubs: { ImportTemplateDownload: true } } })
  try {
    await flushPromises()
    await wrapper.get('#quotes-filter-supplier').setValue('Alpha')
    const suppliers = () => wrapper.findAll<HTMLInputElement>('input[name=quote-supplier]')
    expect(suppliers()).toHaveLength(2)
    await suppliers()[0].setValue('First')
    await suppliers()[0].setValue('First changed')
    expect(suppliers().map((input) => input.element.value)).toEqual(['First changed', 'Alpha'])
    expect(wrapper.get('.quote-fill-handle').attributes('tabindex')).toBe('-1')
    const target = suppliers()[1].element.parentElement!
    const event = new Event('drop', { bubbles: true, cancelable: true })
    Object.defineProperty(event, 'dataTransfer', {
      value: { getData: () => JSON.stringify({ rowIndex: 0, field: 'supplier' }) },
    })
    target.dispatchEvent(event)
    await flushPromises()
    expect(suppliers().map((input) => input.element.value)).toEqual(['First changed', 'First changed'])
    expect(wrapper.get('#quotes-filter-supplier').text()).toContain('Alpha')
    await wrapper.get('#quotes-search').setValue('Cable')
    expect(suppliers()).toHaveLength(0)
    await wrapper
      .findAll('button')
      .find((b) => b.text().includes('清除筛选'))!
      .trigger('click')
    expect(suppliers().map((input) => input.element.value)).toEqual(['First changed', 'Beta', 'First changed'])
    await wrapper
      .findAll('button')
      .find((b) => b.text().includes('保存'))!
      .trigger('click')
    expect(save).toHaveBeenCalledTimes(1)
    const payload = JSON.parse(JSON.stringify(save.mock.calls[0][1]))
    expect(payload.map((row: any) => row.supplier)).toEqual(['First changed', 'Beta', 'First changed'])
    expect(JSON.stringify(payload)).not.toContain('Alpha')
  } finally {
    wrapper.unmount()
  }
})
