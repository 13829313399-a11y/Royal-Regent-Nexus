<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { RotateCw } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import { getRotatedImageSize, isUsableCropSelection, normalizeCropSelection, selectionToImagePixels, type NormalizedCropSelection } from '@/lib/imageCrop'
import { encodeTransportPhoto, type TransportPhoto } from './transportPhotos'

const props = defineProps<{ photo: TransportPhoto }>()
const emit = defineEmits<{ close: []; apply: [photo: TransportPhoto] }>()
const image = new Image()
const canvas = ref<HTMLCanvasElement>()
const angle = ref(0)
const ready = ref(false)
const error = ref('')
const crop = ref<NormalizedCropSelection | null>(null)
const frame = computed(() => {
  const area = crop.value
  if (!area) return
  return { left: area.x * 100 + '%', top: area.y * 100 + '%', width: area.width * 100 + '%', height: area.height * 100 + '%' }
})

onMounted(async () => {
  image.src = props.photo.src
  try {
    await image.decode()
    draw(0)
  } catch {
    error.value = '照片预览失败，请返回后重新选择。'
  }
})

// Always redraw from the original so repeated rotations do not re-encode the image.
function draw(degrees: number) {
  const view = canvas.value
  if (!view) return
  angle.value = degrees % 360
  crop.value = null
  const size = getRotatedImageSize(props.photo.width, props.photo.height, angle.value)
  view.width = size.width
  view.height = size.height
  const context = view.getContext('2d')
  if (!context) throw new Error('无法创建画布')
  context.translate(view.width / 2, view.height / 2)
  context.rotate(angle.value * Math.PI / 180)
  context.drawImage(image, -props.photo.width / 2, -props.photo.height / 2)
  ready.value = true
}

function point(event: PointerEvent) {
  const rect = canvas.value!.getBoundingClientRect()
  return { x: (event.clientX - rect.left) / rect.width, y: (event.clientY - rect.top) / rect.height }
}

let start: { x: number; y: number } | undefined
function begin(event: PointerEvent) {
  if (!ready.value || !event.isPrimary || event.button !== 0) return
  canvas.value?.setPointerCapture(event.pointerId)
  start = point(event)
  crop.value = null
}

function move(event: PointerEvent) {
  if (start && event.isPrimary) crop.value = normalizeCropSelection(start, point(event))
}

function finish(event: PointerEvent) {
  if (!start || !event.isPrimary) return
  move(event)
  start = undefined
  if (!isUsableCropSelection(crop.value)) crop.value = null
}

function cancelSelection() {
  start = undefined
  crop.value = null
}

function adjustCrop(event: KeyboardEvent) {
  if (!ready.value || !['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(event.key)) return
  event.preventDefault()
  const area = crop.value ?? { x: 0.1, y: 0.1, width: 0.8, height: 0.8 }
  const horizontal = event.key === 'ArrowLeft' || event.key === 'ArrowRight'
  const delta = event.key === 'ArrowLeft' || event.key === 'ArrowUp' ? -0.02 : 0.02
  const origin = horizontal ? 'x' : 'y'
  const side = horizontal ? 'width' : 'height'
  if (event.shiftKey) area[side] = Math.max(0.08, Math.min(1 - area[origin], area[side] + delta))
  else area[origin] = Math.max(0, Math.min(1 - area[side], area[origin] + delta))
  crop.value = area
}

function apply() {
  const view = canvas.value
  if (!view || !ready.value) return
  if (!crop.value && !angle.value) return emit('close')
  try {
    if (!crop.value) return emit('apply', { ...props.photo, ...encodeTransportPhoto(view, view.width, view.height) })
    const { x, y, width, height } = selectionToImagePixels(crop.value, view.width, view.height, 0)
    const output = document.createElement('canvas')
    output.width = width
    output.height = height
    const context = output.getContext('2d')
    if (!context) throw new Error('无法创建画布')
    context.drawImage(view, x, y, width, height, 0, 0, width, height)
    emit('apply', { ...props.photo, ...encodeTransportPhoto(output, width, height) })
  } catch {
    error.value = '照片处理失败，请重试或返回保留原图。'
  }
}
</script>

<template>
  <div class="space-y-4 overflow-y-auto p-4 sm:p-6">
    <p class="text-sm text-slate-600">拖动框选要保留的区域。旋转会重置选框，点击「应用」后返回选图页面。</p>
    <div class="grid place-items-center overflow-hidden rounded-lg bg-slate-900">
      <div class="relative max-w-full overflow-hidden">
        <canvas ref="canvas" class="block max-h-[48dvh] max-w-full cursor-crosshair touch-none focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-blue-500"
          tabindex="0" aria-label="照片裁剪预览" aria-description="方向键移动选框，按住 Shift 和方向键调整大小。"
          @keydown="adjustCrop" @pointerdown="begin" @pointermove="move" @pointerup="finish" @pointercancel="cancelSelection" />
        <div v-if="frame" class="pointer-events-none absolute border-2 border-white shadow-[0_0_0_2000px_#0008]" :style="frame" />
      </div>
    </div>
    <p v-if="error" role="alert" class="text-sm text-red-700">{{ error }}</p>
    <div class="flex flex-wrap items-center gap-2">
      <Button type="button" variant="outline" :disabled="!ready" @click="draw(angle + 90)">
        <RotateCw aria-hidden="true" />旋转
      </Button>
      <Button type="button" variant="outline" :disabled="!crop && !angle" @click="draw(0)">重置</Button>
      <Button type="button" variant="outline" class="ml-auto" @click="emit('close')">返回</Button>
      <Button type="button" class="bg-blue-700 text-white hover:bg-blue-800" :disabled="!ready" @click="apply">应用</Button>
    </div>
  </div>
</template>
