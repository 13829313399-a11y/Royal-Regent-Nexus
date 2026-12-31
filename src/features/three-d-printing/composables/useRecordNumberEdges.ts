import { ref, watch, type WatchSource } from 'vue'

// A fixed column can turn ¥1230.00 into what looks like 30.00. Mark only
// partially obscured values. The original text stays accessible and selectable.
export function useRecordNumberEdges(sources: WatchSource[]) {
  const region = ref<HTMLElement>()
  watch([region, ...sources], (_, __, cleanup) => {
    const root = region.value
    if (!root || typeof IntersectionObserver === 'undefined' || typeof ResizeObserver === 'undefined') return
    let edges: IntersectionObserver | undefined
    const resize = new ResizeObserver(() => {
      edges?.disconnect()
      // The scroll padding follows the sticky columns at each breakpoint.
      const style = getComputedStyle(root)
      const left = parseFloat(style.scrollPaddingLeft) || 0
      // The action column and the reserved scrollbar gutter both cover the right edge.
      const right = Math.max(parseFloat(style.scrollPaddingRight) || 0, root.offsetWidth - root.clientWidth)
      edges = new IntersectionObserver(entries => {
        for (const { target, boundingClientRect: box, intersectionRect: visible } of entries) {
          const clipped = visible.width > 0 && visible.width < box.width - 0.01
          if (clipped) target.setAttribute('data-cut', visible.left > box.left ? 'left' : 'right')
          else target.removeAttribute('data-cut')
        }
      }, { root, rootMargin: `100% -${right}px 100% -${left}px`, threshold: [0, 0.01, 0.99, 1] })
      root.querySelectorAll('td.numeric > *').forEach(el => edges?.observe(el))
    })
    resize.observe(root)
    cleanup(() => { resize.disconnect(); edges?.disconnect() })
  }, { flush: 'post' })
  return region
}
