<script setup lang="ts">
import { ref, watch, onMounted, onBeforeUnmount } from 'vue'
import { ImagePlus } from '@lucide/vue'
import { api } from '../../api/client'
import { uploadImageFile } from '../../utils/imageUpload'
import { toast } from '../../components/ui/toast'
import IndoModal from '../../components/ui/IndoModal.vue'
const props = defineProps<{ modelValue?: string; disabled?: boolean }>()
const emit = defineEmits<{ 'update:modelValue': [value: string | undefined]; pending: [change: number] }>()
const root = ref<HTMLElement>(),
  input = ref<HTMLInputElement>(),
  visible = ref(false),
  src = ref(''),
  preview = ref(false),
  busy = ref(false)
let observer: IntersectionObserver | undefined,
  alive = true
onMounted(() => {
  if (!root.value || typeof IntersectionObserver === 'undefined') {
    visible.value = true
    return
  }
  observer = new IntersectionObserver(
    ([entry]) => {
      if (entry.isIntersecting) {
        visible.value = true
        observer?.disconnect()
      }
    },
    { rootMargin: '150px' },
  )
  observer.observe(root.value)
})
onBeforeUnmount(() => {
  alive = false
  observer?.disconnect()
  if (busy.value) emit('pending', -1)
})
watch(
  () => [visible.value, props.modelValue] as const,
  async ([show, id], _, cleanup) => {
    let active = true
    cleanup(() => {
      active = false
    })
    src.value = ''
    if (!show || !id) return
    try {
      const { data } = await api.get<{ data_url?: string }>('/images/' + encodeURIComponent(id))
      if (active) src.value = data.data_url || ''
    } catch {}
  },
  { immediate: true },
)
async function upload(ev: Event) {
  const el = ev.target as HTMLInputElement,
    file = el.files?.[0]
  el.value = ''
  if (props.disabled || busy.value || !file) return
  busy.value = true
  emit('pending', 1)
  try {
    const id = await uploadImageFile(file, { maxDim: 400, quality: 0.75 })
    if (alive) {
      emit('update:modelValue', id)
      toast.success('已上传')
    }
  } catch (e) {
    toast.error('上传失败：' + String(e))
  } finally {
    busy.value = false
    if (alive) emit('pending', -1)
  }
}
function openPreview() {
  visible.value = true
  preview.value = true
}
</script>
<template>
  <div ref="root">
    <button v-if="modelValue" type="button" aria-label="预览图片" @click="openPreview">
      <img v-if="src" class="thumb" :src="src" alt="物料缩略图" />
      <span v-else>查看图片</span>
    </button>
    <input name="product-image-file" ref="input" hidden type="file" accept="image/*" @change="upload" />
    <div class="row-actions">
      <button class="data-link" :disabled="disabled || busy" aria-label="上传图片" @click="input?.click()">
        <ImagePlus :size="16" />
        {{ busy ? '上传中' : modelValue ? '更换' : '上传' }}
      </button>
      <button
        v-if="modelValue"
        class="data-link danger"
        :disabled="disabled || busy"
        @click="$emit('update:modelValue', undefined)"
      >
        清除
      </button>
    </div>
    <IndoModal v-model:open="preview" title="图片预览" size="lg">
      <img v-if="src" class="image-preview" :src="src" alt="物料图片" />
      <p v-else>暂未取得图片</p>
    </IndoModal>
  </div>
</template>
