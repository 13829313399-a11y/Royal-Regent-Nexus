<script lang="ts">
// One composited sample per page load prepares the shared glass and 3D layers.
// Never render a second catalog, navigate, or reserve a grid row for this pass.
let previewReady = false
</script>
<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { warmWhenIdle } from '../warm'
import { modelFor } from './models'
import ModuleCard from '@/components/modules/ModuleCard.vue'
import { entryNote } from '@/components/aurora/catalog'
import type { EnterpriseModule } from '@/data/enterpriseMock'
import ModuleFlight from './ModuleFlight.vue'
import { releaseSpace } from './space'
import './preview.css'

const props = defineProps<{ modules: EnterpriseModule[]; motion: string; department: string }>()
const shelf = ref<HTMLElement>()
const current = ref('')
const priming = ref(false)
let cancelPrime = () => {}
// Keep the outgoing object alive until it returns to its own card. Re-entry reverses the flight.
const flying = ref<string[]>([])
const objects = computed(() => props.modules.filter((m) => flying.value.includes(m.id)))
let timer: number | undefined
let pending = ''
function cancel() {
  window.clearTimeout(timer)
  timer = undefined
  pending = ''
}
function show(id: string) {
  cancel()
  if (id) {
    cancelPrime()
    previewReady = true
  }
  current.value = id
  if (id && !flying.value.includes(id)) flying.value.push(id)
}
function returned(id: string) {
  if (id !== current.value) flying.value = flying.value.filter((k) => k !== id)
  if (!flying.value.length && shelf.value) releaseSpace(shelf.value)
}
function target(node: EventTarget | null) {
  if (!(node instanceof Element)) return ''
  const panel = node.closest<HTMLElement>('.mp-frame[data-active="true"]')
  if (panel && shelf.value?.contains(panel)) return panel.dataset.owner || ''
  const row = node.closest<HTMLElement>('.st-row')
  return row && shelf.value?.contains(row) && row.querySelector('.st-row-main')
    ? row.dataset.routeEntryId || ''
    : ''
}
function consider(id: string) {
  if (id === pending && timer !== undefined) return
  cancel()
  if (id === current.value) return
  pending = id
  timer = window.setTimeout(
    () => {
      timer = undefined
      // A slow first paint can delay the queued pointerout beyond the dwell timer.
      if (id && !shelf.value?.querySelector('.st-row[data-route-entry-id="' + CSS.escape(id) + '"]:hover'))
        return
      show(id)
    },
    id ? (current.value ? 125 : 52) : 225,
  )
}
function over(e: PointerEvent) {
  if (e.pointerType === 'touch' || e.buttons) return
  const id = target(e.target)
  if (id !== target(e.relatedTarget)) consider(id)
}
function out(e: PointerEvent) {
  if (e.pointerType !== 'touch' && target(e.target) !== target(e.relatedTarget))
    consider(target(e.relatedTarget))
}
// A second row may lie between the pointer and its preview. While moving through
// that corridor, restart the dwell timer. Stopping on the crossed card still selects it.
let lastY = 0
function crossing(e: PointerEvent) {
  const dy = e.clientY - lastY
  lastY = e.clientY
  if (!dy || !current.value || timer === undefined || e.pointerType === 'touch') return
  const panel = shelf.value?.querySelector<HTMLElement>('.mp-frame[data-active="true"]')
  const origin = shelf.value?.querySelector('[data-route-entry-id="' + CSS.escape(current.value) + '"]')
  if (!panel || !origin) return
  const above = panel.dataset.side === 'above'
  const edge = origin.getBoundingClientRect()
  if (above ? dy < 0 && e.clientY < edge.top : dy > 0 && e.clientY > edge.bottom) {
    const next = pending
    cancel()
    consider(next)
  }
}
function focus(e: FocusEvent) {
  const card = e.target
  if (!(card instanceof HTMLElement) || !card.matches(':focus-visible') || !shelf.value) return
  // Reclaim the previous row before measuring a keyboard target further down the grid.
  releaseSpace(shelf.value, card)
  const rect = card.getBoundingClientRect()
  const top = document.querySelector('.topbar-surface')?.getBoundingClientRect().bottom ?? 68
  if (rect.top < top + 8 || rect.bottom > innerHeight - 8)
    card.scrollIntoView({ block: 'center', behavior: 'instant' })
  show(target(card))
}
function blur(e: FocusEvent) {
  if (!target(e.relatedTarget)) show('')
}
function dismiss() {
  show('')
}
function escape(e: KeyboardEvent) {
  if (e.key === 'Escape') dismiss()
}
function outside(e: PointerEvent) {
  if (e.pointerType === 'touch' || !target(e.target)) dismiss()
}
const touchMode = window.matchMedia?.('(hover:none) and (pointer:coarse)')
onMounted(() => {
  if (!previewReady && !current.value && props.motion !== 'off' && props.modules.length) {
    let start = 0,
      end = 0
    const cancel = warmWhenIdle(() => {
      if (current.value || props.motion === 'off' || document.hidden) return
      priming.value = true
      start = requestAnimationFrame(() => {
        end = requestAnimationFrame(() => {
          priming.value = false
          previewReady = true
        })
      })
    })
    cancelPrime = () => {
      cancel()
      cancelAnimationFrame(start)
      cancelAnimationFrame(end)
      priming.value = false
    }
  }
  touchMode?.addEventListener('change', dismiss)
  window.addEventListener('keydown', escape, true)
  window.addEventListener('blur', dismiss)
  window.addEventListener('pointerdown', outside, true)
  document.addEventListener('visibilitychange', dismiss)
})
onBeforeUnmount(() => {
  cancelPrime()
  touchMode?.removeEventListener('change', dismiss)
  cancel()
  window.removeEventListener('keydown', escape, true)
  window.removeEventListener('blur', dismiss)
  window.removeEventListener('pointerdown', outside, true)
  document.removeEventListener('visibilitychange', dismiss)
})
</script>
<template>
  <section
    ref="shelf"
    class="st-directory mp-shelf"
    data-rr-sidebar-shelf
    data-yl-help="portal.modules"
    aria-labelledby="st-modules-title"
    @pointerover.passive="over"
    @pointermove.passive="crossing"
    @pointerout.passive="out"
    @pointercancel="dismiss"
    @focusin="focus"
    @focusout="blur"
  >
    <h2 id="st-modules-title" class="sr-only">业务模块</h2>
    <div v-if="modules.length" class="portal-module-grid" :data-module-count="modules.length">
      <ModuleCard
        v-for="(module, index) in modules"
        :key="module.id"
        :module="module"
        :index="index"
        :direct-note="entryNote(module, department)"
        :model-kind="modelFor(module.id, department)"
        @describe="show(module.id)"
        :presenting="flying.includes(module.id)"
        :described="current === module.id"
      />
      <div hidden class="mp-space" aria-hidden="true"></div>
    </div>
    <p v-else class="home-empty" role="status">当前厂区没有可显示的模块，请核对厂区和账号授权。</p>
    <ModuleFlight
      v-if="priming && modules[0]"
      inert
      aria-hidden="true"
      class="mp-prime"
      :module="modules[0]"
      :kind="modelFor(modules[0].id, department)"
      priming
      :active="false"
      :switching="false"
      :reduced="false"
    />
    <ModuleFlight
      v-for="module in objects"
      :key="'flight-' + module.id"
      :module="module"
      :kind="modelFor(module.id, department)"
      :active="current === module.id"
      :switching="!!current && current !== module.id"
      :reduced="motion === 'off'"
      @returned="returned(module.id)"
      @dismiss="current === module.id && dismiss()"
    />
  </section>
</template>
