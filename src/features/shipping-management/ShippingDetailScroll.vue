<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'

const viewport = ref<HTMLDivElement>()
let observer: ResizeObserver | undefined

function scrollToEdge(end: boolean) {
  const view = viewport.value
  if (view) view.scrollLeft = end ? view.scrollWidth - view.clientWidth : 0
}

function measure() {
  const view = viewport.value
  if (!view) return
  // A merged contract can span several rows. Only the headers always have all columns.
  const columnWidth = (name: string) =>
    view.querySelector(`thead th[data-pin="${name}"]`)?.getBoundingClientRect().width ?? 0
  const customerLeft = columnWidth('number')
  const contractLeft = customerLeft + columnWidth('customer')
  const pinnedWidth = contractLeft + columnWidth('contract')
  view.style.setProperty('--customer-left', `${customerLeft}px`)
  view.style.setProperty('--contract-left', `${contractLeft}px`)
  view.style.scrollPaddingInlineStart = `${pinnedWidth}px`
}

onMounted(() => {
  const view = viewport.value
  if (!view) return
  measure()
  if (typeof ResizeObserver === 'undefined') return
  observer = new ResizeObserver(measure)
  observer.observe(view)
  for (const header of view.querySelectorAll('thead th[data-pin]')) observer.observe(header)
  const table = view.querySelector('table')
  if (table) observer.observe(table)
})
onBeforeUnmount(() => observer?.disconnect())
</script>

<template>
  <div class="min-w-0">
    <div ref="viewport" role="region" aria-label="出货明细，横向滚动查看更多列"
      class="detail-viewport isolate overflow-x-auto" tabindex="0"
      @keydown.home.self.prevent="scrollToEdge(false)" @keydown.end.self.prevent="scrollToEdge(true)">
      <slot />
    </div>
  </div>
</template>

<style scoped>
.detail-viewport :deep([data-pin]) {
  position: sticky;
  left: 0;
  z-index: 1;
}
.detail-viewport :deep([data-pin="customer"]) { left: var(--customer-left); }
.detail-viewport :deep([data-pin="contract"]) { left: var(--contract-left); }
.detail-viewport :deep(:is([data-pin="contract"], [data-pin="summary"])) {
  box-shadow: 1px 0 #b9d9ce, 4px 0 5px -3px #064e3b2b;
}
@container (width < 520px) {
  .detail-viewport :deep(td[data-pin="customer"]),
  .detail-viewport :deep(td[data-pin="customer"] > div),
  .detail-viewport :deep(td[data-pin="contract"] > input) {
    width: 24cqi;
    min-width: 0;
  }
  .detail-viewport :deep(th[data-pin="contract"]) { white-space: normal; }
}
</style>
