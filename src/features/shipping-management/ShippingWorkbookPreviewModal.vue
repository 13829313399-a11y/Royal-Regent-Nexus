<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch, type CSSProperties } from 'vue'
import { Download, FileSpreadsheet, Maximize2, Minimize2, Minus, Plus, X } from '@lucide/vue'
import { FocusScope } from 'reka-ui'
import type { WorkbookPreviewCell, WorkbookPreviewSheet } from '@/api/shippingMail'
import type { ShippingDownloadReceipt } from './downloadBlob'
import ShippingDownloadFeedback from './ShippingDownloadFeedback.vue'

const props = defineProps<{
  filename: string
  sheets: WorkbookPreviewSheet[]
  canDownload?: boolean
  downloadHref?: string
  browserDownloadHref?: string
  downloadBusy?: boolean
  statusMessage?: string
  downloadReceipt?: ShippingDownloadReceipt
  loading?: boolean
  previewError?: string
  previewNote?: string
}>()

const emit = defineEmits<{
  close: []
  download: []
}>()

const closeButton = ref<HTMLButtonElement | null>(null)
const trigger = typeof document !== 'undefined' && document.activeElement instanceof HTMLElement
  ? document.activeElement
  : null

onMounted(async () => {
  await nextTick()
  closeButton.value?.focus({ preventScroll: true })
})

function restoreTrigger(event: Event) {
  if (!trigger?.isConnected) return
  event.preventDefault()
  void nextTick(() => trigger.focus({ preventScroll: true }))
}

const activeIndex = ref(0)
const zoom = ref(100)
const expanded = ref(false)
const viewport = ref<HTMLElement>()

function escapePreview() {
  if (expanded.value) expanded.value = false
  else emit('close')
}

watch(() => props.sheets, () => {
  activeIndex.value = 0
  zoom.value = 100
})
watch(activeIndex, () => viewport.value?.scrollTo?.(0, 0))

const currentSheet = computed(() => props.sheets[activeIndex.value] ?? props.sheets[0] ?? null)
const columnCount = computed(() => {
  if (!currentSheet.value) return 0
  if (currentSheet.value.cells?.length) {
    return currentSheet.value.cells.reduce((max, row) => Math.max(max, row.length), 0)
  }
  return currentSheet.value.rows.reduce((max, row) => Math.max(max, row.length), 0)
})
const colWidths = computed(() => {
  const widths = currentSheet.value?.colWidths ?? []
  return Array.from({ length: columnCount.value }, (_, idx) => widths[idx] || 90)
})
// Keep wrapped columns readable while allowing numbers to expand beyond a narrow template column.
const sheetWidth = computed(() => colWidths.value.reduce((sum, width) => sum + width, 0))
const rowHeights = computed(() => currentSheet.value?.rowHeights ?? [])

function visibleCells(row: WorkbookPreviewCell[]) {
  return row.filter((cell) => !cell.skip)
}

function canOverflowRight(row: WorkbookPreviewCell[], index: number, cell: WorkbookPreviewCell) {
  if (cell.wrap || cell.v.includes('\n') || (cell.align && cell.align !== 'left')) return false
  const next = row[index + 1]
  if (!next) return true
  return !next.v && !next.bg && !next.border?.l && !cell.border?.r
}

function cellStyle(cell: WorkbookPreviewCell, row: WorkbookPreviewCell[], index: number): CSSProperties {
  const overflow = canOverflowRight(row, index, cell)
  return {
    backgroundColor: cell.bg || undefined,
    color: cell.color || '#111827',
    fontWeight: cell.bold ? 700 : 400,
    fontStyle: cell.italic ? 'italic' : 'normal',
    textDecoration: cell.underline ? 'underline' : 'none',
    fontSize: `${Math.round((cell.fontSize || 10) * 1.25)}px`,
    fontFamily: cell.fontFamily ? `"${cell.fontFamily}", "Microsoft YaHei", sans-serif` : '"Microsoft YaHei", sans-serif',
    textAlign: cell.align || 'left',
    verticalAlign: cell.valign || 'middle',
    whiteSpace: cell.wrap || cell.v.includes('\n') ? 'pre-wrap' : 'nowrap',
    overflow: overflow ? 'visible' : 'hidden',
    textOverflow: overflow ? 'clip' : 'ellipsis',
    padding: '2px 6px',
    borderTop: cell.border?.t,
    borderRight: cell.border?.r,
    borderBottom: cell.border?.b,
    borderLeft: cell.border?.l,
  }
}
</script>

<template>
  <Teleport to="body">
    <FocusScope as-child loop trapped @unmount-auto-focus="restoreTrigger">
  <div
    class="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/45"
    :class="{ 'p-3': !expanded }"
    role="dialog"
    aria-modal="true"
    aria-label="表格预览"
    @click.self="emit('close')"
    @keydown.esc.stop.prevent="escapePreview"
  >
    <section class="flex min-w-0 flex-col overflow-hidden border border-emerald-200 bg-white shadow-2xl"
      :class="expanded ? 'h-full w-full' : 'max-h-[92dvh] w-[96vw] max-w-[1440px] rounded-xl'">
      <header class="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-emerald-100 bg-emerald-50/70 px-3 py-2.5">
        <div class="flex min-w-0 flex-auto items-center gap-2 sm:flex-1">
          <FileSpreadsheet class="size-4 shrink-0 text-emerald-700" aria-hidden="true" />
          <div class="min-w-0">
            <h3 class="truncate text-[13px] font-bold text-emerald-950">{{ filename }}</h3>
          </div>
        </div>
        <div class="flex max-w-full flex-wrap items-center gap-1.5">
          <div v-if="currentSheet" role="group" aria-label="预览缩放"
            class="inline-flex items-center divide-x divide-emerald-100 rounded-md border border-emerald-200 bg-white text-xs font-semibold text-emerald-900">
            <button type="button" class="grid size-7 place-items-center hover:bg-emerald-50 disabled:opacity-35"
              aria-label="缩小" title="缩小" :disabled="zoom <= 50" @click="zoom -= 25"><Minus class="size-3.5" /></button>
            <button type="button" class="h-7 w-14 tabular-nums hover:bg-emerald-50" aria-label="还原到 100%" title="还原到 100%" @click="zoom = 100">
              <span aria-live="polite">{{ zoom }}%</span>
            </button>
            <button type="button" class="grid size-7 place-items-center hover:bg-emerald-50 disabled:opacity-35"
              aria-label="放大" title="放大" :disabled="zoom >= 300" @click="zoom += 25"><Plus class="size-3.5" /></button>
          </div>
          <button type="button" class="inline-flex h-7 items-center gap-1 rounded-md border border-emerald-200 bg-white px-2 text-[11px] font-semibold text-emerald-800 hover:bg-emerald-50"
            :aria-pressed="expanded" @click="expanded = !expanded">
            <Minimize2 v-if="expanded" class="size-3.5" /><Maximize2 v-else class="size-3.5" />{{ expanded ? '退出全屏' : '全屏' }}
          </button>
          <a
            v-if="downloadHref"
            :href="downloadHref"
            :download="filename"
            class="inline-flex h-7 items-center gap-1 rounded-md border border-emerald-200 bg-white px-2.5 text-[11px] font-semibold text-emerald-800 hover:bg-emerald-50"
          >
            <Download class="size-3.5" />下载原文件
          </a>
          <button
            v-else-if="canDownload"
            type="button"
            :disabled="downloadBusy"
            class="inline-flex h-7 items-center gap-1 rounded-md border border-emerald-200 bg-white px-2.5 text-[11px] font-semibold text-emerald-800 hover:bg-emerald-50 disabled:opacity-50"
            @click="emit('download')"
          >
            <Download class="size-3.5" />下载原文件
          </button>
          <a
            v-if="browserDownloadHref"
            :href="browserDownloadHref"
            :download="filename"
            target="_blank"
            rel="noopener"
            class="px-1 text-[11px] font-semibold text-emerald-800 underline"
          >使用浏览器下载</a>
          <button
            ref="closeButton"
            type="button"
            class="inline-flex h-7 items-center gap-1 rounded-md border border-slate-200 bg-white px-2.5 text-[11px] font-semibold text-slate-600 hover:bg-slate-50"
            aria-label="关闭表格预览"
            @click="emit('close')"
          >
            <X class="size-3.5" />关闭
          </button>
        </div>
      </header>

      <div v-if="sheets.length > 1" class="flex shrink-0 gap-1 overflow-x-auto whitespace-nowrap border-b border-slate-100 bg-slate-50/70 px-4 py-1.5">
        <button
          v-for="(sheet, index) in sheets"
          :key="sheet.name"
          type="button"
          class="rounded px-2.5 py-1 text-[11px] font-semibold transition"
          :class="index === activeIndex ? 'bg-emerald-700 text-white' : 'bg-white text-slate-600 hover:bg-emerald-50'"
          @click="activeIndex = index"
        >
          {{ sheet.name }}
        </button>
      </div>

      <div ref="viewport" role="region" aria-label="表格内容" tabindex="0" class="min-h-0 flex-auto overflow-auto overscroll-contain bg-slate-100/80 p-3">
        <ShippingDownloadFeedback v-if="downloadReceipt" :receipt="downloadReceipt" class="mb-2" />
        <p v-else-if="statusMessage" role="status" class="mb-2 text-[12px] text-slate-600">{{ statusMessage }}</p>
        <p v-if="currentSheet?.truncated" role="status" class="mb-2 rounded bg-amber-50 px-3 py-2 text-xs text-amber-900">
          此工作表共 {{ currentSheet.totalRows }} 行、{{ currentSheet.totalColumns }} 列，网页显示部分内容。{{ canDownload ? '下载原文件可查看完整表格。' : '' }}
        </p>
        <p v-if="previewNote && !loading && !previewError && currentSheet" class="mb-2 text-[12px] text-slate-600">{{ previewNote }}</p>
        <p v-if="loading" role="status" class="rounded bg-white p-3 text-[12px] text-slate-600">正在读取表格…</p>
        <p v-else-if="previewError" role="alert" class="rounded bg-rose-50 p-3 text-[12px] text-rose-800">{{ previewError }}</p>
        <div v-else-if="currentSheet && currentSheet.cells?.length" :style="{ zoom: zoom / 100 }" class="inline-block min-w-full rounded bg-white p-2 shadow-sm">
          <table class="border-collapse bg-white" :style="{ minWidth: `${sheetWidth}px` }">
            <!-- Row and column gridlines yield to workbook borders, including beside merged cells. -->
            <colgroup>
              <col v-for="(w, idx) in colWidths" :key="idx" class="border-x border-gray-200" :style="{ width: `${w}px` }">
            </colgroup>
            <tbody>
              <tr
                v-for="(row, rIndex) in currentSheet.cells"
                :key="rIndex"
                class="border-y border-gray-200"
                :style="{ height: rowHeights[rIndex] ? `${rowHeights[rIndex]}px` : undefined }"
              >
                <td
                  v-for="(cell, cIndex) in visibleCells(row)"
                  :key="cIndex"
                  :rowspan="cell.rs || undefined"
                  :colspan="cell.cs || undefined"
                  :style="cellStyle(cell, visibleCells(row), cIndex)"
                >{{ cell.v }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <table v-else-if="currentSheet && currentSheet.rows.length" :style="{ zoom: zoom / 100 }" class="w-max min-w-full border-collapse bg-white text-[11px] text-slate-700">
          <tbody>
            <tr
              v-for="(row, rIndex) in currentSheet.rows"
              :key="rIndex"
              :class="rIndex === 0 ? 'bg-emerald-50/70 font-semibold text-emerald-950' : 'hover:bg-emerald-50/30'"
            >
              <td class="w-9 border border-slate-200 bg-slate-50 px-1.5 py-1 text-center text-[10px] tabular-nums text-slate-400">{{ rIndex + 1 }}</td>
              <td
                v-for="cIndex in columnCount"
                :key="cIndex"
                class="max-w-[260px] border border-slate-200 px-2 py-1 align-top tabular-nums"
              >
                {{ row[cIndex - 1] ?? '' }}
              </td>
            </tr>
          </tbody>
        </table>
        <p v-else-if="!statusMessage && !downloadReceipt" class="py-8 text-center text-[12px] text-slate-400">当前表格没有可预览的内容。</p>
      </div>
    </section>
  </div>
    </FocusScope>
  </Teleport>
</template>
