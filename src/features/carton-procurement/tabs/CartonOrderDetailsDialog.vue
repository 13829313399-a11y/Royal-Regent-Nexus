<script setup lang="ts">
import { quantityRuleLabel } from '@/features/carton-procurement/paperQuantity'
import { mainDocument } from '@/api/cartonQuickAssets'
import CartonOrderDetailContent from '@/components/CartonOrderDetailContent.vue'
import CartonOrderDetailDialog from '@/components/CartonOrderDetailDialog.vue'
import CartonScheduleComparison from '@/components/CartonScheduleComparison.vue'
import CartonOrderScheduleHistory from '@/components/CartonOrderScheduleHistory.vue'
import { Button } from '@/components/ui/button'
import CartonQuickAssetLibrary from '@/components/CartonQuickAssetLibrary.vue'
import type { OrderDetailsDialogModel } from '@/views/CartonProcurementView.vue'

const props = defineProps<{ model: OrderDetailsDialogModel }>()
const {
  orderDetailRow, orderDetailPinned, orderDetailRecord, closeOrderDetails, apiConnected,
  openOrderDetailPurchaseOrder, canIssuePurchaseOrders, saveOrderSupplement, supplementCode,
  orderCustomers, supplementContract, supplementItem, supplementReason, supplementBusy,
  canSaveSupplement, specialKindLabels, customerPoForOrder, detailMissingValue, formatNumber,
  formatMonthDay, orderDetailSourceLine, formatUnitsPerCarton, orderDetailRequiredQuantity,
  orderDetailReceivedQuantity, orderDetailRemainingQuantity, orderDetailProgress,
  orderDetailPaperWeights, selectedFactoryId, canReadRegularCarton, specialViewerKey,
  openScheduleSource, orderDetailScheduleId, detailScheduleDifference, detailScheduleRetry,
  supplierAcceptanceTone, supplierAcceptance, supplierAcceptanceDescription,
} = props.model
</script>

<template>
  <CartonOrderDetailDialog v-if="orderDetailRow" data-testid="order-detail-overlay" order-actions :pinned="orderDetailPinned" :title="'订单明细 — ' + (orderDetailRecord?.order_kind && orderDetailRecord.order_kind !== 'REGULAR' && !orderDetailRecord.contract_no && !orderDetailRecord.item_no ? orderDetailRow.id : orderDetailRow.contractNo + ' / ' + orderDetailRow.itemNo)" @close="closeOrderDetails">
    <form v-if="orderDetailPinned && orderDetailRecord?.order_kind && orderDetailRecord.order_kind !== 'REGULAR' && (!orderDetailRecord.customer_code || !orderDetailRecord.contract_no || !orderDetailRecord.item_no) && orderDetailRecord.status === 'PENDING_SUPPLIER' && canIssuePurchaseOrders" class="flex flex-wrap items-end gap-3 border-b p-4 text-sm" @submit.prevent="saveOrderSupplement">
      <label v-if="!orderDetailRecord.customer_code">补录客户<select v-model="supplementCode" class="ml-2 rounded border p-2"><option value="">选择客户</option><option v-for="customer in orderCustomers" :key="customer.customer_code" :value="customer.customer_code">{{ customer.customer_name }}</option></select></label>
      <label v-if="!orderDetailRecord.contract_no">补录合同号<input v-model="supplementContract" aria-label="补录合同号" maxlength="128" class="ml-2 rounded border p-2"></label>
      <label v-if="!orderDetailRecord.item_no">补录货号<input v-model="supplementItem" aria-label="补录货号" maxlength="128" class="ml-2 rounded border p-2"></label>
      <label>补录原因<input v-model="supplementReason" aria-label="补录原因" required minlength="4" maxlength="500" class="ml-2 rounded border p-2"></label>
      <button type="submit" :disabled="!apiConnected || supplementBusy || !canSaveSupplement" class="rounded border px-3 py-2">保存补录资料</button>
    </form>
        <CartonOrderDetailContent :order="orderDetailRecord ?? undefined" :fields="[{ label: '客户', value: orderDetailRow.customer }, { label: '订单类型', value: specialKindLabels[orderDetailRecord?.order_kind || ''] || '正单' }, { label: '订单单号', value: orderDetailRow.id }, { label: '客户 PO', value: customerPoForOrder(orderDetailRow.id) || '未填写' }, { label: '产品名称', value: orderDetailRecord?.product_name || detailMissingValue }, { label: '产品订单数量', value: orderDetailRow.orderQuantity == null ? detailMissingValue : formatNumber(orderDetailRow.orderQuantity) }, { label: '状态', value: orderDetailRow.status }, { label: '下单日期', value: formatMonthDay(orderDetailRow.orderDate) }, { label: '客户要求交期', value: formatMonthDay(orderDetailRow.customerDueDate) || detailMissingValue }, { label: '计划交期', value: formatMonthDay(orderDetailRow.dueDate) }, { label: '备注', value: orderDetailRow.note || (detailMissingValue === '未填写' ? detailMissingValue : '—') }]" :rows="orderDetailRow.materials.map(material => ({ id: material.id, label: material.packagingType, quality: material.paperQuality, specification: material.specification, unit: material.unit, rule: orderDetailSourceLine(material)?.quantity_rule?.mode === 'PER_CARTON' ? quantityRuleLabel(orderDetailSourceLine(material)!) : material.unitsPerCarton == null ? detailMissingValue : formatUnitsPerCarton(material.unitsPerCarton), required: orderDetailRequiredQuantity(material), received: orderDetailReceivedQuantity(material), remaining: orderDetailRemainingQuantity(material), inTransit: orderDetailSourceLine(material)?.in_transit_quantity == null ? undefined : Number(orderDetailSourceLine(material)?.in_transit_quantity), progress: orderDetailProgress(material), note: orderDetailPaperWeights(material.id), processNote: orderDetailSourceLine(material)?.process_note }))">
  <template #status>

        <p v-if="orderDetailRecord && (orderDetailRecord.net_weight_kg != null || orderDetailRecord.gross_weight_kg != null)" class="px-5 py-2 text-xs text-slate-600">历史整单每箱净重：{{ orderDetailRecord.net_weight_kg ?? '未记录' }} kg · 毛重：{{ orderDetailRecord.gross_weight_kg ?? '未记录' }} kg</p>

        <section v-if="orderDetailScheduleId" aria-label="订单排期差异" class="rounded-xl border border-slate-200 px-4 py-3 text-xs">
          <CartonScheduleComparison v-if="detailScheduleDifference.comparison" :comparison="detailScheduleDifference.comparison" :order="orderDetailRecord" />
          <h3 v-else class="font-semibold text-slate-700">排期差异</h3>
          <p v-if="detailScheduleDifference.loading" role="status" class="mt-1 text-slate-600">正在读取本单排期差异…</p>
          <div v-else-if="detailScheduleDifference.error" class="mt-1 text-amber-800">
            <p role="alert">排期差异暂未载入：{{ detailScheduleDifference.error }}</p>
            <button type="button" class="mt-1 font-semibold text-teal-800 underline" @click="detailScheduleRetry++">重试加载排期差异</button>
          </div>
          <p v-else-if="detailScheduleDifference.label" class="mt-1 break-words text-amber-800">{{ detailScheduleDifference.label }}</p>
          <p v-else-if="!detailScheduleDifference.comparison" class="mt-1 text-slate-600">未发现与排期有差异。</p>
        </section>

        <CartonOrderScheduleHistory v-if="orderDetailPinned && orderDetailRecord && (orderDetailRecord.order_kind ?? 'REGULAR') === 'REGULAR' && orderDetailRecord.factory_id === selectedFactoryId && apiConnected && canReadRegularCarton"
          :key="specialViewerKey" :factory-id="selectedFactoryId" :order-no="orderDetailRecord.order_no" @source="openScheduleSource" />
        <details v-if="orderDetailPinned && orderDetailRecord" class="rounded-xl border p-3 text-xs"><summary class="cursor-pointer font-semibold">本单箱唛资料</summary><CartonQuickAssetLibrary :factory-id="selectedFactoryId" audience="warehouse" :document-context="mainDocument(orderDetailRecord)" :read-only="!apiConnected" /></details>

        <section aria-label="订单供应商接单信息" class="rounded-xl border border-slate-200 bg-slate-50 px-4 py-3 text-[12px]">
          <div class="flex flex-wrap items-center gap-2"><span class="font-semibold text-slate-600">供应商接单</span><span class="inline-flex rounded-full px-2 py-0.5 text-[11px] font-bold ring-1 ring-inset" :class="supplierAcceptanceTone(orderDetailRow.id)">{{ supplierAcceptance(orderDetailRow.id)?.label || '接单状态待同步' }}</span></div><p v-for="difference in supplierAcceptance(orderDetailRow.id)?.delivery_differences || []" :key="difference.order_line_id" class="mt-2 font-semibold text-amber-700">{{ difference.packaging_type }}：我方计划 {{ difference.planned_date }}，供应商承诺 {{ difference.promised_date }}，{{ difference.difference_days > 0 ? '延后' : '提前' }} {{ Math.abs(difference.difference_days) }} 天，请核对。</p>
          <p class="mt-2 break-words text-slate-500">{{ supplierAcceptanceDescription(orderDetailRow.id) }}</p>
        </section>

        </template>
  </CartonOrderDetailContent>
    <template #footer><Button type="button" :disabled="!apiConnected" @click="openOrderDetailPurchaseOrder">查看采购单</Button></template>
  </CartonOrderDetailDialog>
</template>
