<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { FolderDown } from '@lucide/vue'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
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
      <button type="button" class="inline-flex h-8 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-lg border border-slate-200 bg-white px-2.5 text-xs font-semibold text-slate-700 hover:border-teal-300 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-600">
        <FolderDown class="size-4" aria-hidden="true" />
        下载位置
      </button>
    </PopoverTrigger>
    <PopoverContent align="end" class="space-y-3 border border-slate-200 bg-white text-xs shadow-lg">
      <p class="break-words text-slate-600" role="status">当前位置 {{ shippingDownloadFolderName || '浏览器默认' }}</p>
      <p class="text-slate-600">
        {{ supported ? '请选择保存「船务表格」的文件夹。SO排出货单、W车单、车的出货单和补料分开保存，各自按北京时间划分年月。' : '当前浏览器使用默认下载位置。按模块和年月归档需要支持文件夹授权的浏览器。' }}
      </p>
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
