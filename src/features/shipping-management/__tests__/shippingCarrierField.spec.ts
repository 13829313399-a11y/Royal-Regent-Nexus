import { DOMWrapper, flushPromises, mount } from '@vue/test-utils'
import { createPinia } from 'pinia'
import { afterEach, expect, it, vi } from 'vitest'
import { http } from '@/lib/http'
import { useAuthStore } from '@/stores/auth'
import ShippingCarrierField from '../ShippingCarrierField.vue'

afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

function setup() {
  const storage = new Map<string, string>()
  vi.stubGlobal('localStorage', {
    getItem: (key: string) => storage.get(key) ?? null,
    setItem: (key: string, data: string) => storage.set(key, data),
  })
  const pinia = createPinia()
  const auth = useAuthStore(pinia)
  auth.$patch({ currentUser: { id: 'clerk' } })
  const get = vi.spyOn(http, 'get').mockResolvedValue({
    data: { factory_id: 'huaxing', carriers: ['Maersk A/S', 'HMM', 'ＣＭＡ CGM', 'CMA CGM'] },
  })
  const create = () => mount(ShippingCarrierField, {
    attachTo: document.body, props: { factoryId: 'huaxing', modelValue: '已填公司' }, global: { plugins: [pinia] },
  })
  const page = new DOMWrapper(document.body)
  async function menu(field: ReturnType<typeof create>) {
    await field.get('[aria-label="选择运输公司"]').trigger('keydown', { key: 'Enter' })
    await flushPromises()
    return page.get('[role="menu"]')
  }
  async function select(list: ReturnType<typeof page.get>, label: string) {
    await list.findAll('[role="menuitem"]').find(item => item.text() === label)!.trigger('click')
    await flushPromises()
  }
  return { auth, get, create, page, menu, select, storage }
}

it('shares manual carriers, deduplicates mail and keeps removed names hidden until explicitly restored', async () => {
  const { create, get, page, menu, select, storage } = setup()
  const first = create()
  const second = create()
  try {
    const list = await menu(first)
    expect(get).toHaveBeenCalledWith('/shipping/mail/carriers', { params: { factory_id: 'huaxing' } })
    expect(list.findAll('[role="menuitem"]').map(x => x.text())).toEqual([
      '添加并收录', '选择删除', 'Maersk A/S', 'HMM', 'ＣＭＡ CGM',
    ])
    expect(first.emitted('update:modelValue')).toBeUndefined()
    await select(list, '添加并收录')
    const add = page.get('[role="dialog"]')
    await add.get('input').setValue('甲；乙')
    await add.get('form').trigger('submit')
    expect(add.get('[role="alert"]').text()).toContain('一家运输公司')
    await add.get('input').setValue(' 自选公司 ')
    await add.get('form').trigger('submit')
    await flushPromises()
    expect(first.emitted('update:modelValue')).toEqual([['自选公司']])
    await select(await menu(second), '自选公司')
    expect(second.emitted('update:modelValue')).toEqual([['自选公司']])
    await second.setProps({ modelValue: '自选公司' })
    await select(await menu(second), '选择删除')
    const remove = page.get('[role="dialog"]')
    await remove.get('input[value="自选公司"]').setValue(true)
    await remove.get('input[value="hmm"]').setValue(true)
    await remove.findAll('button').find(b => b.text() === '确认删除')!.trigger('click')
    await flushPromises()
    expect(second.get('input').element.value).toBe('自选公司')
    expect([...storage.keys()]).toEqual(['shipping-options:huaxing:clerk:carrier'])
    get.mockResolvedValue({ data: { factory_id: 'huaxing', carriers: ['hmm', '新承运人'] } })
    const refreshed = await menu(first)
    expect(refreshed.text()).toContain('新承运人')
    expect(refreshed.text()).not.toMatch(/hmm|自选公司/)
    await select(refreshed, '添加并收录')
    const restore = page.get('[role="dialog"]')
    await restore.get('input').setValue('HMM')
    await restore.get('form').trigger('submit')
    await flushPromises()
    await select(await menu(second), 'HMM')
    expect(second.emitted('update:modelValue')?.at(-1)).toEqual(['HMM'])
  } finally {
    first.unmount()
    second.unmount()
  }
})

it('selects only listed carriers until the user explicitly includes late mail results', async () => {
  const { create, get, menu, select, page, storage } = setup()
  const key = 'shipping-options:huaxing:clerk:carrier'
  storage.set(key, JSON.stringify(['手填公司']))
  let complete!: (data: unknown) => void
  get.mockImplementationOnce(() => new Promise(resolve => { complete = data => resolve({ data }) }))
  const field = create()
  try {
    await select(await menu(field), '选择删除')
    const dialog = page.get('[role="dialog"]')
    const click = async (text: string) => {
      await dialog.findAll('button').find(el => el.text() === text)!.trigger('click')
      await flushPromises()
    }
    await click('全选')
    expect(dialog.get('[role="status"]').text()).toBe('已选 1 项')
    complete({ factory_id: 'huaxing', carriers: ['Maersk A/S', 'HMM', 'ＣＭＡ CGM', 'CMA CGM'] })
    await flushPromises()
    expect(dialog.get<HTMLInputElement>('input[value="hmm"]').element.checked).toBe(false)
    expect(dialog.get('[role="status"]').text()).toBe('已选 1 项')
    await click('全选')
    expect(dialog.get('[role="status"]').text()).toBe('已选 4 项')
    expect(storage.get(key)).toBe(JSON.stringify(['手填公司']))
    await click('确认删除')
    expect(field.get('input').element.value).toBe('已填公司')
    expect(field.emitted('update:modelValue')).toBeUndefined()
    const empty = await menu(field)
    expect(empty.text()).toContain('暂无可选运输公司')
    expect(empty.findAll('[role="menuitem"]').find(el => el.text() === '选择删除')!.attributes('aria-disabled')).toBe('true')
  } finally { field.unmount() }
})

it('discards late requests, closes stale dialogs and never reuses another factory or operator’s list', async () => {
  const { create, get, auth, menu, select, page, storage } = setup()
  storage.set('shipping-options:huaxing:clerk:carrier', JSON.stringify(['华兴自选']))
  let complete!: (data: unknown) => void
  get.mockImplementationOnce(() => new Promise(resolve => { complete = data => resolve({ data }) }))
  const field = create()
  try {
    await select(await menu(field), '添加并收录')
    expect(page.find('[role="dialog"]').exists()).toBe(true)
    await field.setProps({ factoryId: 'huadeng', modelValue: '' })
    await flushPromises()
    expect(page.find('[role="dialog"]').exists()).toBe(false)
    get.mockResolvedValue({ data: { factory_id: 'huadeng', carriers: ['华登运输'] } })
    const next = await menu(field)
    complete({ factory_id: 'huaxing', carriers: ['华兴邮件'] })
    await flushPromises()
    expect(next.text()).not.toContain('华兴')
    await select(next, '华登运输')
    await field.setProps({ factoryId: 'huaxing' })
    const invalid = await menu(field)
    expect(invalid.text()).not.toContain('华登')
    expect(invalid.text()).toContain('暂时无法读取')
    await select(invalid, '华兴自选')
    await select(await menu(field), '选择删除')
    auth.$patch({ currentUser: { id: 'other' } })
    await flushPromises()
    expect(page.find('[role="dialog"]').exists()).toBe(false)
    expect((await menu(field)).text()).not.toContain('华兴自选')
    expect(storage.size).toBe(1)
  } finally {
    field.unmount()
  }
})
