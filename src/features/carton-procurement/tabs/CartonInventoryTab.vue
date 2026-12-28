<script setup lang="ts">
import { shallowRef, watch } from 'vue'
import CartonWorkshopReturnDialog from '@/components/CartonWorkshopReturnDialog.vue'
import type { InventoryMovementViewRow } from '../useCartonInventoryWorkspace'
import { unitCostLabel, moneyLabel } from '@/lib/cartonInventoryMoney'
import CartonFilterBar from '@/components/CartonFilterBar.vue'
import CartonOpeningInventoryImport from '@/components/CartonOpeningInventoryImport.vue'
import { Boxes, PackageCheck } from '@lucide/vue'
import DateRangeFilter from '@/components/DateRangeFilter.vue'
import CartonStocktakeWorkspace from '@/components/CartonStocktakeWorkspace.vue'
import CartonSelectionSummary from '@/components/CartonSelectionSummary.vue'
import CartonInventoryProgress from '@/components/CartonInventoryProgress.vue'
import type { InventoryTabModel } from '@/views/CartonProcurementView.vue'

const props = defineProps<{ model: InventoryTabModel }>()
const {
  stocktakePrefill, countSelectedInventory,
  showStocktake, activeTab, stocktakeSearch, selectedFactoryId, stocktakeSourceId,
  specialViewerKey, apiConnected, selectedInventoryBalances, refreshInventoryLedger,
  showInventoryImport, currentOrderDraftContext, canWriteCartonInventory, customerRecords,
  inventoryLocations, openingInventoryImported, openPriceCorrection, showInventoryMoney,
  inventoryReadPending, pageReadErrors, localInventoryBalances, inventoryBalanceSummary,
  inventoryBalances, inventoryBusinessKind, inventoryPaperType, inventoryUnit,
  inventoryBalanceDateFrom, inventoryBalanceDateTo, inventoryBalanceSort, inventoryKindLabels,
  inventoryPaperOptions, inventoryUnitOptions, inventoryBalanceDateRange,
  hasInventoryBalanceFilters, clearInventoryBalanceFilters, selectedInventoryTargetIds,
  openInventoryOperation, selectedCustomer,
  customerFilterOptions, warehouseFilter, locationFilter,
  toggleVisibleInventoryBalances, inventoryBalanceLatestDocumentNo, customerPoForLine,
  inventoryOrderLines, inventoryQuantity, canManageClosingPrices, openPriceConfirmation,
  inventoryQuantityNotes, openInventoryRelocation, inventoryMovementDateRange,
  clearMovementFilters, inventoryMovementFilter, visibleMovements, toneClass,
  movementCanReverse, openInventoryReversal, movementHistoryLoading, movementHistoryError,
  reloadMovementHistory, movementHistoryTotal, movementPage, movementPageCount,
  movementPageSize, elements, actionMessage, clearActionNotice, reportActionFailure,
} = props.model

const returning = shallowRef<InventoryMovementViewRow>()
watch([selectedFactoryId, activeTab, specialViewerKey, apiConnected, canWriteCartonInventory], () => {
  returning.value = undefined
}, { flush: 'sync' })
async function returnSaved(factory: string, documentNo: string) {
  if (factory !== selectedFactoryId.value || !returning.value) return
  returning.value = undefined
  clearActionNotice()
  actionMessage.value = '领用退回已入库，退料单 ' + documentNo
  try {
    await refreshInventoryLedger()
  } catch {
    if (factory === selectedFactoryId.value) reportActionFailure('退料单 ' + documentNo + ' 已入库，刷新失败，请刷新后核对，勿重复退回。', 'warning')
  }
}
</script>

<template>
  <section class="space-y-4">
    <CartonStocktakeWorkspace
      v-if="showStocktake && activeTab === 'inventory'" :ref="elements.stocktakeWorkspace" v-model:search="stocktakeSearch"
      :key="`${selectedFactoryId}:${stocktakeSourceId}:${stocktakeSourceId ? specialViewerKey : ''}`"
      :factory-id="selectedFactoryId" :read-only="!apiConnected" :initial-document-id="stocktakeSourceId || undefined"
      :prefill-position-keys="stocktakePrefill"
      @close="showStocktake = false; stocktakeSourceId = ''" @posted="refreshInventoryLedger"
    />
    <CartonOpeningInventoryImport :ref="elements.openingInventoryWorkspace" v-else-if="showInventoryImport && activeTab === 'inventory'" :key="`${selectedFactoryId}:${specialViewerKey}`" :factory-id="selectedFactoryId" :viewer-key="currentOrderDraftContext ? `${currentOrderDraftContext.userId}:${currentOrderDraftContext.employmentEpoch}` : ''" :connected="apiConnected" :can-import="canWriteCartonInventory" :customers="customerRecords" :locations="inventoryLocations" @close="showInventoryImport = false" @imported="openingInventoryImported" @reversed="refreshInventoryLedger" />
    <template v-else>
    <div v-if="activeTab === 'inventory'" class="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
      <div class="border-b border-slate-200 px-4 py-3">
        <div class="flex flex-wrap items-start justify-between gap-3">
          <div><h2 class="flex items-center gap-2 text-lg font-bold text-slate-950"><Boxes class="size-5 text-teal-700" />实时库存结存台账</h2><p class="mt-1 text-[11px] text-slate-500">收、发、存按本仓位累计；结余 = 期初 + 入库 − 出库 + 调仓净额 + 调整。冲销抵减原收发数量。</p></div>
        </div>

      </div>
      <CartonFilterBar label="库存筛选" :active-more="[inventoryBusinessKind !== 'ALL', inventoryPaperType, inventoryUnit, inventoryBalanceDateFrom || inventoryBalanceDateTo, inventoryBalanceSort !== 'DEFAULT']">
        <label class="inline-flex items-center gap-2 whitespace-nowrap"><span class="text-xs font-semibold text-slate-600">客户</span><select v-model="selectedCustomer" aria-label="库存台账客户筛选" class="h-9 rounded-lg border border-slate-200 bg-white px-3 text-xs"><option v-for="customer in customerFilterOptions" :key="customer" :value="customer">{{ customer }}</option></select></label>
        <label class="inline-flex items-center gap-2 whitespace-nowrap"><span class="text-xs font-semibold text-slate-600">仓库</span><select v-model="warehouseFilter" aria-label="库存仓库筛选" class="h-9 w-32 rounded-lg border border-slate-200 bg-white px-2 text-xs" @change="locationFilter = ''"><option value="">全部仓库</option><option v-for="place in [...new Set(inventoryLocations.map(row => row.warehouse))]" :key="place">{{ place }}</option></select></label>
        <label class="inline-flex items-center gap-2 whitespace-nowrap"><span class="text-xs font-semibold text-slate-600">仓位</span><select v-model="locationFilter" aria-label="库存仓位筛选" class="h-9 w-44 rounded-lg border border-slate-200 bg-white px-2 text-xs"><option value="">全部仓位</option><option v-for="place in inventoryLocations.filter(row => !warehouseFilter || row.warehouse === warehouseFilter)" :key="place.id" :value="place.id">{{ place.label }}</option></select></label>
        <template #more>
          <label class="inline-flex items-center gap-2 whitespace-nowrap"><span class="text-xs font-semibold text-slate-600">类型</span><select v-model="inventoryBusinessKind" aria-label="库存订单类型筛选" class="h-9 rounded-lg border border-slate-200 bg-white px-3 text-xs"><option value="ALL">全部类型</option><option v-for="(label, kind) in inventoryKindLabels" :key="kind" :value="kind">{{ label }}</option></select></label>
          <label >纸品类型<select v-model="inventoryPaperType" aria-label="库存纸品类型" class="h-9 rounded-lg border px-3 text-xs"><option value="">全部纸品类型</option><option v-for="paper in inventoryPaperOptions" :key="paper">{{ paper }}</option></select></label>
          <label >计数单位<select v-model="inventoryUnit" aria-label="库存单位" class="h-9 rounded-lg border px-3 text-xs"><option value="">全部单位</option><option v-for="unit in inventoryUnitOptions" :key="unit">{{ unit }}</option></select></label>
          <div class="carton-filter-field inline-flex items-center gap-2 whitespace-nowrap"><span class="text-xs font-semibold text-slate-600">最近入库日期</span><DateRangeFilter v-model="inventoryBalanceDateRange" label="结存台账最近入库日期范围" title="按最近入库日期筛选" /></div>
          <label class="inline-flex items-center gap-2 whitespace-nowrap"><span class="text-xs font-semibold text-slate-600">排序</span><select v-model="inventoryBalanceSort" aria-label="实时库存排序" class="h-9 rounded-lg border border-slate-200 bg-white px-3 text-xs outline-none focus:border-teal-500 focus:ring-2 focus:ring-teal-500/20"><option value="DEFAULT">默认顺序</option><option value="CUSTOMER_ASC">客户名称顺序</option><option value="CONTRACT_ASC">合同号顺序</option><option value="ITEM_ASC">货号顺序</option><option value="LOCATION_ASC">仓位顺序</option><option value="BALANCE_ASC">结余从少到多</option><option value="BALANCE_DESC">结余从多到少</option><option value="INBOUND_DESC">最近入库最新</option><option value="INBOUND_ASC">最近入库最早</option></select></label>
        </template>
        <template #actions>
          <button type="button" aria-label="清空筛选" :disabled="!hasInventoryBalanceFilters" @click="clearInventoryBalanceFilters">清空筛选</button>
        </template>
        <template #toolbar>
          <span data-yl-help="carton.inventory.scope" aria-label="实时库存数量合计" class="mr-auto text-xs text-slate-500"><template v-if="inventoryReadPending">正在读取库存…</template><template v-else-if="pageReadErrors['实时库存'] && !localInventoryBalances.length">暂时无法读取库存</template><template v-else>当前结存 {{ inventoryBalanceSummary }} · 显示 {{ inventoryBalances.length }} / {{ localInventoryBalances.length }} 条</template></span>
          <button v-if="canWriteCartonInventory && selectedInventoryTargetIds.length" type="button" :disabled="!apiConnected || inventoryReadPending" class="carton-workspace-button" @click="countSelectedInventory">盘点所选库存</button>
          <button type="button" :disabled="!apiConnected || !selectedInventoryTargetIds.length" class="carton-button-primary" @click="openInventoryOperation('', true, $event)"><PackageCheck class="size-4" />登记所选库存出库</button>
        </template>
        <template #footer><CartonSelectionSummary hide-details :rows="selectedInventoryBalances.map(row => ({ id: row.id, label: `${row.customer} · ${row.poNumber} · ${row.itemNo} · ${row.packagingType} ${row.paperQuality} · ${row.location}` }))" :visible-ids="inventoryBalances.map(row => row.id)" @clear="selectedInventoryTargetIds = []" @remove="selectedInventoryTargetIds = selectedInventoryTargetIds.filter(id => id !== $event)" /></template>
      </CartonFilterBar>
      <p v-if="inventoryBalances.some(row => (row.businessKinds?.length || 0) > 1)" class="px-4 py-2 text-xs text-slate-500">同一库存身份可能包含多种订单来源；类型筛选保留整项结存，不拆分或重复计算库存。</p>
      <div class="overflow-x-auto carton-table-wrap">
        <table class="inventory-balance-table w-full table-fixed text-left text-xs carton-table-fit">
          <colgroup><col style="width:3%"><col style="width:5%"><col style="width:15%"><col style="width:10%"><col style="width:11%"><col style="width:6%"><col style="width:7%"><col style="width:7%"><col style="width:10%"><col style="width:16%"><col style="width:10%"></colgroup>
          <thead class="bg-slate-50 text-[10px] font-bold text-slate-500"><tr><th scope="col" class="px-2 py-3"><label class="inline-flex cursor-pointer items-center" title="全选筛选结果"><input type="checkbox" aria-label="全选库存筛选结果" class="size-5 cursor-pointer accent-teal-600" :checked="inventoryBalances.filter((row) => row.balance > 0).length > 0 && inventoryBalances.filter((row) => row.balance > 0).every((row) => selectedInventoryTargetIds.includes(row.id))" @change="toggleVisibleInventoryBalances(($event.target as HTMLInputElement).checked)"><span class="sr-only">全选筛选结果</span></label></th><th class="px-2 py-3">客户</th><th class="px-2 py-3">合同号</th><th class="px-2 py-3">货号</th><th class="px-2 py-3">纸品类型 / 纸质 / 规格</th><th class="px-2 py-3">仓位</th><th class="px-2 py-3 text-right" title="本仓位累计净入库，含入库冲销">累计入库</th><th class="px-2 py-3 text-right" title="本仓位累计净出库，含退货及出库冲销">累计出库</th><th class="px-2 py-3 text-right bg-teal-50/60">当前结余</th><th class="px-2 py-3">到货情况</th><th class="px-2 py-3 text-right">操作</th></tr></thead>
          <tbody class="divide-y divide-slate-100">
            <tr v-for="row in inventoryBalances" :key="row.id" :data-inventory-balance="row.id" :title="`最近单据：${inventoryBalanceLatestDocumentNo(row) || '—'}；${row.date}`" class="hover:bg-teal-50/40" :class="selectedInventoryTargetIds.includes(row.id) ? 'bg-teal-50/50' : ''">
              <td data-label="全选筛选结果" class="px-2 py-3"><input v-model="selectedInventoryTargetIds" class="size-5 accent-teal-600" type="checkbox" :value="row.id" :disabled="row.balance <= 0" :aria-label="`选择库存 ${row.itemNo} ${row.specification}`"></td>
              <td data-label="客户" class="px-2 py-3 font-semibold">{{ row.customer }}<div class="mt-1 text-[10px] font-normal text-teal-700">{{ (row.businessKinds || ['LEGACY']).map(kind => inventoryKindLabels[kind]).join(' / ') }}</div></td>
              <td data-label="合同号" class="px-2 py-3"><div class="truncate font-mono font-semibold" :title="row.poNumber">{{ row.poNumber || '—' }}</div><div v-if="customerPoForLine(row.orderLineId || '')" class="mt-1 break-all text-[10px] text-teal-700">客户 PO {{ customerPoForLine(row.orderLineId || '') }}</div></td><td data-label="货号" class="px-2 py-3"><div class="truncate font-mono font-semibold" :title="row.itemNo">{{ row.itemNo }}</div></td>
              <td data-label="纸品类型 / 纸质 / 规格" class="px-2 py-3"><div class="break-words font-semibold">{{ row.packagingType }} · {{ row.paperQuality }}</div><div class="mt-1 break-words text-slate-500">{{ row.specification }}</div>
                <details v-if="inventoryOrderLines.get(row.orderLineId || '')?.process_note" class="mt-1 text-xs"><summary class="cursor-pointer text-teal-700">纸品明细</summary><p class="mt-1 whitespace-pre-wrap break-words">工艺备注 · {{ inventoryOrderLines.get(row.orderLineId || '')?.process_note }}</p></details>
              </td>
              <td data-label="仓位" class="break-words px-2 py-3">{{ row.location }}</td>
              <td data-label="累计入库" class="px-2 py-3 text-right tabular-nums text-sm whitespace-nowrap">{{ inventoryQuantity(row.money?.inbound_quantity) }} <span class="text-[10px] text-slate-400">{{ row.unit }}</span></td>
              <td data-label="累计出库" class="px-2 py-3 text-right tabular-nums text-sm whitespace-nowrap">{{ inventoryQuantity(row.money?.outbound_quantity) }} <span class="text-[10px] text-slate-400">{{ row.unit }}</span></td>
              <td data-label="当前结余" :data-yl-help="row.id === inventoryBalances[0]?.id ? 'carton.inventory.balance' : undefined" class="bg-teal-50/40 px-2 py-3 text-right"><div class="whitespace-nowrap text-base font-bold tabular-nums text-teal-800">{{ inventoryQuantity(String(row.balance)) }} <span class="text-xs font-normal">{{ row.unit }}</span></div><div v-for="issue in row.money?.pricing_sources" :key="issue.movement_id" class="mt-1"><button v-if="issue.receipt_line_id" type="button" class="text-xs font-semibold text-teal-800 underline" :disabled="!apiConnected" @click="openPriceCorrection(issue.receipt_line_id)">{{ issue.document_no }} · 核价 / 改价</button><button v-else-if="issue.source_type === 'HISTORY_INVENTORY' && canManageClosingPrices" type="button" class="text-xs font-semibold text-teal-800 underline" :disabled="!apiConnected" @click="openPriceConfirmation(issue)">{{ issue.document_no }} · 期初库存补价</button></div><div v-for="note in inventoryQuantityNotes(row.money)" :key="note" class="mt-1 text-[11px] leading-4 text-slate-500">{{ note }}</div></td>
              <td data-label="到货情况" class="px-2 py-3"><CartonInventoryProgress :factory-id="selectedFactoryId" :sources="row.sourceRequests" :balance="row.balance" :unit="row.unit" :formal="Boolean(row.orderLineId)" :line="inventoryOrderLines.get(row.orderLineId || '')" /></td>
  <td data-label="操作" class="px-2 py-3"><div class="flex justify-end gap-2"><button type="button" :aria-label="`出库 ${row.id}`" :disabled="!apiConnected || row.balance <= 0" class="h-8 whitespace-nowrap rounded-md bg-teal-700 px-2 text-xs font-bold text-white disabled:opacity-40" @click="openInventoryOperation(row.id, false, $event)">出库</button><button type="button" :aria-label="`调仓 ${row.id}`" :disabled="!apiConnected || row.balance <= 0 || !canWriteCartonInventory" class="h-8 whitespace-nowrap rounded-md border border-teal-200 px-2 text-xs font-bold text-teal-700 hover:bg-teal-50 disabled:opacity-40" @click="openInventoryRelocation(row, $event)">调仓</button></div></td>
            </tr>
            <tr v-if="inventoryBalances.length === 0"><td colspan="11" class="px-2 py-12 text-center text-slate-400">{{ inventoryReadPending ? '正在读取实时库存…' : pageReadErrors['实时库存'] ? '库存读取失败，请重试' : '没有符合当前筛选条件的实时结存' }}</td></tr>
          </tbody>
        </table>
      </div>
    </div>
    <div v-if="activeTab === 'inventory-movements'" class="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
      <div class="border-b border-slate-200 px-4 py-3">
        <div class="flex flex-wrap items-start justify-between gap-3">
          <div><h2 class="font-bold text-slate-950">逐笔交易流水</h2><p class="mt-1 text-[11px] text-slate-500">本表追踪库存数量与成本变化；提交、追加、退单和修改请在操作日志中追溯。</p></div>
          <label data-yl-help="carton.inventory.valuation" class="ml-auto inline-flex items-center gap-2 text-xs text-slate-600"><input v-model="showInventoryMoney" type="checkbox" class="accent-teal-700">显示金额</label>
        </div>
        <CartonFilterBar label="库存流水筛选" class="mt-3 rounded-lg" :active-more="[!!inventoryMovementDateRange.start || !!inventoryMovementDateRange.end]">
          <label>客户<select v-model="selectedCustomer" aria-label="客户筛选" class="h-9 rounded-lg border bg-white px-3 text-xs"><option v-for="customer in customerFilterOptions" :key="customer" :value="customer">{{ customer }}</option></select></label>
          <label class="space-y-1"><span class="block text-[10px] font-bold text-slate-500">流水类型</span><select v-model="inventoryMovementFilter" aria-label="库存流水类型" class="h-9 rounded-lg border border-slate-200 bg-white px-3 text-[11px]"><option value="ALL">全部</option><option value="INBOUND">入库</option><option value="OUTBOUND">出库</option><option value="WORKSHOP_RETURN">领用退回</option><option value="ADJUSTMENT">调整</option><option value="REVERSAL">冲销</option></select></label>
          <template #more>
            <div class="carton-filter-field"><span class="block text-[10px] font-bold text-slate-500">记账时间</span><DateRangeFilter v-model="inventoryMovementDateRange" label="库存流水记账时间范围" /></div>
          </template>
          <template #actions>
            <button type="button" aria-label="清空筛选" @click="clearMovementFilters">清空筛选</button>
          </template>
          <template #footer><p class="w-full text-xs text-slate-500">按客户、合同或货号、流水类型和记账时间查询；仓位及最近入库日期筛选仅用于实时库存。</p></template>
        </CartonFilterBar>
      </div>
      <div class="overflow-x-auto carton-table-wrap">
        <table class="min-w-[1380px] w-full text-left carton-table-fit">
          <thead class="bg-slate-50 text-[10px] font-bold text-slate-500"><tr><th class="px-4 py-3">记账时间</th><th class="px-4 py-3">业务单据号</th><th class="px-4 py-3">客户 / PO</th><th class="px-4 py-3">货号</th><th class="px-4 py-3">纸品类型</th><th class="px-4 py-3">纸质</th><th class="px-4 py-3">类型</th><th class="px-4 py-3 text-right">变动数量</th><th v-if="showInventoryMoney" class="px-4 py-3 text-right">成本金额 / 单位成本</th><th class="px-4 py-3 text-right">结存</th><th class="px-4 py-3">仓位</th><th class="px-4 py-3">经手人</th><th class="w-40 px-4 py-3">操作</th></tr></thead>
          <tbody class="divide-y divide-slate-100">
            <tr v-for="row in visibleMovements" :key="row.id" class="hover:bg-slate-50/80">
              <td data-label="记账时间" class="whitespace-nowrap px-4 py-3"><time class="font-semibold" :title="`流水号：${row.id}`">{{ row.date }}</time><p v-if="row.returnDateBasis" class="mt-1 text-[10px] text-slate-500">{{ row.returnDate ? `实际退货 ${row.returnDate}` : '历史退货实际日期待核实' }}</p></td>
              <td data-label="业务单据号" class="px-4 py-3"><div class="font-mono font-semibold">{{ row.documentNo }}</div><div class="mt-0.5 text-[10px] text-slate-500">{{ row.source }}</div></td>
              <td data-label="客户 / PO" class="py-3 pl-4 pr-2"><div class="font-semibold">{{ row.customer }}</div><div class="mt-0.5 text-[10px] text-slate-500">{{ row.poNumber }}</div></td>
              <td data-label="货号" class="px-4 py-3 font-mono font-semibold">{{ row.itemNo }}</td>
              <td data-label="纸品类型" class="px-4 py-3"><div class="font-semibold">{{ row.packagingType }}</div><div class="text-[10px] text-slate-500">{{ row.specification }}</div></td>
              <td data-label="纸质" class="px-4 py-3 font-semibold text-teal-700">{{ row.paperQuality }}</td>
              <td data-label="类型" class="px-4 py-3"><span class="rounded-full px-2 py-0.5 text-[10px] font-bold ring-1 ring-inset" :class="row.movementType === '入库' || row.movementType === '领用退回' ? toneClass('green') : row.movementType === '出库' ? toneClass('blue') : toneClass('amber')">{{ row.movementType }}</span>
                <div v-if="row.returnable != null" class="mt-1 whitespace-nowrap text-[10px] text-slate-500">已退 {{ Number(row.returned) }} · 可退 {{ Number(row.returnable) }} {{ row.unit }}</div>
              </td>
              <td data-label="变动数量" class="px-4 py-3 text-right font-bold tabular-nums" :class="row.quantity < 0 ? 'text-red-600' : 'text-emerald-700'">{{ row.quantity > 0 ? '+' : '' }}{{ row.quantity }}</td>
              <td data-label="成本金额 / 单位成本" v-if="showInventoryMoney" class="whitespace-nowrap px-4 py-3 text-right"><div class="font-semibold tabular-nums">{{ moneyLabel(row.money) }}</div><div class="mt-1 text-[10px] text-slate-500">{{ unitCostLabel(row.money) }}</div></td>
              <td data-label="结存" class="px-4 py-3 text-right font-bold tabular-nums">{{ row.balance }}</td>
              <td data-label="仓位" class="px-4 py-3">{{ row.location }}</td><td data-label="经手人" class="px-4 py-3">{{ row.operator }}</td>
              <td data-label="操作" class="px-4 py-3 @max-[21rem]:col-span-full">
                <div class="flex flex-nowrap items-center gap-1.5 whitespace-nowrap">
                  <button v-if="apiConnected && canWriteCartonInventory && Number(row.returnable) > 0 && !row.isReversed"
                    type="button" class="h-8 rounded-lg border border-teal-300 bg-white px-2.5 text-xs font-bold text-teal-800 hover:bg-teal-50"
                    @click="returning = row">领用退回</button>
                  <button v-if="movementCanReverse(row)" type="button" class="h-8 rounded-lg border border-red-200 bg-white px-3 text-[10px] font-bold text-red-700 hover:bg-red-50" @click="openInventoryReversal(row)">冲销</button>
                  <span v-else-if="row.isReversed" class="text-[10px] font-bold text-slate-400">已冲销</span>
                  <span v-else-if="row.returnable != null && Number(row.returnable) === 0" class="text-xs text-slate-500">已退清</span>
                  <span v-else-if="!canWriteCartonInventory || row.returnable == null" class="text-[10px] text-slate-300">—</span>
                </div>
              </td>
            </tr>
            <tr v-if="movementHistoryLoading"><td data-label="记账时间" :colspan="showInventoryMoney ? 13 : 12" class="px-4 py-12 text-center text-slate-500">正在查询库存流水…</td></tr>
            <tr v-else-if="movementHistoryError"><td data-label="记账时间" :colspan="showInventoryMoney ? 13 : 12" class="px-4 py-8 text-center text-red-700" role="alert">库存流水查询失败：{{ movementHistoryError }} <button type="button" class="ml-2 rounded border px-3 py-1" @click="reloadMovementHistory">重试</button></td></tr>
            <tr v-else-if="visibleMovements.length === 0"><td data-label="记账时间" :colspan="showInventoryMoney ? 13 : 12" class="px-4 py-12 text-center text-slate-400">没有符合当前筛选条件的库存流水</td></tr>
          </tbody>
        </table>
      </div>
      <nav aria-label="库存流水分页" class="flex items-center justify-end gap-3 border-t px-4 py-3 text-xs"><span>共 {{ movementHistoryTotal }} 笔 · 第 {{ movementPage }} / {{ movementPageCount }} 页 · 每页 {{ movementPageSize }} 笔 · 北京时间</span><button type="button" :disabled="movementHistoryLoading || movementPage <= 1" class="rounded border px-3 py-1 disabled:opacity-40" @click="movementPage--">上一页</button><button type="button" :disabled="movementHistoryLoading || movementPage >= movementPageCount" class="rounded border px-3 py-1 disabled:opacity-40" @click="movementPage++">下一页</button></nav>
    </div>
    </template>
    <CartonWorkshopReturnDialog v-if="returning && apiConnected && canWriteCartonInventory" :issue="returning"
      :factory-id="selectedFactoryId" @close="returning = undefined" @saved="returnSaved" />
  </section>
</template>

<style scoped>
.inventory-balance-table td { overflow-wrap: anywhere; }
@media (max-width: 1023px) {
  .inventory-balance-table colgroup, .inventory-balance-table thead { display: none; }
  .inventory-balance-table, .inventory-balance-table tbody { display: block; width: 100%; }
  .inventory-balance-table tr { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); padding: 8px; }
  .inventory-balance-table td { min-width: 0; text-align: left; padding: 6px; }
  .inventory-balance-table td:nth-child(3), .inventory-balance-table td:nth-child(4), .inventory-balance-table td:nth-child(5), .inventory-balance-table td:nth-child(11), .inventory-balance-table td[colspan] { grid-column: 1 / -1; }
  .inventory-balance-table td:nth-child(6)::before { content: '仓位'; }
  .inventory-balance-table td:nth-child(7)::before { content: '累计入库'; }
  .inventory-balance-table td:nth-child(8)::before { content: '累计出库'; }
  .inventory-balance-table td:nth-child(9)::before { content: '当前结余'; }
  .inventory-balance-table td:nth-child(10)::before { content: '到货情况'; }
  .inventory-balance-table td::before { display: block; font-size: 10px; color: #64748b; margin-bottom: 4px; }
}
</style>
