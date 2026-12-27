<script setup lang="ts">
import { computed, ref } from 'vue'
import { Button } from '@/components/ui/button'
import type { WarehouseDocument } from '@/api/warehouseOperations'
import { semiOperationLabel } from './operations'
import { semiControlScope, semiDocumentSearch, semiMatches, semiVoucher } from './semiPresentation'

const props = defineProps<{ documents: WarehouseDocument[]; search: string; busy: boolean }>()
const emit = defineEmits<{ detail: [row: WarehouseDocument]; clearSearch: [] }>()
const kind = ref('')
const records = computed(() =>
  props.documents
    .filter(
      (row) =>
        (row.kind === 'STOCK_HOLD' || row.kind === 'STOCK_RELEASE') &&
        (!kind.value || row.kind === kind.value) &&
        semiMatches(semiDocumentSearch(row), props.search),
    )
    .sort((a, b) => b.business_date.localeCompare(a.business_date) || b.sequence - a.sequence),
)

function clearHoldFilters() {
  kind.value = ''
  emit('clearSearch')
}
</script>
<template>
  <section aria-label="管控记录">
    <div class="warehouse-operation-toolbar semi-hold-filter">
      <label
        >操作类型<select v-model="kind" aria-label="管控操作类型">
          <option value="">全部管控记录</option>
          <option value="STOCK_HOLD">暂停发料</option>
          <option value="STOCK_RELEASE">解除暂停</option>
        </select></label
      >
      <Button variant="ghost" :disabled="!kind && !search" @click="clearHoldFilters">清空筛选</Button>
    </div>
    <div v-if="records.length" class="warehouse-table-scroll">
      <table class="warehouse-records-table">
        <thead>
          <tr>
            <th>业务日期 / 操作</th>
            <th>产品 / 加工状态</th>
            <th>仓位 / 批号</th>
            <th>确认人 / 依据</th>
            <th>经办人 / 状态</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="row in records" :key="row.id">
            <td data-label="业务日期 / 操作">
              <strong>{{ semiOperationLabel(row.kind) }}</strong
              ><small>{{ row.business_date }}</small>
            </td>
            <td data-label="产品">
              <strong>{{ row.data.item_name || row.batch_snapshot?.item_name }}</strong
              ><small>{{ row.data.process_state || row.batch_snapshot?.process_state }}</small>
            </td>
            <td data-label="仓位 / 批号">
              {{
                [
                  row.batch_snapshot?.location_label || row.data.location || row.batch_snapshot?.location,
                  row.data.lot || row.batch_snapshot?.lot,
                ]
                  .filter(Boolean)
                  .join(' · ') || '原批未填'
              }}
              <small>{{ semiControlScope(row) }}</small>
            </td>
            <td data-label="确认人 / 依据">
              {{ row.data.responsible_person || '未填写确认人' }}<small>{{ semiVoucher(row.data.reason) }}</small>
            </td>
            <td data-label="经办人 / 状态">
              {{ row.actor_name }}<small>{{ row.reversed ? '已冲销' : '未冲销' }}</small>
            </td>
            <td class="warehouse-record-actions">
              <Button
                size="sm"
                variant="outline"
                :disabled="busy"
                :data-semi-focus="'detail:' + row.id"
                @click="$emit('detail', row)"
                >详情</Button
              >
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <div v-else class="warehouse-empty" role="status">
      <h3>暂无符合条件的管控记录</h3>
      <p>暂停发料和解除暂停后，可在这里核对通知依据。</p>
    </div>
  </section>
</template>

<style scoped>
.semi-hold-filter label {
  display: grid;
  gap: 5px;
  color: var(--muted-foreground);
  font-size: 12px;
}
.semi-hold-filter select {
  min-height: 36px;
  padding: 6px 28px 6px 10px;
  border: 1px solid var(--input);
  border-radius: 6px;
  background-color: var(--card);
  color: var(--foreground);
  font-size: 13px;
}
.semi-hold-filter select:focus-visible {
  outline: 2px solid var(--ring);
  outline-offset: 2px;
}
</style>
