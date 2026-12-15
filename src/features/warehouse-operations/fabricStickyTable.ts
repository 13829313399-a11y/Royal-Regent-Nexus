import type { ObjectDirective } from 'vue'

interface StickyTable {
  observer: ResizeObserver
  table: HTMLTableElement | null
  refresh: () => void
}

const stickyTables = new WeakMap<HTMLElement, StickyTable>()

function observeTable(element: HTMLElement, state: StickyTable) {
  const table = element.querySelector<HTMLTableElement>(':scope > table')
  if (table !== state.table) {
    if (state.table) state.observer.unobserve(state.table)
    if (table) state.observer.observe(table)
    state.table = table
  }
  state.refresh()
}

export const vFabricStickyTable: ObjectDirective<HTMLElement, boolean | undefined> = {
  mounted(element, { value }) {
    if (value === false || typeof ResizeObserver === 'undefined') return
    const header = element.closest('.fabric-warehouse-presentation')?.querySelector<HTMLElement>(':scope > .warehouse-header')
    if (!header) return

    const state: StickyTable = {
      observer: new ResizeObserver(() => state.refresh()),
      table: null,
      refresh() {
        const fits = !!state.table && element.clientWidth > 0 && element.scrollWidth <= element.clientWidth
        element.toggleAttribute('data-fabric-sticky-table', fits)
        element.style.setProperty('--fabric-table-sticky-top', header.getBoundingClientRect().height + 'px')
      },
    }
    stickyTables.set(element, state)
    state.observer.observe(element)
    state.observer.observe(header)
    observeTable(element, state)
  },
  updated(element) {
    const state = stickyTables.get(element)
    if (state) observeTable(element, state)
  },
  unmounted(element) {
    stickyTables.get(element)?.observer.disconnect()
    stickyTables.delete(element)
  },
}
