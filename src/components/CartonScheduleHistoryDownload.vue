<script setup lang="ts">
import { Download } from '@lucide/vue'
import { onBeforeUnmount, ref, watch } from 'vue'
import { downloadScheduleSummary } from '@/features/carton-procurement/scheduleSummary'
import { getApiErrorMessage } from '@/lib/http'

const props = defineProps<{ factoryId: string }>()
const downloading = ref(false)
const error = ref('')
let active: AbortController | undefined

function cancel() {
  active?.abort()
  active = undefined
  downloading.value = false
  error.value = ''
}

watch(() => props.factoryId, cancel, { flush: 'sync' })
onBeforeUnmount(cancel)

async function download() {
  if (active) return
  const controller = new AbortController()
  active = controller
  downloading.value = true
  error.value = ''
  try {
    await downloadScheduleSummary(props.factoryId, controller.signal)
  } catch (cause) {
    if (!controller.signal.aborted) error.value = `下载排期失败。${getApiErrorMessage(cause)}`
  } finally {
    if (active === controller) {
      downloading.value = false
      active = undefined
    }
  }
}
</script>

<template>
  <div class="min-w-0">
    <button type="button" class="carton-workspace-button !border-teal-200 !bg-teal-50/70 !text-teal-800 hover:!bg-teal-100"
      title="下载本厂全部客户当前有效排期" :disabled="downloading" @click="download">
      <Download class="size-4" aria-hidden="true" />{{ downloading ? '正在下载…' : ['huakang-a', 'huaxing', 'huadeng', 'huakang-b'].includes(factoryId) ? '导出全厂有效排期' : '下载排期' }}
    </button>
    <p v-if="error" role="alert" class="mt-2 max-w-xs text-xs text-amber-900">{{ error }}</p>
  </div>
</template>
