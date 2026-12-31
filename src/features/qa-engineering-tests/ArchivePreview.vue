<script setup lang="ts">
import { computed, ref } from 'vue'
import { Download } from '@lucide/vue'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import Button from '@/components/ui/button/Button.vue'
import ApplicationCover from './applications/ApplicationCover.vue'
import { applicationFileName, type ApplicationRecord } from './applications/applicationRecords'
import { downloadWorkbook } from './ep/localWorkbook'
import type { ArchiveSheet } from './archiveWorkbook'

const props = defineProps<{
  preview: { application: ApplicationRecord } | { filename: string; sheets: ArchiveSheet[]; bytes: Uint8Array }
}>()
const emit = defineEmits<{ close: [] }>()
const selected = ref(0)
const sheet = computed(() => 'sheets' in props.preview ? props.preview.sheets[selected.value] : undefined)
const columns = computed(() => Math.max(1, ...sheet.value?.rows.map(row => row.cells.length) ?? []))
const name = computed(() => 'application' in props.preview ? applicationFileName(props.preview.application) : props.preview.filename)
function column(n: number) {
  return (n > 26 ? 'A' : '') + String.fromCharCode(65 + (n - 1) % 26)
}
</script>

<template>
  <Dialog :open="true" @update:open="open => { if (!open) emit('close') }">
    <DialogContent class="flex h-[calc(100dvh-2rem)] max-w-[970px] flex-col gap-3 bg-white p-3 sm:p-4">
      <div class="shrink-0 space-y-1 pr-10">
        <DialogTitle class="truncate text-base font-semibold" :title="name">{{ name }}</DialogTitle>
        <DialogDescription class="break-all text-xs">
          {{ 'application' in preview ? preview.application.filePath || '本机申请表记录' : '只读预览显示单元格内容。查看完整格式、图片和勾选项请下载原文件。' }}
        </DialogDescription>
      </div>
      <ApplicationCover v-if="'application' in preview" :form="preview.application.form" />
      <template v-else-if="sheet">
        <div class="flex flex-wrap items-center gap-2 text-xs">
          <select v-model="selected" aria-label="选择工作表" class="min-w-0 max-w-full rounded-md border px-2 py-2">
            <option v-for="(item, i) in preview.sheets" :key="i" :value="i">{{ item.name }}</option>
          </select>
          <Button variant="outline" size="sm" @click="downloadWorkbook(preview.bytes, preview.filename)"><Download class="size-4" />下载原文件</Button>
          <span v-if="sheet.clipped">仅预览前 200 行、40 列</span>
        </div>
        <div class="min-h-0 flex-1 overflow-auto rounded-md border">
          <table v-if="sheet.rows.length" :aria-label="sheet.name">
            <thead><tr><th></th><th v-for="i in columns" :key="i">{{ column(i) }}</th></tr></thead>
            <tbody><tr v-for="row in sheet.rows" :key="row.row">
              <th>{{ row.row }}</th>
              <td v-for="i in columns" :key="i">{{ row.cells[i - 1] }}</td>
            </tr></tbody>
          </table>
          <p v-else class="p-4 text-sm">当前工作表没有可预览的单元格内容。</p>
        </div>
      </template>
    </DialogContent>
  </Dialog>
</template>

<style scoped>
table { width: 100%; border-collapse: separate; border-spacing: 0; font-size: 12px; }
th, td { padding: 6px 10px; border: solid #e0e7ee; border-width: 0 1px 1px 0; }
th { position: sticky; background: #f1f6f8; color: #42576b; }
thead th { top: 0; z-index: 1; }
tbody th { left: 0; }
td { min-width: 70px; max-width: 290px; white-space: pre-wrap; overflow-wrap: anywhere; }
</style>
