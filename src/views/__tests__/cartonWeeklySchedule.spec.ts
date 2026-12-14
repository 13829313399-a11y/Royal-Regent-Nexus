import {
  setupCartonWorkspace, scheduleMarksApiMock, routerReplaceMock, routeState, authStoreMock, authStoreState,
  cartonApiMock, mountView, findButton, scheduleCustomerList, chooseScheduleCustomer, businessDateOffset,
  orderFixture, mockReceiptWorkspace, splitLedgerFixture, pendingScheduleFixture, mockWeeklySchedule,
  summaryRow, summaryPage, openWeeklyHistory, mountWeeklyBatch,
} from './cartonProcurementHarness'
import { flushPromises } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import CartonQuickAssetLibrary from '@/components/CartonQuickAssetLibrary.vue'
import * as quickAccess from '@/features/carton-procurement/quickAssets'
import CartonActionNotice from '@/components/CartonActionNotice.vue'
import CartonScheduleBatchDialog from '@/components/CartonScheduleBatchDialog.vue'
import { scheduleDemandSnapshot } from '@/features/carton-procurement/scheduleDemand'
import { cartonMasterApi, emptyMaster } from '@/api/cartonMaster'
import type { CartonImportBatchResponse, CartonImportPreviewRow } from '@/api/cartonProcurement'
import type { SplitRecord } from '@/api/cartonOrderSplits'
import { clearScheduleBatchDraft, writeScheduleBatchDraft } from '@/features/carton-procurement/scheduleBatch'
import { readScheduleSummary } from '@/features/carton-procurement/scheduleSummary'

describe('Weekly schedule history and single-batch operations', () => {
  setupCartonWorkspace()

  it('keeps separate source rows and blocks both creation and marking for duplicate SOs', async () => {
    mockReceiptWorkspace([])
    mockWeeklySchedule([
      pendingScheduleFixture('SC-SO-DUP', 4, { source_reference: 'SO-21', customer_po: 'ORIGINAL-PO',
        schedule_identity: 'KEY-SO-4', schedule_identity_duplicate: true,
        schedule_change: 'REVIEW_REQUIRED', match_status: 'REVIEW_REQUIRED' }),
      pendingScheduleFixture('SC-SO-DUP', 5, { source_reference: 'SO-21', customer_po: 'ORIGINAL-PO',
        schedule_identity: 'KEY-SO-5', schedule_identity_duplicate: true,
        schedule_change: 'REVIEW_REQUIRED', match_status: 'REVIEW_REQUIRED' }),
    ])
    const wrapper = await mountWeeklyBatch()
    const actions = wrapper.findAll('[data-schedule-action="SC-SO-DUP ITEM-SCHEDULE"]')
    expect(actions).toHaveLength(2)
    expect(actions.every(action => (action.element as HTMLButtonElement).disabled)).toBe(true)
    const table = wrapper.get('table.weekly-schedule-table')
    expect(table.text()).toContain('待人工确认')
    expect(table.text()).toContain('核实前暂停下单和标记')
    expect(table.text()).not.toContain('仍可标记')
    const rows = table.findAll('tbody tr')
    for (const [index, row] of rows.entries()) {
      expect(row.text()).toContain('第 ' + (index + 4) + ' 行')
      const mark = row.get<HTMLButtonElement>('button[aria-label^="标记已下单"]')
      expect(mark.element.disabled).toBe(true)
      await mark.trigger('click')
      await actions[index]!.trigger('click')
    }
    expect(wrapper.find('[data-testid="order-form-overlay"]').exists()).toBe(false)
    expect(cartonApiMock.setScheduleOrderMark).not.toHaveBeenCalled()
    expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it.each(['0004685', ''])('prefills actual source PO %s without substituting the contract or SO', async customer_po => {
    mockReceiptWorkspace([])
    mockWeeklySchedule([pendingScheduleFixture('RL-452547-8', 4, { source_reference: 'RL-452547-8', customer_po })])
    const wrapper = await mountWeeklyBatch()
    await wrapper.get('[data-schedule-action="RL-452547-8 ITEM-SCHEDULE"]').trigger('click'); await flushPromises()
    expect(wrapper.get<HTMLInputElement>('[aria-label="客户 PO"]').element.value).toBe(customer_po)
    expect(wrapper.get<HTMLInputElement>('[aria-label="合同号"]').element.value).toBe('RL-452547-8')
    wrapper.unmount()
  })

  it('uses current order deadlines in the schedule and only puts due/review work on the prominent board', async () => {
    const masterGet = vi.spyOn(cartonMasterApi, 'get').mockResolvedValue(emptyMaster())
    const makeRow = (contract: string, days: number, sourceRow: number, extra: Partial<CartonImportPreviewRow> = {}) =>
      pendingScheduleFixture(contract, sourceRow, { customer_due_date: businessDateOffset(days + 10), ...extra })
    const draft = { ...orderFixture('CT-DRAFT-DEADLINE', businessDateOffset(5), 'CONFIRMED'), contract_no: 'DRAFT-DEADLINE', item_no: 'ITEM-SCHEDULE', customer_po: 'PO-DRAFT-DEADLINE' }
    const placed = { ...orderFixture('CT-PLACED-DEADLINE', businessDateOffset(5), 'PENDING_SUPPLIER'), contract_no: 'PLACED-DEADLINE', item_no: 'ITEM-SCHEDULE', customer_po: 'PO-PLACED-DEADLINE' }
    mockReceiptWorkspace([draft, placed])
    mockWeeklySchedule([
      makeRow('WAIT-DEADLINE', 10, 4), makeRow('SOON-DEADLINE', 2, 5), makeRow('TODAY-DEADLINE', 0, 6),
      makeRow('LATE-DEADLINE', -1, 7), makeRow('ADD-DEADLINE', -1, 8, { order_type: '加单', match_status: 'REVIEW_REQUIRED' }),
      makeRow('DRAFT-DEADLINE', -1, 9), makeRow('PLACED-DEADLINE', -1, 10),
      makeRow('MARKED-DEADLINE', -1, 11, { manual_ordered: true }),
      makeRow('RAW-DEADLINE', -1, 12, { customer_due_date: '', source_customer_due_date: '9/1-10% 9/14-100%', date_review_required: true }),
      makeRow('SHIPPED-DEADLINE', -1, 13, { schedule_section: 'SHIPPED' }),
    ])
    const wrapper = await mountWeeklyBatch()
    const schedule = wrapper.get('table.weekly-schedule-table')
    await wrapper.get('[aria-label="全部排期"]').trigger('click')
    const row = (contract: string) => schedule.findAll('tbody tr').find(tr => tr.findAll('td')[2]?.text().includes(contract))!
    expect(row('WAIT-DEADLINE').text()).toContain('待下单')
    expect(row('WAIT-DEADLINE').text()).not.toContain('疑似漏单')
    const soon = row('SOON-DEADLINE').get('[data-label="核对结果"] span')
    expect(soon.text()).toMatch(/^剩 2 天 · 最迟 \d+ 月 \d+ 日$/)
    expect(soon.attributes('title')).toContain('即将到期 · 剩 2 天')
    expect(soon.attributes('title')).toContain('纸箱需到仓')
    expect(row('TODAY-DEADLINE').text()).toContain('今天下单 · 最迟')
    expect(row('LATE-DEADLINE').text()).toContain('超时 1 天 · 最迟')
    expect(row('ADD-DEADLINE').text()).toContain('超时 1 天 · 最迟')
    expect(row('ADD-DEADLINE').text()).toContain('加单')
    expect(row('DRAFT-DEADLINE').get('[data-label="核对结果"] span').attributes('title')).toContain('待确认下单')
    expect(row('PLACED-DEADLINE').text()).not.toContain('疑似漏单')
    expect(row('MARKED-DEADLINE').text()).not.toContain('疑似漏单')
    expect(row('RAW-DEADLINE').text()).toContain('交期待确认')
    const search = wrapper.get('[aria-label="顶部搜索"]')
    for (const query of ['即将到期', soon.text()]) {
      await search.setValue(query)
      expect(row('SOON-DEADLINE')).toBeDefined()
      expect(row('LATE-DEADLINE')).toBeUndefined()
    }
    await search.setValue('')
    expect(row('RAW-DEADLINE').text()).not.toContain('疑似漏单')
    routeState.query.tab = 'dashboard'; await flushPromises()
    const pending = wrapper.get('[aria-label="工作待办提醒"]')
    expect(wrapper.find('[data-testid="business-order-collaboration-panel"]').exists()).toBe(false)
    expect(pending.text()).not.toContain('WAIT-DEADLINE')
    routeState.query.tab = 'business-alerts'; await flushPromises()
    const board = wrapper.get('[data-testid="business-order-collaboration-panel"]')
    expect(board.text()).toContain('ADD-DEADLINE') // No import exception is required for a time reminder.
    expect(board.text()).toContain('DRAFT-DEADLINE')
    expect(board.text()).not.toContain('PLACED-DEADLINE')
    expect(board.text()).not.toContain('MARKED-DEADLINE')
    expect(board.text()).not.toContain('SHIPPED-DEADLINE')
    expect(board.text()).not.toContain('WAIT-DEADLINE')
    wrapper.unmount()
    masterGet.mockRestore()
  })

  it('recalculates across midnight without reimporting the document', async () => {
    vi.useFakeTimers({ toFake: ['Date', 'setInterval', 'clearInterval'] })
    vi.setSystemTime(new Date('2026-09-29T15:59:00Z')) // 23:59 in Asia/Shanghai.
    const masterGet = vi.spyOn(cartonMasterApi, 'get').mockResolvedValue(emptyMaster())
    mockReceiptWorkspace([])
    mockWeeklySchedule([pendingScheduleFixture('MIDNIGHT-DEADLINE', 4, { customer_due_date: '2026-10-09' })])
    const wrapper = await mountWeeklyBatch()
    try {
      await flushPromises()
      expect(wrapper.get('table.weekly-schedule-table').text()).toContain('今天下单 · 最迟')
      await vi.advanceTimersByTimeAsync(60_000); await flushPromises()
      expect(wrapper.get('table.weekly-schedule-table').text()).toContain('超时 1 天 · 最迟')
      expect(cartonApiMock.uploadWeeklySchedule).not.toHaveBeenCalled()
    } finally { wrapper.unmount(); masterGet.mockRestore(); vi.useRealTimers() }
  })

  it.each(['PENDING_WAREHOUSE', 'ACTIVE'] as const)('shows the split destination state and opens its records: %s', async (status) => {
    const order = orderFixture('CT-SPLIT-SCHEDULE', businessDateOffset(5), 'PENDING_SUPPLIER')
    const split: SplitRecord = { id: 'CS-SCHEDULE', factory_id: 'huaxing', order_id: order.id, order_no: order.order_no,
      item_no: order.item_no, customer_code: order.customer_code, status, revision: 1, reason: '客户拆单',
      created_at: '2026-09-28', created_by_name: '仓管', targets: [{ contract_no: 'SC-CHILD', customer_po: 'PO-SC-CHILD', product_quantity: '40',
        lines: [{ order_line_id: order.lines[0]!.id, target_line_id: 'CSL-CHILD', packaging_type: '外箱', paper_quality: 'A33',
          specification: '12*11*5', unit: '个', pending_quantity: '40', pending_remaining: '0', received_quantity: '40', stock: [] }] }] }
    mockReceiptWorkspace([{ ...order, split_records: [split] }])
    mockWeeklySchedule([pendingScheduleFixture('SC-CHILD', 4, { item_no: order.item_no, quantity: 40 })])
    const wrapper = await mountWeeklyBatch({ CartonOrderSplitDialog: true })
    if (status === 'ACTIVE') await wrapper.get('[aria-label="已下单 / 历史"]').trigger('click')
    expect(wrapper.get('table').text()).toContain(status === 'ACTIVE' ? '拆单已齐' : '拆单待仓库确认')
    const action = wrapper.get('[data-schedule-action="SC-CHILD ITEM-CT-SPLIT-SCHEDULE"]')
    expect(action.text()).toBe('查看拆单')
    await action.trigger('click')
    expect(wrapper.find('carton-order-split-dialog-stub').exists()).toBe(true)
    expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('shows unified ITEM provenance, review rows and procurement status separately', async () => {
    mockReceiptWorkspace([])
    cartonApiMock.listImports.mockResolvedValue([{
      id: 'ITEM-BATCH', import_type: 'WEEKLY_SCHEDULE', status: 'REQUIRES_REVIEW',
      original_filename: '统一业务.xlsx', created_at: '2026-09-21',
      parse_summary: {
        engine: 'unified-item-header-mapping', row_count: 2, review_count: 1,
        field_mappings: [{ sheet: '水枪ITEM表', header_row: 3, fields: { contract_no: 'Contract No.', quantity: '數量' } }],
        rows: [
          { template: 'unified-item', source_sheet: '水枪ITEM表', source_row: 4, order_type: '正单',
            contract_no: '53148', item_no: '57520-3', customer_po: '00123', po_numbers: '00123',
            customer_name: 'BUZZ BEE', source_customer_name: 'COOP', quantity: 12624,
            customer_due_date: '2026-10-25', match_status: 'DATE_MISMATCH', procurement_state: 'ORDERED',
            source_inspection_window: '9/1-10% 9/14-100%', inspection_window: '', date_review_required: true,
            order_no: 'CT-TEST', suggestion: '请确认交期' },
          { template: 'unified-item', source_sheet: '水枪ITEM表', source_row: 5, order_type: '样板单',
            item_no: '57520-3', quantity: null, match_status: 'REVIEW_REQUIRED', suggestion: '样板单待确认' },
        ],
      },
    }])
    const wrapper = await mountWeeklyBatch()
    await flushPromises()
    expect(wrapper.text()).toContain('统一业务模板 · ITEM 表')
    expect(wrapper.text()).toContain('正单 1 行')
    expect(wrapper.text()).toContain('待人工确认 2 行')
    expect(wrapper.text()).toContain('交期差异')
    expect(wrapper.text()).toContain('已下单')
    expect(wrapper.text()).toContain('走货 2026-10-25')
    expect(wrapper.text()).toContain('9/1-10% 9/14-100%')
    expect(wrapper.text()).not.toContain('日期原文待确认')
    expect(wrapper.text()).toContain('水枪ITEM表 · 第 4 行')
    expect(wrapper.text()).toContain('COOP')
    expect(wrapper.text()).toContain('00123')
    expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it.each(['WEEKLY_SCHEDULE', 'INSPECTION_SCHEDULE'])('supersedes an in-flight refresh after %s undo without reviving results or exceptions', async (kind) => {
    mockReceiptWorkspace([])
    const batch = { id: 'B-STALE', factory_id: 'huaxing', import_type: kind, status: 'REQUIRES_REVIEW', original_filename: '旧响应排期.xlsx',
      schedule_withdraw: kind === 'WEEKLY_SCHEDULE' ? { source_kind: 'UPLOADED', row_count: 1, effective_rows: 1, represented_sources: 1,
        later_generated: false, blockers: [], automatic_exceptions: 1 } : null,
      created_at: '2026-09-17T10:00:00', imported_by_name: '业务员', parse_summary: { row_count: 1, rows: [{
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
      await findButton(wrapper, '预演退回').trigger('click'); await flushPromises()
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
    await findButton(wrapper, '异常处理').trigger('click'); await flushPromises()
    expect(wrapper.text()).not.toContain('旧排期待办')
    expect(wrapper.find('[aria-label="选择异常 EX-STALE"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it.each(['WEEKLY_SCHEDULE', 'INSPECTION_SCHEDULE'])('confirms whole %s undo once and shows the retained inactive batch', async (kind) => {
    mockReceiptWorkspace([])
    const batch = { id: 'B-UNDO', factory_id: 'huaxing', import_type: kind, status: 'REQUIRES_REVIEW', original_filename: '待撤销排期.xlsx',
      schedule_withdraw: kind === 'WEEKLY_SCHEDULE' ? { source_kind: 'UPLOADED', row_count: 2, effective_rows: 1, represented_sources: 2,
        later_generated: false, blockers: [], automatic_exceptions: 1 } : null,
      created_at: '2026-09-17T10:00:00', imported_by_name: '业务员', parse_summary: { row_count: 2, rows: [] } }
    cartonApiMock.listImports.mockImplementation(async (_factory: string, type: string) => type === kind ? [batch] : [])
    const wrapper = mountView('weekly-check'); await flushPromises()
    if (kind === 'INSPECTION_SCHEDULE') {
      await findButton(wrapper, '下周查货提醒').trigger('click'); await flushPromises()
    }
    await findButton(wrapper, '核对历史').trigger('click'); await flushPromises()
    if (kind === 'WEEKLY_SCHEDULE') {
      cartonApiMock.previewScheduleWithdrawal.mockResolvedValue({ ...batch.schedule_withdraw, filename: batch.original_filename,
        unique_count: 1, resurfaced_count: 0, replacement_count: 0, net_difference: -1, preview_fingerprint: 'checked' })
      await findButton(wrapper, '预演退回').trigger('click'); await flushPromises()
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

  it('opens the schedule history page with type, status filters and restores a batch result', async () => {
    mockReceiptWorkspace([])
    const weeklyBatch = mockWeeklySchedule([pendingScheduleFixture('SC-HISTORY-W')])
    const weeklySummary = { ...weeklyBatch, detail_loaded: false, original_filename: '周排期.xlsx', created_at: '2026-09-17T10:00:00', imported_by_name: '业务员甲',
      parse_summary: { row_count: 3, review_count: 4, schedule_customer: { customer_code: 'DICKIE', customer_name: 'Dickie' }, schedule_coverage: { as_of_date: '2026-09-15' } } }
    const inspectionBatch = { ...weeklyBatch, id: 'B-HIST-INSPECTION', import_type: 'INSPECTION_SCHEDULE', original_filename: '查货.xlsx',
      created_at: '2026-09-10T09:00:00', status: 'REJECTED', parse_summary: { row_count: 2, issue_count: 1, advance_days: 3 } }
    cartonApiMock.listImports.mockImplementation(async (_factory: string, type: string) => type === 'WEEKLY_SCHEDULE' ? [weeklySummary] : [inspectionBatch])
    cartonApiMock.importDetail.mockResolvedValue(weeklyBatch)
    const w = mountView('weekly-check'); await flushPromises()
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
      expect(w.find('[aria-label="核对历史批次"]').exists()).toBe(false)
      expect(w.get('[aria-label="业务排期明细"]').text()).toContain('SC-HISTORY-W')
      expect(cartonApiMock.importDetail).toHaveBeenCalledWith('huaxing', weeklyBatch.id)
    } finally { w.unmount() }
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

  it('shows and filters new additions only in the latest effective customer batch until issue or a current manual mark', async () => {
    const rows = [
      'UNPLACED', 'DRAFT', 'CONFIRMED', 'ISSUED', 'DONE', 'MARKED', 'MARK-REVIEW', 'SPLIT-ACTIVE', 'SPLIT-PENDING',
    ].map((name, i) => pendingScheduleFixture(`SC-NEW-${name}`, i + 4, { schedule_change: 'NEW', manual_ordered: name.startsWith('MARK') }))
    const findRow = (name: string) => rows.find(row => row.contract_no === `SC-NEW-${name}`)!
    const orderFor = (name: string, status: string) => ({ ...orderFixture(name, businessDateOffset(10), status),
      contract_no: findRow(name).contract_no!, item_no: findRow(name).item_no!, customer_po: findRow(name).customer_po! })
    const splitFor = (name: string, state: SplitRecord['status']) => {
      const order = splitLedgerFixture(state)
      const row = findRow(name)
      order.id = `ID-${name}`
      order.order_no = name
      order.item_no = row.item_no!
      const plan = order.split_records[0]!
      Object.assign(plan, { id: `PLAN-${name}`, order_id: order.id, order_no: order.order_no, item_no: row.item_no })
      Object.assign(plan.targets[0]!, { contract_no: row.contract_no, customer_po: row.customer_po })
      return order
    }
    const pending = orderFor('CONFIRMED', 'CONFIRMED')
    mockReceiptWorkspace([orderFor('DRAFT', 'DRAFT'), pending, orderFor('ISSUED', 'PENDING_SUPPLIER'), orderFor('DONE', 'COMPLETED'),
      splitFor('SPLIT-ACTIVE', 'ACTIVE'), splitFor('SPLIT-PENDING', 'PENDING_WAREHOUSE')])
    const batch = mockWeeklySchedule(rows)
    const old = { ...batch, id: 'OLDER-NEW', original_filename: '旧排期.xlsx', parse_summary: {
      ...batch.parse_summary, rows: [pendingScheduleFixture('SC-HISTORICAL-NEW', 4, { schedule_change: 'NEW' })], row_count: 1,
    } }
    const rejected = { ...batch, id: 'REJECTED-NEW', status: 'REJECTED', original_filename: '撤销的排期.xlsx' }
    cartonApiMock.listImports.mockImplementation(async (_factory: string, kind: string) => kind === 'WEEKLY_SCHEDULE'
      ? [rejected, batch, { ...old, detail_loaded: false }] : [])
    let resolveOld!: (batch: CartonImportBatchResponse) => void
    const previous = new Promise<CartonImportBatchResponse>(resolve => { resolveOld = resolve })
    cartonApiMock.importDetail.mockImplementation(async (_factory, id) => id === batch.id ? batch : previous)
    cartonApiMock.listScheduleOrderMarks.mockResolvedValue(Object.fromEntries(['MARKED', 'MARK-REVIEW'].map(name => {
      const row = findRow(name)
      return [row.schedule_identity, { marked: true, actor: '', updated_at: '', demand_snapshot: scheduleDemandSnapshot(
        name === 'MARK-REVIEW' ? { ...row, quantity: Number(row.quantity) - 1 } : row,
      ) }]
    })))
    const w = mountView('weekly-check'); await flushPromises()
    await openWeeklyHistory(w, batch.original_filename)
    const table = () => w.get('[aria-label="业务排期明细"]')
    const badge = (name: string) => table().get(`tr:has(input[aria-label="选择排期 ${name} ITEM-SCHEDULE"]) [data-label="排期区 变化"]`)
    try {
      await w.get('[aria-label="全部排期"]').trigger('click'); await flushPromises()
      for (const name of ['UNPLACED', 'DRAFT', 'CONFIRMED', 'MARK-REVIEW', 'SPLIT-PENDING']) expect(badge(`SC-NEW-${name}`).text(), name).toContain('新加单')
      for (const name of ['ISSUED', 'DONE', 'MARKED', 'SPLIT-ACTIVE']) expect(badge(`SC-NEW-${name}`).text(), name).not.toContain('新加单')
      await w.get('[aria-label="排期变化筛选"]').setValue('NEW')
      expect(table().findAll('tbody input[aria-label^="选择排期"]')).toHaveLength(5)

      pending.status = 'PENDING_SUPPLIER'
      await findButton(w, '刷新').trigger('click'); await flushPromises()
      expect(table().text()).not.toContain('SC-NEW-CONFIRMED')
      expect(table().findAll('tbody input[aria-label^="选择排期"]')).toHaveLength(4)
      await w.get('[aria-label="排期变化筛选"]').setValue('ALL')
      expect(badge('SC-NEW-CONFIRMED').text()).not.toContain('新加单')

      await openWeeklyHistory(w, '旧排期.xlsx')
      resolveOld(old); await flushPromises()
      await w.get('[aria-label="全部排期"]').trigger('click')
      expect(badge('SC-HISTORICAL-NEW').text()).not.toContain('新加单')
      await w.get('[aria-label="排期变化筛选"]').setValue('NEW')
      expect(table().text()).not.toContain('SC-HISTORICAL-NEW')
      expect(batch.parse_summary.rows?.[0]?.schedule_change).toBe('NEW')
      expect(old.parse_summary.rows[0]?.schedule_change).toBe('NEW')
    } finally { w.unmount() }
  })

  it('focuses a 900-row schedule on current work while retaining shipped, future and old cancellation evidence', async () => {
    const masterGet = vi.spyOn(cartonMasterApi, 'get').mockResolvedValue(emptyMaster())
    const created = { ...orderFixture('CT-FAR-CREATED', businessDateOffset(60)), contract_no: 'FAR-CREATED', item_no: 'ITEM-SCHEDULE', customer_po: 'PO-FAR-CREATED' }
    const completed = { ...orderFixture('CT-DATE-MISMATCH-DONE', businessDateOffset(5), 'COMPLETED'),
      contract_no: 'DATE-MISMATCH-DONE', item_no: 'ITEM-SCHEDULE', customer_po: 'PO-DATE-MISMATCH-DONE', product_order_quantity: '240' }
    mockReceiptWorkspace([created, completed])
    const rows = [
      pendingScheduleFixture('LATE-NOW', 4, { customer_due_date: businessDateOffset(9) }),
      pendingScheduleFixture('FAR-CREATED', 5, { order_id: created.id, customer_due_date: businessDateOffset(70) }),
      pendingScheduleFixture('UNKNOWN-DATE', 6, { customer_due_date: '', source_customer_due_date: '年底分批', date_review_required: true }),
      pendingScheduleFixture('PLACED-CHANGED', 7, { manual_ordered: true, customer_due_date: businessDateOffset(70), match_status: 'QUANTITY_MISMATCH' }),
      pendingScheduleFixture('LIVE-CANCELLATION', 8, { manual_ordered: true, schedule_section: 'CANCELLED', schedule_change: 'CANCELLED_AFTER_ORDER', match_status: 'REVIEW_REQUIRED' }),
      pendingScheduleFixture('OLD-CANCELLATION', 9, { order_type: '取消单', schedule_section: 'CANCELLED', schedule_change: 'NOT_TRACKED', match_status: 'REVIEW_REQUIRED', procurement_state: undefined }),
      pendingScheduleFixture('DATE-MISMATCH-DONE', 10, { order_id: completed.id, match_status: 'DATE_MISMATCH', procurement_state: 'COMPLETED' }),
      ...Array.from({ length: 621 }, (_, index) => pendingScheduleFixture(`SHIPPED-${index}`, index + 11,
        { schedule_section: 'SHIPPED', match_status: 'REVIEW_REQUIRED', procurement_state: undefined })),
      ...Array.from({ length: 272 }, (_, index) => pendingScheduleFixture(`FUTURE-${index}`, index + 632,
        { customer_due_date: businessDateOffset(40 + index) })),
    ]
    mockWeeklySchedule(rows)
    const wrapper = await mountWeeklyBatch()
    await wrapper.get('[aria-label="当前需处理"]').trigger('click')
    try {
      await flushPromises()
      const attentionView = wrapper.get('[aria-label="当前需处理"]')
      expect(attentionView.attributes('aria-pressed')).toBe('true')
      expect(attentionView.text()).toContain('4')
      const table = wrapper.get('.weekly-schedule-table')
      expect(table.findAll('tbody tr')).toHaveLength(4)
      expect(table.text()).toContain('FAR-CREATED')
      expect(table.text()).toContain('UNKNOWN-DATE')
      expect(table.text()).not.toContain('PLACED-CHANGED')
      expect(table.findAll('tbody tr')[0]!.text()).toContain('LIVE-CANCELLATION')
      expect(table.text()).not.toContain('SHIPPED-0')
      expect(table.text()).not.toContain('FUTURE-0')
      expect(table.text()).not.toContain('OLD-CANCELLATION')
      expect(table.text()).not.toContain('DATE-MISMATCH-DONE')
      expect(wrapper.get('[aria-label="全部排期"]').text()).toContain('900')
      const pager = wrapper.get('[aria-label="排期分页"]').element
      expect(Boolean(table.element.compareDocumentPosition(pager) & Node.DOCUMENT_POSITION_FOLLOWING)).toBe(true)
      await wrapper.get('[aria-label="后续待安排"]').trigger('click')
      expect(wrapper.get('[aria-label="排期分页"]').text()).toContain('共 272 条')
      await wrapper.get('[aria-label="排期下一页"]').trigger('click')
      expect(wrapper.get('[aria-label="排期分页"]').text()).toContain('第 2 / 6 页')
      await wrapper.get('[aria-label="已下单 / 历史"]').trigger('click')
      expect(wrapper.get('[aria-label="排期分页"]').text()).toContain('第 1 /')
      expect(table.text()).toContain('SHIPPED-0')
      expect(table.get('tr:has([data-schedule-action="DATE-MISMATCH-DONE ITEM-SCHEDULE"])').text()).toContain('已完单')
      await wrapper.get('[aria-label="全部排期"]').trigger('click')
      expect(wrapper.get('[aria-label="排期分页"]').text()).toContain('共 900 条')
      await wrapper.get('[aria-label="顶部搜索"]').setValue('FUTURE-271')
      expect(table.text()).toContain('FUTURE-271')
      expect(table.findAll('tbody tr')).toHaveLength(1)
      expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
      expect(cartonApiMock.setScheduleOrderMark).not.toHaveBeenCalled()
    } finally { wrapper.unmount(); masterGet.mockRestore() }
  })

  it('replaces an unfinished local draft with the clicked schedule row and says so', async () => {
    authStoreState.currentUser = { id: 'DRAFT-REPLACE', identity: { employment_epoch: 1 } }
    mockReceiptWorkspace([])
    const source = pendingScheduleFixture('SC-DRAFT-REPLACE', 4)
    mockWeeklySchedule([source])
    const wrapper = await mountWeeklyBatch()
    await wrapper.get('[data-schedule-action="SC-DRAFT-REPLACE ITEM-SCHEDULE"]').trigger('click'); await flushPromises()
    await wrapper.get('[aria-label="订单备注"]').setValue('OLD-DRAFT-NOTE')
    await wrapper.get('[aria-label="关闭新建订单"]').trigger('click'); await flushPromises()
    expect(Object.keys(window.localStorage).filter(key => key.includes('carton-order-draft'))).toHaveLength(1)
    await wrapper.get('[data-schedule-action="SC-DRAFT-REPLACE ITEM-SCHEDULE"]').trigger('click'); await flushPromises()
    expect(wrapper.get<HTMLInputElement>('[aria-label="合同号"]').element.value).toBe(source.contract_no)
    expect(wrapper.get<HTMLTextAreaElement>('[aria-label="订单备注"]').element.value).not.toBe('OLD-DRAFT-NOTE')
    expect(wrapper.get('[data-testid="order-form-overlay"]').text()).toContain('已放弃本机旧草稿，并载入本次选择的资料')
    wrapper.unmount()
  })

  it('uses base customers instead of business buyer labels and saves a manual ordered mark', async () => {
    mockReceiptWorkspace([])
    cartonApiMock.listImports.mockImplementation(async (_factory: string, type: string) => type === 'WEEKLY_SCHEDULE' ? [{
      id: 'BATCH-TRACK', import_type: 'WEEKLY_SCHEDULE', status: 'REQUIRES_REVIEW',
      original_filename: '排期.xlsx', created_at: '2026-09-25', parse_summary: { schedule_customer: { customer_code: 'DICKIE', customer_name: 'Dickie' }, rows: [
        { template: 'unified-item', source_sheet: 'ITEM表', source_row: 4, order_type: '正单',
          source_customer_name: '客户甲', customer_name: 'Dickie', schedule_customer_code: 'DICKIE', schedule_customer_name: 'Dickie', contract_no: '53135', item_no: '100',
          schedule_section: 'PENDING', schedule_change: 'NEW', schedule_identity: 'KEY1',
          match_status: 'MISSING_ORDER', quantity: 10 },
        { template: 'unified-item', source_sheet: 'ITEM表', source_row: 5, order_type: '正单',
          source_customer_name: '客户乙', customer_name: 'Dickie', schedule_customer_code: 'DICKIE', schedule_customer_name: 'Dickie', contract_no: '53136', item_no: '200',
          schedule_section: 'CANCELLED', schedule_change: 'CANCELLED_AFTER_ORDER', schedule_identity: 'KEY2',
          match_status: 'REVIEW_REQUIRED', quantity: 20 },
      ] },
    }] : [])
    cartonApiMock.setScheduleOrderMark.mockResolvedValue({ identity: 'KEY1', marked: true,
      demand_snapshot: scheduleDemandSnapshot({ quantity: 10 }) })
    const wrapper = await mountWeeklyBatch()
    const customerGroup = await scheduleCustomerList(wrapper)
    expect(customerGroup.text()).not.toContain('客户甲')
    expect(customerGroup.text()).not.toContain('客户乙')
    await chooseScheduleCustomer(wrapper, 'Dickie')
    await wrapper.get('[aria-label="当前需处理"]').trigger('click')
    await wrapper.get('[aria-label="排期分区筛选"]').setValue('PENDING')
    expect(wrapper.find('table').text()).toContain('53135')
    expect(wrapper.find('table').text()).not.toContain('53136')
    await wrapper.find('[aria-label="标记已下单 53135 100"]').trigger('click'); await flushPromises()
    expect(cartonApiMock.setScheduleOrderMark).toHaveBeenCalledWith('huaxing', 'BATCH-TRACK', 'ITEM表', 4, true)
    expect(wrapper.find('[aria-label="取消已下单标记 53135 100"]').exists()).toBe(false)
    await wrapper.get('[aria-label="已下单 / 历史"]').trigger('click')
    expect(wrapper.find('[aria-label="取消已下单标记 53135 100"]').exists()).toBe(true)
    wrapper.unmount()
  })

  it('requires an active factory master customer and uploads its code while preserving source buyer evidence', async () => {
    mockReceiptWorkspace([])
    cartonApiMock.listCustomers.mockResolvedValue([
      { factory_id: 'huaxing', customer_code: 'DICKIE', customer_name: 'Dickie', status: 'ACTIVE' },
      { factory_id: 'huaxing', customer_code: 'OLD', customer_name: '停用客户', status: 'INACTIVE' },
      { factory_id: 'huadeng', customer_code: 'OTHER-FACTORY', customer_name: '外厂客户', status: 'ACTIVE' },
    ])
    const source = pendingScheduleFixture('SC-IMPORT-BOUND', 4, { source_customer_name: 'ABU ISSA' })
    const batch = mockWeeklySchedule([source])
    cartonApiMock.listImports.mockResolvedValue([])
    cartonApiMock.uploadWeeklySchedule.mockResolvedValue(batch)
    const wrapper = mountView('weekly-check'); await flushPromises()
    const importButton = wrapper.findAll('button').find(button => button.text() === '导入业务排期')!
    expect(importButton.attributes('disabled')).toBeDefined()
    const select = wrapper.get('[aria-label="业务排期导入客户"]')
    expect(select.findAll('option').map(option => option.text())).toEqual(['请选择基础客户', 'Dickie'])
    expect(select.text()).not.toContain('停用客户')
    expect(select.text()).not.toContain('外厂客户')
    const file = new File(['schedule-bytes'], '供应商业务排期.xlsx')
    const fileInput = wrapper.get<HTMLInputElement>('[aria-label="选择每周排期文件"]')
    Object.defineProperty(fileInput.element, 'files', { configurable: true, value: [file] })
    await fileInput.trigger('change'); await flushPromises()
    expect(cartonApiMock.uploadWeeklySchedule).not.toHaveBeenCalled()
    await select.setValue('DICKIE')
    expect(importButton.attributes('disabled')).toBeUndefined()
    expect(wrapper.find('[aria-label="客户交期覆盖开始"]').exists()).toBe(false)
    expect(wrapper.find('[aria-label="客户交期覆盖结束"]').exists()).toBe(false)
    await wrapper.get('[aria-label="业务排期日期"]').setValue('')
    expect(importButton.attributes('disabled')).toBeDefined()
    await wrapper.get('[aria-label="业务排期日期"]').setValue('2026-09-01')
    expect(importButton.attributes('disabled')).toBeUndefined()
    vi.mocked(readScheduleSummary).mockResolvedValue(summaryPage(summaryRow(source)))
    await fileInput.trigger('change'); await flushPromises()
    expect(cartonApiMock.uploadWeeklySchedule).toHaveBeenCalledWith('huaxing', file, 'DICKIE', { scope_mode: 'INCREMENTAL', as_of_date: '2026-09-01', coverage_start: '', coverage_end: '', full_scope_confirmed: false })
    expect(wrapper.get('[data-testid="carton-schedule-summary"]').text()).toContain('SC-IMPORT-BOUND')
    cartonApiMock.listImports.mockImplementation(async (_factory, type) => type === 'WEEKLY_SCHEDULE' ? [batch] : [])
    await openWeeklyHistory(wrapper)
    expect(wrapper.get('table').text()).toContain('业务客名：ABU ISSA')
    expect((await scheduleCustomerList(wrapper)).text()).not.toContain('ABU ISSA')
    await wrapper.get('[data-schedule-action="SC-IMPORT-BOUND ITEM-SCHEDULE"]').trigger('click')
    expect(wrapper.get('[aria-label="订单客户"]').element).toHaveProperty('value', 'Dickie')
    expect(wrapper.get('[aria-label="合同号"]').element).toHaveProperty('value', 'SC-IMPORT-BOUND')
    expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('schedule import keeps only the incremental declaration without a hidden full mode', async () => {
    mockReceiptWorkspace([]); mockWeeklySchedule([pendingScheduleFixture('SC-SCOPE')])
    cartonApiMock.listCustomers.mockResolvedValue(['DICKIE', 'BUZZ'].map(code => ({ factory_id: 'huaxing', customer_code: code, customer_name: code, status: 'ACTIVE' })))
    const w = await mountWeeklyBatch()
    try {
      const disclosure = w.get<HTMLDetailsElement>('details[data-testid="warehouse-schedule-import"]')
      expect(disclosure.element.open).toBe(false)
      expect(disclosure.find('[aria-label="统一业务模板核对摘要"]').exists()).toBe(true)
      expect(w.find('[aria-label="只看需要处理的核对结果"]').exists()).toBe(false)
      disclosure.element.open = true; await disclosure.trigger('toggle')
      await w.get('[aria-label="业务排期导入客户"]').setValue('DICKIE')
      expect(w.find('[aria-label="排期导入方式"]').exists()).toBe(false)
      expect(w.get('[data-testid="carton-schedule-import-mode"]').text()).toBe('增量 · 只更新出现的记录')
      expect(w.find('[aria-label="客户交期覆盖开始"]').exists()).toBe(false)
      expect(w.find('[aria-label="客户交期覆盖结束"]').exists()).toBe(false)
      expect(w.find('[aria-label="确认全量排期完整性"]').exists()).toBe(false)
      await w.get('[aria-label="业务排期日期"]').setValue('2026-09-01')
      expect(findButton(w, '导入业务排期').attributes('disabled')).toBeUndefined()
      await w.get('[aria-label="业务排期导入客户"]').setValue('BUZZ')
      expect(w.get<HTMLInputElement>('[aria-label="业务排期日期"]').element.value).toBe('2026-09-01')
      disclosure.element.open = false; await disclosure.trigger('toggle')
      disclosure.element.open = true; await disclosure.trigger('toggle')
      expect(w.get<HTMLSelectElement>('[aria-label="业务排期导入客户"]').element.value).toBe('BUZZ')
      expect(w.get<HTMLInputElement>('[aria-label="业务排期日期"]').element.value).toBe('2026-09-01')
      expect(findButton(w, '导入业务排期').attributes('disabled')).toBeUndefined()
      expect(cartonApiMock.uploadWeeklySchedule).not.toHaveBeenCalled()
    } finally { w.unmount() }
  })

  it('keeps the schedule coverage views hidden while the schedule detail stays available', async () => {
    mockReceiptWorkspace([]); mockWeeklySchedule([pendingScheduleFixture('SC-COVERAGE-VIEW')])
    const w = await mountWeeklyBatch()
    try {
      expect(w.find('[aria-label="排期核对工作区"]').exists()).toBe(false)
      expect(w.findAll('button').some(button => ['缺行待核实', '客户排期覆盖总览'].includes(button.text().trim()))).toBe(false)
      expect(w.get('[aria-label="业务排期明细"]').text()).toContain('SC-COVERAGE-VIEW')
    } finally { w.unmount() }
  })

  it.each([false, true])('schedule coverage only narrows prior source eligibility (can_operate_source=%s)', async canOperate => {
    mockReceiptWorkspace([])
    mockWeeklySchedule([pendingScheduleFixture('SC-COVERAGE-GUARD', 4, { can_operate_source: canOperate, order_type: canOperate ? '备料单' : '正单', missing_review: { id: 'CASE1', status: 'PENDING', can_operate_source: canOperate, reason: '完整排期缺行待核实' } })])
    const w = await mountWeeklyBatch()
    try {
      expect(w.get('[data-schedule-action="SC-COVERAGE-GUARD ITEM-SCHEDULE"]').attributes('disabled')).toBeDefined()
      if (!canOperate) expect(w.get('[aria-label="标记已下单 SC-COVERAGE-GUARD ITEM-SCHEDULE"]').attributes('disabled')).toBeDefined()
      expect(w.text()).toContain('完整排期缺行待核实')
      expect(cartonApiMock.createOrder).not.toHaveBeenCalled(); expect(cartonApiMock.setScheduleOrderMarks).not.toHaveBeenCalled()
    } finally { w.unmount() }
  })

  it('schedule coverage blocks new marks but preserves explicit removal of an existing manual mark', async () => {
    mockReceiptWorkspace([])
    const row = pendingScheduleFixture('SC-COVERAGE-UNMARK', 4, { can_operate_source: false, manual_ordered: true })
    const batch = mockWeeklySchedule([row])
    cartonApiMock.setScheduleOrderMark.mockResolvedValue({ identity: row.schedule_identity, marked: false })
    const w = await mountWeeklyBatch()
    try {
      await w.get('[aria-label="已下单 / 历史"]').trigger('click'); await flushPromises()
      const button = w.get('[aria-label="取消已下单标记 SC-COVERAGE-UNMARK ITEM-SCHEDULE"]')
      expect(button.attributes('disabled')).toBeUndefined()
      await button.trigger('click'); await flushPromises()
      expect(cartonApiMock.setScheduleOrderMark).toHaveBeenCalledWith('huaxing', batch.id, 'ITEM表', 4, false)
      expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    } finally { w.unmount() }
  })

  it('opens the latest batch for each master customer and keeps legacy imports unbound', async () => {
    mockReceiptWorkspace([])
    const newBatch = mockWeeklySchedule([pendingScheduleFixture('SC-CUSTOMER-LATEST')])
    const oldBatch = { ...newBatch, id: 'BATCH-CUSTOMER-OLD', original_filename: '旧文件.xlsx',
      created_at: '2026-09-01T10:00:00', parse_summary: { ...newBatch.parse_summary,
        rows: [pendingScheduleFixture('SC-CUSTOMER-OLD')] } }
    const buzzBatch = { ...newBatch, id: 'BATCH-BUZZ', original_filename: 'BUZZ.xlsx',
      parse_summary: { ...newBatch.parse_summary, schedule_customer: { customer_code: 'BUZZ', customer_name: 'BUZZ' },
        rows: [pendingScheduleFixture('SC-BUZZ', 4, { customer_code: 'BUZZ', customer_name: 'BUZZ',
          schedule_customer_code: 'BUZZ', schedule_customer_name: 'BUZZ', source_customer_name: 'WMU', order_type: '备料单' })] } }
    const legacyBatch = { ...newBatch, id: 'BATCH-LEGACY', original_filename: '旧排期.xlsx',
      parse_summary: { ...newBatch.parse_summary, schedule_customer: undefined,
        rows: [pendingScheduleFixture('SC-LEGACY', 4, { schedule_customer_code: undefined, schedule_customer_name: undefined })] } }
    cartonApiMock.listCustomers.mockResolvedValue(['DICKIE', 'BUZZ', 'EMPTY'].map(code => ({
      factory_id: 'huaxing', customer_code: code, customer_name: code === 'DICKIE' ? 'Dickie' : code, status: 'ACTIVE' })))
    cartonApiMock.listImports.mockImplementation(async (_factory: string, type: string) =>
      type === 'WEEKLY_SCHEDULE' ? [newBatch, buzzBatch, legacyBatch, oldBatch] : [])
    const wrapper = await mountWeeklyBatch()

    await wrapper.get('[aria-label="排期订单类型筛选"]').setValue('正单')
    await chooseScheduleCustomer(wrapper, 'BUZZ'); await flushPromises()
    expect(wrapper.get<HTMLSelectElement>('[aria-label="排期订单类型筛选"]').element.value).toBe('ALL')
    expect(wrapper.get('[aria-label="排期订单类型筛选"]').text()).toContain('备料单')
    expect(wrapper.get('table').text()).toContain('SC-BUZZ')
    expect(wrapper.get('table').text()).not.toContain('SC-CUSTOMER-LATEST')
    expect((await scheduleCustomerList(wrapper)).text()).not.toContain('WMU')
    await chooseScheduleCustomer(wrapper, 'Dickie'); await flushPromises()
    expect(wrapper.get('table').text()).toContain('SC-CUSTOMER-LATEST')
    expect(wrapper.get('table').text()).not.toContain('SC-CUSTOMER-OLD')
    await chooseScheduleCustomer(wrapper, '未绑定客户'); await flushPromises()
    expect(wrapper.get('table').text()).toContain('SC-LEGACY')
    expect(wrapper.text()).toContain('此旧批次尚未绑定基础客户')
    await chooseScheduleCustomer(wrapper, 'EMPTY'); await flushPromises()
    expect(wrapper.get('table').text()).not.toContain('SC-LEGACY')
    expect(wrapper.text()).not.toContain('当前文件：')
    expect(wrapper.get('[aria-label="排期订单类型筛选"]').findAll('option').map(button => button.text()))
      .toEqual(['全部类型', '正单', '备料单', '样板单', '正式PO'])
    await wrapper.get('[aria-label="排期订单类型筛选"]').setValue('正单')
    expect(wrapper.get('table').text()).toContain('没有符合当前筛选条件的核对记录')
    expect(cartonApiMock.uploadWeeklySchedule).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('combines order state, changes and inclusive date filters without guessing uncertain dates', async () => {
    const created = { ...orderFixture('CT-SCHEDULE-CREATED', '2026-10-02'), contract_no: 'SC-CREATED', item_no: 'ITEM-SCHEDULE', customer_po: 'PO-SC-CREATED', product_order_quantity: '300' }
    const completed = { ...orderFixture('CT-SCHEDULE-COMPLETED', '2026-10-03', 'COMPLETED'), contract_no: 'SC-COMPLETED', item_no: 'ITEM-SCHEDULE', customer_po: 'PO-SC-COMPLETED', product_order_quantity: '200' }
    mockReceiptWorkspace([created, completed])
    const rows = [
      pendingScheduleFixture('SC-NEW', 4, { schedule_change: 'NEW', customer_due_date: '2026-09-30', inspection_window: '2026-09-27' }),
      pendingScheduleFixture('SC-MARKED', 5, { manual_ordered: true, customer_due_date: '2026-10-01', inspection_window: '2026-09-28' }),
      pendingScheduleFixture('SC-CREATED', 6, { order_id: created.id, customer_due_date: '2026-10-02', inspection_window: '' }),
      pendingScheduleFixture('SC-COMPLETED', 7, { order_id: completed.id, customer_due_date: '2026-10-03', inspection_window: '2026-09-29' }),
      pendingScheduleFixture('SC-CANCELLED', 8, { manual_ordered: true, schedule_section: 'CANCELLED', schedule_change: 'CANCELLED_AFTER_ORDER',
        customer_due_date: '2026-10-04', inspection_window: '2026-09-28' }),
      pendingScheduleFixture('SC-NONFORMAL', 9, { order_type: '配件', schedule_change: 'NOT_TRACKED',
        customer_due_date: '', source_customer_due_date: '', inspection_window: '' }),
      pendingScheduleFixture('SC-UNCERTAIN', 10, { customer_due_date: '', source_customer_due_date: '9/30、10/2 分批',
        date_review_required: true, inspection_window: '', source_inspection_window: '10月初' }),
      pendingScheduleFixture('SC-REOPENED', 11, { schedule_change: 'REOPENED', customer_due_date: '2026-10-05', inspection_window: '2026-09-28' }),
      pendingScheduleFixture('SC-INVALID-DATE', 12, { customer_due_date: '', source_customer_due_date: '2026-09-31',
        date_review_required: true, inspection_window: '' }),
    ]
    mockWeeklySchedule(rows)
    const wrapper = await mountWeeklyBatch()
    await wrapper.get('[aria-label="全部排期"]').trigger('click')
    await wrapper.get('[aria-label="排期日期排序"]').setValue('SOURCE')
    const contracts = () => wrapper.get('table tbody').findAll('tr').filter(row => row.find('input').exists())
      .map(row => row.findAll('td')[2]!.find('div').text())
    const state = wrapper.get('[aria-label="排期下单状态筛选"]')
    for (const [value, expected] of [
      ['UNPLACED', ['SC-NEW', 'SC-REOPENED']], ['CREATED', ['SC-CREATED']],
      ['ORDERED', ['SC-MARKED', 'SC-CANCELLED']], ['COMPLETED', ['SC-COMPLETED']],
      ['REVIEW', ['SC-NONFORMAL', 'SC-UNCERTAIN', 'SC-INVALID-DATE']],
    ] as const) {
      await state.setValue(value); expect(contracts()).toEqual(expected)
    }
    await state.setValue('ALL')
    await wrapper.get('[aria-label="排期变化筛选"]').setValue('CANCELLED')
    expect(contracts()).toEqual(['SC-CANCELLED'])
    await wrapper.get('[aria-label="排期变化筛选"]').setValue('REOPENED')
    expect(contracts()).toEqual(['SC-REOPENED'])
    const filters = wrapper.get('[aria-label="排期筛选"]')
    expect(filters.find('[aria-label="客户筛选"]').exists()).toBe(false)
    expect(filters.find('[aria-label="排期数量变化筛选"]').exists()).toBe(false)
    await filters.get('[aria-label="排期变化筛选"]').setValue('QUANTITY_DECREASE')
    expect(contracts()).toEqual(['SC-CREATED'])
    await filters.get('[aria-label="排期变化筛选"]').setValue('QUANTITY_INCREASE')
    expect(contracts()).toEqual(['SC-COMPLETED'])
    await wrapper.get('[aria-label="排期变化筛选"]').setValue('ALL')
    const dates = filters.get('button[aria-expanded]')
    expect(dates.attributes('aria-expanded')).toBe('false')
    await dates.trigger('click')
    await wrapper.get('[aria-label="排期开始日期"]').setValue('2026-09-30')
    await wrapper.get('[aria-label="排期结束日期"]').setValue('2026-10-01')
    expect(contracts()).toEqual(['SC-NEW', 'SC-MARKED'])
    await wrapper.get('[aria-label="排期日期排序"]').setValue('DATE_DESC')
    expect(contracts()).toEqual(['SC-MARKED', 'SC-NEW'])
    await wrapper.get('[aria-label="排期开始日期"]').setValue('2026-10-02')
    expect(wrapper.text()).toContain('结束日期不能早于开始日期')
    expect(contracts()).toEqual([])
    await wrapper.get('[aria-label="排期筛选"] .carton-filter-actions').findAll('button').find(button => button.text() === '清空筛选')!.trigger('click')
    expect(wrapper.get<HTMLSelectElement>('[aria-label="排期日期排序"]').element.value).toBe('WORK_PRIORITY')
    expect(contracts()[0]).toBe('SC-CANCELLED')
    expect(contracts()).toHaveLength(rows.length)
    await wrapper.get('[aria-label="排期日期排序"]').setValue('SOURCE')
    await wrapper.get('[aria-label="排期日期字段"]').setValue('INSPECTION')
    await wrapper.get('[aria-label="排期开始日期"]').setValue('2026-09-28')
    await wrapper.get('[aria-label="排期结束日期"]').setValue('2026-09-28')
    expect(contracts()).toEqual(['SC-MARKED', 'SC-CANCELLED', 'SC-REOPENED'])
    await wrapper.get('[aria-label="排期分区筛选"]').setValue('CANCELLED')
    expect(contracts()).toEqual(['SC-CANCELLED'])
    expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    expect(cartonApiMock.setScheduleOrderMarks).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('filters actual source order types together with sections and dates while preserving selections', async () => {
    mockReceiptWorkspace([])
    const rows = [
      pendingScheduleFixture('SC-FORMAL', 4),
      pendingScheduleFixture('SC-PREPARE', 5, { order_type: '备料单', customer_due_date: '2026-09-30' }),
      pendingScheduleFixture('SC-PREPARE-SHIPPED', 6, { order_type: '备料单', schedule_section: 'SHIPPED', customer_due_date: '2026-10-01' }),
      pendingScheduleFixture('SC-SAMPLE', 7, { order_type: '样板单' }),
      pendingScheduleFixture('SC-ACCESSORY', 8, { order_type: '配件' }),
      pendingScheduleFixture('SC-UNTYPED', 9, { order_type: undefined }),
      pendingScheduleFixture('SC-ADDITIONAL', 10, { order_type: '加单' }),
      pendingScheduleFixture('SC-AMENDED', 11, { order_type: '改单' }),
    ]
    mockWeeklySchedule(rows)
    const wrapper = await mountWeeklyBatch()
    await wrapper.get('[aria-label="全部排期"]').trigger('click')
    await wrapper.get('[aria-label="排期日期排序"]').setValue('SOURCE')
    const group = wrapper.get<HTMLSelectElement>('[aria-label="排期订单类型筛选"]')
    const chooseType = (label: string) => group.setValue(group.findAll('option').find(option => option.text() === label)!.element.value)
    const contracts = () => wrapper.get('table tbody').findAll('tr').filter(row => row.find('input').exists())
      .map(row => row.findAll('td')[2]!.find('div').text())
    expect(group.findAll('option').map(option => option.text())).toEqual(['全部类型', '正单', '备料单', '样板单', '正式PO', '未记录类型', '配件'])
    await chooseType('正单')
    expect(contracts()).toEqual(['SC-FORMAL', 'SC-ADDITIONAL', 'SC-AMENDED'])
    expect(wrapper.get('[aria-label="选择排期 SC-AMENDED ITEM-SCHEDULE"]').attributes('disabled')).toBeUndefined()
    expect(wrapper.get('[data-schedule-action="SC-AMENDED ITEM-SCHEDULE"]').attributes('disabled')).toBeUndefined()
    expect(wrapper.get('[aria-label="加单提醒 SC-ADDITIONAL ITEM-SCHEDULE"]').text()).toBe('加单')
    expect(wrapper.find('[aria-label="加单提醒 SC-FORMAL ITEM-SCHEDULE"]').exists()).toBe(false)
    await wrapper.get('[aria-label="选择排期 SC-FORMAL ITEM-SCHEDULE"]').setValue(true)
    await chooseType('备料单')
    expect(contracts()).toEqual(['SC-PREPARE', 'SC-PREPARE-SHIPPED'])
    expect(wrapper.get('[aria-label="排期多选下单标记"]').text()).toContain('1 条不在主表当前页')
    expect(wrapper.get('[aria-label="选择排期 SC-PREPARE ITEM-SCHEDULE"]').attributes('disabled')).toBeDefined()
    await wrapper.get('[aria-label="排期开始日期"]').setValue('2026-10-01')
    await wrapper.get('[aria-label="排期结束日期"]').setValue('2026-10-01')
    expect(contracts()).toEqual(['SC-PREPARE-SHIPPED'])
    await wrapper.get('[aria-label="排期分区筛选"]').setValue('PENDING')
    expect(contracts()).toEqual([])
    expect(group.findAll('option').map(option => option.text())).toContain('样板单')
    await wrapper.get('[aria-label="排期筛选"] .carton-filter-actions').findAll('button').find(button => button.text() === '清空筛选')!.trigger('click')
    expect(wrapper.get<HTMLSelectElement>('[aria-label="排期日期排序"]').element.value).toBe('WORK_PRIORITY')
    expect(contracts()).toHaveLength(rows.length)
    await wrapper.get('[aria-label="排期日期排序"]').setValue('SOURCE')
    expect(contracts()).toEqual(rows.map(row => row.contract_no))
    expect(group.element.value).toBe('ALL')
    expect(wrapper.get('[aria-label="选择排期 SC-FORMAL ITEM-SCHEDULE"]').element).toHaveProperty('checked', true)
    await chooseType('样板单'); expect(contracts()).toEqual(['SC-SAMPLE'])
    await chooseType('配件'); expect(contracts()).toEqual(['SC-ACCESSORY'])
    await chooseType('未记录类型'); expect(contracts()).toEqual(['SC-UNTYPED'])
    expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    expect(cartonApiMock.setScheduleOrderMarks).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('marks multiple schedule rows across change filters and excludes cancellations from selection', async () => {
    mockReceiptWorkspace([])
    const first = pendingScheduleFixture('SC-PENDING-A', 4, { schedule_change: 'NEW' })
    const second = pendingScheduleFixture('SC-PENDING-B', 5)
    const cancelled = pendingScheduleFixture('SC-CANCELLED', 6, { schedule_section: 'CANCELLED', schedule_change: 'CANCELLED_AFTER_ORDER' })
    const batch = mockWeeklySchedule([first, second, cancelled])
    cartonApiMock.setScheduleOrderMarks.mockResolvedValue({ items: [first, second].map(row => ({ identity: row.schedule_identity, marked: true, demand_snapshot: scheduleDemandSnapshot(row) })), changed_count: 2 })
    const wrapper = await mountWeeklyBatch()
    expect(wrapper.get('[aria-label="选择排期 SC-CANCELLED ITEM-SCHEDULE"]').attributes('disabled')).toBeDefined()
    await wrapper.get('[aria-label="选择排期 SC-PENDING-A ITEM-SCHEDULE"]').setValue(true)
    await wrapper.get('[aria-label="排期变化筛选"]').setValue('UNCHANGED')
    await wrapper.get('[aria-label="选择排期 SC-PENDING-B ITEM-SCHEDULE"]').setValue(true)
    expect(wrapper.get('[aria-label="排期多选下单标记"]').text()).toContain('1 条不在主表当前页')
    await wrapper.get('[aria-label="批量标记排期已下单"]').trigger('click'); await flushPromises()
    expect(cartonApiMock.setScheduleOrderMarks).toHaveBeenCalledWith('huaxing', batch.id,
      [{ source_sheet: 'ITEM表', source_row: 4 }, { source_sheet: 'ITEM表', source_row: 5 }], true)
    expect(wrapper.get('[aria-label="排期多选下单标记"]').text()).toContain('已选 0 条')
    await wrapper.get('[aria-label="已下单 / 历史"]').trigger('click')
    expect(wrapper.get('[data-schedule-action="SC-PENDING-B ITEM-SCHEDULE"]').attributes('disabled')).toBeDefined()
    expect(wrapper.get('[aria-label="统一业务模板核对摘要"]').text()).toContain('已下单 2')
    expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('keeps view order for linked schedules and only marks unlinked rows singly or in bulk', async () => {
    const linked = pendingScheduleFixture('SC-LINKED-MARK', 4, { match_status: 'DATE_MISMATCH', procurement_state: 'ORDERED', manual_ordered: true })
    const first = pendingScheduleFixture('SC-EXTERNAL-SINGLE', 5)
    const second = pendingScheduleFixture('SC-EXTERNAL-BULK', 6)
    const order = { ...orderFixture('CT-LINKED-MARK', businessDateOffset(3), 'PENDING_SUPPLIER'),
      contract_no: linked.contract_no!, item_no: linked.item_no!, customer_po: linked.customer_po, product_order_quantity: '240' }
    mockReceiptWorkspace([order])
    const batch = mockWeeklySchedule([linked, first, second])
    cartonApiMock.listScheduleOrderMarks.mockResolvedValue({
      [linked.schedule_identity!]: { marked: true, actor: '', updated_at: '', matching_order_ids: [order.id] },
    })
    cartonApiMock.setScheduleOrderMark.mockResolvedValue({
      identity: first.schedule_identity, marked: true, demand_snapshot: scheduleDemandSnapshot(first),
    })
    cartonApiMock.setScheduleOrderMarks.mockResolvedValue({
      items: [first, second].map(row => ({ identity: row.schedule_identity, marked: true, demand_snapshot: scheduleDemandSnapshot(row) })), changed_count: 1,
    })
    const wrapper = await mountWeeklyBatch()
    try {
      await wrapper.get('[aria-label="全部排期"]').trigger('click')
      const cell = wrapper.get('[data-schedule-action="SC-LINKED-MARK ITEM-SCHEDULE"]')
      expect(cell.text()).toBe('查看订单')
      expect(cell.attributes('disabled')).toBeUndefined()
      const linkedRow = wrapper.get('tr:has([data-schedule-action="SC-LINKED-MARK ITEM-SCHEDULE"])')
      expect(linkedRow.find('td[data-label="人工已下单"] button').exists()).toBe(false)
      const linkedCheck = linkedRow.get<HTMLInputElement>('input[type="checkbox"]')
      expect(linkedCheck.element.disabled).toBe(true)

      await wrapper.get('[aria-label="标记已下单 SC-EXTERNAL-SINGLE ITEM-SCHEDULE"]').trigger('click'); await flushPromises()
      expect(cartonApiMock.setScheduleOrderMark).toHaveBeenCalledWith('huaxing', batch.id, 'ITEM表', 5, true)
      await wrapper.get('[aria-label="全选本页可办理排期"]').setValue(true)
      expect(linkedCheck.element.checked).toBe(false)
      await wrapper.get('[aria-label="批量标记排期已下单"]').trigger('click'); await flushPromises()
      expect(cartonApiMock.setScheduleOrderMarks).toHaveBeenCalledWith('huaxing', batch.id,
        [{ source_sheet: 'ITEM表', source_row: 5 }, { source_sheet: 'ITEM表', source_row: 6 }], true)
    } finally { wrapper.unmount() }
  })

  it('keeps ambiguous legacy and split candidates eligible for external marking', async () => {
    const legacy = pendingScheduleFixture('SC-LEGACY-MARK', 4, { schedule_customer_code: undefined, source_reference: '', customer_po: '' })
    const legacyOrders = ['CT-LEGACY-A', 'CT-LEGACY-B'].map(number => ({
      ...orderFixture(number, businessDateOffset(3), 'PENDING_SUPPLIER'),
      contract_no: legacy.contract_no!, item_no: legacy.item_no!,
    }))
    const parent = splitLedgerFixture()
    const target = parent.split_records[0]!.targets[0]!
    const split = pendingScheduleFixture(target.contract_no, 5, {
      item_no: parent.item_no, customer_po: target.customer_po, source_reference: '', match_status: 'AMBIGUOUS',
    })
    const direct = { ...orderFixture('CT-SPLIT-CONFLICT', businessDateOffset(3), 'PENDING_SUPPLIER'),
      contract_no: target.contract_no, item_no: parent.item_no, customer_po: target.customer_po }
    mockReceiptWorkspace([...legacyOrders, parent, direct])
    mockWeeklySchedule([legacy, split])
    cartonApiMock.listScheduleOrderMarks.mockResolvedValue({
      [split.schedule_identity!]: { marked: false, actor: '', updated_at: '',
        order_ids: [parent.id], matching_order_ids: [direct.id] },
    })
    const wrapper = await mountWeeklyBatch()
    try {
      await wrapper.get('[aria-label="全部排期"]').trigger('click')
      expect(wrapper.get('[aria-label="标记已下单 SC-LEGACY-MARK ITEM-SCHEDULE"]').attributes('disabled')).toBeUndefined()
      expect(wrapper.get(`[aria-label="标记已下单 ${target.contract_no} ${parent.item_no}"]`).attributes('disabled')).toBeUndefined()
    } finally { wrapper.unmount() }
  })

  it('opens groups with no selection, disables mixed batch creation and replaces it only after continuing', async () => {
    mockReceiptWorkspace([])
    mockWeeklySchedule([pendingScheduleFixture('SC-A', 4), pendingScheduleFixture('SC-B', 5),
      pendingScheduleFixture('SC-OTHER', 6, { item_no: 'OTHER-ITEM' }),
      pendingScheduleFixture('SC-FOREIGN', 7, { schedule_customer_code: 'OTHER', schedule_customer_name: 'Other' }),
      pendingScheduleFixture('SC-STOPPED', 8, { schedule_section: 'CANCELLED' }),
      pendingScheduleFixture('SC-NO-PACKING', 9, { carton_rule: '' })])
    const wrapper = await mountWeeklyBatch({ CartonScheduleBatchDialog: true })
    try {
      await wrapper.get('[aria-label="全部排期"]').trigger('click')
      const create = wrapper.get('[aria-label="批量创建排期订单"]')
      const dialog = wrapper.findComponent(CartonScheduleBatchDialog)
      expect(create.text()).toContain('（0）')
      await create.trigger('click')
      await wrapper.get('[aria-label="查找货号组"]').setValue('ITEM-SCHEDULE')
      expect(wrapper.find('[aria-label="选择分组 Dickie OTHER-ITEM"]').exists()).toBe(false)
      await wrapper.get('[aria-label="选择分组 Dickie ITEM-SCHEDULE"]').trigger('click')
      const picker = wrapper.get('[role="dialog"]')
      expect(dialog.props('open')).toBe(false)
      expect(picker.findAll('input[type="checkbox"]:checked')).toHaveLength(0)
      expect(findButton(wrapper, '下一步，去填纸箱资料（已选 0 条）').attributes('disabled')).toBeDefined()
      await findButton(wrapper, '返回分组列表').trigger('click')
      expect(wrapper.get<HTMLInputElement>('[aria-label="查找货号组"]').element.value).toBe('ITEM-SCHEDULE')
      await wrapper.get('[aria-label="选择分组 Dickie ITEM-SCHEDULE"]').trigger('click')
      await findButton(wrapper, '全选（最多 100 条）').trigger('click')
      await findButton(wrapper, '下一步，去填纸箱资料（已选 2 条）').trigger('click')
      expect(dialog.props('selection').map(row => row.source.contract_no)).toEqual(['SC-A', 'SC-B'])
      dialog.vm.$emit('update:open', false); await flushPromises()
      await wrapper.get('[aria-label="选择排期 SC-OTHER OTHER-ITEM"]').setValue(true)
      expect(wrapper.text()).toContain('已选排期跨客户或跨货号')
      expect(wrapper.get('[aria-label="选择排期 SC-STOPPED ITEM-SCHEDULE"]').attributes('disabled')).toBeDefined()
      expect(create.attributes('disabled')).toBeDefined()
      await create.trigger('click')
      expect(wrapper.find('[aria-label="查找货号组"]').exists()).toBe(false)
      await findButton(wrapper, '按货号重新选择').trigger('click')
      const choose = wrapper.get('[aria-label="选择分组 Dickie OTHER-ITEM"]')
      await choose.trigger('click')
      expect(dialog.props('open')).toBe(false)
      expect(wrapper.text()).toContain('确认下一步后将替换主表当前选择')
      await findButton(wrapper, '全选（最多 100 条）').trigger('click')
      await findButton(wrapper, '下一步，去填纸箱资料（已选 1 条）').trigger('click')
      expect(dialog.props('selection').map(row => row.source.contract_no)).toEqual(['SC-OTHER'])
      dialog.vm.$emit('update:open', false); await flushPromises()
      await findButton(wrapper, '清空排期选择').trigger('click')
      await wrapper.get('[aria-label="选择排期 SC-A ITEM-SCHEDULE"]').setValue(true)
      await wrapper.get('[aria-label="选择排期 SC-FOREIGN ITEM-SCHEDULE"]').setValue(true)
      expect(wrapper.text()).toContain('已选排期跨客户或跨货号')
      expect(create.attributes('disabled')).toBeDefined()
      await findButton(wrapper, '清空排期选择').trigger('click')
      const missingPacking = wrapper.get('[aria-label="选择排期 SC-NO-PACKING ITEM-SCHEDULE"]')
      expect(missingPacking.attributes('disabled')).toBeUndefined()
      await missingPacking.setValue(true)
      expect(wrapper.text()).toContain('数量或内外箱装箱数需要先核对')
      expect(create.attributes('disabled')).toBeDefined()
      expect(cartonApiMock.setScheduleOrderMarks).not.toHaveBeenCalled()
      expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    } finally { wrapper.unmount() }
  })

  it('unchecks only the source removed from the batch dialog', async () => {
    mockReceiptWorkspace([])
    mockWeeklySchedule([pendingScheduleFixture('SC-KEEP', 4), pendingScheduleFixture('SC-REMOVE', 5)])
    const wrapper = await mountWeeklyBatch({ CartonScheduleBatchDialog: true })
    try {
      await wrapper.get('[aria-label="全部排期"]').trigger('click')
      const keep = wrapper.get<HTMLInputElement>('[aria-label="选择排期 SC-KEEP ITEM-SCHEDULE"]')
      const remove = wrapper.get<HTMLInputElement>('[aria-label="选择排期 SC-REMOVE ITEM-SCHEDULE"]')
      await keep.setValue(true); await remove.setValue(true)
      const create = wrapper.get('[aria-label="批量创建排期订单"]')
      await create.trigger('click')
      const dialog = wrapper.getComponent(CartonScheduleBatchDialog)
      const source = dialog.props('selection').find(row => row.source.contract_no === 'SC-REMOVE')!
      dialog.vm.$emit('remove-source', source); await flushPromises()
      expect(keep.element.checked).toBe(true)
      expect(remove.element.checked).toBe(false)
      expect(create.text()).toContain('（1）')
    } finally { wrapper.unmount() }
  })

  it('opens a row picker with only the anchor selected and carries choices through search and sorting', async () => {
    mockReceiptWorkspace([])
    mockWeeklySchedule([pendingScheduleFixture('IN-VIEW', 4, { inspection_window: '09/18', carton_rule: '2/12' }),
      pendingScheduleFixture('HIDDEN', 5, { order_type: '加单', customer_po: 'PO-CUSTOMER-ONLY', source_reference: 'SO-BUSINESS-ONLY', customer_due_date: businessDateOffset(4) }),
      pendingScheduleFixture('NO-DUE', 6, { customer_due_date: '', source_customer_due_date: '' }),
      pendingScheduleFixture('REVIEW', 7, { date_review_required: true }),
      pendingScheduleFixture('ORDERED', 8, { order_no: 'CT-ORDERED' })])
    const wrapper = await mountWeeklyBatch({ CartonScheduleBatchDialog: true })
    try {
      await wrapper.get('[aria-label="全部排期"]').trigger('click')
      await wrapper.get('[aria-label="顶部搜索"]').setValue('IN-VIEW')
      await wrapper.get('[aria-label="同货号批下 IN-VIEW"]').trigger('click')
      const picker = wrapper.get('[role="dialog"]')
      const dialog = wrapper.findComponent(CartonScheduleBatchDialog)
      expect(dialog.props('open')).toBe(false)
      const rows = () => picker.findAll('tbody tr')
      expect(rows().map(row => row.get('td:nth-child(2)').text())).toEqual(['IN-VIEW当前点入', 'HIDDEN筛选外'])
      expect(rows()[0]!.text()).toContain('2/12')
      expect(rows()[0]!.text()).toContain('09/18')
      expect(rows()[1]!.text()).toContain('加单')
      expect(picker.text()).toContain('已排除 3 条')
      expect(picker.text()).toContain('缺少完整客户交期')
      expect(picker.text()).toContain('来源资料需要先核对')
      expect(picker.text()).toContain('已下单或当前来源不可下单')
      const check = (contract: string) => picker.get<HTMLInputElement>(`input[aria-label^="勾选排期 ${contract} ·"]`)
      expect(check('IN-VIEW').element.checked).toBe(true)
      expect(check('HIDDEN').element.checked).toBe(false)
      await check('HIDDEN').setValue(true)
      await picker.get('input[type="search"]').setValue('so-business-only')
      expect(rows()).toHaveLength(1)
      expect(check('HIDDEN').element.checked).toBe(true)
      expect(findButton(wrapper, '下一步，去填纸箱资料（已选 2 条）').exists()).toBe(true)
      await picker.get('input[type="search"]').setValue('po-customer-only')
      expect(check('HIDDEN').element.checked).toBe(true)
      await picker.get('input[type="search"]').setValue('IN-VIEW')
      expect(check('IN-VIEW').element.checked).toBe(true)
      await picker.get('input[type="search"]').setValue('')
      await picker.get('select').setValue('SHIPPING')
      expect(rows()[0]!.text()).toContain('HIDDEN')
      expect(check('IN-VIEW').element.checked).toBe(true)
      expect(check('HIDDEN').element.checked).toBe(true)
      await findButton(wrapper, '仅勾筛选内').trigger('click')
      expect(check('HIDDEN').element.checked).toBe(false)
      await picker.findAll('button').find(button => button.text() === '清空')!.trigger('click')
      expect(findButton(wrapper, '下一步，去填纸箱资料（已选 0 条）').attributes('disabled')).toBeDefined()
      await findButton(wrapper, '全选（最多 100 条）').trigger('click')
      await findButton(wrapper, '下一步，去填纸箱资料（已选 2 条）').trigger('click')
      expect(dialog.props('open')).toBe(true)
      expect(dialog.props('selection').map(row => row.source.contract_no)).toEqual(['IN-VIEW', 'HIDDEN'])
    } finally { wrapper.unmount() }
  })

  it('cancels a row picker without replacing the main-table selection', async () => {
    mockReceiptWorkspace([])
    mockWeeklySchedule([pendingScheduleFixture('SELECTED', 4), pendingScheduleFixture('ANOTHER', 5, { item_no: 'OTHER' })])
    const wrapper = await mountWeeklyBatch({ CartonScheduleBatchDialog: true })
    try {
      await wrapper.get('[aria-label="全部排期"]').trigger('click')
      const prior = wrapper.get<HTMLInputElement>('[aria-label="选择排期 SELECTED ITEM-SCHEDULE"]')
      const other = wrapper.get<HTMLInputElement>('[aria-label="选择排期 ANOTHER OTHER"]')
      await prior.setValue(true)
      await wrapper.get('[aria-label="同货号批下 ANOTHER"]').trigger('click')
      expect(wrapper.get('[role="dialog"]').text()).toContain('确认下一步后将替换主表当前选择')
      expect(prior.element.checked).toBe(true)
      expect(other.element.checked).toBe(false)
      await wrapper.get('[aria-label="关闭同货号排期选择"]').trigger('click')
      expect(wrapper.find('[role="dialog"]').exists()).toBe(false)
      expect(prior.element.checked).toBe(true)
      expect(other.element.checked).toBe(false)
      expect(wrapper.findComponent(CartonScheduleBatchDialog).props('open')).toBe(false)
    } finally { wrapper.unmount() }
  })

  it('prevents starting a row batch when the connection is lost', async () => {
    mockReceiptWorkspace([])
    mockWeeklySchedule([pendingScheduleFixture('OFFLINE-BATCH', 4)])
    const online = vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(true)
    const wrapper = await mountWeeklyBatch({ CartonScheduleBatchDialog: true })
    try {
      await flushPromises()
      await wrapper.get('[aria-label="全部排期"]').trigger('click')
      const shortcut = wrapper.get('[aria-label="同货号批下 OFFLINE-BATCH"]')
      expect(shortcut.attributes('disabled')).toBeUndefined()
      await shortcut.trigger('click')
      online.mockReturnValue(false)
      window.dispatchEvent(new Event('offline')); await flushPromises()
      expect(findButton(wrapper, '下一步，去填纸箱资料（已选 1 条）').attributes('disabled')).toBeDefined()
      await wrapper.get('[aria-label="关闭同货号排期选择"]').trigger('click')
      expect(wrapper.find('button[aria-label="同货号批下 OFFLINE-BATCH"]:enabled').exists()).toBe(false)
      expect(wrapper.get('[aria-label="批量创建排期订单"]').attributes('disabled')).toBeDefined()
      expect(wrapper.findComponent(CartonScheduleBatchDialog).props('open')).toBe(false)
    } finally { online.mockRestore(); wrapper.unmount() }
  })

  it('collects eligible authorized rows across pages and caps a shortcut at 100 including its originating row', async () => {
    mockReceiptWorkspace([])
    const rows = Array.from({ length: 102 }, (_, index) => pendingScheduleFixture('GROUP-' + index, index + 4))
    rows[101]!.item_no = 'ｉｔｅｍ-SCHEDULE'
    rows.push(pendingScheduleFixture('BLOCKED', 106, { date_review_required: true }))
    rows.push(pendingScheduleFixture('DENIED', 107, { can_operate_source: false }))
    rows.push(pendingScheduleFixture('OTHER-CUSTOMER', 108, { schedule_customer_code: 'OTHER', schedule_customer_name: 'Other' }))
    const ambiguous = pendingScheduleFixture('AMBIGUOUS', 109)
    rows.push(ambiguous)
    mockWeeklySchedule(rows)
    cartonApiMock.listScheduleOrderMarks.mockResolvedValue({
      [ambiguous.schedule_identity!]: { marked: false, actor: '', updated_at: '', matching_order_ids: [], ambiguous_order_ids: ['NEEDS-REVIEW'] },
    })
    const wrapper = await mountWeeklyBatch({ CartonScheduleBatchDialog: true })
    try {
      await wrapper.get('[aria-label="全部排期"]').trigger('click')
      await wrapper.get('[aria-label="选择排期 GROUP-0 ITEM-SCHEDULE"]').setValue(true)
      const range = wrapper.get('[aria-label="排期所选范围"]')
      await range.findAll('button').find(button => button.text().includes('一键带上同货号其余 101 条'))!.trigger('click')
      expect(wrapper.get('[aria-label="批量创建排期订单"]').text()).toContain('（100）')
      await wrapper.findAll('button').find(button => button.text() === '清空排期选择')!.trigger('click')
      await wrapper.get('[aria-label="全选本页可办理排期"]').setValue(true)
      await wrapper.get('[aria-label="排期下一页"]').trigger('click')
      await wrapper.get('[aria-label="全选本页可办理排期"]').setValue(true)
      await wrapper.get('[aria-label="排期下一页"]').trigger('click')
      await wrapper.get('[aria-label="全选本页可办理排期"]').setValue(true)
      expect(wrapper.text()).toContain('每批最多 100 条')
      expect(wrapper.get('[aria-label="批量创建排期订单"]').attributes('disabled')).toBeDefined()
      await findButton(wrapper, '清空排期选择').trigger('click')
      await wrapper.get('[aria-label="同货号批下 GROUP-101"]').trigger('click')
      const picker = wrapper.get('[role="dialog"]')
      expect(picker.text()).toContain('可下单 102 条')
      expect(picker.get<HTMLInputElement>('input[type="checkbox"]:checked').attributes('aria-label')).toContain('GROUP-101')
      expect(picker.text()).toContain('当前点入')
      const pagination = picker.get('[aria-label="选单排期分页"]')
      await pagination.findAll('button').find(button => button.text() === '上一页')!.trigger('click')
      expect(picker.text()).toContain('8 / 9 页')
      expect(findButton(wrapper, '下一步，去填纸箱资料（已选 1 条）').exists()).toBe(true)
      await findButton(wrapper, '全选（最多 100 条）').trigger('click')
      expect(picker.text()).toContain('本次其余 2 条请分批办理')
      await picker.get('input[type="search"]').setValue('GROUP-101')
      expect(picker.get<HTMLInputElement>('input[type="checkbox"]').element.checked).toBe(true)
      await findButton(wrapper, '下一步，去填纸箱资料（已选 100 条）').trigger('click')
      const selected = wrapper.findComponent(CartonScheduleBatchDialog).props('selection')
      expect(selected).toHaveLength(100)
      expect(selected.some(row => row.source.contract_no === 'GROUP-101')).toBe(true)
      expect(selected.every(row => row.source.customer_code === 'DICKIE' && row.source.contract_no?.startsWith('GROUP-'))).toBe(true)
    } finally { wrapper.unmount() }
  })

  it('offers a saved batch draft after remount only to the same identity and factory', async () => {
    mockReceiptWorkspace([])
    const source = pendingScheduleFixture('GROUP-DRAFT', 4)
    const batch = mockWeeklySchedule([source, pendingScheduleFixture('GROUP-NEW', 5, { item_no: 'OTHER' })])
    authStoreState.currentUser = { id: 'batch-draft-test', identity: { employment_epoch: 1, effective_context_key: 'scope' } }
    const key = JSON.stringify(['batch-draft-test', 1, 'scope'])
    writeScheduleBatchDraft(window.localStorage, key, 'huaxing', { preview: [{ batchId: batch.id, source }],
      papers: [{ packaging_type: '外箱', paper_quality: '', specification: '', dimension_unit: 'cm', unit: '个', usage_quantity: null }],
      planned: '', configId: '', configRevision: 0, note: '', rush: false, rushReason: '', overrides: {} })
    try {
      const wrapper = await mountWeeklyBatch({ CartonScheduleBatchDialog: true })
      expect(findButton(wrapper, '继续上次草稿').exists()).toBe(true)
      await wrapper.get('[aria-label="全部排期"]').trigger('click')
      await wrapper.get('[aria-label="选择排期 GROUP-DRAFT ITEM-SCHEDULE"]').setValue(true)
      await wrapper.get('[aria-label="选择排期 GROUP-NEW OTHER"]').setValue(true)
      expect(wrapper.get('[aria-label="批量创建排期订单"]').attributes('disabled')).toBeDefined()
      await wrapper.get('[aria-label="同货号批下 GROUP-NEW"]').trigger('click')
      expect(wrapper.text()).not.toContain('还有一份未提交的批量草稿')
      await findButton(wrapper, '下一步，去填纸箱资料（已选 1 条）').trigger('click')
      expect(wrapper.text()).toContain('还有一份未提交的批量草稿')
      await wrapper.findAll('button').find(button => button.text() === '继续旧草稿')!.trigger('click')
      expect(wrapper.findComponent(CartonScheduleBatchDialog).props('open')).toBe(true)
      wrapper.unmount()
      const remounted = await mountWeeklyBatch({ CartonScheduleBatchDialog: true })
      expect(findButton(remounted, '继续上次草稿').exists()).toBe(true)
      authStoreState.currentUser = { id: 'other-user', identity: { employment_epoch: 1, effective_context_key: 'scope' } }; await flushPromises()
      expect(remounted.get('[aria-label="批量创建排期订单"]').text()).toContain('同货号批量下单（0）')
      authStoreState.currentUser = { id: 'batch-draft-test', identity: { employment_epoch: 1, effective_context_key: 'scope' } }; await flushPromises()
      await remounted.get('[aria-label="全部排期"]').trigger('click')
      await remounted.get('[aria-label="同货号批下 GROUP-NEW"]').trigger('click')
      await findButton(remounted, '下一步，去填纸箱资料（已选 1 条）').trigger('click')
      await remounted.findAll('button').find(button => button.text() === '放弃旧草稿，按这次选的排期重开')!.trigger('click')
      expect(remounted.findComponent(CartonScheduleBatchDialog).props('selection')[0]!.source.item_no).toBe('OTHER')
      expect(remounted.findComponent(CartonScheduleBatchDialog).props('open')).toBe(true)
      remounted.unmount()
    } finally {
      clearScheduleBatchDraft(window.localStorage, key, 'huaxing')
      authStoreState.currentUser = null
    }
  })

  it('refreshes the saved batch source marks and updates the same schedule page', async () => {
    mockReceiptWorkspace([])
    const source = pendingScheduleFixture('SC-BATCH-REFRESH')
    mockWeeklySchedule([source])
    cartonApiMock.listScheduleOrderMarks.mockResolvedValue({ [source.schedule_identity!]: {
      marked: false, actor: '', updated_at: '', matching_order_ids: [], ambiguous_order_ids: ['OBSOLETE'],
    } })
    const wrapper = await mountWeeklyBatch({ CartonScheduleBatchDialog: true })
    const action = '[data-schedule-action="SC-BATCH-REFRESH ITEM-SCHEDULE"]'
    expect(wrapper.get(action).text()).not.toBe('查看订单')
    const placed = { ...orderFixture('CT-BATCH-NEW', businessDateOffset(6)), contract_no: source.contract_no,
      customer_po: source.customer_po, item_no: source.item_no, customer_code: source.customer_code }
    cartonApiMock.scheduleOrders.mockResolvedValue([placed])
    cartonApiMock.listScheduleOrderMarks.mockResolvedValue({ [source.schedule_identity!]: {
      marked: false, actor: '', updated_at: '', matching_order_ids: [placed.id], explicit_order_ids: [placed.id], ambiguous_order_ids: [],
    } })
    cartonApiMock.listScheduleOrderMarks.mockClear()
    wrapper.findComponent(CartonScheduleBatchDialog).vm.$emit('saved', [placed]); await flushPromises()
    expect(cartonApiMock.listScheduleOrderMarks).toHaveBeenCalledOnce()
    expect(wrapper.get(action).text()).toBe('查看订单')
    wrapper.unmount()
  })

  it.each(['review', 'mark'])('keeps the other Huakang A selection when the %s group is processed', async (first) => {
    const placed = pendingScheduleFixture('SC-PLACED-A', 4)
    const pending = pendingScheduleFixture('SC-UNPLACED-A', 5, { order_type: '加单', match_status: 'REVIEW_REQUIRED' })
    const order = { ...orderFixture('CT-PLACED-A', businessDateOffset(8), 'COMPLETED'), factory_id: 'huakang-a',
      contract_no: placed.contract_no!, item_no: placed.item_no!, customer_po: placed.source_reference! }
    mockReceiptWorkspace([order])
    cartonApiMock.scheduleOrders.mockResolvedValue([order])
    const batch = mockWeeklySchedule([placed, pending])
    batch.factory_id = 'huakang-a'
    const review = { batch_id: batch.id, order_id: order.id, changes: ['数量'], confirmed: true,
      review_fingerprint: 'a'.repeat(64), review_fields: [{ field: '数量', before: '7000', after: '4920' }] }
    let changes = true, marked = false
    cartonApiMock.listScheduleOrderMarks.mockImplementation(async () => ({
      [placed.schedule_identity!]: { marked: false, matching_order_ids: [order.id], explicit_order_ids: [order.id],
        decision: changes ? review : { ...review, changes: [], review_fields: [] } },
      [pending.schedule_identity!]: { marked },
    }))
    cartonApiMock.setScheduleOrderMarks.mockImplementation(async () => { marked = true; return { items: [{
      identity: pending.schedule_identity, marked, demand_snapshot: scheduleDemandSnapshot(pending),
    }] } })
    cartonApiMock.reviewScheduleChanges.mockImplementation(async () => { changes = false; return { reviewed_count: 1 } })
    const w = await mountWeeklyBatch({}, 'huakang-a')
    const toolbar = '[aria-label="排期多选下单标记"]'
    const reviewButton = '[aria-label="批量确认排期已核对"]', markButton = '[aria-label="批量标记排期已下单"]'
    const placedCheckbox = '[aria-label="选择排期 SC-PLACED-A ITEM-SCHEDULE"]'
    try {
      await w.get('[aria-label="全部排期"]').trigger('click')
      const row = w.get(placedCheckbox).element.closest('tr')!
      const quantity = row.querySelector<HTMLElement>('td[data-label="数量"]')!
      row.querySelector('summary')!.click()
      const dragSelection = vi.spyOn(window, 'getSelection').mockReturnValueOnce({ isCollapsed: false } as Selection)
      try {
        quantity.click(); await flushPromises()
        expect(w.find(toolbar).exists()).toBe(false)
      } finally { dragSelection.mockRestore() }
      quantity.click(); await flushPromises()
      expect(w.get(reviewButton).text()).toContain('确认已核对（1）')
      expect(w.find(markButton).exists()).toBe(false)
      quantity.click(); await flushPromises()
      expect(w.find(toolbar).exists()).toBe(false)
      await w.get(placedCheckbox).setValue(true)
      await w.get('[aria-label="选择排期 SC-UNPLACED-A ITEM-SCHEDULE"]').setValue(true)
      expect(w.get(markButton).text()).toContain('标记已下单（1）')
      expect(w.get(reviewButton).text()).toContain('确认已核对（1）')
      async function finishReview() {
        await w.get(reviewButton).trigger('click')
        expect(w.get('[role="dialog"]').text()).toContain('7,000')
        expect(w.get('[role="dialog"]').text()).toContain('4,920')
        expect(cartonApiMock.reviewScheduleChanges).not.toHaveBeenCalled()
        await findButton(w, '保存核对结果').trigger('click'); await flushPromises()
        expect(cartonApiMock.reviewScheduleChanges).toHaveBeenCalledWith('huakang-a', [
          { batch_id: batch.id, source_sheet: 'ITEM表', source_row: 4, expected_fingerprint: 'a'.repeat(64) },
        ])
      }
      async function finishMark() {
        await w.get(markButton).trigger('click'); await flushPromises()
        expect(cartonApiMock.setScheduleOrderMarks).toHaveBeenCalledWith('huakang-a', batch.id, [{ source_sheet: 'ITEM表', source_row: 5 }], true)
      }
      if (first === 'review') {
        await finishReview()
        expect(w.get(toolbar).text()).toContain('已选 1 条'); expect(w.find(reviewButton).exists()).toBe(false)
        await finishMark()
      } else {
        await finishMark()
        expect(w.get(toolbar).text()).toContain('已选 1 条'); expect(w.find(markButton).exists()).toBe(false)
        await finishReview()
      }
      expect(w.find(toolbar).exists()).toBe(false)
      expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    } finally { window.getSelection()?.removeAllRanges(); w.unmount() }
  })

  it('keeps changed Huakang A external purchases in their original reconfirmation with evidence and a reason', async () => {
    const prior = pendingScheduleFixture('SC-EXTERNAL-A', 4, { quantity: 7000, manual_ordered: true })
    const current = { ...prior, quantity: 4920 }
    mockReceiptWorkspace([])
    const batch = mockWeeklySchedule([current]); batch.factory_id = 'huakang-a'
    cartonApiMock.listScheduleOrderMarks.mockResolvedValue({
      [current.schedule_identity!]: { marked: true, demand_snapshot: scheduleDemandSnapshot(prior),
        decision: { batch_id: batch.id, confirmed: true, order_id: '', changes: ['数量'] } },
    })
    cartonApiMock.setScheduleOrderMark.mockResolvedValue({ identity: current.schedule_identity, marked: true, demand_snapshot: scheduleDemandSnapshot(current) })
    const w = await mountWeeklyBatch({}, 'huakang-a')
    try {
      expect(w.get('[aria-label="选择排期 SC-EXTERNAL-A ITEM-SCHEDULE"]').attributes('disabled')).toBeDefined()
      await w.get('[aria-label="重新确认已下单 SC-EXTERNAL-A ITEM-SCHEDULE"]').trigger('click')
      expect(w.get('[role="dialog"]').text()).toContain('7000 → 4920')
      expect(w.find('[aria-label="复核后改为待下单"]').exists()).toBe(true)
      await w.get('[aria-label="排期下单复核理由"]').setValue('已与供应商复核新数量')
      await w.get('[aria-label="确认复核排期已下单"]').trigger('click'); await flushPromises()
      expect(cartonApiMock.setScheduleOrderMark).toHaveBeenCalledWith('huakang-a', batch.id, 'ITEM表', 4, true, '已与供应商复核新数量')
      expect(cartonApiMock.setScheduleOrderMarks).not.toHaveBeenCalled()
      expect(cartonApiMock.reviewScheduleChanges).not.toHaveBeenCalled()
    } finally { w.unmount() }
  })

  it('opens read-only Huakang A candidates even for one ambiguous order and keeps cancellation independent', async () => {
    const rows = [pendingScheduleFixture('SC-MAYBE-A', 4), pendingScheduleFixture('SC-MARKED-MAYBE-A', 5, { manual_ordered: true })]
    const candidate = { ...orderFixture('CT-CANDIDATE-A', businessDateOffset(7), 'COMPLETED'), factory_id: 'huakang-a' }
    mockReceiptWorkspace([candidate]); cartonApiMock.scheduleOrders.mockResolvedValue([candidate])
    cartonApiMock.selectedOrders.mockResolvedValue([candidate])
    cartonApiMock.orderScheduleChanges.mockResolvedValue({ items: [] })
    const batch = mockWeeklySchedule(rows); batch.factory_id = 'huakang-a'
    cartonApiMock.listScheduleOrderMarks.mockResolvedValue(Object.fromEntries(rows.map(row => [
      row.schedule_identity, { marked: Boolean(row.manual_ordered), matching_order_ids: [], ambiguous_order_ids: [candidate.id] },
    ])))
    cartonApiMock.setScheduleOrderMark.mockResolvedValue({ identity: rows[1]!.schedule_identity, marked: false })
    const w = await mountWeeklyBatch({}, 'huakang-a')
    try {
      await w.get('[aria-label="全部排期"]').trigger('click')
      for (const row of rows) expect(w.get('[aria-label="选择排期 ' + row.contract_no + ' ITEM-SCHEDULE"]').attributes('disabled')).toBeDefined()
      await w.get('[aria-label="先核对候选订单 SC-MAYBE-A ITEM-SCHEDULE"]').trigger('click')
      expect(w.get('[role="dialog"]').text()).toContain(candidate.order_no)
      expect(w.find('[aria-label="排期多选下单标记"]').exists()).toBe(false)
      expect(cartonApiMock.createOrder).not.toHaveBeenCalled(); expect(cartonApiMock.setScheduleOrderMark).not.toHaveBeenCalled()
      expect(w.get('[role="dialog"]').text()).toContain('PO-SC-MAYBE-A')
      await w.get('[aria-label="查看候选订单 CT-CANDIDATE-A 明细"]').trigger('click'); await flushPromises()
      expect(cartonApiMock.selectedOrders).toHaveBeenCalledWith('huakang-a', [candidate.order_no])
      await w.get('button[aria-label="关闭订单明细"]').trigger('click')
      await w.get('[aria-label="取消已下单标记 SC-MARKED-MAYBE-A ITEM-SCHEDULE"]').trigger('click'); await flushPromises()
      expect(cartonApiMock.setScheduleOrderMark).toHaveBeenCalledWith('huakang-a', batch.id, 'ITEM表', 5, false)
    } finally { w.unmount() }
  })

  it('opens the existing Huakang A confirmation entry without acknowledging or editing the pending order, while the completed row stays in history', async () => {
    const open = pendingScheduleFixture('SC-OPEN-A', 5)
    const finished = pendingScheduleFixture('SC-CLOSED-A', 6)
    const orderFor = (row: CartonImportPreviewRow, status: string) => ({
      ...orderFixture('CT-' + row.contract_no!, '2026-12-06', status), factory_id: 'huakang-a',
      contract_no: row.contract_no!, customer_po: row.source_reference!, item_no: row.item_no!,
    })
    const placed = orderFor(open, 'PENDING_SUPPLIER')
    const closed = orderFor(finished, 'COMPLETED')
    mockReceiptWorkspace([placed, closed])
    cartonApiMock.scheduleOrders.mockResolvedValue([closed])
    const batch = mockWeeklySchedule([open, finished])
    batch.factory_id = 'huakang-a'
    cartonApiMock.listScheduleOrderMarks.mockResolvedValue({
      [open.schedule_identity!]: { marked: false, matching_order_ids: [], explicit_order_ids: [],
        decision: { batch_id: batch.id, order_id: placed.id, changes: ['验货日期'], confirmed: true,
          review_fingerprint: 'a'.repeat(64), review_fields: [{ field: '验货日期', before: '2026-12-09', after: '2026-12-05' }],
          inspection_review: { fingerprint: 'e'.repeat(64), direction: 'EARLIER', previous_inspection: '2026-12-09', inspection: '2026-12-05',
            required_arrival: '2026-12-02', planned_arrival: '2026-12-06', late_days: 4, rush: false,
            remaining_lines: [{ packaging_type: '外箱', unit: '个', remaining_quantity: '12' }], order_no: placed.order_no, order_revision: 1 } } },
      [finished.schedule_identity!]: { marked: false, matching_order_ids: [closed.id], explicit_order_ids: [closed.id],
        decision: { batch_id: batch.id, order_id: closed.id, changes: [], confirmed: true } },
    })
    const w = await mountWeeklyBatch({}, 'huakang-a')
    try {
      await w.get('[aria-label="当前需处理"]').trigger('click')
      expect(w.get('table.weekly-schedule-table').text()).not.toContain('SC-CLOSED-A')
      await findButton(w, '确认已核对').trigger('click'); await flushPromises()
      expect(w.text()).toContain('外箱 12 个')
      expect(w.text()).toContain('按原定到仓日会晚 4 天')
      expect(cartonApiMock.reviewScheduleChange).not.toHaveBeenCalled()
      await findButton(w, '保存核对结果').trigger('click'); await flushPromises()
      expect(cartonApiMock.reviewScheduleChanges).toHaveBeenCalledWith('huakang-a', [{
        batch_id: batch.id, source_sheet: 'ITEM表', source_row: 5, expected_fingerprint: 'a'.repeat(64),
        inspection_action: { order_no: placed.order_no, expected_revision: 1, expected_fingerprint: 'e'.repeat(64) },
      }])
      await w.get('[aria-label="已下单 / 历史"]').trigger('click')
      expect(w.get('table.weekly-schedule-table').text()).toContain('SC-CLOSED-A')
    } finally { w.unmount() }
  })

  it('shows effective manual demand after a withdrawal and clears the change immediately on reconfirmation', async () => {
    mockReceiptWorkspace([])
    const before = pendingScheduleFixture('SC-REVIEW', 4, { quantity: 360, carton_rule: '6' })
    const current = { ...before, quantity: 408, carton_rule: '12', inspection_window: 'TBD', manual_ordered: true }
    const batch = mockWeeklySchedule([current])
    cartonApiMock.listScheduleOrderMarks.mockResolvedValue({ [current.schedule_identity!]: {
      marked: true, actor: '仓管', updated_at: '', demand_snapshot: scheduleDemandSnapshot({ ...before, quantity: 720 }),
      effective_snapshot: scheduleDemandSnapshot(before), decision: { changes: ['数量', '装箱'], batch_id: batch.id, order_id: '', confirmed: true } } })
    cartonApiMock.setScheduleOrderMark.mockResolvedValue({ identity: current.schedule_identity, marked: true, demand_snapshot: scheduleDemandSnapshot(current) })
    const wrapper = await mountWeeklyBatch()
    expect(wrapper.get('table.weekly-schedule-table').text()).toContain('排期有新变动待核')
    await wrapper.get('[aria-label="重新确认已下单 SC-REVIEW ITEM-SCHEDULE"]').trigger('click'); await flushPromises()
    expect(wrapper.text()).toContain('产品数量：360 → 408')
    expect(wrapper.text()).toContain('装箱：6 → 12')
    expect(wrapper.text()).not.toContain('产品数量：720')
    expect(wrapper.text()).not.toContain('验货日期：')
    expect(wrapper.get('[aria-label="确认复核排期已下单"]').attributes('disabled')).toBeUndefined()
    expect(cartonApiMock.setScheduleOrderMark).not.toHaveBeenCalled()
    await wrapper.get('[aria-label="排期下单复核理由"]').setValue('供应商已确认新增需求')
    await wrapper.get('[aria-label="确认复核排期已下单"]').trigger('click'); await flushPromises()
    expect(cartonApiMock.setScheduleOrderMark).toHaveBeenCalledWith('huaxing', batch.id, 'ITEM表', 4, true, '供应商已确认新增需求')
    expect(wrapper.find('[aria-label="重新确认已下单 SC-REVIEW ITEM-SCHEDULE"]').exists()).toBe(false)
    await wrapper.get('[aria-label="已下单 / 历史"]').trigger('click')
    expect(wrapper.get('[aria-label="取消已下单标记 SC-REVIEW ITEM-SCHEDULE"]').text()).toContain('已下单')
    expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('does not reuse a linked order whose PO conflicts with the fallback source PO', async () => {
    const placed = { ...orderFixture('CT-PO-A', businessDateOffset(5), 'PENDING_SUPPLIER'),
      contract_no: 'SC-PO-FALLBACK', item_no: 'ITEM-SCHEDULE', customer_po: 'PO-A' }
    mockReceiptWorkspace([placed])
    const current = pendingScheduleFixture('SC-PO-FALLBACK', 4, { source_reference: '', customer_po: 'PO-B', order_id: placed.id })
    mockWeeklySchedule([current])
    cartonApiMock.listScheduleOrderMarks.mockResolvedValue({ [current.schedule_identity!]: { marked: false, actor: '', updated_at: '', order_ids: [placed.id] } })
    const wrapper = await mountWeeklyBatch()
    const button = wrapper.get('[data-schedule-action="SC-PO-FALLBACK ITEM-SCHEDULE"]')
    expect(button.text()).toBe('按此下单')
    await button.trigger('click'); await flushPromises()
    expect(wrapper.get<HTMLInputElement>('[aria-label="客户 PO"]').element.value).toBe('PO-B')
    expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it.each([false, true])('consumes current PO-less proof and keeps ambiguity safe: %s', async ambiguous => {
    const source = pendingScheduleFixture('SC-NO-PO-PROOF', 4, { match_basis: 'CONTRACT_ITEM_QUANTITY_PACKING',
      match_status: 'AMBIGUOUS', procurement_state: 'REVIEW', order_id: 'OLD-SNAPSHOT' })
    const placed = { ...orderFixture('CT-NO-PO-PROOF', businessDateOffset(5), 'CONFIRMED'),
      contract_no: source.contract_no!, item_no: source.item_no!, customer_po: '', product_order_quantity: '240',
      schedule_quantity_matches: [{ version: 1 as const, basis: 'CONTRACT_ITEM_QUANTITY_PACKING' as const,
        factory_id: 'huaxing', customer_code: 'dickie', contract_no: 'sc-no-po-proof', item_no: 'item-schedule',
        schedule_identity: source.schedule_identity!, source_identity: 'CURRENT-BUSINESS', source_batch_id: 'BATCH-ORDER-ACTIONS',
        source_sheet: 'ITEM表', source_row: 4, quantity: '240', carton_rule: '0/12', ambiguous, reason: '当前证明' }] }
    mockReceiptWorkspace([placed]); mockWeeklySchedule([source])
    const wrapper = await mountWeeklyBatch()
    const action = wrapper.get('[data-schedule-action="SC-NO-PO-PROOF ITEM-SCHEDULE"]')
    if (ambiguous) {
      expect(action.text()).toBe('先核对候选订单')
      expect(action.attributes('disabled')).toBeDefined()
      expect(wrapper.text()).toContain('数量及装箱匹配待核对')
      expect(wrapper.find('[aria-label="发送排期订单 SC-NO-PO-PROOF 给供应商"]').exists()).toBe(false)
    } else {
      expect(action.text()).toBe('查看订单')
      expect(action.attributes('aria-label')).toBe('查看订单 SC-NO-PO-PROOF ITEM-SCHEDULE')
      expect(wrapper.text()).toContain('已建单 · 待确认')
      expect(wrapper.get('[aria-label="发送排期订单 SC-NO-PO-PROOF 给供应商"]').attributes('disabled')).toBeUndefined()
      await action.trigger('click'); await flushPromises()
      expect(wrapper.get('[data-testid="order-detail-overlay"]').text()).toContain('CT-NO-PO-PROOF')
    }
    expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('opens schedule placement from loaded details when history contains only summaries', async () => {
    mockReceiptWorkspace([])
    const source = pendingScheduleFixture('SC-SUMMARY-DETAIL', 5)
    const batch = mockWeeklySchedule([source])
    const summary = { ...batch, detail_loaded: false, parse_summary: { ...batch.parse_summary, rows: [] } }
    cartonApiMock.listImportsPage.mockImplementation(async (_factory: string, filters: { types?: string[] } = {}) => {
      const weekly = (filters.types ?? []).includes('WEEKLY_SCHEDULE')
      return { items: weekly ? [summary] : [], total: weekly ? 1 : 0 }
    })
    cartonApiMock.importDetail.mockResolvedValue(batch)
    const wrapper = await mountWeeklyBatch()
    expect(cartonApiMock.importDetail).toHaveBeenCalledWith('huaxing', batch.id)
    const action = wrapper.get('[data-schedule-action="SC-SUMMARY-DETAIL ITEM-SCHEDULE"]')
    expect(action.attributes('disabled')).toBeUndefined()
    await action.trigger('click'); await flushPromises()
    const form = wrapper.get('[data-testid="order-form-overlay"] form')
    expect(form.get<HTMLInputElement>('[aria-label="合同号"]').element.value).toBe(source.contract_no)
    expect(form.get<HTMLInputElement>('[aria-label="客户 PO"]').element.value).toBe(source.customer_po || '')
    expect(form.get<HTMLInputElement>('[aria-label="订单数量"]').element.value).toBe(String(source.quantity))
    expect(form.text()).toContain('ITEM表 第 5 行')
    expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('disables schedule sending as soon as combined evidence fails while details are still reading', async () => {
    const order = { ...orderFixture('SEND-SCHEDULE', businessDateOffset(3)), item_no: 'ITEM-SCHEDULE', customer_po: 'PO-SC-SEND-SCHEDULE' }
    mockReceiptWorkspace([order])
    const batch = mockWeeklySchedule([pendingScheduleFixture(order.contract_no, 4, { order_id: order.id })])
    const wrapper = await mountWeeklyBatch()
    let finish!: (result: CartonImportBatchResponse) => void
    try {
      await flushPromises()
      await wrapper.get('[aria-label="全部排期"]').trigger('click')
      const send = '[aria-label="发送排期订单 SC-SEND-SCHEDULE 给供应商"]'
      expect(wrapper.find(send).exists()).toBe(true)
      cartonApiMock.listImportsPage.mockResolvedValueOnce({ items: [{ ...batch, detail_loaded: false }], total: 1 })
      cartonApiMock.scheduleEvidence.mockRejectedValueOnce(new Error('排期关联读取超时'))
      cartonApiMock.importDetail.mockReturnValueOnce(new Promise(resolve => { finish = resolve }))
      await findButton(wrapper, '刷新').trigger('click')
      await flushPromises()
      expect(cartonApiMock.importDetail).toHaveBeenCalledWith('huaxing', batch.id)
      expect(wrapper.text()).toContain('SC-SEND-SCHEDULE')
      expect(wrapper.find(send).exists()).toBe(false)
      finish(batch)
      await flushPromises()
      expect(wrapper.text()).toContain('排期关联读取超时')
      expect(wrapper.text()).toContain('未连接 · 只读预览')
    } finally { wrapper.unmount() }
  })

  it('falls back to the requested import detail when combined evidence contains a different batch', async () => {
    mockReceiptWorkspace([])
    const batch = mockWeeklySchedule([pendingScheduleFixture('SC-CURRENT-ONLY', 4)])
    cartonApiMock.listImportsPage.mockImplementation(async (_factory: string, filters: { types?: string[] } = {}) =>
      filters.types?.includes('WEEKLY_SCHEDULE') ? { items: [{ ...batch, detail_loaded: false }], total: 1 } : { items: [], total: 0 })
    cartonApiMock.scheduleEvidence.mockResolvedValue({ orders: [], marks: {}, batch: { ...batch, id: 'OTHER-BATCH' } })
    cartonApiMock.importDetail.mockResolvedValue(batch)
    const wrapper = await mountWeeklyBatch()
    try {
      cartonApiMock.importDetail.mockClear()
      await findButton(wrapper, '刷新').trigger('click'); await flushPromises()
      expect(cartonApiMock.scheduleEvidence).toHaveBeenCalledWith('huaxing', batch.id)
      expect(cartonApiMock.importDetail).toHaveBeenCalledWith('huaxing', batch.id)
      expect(wrapper.text()).toContain('SC-CURRENT-ONLY')
    } finally { wrapper.unmount() }
  })

  it('loads mark coordinates for the visible page and refreshes them after paging', async () => {
    mockReceiptWorkspace([])
    const rows = Array.from({ length: 51 }, (_, index) => pendingScheduleFixture('SC-MARK-' + String(index).padStart(2, '0'), index + 4))
    const batch = mockWeeklySchedule(rows)
    cartonApiMock.listImportsPage.mockImplementation(async (_factory: string, filters: { types?: string[] } = {}) =>
      filters.types?.includes('WEEKLY_SCHEDULE') ? { items: [{ ...batch, detail_loaded: false }], total: 1 } : { items: [], total: 0 })
    cartonApiMock.scheduleEvidence.mockResolvedValue({ orders: [], marks: {}, batch })
    const wrapper = await mountWeeklyBatch()
    expect(cartonApiMock.importDetail).toHaveBeenCalledWith('huaxing', batch.id)
    expect(cartonApiMock.scheduleEvidence).toHaveBeenCalledWith('huaxing', undefined)
    expect(scheduleMarksApiMock.get.mock.lastCall?.[3]).toHaveLength(50)
    const first = scheduleMarksApiMock.get.mock.lastCall?.[3]
    await wrapper.get('[aria-label="排期下一页"]').trigger('click')
    await flushPromises()
    const second = scheduleMarksApiMock.get.mock.lastCall?.[3]
    expect(second).toHaveLength(1)
    expect(first).not.toContainEqual(second[0])
    wrapper.unmount()
  })

  it.each(['MISSING', 'REVIEW', 'ERROR'])('shows %s carton-mark hints without blocking ordering', async status => {
    mockReceiptWorkspace([])
    mockWeeklySchedule([pendingScheduleFixture('SC-MARK-HINT', 4)])
    if (status === 'ERROR') scheduleMarksApiMock.get.mockRejectedValue(new Error('箱唛连接失败'))
    else scheduleMarksApiMock.get.mockImplementation(async (factory_id: string, batch_id: string) => ({ factory_id, batch_id,
      rows: [{ source_sheet: 'ITEM表', source_row: 4, status, asset_ids: [] }], assets: [] }))
    const wrapper = await mountWeeklyBatch()
    expect(wrapper.get('[aria-label="排期箱唛状态 SC-MARK-HINT ITEM-SCHEDULE"]').text()).toContain(
      status === 'MISSING' ? '暂无已确认箱唛' : status === 'REVIEW' ? '关联待核' : '读取失败')
    expect(wrapper.get('[data-schedule-action="SC-MARK-HINT ITEM-SCHEDULE"]').attributes('disabled')).toBeUndefined()
    const rules = wrapper.get('button[aria-controls="carton-schedule-rules"]')
    expect(rules.attributes('aria-expanded')).toBe('false')
    await rules.trigger('click')
    expect(rules.attributes('aria-expanded')).toBe('true')
    expect(wrapper.get('[aria-label="排期箱唛提示"]').text()).toContain('没有已确认箱唛也可下单')
    wrapper.unmount()
  })

  it('opens uploaded pre-order carton marks as exact read-only originals', async () => {
    mockReceiptWorkspace([])
    mockWeeklySchedule([pendingScheduleFixture('SC-MARK-HINT', 4)])
    scheduleMarksApiMock.get.mockImplementation(async (factory_id: string, batch_id: string) => ({ factory_id, batch_id,
      rows: [{ source_sheet: 'ITEM表', source_row: 4, source_fingerprint: 'a'.repeat(64), status: 'UPLOADED', asset_ids: ['FILE-1'] }],
      assets: [{ id: 'FILE-1', file_name: '箱唛原件.pdf', usage_status: 'READY' }] }))
    const wrapper = await mountWeeklyBatch()
    expect(wrapper.get('[aria-label="查看排期箱唛 SC-MARK-HINT ITEM-SCHEDULE"]').text()).toContain('已确认（1）')
    await wrapper.get('[aria-label="查看排期箱唛 SC-MARK-HINT ITEM-SCHEDULE"]').trigger('click'); await flushPromises()
    expect(wrapper.getComponent(CartonQuickAssetLibrary).props()).toMatchObject({ factoryId: 'huaxing', documentContext: {source: 'SCHEDULE', sheet: 'ITEM表', row: 4, fingerprint: 'a'.repeat(64)}, readOnly: true })
    expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('does not fetch carton-mark data for a schedule reader without mark permission', async () => {
    mockReceiptWorkspace([])
    mockWeeklySchedule([pendingScheduleFixture('SC-MARK-HINT', 4)])
    authStoreMock.can.mockImplementation((permission: string) => permission !== 'carton_mark:read')
    const wrapper = await mountWeeklyBatch()
    expect(scheduleMarksApiMock.get).not.toHaveBeenCalled()
    expect(wrapper.get('[aria-label="排期箱唛状态 SC-MARK-HINT ITEM-SCHEDULE"]').text()).toContain('无查看权限')
    expect(wrapper.get('[data-schedule-action="SC-MARK-HINT ITEM-SCHEDULE"]').attributes('disabled')).toBeUndefined()
    wrapper.unmount()
  })

  it('refreshes v1 hints on focus without schedule upload buttons and opens exact read-only originals', async () => {
    mockReceiptWorkspace([])
    mockWeeklySchedule([pendingScheduleFixture('SC-QUICK-HINT', 4)])
    authStoreMock.can.mockImplementation((permission: string) => permission !== 'carton_mark:read')
    const access = vi.spyOn(quickAccess, 'canQuickAsset').mockImplementation((_auth, factory, department, action) => factory === 'huaxing' && department === 'pmc-warehouse' && action === 'read')
    scheduleMarksApiMock.get.mockImplementation(async (factory_id: string, batch_id: string) => ({ factory_id, batch_id, source_policy: 'ASSET_V1',
      rows: [{ source_sheet: 'ITEM表', source_row: 4, status: 'MISSING', asset_ids: [] }], assets: [] }))
    const wrapper = await mountWeeklyBatch({ CartonQuickAssetLibrary: true })
    try {
      await flushPromises()
      for (const label of ['快速上传', '上传箱唛资料', '刷新箱唛状态']) expect(wrapper.findAll('button').some(button => button.text() === label)).toBe(false)
      const previousReads = scheduleMarksApiMock.get.mock.calls.length
      scheduleMarksApiMock.get.mockImplementation(async (factory_id: string, batch_id: string) => ({ factory_id, batch_id, source_policy: 'ASSET_V1',
        rows: [{ source_sheet: 'ITEM表', source_row: 4, source_fingerprint: 'a'.repeat(64), status: 'UPLOADED', status_label: '待确认（1）', asset_ids: ['QUICK-1'] }],
        assets: [{ id: 'QUICK-1', file_name: '快速资料.pdf', usage_status: 'PENDING' }] }))
      window.dispatchEvent(new Event('focus')); await flushPromises()
      expect(scheduleMarksApiMock.get.mock.calls.length).toBeGreaterThan(previousReads)
      const preview = wrapper.get('[aria-label="查看排期箱唛 SC-QUICK-HINT ITEM-SCHEDULE"]')
      expect(preview.text()).toContain('箱唛')
      expect(preview.text()).toContain('待确认（1）')
      await preview.trigger('click'); await flushPromises()
      expect(wrapper.getComponent(CartonQuickAssetLibrary).props()).toMatchObject({ factoryId: 'huaxing', documentContext: {source: 'SCHEDULE', sheet: 'ITEM表', row: 4, fingerprint: 'a'.repeat(64)}, readOnly: true })
      expect(wrapper.get('[data-schedule-action="SC-QUICK-HINT ITEM-SCHEDULE"]').attributes('disabled')).toBeUndefined()
      expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    } finally { wrapper.unmount(); access.mockRestore() }
  })

  it('refreshes schedule hints when returning from the document library without a manual refresh button', async () => {
    mockReceiptWorkspace([])
    mockWeeklySchedule([pendingScheduleFixture('SC-MARK-HINT', 4)])
    scheduleMarksApiMock.get.mockImplementation(async (factory_id: string, batch_id: string) => ({ factory_id, batch_id,
      rows: [{ source_sheet: 'ITEM表', source_row: 4, status: 'MISSING', asset_ids: [] }], assets: [] }))
    const wrapper = await mountWeeklyBatch()
    try {
      expect(wrapper.findAll('button').some(button => button.text() === '刷新箱唛状态')).toBe(false)
      routeState.query.tab = 'carton-marks'; await flushPromises()
      scheduleMarksApiMock.get.mockImplementation(async (factory_id: string, batch_id: string) => ({ factory_id, batch_id,
        rows: [{ source_sheet: 'ITEM表', source_row: 4, source_fingerprint: 'a'.repeat(64), status: 'UPLOADED', asset_ids: ['NEW'] }], assets: [] }))
      routeState.query.tab = 'weekly-check'; await flushPromises()
      expect(wrapper.get('[aria-label="查看排期箱唛 SC-MARK-HINT ITEM-SCHEDULE"]').text()).toContain('已确认（1）')
      expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    } finally { wrapper.unmount() }
  })

  it.each(['正单', '加单', '改单'])('prefills a %s order from schedule information and reuses the saved draft instead of placing it twice', async (orderType) => {
    mockReceiptWorkspace([])
    cartonApiMock.scheduleOrders.mockImplementation(async () => {
      const saved = cartonApiMock.createOrder.mock.results.at(-1)
      return saved?.type === 'return' ? [await saved.value] : []
    })
    const source = pendingScheduleFixture('SC-SCHEDULE-NEW', 4, { order_type: orderType,
      split_source: 'SC-ORIGINAL', source_item_no: '10218840069' })
    mockWeeklySchedule([source])
    const dialogs = Object.fromEntries(['DialogRoot', 'DialogOverlay', 'DialogContent', 'DialogTitle', 'DialogDescription', 'DialogClose']
      .map(name => [name, { template: '<div><slot /></div>' }]))
    const wrapper = await mountWeeklyBatch({ ...dialogs, Teleport: true })
    await wrapper.get('[data-schedule-action="SC-SCHEDULE-NEW ITEM-SCHEDULE"]').trigger('click')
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
    expect(wrapper.get('[aria-label="本次采购风险排期"]').text()).toContain('核查母单')
    expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    await findButton(wrapper, '核对后仍然创建').trigger('click')
    await flushPromises()
    expect(cartonApiMock.createOrder).toHaveBeenCalledWith(expect.objectContaining({ status: 'CONFIRMED',
      schedule_source: { batch_id: 'BATCH-ORDER-ACTIONS', source_sheet: 'ITEM表', source_row: 4 },
      contract_no: 'SC-SCHEDULE-NEW', customer_po: source.customer_po, item_no: source.item_no,
      customer_code: 'DICKIE', product_order_quantity: 240, customer_due_date: businessDateOffset(12),
      lines: [expect.objectContaining({ packaging_type: '外箱', specification: '18*12.5*17.25', usage_quantity: 12 })] }))
    expect(wrapper.find('[data-testid="order-form-overlay"]').exists()).toBe(false)
    expect(wrapper.text()).toContain('已建单 · 待确认')
    expect(wrapper.get('[data-schedule-action="SC-SCHEDULE-NEW ITEM-SCHEDULE"]').text()).toBe('查看订单')
    cartonApiMock.selectedOrders.mockResolvedValue([await cartonApiMock.createOrder.mock.results[0]!.value])
    await wrapper.get('[data-schedule-action="SC-SCHEDULE-NEW ITEM-SCHEDULE"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('[data-testid="order-detail-overlay"]').exists()).toBe(true)
    expect(wrapper.get('[data-testid="order-detail-overlay"]').text().includes('业务排期订单类型：加单')).toBe(orderType === '加单')
    expect(cartonApiMock.createOrder).toHaveBeenCalledTimes(1)
    expect(cartonApiMock.setScheduleOrderMarks).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('remembers the source order after choosing a differently named carton customer and reloading', async () => {
    mockReceiptWorkspace([])
    cartonApiMock.scheduleOrders.mockImplementation(async () => {
      const saved = cartonApiMock.createOrder.mock.results.at(-1)
      return saved?.type === 'return' ? [await saved.value] : []
    })
    const source = pendingScheduleFixture('SC-CUSTOMER-CHOICE', 4, {
      schedule_customer_code: undefined, schedule_customer_name: undefined,
      customer_code: '', customer_name: 'ABU ISSA', source_customer_name: 'ABU ISSA',
    })
    mockWeeklySchedule([source])
    const wrapper = await mountWeeklyBatch()
    await wrapper.get('[data-schedule-action="SC-CUSTOMER-CHOICE ITEM-SCHEDULE"]').trigger('click')
    const form = wrapper.get('[data-testid="order-form-overlay"] form')
    expect(form.get<HTMLInputElement>('[aria-label="订单客户"]').element.value).toBe('')
    await form.get('[aria-label="订单客户"]').trigger('focus')
    await wrapper.get('[aria-label="选择客户 Dickie"]').trigger('click')
    await form.get('input[aria-label="纸质 1"]').setValue('A33+B')
    await form.get('input[aria-label="规格 1"]').setValue('18*12.5*17.25')
    await form.trigger('submit'); await flushPromises()
    expect(cartonApiMock.createOrder, form.text()).toHaveBeenCalledTimes(1)
    expect(wrapper.get('[data-schedule-action="SC-CUSTOMER-CHOICE ITEM-SCHEDULE"]').text()).toBe('查看订单')
    const saved = await cartonApiMock.createOrder.mock.results[0]!.value
    wrapper.unmount()
    cartonApiMock.listOrders.mockResolvedValue([saved])
    cartonApiMock.listScheduleOrderMarks.mockResolvedValue({
      [source.schedule_identity!]: { marked: false, actor: '', updated_at: '', order_ids: [saved.id] },
    })
    const reloaded = await mountWeeklyBatch()
    expect(reloaded.get('[data-schedule-action="SC-CUSTOMER-CHOICE ITEM-SCHEDULE"]').text()).toBe('查看订单')
    await reloaded.get('[data-schedule-action="SC-CUSTOMER-CHOICE ITEM-SCHEDULE"]').trigger('click')
    expect(reloaded.find('[data-testid="order-detail-overlay"]').exists()).toBe(true)
    expect(cartonApiMock.createOrder).toHaveBeenCalledTimes(1)
    expect(cartonApiMock.setScheduleOrderMarks).not.toHaveBeenCalled()
    reloaded.unmount()
  })

  it('discards a late bulk mark response after changing factory', async () => {
    mockReceiptWorkspace([])
    const source = pendingScheduleFixture('SC-LATE-MARK')
    const batch = mockWeeklySchedule([source])
    const otherBatch = { ...batch, id: 'BATCH-HUADENG', factory_id: 'huadeng',
      parse_summary: { ...batch.parse_summary, rows: [pendingScheduleFixture('SC-HUADENG-MARK')] } }
    cartonApiMock.listImports.mockImplementation(async (factory: string, type: string) =>
      type === 'WEEKLY_SCHEDULE' ? [factory === 'huadeng' ? otherBatch : batch] : [])
    let resolveMark!: (result: { items: Array<{ identity: string; marked: boolean }>; changed_count: number }) => void
    cartonApiMock.setScheduleOrderMarks.mockImplementation(() => new Promise(resolve => { resolveMark = resolve }))
    const wrapper = await mountWeeklyBatch()
    await wrapper.get('[aria-label="选择排期 SC-LATE-MARK ITEM-SCHEDULE"]').setValue(true)
    await wrapper.get('[aria-label="批量标记排期已下单"]').trigger('click')
    routeState.query.factory = 'huadeng'; await flushPromises()
    resolveMark({ items: [{ identity: source.schedule_identity!, marked: true }], changed_count: 1 })
    await flushPromises()
    expect(wrapper.text()).not.toContain('已标记 1 条业务排期')
    expect(wrapper.get('[aria-label="统一业务模板核对摘要"]').text()).toContain('已下单 0')
    expect(wrapper.get('[aria-label="排期多选下单标记"]').text()).toContain('已选 0 条')
    wrapper.unmount()
  })

  it('keeps uncertain source dates and packing visible without guessing order inputs', async () => {
    mockReceiptWorkspace([])
    mockWeeklySchedule([pendingScheduleFixture('SC-UNCERTAIN', 4, { customer_due_date: '',
      source_customer_due_date: '9/21-50% 9/30-100%', date_review_required: true, carton_rule: '0/12/1' })])
    const wrapper = await mountWeeklyBatch()
    await wrapper.get('[data-schedule-action="SC-UNCERTAIN ITEM-SCHEDULE"]').trigger('click')
    const form = wrapper.get('[data-testid="order-form-overlay"] form')
    expect(form.get<HTMLInputElement>('input[aria-label="客户交期"]').element.value).toBe('')
    expect(form.get<HTMLInputElement>('input[aria-label="每箱个数 1"]').element.value).toBe('')
    expect(form.text()).toContain('9/21-50% 9/30-100%')
    expect(form.get<HTMLTextAreaElement>('[aria-label="订单备注"]').element.value).toContain('原表装箱：0/12/1')
    await form.trigger('submit')
    expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    routeState.query.factory = 'huadeng'; await flushPromises()
    expect(wrapper.find('[data-testid="order-form-overlay"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it.each(['read-only', 'other-factory'])('blocks schedule marks and creation for %s access', async access => {
    authStoreMock.can.mockImplementation((permission: string, factory?: string) => permission === 'carton_procurement:read'
      || (access === 'other-factory' && factory === 'huadeng'))
    mockReceiptWorkspace([])
    mockWeeklySchedule([pendingScheduleFixture('SC-DENIED')])
    const wrapper = await mountWeeklyBatch()
    expect(wrapper.get('[aria-label="选择排期 SC-DENIED ITEM-SCHEDULE"]').attributes('disabled')).toBeDefined()
    expect(wrapper.get('[data-schedule-action="SC-DENIED ITEM-SCHEDULE"]').attributes('disabled')).toBeDefined()
    await wrapper.get('[data-schedule-action="SC-DENIED ITEM-SCHEDULE"]').trigger('click')
    expect(wrapper.find('[data-testid="order-form-overlay"]').exists()).toBe(false)
    expect(cartonApiMock.setScheduleOrderMarks).not.toHaveBeenCalled()
    expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('restores persisted weekly reconciliation results and exposes import history', async () => {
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

    const wrapper = await mountWeeklyBatch()
    await flushPromises()
    expect(wrapper.find('a[download="纸箱每周排期核对导入模板.xlsx"]').exists()).toBe(false)
    expect(wrapper.text()).toContain('按所选基础客户、合同号、货号和SO#/Reference')
    expect(wrapper.text()).toContain('下单的客户 PO 只取原表 P/O#:，不以 SO 代替')
    expect(wrapper.text()).toContain('SO 空白时用 P/O#:')
    expect(wrapper.text()).toContain('不按装箱数换算')
    expect(wrapper.findAll('button').some(button => button.text().trim() === '核对历史')).toBe(true)
    expect(wrapper.text()).toContain('每周排期-第32周.xlsx')
    expect(wrapper.text()).toContain('交期待确认')
    expect(wrapper.text()).not.toContain('疑似漏单')
    expect(wrapper.text()).toContain('SC-MISSING')
  })

  it('renders schedule pages of 50 rows from the lightweight order index', async () => {
    mockReceiptWorkspace([])
    mockWeeklySchedule(Array.from({ length: 101 }, (_, i) => pendingScheduleFixture(`LARGE-${i}`, i + 4)))
    const wrapper = await mountWeeklyBatch()
    expect(wrapper.findAll('.weekly-schedule-table tbody tr')).toHaveLength(50)
    expect(cartonApiMock.scheduleOrders).toHaveBeenCalledWith('huaxing')
    expect(cartonApiMock.listReceipts).not.toHaveBeenCalled()
    await wrapper.get('[aria-label="排期下一页"]').trigger('click')
    expect(wrapper.findAll('.weekly-schedule-table tbody tr')).toHaveLength(50)
    await wrapper.get('[aria-label="排期下一页"]').trigger('click')
    expect(wrapper.findAll('.weekly-schedule-table tbody tr')).toHaveLength(1)
    wrapper.unmount()
  })

  it('does not replace a newer schedule detail with an older response', async () => {
    const orders = ['DETAIL-A', 'DETAIL-B'].map(number => ({ ...orderFixture(number, businessDateOffset(3)),
      item_no: 'ITEM-SCHEDULE', customer_po: `PO-SC-${number}` }))
    mockReceiptWorkspace(orders)
    mockWeeklySchedule(orders.map((order, i) => pendingScheduleFixture(order.contract_no, i + 4,
      { order_id: order.id, match_status: 'MATCHED' })))
    let resolveA!: (rows: typeof orders) => void
    cartonApiMock.selectedOrders.mockImplementation((_factory: string, numbers: string[]) => numbers[0] === 'DETAIL-A'
      ? new Promise(resolve => { resolveA = resolve }) : Promise.resolve([orders[1]]))
    const wrapper = await mountWeeklyBatch()
    await wrapper.get('[data-schedule-action="SC-DETAIL-A ITEM-SCHEDULE"]').trigger('click')
    await wrapper.get('[data-schedule-action="SC-DETAIL-B ITEM-SCHEDULE"]').trigger('click'); await flushPromises()
    expect(wrapper.get('[data-testid="order-detail-overlay"]').text()).toContain('DETAIL-B')
    resolveA([orders[0]!]); await flushPromises()
    expect(wrapper.get('[data-testid="order-detail-overlay"]').text()).toContain('DETAIL-B')
    expect(wrapper.get('[data-testid="order-detail-overlay"]').text()).not.toContain('DETAIL-A')
    wrapper.unmount()
  })

  it('schedule supplier shortcut reads the linked order and opens confirmation without sending or changing pages', async () => {
    const order = { ...orderFixture('SEND-SCHEDULE', businessDateOffset(3)), item_no: 'ITEM-SCHEDULE', customer_po: 'PO-SC-SEND-SCHEDULE' }
    mockReceiptWorkspace([order])
    mockWeeklySchedule([pendingScheduleFixture(order.contract_no, 4, { order_id: order.id, match_status: 'MATCHED' })])
    const wrapper = await mountWeeklyBatch({ CartonOrderActionDialog: true, Teleport: true })
    try {
      await flushPromises()
      await wrapper.get('[aria-label="全部排期"]').trigger('click')
      routerReplaceMock.mockClear()
      await wrapper.get('[aria-label="发送排期订单 SC-SEND-SCHEDULE 给供应商"]').trigger('click')
      await flushPromises()
      expect(cartonApiMock.selectedOrders).toHaveBeenCalledWith('huaxing', ['SEND-SCHEDULE'])
      expect(wrapper.getComponent({ name: 'CartonOrderActionDialog' }).props('title')).toBe('发送订单 SEND-SCHEDULE 给供应商')
      expect(cartonApiMock.submitOrderToSupplier).not.toHaveBeenCalled()
      expect(cartonApiMock.bulkSubmitOrdersToSupplier).not.toHaveBeenCalled()
      expect(routeState.query.tab).toBe('weekly-check')
      expect(routerReplaceMock).not.toHaveBeenCalled()
      expect(wrapper.find('[data-testid="order-form-overlay"]').exists()).toBe(false)
    } finally { wrapper.unmount() }
  })

  it.each(['issued', 'ambiguous', 'permission'] as const)('schedule supplier shortcut is absent for %s orders', async reason => {
    const order = { ...orderFixture('SEND-SCHEDULE', businessDateOffset(3), reason === 'issued' ? 'PENDING_SUPPLIER' : 'CONFIRMED'), item_no: 'ITEM-SCHEDULE', customer_po: 'PO-SC-SEND-SCHEDULE' }
    mockReceiptWorkspace(reason === 'ambiguous' ? [order, { ...order, id: 'OTHER-SCHEDULE-ORDER', order_no: 'OTHER-SCHEDULE-ORDER' }] : [order])
    mockWeeklySchedule([pendingScheduleFixture(order.contract_no)])
    if (reason === 'permission') authStoreMock.can.mockImplementation((permission: string) => permission !== 'carton_procurement:order_write')
    const wrapper = await mountWeeklyBatch({ CartonOrderActionDialog: true, Teleport: true })
    try {
      await flushPromises()
      await wrapper.get('[aria-label="全部排期"]').trigger('click')
      expect(wrapper.get('table.weekly-schedule-table').text()).toContain('SC-SEND-SCHEDULE')
      expect(wrapper.find('[aria-label="发送排期订单 SC-SEND-SCHEDULE 给供应商"]').exists()).toBe(false)
      expect(cartonApiMock.submitOrderToSupplier).not.toHaveBeenCalled()
    } finally { wrapper.unmount() }
  })

  it.each(['read-error', 'issued', 'wrong-factory'] as const)('schedule supplier shortcut refuses a fresh %s response', async reason => {
    const order = { ...orderFixture('SEND-SCHEDULE', businessDateOffset(3)), item_no: 'ITEM-SCHEDULE', customer_po: 'PO-SC-SEND-SCHEDULE' }
    mockReceiptWorkspace([order])
    mockWeeklySchedule([pendingScheduleFixture(order.contract_no, 4, { order_id: order.id })])
    const wrapper = await mountWeeklyBatch({ CartonOrderActionDialog: true, Teleport: true })
    try {
      await flushPromises()
      await wrapper.get('[aria-label="全部排期"]').trigger('click')
      if (reason === 'read-error') cartonApiMock.selectedOrders.mockRejectedValueOnce(new Error('读取订单失败测试'))
      else cartonApiMock.selectedOrders.mockResolvedValueOnce([{ ...order, ...(reason === 'issued' ? { status: 'PENDING_SUPPLIER' } : { factory_id: 'huadeng' }) }])
      await wrapper.get('[aria-label="发送排期订单 SC-SEND-SCHEDULE 给供应商"]').trigger('click')
      await flushPromises()
      expect(wrapper.findComponent({ name: 'CartonOrderActionDialog' }).exists()).toBe(false)
      expect(wrapper.findComponent(CartonActionNotice).text()).toContain(reason === 'read-error' ? '读取订单失败测试' : '订单状态或权限已变化')
      expect(cartonApiMock.submitOrderToSupplier).not.toHaveBeenCalled()
      expect(routeState.query.tab).toBe('weekly-check')
    } finally { wrapper.unmount() }
  })

  it.each(['factory', 'viewer', 'permission', 'mode', 'customer-scope', 'leave-and-return'] as const)('schedule supplier shortcut discards an in-flight response after %s changes', async context => {
    const order = { ...orderFixture('SEND-SCHEDULE', businessDateOffset(3)), item_no: 'ITEM-SCHEDULE', customer_po: 'PO-SC-SEND-SCHEDULE' }
    mockReceiptWorkspace([order])
    mockWeeklySchedule([pendingScheduleFixture(order.contract_no, 4, { order_id: order.id })])
    const wrapper = await mountWeeklyBatch({ CartonOrderActionDialog: true, Teleport: true })
    let resolve!: (orders: typeof order[]) => void
    try {
      await flushPromises()
      await wrapper.get('[aria-label="全部排期"]').trigger('click')
      cartonApiMock.selectedOrders.mockReturnValueOnce(new Promise(done => { resolve = done }))
      await wrapper.get('[aria-label="发送排期订单 SC-SEND-SCHEDULE 给供应商"]').trigger('click')
      if (context === 'factory') routeState.query.factory = 'huadeng'
      else if (context === 'viewer') authStoreState.currentUser = { id: 'NEXT-SCHEDULE-USER', identity: { employment_epoch: 2 } }
      else if (context === 'mode') await findButton(wrapper, '下周查货提醒').trigger('click')
      else if (context === 'customer-scope') (wrapper.vm as unknown as { customerViewScope: 'OWN' | 'ALL' }).customerViewScope = 'ALL'
      else if (context === 'leave-and-return') {
        routeState.query.tab = 'orders'; await flushPromises()
        routeState.query.tab = 'weekly-check'; await flushPromises()
      }
      else {
        authStoreMock.can.mockImplementation((permission: string) => permission !== 'carton_procurement:order_write')
        authStoreState.authorizationVersion++
      }
      await flushPromises()
      resolve([order]); await flushPromises()
      expect(wrapper.findComponent({ name: 'CartonOrderActionDialog' }).exists()).toBe(false)
      expect(cartonApiMock.submitOrderToSupplier).not.toHaveBeenCalled()
      expect(cartonApiMock.bulkSubmitOrdersToSupplier).not.toHaveBeenCalled()
    } finally { wrapper.unmount() }
  })

  it('schedule supplier shortcut keeps a new request busy when an abandoned request finishes', async () => {
    const order = { ...orderFixture('SEND-SCHEDULE', businessDateOffset(3)), item_no: 'ITEM-SCHEDULE', customer_po: 'PO-SC-SEND-SCHEDULE' }
    mockReceiptWorkspace([order])
    mockWeeklySchedule([pendingScheduleFixture(order.contract_no, 4, { order_id: order.id })])
    const wrapper = await mountWeeklyBatch({ CartonOrderActionDialog: true, Teleport: true })
    let resolveOld!: (orders: typeof order[]) => void
    let resolveNew!: (orders: typeof order[]) => void
    const sendSelector = '[aria-label="发送排期订单 SC-SEND-SCHEDULE 给供应商"]'
    try {
      await flushPromises()
      await wrapper.get('[aria-label="全部排期"]').trigger('click')
      cartonApiMock.selectedOrders.mockReturnValueOnce(new Promise(done => { resolveOld = done }))
      await wrapper.get(sendSelector).trigger('click')
      routeState.query.tab = 'orders'; await flushPromises()
      routeState.query.tab = 'weekly-check'; await flushPromises()
      await wrapper.get('[aria-label="全部排期"]').trigger('click')
      expect(wrapper.get<HTMLButtonElement>(sendSelector).element.disabled).toBe(false)
      cartonApiMock.selectedOrders.mockReturnValueOnce(new Promise(done => { resolveNew = done }))
      await wrapper.get(sendSelector).trigger('click')
      resolveOld([order]); await flushPromises()
      expect(wrapper.findComponent({ name: 'CartonOrderActionDialog' }).exists()).toBe(false)
      expect(wrapper.get<HTMLButtonElement>(sendSelector).element.disabled).toBe(true)
      expect(wrapper.get(sendSelector).text()).toContain('正在读取')
      resolveNew([order]); await flushPromises()
      expect(wrapper.getComponent({ name: 'CartonOrderActionDialog' }).props('title')).toBe('发送订单 SEND-SCHEDULE 给供应商')
      expect(cartonApiMock.submitOrderToSupplier).not.toHaveBeenCalled()
      expect(cartonApiMock.bulkSubmitOrdersToSupplier).not.toHaveBeenCalled()
    } finally { wrapper.unmount() }
  })
})
