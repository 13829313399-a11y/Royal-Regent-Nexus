import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import ShippingCodeMappingPanel from '../ShippingCodeMappingPanel.vue'

const fetchMappingYearMock = vi.hoisted(() => vi.fn())
const listGeneratedDocsMock = vi.hoisted(() => vi.fn())
const getGeneratedDocMock = vi.hoisted(() => vi.fn())
const previewGeneratedDocMock = vi.hoisted(() => vi.fn())

vi.mock('@/api/shippingMail', () => ({
  fetchMappingYear: fetchMappingYearMock,
  listLoadingSheets: vi.fn().mockResolvedValue([]),
  listGeneratedDocs: listGeneratedDocsMock,
  getGeneratedDoc: getGeneratedDocMock,
  previewGeneratedDoc: previewGeneratedDocMock,
}))

const SAMPLE_ROWS = [
  {
    date: '2026-01-02',
    contractNo: 'RL-447283-116-1',
    code: '1019461',
    name: '益智积木套装',
    quantity: '2224',
    cartons: '2224',
    perCarton: '1 个',
    category: '塑胶',
    note: 'PO-1019461',
    gross: '1.700',
    net: '0.750',
    volume: '60.048',
    source: '出货登记',
    country: '美国',
    customer: 'SALLING GROUP A/S',
    transport: '成隆达运输',
    containerMode: '柜',
    trip: 'W2柜',
    containerType: '40GP',
    plate: '粤BPB110',
    containerNo: 'GESU6635235',
    sealNo: 'M8021996',
    status: '已同步',
    tone: 'blue',
  },
]

describe('ShippingCodeMappingPanel columns', () => {
  beforeEach(() => {
    listGeneratedDocsMock.mockReset()
    getGeneratedDocMock.mockReset()
    previewGeneratedDocMock.mockReset()
    listGeneratedDocsMock.mockResolvedValue([])
    fetchMappingYearMock.mockReset().mockResolvedValue(SAMPLE_ROWS)
  })

  it('shows the selected registration as a table without guessing a source workbook', async () => {
    const wrapper = mount(ShippingCodeMappingPanel, { props: { factoryId: 'huaxing' }, global: { stubs: { teleport: true } } })
    try {
      await flushPromises()
      const headers = wrapper.findAll('thead th').map(th => th.text())
      expect(headers.slice(headers.indexOf('港口'), headers.indexOf('状态') + 1)).toEqual(['港口', '表格', '状态'])
      await wrapper.get('button[aria-label="查看 1019461 的表格"]').trigger('click')
      const dialog = wrapper.get('[role="dialog"]')
      expect(dialog.get('table').text()).toContain('RL-447283-116-1')
      expect(dialog.text()).toContain('1.700')
      expect(dialog.text()).toContain('GESU6635235')
      expect(previewGeneratedDocMock).not.toHaveBeenCalled()
      await dialog.get('button[aria-label="关闭表格预览"]').trigger('click')
      expect(wrapper.find('[role="dialog"]').exists()).toBe(false)
    } finally {
      wrapper.unmount()
    }
  })

  it('previews the source document from the selected factory and falls back to the same row on failure', async () => {
    listGeneratedDocsMock.mockImplementation(async (_factory, module) => module === 'so'
      ? [{ id: 'so-record', module: 'so_dk', created_at: '2026-12-06', filename: '出货单.xls' }]
      : [])
    getGeneratedDocMock.mockResolvedValue({ header: { contractNo: 'A-123' }, lines: [{ filingCode: '0012', name: '测试货物' }] })
    previewGeneratedDocMock.mockResolvedValueOnce({ filename: '出货单.xls', sheets: [{ name: 'SO', rows: [['来源单元格']] }] })
    previewGeneratedDocMock.mockRejectedValueOnce(new Error('读取失败'))
    const wrapper = mount(ShippingCodeMappingPanel, { props: { factoryId: 'huadeng' }, global: { stubs: { teleport: true } } })
    try {
      await flushPromises()
      const view = wrapper.get('button[aria-label="查看 0012 的表格"]')
      await view.trigger('click')
      await flushPromises()
      expect(previewGeneratedDocMock).toHaveBeenCalledWith('huadeng', 'so-record')
      expect(wrapper.get('[role="dialog"] table').text()).toContain('来源单元格')
      await wrapper.get('[role="dialog"] button').trigger('keydown', { key: 'Escape' })
      expect(wrapper.find('[role="dialog"]').exists()).toBe(false)
      await view.trigger('click')
      await flushPromises()
      expect(wrapper.get('[role="dialog"] [role="status"]').text()).toContain('无法读取来源表格')
      expect(wrapper.get('[role="dialog"] table').text()).toContain('A-123')
    } finally {
      wrapper.unmount()
    }
  })

  it('removes 备注（柜单） and shows 运输公司, 车牌号, 车次, 柜型, 柜号, 封条号 after 客户', async () => {
    const wrapper = mount(ShippingCodeMappingPanel, {
      props: { factoryId: 'huaxing' },
    })

    await flushPromises()

    const headers = wrapper.findAll('thead th').map((th) => th.text().trim())
    expect(headers).not.toContain('备注（柜单）')
    expect(headers).toContain('柜型/T车')

    const customerIdx = headers.indexOf('客户')
    expect(customerIdx).toBeGreaterThan(-1)
    expect(headers.slice(customerIdx + 1, customerIdx + 7)).toEqual([
      '运输公司',
      '车牌号',
      '车次',
      '柜型',
      '柜号',
      '封条号',
    ])

    const rowText = wrapper.find('tbody tr').text()
    expect(rowText).toContain('成隆达运输')
    expect(rowText).toContain('粤BPB110')
    expect(rowText).toContain('W2柜')
    expect(rowText).toContain('40GP')
    expect(rowText).toContain('GESU6635235')
    expect(rowText).toContain('M8021996')

    await wrapper.get('input[aria-label="搜索合同号或备案货号"]').setValue('GESU6635235')
    await wrapper.findAll('button').find((b) => b.text().trim() === '搜索')!.trigger('click')
    expect(wrapper.findAll('tbody tr')).toHaveLength(1)
    wrapper.unmount()
  })

  it('keeps the new record editable when browser storage is full', async () => {
    vi.stubGlobal('localStorage', {
      getItem: () => null,
      setItem: () => { throw new DOMException('storage full', 'QuotaExceededError') },
    })
    const wrapper = mount(ShippingCodeMappingPanel, { props: { factoryId: 'huaxing' } })
    try {
      await flushPromises()
      await wrapper.findAll('button').find(button => button.text() === '新增')!.trigger('click')
      await wrapper.get('[aria-label="新增货号映射"] input').setValue('UNSAVED')
      await wrapper.findAll('button').find(button => button.text() === '保存')!.trigger('click')
      expect(wrapper.get('[aria-label="新增货号映射"] input').element).toHaveProperty('value', 'UNSAVED')
      expect(wrapper.get('tbody').text()).not.toContain('UNSAVED')
      expect(wrapper.emitted('notify')?.at(-1)?.[0]).toContain('华兴的货号映射保存失败')
    } finally {
      wrapper.unmount()
      vi.unstubAllGlobals()
    }
  })
})
