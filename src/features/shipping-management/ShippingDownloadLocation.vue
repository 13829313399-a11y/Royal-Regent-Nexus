<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { FolderDown } from '@lucide/vue'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import ShippingDownloadPath from './ShippingDownloadPath.vue'
import {
  canChooseShippingDownloadFolder,
  chooseShippingDownloadFolder,
  restoreShippingDownloadFolder,
  shippingDownloadFolderName,
  useBrowserDownloadFolder,
} from './downloadBlob'

const supported = canChooseShippingDownloadFolder()
const busy = ref(false)
const error = ref('')

onMounted(restoreShippingDownloadFolder)

async function chooseLocation(action: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    await action()
  } catch (failure) {
    if (!(failure instanceof DOMException && failure.name === 'AbortError')) {
      error.value = '无法设置下载文件夹，请重试或在浏览器设置中选择下载位置。'
    }
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <Popover>
    <PopoverTrigger as-child>
      <button type="button" class="ml-auto inline-flex h-7 shrink-0 items-center gap-1 whitespace-nowrap rounded-md px-1.5 text-[11px] font-medium text-emerald-100/90 hover:bg-white/10 focus-visible:outline-2 focus-visible:outline-emerald-200">
        <FolderDown class="size-4" aria-hidden="true" />
        分厂归档
      </button>
    </PopoverTrigger>
    <PopoverContent align="start" :collision-padding="12" class="space-y-3 border border-slate-200 bg-white text-xs shadow-lg">
      <div v-if="shippingDownloadFolderName" class="space-y-1.5">
        <p class="text-slate-600">当前保存目录（从所选文件夹起）</p>
        <ShippingDownloadPath :path="shippingDownloadFolderName" />
      </div>
      <p v-else class="text-slate-600">浏览器下载会在文件名前加上厂区名，单据原名不变。</p>
      <p v-if="supported" class="text-slate-600">选择文件夹后，按「船务表格 / 厂区 / 模块 / 年 / 月」分开保存，同名文件自动编号。</p>
      <p v-else class="text-slate-600">当前浏览器不支持自动建目录。可在支持选择文件夹的浏览器中启用分厂归档。</p>
      <div v-if="supported" class="flex flex-wrap gap-2">
        <button type="button" :disabled="busy" class="rounded-md bg-emerald-800 px-2.5 py-1.5 font-semibold text-white disabled:opacity-50" @click="chooseLocation(chooseShippingDownloadFolder)">
          选择文件夹
        </button>
        <button v-if="shippingDownloadFolderName" type="button" :disabled="busy" class="rounded-md border border-slate-200 px-2.5 py-1.5 font-semibold text-slate-700 disabled:opacity-50" @click="chooseLocation(useBrowserDownloadFolder)">
          使用浏览器默认位置
        </button>
      </div>
      <p v-if="error" role="alert" class="text-rose-700">{{ error }}</p>
    </PopoverContent>
  </Popover>
</template>
