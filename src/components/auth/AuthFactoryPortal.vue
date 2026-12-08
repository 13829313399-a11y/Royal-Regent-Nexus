<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, shallowRef, useId, watch } from 'vue'
import { portalAutoSignal, portalFrame, portalLink, portalPacket, portalPeriod, portalRing, portalRingPoint, portalSites } from './factoryPortalScene'

const props = defineProps<{
  organizations: { id: string; name: string }[]
  desktop: boolean
  running: boolean
}>()

const root = ref<SVGSVGElement>()
const model = shallowRef(portalFrame())
const traces = shallowRef({ first: portalRingPoint(.025), second: portalRingPoint(.555), forwardTail: '', returnTail: '' })
const reflection = ref(300)
const activeId = ref('')
const autoProgress = ref(1)
const hoveredId = ref('')
const focusedId = ref('')
const pinnedId = ref('')
const previewProgress = ref(0)
const prefix = useId()
const id = (name: string) => `${prefix}-${name}`
const paint = (name: string) => `url(#${id(name)})`

function shortName(name: string, limit: number) {
  const letters = [...name]
  return letters.length > limit ? `${letters.slice(0, limit - 1).join('')}…` : name
}

const sites = computed(() => portalSites.flatMap(site => {
  const organization = props.organizations.find(org => org.id === site.id)
  if (!organization) return []
  const anchor = site.labelX > 10 ? 'start' : site.labelX < -10 ? 'end' : 'middle'
  const caption = shortName(organization.name, 8)
  const shortened = caption !== organization.name
  const labelWidth = [...caption].length * 16
  const labelLeft = site.labelX - labelWidth * (anchor === 'start' ? 0 : anchor === 'end' ? 1 : .5)
  const left = Math.min(-24, labelLeft - 8), right = Math.max(24, labelLeft + labelWidth + 8)
  const top = Math.min(-24, site.labelY - 24), bottom = Math.max(24, site.labelY + 24)
  return [{
    ...site, name: organization.name, caption, shortened, labelWidth, anchor,
    hit: { x: left, y: top, width: right - left, height: bottom - top },
  }]
}))
const activeName = computed(() => sites.value.find(site => site.id === activeId.value)?.name ?? sites.value[0]?.name)
const preview = computed(() => sites.value.find(site =>
  site.id === (focusedId.value || hoveredId.value || pinnedId.value)))
const relaySite = computed(() => preview.value ?? (autoProgress.value < 1
  ? sites.value.find(site => site.id === activeId.value) : undefined))
const bridge = computed(() => relaySite.value ? portalLink(relaySite.value) : undefined)
const bridgeProgress = computed(() => preview.value ? previewProgress.value : autoProgress.value)
const packets = computed(() => bridge.value ? {
  forward: portalPacket(bridge.value, bridgeProgress.value),
  back: portalPacket(bridge.value, 1 - bridgeProgress.value),
  opacity: Math.sin(bridgeProgress.value * Math.PI),
} : undefined)
const description = computed(() => sites.value.length
  ? `分层玻璃平台与组织协作示意：${sites.value.map(site => site.name).join('、')}。`
  : '华登集团分层玻璃平台协作示意')

let observer: IntersectionObserver | undefined
let shortcutScope: HTMLElement | null | undefined
let visible = true
let animation = 0, previous = 0, lastModel = 0, phase = .025, bridgeTime = 0
const axis = () => ({ value: 0, velocity: 0, target: 0 })
const horizontal = axis(), vertical = axis(), lift = axis()
const pointer = { inside: false, x: 0, y: 0 }

function spring(state: ReturnType<typeof axis>, seconds: number, rate: number) {
  const error = state.value - state.target
  const velocity = state.velocity + rate * error
  const decay = Math.exp(-rate * seconds)
  state.value = state.target + (error + velocity * seconds) * decay
  state.velocity = (state.velocity - rate * velocity * seconds) * decay
}

function trail(turn: number, clockwise: boolean) {
  const start = portalRingPoint(turn + (clockwise ? -.058 : .041))
  const end = portalRingPoint(turn)
  return `M${start.x} ${start.y}A${portalRing.radius} ${portalRing.radius} 0 0 ${clockwise ? 1 : 0} ${end.x} ${end.y}`
}

function cycle(now: number) {
  animation = 0
  const elapsed = previous ? Math.min((now - previous) / 1000, .045) : 0
  previous = now
  if (props.running) {
    phase = (phase + elapsed / portalPeriod) % 1
    bridgeTime += elapsed
    const target = props.desktop ? preview.value : undefined
    horizontal.target = target ? (target.x - portalRing.x) / portalRing.radius * .72 : pointer.x
    vertical.target = target ? (target.y - portalRing.y) / portalRing.radius * .56 : pointer.y
    lift.target = pointer.inside || target ? 1 : 0
    spring(horizontal, elapsed, 16)
    spring(vertical, elapsed, 16)
    spring(lift, elapsed, 15)
  }

  // Keep vector edges and engraving in one camera. Idle signal motion can
  // be lighter; retain full frame density while the pointer is steering.
  const interactive = props.desktop && (lift.target > 0 || lift.value > .02)
  if (!props.running || now - lastModel >= (interactive ? 9 : 24)) {
    lastModel = now
    if (props.desktop) model.value = portalFrame(horizontal.value, vertical.value, phase, lift.value)
    reflection.value = 305 + horizontal.value * 113 - vertical.value * 28
      + 112 * Math.sin(phase * Math.PI * 4)
    if (props.desktop) {
      traces.value = {
        first: portalRingPoint(phase), second: portalRingPoint(.58 - phase),
        forwardTail: trail(phase, true), returnTail: trail(.58 - phase, false),
      }
    }
    const signal = portalAutoSignal(phase, sites.value)
    activeId.value = signal.id
    autoProgress.value = signal.progress
    if (props.running && preview.value) previewProgress.value = (bridgeTime / 1.22) % 1
  }
  if (props.running) schedule()
}

function schedule() {
  if (!animation && visible && !document.hidden) animation = requestAnimationFrame(cycle)
}

function aim(event: PointerEvent) {
  if (!props.desktop || !props.running || event.pointerType === 'touch' || event.buttons) return
  const bounds = root.value?.getBoundingClientRect()
  if (!bounds?.width || !bounds.height) return
  pointer.x = Math.max(-1, Math.min(1, (event.clientX - bounds.left) / bounds.width * 2 - 1))
  pointer.y = Math.max(-1, Math.min(1, (event.clientY - bounds.top) / bounds.height * 2 - 1))
  pointer.inside = true
}

function release() {
  pointer.x = pointer.y = 0
  pointer.inside = false
  hoveredId.value = ''
}

function pin(site: string) {
  pinnedId.value = pinnedId.value === site ? '' : site
}

function inspect(event: PointerEvent, site: string) {
  if (event.pointerType !== 'touch') hoveredId.value = site
}

function focusSite(event: FocusEvent, site: string) {
  if ((event.currentTarget as HTMLButtonElement).matches(':focus-visible')) focusedId.value = site
}

function endPreview() {
  hoveredId.value = focusedId.value = pinnedId.value = ''
}

function cancelWithEscape(event: KeyboardEvent) {
  if (event.key !== 'Escape' || event.defaultPrevented || event.isComposing || event.keyCode === 229) return
  if (!preview.value || document.querySelector('.ng-dialog, dialog[open], [role="alertdialog"][data-state="open"]')) return
  endPreview()
}

watch(() => props.running, () => {
  cancelAnimationFrame(animation)
  previous = animation = 0
  release()
  schedule()
}, { flush: 'post' })
watch(sites, schedule)
watch(preview, () => {
  bridgeTime = 0
  previewProgress.value = 0
  schedule()
})
watch(() => props.desktop, () => {
  if (!props.desktop) {
    release()
    endPreview()
    for (const state of [horizontal, vertical, lift]) state.value = state.velocity = state.target = 0
    model.value = portalFrame()
  }
  schedule()
})

onMounted(() => {
  shortcutScope = root.value?.closest<HTMLElement>('.ng-shell')
  shortcutScope?.addEventListener('keydown', cancelWithEscape)
  if (root.value && typeof IntersectionObserver !== 'undefined') {
    observer = new IntersectionObserver(([entry]) => {
      if (!entry) return
      visible = entry.isIntersecting
      previous = 0
      if (visible) schedule()
      else {
        cancelAnimationFrame(animation)
        animation = 0
      }
    })
    observer.observe(root.value)
  }
  schedule()
})

onBeforeUnmount(() => {
  cancelAnimationFrame(animation)
  observer?.disconnect()
  shortcutScope?.removeEventListener('keydown', cancelWithEscape)
})
</script>

<template>
  <svg
    ref="root"
    class="ng-portal-art"
    :role="desktop ? 'group' : 'img'"
    :aria-label="description"
    :viewBox="desktop ? '0 0 720 448' : '134 28 434 351'"
    :data-running="running"
    :data-compact="!desktop || undefined"
    :data-preview="preview?.id"
    @pointermove.passive="aim"
    @pointerleave="release"
    @pointercancel="release"
  >
    <defs>
      <radialGradient :id="id('ground')">
        <stop stop-color="#8ed5ad" stop-opacity=".37" />
        <stop offset=".36" stop-color="#69a58d" stop-opacity=".21" />
        <stop offset="1" stop-color="#518b75" stop-opacity="0" />
      </radialGradient>
      <radialGradient :id="id('shadow')">
        <stop stop-color="#05130f" stop-opacity=".81" />
        <stop offset="1" stop-color="#05130f" stop-opacity="0" />
      </radialGradient>
      <linearGradient :id="id('base')" x2=".91" y2=".94">
        <stop stop-color="#addcc5" stop-opacity=".16" />
        <stop offset="1" stop-color="#366b5e" stop-opacity=".08" />
      </linearGradient>
      <linearGradient :id="id('top')" x1="0" y1="0" x2="1" y2=".92">
        <stop stop-color="#b4e8ce" stop-opacity=".39" />
        <stop offset=".57" stop-color="#89b9a8" stop-opacity=".27" />
        <stop offset="1" stop-color="#71aa95" stop-opacity=".11" />
      </linearGradient>
      <linearGradient :id="id('wall')" x1=".1" x2=".68" y2="1">
        <stop stop-color="#a3d9c0" stop-opacity=".25" />
        <stop offset=".48" stop-color="#7cb298" stop-opacity=".2" />
        <stop offset="1" stop-color="#326c58" stop-opacity=".51" />
      </linearGradient>
      <linearGradient :id="id('side')" x1=".08" x2=".84" y2=".88">
        <stop stop-color="#94bba8" stop-opacity=".27" />
        <stop offset=".63" stop-color="#527b82" stop-opacity=".21" />
        <stop offset="1" stop-color="#8f9bb5" stop-opacity=".38" />
      </linearGradient>
      <linearGradient :id="id('cut')" x2=".83" y2="1">
        <stop stop-color="#e0f2d2" stop-opacity=".63" />
        <stop offset=".52" stop-color="#a8cbbb" stop-opacity=".35" />
        <stop offset="1" stop-color="#b5c2d5" stop-opacity=".49" />
      </linearGradient>
      <linearGradient :id="id('roof')" x2="1" y2="1">
        <stop stop-color="#e1f4d7" stop-opacity=".49" />
        <stop offset=".32" stop-color="#9cccb5" stop-opacity=".31" />
        <stop offset="1" stop-color="#4f9382" stop-opacity=".34" />
      </linearGradient>
      <linearGradient :id="id('inner')" x2=".84" y2="1">
        <stop stop-color="#102723" stop-opacity=".57" />
        <stop offset=".63" stop-color="#255149" stop-opacity=".24" />
        <stop offset="1" stop-color="#92b8ac" stop-opacity=".20" />
      </linearGradient>
      <linearGradient :id="id('cavity')" x2=".69" y2="1">
        <stop stop-color="#071b18" stop-opacity=".84" />
        <stop offset="1" stop-color="#315f53" stop-opacity=".49" />
      </linearGradient>
      <linearGradient :id="id('sheen')" gradientUnits="userSpaceOnUse" :x1="reflection - 68" y1="160" :x2="reflection + 88" y2="208">
        <stop stop-color="#e4ffe6" stop-opacity="0" />
        <stop offset=".42" stop-color="#eaffed" stop-opacity=".29" />
        <stop offset=".68" stop-color="#c0eadb" stop-opacity=".14" />
        <stop offset="1" stop-color="#b3e6d5" stop-opacity="0" />
      </linearGradient>
      <radialGradient :id="id('pulse')">
        <stop stop-color="#eefff0" stop-opacity=".89" />
        <stop offset=".31" stop-color="#a1e7be" stop-opacity=".49" />
        <stop offset="1" stop-color="#8ce3bb" stop-opacity="0" />
      </radialGradient>
    </defs>

    <g aria-hidden="true">
      <ellipse class="ng-portal-haze" cx="350" cy="289" rx="272" ry="137" :fill="paint('ground')" />
      <ellipse class="ng-portal-haze" cx="364" cy="329" rx="205" ry="65" :fill="paint('shadow')" />

      <g class="ng-portal-network" fill="none" stroke-linecap="round" stroke-linejoin="round">
        <circle class="ng-portal-circle" :cx="portalRing.x" :cy="portalRing.y" :r="portalRing.radius" stroke="#9ad4b9" stroke-opacity=".42" stroke-width="1.15" />
        <path
          d="M16 255L282 101 712 350M58 286L289 152 644 357M92 317L307 193 595 359M122 349L354 215 559 333M14 101L611 447M70 83L619 396M125 62L649 365M285 92L714 341"
          stroke="#90b5a7" stroke-opacity=".10" stroke-width=".9"
        />
      </g>

      <path
        v-if="desktop && bridge"
        class="ng-portal-link"
        :data-emphasis="Boolean(preview)"
        :d="bridge.path"
        fill="none"
      />

      <g class="ng-portal-model">
        <g v-for="(layer, index) in model" :key="index" class="ng-portal-layer">
          <g v-for="face in layer.faces" :key="face.id">
            <path
              :data-face="face.id"
              :data-material="face.material"
              :d="face.path"
              :fill="paint(face.material)"
              stroke-linejoin="round"
            />
            <path v-if="face.material === 'top' || face.material === 'roof'" class="ng-portal-sheen" :d="face.path" :fill="paint('sheen')" />
          </g>
          <path
            v-for="engraving in layer.engravings"
            :key="engraving.id"
            class="ng-portal-engraving"
            :data-engraving="engraving.kind"
            :d="engraving.path"
            fill="none"
          />
        </g>
      </g>

      <g v-if="desktop" class="ng-portal-orbit-pulses">
        <path :d="traces.forwardTail" stroke="#b7f4d4" stroke-width="1.5" opacity=".62" fill="none" stroke-linecap="round" />
        <path :d="traces.returnTail" stroke="#c8d5ed" stroke-width="1.15" opacity=".49" fill="none" stroke-linecap="round" />
        <g :transform="`translate(${traces.first.x} ${traces.first.y})`" data-portal-signal="forward">
          <circle class="ng-portal-haze" r="14" :fill="paint('pulse')" />
          <circle r="2.5" fill="#e9fff0" />
        </g>
        <g :transform="`translate(${traces.second.x} ${traces.second.y})`" data-portal-signal="return">
          <circle class="ng-portal-haze" r="10.5" :fill="paint('pulse')" />
          <circle r="1.8" fill="#d8e8de" />
        </g>
      </g>

      <g v-if="desktop && running && packets" class="ng-portal-link-packets" :opacity="packets.opacity * (preview ? 1 : .66)">
        <g :transform="`translate(${packets.forward.x} ${packets.forward.y})`">
          <circle class="ng-portal-haze" r="9" :fill="paint('pulse')" />
          <circle r="2.65" fill="#e2ffeb" />
        </g>
        <g :transform="`translate(${packets.back.x} ${packets.back.y})`">
          <circle class="ng-portal-haze" r="7" :fill="paint('pulse')" />
          <circle r="2.05" fill="#dfe2fa" />
        </g>
      </g>
      <text v-if="!desktop && activeName" x="350" y="358" class="ng-portal-compact-name" text-anchor="middle">{{ shortName(activeName, 6) }}</text>
    </g>

    <g v-if="desktop" class="ng-portal-sites">
      <g
        v-for="site in sites"
        :key="site.id"
        :data-factory-id="site.id"
        :data-signal="site.id === activeId && autoProgress < 1 || undefined"
        :data-focused="site.id === preview?.id || undefined"
        :data-pinned="site.id === pinnedId || undefined"
        :transform="`translate(${site.x} ${site.y})`"
      >
        <g class="ng-portal-node" aria-hidden="true">
          <circle class="ng-portal-ripple" r="11" fill="none" stroke="#b2f1cb" />
          <path d="M0-7 13 0 0 7-13 0Z" fill="#61a78d26" stroke="#abdec2" stroke-opacity=".57" />
          <ellipse class="ng-portal-node-halo ng-portal-haze" rx="15" ry="13" :fill="paint('pulse')" />
          <circle r="2.85" fill="#bfead1" />
        </g>
        <g v-if="site.id === pinnedId" class="ng-portal-pin" aria-hidden="true">
          <circle r="15.5" fill="none" stroke="#f0e4c4" stroke-width="1.65" />
          <path d="M13-15 17-11 13-7 9-11Z" fill="#f5e5be" stroke="#263b32" stroke-width="1" />
        </g>
        <text
          :x="site.labelX"
          :y="site.labelY"
          aria-hidden="true"
          dominant-baseline="central"
          :text-anchor="site.anchor"
          :textLength="site.shortened ? site.labelWidth : undefined"
          :lengthAdjust="site.shortened ? 'spacingAndGlyphs' : undefined"
        >{{ site.caption }}</text>
        <foreignObject v-bind="site.hit">
          <button
            class="ng-portal-hit"
            type="button"
            :aria-label="`演示${site.name}的协作信号`"
            :aria-pressed="pinnedId === site.id"
            :title="site.shortened ? site.name : undefined"
            @pointerenter="inspect($event, site.id)"
            @pointerleave="hoveredId = ''"
            @focus="focusSite($event, site.id)"
            @blur="focusedId = ''"
            @click="pin(site.id)"
          />
        </foreignObject>
      </g>
    </g>
  </svg>
</template>

<style scoped>
.ng-portal-art { display: block; width: 100%; height: 100%; overflow: visible; }
.ng-portal-layer [data-face] { stroke: #9ac7b58c; stroke-width: .88; }
.ng-portal-layer [data-material='top'] { stroke: #c8e4ccac; stroke-width: 1.15; }
.ng-portal-layer [data-material='base'] { stroke: #80ae9b51; stroke-width: .75; }
.ng-portal-layer [data-material='cut'] { stroke: #d7eed087; stroke-width: .62; }
.ng-portal-layer [data-material='roof'] { stroke: #d9ebd0cd; stroke-width: 1; }
.ng-portal-layer [data-material='inner'] { stroke: #b0cfc29b; stroke-width: .78; }
.ng-portal-layer [data-material='cavity'] { stroke: #6b9f90a6; }
.ng-portal-engraving { stroke: #c9dfcf7d; stroke-width: .9; }
.ng-portal-engraving[data-engraving='tick'] { stroke: #d6ebd0a6; stroke-width: 1; stroke-linecap: round; }
.ng-portal-sites text, .ng-portal-compact-name {
  fill: #dcece0;
  font-size: 15px;
  font-weight: 600;
  stroke: #132822;
  stroke-width: 2.2px;
  paint-order: stroke fill;
}
.ng-portal-sites :is([data-signal], [data-focused]) text { fill: #f0fff2; }
.ng-portal-sites [data-pinned] text { fill: #f5e5be; }
.ng-portal-pin { pointer-events: none; }
.ng-portal-link { stroke: #a3e0be; stroke-width: 1.05; opacity: .39; transition: opacity 220ms ease; }
.ng-portal-link[data-emphasis='true'] { stroke-width: 1.6; opacity: .88; }
.ng-portal-node { transform-box: fill-box; transform-origin: center; transition: transform 270ms cubic-bezier(.2,.79,.25,1); }
.ng-portal-sites [data-focused] .ng-portal-node { transform: scale(1.24); }
.ng-portal-ripple { transform-box: fill-box; transform-origin: center; opacity: 0; }
.ng-portal-sites [data-signal] .ng-portal-ripple { animation: ng-portal-ripple 900ms cubic-bezier(.18,.61,.28,1) both; }
.ng-portal-art[data-running='false'] .ng-portal-ripple { animation-play-state: paused; }
@keyframes ng-portal-ripple {
  from { opacity: .73; transform: scale(.70); }
  to { opacity: 0; transform: scale(1.85); }
}
.ng-portal-node-halo { opacity: .54; transition: opacity 340ms ease-out; }
.ng-portal-sites :is([data-signal], [data-focused]) .ng-portal-node-halo { opacity: 1; }
.ng-portal-hit {
  display: block;
  width: 100%;
  height: 100%;
  border: 0;
  border-radius: 8px;
  background: transparent;
  cursor: pointer;
}
.ng-portal-hit:focus-visible { outline: 2px solid #b9f0ce; outline-offset: -3px; }
.ng-portal-compact-name { font-size: 36px; stroke-width: 5px; }
@media (prefers-reduced-transparency: reduce) {
  .ng-portal-haze, .ng-portal-sheen { display: none; }
  .ng-portal-layer [data-material='base'] { fill: #26453c; }
  .ng-portal-layer [data-material='top'], .ng-portal-layer [data-material='roof'] { fill: #507262; }
  .ng-portal-layer [data-material='wall'] { fill: #3c6153; }
  .ng-portal-layer [data-material='side'] { fill: #36535a; }
  .ng-portal-layer [data-material='cut'] { fill: #769084; }
  .ng-portal-layer [data-material='inner'], .ng-portal-layer [data-material='cavity'] { fill: #223d37; }
}
</style>
