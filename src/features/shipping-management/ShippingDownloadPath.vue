<script setup lang="ts">
import { ref, watch } from 'vue'
import { Copy } from '@lucide/vue'

const props = withDefaults(defineProps<{ path: string; locationLabel?: string }>(), { locationLabel: '下载位置' })
const feedback = ref('')
watch(() => props.path, () => { feedback.value = '' })

async function copyPath() {
  const path = props.path
  try {
    await navigator.clipboard.writeText(path)
    if (props.path === path) feedback.value = `已复制${props.locationLabel}`
  } catch {
    if (props.path === path) feedback.value = '可选中路径后手动复制'
  }
}
</script>

<template>
  <div class="min-w-0 space-y-1.5">
    <div class="flex flex-wrap items-center gap-x-3 gap-y-1">
      <code class="min-w-0 max-w-full select-text break-all text-slate-700">{{ path }}</code>
      <button
        type="button"
        class="inline-flex min-h-7 shrink-0 items-center gap-1 rounded-md border border-emerald-200 bg-white px-2 font-semibold text-emerald-900 hover:bg-emerald-50 focus-visible:outline-2 focus-visible:outline-emerald-600"
        @click="copyPath"
      >
        <Copy class="size-3.5" aria-hidden="true" />
        复制{{ locationLabel }}
      </button>
    </div>
    <span role="status" :class="feedback ? 'text-emerald-800' : 'sr-only'">{{ feedback }}</span>
  </div>
</template>
