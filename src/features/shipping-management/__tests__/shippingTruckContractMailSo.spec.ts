import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { BulkTruckDraft } from '@/api/shippingMail'
import ShippingBulkTruckSheetPanel from '../ShippingBulkTruckSheetPanel.vue'
import ShippingContractMailSo from '../ShippingContractMailSo.vue'
import type { MailCargoImport, MailCargoLine } from '../contractMailCargo'

const api = vi.hoisted(() => ({
  draftBulkTruckSheet: vi.fn(),
  exportBulkTruckSheet: vi.fn(),
  listScheduleRows: vi.fn(),
  searchScheduleProducts: vi.fn(),
}))
vi.mock('@/api/shippingMail', () => api)
vi.mock('../shipmentWeightMappings', () => ({
  loadWeightCatalog: async () => ({ incomplete: false, byCode: new Map() }),
}))

enableAutoUnmount(afterEach)
beforeEach(() => {
  vi.stubGlobal('localStorage', { getItem: () => null, setItem: vi.fn() })
  api.exportBulkTruckSheet.mockResolvedValue({ filename: '测试.xlsx' })
})
afterEach(() => {
  vi.resetAllMocks()
  vi.unstubAllGlobals()
})

async function truck(initialTaskId = '') {
  const wrapper = mount(ShippingBulkTruckSheetPanel, {
    props: { factoryId: 'huakang-a', initialTaskId },
    global: {
      plugins: [createPinia()],
      stubs: { ShippingCargoFactories: true, ShippingTruckExportHistory: true },
    },
  })
  await flushPromises()
  const field = (row: number, label: string) =>
    wrapper.get<HTMLInputElement>(`input[aria-label="第${row}行${label}"]`)
  const button = (label: string) => wrapper.findAll('button').find(item => item.text() === label)!
  const picker = () => wrapper.getComponent(ShippingContractMailSo)
  async function choose(row: number, so: string) {
    picker().vm.$emit('apply-many', [{ contract: field(row, '合同号').element.value, so }])
    await flushPromises()
  }
  async function importCargo(row: number, lines: MailCargoLine[], replaceCount = 1, sourceFactoryId = 'huakang-a') {
    picker().vm.$emit('import-lines', { sourceFactoryId, targetIndex: row - 1, lines, replaceCount } satisfies MailCargoImport)
    await flushPromises()
  }
  return { wrapper, field, button, picker, choose, importCargo }
}

function cargo(changes: Partial<MailCargoLine> = {}): MailCargoLine {
  return {
    contract: 'AB-001', so: 'SO-01', tradingHouse: '仙霸', po: 'PO-01',
    filingCode: 'SKU', declareCode: 'DEC', name: '积木 / Blocks',
    productNames: { zh: '积木', en: 'Blocks', display: 'both' },
    quantity: 36, innerPack: 6, coefficient: 12, cartons: 3,
    grossWeight: 15, netWeight: 12, grossPerCarton: 5, netPerCarton: 4,
    cbm: 0.18, cbmPerCarton: 0.06, cartonVolume: 2.1204,
    cartonDimensions: { cartonLength: 50, cartonWidth: 40, cartonHeight: 30 },
    country: '美国', brand: '玩具品牌', ...changes,
  }
}

describe('车单和散货单的合同邮件 SO', () => {
  it('按合同填入非连续明细，仅拆开值冲突的 SO 合并格，导出保留原邮件和其他字段', async () => {
    api.draftBulkTruckSheet.mockResolvedValueOnce({
      taskId: 'source', header: { bookingNo: 'BOOKING', mailSoNumbers: ['MAIL'], transport: '原公司' },
      lines: ['AB-001', 'ab－001', 'AB-01', 'AB-001'].map((contract, index) => ({
        id: String(index), contract, filingCode: 'SKU' + index, name: '玩具', po: 'PO' + index,
        so: 'BEFORE', mailSo: 'MAIL', remark: '原备注', blankAfter: index === 0,
        sharedCells: { so: index < 2 ? 'same' : 'mixed', remark: 'remark' },
      })),
    })
    const { wrapper, field, button, picker, choose } = await truck('source')
    expect(wrapper.findAllComponents(ShippingContractMailSo)).toHaveLength(1)
    expect(wrapper.get('td[data-pin="summary"]').findAll('button').map(b => b.text())).toEqual(['添加明细', '选邮件'])
    for (const cell of wrapper.findAll('td[data-pin="contract"]')) {
      expect(cell.text()).not.toMatch(/选邮件|导入明细|BEFORE/)
    }
    expect(picker().props()).toMatchObject({ factoryId: 'huakang-a', truck: true, disabled: false })
    expect(field(1, 'SO').element.value).toBe('BEFORE')
    await choose(4, '0001/ABC')
    expect(picker().props('lines')[1]).toMatchObject({ so: '0001/ABC' })
    expect(field(1, 'SO').element.value).toBe('0001/ABC')
    expect(wrapper.find('input[aria-label="第2行SO"]').exists()).toBe(false)
    expect(field(3, 'SO').element.value).toBe('BEFORE')
    expect(field(4, 'SO').element.value).toBe('0001/ABC')
    expect(wrapper.get<HTMLInputElement>('.handover label input').element.title).toBe('0001/ABC\nBEFORE')
    await button('生成柜货单').trigger('click')
    await flushPromises()
    const [factory, sheet] = api.exportBulkTruckSheet.mock.calls[0] as [string, BulkTruckDraft]
    expect(factory).toBe('huakang-a')
    expect(sheet.header).toMatchObject({ bookingNo: 'BOOKING', mailSoNumbers: ['MAIL'], transport: '原公司' })
    expect(sheet.lines.map(line => line.so)).toEqual(['0001/ABC', '0001/ABC', 'BEFORE', '0001/ABC'])
    for (const [index, line] of sheet.lines.entries()) {
      expect(line).toMatchObject({ mailSo: 'MAIL', po: 'PO' + index, remark: '原备注', blankAfter: index === 0 })
      expect(line.sharedCells).toEqual(index < 2 ? { so: 'same', remark: 'remark' } : { remark: 'remark' })
      expect(line.soEdited).toBe(index === 2 ? undefined : true)
    }
  })

  it('行内核对排期后保留选择，新增同合同行继承，换合同、手动改号和新单各自独立', async () => {
    api.listScheduleRows.mockResolvedValueOnce({ rows: [{
      task_id: 'plan', contract_no: 'K-01', product_code: 'SKU', product_name: '玩具', so_number: 'PLAN', customer_po: 'PO1',
    }] })
    api.draftBulkTruckSheet.mockResolvedValueOnce({ taskId: 'plan', header: {}, lines: [] })
    const { wrapper, field, button, choose } = await truck()
    await field(1, '合同号').setValue('K-01')
    await choose(1, 'MAIL-01')
    await field(1, '工厂备案货号').setValue('SKU')
    await flushPromises()
    expect(field(1, '客PO').element.value).toBe('PO1')
    expect(field(1, 'SO').element.value).toBe('MAIL-01')
    await button('添加明细').trigger('click')
    await field(2, '合同号').setValue('K-01')
    expect(field(2, 'SO').element.value).toBe('MAIL-01')
    await field(2, '合同号').setValue('K-02')
    expect(field(2, 'SO').element.value).toBe('')
    await field(2, '合同号').setValue('K-01')
    await field(2, 'SO').setValue('MANUAL')
    await field(2, '合同号').setValue('K-02')
    expect(field(2, 'SO').element.value).toBe('MANUAL')
    expect(field(1, 'SO').element.value).toBe('MAIL-01')

    api.draftBulkTruckSheet.mockResolvedValueOnce({
      taskId: 'new', header: {}, lines: [{ id: 'new', contract: 'K-01', so: 'NEW', filingCode: 'SKU', name: '玩具' }],
    })
    await wrapper.setProps({ initialTaskId: 'new' })
    await flushPromises()
    await button('添加明细').trigger('click')
    await field(2, '合同号').setValue('K-01')
    expect(field(1, 'SO').element.value).toBe('NEW')
    expect(field(2, 'SO').element.value).toBe('')
  })

  it('多选仅导入 SO 时先核对整批合同，按最终号码拆开冲突的合并格', async () => {
    const contracts = ['A-01', 'B-02', 'a－01', 'A-01', 'OTHER']
    api.draftBulkTruckSheet.mockResolvedValueOnce({
      taskId: 'plan', header: { bookingNo: 'BOOKING' },
      lines: contracts.map((contract, index) => ({
        id: String(index), contract, filingCode: 'SKU' + index, name: '旧货', po: 'PO' + index,
        so: 'BEFORE', sharedCells: index < 4 ? { so: index < 2 ? 'mixed' : 'same' } : undefined,
      })),
    })
    const { wrapper, field, picker, button } = await truck('plan')
    const first = { contract: 'a-01', so: 'SO-A' }
    const second = { contract: 'B-02', so: 'SO-B' }
    picker().vm.$emit('apply-many', [first, { contract: 'MISSING', so: 'SO-X' }])
    picker().vm.$emit('apply-many', [first, second, { contract: 'Ａ-01', so: 'CONFLICT' }])
    await flushPromises()
    expect(picker().props('lines')).toMatchObject(contracts.map(contract => ({ contract, so: 'BEFORE' })))
    expect(wrapper.find('input[aria-label="第2行SO"]').exists()).toBe(false)
    picker().vm.$emit('apply-many', [second, first])
    await flushPromises()
    expect(field(1, 'SO').element.value).toBe('SO-A')
    expect(field(2, 'SO').element.value).toBe('SO-B')
    expect(wrapper.find('input[aria-label="第4行SO"]').exists()).toBe(false)
    expect(api.exportBulkTruckSheet).not.toHaveBeenCalled()
    await button('生成柜货单').trigger('click')
    await flushPromises()
    const sheet = api.exportBulkTruckSheet.mock.calls[0]![1] as BulkTruckDraft
    expect(sheet.header.bookingNo).toBe('BOOKING')
    expect(sheet.lines.map(row => row.so)).toEqual(['SO-A', 'SO-B', 'SO-A', 'SO-A', 'BEFORE'])
    expect(sheet.lines.map(row => row.contract)).toEqual(contracts)
    expect(sheet.lines.map(row => row.po)).toEqual(contracts.map((_, i) => 'PO' + i))
  })

  it('按货号搜索时保留已选择 SO 的合同，替换及追加同合同货物时沿用选择', async () => {
    api.searchScheduleProducts.mockResolvedValueOnce(['B', 'A', 'A'].map((contract_no, index) => ({
      contract_no, product_code: 'SKU' + index, product_name: '玩具', so_number: 'S' + index,
    })))
    const { wrapper, field, button, choose } = await truck()
    await field(1, '合同号').setValue('A')
    await choose(1, 'MAIL-A')
    await wrapper.get('input[aria-label="搜索合同号或备案货号"]').setValue('SKU')
    await button('搜索').trigger('click')
    await flushPromises()
    expect([1, 2, 3].map(row => [field(row, '工厂备案货号').element.value, field(row, 'SO').element.value]))
      .toEqual([['SKU1', 'MAIL-A'], ['SKU0', 'S0'], ['SKU2', 'MAIL-A']])
  })
})

describe('车单和散货单从邮件导入合同明细', () => {
  const pendingHeader: MailCargoLine = {
    headerOnly: true, contract: 'AB-001', so: 'PENDING-SO', po: 'MAIL-PO', brand: '邮件品牌',
    tradingHouse: '邮件洋行', country: '日本', filingCode: '', declareCode: '', name: '',
    quantity: null, coefficient: null, cartons: null, grossWeight: null, netWeight: null,
    grossPerCarton: null, netPerCarton: null, cbm: null, cbmPerCarton: null,
  }

  it('待补车单输入备案号时核对 PO，保留邮件字段并只带入匹配的货物', async () => {
    const { wrapper, field, button, importCargo } = await truck()
    await importCargo(1, [pendingHeader])
    const row = { contract_no: 'AB-001', product_code: 'SKU', product_name: '汽车', quantity: 30, packing: 10,
      customer_po: 'OTHER', brand: '旧品牌', trading_house: '旧洋行', country: '德国', so_number: 'OLD' }
    api.listScheduleRows.mockResolvedValueOnce({ rows: [row] })
    await field(1, '工厂备案货号').setValue('SKU')
    await flushPromises()
    expect(wrapper.text()).toContain('客户 PO 与待补行不一致')
    expect(field(1, '客PO').element.value).toBe('MAIL-PO')
    expect(field(1, '数量').element.value).toBe('')
    api.listScheduleRows.mockResolvedValueOnce({ rows: [{ ...row, customer_po: 'MAIL-PO' }] })
    await field(1, '工厂备案货号').trigger('keydown.enter')
    await flushPromises()
    await button('生成柜货单').trigger('click')
    await flushPromises()
    const sheet = api.exportBulkTruckSheet.mock.calls[0]![1] as BulkTruckDraft
    expect(sheet.lines[0]).toMatchObject({ so: 'PENDING-SO', po: 'MAIL-PO', brand: '邮件品牌',
      tradingHouse: '邮件洋行', country: '日本', name: '汽车', quantity: 30, cartons: 3, mailCargo: true })
  })

  it('待确认邮件没有货物时补齐同合同行的客 PO 和品牌，保留货物并同步 SO', async () => {
    api.draftBulkTruckSheet.mockResolvedValueOnce({
      taskId: 'plan', header: { country: '英国', bookingNo: 'HEADER' },
      lines: [
        { id: 'target', contract: 'AB-001', so: 'OLD', po: '', brand: '', tradingHouse: '原洋行',
          filingCode: 'SKU-1', declareCode: 'DEC-1', name: '玩具车', quantity: 60, cartons: 5, boards: '2' },
        { id: 'same', contract: 'ab－001', so: 'OLD', po: 'KEEP-PO', brand: '原品牌',
          filingCode: 'SKU-2', name: '轨道', quantity: 12 },
      ],
    })
    const { wrapper, field, button, importCargo } = await truck('plan')
    await importCargo(1, [{ ...pendingHeader }], 1)
    expect(wrapper.findAll('[data-shipping-detail]')).toHaveLength(2)
    expect(field(1, '客PO').element.value).toBe('MAIL-PO')
    expect(field(1, '品牌').element.value).toBe('邮件品牌')
    expect(api.exportBulkTruckSheet).not.toHaveBeenCalled()
    await button('生成柜货单').trigger('click')
    await flushPromises()
    const sheet = api.exportBulkTruckSheet.mock.calls[0]![1] as BulkTruckDraft
    expect(sheet.header.bookingNo).toBe('HEADER')
    expect(sheet.lines).toMatchObject([
      { contract: 'AB-001', so: 'PENDING-SO', po: 'MAIL-PO', brand: '邮件品牌', tradingHouse: '原洋行', country: '英国',
        filingCode: 'SKU-1', declareCode: 'DEC-1', name: '玩具车', quantity: 60, cartons: 5, boards: '2' },
      { contract: 'ab－001', so: 'PENDING-SO', po: 'KEEP-PO', brand: '原品牌', filingCode: 'SKU-2', quantity: 12 },
    ])
    for (const line of sheet.lines) expect(line).not.toHaveProperty('headerOnly')
  })

  it('待确认邮件只有订单资料且合同不同，在所点货物前插入一行并保留缺项为空', async () => {
    api.draftBulkTruckSheet.mockResolvedValueOnce({
      taskId: 'plan', header: { contractNo: 'OLD', country: '英国' },
      lines: [
        { id: 'before', contract: 'FIRST', so: 'SO-1', filingCode: 'SKU-1', name: '积木', quantity: 36 },
        { id: 'target', contract: 'OLD', so: 'SO-2', filingCode: 'SKU-2', name: '玩具车',
          quantity: 60, cartons: 5, po: 'OLD-PO', brand: '原品牌', boards: '3', remark: '保留' },
      ],
    })
    const { wrapper, field, button, importCargo } = await truck('plan')
    await importCargo(2, [{ ...pendingHeader }], 0)
    expect(wrapper.findAll('[data-shipping-detail]')).toHaveLength(3)
    expect(field(2, '工厂备案货号').element.value).toBe('')
    expect(field(2, '数量').element.value).toBe('')
    await button('生成柜货单').trigger('click')
    await flushPromises()
    const sheet = api.exportBulkTruckSheet.mock.calls[0]![1] as BulkTruckDraft
    expect(sheet.header.contractNo).toBe('OLD')
    expect(sheet.lines).toMatchObject([
      { contract: 'FIRST', so: 'SO-1', filingCode: 'SKU-1', quantity: 36 },
      { contract: 'AB-001', so: 'PENDING-SO', po: 'MAIL-PO', brand: '邮件品牌', tradingHouse: '邮件洋行',
        country: '日本', filingCode: '', name: '', quantity: null, cartons: null, grossWeight: null, netWeight: null },
      { contract: 'OLD', so: 'SO-2', filingCode: 'SKU-2', name: '玩具车', quantity: 60,
        cartons: 5, po: 'OLD-PO', brand: '原品牌', boards: '3', remark: '保留' },
    ])
    for (const line of sheet.lines) expect(line).not.toHaveProperty('headerOnly')
  })

  it('从第一行建立手填草稿，保留分批行、货名、尺寸和重量，搜索和导出不按货号合并', async () => {
    const { wrapper, field, button, importCargo } = await truck()
    await wrapper.get('input[aria-label="D车编号"]').setValue('023')
    const rows = [cargo(), cargo({ po: 'PO-02', cartonDimensions: null, cbmOverride: 0.32 })]
    await importCargo(1, rows)
    expect(api.draftBulkTruckSheet).not.toHaveBeenCalled()
    expect(api.exportBulkTruckSheet).not.toHaveBeenCalled()
    expect(api.listScheduleRows).not.toHaveBeenCalled()
    expect(api.searchScheduleProducts).not.toHaveBeenCalled()
    expect(wrapper.findAll('[data-shipping-detail]')).toHaveLength(2)
    expect(['合同号', 'SO', '洋行', '客PO', '工厂备案货号', '出货申报货号', '货物名称', '货物英文名称',
      '数量', '内装箱', '装箱数', '箱数', '总毛重', '总净重', '单箱毛重', '单箱净重', '出口国家', '品牌']
      .map(label => field(1, label).element.value))
      .toEqual(['AB-001', 'SO-01', '仙霸', 'PO-01', 'SKU', 'DEC', '积木', 'Blocks',
        '36', '6', '12', '3', '15', '12', '5', '4', '美国', '玩具品牌'])
    expect(wrapper.get('button[aria-label="第1行编辑外箱尺寸"]').text()).toContain('长 50.0 × 宽 40.0 × 高 30.0')
    expect(field(1, '总体积').element.placeholder).toBe('0.18')
    expect(field(2, '总体积').element.value).toBe('0.32')
    expect(field(2, '单箱体积（ft³）').element.value).toBe('2.1204')
    expect(field(2, '客PO').element.readOnly).toBe(false)
    await wrapper.get('input[aria-label="洋行"]').setValue('另一个洋行')
    expect(field(1, '洋行').element.value).toBe('仙霸')
    api.searchScheduleProducts.mockResolvedValueOnce([])
    await wrapper.get('input[aria-label="搜索合同号或备案货号"]').setValue('SKU')
    await button('搜索').trigger('click')
    await flushPromises()
    await button('生成柜货单').trigger('click')
    await flushPromises()
    const [factory, sheet] = api.exportBulkTruckSheet.mock.calls[0] as [string, BulkTruckDraft]
    expect(factory).toBe('huakang-a')
    expect(sheet).toMatchObject({ sourceFactoryId: factory, taskId: '', header: { vehicle: 'D023' }, lines: rows })
    expect(sheet.lines[0]).toMatchObject({ mailCargo: true, soEdited: true, countryEdited: true })
    expect(sheet.lines[0]!.id).not.toBe(sheet.lines[1]!.id)
    await field(1, '合同号').setValue('OTHER')
    expect(field(1, 'SO').element.value).toBe('')
    expect(field(2, 'SO').element.value).toBe('SO-01')
  })

  it('从合计栏追加邮件到末尾，保留原有货物，只有同合同同步 SO', async () => {
    const { wrapper, field, importCargo } = await truck()
    await importCargo(1, [cargo({ filingCode: 'OLD-A', so: 'BEFORE' }), cargo({ contract: 'B', filingCode: 'OLD-B', so: 'SO-B' })])
    await importCargo(3, [cargo({ filingCode: 'NEW-A' })], 0)
    expect(wrapper.findAll('[data-shipping-detail]')).toHaveLength(3)
    expect([1, 2, 3].map(row => [field(row, '工厂备案货号').element.value, field(row, 'SO').element.value])).toEqual([
      ['OLD-A', 'SO-01'], ['OLD-B', 'SO-B'], ['NEW-A', 'SO-01'],
    ])
    expect(api.exportBulkTruckSheet).not.toHaveBeenCalled()
  })

  it('替换指定行并拆开冲突合并，保留备注、板货、分隔、表头和其他明细，只同步新合同的 SO', async () => {
    const header = {
      contractNo: 'OLD', bookingNo: 'BOOKING', mailSoNumbers: ['OLD-SO'], poNo: '旧PO', country: '英国',
      transport: '原运输公司', factoryCarrier: '原运输公司', tradingHouse: '原洋行', brandName: '旧品牌', customerPickup: true,
    }
    const sharedCells = { so: 's', country: 'c', remark: 'r' }
    api.draftBulkTruckSheet.mockResolvedValueOnce({
      taskId: 'plan', sourceFactoryId: 'huakang-a', header: { ...header },
      lines: [
        { id: 'keep', contract: 'OLD', filingCode: 'A', name: '旧货甲', so: 'OLD-SO', remark: '合并备注', sharedCells },
        { id: 'target', contract: 'OLD', filingCode: 'B', name: '旧货乙', po: '旧行PO', so: 'OLD-SO', sharedCells,
          actualFactoryId: 'old-plant', mailSo: 'OLD-SO', boards: '3', shippingNote: '原船期', remark: '合并备注', blankAfter: true },
        { id: 'other', contract: 'AB-01', filingCode: 'C', name: '货物丙', so: 'OTHER', po: 'PO-C' },
        { id: 'same', contract: 'ab－001', filingCode: 'D', name: '货物丁', so: 'BEFORE', po: 'PO-D' },
      ],
    })
    const { wrapper, field, button, picker, importCargo } = await truck('plan')
    await importCargo(2, [cargo(), cargo({ po: '', country: '', brand: '', tradingHouse: '', innerPack: null })])
    expect(wrapper.findAll('[data-shipping-detail]')).toHaveLength(5)
    expect(wrapper.findAll('tr[aria-label="空白分隔行"]')).toHaveLength(1)
    expect(wrapper.find('input[aria-label="第2行备注"]').exists()).toBe(false)
    expect(field(1, '出口国家').element.value).toBe('英国')
    expect(field(2, '出口国家').element.value).toBe('美国')
    expect(['客PO', '洋行', '品牌', '出口国家'].map(label => field(3, label).element.value)).toEqual(['', '', '', ''])
    expect([1, 2, 3, 4, 5].map(row => field(row, 'SO').element.value))
      .toEqual(['OLD-SO', 'SO-01', 'SO-01', 'OTHER', 'SO-01'])
    await button('生成柜货单').trigger('click')
    await flushPromises()
    const sheet = api.exportBulkTruckSheet.mock.calls[0]![1] as BulkTruckDraft
    expect(sheet).toMatchObject({ taskId: 'plan', header })
    expect(sheet.lines[0]).toMatchObject({ id: 'keep', contract: 'OLD', filingCode: 'A', name: '旧货甲', sharedCells: { remark: 'r' } })
    expect(sheet.lines[1]).toMatchObject({ ...cargo(), boards: '3', remark: '合并备注', blankAfter: true, shippingNote: '原船期' })
    expect(sheet.lines[1]!.actualFactoryId).toBeUndefined()
    expect(sheet.lines[1]!.mailSo).toBeUndefined()
    expect(sheet.lines[1]!.sharedCells).toEqual({ remark: 'r' })
    expect(sheet.lines[2]).toMatchObject({ po: '', tradingHouse: '', country: '', brand: '', mailCargo: true })
    expect(sheet.lines[3]).toMatchObject({ id: 'other', contract: 'AB-01', filingCode: 'C', name: '货物丙', po: 'PO-C', so: 'OTHER' })
    expect(sheet.lines[4]).toMatchObject({ id: 'same', contract: 'ab－001', filingCode: 'D', name: '货物丁', po: 'PO-D', so: 'SO-01' })
    await wrapper.setProps({ factoryId: 'huakang-b' })
    expect(picker().props('disabled')).toBe(true)
    await importCargo(2, [cargo({ po: '跨厂' })], 1, 'huakang-b')
    expect(field(2, '客PO').element.value).toBe('PO-01')
  })

  it('按勾选顺序导入多份合同及分批行，原有匹配行只同步各自的 SO，冲突时整批不写', async () => {
    api.draftBulkTruckSheet.mockResolvedValueOnce({
      taskId: 'plan', sourceFactoryId: 'huakang-a', header: { contractNo: 'HEADER' },
      lines: ['ab－001', 'C-02', 'OLD', 'C-2'].map((contract, i) => ({
        id: String(i), contract, filingCode: 'KEEP' + i, name: '旧货', po: 'OLD' + i, so: 'BEFORE',
        sharedCells: i < 2 ? { so: 'mixed' } : undefined,
      })),
    })
    const { wrapper, field, button, importCargo } = await truck('plan')
    const rows = [cargo({ contract: 'C-02', so: 'SO-C', po: 'PO-C' }), cargo(), cargo({ po: 'PO-02' })]
    await importCargo(3, [...rows, cargo({ contract: 'Ｃ-02', so: 'CONFLICT' })])
    expect(wrapper.findAll('[data-shipping-detail]')).toHaveLength(4)
    expect(field(1, 'SO').element.value).toBe('BEFORE')
    expect(field(3, '合同号').element.value).toBe('OLD')
    await importCargo(3, rows)
    expect(field(1, 'SO').element.value).toBe('SO-01')
    expect(field(2, 'SO').element.value).toBe('SO-C')
    await button('生成柜货单').trigger('click')
    await flushPromises()
    const sheet = api.exportBulkTruckSheet.mock.calls[0]![1] as BulkTruckDraft
    expect(sheet.header.contractNo).toBe('HEADER')
    expect(sheet.lines.map(row => [row.contract, row.po, row.so])).toEqual([
      ['ab－001', 'OLD0', 'SO-01'], ['C-02', 'OLD1', 'SO-C'],
      ['C-02', 'PO-C', 'SO-C'], ['AB-001', 'PO-01', 'SO-01'], ['AB-001', 'PO-02', 'SO-01'],
      ['C-2', 'OLD3', 'BEFORE'],
    ])
    expect(sheet.lines[0]).toMatchObject({ id: '0', filingCode: 'KEEP0', name: '旧货' })
    expect(sheet.lines[1]).toMatchObject({ id: '1', filingCode: 'KEEP1', name: '旧货' })
  })

  it('拒绝异厂和已失效的预览，只复用连续空行，保留仅手填洋行的后续行', async () => {
    const { wrapper, field, button, importCargo } = await truck()
    await button('添加明细').trigger('click')
    await button('添加明细').trigger('click')
    const rows = [cargo(), cargo({ po: 'P2' }), cargo({ po: 'P3' })]
    await importCargo(1, rows, 3, 'huakang-b')
    await importCargo(1, [cargo(), cargo({ contract: '' })], 2)
    await importCargo(1, [cargo(), cargo({ so: 'OTHER' })], 2)
    expect(field(1, '合同号').element.value).toBe('')
    await field(3, '洋行').setValue('ZURU')
    await importCargo(1, rows, 3)
    expect(field(1, '合同号').element.value).toBe('')
    await importCargo(1, rows, 2)
    expect(wrapper.findAll('[data-shipping-detail]')).toHaveLength(4)
    expect([1, 2, 3].map(row => field(row, '客PO').element.value)).toEqual(['PO-01', 'P2', 'P3'])
    expect(field(4, '合同号').element.value).toBe('')
    expect(field(4, '洋行').element.value).toBe('ZURU')
  })

  it('行内核对中不允许写入，核对完成后清除旧提示并忽略迟到的表头排期', async () => {
    let finishHeader!: (items: unknown[]) => void
    let finishLookup!: (result: { rows: unknown[] }) => void
    api.searchScheduleProducts.mockReturnValueOnce(new Promise(resolve => { finishHeader = resolve }))
    api.listScheduleRows.mockReturnValueOnce(new Promise(resolve => { finishLookup = resolve }))
    const { wrapper, field, picker, importCargo } = await truck()
    await wrapper.get('.truck-form-row label input').setValue('OLD')
    await field(1, '合同号').setValue('OLD')
    await field(1, '工厂备案货号').setValue('OLD-CODE')
    expect(picker().props('disabled')).toBe(true)
    picker().vm.$emit('apply-many', [{ contract: 'OLD', so: 'BLOCKED' }])
    await importCargo(1, [cargo()])
    expect(field(1, '合同号').element.value).toBe('OLD')
    expect(field(1, 'SO').element.value).toBe('')
    finishLookup({ rows: [] })
    await flushPromises()
    expect(picker().props('disabled')).toBe(false)
    expect(wrapper.text()).toContain('未找到双号匹配的排期')
    await importCargo(1, [cargo()])
    finishHeader([{ contract_no: 'OLD', product_code: 'OLD-CODE', product_name: '旧排期' }])
    await flushPromises()
    expect(wrapper.findAll('[data-shipping-detail]')).toHaveLength(1)
    expect(field(1, '合同号').element.value).toBe('AB-001')
    expect(field(1, '工厂备案货号').element.value).toBe('SKU')
    expect(wrapper.text()).not.toContain('未找到双号匹配的排期')
  })
})
