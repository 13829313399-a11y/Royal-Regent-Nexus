import { DOMWrapper, flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import ShippingLoadingSheetPanel from '../ShippingLoadingSheetPanel.vue'
import ShippingBrandField from '../ShippingBrandField.vue'
import type { LoadingDraft } from '@/api/shippingMail'

const exportLoadingSheetMock = vi.hoisted(() => vi.fn())
const draftLoadingSheetMock = vi.hoisted(() => vi.fn())
const listLoadingSheetsMock = vi.hoisted(() => vi.fn())
const getNextCabinetNumberMock = vi.hoisted(() => vi.fn())
const listShippingSheetBrandsMock = vi.hoisted(() => vi.fn())
const renameLoadingSheetMock = vi.hoisted(() => vi.fn())

vi.mock('../shipmentWeightMappings', () => ({
  loadWeightCatalog: async () => ({
    incomplete: false,
    byCode: new Map([
      ['950590-2171173340', [{ grossPerCarton: 66, netPerCarton: 66, date: '', source: '手工' }]],
    ]),
    sizesByCode: new Map([
      ['SIZE-001', [{ dimensions: { cartonLength: 50, cartonWidth: 40, cartonHeight: 30 }, customer: '', perCarton: '' }]],
    ]),
  }),
}))

vi.mock('@/api/shippingMail', () => ({
  deleteLoadingSheet: vi.fn(),
  downloadLoadingSheet: vi.fn(),
  draftLoadingSheet: draftLoadingSheetMock,
  getNextCabinetNumber: getNextCabinetNumberMock,
  exportLoadingSheet: exportLoadingSheetMock,
  getLoadingSheet: vi.fn(),
  listLoadingSheets: listLoadingSheetsMock,
  listShippingSheetBrands: listShippingSheetBrandsMock,
  lookupScheduleLines: vi.fn().mockResolvedValue([]),
  openLoadingSheet: vi.fn(),
  renameLoadingSheet: renameLoadingSheetMock,
  searchScheduleProducts: vi.fn().mockResolvedValue([]),
}))

vi.mock('@/api/shippingTasks', () => ({
  listShippingTasks: vi.fn().mockResolvedValue([]),
}))

const SAMPLE_DRAFT: LoadingDraft = {
  number: 'W1',
  taskId: 'task-1',
  totals: { quantity: 600, cartons: 50, grossWeight: 200, netWeight: 150, cbm: 2.5 },
  header: {
    shipper: '华兴玩具制品（河源）有限公司',
    consignee: 'FLEXPORT',
    tradingCompany: 'DK',
    soNo: '2171173340',
    contractNo: 'PE264516',
    filingCode: '950590-2171173340',
    vessel: 'OOCL LONDON',
    voyage: '124E',
    containerType: '40HQ',
    cutoff: '2026-07-11T22:00',
    sheetDate: '2026-11-24',
    preparer: '农建壮',
    brandNote: 'FLEXPORT',
    originPort: '盐田',
    transportCompany: '成隆达',
    tableName: '成隆达运输，出盐田',
    number: 'W1',
    plate: '',
    containerNo: '',
    sealNo: '',
    tareWeight: '',
    destinationCountry: '美国',
    bookingDate: '',
    photoNote: '注，要照相',
    department: 'W',
  },
  lines: [
    {
      id: 'line-1',
      tradingCompany: 'DK',
      contract: 'PE264516',
      filingCode: '950590-2171173340',
      declareCode: '950590-2171173340',
      coefficient: 12,
      quantity: 600,
      cartons: 50,
      grossWeight: 200,
      netWeight: 150,
      cbm: 2.5,
      category: '塑胶',
      grossPerCarton: 4,
      netPerCarton: 3,
      description: '万圣节装饰品 (HS 9505.90)',
      department: 'W',
      pallet: null,
      cartonMark: 'FLXCB-1712593',
    },
  ],
}

describe('ShippingLoadingSheetPanel', () => {
  beforeEach(() => {
    exportLoadingSheetMock.mockReset()
    draftLoadingSheetMock.mockReset()
    listLoadingSheetsMock.mockReset()
    listLoadingSheetsMock.mockResolvedValue([])
    listShippingSheetBrandsMock.mockReset().mockResolvedValue([])
    exportLoadingSheetMock.mockResolvedValue({ blob: new Blob(['xls-bytes']), filename: 'DK盐田W1柜.xls', number: 'W1' })
    getNextCabinetNumberMock.mockReset().mockResolvedValue('W1')
    vi.stubGlobal('URL', {
      createObjectURL: vi.fn().mockReturnValue('blob:mock-xls'),
      revokeObjectURL: vi.fn(),
    })
  })

  it('keeps the Huaxing DK toy category through a late schedule and sends it on export', async () => {
    let resolveSchedule!: (draft: LoadingDraft) => void
    draftLoadingSheetMock.mockReturnValueOnce(new Promise<LoadingDraft>(resolve => { resolveSchedule = resolve }))
    const wrapper = mount(ShippingLoadingSheetPanel, {
      props: { factoryId: 'huaxing', initialDraft: SAMPLE_DRAFT }, attachTo: document.body,
    })
    try {
      await flushPromises()
      const category = (row: number) => wrapper.get<HTMLInputElement>(`input[aria-label="第${row}行玩具类别"]`)
      expect(category(1).element.value).toBe('塑胶')
      await wrapper.get('button[aria-label="第1行选择玩具类别"]').trigger('keydown', { key: 'Enter' })
      await flushPromises()
      const items = [...document.querySelectorAll<HTMLElement>('[aria-label="玩具类别选项"] [role="menuitem"]')]
      expect(items.map(item => item.textContent?.trim())).toEqual(['塑胶', '车缝'])
      items[1]!.click()
      await flushPromises()
      resolveSchedule(SAMPLE_DRAFT)
      await flushPromises()
      expect(category(1).element.value).toBe('车缝')
      await wrapper.findAll('button').find(b => b.text() === '添加明细')!.trigger('click')
      expect(category(2).element.value).toBe('塑胶')
      await category(2).setValue('手填类别')
      await wrapper.findAll('button').find(b => b.text() === '导出柜货单')!.trigger('click')
      await flushPromises()
      expect(exportLoadingSheetMock.mock.calls[0]?.[1].lines).toMatchObject([{ category: '车缝' }, { category: '手填类别' }])
    } finally {
      wrapper.unmount()
    }
  })

  it('retains imported and manually cleared brands when the schedule arrives', async () => {
    const first = { ...SAMPLE_DRAFT.lines[0]!, filingCode: 'ITEM-A', brand: '邮件品牌甲' }
    const second = { ...first, id: 'row-2', filingCode: 'ITEM-B', brand: '邮件品牌乙' }
    const initialDraft = { ...SAMPLE_DRAFT, taskId: 'mail-schedule', lines: [first, second] }
    let resolveSchedule!: (draft: LoadingDraft) => void
    draftLoadingSheetMock.mockReturnValueOnce(new Promise<LoadingDraft>(resolve => { resolveSchedule = resolve }))
    const wrapper = mount(ShippingLoadingSheetPanel, { props: { factoryId: 'huaxing', initialDraft } })
    const brand = (row: number) => wrapper.get<HTMLInputElement>(`input[aria-label="第${row}行品牌"]`)
    try {
      await flushPromises()
      expect(brand(1).element.value).toBe('邮件品牌甲')
      await brand(2).setValue('')
      resolveSchedule({ ...initialDraft, lines: [{ ...first, brand: '排期品牌甲' }, { ...second, brand: '排期品牌乙' }] })
      await flushPromises()
      expect(brand(1).element.value).toBe('邮件品牌甲')
      expect(brand(2).element.value).toBe('')
    } finally {
      wrapper.unmount()
    }
  })

  it('shows the daily preview, reports the issued number and refreshes at Shanghai midnight', async () => {
    vi.useFakeTimers({ toFake: ['Date', 'setTimeout', 'clearTimeout'] })
    vi.setSystemTime(new Date('2026-12-31T15:59:59Z'))
    getNextCabinetNumberMock.mockResolvedValueOnce('W7').mockResolvedValueOnce('W9').mockResolvedValue('W1')
    exportLoadingSheetMock.mockResolvedValue({ blob: new Blob(['xls']), filename: 'DK盐田W8柜.xls', number: 'W8' })
    const wrapper = mount(ShippingLoadingSheetPanel, {
      props: { factoryId: 'huaxing', initialDraft: structuredClone(SAMPLE_DRAFT) },
    })
    try {
      await flushPromises()
      const field = wrapper.get('input[placeholder="生成时自动编号"]')
      expect(field.attributes('readonly')).toBeDefined()
      expect((field.element as HTMLInputElement).value).toBe('W7')
      await wrapper.findAll('button').find(button => button.text().includes('导出柜货单'))!.trigger('click')
      await flushPromises()
      expect(wrapper.emitted('notify')).toContainEqual(['柜单 W8 已生成。已开始下载 DK盐田W8柜.xls'])
      expect((field.element as HTMLInputElement).value).toBe('W9')
      await vi.advanceTimersByTimeAsync(1000)
      expect((field.element as HTMLInputElement).value).toBe('W1')
    } finally {
      wrapper.unmount()
      vi.useRealTimers()
    }
  })

  it('filters hidden brand suggestions while retaining the entered brand and exporting the selected brand', async () => {
    listShippingSheetBrandsMock.mockResolvedValueOnce([
      'SALLING GROUP A/S', 'Simba Dickie Toys HK Ltd.', 'ROSS', 'WMU', 'CENTURY (CDS)',
      '360', '彩星', '迪士尼', '施信（SEASONS）', '银辉', 'EDU', 'MMI', 'TMAX',
      'Barter', 'BuzzBee', 'Dickie', 'MAXX', 'Shushupapa', 'ZURU',
    ])
    const wrapper = mount(ShippingLoadingSheetPanel, {
      attachTo: document.body,
      props: { factoryId: 'huaxing', initialDraft: JSON.parse(JSON.stringify(SAMPLE_DRAFT)) },
    })
    try {
      await flushPromises()

      const brandField = wrapper.getComponent(ShippingBrandField)
      expect(brandField.get('input').element.value).toBe('FLEXPORT')
      await brandField.get('input').setValue('WMU')
      const trigger = brandField.get('button[aria-label="选择品牌"]')
      await trigger.trigger('keydown', { key: 'Enter' })
      await flushPromises()

      expect(trigger.attributes('aria-expanded')).toBe('true')
      const menu = new DOMWrapper(document.getElementById(trigger.attributes('aria-controls'))!)
      const options = menu.findAll('[role="menuitem"]')
      expect(options.map(option => option.text())).toEqual(['SALLING GROUP A/S', 'Simba Dickie Toys HK Ltd.'])
      expect(brandField.get('input').element.value).toBe('WMU')
      await options[1]!.trigger('click')
      expect(brandField.get('input').element.value).toBe('Simba Dickie Toys HK Ltd.')

      await wrapper.findAll('button').find(button => button.text().includes('导出柜货单'))!.trigger('click')
      await flushPromises()
      expect(exportLoadingSheetMock).toHaveBeenCalledWith('huaxing', expect.objectContaining({
        header: expect.objectContaining({ brandNote: 'Simba Dickie Toys HK Ltd.' }),
      }), 'dk', '')

      listShippingSheetBrandsMock.mockResolvedValue([
        '新客户品牌', ' 新客户品牌 ', 'edu', 'Barter (barter)', 'SEASONS（施信）',
        'ｗｍｕ', 'CENTURY  ( CDS )', 'ＲＯＳＳ',
      ])
      await trigger.trigger('keydown', { key: 'Enter' })
      await flushPromises()
      const refreshedMenu = new DOMWrapper(document.getElementById(trigger.attributes('aria-controls'))!)
      const refreshedOptions = refreshedMenu.findAll('[role="menuitem"]')
      expect(refreshedOptions.map(option => option.text())).toEqual(['新客户品牌'])
      expect(listShippingSheetBrandsMock).toHaveBeenLastCalledWith('huaxing')
      await refreshedOptions[0]!.trigger('click')
      expect(brandField.get('input').element.value).toBe('新客户品牌')
    } finally {
      wrapper.unmount()
    }
  })

  it('renames the selected cabinet without changing another record with the same filename', async () => {
    const record = { id: 'rename-dk-1', number: 'W11', filename: 'DK盐田W11柜.xls', sheetDate: '2026-12-08', createdAt: '2026-12-08T12:00:00' }
    listLoadingSheetsMock.mockResolvedValueOnce([record, { ...record, id: 'rename-dk-2' }])
    renameLoadingSheetMock.mockResolvedValueOnce({ filename: '客户柜单.xls' })
    const wrapper = mount(ShippingLoadingSheetPanel, { attachTo: document.body, props: { factoryId: 'huaxing' } })
    try {
      await flushPromises()
      await wrapper.findAll('button').filter(button => button.text() === '改名')[1]!.trigger('click')
      await flushPromises()
      const dialog = new DOMWrapper(document.body).get('[role="dialog"]')
      const input = dialog.get<HTMLInputElement>('input')
      expect(input.element.value).toBe(record.filename)
      await input.setValue('客户柜单')
      await dialog.get('form').trigger('submit')
      await flushPromises()
      expect(renameLoadingSheetMock).toHaveBeenCalledExactlyOnceWith('huaxing', 'rename-dk-2', '客户柜单')
      expect(wrapper.findAll('input[type="checkbox"]').map(checkbox => checkbox.attributes('aria-label'))).toEqual([
        '全选已导出柜货单', '选择 DK盐田W11柜.xls', '选择 客户柜单.xls',
      ])
    } finally {
      wrapper.unmount()
    }
  })

  it('renders 卡板数量 beside 部门, totals it live, and sends pallet count on export', async () => {
    const wrapper = mount(ShippingLoadingSheetPanel, {
      props: {
        factoryId: 'huaxing',
        initialDraft: JSON.parse(JSON.stringify(SAMPLE_DRAFT)),
      },
    })

    await flushPromises()

    const headers = wrapper.findAll('thead th').map((th) => th.text().trim())
    const deptIdx = headers.indexOf('部门')
    expect(deptIdx).toBeGreaterThan(-1)
    expect(headers[deptIdx + 1]).toBe('卡板数量')
    expect(headers[deptIdx + 2]).toBe('插入空行')

    const palletInput = wrapper.find('input[aria-label="卡板数量"]')
    expect(palletInput.exists()).toBe(true)
    await palletInput.setValue('8')
    await flushPromises()

    const totalCells = wrapper.find('tbody tr:last-child').findAll('td')
    expect(totalCells.at(-2)?.text().trim()).toBe('8')

    await wrapper.findAll('button').find(button => button.text() === '添加明细')!.trigger('click')
    const firstRow = wrapper.get('tr[data-shipping-detail]')
    const spacer = firstRow.get('button[aria-label="第 1 行下方的空白行"]')
    await spacer.trigger('click')
    expect(firstRow.element.nextElementSibling?.getAttribute('aria-label')).toBe('空白分隔行')
    expect(wrapper.findAll('tr[data-shipping-detail]')).toHaveLength(2)
    expect(wrapper.findAll('button[aria-label="第 2 行下方的空白行"]')).toHaveLength(1)
    const trailingSpacer = wrapper.get('button[aria-label="明细末尾的空白行"]')
    await trailingSpacer.trigger('click')
    expect(wrapper.findAll('tr[data-shipping-detail]')[1]!.element.nextElementSibling?.getAttribute('aria-label')).toBe('空白分隔行')
    await trailingSpacer.trigger('click')
    expect(spacer.attributes('aria-pressed')).toBe('true')

    await wrapper.findAll('button').find((b) => b.text().includes('导出柜货单'))!.trigger('click')
    await flushPromises()

    expect(exportLoadingSheetMock).toHaveBeenCalledTimes(1)
    const exportedDraft = exportLoadingSheetMock.mock.calls[0][1]
    expect(exportedDraft.lines[0].pallet).toBe(8)
    expect(exportedDraft.lines[0].blankAfter).toBe(true)
  })

  it('uses whole cartons and weights for older drafts, live edits, totals and exports', async () => {
    const initialDraft = {
      ...SAMPLE_DRAFT,
      taskId: '',
      header: { ...SAMPLE_DRAFT.header, tradingCompany: '' },
      lines: [{
        ...SAMPLE_DRAFT.lines[0]!,
        tradingCompany: '已保存的逐行洋行',
        coefficient: 26,
        quantity: 1200,
        cartons: 46.154,
        grossPerCarton: 66,
        netPerCarton: 66,
        grossWeight: 3046,
        netWeight: 3046,
      }],
    }
    const wrapper = mount(ShippingLoadingSheetPanel, { props: { factoryId: 'huaxing', initialDraft } })
    await flushPromises()

    const headers = wrapper.findAll('thead th').map((th) => th.text())
    const row = wrapper.get('tbody tr')
    const label = wrapper.findAll('label').find(label => label.text().trim() === '洋行')!
    const headerTradingHouse = wrapper.get<HTMLInputElement>(`input[id="${label.attributes('for')}"]`)
    await headerTradingHouse.setValue('自定义洋行')
    expect(row.get<HTMLInputElement>('input[aria-label="第1行洋行"]').element.value).toBe('已保存的逐行洋行')
    const input = (label: string) => row.findAll('td')[headers.indexOf(label)]!.get<HTMLInputElement>('input')
    const wholeMeasures = () => ['箱数', '毛重', '净重'].map((label) => input(label).element.value)
    expect(wholeMeasures()).toEqual(['46', '3036', '3036'])

    await input('数量').setValue('1235')
    expect(wholeMeasures()).toEqual(['48', '3168', '3168'])
    await input('数量').setValue('1200')
    await input('KG/箱（净重）').setValue('64.25')
    expect(wholeMeasures()).toEqual(['46', '3036', '2956'])
    expect(wrapper.get('tbody tr:last-child').findAll('td').slice(2, 7).map((cell) => cell.text()))
      .toEqual(['1200', '46', '3036', '2956', '2.50'])

    const cartons = wrapper.get<HTMLInputElement>('input[aria-label="第1行箱数"]')
    expect(cartons.element.readOnly).toBe(false)
    await cartons.setValue('50')
    await cartons.setValue('')
    await cartons.trigger('blur')
    expect(wholeMeasures()).toEqual(['46', '3036', '2956'])
    await cartons.setValue('50')
    await input('数量').setValue('1350')
    expect(wholeMeasures()).toEqual(['50', '3300', '3213'])
    expect(wrapper.get('tbody tr:last-child').findAll('td').slice(2, 7).map((cell) => cell.text()))
      .toEqual(['1350', '50', '3300', '3213', '2.72'])

    const cbm = row.get<HTMLInputElement>('input[aria-label="第1行CBM"]')
    const totalCbm = () => wrapper.get('tbody tr:last-child').findAll('td')[6]!.text()
    expect(cbm.element.placeholder).toBe('2.72')
    await cbm.setValue('0')
    expect(totalCbm()).toBe('0.00')
    await cbm.setValue('')
    expect(totalCbm()).toBe('2.72')
    await cbm.setValue('5.126')
    await cartons.setValue('55')
    expect(totalCbm()).toBe('5.13')
    await wrapper.findAll('button').find((button) => button.text().includes('导出柜货单'))!.trigger('click')
    await flushPromises()
    expect(exportLoadingSheetMock.mock.calls[0]![1].header.tradingCompany).toBe('自定义洋行')
    const exportedLine = exportLoadingSheetMock.mock.calls[0]![1].lines[0]
    expect(exportedLine).toMatchObject({
      quantity: 1350, cartons: 55, cartonsEdited: true, grossWeight: 3630, netWeight: 3534, cbmOverride: 5.126,
    })
    expect(exportedLine.cbm).toBeCloseTo(2.5 / 46 * 55, 9)
    wrapper.unmount()
  })

  it('uses the exact mapped carton size for the total and keeps it in the export draft', async () => {
    const initialDraft = {
      ...SAMPLE_DRAFT, taskId: '', lines: [{
        ...SAMPLE_DRAFT.lines[0]!, filingCode: 'SIZE-001', cartons: 60,
      }],
    }
    const wrapper = mount(ShippingLoadingSheetPanel, { props: { factoryId: 'huaxing', initialDraft } })
    await flushPromises()
    const cbm = wrapper.get<HTMLInputElement>('input[aria-label="第1行CBM"]')
    expect(cbm.element.placeholder).toBe('3.60')
    await wrapper.get('input[aria-label="第1行箱数"]').setValue('20')
    expect(cbm.element.placeholder).toBe('1.20')
    await wrapper.findAll('button').find(button => button.text().includes('导出柜货单'))!.trigger('click')
    await flushPromises()
    expect(exportLoadingSheetMock.mock.calls[0]![1].lines[0]).toMatchObject({
      cartons: 20, cartonDimensions: { cartonLength: 50, cartonWidth: 40, cartonHeight: 30 },
    })
    await wrapper.get('input[aria-label="第1行备案货号"]').setValue('size-001')
    expect(cbm.element.placeholder).not.toBe('1.20')
    wrapper.unmount()
  })

  it('accepts a carton count when an imported row has no count or packing quantity', async () => {
    const initialDraft = {
      ...SAMPLE_DRAFT, taskId: '', lines: [{
        ...SAMPLE_DRAFT.lines[0]!, quantity: 12000, coefficient: null, cartons: null,
        grossWeight: null, netWeight: null, cbm: 2.5,
      }],
    }
    const wrapper = mount(ShippingLoadingSheetPanel, { props: { factoryId: 'huaxing', initialDraft } })
    await flushPromises()
    const cartons = wrapper.get<HTMLInputElement>('input[aria-label="第1行箱数"]')
    expect(cartons.element.value).toBe('')
    await cartons.trigger('focus')
    await cartons.setValue('1')
    await cartons.setValue('12')
    await cartons.setValue('120')
    await cartons.trigger('blur')
    await wrapper.findAll('button').find(button => button.text().includes('导出柜货单'))!.trigger('click')
    await flushPromises()
    expect(exportLoadingSheetMock.mock.calls[0]![1].lines[0]).toMatchObject({
      quantity: 12000, cartons: 120, grossWeight: 7920, netWeight: 7920, cbm: 2.5,
    })
    wrapper.unmount()
  })
})
