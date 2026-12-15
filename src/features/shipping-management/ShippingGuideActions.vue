<script setup lang="ts">
import { computed, onScopeDispose, ref, shallowRef, watch } from 'vue'
import { BookOpen, ChevronDown, Download } from '@lucide/vue'
import { importShippingGuide, openShippingGuide, shippingGuideDownloadUrl } from '@/api/shippingMail'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { getAuthenticationGeneration } from '@/lib/authenticationGeneration'
import { getApiErrorMessage } from '@/lib/http'
import { useAuthStore } from '@/stores/auth'
import ShippingDownloadPath from './ShippingDownloadPath.vue'

const props = defineProps<{ factoryId: string }>()
const emit = defineEmits<{ notify: [message: string] }>()
const auth = useAuthStore()
const canImport = computed(() => auth.can('shipping:write', props.factoryId))
const local = ['127.0.0.1', 'localhost', '[::1]'].includes(window.location.hostname)
const canOpen = computed(() => local && canImport.value)
const downloadUrl = computed(() => shippingGuideDownloadUrl(props.factoryId))
const menuOpen = ref(false)
const opening = ref(false)
const importing = ref(false)
const error = ref('')
const editPath = ref('')
const guideFile = shallowRef<File>()
const fileInput = ref<HTMLInputElement>()
const lifetime = new AbortController()
onScopeDispose(() => lifetime.abort())
watch(menuOpen, open => { if (!open) guideFile.value = undefined })

async function editGuide() {
  if (!canOpen.value || opening.value || importing.value) return
  const generation = getAuthenticationGeneration()
  opening.value = true
  error.value = ''
  try {
    const { filename, edit_path } = await openShippingGuide(props.factoryId)
    if (!lifetime.signal.aborted && generation === getAuthenticationGeneration()) {
      editPath.value = edit_path
      emit('notify', `已请求打开《${filename}》的编辑副本。按 Ctrl+S 保存后，可从指南菜单导入更新。`)
    }
  } catch (failure) {
    if (!lifetime.signal.aborted && generation === getAuthenticationGeneration()) {
      error.value = getApiErrorMessage(failure)
      menuOpen.value = true
    }
  } finally {
    opening.value = false
  }
}

async function importGuide() {
  const file = guideFile.value
  if (!file || !canImport.value || importing.value || opening.value) return
  const generation = getAuthenticationGeneration()
  importing.value = true
  error.value = ''
  try {
    const { filename } = await importShippingGuide(props.factoryId, file, lifetime.signal)
    if (lifetime.signal.aborted || generation !== getAuthenticationGeneration()) return
    guideFile.value = undefined
    if (fileInput.value) fileInput.value.value = ''
    menuOpen.value = false
    emit('notify', `已将《${filename}》保存为当前厂区的船务指南。`)
  } catch (failure) {
    if (!lifetime.signal.aborted && generation === getAuthenticationGeneration()) {
      error.value = getApiErrorMessage(failure)
    }
  } finally {
    importing.value = false
  }
}
</script>

<template>
  <div class="inline-flex shrink-0 rounded-lg border border-slate-200 bg-white text-xs font-semibold text-slate-700">
    <component
      :is="canOpen ? 'button' : 'a'"
      :type="canOpen ? 'button' : undefined"
      :href="canOpen ? undefined : downloadUrl"
      :disabled="canOpen && (opening || importing)"
      :title="canOpen ? '打开船务指南编辑副本' : '下载最新版船务指南'"
      class="inline-flex h-[30px] items-center gap-1.5 whitespace-nowrap rounded-l-lg px-2.5 hover:text-teal-800 focus-visible:outline-2 focus-visible:outline-teal-600 disabled:opacity-60"
      @click="editGuide"
    >
      <BookOpen class="size-4" aria-hidden="true" />
      {{ opening ? '正在打开…' : '船务指南' }}
    </component>
    <Popover v-if="canImport" v-model:open="menuOpen">
      <PopoverTrigger as-child>
        <button type="button" aria-label="船务指南文件操作" class="inline-flex h-[30px] w-7 items-center justify-center rounded-r-lg border-l border-slate-200 hover:bg-emerald-50 focus-visible:outline-2 focus-visible:outline-teal-600">
          <ChevronDown class="size-3.5" aria-hidden="true" />
        </button>
      </PopoverTrigger>
      <PopoverContent align="end" aria-label="船务指南文件操作" class="w-80 max-w-[calc(100vw-2rem)] space-y-3 rounded-xl border border-emerald-100 bg-white p-3 text-xs">
        <a :href="downloadUrl" class="inline-flex min-h-8 items-center gap-1.5 rounded-md border border-emerald-200 px-2.5 font-semibold text-emerald-900 hover:bg-emerald-50 focus-visible:outline-2 focus-visible:outline-emerald-600">
          <Download class="size-3.5" aria-hidden="true" />下载指南副本
        </a>
        <p class="text-slate-600">在 WPS 修改并保存后，选择 PPT 或 PPTX 文件，导入为当前厂区的指南。</p>
        <div v-if="editPath" class="space-y-1.5 rounded-md bg-emerald-50 p-2">
          <p class="text-slate-600">最近打开的编辑副本</p>
          <ShippingDownloadPath :path="editPath" location-label="编辑副本路径" />
        </div>
        <form class="space-y-2" @submit.prevent="importGuide">
          <input
            ref="fileInput"
            type="file"
            accept=".ppt,.pptx"
            aria-label="选择更新后的指南文件"
            :disabled="importing"
            class="block w-full text-slate-700 file:mr-2 file:rounded-md file:border-0 file:bg-emerald-50 file:px-2 file:py-1.5 file:font-semibold file:text-emerald-900 focus-visible:outline-2 focus-visible:outline-emerald-600"
            @change="guideFile = ($event.target as HTMLInputElement).files?.[0]"
          >
          <button type="submit" :disabled="!guideFile || opening || importing" class="min-h-8 rounded-md bg-emerald-800 px-2.5 font-semibold text-white hover:bg-emerald-900 focus-visible:outline-2 focus-visible:outline-emerald-600 disabled:opacity-50">
            {{ importing ? '导入中…' : '导入并保存' }}
          </button>
        </form>
        <p v-if="error" role="alert" class="break-words text-rose-700">{{ error }}</p>
      </PopoverContent>
    </Popover>
  </div>
</template>
