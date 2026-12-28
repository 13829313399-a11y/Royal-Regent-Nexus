<script setup lang="ts">
import { RouterLink, type RouteLocationRaw } from 'vue-router'
import { Button } from '@/components/ui/button'
import type { WarehouseDocument } from '@/api/warehouseOperations'
import { formatBusinessDateTime } from '@/lib/dateTime'
import { documentProgress, semiOperationLabel } from './operations'
import { semiControlScope, semiLogReference, semiLogSubject, semiVoucher } from './semiPresentation'

defineProps<{
  rows: WarehouseDocument[]
  destination: (row: WarehouseDocument) => RouteLocationRaw | undefined
}>()
defineEmits<{ detail: [row: WarehouseDocument] }>()

function summary(row: WarehouseDocument) {
  const d = row.data
  if (d.source_meta) return semiVoucher(d.reason)
  const scope = semiControlScope(row)
  if (scope)
    return [
      row.kind === 'CORRECTION' || row.reversed ? documentProgress(row) : '',
      row.batch_snapshot?.location_label || d.location || row.batch_snapshot?.location,
      scope,
      semiVoucher(d.reason),
    ]
      .filter(Boolean)
      .join(' · ')
  if (row.kind === 'F2_ATTRIBUTION_DECISION') {
    const state = d.status === 'REJECTED' ? '已驳回' : '已批准'
    return [state, semiVoucher(d.reason)].filter(Boolean).join(' · ')
  }
  if (row.kind === 'F2_ATTRIBUTION_REQUEST')
    return [documentProgress(row), semiVoucher(d.evidence), semiVoucher(d.reason)].filter(Boolean).join(' · ')
  if (['F2_ATTRIBUTION', 'F2_SPLIT', 'F2_OUTSIDE_ATTRIBUTION'].includes(row.kind)) {
    const from = d.before_task_no || d.production_no
    const to = d.target_task_no || d.after_production_no
    return [
      from && to && from !== to ? from + ' → ' + to : to,
      [d.quantity, d.unit].filter(Boolean).join(' '),
      '实物不增减',
    ]
      .filter(Boolean)
      .join(' · ')
  }
  if (
    row.reversed ||
    [
      'REQUEST',
      'TASK',
      'TASK_CLOSE',
      'CORRECTION',
      'REQUEST_CLOSE',
      'PACK_CLOSE',
      'REWORK_CLOSE',
      'F2_PLAN_CHANGE',
      'SEMI_RELEASE_CHANGE',
    ].includes(row.kind)
  )
    return documentProgress(row)
  return [
    d.item_code || row.batch_snapshot?.item_code,
    d.process_state || row.batch_snapshot?.process_state,
    d.quantity && [d.quantity, d.unit || row.batch_snapshot?.unit].filter(Boolean).join(' '),
    d.counterparty,
  ]
    .filter(Boolean)
    .join(' · ')
}
</script>

<template>
  <div class="warehouse-table-scroll" role="region" aria-label="操作日志" tabindex="0">
    <table class="warehouse-records-table semi-activity-table">
      <thead>
        <tr>
          <th>业务 / 日期</th>
          <th>操作对象与结果</th>
          <th>经办人 / 登记时间</th>
          <th>操作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="row.id">
          <td data-label="业务 / 日期">
            <strong>{{ semiOperationLabel(row.kind) }}</strong
            ><small>{{ row.business_date }}</small>
          </td>
          <td data-label="操作对象与结果">
            <strong>{{ semiLogSubject(row) || semiLogReference(row) || semiOperationLabel(row.kind) }}</strong>
            <span v-if="semiLogSubject(row) && semiLogReference(row)" class="semi-activity-ref">{{
              semiLogReference(row)
            }}</span>
            <small v-if="summary(row)">{{ summary(row) }}</small>
          </td>
          <td data-label="经办人 / 登记时间">
            {{ row.actor_name }}<small>{{ formatBusinessDateTime(row.occurred_at) }}</small>
          </td>
          <td class="warehouse-record-actions semi-row-actions">
            <Button size="sm" variant="outline" :data-semi-focus="'detail:' + row.id" @click="$emit('detail', row)"
              >详情</Button
            >
            <RouterLink v-if="destination(row)" :to="destination(row)!" class="semi-source-link"
              >前往原业务单据 ↗</RouterLink
            >
          </td>
        </tr>
      </tbody>
    </table>
  </div>
</template>

<style scoped>
.semi-activity-table td:nth-child(2) {
  overflow-wrap: anywhere;
}
.semi-activity-ref {
  display: inline-block;
  margin-left: 8px;
  color: var(--muted-foreground);
}
@media (min-width: 911px) {
  .semi-activity-table th:first-child {
    width: 20%;
  }
  .semi-activity-table th:nth-child(3) {
    width: 19%;
  }
  .semi-activity-table th:last-child {
    width: 210px;
  }
  .semi-activity-table td:nth-child(2) small {
    max-width: 58ch;
    overflow: hidden;
    display: -webkit-box;
    -webkit-line-clamp: 2;
    -webkit-box-orient: vertical;
  }
}
</style>
