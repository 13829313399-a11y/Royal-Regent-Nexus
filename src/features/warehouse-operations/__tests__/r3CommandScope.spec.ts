import { describe, it, expect, beforeEach } from 'vitest'
import { defineComponent, h, nextTick } from 'vue'
import { mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { useAuthStore } from '@/stores/auth'
import { advanceAuthenticationGeneration } from '@/lib/authenticationGeneration'
import { useSemiCommandScope, uncertainSemiCommand } from '../semiCommandScope'
describe('半成品外发与未完清册 · 原请求与身份隔离', () => {
  beforeEach(() => sessionStorage.clear())
  for (const key of ['semi-outside-pending-huakang-c', 'semi-unfinished-pending-huakang-c'])
    it(key + '同人续期、迟到结果、异人隔离', async () => {
      const pinia = createPinia()
      setActivePinia(pinia)
      const auth = useAuthStore()
      const user = (id: string) => ({ id }) as NonNullable<typeof auth.currentUser>
      auth.currentUser = user('A')
      auth.isConfirmingSession = false
      let scope!: ReturnType<typeof useSemiCommandScope<{ request_id: string; amount: string }>>
      const component = defineComponent({
        setup() {
          scope = useSemiCommandScope(key)
          return () => h('div')
        },
      })
      let wrapper = mount(component, { global: { plugins: [pinia] } })
      const first = scope.start('save', { request_id: 'R1', amount: '10' })!
      expect(scope.pending.value?.payload.amount).toBe('10')
      expect(scope.start('save', { request_id: 'R2', amount: '9' })).toBeUndefined()
      expect(scope.start('save', { request_id: 'R1', amount: '9' })).toBeUndefined()
      auth.isConfirmingSession = true
      advanceAuthenticationGeneration()
      await nextTick()
      expect(scope.valid(first)).toBe(false)
      auth.currentUser = null
      await nextTick()
      wrapper.unmount()
      auth.currentUser = user('A')
      auth.isConfirmingSession = false
      await nextTick()
      wrapper = mount(component, { global: { plugins: [pinia] } })
      expect(scope.pending.value?.payload.request_id).toBe('R1')
      const retry = scope.start('save', { request_id: 'R1', amount: '10' })!
      expect(scope.valid(retry)).toBe(true)
      auth.authorizationVersion++
      await nextTick()
      expect(scope.valid(retry)).toBe(false)
      auth.currentUser = user('B')
      await nextTick()
      expect(scope.pending.value).toBeUndefined()
      expect(sessionStorage.getItem(key)).toBeNull()
      const next = scope.start('save', { request_id: 'R3', amount: '3' })!
      scope.finish(retry)
      expect(scope.pending.value?.payload.request_id).toBe('R3')
      scope.finish(next)
      expect(scope.pending.value).toBeUndefined()
      wrapper.unmount()
    })
  it('结果未明包括401和500，明确拒绝不是未明', () => {
    for (const status of [401, 408, 429, 500]) expect(uncertainSemiCommand({ response: { status } })).toBe(true)
    for (const status of [403, 409, 422]) expect(uncertainSemiCommand({ response: { status } })).toBe(false)
  })
})
