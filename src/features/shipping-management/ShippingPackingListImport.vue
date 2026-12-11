<script setup lang="ts">
import { ref } from 'vue'
import { FileSpreadsheet } from '@lucide/vue'
import { previewShippingMail, type ShippingMailLine } from '@/api/shippingMail'
import { getApiErrorMessage } from '@/lib/http'

const props = defineProps<{ factoryId: string; label?: string }>()
const emit = defineEmits<{
  import: [lines: ShippingMailLine[], fileName: string]
  notify: [message: string]
}>()

const input = ref<HTMLInputElement | null>(null)
const importing = ref(false)

function pick() {
  if (!importing.value) input.value?.click()
}

async function onFile(event: Event) {
  const file = (event.target as HTMLInputElement).files?.[0]
  ;(event.target as HTMLInputElement).value = ''
  if (!file) return
  importing.value = true
  try {
    const preview = await previewShippingMail(props.factoryId, file)
    if (!preview.items?.length) {
      emit('notify', `${file.name} 未识别到装箱明细，请核对表头是否包含 Item #、Po#、CFS SO NO、箱、毛重、CBM。`)
      return
    }
    emit('import', preview.items, file.name)
    emit('notify', `已从 ${file.name} 识别 ${preview.items.length} 行装箱明细。`)
  } catch (error) {
    emit('notify', `导入装箱表失败：${getApiErrorMessage(error)}`)
  } finally {
    importing.value = false
  }
}
</script>

<template>
  <span class="inline-flex">
    <input
      ref="input"
      type="file"
      accept=".xlsx,.xlsm,.xls"
      class="sr-only"
      aria-label="选择装箱表文件"
      @change="onFile"
    >
    <button
      type="button"
      class="inline-flex h-8 items-center gap-1.5 rounded-lg border border-emerald-200 bg-white px-2.5 text-[12px] font-semibold text-emerald-800 transition hover:bg-emerald-50 disabled:opacity-60"
      :disabled="importing"
      @click="pick"
    >
      <FileSpreadsheet class="size-3.5" aria-hidden="true" />
      {{ importing ? '识别中…' : (label ?? '导入装箱表') }}
    </button>
  </span>
</template>
