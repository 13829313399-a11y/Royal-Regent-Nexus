import { DOMWrapper, flushPromises, mount, type VueWrapper } from '@vue/test-utils'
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
  listShippingSheetBrands: vi.fn().mockResolvedValue(['历史品牌']),
  getW217Draft: vi.fn().mockResolvedValue({ header: { title: '', brand: '', transportCompany: '', truckHead: 'W218' }, lines: [] }),
  exportW217Draft: exportW217DraftMock,
}))
vi.mock('../downloadBlob', () => ({
  downloadBlob: vi.fn().mockResolvedValue('已下载'),
  saveShippingDownload: vi.fn().mockResolvedValue({ message: '已下载', path: null }),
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
const tradingHouseCases = [
  { name: 'DK cabinet', panel: ShippingLoadingSheetPanel, code: '第1行备案货号', contract: '合同号',
    draftMock: draftLoadingSheetMock, exportMock: exportLoadingSheetMock, exportLabel: '生成柜货单', key: 'tradingCompany' },
  { name: 'bulk truck', panel: ShippingBulkTruckSheetPanel, code: '第1行工厂备案货号', contract: '合同号',
    draftMock: draftBulkTruckSheetMock, exportMock: exportBulkTruckSheetMock, exportLabel: '生成柜货单', key: 'tradingHouse' },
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

it.each(tradingHouseCases.filter(sheet => sheet.name !== 'W217'))('keeps only the bottom scrollbar and pins customer and contract in the $name detail table', async ({ panel }) => {
  let resize!: () => void
  const observe = vi.fn()
  const disconnect = vi.fn()
  vi.stubGlobal('ResizeObserver', class {
    constructor(callback: () => void) { resize = callback }
    observe = observe
    disconnect = disconnect
  })
  const wrapper = mount(panel, {
    props: { factoryId: 'huaxing' }, global: { stubs: { ShippingTruckExportHistory: true } },
  })
  try {
    await flushPromises()
    expect(wrapper.find('input[aria-label="横向滚动出货明细"]').exists()).toBe(false)
    const view = wrapper.get<HTMLElement>('[aria-label="出货明细，横向滚动查看更多列"]')
    expect(view.classes()).toContain('overflow-x-auto')
    expect(view.attributes('tabindex')).toBe('0')
    expect(observe).toHaveBeenCalledWith(view.element)
    expect(observe).toHaveBeenCalledWith(view.get('table').element)
    const headers = view.findAll('thead th[data-pin]')
    expect(headers.map(th => th.attributes('data-pin'))).toEqual(['number', 'customer', 'contract'])
    const widths = [38, 144.5, 139]
    headers.forEach((th, index) => {
      expect(observe).toHaveBeenCalledWith(th.element)
      vi.spyOn(th.element, 'getBoundingClientRect').mockImplementation(() => ({ width: widths[index]! }) as DOMRect)
    })
    let total = 2000
    Object.defineProperties(view.element, {
      clientWidth: { value: 800 },
      scrollWidth: { get: () => total },
    })
    resize()
    expect(view.element.style.getPropertyValue('--customer-left')).toBe('38px')
    expect(view.element.style.getPropertyValue('--contract-left')).toBe('182.5px')
    expect(view.element.style.scrollPaddingInlineStart).toBe('321.5px')
    await view.trigger('keydown', { key: 'End' })
    expect(view.element.scrollLeft).toBe(1200)
    view.element.scrollLeft = 350
    total = 2160
    widths[1] = 152
    resize()
    expect(view.element.style.getPropertyValue('--contract-left')).toBe('190px')
    expect(view.element.scrollLeft).toBe(350)
    await view.trigger('keydown', { key: 'End' })
    expect(view.element.scrollLeft).toBe(1360)
    await view.trigger('keydown', { key: 'Home' })
    expect(view.element.scrollLeft).toBe(0)
  } finally {
    wrapper.unmount()
  }
  expect(disconnect).toHaveBeenCalled()
})

it.each(tradingHouseCases.filter(sheet => sheet.name !== 'W217'))('adds, cancels and restores a second remark on the $name draft', async ({
  panel, draftMock, exportMock, code, exportLabel, name,
}) => {
  listScheduleRowsMock.mockResolvedValueOnce(result({ ...cargo, trading_house: '仙霸', inner_pack: 4 }))
  draftMock.mockResolvedValueOnce({ number: 'W1', taskId: cargo.task_id, header: { number: 'W1', soNo: 'SO-123' }, lines: [], totals: {} })
  exportMock.mockReset().mockResolvedValue({ filename: 'test.xlsx', number: 'D116' })
  const wrapper = mount(panel, {
    props: { factoryId: 'huaxing' }, global: { stubs: { ShippingTruckExportHistory: true } }, attachTo: document.body,
  })
  const button = (label: string) => wrapper.findAll('button').find(b => b.text() === label)!
  const submit = async () => {
    await button(exportLabel).trigger('click')
    await flushPromises()
    return exportMock.mock.calls.at(-1)![1]
  }
  try {
    await flushPromises()
    expect(wrapper.find('th[aria-label="备注2"]').exists()).toBe(false)
    await button('添加备注').trigger('click')
    await flushPromises()
    expect(document.activeElement).toBe(field(wrapper, '第1行备注2').element)
    await field(wrapper, '第1行备注2').setValue('另放')
    await field(wrapper, '第1行合同号').setValue(cargo.contract_no)
    await field(wrapper, code).setValue(cargo.product_code)
    await flushPromises()
    expect(field(wrapper, '第1行备注2').element.value).toBe('另放')
    expect(field(wrapper, '第1行内装箱').element.value).toBe('4')
    if (name === 'DK cabinet') await field(wrapper, 'D 柜编号').setValue('116')
    await field(wrapper, '第1行备注').setValue('先装')
    await button('添加明细').trigger('click')
    await field(wrapper, '第2行备注2').setValue('拍照')
    await button('客上车出货').trigger('click')
    expect(wrapper.get('th[aria-label="备注"]').element.nextElementSibling?.getAttribute('aria-label')).toBe('备注2')
    const saved = await submit()
    expect(saved.header).toMatchObject({ includeExtraRemark: true, customerPickup: true })
    expect(saved.lines.map((row: { extraRemark: string }) => row.extraRemark)).toEqual(['另放', '拍照'])
    await button('取消备注').trigger('click')
    expect(wrapper.find('input[aria-label="第1行备注2"]').exists()).toBe(false)
    const cancelled = await submit()
    expect(cancelled.header.includeExtraRemark).toBe(false)
    expect(cancelled.lines[0]).not.toHaveProperty('extraRemark')
    expect(cancelled.lines[0][name === 'DK cabinet' ? 'cabinetRemark' : 'remark']).toBe('先装')
    await button('添加备注').trigger('click')
    expect(field(wrapper, '第2行备注2').element.value).toBe('拍照')
  } finally { wrapper.unmount() }
})

function useOptionStorage() {
  const stored = new Map<string, string>()
  vi.stubGlobal('localStorage', {
    getItem: (key: string) => stored.get(key) ?? null,
    setItem: (key: string, value: string) => stored.set(key, value),
  })
}

it('shares row brand choices across cabinet and truck sheets and keeps filled values after deletion', async () => {
  useOptionStorage()
  const options = { props: { factoryId: 'huaxing' }, global: { stubs: { ShippingTruckExportHistory: true } }, attachTo: document.body }
  const cabinet = mount(ShippingLoadingSheetPanel, options)
  const truck = mount(ShippingBulkTruckSheetPanel, options)
  const page = new DOMWrapper(document.body)
  async function choose(sheet: VueWrapper, action?: string) {
    await sheet.get('button[aria-label="第1行选择品牌"]').trigger('keydown', { key: 'Enter' })
    await flushPromises()
    const items = page.get('[aria-label="第1行品牌选项"]').findAll('[role="menuitem"]')
    const labels = items.map(item => item.text())
    expect(labels.slice(0, 3)).toEqual(['添加并收录', '选择删除', '全部删除'])
    if (action) {
      await items.find(item => item.text() === action)!.trigger('click')
      await flushPromises()
    }
    return labels.slice(3)
  }
  async function confirmDelete() {
    await page.get('[role="dialog"]').findAll('button').find(b => b.text() === '确认删除')!.trigger('click')
    await flushPromises()
  }
  try {
    await flushPromises()
    await field(cabinet, '第1行品牌').setValue('  新收录品牌  ')
    await choose(cabinet, '添加并收录')
    expect(page.get<HTMLInputElement>('[role="dialog"] input').element.value).toBe('新收录品牌')
    await page.get('[role="dialog"] form').trigger('submit')
    await flushPromises()
    const label = truck.findAll('label').find(label => label.text() === '品牌')!
    const header = truck.get<HTMLInputElement>(`input[id="${label.attributes('for')}"]`)
    await header.setValue('新收录品牌')
    expect(field(truck, '第1行品牌').element.value).toBe('新收录品牌')
    expect(await choose(truck, '新收录品牌')).toEqual(['新收录品牌', '历史品牌'])
    await header.setValue('另一个表头品牌')
    expect(field(truck, '第1行品牌').element.value).toBe('新收录品牌')
    await choose(cabinet, '选择删除')
    expect(page.findAll('[role="dialog"] input:checked')).toHaveLength(0)
    await page.get('[role="dialog"] input[value="历史品牌"]').setValue(true)
    await confirmDelete()
    expect(await choose(truck, '全部删除')).toEqual(['新收录品牌'])
    expect(page.findAll('[role="dialog"] input:checked')).toHaveLength(1)
    await confirmDelete()
    expect(await choose(cabinet)).toEqual([])
    for (const sheet of [cabinet, truck]) expect(field(sheet, '第1行品牌').element.value).toBe('新收录品牌')
  } finally {
    cabinet.unmount()
    truck.unmount()
  }
})

const siteSheetCases = tradingHouseCases.flatMap(sheet =>
  (sheet.name === 'W217' ? ['huaxing'] : ['huaxing', 'huadeng', 'huakang-a', 'huakang-b', 'huakang-d'])
    .map(factoryId => ({ ...sheet, factoryId })))
it.each(siteSheetCases)('collects $factoryId header and detail choices directly in the $name draft', async ({
  panel, draftMock, exportMock, key, name, code, contract, exportLabel, factoryId,
}) => {
  useOptionStorage()
  const companyLabel = key === 'tradingCompany' ? '洋行/客名' : '洋行'
  listScheduleRowsMock.mockResolvedValueOnce(result(cargo))
  draftMock?.mockResolvedValueOnce({
    number: 'W1', taskId: 'plan-1', totals: {},
    header: { number: 'W1', contractNo: '', tableName: '试单', soNo: 'SO-123', fromName: '小美', tradingHouse: cargo.customer, shipper: '邮件发货商', consignee: '原单收货商' },
    lines: [],
  })
  exportMock.mockReset().mockResolvedValue({ blob: new Blob(), filename: 'test.xls', number: 'W1' })
  const wrapper = mount(panel, {
    props: { factoryId }, global: { stubs: { ShippingTruckExportHistory: true } }, attachTo: document.body,
  })
  async function collect(label: string, value: string) {
    const button = wrapper.get(`button[aria-label="${label}"]`)
    await button.trigger('keydown', { key: 'Enter' })
    await flushPromises()
    const menu = new DOMWrapper(document.getElementById(button.attributes('aria-controls')!)!)
    const options = menu.findAll('[role="menuitem"]').map(item => item.text())
    await menu.findAll('[role="menuitem"]').find(item => item.text() === '添加并收录')!.trigger('click')
    await flushPromises()
    const dialog = new DOMWrapper(document.body).get('[role="dialog"]')
    await dialog.get('input').setValue(value)
    await dialog.get('form').trigger('submit')
    await flushPromises()
    return options
  }
  try {
    await flushPromises()
    expect(wrapper.find('[aria-label="选择工厂排期"]').exists()).toBe(false)
    await field(wrapper, `第1行${contract}`).setValue('00012')
    await field(wrapper, code).setValue('A 001')
    await flushPromises()
    expect(await collect(`选择${companyLabel}`, '  新洋行  ')).toContain('360')
    expect(field(wrapper, `第1行${companyLabel}`).element.value).toBe('新洋行')
    expect(await collect(`第1行选择${companyLabel}`, '本行洋行')).toContain('新洋行')
    expect(await collect(`选择${companyLabel}`, ' 另一个洋行 ')).toContain('本行洋行')
    expect(field(wrapper, companyLabel).element.value).toBe('另一个洋行')
    expect(field(wrapper, `第1行${companyLabel}`).element.value).toBe('本行洋行')
    expect(await collect('选择品牌', 'Brand 1')).toContain('历史品牌')
    expect(field(wrapper, '第1行品牌').element.value).toBe('Brand 1')
    expect(await collect('选择品牌', ' ＢＲＡＮＤ  1 ')).toContain('Brand 1')
    expect(field(wrapper, '第1行品牌').element.value).toBe('Brand 1')
    if (name === 'bulk truck') {
      const label = wrapper.findAll('label').find(label => label.text().trim() === '品牌')!
      const header = wrapper.get<HTMLInputElement>(`input[id="${label.attributes('for')}"]`)
      await header.setValue('')
      expect(field(wrapper, '第1行品牌').element.value).toBe('')
      await header.setValue('替换品牌')
      expect(field(wrapper, '第1行品牌').element.value).toBe('替换品牌')
    }
    if (name === 'W217') {
      await field(wrapper, '第1行品牌').setValue('本行品牌')
      await collect('选择品牌', '新表头品牌')
    } else {
      expect(await collect('第1行选择品牌', '本行品牌')).toContain('Brand 1')
      expect(await collect('选择品牌', '新表头品牌')).toContain('本行品牌')
    }
    expect(field(wrapper, '第1行品牌').element.value).toBe('本行品牌')
    if (name === 'W217') {
      await collect('选择收件人', '收件甲')
      expect(await collect('选择第二收件人', '收件乙')).toContain('收件甲')
      expect(await collect('选择制表人', '自定义制表人')).toEqual(['添加并收录', '选择删除', '农建壮', '谢小美'])
      expect(field(wrapper, '收件人').element.value).toBe('收件甲')
      expect(field(wrapper, '第二收件人').element.value).toBe('收件乙')
      expect(field(wrapper, '制表人').element.value).toBe('自定义制表人')
    } else {
      const shipper = field(wrapper, '发货商').element
      const fixed = name === 'bulk truck' && factoryId === 'huaxing'
      expect(shipper.value).toBe(factoryId === 'huaxing' ? '华兴玩具制品（河源）有限公司' : '邮件发货商')
      expect(shipper.readOnly).toBe(fixed)
      if (fixed) {
        expect(wrapper.find('button[aria-label="选择发货商"]').exists()).toBe(false)
      } else {
        const shippers = await collect('选择发货商', '新发货商')
        expect(shippers.includes('华兴玩具制品（河源）有限公司')).toBe(factoryId === 'huaxing')
        expect(shipper.value).toBe('新发货商')
      }
      expect(wrapper.find('input[aria-label="收货商"]').exists()).toBe(false)
      expect(wrapper.find('button[aria-label="选择收货商"]').exists()).toBe(false)
      expect(await collect('选择船务', '测试船务')).toEqual(['添加并收录', '选择删除', '农建壮', '小美'])
      expect(field(wrapper, '船务').element.value).toBe('测试船务')
    }
    expect(exportMock).not.toHaveBeenCalled()
    if (panel === ShippingLoadingSheetPanel) await field(wrapper, 'D 柜编号').setValue('15')
    await wrapper.findAll('button').find(button => button.text() === exportLabel)!.trigger('click')
    await flushPromises()
    const saved = exportMock.mock.calls[0]?.[1]
    expect(exportMock.mock.calls[0]?.[0]).toBe(factoryId)
    expect(saved.header[key]).toBe('另一个洋行')
    expect(saved.header.brandName || saved.header.brandNote || saved.header.brand).toBe('新表头品牌')
    expect(saved.lines[0]).toMatchObject({ [key]: '本行洋行', brand: '本行品牌' })
    if (name === 'W217') {
      expect(saved.header).toMatchObject({ recipient: '收件甲', secondRecipient: '收件乙', preparer: '自定义制表人' })
    } else {
      expect(saved.header).toMatchObject({
        shipper: name === 'bulk truck' && factoryId === 'huaxing' ? '华兴玩具制品（河源）有限公司' : '新发货商', consignee: '原单收货商',
      })
      if (name === 'bulk truck') expect(saved.header.fromName).toBe('测试船务')
      else expect(saved.header).toMatchObject({ shippingClerk: '测试船务', preparer: '测试船务' })
    }
  } finally {
    wrapper.unmount()
  }
})

it('loads the truck inner count from the Simba schedule separately from outer packing', async () => {
  listScheduleRowsMock.mockResolvedValueOnce(result({ ...cargo, trading_house: '仙霸', inner_pack: 4 }))
  draftBulkTruckSheetMock.mockResolvedValueOnce({ taskId: 'plan-1', header: {}, lines: [], totals: {} })
  const wrapper = mount(ShippingBulkTruckSheetPanel, {
    props: { factoryId: 'huaxing' }, global: { stubs: { ShippingTruckExportHistory: true } },
  })
  try {
    await flushPromises()
    await field(wrapper, '第1行合同号').setValue('00012')
    await field(wrapper, '第1行工厂备案货号').setValue('A 001')
    await flushPromises()
    expect(field(wrapper, '第1行洋行').element.value).toBe('仙霸')
    expect(field(wrapper, '第1行内装箱').element.value).toBe('4')
    expect(field(wrapper, '第1行装箱数').element.value).toBe('16')
    await field(wrapper, '第1行内装箱').setValue('')
    expect(field(wrapper, '第1行箱数').element.value).toBe('12')
  } finally {
    wrapper.unmount()
  }
})

it.each(tradingHouseCases)('edits each $name trading house and brand independently and exports the row values', async ({
  panel, code, contract, draftMock, exportMock, exportLabel, key,
}) => {
  const companyLabel = key === 'tradingCompany' ? '洋行/客名' : '洋行'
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
    const first = field(wrapper, `第1行${companyLabel}`)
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
    const second = field(wrapper, `第2行${companyLabel}`)
    await field(wrapper, `第2行${contract}`).setValue('00013')
    await field(wrapper, '第2行品牌').setValue('第二行品牌')
    expect(firstBrand.element.value).toBe('第一行品牌')
    const label = wrapper.findAll('label').find(label => label.text().trim().startsWith('洋行'))!
    const header = wrapper.get<HTMLInputElement>(`input[id="${label.attributes('for')}"]`)
    await header.setValue('360')
    expect(first.element.value).toBe('第一行自定义洋行')
    expect(second.element.value).toBe('360')
    await wrapper.get(`button[aria-label="第2行选择${companyLabel}"]`).trigger('keydown', { key: 'Enter' })
    await flushPromises()
    const menu = document.querySelector(`[aria-label="第2行${companyLabel}选项"]`)!
    const candidate = [...menu.querySelectorAll<HTMLElement>('[role="menuitem"]')].find(item => item.textContent?.trim() === '360')!
    candidate.click()
    await flushPromises()
    await header.setValue('EDU')
    expect(second.element.value).toBe('360')
    expect(first.element.value).toBe('第一行自定义洋行')
    expect(header.element.value).toBe('EDU')

    if (panel === ShippingLoadingSheetPanel) await field(wrapper, 'D 柜编号').setValue('15')
    await wrapper.findAll('button').find(button => button.text() === exportLabel)!.trigger('click')
    await flushPromises()
    expect(exportMock.mock.calls[0]?.[1].lines.map((line: Record<string, string>) => [line[key], line.brand]))
      .toEqual([['第一行自定义洋行', '第一行品牌'], ['360', '第二行品牌']])
  } finally {
    wrapper.unmount()
  }
})

describe('fill a shipment row from a complete factory contract number', () => {
  const sheets = tradingHouseCases.filter(sheet => sheet.name !== 'W217')
  const scheduled = {
    number: 'W1', taskId: 'plan-1', totals: {},
    header: { number: 'W1', contractNo: '00012', tableName: '测试', soNo: 'SO-123', tradeTerm: 'FOB' },
    lines: [],
  }

  it.each(sheets)('brings in a unique $name item on blur and keeps the second identifier for subsequent checks', async ({ panel, code, draftMock }) => {
    listScheduleRowsMock.mockResolvedValueOnce(result(cargo, { ...cargo, contract_no: '00012/1' }))
    draftMock.mockResolvedValueOnce(structuredClone(scheduled))
    const wrapper = mount(panel, { props: { factoryId: 'huaxing' }, global: { stubs: { ShippingTruckExportHistory: true } } })
    try {
      await flushPromises()
      const contract = field(wrapper, '第1行合同号')
      await contract.setValue(' 00012 ')
      await contract.trigger('blur')
      await flushPromises()
      expect(listScheduleRowsMock).toHaveBeenCalledExactlyOnceWith('huaxing', { contract_no: '00012' })
      expect(field(wrapper, code).element.value).toBe('A 001')
      expect(field(wrapper, '第1行客PO').element.value).toBe('0007')
      expect(rowValues(wrapper)).toEqual(expect.arrayContaining(['DECL-001', '192', '12']))
      expect(wrapper.get('tbody [role="status"]').text()).toContain('已带入工厂排期')
      await field(wrapper, code).trigger('keydown', { key: 'Enter' })
      expect(listScheduleRowsMock).toHaveBeenCalledTimes(1)
    } finally { wrapper.unmount() }
  })

  it.each(sheets)('shows distinguishable $name codes, PO and quantity and applies just the selected item', async ({ panel, code, draftMock }) => {
    listScheduleRowsMock.mockResolvedValueOnce(result(cargo, { ...cargo, product_code: 'B002' }))
    draftMock.mockResolvedValueOnce(structuredClone(scheduled))
    const wrapper = mount(panel, { props: { factoryId: 'huaxing' }, global: { stubs: { ShippingTruckExportHistory: true } } })
    try {
      await flushPromises()
      const contract = field(wrapper, '第1行合同号')
      await contract.setValue('00012')
      await contract.trigger('keydown', { key: 'Enter' })
      await contract.trigger('blur')
      await flushPromises()
      expect(draftMock).not.toHaveBeenCalled()
      expect(field(wrapper, code).element.value).toBe('')
      const choice = wrapper.get('select[aria-label="第1行选择匹配排期"]')
      expect(choice.text()).toContain('B002 · 箱唛 0007 · 192 件')
      await choice.setValue('1')
      await flushPromises()
      expect(field(wrapper, code).element.value).toBe('B002')
      expect(field(wrapper, '第1行客PO').element.value).toBe('0007')
      expect(wrapper.findAll('tbody input[aria-label$="行合同号"]')).toHaveLength(1)
      expect(listScheduleRowsMock).toHaveBeenCalledTimes(1)
    } finally { wrapper.unmount() }
  })

  it.each(sheets)('discards late $name matches and keeps a manually entered PO when no contract matches', async ({ panel, code, draftMock }) => {
    let finish!: (response: ReturnType<typeof result>) => void
    listScheduleRowsMock.mockReturnValueOnce(new Promise(resolve => { finish = resolve })).mockResolvedValueOnce(result())
    const wrapper = mount(panel, { props: { factoryId: 'huaxing' }, global: { stubs: { ShippingTruckExportHistory: true } } })
    try {
      await flushPromises()
      const contract = field(wrapper, '第1行合同号')
      await contract.setValue('00012')
      await contract.trigger('blur')
      await contract.setValue('00013')
      await field(wrapper, '第1行客PO').setValue('manual')
      await contract.trigger('blur')
      finish(result(cargo))
      await flushPromises()
      expect(draftMock).not.toHaveBeenCalled()
      expect(field(wrapper, code).element.value).toBe('')
      expect(field(wrapper, '第1行客PO').element.value).toBe('manual')
      expect(wrapper.text()).toContain('本厂未找到该合同的可用排期')
    } finally { wrapper.unmount() }
  })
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
      const cbm = field(wrapper, panel === ShippingW217SheetPanel ? '第1行CBM' : '第1行总体积')
      expect(cbm.element.placeholder).toBe('2.40')
      await field(wrapper, '第1行箱数').setValue('6')
      expect(cbm.element.placeholder).toBe('1.20')
      await cbm.setValue('1.125')
      if (panel === ShippingLoadingSheetPanel) await field(wrapper, 'D 柜编号').setValue('15')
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
    { name: 'DK cabinet', panel: ShippingLoadingSheetPanel, mockDraft: draftLoadingSheetMock, codeLabel: '第1行备案货号' },
    { name: 'bulk truck', panel: ShippingBulkTruckSheetPanel, mockDraft: draftBulkTruckSheetMock, codeLabel: '第1行工厂备案货号' },
  ])('starts an empty $name draft from the matched row only', async ({ panel, mockDraft, codeLabel }) => {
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
      expect(field(wrapper, '第1行总体积').element.placeholder).toBe('1.20')
      expect(rowValues(wrapper)).not.toContain('OTHER-ITEM-ON-THE-SAME-TASK')
      expect(wrapper.get('tbody [role="status"]').text()).toBe('已带入工厂排期')
      const declareCode = field(wrapper, '第1行出货申报货号')
      await declareCode.setValue('DECL-NEW')
      expect(field(wrapper, codeLabel).element.value).toBe('A 001')
      expect(listScheduleRowsMock).toHaveBeenCalledTimes(1)
      await field(wrapper, codeLabel).setValue('UNKNOWN')
      await flushPromises()
      expect(declareCode.element.value).toBe('DECL-NEW')
      expect(rowValues(wrapper)).toContain('192')
      expect(wrapper.get('tbody [role="status"]').text()).toBe('未找到双号匹配的排期')
      if (panel === ShippingBulkTruckSheetPanel) {
        const row = wrapper.get('tr[data-shipping-detail]')
        expect(row.get('[role="status"]').attributes('title')).toBe('未找到双号匹配的排期')
        expect(row.get('[title="无同号重量映射"]').text()).toBe('无同号重量映射')
      }
    } finally {
      wrapper.unmount()
    }
  })
})
