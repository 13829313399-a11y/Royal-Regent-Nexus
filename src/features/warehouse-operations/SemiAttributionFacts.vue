<script setup lang="ts">
import { computed } from 'vue'
import { formatBusinessDateTime } from '@/lib/dateTime'
import type { WarehouseOperationsWorkspace } from '@/api/warehouseOperations'
import { changeInProgress, originalFacts, type AttributionRequest } from './semiAttribution'
import { receiptMicros, receiptText } from './semiReceiptQuantity'
import SemiReceiptImpact from './SemiReceiptImpact.vue'
import SemiOutsideImpact from './SemiOutsideImpact.vue'
import { semiVoucher } from './semiPresentation'

const props = defineProps<{ row: AttributionRequest; workspace: WarehouseOperationsWorkspace; showAmounts: boolean }>()
const d = computed(() => props.row.data)
const outside = computed(() => d.value.scope === 'OUTSIDE')
const original = computed(() => props.workspace.documents.find((r) => r.id === d.value.original_id))
const ordinary = computed(() => d.value.ordinary_impact || props.row.live_impact)
const previous = computed(() => d.value.impact || d.value.ordinary_impact)
const pending = computed(() => d.value.status === 'PENDING')
const state = computed(() =>
  pending.value ? '待主管审批' : d.value.status === 'REJECTED' ? '已驳回' : props.row.decision ? '已批准' : '已关联',
)
const unit = computed(() => d.value.unit || original.value?.data.unit || '')
const total = computed(() => d.value.allocations.reduce((sum, a) => sum + (receiptMicros(a.quantity, true) ?? 0n), 0n))
const amount = computed(
  () => d.value.quantity || (total.value ? receiptText(total.value) : original.value?.data.quantity),
)
function identity(id: string) {
  return originalFacts(props.workspace.documents.find((r) => r.id === id)) || '原放产明细待核'
}
const before = computed(() =>
  outside.value
    ? d.value.before_task_no
    : d.value.before_release_id
      ? identity(d.value.before_release_id)
      : d.value.before_production_no
        ? '未关联 · 纸单 ' + d.value.before_production_no
        : '未关联',
)
const paper = computed(() => [semiVoucher(d.value.source_no), d.value.source_line].filter(Boolean).join(' / '))
function when(record: { occurred_at?: string; business_date?: string }) {
  return record.occurred_at ? formatBusinessDateTime(record.occurred_at) : record.business_date
}
</script>
<template>
  <div class="approval-facts">
    <div class="paper">
      <strong>{{ paper }}</strong>
      <span :class="{ waiting: pending, rejected: d.status === 'REJECTED' }">{{ state }}</span>
      <span>{{
        [d.item_name || d.impact?.product || original?.data.item_name, amount && amount + ' ' + unit]
          .filter(Boolean)
          .join(' · ')
      }}</span>
      <slot />
    </div>
    <SemiOutsideImpact v-if="outside && d.impact" :facts="d" :show-amounts="showAmounts" historical />
    <div v-else class="change">
      <div>
        <span>{{ outside ? '原委外' : '原归属' }}</span>
        <strong>{{ before }}</strong>
        <small v-if="!outside && pending && d.before_release_id">{{
          changeInProgress(workspace, d.before_release_id, -total)
        }}</small>
        <small v-if="outside && showAmounts && d.before_amount">原待核 {{ d.before_amount }} 元</small>
      </div>
      <div>
        <span>{{ outside ? '目标委外' : '目标归属' }}</span>
        <template v-if="outside">
          <strong>{{ d.target_task_no }}</strong>
          <small v-if="showAmounts && d.new_amount">改后待核 {{ d.new_amount }} 元</small>
        </template>
        <div v-for="line in d.allocations" v-else :key="line.release_id">
          <strong>{{ identity(line.release_id) }}</strong>
          <span v-if="d.allocations.length > 1"> · 分配 {{ line.quantity }} {{ unit }}</span>
          <small v-if="pending">{{
            changeInProgress(workspace, line.release_id, receiptMicros(line.quantity, true) ?? 0n)
          }}</small>
        </div>
      </div>
    </div>
    <SemiReceiptImpact
      v-if="!outside && ordinary"
      :facts="ordinary"
      :label="d.ordinary_impact ? '申请时' : '当前记录'"
    />
    <div v-if="row.stale && pending" class="rejected" role="status">
      <template v-if="row.current_quantities && previous">
        最新净领用 {{ previous.issued }} → {{ row.current_quantities.issued }} {{ unit }} · 在库
        {{ previous.on_hand }} → {{ row.current_quantities.on_hand }} {{ unit }}
      </template>
      <span v-if="!workspace.permissions.correct">单据状态有变化，原申请无法批准，请联系主管核对。</span>
    </div>
    <div class="facts-note">
      <span v-if="pending && outside && !d.impact">整笔调整原发、到厂、点收和待核费用，库存数量不变。</span>
      <span v-if="row.actor_name">{{ row.actor_name }} · {{ when(row) }}</span>
      <span>依据 {{ d.evidence }}</span
      ><span>{{ d.reason }}</span>
    </div>
    <div v-if="row.decision" class="result" :class="{ rejected: d.status === 'REJECTED' }">
      <strong>{{ d.status === 'REJECTED' ? '驳回原因' : '审批意见' }}</strong>
      <span>{{ row.decision.reason }}</span>
      <small>{{ row.decision.actor_name }} · {{ when(row.decision) }}</small>
    </div>
  </div>
</template>
<style scoped>
.approval-facts {
  display: grid;
  min-width: 0;
  gap: 10px;
  overflow-wrap: anywhere;
  font-variant-numeric: tabular-nums;
  line-height: 1.5;
}
.paper,
.facts-note,
.result {
  display: flex;
  align-items: baseline;
  gap: 4px 14px;
  flex-wrap: wrap;
}
.paper strong {
  font-size: 15px;
}
.waiting {
  color: #905304;
}
.rejected {
  color: var(--destructive);
}
.change {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}
.change > div {
  min-width: 0;
  display: grid;
  align-content: start;
  gap: 2px;
  border-inline-start: 2px solid var(--border);
  padding-inline-start: 10px;
}
.change > div + div {
  border-color: var(--primary);
}
.change > div > span,
.facts-note,
small {
  color: var(--muted-foreground);
}
.change small {
  color: var(--primary);
  font-variant-numeric: tabular-nums;
  display: block;
  font-size: 13px;
}
.facts-note {
  font-size: 13px;
}
.facts-note span:last-child {
  color: var(--foreground);
}
.result {
  padding-top: 6px;
  border-top: 1px dashed var(--border);
}
@media (max-width: 700px) {
  .change {
    grid-template-columns: minmax(0, 1fr);
    gap: 8px;
  }
  .facts-note {
    display: grid;
  }
}
</style>
