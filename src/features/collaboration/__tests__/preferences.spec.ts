import { afterEach, expect, it, vi } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { useAuthStore } from '@/stores/auth'
import { useMessagingStore } from '@/stores/messaging'
import MySpaceView from '@/views/MySpaceView.vue'
import type { Preferences } from '@/api/collaboration'
import MessagingPreferencesForm from '../MessagingPreferencesForm.vue'
const mocks = vi.hoisted(() => ({ patch:vi.fn(), get:vi.fn() }))
vi.mock('@/api/collaboration', () => ({ collaborationApi:{patch:mocks.patch,get:mocks.get} }))
vi.mock('@/api/directory', () => ({ directoryApi:{getMember:vi.fn().mockResolvedValue({id:'alice',display_name:'Alice'})} }))
vi.mock('vue-router', async original => ({...await original<typeof import('vue-router')>(),useRoute:()=>({query:{}}),useRouter:()=>({replace:vi.fn()})}))
vi.mock('@/composables/useVisibleModules', async () => ({useVisibleModules:()=>({value:[]})}))
afterEach(()=>vi.resetAllMocks())

it('serializes preference saves and preserves edits made while a save is pending', async () => {
  setActivePinia(createPinia())
  useAuthStore().applySession({id:'alice',username:'alice',display_name:'Alice',roles:[],permissions:[],grants:[],factory_scopes:[],department_scopes:[],force_password_change:false})
  const store=useMessagingStore(); store.bind('alice:1')
  store.capabilities={enabled:true,eligible:true,owner:{user_id:'alice',employment_epoch:1},features:{}}
  const pref:Preferences={motion:'rich',density:'comfortable',sound_enabled:false,read_receipts_enabled:false,dnd_until:null,send_key:'enter',module_shortcuts:[],version:0}
  store.preferences=pref
  let resolve!:(value:Preferences)=>void
  mocks.patch.mockReturnValueOnce(new Promise<Preferences>(r=>resolve=r))
  const wrapper=mount(MySpaceView,{global:{stubs:{RouterLink:true}}})
  await flushPromises()
  const save=wrapper.findAll('button').find(b=>b.text()==='保存偏好')!
  await wrapper.get('#preferences form').trigger('submit'); await flushPromises()
  expect(save.attributes('disabled')).toBeDefined()
  const motion=wrapper.get('#preferences select')
  await motion.setValue('simple'); await wrapper.get('#preferences form').trigger('submit')
  expect(mocks.patch).toHaveBeenCalledTimes(1)
  resolve({...pref,version:1}); await flushPromises()
  expect((motion.element as HTMLSelectElement).value).toBe('simple')
  expect(wrapper.text()).toContain('新修改尚未保存')
  mocks.patch.mockResolvedValueOnce({...pref,motion:'simple',version:2})
  await wrapper.get('#preferences form').trigger('submit'); await flushPromises()
  expect(mocks.patch.mock.calls[1]![1]).toMatchObject({expected_version:1,motion:'simple'})
  expect(wrapper.text()).toContain('偏好已保存')
  expect(save.attributes('disabled')).toBeUndefined()
  wrapper.unmount(); store.bind('')
})

it('rebases unsaved fields on a CAS conflict and preserves shortcuts saved elsewhere', async () => {
  setActivePinia(createPinia())
  useAuthStore().applySession({id:'alice',username:'alice',display_name:'Alice',internal_member:true,roles:[],permissions:[],grants:[],factory_scopes:[],department_scopes:[],force_password_change:false})
  const store=useMessagingStore();store.bind('alice:1')
  const pref: Preferences={motion:'rich',density:'comfortable',sound_enabled:false,read_receipts_enabled:false,dnd_until:null,send_key:'enter',module_shortcuts:[],version:1}
  store.preferences=pref
  const a=mount(MessagingPreferencesForm), b=mount(MessagingPreferencesForm,{attachTo:document.body})
  await a.findAll('select')[1]!.setValue('compact')
  mocks.patch.mockRejectedValueOnce({response:{status:409}})
  mocks.get.mockResolvedValueOnce({...pref,sound_enabled:true,module_shortcuts:['daily-report'],version:2})
  await a.get('form').trigger('submit');await flushPromises()
  expect(a.text()).toContain('其他窗口已更新偏好')
  expect((b.get<HTMLInputElement>('input[type=checkbox]').element).checked).toBe(true)
  mocks.patch.mockResolvedValueOnce({...store.preferences,density:'compact',version:3})
  await a.get('form').trigger('submit');await flushPromises()
  expect(mocks.patch.mock.calls[1]![1]).toMatchObject({expected_version:2,density:'compact',sound_enabled:true,module_shortcuts:['daily-report']})
  expect(b.findAll('select')[1]!.element.value).toBe('compact')
  await b.get('select').setValue('off')
  store.preferences={...store.preferences!,motion:'simple',version:4}
  await b.get('form').trigger('submit')
  expect(mocks.patch).toHaveBeenCalledTimes(2)
  const latest=b.findAll('button').find(button=>button.text()==='采用最新设置')!
  await latest.trigger('click')
  expect(b.get('select').element.value).toBe('simple')
  expect(document.activeElement).toBe(b.get('.connect-primary').element)
  a.unmount();b.unmount();store.bind('')
})
