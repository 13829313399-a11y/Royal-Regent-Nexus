<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Download, FileArchive, FileSpreadsheet, X } from '@lucide/vue'
import { DialogClose, DialogContent, DialogDescription, DialogOverlay, DialogPortal, DialogRoot, DialogTitle, DialogTrigger } from 'reka-ui'
import { internalQuoteApi, type ApiInternalQuoteTemplate } from '@/api/internalQuote'
import { getApiErrorMessage } from '@/lib/http'
import { useInternalQuoteDeskStore } from '@/stores/internalQuoteDesk'

const props = defineProps<{ factoryId: string; factoryName: string }>()
const store = useInternalQuoteDeskStore()
const open = ref(false)
const templates = ref<ApiInternalQuoteTemplate[]>([])
const loading = ref(false)
const downloading = ref('')
const listError = ref('')
const downloadError = ref('')
let session: AbortController | undefined

const groups = computed(() => {
  const departments = new Map<string, ApiInternalQuoteTemplate[]>()
  for (const item of templates.value) {
    const rows = departments.get(item.department_name)
    if (rows) rows.push(item)
    else departments.set(item.department_name, [item])
  }
  return departments
})

async function loadCatalog() {
  if (!session || loading.value) return
  const { signal } = session
  loading.value = true
  listError.value = ''
  try {
    const items = await internalQuoteApi.listTemplates(props.factoryId, signal)
    if (!signal.aborted) templates.value = items
  } catch (error) {
    if (!signal.aborted) listError.value = getApiErrorMessage(error)
  } finally {
    if (!signal.aborted) loading.value = false
  }
}

watch([open, () => props.factoryId], ([visible], _, onCleanup) => {
  templates.value = []
  loading.value = false
  downloading.value = ''
  listError.value = ''
  downloadError.value = ''
  if (!visible) return
  const controller = new AbortController()
  session = controller
  onCleanup(() => { controller.abort(); session = undefined })
  void loadCatalog()
}, { flush: 'sync' })

async function download(item?: ApiInternalQuoteTemplate) {
  if (!session || downloading.value) return
  const { signal } = session
  const type = item?.import_type ?? 'bundle'
  downloading.value = type
  downloadError.value = ''
  try {
    await store.downloadLibraryTemplate(props.factoryId, type, item?.file_name ?? '内部报价模板.zip', signal)
  } catch (error) {
    if (!signal.aborted) downloadError.value = getApiErrorMessage(error)
  } finally {
    if (!signal.aborted) downloading.value = ''
  }
}
</script>

<template>
  <DialogRoot v-model:open="open">
    <DialogTrigger as-child>
      <button type="button" class="template-trigger"><Download aria-hidden="true" />模板下载</button>
    </DialogTrigger>
    <DialogPortal>
      <DialogOverlay class="fixed inset-0 z-[149] bg-slate-950/45" />
      <DialogContent class="template-dialog">
        <header class="template-heading">
          <div>
            <DialogTitle class="text-lg font-bold text-slate-950">报价模板下载</DialogTitle>
            <DialogDescription class="mt-1 text-sm text-slate-600">{{ factoryName }} · 按部门下载 Excel，填好后在对应部门导入。</DialogDescription>
          </div>
          <DialogClose as-child><button type="button" class="close-button" aria-label="关闭模板下载"><X aria-hidden="true" /></button></DialogClose>
        </header>
        <div class="bundle-bar">
          <button type="button" class="bundle-button" :disabled="!templates.length || !!downloading" @click="download()">
            <FileArchive aria-hidden="true" />{{ downloading === 'bundle' ? '正在下载…' : '下载全部模板（ZIP）' }}
          </button>
          <span v-if="templates.length">{{ groups.size }} 个部门 · {{ templates.length }} 份模板</span>
        </div>
        <p v-if="downloadError" role="alert" class="download-error">下载失败，{{ downloadError }}。可再次点击下载。</p>
        <div class="template-list" :aria-busy="loading">
          <p v-if="loading" role="status">正在读取模板…</p>
          <div v-else-if="listError" class="list-error">
            <p role="alert">模板列表加载失败，{{ listError }}</p>
            <button type="button" class="retry-button" @click="loadCatalog">重新加载</button>
          </div>
          <p v-else-if="!templates.length" role="status">当前厂区暂无可下载模板。</p>
          <section v-for="[name, items] in groups" :key="name" :aria-label="name">
            <h3>{{ name }}</h3>
            <ul>
              <li v-for="item in items" :key="item.import_type">
                <FileSpreadsheet class="file-icon" aria-hidden="true" />
                <div class="file-label"><span>{{ item.title }}</span><small v-if="item.note">{{ item.note }}</small></div>
                <button type="button" class="single-button" :aria-label="'下载' + item.title" :disabled="!!downloading" @click="download(item)">
                  <Download aria-hidden="true" />{{ downloading === item.import_type ? '下载中…' : '下载' }}
                </button>
              </li>
            </ul>
          </section>
        </div>
      </DialogContent>
    </DialogPortal>
  </DialogRoot>
</template>

<style scoped>
.template-trigger, .bundle-button, .single-button, .retry-button, .close-button { display: inline-flex; align-items: center; justify-content: center; gap: 6px; border-radius: 8px; font-weight: 650; }
.template-trigger { border: 1px solid #99f6e4; padding: 7px 11px; color: #115e59; background: #f0fdfa; }
button svg { width: 16px; height: 16px; }
button:focus-visible { outline: 2px solid #0f766e; outline-offset: 2px; }
button:disabled { opacity: .55; cursor: default; }
.template-dialog { position: fixed; z-index: 150; left: 50%; top: 50%; transform: translate(-50%, -50%); display: flex; flex-direction: column; width: min(36rem, calc(100% - 1.5rem)); max-height: min(85dvh, 49rem); overflow: hidden; border-radius: 14px; background: white; box-shadow: 0 20px 64px #0f172a3d; color: #334155; }
.template-heading, .bundle-bar, .template-list li { display: flex; align-items: center; gap: 12px; }
.template-heading { align-items: flex-start; justify-content: space-between; padding: 20px 22px 14px; }
.close-button { width: 32px; height: 32px; flex: none; }
.bundle-bar { flex-wrap: wrap; padding: 0 22px 14px; border-bottom: 1px solid #e2e8f0; font-size: 12px; }
.bundle-button, .retry-button { padding: 8px 12px; background: #0f766e; color: white; }
.template-list { min-height: 0; overflow-y: auto; overscroll-behavior: contain; padding: 14px 22px 20px; font-size: 14px; }
.template-list section + section { margin-top: 14px; }
.template-list h3 { margin-bottom: 3px; font-size: 13px; font-weight: 700; color: #115e59; }
.template-list li { min-height: 42px; padding: 4px 0; border-bottom: 1px solid #e2e8f0; }
.file-icon { width: 17px; height: 17px; flex: none; color: #64748b; }
.file-label { flex: 1; min-width: 0; overflow-wrap: anywhere; }
.file-label small { display: block; font-size: 12px; color: #475569; }
.single-button { padding: 6px 8px; flex: none; color: #115e59; }
.single-button:hover:enabled, .close-button:hover, .template-trigger:hover { background: #ccfbf1; }
.download-error, .list-error { color: #9a3412; font-size: 13px; }
.download-error { padding: 8px 22px; background: #fff7ed; }
.retry-button { margin-top: 8px; }
</style>
