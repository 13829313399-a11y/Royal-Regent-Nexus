<script setup lang="ts">
import { computed } from 'vue'
import { RouterLink } from 'vue-router'
import type { WarehouseDocument } from '@/api/warehouseOperations'
import { useAuthStore } from '@/stores/auth'
const props = defineProps<{ row: WarehouseDocument; explain?: boolean }>()
const auth = useAuthStore()
const can = (k: string) => !!auth.can?.('semi_operations:' + k, 'huakang-c', 'pmc-warehouse')
const access = computed(() => can('read') && (can('operate') || can('master') || can('correct')))
const target = computed(() => ({
  path: '/modules/pmc-warehouse/semi-finished-warehouse/closing',
  query: {
    factory: 'huakang-c',
    view: 'reconciliation',
    reconcile_lane: 'fees',
    fee_from: 'repair',
    fee_source: props.row.id,
    fee_task: props.row.repair_fee_anchor,
    month: props.row.business_date.slice(0, 7),
  },
}))
</script>
<template>
  <template v-if="access && !row.reversed && row.rework_send_id">
    <template v-if="row.repair_fee_anchor">
      <RouterLink class="repair-fee-link" :to="target">核对返修费 ↗</RouterLink>
      <RouterLink
        v-if="explain && row.repair_fee_anchor !== row.rework_send_id"
        class="repair-fee-link"
        :to="{ ...target, query: { ...target.query, reconcile_lane: 'damage' } }"
        >关联损坏与赔偿 ↗</RouterLink
      >
    </template>
    <span v-else-if="explain && row.repair_party_internal">内部送修，未产生外发加工费。</span>
    <span v-else-if="explain">缺少可核实的外发承修方，费用另核。请先核对原送修凭证。</span>
  </template>
</template>
<style scoped>
.repair-fee-link {
  color: var(--primary);
  font-weight: 600;
  white-space: nowrap;
  text-underline-offset: 3px;
}
.repair-fee-link:hover,
.repair-fee-link:focus-visible {
  text-decoration: underline;
}
</style>
