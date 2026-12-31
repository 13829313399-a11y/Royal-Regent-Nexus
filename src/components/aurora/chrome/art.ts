import { models } from '../preview/models'
import type { Directive } from 'vue'
// Use the explicit selection, including group, never the business factory fallback.
export const homeTarget = (factory: string) => ({ path: '/', query: { factory } })
const departments: Record<string, number> = {
  engineering: 3,
  'pmc-warehouse': 4,
  production: 1,
  qa: 5,
  qc: 2,
  'sales-business': 6,
  accounting: 7,
  tools: 8,
}
const assets = import.meta.glob<string>('./art/*.webp', { eager: true, import: 'default', query: '?url' })
export const cover = (id: string) =>
  id === 'shipping' ? '/brand/portal/shipping.svg' : assets['./art/' + (id === 'home' ? 'seal' : 'rest-' + departments[id]) + '.webp']
export const frames = (id: string) => assets['./art/' + departments[id] + '.webp']
export const hasObject = (id: string) =>
  Object.hasOwn(models, id) ||
  [
    'production-plan',
    'molding-sample-production-task',
    'injection-scheduling',
    'three-d-printing',
    'inspection-operations',
    'carton-mark-check',
    'cutting',
    'spray-production',
    'uv-printing',
  ].includes(id)

// Move the artwork inside the target. Bounds and focus stay on the original link.
const dispose = new WeakMap<HTMLElement, () => void>()
export const vLift: Directive<HTMLElement, boolean> = {
  mounted(root) {
    let active: HTMLElement | null = null
    function clear() {
      active?.removeAttribute('data-aim')
      active?.style.removeProperty('--dx')
      active?.style.removeProperty('--dy')
      active = null
    }
    function move(e: PointerEvent) {
      if (
        e.pointerType === 'touch' ||
        e.buttons ||
        !root.closest('[data-home-experience="aurora-v5"]') ||
        root.closest('[data-home-motion=off]')
      )
        return
      const link = e.target instanceof Element ? e.target.closest<HTMLElement>('a,button') : null
      if (link !== active) clear()
      if (!link || !root.contains(link)) return
      active = link
      const r = link.getBoundingClientRect()
      link.dataset.aim = 'true'
      link.style.setProperty('--dx', (((e.clientX - r.left) * 2) / r.width - 1).toFixed(3))
      link.style.setProperty('--dy', (((e.clientY - r.top) * 2) / r.height - 1).toFixed(3))
    }
    root.addEventListener('pointermove', move, { passive: true })
    root.addEventListener('pointerleave', clear)
    root.addEventListener('pointercancel', clear)
    window.addEventListener('blur', clear)
    dispose.set(root, () => {
      clear()
      root.removeEventListener('pointermove', move)
      root.removeEventListener('pointerleave', clear)
      root.removeEventListener('pointercancel', clear)
      window.removeEventListener('blur', clear)
    })
  },
  unmounted(el) {
    dispose.get(el)?.()
    dispose.delete(el)
  },
}
