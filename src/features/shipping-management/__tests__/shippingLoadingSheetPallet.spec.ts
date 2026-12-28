import { DOMWrapper, flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useAuthStore } from '@/stores/auth'
import ShippingLoadingSheetPanel from '../ShippingLoadingSheetPanel.vue'
import ShippingLoadingHeaderLayout from '../ShippingLoadingHeaderLayout.vue'
import ShippingContractMailSo from '../ShippingContractMailSo.vue'
import type { MailCargoImport, MailCargoLine } from '../contractMailCargo'
import ShippingBrandField from '../ShippingBrandField.vue'
import * as shippingDownloads from '../downloadBlob'
import type { LoadingDraft } from '@/api/shippingMail'

const exportLoadingSheetMock = vi.hoisted(() => vi.fn())
const draftLoadingSheetMock = vi.hoisted(() => vi.fn())
const listShippingTasksMock = vi.hoisted(() => vi.fn().mockResolvedValue([]))
const listScheduleRowsMock = vi.hoisted(() => vi.fn())
const searchProductsMock = vi.hoisted(() => vi.fn().mockResolvedValue([]))
const listLoadingSheetsMock = vi.hoisted(() => vi.fn())
const getLoadingSheetMock = vi.hoisted(() => vi.fn())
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
  getLoadingSheet: getLoadingSheetMock,
  listLoadingSheets: listLoadingSheetsMock,
  listScheduleRows: listScheduleRowsMock,
  listShippingSheetBrands: listShippingSheetBrandsMock,
  lookupScheduleLines: vi.fn().mockResolvedValue([]),
  openLoadingSheet: vi.fn(),
  renameLoadingSheet: renameLoadingSheetMock,
  searchScheduleProducts: searchProductsMock,
}))

vi.mock('@/api/shippingTasks', () => ({
  listShippingTasks: listShippingTasksMock,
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

function expectAlignedRows(table: HTMLTableElement) {
  const headings = Array.from(table.tHead!.rows[0]!.cells, cell => cell.textContent?.trim())
  const rows = Array.from(table.tBodies[0]!.rows)
  const occupied = rows.map(() => 0)
  for (const [index, row] of rows.entries()) {
    for (const cell of Array.from(row.cells)) {
      for (let offset = 0; offset < cell.rowSpan; offset++) {
        occupied[index + offset]! += cell.colSpan
      }
    }
    expect(occupied[index]).toBe(headings.length)
  }
  const totals = Array.from(rows.at(-1)!.cells)
  expect(totals.slice(0, -2).reduce((sum, cell) => sum + cell.colSpan, 0)).toBe(headings.indexOf('卡板数量'))
}

describe('ShippingLoadingSheetPanel', () => {
  beforeEach(() => {
    exportLoadingSheetMock.mockReset()
    draftLoadingSheetMock.mockReset()
    listLoadingSheetsMock.mockReset()
    listLoadingSheetsMock.mockResolvedValue([])
    listScheduleRowsMock.mockReset().mockResolvedValue({ rows: [] })
    listShippingSheetBrandsMock.mockReset().mockResolvedValue([])
    exportLoadingSheetMock.mockResolvedValue({ blob: new Blob(['xls-bytes']), filename: 'DK盐田W1柜.xls', number: 'W1' })
    getNextCabinetNumberMock.mockReset().mockResolvedValue('W1')
    vi.stubGlobal('URL', {
      createObjectURL: vi.fn().mockReturnValue('blob:mock-xls'),
      revokeObjectURL: vi.fn(),
    })
  })

  it.each([
    ['huakang-a', '华兴玩具制品（河源）有限公司', undefined, ''],
    ['huakang-b', '邮件公司', true, '邮件公司'],
    ['huakang-d', '华兴玩具制品（河源）有限公司', true, '华兴玩具制品（河源）有限公司'],
    ['huadeng', '', false, ''],
  ] as const)('柜货单 %s 未识别发货商时留空，可手填或从名单选择', async (factoryId, shipper, shipperFromMail, expected) => {
    const draft = structuredClone(SAMPLE_DRAFT)
    draft.header.shipper = shipper
    draftLoadingSheetMock.mockResolvedValueOnce({ ...draft, shipperFromMail })
    const wrapper = mount(ShippingLoadingSheetPanel, { props: { factoryId, initialTaskId: draft.taskId } })
    try {
      await flushPromises()
      const input = wrapper.get<HTMLInputElement>('input[aria-label="发货商"]')
      expect(input.element.value).toBe(expected)
      expect(input.element.readOnly).toBe(false)
      expect(wrapper.find('button[aria-label="选择发货商"]').exists()).toBe(true)
      await input.setValue('本厂手填')
      expect(input.element.value).toBe('本厂手填')
    } finally { wrapper.unmount() }
  })

  it.each(['huaxing', 'huadeng'])('keeps the booking and carrier together on successive same-contract imports in %s', async factoryId => {
    const previous = structuredClone(SAMPLE_DRAFT)
    previous.header.bookingNo = previous.header.soNo
    const next = structuredClone(SAMPLE_DRAFT)
    next.taskId = 'task-2'
    Object.assign(next.header, {
      bookingNo: '281773830', soNo: '281773830', originPort: '蛇口',
      transportCompany: 'Maersk A/S', tableName: 'Maersk A/S运输，出蛇口',
    })
    draftLoadingSheetMock.mockImplementation(async (_factory, id) => structuredClone(id === previous.taskId ? previous : next))
    const wrapper = mount(ShippingLoadingSheetPanel, {
      props: { factoryId, initialDraft: previous },
      global: { stubs: { ShippingOptionMenu: true } },
    })
    try {
      await flushPromises()
      const input = (label: string) => wrapper.findAll('label').find(el => el.text().startsWith(label))!.get<HTMLInputElement>('input').element.value
      expect(input('订仓号')).toBe(previous.header.soNo)
      expect(input('出港口')).toBe('盐田')
      await wrapper.setProps({ initialDraft: next })
      await flushPromises()
      expect(draftLoadingSheetMock).toHaveBeenLastCalledWith(factoryId, 'task-2')
      expect(input('订仓号')).toBe('281773830')
      expect(input('运输公司')).toBe('Maersk A/S')
      expect(input('出港口')).toBe('蛇口')
      expect(wrapper.getComponent(ShippingLoadingHeaderLayout).text()).not.toContain('表格名称')
    } finally {
      wrapper.unmount()
    }
  })

  it('柜货单跨备案号和合同删除选中文字，取消不改，确认后导出各行剩余货名', async () => {
    const draft = structuredClone(SAMPLE_DRAFT)
    const first = draft.lines[0]!
    first.description = 'Hello Kitty 4款盲盒混装(1L版'
    first.productNames = { zh: first.description, en: 'Blind boxes' }
    draft.lines.push({ ...first, id: 'b', contract: 'B', filingCode: '999', description: '公仔(1L版', productNames: undefined },
      { ...first, id: 'c', contract: 'C', filingCode: '122', description: '积木(2L版', productNames: undefined })
    const wrapper = mount(ShippingLoadingSheetPanel, {
      props: { factoryId: 'huaxing', initialDraft: draft, pickedSchedule: true }, attachTo: document.body,
    })
    const page = new DOMWrapper(document.body)
    const name = (i: number) => wrapper.get<HTMLInputElement>(`[aria-label="第${i}行货物名称"]`).element.value
    try {
      await flushPromises()
      await wrapper.get('[aria-label="第1行选择货物名称显示方式"]').trigger('click')
      await flushPromises()
      const menu = page.get('[aria-label="第1行货物名称显示方式"]')
      const source = menu.get<HTMLTextAreaElement>('textarea[placeholder="可补填中文名称"]')
      source.element.setSelectionRange(first.description.indexOf('('), first.description.length)
      await source.trigger('select')
      const remove = menu.findAll('button').find(b => b.text() === '删除相同文字')!
      await remove.trigger('click')
      const preview = () => menu.get('[aria-label="批量删除相同文字"]')
      expect(preview().text()).toContain('匹配 2 行')
      expect(preview().get<HTMLTextAreaElement>('textarea').element.value).toBe('(1L版')
      await preview().findAll('button').find(b => b.text() === '取消')!.trigger('click')
      expect(name(1)).toBe(first.description)
      expect(name(2)).toBe('公仔(1L版')
      await remove.trigger('click')
      await preview().findAll('button').find(b => b.text() === '确认删除')!.trigger('click')
      await flushPromises()
      expect([1, 2, 3].map(name)).toEqual(['Hello Kitty 4款盲盒混装', '公仔', '积木(2L版'])
      await wrapper.get('[aria-label="D 柜编号"]').setValue('155')
      await wrapper.findAll('button').find(b => b.text() === '生成柜货单')!.trigger('click')
      await flushPromises()
      const payload: LoadingDraft = exportLoadingSheetMock.mock.calls[0]?.[1]
      expect(payload.lines[0]?.productNames).toEqual({ ...first.productNames, display: 'custom', custom: name(1) })
      expect(payload.lines[1]).toMatchObject({ contract: 'B', filingCode: '999', description: '公仔' })
      expect(payload.lines[2]?.description).toBe('积木(2L版')
    } finally { wrapper.unmount() }
  })

  it('switches cabinet product names per row, preserves edits and exports the displayed languages', async () => {
    const draft = structuredClone(SAMPLE_DRAFT)
    const first = draft.lines[0]!
    first.description = '拼装车'
    first.productNames = { zh: '拼装车', en: 'Build a Car' }
    draft.lines.push({ ...first, id: 'second', productNames: undefined, description: '积木' })
    const wrapper = mount(ShippingLoadingSheetPanel, {
      props: { factoryId: 'huaxing', initialDraft: draft, pickedSchedule: true }, attachTo: document.body,
    })
    const field = (name: string) => wrapper.get<HTMLInputElement>(`input[aria-label="${name}"]`)
    const page = new DOMWrapper(document.body)
    async function choose(label: string) {
      await wrapper.get('button[aria-label="第1行选择货物名称显示方式"]').trigger('click')
      await flushPromises()
      const panel = page.get('[aria-label="第1行货物名称显示方式"]')
      expect(panel.findAll('button').map(item => item.text())).toEqual(expect.arrayContaining(['显示中文名称', '显示英文名称', '显示中英文名称', '应用自选']))
      await panel.findAll('button').find(item => item.text() === label)!.trigger('click')
      await flushPromises()
    }
    try {
      await flushPromises()
      await choose('显示英文名称')
      expect(field('第1行货物名称').element.value).toBe('Build a Car')
      await field('第1行货物名称').setValue('Build a Car XL')
      await choose('显示中文名称')
      expect(field('第1行货物名称').element.value).toBe('拼装车')
      await choose('显示中英文名称')
      expect(field('第1行货物英文名称').element.value).toBe('Build a Car XL')
      await field('第1行货物名称').setValue('拼装车大号')
      expect(field('第2行货物名称').element.value).toBe('积木')
      await field('D 柜编号').setValue('108')
      await wrapper.findAll('button').find(button => button.text() === '生成柜货单')!.trigger('click')
      await flushPromises()
      const payload: LoadingDraft = exportLoadingSheetMock.mock.calls[0]?.[1]
      expect(payload.lines[0]).toMatchObject({
        description: '拼装车大号 / Build a Car XL',
        productNames: { zh: '拼装车大号', en: 'Build a Car XL', display: 'both' },
      })
      expect(payload.lines[1]?.description).toBe('积木')
      expect(first.description).toBe('拼装车')
      expect(first.productNames.en).toBe('Build a Car')
    } finally { wrapper.unmount() }
  })

  it('combines selected parts of both names and exports a confirmed copy only on matching cabinet rows', async () => {
    const draft = structuredClone(SAMPLE_DRAFT)
    const names = { zh: '万圣节装饰品 (HS 9505.90)', en: 'Halloween decoration' }
    const first = draft.lines[0]!
    first.description = names.zh
    first.productNames = names
    first.filingCode = '40499'
    draft.lines.push({ ...first, id: 'second', filingCode: '40498', productNames: undefined, description: '积木' })
    draft.lines.push({ ...first, id: 'third', contract: 'C3', productNames: undefined, description: '原有名称' })
    const wrapper = mount(ShippingLoadingSheetPanel, {
      props: { factoryId: 'huaxing', initialDraft: draft, pickedSchedule: true }, attachTo: document.body,
    })
    const page = new DOMWrapper(document.body)
    const field = (name: string) => wrapper.get<HTMLInputElement>(`input[aria-label="${name}"]`)
    async function openMenu() {
      await wrapper.get('button[aria-label="第1行选择货物名称显示方式"]').trigger('click')
      await flushPromises()
      return page.get('[aria-label="第1行货物名称显示方式"]')
    }
    try {
      await flushPromises()
      const panel = await openMenu()
      const custom = panel.get<HTMLTextAreaElement>('textarea[aria-label="自选文字"]')
      const button = (label: string) => panel.findAll('button').find(item => item.text() === label)!
      expect(button('应用自选').attributes('disabled')).toBeDefined()
      for (const [language, end] of [['中文', 6], ['英文', 9]] as const) {
        const source = panel.get<HTMLTextAreaElement>(`textarea[placeholder="可补填${language}名称"]`)
        source.element.focus()
        source.element.setSelectionRange(0, end)
        await source.trigger('select')
        if (language === '中文') await button('添加选中文字').trigger('click')
        custom.element.focus()
        await custom.trigger('click')
      }
      expect(custom.element.value).toBe('万圣节装饰品Halloween')
      await custom.setValue('万圣节装饰品 / Halloween')
      await button('应用自选').trigger('click')
      await flushPromises()
      expect(field('第1行货物名称').element.value).toBe('万圣节装饰品 / Halloween')
      const reopened = await openMenu()
      await reopened.get('textarea[aria-label="自选文字"]').setValue('放弃本次修改')
      await reopened.findAll('button').find(item => item.text() === '取消')!.trigger('click')
      await flushPromises()
      expect(field('第3行货物名称').element.value).toBe('原有名称')
      await wrapper.get('button[aria-label="第1行同步货物名称"]').trigger('click')
      await flushPromises()
      const dialog = page.get('[role="dialog"]')
      await dialog.get('input[aria-label="全选同备案货号的其他行"]').setValue(true)
      await dialog.findAll('button').find(item => item.text() === '确认同步')!.trigger('click')
      await flushPromises()
      expect(field('第3行货物名称').element.value).toBe('万圣节装饰品 / Halloween')
      await field('D 柜编号').setValue('155')
      await wrapper.findAll('button').find(item => item.text() === '生成柜货单')!.trigger('click')
      await flushPromises()
      const payload: LoadingDraft = exportLoadingSheetMock.mock.calls[0]?.[1]
      expect(payload.lines[0]).toMatchObject({
        description: '万圣节装饰品 / Halloween',
        productNames: { ...names, display: 'custom', custom: '万圣节装饰品 / Halloween' },
      })
      expect(payload.lines[1]?.description).toBe('积木')
      expect(payload.lines[2]).toMatchObject({
        description: '万圣节装饰品 / Halloween',
        productNames: { zh: '原有名称', display: 'custom', custom: '万圣节装饰品 / Halloween' },
      })
      expect(first.description).toBe(names.zh)
    } finally { wrapper.unmount() }
  })

  it('does not treat a carrier as an English product name and keeps the original until the missing name is supplied', async () => {
    const draft = structuredClone(SAMPLE_DRAFT)
    draft.header.transportCompany = 'CMA CGM'
    const original = '纺织品类货品 (CMA CGM)'
    draft.lines[0]!.description = original
    let resolveSchedule!: (next: LoadingDraft) => void
    draftLoadingSheetMock.mockReturnValueOnce(new Promise<LoadingDraft>(resolve => { resolveSchedule = resolve }))
    const wrapper = mount(ShippingLoadingSheetPanel, {
      props: { factoryId: 'huaxing', initialDraft: draft }, attachTo: document.body,
    })
    try {
      await flushPromises()
      await wrapper.get('button[aria-label="第1行选择货物名称显示方式"]').trigger('click')
      await flushPromises()
      const panel = new DOMWrapper(document.body).get('[aria-label="第1行货物名称显示方式"]')
      const english = panel.get<HTMLTextAreaElement>('textarea[placeholder="可补填英文名称"]')
      const chooseEnglish = panel.findAll('button').find(button => button.text() === '显示英文名称')!
      expect(english.element.value).toBe('')
      await chooseEnglish.trigger('click')
      await flushPromises()
      expect(panel.get('[role="alert"]').text()).toContain('补填英文名称')
      expect(document.activeElement).toBe(english.element)
      const value = () => wrapper.get<HTMLInputElement>('input[aria-label="第1行货物名称"]').element.value
      expect(value()).toBe(original)
      await english.setValue('Textile goods')
      await chooseEnglish.trigger('click')
      await flushPromises()
      expect(value()).toBe('Textile goods')
      resolveSchedule(draft)
      await flushPromises()
      expect(value()).toBe('Textile goods')
    } finally { wrapper.unmount() }
  })

  it('recognizes typed English names and splits pasted names on demand without changing the original on cancel', async () => {
    const draft = structuredClone(SAMPLE_DRAFT)
    draft.lines[0]!.description = ''
    const wrapper = mount(ShippingLoadingSheetPanel, {
      props: { factoryId: 'huaxing', initialDraft: draft, pickedSchedule: true }, attachTo: document.body,
    })
    try {
      await flushPromises()
      const field = wrapper.get<HTMLInputElement>('input[aria-label="第1行货物名称"]')
      const trigger = wrapper.get('button[aria-label="第1行选择货物名称显示方式"]')
      await field.setValue('Wood blocks')
      expect(trigger.attributes('title')).toBe('显示英文名称')
      const raw = '积木 / Wood blocks'
      await field.setValue(raw)
      await trigger.trigger('click')
      await flushPromises()
      const menu = new DOMWrapper(document.body).get('[aria-label="第1行货物名称显示方式"]')
      const chinese = menu.get<HTMLTextAreaElement>('[placeholder="可补填中文名称"]')
      expect(chinese.element.value).toBe('积木')
      expect(menu.get<HTMLTextAreaElement>('[placeholder="可补填英文名称"]').element.value).toBe('Wood blocks')
      await chinese.setValue('取消这次更改')
      await trigger.trigger('click')
      await flushPromises()
      expect(field.element.value).toBe(raw)
    } finally { wrapper.unmount() }
  })

  function mountCountries(countries: string[], header = '美国', sourceFactoryId = 'huaxing') {
    const store = new Map<string, string>()
    const setItem = vi.fn((key: string, value: string) => { store.set(key, value) })
    vi.stubGlobal('localStorage', { getItem: (key: string) => store.get(key) ?? null, setItem })
    const pinia = createPinia()
    const auth = useAuthStore(pinia)
    auth.$patch({ currentUser: { id: 'alice' } })
    const draft = structuredClone(SAMPLE_DRAFT)
    draft.header.destinationCountry = header
    draft.sourceFactoryId = sourceFactoryId
    draft.lines = countries.map((country, i) => ({ ...draft.lines[0]!, id: String(i), country }))
    const wrapper = mount(ShippingLoadingSheetPanel, {
      props: { factoryId: 'huaxing', initialDraft: draft, pickedSchedule: true },
      global: { plugins: [pinia] }, attachTo: document.body,
    })
    const page = new DOMWrapper(document.body)
    const field = (row: number) => wrapper.get<HTMLInputElement>(`input[aria-label="第${row}行目的国"]`)
    async function open(row: number, action?: string) {
      await wrapper.get(`button[aria-label="第${row}行选择目的国"]`).trigger('keydown', { key: 'Enter' })
      await flushPromises()
      const menu = page.get('[role="menu"]')
      const items = menu.findAll('[role="menuitem"]')
      const labels = items.map(item => item.text())
      if (action) {
        expect(labels).toContain(action)
        await items.find(item => item.text() === action)!.trigger('click')
        await flushPromises()
      }
      return labels
    }
    const saved = () => JSON.parse(store.get('shipping-options:huaxing:alice:destinationCountry') ?? 'null')
    async function selectRows(label: string, numbers: number[] | 'all' = []) {
      await wrapper.get(`button[aria-label="合并${label}单元格"]`).trigger('click')
      await flushPromises()
      const menu = page.get(`[role="dialog"][aria-label="合并${label}单元格"]`)
      const button = (text: string) => menu.findAll('button').find(item => item.text() === text)!
      if (numbers === 'all') await button('全选').trigger('click')
      else for (const n of numbers) await menu.get(`input[aria-label="选择第${n}行${label}"]`).setValue(true)
      async function confirm(text = '合并所选') {
        expect(button(text).attributes('disabled')).toBeUndefined()
        await button(text).trigger('click')
        await flushPromises()
      }
      return { menu, button, confirm }
    }
    async function submit() {
      await wrapper.get('input[aria-label="D 柜编号"]').setValue('116')
      await wrapper.findAll('button').find(b => b.text() === '生成柜货单')!.trigger('click')
      await flushPromises()
      return exportLoadingSheetMock.mock.calls.at(-1)![1] as LoadingDraft
    }
    return { wrapper, field, open, page, draft, auth, saved, setItem, selectRows, submit }
  }

  const mailCargo: MailCargoLine = {
    contract: '001/2', so: 'SO-004', tradingHouse: '仙霸', po: 'PO-001', country: '日本', brand: '品牌A',
    name: '积木', productNames: { zh: '积木', en: 'Blocks' }, filingCode: '950590-2171173340', declareCode: 'D-01',
    quantity: 30, coefficient: 10, cartons: 3, innerPack: 5, grossWeight: 9, netWeight: 6,
    grossPerCarton: 3, netPerCarton: 2, cartonDimensions: { cartonLength: 40, cartonWidth: 30, cartonHeight: 20 },
    cbm: 0.072, cbmPerCarton: 0.024,
  }

  const pendingHeader: MailCargoLine = {
    headerOnly: true, contract: '001/2', so: 'PENDING-SO', po: 'MAIL-PO', brand: '邮件品牌',
    tradingHouse: '邮件洋行', country: '日本', filingCode: '', declareCode: '', name: '',
    quantity: null, coefficient: null, cartons: null, grossWeight: null, netWeight: null,
    grossPerCarton: null, netPerCarton: null, cbm: null, cbmPerCarton: null,
  }

  it('keeps pending cabinet identifiers when a filing code is added and ignores a different PO', async () => {
    const { wrapper, submit } = mountCountries(['英国'])
    try {
      await flushPromises()
      wrapper.getComponent(ShippingContractMailSo).vm.$emit('import-lines', {
        sourceFactoryId: 'huaxing', targetIndex: 0, lines: [pendingHeader], replaceCount: 0,
      } satisfies MailCargoImport)
      await flushPromises()
      const row = { contract_no: '001/2', product_code: 'CODE', product_name: '拼图', quantity: 90, packing: 10,
        customer_po: 'OTHER', brand: '旧品牌', trading_house: '旧洋行', country: '德国', so_number: 'OLD' }
      listScheduleRowsMock.mockResolvedValueOnce({ rows: [row] })
      const code = wrapper.get('input[aria-label="第1行备案货号"]')
      await code.setValue('CODE')
      await flushPromises()
      expect(wrapper.text()).toContain('客户 PO 与待补行不一致')
      listScheduleRowsMock.mockResolvedValueOnce({ rows: [{ ...row, customer_po: 'MAIL-PO' }] })
      await code.trigger('keydown.enter')
      await flushPromises()
      expect((await submit()).lines[0]).toMatchObject({ so: 'PENDING-SO', cartonMark: 'MAIL-PO', brand: '邮件品牌',
        tradingCompany: '邮件洋行', country: '日本', description: '拼图', quantity: 90, cartons: 9, mailCargo: true })
    } finally { wrapper.unmount(); vi.unstubAllGlobals() }
  })

  it('fills missing PO and brand from a pending booking without replacing cargo for the same contract', async () => {
    const { wrapper, draft, submit } = mountCountries(['德国', '英国'])
    try {
      Object.assign(draft.lines[0]!, {
        contract: '001/2', so: 'OLD', cartonMark: '', brand: '', tradingCompany: '原洋行',
        filingCode: 'SKU-1', declareCode: 'DEC-1', description: '玩具车', pallet: 2,
      })
      Object.assign(draft.lines[1]!, { contract: '００１/２', so: 'OLD', cartonMark: 'KEEP-PO', brand: '原品牌', filingCode: 'SKU-2' })
      await wrapper.setProps({ initialDraft: structuredClone(draft) })
      await flushPromises()
      wrapper.getComponent(ShippingContractMailSo).vm.$emit('import-lines', {
        sourceFactoryId: 'huaxing', targetIndex: 0, lines: [{ ...pendingHeader }], replaceCount: 1,
      } satisfies MailCargoImport)
      await flushPromises()
      expect(wrapper.findAll('tr[data-shipping-detail]')).toHaveLength(2)
      expect(wrapper.get<HTMLInputElement>('input[aria-label="第1行客PO"]').element.value).toBe('MAIL-PO')
      expect(wrapper.get<HTMLInputElement>('input[aria-label="第1行品牌"]').element.value).toBe('邮件品牌')
      expect(exportLoadingSheetMock).not.toHaveBeenCalled()
      const sent = await submit()
      expect(sent.header).toMatchObject({ contractNo: 'PE264516', soNo: '2171173340' })
      expect(sent.lines).toMatchObject([
        { contract: '001/2', so: 'PENDING-SO', cartonMark: 'MAIL-PO', brand: '邮件品牌', tradingCompany: '原洋行',
          country: '德国', filingCode: 'SKU-1', declareCode: 'DEC-1', description: '玩具车', quantity: 600, cartons: 50, pallet: 2 },
        { contract: '００１/２', so: 'PENDING-SO', cartonMark: 'KEEP-PO', brand: '原品牌', filingCode: 'SKU-2', quantity: 600 },
      ])
      for (const line of sent.lines) expect(line).not.toHaveProperty('headerOnly')
    } finally { wrapper.unmount(); vi.unstubAllGlobals() }
  })

  it('inserts a pending booking before a different contract and keeps missing product fields empty', async () => {
    const { wrapper, draft, submit } = mountCountries(['德国', '英国'])
    try {
      Object.assign(draft.lines[0]!, { contract: 'FIRST', so: 'SO-1', filingCode: 'SKU-1' })
      Object.assign(draft.lines[1]!, {
        contract: 'OLD', so: 'SO-2', filingCode: 'SKU-2', description: '玩具车',
        cartonMark: 'OLD-PO', brand: '原品牌', pallet: 3, cabinetRemark: '保留',
      })
      await wrapper.setProps({ initialDraft: structuredClone(draft) })
      await flushPromises()
      wrapper.getComponent(ShippingContractMailSo).vm.$emit('import-lines', {
        sourceFactoryId: 'huaxing', targetIndex: 1, lines: [{ ...pendingHeader }], replaceCount: 0,
      } satisfies MailCargoImport)
      await flushPromises()
      expect(wrapper.findAll('tr[data-shipping-detail]')).toHaveLength(3)
      expect(wrapper.get<HTMLInputElement>('input[aria-label="第2行备案货号"]').element.value).toBe('')
      expect(wrapper.get<HTMLInputElement>('input[aria-label="第2行箱数"]').element.value).toBe('')
      const sent = await submit()
      expect(sent.header).toMatchObject({ contractNo: 'PE264516', soNo: '2171173340' })
      expect(sent.lines).toMatchObject([
        { contract: 'FIRST', so: 'SO-1', filingCode: 'SKU-1', quantity: 600 },
        { contract: '001/2', so: 'PENDING-SO', cartonMark: 'MAIL-PO', brand: '邮件品牌', tradingCompany: '邮件洋行',
          country: '日本', filingCode: '', description: '', quantity: null, cartons: null, grossWeight: null, netWeight: null },
        { contract: 'OLD', so: 'SO-2', filingCode: 'SKU-2', description: '玩具车', quantity: 600,
          cartons: 50, cartonMark: 'OLD-PO', brand: '原品牌', pallet: 3, cabinetRemark: '保留' },
      ])
      for (const line of sent.lines) expect(line).not.toHaveProperty('headerOnly')
    } finally { wrapper.unmount(); vi.unstubAllGlobals() }
  })

  it('appends a mail group from the footer without replacing existing cabinet cargo', async () => {
    const { wrapper, draft, submit } = mountCountries(['英国', '德国'])
    try {
      Object.assign(draft.lines[0]!, { contract: '001/2', so: 'BEFORE', filingCode: 'OLD-A' })
      Object.assign(draft.lines[1]!, { contract: 'OTHER', so: 'SO-B', filingCode: 'OLD-B' })
      await wrapper.setProps({ initialDraft: structuredClone(draft) })
      await flushPromises()
      const picker = wrapper.get('td[data-pin="summary"]').getComponent(ShippingContractMailSo)
      picker.vm.$emit('import-lines', {
        sourceFactoryId: 'huaxing', targetIndex: 2, lines: [mailCargo], replaceCount: 0,
      } satisfies MailCargoImport)
      await flushPromises()
      expect(wrapper.findAll('tr[data-shipping-detail]')).toHaveLength(3)
      expect(exportLoadingSheetMock).not.toHaveBeenCalled()
      const sent = await submit()
      expect(sent.lines.map(line => [line.filingCode, line.so, line.quantity])).toEqual([
        ['OLD-A', mailCargo.so, 600], ['OLD-B', 'SO-B', 600], [mailCargo.filingCode, mailCargo.so, 30],
      ])
    } finally { wrapper.unmount(); vi.unstubAllGlobals() }
  })

  it('imports a complete mail group at the selected row, reuses blanks and keeps other cargo in order', async () => {
    const { wrapper, draft, submit } = mountCountries(['英国', '德国', '', '法国'])
    try {
      const [before, target, blank, after] = draft.lines
      Object.assign(before!, { contract: '００１/２', so: 'OLD', filingCode: 'BEFORE' })
      Object.assign(target!, {
        contract: 'PREVIOUS', pallet: 1.5, category: '车缝', cabinetRemark: '保留备注', blankAfter: true,
        cartonsEdited: true, cbmOverride: 12, brand: '旧品牌', productNames: { zh: '旧货名', en: 'Old' },
        source: { so: 'OLD', country: '德国' },
      })
      Object.assign(after!, { contract: '001/3', so: 'OTHER', filingCode: 'AFTER' })
      draft.lines[2] = {
        id: blank!.id, contract: '', tradingCompany: 'DK', filingCode: '', declareCode: '', description: '',
        quantity: null, cartons: null, grossWeight: null, netWeight: null, grossPerCarton: null, netPerCarton: null,
        cbm: null, category: '塑胶', department: 'W',
      }
      draft.header.poNo = '旧表头 PO'
      await wrapper.setProps({ initialDraft: structuredClone(draft) })
      await flushPromises()
      const lines = [mailCargo, { ...mailCargo, po: 'PO-002' }, {
        ...mailCargo, filingCode: 'SIZE-001', po: '', country: '', cartonDimensions: null, cbmOverride: 0.2,
      }]
      wrapper.getComponent(ShippingContractMailSo).vm.$emit('import-lines', {
        sourceFactoryId: 'huaxing', targetIndex: 1, lines, replaceCount: 2,
      })
      await flushPromises()
      expect(exportLoadingSheetMock).not.toHaveBeenCalled()
      expect(wrapper.findAll('tr[data-shipping-detail]')).toHaveLength(5)
      const field = (name: string) => wrapper.get<HTMLInputElement>(`input[aria-label="${name}"]`).element
      expect(field('第2行洋行/客名').value).toBe('仙霸')
      expect(field('第2行货物名称').value).toBe('积木')
      expect(field('第2行总毛重').value).toBe('9')
      expect(field('第3行客PO').value).toBe('PO-002')
      expect(field('第4行客PO').placeholder).toBe('')
      expect(field('第4行目的国').placeholder).toBe('')
      expect(wrapper.text()).toContain('40 × 30 × 20')
      expectAlignedRows(wrapper.get<HTMLTableElement>('table').element)
      const sent = await submit()
      expect(sent.header).toMatchObject({ contractNo: 'PE264516', soNo: '2171173340', poNo: '旧表头 PO' })
      expect(sent.lines.map(line => [line.filingCode, line.so])).toEqual([
        ['BEFORE', 'SO-004'], ['950590-2171173340', 'SO-004'], ['950590-2171173340', 'SO-004'],
        ['SIZE-001', 'SO-004'], ['AFTER', 'OTHER'],
      ])
      expect(sent.lines[1]).toMatchObject({
        contract: '001/2', tradingCompany: '仙霸', description: '积木', productNames: mailCargo.productNames,
        cartonMark: 'PO-001', declareCode: 'D-01', brand: '品牌A', country: '日本', quantity: 30, coefficient: 10,
        cartons: 3, innerPack: 5, grossWeight: 9, netWeight: 6, grossPerCarton: 3, netPerCarton: 2,
        cartonDimensions: mailCargo.cartonDimensions, cbm: 0.072, mailCargo: true,
        pallet: 1.5, category: '车缝', cabinetRemark: '保留备注', blankAfter: true,
      })
      expect(sent.lines[1]?.source).toBeUndefined()
      expect(sent.lines[1]?.cartonsEdited).toBeUndefined()
      expect(sent.lines[1]?.cbmOverride).toBeUndefined()
      expect(sent.lines[3]).toMatchObject({ cartonMark: '', country: '', cartonDimensions: null, cbmOverride: 0.2 })
      expect(new Set(sent.lines.map(line => line.id)).size).toBe(5)
      expect(sent.lines[1]!.id).not.toBe(target!.id)
      await wrapper.get('input[aria-label="洋行/客名"]').setValue('新表头')
      await wrapper.getComponent(ShippingBrandField).get('input').setValue('新品牌')
      expect(field('第1行洋行/客名').value).toBe('新表头')
      expect(field('第2行洋行/客名').value).toBe('仙霸')
      expect(field('第2行品牌').value).toBe('品牌A')
    } finally { wrapper.unmount(); vi.unstubAllGlobals() }
  })

  it('imports selected contracts in order, preserving split deliveries and the rest of a merged contract', async () => {
    const { wrapper, draft, submit } = mountCountries(['德国', '德国', '德国', '英国', '法国'])
    try {
      draft.lines.forEach((line, index) => {
        line.contract = ['001/2', '001/2', '001/2', 'b－02', '001/3'][index]!
        line.so = 'BEFORE'
        line.cartonMark = 'OLD-' + index
        if (index < 3) line.sharedCells = { contract: 'merged' }
      })
      await wrapper.setProps({ initialDraft: structuredClone(draft) })
      await flushPromises()
      const picker = wrapper.getComponent(ShippingContractMailSo)
      const lines = [
        { ...mailCargo, contract: 'B-02', so: 'SO-B', po: 'PO-B' },
        mailCargo, { ...mailCargo, po: 'PO-002' },
      ]
      const payload = { sourceFactoryId: 'huaxing', targetIndex: 0, lines, replaceCount: 1 }
      picker.vm.$emit('import-lines', {
        ...payload, lines: [...lines, { ...mailCargo, contract: 'Ｂ-02', so: 'CONFLICT' }],
      })
      await flushPromises()
      expect(wrapper.findAll('tr[data-shipping-detail]')).toHaveLength(5)
      expect(wrapper.get<HTMLInputElement>('input[aria-label="第1行SO"]').element.value).toBe('BEFORE')
      expect(wrapper.get('input[aria-label="第1行合同号"]').element.closest('td')?.rowSpan).toBe(3)
      picker.vm.$emit('import-lines', payload)
      await flushPromises()
      expect(wrapper.get('input[aria-label="第4行合同号"]').element.closest('td')?.rowSpan).toBe(2)
      expectAlignedRows(wrapper.get<HTMLTableElement>('table').element)
      expect(exportLoadingSheetMock).not.toHaveBeenCalled()
      const sent = await submit()
      expect(sent.header).toMatchObject({ contractNo: 'PE264516', soNo: '2171173340' })
      expect(sent.lines.map(line => [line.contract, line.cartonMark, line.so])).toEqual([
        ['B-02', 'PO-B', 'SO-B'], ['001/2', 'PO-001', 'SO-004'], ['001/2', 'PO-002', 'SO-004'],
        ['001/2', 'OLD-1', 'SO-004'], ['001/2', 'OLD-2', 'SO-004'],
        ['b－02', 'OLD-3', 'SO-B'], ['001/3', 'OLD-4', 'BEFORE'],
      ])
      expect(sent.lines.slice(3).map(line => line.description)).toEqual(draft.lines.slice(1).map(line => line.description))
    } finally { wrapper.unmount(); vi.unstubAllGlobals() }
  })

  it('rejects a stale or foreign import and splits overlapping cabinet cells without hiding different values', async () => {
    const { wrapper, draft, submit } = mountCountries(['德国', '德国', '德国'])
    try {
      for (const line of draft.lines) {
        line.sharedCells = { country: 'countries', contract: 'contracts', remark: 'remarks' }
        line.cabinetRemark = '同组备注'
      }
      await wrapper.setProps({ initialDraft: structuredClone(draft) })
      await flushPromises()
      const picker = wrapper.getComponent(ShippingContractMailSo)
      const payload = { sourceFactoryId: 'huaxing', targetIndex: 0, lines: [mailCargo, { ...mailCargo, country: '韩国' }], replaceCount: 1 }
      picker.vm.$emit('import-lines', { ...payload, sourceFactoryId: 'huadeng' })
      picker.vm.$emit('import-lines', { ...payload, replaceCount: 2 })
      await flushPromises()
      expect(wrapper.findAll('tr[data-shipping-detail]')).toHaveLength(3)
      picker.vm.$emit('import-lines', payload)
      await flushPromises()
      expect(wrapper.findAll<HTMLInputElement>('input[aria-label$="行目的国"]').map(input => input.element.value))
        .toEqual(['日本', '韩国', '德国'])
      expect(wrapper.get('input[aria-label="第3行合同号"]').element.closest('td')?.rowSpan).toBe(2)
      expectAlignedRows(wrapper.get<HTMLTableElement>('table').element)
      const sent = await submit()
      expect(sent.lines.map(line => [line.contract, line.cabinetRemark])).toEqual([
        ['001/2', '同组备注'], ['001/2', undefined], ['PE264516', '同组备注'], ['PE264516', '同组备注'],
      ])
    } finally { wrapper.unmount(); vi.unstubAllGlobals() }
  })

  it('creates an unsaved cabinet from the starter row without selecting a schedule or generating a sheet', async () => {
    vi.stubGlobal('localStorage', { getItem: () => null, setItem: vi.fn() })
    const wrapper = mount(ShippingLoadingSheetPanel, { props: { factoryId: 'huadeng' } })
    try {
      await flushPromises()
      expect(wrapper.find('input[aria-label="D 柜编号"]').exists()).toBe(false)
      const summary = wrapper.get('td[data-pin="summary"]')
      expect(summary.findAll('button').map(b => b.text())).toEqual(['选邮件'])
      summary.getComponent(ShippingContractMailSo).vm.$emit('import-lines', {
        sourceFactoryId: 'huadeng', targetIndex: 0, lines: [mailCargo], replaceCount: 1,
      })
      await flushPromises()
      expect(wrapper.get<HTMLInputElement>('input[aria-label="D 柜编号"]').element.value).toBe('')
      expect(wrapper.get<HTMLInputElement>('input[aria-label="第1行SO"]').element.value).toBe('SO-004')
      expect(wrapper.get<HTMLInputElement>('input[aria-label="第1行单箱毛重"]').element.value).toBe('3')
      expect(draftLoadingSheetMock).not.toHaveBeenCalled()
      expect(exportLoadingSheetMock).not.toHaveBeenCalled()
    } finally { wrapper.unmount(); vi.unstubAllGlobals() }
  })

  it('prevents a late schedule response from replacing selected mail details or changing the header', async () => {
    const { wrapper, draft, submit } = mountCountries(['德国'])
    try {
      let finish!: (value: LoadingDraft) => void
      draftLoadingSheetMock.mockReturnValueOnce(new Promise<LoadingDraft>(resolve => { finish = resolve }))
      await wrapper.setProps({ initialDraft: structuredClone(draft), pickedSchedule: false })
      await flushPromises()
      wrapper.getComponent(ShippingContractMailSo).vm.$emit('import-lines', {
        sourceFactoryId: 'huaxing', targetIndex: 0, lines: [mailCargo], replaceCount: 1,
      })
      finish({ ...draft, header: { ...draft.header, soNo: 'STALE' } })
      await flushPromises()
      const sent = await submit()
      expect(sent.header.soNo).toBe('2171173340')
      expect(sent.lines[0]).toMatchObject({ contract: '001/2', so: 'SO-004', description: '积木', grossWeight: 9 })
    } finally { wrapper.unmount(); vi.unstubAllGlobals() }
  })

  it('sets only the SO of all matching cabinet contracts, including merged and non-adjacent rows', async () => {
    const { wrapper, draft, selectRows, submit } = mountCountries(['德国', '德国', '美国', '法国'])
    try {
      const lines = ['C-001/1', 'C-001/1', 'C-001/2', ' ｃ-001/1 '].map((contract, index) => ({
        ...draft.lines[index]!, contract, so: 'ORIGINAL-' + index, cabinetRemark: '备注' + index,
      }))
      await wrapper.setProps({ initialDraft: { ...draft, lines } })
      await flushPromises()
      await (await selectRows('合同号', [1, 2])).confirm()
      const before = await submit()
      const picker = wrapper.get('td[data-pin="summary"]').getComponent(ShippingContractMailSo)
      expect(picker.props('factoryId')).toBe('huaxing')
      expect(wrapper.findAllComponents(ShippingContractMailSo)).toHaveLength(1)
      for (const cell of wrapper.findAll('td[data-pin="contract"]')) {
        expect(cell.text()).not.toMatch(/选邮件|导入明细|ORIGINAL-/)
      }
      expect(wrapper.get<HTMLInputElement>('input[aria-label="第1行SO"]').element.value).toBe('ORIGINAL-0')
      const otherRow = wrapper.findAll('tr[data-shipping-detail]')[1]!
      expect(otherRow.text()).toContain('SO ORIGINAL-1')
      picker.vm.$emit('apply-many', [{ contract: 'C-001/1', so: '0007/ABC' }])
      await flushPromises()
      expect(otherRow.text()).not.toContain('SO 0007/ABC')
      expect(wrapper.findAll<HTMLInputElement>('input[aria-label$="行SO"]').map(field => field.element.value))
        .toEqual(['0007/ABC', '0007/ABC', 'ORIGINAL-2', '0007/ABC'])
      const after = await submit()
      expect(after.header).toEqual(before.header)
      expect(after.lines).toEqual(before.lines.map((line, index) => index === 2 ? line : { ...line, so: '0007/ABC' }))
      expect(lines[0]!.so).toBe('ORIGINAL-0')
    } finally { wrapper.unmount(); vi.unstubAllGlobals() }
  })

  it('applies only selected SO numbers to multiple cabinet contracts, or none when any target is invalid', async () => {
    const { wrapper, draft, submit } = mountCountries(['德国', '德国', '法国', '美国', '英国'])
    try {
      draft.lines.forEach((line, index) => {
        line.contract = ['C-1', 'C-1', 'C-2', 'OTHER', 'ｃ－１'][index]!
        line.so = 'BEFORE-' + index
        if (index < 2) line.sharedCells = { contract: 'merged' }
      })
      await wrapper.setProps({ initialDraft: structuredClone(draft) })
      await flushPromises()
      const picker = wrapper.getComponent(ShippingContractMailSo)
      const before = await submit()
      const first = { contract: 'C-1', so: 'SO-1' }
      const second = { contract: 'C-2', so: 'SO-2' }
      picker.vm.$emit('apply-many', [first, { contract: 'MISSING', so: 'SO-X' }])
      picker.vm.$emit('apply-many', [first, second, { contract: 'c－1', so: 'CONFLICT' }])
      await flushPromises()
      expect(wrapper.findAll<HTMLInputElement>('input[aria-label$="行SO"]').map(field => field.element.value))
        .toEqual(before.lines.map(line => line.so))
      picker.vm.$emit('apply-many', [second, first])
      await flushPromises()
      const after = await submit()
      expect(after.header).toEqual(before.header)
      expect(after.lines).toEqual(before.lines.map((line, index) => ({
        ...line, so: ['SO-1', 'SO-1', 'SO-2', 'BEFORE-3', 'SO-1'][index],
      })))
      expect(wrapper.get('input[aria-label="第1行合同号"]').element.closest('td')?.rowSpan).toBe(2)
    } finally { wrapper.unmount(); vi.unstubAllGlobals() }
  })

  it('carries an explicit SO through adding and matching lines, and releases it on contract, manual or draft changes', async () => {
    const { wrapper, draft, submit } = mountCountries(['德国'])
    try {
      await flushPromises()
      const add = wrapper.findAll('button').find(button => button.text() === '添加明细')!
      const so = (row: number) => wrapper.get<HTMLInputElement>(`input[aria-label="第${row}行SO"]`)
      wrapper.getComponent(ShippingContractMailSo).vm.$emit('apply-many', [{ contract: draft.lines[0]!.contract, so: '001/ABC' }])
      await add.trigger('click')
      expect(so(2).element.value).toBe('001/ABC')
      const contract = wrapper.get('input[aria-label="第2行合同号"]')
      await contract.setValue('OTHER')
      expect(so(2).element.value).toBe('')
      await contract.setValue('PE264516')
      listScheduleRowsMock.mockResolvedValueOnce({ rows: [
        { contract_no: 'PE264516', product_code: 'CODE-2', declare_code: 'DECL-2', so_number: 'SCHEDULE' },
      ] })
      await wrapper.get('input[aria-label="第2行备案货号"]').setValue('CODE-2')
      await flushPromises()
      expect((await submit()).lines[1]).toMatchObject({ so: '001/ABC', declareCode: 'DECL-2' })
      await so(2).setValue('MANUAL')
      await contract.setValue('OTHER')
      await flushPromises()
      expect(so(2).element.value).toBe('MANUAL')
      expect(so(1).element.value).toBe('001/ABC')
      await wrapper.setProps({ initialDraft: structuredClone(draft) })
      await add.trigger('click')
      expect([so(1).element.value, so(2).element.value]).toEqual(['', ''])
    } finally { wrapper.unmount(); vi.unstubAllGlobals() }
  })

  it('SO 自选连续行合并，保留选定的来源号码，普通版和客上车版保存相同的分组', async () => {
    const { wrapper, draft, selectRows, submit } = mountCountries(['德国', '德国', '美国', '美国'])
    try {
      const table = wrapper.get<HTMLTableElement>('table')
      const so = (n: number) => table.get<HTMLInputElement>(`input[aria-label="第${n}行SO"]`)
      draft.lines[0]!.source = {
        contract: 'A', country: '德国', tradingHouse: 'DK', brand: '', so: '0001/ABC', shippingNote: '',
        remark: '', grossWeight: null, netWeight: null, cbm: null,
      }
      draft.lines[1]!.so = '0002'
      await wrapper.setProps({ initialDraft: structuredClone(draft) })
      await flushPromises()
      expect(table.get('th[aria-label="SO"]').get('button').text()).toBe('合并')
      const group = await selectRows('SO', [1, 2])
      expect(group.button('合并所选').attributes('disabled')).toBeDefined()
      await group.menu.get('select').setValue('0001/ABC')
      await group.confirm()
      expect(so(1).element.value).toBe('0001/ABC')
      await (await selectRows('SO', [3, 4])).confirm()
      await so(3).setValue('0003')
      await (await selectRows('备注', 'all')).confirm()
      await table.get('button[aria-label="第 1 行下方的空白行"]').trigger('click')
      await table.get('input[aria-label="第1行洋行/客名"]').setValue('仙霸')
      expect(so(1).element.closest('td')!.rowSpan).toBe(3)
      expect(so(3).element.closest('td')!.rowSpan).toBe(2)
      expectAlignedRows(table.element)
      const normal = await submit()
      expect(normal.lines.map(row => row.so)).toEqual(['0001/ABC', '0001/ABC', '0003', '0003'])
      const ids = normal.lines.map(row => row.sharedCells?.so)
      expect(ids).toEqual([expect.any(String), ids[0], expect.any(String), ids[2]])
      expect(ids[0]).not.toBe(ids[2])
      await wrapper.findAll('button').find(b => b.text() === '客上车出货')!.trigger('click')
      const pickup = await submit()
      expect(pickup.header.customerPickup).toBe(true)
      expect(pickup.lines).toEqual(normal.lines)
      await wrapper.setProps({ initialDraft: JSON.parse(JSON.stringify(pickup)) })
      await flushPromises()
      expect(so(1).element.closest('td')!.rowSpan).toBe(3)
      await so(1).setValue('')
      await (await selectRows('SO')).confirm('拆分第1–2行')
      expect([so(1).element.value, so(2).element.value]).toEqual(['', ''])
      expect(so(3).element.closest('td')!.rowSpan).toBe(2)
      await table.findAll('button[aria-label="删除明细"]')[2]!.trigger('click')
      expect((await submit()).lines[2]!.sharedCells?.so).toBeUndefined()
      expectAlignedRows(table.element)
    } finally { wrapper.unmount(); vi.unstubAllGlobals() }
  })

  it('多合同共用 SO 时，同步邮件仅拆开号码发生冲突的组', async () => {
    const { wrapper, draft, submit } = mountCountries(['德国', '德国', '美国', '美国'])
    try {
      draft.lines.forEach((row, i) => {
        row.contract = i === 1 ? 'B' : 'A'
        row.so = 'OLD'
        row.sharedCells = { so: i < 2 ? 'mixed' : 'same', remark: 'all' }
      })
      await wrapper.setProps({ initialDraft: structuredClone(draft) })
      await flushPromises()
      wrapper.getComponent(ShippingContractMailSo).vm.$emit('apply-many', [{ contract: 'A', so: 'NEW' }])
      await flushPromises()
      const table = wrapper.get<HTMLTableElement>('table')
      expect(table.findAll<HTMLInputElement>('input[aria-label$="行SO"]').map(input => input.element.value))
        .toEqual(['NEW', 'OLD', 'NEW'])
      expectAlignedRows(table.element)
      const sent = await submit()
      expect(sent.lines.map(line => line.sharedCells?.so)).toEqual([undefined, undefined, 'same', 'same'])
      expect(sent.lines.every(line => line.sharedCells?.remark === 'all')).toBe(true)
      expect(sent.lines.map(line => line.so)).toEqual(['NEW', 'OLD', 'NEW', 'NEW'])
    } finally { wrapper.unmount(); vi.unstubAllGlobals() }
  })

  it('keeps cabinet remark choices separate from row SO numbers', async () => {
    const { wrapper, selectRows, submit } = mountCountries(['德国', '德国'])
    try {
      await flushPromises()
      for (const n of [1, 2]) {
        await wrapper.get(`input[aria-label="第${n}行SO"]`).setValue('SO-' + n)
        await wrapper.get(`input[aria-label="第${n}行备注"]`).setValue('备注' + n)
      }
      const group = await selectRows('备注', 'all')
      expect(group.button('合并所选').attributes('disabled')).toBeDefined()
      await group.menu.get('select').setValue('备注2')
      await group.confirm()
      const sent = await submit()
      expect(sent.lines.map(line => [line.so, line.cabinetRemark])).toEqual([['SO-1', '备注2'], ['SO-2', '备注2']])
    } finally { wrapper.unmount() }
  })

  it('applies the selected SO to search results only when the replacement or appended contract matches', async () => {
    const { wrapper, draft, submit } = mountCountries(['德国'])
    try {
      const blank = { ...draft.lines[0]!, filingCode: '', declareCode: '', quantity: null }
      await wrapper.setProps({ initialDraft: { ...draft, lines: [blank] } })
      await flushPromises()
      wrapper.getComponent(ShippingContractMailSo).vm.$emit('apply-many', [{ contract: blank.contract, so: 'MAIL-SO' }])
      const search = wrapper.get('input[placeholder="合同号 + 备案货号"]')
      const fill = async (contract: string, code: string) => {
        searchProductsMock.mockResolvedValueOnce([{ contract_no: contract, product_code: code, so_number: 'SO-' + code }])
        await search.setValue(contract + ' ' + code)
        await search.trigger('keyup', { key: 'Enter' })
        await flushPromises()
      }
      await fill('OTHER', 'ITEM1')
      expect(wrapper.findAll<HTMLInputElement>('input[aria-label$="行SO"]').map(input => input.element.value))
        .toEqual(['MAIL-SO', 'SO-ITEM1'])
      await fill('PE264516', 'ITEM2')
      await wrapper.findAll('button').find(button => button.text() === '添加明细')!.trigger('click')
      expect(wrapper.get<HTMLInputElement>('input[aria-label="第3行SO"]').element.value).toBe('MAIL-SO')
      await fill('PE264516', 'ITEM3')
      expect((await submit()).lines.map(line => [line.contract, line.so])).toEqual([
        ['PE264516', 'MAIL-SO'], ['OTHER', 'SO-ITEM1'], ['PE264516', 'MAIL-SO'],
      ])
    } finally { wrapper.unmount(); vi.unstubAllGlobals() }
  })

  it('keeps the optional remark merge independent across spacers, cancellation and re-opening', async () => {
    const { wrapper, selectRows, submit } = mountCountries(['德国', '德国', '英国'])
    try {
      await flushPromises()
      const table = wrapper.get<HTMLTableElement>('table')
      const toggle = () => table.get('th[aria-label="备注"] button[aria-expanded]:last-child').trigger('click')
      await toggle()
      await (await selectRows('备注', [2, 3])).confirm()
      await (await selectRows('备注2', [1, 2])).confirm()
      const extra = () => table.get<HTMLInputElement>('input[aria-label="第1行备注2"]')
      await extra().setValue('装后拍照')
      await table.get('button[aria-label="第 1 行下方的空白行"]').trigger('click')
      await table.get('input[aria-label="第1行洋行/客名"]').setValue('仙霸')
      expect(extra().element.closest('td')!.rowSpan).toBe(3)
      expectAlignedRows(table.element)
      const saved = await submit()
      expect(saved.lines[1]?.extraRemark).toBe('装后拍照')
      expect(saved.lines[1]?.sharedCells?.extraRemark).toBeTruthy()
      await toggle()
      expectAlignedRows(table.element)
      const cancelled = await submit()
      expect(cancelled.lines[1]?.sharedCells).toEqual({ remark: saved.lines[1]!.sharedCells!.remark })
      await wrapper.setProps({ initialDraft: saved })
      await flushPromises()
      expect(extra().element.value).toBe('装后拍照')
      expect(extra().element.closest('td')!.rowSpan).toBe(3)
      await (await selectRows('备注2')).confirm('拆分第1–2行')
      expect(table.get<HTMLInputElement>('input[aria-label="第2行备注2"]').element.value).toBe('装后拍照')
      expectAlignedRows(table.element)
    } finally { wrapper.unmount(); vi.unstubAllGlobals() }
  })

  it('shares independent groups by column, keeps Excel values on every line and restores groups from history', async () => {
    const { wrapper, field, open, selectRows, submit } = mountCountries(['德国', '德国', '美国', '美国', '美国'])
    try {
      await flushPromises()
      const table = wrapper.get<HTMLTableElement>('table')
      const span = (row: number) => field(row).element.closest('td')!.rowSpan
      const note = (row: number) => table.get<HTMLInputElement>(`input[aria-label="第${row}行备注"]`)
      await (await selectRows('目的国', [1, 2])).confirm()
      await (await selectRows('目的国', [3, 4, 5])).confirm()
      await (await selectRows('合同号', 'all')).confirm()
      await (await selectRows('备注', 'all')).confirm()
      expect([span(1), span(3)]).toEqual([2, 3])
      expect(table.findAll('input[aria-label$="行目的国"]')).toHaveLength(2)
      expect(table.findAll('input[aria-label$="行合同号"]')).toHaveLength(1)
      expect(table.findAll('input[aria-label$="行备注"]')).toHaveLength(1)
      await open(1, '美国')
      await field(3).setValue('冰岛')
      await note(1).setValue('整柜确认')
      await table.get('input[aria-label="第1行合同号"]').setValue('TEST-01')
      await table.get('button[aria-label="第 1 行下方的空白行"]').trigger('click')
      expect([span(1), span(3), note(1).element.closest('td')!.rowSpan]).toEqual([3, 3, 6])
      expectAlignedRows(table.element)
      await table.get('input[aria-label="第1行洋行/客名"]').setValue('仙霸')
      expect(table.findAll('thead th')).toHaveLength(26)
      expectAlignedRows(table.element)
      const record = { id: 'sheet-D116', number: 'D116', filename: 'D116.xlsx', sheetDate: '2026-12-08', createdAt: '2026-12-08T12:00:00' }
      listLoadingSheetsMock.mockResolvedValue([record])
      const sent = await submit()
      expect(sent.lines.map(line => line.country)).toEqual(['美国', '美国', '冰岛', '冰岛', '冰岛'])
      expect(sent.lines.every(line => line.contract === 'TEST-01' && line.cabinetRemark === '整柜确认')).toBe(true)
      expect(sent.header.remark).toBe('整柜确认')
      expect(sent.header.photoNote).toBe(SAMPLE_DRAFT.header.photoNote)
      getLoadingSheetMock.mockResolvedValueOnce({ ...JSON.parse(JSON.stringify(sent)), ...record })
      const history = wrapper.findAll('tr').find(row => row.text().includes(record.filename))!
      await history.findAll('button').find(button => button.text() === '导入')!.trigger('click')
      await flushPromises()
      expect(wrapper.get<HTMLInputElement>('input[aria-label="D 柜编号"]').element.value).toBe('116')
      expect([span(1), span(3)]).toEqual([3, 3])
      expect(note(1).element.value).toBe('整柜确认')
      await (await selectRows('目的国')).confirm('拆分第1–2行')
      expect(field(2).element.value).toBe('美国')
      await field(1).setValue('法国')
      expect(field(2).element.value).toBe('美国')
      expect(span(3)).toBe(3)
      await table.get('button[aria-label="删除明细"]').trigger('click')
      expect([span(1), span(2), note(1).element.closest('td')!.rowSpan]).toEqual([1, 3, 4])
      expectAlignedRows(table.element)
    } finally { wrapper.unmount(); vi.unstubAllGlobals() }
  })

  it('matches each filing code under the shared contract without overwriting shared destinations or notes', async () => {
    const { wrapper, selectRows, draft, submit } = mountCountries(['德国', '德国'])
    try {
      const lines = draft.lines.map((line, index) => ({ ...line, filingCode: 'CODE-' + index }))
      await wrapper.setProps({ initialDraft: { ...draft, lines } })
      await flushPromises()
      await (await selectRows('合同号', 'all')).confirm()
      await (await selectRows('目的国', 'all')).confirm()
      await (await selectRows('备注', 'all')).confirm()
      await wrapper.get('input[aria-label="第1行备注"]').setValue('保留备注')
      listScheduleRowsMock.mockImplementation(async (_factory, query) => ({
        rows: [{ ...query, destination_country: '日本', declare_code: 'DECL-' + query.product_code }],
      }))
      await wrapper.get('input[aria-label="第1行合同号"]').setValue('NEW')
      await flushPromises()
      expect(listScheduleRowsMock.mock.calls).toEqual(lines.map(line => [
        'huaxing', { contract_no: 'NEW', product_code: line.filingCode },
      ]))
      const sent = await submit()
      expect(sent.lines.map(line => line.declareCode)).toEqual(['DECL-CODE-0', 'DECL-CODE-1'])
      expect(sent.lines.every(line => line.country === '德国' && line.contract === 'NEW' && line.cabinetRemark === '保留备注')).toBe(true)
      expect(wrapper.findAll('input[aria-label$="行目的国"]')).toHaveLength(1)
    } finally { wrapper.unmount(); vi.unstubAllGlobals() }
  })

  it('keeps a shared contract intact when a product search finds another order', async () => {
    const { wrapper, selectRows, submit } = mountCountries(['德国'])
    try {
      await flushPromises()
      await wrapper.findAll('button').find(button => button.text() === '添加明细')!.trigger('click')
      await (await selectRows('合同号', 'all')).confirm()
      const search = wrapper.get('input[placeholder="合同号 + 备案货号"]')
      for (const [contract, code] of [['OTHER', 'ITEM1'], ['PE264516', 'ITEM2']] as const) {
        searchProductsMock.mockResolvedValueOnce([{ contract_no: contract, product_code: code }])
        await search.setValue(contract + ' ' + code)
        await search.trigger('keyup', { key: 'Enter' })
        await flushPromises()
      }
      const sent = await submit()
      expect(sent.lines.slice(1).map(line => [line.contract, line.filingCode])).toEqual([
        ['PE264516', 'ITEM2'], ['OTHER', 'ITEM1'],
      ])
      expect(sent.lines[0]!.sharedCells?.contract).toBe(sent.lines[1]!.sharedCells?.contract)
      expect(sent.lines[2]!.sharedCells).toBeUndefined()
    } finally { wrapper.unmount(); vi.unstubAllGlobals() }
  })

  it('uses a single source fallback for a cleared destination during export and split', async () => {
    const { wrapper, draft, selectRows, field, submit } = mountCountries(['德国', '德国'])
    try {
      const lines = draft.lines.map((line, index) => ({
        ...line, source: {
          contract: line.contract, tradingHouse: 'DK', country: index ? '日本' : '法国',
          brand: '', so: '', shippingNote: '', remark: '', grossWeight: null, netWeight: null, cbm: null,
        },
      }))
      await wrapper.setProps({ initialDraft: { ...draft, lines } })
      await (await selectRows('目的国', 'all')).confirm()
      await field(1).setValue('')
      expect(field(1).attributes('placeholder')).toBe('法国')
      expect((await submit()).lines.map(line => line.country)).toEqual(['法国', '法国'])
      await (await selectRows('目的国')).confirm('拆分第1–2行')
      expect(field(2).element.value).toBe('法国')
    } finally { wrapper.unmount(); vi.unstubAllGlobals() }
  })

  it('keeps the shared destination when the imported row was the source of its fallback', async () => {
    const { wrapper, draft, selectRows, field, submit } = mountCountries(['德国', '德国'])
    try {
      const lines = draft.lines.map((line, index) => ({
        ...line, source: {
          contract: line.contract, tradingHouse: 'DK', country: index ? '日本' : '法国',
          brand: '', so: '', shippingNote: '', remark: '', grossWeight: null, netWeight: null, cbm: null,
        },
      }))
      await wrapper.setProps({ initialDraft: { ...draft, lines } })
      await (await selectRows('目的国', 'all')).confirm()
      await field(1).setValue('')
      wrapper.getComponent(ShippingContractMailSo).vm.$emit('import-lines', {
        sourceFactoryId: 'huaxing', targetIndex: 0, lines: [{ ...mailCargo, country: '法国' }], replaceCount: 1,
      })
      await flushPromises()
      const sent = await submit()
      expect(sent.lines[0]!.filingCode).toBe(mailCargo.filingCode)
      expect(sent.lines.map(line => line.country)).toEqual(['法国', '法国'])
    } finally { wrapper.unmount(); vi.unstubAllGlobals() }
  })

  it('rejects non-contiguous selections and requires a value for conflicting destinations', async () => {
    const { wrapper, selectRows, field, submit } = mountCountries(['德国', '美国', '法国'])
    try {
      await flushPromises()
      const gap = await selectRows('目的国', [1, 3])
      expect(gap.menu.text()).toContain('请选择连续的行')
      expect(gap.button('合并所选').attributes('disabled')).toBeDefined()
      await gap.confirm('取消')
      const conflict = await selectRows('目的国', [1, 2])
      expect(conflict.button('合并所选').attributes('disabled')).toBeDefined()
      await conflict.menu.get('select[aria-label="保留的目的国"]').setValue('美国')
      await conflict.confirm()
      expect(field(1).element.value).toBe('美国')
      const overlap = await selectRows('目的国', [2, 3])
      expect(overlap.menu.text()).toContain('拆开')
      await overlap.menu.get('select').setValue('法国')
      await overlap.confirm()
      expect((await submit()).lines.map(line => line.country)).toEqual(['美国', '法国', '法国'])
      expect(field(1).element.closest('td')!.rowSpan).toBe(1)
      expect(field(2).element.closest('td')!.rowSpan).toBe(2)
    } finally { wrapper.unmount(); vi.unstubAllGlobals() }
  })

  it('switches Casdon pickup on and off without replacing individual remarks and restores the saved mode', async () => {
    const { wrapper, submit } = mountCountries(['德国', '德国'])
    try {
      await flushPromises()
      const pickup = () => wrapper.findAll('button').find(button => button.text() === '客上车出货')
      expect(pickup()!.attributes('aria-pressed')).toBe('false')
      await wrapper.get('input[aria-label="第1行备注"]').setValue('先装')
      await wrapper.get('input[aria-label="第2行备注"]').setValue('后装')
      await pickup()!.trigger('click')
      expect(pickup()!.attributes('aria-pressed')).toBe('true')
      expect(wrapper.text()).toContain('客上车出货如下：')
      const active = await submit()
      expect(active.header.customerPickup).toBe(true)
      expect(active.lines.map(line => line.cabinetRemark)).toEqual(['先装', '后装'])
      await pickup()!.trigger('click')
      expect(wrapper.text()).not.toContain('客上车出货如下：')
      const normal = await submit()
      expect(normal.header.customerPickup).toBe(false)
      expect(normal.lines.map(line => line.cabinetRemark)).toEqual(['先装', '后装'])
      await wrapper.setProps({ initialDraft: JSON.parse(JSON.stringify(active)) })
      expect(pickup()!.attributes('aria-pressed')).toBe('true')
      await wrapper.setProps({ variant: 'hq' })
      expect(pickup()).toBeUndefined()
      expect(wrapper.text()).not.toContain('客上车出货如下：')
    } finally { wrapper.unmount(); vi.unstubAllGlobals() }
  })

  it('splits legacy remarks without loss and summarizes different notes in the original Excel header', async () => {
    const { wrapper, draft, selectRows, submit } = mountCountries(['德国', '德国', '美国', '美国', '美国'])
    try {
      await wrapper.setProps({ initialDraft: { ...draft, header: { ...draft.header, remark: '旧柜单备注' } } })
      await flushPromises()
      await (await selectRows('备注')).confirm('拆分第1–5行')
      const note = (row: number) => wrapper.get<HTMLInputElement>(`input[aria-label="第${row}行备注"]`)
      expect(note(3).element.value).toBe('旧柜单备注')
      await (await selectRows('备注', [1, 2])).confirm()
      await (await selectRows('备注', [3, 4, 5])).confirm()
      await note(1).setValue('贴标签')
      await note(3).setValue('先装柜')
      const sent = await submit()
      expect(sent.header.remark).toBe('第1–2行 贴标签 / 第3–5行 先装柜')
      expect(sent.lines.map(line => line.cabinetRemark)).toEqual(['贴标签', '贴标签', '先装柜', '先装柜', '先装柜'])
      await wrapper.setProps({ initialDraft: JSON.parse(JSON.stringify(sent)) })
      await wrapper.findAll('button').find(button => button.text() === '添加明细')!.trigger('click')
      expect(note(6).element.value).toBe('')
      const { menu, confirm } = await selectRows('备注')
      expect(menu.text()).not.toContain(sent.header.remark)
      await confirm('拆分第3–5行')
      await note(4).setValue('改为后装')
      expect(note(3).element.value).toBe('先装柜')
      expect(note(5).element.value).toBe('先装柜')
    } finally { wrapper.unmount(); vi.unstubAllGlobals() }
  })

  it('learns complete destinations from imports and edits, deduplicates presets and sends only the selected row change', async () => {
    const { wrapper, field, open, saved } = mountCountries([' Germany ', '德 国', 'Peru', ' ＰＥＲＵ ', '—', 'N/A', '', '秘鲁', 'KE'], '肯尼亚')
    try {
      await flushPromises()
      expect(saved()).toEqual({ added: ['肯尼亚', 'Peru'], hidden: [] })
      expect(field(7).attributes('placeholder')).toBe('肯尼亚')
      expect(field(1).element.value).toBe(' Germany ')
      field(7).element.value = '冰'
      await field(7).trigger('input')
      await field(7).trigger('keydown', { key: 'Enter', isComposing: true })
      expect(saved().added).not.toContain('冰')
      field(7).element.value = ' 冰岛 '
      await field(7).trigger('input')
      await field(7).trigger('keydown', { key: 'Enter' })
      await field(7).trigger('change')
      await field(6).setValue('智 利')
      await field(5).setValue('  摩洛哥 ')
      expect(saved().added).toEqual(['摩洛哥', '冰岛', '肯尼亚', 'Peru'])
      const names = await open(2, '冰岛')
      expect(names.slice(0, 2)).toEqual(['添加并收录', '选择删除'])
      expect(names.filter(name => ['德国', 'Germany', '德 国', 'DE'].includes(name))).toEqual(['德国'])
      expect(names.filter(name => /peru/i.test(name.normalize('NFKC')))).toEqual(['Peru'])
      expect(field(2).element.value).toBe('冰岛')
      expect(field(1).element.value).toBe(' Germany ')
      await wrapper.get('input[aria-label="D 柜编号"]').setValue('115')
      await wrapper.findAll('button').find(b => b.text() === '生成柜货单')!.trigger('click')
      await flushPromises()
      const payload: LoadingDraft = exportLoadingSheetMock.mock.calls[0]?.[1]
      expect(payload.header.destinationCountry).toBe('肯尼亚')
      expect(payload.lines.map(line => line.country)).toEqual([' Germany ', '冰岛', 'Peru', ' ＰＥＲＵ ', '摩洛哥', '智 利', '冰岛', '秘鲁', 'KE'])
    } finally {
      wrapper.unmount()
      vi.unstubAllGlobals()
    }
  })

  it('shares added countries, keeps deleted options hidden on reimport and restores them only on explicit add', async () => {
    const { wrapper, field, open, page, draft, saved, auth } = mountCountries(['冰岛', '德国'])
    async function add(row: number, country: string) {
      await open(row, '添加并收录')
      const dialog = page.get('[role="dialog"]')
      await dialog.get('input').setValue(country)
      await dialog.get('form').trigger('submit')
      await flushPromises()
    }
    try {
      await flushPromises()
      await add(2, ' 秘鲁 ')
      expect(field(2).element.value).toBe('秘鲁')
      await add(1, '秘 鲁')
      expect(field(1).element.value).toBe('秘鲁')
      expect(saved().added).toEqual(['秘鲁', '冰岛'])
      await open(1, '选择删除')
      const dialog = page.get('[role="dialog"]')
      for (const country of ['秘鲁', '德国']) {
        await dialog.findAll('label').find(label => label.text() === country)!.get('input').setValue(true)
      }
      await dialog.findAll('button').find(button => button.text() === '确认删除')!.trigger('click')
      await flushPromises()
      expect([field(1).element.value, field(2).element.value]).toEqual(['秘鲁', '秘鲁'])
      const next = structuredClone(draft)
      next.lines[0]!.country = 'Peru'
      await wrapper.setProps({ initialDraft: next })
      const names = await open(2, '冰岛')
      expect(names).not.toContain('秘鲁')
      expect(names).not.toContain('Peru')
      expect(names).not.toContain('德国')
      await add(1, '秘鲁')
      expect((await open(2, '秘鲁')).filter(name => name === '秘鲁')).toHaveLength(1)
      auth.$patch({ currentUser: { id: 'bob' } })
      await flushPromises()
      expect(await open(1, '德国')).not.toContain('秘鲁')
      auth.$patch({ currentUser: { id: 'alice' } })
      await wrapper.setProps({ factoryId: 'huadeng' })
      expect(await open(1, '德国')).not.toContain('冰岛')
    } finally {
      wrapper.unmount()
      vi.unstubAllGlobals()
    }
  })

  it('collects only matched schedule destinations and preserves a selection made while waiting', async () => {
    const { wrapper, field, open, draft, saved } = mountCountries(['冰岛'])
    let resolveSchedule!: (next: LoadingDraft) => void
    draftLoadingSheetMock.mockReturnValueOnce(new Promise<LoadingDraft>(resolve => { resolveSchedule = resolve }))
    try {
      await wrapper.setProps({ initialDraft: structuredClone(draft), pickedSchedule: false })
      await open(1, '法国')
      const first = draft.lines[0]!
      resolveSchedule({ ...draft, lines: [
        { ...first, country: '秘鲁' },
        { ...first, id: 'other', filingCode: 'other', country: '肯尼亚' },
      ] })
      await flushPromises()
      expect(saved().added).toEqual(['秘鲁', '冰岛'])
      expect(field(1).element.value).toBe('法国')
    } finally {
      wrapper.unmount()
      vi.unstubAllGlobals()
    }
  })

  it('skips foreign drafts and retries a failed local save without losing the country', async () => {
    const { wrapper, field, open, draft, saved, setItem, page } = mountCountries(['不应收录'], '秘鲁', 'huadeng')
    try {
      await flushPromises()
      expect(saved()).toBeNull()
      setItem.mockImplementation((_key, value) => { throw new Error(value) })
      await wrapper.setProps({ initialDraft: { ...draft, sourceFactoryId: 'huaxing', lines: [{ ...draft.lines[0]!, country: '埃塞俄比亚' }] } })
      expect(field(1).element.value).toBe('埃塞俄比亚')
      await open(1)
      expect(page.get('[role="menu"]').text()).toContain('暂未保存')
      await page.get('[role="menu"]').trigger('keydown', { key: 'Escape' })
      await flushPromises()
      setItem.mockReset()
      expect(await open(1, '秘鲁')).toContain('埃塞俄比亚')
      expect(saved().added).toEqual(['秘鲁', '埃塞俄比亚'])
    } finally {
      wrapper.unmount()
      vi.unstubAllGlobals()
    }
  })

  it.each(['huaxing', 'huakang-d'])('keeps the %s DK toy category through a late schedule and sends it on export', async factoryId => {
    let resolveSchedule!: (draft: LoadingDraft) => void
    draftLoadingSheetMock.mockReturnValueOnce(new Promise<LoadingDraft>(resolve => { resolveSchedule = resolve }))
    const wrapper = mount(ShippingLoadingSheetPanel, {
      props: { factoryId, initialDraft: SAMPLE_DRAFT }, attachTo: document.body,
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
      await wrapper.get('input[aria-label="D 柜编号"]').setValue('115')
      await wrapper.findAll('button').find(b => b.text() === '生成柜货单')!.trigger('click')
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

  it('keeps the cabinet fields in filling order, including the keyboard order on narrow screens', async () => {
    const initialDraft = structuredClone(SAMPLE_DRAFT)
    initialDraft.header.plannedShipDate = '2026-07-21'
    initialDraft.header.shipper = '邮件发货商'
    const wrapper = mount(ShippingLoadingSheetPanel, {
      props: { factoryId: 'huaxing', initialDraft, pickedSchedule: true },
    })
    try {
      await flushPromises()
      const groups = wrapper.getComponent(ShippingLoadingHeaderLayout).findAll('section')
      const shipper = wrapper.get<HTMLInputElement>('input[aria-label="发货商"]')
      expect(shipper.element.value).toBe('华兴玩具制品（河源）有限公司')
      await shipper.setValue('手填发货商')
      expect(shipper.element.value).toBe('手填发货商')
      expect(initialDraft.header.shipper).toBe('邮件发货商')
      expect(groups.map(group => group.get('h3').text())).toEqual(['订单与客户', '订舱与船期', '装柜与交接'])
      const sequence = [
        ['D 柜编号', '合同号', '洋行/客名', '品牌', '发货商', '成交方式', '出口国家', '出港口', '柜型'],
        ['订仓号', 'SO号码', '运输公司', '船名', '航次', '出货日期', 'SI 时间', '截关时间', '预计开船 ETD', '预计到港 ETA'],
        ['拼柜', '柜号', '柜重', '封条号', '箱号', '车牌', '仓库负责人', '船务'],
      ]
      groups.forEach((group, index) => {
        const labels = group.findAll('label').map(label => label.text().trim())
        expect(labels).toHaveLength(sequence[index]!.length)
        sequence[index]!.forEach((name, position) => expect(labels[position]!.startsWith(name), name).toBe(true))
      })
      const shipDate = groups[1]!.get<HTMLInputElement>('input[type="date"]')
      expect(shipDate.element.value).toBe('2026-07-21')
      await shipDate.setValue('2026-07-22')
      await wrapper.get('input[aria-label="D 柜编号"]').setValue('2222')
      await wrapper.findAll('button').find(button => button.text() === '生成柜货单')!.trigger('click')
      await flushPromises()
      expect(exportLoadingSheetMock.mock.calls[0]![1].header).toMatchObject({
        plannedShipDate: '2026-07-22', cutoff: SAMPLE_DRAFT.header.cutoff,
      })
    } finally { wrapper.unmount() }
  })

  it('controls whether the exported cabinet document includes 拼柜 information', async () => {
    const initialDraft = structuredClone(SAMPLE_DRAFT)
    initialDraft.header.consolidation = '同柜A'
    const wrapper = mount(ShippingLoadingSheetPanel, {
      props: { factoryId: 'huaxing', initialDraft, pickedSchedule: true },
    })
    const button = (text: string) => wrapper.findAll('button').find(item => item.text() === text)!
    const exportHeader = async () => {
      exportLoadingSheetMock.mockClear()
      await button('生成柜货单').trigger('click')
      await flushPromises()
      return exportLoadingSheetMock.mock.calls[0]![1].header
    }
    try {
      await flushPromises()
      await wrapper.get('input[aria-label="D 柜编号"]').setValue('115')
      expect(button('确认拼柜').attributes('aria-pressed')).toBe('true')
      expect(button('取消拼柜').attributes('aria-pressed')).toBe('false')
      expect(await exportHeader()).not.toHaveProperty('includeConsolidation')

      await button('取消拼柜').trigger('click')
      expect(button('取消拼柜').attributes('aria-pressed')).toBe('true')
      expect(wrapper.text()).toContain('已取消拼柜，导出文件不含拼柜信息')
      expect(await exportHeader()).toMatchObject({ consolidation: '同柜A', includeConsolidation: false })

      await button('确认拼柜').trigger('click')
      expect(button('确认拼柜').attributes('aria-pressed')).toBe('true')
      expect(await exportHeader()).toMatchObject({ consolidation: '同柜A', includeConsolidation: true })
    } finally { wrapper.unmount() }
  })

  it('requires a 拼柜 value before confirming consolidation', async () => {
    const wrapper = mount(ShippingLoadingSheetPanel, {
      props: { factoryId: 'huaxing', initialDraft: structuredClone(SAMPLE_DRAFT), pickedSchedule: true },
    })
    const button = (text: string) => wrapper.findAll('button').find(item => item.text() === text)!
    try {
      await flushPromises()
      expect(button('确认拼柜').attributes('disabled')).toBeDefined()
      await button('取消拼柜').trigger('click')
      const group = wrapper.getComponent(ShippingLoadingHeaderLayout).findAll('section')[2]!
      const inputId = group.findAll('label')[0]!.attributes('for')
      await wrapper.get(`input[id="${inputId}"]`).setValue('同柜B')
      expect(button('确认拼柜').attributes('disabled')).toBeUndefined()
      await button('确认拼柜').trigger('click')
      await wrapper.get('input[aria-label="D 柜编号"]').setValue('115')
      await button('生成柜货单').trigger('click')
      await flushPromises()
      expect(exportLoadingSheetMock.mock.calls[0]![1].header).toMatchObject({
        consolidation: '同柜B', includeConsolidation: true,
      })
    } finally { wrapper.unmount() }
  })

  it('moves the shared cabinet remark between brand and toy category without tying it to a cargo row', async () => {
    const initialDraft = structuredClone(SAMPLE_DRAFT)
    initialDraft.header.remark = '旧柜单备注'
    const wrapper = mount(ShippingLoadingSheetPanel, {
      props: { factoryId: 'huaxing', initialDraft, pickedSchedule: true },
    })
    try {
      await flushPromises()
      const table = wrapper.get<HTMLTableElement>('table')
      const headers = table.findAll('thead th').map(cell => cell.attributes('aria-label') ?? cell.text())
      const column = headers.indexOf('备注')
      expect(headers.slice(column - 1, column + 2)).toEqual(['品牌', '备注', '玩具类别'])
      expect(headers.at(-3)).toBe('SO')
      await table.get('input[aria-label="第1行SO"]').setValue('0001/ABC')
      const remark = () => table.get('tr[data-shipping-detail]').findAll('td')[column]!.get<HTMLInputElement>('input[aria-label="备注"]')
      expect(remark().element.value).toBe('旧柜单备注')
      await remark().setValue('整柜确认后放行')
      const add = wrapper.findAll('button').find(button => button.text() === '添加明细')!
      await add.trigger('click')
      expect(table.get<HTMLInputElement>('input[aria-label="第1行SO"]').element.value).toBe('0001/ABC')
      await table.get('input[aria-label="第2行SO"]').setValue('0002')
      expect(wrapper.findAll('input[aria-label="备注"]')).toHaveLength(1)
      expect(table.text()).toContain('整柜共用')
      expectAlignedRows(table.element)
      await table.get('button[aria-label="删除明细"]').trigger('click')
      expect(remark().element.value).toBe('整柜确认后放行')
      await table.get('button[aria-label="删除明细"]').trigger('click')
      await add.trigger('click')
      expect(remark().element.value).toBe('整柜确认后放行')
      await wrapper.get('input[aria-label="D 柜编号"]').setValue('116')
      await wrapper.findAll('button').find(button => button.text() === '生成柜货单')!.trigger('click')
      await flushPromises()
      expect(exportLoadingSheetMock.mock.calls[0]![1].header).toMatchObject({
        remark: '整柜确认后放行', photoNote: initialDraft.header.photoNote,
      })
      expect(initialDraft.header.remark).toBe('旧柜单备注')
    } finally { wrapper.unmount() }
  })

  it('pins a shared contract across rows without pinning the next PO', async () => {
    const initialDraft = structuredClone(SAMPLE_DRAFT)
    const first = initialDraft.lines[0]!
    first.sharedCells = { contract: 'group-1' }
    initialDraft.lines.push({ ...first, id: 'another-row' })
    const wrapper = mount(ShippingLoadingSheetPanel, { props: { factoryId: 'huaxing', initialDraft } })
    try {
      await flushPromises()
      const rows = wrapper.findAll('tr[data-shipping-detail]')
      expect(rows[0]!.get('[data-pin="contract"]').attributes('rowspan')).toBe('2')
      expect(rows[1]!.findAll('[data-pin]').map(cell => cell.attributes('data-pin'))).toEqual(['number', 'customer'])
      expect(rows[1]!.get('input[aria-label="第2行客PO"]').element.closest('td')!.hasAttribute('data-pin')).toBe(false)
      expectAlignedRows(wrapper.get<HTMLTableElement>('table').element)
    } finally { wrapper.unmount() }
  })

  it('keeps the separate HQ header in its original order', async () => {
    const wrapper = mount(ShippingLoadingSheetPanel, {
      props: { factoryId: 'huaxing', variant: 'hq', initialDraft: structuredClone(SAMPLE_DRAFT) },
    })
    try {
      await flushPromises()
      expect(wrapper.findComponent(ShippingContractMailSo).exists()).toBe(false)
      const header = wrapper.getComponent(ShippingLoadingHeaderLayout)
      expect(header.find('section').exists()).toBe(false)
      const labels = header.findAll('label').map(label => label.text().trim())
      expect(labels.slice(0, 4)).toEqual(['柜', '发货商', '收货商', '到货截止日期'])
      expect(labels.slice(-6)).toEqual(['备案货号', '车头注明', '洋行', '品牌', 'PO（箱唛）', '表格名称'])
      const table = wrapper.get<HTMLTableElement>('table')
      const headings = table.findAll('thead th').map(cell => cell.text())
      expect(table.findAll('thead th[data-pin]').map(cell => cell.attributes('data-pin'))).toEqual(['customer', 'contract'])
      expect(headings).not.toContain('备注')
      expect(table.find('button[aria-label^="合并"]').exists()).toBe(false)
      expect(headings).toEqual(expect.arrayContaining(['走货申报货号', '产品名称', '毛重', '净重', '体积CBM', 'KG/箱（毛重）', 'KG/箱（净重）']))
      expect(table.get('tr[data-shipping-detail]').findAll('td')[headings.indexOf('部门')]!.get<HTMLInputElement>('input').element.value).toBe('W')
      expectAlignedRows(table.element)
    } finally { wrapper.unmount() }
  })

  it('generates one cabinet record and refreshes history without saving or starting a download', async () => {
    const filename = 'DK 盐D180柜 客上车 出货表.xlsx'
    const initialDraft = structuredClone(SAMPLE_DRAFT)
    initialDraft.header.number = 'D180'
    exportLoadingSheetMock.mockResolvedValue({ filename, number: 'D180' })
    const save = vi.spyOn(shippingDownloads, 'saveShippingDownload')
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
    const wrapper = mount(ShippingLoadingSheetPanel, { props: { factoryId: 'huaxing', initialDraft, pickedSchedule: true } })
    try {
      await flushPromises()
      const button = (text: string) => wrapper.findAll('button').find(b => b.text() === text)!
      await button('生成柜货单').trigger('click')
      await flushPromises()
      expect(wrapper.text()).toContain('已生成 ' + filename)
      expect(wrapper.text()).toContain('下方列表中下载或复制')
      expect(wrapper.find('a[download]').exists()).toBe(false)
      expect(save).not.toHaveBeenCalled()
      expect(click).not.toHaveBeenCalled()
      expect(URL.createObjectURL).not.toHaveBeenCalled()
      expect(listLoadingSheetsMock).toHaveBeenCalledTimes(2)
      expect(exportLoadingSheetMock).toHaveBeenCalledOnce()
      await wrapper.setProps({ factoryId: 'huadeng' })
      expect(wrapper.text()).not.toContain(filename)
    } finally {
      wrapper.unmount()
      click.mockRestore()
      save.mockRestore()
    }
  })

  it('requires a manual D serial, keeps the physical container separate and drops the old header editors', async () => {
    exportLoadingSheetMock.mockResolvedValue({ blob: new Blob(['xlsx']), filename: 'DK 盐D115柜 出货表.xlsx', number: 'D115' })
    const initialDraft = structuredClone(SAMPLE_DRAFT)
    Object.assign(initialDraft.header, { containerNo: 'ABCD1234567', dischargePort: 'HAMBURG', poNo: 'PO01' })
    const wrapper = mount(ShippingLoadingSheetPanel, { props: { factoryId: 'huaxing', initialDraft } })
    try {
      await flushPromises()
      const labels = wrapper.findAll('label').map(label => label.text().trim())
      for (const label of ['备案货号', '车头注明', '卸货港', 'PO（箱唛）']) expect(labels).not.toContain(label)
      expect(labels).toContain('柜号')
      const input = wrapper.get<HTMLInputElement>('input[aria-label="D 柜编号"]')
      expect(input.element.value).toBe('')
      expect(getNextCabinetNumberMock).not.toHaveBeenCalled()
      const submit = wrapper.findAll('button').find(button => button.text() === '生成柜货单')!
      for (const value of ['', '0', '-5', '11.5', 'W2', '1234567890']) {
        await input.setValue(value)
        await submit.trigger('click')
        expect(input.attributes('aria-invalid')).toBe('true')
        expect(exportLoadingSheetMock).not.toHaveBeenCalled()
      }
      await input.setValue('D115柜')
      expect(input.element.value).toBe('115')
      await submit.trigger('click')
      await flushPromises()
      expect(exportLoadingSheetMock).toHaveBeenLastCalledWith('huaxing', expect.objectContaining({
        cabinetNumberOverride: 'D115',
        header: expect.objectContaining({ containerNo: 'ABCD1234567', dischargePort: 'HAMBURG', poNo: 'PO01' }),
      }), 'dk', '')
      expect(wrapper.emitted('notify')).toContainEqual(['柜单 D115 已生成。'])
      expect(wrapper.text()).toContain('DK 盐D115柜 出货表.xlsx')
      expect(wrapper.find('a[download]').exists()).toBe(false)
      expect(exportLoadingSheetMock).toHaveBeenCalledTimes(1)
      exportLoadingSheetMock.mockRejectedValueOnce(new Error('当天已有 D115 柜货单'))
      await submit.trigger('click')
      await flushPromises()
      expect(wrapper.get('[role="alert"]').text()).toContain('当天已有 D115 柜货单')
      expect(wrapper.text()).not.toContain('DK 盐D115柜 出货表.xlsx')
      expect(input.element.value).toBe('115')
      await wrapper.setProps({ initialDraft: { ...structuredClone(SAMPLE_DRAFT), taskId: 'new-mail' } })
      await flushPromises()
      expect(wrapper.find('a[download]').exists()).toBe(false)
      expect(wrapper.find('[role="alert"]').exists()).toBe(false)
      expect(input.element.value).toBe('')
    } finally {
      wrapper.unmount()
    }
  })

  it('does not apply the previous D export response to a newly opened W sheet', async () => {
    const records = ['D115', 'W9'].map(number => ({
      id: 'sheet-' + number, number, filename: number + '.xlsx', sheetDate: '2026-12-08', createdAt: '2026-12-08T12:00:00',
    }))
    listLoadingSheetsMock.mockResolvedValue(records)
    getLoadingSheetMock.mockImplementation(async (_factory, id) => ({
      ...structuredClone(SAMPLE_DRAFT), ...records.find(sheet => sheet.id === id),
    }))
    let finish!: (value: { blob: Blob; filename: string; number: string }) => void
    exportLoadingSheetMock.mockReturnValueOnce(new Promise(resolve => { finish = resolve }))
    const wrapper = mount(ShippingLoadingSheetPanel, { props: { factoryId: 'huaxing' } })
    const open = async (number: string) => {
      const row = wrapper.findAll('tr').find(el => el.text().includes(number + '.xlsx'))!
      await row.findAll('button').find(el => el.text() === '导入')!.trigger('click')
      await flushPromises()
    }
    try {
      await flushPromises()
      await open('D115')
      const field = wrapper.get<HTMLInputElement>('input[aria-label="D 柜编号"]')
      expect(field.element.value).toBe('115')
      await field.setValue('116')
      await wrapper.findAll('button').find(el => el.text() === '生成柜货单')!.trigger('click')
      expect(exportLoadingSheetMock).toHaveBeenCalledWith('huaxing', expect.objectContaining({
        cabinetNumberOverride: 'D116',
      }), 'dk', 'sheet-D115')
      await open('W9')
      finish({ blob: new Blob(), filename: 'D116.xlsx', number: 'D116' })
      await flushPromises()
      expect(wrapper.get<HTMLInputElement>('input[title="当前导入的柜货单编号"]').element.value).toBe('W9')
    } finally {
      wrapper.unmount()
    }
  })

  it('切换厂区或账号时关闭品牌菜单，拒绝读取时不保留旧品牌候选', async () => {
    vi.stubGlobal('localStorage', { getItem: () => null, setItem: vi.fn() })
    const pinia = createPinia()
    const auth = useAuthStore(pinia)
    auth.$patch({ currentUser: { id: 'alice' } })
    let finish!: (names: string[]) => void
    listShippingSheetBrandsMock.mockReturnValueOnce(new Promise<string[]>(resolve => { finish = resolve }))
      .mockResolvedValueOnce(['华康D本厂品牌'])
    const wrapper = mount(ShippingBrandField, {
      props: { factoryId: 'huadeng' }, global: { plugins: [pinia] }, attachTo: document.body,
    })
    const page = new DOMWrapper(document.body)
    const open = async () => {
      await wrapper.get('button[aria-label="选择品牌"]').trigger('keydown', { key: 'Enter' })
      await flushPromises()
    }
    try {
      await open()
      expect(listShippingSheetBrandsMock).toHaveBeenCalledWith('huadeng')
      await wrapper.setProps({ factoryId: 'huakang-d' })
      await flushPromises()
      expect(page.find('[role="menu"]').exists()).toBe(false)
      await open()
      expect(listShippingSheetBrandsMock).toHaveBeenLastCalledWith('huakang-d')
      finish(['华登旧品牌'])
      await flushPromises()
      const menu = page.get('[role="menu"]')
      expect(menu.text()).toContain('华康D本厂品牌')
      expect(menu.text()).not.toContain('华登旧品牌')
      await menu.findAll('[role="menuitem"]').find(option => option.text() === '华康D本厂品牌')!.trigger('click')
      await flushPromises()
      listShippingSheetBrandsMock.mockRejectedValueOnce(new Error('403'))
      await open()
      const denied = page.get('[role="menu"]')
      expect(denied.text()).toContain('暂时无法读取已保存品牌')
      expect(denied.text()).not.toContain('华康D本厂品牌')
      auth.$patch({ currentUser: { id: 'bob' } })
      await flushPromises()
      expect(page.find('[role="menu"]').exists()).toBe(false)
    } finally { wrapper.unmount(); vi.unstubAllGlobals() }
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
      const menu = new DOMWrapper(document.getElementById(trigger.attributes('aria-controls')!)!)
      const options = menu.findAll('[role="menuitem"]')
      expect(options.map(option => option.text())).toEqual(['添加并收录', '选择删除', 'SALLING GROUP A/S', 'Simba Dickie Toys HK Ltd.'])
      expect(brandField.get('input').element.value).toBe('WMU')
      await options.find(option => option.text() === 'Simba Dickie Toys HK Ltd.')!.trigger('click')
      expect(brandField.get('input').element.value).toBe('Simba Dickie Toys HK Ltd.')

      await wrapper.get('input[aria-label="D 柜编号"]').setValue('115')
      await wrapper.findAll('button').find(button => button.text().includes('生成柜货单'))!.trigger('click')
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
      const refreshedMenu = new DOMWrapper(document.getElementById(trigger.attributes('aria-controls')!)!)
      const refreshedOptions = refreshedMenu.findAll('[role="menuitem"]')
      expect(refreshedOptions.map(option => option.text())).toEqual(['添加并收录', '选择删除', '新客户品牌'])
      expect(listShippingSheetBrandsMock).toHaveBeenLastCalledWith('huaxing')
      await refreshedOptions.find(option => option.text() === '新客户品牌')!.trigger('click')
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

  it.each([
    ['etd', '预计开船 ETD', '', ''],
    ['etd', '预计开船 ETD', '2026-10-29', '2026-10-29T00:00'],
    ['etd', '预计开船 ETD', '2026-10-29 16:45:00', '2026-10-29T16:45'],
    ['etd', '预计开船 ETD', '待船公司通知', ''],
    ['eta', '预计到港 ETA', '', ''],
    ['eta', '预计到港 ETA', '2026-11-07', '2026-11-07T00:00'],
    ['eta', '预计到港 ETA', '2026-11-07T00:00', '2026-11-07T00:00'],
    ['eta', '预计到港 ETA', '2026/11/07 16:45:00', '2026-11-07T16:45'],
    ['eta', '预计到港 ETA', '待船公司通知', ''],
  ] as const)('allows manual %s selection for %s while preserving the unedited source "%s"', async (key, title, original, displayed) => {
    const initialDraft = structuredClone(SAMPLE_DRAFT)
    const otherDates = { plannedShipDate: '2026-10-25', customsCutoff: '2026-10-26T16:00', etd: '2026-10-29', eta: '2026-11-07' }
    Object.assign(initialDraft.header, otherDates, { [key]: original })
    const wrapper = mount(ShippingLoadingSheetPanel, { props: { factoryId: 'huaxing', initialDraft } })
    try {
      await flushPromises()
      const label = wrapper.findAll('label').find(el => el.text() === title)!
      const picker = wrapper.get<HTMLInputElement>(`input[id="${label.attributes('for')}"]`)
      expect(picker.attributes('type')).toBe('datetime-local')
      expect(picker.element.value).toBe(displayed)
      const hint = () => picker.element.parentElement!.textContent!
      expect(hint().includes('时间待补')).toBe(original.length === 10)
      if (original && !displayed) expect(hint()).toContain(original)
      await wrapper.get('input[aria-label="D 柜编号"]').setValue('115')
      const checkExport = async (expected: string) => {
        await wrapper.findAll('button').find(button => button.text() === '生成柜货单')!.trigger('click')
        await flushPromises()
        expect(exportLoadingSheetMock.mock.calls.at(-1)![1].header).toMatchObject({ ...otherDates, [key]: expected })
      }
      await checkExport(original)
      if (original && !displayed) {
        await wrapper.get(`button[aria-label="清除原${title.split(' ')[0]}时间"]`).trigger('click')
        expect(hint()).not.toContain(original)
      }
      const selected = key === 'etd' ? '2026-10-30T18:35' : '2026-11-08T09:20'
      await picker.setValue(selected)
      expect(hint()).not.toContain('时间待补')
      await checkExport(selected)
      await picker.setValue('')
      await checkExport('')
    } finally {
      wrapper.unmount()
    }
  })

  it('keeps cabinet choices editable, independent and separate from the D serial', async () => {
    const wrapper = mount(ShippingLoadingSheetPanel, { props: { factoryId: 'huaxing', initialDraft: structuredClone(SAMPLE_DRAFT) } })
    try {
      await flushPromises()
      for (const [label, value] of [['柜号', 'X001'], ['拼柜', '同柜A'], ['仓库负责人', '仓管乙']] as const) {
        expect(wrapper.find(`button[aria-label="选择${label}"]`).exists()).toBe(true)
        const target = wrapper.findAll('label').find(el => el.text() === label)!.attributes('for')
        await wrapper.get(`input[id="${target}"]`).setValue(value)
      }
      await wrapper.get('input[aria-label="D 柜编号"]').setValue('115')
      await wrapper.findAll('button').find(button => button.text() === '生成柜货单')!.trigger('click')
      await flushPromises()
      expect(exportLoadingSheetMock.mock.calls[0]![1]).toMatchObject({
        cabinetNumberOverride: 'D115', header: { containerNo: 'X001', consolidation: '同柜A', warehouseManager: '仓管乙' },
      })
    } finally { wrapper.unmount() }
  })

  it('shows inner pieces only for Simba lines and excludes them from calculations and other rows', async () => {
    const initialDraft = structuredClone(SAMPLE_DRAFT)
    initialDraft.header.tradingCompany = 'SIMBA'
    initialDraft.lines[0]!.brand = 'SIMBA'
    initialDraft.lines[0]!.innerPack = 4
    initialDraft.lines.push({ ...initialDraft.lines[0]!, id: 'other', tradingCompany: 'Dickie', innerPack: 5 })
    const wrapper = mount(ShippingLoadingSheetPanel, { props: { factoryId: 'huaxing', initialDraft, pickedSchedule: true } })
    try {
      await flushPromises()
      const headers = () => wrapper.findAll('thead th').map(el => el.text())
      expect(headers()).not.toContain('内装箱')
      const first = wrapper.get('input[aria-label="第1行洋行/客名"]')
      const totals = () => wrapper.get('tbody tr:last-child').text()
      const original = totals()
      await first.setValue('仙霸')
      expect(headers().slice(7, 11)).toEqual(['数量', '内装箱', '装箱数', '箱数'])
      expectAlignedRows(wrapper.get<HTMLTableElement>('table').element)
      expect(wrapper.find('input[aria-label="第2行内装箱"]').exists()).toBe(false)
      const pack = wrapper.get('input[aria-label="第1行内装箱"]')
      expect((pack.element as HTMLInputElement).value).toBe('4')
      await wrapper.get('input[aria-label="D 柜编号"]').setValue('117')
      const submit = wrapper.findAll('button').find(button => button.text() === '生成柜货单')!
      await pack.setValue('1.5')
      await submit.trigger('click')
      expect(exportLoadingSheetMock).not.toHaveBeenCalled()
      await pack.setValue('3')
      expect(totals()).toBe(original)
      await submit.trigger('click')
      await flushPromises()
      const [saved, other] = exportLoadingSheetMock.mock.calls[0]![1].lines
      expect(saved).toMatchObject({ quantity: 600, innerPack: 3, coefficient: 12, cartons: 50 })
      expect(other.innerPack).toBeUndefined()
      for (const name of ['SIMBA HUNGARIA', 'SIMBA', 'Simba Dickie Toys HK Ltd.', '仙霸玩具有限公司', 'SIMBAX']) {
        await first.setValue(name)
        expect(headers()).not.toContain('内装箱')
      }
      await submit.trigger('click')
      expect(exportLoadingSheetMock.mock.calls[1]![1].lines[0].innerPack).toBeUndefined()
    } finally { wrapper.unmount() }
  })

  it('keeps loading notes before totals and preserves imported terminal and payment terms without editors', async () => {
    const initialDraft = structuredClone(SAMPLE_DRAFT)
    initialDraft.header.terminal = '盐田国际集装箱码头'
    initialDraft.header.paymentTerms = 'NET 30'
    const wrapper = mount(ShippingLoadingSheetPanel, { props: { factoryId: 'huaxing', initialDraft } })
    try {
      await flushPromises()
      expect(wrapper.text()).not.toContain('付款条件')
      expect(wrapper.text()).not.toContain('交柜码头')
      const labels = wrapper.findAll('label').filter(label => label.text().trim() === '装货要求')
      expect(labels).toHaveLength(1)
      const input = labels[0]!.get<HTMLInputElement>('input')
      expect(input.element.value).toBe(initialDraft.header.photoNote)
      await input.setValue('装柜前后各拍一张照片')
      const addButtons = wrapper.findAll('button').filter(button => button.text() === '添加明细')
      expect(addButtons).toHaveLength(1)
      const add = addButtons[0]!
      expect(add.element.closest('td')?.textContent?.trim()).toMatch(/^合计\s*添加明细\s*选邮件\s*同单补填$/)
      await add.trigger('click')
      expect(wrapper.findAll('tr[data-shipping-detail]')).toHaveLength(2)
      expect(wrapper.find('button[aria-label="明细末尾的空白行"]').exists()).toBe(false)
      await wrapper.get('button[aria-label="第 2 行下方的空白行"]').trigger('click')
      const row = input.element.closest('tr')!
      expect(row.previousElementSibling?.getAttribute('aria-label')).toBe('空白分隔行')
      expect(row.nextElementSibling).toBe(add.element.closest('tr'))
      expect(row.querySelector('td')?.colSpan).toBe(wrapper.findAll('thead th').length)
      await wrapper.get('input[aria-label="D 柜编号"]').setValue('115')
      await wrapper.findAll('button').find(button => button.text() === '生成柜货单')!.trigger('click')
      await flushPromises()
      expect(exportLoadingSheetMock.mock.calls[0]![1].header).toMatchObject({
        photoNote: '装柜前后各拍一张照片', paymentTerms: 'NET 30',
        terminal: '盐田国际集装箱码头', originPort: '盐田',
      })
    } finally {
      wrapper.unmount()
    }
  })

  it('inserts, focuses and deletes loading requirements without changing cargo or its spacers', async () => {
    const initialDraft = structuredClone(SAMPLE_DRAFT)
    initialDraft.header.photoNote = '开柜拍照\r\n封柜拍照'
    initialDraft.lines[0]!.blankAfter = true
    const wrapper = mount(ShippingLoadingSheetPanel, { attachTo: document.body, props: { factoryId: 'huaxing', initialDraft } })
    try {
      await flushPromises()
      const input = (n: number) => wrapper.get<HTMLInputElement>(`input[aria-label="第${n}行装货要求"]`)
      const notes = () => wrapper.findAll<HTMLInputElement>('input[aria-label$="装货要求"]').map(el => el.element.value)
      const remove = (n: number) => wrapper.get(`button[aria-label="删除第${n}行装货要求"]`).trigger('click')
      await wrapper.get('button[aria-label="在第1行装货要求下方插入空行"]').trigger('click')
      expect(notes()).toEqual(['开柜拍照', '', '封柜拍照'])
      expect(document.activeElement).toBe(input(2).element)
      await input(2).setValue('核对箱唛')
      await input(2).trigger('keydown', { key: 'Enter', isComposing: true })
      expect(notes()).toHaveLength(3)
      await input(2).trigger('keydown', { key: 'Enter' })
      expect(notes()).toEqual(['开柜拍照', '核对箱唛', '', '封柜拍照'])
      await remove(1)
      expect(document.activeElement).toBe(input(1).element)
      await wrapper.get('input[aria-label="D 柜编号"]').setValue('115')
      const save = () => wrapper.findAll('button').find(button => button.text() === '生成柜货单')!.trigger('click')
      await save()
      await flushPromises()
      const sent = exportLoadingSheetMock.mock.calls[0]![1]
      expect(sent.header.photoNote).toBe('核对箱唛\n\n封柜拍照')
      expect(sent.lines).toHaveLength(1)
      expect(sent.lines[0]).toMatchObject({ quantity: 600, blankAfter: true })
      await remove(3)
      await remove(2)
      await remove(1)
      expect(notes()).toEqual([])
      await save()
      await flushPromises()
      expect(exportLoadingSheetMock.mock.calls[1]![1].header.photoNote).toBe('')
      await wrapper.findAll('button').find(button => button.text() === '添加装货要求')!.trigger('click')
      expect(notes()).toEqual([''])
      expect(document.activeElement).toBe(input(1).element)
      await wrapper.setProps({ initialDraft: structuredClone(SAMPLE_DRAFT) })
      await flushPromises()
      expect(notes()).toEqual(['注，要照相'])
    } finally {
      wrapper.unmount()
    }
  })

  it('shows Casdon cargo and weight labels, aligns pallet totals and preserves the hidden department on export', async () => {
    const initialDraft = structuredClone(SAMPLE_DRAFT)
    initialDraft.lines[0]!.department = 'P'
    const wrapper = mount(ShippingLoadingSheetPanel, {
      props: {
        factoryId: 'huaxing',
        initialDraft,
        pickedSchedule: true,
      },
    })

    await flushPromises()

    const table = wrapper.get<HTMLTableElement>('table')
    const headers = table.findAll('thead th').map(th => th.text().replace(/合并$/, '').trim())
    expect(headers.slice(0, 7)).toEqual(['序号', '洋行/客名', '合同号', '客 PO（箱唛）', '备案货号', '出货申报货号', '货物名称'])
    expect(headers.slice(10, 17)).toEqual(['总毛重', '总净重', '总体积', '目的国', '外箱尺寸（cm）', '单箱毛重', '单箱净重'])
    expect(headers).not.toContain('洋行')
    expect(headers).not.toContain('客名')
    expect(wrapper.findAll('label').map(label => label.text().trim())).not.toContain('客名')
    expect(wrapper.text()).not.toContain('最终客户')
    expect(wrapper.get('button[aria-label="选择洋行/客名"]').isVisible()).toBe(true)
    const company = wrapper.get<HTMLInputElement>('input[aria-label="洋行/客名"]')
    const rowCompany = wrapper.get<HTMLInputElement>('input[aria-label="第1行洋行/客名"]')
    await company.setValue('彩星')
    expect(rowCompany.element.value).toBe('彩星')
    await rowCompany.setValue('单行洋行')
    await company.setValue('更新洋行')
    expect(rowCompany.element.value).toBe('单行洋行')
    expect(headers).not.toContain('部门')
    expect(headers.slice(-5)).toEqual(['玩具类别', '卡板数量', 'SO', '插入空行', ''])
    await wrapper.get('input[aria-label="第1行SO"]').setValue('0001/ABC')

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
    const trailingSpacer = wrapper.get('button[aria-label="第 2 行下方的空白行"]')
    await trailingSpacer.trigger('click')
    expect(wrapper.findAll('tr[data-shipping-detail]')[1]!.element.nextElementSibling?.getAttribute('aria-label')).toBe('空白分隔行')
    await trailingSpacer.trigger('click')
    expect(spacer.attributes('aria-pressed')).toBe('true')
    expectAlignedRows(table.element)

    await wrapper.get('input[aria-label="D 柜编号"]').setValue('115')
    await wrapper.findAll('button').find((b) => b.text().includes('生成柜货单'))!.trigger('click')
    await flushPromises()

    expect(exportLoadingSheetMock).toHaveBeenCalledTimes(1)
    const exportedDraft = exportLoadingSheetMock.mock.calls[0][1]
    expect(exportedDraft.lines[0].pallet).toBe(8)
    expect(exportedDraft.lines[0].so).toBe('0001/ABC')
    expect(exportedDraft.lines[0].department).toBe('P')
    expect(exportedDraft.lines[0].blankAfter).toBe(true)
  })

  it('reapplies a selected Casdon customer to mixed schedule rows and keeps manual exceptions on reimport', async () => {
    const initialDraft = structuredClone(SAMPLE_DRAFT)
    initialDraft.header.tradingCompany = '彩星'
    initialDraft.lines = ['WMC', 'WMU', 'WMU', 'WMU'].map((tradingCompany, index) => ({
      ...SAMPLE_DRAFT.lines[0]!, id: 'cargo-' + index, tradingCompany,
    }))
    const record = { id: 'sheet-D2222', number: 'D2222', filename: '彩星 盐D2222柜 出货表.xlsx' }
    listLoadingSheetsMock.mockResolvedValue([record])
    const wrapper = mount(ShippingLoadingSheetPanel, {
      props: { factoryId: 'huaxing', initialDraft, pickedSchedule: true }, attachTo: document.body,
      global: { plugins: [createPinia()] },
    })
    const names = () => wrapper.findAll<HTMLInputElement>('input[aria-label$="行洋行/客名"]').map(el => el.element.value)
    try {
      await flushPromises()
      expect(names()).toEqual(['WMC', 'WMU', 'WMU', 'WMU'])
      await wrapper.get('input[aria-label="第3行洋行/客名"]').setValue('彩星')
      await wrapper.get('input[aria-label="第4行洋行/客名"]').setValue('')
      await wrapper.get('button[aria-label="选择洋行/客名"]').trigger('keydown', { key: 'Enter' })
      await flushPromises()
      const menu = new DOMWrapper(document.body).get('[aria-label="洋行/客名选项"]')
      await menu.findAll('[role="menuitem"]').find(item => item.text() === '彩星')!.trigger('click')
      await flushPromises()
      expect(names()).toEqual(['彩星', '彩星', '彩星', ''])
      await wrapper.get('input[aria-label="D 柜编号"]').setValue('2222')
      await wrapper.findAll('button').find(button => button.text() === '生成柜货单')!.trigger('click')
      await flushPromises()
      const saved: LoadingDraft = exportLoadingSheetMock.mock.calls[0]![1]
      expect(saved.lines.map(line => line.tradingCompany)).toEqual(names())
      getLoadingSheetMock.mockResolvedValueOnce({ ...saved, ...record })
      const row = wrapper.findAll('tr').find(el => el.text().includes(record.filename))!
      await row.findAll('button').find(button => button.text() === '导入')!.trigger('click')
      await flushPromises()
      await wrapper.get('input[aria-label="洋行/客名"]').setValue('迪士尼')
      expect(names()).toEqual(['迪士尼', '迪士尼', '彩星', ''])
    } finally { wrapper.unmount() }
  })

  it('keeps the chosen customer for late schedule results and product searches only in this cabinet', async () => {
    let resolveDraft!: (draft: LoadingDraft) => void
    draftLoadingSheetMock.mockReturnValueOnce(new Promise(resolve => { resolveDraft = resolve }))
    const initialDraft = { ...structuredClone(SAMPLE_DRAFT), lines: [] }
    const wrapper = mount(ShippingLoadingSheetPanel, {
      props: { factoryId: 'huaxing', initialDraft }, global: { plugins: [createPinia()] },
    })
    const names = () => wrapper.findAll<HTMLInputElement>('input[aria-label$="行洋行/客名"]').map(el => el.element.value)
    const search = async () => {
      searchProductsMock.mockResolvedValueOnce(['P1', 'P2'].map(product_code => ({
        contract_no: 'C1', product_code, trading_house: 'WMU',
      })))
      const input = wrapper.get('input[placeholder="合同号 + 备案货号"]')
      await input.setValue('C1')
      await input.trigger('keyup', { key: 'Enter' })
      await flushPromises()
    }
    try {
      await flushPromises()
      const header = wrapper.get('input[aria-label="洋行/客名"]')
      await header.setValue('彩星')
      resolveDraft(structuredClone(SAMPLE_DRAFT))
      await flushPromises()
      expect(names()).toEqual(['彩星'])
      await wrapper.findAll('button').find(button => button.text() === '添加明细')!.trigger('click')
      await wrapper.get('input[aria-label="第2行洋行/客名"]').setValue('单行客名')
      await search()
      expect(names()).toEqual(['彩星', '单行客名', '彩星'])
      await header.setValue('360')
      expect(names()).toEqual(['360', '单行客名', '360'])
      await wrapper.setProps({ initialDraft: structuredClone(SAMPLE_DRAFT), pickedSchedule: true })
      await search()
      expect(names()).toEqual(['DK', 'WMU', 'WMU'])
    } finally { wrapper.unmount() }
  })

  it('uses whole cartons and weights for older drafts, live edits, totals and exports', async () => {
    const initialDraft = {
      ...SAMPLE_DRAFT,
      taskId: '',
      header: { ...SAMPLE_DRAFT.header, tradingCompany: '' },
      lines: [{
        ...SAMPLE_DRAFT.lines[0]!,
        tradingCompany: '已保存的逐行洋行',
        tradingCompanyEdited: true,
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
    const label = wrapper.findAll('label').find(label => label.text().trim() === '洋行/客名')!
    const headerTradingHouse = wrapper.get<HTMLInputElement>(`input[id="${label.attributes('for')}"]`)
    await headerTradingHouse.setValue('自定义洋行')
    expect(row.get<HTMLInputElement>('input[aria-label="第1行洋行/客名"]').element.value).toBe('已保存的逐行洋行')
    const input = (label: string) => row.findAll('td')[headers.indexOf(label)]!.get<HTMLInputElement>('input')
    const wholeMeasures = () => ['箱数', '总毛重', '总净重'].map((label) => input(label).element.value)
    expect(wholeMeasures()).toEqual(['46', '3036', '3036'])

    await input('数量').setValue('1235')
    expect(wholeMeasures()).toEqual(['48', '3168', '3168'])
    await input('数量').setValue('1200')
    await input('单箱净重').setValue('64.25')
    expect(wholeMeasures()).toEqual(['46', '3036', '2956'])
    const totalValues = () => wrapper.get('tbody tr:last-child').findAll<HTMLTableCellElement>('td')
      .flatMap(cell => Array<string>(cell.element.colSpan).fill(cell.text()))
    const measures = () => totalValues().slice(headers.indexOf('数量'), headers.indexOf('总体积') + 1)
    expect(measures())
      .toEqual(['1200', '', '46', '3036', '2956', '2.50'])

    const cartons = wrapper.get<HTMLInputElement>('input[aria-label="第1行箱数"]')
    expect(cartons.element.readOnly).toBe(false)
    await cartons.setValue('50')
    await cartons.setValue('')
    await cartons.trigger('blur')
    expect(wholeMeasures()).toEqual(['46', '3036', '2956'])
    await cartons.setValue('50')
    await input('数量').setValue('1350')
    expect(wholeMeasures()).toEqual(['50', '3300', '3213'])
    expect(measures())
      .toEqual(['1350', '', '50', '3300', '3213', '2.72'])

    const cbm = row.get<HTMLInputElement>('input[aria-label="第1行总体积"]')
    const totalCbm = () => totalValues()[headers.indexOf('总体积')]
    expect(cbm.element.placeholder).toBe('2.72')
    await cbm.setValue('0')
    expect(totalCbm()).toBe('0.00')
    await cbm.setValue('')
    expect(totalCbm()).toBe('2.72')
    await cbm.setValue('5.126')
    await cartons.setValue('55')
    expect(totalCbm()).toBe('5.13')
    await wrapper.get('input[aria-label="D 柜编号"]').setValue('115')
    await wrapper.findAll('button').find((button) => button.text().includes('生成柜货单'))!.trigger('click')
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
    const cbm = wrapper.get<HTMLInputElement>('input[aria-label="第1行总体积"]')
    expect(cbm.element.placeholder).toBe('3.60')
    await wrapper.get('input[aria-label="第1行箱数"]').setValue('20')
    expect(cbm.element.placeholder).toBe('1.20')
    await wrapper.get('input[aria-label="D 柜编号"]').setValue('115')
    await wrapper.findAll('button').find(button => button.text().includes('生成柜货单'))!.trigger('click')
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
    await wrapper.get('input[aria-label="D 柜编号"]').setValue('115')
    await wrapper.findAll('button').find(button => button.text().includes('生成柜货单'))!.trigger('click')
    await flushPromises()
    expect(exportLoadingSheetMock.mock.calls[0]![1].lines[0]).toMatchObject({
      quantity: 12000, cartons: 120, grossWeight: 7920, netWeight: 7920, cbm: 2.5,
    })
    wrapper.unmount()
  })
})
