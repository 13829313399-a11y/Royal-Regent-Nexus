<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { FileSpreadsheet, FolderOpen, Search } from '@lucide/vue'
import Button from '@/components/ui/button/Button.vue'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { QA_TEST_STAGES } from './catalog'
import { epWorkbookName } from './ep/workbookName'
import type { QaEngineeringTest, QaEngineeringTestStage } from './types'

const props = defineProps<{
  open: boolean
  factoryLabel: string
  localStage: QaEngineeringTestStage
  busy: boolean
  error: string
  records: QaEngineeringTest[]
}>()

const emit = defineEmits<{
  'update:open': [open: boolean]
  convert: [id: string]
  pick: []
}>()

const sourceId = defineModel<string>('sourceId', { required: true })
const picking = computed(() => props.busy && !sourceId.value)
const query = ref('')
const stage = ref<QaEngineeringTestStage | ''>('')
const documents = computed(() => props.records.map(row => {
  const name = epWorkbookName(row.epReport?.documentName) || epWorkbookName(row.documentName)
  const title = name ? name + '.xlsx' : row.sample.name || row.id
  const info = [name && row.sample.name, row.sample.sku, row.sample.customer, row.id].filter(Boolean).join(' · ')
  return { row, title, info, search: [title, info, row.createdAt].join(' ').toLowerCase() }
}).sort((a, b) => b.row.createdAt.localeCompare(a.row.createdAt) || b.row.id.localeCompare(a.row.id)))
const matches = computed(() => {
  const needle = query.value.trim().toLowerCase()
  return documents.value.filter(item => (!stage.value || item.row.stage === stage.value) && item.search.includes(needle))
})
const selected = computed(() => matches.value.find(item => item.row.epWorkbookId === sourceId.value))

function resetSearch() {
  query.value = ''
  stage.value = ''
}
watch(() => props.open, resetSearch)
watch(matches, () => {
  if (sourceId.value && !selected.value && !props.busy) sourceId.value = ''
})

function pickLocal() {
  resetSearch()
  emit('pick')
}
</script>

<template>
  <Dialog :open="open" @update:open="(value: boolean) => emit('update:open', value)">
    <DialogContent class="qae-convert-dialog max-w-2xl gap-4 bg-white p-5" :show-close-button="!busy">
      <DialogHeader>
        <DialogTitle>转换 FEP/PP</DialogTitle>
        <DialogDescription>
          {{ factoryLabel }} · 选择一份待测试或测试中的全面测试报告。转换后保留原文件。
        </DialogDescription>
      </DialogHeader>

      <div class="-m-1 flex min-h-0 flex-col gap-3 overflow-y-auto p-1">
        <div class="flex items-center justify-between gap-2">
          <h3 class="text-sm font-semibold">已生成的文档</h3>
          <span class="text-xs text-slate-600" aria-live="polite">{{ matches.length }} 份可选</span>
        </div>
        <div v-if="records.length" class="flex gap-2">
          <label class="qae-field relative min-w-0 flex-1">
            <Search class="pointer-events-none absolute left-2.5 top-3 size-4 text-slate-500" aria-hidden="true" />
            <input v-model="query" type="search" aria-label="搜索已生成的文档" :disabled="busy"
              class="pl-8!" placeholder="搜文档名、产品、货号、客户">
          </label>
          <label class="qae-field shrink-0">
            <select v-model="stage" aria-label="原表阶段" :disabled="busy">
              <option value="">全部阶段</option>
              <option v-for="item in QA_TEST_STAGES" :key="item" :value="item">{{ item }}</option>
            </select>
          </label>
        </div>
        <div class="max-h-[min(36dvh,320px)] shrink-0 overflow-y-auto rounded-lg border border-slate-200"
          role="radiogroup" aria-label="已生成的全面测试报告">
          <label v-for="{ row, title, info } in matches" :key="row.epWorkbookId"
            class="flex cursor-pointer items-start gap-2.5 border-b border-slate-100 px-3 py-3 last:border-0 hover:bg-slate-50 has-checked:bg-teal-50">
            <input v-model="sourceId" type="radio" name="conversion-source" :value="row.epWorkbookId" :disabled="busy"
              class="mt-0.5 size-4 shrink-0 accent-teal-700">
            <span class="min-w-0 flex-1 break-all">
              <span class="block text-sm font-semibold leading-5 text-slate-900">{{ title }}</span>
              <span class="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs leading-5 text-slate-600">
                <span class="rounded bg-slate-100 px-1.5 font-semibold text-slate-700">{{ row.stage }}</span>
                <span>{{ info }}</span>
                <time class="tabular-nums sm:ml-auto">{{ row.createdAt }}</time>
              </span>
            </span>
          </label>
          <p v-if="!matches.length" class="px-3 py-6 text-center text-sm text-slate-600">
            {{ records.length ? '没有匹配的文档，请调整搜索词或阶段。' : '当前厂区暂无可转换的报告，可从本机选择原表。' }}
          </p>
        </div>
        <div v-if="selected" role="status" class="flex gap-2 break-all text-xs leading-5 text-teal-800">
          <FileSpreadsheet class="mt-0.5 size-4 shrink-0" aria-hidden="true" />
          <span>已选 {{ selected.row.stage }} 原表 · {{ selected.title }}</span>
        </div>
        <div class="flex flex-wrap items-center gap-2 border-t border-slate-200 pt-3">
          <Button type="button" variant="outline" size="sm" :disabled="busy" @click="pickLocal">
            <FolderOpen aria-hidden="true" />{{ picking ? '正在选择文件…' : '选择文件' }}
          </Button>
          <span class="text-xs text-slate-600">从本机登记 {{ localStage }} 原表 · 01 / 02 格式 · .xlsx</span>
          <p class="w-full text-xs leading-5 text-slate-500">外部文件会复制到桌面的「EP测试报告」文件夹并登记到当前厂区。</p>
        </div>
        <p v-if="error" role="alert" class="break-words text-sm text-red-700">{{ error }}</p>
      </div>

      <DialogFooter class="mt-0">
        <Button variant="outline" size="sm" :disabled="busy" @click="emit('update:open', false)">取消</Button>
        <Button size="sm" :disabled="!selected || busy" @click="selected && emit('convert', sourceId)">{{ busy && !picking ? '正在转换…' : '生成 FEP 和 PP 两份表格' }}</Button>
      </DialogFooter>
    </DialogContent>
  </Dialog>
</template>
