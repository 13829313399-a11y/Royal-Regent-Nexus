import { DOMWrapper, flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import ShippingGeneratedDocs from '../ShippingGeneratedDocs.vue'
import ShippingSoSchedulePanel from '../ShippingSoSchedulePanel.vue'
import ShippingTruckSchedulePanel from '../ShippingTruckSchedulePanel.vue'
import ShippingBulkTruckSheetPanel from '../ShippingBulkTruckSheetPanel.vue'
import ShippingBrandField from '../ShippingBrandField.vue'
import ShippingOriginPortInput from '../ShippingOriginPortInput.vue'
import ShippingTruckExportHistory from '../ShippingTruckExportHistory.vue'
import ShippingLoadingSheetPanel from '../ShippingLoadingSheetPanel.vue'
import ShippingSupplementPanel from '../ShippingSupplementPanel.vue'
import ShippingWorkbookPreviewModal from '../ShippingWorkbookPreviewModal.vue'
import * as shippingDownloads from '../downloadBlob'
import type { W217MailSource } from '../w217SourceLines'

const listGeneratedDocsMock = vi.hoisted(() => vi.fn())
const listSyncedMail = vi.hoisted(() => vi.fn().mockResolvedValue([]))
const getGeneratedDocMock = vi.hoisted(() => vi.fn())
const searchScheduleProductsMock = vi.hoisted(() => vi.fn())
const listScheduleRowsMock = vi.hoisted(() => vi.fn())
const draftLoadingSheetMock = vi.hoisted(() => vi.fn())
const draftBulkTruckSheetMock = vi.hoisted(() => vi.fn())
const exportBulkTruckSheetMock = vi.hoisted(() => vi.fn())
const exportSupplementSheetMock = vi.hoisted(() => vi.fn())
const previewGeneratedDocMock = vi.hoisted(() => vi.fn())
const previewLoadingSheetMock = vi.hoisted(() => vi.fn())
const getLoadingSheetMock = vi.hoisted(() => vi.fn())
const listLoadingSheetsMock = vi.hoisted(() => vi.fn().mockResolvedValue([]))
const downloadLoadingSheetMock = vi.hoisted(() => vi.fn())
const copyShippingDocumentsMock = vi.hoisted(() => vi.fn())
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
  listSyncedShippingMail: listSyncedMail,
  listGeneratedDocs: listGeneratedDocsMock,
  getGeneratedDoc: getGeneratedDocMock,
  searchScheduleProducts: searchScheduleProductsMock,
  getMailScheduleCandidates: async (factoryId: string, query: unknown) => {
    const items = await searchScheduleProductsMock(factoryId, query)
    return items.map((item: Record<string, unknown>) => ({ packing: item.coefficient, ...item }))
  },
  listScheduleRows: listScheduleRowsMock,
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
  copyShippingDocuments: copyShippingDocumentsMock,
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
  const mail = { id: 'm2', factory_id: 'huadeng', batch_id: 'b', status: 'pending', subject: '核对订舱', task_ids: [] }

  it.each(['so', 'truck'] as const)('%s 本厂尚无生成文件时也展示待确认邮件，按邮件 ID 打开核对', async module => {
    listGeneratedDocsMock.mockResolvedValueOnce([])
    listSyncedMail.mockResolvedValueOnce([
      mail, { ...mail, id: 'm3' }, mail, { ...mail, factory_id: 'huaxing', id: 'foreign', subject: '外厂邮件' },
    ])
    getGeneratedDocMock.mockClear()
    const wrapper = mount(ShippingGeneratedDocs, { props: { factoryId: 'huadeng', module } })
    try {
      await flushPromises()
      const buttons = wrapper.findAll('button[title^="核对邮件并制单"]')
      expect(buttons).toHaveLength(2)
      expect(buttons[0]!.text()).toContain('待确认')
      expect(wrapper.text()).not.toContain('外厂邮件')
      expect(wrapper.text()).not.toContain('暂无')
      expect(wrapper.find('input[type="checkbox"]').exists()).toBe(false)
      expect(wrapper.emitted('review-mail')).toBeUndefined()
      await buttons[1]!.trigger('click')
      expect(wrapper.emitted('review-mail')).toEqual([[{ factoryId: 'huadeng', batchId: 'b', id: 'm3' }]])
      expect(getGeneratedDocMock).not.toHaveBeenCalled()
    } finally { wrapper.unmount() }
  })

  it('识别异常仍能点开核对，单独标出各自状态', async () => {
    listGeneratedDocsMock.mockResolvedValueOnce([])
    listSyncedMail.mockResolvedValueOnce(['failed', 'needs_review', 'needs_ocr'].map(status => ({ ...mail, id: status, status })))
    const wrapper = mount(ShippingGeneratedDocs, { props: { factoryId: 'huadeng', module: 'so' } })
    try {
      await flushPromises()
      const buttons = wrapper.findAll('button[title^="核对邮件 ·"]')
      expect(buttons.map(button => button.get('span').text())).toEqual(['解析失败', '待核对', '待识别'])
      await buttons[2]!.trigger('click')
      expect(wrapper.emitted('review-mail')?.[0]).toEqual([{ factoryId: 'huadeng', batchId: 'b', id: 'needs_ocr' }])
    } finally { wrapper.unmount() }
  })

  it('仅合并本模块有生成文件的直接来源，转发和待确认邮件不参与全选删除', async () => {
    const doc = { id: 'doc', task_id: 'task', filename: 'source.xlsx', module: 'so_dk', created_at: '' }
    listGeneratedDocsMock.mockResolvedValueOnce([doc])
    getGeneratedDocMock.mockResolvedValueOnce({ ...doc, header: {}, lines: [] })
    listSyncedMail.mockResolvedValueOnce([
      { ...mail, id: 'source', subject: '原邮件', status: 'confirmed', task_ids: ['task'] },
      { ...mail, id: 'resend', subject: '转发', status: 'confirmed' }, mail,
    ])
    const wrapper = mount(ShippingGeneratedDocs, { props: { factoryId: 'huadeng', module: 'so' } })
    try {
      await flushPromises()
      expect(wrapper.text()).not.toContain('原邮件')
      expect(wrapper.text()).toContain('转发')
      expect(wrapper.text()).toContain('已确认')
      expect(wrapper.text()).toContain('待确认')
      await wrapper.get('input[aria-label="全选生成文件"]').setValue(true)
      expect(wrapper.text()).toContain('删除 (1)')
    } finally { wrapper.unmount() }
  })

  it('换厂忽略旧响应，读取同步邮件失败时保留文件并可刷新重试', async () => {
    let finish!: (value: unknown[]) => void
    listSyncedMail.mockReturnValueOnce(new Promise(resolve => { finish = resolve }))
      .mockRejectedValueOnce(new Error('unavailable')).mockResolvedValueOnce([{ ...mail, factory_id: 'huaxing' }])
    const doc = { id: 'new', task_id: 't', filename: 'local.pdf', module: 'truck_bulk', created_at: '' }
    listGeneratedDocsMock.mockResolvedValueOnce([]).mockResolvedValue([doc])
    getGeneratedDocMock.mockResolvedValue({ ...doc, header: {}, lines: [] })
    const wrapper = mount(ShippingGeneratedDocs, { props: { factoryId: 'huadeng', module: 'truck' } })
    try {
      await flushPromises()
      const signal = listSyncedMail.mock.lastCall![1] as AbortSignal
      await wrapper.setProps({ factoryId: 'huaxing' })
      await flushPromises()
      expect(signal.aborted).toBe(true)
      expect(wrapper.text()).toContain('同步邮件列表读取失败')
      expect(wrapper.text()).toContain('local.pdf')
      await wrapper.findAll('button').find(node => node.text() === '刷新')!.trigger('click')
      await flushPromises()
      finish([mail])
      await flushPromises()
      expect(wrapper.text()).not.toContain('读取失败')
      expect(wrapper.text()).toContain('核对订舱')
    } finally { wrapper.unmount() }
  })

  it.each([
    ['so_dk', '华兴玩具制品（河源）有限公司', undefined, {}, ''],
    ['truck_bulk', '华康A', false, {}, ''],
    ['truck_buzzbee', '华兴玩具制品（河源）有限公司', undefined, {}, ''],
    ['truck_buzzbee', '华兴玩具制品（河源）有限公司', true, {}, '华兴玩具制品（河源）有限公司'],
    ['truck_bulk', '华康A', false, { tableNameEdited: false }, '华康A'],
    ['so_dk', '本厂手填公司', false, {}, '本厂手填公司'],
  ] as const)('uses the local %s shipper for mail imports (recognized %s, %s, %j)', async (module, shipper, shipperFromMail, saved, expected) => {
    vi.stubGlobal('localStorage', { getItem: vi.fn().mockReturnValue(null), setItem: vi.fn() })
    const doc = { id: 'mail-shipper', task_id: 'local', filename: 'local.pdf', module, created_at: '' }
    listGeneratedDocsMock.mockResolvedValue([doc])
    getGeneratedDocMock.mockResolvedValue({ ...doc, shipperFromMail, header: { ...saved, shipper }, lines: [] })
    const wrapper = mount(ShippingGeneratedDocs, { props: { factoryId: 'huakang-a', module: module === 'so_dk' ? 'so' : 'truck' } })
    try {
      await flushPromises()
      const field = wrapper.findAll('label').find(label => label.text().startsWith('发货商'))!.get('input')
      expect(field.element.value).toBe(expected)
    } finally { wrapper.unmount() }
  })

  it.each(['huaxing', 'huadeng', 'huakang-a', 'huakang-b', 'huakang-d'])('follows the Casdon header sequence for visible %s mail fields', async factoryId => {
    vi.stubGlobal('localStorage', { getItem: vi.fn().mockReturnValue(null), setItem: vi.fn() })
    const doc = { id: 'mail-order', task_id: 'order', filename: 'order.pdf', module: 'so_dk', created_at: '' }
    listGeneratedDocsMock.mockResolvedValue([doc])
    getGeneratedDocMock.mockResolvedValue({ ...doc, header: {}, lines: [] })
    const wrapper = mount(ShippingGeneratedDocs, { props: { factoryId, module: 'so' } })
    try {
      await flushPromises()
      const order = wrapper.findAll('h4, label').filter(el => !el.find('[type=checkbox]').exists())
        .map(el => el.text().trim())
      const expected = [
        '订单与客户', '合同号', 'PO（箱唛）', '品牌', '发货商', '出口国家', '出港口', '柜型',
        '订舱与船期', '订舱号/SO', '运输公司', '船名', '航次', '到货截止日期',
        '装柜与交接', '柜号',
      ]
      expect(order).toHaveLength(expected.length)
      expected.forEach((name, i) => expect(order[i]?.startsWith(name), name).toBe(true))
    } finally { wrapper.unmount() }
  })

  it.each(['huadeng', 'huakang-a', 'huakang-b', 'huakang-d'])('%s 车单邮件只显示与华兴相同的制单字段', async factoryId => {
    const doc = { id: 'mail-truck', task_id: 'local', filename: 'local.pdf', module: 'truck_bulk', created_at: '' }
    listGeneratedDocsMock.mockResolvedValue([doc])
    getGeneratedDocMock.mockResolvedValue({ ...doc, header: { consignee: '旧收货商', poNo: 'PO-08' }, lines: [] })
    const wrapper = mount(ShippingGeneratedDocs, { props: { factoryId, module: 'truck' } })
    try {
      await flushPromises()
      const labels = wrapper.findAll('label').filter(el => !el.find('[type=checkbox]').exists()).map(el => el.text().trim())
      const fields = ['发货商', '合同号', '订舱号', '出口国家', '品牌', '发车日期', '运输公司', '船名', '航次', '出港口']
      expect(labels).toHaveLength(fields.length)
      fields.forEach((name, index) => expect(labels[index]?.startsWith(name), name).toBe(true))
    } finally { wrapper.unmount() }
  })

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
    expect(content.text().includes('订单与客户')).toBe(module === 'so')
    expect(content.text()).not.toContain('收货商')
    const contact = '发货商'
    const getContact = () => content.findAll('label').find(label => label.text().includes(contact))!.get('input')
    const getListToggle = (label: string) => wrapper.findAll('button').find(button => button.text() === label)!
    const listToggle = getListToggle('收起邮件列表')
    const listId = listToggle.attributes('aria-controls')
    const getList = () => wrapper.get(`[id="${listId}"]`)
    await getContact().setValue(`草稿${contact}`)
    await wrapper.get('input[aria-label="全选生成文件"]').setValue(true)
    const listRequests = listGeneratedDocsMock.mock.calls.length

    await listToggle.trigger('click')
    expect(listToggle.text()).toBe('展开邮件列表')
    expect(listToggle.attributes('aria-expanded')).toBe('false')
    expect(getList().isVisible()).toBe(false)
    expect(getContact().isVisible()).toBe(true)
    expect(getContact().element.value).toBe(`草稿${contact}`)

    await toggle.trigger('click')
    expect(toggle.text()).toBe('展开')
    expect(toggle.attributes('aria-expanded')).toBe('false')
    expect(content.isVisible()).toBe(false)

    await toggle.trigger('click')
    expect(toggle.attributes('aria-expanded')).toBe('true')
    expect(content.isVisible()).toBe(true)
    expect(getContact().element.value).toBe(`草稿${contact}`)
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

describe('manual factory contract selection', () => {
  const mail = { id: 'manual-mail', task_id: 'mail-task', filename: '277759373.pdf', created_at: '' }
  const source = {
    header: { contractNo: '299078885', bookingNo: '277759373', transportCompany: 'Maersk A/S', originPort: '盐田', filingCode: 'OLD' },
    lines: [{ contract: '299078885', filingCode: 'OLD', quantity: 900 }, { contract: 'OTHER', filingCode: 'OTHER' }],
  }
  const row = { task_id: 'plan', contract_no: '00042/10', customer: '客户甲', customer_po: 'PO-1', product_code: 'A 102',
    product_name: '玩具', quantity: 24, cartons: 2, packing: 12, brand: '新品牌', so_number: 'PLAN-SO' }
  const rows = [
    { ...row, contract_no: '00042/20', customer_po: 'PO-OTHER' },
    row,
    { ...row, task_id: 'split', customer_po: 'PO-2', quantity: 36, cartons: 3 },
    { ...row, task_id: 'other-customer', customer: '另一客户', customer_po: 'PO-3' },
    { ...row, task_id: 'other-code', product_code: 'HIDDEN' },
    { ...row, product_code: '' },
  ]
  beforeEach(() => {
    vi.stubGlobal('localStorage', { getItem: vi.fn().mockReturnValue(null), setItem: vi.fn() })
    listGeneratedDocsMock.mockResolvedValue([mail])
    getGeneratedDocMock.mockResolvedValue({ ...mail, ...source })
    searchScheduleProductsMock.mockResolvedValue([])
    listScheduleRowsMock.mockReset().mockResolvedValue({ rows })
    const originalDraft = async () => ({
      taskId: mail.task_id, header: { ...source.header, poNo: 'OLD-PO' }, lines: source.lines.map(line => ({ ...line })), totals: {},
    })
    draftBulkTruckSheetMock.mockImplementation(originalDraft)
    draftLoadingSheetMock.mockImplementation(originalDraft)
  })

  const dialog = () => new DOMWrapper(document.querySelector<HTMLElement>('[role="dialog"]')!)
  const dialogButton = (label: string) => dialog().findAll('button').find(button => button.text().includes(label))!
  const selectFirst = () => dialog().get('input[aria-label^="选择 00042/10 A 102 PO-1 "]').setValue(true)
  it.each(['so', 'truck'] as const)('replaces stale %s cargo with only checked split rows and keeps the original booking', async module => {
    const wrapper = mount(module === 'so' ? ShippingSoSchedulePanel : ShippingTruckSchedulePanel, {
      attachTo: document.body, props: { factoryId: 'huaxing' }, global: { stubs: { ShippingTruckExportHistory: true } },
    })
    try {
      await flushPromises()
      const panel = wrapper.getComponent(ShippingGeneratedDocs)
      const button = (text: string) => panel.findAll('button').find(el => el.text().includes(text))!
      const contract = () => panel.get<HTMLInputElement>('input[aria-label="合同号"]').element.value
      expect(listScheduleRowsMock).not.toHaveBeenCalled()
      expect(panel.text()).toContain('未找到合同号 299078885')
      await button('从排单选择').trigger('click')
      await flushPromises()
      expect(listScheduleRowsMock).toHaveBeenCalledWith('huaxing')
      expect(dialog().text()).toContain('缺少备案货号')
      await dialog().get('input[type="search"]').setValue('a102')
      await selectFirst()
      expect(dialog().get('input[aria-label*="PO-OTHER"]').attributes('disabled')).toBeDefined()
      await dialogButton('全选本页同合同同客户（2 行）').trigger('click')
      await dialogButton('使用所选合同').trigger('click')
      await flushPromises()
      expect(contract()).toBe('00042/10')
      expect(panel.text()).toContain('邮件原合同号 299078885')
      expect(panel.find('[role="alert"]').exists()).toBe(false)
      expect(localStorage.setItem).not.toHaveBeenCalledWith(expect.stringContaining('shipping-cabinet-imported:'), '1')
      if (module === 'truck') {
        draftBulkTruckSheetMock.mockRejectedValueOnce(new Error('无法读取车单'))
        await button('导入车单/散货单').trigger('click')
        await flushPromises()
        expect(panel.text()).not.toContain('已导入合同')
        expect(localStorage.setItem).not.toHaveBeenCalledWith(expect.stringContaining('shipping-cabinet-imported:'), '1')
      }
      await button(module === 'so' ? '导入柜表' : '导入车单/散货单').trigger('click')
      await flushPromises()
      expect(panel.text()).toContain('已导入合同 00042/10 的 2 行排单明细')
      const payload = panel.emitted<[W217MailSource]>(module === 'so' ? 'import-cabinet' : 'import-truck')![0]![0]
      expect(payload.header).toMatchObject({ bookingNo: '277759373', contractNo: '00042/10', filingCode: 'A 102', poNo: '', brandName: '新品牌' })
      expect(payload.lines.map(line => line.po)).toEqual(['PO-1', 'PO-2'])
      expect(payload.lines.map(line => line.so)).toEqual(['277759373', '277759373'])
      if (module === 'truck') {
        expect(listScheduleRowsMock).toHaveBeenLastCalledWith('huaxing', { contract_no: row.contract_no, product_code: row.product_code })
      }
      const sheet = wrapper.get(module === 'so' ? '[aria-label="柜货单"]' : '[aria-label="车单/散货单"]')
      const header = (label: string) => sheet.findAll('label').find(el => el.text().trim().startsWith(label))!.get<HTMLInputElement>('input').element.value
      expect(header('合同号')).toBe('00042/10')
      expect(header('运输公司')).toBe('Maersk A/S')
      expect(sheet.get<HTMLInputElement>('input[aria-label="第1行合同号"]').element.value).toBe('00042/10')
      expect(sheet.get<HTMLInputElement>('input[aria-label="第2行合同号"]').element.value).toBe('00042/10')
      expect(sheet.get<HTMLInputElement>('input[aria-label="第2行箱数"]').element.value).toBe('3')
      expect(sheet.find('input[aria-label="第3行合同号"]').exists()).toBe(false)
      listScheduleRowsMock.mockResolvedValueOnce({ rows: [row, { ...row, task_id: 'batch', requested_ship_date: '2026-12-24' }] })
      await button('从排单选择').trigger('click')
      await flushPromises()
      await dialog().findAll('input[type=checkbox]')[0]!.setValue(true)
      expect(dialog().text()).not.toContain('全选本页')
      await dialogButton('使用所选合同').trigger('click')
      await flushPromises()
      await button(module === 'so' ? '导入柜表' : '导入车单/散货单').trigger('click')
      await flushPromises()
      expect(sheet.find('input[aria-label="第2行合同号"]').exists()).toBe(false)
      await button('恢复邮件原号').trigger('click')
      await flushPromises()
      expect(contract()).toBe('299078885')
      expect(source.lines[0]?.filingCode).toBe('OLD')
    } finally { wrapper.unmount() }
  })

  it('allows retry, blocks indistinguishable records and keeps a confirmed pick safe from late enrichment', async () => {
    let finish!: (items: unknown[]) => void
    searchScheduleProductsMock.mockReturnValueOnce(new Promise(resolve => { finish = resolve }))
    listScheduleRowsMock.mockRejectedValueOnce(new Error('读取中断')).mockResolvedValueOnce({
      rows: [row, { ...row, task_id: 'duplicate' }, { ...row, product_code: 'NEW', customer_po: '' }],
    })
    const wrapper = mount(ShippingGeneratedDocs, { attachTo: document.body, props: { factoryId: 'huaxing', module: 'so' } })
    try {
      await flushPromises()
      await wrapper.findAll('button').find(button => button.text() === '从排单选择')!.trigger('click')
      await flushPromises()
      await dialogButton('重试').trigger('click')
      await flushPromises()
      expect(dialog().text()).toContain('资料相同，请在原排单核对')
      expect(dialog().findAll('input[type=checkbox]:disabled')).toHaveLength(2)
      await dialog().get('input[aria-label*="NEW"]').setValue(true)
      await dialogButton('使用所选合同').trigger('click')
      await flushPromises()
      finish([{ ...row, customer_po: 'OLD-PO' }])
      await flushPromises()
      expect(wrapper.findAll('label').find(label => label.text().startsWith('PO（箱唛）'))!.get<HTMLInputElement>('input').element.value).toBe('')
    } finally { wrapper.unmount() }
  })

  it('cancels safely, ignores late lookups and refuses changed rows on W217 import', async () => {
    let finish!: (rows: unknown[]) => void
    searchScheduleProductsMock.mockReturnValueOnce(new Promise(resolve => { finish = resolve }))
    const wrapper = mount(ShippingGeneratedDocs, { attachTo: document.body, props: { factoryId: 'huakang-a', module: 'so', w217Target: true } })
    try {
      await flushPromises()
      const click = (label: string) => wrapper.findAll('button').find(button => button.text() === label)!.trigger('click')
      const contract = () => wrapper.get<HTMLInputElement>('input[aria-label="合同号"]').element.value
      for (const action of ['取消', '使用所选合同']) {
        await click('从排单选择')
        await flushPromises()
        expect(listScheduleRowsMock).toHaveBeenLastCalledWith('huakang-a')
        await selectFirst()
        await dialogButton(action).trigger('click')
        await flushPromises()
        expect(contract()).toBe(action === '取消' ? '299078885' : '00042/10')
      }
      finish([{ ...row, contract_no: 'WRONG', customer_po: 'OTHER' }])
      await flushPromises()
      listScheduleRowsMock.mockResolvedValueOnce({ rows: [{ ...row, quantity: 999 }] })
      await click('导入 W217 明细')
      await flushPromises()
      expect(wrapper.text()).toContain('所选排单已变更')
      expect(wrapper.emitted('import-w217')).toBeUndefined()
      await click('导入 W217 明细')
      await flushPromises()
      const payload = wrapper.emitted<[W217MailSource]>('import-w217')![0]![0]
      expect(payload).toMatchObject({ pickedSchedule: true, taskId: mail.task_id, header: { contractNo: '00042/10', poNo: 'PO-1' } })
      expect(payload.lines).toHaveLength(1)
      await wrapper.setProps({ factoryId: 'huaxing' })
      await flushPromises()
      expect(contract()).toBe('299078885')
      expect(wrapper.text()).not.toContain('本次使用')
    } finally { wrapper.unmount() }
  })
})

describe('factory schedule matching while filling a mail draft', () => {
  const header = { contractNo: 'ＣＴ‐ 001／10', bookingNo: 'BK01', poNo: '0007', brandName: '原品牌', originPort: '盐田', consignee: '原件收货方' }
  const row = { task_id: 'factory-task', contract_no: 'CT-001/10', product_code: 'A 001', customer_po: '0007',
    so_number: 'BK01', customer: '客户', quantity: 120, cartons: 10, product_name: '玩具', gross_weight: 18 }
  const other = { ...row, task_id: 'factory-other', contract_no: 'CT-001/100', product_code: 'A 0010', customer_po: '00070' }
  const mail = { id: 'fresh', task_id: 'mail-task', filename: '模拟订舱单.pdf', created_at: '', sourceFactoryId: 'huaxing' }
  beforeEach(() => {
    vi.stubGlobal('localStorage', { getItem: vi.fn().mockReturnValue(null), setItem: vi.fn() })
    listGeneratedDocsMock.mockReset().mockResolvedValue([mail])
    getGeneratedDocMock.mockReset().mockResolvedValue({ ...mail, header, lines: [] })
    searchScheduleProductsMock.mockReset().mockResolvedValue([other, row])
  })
  const start = async (module: 'so' | 'truck') => {
    const wrapper = mount(ShippingGeneratedDocs, { props: { module, factoryId: 'huaxing' } })
    await flushPromises()
    const button = wrapper.findAll('button').find(node => node.text() === (module === 'so' ? '导入柜表' : '导入车单/散货单'))!
    const click = async () => { await button.trigger('click'); await flushPromises() }
    const events = () => wrapper.emitted(module === 'so' ? 'import-cabinet' : 'import-truck')
    const contract = () => wrapper.get<HTMLInputElement>('input[aria-label="合同号"]')
    return { wrapper, click, events, contract }
  }

  it.each(['so', 'truck'] as const)('checks the full contract in %s even with a PO and brand and imports all applicable SKUs', async module => {
    searchScheduleProductsMock.mockResolvedValue([other, { ...row, schedule_product_names: { zh: '玩具', en: 'Toys' } }, { ...row, product_code: 'B002' }])
    const { wrapper, click, events, contract } = await start(module)
    try {
      expect(contract().element.value).toBe(row.contract_no)
      expect(wrapper.text()).toContain('已按合同号匹配本厂排单')
      expect(searchScheduleProductsMock).toHaveBeenCalledWith('huaxing', {
        contract_no: 'CT-001/10', bookings: ['BK01'], purchase_orders: ['0007'], product_codes: [], truck: module === 'truck',
      })
      await click()
      expect(events()?.[0]?.[0]).toMatchObject({
        taskId: mail.task_id, pickedSchedule: true,
        header: { contractNo: row.contract_no, filingCode: '', bookingNo: 'BK01', brandName: '原品牌', consignee: '原件收货方' },
        lines: [{ contract: row.contract_no, filingCode: 'A 001', productNames: { zh: '玩具', en: 'Toys' } },
          { contract: row.contract_no, filingCode: 'B002' }],
      })
      expect(header.contractNo).toBe('ＣＴ‐ 001／10')
    } finally { wrapper.unmount() }
  })

  it('keeps the real filing and declaration numbers, row customer and cargo country on Casdon import', async () => {
    getGeneratedDocMock.mockResolvedValue({ ...mail, header: { ...header, destinationCountry: '德国' },
      lines: [{ filingCode: 'A001', declareCode: 'A001', customer: '', country: '加拿大', quantity: 24, cartons: 2 }] })
    searchScheduleProductsMock.mockResolvedValue([{ ...row, declare_code: '申报-02', trading_house: '仙霸', inner_pack: 4,
      schedule_product_names: { zh: '玩具', en: 'Toys' } }])
    const { wrapper, click, events } = await start('so')
    try {
      await click()
      expect(events()?.[0]?.[0]).toMatchObject({
        lines: [{ filingCode: 'A 001', declareCode: '申报-02', customer: '客户', country: '加拿大', quantity: 24, tradingHouse: '仙霸', innerPack: 4,
          description: '玩具', productNames: { zh: '玩具', en: 'Toys' } }],
      })
    } finally { wrapper.unmount() }
  })

  it.each(['so', 'truck'] as const)('rechecks late %s schedules and keeps the mail line quantity and own PO', async module => {
    getGeneratedDocMock.mockResolvedValue({ ...mail, header: { contractNo: '运输合同', booking_no: 'BK01' },
      lines: [{ contract_no: '运输合同', product_code: 'A001', customer_po: '0007', quantity: 24, cartons: 2 }] })
    searchScheduleProductsMock.mockResolvedValueOnce([])
    const { wrapper, click, events, contract } = await start(module)
    try {
      expect(wrapper.text()).toContain('未找到合同号')
      await click()
      expect(contract().element.value).toBe(row.contract_no)
      expect(wrapper.text()).toContain('已按订舱号匹配本厂排单')
      expect(wrapper.text()).not.toContain('未找到合同号')
      expect(events()?.[0]?.[0]).toMatchObject({
        header: { contractNo: row.contract_no, bookingNo: 'BK01' },
        lines: [{ contract: row.contract_no, contract_no: row.contract_no, quantity: 24, cartons: 2, grossWeight: null, po: '0007' }],
      })
      await wrapper.findAll('button').find(node => node.text() === '恢复邮件原号')!.trigger('click')
      await flushPromises()
      expect(contract().element.value).toBe('运输合同')
      await click()
      expect(events()).toHaveLength(1)
    } finally { wrapper.unmount() }
  })

  it.each(['so', 'truck'] as const)('uses a unique PO when %s has no mail contract and refuses a new ambiguous batch', async module => {
    getGeneratedDocMock.mockResolvedValue({ ...mail, header: { po_no: '0007', so_number: 'OTHER' }, lines: [] })
    const { wrapper, click, events, contract } = await start(module)
    try {
      expect(contract().element.value).toBe(row.contract_no)
      expect(wrapper.text()).toContain('已按PO匹配本厂排单')
      searchScheduleProductsMock.mockResolvedValue([row, { ...row, task_id: 'split', contract_no: 'CT-001/20' }])
      await click()
      expect(events()).toBeUndefined()
      expect(contract().element.value).toBe('')
      expect(wrapper.text()).toContain('从排单选择')
      expect(wrapper.text()).toContain('多个合同')
      expect(localStorage.setItem).not.toHaveBeenCalled()
    } finally { wrapper.unmount() }
  })

  it.each(['so', 'truck'] as const)('preserves each original %s contract and the booking held only in cargo lines', async module => {
    const lines = [row, other].map(item => ({
      contract: module === 'so' ? row.contract_no : item.contract_no,
      source: module === 'so' ? { contract: item.contract_no } : undefined,
      filingCode: item.product_code, cartonMark: item.customer_po, so: 'MAIL-SO', quantity: 12,
    }))
    getGeneratedDocMock.mockResolvedValue({ ...mail, header: { contractNo: row.contract_no, poNo: row.customer_po }, lines })
    const { wrapper, click, events } = await start(module)
    try {
      expect(wrapper.text()).toContain('逐行合同号')
      await click()
      expect(events()?.[0]?.[0]).toMatchObject({
        header: { bookingNo: 'MAIL-SO', poNo: '' },
        lines: [{ contract: row.contract_no, po: row.customer_po }, { contract: other.contract_no, po: other.customer_po }],
      })
    } finally { wrapper.unmount() }
  })

  it.each(['so', 'truck'] as const)('keeps missing %s detail SO blank when another line has an SO', async module => {
    const lines = [row, other].map(item => ({
      contract: item.contract_no, filingCode: item.product_code, cartonMark: item.customer_po,
      source: item === row ? { so: '001/A' } : {}, quantity: 12,
    }))
    getGeneratedDocMock.mockResolvedValue({ ...mail, header: { ...header, contractNo: row.contract_no }, lines })
    const { wrapper, click, events } = await start(module)
    try {
      await click()
      expect(events()?.[0]?.[0]).toMatchObject({
        lines: [{ contract: row.contract_no, so: '001/A' }, { contract: other.contract_no, so: '' }],
      })
    } finally { wrapper.unmount() }
  })

  it('ignores a pending preview when the user types the actual contract before importing', async () => {
    let resolve!: (rows: unknown[]) => void
    searchScheduleProductsMock.mockReturnValueOnce(new Promise(done => { resolve = done }))
    getGeneratedDocMock.mockResolvedValue({ ...mail, header: { contractNo: '运输合同' }, lines: [] })
    const { wrapper, click, events, contract } = await start('so')
    try {
      await contract().setValue('CT-001/100')
      await flushPromises()
      resolve([row])
      await flushPromises()
      await click()
      expect(events()?.[0]?.[0]).toMatchObject({ header: { contractNo: 'CT-001/100' }, lines: [{ filingCode: 'A 0010' }] })
    } finally { wrapper.unmount() }
  })

  it('does not mix a typed third contract with a multi-contract packing list', async () => {
    getGeneratedDocMock.mockResolvedValue({ ...mail, header, lines: [row, other] })
    const { wrapper, contract, click, events } = await start('so')
    try {
      expect(wrapper.text()).toContain('逐行合同号')
      await contract().setValue('OTHER')
      await flushPromises()
      await click()
      expect(events()).toBeUndefined()
      expect(wrapper.text()).toContain('与排单不一致')
    } finally { wrapper.unmount() }
  })

  it('requires a choice when both the original cargo and the conflicting header have matches', async () => {
    getGeneratedDocMock.mockResolvedValue({ ...mail, header, lines: [
      { contract: row.contract_no, source: { contract: other.contract_no }, product_code: row.product_code },
    ] })
    searchScheduleProductsMock.mockResolvedValue([row, { ...row, contract_no: other.contract_no }])
    const { wrapper, click, events } = await start('so')
    try {
      await click()
      expect(events()).toBeUndefined()
      expect(wrapper.text()).toContain('与排单不一致')
    } finally { wrapper.unmount() }
  })

  it('never drops an incomplete second line while excluding a truly blank truck placeholder', async () => {
    getGeneratedDocMock.mockResolvedValue({ ...mail, header, lines: [row, { contract: row.contract_no, po: '另一货品' }] })
    const { wrapper, click, events } = await start('truck')
    try {
      await click()
      expect(events()).toBeUndefined()
      expect(wrapper.text()).toContain('缺少备案货号')
      getGeneratedDocMock.mockResolvedValue({ ...mail, header, lines: [{ so: 'BK01', quantity: null, cartons: null }] })
      await wrapper.findAll('button').find(node => node.text() === '刷新')!.trigger('click')
      await flushPromises()
      await click()
      expect(events()?.[0]?.[0]).toMatchObject({ lines: [{ contract: row.contract_no, quantity: 120, cartons: 10 }] })
    } finally { wrapper.unmount() }
  })

  it('takes complete amounts from the matching schedule when DK explicitly sends nulls', async () => {
    getGeneratedDocMock.mockResolvedValue({ ...mail, header, lines: [{
      contract: row.contract_no, filingCode: 'A001', quantity: null, cartons: null, coefficient: null,
      grossWeight: null, netWeight: null, cbm: null,
    }] })
    searchScheduleProductsMock.mockResolvedValue([{ ...row, packing: 12, cbm: 2, net_weight: 16 }])
    const { wrapper, click, events } = await start('so')
    try {
      await click()
      expect(events()?.[0]?.[0]).toMatchObject({
        lines: [{ quantity: 120, cartons: 10, coefficient: 12, grossWeight: 18, netWeight: 16, cbm: 2 }],
      })
    } finally { wrapper.unmount() }
  })

  it('does not match the old booking after editing a mirrored S/O', async () => {
    getGeneratedDocMock.mockResolvedValue({ ...mail, header: { bookingNo: 'BK01', soNo: 'BK01', containerSo: 'BK01' }, lines: [] })
    searchScheduleProductsMock.mockResolvedValue([row])
    const { wrapper, click, events, contract } = await start('truck')
    try {
      expect(contract().element.value).toBe(row.contract_no)
      const booking = wrapper.findAll('label').find(label => label.text().startsWith('订舱号'))!.get('input')
      await booking.setValue('NEW')
      await flushPromises()
      await click()
      expect(events()).toBeUndefined()
      expect(searchScheduleProductsMock).toHaveBeenLastCalledWith('huaxing', expect.objectContaining({ bookings: ['NEW'] }))
      searchScheduleProductsMock.mockResolvedValue([{ ...row, so_number: 'NEW' }])
      await click()
      expect(events()?.[0]?.[0]).toMatchObject({ header: { bookingNo: 'NEW', soNo: 'NEW', containerSo: 'NEW' } })
    } finally { wrapper.unmount() }
  })

  it('does not use the warehouse fallback to bypass a manual contract change', async () => {
    getGeneratedDocMock.mockResolvedValue({ ...mail, header: { ...header, shipment_mode: 'warehouse' }, lines: [row] })
    const { wrapper, contract, click, events } = await start('truck')
    try {
      await contract().setValue('UNAVAILABLE')
      await flushPromises()
      await click()
      expect(events()).toBeUndefined()
      expect(wrapper.text()).toContain('未找到合同号 UNAVAILABLE')
    } finally { wrapper.unmount() }
  })

  it('does not treat a different suffix, partial code or conflicting PO as a match', async () => {
    getGeneratedDocMock.mockResolvedValue({ ...mail, header: { contractNo: 'CT-001', filingCode: 'A001' }, lines: [] })
    const { wrapper, click, events } = await start('truck')
    try {
      await click()
      expect(events()).toBeUndefined()
      getGeneratedDocMock.mockResolvedValue({ ...mail, header: { ...header, poNo: '00070' }, lines: [] })
      await wrapper.findAll('button').find(node => node.text() === '刷新')!.trigger('click')
      await flushPromises()
      await click()
      expect(wrapper.text()).toContain('与排单不一致')
      expect(events()).toBeUndefined()
    } finally { wrapper.unmount() }
  })

  it('discards the response of a previous site and never emits its draft in a new site', async () => {
    const { wrapper, click, events } = await start('so')
    let resolve!: (rows: unknown[]) => void
    try {
      searchScheduleProductsMock.mockReturnValueOnce(new Promise(done => { resolve = done }))
      const pending = click()
      await flushPromises()
      listGeneratedDocsMock.mockResolvedValue([])
      await wrapper.setProps({ factoryId: 'huadeng' })
      resolve([row])
      await pending
      await flushPromises()
      expect(events()).toBeUndefined()
      expect(localStorage.setItem).not.toHaveBeenCalled()
      expect(wrapper.text()).not.toContain(row.contract_no)
    } finally { wrapper.unmount() }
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
      header: { contractNo: '166636625', soNo: '48420550', brandName: '原品牌', destinationCountry: '德国', transportCompany: 'Maersk A/S' },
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

    const emitted = wrapper.emitted<[W217MailSource, (() => void)?]>(event)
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
    expect(emitted![0][0].header).toMatchObject({
      destinationCountry: '德国', transportCompany: 'Maersk A/S', originPort: '', tableName: 'Maersk A/S运输',
    })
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
      const menu = new DOMWrapper(document.getElementById(trigger.attributes('aria-controls') ?? '')!)
      await menu.findAll('[role="menuitem"]').find(option => option.text() === '中国')!.trigger('click')
    } else {
      await country.setValue('加拿大')
    }
    await importBtn!.trigger('click')
    await flushPromises()
    const corrected = event === 'import-w217' ? '中国' : '加拿大'
    const last = wrapper.emitted<[W217MailSource]>(event)!.at(-1)![0]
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

  it.each([['so', '导入柜表'], ['truck', '导入车单/散货单']] as const)('keeps %s mail pending when the import page closes during lookup', async (module, label) => {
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
      expect(getGeneratedDocMock).toHaveBeenNthCalledWith(1, 'huaxing', first.id, { mailSource: true })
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
      ? { ...second, header: { country: '中国', contractNo: 'B-001', transport: 'Maersk A/S' }, lines: [] }
      : { ...first, header: { country: '德国', transport: '另一运输公司' }, lines: [] })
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
        header: { country: '中国', transport: 'Maersk A/S' },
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
    ['so', false, '导入柜表'], ['so', true, '导入 W217 明细'], ['truck', false, '导入车单/散货单'],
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
      // Only ITEM-B is on this mail. The first unrelated SKU has PO 00007.
      expect(po.element.value).toBe('00008')
      expectSimplified()
      await wrapper.setProps({ w217Target: true })
      expect(wrapper.text()).not.toContain('订单与客户')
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
      expect(getGeneratedDocMock).toHaveBeenCalledExactlyOnceWith('huaxing', 'unrelated', { mailSource: true })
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

  it.each(['so', 'truck'] as const)('uses the current mail carrier and sailing without mixing bookings in the %s sheet', async module => {
    const doc = { id: 'carrier-mail', task_id: 'carrier-task', filename: 'booking.pdf', module, created_at: '' }
    const header = { contractNo: 'B001', originPort: '盐田', vessel: 'EVER EON', voyage: '0841-004W',
      [module === 'so' ? 'transportCompany' : 'transport']: 'Maersk A/S' }
    listGeneratedDocsMock.mockResolvedValue([doc])
    getGeneratedDocMock.mockResolvedValue({ ...doc, header, lines: [] })
    searchScheduleProductsMock.mockResolvedValue([{ contract_no: 'B001', product_code: 'C001', quantity: 5, cartons: 1 }])
    const scheduled = () => Promise.resolve({
      taskId: doc.task_id, header: { contractNo: 'B001', transport: '排期公司', transportCompany: '排期公司',
        originPort: '盐田', vessel: 'OLD SHIP', voyage: '001' },
      lines: [], totals: {},
    })
    draftLoadingSheetMock.mockImplementation(scheduled)
    draftBulkTruckSheetMock.mockImplementation(scheduled)
    const wrapper = mount(module === 'so' ? ShippingSoSchedulePanel : ShippingTruckSchedulePanel, {
      props: { factoryId: 'huaxing' }, global: { stubs: { ShippingTruckExportHistory: true } },
    })
    try {
      await flushPromises()
      const mail = wrapper.getComponent(ShippingGeneratedDocs)
      const carrier = mail.findAll('label').find(el => el.text().startsWith('运输公司'))!.get<HTMLInputElement>('input')
      expect(carrier.element.value).toBe('Maersk A/S')
      const sailingInput = (name: string) => mail.findAll('label').find(el => el.text().startsWith(name))!.get<HTMLInputElement>('input')
      expect(sailingInput('船名').element.value).toBe('EVER EON')
      expect(sailingInput('航次').element.value).toBe('0841-004W')
      for (const [company, vessel, voyage] of [
        ['Maersk A/S', 'EVER EON', '0841-004W'], ['改派车队', 'NEW SHIP', ''], ['', '', '002W'],
      ] as const) {
        if (company !== carrier.element.value) await carrier.setValue(company)
        await sailingInput('船名').setValue(vessel)
        await sailingInput('航次').setValue(voyage)
        await mail.findAll('button').find(btn => btn.text().includes(module === 'so' ? '导入柜表' : '导入车单/散货单'))!.trigger('click')
        await flushPromises()
        const sheet = wrapper.get(module === 'so' ? '[aria-label="柜货单"]' : '[aria-label="车单/散货单"]')
        const input = (name: string) => sheet.findAll('label').find(el => el.text().trim().startsWith(name))!.get<HTMLInputElement>('input')
        expect(input('运输公司').element.value).toBe(company)
        expect(input('船名').element.value).toBe(vessel)
        expect(input('航次').element.value).toBe(voyage)
        expect(sheet.text()).not.toContain('表格名称')
      }
    } finally {
      wrapper.unmount()
    }
  })

  it.each([
    ['so', 'huaxing'], ['truck', 'huaxing'], ['so', 'huakang-d'], ['truck', 'huadeng'],
  ] as const)('imports the current origin port into the %s sheet in %s, including edits and clears', async (module, factoryId) => {
    const doc = { id: 'port-mail', task_id: 'port-task', filename: 'booking.pdf', module, created_at: '' }
    const header = { contractNo: 'B001', originPort: '南沙', [module === 'so' ? 'transportCompany' : 'transport']: '新车队' }
    listGeneratedDocsMock.mockResolvedValue([doc])
    getGeneratedDocMock.mockResolvedValue({ ...doc, header, lines: [] })
    searchScheduleProductsMock.mockResolvedValue([{ contract_no: 'B001', product_code: 'C001', quantity: 5, cartons: 1 }])
    const scheduled = async () => ({
      taskId: doc.task_id, header: { contractNo: 'B001', originPort: '盐田' }, lines: [], totals: {},
    })
    draftLoadingSheetMock.mockImplementation(scheduled)
    draftBulkTruckSheetMock.mockImplementation(scheduled)
    const wrapper = mount(module === 'so' ? ShippingSoSchedulePanel : ShippingTruckSchedulePanel, {
      props: { factoryId }, global: { stubs: { ShippingTruckExportHistory: true } },
    })
    try {
      await flushPromises()
      const mail = wrapper.getComponent(ShippingGeneratedDocs)
      expect(mail.getComponent(ShippingOriginPortInput).props('factoryId')).toBe(factoryId)
      const port = mail.get<HTMLInputElement>('input[aria-label="出港口"]')
      expect(port.element.value).toBe('南沙')
      const button = mail.findAll('button').find(btn => btn.text().includes(module === 'so' ? '导入柜表' : '导入车单/散货单'))!
      for (const value of ['南沙', '东莞冠宏仓', '']) {
        if (value !== port.element.value) await port.setValue(value)
        await button.trigger('click')
        await flushPromises()
        const sheet = wrapper.get(module === 'so' ? '[aria-label="柜货单"]' : '[aria-label="车单/散货单"]')
        if (module === 'so') expect(sheet.getComponent(ShippingOriginPortInput).props('factoryId')).toBe(factoryId)
        const input = sheet.get<HTMLInputElement>(module === 'so' ? 'input[aria-label="出港口"]' : 'input[aria-label="交仓地址"]')
        expect(input.element.value).toBe(value)
        await input.setValue('黄埔')
        expect(input.element.value).toBe('黄埔')
        expect(port.element.value).toBe(value)
      }
    } finally {
      wrapper.unmount()
    }
  })

  it.each(['so', 'truck'] as const)('%s keeps detailed address optional and scoped to the selected mail', async module => {
    const saved = new Map<string, string>()
    vi.stubGlobal('localStorage', {
      getItem: (key: string) => saved.get(key) ?? null,
      setItem: (key: string, text: string) => saved.set(key, text),
    })
    const detail = 'MCT（海星港口），位于深圳蛇口'
    const docs = ['mct', 'plain'].map(id => ({
      id, task_id: id, filename: id + '.pdf', module: module === 'so' ? 'so_dk' : 'truck_bulk', created_at: '',
      origin_port_detail: id === 'mct' ? detail : '',
    }))
    const edited = '蛇口码头 2 号闸'
    const addressList = () => JSON.parse([...saved.entries()].find(([key]) => key.endsWith(':originPortDetail'))![1]).added
    const address = module === 'so' ? '出港口' : '交仓地址'
    listGeneratedDocsMock.mockResolvedValue(docs)
    getGeneratedDocMock.mockImplementation(async (_factory, id) => ({
      ...docs.find(doc => doc.id === id),
      header: { contractNo: 'B001', originPort: '蛇口', warehouseAddress: '蛇口',
        originPortDetail: id === 'mct' ? detail : '', transport: '船公司' },
      lines: [],
    }))
    searchScheduleProductsMock.mockResolvedValue([{ contract_no: 'B001', product_code: 'C001', quantity: 5, cartons: 1 }])
    const scheduled = async (_factory: string, taskId: string) => ({
      taskId, header: { contractNo: 'B001', originPort: '盐田' }, lines: [], totals: {},
    })
    draftLoadingSheetMock.mockImplementation(scheduled)
    draftBulkTruckSheetMock.mockImplementation(scheduled)
    const wrapper = mount(module === 'so' ? ShippingSoSchedulePanel : ShippingTruckSchedulePanel, {
      props: { factoryId: 'huaxing' }, global: { stubs: { ShippingTruckExportHistory: true } },
    })
    try {
      await flushPromises()
      const mail = wrapper.getComponent(ShippingGeneratedDocs)
      const toggle = mail.findAll('button').find(b => b.text() === '详细地址')!
      expect(mail.get<HTMLInputElement>('input[aria-label="出港口"]').element.value).toBe('蛇口')
      expect(addressList()).toEqual([detail])
      await toggle.trigger('click')
      const editor = mail.get<HTMLTextAreaElement>('textarea[aria-label="出港口详细地址"]')
      expect(editor.element.value).toBe(detail)
      await editor.setValue(edited)
      await mail.findAll('button').find(b => b.text().includes(module === 'so' ? '导入柜表' : '导入车单/散货单'))!.trigger('click')
      await flushPromises()
      const sheet = wrapper.get(module === 'so' ? '[aria-label="柜货单"]' : '[aria-label="车单/散货单"]')
      const button = sheet.findAll('button').find(b => b.text() === '详细地址')!
      expect(button.attributes('aria-pressed')).toBe('true')
      const sheetAddress = () => sheet.get<HTMLTextAreaElement>('textarea[aria-label$="详细地址"]')
      expect(sheetAddress().element.value).toBe(edited)
      expect(sheet.find('button[aria-label="选择详细地址"]').exists()).toBe(true)
      await sheetAddress().setValue('手改交接点')
      await button.trigger('click')
      const input = sheet.get<HTMLInputElement>('input[aria-label="' + address + '"]')
      expect(input.element.value).toBe('蛇口')
      await button.trigger('click')
      expect(sheetAddress().element.value).toBe('手改交接点')
      expect(addressList()).toEqual([detail])
      if (module === 'so') {
        const booking = sheet.findAll('label').find(label => label.text().startsWith('订仓号'))!
        await booking.get('input').setValue('OTHER-BOOKING')
        expect(button.attributes('aria-pressed')).toBe('false')
        await button.trigger('click')
        expect(sheetAddress().element.value).toBe('')
      }
      const reference = mail.findAll('label').find(label => label.text().startsWith('订舱号'))!
      await reference.get('input').setValue('NEW-BOOKING')
      expect(toggle.attributes('aria-pressed')).toBe('false')
      await toggle.trigger('click')
      expect(mail.get<HTMLTextAreaElement>('textarea[aria-label="出港口详细地址"]').element.value).toBe('')
      await mail.findAll('button').find(b => b.text().includes('plain.pdf'))!.trigger('click')
      await flushPromises()
      expect(mail.get<HTMLInputElement>('input[aria-label="出港口"]').element.value).toBe('蛇口')
      await mail.findAll('button').find(b => b.text() === '详细地址')!.trigger('click')
      const manual = mail.get<HTMLTextAreaElement>('textarea[aria-label="出港口详细地址"]')
      expect(manual.element.value).toBe('')
      expect(manual.element.placeholder).toBe('蛇口')
      expect(mail.text()).toContain('邮件未提供详细地址，可手填或下拉选择')
      await manual.setValue('新地址')
      expect(manual.element.value).toBe('新地址')
      expect(mail.text()).not.toContain('邮件未提供详细地址')
      expect(addressList()).toEqual([detail])
    } finally { wrapper.unmount() }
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
    expect(poLabels).toHaveLength(1)
    const cabinetPoInput = wrapper.get<HTMLInputElement>('input[aria-label="第1行客PO"]')
    expect(cabinetPoInput.element.placeholder).toBe('SCAN7446698')
    expect(cabinetPoInput.element.value).toBe('SCAN7446698')
    expect(wrapper.get<HTMLInputElement>('input[aria-label="第1行品牌"]').element.value).toBe('三轮车品牌')
    wrapper.unmount()
  })

  it('keeps each imported cabinet SO separate from the booking and header number', async () => {
    const wrapper = mount(ShippingSoSchedulePanel, {
      props: { factoryId: 'huaxing' }, global: { stubs: { ShippingGeneratedDocs: true } },
    })
    try {
      wrapper.getComponent(ShippingGeneratedDocs).vm.$emit('import-cabinet', {
        filename: 'demo.xlsx', pickedSchedule: true, taskId: '', header: { soNo: 'MAIL', bookingNo: 'BK' },
        lines: [{ so: '001/A' }, { so_number: '002' }, { source: { so: '003' } }],
      })
      await flushPromises()
      const values = wrapper.findAll<HTMLInputElement>('input[aria-label$="行SO"]').map(input => input.element.value)
      expect(values).toEqual(['001/A', '002', '003'])
    } finally { wrapper.unmount() }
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
      const input = (label: string) => row.get<HTMLInputElement>(`input[aria-label="第1行${label}"]`)
      const weightChoice = 'select[aria-label="第1行选择每箱毛重和净重"]'
      await input('工厂备案货号').setValue('DUAL-RATE')
      await flushPromises()

      await row.get(weightChoice).setValue('0')
      expect(input('单箱毛重').element.value).toBe('1.06')
      expect(input('单箱净重').element.value).toBe('0.64')
      expect(row.find(weightChoice).exists()).toBe(false)

      await input('单箱净重').setValue('')
      expect(row.get(weightChoice).findAll('option')).toHaveLength(3)
      expect(input('单箱毛重').element.value).toBe('1.06')
      await input('单箱净重').setValue('0')
      expect(row.find(weightChoice).exists()).toBe(false)

      await input('单箱毛重').setValue('')
      expect(row.get(weightChoice).findAll('option')).toHaveLength(3)
      expect(input('单箱净重').element.value).toBe('0')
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
    const truckFilename = '客户专用车货单.xls'
    exportBulkTruckSheetMock.mockResolvedValue({ filename: truckFilename })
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
        country: '英国', poNo: 'CD5709769925', transport: '建联派', originPort: '盐田', warehouseNo: '0008',
        consignee: '邮件收货商', arrivalCutoff: '2026-07-18T12:00', cutoff: '2026-07-16T18:00',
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
    })

    await flushPromises()

    const mail = wrapper.getComponent(ShippingGeneratedDocs)
    const headerInput = (panel: Pick<typeof wrapper, 'findAll'>, label: string) =>
      panel.findAll('label').find((item) => item.text().trim().startsWith(label))!.get<HTMLInputElement>('input')
    const mailLabels = mail.findAll('label').map(label => label.text().trim())
    for (const removed of ['表格名称', '车头注明（车次）', '成交方式', '收货商', '备案货号', '箱唛（PO）', '到货截止日期', '截单日期']) {
      expect(mailLabels.some(label => label.startsWith(removed))).toBe(false)
    }
    for (const kept of ['发货商', '合同号', '订舱号', '出口国家', '品牌', '发车日期', '运输公司', '出港口']) {
      expect(mailLabels.some(label => label.startsWith(kept)), kept).toBe(true)
    }
    expect(mail.findAll('button').some(button => button.text().trim() === '下载')).toBe(false)
    expect(mail.text()).not.toContain('打开详情信息')
    expect(mail.text()).not.toContain('导出邮件')
    expect(mail.findAll('button').filter(button => button.text() === '删除')).toHaveLength(1)
    await headerInput(mail, '运输公司').setValue('我的公司')
    await headerInput(mail, '出港口').setValue('东莞冠宏仓')

    const importBtn = wrapper.findAll('button').find((btn) => btn.text().includes('导入车单/散货单'))
    expect(importBtn).toBeTruthy()
    await importBtn!.trigger('click')
    await flushPromises()

    const truck = wrapper.getComponent(ShippingBulkTruckSheetPanel)
    expect(truck.findAll('label').some(label => label.text().trim() === '备注')).toBe(false)
    expect(truck.get<HTMLInputElement>('[aria-label="第1行备注"]').element.value).toBe('原出货备注')
    expect(headerInput(truck, '运输公司').element.value).toBe('我的公司')
    expect(truck.text()).not.toContain('表格名称')
    const headerCountry = truck.get<HTMLInputElement>('input[aria-label="出口国家"]')
    const rowCountry = truck.get<HTMLInputElement>('input[aria-label="第1行出口国家"]')
    expect(headerCountry.element.value).toBe('英国')
    expect(rowCountry.element.value).toBe('英国')
    await mail.get('input[aria-label="出口国家"]').setValue('日本')
    await importBtn!.trigger('click')
    await flushPromises()
    expect(headerCountry.element.value).toBe('日本')
    // Importing verified schedule rows rebuilds the table with fresh row IDs.
    expect(truck.get<HTMLInputElement>('input[aria-label="第1行出口国家"]').element.value).toBe('日本')
    expect(headerInput(truck, '交仓名称').element.value).toBe('0008')
    expect(headerInput(truck, '交仓地址').element.value).toBe('东莞冠宏仓')
    const truckType = truck.findAll('label').find(item => item.text().trim().startsWith('车型（吨数）'))!.get('select')
    expect(truckType.findAll('option').map(option => option.text())).toEqual(['3吨', '5吨', '8吨', '10吨', '12吨', '15吨'])
    await truckType.setValue('5T')
    await truck.get('[aria-label="车单资料"] input[type="date"]').setValue('2026-07-17')
    expect(headerInput(truck, '出货日期').element.value).toBe('2026-07-17')

    expect(headerInput(truck, 'SO号码').element.value).toBe('COSU9508290536')

    const rowInputs = wrapper.findAll('tbody tr:first-child input').map((input) => (input.element as HTMLInputElement).value)
    expect(rowInputs).toContain('EWB26101')
    expect(rowInputs).toContain('CD5709769925')
    expect(rowInputs).toContain('KW-9508290536')
    expect(rowInputs).toContain('家居厨房用品')
    expect(rowInputs).toContain('1200')
    expect(rowInputs).toContain('日本')
    expect(rowInputs).toContain('CARGO SERVICES')

    const headers = truck.findAll('thead th').map(th => th.find('button').exists() ? th.attributes('aria-label') : th.text())
    expect(headers).toEqual(['序号', '客名/洋行', '合同', '客PO', '工厂备案货号', '出货申报货号', '货物名称',
      '数量', '装箱数', '箱数', '板货', '总毛重', '总净重', '总体积', '目的国', '外箱尺寸（cm）',
      '单箱毛重', '单箱净重', '单箱体积', '品牌', '备注', 'SO', '插入空行', ''])
    expect(truck.findAll('thead tr')).toHaveLength(1)
    const row = wrapper.get('tbody tr')
    expect(row.findAll('td')).toHaveLength(headers.length)
    const spacer = row.get('button[aria-label="第 1 行下方的空白行"]')
    await spacer.trigger('click')
    expect(row.element.nextElementSibling?.getAttribute('aria-label')).toBe('空白分隔行')
    await spacer.trigger('click')
    const input = (label: string) => row.findAll('td')[headers.indexOf(label)]!.get<HTMLInputElement>('input')
    const wholeMeasures = () => ['箱数', '总毛重', '总净重'].map((label) => input(label).element.value)
    expect(wholeMeasures()).toEqual(['46', '3036', '2956'])
    await input('单箱毛重').setValue('66.25')
    expect(input('数量').element.value).toBe('1200')
    expect(wholeMeasures()).toEqual(['46', '3048', '2956'])
    const cartons = row.get<HTMLInputElement>('input[aria-label="第1行箱数"]')
    expect(cartons.element.readOnly).toBe(false)
    await cartons.setValue('')
    expect(wholeMeasures()).toEqual(['', '', ''])
    const cbm = row.get<HTMLInputElement>('input[aria-label="第1行总体积"]')
    expect(cbm.element.placeholder).toBe('')
    await cartons.setValue('47.5')
    expect(wholeMeasures()).toEqual(['48', '3180', '3084'])
    const totalCells = wrapper.get('tbody tr:last-child').findAll<HTMLTableCellElement>('td')
    expect(totalCells.reduce((count, cell) => count + cell.element.colSpan, 0)).toBe(headers.length)
    expect(totalCells.slice(2, 9).map((cell) => cell.text())).toEqual(['1248', '', '48', '0', '3180', '3084', '4.30'])
    await cbm.setValue('5.123')
    expect(totalCells[8]!.text()).toBe('5.12')
    await input('板货').setValue('2')

    const brandField = truck.getComponent(ShippingBrandField)
    expect(brandField.get('input').element.value).toBe('CARGO SERVICES')
    const brandTrigger = brandField.get('button[aria-label="选择品牌"]')
    const pickBrand = async (name: string) => {
      await brandTrigger.trigger('keydown', { key: 'Enter' })
      await flushPromises()
      expect(brandTrigger.attributes('aria-expanded')).toBe('true')
      const menu = new DOMWrapper(document.getElementById(brandTrigger.attributes('aria-controls') ?? '')!)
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
    const tradingHouseMenu = new DOMWrapper(document.getElementById(tradingHouseTrigger.attributes('aria-controls') ?? '')!)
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
      const trigger = truck.get<HTMLButtonElement>(`button[aria-label="${label}"]`)
      trigger.element.focus()
      await trigger.trigger('keydown', { key: 'ArrowDown' })
      await flushPromises()
      const option = await vi.waitFor(() => {
        const menu = document.getElementById(trigger.attributes('aria-controls') ?? '')
        const china = Array.from(menu?.querySelectorAll('[role="menuitem"]') ?? [])
          .find(item => item.textContent?.trim() === '中国')
        expect(china).toBeDefined()
        return china!
      })
      await new DOMWrapper(option).trigger('click')
    }
    await pickCountry('选择出口国家')
    expect(headerCountry.element.value).toBe('中国')
    expect(input('目的国').element.value).toBe('中国')
    await headerCountry.setValue('英国')
    expect(input('目的国').element.value).toBe('英国')
    await pickCountry('第1行选择出口国家')
    expect(headerCountry.element.value).toBe('英国')
    expect(input('目的国').element.value).toBe('中国')

    expect(truck.findAll('label').some(label => label.text().trim().startsWith('货类'))).toBe(false)
    await headerInput(truck, '文件名').setValue('客户专用车货单')
    const save = vi.spyOn(shippingDownloads, 'saveShippingDownload')
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
    listGeneratedDocsMock.mockClear()
    try {
      await wrapper.findAll('button').find(button => button.text() === '生成柜货单')!.trigger('click')
      await flushPromises()
      expect(exportBulkTruckSheetMock).toHaveBeenCalledWith('huaxing', expect.objectContaining({
        header: expect.objectContaining({
          tableName: manualTitle, tableNameEdited: true, transport: '我的公司', originPort: '东莞冠宏仓',
          cargoType: '散货', filenameOverride: '客户专用车货单', country: '英国',
          warehouseNo: '0008', warehouseName: '0008', warehouseAddress: '东莞冠宏仓', bookingNo: 'COSU9508290536',
          truckType: '5T', sheetDate: '2026-07-17', consignee: '邮件收货商',
          cutoff: '2026-07-16T18:00', arrivalCutoff: '2026-07-18T12:00',
          brandName: 'EDU', brandNote: 'EDU', tradingHouse: '自定义洋行', vehicle: 'D218', tradeTerm: 'EXW',
        }),
        lines: [expect.objectContaining({ quantity: 1248, cartons: 48, grossWeight: 3180, netWeight: 3084, cbm: expect.closeTo(48 * (4.125 / 46), 10), cbmOverride: 5.123, boards: '2', brand: '行内品牌', tradingHouse: '自定义洋行', country: '中国', remark: '原出货备注' })],
      }))
      expect(save).not.toHaveBeenCalled()
      expect(click).not.toHaveBeenCalled()
      expect(truck.find('a[download]').exists()).toBe(false)
      expect(URL.createObjectURL).not.toHaveBeenCalled()
      expect(truck.text()).toContain('已生成 ' + truckFilename)
      expect(listGeneratedDocsMock).toHaveBeenCalledWith('huaxing', 'truck_export')
      window.dispatchEvent(new Event('auth-session-boundary-changed'))
      await flushPromises()
      expect(truck.find('a[download]').exists()).toBe(false)
      expect(truck.text()).not.toContain('已生成 ' + truckFilename)
    } finally {
      click.mockRestore()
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
      expect(saveFile).toHaveBeenCalledWith(blob, filename, 'truck', 'huaxing', expect.any(Function))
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

  it.each(['loading', 'truck'])('copies one %s file or the checked batch and allows retry', async kind => {
    const records = ['1', '2', '3'].map(id => ({
      id, filename: `示例${id}.xlsx`, number: `D${id}`, sheetDate: '2026-12-23',
      createdAt: '2026-12-23T10:00:00', created_at: '2026-12-23T10:00:00', totals: {},
    }))
    const cabinet = kind === 'loading'
    const list = cabinet ? listLoadingSheetsMock : listGeneratedDocsMock
    list.mockResolvedValueOnce(records)
    const props = { factoryId: 'huaxing' }
    const wrapper = cabinet ? mount(ShippingLoadingSheetPanel, { props }) : mount(ShippingTruckExportHistory, { props })
    try {
      await flushPromises()
      const batch = () => wrapper.findAll('button').find(button => button.text().startsWith('复制文档'))!
      const single = wrapper.get('button[aria-label="复制文档 示例2.xlsx"]')
      expect(batch().attributes('disabled')).toBeDefined()
      for (const id of ['1', '3']) await wrapper.get(`input[aria-label="选择 示例${id}.xlsx"]`).setValue(true)
      expect(batch().text()).toContain('(2)')
      let resolve!: (count: number) => void
      copyShippingDocumentsMock.mockReset().mockImplementationOnce(() => new Promise<number>(done => { resolve = done }))
      await single.trigger('click')
      expect(copyShippingDocumentsMock).toHaveBeenCalledWith('huaxing', kind, ['2'])
      expect(batch().attributes('disabled')).toBeDefined()
      expect(single.attributes('disabled')).toBeDefined()
      resolve(1)
      await flushPromises()
      expect(wrapper.text()).toContain('已复制 1 份 Excel')
      copyShippingDocumentsMock.mockRejectedValueOnce(new Error('剪贴板忙')).mockResolvedValueOnce(2)
      await batch().trigger('click')
      await flushPromises()
      expect(copyShippingDocumentsMock).toHaveBeenLastCalledWith('huaxing', kind, ['1', '3'])
      expect(wrapper.text()).toContain('复制失败')
      expect(batch().attributes('disabled')).toBeUndefined()
      await batch().trigger('click')
      await flushPromises()
      expect(wrapper.text()).toContain('已复制 2 份 Excel')
      expect(wrapper.text()).toContain('Ctrl+V')
      await wrapper.get(`input[aria-label="${cabinet ? '全选已导出柜货单' : '全选已生成车表'}"]`).setValue(true)
      expect(batch().text()).toContain('(3)')
      if (cabinet) await wrapper.get('input[aria-label="搜索备案货号或文件名"]').setValue('示例2')
      const ids = cabinet ? ['2'] : ['1', '2', '3']
      copyShippingDocumentsMock.mockResolvedValueOnce(ids.length)
      await batch().trigger('click')
      await flushPromises()
      expect(copyShippingDocumentsMock).toHaveBeenLastCalledWith('huaxing', kind, ids)
    } finally {
      wrapper.unmount()
    }
  })

  it('operates on the selected cabinet export with visible feedback for row actions', async () => {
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
    expect(row.findAll('td:last-child button').map(button => button.text().trim())).toEqual(['导入', '下载', '打开', '改名', '复制', '异常'])
    const filename = action(record.filename)

    // Read marks may fail in a browser that restricts storage writes.
    setItem.mockImplementation(() => { throw new DOMException('Storage unavailable', 'SecurityError') })
    await action('下载').trigger('click')
    expect(row.element.nextElementSibling?.textContent).toContain('正在下载')
    const browserDownload = row.element.nextElementSibling?.querySelector('a[download]')
    expect(browserDownload?.getAttribute('href')).toContain(`/shipping/loading-sheets/${record.id}/download?factory_id=huaxing`)
    expect(browserDownload?.getAttribute('target')).toBe('_blank')
    await filename.trigger('click')
    expect(getLoadingSheetMock).not.toHaveBeenCalled()
    resolveDownload({ blob: new Blob(['xls-bytes'], { type: 'application/vnd.ms-excel' }), filename: 'DK盐田W3柜.xls' })
    await flushPromises()
    expect(downloadLoadingSheetMock).toHaveBeenLastCalledWith('huaxing', record.id)
    expect(row.element.nextElementSibling?.textContent).toContain('已开始下载 华兴-DK盐田W3柜.xls')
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
    expect(wrapper.get<HTMLInputElement>('input[aria-label="第1行总毛重"]').element.value).toBe('24')
    expect(wrapper.get<HTMLInputElement>('input[aria-label="第1行总净重"]').element.value).toBe('0')
    expect(wrapper.get<HTMLInputElement>('[aria-label="第1行品牌"]').element.value).toBe('原品牌')
    expect(document.activeElement).toBe(wrapper.get('h2').element)

    await filename.trigger('click')
    await flushPromises()
    const body = new DOMWrapper(document.body)
    const details = body.get('[role="dialog"]')
    expect(details.text()).toContain('柜货单详情')
    expect(details.text()).toContain(record.number)
    expect(getLoadingSheetMock).toHaveBeenLastCalledWith('huaxing', record.id)
    await details.get('button[aria-label="关闭"]').trigger('click')
    await vi.waitFor(() => expect(document.activeElement).toBe(filename.element))

    const viewSelected = wrapper.findAll('button').find(button => button.text() === '查看文件')!
    expect(viewSelected.attributes('disabled')).toBeDefined()
    await row.get('input[type="checkbox"]').setValue(true)
    await viewSelected.trigger('click')
    await flushPromises()
    expect(body.get('[role="dialog"]').text()).toContain('柜货单详情')
    expect(getLoadingSheetMock).toHaveBeenLastCalledWith('huaxing', record.id)
    await body.get('[role="dialog"] button[aria-label="关闭"]').trigger('click')
    await vi.waitFor(() => expect(document.activeElement).toBe(viewSelected.element))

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

  it('restores valid truck groups but keeps conflicting history cells individually editable', async () => {
    listGeneratedDocsMock.mockResolvedValue([])
    exportBulkTruckSheetMock.mockResolvedValue({ blob: new Blob(), filename: '车单.xlsx' })
    const sharedCells = { country: 'c', so: 's', remark: 'r' }
    getGeneratedDocMock.mockResolvedValueOnce({
      header: { country: '英国', bookingNo: '旧SO' }, task_id: '', filename: '车单.xlsx',
      lines: [
        { filingCode: 'A', country: '德国', so: '001', remark: '先装', sharedCells },
        { filingCode: 'B', country: '德国', so: '', remark: '后装', sharedCells },
      ],
    })
    const wrapper = mount(ShippingBulkTruckSheetPanel, { props: { factoryId: 'huaxing' } })
    try {
      wrapper.getComponent(ShippingTruckExportHistory).vm.$emit('import-doc', 'merged')
      await flushPromises()
      const input = (label: string) => wrapper.get<HTMLInputElement>(`input[aria-label="${label}"]`)
      expect(wrapper.get('td[rowspan="2"]').text()).toContain('第1–2行共用')
      expect(input('第1行出口国家').element.value).toBe('德国')
      expect(wrapper.find('input[aria-label="第2行出口国家"]').exists()).toBe(false)
      await input('第1行备注').setValue('修改')
      await input('第1行SO').setValue('003')
      expect(input('第2行SO').element.value).toBe('')
      expect(input('第2行备注').element.value).toBe('后装')
      await wrapper.findAll('button').find(button => button.text() === '生成柜货单')!.trigger('click')
      await flushPromises()
      const second = exportBulkTruckSheetMock.mock.calls.at(-1)![1].lines[1]
      expect(second).toMatchObject({ so: '', soEdited: true, remark: '后装' })
      expect(second.sharedCells).toEqual({ country: 'c' })
    } finally {
      wrapper.unmount()
    }
  })

  it('keeps truck history import and gives the newest selected record priority', async () => {
    vi.stubGlobal('localStorage', { getItem: vi.fn().mockReturnValue(null), setItem: vi.fn() })
    listGeneratedDocsMock.mockResolvedValue([])
    const header = {
      tableName: '原车次', country: '中国', brandName: '表头品牌', remark: '旧整车备注',
      originPort: '盐田', warehouseNo: '03', warehouseName: '', warehouseAddress: '',
    }
    const line = { id: 'original', filingCode: 'DUAL-RATE', cartons: 3, grossWeight: 24, netWeight: 0,
      grossPerCarton: 8, netPerCarton: 0, brand: '原品牌' }
    const history = { task_id: '', header, filename: '原车货单.xls', lines: [
      { ...line, remark: '首行原备注' }, { ...line, id: 'second', brand: '', remark: '第二行原备注' },
    ] }
    let finishHistory!: (value: typeof history) => void
    getGeneratedDocMock.mockResolvedValueOnce(history).mockReturnValueOnce(new Promise(resolve => { finishHistory = resolve }))
      .mockResolvedValueOnce({ ...history, filename: '最新车货单.xls', header: {
        ...header, brandName: '最新表头品牌', warehouseName: '指定仓库', warehouseAddress: '交仓新址',
      }, lines: [
        { ...line, brand: '最新品牌', grossPerCarton: 2, grossWeight: 6, remark: '先装 / 旧整车备注' }, { ...line, id: 'second', brand: '' },
      ] })
    const wrapper = mount(ShippingBulkTruckSheetPanel, { props: { factoryId: 'huaxing', showSchedulePicker: false } })
    try {
      expect(wrapper.text()).not.toContain('导入已导出文件')
      const list = wrapper.getComponent(ShippingTruckExportHistory)
      list.vm.$emit('import-doc', 'history-1')
      await flushPromises()
      const handover = (label: string) => wrapper.findAll('label').find(item => item.text() === label)!.get('input').element.value
      expect(handover('交仓名称')).toBe('03号仓')
      expect(handover('交仓地址')).toBe('')
      expect(wrapper.get<HTMLInputElement>('[aria-label="第1行品牌"]').element.value).toBe('原品牌')
      const remark = (row: number) => wrapper.get<HTMLInputElement>(`input[aria-label="第${row}行备注"]`)
      expect(remark(1).element.value).toBe('旧整车备注 / 首行原备注')
      expect(remark(2).element.value).toBe('第二行原备注')
      await remark(1).setValue('')
      expect(remark(1).element.value).toBe('')
      expect(remark(2).element.value).toBe('第二行原备注')
      expect(wrapper.get<HTMLInputElement>('[aria-label="第2行品牌"]').element.value).toBe('')
      expect(wrapper.findAll<HTMLInputElement>('td input[readonly][type="number"]').slice(0, 2).map(input => input.element.value)).toEqual(['24', '0'])

      list.vm.$emit('import-doc', 'history-2')
      list.vm.$emit('import-doc', 'history-3')
      await flushPromises()
      finishHistory(history)
      await flushPromises()
      expect(getGeneratedDocMock).toHaveBeenLastCalledWith('huaxing', 'history-3')
      expect(handover('交仓名称')).toBe('指定仓库')
      expect(handover('交仓地址')).toBe('交仓新址')
      expect(wrapper.get<HTMLInputElement>('[aria-label="第1行品牌"]').element.value).toBe('最新品牌')
      expect(remark(1).element.value).toBe('先装 / 旧整车备注')
      expect(remark(2).element.value).toBe('')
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
      expect(wrapper.get<HTMLInputElement>('input[placeholder="自己填写"]').element.value).toBe('')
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

  it('shows the saved name on a new DK draft and distinguishes editing from clearing it', async () => {
    vi.stubGlobal('localStorage', {
      getItem: vi.fn((key: string) => key === 'shipping-supplement-last-source:huaxing' ? 'dk:source' : null),
      setItem: vi.fn(),
    })
    const doc = { id: 'advice', task_id: 'dk-task', filename: '之前的名字.xlsx', filename_override: '之前的名字', created_at: '' }
    listLoadingSheetsMock.mockResolvedValueOnce([{ id: 'source', filename: 'DK.xls' }])
    listGeneratedDocsMock.mockResolvedValueOnce([doc])
      .mockResolvedValueOnce([{ ...doc, filename: '新文件.xlsx', filename_override: '新文件' }])
      .mockResolvedValueOnce([{ ...doc, filename: 'PLAYMATES-USA-SZPM39654400.xlsx', filename_override: '' }])
    getLoadingSheetMock.mockResolvedValueOnce({
      task_id: 'dk-task',
      header: { brandNote: '彩星玩具', destinationCountry: '美国', soNo: 'DK-SO', bookingNo: 'SZPM39654400', transportCompany: 'HMM' },
      lines: [{ filingCode: 'A1', contract: 'C1', cartonMark: 'P1' }],
    })
    draftSupplementSheetMock.mockResolvedValueOnce({ taskId: 'dk-task', header: { receipt: '' }, lines: [], totals: {} })
    const blob = new Blob(['xlsx'])
    exportSupplementSheetMock.mockResolvedValueOnce({ blob, filename: '新文件.xlsx' })
      .mockResolvedValueOnce({ blob, filename: 'PLAYMATES-USA-SZPM39654400.xlsx' })
    const save = vi.spyOn(shippingDownloads, 'downloadBlob').mockResolvedValue('已下载')
    const wrapper = mount(ShippingSupplementPanel, { props: { factoryId: 'huaxing', canRename: true } })
    try {
      await flushPromises()
      const name = wrapper.get<HTMLInputElement>('input[placeholder*="自动命名"]')
      expect(name.element.value).toBe('之前的名字')
      for (const value of ['新文件', '']) {
        await name.setValue(value)
        await wrapper.findAll('button').find(b => b.text() === '导出补料单')!.trigger('click')
        await flushPromises()
        expect(exportSupplementSheetMock.mock.lastCall![1].header.filenameOverride).toBe(value)
        expect(name.element.value).toBe(value)
      }
      const exported = exportSupplementSheetMock.mock.lastCall![1]
      expect(exported.header).toMatchObject({
        brandName: '彩星玩具', customerMarket: '美国', portOfDischarge: '美国',
        bookingNo: 'SZPM39654400', sourceSoNo: 'DK-SO',
      })
      expect(exported.lines[0].booking).toBe('DK-SO')
      expect(save).toHaveBeenLastCalledWith(blob, 'PLAYMATES-USA-SZPM39654400.xlsx', 'supplement', 'huaxing', expect.any(Function))
    } finally {
      wrapper.unmount()
      save.mockRestore()
    }
  })

  it('keeps existing factory assignments without mounting the factory picker on a supplement', async () => {
    const doc = { id: 'supp-factory', task_id: 'task-factory', module: 'supplement', filename: 'A01.xlsx', created_at: '' }
    const assigned = { actualFactoryId: 'factory-a', factoryVersion: 2, factorySnapshot: { chinese: '甲厂' } }
    listGeneratedDocsMock.mockResolvedValueOnce([doc]).mockResolvedValueOnce([doc])
    getGeneratedDocMock.mockResolvedValueOnce({
      ...doc, header: {}, lines: [{ itemNo: 'A01', ...assigned }, { itemNo: 'A02' }],
    })
    exportSupplementSheetMock.mockResolvedValueOnce({ blob: new Blob(['xlsx']), filename: doc.filename })
    const save = vi.spyOn(shippingDownloads, 'downloadBlob').mockResolvedValue('已下载')
    const wrapper = mount(ShippingSupplementPanel, {
      props: { factoryId: 'huaxing' },
      global: { stubs: { ShippingCargoFactories: true } },
    })
    try {
      await flushPromises()
      await wrapper.findAll('button').find(button => button.text() === '导入')!.trigger('click')
      await flushPromises()
      expect(wrapper.findAll('button[aria-label="删除明细"]')).toHaveLength(2)
      expect(wrapper.findComponent({ name: 'ShippingCargoFactories' }).exists()).toBe(false)
      await wrapper.findAll('button').find(button => button.text() === '导出补料单')!.trigger('click')
      await flushPromises()
      const { lines } = exportSupplementSheetMock.mock.lastCall![1]
      expect(lines[0]).toMatchObject({ itemNo: 'A01', ...assigned })
      expect(lines[1]).not.toHaveProperty('actualFactoryId')
    } finally {
      wrapper.unmount()
      save.mockRestore()
    }
  })

  it('renames only the selected supplement, keeping the hand-entered receipt and updated export name', async () => {
    vi.stubGlobal('localStorage', { getItem: vi.fn().mockReturnValue(null), setItem: vi.fn() })
    const doc = { id: 'supp-one', task_id: 'task-one', module: 'supplement', filename: 'A01.xlsx', created_at: '' }
    const other = { ...doc, id: 'supp-two', task_id: 'task-two' }
    const filename = '客户补料 12.17.xlsx'
    const blob = new Blob(['workbook'])
    listGeneratedDocsMock.mockResolvedValueOnce([doc, other]).mockResolvedValueOnce([{ ...doc, filename, filename_override: '客户补料 12.17' }, other])
    getGeneratedDocMock.mockResolvedValueOnce({ ...doc, header: { receipt: '原收货地' }, lines: [] })
    updateGeneratedDocHeaderMock.mockRejectedValueOnce(new Error('文件名包含不允许的字符。'))
      .mockResolvedValueOnce({ updated: true, filename })
    downloadGeneratedDocAttachmentMock.mockResolvedValueOnce({ blob, filename })
    exportSupplementSheetMock.mockResolvedValueOnce({ blob, filename: '' })
    const save = vi.spyOn(shippingDownloads, 'downloadBlob').mockResolvedValue('已下载')
    const wrapper = mount(ShippingSupplementPanel, { props: { factoryId: 'huaxing', canRename: false }, attachTo: document.body })
    const button = (label: string) => wrapper.findAll('button').find(item => item.text() === label)!
    try {
      await flushPromises()
      expect(button('改名')).toBeUndefined()
      await wrapper.setProps({ canRename: true })
      await button('导入').trigger('click')
      await flushPromises()
      const receipt = wrapper.get<HTMLInputElement>('input[placeholder="自己填写"]')
      expect(receipt.element.value).toBe('原收货地')
      await receipt.setValue('盐田')
      await button('改名').trigger('click')
      await flushPromises()
      const dialog = new DOMWrapper(document.body).get('[role="dialog"]')
      const input = dialog.get<HTMLInputElement>('input')
      expect(input.element.value).toBe('A01.xlsx')
      await input.setValue('客户/补料')
      await dialog.get('form').trigger('submit')
      await flushPromises()
      expect(dialog.get('[role="alert"]').text()).toContain('不允许')
      expect(wrapper.findAll('input[aria-label="选择 A01.xlsx"]')).toHaveLength(2)
      await input.setValue('客户补料 12.17')
      await dialog.get('form').trigger('submit')
      await flushPromises()
      expect(updateGeneratedDocHeaderMock).toHaveBeenLastCalledWith('huaxing', doc.id, { filenameOverride: '客户补料 12.17' })
      expect(wrapper.findAll('input[aria-label="选择 A01.xlsx"]')).toHaveLength(1)
      expect(wrapper.get<HTMLInputElement>('input[placeholder*="自动命名"]').element.value).toBe('客户补料 12.17')
      expect(receipt.element.value).toBe('盐田')
      await button('下载').trigger('click')
      await flushPromises()
      expect(downloadGeneratedDocAttachmentMock).toHaveBeenLastCalledWith('huaxing', doc.id)
      expect(save).toHaveBeenLastCalledWith(blob, filename, 'supplement', 'huaxing', expect.any(Function))
      await button('导出补料单').trigger('click')
      await flushPromises()
      const exportedHeader = exportSupplementSheetMock.mock.lastCall![1].header
      expect(exportedHeader).toMatchObject({ receipt: '盐田', receiptManual: true })
      expect(exportedHeader).not.toHaveProperty('filenameOverride')
      expect(save).toHaveBeenCalledTimes(2)
      expect(save).toHaveBeenLastCalledWith(blob, filename, 'supplement', 'huaxing', expect.any(Function))
    } finally {
      wrapper.unmount()
      save.mockRestore()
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
      expect(save).toHaveBeenCalledWith(workbook, '补料单-正式名称.xlsx', 'supplement', 'huaxing', expect.any(Function))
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
      expect(save).toHaveBeenCalledWith(workbook, '补料单-实际附件.xlsx', 'supplement', 'huaxing', expect.any(Function))
    } finally {
      wrapper.unmount()
      save.mockRestore()
    }
  })

  it('keeps the remarks edge clear of gridlines from a vertically merged SO cell', () => {
    const wrapper = mount(ShippingWorkbookPreviewModal, {
      global: { stubs: { teleport: true } },
      props: {
        filename: '出货表.xlsx',
        sheets: [{
          name: '出货表', rows: [],
          cells: [
            [{ v: '备注一', border: { r: '1px solid #000000' } }, { v: '55556', rs: 2 }],
            [{ v: '备注二', border: { r: '1px solid #000000' } }, { v: '', skip: true }],
          ],
        }],
      },
    })
    try {
      const remarks = wrapper.findAll<HTMLTableCellElement>('td:first-child')
      expect(remarks).toHaveLength(2)
      for (const cell of remarks) expect(cell.element.style.borderRight).toMatch(/^1px solid /)
      expect(wrapper.get<HTMLTableCellElement>('td[rowspan="2"]').element.style.borderLeft).toBe('')
      expect(wrapper.get('col').classes()).toContain('border-x')
      expect(wrapper.get('tr').classes()).toContain('border-y')
    } finally {
      wrapper.unmount()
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
    expect(wrapper.get<HTMLTableElement>('table').element.style.minWidth).toBe('210px')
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
