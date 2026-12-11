import type { HomeMotion } from '@/composables/useHomeAppearance'
import type { RouteMotionCoordinator } from './createRouteMotionCoordinator'

export function hasPortalArrival(owner: HTMLElement) {
  return !!owner.querySelector('[data-rr-sidebar-artwork], [data-rr-sidebar-shelf]')
}

type PlayArtwork = () => (() => void) | undefined
const ease = 'cubic-bezier(0.16, 1, 0.3, 1)'

export function createSidebarPortalArrival(effects: RouteMotionCoordinator) {
  const artworks = new WeakMap<HTMLElement, PlayArtwork>()
  let playing = false

  function register(element: HTMLElement, play: PlayArtwork) {
    artworks.set(element, play)
    return () => { if (artworks.get(element) === play) artworks.delete(element) }
  }

  function play(token: number, owner: HTMLElement, mode: HomeMotion, committedAt: number) {
    const budget = 345 - (performance.now() - committedAt)
    if (!effects.current(token) || mode !== 'expressive' || budget < 100 || !owner.isConnected) return
    const artwork = owner.querySelector<HTMLElement>('[data-rr-sidebar-artwork]')
    const shelf = owner.querySelector<HTMLElement>('[data-rr-sidebar-shelf]')
    if (!artwork && !shelf) return

    playing = true
    effects.own(token, () => { playing = false })
    const finish = () => effects.finish(token)
    const cards = Array.from(shelf?.querySelectorAll<HTMLElement>(':scope > .av-tile, :scope > .portal-module-grid > .st-row') ?? [])
    const top = document.querySelector('[data-rr-motion-topbar]')?.getBoundingClientRect().bottom ?? 0
    const visible = cards.filter(card => {
      const r = card.getBoundingClientRect()
      return r.height > 0 && r.bottom > top && r.top < window.innerHeight
    }).slice(0, 8)
    const noFade = window.matchMedia?.('(prefers-reduced-transparency: reduce)').matches
    for (const [index, card] of visible.entries()) {
      const delay = Math.min(index * 38, 114, budget - 100)
      effects.animate(token, card, [
        { translate: '0 26px', opacity: noFade ? 1 : 0.38 },
        { translate: '0 0', opacity: 1 },
      ], { delay, duration: Math.min(235, budget - delay), easing: ease, fill: 'backwards' })
    }

    // Opted-in artwork uses its own hover engine. Never animate the entire page,
    // business controls, or offscreen cards.
    const stopArtwork = artwork && artworks.get(artwork)?.()
    if (stopArtwork) effects.own(token, stopArtwork)
    const hide = () => { if (document.hidden) finish() }
    document.addEventListener('visibilitychange', hide)
    effects.own(token, () => document.removeEventListener('visibilitychange', hide))
    effects.timeout(token, stopArtwork ? 4200 : budget, finish)
  }

  return { register, play, active: () => playing }
}
