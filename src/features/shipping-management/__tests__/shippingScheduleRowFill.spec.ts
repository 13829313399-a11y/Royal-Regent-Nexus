import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { ShippingScheduleRow } from '@/api/shippingMail'
import ShippingBulkTruckSheetPanel from '../ShippingBulkTruckSheetPanel.vue'
import ShippingLoadingSheetPanel from '../ShippingLoadingSheetPanel.vue'
import ShippingW217SheetPanel from '../ShippingW217SheetPanel.vue'

const listScheduleRowsMock = vi.hoisted(() => vi.fn())
const draftLoadingSheetMock = vi.hoisted(() => vi.fn())
const draftBulkTruckSheetMock = vi.hoisted(() => vi.fn())
const exportLoadingSheetMock = vi.hoisted(() => vi.fn())
const exportBulkTruckSheetMock = vi.hoisted(() => vi.fn())
const exportW217DraftMock = vi.hoisted(() => vi.fn())

vi.mock('../shipmentWeightMappings', () => ({
  loadWeightCatalog: async () => ({
    incomplete: false,
    byCode: new Map([
      ['A 001', [{ grossPerCarton: 10.5, netPerCarton: 8, date: '', source: '手工' }]],
    ]),
    sizesByCode: new Map([
      ['VOLUME-ONLY', [{ dimensions: { cbmPerCarton: 0.2 }, customer: '', perCarton: '' }]],
    ]),
  }),
}))

vi.mock('@/api/shippingMail', async importOriginal => ({
  ...await importOriginal<typeof import('@/api/shippingMail')>(),
  listScheduleRows: listScheduleRowsMock,
  draftLoadingSheet: draftLoadingSheetMock,
  exportLoadingSheet: exportLoadingSheetMock,
  getNextCabinetNumber: vi.fn().mockResolvedValue('W1'),
  draftBulkTruckSheet: draftBulkTruckSheetMock,
  exportBulkTruckSheet: exportBulkTruckSheetMock,
  listLoadingSheets: vi.fn().mockResolvedValue([]),
  getW217Draft: vi.fn().mockResolvedValue({ header: { title: '', brand: '', transportCompany: '', truckHead: 'W218' }, lines: [] }),
  exportW217Draft: exportW217DraftMock,
}))
vi.mock('../downloadBlob', () => ({ downloadBlob: vi.fn().mockResolvedValue('已下载') }))

const cargo: ShippingScheduleRow = {
  task_id: 'plan-1', so_number: 'SO-123', customer: '排期洋行', container_type: '散货', port: '盐田',
  destination_country: '德国', planned_ship_date: '2026-12-18', si_deadline: '', cutoff_date: '', status: 'review',
  contract_no: '00012', product_code: 'A 001', declare_code: 'DECL-001', product_name: '排期货名', brand: '排期品牌',
  customer_po: '0007', quantity: 192, cartons: 12, packing: 16, gross_weight: 120, net_weight: 98, cbm: 1.2,
  order_date: '', inspection_date: '', requested_ship_date: '', sales_order_no: 'SO-123', standard: '', remark: '排期备注',
}

const field = (wrapper: Pick<VueWrapper, 'get'>, name: string) => wrapper.get<HTMLInputElement>(`input[aria-label="${name}"]`)
const rowValues = (wrapper: VueWrapper, index = 0) => wrapper.findAll('tbody tr')[index]!.findAll<HTMLInputElement>('input').map(input => input.element.value)
const result = (...rows: ShippingScheduleRow[]) => ({ rows, tasks: rows.length })
const tradingHouseCases = [
  { name: 'DK cabinet', panel: ShippingLoadingSheetPanel, code: '第1行备案货号', contract: '合同号',
    draftMock: draftLoadingSheetMock, exportMock: exportLoadingSheetMock, exportLabel: '导出柜货单', key: 'tradingCompany' },
  { name: 'bulk truck', panel: ShippingBulkTruckSheetPanel, code: '第1行工厂备案货号', contract: '合同号',
    draftMock: draftBulkTruckSheetMock, exportMock: exportBulkTruckSheetMock, exportLabel: '导出发货表', key: 'tradingHouse' },
  { name: 'W217', panel: ShippingW217SheetPanel, code: '第1行工厂备案货号', contract: '合约',
    draftMock: null, exportMock: exportW217DraftMock, exportLabel: '保存并下载', key: 'tradingHouse' },
] as const

beforeEach(() => {
  listScheduleRowsMock.mockReset()
  draftLoadingSheetMock.mockReset()
  draftBulkTruckSheetMock.mockReset()
  vi.stubGlobal('localStorage', { getItem: vi.fn().mockReturnValue(null), setItem: vi.fn() })
})
afterEach(() => vi.unstubAllGlobals())

it.each(tradingHouseCases)('edits each $name trading house and brand independently and exports the row values', async ({
  panel, code, contract, draftMock, exportMock, exportLabel, key,
}) => {
  listScheduleRowsMock.mockResolvedValueOnce(result(cargo))
  draftMock?.mockResolvedValueOnce({
    number: 'W1', taskId: 'plan-1', totals: {},
    header: { number: 'W1', contractNo: '', tableName: '试单', soNo: 'SO-123', tradeTerm: 'FOB' },
    lines: [],
  })
  exportMock.mockReset().mockResolvedValue({ blob: new Blob(), filename: 'test.xls', number: 'W1' })
  const wrapper = mount(panel, {
    props: { factoryId: 'huaxing' }, global: { stubs: { ShippingTruckExportHistory: true } }, attachTo: document.body,
  })
  try {
    await flushPromises()
    const first = field(wrapper, '第1行洋行')
    const firstBrand = field(wrapper, '第1行品牌')
    expect(firstBrand.element.readOnly).toBe(false)
    await first.setValue('第一行自定义洋行')
    await firstBrand.setValue('第一行品牌')
    await field(wrapper, `第1行${contract}`).setValue('00012')
    await field(wrapper, code).setValue('A 001')
    await flushPromises()
    expect(first.element.value).toBe('第一行自定义洋行')
    expect(first.attributes('title')).toBe('第一行自定义洋行')
    expect(firstBrand.element.value).toBe('第一行品牌')

    await wrapper.findAll('button').find(button => button.text() === '添加明细')!.trigger('click')
    const second = field(wrapper, '第2行洋行')
    await field(wrapper, `第2行${contract}`).setValue('00013')
    await field(wrapper, '第2行品牌').setValue('第二行品牌')
    expect(firstBrand.element.value).toBe('第一行品牌')
    const label = wrapper.findAll('label').find(label => label.text().trim().startsWith('洋行'))!
    const header = wrapper.get<HTMLInputElement>(`input[id="${label.attributes('for')}"]`)
    await header.setValue('360')
    expect(first.element.value).toBe('第一行自定义洋行')
    expect(second.element.value).toBe('360')
    await wrapper.get('button[aria-label="第2行选择洋行"]').trigger('keydown', { key: 'Enter' })
    await flushPromises()
    const menu = document.querySelector('[aria-label="第2行洋行选项"]')!
    const candidate = [...menu.querySelectorAll<HTMLElement>('[role="menuitem"]')].find(item => item.textContent?.trim() === '360')!
    candidate.click()
    await flushPromises()
    await header.setValue('EDU')
    expect(second.element.value).toBe('360')
    expect(first.element.value).toBe('第一行自定义洋行')
    expect(header.element.value).toBe('EDU')

    await wrapper.findAll('button').find(button => button.text() === exportLabel)!.trigger('click')
    await flushPromises()
    expect(exportMock.mock.calls[0]?.[1].lines.map((line: Record<string, string>) => [line[key], line.brand]))
      .toEqual([['第一行自定义洋行', '第一行品牌'], ['360', '第二行品牌']])
  } finally {
    wrapper.unmount()
  }
})

describe('fill a shipment row by exact contract and filing code', () => {
  it.each(tradingHouseCases)('fills $name CBM by exact filing code and lets manual totals take precedence', async ({
    panel, code, contract, draftMock, exportMock, exportLabel,
  }) => {
    listScheduleRowsMock.mockResolvedValueOnce(result({ ...cargo, product_code: 'VOLUME-ONLY', cbm: 0.72 }))
    draftMock?.mockResolvedValueOnce({
      number: 'W1', taskId: 'plan-1', totals: {},
      header: { number: 'W1', contractNo: '', tableName: '试单', soNo: 'SO-123', tradeTerm: 'FOB' },
      lines: [],
    })
    exportMock.mockReset().mockResolvedValue({ blob: new Blob(), filename: 'test.xls', number: 'W1' })
    const wrapper = mount(panel, {
      props: { factoryId: 'huaxing' }, global: { stubs: { ShippingTruckExportHistory: true } }, attachTo: document.body,
    })
    try {
      await flushPromises()
      await field(wrapper, `第1行${contract}`).setValue('00012')
      await field(wrapper, code).setValue('VOLUME-ONLY')
      await flushPromises()
      const cbm = field(wrapper, '第1行CBM')
      expect(cbm.element.placeholder).toBe('2.40')
      await field(wrapper, '第1行箱数').setValue('6')
      expect(cbm.element.placeholder).toBe('1.20')
      await cbm.setValue('1.125')
      await wrapper.findAll('button').find(button => button.text() === exportLabel)!.trigger('click')
      await flushPromises()
      expect(exportMock.mock.calls[0]?.[1].lines[0]).toMatchObject({
        cartons: 6, cartonDimensions: { cbmPerCarton: 0.2 }, cbmOverride: 1.125,
      })
      await cbm.setValue('')
      expect(cbm.element.value).toBe('')
      expect(cbm.element.placeholder).toBe('1.20')
    } finally {
      wrapper.unmount()
    }
  })

  it('fills the same W217 row on Enter and keeps the carton formulas', async () => {
    listScheduleRowsMock.mockResolvedValueOnce(result(cargo, { ...cargo, contract_no: '12', quantity: 999 }))
    const wrapper = mount(ShippingW217SheetPanel, { props: { factoryId: 'huaxing' } })
    try {
      await flushPromises()
      await field(wrapper, '第1行板数').setValue('2')
      await field(wrapper, '第1行合约').setValue(' 00012 ')
      expect(listScheduleRowsMock).not.toHaveBeenCalled()
      const code = field(wrapper, '第1行工厂备案货号')
      code.element.value = 'a 001'
      await code.trigger('input')
      expect(listScheduleRowsMock).not.toHaveBeenCalled()
      await code.trigger('keydown', { key: 'Enter' })
      await flushPromises()

      expect(listScheduleRowsMock).toHaveBeenCalledExactlyOnceWith('huaxing', { contract_no: '00012', product_code: 'a 001' })
      expect(wrapper.findAll('tbody tr')).toHaveLength(1)
      expect(code.element.value).toBe('a 001')
      expect(field(wrapper, '第1行出货申报货号').element.value).toBe('DECL-001')
      expect(field(wrapper, '第1行洋行').element.value).toBe('排期洋行')
      expect(field(wrapper, '第1行板数').element.value).toBe('2')
      expect(field(wrapper, '第1行每箱件数').element.value).toBe('16')
      expect(wrapper.get('[aria-label="第1行数量"]').text()).toBe('192')
      expect(wrapper.get('[aria-label="第1行毛重"]').text()).toBe('')
      expect(wrapper.get('[aria-label="第1行净重"]').text()).toBe('')
      expect(wrapper.get('tbody [role="status"]').text()).toBe('已带入工厂排期')
      code.element.value = 'A 001'
      await code.trigger('input')
      expect(wrapper.get('[aria-label="第1行毛重"]').text()).toBe('126')
      expect(wrapper.get('[aria-label="第1行净重"]').text()).toBe('96')
      expect(wrapper.get('input[aria-label="第1行CBM"]').attributes('placeholder')).toBe('1.20')
    } finally {
      wrapper.unmount()
    }
  })

  it('preserves manual values on a miss, and uses the selected schedule when both numbers match several rows', async () => {
    const alternative = { ...cargo, task_id: 'plan-2', port: '蛇口', country: '日本' }
    const duplicate = { ...cargo, task_id: 'plan-3' }
    listScheduleRowsMock.mockResolvedValueOnce(result()).mockResolvedValueOnce(result(cargo, alternative, duplicate))
    const wrapper = mount(ShippingW217SheetPanel, { props: { factoryId: 'huaxing' } })
    try {
      await flushPromises()
      await field(wrapper, '第1行数量').setValue('18')
      await field(wrapper, '第1行合约').setValue('00012')
      const code = field(wrapper, '第1行工厂备案货号')
      await code.setValue('UNKNOWN')
      await flushPromises()
      expect(code.element.value).toBe('UNKNOWN')
      expect(field(wrapper, '第1行数量').element.value).toBe('18')
      expect(wrapper.get('tbody [role="status"]').text()).toBe('未找到双号匹配的排期')

      await code.setValue('A 001')
      await flushPromises()
      expect(field(wrapper, '第1行数量').element.value).toBe('18')
      const choice = wrapper.get('select[aria-label="第1行选择匹配排期"]')
      const options = choice.findAll<HTMLOptionElement>('option')
      expect(options.map(option => option.element.disabled)).toEqual([true, true, false, true])
      expect(options[2]!.text()).toContain('蛇口')
      await choice.setValue('1')
      await flushPromises()
      expect(wrapper.get('[aria-label="第1行数量"]').text()).toBe('192')
      expect(field(wrapper, '第1行出口国家').element.value).toBe('日本')
      expect(wrapper.findAll('tbody tr')).toHaveLength(1)
    } finally {
      wrapper.unmount()
    }
  })

  it('ignores stale responses after the row identifiers change', async () => {
    let completeFirst!: (value: ReturnType<typeof result>) => void
    const firstResponse = new Promise<ReturnType<typeof result>>(resolve => { completeFirst = resolve })
    listScheduleRowsMock.mockReturnValueOnce(firstResponse).mockResolvedValueOnce(result({ ...cargo, product_code: 'A 002', quantity: 40, packing: 10, cartons: 4 }))
    const wrapper = mount(ShippingW217SheetPanel, { props: { factoryId: 'huaxing' } })
    try {
      await flushPromises()
      await field(wrapper, '第1行合约').setValue('00012')
      const code = field(wrapper, '第1行工厂备案货号')
      await code.setValue('A 001')
      expect(wrapper.get('tbody [role="status"]').text()).toContain('正在核对')
      await code.setValue('A 002')
      await flushPromises()
      completeFirst(result(cargo))
      await flushPromises()
      expect(code.element.value).toBe('A 002')
      expect(wrapper.get('[aria-label="第1行数量"]').text()).toBe('40')
    } finally {
      wrapper.unmount()
    }
  })

  it.each([
    { name: 'DK cabinet', panel: ShippingLoadingSheetPanel, mockDraft: draftLoadingSheetMock, codeLabel: '第1行备案货号', declareLabel: '第1行走货申报货号' },
    { name: 'bulk truck', panel: ShippingBulkTruckSheetPanel, mockDraft: draftBulkTruckSheetMock, codeLabel: '第1行工厂备案货号', declareLabel: '第1行出货申报货号' },
  ])('starts an empty $name draft from the matched row only', async ({ panel, mockDraft, codeLabel, declareLabel }) => {
    listScheduleRowsMock.mockResolvedValueOnce(result(cargo)).mockResolvedValueOnce(result())
    mockDraft.mockResolvedValueOnce({
      number: 'W1', taskId: 'plan-1', totals: {},
      header: { number: 'W1', contractNo: 'DIFFERENT', tableName: '试单', soNo: 'SO-123', tradeTerm: 'FOB' },
      lines: [{ filingCode: 'OTHER-ITEM-ON-THE-SAME-TASK' }],
    })
    const wrapper = mount(panel, { props: { factoryId: 'huaxing' }, global: { stubs: { ShippingTruckExportHistory: true } } })
    try {
      await flushPromises()
      await field(wrapper, '第1行合同号').setValue('00012')
      expect(mockDraft).not.toHaveBeenCalled()
      await field(wrapper, codeLabel).setValue('A 001')
      await flushPromises()

      expect(mockDraft).toHaveBeenCalledExactlyOnceWith('huaxing', 'plan-1')
      expect(wrapper.findAll('tbody input[aria-label$="行合同号"]')).toHaveLength(1)
      expect(rowValues(wrapper)).toEqual(expect.arrayContaining(['00012', 'A 001', 'DECL-001', '192', '12', '126', '96', '0007']))
      expect(wrapper.get('input[aria-label="第1行CBM"]').attributes('placeholder')).toBe('1.20')
      expect(rowValues(wrapper)).not.toContain('OTHER-ITEM-ON-THE-SAME-TASK')
      expect(wrapper.get('tbody [role="status"]').text()).toBe('已带入工厂排期')
      const declareCode = field(wrapper, declareLabel)
      await declareCode.setValue('DECL-NEW')
      expect(field(wrapper, codeLabel).element.value).toBe('A 001')
      expect(listScheduleRowsMock).toHaveBeenCalledTimes(1)
      await field(wrapper, codeLabel).setValue('UNKNOWN')
      await flushPromises()
      expect(declareCode.element.value).toBe('DECL-NEW')
      expect(rowValues(wrapper)).toContain('192')
      expect(wrapper.get('tbody [role="status"]').text()).toBe('未找到双号匹配的排期')
    } finally {
      wrapper.unmount()
    }
  })
})
