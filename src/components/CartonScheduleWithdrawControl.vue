<script setup lang="ts">
import { isCartonSite } from '@/features/carton-procurement/cartonSites'
import type { CartonImportBatchResponse } from '@/api/cartonProcurement'
defineProps<{ batch: CartonImportBatchResponse; busy: boolean }>()
defineEmits<{ preview: [batch: CartonImportBatchResponse] }>()
</script>

<template>
  <template v-if="batch.schedule_withdraw">
    <div class="min-w-0 basis-full text-[11px] text-slate-600 lg:col-start-1 lg:row-start-2 lg:mt-1">
      {{ batch.schedule_withdraw.source_kind === 'UPLOADED' ? '历史上传' : batch.schedule_withdraw.source_kind === 'GENERATED' ? '正式定稿' : '周排期' }}
      · 原始 {{ batch.schedule_withdraw.row_count }} 行
      · 当前代表 {{ batch.schedule_withdraw.effective_rows }} 行
      <span v-if="batch.schedule_withdraw.represented_sources > batch.schedule_withdraw.effective_rows">
        · 参与折叠 {{ batch.schedule_withdraw.represented_sources - batch.schedule_withdraw.effective_rows }} 行
      </span>
      · {{ batch.schedule_withdraw.later_generated ? '有后续定稿' : '无后续定稿' }}
      <details v-if="batch.schedule_withdraw.blockers.length" class="mt-1 text-xs text-amber-900">
        <summary class="cursor-pointer font-semibold">禁止退回 · 查看原因</summary>
        <ul class="mt-1 space-y-0.5">
          <li v-for="blocker in batch.schedule_withdraw.blockers" :key="blocker">{{ blocker }}</li>
        </ul>
      </details>
    </div>
    <button v-if="!batch.schedule_withdraw.blockers.length" type="button"
      class="carton-workspace-button carton-history-action !border-rose-200 !text-rose-800 hover:!bg-rose-50 lg:col-start-2"
      :disabled="busy" @click="$emit('preview', batch)">
      {{ isCartonSite(batch.factory_id) ? '预览撤销' : '预演退回' }}
    </button>
  </template>
</template>
