<script setup lang="ts">
import SemiRowActionMenu from './SemiRowActionMenu.vue'
import { Button } from '@/components/ui/button'
import type { WarehouseBatch } from '@/api/warehouseOperations'
import { semiBatchProduct, semiVoucher } from './semiPresentation'

defineProps<{
  rows: WarehouseBatch[]
  canOperate: boolean
  canCorrect: boolean
  canRequestDisposal?: boolean
  loading: boolean
  pendingSends: number
  filtered: boolean
}>()
const emit = defineEmits<{
  sends: []
  action: [kind: 'REWORK_SEND' | 'TRANSFER' | 'DEFECT_TO_NORMAL' | 'DEFECT_SCRAP', id: string]
}>()
</script>

<template>
  <section class="semi-defect-batches" aria-label="待处理不良批次">
    <div v-if="rows.length" class="warehouse-table-scroll" tabindex="0" role="region" aria-label="待处理不良批次列表">
      <table class="warehouse-records-table">
        <thead>
          <tr>
            <th>产品名称 / 编码</th>
            <th>加工状态</th>
            <th>批号 / 凭证</th>
            <th>所在仓位</th>
            <th>待处理数量</th>
            <th v-if="canOperate || canCorrect || canRequestDisposal">操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="batch in rows" :key="batch.id">
            <td data-label="产品">
              <strong>{{ semiBatchProduct(batch) }}</strong
              ><small>{{ batch.item_code }}</small>
            </td>
            <td data-label="加工状态">{{ batch.process_state }}</td>
            <td data-label="批号 / 凭证">
              {{ batch.lot || '未填批号' }}<small>{{ semiVoucher(batch.source_no) }}</small>
            </td>
            <td data-label="所在仓位">{{ batch.location_label || batch.location }}</td>
            <td data-label="待处理数量">{{ batch.quantity }} {{ batch.unit }}</td>
            <td
              data-label="操作"
              v-if="canOperate || canCorrect || canRequestDisposal"
              class="warehouse-record-actions semi-row-actions"
            >
              <Button
                v-if="canOperate"
                size="sm"
                :disabled="loading || !Number(batch.rework_available_quantity)"
                :data-semi-focus="`REWORK_SEND:${batch.id}`"
                @click="emit('action', 'REWORK_SEND', batch.id)"
                >送修</Button
              >
              <SemiRowActionMenu
                :disabled="loading"
                :items="[
                  ...(canOperate ? [{ id: 'TRANSFER', label: '调仓', disabled: !batch.location_verified }] : []),
                  ...(canRequestDisposal
                    ? [{ id: 'DEFECT_SCRAP', label: '申请不良报废', disabled: !batch.location_verified }]
                    : []),
                  ...(canCorrect
                    ? [
                        { id: 'DEFECT_TO_NORMAL', label: '转回正常库存', disabled: !batch.location_verified },
                        { id: 'DEFECT_SCRAP', label: '不良报废结案', disabled: !batch.location_verified },
                      ]
                    : []),
                ]"
                @choose="(kind) => emit('action', kind as 'TRANSFER' | 'DEFECT_TO_NORMAL' | 'DEFECT_SCRAP', batch.id)"
              />
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <div v-else class="semi-defect-empty" role="status">
      <p>{{ filtered ? '没有匹配的待处理批次。' : '仓内暂无待处理不良。' }}</p>
      <Button v-if="pendingSends > 0" variant="link" @click="emit('sends')"
        >查看送修在外 ({{ pendingSends }} 笔) →</Button
      >
    </div>
  </section>
</template>

<style scoped>
.semi-defect-batches {
  margin-block: 10px 0;
}
.semi-defect-batches small {
  display: block;
  color: var(--muted-foreground);
}
.semi-defect-empty {
  padding: 0 var(--semi-gutter) 14px;
  color: var(--muted-foreground);
  font-size: 13px;
}
</style>
