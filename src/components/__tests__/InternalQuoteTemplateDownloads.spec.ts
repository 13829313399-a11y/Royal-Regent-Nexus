import { flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { internalQuoteApi, type ApiInternalQuoteTemplate } from '@/api/internalQuote'
import { useInternalQuoteDeskStore } from '@/stores/internalQuoteDesk'
import Downloads from '../InternalQuoteTemplateDownloads.vue'

const painting: ApiInternalQuoteTemplate = {
  import_type: 'painting', department: 'painting', department_name: '喷油部', title: '同系列喷油报价单',
  note: '单款也可用，含 Panton号', file_name: '同系列喷油报价单.xlsx',
}
const hair: ApiInternalQuoteTemplate = {
  import_type: 'hair', department: 'hair', department_name: '车发部', title: '车发报价单', note: '', file_name: '车发部报价单.xls',
}
const mounted: ReturnType<typeof mount>[] = []
function setup() {
  const pinia = createPinia()
  const store = useInternalQuoteDeskStore(pinia)
  const download = vi.spyOn(store, 'downloadLibraryTemplate').mockResolvedValue()
  const wrapper = mount(Downloads, { attachTo: document.body, props: { factoryId: 'huaxing', factoryName: '华兴' },
    global: { plugins: [pinia], stubs: { DialogPortal: { template: '<slot />' } } } })
  mounted.push(wrapper)
  return { wrapper, download }
}
afterEach(() => {
  for (const wrapper of mounted.splice(0)) wrapper.unmount()
  vi.restoreAllMocks()
})

describe('internal quote template downloads', () => {
  it('loads on demand before a quote is selected and downloads native files and the full ZIP', async () => {
    const list = vi.spyOn(internalQuoteApi, 'listTemplates').mockResolvedValue([painting, hair])
    const { wrapper, download } = setup()
    expect(list).not.toHaveBeenCalled()
    await wrapper.get('.template-trigger').trigger('click')
    await flushPromises()
    expect(list).toHaveBeenCalledWith('huaxing', expect.any(AbortSignal))
    expect(wrapper.get('section[aria-label="喷油部"]').text()).toContain('单款也可用，含 Panton号')
    await wrapper.get('[aria-label="下载车发报价单"]').trigger('click')
    expect(download).toHaveBeenCalledWith('huaxing', 'hair', '车发部报价单.xls', expect.any(AbortSignal))
    await wrapper.get('.bundle-button').trigger('click')
    expect(download).toHaveBeenCalledWith('huaxing', 'bundle', '内部报价模板.zip', expect.any(AbortSignal))
    await wrapper.get('[aria-label="关闭模板下载"]').trigger('click')
    await flushPromises()
    expect(list.mock.calls[0]![1].aborted).toBe(true)
  })

  it('offers retry after an error and never shows a late result from the previous factory', async () => {
    let resolveOld!: (items: ApiInternalQuoteTemplate[]) => void
    const list = vi.spyOn(internalQuoteApi, 'listTemplates')
      .mockRejectedValueOnce(new Error('暂时不可用'))
      .mockReturnValueOnce(new Promise(resolve => { resolveOld = resolve }))
      .mockResolvedValueOnce([])
    const { wrapper } = setup()
    await wrapper.get('.template-trigger').trigger('click')
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('暂时不可用')
    await wrapper.get('.retry-button').trigger('click')
    await wrapper.setProps({ factoryId: 'huadeng', factoryName: '华登' })
    expect(list.mock.calls[1]![1].aborted).toBe(true)
    resolveOld([painting]); await flushPromises()
    expect(wrapper.get('[role="status"]').text()).toContain('暂无可下载模板')
    expect(wrapper.find('section[aria-label="喷油部"]').exists()).toBe(false)
    expect(wrapper.get<HTMLButtonElement>('.bundle-button').element.disabled).toBe(true)
  })

  it('keeps the list available when a download fails', async () => {
    vi.spyOn(internalQuoteApi, 'listTemplates').mockResolvedValue([painting])
    const { wrapper, download } = setup()
    download.mockRejectedValueOnce(new Error('下载超时'))
    await wrapper.get('.template-trigger').trigger('click'); await flushPromises()
    const button = wrapper.get('[aria-label="下载同系列喷油报价单"]')
    await button.trigger('click'); await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('下载超时')
    await button.trigger('click'); await flushPromises()
    expect(download).toHaveBeenCalledTimes(2)
    expect(wrapper.find('[role="alert"]').exists()).toBe(false)
  })

  it('returns keyboard focus to the download entry on Escape', async () => {
    vi.spyOn(internalQuoteApi, 'listTemplates').mockResolvedValue([painting])
    const { wrapper } = setup()
    const trigger = wrapper.get<HTMLButtonElement>('.template-trigger')
    trigger.element.focus()
    await trigger.trigger('click')
    await flushPromises()
    await wrapper.get('[role="dialog"]').trigger('keydown', { key: 'Escape' })
    await vi.waitFor(() => {
      expect(wrapper.find('[role="dialog"]').exists()).toBe(false)
      expect(document.activeElement).toBe(trigger.element)
    })
  })
})
