import {
  setupCartonWorkspace, routeState, authStoreMock, authStoreState, scheduleMarksApiMock, cartonApiMock, mountView, findButton, businessDateOffset,
  orderFixture, mockReceiptWorkspace, pendingScheduleFixture, mockWeeklySchedule, summaryRow, summaryPage,
} from './cartonProcurementHarness'
import { defineComponent } from 'vue'
import { flushPromises } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import type { CartonImportBatchResponse } from '@/api/cartonProcurement'
import CartonQuickAssetLibrary from '@/components/CartonQuickAssetLibrary.vue'
import { readScheduleSource, readScheduleSummary } from '@/features/carton-procurement/scheduleSummary'

describe('Effective weekly schedule workspace', () => {
  setupCartonWorkspace()

  it.each([
    { paused: true, withMother: true },
    { paused: true, withMother: false },
    { paused: false, withMother: true },
    { paused: false, withMother: false },
  ])('submits a changed row once with the matching purchase risks (paused $paused, mother $withMother)', async ({ paused, withMother }) => {
    mockReceiptWorkspace([])
    cartonApiMock.createOrder.mockClear()
    const source = pendingScheduleFixture('RL-500-2', 8, {
      schedule_change: 'MODIFIED', customer_due_date: businessDateOffset(15),
      note: ['验货改期', paused ? '客户暂停' : '', withMother ? 'RL-500-1拆单' : ''].filter(Boolean).join('；'),
      ...(withMother ? { split_source: 'RL-500-1' } : {}),
    })
    const summary = await import('@/features/carton-procurement/scheduleSummary')
    const read = vi.spyOn(summary, 'readScheduleSource').mockResolvedValue({ row: source, filename: '有效排期.xlsx' })
    let finish!: (value: ReturnType<typeof orderFixture>) => void
    cartonApiMock.createOrder.mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
    const dialogStubs = Object.fromEntries(['DialogRoot', 'DialogOverlay', 'DialogContent', 'DialogTitle', 'DialogDescription', 'DialogClose'].map(name => [name, { template: '<div><slot /></div>' }]))
    const view = mountView('weekly-check', { ...dialogStubs, Teleport: true, CartonScheduleSummary: defineComponent({
      emits: ['order'], setup(_, { emit }) {
        return { open: () => emit('order', {
          batch_id: 'FACTORY-SCHEDULE', source_sheet: source.source_sheet, source_row: source.source_row,
          customer_code: 'DICKIE', can_order: true, paused,
        }) }
      }, template: '<button @click="open">从汇总试下单</button>',
    }) })
    try {
      await flushPromises()
      await findButton(view, '从汇总试下单').trigger('click')
      await flushPromises()
      const form = view.get('[data-testid="order-form-overlay"] form')
      expect(form.get<HTMLInputElement>('[aria-label="客户交期"]').element.value).toBe(businessDateOffset(15))
      await form.get('[aria-label="纸质 1"]').setValue('A33+B')
      await form.get('[aria-label="规格 1"]').setValue('18*12.5*17.25')
      if (paused || withMother) {
        await form.trigger('submit')
        expect(view.text()).toContain('下单前风险核对')
        const rows = view.get('[aria-label="本次采购风险排期"]').findAll('li')
        expect(rows).toHaveLength(1)
        expect(rows[0]!.text()).toContain('排期 RL-500-2')
        expect(rows[0]!.text().includes('客户暂停')).toBe(paused)
        expect(rows[0]!.text().includes('核查母单')).toBe(withMother)
        expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
        const riskButton = (label: string) => view.findAll('form')
          .find(dialog => dialog.find('[aria-label="本次采购风险排期"]').exists())!
          .findAll('button').find(button => button.text() === label)!
        await riskButton('返回核对').trigger('click')
        expect(view.find('[aria-label="本次采购风险排期"]').exists()).toBe(false)
        expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
        await form.trigger('submit')
        const confirm = riskButton('核对后仍然创建')
        await Promise.all([confirm.trigger('click'), confirm.trigger('click')])
      } else {
        await Promise.all([form.trigger('submit'), form.trigger('submit')])
        expect(view.find('[aria-label="本次采购风险排期"]').exists()).toBe(false)
      }
      expect(cartonApiMock.createOrder).toHaveBeenCalledTimes(1)
      expect(cartonApiMock.createOrder).toHaveBeenCalledWith(expect.objectContaining({
        contract_no: 'RL-500-2', customer_due_date: businessDateOffset(15),
        schedule_source: { batch_id: 'FACTORY-SCHEDULE', source_sheet: 'ITEM表', source_row: 8 },
      }))
      finish(orderFixture('CT-SYNTHETIC', businessDateOffset(15), 'CONFIRMED'))
      await flushPromises()
    } finally {
      view.unmount()
      read.mockRestore()
    }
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
      expect(view.get('[data-testid="carton-schedule-summary"]').text()).toContain('全厂当前有效排期汇总')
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

    expect(wrapper.text()).toContain('下单防漏核对')
    expect(wrapper.text()).toContain('下周查货提醒')
    expect(wrapper.text()).toContain('导入业务排期')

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
    expect(wrapper.text()).toContain('不会修改订单或库存')
  })

  it('schedule import surfaces the recoverable server error and keeps the entered business date', async () => {
    mockReceiptWorkspace([]); mockWeeklySchedule([pendingScheduleFixture('SC-SCOPE-EMPTY')])
    cartonApiMock.uploadWeeklySchedule.mockRejectedValueOnce(new Error('排期文件无法识别，请核对原始表格'))
    const w = mountView('weekly-check', { Teleport: true }); await flushPromises()
    try {
      await w.get('[aria-label="业务排期导入客户"]').setValue('DICKIE')
      await w.get('[aria-label="业务排期日期"]').setValue('2026-09-01')
      const input = w.get<HTMLInputElement>('[aria-label="选择每周排期文件"]')
      Object.defineProperty(input.element, 'files', { value: [new File(['xlsx'], '排期.xlsx')] })
      await input.trigger('change'); await flushPromises()
      expect(w.get('[data-testid="carton-action-notice"]').text()).toContain('排期文件无法识别')
      expect(w.get<HTMLInputElement>('[aria-label="业务排期日期"]').element.value).toBe('2026-09-01')
      expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    } finally { w.unmount() }
  })

  it.each(['request', 'refresh', 'empty', 'reimport'] as const)('explains schedule import %s outcomes and keeps saved batches', async (stage) => {
    mockReceiptWorkspace([])
    const batch = mockWeeklySchedule([pendingScheduleFixture('SC-IMPORT-FAILURE')])
    cartonApiMock.listImports.mockResolvedValue([])
    if (stage === 'empty') Object.assign(batch.parse_summary, { rows: [], row_count: 0, warnings: ['缺少 Contract No. 表头'] })
    if (stage === 'reimport') batch.parse_summary.reimported_from_batch_id = 'CIB-WITHDRAWN'
    cartonApiMock.uploadWeeklySchedule.mockResolvedValue(batch)
    const wrapper = mountView('weekly-check', { Teleport: true }); await flushPromises()
    await wrapper.get('[aria-label="业务排期导入客户"]').setValue('DICKIE')
    await wrapper.get('[aria-label="业务排期日期"]').setValue('2026-09-01')
    if (stage === 'request') cartonApiMock.uploadWeeklySchedule.mockRejectedValueOnce({
      isAxiosError: true, message: 'Request failed with status code 422', response: { status: 422, data: { detail: '工作表缺少订单数量列' } },
    })
    if (stage === 'refresh') cartonApiMock.listExceptions.mockRejectedValueOnce(new Error('异常列表暂不可用'))
    if (stage === 'refresh' || stage === 'reimport') {
      vi.mocked(readScheduleSummary).mockResolvedValue(summaryPage(summaryRow(batch.parse_summary.rows![0]!)))
    }
    const input = wrapper.get<HTMLInputElement>('[aria-label="选择每周排期文件"]')
    Object.defineProperty(input.element, 'files', { configurable: true, value: [new File(['xlsx'], '原排期.xlsx')] })
    await input.trigger('change'); await flushPromises()
    if (stage === 'reimport') {
      expect(wrapper.text()).toContain('已重新导入为新批次，原撤销记录保留')
      expect(wrapper.get('table').text()).toContain('SC-IMPORT-FAILURE')
    } else {
      const notice = wrapper.get('[data-testid="carton-action-notice"]')
      if (stage === 'request') expect(notice.text()).toContain('排期导入失败：工作表缺少订单数量列')
      if (stage === 'refresh') {
        expect(notice.text()).toContain('已保存为批次')
        expect(notice.text()).toContain('异常列表暂不可用')
        expect(notice.text()).not.toContain('排期导入失败')
        expect(wrapper.get('table').text()).toContain('SC-IMPORT-FAILURE')
      }
      if (stage === 'empty') expect(notice.text()).toContain('未识别到有效明细：缺少 Contract No. 表头')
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
    expect(readScheduleSummary).toHaveBeenCalledWith(expect.objectContaining({ factory_id: 'huaxing' }), expect.anything(), expect.anything())
    expect(wrapper.text()).not.toContain("Cannot access 'scheduleEvidenceGeneration'")
    await wrapper.get('[aria-label="业务排期导入客户"]').setValue('DICKIE')
    await wrapper.get('[aria-label="业务排期日期"]').setValue('2026-09-01')
    const input = wrapper.get<HTMLInputElement>('[aria-label="选择每周排期文件"]')
    Object.defineProperty(input.element, 'files', { value: [new File(['bytes'], '旧厂排期.xlsx')] })
    await input.trigger('change'); await flushPromises()
    expect(cartonApiMock.uploadWeeklySchedule).toHaveBeenCalledTimes(1)
    routeState.query.factory = 'huadeng'; await flushPromises()
    resolveUpload(batch); await flushPromises()
    expect(wrapper.text()).not.toContain('SC-STALE-IMPORT')
    expect(wrapper.text()).not.toContain('当前文件：')
    expect(wrapper.get('[aria-label="业务排期导入客户"]').element).toHaveProperty('value', '')
    expect(wrapper.findAll('button').find(button => button.text() === '导入业务排期')!.attributes('disabled')).toBeDefined()
    wrapper.unmount()
  })

  it('refreshes PO-less proof after importing a new source without a page reload', async () => {
    const source = pendingScheduleFixture('SC-IMPORT-PROOF', 4, { match_basis: 'CONTRACT_ITEM_QUANTITY_PACKING', match_status: 'MATCHED' })
    const plain = { ...orderFixture('CT-IMPORT-PROOF', businessDateOffset(5), 'CONFIRMED'),
      contract_no: source.contract_no!, item_no: source.item_no!, customer_po: '', product_order_quantity: '240' }
    mockReceiptWorkspace([plain])
    const batch = mockWeeklySchedule([source])
    cartonApiMock.listImports.mockResolvedValue([])
    cartonApiMock.uploadWeeklySchedule.mockResolvedValue(batch)
    let finishRead!: (page: ReturnType<typeof summaryPage>) => void
    vi.mocked(readScheduleSummary).mockResolvedValueOnce(summaryPage())
      .mockImplementationOnce(() => new Promise(resolve => { finishRead = resolve }))
    const wrapper = mountView('weekly-check'); await flushPromises()
    await wrapper.get('[aria-label="业务排期导入客户"]').setValue('DICKIE')
    const input = wrapper.get<HTMLInputElement>('[aria-label="选择每周排期文件"]')
    Object.defineProperty(input.element, 'files', { configurable: true, value: [new File(['schedule'], 'new-proof.xlsx')] })
    await input.trigger('change'); await flushPromises()
    expect(readScheduleSummary).toHaveBeenCalledTimes(2)
    expect(wrapper.find('[data-testid="carton-schedule-summary"] [data-source-id]').exists()).toBe(false)
    finishRead(summaryPage(summaryRow(source, { can_order: false, label: '待核对并确认下单',
      orders: [{ order_no: plain.order_no, status: plain.status }] })))
    await flushPromises()
    const row = wrapper.get('[data-testid="carton-schedule-summary"] [data-source-id]')
    expect(row.text()).toContain('CT-IMPORT-PROOF')
    expect(row.text()).toContain('查看原单')
    expect(row.findAll('button').some(button => button.text() === '下单')).toBe(false)
    expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('retains live evidence when a reminder-mode switch supersedes the initial summary', async () => {
    mockReceiptWorkspace([])
    let finish!: (page: ReturnType<typeof summaryPage>) => void
    vi.mocked(readScheduleSummary).mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
    const wrapper = mountView('weekly-check'); await flushPromises()
    await findButton(wrapper, '下周查货提醒').trigger('click'); await flushPromises()
    expect(cartonApiMock.scheduleEvidence).toHaveBeenCalledWith('huaxing', undefined)
    finish(summaryPage(summaryRow(pendingScheduleFixture('STALE-SUMMARY')))); await flushPromises()
    expect(wrapper.text()).not.toContain('STALE-SUMMARY')
    expect(wrapper.text()).not.toContain('未连接 · 只读预览')
    wrapper.unmount()
  })

  it.each(['0004685', ''])('loads the selected original row before prefilling its exact PO %s', async customer_po => {
    mockReceiptWorkspace([])
    const source = pendingScheduleFixture('SC-SOURCE', 7, { source_reference: 'SO-99', customer_po })
    const page = summaryPage(summaryRow(source, { batch_id: 'current' }))
    vi.mocked(readScheduleSummary).mockResolvedValue(page)
    vi.mocked(readScheduleSource).mockResolvedValue({ row: source, filename: '当前排期.xlsx' })
    const view = mountView('weekly-check')
    await flushPromises()
    expect(view.find('[aria-label="业务排期明细"]').exists()).toBe(false)
    await view.get('tr[data-source-id]').findAll('button').find(b => b.text() === '下单')!.trigger('click')
    await flushPromises()
    expect(readScheduleSource).toHaveBeenCalledWith('huaxing', { batch_id: 'current', source_sheet: 'ITEM表', source_row: 7 })
    expect(view.get<HTMLInputElement>('[aria-label="客户 PO"]').element.value).toBe(customer_po)
    expect(view.get<HTMLInputElement>('[aria-label="合同号"]').element.value).toBe('SC-SOURCE')
    expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
  })

  it('keeps conflicting rows read-only and marks a valid selection across batches without combining different items', async () => {
    mockReceiptWorkspace([])
    const rows = ['A', 'B', 'DUP'].map(contract => summaryRow(pendingScheduleFixture(contract), { batch_id: contract }))
    const [a, b, dup] = rows
    vi.mocked(readScheduleSummary).mockResolvedValue(summaryPage(a!, { ...b!, item_no: 'OTHER' },
      { ...dup!, label: '同批业务订单重号', queue: 'DATA_ISSUE', can_order: false }))
    cartonApiMock.setEffectiveScheduleOrderMarks.mockResolvedValue({ changed_count: 2 })
    const view = mountView('weekly-check')
    await flushPromises()
    const table = view.get('[data-testid="carton-schedule-summary"]')
    const conflict = table.findAll('tr[data-source-id]')[2]!
    expect(conflict.text()).toContain('先核实重号')
    expect(conflict.find('input[type="checkbox"]').exists()).toBe(false)
    expect(conflict.findAll('button').some(button => ['标记已下单', '下单'].includes(button.text()))).toBe(false)
    await table.get('[aria-label="勾选本页可操作排期"]').setValue(true)
    expect(findButton(view, '同货号批量下单').attributes('disabled')).toBeDefined()
    await findButton(view, '批量标记已下单（2）').trigger('click')
    await flushPromises()
    expect(cartonApiMock.setEffectiveScheduleOrderMarks).toHaveBeenCalledTimes(1)
    expect(cartonApiMock.setEffectiveScheduleOrderMarks).toHaveBeenCalledWith('huaxing',
      ['A', 'B'].map(batch_id => ({ batch_id, source_sheet: 'ITEM表', source_row: 4 })))
    expect(cartonApiMock.createOrder).not.toHaveBeenCalled()
    expect(readScheduleSummary).toHaveBeenCalledTimes(2)
  })

  it('reads only visible carton marks by batch and opens the correct read-only original despite a sibling error', async () => {
    mockReceiptWorkspace([])
    const source = pendingScheduleFixture('SC-MARKS')
    const rows = ['A', 'B', 'C'].map(batch_id => summaryRow(source, { batch_id, contract_no: batch_id }))
    vi.mocked(readScheduleSummary).mockResolvedValue(summaryPage(...rows, summaryRow(source, { batch_id: 'A', source_row: 10 })))
    scheduleMarksApiMock.get.mockImplementation(async (factory_id: string, batch_id: string) => {
      if (batch_id === 'B') throw new Error('读取失败')
      return { factory_id, batch_id, source_policy: 'ASSET_V1', rows: [{ source_sheet: 'ITEM表', source_row: 4,
        source_fingerprint: batch_id.repeat(64), status: batch_id === 'C' ? 'RESTRICTED' : 'UPLOADED',
        asset_ids: ['FILE-1'], status_label: '已确认（1）' }], assets: [] }
    })
    const view = mountView('weekly-check', { CartonQuickAssetLibrary: true })
    await flushPromises()
    expect(scheduleMarksApiMock.get).toHaveBeenCalledTimes(3)
    expect(scheduleMarksApiMock.get).toHaveBeenCalledWith('huaxing', 'A', expect.any(AbortSignal), [
      { source_sheet: 'ITEM表', source_row: 4 }, { source_sheet: 'ITEM表', source_row: 10 },
    ])
    expect(view.get('[aria-label="排期箱唛状态 B ITEM-SCHEDULE"]').text()).toContain('读取失败')
    expect(view.get('[aria-label="排期箱唛状态 C ITEM-SCHEDULE"]').text()).toContain('无客户权限')
    expect(view.find('[aria-label="查看排期箱唛 C ITEM-SCHEDULE"]').exists()).toBe(false)
    const errorRow = view.findAll('tr[data-source-id]')[1]!
    expect(errorRow.findAll('button').find(b => b.text() === '下单')!.attributes('disabled')).toBeUndefined()
    await view.get('[aria-label="查看排期箱唛 A ITEM-SCHEDULE"]').trigger('click')
    await flushPromises()
    expect(view.getComponent(CartonQuickAssetLibrary).props()).toMatchObject({
      factoryId: 'huaxing', readOnly: true, documentContext: { source: 'SCHEDULE', id: 'A', sheet: 'ITEM表', row: 4, fingerprint: 'A'.repeat(64) },
    })
  })

  function prepareSupplier() {
    const order = orderFixture('SEND-SCHEDULE', businessDateOffset(3))
    mockReceiptWorkspace([order])
    const row = summaryRow(pendingScheduleFixture(order.contract_no), { can_order: false, supplier_send_candidate: true,
      orders: [{ order_no: order.order_no, status: order.status }] })
    vi.mocked(readScheduleSummary).mockResolvedValue(summaryPage(row))
    return { row, order }
  }

  const send = '[aria-label="发送排期订单 SC-SEND-SCHEDULE 给供应商"]'
  it('reads once, allows cancellation and sends exactly once only after explicit confirmation', async () => {
    const { order, row } = prepareSupplier()
    const view = mountView('weekly-check', { CartonOrderActionDialog: true })
    await flushPromises()
    const button = view.get(send)
    await Promise.all([button.trigger('click'), button.trigger('click')])
    await flushPromises()
    expect(cartonApiMock.selectedOrders).toHaveBeenCalledTimes(1)
    expect(cartonApiMock.selectedOrders).toHaveBeenCalledWith('huaxing', [order.order_no])
    const dialog = () => view.getComponent({ name: 'CartonOrderActionDialog' })
    expect(dialog().props('title')).toContain(order.order_no)
    dialog().vm.$emit('close')
    await flushPromises()
    expect(cartonApiMock.submitOrderToSupplier).not.toHaveBeenCalled()
    await view.get(send).trigger('click')
    await flushPromises()
    const sent = { ...order, status: 'PENDING_SUPPLIER' }
    cartonApiMock.submitOrderToSupplier.mockResolvedValue(sent)
    vi.mocked(readScheduleSummary).mockResolvedValue(summaryPage({ ...row, supplier_send_candidate: false,
      orders: [{ order_no: sent.order_no, status: sent.status }] }))
    dialog().vm.$emit('submit')
    dialog().vm.$emit('submit')
    await flushPromises()
    expect(cartonApiMock.submitOrderToSupplier).toHaveBeenCalledTimes(1)
    expect(cartonApiMock.submitOrderToSupplier).toHaveBeenCalledWith('huaxing', expect.objectContaining({ id: order.id }))
    expect(view.find(send).exists()).toBe(false)
    expect(view.get('[data-testid="carton-schedule-summary"]').text()).toContain('查看原单')
    expect(routeState.query.tab).toBe('weekly-check')
  })

  it.each(['issued', 'ambiguous', 'hold', 'older-server', 'read-only', 'other-factory'])('does not offer unsafe summary sending for %s', async reason => {
    const { row } = prepareSupplier()
    if (reason === 'issued') row.orders[0]!.status = 'PENDING_SUPPLIER'
    if (reason === 'ambiguous') row.orders.push({ order_no: 'SECOND', status: 'CONFIRMED' })
    if (reason === 'hold') row.supplier_send_candidate = false
    if (reason === 'older-server') delete row.supplier_send_candidate
    const restricted = ['read-only', 'other-factory'].includes(reason)
    if (restricted) authStoreMock.can.mockImplementation((permission: string, factory?: string) =>
      permission === 'carton_procurement:read' || (reason === 'other-factory' && factory === 'huadeng'))
    vi.mocked(readScheduleSummary).mockResolvedValue(summaryPage(row, summaryRow(pendingScheduleFixture('UNLINKED'))))
    const view = mountView('weekly-check')
    await flushPromises()
    expect(view.get('[data-testid="carton-schedule-summary"]').text()).toContain('查看原单')
    expect(view.find(send).exists()).toBe(false)
    if (restricted) {
      expect(view.find('tr[data-source-id] input[type=checkbox]').exists()).toBe(false)
      expect(view.findAll('tr[data-source-id] button').some(b => ['下单', '标记已下单'].includes(b.text()))).toBe(false)
      expect(scheduleMarksApiMock.get).not.toHaveBeenCalled()
    }
    expect(cartonApiMock.submitOrderToSupplier).not.toHaveBeenCalled()
  })

  it('closes a pending confirmation when the acting account changes', async () => {
    prepareSupplier()
    const view = mountView('weekly-check', { CartonOrderActionDialog: true })
    await flushPromises()
    await view.get(send).trigger('click')
    await flushPromises()
    expect(view.findComponent({ name: 'CartonOrderActionDialog' }).exists()).toBe(true)
    authStoreState.authorizationVersion++
    await flushPromises()
    expect(view.findComponent({ name: 'CartonOrderActionDialog' }).exists()).toBe(false)
    expect(cartonApiMock.submitOrderToSupplier).not.toHaveBeenCalled()
  })

  it.each(['wrong-order', 'wrong-factory', 'customer', 'issued', 'failed', 'viewer', 'refresh'])('rejects stale supplier confirmation after %s', async reason => {
    const { order } = prepareSupplier()
    let finish!: (orders: unknown[]) => void
    cartonApiMock.selectedOrders.mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
    const view = mountView('weekly-check', { CartonOrderActionDialog: true })
    await flushPromises()
    await view.get(send).trigger('click')
    if (reason === 'viewer') authStoreState.authorizationVersion++
    if (reason === 'refresh') await findButton(view, '刷新').trigger('click')
    await flushPromises()
    finish(reason === 'failed' ? [] : [{ ...order,
      order_no: reason === 'wrong-order' ? 'DIFFERENT' : order.order_no,
      factory_id: reason === 'wrong-factory' ? 'huadeng' : order.factory_id,
      customer_code: reason === 'customer' ? 'OTHER' : order.customer_code,
      status: reason === 'issued' ? 'PENDING_SUPPLIER' : order.status,
    }])
    await flushPromises()
    expect(view.findComponent({ name: 'CartonOrderActionDialog' }).exists()).toBe(false)
    expect(cartonApiMock.submitOrderToSupplier).not.toHaveBeenCalled()
  })
})
