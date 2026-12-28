import { DOMWrapper, flushPromises, mount } from '@vue/test-utils'
import { reactive } from 'vue'
import { afterEach, describe, expect, it, onTestFinished, vi } from 'vitest'
import { http } from '@/lib/http'
import * as api from '@/api/shippingMail'
import * as mappings from '../shipmentWeightMappings'
import ShippingContractMailSo from '../ShippingContractMailSo.vue'
import { createContractMailSo, sameMailContract } from '../contractMailSo'

afterEach(() => vi.restoreAllMocks())

const mail = (contract_no: string, so_number: string): api.ShippingMailSoCandidate => ({
  id: so_number, batch_id: 'batch', contract_no, so_number, created_at: '2026-11-20T12:00:00',
  subject: '订舱 ' + so_number, source: 'imap', received_at: '', status: 'pending', filename: 'notice.eml',
})
function mountPicker(contract = '001-A') {
  const lines = reactive([{ contract, so: 'old' }, { contract: 'B', so: 'B' }, { contract: ' 001-a ', so: 'old' }])
  const state = createContractMailSo(() => lines)
  const wrapper = mount(ShippingContractMailSo, {
    attachTo: document.body,
    props: {
      factoryId: 'huaxing', lines,
      onApplyMany: state.applyMany,
    },
  })
  onTestFinished(() => wrapper.unmount())
  const body = new DOMWrapper(document.body)
  const button = (name: string) => body.findAll('button').find(b => b.text() === name)!
  const location = () => body.get<HTMLSelectElement>('select[aria-label="导入位置"]')
  const open = async (row = 1) => {
    await button('选邮件').trigger('click')
    await flushPromises()
    if (row) await location().setValue(String(row))
  }
  return { wrapper, lines, body, open, button, location }
}

describe('按合同选择邮件 SO', () => {
  it('从合计栏打开时优先空行，指定其他行后保留勾选并按指定合同更新 SO', async () => {
    vi.spyOn(api, 'listShippingMailSoCandidates').mockResolvedValue([mail('001-A', 'A1'), mail('B', 'B1')])
    const { lines, open, body, location, button } = mountPicker()
    lines.push({ contract: '', so: '' })
    await open(0)
    expect(location().element.value).toBe('4')
    await body.findAll('input[name=mail-so]')[1]!.setValue(true)
    await location().setValue('2')
    expect(body.get<HTMLInputElement>('input[name=mail-so]').element.checked).toBe(true)
    expect(body.get('input[name=mail-so]').element.closest('label')?.textContent).toContain('同合同')
    await button('仅导入 SO').trigger('click')
    expect(lines.map(item => item.so)).toEqual(['old', 'B1', 'old', ''])
  })

  it('没有空行时默认追加，取消预览不创建空行，确认后才提交末尾位置', async () => {
    const candidate = mail('C', 'SO3')
    vi.spyOn(api, 'listShippingMailSoCandidates').mockResolvedValue([candidate])
    vi.spyOn(api, 'getShippingMailCargo').mockResolvedValue({ ...candidate, sourceFactoryId: 'huaxing', items: [], fields: {} })
    vi.spyOn(api, 'getMailScheduleCandidates').mockResolvedValue([])
    const { wrapper, lines, open, body, location, button } = mountPicker()
    await open(0)
    expect(location().element.value).toBe('0')
    await body.get('input[name=mail-so]').setValue(true)
    await button('预览明细').trigger('click')
    await flushPromises()
    expect(body.text()).toContain('在表尾新增 1 行')
    await button('返回选邮件').trigger('click')
    expect(lines).toHaveLength(3)
    expect(wrapper.emitted('import-lines')).toBeUndefined()
    await button('预览明细').trigger('click')
    await flushPromises()
    await button('确认导入 1 行').trigger('click')
    expect(wrapper.emitted('import-lines')).toMatchObject([[{ targetIndex: 3, replaceCount: 0, lines: [{ contract: 'C', so: 'SO3' }] }]])
  })

  it('只请求当前厂区的候选，拒绝错厂响应', async () => {
    const signal = new AbortController().signal
    const get = vi.spyOn(http, 'get').mockResolvedValueOnce({ data: { sourceFactoryId: 'huadeng', rows: [mail('A','B')] } })
    await expect(api.listShippingMailSoCandidates('huaxing', signal)).rejects.toThrow('厂区')
    expect(get).toHaveBeenCalledWith('/shipping/mail/so-candidates', { params: { factory_id: 'huaxing' }, signal })
  })

  it('同合同优先，选中待确认邮件后要按导入才会写入同合同的非连续行', async () => {
    const load = vi.spyOn(api, 'listShippingMailSoCandidates').mockResolvedValue([
      { ...mail('001-A/1', 'wrong'), status: 'confirmed' }, mail('001-a', '000/9'), mail('001-a', ''),
    ])
    const { wrapper, lines, body, open, button } = mountPicker()
    expect(load).not.toHaveBeenCalled()
    await open()
    expect(load).toHaveBeenCalledWith('huaxing', expect.any(AbortSignal))
    const dialog = body.get('[role="dialog"]')
    expect(dialog.text()).toContain('共 2 行')
    const boxes = dialog.findAll('input[name=mail-so]')
    expect(boxes).toHaveLength(2)
    expect(boxes[0]!.element.closest('label')?.textContent).toContain('000/9')
    expect(boxes[0]!.element.closest('label')?.textContent).toContain('待确认')
    await boxes[0]!.setValue(true)
    expect(wrapper.emitted('apply-many')).toBeUndefined()
    expect(lines[0]!.so).toBe('old')
    await button('仅导入 SO').trigger('click')
    expect(wrapper.emitted('apply-many')).toEqual([[[{ contract: '001-A', so: '000/9' }]]])
    expect(lines.map(l => l.so)).toEqual(['000/9', 'B', '000/9'])
    expect(body.find('[role="dialog"]').exists()).toBe(false)
  })

  it('可搜索本厂其他合同，显示不匹配提示，搜索和翻页保留勾选，取消后重开清空', async () => {
    vi.spyOn(api, 'listShippingMailSoCandidates').mockResolvedValue([
      ...Array.from({ length: 23 }, (_, i) => mail('B', 'BN' + i)), { ...mail('', 'OTHER'), filename: 'picked.pdf' },
    ])
    const { open, body, button, wrapper } = mountPicker()
    await open()
    await body.get('input[name=mail-so]').setValue(true)
    expect(body.text()).toContain('与当前合同不同')
    await button('下一页').trigger('click')
    expect(button('仅导入 SO').attributes('disabled')).toBeUndefined()
    expect(body.text()).toContain('只看已选 (1)')
    await body.get('input[type=search]').setValue('picked.pdf')
    await body.get('input[name=mail-so]').setValue(true)
    expect(body.text()).toContain('只看已选 (2)')
    expect(button('仅导入 SO').attributes('disabled')).toBeDefined()
    await button('只看已选 (2)').trigger('click')
    expect(body.findAll('input[name=mail-so]')).toHaveLength(2)
    await body.get('input[name=mail-so]').setValue(false)
    expect(body.get<HTMLInputElement>('input[name=mail-so]').element.checked).toBe(true)
    expect(body.text()).toContain('未识别到合同号')
    await button('取消').trigger('click')
    expect(wrapper.emitted('apply-many')).toBeUndefined()
    await open()
    await body.get('input[type=search]').setValue('bn21')
    await body.get('input[name=mail-so]').setValue(true)
    await button('仅导入 SO').trigger('click')
    expect(wrapper.emitted('apply-many')).toEqual([[[{ contract: '001-A', so: 'BN21' }]]])
  })

  it('可全选本页、跨页追加、取消本页、查看已选和清空', async () => {
    vi.spyOn(api, 'listShippingMailSoCandidates').mockResolvedValue(
      Array.from({ length: 22 }, (_, i) => mail('C' + i, 'so' + i)))
    const { open, body, button, wrapper } = mountPicker()
    await open()
    const all = () => body.get<HTMLInputElement>('input[aria-label="全选本页"]')
    await all().setValue(true)
    expect(body.text()).toContain('只看已选 (20)')
    await button('下一页').trigger('click')
    expect(all().element.checked).toBe(false)
    await body.get('input[name=mail-so]').setValue(true)
    expect(all().element.indeterminate).toBe(true)
    await button('上一页').trigger('click')
    expect(all().element.checked).toBe(true)
    await button('只看已选 (21)').trigger('click')
    await all().setValue(false)
    expect(all().element.checked).toBe(true)
    expect(body.text()).toContain('显示全部 (1)')
    expect(body.findAll('input[name=mail-so]')).toHaveLength(1)
    expect(body.get('input[name=mail-so]').element.closest('label')?.textContent).toContain('so20')
    await button('清空选择').trigger('click')
    expect(button('预览明细').attributes('disabled')).toBeDefined()
    expect(wrapper.emitted('apply-many')).toBeUndefined()
  })

  it('多选仅导入 SO 须每个合同都有对应行，禁止同合同勾选不同 SO', async () => {
    vi.spyOn(api, 'listShippingMailSoCandidates').mockResolvedValue([
      mail('001-A', 'A1'), mail('００１-a', 'A2'), mail('B', 'B1'), mail('缺行', 'C1'),
    ])
    const { open, body, button, wrapper } = mountPicker()
    await open()
    const boxes = body.findAll('input[name=mail-so]')
    await boxes[0]!.setValue(true)
    await boxes[1]!.setValue(true)
    expect(body.get('[role=alert]').text()).toContain('不同 SO')
    expect(button('预览明细').attributes('disabled')).toBeDefined()
    expect(button('仅导入 SO').attributes('disabled')).toBeDefined()
    await boxes[1]!.setValue(false)
    await boxes[2]!.setValue(true)
    await boxes[3]!.setValue(true)
    expect(button('仅导入 SO').attributes('disabled')).toBeDefined()
    await boxes[3]!.setValue(false)
    await button('仅导入 SO').trigger('click')
    expect(wrapper.emitted('apply-many')).toEqual([[[{ contract: '001-A', so: 'A1' }, { contract: 'B', so: 'B1' }]]])
    expect(wrapper.emitted('apply-many')).toHaveLength(1)
  })

  it('多选任一失败不写入，可重试后按勾选顺序合并预览，保留每个合同的 SO', async () => {
    const mails = [mail('001-A', 'SO1'), mail('B', 'SO2')]
    vi.spyOn(api, 'listShippingMailSoCandidates').mockResolvedValue(mails)
    let success = false
    vi.spyOn(api, 'getShippingMailCargo').mockImplementation(async (factory, candidate) => {
      if (!success && candidate.so_number === 'SO1') throw new Error('附件不可用')
      return { ...candidate, sourceFactoryId: factory, fields: {}, items: candidate.so_number === 'SO1'
        ? [{ product_code: 'A1' }, { product_code: 'A2' }] : [{ product_code: 'B1' }] }
    })
    vi.spyOn(api, 'getMailScheduleCandidates').mockResolvedValue([])
    const catalog = vi.spyOn(mappings, 'loadWeightCatalog').mockResolvedValue({ byCode: new Map(), incomplete: false })
    const { open, body, button, wrapper } = mountPicker()
    await open()
    const boxes = body.findAll('input[name=mail-so]')
    await boxes[1]!.setValue(true)
    await boxes[0]!.setValue(true)
    const preview = async () => { await button('预览明细').trigger('click'); await flushPromises() }
    await preview()
    expect(body.get('[role=alert]').text()).toContain('SO1')
    expect(wrapper.emitted('import-lines')).toBeUndefined()
    expect(body.find('table').exists()).toBe(false)
    success = true
    await preview()
    expect(catalog).toHaveBeenCalledTimes(1)
    const rows = body.findAll('tbody tr')
    expect(rows.map(r => r.findAll('th, td').slice(0, 3).map(c => c.text()))).toEqual([
      ['B', 'SO2', 'B1'], ['001-A', 'SO1', 'A1'], ['001-A', 'SO1', 'A2'],
    ])
    expect(body.text()).toContain('另有 2 行同合同明细只更新 SO')
    await button('返回选邮件').trigger('click')
    expect(body.findAll('input[name=mail-so]:checked')).toHaveLength(2)
    await preview()
    await button('确认导入 3 行').trigger('click')
    expect(wrapper.emitted('import-lines')).toMatchObject([[{ targetIndex: 0, replaceCount: 1, lines: [
      { contract: 'B', so: 'SO2', filingCode: 'B1' }, { contract: '001-A', so: 'SO1', filingCode: 'A1' },
      { contract: '001-A', so: 'SO1', filingCode: 'A2' },
    ] }]])
  })

  it('失败可重试，切厂或合同改变时关闭选择并忽略旧响应', async () => {
    let finish!: (rows: api.ShippingMailSoCandidate[]) => void
    const load = vi.spyOn(api, 'listShippingMailSoCandidates').mockRejectedValueOnce(new Error())
      .mockReturnValueOnce(new Promise(resolve => { finish = resolve })).mockResolvedValue([])
    const { wrapper, open, body, button, lines } = mountPicker()
    await open()
    await button('重试').trigger('click')
    const signal = load.mock.lastCall![1]
    await wrapper.setProps({ factoryId: 'huadeng' })
    expect(signal.aborted).toBe(true)
    finish([mail('A', 'stale')])
    await flushPromises()
    await open()
    expect(body.text()).toContain('本厂暂无')
    expect(body.text()).not.toContain('stale')
    lines[0]!.contract = 'new'
    await flushPromises()
    expect(body.find('[role="dialog"]').exists()).toBe(false)
    expect(wrapper.emitted('apply-many')).toBeUndefined()
  })

  it('空白行可以从邮件带出合同和多条明细，预览和返回不修改草稿', async () => {
    const candidate = mail('A', '00123')
    vi.spyOn(api, 'listShippingMailSoCandidates').mockResolvedValue([candidate])
    vi.spyOn(api, 'getShippingMailCargo').mockResolvedValue({ ...candidate, sourceFactoryId: 'huaxing',
      fields: { trading_house: '演示洋行', brand: '演示品牌' },
      items: [{ product_code: '001', quantity: 42, product_name: '玩具' }, { product_code: '002', quantity: 80 }] })
    vi.spyOn(api, 'getMailScheduleCandidates').mockResolvedValue([])
    vi.spyOn(mappings, 'loadWeightCatalog').mockResolvedValue({ byCode: new Map(), incomplete: false })
    const { open, body, button, wrapper } = mountPicker('')
    await open()
    expect(button('仅导入 SO')).toBeUndefined()
    await body.get('input[name=mail-so]').setValue(true)
    await button('预览明细').trigger('click')
    await flushPromises()
    expect(body.get('table').text()).toContain('演示洋行')
    expect(body.get('table').text()).toContain('玩具')
    expect(body.text()).toContain('新增 1 行')
    await button('返回选邮件').trigger('click')
    expect(wrapper.emitted('import-lines')).toBeUndefined()
    await button('预览明细').trigger('click')
    await flushPromises()
    await button('确认导入 2 行').trigger('click')
    expect(wrapper.emitted('apply-many')).toBeUndefined()
    expect(wrapper.emitted('import-lines')).toMatchObject([[{ sourceFactoryId: 'huaxing', targetIndex: 0, replaceCount: 1, lines: [
      { contract: 'A', so: '00123', filingCode: '001', quantity: 42 }, { contract: 'A', so: '00123', filingCode: '002', quantity: 80 },
    ] }]])
  })

  it('切换厂区时取消仍在读取的邮件明细，迟到的预览不得写入', async () => {
    const candidate = mail('001-A', '00123')
    vi.spyOn(api, 'listShippingMailSoCandidates').mockResolvedValue([candidate])
    let release!: (value: api.ShippingMailCargo) => void
    const details = vi.spyOn(api, 'getShippingMailCargo').mockImplementation(() => new Promise(resolve => { release = resolve }))
    const schedule = vi.spyOn(api, 'getMailScheduleCandidates').mockResolvedValue([])
    const { open, body, button, wrapper } = mountPicker()
    await open()
    await body.get('input[name=mail-so]').setValue(true)
    await button('预览明细').trigger('click')
    await wrapper.setProps({ factoryId: 'huadeng' })
    expect(details.mock.calls[0]![2]?.aborted).toBe(true)
    release({ ...candidate, sourceFactoryId: 'huaxing', fields: {}, items: [{ product_code: 'old' }] })
    await flushPromises()
    expect(schedule).not.toHaveBeenCalled()
    expect(body.find('[role="dialog"]').exists()).toBe(false)
    expect(wrapper.emitted('import-lines')).toBeUndefined()
  })

  it('没有货物明细时保留原行，仍可明确选择仅同步 SO', async () => {
    const candidate = mail('001-A', '000923')
    vi.spyOn(api, 'listShippingMailSoCandidates').mockResolvedValue([candidate])
    vi.spyOn(api, 'getShippingMailCargo').mockResolvedValue({ ...candidate, sourceFactoryId: 'huaxing', items: [], fields: {} })
    vi.spyOn(api, 'getMailScheduleCandidates').mockResolvedValue([])
    const { open, body, button, wrapper, lines } = mountPicker()
    await open()
    await body.get('input[name=mail-so]').setValue(true)
    await button('预览明细').trigger('click')
    await flushPromises()
    expect(body.text()).toContain('待补明细')
    expect(body.text()).toContain('保留已填货物')
    expect(lines[0]!.so).toBe('old')
    expect(wrapper.emitted('import-lines')).toBeUndefined()
    await button('返回选邮件').trigger('click')
    await button('仅导入 SO').trigger('click')
    expect(lines.map(line => line.so)).toEqual(['000923', 'B', '000923'])
  })

  it('待确认订舱邮件可与有明细的邮件一起预览和确认，保留被点击的其他合同', async () => {
    const booking = mail('CONTRACT-B', 'SO-B')
    const detail = mail('CONTRACT-C', 'SO-C')
    vi.spyOn(api, 'listShippingMailSoCandidates').mockResolvedValue([booking, detail])
    vi.spyOn(api, 'getShippingMailCargo').mockImplementation(async (factory, candidate) => ({
      ...candidate, sourceFactoryId: factory, fields: { trading_house: '新洋行', country: '英国', po_no: '00023', brand: '品牌' },
      items: candidate.id === detail.id ? [{ product_code: '099', quantity: 100 }] : [],
    }))
    vi.spyOn(api, 'getMailScheduleCandidates').mockResolvedValue([])
    vi.spyOn(mappings, 'loadWeightCatalog').mockResolvedValue({ byCode: new Map(), incomplete: false })
    const { open, body, button, wrapper, lines } = mountPicker()
    await open()
    await body.get('input[aria-label="全选本页"]').setValue(true)
    await button('预览明细').trigger('click')
    await flushPromises()
    expect(body.get('table').text()).toContain('待补明细')
    expect(body.get('table').text()).toContain('00023')
    expect(body.text()).toContain('第 1 行前新增 2 行')
    expect(lines[0]!.so).toBe('old')
    await button('确认导入 2 行').trigger('click')
    expect(wrapper.emitted('import-lines')).toMatchObject([[{ targetIndex: 0, replaceCount: 0, lines: [
      { contract: 'CONTRACT-B', so: 'SO-B', headerOnly: true, tradingHouse: '新洋行', country: '英国',
        brand: '品牌', po: '00023', filingCode: '', name: '', quantity: null, grossWeight: null, cbm: null },
      { contract: 'CONTRACT-C', so: 'SO-C', filingCode: '099', quantity: 100 },
    ] }]])
  })

  it('空值和相似合同号不会串行', () => {
    for (const v of ['', '/', '／', '未填合同号', '—', '   ']) expect(sameMailContract(v, v)).toBe(false)
    expect(sameMailContract('001-A', '1-A')).toBe(false)
    expect(sameMailContract('001-A', '001-A/1')).toBe(false)
  })

  it('只在本单内继承所选 SO，换合同、替换排期或手动改 SO 后不携带旧选择', () => {
    type Row = { contract: string; so?: string; soEdited?: boolean }
    const first: Row = { contract: 'A', so: 'orig' }
    const second: Row = { contract: 'B', so: 'other' }
    let lines = [first, second]
    const state = createContractMailSo(() => lines, true)
    state.apply(first, 'a1')
    state.apply(first, 'a2')
    state.apply(second, 'b')
    const added: Row = { contract: 'A' }
    state.inherit(added)
    expect(added.so).toBe('a2')
    added.contract = 'B'
    state.inherit(added)
    expect(added.so).toBe('b')
    added.contract = ''
    state.inherit(added)
    expect(added).toEqual({ contract: '' })
    const replacement = { ...first, contract: 'C' }
    state.inherit(replacement, first)
    expect(replacement).toEqual({ contract: 'C', so: 'orig' })
    state.forget(first)
    first.so = 'manual'
    expect(state.inherit({ contract: 'A' })).toBe(false)
    lines = [{ contract: 'B' }]
    expect(state.inherit(lines[0]!)).toBe(false)
    expect(state.apply(second, 'stale')).toBe(false)
  })
})
