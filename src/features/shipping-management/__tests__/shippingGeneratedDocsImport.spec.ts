import { DOMWrapper, flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import ShippingGeneratedDocs from '../ShippingGeneratedDocs.vue'
import ShippingSoSchedulePanel from '../ShippingSoSchedulePanel.vue'
import ShippingTruckSchedulePanel from '../ShippingTruckSchedulePanel.vue'
import ShippingBulkTruckSheetPanel from '../ShippingBulkTruckSheetPanel.vue'
import ShippingBrandField from '../ShippingBrandField.vue'
import ShippingTruckExportHistory from '../ShippingTruckExportHistory.vue'
import ShippingLoadingSheetPanel from '../ShippingLoadingSheetPanel.vue'
import ShippingSupplementPanel from '../ShippingSupplementPanel.vue'
import ShippingWorkbookPreviewModal from '../ShippingWorkbookPreviewModal.vue'

const listGeneratedDocsMock = vi.hoisted(() => vi.fn())
const getGeneratedDocMock = vi.hoisted(() => vi.fn())
const searchScheduleProductsMock = vi.hoisted(() => vi.fn())
const draftLoadingSheetMock = vi.hoisted(() => vi.fn())
const draftBulkTruckSheetMock = vi.hoisted(() => vi.fn())
const exportBulkTruckSheetMock = vi.hoisted(() => vi.fn())
const openGeneratedDocMock = vi.hoisted(() => vi.fn())
const openLoadingSheetMock = vi.hoisted(() => vi.fn())
const listLoadingSheetsMock = vi.hoisted(() => vi.fn().mockResolvedValue([]))
const downloadLoadingSheetMock = vi.hoisted(() => vi.fn())
const listTruckSources = vi.hoisted(() => vi.fn().mockResolvedValue([]))
const importTruckSource = vi.hoisted(() => vi.fn())

vi.mock('../shipmentWeightMappings', () => ({
  loadWeightCatalog: async () => ({
    incomplete: false,
    byCode: new Map([
      ['KW-9508290536', [{ grossPerCarton: 66, netPerCarton: 64.25, date: '', source: '手工' }]],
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
  getLoadingSheet: vi.fn(),
  listLoadingSheets: listLoadingSheetsMock,
  listSupplementTruckSources: listTruckSources,
  importSupplementTruckSource: importTruckSource,
  listShippingSheetBrands: vi.fn().mockResolvedValue(['已保存客户']),
  downloadLoadingSheet: downloadLoadingSheetMock,
  lookupScheduleLines: vi.fn().mockResolvedValue([]),
  openLoadingSheet: openLoadingSheetMock,
  openGeneratedDoc: openGeneratedDocMock,
  downloadGeneratedDoc: vi.fn(),
  draftSupplementSheet: vi.fn(),
  exportSupplementSheet: vi.fn(),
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
      header: { contractNo: '166636625', soNo: '48420550', brandName: '原品牌' },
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
      },
    ])

    const wrapper = mount(ShippingGeneratedDocs, {
      props: { factoryId: 'huaxing', module: 'so', w217Target: event === 'import-w217' },
    })

    await flushPromises()

    const label = event === 'import-w217' ? '导入 W217 明细' : '导入柜表'
    const importBtn = wrapper.findAll('button').find((btn) => btn.text().includes(label))
    expect(importBtn).toBeTruthy()
    if (event === 'import-w217') {
      const brandField = wrapper.findAll('label').find(field => field.text().startsWith('品牌'))!
      await brandField.get('input').setValue('手填品牌')
    }
    await importBtn!.trigger('click')
    await flushPromises()

    const emitted = wrapper.emitted(event)
    expect(emitted).toBeTruthy()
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
    })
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
      expect(wrapper.text()).toContain('邮件资料已修改，请重新导入')
    } finally {
      wrapper.unmount()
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
        expect(wrapper.find('a[download]').exists()).toBe(false)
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
      expect(wrapper.text()).toContain('未找到本次 W 车的邮件资料')
      await wrapper.findAll('button').find(button => button.text() === 'other.xls')!.trigger('click')
      await flushPromises()
      expect(getGeneratedDocMock).toHaveBeenCalledExactlyOnceWith('huaxing', 'unrelated')
      expect(wrapper.text()).toContain('导入 W217 明细')
      expect(wrapper.text()).not.toContain('未找到本次 W 车的邮件资料')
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

  it('copies poNo from generated doc header into cabinet sheet PO（箱唛） field', async () => {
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
    exportBulkTruckSheetMock.mockResolvedValue(new Blob(['xls-bytes']))
    listGeneratedDocsMock.mockResolvedValue([
      {
        id: 'doc-cosco',
        task_id: 'task-cosco',
        filename: '车的排出货表_盐田散货_COSU9508290536.xlsx',
        email_name: 'SO_COSU9508290536_40HQ_1643箱.pdf',
        module: 'truck_bulk',
        created_at: '2026-11-24T08:00:00Z',
        header: { contractNo: 'EWB26101', bookingNo: 'COSU9508290536', brandNote: 'CARGO SERVICES', country: '英国' },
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
        warehouseNo: '',
        truckCount: '1',
        brandName: 'CARGO SERVICES',
        brandNote: 'CARGO SERVICES',
        tradingHouse: '',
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
    expect(mail.find('a[download]').exists()).toBe(false)
    expect(mail.text()).not.toContain('打开详情信息')
    expect(mail.text()).not.toContain('导出邮件')
    expect(mail.findAll('button').filter(button => button.text() === '删除')).toHaveLength(1)
    await headerInput(mail, '运输公司').setValue('我的公司')
    await headerInput(mail, '出港口').setValue('东莞冠宏仓')
    await headerInput(mail, '到货截止日期').setValue('2026-07-18T12:00')
    await headerInput(mail, '截单日期').setValue('2026-07-16T18:00')

    const importBtn = wrapper.findAll('button').find((btn) => btn.text().includes('导入盐田散货W车'))
    expect(importBtn).toBeTruthy()
    await importBtn!.trigger('click')
    await flushPromises()

    const truck = wrapper.getComponent(ShippingBulkTruckSheetPanel)
    expect(truck.findAll('label').some(label => label.text().trim() === '备注')).toBe(false)
    expect(headerInput(truck, '运输公司').element.value).toBe('我的公司')
    expect(headerInput(truck, '表格名称').element.value).toBe(manualTitle)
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
    expect(rowInputs).toContain('英国')
    expect(rowInputs).toContain('CARGO SERVICES')

    const headers = wrapper.findAll('thead th').map((th) => th.text())
    expect(headers.slice(-3)).toEqual(['备注', '板数', ''])
    const row = wrapper.get('tbody tr')
    const input = (label: string) => row.findAll('td')[headers.indexOf(label)]!.get<HTMLInputElement>('input')
    const wholeMeasures = () => ['箱数', '毛重', '净重'].map((label) => input(label).element.value)
    expect(wholeMeasures()).toEqual(['46', '3036', '2956'])
    await input('每箱毛重').setValue('66.25')
    expect(input('数量').element.value).toBe('1200')
    expect(wholeMeasures()).toEqual(['46', '3048', '2956'])
    await input('箱数').setValue('47.5')
    expect(wholeMeasures()).toEqual(['48', '3180', '3084'])
    const totalCells = wrapper.get('tbody tr:last-child').findAll<HTMLTableCellElement>('td')
    expect(totalCells.reduce((count, cell) => count + cell.element.colSpan, 0)).toBe(headers.length)
    expect(totalCells.slice(1, 6).map((cell) => cell.text())).toEqual(['1248', '48', '3180', '3084', '4.30'])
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
    await input('品牌').setValue('行内品牌')
    await brandField.get('input').setValue('EDU')
    expect(brandField.get('input').element.value).toBe('EDU')

    await wrapper.findAll('button').find((button) => button.text() === '导出发货表')!.trigger('click')
    await flushPromises()
    expect(exportBulkTruckSheetMock).toHaveBeenCalledWith('huaxing', expect.objectContaining({
      header: expect.objectContaining({
        tableName: manualTitle, tableNameEdited: true, transport: '我的公司', originPort: '东莞冠宏仓',
        warehouseNo: '8', truckType: '5T', cutoff: '2026-07-16T18:00', arrivalCutoff: '2026-07-18T12:00',
        brandName: 'EDU', brandNote: 'EDU', vehicle: 'W218', tradeTerm: 'EXW', remark: '原出货备注',
      }),
      lines: [expect.objectContaining({ quantity: 1248, cartons: 48, grossWeight: 3180, netWeight: 3084, cbm: expect.closeTo(48 * (4.125 / 46), 10), boards: '2', brand: '行内品牌' })],
    }))
    wrapper.unmount()
  })

  it('opens exported truck sheet locally when clicking 打开', async () => {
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
    openGeneratedDocMock.mockResolvedValue({
      opened: true,
      path: 'C:\\Temp\\KW-9508290536.xls',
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
    })

    await flushPromises()
    const openBtn = wrapper.findAll('button').find((btn) => btn.text().trim() === '打开')
    expect(openBtn).toBeTruthy()
    await openBtn!.trigger('click')
    await flushPromises()

    expect(openGeneratedDocMock).toHaveBeenCalledWith('huaxing', 'gen-truck-1')
    expect(wrapper.find('[role="dialog"][aria-label="表格预览"]').exists()).toBe(false)
  })

  it('renders 下载 button before 查看 and 打开 in 已导出柜货单 and downloads the sheet', async () => {
    vi.stubGlobal('localStorage', {
      getItem: vi.fn().mockReturnValue(null),
      setItem: vi.fn(),
    })
    listLoadingSheetsMock.mockResolvedValue([
      {
        id: 'load-1',
        number: 'W1',
        sheetDate: '2026-11-23',
        filename: 'ROSS-279188253.xls',
        filingCodes: ['ROSS-279188253'],
        soNo: '279188253',
        contractNo: '298379137',
        createdAt: '2026-11-23T17:13:00Z',
        totals: {},
      },
    ])
    downloadLoadingSheetMock.mockResolvedValue(new Blob(['xls-bytes'], { type: 'application/vnd.ms-excel' }))
    vi.stubGlobal('URL', {
      createObjectURL: vi.fn().mockReturnValue('blob:mock'),
      revokeObjectURL: vi.fn(),
    })

    const wrapper = mount(ShippingLoadingSheetPanel, {
      props: { factoryId: 'huaxing' },
    })

    await flushPromises()

    const actionButtons = wrapper.findAll('tbody td:last-child button').map((btn) => btn.text().trim())
    expect(actionButtons).toEqual(['下载', '查看', '打开', '异常'])

    await wrapper.findAll('tbody td:last-child button')[0]!.trigger('click')
    await flushPromises()
    expect(downloadLoadingSheetMock).toHaveBeenCalledWith('huaxing', 'load-1')
  })

  it('keeps the attachment download controls in other factories', async () => {
    vi.stubGlobal('localStorage', {
      getItem: vi.fn().mockReturnValue(null),
      setItem: vi.fn(),
    })
    listGeneratedDocsMock.mockResolvedValue([
      {
        id: 'doc-hkgm',
        task_id: 'task-hkgm',
        filename: 'GDSM-HKGM002686.xlsx',
        email_name: '01_SO-MC605368_HMM.pdf',
        module: 'truck_bulk',
        created_at: '2026-11-24T08:00:00Z',
        header: { bookingNo: 'HKGM00268600' },
      },
    ])
    getGeneratedDocMock.mockResolvedValue({
      id: 'doc-hkgm',
      task_id: 'task-hkgm',
      filename: 'GDSM-HKGM002686.xlsx',
      email_name: '01_SO-MC605368_HMM.pdf',
      module: 'truck_bulk',
      header: { bookingNo: 'HKGM00268600', filingCode: 'GDSM-HKGM002686' },
      lines: [],
    })

    const wrapper = mount(ShippingGeneratedDocs, {
      props: { factoryId: 'huadeng', module: 'truck' },
    })

    await flushPromises()

    expect(wrapper.findAll('button span.truncate').map((el) => el.text())).toEqual(['01_SO-MC605368_HMM.pdf'])
    const downloadLink = wrapper.find('a[download]')
    expect(downloadLink.exists()).toBe(true)
    expect(downloadLink.attributes('download')).toBe('GDSM-HKGM002686.xlsx')
  })

  it('imports the selected W truck export and ignores an older response', async () => {
    vi.stubGlobal('localStorage', { getItem: vi.fn().mockReturnValue(null), setItem: vi.fn() })
    const source = { filename: 'W车.xlsx', createdAt: '2026-12-03T12:00:00', vehicle: 'W217',
      contractNos: ['0004'], filingCodes: ['A01'], soNos: ['0007'] }
    listLoadingSheetsMock.mockResolvedValueOnce([{ id: 'dk-one', filename: 'DK.xls', filingCodes: ['A01'] }])
    listGeneratedDocsMock.mockResolvedValue([])
    listTruckSources.mockResolvedValueOnce([
      { ...source, id: 'first', kind: 'w217' }, { ...source, id: 'second', kind: 'bulk', filename: '散货.xls' },
    ])
    const current = { taskId: 'second', header: { invoice: '0004' }, lines: [], totals: {} }
    let finishFirst!: (value: typeof current) => void
    importTruckSource.mockReturnValueOnce(new Promise(resolve => { finishFirst = resolve }))
      .mockResolvedValueOnce(current).mockRejectedValueOnce(new Error('已删除'))
    const wrapper = mount(ShippingSupplementPanel, { props: { factoryId: 'huaxing' }, attachTo: document.body })
    await flushPromises()
    const body = new DOMWrapper(document.body)
    async function openMenu(name: string) {
      await wrapper.get(`button[aria-label="${name}"]`).trigger('keydown', { key: 'Enter' })
      await flushPromises()
      return body.get('[role="menu"]')
    }
    await wrapper.get('input[type="search"]').setValue('A01')
    const dk = await openMenu('DK柜货单')
    expect(dk.findAll('[role="menuitem"]').map(item => item.text())).toEqual(['DK.xls'])
    await dk.trigger('keydown', { key: 'Escape' })
    await flushPromises()
    const truck = await openMenu('W车单')
    expect(truck.findAll('[role="group"]').map(group => group.attributes('aria-label'))).toEqual(['SO 出货单 · W217 车', '车的出货单 · 盐田散货 W 车'])
    expect(truck.text()).not.toContain('DK.xls')
    await truck.findAll('[role="menuitem"]')[0]!.trigger('click')
    await flushPromises()
    await (await openMenu('W车单')).findAll('[role="menuitem"]')[1]!.trigger('click')
    await flushPromises()
    expect(importTruckSource).toHaveBeenLastCalledWith('huaxing', 'second')
    finishFirst({ ...current, header: { invoice: 'stale' } })
    await flushPromises()
    expect(wrapper.findAll('input').map(input => input.element.value)).toContain('0004')
    expect(wrapper.findAll('input').map(input => input.element.value)).not.toContain('stale')
    expect(localStorage.setItem).toHaveBeenCalledWith('shipping-supplement-last-source:huaxing', 'truck:second')
    await (await openMenu('W车单')).findAll('[role="menuitem"]')[0]!.trigger('click')
    await flushPromises()
    expect(wrapper.get('button[aria-label="W车单"]').text()).toContain('散货.xls')
    expect(wrapper.text()).toContain('导入出货单失败')
    wrapper.unmount()
  })

  it('opens 已生成补料单 locally when clicking 打开', async () => {
    vi.stubGlobal('localStorage', {
      getItem: vi.fn().mockReturnValue(null),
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
    openGeneratedDocMock.mockResolvedValue({
      opened: true,
      path: 'C:/temp/TRICYCLE-6501802.xlsx',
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

    const wrapper = mount(ShippingSupplementPanel, {
      props: { factoryId: 'huaxing' },
    })

    await flushPromises()

    const openBtn = wrapper.findAll('button').find((btn) => btn.text().trim() === '打开')
    expect(openBtn).toBeDefined()
    await openBtn!.trigger('click')
    await flushPromises()

    expect(openGeneratedDocMock).toHaveBeenCalledWith('huaxing', 'supp-1')
    expect(wrapper.find('[role="dialog"][aria-label="表格预览"]').exists()).toBe(false)
  })

  it('renders merged cells, fill color, borders, and bold font from styled cells payload', async () => {
    const wrapper = mount(ShippingWorkbookPreviewModal, {
      props: {
        filename: 'TRICYCLE-6501802.xlsx',
        sheets: [
          {
            name: '1',
            rows: [['更正补料1']],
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
    expect(td.attributes('rowspan')).toBe('2')
    expect(td.attributes('colspan')).toBe('2')
    const styleAttr = td.attributes('style') || ''
    expect(styleAttr).toMatch(/background-color:\s*(rgb\(255,\s*255,\s*0\)|#ffff00)/i)
    expect(styleAttr).toMatch(/border-bottom:\s*1px solid (rgb\(0,\s*0,\s*0\)|#000000)/i)
    expect(styleAttr).toMatch(/font-weight:\s*700/i)
  })
})
