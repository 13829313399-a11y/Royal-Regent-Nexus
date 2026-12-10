import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import Dialog from '../CartonScheduleBatchDialog.vue'
import { batchPaperError, batchPaperPreview, batchSourceError, emptyBatchPapers, pendingScheduleBatches, sameScheduleItem, scheduleBatchConfigurations, schedulePacking, readScheduleBatchDraft, writeScheduleBatchDraft, effectiveBatchWeights, batchWeightError, type ScheduleBatchPreview } from '@/features/carton-procurement/scheduleBatch'
import type { MasterRecord } from '@/api/cartonMaster'

const api = vi.hoisted(() => ({ get: vi.fn(), importDetail: vi.fn(), create: vi.fn(), responsibilities: vi.fn() }))
vi.mock('@/api/cartonCustomerResponsibilities', () => ({ cartonCustomerResponsibilitiesApi: { get: api.responsibilities } }))
vi.mock('@/api/cartonMaster', async importOriginal => ({ ...await importOriginal<typeof import('@/api/cartonMaster')>(), cartonMasterApi: api }))
vi.mock('@/api/cartonProcurement', () => ({ cartonProcurementApi: api }))
vi.mock('@/api/cartonScheduleBatch', () => ({ cartonScheduleBatchApi: api }))
const stubs = Object.fromEntries(['DialogRoot', 'DialogPortal', 'DialogOverlay', 'DialogContent', 'DialogTitle', 'DialogDescription'].map(name => [name, { template: '<div><slot /></div>' }]))
const source = { customer_code: 'C1', customer_name: 'BUZZ BEE', contract_no: '53607', item_no: '57520', quantity: 4842, carton_rule: '6', customer_due_date: '2026-12-01', schedule_section: 'PENDING' as const, source_sheet: 'ITEM', source_row: 2, source_reference: 'SO-1' }
const selection: ScheduleBatchPreview[] = [{ batchId: 'B1', source }, { batchId: 'B1', source: { ...source, contract_no: '53608', quantity: 588, source_row: 3, customer_due_date: '2026-12-03' } }]
const configuredPaper = { packaging_type: '外箱', paper_quality: 'A33', specification: '40*30*20', dimension_unit: 'cm', unit: '个', usage_quantity: 24 }
const config = { id: 'M1', kind: 'CONFIG', customer_code: '', code: '57520', status: 'ACTIVE', revision: 3, data: { lines: [configuredPaper] } } as MasterRecord
const props = { open: true, factoryId: 'huaxing', identityKey: 'actor', viewerKey: 'actor-auth1', selection }
function batch(rows = selection) { return { id: 'B1', status: 'PARSED', parse_summary: { schedule_customer: { customer_code: 'C1', customer_name: 'BUZZ BEE' }, rows: rows.map(row => row.source) } } }
function render(overrides = {}) { return mount(Dialog, { props: { ...props, ...overrides }, global: { stubs } }) }
afterEach(() => vi.useRealTimers())
beforeEach(() => { vi.useFakeTimers({ toFake: ['Date'] }); vi.setSystemTime(new Date('2026-11-24T03:00:00Z')); vi.resetAllMocks(); window.localStorage.clear(); pendingScheduleBatches.clear(); api.responsibilities.mockResolvedValue({ unrestricted: true, own_customer_codes: [] }); api.get.mockResolvedValue({ records: [config] }); api.importDetail.mockResolvedValue(batch()); api.create.mockResolvedValue([]) })

it('does not retain the untouched prefilled form and removes edits reverted to defaults', async () => {
  const wrapper = render(); await flushPromises()
  const read = () => readScheduleBatchDraft(window.localStorage, 'actor', 'huaxing')
  expect(read()).toBeNull()
  expect(wrapper.text()).not.toContain('清空批量草稿')
  const note = wrapper.get('[aria-label="订单备注"]')
  await note.setValue('先留个备注'); expect(read()?.note).toBe('先留个备注')
  await note.setValue(''); expect(read()).toBeNull()
  await wrapper.get('[aria-label="关闭批量下单"]').trigger('click')
  expect(read()).toBeNull()
  expect(api.create).not.toHaveBeenCalled()
  wrapper.unmount()
})

it('can exit a conflicting tab without overwriting the other tab’s saved draft', async () => {
  const wrapper = render(); await flushPromises()
  const note = wrapper.get('[aria-label="订单备注"]')
  await note.setValue('本页备注')
  const other = readScheduleBatchDraft(window.localStorage, 'actor', 'huaxing')!
  writeScheduleBatchDraft(window.localStorage, 'actor', 'huaxing', { ...other, note: '其他页面的新备注' })
  await wrapper.get('[aria-label="移出本批 53607"]').trigger('click')
  expect(wrapper.text()).toContain('已在其他页面更新')
  expect(wrapper.emitted('remove-source')).toBeUndefined()
  expect(wrapper.get('button[type="submit"]').text()).toBe('创建 2 张独立订单')
  await wrapper.findAll('button').find(button => button.text() === '放弃本页改动并关闭')!.trigger('click')
  expect(wrapper.emitted('update:open')?.slice(-1)[0]).toEqual([false])
  expect(readScheduleBatchDraft(window.localStorage, 'actor', 'huaxing')?.note).toBe('其他页面的新备注')
  expect(api.create).not.toHaveBeenCalled()
  wrapper.unmount()
})

it('does not substitute a different draft saved after the picker confirmed its sources', async () => {
  writeScheduleBatchDraft(window.localStorage, 'actor', 'huaxing', { preview: [selection[1]!], papers: [configuredPaper],
    planned: '', configId: '', configRevision: 0, note: '其他页面的草稿', rush: false, rushReason: '', overrides: {} })
  const wrapper = render({ selection: [selection[0]!], expectedDraft: null }); await flushPromises()
  expect(wrapper.text()).toContain('本机草稿已在其他页面更新，请关闭后重新选择。')
  expect(api.get).not.toHaveBeenCalled()
  expect(api.create).not.toHaveBeenCalled()
  expect(readScheduleBatchDraft(window.localStorage, 'actor', 'huaxing')?.note).toBe('其他页面的草稿')
  wrapper.unmount()
})

it('removes only the chosen source, persists the remaining draft and submits only its remaining order', async () => {
  const wrapper = render(); await flushPromises()
  await wrapper.get('[aria-label="批量下单计划交期"]').setValue('2026-11-25')
  await wrapper.get('[aria-label="本单计划交期 53607"]').setValue('2026-11-27')
  await wrapper.get('[aria-label="本单计划交期 53608"]').setValue('2026-11-28')
  await wrapper.get('[aria-label="订单备注"]').setValue('保留公共备注')
  await wrapper.get('[aria-label="移出本批 53607"]').trigger('click')
  expect(wrapper.emitted('remove-source')).toEqual([[selection[0]]])
  expect(wrapper.find('[aria-label="本单计划交期 53607"]').exists()).toBe(false)
  expect(wrapper.get('button[type="submit"]').text()).toBe('创建 1 张独立订单')
  const saved = readScheduleBatchDraft(window.localStorage, 'actor', 'huaxing')!
  expect(saved.preview).toEqual([selection[1]])
  expect(Object.values(saved.plannedDates!)).toEqual(['2026-11-28'])
  expect(saved.note).toBe('保留公共备注')
  wrapper.unmount()

  const restored = render(); await flushPromises()
  expect(restored.find('[aria-label="本单计划交期 53607"]').exists()).toBe(false)
  await restored.get('form').trigger('submit'); await flushPromises()
  expect(api.create.mock.calls[0]![0]).toMatchObject({
    sources: [{ batch_id: 'B1', source_sheet: 'ITEM', source_row: 3 }],
    order_overrides: [{ source_row: 3, planned_due_date: '2026-11-28' }],
  })
  restored.unmount()
})

it.each([false, true])('closes after removing the last source and confirms before clearing a saved draft (%s)', async saved => {
  const wrapper = render({ selection: [selection[0]] }); await flushPromises()
  if (saved) await wrapper.get('[aria-label="订单备注"]').setValue('已有草稿')
  const remove = wrapper.get('[aria-label="移出本批 53607"]')
  await remove.trigger('click')
  if (saved) {
    expect(wrapper.emitted('update:open')).toBeUndefined()
    expect(readScheduleBatchDraft(window.localStorage, 'actor', 'huaxing')?.note).toBe('已有草稿')
    await wrapper.findAll('button').find(button => button.text() === '保留本单')!.trigger('click')
    expect(wrapper.emitted('remove-source')).toBeUndefined()
    await remove.trigger('click')
    await wrapper.findAll('button').find(button => button.text() === '移出并清空草稿')!.trigger('click')
  }
  expect(wrapper.emitted('update:open')).toEqual([[false]])
  expect(wrapper.emitted('remove-source')).toEqual([[selection[0]]])
  expect(readScheduleBatchDraft(window.localStorage, 'actor', 'huaxing')).toBeNull()
  expect(api.create).not.toHaveBeenCalled()
  wrapper.unmount()
})

it('verifies an uncertain submission after its original schedule has disappeared without exposing the source', async () => {
  const wrapper = render(); await flushPromises()
  api.create.mockRejectedValueOnce(new Error('timeout')).mockResolvedValueOnce([])
  await wrapper.get('[aria-label="批量下单计划交期"]').setValue('2026-11-25')
  await wrapper.get('form').trigger('submit'); await flushPromises()
  await wrapper.setProps({ open: false })
  pendingScheduleBatches.clear()
  api.importDetail.mockRejectedValueOnce(new Error('批次不存在'))
  await wrapper.setProps({ open: true, selection: [] }); await flushPromises()
  expect(wrapper.text()).not.toContain('53607')
  expect(wrapper.get('button[type="submit"]').attributes('disabled')).toBeUndefined()
  await wrapper.get('form').trigger('submit'); await flushPromises()
  expect(api.create.mock.calls[1]![2]).toBe(true)
  expect(wrapper.text()).toContain('上一批没有建单')
  expect(readScheduleBatchDraft(window.localStorage, 'actor', 'huaxing')?.attempt).toBeUndefined()
  wrapper.unmount()
})

it('unlocks the draft only after verification confirms the original request created no orders', async () => {
  api.create.mockRejectedValueOnce(new Error('timeout')).mockResolvedValueOnce([]).mockResolvedValueOnce([{ order_no: 'CT-NEW' }])
  const wrapper = render(); await flushPromises()
  await wrapper.get('[aria-label="批量下单计划交期"]').setValue('2026-11-25')
  await wrapper.get('form').trigger('submit'); await flushPromises()
  expect(wrapper.find('[aria-label="移出本批 53607"]').exists()).toBe(false)
  await wrapper.get('form').trigger('submit'); await flushPromises()
  expect(api.create.mock.calls[1]![2]).toBe(true)
  expect(wrapper.text()).toContain('上一批没有建单')
  expect(readScheduleBatchDraft(window.localStorage, 'actor', 'huaxing')?.attempt).toBeUndefined()
  await wrapper.get('form').trigger('submit'); await flushPromises()
  expect(api.create.mock.calls[2]![0].request_id).not.toBe(api.create.mock.calls[0]![0].request_id)
  expect(readScheduleBatchDraft(window.localStorage, 'actor', 'huaxing')).toBeNull()
  wrapper.unmount()
})

it('calculates each independent source with schedule packing, retaining individual tail rounding', () => {
  const lines = [{ ...configuredPaper, usage_quantity: null }]
  expect(batchPaperPreview(source, lines)[0]!.actual).toBe(807)
  expect(batchPaperPreview(selection[1]!.source, lines)[0]!.actual).toBe(98)
  expect(batchPaperPreview({ ...source, quantity: 7 }, lines)[0]!.actual).toBe(2)
  expect(schedulePacking({ ...source, carton_rule: '0/6' })).toEqual({ 外箱: 6 })
  expect(schedulePacking({ ...source, carton_rule: '12/6' })).toBeNull()
  expect(batchPaperError({ ...source, carton_rule: '3/6' }, lines)).toContain('内外箱')
  expect(batchPaperError(source, [...lines, ...lines])).toContain('内外箱')
})

it('matches factory shared item configurations but never combines different customers or items', () => {
  expect(scheduleBatchConfigurations([config], source)).toEqual([config])
  expect(sameScheduleItem(source, { ...source, customer_code: 'C2' })).toBe(false)
  expect(sameScheduleItem(source, { ...source, item_no: '57521' })).toBe(false)
  expect(batchSourceError({ ...source, manual_ordered: true })).toContain('已下单')
  expect(batchSourceError({ ...source, date_review_required: true })).toContain('核对')
  expect(batchSourceError({ ...source, customer_due_date: '' })).toContain('交期')
  expect(emptyBatchPapers([{ batchId: 'B1', source: { ...source, carton_rule: '3/6' } }]).map(line => line.packaging_type)).toEqual(['内箱', '外箱'])
})

it('automatically carries config, readonly source quantities and separate dates, submits one command', async () => {
  const wrapper = render(); await flushPromises()
  expect(wrapper.text()).toContain('807 个'); expect(wrapper.text()).toContain('98 个')
  expect(wrapper.text()).toContain('2026-12-01'); expect(wrapper.text()).toContain('2026-12-03')
  expect(wrapper.findAll('input[type="date"]')).toHaveLength(3)
  await wrapper.get('[aria-label="批量下单计划交期"]').setValue('2026-11-25')
  await wrapper.get('form').trigger('submit'); await flushPromises()
  const body = api.create.mock.calls[0]![0]
  expect(body.sources).toHaveLength(2); expect(body.master_config_revision).toBe(3)
  expect(body.lines[0]).toMatchObject({ paper_quality: 'A33', specification: '40*30*20', usage_quantity: null })
  expect(body.supplier_id).toBeUndefined(); expect(body.customer_due_date).toBeUndefined()
  expect(wrapper.emitted('saved')).toHaveLength(1)
  wrapper.unmount()
})

it('submits every source and preserves a hidden per-order override while searching the review', async () => {
  const selected = Array.from({ length: 12 }, (_, index) => ({
    batchId: 'B1', source: { ...source, source_row: index + 2, contract_no: `ROW-${index}`, customer_po: `00-PO-${index}` },
  }))
  api.importDetail.mockResolvedValue(batch(selected))
  const wrapper = render({ selection: selected }); await flushPromises()
  const review = wrapper.get('[aria-label="批量下单来源核对"]')
  expect(review.findAll('article')).toHaveLength(10)
  await review.findAll('button').find(button => button.text() === '下一页')!.trigger('click')
  await wrapper.get('[aria-label="调整本单数量重量 ROW-11"]').trigger('click')
  await wrapper.get('[aria-label="本单纸品 ROW-11"]').get('[aria-label="纸箱数量 1"]').setValue('900')
  await wrapper.get('[aria-label="查找批量下单来源"]').setValue('00-PO-0')
  expect(review.findAll('article')).toHaveLength(1)
  await wrapper.get('[aria-label="批量下单计划交期"]').setValue('2026-11-25')
  await wrapper.get('form').trigger('submit'); await flushPromises()
  expect(api.create.mock.calls[0]![0].sources).toHaveLength(12)
  expect(api.create.mock.calls[0]![0].order_overrides).toEqual([{ batch_id: 'B1', source_sheet: 'ITEM', source_row: 13,
    lines: [{ line_no: 1, manual_quantity: 900 }] }])
  wrapper.unmount()
})

it('keeps a row date when the header changes, resumes its draft and resets inheritance explicitly', async () => {
  let wrapper = render(); await flushPromises()
  const header = () => wrapper.get('[aria-label="批量下单计划交期"]')
  const first = () => wrapper.get<HTMLInputElement>('[aria-label="本单计划交期 53607"]')
  const second = () => wrapper.get<HTMLInputElement>('[aria-label="本单计划交期 53608"]')
  await header().setValue('2026-11-27')
  await second().setValue('2026-12-02')
  await header().setValue('2026-11-28')
  expect(first().element.value).toBe('2026-11-28')
  expect(second().element.value).toBe('2026-12-02')
  wrapper.unmount()
  wrapper = render({ selection: [] }); await flushPromises()
  expect(second().element.value).toBe('2026-12-02')
  await wrapper.findAll('button').find(button => button.text() === '恢复继承统一日期')!.trigger('click')
  expect(second().element.value).toBe('2026-11-28')
  await first().setValue('2026-11-23')
  await wrapper.get('form').trigger('submit'); await flushPromises()
  expect(api.create).not.toHaveBeenCalled()
  expect(wrapper.text()).toContain('53607（ITEM 第 2 行）')
  await first().setValue('2026-11-30')
  await wrapper.get('form').trigger('submit'); await flushPromises()
  expect(api.create.mock.calls[0]![0].order_overrides).toEqual([
    { batch_id: 'B1', source_sheet: 'ITEM', source_row: 2, planned_due_date: '2026-11-30' },
  ])
  wrapper.unmount()
})

it('restores an older draft with inherited dates and supports a date and paper override on the same row', async () => {
  writeScheduleBatchDraft(window.localStorage, 'actor', 'huaxing', { preview: selection, papers: [configuredPaper],
    configId: 'M1', configRevision: 3, planned: '2026-11-26', note: '', rush: false, rushReason: '', overrides: {} })
  api.get.mockResolvedValue({ records: [config, { kind: 'RULE', customer_code: 'C1', status: 'ACTIVE', data: { lead_days: 0 } }] })
  const wrapper = render({ selection: [] }); await flushPromises()
  const day = wrapper.get<HTMLInputElement>('[aria-label="本单计划交期 53608"]')
  expect(day.element.value).toBe('2026-11-26')
  await day.setValue('2026-12-03')
  expect(wrapper.text()).toContain('距客户交期 0 天')
  expect(wrapper.text()).not.toContain('少于安全提前')
  await wrapper.get('[aria-label="调整本单数量重量 53608"]').trigger('click')
  await wrapper.get('[aria-label="本单纸品 53608"]').get('[aria-label="纸箱数量 1"]').setValue('75')
  await wrapper.get('form').trigger('submit'); await flushPromises()
  expect(api.create.mock.calls[0]![0].order_overrides).toEqual([
    { batch_id: 'B1', source_sheet: 'ITEM', source_row: 3, planned_due_date: '2026-12-03', lines: [{ line_no: 1, manual_quantity: 75 }] },
  ])
  wrapper.unmount()
})

it('shows actual customer PO separately from SO and keeps a blank PO blank', async () => {
  const selected = selection.map((entry, index) => ({ ...entry, source: { ...entry.source, customer_po: index ? '' : '0004685' } }))
  api.importDetail.mockResolvedValue({ ...batch(), parse_summary: { ...batch().parse_summary, rows: selected.map(entry => entry.source) } })
  const wrapper = render({ selection: selected }); await flushPromises()
  expect(wrapper.text()).toContain('客户 PO：0004685')
  expect(wrapper.text()).toContain('客户 PO：未填')
  expect(wrapper.text()).toContain('业务 SO：SO-1')
  expect(wrapper.text()).not.toContain('客户 PO：SO-1')
  wrapper.unmount()
})

it('asks for a configuration when the same item has multiple specifications', async () => {
  api.get.mockResolvedValue({ records: [config, { ...config, id: 'M2', revision: 4 }] })
  const wrapper = render(); await flushPromises()
  await wrapper.get('[aria-label="批量下单计划交期"]').setValue('2026-11-25')
  await wrapper.get('form').trigger('submit'); await flushPromises()
  expect(api.create).not.toHaveBeenCalled(); expect(wrapper.text()).toContain('请选择本次使用的一套')
  await wrapper.get('[aria-label="批量下单纸箱配置"]').setValue('M2')
  await wrapper.get('form').trigger('submit'); await flushPromises()
  expect(api.create.mock.calls[0]![0].master_config_id).toBe('M2')
  wrapper.unmount()
})

it('fills missing common material and dimensions once for both sources', async () => {
  api.get.mockResolvedValue({ records: [] })
  const wrapper = render({ defaultDimension: 'inch' }); await flushPromises()
  await wrapper.get('[aria-label="纸质 1"]').setValue('A33')
  const specification = wrapper.get<HTMLInputElement>('[aria-label="规格 1"]')
  await specification.setValue('20*12*0')
  await wrapper.get('[aria-label="批量下单计划交期"]').setValue('2026-11-25')
  await wrapper.get('form').trigger('submit'); await flushPromises()
  expect(api.create).not.toHaveBeenCalled()
  expect(wrapper.text()).toContain('请按 长*宽*高 填写三组正数，例如 25*20*15')
  await specification.setValue('20 12 10')
  await specification.trigger('blur')
  expect(specification.element.value).toBe('20*12*10')
  await wrapper.get('form').trigger('submit'); await flushPromises()
  expect(api.create.mock.calls[0]![0]).toMatchObject({ master_config_id: '', lines: [{ paper_quality: 'A33', specification: '20*12*10', dimension_unit: 'in' }] })
  wrapper.unmount()
})

it('keeps exact uncertain request across close and reopen even if source quantities change', async () => {
  api.create.mockRejectedValueOnce(new Error('网络中断')).mockResolvedValueOnce([{ order_no: 'CT-TEST' }])
  const wrapper = render(); await flushPromises()
  await wrapper.get('[aria-label="批量下单计划交期"]').setValue('2026-11-25')
  await wrapper.get('[aria-label="本单计划交期 53608"]').setValue('2026-12-02')
  await wrapper.get('form').trigger('submit'); await flushPromises()
  const original = JSON.parse(JSON.stringify(api.create.mock.calls[0]![0]))
  await wrapper.setProps({ open: false }); await flushPromises()
  api.importDetail.mockResolvedValue(batch(selection.map(row => ({ ...row, source: { ...row.source, quantity: 99, order_no: 'NEW-ORDER' } }))))
  await wrapper.setProps({ open: true, selection: [], viewerKey: 'actor-auth2' }); await flushPromises()
  expect(wrapper.text()).toContain('807 个'); expect(wrapper.text()).toContain('核对原提交结果')
  await wrapper.get('form').trigger('submit'); await flushPromises()
  expect(api.create.mock.calls[1]![0]).toEqual(original); expect(pendingScheduleBatches.size).toBe(0)
  wrapper.unmount()
})

it('refreshes source quantities before a new submission instead of using stale selection', async () => {
  api.importDetail.mockResolvedValue(batch(selection.map(row => ({ ...row, source: { ...row.source, quantity: 600 } }))))
  const wrapper = render(); await flushPromises()
  expect(wrapper.text()).toContain('100 个'); expect(wrapper.text()).not.toContain('807 个')
  wrapper.unmount()
})

it('hides old drafts and ignores late loads when factory changes', async () => {
  let resolve!: (value: unknown) => void
  api.get.mockImplementationOnce(() => new Promise(r => { resolve = r }))
  const wrapper = render()
  await wrapper.setProps({ factoryId: 'huakang-a', selection: [] }); await flushPromises()
  resolve({ records: [config] }); await flushPromises()
  expect(wrapper.text()).not.toContain('53607'); expect(api.create).not.toHaveBeenCalled()
  wrapper.unmount()
})

it('does not expose a retained uncertain preview after source permission is revoked', async () => {
  api.create.mockRejectedValueOnce(new Error('网络中断'))
  const wrapper = render(); await flushPromises()
  await wrapper.get('[aria-label="批量下单计划交期"]').setValue('2026-11-25')
  await wrapper.get('form').trigger('submit'); await flushPromises()
  await wrapper.setProps({ open: false }); await flushPromises()
  api.importDetail.mockResolvedValue(batch(selection.map(row => ({ ...row, source: { ...row.source, can_operate_source: false } }))))
  await wrapper.setProps({ open: true, viewerKey: 'actor-auth2' }); await flushPromises()
  expect(wrapper.text()).not.toContain('53607'); expect(wrapper.text()).toContain('部分来源不可访问')
  expect(pendingScheduleBatches.size).toBe(1)
  wrapper.unmount()
})

it('supports accessory rules and exact per-order quantities and weights without changing other orders', async () => {
  const wrapper = render(); await flushPromises()
  await wrapper.get('[aria-label="展开或收起纸品 1 每箱净毛重"]').trigger('click')
  await wrapper.get('[aria-label="纸品每箱净重 1"]').setValue('1')
  await wrapper.get('[aria-label="纸品每箱毛重 1"]').setValue('2')
  await wrapper.findAll('button').find(button => button.text() === '新增纸品明细')!.trigger('click')
  await wrapper.get('[aria-label="纸品类型 2"]').setValue('平卡')
  await wrapper.get('[aria-label="纸质 2"]').setValue('A33')
  await wrapper.get('[aria-label="规格 2"]').setValue('20*10')
  await wrapper.get('[aria-label="每箱配套用量 2"]').setValue('2')
  await wrapper.get('[aria-label="调整本单数量重量 53607"]').trigger('click')
  const first = wrapper.get('[aria-label="本单纸品 53607"]')
  expect(wrapper.find('[aria-label="纸品每箱净重 2"]').exists()).toBe(false)
  expect(wrapper.find('[aria-label="纸品每箱毛重 2"]').exists()).toBe(false)
  expect(first.find('[aria-label="单独填写重量 53607 2"]').exists()).toBe(false)
  await first.get('[aria-label="纸箱数量 1"]').setValue('810')
  expect(first.text()).toContain('自动参考：807')
  expect(wrapper.text()).toContain('1620 张')
  await first.get('[aria-label="单独填写重量 53607 1"]').setValue(true)
  await first.get('[aria-label="53607每箱净重 1"]').setValue('3')
  await first.get('[aria-label="53607每箱毛重 1"]').setValue('4')
  await wrapper.get('[aria-label="批量下单加急"]').setValue(true)
  await wrapper.get('[aria-label="订单备注"]').setValue('两个合同分别包装')
  await wrapper.get('[aria-label="批量下单计划交期"]').setValue('2026-11-25')
  await wrapper.get('form').trigger('submit'); await flushPromises()
  expect(api.create.mock.calls[0]![0]).toMatchObject({ rush: true, rush_reason: '', note: '两个合同分别包装',
    order_overrides: [{ source_row: 2, lines: [{ line_no: 1, manual_quantity: 810, net_weight_kg: 3, gross_weight_kg: 4 }] }] })
  expect(api.create.mock.calls[0]![0].lines[1].quantity_rule).toMatchObject({ mode: 'PER_CARTON', carton_line_no: 1, per_carton_quantity: '2' })
  wrapper.unmount()
})

it('restores automatic quantities and repairs accessory references after deleting a paper', async () => {
  const wrapper = render(); await flushPromises()
  await wrapper.get('[aria-label="调整本单数量重量 53607"]').trigger('click')
  const first = wrapper.get('[aria-label="本单纸品 53607"]')
  await first.get('[aria-label="纸箱数量 1"]').setValue('900')
  await first.findAll('button').find(button => button.text() === '恢复自动')!.trigger('click')
  expect((first.get('[aria-label="纸箱数量 1"]').element as HTMLInputElement).value).toBe('807')
  await wrapper.findAll('button').find(button => button.text() === '新增纸品明细')!.trigger('click')
  await wrapper.get('[aria-label="删除纸品明细 1"]').trigger('click')
  expect((wrapper.get('[aria-label="对应纸箱 1"]').element as HTMLSelectElement).value).toBe('')
  await wrapper.get('[aria-label="批量下单计划交期"]').setValue('2026-11-25')
  await wrapper.get('form').trigger('submit'); await flushPromises()
  expect(api.create).not.toHaveBeenCalled()
  wrapper.unmount()
})

it('persists partially completed fields across remount and isolates actor, epoch and factory', async () => {
  api.get.mockResolvedValue({ records: [] })
  const wrapper = render(); await flushPromises()
  await wrapper.get('[aria-label="纸质 1"]').setValue('B33')
  await wrapper.get('[aria-label="订单备注"]').setValue('还没填完规格')
  wrapper.unmount(); pendingScheduleBatches.clear()
  const saved = readScheduleBatchDraft(window.localStorage, 'actor', 'huaxing')
  expect(saved?.papers[0]?.paper_quality).toBe('B33')
  expect(readScheduleBatchDraft(window.localStorage, 'actor-new-epoch', 'huaxing')).toBeNull()
  expect(readScheduleBatchDraft(window.localStorage, 'actor', 'huakang-a')).toBeNull()
  const restored = render({ selection: [] }); await flushPromises()
  expect(restored.text()).toContain('已恢复本机未完成草稿')
  expect((restored.get('[aria-label="订单备注"]').element as HTMLTextAreaElement).value).toBe('还没填完规格')
  expect((restored.get('[aria-label="纸质 1"]').element as HTMLInputElement).value).toBe('B33')
  restored.unmount()
})

it('warns when source PO changed while restoring an unsubmitted draft', async () => {
  let wrapper = render(); await flushPromises()
  await wrapper.get('[aria-label="订单备注"]').setValue('未提交的排期草稿')
  wrapper.unmount(); pendingScheduleBatches.clear()
  const updated = batch()
  updated.parse_summary.rows![0]!.customer_po = '0004685'
  api.importDetail.mockResolvedValue(updated)
  wrapper = render({ selection: [] }); await flushPromises()
  expect(wrapper.text()).toContain('0004685')
  expect(wrapper.text()).toContain('来源的合同、SO、客户 PO、数量、装箱或交期已有变化')
  wrapper.unmount()
})

it('restores the exact uncertain command from persistent storage after a simulated browser reload', async () => {
  api.create.mockRejectedValueOnce(new Error('timeout')).mockRejectedValueOnce({ isAxiosError: true, response: { status: 403 }, message: 'permission changed' }).mockResolvedValueOnce([{ order_no: 'CT-TEST' }])
  let wrapper = render(); await flushPromises()
  await wrapper.get('[aria-label="批量下单计划交期"]').setValue('2026-11-25')
  await wrapper.get('form').trigger('submit'); await flushPromises()
  const body = JSON.parse(JSON.stringify(api.create.mock.calls[0]![0]))
  wrapper.unmount(); pendingScheduleBatches.clear()
  const interrupted = readScheduleBatchDraft(window.localStorage, 'actor', 'huaxing')!
  interrupted.attempt!.uncertain = false
  writeScheduleBatchDraft(window.localStorage, 'actor', 'huaxing', interrupted)
  wrapper = render({ selection: [] }); await flushPromises()
  expect(wrapper.findAll('button').some(button => button.text() === '清空批量草稿')).toBe(false)
  await wrapper.get('form').trigger('submit'); await flushPromises()
  expect(api.create.mock.calls[1]![0]).toEqual(body)
  expect(wrapper.findAll('button').some(button => button.text() === '清空批量草稿')).toBe(false)
  expect(readScheduleBatchDraft(window.localStorage, 'actor', 'huaxing')?.attempt).toBeDefined()
  await wrapper.get('form').trigger('submit'); await flushPromises()
  expect(api.create.mock.calls[2]![0]).toEqual(body)
  expect(readScheduleBatchDraft(window.localStorage, 'actor', 'huaxing')).toBeNull()
  wrapper.unmount()
})

it('checks current customer responsibility before revealing persisted source information', async () => {
  let wrapper = render(); await flushPromises(); await wrapper.get('[aria-label="订单备注"]').setValue('未提交'); wrapper.unmount()
  api.responsibilities.mockResolvedValue({ unrestricted: false, own_customer_codes: [] })
  wrapper = render({ selection: [] }); await flushPromises()
  expect(wrapper.text()).not.toContain('53607'); expect(wrapper.text()).not.toContain('BUZZ BEE')
  expect(wrapper.text()).toContain('无权办理')
  await wrapper.findAll('button').find(button => button.text() === '清空不可用草稿')!.trigger('click')
  await wrapper.findAll('button').find(button => button.text() === '确认清空草稿')!.trigger('click')
  expect(readScheduleBatchDraft(window.localStorage, 'actor', 'huaxing')).toBeNull()
  wrapper.unmount()
})

it('submits an explicit packing rule for a legacy non-carton master line without changing its demand', async () => {
  api.get.mockResolvedValue({ records: [{ ...config, data: { lines: [config.data.lines![0], {
    ...config.data.lines![0], packaging_type: '自定义卡', usage_quantity: 3, quantity_rule: null,
    net_weight_kg: 1, gross_weight_kg: 2,
  }] } }] })
  const wrapper = render(); await flushPromises()
  expect(wrapper.text()).toContain('自定义卡：1614 个')
  await wrapper.get('[aria-label="批量下单计划交期"]').setValue('2026-11-25')
  await wrapper.get('form').trigger('submit'); await flushPromises()
  expect(api.create.mock.calls[0]![0].lines[1]).toMatchObject({ usage_quantity: 3, quantity_rule: { mode: 'PACKING' }, net_weight_kg: 1, gross_weight_kg: 2 })
  wrapper.unmount()
})

it('clears a rejected weight message as the operator corrects the form', async () => {
  const wrapper = render(); await flushPromises()
  await wrapper.get('[aria-label="批量下单计划交期"]').setValue('2026-11-25')
  await wrapper.get('[aria-label="展开或收起纸品 1 每箱净毛重"]').trigger('click')
  await wrapper.get('[aria-label="纸品每箱净重 1"]').setValue('2')
  await wrapper.get('[aria-label="纸品每箱毛重 1"]').setValue('1')
  await wrapper.get('form').trigger('submit'); await flushPromises()
  expect(api.create).not.toHaveBeenCalled()
  expect(wrapper.get('[role="alert"]').text()).toContain('毛重不能小于净重')
  await wrapper.get('[aria-label="纸品每箱毛重 1"]').setValue('3')
  expect(wrapper.find('[role="alert"]').exists()).toBe(false)
  await wrapper.get('form').trigger('submit'); await flushPromises()
  expect(api.create.mock.calls[0]![0].lines[0]).toMatchObject({ net_weight_kg: 2, gross_weight_kg: 3 })
  wrapper.unmount()
})

it('validates common and per-order weights and treats explicit null as unknown', () => {
  const paper = { ...config.data.lines![0]!, usage_quantity: null, net_weight_kg: 1, gross_weight_kg: 2 }
  expect(effectiveBatchWeights(paper, { line_no: 1, net_weight_kg: null })).toEqual({ net_weight_kg: null, gross_weight_kg: 2 })
  expect(batchWeightError({ net_weight_kg: 3, gross_weight_kg: 2 })).toContain('不能小于')
  expect(batchWeightError({ net_weight_kg: 0.12345 })).toContain('四位')
  expect(batchPaperPreview(source, [paper, { ...paper, packaging_type: '自定义卡', usage_quantity: 3 }])[1]!.actual).toBe(1614)
  expect(batchPaperError(source, [paper, { ...paper, packaging_type: '自定义卡', usage_quantity: 3 }])).toBe('')
})

it('defaults prefilled paper weights open and allows manually collapsing them', async () => {
  const paper = config.data.lines![0]!
  api.get.mockResolvedValue({ records: [{ ...config, data: { lines: [
    { ...paper, net_weight_kg: 1.5, gross_weight_kg: 2.5 },
    { ...paper, packaging_type: '内箱', net_weight_kg: 0.5, gross_weight_kg: 1 },
  ] } }] })
  const wrapper = render(); await flushPromises()
  expect(wrapper.find('[aria-label="纸品每箱净重 1"]').exists()).toBe(true)
  await wrapper.get('[aria-label="展开或收起纸品 1 每箱净毛重"]').trigger('click')
  expect(wrapper.find('[aria-label="纸品每箱净重 1"]').exists()).toBe(false)
  await wrapper.get('[aria-label="展开或收起纸品 1 每箱净毛重"]').trigger('click')
  expect(wrapper.find('[aria-label="纸品每箱净重 1"]').exists()).toBe(true)
  await wrapper.get('[aria-label="展开或收起纸品 1 每箱净毛重"]').trigger('click')
  await wrapper.get('[aria-label="删除纸品明细 1"]').trigger('click')
  expect(wrapper.get<HTMLInputElement>('[aria-label="纸品每箱净重 1"]').element.value).toBe('0.5')
  wrapper.unmount()
})


it('requires mother confirmation before creating a batch, and returning leaves the draft editable', async () => {
  const hinted = selection.map((entry, index) => index ? entry : { ...entry, source: { ...entry.source, note: 'RL-500-2拆单' } })
  api.importDetail.mockResolvedValue(batch(hinted))
  const wrapper = mount(Dialog, { props: { ...props, selection: hinted }, global: { stubs: { ...stubs, Teleport: true } } })
  await flushPromises()
  await wrapper.get('input[type="date"]').setValue('2026-11-30')
  const create = () => wrapper.get('form').trigger('submit')
  const button = (text: string) => wrapper.findAll('button').find(b => b.text() === text)!
  await create()
  expect(wrapper.text()).toContain('下单前风险核对')
  expect(api.create).not.toHaveBeenCalled()
  await button('返回核对').trigger('click')
  expect(wrapper.text()).not.toContain('下单前风险核对')
  expect(api.create).not.toHaveBeenCalled()
  await create()
  await button('核对后仍然创建').trigger('click')
  await flushPromises()
  expect(api.create).toHaveBeenCalledTimes(1)
  wrapper.unmount()
})

it('keeps only one create in flight for a mixed batch with a changed, paused split row', async () => {
  const pausedOnly = { batchId: 'B1', source: { ...source, contract_no: '53609', source_reference: 'SO-3', source_row: 4, note: '客户暂停' } }
  const mixed = [
    { batchId: 'B1', source: { ...source, customer_due_date: '2026-12-08', source_customer_due_date: '2026-12-08',
      note: '验货改期；客人暂停；RL-500-2拆单' } },
    selection[1]!,
    pausedOnly,
  ]
  api.importDetail.mockResolvedValue(batch(mixed))
  let finish!: (result: []) => void
  api.create.mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
  const wrapper = mount(Dialog, { props: { ...props, selection: [...selection, pausedOnly] }, global: { stubs: { ...stubs, Teleport: true } } })
  await flushPromises()
  await wrapper.get('input[type="date"]').setValue('2026-11-30')
  const form = wrapper.get('form')
  await form.trigger('submit')
  await form.trigger('submit')
  expect(wrapper.text()).toContain('下单前风险核对')
  const riskRows = wrapper.get('[aria-label="本次采购风险排期"]').findAll('li').map(row => row.text())
  expect(riskRows).toHaveLength(2)
  expect(riskRows[0]).toContain('排期 53607')
  expect(riskRows[0]).toContain('客人暂停')
  expect(riskRows[0]).toContain('核查母单')
  expect(riskRows[1]).toContain('排期 53609')
  expect(riskRows[1]).toContain('客户暂停')
  expect(riskRows[1]).not.toContain('核查母单')
  expect(api.create).not.toHaveBeenCalled()
  const confirm = wrapper.findAll('button').find(button => button.text() === '核对后仍然创建')!
  await Promise.all([confirm.trigger('click'), confirm.trigger('click')])
  expect(api.create).toHaveBeenCalledTimes(1)
  expect(api.create.mock.calls[0]![0].sources).toEqual([
    { batch_id: 'B1', source_sheet: 'ITEM', source_row: 2 },
    { batch_id: 'B1', source_sheet: 'ITEM', source_row: 3 },
    { batch_id: 'B1', source_sheet: 'ITEM', source_row: 4 },
  ])
  finish([])
  await flushPromises()
  expect(api.create).toHaveBeenCalledTimes(1)
  wrapper.unmount()
})
