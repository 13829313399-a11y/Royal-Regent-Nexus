import { createPinia } from 'pinia'
import { useAuthStore } from '@/stores/auth'
import { it, expect } from 'vitest'
import { mount, flushPromises, DOMWrapper } from '@vue/test-utils'
import SemiDecisionDialog from '../SemiDecisionDialog.vue'

it('requires an explicit choice, keeps the current entry by default and cancels on unmount', async () => {
  const wrapper = mount(SemiDecisionDialog, { attachTo: document.body })
  const body = new DOMWrapper(document.body)
  const dialog = () => body.get('[role="alertdialog"]')
  try {
    const first = wrapper.vm.ask('放弃点收？', '原单已填 5 箱。')
    await flushPromises()
    expect(dialog().text()).toContain('原单已填 5 箱。')
    expect(document.activeElement?.textContent).toBe('继续填写')
    await expect(wrapper.vm.ask('其他问题', '不应打开')).resolves.toBe(false)
    await dialog()
      .findAll('button')
      .find((b) => b.text() === '继续填写')!
      .trigger('click')
    expect(await first).toBe(false)
    await flushPromises()
    expect(body.find('[role="alertdialog"]').exists()).toBe(false)
    const second = wrapper.vm.ask('放弃本次填写？', '未保存')
    await flushPromises()
    await dialog()
      .findAll('button')
      .find((b) => b.text() === '放弃本次填写')!
      .trigger('click')
    expect(await second).toBe(true)
    await flushPromises()
    const third = wrapper.vm.ask('放弃本次填写？', '未保存')
    wrapper.unmount()
    expect(await third).toBe(false)
  } finally {
    if (wrapper.exists()) wrapper.unmount()
  }
})

it('leaves the warning open on routine account renewal and cancels it on a permission change', async () => {
  const pinia = createPinia(),
    auth = useAuthStore(pinia)
  auth.currentUser = { id: 'keeper' } as NonNullable<typeof auth.currentUser>
  const wrapper = mount(SemiDecisionDialog, { attachTo: document.body, global: { plugins: [pinia] } })
  const body = new DOMWrapper(document.body)
  try {
    const decision = wrapper.vm.ask('放弃本次填写？', '清单还未保存')
    await flushPromises()
    auth.currentUser = { ...auth.currentUser }
    await flushPromises()
    expect(body.find('[role="alertdialog"]').exists()).toBe(true)
    auth.authorizationVersion++
    await flushPromises()
    expect(body.find('[role="alertdialog"]').exists()).toBe(false)
    expect(await decision).toBe(false)
  } finally {
    wrapper.unmount()
  }
})
