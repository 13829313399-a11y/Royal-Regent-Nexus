import { DOMWrapper, flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import ShippingLoadingSheetPanel from '../ShippingLoadingSheetPanel.vue'
import ShippingBrandField from '../ShippingBrandField.vue'
import type { LoadingDraft } from '@/api/shippingMail'

const exportLoadingSheetMock = vi.hoisted(() => vi.fn())
const listLoadingSheetsMock = vi.hoisted(() => vi.fn())
const getNextCabinetNumberMock = vi.hoisted(() => vi.fn())
const listShippingSheetBrandsMock = vi.hoisted(() => vi.fn())

vi.mock('../shipmentWeightMappings', () => ({
  loadWeightCatalog: async () => ({
    incomplete: false,
    byCode: new Map([
      ['950590-2171173340', [{ grossPerCarton: 66, netPerCarton: 66, date: '', source: '手工' }]],
    ]),
  }),
}))

vi.mock('@/api/shippingMail', () => ({
  deleteLoadingSheet: vi.fn(),
  downloadLoadingSheet: vi.fn(),
  draftLoadingSheet: vi.fn(),
  getNextCabinetNumber: getNextCabinetNumberMock,
  exportLoadingSheet: exportLoadingSheetMock,
  getLoadingSheet: vi.fn(),
  listLoadingSheets: listLoadingSheetsMock,
  listShippingSheetBrands: listShippingSheetBrandsMock,
  lookupScheduleLines: vi.fn().mockResolvedValue([]),
  openLoadingSheet: vi.fn(),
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
    listLoadingSheetsMock.mockReset()
    listLoadingSheetsMock.mockResolvedValue([])
    listShippingSheetBrandsMock.mockReset().mockResolvedValue([])
    exportLoadingSheetMock.mockResolvedValue({ blob: new Blob(['xls-bytes']), number: 'W1' })
    getNextCabinetNumberMock.mockReset().mockResolvedValue('W1')
    vi.stubGlobal('URL', {
      createObjectURL: vi.fn().mockReturnValue('blob:mock-xls'),
      revokeObjectURL: vi.fn(),
    })
  })

  it('shows the daily preview, reports the issued number and refreshes at Shanghai midnight', async () => {
    vi.useFakeTimers({ toFake: ['Date', 'setTimeout', 'clearTimeout'] })
    vi.setSystemTime(new Date('2026-12-31T15:59:59Z'))
    getNextCabinetNumberMock.mockResolvedValueOnce('W7').mockResolvedValueOnce('W9').mockResolvedValue('W1')
    exportLoadingSheetMock.mockResolvedValue({ blob: new Blob(['xls']), number: 'W8' })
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
      expect(wrapper.emitted('notify')).toContainEqual(['柜单 W8 已生成并下载。'])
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
      }), 'dk')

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

    const palletInput = wrapper.find('input[aria-label="卡板数量"]')
    expect(palletInput.exists()).toBe(true)
    await palletInput.setValue('8')
    await flushPromises()

    const totalCells = wrapper.find('tbody tr:last-child').findAll('td')
    expect(totalCells.at(-2)?.text().trim()).toBe('8')

    await wrapper.findAll('button').find((b) => b.text().includes('导出柜货单'))!.trigger('click')
    await flushPromises()

    expect(exportLoadingSheetMock).toHaveBeenCalledTimes(1)
    const exportedDraft = exportLoadingSheetMock.mock.calls[0][1]
    expect(exportedDraft.lines[0].pallet).toBe(8)
  })

  it('uses whole cartons and weights for older drafts, live edits, totals and exports', async () => {
    const initialDraft = {
      ...SAMPLE_DRAFT,
      taskId: '',
      lines: [{
        ...SAMPLE_DRAFT.lines[0]!,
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
    const input = (label: string) => row.findAll('td')[headers.indexOf(label)]!.get<HTMLInputElement>('input')
    const wholeMeasures = () => ['件数', '毛重', '净重'].map((label) => input(label).element.value)
    expect(wholeMeasures()).toEqual(['46', '3036', '3036'])

    await input('数量').setValue('1235')
    expect(wholeMeasures()).toEqual(['48', '3168', '3168'])
    await input('数量').setValue('1200')
    await input('KG/箱（净重）').setValue('64.25')
    expect(wholeMeasures()).toEqual(['46', '3036', '2956'])
    expect(wrapper.get('tbody tr:last-child').findAll('td').slice(2, 7).map((cell) => cell.text()))
      .toEqual(['1200', '46', '3036', '2956', '2.50'])

    await wrapper.findAll('button').find((button) => button.text().includes('导出柜货单'))!.trigger('click')
    await flushPromises()
    expect(exportLoadingSheetMock.mock.calls[0]![1].lines[0]).toMatchObject({
      quantity: 1200, cartons: 46, grossWeight: 3036, netWeight: 2956, cbm: 2.5,
    })
    wrapper.unmount()
  })
})
