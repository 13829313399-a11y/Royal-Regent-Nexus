import { flushPromises, shallowMount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { describe, expect, it, vi } from 'vitest'
import type { ApiInternalQuoteImportPreview } from '@/api/internalQuote'
import { useInternalQuoteDeskStore } from '@/stores/internalQuoteDesk'
import InternalQuoteSectionEditor from '../InternalQuoteSectionEditor.vue'

vi.mock('vue-router', () => ({ onBeforeRouteLeave: vi.fn(), onBeforeRouteUpdate: vi.fn() }))

describe('同系列喷油选价', () => {
  it('uses a confirmed workbook in another product and confirms only the chosen preview', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const store = useInternalQuoteDeskStore()
    const quote = { ...store.placeholderQuote, id: 'product-B', productName: '蓝款', batchSize: 2 }
    const section = { ...quote.sections.find(s => s.code === 'painting')!, status: 'draft' as const, revision: 3,
      payload: { rows: [] }, warnings: [], attachments: [], dependencies: [], lines: [] }
    const catalog = { batch_id: 'catalog-B', quote_id: quote.id, import_type: 'painting', source_file_name: '系列.xlsx',
      target_revision: 3, diff_summary: {}, warnings: [], painting_options: [{ row: 5, code: '001', name: '红', detail_count: 1 },
        { row: 21, code: '002', name: '蓝', detail_count: 1 }] } as unknown as ApiInternalQuoteImportPreview
    vi.spyOn(store, 'paintingSources').mockResolvedValue([{ batch_id: 'confirmed-A', file_name: '系列.xlsx', product_name: '红款' }])
    const choose = vi.spyOn(store, 'previewPaintingSource').mockResolvedValueOnce(catalog).mockResolvedValueOnce(
      { ...catalog, batch_id: 'chosen-B', painting_style_row: 21, diff_summary: { painting_total_hkd: '0.7500' }, row_count: 1 })
    const confirm = vi.spyOn(store, 'confirmImport').mockResolvedValue({ section: { department: 'painting', revision: 4, payload: { rows: [] } } })
    const wrapper = shallowMount(InternalQuoteSectionEditor, { props: { quote, section, canEdit: true, canReview: false, canRemove: false },
      global: { plugins: [pinia], stubs: { InternalQuotePaintingStylePicker: false } } })
    await wrapper.findAll('button').find(b => b.text().includes('选用同系列喷油报价'))!.trigger('click')
    await flushPromises()
    await wrapper.get('select[aria-label="选用同系列报价单"]').setValue('confirmed-A')
    await flushPromises()
    expect(wrapper.get('.quote-import-preview button.primary').attributes('disabled')).toBeDefined()
    await wrapper.get('select[aria-label="本款采用的喷油报价"]').setValue('21')
    await flushPromises()
    expect(choose).toHaveBeenLastCalledWith('product-B', 'catalog-B', expect.objectContaining({ revision: 3 }), 21)
    expect(wrapper.text()).toContain('0.7500')
    expect(confirm).not.toHaveBeenCalled()
    await wrapper.get('.quote-import-preview button.primary').trigger('click')
    await flushPromises()
    expect(confirm).toHaveBeenCalledWith('product-B', 'chosen-B', 3, undefined, undefined)
    wrapper.unmount()
  })

  it('assigns both styles to their chosen quotes from one upload and one confirmation', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const store = useInternalQuoteDeskStore()
    const quote = { ...store.placeholderQuote, id: 'A', productName: '第一份', batchSize: 2 }
    const section = { ...quote.sections.find(s => s.code === 'painting')!, status: 'draft' as const, revision: 3,
      payload: { rows: [] }, warnings: [], attachments: [], dependencies: [], lines: [] }
    const preview = { batch_id: 'all-styles', quote_id: 'A', import_type: 'painting', target_revision: 3,
      source_file_name: '系列.xlsx', diff_summary: {}, warnings: [], row_count: 2,
      painting_options: [{ row: 5, name: '红', code: '001', detail_count: 1 }, { row: 21, name: '蓝', code: '002', detail_count: 1 }],
      painting_targets: ['A', 'B'].map((id, index) => ({ quote_id: id, product_name: ['第一份', '第二份'][index], components: [] })) } as unknown as ApiInternalQuoteImportPreview
    const upload = vi.spyOn(store, 'previewImport').mockResolvedValue(preview)
    const confirm = vi.spyOn(store, 'confirmPaintingAllocations').mockResolvedValue({ section: { ...section, revision: 4 } })
    const wrapper = shallowMount(InternalQuoteSectionEditor, { props: { quote, section, canEdit: true, canReview: false, canRemove: false },
      global: { plugins: [pinia], stubs: { InternalQuotePaintingAllocation: false } } })
    const input = wrapper.get('input[type=file]')
    Object.defineProperty(input.element, 'files', { value: [new File(['workbook'], '系列.xlsx')] })
    await input.trigger('change')
    await flushPromises()
    expect(upload).toHaveBeenCalledTimes(1)
    const submit = wrapper.get('.quote-import-preview button.primary')
    await wrapper.get('select[aria-label="第一份 采用的喷油款式"]').setValue('21')
    expect(submit.attributes('disabled')).toBeDefined()
    await wrapper.get('select[aria-label="第二份 采用的喷油款式"]').setValue('5')
    expect(submit.attributes('disabled')).toBeUndefined()
    expect(confirm).not.toHaveBeenCalled()
    await submit.trigger('click')
    await flushPromises()
    expect(confirm).toHaveBeenCalledTimes(1)
    expect(confirm).toHaveBeenCalledWith('A', 'all-styles', 3, { A: { style_row: 21 }, B: { style_row: 5 } })
    wrapper.unmount()
  })
})
