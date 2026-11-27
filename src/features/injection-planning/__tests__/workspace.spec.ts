import { describe, expect, it, vi, afterEach } from 'vitest'
import { mount, flushPromises, enableAutoUnmount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { createPinia, setActivePinia } from 'pinia'
import { nextTick } from 'vue'
import { useAuthStore } from '@/stores/auth'
import Workspace from '@/views/InjectionPlanningWorkspace.vue'
import { advanceAuthenticationGeneration, announceSessionBoundary } from '@/lib/authenticationGeneration'
const mock = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }))
vi.mock('@/lib/http', () => ({ http: mock }))
enableAutoUnmount(afterEach)
afterEach(() => {
  mock.get.mockReset()
  mock.post.mockReset()
})

async function setup(url: string) {
  const pinia = createPinia()
  setActivePinia(pinia)
  const auth = useAuthStore()
  auth.$patch({ currentUser: { id: 'tester' } as NonNullable<typeof auth.currentUser> })
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/work', component: Workspace },
      { path: '/modules/production', component: { template: '<div/>' } },
    ],
  })
  await router.push(url)
  await router.isReady()
  const w = mount({ template: '<router-view/>' }, { global: { plugins: [pinia, router] } })
  await flushPromises()
  return { router, auth, w }
}

describe('注塑接管工作区', () => {
  it.each(['group', 'huakang-c', 'huakang-d', 'invalid', 'huaxing&factory=huakang-a'])(
    '原始厂区 %s 不发业务请求',
    async (value) => {
      const { w } = await setup('/work?factory=' + value)
      expect(w.text()).toContain('独立入口')
      expect(mock.get).not.toHaveBeenCalled()
    },
  )
  it('切厂后忽略迟到响应、保留未启用厂状态', async () => {
    let late!: (data: unknown) => void
    mock.get.mockImplementation((_: string, config: { params: { factory_id: string } }) =>
      config.params.factory_id === 'huaxing'
        ? new Promise((resolve) => {
            late = resolve
          })
        : Promise.resolve({ data: { factory_id: 'huadeng', enabled: false, actions: [] } }),
    )
    const { router, w } = await setup('/work?factory=huaxing')
    await router.push('/work?factory=huadeng')
    await flushPromises()
    late({ data: { factory_id: 'huaxing', enabled: true, actions: ['read'] } })
    await flushPromises()
    expect(w.text()).toContain('本厂接管尚未启用')
    expect(w.text()).not.toContain('机台档案')
  })
  it('独立模板岗位能进入批准界面，无法查看来源行或确认业务组', async () => {
    mock.get.mockImplementation((p: string) => {
      if (p.endsWith('/access'))
        return Promise.resolve({
          data: { factory_id: 'huaxing', enabled: true, actions: ['template_approve'] },
        })
      if (p.endsWith('/imports'))
        return Promise.resolve({
          data: {
            data: [{ id: 'SYN', state: 'ready', version: 2, mode: 'initial' }],
            meta: { factory_revision: 1 },
          },
        })
      if (p.endsWith('/imports/SYN'))
        return Promise.resolve({
          data: {
            id: 'SYN',
            state: 'ready',
            version: 2,
            coverage: { mapping: { I: 'order' } },
            region_end: 5,
          },
        })
      throw Error('unexpected request ' + p)
    })
    const { w, auth } = await setup('/work?factory=huaxing')
    await w.get('select[aria-label="选择接管批次"]').setValue('SYN')
    await flushPromises()
    expect(w.text()).toContain('批准映射')
    expect(w.text()).not.toContain('来源行与异常')
    expect(mock.get.mock.calls.some(([p]) => p.endsWith('/previews') || p.endsWith('/rows'))).toBe(false)
    auth.$patch({ sessionVersion: auth.sessionVersion + 1 })
    await flushPromises()
    expect((w.get('select[aria-label="选择接管批次"]').element as HTMLSelectElement).value).toBe('SYN')
    expect(mock.get.mock.calls.filter(([p]) => p.endsWith('/access'))).toHaveLength(1)
    advanceAuthenticationGeneration()
    announceSessionBoundary()
    await flushPromises()
    expect((w.get('select[aria-label="选择接管批次"]').element as HTMLSelectElement).value).toBe('')
    expect(mock.get.mock.calls.filter(([p]) => p.endsWith('/access'))).toHaveLength(2)
  })
  it('权限变化后清除上一账号数据并重新核验', async () => {
    mock.get.mockImplementation((p: string) =>
      p.endsWith('/access')
        ? Promise.resolve({ data: { factory_id: 'huaxing', enabled: true, actions: ['read'] } })
        : Promise.resolve({ data: { data: [], meta: { factory_revision: 0 } } }),
    )
    const { auth, w } = await setup('/work?factory=huaxing')
    expect(w.text()).toContain('机台档案')
    auth.$patch({ currentUser: null })
    await nextTick()
    expect(w.text()).toContain('请登录')
    expect(w.text()).not.toContain('机台档案')
  })
})
