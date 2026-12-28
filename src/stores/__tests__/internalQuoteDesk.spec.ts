import { createPinia, setActivePinia } from 'pinia'
import { mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { ApiInternalQuote, ApiInternalQuoteSection } from '@/api/internalQuote'
import { useInternalQuoteDeskStore } from '@/stores/internalQuoteDesk'
import type { InternalQuoteSectionCode } from '@/types/internalQuoteDesk'
import InternalQuoteActivityPanel from '@/components/modules/sales/internal-quote/InternalQuoteActivityPanel.vue'

const apiMock = vi.hoisted(() => ({
  list: vi.fn(),
  get: vi.fn(),
  create: vi.fn(),
  cloneDocument: vi.fn(),
  addParticipation: vi.fn(),
  removeParticipation: vi.fn(),
  updateHeader: vi.fn(),
  archiveQuote: vi.fn(),
  listBusinessOwners: vi.fn(),
  listCustomers: vi.fn(),
  createCustomer: vi.fn(),
  updateCustomer: vi.fn(),
  deleteCustomer: vi.fn(),
  getPricingBaseline: vi.fn(),
  updatePricingBaseline: vi.fn(),
  getTimeline: vi.fn(),
  getReferenceSnapshot: vi.fn(),
  getSummary: vi.fn(),
  listAttachments: vi.fn(),
  listExports: vi.fn(),
  saveSection: vi.fn(),
  saveWholeProduct: vi.fn(),
  previewCosts: vi.fn(),
  submitSection: vi.fn(),
  reviewSection: vi.fn(),
  requestSectionNa: vi.fn(),
  reopenSection: vi.fn(),
  syncReferenceSnapshot: vi.fn(),
  updateReferenceFx: vi.fn(),
  updateReferenceMaterials: vi.fn(),
  previewImport: vi.fn(),
  confirmImport: vi.fn(),
  uploadAttachment: vi.fn(),
  uploadProductImage: vi.fn(),
  deleteImportAttachment: vi.fn(),
  deleteSupportingAttachment: vi.fn(),
  uploadComponentImage: vi.fn(),
  listBatchProducts: vi.fn(),
  downloadAttachment: vi.fn(),
  createExport: vi.fn(),
  downloadExport: vi.fn(),
  downloadEngineeringWorkbook: vi.fn(),
  submitFinal: vi.fn(),
  withdrawFinal: vi.fn(),
  reviewFinal: vi.fn(),
  listVersionCandidates: vi.fn(),
  compareVersion: vi.fn(),
}))

vi.mock('@/api/internalQuote', () => ({ internalQuoteApi: apiMock }))

const sectionCodes = ['sales', 'engineering', 'electronic', 'molding', 'painting', 'slush', 'sewing', 'hair', 'assembly']

function section(code: string, index: number): ApiInternalQuoteSection {
  return {
    id: `quote-1-${code}`,
    department: code,
    department_name: `${code}-name`,
    status: index === 0 ? 'approved' : 'draft',
    payload: { source: 'backend' },
    calculation: {
      totals: { total_hkd: index === 0 ? '12.5000' : '0.0000' },
      line_breakdown: index === 0 ? [{ kind: 'tax', item: '后端行', amount_hkd: '12.5000' }] : [],
      warnings: [],
    },
    calculation_status: index === 0 ? 'valid' : 'pending',
    calculation_hash: '',
    calculation_formula_version: 'rr2-2026-v1',
    calculation_reference_snapshot_id: 'REF-1',
    calculated_at: '2026-07-16 10:00',
    dependency_hash: '',
    dependency_status: 'current',
    revision: index === 0 ? 4 : 1,
    is_required: true,
    filled_by: '经办人',
    filled_at: '',
    submitted_by: index === 0 ? '提交人' : '',
    submitted_by_id: index === 0 ? 'submitter' : '',
    submitted_at: '',
    reviewed_by: index === 0 ? '审核人' : '',
    reviewed_at: '',
    review_comment: '',
    updated_at: '2026-07-16 10:00',
  }
}

function quote(overrides: Partial<ApiInternalQuote> = {}): ApiInternalQuote {
  return {
    id: 'quote-1',
    factory_id: 'huaxing',
    workshop_code: 'huaxing-workshop',
    workshop_name: '华兴',
    quote_no: 'IQ-HX-REAL-001',
    product_name: '真实接口产品',
    customer: 'Disney',
    qty: 1000,
    version_label: 'V1',
    status: 'section_reviewing',
    initiator_department: 'engineering',
    business_owner_id: 'owner-1',
    business_owner_name: '业务负责人',
    target_date: '2026-08-31',
    remark: '',
    module_version: 'p4',
    reference_snapshot_id: 'REF-1',
    formula_version: 'rr2-2026-v1',
    header_revision: 2,
    cloned_from_quote_id: '',
    archived_by: '',
    archived_at: '',
    archive_reason: '',
    final_release_status: '',
    final_submission_revision: 0,
    final_submission_manifest: {},
    final_submitted_by: '',
    final_submitted_by_name: '',
    final_submitted_at: '',
    final_reviewed_by: '',
    final_reviewed_by_name: '',
    final_reviewed_at: '',
    final_review_comment: '',
    final_release_revision: 0,
    final_release_invalidated_at: '',
    final_release_invalidation_reason: '',
    created_by: 'engineer-1',
    created_by_name: '工程经办',
    created_at: '2026-07-16 09:00',
    updated_at: '2026-07-16 10:00',
    sections: sectionCodes.map(section),
    ...overrides,
  }
}

function deferred<T>() {
  let resolve!: (value: T) => void
  const promise = new Promise<T>((done) => { resolve = done })
  return { promise, resolve }
}

describe('internal quote desk real API state', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
    apiMock.list.mockResolvedValue([quote()])
    apiMock.listBusinessOwners.mockResolvedValue([{ id: 'owner-1', username: 'owner', display_name: '业务负责人' }])
    apiMock.listCustomers.mockResolvedValue([{
      id: 'customer-1', factory_id: 'huaxing', name: 'Disney', revision: 1,
      created_by: 'system', created_by_name: '系统迁移', created_at: '2026-07-21 10:00:00',
      updated_by: 'system', updated_by_name: '系统迁移', updated_at: '2026-07-21 10:00:00',
    }])
    apiMock.createCustomer.mockResolvedValue({
      id: 'customer-2', factory_id: 'huaxing', name: 'BuzzBee', revision: 1,
      created_by: 'supervisor', created_by_name: '业务主管', created_at: '2026-07-21 11:00:00',
      updated_by: 'supervisor', updated_by_name: '业务主管', updated_at: '2026-07-21 11:00:00',
    })
    apiMock.updateCustomer.mockResolvedValue({
      id: 'customer-2', factory_id: 'huaxing', name: 'BuzzBee Toys', revision: 2,
      created_by: 'supervisor', created_by_name: '业务主管', created_at: '2026-07-21 11:00:00',
      updated_by: 'supervisor', updated_by_name: '业务主管', updated_at: '2026-07-21 11:10:00',
    })
    apiMock.deleteCustomer.mockResolvedValue(undefined)
    apiMock.getPricingBaseline.mockResolvedValue({
      factory_id: 'huaxing', workshop_code: 'huaxing-workshop', workshop_name: '华兴', revision: 0,
      source_type: 'default', updated_by: '', updated_by_name: '', updated_at: '',
      material_prices: [{ material: 'ABS', grade: '750SW', price_hkd_lb: '8.50' }],
      machine_prices: [{ machine_range: '4A-6A', machine: '80T', shift_price_hkd: '940' }],
      freight_routes: [{ route_key: 'hk40', route_name: 'HK 40 柜', capacity_key: 'cap_40', freight_hkd: '8000', lifting_hkd: '0' }],
    })
    apiMock.updatePricingBaseline.mockResolvedValue({
      factory_id: 'huaxing', workshop_code: 'huaxing-workshop', workshop_name: '华兴', revision: 1,
      source_type: 'custom', updated_by: 'supervisor', updated_by_name: '业务主管', updated_at: '2026-07-18 14:00',
      material_prices: [{ material: 'ABS', grade: '750SW', price_hkd_lb: '9.25' }],
      machine_prices: [{ machine_range: '4A-6A', machine: '80T', shift_price_hkd: '999' }],
      freight_routes: [{ route_key: 'hk40', route_name: '香港 40 柜', capacity_key: 'cap_40', freight_hkd: '8200', lifting_hkd: '1200' }],
    })
    apiMock.listBatchProducts.mockResolvedValue([{ quote_id: 'quote-1', status: 'drafting', product_name: '产品', differing_sections: [] }])
    apiMock.get.mockResolvedValue(quote())
    apiMock.getTimeline.mockResolvedValue({
      business_events: [{ id: 'audit-1', department: 'sales', actor_id: 'u1', actor_name: '业务经办', action: 'create', detail: '', old_revision: null, new_revision: 1, reason: '', created_at: '2026-07-16 09:00' }],
      view_records: [{ id: 'view-1', department: '', actor_id: 'u2', actor_name: '浏览人', action: 'view', detail: 'Chrome', old_revision: null, new_revision: null, reason: '', created_at: '2026-07-16 10:00' }],
    })
    apiMock.getReferenceSnapshot.mockResolvedValue({ snapshot: { fx: { rmb_hkd: '0.86', hkd_usd: '7.81', rmb_usd: '7.76' } } })
    apiMock.getSummary.mockResolvedValue({ factory_price_hkd: '88.8000' })
    apiMock.listAttachments.mockResolvedValue([{ id: 'attachment-1', quote_id: 'quote-1', department: 'sales', file_name: '核价依据.xlsx', content_type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', size_bytes: 128, sha256: 'attachment-sha', uploaded_by: 'u1', uploaded_by_name: '业务经办', uploaded_at: '2026-07-16 10:30' }])
    apiMock.listExports.mockResolvedValue([{ id: 'export-1', file_name: '最终放行.xlsx', template_version: 'internal-quote-p4-v1', release_stage: 'p4_final_approved', exported_by: 'u3', exported_by_name: '终审主管', exported_at: '2026-07-16 11:00', sha256: 'abc', status: 'current' }])
    apiMock.create.mockResolvedValue(quote({ id: 'created-1', quote_no: 'IQ-CREATED' }))
    apiMock.cloneDocument.mockResolvedValue(quote({ id: 'clone-1', quote_no: 'IQ-CLONE', status: 'drafting', sections: sectionCodes.map((code, index) => ({ ...section(code, index), status: 'draft', revision: 1 })) }))
    apiMock.saveSection.mockResolvedValue({ ...section('engineering', 1), revision: 2, payload: { molds: [{ item: '模具A' }] } })
    apiMock.saveWholeProduct.mockResolvedValue({ quote: quote(), sections: [] })
    apiMock.addParticipation.mockResolvedValue(quote())
    apiMock.removeParticipation.mockResolvedValue(quote())
    apiMock.updateReferenceFx.mockResolvedValue(quote({ header_revision: 3, reference_snapshot_id: 'REF-2' }))
  })

  it.each([false, true])('saves sidebar FX with department edits and acknowledges the receipt (refresh failure: %s)', async (refreshFails) => {
    const store = useInternalQuoteDeskStore()
    await store.loadQuote('quote-1')
    const wrapper = mount(InternalQuoteActivityPanel, { props: { quote: store.getQuoteById('quote-1')!, canEditFx: true, canEditMarkup: true } })
    await wrapper.get('[data-testid="edit-reference-fx"]').trigger('click')
    await wrapper.get('[data-testid="fx-rmb-hkd"]').setValue('0.90')
    const fx = wrapper.vm.getFxDraft()!
    expect(wrapper.vm.getPricingDraft()).toBeUndefined()
    const saved = { ...section('engineering', 1), revision: 3, payload: { source: 'new' } }
    const receipt = quote({ header_revision: 5, reference_snapshot_id: 'REF-2', sections: [saved] })
    apiMock.saveWholeProduct.mockResolvedValue({ quote: receipt, sections: [saved] })
    apiMock.get.mockResolvedValueOnce(quote())
    if (refreshFails) apiMock.get.mockRejectedValueOnce(new Error('detail unavailable'))
    else apiMock.get.mockResolvedValueOnce(receipt)
    apiMock.getReferenceSnapshot.mockResolvedValue({ snapshot: { fx: { rmb_hkd: '.90', hkd_usd: '7.81' } } })
    const result = await store.saveWholeProductSections('quote-1', [
      { sectionCode: 'engineering', revision: 1, payload: { source: 'new' }, baselinePayload: { source: 'backend' } },
    ], fx)
    expect(apiMock.saveWholeProduct).toHaveBeenCalledWith('quote-1', [
      { sectionCode: 'engineering', revision: 1, payload: { source: 'new' } },
    ], undefined, { revision: 2, rmbHkd: '0.90', hkdUsd: '7.81' })
    expect(apiMock.updateReferenceFx).not.toHaveBeenCalled()
    expect(result.savedHeaderRevision).toBe(5)
    expect(store.getQuoteById('quote-1')).toMatchObject({ fxRmbHkd: .9, headerRevision: 5, referenceSnapshotId: 'REF-2' })
    await wrapper.setProps({ quote: store.getQuoteById('quote-1')! })
    wrapper.vm.acceptSavedFx(fx, result.savedHeaderRevision!)
    expect(wrapper.vm.hasUnsavedChanges()).toBe(false)
    if (refreshFails) expect(store.refreshWarning).toContain('已成功保存')
    wrapper.unmount()
  })

  it('saves an existing dirty department after a separate FX recalculation advances its revision', async () => {
    const store = useInternalQuoteDeskStore()
    await store.loadQuote('quote-1')
    const draft = { sectionCode: 'engineering' as const, revision: 1, payload: { source: 'new' }, baselinePayload: { source: 'backend' } }
    const recalculated = { ...section('engineering', 1), revision: 2 }
    const updated = quote({ header_revision: 3, reference_snapshot_id: 'REF-2', sections: [recalculated] })
    apiMock.updateReferenceFx.mockResolvedValueOnce(updated)
    apiMock.get.mockResolvedValue(updated)
    apiMock.getReferenceSnapshot.mockResolvedValue({ snapshot: { fx: { rmb_hkd: '.90', hkd_usd: '7.90' } } })
    await store.updateReferenceFx('quote-1', 2, '.90', '7.90')
    apiMock.saveWholeProduct.mockResolvedValueOnce({ quote: updated, sections: [{ ...recalculated, revision: 3, payload: draft.payload }] })
    await store.saveWholeProductSections('quote-1', [draft])
    expect(apiMock.saveWholeProduct).toHaveBeenCalledWith('quote-1', [{ sectionCode: 'engineering', revision: 2, payload: draft.payload }])
  })

  it('retains the FX draft after a rejected atomic save without an independent FX write', async () => {
    const store = useInternalQuoteDeskStore()
    await store.loadQuote('quote-1')
    const wrapper = mount(InternalQuoteActivityPanel, { props: { quote: store.getQuoteById('quote-1')!, canEditFx: true } })
    await wrapper.get('[data-testid="edit-reference-fx"]').trigger('click')
    await wrapper.get('[data-testid="fx-rmb-hkd"]').setValue('0.90')
    const fx = wrapper.vm.getFxDraft()!
    apiMock.saveWholeProduct.mockRejectedValueOnce(new Error('报价头版本冲突'))
    await expect(store.saveWholeProductSections('quote-1', [
      { sectionCode: 'engineering', revision: 1, payload: { source: 'new' }, baselinePayload: { source: 'backend' } },
    ], fx)).rejects.toThrow('报价头版本冲突')
    expect(wrapper.vm.getFxDraft()).toEqual(fx)
    expect(store.getQuoteById('quote-1')!.fxRmbHkd).toBe(.86)
    expect(apiMock.updateReferenceFx).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('keeps server formula readiness even when the header is current and summary has no formula warning', async () => {
    const store = useInternalQuoteDeskStore()
    const source = quote({ current_formula_version: 'rr2-2026-v1', formula_recalculation_required: true })
    apiMock.get.mockResolvedValue(source)
    const loaded = await store.loadQuote('quote-1')
    expect(loaded?.formulaVersion).toBe(loaded?.currentFormulaVersion)
    expect(loaded?.formulaRecalculationRequired).toBe(true)
    apiMock.get.mockResolvedValue({ ...source, formula_recalculation_required: false })
    expect((await store.loadQuote('quote-1'))?.formulaRecalculationRequired).toBe(false)
  })

  it('does not restore an earlier actor response after reset and a newer request', async () => {
    const store = useInternalQuoteDeskStore()
    store.activateFactoryContext('huaxing')
    const old = deferred<ApiInternalQuote>()
    apiMock.get.mockReturnValueOnce(old.promise)
    const pending = store.loadQuote('quote-1')
    const oldSequence = store.quoteDetailRequestSequence
    store.resetPrivateContext()
    store.activateFactoryContext('huaxing')
    apiMock.get.mockResolvedValueOnce(quote({ product_name: '当前账号报价' }))
    await store.loadQuote('quote-1')
    old.resolve(quote({ product_name: '旧账号私有报价' }))
    expect(await pending).toBeUndefined()
    expect(store.quoteDetailRequestSequence).toBeGreaterThan(oldSequence)
    expect(store.getQuoteById('quote-1')?.productName).toBe('当前账号报价')
    expect(apiMock.getSummary).toHaveBeenCalledTimes(1)
  })

  it('rejects a foreign native detail before requesting any financial or attachment data', async () => {
    const store = useInternalQuoteDeskStore()
    store.activateFactoryContext('huaxing')
    apiMock.get.mockResolvedValueOnce(quote({ factory_id: 'huakang-b' }))
    expect(await store.loadQuote('quote-1')).toBeUndefined()
    expect(store.quoteDetailVerifiedId).toBe('')
    expect(store.quoteDetailFailedId).toBe('quote-1')
    expect(apiMock.getSummary).not.toHaveBeenCalled()
    expect(apiMock.listAttachments).not.toHaveBeenCalled()
  })

  it('marks failed authoritative data unavailable while preserving saved revisions for retry', async () => {
    const store = useInternalQuoteDeskStore()
    await store.loadQuote('quote-1')
    apiMock.getSummary.mockRejectedValueOnce(new Error('当前账号没有汇总权限'))
    expect(await store.loadQuote('quote-1')).toBeUndefined()
    expect(store.quoteDetailFailedId).toBe('quote-1')
    expect(store.quoteDetailVerifiedId).toBe('')
    expect(store.getQuoteById('quote-1')?.headerRevision).toBe(2)
    await store.loadQuote('quote-1')
    expect(store.quoteDetailVerifiedId).toBe('quote-1')
    expect(store.quoteDetailFailedId).toBe('')
  })

  it('cannot apply an old mutation receipt, refresh it, or unlock a new actor operation', async () => {
    const store = useInternalQuoteDeskStore()
    const operation = deferred<ApiInternalQuoteSection>()
    const pending = store.executeMutation('quote-1', () => operation.promise)
    const rejected = expect(pending).rejects.toThrow('报价账号、权限或厂区已变化')
    store.resetPrivateContext()
    store.submitting = true
    operation.resolve({ ...section('engineering', 1), revision: 99 })
    await rejected
    expect(apiMock.get).not.toHaveBeenCalled()
    expect(store.quotes).toEqual([])
    expect(store.submitting).toBe(true)
    expect(store.errorMessage).toBe('')
  })

  it('stops a multi-step save before writing when its preflight returns after context reset', async () => {
    const store = useInternalQuoteDeskStore()
    const preflight = deferred<ApiInternalQuote>()
    apiMock.get.mockReturnValueOnce(preflight.promise)
    const pending = store.saveWholeProductSections('quote-1', [{ sectionCode: 'engineering', revision: 1, payload: { source: 'new' }, baselinePayload: { source: 'backend' } }])
    const rejected = expect(pending).rejects.toThrow('报价账号、权限或厂区已变化')
    store.resetPrivateContext()
    preflight.resolve(quote())
    await rejected
    expect(apiMock.saveWholeProduct).not.toHaveBeenCalled()
    expect(store.errorMessage).toBe('')
  })

  it('does not download an old identity file or repopulate version caches after reset', async () => {
    const store = useInternalQuoteDeskStore()
    const file = deferred<Blob>(), versions = deferred<never[]>()
    apiMock.downloadExport.mockReturnValueOnce(file.promise)
    apiMock.listVersionCandidates.mockReturnValueOnce(versions.promise)
    const pendingFile = store.downloadExport('quote-1', 'export-1', 'old.xlsx')
    const pendingVersions = store.loadVersionCandidates('quote-1')
    const fileRejected = expect(pendingFile).rejects.toThrow('报价账号、权限或厂区已变化')
    const versionsRejected = expect(pendingVersions).rejects.toThrow('报价账号、权限或厂区已变化')
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click')
    store.resetPrivateContext()
    file.resolve(new Blob(['old private data'])); versions.resolve([])
    await Promise.all([fileRejected, versionsRejected])
    expect(click).not.toHaveBeenCalled()
    expect(store.versionCandidates).toEqual({})
    expect(store.fileBusy).toBe(false)
    click.mockRestore()
  })

  it('keeps archived and incomplete business errors separate from revision conflicts', async () => {
    const store = useInternalQuoteDeskStore()
    for (const detail of ['方案版本已归档，请先恢复后操作', '以下部门须完成填写、保存及有效计算：啤机部']) {
      await expect(store.executeMutation('quote-1', async () => { throw { isAxiosError: true, response: { status: 409, data: { detail } } } })).rejects.toThrow(detail)
      expect(store.errorMessage).toBe(detail)
      expect(store.conflictMessage).toBe('')
    }
    await expect(store.executeMutation('quote-1', async () => { throw { isAxiosError: true, response: { status: 409, data: { detail: { message: '已被其他人更新', current_revision: 5 } } } } })).rejects.toThrow('重新读取')
    expect(store.conflictMessage).toContain('revision 5')
  })
  it('refreshes the quote and activity history after creator withdrawal', async () => {
    const store = useInternalQuoteDeskStore()
    apiMock.withdrawFinal.mockResolvedValue({ quote: quote({ status: 'rejected', header_revision: 3 }) })
    apiMock.get.mockResolvedValue(quote({ status: 'rejected', header_revision: 3, module_version: 'v3' }))
    apiMock.getTimeline.mockResolvedValue({ business_events: [{
      id: 'withdraw-1', department: '', actor_id: 'u1', actor_name: '建单人',
      action: 'whole_review_withdraw', detail: '', old_revision: 2, new_revision: 3,
      reason: '客户数量改变', created_at: '2026-08-31 15:00',
    }], view_records: [] })
    await store.withdrawFinal('quote-1', 2, '客户数量改变')
    expect(apiMock.withdrawFinal).toHaveBeenCalledWith('quote-1', 2, '客户数量改变')
    expect(store.getQuoteById('quote-1')).toMatchObject({ status: 'rejected', headerRevision: 3 })
    expect(store.getQuoteById('quote-1')?.activities[0].title).toBe('建单人退回修改')
    expect(store.submitting).toBe(false)
  })

  it('loads the factory list with real section progress and owner choices', async () => {
    const store = useInternalQuoteDeskStore()
    await Promise.all([store.loadQuotes('huaxing'), store.loadBusinessOwners('huaxing')])

    expect(apiMock.list).toHaveBeenCalledWith('huaxing')
    expect(store.quotes[0].sections.map((item) => item.code)).toEqual([
      'engineering', 'molding', 'assembly', 'painting', 'electronic', 'slush', 'sewing', 'hair', 'sales',
    ])
    expect(store.quotes[0].sections.find((item) => item.code === 'sales')?.lines[0]).toMatchObject({ item: '后端行', amountHkd: 12.5 })
    expect(store.businessOwners).toEqual([{ id: 'owner-1', username: 'owner', displayName: '业务负责人' }])
  })

  it('keeps only the requested quote page and exposes server pagination metadata', async () => {
    apiMock.list.mockResolvedValue({
      items: [quote({ id: 'page-2', quote_no: 'IQ-PAGE-2', customer: 'Disney' })],
      total: 14,
      page: 2,
      page_size: 10,
      total_pages: 2,
      customers: ['Disney', 'BuzzBee'],
    })
    const store = useInternalQuoteDeskStore()

    await store.loadQuotes('huaxing', { page: 2, pageSize: 10, customer: 'Disney' })

    expect(apiMock.list).toHaveBeenCalledWith('huaxing', { page: 2, pageSize: 10, customer: 'Disney' })
    expect(store.quotes.map((item) => item.id)).toEqual(['page-2'])
    expect(store.quoteListTotal).toBe(14)
    expect(store.quoteListPage).toBe(2)
    expect(store.quoteListPageSize).toBe(10)
    expect(store.quoteListTotalPages).toBe(2)
    expect(store.quoteListCustomers).toEqual(['Disney', 'BuzzBee'])
  })

  it('paginates a legacy unpaged array response instead of locking the list to one page', async () => {
    const legacyRows = Array.from({ length: 14 }, (_, index) => quote({
      id: `legacy-${index + 1}`,
      quote_no: `IQ-LEGACY-${index + 1}`,
      customer: index % 2 ? 'Disney' : 'BuzzBee',
    }))
    apiMock.list.mockResolvedValue(legacyRows)
    const store = useInternalQuoteDeskStore()

    await store.loadQuotes('huaxing', { page: 1, pageSize: 10 })
    expect(store.quotes).toHaveLength(10)
    expect(store.quoteListTotal).toBe(14)
    expect(store.quoteListPage).toBe(1)
    expect(store.quoteListTotalPages).toBe(2)

    await store.loadQuotes('huaxing', { page: 2, pageSize: 10 })
    expect(store.quotes.map((item) => item.id)).toEqual(['legacy-11', 'legacy-12', 'legacy-13', 'legacy-14'])
    expect(store.quoteListPage).toBe(2)
    expect(store.quoteListTotalPages).toBe(2)
  })

  it('enriches detail with authoritative summary, snapshot, timeline, attachments and exports', async () => {
    const store = useInternalQuoteDeskStore()
    const loaded = await store.loadQuote('quote-1')

    expect(loaded?.factoryPriceHkd).toBe(88.8)
    expect(loaded?.fxRmbHkd).toBe(0.86)
    expect(loaded?.sections.find((item) => item.code === 'sales')?.attachments[0]).toMatchObject({ id: 'attachment-1', fileName: '核价依据.xlsx', sha256: 'attachment-sha' })
    expect(loaded?.exports[0]).toMatchObject({ id: 'export-1', status: 'current' })
    expect(loaded?.activities.map((item) => item.action)).toEqual(['create'])
    expect(loaded?.viewRecords.map((item) => item.viewer)).toEqual(['浏览人'])
    expect(loaded?.rr2CostSummary.t1.map((item) => item.label)).toEqual(['货价', '料价', '进口料', '国内料', '吹气', '搪胶', '车发', '车衣', '五金', '电子', '马达', '吸塑', '胶袋'])
    expect(loaded?.rr2CostSummary.t1.filter((item) => item.display !== false).map((item) => item.label)).toEqual(['货价', '料价', '吹气', '搪胶', '车发', '车衣', '五金', '电子', '马达', '吸塑', '胶袋'])
    expect(loaded?.rr2CostSummary.t2.map((item) => item.label)).toEqual(['彩盒/内咭', '未减税前码数', '减税后码数', '电池', '利宝', '电镀', '其他外购', '纸箱', '运费', '吊柜费', '杂项'])
    expect(loaded?.rr2CostSummary.t3.map((item) => item.label)).toEqual(['啤工', '喷油工', '油漆', '装配工', '不含人工成本', '人工比例', '毛利', '毛利率', '利润', '利润率', '总成本'])
    expect(loaded?.rr2CostSummary.t4.map((item) => item.label)).toEqual(['含税13%类成本', '人工类13%', '纸箱类', '含税1%', '含税6%', '运费类9%', '含税13%类'])
    expect(loaded?.rr2CostSummary.t4.map((item) => item.ratePercent)).toEqual([null, null, null, .99, 6, 8.26, 11.5])
  })

  it('retains the server purchase tax groups and post-deduction profit', async () => {
    apiMock.getSummary.mockResolvedValueOnce({
      rr2_cost_summary: {
        currency: 'HKD', t1: [], t2: [], t3: [],
        t4: [
          { key: 'purchase_tax_3', label: '含税3%', amount_hkd: '100', rate_percent: '2.9100', deduction_hkd: '2.9100' },
          { key: 'suction6', label: '含税6%', amount_hkd: '0', rate_percent: '6.0000', deduction_hkd: '0' },
        ],
        totals: { total_deduction_hkd: '2.9100', after_deduction_cost_hkd: '98.2500', after_deduction_profit_hkd: '1.7500' },
        shipping_pricing: { enabled: false },
      },
    })
    const loaded = await useInternalQuoteDeskStore().loadQuote('quote-1')
    expect(loaded?.rr2CostSummary.t4).toContainEqual({
      key: 'purchase_tax_3', label: '含税3%', amountHkd: 100, ratePercent: 2.91, deductionHkd: 2.91,
    })
    expect(loaded?.rr2CostSummary.t4.find(row => row.key === 'suction6')?.deductionHkd).toBe(0)
    expect(loaded?.rr2CostSummary.afterDeductionProfitHkd).toBe(1.75)
  })

  it('merges legacy imported and domestic molding material values into one visible material price', async () => {
    apiMock.getSummary.mockResolvedValueOnce({
      factory_price_hkd: '88.8000',
      rr2_cost_summary: {
        currency: 'HKD',
        indonesia_freight_hkd: '0.0000',
        t1: [
          { key: 'base_price', label: '货价', value: '20.0000' },
          { key: 'imp_mat', label: '进口料', value: '1.2500' },
          { key: 'dom_mat', label: '国内料', value: '2.5000' },
          { key: 'blow', label: '吹气', value: '0.5000' },
        ],
        t2: [],
        t3: [],
        t4: [],
        totals: {
          rmb_purchase_cost_hkd: '0.0000',
          total_deduction_hkd: '0.0000',
          after_deduction_cost_hkd: '0.0000',
        },
        shipping_pricing: { enabled: false },
      },
    })
    const store = useInternalQuoteDeskStore()

    const loaded = await store.loadQuote('quote-1')
    const visibleT1 = loaded?.rr2CostSummary.t1.filter((item) => item.display !== false) ?? []

    expect(visibleT1.map((item) => item.label).slice(0, 3)).toEqual(['货价', '料价', '吹气'])
    expect(visibleT1.find((item) => item.key === 'material')?.value).toBe(3.75)
    expect(loaded?.rr2CostSummary.moldingMaterialBreakdown).toEqual({
      totalHkd: 3.75,
      importedHkd: 1.25,
      domesticHkd: 2.5,
    })
    expect(loaded?.rr2CostSummary.t1.find((item) => item.key === 'imp_mat')?.display).toBe(false)
    expect(loaded?.rr2CostSummary.t1.find((item) => item.key === 'dom_mat')?.display).toBe(false)
  })

  it('hides a non-applicable sewing material tax row', async () => {
    apiMock.getSummary.mockResolvedValueOnce({
      factory_price_hkd: '88.8000',
      rr2_cost_summary: {
        currency: 'HKD',
        indonesia_freight_hkd: '0.0000',
        t1: [],
        t2: [],
        t3: [],
        t4: [{
          key: 'sewcloth13',
          label: '车衣类13%',
          amount_hkd: '10.0000',
          rate_percent: null,
          deduction_hkd: null,
        }],
        totals: {
          rmb_purchase_cost_hkd: '10.0000',
          total_deduction_hkd: '0.0000',
          after_deduction_cost_hkd: '10.0000',
        },
        shipping_pricing: { enabled: false },
      },
    })
    const store = useInternalQuoteDeskStore()

    const loaded = await store.loadQuote('quote-1')
    const sewingTax = loaded?.rr2CostSummary.t4.find((item) => item.key === 'sewcloth13')

    expect(sewingTax).toBeUndefined()
  })

  it('displays authoritative Huakang C/D material-only tax', async () => {
    apiMock.getSummary.mockResolvedValueOnce({
      factory_price_hkd: '88.8000',
      rr2_cost_summary: {
        currency: 'HKD',
        indonesia_freight_hkd: '0.0000',
        t1: [],
        t2: [],
        t3: [],
        t4: [{
          key: 'sewcloth13',
          label: '车衣材料13%',
          amount_hkd: '15.0000',
          rate_percent: '11.5000',
          deduction_hkd: '1.7250',
        }],
        totals: {
          rmb_purchase_cost_hkd: '18.0000',
          total_deduction_hkd: '0.0000',
          after_deduction_cost_hkd: '18.0000',
        },
        shipping_pricing: { enabled: false },
      },
    })
    const store = useInternalQuoteDeskStore()

    const loaded = await store.loadQuote('quote-1')
    const sewingTax = loaded?.rr2CostSummary.t4.find((item) => item.key === 'sewcloth13')

    expect(sewingTax).toEqual({
      key: 'sewcloth13',
      label: '车衣材料13%',
      amountHkd: 15,
      ratePercent: 11.5,
      deductionHkd: 1.725,
    })
  })

  it('derives summary settlement from the authoritative miscellaneous rate instead of a stale value', async () => {
    apiMock.getSummary.mockResolvedValueOnce({
      factory_price_hkd: '88.8000',
      rr2_cost_summary: {
        currency: 'HKD',
        indonesia_freight_hkd: '0.0000',
        t1: [],
        t2: [],
        t3: [],
        t4: [],
        totals: {
          rmb_purchase_cost_hkd: '0.0000',
          total_deduction_hkd: '0.0000',
          after_deduction_cost_hkd: '0.0000',
        },
        shipping_pricing: { enabled: false, misc_ratio: '0.0300', settlement: '0.9800' },
      },
    })
    const store = useInternalQuoteDeskStore()

    const loaded = await store.loadQuote('quote-1')

    expect(loaded?.rr2CostSummary.shippingPricing.miscRatio).toBe(.03)
    expect(loaded?.rr2CostSummary.shippingPricing.settlement).toBe(.97)
  })

  it('uses the quote frozen commercial defaults when summary pricing is not populated', async () => {
    apiMock.getReferenceSnapshot.mockResolvedValueOnce({ snapshot: {
      fx: { rmb_hkd: '0.84', hkd_usd: '7.8', rmb_usd: '7.75' },
      misc_ratio: '0.03', settlement: '0.97',
    } })
    apiMock.getSummary.mockResolvedValueOnce({ factory_price_hkd: '0.0000' })
    const loaded = await useInternalQuoteDeskStore().loadQuote('quote-1')
    expect(loaded?.fxRmbHkd).toBe(.84)
    expect(loaded?.rr2CostSummary.shippingPricing.miscRatio).toBe(.03)
    expect(loaded?.rr2CostSummary.shippingPricing.settlement).toBe(.97)
  })

  it('does not publish a detail view when the authoritative summary fails', async () => {
    apiMock.getSummary.mockRejectedValueOnce(new Error('汇总服务不可用'))
    const store = useInternalQuoteDeskStore()

    const loaded = await store.loadQuote('quote-1')

    expect(loaded).toBeUndefined()
    expect(store.getQuoteById('quote-1')).toBeUndefined()
    expect(store.errorMessage).toContain('报价权威汇总读取不完整')
    expect(store.errorMessage).toContain('汇总服务不可用')
  })

  it('keeps the detail usable but reports optional attachment degradation', async () => {
    apiMock.listAttachments.mockRejectedValueOnce(new Error('附件服务超时'))
    const store = useInternalQuoteDeskStore()

    const loaded = await store.loadQuote('quote-1')

    expect(loaded?.factoryPriceHkd).toBe(88.8)
    expect(store.errorMessage).toContain('附件读取失败')
    expect(store.errorMessage).toContain('附件服务超时')
  })

  it('ignores an older detail response after navigating to another quote', async () => {
    const first = deferred<ApiInternalQuote>()
    apiMock.get.mockImplementation((quoteId: string) => (
      quoteId === 'quote-old'
        ? first.promise
        : Promise.resolve(quote({ id: 'quote-new', quote_no: 'IQ-NEW' }))
    ))
    const store = useInternalQuoteDeskStore()

    const oldRequest = store.loadQuote('quote-old')
    const fresh = await store.loadQuote('quote-new')
    first.resolve(quote({ id: 'quote-old', quote_no: 'IQ-OLD' }))
    const stale = await oldRequest

    expect(fresh?.id).toBe('quote-new')
    expect(stale).toBeUndefined()
    expect(store.getQuoteById('quote-new')?.quoteNo).toBe('IQ-NEW')
    expect(store.getQuoteById('quote-old')).toBeUndefined()
  })

  it('creates and clones with a stable business-owner identity', async () => {
    const store = useInternalQuoteDeskStore()
    const payload = {
      quoteNo: 'IQ-CREATED', productName: '产品', customer: 'Disney', versionLabel: 'V1',
      initiatorDepartment: 'engineering' as const, businessOwnerId: 'owner-1', businessOwner: '业务负责人',
      targetCustomerPrice: 'USD 3.50', quantity: 1000, targetDate: '2026-08-31', remark: '',
      participatingSections: ['sales', 'engineering', 'electronic', 'assembly'] as InternalQuoteSectionCode[],
    }
    const created = await store.createQuote(payload)
    const cloned = await store.cloneQuote(created.id, { ...payload, quoteNo: 'IQ-CLONE', products: [{ productName: '产品', quantity: 1000, regionCode: 'indonesia', targetCustomerPrice: 'USD 0.60', cloneSourceQuoteId: created.id, cloneSourceRevision: created.headerRevision }] })

    expect(apiMock.create.mock.calls[0][0]).toMatchObject({ factory_id: 'huaxing', business_owner_id: 'owner-1', target_customer_price: 'USD 3.50', participating_sections: ['engineering', 'assembly', 'electronic', 'sales'], workflow_mode: 'direct_output' })
    expect(apiMock.cloneDocument).toHaveBeenCalledWith('created-1', expect.objectContaining({ quote_no: 'IQ-CLONE', products: [{ source_quote_id: created.id, revision: created.headerRevision, product_name: '产品', qty: 1000, region_code: 'indonesia', target_customer_price: 'USD 0.60' }], business_owner_name: '业务负责人', participating_sections: ['engineering', 'assembly', 'electronic', 'sales'], workflow_mode: 'direct_output' }))
    expect(cloned.id).toBe('clone-1')
  })

  it('sends distinct component definitions for each product in a JustPlay series', async () => {
    apiMock.create.mockResolvedValueOnce(quote({ id: 'created-1', factory_id: 'huakang-b' }))
    apiMock.listBatchProducts.mockResolvedValueOnce([])
    const store = useInternalQuoteDeskStore()
    await store.createQuote({
      quoteNo: 'IQ-JP-SERIES', productName: 'A款', customer: 'JustPlay', versionLabel: 'V1',
      initiatorDepartment: 'sales-business', businessOwnerId: 'owner-1', businessOwner: '业务负责人',
      targetCustomerPrice: '无', quantity: 1000, targetDate: '', remark: '',
      participatingSections: ['sales', 'engineering', 'assembly'], quoteType: 'series',
      pricingComponents: ['主体', '镜子', '梳子'],
      products: [
        { productName: 'A款', quantity: 1000, regionCode: '', pricingComponents: ['主体', '镜子', '梳子'] },
        { productName: 'B款', quantity: 2000, regionCode: '', pricingComponents: ['主体', '发夹'], participatingSections: ['sales', 'painting', 'assembly'] },
        { productName: 'C款', quantity: 3000, regionCode: '', pricingComponents: ['主体'] },
      ],
    }, 'huakang-b')
    expect(apiMock.create.mock.calls[0][0].products).toEqual([
      { product_name: 'A款', qty: 1000, region_code: '', pricing_components: ['主体', '镜子', '梳子'] },
      { product_name: 'B款', qty: 2000, region_code: '', pricing_components: ['主体', '发夹'], participating_sections: ['assembly', 'painting', 'sales'] },
      { product_name: 'C款', qty: 3000, region_code: '', pricing_components: ['主体'] },
    ])
  })

  it('keeps the creation receipt and retries only a failed file after batch refresh failed', async () => {
    const store = useInternalQuoteDeskStore()
    const first = quote({ id: 'created-1', batch_id: 'batch', batch_position: 1, created_product_ids: ['created-1', 'second'] })
    const second = quote({ id: 'second', batch_id: 'batch', batch_position: 2 })
    const file = new File(['second'], '配件表.xlsx')
    apiMock.create.mockResolvedValueOnce(first)
    apiMock.get.mockResolvedValueOnce(second)
    apiMock.listBatchProducts.mockRejectedValueOnce(new Error('批次读取超时'))
    apiMock.uploadAttachment.mockResolvedValueOnce({}).mockRejectedValueOnce(new Error('文件过大'))
    const created = await store.createQuote({
      quoteNo: 'IQ-UPLOAD', productName: 'A', customer: 'Disney', versionLabel: 'V1', targetCustomerPrice: '无',
      initiatorDepartment: 'sales-business', businessOwnerId: 'owner-1', businessOwner: '负责人',
      quantity: 5, targetDate: '', remark: '', participatingSections: ['sales', 'assembly'], quoteType: 'series',
      products: [
        { productName: 'A', quantity: 5, regionCode: '', documentFiles: [{ department: 'sales', file: new File(['a'], 'A.pdf') }] },
        { productName: 'B', quantity: 8, regionCode: '', documentFiles: [{ department: 'assembly', file }] },
      ],
    })
    const notice = store.creationReceipts[created.id]!
    expect(notice.refreshError).toContain('批次读取超时')
    expect(notice.failed).toHaveLength(1)
    expect(notice.failed[0]).toMatchObject({ file, error: '文件过大', position: 2 })
    apiMock.get.mockResolvedValueOnce(first)
    await store.loadQuote(created.id)
    expect(store.creationReceipts[created.id]?.failed[0]?.file.name).toBe('配件表.xlsx')
    apiMock.get.mockResolvedValueOnce(second)
    const retry = store.retryCreationUpload(created.id, 0)
    expect(await store.retryCreationUpload(created.id, 0)).toBe(false)
    expect(await retry).toBe(true)
    expect(apiMock.uploadAttachment).toHaveBeenCalledTimes(3)
    expect(apiMock.uploadAttachment).toHaveBeenLastCalledWith('second', 'assembly', file)
    expect(apiMock.create).toHaveBeenCalledTimes(1)
    expect(notice.failed).toEqual([])
  })

  it('checks for intervening images before retrying with the latest header revision', async () => {
    const store = useInternalQuoteDeskStore()
    const first = quote({ id: 'created-1', batch_id: 'batch', batch_position: 1, header_revision: 1 })
    const file = new File(['image'], '主图.png')
    apiMock.create.mockResolvedValueOnce(first)
    apiMock.uploadProductImage.mockRejectedValueOnce(new Error('超时'))
    await store.createQuote({
      quoteNo: 'IQ-IMAGE', productName: 'A', customer: 'Disney', versionLabel: 'V1', targetCustomerPrice: '无',
      initiatorDepartment: 'sales-business', businessOwnerId: 'owner-1', businessOwner: '负责人', quantity: 5,
      targetDate: '', remark: '', participatingSections: ['sales', 'assembly'],
      products: [{ productName: 'A', quantity: 5, regionCode: '', imageFile: file }],
    })
    apiMock.get.mockResolvedValueOnce({ ...first, header_revision: 2 })
    apiMock.listAttachments.mockResolvedValueOnce([{ department: 'product-image' }])
    expect(await store.retryCreationUpload(first.id, 0)).toBe(false)
    expect(apiMock.uploadProductImage).toHaveBeenCalledTimes(1)
    expect(store.creationReceipts[first.id]?.failed[0]?.error).toContain('已有图片')
    apiMock.get.mockResolvedValueOnce({ ...first, header_revision: 3 })
    apiMock.listAttachments.mockResolvedValueOnce([])
    expect(await store.retryCreationUpload(first.id, 0)).toBe(true)
    expect(apiMock.uploadProductImage).toHaveBeenLastCalledWith(first.id, file, 3)
  })

  it('keeps files without a product mapping and discards them when the factory changes', async () => {
    const store = useInternalQuoteDeskStore()
    apiMock.listBatchProducts.mockRejectedValueOnce(new Error('读取失败'))
    const created = await store.createQuote({
      quoteNo: 'IQ-MAPPING', productName: 'A', customer: 'Disney', versionLabel: 'V1', targetCustomerPrice: '无',
      initiatorDepartment: 'sales-business', businessOwnerId: 'owner-1', businessOwner: '负责人', quantity: 5,
      targetDate: '', remark: '', participatingSections: ['sales', 'assembly'], quoteType: 'series',
      products: [{ productName: 'A', quantity: 5, regionCode: '' },
        { productName: 'B', quantity: 8, regionCode: '', imageFile: new File(['image'], 'B.jpg') }],
    })
    expect(store.creationReceipts[created.id]?.failed[0]?.file.name).toBe('B.jpg')
    expect(apiMock.uploadProductImage).not.toHaveBeenCalled()
    const pending = deferred<unknown[]>()
    apiMock.listBatchProducts.mockReturnValueOnce(pending.promise)
    const retry = store.retryCreationUpload(created.id, 0)
    store.activateFactoryContext('huakang-b')
    pending.resolve([{ position: 2, quote_id: 'second' }])
    expect(await retry).toBe(false)
    expect(store.creationReceipts).toEqual({})
    expect(apiMock.uploadProductImage).not.toHaveBeenCalled()
  })

  it('loads authorized sections without requesting a denied summary on the collaboration page', async () => {
    const store = useInternalQuoteDeskStore()
    apiMock.get.mockResolvedValueOnce(quote({ summary_visible: false }))
    const loaded = await store.loadQuote('quote-1', true)
    expect(loaded?.summaryVisible).toBe(false)
    expect(apiMock.getSummary).not.toHaveBeenCalled()
    expect(loaded?.sections.length).toBeGreaterThan(0)
    expect(loaded?.authoritativeFactoryQuoteHkd).toBeNull()
  })

  it('uploads create-time product documents to their assigned departments', async () => {
    const store = useInternalQuoteDeskStore()
    const engineeringFile = new File(['PK-engineering'], '模具映射.xlsx', {
      type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    })
    const salesFile = new File(['%PDF-sales'], '客户资料.pdf', { type: 'application/pdf' })

    await store.createQuote({
      quoteNo: 'IQ-CREATED-DOCS', productName: '产品', customer: 'Disney', versionLabel: 'V1',
      initiatorDepartment: 'engineering', businessOwnerId: 'owner-1', businessOwner: '业务负责人',
      targetCustomerPrice: 'USD 3.50', quantity: 1000, targetDate: '2026-08-31', remark: '',
      participatingSections: ['sales', 'engineering', 'electronic', 'assembly'],
      products: [{
        productName: '产品', quantity: 1000, regionCode: '', imageFile: null,
        documentFiles: [
          { file: engineeringFile, department: 'engineering' },
          { file: salesFile, department: 'sales' },
        ],
      }],
    })

    expect(apiMock.uploadAttachment).toHaveBeenNthCalledWith(1, 'created-1', 'engineering', engineeringFile)
    expect(apiMock.uploadAttachment).toHaveBeenNthCalledWith(2, 'created-1', 'sales', salesFile)
  })

  it('sends stable history references and explicit reference-price choice without UI labels', async () => {
    apiMock.create.mockResolvedValueOnce(quote({ id: 'created-1', factory_id: 'huakang-b' }))
    const store = useInternalQuoteDeskStore()
    const ref = {
      quote_id: 'old-A', fingerprint: 'a'.repeat(64), label: '仅用于显示',
      paper_fingerprint: 'b'.repeat(64),
      paper_options: [{ key: 'ab', source: { name: 'A=B', factor: '2.60' }, current: { name: 'A=B', factor: '3.50' } }],
    }
    await store.createQuote({
      quoteNo: 'IQ-HISTORY', productName: '新组合', customer: 'JustPlay', versionLabel: 'V1',
      initiatorDepartment: 'sales-business', businessOwnerId: 'owner-1', businessOwner: '业务负责人',
      targetCustomerPrice: '无', quantity: 1000, targetDate: '', remark: '',
      participatingSections: ['sales', 'engineering', 'assembly'],
      products: [{ productName: '新组合', quantity: 1000, regionCode: '', pricingComponents: ['主体', '新配件'],
        historySource: ref, historyReferenceMode: 'source', historyPaperMode: 'current',
        componentSources: [{ ...ref, component_id: 'old-phone' }, null] }],
    }, 'huakang-b')
    expect(apiMock.create.mock.calls[0][0].products).toEqual([{
      product_name: '新组合', qty: 1000, region_code: '', pricing_components: ['主体', '新配件'],
      history_source: { quote_id: 'old-A', fingerprint: ref.fingerprint }, history_reference_mode: 'source',
      history_paper_mode: 'current', history_paper_fingerprint: ref.paper_fingerprint,
      component_sources: [{ quote_id: 'old-A', fingerprint: ref.fingerprint, component_id: 'old-phone' }, null],
    }])
  })

  it('uploads each component image against its server identity and advances the header revision', async () => {
    const created = quote({ id: 'created-1', factory_id: 'huakang-b', header_revision: 1 })
    created.sections[0]!.payload = { pricing_mode: 'component', pricing_components: [{ id: 'stable-a', name: '主体' }, { id: 'stable-b', name: '电话' }] }
    apiMock.create.mockResolvedValueOnce(created)
    apiMock.uploadComponentImage.mockResolvedValue({ id: 'image' })
    const store = useInternalQuoteDeskStore()
    const imageA = new File(['a'], '主体.png', { type: 'image/png' })
    const imageB = new File(['b'], '电话.png', { type: 'image/png' })
    const result = await store.createQuote({
      quoteNo: 'IQ-JP-IMAGES', productName: 'A款', customer: 'JustPlay', versionLabel: 'V1',
      initiatorDepartment: 'sales-business', businessOwnerId: 'owner-1', businessOwner: '业务负责人',
      targetCustomerPrice: '无', quantity: 1000, targetDate: '', remark: '',
      participatingSections: ['sales', 'engineering', 'assembly'],
      products: [{ productName: 'A款', quantity: 1000, regionCode: '', pricingComponents: ['主体', '电话'], componentImageFiles: [imageA, imageB] }],
    }, 'huakang-b')
    expect(apiMock.uploadComponentImage).toHaveBeenNthCalledWith(1, 'created-1', 'stable-a', imageA, 1)
    expect(apiMock.uploadComponentImage).toHaveBeenNthCalledWith(2, 'created-1', 'stable-b', imageB, 2)
    expect(result.headerRevision).toBe(3)
  })

  it('loads and saves the pricing baseline with its optimistic revision', async () => {
    const store = useInternalQuoteDeskStore()
    const loaded = await store.loadPricingBaseline('huaxing', 'huaxing-workshop')
    const payload = {
      revision: loaded?.revision ?? 0,
      workshop_name: '华兴',
      material_prices: [{ material: 'ABS', grade: '750SW', price_hkd_lb: '9.25' }],
      machine_prices: [{ machine_range: '4A-6A', machine: '80T', shift_price_hkd: '999' }],
      freight_routes: [{ route_key: 'hk40', route_name: '香港 40 柜', capacity_key: 'cap_40' as const, freight_hkd: '8200', lifting_hkd: '1200' }],
    }
    const saved = await store.updatePricingBaseline('huaxing', 'huaxing-workshop', payload)

    expect(apiMock.getPricingBaseline).toHaveBeenCalledWith('huaxing', 'huaxing-workshop')
    expect(apiMock.updatePricingBaseline).toHaveBeenCalledWith('huaxing', 'huaxing-workshop', payload)
    expect(saved.revision).toBe(1)
    expect(store.pricingBaseline?.material_prices[0].price_hkd_lb).toBe('9.25')
  })

  it('keeps factory customers revision-safe across create, rename and delete', async () => {
    const store = useInternalQuoteDeskStore()
    await store.loadCustomers('huaxing')
    const created = await store.createCustomer('huaxing', 'BuzzBee')
    const updated = await store.updateCustomer('huaxing', created!.id, 'BuzzBee Toys', created!.revision)
    await store.deleteCustomer('huaxing', updated!.id, updated!.revision)

    expect(apiMock.listCustomers).toHaveBeenCalledWith('huaxing')
    expect(apiMock.createCustomer).toHaveBeenCalledWith('huaxing', 'BuzzBee')
    expect(apiMock.updateCustomer).toHaveBeenCalledWith('customer-2', 'BuzzBee Toys', 1)
    expect(apiMock.deleteCustomer).toHaveBeenCalledWith('customer-2', 2)
    expect(store.factoryCustomers.map((item) => item.name)).toEqual(['Disney'])
  })

  it('writes section payloads through the revision-safe API and keeps comments server-only', async () => {
    const store = useInternalQuoteDeskStore()
    await store.saveSection('quote-1', 'engineering', 1, { molds: [{ item: '模具A' }] }, '修正模具')
    await store.addParticipation('quote-1', 2, ['painting'])
    await store.removeParticipation('quote-1', 3, ['painting'])

    expect(store.sectionEditingEnabled).toBe(true)
    expect(apiMock.saveSection).toHaveBeenCalledWith('quote-1', 'engineering', 1, { molds: [{ item: '模具A' }] }, '修正模具')
    expect(apiMock.addParticipation).toHaveBeenCalledWith('quote-1', 2, ['painting'])
    expect(apiMock.removeParticipation).toHaveBeenCalledWith('quote-1', 3, ['painting'])
    expect(apiMock.get).toHaveBeenCalledWith('quote-1')
    expect(() => store.addComment('quote-1', '本地评论')).toThrow('尚未提供协作评论接口')
  })

  it('can defer the authoritative refresh while a whole-product save writes every dirty section', async () => {
    const store = useInternalQuoteDeskStore()
    apiMock.get.mockClear()

    await store.saveSection(
      'quote-1',
      'engineering',
      1,
      { molds: [{ item: '模具A' }] },
      '整单连续保存',
      false,
    )
    await store.saveSection(
      'quote-1',
      'assembly',
      1,
      { rows: [{ item: '装配工序A' }] },
      '整单连续保存',
      false,
    )

    expect(apiMock.saveSection).toHaveBeenNthCalledWith(
      1,
      'quote-1',
      'engineering',
      1,
      { molds: [{ item: '模具A' }] },
      '整单连续保存',
    )
    expect(apiMock.saveSection).toHaveBeenNthCalledWith(
      2,
      'quote-1',
      'assembly',
      1,
      { rows: [{ item: '装配工序A' }] },
      '整单连续保存',
    )
    expect(apiMock.get).not.toHaveBeenCalled()

    await store.loadQuote('quote-1')
    expect(apiMock.get).toHaveBeenCalledTimes(1)
  })

  it('snapshots a whole-product save and refreshes downstream revisions after engineering changes', async () => {
    const store = useInternalQuoteDeskStore()
    const engineeringPayload = { molds: [{ item: '新模具' }] }
    const moldingBaseline = { injection_lines: [{ item: '原胶件' }], blow_lines: [], injection_loss_rate_percent: 3 }
    const moldingPayload = { injection_lines: [{ item: '胶件A' }], blow_lines: [], injection_loss_rate_percent: 3 }
    const beforeSave = quote({
      sections: sectionCodes.map((code, index) => code === 'molding'
        ? { ...section(code, index), payload: moldingBaseline }
        : section(code, index)),
    })
    const afterWholeSave = quote({
      sections: sectionCodes.map((code, index) => {
        if (code === 'engineering') return { ...section(code, index), revision: 2, payload: engineeringPayload }
        if (code === 'molding') return { ...section(code, index), revision: 3, payload: moldingPayload, calculation_status: 'valid' }
        return section(code, index)
      }),
    })
    apiMock.saveWholeProduct.mockResolvedValue({
      quote: afterWholeSave,
      sections: afterWholeSave.sections.filter((row) => ['engineering', 'molding'].includes(row.department)),
    })
    apiMock.get
      .mockResolvedValueOnce(beforeSave)
      .mockResolvedValueOnce(afterWholeSave)

    await store.saveWholeProductSections('quote-1', [
      { sectionCode: 'engineering', revision: 1, payload: engineeringPayload, baselinePayload: { source: 'backend' } },
      { sectionCode: 'molding', revision: 1, payload: moldingPayload, baselinePayload: moldingBaseline },
    ])

    expect(apiMock.saveWholeProduct).toHaveBeenCalledWith(
      'quote-1',
      [
        { sectionCode: 'engineering', revision: 1, payload: engineeringPayload },
        { sectionCode: 'molding', revision: 1, payload: moldingPayload },
      ],
    )
    expect(apiMock.get).toHaveBeenCalledTimes(2)
    expect(store.getQuoteById('quote-1')?.sections.find((item) => item.code === 'molding')?.payload).toEqual(moldingPayload)
  })

  it('ignores material and machine canonicalization when checking a newer saved baseline', async () => {
    const store = useInternalQuoteDeskStore()
    apiMock.getReferenceSnapshot.mockResolvedValue({ snapshot: {
      material_prices: { 'ABS|750SW': '8.5' },
      machine_prices: [{ range: '18A', machine: '180T', shift_price_hkd: '1890' }],
    } })
    await store.loadQuote('quote-1')
    const storedLine = { item: '前壳', material: 'abs', grade: '750sw', machine_code: '18', machine_name: '', net_weight_g: 15 }
    const baselineLine = { ...storedLine, material: 'ABS', grade: '750SW', machine_code: '18A', machine_name: '180T' }
    const payload = { injection_lines: [{ ...baselineLine, net_weight_g: 20 }] }
    const latest = quote({ sections: sectionCodes.map((code, index) => code === 'molding'
      ? { ...section(code, index), revision: 2, payload: { injection_lines: [storedLine] } }
      : section(code, index)) })
    apiMock.get.mockResolvedValue(latest)
    apiMock.saveWholeProduct.mockResolvedValue({
      quote: latest,
      sections: [{ ...section('molding', 3), revision: 3, payload }],
    })

    await store.saveWholeProductSections('quote-1', [{
      sectionCode: 'molding', revision: 1, payload,
      baselinePayload: { injection_lines: [baselineLine] },
    }])

    expect(apiMock.saveWholeProduct).toHaveBeenCalledWith(
      'quote-1',
      [{ sectionCode: 'molding', revision: 2, payload }],
    )
  })

  it('saves every supplied department snapshot even when its payload is unchanged', async () => {
    const store = useInternalQuoteDeskStore()
    const currentQuote = quote()
    const salesPayload = { source: 'backend' }
    const assemblyPayload = { source: 'backend' }
    apiMock.get
      .mockResolvedValueOnce(currentQuote)
      .mockResolvedValueOnce(currentQuote)
    apiMock.saveWholeProduct.mockResolvedValue({
      quote: currentQuote,
      sections: [section('assembly', 4), section('sales', 0)],
    })

    await store.saveWholeProductSections('quote-1', [
      { sectionCode: 'sales', revision: 4, payload: salesPayload, baselinePayload: salesPayload },
      { sectionCode: 'assembly', revision: 1, payload: assemblyPayload, baselinePayload: assemblyPayload },
    ])

    expect(apiMock.saveWholeProduct).toHaveBeenCalledTimes(1)
    expect(apiMock.saveWholeProduct).toHaveBeenCalledWith(
      'quote-1',
      [
        { sectionCode: 'assembly', revision: 1, payload: assemblyPayload },
        { sectionCode: 'sales', revision: 4, payload: salesPayload },
      ],
    )
  })

  it.each([false, true])('uses the sidebar Sales baseline for whole-save after saved packaging changes (concurrent: %s)', async (concurrent) => {
    const store = useInternalQuoteDeskStore()
    const loaded = await store.loadQuote('quote-1')
    const panel = mount(InternalQuoteActivityPanel, { props: { quote: loaded!, canEditMarkup: true } })
    try {
      if (concurrent) await panel.get('[data-testid="live-quote-markup-0"]').setValue('1.12')
      const latestSales = { ...section('sales', 0), revision: 5, payload: { packaging_materials: [{ item: '已保存彩盒', category: 'color_box_inner_card', quantity: 1, unit_price_rmb: 2 }] } }
      const latest = quote({ sections: [latestSales] })
      apiMock.get.mockResolvedValue(latest)
      await panel.setProps({ quote: (await store.loadQuote('quote-1'))! })
      if (!concurrent) await panel.get('[data-testid="live-quote-markup-0"]').setValue('1.12')
      const baseline = panel.vm.getPricingBaseline()
      const payload = { ...latestSales.payload, shipping: { markup_x: 1.12, misc_ratio: .02 } }
      const saved = { ...latestSales, revision: 6, payload }
      apiMock.saveWholeProduct.mockResolvedValue({ quote: latest, sections: [saved] })
      apiMock.get.mockResolvedValueOnce(latest)
      if (!concurrent) apiMock.get.mockResolvedValueOnce(quote({ sections: [saved] }))
      const request = store.saveWholeProductSections('quote-1', [{ sectionCode: 'sales', revision: baseline.revision, baselinePayload: baseline.payload, payload }])
      if (concurrent) {
        await expect(request).rejects.toThrow('业务部内容已被其他用户修改')
        expect(apiMock.saveWholeProduct).not.toHaveBeenCalled()
      } else {
        await request
        expect(apiMock.saveWholeProduct).toHaveBeenCalledWith('quote-1', [{ sectionCode: 'sales', revision: 5, payload }])
      }
    } finally {
      panel.unmount()
    }
  })

  it('does not overwrite a concurrent downstream edit while refreshing an engineering dependency', async () => {
    const store = useInternalQuoteDeskStore()
    const engineeringPayload = { molds: [{ item: '新模具' }] }
    const moldingBaseline = { injection_lines: [{ item: '原胶件' }], blow_lines: [], injection_loss_rate_percent: 3 }
    const moldingPayload = { injection_lines: [{ item: '本页胶件' }], blow_lines: [], injection_loss_rate_percent: 3 }
    const concurrentMoldingPayload = { injection_lines: [{ item: '他人胶件' }], blow_lines: [], injection_loss_rate_percent: 3 }
    apiMock.get.mockResolvedValueOnce(quote({
      sections: sectionCodes.map((code, index) => code === 'molding'
        ? { ...section(code, index), revision: 2, payload: concurrentMoldingPayload, dependency_status: 'stale' }
        : section(code, index)),
    }))

    await expect(store.saveWholeProductSections('quote-1', [
      { sectionCode: 'engineering', revision: 1, payload: engineeringPayload, baselinePayload: { source: 'backend' } },
      { sectionCode: 'molding', revision: 1, payload: moldingPayload, baselinePayload: moldingBaseline },
    ])).rejects.toThrow('啤机部内容已被其他用户修改')

    expect(apiMock.saveWholeProduct).not.toHaveBeenCalled()
    expect(store.submitting).toBe(false)
  })

  it('reconciles revision changes but delegates unchanged calculation checks to the server', async () => {
    const store = useInternalQuoteDeskStore()
    const engineeringPayload = { molds: [{ item: '新模具' }] }
    const moldingBaseline = { injection_lines: [{ item: '原胶件' }], blow_lines: [], injection_loss_rate_percent: 3 }
    const moldingPayload = { injection_lines: [{ item: '本页胶件' }], blow_lines: [], injection_loss_rate_percent: 3 }
    const partiallySavedQuote = quote({
      sections: sectionCodes.map((code, index) => {
        if (code === 'engineering') return { ...section(code, index), revision: 2, payload: engineeringPayload }
        if (code === 'molding') return { ...section(code, index), revision: 2, payload: moldingBaseline, dependency_status: 'stale' }
        return section(code, index)
      }),
    })
    const fullySavedQuote = quote({
      sections: sectionCodes.map((code, index) => {
        if (code === 'engineering') return { ...section(code, index), revision: 2, payload: engineeringPayload }
        if (code === 'molding') return { ...section(code, index), revision: 3, payload: moldingPayload }
        return section(code, index)
      }),
    })
    apiMock.get
      .mockResolvedValueOnce(partiallySavedQuote)
      .mockResolvedValueOnce(fullySavedQuote)
    apiMock.saveWholeProduct.mockResolvedValue({
      quote: fullySavedQuote,
      sections: [{ ...section('molding', 3), revision: 3, payload: moldingPayload }],
    })

    await store.saveWholeProductSections('quote-1', [
      { sectionCode: 'engineering', revision: 1, payload: engineeringPayload, baselinePayload: { source: 'backend' } },
      { sectionCode: 'molding', revision: 1, payload: moldingPayload, baselinePayload: moldingBaseline },
    ])

    expect(apiMock.saveWholeProduct).toHaveBeenCalledTimes(1)
    expect(apiMock.saveWholeProduct).toHaveBeenCalledWith(
      'quote-1',
      [{ sectionCode: 'engineering', revision: 2, payload: engineeringPayload }, { sectionCode: 'molding', revision: 2, payload: moldingPayload }],
    )
  })

  it('recalculates identical payloads when the latest dependency is stale', async () => {
    const store = useInternalQuoteDeskStore()
    const payload = { injection_lines: [], blow_lines: [], injection_loss_rate_percent: 3 }
    apiMock.get.mockResolvedValueOnce(quote({ sections: [
      { ...section('molding', 1), revision: 2, payload, dependency_status: 'stale', calculation_status: 'stale' },
    ] }))
    await store.saveWholeProductSections('quote-1', [
      { sectionCode: 'molding', revision: 1, payload, baselinePayload: payload },
    ])
    expect(apiMock.saveWholeProduct).toHaveBeenCalledWith('quote-1', [
      { sectionCode: 'molding', revision: 2, payload },
    ])
  })

  it('refreshes batch readiness after saving and clears stale products on a failed refresh', async () => {
    const store = useInternalQuoteDeskStore()
    await store.loadBatchProducts('quote-1')
    apiMock.listBatchProducts.mockResolvedValueOnce([
      { quote_id: 'quote-1', status: 'ready_for_final_review', product_name: '产品', differing_sections: ['engineering'] },
    ])
    await store.saveSection('quote-1', 'engineering', 1, {})
    expect(store.batchProductsByQuoteId['quote-1']?.[0]?.status).toBe('fully_approved')
    apiMock.listBatchProducts.mockRejectedValueOnce(new Error('批次读取失败'))
    await store.saveSection('quote-1', 'engineering', 2, {})
    expect(store.batchProductsByQuoteId['quote-1']).toBeUndefined()
    expect(store.refreshWarning).toContain('批次读取失败')
  })

  it('does not restore a deleted supporting file when the attachment refresh fails', async () => {
    const store = useInternalQuoteDeskStore()
    await store.loadQuote('quote-1')
    apiMock.deleteSupportingAttachment.mockResolvedValue(undefined)
    apiMock.listAttachments.mockRejectedValueOnce(new Error('附件读取失败'))
    await store.deleteSupportingAttachment('quote-1', 'attachment-1', 1)
    expect(store.getQuoteById('quote-1')?.sections.flatMap((row) => row.attachments)).toEqual([])
    expect(store.refreshWarning).toContain('附件读取失败')
  })

  it('keeps the saved miscellaneous ratio and selected markup tier after the authoritative refresh', async () => {
    const salesPayload = {
      shipping: {
        markup_x: 1.15,
        markup_tiers: [
          { moq: 3000, markup_x: 1.25 },
          { moq: 5000, markup_x: 1.20 },
          { moq: 10000, markup_x: 1.15 },
        ],
        selected_markup_moq: 10000,
        misc_ratio: .035,
        divisor: .965,
      },
    }
    apiMock.saveSection.mockResolvedValue({
      ...section('sales', 0),
      revision: 5,
      payload: salesPayload,
    })
    const store = useInternalQuoteDeskStore()

    await store.saveSection('quote-1', 'sales', 4, salesPayload, '保存分段码数与杂项')

    const saved = store.getQuoteById('quote-1')!
    expect(saved.rr2CostSummary.shippingPricing.miscRatio).toBe(.035)
    expect(saved.rr2CostSummary.shippingPricing.settlement).toBe(.965)
    expect(saved.rr2CostSummary.shippingPricing.activeMarkupMoq).toBe(10000)
    expect(saved.rr2CostSummary.shippingPricing.markup).toBe(1.15)
    expect(saved.rr2CostSummary.shippingPricing.markupTiers.map((tier) => tier.isActive)).toEqual([false, false, true])
  })

  it('retains the save receipt and warns separately when the authoritative refresh fails', async () => {
    const store = useInternalQuoteDeskStore()
    await store.loadQuote('quote-1')
    apiMock.get.mockRejectedValueOnce(new Error('详情读取失败'))

    await expect(store.saveSection('quote-1', 'engineering', 1, { molds: [] }))
      .resolves.toMatchObject({ revision: 2 })
    expect(apiMock.saveSection).toHaveBeenCalledTimes(1)
    expect(store.refreshWarning).toContain('详情读取失败')
    expect(store.quoteDetailFailedId).toBe('quote-1')
    expect(store.quoteDetailVerifiedId).toBe('')
    expect(store.errorMessage).toBe('')
    expect(store.getQuoteById('quote-1')?.sections.find((row) => row.code === 'engineering')?.revision).toBe(2)
    expect(apiMock.listBatchProducts).toHaveBeenCalledWith('quote-1')
  })

  it('keeps every dirty department in one authoritative live preview', async () => {
    apiMock.previewCosts.mockImplementation(async (
      _quoteId: string,
      drafts: Array<{ sectionCode: InternalQuoteSectionCode; revision: number; payload: Record<string, unknown> }>,
    ) => ({
      quote_id: 'quote-1',
      calculations: Object.fromEntries(drafts.map((draft) => [draft.sectionCode, { status: 'valid' }])),
      warnings: [],
      saved_factory_price_hkd: '10.0000',
      preview_factory_price_hkd: String(10 + drafts.length),
      delta_hkd: String(drafts.length),
      components_hkd: {},
      rr2_cost_summary: {},
      formula_version: 'rr2-2026-v2',
      reference_snapshot_id: 'REF-1',
      generated_at: '2026-09-01 12:00:00',
    }))
    const store = useInternalQuoteDeskStore()

    await store.previewSectionCost('quote-1', 'engineering', 1, { molds: [] })
    await store.previewSectionCost('quote-1', 'assembly', 1, { groups: [] })

    expect(apiMock.previewCosts).toHaveBeenLastCalledWith('quote-1', [
      { sectionCode: 'engineering', revision: 1, payload: { molds: [] } },
      { sectionCode: 'assembly', revision: 1, payload: { groups: [] } },
    ])
    expect(Object.keys(store.liveCostPreview?.calculations ?? {})).toEqual(['engineering', 'assembly'])
  })

  it('updates quote-scoped FX through the optimistic header revision and reloads the snapshot', async () => {
    const store = useInternalQuoteDeskStore()
    await store.updateReferenceFx('quote-1', 2, '0.9', '7.9')

    expect(apiMock.updateReferenceFx).toHaveBeenCalledWith('quote-1', 2, '0.9', '7.9')
    expect(apiMock.get).toHaveBeenCalledWith('quote-1')
    expect(apiMock.getReferenceSnapshot).toHaveBeenCalledWith('quote-1')
  })

  it('refreshes the output revision after uploading a product image', async () => {
    const store = useInternalQuoteDeskStore()
    apiMock.uploadProductImage.mockResolvedValue({ id: 'new-picture' })
    apiMock.get.mockResolvedValueOnce(quote({ module_version: 'v4', header_revision: 9 }))
    await store.uploadProductImage('quote-1', new File(['picture'], 'picture.png'))
    expect(store.getQuoteById('quote-1')?.headerRevision).toBe(9)
    expect(apiMock.listBatchProducts).toHaveBeenCalledWith('quote-1')
  })
})
