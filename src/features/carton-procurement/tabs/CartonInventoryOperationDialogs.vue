<script setup lang="ts">
import { moneyLabel, estimateMoney, unitCostLabel } from '@/lib/cartonInventoryMoney'
import CartonLocationPicker from '@/components/CartonLocationPicker.vue'
import { CheckCircle2, X } from '@lucide/vue'
import { DialogRoot, DialogOverlay, DialogContent, DialogTitle, DialogDescription, DialogClose } from 'reka-ui'
import type { InventoryOperationDialogsModel } from '@/views/CartonProcurementView.vue'

const props = defineProps<{ model: InventoryOperationDialogsModel }>()
const {
  showInventoryRelocation, relocationBusy, restoreInventoryFocus, relocationTarget,
  submitInventoryRelocation, formatNumber, relocationLocation, inventoryLocations,
  selectedFactoryId, refreshLocations, relocationQuantity, relocationNote, relocationFeedback,
  apiConnected, authStore, showInventoryOperation, setInventoryDialogOpen, mobileIssueEditor,
  focusMobileIssue, inventoryBulkMode, submitBulkInventoryOutbound, submitInventoryOperation,
  inventoryOperationBusy, selectedInventoryBalances, inventoryBulkQuantities,
  mobileIssueRequested, bulkWorkshops, workshops, bulkOutboundRemaining,
  removeMobileIssuePosition, inventoryTargetId, selectInventoryTarget,
  operableInventoryBalances, customerPoForLine, inventoryOperationQuantity,
  selectedInventoryBalance, inventoryOperationDocumentNo, outboundMoneySummary, outboundKind,
  inventoryReturnDate, returnSuppliers, returnDocuments, businessTodayIso, outboundWorkshop, outboundKinds,
  inventoryOperationReason, inventoryOutboundReasons, inventoryOperationFeedback,
  selectedInventoryTargetIds,
} = props.model
</script>

<template>
  <DialogRoot :open="showInventoryRelocation" @update:open="(open) => { if (!relocationBusy) showInventoryRelocation = open }">
    <DialogOverlay class="fixed inset-0 z-[70] bg-slate-950/40 backdrop-blur-sm" />
    <DialogContent class="fixed left-1/2 top-1/2 z-[71] max-h-[90vh] w-[calc(100%-2rem)] max-w-xl -translate-x-1/2 -translate-y-1/2 overflow-auto rounded-2xl bg-white p-6 shadow-2xl" @interact-outside.prevent @escape-key-down="(event) => { if (relocationBusy) event.preventDefault() }" @close-auto-focus="restoreInventoryFocus">
      <div class="flex items-start justify-between gap-4">
        <div><DialogTitle class="text-lg font-bold text-slate-950">库存调仓</DialogTitle><DialogDescription class="mt-1 text-sm text-slate-500">将部分或全部库存移至另一仓位，总库存保持不变。</DialogDescription></div>
        <DialogClose :disabled="relocationBusy" aria-label="关闭调仓" class="rounded-lg p-1 text-slate-500 hover:bg-slate-100 disabled:opacity-40"><X class="size-5" /></DialogClose>
      </div>
      <form v-if="relocationTarget" class="mt-5 space-y-5" @submit.prevent="submitInventoryRelocation">
        <div class="rounded-xl border border-slate-200 bg-slate-50 p-4">
          <div class="flex items-start justify-between gap-3"><div><p class="font-bold text-slate-950">{{ relocationTarget.customer }} · {{ relocationTarget.itemNo }}</p><p class="mt-1 text-xs text-slate-500">合同号 {{ relocationTarget.poNumber || '—' }}</p></div><span class="whitespace-nowrap text-lg font-bold text-teal-700">{{ formatNumber(relocationTarget.balance) }} <span class="text-xs font-medium">{{ relocationTarget.unit }}</span></span></div>
          <p class="mt-3 text-sm text-slate-600">{{ relocationTarget.packagingType }} · {{ relocationTarget.paperQuality }} · {{ relocationTarget.specification }}</p>
        </div>
        <div class="grid gap-3 sm:grid-cols-2">
          <div><span class="block text-xs font-semibold text-slate-500">当前仓位</span><div class="mt-2 flex h-9 items-center rounded-lg bg-slate-100 px-3 font-semibold text-slate-600">{{ relocationTarget.location || '未设置仓位' }}</div></div>
          <label><span class="block text-xs font-semibold text-teal-700">目标仓位 *</span><CartonLocationPicker class="mt-2" v-model="relocationLocation" :locations="inventoryLocations" :factory-id="selectedFactoryId" :disabled="relocationBusy" @created="refreshLocations" /></label><label class="block space-y-2 text-sm sm:col-span-2">调仓数量<input v-model.number="relocationQuantity" :disabled="relocationBusy" type="number" min="0.0001" step="0.0001" :max="relocationTarget?.balance" aria-label="调仓数量" class="h-10 w-full rounded-lg border px-3"><span v-if="relocationQuantity > 0 && relocationQuantity <= relocationTarget.balance" class="block text-xs text-teal-700">调后本仓剩余 {{ formatNumber(relocationTarget.balance - relocationQuantity) }} {{ relocationTarget.unit }}；目标仓位增加 {{ formatNumber(relocationQuantity) }} {{ relocationTarget.unit }}。</span></label>
        </div>
        <label class="block"><span class="text-xs font-semibold text-slate-600">调仓备注 <span class="font-normal text-slate-400">（选填）</span></span><textarea v-model="relocationNote" :disabled="relocationBusy" aria-label="调仓备注" maxlength="2000" rows="2" placeholder="例如 库位整理，移至靠近出货区" class="mt-2 w-full resize-none rounded-lg border border-slate-200 px-3 py-2 text-sm outline-none focus:border-teal-500" /></label>
        <p class="text-xs leading-5 text-slate-500">来源仓位扣减、目标仓位增加；不计入入库或领用数量。历史收发保留原仓位，调仓详情可在订单流水和操作日志中查看。</p>
        <p v-if="relocationFeedback" role="alert" class="rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-800">{{ relocationFeedback }}</p>
        <div class="flex justify-end gap-3 border-t border-slate-100 pt-4"><DialogClose :disabled="relocationBusy" class="h-10 rounded-lg border border-slate-200 px-4 text-sm font-semibold text-slate-600 disabled:opacity-40">取消</DialogClose><button type="submit" :disabled="!apiConnected || relocationBusy || !authStore.can('carton_procurement:inventory_write')" class="h-10 rounded-lg bg-teal-700 px-5 text-sm font-bold text-white hover:bg-teal-800 disabled:opacity-40">{{ relocationBusy ? '正在调仓…' : '确认调仓' }}</button></div>
      </form>
    </DialogContent>
  </DialogRoot>

  <DialogRoot :open="showInventoryOperation" @update:open="setInventoryDialogOpen">
    <DialogOverlay class="fixed inset-0 z-[70] bg-slate-950/40 backdrop-blur-sm" />
    <DialogContent tabindex="-1" class="fixed z-[71] bg-white shadow-2xl" :class="mobileIssueEditor ? 'carton-phone-dialog carton-phone-issue inset-0 mx-auto flex w-full max-w-xl flex-col' : 'left-1/2 top-1/2 max-h-[90vh] w-[calc(100%-2rem)] max-w-5xl -translate-x-1/2 -translate-y-1/2 overflow-auto rounded-2xl p-4 sm:p-6'" @interact-outside.prevent @open-auto-focus="focusMobileIssue" @close-auto-focus="restoreInventoryFocus">

      <form :class="mobileIssueEditor ? 'flex min-h-0 flex-1 flex-col' : 'space-y-5'" :novalidate="mobileIssueEditor" @submit.prevent="inventoryBulkMode ? submitBulkInventoryOutbound() : submitInventoryOperation()">
        <div class="flex items-start justify-between gap-4 border-b border-slate-200" :class="mobileIssueEditor ? 'shrink-0 px-4 py-2' : 'pb-4'">
          <div>
            <DialogTitle class="text-lg font-bold text-slate-950">{{ mobileIssueEditor ? '登记车间发料' : inventoryBulkMode ? '批量出库' : '登记出库' }}</DialogTitle>
            <DialogDescription class="mt-1 text-sm text-slate-500">{{ inventoryBulkMode ? '逐条填写本次出库数量，核对出库后结存，再确认提交。' : '核对库存、数量和来源单据后确认；每次操作都会保留流水。' }}</DialogDescription>
          </div>
          <DialogClose :disabled="inventoryOperationBusy" aria-label="关闭库存作业" class="rounded-lg text-slate-500 hover:bg-slate-100 disabled:opacity-40" :class="mobileIssueEditor ? 'grid size-11 shrink-0 place-items-center border' : 'p-1'"><X class="size-5" /></DialogClose>
        </div>
        <div :class="mobileIssueEditor ? 'carton-phone-receipt-body flex flex-1 flex-col gap-4 p-4' : 'contents'">
        <div v-if="inventoryBulkMode" class="rounded-lg border border-slate-200 carton-table-wrap" :class="mobileIssueEditor ? 'carton-phone-issue-rows' : 'mt-4 max-h-[45vh] overflow-auto'">
          <table class="w-full min-w-[760px] text-left text-xs carton-table-fit">
            <thead class="sticky top-0 bg-slate-50 text-slate-500"><tr><th class="px-3 py-3">客户 / 合同</th><th class="px-3 py-3">货号 / 纸品</th><th class="px-3 py-3">仓位</th><th class="px-3 py-3 text-right">当前结存</th><th class="px-3 py-3 text-right">本次出库 *</th><th class="px-3 py-3 text-right">出库后结存</th><th class="px-3 py-3 text-right">预估成本金额</th></tr></thead>
            <tbody class="divide-y divide-slate-100"><tr v-for="row in selectedInventoryBalances" :key="row.id">
              <td data-label="客户 / 合同" class="px-3 py-3"><div class="font-semibold">{{ row.customer }}</div><div class="mt-1 font-mono text-slate-500">{{ row.poNumber || '无合同' }}</div></td>
              <td data-label="货号 / 纸品" class="px-3 py-3"><div class="font-mono font-semibold">{{ row.itemNo }}</div><div class="mt-1 text-slate-500">{{ row.packagingType }} · {{ row.paperQuality }} · {{ row.specification }}</div></td>
              <td data-label="仓位" class="px-3 py-3">{{ row.location || '未设置' }}</td><td data-label="当前结存" class="whitespace-nowrap px-3 py-3 text-right">{{ formatNumber(row.balance) }} {{ row.unit }}</td>
              <td data-label="本次出库 *" class="px-3 py-3">
                <div class="flex items-center gap-2">
                  <input v-model="inventoryBulkQuantities[row.id]" :aria-label="`本次出库数量 ${row.id}`" type="number" inputmode="decimal" step="0.0001" min="0.0001" :max="row.balance" :disabled="inventoryOperationBusy" required class="h-10 w-28 min-w-0 rounded-lg border border-teal-200 bg-white px-3 text-right font-semibold outline-none focus:border-teal-500">
                  <button type="button" :disabled="inventoryOperationBusy" class="min-h-11 shrink-0 rounded-lg border px-2 text-xs font-semibold text-teal-800" @click="inventoryBulkQuantities[row.id] = String(row.balance)">全发</button>
                </div>
                <div v-if="mobileIssueEditor && mobileIssueRequested[row.id]" class="mt-1 flex flex-wrap items-center gap-2 text-xs text-slate-700">
                  <span>纸单领料数参考 {{ mobileIssueRequested[row.id] }}，请核对单位</span>
                  <button v-if="Number(mobileIssueRequested[row.id]) <= row.balance" type="button" :disabled="inventoryOperationBusy" class="min-h-11 rounded-lg border px-2 font-semibold text-teal-800" @click="inventoryBulkQuantities[row.id] = mobileIssueRequested[row.id] || ''">单位一致，带入</button>
                </div>
                <select v-model="bulkWorkshops[row.id]" :aria-label="`本行领用车间 ${row.id}`" class="mt-1 h-8 w-full rounded border text-xs"><option :value="undefined">沿用统一车间</option><option v-for="place in workshops" :key="place.id" :value="place.id">{{ place.code }}</option></select>
              </td>
              <td data-label="出库后结存" class="whitespace-nowrap px-3 py-3 text-right font-semibold text-teal-700">{{ bulkOutboundRemaining(row) }}</td><td data-label="预估成本金额" class="whitespace-nowrap px-3 py-3 text-right">{{ moneyLabel(estimateMoney(row.money, inventoryBulkQuantities[row.id] || '')) }}</td>
              <td v-if="mobileIssueEditor" class="px-3 py-2"><button type="button" :disabled="inventoryOperationBusy" class="min-h-11 rounded-lg border px-3 text-xs font-semibold text-slate-700" :aria-label="`移除 ${row.itemNo} ${row.location}`" @click="removeMobileIssuePosition(row.id)">移除</button></td>
            </tr></tbody>
          </table>
        </div>
        <div class="grid gap-4 sm:grid-cols-3" :class="{ 'order-first': mobileIssueEditor }">
          <label v-if="!inventoryBulkMode" class="min-w-0 space-y-1.5 sm:col-span-3"><span class="block text-xs font-bold text-slate-600">库存记录 *</span><select v-model="inventoryTargetId" aria-label="库存作业记录" class="h-10 w-full rounded-lg border border-slate-200 bg-white px-3 outline-none focus:border-teal-500" @change="selectInventoryTarget(inventoryTargetId)"><option value="">请选择客户、合同、货号和纸品</option><option v-for="row in operableInventoryBalances" :key="row.id" :value="row.id">{{ row.customer }} · {{ row.poNumber || '无合同' }} · {{ customerPoForLine(row.orderLineId || '') ? '客户 PO ' + customerPoForLine(row.orderLineId || '') + ' · ' : '' }}{{ row.itemNo }} · {{ row.packagingType }} {{ row.paperQuality }} · {{ row.location || '待核仓位' }} · 结存 {{ row.balance }}</option></select></label>
          <div v-if="!inventoryBulkMode" class="min-w-0 space-y-1.5">
            <label for="carton-outbound-quantity" class="block text-xs font-bold text-slate-600">出库数量 *</label>
            <div class="flex items-center gap-2">
              <input id="carton-outbound-quantity" v-model.number="inventoryOperationQuantity" aria-label="库存作业数量" type="number" inputmode="decimal" step="0.0001" min="0.0001" :max="selectedInventoryBalance?.balance" :disabled="inventoryOperationBusy" placeholder="大于 0" class="h-10 w-full min-w-0 rounded-lg border border-slate-200 px-3 text-right font-semibold outline-none focus:border-teal-500">
              <button type="button" :disabled="inventoryOperationBusy || !selectedInventoryBalance" class="h-10 shrink-0 rounded-lg border px-2 text-xs font-semibold text-teal-800" @click="selectedInventoryBalance && (inventoryOperationQuantity = selectedInventoryBalance.balance)">全发</button>
            </div>
          </div>
          <label class="min-w-0 space-y-1.5"><span class="block text-xs font-bold text-slate-600">来源单据号 *</span><input v-model="inventoryOperationDocumentNo" aria-label="库存作业单据号" placeholder="例如 OUT-260811-001" class="h-10 w-full rounded-lg border border-slate-200 px-3 font-mono outline-none focus:border-teal-500"></label>
          <label v-if="!inventoryBulkMode" class="min-w-0 space-y-1.5"><span class="block text-xs font-bold text-slate-600">仓位</span><input :value="selectedInventoryBalance?.location" aria-label="库存作业仓位" readonly class="h-10 w-full rounded-lg border border-slate-200 bg-slate-50 px-3"></label>
        </div>
        <div class="rounded-lg border border-teal-100 bg-teal-50/50 px-4 py-3 text-sm" aria-label="出库预估成本">
          <div class="flex flex-wrap items-center gap-x-4 gap-y-1"><span class="font-semibold">预估成本金额</span><b v-for="amount in outboundMoneySummary.amounts" :key="amount" class="text-teal-800">{{ amount }}</b><span v-if="outboundMoneySummary.pending" class="text-amber-700">{{ inventoryBulkMode ? `${outboundMoneySummary.pending} 条暂无法计价` : moneyLabel(estimateMoney(selectedInventoryBalance?.money, inventoryOperationQuantity)) }}</span></div>
          <p class="mt-1 text-xs text-slate-500"><span v-if="!inventoryBulkMode && unitCostLabel(selectedInventoryBalance?.money)">单位成本 {{ unitCostLabel(selectedInventoryBalance?.money) }} / {{ selectedInventoryBalance?.unit }}；</span>按当前移动平均成本预估，实际以提交后流水为准。缺价可正常出库，金额待核价后计算。</p>
        </div>
        <div class="grid gap-4 sm:grid-cols-2" :class="{ 'order-first': mobileIssueEditor }">
          <template v-if="outboundKind === 'RETURN'">
            <div v-for="row in (inventoryBulkMode ? selectedInventoryBalances : selectedInventoryBalance ? [selectedInventoryBalance] : []).filter(item => !item.orderLineId)" :key="row.id" class="space-y-2 sm:col-span-2">
              <p class="text-xs text-slate-600">{{ row.itemNo }} · {{ row.location }}。期初已留存完整凭证时可直接退货；需要补证时，请先查旧备份。</p>
              <div class="grid gap-2 sm:grid-cols-2">
                <label class="text-xs">原供应商<input v-model="returnSuppliers[row.id]" :disabled="inventoryOperationBusy" maxlength="255" class="mt-1 h-9 w-full rounded-lg border px-2"></label>
                <label class="text-xs">原凭证号<input v-model="returnDocuments[row.id]" :disabled="inventoryOperationBusy" maxlength="128" class="mt-1 h-9 w-full rounded-lg border px-2"></label>
              </div>
            </div>
          </template>
          <label v-if="outboundKind === 'RETURN'" class="min-w-0 space-y-1.5 sm:col-span-2"><span class="block text-xs font-bold text-slate-600">实际退货交接日期 *</span><input v-model="inventoryReturnDate" aria-label="出库实际退货日期" type="date" required :max="businessTodayIso()" class="h-10 w-full rounded-lg border border-slate-200 px-3"><span class="block text-xs text-slate-500">供应商月结按此日期归月；库存按本次录入时间记账，成本不代表供应商退款价。</span></label>
          <label class="min-w-0 space-y-1.5"><span class="block text-xs font-bold text-slate-600">领用车间（非车间用途可不选）</span><select v-model="outboundWorkshop" aria-label="领用车间" class="h-10 w-full rounded-lg border px-3"><option value="">未指定／其他去向</option><option v-for="place in workshops" :key="place.id" :value="place.id">{{ place.code }}</option></select></label><label class="min-w-0 space-y-1.5"><span class="block text-xs font-bold text-slate-600">出库用途 *</span><select v-model="outboundKind" aria-label="出库用途" class="h-10 w-full rounded-lg border border-slate-200 px-3"><option v-for="kind in outboundKinds" :key="kind.id" :value="kind.id">{{ kind.label }}</option></select><span class="text-[10px] text-slate-500">调仓请使用调仓按钮；仅正常领用／发货计入领用状态。</span></label><label class="min-w-0 space-y-1.5 sm:col-span-2">
            <span class="block text-xs font-bold text-slate-600">出库原因 *</span>
            <select v-if="outboundKind !== 'OTHER'" v-model="inventoryOperationReason" aria-label="库存作业原因" class="h-10 w-full rounded-lg border border-slate-200 bg-white px-3 outline-none focus:border-teal-500">
              <option v-for="reason in inventoryOutboundReasons" :key="reason" :value="reason">{{ reason }}</option>
            </select>
            <input v-else v-model="inventoryOperationReason" aria-label="库存作业原因" placeholder="请说明具体出库用途" class="h-10 w-full rounded-lg border border-slate-200 px-3 outline-none focus:border-teal-500">
          </label>
        </div>
        </div>
        <footer :class="mobileIssueEditor ? 'carton-phone-footer shrink-0 space-y-2 border-t border-slate-200 px-4 pt-3' : 'space-y-3'">
          <p v-if="mobileIssueEditor && inventoryOperationFeedback" role="alert" class="text-sm text-red-700">{{ inventoryOperationFeedback }}</p>
          <div class="flex justify-end gap-3" :class="mobileIssueEditor ? '' : 'border-t border-slate-200 pt-4'">
            <DialogClose :disabled="inventoryOperationBusy" class="h-10 rounded-lg border border-slate-200 px-5 text-sm text-slate-600">取消</DialogClose>
          <button type="submit" :disabled="!apiConnected || inventoryOperationBusy" class="inline-flex items-center justify-center gap-2 rounded-lg bg-teal-700 px-5 font-bold text-white disabled:cursor-not-allowed disabled:opacity-50" :class="mobileIssueEditor ? 'min-h-12 flex-1 text-base' : 'h-10 text-[12px]'"><CheckCircle2 class="size-4" />{{ inventoryOperationBusy ? '正在登记…' : mobileIssueEditor ? `确认发料（${selectedInventoryTargetIds.length} 项）` : inventoryBulkMode ? '确认批量出库' : '确认出库' }}</button>
          </div>

          <div v-if="!mobileIssueEditor && inventoryOperationFeedback" role="status" class="mt-3 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-[11px] font-semibold text-slate-700">{{ inventoryOperationFeedback }}</div>
        </footer>
      </form>
    </DialogContent>
  </DialogRoot>
</template>
