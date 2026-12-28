<script setup lang="ts">
import { computed } from 'vue'
import { RouterLink } from 'vue-router'
import { LockKeyhole, RefreshCw } from '@lucide/vue'
import type { HandoverDocument } from '@/api/materialHandover'
import { formatBusinessDateTime } from '@/lib/dateTime'
import { receiptHistory } from '../warehouse-operations/fabricReceiptLinks'
import { receiptQuantity, quantityText } from '../warehouse-operations/receiptQuantities'

const props = defineProps<{
  document: HandoverDocument
  complete: boolean
  canReadHistory: boolean
  busy: boolean
}>()
defineEmits<{ refresh: [] }>()
function amount(raw?: string) {
  const value = receiptQuantity(raw ?? '')
  return value === undefined ? '—' : quantityText(value)
}
const lines = computed(() => {
  const doc = props.document
  const byLine = new Map<string, HandoverDocument['movements']>()
  for (const movement of doc.movements) {
    if (movement.reversed) continue
    if (!byLine.has(movement.line_id)) byLine.set(movement.line_id, [])
    byLine.get(movement.line_id)!.push(movement)
  }
  return doc.data.lines.map((line, index) => ({
    line, index, progress: doc.progress[line.id], receipts: byLine.get(line.id) ?? [],
  })).filter(row => props.complete || (receiptQuantity(row.progress?.processed ?? '') ?? 0n) > 0n)
})
</script>

<template>
  <section v-if="document.status === 'VOID'" class="receipt-state void" role="alert">
    <h3><LockKeyhole :size="17" aria-hidden="true" />这张送货单已作废，不能入库</h3>
    <p>{{ document.void_reason ? '作废原因　' + document.void_reason : '原单未记录作废原因，请向制单方核对。' }}</p>
  </section>
  <section v-else-if="complete || lines.length" class="receipt-state" :class="{ complete }" aria-label="送货单入库进度">
    <div class="state-heading">
      <h3 v-if="complete" role="status"><LockKeyhole :size="17" aria-hidden="true" />这张送货单已全部入库，不能重复入库</h3>
      <h3 v-else>已收部分，请按各项剩余数量收料</h3>
      <button v-if="complete" type="button" :disabled="busy" @click="$emit('refresh')">
        <RefreshCw :size="14" aria-hidden="true" />刷新进度
      </button>
    </div>
    <div v-for="{ line, index, progress, receipts } in lines" :key="line.id" class="line">
      <div class="amounts">
        <strong>第 {{ index + 1 }} 行 · {{ line.item_name }} · {{ line.item_code }}</strong>
        <span>应收 {{ amount(line.quantity) }} {{ line.unit }}</span>
        <span>已收 {{ amount(progress?.processed) }} {{ line.unit }}</span>
        <b v-if="!complete">还可收 {{ amount(progress?.remaining) }} {{ line.unit }}</b>
      </div>
      <div v-for="(receipt, part) in receipts" :key="receipt.operation_id ?? part" class="evidence">
        <span>入库 {{ amount(receipt.quantity) }} {{ line.unit }}</span>
        <span v-if="canReadHistory && receipt.receipt_actor_name">经办人 {{ receipt.receipt_actor_name }}</span>
        <span v-if="canReadHistory && receipt.receipt_occurred_at">入库时间 {{ formatBusinessDateTime(receipt.receipt_occurred_at, { includeSeconds: true }) }}</span>
        <span v-else>业务日期 {{ receipt.business_date }}</span>
        <RouterLink v-if="canReadHistory && receipt.receipt_id" :to="receiptHistory(receipt.receipt_id)"
          :aria-label="'查看第 ' + (index + 1) + ' 行第 ' + (part + 1) + ' 笔入库记录'">查看入库记录</RouterLink>
      </div>
    </div>
  </section>
</template>

<style scoped>
.receipt-state { margin-block: 12px; padding: 12px 16px; border: 1px solid var(--border); border-radius: 8px; background: var(--muted); font-size: 13px; line-height: 1.6; overflow-wrap: anywhere; }
.complete { background: #f0fdf7; border-color: #a7dfc8; color: #14533f; }
.void { background: #fff7ed; border-color: #fed7aa; color: #92400e; }
.state-heading, .amounts, .evidence { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 16px; }
.state-heading { justify-content: space-between; }
h3, button { display: flex; align-items: center; gap: 6px; }
h3 { margin: 0; font-size: 15px; font-weight: 650; }
h3 svg { flex: none; }
.line { margin-top: 8px; padding-top: 8px; border-top: 1px solid var(--border); font-variant-numeric: tabular-nums; }
.evidence { color: var(--muted-foreground); }
button, a { color: var(--primary); font-weight: 600; min-height: 32px; }
a { display: inline-flex; align-items: center; text-decoration: underline; text-underline-offset: 3px; }
button:focus-visible, a:focus-visible { outline: 2px solid var(--ring); outline-offset: 2px; }
@media print { .receipt-state { display: none; } }
@media (max-width: 640px) {
  .receipt-state { padding: 12px; }
  .amounts strong { width: 100%; }
  .evidence { gap: 2px 12px; padding-top: 6px; }
  button, a { min-height: 44px; }
}
</style>
