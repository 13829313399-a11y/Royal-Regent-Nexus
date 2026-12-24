import { DOMWrapper, flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { reactive } from 'vue'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { useAuthStore } from '@/stores/auth'
import * as api from '@/api/shippingMail'
import ShippingFactoryMappingPanel from '../ShippingFactoryMappingPanel.vue'
import ShippingCargoFactories from '../ShippingCargoFactories.vue'
import { reconcileW217MailLines, w217SourceLine } from '../w217SourceLines'
import { clearFactoryAttribution, factoryNameKey } from '../factoryAttribution'
import { shippingFactoryProfiles } from '../contracts'

const row: api.FactoryRow = {
  id: 'a', english: 'Example Toys Co., Ltd.', chinese: '甲厂', local: true, active: true, version: 1, used: true,
  aliases: ['Example Plastic'], titles: ['Asia Trading'], carriers: ['甲运输', '乙运输'],
  customers: [{ customer: 'ACME', tradingHouse: 'DK', brand: 'ROSS', country: '英国' }],
}
const second = { ...row, id: 'b', used: false, english: 'Second', chinese: '乙厂', aliases: [], titles: [], carriers: ['乙运输'] }
const old = { rows: [{ english: 'Old Factory', chinese: '本机旧厂', transportCompany: '本机旧运输', local: false }],
  importedMappings: [{ brand: '旧导入品牌' }], blockedKeys: ['旧规则'] }
const profile = shippingFactoryProfiles.huaxing
const body = new DOMWrapper(document.body)
let clean: (() => void) | undefined
async function click(name: string, parent: Pick<DOMWrapper<Element>, 'findAll'> = body) {
  const button = parent.findAll('button').find(b => b.text().trim() === name)
  expect(button, name).toBeTruthy()
  await button!.trigger('click')
  await flushPromises()
}

async function render() {
  const w = mount(ShippingFactoryMappingPanel, { props: { profile }, attachTo: document.body })
  clean = () => w.unmount()
  await flushPromises()
  return w
}

async function choose(label: '客户' | '运输公司', item: string) {
  await body.get(`button[aria-label="选择${label}"]`).trigger('keydown', { key: 'Enter' })
  await flushPromises()
  const menu = body.get('[role="menu"]')
  const option = menu.findAll('[role="menuitem"]').find(el => el.text() === item)
  expect(option, menu.text()).toBeTruthy()
  await option!.trigger('click')
  await flushPromises()
}

beforeEach(() => {
  setActivePinia(createPinia())
  useAuthStore().$patch({ permissions: ['shipping:read', 'shipping:write'], factoryScopes: ['huaxing', 'huakang-a'] })
  vi.spyOn(api, 'listShippingFactories').mockResolvedValue([row, second])
  vi.spyOn(api, 'saveShippingFactory').mockResolvedValue({ ...row, version: 2 })
  vi.stubGlobal('localStorage', {
    getItem: vi.fn((key: string) => key === 'shipping-factory-mapping:huaxing' ? JSON.stringify(old) : null),
    setItem: vi.fn(),
    removeItem: vi.fn(),
  })
})
afterEach(() => {
  clean?.()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

it('searches shared factory mappings by site without reading or importing legacy browser rows', async () => {
  const w = await render()
  expect(w.text()).not.toMatch(/本机旧记录|核对收录|本机旧厂|旧导入品牌/)
  expect(w.findAll('tbody tr')).toHaveLength(2)
  for (const q of ['plastic', 'asia trading', '甲运输']) {
    await w.get('input[type="search"]').setValue(q)
    expect(w.findAll('tbody tr')).toHaveLength(1)
  }
  await w.get('input[type="search"]').setValue('英国')
  expect(w.findAll('tbody tr')).toHaveLength(2)
  await click('编辑')
  expect(body.get<HTMLInputElement>('input[required]').element.value).toBe(row.chinese)
  expect(body.get<HTMLTextAreaElement>('[aria-label="运输公司"]').element.value).toBe(row.carriers.join('\n'))
  await click('取消')
  expect(api.saveShippingFactory).not.toHaveBeenCalled()
  expect(localStorage.getItem).not.toHaveBeenCalledWith('shipping-factory-mapping:huaxing')
  expect(localStorage.setItem).not.toHaveBeenCalled()
  expect(localStorage.removeItem).not.toHaveBeenCalled()
  vi.mocked(api.listShippingFactories).mockResolvedValueOnce([])
  await w.setProps({ profile: shippingFactoryProfiles['huakang-a'] })
  await flushPromises()
  expect(w.text()).not.toContain('本机旧厂')
  expect(w.text()).not.toContain('甲厂')
  expect(api.listShippingFactories).toHaveBeenLastCalledWith('huakang-a')
})

it('submits aliases without breaking commas, preserves customer groups and surfaces stale revisions', async () => {
  const w = await render()
  await click('编辑')
  const dialog = body.get('[role="dialog"]')
  await dialog.get('[aria-label="英文别名"]').setValue('A Company, Ltd.\nB Company')
  await dialog.get('[aria-label="贸易抬头"]').setValue('Title 1\nTitle 2')
  await dialog.get('[aria-label="运输公司"]').setValue('Maersk A/S\nCOSCO SHIPPING Lines')
  expect(dialog.text()).toContain('原有条件')
  expect(dialog.text()).toContain('ACME · 洋行 DK · 品牌 ROSS · 目的国 英国')
  expect(dialog.findAll('fieldset')[1]!.findAll('input')).toHaveLength(1)
  await dialog.get('[aria-label="客户"]').setValue('Client B')
  vi.mocked(api.saveShippingFactory).mockRejectedValueOnce(new Error('版本已修改'))
  await dialog.get('form').trigger('submit')
  await flushPromises()
  expect(dialog.get('[role="alert"]').text()).toContain('版本已修改')
  expect(api.saveShippingFactory).toHaveBeenCalledWith('huaxing', 'save', row, expect.objectContaining({
    aliases: ['A Company, Ltd.', 'B Company'], titles: ['Title 1', 'Title 2'], carriers: ['Maersk A/S', 'COSCO SHIPPING Lines'],
    customers: [row.customers[0], { customer: 'Client B', tradingHouse: '', brand: '', country: '' }],
  }))
  await click('取消')
  expect(w.get('tbody').text()).toContain('Example Plastic')
})

it('edits customer names without exposing removed fields or widening old brand-only rules', async () => {
  const original = { customer: '甲客户', tradingHouse: '', brand: '', country: '' }
  const legacy = { ...original, customer: '', brand: '旧品牌' }
  const mapping = { ...row, customers: [original, legacy] }
  vi.mocked(api.listShippingFactories).mockResolvedValueOnce([mapping])
  await render()
  await click('编辑')
  const dialog = body.get('[role="dialog"]')
  await dialog.get('[aria-label="客户"]').setValue('Client B')
  await click('＋ 添加客户')
  const inputs = dialog.findAll('[aria-label="客户"]')
  expect(inputs).toHaveLength(2)
  await inputs[1]!.setValue('ＣＬＩＥＮＴ. b')
  await click('保存', dialog)
  expect(dialog.get('[role="alert"]').text()).toContain('重复')
  expect(api.saveShippingFactory).not.toHaveBeenCalled()
  await inputs[1]!.setValue('Client C')
  await click('保存', dialog)
  expect(api.saveShippingFactory).toHaveBeenCalledWith('huaxing', 'save', mapping, expect.objectContaining({
    customers: [{ ...original, customer: 'Client B' }, legacy, { ...original, customer: 'Client C' }],
  }))
})

it.each([
  ['运输公司', 'factoryCarrier', '甲运输', 'Maersk A/S'],
  ['客户', 'factoryCustomer', 'ACME', '新客户'],
] as const)('collects and removes %s choices separately from the draft and shared mappings', async (label, kind, existing, name) => {
  const options = new Map<string, string>()
  vi.stubGlobal('localStorage', {
    getItem: (k: string) => options.get(k) ?? null,
    setItem: (k: string, v: string) => options.set(k, v),
  })
  useAuthStore().$patch({ currentUser: { id: 'operator' } })
  await render()
  await click('新增工厂')
  const dialog = body.get('[role="dialog"]')
  expect(dialog.text()).not.toMatch(/洋行|品牌|目的国/)
  const input = dialog.get<HTMLInputElement | HTMLTextAreaElement>(`[aria-label="${label}"]`)
  await input.setValue(name)
  await choose(label, '添加并收录')
  const add = body.findAll('[role="dialog"]').at(-1)!
  expect(add.get<HTMLInputElement>('input').element.value).toBe(name)
  await click('添加并收录', add)
  expect([...options.keys()]).toEqual([`shipping-options:huaxing:operator:${kind}`])
  expect(input.element.value).toBe(name)
  await input.setValue('')
  await choose(label, existing)
  await choose(label, name)
  await choose(label, name)
  const filled = label === '运输公司' ? existing + '\n' + name : name
  expect(input.element.value).toBe(filled)
  await choose(label, '选择删除')
  const remove = body.findAll('[role="dialog"]').at(-1)!
  for (const option of [existing, name]) {
    await remove.get(`input[type="checkbox"][value="${factoryNameKey(option)}"]`).setValue(true)
  }
  await click('确认删除', remove)
  expect(input.element.value).toBe(filled)
  await dialog.get(`button[aria-label="选择${label}"]`).trigger('keydown', { key: 'Enter' })
  await flushPromises()
  const menu = body.get('[role="menu"]')
  expect(menu.text()).not.toContain(name)
  expect(menu.text()).not.toContain(existing)
  expect(api.saveShippingFactory).not.toHaveBeenCalled()
})

it('isolates factory dropdowns by account and site, excluding inactive mappings from suggestions', async () => {
  const auth = useAuthStore()
  auth.$patch({ currentUser: { id: 'operator' } })
  vi.mocked(localStorage.getItem).mockImplementation(key =>
    key === 'shipping-options:huaxing:operator:factoryCarrier' ? JSON.stringify(['自存运输']) : null)
  vi.mocked(api.listShippingFactories).mockResolvedValue([row, { ...second, active: false, carriers: ['停用运输'] }])
  const w = await render()
  async function openCarriers() {
    await flushPromises()
    await click('新增工厂')
    await body.get('button[aria-label="选择运输公司"]').trigger('keydown', { key: 'Enter' })
    await flushPromises()
    return body.get('[role="menu"]').text()
  }
  const first = await openCarriers()
  expect(first).toContain('自存运输')
  expect(first).toContain('甲运输')
  expect(first).not.toContain('停用运输')
  auth.$patch({ currentUser: { id: 'other' } })
  expect(await openCarriers()).not.toContain('自存运输')
  vi.mocked(api.listShippingFactories).mockResolvedValue([])
  auth.$patch({ currentUser: { id: 'operator' } })
  await w.setProps({ profile: shippingFactoryProfiles['huakang-a'] })
  const next = await openCarriers()
  expect(next).not.toMatch(/甲运输|自存运输/)
  expect(next).toContain('添加并收录')
  expect(localStorage.getItem).toHaveBeenCalledWith('shipping-options:huakang-a:operator:factoryCarrier')
})

it('shows operator and before/after, allows disabling used mappings but no deletion, and respects read-only grants', async () => {
  vi.spyOn(api, 'shippingFactoryHistory').mockResolvedValue([{ version: 2, actor: '张三', actorId: 'operator',
    at: '2026-12-15T16:32:24+08:00', action: 'save', before: row, after: { ...row, chinese: '新名称' } }])
  const w = await render()
  expect(w.get('tbody tr').text()).not.toContain('删除')
  await click('修改记录')
  const detail = body.get('[role="dialog"]').text()
  for (const value of ['张三', '2026-12-15 16:32:24', '修改前', '修改后', '甲厂', '新名称']) expect(detail).toContain(value)
  await body.get('[role="dialog"]').trigger('keydown', { key: 'Escape' })
  await flushPromises()
  await click('停用')
  expect(api.saveShippingFactory).not.toHaveBeenCalled()
  vi.mocked(api.saveShippingFactory).mockResolvedValueOnce({ ...row, active: false, version: 2 })
  await click('确认停用')
  expect(api.saveShippingFactory).toHaveBeenCalledWith('huaxing', 'disable', row, undefined)
  expect(w.text()).toContain('已停用')
  useAuthStore().$patch({ permissions: ['shipping:read'] })
  await flushPromises()
  expect(w.findAll('button').map(b => b.text()).join(' ')).not.toMatch(/停用|启用|删除|新增工厂|编辑|核对收录/)
  expect(w.text()).toContain('修改记录')
})

it('supports creation and confirmed deletion of an unused factory', async () => {
  const w = await render()
  await click('新增工厂')
  const dialog = body.get('[role="dialog"]')
  await dialog.get('form').trigger('submit')
  expect(dialog.text()).toContain('请填写英文名称和中文简称')
  await dialog.findAll('input')[0]!.setValue('丙厂')
  await dialog.findAll('input')[1]!.setValue('Factory C')
  const newRow = { ...second, id: 'c', chinese: '丙厂', english: 'Factory C' }
  vi.mocked(api.saveShippingFactory).mockResolvedValueOnce(newRow)
  await dialog.get('form').trigger('submit')
  await flushPromises()
  expect(api.saveShippingFactory).toHaveBeenCalledWith('huaxing', 'save', undefined, expect.objectContaining({ customers: [], carriers: [] }))
  expect(w.get('tbody').text()).toContain('丙厂')
  await click('删除')
  await click('确认删除')
  expect(api.saveShippingFactory).toHaveBeenLastCalledWith('huaxing', 'delete', newRow, undefined)
  expect(w.get('tbody').text()).not.toContain('丙厂')
})

it('assigns the same SKU to two factories, hides retired choices and keeps the explicit mail carrier', async () => {
  vi.mocked(api.listShippingFactories).mockResolvedValue([row, second, { ...row, id: 'old', active: false, chinese: '停用工厂' }])
  const lines = reactive([{ contract: 'CT', filingCode: 'SKU' }, { contract: 'CT', filingCode: 'SKU' }])
  const w = mount(ShippingCargoFactories, { props: { factoryId: 'huaxing', lines, carrier: '邮件指定' } })
  clean = () => w.unmount()
  await w.get('button').trigger('click')
  await flushPromises()
  expect(w.text()).not.toContain('停用工厂')
  await w.get('[aria-label="第1行所属工厂"]').setValue('a')
  await w.get('[aria-label="第2行所属工厂"]').setValue('b')
  expect(lines[0]).toMatchObject({ actualFactoryId: 'a', factoryVersion: 1 })
  expect(lines[1]).toMatchObject({ actualFactoryId: 'b', factoryVersion: 1 })
  expect(w.text()).toContain('甲厂 1 行')
  expect(w.text()).toContain('乙厂 1 行')
  expect(w.emitted('carrier')).toBeUndefined()
  await w.setProps({ carrier: '' })
  await w.get('[aria-label="第2行所属工厂"]').setValue('a')
  expect(w.emitted('carrier')).toBeUndefined()
  await w.get('[aria-label="第2行所属工厂"]').setValue('b')
  expect(w.emitted('carrier')).toEqual([['乙运输']])
})

it('keeps carrier suggestions without rendering the truck factory assignment controls', async () => {
  vi.mocked(api.listShippingFactories).mockResolvedValue([row, second])
  const a = { actualFactoryId: 'a', factoryVersion: 1 }
  const b = { actualFactoryId: 'b', factoryVersion: 1 }
  const w = mount(ShippingCargoFactories, { props: {
    factoryId: 'huaxing', lines: [a], carrier: '', suggestOnly: true,
  } })
  clean = () => w.unmount()
  await flushPromises()
  expect(w.find('[aria-label="拼柜工厂归属"]').exists()).toBe(false)
  await w.setProps({ lines: [a, b] })
  expect(w.emitted('carrier')).toEqual([['乙运输']])
  await w.setProps({ lines: [a], carrier: '手填运输' })
  expect(w.emitted('carrier')).toHaveLength(1)
})

it('normalizes shared carriers, refreshes added or removed owners and keeps mail or manual changes per draft', async () => {
  vi.mocked(api.listShippingFactories).mockResolvedValue([
    { ...row, carriers: ['Maersk A/S'] }, { ...second, carriers: ['ＭＡＥＲＳＫ A/S.', 'COSCO'] },
  ])
  const a = { actualFactoryId: 'a', factoryVersion: 1 }
  const b = { actualFactoryId: 'b', factoryVersion: 1 }
  const w = mount(ShippingCargoFactories, { props: {
    factoryId: 'huaxing', lines: [a], carrier: 'Maersk A/S', suggestedCarrier: 'Maersk A/S',
  } })
  clean = () => w.unmount()
  await flushPromises()
  await w.setProps({ lines: [a, b] })
  await w.get('button').trigger('click')
  await flushPromises()
  expect(w.text()).not.toContain('没有共同的运输公司')
  expect(w.emitted('carrier')).toBeUndefined()
  await w.setProps({ lines: [a, b, { contract: '无归属' }] })
  expect(w.emitted('carrier')).toEqual([['']])
  await w.setProps({ lines: [a, b], carrier: '', suggestedCarrier: '' })
  expect(w.emitted('carrier')).toEqual([[''], ['Maersk A/S']])
  await w.setProps({ lines: [b], carrier: 'Maersk A/S', suggestedCarrier: undefined })
  await w.setProps({ lines: [a], carrier: '', suggestedCarrier: 'Maersk A/S' })
  await w.get('button').trigger('click')
  await w.get('button').trigger('click')
  await flushPromises()
  expect(w.emitted('carrier')).toEqual([[''], ['Maersk A/S']])
})

it('preserves the mail owner on W lines and clears the obsolete snapshot when replacing a SKU', () => {
  const cargo = { contract: 'CT', filingCode: 'A', po: 'P', quantity: 10 }
  const a = w217SourceLine({ ...cargo, actualFactoryId: 'a', factoryVersion: 1, factorySnapshot: row })
  const b = w217SourceLine({ ...cargo, quantity: 30, actualFactoryId: 'b', factoryVersion: 1 })
  expect(reconcileW217MailLines([a], [b])[0]).toEqual(a)
  expect(reconcileW217MailLines([a], [w217SourceLine(cargo)])[0]?.actualFactoryId).toBe('a')
  expect(reconcileW217MailLines([a, b], [b, a]).map(l => l.actualFactoryId)).toEqual(['a', 'b'])
  const mail = w217SourceLine(cargo)
  expect(reconcileW217MailLines([mail], [b], { attributionOnly: true })[0]).toMatchObject({
    actualFactoryId: 'b', quantity: mail.quantity,
  })
  clearFactoryAttribution(a)
  expect(a).not.toHaveProperty('actualFactoryId')
  expect(a).not.toHaveProperty('factoryVersion')
  expect(a).not.toHaveProperty('factorySnapshot')
})
