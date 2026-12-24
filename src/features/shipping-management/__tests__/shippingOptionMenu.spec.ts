import { DOMWrapper, flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { afterEach, expect, it, vi } from 'vitest'
import { useAuthStore } from '@/stores/auth'
import ShippingContactField from '../ShippingContactField.vue'
import ShippingCabinetField from '../ShippingCabinetField.vue'
import ShippingLoadingNotes from '../ShippingLoadingNotes.vue'
import ShippingOriginPortInput from '../ShippingOriginPortInput.vue'
import ShippingAddressInput from '../ShippingAddressInput.vue'
import { useShippingAddresses } from '../useShippingAddresses'
import ShippingTradingHouseInput from '../ShippingTradingHouseInput.vue'
import { SHIPPING_FACTORY_IDS } from '../contracts'

afterEach(() => vi.unstubAllGlobals())

it('详细地址按账号和厂区去重，柜车共用，可批量删除和手工恢复', async () => {
  const values = new Map<string, string>()
  const store = vi.fn((key: string, value: string) => values.set(key, value))
  vi.stubGlobal('localStorage', { getItem: (key: string) => values.get(key) ?? null, setItem: store })
  const pinia = createPinia()
  const auth = useAuthStore(pinia)
  auth.$patch({ currentUser: { id: 'clerk' } })
  const mct = 'MCT（海星港口），位于深圳蛇口'
  const same = ' mct (海星港口)\u200b, 位于深圳蛇口 '
  const pickup = mct + ' 提空柜：深圳蛇口'
  const manual = '妈湾集装箱码头，深圳市前海深港合作区临海大道'
  const props = { factoryId: 'huakang-b', label: '出港口详细地址', modelValue: manual }
  const cabinet = mount(ShippingAddressInput, { props, global: { plugins: [pinia] }, attachTo: document.body })
  const truck = mount(ShippingAddressInput, {
    props: { ...props, label: '交仓详细地址', modelValue: '' }, global: { plugins: [pinia] }, attachTo: document.body,
  })
  const collect = useShippingAddresses(() => props.factoryId)
  const page = new DOMWrapper(document.body)
  async function open(field: typeof truck, action?: string) {
    await field.get('button[aria-label="选择详细地址"]').trigger('keydown', { key: 'Enter' })
    await flushPromises()
    const items = page.get('[role="menu"]').findAll('[role="menuitem"]')
    const names = items.map(item => item.text())
    expect(names.slice(0, 3)).toEqual(['添加并收录', '选择删除', '全部删除'])
    if (action) {
      await items.find(item => item.text() === action)!.trigger('click')
      await flushPromises()
    }
    return names.slice(3)
  }
  async function confirm() {
    await page.get('[role="dialog"]').findAll('button').find(btn => btn.text() === '确认删除')!.trigger('click')
    await flushPromises()
  }
  try {
    collect([mct, same, '', undefined, '\u200b', pickup])
    collect([same, pickup])
    expect(store).toHaveBeenCalledTimes(1)
    expect([...values.keys()]).toEqual(['shipping-options:huakang-b:clerk:originPortDetail'])
    expect(await open(cabinet, '添加并收录')).toEqual([mct, pickup])
    expect(page.get<HTMLTextAreaElement>('form textarea').element.value).toBe(manual)
    await page.get('form').trigger('submit')
    await flushPromises()
    expect(await open(truck, manual)).toEqual([manual, mct, pickup])
    expect(truck.emitted('update:modelValue')).toEqual([[manual]])
    await open(truck, '添加并收录')
    await page.get('form textarea').setValue(same)
    expect(page.get('form').text()).toContain('选用已有项')
    await page.get('form').trigger('submit')
    await flushPromises()
    expect(store).toHaveBeenCalledTimes(2)
    await open(cabinet, '选择删除')
    const checkboxes = page.findAll('[role="dialog"] input[type="checkbox"]')
    await checkboxes[0]!.setValue(true)
    await checkboxes[1]!.setValue(true)
    await confirm()
    collect([manual, same, pickup])
    expect(await open(truck, '全部删除')).toEqual([pickup])
    expect(page.findAll('[role="dialog"] input:checked')).toHaveLength(1)
    await confirm()
    collect([manual, same, pickup])
    expect(cabinet.get('textarea').element.value).toBe(manual)
    expect(await open(cabinet, '添加并收录')).toEqual([])
    await page.get('form').trigger('submit')
    await flushPromises()
    expect(await open(truck, manual)).toEqual([manual])
    await truck.setProps({ factoryId: 'huaxing' })
    expect(await open(truck)).toEqual([])
    auth.$patch({ currentUser: { id: 'other' } })
    await flushPromises()
    expect(await open(cabinet)).toEqual([])
  } finally {
    cabinet.unmount()
    truck.unmount()
  }
})

it('shares saved loading requirements across rows, keeping other rows, users and factories separate', async () => {
  const values = new Map<string, string>()
  vi.stubGlobal('localStorage', {
    getItem: (key: string) => values.get(key) ?? null,
    setItem: (key: string, data: string) => values.set(key, data),
  })
  const pinia = createPinia()
  const auth = useAuthStore(pinia)
  auth.$patch({ currentUser: { id: 'operator' } })
  const wrapper = mount(ShippingLoadingNotes, {
    props: { factoryId: 'huaxing', modelValue: '开柜拍照\n\n封柜拍照' },
    attachTo: document.body, global: { plugins: [pinia] },
  })
  const page = new DOMWrapper(document.body)
  async function menu(row: number, action?: string) {
    await wrapper.get(`button[aria-label="第${row}行选择装货要求"]`).trigger('keydown', { key: 'Enter' })
    await flushPromises()
    const options = page.get('[role="menu"]')
    if (action) {
      await options.findAll('[role="menuitem"]').find(item => item.text() === action)!.trigger('click')
      await flushPromises()
    }
    return options
  }
  try {
    await menu(1, '添加并收录')
    const dialog = page.get('[role="dialog"]')
    expect(dialog.get<HTMLInputElement>('input').element.value).toBe('开柜拍照')
    await dialog.get('input').setValue('核对箱唛')
    await dialog.get('form').trigger('submit')
    await flushPromises()
    expect([...values.keys()]).toEqual(['shipping-options:huaxing:operator:loadingNote'])
    expect(wrapper.emitted('update:modelValue')?.at(-1)).toEqual(['核对箱唛\n\n封柜拍照'])
    await menu(2, '核对箱唛')
    expect(wrapper.emitted('update:modelValue')?.at(-1)).toEqual(['核对箱唛\n核对箱唛\n封柜拍照'])
    await wrapper.setProps({ factoryId: 'huadeng' })
    expect((await menu(1)).text()).not.toContain('核对箱唛')
    auth.$patch({ currentUser: { id: 'other' } })
    await wrapper.setProps({ factoryId: 'huaxing' })
    expect((await menu(1)).text()).not.toContain('核对箱唛')
    auth.$patch({ currentUser: { id: 'operator' } })
    await flushPromises()
    await menu(3, '选择删除')
    const remove = page.get('[role="dialog"]')
    await remove.get('input[type="checkbox"]').setValue(true)
    await remove.findAll('button').find(item => item.text() === '确认删除')!.trigger('click')
    await flushPromises()
    expect((await menu(1)).text()).not.toContain('核对箱唛')
    expect(wrapper.findAll('input').map(input => input.element.value)).toEqual(['核对箱唛', '核对箱唛', '封柜拍照'])
    expect(wrapper.emitted('update:modelValue')).toHaveLength(2)
  } finally { wrapper.unmount() }
})

it.each([
  ['warehouseManager', '仓库负责人'], ['consolidation', '拼柜'], ['containerNo', '柜号'],
] as const)('collects and removes %s only for the current user, site and field', async (kind, label) => {
  const values = new Map<string, string>()
  vi.stubGlobal('localStorage', {
    getItem: (key: string) => values.get(key) ?? null,
    setItem: (key: string, data: string) => values.set(key, data),
  })
  const pinia = createPinia()
  const auth = useAuthStore(pinia)
  auth.$patch({ currentUser: { id: 'operator' } })
  const wrapper = mount(ShippingCabinetField, {
    props: { factoryId: 'huaxing', kind, modelValue: '原值' }, attachTo: document.body, global: { plugins: [pinia] },
  })
  expect(wrapper.get('input').attributes('autocomplete')).toBe('off')
  const page = new DOMWrapper(document.body)
  async function menu(action?: string) {
    await wrapper.get(`button[aria-label="选择${label}"]`).trigger('keydown', { key: 'Enter' })
    await flushPromises()
    const options = page.get('[role="menu"]')
    if (action) {
      await options.findAll('[role="menuitem"]').find(item => item.text() === action)!.trigger('click')
      await flushPromises()
    }
    return options
  }
  try {
    await menu('添加并收录')
    await page.get('[role="dialog"] input').setValue('自定001')
    await page.get('[role="dialog"] form').trigger('submit')
    await flushPromises()
    expect([...values.keys()]).toEqual([`shipping-options:huaxing:operator:${kind}`])
    await wrapper.setProps({ modelValue: '另一项' })
    await menu('自定001')
    expect(wrapper.emitted('update:modelValue')).toEqual([['自定001'], ['自定001']])
    await wrapper.setProps({ modelValue: '自定001', factoryId: 'huadeng' })
    expect((await menu()).text()).not.toContain('自定001')
    await wrapper.setProps({ factoryId: 'huaxing' })
    auth.$patch({ currentUser: { id: 'other' } })
    await flushPromises()
    expect((await menu()).text()).not.toContain('自定001')
    auth.$patch({ currentUser: { id: 'operator' } })
    await flushPromises()
    await menu('选择删除')
    const dialog = page.get('[role="dialog"]')
    await dialog.get('input[type="checkbox"]').setValue(true)
    await dialog.findAll('button').find(item => item.text() === '确认删除')!.trigger('click')
    await flushPromises()
    expect(wrapper.get('input').element.value).toBe('自定001')
    expect((await menu()).text()).not.toContain('自定001')
  } finally { wrapper.unmount() }
})

it.each([
  ['shipper', '发货商'], ['consignee', '收货商'], ['clerk', '船务'],
] as const)('shares saved %s names across editable fields, without changing either on removal', async (kind, label) => {
  const values = new Map<string, string>()
  vi.stubGlobal('localStorage', {
    getItem: (key: string) => values.get(key) ?? null,
    setItem: (key: string, data: string) => values.set(key, data),
  })
  const pinia = createPinia()
  useAuthStore(pinia).$patch({ currentUser: { id: 'operator' } })
  const createField = () => mount(ShippingContactField, {
    props: { factoryId: 'huaxing', kind }, attachTo: document.body, global: { plugins: [pinia] },
  })
  const cabinet = createField()
  const truck = createField()
  const page = new DOMWrapper(document.body)
  async function choose(wrapper: typeof cabinet, action: string) {
    await wrapper.get(`button[aria-label="选择${label}"]`).trigger('keydown', { key: 'Enter' })
    await flushPromises()
    await page.get('[role="menu"]').findAll('[role="menuitem"]').find(item => item.text() === action)!.trigger('click')
    await flushPromises()
  }
  try {
    const name = '自定义' + label
    expect(cabinet.get('input').attributes('autocomplete')).toBe('off')
    await cabinet.get('input').setValue(name)
    await cabinet.setProps({ modelValue: name })
    expect(values.size).toBe(0)
    await choose(cabinet, '添加并收录')
    expect(page.get<HTMLInputElement>('[role="dialog"] input').element.value).toBe(name)
    await page.get('[role="dialog"] form').trigger('submit')
    await flushPromises()
    await choose(truck, name)
    expect(truck.emitted('update:modelValue')).toEqual([[name]])
    await truck.setProps({ modelValue: name })
    await choose(truck, '选择删除')
    const dialog = page.get('[role="dialog"]')
    await dialog.get(`input[value="${name}"]`).setValue(true)
    await dialog.findAll('button').find(item => item.text() === '确认删除')!.trigger('click')
    await flushPromises()
    expect(cabinet.get('input').element.value).toBe(name)
    expect(truck.get('input').element.value).toBe(name)
    expect(truck.emitted('update:modelValue')).toEqual([[name]])
    await cabinet.get('button').trigger('keydown', { key: 'Enter' })
    await flushPromises()
    expect(page.get('[role="menu"]').text()).not.toContain(name)
    await cabinet.setProps({ factoryId: 'huadeng' })
    await flushPromises()
    expect(cabinet.find('button').exists()).toBe(kind !== 'consignee')
    expect(page.find('[role="menu"]').exists()).toBe(false)
    expect(cabinet.find('input').exists()).toBe(true)
    if (kind === 'clerk') {
      await choose(cabinet, '添加并收录')
      await page.get('[role="dialog"] form').trigger('submit')
      await flushPromises()
      expect(values.get('shipping-options:huadeng:operator:clerk')).toContain(name)
      expect(values.get('shipping-options:huaxing:operator:clerk')).not.toContain(name)
    }
  } finally {
    cabinet.unmount()
    truck.unmount()
  }
})

it.each(SHIPPING_FACTORY_IDS)('%s 的邮件与柜单共用出港口选项，删除不改已填值，可重新收录', async factoryId => {
  const values = new Map<string, string>()
  vi.stubGlobal('localStorage', {
    getItem: (key: string) => values.get(key) ?? null,
    setItem: (key: string, data: string) => values.set(key, data),
  })
  const pinia = createPinia()
  const auth = useAuthStore(pinia)
  auth.$patch({ currentUser: { id: 'operator' } })
  const field = (compact: boolean) => mount(ShippingOriginPortInput, {
    props: { factoryId, compact, modelValue: compact ? '南沙' : '' },
    global: { plugins: [pinia] }, attachTo: document.body,
  })
  const mail = field(true)
  const cabinet = field(false)
  const page = new DOMWrapper(document.body)
  async function open(wrapper: typeof cabinet, action?: string) {
    await wrapper.get('button[aria-label="选择出港口"]').trigger('keydown', { key: 'Enter' })
    await flushPromises()
    const items = page.get('[role="menu"]').findAll('[role="menuitem"]')
    expect(items.slice(0, 3).map(item => item.text())).toEqual(['添加并收录', '选择删除', '全部删除'])
    if (action) {
      await items.find(item => item.text() === action)!.trigger('click')
      await flushPromises()
    }
    return items.slice(3).map(item => item.text())
  }
  async function confirm(label: string) {
    await page.get('[role="dialog"]').findAll('button').find(button => button.text() === label)!.trigger('click')
    await flushPromises()
  }
  try {
    expect(await open(mail, '添加并收录')).toEqual(['盐田', '蛇口'])
    const input = page.get<HTMLInputElement>('[role="dialog"] input')
    expect(input.element.value).toBe('南沙')
    expect(input.element.maxLength).toBe(64)
    expect(values.size).toBe(0)
    await page.get('form').trigger('submit')
    await flushPromises()
    expect([...values.keys()]).toEqual([`shipping-options:${factoryId}:operator:originPort`])
    expect(await open(cabinet, '南沙')).toEqual(['南沙', '盐田', '蛇口'])
    expect(cabinet.emitted('update:modelValue')).toEqual([['南沙']])
    await cabinet.setProps({ modelValue: '南沙' })
    await open(cabinet, '选择删除')
    await page.get('input[value="南沙"]').setValue(true)
    await page.get('input[value="盐田"]').setValue(true)
    await confirm('确认删除')
    expect(await open(mail, '全部删除')).toEqual(['蛇口'])
    expect(page.findAll('input[type=checkbox]:checked')).toHaveLength(1)
    await confirm('取消')
    expect(await open(cabinet, '全部删除')).toEqual(['蛇口'])
    await confirm('确认删除')
    expect(mail.get('input').element.value).toBe('南沙')
    expect(cabinet.get('input').element.value).toBe('南沙')
    expect(cabinet.emitted('update:modelValue')).toEqual([['南沙']])
    expect(await open(mail, '添加并收录')).toEqual([])
    await page.get('[role="dialog"] input').setValue('盐田')
    await page.get('form').trigger('submit')
    await flushPromises()
    expect(await open(cabinet)).toEqual(['盐田'])
    await cabinet.setProps({ factoryId: factoryId === 'huaxing' ? 'huadeng' : 'huaxing' })
    expect(await open(cabinet)).toEqual(['盐田', '蛇口'])
    auth.$patch({ currentUser: { id: 'other' } })
    await flushPromises()
    expect(await open(mail)).toEqual(['盐田', '蛇口'])
  } finally {
    cabinet.unmount()
    mail.unmount()
  }
})

it('发货商名单同厂共享，切厂或切账号隔离，按选择或全部删除均保留已填单据', async () => {
  const values = new Map<string, string>()
  vi.stubGlobal('localStorage', {
    getItem: (key: string) => values.get(key) ?? null,
    setItem: (key: string, data: string) => values.set(key, data),
  })
  const pinia = createPinia()
  const auth = useAuthStore(pinia)
  auth.$patch({ currentUser: { id: 'operator' } })
  const createField = () => mount(ShippingContactField, {
    props: { factoryId: 'huakang-a', kind: 'shipper' }, attachTo: document.body, global: { plugins: [pinia] },
  })
  const cabinet = createField()
  const truck = createField()
  const page = new DOMWrapper(document.body)
  async function open(wrapper: typeof cabinet, action?: string) {
    await wrapper.get('button[aria-label="选择发货商"]').trigger('keydown', { key: 'Enter' })
    await flushPromises()
    const menu = page.get('[role="menu"]')
    expect(menu.text()).not.toContain('华兴玩具制品')
    const items = menu.findAll('[role="menuitem"]')
    const names = items.map(item => item.text())
    expect(names.slice(0, 3)).toEqual(['添加并收录', '选择删除', '全部删除'])
    if (action) {
      await items.find(item => item.text() === action)!.trigger('click')
      await flushPromises()
    }
    return names.slice(3)
  }
  async function confirm(action: string) {
    await page.get('[role="dialog"]').findAll('button').find(b => b.text() === action)!.trigger('click')
    await flushPromises()
  }
  try {
    for (const name of ['甲厂', '乙厂']) {
      await cabinet.setProps({ modelValue: name })
      await open(cabinet, '添加并收录')
      expect(page.get<HTMLInputElement>('[role="dialog"] input').element.value).toBe(name)
      await page.get('[role="dialog"] form').trigger('submit')
      await flushPromises()
      expect(cabinet.get('input').element.value).toBe(name)
    }
    expect([...values.keys()]).toEqual(['shipping-options:huakang-a:operator:shipper'])
    expect(await open(truck, '乙厂')).toEqual(['乙厂', '甲厂'])
    await truck.setProps({ modelValue: '乙厂' })
    expect(truck.emitted('update:modelValue')).toEqual([['乙厂']])
    await open(cabinet, '全部删除')
    expect(page.findAll('input[type=checkbox]:checked')).toHaveLength(2)
    await confirm('取消')
    expect(await open(cabinet, '选择删除')).toEqual(['乙厂', '甲厂'])
    await page.get('input[value="甲厂"]').setValue(true)
    await confirm('确认删除')
    for (const factoryId of ['huakang-b', 'huakang-d', 'huadeng']) {
      await truck.setProps({ factoryId, modelValue: '' })
      expect(await open(truck)).toEqual([])
    }
    auth.$patch({ currentUser: { id: 'other' } })
    await truck.setProps({ factoryId: 'huakang-a' })
    expect(await open(truck)).toEqual([])
    auth.$patch({ currentUser: { id: 'operator' } })
    await flushPromises()
    expect(await open(cabinet, '全部删除')).toEqual(['乙厂'])
    await confirm('确认删除')
    expect(cabinet.get('input').element.value).toBe('乙厂')
    expect(await open(truck)).toEqual([])
  } finally {
    cabinet.unmount()
    truck.unmount()
  }
})

function setup() {
  const values = new Map<string, string>()
  const setItem = vi.fn((key: string, data: string) => { values.set(key, data) })
  vi.stubGlobal('localStorage', { getItem: (key: string) => values.get(key) ?? null, setItem })
  const pinia = createPinia()
  const auth = useAuthStore(pinia)
  auth.$patch({ currentUser: { id: 'a' } })
  const wrapper = mount(ShippingTradingHouseInput, {
    props: { factoryId: 'huaxing', modelValue: '手填洋行' },
    attachTo: document.body, global: { plugins: [pinia] },
  })
  const page = new DOMWrapper(document.body)
  async function menu() {
    await wrapper.get('button[aria-label="选择洋行"]').trigger('keydown', { key: 'Enter' })
    await flushPromises()
    return page.get('[role="menu"]')
  }
  async function dialog(label: string) {
    const list = await menu()
    await list.findAll('[role="menuitem"]').find(item => item.text() === label)!.trigger('click')
    await flushPromises()
    return page.get('[role="dialog"]')
  }
  return { wrapper, auth, values, setItem, menu, add: () => dialog('添加并收录'), remove: () => dialog('选择删除') }
}

it('keeps hand-entered names available only to the same browser user and factory', async () => {
  const { wrapper, auth, setItem, menu, add } = setup()
  try {
    const dialog = await add()
    expect(dialog.get<HTMLInputElement>('input').element.value).toBe('手填洋行')
    await dialog.get('form').trigger('submit')
    await flushPromises()
    expect(setItem).toHaveBeenCalledTimes(1)
    expect((await menu()).text()).toContain('手填洋行')
    auth.$patch({ currentUser: { id: 'b' } })
    await flushPromises()
    expect((await menu()).text()).not.toContain('手填洋行')
    await wrapper.setProps({ factoryId: 'huadeng' })
    await flushPromises()
    const other = await menu()
    expect(other.text()).toContain('360')
    expect(other.text()).toContain('添加并收录')
    expect(other.text()).toContain('选择删除')
    expect(other.text()).not.toContain('手填洋行')
  } finally {
    wrapper.unmount()
  }
})

it('toggles the whole list, lets the user keep one option and writes only after confirmation', async () => {
  const { wrapper, values, setItem, menu, remove } = setup()
  const storageKey = 'shipping-options:huaxing:a:tradingHouse'
  values.set(storageKey, JSON.stringify(['手填洋行', 'ZURU', 'ｚｕｒｕ']))
  try {
    const dialog = await remove()
    const checks = dialog.findAll<HTMLInputElement>('input[type="checkbox"]')
    const button = (text: string) => dialog.findAll('button').find(el => el.text() === text)!
    const count = () => dialog.get('[role="status"]').text()
    expect(checks.filter(el => el.element.value === 'zuru')).toHaveLength(1)
    await checks[0]!.setValue(true)
    await button('全选').trigger('click')
    expect(checks.every(el => el.element.checked)).toBe(true)
    expect(count()).toBe(`已选 ${checks.length} 项`)
    await button('取消全选').trigger('click')
    expect(checks.some(el => el.element.checked)).toBe(false)
    expect(count()).toBe('已选 0 项')
    expect(button('确认删除').attributes('disabled')).toBeDefined()
    await button('全选').trigger('click')
    await dialog.get('input[value="360"]').setValue(false)
    expect(button('全选').exists()).toBe(true)
    expect(count()).toBe(`已选 ${checks.length - 1} 项`)
    expect(setItem).not.toHaveBeenCalled()
    await button('确认删除').trigger('click')
    await flushPromises()
    expect(setItem).toHaveBeenCalledTimes(1)
    expect((await menu()).findAll('[role="menuitem"]').map(el => el.text())).toEqual(['添加并收录', '选择删除', '360'])
    expect(wrapper.get('input').element.value).toBe('手填洋行')
    expect(wrapper.emitted('update:modelValue')).toBeUndefined()
  } finally { wrapper.unmount() }
})

it('removes selected saved and default options without editing the draft, and can restore a name', async () => {
  const { wrapper, auth, values, setItem, menu, add, remove } = setup()
  const storageKey = 'shipping-options:huaxing:a:tradingHouse'
  values.set(storageKey, JSON.stringify(['手填洋行', '保留洋行']))
  try {
    const dialog = await remove()
    const confirm = dialog.findAll('button').find(button => button.text() === '确认删除')!
    expect(confirm.attributes('disabled')).toBeDefined()
    await dialog.get('input[value="手填洋行"]').setValue(true)
    await dialog.get('input[value="zuru"]').setValue(true)
    expect(dialog.get('[role="status"]').text()).toBe('已选 2 项')
    values.set(storageKey, JSON.stringify(['手填洋行', '保留洋行', '另一窗口新增']))
    await confirm.trigger('click')
    await flushPromises()
    expect(setItem).toHaveBeenCalledTimes(1)
    expect(wrapper.emitted('update:modelValue')).toBeUndefined()
    expect(wrapper.get('input').element.value).toBe('手填洋行')
    const updated = await menu()
    expect(updated.text()).not.toContain('手填洋行')
    expect(updated.text()).not.toContain('ZURU')
    expect(updated.text()).toContain('保留洋行')
    expect(updated.text()).toContain('另一窗口新增')
    auth.$patch({ currentUser: { id: 'b' } })
    await flushPromises()
    expect((await menu()).text()).toContain('ZURU')
    auth.$patch({ currentUser: { id: 'a' } })
    await flushPromises()
    const restore = await add()
    await restore.get('input').setValue('ZURU')
    await restore.get('form').trigger('submit')
    await flushPromises()
    expect((await menu()).findAll('[role="menuitem"]').filter(item => item.text() === 'ZURU')).toHaveLength(1)
  } finally {
    wrapper.unmount()
  }
})

it('cancels option removal and keeps the selection when deletion cannot be saved', async () => {
  const { wrapper, setItem, remove, menu } = setup()
  try {
    const cancelled = await remove()
    await cancelled.findAll('button').find(button => button.text() === '全选')!.trigger('click')
    await cancelled.findAll('button').find(button => button.text() === '取消')!.trigger('click')
    await flushPromises()
    expect(setItem).not.toHaveBeenCalled()
    const dialog = await remove()
    const checkbox = dialog.get<HTMLInputElement>('input[value="360"]')
    expect(checkbox.element.checked).toBe(false)
    await checkbox.setValue(true)
    setItem.mockImplementationOnce(() => { throw new Error('Storage unavailable') })
    const confirm = dialog.findAll('button').find(button => button.text() === '确认删除')!
    await confirm.trigger('click')
    expect(dialog.get('[role="alert"]').text()).toContain('未能删除')
    expect(checkbox.element.checked).toBe(true)
    await confirm.trigger('click')
    await flushPromises()
    expect((await menu()).text()).not.toContain('360')
    expect(wrapper.emitted('update:modelValue')).toBeUndefined()
  } finally {
    wrapper.unmount()
  }
})

it('does not fill the field or lose input when storage fails, and supports cancellation and retry', async () => {
  const { wrapper, setItem, add } = setup()
  try {
    const cancelled = await add()
    await cancelled.get('input').setValue('   ')
    expect(cancelled.get('button[type="submit"]').attributes('disabled')).toBeDefined()
    await cancelled.get('button[type="button"]').trigger('click')
    await flushPromises()
    expect(setItem).not.toHaveBeenCalled()

    setItem.mockImplementationOnce(() => { throw new Error('Storage unavailable') })
    const dialog = await add()
    await dialog.get('input').setValue('新名称')
    await dialog.get('form').trigger('submit')
    expect(dialog.get('[role="alert"]').text()).toContain('未能收录')
    expect(dialog.get<HTMLInputElement>('input').element.value).toBe('新名称')
    expect(wrapper.emitted('update:modelValue')).toBeUndefined()
    await dialog.get('form').trigger('submit')
    expect(wrapper.emitted('update:modelValue')).toEqual([['新名称']])
  } finally {
    wrapper.unmount()
  }
})
