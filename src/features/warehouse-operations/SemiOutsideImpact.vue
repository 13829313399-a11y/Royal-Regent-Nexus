<script setup lang="ts">
import { computed } from 'vue'
import { differenceText, type OutsideFacts } from './semiOutsideImpact'
import { semiVoucher } from './semiPresentation'

const props = defineProps<{ facts: OutsideFacts; showAmounts: boolean; historical?: boolean }>()
const moves: Record<string, string> = {
  PROCESS_SEND: '原料发出',
  PROCESS_ARRIVAL: '到厂',
  PROCESS_RETURN: '点收',
  ISSUE: '领用',
  RETURN: '退料',
  TRANSFER: '调仓',
}
const bill = computed(() => (props.showAmounts ? props.facts.replacement : undefined))
const impact = computed(() => props.facts.impact)
const orders = computed(() => {
  const d = props.facts
  if (!d.impact) return []
  return [
    {
      label: '原委外',
      progress: d.impact.previous,
      rate: d.before_rate,
      billable: d.impact.before_billable,
      amount: d.before_amount,
    },
    { label: '目标委外', progress: d.impact.target, rate: d.rate, billable: d.billable_quantity, amount: d.new_amount },
  ]
})
const showFees = computed(() => props.showAmounts && !!differenceText(props.facts))
</script>

<template>
  <section v-if="impact" class="impact" aria-label="改挂影响">
    <div class="progress">
      <div v-for="order in orders" :key="order.label">
        <div>
          {{ order.label }}　<strong
            >{{ semiVoucher(order.progress.paper) }}{{ order.progress.line ? ' / ' + order.progress.line : '' }}</strong
          >
        </div>
        <span
          >已收 {{ order.progress.before }} → {{ order.progress.after }} {{ facts.unit }} · 计划
          {{ order.progress.planned }}</span
        >
        <span v-if="Number(order.progress.excess) > 0" class="warning"
          >超交 {{ order.progress.excess }} {{ facts.unit }}，超出部分暂不计费</span
        >
        <span v-else>{{
          Number(order.progress.due) > 0 ? '待回 ' + order.progress.due + ' ' + facts.unit : '已收齐'
        }}</span>
        <strong v-if="showFees"
          >{{ order.billable }} {{ facts.unit }} × {{ order.rate }} 元/{{ facts.unit }} ＝ {{ order.amount }} 元</strong
        >
      </div>
    </div>
    <div class="allocation">
      <strong v-if="showFees"
        >{{ bill ? '本笔费用' : '待对账' }} {{ facts.before_amount }} → {{ facts.new_amount }} 元　{{
          differenceText(facts)
        }}</strong
      >
      <span
        >{{ historical ? '申请时' : '本批' }}净领用 {{ impact.issued }} {{ facts.unit }} · 在库 {{ impact.on_hand }}
        {{ facts.unit }}，实物数量不变</span
      >
    </div>
    <div v-if="bill" class="bill">
      <strong>整单应付 {{ bill.before }} → {{ bill.after }} 元</strong>
      <span>{{ bill.paper }} · 第 {{ bill.version }} 版 → 第 {{ bill.version + 1 }} 版</span>
      <span>{{ bill.date_from }} 至 {{ bill.date_to }} · {{ bill.count }} 笔</span>
      <span v-if="bill.count > 1">其余已核定 {{ bill.unchanged }} 元沿用</span>
      <span v-if="bill.held">另有 {{ bill.held }} 笔未确认，保留原状态</span>
      <span>改后厂方总额 {{ bill.supplier_total }} 元</span>
      <span v-if="bill.held_excess">原单多报 {{ bill.held_excess }} 元继续暂挂，不计应付</span>
      <span v-if="bill.resolved_excess"
        >多报的 {{ bill.resolved_excess }} 元已解除暂挂，保留厂方原报数，不追加应付</span
      >
    </div>
    <details>
      <summary>相关单据 {{ impact.movements.length }} 笔{{ impact.balances.length ? '及结余仓位' : '' }}</summary>
      <div v-for="(m, index) in impact.movements" :key="index" class="movement">
        <span>{{ m.day }} · {{ moves[m.kind] || '关联凭证' }}</span>
        <span>{{ semiVoucher(m.paper) }}{{ m.line ? ' / ' + m.line : '' }} {{ m.location }}</span>
        <strong>{{ m.quantity }} {{ m.unit }}</strong>
      </div>
      <div v-if="impact.balances.length" class="bins">
        <span v-for="(b, index) in impact.balances" :key="index">{{ b.location }} · {{ b.quantity }} {{ b.unit }}</span>
      </div>
    </details>
  </section>
</template>

<style scoped>
.impact {
  display: grid;
  min-width: 0;
  gap: 7px;
  font-size: 13px;
  color: var(--foreground);
  font-variant-numeric: tabular-nums;
  line-height: 1.5;
  overflow-wrap: anywhere;
}
.progress {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}
.progress > div {
  display: grid;
  align-content: start;
  gap: 2px;
  padding-inline-start: 10px;
  border-inline-start: 2px solid var(--border);
}
.progress > div + div {
  border-color: var(--primary);
}
.progress span,
.movement span:first-child {
  color: var(--muted-foreground);
}
.progress .warning {
  color: #905304;
}
.bill {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 2px 16px;
  padding: 8px 10px;
  border-left: 2px solid #b56c18;
  background: var(--muted);
}
.bill strong {
  color: #85450a;
}
.allocation,
.bins {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 16px;
  align-items: baseline;
}
.allocation strong,
summary {
  color: var(--primary);
}
summary {
  cursor: pointer;
  width: fit-content;
  padding: 2px 0;
}
summary:focus-visible {
  outline: 2px solid var(--ring);
  outline-offset: 2px;
}
.movement {
  display: grid;
  grid-template-columns: minmax(140px, 1fr) minmax(0, 1.5fr) minmax(60px, auto);
  gap: 4px 12px;
  padding-block: 4px;
  border-top: 1px solid var(--border);
}
.movement strong {
  text-align: end;
}
.bins {
  padding-top: 4px;
}
@media (max-width: 640px) {
  .progress {
    grid-template-columns: 1fr;
  }
  .movement {
    grid-template-columns: minmax(0, 1fr) auto;
    gap: 1px 8px;
  }
  .movement span:first-child {
    grid-column: 1/-1;
  }
}
</style>
