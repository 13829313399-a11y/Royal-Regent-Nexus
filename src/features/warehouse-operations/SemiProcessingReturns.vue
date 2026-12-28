<script setup lang="ts">
import { computed } from 'vue'
import type { WarehouseDocument } from '@/api/warehouseOperations'
import { Button } from '@/components/ui/button'
import { semiVoucher } from './semiPresentation'

const props = defineProps<{
  rows: WarehouseDocument[]
  taskFor: (row: WarehouseDocument) => WarehouseDocument | undefined
  documents: ReadonlyMap<string, WarehouseDocument>
  busy: boolean
}>()
defineEmits<{ detail: [row: WarehouseDocument] }>()
function paper(row?: WarehouseDocument) {
  if (!row) return ''
  const source = semiVoucher(row.data.source_no)
  return source && row.data.source_line ? source + ' / ' + row.data.source_line : source
}
const items = computed(() =>
  props.rows.map((row) => {
    const original = props.documents.get(row.data.original_id)
    const reallocated = row.kind === 'PROCESS_REALLOCATE'
    const source = reallocated && original ? original : row
    const task = props.taskFor(row) || props.taskFor(source)
    const { data: d, batch_snapshot: batch } = source
    const label = reallocated
      ? '调整原料分摊'
      : row.kind === 'RETURN'
        ? '原料退回'
        : row.kind === 'PROCESS_LATE_RETURN'
          ? '结案后补回'
          : d.arrival_id
            ? '委外点收'
            : '内部加工回货'
    const name = d.item_name || batch?.item_name
    return {
      row,
      label,
      reference: paper(row) || paper(source) || '未另填凭证',
      order: paper(task),
      production: task?.data.production_no || d.production_no || batch?.production_no,
      name,
      code: [d.item_code || batch?.item_code, d.process_state || batch?.process_state].filter(Boolean).join(' · '),
      location: d.location || batch?.location,
      processor: task?.data.counterparty || d.counterparty,
      quantity: reallocated ? '产出不变' : [d.quantity, d.unit || batch?.unit].filter(Boolean).join(' '),
      moved: !!d.outside_attribution_id,
    }
  }),
)
</script>

<template>
  <div class="warehouse-table-scroll" tabindex="0" role="region" aria-label="加工回货与退料记录">
    <table class="warehouse-records-table semi-document-table semi-returns">
      <thead>
        <tr>
          <th>交接凭证 / 日期</th>
          <th>当前加工单 / 生产单</th>
          <th>产品 / 加工状态</th>
          <th class="amount">本次实收</th>
          <th>入库仓位 / 加工方</th>
          <th>经办人</th>
          <th>操作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="item in items" :key="item.row.id" :class="{ 'is-reversed': item.row.reversed }">
          <td data-label="交接凭证 / 日期">
            <strong>{{ item.reference }}</strong>
            <small>{{ item.row.business_date }} · {{ item.label }}</small>
          </td>
          <td data-label="当前加工单 / 生产单">
            <strong>{{ item.order || '原单待核' }}</strong>
            <small v-if="item.production">{{ item.production }}</small>
            <small v-if="item.moved" class="amended">已更正归属</small>
          </td>
          <td data-label="产品 / 加工状态">
            <strong>{{ item.name }}</strong
            ><small>{{ item.code }}</small>
          </td>
          <td class="amount" data-label="本次实收">
            <strong>{{ item.quantity }}</strong
            ><small v-if="item.row.reversed">已冲销</small>
          </td>
          <td data-label="入库仓位 / 加工方">
            {{ item.location || '仓位待核' }}<small>{{ item.processor }}</small>
          </td>
          <td data-label="经办人">{{ item.row.actor_name }}</td>
          <td class="warehouse-record-actions semi-row-actions">
            <Button
              size="sm"
              variant="outline"
              :disabled="busy"
              :data-semi-focus="'detail:' + item.row.id"
              @click="$emit('detail', item.row)"
              >详情</Button
            >
          </td>
        </tr>
      </tbody>
    </table>
  </div>
</template>

<style scoped>
.semi-returns {
  font-variant-numeric: tabular-nums;
}
.semi-returns .amended {
  color: var(--primary);
}
.semi-returns .is-reversed {
  color: var(--muted-foreground);
}
@media (min-width: 761px) {
  .semi-document-table.semi-returns th:first-child {
    width: 21%;
  }
  .semi-document-table.semi-returns th:nth-child(4) {
    width: 11%;
  }
  .semi-document-table.semi-returns th:nth-child(6) {
    width: 10%;
  }
  .semi-document-table.semi-returns th:last-child {
    width: 96px;
  }
  .semi-returns .amount {
    text-align: right;
  }
}
</style>
