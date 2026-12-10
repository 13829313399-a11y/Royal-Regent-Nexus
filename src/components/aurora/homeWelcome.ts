import { BUSINESS_TIME_ZONE } from '@/lib/dateTime'
import { START_LOCATION, type Router } from 'vue-router'

const clock = new Intl.DateTimeFormat('zh-CN', {
  timeZone: BUSINESS_TIME_ZONE, year: 'numeric', month: 'numeric', day: 'numeric',
  weekday: 'long',
})

export function welcomeAt(now: Date) {
  const parts = Object.fromEntries(clock.formatToParts(now).map(p => [p.type, p.value]))
  const date = `${parts.year}年${parts.month}月${parts.day}日`
  return { date, caption: `${date}  ·  ${parts.weekday}` }
}

export type WelcomeMode = 'full' | 'brief'
let pending: WelcomeMode | undefined

export function installHomeWelcome(router: Router) {
  return router.afterEach((to, from, failure) => {
    if (!failure) noteHomeNavigation(to.name === 'dashboard', from.name, from === START_LOCATION)
  })
}

// Only the immediately following dashboard mount can consume this navigation.
export function noteHomeNavigation(home: boolean, from: string | symbol | null | undefined, initial: boolean) {
  pending = undefined
  if (!home) return
  if (from === 'login' || from === 'change-password') pending = 'full'
  else if (initial) pending = 'brief'
}

export function takeHomeWelcome(userId: string, date: string): WelcomeMode | undefined {
  const mode = pending
  pending = undefined
  if (!mode || !userId) return
  const key = 'rrn:home-welcome:' + encodeURIComponent(userId)
  try {
    if (mode === 'brief' && localStorage.getItem(key) === date) return
    localStorage.setItem(key, date)
  } catch {
    // Without storage, skip the daily cue rather than replaying on every reload.
    if (mode === 'brief') return
  }
  return mode
}
