<script setup lang="ts">
import type { CartonImportBatchResponse } from '@/api/cartonProcurement'
defineProps<{ batch: CartonImportBatchResponse; busy: boolean }>()
defineEmits<{ preview: [batch: CartonImportBatchResponse] }>()
</script>

<template>
  <div v-if="batch.schedule_withdraw" class="contents">
    <span class="-order-1 basis-full text-xs text-slate-600 lg:col-start-1 lg:row-start-1 lg:order-none lg:basis-auto">
      {{ batch.schedule_withdraw.source_kind === 'UPLOADED' ? '历史上传' : batch.schedule_withdraw.source_kind === 'GENERATED' ? '正式定稿' : '周排期' }}
      · 原始 {{ batch.schedule_withdraw.row_count }} 行
      · 当前代表 {{ batch.schedule_withdraw.effective_rows }} 行
      <span v-if="batch.schedule_withdraw.represented_sources > batch.schedule_withdraw.effective_rows">
        · 参与折叠 {{ batch.schedule_withdraw.represented_sources - batch.schedule_withdraw.effective_rows }} 行
      </span>
      · {{ batch.schedule_withdraw.later_generated ? '有后续定稿' : '无后续定稿' }}
    </span>
    <details v-if="batch.schedule_withdraw.blockers.length" class="min-w-0 max-w-sm text-xs text-amber-900 lg:col-start-3 lg:row-start-1 lg:justify-self-end">
      <summary class="cursor-pointer font-semibold">禁止退回 · 查看原因</summary>
      <ul class="mt-1 space-y-0.5">
        <li v-for="blocker in batch.schedule_withdraw.blockers" :key="blocker">{{ blocker }}</li>
      </ul>
    </details>
    <button v-else type="button" class="carton-workspace-button shrink-0 whitespace-nowrap border-rose-200 text-rose-800 lg:col-start-3 lg:row-start-1 lg:justify-self-end" :disabled="busy" @click="$emit('preview', batch)">预演退回</button>
  </div>
</template>
