<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import type { EnterpriseModule } from '@/data/enterpriseMock'
import { reserveSpace } from './space'
import { clamp, ease, liftAt, pose } from './pose'
import { guideFor } from './guides'
import ModuleObject from './ModuleObject.vue'

const props = defineProps<{
  module: EnterpriseModule
  kind: string
  active: boolean
  priming?: boolean
  switching: boolean
  reduced: boolean
}>()
const emit = defineEmits<{ returned: []; dismiss: [] }>()
const guide = computed(() => guideFor(props.module, props.kind))
const frame = ref<HTMLElement>(),
  glass = ref<HTMLElement>(),
  stage = ref<HTMLElement>(),
  object = ref<HTMLElement>()
const mix = (a: number, b: number, p: number) => a + (b - a) * p
let fromX = 0,
  fromY = 0,
  toX = 0,
  toY = 0,
  fromSize = 1,
  toSize = 1,
  above = false
let progress = 0,
  raf = 0,
  last = 0,
  measureFrame = 0
let observer: ResizeObserver | undefined
function measure() {
  measureFrame = 0
  const el = frame.value,
    host = el?.parentElement
  const row = host?.querySelector<HTMLElement>(
    '[data-route-entry-id="' + CSS.escape(props.module.id) + '"] .st-row-symbol',
  )
  if (!el || !host || !row || !stage.value || !object.value) return
  let bounds = host.getBoundingClientRect(),
    source = row.getBoundingClientRect()
  const hero = host.parentElement?.querySelector('.st-intro')?.getBoundingClientRect()
  const topBar = document.querySelector('.topbar-surface')?.getBoundingClientRect()
  const top = Math.max(10, topBar?.bottom ?? 68) + 8
  if (source.bottom < top || source.top > innerHeight) {
    emit('dismiss')
    return
  }
  const tiny = bounds.width < 520,
    compact = bounds.width < 740
  // In the two-row QC directory both previews should point to their own row.
  const card = row.closest<HTMLElement>('.st-row')!
  const iqc = host.querySelector<HTMLElement>('.st-row[data-route-entry-id="supplier-quality"]')
  const upperRow = !!iqc && card.offsetTop < iqc.offsetTop
  const lowerRow = card === iqc
  const gap = compact || (iqc && innerHeight < 680) ? 12 : 18
  const min = tiny ? 144 : compact ? 170 : iqc ? 112 : bounds.width > 900 ? 157 : 170
  const below = innerHeight - bounds.bottom - gap - 15,
    before = bounds.top - gap - top
  const desired = tiny ? 205 : compact ? 190 : Math.min(248, Math.max(205, bounds.width * 0.218))
  const existing = host.querySelector<HTMLElement>('.mp-space:not([hidden])')?.getBoundingClientRect()
  if (props.active && existing && (existing.top < top - 1 || existing.bottom > innerHeight)) {
    emit('dismiss')
    return
  }
  const slotBox = lowerRow
    ? undefined
    : reserveSpace(host, card, top, gap, min, desired, below < min && before < min, props.active, props.reduced)
  if (slotBox) {
    bounds = host.getBoundingClientRect()
    source = row.getBoundingClientRect()
  }
  above = slotBox ? slotBox.top < source.top : !lowerRow && before >= min && (upperRow || below < min)
  const onHero = !slotBox && above && hero && hero.top >= top - 5 && hero.height >= min
  const height =
    slotBox?.height ?? (onHero ? hero.height : Math.max(min, Math.min(desired, above ? before : below)))
  const y = slotBox?.top ?? (onHero ? hero.top : above ? bounds.top - gap - height : bounds.bottom + gap)
  fromX = source.left - bounds.left + source.width / 2
  fromY = source.top - bounds.top + source.height / 2
  fromSize = source.width
  el.dataset.side = above ? 'above' : 'below'
  el.dataset.flip = String(!compact && fromX > bounds.width * 0.55)
  el.dataset.compact = String(compact)
  el.dataset.tiny = String(tiny)
  el.dataset.short = String(height < 185)
  el.dataset.dense = String(!compact && height < 157)
  el.style.setProperty(
    '--bridge',
    slotBox
      ? gap + 'px'
      : Math.max(0, Math.min(26, above ? bounds.top - y - height : y - bounds.bottom)) + 'px',
  )
  el.style.top = y - bounds.top + 'px'
  el.style.height = height + 'px'
  el.style.setProperty('--anchor', Math.max(40, Math.min(bounds.width - 40, fromX)) + 'px')
  // offsetLeft/Top exclude the animated glass transform. The model can travel outside the panel.
  const slot = stage.value
  toX = slot.offsetLeft + slot.offsetWidth / 2
  toY = slot.offsetTop + slot.offsetHeight / 2
  toSize = Math.min(
    height *
      (props.module.id === 'carton-mark-check' ? 0.76 : props.module.id === 'production-plan' ? 1.02 : 0.91),
    slot.offsetWidth * (props.module.id === 'injection-scheduling' ? 0.64 : 0.75),
    252,
  )
  object.value.style.width = object.value.style.height = toSize + 'px'
  fromY -= y - bounds.top
  paint()
}
// Only the model turns with the pointer. The text, card and click target stay still.
function follow(e: PointerEvent) {
  if (!props.active || props.reduced || e.pointerType === 'touch' || !(e.target instanceof Element)) return
  const surface = e.target.closest<HTMLElement>('.st-row,.mp-glass')
  if (!surface || (surface.dataset.routeEntryId ?? surface.parentElement?.dataset.owner) !== props.module.id)
    return
  const r = surface.getBoundingClientRect()
  object.value?.style.setProperty(
    '--yaw',
    ((clamp((e.clientX - r.left) / r.width) - 0.5) * 15).toFixed(2) + 'deg',
  )
  object.value?.style.setProperty(
    '--pitch',
    ((0.5 - clamp((e.clientY - r.top) / r.height)) * 12).toFixed(2) + 'deg',
  )
}
function schedule() {
  if (!measureFrame) measureFrame = requestAnimationFrame(measure)
}
function paint() {
  const el = frame.value,
    windowEl = glass.value,
    model = object.value
  if (!el || !windowEl || !model) return
  const t = progress
  // First lift towards the viewer. Travel and hinge motion overlap, with the thin leaves trailing the cover.
  const lift = liftAt(t),
    travel = ease(0.23, 0.71, t)
  const settle = Math.sin(Math.PI * ease(0.69, 1, t))
  const x = mix(fromX, toX, travel),
    y = mix(fromY, toY, travel) - lift * (1 - travel) * 25 - 16 * Math.sin(Math.PI * travel)
  const size = mix(fromSize * (1 + 1.12 * lift), toSize, travel) * (1 + 0.033 * settle)
  const turn = Math.sin(Math.PI * travel)
  model.style.transform =
    'translate3d(' +
    (x - toSize / 2) +
    'px,' +
    (y - toSize / 2) +
    'px,0) perspective(760px) rotateY(' +
    (fromX > toX ? -1 : 1) * 12 * turn +
    'deg) rotateX(' +
    -10 * turn +
    'deg) rotateZ(' +
    (5 * lift * (1 - travel) - 2 * settle) +
    'deg) scale(' +
    size / toSize +
    ')'
  pose(model, t)
  const reveal = ease(0.17, 0.67, t),
    detail = ease(0.34, 0.76, t)
  windowEl.style.opacity = String(ease(0.17, 0.5, t))
  windowEl.style.transform =
    'perspective(1150px) translateY(' +
    (above ? 12 : -12) * (1 - reveal) +
    'px) rotateX(' +
    (above ? 1 : -1) * 13 * (1 - reveal) +
    'deg) scale(' +
    (0.91 + 0.09 * reveal + 0.007 * settle) +
    ')'
  windowEl.style.setProperty('--detail', String(detail))
  el.dataset.phase = t === 1 ? 'open' : props.active ? 'opening' : 'closing'
}
function tick(now: number) {
  raf = 0
  // Do not skip the lift or the hinge if the first compositor frame arrives late.
  const dt = Math.min(40, Math.max(0, now - last))
  last = now
  progress = props.reduced
    ? Number(props.active)
    : clamp(progress + dt / (props.active ? 970 : props.switching ? -360 : -535))
  if (!props.active || props.reduced) {
    object.value?.style.removeProperty('--yaw')
    object.value?.style.removeProperty('--pitch')
  }
  paint()
  if (progress !== Number(props.active)) raf = requestAnimationFrame(tick)
  else if (!props.active) emit('returned')
}
function play() {
  cancelAnimationFrame(raf)
  last = performance.now()
  tick(last)
}
watch(() => [props.active, props.reduced], play)
onMounted(() => {
  if (props.priming) {
    progress = 0.51
    fromX = toX = 108
    fromY = toY = 105
    fromSize = toSize = 160
    paint()
    return
  }
  measure()
  // In a very short window reveal the lower panel once, never chase a user's scroll.
  const panel = frame.value
  if (props.active && props.module.id === 'supplier-quality' && panel && panel.getBoundingClientRect().bottom > innerHeight)
    panel.scrollIntoView({ block: 'nearest', behavior: 'instant' })
  play()
  observer = new ResizeObserver(schedule)
  if (frame.value?.parentElement) observer.observe(frame.value.parentElement)
  window.addEventListener('pointermove', follow, { passive: true })
  window.addEventListener('resize', schedule)
  window.addEventListener('scroll', schedule, true)
})
onBeforeUnmount(() => {
  observer?.disconnect()
  window.removeEventListener('pointermove', follow)
  window.removeEventListener('resize', schedule)
  window.removeEventListener('scroll', schedule, true)
  cancelAnimationFrame(raf)
  cancelAnimationFrame(measureFrame)
})
</script>
<template>
  <div
    ref="frame"
    class="mp-frame"
    :data-owner="priming ? undefined : module.id"
    :data-active="active"
    :style="{ '--hue': guide.color }"
  >
    <div class="mp-bridge" aria-hidden="true"></div>
    <aside
      ref="glass"
      class="mp-glass"
      :id="priming ? undefined : 'mp-' + module.id"
      :role="priming ? undefined : 'tooltip'"
      :aria-hidden="!active"
    >
      <div ref="stage" class="mp-stage" aria-hidden="true"></div>
      <div class="mp-copy">
        <div class="mp-caption">
          <span>{{ module.title }}</span
          ><span>{{
            !module.route && !module.href
              ? module.status + ' · 仅说明'
              : module.status === '设计中'
                ? '设计中 · 功能规划'
                : module.status
          }}</span>
        </div>
        <h3>{{ guide.title }}</h3>
        <ul>
          <li v-for="[icon, label, body, short] in guide.features" :key="label">
            <strong
              ><component :is="icon" :size="18" :stroke-width="1.8" aria-hidden="true" />{{ label }}</strong
            >
            <p>
              <span class="mp-full">{{ body }}</span
              ><span class="mp-short">{{ short || body }}</span>
            </p>
          </li>
        </ul>
      </div>
    </aside>
    <div ref="object" class="mp-object" aria-hidden="true"><ModuleObject :kind="kind" /></div>
  </div>
</template>
