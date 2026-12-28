import { DOMWrapper, flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, onTestFinished, vi } from 'vitest'
import * as api from '@/api/shippingMail'
import ShippingScheduleImport from '../ShippingScheduleImport.vue'
import ShippingScheduleHistory from '../ShippingScheduleHistory.vue'
import { buildScheduleMapping, initialScheduleChoices, reuseScheduleMapping, scheduleMappingStore } from '../scheduleMappings'

const preview: api.SchedulePreview = {
  sheet: '在排', header_row: 3,
  sheets: [{ name: '在排', reason: '' }, { name: '其他', reason: '' }, { name: '已验货', reason: '非在排页' }],
  columns: [
    { index: 1, letter: 'A', label: '合同号', sample: '000012' },
    { index: 2, letter: 'B', label: '备案编号', sample: '0543' },
    { index: 3, letter: 'C', label: '实发', sample: '212' },
  ],
  suggestions: { contract: 1 },
}
const other = {
  sheet: '其他', header_row: 5, suggestions: { contract: 1, code: 2 },
  columns: preview.columns.map(c => ({ ...c, sample: '新表' + c.sample })),
}
const workbook = { ...preview, others: [other] }
const props = { factoryId: 'huakang-b', factoryLabel: '华康 B', userId: 'picker', disabled: false }
const body = new DOMWrapper(document.body)
function button(label: string) {
  const result = body.findAll('button').find(b => b.text() === label)
  if (!result) throw new Error('缺少按钮 ' + label)
  return result
}

describe('排期文件选表、个人映射、删除', () => {
  beforeEach(() => {
    const data = new Map<string, string>()
    vi.stubGlobal('localStorage', {
      getItem: (key: string) => data.get(key) ?? null,
      setItem: (key: string, value: string) => data.set(key, value),
    })
  })
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('只记录列定义，按账号和厂区隔离，移列按名称复用，缺列和新旧重名列均需重选', () => {
    const mapping = buildScheduleMapping(preview, { contract: 1, code: 2, quantity: 3, remark: 0 })
    const storage = scheduleMappingStore('a', 'huakang-b')
    storage.replace('B', mapping, preview)
    expect(scheduleMappingStore('b', 'huakang-b').list()).toEqual([])
    expect(scheduleMappingStore('a', 'huaxing').list()).toEqual([])
    expect(JSON.stringify(storage.list())).not.toContain('000012')
    expect(mapping.columns.remark).toBeUndefined()
    const moved = { ...preview, columns: preview.columns.slice(0, 2).map(c => ({ ...c, index: 3 - c.index })) }
    expect(reuseScheduleMapping(storage.list()[0]!, moved)).toEqual({ choices: { contract: 2, code: 1 }, missing: ['quantity'] })
    const duplicated = { ...preview, columns: [...preview.columns, { ...preview.columns[2]!, letter: 'D', index: 4 }] }
    expect(reuseScheduleMapping(mapping, duplicated).missing).toEqual(['quantity'])
    storage.replace('B', mapping, duplicated)
    expect(reuseScheduleMapping(storage.list()[0]!, preview).missing).toEqual(['quantity'])
    expect(storage.replace('B')).toEqual([])
  })

  async function openDialog() {
    const wrapper = mount(ShippingScheduleImport, { attachTo: document.body, props })
    onTestFinished(() => wrapper.unmount())
    await wrapper.get('button').trigger('click')
    await flushPromises()
    return wrapper
  }

  async function paste(data: object, target = body.get('[role="dialog"]').element) {
    const event = new Event('paste', { bubbles: true, cancelable: true })
    Object.defineProperty(event, 'clipboardData', { value: data })
    target.dispatchEvent(event)
    await flushPromises()
    return event.defaultPrevented
  }

  it('粘贴工作簿只触发一次预览，确认后才用原文件和所选工作表导入', async () => {
    const read = vi.spyOn(api, 'previewScheduleFile').mockResolvedValue(workbook)
    const write = vi.spyOn(api, 'importFactoryScheduleFile').mockResolvedValue({
      filename: '排期.XLSX', rows: 2, groups: 1, created: 2, updated: 0, changed_rows: 2,
    })
    await openDialog()
    const file = new File(['schedule'], '排期.XLSX')
    const upload = body.get('button[aria-keyshortcuts]')
    expect(upload.text()).toContain('Ctrl+V')
    const data = { files: [file], items: [{ kind: 'file', getAsFile: () => file }] }
    expect(await paste(data, upload.element)).toBe(true)
    expect(read).toHaveBeenCalledExactlyOnceWith('huakang-b', file, '', '', 0, undefined)
    expect(body.text()).toContain(file.name)
    await body.get('#map-code').setValue('2')
    await button('全选').trigger('click')
    expect(await paste({ files: [new File(['other'], '其他.xls')] })).toBe(false)
    expect(await paste({ files: [] }, body.get('input[aria-label="映射名称"]').element)).toBe(false)
    expect(read).toHaveBeenCalledTimes(1)
    expect(write).not.toHaveBeenCalled()
    await button('确认导入 2 张').trigger('click')
    await flushPromises()
    expect(write).toHaveBeenCalledExactlyOnceWith('huakang-b', file, '', [
      expect.objectContaining({ sheet: '在排' }), expect.objectContaining({ sheet: '其他' }),
    ])
  })

  it('拒绝纯文本、多文件、非 Excel 和超限粘贴，允许从剪贴板文件项重试', async () => {
    const read = vi.spyOn(api, 'previewScheduleFile').mockResolvedValue(workbook)
    await openDialog()
    const file = new File(['data'], '车间排期.xlsm')
    const large = new File(['large'], '大文件.xls')
    Object.defineProperty(large, 'size', { value: 20 * 1024 * 1024 + 1 })
    await paste({ files: [], items: [{ kind: 'string' }] })
    expect(body.text()).toContain('未收到 Excel 文件')
    await paste({ files: [file, file] })
    expect(body.text()).toContain('一次只能粘贴一个')
    await paste({ files: [new File(['pdf'], '排期.xlsx.pdf')] })
    expect(body.text()).toContain('请选择或粘贴 Excel 文件')
    await paste({ files: [large] })
    expect(body.text()).toContain('超过 20 MB')
    expect(read).not.toHaveBeenCalled()
    await paste({ items: [{ kind: 'string' }, { kind: 'file', getAsFile: () => file }] })
    expect(read).toHaveBeenCalledExactlyOnceWith('huakang-b', file, '', '', 0, undefined)
    expect(body.text()).not.toContain('超过 20 MB')
    expect(body.text()).toContain('000012')
  })

  it('导入记录、禁用状态与密码框不接管粘贴，读取中的文件不可被第二次粘贴替换', async () => {
    vi.spyOn(api, 'listScheduleImports').mockResolvedValue([])
    let reject!: (reason: unknown) => void
    const read = vi.spyOn(api, 'previewScheduleFile').mockReturnValue(new Promise((_, fail) => { reject = fail }))
    const wrapper = await openDialog()
    const data = { files: [new File(['data'], '排期.xls')] }
    await body.get('[role="dialog"] header').findAll('button').find(b => b.text() === '导入记录')!.trigger('click')
    await flushPromises()
    expect(await paste(data)).toBe(false)
    await button('选表与字段映射').trigger('click')
    await wrapper.setProps({ disabled: true })
    expect(await paste(data)).toBe(false)
    await wrapper.setProps({ disabled: false })
    expect(await paste(data)).toBe(true)
    expect(await paste(data)).toBe(false)
    reject({ isAxiosError: true, response: { data: { detail: { code: 'PASSWORD_REQUIRED' } } } })
    await flushPromises()
    expect(await paste({ files: [] }, body.get('input[type=password]').element)).toBe(false)
    expect(read).toHaveBeenCalledTimes(1)
  })

  async function openWorkbook() {
    const wrapper = await openDialog()
    const input = body.get('input[type=file]')
    const file = new File(['demo'], 'test.xlsx')
    Object.defineProperty(input.element, 'files', { value: [file], configurable: true })
    await input.trigger('change')
    await flushPromises()
    return { wrapper, file, input }
  }

  it('旧版预览只在七列表头明确且误选 SKU 时补齐，手动修改和保存的映射优先', async () => {
    const labels = ['第三方客户名称', 'PO号', '客户\n PO 号', 'SKU', 'ITEM＃', '中文名', 'PO数量\n(pcs)', '外箱装箱数量（pcs）']
    const columns = labels.map((label, i) => ({ label, index: i + 2, letter: String.fromCharCode(66 + i), sample: String(i) }))
    const legacy = { ...preview, columns, suggestions: { code: 5 }, sheets: [preview.sheets[0]!] }
    expect(initialScheduleChoices(legacy, 'huaxing')).toEqual({
      customer: 2, contract: 3, po: 4, code: 6, name: 7, quantity: 8, coefficient: 9,
    })
    expect(initialScheduleChoices(legacy, 'huakang-a')).toEqual(legacy.suggestions)
    for (const page of [
      { ...legacy, issue: '无法读取' }, { ...legacy, suggestions: { contract: 8, code: 5 } },
      { ...legacy, columns: columns.slice(0, -1) },
      { ...legacy, columns: [...columns, { ...columns[4]!, index: 10, label: 'ITEM#' }] },
    ]) expect(initialScheduleChoices(page, 'huaxing')).toEqual(page.suggestions)
    vi.spyOn(api, 'previewScheduleFile').mockResolvedValue(legacy)
    await openWorkbook()
    expect(body.get('#map-code').attributes('title')).toBe('ITEM＃')
    await body.get('#map-code').setValue('5')
    await body.get('input[aria-label="映射名称"]').setValue('保留 SKU')
    await button('保存映射').trigger('click')
    await body.get('#schedule-mapping').setValue('')
    await flushPromises()
    expect(body.get('#map-code').attributes('title')).toBe('ITEM＃')
    await body.get('#schedule-mapping').setValue('保留 SKU')
    await flushPromises()
    expect(body.get('#map-code').attributes('title')).toBe('SKU')
  })

  it('当前工作表切换时按原文显示同一列的不同表头和样例，保存映射不改写原文', async () => {
    function page(sheet: string, labels: string[]) {
      return {
        sheet, header_row: 3, suggestions: { contract: 4, code: 7, name: 8, quantity: 9 },
        columns: ['D', 'F', 'G', 'H', 'I'].map((letter, i) => ({
          letter, index: letter.charCodeAt(0) - 64, label: labels[i]!, sample: sheet + letter,
        })),
      }
    }
    const first = page('15749嘻哈系列', ['PO号', 'SKU', 'ITEM#', '中文名', 'PO数量\n(pcs)'])
    const next = page('15784 辣妹系列', ['正单合同号', 'SKU', '产品货号', '产品名称', 'PO数量'])
    vi.spyOn(api, 'previewScheduleFile').mockResolvedValue({
      ...first, others: [next], sheets: [first, next].map(p => ({ name: p.sheet, reason: '' })),
    })
    await openWorkbook()
    const original = (key: string) => body.get('#map-' + key).attributes('title')
    expect(['contract', 'code', 'name', 'quantity'].map(original)).toEqual(['PO号', 'ITEM#', '中文名', 'PO数量\n(pcs)'])
    expect(body.get('#map-code').element.closest('div')?.textContent).toContain(first.sheet + 'G')
    await button(next.sheet).trigger('click')
    expect(['contract', 'code', 'name'].map(original)).toEqual(['正单合同号', '产品货号', '产品名称'])
    expect(body.get('#map-code').element.closest('div')?.textContent).toContain(next.sheet + 'G')
    await body.get('select[aria-label="当前预览"]').setValue(first.sheet)
    expect(original('code')).toBe('ITEM#')
    await body.get('input[aria-label="映射名称"]').setValue('两种表头')
    await button('保存映射').trigger('click')
    const rule = scheduleMappingStore('picker', 'huakang-b').list()[0]!
    expect(rule.columns.quantity?.label).toBe('PO数量\n(pcs)')
    expect(rule.additional?.[0]?.columns.code?.label).toBe('产品货号')
  })

  it('单独选择另一张表时仍按原格式导入，保存和删除映射不触发写入', async () => {
    const read = vi.spyOn(api, 'previewScheduleFile').mockResolvedValue(workbook)
    const write = vi.spyOn(api, 'importFactoryScheduleFile').mockResolvedValue({
      filename: 'test.xlsx', rows: 1, groups: 1, created: 1, updated: 0, changed_rows: 1,
    })
    const { wrapper, file } = await openWorkbook()
    expect(body.text()).toContain('000012')
    expect(button('确认导入').attributes('disabled')).toBeDefined()
    expect(button('已验货（非在排页）').attributes('disabled')).toBeDefined()
    await button('清空选择').trigger('click')
    expect(button('确认导入').attributes('disabled')).toBeDefined()
    expect(body.find('#map-code').exists()).toBe(false)
    await button('其他').trigger('click')
    expect(read).toHaveBeenCalledTimes(1)
    expect(body.text()).toContain('新表000012')
    await body.get('input[aria-label="映射名称"]').setValue('测试映射')
    await button('保存映射').trigger('click')
    expect(scheduleMappingStore('picker', 'huakang-b').list()[0]?.sheet).toBe('其他')
    await button('删除映射').trigger('click')
    await button('确认删除映射').trigger('click')
    expect(scheduleMappingStore('picker', 'huakang-b').list()).toEqual([])
    expect(write).not.toHaveBeenCalled()
    await button('确认导入').trigger('click')
    await flushPromises()
    expect(write).toHaveBeenCalledWith('huakang-b', file, '', {
      sheet: '其他', header_row: 5, columns: { contract: { index: 1, label: '合同号' }, code: { index: 2, label: '备案编号' } },
    })
    expect(wrapper.emitted('imported')).toHaveLength(1)
  })

  it('多选独立核对表头和列，切换或再勾选不丢改动，只提交一次且排除不可用页', async () => {
    const read = vi.spyOn(api, 'previewScheduleFile').mockResolvedValue(workbook)
    const write = vi.spyOn(api, 'importFactoryScheduleFile').mockResolvedValue({
      filename: 'book.xlsx', rows: 2, groups: 1, created: 1, updated: 0, sheet_count: 2,
    })
    const { wrapper, file } = await openWorkbook()
    await button('其他').trigger('click')
    expect(button('确认导入 2 张').attributes('disabled')).toBeDefined()
    expect(body.text()).toContain('新表000012')
    await body.get('#map-quantity').setValue('3')
    await button('1 张待核对').trigger('click')
    expect(body.text()).not.toContain('新表000012')
    await body.get('#map-code').setValue('2')
    await button('其他').trigger('click')
    expect(button('在排').attributes('aria-pressed')).toBe('true')
    expect(button('其他').attributes('aria-pressed')).toBe('false')
    await button('全选').trigger('click')
    await body.get('select[aria-label="当前预览"]').setValue('其他')
    expect((body.get('#map-quantity').element as HTMLSelectElement).value).toBe('3')
    expect(read).toHaveBeenCalledTimes(1)
    expect(button('确认导入 2 张').attributes('disabled')).toBeUndefined()
    await button('确认导入 2 张').trigger('click')
    await flushPromises()
    expect(write).toHaveBeenCalledTimes(1)
    expect(write).toHaveBeenCalledWith('huakang-b', file, '', [
      buildScheduleMapping(preview, { contract: 1, code: 2 }),
      buildScheduleMapping(other, { contract: 1, code: 2, quantity: 3 }),
    ])
    expect(wrapper.emitted('imported')).toHaveLength(1)
  })

  it('专用页缺必要表头时拦截整批，取消该页后保留其他页的选择', async () => {
    vi.spyOn(api, 'previewScheduleFile').mockResolvedValue({
      ...workbook, others: [{ ...other, issue: '请核对总箱数表头。' }],
    })
    await openWorkbook()
    await body.get('#map-code').setValue('2')
    await button('其他').trigger('click')
    expect(body.text()).toContain('请核对总箱数表头。')
    expect(button('确认导入 2 张').attributes('disabled')).toBeDefined()
    await button('其他待核对').trigger('click')
    expect(button('确认导入').attributes('disabled')).toBeUndefined()
  })

  it('保存多表映射只存表头和列，复用后逐表核对，缺工作表时不静默少导', async () => {
    const read = vi.spyOn(api, 'previewScheduleFile').mockResolvedValue(workbook)
    const { file, input } = await openWorkbook()
    await body.get('#map-code').setValue('2')
    await button('全选').trigger('click')
    await body.get('input[aria-label="映射名称"]').setValue('两组')
    await button('保存映射').trigger('click')
    const saved = scheduleMappingStore('picker', 'huakang-b').list()
    expect(saved[0]?.additional?.[0]?.sheet).toBe('其他')
    expect(JSON.stringify(saved)).not.toContain('新表')
    await button('清空选择').trigger('click')
    await input.trigger('change')
    await flushPromises()
    expect(read).toHaveBeenLastCalledWith('huakang-b', file, '', '', 0, { 在排: 3, 其他: 5 })
    expect(button('确认导入 2 张').attributes('disabled')).toBeUndefined()
    read.mockResolvedValueOnce({ ...preview, sheets: preview.sheets.slice(0, 1) })
    await input.trigger('change')
    await flushPromises()
    expect(body.text()).toContain('「其他」不可用')
    expect(button('确认导入').attributes('disabled')).toBeDefined()
  })

  it('单表更换表头失败、响应不符均不能导入旧值，重读和更换文件时隔离异步结果', async () => {
    let finish!: (data: api.SchedulePreview) => void
    const delayed = new Promise<api.SchedulePreview>(resolve => { finish = resolve })
    const read = vi.spyOn(api, 'previewScheduleFile').mockResolvedValueOnce(workbook)
      .mockRejectedValueOnce(new Error('读取失败')).mockResolvedValueOnce(preview)
      .mockResolvedValueOnce({ ...preview, ...other, header_row: 6 }).mockReturnValueOnce(delayed).mockResolvedValueOnce(workbook)
    const { file, input } = await openWorkbook()
    await body.get('#map-code').setValue('2')
    await button('其他').trigger('click')
    await body.get('input[type=number]').setValue(6)
    await flushPromises()
    expect(button('确认导入 2 张').attributes('disabled')).toBeDefined()
    await button('重新读取').trigger('click')
    await flushPromises()
    expect(read).toHaveBeenLastCalledWith('huakang-b', file, '', '其他', 6, undefined)
    expect(body.text()).toContain('工作表与选择不一致')
    expect(button('确认导入 2 张').attributes('disabled')).toBeDefined()
    await button('重新读取').trigger('click')
    await flushPromises()
    expect(button('确认导入 2 张').attributes('disabled')).toBeUndefined()
    await body.get('input[type=number]').setValue(7)
    await input.trigger('change')
    await flushPromises()
    finish({ ...preview, ...other, header_row: 7 })
    await flushPromises()
    expect(body.text()).not.toContain('新表000012')
    expect(button('确认导入').attributes('disabled')).toBeDefined()
  })
  it('整批排除受保护的记录，筛选清除旧勾选，删除前确认，旧记录不能按日期整批删', async () => {
    const batch = {
      id: 'new', filename: 'report.xlsx', at: '2026-12-19', rows: ['A', 'B', 'C'].map((code, i) => ({
        code, token: code + '-v1', protected: i === 1 ? '已有单据' : '', sheet: '排货', row: i + 1,
        customer: '', po: '', contract: '001', name: '', date: '', quantity: 10,
      })),
    }
    vi.spyOn(api, 'listScheduleImports').mockResolvedValue([batch, { ...batch, id: 'legacy-2026-12-19' }])
    const remove = vi.spyOn(api, 'deleteScheduleRows').mockResolvedValue({ deleted: 1 })
    const wrapper = mount(ShippingScheduleHistory, { attachTo: document.body, props: { factoryId: props.factoryId, factoryLabel: props.factoryLabel } })
    onTestFinished(() => wrapper.unmount())
    await flushPromises()
    expect(body.get('input[aria-label="选择 001 B 2"]').attributes('disabled')).toBeDefined()
    await button('删除整批').trigger('click')
    expect(body.text()).toContain('2 条')
    await button('取消').trigger('click')
    await body.get('input[aria-label="选择 001 A 1"]').setValue(true)
    await body.get('input[type=search]').setValue('C')
    expect(button('删除所选').attributes('disabled')).toBeDefined()
    expect(body.text()).not.toContain('删除整批')
    await body.get('input[aria-label="选中所有匹配的可删明细"]').setValue(true)
    await button('删除所选').trigger('click')
    expect(remove).not.toHaveBeenCalled()
    await button('确认删除').trigger('click')
    await flushPromises()
    expect(remove).toHaveBeenCalledWith('huakang-b', 'new', ['C-v1'])
    await body.get('select').setValue('legacy-2026-12-19')
    expect(body.text()).not.toContain('删除整批')
    expect(body.text()).toContain('旧记录按创建日期')
  })
})
