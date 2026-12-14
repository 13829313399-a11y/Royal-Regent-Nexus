<script setup lang="ts">
import type { ShippingDownloadReceipt } from './downloadBlob'
import ShippingDownloadPath from './ShippingDownloadPath.vue'

defineProps<{ receipt: ShippingDownloadReceipt; count?: number }>()
</script>

<template>
  <section aria-label="下载回执" class="min-w-0 space-y-1.5 rounded-lg border border-emerald-100 bg-white px-3 py-2 text-left text-xs">
    <p class="break-words text-emerald-950" role="status">
      {{ receipt.path ? '已保存 · 文件位置（从所选文件夹起）' : receipt.message }}{{ count ? `（${count} 条）` : '' }}
    </p>
    <ShippingDownloadPath v-if="receipt.path" :path="receipt.path" />
    <p v-else class="text-slate-600">实际保存目录可在浏览器下载记录中点「在文件夹中显示」。</p>
  </section>
</template>
