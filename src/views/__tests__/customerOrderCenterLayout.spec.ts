import { flushPromises, mount } from '@vue/test-utils'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { afterEach, beforeEach, describe, expect, it, onTestFinished, vi } from 'vitest'
import CustomerOrderCenterWorkspace from '@/components/modules/sales/customer-order-center/CustomerOrderCenterWorkspace.vue'
import { isCuttingPoTestBridgeEnabled } from '@/features/cutting-operations/poTestBridge'

afterEach(() => {
  vi.unstubAllEnvs()
  vi.useRealTimers()
})

const customerOrderApiMock = vi.hoisted(() => ({
  previewBuzzbeeBatch: vi.fn(),
  exportBuzzbeeBatch: vi.fn(),
  previewDickieBatch: vi.fn(),
  exportDickieBatch: vi.fn(),
  previewCaixingBatch: vi.fn(),
  exportCaixingBatch: vi.fn(),
  previewHuaxingMappedBatch: vi.fn(),
  exportHuaxingMappedBatch: vi.fn(),
  previewMappedBatch: vi.fn(),
  exportMappedBatch: vi.fn(),
  synchronizeWarehouseSchedule: vi.fn(),
}))
const customerOrderLedgerApiMock = vi.hoisted(() => ({
  capabilities: vi.fn(),
  list: vi.fn(),
  detail: vi.fn(),
  amend: vi.fn(),
  cancel: vi.fn(),
  dispatch: vi.fn(),
  confirmShipment: vi.fn(),
  reverseShipment: vi.fn(),
  importConfirmed: vi.fn(),
}))

const workbookApi = vi.hoisted(() => ({ revisionSettings: vi.fn(), importFile: vi.fn(), exportBlob: vi.fn() }))
vi.mock('@/api/buzzbeeSchedule', async original => ({
  ...await original<typeof import('@/api/buzzbeeSchedule')>(), buzzbeeSchedule: workbookApi, customerWorkbook: () => workbookApi,
}))
vi.mock('@/api/customerOrder', () => ({
  customerOrderApi: customerOrderApiMock,
}))
vi.mock('@/api/customerOrderLedger', () => ({
  customerOrderLedgerApi: customerOrderLedgerApiMock,
  customerOrderLedgerSourceUrl: vi.fn(),
}))

const read = (path: string) => readFileSync(join(process.cwd(), path), 'utf8')
const routerSource = read('src/router/index.ts')
const enterpriseSource = read('src/data/enterpriseMock.ts')
const viewSource = read('src/views/CustomerOrderCenterView.vue')
const workspaceSource = read('src/components/modules/sales/customer-order-center/CustomerOrderCenterWorkspace.vue')

describe('customer order center static frontend', () => {
  const resetLedgerApi = () => {
    customerOrderLedgerApiMock.capabilities.mockResolvedValue({ read: true, write: true, dispatch: true, shipment_confirm: true, inbox_read: false, inbox_receive: false })
    customerOrderLedgerApiMock.list.mockResolvedValue({ items: [], total: 0, page: 1, page_size: 50, customers: [] })
  }

  beforeEach(() => {
    vi.clearAllMocks()
    resetLedgerApi()
    workbookApi.revisionSettings.mockResolvedValue({import_enabled:false, revision:0, import_token:'new'})
    customerOrderApiMock.synchronizeWarehouseSchedule.mockResolvedValue({ batch_id: 'warehouse-retry', duplicate: false, message: '排期已自动同步到纸箱仓库' })
  })

  it.each([true, false])('syncs the chosen BuzzBee workbook without a PO when transition import is %s', async enabled => {
    workbookApi.revisionSettings.mockResolvedValue({import_enabled:enabled,import_token:'initial',revision:7})
    workbookApi.importFile.mockResolvedValue({initialized:false,updated:2,unmatched:1,ambiguous:0,unkeyed:0,conflicts:0})
    const wrapper = mount(CustomerOrderCenterWorkspace, { props:{ activeSection:'import',factoryId:'huaxing',factoryName:'华兴' } })
    onTestFinished(() => wrapper.unmount())
    await wrapper.findAll('.customer-choice').find(b => b.text().includes('BuzzBee'))!.trigger('click')
    const input = wrapper.findAll('input[type="file"]')[1]!
    const file = new File(['synth'], '排期.xlsx')
    Object.defineProperty(input.element, 'files', {configurable:true,value:[file]})
    await input.trigger('change')
    await flushPromises()
    if (enabled) {
      expect(workbookApi.importFile).toHaveBeenCalledWith(file,'initial',7)
      expect(wrapper.text()).toContain('已更新 2 个单元格')
    } else {
      expect(workbookApi.importFile).not.toHaveBeenCalled()
      expect(wrapper.text()).toContain('过渡期导入已关闭')
    }
    expect(customerOrderLedgerApiMock.importConfirmed).not.toHaveBeenCalled()
    expect(customerOrderApiMock.previewBuzzbeeBatch).not.toHaveBeenCalled()
  })

  async function mountDickieExportPreview(options: { withWarning?: boolean; warehouseError?: boolean; pendingInformation?: boolean; quantityConflict?: boolean; otherBlocker?: boolean; integratedLedger?: boolean; generationPending?: boolean; empty?: boolean } = {}) {
    const rows = options.empty ? [] : [{
      id: 'synthetic-warning', status: options.quantityConflict ? 'blocked' : options.withWarning ? 'warning' : 'valid', status_label: '需复核', received_date: '2026-11-05',
      po_no: 'SYNTHETIC-PO', contract_no: 'SYNTHETIC-CONTRACT', customer_country: 'Dickie / 测试',
      customer_name: 'Dickie', country: '测试', product_no: 'SYNTHETIC-ITEM',
      product_name_zh: '合成测试玩具', product_name_en: 'Synthetic test toy', quantity: '96', units_per_carton: '8',
      carton_count: '12', standard: '', unit_price_hkd: '1', amount_hkd: '96', packaging: '', line_q: '', customer_q: '',
      requested_ship_date: '2027-01-01', input_template: 'DICKIE', target_template: 'HEYUAN_BUSINESS_UNIFIED_HUAXING_V2',
      item_sheet_name: 'ITEM表', source_po_file_name: 'release.pdf', lineage: {},
      issues: options.quantityConflict ? [
        { severity: 'blocked', code: 'existing_quantity_conflict', field: 'quantity', message: '相同订单数量不同', can_skip: false, skip_key: 'quantity-conflict', skip_label: '', can_edit: false },
        ...(options.otherBlocker ? [{ severity: 'blocked', code: 'order_type_unresolved', field: 'order_type', message: '订单类型无法确认', can_skip: false, skip_key: 'order-type', skip_label: '', can_edit: false }] : []),
      ] : options.withWarning ? [{ severity: 'warning', code: 'missing_date_code', field: 'date_code', message: '日期码可选补录', pending_information: options.pendingInformation,
        can_skip: true, skip_key: 'synthetic-date-code', skip_label: '', can_edit: true, edit_field: 'date_code', edit_label: '日期码' }] : [],
    }]
    customerOrderApiMock.previewDickieBatch.mockResolvedValueOnce({
      customer_code: 'dickie', factory_id: 'huaxing', preview_fingerprint: 'dickie-export-feedback',
      po_file_count: 1, po_file_names: ['release.pdf'], po_file_name: 'release.pdf',
      schedule_file_name: 'schedule.xlsx', output_file_name: 'new-schedule.xlsx',
      input_template: 'DICKIE_SIMBA_RELEASE_ORDER_PDF_V1', target_template: 'HEYUAN_BUSINESS_UNIFIED_HUAXING_V2',
      summary: { total: rows.length, valid: 0, warning: rows.length, blocked: 0 }, rows,
      generation_notice: options.generationPending ? { mode: 'pending', unrecognized_file_count: 1, message: 'release.pdf 的商品表格待核对。' } : undefined,
      warnings: options.generationPending ? ['release.pdf：未识别部分保留在输出文件的待核对页。'] : [],
      warehouse_sync: options.warehouseError
        ? { status: 'ERROR', message: '合成测试同步未完成' }
        : { status: 'SUCCESS', message: '原排期已同步' },
    })
    const wrapper = mount(CustomerOrderCenterWorkspace, {
      props: { activeSection: 'import', factoryId: 'huaxing', factoryName: '华兴厂', integratedLedger: options.integratedLedger },
    })
    await wrapper.get('[data-testid="customer-choice-dickie"]').trigger('click')
    const inputs = wrapper.findAll('input[type="file"]')
    for (const [index, file] of [new File(['po'], 'release.pdf'), new File(['schedule'], 'schedule.xlsx')].entries()) {
      Object.defineProperty(inputs[index]!.element, 'files', { configurable: true, value: [file] })
      await inputs[index]!.trigger('change')
    }
    await wrapper.findAll('button').find(button => button.text().includes('解析并进入预览'))!.trigger('click')
    await flushPromises()
    await wrapper.setProps({ activeSection: 'preview' })
    return wrapper
  }

  it.each([false, true])('shows file-level recognition findings and permits pending output with recognized rows=%s', async withRows => {
    const wrapper = await mountDickieExportPreview({ withWarning: withRows, generationPending: true, empty: !withRows })
    onTestFinished(() => wrapper.unmount())
    expect(wrapper.get('[data-testid="generation-pending"]').text()).toContain('没有识别到明细时也可生成')
    expect(wrapper.get('[data-testid="file-recognition-warnings"]').text()).toContain('release.pdf')
    expect(wrapper.get('[data-testid="preview-next-step"]').text()).toContain('文件已读取，部分内容待核对')
    customerOrderApiMock.exportDickieBatch.mockResolvedValueOnce({ blob: new Blob(['pending']), fileName: '待核对.xlsx', passwordRequired: false })
    const generate = wrapper.get('[data-testid="preview-next-step"] .button--primary')
    expect(generate.attributes('disabled')).toBeUndefined()
    await generate.trigger('click')
    await flushPromises()
    expect(customerOrderApiMock.exportDickieBatch).toHaveBeenCalledTimes(1)
    expect(customerOrderApiMock.exportDickieBatch.mock.calls[0]![6]).toBe('dickie-export-feedback')
    expect(customerOrderLedgerApiMock.importConfirmed).not.toHaveBeenCalled()
    expect(wrapper.get('[data-testid="generated-schedule-output"]').text()).toContain('待核对文件')
    expect(wrapper.get('[data-testid="generated-schedule-output"]').text()).not.toContain('已按 Dickie 映射处理')
  })

  it('offers direct generation without a ledger save for an empty pending preview in the integrated workflow', async () => {
    const wrapper = await mountDickieExportPreview({ integratedLedger: true, generationPending: true, empty: true })
    onTestFinished(() => wrapper.unmount())
    const actions = wrapper.get('[aria-label="本批订单操作"]')
    expect(actions.text()).not.toContain('保存并下载排期')
    expect(actions.text()).not.toContain('确认并保存订单')
    expect(actions.text()).toContain('无已识别明细')
    customerOrderApiMock.exportDickieBatch.mockResolvedValueOnce({ blob: new Blob(['pending']), fileName: '待核对.xlsx', passwordRequired: false })
    await actions.get('.button--primary').trigger('click')
    await flushPromises()
    expect(customerOrderApiMock.exportDickieBatch).toHaveBeenCalledTimes(1)
    expect(customerOrderLedgerApiMock.importConfirmed).not.toHaveBeenCalled()
    expect(actions.text()).toContain('已生成')
  })

  it('downloads the saved online BuzzBee workbook on retry without confirming the PO again', async () => {
    workbookApi.revisionSettings.mockResolvedValue({ import_enabled:false })
    const wrapper = mount(CustomerOrderCenterWorkspace, { props:{
      activeSection:'import',factoryId:'huaxing',factoryName:'华兴',integratedLedger:true,
    } })
    onTestFinished(() => wrapper.unmount())
    customerOrderApiMock.previewBuzzbeeBatch.mockResolvedValueOnce({
      customer_code:'buzzbee', factory_id:'huaxing', preview_fingerprint:'po-sync', warnings:[],
      rows:[{
        id:'buzzbee-row', status:'valid', status_label:'有效', received_date:'2026-12-03', po_no:'PO-1', contract_no:'CONTRACT-1',
        customer_country:'BuzzBee', customer_name:'BuzzBee', country:'', product_no:'ITEM-1', product_name_zh:'测试玩具', product_name_en:'Test toy',
        quantity:'12', units_per_carton:'6', carton_count:'2', standard:'', unit_price_hkd:'', amount_hkd:'', packaging:'', line_q:'', customer_q:'',
        requested_ship_date:'2027-01-01', input_template:'BUZZBEE', target_template:'HEYUAN_BUSINESS_UNIFIED_HUAXING_V2',
        item_sheet_name:'子弹枪', source_po_file_name:'PO.xlsx', lineage:{}, issues:[],
      }],
      summary:{total:1, valid:1, warning:0, blocked:0}, output_file_name:'schedule.xlsx',
    })
    await wrapper.get('[data-testid="customer-choice-buzzbee"]').trigger('click')
    for (const [i, input] of wrapper.findAll('input[type=file]').entries()) {
      Object.defineProperty(input.element, 'files', { configurable:true, value:[new File(['test'], i ? 'schedule.xlsx' : 'PO.xlsx')] })
      await input.trigger('change')
    }
    await wrapper.findAll('button').find(b => b.text().includes('解析并进入预览'))!.trigger('click')
    await flushPromises()
    await wrapper.setProps({ activeSection:'preview' })
    customerOrderLedgerApiMock.importConfirmed.mockResolvedValueOnce({
      created_count:0, existing_count:1, schedule_sync:{initialized:true, added:0, reused:3, pending:0},
    })
    const button = (text:string) => wrapper.findAll('button').find(b => b.text() === text)!
    workbookApi.exportBlob.mockRejectedValueOnce(new Error('断线'))
    await button('保存并下载排期').trigger('click')
    await flushPromises()
    workbookApi.exportBlob.mockResolvedValueOnce(new Blob(['online']))
    await button('重试生成排期').trigger('click')
    await flushPromises()
    expect(workbookApi.exportBlob).toHaveBeenCalledTimes(2)
    expect(customerOrderLedgerApiMock.importConfirmed).toHaveBeenCalledTimes(1)
    expect(customerOrderApiMock.exportBuzzbeeBatch).not.toHaveBeenCalled()
  })

  it('saves once before download and retries only the failed export', async () => {
    const wrapper = await mountDickieExportPreview({ integratedLedger: true, withWarning: true })
    const actions = wrapper.get('[aria-label="本批订单操作"]')
    const button = (label: string) => actions.findAll('button').find(b => b.text() === label)!
    customerOrderLedgerApiMock.importConfirmed.mockResolvedValueOnce({ created_count: 1, existing_count: 0 })
    customerOrderApiMock.exportDickieBatch.mockRejectedValueOnce(new Error('导出中断'))
    await button('保存并下载排期').trigger('click')
    await flushPromises()
    expect(actions.get('[role=status]').text()).toMatch(/订单台账.*已保存/)
    expect(actions.get('[role=status]').text()).toContain('生成失败')
    customerOrderApiMock.exportDickieBatch.mockResolvedValueOnce({ blob: new Blob(['ok']), fileName: 'ok.xlsx' })
    await button('重试生成排期').trigger('click')
    await flushPromises()
    expect(actions.get('[role=status]').text()).toContain('已生成')
    expect(customerOrderLedgerApiMock.importConfirmed).toHaveBeenCalledTimes(1)
    expect(customerOrderApiMock.exportDickieBatch).toHaveBeenCalledTimes(2)
    wrapper.unmount()
  })

  it.each(['unknown', 'partial', 'unmounted', 'cancelled edit'] as const)('does not export after an uncertain or superseded save: %s', async scenario => {
    const wrapper = await mountDickieExportPreview({ integratedLedger: true, withWarning: true })
    let resolve!: (result: object) => void
    let reject!: (reason: Error) => void
    customerOrderLedgerApiMock.importConfirmed.mockReturnValueOnce(new Promise((ok, fail) => { resolve = ok; reject = fail }))
    const actions = wrapper.get('[aria-label="本批订单操作"]')
    const combined = actions.findAll('button').find(b => b.text() === '保存并下载排期')!
    await combined.trigger('click')
    expect(combined.attributes('disabled')).toBeDefined()
    if (scenario === 'unmounted') wrapper.unmount()
    if (scenario === 'cancelled edit') await wrapper.get('.reconciliation-card__toggle input').setValue(true)
    if (scenario === 'unknown') reject(new Error('timeout'))
    else resolve({ created_count: 0, existing_count: 1, unapplied_count: scenario === 'partial' ? 1 : 0 })
    await flushPromises()
    expect(customerOrderApiMock.exportDickieBatch).not.toHaveBeenCalled()
    expect(customerOrderLedgerApiMock.importConfirmed).toHaveBeenCalledTimes(1)
    if (scenario !== 'unmounted') {
      if (scenario !== 'cancelled edit') expect(actions.text()).not.toContain('保存并下载排期')
      wrapper.unmount()
    }
  })

  it('shows unmatched cancellation reminders without claiming new saved orders', async () => {
    customerOrderLedgerApiMock.importConfirmed.mockResolvedValueOnce({ items: [], created_count: 0,
      existing_count: 0, reconciled_count: 0, unapplied_count: 1,
      warnings: ['台账未唯一匹配未走货原订单，取消未应用；未新增订单。'] })
    const wrapper = await mountDickieExportPreview({ quantityConflict: false, otherBlocker: false })
    onTestFinished(() => wrapper.unmount())
    await wrapper.get('[data-testid="order-preview"] > .view-heading .button--secondary').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('台账未唯一匹配未走货原订单')
  })

  it.each([false, true])('saves and exports quantity differences and other reminders without a waiver (%s)', async (otherBlocker) => {
    customerOrderLedgerApiMock.importConfirmed.mockResolvedValueOnce({ items: [], created_count: 1, existing_count: 0, reconciled_count: 0, advisory_count: 1 })
    const wrapper = await mountDickieExportPreview({ quantityConflict: true, otherBlocker })
    onTestFinished(() => wrapper.unmount())
    const save = wrapper.get('[data-testid="order-preview"] > .view-heading .button--secondary')
    const generate = wrapper.get('[data-testid="order-preview"] > .view-heading .button--primary')
    expect(save.attributes('disabled')).toBeUndefined()
    expect(generate.attributes('disabled')).toBeUndefined()
    expect(wrapper.get('[data-testid="preview-blocker-alert"]').text()).toContain('可直接保存或生成排期')
    await wrapper.get('[data-testid="open-field-resolution"]').trigger('click')
    const dialog = wrapper.get('[data-testid="blocker-resolution-dialog"]')
    expect(dialog.text()).not.toContain('当前不能放行')
    await dialog.get('footer .button--primary').trigger('click')
    expect(wrapper.find('[data-testid="blocker-resolution-dialog"]').exists()).toBe(false)
    await save.trigger('click')
    await flushPromises()
    const body = customerOrderLedgerApiMock.importConfirmed.mock.calls[0]![1] as FormData
    expect(body.get('confirmation_reason')).toBe('')
    expect(body.get('skipped_issue_keys')).toBe('[]')
    expect(body.has('reconcile_line_id')).toBe(false)
    await generate.trigger('click')
    await flushPromises()
    expect(customerOrderApiMock.exportDickieBatch).toHaveBeenCalledTimes(1)
  })

  it('allows pending information without a skip or reason and still audits optional corrections', async () => {
    customerOrderLedgerApiMock.importConfirmed.mockResolvedValueOnce({ items: [], created_count: 1, existing_count: 0, reconciled_count: 0 })
    const wrapper = await mountDickieExportPreview({ withWarning: true, pendingInformation: true })
    onTestFinished(() => wrapper.unmount())
    const pending = wrapper.get('[data-testid="pending-information"]')
    expect(pending.text()).toContain('资料待补：1 项')
    expect(pending.text()).toContain('日期码可选补录')
    expect(pending.text()).toContain('不要求逐项确认')
    const save = wrapper.get('[data-testid="order-preview"] > .view-heading .button--secondary')
    expect(save.attributes('disabled')).toBeUndefined()
    expect(wrapper.find('[data-testid="confirmation-reason-card"]').exists()).toBe(false)
    await save.trigger('click')
    await flushPromises()
    const body = customerOrderLedgerApiMock.importConfirmed.mock.calls[0]![1] as FormData
    expect(body.get('skipped_issue_keys')).toBe('[]')
    expect(body.get('manual_overrides')).toBe('[]')
    await wrapper.get('[data-testid="open-field-resolution"]').trigger('click')
    const dialog = wrapper.get('[data-testid="blocker-resolution-dialog"]')
    expect(dialog.find('input[type="checkbox"]').exists()).toBe(false)
    await dialog.get('input[type="text"]').setValue('00042')
    expect(wrapper.find('[data-testid="pending-information"]').exists()).toBe(false)
    expect(save.attributes('disabled')).toBeUndefined()
    expect(wrapper.get('[data-testid="confirmation-reason-card"]').text()).toContain('选填')
  })

  it.each(['save', 'export', 'sync', 'parse'] as const)('keeps file actions mutually exclusive while %s is pending, including direct repeated events', async action => {
    const wrapper = await mountDickieExportPreview({ warehouseError: true })
    onTestFinished(() => wrapper.unmount())
    const save = wrapper.get('[data-testid="order-preview"] > .view-heading .button--secondary')
    const generate = wrapper.get('[data-testid="order-preview"] > .view-heading .button--primary')
    const neverFinishes = new Promise(() => {})
    if (action === 'save') {
      customerOrderLedgerApiMock.importConfirmed.mockReturnValueOnce(neverFinishes)
      // Fire before Vue updates disabled attributes as well as after the update.
      save.element.dispatchEvent(new Event('click'))
      generate.element.dispatchEvent(new Event('click'))
    } else if (action === 'export') {
      customerOrderApiMock.exportDickieBatch.mockReturnValueOnce(neverFinishes)
      generate.element.dispatchEvent(new Event('click'))
      save.element.dispatchEvent(new Event('click'))
    } else if (action === 'sync') {
      customerOrderApiMock.synchronizeWarehouseSchedule.mockReturnValueOnce(neverFinishes)
      await wrapper.get('[data-testid="warehouse-schedule-sync"] button').trigger('click')
    } else {
      customerOrderApiMock.previewDickieBatch.mockReturnValueOnce(neverFinishes)
      await wrapper.setProps({ activeSection: 'import' })
      await wrapper.findAll('button').find(button => button.text().includes('解析并进入预览'))!.trigger('click')
      await wrapper.setProps({ activeSection: 'preview' })
    }
    await flushPromises()
    const expectedLabel = { save: '正在保存订单，请稍候', export: '正在生成', sync: '正在同步仓库，请稍候', parse: '正在解析' }[action]
    const controls = wrapper.findAll('[data-testid="order-preview"] > .view-heading .button, [data-testid="preview-next-step"] .button')
    expect(controls.length).toBeGreaterThanOrEqual(2)
    for (const button of controls) {
      expect((button.element as HTMLButtonElement).disabled).toBe(true)
      expect(button.text()).toContain(expectedLabel)
      button.element.dispatchEvent(new Event('click'))
    }
    const warehouseRetry = wrapper.find('[data-testid="warehouse-schedule-sync"] button')
    if (warehouseRetry.exists()) {
      expect((warehouseRetry.element as HTMLButtonElement).disabled).toBe(true)
      warehouseRetry.element.dispatchEvent(new Event('click'))
    }
    await wrapper.setProps({ activeSection: 'import' })
    const parse = wrapper.get('.parse-banner .button--primary')
    expect((parse.element as HTMLButtonElement).disabled).toBe(true)
    expect(parse.text()).toContain(expectedLabel)
    parse.element.dispatchEvent(new Event('click'))
    await flushPromises()
    expect(customerOrderLedgerApiMock.importConfirmed).toHaveBeenCalledTimes(action === 'save' ? 1 : 0)
    expect(customerOrderApiMock.exportDickieBatch).toHaveBeenCalledTimes(action === 'export' ? 1 : 0)
    expect(customerOrderApiMock.synchronizeWarehouseSchedule).toHaveBeenCalledTimes(action === 'sync' ? 1 : 0)
    expect(customerOrderApiMock.previewDickieBatch).toHaveBeenCalledTimes(action === 'parse' ? 2 : 1)
  })

  it.each([
    { code: 'ECONNABORTED', status: undefined, unknown: true },
    { code: 'ERR_NETWORK', status: undefined, unknown: true },
    { code: '', status: 500, unknown: true },
    { code: '', status: 502, unknown: true },
    { code: '', status: 504, unknown: true },
    { code: '', status: 422, unknown: false },
  ])('keeps save feedback for $code / $status and distinguishes unknown outcomes without automatic retries', async ({ code, status, unknown }) => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
    const wrapper = await mountDickieExportPreview()
    onTestFinished(() => wrapper.unmount())
    customerOrderLedgerApiMock.importConfirmed.mockRejectedValueOnce({ isAxiosError: true, code, config: { method: 'post' },
      response: status ? { status, data: { detail: '合成测试保存提示' } } : undefined })
    await wrapper.get('[data-testid="order-preview"] > .view-heading .button--secondary').trigger('click')
    await flushPromises()
    const alert = wrapper.get('[data-testid="preview-save-alert"]')
    expect(alert.attributes('role')).toBe('alert')
    expect(alert.get('h3').text()).toBe(unknown ? '保存结果待核对' : '订单保存未完成')
    expect(alert.text().includes('订单可能已经保存')).toBe(unknown)
    expect(alert.text()).not.toContain('保存订单失败')
    expect(wrapper.vm.feedbackContext().error_message).toBeTruthy()
    await vi.advanceTimersByTimeAsync(3500)
    expect(wrapper.find('.order-toast').exists()).toBe(false)
    expect(wrapper.get('[data-testid="preview-save-alert"]').exists()).toBe(true)
    expect(customerOrderLedgerApiMock.importConfirmed).toHaveBeenCalledTimes(1)
    await alert.get('[data-testid="check-saved-orders"]').trigger('click')
    expect(wrapper.emitted('navigate')?.at(-1)).toEqual(['ledger'])
    // A later explicit save retains the originals and can clear the error on success.
    customerOrderLedgerApiMock.importConfirmed.mockResolvedValueOnce({ items: [], created_count: 0, existing_count: 1, reconciled_count: 0,
      warehouse_sync: { status: 'SUCCESS', message: '已同步' } })
    await wrapper.get('[data-testid="order-preview"] > .view-heading .button--secondary').trigger('click')
    await flushPromises()
    expect(customerOrderLedgerApiMock.importConfirmed).toHaveBeenCalledTimes(2)
    const originalPayload = customerOrderLedgerApiMock.importConfirmed.mock.calls[0]![1] as FormData
    const retryPayload = customerOrderLedgerApiMock.importConfirmed.mock.calls[1]![1] as FormData
    expect([...retryPayload.entries()]).toEqual([...originalPayload.entries()])
    expect(wrapper.find('[data-testid="preview-save-alert"]').exists()).toBe(false)
  })

  it.each(['factory', 'date', 'customer'].flatMap(scope => [
    { scope, outcome: 'success' }, { scope, outcome: 'failure' },
  ]))('discards a late save $outcome after the $scope changes', async ({ scope, outcome }) => {
    const wrapper = await mountDickieExportPreview()
    onTestFinished(() => wrapper.unmount())
    let fail!: (reason: Error) => void
    let finish!: (value: unknown) => void
    customerOrderLedgerApiMock.importConfirmed.mockReturnValueOnce(new Promise((resolve, reject) => { finish = resolve; fail = reject }))
    await wrapper.get('[data-testid="order-preview"] > .view-heading .button--secondary').trigger('click')
    if (scope === 'factory') {
      await wrapper.setProps({ factoryId: 'huakang-a', factoryName: '华康A' })
    } else {
      await wrapper.setProps({ activeSection: 'import' })
      if (scope === 'file') {
        const input = wrapper.findAll('input[type="file"]')[1]!
        Object.defineProperty(input.element, 'files', { configurable: true, value: [new File(['new'], 'replacement.xlsx')] })
        await input.trigger('change')
      } else if (scope === 'date') {
        await wrapper.get('input[aria-label="来单日期"]').setValue('2027-02-01')
      } else {
        await wrapper.get('[data-testid="customer-choice-buzzbee"]').trigger('click')
      }
    }
    if (outcome === 'failure') fail(new Error('旧批次的保存超时'))
    else finish({ items: [], created_count: 1, existing_count: 0, reconciled_count: 0, warehouse_sync: { status: 'SUCCESS', message: '旧批次已同步' } })
    await flushPromises()
    await wrapper.setProps({ activeSection: 'preview' })
    expect(wrapper.find('[data-testid="preview-save-alert"]').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('旧批次的保存超时')
    expect(wrapper.text()).not.toContain('旧批次已同步')
    expect(wrapper.text()).not.toContain('订单已确认并保存')
    expect(wrapper.text()).not.toContain('正在保存')
  })

  it.each(['save', 'export'] as const)('does not replace uploads during an active %s or discard its result', async operation => {
    const wrapper = await mountDickieExportPreview()
    onTestFinished(() => wrapper.unmount())
    let fail!: (reason: Error) => void
    const pending = new Promise((_, reject) => { fail = reject })
    if (operation === 'save') customerOrderLedgerApiMock.importConfirmed.mockReturnValueOnce(pending)
    else customerOrderApiMock.exportDickieBatch.mockReturnValueOnce(pending)
    await wrapper.get(operation === 'save'
      ? '[data-testid="order-preview"] > .view-heading .button--secondary'
      : '[data-testid="preview-next-step"] .button').trigger('click')
    await wrapper.setProps({ activeSection: 'import' })
    const input = wrapper.findAll('input[type="file"]')[0]!
    Object.defineProperty(input.element, 'files', { configurable: true, value: [new File(['new'], 'replacement.pdf')] })
    await input.trigger('change')
    await wrapper.get('.upload-card').trigger('drop', { dataTransfer: { files: [new File(['new'], 'dropped.pdf')] } })
    expect(wrapper.text()).not.toContain('replacement.pdf')
    expect(wrapper.text()).not.toContain('dropped.pdf')
    fail(new Error('当前请求失败，请重试'))
    await flushPromises()
    await wrapper.setProps({ activeSection: 'preview' })
    expect(wrapper.get(operation === 'save' ? '[data-testid="preview-save-alert"]' : '[data-testid="preview-export-alert"]').text()).toContain('当前请求失败')
  })

  it('keeps a successful ledger save separate from a failed warehouse sync', async () => {
    const wrapper = await mountDickieExportPreview()
    onTestFinished(() => wrapper.unmount())
    customerOrderLedgerApiMock.importConfirmed.mockResolvedValueOnce({ items: [], created_count: 1, existing_count: 0, reconciled_count: 0,
      warehouse_sync: { status: 'ERROR', message: '订单处理超时，任务已停止' } })
    await wrapper.get('[data-testid="order-preview"] > .view-heading .button--secondary').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('订单已保存：新增 1 条')
    expect(wrapper.find('[data-testid="preview-save-alert"]').exists()).toBe(false)
    const sync = wrapper.get('[data-testid="warehouse-schedule-sync"]')
    expect(sync.text()).toContain('仓库同步未完成')
    expect(sync.text()).toContain('已保存的订单无需再次保存')
    expect(customerOrderLedgerApiMock.importConfirmed).toHaveBeenCalledTimes(1)
  })

  it.each(['success', 'failure'] as const)('explains why all export actions wait for warehouse sync and restores them after %s', async outcome => {
    const wrapper = await mountDickieExportPreview({ withWarning: true, warehouseError: true })
    onTestFinished(() => wrapper.unmount())
    const headerButton = wrapper.get('[data-testid="order-preview"] > .view-heading .button--primary')
    const nextStepButton = wrapper.get('[data-testid="preview-next-step"] .button')
    expect(headerButton.text()).toContain('生成客户排期')
    expect(headerButton.attributes('disabled')).toBeUndefined()
    customerOrderApiMock.exportDickieBatch.mockRejectedValueOnce(new Error('合成测试导出失败'))
    await headerButton.trigger('click')
    await flushPromises()
    const retryButton = wrapper.get('[data-testid="retry-schedule-export"]')
    expect(customerOrderApiMock.exportDickieBatch).toHaveBeenCalledTimes(1)

    let finishSync!: (value: unknown) => void
    let failSync!: (reason: Error) => void
    customerOrderApiMock.synchronizeWarehouseSchedule.mockReturnValueOnce(new Promise((resolve, reject) => {
      finishSync = resolve
      failSync = reject
    }))
    await wrapper.get('[data-testid="warehouse-schedule-sync"] button').trigger('click')
    const exportButtons = [headerButton, nextStepButton, retryButton]
    for (const button of exportButtons) {
      expect(button.text()).toContain('正在同步仓库，请稍候')
      const element = button.element as HTMLButtonElement
      expect(element.disabled).toBe(true)
      element.click()
    }
    await flushPromises()
    expect(customerOrderApiMock.exportDickieBatch).toHaveBeenCalledTimes(1)
    expect(wrapper.get('[data-testid="preview-export-alert"]').text()).toContain('合成测试导出失败')

    if (outcome === 'success') finishSync({ batch_id: 'synthetic-sync', duplicate: false, message: '同步已完成' })
    else failSync(new Error('合成测试同步失败'))
    await flushPromises()
    expect(headerButton.text()).toContain('生成客户排期')
    expect(nextStepButton.text()).toContain('生成并下载客户排期')
    expect(retryButton.text()).toBe('重试生成排期')
    for (const button of exportButtons) expect((button.element as HTMLButtonElement).disabled).toBe(false)
    expect(customerOrderApiMock.exportDickieBatch).toHaveBeenCalledTimes(1)

    const downloadedNames: string[] = []
    const download = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
      downloadedNames.push(this.download)
    })
    onTestFinished(() => download.mockRestore())
    customerOrderApiMock.exportDickieBatch.mockResolvedValueOnce({ blob: new Blob(['synthetic xlsx']),
      fileName: 'new-schedule.xlsx', passwordRequired: false, warehouseSync: { status: 'SUCCESS', message: '已同步' } })
    await (outcome === 'success' ? headerButton : retryButton).trigger('click')
    await flushPromises()
    expect(customerOrderApiMock.exportDickieBatch).toHaveBeenCalledTimes(2)
    expect(downloadedNames).toEqual(['new-schedule.xlsx'])
    expect(wrapper.find('[data-testid="preview-export-alert"]').exists()).toBe(false)
    expect(wrapper.get('[data-testid="generated-schedule-output"]').text()).toContain('new-schedule.xlsx')
  })

  it('keeps export failures on the preview, clears busy state, and only retries on an explicit click', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
    const wrapper = await mountDickieExportPreview()
    let fail!: (reason: Error) => void
    customerOrderApiMock.exportDickieBatch.mockReturnValueOnce(new Promise((_, reject) => { fail = reject }))
    const generate = wrapper.get('[data-testid="preview-next-step"] .button')
    await generate.trigger('click')
    expect(generate.text()).toContain('正在生成')
    expect(generate.attributes('disabled')).toBeDefined()

    fail(new Error('订单处理超时，任务已停止。请缩小批次或整理排期后重试。'))
    await flushPromises()
    const alert = wrapper.get('[data-testid="preview-export-alert"]')
    expect(alert.attributes('role')).toBe('alert')
    expect(alert.text()).toContain('排期生成未完成')
    expect(alert.text()).toContain('订单处理超时')
    expect(generate.attributes('disabled')).toBeUndefined()
    expect(generate.text()).not.toContain('正在生成')
    expect(customerOrderApiMock.exportDickieBatch).toHaveBeenCalledTimes(1)
    expect(wrapper.find('[data-testid="generated-schedule-output"]').exists()).toBe(false)
    await vi.advanceTimersByTimeAsync(3500)
    expect(wrapper.find('.order-toast').exists()).toBe(false)
    expect(alert.text()).toContain('订单处理超时')

    let complete!: (value: unknown) => void
    customerOrderApiMock.exportDickieBatch.mockReturnValueOnce(new Promise(resolve => { complete = resolve }))
    await alert.get('[data-testid="retry-schedule-export"]').trigger('click')
    expect(wrapper.find('[data-testid="preview-export-alert"]').exists()).toBe(false)
    expect(generate.text()).toContain('正在生成')
    expect(customerOrderApiMock.exportDickieBatch).toHaveBeenCalledTimes(2)
    expect(customerOrderApiMock.exportDickieBatch.mock.calls[1]).toEqual(customerOrderApiMock.exportDickieBatch.mock.calls[0])
    complete({ blob: new Blob(['xlsx']), fileName: 'new-schedule.xlsx', passwordRequired: false,
      warehouseSync: { status: 'SUCCESS', message: '已同步' } })
    await flushPromises()
    expect(wrapper.find('[data-testid="preview-export-alert"]').exists()).toBe(false)
    expect(wrapper.get('[data-testid="generated-schedule-output"]').text()).toContain('new-schedule.xlsx')
    expect(wrapper.text()).not.toContain('正在生成')
    wrapper.unmount()
  })

  it.each(['factory'] as const)('discards a late export failure after the %s changes', async scope => {
    const wrapper = await mountDickieExportPreview()
    let fail!: (reason: Error) => void
    customerOrderApiMock.exportDickieBatch.mockReturnValueOnce(new Promise((_, reject) => { fail = reject }))
    await wrapper.get('[data-testid="preview-next-step"] .button').trigger('click')
    if (scope === 'factory') {
      await wrapper.setProps({ factoryId: 'huakang-a', factoryName: '华康A' })
    } else {
      await wrapper.setProps({ activeSection: 'import' })
      const input = wrapper.findAll('input[type="file"]')[1]!
      Object.defineProperty(input.element, 'files', { configurable: true, value: [new File(['new'], 'replacement.xlsx')] })
      await input.trigger('change')
      await wrapper.setProps({ activeSection: 'preview' })
    }
    fail(new Error('旧批次的延迟导出错误'))
    await flushPromises()
    expect(wrapper.find('[data-testid="preview-export-alert"]').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('旧批次的延迟导出错误')
    expect(wrapper.text()).not.toContain('正在生成')
    wrapper.unmount()
  })

  it.each(['factory', 'file'] as const)('clears a displayed export failure when the %s changes', async scope => {
    const wrapper = await mountDickieExportPreview()
    customerOrderApiMock.exportDickieBatch.mockRejectedValueOnce(new Error('旧批次错误'))
    await wrapper.get('[data-testid="preview-next-step"] .button').trigger('click')
    await flushPromises()
    expect(wrapper.get('[data-testid="preview-export-alert"]').text()).toContain('旧批次错误')
    if (scope === 'factory') {
      await wrapper.setProps({ factoryId: 'huakang-a', factoryName: '华康A' })
    } else {
      await wrapper.setProps({ activeSection: 'import' })
      const input = wrapper.findAll('input[type="file"]')[0]!
      Object.defineProperty(input.element, 'files', { configurable: true, value: [new File(['new'], 'replacement.pdf')] })
      await input.trigger('change')
      await wrapper.setProps({ activeSection: 'preview' })
    }
    expect(wrapper.find('[data-testid="preview-export-alert"]').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('旧批次错误')
    wrapper.unmount()
  })

  it('keeps a failed automatic handoff visible and retries its exact schedule, discarding results after a factory change', async () => {
    customerOrderApiMock.previewMappedBatch.mockResolvedValueOnce({
      customer_code: '360', factory_id: 'huakang-a', preview_fingerprint: 'sync-retry',
      po_file_count: 1, po_file_names: ['po.pdf'], po_file_name: 'po.pdf',
      schedule_file_name: 'schedule.xlsx', output_file_name: 'new.xlsx',
      input_template: '360', target_template: 'unified',
      summary: { total: 0, valid: 0, warning: 0, blocked: 0 }, rows: [], warnings: [],
      warehouse_sync: { status: 'ERROR', message: '纸箱客户尚未维护' },
    })
    const wrapper = mount(CustomerOrderCenterWorkspace, {
      props: { activeSection: 'import', factoryId: 'huakang-a', factoryName: '华康A' },
    })
    await wrapper.get('[data-testid="customer-choice-360"]').trigger('click')
    const inputs = wrapper.findAll('input[type="file"]')
    const po = new File(['po'], 'po.pdf')
    const schedule = new File(['schedule'], 'schedule.xlsx')
    for (const [index, file] of [po, schedule].entries()) {
      Object.defineProperty(inputs[index]!.element, 'files', { configurable: true, value: [file] })
      await inputs[index]!.trigger('change')
    }
    await wrapper.findAll('button').find(b => b.text().includes('解析并进入预览'))!.trigger('click')
    await flushPromises()
    expect(wrapper.get('[data-testid="warehouse-schedule-sync"]').text()).toContain('纸箱客户尚未维护')
    expect(customerOrderApiMock.synchronizeWarehouseSchedule).not.toHaveBeenCalled()
    let finish!: (value: unknown) => void
    customerOrderApiMock.synchronizeWarehouseSchedule.mockReturnValueOnce(new Promise(resolve => { finish = resolve }))
    await wrapper.get('[data-testid="warehouse-schedule-sync"] button').trigger('click')
    expect(customerOrderApiMock.synchronizeWarehouseSchedule).toHaveBeenLastCalledWith('360', schedule, 'huakang-a', 'UPLOADED', expect.any(AbortSignal))
    const signal = customerOrderApiMock.synchronizeWarehouseSchedule.mock.calls.at(-1)![4] as AbortSignal
    await wrapper.setProps({ factoryId: 'huakang-d', factoryName: '华康D' })
    expect(signal.aborted).toBe(true)
    finish({ batch_id: 'old-scope', duplicate: false, message: '旧厂区已同步' })
    await flushPromises()
    expect(wrapper.find('[data-testid="warehouse-schedule-sync"]').exists()).toBe(false)
    wrapper.unmount()
  })
  it('registers the dedicated full-page route before the generic module route', () => {
    const orderRouteIndex = routerSource.indexOf("path: '/modules/sales-business/po-schedule-intake'")
    const genericRouteIndex = routerSource.indexOf("path: '/modules/:department/:module'")

    expect(orderRouteIndex).toBeGreaterThan(-1)
    expect(orderRouteIndex).toBeLessThan(genericRouteIndex)
    expect(routerSource).toContain("name: 'customer-order-center'")
    expect(routerSource).toContain("title: '客户订单中心'")
    expect(routerSource.slice(orderRouteIndex, genericRouteIndex)).toContain('fullPage: true')
    expect(routerSource.slice(orderRouteIndex, genericRouteIndex)).toContain('requiresAuth: true')
  })

  it('exposes JP enquiry intake only in Huakang B without replacing the existing workspace', () => {
    expect(viewSource).toContain("activeFactory.value.id === 'huakang-b'")
    expect(viewSource).toContain("id: 'jp-intake' as const, label: 'JP问单录入'")
    expect(viewSource).toContain("activeSection === 'jp-intake' && activeFactory.id === 'huakang-b'")
    expect(viewSource).toContain("if (activeSection.value === 'jp-intake') activeSection.value = 'ledger'")
    expect(viewSource).toContain('<CustomerOrderCenterWorkspace')
  })

  it('separates customer-schedule output from the system factory schedule data view', () => {
    expect(enterpriseSource).toContain("title: '客户订单中心'")
    expect(enterpriseSource).toContain('按月份形成可供生产部门调用的厂区总排期')
    expect(enterpriseSource).toContain("label: 'PO 入客户排期'")
    expect(enterpriseSource).toContain("label: '厂区总排期'")
    expect(enterpriseSource).toContain("label: '异常与提醒'")
    expect(viewSource).toContain("ref<CustomerOrderCenterSection>('ledger')")
    expect(viewSource).toContain('订单中心不维护生产、物料、库存或排产数据。')
    expect(viewSource).toContain("label: '异常与提醒'")
    expect(viewSource).toContain('发送订单与凭出货单确认走货')
    expect(workspaceSource).toContain('仍不提交PMC、不计算库存，也不进入啤机、喷油或装配排产')
    expect(workspaceSource).toContain('厂区总排期只显示这些公共字段。')
    expect(workspaceSource).toContain('不维护生产、物料、库存或排产数据')
    expect(workspaceSource).not.toContain('生成更新后的总排期')
    expect(workspaceSource).not.toContain('确认并发布至PMC')
  })

  it('offers manual field entry and controlled release for hard blockers', () => {
    expect(workspaceSource).toContain("'已带入 · 可修改' : '可选补录'")
    expect(workspaceSource).toContain('该值会写入新排期，不修改客户原 PO')
    expect(workspaceSource).toContain('确认缺失并放行')
    expect(workspaceSource).toContain('requestedManualOverrides')
    expect(workspaceSource).not.toContain('请修正来源文件后重新解析')
  })

  it('registers EDU, 360, Yinhui, SEASONS, Maxx, Shushupapa and Barter under Huaxing', () => {
    for (const code of ['edu', '360', 'yinhui', 'seasons', 'maxx', 'shushupapa', 'barter']) {
      expect(workspaceSource).toContain(`code: '${code}'`)
      expect(workspaceSource).toContain(`customer-choice-${'$'}{customer.code}`)
    }
    expect(workspaceSource).toContain('previewMappedBatch')
    expect(workspaceSource).toContain('exportMappedBatch')
  })

  it('registers Casdon, Jakks, Simba and Spin under Huadeng', () => {
    for (const code of ['casdon', 'jakks', 'simba', 'spin']) {
      expect(workspaceSource).toContain(`code: '${code}'`)
    }
    expect(workspaceSource).toContain('huadeng: [')
    expect(workspaceSource).toContain('HUADENG_CASDON_NEW_ORDER_V1')
    expect(workspaceSource).not.toContain("code: 'spin-master'")
  })

  it('offers factory-owned ZURU PDF and Excel intake in Huaxing and Huakang A', async () => {
    const wrapper = mount(CustomerOrderCenterWorkspace, {
      props: { activeSection: 'import', factoryId: 'huaxing', factoryName: '华兴' },
    })
    await wrapper.get('[data-testid="customer-choice-zuru"]').trigger('click')
    expect(wrapper.findAll('input[type="file"]').map((input) => input.attributes('accept'))).toEqual(['.pdf,.xlsx', '.xlsx'])
    expect(wrapper.text()).toContain('华兴 ZURU 原格式新单汇总')
    const scheduleInput = wrapper.findAll('input[type="file"]')[1]!
    expect(scheduleInput.attributes('multiple')).toBeDefined()
    const schedules = [new File(['one'], '原排期1.xlsx'), new File(['two'], '原排期2.xlsx')]
    Object.defineProperty(scheduleInput.element, 'files', { configurable: true, value: schedules })
    await scheduleInput.trigger('change')
    expect(wrapper.text()).toContain('原排期1.xlsx；原排期2.xlsx')

    await wrapper.setProps({ factoryId: 'huakang-a', factoryName: '华康A', initialCustomerCode: 'zuru' })
    expect(wrapper.get('[data-testid=customer-choice-zuru]').attributes('aria-pressed')).toBe('true')
    expect(wrapper.text()).toContain('华康A ZURU 原格式新单汇总')
    for (const factoryId of ['huakang-d', 'huadeng']) {
      await wrapper.setProps({ factoryId })
      expect(wrapper.find('[data-testid="customer-choice-zuru"]').exists()).toBe(false)
    }
    wrapper.unmount()
  })

  it('registers independent 360, Green Toys and HeadStart mappings under Huakang A', () => {
    expect(workspaceSource).toContain("'huakang-a': [")
    expect(workspaceSource).toContain('HUAKANG_A_360_SCHEDULE_APPEND_V3')
    expect(workspaceSource).toContain('HUAKANG_A_GREEN_TOYS_SCHEDULE_APPEND_V1')
    expect(workspaceSource).toContain('HUAKANG_A_HEADSTART_SCHEDULE_APPEND_V1')
    expect(workspaceSource).toContain('ThreeSixty PURCHASE ORDER RELEASE')
    expect(workspaceSource).toContain('Green Toys 原始 Purchase Order')
    expect(workspaceSource).toContain('HeadStart 文本型 PURCHASE ORDER PDF')
    expect(workspaceSource).toContain('每个货号先按现有产品标题行写入货号和名称')
  })

  it('shows the distinct 360 numbers and source-backed outer carton sticker requirement', async () => {
    // All source names, identifiers and commercial details below are synthetic.
    customerOrderApiMock.previewMappedBatch.mockResolvedValueOnce({
      customer_code: '360', factory_id: 'huakang-a', preview_fingerprint: '360-fields',
      po_file_count: 1, po_file_names: ['RL-765431-17.pdf'], po_file_name: 'RL-765431-17.pdf',
      schedule_file_name: 'schedule.xlsx', output_file_name: '360.xlsx',
      input_template: 'HUAKANG_A_360_PO_RELEASE_V1', target_template: 'HEYUAN_BUSINESS_UNIFIED_HUAKANG_A_V4',
      summary: { total: 1, valid: 1, warning: 0, blocked: 0 }, warnings: [],
      rows: [{
        id: '360-fields', status: 'warning', status_label: '待核对', issues: [{
          severity: 'warning', code: 'huakang_a_360_shipping_item', field: 'shipping_item',
          message: '出货货号按旧表格式生成，可补录特殊值', can_skip: true,
          skip_key: '360-fields|huakang_a_360_shipping_item|shipping_item', skip_label: '',
          can_edit: true, edit_field: 'shipping_item', edit_label: '出货货号', edit_input_type: 'text',
        }, {
          severity: 'warning', code: 'test_product_correction', field: 'product_no',
          message: '核对完整产品编号', can_skip: true,
          skip_key: '360-fields|test_product_correction|product_no', skip_label: '',
          can_edit: true, edit_field: 'product_no', edit_label: '产品编号', edit_input_type: 'text',
        }],
        lineage: { customer_label: 'RL-765431-17.pdf · 第3页 · SSCC Barcode labeled on master carton', source_order_type: 'RL-765431-17.pdf · RL Order Type: DI Order' },
        received_date: '2026-10-19', po_no: '7654321', contract_no: 'RL-765431-17',
        reference_no: 'RL-765431-17', production_no: 'RL765432117', customer_release_no: 'RL765432117',
        order_type: '正单', shipping_item: '7654001',
        customer_label: 'SSCC Barcode labeled on master carton', customer_country: 'Example Retailer',
        customer_name: 'Example Retailer', country: '', product_no: '76540010069', product_name_zh: '',
        product_name_en: 'Toy Example Robot', quantity: '480', units_per_carton: '6', carton_count: '80',
        standard: '', unit_price_hkd: '', amount_hkd: '', packaging: '', line_q: '', customer_q: '',
        requested_ship_date: '', input_template: 'HUAKANG_A_360_PO_RELEASE_V1',
        target_template: 'HEYUAN_BUSINESS_UNIFIED_HUAKANG_A_V4', item_sheet_name: 'ITEM表',
        source_po_file_name: 'RL-765431-17.pdf',
      }],
    })
    const wrapper = mount(CustomerOrderCenterWorkspace, {
      props: { activeSection: 'import', factoryId: 'huakang-a', factoryName: '华康A厂' },
    })
    await wrapper.get('[data-testid="customer-choice-360"]').trigger('click')
    const inputs = wrapper.findAll('input[type="file"]')
    for (const [index, file] of [new File(['po'], 'RL-765431-17.pdf'), new File(['schedule'], 'schedule.xlsx')].entries()) {
      Object.defineProperty(inputs[index]!.element, 'files', { configurable: true, value: [file] })
      await inputs[index]!.trigger('change')
    }
    await wrapper.findAll('button').find((button) => button.text().includes('解析并进入预览'))!.trigger('click')
    await flushPromises()
    await wrapper.setProps({ activeSection: 'preview' })
    const panel = wrapper.get('[data-testid="360-number-label-preview"]')
    expect(panel.findAll('tbody td').map((cell) => cell.text())).toEqual([
      '76540010069', '7654001', '正单RL-765431-17.pdf · RL Order Type: DI Order', 'RL765432117', 'RL-765431-17', 'RL-765431-17', '7654321',
      expect.stringContaining('SSCC Barcode labeled on master carton'),
    ])
    expect(panel.text()).toContain('第3页')
    expect(panel.text()).toContain('备料单可在导出的排期中选择')
    expect(panel.text()).toContain('保留完整产品编号')
    await wrapper.get('input[placeholder="填写产品编号"]').setValue('00123450067')
    expect(panel.findAll('tbody td')[0]!.text()).toBe('00123450067')
    expect(panel.findAll('tbody td')[1]!.text()).toContain('生成时重新匹配出货货号')
    expect(panel.findAll('tbody td')[1]!.text()).not.toContain('7654001')
    await wrapper.get('input[placeholder="填写产品编号"]').setValue('')
    await wrapper.get('input[placeholder="填写出货货号"]').setValue('0000123')
    expect(panel.findAll('tbody td')[0]!.text()).toBe('76540010069')
    expect(panel.findAll('tbody td')[1]!.text()).toContain('0000123')
    expect(panel.findAll('tbody td')[1]!.text()).toContain('业务人工补录出货货号')
    await wrapper.setProps({ factoryId: 'huaxing', factoryName: '华兴厂' })
    await flushPromises()
    expect(wrapper.find('[data-testid="360-number-label-preview"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it('shows four independent customers in Huakang A and routes 360 with the Huakang A factory id', async () => {
    customerOrderApiMock.previewMappedBatch.mockResolvedValueOnce({
      preview_schema_version: 'customer-order-huakang-a-mapped-preview-v1',
      customer_code: '360',
      factory_id: 'huakang-a',
      po_file_name: 'RL-100-1.xls',
      po_file_names: ['RL-100-1.xls'],
      po_file_count: 1,
      schedule_file_name: '河源业务统一排期.xlsx',
      source_po_sha256: 'po',
      source_po_sha256s: ['po'],
      source_schedule_sha256: 'schedule',
      input_template: 'HUAKANG_A_360_PO_RELEASE_V1',
      target_template: 'HEYUAN_BUSINESS_UNIFIED_SCHEDULE_V1',
      output_file_name: '河源业务统一排期_360新单.xlsx',
      summary: { total: 0, valid: 0, warning: 0, blocked: 0 },
      rows: [],
      warnings: [],
    })
    const wrapper = mount(CustomerOrderCenterWorkspace, {
      props: {
        activeSection: 'import',
        factoryId: 'huakang-a',
        factoryName: '华康A厂',
      },
    })

    const customerButtons = wrapper.findAll('[data-testid^="customer-choice-"]')
    expect(customerButtons).toHaveLength(4)
    expect(customerButtons.map((button) => button.text())).toEqual(
      expect.arrayContaining([
        expect.stringContaining('360'),
        expect.stringContaining('Green Toys'),
        expect.stringContaining('HeadStart'),
      ]),
    )
    expect(wrapper.text()).not.toContain('BuzzBee')

    await wrapper.get('[data-testid="customer-choice-360"]').trigger('click')
    const inputs = wrapper.findAll('input[type="file"]')
    expect(inputs[0]!.attributes('accept')).toBe('.pdf,.xls,.xlsx,.xlsm')
    expect(inputs[1]!.attributes('accept')).toBe('.xlsx')
    const po = new File(['po'], 'RL-100-1.xls')
    const schedule = new File(['schedule'], '河源业务统一排期.xlsx')
    Object.defineProperty(inputs[0]!.element, 'files', { configurable: true, value: [po] })
    Object.defineProperty(inputs[1]!.element, 'files', { configurable: true, value: [schedule] })
    await inputs[0]!.trigger('change')
    await inputs[1]!.trigger('change')
    const parseButton = wrapper.findAll('button').find((button) => button.text().includes('解析并进入预览'))
    await parseButton!.trigger('click')
    await flushPromises()

    expect(customerOrderApiMock.previewMappedBatch).toHaveBeenLastCalledWith(
      '360',
      [po],
      schedule,
      expect.any(String),
      'huakang-a',
    )
  })

  it('uses image PO input for Green Toys and PDF input for HeadStart', async () => {
    const wrapper = mount(CustomerOrderCenterWorkspace, {
      props: {
        activeSection: 'import',
        factoryId: 'huakang-a',
        factoryName: '华康A厂',
      },
    })

    await wrapper.get('[data-testid="customer-choice-green-toys"]').trigger('click')
    let inputs = wrapper.findAll('input[type="file"]')
    expect(inputs[0]!.attributes('accept')).toBe('.html,.htm,.png,.jpg,.jpeg')
    expect(inputs[1]!.attributes('accept')).toBe('.xlsx')

    await wrapper.get('[data-testid="customer-choice-headstart"]').trigger('click')
    inputs = wrapper.findAll('input[type="file"]')
    expect(inputs[0]!.attributes('accept')).toBe('.pdf')
    expect(inputs[1]!.attributes('accept')).toBe('.xlsx')
  })

  it('offers INDEX, JAZAWARES, MAXX and STROTTMAN external orders in Huakang D', () => {
    expect(workspaceSource).toContain("'huakang-c': [")
    expect(workspaceSource).toContain("CUSTOMER_PROFILES_BY_FACTORY['huakang-d'] = CUSTOMER_PROFILES_BY_FACTORY['huakang-c']")
    expect(workspaceSource).toContain("CUSTOMER_PROFILES_BY_FACTORY['huakang-c'] = []")
    for (const template of [
      'HUAKANG_C_INDEX_NEW_ORDER_V1',
      'HUAKANG_C_JAZWARES_NEW_ORDER_V1',
      'HUAKANG_C_MAXX_NEW_ORDER_V1',
      'HUAKANG_C_STROTTMAN_NEW_ORDER_V1',
    ]) {
      expect(workspaceSource).toContain(template)
    }
    expect(workspaceSource).not.toContain("code: 'jp'")
  })

  it('shows six external customers without JP in Huakang D and routes INDEX with Huakang D scope', async () => {
    customerOrderApiMock.previewMappedBatch.mockResolvedValueOnce({
      preview_schema_version: 'customer-order-huakang-c-mapped-preview-v1',
      customer_code: 'index',
      factory_id: 'huakang-d',
      po_file_name: 'INDEX PO.pdf',
      po_file_names: ['INDEX PO.pdf'],
      po_file_count: 1,
      schedule_file_name: '河源业务统一排期.xlsx',
      source_po_sha256: 'po',
      source_po_sha256s: ['po'],
      source_schedule_sha256: 'schedule',
      input_template: 'HUAKANG_C_INDEX_PO_V1',
      target_template: 'HEYUAN_BUSINESS_UNIFIED_SCHEDULE_V1',
      output_file_name: '河源业务统一排期_INDEX新单.xlsx',
      summary: { total: 0, valid: 0, warning: 0, blocked: 0 },
      rows: [],
      warnings: [],
    })
    const wrapper = mount(CustomerOrderCenterWorkspace, {
      props: {
        activeSection: 'import',
        factoryId: 'huakang-d',
        factoryName: '华康D厂',
      },
    })

    const customerButtons = wrapper.findAll('[data-testid^="customer-choice-"]')
    expect(customerButtons).toHaveLength(7)
    expect(customerButtons.map((button) => button.text())).toEqual(
      expect.arrayContaining([
        expect.stringContaining('INDEX'),
        expect.stringContaining('JAZAWARES'),
        expect.stringContaining('MAXX'),
        expect.stringContaining('STROTTMAN'),
        expect.stringContaining('迪士尼'),
        expect.stringContaining('优必选'),
        expect.stringContaining('施信'),
      ]),
    )
    expect(wrapper.text()).not.toContain('BuzzBee')
    expect(wrapper.find('[data-testid="customer-choice-jp"]').exists()).toBe(false)

    await wrapper.get('[data-testid="customer-choice-index"]').trigger('click')
    const inputs = wrapper.findAll('input[type="file"]')
    expect(inputs[0]!.attributes('accept')).toBe('.pdf,.xls,.xlsx,.xlsm')
    expect(inputs[1]!.attributes('accept')).toBe('.xlsx')
    const po = new File(['po'], 'INDEX PO.pdf')
    const schedule = new File(['schedule'], '河源业务统一排期.xlsx')
    Object.defineProperty(inputs[0]!.element, 'files', { configurable: true, value: [po] })
    Object.defineProperty(inputs[1]!.element, 'files', { configurable: true, value: [schedule] })
    await inputs[0]!.trigger('change')
    await inputs[1]!.trigger('change')
    const parseButton = wrapper.findAll('button').find((button) => button.text().includes('解析并进入预览'))
    await parseButton!.trigger('click')
    await flushPromises()

    expect(customerOrderApiMock.previewMappedBatch).toHaveBeenLastCalledWith(
      'index',
      [po],
      schedule,
      expect.any(String),
      'huakang-d',
    )
  })

  it('does not offer external customer profiles from the Huakang C workspace', () => {
    const wrapper = mount(CustomerOrderCenterWorkspace, {
      props: {
        activeSection: 'import',
        factoryId: 'huakang-c',
        factoryName: '华康C厂',
      },
    })

    expect(wrapper.findAll('[data-testid^="customer-choice-"]')).toHaveLength(0)
  })

  it.each([['', ''], ['true', ''], ['', 'test-copy']])('keeps the PO bridge disabled without both build flags (%s, %s)', (enabled, release) => {
    vi.stubEnv('VITE_CUTTING_PO_TEST_BRIDGE', enabled)
    vi.stubEnv('VITE_CUTTING_ACCEPTANCE_RELEASE', release)
    expect(isCuttingPoTestBridgeEnabled()).toBe(false)
    const view = mount(CustomerOrderCenterWorkspace, { props: { activeSection: 'import', factoryId: 'huakang-c', factoryName: '华康C' } })
    expect(view.findAll('[data-testid^="customer-choice-"]')).toHaveLength(0)
    view.unmount()
  })

  it('offers four legacy customers only in the opted-in C copy and previews with C scope', async () => {
    vi.stubEnv('VITE_CUTTING_PO_TEST_BRIDGE', 'true')
    vi.stubEnv('VITE_CUTTING_ACCEPTANCE_RELEASE', 'test-copy')
    const view = mount(CustomerOrderCenterWorkspace, { props: { activeSection: 'import', factoryId: 'huakang-c', factoryName: '华康C' } })
    expect(view.findAll('[data-testid^="customer-choice-"]')).toHaveLength(4)
    expect(view.find('[data-testid="customer-choice-ubtech"]').exists()).toBe(false)
    await view.get('[data-testid="customer-choice-index"]').trigger('click')
    const files = [new File(['synthetic'], 'TEST-PO.pdf'), new File(['synthetic'], 'TEST-SCHEDULE.xlsx')]
    const inputs = view.findAll('input[type="file"]')
    for (const [index, file] of files.entries()) {
      Object.defineProperty(inputs[index]!.element, 'files', { configurable: true, value: [file] })
      await inputs[index]!.trigger('change')
    }
    await view.findAll('button').find(button => button.text().includes('解析并进入预览'))!.trigger('click')
    await flushPromises()
    expect(customerOrderApiMock.previewMappedBatch).toHaveBeenLastCalledWith('index', [files[0]], files[1], expect.any(String), 'huakang-c')
    const d = mount(CustomerOrderCenterWorkspace, { props: { activeSection: 'import', factoryId: 'huakang-d', factoryName: '华康D' } })
    expect(d.findAll('[data-testid^="customer-choice-"]')).toHaveLength(7)
    d.unmount(); view.unmount()
  })

  it.each([
    ['disney', 'mismatched-response'], ['disney', 'factory-switch'],
    ['seasons', 'mismatched-response'], ['seasons', 'factory-switch'],
  ])('rejects %s preview crossing factory scope: %s', async (customerCode, scenario) => {
    let resolvePreview!: (value: unknown) => void
    customerOrderApiMock.previewMappedBatch.mockReturnValueOnce(new Promise((resolve) => { resolvePreview = resolve }))
    const wrapper = mount(CustomerOrderCenterWorkspace, {
      props: { activeSection: 'import', factoryId: 'huakang-d', factoryName: '华康D' },
    })
    await wrapper.get(`[data-testid="customer-choice-${customerCode}"]`).trigger('click')
    const inputs = wrapper.findAll('input[type="file"]')
    for (const [index, file] of [new File(['po'], 'Disney.pdf'), new File(['xlsx'], 'D.xlsx')].entries()) {
      Object.defineProperty(inputs[index]!.element, 'files', { configurable: true, value: [file] })
      await inputs[index]!.trigger('change')
    }
    await wrapper.findAll('button').find((button) => button.text().includes('解析并进入预览'))!.trigger('click')
    expect(wrapper.get('[role="progressbar"]').attributes('aria-busy')).toBe('true')
    expect(wrapper.get('[role="progressbar"]').attributes('aria-valuenow')).toBeUndefined()
    if (scenario === 'factory-switch') await wrapper.setProps({ factoryId: 'huaxing' })
    resolvePreview({ factory_id: scenario === 'factory-switch' ? 'huakang-d' : 'huaxing', rows: [] })
    await flushPromises()
    if (scenario === 'mismatched-response') expect(wrapper.text()).toContain('已拒绝展示')
    expect(wrapper.get('[role="progressbar"]').attributes('aria-valuenow')).toBe('0')
    expect(wrapper.emitted('navigate')).toBeUndefined()
    await wrapper.setProps({ activeSection: 'schedule' })
    await flushPromises()
    expect(wrapper.get('[data-testid="customer-order-ledger"]').text()).toContain('当前筛选范围没有订单记录。')
    expect(customerOrderLedgerApiMock.list).toHaveBeenLastCalledWith(scenario === 'factory-switch' ? 'huaxing' : 'huakang-d', expect.objectContaining({ view: 'all' }))
    wrapper.unmount()
  })

  it.each([['huakang-d', 'disney'], ['huaxing', 'disney'], ['huakang-d', 'ubtech'], ['huakang-d', 'seasons'], ['huaxing', 'seasons'], ['huaxing', 'zuru'], ['huakang-a', 'zuru']])('keeps mapped preview/export isolated while the persisted schedule remains an empty real ledger', async (factoryId, customerCode) => {
    const targetTemplate = customerCode === 'seasons'
      ? (factoryId === 'huakang-d' ? 'HEYUAN_BUSINESS_UNIFIED_REGIONAL_V3' : 'HEYUAN_BUSINESS_UNIFIED_SCHEDULE_V1')
      : customerCode === 'ubtech'
        ? 'HEYUAN_BUSINESS_UNIFIED_HUAKANG_D_UBTECH_V1'
        : factoryId === 'huakang-d'
          ? 'HEYUAN_BUSINESS_UNIFIED_HUAKANG_D_DISNEY_V1' : 'HEYUAN_BUSINESS_UNIFIED_HUAXING_V2'
    const preview = {
      warehouse_sync: { status: 'SUCCESS', batch_id: 'warehouse-source', message: '上传排期已同步' },
      customer_code: customerCode, factory_id: factoryId, preview_fingerprint: `${factoryId}-fingerprint`,
      po_file_count: 1, po_file_names: ['Disney.pdf'], po_file_name: 'Disney.pdf',
      schedule_file_name: 'schedule.xlsx', output_file_name: 'disney-new.xlsx',
      input_template: 'DISNEY', target_template: targetTemplate,
      summary: { total: 1, valid: 1, warning: 0, blocked: 0 }, warnings: [],
      rows: [{
        id: 'disney-1', status: 'valid', status_label: '可导出',
        issues: customerCode === 'ubtech' ? [{
          severity: 'warning', code: 'ubtech_ship_date_review', field: 'requested_ship_date',
          message: '默认使用PO需求日期，可按客户最新要求更正。', skip_key: 'date-key',
          can_edit: true, edit_field: 'requested_ship_date', edit_label: '客要求走货期', edit_input_type: 'date',
          can_skip: true, skip_label: '',
        }] : [], lineage: {},
        received_date: '2026-09-08', po_no: 'DISNEY-FACTORY-PO', contract_no: '',
        customer_country: '迪士尼 / DLR', customer_name: '迪士尼', product_no: '1000128076',
        product_name_zh: `${factoryId}产品`, product_name_en: 'MICKEY', quantity: '2502',
        units_per_carton: '6', carton_count: '417', standard: '', unit_price_hkd: '', amount_hkd: '',
        packaging: '', line_q: '', customer_q: '', requested_ship_date: '2026-11-30',
        input_template: 'DISNEY', target_template: targetTemplate, item_sheet_name: 'ITEM表',
        source_po_file_name: 'Disney.pdf',
      }],
    }
    customerOrderApiMock.previewMappedBatch.mockResolvedValueOnce(preview)
    customerOrderApiMock.exportMappedBatch.mockResolvedValueOnce({
      warehouseSync: { status: 'SUCCESS', batch_id: 'warehouse-final', message: '最终排期已同步' },
      blob: new Blob(['xlsx']), fileName: 'disney-new.xlsx', passwordRequired: false,
    })
    const wrapper = mount(CustomerOrderCenterWorkspace, {
      props: { activeSection: 'import', factoryId, factoryName: factoryId },
    })
    expect(wrapper.findAll(`[data-testid="customer-choice-${customerCode}"]`)).toHaveLength(1)
    await wrapper.get(`[data-testid="customer-choice-${customerCode}"]`).trigger('click')
    const inputs = wrapper.findAll('input[type="file"]')
    expect(inputs[0]!.attributes('accept')).toBe(customerCode === 'zuru' ? '.pdf,.xlsx' : customerCode === 'seasons' ? '.pdf,.xls,.xlsx,.xlsm' : '.pdf')
    const po = new File(['po'], 'Disney.pdf')
    const schedule = new File(['schedule'], 'schedule.xlsx')
    for (const [index, file] of [po, schedule].entries()) {
      Object.defineProperty(inputs[index]!.element, 'files', { configurable: true, value: [file] })
      await inputs[index]!.trigger('change')
    }
    await wrapper.findAll('button').find((button) => button.text().includes('解析并进入预览'))!.trigger('click')
    await flushPromises()
    expect(customerOrderApiMock.previewMappedBatch).toHaveBeenLastCalledWith(customerCode, [po], schedule, expect.any(String), factoryId)
    if (customerCode === 'zuru') expect(wrapper.find('[data-testid="warehouse-schedule-sync"]').exists()).toBe(false)
    else expect(wrapper.get('[data-testid="warehouse-schedule-sync"]').text()).toContain('上传排期已同步')
    expect(customerOrderApiMock.synchronizeWarehouseSchedule).not.toHaveBeenCalled()
    await wrapper.setProps({ activeSection: 'preview' })
    if (customerCode === 'ubtech') {
      await wrapper.get('[data-testid="open-field-resolution"]').trigger('click')
      const dialog = wrapper.get('[data-testid="blocker-resolution-dialog"]')
      expect(dialog.text()).toContain('可选更正')
      expect(dialog.text()).toContain('不填写则使用PO原值')
      expect(dialog.find('[data-testid="select-all-skippable-issues"]').exists()).toBe(false)
      await dialog.get('[aria-label="关闭人工处理窗口"]').trigger('click')
    }
    await wrapper.get('[data-testid="preview-next-step"] .button').trigger('click')
    await flushPromises()
    expect(customerOrderApiMock.exportMappedBatch).toHaveBeenLastCalledWith(
      customerCode, [po], schedule, expect.any(String), 'disney-new.xlsx', factoryId,
      [], `${factoryId}-fingerprint`, '', [],
    )
    if (customerCode === 'zuru') expect(wrapper.find('[data-testid="warehouse-schedule-sync"]').exists()).toBe(false)
    else expect(wrapper.get('[data-testid="warehouse-schedule-sync"]').text()).toContain('最终排期已同步')
    expect(customerOrderApiMock.synchronizeWarehouseSchedule).not.toHaveBeenCalled()
    await wrapper.setProps({ activeSection: 'schedule' })
    await flushPromises()
    expect(wrapper.get('[data-testid="customer-order-ledger"]').text()).toContain('当前筛选范围没有订单记录。')
    expect(wrapper.text()).not.toContain('DISNEY-FACTORY-PO')
    expect(customerOrderLedgerApiMock.list).toHaveBeenLastCalledWith(factoryId, expect.objectContaining({ view: 'all' }))
    const otherFactory = factoryId === 'huaxing' ? 'huakang-d' : 'huaxing'
    await wrapper.setProps({ factoryId: otherFactory })
    await flushPromises()
    expect(customerOrderLedgerApiMock.list).toHaveBeenLastCalledWith(otherFactory, expect.objectContaining({ view: 'all' }))
    wrapper.unmount()
  })

  it('shows five Huadeng customers including Goliath and routes Spin through mapped APIs', async () => {
    customerOrderApiMock.previewMappedBatch.mockResolvedValueOnce({
      preview_schema_version: 'customer-order-huadeng-mapped-preview-v1',
      customer_code: 'spin',
      factory_id: 'huadeng',
      po_file_name: 'Spin PO.pdf',
      po_file_names: ['Spin PO.pdf'],
      po_file_count: 1,
      schedule_file_name: '河源业务统一排期.xlsx',
      source_po_sha256: 'po',
      source_po_sha256s: ['po'],
      source_schedule_sha256: 'schedule',
      input_template: 'HUADENG_SPIN_PO_V1',
      target_template: 'HEYUAN_BUSINESS_UNIFIED_SCHEDULE_V1',
      output_file_name: '河源业务统一排期_Spin新单.xlsx',
      summary: { total: 0, valid: 0, warning: 0, blocked: 0 },
      rows: [],
      warnings: [],
    })
    const wrapper = mount(CustomerOrderCenterWorkspace, {
      props: {
        activeSection: 'import',
        factoryId: 'huadeng',
        factoryName: '华登厂',
      },
    })

    expect(wrapper.findAll('[data-testid^="customer-choice-"]')).toHaveLength(5)
    expect(wrapper.text()).toContain('Casdon')
    expect(wrapper.text()).toContain('Jakks')
    expect(wrapper.text()).toContain('Simba')
    expect(wrapper.find('[data-testid="customer-choice-goliath"]').exists()).toBe(true)
    expect(wrapper.text()).toContain('Spin')
    expect(wrapper.find('[data-testid="customer-choice-spin-master"]').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('BuzzBee')

    await wrapper.get('[data-testid="customer-choice-spin"]').trigger('click')
    const inputs = wrapper.findAll('input[type="file"]')
    expect(inputs[0]!.attributes('accept')).toBe('.pdf,.xlsx,.xlsm')
    expect(inputs[1]!.attributes('accept')).toBe('.xlsx')
    const po = new File(['po'], 'Spin PO.pdf')
    const schedule = new File(['schedule'], '河源业务统一排期.xlsx')
    Object.defineProperty(inputs[0]!.element, 'files', { configurable: true, value: [po] })
    Object.defineProperty(inputs[1]!.element, 'files', { configurable: true, value: [schedule] })
    await inputs[0]!.trigger('change')
    await inputs[1]!.trigger('change')
    const parseButton = wrapper.findAll('button').find((button) => button.text().includes('解析并进入预览'))
    await parseButton!.trigger('click')
    await flushPromises()

    expect(customerOrderApiMock.previewMappedBatch).toHaveBeenLastCalledWith(
      'spin',
      [po],
      schedule,
      expect.any(String),
      'huadeng',
    )
  })

  it('uses a clear text link back to the sales-business module center', () => {
    expect(viewSource).toContain('aria-label="返回业务部模块中心"')
    expect(viewSource).toContain('<span>业务部模块中心</span>')
    expect(viewSource).not.toContain('<span class="order-nexus">Nexus</span>')
  })

  it('uses scoped motion tokens and reduced-motion feedback without fixed typography', () => {
    expect(workspaceSource).toMatch(/--order-motion-normal:\s*[^;]+;/)
    expect(workspaceSource).toContain('var(--order-motion-normal)')
    expect(workspaceSource).toContain('@keyframes order-rise-in')
    expect(workspaceSource).toContain('@keyframes order-drop-pulse')
    expect(workspaceSource).toContain('@media (prefers-reduced-motion: reduce)')
    // Readable type, line wrapping and actual density are checked in browser/design review.
    expect(read('src/styles/customer-order-center-shell.css')).toContain('@keyframes order-main-enter')
  })

  it('renders the reference-inspired dashboard and navigates to the import flow', async () => {
    const wrapper = mount(CustomerOrderCenterWorkspace, {
      props: {
        activeSection: 'dashboard',
        factoryId: 'huaxing',
        factoryName: '华兴厂',
      },
    })

    expect(wrapper.get('[data-testid="order-dashboard"]').text()).toContain('客户订单中心')
    expect(wrapper.text()).toContain('流程 01')
    expect(wrapper.text()).toContain('流程 02')
    expect(wrapper.text()).toContain('已保存订单与走货台账')

    const importButton = wrapper.findAll('button').find((button) => button.text().includes('进入PO导入'))
    expect(importButton).toBeDefined()
    await importButton!.trigger('click')
    expect(wrapper.emitted('navigate')).toContainEqual(['import'])
  })

  it('shows PO mapping, full lineage, monthly delivery schedule and read-only production feedback', async () => {
    const wrapper = mount(CustomerOrderCenterWorkspace, {
      props: {
        activeSection: 'import',
        factoryId: 'huaxing',
        factoryName: '华兴厂',
      },
    })

    expect(wrapper.get('[data-testid="order-import"]').text()).toContain('导入客户原始 PO')
    expect(wrapper.text()).toContain('导入客户现有排期')
    expect(wrapper.text()).toContain('先选择 华兴厂 的客户')
    expect(wrapper.text()).toContain('BuzzBee')
    expect(wrapper.text()).toContain('Dickie')
    expect(wrapper.text()).toContain('彩星')
    expect(workspaceSource).toContain('WMC读取首页双语PO区')
    expect(workspaceSource).toContain('WMU从首页复用货号、品名及装箱数')
    expect(workspaceSource).toContain('按PO Attached逐行生成S/C与Walmart PO子订单')
    expect(workspaceSource).toContain('仅明确标注印尼的资料另行处理')
    expect(workspaceSource).toContain('源排期文件未被覆盖')
    expect(workspaceSource).toContain('ITEM去向')

    expect(wrapper.find('.prototype-badge').text()).toContain('华兴厂')
    expect(wrapper.text()).toContain('解析并进入预览')
    expect(workspaceSource).toContain('customerOrderApi.previewBuzzbeeBatch')
    expect(workspaceSource).toContain('customerOrderApi.exportBuzzbeeBatch')
    expect(workspaceSource).toContain('customerOrderApi.previewDickieBatch')
    expect(workspaceSource).toContain('customerOrderApi.exportDickieBatch')
    expect(workspaceSource).toContain('customerOrderApi.previewCaixingBatch')
    expect(workspaceSource).toContain('customerOrderApi.exportCaixingBatch')
    expect(workspaceSource).toContain('downloadGeneratedSchedule')
    expect(wrapper.text()).toContain('批量选择PO')
    expect(wrapper.get('input[type="file"][multiple]').exists()).toBe(true)

    await wrapper.setProps({ activeSection: 'preview' })
    const headings = wrapper.findAll('th').map((cell) => cell.text())
    for (const field of [
      '来单日期',
      'P/O#',
      'Contract No.',
      '客名/国家',
      '产品编号',
      '中文名称',
      '产品名称',
      '数量',
      '装箱数',
      '箱数',
      '国家标准',
      '单价HK',
      '金额HK',
      '包装',
      '行Q',
      '客Q',
      '客要求走货期',
    ]) {
      expect(headings).toContain(field)
    }

    const generateButton = wrapper.findAll('button').find((button) => button.text().includes('生成客户排期'))
    expect(generateButton).toBeDefined()
    expect((generateButton!.element as HTMLButtonElement).disabled).toBe(true)
    expect(wrapper.text()).toContain('尚未建立真实预览批次')
    expect(wrapper.text()).toContain('显示 0 / 0 条')

    await wrapper.setProps({ activeSection: 'schedule' })
    await flushPromises()
    const scheduleView = wrapper.get('[data-testid="order-schedule"]')
    expect(scheduleView.text()).toContain('华兴厂总排期')
    expect(scheduleView.text()).toContain('仅展示本厂各客户订单的公共字段、发送状态和走货数量。')
    expect(scheduleView.text()).toContain('当前筛选范围没有订单记录。')
    expect(scheduleView.text()).not.toContain('0009382481')
    expect(scheduleView.text()).not.toContain('生产未完成')
  })

  it('accepts an EDU PDF and sends the original with the unified XLSX schedule', async () => {
    customerOrderApiMock.previewMappedBatch.mockResolvedValueOnce({
      customer_code: 'edu', factory_id: 'huaxing', preview_fingerprint: 'edu-pdf',
      po_file_count: 1, po_file_names: ['EDU.pdf'], po_file_name: 'EDU.pdf', schedule_file_name: 'EDU.xlsx',
      input_template: 'EDU', target_template: 'HEYUAN_BUSINESS_UNIFIED_HUAXING_V2',
      summary: { total: 0, valid: 0, warning: 0, blocked: 0 }, rows: [], warnings: [],
    })
    const wrapper = mount(CustomerOrderCenterWorkspace, { props: {
      activeSection: 'import', factoryId: 'huaxing', factoryName: '华兴',
    } })
    await wrapper.get('[data-testid="customer-choice-edu"]').trigger('click')
    const inputs = wrapper.findAll('input[type="file"]')
    expect(inputs[0]!.attributes('accept')).toContain('.pdf')
    expect(inputs[1]!.attributes('accept')).toBe('.xlsx')
    const pdf = new File(['%PDF-original'], 'EDU.pdf', { type: 'application/pdf' })
    for (const [index, file] of [pdf, new File(['xlsx'], 'EDU.xlsx')].entries()) {
      Object.defineProperty(inputs[index]!.element, 'files', { configurable: true, value: [file] })
      await inputs[index]!.trigger('change')
    }
    await wrapper.findAll('button').find(b => b.text().includes('解析并进入预览'))!.trigger('click')
    await flushPromises()
    expect(customerOrderApiMock.previewMappedBatch).toHaveBeenCalled()
    const [customer, files] = customerOrderApiMock.previewMappedBatch.mock.calls[0]!
    expect(customer).toBe('edu')
    expect(files[0]).toBe(pdf)
    expect(wrapper.text()).not.toContain('PO 只支持 .xls')
    wrapper.unmount()
  })

  it('uses the unified xlsx schedule for Caixing', async () => {
    const wrapper = mount(CustomerOrderCenterWorkspace, {
      props: {
        activeSection: 'import',
        factoryId: 'huaxing',
        factoryName: '华兴厂',
      },
    })

    const scheduleInputBeforeSelection = wrapper.findAll('input[type="file"]')[1]!
    expect(scheduleInputBeforeSelection.attributes('accept')).toBe('.xlsx')

    await wrapper.get('[data-testid="customer-choice-caixing"]').trigger('click')
    const scheduleInput = wrapper.findAll('input[type="file"]')[1]!
    expect(scheduleInput.attributes('accept')).toBe('.xlsx')
    Object.defineProperty(scheduleInput.element, 'files', {
      configurable: true,
      value: [new File(['schedule'], '河源业务统一排期.xlsx')],
    })
    await scheduleInput.trigger('change')

    expect(wrapper.text()).toContain('河源业务统一排期.xlsx')
  })

  it('offers a single-preview formal-PO reconciliation picker and submits its revision controls', async () => {
    customerOrderApiMock.previewBuzzbeeBatch.mockResolvedValueOnce({
      customer_code: 'buzzbee', factory_id: 'huaxing', preview_fingerprint: 'formal-preview',
      po_file_count: 1, po_file_names: ['PO.xlsx'], po_file_name: 'PO.xlsx', schedule_file_name: 'schedule.xlsx',
      output_file_name: 'schedule.xlsx', input_template: 'BUZZBEE_WALMART_WMC_INLINE_V1', target_template: 'BUZZBEE_PRODUCTION_SCHEDULE_V1',
      summary: { total: 1, valid: 1, warning: 0, blocked: 0 }, warnings: [],
      rows: [{ id: 'preview-line', status: 'valid', status_label: '有效', issues: [], lineage: {}, received_date: '2026-09-14', po_no: 'FORMAL-001', contract_no: '', customer_country: 'BuzzBee', customer_name: 'BuzzBee', product_no: '000123', product_name_zh: '产品', product_name_en: 'Product', quantity: '0100', units_per_carton: '', carton_count: '', standard: '', unit_price_hkd: '', amount_hkd: '', packaging: '', line_q: '', customer_q: '', requested_ship_date: '2026-10-01', input_template: 'BUZZBEE_WALMART_WMC_INLINE_V1', target_template: 'BUZZBEE_PRODUCTION_SCHEDULE_V1', item_sheet_name: '', source_po_file_name: 'PO.xlsx' }],
    })
    customerOrderLedgerApiMock.list
      .mockResolvedValueOnce({
        items: [
          { id: 'existing-1', factory_id: 'huaxing', customer_code: 'buzzbee', customer_name: 'BuzzBee', reference_no: 'SUP-001', product_no: '000123', quantity: '0100', shipped_quantity: '0000', remaining_quantity: '0100', status: 'active', version: 1, revision: 7, dispatch_status: 'sent', data: {}, created_at: '', updated_at: '' },
          { id: 'cancelled-1', factory_id: 'huaxing', customer_code: 'buzzbee', customer_name: 'BuzzBee', reference_no: 'CANCEL-001', product_no: '000123', quantity: '0100', shipped_quantity: '0000', remaining_quantity: '0100', status: 'cancelled', version: 1, revision: 1, dispatch_status: 'unsent', data: {}, created_at: '', updated_at: '' },
          { id: 'wrong-product', factory_id: 'huaxing', customer_code: 'buzzbee', customer_name: 'BuzzBee', reference_no: 'OTHER-001', product_no: '000124', quantity: '0100', shipped_quantity: '0000', remaining_quantity: '0100', status: 'active', version: 1, revision: 1, dispatch_status: 'unsent', data: {}, created_at: '', updated_at: '' },
        ], total: 101, page: 1, page_size: 50, customers: [],
      })
      .mockResolvedValueOnce({
        items: [{ id: 'existing-search', factory_id: 'huaxing', customer_code: 'buzzbee', customer_name: 'BuzzBee', reference_no: 'SUP-SEARCH', product_no: '000123', quantity: '0100', shipped_quantity: '0000', remaining_quantity: '0100', status: 'active', version: 1, revision: 8, dispatch_status: 'sent', data: {}, created_at: '', updated_at: '' }], total: 101, page: 1, page_size: 50, customers: [],
      })
      .mockResolvedValueOnce({
        items: [{ id: 'existing-next', factory_id: 'huaxing', customer_code: 'buzzbee', customer_name: 'BuzzBee', reference_no: 'SUP-NEXT', product_no: '000123', quantity: '0100', shipped_quantity: '0000', remaining_quantity: '0100', status: 'active', version: 1, revision: 9, dispatch_status: 'sent', data: {}, created_at: '', updated_at: '' }], total: 101, page: 2, page_size: 50, customers: [],
      })
    customerOrderLedgerApiMock.importConfirmed.mockResolvedValueOnce({ items: [], created_count: 0, existing_count: 0, reconciled_count: 1 })
    const wrapper = mount(CustomerOrderCenterWorkspace, { props: { activeSection: 'import', factoryId: 'huaxing', factoryName: '华兴厂' } })
    await wrapper.get('[data-testid="customer-choice-buzzbee"]').trigger('click')
    const inputs = wrapper.findAll('input[type="file"]')
    Object.defineProperty(inputs[0]!.element, 'files', { configurable: true, value: [new File(['po'], 'PO.xlsx')] })
    Object.defineProperty(inputs[1]!.element, 'files', { configurable: true, value: [new File(['schedule'], 'schedule.xlsx')] })
    await inputs[0]!.trigger('change')
    await inputs[1]!.trigger('change')
    await wrapper.findAll('button').find((button) => button.text().includes('解析并进入预览'))!.trigger('click')
    await flushPromises()
    await wrapper.setProps({ activeSection: 'preview' })
    const card = wrapper.get('[data-testid="order-reconciliation-card"]')
    expect(card.text()).toContain('关联已有订单')
    await card.get('input[type="checkbox"]').setValue(true)
    await flushPromises()
    const select = card.get('select')
    expect(select.text()).toContain('SUP-001 · 000123 · 数量 0100')
    expect(select.text()).not.toContain('CANCEL-001')
    expect(select.text()).not.toContain('OTHER-001')
    await card.get('input[type="search"]').setValue('SUP')
    await card.findAll('button').find((button) => button.text() === '搜索已有订单')!.trigger('click')
    await flushPromises()
    expect(customerOrderLedgerApiMock.list).toHaveBeenLastCalledWith('huaxing', expect.objectContaining({ q: 'SUP', page: 1 }))
    expect(select.text()).toContain('SUP-SEARCH · 000123 · 数量 0100')
    await card.findAll('button').find((button) => button.text() === '下一页')!.trigger('click')
    await flushPromises()
    expect(customerOrderLedgerApiMock.list).toHaveBeenLastCalledWith('huaxing', expect.objectContaining({ q: 'SUP', page: 2 }))
    expect(select.text()).toContain('SUP-NEXT · 000123 · 数量 0100')
    await select.setValue('existing-next')
    await card.get('textarea').setValue('正式 PO 已核对数量与交期')
    await wrapper.findAll('button').find((button) => button.text().includes('保存到订单台账'))!.trigger('click')
    await flushPromises()
    const payload = customerOrderLedgerApiMock.importConfirmed.mock.calls[0]![1] as FormData
    expect(payload.get('reconcile_line_id')).toBe('existing-next')
    expect(payload.get('expected_revision')).toBe('9')
    expect(payload.get('reconciliation_reason')).toBe('正式 PO 已核对数量与交期')
    expect(wrapper.text()).toContain('订单已关联并更新原订单')
    expect(wrapper.emitted('navigate')).not.toContainEqual(['ledger'])
    expect(wrapper.find('[data-testid="order-preview"]').exists()).toBe(true)
    expect(wrapper.findAll('button').find(button => button.text().includes('生成客户排期'))!.attributes('disabled')).toBeUndefined()
  })

  it('shows duplicate warnings and editable per-PO prices without blocking an empty optional value', async () => {
    // Synthetic mixed-price orders preserve the partial-price correction case.
    customerOrderApiMock.previewDickieBatch.mockResolvedValueOnce({
      customer_code: 'dickie', factory_id: 'huaxing', preview_fingerprint: 'dickie-fingerprint',
      po_file_count: 1, po_file_names: ['Dickie.pdf'], po_file_name: 'Dickie.pdf',
      schedule_file_name: 'schedule.xlsx', output_file_name: 'dickie-new.xlsx',
      input_template: 'DICKIE', target_template: 'HEYUAN_BUSINESS_UNIFIED_HUAXING_V2',
      summary: { total: 1, valid: 0, warning: 1, blocked: 0 }, warnings: [],
      rows: [{
        id: 'dickie-1', status: 'warning', status_label: '需核对',
        issues: [
          { severity: 'warning', code: 'duplicate_order_warning', field: 'contract_no', message: '重复订单，导出红字', can_skip: false, skip_key: '', skip_label: '' },
          { severity: 'warning', code: 'missing_po_unit_prices', field: 'unit_price_hkd', message: '部分PO单价待核对', can_skip: true, skip_key: 'price-key', skip_label: '', can_edit: true, edit_field: 'po_unit_prices', edit_label: '各PO单价(HKD)', edit_input_type: 'textarea' },
        ], lineage: {}, received_date: '2026-10-15', po_no: '710000001/10\n710000002/10', contract_no: '',
        production_no: '720000001/10 240pc', date_code: '00042', price_basis: 'incomplete',
        price_details_text: 'PO 710000001/10：240 × 12.50 HKD\nPO 710000002/10：720 × 待核对 HKD',
        customer_country: 'Dickie', customer_name: 'Dickie', product_no: '765432109',
        product_name_zh: '测试玩具套装', product_name_en: 'Example Toy Set', quantity: '960', units_per_carton: '8',
        carton_count: '120', standard: '', unit_price_hkd: '', amount_hkd: '', packaging: '', line_q: '', customer_q: '',
        requested_ship_date: '2030-03-15', input_template: 'DICKIE', target_template: 'HEYUAN_BUSINESS_UNIFIED_HUAXING_V2',
        item_sheet_name: 'ITEM表', source_po_file_name: 'Dickie.pdf',
      }],
    })
    const wrapper = mount(CustomerOrderCenterWorkspace, { props: { activeSection: 'import', factoryId: 'huaxing', factoryName: '华兴厂' } })
    await wrapper.get('[data-testid="customer-choice-dickie"]').trigger('click')
    const inputs = wrapper.findAll('input[type="file"]')
    for (const [index, file] of [new File(['po'], 'Dickie.pdf'), new File(['xlsx'], 'schedule.xlsx')].entries()) {
      Object.defineProperty(inputs[index]!.element, 'files', { configurable: true, value: [file] })
      await inputs[index]!.trigger('change')
    }
    await wrapper.findAll('button').find(button => button.text().includes('解析并进入预览'))!.trigger('click')
    await flushPromises()
    await wrapper.setProps({ activeSection: 'preview' })
    expect(wrapper.get('[data-testid="duplicate-advisory"]').text()).toContain('红色字体')
    const extras = wrapper.get('[data-testid="customer-order-extra-fields"]')
    expect(extras.text()).toContain('00042')
    expect(extras.text()).toContain('12.50')
    expect(wrapper.get('[data-testid="preview-next-step"] .button').attributes('disabled')).toBeUndefined()
    await wrapper.get('[data-testid="open-field-resolution"]').trigger('click')
    const dialog = wrapper.get('[data-testid="blocker-resolution-dialog"]')
    expect(dialog.findAll('textarea').length).toBeGreaterThan(0)
    expect(dialog.text()).toContain('各PO单价(HKD)')
    const priceInput = dialog.findAll('textarea').find(input => input.attributes('placeholder')?.includes('各PO单价'))!
    expect(priceInput.exists()).toBe(true)
    await priceInput.setValue('710000002/10=18.75')
    expect(extras.text()).toContain('原单识别明细')
    expect(extras.text()).toContain('保存和导出时校验并计算金额')
    expect(extras.text()).toContain('710000002/10=18.75')
  })

  it('recalculates EDU cartons when manually editing packing without changing source facts', async () => {
    const issue = { severity: 'warning', code: 'edu_case_pack', field: 'units_per_carton', message: '装箱数可补录',
      can_skip: true, skip_key: 'edu-1|edu_case_pack|units_per_carton', skip_label: '', can_edit: true,
      edit_field: 'units_per_carton', edit_label: '装箱数', edit_input_type: 'number' }
    const row = { id: 'edu-1', status: 'warning', status_label: '需复核', received_date: '2026-10-16',
      po_no: 'P1', contract_no: 'C1', customer_country: 'EDU', customer_name: 'EDU', country: '',
      product_no: 'F12-AA123-B456', product_name_zh: '', product_name_en: '', quantity: '1000',
      units_per_carton: '', carton_count: '', standard: '', unit_price_hkd: '', amount_hkd: '', packaging: '',
      line_q: '', customer_q: '', requested_ship_date: '', input_template: 'EDU', target_template: 'EDU',
      item_sheet_name: 'ITEM表', source_po_file_name: 'PO.xls', lineage: {}, issues: [issue] }
    customerOrderApiMock.previewMappedBatch.mockResolvedValueOnce({
      customer_code: 'edu', factory_id: 'huaxing', po_file_names: ['PO.xls'], po_file_count: 1,
      schedule_file_name: 'schedule.xlsx', output_file_name: 'output.xlsx', rows: [row], warnings: [],
      summary: { total: 1, valid: 0, warning: 1, blocked: 0 },
    })
    const wrapper = mount(CustomerOrderCenterWorkspace, {
      props: { activeSection: 'import', factoryId: 'huaxing', factoryName: '华兴厂' },
    })
    await wrapper.get('[data-testid="customer-choice-edu"]').trigger('click')
    expect(wrapper.text()).toContain('按货号归组到绿色备料行上方')
    const inputs = wrapper.findAll('input[type="file"]')
    for (const [index, name] of ['PO.xls', 'schedule.xlsx'].entries()) {
      Object.defineProperty(inputs[index]!.element, 'files', { configurable: true, value: [new File(['test'], name)] })
      await inputs[index]!.trigger('change')
    }
    await wrapper.findAll('button').find((b) => b.text().includes('解析并进入预览'))!.trigger('click')
    await flushPromises()
    await wrapper.setProps({ activeSection: 'preview' })
    expect(wrapper.text()).toContain('不扣无关旧备料')
    const pack = wrapper.get('.manual-override-field input')
    await pack.setValue('16')
    expect(wrapper.get('.unified-table tbody tr').text()).toContain('62.5')
    await pack.setValue('32')
    expect(wrapper.get('.unified-table tbody tr').text()).toContain('31.25')
    await pack.setValue('0')
    expect(wrapper.get('.unified-table tbody tr').text()).not.toContain('Infinity')
    expect(wrapper.get('.unified-table tbody tr').text()).not.toContain('31.25')
    expect(row.units_per_carton).toBe('')
    expect(row.carton_count).toBe('')
    wrapper.unmount()
  })

  it('writes a manual value for a missing field and clears the blocker', async () => {
    customerOrderApiMock.exportBuzzbeeBatch.mockResolvedValueOnce({
      blob: new Blob(['schedule']),
      fileName: 'schedule.xlsx',
      passwordRequired: false,
    })
    customerOrderApiMock.previewBuzzbeeBatch.mockResolvedValueOnce({
      preview_schema_version: 'customer-order-buzzbee-preview-v1',
      customer_code: 'buzzbee',
      factory_id: 'huaxing',
      po_file_name: '2个PO文件',
      po_file_names: ['PO-1.xlsx', 'PO-2.xlsx'],
      po_file_count: 2,
      schedule_file_name: 'schedule.xlsx',
      source_po_sha256: 'po',
      source_po_sha256s: ['po-1', 'po-2'],
      source_schedule_sha256: 'schedule',
      input_template: 'BUZZBEE_WALMART_WMC_INLINE_V1',
      target_template: 'BUZZBEE_PRODUCTION_SCHEDULE_V1',
      output_file_name: 'schedule.xlsx',
      summary: { total: 1, valid: 0, warning: 0, blocked: 1 },
      warnings: [],
      rows: [{
        id: 'buzzbee-53138-67771-1',
        status: 'blocked',
        status_label: '阻断',
        received_date: '2026-07-27',
        po_no: '0009382481',
        contract_no: '53138',
        customer_country: 'WMC / 加拿大',
        customer_name: 'WMC',
        country: '加拿大',
        product_no: '67771',
        product_name_zh: '双管枪',
        product_name_en: 'AF DOUBLE FIRE',
        quantity: '3000',
        units_per_carton: '5',
        carton_count: '600',
        standard: '加拿大标准',
        unit_price_hkd: '',
        amount_hkd: '',
        packaging: '67771-05-26-WMC',
        line_q: '2026-09-17',
        customer_q: '2026-09-17',
        requested_ship_date: '2026-09-17',
        input_template: 'BUZZBEE_WALMART_WMC_INLINE_V1',
        target_template: 'BUZZBEE_PRODUCTION_SCHEDULE_V1',
        item_sheet_name: '子弹枪ITEM表',
        source_po_file_name: 'PO-1.xlsx',
        lineage: {},
        issues: [{
          severity: 'blocked',
          code: 'missing_unit_price',
          field: 'unit_price_hkd',
          message: '产品 67771 在当前排期中没有可确认的 HKD 单价',
          can_skip: true,
          skip_key: 'buzzbee-53138-67771-1|missing_unit_price|unit_price_hkd',
          skip_label: '单价及金额留空，稍后由跟客补充',
          can_edit: true,
          edit_field: 'unit_price_hkd',
          edit_label: '单价 HKD',
          edit_input_type: 'number',
        }],
      }],
    })
    const wrapper = mount(CustomerOrderCenterWorkspace, {
      props: {
        activeSection: 'import',
        factoryId: 'huaxing',
        factoryName: '华兴厂',
      },
    })
    await wrapper.get('[data-testid="customer-choice-buzzbee"]').trigger('click')
    const inputs = wrapper.findAll('input[type="file"]')
    Object.defineProperty(inputs[0]!.element, 'files', {
      configurable: true,
      value: [new File(['po-1'], 'PO-1.xlsx'), new File(['po-2'], 'PO-2.xlsx')],
    })
    Object.defineProperty(inputs[1]!.element, 'files', {
      configurable: true,
      value: [new File(['schedule'], 'schedule.xlsx')],
    })
    await inputs[0]!.trigger('change')
    await inputs[1]!.trigger('change')
    const poSelectionSummary = wrapper.findAll('.upload-card strong')[0]
    expect(poSelectionSummary!.text()).toBe('已选择 2 份 PO')
    expect(poSelectionSummary!.attributes('title')).toBe('PO-1.xlsx\nPO-2.xlsx')
    const parseButton = wrapper.findAll('button').find((button) => button.text().includes('解析并进入预览'))
    await parseButton!.trigger('click')
    await flushPromises()
    await wrapper.setProps({ activeSection: 'preview' })

    const openResolutionButton = wrapper.findAll('button')
      .find((button) => button.text().includes('查看提醒 / 补录字段'))
    expect(openResolutionButton).toBeDefined()
    await openResolutionButton!.trigger('click')
    const resolutionDialog = wrapper.get('[data-testid="blocker-resolution-dialog"]')
    expect(resolutionDialog.attributes('role')).toBe('dialog')
    expect(resolutionDialog.text()).toContain('更正字段与处理提示')
    expect(resolutionDialog.text()).toContain('确认缺失并放行')
    expect(resolutionDialog.get('[data-testid="select-all-skippable-issues"]').text()).toContain('全选可放行项（1）')
    expect(wrapper.text()).toContain('2 份PO')
    expect(wrapper.text()).toContain('单价及金额留空，稍后由跟客补充')
    const manualInput = resolutionDialog.get('.manual-override-field input')
    await manualInput.setValue('18.50')
    expect(wrapper.text()).toContain('已补录')
    expect(wrapper.text()).toContain('18.50')
    expect(wrapper.get('.summary-strip').text()).toContain('不影响保存和生成')
    expect(wrapper.get('[data-testid="confirmation-reason-card"]').text()).toContain('补充说明（选填）')
    const generateButton = wrapper.get('[data-testid="preview-next-step"] .button')
    expect((generateButton.element as HTMLButtonElement).disabled).toBe(false)
    await wrapper.get('[data-testid="confirmation-reason-card"] textarea').setValue(
      '已向客户确认正确单价并人工补录',
    )
    expect((generateButton.element as HTMLButtonElement).disabled).toBe(false)
    await generateButton.trigger('click')
    await flushPromises()
    expect(customerOrderApiMock.exportBuzzbeeBatch).toHaveBeenLastCalledWith(
      expect.any(Array),
      expect.any(File),
      expect.any(String),
      'schedule.xlsx',
      'huaxing',
      ['buzzbee-53138-67771-1|missing_unit_price|unit_price_hkd'],
      undefined,
      '已向客户确认正确单价并人工补录',
      [{
        row_id: 'buzzbee-53138-67771-1',
        issue_key: 'buzzbee-53138-67771-1|missing_unit_price|unit_price_hkd',
        field: 'unit_price_hkd',
        value: '18.50',
      }],
    )
  })

  it('does not treat an unconfirmed preview as a persisted factory schedule', async () => {
    const wrapper = mount(CustomerOrderCenterWorkspace, {
      props: {
        activeSection: 'schedule',
        factoryId: 'huaxing',
        factoryName: '华兴厂',
      },
    })

    await flushPromises()
    expect(wrapper.get('[data-testid="customer-order-ledger"]').text()).toContain('当前筛选范围没有订单记录。')
    expect(wrapper.text()).not.toContain('生产未完成')
  })

  it('keeps real ledger requests isolated to the active factory and never shows demo orders', async () => {
    const huakangA = mount(CustomerOrderCenterWorkspace, {
      props: {
        activeSection: 'schedule',
        factoryId: 'huakang-a',
        factoryName: '华康A厂',
      },
    })

    await flushPromises()
    expect(huakangA.get('[data-testid="customer-order-ledger"]').text()).toContain('当前筛选范围没有订单记录。')
    expect(huakangA.text()).not.toContain('BuzzBee / WMC')

    const huaxing = mount(CustomerOrderCenterWorkspace, {
      props: {
        activeSection: 'schedule',
        factoryId: 'huaxing',
        factoryName: '华兴厂',
      },
    })

    await flushPromises()
    expect(huaxing.get('[data-testid="customer-order-ledger"]').text()).toContain('当前筛选范围没有订单记录。')
    expect(huaxing.text()).not.toContain('BuzzBee / WMC')

    const huakangDashboard = mount(CustomerOrderCenterWorkspace, {
      props: {
        activeSection: 'dashboard',
        factoryId: 'huakang-a',
        factoryName: '华康A厂',
      },
    })

    expect(huakangDashboard.get('.metric-grid').text()).toContain('当前导入批次0')
    expect(huakangDashboard.get('.metric-grid').text()).toContain('待确认数据0')
    expect(huakangDashboard.get('.activity-table tbody').text()).toContain('当前厂区暂无处理记录')
    expect(huakangDashboard.text()).not.toContain('BuzzBee')

    const huakangLedger = mount(CustomerOrderCenterWorkspace, {
      props: {
        activeSection: 'ledger',
        factoryId: 'huakang-a',
        factoryName: '华康A厂',
      },
    })

    await flushPromises()
    expect(huakangLedger.get('[data-testid="customer-order-ledger"]').text()).toContain('当前筛选范围没有订单记录。')
    expect(huakangLedger.get('select[aria-label="筛选客户"]').findAll('option')).toHaveLength(1)
    expect(huakangLedger.text()).not.toContain('BuzzBee')

    const huakangExceptions = mount(CustomerOrderCenterWorkspace, {
      props: {
        activeSection: 'exceptions',
        factoryId: 'huakang-a',
        factoryName: '华康A厂',
      },
    })

    expect(huakangExceptions.findAll('.exception-kpis strong').map((item) => item.text())).toEqual(['0', '0', '0'])
    expect(huakangExceptions.get('.empty-exception').text()).toContain('当前没有独立风险数据')
    expect(huakangExceptions.text()).not.toContain('BuzzBee')
  })

  it.each([['huaxing', 'edu'], ['huakang-d', 'maxx'], ['huakang-a', 'zuru'], ['huadeng', 'casdon']])('appends mixed PO selections without losing existing files for %s/%s', async (factory, customer) => {
    const wrapper = mount(CustomerOrderCenterWorkspace, { props: { activeSection: 'import', factoryId: factory, factoryName: factory } })
    await wrapper.get(`[data-testid="customer-choice-${customer}"]`).trigger('click')
    expect(wrapper.get('[data-testid="parse-unavailable-reason"]').text()).toContain('PO')
    const zone = wrapper.get('[data-testid="po-drop-zone"]')
    const pdf = new File(['one'], 'first.pdf', { lastModified: 1 })
    const excel = new File(['two'], 'second.xlsx', { lastModified: 2 })
    await zone.trigger('drop', { dataTransfer: { files: [pdf] } })
    await zone.trigger('drop', { dataTransfer: { files: [excel, pdf] } })
    expect(zone.get('strong').text()).toBe('已选择 2 份 PO')
    await zone.trigger('drop', { dataTransfer: { files: [new File(['meta'], '._first.pdf')] } })
    expect(zone.get('strong').text()).toBe('已选择 2 份 PO')
    expect(wrapper.get('[data-testid="parse-unavailable-reason"]').text()).toContain('排期')
    await wrapper.get('button[aria-label="移除 PO first.pdf"]').trigger('click')
    expect(zone.get('strong').text()).toBe('second.xlsx')
    await zone.trigger('drop', { dataTransfer: { files: Array.from({ length: 30 }, (_, i) => new File([String(i)], `batch-${i}.pdf`)) } })
    expect(zone.get('strong').text()).toBe('second.xlsx')
    expect(wrapper.text()).toContain('单批最多导入30份PO')
    wrapper.unmount()
  })

  it('accepts multiple PO files and one schedule through the upload drop zones', async () => {
    const wrapper = mount(CustomerOrderCenterWorkspace, {
      props: {
        activeSection: 'import',
        factoryId: 'huaxing',
        factoryName: '华兴厂',
      },
    })
    await wrapper.get('[data-testid="customer-choice-buzzbee"]').trigger('click')
    const poDropZone = wrapper.get('[data-testid="po-drop-zone"]')
    const scheduleDropZone = wrapper.get('[data-testid="schedule-drop-zone"]')
    const poFiles = [
      new File(['po-1'], 'PO-1.xls'),
      new File(['po-2'], 'PO-2.xlsx'),
    ]
    const scheduleFiles = [new File(['schedule'], '2026年 BUZZ BEE 生产排期表.xls.xlsx')]

    await poDropZone.trigger('dragover', {
      dataTransfer: { files: [], dropEffect: 'none' },
    })
    expect(poDropZone.classes()).toContain('upload-card--dragging')

    await poDropZone.trigger('drop', {
      dataTransfer: { files: poFiles },
    })
    await scheduleDropZone.trigger('drop', {
      dataTransfer: { files: scheduleFiles },
    })

    expect(poDropZone.classes()).not.toContain('upload-card--dragging')
    expect(poDropZone.get('strong').text()).toBe('已选择 2 份 PO')
    expect(poDropZone.get('strong').attributes('title')).toBe('PO-1.xls\nPO-2.xlsx')
    expect(scheduleDropZone.get('strong').text()).toBe('2026年 BUZZ BEE 生产排期表.xls.xlsx')
    expect(wrapper.text()).toContain('可分次添加或拖入不同格式文件')
  })

  it('keeps different PO contents even when their file metadata is identical', async () => {
    const wrapper = mount(CustomerOrderCenterWorkspace, { props: { activeSection: 'import', factoryId: 'huaxing', factoryName: '华兴' } })
    onTestFinished(() => wrapper.unmount())
    await wrapper.get('[data-testid="customer-choice-edu"]').trigger('click')
    const zone = wrapper.get('[data-testid="po-drop-zone"]')
    await zone.trigger('drop', { dataTransfer: { files: [new File(['one'], 'order.pdf', { lastModified: 1 })] } })
    await zone.trigger('drop', { dataTransfer: { files: [new File(['two'], 'order.pdf', { lastModified: 1 })] } })
    expect(zone.get('strong').text()).toBe('已选择 2 份 PO')
    expect(wrapper.findAll('button[aria-label="移除 PO order.pdf"]')).toHaveLength(2)
  })

  it('ignores macOS metadata files and keeps only the real Yinhui PO', async () => {
    const wrapper = mount(CustomerOrderCenterWorkspace, {
      props: {
        activeSection: 'import',
        factoryId: 'huaxing',
        factoryName: '华兴厂',
      },
    })
    await wrapper.get('[data-testid="customer-choice-yinhui"]').trigger('click')
    const poDropZone = wrapper.get('[data-testid="po-drop-zone"]')

    await poDropZone.trigger('drop', {
      dataTransfer: {
        files: [new File(['Mac OS X metadata'], '._RR-4500002299.pdf')],
      },
    })

    expect(poDropZone.get('strong').text()).toBe('尚未选择 PO 文件')
    expect(wrapper.get('[role="status"]').text()).toContain('Mac 解压产生的隐藏资源文件')
    expect(wrapper.get('[role="status"]').text()).toContain('不带“._”前缀')

    await poDropZone.trigger('drop', {
      dataTransfer: {
        files: [
          new File(['metadata'], '._RR-4500002299.pdf'),
          new File(['%PDF-1.7'], 'RR-4500002299.pdf', { type: 'application/pdf' }),
        ],
      },
    })

    expect(poDropZone.get('strong').text()).toBe('RR-4500002299.pdf')
    expect(poDropZone.get('strong').attributes('title')).toBe('RR-4500002299.pdf')
    expect(wrapper.get('[role="status"]').text()).toContain('已自动忽略 1 个 Mac 隐藏资源文件')
    expect(wrapper.get('[role="status"]').text()).toContain('已选择 1 份真实 PO')
  })

  it('requires a factory-owned customer and switches PO file types and APIs for Dickie', async () => {
    customerOrderApiMock.previewDickieBatch.mockResolvedValueOnce({
      preview_schema_version: 'customer-order-dickie-preview-v1',
      customer_code: 'dickie',
      factory_id: 'huaxing',
      po_file_name: 'SC700142026-1200.pdf',
      po_file_names: ['SC700142026-1200.pdf'],
      po_file_count: 1,
      schedule_file_name: '2026年.Dickie 生产情况.xlsx',
      source_po_sha256: 'po',
      source_po_sha256s: ['po'],
      source_schedule_sha256: 'schedule',
      input_template: 'DICKIE_SIMBA_RELEASE_ORDER_PDF_V1',
      target_template: 'DICKIE_PRODUCTION_SCHEDULE_V1',
      output_file_name: '2026年.Dickie 生产情况.xlsx',
      summary: { total: 0, valid: 0, warning: 0, blocked: 0 },
      warnings: [],
      rows: [],
    })
    customerOrderApiMock.exportDickieBatch.mockResolvedValueOnce({
      blob: new Blob(['dickie-schedule']),
      fileName: '2026年.Dickie 生产情况.xlsx',
    })
    const wrapper = mount(CustomerOrderCenterWorkspace, {
      props: {
        activeSection: 'import',
        factoryId: 'huaxing',
        factoryName: '华兴厂',
      },
    })

    const uploadButtons = wrapper.findAll('.upload-card .button')
    expect(uploadButtons.every((button) => (button.element as HTMLButtonElement).disabled)).toBe(true)
    expect(wrapper.get('[data-testid="factory-customer-selector"]').text()).toContain('每个客户使用独立 PO 识别和排期写入规则')

    await wrapper.get('[data-testid="customer-choice-dickie"]').trigger('click')
    expect(wrapper.get('[data-testid="customer-choice-dickie"]').attributes('aria-pressed')).toBe('true')
    const inputs = wrapper.findAll('input[type="file"]')
    expect(inputs[0]!.attributes('accept')).toBe('.pdf')
    expect(uploadButtons.every((button) => !(button.element as HTMLButtonElement).disabled)).toBe(true)

    Object.defineProperty(inputs[0]!.element, 'files', {
      configurable: true,
      value: [new File(['%PDF'], 'SC700142026-1200.pdf', { type: 'application/pdf' })],
    })
    Object.defineProperty(inputs[1]!.element, 'files', {
      configurable: true,
      value: [new File(['schedule'], '2026年.Dickie 生产情况.xlsx')],
    })
    await inputs[0]!.trigger('change')
    await inputs[1]!.trigger('change')
    const parseButton = wrapper.findAll('button').find((button) => button.text().includes('解析并进入预览'))
    await parseButton!.trigger('click')
    await flushPromises()

    expect(customerOrderApiMock.previewDickieBatch).toHaveBeenCalledOnce()
    expect(wrapper.emitted('navigate')).toContainEqual(['preview'])

    await wrapper.setProps({ activeSection: 'preview' })
    expect(wrapper.get('[data-testid="preview-next-step"]').text()).toContain('当前尚未输出排期')
    const generateButton = wrapper.get('[data-testid="preview-next-step"] .button')
    expect(generateButton.text()).toContain('生成并下载客户排期')
    await generateButton.trigger('click')
    await flushPromises()

    expect(customerOrderApiMock.exportDickieBatch).toHaveBeenCalledOnce()
    expect(wrapper.get('[data-testid="generated-schedule-output"]').text()).toContain(
      '2026年.Dickie 生产情况.xlsx',
    )
  })

  it('keeps a Dickie parse failure visible in the import page', async () => {
    customerOrderApiMock.previewDickieBatch.mockRejectedValueOnce(
      new Error('Dickie PDF OCR 失败：附件页无法识别'),
    )
    const wrapper = mount(CustomerOrderCenterWorkspace, {
      props: {
        activeSection: 'import',
        factoryId: 'huaxing',
        factoryName: '华兴厂',
      },
    })

    await wrapper.get('[data-testid="customer-choice-dickie"]').trigger('click')
    const inputs = wrapper.findAll('input[type="file"]')
    Object.defineProperty(inputs[0]!.element, 'files', {
      configurable: true,
      value: [new File(['%PDF'], 'SC700130503-200.pdf', { type: 'application/pdf' })],
    })
    Object.defineProperty(inputs[1]!.element, 'files', {
      configurable: true,
      value: [new File(['schedule'], '2026年.Dickie 生产情况.xlsx')],
    })
    await inputs[0]!.trigger('change')
    await inputs[1]!.trigger('change')
    const parseButton = wrapper.findAll('button').find((button) => button.text().includes('解析并进入预览'))
    await parseButton!.trigger('click')
    await flushPromises()

    const alert = wrapper.get('[data-testid="import-parse-alert"]')
    expect(alert.attributes('role')).toBe('alert')
    expect(alert.text()).toContain('解析未完成')
    expect(alert.text()).toContain('Dickie PDF OCR 失败：附件页无法识别')
    expect(wrapper.emitted('navigate')).toBeUndefined()
  })

  it('keeps duplicate orders visible and allows test-stage confirmation', async () => {
    customerOrderApiMock.previewDickieBatch.mockResolvedValueOnce({
      preview_schema_version: 'customer-order-dickie-preview-v1',
      customer_code: 'dickie',
      factory_id: 'huaxing',
      po_file_name: 'SC700130503-200.pdf',
      po_file_names: ['SC700130503-200.pdf'],
      po_file_count: 1,
      schedule_file_name: '2026年.Dickie 生产情况.xlsx',
      source_po_sha256: 'po',
      source_po_sha256s: ['po'],
      source_schedule_sha256: 'schedule',
      input_template: 'DICKIE_SIMBA_RELEASE_ORDER_PDF_V1',
      target_template: 'DICKIE_PRODUCTION_SCHEDULE_V1',
      output_file_name: '2026年.Dickie 生产情况.xlsx',
      summary: { total: 1, valid: 0, warning: 0, blocked: 1 },
      warnings: [],
      rows: [{
        id: 'dickie-SC700130503-200',
        status: 'blocked',
        status_label: '阻断',
        received_date: '2026-08-03',
        po_no: '',
        contract_no: '300459663/60',
        customer_country: 'Dickie Germany',
        customer_name: 'Dickie Germany',
        country: '德国',
        product_no: '203712034ASW',
        product_name_zh: '',
        product_name_en: 'RC My First NL, 4-asst',
        quantity: '14004',
        units_per_carton: '12',
        carton_count: '1167',
        standard: '欧洲标准',
        unit_price_hkd: '',
        amount_hkd: '',
        packaging: 'Dickie open box',
        line_q: '2026-07-04',
        customer_q: '',
        requested_ship_date: '2026-07-04',
        input_template: 'DICKIE_SIMBA_RELEASE_ORDER_PDF_V1',
        target_template: 'DICKIE_PRODUCTION_SCHEDULE_V1',
        item_sheet_name: 'Iteam表',
        source_po_file_name: 'SC700130503-200.pdf',
        lineage: {},
        issues: [{
          severity: 'blocked',
          code: 'duplicate_reference',
          field: 'reference_no',
          message: 'Reference SC700130503-200 已存在于当前排期 Iteam表第 561 行；测试阶段可人工确认后重复导入',
          can_skip: true,
          skip_key: 'dickie-SC700130503-200|duplicate_reference|reference_no',
          skip_label: '测试阶段确认重复导入当前排期已有 Reference',
        }],
      }],
    })
    const wrapper = mount(CustomerOrderCenterWorkspace, {
      props: {
        activeSection: 'import',
        factoryId: 'huaxing',
        factoryName: '华兴厂',
      },
    })

    await wrapper.get('[data-testid="customer-choice-dickie"]').trigger('click')
    const inputs = wrapper.findAll('input[type="file"]')
    Object.defineProperty(inputs[0]!.element, 'files', {
      configurable: true,
      value: [new File(['%PDF'], 'SC700130503-200.pdf', { type: 'application/pdf' })],
    })
    Object.defineProperty(inputs[1]!.element, 'files', {
      configurable: true,
      value: [new File(['schedule'], '2026年.Dickie 生产情况.xlsx')],
    })
    await inputs[0]!.trigger('change')
    await inputs[1]!.trigger('change')
    const parseButton = wrapper.findAll('button').find((button) => button.text().includes('解析并进入预览'))
    await parseButton!.trigger('click')
    await flushPromises()

    expect(wrapper.get('[data-testid="import-parse-alert"]').text()).toContain('可人工确认后重复导入')
    await wrapper.setProps({ activeSection: 'preview' })
    const previewAlert = wrapper.get('[data-testid="preview-blocker-alert"]')
    expect(previewAlert.text()).toContain('当前批次有 1 项提醒')
    expect(previewAlert.text()).toContain('SC700130503-200.pdf')
    expect(previewAlert.text()).toContain('Iteam表第 561 行')
    expect(wrapper.text()).toContain('待确认')
    const summaryCards = wrapper.findAll('.summary-strip article')
    expect(summaryCards[2]!.text()).toContain('警告/待确认1')
    expect(summaryCards[2]!.text()).toContain('不形成阻断')
    expect(summaryCards[3]!.text()).toContain('资料提醒1')
    const pendingGenerateButton = wrapper.findAll('button')
      .find((button) => button.text().includes('生成客户排期'))
    expect(pendingGenerateButton?.attributes('disabled')).toBeUndefined()

    const confirmation = wrapper.get('.skip-issue-option')
    expect(confirmation.text()).toContain('确认重复订单')
    await confirmation.get('input').trigger('change')

    expect(wrapper.find('[data-testid="preview-blocker-alert"]').exists()).toBe(false)
    expect(wrapper.text()).toContain('有提醒')
    const generateButton = wrapper.findAll('button')
      .find((button) => button.text().includes('生成并下载客户排期'))
    expect(generateButton?.attributes('disabled')).toBeUndefined()
  })

  it('selects Huaxing Caixing and routes Playmates PDFs to the three-sheet schedule flow', async () => {
    const caixingRowBase = {
      status: 'valid' as const,
      status_label: '有效',
      received_date: '2026-05-27',
      po_no: 'OL-1932232',
      contract_no: 'SL-1926604',
      customer_country: 'EUROPLAY-PHI',
      customer_name: 'EUROPLAY-PHI',
      country: '',
      product_name_zh: '',
      standard: '美国标准',
      unit_price_hkd: '',
      amount_hkd: '',
      packaging: '美版彩盒',
      line_q: '',
      customer_q: '',
      requested_ship_date: '2026-07-15',
      input_template: 'CAIXING_PLAYMATES_PO_PDF_V2',
      target_template: 'CAIXING_PRODUCTION_SCHEDULE_REVIEW_ORDER_ITEM_V2',
      item_sheet_name: '正单评审表 / 接单表 / ITEM表',
      source_po_file_name: '1931815.pdf',
      lineage: {},
      issues: [],
    }
    customerOrderApiMock.previewCaixingBatch.mockResolvedValueOnce({
      preview_schema_version: 'customer-order-caixing-preview-v2',
      customer_code: 'caixing',
      factory_id: 'huaxing',
      po_file_name: '1931815.pdf',
      po_file_names: ['1931815.pdf'],
      po_file_count: 1,
      schedule_file_name: '2026年彩星排期.xlsx',
      source_po_sha256: 'po',
      source_po_sha256s: ['po'],
      source_schedule_sha256: 'schedule',
      input_template: 'CAIXING_PLAYMATES_PO_PDF_V2',
      target_template: 'CAIXING_PRODUCTION_SCHEDULE_REVIEW_ORDER_ITEM_V2',
      output_file_name: '2026年彩星排期.xlsx',
      summary: { total: 2, valid: 2, warning: 0, blocked: 0 },
      warnings: [],
      rows: [
        {
          ...caixingRowBase,
          id: 'caixing-parent-57810',
          row_role: 'parent',
          parent_product_no: '',
          product_no: '57810 E8',
          product_name_en: 'WINX CLUB FAIRIES ASST',
          quantity: '1800',
          units_per_carton: '8',
          carton_count: '225',
        },
        {
          ...caixingRowBase,
          id: 'caixing-detail-57811',
          row_role: 'detail',
          parent_product_no: '57810 E8',
          product_no: '57811 E8',
          product_name_en: 'WINX CLUB BLOOM FAIRY DOLL',
          quantity: '675',
          units_per_carton: '3',
          carton_count: '225',
          unit_price_hkd: '31.01',
          amount_hkd: '20931.75',
        },
      ],
    })
    customerOrderApiMock.exportCaixingBatch.mockResolvedValueOnce({
      blob: new Blob(['caixing-schedule']),
      fileName: '2026年彩星排期.xlsx',
      passwordRequired: false,
    })
    const wrapper = mount(CustomerOrderCenterWorkspace, {
      props: {
        activeSection: 'import',
        factoryId: 'huaxing',
        factoryName: '华兴厂',
      },
    })

    await wrapper.get('[data-testid="customer-choice-caixing"]').trigger('click')
    expect(wrapper.get('[data-testid="customer-choice-caixing"]').attributes('aria-pressed')).toBe('true')
    expect(wrapper.get('.prototype-badge').text()).toBe('华兴厂 · 彩星')
    expect(wrapper.text()).toContain('所有客户的资料缺项、重复及差异只作提醒，可直接保存或生成')
    expect(wrapper.text()).toContain('华兴 彩星 最新统一排期（含 ITEM 分类页）')
    const inputs = wrapper.findAll('input[type="file"]')
    expect(inputs[0]!.attributes('accept')).toBe('.pdf')

    Object.defineProperty(inputs[0]!.element, 'files', {
      configurable: true,
      value: [new File(['%PDF'], '1931815.pdf', { type: 'application/pdf' })],
    })
    Object.defineProperty(inputs[1]!.element, 'files', {
      configurable: true,
      value: [new File(['schedule'], '2026年彩星排期.xlsx')],
    })
    await inputs[0]!.trigger('change')
    await inputs[1]!.trigger('change')
    const parseButton = wrapper.findAll('button').find((button) => button.text().includes('解析并进入预览'))
    await parseButton!.trigger('click')
    await flushPromises()

    expect(customerOrderApiMock.previewCaixingBatch).toHaveBeenCalledOnce()
    await wrapper.setProps({ activeSection: 'preview' })
    expect(wrapper.get('[data-testid="order-preview"]').text()).toContain('彩星 PO 映射预览')
    expect(wrapper.get('[data-testid="order-preview"]').text()).toContain('全部 彩星')
    expect(wrapper.get('[data-testid="order-preview"]').text()).toContain('当前彩星输入规则已启用')
    expect(wrapper.get('[data-testid="order-preview"]').text()).toContain(
      '接单表、正单评审表关联实际明细页和行',
    )
    const hierarchyRows = wrapper.findAll('.unified-table tbody tr')
    expect(hierarchyRows[0]!.text()).toContain('大货号')
    expect(hierarchyRows[0]!.text()).toContain('57810 E8')
    expect(hierarchyRows[0]!.text()).toContain('1800')
    expect(hierarchyRows[0]!.text()).toContain('8')
    expect(hierarchyRows[1]!.text()).toContain('小货号')
    expect(hierarchyRows[1]!.text()).toContain('57811 E8')
    expect(hierarchyRows[1]!.text()).toContain('675')
    expect(hierarchyRows[1]!.text()).toContain('3')
    expect(wrapper.get('[data-testid="order-preview"]').text()).not.toContain('BuzzBee PO 映射预览')
    await wrapper.get('[data-testid="preview-next-step"] .button').trigger('click')
    await flushPromises()

    expect(customerOrderApiMock.exportCaixingBatch).toHaveBeenCalledOnce()
    expect(wrapper.get('[data-testid="generated-schedule-output"]').text()).toContain(
      '2026年彩星排期.xlsx',
    )
  })

  it('labels exceptions as a non-persistent preview aid and omits production mock data', async () => {
    const wrapper = mount(CustomerOrderCenterWorkspace, {
      props: {
        activeSection: 'exceptions',
        factoryId: 'huaxing',
        factoryName: '华兴厂',
      },
    })

    const exceptionView = wrapper.get('[data-testid="order-exceptions"]')
    expect(exceptionView.text()).toContain('异常与提醒中心')
    expect(exceptionView.text()).toContain('预览辅助页 · 非订单台账')
    expect(exceptionView.text()).toContain('订单台账不包含生产、物料、库存或排产数据')
    expect(wrapper.findAll('.exception-item')).toHaveLength(0)
    expect(exceptionView.text()).not.toContain('生产状态：')
    expect(exceptionView.text()).not.toContain('包装物料未齐')
  })
})
