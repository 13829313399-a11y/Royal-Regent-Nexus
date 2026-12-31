import { readFileSync } from 'node:fs'
import { flushPromises, mount } from '@vue/test-utils'
import { strFromU8, unzipSync } from 'fflate'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import ShippingCodeMappingPanel from '../ShippingCodeMappingPanel.vue'
import { shippingTestAuth } from './shippingTestAuth'
import { useAuthStore } from '@/stores/auth'
import * as shippingDownloads from '../downloadBlob'
import {
  expandMappingRows, legacyRowKey, loadCustomRows, rowKey, saveImportedMappings, yearOptions, type CodeRow,
} from '../shippingCodeMappings'

const fetchMappingYearMock = vi.hoisted(() => vi.fn())
const importCodeMappingFileMock = vi.hoisted(() => vi.fn())
const listGeneratedDocsMock = vi.hoisted(() => vi.fn())
const getGeneratedDocMock = vi.hoisted(() => vi.fn())
const previewGeneratedDocMock = vi.hoisted(() => vi.fn())

vi.mock('@/api/shippingMail', () => ({
  fetchMappingYear: fetchMappingYearMock,
  importCodeMappingFile: importCodeMappingFileMock,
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

async function readExportWorkbook(blob: Blob) {
  const bytes = await new Promise<ArrayBuffer>((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(reader.result as ArrayBuffer)
    reader.onerror = () => reject(reader.error)
    reader.readAsArrayBuffer(blob)
  })
  const parts = unzipSync(new Uint8Array(bytes))
  const xml = new DOMParser().parseFromString(strFromU8(parts['xl/worksheets/sheet1.xml']!), 'application/xml')
  return { parts, xml }
}

function expectPlainWorkbookGrid(parts: Record<string, Uint8Array>, lastRow: number) {
  const parser = new DOMParser()
  const sheet = parser.parseFromString(strFromU8(parts['xl/worksheets/sheet1.xml']!), 'application/xml')
  const styles = parser.parseFromString(strFromU8(parts['xl/styles.xml']!), 'application/xml')
  const formats = [...styles.querySelectorAll('cellXfs > xf')]
  const borders = [...styles.querySelectorAll('borders > border')]
  const rows = [...sheet.querySelectorAll('sheetData > row')].slice(3)
  expect(rows).toHaveLength(lastRow - 3)
  const invalidStyles: string[] = []
  const columns = 'ABCDEFGHIJKLMNOPQR'
  for (const [index, row] of rows.entries()) {
    const number = index + 4
    const rowFormat = formats[Number(row.getAttribute('s') ?? 0)]
    if (rowFormat?.getAttribute('fillId') !== '0') invalidStyles.push(`row ${number}`)
    const cells = [...row.children]
    if (cells.map(cell => cell.getAttribute('r')).join(' ') !== [...columns].map(col => `${col}${number}`).join(' ')) {
      invalidStyles.push(`row ${number} columns`)
    }
    for (const cell of cells) {
      const format = formats[Number(cell.getAttribute('s') ?? 0)]
      const border = borders[Number(format?.getAttribute('borderId'))]
      const fullBorder = ['left', 'right', 'top', 'bottom'].every(edge => border?.querySelector(edge)?.getAttribute('style') === 'thin')
      if (format?.getAttribute('fillId') !== '0' || !fullBorder) invalidStyles.push(cell.getAttribute('r')!)
    }
  }
  expect(invalidStyles).toEqual([])
}

describe('ShippingCodeMappingPanel columns', () => {
  beforeEach(() => {
    shippingTestAuth()
    const storage = new Map<string, string>()
    Object.defineProperty(window, 'localStorage', {
      configurable: true,
      value: {
        getItem: (key: string) => storage.get(key) ?? null,
        setItem: (key: string, value: string) => { storage.set(key, value) },
        removeItem: (key: string) => { storage.delete(key) },
        clear: () => { storage.clear() },
      },
    })
    listGeneratedDocsMock.mockReset()
    getGeneratedDocMock.mockReset()
    previewGeneratedDocMock.mockReset()
    listGeneratedDocsMock.mockResolvedValue([])
    fetchMappingYearMock.mockReset().mockResolvedValue(SAMPLE_ROWS)
    importCodeMappingFileMock.mockReset()
  })

  it('splits only the specified pair and removes only exact numeric suffixes, preserving the source', () => {
    const other = ['001-A', 'A123-3', '1234-5678', 'A123-1', 'A123-7/-8', '001-37', '57520-8', '123-7-A',
      '001-2', '001-1/-3', '001-7/-9', '001-7/-80', '001-1/-2A', '01/02-1']
    const original = ['950590-2171173340', '57520-3', '001-7', '002-9', '11580-1', '35945-7/-8', '035946-1/-2', ...other].map(code =>
      ({ ...SAMPLE_ROWS[0]!, code, tone: 'blue' as const }))
    const parts = expandMappingRows(original)
    expect(parts.map(row => row.code)).toEqual(['950590', '2171173340', '57520', '001', '002', '11580', '35945', '035946', ...other])
    expect(expandMappingRows(parts)).toEqual(parts)
    expect(original[0]!.code).toBe('950590-2171173340')
    expect(original[1]!.code).toBe('57520-3')
    expect(parts[1]).toEqual({ ...original[0], code: '2171173340' })
  })

  it('skips equivalent numeric suffixes while retaining the original note, distinct countries and carton counts', () => {
    const base: CodeRow = { ...SAMPLE_ROWS[0]!, code: '0035945-7/-8', note: '原备注', tone: 'blue' }
    const variants = ['0035945', '0035945-1', '0035945-1/-2'].map(code => ({ ...base, code, note: '新备注' }))
    expect(saveImportedMappings('huakang-a', [base, ...variants])).toBe(1)
    expect(saveImportedMappings('huakang-a', variants)).toBe(0)
    expect(saveImportedMappings('huakang-a', [{ ...base, cartons: '32' }, { ...base, country: '法国' }])).toBe(2)
    const saved = loadCustomRows('huakang-a')
    expect(saved.map(row => row.code)).toEqual(['0035945', '0035945', '0035945'])
    expect(saved.every(row => row.note === '原备注')).toBe(true)
    expect(base.code).toBe('0035945-7/-8')
  })

  it('separates generated vehicle codes and merges cleaned annual codes without losing distinct carton counts', async () => {
    listGeneratedDocsMock.mockImplementation(async (_, module) => module === 'truck_export' ? [{ id: 'T', created_at: '2026-12-10' }] : [])
    getGeneratedDocMock.mockResolvedValue({ lines: [{ filingCode: '950590-2171173340', name: '货品' }] })
    const first = { ...SAMPLE_ROWS[0]!, code: '57520-3', cartons: '687' }
    fetchMappingYearMock.mockResolvedValue([first, { ...first, code: '57520-7' }, { ...first, code: '57520-9', cartons: '101' }])
    const wrapper = mount(ShippingCodeMappingPanel, { props: { factoryId: 'huaxing' } })
    try {
      await flushPromises()
      const cells = () => wrapper.findAll('tbody tr').map(row => row.findAll('td').slice(1, 3).map(cell => cell.text()))
      expect(cells()).toEqual([['950590', '-'], ['2171173340', '-'], ['57520', '687'], ['57520', '101']])
      await wrapper.findAll('tbody tr')[0]!.findAll('button').find(button => button.text() === '删除')!.trigger('click')
      expect(cells()[0]).toEqual(['2171173340', '-'])
      expect(first.code).toBe('57520-3')
    } finally { wrapper.unmount() }
  })

  it('keeps edits and deletions independent after splitting an imported size on repeat upload', async () => {
    const pair: CodeRow = { ...SAMPLE_ROWS[0]!, code: '950590-2171173340', sizeSpecId: 'paired', tone: 'blue' }
    fetchMappingYearMock.mockResolvedValue([])
    importCodeMappingFileMock.mockResolvedValue({ rows: [pair] })
    const wrapper = mount(ShippingCodeMappingPanel, { props: { factoryId: 'huakang-b' } })
    try {
      await flushPromises()
      const input = wrapper.get<HTMLInputElement>('input[type=file]')
      Object.defineProperty(input.element, 'files', { value: [new File([], '备案.xlsx')] })
      await input.trigger('change')
      await flushPromises()
      expect(wrapper.get('[role=status]').text()).toContain('新增 2 条')
      expect(wrapper.get('[role=status]').text()).not.toContain('已跳过')
      const first = wrapper.get('tbody tr')
      await first.findAll('button').find(button => button.text() === '修改备注')!.trigger('click')
      await wrapper.get('[aria-label="编辑备注"] textarea').setValue('只改第一条')
      await wrapper.findAll('button').find(button => button.text() === '保存备注')!.trigger('click')
      expect(loadCustomRows('huakang-b').map(row => row.note)).toEqual(['只改第一条', pair.note])
      await wrapper.findAll('tbody tr')[1]!.findAll('button').find(button => button.text() === '删除')!.trigger('click')
      await input.trigger('change')
      await flushPromises()
      expect(wrapper.get('[role=status]').text()).toContain('识别到的 2 条映射已存在或此前已删除')
      expect(loadCustomRows('huakang-b')).toEqual([expect.objectContaining({ code: '950590', note: '只改第一条' })])
      expect(loadCustomRows('huaxing')).toEqual([])
    } finally { wrapper.unmount() }
  })

  it.each(['950590', '2171173340', 'A-1'])('splits an edited size %s without deleting its sibling on refresh', async code => {
    const original: CodeRow = { ...SAMPLE_ROWS[0]!, code, sizeSpecId: 'original', tone: 'blue' }
    expect(saveImportedMappings('huadeng', [original])).toBe(1)
    fetchMappingYearMock.mockResolvedValue([])
    const wrapper = mount(ShippingCodeMappingPanel, { props: { factoryId: 'huadeng' } })
    try {
      await flushPromises()
      const click = async (name: string) => wrapper.findAll('button').find(button => button.text() === name)!.trigger('click')
      await click('编辑')
      await wrapper.get('[aria-label="编辑货号映射"] input').setValue('950590-2171173340')
      await click('保存')
      await flushPromises()
      expect(wrapper.findAll('tbody tr')).toHaveLength(2)
      await click('删除')
      await click('刷新')
      await flushPromises()
      expect(saveImportedMappings('huadeng', [original])).toBe(0)
      expect(wrapper.findAll('tbody tr')).toHaveLength(1)
      expect(wrapper.get('tbody tr').findAll('td')[1]!.text()).toBe(code === '2171173340' ? '950590' : '2171173340')
    } finally { wrapper.unmount() }
  })

  it('preserves the scope of earlier edits between single and paired codes', async () => {
    const single: CodeRow = { ...SAMPLE_ROWS[0]!, code: 'A-1', tone: 'blue' }
    const pair = { ...single, code: '950590-2171173340' }
    const keys = expandMappingRows([{ ...pair, overridesSource: true, originalMappingKey: rowKey(single) }])
    expect(keys.map(row => row.originalMappingKey)).toEqual([rowKey(single), undefined])
    expect(keys[1]!.overridesSource).toBeUndefined()
    localStorage.setItem('shipping-code-mapping-imported:huaxing', JSON.stringify([
      { ...single, originalMappingKey: rowKey(pair), overridesSource: true },
    ]))
    fetchMappingYearMock.mockResolvedValue([pair])
    const wrapper = mount(ShippingCodeMappingPanel, { props: { factoryId: 'huaxing' } })
    try {
      await flushPromises()
      expect(wrapper.findAll('tbody tr')).toHaveLength(1)
      expect(wrapper.get('tbody tr').findAll('td')[1]!.text()).toBe('A-1')
      expect(saveImportedMappings('huaxing', [pair])).toBe(0)
    } finally { wrapper.unmount() }
  })

  it('respects prior original codes, note corrections and deletion markers after normalization', () => {
    const base: CodeRow = { ...SAMPLE_ROWS[0]!, code: '001-3', tone: 'blue' }
    const pair = { ...base, code: '950590-2171173340' }
    localStorage.setItem('shipping-code-mapping-deleted:huadeng', JSON.stringify([legacyRowKey(base), rowKey(pair)]))
    expect(saveImportedMappings('huadeng', [base, pair])).toBe(0)
    localStorage.setItem('shipping-code-mapping-imported:huaxing', JSON.stringify([
      { ...pair, note: '旧备注', overridesSource: true, originalMappingKey: rowKey(pair) },
    ]))
    const stored = loadCustomRows('huaxing')
    expect(stored.map(item => item.originalMappingKey)).toEqual(stored.map(rowKey))
    expect(stored.map(item => item.code)).toEqual(['950590', '2171173340'])
    expect(saveImportedMappings('huaxing', [pair, base, { ...base, code: '001-9' }])).toBe(1)
    expect(loadCustomRows('huaxing').map(item => item.note)).toEqual([base.note, '旧备注', '旧备注'])
  })

  it('skips repeat registrations across sources, dates, contracts, trips and worksheets without replacing notes', async () => {
    const original = { ...SAMPLE_ROWS[0]!, tone: 'blue' as const, note: '原备注' }
    const repeat = { ...original, contractNo: 'OTHER', date: '2025-12-10', trip: 'D88', containerNo: 'OTHER',
      gross: '1.7', net: '0.75', perCarton: '1', cartons: '2224.0', note: '不同备注' }
    fetchMappingYearMock.mockResolvedValue([original, repeat])
    const added = { ...original, code: '001-A', cartonLength: '25.4', cartonWidth: '20', cartonHeight: '15' }
    const anotherSheet = { ...added, sizeSpecId: 'other-sheet', rawLength: '9.75', volume: '0.00762', note: '不要覆盖' }
    importCodeMappingFileMock.mockResolvedValue({ rows: [repeat, added, anotherSheet] })
    const wrapper = mount(ShippingCodeMappingPanel, { props: { factoryId: 'huaxing' } })
    try {
      await flushPromises()
      expect(wrapper.findAll('tbody tr')).toHaveLength(1)
      const upload = wrapper.get<HTMLInputElement>('input[type=file]')
      Object.defineProperty(upload.element, 'files', { value: [new File([], '同规格.xlsx')] })
      await upload.trigger('change')
      await flushPromises()
      expect(wrapper.get('[role=status]').text()).toContain('已跳过 2 条')
      expect(loadCustomRows('huaxing')).toEqual([expect.objectContaining({ code: '001-A', note: '原备注' })])
      await upload.trigger('change')
      await flushPromises()
      expect(wrapper.get('[role=status]').text()).toContain('没有新增记录')
      expect(loadCustomRows('huaxing')).toHaveLength(1)
      expect(wrapper.findAll('tbody tr')).toHaveLength(2)
      expect(wrapper.get('tbody').text()).not.toContain('不同备注')
      const search = wrapper.get('input[aria-label="搜索合同号或备案货号"]')
      await search.setValue('D88')
      await search.trigger('keydown.enter')
      expect(wrapper.findAll('tbody tr')).toHaveLength(1)
      expect(wrapper.get('tbody').text()).toContain(original.code)
    } finally { wrapper.unmount() }
  })

  it('keeps every distinct package, identifier and country and rejects repeats before writing storage', () => {
    const base: CodeRow = { ...SAMPLE_ROWS[0]!, tone: 'blue', code: '001-A', cartonLength: '10' }
    const variants = [base, ...[
      { code: '1-A' }, { code: '001-a' }, { name: '新品' }, { customer: '新客户' }, { country: '加拿大' },
      { cartons: '10' }, { perCarton: '12' }, { gross: '2' }, { net: '0' }, { cartonLength: '15' },
      { cartonWidth: '11' }, { cartonHeight: '22' }, { category: '车缝' },
    ].map(change => ({ ...base, ...change }))]
    expect(saveImportedMappings('huaxing', [...variants, ...variants])).toBe(variants.length)
    const write = vi.spyOn(localStorage, 'setItem')
    try {
      expect(saveImportedMappings('huaxing', variants.map(row => ({ ...row, contractNo: 'OTHER', note: '其他' })))).toBe(0)
      expect(write).not.toHaveBeenCalled()
      expect(saveImportedMappings('huadeng', [base])).toBe(1)
    } finally { write.mockRestore() }
  })

  it('skips a duplicate from an earlier year without hiding its original note on export', async () => {
    const original = { ...SAMPLE_ROWS[0]!, date: '2025-07-01', note: '原有备注', name: '样品 (123) 甲' }
    fetchMappingYearMock.mockImplementation(async (_, year) => year === '2025' ? [original] : [])
    importCodeMappingFileMock.mockResolvedValue({ rows: [{ ...original, date: '2026-01-01', note: '新备注' }] })
    const wrapper = mount(ShippingCodeMappingPanel, { props: { factoryId: 'huaxing' } })
    try {
      await flushPromises()
      const upload = wrapper.get<HTMLInputElement>('input[type=file]')
      Object.defineProperty(upload.element, 'files', { value: [new File([], '重复.xlsx')] })
      await upload.trigger('change')
      await flushPromises()
      expect(wrapper.get('[role=status]').text()).toContain('没有新增记录')
      expect(loadCustomRows('huaxing')).toEqual([])
      expect(original.note).toBe('原有备注')
    } finally { wrapper.unmount() }
  })

  it('edits the displayed legacy correction instead of a different duplicate', async () => {
    const first = { ...SAMPLE_ROWS[0]!, name: '样品 (123) 甲', note: '原始' }
    const corrected = { ...first, date: '2026-02-01', note: '已修改', overridesSource: true }
    localStorage.setItem('shipping-code-mapping-imported:huaxing', JSON.stringify([first, corrected]))
    fetchMappingYearMock.mockResolvedValue([])
    const wrapper = mount(ShippingCodeMappingPanel, { props: { factoryId: 'huaxing' } })
    try {
      await flushPromises()
      expect(wrapper.findAll('tbody tr')).toHaveLength(1)
      expect(wrapper.get('tbody').text()).toContain('样品 (123) 甲')
      const edit = () => wrapper.get('tbody tr td:nth-last-child(2) button').trigger('click')
      await edit()
      const note = () => wrapper.get<HTMLTextAreaElement>('[aria-label="编辑备注"] textarea')
      expect(note().element.value).toBe('已修改')
      await note().setValue('最新备注')
      await wrapper.findAll('button').find(button => button.text() === '保存备注')!.trigger('click')
      expect(loadCustomRows('huaxing').map(row => row.note)).toEqual(['原始', '最新备注'])
      await edit()
      expect(note().element.value).toBe('最新备注')
    } finally { wrapper.unmount() }
  })

  it('keeps other countries and customers when showing and removing a legacy correction from one shipment', async () => {
    const original = SAMPLE_ROWS[0]!
    fetchMappingYearMock.mockResolvedValue([
      original, { ...original, country: '法国' }, { ...original, customer: '另一客户' }, { ...original, cartons: '77' },
    ])
    localStorage.setItem('shipping-code-mapping-imported:huaxing', JSON.stringify([
      { ...original, note: '原有修改', overridesSource: true },
    ]))
    const wrapper = mount(ShippingCodeMappingPanel, { props: { factoryId: 'huaxing' } })
    try {
      await flushPromises()
      const records = () => wrapper.findAll('tbody tr')
      expect(records()).toHaveLength(4)
      expect(records()[0]!.text()).toContain('原有修改')
      await records()[0]!.findAll('button').find(button => button.text() === '删除')!.trigger('click')
      expect(records()).toHaveLength(3)
      expect(wrapper.get('tbody').text()).toContain('法国')
      expect(wrapper.get('tbody').text()).toContain('另一客户')
      expect(wrapper.get('tbody').text()).toContain('77')
      expect(original.note).toBe('PO-1019461')
    } finally { wrapper.unmount() }
  })

  it('prevents manual adds and edits from overwriting an existing mapping or its notes', async () => {
    fetchMappingYearMock.mockResolvedValue([])
    const wrapper = mount(ShippingCodeMappingPanel, { props: { factoryId: 'huadeng' } })
    const click = async (text: string) => wrapper.findAll('button').find(button => button.text() === text)!.trigger('click')
    const add = async (code: string, note: string) => {
      await click('新增')
      const form = wrapper.get('[aria-label="新增货号映射"]')
      await form.get('input').setValue(code)
      await form.get('textarea').setValue(note)
      await click('保存')
      await flushPromises()
    }
    try {
      await flushPromises()
      await add('A', '原备注')
      await add(' A ', '替换')
      expect(wrapper.get('[role=alert]').text()).toContain('已有相同规格')
      await click('关闭')
      await add('B', '另一个')
      await click('编辑')
      await wrapper.get('[aria-label="编辑货号映射"] input').setValue('A')
      await click('保存')
      await flushPromises()
      expect(wrapper.get('[role=alert]').text()).toContain('已有相同规格')
      expect(loadCustomRows('huadeng').map(row => [row.code, row.note])).toEqual([['B', '另一个'], ['A', '原备注']])
    } finally { wrapper.unmount() }
  })

  it('distinguishes line customers, countries, carton counts and dimensions on automatically collected shipments', async () => {
    const row = { filingCode: 'A', quantity: 20, cartons: 10, coefficient: 2, tradingHouse: '客户甲', country: '美国' }
    listGeneratedDocsMock.mockImplementation(async (_, module) => module === 'truck_export' ? [{ id: 'T1', created_at: '2026-01-01' }] : [])
    getGeneratedDocMock.mockResolvedValueOnce({ header: { country: '英国' }, lines: [
      row, { ...row, contract: 'OTHER' }, { ...row, tradingHouse: '客户乙' }, { ...row, country: '法国' },
      { ...row, cartons: 20 }, { ...row, cartonDimensions: { cartonLength: 42 } },
    ] })
    fetchMappingYearMock.mockResolvedValue([])
    const wrapper = mount(ShippingCodeMappingPanel, { props: { factoryId: 'huadeng' } })
    try {
      await flushPromises()
      const records = wrapper.findAll('tbody tr')
      expect(records).toHaveLength(5)
      expect(records[0]!.text()).toContain('客户甲')
      expect(records[0]!.text()).toContain('美国')
      expect(records.at(-1)!.text()).toContain('42')
    } finally { wrapper.unmount() }
  })

  it('saves the selected Huaxing toy category for just one mapping and keeps it on reload and export', async () => {
    const key = 'shipping-code-mapping-imported:huaxing'
    const rows = [SAMPLE_ROWS[0]!, { ...SAMPLE_ROWS[0]!, cartons: '6', category: '其他类别' }]
    fetchMappingYearMock.mockResolvedValue(rows)
    const render = () => mount(ShippingCodeMappingPanel, { props: { factoryId: 'huaxing' }, attachTo: document.body })
    let wrapper = render()
    try {
      await flushPromises()
      const triggers = () => wrapper.findAll('button[aria-label="1019461 选择玩具类别"]')
      expect(triggers().map(t => t.text())).toEqual(['塑胶', '其他类别'])
      await triggers()[0]!.trigger('keydown', { key: 'Enter' })
      await flushPromises()
      const options = [...document.querySelectorAll<HTMLElement>('[aria-label="玩具类别选项"] [role="menuitem"]')]
      expect(options.map(item => item.textContent?.trim())).toEqual(['塑胶', '车缝'])
      options[1]!.click()
      await flushPromises()
      expect(triggers().map(t => t.text())).toEqual(['车缝', '其他类别'])
      const saved = JSON.parse(localStorage.getItem(key)!)
      expect(saved).toMatchObject([{ category: '车缝', cartons: '2224', gross: '1.700', overridesSource: true }])
      expect(localStorage.getItem('shipping-code-mapping-imported:huadeng')).toBeNull()
      wrapper.unmount()
      wrapper = render()
      await flushPromises()
      expect(triggers().map(t => t.text())).toEqual(['车缝', '其他类别'])
      const { createCodeMappingWorkbook } = await import('../shippingCodeMappingWorkbook')
      const template = readFileSync('src/features/shipping-management/assets/code-mapping-template.xlsx')
      const { xml } = await readExportWorkbook(createCodeMappingWorkbook(template, saved))
      expect(xml.querySelector('c[r="O4"]')?.textContent).toBe('车缝')
    } finally {
      wrapper.unmount()
    }
  })

  it('keeps the original toy category visible if the browser cannot save a selection', async () => {
    const wrapper = mount(ShippingCodeMappingPanel, { props: { factoryId: 'huaxing' }, attachTo: document.body })
    const store = vi.spyOn(localStorage, 'setItem').mockImplementationOnce(() => { throw new Error('quota') })
    try {
      await flushPromises()
      const trigger = wrapper.get('button[aria-label="1019461 选择玩具类别"]')
      await trigger.trigger('keydown', { key: 'Enter' })
      await flushPromises()
      const items = document.querySelectorAll<HTMLElement>('[aria-label="玩具类别选项"] [role="menuitem"]')
      items[1]!.click()
      await flushPromises()
      expect(trigger.text()).toBe('塑胶')
      expect(wrapper.emitted('notify')?.at(-1)?.[0]).toContain('货号映射保存失败')
    } finally {
      store.mockRestore()
      wrapper.unmount()
    }
  })

  it.each([null, '["old"]'])('keeps the original registration visible on a failed replacement (prior markers %s)', async before => {
    const deleted = 'shipping-code-mapping-deleted'
    if (before !== null) localStorage.setItem(deleted, before)
    const write = localStorage.setItem.bind(localStorage)
    const store = vi.spyOn(localStorage, 'setItem').mockImplementation((key, value) => {
      if (key === 'shipping-code-mapping-imported:huaxing') throw new Error('quota')
      write(key, value)
    })
    const wrapper = mount(ShippingCodeMappingPanel, { props: { factoryId: 'huaxing' } })
    try {
      await flushPromises()
      await wrapper.findAll('button').find(button => button.text() === '编辑')!.trigger('click')
      const dialog = wrapper.get('[aria-label="编辑货号映射"]')
      await dialog.get('input').setValue('REPLACEMENT')
      await dialog.findAll('button').find(button => button.text() === '保存')!.trigger('click')
      await flushPromises()
      expect(wrapper.emitted('notify')?.at(-1)?.[0]).toContain('货号映射保存失败')
      expect(localStorage.getItem(deleted)).toBe(before)
      expect(localStorage.getItem('shipping-code-mapping-imported:huadeng')).toBeNull()
      expect(wrapper.get('tbody').text()).toContain('1019461')
    } finally {
      store.mockRestore()
      wrapper.unmount()
    }
  })

  it('exports every filtered page as a styled template workbook with live formulas', async () => {
    const template = readFileSync('src/features/shipping-management/assets/code-mapping-template.xlsx')
    const rows = Array.from({ length: 94 }, (_, index) => ({
      ...SAMPLE_ROWS[0], code: `00${String(index).padStart(3, '0')}`, name: '导出样品',
      rawLength: '8.75', rawWidth: '6.5', rawHeight: index === 1 ? '' : '8.875',
      note: '=1+1\nA & B',
    }))
    fetchMappingYearMock.mockResolvedValueOnce([...rows, { ...SAMPLE_ROWS[0], name: '其他货品' }])
    const fetchTemplate = vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(new Uint8Array(template)))
    const path = '下载/船务表格/货号映射/2026年/12月/货号映射-华兴.xlsx'
    const download = vi.spyOn(shippingDownloads, 'saveShippingDownload').mockResolvedValue({ message: '已保存', path })
    const wrapper = mount(ShippingCodeMappingPanel, { props: { factoryId: 'huaxing' }, attachTo: document.body })
    try {
      await flushPromises()
      const search = wrapper.get('input[type="search"]')
      await search.setValue('导出样品')
      await search.trigger('keydown.enter')
      expect(wrapper.findAll('tbody tr')).toHaveLength(50)
      await wrapper.findAll('button').find(button => button.text() === '导出文档')!.trigger('click')
      const filtered = () => [...document.querySelectorAll('button')].find(button => button.textContent?.trim() === '下载筛选结果')
      await vi.waitFor(() => expect(filtered()?.disabled).toBe(false))
      filtered()!.click()
      await vi.waitFor(() => expect(download).toHaveBeenCalledOnce(), { timeout: 6_000 })
      const [blob, filename, module, factoryId, isCurrent] = download.mock.calls[0]!
      expect(factoryId).toBe('huaxing')
      expect(filename).toMatch(/^货号映射-华兴-2026-\d{4}-\d{2}-\d{2}\.xlsx$/)
      expect(module).toBe('codeMapping')
      expect(isCurrent?.()).toBe(true)
      const receipt = wrapper.get('[aria-label="下载回执"]')
      expect(receipt.text()).toContain('94 条')
      expect(receipt.get('code').text()).toBe(path)

      const original = unzipSync(template)
      const { parts: exported, xml } = await readExportWorkbook(blob)
      expectPlainWorkbookGrid(original, 94)
      expectPlainWorkbookGrid(exported, 98)
      const sheetPath = 'xl/worksheets/sheet1.xml'
      for (const path of Object.keys(original).filter(path => path !== sheetPath)) {
        expect(Buffer.compare(exported[path]!, original[path]!)).toBe(0)
      }
      const cell = (ref: string) => xml.querySelector(`c[r="${ref}"]`)
      expect(cell('A4')?.getAttribute('t')).toBe('inlineStr')
      expect(cell('A4')?.textContent).toBe('00000')
      expect(cell('B4')?.textContent).toBe('2224')
      expect(cell('C4')?.textContent).toBe('1')
      expect(cell('E4')?.textContent).toBe('8.75')
      expect(cell('R4')?.textContent).toBe('=1+1\nA & B')
      expect(cell('R4')?.querySelector('f')).toBeNull()
      expect(['P', 'Q', 'R'].map(column => cell(`${column}88`)?.textContent))
        .toEqual(['美国', 'SALLING GROUP A/S', '=1+1\nA & B'])
      expect(cell('A97')?.textContent).toBe('00093')
      expect(cell('A98')?.textContent).toBe('')
      expect(cell('M5')?.querySelector('v')).toBeNull()
      for (const col of ['H', 'K', 'L', 'M', 'N']) {
        expect(cell(`${col}97`)?.querySelector('f')?.textContent).toBe(cell(`${col}4`)?.querySelector('f')?.textContent?.replace(/([A-Z])4\b/g, (_ref, name) => `${name}97`))
      }
      expect(Number(cell('K97')?.querySelector('v')?.textContent)).toBeCloseTo(22.86, 8)
      expect(Number(cell('N97')?.querySelector('v')?.textContent)).toBeCloseTo(0.009332945, 8)
      expect(xml.querySelector('autoFilter')?.getAttribute('ref')).toBe('A3:R97')
      expect(xml.querySelector('dimension')?.getAttribute('ref')).toBe('A1:S98')
      useAuthStore().$patch({ permissions: ['shipping:read'] })
      expect(isCurrent?.()).toBe(false)
    } finally {
      wrapper.unmount()
      fetchTemplate.mockRestore()
      download.mockRestore()
    }
  }, 15_000)

  it('downloads by actual year, month and customer, or all available years without changing the list', async () => {
    const template = new Uint8Array(readFileSync('src/features/shipping-management/assets/code-mapping-template.xlsx'))
    const mapping = (code: string, date: string, customer = '客户 A'): CodeRow => ({
      ...SAMPLE_ROWS[0]!, code, date, customer, tone: 'blue',
    })
    const deleted = mapping('REMOVED', '2025-01-22')
    const monthly = [mapping('JAN-A', '2025-02-01'), mapping('JAN-A', '2025-01-02'), mapping('JAN-B', '2025-01-03', '客户 B'), mapping('FEB-A', '2025-02-04'), deleted]
    localStorage.setItem('shipping-code-mapping-deleted', JSON.stringify([legacyRowKey(deleted)]))
    localStorage.setItem('shipping-code-mapping-imported:huaxing', JSON.stringify([mapping('NO-DATE', '')]))
    localStorage.setItem('shipping-code-mapping-imported:huadeng', JSON.stringify([mapping('OTHER-FACTORY', '')]))
    fetchMappingYearMock.mockImplementation(async (_factory, year) => ({
      '2026': [mapping('CURRENT', '2026-01-08')], '2025': monthly, '2024': [mapping('CROSS-YEAR', '2025/1/15')],
      '2023': [mapping('950590-2171173340', '2023/1/15'), mapping('57520-3', '2023/1/15')],
    })[year as '2026' | '2025' | '2024'] ?? [])
    const fetchTemplate = vi.spyOn(globalThis, 'fetch').mockImplementation(async () => new Response(template))
    const download = vi.spyOn(shippingDownloads, 'saveShippingDownload').mockResolvedValue({ message: '已开始下载', path: null })
    const wrapper = mount(ShippingCodeMappingPanel, { props: { factoryId: 'huaxing' }, attachTo: document.body })
    const button = (label: string) => [...document.querySelectorAll('button')].find(button => button.textContent?.trim() === label)
    const rowCodes = async (blob: Blob) => {
      const { xml } = await readExportWorkbook(blob)
      return [...xml.querySelectorAll('c[t="inlineStr"]')]
        .filter(cell => /^A\d+$/.test(cell.getAttribute('r') || '') && Number((cell.getAttribute('r') || '').slice(1)) > 3).map(cell => cell.textContent)
    }
    try {
      await flushPromises()
      await wrapper.findAll('button').find(item => item.text() === '导出文档')!.trigger('click')
      await vi.waitFor(() => expect(button('下载全部')?.disabled).toBe(false))
      const [year, month, customer] = document.querySelectorAll<HTMLSelectElement>('[aria-label="货号映射导出"] select')
      for (const [select, value] of [[year!, '2025'], [month!, '01'], [customer!, '客户 A']] as const) {
        select.value = value
        select.dispatchEvent(new Event('change', { bubbles: true }))
      }
      await flushPromises()
      button('下载筛选结果')!.click()
      await vi.waitFor(() => expect(download).toHaveBeenCalledTimes(1))
      expect(await rowCodes(download.mock.calls[0]![0])).toEqual(['JAN-A', 'CROSS-YEAR'])
      expect(download.mock.calls[0]![1]).toContain('2025-01月')

      await wrapper.findAll('button').find(item => item.text() === '导出文档')!.trigger('click')
      await vi.waitFor(() => expect(button('下载全部')?.disabled).toBe(false))
      button('下载全部')!.click()
      await vi.waitFor(() => expect(download).toHaveBeenCalledTimes(2))
      expect(await rowCodes(download.mock.calls[1]![0])).toEqual([
        'CURRENT', 'JAN-A', 'JAN-B', 'FEB-A', 'CROSS-YEAR', '950590', '2171173340', '57520', 'NO-DATE',
      ])
      expect(download.mock.calls[1]![1]).toContain('-全部-')
      expect(fetchMappingYearMock.mock.calls).toEqual(yearOptions.map(year => ['huaxing', year]))
      expect(wrapper.findAll('tbody tr').map(row => row.findAll('td')[1]?.text())).toEqual(['CURRENT', 'NO-DATE'])
    } finally {
      wrapper.unmount()
      fetchTemplate.mockRestore()
      download.mockRestore()
    }
  }, 15_000)

  it('shows the template path, copies it, and handles browser-managed downloads', async () => {
    const template = readFileSync('src/features/shipping-management/assets/code-mapping-template.xlsx')
    const fetchTemplate = vi.spyOn(globalThis, 'fetch').mockImplementation(async () => new Response(new Uint8Array(template)))
    const filename = '货号映射管理-空白计算模板.xlsx'
    const path = `下载/船务表格/货号映射/2026年/12月/${filename}`
    const download = vi.spyOn(shippingDownloads, 'saveShippingDownload')
      .mockResolvedValueOnce({ message: '已保存', path })
      .mockResolvedValueOnce({ message: `已开始下载 ${filename}`, path: null })
    const clipboard = vi.fn().mockResolvedValue(undefined)
    const original = Object.getOwnPropertyDescriptor(navigator, 'clipboard')
    Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText: clipboard } })
    const wrapper = mount(ShippingCodeMappingPanel, { props: { factoryId: 'huaxing' } })
    try {
      const link = wrapper.get(`a[download="${filename}"]`)
      await link.trigger('click')
      await flushPromises()
      expect(download).toHaveBeenCalledWith(expect.any(Blob), filename, 'codeMapping', 'huaxing', expect.any(Function))
      const receipt = wrapper.get('[aria-label="下载回执"]')
      const copy = receipt.get('button')
      expect(receipt.get('code').text()).toBe(path)
      await copy.trigger('click')
      await flushPromises()
      expect(clipboard).toHaveBeenCalledWith(path)
      expect(receipt.text()).toContain('已复制下载位置')

      clipboard.mockRejectedValueOnce(new Error('clipboard denied'))
      await copy.trigger('click')
      await flushPromises()
      expect(receipt.text()).toContain('可选中路径后手动复制')

      await link.trigger('click')
      await flushPromises()
      const browserReceipt = wrapper.get('[aria-label="下载回执"]')
      expect(browserReceipt.text()).toContain('在文件夹中显示')
      expect(browserReceipt.find('button').exists()).toBe(false)
    } finally {
      wrapper.unmount()
      fetchTemplate.mockRestore()
      download.mockRestore()
      if (original) Object.defineProperty(navigator, 'clipboard', original)
      else Reflect.deleteProperty(navigator, 'clipboard')
    }
  })

  it('shows Huadeng template rows after import, persists them and explains duplicate or empty uploads', async () => {
    fetchMappingYearMock.mockResolvedValue([])
    const row = { ...SAMPLE_ROWS[0], sourceFactoryId: 'huadeng', source: '尺码表', sizeSpecId: 'demo-size',
      code: 'TEST', name: '示例玩具', customer: '客户甲', gross: '2.35', net: '2', cartons: '8', perCarton: '12 个' }
    importCodeMappingFileMock.mockResolvedValue({ rows: [row], count: 1 })
    const render = () => mount(ShippingCodeMappingPanel, { props: { factoryId: 'huadeng' } })
    let wrapper = render()
    try {
      await flushPromises()
      const search = wrapper.get<HTMLInputElement>('input[type="search"]')
      await search.setValue('OTHER')
      await search.trigger('keydown.enter')
      const upload = wrapper.get<HTMLInputElement>('input[type="file"]')
      const file = new File([], '华登-模板.xlsx')
      Object.defineProperty(upload.element, 'files', { value: [file] })
      const submit = async () => { await upload.trigger('change'); await flushPromises() }
      await submit()
      expect(importCodeMappingFileMock).toHaveBeenCalledWith('huadeng', file)
      expect(search.element.value).toBe('')
      expect(wrapper.get('[role="status"]').text()).toContain('为华登新增 1 条')
      expect(wrapper.get('tbody').text()).toContain('示例玩具')
      expect(wrapper.get('tbody').text()).toContain('客户甲')
      expect(localStorage.getItem('shipping-code-mapping-imported:huaxing')).toBeNull()
      await submit()
      expect(wrapper.text()).toContain('已存在或此前已删除')
      importCodeMappingFileMock.mockResolvedValueOnce({ rows: [], count: 0 })
      await submit()
      expect(wrapper.text()).toContain('第 4 行')
      importCodeMappingFileMock.mockRejectedValueOnce(new Error('没有权限'))
      await submit()
      expect(wrapper.text()).toContain('文件导入失败，没有权限')
      wrapper.unmount()
      wrapper = render()
      await flushPromises()
      expect(wrapper.findAll('tbody tr')).toHaveLength(1)
      expect(wrapper.get('tbody').text()).toContain('示例玩具')
    } finally { wrapper.unmount() }
  })

  it('explains a quota failure and reloads the same workbook after a compact retry', async () => {
    fetchMappingYearMock.mockResolvedValue([])
    const rows = Array.from({ length: 10 }, (_, index) => ({ ...SAMPLE_ROWS[0], code: 'TEST' + index, sourceFactoryId: 'huakang-d' }))
    importCodeMappingFileMock.mockResolvedValue({ rows })
    const write = localStorage.setItem.bind(localStorage)
    let available = 0
    const storage = vi.spyOn(localStorage, 'setItem').mockImplementation((key, value) => {
      if (value.length > available) throw new DOMException('full', 'QuotaExceededError')
      write(key, value)
    })
    const render = () => mount(ShippingCodeMappingPanel, { props: { factoryId: 'huakang-d' } })
    let wrapper = render()
    try {
      await flushPromises()
      const upload = wrapper.get<HTMLInputElement>('input[type="file"]')
      Object.defineProperty(upload.element, 'files', { value: [new File([], '测试.xlsx')] })
      await upload.trigger('change')
      await flushPromises()
      expect(wrapper.text()).toContain('文件导入失败，货号映射未保存，浏览器存储空间不足')
      expect(wrapper.get('tbody').text()).not.toContain('TEST0')
      available = 1500
      await upload.trigger('change')
      await flushPromises()
      expect(wrapper.text()).toContain('新增 10 条货号映射')
      expect(wrapper.get('tbody').text()).toContain('TEST0')
      wrapper.unmount()
      wrapper = render()
      await flushPromises()
      expect(wrapper.findAll('tbody tr')).toHaveLength(10)
    } finally {
      wrapper.unmount()
      storage.mockRestore()
    }
  })

  it('respects existing and deleted template keys from the former size sheet importer', async () => {
    fetchMappingYearMock.mockResolvedValue([])
    const old = { ...SAMPLE_ROWS[0], code: 'KEEP', sizeSpecId: 'original', name: '保留编辑' }
    const key = 'shipping-code-mapping-imported:huadeng'
    localStorage.setItem(key, JSON.stringify([old]))
    localStorage.setItem('shipping-code-mapping-deleted:huadeng', JSON.stringify(['size-spec:deleted']))
    importCodeMappingFileMock.mockResolvedValue({ rows: [
      { ...old, sizeSpecId: 'keep-v2', legacySizeSpecId: 'original', name: '旧内容' },
      { ...old, sizeSpecId: 'removed-v2', legacySizeSpecId: 'deleted', code: 'REMOVED' },
    ] })
    const wrapper = mount(ShippingCodeMappingPanel, { props: { factoryId: 'huadeng' } })
    try {
      await flushPromises()
      const upload = wrapper.get<HTMLInputElement>('input[type="file"]')
      Object.defineProperty(upload.element, 'files', { value: [new File([], '模板.xlsx')] })
      await upload.trigger('change')
      await flushPromises()
      expect(wrapper.text()).toContain('已存在或此前已删除')
      expect(JSON.parse(localStorage.getItem(key)!)).toEqual([old])
      importCodeMappingFileMock.mockResolvedValueOnce({ rows: [
        { ...old, sizeSpecId: 'new-size', legacySizeSpecId: 'original', gross: '9', customer: '另一客户' },
      ] })
      await upload.trigger('change')
      await flushPromises()
      expect(wrapper.text()).toContain('另一客户')
      expect(JSON.parse(localStorage.getItem(key)!)).toEqual([
        expect.objectContaining({ gross: '9', sourceFactoryId: 'huadeng' }), { ...old, sourceFactoryId: 'huadeng' },
      ])
    } finally { wrapper.unmount() }
  })

  it('stops a pending import and keeps rows readable when maintenance is revoked', async () => {
    let resolve!: (value: { rows: CodeRow[] }) => void
    importCodeMappingFileMock.mockReturnValueOnce(new Promise(done => { resolve = done }))
    const wrapper = mount(ShippingCodeMappingPanel, { props: { factoryId: 'huaxing' } })
    try {
      await flushPromises()
      const upload = wrapper.get<HTMLInputElement>('input[type="file"]')
      Object.defineProperty(upload.element, 'files', { value: [new File([], '尺码表.xlsx')] })
      await upload.trigger('change')
      expect(importCodeMappingFileMock).toHaveBeenCalledOnce()
      useAuthStore().$patch({ permissions: ['shipping:read'] })
      resolve({ rows: [{ ...SAMPLE_ROWS[0]!, sizeSpecId: 'late', code: 'LATE' }] })
      await flushPromises()
      expect(localStorage.getItem('shipping-code-mapping-imported:huaxing')).toBeNull()
      const row = wrapper.get('tbody tr')
      expect(row.text()).toContain('查看')
      expect(row.find('input,select').exists()).toBe(false)
      expect(row.text()).not.toMatch(/编辑|删除|修改备注|添加备注/)
    } finally {
      wrapper.unmount()
    }
  })

  it('imports carton sizes into the selected factory as distinct packages without replacing shipping records', async () => {
    const firstSize = {
      ...SAMPLE_ROWS[0], sizeSpecId: 'first-size', code: '1019461', name: '样品', source: '尺码表', customer: '示例客户',
      gross: '-', net: '-', date: '', contractNo: '', perCarton: '24 个',
      rawLength: '8.75', rawWidth: '6.5', rawHeight: '8.875', cartonLength: '22.86', cartonWidth: '17.145', cartonHeight: '23.8125',
    }
    const secondSize = { ...firstSize, sizeSpecId: 'second-size', perCarton: '12 个', cartonWidth: '17.2', cartonHeight: '24.2' }
    importCodeMappingFileMock.mockResolvedValue({ rows: [firstSize, secondSize], count: 2 })
    const wrapper = mount(ShippingCodeMappingPanel, { props: { factoryId: 'huaxing' } })
    try {
      await flushPromises()
      const upload = wrapper.get<HTMLInputElement>('input[type="file"]')
      const file = new File([], '尺码表.xlsx')
      Object.defineProperty(upload.element, 'files', { value: [file] })
      await upload.trigger('change')
      await flushPromises()
      expect(importCodeMappingFileMock).toHaveBeenCalledWith('huaxing', file)
      const rows = wrapper.findAll('tbody tr')
      expect(rows).toHaveLength(3)
      expect(rows[0]!.text()).toContain('1.700')
      expect(rows[1]!.text()).toContain('24 个')
      expect(rows[2]!.text()).toContain('12 个')
      expect(rows[1]!.findAll<HTMLInputElement>('input[inputmode="decimal"]').map(input => input.element.value)).toEqual(['8.75', '6.5', '8.875'])
      const firstMetric = wrapper.findAll('thead th').findIndex(cell => cell.text() === '长（cm）')
      expect(rows[1]!.findAll('td').slice(firstMetric, firstMetric + 3).map(cell => cell.text())).toEqual(['22.9', '17.1', '23.8'])

      const length = rows[2]!.get<HTMLInputElement>('input[inputmode="decimal"]')
      await length.setValue('9')
      await length.trigger('blur')
      const edited = JSON.parse(localStorage.getItem('shipping-code-mapping-imported:huaxing')!)[1]
      expect(edited).toMatchObject({ cartonWidth: '17.2', cartonHeight: '24.2', volume: ((9.25 * 2.54 * 17.2 * 24.2) / 1_000_000).toFixed(6) })

      await upload.trigger('change')
      await flushPromises()
      expect(JSON.parse(localStorage.getItem('shipping-code-mapping-imported:huaxing')!)).toHaveLength(2)
      expect(localStorage.getItem('shipping-code-mapping-imported:huadeng')).toBeNull()
    } finally {
      wrapper.unmount()
    }
  })

  it('keeps Huaxing schedule carton counts distinct and exports the original outer dimensions', async () => {
    const sizes = [
      { cartons: '4', cartonHeight: '53', gross: '3.85', net: '3.24', volume: '0.064713' },
      { cartons: '6', cartonHeight: '79', gross: '5.61', net: '4.83', volume: '0.096459' },
    ].map(size => ({
      ...size, code: '99011', sizeSpecId: 'spec-' + size.cartons, customer: '银辉', source: '尺码表',
      cartonLength: '37', cartonWidth: '33', rawLength: '', rawWidth: '', rawHeight: '',
      perCarton: '-', name: '-', category: '-', note: '-', status: '已同步', tone: 'blue',
    }))
    fetchMappingYearMock.mockResolvedValue([])
    importCodeMappingFileMock.mockResolvedValue({ rows: sizes, count: 2 })
    const wrapper = mount(ShippingCodeMappingPanel, { props: { factoryId: 'huaxing' } })
    try {
      await flushPromises()
      const upload = wrapper.get<HTMLInputElement>('input[type="file"]')
      Object.defineProperty(upload.element, 'files', { value: [new File([], '2026-银辉排期2026-1-2.xlsx')] })
      for (let i = 0; i < 2; i++) {
        await upload.trigger('change')
        await flushPromises()
      }
      const columns = wrapper.findAll('thead th').map(cell => cell.text())
      const selected = ['备案货号', '箱数', '数量', '长（cm）', '宽（cm）', '高（cm）', '每箱毛重（kg）', '每箱净重（kg）']
      expect(wrapper.findAll('tbody tr').map(row => {
        const cells = row.findAll('td')
        return selected.map(name => cells[columns.indexOf(name)]!.text())
      })).toEqual([
        ['99011', '4', '-', '37.0', '33.0', '53.0', '3.85', '3.24'],
        ['99011', '6', '-', '37.0', '33.0', '79.0', '5.61', '4.83'],
      ])
      expect(localStorage.getItem('shipping-code-mapping-imported:huakang-a')).toBeNull()
      const stored = JSON.parse(localStorage.getItem('shipping-code-mapping-imported:huaxing')!)
      const { createCodeMappingWorkbook } = await import('../shippingCodeMappingWorkbook')
      const template = readFileSync('src/features/shipping-management/assets/code-mapping-template.xlsx')
      const { xml } = await readExportWorkbook(createCodeMappingWorkbook(template, stored))
      const value = (ref: string) => xml.querySelector('c[r="' + ref + '"] v')?.textContent
      expect([value('B4'), value('B5'), value('C4'), value('C5')]).toEqual(['4', '6', undefined, undefined])
      expect(Number(value('M4'))).toBeCloseTo(53, 9)
      expect(Number(value('M5'))).toBeCloseTo(79, 9)
      expect(Number(value('N4'))).toBeCloseTo(0.064713, 9)
      expect(Number(value('N5'))).toBeCloseTo(0.096459, 9)
    } finally {
      wrapper.unmount()
    }
  })

  it('shares inch values with the edit dialog and displays converted dimensions after the customer', async () => {
    const wrapper = mount(ShippingCodeMappingPanel, { props: { factoryId: 'huaxing' } })
    try {
      await flushPromises()
      const toolbar = wrapper.findAll('button').map(button => button.text())
      expect(toolbar).not.toContain('导出')
      expect(toolbar).not.toContain('重置')
      const template = wrapper.get('a[download="货号映射管理-空白计算模板.xlsx"]')
      expect(template.text()).toBe('下载模板')
      expect(template.attributes('href')).toMatch(/code-mapping-template\.xlsx$/)
      const headers = wrapper.findAll('thead th').map(th => th.text())
      expect(headers.slice(headers.indexOf('数量') + 1, headers.indexOf('产品名称'))).toEqual(['L', 'W', 'H'])
      const firstDimensionColumn = headers.indexOf('客户') + 1
      const volumeColumn = headers.indexOf('CBM / 体积')
      expect(headers.slice(firstDimensionColumn, volumeColumn)).toEqual(['长（cm）', '宽（cm）', '高（cm）'])
      const displayedDimensions = () => wrapper.get('tbody tr').findAll('td').slice(firstDimensionColumn, volumeColumn + 2).map(cell => cell.text())
      expect(displayedDimensions().slice(0, 3)).toEqual(['—', '—', '—'])
      expect(wrapper.get('tbody tr').findAll('td').slice(-2).map(cell => cell.get('button').text())).toEqual(['修改备注', '删除'])

      const dimensions = wrapper.get('tbody tr').findAll<HTMLInputElement>('input[inputmode="decimal"]')
      await dimensions[0]!.setValue('-5')
      await dimensions[0]!.trigger('blur')
      expect(dimensions[0]!.element.value).toBe('')
      await dimensions[0]!.setValue('17')
      await dimensions[0]!.trigger('blur')
      await flushPromises()
      expect(displayedDimensions().slice(0, 4)).toEqual(['43.8', '—', '—', '60.048'])
      await dimensions[1]!.setValue('8.375')
      await dimensions[1]!.trigger('blur')
      await dimensions[2]!.setValue('7.75')
      await dimensions[2]!.trigger('blur')
      expect(displayedDimensions()).toEqual(['43.8', '21.9', '21.0', '0.020', '0.711'])
      expect(wrapper.findAll('tbody tr')).toHaveLength(1)
      const saved = JSON.parse(localStorage.getItem('shipping-code-mapping-imported:huaxing')!)
      expect(saved).toEqual([expect.objectContaining({ rawLength: '17', rawWidth: '8.375', rawHeight: '7.75', cartonLength: '43.8', cartonWidth: '21.9', cartonHeight: '21.0', volume: '0.020114', cuft: '0.711', overridesSource: true })])

      await wrapper.findAll('button').find(button => button.text() === '编辑')!.trigger('click')
      const dialog = wrapper.get('[aria-label="编辑货号映射"]')
      const dialogDimensions = dialog.findAll<HTMLInputElement>('input[inputmode="decimal"]')
      expect(dialogDimensions.map(input => input.element.value)).toEqual(['17', '8.375', '7.75'])
      await dialogDimensions[0]!.setValue('18')
      expect(dialog.text()).toContain('长 46.4 cm')
      await dialog.findAll('button').find(button => button.text() === '保存')!.trigger('click')
      await flushPromises()
      expect(dimensions[0]!.element.value).toBe('18')
      await dimensions[2]!.setValue('')
      await dimensions[2]!.trigger('blur')
      expect(displayedDimensions()).toEqual(['46.4', '21.9', '—', '-', '-'])
      expect(JSON.parse(localStorage.getItem('shipping-code-mapping-imported:huaxing')!)[0]).toMatchObject({ cartonHeight: '', rawHeight: '' })
    } finally {
      wrapper.unmount()
    }
  })

  it('edits a mapping row and keeps the updated values in the table', async () => {
    fetchMappingYearMock.mockResolvedValueOnce([{ ...SAMPLE_ROWS[0], cartonLength: '17', cartonWidth: '8.375', cartonHeight: '7.75' }])
    const wrapper = mount(ShippingCodeMappingPanel, { props: { factoryId: 'huadeng' }, global: { stubs: { teleport: true } } })
    try {
      await flushPromises()
      const edit = wrapper.findAll('button').find(button => button.text() === '编辑')
      expect(edit).toBeDefined()
      await edit!.trigger('click')
      const dialog = wrapper.get('[role="dialog"][aria-label="编辑货号映射"]')
      const inches = dialog.findAll<HTMLInputElement>('input[inputmode="decimal"]')
      expect(inches.map(input => input.element.value)).toEqual(['6.443', '3.047', '2.551'])
      expect(dialog.text()).toContain('长 17 cm')
      const inputs = dialog.findAll('input')
      await inputs[0]!.setValue('1019462')
      await inputs[6]!.setValue('2.000')
      await dialog.findAll('button').find(button => button.text() === '保存')!.trigger('click')
      await flushPromises()
      expect(wrapper.find('[aria-label="编辑货号映射"]').exists()).toBe(false)
      expect(wrapper.text()).toContain('1019462')
      expect(wrapper.text()).toContain('2.000')
      expect(wrapper.text()).toContain('60.048')
      expect(wrapper.get<HTMLInputElement>('input[aria-label="1019462 L（inch）"]').element.value).toBe('6.443')
      expect(JSON.parse(localStorage.getItem('shipping-code-mapping-imported:huadeng')!)[0]).toMatchObject({ cartonLength: '17', cartonWidth: '8.375', cartonHeight: '7.75' })
    } finally {
      wrapper.unmount()
    }
  })

  it('shows the selected registration as a table without guessing a source workbook', async () => {
    const wrapper = mount(ShippingCodeMappingPanel, { props: { factoryId: 'huaxing' }, global: { stubs: { teleport: true } } })
    try {
      await flushPromises()
      const headers = wrapper.findAll('thead th').map(th => th.text())
      expect(headers).toEqual(expect.arrayContaining(['备案货号', '客户', '表格', '操作']))
      expect(headers).not.toContain('日期')
      expect(headers).not.toContain('合同号')
      expect(wrapper.get('tbody tr td:nth-last-child(2) button').text()).toBe('修改备注')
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

  it.each([false, true])('preserves a dimensions-only edit on a registration row with a duplicate import: %s', async (duplicateImport) => {
    const props = { factoryId: 'huaxing' }
    fetchMappingYearMock.mockResolvedValueOnce([{ ...SAMPLE_ROWS[0], volume: undefined }])
    if (duplicateImport) {
      localStorage.setItem('shipping-code-mapping-imported:huaxing', JSON.stringify(SAMPLE_ROWS))
    }
    const wrapper = mount(ShippingCodeMappingPanel, { props })
    try {
      await flushPromises()
      const dimensions = () => wrapper.get('tbody tr').findAll<HTMLInputElement>('input[inputmode="decimal"]').map(input => input.element.value)
      expect(dimensions()).toEqual(['', '', ''])
      await wrapper.findAll('button').find(button => button.text() === '编辑')!.trigger('click')
      const dialog = wrapper.get('[aria-label="编辑货号映射"]')
      const [length, width] = dialog.findAll('input[inputmode="decimal"]')
      await length!.setValue('42.5')
      await width!.setValue('31')
      await dialog.findAll('button').find(button => button.text() === '保存')!.trigger('click')
      await flushPromises()
      expect(wrapper.findAll('tbody tr')).toHaveLength(1)
      expect(dimensions()).toEqual(['42.5', '31', ''])
      expect(wrapper.get('tbody tr').text()).toContain('108.6')
      expect(wrapper.get('tbody tr').text()).toContain('79.4')
    } finally {
      wrapper.unmount()
    }
    const reloaded = mount(ShippingCodeMappingPanel, { props })
    try {
      await flushPromises()
      expect(reloaded.findAll('tbody tr')).toHaveLength(1)
      expect(reloaded.get<HTMLInputElement>('input[aria-label="1019461 L（inch）"]').element.value).toBe('42.5')
      expect(reloaded.get('tbody tr').text()).toContain('108.6')
    } finally {
      reloaded.unmount()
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

  it('removes extra logistics columns and keeps the core mapping fields', async () => {
    const wrapper = mount(ShippingCodeMappingPanel, {
      props: { factoryId: 'huaxing' },
    })

    await flushPromises()

    const headers = wrapper.findAll('thead th').map((th) => th.text().trim())
    expect(headers).not.toContain('备注（柜单）')
    expect(headers).toContain('备案货号')
    for (const removed of ['日期', '合同号', '柜型/T车', '运输公司', '车牌号', '车次', '柜型', '柜号', '封条号', '港口', '状态']) {
      expect(headers).not.toContain(removed)
    }

    const rowText = wrapper.find('tbody tr').text()
    expect(rowText).toContain('1019461')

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
      await flushPromises()
      expect(wrapper.get('[aria-label="新增货号映射"] input').element).toHaveProperty('value', 'UNSAVED')
      expect(wrapper.get('tbody').text()).not.toContain('UNSAVED')
      expect(wrapper.emitted('notify')?.at(-1)?.[0]).toContain('华兴的货号映射保存失败')
    } finally {
      wrapper.unmount()
      vi.unstubAllGlobals()
    }
  })
})
