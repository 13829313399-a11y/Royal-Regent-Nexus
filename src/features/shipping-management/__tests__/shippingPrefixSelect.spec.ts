import { enableAutoUnmount, mount } from '@vue/test-utils'
import { nextTick } from 'vue'
import { afterEach, expect, it } from 'vitest'
import ShippingPrefixSelect from '../ShippingPrefixSelect.vue'

enableAutoUnmount(afterEach)

function render() {
  return mount(ShippingPrefixSelect, {
    attachTo: document.body,
    props: { modelValue: 'D', storageKey: 'prefix-dismiss-test' },
  })
}

it('点击空白处或切到旁边的字段时收起管理面板，不改动编号前缀', async () => {
  const wrapper = render()
  const button = wrapper.get('button')
  await button.trigger('click')
  const field = wrapper.get('input')
  await field.trigger('pointerdown')
  await field.setValue('DEH')
  expect(wrapper.find('input').exists()).toBe(true)
  document.body.dispatchEvent(new Event('pointerdown', { bubbles: true }))
  await nextTick()
  expect(wrapper.find('input').exists()).toBe(false)

  await button.trigger('click')
  expect(wrapper.get('input').element.value).toBe('DEH')
  wrapper.get('select').element.focus()
  await nextTick()
  expect(wrapper.find('input').exists()).toBe(false)
  expect(wrapper.emitted('update:modelValue')).toBeUndefined()
})

it('按 Escape 收起管理面板并将焦点还给管理按钮', async () => {
  const wrapper = render()
  const button = wrapper.get('button')
  await button.trigger('click')
  const field = wrapper.get('input')
  field.element.focus()
  await field.trigger('keydown', { key: 'Escape' })
  expect(button.attributes('aria-expanded')).toBe('false')
  expect(document.activeElement).toBe(button.element)
})
