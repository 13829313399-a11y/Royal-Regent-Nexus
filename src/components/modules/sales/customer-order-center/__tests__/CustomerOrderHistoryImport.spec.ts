import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import CustomerOrderHistoryImport from '../CustomerOrderHistoryImport.vue'

const historyApi = vi.hoisted(() => ({ customers: vi.fn(), preview: vi.fn(), confirm: vi.fn(), exportHeyuan: vi.fn() }))
const ledgerApi = vi.hoisted(() => ({ capabilities: vi.fn() }))
vi.mock('@/api/customerOrderHistory', () => ({ customerOrderHistoryApi: historyApi }))
vi.mock('@/api/customerOrderLedger', () => ({ customerOrderLedgerApi: ledgerApi }))

const preview = {
  factory_id: 'huaxing', customer_code: 'buzzbee', customer_name: 'BuzzBee', file_name: 'history.xlsx', fingerprint: 'history-fp', warnings: ['请核对源表'],
  summary: { total: 2, blocked: 0, existing: 0 },
  rows: [
    { id: 'row-1', sheet: '未走货', row: 8, section: 'unshipped' as const, reference_no: 'PO-001', product_no: '00123', quantity: '10.25', requested_ship_date: '2026-10-01', customer_name: 'BuzzBee', issues: [], blocked: false, existing: false, data: { history_fields: [{ column: 'A', header: '客户 P/O', value: 'PO-001' }] } },
    { id: 'row-2', sheet: '已走货', row: 9, section: 'shipped' as const, reference_no: 'PO-002', product_no: '00124', quantity: '5', requested_ship_date: '', customer_name: 'BuzzBee', issues: [], blocked: false, existing: false, data: {} },
  ],
}

function setup() {
  historyApi.customers.mockResolvedValue({ items: [{ code: 'buzzbee', name: 'BuzzBee' }] })
  ledgerApi.capabilities.mockResolvedValue({ read: true, write: true, dispatch: false, shipment_confirm: true, inbox_read: false, inbox_receive: false })
  return mount(CustomerOrderHistoryImport, { props: { factoryId: 'huaxing' } })
}

async function previewFile(wrapper: ReturnType<typeof setup>) {
  await flushPromises()
  await wrapper.get('select').setValue('buzzbee')
  const file = new File(['schedule'], 'history.xlsx')
  const fileInput = wrapper.get('[data-testid="history-file"]')
  Object.defineProperty(fileInput.element, 'files', { value: [file] })
  await fileInput.trigger('change')
  historyApi.preview.mockResolvedValue(preview)
  await wrapper.get('button.history-import__button--primary').trigger('click')
  await flushPromises()
  return file
}

describe('CustomerOrderHistoryImport', () => {
  it('keeps every selected row baseline blank until an explicit user action and requires acknowledgement before confirm', async () => {
    const wrapper = setup()
    const file = await previewFile(wrapper)
    expect(historyApi.preview).toHaveBeenCalledWith('huaxing', 'buzzbee', file)
    const rowCheckbox = wrapper.findAll('tbody input[type="checkbox"]')[0]!
    await rowCheckbox.setValue(true)
    const opening = wrapper.get('input[placeholder="明确填写 0 至数量"]')
    expect((opening.element as HTMLInputElement).value).toBe('')
    expect((wrapper.get('tbody select[aria-label="迁入状态"]').element as HTMLSelectElement).value).toBe('')
    await wrapper.findAll('button').find((button) => button.text() === '确认迁入已选记录')!.trigger('click')
    await flushPromises()
    expect(historyApi.confirm).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('明确选择')

    await wrapper.findAll('button').find((button) => button.text() === '所选未走货订单期初走货设为 0')!.trigger('click')
    await wrapper.get('tbody select[aria-label="迁入状态"]').setValue('cancelled')
    expect(wrapper.text()).toContain('后续可走货 0')
    await wrapper.get('input[type="date"]').setValue('2026-09-30')
    await wrapper.get('textarea').setValue('迁入历史排期')
    await wrapper.get('.history-import__acknowledge input').setValue(true)
    historyApi.confirm.mockResolvedValue({ created_count: 1, existing_count: 0, items: [] })
    await wrapper.findAll('button').find((button) => button.text() === '确认迁入已选记录')!.trigger('click')
    await flushPromises()
    expect(historyApi.confirm).toHaveBeenCalledWith('huaxing', 'buzzbee', file, expect.objectContaining({
      cutoff_date: '2026-09-30', reason: '迁入历史排期', fingerprint: 'history-fp',
      selections: [{ id: 'row-1', status: 'cancelled', opening_shipped_quantity: '0' }],
    }))
    expect(wrapper.emitted('saved')).toHaveLength(1)
  })

  it('drops a stale preview when the factory changes', async () => {
    const wrapper = setup()
    await flushPromises()
    await wrapper.get('select').setValue('buzzbee')
    const file = new File(['schedule'], 'history.xlsx')
    const fileInput = wrapper.get('[data-testid="history-file"]')
    Object.defineProperty(fileInput.element, 'files', { value: [file] })
    await fileInput.trigger('change')
    let resolvePreview: ((value: typeof preview) => void) | undefined
    historyApi.preview.mockImplementationOnce(() => new Promise((resolve) => { resolvePreview = resolve }))
    await wrapper.get('button.history-import__button--primary').trigger('click')
    await wrapper.setProps({ factoryId: 'huakang-a' })
    resolvePreview?.(preview)
    await flushPromises()
    expect(wrapper.text()).not.toContain('PO-001')
    expect(historyApi.customers).toHaveBeenLastCalledWith('huakang-a')
  })

  it('does not display a preview returned for another factory or customer scope', async () => {
    const wrapper = setup()
    await flushPromises()
    await wrapper.get('select').setValue('buzzbee')
    const file = new File(['schedule'], 'history.xlsx')
    const fileInput = wrapper.get('[data-testid="history-file"]')
    Object.defineProperty(fileInput.element, 'files', { value: [file] })
    await fileInput.trigger('change')
    historyApi.preview.mockResolvedValue({ ...preview, factory_id: 'huakang-a' })
    await wrapper.get('button.history-import__button--primary').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('范围不匹配')
    expect(wrapper.find('.history-import__table-wrap').exists()).toBe(false)
  })
})

describe('台账上传排期识别', () => {
  it('lets a reader verify the configured customer format and prices without write access', async () => {
    ledgerApi.capabilities.mockResolvedValueOnce({ read: true, write: false, shipment_confirm: false })
    historyApi.preview.mockResolvedValueOnce({ ...preview, layout: 'native', rows: [
      { ...preview.rows[0], data: { contract_no: 'C-90', po_no: '0034', unit_price_usd: '1.235' } },
      preview.rows[1],
    ] })
    const wrapper = setup()
    await previewFile(wrapper)
    expect(wrapper.text()).toContain('BuzzBee 专用排期')
    expect(wrapper.text()).toContain('USD 1.235')
    expect(wrapper.find('.history-import__bulk').exists()).toBe(false)
    expect(wrapper.find('tbody input').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('确认迁入已选记录')
    await wrapper.get('[aria-label="搜索排期"]').setValue('C-90')
    expect(wrapper.text()).toContain('0034')
    expect(wrapper.text()).not.toContain('PO-002')
    wrapper.unmount()
  })

  it('separates existing, changed, stock and unresolved status when choosing a page', async () => {
    const first = preview.rows[0]!
    historyApi.preview.mockResolvedValueOnce({ ...preview, layout: 'heyuan', rows: [
      { ...first, existing: true },
      { ...preview.rows[1], existing: true, changed: true },
      { ...first, id: 'new', section: 'unknown' },
      { ...first, id: 'blocked', blocked: true },
      { ...first, id: 'stock', section: 'stock', blocked: true },
    ] })
    const wrapper = setup()
    await previewFile(wrapper)
    expect(wrapper.text()).toContain('河源统一排期')
    expect(wrapper.text()).toContain('导出待核对（2 条明细，涉及 2 行）')
    await wrapper.get('.history-import__bulk button').trigger('click')
    const checks = wrapper.findAll<HTMLInputElement>('tbody input[type="checkbox"]')
    expect(checks.map(c => c.element.checked)).toEqual([false, false, true, false, false])
    expect(checks.map(c => c.element.disabled)).toEqual([true, true, false, true, true])
    await wrapper.findAll('button').find(b => b.text().startsWith('按原表分区'))!.trigger('click')
    expect(wrapper.text()).toContain('逐条核对并选择状态')
    await wrapper.get('[aria-label="识别状态"]').setValue('ready')
    expect(wrapper.findAll('tbody tr')).toHaveLength(1)
    expect(wrapper.get<HTMLSelectElement>('tbody select').element.value).toBe('')
    wrapper.unmount()
  })

  it('keeps mixed-customer previews read-only even with confirmation permissions', async () => {
    historyApi.preview.mockResolvedValueOnce({ ...preview, preview_only: true })
    const wrapper = setup()
    await previewFile(wrapper)
    expect(wrapper.find('tbody input').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('确认迁入已选记录')
    wrapper.unmount()
  })

  it('exports before preview with only read access and recovers after a failed download', async () => {
    const createUrl = vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:history')
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
    try {
      historyApi.customers.mockResolvedValue({ items: [{ code: 'jp', name: 'JP' }] })
      ledgerApi.capabilities.mockResolvedValue({ read: true, write: false, shipment_confirm: false })
      const wrapper = mount(CustomerOrderHistoryImport, { props: { factoryId: 'huakang-c' } })
      await flushPromises()
      const button = wrapper.get('.history-import__export')
      expect(button.attributes('disabled')).toBeDefined()
      const input = wrapper.get('[data-testid="history-file"]')
      const file = new File(['raw'], 'JP.xls')
      Object.defineProperty(input.element, 'files', { value: [file] })
      await input.trigger('change')
      historyApi.exportHeyuan.mockRejectedValueOnce(new Error('空文件')).mockResolvedValueOnce(new Blob(['data']))
      await button.trigger('click')
      await flushPromises()
      expect(wrapper.get('[role=alert]').text()).toContain('无法导出')
      await button.trigger('click')
      await flushPromises()
      expect(historyApi.exportHeyuan).toHaveBeenLastCalledWith('huakang-c', 'jp', file, expect.any(AbortSignal))
      expect(wrapper.get('[role=status]').text()).toContain('未写入台账')
      expect(wrapper.find('table').exists()).toBe(false)
      expect(click).toHaveBeenCalledTimes(1)
      expect(createUrl).toHaveBeenCalledTimes(1)
      wrapper.unmount()
    } finally {
      click.mockRestore()
      createUrl.mockRestore()
    }
  })

  it('cancels stale downloads on factory change and keeps the B historical preview separate', async () => {
    const wrapper = setup()
    await previewFile(wrapper)
    let resolve!: (data: Blob) => void
    historyApi.exportHeyuan.mockImplementationOnce(() => new Promise<Blob>(done => { resolve = done }))
    await wrapper.get('.history-import__export').trigger('click')
    const signal: AbortSignal = historyApi.exportHeyuan.mock.calls.at(-1)![3]
    expect(signal.aborted).toBe(false)
    await wrapper.setProps({ factoryId: 'huakang-b' })
    expect(signal.aborted).toBe(true)
    resolve(new Blob())
    await flushPromises()
    expect(wrapper.find('.history-import__export').exists()).toBe(false)
    expect(wrapper.find('[role=status]').exists()).toBe(false)
    wrapper.unmount()
  })
})
