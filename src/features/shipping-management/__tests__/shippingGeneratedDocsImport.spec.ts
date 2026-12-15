import { DOMWrapper, flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import ShippingGeneratedDocs from '../ShippingGeneratedDocs.vue'
import ShippingSoSchedulePanel from '../ShippingSoSchedulePanel.vue'
import ShippingTruckSchedulePanel from '../ShippingTruckSchedulePanel.vue'
import ShippingBulkTruckSheetPanel from '../ShippingBulkTruckSheetPanel.vue'
import ShippingBrandField from '../ShippingBrandField.vue'
import ShippingTruckExportHistory from '../ShippingTruckExportHistory.vue'
import ShippingLoadingSheetPanel from '../ShippingLoadingSheetPanel.vue'
import ShippingSupplementPanel from '../ShippingSupplementPanel.vue'
import ShippingWorkbookPreviewModal from '../ShippingWorkbookPreviewModal.vue'
import * as shippingDownloads from '../downloadBlob'

const listGeneratedDocsMock = vi.hoisted(() => vi.fn())
const getGeneratedDocMock = vi.hoisted(() => vi.fn())
const searchScheduleProductsMock = vi.hoisted(() => vi.fn())
const draftLoadingSheetMock = vi.hoisted(() => vi.fn())
const draftBulkTruckSheetMock = vi.hoisted(() => vi.fn())
const exportBulkTruckSheetMock = vi.hoisted(() => vi.fn())
const exportSupplementSheetMock = vi.hoisted(() => vi.fn())
const previewGeneratedDocMock = vi.hoisted(() => vi.fn())
const previewLoadingSheetMock = vi.hoisted(() => vi.fn())
const getLoadingSheetMock = vi.hoisted(() => vi.fn())
const listLoadingSheetsMock = vi.hoisted(() => vi.fn().mockResolvedValue([]))
const downloadLoadingSheetMock = vi.hoisted(() => vi.fn())
const downloadGeneratedDocMock = vi.hoisted(() => vi.fn())
const downloadGeneratedDocAttachmentMock = vi.hoisted(() => vi.fn())
const updateGeneratedDocHeaderMock = vi.hoisted(() => vi.fn())
const listTruckSources = vi.hoisted(() => vi.fn().mockResolvedValue([]))
const importTruckSource = vi.hoisted(() => vi.fn())
const draftSupplementSheetMock = vi.hoisted(() => vi.fn())
const lookupSupplementPurchaseOrdersMock = vi.hoisted(() => vi.fn())

vi.mock('../shipmentWeightMappings', () => ({
  loadWeightCatalog: async () => ({
    incomplete: false,
    byCode: new Map([
      ['KW-9508290536', [{ grossPerCarton: 66, netPerCarton: 64.25, date: '', source: '手工' }]],
      ['DUAL-RATE', [
        { grossPerCarton: 1.06, netPerCarton: 0.64, date: '2026-11-20', source: '登记' },
        { grossPerCarton: 1.05, netPerCarton: 0.6, date: '2026-11-21', source: '登记' },
      ]],
    ]),
  }),
}))

vi.mock('@/api/shippingMail', () => ({
  listGeneratedDocs: listGeneratedDocsMock,
  getGeneratedDoc: getGeneratedDocMock,
  searchScheduleProducts: searchScheduleProductsMock,
  updateGeneratedDoc: vi.fn(),
  deleteGeneratedDoc: vi.fn(),
  draftLoadingSheet: draftLoadingSheetMock,
  draftBulkTruckSheet: draftBulkTruckSheetMock,
  exportBulkTruckSheet: exportBulkTruckSheetMock,
  exportLoadingSheet: vi.fn(),
  getNextCabinetNumber: vi.fn().mockResolvedValue('W1'),
  getLoadingSheet: getLoadingSheetMock,
  listLoadingSheets: listLoadingSheetsMock,
  listSupplementTruckSources: listTruckSources,
  importSupplementTruckSource: importTruckSource,
  listShippingSheetBrands: vi.fn().mockResolvedValue(['已保存客户']),
  downloadLoadingSheet: downloadLoadingSheetMock,
  lookupScheduleLines: vi.fn().mockResolvedValue([]),
  previewLoadingSheet: previewLoadingSheetMock,
  previewGeneratedDoc: previewGeneratedDocMock,
  downloadGeneratedDoc: downloadGeneratedDocMock,
  downloadGeneratedDocAttachment: downloadGeneratedDocAttachmentMock,
  updateGeneratedDocHeader: updateGeneratedDocHeaderMock,
  draftSupplementSheet: draftSupplementSheetMock,
  lookupSupplementPurchaseOrders: lookupSupplementPurchaseOrdersMock,
  exportSupplementSheet: exportSupplementSheetMock,
}))

vi.mock('@/api/shippingTasks', () => ({
  listShippingTasks: vi.fn().mockResolvedValue([]),
}))

describe('ShippingGeneratedDocs mail panel', () => {
  it.each(['so', 'truck'] as const)('folds the list and panel independently while preserving the %s draft', async (module) => {
    vi.stubGlobal('localStorage', {
      getItem: vi.fn().mockReturnValue(null),
      setItem: vi.fn(),
    })
    const doc = {
      id: 'mail-panel-doc',
      task_id: 'mail-panel-task',
      filename: 'mail-panel.xlsx',
      module,
      created_at: '2026-11-23T08:00:00Z',
    }
    listGeneratedDocsMock.mockResolvedValue([doc])
    getGeneratedDocMock.mockResolvedValue({ ...doc, header: {}, lines: [] })

    const wrapper = mount(ShippingGeneratedDocs, {
      attachTo: document.body,
      props: { factoryId: 'huaxing', module, heading: '邮件信息资料' },
    })
    await flushPromises()

    const toggle = wrapper.get('button[aria-label="收起邮件信息资料"]')
    const content = wrapper.get(`[id="${toggle.attributes('aria-controls')}"]`)
    const getConsignee = () => content.findAll('label').find(label => label.text().includes('收货商'))!.get('input')
    const getListToggle = (label: string) => wrapper.findAll('button').find(button => button.text() === label)!
    const listToggle = getListToggle('收起邮件列表')
    const listId = listToggle.attributes('aria-controls')
    const getList = () => wrapper.get(`[id="${listId}"]`)
    await getConsignee().setValue('草稿收货商')
    await wrapper.get('input[aria-label="全选生成文件"]').setValue(true)
    const listRequests = listGeneratedDocsMock.mock.calls.length

    await listToggle.trigger('click')
    expect(listToggle.text()).toBe('展开邮件列表')
    expect(listToggle.attributes('aria-expanded')).toBe('false')
    expect(getList().isVisible()).toBe(false)
    expect(getConsignee().isVisible()).toBe(true)
    expect(getConsignee().element.value).toBe('草稿收货商')

    await toggle.trigger('click')
    expect(toggle.text()).toBe('展开')
    expect(toggle.attributes('aria-expanded')).toBe('false')
    expect(content.isVisible()).toBe(false)

    await toggle.trigger('click')
    expect(toggle.attributes('aria-expanded')).toBe('true')
    expect(content.isVisible()).toBe(true)
    expect(getConsignee().element.value).toBe('草稿收货商')
    expect(wrapper.get('input[aria-label="全选生成文件"]').element).toHaveProperty('checked', true)
    expect(getList().isVisible()).toBe(false)

    await getListToggle('展开邮件列表').trigger('click')
    expect(getListToggle('收起邮件列表').attributes('aria-expanded')).toBe('true')
    expect(getList().isVisible()).toBe(true)
    expect(getList().get('input[type="checkbox"]').element).toHaveProperty('checked', true)
    expect(listGeneratedDocsMock).toHaveBeenCalledTimes(listRequests)
    wrapper.unmount()
  })
})

describe('ShippingGeneratedDocs schedule import fallback', () => {
  beforeEach(() => {
    vi.stubGlobal('localStorage', { getItem: vi.fn().mockReturnValue(null), setItem: vi.fn() })
  })

  it.each(['import-cabinet', 'import-w217'] as const)('resolves the same factory products for %s when the mail document has no lines', async (event) => {
    vi.stubGlobal('localStorage', {
      getItem: vi.fn().mockReturnValue(null),
      setItem: vi.fn(),
    })
    listGeneratedDocsMock.mockResolvedValue([
      {
        id: 'doc-1',
        task_id: 'task-1',
        filename: '1x40HC.pdf',
        module: 'so',
        created_at: '2026-11-23T08:00:00Z',
        header: { contractNo: '166636625' },
      },
    ])
    getGeneratedDocMock.mockResolvedValue({
      id: 'doc-1',
      task_id: 'task-1',
      filename: '1x40HC.pdf',
      module: 'so',
      header: { contractNo: '166636625', soNo: '48420550', brandName: '原品牌', destinationCountry: '德国' },
      lines: [],
    })
    searchScheduleProductsMock.mockResolvedValue([
      {
        product_code: 'PLASTIC-48420550',
        product_name: '塑胶玩具',
        quantity: 25020,
        cartons: 2085,
        contract_no: '166636625',
        customer_po: 'CCN4047078-V1',
        country: '美国',
      },
    ])

    const wrapper = mount(ShippingGeneratedDocs, {
      attachTo: document.body,
      props: { factoryId: 'huaxing', module: 'so', w217Target: event === 'import-w217' },
    })

    await flushPromises()

    const label = event === 'import-w217' ? '导入 W217 明细' : '导入柜表'
    const importBtn = wrapper.findAll('button').find((btn) => btn.text().includes(label))
    expect(importBtn).toBeTruthy()
    const pendingMarker = () => wrapper.find('[aria-label="待导入邮件"]').exists()
    expect(pendingMarker()).toBe(true)
    if (event === 'import-w217') {
      const brandField = wrapper.findAll('label').find(field => field.text().startsWith('品牌'))!
      await brandField.get('input').setValue('手填品牌')
    }
    await importBtn!.trigger('click')
    await flushPromises()

    const emitted = wrapper.emitted(event)
    expect(emitted).toBeTruthy()
    if (event === 'import-w217') {
      expect(pendingMarker()).toBe(true)
      const confirmImport = emitted![0][1] as () => void
      confirmImport()
      await flushPromises()
    }
    expect(pendingMarker()).toBe(false)
    const savedTarget = event === 'import-w217' ? 'w217' : 'cabinet'
    expect(localStorage.setItem).toHaveBeenCalledWith(`shipping-${savedTarget}-imported:huaxing:doc-1`, '1')
    const country = wrapper.get<HTMLInputElement>('input[aria-label="出口国家"]')
    expect(country.element.value).toBe('德国')
    expect(emitted![0][0].header).toMatchObject({ destinationCountry: '德国' })
    if (event === 'import-w217') {
      expect(emitted![0][0].header).toMatchObject({ brandName: '手填品牌', brandNote: '手填品牌', bookingNo: '48420550' })
    }
    expect(wrapper.emitted(event === 'import-w217' ? 'import-cabinet' : 'import-w217')).toBeUndefined()
    expect(emitted![0][0].lines).toHaveLength(1)
    expect(emitted![0][0].lines[0]).toMatchObject({
      contract: '166636625',
      filingCode: 'PLASTIC-48420550',
      product_code: 'PLASTIC-48420550',
      quantity: 25020,
      cartons: 2085,
      cartonMark: 'CCN4047078-V1',
      country: '德国',
    })
    if (event === 'import-w217') {
      const trigger = wrapper.get<HTMLButtonElement>('button[aria-label="选择出口国家"]')
      trigger.element.focus()
      await trigger.trigger('keydown', { key: 'ArrowDown' })
      await flushPromises()
      const menu = new DOMWrapper(document.getElementById(trigger.attributes('aria-controls'))!)
      await menu.findAll('[role="menuitem"]').find(option => option.text() === '中国')!.trigger('click')
    } else {
      await country.setValue('加拿大')
    }
    await importBtn!.trigger('click')
    await flushPromises()
    const corrected = event === 'import-w217' ? '中国' : '加拿大'
    const last = wrapper.emitted(event)!.at(-1)![0] as { header: object; lines: object[] }
    expect(last.header).toMatchObject({ destinationCountry: corrected })
    await wrapper.findAll('button').find(button => button.text().trim() === '刷新')!.trigger('click')
    await flushPromises()
    expect(pendingMarker()).toBe(false)
    if (event === 'import-w217') {
      await wrapper.setProps({ w217Target: false })
      expect(pendingMarker()).toBe(false)
      expect(wrapper.text()).not.toContain('已导入柜表')
    }
    expect(last.lines[0]).toMatchObject({ country: corrected })
    wrapper.unmount()
  })

  it('does not emit W217 mail lines if the form changes during the lookup', async () => {
    const doc = { id: 'deferred-mail', filename: 'test.xlsx', task_id: 'mail-task', module: 'so', created_at: '' }
    listGeneratedDocsMock.mockResolvedValue([doc])
    getGeneratedDocMock.mockResolvedValue({ ...doc, header: { contractNo: '000101' }, lines: [] })
    let complete!: (items: Array<Record<string, unknown>>) => void
    const pending = new Promise<Array<Record<string, unknown>>>(resolve => { complete = resolve })
    searchScheduleProductsMock.mockReset().mockResolvedValue([])
    const wrapper = mount(ShippingGeneratedDocs, { props: { factoryId: 'huaxing', module: 'so', w217Target: true } })
    try {
      await flushPromises()
      searchScheduleProductsMock.mockResolvedValueOnce(pending)
      const contract = wrapper.findAll('label').find(label => label.text().includes('合同号') && label.find('input').exists())!.get('input')
      await wrapper.findAll('button').find(button => button.text() === '导入 W217 明细')!.trigger('click')
      await contract.setValue('000102')
      complete([{ product_code: 'DEFERRED-1', contract_no: '000101', quantity: 10, cartons: 1 }])
      await flushPromises()
      expect(wrapper.emitted('import-w217')).toBeUndefined()
      expect(wrapper.find('[aria-label="待导入邮件"]').exists()).toBe(true)
      expect(wrapper.text()).toContain('邮件资料已修改，请重新导入')
    } finally {
      wrapper.unmount()
    }
  })

  it.each([['so', '导入柜表'], ['truck', '导入盐田散货W柜']] as const)('keeps %s mail pending when the import page closes during lookup', async (module, label) => {
    const doc = { id: 'closing-mail', task_id: 'closing-task', filename: '等待排期的邮件.xlsx', module, created_at: '' }
    const matches = [{ product_code: 'A001', contract_no: '000103', cartons: 2 }]
    let finishLookup!: (data: typeof matches) => void
    listGeneratedDocsMock.mockResolvedValue([doc])
    getGeneratedDocMock.mockReset().mockResolvedValue({ ...doc, header: { contractNo: '000103' }, lines: [] })
    searchScheduleProductsMock.mockReset().mockResolvedValue([])
    const wrapper = mount(ShippingGeneratedDocs, { props: { factoryId: 'huaxing', module } })
    await flushPromises()
    searchScheduleProductsMock.mockReturnValueOnce(new Promise(resolve => { finishLookup = resolve }))
    await wrapper.findAll('button').find(button => button.text() === label)!.trigger('click')
    wrapper.unmount()
    finishLookup(matches)
    await flushPromises()
    expect(localStorage.setItem).not.toHaveBeenCalled()
  })

  it('keeps the edited country when an older mail detail returns after switching records', async () => {
    const first = { id: 'first-country-mail', task_id: 'first-task', filename: '第一封邮件.xls', module: 'so_dk', created_at: '' }
    const second = { ...first, id: 'second-country-mail', task_id: 'second-task', filename: '第二封邮件.xls' }
    const firstDetail = { ...first, header: { destinationCountry: '德国' }, lines: [] }
    let finishFirst!: (doc: typeof firstDetail) => void
    listGeneratedDocsMock.mockResolvedValue([first, second])
    getGeneratedDocMock.mockReset().mockReturnValueOnce(new Promise(resolve => { finishFirst = resolve }))
      .mockResolvedValueOnce({ ...second, header: { destinationCountry: '英国' }, lines: [] })
    searchScheduleProductsMock.mockResolvedValue([])
    const wrapper = mount(ShippingGeneratedDocs, { props: { factoryId: 'huaxing', module: 'so' } })
    try {
      await flushPromises()
      expect(getGeneratedDocMock).toHaveBeenNthCalledWith(1, 'huaxing', first.id)
      await wrapper.findAll('button').find(button => button.text() === second.filename)!.trigger('click')
      await flushPromises()
      const country = wrapper.get<HTMLInputElement>('input[aria-label="出口国家"]')
      expect(country.element.value).toBe('英国')
      await country.setValue('中国')
      finishFirst(firstDetail)
      await flushPromises()
      expect(country.element.value).toBe('中国')
    } finally {
      wrapper.unmount()
      vi.unstubAllGlobals()
    }
  })

  it('imports a truck list row with its own mail country instead of the selected record country', async () => {
    const first = { id: 'country-a', task_id: 'task-a', filename: 'A.xlsx', module: 'truck_bulk', created_at: '' }
    const second = { ...first, id: 'country-b', task_id: 'task-b', filename: 'B.xlsx' }
    listGeneratedDocsMock.mockResolvedValue([first, second])
    getGeneratedDocMock.mockReset().mockImplementation(async (_factory, id) => id === second.id
      ? { ...second, header: { country: '中国', contractNo: 'B-001' }, lines: [] }
      : { ...first, header: { country: '德国' }, lines: [] })
    searchScheduleProductsMock.mockResolvedValue([{ contract_no: 'B-001', product_code: 'ITEM-B', country: '美国', quantity: 2 }])
    const wrapper = mount(ShippingGeneratedDocs, { props: { factoryId: 'huadeng', module: 'truck', compact: true } })
    try {
      await flushPromises()
      const imports = wrapper.findAll('button').filter(button => button.text() === '导入')
      expect(imports).toHaveLength(2)
      await imports[1]!.trigger('click')
      await flushPromises()
      expect(wrapper.emitted('import-truck')?.[0]?.[0]).toMatchObject({
        taskId: second.task_id,
        header: { country: '中国' },
        lines: [{ filingCode: 'ITEM-B', country: '中国' }],
      })
    } finally {
      wrapper.unmount()
      vi.unstubAllGlobals()
    }
  })

  it('requires the known PO when filling missing W217 mail detail from the schedule', async () => {
    const doc = { id: 'po-mail', filename: 'test.xlsx', task_id: 'mail-task', module: 'so', created_at: '' }
    const wrongPo = { contract_no: '000101', product_code: 'W 217', customer_po: '00008', quantity: 80 }
    const rightPo = { ...wrongPo, customer_po: '00007', quantity: 70 }
    listGeneratedDocsMock.mockResolvedValue([doc])
    getGeneratedDocMock.mockResolvedValue({ ...doc, header: { contractNo: '000101', filingCode: 'W 217', poNo: '00007' }, lines: [] })
    searchScheduleProductsMock.mockResolvedValue([wrongPo])
    const wrapper = mount(ShippingGeneratedDocs, { props: { factoryId: 'huaxing', module: 'so', w217Target: true } })
    try {
      await flushPromises()
      const importButton = wrapper.findAll('button').find(button => button.text() === '导入 W217 明细')!
      await importButton.trigger('click')
      await flushPromises()
      expect(wrapper.emitted('import-w217')).toBeUndefined()
      expect(wrapper.text()).toContain('PO 00007')
      expect(searchScheduleProductsMock).toHaveBeenLastCalledWith('huaxing', '000101 W 217 00007')

      searchScheduleProductsMock.mockResolvedValueOnce([wrongPo, { ...rightPo, contract_no: '000102' }, rightPo])
      await importButton.trigger('click')
      await flushPromises()
      const emitted = wrapper.emitted<{ lines: Array<Record<string, unknown>> }[]>('import-w217')!
      expect(emitted[0]![0]!.lines).toEqual([expect.objectContaining({ contract: '000101', po: '00007', cartonMark: '00007', quantity: 70 })])
    } finally {
      wrapper.unmount()
    }
  })

  it.each([
    ['so', false, '导入柜表'], ['so', true, '导入 W217 明细'], ['truck', false, '导入盐田散货W柜'],
  ] as const)('keeps only the import action for Huakang A %s with W217 selected: %s', async (module, w217Target, expected) => {
    const doc = { id: 'huakang-mail', filename: 'test.xlsx', task_id: 'mail', module: 'so_dk', created_at: '' }
    listGeneratedDocsMock.mockResolvedValue([doc])
    getGeneratedDocMock.mockResolvedValue({ ...doc, header: {}, lines: [] })
    const wrapper = mount(ShippingGeneratedDocs, { props: { factoryId: 'huakang-a', module, w217Target } })
    try {
      await flushPromises()
      const buttons = wrapper.findAll('button').map(button => button.text())
      expect(buttons).toContain(expected)
      expect(buttons).not.toContain('下载')
      expect(buttons).not.toContain('导出邮件')
      expect(buttons).not.toContain('打开详情信息')
      expect(buttons.filter(label => label === '删除')).toHaveLength(1)
    } finally {
      wrapper.unmount()
    }
  })

  it('uses the cargo PO when the mail has none and respects a manually entered PO', async () => {
    const doc = { id: 'po-from-cargo', filename: 'test.xlsx', task_id: 'mail-task', module: 'so', created_at: '' }
    const schedule = [
      { contract_no: '000101', product_code: 'ITEM-A', customer_po: '00007', quantity: 70 },
      { contract_no: '000101', product_code: 'ITEM-B', customer_po: '00008', quantity: 80 },
    ]
    listGeneratedDocsMock.mockResolvedValue([doc])
    getGeneratedDocMock.mockResolvedValue({ ...doc, header: { contractNo: '000101', filingCode: 'ITEM-B' }, lines: [] })
    searchScheduleProductsMock.mockResolvedValue(schedule)
    const wrapper = mount(ShippingGeneratedDocs, { props: { factoryId: 'huaxing', module: 'so' } })
    try {
      await flushPromises()
      const po = wrapper.findAll('label').find(label => label.text().includes('PO（箱唛）'))!.get('input')
      const findButton = (label: string) => wrapper.findAll('button').find(button => button.text() === label)
      const expectSimplified = () => {
        const labels = wrapper.findAll('label').filter(label => label.find('span > span').exists())
          .map(label => label.get('span').element.firstChild?.textContent?.trim())
        for (const field of ['柜', '柜重', '成交方式', '船务']) {
          expect(labels).not.toContain(field)
        }
        expect(findButton('下载')).toBeUndefined()
        expect(findButton('导出邮件')).toBeUndefined()
        expect(findButton('打开详情信息')).toBeUndefined()
        expect(wrapper.find('dl').exists()).toBe(false)
        expect(wrapper.findAll('button').filter(button => button.text() === '删除')).toHaveLength(1)
      }
      expect(po.element.value).toBe('00007')
      expectSimplified()
      await wrapper.setProps({ w217Target: true })
      expect(po.element.value).toBe('')
      expectSimplified()
      const importButton = findButton('导入 W217 明细')!
      await importButton.trigger('click')
      await flushPromises()
      const emitted = wrapper.emitted<{ lines: Array<Record<string, unknown>> }[]>('import-w217')!
      expect(emitted[0]![0]!.lines).toEqual([expect.objectContaining({ filingCode: 'ITEM-B', po: '00008', quantity: 80 })])
      expect(searchScheduleProductsMock).toHaveBeenLastCalledWith('huaxing', '000101 ITEM-B')

      await po.setValue('00007')
      await importButton.trigger('click')
      await flushPromises()
      expect(wrapper.emitted('import-w217')).toHaveLength(1)
      expect(wrapper.text()).toContain('PO 00007')
      expect(searchScheduleProductsMock).toHaveBeenLastCalledWith('huaxing', '000101 ITEM-B 00007')
      await wrapper.setProps({ w217Target: false })
      expectSimplified()
      expect(findButton('导入柜表')).toBeDefined()
    } finally {
      wrapper.unmount()
    }
  })

  it('waits for the user to select mail when the requested W car task has no listed mail', async () => {
    const unrelated = { id: 'unrelated', task_id: 'other-task', module: 'so_dk', filename: 'other.xls', created_at: '' }
    listGeneratedDocsMock.mockResolvedValue([unrelated])
    getGeneratedDocMock.mockClear().mockResolvedValue({ ...unrelated, header: {}, lines: [] })
    const wrapper = mount(ShippingGeneratedDocs, {
      props: { factoryId: 'huaxing', module: 'so', w217Target: true, initialMailTaskId: 'request-task' },
    })
    try {
      await flushPromises()
      expect(getGeneratedDocMock).not.toHaveBeenCalled()
      expect(wrapper.text()).toContain('未找到本次 W 柜的邮件资料')
      await wrapper.findAll('button').find(button => button.text() === 'other.xls')!.trigger('click')
      await flushPromises()
      expect(getGeneratedDocMock).toHaveBeenCalledExactlyOnceWith('huaxing', 'unrelated')
      expect(wrapper.text()).toContain('导入 W217 明细')
      expect(wrapper.text()).not.toContain('未找到本次 W 柜的邮件资料')
    } finally {
      wrapper.unmount()
    }
  })

  it('validates each W217 mail line against its own contract and keeps mail order', async () => {
    const doc = { id: 'multi-contract', filename: 'test.xlsx', task_id: 'mail-task', module: 'so', created_at: '' }
    const header = { contractNo: '000101', brandNote: '邮件品牌' }
    const first = { contract_no: '000101', product_code: 'W 217', product_name: '产品 A' }
    const second = { contract_no: '000102', product_code: 'W 217', product_name: '产品 B' }
    const third = { contract_no: '000101', product_code: 'OTHER', product_name: '产品 C' }
    const lines = [
      { contract: '000101', filingCode: 'w 217', quantity: 10 },
      { contract: '000102', filingCode: 'W 217', quantity: 20 },
      { contract: '000101', filingCode: 'OTHER', quantity: 30 },
    ]
    listGeneratedDocsMock.mockResolvedValue([doc])
    getGeneratedDocMock.mockResolvedValue({ ...doc, header, lines })
    searchScheduleProductsMock.mockImplementation(async (_factory: string, query: string) =>
      query === '000101' ? [first, third] : [first, { ...second, product_code: 'WRONG' }])
    const wrapper = mount(ShippingGeneratedDocs, { props: { factoryId: 'huaxing', module: 'so', w217Target: true } })
    try {
      await flushPromises()
      const importButton = wrapper.findAll('button').find(button => button.text() === '导入 W217 明细')!
      await importButton.trigger('click')
      await flushPromises()
      expect(wrapper.emitted('import-w217')).toBeUndefined()
      expect(wrapper.text()).toContain('产品编号 W 217 在厂区总排期不存在')

      searchScheduleProductsMock.mockImplementation(async (_factory: string, query: string) => query === '000101' ? [first, third] : [second])
      await importButton.trigger('click')
      await flushPromises()
      const emitted = wrapper.emitted<{ lines: Array<Record<string, unknown>> }[]>('import-w217')!
      expect(emitted[0]![0]!.lines).toEqual([
        expect.objectContaining({ contract: '000101', quantity: 10, name: '产品 A' }),
        expect.objectContaining({ contract: '000102', quantity: 20, name: '产品 B' }),
        expect.objectContaining({ contract: '000101', quantity: 30, name: '产品 C' }),
      ])
    } finally {
      wrapper.unmount()
    }
  })

  it('copies the generated document PO and line brand into the cabinet draft', async () => {
    vi.stubGlobal('localStorage', {
      getItem: vi.fn().mockReturnValue(null),
      setItem: vi.fn(),
    })
    listGeneratedDocsMock.mockResolvedValue([
      {
        id: 'doc-one',
        task_id: 'task-one',
        filename: 'SO.xls',
        module: 'so',
        created_at: '2026-11-24T08:00:00Z',
        header: { contractNo: 'HAMN00411A', poNo: 'SCAN7446698', bookingNo: 'HKGGC6501802' },
      },
    ])
    getGeneratedDocMock.mockResolvedValue({
      id: 'doc-one',
      task_id: 'task-one',
      filename: 'SO.xls',
      module: 'so',
      header: { contractNo: 'HAMN00411A', poNo: 'SCAN7446698', bookingNo: 'HKGGC6501802' },
      lines: [],
    })
    searchScheduleProductsMock.mockResolvedValue([
      {
        product_code: 'TRICYCLE-6501802',
        product_name: '三轮车',
        brand: '三轮车品牌',
        quantity: 1200,
        contract_no: 'HAMN00411A',
        customer_po: 'SCAN7446698',
      },
    ])
    draftLoadingSheetMock.mockRejectedValue(new Error('offline'))

    const wrapper = mount(ShippingSoSchedulePanel, {
      props: { factoryId: 'huaxing' },
    })

    await flushPromises()

    const importBtn = wrapper.findAll('button').find((btn) => btn.text().includes('导入柜表'))
    expect(importBtn).toBeTruthy()
    await importBtn!.trigger('click')
    await flushPromises()

    const poLabels = wrapper.findAll('label').filter((el) => el.text().trim().startsWith('PO（箱唛）'))
    expect(poLabels.length).toBeGreaterThanOrEqual(2)
    const cabinetPoInput = poLabels[poLabels.length - 1]!.get('input')
    expect((cabinetPoInput.element as HTMLInputElement).value).toBe('SCAN7446698')
    expect(wrapper.get<HTMLInputElement>('input[aria-label="第1行品牌"]').element.value).toBe('三轮车品牌')
    wrapper.unmount()
  })

  it('displays email_name on generated doc pills when email_name is available', async () => {
    vi.stubGlobal('localStorage', {
      getItem: vi.fn().mockReturnValue(null),
      setItem: vi.fn(),
    })
    listGeneratedDocsMock.mockResolvedValue([
      {
        id: 'doc-mail-1',
        task_id: 'task-mail-1',
        filename: '车的排出货表_盐田散货_EMLSO202611.xlsx',
        email_name: 'Booking Amendment EMLSO202611 - revised again',
        module: 'truck_bulk',
        created_at: '2026-11-24T08:00:00Z',
        header: { contractNo: 'HAMN00411A' },
      },
      {
        id: 'doc-mail-2',
        task_id: 'task-mail-2',
        filename: '成隆达运输，出盐田_48420550.xls',
        module: 'so_dk',
        created_at: '2026-11-24T08:00:00Z',
        header: { contractNo: '166636625' },
      },
    ])
    getGeneratedDocMock.mockResolvedValue({
      id: 'doc-mail-1',
      task_id: 'task-mail-1',
      filename: '车的排出货表_盐田散货_EMLSO202611.xlsx',
      email_name: 'Booking Amendment EMLSO202611 - revised again',
      module: 'truck_bulk',
      header: { contractNo: 'HAMN00411A' },
      lines: [],
    })

    const wrapper = mount(ShippingGeneratedDocs, {
      props: { factoryId: 'huaxing', module: 'truck' },
    })

    await flushPromises()

    const pillTexts = wrapper.findAll('button span.truncate').map((el) => el.text())
    expect(pillTexts).toEqual([
      'Booking Amendment EMLSO202611 - revised again',
      '成隆达运输，出盐田_48420550.xls',
    ])
  })

  it('shows the truck weight choices again when either filled carton weight is cleared', async () => {
    const wrapper = mount(ShippingBulkTruckSheetPanel, {
      props: { factoryId: 'huaxing' },
      global: { stubs: { ShippingTruckExportHistory: true } },
    })
    try {
      await flushPromises()
      const row = wrapper.get('tr[data-shipping-detail]')
      const columns = wrapper.findAll('thead th').map(header => header.text())
      const input = (label: string) => row.findAll('td')[columns.indexOf(label)]!.get<HTMLInputElement>('input')
      const weightChoice = 'select[aria-label="第1行选择每箱毛重和净重"]'
      await input('工厂备案货号').setValue('DUAL-RATE')
      await flushPromises()

      await row.get(weightChoice).setValue('0')
      expect(input('每箱毛重').element.value).toBe('1.06')
      expect(input('每箱净重').element.value).toBe('0.64')
      expect(row.find(weightChoice).exists()).toBe(false)

      await input('每箱净重').setValue('')
      expect(row.get(weightChoice).findAll('option')).toHaveLength(3)
      expect(input('每箱毛重').element.value).toBe('1.06')
      await input('每箱净重').setValue('0')
      expect(row.find(weightChoice).exists()).toBe(false)

      await input('每箱毛重').setValue('')
      expect(row.get(weightChoice).findAll('option')).toHaveLength(3)
      expect(input('每箱净重').element.value).toBe('0')
    } finally {
      wrapper.unmount()
    }
  })

  it('retains a saved manual truck heading and schedule lines after simplifying the Huaxing mail panel', async () => {
    const manualTitle = '我的公司运输，出东莞冠宏仓'
    vi.stubGlobal('localStorage', {
      getItem: vi.fn().mockReturnValue(null),
      setItem: vi.fn(),
    })
    vi.stubGlobal('URL', {
      createObjectURL: vi.fn().mockReturnValue('blob:mock-xls'),
      revokeObjectURL: vi.fn(),
    })
    const truckBlob = new Blob(['xls-bytes'])
    const truckFilename = '客户专用车货单.xls'
    exportBulkTruckSheetMock.mockResolvedValue({ blob: truckBlob, filename: truckFilename })
    listGeneratedDocsMock.mockResolvedValue([
      {
        id: 'doc-cosco',
        task_id: 'task-cosco',
        filename: '车的排出货表_盐田散货_COSU9508290536.xlsx',
        email_name: 'SO_COSU9508290536_40HQ_1643箱.pdf',
        module: 'truck_bulk',
        created_at: '2026-11-24T08:00:00Z',
        header: { contractNo: 'EWB26101', bookingNo: 'COSU9508290536', brandNote: 'CARGO SERVICES', destination_country: '英国' },
      },
    ])
    getGeneratedDocMock.mockResolvedValue({
      id: 'doc-cosco',
      task_id: 'task-cosco',
      filename: '车的排出货表_盐田散货_COSU9508290536.xlsx',
      email_name: 'SO_COSU9508290536_40HQ_1643箱.pdf',
      module: 'truck_bulk',
      header: {
        contractNo: 'EWB26101', bookingNo: 'COSU9508290536', brandNote: 'CARGO SERVICES',
        country: '英国', poNo: 'CD5709769925', transport: '建联派', originPort: '盐田',
        tableName: manualTitle, tableNameEdited: true, vehicle: 'W218', tradeTerm: 'EXW', remark: '原出货备注',
      },
      lines: [],
    })
    searchScheduleProductsMock.mockResolvedValue([
      {
        product_code: 'KW-9508290536',
        product_name: '家居厨房用品',
        quantity: 1200,
        cartons: 46.154,
        coefficient: 26,
        gross_weight: 3046.16,
        net_weight: 2965.39,
        cbm: 4.125,
        contract_no: 'EWB26101',
        customer_po: 'CD5709769925',
        country: '英国',
        so_number: 'COSU9508290536',
      },
    ])
    draftBulkTruckSheetMock.mockResolvedValue({
      taskId: 'task-cosco',
      header: {
        toNames: ['苏迪', '罗梓良'],
        fromName: '农建壮',
        sheetDate: '2026-07-17',
        vehicle: 'W218',
        transport: '建联派',
        truckType: '3吨',
        tradeTerm: 'EXW',
        tableName: '建联派运输，出盐田',
        cutoff: '2026-07-17',
        originPort: '盐田',
        cargoType: '散货',
        warehouseNo: '',
        truckCount: '1',
        brandName: 'CARGO SERVICES',
        brandNote: 'CARGO SERVICES',
        tradingHouse: 'CARGO SERVICES',
        shipper: '华兴玩具制品（河源）有限公司',
        plate: '',
        consignee: '',
        country: '英国',
        arrivalCutoff: '2026-07-18T12:00',
        consolidator: '',
        scheduleText: '',
      },
      lines: [
        {
          id: 'blank-1', tradingHouse: 'ZURU', contract: '', filingCode: '', declareCode: '', name: '',
          coefficient: null, quantity: null, cartons: null, boards: '', grossWeight: null, netWeight: null,
          cbm: null, country: '', grossPerCarton: null, netPerCarton: null, cbmPerCarton: null, brand: '',
          so: 'COSU9508290536', po: '', shippingNote: '', remark: '',
        },
      ],
      totals: { quantity: 0, cartons: 0, grossWeight: 0, netWeight: 0, cbm: 0 },
    })

    const wrapper = mount(ShippingTruckSchedulePanel, {
      attachTo: document.body,
      props: { factoryId: 'huaxing' },
      global: {
        stubs: {
          ShippingTruckExportHistory: true,
        },
      },
    })

    await flushPromises()

    const mail = wrapper.getComponent(ShippingGeneratedDocs)
    const headerInput = (panel: Pick<typeof wrapper, 'findAll'>, label: string) =>
      panel.findAll('label').find((item) => item.text().trim().startsWith(label))!.get<HTMLInputElement>('input')
    const mailLabels = mail.findAll('label').map(label => label.text().trim())
    for (const removed of ['表格名称', '车头注明（车次）', '成交方式']) {
      expect(mailLabels.some(label => label.startsWith(removed))).toBe(false)
    }
    expect(mail.findAll('button').some(button => button.text().trim() === '下载')).toBe(false)
    expect(mail.text()).not.toContain('打开详情信息')
    expect(mail.text()).not.toContain('导出邮件')
    expect(mail.findAll('button').filter(button => button.text() === '删除')).toHaveLength(1)
    await headerInput(mail, '运输公司').setValue('我的公司')
    await headerInput(mail, '出港口').setValue('东莞冠宏仓')
    await headerInput(mail, '到货截止日期').setValue('2026-07-18T12:00')
    await headerInput(mail, '截单日期').setValue('2026-07-16T18:00')

    const importBtn = wrapper.findAll('button').find((btn) => btn.text().includes('导入盐田散货W柜'))
    expect(importBtn).toBeTruthy()
    await importBtn!.trigger('click')
    await flushPromises()

    const truck = wrapper.getComponent(ShippingBulkTruckSheetPanel)
    expect(truck.findAll('label').some(label => label.text().trim() === '备注')).toBe(false)
    expect(headerInput(truck, '运输公司').element.value).toBe('我的公司')
    expect(headerInput(truck, '表格名称').element.value).toBe(manualTitle)
    const headerCountry = truck.get<HTMLInputElement>('input[aria-label="出口国家"]')
    const rowCountry = truck.get<HTMLInputElement>('input[aria-label="第1行出口国家"]')
    expect(headerCountry.element.value).toBe('英国')
    expect(rowCountry.element.value).toBe('英国')
    await mail.get('input[aria-label="出口国家"]').setValue('日本')
    await importBtn!.trigger('click')
    await flushPromises()
    expect(headerCountry.element.value).toBe('日本')
    expect(rowCountry.element.value).toBe('日本')
    await headerInput(truck, '入仓号').setValue('8')
    await truck.findAll('label').find((item) => item.text().trim().startsWith('车型（吨数）'))!.get('select').setValue('5T')
    expect(headerInput(truck, '表格名称').element.value).toBe(manualTitle)

    const soLabel = wrapper.findAll('label').find((el) => el.text().trim().startsWith('订舱号/SO'))
    expect((soLabel!.get('input').element as HTMLInputElement).value).toBe('COSU9508290536')

    const rowInputs = wrapper.findAll('tbody tr:first-child input').map((input) => (input.element as HTMLInputElement).value)
    expect(rowInputs).toContain('EWB26101')
    expect(rowInputs).toContain('KW-9508290536')
    expect(rowInputs).toContain('家居厨房用品')
    expect(rowInputs).toContain('1200')
    expect(rowInputs).toContain('日本')
    expect(rowInputs).toContain('CARGO SERVICES')

    const headers = wrapper.findAll('thead th').map((th) => th.text())
    expect(headers.slice(-4)).toEqual(['备注', '板数', '插入空行', ''])
    const row = wrapper.get('tbody tr')
    const spacer = row.get('button[aria-label="第 1 行下方的空白行"]')
    await spacer.trigger('click')
    expect(row.element.nextElementSibling?.getAttribute('aria-label')).toBe('空白分隔行')
    await spacer.trigger('click')
    const input = (label: string) => row.findAll('td')[headers.indexOf(label)]!.get<HTMLInputElement>('input')
    const wholeMeasures = () => ['箱数', '毛重', '净重'].map((label) => input(label).element.value)
    expect(wholeMeasures()).toEqual(['46', '3036', '2956'])
    await input('每箱毛重').setValue('66.25')
    expect(input('数量').element.value).toBe('1200')
    expect(wholeMeasures()).toEqual(['46', '3048', '2956'])
    const cartons = row.get<HTMLInputElement>('input[aria-label="第1行箱数"]')
    expect(cartons.element.readOnly).toBe(false)
    await cartons.setValue('')
    expect(wholeMeasures()).toEqual(['', '', ''])
    const cbm = row.get<HTMLInputElement>('input[aria-label="第1行CBM"]')
    expect(cbm.element.placeholder).toBe('')
    await cartons.setValue('47.5')
    expect(wholeMeasures()).toEqual(['48', '3180', '3084'])
    const totalCells = wrapper.get('tbody tr:last-child').findAll<HTMLTableCellElement>('td')
    expect(totalCells.reduce((count, cell) => count + cell.element.colSpan, 0)).toBe(headers.length)
    expect(totalCells.slice(1, 6).map((cell) => cell.text())).toEqual(['1248', '48', '3180', '3084', '4.30'])
    await cbm.setValue('5.123')
    expect(totalCells[5]!.text()).toBe('5.12')
    await input('板数').setValue('2')

    const brandField = truck.getComponent(ShippingBrandField)
    expect(brandField.get('input').element.value).toBe('CARGO SERVICES')
    const brandTrigger = brandField.get('button[aria-label="选择品牌"]')
    const pickBrand = async (name: string) => {
      await brandTrigger.trigger('keydown', { key: 'Enter' })
      await flushPromises()
      expect(brandTrigger.attributes('aria-expanded')).toBe('true')
      const menu = new DOMWrapper(document.getElementById(brandTrigger.attributes('aria-controls'))!)
      await menu.findAll('[role="menuitem"]').find(option => option.text() === name)!.trigger('click')
      await flushPromises()
    }
    await pickBrand('已保存客户')
    expect(input('品牌').element.value).toBe('已保存客户')
    await brandField.get('input').setValue('TMAX')
    expect(input('品牌').element.value).toBe('TMAX')
    await input('品牌').setValue('TMAX')
    await brandField.get('input').setValue('EDU')
    expect(brandField.get('input').element.value).toBe('EDU')
    expect(input('品牌').element.value).toBe('TMAX')
    await input('品牌').setValue('行内品牌')

    const tradingHouseTrigger = truck.get('button[aria-label="选择洋行"]')
    const tradingHouseLabel = truck.findAll('label').find(label => label.text().trim() === '洋行')!
    const tradingHouse = truck.get<HTMLInputElement>(`input[id="${tradingHouseLabel.attributes('for')}"]`)
    const lineTradingHouse = truck.get<HTMLInputElement>('input[aria-label="第1行洋行"]')
    await tradingHouseTrigger.trigger('keydown', { key: 'Enter' })
    await flushPromises()
    const tradingHouseMenu = new DOMWrapper(document.getElementById(tradingHouseTrigger.attributes('aria-controls'))!)
    await tradingHouseMenu.findAll('[role="menuitem"]').find(option => option.text() === '360')!.trigger('click')
    expect(tradingHouse.element.value).toBe('360')
    expect(lineTradingHouse.element.value).toBe('360')
    tradingHouse.element.focus()
    tradingHouse.element.value = '  自定义洋行  '
    await tradingHouse.trigger('input')
    expect(document.activeElement).toBe(tradingHouse.element)
    expect(lineTradingHouse.element.value).toBe('自定义洋行')
    await tradingHouse.trigger('change')
    expect(tradingHouse.element.value).toBe('自定义洋行')
    expect(brandField.get('input').element.value).toBe('EDU')

    async function pickCountry(label: string) {
      const trigger = truck.get(`button[aria-label="${label}"]`)
      trigger.element.focus()
      await trigger.trigger('keydown', { key: 'ArrowDown' })
      await flushPromises()
      const option = await vi.waitFor(() => {
        const menu = document.getElementById(trigger.attributes('aria-controls'))
        const china = Array.from(menu?.querySelectorAll('[role="menuitem"]') ?? [])
          .find(item => item.textContent?.trim() === '中国')
        expect(china).toBeDefined()
        return china!
      })
      await new DOMWrapper(option).trigger('click')
    }
    await pickCountry('选择出口国家')
    expect(headerCountry.element.value).toBe('中国')
    expect(input('出口国家').element.value).toBe('中国')
    await headerCountry.setValue('英国')
    expect(input('出口国家').element.value).toBe('英国')
    await pickCountry('第1行选择出口国家')
    expect(headerCountry.element.value).toBe('英国')
    expect(input('出口国家').element.value).toBe('中国')

    expect(truck.findAll('label').some(label => label.text().trim().startsWith('货类'))).toBe(false)
    await headerInput(truck, '文件名').setValue('客户专用车货单')
    const save = vi.spyOn(shippingDownloads, 'downloadBlob').mockResolvedValueOnce(`已保存到 ${truckFilename}`)
    try {
      await wrapper.findAll('button').find(button => button.text() === '导出发货表')!.trigger('click')
      await flushPromises()
      expect(exportBulkTruckSheetMock).toHaveBeenCalledWith('huaxing', expect.objectContaining({
        header: expect.objectContaining({
          tableName: manualTitle, tableNameEdited: true, transport: '我的公司', originPort: '东莞冠宏仓',
          cargoType: '散货', filenameOverride: '客户专用车货单', country: '英国',
          warehouseNo: '8', truckType: '5T', cutoff: '2026-07-16T18:00', arrivalCutoff: '2026-07-18T12:00',
          brandName: 'EDU', brandNote: 'EDU', tradingHouse: '自定义洋行', vehicle: 'W218', tradeTerm: 'EXW', remark: '原出货备注',
        }),
        lines: [expect.objectContaining({ quantity: 1248, cartons: 48, grossWeight: 3180, netWeight: 3084, cbm: expect.closeTo(48 * (4.125 / 46), 10), cbmOverride: 5.123, boards: '2', brand: '行内品牌', tradingHouse: '自定义洋行', country: '中国' })],
      }))
      expect(save).toHaveBeenCalledWith(truckBlob, truckFilename, 'truck')
    } finally {
      save.mockRestore()
      wrapper.unmount()
    }
  })

  it('renames only the selected truck record and downloads it under the latest name', async () => {
    vi.stubGlobal('localStorage', { getItem: vi.fn().mockReturnValue(null), setItem: vi.fn() })
    const record = { id: 'truck-to-rename', module: 'truck_export', filename: '2026年盐田散货W218车.xls', created_at: '2026-12-07T08:00:00' }
    const filename = '客户专用车货单.xls'
    const blob = new Blob(['truck workbook'])
    listGeneratedDocsMock.mockResolvedValueOnce([record, { ...record, id: 'other-truck' }])
    getGeneratedDocMock.mockResolvedValueOnce({ ...record, header: { cargoType: '散货' }, lines: [] })
    updateGeneratedDocHeaderMock.mockResolvedValueOnce({ updated: true, filename })
    downloadGeneratedDocAttachmentMock.mockResolvedValueOnce({ blob, filename })
    const path = `下载/船务表格/车的出货单/2026年/12月/${filename}`
    const saveFile = vi.spyOn(shippingDownloads, 'saveShippingDownload').mockResolvedValueOnce({ message: '已保存', path })
    const wrapper = mount(ShippingTruckExportHistory, { props: { factoryId: 'huaxing' }, attachTo: document.body })
    try {
      await flushPromises()
      await wrapper.findAll('button').find(button => button.text() === '改名')!.trigger('click')
      await flushPromises()
      const dialog = new DOMWrapper(document.body).get('[role="dialog"]')
      expect(dialog.get<HTMLSelectElement>('select').element.value).toBe('散货')
      await dialog.get('select').setValue('柜货')
      await dialog.get('input[type="text"]').setValue('客户专用车货单')
      await dialog.get('form').trigger('submit')
      await flushPromises()
      expect(updateGeneratedDocHeaderMock).toHaveBeenCalledWith('huaxing', record.id, { cargoType: '柜货', filenameOverride: '客户专用车货单' })
      expect(wrapper.find('input[aria-label="选择 客户专用车货单.xls"]').exists()).toBe(true)
      expect(wrapper.findAll('input[aria-label="选择 2026年盐田散货W218车.xls"]')).toHaveLength(1)

      await wrapper.findAll('button').find(button => button.text().trim() === '下载')!.trigger('click')
      await flushPromises()
      expect(downloadGeneratedDocAttachmentMock).toHaveBeenCalledWith('huaxing', record.id)
      expect(saveFile).toHaveBeenCalledWith(blob, filename, 'truck', expect.any(Function))
      expect(wrapper.get('a[download]').attributes('href')).toContain(`/shipping/generated-docs/${record.id}/download?factory_id=huaxing`)
      const receipt = wrapper.get('[aria-label="下载回执"]')
      expect(receipt.get('code').text()).toBe(path)
      expect(receipt.get('button').text()).toBe('复制下载位置')
    } finally {
      saveFile.mockRestore()
      wrapper.unmount()
    }
  })

  it('previews the selected exported truck sheet when clicking 打开', async () => {
    vi.stubGlobal('localStorage', {
      getItem: vi.fn().mockReturnValue(null),
      setItem: vi.fn(),
    })
    listGeneratedDocsMock.mockResolvedValue([
      {
        id: 'gen-truck-1',
        task_id: 'task-1',
        filename: 'KW-9508290536.xls',
        module: 'truck_export',
        created_at: '2026-11-24T08:53:00Z',
        header: {},
      },
    ])
    previewGeneratedDocMock.mockResolvedValue({
      filename: 'KW-9508290536.xls',
      sheets: [
        {
          name: '散货送仓',
          rows: [
            ['合约', '备案货号', '数量'],
            ['EWB26101', 'KW-9508290536', '1200'],
          ],
        },
      ],
    })

    const wrapper = mount(ShippingTruckExportHistory, {
      props: { factoryId: 'huaxing' },
      global: { stubs: { teleport: true } },
    })

    await flushPromises()
    const openBtn = wrapper.findAll('button').find((btn) => btn.text().trim() === '打开')
    expect(openBtn).toBeTruthy()
    await openBtn!.trigger('click')
    await flushPromises()

    expect(previewGeneratedDocMock).toHaveBeenCalledWith('huaxing', 'gen-truck-1')
    const dialog = wrapper.get('[role="dialog"][aria-label="表格预览"]')
    expect(dialog.text()).toContain('EWB26101')
    await dialog.get('button[aria-label="关闭表格预览"]').trigger('click')
    expect(wrapper.find('[role="dialog"][aria-label="表格预览"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it('operates on the selected cabinet export with visible feedback for all four row actions', async () => {
    const setItem = vi.fn()
    vi.stubGlobal('localStorage', {
      getItem: vi.fn().mockReturnValue(null),
      setItem,
    })
    const record = {
      id: 'load-1',
      number: 'W3',
      sheetDate: '2026-11-23',
      filename: 'ROSS-279188253.xls',
      filingCodes: ['ROSS-279188253'],
      soNo: '279188253',
      contractNo: '298379137',
      createdAt: '2026-11-23T17:13:00Z',
      totals: {},
    }
    listLoadingSheetsMock.mockResolvedValue([record, { ...record, id: 'load-2', number: 'W2' }])
    getLoadingSheetMock.mockResolvedValue({
      ...record, header: { contractNo: record.contractNo, soNo: record.soNo }, lines: [{
        id: 'original-row', filingCode: 'DUAL-RATE', cartons: 3, grossWeight: 24, netWeight: 0,
        grossPerCarton: 8, netPerCarton: 0, brand: '原品牌', contract: record.contractNo,
      }],
    })
    let resolveDownload!: (attachment: { blob: Blob; filename: string }) => void
    downloadLoadingSheetMock.mockImplementationOnce(() => new Promise<{ blob: Blob; filename: string }>(resolve => { resolveDownload = resolve }))
    previewLoadingSheetMock.mockResolvedValue({
      filename: record.filename, sheets: [{ name: 'SO', rows: [['柜号', record.number]] }],
    })
    vi.stubGlobal('URL', {
      createObjectURL: vi.fn().mockReturnValue('blob:mock'),
      revokeObjectURL: vi.fn(),
    })

    const wrapper = mount(ShippingLoadingSheetPanel, {
      attachTo: document.body,
      props: { factoryId: 'huaxing' },
    })

    await flushPromises()

    const row = wrapper.findAll('tr').find(candidate => candidate.text().includes('W3'))!
    const action = (label: string) => row.findAll('button').find(button => button.text().trim() === label)!
    expect(row.findAll('td:last-child button').map(button => button.text().trim())).toEqual(['导入', '下载', '查看', '打开', '改名', '异常'])

    // Read marks may fail in a browser that restricts storage writes.
    setItem.mockImplementation(() => { throw new DOMException('Storage unavailable', 'SecurityError') })
    await action('下载').trigger('click')
    expect(row.element.nextElementSibling?.textContent).toContain('正在下载')
    const browserDownload = row.element.nextElementSibling?.querySelector('a[download]')
    expect(browserDownload?.getAttribute('href')).toContain(`/shipping/loading-sheets/${record.id}/download?factory_id=huaxing`)
    expect(browserDownload?.getAttribute('target')).toBe('_blank')
    await action('查看').trigger('click')
    expect(getLoadingSheetMock).not.toHaveBeenCalled()
    resolveDownload({ blob: new Blob(['xls-bytes'], { type: 'application/vnd.ms-excel' }), filename: 'DK盐田W3柜.xls' })
    await flushPromises()
    expect(downloadLoadingSheetMock).toHaveBeenLastCalledWith('huaxing', record.id)
    expect(row.element.nextElementSibling?.textContent).toContain('已开始下载 DK盐田W3柜.xls')
    expect(row.element.nextElementSibling?.textContent).toContain('在文件夹中显示')

    const path = '下载/船务表格/SO排出货单/2026年/12月/DK盐田W3柜 (2).xls'
    const saveAgain = vi.spyOn(shippingDownloads, 'saveShippingDownload').mockResolvedValueOnce({ message: '已保存', path })
    try {
      downloadLoadingSheetMock.mockResolvedValueOnce({ blob: new Blob(['xls-bytes']), filename: 'DK盐田W3柜.xls' })
      await action('下载').trigger('click')
      await flushPromises()
      const receipt = new DOMWrapper(row.element.nextElementSibling!).get('[aria-label="下载回执"]')
      expect(receipt.get('code').text()).toBe(path)
      expect(receipt.get('button').text()).toBe('复制下载位置')
    } finally {
      saveAgain.mockRestore()
    }

    await action('导入').trigger('click')
    await flushPromises()
    expect(wrapper.find('[aria-label="下载回执"]').exists()).toBe(false)
    expect(getLoadingSheetMock).toHaveBeenLastCalledWith('huaxing', record.id)
    expect(wrapper.text()).toContain(`已导入 ${record.filename}（W3）。修改后导出会覆盖这份柜货单。`)
    expect(wrapper.get<HTMLInputElement>('input[title="当前导入的柜货单编号"]').element.value).toBe('W3')
    expect(wrapper.get<HTMLInputElement>('input[title^="KG/箱毛重"]').element.value).toBe('24')
    expect(wrapper.get<HTMLInputElement>('input[title^="KG/箱净重"]').element.value).toBe('0')
    expect(wrapper.get<HTMLInputElement>('[aria-label="第1行品牌"]').element.value).toBe('原品牌')
    expect(document.activeElement).toBe(wrapper.get('h2').element)

    await action('查看').trigger('click')
    await flushPromises()
    const body = new DOMWrapper(document.body)
    const details = body.get('[role="dialog"]')
    expect(details.text()).toContain('柜货单详情')
    expect(details.text()).toContain(record.number)
    expect(getLoadingSheetMock).toHaveBeenLastCalledWith('huaxing', record.id)
    await details.get('button[aria-label="关闭"]').trigger('click')
    await vi.waitFor(() => expect(document.activeElement).toBe(action('查看').element))

    action('打开').element.focus()
    await action('打开').trigger('click')
    await flushPromises()
    expect(previewLoadingSheetMock).toHaveBeenLastCalledWith('huaxing', record.id)
    const preview = body.get('[role="dialog"][aria-label="表格预览"]')
    expect(preview.get('table').text()).toContain(record.number)
    await preview.get('button[aria-label="关闭表格预览"]').trigger('click')
    await vi.waitFor(() => expect(document.activeElement).toBe(action('打开').element))
    wrapper.unmount()
  })

  it('keeps truck history import and gives the newest selected record priority', async () => {
    vi.stubGlobal('localStorage', { getItem: vi.fn().mockReturnValue(null), setItem: vi.fn() })
    listGeneratedDocsMock.mockResolvedValue([])
    const header = { tableName: '原车次', country: '中国', brandName: '表头品牌' }
    const line = { id: 'original', filingCode: 'DUAL-RATE', cartons: 3, grossWeight: 24, netWeight: 0,
      grossPerCarton: 8, netPerCarton: 0, brand: '原品牌' }
    const history = { task_id: '', header, filename: '原车货单.xls', lines: [line, { ...line, id: 'second', brand: '' }] }
    let finishHistory!: (value: typeof history) => void
    getGeneratedDocMock.mockResolvedValueOnce(history).mockReturnValueOnce(new Promise(resolve => { finishHistory = resolve }))
      .mockResolvedValueOnce({ ...history, filename: '最新车货单.xls', header: { ...header, brandName: '最新表头品牌' }, lines: [
        { ...line, brand: '最新品牌', grossPerCarton: 2, grossWeight: 6 }, { ...line, id: 'second', brand: '' },
      ] })
    const wrapper = mount(ShippingBulkTruckSheetPanel, { props: { factoryId: 'huaxing', showSchedulePicker: false } })
    try {
      expect(wrapper.text()).not.toContain('导入已导出文件')
      const list = wrapper.getComponent(ShippingTruckExportHistory)
      list.vm.$emit('import-doc', 'history-1')
      await flushPromises()
      expect(wrapper.get<HTMLInputElement>('[aria-label="第1行品牌"]').element.value).toBe('原品牌')
      expect(wrapper.get<HTMLInputElement>('[aria-label="第2行品牌"]').element.value).toBe('')
      expect(wrapper.findAll<HTMLInputElement>('td input[readonly][type="number"]').slice(0, 2).map(input => input.element.value)).toEqual(['24', '0'])

      list.vm.$emit('import-doc', 'history-2')
      list.vm.$emit('import-doc', 'history-3')
      await flushPromises()
      finishHistory(history)
      await flushPromises()
      expect(getGeneratedDocMock).toHaveBeenLastCalledWith('huaxing', 'history-3')
      expect(wrapper.get<HTMLInputElement>('[aria-label="第1行品牌"]').element.value).toBe('最新品牌')
      expect(wrapper.get<HTMLInputElement>('[aria-label="第2行品牌"]').element.value).toBe('')
      expect(wrapper.findAll<HTMLInputElement>('td input[readonly][type="number"]').slice(0, 2).map(input => input.element.value)).toEqual(['6', '0'])
    } finally {
      wrapper.unmount()
    }
  })

  it('imports the selected W truck export and ignores an older response', async () => {
    vi.stubGlobal('localStorage', { getItem: vi.fn().mockReturnValue(null), setItem: vi.fn() })
    const source = { filename: 'W柜.xlsx', createdAt: '2026-12-03T12:00:00', vehicle: 'W217',
      contractNos: ['0004'], filingCodes: ['A01'], soNos: ['0007'] }
    listLoadingSheetsMock.mockReset().mockResolvedValue([]).mockResolvedValueOnce([{ id: 'dk-one', filename: 'DK.xls', filingCodes: ['A01'] }])
    listGeneratedDocsMock.mockResolvedValue([])
    listTruckSources.mockResolvedValueOnce([
      { ...source, id: 'first', kind: 'w217' }, { ...source, id: 'second', kind: 'bulk', filename: '散货.xls' },
    ])
    const current = { taskId: 'second', header: { invoice: '0004' }, lines: [], totals: {} }
    let finishFirst!: (value: Array<string | null>) => void
    lookupSupplementPurchaseOrdersMock.mockReturnValueOnce(new Promise(resolve => { finishFirst = resolve }))
    importTruckSource.mockResolvedValueOnce({
      taskId: 'first', header: { invoice: 'stale' }, totals: {},
      lines: [{ id: 'first-line', salesConf: '0004', itemNo: 'A01', po: '' }], purchaseOrderPairs: [['0004', 'A01']],
    })
      .mockResolvedValueOnce(current).mockRejectedValueOnce(new Error('已删除'))
    const wrapper = mount(ShippingSupplementPanel, {
      props: { factoryId: 'huaxing' },
      global: { stubs: {
        DropdownMenu: { template: '<div><slot /></div>' },
        DropdownMenuTrigger: { template: '<button type="button"><slot /></button>' },
        DropdownMenuContent: { template: '<div role="menu"><slot /></div>' },
        DropdownMenuGroup: { template: '<div role="group"><slot /></div>' },
        DropdownMenuLabel: true,
        DropdownMenuItem: { emits: ['select'], template: '<button role="menuitem" @click="$emit(\'select\')"><slot /></button>' },
      } },
    })
    try {
      await flushPromises()
      await wrapper.get('input[type="search"]').setValue('A01')
      const dk = wrapper.get('[role="menu"][aria-label="DK柜货单"]')
      expect(dk.findAll('[role="menuitem"]').map(item => item.text())).toEqual(['DK.xls'])
      const truck = wrapper.get('[role="menu"][aria-label="W柜单"]')
      expect(truck.findAll('[role="group"]').map(group => group.attributes('aria-label'))).toEqual(['SO 出货单 · W217 车', '车的出货单 · 盐田散货 W 柜'])
      expect(truck.text()).not.toContain('DK.xls')
      await truck.findAll('[role="menuitem"]')[0]!.trigger('click')
      await flushPromises()
      expect(lookupSupplementPurchaseOrdersMock).toHaveBeenLastCalledWith('huaxing', [['0004', 'a01']])
      await truck.findAll('[role="menuitem"]')[1]!.trigger('click')
      await flushPromises()
      expect(importTruckSource).toHaveBeenLastCalledWith('huaxing', 'second')
      finishFirst(['00099'])
      await flushPromises()
      expect(wrapper.findAll('input').map(input => input.element.value)).toContain('0004')
      expect(wrapper.findAll('input').map(input => input.element.value)).not.toContain('stale')
      expect(localStorage.setItem).toHaveBeenCalledWith('shipping-supplement-last-source:huaxing', 'truck:second')
      await truck.findAll('[role="menuitem"]')[0]!.trigger('click')
      await flushPromises()
      expect(wrapper.get('button[aria-label="W柜单"]').text()).toContain('散货.xls')
      expect(wrapper.text()).toContain('导入出货单失败')
    } finally {
      wrapper.unmount()
      importTruckSource.mockReset()
      lookupSupplementPurchaseOrdersMock.mockReset()
    }
  })

  it.each(['dk', 'truck', 'dk-conflict'])('keeps the %s source PO and fills only missing POs by the exact pair', async (scenario) => {
    const kind = scenario === 'truck' ? 'truck' : 'dk'
    const headerConflict = scenario === 'dk-conflict'
    vi.mocked(localStorage.getItem).mockImplementation(key => key === 'shipping-supplement-last-source:huaxing' ? `${kind}:saved` : null)
    listGeneratedDocsMock.mockResolvedValue([])
    listLoadingSheetsMock.mockReset().mockResolvedValue([]).mockResolvedValueOnce(kind === 'dk' ? [{ id: 'saved', filename: 'DK.xls' }] : [])
    listTruckSources.mockReset().mockResolvedValue([]).mockResolvedValueOnce(kind === 'truck' ? [{
      id: 'saved', kind: 'w217', filename: 'W.xls', contractNos: ['001'], filingCodes: ['A01'], soNos: [],
    }] : [])
    const rows = [
      { contract: '001', filingCode: 'A01', cartonMark: '00005' },
      { contract: '001', filingCode: 'A02', cartonMark: '' },
      { contract: '001', filingCode: 'A03', cartonMark: ' ' },
      { contract: '002', filingCode: 'a03', cartonMark: '' },
      { contract: '001', filingCode: ' A03 ', cartonMark: '' },
      { contract: '001', filingCode: '', declareCode: 'A02', cartonMark: '' },
      { contract: '', filingCode: 'A02', cartonMark: '' },
      { contract: '003', filingCode: 'A04', cartonMark: '00008' },
      { contract: '003', filingCode: 'A04', cartonMark: '00009' },
      { contract: '003', filingCode: 'A04', cartonMark: '' },
    ]
    if (headerConflict) rows.push({ contract: '001', filingCode: 'A02', cartonMark: '00010' })
    getLoadingSheetMock.mockReset().mockResolvedValueOnce({
      task_id: 'task', header: { contractNo: '001', filingCode: 'a02', poNo: '00006' }, lines: rows,
    })
    draftSupplementSheetMock.mockResolvedValueOnce({ taskId: 'task', header: {}, lines: [], totals: {} })
    importTruckSource.mockResolvedValueOnce({
      taskId: 'task', header: {}, totals: {}, lines: rows.map((line, index) => ({
        id: String(index), salesConf: line.contract, itemNo: line.filingCode || line.declareCode, po: index === 1 ? '00006' : line.cartonMark,
      })), purchaseOrderPairs: rows.map(line => [line.contract, line.filingCode]),
    })
    lookupSupplementPurchaseOrdersMock.mockResolvedValueOnce(headerConflict ? ['00006', '00007', null] : ['00007', null])
    const wrapper = mount(ShippingSupplementPanel, { props: { factoryId: 'huaxing' } })
    try {
      await flushPromises()
      const requested = [['001', 'a03'], ['002', 'a03']]
      if (headerConflict) requested.unshift(['001', 'a02'])
      expect(lookupSupplementPurchaseOrdersMock).toHaveBeenLastCalledWith('huaxing', requested)
      await vi.waitFor(() => {
        const poInputs = wrapper.findAll('input').filter(field => field.attributes('aria-label')?.endsWith('PO（箱唛）'))
        const expected = ['00005', headerConflict ? '' : '00006', '00007', '', '00007', '', '', '00008', '00009', '']
        if (headerConflict) expected.push('00010')
        expect(poInputs.map(field => field.element.value)).toEqual(expected)
      })
    } finally {
      wrapper.unmount()
      getLoadingSheetMock.mockReset()
      draftSupplementSheetMock.mockReset()
      importTruckSource.mockReset()
      lookupSupplementPurchaseOrdersMock.mockReset()
    }
  })

  it('edits one carrier tare per supplement container and exports the same value after deleting its first row', async () => {
    const doc = { id: 'supp-tare', task_id: 'shipment-1', module: 'supplement', filename: 'A01_A02.xlsx', created_at: '' }
    listGeneratedDocsMock.mockResolvedValue([doc])
    getGeneratedDocMock.mockResolvedValueOnce({
      ...doc,
      header: { invoice: '00004' },
      lines: [
        { id: 'a1', containerNo: 'CAT1', sealNo: '001', size: '40HQ', booking: '00042', itemNo: 'A01', ctns: 10, gwPerCarton: 260.48, gw: 2604.8, tare: 0, vgm: 2604.8 },
        { id: 'a2', containerNo: 'cat 1', sealNo: '001', size: '40HQ', booking: '00042', itemNo: 'A02', gw: 3738.94, tare: 0, vgm: 3738.94 },
        { id: 'b1', containerNo: 'CAT2', sealNo: '001', size: '40HQ', booking: '00042', itemNo: 'B01', gw: 100, tare: 3400 },
        { id: 'unknown', containerNo: '', itemNo: 'U01', gw: 50, tare: 3000 },
      ],
    })
    const workbook = new Blob(['supplement'])
    exportSupplementSheetMock.mockResolvedValueOnce({ blob: workbook, filename: '补料单-正式名称.xlsx' })
    let failSave!: (error: Error) => void
    const save = vi.spyOn(shippingDownloads, 'downloadBlob').mockImplementationOnce(() => new Promise((_, reject) => { failSave = reject }))
    const wrapper = mount(ShippingSupplementPanel, { props: { factoryId: 'huaxing' } })
    try {
      await flushPromises()
      await wrapper.findAll('button').find(button => button.text() === '导入')!.trigger('click')
      await flushPromises()
      const field = (row: number, name: string) => wrapper.get<HTMLInputElement>(`input[aria-label="第${row}行${name}"]`)
      for (const name of ['柜号', '封条号', '柜型', '订舱号']) {
        expect(field(1, name).element.closest('td')?.rowSpan).toBe(2)
        expect(wrapper.find(`input[aria-label="第2行${name}"]`).exists()).toBe(false)
        expect(field(3, name).element.closest('td')?.rowSpan).toBe(1)
      }
      await field(1, '封条号').setValue('009')
      await field(1, '柜型').setValue('45HQ')
      await field(1, '订舱号').setValue('00043')
      const spacer = wrapper.get('button[aria-label="第 1 行下方的空白行"]')
      await spacer.trigger('click')
      expect(field(2, '封条号').element.value).toBe('009')
      expect(field(2, '柜型').element.value).toBe('45HQ')
      expect(field(2, '订舱号').element.value).toBe('00043')
      await field(2, '订舱号').setValue('00044')
      await spacer.trigger('click')
      expect(field(1, '柜号').element.closest('td')?.rowSpan).toBe(2)
      expect(field(2, '订舱号').element.value).toBe('00044')
      expect(field(3, '订舱号').element.value).toBe('00042')
      await field(1, '柜号').setValue('CAT-01')
      await spacer.trigger('click')
      expect(field(2, '柜号').element.value).toBe('CAT-01')
      await spacer.trigger('click')
      await field(1, '柜号').setValue('CAT1')
      const tare = wrapper.get<HTMLInputElement>('input[aria-label="柜重 CAT1"]')
      const vgm = () => wrapper.get('output[aria-label="VGM CAT1"]')
      expect(tare.element.value).toBe('')
      expect(wrapper.text()).toContain('请先填写柜号')
      expect(wrapper.find('input[aria-label="柜重"]').exists()).toBe(false)
      expect(vgm().text()).toBe('')
      expect(tare.element.closest('td')?.rowSpan).toBe(2)
      expect(vgm().element.closest('td')?.rowSpan).toBe(2)
      await tare.setValue('3700')
      expect(vgm().text()).toBe('10,043.74')
      expect(wrapper.get('output[aria-label="VGM CAT2"]').text()).toBe('3,500.00')
      const cartons = wrapper.get('input[aria-label="第1行箱数"]')
      await cartons.setValue('')
      expect(vgm().text()).toBe('')
      await cartons.setValue('10')
      expect(vgm().text()).toBe('10,043.74')
      const firstWeight = wrapper.get('input[aria-label="第1行毛重"]')
      const weight = wrapper.get('input[aria-label="第2行毛重"]')
      await firstWeight.setValue('0')
      await weight.setValue('396.025')
      expect(vgm().text()).toBe('4,096.03')
      await tare.setValue('2347')
      await firstWeight.setValue('13.78')
      await weight.setValue('433.875')
      expect(vgm().text()).toBe('2,794.66')
      await tare.setValue('3700')
      await firstWeight.setValue('2604.8')
      await weight.setValue('')
      expect(vgm().text()).toBe('')
      await weight.setValue('3738.94')
      await wrapper.findAll('button[aria-label="删除明细"]')[0]!.trigger('click')
      expect(wrapper.get<HTMLInputElement>('input[aria-label="柜重 CAT1"]').element.value).toBe('3700')
      expect(vgm().text()).toBe('7,438.94')
      let finishOldRefresh!: (records: typeof doc[]) => void
      listGeneratedDocsMock.mockImplementationOnce(() => new Promise(resolve => { finishOldRefresh = resolve }))
      await wrapper.findAll('button').find(button => button.text() === '刷新')!.trigger('click')
      listGeneratedDocsMock.mockResolvedValueOnce([{ ...doc, filename: '补料单-正式名称.xlsx' }])
      await wrapper.findAll('button').find(button => button.text() === '导出补料单')!.trigger('click')
      await flushPromises()
      expect(exportSupplementSheetMock).toHaveBeenLastCalledWith('huaxing', expect.objectContaining({
        header: expect.objectContaining({ containerTares: { CAT1: 3700, CAT2: 3400, '': null } }),
        lines: expect.arrayContaining([expect.objectContaining({ id: 'a2', sealNo: '009', size: '45HQ', booking: '00044' })]),
      }))
      expect(save).toHaveBeenCalledWith(workbook, '补料单-正式名称.xlsx', 'supplement', expect.any(Function))
      finishOldRefresh([doc])
      await flushPromises()
      expect(wrapper.text()).toContain('补料单-正式名称.xlsx')
      expect(wrapper.findAll('button').find(button => button.text() === '打开')?.attributes('disabled')).toBeUndefined()
      failSave(new Error('本地文件夹不可写入'))
      await flushPromises()
      expect(wrapper.get('[role="status"]').text()).toContain('可从「已生成补料单」重新下载')
      await wrapper.get('input[aria-label="第3行柜号"]').setValue('CAT3')
      expect(wrapper.get<HTMLInputElement>('input[aria-label="柜重 CAT3"]').element.value).toBe('')
      expect(wrapper.get('output[aria-label="VGM CAT3"]').text()).toBe('')
    } finally {
      wrapper.unmount()
      save.mockRestore()
    }
  })

  it('downloads and previews 已生成补料单 even with blocked local storage', async () => {
    vi.stubGlobal('localStorage', {
      getItem: vi.fn().mockImplementation(() => { throw new DOMException('Storage unavailable', 'SecurityError') }),
      setItem: vi.fn(),
    })
    listGeneratedDocsMock.mockResolvedValue([
      {
        id: 'supp-1',
        task_id: 'task-supp-1',
        module: 'supplement',
        filename: 'TRICYCLE-6501802.xlsx',
        created_at: '2026-11-24T10:12:00Z',
        header: {},
      },
    ])
    previewGeneratedDocMock.mockResolvedValue({
      filename: 'TRICYCLE-6501802.xlsx',
      sheets: [
        {
          name: 'Shipment Advice',
          rows: [
            ['Item#', 'Pcs', 'Ctns', 'Sales Conf#'],
            ['TRICYCLE-6501802', '5', '1.667', 'HAMN00411A'],
          ],
        },
      ],
    })

    const workbook = new Blob(['xlsx'])
    downloadGeneratedDocAttachmentMock.mockRejectedValueOnce(new Error('网络繁忙'))
    downloadGeneratedDocAttachmentMock.mockResolvedValueOnce({ blob: workbook, filename: '补料单-实际附件.xlsx' })
    const save = vi.spyOn(shippingDownloads, 'downloadBlob').mockResolvedValueOnce('已保存到 补料')
    const wrapper = mount(ShippingSupplementPanel, {
      props: { factoryId: 'huaxing' },
      global: { stubs: { teleport: true } },
    })

    try {
      const button = (label: string) => wrapper.findAll('button').find(btn => btn.text().trim() === label)!
      await flushPromises()
      await button('下载').trigger('click')
      await flushPromises()
      const direct = wrapper.get('a[download]').attributes('href')
      expect(direct).toContain('/shipping/generated-docs/supp-1/download?factory_id=huaxing')
      expect(wrapper.get('[role="status"]').text()).toContain('网络繁忙')
      expect(wrapper.find('[aria-label="新文件"]').exists()).toBe(true)

      await button('打开').trigger('click')
      await flushPromises()
      expect(previewGeneratedDocMock).toHaveBeenCalledWith('huaxing', 'supp-1')
      const preview = wrapper.get('[role="dialog"][aria-label="表格预览"]')
      expect(preview.get('table').text()).toContain('HAMN00411A')
      expect(wrapper.find('[aria-label="新文件"]').exists()).toBe(false)
      expect(preview.get('a[download]').attributes('href')).toBe(direct)
      await button('下载原文件').trigger('click')
      await flushPromises()
      expect(downloadGeneratedDocAttachmentMock).toHaveBeenLastCalledWith('huaxing', 'supp-1')
      expect(save).toHaveBeenCalledWith(workbook, '补料单-实际附件.xlsx', 'supplement', expect.any(Function))
    } finally {
      wrapper.unmount()
      save.mockRestore()
    }
  })

  it('renders merged cells, fill color, borders, and bold font from styled cells payload', async () => {
    const wrapper = mount(ShippingWorkbookPreviewModal, {
      global: { stubs: { teleport: true } },
      props: {
        filename: 'TRICYCLE-6501802.xlsx',
        sheets: [
          {
            name: '1',
            rows: [['更正补料1']],
            totalRows: 125,
            totalColumns: 35,
            truncated: true,
            colWidths: [90, 120],
            rowHeights: [28],
            cells: [
              [
                {
                  v: '更正补料1',
                  rs: 2,
                  cs: 2,
                  bg: '#ffff00',
                  bold: true,
                  border: { b: '1px solid #000000' },
                },
                { v: '', skip: true },
              ],
            ],
          },
        ],
      },
    })

    const td = wrapper.find('tbody td')
    expect(td.exists()).toBe(true)
    expect(td.text()).toBe('更正补料1')
    expect(wrapper.get('[role="status"]').text()).toContain('125 行、35 列')
    expect(td.attributes('rowspan')).toBe('2')
    expect(td.attributes('colspan')).toBe('2')
    const styleAttr = td.attributes('style') || ''
    expect(styleAttr).toMatch(/background-color:\s*(rgb\(255,\s*255,\s*0\)|#ffff00)/i)
    expect(styleAttr).toMatch(/border-bottom:\s*1px solid (rgb\(0,\s*0,\s*0\)|#000000)/i)
    expect(styleAttr).toMatch(/font-weight:\s*700/i)
    wrapper.unmount()
  })
})
