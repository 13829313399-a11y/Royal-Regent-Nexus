// In a scrolled directory the header and the end of the grid can both be off-screen.
// Reserve one real row. Reuse it while moving between entries so the pointer keeps its target.
function scroller(el: HTMLElement) {
  for (let p = el.parentElement; p; p = p.parentElement) {
    if (/auto|scroll/.test(getComputedStyle(p).overflowY) && p.scrollHeight > p.clientHeight) return p
  }
  return document.scrollingElement as HTMLElement
}
export function releaseSpace(host: HTMLElement, keep?: HTMLElement) {
  const gap = host.querySelector<HTMLElement>('.mp-space')
  if (!gap || gap.hidden) return
  const anchor = keep ?? host.querySelector<HTMLElement>('.st-row[data-presenting="true"]')
  const y = anchor?.getBoundingClientRect().top
  const scroll = scroller(host)
  gap.hidden = true
  if (anchor && y !== undefined)
    scroll.scrollTo({ top: scroll.scrollTop + anchor.getBoundingClientRect().top - y, behavior: 'instant' })
}
export function reserveSpace(
  host: HTMLElement,
  card: HTMLElement,
  top: number,
  gap: number,
  min: number,
  desired: number,
  needed: boolean,
  active: boolean,
  reduced: boolean,
) {
  const space = host.querySelector<HTMLElement>('.mp-space')
  if (!space) return
  if (!space.hidden) {
    const r = space.getBoundingClientRect()
    if (
      !active ||
      (r.top >= top - 1 && r.bottom <= innerHeight && Math.abs(r.width - Number(space.dataset.width)) < 1)
    )
      return r
    releaseSpace(host)
  }
  if (!needed || !active) return
  const scroll = scroller(host)
  const cards = Array.from(host.querySelectorAll<HTMLElement>('.st-row'))
  const lines = [...new Set(cards.map((c) => c.offsetTop))]
  const index = lines.indexOf(card.offsetTop)
  const start = card.getBoundingClientRect()
  const below = innerHeight - start.bottom - gap - 10
  const before = start.top - top - gap
  const above = below < min && before > below
  const h = Math.max(min, Math.min(desired, above ? before : below))
  const positions = cards.map((c) => c.getBoundingClientRect().top)
  space.style.gridRow = String(index + (above ? 1 : 2))
  space.style.gridColumn = '1 / -1'
  space.style.height = h + 'px'
  space.hidden = false
  space.dataset.width = String(space.getBoundingClientRect().width)
  // Pin the trigger before the next measurement, even when the page uses smooth scrolling.
  const shift = card.getBoundingClientRect().top - start.top
  const slot = space.getBoundingClientRect()
  // On a short screen the centered trigger can leave too little room on either
  // side. Move only as far as necessary to keep the reserved row in view.
  const adjust = Math.min(0, slot.top - shift - top - 2) + Math.max(0, slot.bottom - shift - innerHeight + 3)
  scroll.scrollTo({ top: scroll.scrollTop + shift + adjust, behavior: 'instant' })
  if (!reduced)
    cards.forEach((c, i) => {
      const dy = positions[i]! - c.getBoundingClientRect().top - adjust
      if (Math.abs(dy) > 1)
        c.animate([{ translate: '0 ' + dy + 'px' }, { translate: '0 0' }], {
          duration: 240,
          easing: 'cubic-bezier(.2,.8,.3,1)',
        })
    })
  return space.getBoundingClientRect()
}
