<script setup lang="ts">
import CartonSpecialOrderActions from '@/components/CartonSpecialOrderActions.vue'
import CartonOrderOperations from '@/components/CartonOrderOperations.vue'
import CartonOrderLedgerRow from '@/components/CartonOrderLedgerRow.vue'
import CartonFilterBar from '@/components/CartonFilterBar.vue'
import { Download, Plus, Send, ShieldCheck, Truck, Trash2, Upload, X, ChevronDown } from '@lucide/vue'
import { PopoverRoot, PopoverTrigger, PopoverPortal, PopoverContent } from 'reka-ui'
import DateRangeFilter from '@/components/DateRangeFilter.vue'
import CartonSelectionSummary from '@/components/CartonSelectionSummary.vue'
import type { OrderLedgerTabModel } from '@/views/CartonProcurementView.vue'

const props = defineProps<{ model: OrderLedgerTabModel }>()
const {
  specialOnlyAccess, customerViewScope, responsibilities,
  selectedDemandFile, orderImportMenuOpen, apiConnected, orderImportTrigger, orderImportKind,
  canIssuePurchaseOrders, openOrderImport, pendingRegularImport, canCreateSpecial,
  pendingDemandImport, newOrderEntryOpen, showOrderModal,
  specialDialogOpen, startNewOrder, orderDueSummary, orderDueFilter, backendLoading,
  pageReadErrors, secondaryOrderFilters, scheduleDifferenceOnly, collaborationFilter,
  collaborationOptions, orderDateRange, orderSort, clearOrderFilters, canDeleteOrders,
  orderStatusFilter, unifiedKind, selectedCustomer, customerFilterOptions, orderStatusOptions,
  unifiedSelectionCount, selectedUnifiedSummary, visibleUnifiedIds, clearUnifiedSelection,
  removeUnifiedSelection, selectedSubmittableOrderCount, submittingSupplierOrder,
  openBulkSubmitSupplierOrders, selectedOrderNos,
  issuingSelectedPurchaseOrders, issueSelectedPurchaseOrders, exportingSelectedOrders,
  exportSelectedPurchaseOrders, canBatchAppend, batchAppendOpen, pendingAppend,
  selectedOrdersCanCancel, cancellingOrder, openBulkCancelOrders, selectedOrdersCanDelete,
  deletingOrders, openBulkDeleteOrders, combinedPurchaseOrderMessage,
  combinedPurchaseOrderTone, allVisibleOrdersSelected, displayedUnifiedEntries,
  toggleVisibleOrders, ledgerDisplayRows, splitChildRow, ledgerRow, toggleLedgerSelection,
  heldMaterialCorrection, correctionOrderNo, showSupplierAcceptanceInLedger,
  supplierAcceptanceDescription, supplierAcceptanceTone, supplierAcceptanceShortLabel,
  supplierAcceptance, openSpecialDetails, previewSpecialDetails, closeSpecialDetailsPreview,
  openOrderSplit, canEditConfirmedOrder, openSubmitSupplierOrder, canReceiveOrder,
  openManualReceipt, openPurchaseOrderDialog, canEditDraft, canAppendOrder,
  canReduceSubmittedOrder, canReplenishOrder, splitEntryVisible, materialCorrectionEntry,
  openOrderMoreMenu, openEditOrderModal, isRegularOrder, mergeOrderNo, savingOrder,
  copyOrderInformation, canManageRush, openRushDialog, canAdjustOrderDates,
  openDateAdjustment, replenishing, openReplenishOrder, switchQuantityTab,
  canWriteCartonInventory, responsibleForOrder, orderRecords, openUndoReplenishment,
  canReturnOrder, openOrderStockReturn, showDeleteOrder, canCancelUnreceivedOrder,
  openCancelOrder, canDeleteOrder, orderDeleteHint, openDeleteOrder, previewOrderDetails,
  closeOrderDetailsPreview, openOrderDetails, orderReadPending, orderTotal, orderPage,
  orderPageCount, orderPageSize, ledgerSplitChildren, elements,
} = props.model
</script>

<template>
  <section class="space-y-4">
    <div class="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white px-4 py-3 shadow-sm">
      <div class="flex min-w-0 flex-wrap items-center gap-3">
        <h2 class="font-bold text-slate-950">纸箱订单台账</h2>
        <label v-if="!specialOnlyAccess" class="flex min-w-0 flex-wrap items-center gap-2 text-xs font-semibold">客户范围<select v-model="customerViewScope" aria-label="查看客户范围" title="操作仍需客户授权；授权在基础资料设置" class="h-9 max-w-full rounded-lg border bg-white px-2"><option value="OWN">{{ responsibilities.unrestricted ? '本厂客户（统筹）' : '我负责的 + 未认领' }}</option><option value="ALL">全部客户（含其他人负责的）</option></select></label>
      </div>
      <div class="flex flex-wrap items-center gap-2">
        <input :ref="elements.demandFileInput" type="file" accept=".xlsx" class="hidden" aria-label="选择样板杂单新建需求文件" @change="selectedDemandFile">
        <PopoverRoot v-if="canIssuePurchaseOrders || canCreateSpecial" v-model:open="orderImportMenuOpen">
          <PopoverTrigger as-child><button type="button" class="inline-flex h-9 items-center gap-2 rounded-lg border border-slate-200 bg-white px-3 text-xs font-semibold disabled:opacity-40" :disabled="!apiConnected" aria-label="订单导入入口" @click="orderImportTrigger = $event.currentTarget as HTMLButtonElement"><Upload class="size-4" />导入 / 模板<ChevronDown class="size-3" /></button></PopoverTrigger>
          <PopoverPortal><PopoverContent @close-auto-focus="event => { if (orderImportKind) event.preventDefault() }" align="end" :side-offset="6" :collision-padding="8" class="z-[75] w-60 max-w-[calc(100vw-2rem)] rounded-xl border border-slate-200 bg-white p-2 shadow-xl">
            <button v-if="canIssuePurchaseOrders" type="button" :disabled="!apiConnected" class="w-full rounded-lg px-3 py-2.5 text-left text-xs font-semibold hover:bg-teal-50 disabled:opacity-40" @click="openOrderImport('REGULAR')">{{ pendingRegularImport ? '核对正单导入结果' : '导入正单' }}<span class="mt-1 block text-[11px] font-normal text-slate-500">新下正单 / 支持自有 Excel</span></button>
            <button v-if="canCreateSpecial" type="button" :disabled="!apiConnected" class="w-full rounded-lg px-3 py-2.5 text-left text-xs font-semibold hover:bg-teal-50 disabled:opacity-40" @click="openOrderImport('DEMAND')">{{ pendingDemandImport ? '核对需求导入结果' : '导入样板／杂单需求' }}<span class="mt-1 block text-[11px] font-normal text-slate-500">支持自有 Excel / 下载参考模板</span></button>
            <button v-if="canIssuePurchaseOrders" type="button" :disabled="!apiConnected" class="w-full rounded-lg px-3 py-2.5 text-left text-xs font-semibold hover:bg-teal-50 disabled:opacity-40" @click="openOrderImport('OPENING')">在途采购期初导入<span class="mt-1 block text-[11px] font-normal text-slate-500">切账前已下单、尚未收齐的采购单</span></button>
          </PopoverContent></PopoverPortal>
        </PopoverRoot>
        <PopoverRoot v-if="canIssuePurchaseOrders || canCreateSpecial" v-model:open="newOrderEntryOpen">
          <PopoverTrigger :disabled="!apiConnected" class="inline-flex h-9 items-center gap-2 rounded-lg bg-teal-700 px-3.5 text-xs font-bold text-white disabled:opacity-40" aria-label="新建订单"><Plus class="size-4" />新建订单<ChevronDown class="size-3" /></PopoverTrigger>
          <PopoverPortal><PopoverContent @close-auto-focus="event => { if (showOrderModal || specialDialogOpen) event.preventDefault() }" align="end" :side-offset="6" :collision-padding="8" aria-label="选择新建订单类型" class="z-[75] w-44 max-w-[calc(100vw-2rem)] rounded-xl border border-slate-200 bg-white p-2 shadow-xl">
            <button v-if="canIssuePurchaseOrders" type="button" :disabled="!apiConnected" aria-label="新建正单" class="w-full rounded-lg px-3 py-2.5 text-left text-xs font-semibold hover:bg-teal-50" @click="startNewOrder('PURCHASE')">正单</button>
            <button v-if="canCreateSpecial" type="button" :disabled="!apiConnected" aria-label="新建样板单" class="w-full rounded-lg px-3 py-2.5 text-left text-xs font-semibold hover:bg-teal-50 disabled:opacity-40" @click="startNewOrder('SAMPLE')">样板</button>
            <button v-if="canCreateSpecial" type="button" :disabled="!apiConnected" aria-label="新建杂单" class="w-full rounded-lg px-3 py-2.5 text-left text-xs font-semibold hover:bg-teal-50 disabled:opacity-40" @click="startNewOrder('WORKSHOP_MISC')">杂单</button>
          </PopoverContent></PopoverPortal>
        </PopoverRoot>
      </div>
    </div>

    <div aria-label="订单台账与筛选" class="rounded-xl border border-slate-200 bg-white shadow-sm">
    <div aria-label="订单交期提醒汇总" class="flex items-center overflow-x-auto whitespace-nowrap [&>button]:shrink-0 gap-2 rounded-t-xl border-b border-slate-200 bg-white px-4 py-3 text-xs">
      <span class="mr-1 font-semibold text-slate-600">计划交期</span>
      <button v-for="item in ([{ value: 'ALL', label: '全部交期' }, { value: 'OVERDUE', label: '逾期', count: orderDueSummary.overdue }, { value: 'TODAY', label: '今日', count: orderDueSummary.today }, { value: 'DUE_SOON', label: '未来 3 天', count: orderDueSummary.dueSoon }, { value: 'UPCOMING', label: '后续交期', count: orderDueSummary.upcoming }] as const)" :key="item.value" type="button" :aria-label="`按交期查看：${item.label}`" :aria-pressed="orderDueFilter === item.value" :disabled="backendLoading" class="inline-flex min-h-9 items-center gap-1.5 rounded-lg border px-3 font-semibold disabled:opacity-50" :class="orderDueFilter === item.value ? 'border-teal-700 bg-teal-700 text-white' : item.value === 'OVERDUE' && orderDueSummary.overdue > 0 ? 'border-red-200 bg-red-50 text-red-700' : 'border-slate-200 bg-white text-slate-600 hover:border-teal-300'" @click="orderDueFilter = item.value">{{ item.label }}<span v-if="'count' in item" class="tabular-nums">{{ ' ' + (backendLoading || pageReadErrors['订单台账'] ? '—' : item.count ?? '—') }}</span></button>
      <span class="text-[11px] text-slate-500">按当前筛选统计</span>
    </div>

    <CartonFilterBar label="订单筛选与批量操作" class="carton-order-filters" :active-more="secondaryOrderFilters">
      <label class="space-y-1"><span class="block text-[10px] font-bold text-slate-500">类型</span><select v-model="unifiedKind" aria-label="订单类型筛选" class="h-9 rounded-lg border bg-white px-3 text-xs"><option value="ALL">全部类型</option><option v-if="!specialOnlyAccess" value="PURCHASE">正单</option><option value="SAMPLE">样板</option><option value="WORKSHOP_MISC">杂单</option></select></label>
      <label v-if="!specialOnlyAccess" class="space-y-1"><span class="block text-[10px] font-bold text-slate-500">客户</span><select v-model="selectedCustomer" aria-label="客户筛选" class="h-9 rounded-lg border border-slate-200 bg-white px-3 text-[11px] font-semibold outline-none focus:border-teal-500"><option v-for="customer in customerFilterOptions" :key="customer" :value="customer">{{ customer }}</option></select></label>
      <label class="space-y-1"><span class="block text-[10px] font-bold text-slate-500">订单状态</span><select v-model="orderStatusFilter" aria-label="订单状态筛选" class="h-9 rounded-lg border border-slate-200 bg-white px-3 text-[11px] font-semibold outline-none focus:border-teal-500"><option v-for="option in orderStatusOptions" :key="option.id" :value="option.id">{{ option.label }}</option></select></label>
      <template #more>
        <label class="flex items-center gap-2 text-xs text-slate-600"><input v-model="scheduleDifferenceOnly" type="checkbox" aria-label="仅看与排期有差异" class="size-4 accent-teal-700">仅看与排期有差异</label>
        <label class="space-y-1"><span class="block text-[10px] font-bold text-slate-500">供应商接单</span><select v-model="collaborationFilter" aria-label="供应商接单状态筛选" class="h-9 rounded-lg border bg-white px-3 text-[11px]"><option v-for="option in collaborationOptions" :key="option.id" :value="option.id">{{ option.label }}</option></select></label>
        <div class="carton-filter-field space-y-1"><span class="block text-[10px] font-bold text-slate-500">下单日期</span><DateRangeFilter v-model="orderDateRange" label="订单下单日期筛选" /></div>
        <label class="space-y-1"><span class="block text-[10px] font-bold text-slate-500">排序</span><select v-model="orderSort" aria-label="订单排序" class="h-9 rounded-lg border border-slate-200 bg-white px-3 text-[11px] font-semibold outline-none focus:border-teal-500"><option value="DUE_ASC">交期由近到远</option><option value="DUE_DESC">交期由远到近</option><option value="ORDER_DESC">下单日期最新</option></select></label>
      </template>
      <template #actions>
        <button type="button" aria-label="清空筛选" @click="clearOrderFilters">清空筛选</button>
      </template>
      <template #footer>
  <p v-if="secondaryOrderFilters.length" aria-label="已设置的更多筛选" class="mt-2 text-xs leading-5 text-teal-800">{{ secondaryOrderFilters.join(' · ') }}</p>
  <p v-if="canDeleteOrders && orderStatusFilter === 'CANCELLED'" aria-label="已取消订单删除说明" class="mt-2 text-[11px] text-slate-600">已发布订单须完成供应商停止通知回执后才可删除，业务历史保留。</p>
      </template>
    </CartonFilterBar>

    <div aria-label="订单批量操作栏" class="min-h-[3.25rem] border-b border-slate-200 bg-white px-4 py-2">
      <div v-if="unifiedSelectionCount" role="group" aria-label="所选订单批量操作" class="flex flex-wrap items-center gap-3 xl:flex-nowrap">
        <CartonSelectionSummary class="min-w-0 flex-1" :rows="selectedUnifiedSummary" :visible-ids="visibleUnifiedIds" unit="张" @clear="clearUnifiedSelection" @remove="removeUnifiedSelection" />
        <div class="ml-auto flex flex-wrap items-center justify-end gap-2">
          <button v-if="canIssuePurchaseOrders" type="button" :disabled="!apiConnected || !selectedSubmittableOrderCount || submittingSupplierOrder" class="carton-workspace-button carton-button-primary" @click="openBulkSubmitSupplierOrders"><ShieldCheck class="size-3.5" />{{ submittingSupplierOrder ? '正在发送…' : `发给供应商（${selectedSubmittableOrderCount}）` }}</button>
          <button v-if="canIssuePurchaseOrders" type="button" :disabled="!apiConnected || !selectedOrderNos.length || issuingSelectedPurchaseOrders" title="适用于正单；样板和杂单在确认锁定后直接进入供应商协同" class="carton-workspace-button carton-button-primary" @click="issueSelectedPurchaseOrders"><Send class="size-3.5" />{{ issuingSelectedPurchaseOrders ? '生成中…' : `生成供应商采购单（${selectedOrderNos.length}）` }}</button>
          <button type="button" :disabled="!apiConnected || !selectedOrderNos.length || exportingSelectedOrders" :title="!apiConnected ? '后端未连接，当前订单不能导出' : '累计对账表不代表向供应商新增下单'" class="carton-workspace-button" @click="exportSelectedPurchaseOrders"><Download class="size-3.5" />{{ exportingSelectedOrders ? '合并生成中…' : '导出累计对账表' }}</button>
          <button v-if="canIssuePurchaseOrders" type="button" :disabled="!canBatchAppend" title="最多 100 张，逐纸品填写追加数量；所选订单须均可追加" class="carton-workspace-button" @click="batchAppendOpen = true"><Plus class="size-3.5" />{{ pendingAppend ? '核对追加结果' : `批量追加（${unifiedSelectionCount}）` }}</button>
          <button v-if="canIssuePurchaseOrders" type="button" :disabled="!apiConnected || !selectedOrdersCanCancel || cancellingOrder" title="取消所选符合条件且无执行记录的订单" class="carton-workspace-button" @click="openBulkCancelOrders"><X class="size-3.5" />批量取消</button>
          <button v-if="canDeleteOrders" type="button" :disabled="!selectedOrdersCanDelete || deletingOrders" title="主管或仓管可删除客户授权范围内的草稿或已完成取消回执的订单。已发布订单须先取消并由供应商确认收到停止通知。最多 100 张，全部校验通过后一次删除" class="carton-workspace-button" @click="openBulkDeleteOrders"><Trash2 class="size-3.5" />批量删除订单</button>
        </div>
      </div>
      <button v-else-if="canIssuePurchaseOrders && pendingAppend" type="button" :disabled="!canBatchAppend" class="carton-workspace-button" @click="batchAppendOpen = true">核对追加结果</button>
      <p v-else class="flex min-h-9 items-center text-xs text-slate-500">勾选订单后可批量操作</p>
      <p
        v-if="selectedOrderNos.length && (!apiConnected || combinedPurchaseOrderMessage)"
        role="status"
        aria-live="polite"
        class="mt-2 rounded-lg border px-3 py-1.5 text-[11px] font-semibold"
        :class="!apiConnected || combinedPurchaseOrderTone === 'error'
          ? 'border-red-200 bg-red-50 text-red-700'
          : combinedPurchaseOrderTone === 'success'
            ? 'border-emerald-200 bg-emerald-50 text-emerald-700'
            : 'border-blue-200 bg-blue-50 text-blue-700'"
      >
        {{ !apiConnected ? '后端未连接，当前订单不能导出；请刷新页面或重新登录后再试。' : combinedPurchaseOrderMessage }}
      </p>
    </div>

    <div aria-label="订单批量选择" class="border-b border-slate-100 bg-slate-50 px-4 py-2.5">
        <div class="flex min-h-10 items-center justify-between gap-3 xl:hidden">
          <label class="inline-flex min-h-10 cursor-pointer items-center gap-2.5 rounded-lg pr-2 text-[12px] font-bold text-slate-700 transition hover:bg-teal-50 hover:text-teal-700">
            <input
              type="checkbox"
              aria-label="全选当前订单结果"
              class="size-5 shrink-0 cursor-pointer accent-teal-600 disabled:cursor-not-allowed disabled:opacity-40"
              :checked="allVisibleOrdersSelected"
              :disabled="!displayedUnifiedEntries.length"
              @change="toggleVisibleOrders(($event.target as HTMLInputElement).checked)"
            >
            全选当前结果
          </label>
          <span class="rounded-lg bg-slate-100 px-3 py-2 text-[11px] font-bold text-slate-600">已选 {{ unifiedSelectionCount }} 张</span>
        </div>
        <div class="order-ledger-grid hidden min-h-9 items-center gap-x-3 text-[11px] font-bold tracking-wide text-slate-700 xl:grid">
          <label class="grid cursor-pointer grid-cols-[1.25rem_minmax(0,1fr)] items-center gap-x-1.5 rounded-lg py-1 transition hover:bg-teal-50 hover:text-teal-700">
            <input
              type="checkbox"
              aria-label="全选当前订单结果"
              class="size-5 shrink-0 cursor-pointer accent-teal-600 disabled:cursor-not-allowed disabled:opacity-40"
              :checked="allVisibleOrdersSelected"
              :disabled="!displayedUnifiedEntries.length"
              @change="toggleVisibleOrders(($event.target as HTMLInputElement).checked)"
            >
            <span class="text-left">下单日期</span>
          </label>
          <span class="text-left">客户</span>
          <span class="text-left">合同 / 单号</span>
          <span class="text-left">货号</span>
          <span class="text-left">纸品明细</span>
          <span class="truncate text-left" title="交期（客户 / 计划）">交期（客/计）</span>
          <span class="text-left">到货进度</span>
          <span class="text-left">订单状态</span>
          <span class="text-left">交期提醒</span>
          <span class="relative flex items-center justify-start"><span>操作</span><span class="absolute right-0 shrink-0 rounded-lg bg-slate-100 px-2.5 py-1.5 text-[10px] text-slate-600">已选 {{ unifiedSelectionCount }} 张</span></span>
        </div>
      </div>
      <template v-for="entry in displayedUnifiedEntries" :key="entry.order ? 'REGULAR:' + entry.order.id : 'SPECIAL:' + entry.special!.id">
      <CartonOrderLedgerRow v-for="display in ledgerDisplayRows(entry)" :key="display.key" :data-order-no="display.child ? undefined : entry.order?.id" :data-special-request="entry.special?.id" :data-split-child="display.child?.key" :data-source-order="display.child ? entry.order!.id : undefined" :row="display.child ? splitChildRow(entry, display.child) : ledgerRow(entry)" :child="!!display.child" :selectable="!display.child && !!entry.order" :selected="!display.child && !!entry.order && selectedOrderNos.includes(entry.order.id)" @select="value => !display.child && toggleLedgerSelection(entry, value)">
        <template #status><template v-for="row in entry.order ? [entry.order] : []" :key="row.id"><button v-if="heldMaterialCorrection(row.id)" type="button" class="mt-1 block max-w-full truncate text-left text-[10px] font-semibold text-amber-800" :title="heldMaterialCorrection(row.id)?.status === 'RETURNED' ? '资料更正退回核实' : '资料更正待供应商确认'" @click="correctionOrderNo = row.id">{{ heldMaterialCorrection(row.id)?.status === 'RETURNED' ? '资料更正退回核实' : '资料更正待供应商确认' }}</button>
            <div v-if="showSupplierAcceptanceInLedger(row.id)" class="mt-1 flex max-w-full items-center gap-1" :aria-label="`${row.id} 供应商接单状态`" :title="supplierAcceptanceDescription(row.id)"><span class="inline-block max-w-full truncate whitespace-nowrap rounded-full px-2 py-0.5 text-[10px] font-bold leading-4 ring-1 ring-inset" :class="supplierAcceptanceTone(row.id)">{{ supplierAcceptanceShortLabel(row.id) }}</span><span v-if="supplierAcceptance(row.id)?.status === 'PARTIAL'" class="shrink-0 text-[10px] tabular-nums text-sky-700">{{ supplierAcceptance(row.id)?.accepted_line_count }}/{{ supplierAcceptance(row.id)?.total_line_count }}</span></div></template></template>
        <template #reminders><template v-for="row in entry.order ? [entry.order] : []" :key="row.id"><p v-if="row.rush" class="mt-1 inline-flex max-w-full items-center rounded bg-red-50 px-1.5 py-0.5 text-[10px] font-bold leading-4 text-red-700 ring-1 ring-inset ring-red-200" :aria-label="`急单 ${row.id}`" :title="`急单 · ${row.rushReason || '优先处理'} · ${row.rushAcknowledged ? '供应商已收到' : '待供应商确认'}`"><span class="truncate whitespace-nowrap">急单 · {{ row.rushAcknowledged ? '已确认' : '待确认' }}</span><span class="sr-only"> · {{ row.rushReason || '优先处理' }} · {{ row.rushAcknowledged ? '供应商已收到' : '待供应商确认' }}</span></p><p v-for="difference in supplierAcceptance(row.id)?.delivery_differences || []" :key="difference.order_line_id" class="mt-1 truncate whitespace-nowrap text-[10px] font-semibold leading-4" :class="difference.difference_days > 0 ? 'text-red-600' : 'text-amber-700'" :title="`${difference.packaging_type}承诺 ${difference.promised_date}，比计划${difference.difference_days > 0 ? '晚' : '早'} ${Math.abs(difference.difference_days)} 天`">{{ difference.packaging_type }}承诺 {{ difference.promised_date.slice(5) }}（{{ difference.difference_days > 0 ? '晚' : '早' }}{{ Math.abs(difference.difference_days) }}天）<span class="sr-only">{{ difference.packaging_type }}承诺 {{ difference.promised_date }}，比计划{{ difference.difference_days > 0 ? '晚' : '早' }} {{ Math.abs(difference.difference_days) }} 天</span></p></template></template>
        <template #actions><CartonSpecialOrderActions v-if="entry.special" :request="entry.special" @action="openSpecialDetails(entry.special)" @preview="previewSpecialDetails(entry.special)" @close-preview="closeSpecialDetailsPreview(entry.special.id)" /><template v-for="row in entry.order ? [entry.order] : []" :key="row.id">                <div class="grid w-full grid-cols-[7.25rem_3.25rem_2.5rem] items-center justify-start gap-1 overflow-visible">
              <button v-if="display.child && canIssuePurchaseOrders && responsibleForOrder(row.id)" type="button" :disabled="!apiConnected" class="inline-flex h-8 w-full items-center justify-center whitespace-nowrap rounded-md border border-teal-300 px-2 text-[10px] font-bold text-teal-700" @click="openOrderSplit(row.id)">转为独立订单</button>
              <button v-else-if="display.child" type="button" :disabled="!apiConnected" class="inline-flex h-8 w-full items-center justify-center whitespace-nowrap rounded-md border border-slate-200 px-2 text-[10px] font-bold text-slate-700" @click="openOrderSplit(row.id)">查看拆分记录</button>
              <button v-else-if="canEditConfirmedOrder(row.id)" type="button" :disabled="!apiConnected || submittingSupplierOrder" class="inline-flex h-8 w-full items-center justify-center gap-1 whitespace-nowrap rounded-md bg-teal-700 px-2 text-[10px] font-bold text-white transition hover:bg-teal-800 disabled:opacity-40" :aria-label="`发送订单 ${row.id} 给供应商`" @click="openSubmitSupplierOrder(row.id)"><ShieldCheck class="size-3.5" />发给供应商</button>
              <button v-else-if="canReceiveOrder(row.id)" type="button" :disabled="!apiConnected" class="inline-flex h-8 w-full items-center justify-center gap-1 whitespace-nowrap rounded-md bg-teal-700 px-2 text-[10px] font-bold text-white transition hover:bg-teal-800 disabled:cursor-not-allowed disabled:bg-slate-300" :aria-label="`登记 ${row.id} 收料`" @click="openManualReceipt(row.id)"><Truck class="size-3.5" />登记收料</button>
              <button v-else-if="!specialOnlyAccess" type="button" :disabled="!apiConnected" class="inline-flex h-8 w-full items-center justify-center gap-1 whitespace-nowrap rounded-md bg-teal-700 px-2 text-[10px] font-bold text-white transition hover:bg-teal-800 disabled:cursor-not-allowed disabled:bg-slate-300" :aria-label="`管理 ${row.id} 采购单`" @click="openPurchaseOrderDialog(row.id)"><Download class="size-3.5" />采购单</button>

              <CartonOrderOperations v-if="canEditDraft(row.id) || canReceiveOrder(row.id) || canAppendOrder(row.id) || canReduceSubmittedOrder(row.id) || canReplenishOrder(row.id) || canIssuePurchaseOrders || splitEntryVisible(row.id) || materialCorrectionEntry(row.id)" :order-no="row.id" :open="openOrderMoreMenu === display.key" :disabled="!apiConnected" class="col-start-2 row-start-1" @update:open="openOrderMoreMenu = $event ? display.key : openOrderMoreMenu === display.key ? '' : openOrderMoreMenu" :actions="[
  { key: 'purchase-order', visible: !display.child && (canEditConfirmedOrder(row.id) || canReceiveOrder(row.id)) && canIssuePurchaseOrders, disabled: !apiConnected, aria: `管理 ${row.id} 采购单`, run: () => { openOrderMoreMenu = ''; openPurchaseOrderDialog(row.id) } },
  { key: 'correction', visible: !canEditDraft(row.id) && materialCorrectionEntry(row.id), disabled: !apiConnected, run: () => { openOrderMoreMenu = ''; correctionOrderNo = row.id } },
  { key: 'edit', visible: canEditDraft(row.id), disabled: !apiConnected, aria: `修改 ${row.id} 订单`, run: () => { openOrderMoreMenu = ''; openEditOrderModal(row.id) } },
  { key: 'merge', visible: isRegularOrder(row.id) && canEditConfirmedOrder(row.id), disabled: !apiConnected, aria: `合单 ${row.id}`, run: () => { openOrderMoreMenu = ''; mergeOrderNo = row.id } },
  { key: 'copy', visible: canIssuePurchaseOrders, disabled: !apiConnected || savingOrder, aria: `复制 ${row.id} 订单信息`, run: () => { copyOrderInformation(row.id) } },
  { key: 'split', visible: splitEntryVisible(row.id), disabled: !apiConnected, aria: `拆单 ${row.id}`, run: () => { openOrderSplit(row.id) } },
  { key: 'rush', visible: canManageRush(row.id), disabled: !apiConnected, hint: row.rush ? '取消催货标记' : '催货，让供应商优先处理这一单', aria: `${row.rush ? '取消' : '标记'} ${row.id} 催货`, run: () => { openOrderMoreMenu = ''; openRushDialog(row.id) } },
  { key: 'date', visible: canAdjustOrderDates(row.id), disabled: !apiConnected, aria: `调整 ${row.id} 交期`, run: () => { openDateAdjustment(row.id) } },
  { key: 'replenish', visible: canReplenishOrder(row.id), disabled: !apiConnected || replenishing, aria: `补单 ${row.id}`, run: () => { openOrderMoreMenu = ''; openReplenishOrder(row.id) } },
  { key: 'quantity', aria: `加减 ${row.id} 数量`, visible: canAppendOrder(row.id) || canReduceSubmittedOrder(row.id), run: () => { openOrderMoreMenu = ''; switchQuantityTab(row.id, canAppendOrder(row.id) ? 'append' : 'reduce') } },
  { key: 'undo-replenish', visible: canIssuePurchaseOrders && canWriteCartonInventory && responsibleForOrder(row.id) && !!orderRecords.find(item => item.order_no === row.id)?.undoable_replenishments?.length, run: () => openUndoReplenishment(row.id) },
  { key: 'return-stock', visible: canReturnOrder(row.id), disabled: !apiConnected, aria: `订单退货 ${row.id}`, run: () => { openOrderMoreMenu = ''; openOrderStockReturn(row.id) } },
  { key: 'cancel', visible: !showDeleteOrder(row.id) && canCancelUnreceivedOrder(row.id), disabled: !apiConnected || cancellingOrder, aria: `取消 ${row.id}`, run: () => { openOrderMoreMenu = ''; openCancelOrder(row.id) } },
  { key: 'delete', visible: showDeleteOrder(row.id), disabled: !apiConnected || !canDeleteOrder(row.id) || deletingOrders, hint: orderDeleteHint(row.id), aria: `删除订单 ${row.id}`, run: () => { openDeleteOrder(row.id) } }
  ]" />
              <button type="button" title="悬停预览完整明细，单击后保持显示" class="col-start-3 row-start-1 inline-flex h-8 w-full items-center justify-center whitespace-nowrap rounded-md border border-slate-200 bg-white text-[10px] font-bold text-slate-600 transition hover:border-teal-300 hover:bg-teal-50 hover:text-teal-700" :aria-label="`查看 ${row.id} 完整订单明细`" @mouseenter="previewOrderDetails(row.id)" @mouseleave="closeOrderDetailsPreview(row.id)" @focus="previewOrderDetails(row.id)" @blur="closeOrderDetailsPreview(row.id)" @click="openOrderDetails(row.id)">明细</button>
            </div></template></template>
      </CartonOrderLedgerRow>
      </template>
      <div v-if="displayedUnifiedEntries.length === 0" class="px-4 py-12 text-center text-slate-400" role="status">{{ orderReadPending ? '正在读取订单台账…' : pageReadErrors['订单台账'] ? '订单读取失败，请重试' : '没有符合当前筛选条件的订单' }}</div>
      <nav v-if="!orderReadPending && !pageReadErrors['订单台账']" aria-label="订单分页" class="flex items-center justify-end gap-3 border-t border-slate-200 px-4 py-3 text-xs">
        <span>共 {{ orderTotal }} 张 · 第 {{ orderPage }} / {{ orderPageCount }} 页 · 每页 {{ orderPageSize }} 张<span v-if="displayedUnifiedEntries.some(entry => ledgerSplitChildren(entry).length)"> · 拆分子单随原单展示，不重复计采购数</span></span>
        <button type="button" :disabled="backendLoading || orderPage <= 1" class="rounded border px-3 py-1 disabled:opacity-40" @click="orderPage--">上一页</button>
        <button type="button" :disabled="backendLoading || orderPage >= orderPageCount" class="rounded border px-3 py-1 disabled:opacity-40" @click="orderPage++">下一页</button>
      </nav>
    </div>

  </section>
</template>

<style scoped>
@media (min-width: 1280px) {
  .order-ledger-grid {
    grid-template-columns:
      minmax(0, 0.65fr)
      minmax(4.25rem, 0.45fr)
      minmax(0, 0.78fr)
      minmax(0, 0.55fr)
      minmax(0, 0.85fr)
      minmax(0, 0.54fr)
      7.75rem
      7.5rem
      7.5rem
      14.5rem;
  }
}

.carton-order-filters :deep(.carton-filter-fields) { grid-template-columns:repeat(3,minmax(0,1fr)); }
.carton-order-filters :deep(.carton-filter-extra) { grid-template-columns:repeat(4,minmax(0,1fr)); }
@media(max-width:639px) { .carton-order-filters :deep(.carton-filter-fields) { grid-template-columns:repeat(2,minmax(0,1fr)); } }
</style>
