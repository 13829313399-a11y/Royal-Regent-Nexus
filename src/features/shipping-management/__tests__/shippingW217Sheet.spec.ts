import { DOMWrapper, flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, expect, it, vi } from 'vitest'
import type { W217Draft, W217Line } from '@/api/shippingMail'
import ShippingGeneratedDocs from '../ShippingGeneratedDocs.vue'
import ShippingSoSchedulePanel from '../ShippingSoSchedulePanel.vue'
import ShippingW217SheetPanel from '../ShippingW217SheetPanel.vue'
import ShippingW217ExportHistory from '../ShippingW217ExportHistory.vue'
import { w217SourceLine } from '../w217SourceLines'

const exportLoadingSheetMock = vi.hoisted(() => vi.fn())
const getW217DraftMock = vi.hoisted(() => vi.fn())
const exportW217DraftMock = vi.hoisted(() => vi.fn())
const listW217ExportsMock = vi.hoisted(() => vi.fn())
const deleteW217ExportsMock = vi.hoisted(() => vi.fn())
const openW217ExportMock = vi.hoisted(() => vi.fn())
const listShippingTasksMock = vi.hoisted(() => vi.fn().mockResolvedValue([]))
const draftLoadingSheetMock = vi.hoisted(() => vi.fn())
const searchScheduleProductsMock = vi.hoisted(() => vi.fn())

vi.mock('../shipmentWeightMappings', () => ({
  loadWeightCatalog: async () => ({
    incomplete: false,
    byCode: new Map([
      ['LOOSE-2', [{ grossPerCarton: 6, netPerCarton: 2, date: '', source: '手工' }]],
      ['PLAN-1', [{ grossPerCarton: 3.5, netPerCarton: 1.5, date: '', source: '手工' }]],
    ]),
  }),
}))

vi.mock('@/api/shippingMail', async importOriginal => ({
  ...await importOriginal<typeof import('@/api/shippingMail')>(),
  exportLoadingSheet: exportLoadingSheetMock,
  getNextCabinetNumber: vi.fn().mockResolvedValue('W1'),
  getW217Draft: getW217DraftMock,
  exportW217Draft: exportW217DraftMock,
  listW217Exports: listW217ExportsMock,
  deleteW217Exports: deleteW217ExportsMock,
  openW217Export: openW217ExportMock,
  draftLoadingSheet: draftLoadingSheetMock,
  searchScheduleProducts: searchScheduleProductsMock,
  listLoadingSheets: vi.fn().mockResolvedValue([]),
  listShippingSheetBrands: vi.fn().mockResolvedValue(['已保存客户']),
}))

vi.mock('@/api/shippingTasks', () => ({
  listShippingTasks: listShippingTasksMock,
}))

beforeEach(() => {
  setActivePinia(createPinia())
  vi.clearAllMocks()
  listShippingTasksMock.mockResolvedValue([])
  listW217ExportsMock.mockReset()
  draftLoadingSheetMock.mockReset()
  searchScheduleProductsMock.mockReset()
})

it.each(['toolbar', 'search row'] as const)('keeps both drafts and exports the correct sheet from the %s', async (entry) => {
  vi.useFakeTimers({ toFake: ['Date'] })
  vi.setSystemTime(new Date('2026-12-03T16:05:00Z'))
  const blankLine: W217Line = {
    tradingHouse: '', contract: '', filingCode: '', declareCode: '', piecesPerCarton: null, quantity: null,
    cartons: null, boards: null, country: '', grossPerCarton: null, netPerCarton: null, cartonVolume: null,
    brand: '', so: '', po: '', shippingNote: '', remark: '',
  }
  const data: W217Draft = {
    header: {
      recipient: '测试', secondRecipient: '', truckHead: 'W 217 车', sheetDate: '2026-10-31', title: '建联派3T车出货如下',
      tradeTerm: 'FOB', preparer: '农建壮', preparedDate: '2026-10-31', brand: '', transportCompany: '',
    },
    lines: [
      {
        ...blankLine,
        tradingHouse: '历史客户', contract: 'OLD-CONTRACT', filingCode: 'OLD-ITEM', cartons: 47, quantity: 752,
      },
    ],
  }
  getW217DraftMock.mockResolvedValue(data)
  exportW217DraftMock.mockResolvedValue({ blob: new Blob(['xlsx']), filename: '26年W3330车.xlsx' })
  exportLoadingSheetMock.mockResolvedValue({ blob: new Blob(['xls']), number: 'W1' })
  const record = {
    id: 'saved-w217', trackViews: true, filename: '26年W217车.xlsx', createdAt: '2026-12-03T17:49:00.002000',
    truckHead: 'W 217 车', title: '3T车出货如下', sheetDate: null, lineCount: 7,
    filingCodes: ['A001', 'A002'], soNos: ['SO-1', 'SO-2'], contractNos: ['000172', '000173'], exceptionReason: '',
  }
  const earlierRecord = { ...record, trackViews: false, id: 'earlier-w217', createdAt: '2026-12-03T17:49:00.001000' }
  listW217ExportsMock.mockResolvedValueOnce([earlierRecord]).mockResolvedValueOnce([record, earlierRecord])
  vi.stubGlobal('URL', { createObjectURL: vi.fn().mockReturnValue('blob:w217'), revokeObjectURL: vi.fn() })
  vi.stubGlobal('localStorage', { getItem: vi.fn().mockReturnValue(null), setItem: vi.fn() })
  const wrapper = mount(ShippingSoSchedulePanel, {
    attachTo: document.body,
    props: { factoryId: 'huaxing' },
    global: { stubs: { ShippingGeneratedDocs: true } },
  })
  try {
    await flushPromises()
    const cabinet = wrapper.get('section[aria-label="柜货单"]')
    expect(cabinet.find('select[aria-label="选择工厂排期"]').exists()).toBe(false)
    wrapper.getComponent(ShippingGeneratedDocs).vm.$emit('import-cabinet', {
      filename: 'cabinet.xls', taskId: '', header: { contractNo: 'DK001' }, lines: [],
    })
    await flushPromises()
    expect(cabinet.find('select[aria-label="选择工厂排期"]').exists()).toBe(false)
    const cabinetSearch = cabinet.get('input[aria-label="搜索合同号或备案货号"]')
    searchScheduleProductsMock.mockResolvedValueOnce([{ product_code: 'DK-SAMPLE', contract_no: 'DK001', quantity: 6 }])
    await cabinetSearch.setValue('DK001 DK-SAMPLE')
    await cabinet.findAll('button').find(button => button.text() === '搜索')!.trigger('click')
    await flushPromises()
    expect(searchScheduleProductsMock).toHaveBeenCalledExactlyOnceWith('huaxing', 'DK001 DK-SAMPLE')
    await cabinetSearch.setValue('柜货单草稿')
    const toolbar = wrapper.get('[aria-label="选择并生成 SO 出货单"]')
    const toolbarButton = (label: string) => toolbar.findAll('button').find(button => button.text() === label)!
    const openW217 = toolbarButton('W车')
    const openCabinet = toolbarButton('DK 柜货单')
    expect(getW217DraftMock).not.toHaveBeenCalled()
    expect(openCabinet.attributes('aria-pressed')).toBe('true')
    expect(wrapper.text()).not.toContain('柜货单模块 · 使用 DK 盐田 W11 柜模板')
    expect(wrapper.text()).not.toContain('车头注明 W 柜')
    const dkExport = entry === 'toolbar' ? toolbarButton('生成 DK 柜货单')
      : cabinet.findAll('button').find(button => button.text() === '导出DK柜货单')!
    await dkExport.trigger('click')
    await flushPromises()
    expect(exportLoadingSheetMock).toHaveBeenCalledExactlyOnceWith('huaxing', expect.objectContaining({
      header: expect.objectContaining({ contractNo: 'DK001' }),
      lines: [expect.objectContaining({ filingCode: 'DK-SAMPLE', quantity: 6 })],
    }), 'dk')
    expect(exportW217DraftMock).not.toHaveBeenCalled()
    await openW217.trigger('click')
    await flushPromises()
    expect(openW217.attributes('aria-pressed')).toBe('true')
    expect(cabinetSearch.isVisible()).toBe(false)

    const w217Form = wrapper.get('form[aria-label="W 车出货表"]')
    const headerInput = (name: string) => {
      const id = w217Form.findAll('label').find(label => label.text() === name)!.attributes('for')
      return w217Form.get<HTMLInputElement>(`input[id="${id}"]`)
    }
    async function pickHeaderOption(field: string, value: string) {
      const trigger = w217Form.get(`button[aria-label="选择${field}"]`)
      await trigger.trigger('keydown', { key: 'Enter' })
      await flushPromises()
      const menu = new DOMWrapper(document.getElementById(trigger.attributes('aria-controls'))!)
      await menu.findAll('[role="menuitem"]').find(item => item.text() === value)!.trigger('click')
    }
    expect(w217Form.find('input[type="file"]').exists()).toBe(false)
    expect(w217Form.text()).not.toContain('识别 Excel')
    const companyInput = headerInput('运输公司')
    expect(headerInput('制表日期').element.value).toBe('2026-12-04')
    expect(headerInput('出货日期').element.value).toBe('2026-10-31')
    if (entry === 'search row') await headerInput('制表日期').setValue('2026-12-02')
    const nameInput = headerInput('表格名称')
    expect(companyInput.element.value).toBe('建联')
    expect(companyInput.element.compareDocumentPosition(nameInput.element) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(nameInput.element.readOnly).toBe(false)
    expect(nameInput.element.value).toBe('建联派3T车出货如下')
    expect(w217Form.findAll('tbody tr')).toHaveLength(1)
    expect(w217Form.findAll<HTMLInputElement>('tbody input').every(input => input.element.value === '')).toBe(true)
    await headerInput('成交方式').setValue('手填条款')
    expect(headerInput('成交方式').element.value).toBe('手填条款')
    await pickHeaderOption('成交方式', 'EXW')
    await pickHeaderOption('制表人', '谢小美')
    await pickHeaderOption('品牌', '已保存客户')
    await companyInput.setValue('')
    expect(nameInput.element.value).toBe('')
    await companyInput.setValue(' 示例运输公司 ')
    expect(nameInput.element.value).toBe('示例运输公司派3T车出货如下')
    await nameInput.setValue('自定义出货安排')
    await companyInput.setValue('另一运输公司')
    expect(nameInput.element.value).toBe('自定义出货安排')
    await companyInput.setValue(' 示例运输公司 ')
    if (entry === 'toolbar') {
      await nameInput.setValue('')
      await nameInput.trigger('blur')
      expect(nameInput.element.value).toBe('示例运输公司派3T车出货如下')
    }
    expect(exportW217DraftMock).not.toHaveBeenCalled()
    const history = wrapper.get('section[aria-label="已导出 W 车出货单"]')
    expect(w217Form.element.compareDocumentPosition(history.element) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(history.element.compareDocumentPosition(toolbar.element) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(history.findAll('tbody tr')).toHaveLength(1)
    expect(deleteW217ExportsMock).not.toHaveBeenCalled()

    wrapper.getComponent(ShippingGeneratedDocs).vm.$emit('import-w217', {
      filename: 'mail.xlsx', taskId: '', header: { cutoff: '2026-07-16T17:00', sheetDate: '2026-12-02' },
      lines: [
        {
          tradingHouse: '客户', contract: '000172', filingCode: 'A001', declareCode: 'A001',
          piecesPerCarton: 16, cartons: 47, grossPerCarton: 5.74, netPerCarton: 3.85, cbm: 47 * 1.126 / 35.34, brand: '品牌',
        },
        { remark: '仅有备注的续行' },
      ],
    })
    await flushPromises()
    expect(w217Form.get<HTMLInputElement>('[aria-label="第1行工厂备案货号"]').element.value).toBe('A001')
    expect(nameInput.element.value).toBe('示例运输公司派3T车出货如下')
    if (entry === 'search row') await nameInput.setValue('本单手填名称')
    const headings = w217Form.findAll('thead th').map(heading => heading.text())
    expect(headings).toContain('每箱件数')
    const boardsColumn = headings.indexOf('板数')
    expect(boardsColumn).toBe(headings.indexOf('备注') + 1)
    const boardsCell = w217Form.get('tbody tr').findAll('th, td')[boardsColumn]!
    await boardsCell.get('[aria-label="第1行板数"]').setValue(2.5)
    const totalColumns = w217Form.findAll('tfoot th, tfoot td')
      .flatMap(cell => Array(Number(cell.attributes('colspan') ?? 1)).fill(cell.text()))
    expect(totalColumns[boardsColumn]).toBe('2.5')
    const piecesPerCarton = w217Form.get<HTMLInputElement>('[aria-label="第1行每箱件数"]')
    await piecesPerCarton.setValue(17)
    expect(w217Form.get('[aria-label="第1行数量"]').text()).toBe('799')
    await piecesPerCarton.setValue(16)

    const cartons = wrapper.get<HTMLInputElement>('[aria-label="第1行箱数"]')
    const grossRate = wrapper.get<HTMLInputElement>('[aria-label="第1行每箱毛重"]')
    const netRate = wrapper.get<HTMLInputElement>('[aria-label="第1行每箱净重"]')
    await cartons.setValue(50)
    await grossRate.setValue(2.01)
    await netRate.setValue(2.01)
    expect(wrapper.get('[aria-label="第1行毛重"]').text()).toBe('101')
    expect(wrapper.get('[aria-label="第1行净重"]').text()).toBe('101')
    await grossRate.setValue(5.74)
    await netRate.setValue(3.85)
    await cartons.setValue(48)
    expect(wrapper.get('[aria-label="第1行数量"]').text()).toBe('768')
    expect(wrapper.get('[aria-label="第1行毛重"]').text()).toBe('276')
    expect(wrapper.get('[aria-label="第1行净重"]').text()).toBe('185')
    expect(w217Form.get('[aria-label="第1行CBM"]').text()).toBe('1.53')
    const volume = w217Form.get('[aria-label="第1行每箱体积"]')
    await volume.setValue('35.34')
    expect(w217Form.get('[aria-label="第1行CBM"]').text()).toBe('48.00')
    await volume.setValue('1.126')

    await openCabinet.trigger('click')
    expect(cabinetSearch.isVisible()).toBe(true)
    expect(history.isVisible()).toBe(false)
    expect(cabinetSearch.element.value).toBe('柜货单草稿')
    await openW217.trigger('click')
    expect(cartons.element.value).toBe('48')
    expect(getW217DraftMock).toHaveBeenCalledExactlyOnceWith('huaxing')

    const addDetail = w217Form.findAll('button').find(button => button.text() === '添加明细')!
    expect(w217Form.findAll('tbody tr')).toHaveLength(2)
    expect(w217Form.get<HTMLInputElement>('[aria-label="第2行备注"]').element.value).toBe('仅有备注的续行')
    await addDetail.trigger('click')
    expect(w217Form.get<HTMLInputElement>('[aria-label="第3行洋行"]').element.value).toBe('')

    for (let index = 0; index < 5; index++) await addDetail.trigger('click')
    expect(w217Form.findAll('tbody tr')).toHaveLength(8)
    expect(document.activeElement?.getAttribute('aria-label')).toBe('第8行洋行')

    await w217Form.get('[aria-label="第3行箱数"]').setValue(3)
    await w217Form.get('[aria-label="第8行合约"]').setValue('W217-ADD')
    await w217Form.get('[aria-label="第8行箱数"]').setValue(12)
    await addDetail.trigger('click')
    const totalCartons = () => w217Form.findAll('tfoot td')[1]!.text()
    expect(totalCartons()).toBe('63')

    const removeDetail = w217Form.get('button[aria-label="删除第 3 行明细"]')
    await removeDetail.trigger('click')
    expect(w217Form.findAll('tbody tr')).toHaveLength(8)
    expect(totalCartons()).toBe('60')
    expect(w217Form.get<HTMLInputElement>('[aria-label="第7行合约"]').element.value).toBe('W217-ADD')
    expect(document.activeElement?.getAttribute('aria-label')).toBe('删除第 3 行明细')

    const spacer = w217Form.get('button[aria-label="第 1 行下方的空白行"]')
    await spacer.trigger('click')
    const gap = w217Form.get('tr[aria-label="空白分隔行"]')
    expect(gap.text()).toBe('')
    expect(gap.element.nextElementSibling?.querySelector('[aria-label="第2行备注"]')).toBeTruthy()
    expect(totalCartons()).toBe('60')
    await spacer.trigger('click')
    expect(w217Form.find('tr[aria-label="空白分隔行"]').exists()).toBe(false)
    await spacer.trigger('click')
    await w217Form.get('button[aria-label="第 8 行下方的空白行"]').trigger('click')
    await headerInput('车头注明').setValue('W 3330 车')
    const wExport = entry === 'toolbar' ? toolbarButton('生成 W 车出货单')
      : w217Form.get('[aria-label="W217 明细来源"]').findAll('button').find(button => button.text() === '导出W车')!
    await wExport.trigger('click')
    await flushPromises()
    expect(w217Form.get('[role="status"]').text()).toContain('26年W3330车.xlsx 已保存并下载')
    expect(exportW217DraftMock).toHaveBeenCalledWith('huaxing', expect.objectContaining({
      header: expect.objectContaining({
        tradeTerm: 'EXW', preparer: '谢小美', brand: '已保存客户', truckHead: 'W 3330 车',
        preparedDate: entry === 'search row' ? '2026-12-02' : '2026-12-04', sheetDate: '2026-10-31',
        transportCompany: '示例运输公司', titleEdited: entry === 'search row',
        title: entry === 'search row' ? '本单手填名称' : '示例运输公司派3T车出货如下',
      }),
      lines: expect.arrayContaining([expect.objectContaining({ cartons: 48, boards: 2.5, contract: '000172', blankAfter: true })]),
    }))
    const exported: W217Draft = exportW217DraftMock.mock.calls[0]![1]
    expect(exported.lines).toHaveLength(7)
    expect(exported.lines[1]).toMatchObject({ remark: '仅有备注的续行' })
    expect(exported.lines[6]).toMatchObject({ contract: 'W217-ADD', cartons: 12 })
    expect(exported.lines[6]).not.toHaveProperty('editorId')
    expect(exportLoadingSheetMock).toHaveBeenCalledTimes(1)
    expect(listW217ExportsMock.mock.calls).toEqual([['huaxing'], ['huaxing']])
    const historyRows = () => history.findAll('tbody tr')
    expect(historyRows().map(row => row.find('[aria-label="新文件"]').exists())).toEqual([true, false])
    expect(historyRows().map(row => row.get('input[type="checkbox"]').attributes('aria-label'))).toEqual([
      '选择 26年W217车.xlsx 2026-12-03 17:49:00.002000',
      '选择 26年W217车.xlsx 2026-12-03 17:49:00.001000',
    ])

    const historySearch = history.get('input[type="search"]')
    await historySearch.setValue('没有匹配的货号')
    expect(history.find('tbody tr').exists()).toBe(false)
    await historySearch.setValue('000172')
    await historyRows()[0]!.get('input[type="checkbox"]').setValue(true)
    const historyButton = (label: string) => history.findAll('button').find(button => button.text() === label)!
    await historyButton('查看文件').trigger('click')
    expect(history.find('[aria-label="新文件"]').exists()).toBe(false)
    const detail = history.get('[aria-label="W217 导出文件详情"]').text()
    expect(detail).toContain('3T车出货如下')
    expect(detail).toContain('A001 / A002')
    expect(detail).toContain('SO-1 / SO-2')
    expect(detail).toContain('000172 / 000173')
    await historyButton('批量删除').trigger('click')
    expect(deleteW217ExportsMock).not.toHaveBeenCalled()
    listW217ExportsMock.mockResolvedValueOnce([earlierRecord])
    deleteW217ExportsMock.mockResolvedValue({ deleted: 1 })
    await historyButton('确认删除 1 份').trigger('click')
    await flushPromises()
    expect(deleteW217ExportsMock).toHaveBeenCalledExactlyOnceWith('huaxing', ['saved-w217'])
    expect(historyRows()).toHaveLength(1)
    expect(cartons.element.value).toBe('48')
  } finally {
    vi.useRealTimers()
    wrapper.unmount()
    vi.unstubAllGlobals()
  }
})

it('fills W217 from product search and validated mail without a schedule picker', async () => {
  vi.stubGlobal('localStorage', { getItem: vi.fn().mockReturnValue(null), setItem: vi.fn() })
  const saved = {
    header: {
      recipient: '收货人', secondRecipient: '', truckHead: 'W 217 车', sheetDate: null, title: '旧运输3T车出货如下',
      tradeTerm: 'FOB', preparer: '', preparedDate: null, transportCompany: '已保存运输公司',
    },
    lines: [{ filingCode: 'SAVED-001', contract: '000099', grossPerCarton: 23 }],
  }
  getW217DraftMock.mockResolvedValue(saved)
  listW217ExportsMock.mockResolvedValue([])
  const plannedLine = {
    filingCode: 'PLAN-1', declareCode: 'DECLARE-1', contract: '000001', cartonMark: '00007',
    coefficient: 10, quantity: 21, cartons: 2, grossWeight: 7, netWeight: 3, cbm: 0.5,
    source: { contract: '000002', tradingHouse: '排期洋行', country: '德国', brand: '逐行品牌' },
  }
  searchScheduleProductsMock.mockResolvedValue([
    { product_code: 'FIND 1', contract_no: '000123', cartons: 3, quantity: 12, coefficient: 4, cbm: 0.25, brand: '搜索品牌', so_number: 'SO-300' },
    { product_code: 'FIND-2', contract_no: '000123', cartons: 7, quantity: 70 },
  ])

  const wrapper = mount(ShippingSoSchedulePanel, {
    props: { factoryId: 'huaxing' }, attachTo: document.body,
    global: { stubs: { ShippingGeneratedDocs: true } },
  })
  try {
    await flushPromises()
    const toggle = wrapper.findAll('button').find(button => button.text() === 'W车')!
    await toggle.trigger('click')
    await flushPromises()
    const w217 = wrapper.get('form[aria-label="W 车出货表"]')
    const input = (label: string) => w217.get<HTMLInputElement>(`input[aria-label="${label}"]`)
    const button = (label: string) => w217.findAll('button').find(candidate => candidate.text() === label)!
    expect(w217.find('select[aria-label="选择 W217 工厂排期"]').exists()).toBe(false)
    expect(w217.text()).not.toContain('载入排期明细')
    expect(listShippingTasksMock).not.toHaveBeenCalled()
    expect(input('第1行工厂备案货号').element.value).toBe('')
    expect(input('第1行每箱毛重').element.value).toBe('')
    await input('第1行工厂备案货号').setValue('CURRENT-001')
    await input('第1行每箱毛重').setValue('29')

    await w217.get('input[aria-label="搜索 W217 合同号或备案货号"]').setValue('000123 FIND 1')
    await button('搜索并添加').trigger('click')
    await flushPromises()
    expect(searchScheduleProductsMock).toHaveBeenLastCalledWith('huaxing', '000123 FIND 1')
    expect(input('第2行工厂备案货号').element.value).toBe('FIND 1')
    expect(w217.get('[aria-label="第2行数量"]').text()).toBe('12')
    await button('撤销带入').trigger('click')
    expect(w217.findAll('tbody tr')).toHaveLength(1)
    expect(input('第1行工厂备案货号').element.value).toBe('CURRENT-001')
    expect(input('第1行每箱毛重').element.value).toBe('29')
    await button('搜索并添加').trigger('click')
    await flushPromises()
    await w217.get('input[aria-label="搜索 W217 合同号或备案货号"]').setValue('FIND 1')
    await button('搜索并添加').trigger('click')
    await flushPromises()
    expect(w217.get('[role="status"]').text()).toContain('匹配的货号已在明细中')
    expect(w217.findAll('tbody tr')).toHaveLength(2)

    searchScheduleProductsMock.mockResolvedValueOnce([
      { product_code: 'LOOSE-1', contract_no: '000456', quantity: 2, coefficient: 10, gross_weight: 4, net_weight: 3, cbm: 0.18 },
    ])
    await w217.get('input[aria-label="搜索 W217 合同号或备案货号"]').setValue('LOOSE-1')
    await button('搜索并添加').trigger('click')
    await flushPromises()
    const exportButton = wrapper.findAll('button').find(candidate => candidate.text() === '生成 W 车出货单')!
    expect(exportButton.attributes('disabled')).toBeDefined()
    expect(button('导出W车').attributes('disabled')).toBeDefined()
    expect(w217.text()).toContain('第 3 行缺少实箱数')
    expect(input('第3行箱数').element.value).toBe('')
    expect(input('第3行数量').element.value).toBe('2')
    const looseCartons = input('第3行箱数')
    const looseTotals = () => ['毛重', '净重', 'CBM'].map(label => w217.get(`[aria-label="第3行${label}"]`).text())
    looseCartons.element.value = '1'
    await looseCartons.trigger('input')
    looseCartons.element.value = '12'
    await looseCartons.trigger('input')
    expect(exportButton.attributes('disabled')).toBeUndefined()
    expect(button('导出W车').attributes('disabled')).toBeUndefined()
    expect(looseCartons.attributes('aria-invalid')).toBeUndefined()
    expect(looseTotals()).toEqual(['', '', '0.18'])

    await looseCartons.setValue('')
    expect(exportButton.attributes('disabled')).toBeDefined()
    expect(looseCartons.attributes('aria-invalid')).toBe('true')
    expect(looseTotals()).toEqual(['', '', ''])
    await looseCartons.setValue(24)
    expect(looseTotals()).toEqual(['', '', '0.18'])
    await input('第3行每箱毛重').setValue(2)
    await looseCartons.setValue(13)
    expect(looseTotals()).toEqual(['26', '', '0.18'])

    searchScheduleProductsMock.mockResolvedValueOnce([
      { product_code: 'LOOSE-2', contract_no: '000456', quantity: 2, gross_weight: 4, grossPerCarton: 6, netPerCarton: 2 },
    ])
    await w217.get('input[aria-label="搜索 W217 合同号或备案货号"]').setValue('LOOSE-2')
    await button('搜索并添加').trigger('click')
    await flushPromises()
    await input('第4行箱数').setValue(2)
    expect(w217.get('[aria-label="第4行毛重"]').text()).toBe('12')
    expect(input('第4行每箱净重').element.value).toBe('2')
    expect(w217.get('[aria-label="第4行净重"]').text()).toBe('4')

    draftLoadingSheetMock.mockResolvedValueOnce({
      header: { contractNo: '000001', soNo: 'SO-200', destinationCountry: '西班牙', brandNote: '总品牌' },
      lines: [
        plannedLine,
        { ...plannedLine, quantity: 88, source: { ...plannedLine.source, contract: '000003' } },
        { ...plannedLine, quantity: 99, cartonMark: '00008' },
      ],
    })
    wrapper.getComponent(ShippingGeneratedDocs).vm.$emit('import-w217', {
      taskId: 'mail-linked-task', filename: 'mail.xlsx', header: {
        contractNo: '000002', consignee: '华登玩具制品有限公司', transportCompany: '成隆达', brandNote: 'CENTURY (CDS)',
        cutoff: '2026-07-16T17:00', sheetDate: '2026-12-02', plannedShipDate: '2026-07-15', tradeTerm: 'EXW',
      },
      lines: [{ filingCode: 'PLAN-1', contract: '000002', quantity: 9, cartons: 1, po: '00007' }],
    })
    await flushPromises()
    expect(draftLoadingSheetMock).toHaveBeenCalledExactlyOnceWith('huaxing', 'mail-linked-task')
    expect(input('第1行工厂备案货号').element.value).toBe('PLAN-1')
    expect(input('第1行数量').element.value).toBe('21')
    expect(input('第1行合约').element.value).toBe('000002')
    expect(input('第1行洋行').element.value).toBe('排期洋行')
    expect(input('第1行出口国家').element.value).toBe('德国')
    expect(input('第1行品牌').element.value).toBe('逐行品牌')
    expect(input('第1行PO').element.value).toBe('00007')
    expect(input('第1行每箱件数').element.value).toBe('')
    expect(w217.get('[aria-label="第1行毛重"]').text()).toBe('7')
    expect(w217.get('[aria-label="第1行CBM"]').text()).toBe('0.50')
    expect(w217.findAll('tbody tr')).toHaveLength(1)
    expect(w217.text()).toContain('已从邮件信息资料带入表头和 1 行明细')
    const headerInput = (label: string) => {
      const id = w217.findAll('label').find(item => item.text() === label)!.attributes('for')
      return w217.get<HTMLInputElement>(`input[id="${id}"]`)
    }
    expect(headerInput('收件人').element.value).toBe('华登玩具制品有限公司')
    expect(headerInput('品牌').element.value).toBe('CENTURY (CDS)')
    expect(headerInput('运输公司').element.value).toBe('成隆达')
    expect(headerInput('出货日期').element.value).toBe('2026-07-15')
    expect(headerInput('表格名称').element.value).toBe('成隆达派3T车出货如下')
    expect(headerInput('成交方式').element.value).toBe('EXW')
    await headerInput('收件人').setValue('改后的收件人')
    await button('撤销带入').trigger('click')
    expect(headerInput('收件人').element.value).toBe('改后的收件人')
    expect(headerInput('出货日期').element.value).toBe('')
    expect(headerInput('表格名称').element.value).toBe('已保存运输公司派3T车出货如下')
    expect(input('第1行工厂备案货号').element.value).toBe('CURRENT-001')
  } finally {
    wrapper.unmount()
    vi.unstubAllGlobals()
  }
})

it('restores a manual title that resembles an automatic one without inferring a carrier from it', async () => {
  getW217DraftMock.mockResolvedValue({ header: { title: '客户指定3T车出货如下', titleEdited: true, transportCompany: '' }, lines: [] })
  const wrapper = mount(ShippingW217SheetPanel, { props: { factoryId: 'huaxing' } })
  try {
    await flushPromises()
    const carrier = wrapper.get<HTMLInputElement>('input[id$="-transportCompany"]')
    const title = wrapper.get<HTMLInputElement>('input[id$="-title"]')
    expect(carrier.element.value).toBe('')
    expect(title.element.value).toBe('客户指定3T车出货如下')
    await carrier.setValue('改用另一承运商')
    expect(title.element.value).toBe('客户指定3T车出货如下')
    const importMail = async (company: string) => {
      await wrapper.vm.importMailDetails({
        taskId: '', filename: 'mail.xlsx', header: { transportCompany: company }, lines: [{ filingCode: 'A001' }],
      })
      await flushPromises()
    }
    const undo = () => wrapper.findAll('button').find(button => button.text() === '撤销带入')!.trigger('click')
    await importMail('建联')
    expect(title.element.value).toBe('建联派3T车出货如下')
    await undo()
    expect(title.element.value).toBe('客户指定3T车出货如下')
    await importMail('建联')
    await title.setValue('第一单手填名称')
    await importMail('成隆达')
    expect(carrier.element.value).toBe('成隆达')
    expect(title.element.value).toBe('成隆达派3T车出货如下')
    await title.setValue('新单备注标题')
    await undo()
    expect(title.element.value).toBe('新单备注标题')
  } finally {
    wrapper.unmount()
  }
})

it('remembers each viewed W217 export and keeps the dot when opening fails', async () => {
  const file = { filename: '26年W217车.xlsx', createdAt: '2026-12-04T12:00:00', trackViews: true,
    filingCodes: [], soNos: [], contractNos: [], title: '', truckHead: '', lineCount: 1, sheetDate: null, exceptionReason: '' }
  listW217ExportsMock.mockResolvedValue(['a', 'b', 'c'].map(id => ({ ...file, id })))
  const storage = new Map<string, string>()
  vi.stubGlobal('localStorage', {
    getItem: (key: string) => storage.get(key) ?? null,
    setItem: (key: string, value: string) => storage.set(key, value),
  })
  const mountHistory = () => mount(ShippingW217ExportHistory, { props: { factoryId: 'huaxing' } })
  let history = mountHistory()
  const rows = () => history.findAll('tbody tr')
  const dots = () => rows().map(row => row.find('[aria-label="新文件"]').exists())
  try {
    await flushPromises()
    await rows()[0]!.get('input').setValue(true)
    expect(dots()).toEqual([true, true, true])
    openW217ExportMock.mockRejectedValueOnce(new Error('无法打开'))
    const openSelected = history.findAll('button').find(button => button.text() === '打开文件')!
    await openSelected.trigger('click')
    await flushPromises()
    expect(history.get('[role="alert"]').text()).toContain('打开失败')
    expect(dots()).toEqual([true, true, true])
    openW217ExportMock.mockResolvedValueOnce({ filename: file.filename, path: 'opened.xlsx' })
    await openSelected.trigger('click')
    await flushPromises()
    await rows()[1]!.findAll('button').find(button => button.text() === file.filename)!.trigger('click')
    expect(dots()).toEqual([false, false, true])
    history.unmount()
    history = mountHistory()
    await flushPromises()
    expect(dots()).toEqual([false, false, true])
  } finally {
    history.unmount()
    vi.unstubAllGlobals()
  }
})

it('retains reported weights when the cabinet source has rounded an inferred carton count to zero', () => {
  const converted = w217SourceLine({
    quantity: 2, cartons: 0, coefficient: 10, grossWeight: 0, netWeight: 0, cbm: 0.18,
    source: { grossWeight: 4, netWeight: 3, cbm: 0.18 },
  })
  expect(converted).toMatchObject({
    quantity: 2, cartons: null, sourceTotals: { grossWeight: 4, netWeight: 3, cbm: 0.18 },
  })
})
