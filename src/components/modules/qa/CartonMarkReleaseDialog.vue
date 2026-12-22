<script setup lang="ts">
import { CheckCircle2, XCircle } from '@lucide/vue'
import type { CartonMarkTemplateRecord } from './cartonMarkRecords'

defineProps<{
  manualReleaseRecord: CartonMarkTemplateRecord
  currentUserName: string
  isManualReleasing: boolean
  manualReleaseError: string
}>()
const manualReleaseReason = defineModel<string>('reason', { required: true })
const emit = defineEmits<{ close: []; confirm: [] }>()
</script>

<template>
<div
  class="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/45 p-4"
  role="presentation"
  @click.self="emit('close')"
>
  <section
    role="dialog"
    aria-modal="true"
    aria-labelledby="carton-mark-manual-release-title"
    class="w-full max-w-lg rounded-xl border border-slate-200 bg-white p-6 shadow-2xl"
  >
    <div class="flex items-start justify-between gap-4">
      <div>
        <p class="text-xs font-semibold uppercase tracking-[0.18em] text-amber-700">MANUAL RELEASE</p>
        <h2 id="carton-mark-manual-release-title" class="mt-2 text-xl font-semibold text-slate-950">人工审核放行箱唛模板</h2>
        <p class="mt-2 text-sm text-slate-600">
          {{ manualReleaseRecord.customerName }} · 合同：{{ manualReleaseRecord.contractNumber || '未填写' }} · ITEM：{{ manualReleaseRecord.item }}
        </p>
      </div>
      <button
        type="button"
        aria-label="关闭人工放行窗口"
        :disabled="isManualReleasing"
        class="rounded-lg border border-slate-200 p-2 text-slate-500 transition hover:bg-slate-50 disabled:opacity-50"
        @click="emit('close')"
      >
        <XCircle class="size-5" aria-hidden="true" />
      </button>
    </div>

    <div class="mt-5 rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm leading-6 text-amber-900">
      当前自动核对结果为“{{ manualReleaseRecord.checkStatus || '需复核' }}”。人工放行不会改写该结果，但会允许 QC 选用此模板；重新自动核对后，本次放行将自动撤销。
    </div>

    <label class="mt-5 block" for="carton-mark-manual-release-reason">
      <span class="text-sm font-semibold text-slate-800">放行理由 <span class="text-red-600">*</span></span>
      <textarea
        id="carton-mark-manual-release-reason"
        v-model="manualReleaseReason"
        rows="4"
        maxlength="500"
        :disabled="isManualReleasing"
        class="mt-2 w-full resize-y rounded-lg border border-slate-200 px-3 py-2 text-sm text-slate-900 outline-none transition focus:border-amber-500 focus:ring-4 focus:ring-amber-50 disabled:bg-slate-100"
        placeholder="请说明已人工核对的内容、差异可接受原因或现场处置依据（至少 5 个字符）"
      />
    </label>
    <div class="mt-1 flex items-start justify-between gap-3 text-xs">
      <p class="text-slate-500">审核人：{{ currentUserName }}；系统记录理由和审核时间。</p>
      <span class="shrink-0 text-slate-400">{{ manualReleaseReason.length }}/500</span>
    </div>
    <p v-if="manualReleaseError" role="alert" class="mt-3 rounded-lg border border-red-100 bg-red-50 px-3 py-2 text-sm text-red-700">
      {{ manualReleaseError }}
    </p>

    <div class="mt-6 flex justify-end gap-3">
      <button
        type="button"
        :disabled="isManualReleasing"
        class="h-10 rounded-lg border border-slate-200 bg-white px-4 text-sm font-semibold text-slate-700 transition hover:bg-slate-50 disabled:opacity-50"
        @click="emit('close')"
      >
        取消
      </button>
      <button
        type="button"
        :disabled="isManualReleasing || manualReleaseReason.trim().length < 5"
        class="inline-flex h-10 items-center gap-2 rounded-lg bg-amber-600 px-4 text-sm font-semibold text-white transition hover:bg-amber-700 disabled:cursor-not-allowed disabled:bg-slate-300"
        @click="emit('confirm')"
      >
        <CheckCircle2 class="size-4" aria-hidden="true" />
        {{ isManualReleasing ? '正在放行' : '确认人工放行' }}
      </button>
    </div>
  </section>
</div>
</template>
