<script setup lang="ts">
import { computed } from 'vue'
import { FileSpreadsheet, FileText, RefreshCw } from '@lucide/vue'
import type { CartonMarkTemplateDocumentKind } from '@/api/cartonMark'
import type { CartonMarkTemplateRecord } from './cartonMarkRecords'
import { formatDate, getDocumentCheckStatusClass, getDocumentComparisonStatusClass, getDocumentComparisonStatusLabel } from './cartonMarkPresentation'

const props = defineProps<{
  documentComparisonRecord: CartonMarkTemplateRecord
  canUploadTemplate: boolean
  recheckingDocumentId: string
  downloadingDocumentKey: string
}>()
const emit = defineEmits<{
  recheck: [record: CartonMarkTemplateRecord]
  open: [record: CartonMarkTemplateRecord, kind: CartonMarkTemplateDocumentKind]
}>()
const documentCheckResult = computed(() => props.documentComparisonRecord.documentCheckResult ?? null)
const documentCheckExtractionMessages = computed(() => {
  return (documentCheckResult.value?.extraction ?? []).filter((status) => status.message || !status.ok)
})
const documentCheckExtractionWarningMessages = computed(() => {
  return documentCheckExtractionMessages.value.filter((status) => (
    !status.ok || /需复核|无法|失败|未识别/.test(status.message)
  ))
})
const documentCheckExtractionInfoMessages = computed(() => {
  return documentCheckExtractionMessages.value.filter((status) => (
    status.ok && !/需复核|无法|失败|未识别/.test(status.message)
  ))
})
</script>

<template>
<section
  class="order-3 rounded-lg border border-slate-200 bg-white p-6 xl:col-span-2"
>
  <div class="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
    <div>
      <p class="text-xs font-semibold uppercase tracking-[0.18em] text-teal-700">Excel–PDF Check</p>
      <h2 class="mt-2 text-xl font-semibold tracking-tight text-slate-950">纸箱部文字内容核对结果</h2>
      <p class="mt-1 text-sm text-slate-600">
        {{ documentComparisonRecord.customerName }} · 合同：{{ documentComparisonRecord.contractNumber || '未填写' }} · ITEM：{{ documentComparisonRecord.item }}
      </p>
      <p v-if="documentComparisonRecord.documentCheckedAt" class="mt-1 text-xs text-slate-500">
        核对时间：{{ formatDate(documentComparisonRecord.documentCheckedAt) }} · 忽略空间排版及图形内文字，只比较普通业务文字
      </p>
    </div>
    <div class="flex flex-wrap items-center gap-2">
      <span
        v-if="documentCheckResult"
        class="inline-flex h-9 items-center rounded-lg border px-3 text-xs font-semibold"
        :class="getDocumentCheckStatusClass(documentCheckResult.summary.overall_status)"
      >
        {{ documentCheckResult.summary.overall_status }}
      </span>
      <button
        v-if="canUploadTemplate"
        type="button"
        :disabled="recheckingDocumentId === documentComparisonRecord.id"
        class="inline-flex h-9 items-center gap-1.5 rounded-lg border border-amber-200 bg-white px-3 text-xs font-semibold text-amber-700 transition hover:bg-amber-50 disabled:cursor-wait disabled:opacity-60"
        @click="emit('recheck', documentComparisonRecord)"
      >
        <RefreshCw
          class="size-3.5"
          :class="recheckingDocumentId === documentComparisonRecord.id ? 'animate-spin' : ''"
          aria-hidden="true"
        />
        {{ recheckingDocumentId === documentComparisonRecord.id ? '核对中' : '重新核对' }}
      </button>
      <button
        type="button"
        :disabled="downloadingDocumentKey === `${documentComparisonRecord.id}:source_excel`"
        class="inline-flex h-9 items-center gap-1.5 rounded-lg border border-teal-200 bg-white px-3 text-xs font-semibold text-teal-700 transition hover:bg-teal-50"
        @click="emit('open', documentComparisonRecord, 'source_excel')"
      >
        <FileSpreadsheet class="size-3.5" aria-hidden="true" />
        {{ downloadingDocumentKey === `${documentComparisonRecord.id}:source_excel` ? '读取中' : '下载客人 Excel' }}
      </button>
      <button
        type="button"
        :disabled="downloadingDocumentKey === `${documentComparisonRecord.id}:print_pdf`"
        class="inline-flex h-9 items-center gap-1.5 rounded-lg border border-blue-200 bg-white px-3 text-xs font-semibold text-blue-700 transition hover:bg-blue-50"
        @click="emit('open', documentComparisonRecord, 'print_pdf')"
      >
        <FileText class="size-3.5" aria-hidden="true" />
        {{ downloadingDocumentKey === `${documentComparisonRecord.id}:print_pdf` ? '读取中' : '查看打印 PDF' }}
      </button>
    </div>
  </div>

  <div v-if="documentCheckResult" class="mt-5 grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
    <div class="rounded-lg border border-slate-200 bg-slate-50 p-3">
      <p class="text-xs font-semibold text-slate-500">文字一致</p>
      <p class="mt-1 text-xl font-semibold text-green-700">{{ documentCheckResult.summary.pass_count }}</p>
    </div>
    <div class="rounded-lg border border-slate-200 bg-slate-50 p-3">
      <p class="text-xs font-semibold text-slate-500">文字改变</p>
      <p class="mt-1 text-xl font-semibold text-red-700">{{ documentCheckResult.summary.changed_count }}</p>
    </div>
    <div class="rounded-lg border border-slate-200 bg-slate-50 p-3">
      <p class="text-xs font-semibold text-slate-500">PDF 缺失</p>
      <p class="mt-1 text-xl font-semibold text-orange-700">{{ documentCheckResult.summary.missing_count }}</p>
    </div>
    <div class="rounded-lg border border-slate-200 bg-slate-50 p-3">
      <p class="text-xs font-semibold text-slate-500">PDF 多出</p>
      <p class="mt-1 text-xl font-semibold text-orange-700">{{ documentCheckResult.summary.unexpected_count }}</p>
    </div>
    <div class="rounded-lg border border-slate-200 bg-slate-50 p-3">
      <p class="text-xs font-semibold text-slate-500">需人工复核</p>
      <p class="mt-1 text-xl font-semibold text-amber-700">{{ documentCheckResult.summary.review_count }}</p>
    </div>
  </div>

  <div
    v-if="documentCheckExtractionInfoMessages.length"
    class="mt-4 rounded-lg border border-blue-100 bg-blue-50 px-4 py-3 text-sm text-blue-800"
  >
    <p class="font-semibold">文件识别信息</p>
    <ul class="mt-2 space-y-1">
      <li
        v-for="(status, index) in documentCheckExtractionInfoMessages"
        :key="`document-info-${status.source}-${status.engine}-${index}`"
      >
        {{ status.source }} · {{ status.engine }}：{{ status.message }}
      </li>
    </ul>
  </div>

  <div
    v-if="documentCheckExtractionWarningMessages.length"
    class="mt-4 rounded-lg border border-amber-100 bg-amber-50 px-4 py-3 text-sm text-amber-800"
  >
    <p class="font-semibold">文件识别警告</p>
    <ul class="mt-2 space-y-1">
      <li
        v-for="(status, index) in documentCheckExtractionWarningMessages"
        :key="`document-warning-${status.source}-${status.engine}-${index}`"
      >
        {{ status.source }} · {{ status.engine }}：{{ status.message || '识别结果需要复核' }}
      </li>
    </ul>
  </div>

  <div v-if="documentCheckResult" class="mt-5 overflow-hidden rounded-lg border border-slate-200">
    <div class="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-slate-50 px-4 py-3">
      <h3 class="text-sm font-semibold text-slate-950">逐项文字清单</h3>
      <span class="text-xs text-slate-500">客人 Excel 为原文 · 打印 PDF 为核对稿</span>
    </div>
    <div class="max-h-[520px] overflow-auto">
      <table class="min-w-full divide-y divide-slate-200 text-sm">
        <thead class="sticky top-0 bg-slate-50 text-left text-xs font-semibold text-slate-500">
          <tr>
            <th class="px-4 py-3">客人 Excel</th>
            <th class="px-4 py-3">Excel 位置</th>
            <th class="px-4 py-3">打印 PDF</th>
            <th class="px-4 py-3">PDF 位置</th>
            <th class="px-4 py-3">结果</th>
            <th class="px-4 py-3">说明</th>
          </tr>
        </thead>
        <tbody class="divide-y divide-slate-100 bg-white">
          <tr
            v-for="(item, index) in documentCheckResult.comparisons"
            :key="`document-check-${index}-${item.expected_location}-${item.actual_location}`"
          >
            <td class="min-w-48 px-4 py-3 text-slate-800">{{ item.expected || '-' }}</td>
            <td class="whitespace-nowrap px-4 py-3 text-xs text-slate-500">{{ item.expected_location || '-' }}</td>
            <td class="min-w-48 px-4 py-3 text-slate-800">{{ item.actual || '-' }}</td>
            <td class="whitespace-nowrap px-4 py-3 text-xs text-slate-500">{{ item.actual_location || '-' }}</td>
            <td class="whitespace-nowrap px-4 py-3">
              <span class="rounded-full px-2.5 py-1 text-xs font-semibold" :class="getDocumentComparisonStatusClass(item.status)">
                {{ getDocumentComparisonStatusLabel(item.status) }}
              </span>
            </td>
            <td class="min-w-48 px-4 py-3 text-xs text-slate-500">{{ item.note || '-' }}</td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>

  <p
    v-else
    class="mt-5 rounded-lg border border-dashed border-slate-200 bg-slate-50 px-4 py-4 text-sm text-slate-500"
  >
    {{ documentComparisonRecord.documentCheckErrorMessage || '这是一份旧版 PDF 资料，尚未补充客人 Excel，也没有纸箱部内容核对结果。' }}
  </p>
</section>
</template>
