import { nextTick, shallowRef } from 'vue'
import type { HomeMotion } from '@/composables/useHomeAppearance'
import type { RouteMotionCoordinator } from './createRouteMotionCoordinator'
import { observeFrameInput, type SpatialDecoration } from './spatialRenderer'
import { readViewport } from './spatialGeometry'

const settle = 'cubic-bezier(0.22, 0.84, 0.24, 1)'

export function createSidebarSurfaceMotion(effects: RouteMotionCoordinator, getLayer: () => HTMLElement | null) {
  const decoration = shallowRef<SpatialDecoration | null>(null)

  async function play(token: number, owner: HTMLElement, mode: HomeMotion, committedAt: number) {
    const finish = () => effects.finish(token)
    if (!effects.current(token) || !owner.isConnected || mode === 'off') return
    const main = owner.closest<HTMLElement>('#app-content')
    if (!main) return
    const view = readViewport()
    const spacious = mode === 'expressive' && view.width >= 1024 && view.scale === 1
      && !window.matchMedia?.('(prefers-reduced-transparency: reduce)').matches
    const deadline = committedAt + (spacious ? 320 : 145)
    if (deadline - performance.now() < 48) return

    if (!spacious) {
      const heading = owner.querySelector<HTMLElement>('h1, [data-rr-motion-label], h2')
      if (heading) {
        effects.animate(token, heading, [{ opacity: 0.72 }, { opacity: 1 }], {
          duration: Math.max(0, deadline - performance.now()), easing: 'ease-out',
        })
      }
      return
    }

    // A painted plane gives the workspace depth without transforming the live
    // route tree (fixed/sticky UI, flyouts, iframes and virtualized tables).
    const rect = main.getBoundingClientRect()
    const chrome = main.closest('.app-shell')?.querySelector('[data-rr-motion-topbar]')?.getBoundingClientRect()
    const x = Math.max(0, rect.left), y = Math.max(0, rect.top, chrome?.bottom ?? 0)
    const right = Math.min(document.documentElement.clientWidth || view.width, rect.right)
    const bottom = Math.min(view.height, rect.bottom)
    if (right - x < 96 || bottom - y < 48) return
    const surface = { x, y, width: right - x, height: bottom - y }
    decoration.value = {
      token, surface, badge: null, icon: {}, accent: '#4287ad', soft: '#d8f1ff', sidebar: true,
      clip: `polygon(${x}px ${y}px,${right}px ${y}px,${right}px ${bottom}px,${x}px ${bottom}px)`,
    }
    effects.own(token, () => { if (decoration.value?.token === token) decoration.value = null })
    await nextTick()
    if (!effects.current(token)) return
    const layer = getLayer()
    const plane = layer?.dataset.rrSpatialLayer === String(token)
      ? layer.querySelector<HTMLElement>('.rr-sidebar-plane') : null
    const duration = deadline - performance.now()
    if (!plane || duration < 48 || !main.isConnected || !owner.isConnected) { finish(); return }
    effects.own(token, observeFrameInput(main, finish))
    // Router scroll restoration may have already queued a scroll event for the
    // very position we measured. Only end the effect if the viewport moved.
    const scrollX = window.scrollX, scrollY = window.scrollY
    const scroll = (event: Event) => {
      if (window.scrollX !== scrollX || window.scrollY !== scrollY || (event.target instanceof Element && main.contains(event.target))) finish()
    }
    document.addEventListener('scroll', scroll, { passive: true, capture: true })
    effects.own(token, () => document.removeEventListener('scroll', scroll, true))

    const flight = effects.animate(token, plane, [
      { transform: 'perspective(1150px) translate3d(-14px, 4px, -44px) rotateY(7deg)', opacity: 0.9 },
      { offset: 0.62, transform: 'perspective(1150px) translate3d(2px, 0, 1px) rotateY(-0.35deg)', opacity: 0.28 },
      { transform: 'perspective(1150px) translate3d(0, 0, 0) rotateY(0)', opacity: 0 },
    ], { duration, easing: settle })
    if (!flight) { finish(); return }
    effects.animate(token, owner, [{ opacity: 0.65 }, { offset: 0.85, opacity: 1 }, { opacity: 1 }],
      { duration: Math.min(220, duration), easing: settle })
    // Department hero artwork is a known, aria-hidden decorative layer.
    // Its parallax gives the page itself depth without moving labels or links.
    const artwork = owner.querySelector<HTMLElement>('.av-department .st-banner-art[aria-hidden="true"]')
    if (artwork) effects.animate(token, artwork, [
      { transform: 'perspective(1250px) translate3d(-15px, 3px, -38px) rotateY(4deg)' },
      { offset: 0.75, transform: 'translate3d(1px, 0, 0)' },
      { transform: 'none' },
    ], { duration, easing: settle })
    effects.timeout(token, duration, finish)
    void flight.finished.then(finish, finish)
  }

  return { decoration, play }
}
