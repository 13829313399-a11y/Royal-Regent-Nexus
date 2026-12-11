import { afterEach, describe, expect, it, vi } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'
import { installHomeWelcome, noteHomeNavigation, takeHomeWelcome, welcomeAt } from '../homeWelcome'

describe('home welcome', () => {
  afterEach(() => {
    noteHomeNavigation(false, undefined, false)
    vi.restoreAllMocks()
    localStorage.clear()
  })

  it('updates the business date and weekday across midnight', () => {
    expect(welcomeAt(new Date('2026-12-10T15:59:00Z'))).toEqual({
      date: '2026年12月10日', caption: '2026年12月10日  ·  星期四',
    })
    expect(welcomeAt(new Date('2026-12-10T16:00:00Z'))).toEqual({
      date: '2026年12月11日', caption: '2026年12月11日  ·  星期五',
    })
  })

  it('plays once after each explicit login, including the required password change', () => {
    for (const from of ['login', 'change-password', 'login']) {
      noteHomeNavigation(true, from, false)
      expect(takeHomeWelcome('one', 'today')).toBe('full')
      expect(takeHomeWelcome('one', 'today')).toBeUndefined()
      noteHomeNavigation(true, undefined, true)
      expect(takeHomeWelcome('one', 'today')).toBeUndefined()
    }
  })

  it('distinguishes a restored redirect from signing in and ignores failed navigation', async () => {
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: '/', name: 'dashboard', component: {} },
        { path: '/login', name: 'login', component: {} },
        { path: '/blocked', component: {}, beforeEnter: () => false },
      ],
    })
    const stop = installHomeWelcome(router)
    const redirect = router.beforeEach(to => to.name === 'login' ? '/' : true)
    await router.push('/login')
    expect(takeHomeWelcome('one', 'today')).toBe('brief')
    redirect()
    await router.push('/login')
    await router.replace('/')
    await router.push('/blocked')
    expect(takeHomeWelcome('one', 'today')).toBe('full')
    stop()
  })

  it('limits restored visits by account and business date without replaying on internal navigation', () => {
    const open = (id: string, day: string) => {
      noteHomeNavigation(true, undefined, true)
      return takeHomeWelcome(id, day)
    }
    expect(open('one', 'today')).toBe('brief')
    expect(open('one', 'today')).toBeUndefined()
    expect(open('two', 'today')).toBe('brief')
    expect(open('one', 'tomorrow')).toBe('brief')
    noteHomeNavigation(true, 'login', false)
    noteHomeNavigation(false, 'dashboard', false)
    noteHomeNavigation(true, 'department', false)
    expect(takeHomeWelcome('one', 'later')).toBeUndefined()
  })

  it('never requires storage or a welcome animation to open a route', () => {
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => { throw Error('blocked') })
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw Error('blocked') })
    noteHomeNavigation(true, undefined, true)
    expect(takeHomeWelcome('one', 'today')).toBeUndefined()
    noteHomeNavigation(true, 'login', false)
    expect(takeHomeWelcome('one', 'today')).toBe('full')
    noteHomeNavigation(false, 'login', false)
    expect(takeHomeWelcome('one', 'today')).toBeUndefined()
  })
})
