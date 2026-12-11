import { readFileSync } from 'node:fs'
import { mount, type VueWrapper } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { nextTick, ref } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import { afterEach, describe, expect, it, vi } from 'vitest'
import DashboardView from '@/views/DashboardView.vue'
import { crossFactoryItems, moduleHealth, overviewMetrics } from '@/data/enterpriseMock'
import { useAppStore } from '@/stores/app'
import { useAuthStore } from '@/stores/auth'
import { useWorkCenterStore } from '@/stores/workCenter'
import { workCenterApi } from '@/api/workCenter'
import { entry, snap } from '@/features/work-center/__tests__/fixtures'
import { revealTarget } from '@/features/assistant/anchors'
import { commandKey, auroraKey } from '@/components/aurora/scope'
import FocusPanel from '@/components/aurora/FocusPanel.vue'

const page = { template: '<div />' }
let wrapper: VueWrapper
async function openDashboard() {
  const pinia = createPinia()
  setActivePinia(pinia)
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/', name: 'dashboard', component: page },
      ...['notifications', 'tools', 'workbench'].map((name) => ({ path: '/' + name, name, component: page })),
      { path: '/modules/:department', name: 'modules-department', component: page },
      { path: '/:pathMatch(.*)*', name: 'fallback', component: page },
    ],
  })
  await router.push('/')
  const show = vi.fn()
  wrapper = mount(DashboardView, {
    attachTo: document.body,
    global: {
      plugins: [pinia, router],
      provide: { [commandKey as symbol]: show, [auroraKey as symbol]: ref(true) },
    },
  })
  return { app: useAppStore(), center: useWorkCenterStore(), show }
}
afterEach(() => {
  wrapper?.unmount()
  localStorage.clear()
  vi.restoreAllMocks()
})

describe('dashboard surfaces and data boundaries', () => {
  it('keeps the containing ancestor separate, the heading unique and artwork decorative', async () => {
    await openDashboard()
    expect(wrapper.find('.dashboard-page-container > [data-home-experience="aurora-v5"]').exists()).toBe(true)
    expect(wrapper.findAll('h1')).toHaveLength(1)
    expect(wrapper.get('.dn-seal').attributes('aria-hidden')).toBe('true')
    expect(wrapper.get('.dn-seal img').attributes('alt')).toBe('')
    expect(wrapper.find('[data-dashboard-ui]').exists()).toBe(false)
    expect(wrapper.find('[data-portal-ui]').exists()).toBe(false)
    expect(wrapper.findAll('[data-yl-help]').map((el) => el.attributes('data-yl-help'))).toEqual([
      'portal.overview',
      'portal.dashboard.header',
      'portal.dashboard.examples',
      'portal.dashboard.factories',
    ])
  })
  it('replaces unavailable controls with working search and a real inbox link', async () => {
    const { show } = await openDashboard()
    expect(wrapper.text()).not.toMatch(/本周|导出报表|全局业务搜索暂未接入/)
    await wrapper.get('.st-find').trigger('click')
    expect(show).toHaveBeenCalledWith(wrapper.get('.st-find').element)
    expect(wrapper.get('.av-foot a').attributes('href')).toBe('/notifications')
    expect(wrapper.get('.av-examples h2').text()).toContain('非实时数据')
  })
  it('shows the action, object, latest progress and unfiltered shortcuts without marking anything read', async () => {
    const patch = vi.spyOn(workCenterApi, 'patch')
    const { center } = await openDashboard()
    const row = {
      ...entry('kk'), module: 'position_reviews', title: '核对岗位与权限', stage_label: '核对岗位与权限',
      updated_at: '2026-09-28T01:45:00Z',
      latest_activity: { kind: 'comment' as const, actor_name: '张工', summary: '张工 补充了岗位说明', occurred_at: '2026-09-28T01:45:00Z' },
    }
    const snapshot = snap([row, entry('more')])
    Object.assign(snapshot.summary, { recent_activity_total: 4, info_unread_total: 1, waiting_total: 2 })
    center.bell = snapshot
    await nextTick()
    const first = wrapper.get('.av-tasks li:first-child')
    expect(first.get('strong').text()).toBe('核对岗位与权限 · kk')
    expect(first.text().match(/核对岗位与权限/g)).toHaveLength(1)
    expect(first.get('small').text()).toContain('华康C → 华康A')
    expect(first.get('small').text()).toContain('张工 补充了岗位说明')
    expect(first.get('time').text()).toBe('15 分钟前')
    expect(first.get('time').attributes('title')).toContain('2026-09-28 09:45:00')
    expect(wrapper.findAll('.av-focus-shortcuts a').map(link => [link.text(), link.attributes('href')])).toEqual([
      ['今日进展 4', '/notifications?view=activity'],
      ['未读知会 1', '/notifications?view=info&unread=1'],
      ['我在等待 2', '/notifications?view=waiting'],
    ])
    await wrapper.get('.st-rest').trigger('click')
    expect(patch).not.toHaveBeenCalled()
    expect(center.bell.items[0]?.personal.read_state).toBe('unread')
  })
  it('keeps all four original labels, literal values, details and distinct noninteractive icons', async () => {
    await openDashboard()
    const cards = wrapper.findAll('.av-metrics article')
    expect(cards).toHaveLength(4)
    expect(cards.map((c) => c.get('strong').text())).toEqual(['128', '46', '9', '17'])
    expect(new Set(cards.map((c) => c.get('svg').html())).size).toBe(4)
    cards.forEach((c, i) => {
      expect(c.get('h4').text()).toBe(overviewMetrics[i]!.label)
      expect(c.get('p').text()).toBe(overviewMetrics[i]!.detail)
      expect(c.find('a,button,[role=button],[tabindex]').exists()).toBe(false)
    })
  })
  it('tracks the selected factory and only highlights an existing sample', async () => {
    const { app } = await openDashboard()
    const current = () => wrapper.findAll('.av-factories [data-current=true]')
    expect(wrapper.get('h1').text()).toBe('集团工作台')
    expect(current()).toHaveLength(0)
    app.setActiveFactory('huadeng')
    await nextTick()
    expect(wrapper.get('h1').text()).toBe('华登 工作台')
    expect(current()).toHaveLength(1)
    expect(current()[0]!.text()).toContain('华登')
    expect(current()[0]!.get('[role=img]').attributes('aria-label')).toContain('92 分 / 100')
    for (const factory of ['huakang-c', 'huakang-d', 'group'] as const) {
      app.setActiveFactory(factory)
      await nextTick()
      expect(current()).toHaveLength(0)
      expect(wrapper.findAll('.av-factories article')).toHaveLength(4)
      expect(wrapper.get('.av-factories').text()).not.toMatch(/华康[CD]/)
    }
  })
  it('keeps the timeline ordered and connected using content height, with readable module percentages', async () => {
    await openDashboard()
    const timeline = wrapper.findAll('.av-extras ol li')
    expect(timeline.map((li) => li.get('strong').text())).toEqual(crossFactoryItems.map((x) => x.title))
    expect(timeline.map((li) => li.get('p').text())).toEqual(crossFactoryItems.map((x) => x.meta))
    expect(wrapper.find('.av-extras ol :is(button,a)').exists()).toBe(false)
    const css = readFileSync('src/components/aurora/workspace.css', 'utf8')
    expect(css).toMatch(/li:not\(:last-child\)::before\s*\{[^}]*top:[^}]*bottom:/)
    expect(
      wrapper
        .findAll('[role=progressbar]')
        .map((el) => [el.attributes('aria-label'), Number(el.attributes('aria-valuenow'))]),
    ).toEqual(moduleHealth.map((x) => [x.name + '模块健康度示例', x.value]))
    expect(wrapper.findAll('.av-health strong').map((el) => el.text())).toEqual(
      moduleHealth.map((x) => x.value + '%'),
    )
  })
  it('isolates example preferences by user and allows a temporary help reveal without replacing the choice', async () => {
    await openDashboard()
    const auth = useAuthStore()
    auth.currentUser = { id: 'one' } as NonNullable<typeof auth.currentUser>
    await nextTick()
    const toggle = wrapper.get('.av-examples button')
    expect(toggle.attributes('aria-expanded')).toBe('true')
    await toggle.trigger('click')
    expect(toggle.attributes('aria-expanded')).toBe('false')
    const el = wrapper.get('.av-factories').element as HTMLElement
    Object.defineProperty(el, 'getClientRects', {
      value: () => (el.closest('[style*="display: none"]') ? [] : [{}]),
    })
    el.scrollIntoView = vi.fn()
    vi.stubGlobal('matchMedia', () => ({ matches: true }))
    try {
      expect(await revealTarget('portal.dashboard.factories')).toBe(el)
    } finally {
      vi.unstubAllGlobals()
    }
    expect(toggle.attributes('aria-expanded')).toBe('true')
    expect(el.scrollIntoView).toHaveBeenCalledOnce()
    auth.currentUser.id = 'two'
    await nextTick()
    expect(toggle.attributes('aria-expanded')).toBe('true')
    auth.currentUser.id = 'one'
    await nextTick()
    expect(toggle.attributes('aria-expanded')).toBe('false')
  })
  it('scopes animation, provides a static composition, and honors both media preferences', () => {
    const css = readFileSync('src/components/aurora/aurora.css', 'utf8').replaceAll("'", '"').replace(/:\s+/g, ':')
    expect(css).toContain('[data-home-experience="aurora-v5"]')
    expect(css).toContain('[data-home-motion="expressive"]')
    expect(css).toContain('prefers-reduced-motion:reduce')
    expect(css).toContain('prefers-reduced-transparency:reduce')
    expect(css).toContain('pointer-events:none')
    expect(css).not.toMatch(/transition:\s*all\b|(?:^|\n)(?:body|:root|button|h1)\s*[{,]/)
    expect(css).not.toMatch(/\.av-page\s*\{[^}]*opacity:\s*0/)
  })
})

describe('authorized work summary', () => {
  it('shows loading, genuine empty, stale, partial and failed sync distinctly', async () => {
    const { center } = await openDashboard()
    const text = () => wrapper.get('.av-focus').text()
    expect(text()).toContain('正在同步')
    expect(wrapper.find('#av-focus-title b').exists()).toBe(false)
    center.bell = snap([])
    await nextTick()
    expect(wrapper.get('#av-focus-title b').text()).toBe('0')
    expect(text()).not.toContain('正在同步')
    center.bell.health.status = 'partial'
    center.bell.health.unavailable_sources = ['molding']
    await nextTick()
    expect(text()).toContain('暂时无法同步')
    center.bell.health.status = 'stale'
    await nextTick()
    expect(text()).toContain('上次结果')
    center.error = '当前权限已变化'
    center.bell = null
    await nextTick()
    expect(text()).toContain('当前权限已变化')
    expect(wrapper.find('#av-focus-title b').exists()).toBe(false)
    expect(text()).toContain('重新同步')
  })
  it('uses the bell total, preserves server order, shows cross-factory scope and never writes on display', async () => {
    const { center } = await openDashboard()
    const patch = vi.spyOn(center, 'patch'),
      refresh = vi.spyOn(center, 'refresh')
    center.snapshot = snap([])
    center.bell = snap(Array.from({ length: 8 }, (_, i) => ({ ...entry(String(i)), title: '合成事项 ' + i })))
    center.bell.summary.actionable_total = 31
    await nextTick()
    expect(wrapper.get('#av-focus-title b').text()).toBe('31')
    const rows = wrapper.findAll('.av-tasks button')
    expect(rows).toHaveLength(5)
    expect(rows[0]!.text()).toContain('合成事项 0')
    expect(rows[0]!.text()).toContain('华康C → 华康A')
    await rows[0]!.trigger('focus')
    await rows[0]!.trigger('mouseenter')
    expect(patch).not.toHaveBeenCalled()
    expect(refresh).not.toHaveBeenCalled()
  })
  it('keeps snoozed responsibility in the count even when the focus list is empty', async () => {
    const { center } = await openDashboard()
    const row = entry()
    row.personal.snoozed_until = '2099-01-01T00:00:00Z'
    center.bell = snap([row])
    center.bell.summary.snoozed_total = 1
    await nextTick()
    expect(wrapper.get('#av-focus-title b').text()).toBe('1')
    expect(wrapper.find('.av-tasks').exists()).toBe(false)
    expect(wrapper.get('.av-focus').text()).toContain('稍后提醒')
  })
  it('does not expose cached tasks when disabled', async () => {
    const { center } = await openDashboard()
    center.bell = snap()
    const panel = mount(FocusPanel, { props: { enabled: false }, global: { plugins: [wrapper.vm.$router] } })
    expect(panel.text()).toContain('未启用')
    expect(panel.text()).not.toContain('审核啤办单')
    panel.unmount()
  })
})
