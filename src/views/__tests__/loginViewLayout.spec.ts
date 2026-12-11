import { readFileSync } from 'node:fs'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { defineComponent } from 'vue'
import { createMemoryHistory, createRouter, RouterView } from 'vue-router'
import { afterEach, describe, expect, it, vi } from 'vitest'
import AuthExperienceShell from '@/components/auth/AuthExperienceShell.vue'
import { authApi } from '@/api/auth'
import { portalAutoSignal, portalSites } from '@/components/auth/factoryPortalScene'

vi.mock('@/api/auth', () => ({ authApi: { organizationCatalog: vi.fn() } }))
enableAutoUnmount(afterEach)
afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); vi.resetAllMocks() })

const read = (path: string) => readFileSync(path, 'utf8')
const authPages = ['login', 'register', 'reset-password', 'change-password']
const page = defineComponent({ template: '<h1 tabindex="-1">认证表单</h1>' })
const shell = defineComponent({
  components: { AuthExperienceShell, RouterView },
  template: '<AuthExperienceShell><RouterView /></AuthExperienceShell>',
})

async function mountAuth(initial = '/login') {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: authPages.map(name => ({ name, path: `/${name}`, component: page })),
  })
  await router.push(initial)
  return { router, wrapper: mount(shell, { attachTo: document.body, global: { plugins: [router] } }) }
}

describe('authentication layout boundary', () => {
  it('limits the persistent layout to the four authentication routes', () => {
    const source = read('src/components/layout/AppShell.vue')
    expect(source).toContain(`['${authPages.join("', '")}']`)
    expect(source).toMatch(/<AuthExperienceShell v-if="isAuthExperience">\s*<RouterView\s*\/>\s*<\/AuthExperienceShell>/)
    expect(source).toMatch(/v-else-if="isFullPage"[^>]*>\s*<RouterView\s*\/>/)
  })

  it('keeps the shell, redirect and focus while switching routes and hides the segmenter on password routes', async () => {
    const { router, wrapper } = await mountAuth('/login?redirect=%2Fwork')
    const nav = wrapper.get('nav[aria-label="认证入口"]')
    const brand = wrapper.get('.ng-brand').element
    expect(nav.get('[aria-current="page"]').text()).toBe('企业登录')
    expect(wrapper.get('a[href="#auth-content"]').text()).toBe('跳到表单')
    await nav.get('[aria-current="page"]').trigger('keydown', { key: 'ArrowRight' })
    await flushPromises()
    expect(router.currentRoute.value).toMatchObject({ name: 'register', query: { redirect: '/work' } })
    expect(nav.get('[aria-current="page"]').text()).toBe('申请账号')
    expect(document.activeElement).toBe(wrapper.get('h1').element)
    expect(wrapper.get('.ng-brand').element).toBe(brand)
    for (const name of ['reset-password', 'change-password']) {
      await router.push({ name })
      await flushPromises()
      expect(wrapper.find('nav[aria-label="认证入口"]').exists()).toBe(false)
    }
  })

  it.each(['ready', 'empty', 'unavailable'])('labels the original collaboration scene from the public catalog: %s', async state => {
    vi.stubGlobal('matchMedia', (query: string) => ({
      matches: query.includes('min-width'),
      addEventListener() {},
      removeEventListener() {},
    }))
    const request = vi.mocked(authApi.organizationCatalog)
    if (state === 'unavailable') request.mockRejectedValue(new Error('offline'))
    else request.mockResolvedValue({ organizations: state === 'empty' ? [] : [
      { id: 'huakang-a', name: '公开厂区甲', factory_id: 'huakang-a', departments: [] },
      { id: 'huaxing', name: '公开厂区乙', factory_id: 'huaxing', departments: [] },
      { id: 'group-management', name: '集团总务', factory_id: '', departments: [] },
      { id: 'internal-office', name: '其他职能部门', factory_id: '', departments: [] },
    ] })
    const { wrapper } = await mountAuth()
    await flushPromises()
    const graphic = wrapper.get('.ng-art [role="group"]')
    expect(graphic.element.tagName).toBe('svg')
    expect(graphic.find('[data-face="tower-inner-0"]').exists()).toBe(true)
    expect(graphic.find('[data-face="lower-plane"]').exists()).toBe(true)
    expect(request).toHaveBeenCalledOnce()
    expect(graphic.findAll('[data-factory-id]').map(site => site.text()))
      .toEqual(state === 'ready' ? ['集团总务', '公开厂区甲', '公开厂区乙'] : [])
    expect(graphic.attributes('aria-label'))
      .toBe(state === 'ready' ? '分层玻璃平台与组织协作示意：集团总务、公开厂区甲、公开厂区乙。' : '华登集团分层玻璃平台协作示意')
    expect(graphic.findAll('button')).toHaveLength(state === 'ready' ? 3 : 0)
  })

  it('previews, pins and clears a factory signal without switching routes', async () => {
    vi.stubGlobal('matchMedia', (query: string) => ({
      matches: query.includes('min-width'),
      addEventListener() {},
      removeEventListener() {},
    }))
    vi.mocked(authApi.organizationCatalog).mockResolvedValue({ organizations: [
      { id: 'huakang-a', name: '公开厂区甲', factory_id: 'huakang-a', departments: [] },
    ] })
    const { wrapper, router } = await mountAuth()
    await flushPromises()
    const scene = wrapper.get('.ng-portal-art')
    const site = scene.get('button[aria-label="演示公开厂区甲的协作信号"]')
    const outside = wrapper.get('.ng-form-region')
    expect(scene.find('circle.ng-portal-circle').exists()).toBe(true)
    // JSDOM does not assign keyboard modality to focus inside foreignObject.
    const matches = site.element.matches.bind(site.element)
    vi.spyOn(site.element, 'matches').mockImplementation(selector =>
      selector === ':focus-visible' || matches(selector))
    await site.trigger('focus')
    expect(scene.attributes('data-preview')).toBe('huakang-a')
    expect(scene.get('.ng-portal-link').attributes('data-emphasis')).toBe('true')
    expect(scene.find('.ng-portal-pin').exists()).toBe(false)
    await site.trigger('click')
    await site.trigger('blur')
    expect(site.attributes('aria-pressed')).toBe('true')
    expect(scene.attributes('data-preview')).toBe('huakang-a')
    expect(scene.find('[data-factory-id="huakang-a"] .ng-portal-pin').exists()).toBe(true)
    await outside.trigger('keydown', { key: 'Escape', isComposing: true })
    expect(site.attributes('aria-pressed')).toBe('true')
    await outside.trigger('keydown', { key: 'Escape' })
    expect(site.attributes('aria-pressed')).toBe('false')
    expect(scene.attributes('data-preview')).toBeUndefined()
    expect(scene.find('.ng-portal-pin').exists()).toBe(false)
    expect(router.currentRoute.value.name).toBe('login')
    await site.trigger('pointerenter')
    expect(scene.attributes('data-preview')).toBe('huakang-a')
    await outside.trigger('keydown', { key: 'Escape' })
    expect(scene.attributes('data-preview')).toBeUndefined()
  })

  it('replays the auto signal each time a single published site is reached', () => {
    const site = portalSites.find(site => site.id === 'huakang-a')!
    expect(portalAutoSignal(.4, [])).toEqual({ id: '', progress: 1 })
    const first = portalAutoSignal(site.turn + .026, [site])
    expect(first.id).toBe('huakang-a')
    expect(first.progress).toBeGreaterThan(0)
    expect(first.progress).toBeLessThan(1)
    expect(portalAutoSignal(site.turn + .25, [site]).progress).toBe(1)
    const nextLap = portalAutoSignal(site.turn + 1.026, [site])
    expect(nextLap.id).toBe(first.id)
    expect(nextLap.progress).toBeCloseTo(first.progress)
  })

  it('uses the homepage logo image on narrow screens without a pause control', async () => {
    vi.stubGlobal('matchMedia', () => ({ matches: false, addEventListener() {}, removeEventListener() {} }))
    vi.spyOn(document, 'hidden', 'get').mockReturnValue(false)
    vi.mocked(authApi.organizationCatalog).mockResolvedValue({ organizations: [
      { id: 'huakang-a', name: '公开厂区甲', factory_id: 'huakang-a', departments: [] },
    ] })
    const { wrapper } = await mountAuth()
    await flushPromises()
    const brand = wrapper.get('.ng-brand')
    const logo = brand.get('.ng-logo img')
    const scene = wrapper.get('.ng-portal-art')
    expect(logo.attributes('src')).toBe('/brand/huadeng_group_dynamic_logo_topbar.svg')
    expect(logo.attributes('alt')).toBe('')
    expect(brand.findAll('button')).toHaveLength(0)
    expect(scene.find('canvas').exists()).toBe(false)
    expect(scene.find('.ng-portal-orbit-pulses').exists()).toBe(false)
    expect(scene.get('.ng-portal-compact-name').text()).toBe('公开厂区甲')
    expect(scene.attributes('data-running')).toBe('true')
  })

  it('pauses the factory scene while the page is hidden and resumes when visible', async () => {
    vi.stubGlobal('matchMedia', (query: string) => ({
      matches: query.includes('min-width'),
      addEventListener() {},
      removeEventListener() {},
    }))
    const hidden = vi.spyOn(document, 'hidden', 'get').mockReturnValue(false)
    const { wrapper } = await mountAuth()
    await flushPromises()
    const scene = wrapper.get('.ng-portal-art')
    expect(scene.attributes('data-running')).toBe('true')

    hidden.mockReturnValue(true)
    document.dispatchEvent(new Event('visibilitychange'))
    await flushPromises()
    expect(scene.attributes('data-running')).toBe('false')

    hidden.mockReturnValue(false)
    document.dispatchEvent(new Event('visibilitychange'))
    await flushPromises()
    expect(scene.attributes('data-running')).toBe('true')
  })

  it('keeps the factory scene static when the user prefers reduced motion', async () => {
    vi.stubGlobal('matchMedia', (query: string) => ({
      matches: query.includes('prefers-reduced-motion'),
      addEventListener() {},
      removeEventListener() {},
    }))
    vi.spyOn(document, 'hidden', 'get').mockReturnValue(false)
    const { wrapper } = await mountAuth()
    await flushPromises()
    expect(wrapper.get('.ng-portal-art').attributes('data-running')).toBe('false')
  })

  it('keeps the startup status and retry affordance before the app mounts', () => {
    const boot = read('index.html')
    expect(boot).toContain('正在准备工作空间')
    expect(boot).toContain('id="boot-retry"')
    expect(boot).toContain('}},12000)')
  })
})
