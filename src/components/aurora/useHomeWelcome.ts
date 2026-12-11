import { onBeforeUnmount, onMounted, ref, watch, type Ref } from 'vue'
import type { HomeMotion } from '@/composables/useHomeAppearance'
import { takeHomeWelcome, welcomeAt, type WelcomeMode } from './homeWelcome'

const settle = 'cubic-bezier(.19,.78,.18,1)'

export function useHomeWelcome(
  user: Ref<string>, factory: Ref<string>, motion: Ref<HomeMotion>,
  unfold: () => (() => void) | undefined,
) {
  const board = ref<HTMLElement>()
  const clock = ref(welcomeAt(new Date()))
  let timer = 0
  let frame = 0
  let cancel: (() => void) | undefined
  function updateClock() { clock.value = welcomeAt(new Date()) }
  function stop() {
    cancelAnimationFrame(frame)
    cancel?.()
    cancel = undefined
  }
  function play(mode: WelcomeMode) {
    stop()
    const root = board.value
    if (!root || !root.animate || motion.value !== 'expressive' || document.hidden ||
        window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) return
    const full = mode === 'full'
    const opaque = window.matchMedia?.('(prefers-reduced-transparency: reduce)').matches
    const animations: Animation[] = []
    const animate = (node: Element | null, frames: Keyframe[], duration: number, delay = 0, easing = settle) => {
      if (node) animations.push(node.animate(frames, { duration, delay, easing, fill: 'backwards' }))
    }
    const lift = (node: Element | null, y: number, delay: number, duration: number) =>
      animate(node, [{ translate: '0 ' + y + 'px', opacity: opaque ? 1 : .38 }, { translate: '0 0', opacity: 1 }], duration, delay)

    const stopSeal = full ? unfold() : undefined
    const top = root.closest('.app-shell')?.querySelector('[data-rr-motion-topbar]') ?? null
    if (full) animate(top, [{ opacity: opaque ? 1 : .65 }, { opacity: 1 }], 240)
    animate(root.querySelector('.dn-seal'), [
      { scale: full ? '.87' : '.97', rotate: full ? '-9deg' : '-2deg' },
      { scale: full ? '1.035' : '1', rotate: '1deg', offset: .55 },
      { scale: '1', rotate: '0deg' },
    ], full ? 1120 : 460, 0, 'cubic-bezier(.32,.05,.19,1)')
    if (!opaque) {
      animate(root.querySelector('.welcome-trace'), [
        { rotate: '-55deg', opacity: 0 }, { opacity: 1, offset: .35 },
        { rotate: '65deg', opacity: 0 },
      ], full ? 1150 : 490, 0, 'ease-in-out')
      animate(root.querySelector('.welcome-light'), [
        { translate: '-110% 0', opacity: 0 },
        { opacity: full ? 1 : .52, offset: .4 },
        { translate: '145% 0', opacity: 0 },
      ], full ? 1020 : 480, full ? 95 : 0, 'ease-in-out')
      animate(root.querySelector('.welcome-halo'), [
        { opacity: 0 }, { opacity: full ? 1 : .55, offset: .45 }, { opacity: 0 },
      ], full ? 1190 : 500, 0, 'ease-in-out')
    }
    const copy = root.querySelector('.st-cover header > div')
    lift(copy?.firstElementChild ?? null, 5, 0, full ? 410 : 220)
    lift(copy?.querySelector('.rr-portal-heading') ?? null, full ? 14 : 5, full ? 105 : 35, full ? 540 : 290)
    lift(copy?.querySelector('p') ?? null, 8, full ? 175 : 55, full ? 480 : 285)
    if (full) {
      const edge = top?.getBoundingClientRect().bottom ?? 0
      const cards = Array.from(root.querySelectorAll('.av-launch-grid > .av-tile')).filter(card => {
        const rect = card.getBoundingClientRect()
        return rect.height && rect.bottom > edge && rect.top < window.innerHeight
      })
      cards.slice(0, 8).forEach((card, i) => lift(card, 18, 235 + i * 55, 495))
    }

    const inputs = ['pointerdown', 'keydown', 'wheel', 'pagehide'] as const
    for (const event of inputs) window.addEventListener(event, stop, { capture: true, passive: true })
    const finish = window.setTimeout(stop, full ? 2200 : 550)
    cancel = () => {
      clearTimeout(finish)
      for (const event of inputs) window.removeEventListener(event, stop, true)
      for (const animation of animations) animation.cancel()
      stopSeal?.()
    }
  }
  function visibility() {
    if (document.hidden) stop()
    else updateClock()
  }
  watch([user, factory, motion], stop, { flush: 'sync' })
  onMounted(() => {
    timer = window.setInterval(updateClock, 30_000)
    document.addEventListener('visibilitychange', visibility)
    const mode = takeHomeWelcome(user.value, clock.value.date)
    if (mode) frame = requestAnimationFrame(() => play(mode))
  })
  onBeforeUnmount(() => {
    stop()
    clearInterval(timer)
    document.removeEventListener('visibilitychange', visibility)
  })
  return { board, clock }
}
