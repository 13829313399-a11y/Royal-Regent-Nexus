<script setup lang="ts">
import { computed } from 'vue'
import { CheckCircle2, Eye, FileText, RefreshCw, Trash2, XCircle } from '@lucide/vue'
import type { CartonMarkAutoCheckResponse, CartonMarkTemplateDocumentKind } from '@/api/cartonMark'
import type { CartonMarkPhotoRecord, CartonMarkTemplateRecord } from './cartonMarkRecords'
import { getAutoCheckStatusClass, getComparisonStatusLabel, getComparisonStatusClass, getComparisonScopeLabel, buildLeftLabelFeedback, getLeftLabelFeedbackText, getLeftLabelFeedbackBadge, getLeftLabelFeedbackClass, getLeftLabelFeedbackBadgeClass, formatConfidence, formatDate } from './cartonMarkPresentation'

const props = defineProps<{
  comparisonRecord: CartonMarkPhotoRecord
  comparisonTemplate: CartonMarkTemplateRecord | null | undefined
  comparisonPdfPreviewUrl: string
  comparisonPdfMissingMessage: string
  comparisonReviewSources: { id: string; file_name: string }[]
  imageReview: boolean
  autoCheckResult: CartonMarkAutoCheckResponse | null
  autoCheckErrorMessage: string
  viewedAutoTime: string
  viewedAutoRevision: number | null
  autoCheckMatchedPage: number | null | undefined
  canReviewPhoto: boolean
  downloadingDocumentKey: string
  recheckingPhotoId: string
}>()
const reviewNote = defineModel<string>('note', { required: true })
const emit = defineEmits<{
  open: [record: CartonMarkTemplateRecord, kind: CartonMarkTemplateDocumentKind, page?: number | null]
  openOriginal: [record: CartonMarkPhotoRecord, assetId: string]
  recheck: [record: CartonMarkPhotoRecord]
  archive: [record: CartonMarkPhotoRecord]
  review: [record: CartonMarkPhotoRecord, status: '核对通过' | '发现异常']
}>()
const frontAutoCheckComparisons = computed(() => {
  return (props.autoCheckResult?.comparisons ?? []).filter((item) => item.side === 'front')
})
const sideAutoCheckComparisons = computed(() => {
  return (props.autoCheckResult?.comparisons ?? []).filter((item) => item.side === 'side')
})
const frontLeftLabelFeedback = computed(() => buildLeftLabelFeedback(frontAutoCheckComparisons.value))
const sideLeftLabelFeedback = computed(() => buildLeftLabelFeedback(sideAutoCheckComparisons.value))
const autoCheckExtractionMessages = computed(() => {
  return (props.autoCheckResult?.extraction ?? []).filter((status) => status.message || !status.ok)
})
const autoCheckExtractionWarningMessages = computed(() => {
  return autoCheckExtractionMessages.value.filter((status) => (
    !status.ok || status.requires_review || /需复核|无法|失败|未识别/.test(status.message)
  ))
})
const autoCheckExtractionInfoMessages = computed(() => {
  return autoCheckExtractionMessages.value.filter((status) => (
    status.ok && !status.requires_review && !/需复核|无法|失败|未识别/.test(status.message)
  ))
})
</script>

<template>
<section
  class="mt-6 border-t border-slate-200 pt-6"
>
  <div class="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
    <div>
      <p class="text-xs font-semibold uppercase tracking-[0.18em] text-blue-700">AUTO CHECK</p>
      <h3 class="mt-2 text-lg font-semibold tracking-tight text-slate-950">{{ imageReview ? '图片资料人工核验' : '自动核对结果' }}</h3>
      <p class="mt-1 text-xs text-slate-600">
        {{ comparisonRecord.customerName }} · 合同：{{ comparisonRecord.contractNumber || '未填写' }} · ITEM：{{ comparisonRecord.item }}
        <span v-if="comparisonRecord.server"> · 留档资料 V{{ comparisonRecord.server.template_version }} · {{ comparisonRecord.status }}</span>
      </p>
      <p v-if="viewedAutoTime" class="mt-1 text-xs text-slate-500">
        {{ viewedAutoRevision ? `正在查看第 ${viewedAutoRevision} 次自动核对` : '自动核对' }}：{{ formatDate(viewedAutoTime) }}
      </p>
    </div>
    <div class="flex flex-wrap items-center gap-2">
      <span
        v-if="autoCheckResult"
        class="inline-flex h-9 items-center rounded-lg border px-3 text-xs font-semibold"
        :class="getAutoCheckStatusClass(autoCheckResult.summary.overall_status)"
      >
        {{ autoCheckResult.summary.overall_status }}
      </span>
      <button
        v-if="comparisonTemplate"
        type="button"
        :disabled="downloadingDocumentKey === `${comparisonTemplate.id}:print_pdf`"
        class="inline-flex h-9 w-fit items-center justify-center gap-1.5 rounded-lg border border-blue-200 bg-white px-3 text-xs font-semibold text-blue-700 transition hover:bg-blue-50"
        @click="emit('open', comparisonTemplate, 'print_pdf', autoCheckMatchedPage)"
      >
        <FileText class="size-3.5" aria-hidden="true" />
        {{ downloadingDocumentKey === `${comparisonTemplate.id}:print_pdf` ? '读取中' : (autoCheckMatchedPage ? `打开 PDF 第 ${autoCheckMatchedPage} 页` : '打开 PDF 模板') }}
      </button>
    </div>
  </div>

  <div v-if="comparisonRecord.server" class="mt-4 space-y-3 rounded-lg border border-slate-200 p-4">
    <h4 class="text-sm font-semibold text-slate-900">留档与复核历史</h4>
    <div v-if="comparisonRecord.server.template_snapshot.review_method === 'manual_sources'" class="rounded-lg bg-amber-50 p-3 text-sm text-amber-900">
      <p>本次资料已经内部审核通过。{{ imageReview ? '图片仅供人工对照。' : 'PDF 用于文字核对。' }}</p>
      <p class="mt-1">审核人：{{ comparisonRecord.server.template_snapshot.manual_released_by_name }} · {{ comparisonRecord.server.template_snapshot.manual_released_at }}</p>
      <div class="mt-2 flex flex-wrap gap-2"><button v-for="source in comparisonReviewSources" :key="source.id" type="button" class="rounded-lg border bg-white px-3 py-2 text-xs" @click="emit('openOriginal', comparisonRecord, source.id)">查看当时原稿：{{ source.file_name }}</button></div>
    </div>
    <div v-for="event in comparisonRecord.server.events" :key="event.revision" class="border-b border-slate-100 pb-2 text-xs text-slate-600">
      <p>第 {{ event.revision }} 次 · {{ imageReview && event.revision === 1 && event.kind === 'REVIEW' ? '照片留档' : event.kind === 'AUTO_CHECK' ? '自动核对' : event.kind === 'VOID' ? '作废' : '人工复核' }} · {{ event.status }} · {{ event.actor_name }} · {{ formatDate(event.created_at) }}</p>
      <p v-if="event.note" class="mt-1">{{ event.note }}</p>
      <p v-if="event.error" class="mt-1 text-amber-700">{{ event.error }}</p>
      <button v-if="event.result" type="button" class="mt-1 text-blue-700" @click="autoCheckResult = event.result; autoCheckErrorMessage = event.error; viewedAutoRevision = event.revision; viewedAutoTime = event.created_at">查看第 {{ event.revision }} 次自动核对结果</button>
    </div>
    <template v-if="canReviewPhoto && comparisonRecord.status !== '已作废'">
      <label for="qc-review-note" class="block text-sm font-semibold text-slate-700">复核说明（异常、作废至少 5 字）</label>
      <textarea id="qc-review-note" v-model="reviewNote" maxlength="1000" rows="2" class="w-full rounded-lg border border-slate-200 p-3 text-sm" />
      <div class="flex flex-wrap gap-2">
        <button type="button" :disabled="!!recheckingPhotoId" class="rounded-lg border border-green-200 px-3 py-2 text-sm text-green-700" @click="emit('review', comparisonRecord, '核对通过')">确认核对通过</button>
        <button type="button" :disabled="!!recheckingPhotoId" class="rounded-lg border border-red-200 px-3 py-2 text-sm text-red-700" @click="emit('review', comparisonRecord, '发现异常')">确认发现异常</button>
        <button type="button" :disabled="!!recheckingPhotoId" class="rounded-lg border border-slate-200 px-3 py-2 text-sm" @click="emit('archive', comparisonRecord)">确认作废留档</button>
      </div>
    </template>
  </div>

  <div
    v-if="autoCheckResult"
    class="mt-4 grid gap-3 sm:grid-cols-4"
  >
    <div class="rounded-lg border border-slate-200 bg-slate-50 p-3">
      <p class="text-xs font-semibold text-slate-500">通过</p>
      <p class="mt-1 text-xl font-semibold text-green-700">{{ autoCheckResult.summary.pass_count }}</p>
    </div>
    <div class="rounded-lg border border-slate-200 bg-slate-50 p-3">
      <p class="text-xs font-semibold text-slate-500">不一致</p>
      <p class="mt-1 text-xl font-semibold text-red-700">{{ autoCheckResult.summary.mismatch_count }}</p>
    </div>
    <div class="rounded-lg border border-slate-200 bg-slate-50 p-3">
      <p class="text-xs font-semibold text-slate-500">缺失识别</p>
      <p class="mt-1 text-xl font-semibold text-orange-700">{{ autoCheckResult.summary.missing_count }}</p>
    </div>
    <div class="rounded-lg border border-slate-200 bg-slate-50 p-3">
      <p class="text-xs font-semibold text-slate-500">需复核</p>
      <p class="mt-1 text-xl font-semibold text-amber-700">{{ autoCheckResult.summary.review_count }}</p>
    </div>
  </div>

  <div
    v-if="autoCheckErrorMessage && !autoCheckResult"
    class="mt-4 rounded-lg border border-amber-100 bg-amber-50 px-4 py-3 text-sm text-amber-700"
  >
    {{ autoCheckErrorMessage }}
  </div>
  <div
    v-else-if="!autoCheckResult"
    class="mt-4 rounded-lg border border-dashed border-slate-200 bg-slate-50 px-4 py-4 text-sm text-slate-500"
  >
    {{ imageReview ? '照片已留档。请打开当时原图，与现场照片人工对照后确认核对通过或标记异常。' : '自动核对结果尚未生成，请选择 PDF 模板并上传现场照片后开始自动核对。' }}
  </div>

  <div
    v-if="autoCheckResult"
    class="mt-5 space-y-5"
  >
    <div
      v-if="autoCheckExtractionInfoMessages.length"
      class="rounded-lg border border-blue-100 bg-blue-50 px-4 py-3 text-sm text-blue-800"
    >
      <p class="font-semibold">页面匹配信息</p>
      <ul class="mt-2 space-y-1">
        <li
          v-for="(status, index) in autoCheckExtractionInfoMessages"
          :key="`photo-info-${status.source}-${status.engine}-${index}`"
        >
          {{ status.source }} · {{ status.engine }}：{{ status.message }}
        </li>
      </ul>
    </div>

    <div
      v-if="autoCheckExtractionWarningMessages.length"
      class="rounded-lg border border-amber-100 bg-amber-50 px-4 py-3 text-sm text-amber-800"
    >
      <p class="font-semibold">识别警告</p>
      <ul class="mt-2 space-y-1">
        <li
          v-for="(status, index) in autoCheckExtractionWarningMessages"
          :key="`photo-warning-${status.source}-${status.engine}-${index}`"
        >
          {{ status.source }} · {{ status.engine }}：{{ status.message || '识别结果需要复核' }}
        </li>
      </ul>
    </div>

    <section class="rounded-lg border border-slate-200">
      <div class="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 px-4 py-3">
        <h4 class="text-sm font-semibold text-slate-950">正唛字段核对</h4>
        <span class="rounded-full bg-blue-50 px-2.5 py-1 text-xs font-semibold text-blue-700">打印 PDF 长框 vs QC 现场正唛</span>
      </div>
      <div class="border-b px-4 py-3" :class="getLeftLabelFeedbackClass(frontLeftLabelFeedback)">
        <div class="flex flex-wrap items-start justify-between gap-2">
          <div>
            <p class="text-xs font-semibold">左侧字段名反馈</p>
            <p class="mt-1 text-xs">{{ getLeftLabelFeedbackText(frontLeftLabelFeedback) }}</p>
          </div>
          <div class="flex items-center gap-2">
            <span class="rounded-full px-2.5 py-1 text-xs font-semibold" :class="getLeftLabelFeedbackBadgeClass(frontLeftLabelFeedback)">
              {{ getLeftLabelFeedbackBadge(frontLeftLabelFeedback) }}
            </span>
            <button
              v-if="frontLeftLabelFeedback.total === 0 && comparisonRecord.server && canReviewPhoto && comparisonRecord.status !== '已作废'"
              type="button"
              :disabled="recheckingPhotoId === comparisonRecord.id"
              class="rounded-lg border border-amber-300 bg-white px-2.5 py-1 text-xs font-semibold text-amber-800 transition hover:bg-amber-100 disabled:cursor-not-allowed disabled:opacity-60"
              @click="emit('recheck', comparisonRecord)"
            >
              {{ recheckingPhotoId === comparisonRecord.id ? '核对中' : '重新自动核对' }}
            </button>
          </div>
        </div>
        <ul v-if="frontLeftLabelFeedback.issues.length" class="mt-2 space-y-1 text-xs">
          <li v-for="item in frontLeftLabelFeedback.issues" :key="`front-left-feedback-${item.field_key}`">
            {{ item.label }}：PDF「{{ item.expected || '未识别' }}」；照片「{{ item.actual || '未识别' }}」；{{ getComparisonStatusLabel(item.status) }}。
          </li>
        </ul>
      </div>
      <div
        v-if="frontAutoCheckComparisons.length"
        class="overflow-x-auto"
      >
        <table class="min-w-full divide-y divide-slate-200 text-sm">
          <thead class="bg-slate-50 text-left text-xs font-semibold text-slate-500">
            <tr>
              <th class="px-4 py-3">字段</th>
              <th class="px-4 py-3">内容</th>
              <th class="px-4 py-3">PDF 模板</th>
              <th class="px-4 py-3">照片识别</th>
              <th class="px-4 py-3">结果</th>
              <th class="px-4 py-3">置信度</th>
              <th class="px-4 py-3">说明</th>
            </tr>
          </thead>
          <tbody class="divide-y divide-slate-100 bg-white">
            <tr
              v-for="item in frontAutoCheckComparisons"
              :key="`front-check-${item.field_key}`"
            >
              <td class="whitespace-nowrap px-4 py-3 font-semibold text-slate-900">{{ item.label }}</td>
              <td class="whitespace-nowrap px-4 py-3 text-xs font-medium text-slate-600">{{ getComparisonScopeLabel(item.comparison_scope) }}</td>
              <td class="min-w-40 px-4 py-3 text-slate-700">{{ item.expected || '-' }}</td>
              <td class="min-w-40 px-4 py-3 text-slate-700">{{ item.actual || '-' }}</td>
              <td class="whitespace-nowrap px-4 py-3">
                <span
                  class="rounded-full px-2.5 py-1 text-xs font-semibold"
                  :class="getComparisonStatusClass(item.status)"
                >
                  {{ getComparisonStatusLabel(item.status) }}
                </span>
              </td>
              <td class="whitespace-nowrap px-4 py-3 text-xs text-slate-500">{{ formatConfidence(item.confidence) }}</td>
              <td class="min-w-48 px-4 py-3 text-xs text-slate-500">{{ item.note || '-' }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <p
        v-else
        class="px-4 py-4 text-sm text-slate-500"
      >
        正唛暂未识别到可核对字段。
      </p>
    </section>

    <section class="rounded-lg border border-slate-200">
      <div class="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 px-4 py-3">
        <h4 class="text-sm font-semibold text-slate-950">侧唛字段核对</h4>
        <span class="rounded-full bg-indigo-50 px-2.5 py-1 text-xs font-semibold text-indigo-700">打印 PDF 短框 vs QC 现场侧唛</span>
      </div>
      <div class="border-b px-4 py-3" :class="getLeftLabelFeedbackClass(sideLeftLabelFeedback)">
        <div class="flex flex-wrap items-start justify-between gap-2">
          <div>
            <p class="text-xs font-semibold">左侧字段名反馈</p>
            <p class="mt-1 text-xs">{{ getLeftLabelFeedbackText(sideLeftLabelFeedback) }}</p>
          </div>
          <div class="flex items-center gap-2">
            <span class="rounded-full px-2.5 py-1 text-xs font-semibold" :class="getLeftLabelFeedbackBadgeClass(sideLeftLabelFeedback)">
              {{ getLeftLabelFeedbackBadge(sideLeftLabelFeedback) }}
            </span>
            <button
              v-if="sideLeftLabelFeedback.total === 0 && comparisonRecord.server && canReviewPhoto && comparisonRecord.status !== '已作废'"
              type="button"
              :disabled="recheckingPhotoId === comparisonRecord.id"
              class="rounded-lg border border-amber-300 bg-white px-2.5 py-1 text-xs font-semibold text-amber-800 transition hover:bg-amber-100 disabled:cursor-not-allowed disabled:opacity-60"
              @click="emit('recheck', comparisonRecord)"
            >
              {{ recheckingPhotoId === comparisonRecord.id ? '核对中' : '重新自动核对' }}
            </button>
          </div>
        </div>
        <ul v-if="sideLeftLabelFeedback.issues.length" class="mt-2 space-y-1 text-xs">
          <li v-for="item in sideLeftLabelFeedback.issues" :key="`side-left-feedback-${item.field_key}`">
            {{ item.label }}：PDF「{{ item.expected || '未识别' }}」；照片「{{ item.actual || '未识别' }}」；{{ getComparisonStatusLabel(item.status) }}。
          </li>
        </ul>
      </div>
      <div
        v-if="sideAutoCheckComparisons.length"
        class="overflow-x-auto"
      >
        <table class="min-w-full divide-y divide-slate-200 text-sm">
          <thead class="bg-slate-50 text-left text-xs font-semibold text-slate-500">
            <tr>
              <th class="px-4 py-3">字段</th>
              <th class="px-4 py-3">内容</th>
              <th class="px-4 py-3">PDF 模板</th>
              <th class="px-4 py-3">照片识别</th>
              <th class="px-4 py-3">结果</th>
              <th class="px-4 py-3">置信度</th>
              <th class="px-4 py-3">说明</th>
            </tr>
          </thead>
          <tbody class="divide-y divide-slate-100 bg-white">
            <tr
              v-for="item in sideAutoCheckComparisons"
              :key="`side-check-${item.field_key}`"
            >
              <td class="whitespace-nowrap px-4 py-3 font-semibold text-slate-900">{{ item.label }}</td>
              <td class="whitespace-nowrap px-4 py-3 text-xs font-medium text-slate-600">{{ getComparisonScopeLabel(item.comparison_scope) }}</td>
              <td class="min-w-40 px-4 py-3 text-slate-700">{{ item.expected || '-' }}</td>
              <td class="min-w-40 px-4 py-3 text-slate-700">{{ item.actual || '-' }}</td>
              <td class="whitespace-nowrap px-4 py-3">
                <span
                  class="rounded-full px-2.5 py-1 text-xs font-semibold"
                  :class="getComparisonStatusClass(item.status)"
                >
                  {{ getComparisonStatusLabel(item.status) }}
                </span>
              </td>
              <td class="whitespace-nowrap px-4 py-3 text-xs text-slate-500">{{ formatConfidence(item.confidence) }}</td>
              <td class="min-w-48 px-4 py-3 text-xs text-slate-500">{{ item.note || '-' }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <p
        v-else
        class="px-4 py-4 text-sm text-slate-500"
      >
        侧唛暂未识别到可核对字段。
      </p>
    </section>
  </div>

  <details class="mt-5 rounded-lg border border-slate-200 bg-white">
    <summary class="cursor-pointer px-4 py-3 text-sm font-semibold text-slate-700">查看 PDF 与实拍图片证据</summary>
    <div class="space-y-5 border-t border-slate-200 px-4 py-4">
      <section>
        <div class="flex flex-wrap items-center justify-between gap-2">
          <h4 class="text-sm font-semibold text-slate-950">正唛对照</h4>
          <span class="rounded-full bg-blue-50 px-2.5 py-1 text-xs font-semibold text-blue-700">PDF 中较长的大框</span>
        </div>

        <div class="mt-3 grid gap-4 xl:grid-cols-2">
          <figure class="min-w-0">
            <figcaption class="mb-2 text-xs font-semibold text-slate-700">PDF 模板</figcaption>
            <div class="overflow-hidden rounded-lg border border-slate-200 bg-slate-50">
              <object
                v-if="comparisonPdfPreviewUrl"
                :data="comparisonPdfPreviewUrl"
                type="application/pdf"
                class="h-72 w-full"
              >
                <div class="flex h-72 items-center justify-center px-4 text-center text-sm text-slate-500">
                  当前浏览器无法预览 PDF
                </div>
              </object>
              <div
                v-else
                class="flex h-72 items-center justify-center px-4 text-center text-sm text-slate-500"
              >
                {{ comparisonPdfMissingMessage }}
              </div>
            </div>
          </figure>

          <figure class="min-w-0">
            <figcaption class="mb-2 text-xs font-semibold text-slate-700">QC 现场实拍正唛</figcaption>
            <div class="flex min-h-72 items-center justify-center overflow-hidden rounded-lg border border-slate-200 bg-slate-50">
              <img
                v-if="comparisonRecord.frontImageUrl || comparisonRecord.imageUrl"
                :src="comparisonRecord.frontImageUrl || comparisonRecord.imageUrl"
                :alt="`${comparisonRecord.customerName} 正唛实拍对照`"
                class="max-h-[520px] w-full object-contain"
              >
            </div>
          </figure>
        </div>
      </section>

      <section class="border-t border-slate-200 pt-5">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <h4 class="text-sm font-semibold text-slate-950">侧唛对照</h4>
          <span class="rounded-full bg-indigo-50 px-2.5 py-1 text-xs font-semibold text-indigo-700">PDF 中较短的小框</span>
        </div>

        <div class="mt-3 grid gap-4 xl:grid-cols-2">
          <figure class="min-w-0">
            <figcaption class="mb-2 text-xs font-semibold text-slate-700">PDF 模板</figcaption>
            <div class="overflow-hidden rounded-lg border border-slate-200 bg-slate-50">
              <object
                v-if="comparisonPdfPreviewUrl"
                :data="comparisonPdfPreviewUrl"
                type="application/pdf"
                class="h-72 w-full"
              >
                <div class="flex h-72 items-center justify-center px-4 text-center text-sm text-slate-500">
                  当前浏览器无法预览 PDF
                </div>
              </object>
              <div
                v-else
                class="flex h-72 items-center justify-center px-4 text-center text-sm text-slate-500"
              >
                {{ comparisonPdfMissingMessage }}
              </div>
            </div>
          </figure>

          <figure class="min-w-0">
            <figcaption class="mb-2 text-xs font-semibold text-slate-700">QC 现场实拍侧唛</figcaption>
            <div class="flex min-h-72 items-center justify-center overflow-hidden rounded-lg border border-slate-200 bg-slate-50">
              <img
                v-if="comparisonRecord.sideImageUrl"
                :src="comparisonRecord.sideImageUrl"
                :alt="`${comparisonRecord.customerName} 侧唛实拍对照`"
                class="max-h-[520px] w-full object-contain"
              >
            </div>
          </figure>
        </div>
      </section>
    </div>
  </details>
</section>
</template>
