import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { ShippingScheduleRow } from '@/api/shippingMail'
import ShippingBulkTruckSheetPanel from '../ShippingBulkTruckSheetPanel.vue'
import ShippingLoadingSheetPanel from '../ShippingLoadingSheetPanel.vue'
import ShippingW217SheetPanel from '../ShippingW217SheetPanel.vue'

const listScheduleRowsMock = vi.hoisted(() => vi.fn())
const draftLoadingSheetMock = vi.hoisted(() => vi.fn())
const draftBulkTruckSheetMock = vi.hoisted(() => vi.fn())

vi.mock('../shipmentWeightMappings', () => ({
  loadWeightCatalog: async () => ({
    incomplete: false,
    byCode: new Map([
      ['A 001', [{ grossPerCarton: 10.5, netPerCarton: 8, date: '', source: '手工' }]],
    ]),
  }),
}))

vi.mock('@/api/shippingMail', async importOriginal => ({
  ...await importOriginal<typeof import('@/api/shippingMail')>(),
  listScheduleRows: listScheduleRowsMock,
  draftLoadingSheet: draftLoadingSheetMock,
  getNextCabinetNumber: vi.fn().mockResolvedValue('W1'),
  draftBulkTruckSheet: draftBulkTruckSheetMock,
  listLoadingSheets: vi.fn().mockResolvedValue([]),
  getW217Draft: vi.fn().mockResolvedValue({ header: { title: '', brand: '', transportCompany: '' }, lines: [] }),
}))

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

beforeEach(() => {
  listScheduleRowsMock.mockReset()
  draftLoadingSheetMock.mockReset()
  draftBulkTruckSheetMock.mockReset()
  vi.stubGlobal('localStorage', { getItem: vi.fn().mockReturnValue(null), setItem: vi.fn() })
})
afterEach(() => vi.unstubAllGlobals())

describe('fill a shipment row by exact contract and filing code', () => {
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
      expect(wrapper.get('[aria-label="第1行CBM"]').text()).toBe('1.20')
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
      const cbm = wrapper.get('[aria-label="第1行CBM"]')
      const volume = field(wrapper, '第1行每箱体积')
      expect(cbm.text()).toBe('1.20')
      await volume.setValue('35.34')
      expect(cbm.text()).toBe('12.00')
      await volume.setValue('0')
      expect(cbm.text()).toBe('0.00')
      await volume.setValue('')
      expect(cbm.text()).toBe('')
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
