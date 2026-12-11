import { shallowMount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { nextTick } from 'vue'
import { describe, expect, it } from 'vitest'
import DashboardView from '@/views/DashboardView.vue'
import PageHeader from '@/components/common/PageHeader.vue'
import { useAppStore } from '@/stores/app'
import { useAuthStore } from '@/stores/auth'
import { useWorkCenterStore } from '@/stores/workCenter'

describe('dashboard factory title', () => {
  it('shows the date and workspace without a personal greeting or replay action', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const auth = useAuthStore()
    const center = useWorkCenterStore()
    auth.$patch({ currentUser: { id: 'one', display_name: '测试员工', profile: {
      primary_factory_id: 'huaxing', primary_department: 'engineering',
    } } })
    useAppStore().setActiveFactory('huaxing')
    center.$patch({ bell: { health: { status: 'fresh' }, summary: { actionable_total: 3 } } })
    const wrapper = shallowMount(DashboardView, { global: { plugins: [pinia] } })
    const header = () => wrapper.getComponent(PageHeader).props()
    expect(header().title).toBe('华兴 工作台')
    expect(header().eyebrow).toMatch(/年\d+月\d+日\s*·\s*星期/)
    expect(wrapper.get('.welcome-cover').html()).not.toMatch(/测试员工|重播入场/)
    expect(header().description).toContain('工程部')
    expect(header().description).toContain('3 项待办')
    center.$patch({ bell: { health: { status: 'stale' } } })
    useAppStore().setActiveFactory('huakang-a')
    await nextTick()
    expect(header().title).toBe('华康A 工作台')
    expect(header().description).not.toContain('工程部')
    expect(header().description).not.toContain('3 项待办')
    wrapper.unmount()
  })
  it('shows the authenticated factory and follows manual selection including group', async () => {
    const pinia = createPinia()
    setActivePinia(pinia)
    const store = useAppStore()
    store.syncAuthenticatedFactoryContext({ userId: 'a', primaryFactoryId: 'huakang-a' })
    const wrapper = shallowMount(DashboardView, { global: { plugins: [pinia] } })
    expect(wrapper.getComponent(PageHeader).props('title')).toBe('华康A 工作台')
    store.setActiveFactory('huadeng')
    await nextTick()
    expect(wrapper.getComponent(PageHeader).props('title')).toBe('华登 工作台')
    store.setActiveFactory('group')
    await nextTick()
    expect(wrapper.getComponent(PageHeader).props('title')).toBe('集团工作台')
    wrapper.unmount()
  })
})
