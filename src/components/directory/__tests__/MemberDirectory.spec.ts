import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { nextTick } from 'vue'
import AvatarPreviewDialog from '@/components/directory/AvatarPreviewDialog.vue'
import DirectoryPane from '@/features/collaboration/DirectoryPane.vue'
import CollaborationEntry from '@/features/collaboration/CollaborationEntry.vue'
import { useDirectorySummary } from '@/features/collaboration/directorySummary'
import { useMessagingStore } from '@/stores/messaging'
vi.mock('vue-router', async original => ({...await original<typeof import('vue-router')>(),useRoute:()=>({name:'business',query:{}}),useRouter:()=>({})}))
import { useAuthStore } from '@/stores/auth'
import type { DirectoryMember } from '@/api/directory'

const apiMocks = vi.hoisted(() => ({
  getSummary: vi.fn(),
  getCatalog: vi.fn(),
  getMembers: vi.fn(),
  getMember: vi.fn(),
  sendHeartbeat: vi.fn(),
}))

vi.mock('@/api/directory', async (importOriginal) => ({
  ...await importOriginal<typeof import('@/api/directory')>(),
  directoryApi: apiMocks,
}))

const onlineMember: DirectoryMember = {
  id: 'member-1',
  display_name: '测试成员',
  position: '工程师',
  primary_factory_id: 'huakang-a',
  primary_department: 'engineering',
  avatar_url: '/api/directory/members/member-1/avatar?v=1',
  avatar_version: '1',
  presence_state: 'online',
}

function membersResponse() {
  return {
    items: [onlineMember],
    total: 1,
    page: 1,
    page_size: 50,
    total_pages: 1,
    state_counts: { online: 1, away: 0, offline: 0 },
  }
}

describe('member directory experience', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    useAuthStore().applySession({ id: 'viewer', username: 'viewer', display_name: '查看者', roles: [], permissions: [], grants: [], factory_scopes: [], department_scopes: [], force_password_change: false, internal_member: true, profile: { primary_factory_id: 'huakang-a', primary_department: 'engineering', position: '工程师', confirmation_status: 'confirmed' } })
    vi.useFakeTimers()
    apiMocks.getSummary.mockReset().mockResolvedValue({
      total_members: 2,
      state_counts: { online: 1, away: 0, offline: 1 },
      preview_members: [onlineMember],
    })
    apiMocks.getCatalog.mockResolvedValue({ organizations: [{id:'huakang-a',name:'华康A',departments:[],online:1,total:1}] })
    apiMocks.getMembers.mockReset().mockResolvedValue(membersResponse())
    apiMocks.getMember.mockReset().mockResolvedValue(onlineMember)
    document.body.innerHTML = ''
  })

  afterEach(() => {
    vi.runOnlyPendingTimers()
    vi.useRealTimers()
    document.body.innerHTML = ''
  })

  it('opens the shared panel as a directory when messaging is unavailable', async () => {
    useDirectorySummary().summary = await apiMocks.getSummary()
    const wrapper = mount(CollaborationEntry)
    expect(wrapper.text()).toContain('成员目录')
    expect(wrapper.text()).toContain('1 在线')
    await wrapper.get('button').trigger('click')
    expect(useMessagingStore().opened).toBe(true)
    expect(useMessagingStore().panelTab).toBe('directory')
    useMessagingStore().closePanel(); wrapper.unmount()
  })

  it('debounces searches and filters by presence and organization without messaging', async () => {
    const wrapper = mount(DirectoryPane, { props: {compact:true} })
    await flushPromises()
    expect(wrapper.text()).toContain('华康A · 工程部')
    expect(wrapper.text()).not.toContain('发私信')
    await wrapper.get('input[type=search]').setValue('测试')
    await vi.advanceTimersByTimeAsync(249)
    expect(apiMocks.getMembers).toHaveBeenCalledTimes(1)
    await vi.advanceTimersByTimeAsync(1); await flushPromises()
    expect(apiMocks.getMembers).toHaveBeenLastCalledWith(expect.objectContaining({q:'测试'}), expect.any(AbortSignal))
    await wrapper.get('[aria-label="在线状态"]').setValue('online')
    await wrapper.get('[aria-label="组织筛选"]').setValue('huakang-a'); await flushPromises()
    expect(apiMocks.getMembers).toHaveBeenLastCalledWith(expect.objectContaining({presence:'online',org_unit_id:'huakang-a'}),expect.any(AbortSignal))
    wrapper.unmount()
  })

  it('opens an accessible avatar preview, closes with Escape, and restores focus', async () => {
    const trigger = document.createElement('button')
    document.body.appendChild(trigger)
    trigger.focus()
    const wrapper = mount(AvatarPreviewDialog, {
      props: { member: onlineMember },
      attachTo: document.body,
    })
    await nextTick()
    await nextTick()

    const dialog = document.body.querySelector<HTMLElement>('[role="dialog"]')!
    expect(dialog.getAttribute('aria-modal')).toBe('true')
    expect(dialog.textContent).toContain('工程师 · 华康A · 工程部')
    expect(document.activeElement?.getAttribute('aria-label')).toBe('关闭头像预览')
    dialog.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
    await nextTick()
    expect(wrapper.emitted('close')).toHaveLength(1)
    await wrapper.setProps({ member: null })
    await nextTick()
    expect(document.activeElement).toBe(trigger)
    wrapper.unmount()
  })

  it('loads the selected official profile, previews its avatar and restores focus on Escape', async () => {
    const wrapper = mount(DirectoryPane, {props:{compact:true}, attachTo:document.body})
    await flushPromises()
    await wrapper.get('[aria-label="查看测试成员的档案"]').trigger('click'); await flushPromises()
    expect(apiMocks.getMember).toHaveBeenCalledWith(onlineMember.id,expect.any(AbortSignal))
    expect(wrapper.text()).not.toContain('member-1')
    const avatar = wrapper.get<HTMLButtonElement>('[aria-label="预览测试成员的头像"]')
    avatar.element.focus(); await avatar.trigger('click'); await flushPromises()
    expect(document.querySelector('.directory-avatar-dialog img')?.getAttribute('src')).toBe(onlineMember.avatar_url)
    const close = document.querySelector<HTMLButtonElement>('[aria-label="关闭头像预览"]')!
    close.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}))
    await flushPromises()
    expect(document.querySelector('.directory-avatar-dialog')).toBeNull()
    expect(document.activeElement).toBe(avatar.element)
    await wrapper.get('[aria-label="关闭成员档案"]').trigger('click')
    expect(wrapper.find('.connect-profile').exists()).toBe(false)
    wrapper.unmount()
  })
})
