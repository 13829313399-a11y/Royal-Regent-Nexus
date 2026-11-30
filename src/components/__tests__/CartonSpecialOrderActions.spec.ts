import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import Component from '../CartonSpecialOrderActions.vue'
import type { SpecialRequest } from '@/api/cartonSpecialRequests'

const request = { id: 'REQ', request_no: 'SP-EXAMPLE', kind: 'SAMPLE', status: 'SENT', lines: [{ quantity: '10', received_quantity: '0' }],
  permissions: { can_receive: true, can_adjust: true, can_cancel: true, can_delete: true } } as SpecialRequest

describe('历史特殊单操作', () => {
  it.each(['SAMPLE', 'WORKSHOP_MISC'] as const)('只读打开 %s 历史记录，忽略缓存的旧写权限', async kind => {
    const wrapper = mount(Component, { props: { request: { ...request, kind } } })
    expect(wrapper.findAll('button').map(button => button.text())).toEqual(['历史明细'])
    const detail = wrapper.get('button')
    await detail.trigger('focus')
    await detail.trigger('blur')
    await detail.trigger('click')
    expect(wrapper.emitted('preview')).toHaveLength(1)
    expect(wrapper.emitted('close-preview')).toHaveLength(1)
    expect(wrapper.emitted('action')).toEqual([[]])
    wrapper.unmount()
  })
})
