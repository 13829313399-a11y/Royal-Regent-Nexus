<script setup lang="ts">
import { onScopeDispose, ref, watch } from 'vue'
import { compressShipmentImage } from '../utils/shipmentImages'
import { beginNavigationWrite } from '../auth/navigationState'
import IndoButton from './ui/IndoButton.vue'
import IndoModal from './ui/IndoModal.vue'
import { toast } from './ui/toast'

const props = defineProps<{
  images: string[]
  onChange?: (images: string[]) => void | boolean
}>()
const opened = ref(false)
const busy = ref(false)
const fileInput = ref<HTMLInputElement>()
const zoomed = ref<string>()
let revision = 0
watch([() => JSON.stringify(props.images), () => props.onChange], () => {
  revision++
  if (zoomed.value && !props.images.includes(zoomed.value)) zoomed.value = undefined
}, { flush: 'sync' })
onScopeDispose(() => { revision++ })

async function addImages(event: Event) {
  const input = event.target as HTMLInputElement
  const files = Array.from(input.files || [])
  input.value = ''
  if (!files.length || !props.onChange || busy.value) return
  const current = revision
  const finish = beginNavigationWrite()
  busy.value = true
  try {
    const next = new Set(props.images)
    for (const file of files) {
      const image = await compressShipmentImage(file)
      if (revision !== current) {
        toast.warning('明细已变化，请重新添加图片')
        return
      }
      next.add(image)
      if ([...next].reduce((size, value) => size + value.length, 0) > 256 * 1024)
        throw new Error('本行图片较多，请减少图片后再添加')
    }
    props.onChange([...next])
  } catch (error) {
    toast.error(error instanceof Error ? error.message : '图片读取失败')
  } finally {
    busy.value = false
    finish()
  }
}
function setOpen(open: boolean) {
  if (busy.value) return
  zoomed.value = undefined
  opened.value = open
}
</script>

<template>
  <button
    v-if="images.length || onChange"
    class="shipment-photos"
    type="button"
    :aria-label="images.length ? '查看图片（' + images.length + '张）' : '添加图片'"
    @click.stop="setOpen(true)"
    @keydown.stop
  >
    <template v-if="images.length">
      <img :src="images[0]" alt="物料图片" width="36" height="36" loading="lazy" />
      <small>{{ images.length }} 张</small>
    </template>
    <template v-else>添加图片</template>
  </button>
  <span v-else>无图片</span>
  <IndoModal
    v-if="opened"
    :open="opened"
    :title="'本行图片（' + images.length + ' 张）'"
    size="lg"
    @update:open="setOpen"
  >
    <template #extra v-if="onChange">
      <IndoButton size="sm" :loading="busy" @click="fileInput?.click()">添加图片（可多选）</IndoButton>
      <input
        ref="fileInput"
        hidden
        type="file"
        name="shipment-photos"
        aria-label="选择本行图片"
        multiple
        :disabled="busy"
        accept="image/png,image/jpeg,image/webp,image/bmp,image/gif"
        @change="addImages"
      />
    </template>
    <p v-if="!images.length">本行暂无图片</p>
    <div class="shipment-gallery">
      <div v-for="(image, index) in images" :key="index">
        <button type="button" class="shipment-photos" @click="zoomed = zoomed === image ? undefined : image">
          <img :src="image" :alt="'查看第 ' + (index + 1) + ' 张原图'" width="120" height="100" />
        </button>
        <IndoButton
          v-if="onChange"
          size="xs"
          variant="outline"
          :disabled="busy"
          @click="onChange(images.filter((_, i) => i !== index))"
        >
          移除第 {{ index + 1 }} 张
        </IndoButton>
      </div>
    </div>
    <button v-if="zoomed" class="shipment-photos enlarged" type="button" @click="zoomed = undefined">
      <img :src="zoomed" alt="收起大图" />
    </button>
  </IndoModal>
</template>

<style scoped>
.shipment-photos {
  position: relative;
  display: inline-grid;
  place-items: center;
  border: none;
  padding: 0;
  background: transparent;
  color: inherit;
  cursor: pointer;
}
.shipment-photos small {
  position: absolute;
  right: 0;
  bottom: 0;
  padding: 1px 3px;
  color: white;
  background: rgb(10 51 47 / 80%);
  white-space: nowrap;
  border-radius: 4px;
  font-size: 10px;
}
.shipment-photos img {
  object-fit: contain;
  max-width: 100%;
}
.shipment-gallery {
  display: flex;
  flex-wrap: wrap;
  gap: 16px;
}
.shipment-gallery > div {
  display: grid;
  gap: 6px;
}
.enlarged {
  margin-top: 16px;
  width: 100%;
  cursor: zoom-out;
}
.enlarged img {
  max-height: 65vh;
}
</style>
