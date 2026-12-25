import { DOMWrapper, mount } from '@vue/test-utils'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import ShippingFactoryMappingPanel from '../ShippingFactoryMappingPanel.vue'
import { shippingFactoryProfiles } from '../contracts'
import { shippingTestAuth } from './shippingTestAuth'

const profile = shippingFactoryProfiles.huaxing
const key = `shipping-factory-mapping:${profile.factoryId}`
const store = new Map<string, string>()

beforeEach(() => {
  shippingTestAuth()
  store.clear()
  vi.stubGlobal('localStorage', {
    getItem: (key: string) => store.get(key) ?? null,
    setItem: (key: string, value: string) => store.set(key, value),
  })
})

afterEach(() => vi.unstubAllGlobals())

it('renders only the four factory columns and leaves retired import data out of the table', () => {
  const previous = {
    rows: [{ id: 'manual', english: 'Existing Factory', chinese: '现有工厂', local: false }],
    importedMappings: [{ brand: '旧导入品牌', trading_house: '旧洋行' }],
    blockedKeys: ['旧规则'],
    dismissedKeys: ['旧删除标记'],
  }
  store.set(key, JSON.stringify(previous))
  const wrapper = mount(ShippingFactoryMappingPanel, { props: { profile } })
  try {
    expect(wrapper.findAll('thead th').map(header => header.text())).toEqual(['英文名称', '中文简称', '本厂', '操作'])
    expect(wrapper.get('tbody tr').findAll('td').slice(0, 3).map(cell => cell.text())).toEqual(['Existing Factory', '现有工厂', '否'])
    expect(wrapper.findAll('tbody tr')).toHaveLength(1)
    expect(wrapper.findAll('button').map(button => button.text())).toEqual(['新增', '编辑', '删除'])
    expect(wrapper.find('input[type="file"]').exists()).toBe(false)
    expect(JSON.parse(store.get(key)!)).toEqual(previous)
  } finally {
    wrapper.unmount()
  }
})

it('adds, edits and confirms deletion of manual aliases while preserving saved data', async () => {
  const previous = {
    rows: [
      { id: 'first', english: 'Existing Factory', chinese: '别名甲', local: false },
      { id: 'second', english: 'Existing Factory', chinese: '别名乙', local: false },
    ],
    importedMappings: [{ brand: '旧导入品牌', trading_house: '旧洋行' }],
    blockedKeys: ['旧规则'],
  }
  store.set(key, JSON.stringify(previous))
  const wrapper = mount(ShippingFactoryMappingPanel, { props: { profile }, attachTo: document.body })
  const body = new DOMWrapper(document.body)
  const editRow = () => wrapper.findAll('tbody tr').find(row => row.text().includes('别名甲'))!
  try {
    await editRow().get('button').trigger('click')
    const dialog = body.get('[role="dialog"]')
    await dialog.findAll('input')[1]!.setValue('更正甲')
    await dialog.get<HTMLInputElement>('input[type="checkbox"]').setValue(true)
    await dialog.get('form').trigger('submit')
    expect(wrapper.get('tbody').text()).toContain('更正甲是')
    expect(wrapper.get('tbody').text()).toContain('别名乙否')

    await wrapper.findAll('button').find(button => button.text() === '新增')!.trigger('click')
    const addDialog = body.get('[role="dialog"]')
    await addDialog.findAll('input')[0]!.setValue('New Factory')
    await addDialog.findAll('input')[1]!.setValue('新工厂')
    await addDialog.get('form').trigger('submit')

    const newRow = wrapper.get('tbody tr')
    expect(newRow.text()).toContain('New Factory')
    await newRow.findAll('button')[1]!.trigger('click')
    expect(newRow.text()).toContain('确认删除')
    await newRow.findAll('button')[1]!.trigger('click')
    expect(wrapper.get('tbody').text()).not.toContain('New Factory')
    expect(JSON.parse(store.get(key)!)).toEqual({
      ...previous, rows: [{ id: 'first', english: 'Existing Factory', chinese: '更正甲', local: true }, previous.rows[1]],
    })
  } finally {
    wrapper.unmount()
  }
})

it('loads legacy factory aliases only for their own factory', async () => {
  store.set(key, JSON.stringify([{ english: 'Legacy Factory', chinese: '旧厂名', local: true }]))
  const wrapper = mount(ShippingFactoryMappingPanel, { props: { profile } })
  try {
    expect(wrapper.get('tbody').text()).toContain('Legacy Factory')
    await wrapper.setProps({ profile: shippingFactoryProfiles['huakang-a'] })
    expect(wrapper.get('tbody').text()).not.toContain('Legacy Factory')
    expect(wrapper.get('tbody').text()).toContain(shippingFactoryProfiles['huakang-a'].factoryMappings[0]!.english)
    await wrapper.setProps({ profile })
    expect(wrapper.get('tbody').text()).toContain('Legacy Factory')
  } finally {
    wrapper.unmount()
  }
})
