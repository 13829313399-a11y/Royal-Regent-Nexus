<script setup lang="ts">
import { computed } from 'vue'
import { FileSpreadsheet } from '@lucide/vue'
import { format } from './model'
import type { SheetBatch } from './shiftSheet'
const p = defineProps<{ sheet: SheetBatch; busy: boolean; stale: boolean }>()
defineEmits<{ replace: []; retry: [] }>()
const changes = computed(() => p.sheet.entries.filter((e) => e.before !== null))
const qty = computed(() => p.sheet.batch.reduce((n, e) => n + e.qty, 0))
</script>
<template>
  <section class="ic-return">
    <div class="ic-return-title">
      <FileSpreadsheet />
      <strong>{{ sheet.day }} · {{ sheet.crew }}</strong>
      <button class="ic-btn" :disabled="busy" @click="$emit('replace')">换一张表</button>
    </div>
    <div v-if="stale" class="ic-alert warn" role="alert">
      排期或班产已变更，原表仍保留。
      <button class="ic-btn" :disabled="busy" @click="$emit('retry')">用原表重新核对</button>
    </div>
    <div v-else class="ic-return-decision" role="status">
      <strong>{{
        sheet.batch.length ? '待确认 ' + sheet.batch.length + ' 笔' : '没有需要登记的产量'
      }}</strong>
      <span v-if="sheet.batch.length">净变动 {{ qty > 0 ? '+' : '' }}{{ format(qty) }} 啤</span>
    </div>
    <div class="ic-return-totals">
      <span v-if="sheet.batch.length - changes.length"
        >新填 {{ sheet.batch.length - changes.length }}</span
      >
      <b v-if="changes.length">更正 {{ changes.length }}</b>
      <span v-if="sheet.same">相同跳过 {{ sheet.same }}</span>
      <span v-if="sheet.empty">空白跳过 {{ sheet.empty }}</span>
    </div>
    <details v-if="sheet.issues.length" open class="ic-return-issues">
      <summary>未纳入 {{ sheet.issues.length }} 格 · 修改后可再回导</summary>
      <div v-for="issue of sheet.issues" :key="issue.cell">
        <b>{{ issue.cell }}</b>
        <span
          >{{ issue.machine }} · {{ issue.mold }} · {{ issue.shift
          }}<small>{{ issue.reason }}</small></span
        >
      </div>
    </details>
  </section>
</template>
<style scoped>
.ic-return-title,
.ic-return-totals,
.ic-return-decision,
.ic-return-issues div {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.ic-return-title {
  font-weight: 650;
  font-size: 15px;
}
.ic-return-title svg {
  color: #147265;
}
.ic-return-title button {
  margin-left: auto;
}
.ic-return-decision {
  margin: 14px 0 5px;
  gap: 14px;
  font-size: 14px;
}
.ic-return-decision strong {
  color: #1558bb;
  font-size: 17px;
}
.ic-return-totals {
  color: #526780;
  font-size: 13px;
  gap: 14px;
}
.ic-return-totals b {
  color: #99520d;
}
.ic-return {
  border-bottom: 1px solid var(--line);
  padding-bottom: 14px;
  margin-bottom: 8px;
}
.ic-return-issues {
  background: #fff7eb;
  color: #854213;
  padding: 9px 12px;
  margin-top: 12px;
  border-radius: 6px;
}
.ic-return-issues summary {
  cursor: pointer;
  font-weight: 600;
}
.ic-return-issues div {
  border-top: 1px solid #eddcca;
  padding-top: 6px;
  margin-top: 7px;
  align-items: baseline;
}
.ic-return-issues b {
  min-width: 45px;
}
.ic-return-issues span {
  flex: 1;
  overflow-wrap: anywhere;
}
.ic-return-issues small {
  display: block;
  color: #844f1e;
}
</style>
