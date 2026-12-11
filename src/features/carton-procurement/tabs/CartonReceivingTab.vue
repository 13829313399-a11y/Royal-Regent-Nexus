<script setup lang="ts">
import CartonFilterBar from '@/components/CartonFilterBar.vue'
import CartonSupplierReceiving from '@/components/CartonSupplierReceiving.vue'
import CartonReceiptPaperSelection from '@/components/CartonReceiptPaperSelection.vue'
import { Plus, Truck } from '@lucide/vue'
import DateRangeFilter from '@/components/DateRangeFilter.vue'
import CartonSelectionSummary from '@/components/CartonSelectionSummary.vue'
import CartonReceiptHistory from '@/components/CartonReceiptHistory.vue'
import type { ReceivingTabModel } from '@/views/CartonProcurementView.vue'

const props = defineProps<{ model: ReceivingTabModel }>()
const {
  mobileWorkspace, receiptPage, openReceiptPage, pendingReceiptEntries, receiptPlannedDueFrom,
  receiptPlannedDueTo, receiptOrderSort, receiptDueCalendarValue, clearReceiptOrderFilters,
  manualReceiptSelection, apiConnected, openManualReceipt, clearManualReceiptSelection,
  removeManualReceiptSelection, receiptBusinessKind, selectedCustomer, customerFilterOptions,
  receiptContractKey, selectReceiptContract, receiptContractOptions, receiptSourceState,
  toggleVisibleReceiptOrders,
  formatMonthDay, formatNumber, toneClass,
  orderTone,
  expandedReceiptSources,
  pendingReceiptPaperCount, receiptEntryMode, currentReceipt, showReceiptDialog,
  receiptLines, savingReceipt, selectReceiptPaper,
  manualReceiptOrderNos, toggleReceiptOrder, setReceiptSourceSelection, customerPoForOrder,
  orderMaterialBreakdown, fullyReservedReceiptOrders, usageLabel, orderDueReminder,
  supplierAcceptance, previewOrderDetails, closeOrderDetailsPreview, openOrderDetails,
  manualReceiptOrders, backendLoading, globalSearch, receiptViewScope, selectedFactoryId,
  route, supplierReceiptEntryPapers, refreshDemo, openSupplierReceiptReversal,
  orderFromSupplierDelivery, clearSupplierReceiptFocus, customerRecords,
  inventoryReportRefreshKey, canCorrectReceipt, canReviewSupplierDeliveries, receiptHistoryStartsPending,
  showReceiptDetails, openReceiptCorrection, openReceiptHistoryDocument,
  clearReceiptHistoryFilters, openPriceCorrection, elements,
} = props.model
</script>

<template>
  <section class="space-y-4" :class="{ 'mx-auto max-w-xl': mobileWorkspace === 'receive' }">
    <nav v-if="!mobileWorkspace" :ref="elements.receiptNavigation" aria-label="收料入库子页面" class="flex flex-wrap items-center gap-2 rounded-xl border border-slate-200 bg-white p-2 shadow-sm">
      <button v-for="page in [{ id: 'SUPPLIER' as const, label: '供应商发货待收' }, { id: 'PENDING' as const, label: '待收订单（手动收料）' }, { id: 'HISTORY' as const, label: '收料历史' }]" :key="page.id" type="button" :aria-current="receiptPage === page.id ? 'page' : undefined" class="rounded-lg px-4 py-2 text-xs font-semibold" :class="receiptPage === page.id ? 'bg-teal-50 text-teal-800 ring-1 ring-teal-200' : 'text-slate-500 hover:bg-slate-50'" @click="openReceiptPage(page.id)">{{ page.label }}</button>

      <p class="ml-auto text-xs leading-5 text-slate-600" aria-label="收料客户范围">本厂全部客户 · 有收料岗位权限的仓管可收货，支持同单多个客户；订单操作仍按客户责任。</p>
    </nav>
    <article v-if="receiptPage === 'PENDING'" class="overflow-hidden rounded-xl border border-blue-200 bg-white shadow-sm">
      <div class="flex flex-wrap items-center justify-between gap-4 border-b border-slate-200 px-5 py-4">
        <div>
          <h2 class="flex items-center gap-2 text-lg font-bold text-slate-950"><Truck class="size-5 text-teal-700" />待收订单 <span class="text-sm font-medium text-slate-500">{{ pendingReceiptEntries.length }} 张</span></h2>
          <p class="mt-1 text-sm text-slate-500">正单、样板和杂单可一起勾选收料。已有送货单沿原单验收；未登记送货时按真实凭证一次代录，各纸品可分批入库。</p>
        </div>
      </div>
      <CartonFilterBar label="待收订单筛选" :active-more="[receiptPlannedDueFrom || receiptPlannedDueTo, receiptOrderSort !== 'DUE_ASC']">
        <label class="inline-flex items-center gap-2 text-xs font-semibold text-slate-600"><span>类型</span><select v-model="receiptBusinessKind" aria-label="待收订单类型筛选" class="h-9 rounded-lg border border-slate-200 bg-white px-3 text-xs"><option value="ALL">全部类型</option><option value="PURCHASE">正单</option><option value="SAMPLE">样板单</option><option value="WORKSHOP_MISC">杂单</option></select></label>
        <label class="inline-flex items-center gap-2 text-xs font-semibold text-slate-600"><span>客户</span><select v-model="selectedCustomer" aria-label="待收订单客户筛选" class="h-9 min-w-28 rounded-lg border border-slate-200 bg-white px-3 text-xs text-slate-700 outline-none focus:border-teal-500"><option v-for="customer in customerFilterOptions" :key="customer" :value="customer">{{ customer }}</option></select></label>
        <label class="inline-flex items-center gap-2 text-xs font-semibold text-slate-600"><span>选择大单（合同）</span><select v-model="receiptContractKey" aria-label="选择收料合同" class="h-9 max-w-80 rounded-lg border border-slate-200 bg-white px-3 text-xs" @change="selectReceiptContract"><option value="">全部合同</option><option v-for="contract in receiptContractOptions" :key="contract.key" :value="contract.key">{{ contract.label }} · {{ contract.count }} 张订单</option></select></label>
        <template #more>
          <div role="group" aria-label="计划交期筛选" class="carton-filter-field flex items-center gap-2 text-xs font-semibold text-slate-600">
            <span>计划交期</span>
            <DateRangeFilter v-model="receiptDueCalendarValue" label="选择计划交期范围" />
          </div>
          <label class="inline-flex items-center gap-2 text-xs font-semibold text-slate-600"><span>排序</span><select v-model="receiptOrderSort" aria-label="待收订单排序" class="h-9 rounded-lg border border-slate-200 bg-white px-3 text-xs text-slate-700 outline-none focus:border-teal-500"><option value="DUE_ASC">交期由近到远</option><option value="DUE_DESC">交期由远到近</option><option value="DEFAULT">下单日期最新</option></select></label>
        </template>
        <template #actions>
          <button type="button" @click="clearReceiptOrderFilters">清空筛选</button>
        </template>
        <template v-if="canReviewSupplierDeliveries" #toolbar>
          <span class="mr-auto text-sm text-slate-600">已选 <strong class="text-teal-700">{{ manualReceiptSelection.length }}</strong> 张</span>
          <button :ref="elements.receiptDialogTrigger" type="button" :disabled="!manualReceiptSelection.length || !apiConnected" class="carton-button-primary" @click="openManualReceipt()"><Plus class="size-4" />登记所选订单收料</button>
        </template>
        <template v-if="canReviewSupplierDeliveries" #footer><CartonSelectionSummary :rows="manualReceiptSelection" :visible-ids="pendingReceiptEntries.map(row => row.id)" unit="张" @clear="clearManualReceiptSelection" @remove="removeManualReceiptSelection" /></template>
      </CartonFilterBar>
      <div class="bg-white">
        <div class="receipt-order-ledger-grid grid min-h-11 items-center gap-x-3 border-b border-slate-100 bg-slate-50 px-4 text-[11px] font-bold tracking-wide text-slate-700" aria-label="待收订单列表表头">
          <div class="grid min-w-0 grid-cols-[1.25rem_minmax(0,1fr)] items-center gap-x-1.5">
            <label v-if="canReviewSupplierDeliveries" class="inline-flex cursor-pointer items-center" title="全选当前订单"><input type="checkbox" aria-label="全选待收订单" title="选择当前筛选中的正单、样板和杂单" class="size-5 shrink-0 cursor-pointer accent-teal-600" :disabled="!pendingReceiptEntries.length" :checked="pendingReceiptEntries.length > 0 && pendingReceiptEntries.every(entry => receiptSourceState(`REGULAR:${entry.order.id}`).all)" :indeterminate="pendingReceiptEntries.some(entry => { const state = receiptSourceState(`REGULAR:${entry.order.id}`); return state.all || state.some }) && !pendingReceiptEntries.every(entry => receiptSourceState(`REGULAR:${entry.order.id}`).all)" @change="toggleVisibleReceiptOrders(($event.target as HTMLInputElement).checked)"><span class="sr-only">全选当前订单</span></label>
            <span class="hidden xl:inline">下单日期</span><span class="xl:hidden">全选当前订单</span>
          </div><span class="hidden xl:block">客户</span><span class="hidden xl:block">合同号</span><span class="hidden xl:block">货号 / 产品名称</span><span class="hidden xl:block">纸品明细</span><span class="hidden xl:block">交期（客户 / 计划）</span><span class="hidden xl:block">到货进度</span><span class="hidden xl:block">订单状态</span><span class="hidden xl:block">交期提醒</span><span class="hidden xl:block">操作</span>
        </div>
        <template v-for="{ order: row, arrival } in pendingReceiptEntries" :key="row.id">
        <article :data-receipt-order="row.id" class="relative border-b border-slate-100 transition-colors last:border-b-0" :class="manualReceiptOrderNos.includes(row.id) ? 'bg-teal-50/60' : 'hover:bg-teal-50/40'">
        <div class="receipt-order-ledger-grid grid cursor-pointer grid-cols-2 gap-x-4 gap-y-2 px-4 py-3.5 sm:grid-cols-3 xl:items-center xl:gap-x-3" @click="canReviewSupplierDeliveries && toggleReceiptOrder(row.id)">
          <div class="min-w-0">
            <div class="mb-1 text-[10px] font-bold text-slate-400 xl:hidden">下单日期</div>
            <div class="grid min-w-0 grid-cols-[1.25rem_minmax(0,1fr)] items-center gap-x-1.5 text-left">
              <input v-if="canReviewSupplierDeliveries" type="checkbox" :checked="receiptSourceState(`REGULAR:${row.id}`).all" :indeterminate="receiptSourceState(`REGULAR:${row.id}`).some" :aria-label="`选择 ${row.id} 待收订单`" @click.stop @change="setReceiptSourceSelection(`REGULAR:${row.id}`, ($event.target as HTMLInputElement).checked)" class="size-5 shrink-0 cursor-pointer accent-teal-600">
              <span class="truncate text-[13px] font-semibold leading-tight tabular-nums text-slate-800" :title="row.orderDate">{{ formatMonthDay(row.orderDate) }}</span>
            </div>
          </div>
          <div class="min-w-0 text-left">
            <div class="mb-1 text-[10px] font-bold text-slate-400 xl:hidden">客户</div>
            <div class="truncate text-[13px] font-semibold leading-tight text-slate-800">{{ row.customer }}</div>
          </div>
          <div class="min-w-0 text-left">
            <div class="mb-1 text-[10px] font-bold text-slate-400 xl:hidden">合同号</div>
            <div class="truncate font-mono text-[13px] font-bold leading-tight text-slate-950" :title="row.contractNo">{{ row.contractNo }}</div><div v-if="customerPoForOrder(row.id)" class="mt-1 break-all text-[10px] text-teal-700">客户 PO {{ customerPoForOrder(row.id) }}</div>
          </div>
          <div class="min-w-0 text-left"><div class="mb-1 text-[10px] font-bold text-slate-400 xl:hidden">货号 / 产品名称</div><div class="truncate font-mono text-[13px] font-bold text-slate-950" :title="row.itemNo">{{ row.itemNo }}</div><div v-if="row.productName" class="mt-1 truncate text-[11px] text-slate-500" :title="row.productName">{{ row.productName }}</div></div>
          <div class="min-w-0 text-left" :aria-label="`${row.id} 纸品明细`">
            <div class="mb-1 text-[10px] font-bold text-slate-400 xl:hidden">纸品明细</div>
            <div class="text-[11px] text-slate-500">纸品合计 <b class="text-[13px] tabular-nums text-slate-950">{{ arrival.required || '—' }}</b></div>
            <div class="mt-1 flex flex-wrap gap-1">
              <span v-for="material in orderMaterialBreakdown(row)" :key="`${material.packagingType}-${material.unit}`" class="inline-flex items-center gap-1 rounded border border-slate-200 bg-white px-1.5 py-0.5 text-[9px] leading-none text-slate-600">
                {{ material.packagingType }} <b class="tabular-nums text-teal-700">{{ formatNumber(material.quantity) }}</b><span>{{ material.unit }}</span>
              </span>
            </div>
          </div>
          <div class="min-w-0 text-left">
            <div class="mb-1 text-[10px] font-bold text-slate-400 xl:hidden">交期（客户 / 计划）</div>
            <div class="grid w-fit max-w-full grid-cols-[1.5rem_minmax(0,1fr)] items-center gap-x-1 gap-y-1 text-left">
              <span class="text-center text-[10px] font-bold text-slate-400">客</span>
              <span class="truncate text-[13px] font-bold tabular-nums text-slate-950" :title="row.customerDueDate || undefined">{{ formatMonthDay(row.customerDueDate) || '未记录' }}</span>
              <span class="text-center text-[10px] font-bold text-slate-400">计</span>
              <span class="text-[13px] font-bold tabular-nums text-slate-950" :title="row.dueDate">{{ formatMonthDay(row.dueDate) }}</span>
            </div>
          </div>
          <div class="min-w-0 text-right" :aria-label="`${row.id} 到货进度`">
            <div class="mb-1 text-[10px] font-bold text-slate-400 xl:hidden">到货进度</div>
            <div class="flex flex-wrap items-center gap-x-2 gap-y-1">
              <div role="progressbar" aria-label="整单到货进度" :aria-valuenow="arrival.percent" class="h-1.5 min-w-10 flex-1 overflow-hidden rounded-full bg-slate-200">
                <span class="block h-full rounded-full bg-emerald-600 transition-all" :style="{ width: arrival.percent + '%' }"></span>
              </div>
              <span class="ml-auto text-[11px] font-semibold tabular-nums text-slate-700">{{ arrival.received }}</span>
            </div>
            <div v-if="arrival.remaining" class="mt-1 text-[10px] font-semibold tabular-nums text-red-600">待 {{ arrival.remaining }}</div>
            <div v-else class="mt-1 text-[10px] font-semibold text-emerald-700">已齐</div>
            <div v-if="fullyReservedReceiptOrders.has(row.id)" class="mt-1 text-[10px] font-semibold text-amber-700">待确认已占满</div>
          </div>
          <div class="min-w-0 text-left">
            <div class="mb-1 text-[10px] font-bold text-slate-400 xl:hidden">订单状态</div>
            <span class="inline-flex rounded-full px-2 py-0.5 text-[10px] font-bold ring-1 ring-inset" :class="toneClass(row.tone)">{{ row.status }}</span><div class="mt-1 whitespace-nowrap text-[10px] text-slate-500">领用：{{ usageLabel(row.id) }}</div>
          </div>
          <div class="min-w-0 text-left">
            <div class="mb-1 text-[10px] font-bold text-slate-400 xl:hidden">交期提醒</div>
            <span
              class="text-[11px] font-semibold"
              :class="orderDueReminder(row).level === 'OVERDUE' || orderDueReminder(row).level === 'TODAY' ? 'text-red-600' : orderDueReminder(row).level === 'DUE_SOON' ? 'text-amber-700' : 'text-slate-500'"
            >{{ orderDueReminder(row).label }}</span><p v-for="difference in supplierAcceptance(row.id)?.delivery_differences || []" :key="difference.order_line_id" class="mt-1 text-[10px] font-semibold" :class="difference.difference_days > 0 ? 'text-red-600' : 'text-amber-700'">{{ difference.packaging_type }}承诺 {{ difference.promised_date }}，比计划{{ difference.difference_days > 0 ? '晚' : '早' }} {{ Math.abs(difference.difference_days) }} 天</p>
          </div>
          <div class="col-span-2 flex flex-wrap items-center gap-2 xl:col-span-1" @click.stop>
            <button v-if="canReviewSupplierDeliveries" type="button" :disabled="!apiConnected" class="inline-flex h-8 items-center justify-center gap-1 whitespace-nowrap rounded-md bg-teal-700 px-3 text-[11px] font-bold text-white transition hover:bg-teal-800 disabled:opacity-40" :aria-label="`登记 ${row.id} 收料`" @click="openManualReceipt(row.id)"><Truck class="size-3.5" />登记收料</button>
            <button type="button" title="悬停预览完整明细，单击后保持显示" class="inline-flex h-8 items-center justify-center rounded-md border border-slate-200 bg-white px-2 text-[11px] font-bold text-slate-600 transition hover:border-teal-300 hover:bg-teal-50 hover:text-teal-700" :aria-label="`查看 ${row.id} 完整订单明细`" @mouseenter="previewOrderDetails(row.id)" @mouseleave="closeOrderDetailsPreview(row.id)" @focus="previewOrderDetails(row.id)" @blur="closeOrderDetailsPreview(row.id)" @click="openOrderDetails(row.id)">明细</button>
          </div>
        </div>
        <CartonReceiptPaperSelection v-if="canReviewSupplierDeliveries && expandedReceiptSources.includes(`REGULAR:${row.id}`) && pendingReceiptPaperCount(`REGULAR:${row.id}`) > 1 && receiptEntryMode === 'MANUAL' && !currentReceipt && !showReceiptDialog" :order="manualReceiptOrders.find(order => order.order_no === row.id)!" :drafts="receiptLines.filter(line => line.manualSourceKey === `REGULAR:${row.id}`)" :disabled="savingReceipt" @select="selectReceiptPaper" />
        </article>
        </template>
        <p v-if="!pendingReceiptEntries.length" class="py-10 text-center text-sm text-slate-500">{{ backendLoading ? '正在加载待收订单…' : '当前没有符合条件的待收订单。只有已确认锁定或部分收料的订单会显示在这里。' }}</p>
      </div>
    </article>

    <CartonSupplierReceiving v-if="receiptPage === 'SUPPLIER'" :ref="elements.supplierReceivingRef" v-model:search="globalSearch" :mobile="mobileWorkspace === 'receive'" :hide-search="true" :responsibility-scope="receiptViewScope" :factory-id="selectedFactoryId" :shipment-id="typeof route.query.shipment === 'string' ? route.query.shipment : undefined" :receipt-entry-papers="supplierReceiptEntryPapers" @changed="refreshDemo" @reverse="openSupplierReceiptReversal" @create-order="orderFromSupplierDelivery" @clear-focus="clearSupplierReceiptFocus" />

    <CartonReceiptHistory v-if="receiptPage === 'HISTORY'" :factory-id="selectedFactoryId" :responsibility-scope="receiptViewScope" :customers="customerRecords" :search="globalSearch" :customer="selectedCustomer" :refresh-key="inventoryReportRefreshKey" :can-correct="canCorrectReceipt" :start-pending="receiptHistoryStartsPending" @detail="showReceiptDetails($event, true)" @correct="openReceiptCorrection" @register="openReceiptHistoryDocument($event, true)" @clear="clearReceiptHistoryFilters" @customer="selectedCustomer = $event">
      <template #tools>
        <button type="button" :disabled="!apiConnected" class="carton-workspace-button" @click="openPriceCorrection('')">{{ canReviewSupplierDeliveries ? '核价 / 改价' : '查看价格记录' }}</button>
      </template>
    </CartonReceiptHistory>
  </section>
</template>

<style scoped>
@media (min-width: 1280px) {
  .receipt-order-ledger-grid {
    grid-template-columns:
      minmax(0, 0.65fr)
      minmax(0, 0.6fr)
      minmax(0, 0.95fr)
      minmax(0, 0.7fr)
      minmax(0, 0.95fr)
      minmax(0, 0.75fr)
      8.75rem
      6rem
      6.25rem
      9rem;
  }
}
</style>
