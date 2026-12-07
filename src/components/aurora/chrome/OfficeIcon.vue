<script setup lang="ts">
import { onMounted, onBeforeUnmount, ref, watch } from 'vue'
import { cover, frames, hasObject } from './art'
import { decodeImage, warmWhenIdle } from '../warm'
import ModuleObject from '../preview/ModuleObject.vue'
import { pose, clamp, ease } from '../preview/pose'
const props = defineProps<{ kind: string; motion: string }>()
const root = ref<HTMLElement>(),
  canvas = ref<HTMLCanvasElement>()
let link: HTMLElement | null = null,
  image: HTMLImageElement | undefined,
  raf = 0,
  last = 0,
  p = 0,
  previous = -1,
  hovered = false,
  focused = false
const goal = () => (props.motion === 'off' ? 0 : Number(hovered || focused))
function draw(now: number) {
  raf = 0
  if (!root.value) return
  const dt = Math.min(45, Math.max(0, now - last))
  last = now
  p = props.motion === 'off' ? 0 : clamp(p + dt / (goal() ? 575 : -390))
  if (hasObject(props.kind)) pose(root.value, p)
  else if (decoded && image?.naturalWidth && canvas.value) {
    const w = image.naturalWidth,
      n = Math.round(image.naturalHeight / w)
    const frame = Math.round(ease(0, 1, p) * (n - 1))
    if (frame !== previous) {
      const ctx = canvas.value.getContext('2d')
      if (ctx) {
        const side = canvas.value.width
        ctx.clearRect(0, 0, side, side)
        ctx.drawImage(image, 0, frame * w, w, w, 0, 0, side, side)
        previous = frame
        root.value.dataset.frame = String(frame)
      }
    }
  }
  if (p !== goal()) raf = requestAnimationFrame(draw)
}
let cancelWarm = () => {}
let decoded = false
function loadFrames() {
  if (!image && frames(props.kind)) {
    image = new Image()
    const loaded = image
    void decodeImage(loaded, frames(props.kind)!)
      .then(() => {
        if (!root.value || loaded !== image) return
        decoded = true
        // Upload the first tile on idle as well as decoding the source sheet.
        run()
      })
      .catch(() => {
        if (loaded === image) image = undefined
      })
  }
}
function run() {
  if (goal()) loadFrames()
  if (!raf) {
    last = performance.now()
    raf = requestAnimationFrame(draw)
  }
}
function enter(e: PointerEvent) {
  if (e.pointerType !== 'touch') {
    hovered = true
    run()
  }
}
function leave() {
  hovered = false
  run()
}
function focus() {
  focused = !!link?.matches(':focus-visible')
  run()
}
function blur() {
  focused = false
  run()
}
function reset() {
  hovered = focused = false
  run()
}
function warm() {
  cancelWarm()
  if (props.motion !== 'off' && frames(props.kind)) cancelWarm = warmWhenIdle(loadFrames)
}
watch(
  () => props.motion,
  () => {
    reset()
    warm()
  },
)
onMounted(() => {
  warm()
  link = root.value?.closest<HTMLElement>('a, [data-office-target]') ?? null
  link?.addEventListener('pointerenter', enter)
  link?.addEventListener('pointerleave', leave)
  link?.addEventListener('pointercancel', leave)
  link?.addEventListener('focus', focus)
  link?.addEventListener('blur', blur)
  window.addEventListener('blur', reset)
})
onBeforeUnmount(() => {
  cancelAnimationFrame(raf)
  cancelWarm()
  image = undefined
  link?.removeEventListener('pointerenter', enter)
  link?.removeEventListener('pointerleave', leave)
  link?.removeEventListener('pointercancel', leave)
  link?.removeEventListener('focus', focus)
  link?.removeEventListener('blur', blur)
  window.removeEventListener('blur', reset)
})
</script>
<template>
  <span ref="root" class="dn-piece" aria-hidden="true">
    <ModuleObject v-if="hasObject(kind)" :kind="kind" />
    <template v-else
      ><img :src="cover(kind)" alt="" draggable="false" /><canvas
        ref="canvas"
        width="208"
        height="208"
      ></canvas
    ></template>
  </span>
</template>
