import {
  unifiedApiMock, routerReplaceMock, routeState, authStoreMock, authStoreState,
  cartonApiMock, mountView, findButton, businessDateOffset, orderFixture,
  mockReceiptWorkspace, pendingScheduleFixture, mockWeeklySchedule, mountCurrentScheduleSource, setupCartonWorkspace,
} from './cartonProcurementHarness'
import { defineComponent, reactive, type Component } from 'vue'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'
import CartonScheduleComparison from '@/components/CartonScheduleComparison.vue'
import CartonScheduleBatchDialog from '@/components/CartonScheduleBatchDialog.vue'
import type { CartonImportBatchResponse, CartonImportPreviewRow, CartonScheduleOrderMark } from '@/api/cartonProcurement'
import { orderDraftKey, readOrderDraft, writeOrderDraft, type OrderDraft } from '@/features/carton-procurement/orderDraft'
import { clearScheduleBatchDraft, writeScheduleBatchDraft } from '@/features/carton-procurement/scheduleBatch'
import { http } from '@/lib/http'

describe('Weekly schedule, history and import operations', () => {
  setupCartonWorkspace()

  it('loads schedule labels only for pinned order details and applies the optional difference filter on the server', async () => {
    const order = orderFixture('CT-DIFFERENCE', businessDateOffset(15), 'COMPLETED')
    mockReceiptWorkspace([order])
    unifiedApiMock.scheduleDifferences.mockRejectedValueOnce(new Error('timeout')).mockResolvedValue({ [order.id]: '与排期有差异（历史待核）' })
    const wrapper = mountView('orders')
    try {
      await flushPromises()
      expect(unifiedApiMock.scheduleDifferences).not.toHaveBeenCalled()
      const card = wrapper.get('[data-order-no="CT-DIFFERENCE"]')
      const details = card.get('[aria-label="查看 CT-DIFFERENCE 完整订单明细"]')
      await details.trigger('mouseenter')
      await flushPromises()
      expect(unifiedApiMock.scheduleDifferences).not.toHaveBeenCalled()
      await details.trigger('click')
      await flushPromises()
      expect(unifiedApiMock.scheduleDifferences).toHaveBeenCalledExactlyOnceWith('huaxing', expect.any(String), [order.id], expect.any(AbortSignal))
      const section = wrapper.get('[aria-label="订单排期差异"]')
      expect(section.text()).toContain('排期差异暂未载入')
      await findButton(wrapper, '重试加载排期差异').trigger('click')
      await flushPromises()
      expect(section.text()).toContain('与排期有差异（历史待核）')
      expect(card.text()).not.toContain('与排期有差异（历史待核）')
      await wrapper.get('[aria-label="关闭订单明细"]').trigger('click')
      const filter = wrapper.get<HTMLInputElement>('input[type="checkbox"][aria-label="仅看与排期有差异"]')
      expect(filter.element.checked).toBe(false)
      unifiedApiMock.ledger.mockResolvedValueOnce({
        total: 1, can_create: true, statistics: { upcoming: 0 },
        items: [{ kind: 'PURCHASE', order, schedule_difference: '差异筛选已载入的本单变动' }],
      })
      unifiedApiMock.scheduleDifferences.mockResolvedValueOnce({ [order.id]: {
        label: '与排期有差异', groups: [{
          imported_at: '2026-12-19T11:48:47+08:00', sheet: 'ITEM表', row: 16, changes: [],
          fields: [{ field: 'customer_due_date', schedule: '2027-02-16', order: '2027-01-21', delta: -26, timing: ['at_creation'] }],
        }],
      } })
      await filter.setValue(true)
      await flushPromises()
      expect(unifiedApiMock.ledger).toHaveBeenLastCalledWith('huaxing', expect.objectContaining({ schedule_difference: 1, offset: 0 }), expect.any(AbortSignal))
      await wrapper.get('[aria-label="查看 CT-DIFFERENCE 完整订单明细"]').trigger('click')
      await flushPromises()
      expect(unifiedApiMock.scheduleDifferences).toHaveBeenCalledTimes(3)
      const comparison = wrapper.get('[aria-label="订单排期差异"]')
      expect(comparison.text()).toContain('下单时已有差异')
      expect(comparison.text()).toContain('提前 26 天')
      expect(comparison.text()).toContain('2027-02-16')
      expect(comparison.text()).toContain('2027-01-21')
      expect(comparison.text()).not.toContain('产品订单数量')
      expect(comparison.text()).toContain('ITEM表 第 16 行')
    } finally { wrapper.unmount() }
  })

  it('keeps an inspection-only review visible without inventing a delivery or quantity difference', () => {
    const wrapper = mount(CartonScheduleComparison, { props: { comparison: {
      label: '排期有新变动待核', groups: [{
        imported_at: '2026-12-19T11:48:47+08:00', sheet: 'ITEM表', row: 16, changes: ['验货日期'], fields: [],
      }],
    } } })
    expect(wrapper.text()).toContain('排期待核对项')
    expect(wrapper.text()).toContain('验货日期')
    expect(wrapper.find('table').exists()).toBe(false)
    wrapper.unmount()
  })

  it('shows both causes, handles small quantity differences and avoids guessing dates', () => {
    const wrapper = mount(CartonScheduleComparison, { props: { comparison: {
      label: '排期有新变动待核', groups: [{
        imported_at: '2026-12-19T11:48:47+08:00', sheet: 'ITEM表', row: 16, changes: ['数量'],
        fields: [
          { field: 'quantity', schedule: '1234.000000', order: '1200.000000', delta: '-34.000000', timing: ['at_creation', 'schedule_changed'] },
          { field: 'customer_due_date', schedule: '2027-01-11 / 2027-01-13', order: '2027-01-21', delta: null, timing: [] },
        ],
      }],
    } } })
    expect(wrapper.text()).toContain('排期差异 · 2 项')
    expect(wrapper.text()).toContain('下单时已有差异 · 下单后排期有变更')
    expect(wrapper.text()).toContain('1,234')
    expect(wrapper.text()).toContain('少订 34')
    expect(wrapper.text()).toContain('差异时间待核实')
    expect(wrapper.text()).toContain('请核对日期')
    expect(wrapper.text()).not.toContain('推迟')
    wrapper.unmount()
  })

  it.each(['0004685', ''])('prefills actual source PO %s without substituting the contract or SO', async customer_po => {
    mockReceiptWorkspace([])
    const { view, read } = mountCurrentScheduleSource(pendingScheduleFixture('RL-452547-8', 4, { source_reference: 'RL-452547-8', customer_po }))
    try {
      await flushPromises()
      await findButton(view, '从当前汇总下单').trigger('click'); await flushPromises()
      expect(view.get<HTMLInputElement>('[aria-label="客户 PO"]').element.value).toBe(customer_po)
      expect(view.get<HTMLInputElement>('[aria-label="合同号"]').element.value).toBe('RL-452547-8')
    } finally { read.mockRestore(); view.unmount() }
  })

  it.each(['WEEKLY_SCHEDULE', 'INSPECTION_SCHEDULE'])('supersedes an in-flight refresh after %s undo without reviving results or exceptions', async (kind) => {
    mockReceiptWorkspace([])
    const batch = { id: 'B-STALE', factory_id: 'huaxing', import_type: kind, status: 'REQUIRES_REVIEW', original_filename: '旧响应排期.xlsx',
      schedule_withdraw: kind === 'WEEKLY_SCHEDULE' ? { source_kind: '', row_count: 1, effective_rows: 1, represented_sources: 1,
        later_generated: false, blockers: [], automatic_exceptions: 1 } : null,
      created_at: '2026-09-17T10:00:00', imported_by_name: '仓管', parse_summary: { history_access: 'OWN', row_count: 1, rows: [{
        source_sheet: '排期', source_row: 2, reference: 'SC-STALE-RESULT', contract_no: 'SC-STALE-RESULT',
        customer_name: 'Dickie', item_no: 'ITEM-STALE', product_name: '旧排期产品', quantity: 120,
        match_status: 'MISSING_ORDER', reminder_status: 'MISSING_ORDER', suggestion: '请复核旧结果',
      }] } }
    const exception = { id: 'EX-ID-STALE', exception_no: 'EX-STALE', factory_id: 'huaxing', source_type: kind,
      source_id: batch.id, category: 'MISSING_ORDER', severity: 'MEDIUM', customer_name: 'Dickie', customer_code: 'DICKIE',
      contract_no: 'SC-STALE-RESULT', item_no: 'ITEM-STALE', title: '旧排期待办', description: '', owner_department: '纸箱仓',
      status: 'OPEN', resolution_note: '', revision: 1, created_at: batch.created_at, updated_at: batch.created_at }
    cartonApiMock.listExceptions.mockResolvedValue([exception])
    cartonApiMock.listImports.mockImplementation(async (_factory: string, type: string) => type === kind ? [batch] : [])
    const wrapper = mountView('weekly-check'); await flushPromises()
    if (kind === 'INSPECTION_SCHEDULE') {
      await findButton(wrapper, '下周查货提醒').trigger('click'); await flushPromises()
    }
    if (kind === 'WEEKLY_SCHEDULE') {
      expect(wrapper.find('[data-testid="carton-schedule-summary"]').exists()).toBe(true)
      await findButton(wrapper, '核对历史').trigger('click'); await flushPromises()
    } else {
      expect(wrapper.text()).toContain('SC-STALE-RESULT')
    }
    let releaseOld!: (page: { items: typeof batch[]; total: number }) => void
    const oldResponse = new Promise<{ items: typeof batch[]; total: number }>(resolve => { releaseOld = resolve })
    cartonApiMock.listImportsPage.mockReturnValueOnce(oldResponse)
    const pageReads = cartonApiMock.listImportsPage.mock.calls.length
    await findButton(wrapper, '刷新').trigger('click'); await flushPromises()
    expect(cartonApiMock.listImportsPage).toHaveBeenCalledTimes(pageReads + 1)
    expect(cartonApiMock.listImportsPage).toHaveBeenLastCalledWith('huaxing', expect.objectContaining({ types: expect.arrayContaining([kind]) }))
    if (kind === 'INSPECTION_SCHEDULE') {
      await findButton(wrapper, '核对历史').trigger('click'); await flushPromises()
    }
    if (kind === 'WEEKLY_SCHEDULE') {
      cartonApiMock.previewScheduleWithdrawal.mockResolvedValue({ ...batch.schedule_withdraw, filename: batch.original_filename,
        unique_count: 1, resurfaced_count: 0, replacement_count: 0, net_difference: -1, preview_fingerprint: 'checked' })
      await findButton(wrapper, '预览撤销').trigger('click'); await flushPromises()
      await wrapper.get('#schedule-withdraw-confirmation textarea').setValue('确认撤回错误排期')
      await wrapper.get('#schedule-withdraw-confirmation input[type=checkbox]').setValue(true)
    } else {
      await wrapper.get('[aria-label="撤销本次导入 旧响应排期.xlsx"]').trigger('click'); await flushPromises()
    }
    cartonApiMock.undoScheduleImport.mockImplementation(async () => {
      const updated = { ...batch, status: 'REJECTED' }
      cartonApiMock.listExceptions.mockResolvedValue([])
      cartonApiMock.listImports.mockImplementation(async (_factory: string, type: string) => type === kind ? [updated] : [])
      return updated
    })
    const readsBeforeUndo = cartonApiMock.listImportsPage.mock.calls.length
    const form = kind === 'WEEKLY_SCHEDULE' ? wrapper.get('#schedule-withdraw-confirmation').element :
      wrapper.get('[aria-label="导入批次撤销原因"]').element.closest('form')!
    form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
    await flushPromises()
    expect(cartonApiMock.listImportsPage.mock.calls.length).toBeGreaterThan(readsBeforeUndo)
    releaseOld({ items: [batch], total: 1 }); await flushPromises()
    expect(wrapper.text()).toContain('已整批撤销 旧响应排期.xlsx 的核对结果和异常工作项')
    expect(wrapper.text()).not.toContain('SC-STALE-RESULT')
    expect(wrapper.find('[aria-label="撤销本次导入 旧响应排期.xlsx"]').exists()).toBe(false)
    expect(wrapper.findAll('button').some(button => button.text() === '查看结果')).toBe(false)
    routerReplaceMock.mockImplementation(async (target: { query: Record<string, string> }) => { Object.assign(routeState.query, target.query) })
    routeState.query.tab = 'exceptions'; await flushPromises()
    expect(routeState.query.tab).toBe('weekly-check')
    expect(wrapper.text()).not.toContain('旧排期待办')
    expect(wrapper.find('[data-testid="carton-schedule-summary"]').exists()).toBe(true)
    expect(wrapper.text()).not.toContain('EX-STALE')
    wrapper.unmount()
  })

  it.each(['WEEKLY_SCHEDULE', 'INSPECTION_SCHEDULE'])('confirms whole %s undo once and shows the retained inactive batch', async (kind) => {
    mockReceiptWorkspace([])
    const batch = { id: 'B-UNDO', factory_id: 'huaxing', import_type: kind, status: 'REQUIRES_REVIEW', original_filename: '待撤销排期.xlsx',
      schedule_withdraw: kind === 'WEEKLY_SCHEDULE' ? { source_kind: '', row_count: 2, effective_rows: 1, represented_sources: 2,
        later_generated: false, blockers: [], automatic_exceptions: 1 } : null,
      created_at: '2026-09-17T10:00:00', imported_by_name: '仓管', parse_summary: { history_access: 'OWN', row_count: 2, rows: [] } }
    cartonApiMock.listImports.mockImplementation(async (_factory: string, type: string) => type === kind ? [batch] : [])
    const wrapper = mountView('weekly-check'); await flushPromises()
    if (kind === 'INSPECTION_SCHEDULE') {
      await findButton(wrapper, '下周查货提醒').trigger('click'); await flushPromises()
    }
    await findButton(wrapper, '核对历史').trigger('click'); await flushPromises()
    if (kind === 'WEEKLY_SCHEDULE') {
      cartonApiMock.previewScheduleWithdrawal.mockResolvedValue({ ...batch.schedule_withdraw, filename: batch.original_filename,
        unique_count: 1, resurfaced_count: 0, replacement_count: 0, net_difference: -1, preview_fingerprint: 'checked' })
      await findButton(wrapper, '预览撤销').trigger('click'); await flushPromises()
      expect(wrapper.text()).toContain('本次退回会移除 1 条独有有效行')
      expect((findButton(wrapper, '确认退回').element as HTMLButtonElement).disabled).toBe(true)
      await wrapper.get('#schedule-withdraw-confirmation input[type=checkbox]').setValue(true)
    } else {
      await wrapper.get('[aria-label="撤销本次导入 待撤销排期.xlsx"]').trigger('click'); await flushPromises()
      expect(wrapper.text()).toContain('不支持单条删除')
    }
    expect(cartonApiMock.undoScheduleImport).not.toHaveBeenCalled()
    const reason = wrapper.get(kind === 'WEEKLY_SCHEDULE' ? '#schedule-withdraw-confirmation textarea' : '[aria-label="导入批次撤销原因"]')
    await reason.setValue('本次文件上传错误')
    cartonApiMock.undoScheduleImport.mockImplementation(async () => {
      const updated = { ...batch, status: 'REJECTED' }
      cartonApiMock.listImports.mockImplementation(async (_factory: string, type: string) => type === kind ? [updated] : [])
      return updated
    })
    await reason.element.closest('form')!.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
    await flushPromises()
    if (kind === 'WEEKLY_SCHEDULE') {
      expect(cartonApiMock.undoScheduleImport).toHaveBeenCalledExactlyOnceWith('huaxing', batch.id, '本次文件上传错误',
        expect.objectContaining({ confirmed: true, preview_fingerprint: 'checked', request_id: expect.any(String) }))
    } else {
      expect(cartonApiMock.undoScheduleImport).toHaveBeenCalledExactlyOnceWith('huaxing', batch.id, '本次文件上传错误')
    }
    expect(wrapper.text()).toContain('已整批撤销')
    expect(wrapper.find('[aria-label="撤销本次导入 待撤销排期.xlsx"]').exists()).toBe(false)
    expect(wrapper.findAll('button').some(button => button.text() === '查看结果')).toBe(false)
    wrapper.unmount()
  })

  it('filters schedule history by the factory customer code and supports unbound batches', async () => {
    const weeklyBatch = mockWeeklySchedule([pendingScheduleFixture('SC-HISTORY-BOUND')])
    const bound = { ...weeklyBatch, original_filename: '客户有编号.xlsx', detail_loaded: false,
      parse_summary: { row_count: 1, schedule_customer: { customer_code: 'BIZ-42', customer_name: '展示用客户名' } } }
    const unbound = { ...bound, id: 'CIB-UNBOUND', original_filename: '未绑定排期.xlsx', parse_summary: { row_count: 1 } }
    const archived = { ...bound, id: 'CIB-ARCHIVED', original_filename: '旧客户排期.xlsx',
      parse_summary: { row_count: 1, schedule_customer: { customer_code: 'ARCHIVED', customer_name: '旧客户' } } }
    cartonApiMock.listCustomers.mockResolvedValue([{ id: 'customer-42', factory_id: 'huaxing', customer_code: 'BIZ-42', customer_name: '展示用客户名', status: 'ACTIVE' }])
    cartonApiMock.listImports.mockImplementation(async (_factory: string, kind: string) => kind === 'WEEKLY_SCHEDULE' ? [bound, unbound, archived] : [])
    cartonApiMock.importCustomerOptions.mockResolvedValue([{ code: 'ARCHIVED', label: '旧客户' }])
    cartonApiMock.importDetail.mockResolvedValue(weeklyBatch)
    const view = mountView('weekly-check')
    try {
      await flushPromises()
      expect(view.find('[data-testid="carton-schedule-summary"]').exists()).toBe(true)
      expect(cartonApiMock.listImportsPage).not.toHaveBeenCalled()
      expect(cartonApiMock.listExceptions).not.toHaveBeenCalled()
      expect(cartonApiMock.synchronizeBusinessCustomers).not.toHaveBeenCalled()
      await findButton(view, '核对历史').trigger('click'); await flushPromises()
      const field = view.get('[aria-label="核对历史客户"]')
      expect(field.text()).toContain('展示用客户名')
      expect(field.text()).toContain('旧客户（历史客户）')
      await field.setValue('ARCHIVED'); await flushPromises()
      expect(view.get('[aria-label="核对历史批次"]').text()).toContain('旧客户排期.xlsx')
      await field.setValue('BIZ-42'); await flushPromises()
      expect(cartonApiMock.listImportsPage).toHaveBeenLastCalledWith('huaxing', expect.objectContaining({ customer: 'BIZ-42' }))
      expect(view.get('[aria-label="核对历史批次"]').text()).toContain('客户有编号.xlsx')
      expect(view.get('[aria-label="核对历史批次"]').text()).not.toContain('未绑定排期.xlsx')
      await field.setValue('__UNBOUND__'); await flushPromises()
      expect(view.get('[aria-label="核对历史批次"]').text()).toContain('未绑定排期.xlsx')
    } finally { view.unmount() }
  })

  it('uses the server grant for this exact JP batch, retries after refusal, and keeps the existing history export', async () => {
    mockReceiptWorkspace([])
    const sample = mockWeeklySchedule([pendingScheduleFixture('HKB-JP')])
    const digest = 'a'.repeat(64)
    cartonApiMock.listImports.mockImplementation(async (_factory: string, kind: string) =>
      kind === 'WEEKLY_SCHEDULE' ? ['JP', 'ORIGINAL', undefined].map((access, index) => ({
        ...sample, factory_id: 'huakang-b', import_type: kind, id: 'batch-' + index, source_sha256: digest,
        original_filename: '档案' + index + '.xlsx', parse_summary: { ...sample.parse_summary,
          history_access: 'BUSINESS', huakang_b_archive: digest, archive_download: access, download_scope_pending: index === 0 },
      })) : [])
    const view = mountView('weekly-check', {}, true, 'huakang-b')
    const get = vi.spyOn(http, 'get')
    try {
      await flushPromises()
      await findButton(view, '核对历史').trigger('click')
      await flushPromises()
      const history = view.get('[aria-label="核对历史批次"]')
      const named = (text: string) => history.findAll('button').filter(b => b.text() === text)
      expect(named('下载业务原表')).toHaveLength(1)
      expect(named('下载河源统一表')).toHaveLength(1)
      expect(named('下载混客原件')).toHaveLength(1)
      expect(history.text().match(/下载时核对整表归属/g)).toHaveLength(1)
      expect(named('查看结果')).toHaveLength(3)
      for (const [label, path] of [['下载业务原表', 'original'], ['下载河源统一表', 'archive-heyuan']] as const) {
        get.mockRejectedValueOnce(new Error('经办授权已变更'))
        await named(label)[0]!.trigger('click')
        await flushPromises()
        expect(get).toHaveBeenCalledWith('/carton-procurement/huakang-b-schedule/' + path,
          expect.objectContaining({ params: { factory_id: 'huakang-b', batch_id: 'batch-0', digest }, responseType: 'blob' }))
        expect(view.get('[role="alert"]').text()).toContain('档案0.xlsx')
        expect(named(label)[0]!.attributes('disabled')).toBeUndefined()
      }
    } finally { get.mockRestore(); view.unmount() }
  })

  it('limits Huakang B history actions to verified personal warehouse uploads for both schedule types', async () => {
    mockReceiptWorkspace([])
    const sample = mockWeeklySchedule([pendingScheduleFixture('HKB-HISTORY')])
    cartonApiMock.listImports.mockImplementation(async (_factory: string, kind: string) =>
      ['OWN', 'OTHER', 'BUSINESS', 'UNKNOWN', undefined].map(access => ({
        ...sample, factory_id: 'huakang-b', import_type: kind, id: kind + access,
        original_filename: kind + access + '.xlsx', imported_by_name: '同名仓管',
        parse_summary: { ...sample.parse_summary, history_access: access },
        // Even a stale action attached to a read-only row must not expose a control.
        schedule_withdraw: kind === 'WEEKLY_SCHEDULE' ? { source_kind: '', blockers: [] } : null,
      })))
    const view = mountView('weekly-check', {}, true, 'huakang-b')
    try {
      await flushPromises()
      await findButton(view, '核对历史').trigger('click')
      await flushPromises()
      const history = view.get('[aria-label="核对历史批次"]')
      expect(history.text()).toContain('业务同步 · 不可撤销')
      expect(history.text()).toContain('他人上传 · 不可撤销')
      expect(history.text()).toContain('来源待核实 · 不可撤销')
      const buttons = history.findAll('button')
      const actions = history.findAll('[role="group"]')
      expect(actions).toHaveLength(10)
      for (const group of actions) {
        expect(group.findAll('button').at(-1)?.text()).toBe('查看结果')
      }
      expect(buttons.filter(item => item.text() === '查看结果')).toHaveLength(10)
      expect(buttons.filter(item => item.text() === '预览撤销')).toHaveLength(1)
      expect(buttons.filter(item => item.text() === '撤销本次导入').map(item => item.attributes('aria-label')))
        .toEqual(['撤销本次导入 INSPECTION_SCHEDULEOWN.xlsx'])
      await findButton(view, '预览撤销').trigger('click')
      await flushPromises()
      expect(cartonApiMock.previewScheduleWithdrawal).toHaveBeenCalledWith('huakang-b', 'WEEKLY_SCHEDULEOWN', expect.anything())
    } finally { view.unmount() }
  })

  it('opens the schedule history page with type, status filters and restores a batch result', async () => {
    mockReceiptWorkspace([])
    const weeklyBatch = mockWeeklySchedule([pendingScheduleFixture('SC-HISTORY-W')])
    const weeklySummary = { ...weeklyBatch, detail_loaded: false, original_filename: '周排期.xlsx', created_at: '2026-09-17T10:00:00', imported_by_name: '业务员甲',
      parse_summary: { row_count: 3, review_count: 4, schedule_customer: { customer_code: 'DICKIE', customer_name: 'Dickie' }, schedule_coverage: { as_of_date: '2026-09-15' } } }
    const inspectionBatch = { ...weeklyBatch, id: 'B-HIST-INSPECTION', import_type: 'INSPECTION_SCHEDULE', original_filename: '查货.xlsx',
      created_at: '2026-09-10T09:00:00', status: 'REJECTED', parse_summary: { row_count: 2, issue_count: 1, advance_days: 3 } }
    cartonApiMock.listImports.mockImplementation(async (_factory: string, type: string) => type === 'WEEKLY_SCHEDULE' ? [weeklySummary] : [inspectionBatch])
    const get = vi.spyOn(http, 'get').mockResolvedValue({ data: weeklyBatch })
    const w = mountView('weekly-check', { CartonScheduleSummary: true }); await flushPromises()
    try {
      await findButton(w, '核对历史').trigger('click'); await flushPromises()
      const list = () => w.get('[aria-label="核对历史批次"]')
      expect(w.get('h1 + span').text()).toBe('正式台账')
      expect(w.text()).not.toContain('核对历史读取失败')
      expect(w.get('[data-testid="latest-schedule-hint"]').text()).toContain('本厂最近一次排期导入')
      expect(w.get('[data-testid="latest-schedule-hint"]').text()).toContain('Dickie')
      expect(list().text()).toContain('周排期.xlsx')
      expect(list().text()).toContain('业务员甲')
      expect(list().text()).toContain('待人工确认 4')
      expect(list().text()).toContain('排期版本 2026-09-15')
      expect(list().text()).toContain('查货.xlsx')
      expect(list().text()).toContain('已整批撤销')

      await w.get('[aria-label="核对历史类型"]').setValue('WEEKLY_SCHEDULE'); await flushPromises()
      expect(list().text()).toContain('周排期.xlsx')
      expect(list().text()).not.toContain('查货.xlsx')
      await w.get('[aria-label="核对历史类型"]').setValue('ALL')
      await w.get('[aria-label="核对历史状态"]').setValue('REJECTED'); await flushPromises()
      expect(list().text()).toContain('查货.xlsx')
      expect(list().text()).not.toContain('周排期.xlsx')
      await w.get('[aria-label="核对历史状态"]').setValue('ALL'); await flushPromises()

      await findButton(w, '查看结果').trigger('click'); await flushPromises()
      expect(w.find('[aria-label="核对历史批次"]').exists()).toBe(true)
      expect(w.get('[role="dialog"]').text()).toContain('SC-HISTORY-W')
      expect(get).toHaveBeenCalledWith(`/carton-procurement/schedule-history/${weeklyBatch.id}`,
        expect.objectContaining({ params: { factory_id: 'huaxing' } }))
      expect(cartonApiMock.importDetail).not.toHaveBeenCalled()
    } finally { get.mockRestore(); w.unmount() }
  })

  it('protects history on a real read failure, reconnects on retry and handles filter errors within history', async () => {
    mockReceiptWorkspace([])
    mockWeeklySchedule([pendingScheduleFixture('SC-HISTORY-RETRY')])
    const w = mountView('weekly-check'); await flushPromises()
    try {
      cartonApiMock.listImportsPage.mockRejectedValueOnce(new Error('排期服务暂不可用'))
      await findButton(w, '核对历史').trigger('click'); await flushPromises()
      expect(w.get('h1 + span').text()).toBe('未连接 · 只读预览')
      expect(w.text()).toContain('核对历史读取失败：排期服务暂不可用')

      await findButton(w, '重试').trigger('click'); await flushPromises()
      expect(w.get('h1 + span').text()).toBe('正式台账')
      expect(w.text()).not.toContain('核对历史读取失败')
      expect(w.get('[aria-label="核对历史批次"]').text()).toContain('业务排期.xlsx')

      cartonApiMock.listImportsPage.mockRejectedValueOnce(new Error('筛选读取失败'))
      await w.get('[aria-label="核对历史状态"]').setValue('ACTIVE'); await flushPromises()
      expect(w.get('[aria-label="核对历史批次"] [role="alert"]').text()).toBe('筛选读取失败')
      expect(w.get('h1 + span').text()).toBe('正式台账')
    } finally { w.unmount() }
  })

  it('hides deletion and undo controls without their scoped permissions', async () => {
    mockReceiptWorkspace([{ ...orderFixture('H-NO-PERM', businessDateOffset(3)), can_delete: true }])
    authStoreMock.can.mockImplementation(((permission: string) => !['carton_procurement:order_write', 'carton_procurement:import'].includes(permission)) as () => boolean)
    cartonApiMock.listImports.mockResolvedValue([{ id: 'B', status: 'REQUIRES_REVIEW', import_type: 'WEEKLY_SCHEDULE', original_filename: 'read-only.xlsx', created_at: '', parse_summary: { rows: [] } }])
    const orders = mountView('orders'); await flushPromises()
    expect(orders.text()).not.toContain('批量删除订单')
    orders.unmount()
    const weekly = mountView('weekly-check'); await flushPromises()
    await findButton(weekly, '核对历史').trigger('click'); await flushPromises()
    expect(weekly.find('[aria-label="撤销本次导入 read-only.xlsx"]').exists()).toBe(false)
    weekly.unmount()
  })

  it('loads master data without downloading orders, schedules, inventory or logs', async () => {
    cartonApiMock.listCustomers.mockResolvedValue([])
    const wrapper = mountView('master-data', { CartonMasterWorkspace: true }); await flushPromises()
    for (const name of ['listOrders', 'listMovements', 'listInventoryBalances', 'listImports', 'listImportsPage', 'listAuditEvents', 'listReceipts'] as const) expect(cartonApiMock[name], name).not.toHaveBeenCalled()
    expect(wrapper.find('carton-master-workspace-stub').exists()).toBe(true)
    expect(wrapper.text()).not.toContain('后端不可用')
    wrapper.unmount()
  })
  it('separates missing-order checks from advance delivery reminders', async () => {
    cartonApiMock.listCustomers.mockResolvedValue([])
    cartonApiMock.listOrders.mockResolvedValue([])
    cartonApiMock.listMovements.mockResolvedValue([])
    cartonApiMock.listInventoryBalances.mockResolvedValue([])
    cartonApiMock.listClosings.mockResolvedValue([])
    cartonApiMock.listExceptions.mockResolvedValue([])
    cartonApiMock.uploadInspectionSchedule.mockResolvedValue({
      id: 'CIB-INSPECTION-1',
      factory_id: 'huaxing',
      import_type: 'INSPECTION_SCHEDULE',
      import_profile: '{"advance_days":3}',
      original_filename: '下周查货合同.xlsx',
      source_sha256: 'hash',
      status: 'REQUIRES_REVIEW',
      duplicate: false,
      parse_summary: {
        row_count: 1,
        matched_count: 1,
        issue_count: 0,
        reminder_count: 1,
        overdue_count: 0,
        due_soon_count: 0,
        rows: [{
          source_sheet: '排期',
          source_row: 2,
          reference: 'SC700145365',
          po_numbers: 'PO-001',
          customer_name: 'Dickie',
          item_no: '203302044',
          product_name: '多文盒',
          quantity: 3600,
          inspection_window: '8月10日-8月13日',
          inspection_start_date: '2026-08-10',
          required_delivery_date: '2026-08-07',
          advance_days: 3,
          days_until_delivery: 2,
          reminder_status: 'UPCOMING',
          match_status: 'MATCHED',
          order_status: 'CONFIRMED',
          order_no: 'CT-260805-006',
          suggestion: '请在 2026-08-07 前完成纸箱交货，距最迟交货日 2 天',
        }],
      },
    })

    const wrapper = mountView('weekly-check')
    await flushPromises()

    expect(wrapper.text()).toContain('排期核对')
    expect(wrapper.text()).toContain('下周查货提醒')
    expect(wrapper.text()).toContain('补导排期')

    await findButton(wrapper, '下周查货提醒').trigger('click')
    await wrapper.get('input[aria-label="提前交货天数"]').setValue('3')
    const input = wrapper.get('input[aria-label="选择下周查货合同文件"]')
    const file = new File(['xlsx'], '下周查货合同.xlsx', {
      type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    })
    Object.defineProperty(input.element, 'files', { configurable: true, value: [file] })
    await input.trigger('change')
    await flushPromises()

    expect(cartonApiMock.uploadInspectionSchedule).toHaveBeenCalledWith('huaxing', file, 3)
    expect(wrapper.text()).toContain('最迟交货日')
    expect(wrapper.text()).toContain('2026-08-07')
    expect(wrapper.text()).toContain('待提前交货')
    expect(wrapper.text()).toContain('只生成纸箱部提醒')
  })

  it.each([true, false])('opens the chosen schedule without a draft prompt (same source: %s)', async (sameSource) => {
    authStoreState.currentUser = { id: 'DRAFT-REPLACE', identity: { employment_epoch: 1 } }
    mockReceiptWorkspace([])
    const source = pendingScheduleFixture('SC-DRAFT-REPLACE', 4)
    const { view: wrapper, read } = mountCurrentScheduleSource(source); await flushPromises()
    await findButton(wrapper, '从当前汇总下单').trigger('click'); await flushPromises()
    await wrapper.get('[aria-label="订单备注"]').setValue('OLD-DRAFT-NOTE')
    await wrapper.get('[aria-label="关闭新建订单"]').trigger('click'); await flushPromises()
    expect(Object.keys(window.localStorage).filter(key => key.includes('carton-order-draft'))).toHaveLength(1)
    expect(wrapper.text()).not.toContain('继续单笔排期草稿')
    const current = sameSource ? { ...source, note: '暂停，先核母单', split_source: '母单' }
      : pendingScheduleFixture('SC-DRAFT-NEXT', 5)
    read.mockResolvedValue({ row: current, filename: '有效排期.xlsx' })
    await findButton(wrapper, sameSource ? '从当前汇总下单' : '打开另一条排期').trigger('click'); await flushPromises()
    expect(wrapper.find('[data-testid="order-form-overlay"]').exists()).toBe(true)
    const note = wrapper.get<HTMLTextAreaElement>('[aria-label="订单备注"]').element.value
    if (sameSource) {
      expect(note).toBe('OLD-DRAFT-NOTE')
      expect(wrapper.get('[data-testid="order-draft-status"]').text()).toContain('已恢复单笔排期草稿')
    } else {
      expect(note).toContain('第 5 行')
      expect(note).not.toContain('OLD-DRAFT-NOTE')
    }
    expect(read).toHaveBeenLastCalledWith('huaxing', { batch_id: 'BATCH-ORDER-ACTIONS', source_sheet: 'ITEM表', source_row: current.source_row })
    expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    wrapper.unmount()
    read.mockRestore()
  })

  it('keeps the original request when a different schedule is opened before submission is verified', async () => {
    const userId = 'DRAFT-UNVERIFIED'
    authStoreState.currentUser = { id: userId, identity: { employment_epoch: 1 } }
    mockReceiptWorkspace([])
    const previous = pendingScheduleFixture('SC-DRAFT-UNVERIFIED', 4)
    const { view: wrapper, read } = mountCurrentScheduleSource(previous)
    await flushPromises()
    await findButton(wrapper, '\u4ece\u5f53\u524d\u6c47\u603b\u4e0b\u5355').trigger('click'); await flushPromises()
    await wrapper.get('[aria-label="\u5173\u95ed\u65b0\u5efa\u8ba2\u5355"]').trigger('click'); await flushPromises()
    const context = { userId, employmentEpoch: 1, factoryId: 'huaxing', orderKind: 'REGULAR' as const }
    const key = orderDraftKey(context)
    const stored = JSON.parse(window.localStorage.getItem(key)!)
    const pending = JSON.stringify({ ...stored, draft: { ...stored.draft, submission: { requestId: 'SUBMISSION-UNVERIFIED', payloadFingerprint: '{}' } } })
    window.localStorage.setItem(key, pending)
    read.mockResolvedValue({ row: pendingScheduleFixture('SC-NEW-BUT-BLOCKED', 5), filename: '\u6709\u6548\u6392\u671f.xlsx' })
    await findButton(wrapper, '\u6253\u5f00\u53e6\u4e00\u6761\u6392\u671f').trigger('click'); await flushPromises()
    expect(wrapper.find('[data-testid="order-form-overlay"]').exists()).toBe(false)
    expect(wrapper.text()).toContain('\u4e0a\u6b21\u6392\u671f\u4e0b\u5355\u7684\u7ed3\u679c\u5f85\u6838\u5b9e')
    expect(window.localStorage.getItem(key)).toBe(pending)
    expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    wrapper.unmount()
    read.mockRestore()
  })

  it('verifies a frozen single schedule submission and reuses its original request and payload', async () => {
    authStoreState.currentUser = { id: 'DRAFT-VERIFY', identity: { employment_epoch: 1 } }
    mockReceiptWorkspace([])
    const source = pendingScheduleFixture('SC-DRAFT-VERIFY')
    const { view: wrapper, read } = mountCurrentScheduleSource(source)
    cartonApiMock.createOrder.mockRejectedValueOnce(new Error('提交响应超时'))
      .mockResolvedValueOnce(orderFixture('CT-VERIFIED', businessDateOffset(12), 'CONFIRMED'))
    cartonApiMock.submittedScheduleOrder.mockResolvedValueOnce(null)
    try {
      await flushPromises()
      await findButton(wrapper, '从当前汇总下单').trigger('click'); await flushPromises()
      const form = () => wrapper.get('[data-testid="order-form-overlay"] form')
      await form().get('[aria-label="纸质 1"]').setValue('A33+B')
      await form().get('[aria-label="规格 1"]').setValue('18*12.5*17.25')
      await form().trigger('submit'); await flushPromises()
      const first = cartonApiMock.createOrder.mock.calls[0]![0]
      expect(form().get('[aria-label="规格 1"]').element.closest('fieldset[disabled]')).not.toBeNull()
      const key = orderDraftKey({ userId: 'DRAFT-VERIFY', factoryId: 'huaxing', employmentEpoch: 1 })
      const frozen = window.localStorage.getItem(key)
      expect(JSON.parse(frozen!).draft.submission.requestId).toBe(first.request_id)
      expect(findButton(wrapper, '核实原提交').attributes('disabled')).toBeUndefined()
      await form().trigger('submit'); await flushPromises()
      expect(cartonApiMock.submittedScheduleOrder).toHaveBeenCalledWith('huaxing', first.request_id)
      expect(cartonApiMock.createOrder).toHaveBeenCalledTimes(1)
      expect(window.localStorage.getItem(key)).toBe(frozen)
      expect(findButton(wrapper, '按原提交资料重试').attributes('disabled')).toBeUndefined()
      await form().trigger('submit'); await flushPromises()
      expect(cartonApiMock.createOrder.mock.calls[1]![0]).toEqual(first)
      expect(window.localStorage.getItem(key)).toBeNull()
    } finally { wrapper.unmount(); read.mockRestore() }
  })

  it('schedule import keeps only the incremental declaration without a hidden full mode', async () => {
    mockReceiptWorkspace([]); mockWeeklySchedule([pendingScheduleFixture('SC-SCOPE')])
    cartonApiMock.listCustomers.mockResolvedValue(['DICKIE', 'BUZZ'].map(code => ({ factory_id: 'huaxing', customer_code: code, customer_name: code, status: 'ACTIVE' })))
    const w = mountView('weekly-check'); await flushPromises()
    try {
      expect(w.find('#carton-weekly-import').exists()).toBe(false)
      await findButton(w, '补导排期').trigger('click'); await flushPromises()
      await w.get('[aria-label="业务排期导入客户"]').setValue('DICKIE')
      expect(w.find('[aria-label="排期导入方式"]').exists()).toBe(false)
      expect(w.get('[data-testid="carton-schedule-import-mode"]').text()).toBe('增量 · 只更新出现的记录')
      expect(w.find('[aria-label="客户交期覆盖开始"]').exists()).toBe(false)
      expect(w.find('[aria-label="客户交期覆盖结束"]').exists()).toBe(false)
      expect(w.find('[aria-label="确认全量排期完整性"]').exists()).toBe(false)
      await w.get('[aria-label="业务排期日期"]').setValue('2026-09-01')
      expect(findButton(w, '确认导入').attributes('disabled')).toBeDefined()
      const clientFile = w.get<HTMLInputElement>('[aria-label="选择每周排期文件"]')
      Object.defineProperty(clientFile.element, 'files', { value: [new File(['one'], '客户原排期.xlsx')] })
      await clientFile.trigger('change'); await flushPromises()
      expect(findButton(w, '确认导入').attributes('disabled')).toBeUndefined()
      await w.get('[aria-label="业务排期导入客户"]').setValue('BUZZ')
      expect(findButton(w, '确认导入').attributes('disabled')).toBeDefined()
      await w.get('#carton-weekly-import').trigger('submit'); await flushPromises()
      expect(w.get<HTMLInputElement>('[aria-label="业务排期日期"]').element.value).toBe('2026-09-01')
      await w.get('[aria-label="关闭补导排期"]').trigger('click'); await flushPromises()
      await findButton(w, '补导排期').trigger('click'); await flushPromises()
      expect(w.get<HTMLSelectElement>('[aria-label="业务排期导入客户"]').element.value).toBe('BUZZ')
      expect(w.get<HTMLInputElement>('[aria-label="业务排期日期"]').element.value).toBe('2026-09-01')
      expect(findButton(w, '确认导入').attributes('disabled')).toBeDefined()
      expect(cartonApiMock.uploadWeeklySchedule).not.toHaveBeenCalled()
    } finally { w.unmount() }
  })

  it('schedule import surfaces the recoverable server error and keeps the entered business date', async () => {
    mockReceiptWorkspace([]); mockWeeklySchedule([pendingScheduleFixture('SC-SCOPE-EMPTY')])
    cartonApiMock.uploadWeeklySchedule.mockRejectedValueOnce(new Error('排期文件无法识别，请核对原始表格'))
    const w = mountView('weekly-check', { Teleport: true }); await flushPromises()
    try {
      await findButton(w, '补导排期').trigger('click'); await flushPromises()
      await w.get('[aria-label="业务排期导入客户"]').setValue('DICKIE')
      await w.get('[aria-label="业务排期日期"]').setValue('2026-09-01')
      const input = w.get<HTMLInputElement>('[aria-label="选择每周排期文件"]')
      Object.defineProperty(input.element, 'files', { value: [new File(['xlsx'], '排期.xlsx')] })
      await input.trigger('change'); await flushPromises()
      await w.get('#carton-weekly-import').trigger('submit'); await flushPromises()
      expect(w.get('#carton-weekly-import [role="alert"]').text()).toContain('排期文件无法识别')
      expect(w.get<HTMLInputElement>('[aria-label="业务排期日期"]').element.value).toBe('2026-09-01')
      expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    } finally { w.unmount() }
  })

  it('keeps the schedule coverage views hidden while the schedule detail stays available', async () => {
    mockReceiptWorkspace([]); mockWeeklySchedule([pendingScheduleFixture('SC-COVERAGE-VIEW')])
    const w = mountView('weekly-check'); await flushPromises()
    try {
      expect(w.find('[aria-label="排期核对工作区"]').exists()).toBe(false)
      expect(w.findAll('button').some(button => ['缺行待核实', '客户排期覆盖总览'].includes(button.text().trim()))).toBe(false)
      expect(w.find('[data-testid="carton-schedule-summary"]').exists()).toBe(true)
    } finally { w.unmount() }
  })

  it.each(['request', 'empty', 'reimport'] as const)('explains schedule import %s outcomes and keeps saved batches', async (stage) => {
    mockReceiptWorkspace([])
    const batch = mockWeeklySchedule([pendingScheduleFixture('SC-IMPORT-FAILURE')])
    cartonApiMock.listImports.mockResolvedValue([])
    if (stage === 'empty') Object.assign(batch.parse_summary, { rows: [], row_count: 0, warnings: ['缺少 Contract No. 表头'] })
    if (stage === 'reimport') batch.parse_summary.reimported_from_batch_id = 'CIB-WITHDRAWN'
    cartonApiMock.uploadWeeklySchedule.mockResolvedValue(batch)
    const wrapper = mountView('weekly-check', { Teleport: true }); await flushPromises()
    await findButton(wrapper, '补导排期').trigger('click'); await flushPromises()
    await wrapper.get('[aria-label="业务排期导入客户"]').setValue('DICKIE')
    await wrapper.get('[aria-label="业务排期日期"]').setValue('2026-09-01')
    if (stage === 'request') cartonApiMock.uploadWeeklySchedule.mockRejectedValueOnce({
      isAxiosError: true, message: 'Request failed with status code 422', response: { status: 422, data: { detail: '工作表缺少订单数量列' } },
    })
    const input = wrapper.get<HTMLInputElement>('[aria-label="选择每周排期文件"]')
    Object.defineProperty(input.element, 'files', { configurable: true, value: [new File(['xlsx'], '原排期.xlsx')] })
    await input.trigger('change'); await flushPromises()
    await wrapper.get('#carton-weekly-import').trigger('submit'); await flushPromises()
    if (stage === 'reimport') {
      expect(wrapper.text()).toContain('已重新导入为新批次，原撤销记录保留')
      expect(wrapper.find('[data-testid="carton-schedule-summary"]').exists()).toBe(true)
      expect(wrapper.find('#carton-weekly-import').exists()).toBe(false)
    } else if (stage === 'request') {
      expect(wrapper.get('#carton-weekly-import [role="alert"]').text()).toContain('排期导入失败：工作表缺少订单数量列')
    } else {
      expect(wrapper.get('[data-testid="carton-action-notice"]').text()).toContain('未识别到有效明细：缺少 Contract No. 表头')
    }
    expect(cartonApiMock.uploadWeeklySchedule).toHaveBeenCalledTimes(1)
    expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('discards an in-flight schedule import response after changing factory', async () => {
    mockReceiptWorkspace([])
    const batch = mockWeeklySchedule([pendingScheduleFixture('SC-STALE-IMPORT')])
    cartonApiMock.listImports.mockResolvedValue([])
    let resolveUpload!: (batch: CartonImportBatchResponse) => void
    cartonApiMock.uploadWeeklySchedule.mockImplementation(() => new Promise<CartonImportBatchResponse>(resolve => { resolveUpload = resolve }))
    const wrapper = mountView('weekly-check'); await flushPromises()
    expect(cartonApiMock.scheduleOrders).not.toHaveBeenCalled()
    expect(wrapper.text()).not.toContain("Cannot access 'scheduleEvidenceGeneration'")
    await findButton(wrapper, '补导排期').trigger('click'); await flushPromises()
    await wrapper.get('[aria-label="业务排期导入客户"]').setValue('DICKIE')
    await wrapper.get('[aria-label="业务排期日期"]').setValue('2026-09-01')
    const input = wrapper.get<HTMLInputElement>('[aria-label="选择每周排期文件"]')
    Object.defineProperty(input.element, 'files', { value: [new File(['bytes'], '旧厂排期.xlsx')] })
    await input.trigger('change'); await flushPromises()
    await wrapper.get('#carton-weekly-import').trigger('submit'); await flushPromises()
    expect(cartonApiMock.uploadWeeklySchedule).toHaveBeenCalledTimes(1)
    routeState.query.factory = 'huadeng'; await flushPromises()
    resolveUpload(batch); await flushPromises()
    expect(wrapper.text()).not.toContain('SC-STALE-IMPORT')
    expect(wrapper.text()).not.toContain('当前文件：')
    expect(wrapper.find('#carton-weekly-import').exists()).toBe(false)
    await findButton(wrapper, '补导排期').trigger('click'); await flushPromises()
    expect(wrapper.get('[aria-label="业务排期导入客户"]').element).toHaveProperty('value', '')
    expect(findButton(wrapper, '确认导入').attributes('disabled')).toBeDefined()
    wrapper.unmount()
  })

  it('only reads inspection history when switching into the inspection reminder page', async () => {
    mockReceiptWorkspace([])
    let finish!: (value: { items: CartonImportBatchResponse[]; total: number }) => void
    cartonApiMock.listImportsPage.mockReturnValueOnce(new Promise(resolve => { finish = resolve }))
    const wrapper = mountView('weekly-check'); await flushPromises()
    expect(cartonApiMock.listImportsPage).not.toHaveBeenCalled()
    await findButton(wrapper, '下周查货提醒').trigger('click'); await flushPromises()
    expect(cartonApiMock.scheduleEvidence).not.toHaveBeenCalled()
    expect(cartonApiMock.listImportsPage).toHaveBeenCalledWith('huaxing',
      expect.objectContaining({ types: ['INSPECTION_SCHEDULE'], limit: 20 }))
    finish({ items: [], total: 0 }); await flushPromises()
    expect(wrapper.text()).not.toContain('未连接 · 只读预览')
    wrapper.unmount()
  })

  it('resumes a batch draft from the current summary only for its original viewer and factory', async () => {
    mockReceiptWorkspace([])
    const source = pendingScheduleFixture('GROUP-DRAFT', 4)
    const viewer = { id: 'batch-draft-test', identity: { employment_epoch: 1, effective_context_key: 'scope' } }
    authStoreState.currentUser = viewer
    const key = JSON.stringify([viewer.id, 1, 'scope'])
    const selection = [{ batchId: 'ORIGINAL-BATCH', source }]
    writeScheduleBatchDraft(window.localStorage, key, 'huaxing', { preview: selection,
      papers: [{ packaging_type: '外箱', paper_quality: '', specification: '', dimension_unit: 'cm', unit: '个', usage_quantity: null }],
      planned: '', configId: '', configRevision: 0, note: '留存草稿', rush: false, rushReason: '', overrides: {} })
    const summary = defineComponent({
      props: { draftLabel: String }, emits: ['resume'],
      template: '<button v-if="draftLabel" @click="$emit(\'resume\', $event)">{{ draftLabel }}</button>',
    })
    const view = mountView('weekly-check', { CartonScheduleBatchDialog: true, CartonScheduleSummary: summary })
    try {
      await flushPromises()
      await findButton(view, '继续上次草稿').trigger('click')
      expect(view.getComponent(CartonScheduleBatchDialog).props()).toMatchObject({ open: true, selection, effectiveSelection: true })
      authStoreState.currentUser = { ...viewer, id: 'other-viewer' }; await flushPromises()
      expect(view.findAll('button').some(button => button.text() === '继续上次草稿')).toBe(false)
      expect(view.getComponent(CartonScheduleBatchDialog).props('open')).toBe(false)
    } finally {
      view.unmount()
      clearScheduleBatchDraft(window.localStorage, key, 'huaxing')
      authStoreState.currentUser = null
    }
  })

  it.each(['正单', '加单', '改单'])('prefills a %s order from the current schedule and retains its exact source on save', async (orderType) => {
    mockReceiptWorkspace([])
    cartonApiMock.scheduleOrders.mockImplementation(async () => {
      const saved = cartonApiMock.createOrder.mock.results.at(-1)
      return saved?.type === 'return' ? [await saved.value] : []
    })
    const source = pendingScheduleFixture('SC-SCHEDULE-NEW', 4, { order_type: orderType,
      split_source: 'SC-ORIGINAL', source_item_no: '10218840069' })
    const { view: wrapper, read } = mountCurrentScheduleSource(source); await flushPromises()
    await findButton(wrapper, '从当前汇总下单').trigger('click'); await flushPromises()
    const form = wrapper.get('[data-testid="order-form-overlay"] form')
    for (const [label, value] of [['订单客户', 'Dickie'], ['合同号', source.contract_no!], ['客户 PO', source.customer_po!],
      ['货号', 'ITEM-SCHEDULE'], ['产品名称', '消防车'], ['订单数量', '240'], ['客户交期', businessDateOffset(12)],
      ['计划交期', businessDateOffset(9)], ['纸品类型 1', '外箱'], ['每箱个数 1', '12']]) {
      expect(form.get<HTMLInputElement>(`input[aria-label="${label}"]`).element.value).toBe(value)
    }
    expect(form.find('input[aria-label="纸品类型 2"]').exists()).toBe(false)
    expect((form.get('input[aria-label=\"纸箱数量 1\"]').element as HTMLInputElement).value).toBe('20')
    expect(form.get<HTMLTextAreaElement>('[aria-label="订单备注"]').element.value).toContain(source.source_reference)
    expect(form.get<HTMLTextAreaElement>('[aria-label="订单备注"]').element.value).toContain('拆单来源：SC-ORIGINAL')
    expect(form.get<HTMLTextAreaElement>('[aria-label="订单备注"]').element.value).toContain('原表产品编号：10218840069')
    expect(form.text()).toContain(source.source_sheet + ' 第 ' + source.source_row + ' 行')
    expect(form.text()).not.toContain('来自业务排期')
    expect(form.find('[aria-label="业务排期加单提示"]').exists()).toBe(orderType === '加单')
    expect(form.get<HTMLTextAreaElement>('[aria-label="订单备注"]').element.value.includes('业务排期订单类型：加单')).toBe(orderType === '加单')
    expect(form.get<HTMLTextAreaElement>('[aria-label="订单备注"]').element.value.includes('业务排期订单类型：改单')).toBe(orderType === '改单')
    expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    await form.get('input[aria-label="纸质 1"]').setValue('A33+B')
    await form.get('input[aria-label="规格 1"]').setValue('18*12.5')
    await form.trigger('submit'); await flushPromises()
    expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    expect(form.text()).toContain('请按 长*宽*高 填写三组正数，例如 25*20*15')
    await form.get('input[aria-label="规格 1"]').setValue('18 12.5 17.25')
    await form.trigger('submit'); await flushPromises()
    await findButton(wrapper, '核对后仍然创建').trigger('click'); await flushPromises()
    expect(cartonApiMock.createOrder).toHaveBeenCalledWith(expect.objectContaining({ status: 'CONFIRMED',
      schedule_source: { batch_id: 'BATCH-ORDER-ACTIONS', source_sheet: 'ITEM表', source_row: 4 },
      contract_no: 'SC-SCHEDULE-NEW', customer_po: source.customer_po, item_no: source.item_no,
      customer_code: 'DICKIE', product_order_quantity: 240, customer_due_date: businessDateOffset(12),
      lines: [expect.objectContaining({ packaging_type: '外箱', specification: '18*12.5*17.25', usage_quantity: 12 })] }))
    expect(wrapper.find('[data-testid="order-form-overlay"]').exists()).toBe(false)
    expect(cartonApiMock.createOrder).toHaveBeenCalledTimes(1)
    expect(cartonApiMock.setScheduleOrderMarks).not.toHaveBeenCalled()
    wrapper.unmount()
    read.mockRestore()
  })

  it('keeps the current summary as the default and opens prior reconciliation from import history', async () => {
    const weeklyBatch = {
      id: 'CIB-WEEKLY-1', factory_id: 'huaxing', import_type: 'WEEKLY_SCHEDULE',
      original_filename: '每周排期-第32周.xlsx', source_sha256: 'sha', import_profile: '', content_type: 'application/xlsx',
      source_size_bytes: 1024, status: 'REQUIRES_REVIEW', imported_by: 'keeper', imported_by_name: '仓管员',
      created_at: '2026-08-11T09:30:00+08:00', duplicate: false,
      parse_summary: { row_count: 1, matched_count: 0, issue_count: 1, rows: [{
        source_sheet: '排期', source_row: 2, reference: 'SC-MISSING', customer_name: 'Dickie',
        item_no: 'ITEM-MISSING', product_name: '消防车', quantity: 120, match_status: 'MISSING_ORDER',
        suggestion: '请补建正式纸箱订单',
      }] },
    }
    cartonApiMock.listCustomers.mockResolvedValue([{ customer_code: 'DICKIE', customer_name: 'Dickie', status: 'ACTIVE' }])
    cartonApiMock.listOrders.mockResolvedValue([])
    cartonApiMock.listMovements.mockResolvedValue([])
    cartonApiMock.listInventoryBalances.mockResolvedValue([])
    cartonApiMock.listClosings.mockResolvedValue([])
    cartonApiMock.listExceptions.mockResolvedValue([])
    cartonApiMock.listImports.mockImplementation(async (_factory: string, type: string) => type === 'WEEKLY_SCHEDULE' ? [weeklyBatch] : [])

    const wrapper = mountView('weekly-check')
    await flushPromises()
    expect(wrapper.find('a[download="纸箱每周排期核对导入模板.xlsx"]').exists()).toBe(false)
    expect(findButton(wrapper, '补导排期').attributes('aria-haspopup')).toBe('dialog')
    expect(wrapper.find('[data-testid="warehouse-schedule-import"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="carton-schedule-summary"]').exists()).toBe(true)
    expect(wrapper.text()).not.toContain('每周排期-第32周.xlsx')
    await findButton(wrapper, '核对历史').trigger('click'); await flushPromises()
    expect(wrapper.text()).toContain('每周排期-第32周.xlsx')
    expect(wrapper.find('[aria-label="核对历史批次"]').exists()).toBe(true)
  })

  it('opens the original purchase for quantity alerts and the effective schedule for missing orders', async () => {
    const increasedOrder = {
      ...orderFixture('CT-BUSINESS-ADD', businessDateOffset(5), 'CONFIRMED'),
      contract_no: 'SC-BUSINESS-ADD',
      item_no: 'ITEM-ADD',
      product_name: '追加产品',
      product_order_quantity: '100',
    }
    const returnedOrder = {
      ...orderFixture('CT-BUSINESS-RETURN', businessDateOffset(-2), 'COMPLETED'),
      contract_no: 'SC-BUSINESS-RETURN',
      item_no: 'ITEM-RETURN',
      product_name: '退单产品',
      product_order_quantity: '100',
    }
    const weeklyBatch = {
      id: 'CIB-BUSINESS-1', factory_id: 'huaxing', import_type: 'WEEKLY_SCHEDULE',
      original_filename: '业务接单员-第35周排期.xlsx', source_sha256: 'business-sha', import_profile: '', content_type: 'application/xlsx',
      source_size_bytes: 2048, status: 'REQUIRES_REVIEW', imported_by: 'sales-clerk', imported_by_name: '业务接单员-小陈',
      created_at: '2026-08-29T09:30:00+08:00', duplicate: false,
      parse_summary: { row_count: 3, matched_count: 0, issue_count: 3, rows: [
        { source_sheet: '排期', source_row: 2, reference: 'SC-BUSINESS-MISSING', customer_code: 'DICKIE', customer_name: 'Dickie', item_no: 'ITEM-MISSING', product_name: '漏单产品', quantity: 120, match_status: 'MISSING_ORDER', suggestion: '未找到正式纸箱订单，仅生成异常待办' },
        { source_sheet: '排期', source_row: 3, reference: 'SC-BUSINESS-ADD', contract_no: 'SC-BUSINESS-ADD', customer_code: 'DICKIE', customer_name: 'Dickie', item_no: 'ITEM-ADD', product_name: '追加产品', quantity: 160, match_status: 'QUANTITY_MISMATCH', order_id: increasedOrder.id, order_no: increasedOrder.order_no, order_status: 'CONFIRMED', suggestion: '排期数量 160 与订单数量 100 不一致，请人工确认' },
        { source_sheet: '排期', source_row: 4, reference: 'SC-BUSINESS-RETURN', contract_no: 'SC-BUSINESS-RETURN', customer_code: 'DICKIE', customer_name: 'Dickie', item_no: 'ITEM-RETURN', product_name: '退单产品', quantity: 0, match_status: 'QUANTITY_MISMATCH', order_id: returnedOrder.id, order_no: returnedOrder.order_no, order_status: 'COMPLETED', suggestion: '客户排期已取消，请核对退单' },
      ] },
    }
    const exception = (id: string, category: string, contractNo: string, itemNo: string, createdAt: string) => ({
      id: `ID-${id}`, factory_id: 'huaxing', exception_no: id, source_type: 'WEEKLY_SCHEDULE', source_id: weeklyBatch.id,
      category, severity: category === 'MISSING_ORDER' ? 'HIGH' : 'MEDIUM', customer_code: 'DICKIE', customer_name: 'Dickie',
      contract_no: contractNo, item_no: itemNo, title: category === 'MISSING_ORDER' ? '周排期未找到正式纸箱订单' : '排期数量与纸箱订单数量不一致',
      description: '请人工复核业务排期', owner_department: '纸箱下单', status: 'OPEN', resolution_note: '', revision: 1,
      created_at: createdAt, updated_at: createdAt,
    })

    cartonApiMock.listCustomers.mockResolvedValue([{
      id: 'CUS-DICKIE', factory_id: 'huaxing', customer_code: 'DICKIE', customer_name: 'Dickie', country_region: '',
      contact_name: '', contact_phone: '', note: '', status: 'ACTIVE', revision: 1, created_by: 'admin', created_by_name: '管理员',
      updated_by: 'admin', updated_by_name: '管理员', created_at: '2026-08-01T08:00:00+08:00', updated_at: '2026-08-01T08:00:00+08:00',
    }])
    cartonApiMock.listOrders.mockResolvedValue([increasedOrder, returnedOrder])
    cartonApiMock.listMovements.mockResolvedValue([])
    cartonApiMock.listInventoryBalances.mockResolvedValue([])
    cartonApiMock.listClosings.mockResolvedValue([])
    cartonApiMock.listExceptions.mockResolvedValue([
      exception('EX-MISSING', 'MISSING_ORDER', 'SC-BUSINESS-MISSING', 'ITEM-MISSING', '2026-08-29T09:31:00+08:00'),
      exception('EX-INCREASE', 'QUANTITY_MISMATCH', 'SC-BUSINESS-ADD', 'ITEM-ADD', '2026-08-29T09:32:00+08:00'),
      exception('EX-DECREASE', 'QUANTITY_MISMATCH', 'SC-BUSINESS-RETURN', 'ITEM-RETURN', '2026-08-29T09:33:00+08:00'),
    ])
    cartonApiMock.listImports.mockImplementation(async (_factory: string, type: string) => type === 'WEEKLY_SCHEDULE' ? [weeklyBatch] : [])

    const wrapper = mountView('business-alerts')
    await flushPromises()
    const panel = wrapper.get('[data-testid="business-order-collaboration-panel"]')
    expect(panel.text()).not.toContain('业务下单协同面板')
    expect(panel.text()).toContain('业务接单员-小陈')
    expect(panel.text()).toContain('业务接单员-第35周排期.xlsx')
    expect(panel.text()).toContain('交期待确认')
    expect(panel.text()).not.toContain('疑似漏单')
    expect(panel.text()).toContain('订单增加')
    expect(panel.text()).toContain('订单减少 / 退单')
    expect(panel.text()).toContain('订单 100 → 排期 160 （+60）')

    cartonApiMock.selectedOrders.mockResolvedValueOnce([increasedOrder])
    await panel.get('button[aria-label="查看原采购单 EX-INCREASE"]').trigger('click')
    await flushPromises()
    expect(cartonApiMock.selectedOrders).toHaveBeenCalledWith('huaxing', [increasedOrder.order_no])
    expect(wrapper.find('input[aria-label="追加订单数量"]').exists()).toBe(false)
    expect(wrapper.find('button[aria-label="按提醒新建 EX-MISSING"]').exists()).toBe(false)
    expect(panel.find('button[aria-label="查看当前排期 EX-MISSING"]').exists()).toBe(true)
    expect(panel.find('button[aria-label="查看原采购单 EX-DECREASE"]').exists()).toBe(true)
    expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
  })

  it('loads the same schedule comparison when a linked order is opened from the summary', async () => {
    const order = { ...orderFixture('DETAIL-A', businessDateOffset(3)), item_no: 'ITEM-SCHEDULE', customer_po: 'PO-SC-DETAIL-A' }
    mockReceiptWorkspace([order])
    mockWeeklySchedule([pendingScheduleFixture(order.contract_no, 4, { order_id: order.id, match_status: 'MATCHED' })])
    cartonApiMock.selectedOrders.mockResolvedValue([order])
    unifiedApiMock.scheduleDifferences.mockResolvedValue({ [order.id]: '与排期有差异' })
    const { view, read } = mountCurrentScheduleSource(pendingScheduleFixture('SC-DETAIL-A'))
    try {
      await flushPromises()
      await findButton(view, '查看采购单 A').trigger('click')
      await flushPromises()
      expect(view.get('[aria-label="订单排期差异"]').text()).toContain('与排期有差异')
    } finally { read.mockRestore(); view.unmount() }
  })

  it('does not open a linked order after the current schedule scope changes', async () => {
    const orders = ['DETAIL-A', 'DETAIL-B'].map(number => ({ ...orderFixture(number, businessDateOffset(3)),
      item_no: 'ITEM-SCHEDULE', customer_po: `PO-SC-${number}` }))
    mockReceiptWorkspace(orders)
    mockWeeklySchedule(orders.map((order, i) => pendingScheduleFixture(order.contract_no, i + 4,
      { order_id: order.id, match_status: 'MATCHED' })))
    let resolveA!: (rows: typeof orders) => void
    cartonApiMock.selectedOrders.mockImplementation((_factory: string, numbers: string[]) => numbers[0] === 'DETAIL-A'
      ? new Promise(resolve => { resolveA = resolve }) : Promise.resolve([orders[1]]))
    const { view: wrapper, read } = mountCurrentScheduleSource(pendingScheduleFixture('SC-DETAIL-A'))
    try {
      await flushPromises()
      await findButton(wrapper, '查看采购单 A').trigger('click')
      await findButton(wrapper, '查看采购单 B').trigger('click')
      expect(cartonApiMock.selectedOrders).toHaveBeenCalledTimes(1)
      routeState.query.factory = 'huadeng'; await flushPromises()
      resolveA([orders[0]!]); await flushPromises()
      expect(wrapper.find('[data-testid="order-detail-overlay"]').exists()).toBe(false)
    } finally { read.mockRestore(); wrapper.unmount() }
  })
})
