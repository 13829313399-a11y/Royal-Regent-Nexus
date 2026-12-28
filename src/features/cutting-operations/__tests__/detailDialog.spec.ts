import { mount } from '@vue/test-utils'
import { nextTick } from 'vue'
import { expect, it } from 'vitest'
import CuttingDetailDialog from '../CuttingDetailDialog.vue'

it('restores the trigger when the detail returns to inline without unmounting', async () => {
  const trigger = document.createElement('button')
  document.body.append(trigger)
  const wrapper = mount(CuttingDetailDialog, {
    attachTo: document.body, props: { title: '单据', inline: true }, slots: { default: '<input />' },
  })
  try {
    trigger.focus()
    await wrapper.setProps({ inline: false })
    await nextTick()
    const dialog = wrapper.get('dialog')
    await wrapper.setProps({ busy: true })
    await dialog.trigger('cancel')
    expect(wrapper.emitted('close')).toBeUndefined()
    await wrapper.setProps({ busy: false })
    await dialog.trigger('cancel')
    expect(wrapper.emitted('close')).toHaveLength(1)
    wrapper.get('input').element.focus()
    await wrapper.setProps({ inline: true })
    await nextTick()
    expect(document.activeElement).toBe(trigger)
  } finally {
    wrapper.unmount()
    trigger.remove()
  }
})
