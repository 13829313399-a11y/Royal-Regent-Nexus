<script setup lang="ts">
import { ref } from 'vue'
import { Download } from '@lucide/vue'
import { downloadCopyAssistant } from './shippingCopyAssistant'

defineProps<{ reason: string }>()
defineEmits<{ close: [] }>()
const busy = ref(false)
const notice = ref('')
async function download() {
  if (busy.value) return
  busy.value = true
  try {
    await downloadCopyAssistant()
    notice.value = '请解压下载的 ZIP，双击 RR-Shipping-Copy.exe，再点原来的「复制」。'
  } catch (error) {
    notice.value = error instanceof Error && /[\u4e00-\u9fff]/.test(error.message)
      ? error.message : '助手下载失败，请检查网络后重试，或使用列表里的「下载」。'
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="my-2 flex flex-wrap items-center gap-2 rounded-md border border-emerald-200 bg-emerald-50 px-3 py-2 text-left text-xs text-emerald-950">
    <div class="min-w-0 flex-1 basis-64">
      <p class="font-semibold">在这台电脑上复制 Excel 文件</p>
      <p role="status" class="mt-1">{{ notice || reason }}</p>
      <p class="mt-1 text-[11px]">请用公司确认的 Windows 助手。此包仅限当前浏览器和网址，请勿转发。重启电脑后需重新运行。</p>
    </div>
    <button type="button" :disabled="busy" class="inline-flex items-center gap-1 rounded bg-emerald-700 px-2 py-1.5 font-semibold text-white disabled:opacity-60" @click="download">
      <Download class="size-3" />{{ busy ? '准备中…' : '下载复制助手' }}
    </button>
    <button type="button" class="p-1 text-slate-600" @click="$emit('close')">收起说明</button>
  </div>
</template>
