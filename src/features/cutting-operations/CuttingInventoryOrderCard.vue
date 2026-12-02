<script setup lang="ts">
import { ref, useId } from 'vue'
import { Button } from '@/components/ui/button'
import CuttingVisualCard from './CuttingVisualCard.vue'
import type { InventoryRow } from './workspaceApi'

defineProps<{row: InventoryRow; day: string; orderFirst?:boolean}>()
const emit = defineEmits<{open: [lineId: string, issueId: string]}>()
const traceId = `cutting-material-trace-${useId()}`
const metrics = [
  {key: 'requested_quantity', label: '申请量', title: '领料申请单'},
  {key: 'issued_quantity', label: '仓库实发', title: '仓库实发单与批次'},
  {key: 'received_quantity', label: '裁床签收', title: '分批签收单'},
  {key: 'returnable_quantity', label: '可退量', title: '按原实发核对可退量'},
] as const
const active = ref<typeof metrics[number]>()
function toggle(metric: typeof metrics[number]) {
  active.value = active.value === metric ? undefined : metric
}
const batchIdentity = (lot: string, roll: string, location: string) => [lot && `批号 ${lot}`, roll && `卷号 ${roll}`, location].filter(Boolean).join(' · ')
</script>

<template>
  <CuttingVisualCard class="cutting-inventory-order-card" :title="orderFirst?row.order_no:row.context.item_name"
    :eyebrow="orderFirst?`${row.context.item_name} · ${row.context.item_code}`:`${row.order_no} · ${row.context.item_code}`" :status="row.context.execution==='internal'?'本厂现场':'外发在外'"
    detail-label="领用与耗用详情" @detail="emit('open',row.line_id,'')">
    <p class="cutting-muted">{{row.context.task_name}} · {{row.context.resource_name}}</p>
    <p v-if="orderFirst" class="cutting-inventory-position">账面余料 <strong>{{row.remaining_quantity}}</strong> {{row.context.unit}}</p>
    <div class="cutting-inventory-order-quantities" aria-label="订单物料数量">
      <button v-for="metric in metrics" :key="metric.key" type="button" :aria-controls="traceId"
        :aria-expanded="active?.key===metric.key" @click="toggle(metric)">
        <span>{{metric.label}}</span><strong>{{row[metric.key]??'—'}} <small>{{row.context.unit}}</small></strong>
      </button>
    </div>
    <p class="cutting-muted">待签收 {{row.unsigned_quantity}} {{row.context.unit}} · 已退仓 {{row.returned_quantity}} {{row.context.unit}} · 正常耗用 {{row.consumed_quantity}} {{row.context.unit}} · 损耗 {{row.loss_quantity}} {{row.context.unit}}<template v-if="!orderFirst"> · 账面余料 {{row.remaining_quantity}} {{row.context.unit}}</template></p>
    <div v-show="active" :id="traceId" class="cutting-inventory-trace" role="region" :aria-label="active?.title">
      <h4>{{active?.title}} <small>截至 {{day}}</small></h4>
      <ul v-if="active?.key==='requested_quantity'" class="cutting-inventory-trace-list">
        <li v-for="request in row.requests" :key="request.id"><strong>{{request.quantity}} {{row.context.unit}}</strong> · {{request.day}}<span>申请单 {{request.id}}</span></li>
      </ul>
      <template v-else-if="active">
        <p v-if="active.key==='received_quantity'?!Number(row.received_quantity):!row.issue_count" class="cutting-muted">
          {{active.key==='received_quantity'?'截至所选日期暂无有效签收。':'截至所选日期暂无仓库实发。'}}
        </p>
        <ul v-else class="cutting-inventory-trace-list">
          <template v-for="request in row.requests" :key="request.id">
            <li v-for="issue in active.key==='received_quantity'?request.issues.filter(item=>item.receipts.length):request.issues" :key="issue.id">
              <div v-if="active.key==='returnable_quantity'" class="cutting-inventory-trace-quantity"><strong>{{issue.returnable_quantity}} {{row.context.unit}}</strong><span v-if="issue.return_reason">{{issue.return_reason}}</span></div>
              <div v-else-if="active.key==='issued_quantity'"><strong>{{issue.quantity}} {{row.context.unit}}</strong> · {{issue.day}}</div>
              <span>实发单 {{issue.id}}</span>
              <span>原批次 {{issue.batch_id}}<template v-if="issue.lot||issue.roll_no||issue.location"> · {{batchIdentity(issue.lot,issue.roll_no,issue.location)}}</template></span>
              <ul v-if="active.key==='received_quantity'" class="cutting-inventory-trace-receipts">
                <li v-for="receipt in issue.receipts" :key="receipt.id"><strong>{{receipt.quantity}} {{row.context.unit}}</strong> · {{receipt.day}}<span>签收单 {{receipt.id}}</span></li>
              </ul>
              <Button size="sm" variant="outline" @click="emit('open',row.line_id,issue.id)">查看原实发明细</Button>
            </li>
          </template>
        </ul>
      </template>
    </div>
  </CuttingVisualCard>
</template>
