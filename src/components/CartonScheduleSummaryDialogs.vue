<script setup lang="ts">
import { ref, watch } from 'vue'
import { DialogRoot, DialogContent, DialogTitle, DialogDescription, DialogOverlay, DialogClose } from 'reka-ui'
import { schedulePointKey, type ScheduleSummaryRow } from '@/features/carton-procurement/scheduleSummary'
import type { CartonScheduleSummaryActions } from '@/features/carton-procurement/useCartonScheduleSummaryActions'
import { CARTON_REASON_PRESETS } from '@/features/carton-procurement/reasonPresets'
import CartonInspectionReviewDialog, { type CartonReviewDialogRow } from './CartonInspectionReviewDialog.vue'
import CartonOrderDetailDialog from './CartonOrderDetailDialog.vue'
import CartonReasonQuickPicks from './CartonReasonQuickPicks.vue'

const props = defineProps<{
  factoryId: string
  actions: CartonScheduleSummaryActions
  reviewRows: CartonReviewDialogRow[]
  manualRows: ScheduleSummaryRow[]
  candidateRow: ScheduleSummaryRow | null
}>()
const reason = ref('')
watch(() => props.manualRows, () => { reason.value = '' })
</script>

<template>
  <CartonInspectionReviewDialog v-if="reviewRows.length" :factory-id="factoryId" :rows="reviewRows"
    @close="actions.closeDialog" @done="actions.finishReview" />
  <DialogRoot :open="manualRows.length > 0" @update:open="open => { if (!open && !actions.busy.value) actions.closeDialog() }">
    <DialogOverlay class="fixed inset-0 z-[70] bg-slate-950/40" />
    <DialogContent class="fixed left-1/2 top-1/2 z-[71] max-h-[90vh] w-[calc(100%-2rem)] max-w-xl -translate-x-1/2 -translate-y-1/2 overflow-auto rounded-2xl bg-white p-6 shadow-xl" @interact-outside.prevent @escape-key-down="event => { if (actions.busy.value) event.preventDefault() }">
      <DialogTitle class="text-base font-bold text-slate-950">复核已下单需求</DialogTitle>
      <DialogDescription class="mt-2 text-sm leading-6 text-slate-600">排期与原下单依据不同，或旧依据尚未核实。请核对原采购记录及供应商，再确认当前需求已下单或改为待下单。</DialogDescription>
      <div class="my-4 max-h-52 space-y-2 overflow-auto">
        <div v-for="row in manualRows" :key="schedulePointKey(row)" class="rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900"><b>{{ row.contract_no }} · {{ row.item_no }}</b><p v-for="change in row.changes" :key="change.field" class="mt-1 break-words">{{ change.field }}：{{ change.before || '未填' }} → {{ change.after || '未填' }}</p></div>
      </div>
      <div class="space-y-1.5">
        <label class="block text-xs font-semibold text-slate-700">核对理由（选填）</label>
        <CartonReasonQuickPicks v-model="reason" :options="CARTON_REASON_PRESETS.scheduleMark" :disabled="actions.busy.value" />
        <textarea v-model="reason" aria-label="排期下单复核理由" maxlength="500" rows="3" :disabled="actions.busy.value" placeholder="可点选上方常见理由，或自行补充说明（选填）" class="block w-full rounded-lg border border-slate-200 p-3 text-xs font-normal" />
      </div>
      <p v-if="actions.dialogError.value" role="alert" class="mt-2 text-xs text-amber-800">{{ actions.dialogError.value }}</p>
      <div class="mt-4 flex flex-wrap justify-end gap-2">
        <DialogClose as-child><button type="button" :disabled="actions.busy.value" class="h-9 rounded-lg border px-3 text-xs">返回核对</button></DialogClose>
        <button type="button" aria-label="复核后改为待下单" :disabled="actions.busy.value" class="h-9 rounded-lg border px-3 text-xs disabled:opacity-40" @click="actions.submitManualMark(false, reason)">改为待下单</button>
        <button type="button" aria-label="确认复核排期已下单" :disabled="actions.busy.value" class="h-9 rounded-lg bg-teal-700 px-3 text-xs font-bold text-white disabled:opacity-40" @click="actions.submitManualMark(true, reason)">确认当前需求已下单</button>
      </div>
    </DialogContent>
  </DialogRoot>
  <CartonOrderDetailDialog v-if="candidateRow" narrow :busy="actions.busy.value" title="核对候选订单"
    description="请核对客户 PO、产品数量与原排期。" close-label="关闭候选订单" @close="actions.closeDialog">
    <p class="rounded-lg bg-slate-50 px-3 py-2 text-xs text-slate-700">
      <strong>{{ candidateRow.contract_no }} · {{ candidateRow.item_no }}</strong><br>
      原排期 PO {{ candidateRow.customer_po || '未填' }} · SO {{ candidateRow.source_reference || '未填' }}
      · 数量 {{ candidateRow.quantity ?? '未填' }} · 装箱 {{ candidateRow.carton_rule || '未填' }}
    </p>
    <ul v-if="candidateRow.candidate_orders?.length" class="divide-y divide-slate-200 text-xs">
      <li v-for="order in candidateRow.candidate_orders" :key="order.id" class="space-y-1 py-2">
        <strong>{{ order.order_no }}</strong>
        <p>客户 PO {{ order.customer_po || '未填' }} · 产品数量 {{ order.product_order_quantity ?? '未填' }}</p>
        <p>{{ order.contract_no }} · {{ order.item_no }} · 客户交期 {{ order.customer_due_date || '未填' }}</p>
        <button type="button" class="font-semibold text-teal-800 underline disabled:opacity-50" :disabled="actions.busy.value"
          :aria-label="`查看候选订单 ${order.order_no} 明细`" @click="actions.selectCandidate(order)">查看订单明细</button>
      </li>
    </ul>
    <p v-else class="text-sm text-slate-600">当前排期资料不足，暂时无法定位候选订单，请核实原始 PO 或 SO。</p>
    <p v-if="actions.dialogError.value" role="alert" class="text-xs text-amber-800">{{ actions.dialogError.value }}</p>
  </CartonOrderDetailDialog>
</template>
