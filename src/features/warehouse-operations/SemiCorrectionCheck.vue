<script setup lang="ts">
import { Button } from '@/components/ui/button'
import { semiOperationLabel } from './operations'
import { semiVoucher } from './semiPresentation'
import type { CheckResult } from './semiCorrection'
defineProps<{ result: CheckResult; busy: boolean }>()
defineEmits<{ retry: []; reread: []; view: [id: string] }>()
</script>

<template>
  <div
    class="full correction-check"
    :class="{ blocked: result.status === 'blocked' }"
    aria-live="polite"
    aria-label="冲销影响"
  >
    <template v-if="result.status === 'ready'">
      <strong>{{ result.data.requires_review ? '主管批准后' : '确认冲销后' }}</strong>
      <span v-if="!result.data.changes.length">仓内库存数量不变</span>
      <div v-for="(row, i) in result.data.changes" :key="i" class="balance">
        <span>{{ [row.location, row.item_code].filter(Boolean).join(' · ') }}</span>
        <strong>{{ row.from_quantity }} → {{ row.to_quantity }} {{ row.unit }}</strong>
      </div>
    </template>
    <template v-else-if="result.status === 'blocked'">
      <strong>暂不能冲销</strong>
      <span>{{ semiVoucher(result.data.message) }}</span>
      <div v-if="result.data.related.length" class="dependencies">
        <div v-for="row in result.data.related" :key="row.id" class="related">
          <span>{{ semiOperationLabel(row.kind).replace(/^登记/, '') }} · {{ row.date }}</span>
          <strong>{{ [semiVoucher(row.voucher), row.line].filter(Boolean).join(' / ') }}</strong>
          <span>{{ row.quantity }} {{ row.unit }}</span>
          <Button type="button" size="sm" variant="outline" :disabled="busy" @click="$emit('view', row.id)"
            >查看凭证</Button
          >
        </div>
      </div>
    </template>
    <template v-else-if="'message' in result">
      <span>{{ result.message }}</span>
      <Button type="button" v-if="result.status === 'failed'" size="sm" variant="outline" @click="$emit('retry')"
        >重新核对</Button
      >
      <Button
        type="button"
        v-else-if="result.status === 'stale'"
        size="sm"
        variant="outline"
        :disabled="busy"
        @click="$emit('reread')"
        >重新读取原单</Button
      >
    </template>
  </div>
</template>

<style scoped>
.correction-check {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  padding: 10px 12px;
  gap: 6px 14px;
  background: var(--muted);
  border-radius: 6px;
  font-size: 13px;
  line-height: 1.55;
  overflow-wrap: anywhere;
}
.correction-check > strong {
  color: var(--primary);
}
.blocked > strong {
  color: var(--destructive);
}
.balance {
  display: flex;
  gap: 12px;
  align-items: baseline;
  font-variant-numeric: tabular-nums;
  flex-wrap: wrap;
}
.dependencies {
  width: 100%;
  max-height: 13.5rem;
  overflow: auto;
  scrollbar-gutter: stable;
}
.related {
  display: grid;
  grid-template-columns: minmax(9rem, 1fr) minmax(6rem, 1fr) auto auto;
  gap: 5px 14px;
  align-items: center;
  padding: 7px 0;
  border-top: 1px solid var(--border);
}
@media (max-width: 710px) {
  .related {
    grid-template-columns: minmax(0, 1fr) auto;
  }
  .related > strong {
    grid-column: 1;
    grid-row: 2;
  }
  .related > span:nth-child(3) {
    grid-column: 2;
    grid-row: 1;
    text-align: end;
  }
  .balance {
    width: 100%;
    justify-content: space-between;
  }
}
</style>
