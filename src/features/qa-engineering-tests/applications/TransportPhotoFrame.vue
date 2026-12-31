<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, shallowRef } from 'vue'
import { ArrowDown, ArrowLeft, ArrowRight, ArrowUp, Minus, Plus, RotateCcw, RotateCw } from '@lucide/vue'
import { constrainPhoto, originalPlacement, photoBox, photoFit, resizePhoto, rotatePhoto, scalePhoto, type PhotoBox } from './photoPlacement'
import { maxPhotoScale, minPhotoScale, samePhotoPlacement, type PhotoPlacement, type TransportPhoto } from './transportPhotos'

const props = defineProps<{
  photo: TransportPhoto
  count: number
  number: number
  editable: boolean
  thumbnail?: boolean
  baseHeight: number
}>()
const emit = defineEmits<{ change: [placement?: PhotoPlacement] }>()
const slot = ref<HTMLElement>()
const width = ref(300)
const height = ref(196)
let observer: ResizeObserver | undefined
function measure() {
  if (!slot.value?.clientWidth || !slot.value.clientHeight) return
  width.value = slot.value.clientWidth
  height.value = slot.value.clientHeight
}
onMounted(() => {
  measure()
  if (slot.value && typeof ResizeObserver !== 'undefined') {
    observer = new ResizeObserver(measure)
    observer.observe(slot.value)
  }
})
onBeforeUnmount(() => observer?.disconnect())

const name = computed(() => '包装产品图 ' + props.number)
const fit = computed(() => photoFit(props.photo, width.value, props.baseHeight, props.count))
const box = computed(() => photoBox(props.photo, width.value, props.baseHeight, height.value, props.count))
const current = computed(() => constrainPhoto(fit.value, props.photo.placement ?? originalPlacement))
const percent = computed(() => Math.round(current.value.scale * 100))
const vertical = computed(() => Math.round((current.value.scaleY ?? current.value.scale) * 100))
const sizeText = computed(() => '宽 ' + percent.value + '%，高 ' + vertical.value + '%，旋转 ' + Math.round(box.value.rotation) % 360 + '°')
function apply(value: PhotoPlacement) {
  const p = constrainPhoto(fit.value, value)
  emit('change', samePhotoPlacement(p, originalPlacement) ? undefined : p)
}
function zoom(step: number) {
  apply(scalePhoto(fit.value, current.value, (percent.value + step) / (100 * current.value.scale)))
}
const atMinimum = computed(() => Math.min(current.value.scale, current.value.scaleY ?? Infinity) <= minPhotoScale + 1e-8)
const atMaximum = computed(() => Math.max(current.value.scale, current.value.scaleY ?? 0) >= maxPhotoScale - 1e-8
  || box.value.boundWidth >= fit.value.maxWidth - 1e-6)

const directions = [
  { key: 'ArrowLeft', label: '左', icon: ArrowLeft, x: -1, y: 0 },
  { key: 'ArrowRight', label: '右', icon: ArrowRight, x: 1, y: 0 },
  { key: 'ArrowUp', label: '上', icon: ArrowUp, x: 0, y: -1 },
  { key: 'ArrowDown', label: '下', icon: ArrowDown, x: 0, y: 1 },
]
function nudge(direction: typeof directions[number], step = 5) {
  const p = current.value
  apply({ ...p, x: p.x + step * direction.x, y: p.y + step * direction.y })
}
function onKey(event: KeyboardEvent) {
  const direction = directions.find(d => d.key === event.key)
  if (direction) nudge(direction, event.shiftKey ? 10 : 1)
  else if (event.key === '+' || event.key === '=') zoom(10)
  else if (event.key === '-') zoom(-10)
  else return
  event.preventDefault()
  event.stopPropagation()
}

const handles = [
  { x: 1, y: 1, label: '右下角' }, { x: -1, y: 1, label: '左下角' },
  { x: -1, y: -1, label: '左上角' }, { x: 1, y: -1, label: '右上角' },
  { x: 0, y: -1, label: '上边' }, { x: 1, y: 0, label: '右边' },
  { x: 0, y: 1, label: '下边' }, { x: -1, y: 0, label: '左边' },
]
type Handle = typeof handles[number]
function handleStyle(d: Handle) {
  const angle = Math.atan2(d.y, d.x) * 180 / Math.PI + box.value.rotation
  const cursor = ['ew', 'nwse', 'ns', 'nesw'][(Math.round(angle / 45) + 4) % 4] + '-resize'
  return { left: (d.x + 1) * 50 + '%', top: (d.y + 1) * 50 + '%', cursor }
}
function handleKey(event: KeyboardEvent, handle: Handle | 'rotate') {
  const direction = directions.find(d => d.key === event.key)
  if (!direction) return
  event.preventDefault()
  event.stopPropagation()
  const sign = direction.x - direction.y
  if (handle === 'rotate') {
    const angle = box.value.rotation + sign * (event.shiftKey ? 15 : 1)
    apply(rotatePhoto(fit.value, current.value, box.value, angle))
  } else if (handle.x && handle.y) zoom(sign * 10)
  else {
    const angle = box.value.rotation * Math.PI / 180
    const step = sign * (event.shiftKey ? 10 : 1)
    apply(resizePhoto(fit.value, current.value, box.value, handle,
      step * (handle.x * Math.cos(angle) - handle.y * Math.sin(angle)),
      step * (handle.x * Math.sin(angle) + handle.y * Math.cos(angle))))
  }
}

type Gesture = {
  id: number; startX: number; startY: number; ratio: number; action: Handle | 'move' | 'rotate'
  initial: PhotoPlacement; saved?: PhotoPlacement; box: PhotoBox
  pivotX: number; pivotY: number
}
const gesture = shallowRef<Gesture>()
function start(event: PointerEvent, action: Gesture['action']) {
  if (!props.editable || event.button !== 0 || gesture.value || !slot.value) return
  measure()
  const target = event.currentTarget as HTMLElement
  target.setPointerCapture(event.pointerId)
  target.focus({ preventScroll: true })
  // Sheet coordinates are independent of the editor's zoom.
  const rect = slot.value.getBoundingClientRect()
  const ratio = rect.width / width.value || 1
  gesture.value = {
    id: event.pointerId, startX: event.clientX, startY: event.clientY, ratio, action,
    initial: current.value, saved: props.photo.placement, box: box.value,
    pivotX: rect.left + box.value.centerX * ratio, pivotY: rect.top + box.value.centerY * ratio,
  }
  event.preventDefault()
}
function drag(event: PointerEvent) {
  const g = gesture.value
  if (!g || g.id !== event.pointerId) return
  const dx = (event.clientX - g.startX) / g.ratio
  const dy = (event.clientY - g.startY) / g.ratio
  if (g.action === 'move') {
    apply({ ...g.initial, x: g.initial.x + dx, y: g.initial.y + dy })
  } else if (g.action === 'rotate') {
    const startAngle = Math.atan2(g.startY - g.pivotY, g.startX - g.pivotX)
    const pointerAngle = Math.atan2(event.clientY - g.pivotY, event.clientX - g.pivotX)
    const angle = g.box.rotation + (pointerAngle - startAngle) * 180 / Math.PI
    apply(rotatePhoto(fit.value, g.initial, g.box, event.shiftKey ? Math.round(angle / 15) * 15 : angle))
  } else {
    apply(resizePhoto(fit.value, g.initial, g.box, g.action, dx, dy))
  }
}
function finish(event: PointerEvent, cancel = false) {
  if (gesture.value?.id !== event.pointerId) return
  if (cancel) emit('change', gesture.value.saved)
  gesture.value = undefined
}
function escape(event: KeyboardEvent) {
  if (gesture.value) {
    emit('change', gesture.value.saved)
    gesture.value = undefined
  } else (event.target as HTMLElement).blur()
}
</script>

<template>
  <template v-if="thumbnail">
    <img class="thumbnail" :src="photo.src" :alt="name" :aria-description="photo.caption?.trim() || undefined">
    <slot />
  </template>
  <div v-else ref="slot" class="photo-slot" :class="{ adjustable: editable, dragging: gesture }"
    @keydown.esc.stop="escape" @pointermove="drag" @pointerup="finish"
    @pointercancel="finish($event, true)" @lostpointercapture="finish">
    <div class="photo-frame" :style="{
      left: box.left + 'px', top: box.top + 'px', width: box.width + 'px', height: box.height + 'px',
      transform: 'rotate(' + box.rotation + 'deg)',
    }">
      <img :src="photo.src" :alt="name" :aria-description="photo.caption?.trim() || undefined" draggable="false"
        :tabindex="editable ? 0 : undefined" :title="editable ? '拖动移动照片，四角等比缩放，四边调整宽高，顶部旋转' : undefined"
        @pointerdown="start($event, 'move')" @keydown="editable && onKey($event)">
      <template v-if="editable">
        <span v-for="d in handles" :key="d.label" class="resize" role="slider" tabindex="0"
          :style="handleStyle(d)" :aria-label="name + ' ' + d.label + (d.x && d.y ? '等比缩放' : d.x ? '调整宽度' : '调整高度')"
          :aria-valuenow="d.x ? percent : vertical" :aria-valuemin="minPhotoScale * 100" :aria-valuemax="maxPhotoScale * 100"
          :aria-valuetext="sizeText" :title="d.x && d.y ? '等比缩放' : d.x ? '调整宽度' : '调整高度'"
          @pointerdown="start($event, d)" @keydown="handleKey($event, d)" />
        <span class="rotate" role="slider" tabindex="0" :aria-label="'旋转' + name" title="拖动旋转，按住 Shift 每次转 15°"
          :aria-valuenow="Math.round(box.rotation) % 360" aria-valuemin="0" aria-valuemax="359" :aria-valuetext="sizeText"
          @pointerdown="start($event, 'rotate')" @keydown="handleKey($event, 'rotate')">
          <RotateCw :size="15" :stroke-width="2.7" aria-hidden="true" />
        </span>
      </template>
    </div>
    <div v-if="editable" class="photo-tools" role="group" :aria-label="name + ' 工具'"
      :class="{ below: height - box.centerY - box.boundHeight / 2 >= 48 && (box.rotation <= 90 || box.rotation >= 270) }">
      <div class="zoom controls" role="group" :aria-label="name + ' 缩放'">
        <button type="button" title="缩小" :aria-label="'缩小' + name" :disabled="atMinimum" @click="zoom(-10)">
          <Minus :size="15" aria-hidden="true" />
        </button>
        <button type="button" class="reset" :title="sizeText + ' · 还原大小、旋转和位置'" :aria-label="'还原' + name" @click="emit('change')">
          <span v-if="percent === vertical && !box.rotation">{{ percent }}%</span><RotateCcw v-else :size="14" aria-hidden="true" />
        </button>
        <button type="button" :title="atMaximum ? '已达本格最大尺寸' : '放大'" :aria-label="'放大' + name"
          :disabled="atMaximum" @click="zoom(10)">
          <Plus :size="15" aria-hidden="true" />
        </button>
      </div>
      <div class="nudge controls" role="group" :aria-label="name + ' 微调位置'">
        <button v-for="d in directions" :key="d.key" type="button" :aria-label="'向' + d.label + '移动' + name"
          :title="'向' + d.label + '移动'" @click="nudge(d)">
          <component :is="d.icon" :size="15" aria-hidden="true" />
        </button>
      </div>
      <slot />
    </div>
  </div>
</template>

<style scoped>
.photo-slot { position: absolute; inset: 0; }
.photo-slot.adjustable { pointer-events: auto; }
.photo-frame { position: absolute; }
img { width: 100%; height: 100%; display: block; object-fit: fill; }
.thumbnail { height: 72px; object-fit: contain; }
.adjustable img, .resize, .rotate { touch-action: none; user-select: none; cursor: grab; }
.adjustable img { -webkit-user-drag: none; outline: none; }
.dragging img, .dragging .rotate { cursor: grabbing; }
.resize, .rotate { display: none; }
.adjustable:focus-within .photo-frame, .dragging .photo-frame {
  outline: 1px solid #626b69; z-index: 2; pointer-events: none;
}
.adjustable:focus-within .photo-frame img, .dragging img { pointer-events: auto; }
.photo-slot:is(:focus-within, .dragging) :is(.resize, .rotate) {
  display: grid; pointer-events: auto; position: absolute; place-items: center;
  transform: translate(-50%, -50%); border-radius: 50%; box-sizing: border-box;
}
.resize {
  border: 1.3px solid #555e5c; width: 13px; height: 13px;
  background: rgba(255,255,255,.85); box-shadow: 0 0 0 .6px #ffffffa6;
}
.resize::after, .rotate::after { content: ''; position: absolute; inset: -4px; border-radius: 50%; }
.rotate {
  background: #585958; color: white; width: 22px; height: 22px;
  top: -30px; left: 50%; box-shadow: 0 0 0 1px white;
}
.rotate::before { content: ''; position: absolute; width: 1px; top: 100%; height: 13px; background: #585958; }
.resize:hover, .rotate:hover, .resize:focus-visible, .rotate:focus-visible { outline: 2px solid #008577; }
.photo-tools {
  display: flex; position: absolute; bottom: calc(100% + 42px); left: 50%; transform: translateX(-50%);
  align-items: center; padding: 3px; border: 1px solid #b7d6d1; background: white; border-radius: 8px;
  box-shadow: 0 3px 12px #003a3129; color: #00685d; width: max-content;
}
.photo-slot:not(:focus-within) .photo-tools, .dragging .photo-tools { display: none; }
.photo-tools.below { bottom: 4px; }
figure:first-of-type:not(:only-of-type) .photo-tools { left: 4px; transform: none; }
figure:last-of-type:not(:only-of-type) .photo-tools { right: 4px; left: auto; transform: none; }
.controls { display: flex; border-right: 1px solid #d5e5e2; padding-right: 3px; margin-right: 3px; }
.controls button {
  cursor: pointer; display: grid; place-items: center; color: inherit; width: 26px; height: 25px;
  padding: 0; border-radius: 5px; font: 600 12px/1 Arial, sans-serif;
}
.controls button:is(:hover, :focus-visible) { background: #dcf7f1; }
.controls button:disabled { color: #91aca7; cursor: default; }
.controls .reset { width: 44px; font-variant-numeric: tabular-nums; }
.controls button:focus-visible { outline: 2px solid #007568; }
</style>
