import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import CartonScheduleSummary from '@/components/CartonScheduleSummary.vue'
import CartonScheduleHistoryDownload from '@/components/CartonScheduleHistoryDownload.vue'
import { downloadScheduleSummary, readScheduleSummary, readScheduleSummaryGroup } from '@/features/carton-procurement/scheduleSummary'

vi.mock('@/features/carton-procurement/scheduleSummary', async importActual => ({
  ...await importActual<typeof import('@/features/carton-procurement/scheduleSummary')>(),
  downloadScheduleSummary: vi.fn(),
  readScheduleSummary: vi.fn(),
  readScheduleSummaryGroup: vi.fn(),
}))

const download = vi.mocked(downloadScheduleSummary)
const read = vi.mocked(readScheduleSummary)
const readGroup = vi.mocked(readScheduleSummaryGroup)
const source = { factory_id: 'huaxing', batch_id: 'batch2', source_sheet: 'ITEM', source_row: 17, filename: 'synthetic.xlsx',
  customer_code: 'C1', customer_name: '客户一', contract_no: 'CT-1', item_no: 'ITEM-1', product_name: null,
  source_reference: 'SO-1', customer_po: null, quantity: 100, carton_rule: '10', customer_due_date: '2026-12-13',
  queue: 'ATTENTION', label: '排期有新变动待核', changes: [], orders: [], can_order: true, can_review: false } as const
const result = { items: [{ ...source, changes: [], orders: [] }], counts: { ALL: 53, ATTENTION: 51, ORDERED: 1, FUTURE: 1 },
  customers: [{ code: 'C1', name: '客户一' }, { code: 'EMPTY', name: '空客户' }], version: 'verified' }
const props = { factoryId: 'huaxing', revision: 0, initialCustomer: '', initialSearch: '', canWork: () => false,
  canMark: () => true, actionBusy: false }

describe('factory schedule summary', () => {
  beforeEach(() => { read.mockReset(); readGroup.mockReset(); download.mockReset() })

  it('separates an order discrepancy from a change after placing the order', async () => {
    const pending = { ...source, label: '与排期有差异', can_order: false, customer_due_date: '2027-02-16',
      orders: [{ order_no: 'ORDER-7', status: 'CONFIRMED' }], changes: [],
      order_differences: [{ field: 'customer_due_date' as const, order: '2027-01-21', schedule: '2027-02-16', delta: -26, timing: [] }] }
    read.mockResolvedValue({ ...result, items: [pending, { ...pending, source_row: 18, label: '排期有新变动待核',
      after_order_change: true, order_differences: [{ field: 'quantity', order: '90', schedule: '100', delta: '-10', timing: [] }] }] })
    const view = mount(CartonScheduleSummary, { props })
    await flushPromises()
    const [first, changed] = view.findAll('tbody tr')
    expect(first!.text()).toContain('与排期有差异')
    expect(first!.text()).toContain('查看原单')
    expect(first!.text()).toContain('2027-02-16')
    expect(first!.text()).not.toContain('2027-01-21')
    expect(first!.text()).not.toContain('提前 26 天')
    expect(first!.text()).not.toContain('排期有变化')
    expect(changed!.text()).toContain('下单后排期有变化，先核对')
    expect(changed!.text()).not.toContain('少订 10')
    expect(changed!.text()).not.toContain('原单数量')
    view.unmount()
  })

  it('keeps mark permission separate and emits the exact source', async () => {
    read.mockResolvedValue(result)
    const view = mount(CartonScheduleSummary, { props })
    await flushPromises()
    expect(view.text()).toContain('当前需处理 51')
    expect(view.find('[aria-label="选择 CT-1 ITEM 17"]').exists()).toBe(true)
    expect(view.findAll('button').some(button => button.text() === '去下单')).toBe(false)
    await view.findAll('button').find(button => button.text() === '标记已下单')!.trigger('click')
    expect(view.emitted('mark')?.[0]?.[0]).toMatchObject({ batch_id: 'batch2', source_row: 17 })
    await view.findAll('button').find(button => button.text().includes('第 17 行'))!.trigger('click')
    expect(view.emitted('source')?.[0]).toEqual([{ batch_id: 'batch2', source_sheet: 'ITEM', source_row: 17 }])
    expect(view.text()).not.toMatch(/切回单份历史批次|返回全厂当前有效排期汇总/)
    const batchBar = view.get('[aria-label="批量排期操作"]')
    expect(batchBar.text()).not.toMatch(/已选|清空排期选择/)
    expect(batchBar.findAll('button')).toHaveLength(0)
    expect(batchBar.text()).toContain('勾选后可批量标已下单')
    expect(batchBar.findAll('button:disabled')).toHaveLength(0)
    view.unmount()
  })

  it('pins pagination to the current version, offers recovery, and shows a filtered empty set', async () => {
    read.mockResolvedValueOnce(result).mockRejectedValueOnce({ response: { status: 409 } })
      .mockResolvedValueOnce(result).mockResolvedValueOnce({ ...result, items: [], counts: { ALL: 0, ATTENTION: 0, ORDERED: 0, FUTURE: 0 } })
    const view = mount(CartonScheduleSummary, { props })
    await flushPromises()
    await view.get('[aria-label="汇总下一页"]').trigger('click')
    await flushPromises()
    expect(read.mock.calls[1]?.[0]).toMatchObject({ offset: 50, expected_version: 'verified' })
    expect(view.get('[role=alert]').text()).toContain('翻页期间已更新')
    await view.findAll('button').find(button => button.text() === '刷新并返回第一页')!.trigger('click')
    await flushPromises()
    expect(read.mock.calls[2]?.[0]).toMatchObject({ offset: 0, expected_version: '' })
    await view.get('select[aria-label="筛选排期客户"]').setValue('EMPTY')
    await flushPromises()
    expect(read.mock.calls[3]?.[0]).toMatchObject({ customer_code: 'EMPTY', offset: 0 })
    expect(view.text()).toContain('当前筛选没有排期记录')
    view.unmount()
  })

  it('opens the located queue and page directly, using the locator version and focusing only the exact row', async () => {
    const target = { batch_id: 'batch2', source_sheet: 'ITEM', source_row: 17 }
    const neighbor = { ...result.items[0]!, batch_id: 'batch3' }
    read.mockResolvedValue({ ...result, items: [neighbor, result.items[0]!] })
    const view = mount(CartonScheduleSummary, {
      attachTo: document.body,
      props: { ...props, initialCustomer: 'OTHER', initialSearch: 'old context', location: {
        status: 'FOLDED', factory_id: 'huaxing', filename: 'synthetic.xlsx',
        target, requested: { ...target, batch_id: 'old', source_row: 15 },
        version: 'verified', queue: 'FUTURE', offset: 100, page: 3,
      } },
    })
    await flushPromises()
    expect(read).toHaveBeenCalledTimes(1)
    expect(read.mock.calls[0]?.[0]).toMatchObject({
      queue: 'FUTURE', offset: 100, expected_version: 'verified', customer_code: '', search: '',
    })
    const focusedRow = view.get('tbody tr[tabindex="-1"]')
    expect(focusedRow.attributes('data-source-id')).toBe('["batch2","ITEM",17]')
    expect(document.activeElement).toBe(focusedRow.element)
    expect(view.text()).toContain('已定位折叠代表行')
    view.unmount()
  })

  it('uses the shared filter bar, validates dates, and resets the header search', async () => {
    read.mockResolvedValue(result)
    const view = mount(CartonScheduleSummary, { props })
    await flushPromises()
    await view.setProps({ initialSearch: 'PO-NEW', searchSubmit: 1 })
    await flushPromises()
    expect(read.mock.calls.at(-1)?.[0]).toMatchObject({ search: 'PO-NEW', offset: 0 })
    expect(view.find('input[type=search]').exists()).toBe(false)
    await view.findAll('button').find(button => button.text().includes('更多筛选'))!.trigger('click')
    expect(view.find('[role=group][aria-label="排期筛选"]').exists()).toBe(true)
    const [start, end] = view.findAll('input[type=date]')
    await start!.setValue('2026-12-20')
    await flushPromises()
    const previous = read.mock.calls.length
    await end!.setValue('2026-12-01')
    await flushPromises()
    expect(view.get('#schedule-summary-date-error').text()).toBe('结束日期不能早于开始日期')
    expect(read.mock.calls.length).toBe(previous)
    await end!.setValue('')
    await view.findAll('button').find(button => button.text().includes('更多筛选'))!.trigger('click')
    expect(view.get('[aria-label="已生效的更多筛选"]').text()).toContain('开始日期 2026-12-20')
    await view.findAll('button').find(button => button.text() === '清空筛选')!.trigger('click')
    expect(view.find('[aria-label="已生效的更多筛选"]').exists()).toBe(false)
    await flushPromises()
    expect(view.emitted('clearSearch')).toHaveLength(1)
    expect(read.mock.calls.at(-1)?.[0]).toMatchObject({ search: '', offset: 0 })
    view.unmount()
  })

  it('keeps same-group ordering and picker actions while allowing different carton structures to be marked', async () => {
    const outer = { ...result.items[0]!, has_inner_box: false, batch_orderable: true, same_item_batch_count: 2 }
    const inner = { ...outer, source_row: 18, contract_no: 'CT-INNER', has_inner_box: true, carton_rule: '6/12', same_item_batch_count: 1 }
    const blocked = { ...outer, source_row: 19, label: '缺少订单类型', can_order: false, batch_orderable: false, same_item_batch_count: 0 }
    read.mockResolvedValueOnce({ ...result, items: [outer, inner, blocked] })
      .mockResolvedValue({ ...result, items: [blocked] })
    readGroup.mockResolvedValue({
      rows: [{ ...outer, order_type: '正单', inspection_window: null, inside_filters: true },
        { ...outer, batch_id: 'older-batch', source_row: 51, contract_no: 'CT-OTHER', order_type: '正式PO', inspection_window: null, inside_filters: false }],
      excluded: { '装箱结构不同需单独办理': 1 }, version: 'verified',
    })
    const view = mount(CartonScheduleSummary, {
      props: { ...props, canWork: () => true },
      global: { stubs: { CartonScheduleBatchPicker: {
        props: ['rows'],
        template: '<button type="button" @click="$emit(\'next\', rows.map(row => row.id))">从挑选框继续</button>',
      } } },
    })
    await flushPromises()
    const firstRow = view.findAll('tbody tr')[0]!
    expect(view.findAll('thead th').at(-1)?.classes()).toContain('text-right')
    const operation = firstRow.get('td:last-child > div')
    expect(operation.classes()).toEqual(expect.arrayContaining(['flex', 'items-center', 'justify-end', 'gap-1.5']))
    expect(operation.findAll('button').map(button => button.text())).toEqual(['同货号批下（2）', '标记已下单', '去下单'])
    expect(operation.findAll('[data-primary-action]').map(button => button.text())).toEqual(['去下单'])
    expect(operation.findAll('button')[1]?.attributes('title')).toContain('不生成线上采购单')
    const problem = view.findAll('tbody tr')[2]!
    expect(problem.get('td:last-child [data-primary-action]').text()).toBe('核对原表')
    expect(problem.get('td:first-child').text()).toBe('')
    expect(problem.text()).toContain('订单类型')
    const batchBar = view.get('[aria-label="批量排期操作"]')
    const placement = batchBar.element
    const checkbox = view.get('[aria-label="选择 CT-1 ITEM 17"]')
    await checkbox.setValue(true)
    expect(batchBar.text()).toContain('带上其余 1 条')
    expect(batchBar.findAll('button:enabled').map(button => button.text())).toEqual([
      '带上其余 1 条', '批量标记已下单（1）', '同货号批量下单（1）',
    ])
    const innerCheckbox = view.get<HTMLInputElement>('[aria-label="选择 CT-INNER ITEM 18"]')
    expect(innerCheckbox.element.disabled).toBe(false)
    await innerCheckbox.setValue(true)
    expect(batchBar.findAll('button:enabled').map(button => button.text())).toContain('批量标记已下单（2）')
    expect(batchBar.text()).not.toContain('同货号批量下单')
    expect(batchBar.text()).not.toContain('带上其余')
    await innerCheckbox.setValue(false)
    await checkbox.setValue(false)
    expect(view.get('[aria-label="批量排期操作"]').element).toBe(placement)
    expect(batchBar.findAll('button:disabled')).toHaveLength(0)
    await checkbox.setValue(true)
    await view.findAll('button').find(button => button.text() === '同货号批下（2）')!.trigger('click')
    await flushPromises()
    expect(readGroup).toHaveBeenCalledWith(expect.objectContaining({ customer_code: 'C1', item_no: 'ITEM-1',
      has_inner_box: false, expected_version: 'verified' }), expect.anything(), expect.any(AbortSignal))
    await view.findAll('button').find(button => button.text() === '从挑选框继续')!.trigger('click')
    expect(view.emitted('batch')?.[0]?.[0]).toEqual([expect.objectContaining({ batch_id: 'batch2' }),
      expect.objectContaining({ batch_id: 'older-batch', source_row: 51 })])
    const placeBatch = batchBar.findAll('button').find(button => button.text() === '同货号批量下单（2）')!
    expect(placeBatch.attributes('disabled')).toBeUndefined()
    await placeBatch.trigger('click')
    expect(view.emitted('batch')?.[1]).toEqual(view.emitted('batch')?.[0])
    await view.findAll('button').find(button => button.text() === '批量标记已下单（2）')!.trigger('click')
    expect(view.emitted('bulkMark')?.[0]?.[0]).toHaveLength(2)
    await view.findAll('button').find(button => button.text() === '刷新汇总')!.trigger('click')
    await flushPromises()
    expect(view.findAll('td:last-child button').some(button => button.text().startsWith('同货号批下'))).toBe(false)
    expect(batchBar.findAll('button:disabled')).toHaveLength(0)
    view.unmount()
  })

  it('selects across items and customers for marking and toggles every operable row on the current page', async () => {
    const first = { ...result.items[0]!, batch_orderable: true, same_item_batch_count: 2 }
    const second = { ...first, batch_id: 'other-batch', source_row: 18, contract_no: 'CT-B', item_no: 'ITEM-B' }
    const third = { ...first, source_row: 19, contract_no: 'CT-C', customer_code: 'C2', batch_orderable: false }
    const blocked = { ...first, source_row: 20, contract_no: 'CT-BLOCKED', can_order: false }
    read.mockResolvedValue({ ...result, items: [first, second, third, blocked] })
    const view = mount(CartonScheduleSummary, { props: { ...props, canWork: () => true } })
    await flushPromises()
    const batchBar = view.get('[aria-label="批量排期操作"]')
    const checkbox = (contract: string) => view.get<HTMLInputElement>(`tbody input[aria-label^="选择 ${contract} "]`)
    const header = view.get<HTMLInputElement>('[aria-label="勾选本页可操作排期"]')
    await checkbox('CT-1').setValue(true)
    expect(checkbox('CT-B').element.disabled).toBe(false)
    await checkbox('CT-B').setValue(true)
    expect(header.element.indeterminate).toBe(true)
    const mark = batchBar.findAll('button').find(button => button.text() === '批量标记已下单（2）')!
    expect(mark.attributes('disabled')).toBeUndefined()
    expect(batchBar.text()).not.toContain('同货号批量下单')
    expect(batchBar.text()).toContain('同客户、同货号可批量下单，装数可以不同。有内箱和无内箱的排期需分开选择。')
    await mark.trigger('click')
    expect(view.emitted('bulkMark')?.[0]).toEqual([[first, second]])
    expect(view.emitted('batch')).toBeUndefined()

    await header.setValue(true)
    expect(header.element.indeterminate).toBe(false)
    expect(view.findAll('tbody input:checked')).toHaveLength(3)
    expect(batchBar.text()).toContain('批量标记已下单（3）')
    expect(batchBar.text()).not.toContain('同货号批量下单')
    await header.setValue(false)
    expect(view.findAll('tbody input:checked')).toHaveLength(0)
    expect(batchBar.findAll('button')).toHaveLength(0)
    view.unmount()
  })

  it('limits selection across pages and clears only the current page at the cap', async () => {
    read.mockImplementation(async ({ offset }) => ({
      ...result,
      counts: { ALL: 150, ATTENTION: 150, ORDERED: 0, FUTURE: 0 },
      items: Array.from({ length: 50 }, (_, index) => ({
        ...result.items[0]!, source_row: offset + index + 4, contract_no: `CT-${offset + index}`,
      })),
    }))
    const view = mount(CartonScheduleSummary, { props })
    await flushPromises()
    const pageCheckbox = () => view.get<HTMLInputElement>('[aria-label="勾选本页可操作排期"]')
    for (let i = 0; i < 2; i++) {
      await pageCheckbox().setValue(true)
      if (i === 1) await view.get('tbody input[type=checkbox]').setValue(false)
      await view.get('[aria-label="汇总下一页"]').trigger('click')
      await flushPromises()
    }
    await pageCheckbox().setValue(true)
    expect(view.get('[aria-label="批量排期操作"]').text()).toContain('批量标记已下单（100）')
    expect(view.findAll('tbody input:checked')).toHaveLength(1)
    expect(view.findAll('tbody input:disabled')).toHaveLength(49)
    expect(pageCheckbox().element.indeterminate).toBe(true)
    await pageCheckbox().setValue(true)
    expect(view.findAll('tbody input:checked')).toHaveLength(0)
    expect(view.get('[aria-label="批量排期操作"]').text()).toContain('批量标记已下单（99）')
    view.unmount()
  })

  it('distinguishes Huakang B offline marks from linked purchases without hiding a change review', async () => {
    const row = { ...result.items[0]!, factory_id: 'huakang-b', queue: 'ORDERED' as const, can_order: false }
    const order = { order_no: 'CT-JP-00071', status: 'PENDING_SUPPLIER' }
    read.mockResolvedValue({ ...result, items: [
      { ...row, label: '线下已订', manual_ordered: true },
      { ...row, source_row: 18, contract_no: 'CT-2', label: '系统已下单', orders: [order] },
      { ...row, source_row: 19, contract_no: 'CT-3', queue: 'ATTENTION', label: '排期有新变动待核', manual_ordered: true },
    ] })
    const view = mount(CartonScheduleSummary, { props: { ...props, factoryId: 'huakang-b', canReadOrders: true } })
    try {
      await flushPromises()
      const offline = view.get('tbody tr:first-child .schedule-status-cell')
      expect(offline.text().match(/线下已订/g)).toHaveLength(1)
      expect(offline.text()).not.toContain('系统已下单')
      expect(offline.find('button').exists()).toBe(false)
      const purchased = view.get('tbody tr:nth-child(2) .schedule-status-cell')
      expect(purchased.text()).toContain('系统已下单')
      const link = purchased.get('button')
      expect(link.text()).toContain('采购单')
      expect(link.text()).toContain(order.order_no)
      await link.trigger('click')
      expect(view.emitted('linked')).toEqual([[order.order_no]])
      const hold = view.get('tbody tr:nth-child(3) .schedule-status-cell')
      expect(hold.text()).toContain('排期有变化，先核对')
      expect(hold.text()).toContain('线下已订')
    } finally { view.unmount() }
  })

  it('moves original orders to the status column and opens an accessible list for multiple orders', async () => {
    const row = { ...result.items[0]!, can_order: false }
    const one = { order_no: 'ORDER-A-VERY-LONG-REFERENCE', status: 'CONFIRMED' }
    const two = { order_no: 'ORDER-B', status: 'DRAFT' }
    read.mockResolvedValue({ ...result, items: [
      { ...row, can_review: true, orders: [one] },
      { ...row, source_row: 18, orders: [one, two] },
    ] })
    const view = mount(CartonScheduleSummary, { props, attachTo: document.body })
    await flushPromises()
    const review = view.get('tbody tr:first-child td:last-child')
    expect(review.findAll('button').map(button => button.text())).toEqual(['查看原单', '确认已核对'])
    expect(review.get('[data-primary-action]').classes()).toContain('bg-teal-700')
    const original = view.get('tbody tr:first-child td:nth-child(5) button')
    expect(original.attributes('title')).toBe(one.order_no)
    expect(original.find('.truncate').exists()).toBe(true)
    await original.trigger('click')
    expect(view.emitted('linked')?.at(-1)).toEqual([one.order_no])
    const listButton = view.get('tbody tr:nth-child(2) td:last-child button')
    expect(listButton.text()).toBe('查看原单（2）')
    await listButton.trigger('click')
    await flushPromises()
    const dialog = view.get('[role="dialog"]')
    await dialog.findAll('button').find(button => button.text() === two.order_no)!.trigger('click')
    expect(view.emitted('linked')?.at(-1)).toEqual([two.order_no])
    expect(view.find('[role="dialog"]').exists()).toBe(false)
    view.unmount()
  })

  it('keeps the summary selection and filters alongside a refresh-only header', async () => {
    read.mockResolvedValue(result)
    const view = mount(CartonScheduleSummary, { props: { ...props, initialSearch: 'SO-1', draftLabel: '继续上次草稿' } })
    await flushPromises()
    const batchBar = view.get('[aria-label="批量排期操作"]')
    expect(batchBar.findAll('button:enabled').map(button => button.text())).toEqual(['继续上次草稿'])
    await view.get('[aria-label="选择 CT-1 ITEM 17"]').setValue(true)
    expect(batchBar.text()).toContain('批量标记已下单（1）')
    expect(view.get('header').findAll('button').map(button => button.text())).toEqual(['刷新汇总'])
    expect(download).not.toHaveBeenCalled()
    expect(read.mock.calls[0]?.[0]).toMatchObject({ search: 'SO-1' })
    view.unmount()
  })

  it('downloads the whole factory from history and guards duplicate clicks and failure', async () => {
    let rejectDownload!: (reason: Error) => void
    download.mockImplementationOnce(() => new Promise((_, reject) => { rejectDownload = reject }))
    const view = mount(CartonScheduleHistoryDownload, { props: { factoryId: 'huaxing' } })
    const button = view.get('button')
    expect(button.text()).toBe('导出全厂有效排期')
    await button.trigger('click')
    expect(button.attributes('disabled')).toBeDefined()
    await button.trigger('click')
    expect(download).toHaveBeenCalledExactlyOnceWith('huaxing', expect.any(AbortSignal))
    rejectDownload(new Error('网络异常'))
    await flushPromises()
    expect(view.get('[role="alert"]').text()).toContain('下载排期失败')
    expect(button.attributes('disabled')).toBeUndefined()
    view.unmount()
  })

  it('aborts the history download when the factory or view changes', async () => {
    download.mockImplementation(() => Promise.resolve())
    download.mockImplementationOnce(() => new Promise(() => {}))
    const view = mount(CartonScheduleHistoryDownload, { props: { factoryId: 'huaxing' } })
    await view.get('button').trigger('click')
    const signal = download.mock.calls[0]![1]
    await view.setProps({ factoryId: 'huadeng' })
    expect(signal.aborted).toBe(true)
    await view.get('button').trigger('click')
    expect(download.mock.calls[1]?.[0]).toBe('huadeng')
    view.unmount()
  })

})


it('exposes manual-placement review and shows only the three queues and total', async () => {
  const review = { ...source, changes: [], orders: [], can_order: false, can_review: true,
    manual_ordered: true, review_fingerprint: 'current-evidence' }
  read.mockReset()
  read.mockResolvedValue({ ...result, items: [review],
    counts: { ALL: 2, ATTENTION: 1, FUTURE: 1, ORDERED: 0 } })
  const view = mount(CartonScheduleSummary, { props })
  await flushPromises()
  expect(view.text()).toContain('线下已订')
  await view.findAll('button').find(button => button.text() === '确认已核对')!.trigger('click')
  expect(view.emitted('review')?.[0]?.[0]).toMatchObject({ review_fingerprint: 'current-evidence' })
  const cards = view.get('[aria-label="排期分类"]')
  expect(cards.findAll('button').map(button => button.text())).toEqual([
    '当前需处理 1', '后续待安排 1', '已下单／历史 0', '全部 2',
  ])
  await cards.findAll('button').find(button => button.text().includes('后续待安排'))!.trigger('click')
  await flushPromises()
  expect(read.mock.calls.at(-1)?.[0]).toMatchObject({ queue: 'FUTURE', offset: 0 })
  view.unmount()
})



it('keeps the compact mother and pause labels, details and ordinary row actions', async () => {
  read.mockResolvedValue({ ...result, items: [{
    ...result.items[0]!, note: '客通知暂停', paused: true,
    mother_hint: { contract_no: 'PARENT-1', order_no: 'PO-1', initial_product_quantity: '2522', product_order_quantity: '2622',
      stock: [{ packaging_type: '外箱', unit: '个', inbound: '1261', outbound: '500', balance: '761' }] },
  }] })
  const view = mount(CartonScheduleSummary, { props: { ...props, canWork: () => true },
    global: { stubs: { Teleport: true, CartonOrderDetailDialog: {
      template: '<section role="dialog"><slot /></section>',
    } } } })
  await flushPromises()
  const row = view.get('tbody tr')
  expect(row.text()).toContain('暂停')
  expect(row.text()).not.toContain('净结存')
  expect(row.findAll('button').map(button => button.text())).toEqual(expect.arrayContaining(['去下单', '标记已下单']))
  const byText = (label: string) => view.findAll('button').find(button => button.text() === label)!
  expect(byText('备注 客通知暂停').attributes('title')).toBe('客通知暂停')
  await byText('母单余 761 箱').trigger('click')
  expect(view.get('[role="dialog"]').text()).toContain('母单合同 PARENT-1 · 原采购单 PO-1')
  expect(view.get('[role="dialog"]').text()).toContain('净结存 761')
  expect(view.get('[role="dialog"]').text()).toContain('原采购产品数量 2522')
  expect(view.get('[role="dialog"]').text()).toContain('采购单当前产品数量 2622')
  expect(view.get('header').findAll('button').map(button => button.text())).toEqual(['刷新汇总'])
  view.unmount()
})

it('keeps two compact status lines and only the source row number while preserving source evidence', async () => {
  read.mockResolvedValue({ ...result, items: [{
    ...result.items[0]!, source_row: 8, source_sheet: 'ITEM表', filename: '完整文件.xlsx',
    customer_due_date: '2026-12-10', field_notes: { inspection_window: '验货期需核对原文' },
    changes: [{ field: '验货日期', before: '2026-12-03', after: '2026-12-08' }],
    previous_source: { batch_id: 'older', source_sheet: 'ITEM表', source_row: 16 },
    folded_old_batches: 2, note: '原表备注', orders: [{ order_no: 'PO-1', status: 'SENT' }],
    mother_hint: { contract_no: 'PARENT-1', order_no: 'PO-1', product_order_quantity: null,
      stock: [{ packaging_type: '外箱', unit: '个', inbound: '7', outbound: '7', balance: '0' }] },
  }] })
  const view = mount(CartonScheduleSummary, { props })
  await flushPromises()
  const row = view.get('tbody tr')
  expect(row.text()).toContain('2026-12-10')
  expect(row.text()).toContain('母单已购（库存0）')
  expect(row.text()).toContain('PO-1')
  expect(row.text()).not.toMatch(/看前版|看相邻前版|验货期|原表备注|ITEM表|完整文件/)
  const source = row.get('.schedule-source-cell button')
  expect(source.text()).toBe('第 8 行')
  expect(source.attributes('title')).toContain('完整文件.xlsx')
  await source.trigger('click')
  expect(view.emitted('source')?.[0]?.[0]).toMatchObject({ source_row: 8, folded: { count: 2 } })
  view.unmount()
})

it('shows the former valid date and the new raw text on demand', async () => {
  read.mockReset()
  read.mockResolvedValue({ ...result, items: [{
    ...result.items[0]!, date_lost: true, label: '有效交期丢失待核',
    changes: [{ field: '客户交期', before: '2026-12-10', after: '下月中' }],
    orders: [{ order_no: 'PO-1', status: 'SENT' }], can_order: false, can_review: true,
  }] })
  const view = mount(CartonScheduleSummary, { props, global: { stubs: {
    Teleport: true, CartonOrderDetailDialog: { template: '<section role="dialog"><slot /></section>' },
  } } })
  await flushPromises()
  const row = view.get('tbody tr')
  expect(row.text()).not.toContain('原有效日期')
  expect(row.text()).toContain('确认已核对')
  await row.findAll('button').find(button => button.text() === '原来有交期，新表交期读不出')!.trigger('click')
  expect(view.get('[role="dialog"]').text()).toContain('原有效日期 2026-12-10')
  expect(view.get('[role="dialog"]').text()).toContain('新版原文 下月中')
  view.unmount()
})

it('keeps schedule selection and a non-modal editor until work finishes, then loads the latest rows', async () => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
  const { http } = await import('@/lib/http')
  const poll = vi.spyOn(http, 'get').mockResolvedValue({ data: { revision: 'new' } })
  read.mockReset()
  read.mockResolvedValueOnce({ ...result, live_revision: 'old' })
    .mockResolvedValue({ ...result, live_revision: 'new', counts: { ...result.counts, ATTENTION: 52 } })
  const view = mount(CartonScheduleSummary, { props })
  try {
    await flushPromises()
    const box = view.get('[aria-label="选择 CT-1 ITEM 17"]')
    await box.setValue(true)
    await vi.advanceTimersByTimeAsync(15001)
    expect(view.text()).toContain('数据有更新')
    expect((box.element as HTMLInputElement).checked).toBe(true)
    await view.setProps({ livePaused: true })
    await box.setValue(false)
    await vi.advanceTimersByTimeAsync(15001)
    expect(read).toHaveBeenCalledTimes(1)
    await view.setProps({ livePaused: false })
    await vi.advanceTimersByTimeAsync(1)
    await flushPromises()
    expect(view.text()).toContain('当前需处理 52')
    expect(view.text()).not.toContain('数据有更新')
    expect(read).toHaveBeenCalledTimes(2)
  } finally {
    view.unmount()
    poll.mockRestore()
    vi.useRealTimers()
  }
})


it.each(['huakang-a', 'huakang-b', 'huadeng', 'huaxing'])(
  'keeps four work queues and no extra prompt for untyped source rows in %s', async factoryId => {
    read.mockReset()
    read.mockResolvedValue({ ...result, data_issue_count: 1,
      items: [{ ...result.items[0]!, factory_id: factoryId, order_type: '补充合同' }] })
    const view = mount(CartonScheduleSummary, { props: { ...props, factoryId } })
    await flushPromises()
    expect(view.get('tbody').text()).toContain('补充合同')
    const cards = view.get('[aria-label="排期分类"]').findAll('button')
    expect(cards.map(card => card.text())).toEqual(['当前需处理 51', '后续待安排 1', '已下单／历史 1', '全部 53'])
    expect(view.text()).not.toContain('资料待确认')
    await cards[3]!.trigger('click')
    await flushPromises()
    expect(read.mock.calls.at(-1)?.[0]).toMatchObject({ factory_id: factoryId, queue: 'ALL', offset: 0 })
    expect(view.text()).not.toContain('资料待确认')
    view.unmount()
  },
)
