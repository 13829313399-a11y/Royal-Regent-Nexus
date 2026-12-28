<script setup lang="ts">
import { semiVoucher } from './semiPresentation'
import type { ReceiptImpact, ReceiptMovement } from './semiAttribution'

defineProps<{ facts: ReceiptImpact; label: string }>()
const labels: Record<string, string> = {
  RECEIPT: '原实收',
  F2_SPLIT: '分配入库',
  TRANSFER: '调仓',
  ISSUE: '发料',
  RETURN: '退料',
  RAW_RETURN: '原料退回',
  PROCESS_SEND: '发外',
  REWORK_SEND: '送修',
  PACK_SEND: '交包装',
}
function documentLabel(row: ReceiptMovement) {
  const paper = semiVoucher(row.paper)
  return [labels[row.kind] || '收发', paper, paper && row.line ? '行 ' + semiVoucher(row.line) : '']
    .filter(Boolean)
    .join(' ')
}
</script>
<template>
  <section v-if="facts.movements.length || facts.other !== '0'" class="receipt-impact" aria-label="领用和结余">
    <div class="summary">
      <strong>{{ label }}</strong>
      <span>实收 {{ facts.quantity }} {{ facts.unit }}</span>
      <span>实发 {{ facts.outgoing }} {{ facts.unit }}</span>
      <span v-if="facts.returned !== '0'">已退 {{ facts.returned }} {{ facts.unit }}</span>
      <strong>净领用 {{ facts.issued }} {{ facts.unit }}</strong>
      <span v-if="facts.other !== '0'">其他去向 {{ facts.other }} {{ facts.unit }}</span>
      <strong>在库 {{ facts.on_hand }} {{ facts.unit }}</strong>
    </div>
    <details>
      <summary>核对 {{ facts.movements.length }} 笔收发和 {{ facts.balances.length }} 批结余</summary>
      <ul>
        <li v-for="(move, index) in facts.movements" :key="index">
          <time>{{ move.day }}</time
          ><span>{{ documentLabel(move) }} · {{ move.counterparty || move.location }}</span>
          <b>{{ move.quantity }} {{ move.unit }}</b>
        </li>
      </ul>
      <ul v-if="facts.balances.length" aria-label="各批在库">
        <li v-for="(balance, index) in facts.balances" :key="index">
          <span>{{ balance.location }}</span>
          <span>{{ documentLabel(balance) }} · {{ balance.day }}</span>
          <b>余 {{ balance.quantity }} {{ balance.unit }}</b>
        </li>
      </ul>
    </details>
  </section>
</template>
<style scoped>
.receipt-impact {
  min-width: 0;
  overflow-wrap: anywhere;
  font-size: 13px;
  line-height: 1.6;
  font-variant-numeric: tabular-nums;
}
.summary {
  display: flex;
  flex-wrap: wrap;
  gap: 2px 14px;
  align-items: baseline;
}
summary {
  cursor: pointer;
  color: var(--primary);
  padding-block: 6px;
  width: fit-content;
  max-width: 100%;
}
ul {
  list-style: none;
  margin: 0;
  padding: 5px 0;
  border-top: 1px solid var(--border);
}
li {
  display: grid;
  grid-template-columns: minmax(7em, 0.6fr) minmax(0, 2fr) minmax(5em, 0.6fr);
  gap: 4px 12px;
  padding: 4px 0;
}
b {
  text-align: right;
  font-weight: 600;
}
time {
  color: var(--muted-foreground);
}
@media (max-width: 640px) {
  li {
    grid-template-columns: minmax(0, 1fr) minmax(5em, auto);
    gap: 0 6px;
  }
  li > :first-child {
    grid-column: 1/-1;
  }
  summary {
    padding-block: 10px;
  }
}
</style>
