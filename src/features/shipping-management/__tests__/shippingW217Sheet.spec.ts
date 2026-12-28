import { DOMWrapper, flushPromises, mount } from '@vue/test-utils'
import { defineComponent, h, ref } from 'vue'
import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, expect, it, vi } from 'vitest'
import type { W217Draft, W217Line } from '@/api/shippingMail'
import ShippingGeneratedDocs from '../ShippingGeneratedDocs.vue'
import ShippingSoSchedulePanel from '../ShippingSoSchedulePanel.vue'
import ShippingW217SheetPanel from '../ShippingW217SheetPanel.vue'
import ShippingW217ExportHistory from '../ShippingW217ExportHistory.vue'
import * as shippingDownloads from '../downloadBlob'
import { w217MailHeaderFields, w217SourceDefaults, w217SourceLine, type W217MailSource } from '../w217SourceLines'

vi.setConfig({ testTimeout: 20000 })

it('keeps a separately declared cabinet S/O ahead of the booking reference', () => {
  expect(w217MailHeaderFields({ containerSo: 'SO00033', bookingNo: 'BK00011' }).soNo).toBe('SO00033')
  expect(w217MailHeaderFields({ bookingNo: 'BK00011' }).soNo).toBe('BK00011')
  const order = { booking_format: 'Delivery Order', bookingNo: 'DO00-1234', containerSo: '' }
  expect(w217MailHeaderFields(order).soNo).toBe('')
  expect(w217SourceDefaults(order).so).toBe('DO00-1234')
  expect(w217SourceDefaults({ containerSo: 'SO00033', bookingNo: 'BK00011' }).so).toBe('BK00011')
})

const exportLoadingSheetMock = vi.hoisted(() => vi.fn())
const getW217DraftMock = vi.hoisted(() => vi.fn())
const getW217ExportDraftMock = vi.hoisted(() => vi.fn())
const exportW217DraftMock = vi.hoisted(() => vi.fn())
const listW217ExportsMock = vi.hoisted(() => vi.fn())
const deleteW217ExportsMock = vi.hoisted(() => vi.fn())
const previewW217ExportMock = vi.hoisted(() => vi.fn())
const downloadW217ExportMock = vi.hoisted(() => vi.fn())
const renameW217ExportMock = vi.hoisted(() => vi.fn())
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
  getW217ExportDraft: getW217ExportDraftMock,
  exportW217Draft: exportW217DraftMock,
  listW217Exports: listW217ExportsMock,
  deleteW217Exports: deleteW217ExportsMock,
  previewW217Export: previewW217ExportMock,
  downloadW217Export: downloadW217ExportMock,
  renameW217Export: renameW217ExportMock,
  draftLoadingSheet: draftLoadingSheetMock,
  searchScheduleProducts: searchScheduleProductsMock,
  listLoadingSheets: vi.fn().mockResolvedValue([]),
  listShippingSheetBrands: vi.fn().mockResolvedValue(['已保存客户']),
  listShippingMailCarriers: vi.fn().mockResolvedValue(['Maersk A/S', 'HMM']),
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

// Exercise the historical components in isolation. New cabinet routes no longer mount W217.
const LegacyW217 = defineComponent({
  props: { factoryId: { type: String, required: true } },
  setup(props) {
    const panel = ref<InstanceType<typeof ShippingW217SheetPanel>>()
    const history = ref<InstanceType<typeof ShippingW217ExportHistory>>()
    return () => h('div', [
      h(ShippingGeneratedDocs, {
        factoryId: props.factoryId, module: 'so', w217Target: true,
        onImportW217: async (source: W217MailSource, done?: () => void) => {
          if (await panel.value?.importMailDetails(source)) done?.()
        },
      }),
      h(ShippingW217SheetPanel, {
        ref: panel, factoryId: props.factoryId, exportInToolbar: true, onExported: () => history.value?.refresh(),
      }),
      h(ShippingW217ExportHistory, {
        ref: history, factoryId: props.factoryId, importDisabled: !panel.value?.canRestore,
        onImport: (id, filename) => panel.value?.importSavedExport(id, filename),
      }),
      h('button', { disabled: !panel.value?.canExport, onClick: () => panel.value?.requestExport() }, '生成 W 柜出货单'),
    ])
  },
})

it.each(['toolbar', 'search row'] as const)('keeps a single Casdon export separate from the legacy W217 %s', async (entry) => {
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
      tradeTerm: 'FOB', preparer: '农建壮', preparedDate: '2026-10-31', brand: '', tradingHouse: '', transportCompany: '',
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
  exportLoadingSheetMock.mockResolvedValue({ blob: new Blob(['xls']), filename: 'DK盐田W1柜.xls', number: 'W1' })
  const record = {
    id: 'saved-w217', trackViews: true, filename: '26年W217车.xlsx', createdAt: '2026-12-03T17:49:00.002000',
    truckHead: 'W 217 车', title: '3T车出货如下', sheetDate: null, lineCount: 7,
    filingCodes: ['A001', 'A002'], soNos: ['SO-1', 'SO-2'], contractNos: ['000172', '000173'], exceptionReason: '',
  }
  const earlierRecord = { ...record, trackViews: false, id: 'earlier-w217', createdAt: '2026-12-03T17:49:00.001000' }
  listW217ExportsMock.mockResolvedValueOnce([earlierRecord]).mockResolvedValueOnce([record, earlierRecord])
  vi.stubGlobal('URL', { createObjectURL: vi.fn().mockReturnValue('blob:w217'), revokeObjectURL: vi.fn() })
  vi.stubGlobal('localStorage', { getItem: vi.fn().mockReturnValue(null), setItem: vi.fn() })
  const legacy = ref(false)
  const wrapper = mount(defineComponent({
    setup: () => () => legacy.value ? h(LegacyW217, { factoryId: 'huaxing' }) : h(ShippingSoSchedulePanel, { factoryId: 'huaxing' }),
  }), {
    attachTo: document.body,
    global: { stubs: { ShippingGeneratedDocs: true } },
  })
  try {
    async function pickOption(trigger: Pick<DOMWrapper<Element>, 'trigger' | 'attributes'>, value: string) {
      await trigger.trigger('keydown', { key: 'Enter' })
      await flushPromises()
      const menu = new DOMWrapper(document.getElementById(trigger.attributes('aria-controls')!)!)
      await menu.findAll('[role="menuitem"]').find(item => item.text() === value)!.trigger('click')
    }
    await flushPromises()
    const cabinet = wrapper.get('section[aria-label="柜货单"]')
    expect(cabinet.find('select[aria-label="选择工厂排期"]').exists()).toBe(false)
    expect(cabinet.find('input[aria-label="选择已导出的出货单"]').exists()).toBe(false)
    wrapper.getComponent(ShippingGeneratedDocs).vm.$emit('import-cabinet', {
      filename: 'cabinet.xls', taskId: '', header: {
        contractNo: 'DK001', factoryCarrier: '映射公司', transportCompany: '映射公司', originPort: '盐田',
        tableName: '映射公司运输，出盐田',
      }, lines: [],
    })
    await flushPromises()
    expect(cabinet.find('select[aria-label="选择工厂排期"]').exists()).toBe(false)
    const cabinetSearch = cabinet.get<HTMLInputElement>('input[aria-label="搜索合同号或备案货号"]')
    const split = [
      { product_code: 'DK-SAMPLE', contract_no: 'DK001', quantity: 6, actualFactoryId: 'a', factoryVersion: 2 },
      { product_code: 'DK-SAMPLE', contract_no: 'DK001', quantity: 8, actualFactoryId: 'b', factoryVersion: 1 },
    ]
    searchScheduleProductsMock.mockResolvedValueOnce(split).mockResolvedValueOnce(split)
    await cabinetSearch.setValue('DK001 DK-SAMPLE')
    await cabinet.findAll('button').find(button => button.text() === '搜索')!.trigger('click')
    await flushPromises()
    expect(searchScheduleProductsMock).toHaveBeenCalledExactlyOnceWith('huaxing', 'DK001 DK-SAMPLE')
    await cabinet.findAll('button').find(button => button.text() === '搜索')!.trigger('click')
    await flushPromises()
    expect(wrapper.findComponent({ name: 'ShippingCargoFactories' }).exists()).toBe(false)
    await cabinetSearch.setValue('柜货单草稿')
    await cabinet.get('input[aria-label="出口国家"]').setValue('加拿大')
    await pickOption(cabinet.get('button[aria-label="选择出口国家"]'), '中国')
    const dkCompany = cabinet.get<HTMLInputElement>('input[aria-label="运输公司"]')
    expect(dkCompany.element.value).toBe('')
    await pickOption(cabinet.get('button[aria-label="选择运输公司"]'), 'Maersk A/S')
    expect(dkCompany.element.value).toBe('Maersk A/S')
    expect(cabinet.text()).not.toContain('表格名称')
    await pickOption(cabinet.get('button[aria-label="选择运输公司"]'), 'HMM')
    expect(dkCompany.element.value).toBe('HMM')
    await dkCompany.setValue('')
    const toolbarButton = (label: string) => wrapper.findAll('button').find(button => button.text() === label)!
    expect(getW217DraftMock).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('Casdon')
    expect(toolbarButton('W柜')).toBeUndefined()
    expect(wrapper.text()).not.toContain('柜货单模块 · 使用 DK 盐田 W11 柜模板')
    expect(wrapper.text()).not.toContain('车头注明 W 柜')
    expect(toolbarButton('导出柜货单')).toBeUndefined()
    expect(wrapper.text()).not.toContain('Casdon 成品出货单 · Excel')
    const dkExports = wrapper.findAll('button').filter(button => button.text() === '生成柜货单')
    expect(dkExports).toHaveLength(1)
    await cabinet.get('input[aria-label="D 柜编号"]').setValue('115')
    await dkExports[0]!.trigger('click')
    await flushPromises()
    expect(exportLoadingSheetMock).toHaveBeenCalledExactlyOnceWith('huaxing', expect.objectContaining({
      cabinetNumberOverride: 'D115',
      header: expect.objectContaining({ contractNo: 'DK001', destinationCountry: '中国', transportCompany: '', tableName: '出盐田' }),
      lines: [expect.objectContaining({ filingCode: 'DK-SAMPLE', quantity: 6 }), expect.objectContaining({ quantity: 8 })],
    }), 'dk', '')
    expect(exportLoadingSheetMock.mock.calls[0]![1].header).not.toHaveProperty('factoryCarrier')
    for (const line of exportLoadingSheetMock.mock.calls[0]![1].lines) {
      expect(line).not.toHaveProperty('actualFactoryId')
      expect(line).not.toHaveProperty('factoryVersion')
    }
    expect(exportW217DraftMock).not.toHaveBeenCalled()
    expect(cabinetSearch.element.value).toBe('柜货单草稿')
    legacy.value = true
    await flushPromises()

    const w217Form = wrapper.get('form[aria-label="W 柜出货表"]')
    const headerInput = (name: string) => {
      const id = w217Form.findAll('label').find(label => label.text() === name)!.attributes('for')
      return w217Form.get<HTMLInputElement>(`input[id="${id}"]`)
    }
    async function pickHeaderOption(field: string, value: string) {
      await pickOption(w217Form.get(`button[aria-label="选择${field}"]`), value)
    }
    expect(w217Form.find('input[aria-label="选择已导出的出货单"]').exists()).toBe(false)
    expect(w217Form.text()).not.toContain('导入装箱表')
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
    expect(w217Form.findAll<HTMLInputElement>('tbody input').filter(input => input.attributes('aria-label') !== '第1行出口国家').every(input => input.element.value === '')).toBe(true)
    expect(w217Form.get<HTMLInputElement>('[aria-label="第1行出口国家"]').element.value).toBe('中国')
    await headerInput('成交方式').setValue('手填条款')
    expect(headerInput('成交方式').element.value).toBe('手填条款')
    await pickHeaderOption('成交方式', 'EXW')
    await pickHeaderOption('制表人', '谢小美')
    await pickHeaderOption('品牌', '已保存客户')
    await pickHeaderOption('运输公司', 'HMM')
    expect(companyInput.element.value).toBe('HMM')
    expect(nameInput.element.value).toBe('HMM派3T车出货如下')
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
    const history = wrapper.get('section[aria-label="已导出 W 柜出货单"]')
    expect(w217Form.element.compareDocumentPosition(history.element) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(history.findAll('tbody tr')).toHaveLength(1)
    expect(deleteW217ExportsMock).not.toHaveBeenCalled()

    wrapper.getComponent(ShippingGeneratedDocs).vm.$emit('import-w217', {
      filename: 'mail.xlsx', taskId: '', header: {
        cutoff: '2026-07-16T17:00', sheetDate: '2026-12-02', bookingNo: '000281', vessel: '测试船', voyage: '005E',
      },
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
    expect(headerInput('柜 S/O').element.value).toBe('000281')
    expect(headerInput('船名航次').element.value).toBe('测试船/005E')
    await headerInput('提单号').setValue(' 00004915 ')
    expect(nameInput.element.value).toBe('示例运输公司派3T车出货如下')
    if (entry === 'search row') await nameInput.setValue('本单手填名称')
    const headings = w217Form.findAll('thead th').map(heading => heading.text())
    const boardsColumn = headings.indexOf('板数')
    expect(boardsColumn).toBe(headings.indexOf('备注') + 1)
    await w217Form.get('[aria-label="第1行板数"]').setValue(2.5)
    const totalColumns = w217Form.findAll('tfoot th, tfoot td')
      .flatMap(cell => Array(Number(cell.attributes('colspan') ?? 1)).fill(cell.text()))
    expect(totalColumns).toContain('2.5')
    const cartons = w217Form.get<HTMLInputElement>('[aria-label="第1行箱数"]')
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
    const cbm = w217Form.get<HTMLInputElement>('input[aria-label="第1行CBM"]')
    expect(cbm.element.placeholder).toBe('1.53')
    await cbm.setValue('2.25')
    expect(w217Form.get('tfoot').text()).toContain('2.25')
    await cbm.setValue('')
    expect(w217Form.get('tfoot').text()).toContain('1.53')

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

    const row = w217Form.get('tbody tr[data-shipping-detail]')
    const spacer = row.get('button[aria-label="第 1 行下方的空白行"]')
    await spacer.trigger('click')
    expect(w217Form.find('tr[aria-label="空白分隔行"]').exists()).toBe(true)
    expect(row.element.nextElementSibling?.getAttribute('aria-label')).toBe('空白分隔行')
    expect(totalCartons()).toBe('60')
    await spacer.trigger('click')
    expect(w217Form.find('tr[aria-label="空白分隔行"]').exists()).toBe(false)
    await spacer.trigger('click')
    await w217Form.get('button[aria-label="第 8 行下方的空白行"]').trigger('click')
    await headerInput('车头注明').setValue('W 3330 车')
    const firstCountry = w217Form.get<HTMLInputElement>('input[aria-label="第1行出口国家"]').element.value
    const lastCountry = w217Form.get<HTMLInputElement>('input[aria-label="第7行出口国家"]')
    await lastCountry.setValue('巴基斯坦')
    expect(lastCountry.element.value).toBe('巴基斯坦')
    await pickOption(w217Form.get('button[aria-label="第7行选择出口国家"]'), '中国')
    expect(lastCountry.element.value).toBe('中国')
    expect(w217Form.get<HTMLInputElement>('input[aria-label="第1行出口国家"]').element.value).toBe(firstCountry)
    const wExport = entry === 'toolbar' ? toolbarButton('生成 W 柜出货单')
      : w217Form.get('[aria-label="W217 明细来源"]').findAll('button').find(button => button.text() === '导出W柜')!
    await wExport.trigger('click')
    await flushPromises()
    expect(w217Form.get('[role="status"]').text()).toContain('已开始下载 华兴-26年W3330车.xlsx')
    expect(exportW217DraftMock).toHaveBeenCalledWith('huaxing', expect.objectContaining({
      header: expect.objectContaining({
        tradeTerm: 'EXW', preparer: '谢小美', brand: '已保存客户', truckHead: 'W 3330 车',
        soNo: '000281', vesselVoyage: '测试船/005E', blNo: '00004915',
        preparedDate: entry === 'search row' ? '2026-12-02' : '2026-12-04', sheetDate: '2026-10-31',
        transportCompany: '示例运输公司', titleEdited: entry === 'search row',
        title: entry === 'search row' ? '本单手填名称' : '示例运输公司派3T车出货如下',
      }),
      lines: expect.arrayContaining([expect.objectContaining({ cartons: 48, boards: 2.5, contract: '000172' })]),
    }))
    const exported: W217Draft = exportW217DraftMock.mock.calls[0]![1]
    expect(exported.lines).toHaveLength(7)
    expect(exported.lines[0]?.blankAfter).toBe(true)
    expect(exported.lines[1]).toMatchObject({ remark: '仅有备注的续行' })
    expect(exported.lines[6]).toMatchObject({ contract: 'W217-ADD', cartons: 12, country: '中国' })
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

it('restores the selected W217 export without replacing its rates or older CBM calculation', async () => {
  const header: W217Draft['header'] = {
    recipient: '历史收件人', secondRecipient: '', truckHead: 'W217', sheetDate: '2026-12-03', title: '历史名称',
    tradeTerm: 'EXW', preparer: '谢小美', preparedDate: '2026-12-03', brand: '', tradingHouse: '', transportCompany: '',
  }
  const line: W217Line = {
    tradingHouse: '独立洋行', contract: '000004', filingCode: 'LOOSE-2', declareCode: 'A001', piecesPerCarton: null,
    quantity: 1050, cartons: 1000, boards: 0, country: '中国', grossPerCarton: 2, netPerCarton: 0, cartonVolume: 1.77,
    brand: '独立品牌', so: 'SO-001', po: '0001', shippingNote: '历史船期', remark: '历史备注',
  }
  listW217ExportsMock.mockResolvedValue([{ id: 'saved-w217', filename: '历史W217.xlsx', createdAt: '2026-12-03T17:49:00',
    truckHead: 'W217', title: header.title, sheetDate: header.sheetDate, lineCount: 1,
    filingCodes: ['LOOSE-2'], soNos: ['SO-001'], contractNos: ['000004'], exceptionReason: '' }])
  getW217DraftMock.mockResolvedValueOnce({ header, lines: [] })
  getW217ExportDraftMock.mockResolvedValueOnce({ header, lines: [line], cbmDivisor: 35.4 })
  const wrapper = mount(LegacyW217, {
    props: { factoryId: 'huaxing' }, global: { stubs: { ShippingGeneratedDocs: true } },
  })
  try {
    await flushPromises()
    const history = wrapper.getComponent(ShippingW217ExportHistory)
    await history.findAll('button').find(button => button.text() === '导入')!.trigger('click')
    await flushPromises()
    const form = wrapper.get('form[aria-label="W 柜出货表"]')
    expect(getW217ExportDraftMock).toHaveBeenCalledWith('huaxing', 'saved-w217')
    expect(form.get<HTMLInputElement>('[aria-label="第1行每箱毛重"]').element.value).toBe('2')
    expect(form.get<HTMLInputElement>('[aria-label="第1行每箱净重"]').element.value).toBe('0')
    expect(form.get<HTMLInputElement>('[aria-label="第1行品牌"]').element.value).toBe('独立品牌')
    expect(form.get('[aria-label="第1行毛重"]').text()).toBe('2000')
    expect(form.get('input[aria-label="第1行CBM"]').attributes('placeholder')).toBe('50.00')
    searchScheduleProductsMock.mockResolvedValueOnce([{ product_code: 'NEW-ITEM', contract_no: '000005', cartons: 1000, cbm: 100 }])
    await form.get('input[aria-label="搜索 W217 合同号或备案货号"]').setValue('NEW-ITEM')
    await form.findAll('button').find(button => button.text() === '搜索并添加')!.trigger('click')
    await flushPromises()
    expect(form.get('input[aria-label="第2行CBM"]').attributes('placeholder')).toBe('100.00')
  } finally {
    wrapper.unmount()
  }
})

it('fills W217 detail rows from both customer fields and preserves row-specific edits', async () => {
  const header: W217Draft['header'] = {
    recipient: '', secondRecipient: '', truckHead: 'W217', sheetDate: null, title: '', tradeTerm: 'FOB',
    preparer: '', preparedDate: null, brand: '', transportCompany: '', tradingHouse: '',
  }
  getW217DraftMock.mockResolvedValueOnce({ header, lines: [] })
  exportW217DraftMock.mockResolvedValueOnce({ blob: new Blob(['xlsx']), filename: 'W217.xlsx' })
  const saveDownload = vi.spyOn(shippingDownloads, 'downloadBlob').mockResolvedValueOnce('已下载')
  const wrapper = mount(ShippingW217SheetPanel, { props: { factoryId: 'huaxing' }, attachTo: document.body })
  const headerInput = (name: string) => {
    const id = wrapper.findAll('label').find(label => label.text() === name)!.attributes('for')
    return wrapper.get<HTMLInputElement>(`input[id="${id}"]`)
  }
  const rowInput = (row: number, name: string) => wrapper.get<HTMLInputElement>(`input[aria-label="第${row}行${name}"]`)
  const rowValues = (row: number) => ['洋行', '品牌'].map(name => rowInput(row, name).element.value)
  const click = (name: string) => wrapper.findAll('button').find(button => button.text() === name)!.trigger('click')
  try {
    await flushPromises()
    await wrapper.vm.importMailDetails({ taskId: '', filename: '邮件.xlsx', header: {}, lines: [
      { filingCode: 'A001', tradingHouse: '来源洋行一', brand: '来源品牌一', cartons: 2 },
      { filingCode: 'A002', tradingHouse: '来源洋行二', brand: '来源品牌二', cartons: 3 },
    ] })
    expect(rowValues(1)).toEqual(['来源洋行一', '来源品牌一'])
    await headerInput('洋行').setValue('迪士尼')
    await headerInput('品牌').setValue('WMU')
    expect(rowValues(1)).toEqual(['迪士尼', 'WMU'])
    expect(rowValues(2)).toEqual(['迪士尼', 'WMU'])

    await rowInput(1, '品牌').setValue('第一行自定品牌')
    await rowInput(2, '洋行').setValue('第二行自定洋行')
    const brandButton = wrapper.get('button[aria-label="选择品牌"]')
    await brandButton.trigger('keydown', { key: 'ArrowDown' })
    await flushPromises()
    const menu = new DOMWrapper(document.getElementById(brandButton.attributes('aria-controls')!)!)
    await menu.findAll('[role="menuitem"]').find(item => item.text() === '已保存客户')!.trigger('click')
    await headerInput('洋行').setValue('手填洋行')

    expect(rowValues(1)).toEqual(['手填洋行', '第一行自定品牌'])
    expect(rowValues(2)).toEqual(['第二行自定洋行', '已保存客户'])
    await click('添加明细')
    expect(rowValues(3)).toEqual(['手填洋行', '已保存客户'])
    await click('保存并下载')
    await flushPromises()
    expect(saveDownload).toHaveBeenCalledWith(expect.any(Blob), 'W217.xlsx', 'w217', 'huaxing', expect.any(Function))
    const saved: W217Draft = exportW217DraftMock.mock.calls[0]![1]
    expect(saved.header).toMatchObject({ tradingHouse: '手填洋行', brand: '已保存客户' })
    expect(saved.lines.map(line => [line.tradingHouse, line.brand])).toEqual([
      ['手填洋行', '第一行自定品牌'], ['第二行自定洋行', '已保存客户'],
    ])
  } finally {
    wrapper.unmount()
    saveDownload.mockRestore()
  }
})

it('keeps a rejected W217 file name editable and uses the saved name for preview and download', async () => {
  const record = {
    id: 'rename-w217', filename: '26年W217车.xlsx', createdAt: '2026-12-08T12:00:00', truckHead: 'W217',
    title: '建联派3T车出货如下', filingCodes: [], soNos: [], contractNos: [], exceptionReason: '',
  }
  const filename = '客户车单.xlsx'
  const blob = new Blob(['xlsx'])
  listW217ExportsMock.mockResolvedValueOnce([record])
  renameW217ExportMock.mockRejectedValueOnce(new Error('文件名包含不允许的字符。')).mockResolvedValueOnce({ filename })
  previewW217ExportMock.mockResolvedValueOnce({ filename, sheets: [{ name: '车单', rows: [['合约']] }] })
  downloadW217ExportMock.mockResolvedValueOnce({ blob, filename })
  const path = `下载/船务表格/W柜单/2026年/12月/${filename}`
  const download = vi.spyOn(shippingDownloads, 'saveShippingDownload').mockResolvedValueOnce({ message: '已保存', path })
  const wrapper = mount(ShippingW217ExportHistory, { props: { factoryId: 'huaxing' }, attachTo: document.body })
  try {
    await flushPromises()
    const button = (label: string) => wrapper.get('tbody tr').findAll('button').find(item => item.text() === label)!
    await button('改名').trigger('click')
    await flushPromises()
    const doc = new DOMWrapper(document.body)
    const dialog = doc.get('[role="dialog"]')
    const input = dialog.get<HTMLInputElement>('input')
    await input.setValue('客户/车单')
    await dialog.get('form').trigger('submit')
    await flushPromises()
    expect(input.element.value).toBe('客户/车单')
    expect(dialog.get('[role="alert"]').text()).toBe('文件名包含不允许的字符。')
    await input.setValue('客户车单')
    await dialog.get('form').trigger('submit')
    await flushPromises()
    expect(renameW217ExportMock).toHaveBeenLastCalledWith('huaxing', record.id, '客户车单')
    expect(wrapper.get('tbody tr').text()).toContain(filename)

    await button('打开').trigger('click')
    await flushPromises()
    expect(previewW217ExportMock).toHaveBeenCalledWith('huaxing', record.id)
    const preview = doc.get('[aria-label="表格预览"]')
    expect(preview.text()).toContain(filename)
    expect(preview.get('a[download]').attributes('href')).toContain(`/shipping/loading-sheets/w217/exports/${record.id}/download?factory_id=huaxing`)
    await preview.findAll('button').find(item => item.text() === '下载原文件')!.trigger('click')
    await flushPromises()
    expect(downloadW217ExportMock).toHaveBeenCalledWith('huaxing', record.id)
    expect(download).toHaveBeenCalledWith(blob, filename, 'w217', 'huaxing', expect.any(Function))
    const receipt = preview.get('[aria-label="下载回执"]')
    expect(receipt.get('code').text()).toBe(path)
    expect(receipt.get('button').text()).toBe('复制下载位置')
    expect(wrapper.get('a[download]').attributes('href')).toBe(preview.get('a[download]').attributes('href'))
  } finally {
    wrapper.unmount()
    download.mockRestore()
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

  const wrapper = mount(LegacyW217, {
    props: { factoryId: 'huaxing' }, attachTo: document.body,
    global: { stubs: { ShippingGeneratedDocs: true } },
  })
  try {
    await flushPromises()
    await flushPromises()
    expect(wrapper.text()).not.toContain('导入已导出文件')
    const w217 = wrapper.get('form[aria-label="W 柜出货表"]')
    const input = (label: string) => w217.get<HTMLInputElement>(`[aria-label="${label}"]`)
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
    const exportButton = wrapper.findAll('button').find(candidate => candidate.text() === '生成 W 柜出货单')!
    expect(exportButton.attributes('disabled')).toBeDefined()
    expect(button('导出W柜').attributes('disabled')).toBeDefined()
    expect(w217.text()).toContain('第 3 行缺少实箱数')
    expect(input('第3行箱数').element.value).toBe('')
    expect(input('第3行数量').element.value).toBe('2')
    const looseCartons = input('第3行箱数')
    const looseTotals = () => [
      ...['毛重', '净重'].map(label => w217.get(`[aria-label="第3行${label}"]`).text()),
      input('第3行CBM').element.placeholder,
    ]
    looseCartons.element.value = '1'
    await looseCartons.trigger('input')
    looseCartons.element.value = '12'
    await looseCartons.trigger('input')
    expect(exportButton.attributes('disabled')).toBeUndefined()
    expect(button('导出W柜').attributes('disabled')).toBeUndefined()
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
    const confirmImport = vi.fn()
    wrapper.getComponent(ShippingGeneratedDocs).vm.$emit('import-w217', {
      taskId: 'mail-linked-task', filename: 'mail.xlsx', header: {
        contractNo: '000002', consignee: '华登玩具制品有限公司', transportCompany: '成隆达', brandNote: 'CENTURY (CDS)', destinationCountry: '日本',
        cutoff: '2026-07-16T17:00', sheetDate: '2026-12-02', plannedShipDate: '2026-07-15', tradeTerm: 'EXW',
      },
      lines: [{ filingCode: 'PLAN-1', contract: '000002', quantity: 9, cartons: 1, po: '00007' }],
    }, confirmImport)
    await flushPromises()
    expect(confirmImport).toHaveBeenCalledOnce()
    expect(draftLoadingSheetMock).toHaveBeenCalledExactlyOnceWith('huaxing', 'mail-linked-task', 'w217')
    expect(input('第1行工厂备案货号').element.value).toBe('PLAN-1')
    expect(input('第1行数量').element.value).toBe('21')
    expect(input('第1行合约').element.value).toBe('000002')
    expect(input('第1行洋行').element.value).toBe('排期洋行')
    expect(input('第1行出口国家').element.value).toBe('日本')
    expect(input('第1行品牌').element.value).toBe('逐行品牌')
    expect(input('第1行PO').element.value).toBe('00007')
    expect(input('第1行每箱件数').element.value).toBe('')
    expect(w217.get('[aria-label="第1行毛重"]').text()).toBe('7')
    expect(w217.get('input[aria-label="第1行CBM"]').attributes('placeholder')).toBe('0.50')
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
    const confirmEmpty = vi.fn()
    wrapper.getComponent(ShippingGeneratedDocs).vm.$emit('import-w217', { taskId: '', filename: 'empty.xlsx', header: {}, lines: [] }, confirmEmpty)
    await flushPromises()
    expect(confirmEmpty).not.toHaveBeenCalled()
    expect(w217.text()).toContain('邮件信息资料没有可带入的出货明细')
  } finally {
    wrapper.unmount()
    vi.unstubAllGlobals()
  }
})

it('keeps manually selected contract rows in W217 without reapplying cargo from the original mail task', async () => {
  getW217DraftMock.mockResolvedValueOnce({ header: { title: '', transportCompany: '' }, lines: [] })
  const wrapper = mount(ShippingW217SheetPanel, { props: { factoryId: 'huaxing' }, global: { plugins: [createPinia()] } })
  try {
    await flushPromises()
    await wrapper.vm.importMailDetails({
      taskId: 'original-mail', filename: 'mail.pdf', pickedSchedule: true, header: { contractNo: '00042/10' },
      lines: [{ contract: '00042/10', filingCode: 'NEW', po: 'PO-2', quantity: 36, cartons: 3 }],
    })
    await flushPromises()
    expect(draftLoadingSheetMock).not.toHaveBeenCalled()
    expect(wrapper.get<HTMLInputElement>('input[aria-label="第1行合约"]').element.value).toBe('00042/10')
    expect(wrapper.get<HTMLInputElement>('input[aria-label="第1行PO"]').element.value).toBe('PO-2')
    expect(wrapper.get('output[aria-label="第1行数量"]').text()).toBe('36')
  } finally { wrapper.unmount() }
})

it.each(['change factory', 'unmount'] as const)('does not confirm pending W217 mail after %s', async (change) => {
  let resolveDraft!: (draft: { header: Record<string, never>; lines: [] }) => void
  draftLoadingSheetMock.mockReturnValueOnce(new Promise(resolve => { resolveDraft = resolve }))
  const wrapper = mount(ShippingW217SheetPanel, { props: { factoryId: 'huaxing' } })
  try {
    await flushPromises()
    const pending = wrapper.vm.importMailDetails({
      taskId: 'mail-still-loading', filename: '待处理邮件.xlsx', header: {}, lines: [{ filingCode: 'A001' }],
    })
    expect(draftLoadingSheetMock).toHaveBeenCalledWith('huaxing', 'mail-still-loading', 'w217')
    if (change === 'unmount') wrapper.unmount()
    else await wrapper.setProps({ factoryId: 'huakang-a' })
    resolveDraft({ header: {}, lines: [] })
    await expect(pending).resolves.toBe(false)
  } finally {
    if (change !== 'unmount') wrapper.unmount()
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
    await importMail('Maersk A/S')
    expect(title.element.value).toBe('Maersk A/S派3T车出货如下')
    await importMail('')
    expect(carrier.element.value).toBe('')
    expect(title.element.value).toBe('')
    await undo()
    expect(carrier.element.value).toBe('Maersk A/S')
    expect(title.element.value).toBe('Maersk A/S派3T车出货如下')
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
  const mountHistory = () => mount(ShippingW217ExportHistory, {
    props: { factoryId: 'huaxing' }, global: { stubs: { teleport: true } },
  })
  let history = mountHistory()
  const rows = () => history.findAll('tbody tr')
  const dots = () => rows().map(row => row.find('[aria-label="新文件"]').exists())
  try {
    await flushPromises()
    await rows()[0]!.get('input').setValue(true)
    expect(dots()).toEqual([true, true, true])
    previewW217ExportMock.mockRejectedValueOnce(new Error('无法打开'))
    const openSelected = history.findAll('button').find(button => button.text() === '打开文件')!
    await openSelected.trigger('click')
    await flushPromises()
    const failed = history.get('[role="dialog"][aria-label="表格预览"]')
    expect(failed.get('[role="alert"]').text()).toContain('打开失败')
    expect(failed.text()).toContain('下载原文件')
    expect(dots()).toEqual([true, true, true])
    await failed.trigger('keydown', { key: 'Escape' })
    previewW217ExportMock.mockResolvedValueOnce({
      filename: file.filename, sheets: [{ name: 'W217', rows: [['车单 A']] }],
    })
    await openSelected.trigger('click')
    await flushPromises()
    expect(previewW217ExportMock).toHaveBeenLastCalledWith('huaxing', 'a')
    const preview = history.get('[role="dialog"][aria-label="表格预览"]')
    expect(preview.get('table').text()).toContain('车单 A')
    await preview.trigger('keydown', { key: 'Escape' })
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
