<script setup lang="ts">
import { computed } from 'vue'
import type { WarehouseBatch, WarehouseDocument } from '@/api/warehouseOperations'

const props = defineProps<{
  batch: WarehouseBatch
  notices?: ReadonlyMap<string, WarehouseDocument>
  compact?: boolean
}>()
// A transferred portion has a new batch ID but keeps the exact hold notice of its source.
const notice = computed(() => {
  const row = props.batch.stock_hold_id && props.notices?.get(props.batch.stock_hold_id)
  return row && row.kind === 'STOCK_HOLD' && !row.reversed ? row : undefined
})
</script>
<template>
  <div v-if="batch.quality_status === 'HOLD'" class="semi-hold-notice" :class="{ compact }">
    <template v-if="notice">
      <strong v-if="!compact">原暂停通知</strong>
      <span
        >{{ notice.business_date
        }}<template v-if="notice.data.responsible_person"> · {{ notice.data.responsible_person }}</template
        ><template v-else-if="!compact && notice.actor_name"> · 经办 {{ notice.actor_name }}</template></span
      >
      <span :title="compact ? notice.data.reason : undefined" class="reason">{{
        notice.data.reason || '原通知未填原因，请核实现场依据。'
      }}</span>
    </template>
    <span v-else>历史暂停，请核实原通知。</span>
  </div>
  <span v-else-if="batch.quality_status === 'REJECTED'" class="text-sm">按质检记录处理</span>
</template>
<style scoped>
.semi-hold-notice {
  display: grid;
  gap: 4px 12px;
  grid-template-columns: auto 1fr;
  align-items: baseline;
  padding: 10px 12px;
  border-left: 3px solid var(--primary);
  background: var(--muted);
  font-size: 14px;
  overflow-wrap: anywhere;
}
.semi-hold-notice span:first-of-type {
  color: var(--muted-foreground);
  font-size: 13px;
}
.reason {
  grid-column: 1 / -1;
  white-space: pre-wrap;
}
.compact {
  display: block;
  background: transparent;
  border: 0;
  padding: 0;
}
.compact .reason {
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
</style>
