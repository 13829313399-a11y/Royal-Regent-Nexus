<script setup lang="ts">
import CartonPrintSplitInfo from '@/components/CartonPrintSplitInfo.vue'
import CartonSplitReceiptReview from '@/components/CartonSplitReceiptReview.vue'
import CartonReceiptAllocations from '@/components/CartonReceiptAllocations.vue'
import { AlertTriangle, CheckCircle2, ShieldCheck, X, ArrowRight } from '@lucide/vue'
import { DialogRoot, DialogOverlay, DialogContent, DialogTitle, DialogDescription, DialogClose } from 'reka-ui'
import type { ReceiptEntryDialogModel } from '@/views/CartonProcurementView.vue'

const props = defineProps<{ model: ReceiptEntryDialogModel }>()
const {
  showReceiptDialog, blockedManualReceiptOrders, restoreReceiptFocus, receiptEntryMode,
  manualReceiptDialogSelection, blockedReceiptLoading, blockingReceiptPapers,
  receiptQuantityLabel, blockedReceiptIncomplete, openBlockedReceiptHistory,
  receiptDeliveryNoteNo, currentReceipt, savingReceipt, receiptFeedbackTone,
  receiptFeedbackMessage, receiptDeliveryDate, receiptAcceptanceDate, receiptLocationsError,
  receiptLocationsLoading, availableReceiptLocations, loadReceiptLocations,
  receiptCorrectionNote, manualReceiptSelection, selectedReceiptLines, receiptTotalLabel,
  manualReceiptWillCompleteOrder, manualReceiptOrders, manualReceiptOrderNos,
  receiptDialogRows, derivedManualReceipt, selectAllImportedArrival, selectReceiptPaper,
  activeCustomers, orderRecords, canReadMarks, isRegularOrder, openMarkLibrary,
  customerPoForLine, formatNumber, receiptLineEffectiveQuantity, receiptDialogLocations,
  selectedFactoryId, freeReplacement, clearReceiptZeroPriceChoice, receiptLineGrossQuantity,
  moneyReference, hasExplicitZeroReceiptPrice, usesWarehouseReceipt, updateReceiptActual,
  receiptEffectiveLabel, receiptReplacementNeedsReview, receiptReplacementOptions,
  changeReceiptReplacement, removeAdHocReceiptLine, hasReceiptSplits, splitReceiptLines,
  splitReceiptConfirmation, saveReceiptFeedback, confirmingReceipt, confirmCurrentReceipt,
  receiptConfirmButtonLabel, elements,
} = props.model
</script>

<template>
  <DialogRoot v-model:open="showReceiptDialog">
    <DialogOverlay class="fixed inset-0 z-[70] bg-slate-950/45" />
    <DialogContent class="receipt-entry-dialog fixed left-1/2 top-1/2 z-[71] flex max-h-[94dvh] w-[calc(100%-2rem)] -translate-x-1/2 -translate-y-1/2 flex-col overflow-hidden rounded-2xl bg-white shadow-2xl" :class="blockedManualReceiptOrders.length ? 'max-w-3xl' : 'max-w-[1440px]'" @interact-outside.prevent @close-auto-focus="restoreReceiptFocus">
      <div class="flex shrink-0 items-start justify-between gap-4 border-b border-slate-200 px-4 py-3 sm:px-5">
        <div><DialogTitle class="text-lg font-bold text-slate-950">{{ receiptEntryMode === 'UNORDERED' ? '无落单入库' : receiptEntryMode === 'MANUAL' ? '人工录入订单收料' : '送货单收料反馈' }}</DialogTitle><DialogDescription class="mt-1 text-sm text-slate-500">{{ blockedManualReceiptOrders.length ? '请先处理占用余量的待确认收料单。' : manualReceiptDialogSelection ? '每次填写一张送货单，可勾选多种纸品。同单分次录入时填写原单号及原送货日期，只勾选尚未登记的纸品。' : '核对送货信息、单价、数量及仓位，点击确认入库后立即更新库存。' }}</DialogDescription></div>
        <DialogClose as-child><button type="button" aria-label="关闭收料录入" class="rounded-lg p-2 text-slate-500 hover:bg-slate-100"><X class="size-5" /></button></DialogClose>
      </div>
      <div data-testid="receipt-entry-body" class="min-h-0 min-w-0 space-y-3 overflow-y-auto p-3 sm:p-4">
        <section v-if="blockedManualReceiptOrders.length" aria-labelledby="carton-receipt-blocked-heading" class="space-y-3 rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-950 sm:p-5">
          <h2 id="carton-receipt-blocked-heading" class="flex items-start gap-2 font-bold"><AlertTriangle class="mt-0.5 size-4 shrink-0" aria-hidden="true" />当前所选订单的剩余待收数量已全部被待确认收料单占用</h2>
          <p>已到货就确认原单入库。原单录错时，作废后重新登记。</p>
          <p v-if="blockedReceiptLoading" role="status">正在查找占用余量的收料单…</p>
          <ul v-else-if="blockingReceiptPapers.length" class="divide-y divide-amber-100 rounded-lg border border-amber-200 bg-white px-3" aria-label="占用余量的待确认收料单">
            <li v-for="{ receipt, lines } in blockingReceiptPapers" :key="receipt.id" class="flex flex-wrap justify-between gap-x-5 gap-y-1 py-2">
              <span class="min-w-0 break-all"><strong>{{ receipt.delivery_note_no ? `送货单 ${receipt.delivery_note_no}` : receipt.receipt_no }}</strong><span v-if="receipt.delivery_note_no" class="ml-2 text-xs text-slate-600">收料单 {{ receipt.receipt_no }}</span></span>
              <span class="text-xs leading-5"><span v-for="line in lines" :key="line.id" class="mr-3 inline-block">{{ line.packaging_type }} {{ receiptQuantityLabel(Number(line.effective_quantity)) }} {{ line.unit }}</span></span>
            </li>
          </ul>
          <p v-if="!blockedReceiptLoading && (blockedReceiptIncomplete || !blockingReceiptPapers.length)" class="text-xs">此处未列出全部原单，请到收料历史核对。</p>
          <button type="button" class="inline-flex min-h-9 items-center gap-2 rounded-lg bg-teal-700 px-3 py-2 text-xs font-bold text-white hover:bg-teal-800 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-700" @click="openBlockedReceiptHistory">
            前往收料历史处理 <ArrowRight class="size-4" aria-hidden="true" />
          </button>
        </section>
        <template v-else>
        <div class="receipt-document-fields grid min-w-0 gap-3 rounded-xl border border-slate-200 bg-slate-50 p-3 sm:grid-cols-3">
          <label class="space-y-1.5"><span class="text-sm font-bold text-slate-600">送货单号 *</span><input :ref="elements.manualDeliveryNoteInput" v-model="receiptDeliveryNoteNo" :disabled="Boolean(currentReceipt) || savingReceipt" aria-label="人工送货单号" :aria-invalid="receiptFeedbackTone === 'error' && receiptFeedbackMessage.includes('送货单号')" placeholder="例如 DN26081001" class="h-11 w-full rounded-lg border bg-white px-3 font-mono outline-none focus:border-blue-500" :class="receiptFeedbackTone === 'error' && receiptFeedbackMessage.includes('送货单号') ? 'border-red-400 ring-2 ring-red-100' : 'border-slate-200'" @input="receiptFeedbackMessage = ''"></label>
          <label class="space-y-1.5"><span class="text-sm font-bold text-slate-600">送货日期 *</span><input :ref="elements.manualDeliveryDateInput" v-model="receiptDeliveryDate" :disabled="Boolean(currentReceipt) || savingReceipt" aria-label="人工送货日期" type="date" class="h-11 w-full rounded-lg border border-slate-200 bg-white px-3 outline-none focus:border-blue-500"></label>
          <label class="space-y-1.5"><span class="text-sm font-bold text-slate-600">实际验收日期 *</span><input :ref="elements.manualAcceptanceDateInput" v-model="receiptAcceptanceDate" :disabled="Boolean(currentReceipt) || savingReceipt" aria-label="实际验收日期" type="date" class="h-11 w-full rounded-lg border border-slate-200 bg-white px-3 outline-none focus:border-blue-500"><span class="block text-xs text-slate-500">{{ currentReceipt && !receiptAcceptanceDate ? '历史未记录，须核实实际验收日期。' : '按实际验收日期归属供应商对账月份，与下单、送货及记账时间分别记录。' }}</span></label>
        </div>
        <div v-if="!currentReceipt && (receiptLocationsLoading || receiptLocationsError || !availableReceiptLocations.length)" data-testid="receipt-location-status" :role="receiptLocationsError ? 'alert' : 'status'" class="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs">
          <span :class="receiptLocationsError ? 'text-red-700' : 'text-slate-600'">{{ receiptLocationsLoading ? '正在读取本厂入库仓位…' : receiptLocationsError ? `仓位读取失败：${receiptLocationsError}。已填数量保留，请重试。` : '当前厂区暂无可用仓位，请刷新或到基础资料核对仓位是否已启用。' }}</span>
          <button type="button" aria-label="刷新本单入库仓位" :disabled="receiptLocationsLoading || savingReceipt" class="shrink-0 font-semibold text-teal-700 underline disabled:opacity-50" @click="loadReceiptLocations">刷新仓位</button>
        </div>
        <div class="flex flex-wrap gap-x-6 gap-y-2 text-sm text-slate-600">
          <p v-if="receiptCorrectionNote" class="w-full text-amber-700">{{ receiptCorrectionNote }} <span v-if="!currentReceipt">本次使用带“更正”后缀的新登记号，请核对后确认入库。</span></p>
          <span v-if="receiptEntryMode === 'MANUAL'">已选订单 <strong>{{ manualReceiptSelection.length }} 张</strong></span><span>本次明细 <strong>{{ selectedReceiptLines.length }} 行</strong></span><span>实收入库<strong class="text-teal-700">{{ receiptTotalLabel('effective') }}</strong></span>
          <span v-if="receiptEntryMode === 'MANUAL' && selectedReceiptLines.length && !currentReceipt" :class="manualReceiptWillCompleteOrder ? 'text-emerald-700' : 'text-amber-700'">{{ manualReceiptWillCompleteOrder ? '全部收齐，确认后自动完成' : '分批收料，未收齐的订单继续待收' }}</span>
        </div>
        <template v-for="printOrder in manualReceiptOrders.filter(order => order.print_split && manualReceiptOrderNos.includes(order.order_no))" :key="printOrder.id"><CartonPrintSplitInfo :info="printOrder.print_split!" :factory="printOrder.factory_id" /></template>
      <div class="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
        <div class="border-b border-slate-200 px-4 py-3">
          <div class="flex items-center justify-between gap-3"><h2 class="font-bold text-slate-950">收料反馈明细</h2></div>
          <p v-if="receiptEntryMode === 'UNORDERED'" class="mt-2 text-sm text-slate-600">供应商沿用当前厂区配置；客户、合同、货号可空，确认后计入供应商月结。</p>
          <p v-if="receiptEntryMode === 'UNORDERED'" class="mt-1 text-sm text-teal-700">请填写大于 0 的入库单价，按实际验收日期计入供应商月结。</p>
          <p v-else-if="receiptDialogRows.some(derivedManualReceipt)" class="mt-1 text-sm text-teal-700">确认入库前须填写单价。价格未定时，填 0 并选择「暂未定价」。</p>
          <p v-else class="mt-1 text-sm text-teal-700">请核对本次入库单价；采购单为 CNY 时优先带入东康送货单的有效单价，缺价或币种不同时带入采购单价。零单价可入库，请区分免费赠送与暂未定价。</p>
          <p class="mt-1 text-sm text-slate-500">实收入库 = {{ receiptDialogRows.every(row => derivedManualReceipt(row)) ? '本次送货数量' : '实收' }} − 破损 − 拒收 − 其他不可用；核对后确认入库，未入库的需求继续待收。</p>
          <button v-if="receiptEntryMode === 'IMPORT' && !currentReceipt" type="button" :disabled="savingReceipt" class="mt-2 rounded-lg border border-teal-300 bg-teal-50 px-3 py-1.5 text-xs font-bold text-teal-800 disabled:opacity-40" @click="selectAllImportedArrival">本单全部到齐</button>
        </div>
        <div class="min-w-0">
          <table data-testid="receipt-review-table" class="receipt-review-table w-full text-left">
            <thead class="sr-only">
              <tr><th v-if="manualReceiptDialogSelection" class="px-3 py-3 whitespace-nowrap">本次收料</th><th class="px-4 py-3">合同 / 货号</th><th class="px-4 py-3">纸品类型 / 纸质 / 规格</th><th class="px-4 py-3 text-right">送货数量 / 入库仓位</th><th class="px-4 py-3 text-center">单价 / 单位 *</th><th v-if="receiptDialogRows.some(row => !derivedManualReceipt(row))" class="px-3 py-3 text-right">实收</th><th class="px-3 py-3 text-right">破损</th><th class="px-3 py-3 text-right">拒收</th><th class="px-3 py-3 text-right">其他不可用</th><th class="px-4 py-3 text-right">实收入库</th><th class="px-4 py-3">来源</th></tr>
            </thead>
            <tbody class="divide-y divide-slate-100">
              <tr v-for="row in receiptDialogRows" :key="row.id" class="receipt-review-row" :class="{ 'has-paper-selection': manualReceiptDialogSelection, 'bg-slate-50/70': row.selectedForReceipt === false, 'derived-manual-quantity': derivedManualReceipt(row) }">
                <td v-if="manualReceiptDialogSelection" class="receipt-paper-select"><input type="checkbox" :aria-label="`选择纸品 ${row.orderLineId}`" :checked="row.selectedForReceipt !== false" :disabled="savingReceipt" class="size-4 accent-teal-600" @change="selectReceiptPaper(row.id, ($event.target as HTMLInputElement).checked)"></td>
                <td class="receipt-paper-identity" data-label="合同 / 货号">
                  <div v-if="row.sourceType === 'AD_HOC'" class="w-52 space-y-1.5">
                    <span class="inline-flex rounded-full bg-amber-50 px-2 py-0.5 text-[9px] font-bold text-amber-800 ring-1 ring-inset ring-amber-200">{{ row.unorderedReceipt ? '无落单入库' : '非正式 / 打板收料' }}</span>
                    <select v-if="!row.unorderedReceipt" v-model="row.customerCode" :aria-label="`${row.id} 客户`" :disabled="Boolean(currentReceipt) || savingReceipt || row.selectedForReceipt === false" class="h-8 w-full rounded-md border border-slate-200 bg-white px-2 text-xs outline-none focus:border-amber-500 disabled:bg-slate-50"><option value="">请选择客户 *</option><option v-for="customer in activeCustomers" :key="customer.id" :value="customer.customer_code">{{ customer.customer_name }}</option></select>
                    <input v-model="row.contractNo" :aria-label="`${row.id} 合同或来源号`" :disabled="Boolean(currentReceipt) || savingReceipt || row.selectedForReceipt === false" :placeholder="row.unorderedReceipt ? '合同号（可空）' : '合同/打板来源号（可空）'" class="h-8 w-full rounded-md border border-slate-200 px-2 font-mono text-xs outline-none focus:border-amber-500 disabled:bg-slate-50">
                    <input v-model="row.itemNo" :aria-label="`${row.id} 货号`" :disabled="Boolean(currentReceipt) || savingReceipt || row.selectedForReceipt === false" :placeholder="row.unorderedReceipt ? '货号（可空）' : '货号 *'" class="h-8 w-full rounded-md border border-slate-200 px-2 font-mono text-xs outline-none focus:border-amber-500 disabled:bg-slate-50">
                  </div>
                  <div v-else class="space-y-1">
                    <div class="break-all font-mono text-sm font-semibold">{{ row.contractNo || '—' }}</div>
                    <div class="text-xs text-slate-500">{{ orderRecords.find(order => order.lines.some(line => line.id === row.orderLineId))?.customer_name }} · {{ row.orderNo }}</div>
                    <button v-if="canReadMarks && row.manualSourceKey?.startsWith('REGULAR:') && !isRegularOrder(row.manualSourceKey.slice(8))" type="button" class="text-xs text-teal-700 underline" :disabled="savingReceipt" @click="openMarkLibrary">箱唛资料库</button>
                    <div v-if="customerPoForLine(row.orderLineId)" class="break-all text-xs text-teal-700">客户 PO {{ customerPoForLine(row.orderLineId) }}</div>
                    <div class="break-all font-mono text-xs text-slate-500">货号 {{ row.itemNo || '—' }}</div>
                  </div>
                </td>
                <td class="receipt-paper-material" data-label="纸品类型 / 纸质 / 规格">
                  <div v-if="row.sourceType === 'AD_HOC'" class="w-48 space-y-1.5">
                    <input v-model="row.packagingType" :aria-label="`${row.id} 纸品类型`" :disabled="Boolean(currentReceipt) || savingReceipt || row.selectedForReceipt === false" placeholder="纸品类型 *" class="h-8 w-full rounded-md border border-slate-200 px-2 text-xs outline-none focus:border-amber-500 disabled:bg-slate-50">
                    <input v-model="row.paperQuality" :aria-label="`${row.id} 纸质`" :disabled="Boolean(currentReceipt) || savingReceipt || row.selectedForReceipt === false" placeholder="纸质 *" class="h-8 w-full rounded-md border border-slate-200 px-2 text-xs outline-none focus:border-amber-500 disabled:bg-slate-50">
                    <input v-model="row.specification" :aria-label="`${row.id} 规格`" :disabled="Boolean(currentReceipt) || savingReceipt || row.selectedForReceipt === false" placeholder="规格 *" class="h-8 w-full rounded-md border border-slate-200 px-2 text-xs outline-none focus:border-amber-500 disabled:bg-slate-50">
                    <label v-if="row.unorderedReceipt" class="flex items-center gap-2 text-xs text-slate-600">尺寸单位<select v-model="row.dimensionUnit" :aria-label="`${row.id} 尺寸单位`" :disabled="Boolean(currentReceipt) || savingReceipt" class="h-8 flex-1 rounded-md border border-slate-200 bg-white px-2"><option value="cm">cm（厘米）</option><option value="in">inch</option></select></label>
                  </div>
                  <div v-else-if="orderRecords.some(order => order.lines.some(line => line.id === row.orderLineId && (!line.paper_quality || !line.specification)))" class="w-48 space-y-1.5">
                    <div class="font-semibold">{{ row.packagingType }}</div>
                    <input v-model="row.paperQuality" :aria-label="`${row.id} 纸质`" :disabled="Boolean(currentReceipt) || savingReceipt || row.selectedForReceipt === false || orderRecords.some(order => order.lines.some(line => line.id === row.orderLineId && Boolean(line.paper_quality)))" placeholder="补填纸质 *" class="h-8 w-full rounded-md border border-amber-300 px-2 text-xs">
                    <input v-model="row.specification" :aria-label="`${row.id} 规格`" :disabled="Boolean(currentReceipt) || savingReceipt || row.selectedForReceipt === false || orderRecords.some(order => order.lines.some(line => line.id === row.orderLineId && Boolean(line.specification)))" placeholder="补填规格 *" class="h-8 w-full rounded-md border border-amber-300 px-2 text-xs">
                    <p class="text-[10px] text-amber-700">历史资料待补齐，入库后保留记录</p>
                  </div>
                  <template v-else><div class="font-semibold">{{ row.description }}</div><div class="mt-0.5 text-xs text-slate-500">{{ row.specification }}</div></template>
                </td>
                <td class="receipt-delivered text-right" data-label="送货数量"><input v-if="receiptEntryMode === 'MANUAL' || row.sourceType === 'AD_HOC'" v-model.number="row.deliveryQuantity" :aria-label="`${row.id} 送货数量`" :disabled="Boolean(currentReceipt) || savingReceipt || row.selectedForReceipt === false" type="number" min="0" :max="derivedManualReceipt(row) ? row.remainingQuantity : undefined" step="0.0001" class="ml-auto block h-8 w-24 rounded-md border border-slate-200 px-2 text-right font-semibold outline-none focus:border-blue-500 disabled:bg-slate-50"><div v-else class="font-semibold tabular-nums">{{ row.deliveryQuantity }}</div><div v-if="derivedManualReceipt(row)" class="mt-0.5 text-[9px] text-slate-400">待收 {{ formatNumber(row.remainingQuantity) }}</div>
                  <div class="receipt-location mt-3 text-left">
                    <p class="mb-1.5 text-xs font-semibold text-slate-500">入库仓位</p>
                    <CartonReceiptAllocations v-model="row.allocations" :effective="receiptLineEffectiveQuantity(row)" :locations="receiptDialogLocations" :factory-id="selectedFactoryId" :disabled="Boolean(currentReceipt) || savingReceipt || row.selectedForReceipt === false" :locations-disabled="receiptLocationsLoading || !!receiptLocationsError" @created="loadReceiptLocations" />
                  </div>
                </td>
                <td class="receipt-price" data-label="单价 / 单位 *">
                  <div class="mx-auto w-28 text-center">
                    <div v-if="freeReplacement(row)" class="text-xs font-semibold text-teal-700">供应商责任 · 免费补货<br>应付 0，不计月结<span class="mt-1 block font-normal text-slate-500">库存成本沿用原补单出库成本</span></div><input v-else v-model.number="row.unitPrice" @input="clearReceiptZeroPriceChoice(row, $event)" :aria-label="`${row.id} 单价`" :disabled="Boolean(currentReceipt) || savingReceipt || row.selectedForReceipt === false" type="number" min="0" step="0.000001" :aria-required="row.selectedForReceipt !== false && receiptLineGrossQuantity(row) > 0" :aria-invalid="row.selectedForReceipt !== false && receiptLineEffectiveQuantity(row) > 0 && Number(row.unitPrice) < 0" placeholder="送货单单价，可为 0" class="block h-8 w-full rounded-md border border-slate-200 px-2 text-right text-xs outline-none focus:border-amber-500 disabled:bg-slate-50">
                    <div v-if="row.sourceType === 'AD_HOC'" class="mt-1 flex justify-center gap-1">
                      <select v-model="row.currency" :aria-label="`${row.id} 币种`" :disabled="Boolean(currentReceipt) || savingReceipt || row.selectedForReceipt === false" class="h-7 w-16 rounded border border-slate-200 bg-white px-1 text-[9px] disabled:bg-slate-50"><option value="CNY">CNY</option><option value="HKD">HKD</option><option value="USD">USD</option></select>
                      <input v-model="row.unit" :aria-label="`${row.id} 单位`" :disabled="Boolean(currentReceipt) || savingReceipt || row.selectedForReceipt === false" placeholder="单位" class="h-7 w-12 rounded border border-slate-200 px-1 text-[9px] disabled:bg-slate-50">
                    </div>
                    <div v-else class="mt-1 text-xs text-slate-500">{{ row.currency === 'CNY' ? '人民币 CNY' : row.currency }} / {{ row.unit }}</div><p v-if="!freeReplacement(row) && moneyReference(row.unitPrice, row.currency, 6)" class="mt-1 text-[10px] text-teal-700" title="基础资料设置的参考汇率，不改变收料原价">{{ moneyReference(row.unitPrice, row.currency, 6) }} / {{ row.unit }}</p>
                    <div v-if="row.deliveryUnitPrice && row.currency.toUpperCase() !== 'CNY'" class="mt-1 text-[10px] text-amber-700">送货单价按 CNY 识别；采购单为 {{ row.currency }}，已带采购单价，请核对</div>
                    <div v-else-if="row.deliveryUnitPrice && row.orderUnitPrice && row.deliveryUnitPrice !== row.orderUnitPrice" class="mt-1 text-[10px] text-amber-700">送货单 CNY {{ row.deliveryUnitPrice }} · 采购单 {{ row.currency }} {{ row.orderUnitPrice }}</div>
                    <label v-if="!row.unorderedReceipt && !freeReplacement(row) && hasExplicitZeroReceiptPrice(row)" class="mt-2 block text-xs text-amber-800">零价处理<select :value="row.zeroPriceKind ?? (derivedManualReceipt(row) ? '' : 'PENDING')" :aria-label="`${row.id} 零价处理`" :disabled="Boolean(currentReceipt) || savingReceipt" class="mt-1 h-8 w-full rounded border px-1" @change="row.zeroPriceKind = ($event.target as HTMLSelectElement).value as 'FREE' | 'PENDING'"><option v-if="derivedManualReceipt(row)" value="" disabled>请选择零价处理</option><option value="PENDING">暂未定价 · 后续核价</option><option value="FREE">{{ usesWarehouseReceipt ? '建议免费 · 待主管核定' : '免费赠送 · 应付 0' }}</option></select></label>
                  </div>
                </td>
                <td v-if="!derivedManualReceipt(row)" class="receipt-actual" data-label="实收"><input :value="row.receivedQuantity || ''" @input="updateReceiptActual(row, Number(($event.target as HTMLInputElement).value))" :aria-label="`${row.id} 实收`" :max="receiptEntryMode === 'MANUAL' ? row.remainingQuantity : undefined" step="0.0001" :disabled="Boolean(currentReceipt) || savingReceipt || row.selectedForReceipt === false" type="number" min="0" class="ml-auto block h-8 w-20 rounded-md border border-slate-200 px-2 text-right font-semibold outline-none focus:border-teal-500 disabled:bg-slate-50"></td>
                <td class="receipt-damaged" data-label="破损"><input v-model.number="row.damagedQuantity" :aria-label="`${row.id} 破损`" :disabled="Boolean(currentReceipt) || savingReceipt || row.selectedForReceipt === false" type="number" min="0" step="0.0001" class="ml-auto block h-8 w-20 rounded-md border border-slate-200 px-2 text-right outline-none focus:border-teal-500 disabled:bg-slate-50"></td>
                <td class="receipt-rejected" data-label="拒收"><input v-model.number="row.rejectedQuantity" :aria-label="`${row.id} 拒收`" :disabled="Boolean(currentReceipt) || savingReceipt || row.selectedForReceipt === false" type="number" min="0" step="0.0001" class="ml-auto block h-8 w-20 rounded-md border border-slate-200 px-2 text-right outline-none focus:border-teal-500 disabled:bg-slate-50"></td>
                <td class="receipt-unusable" data-label="其他不可用"><input v-model.number="row.unusableQuantity" :aria-label="`${row.id} 其他不可用`" :disabled="Boolean(currentReceipt) || savingReceipt || row.selectedForReceipt === false" type="number" min="0" step="0.0001" class="ml-auto block h-8 w-20 rounded-md border border-slate-200 px-2 text-right outline-none focus:border-teal-500 disabled:bg-slate-50"></td>
                <td class="receipt-effective text-right text-[14px] font-bold text-teal-700 tabular-nums" data-label="实收入库">{{ row.selectedForReceipt === false ? '—' : receiptEffectiveLabel(row) }}<span v-if="row.selectedForReceipt !== false" class="ml-1 text-xs font-normal">{{ row.unit }}</span></td>
                <td class="receipt-source" data-label="来源"><p v-if="receiptReplacementNeedsReview(row)" class="mb-2 text-xs text-red-600">历史补单收料未关联，请核对并冲销重录。</p><div v-if="receiptReplacementOptions(row).length && !currentReceipt" class="mb-2 min-w-0"><select v-model="row.replenishmentIssueId" :aria-label="`${row.id} 收料来源`" :disabled="savingReceipt || row.selectedForReceipt === false" class="h-8 w-full rounded border px-1 text-xs" @change="changeReceiptReplacement(row)"><option :value="undefined">普通采购收料</option><option v-for="option in receiptReplacementOptions(row)" :key="option.replenishment_issue_id" :value="option.replenishment_issue_id">{{ option.document_no }} · {{ option.responsibility === 'SUPPLIER' ? '供应商责任／免费' : '我方责任／计费' }} · 待补 {{ option.remaining_quantity }}</option></select><p class="mt-1 text-xs text-slate-500">普通货与不同补单请分开登记。</p></div><p v-if="row.replacementDocumentNo" class="mb-1 text-xs text-teal-700">{{ row.replacementDocumentNo }} · {{ freeReplacement(row) ? '免费补货' : '我方责任／计入月结' }}</p><span class="inline-flex whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-bold ring-1 ring-inset" :class="row.sourceType === 'AD_HOC' ? 'bg-amber-50 text-amber-800 ring-amber-200' : 'bg-violet-50 text-violet-700 ring-violet-200'">{{ row.sourceLabel }}</span><button v-if="row.sourceType === 'AD_HOC' && !currentReceipt" type="button" class="mt-2 block text-[9px] font-bold text-red-600" @click="removeAdHocReceiptLine(row.id)">移除此行</button></td>
              </tr>
              <tr v-if="receiptDialogRows.length === 0"><td :colspan="(manualReceiptDialogSelection ? 12 : 11) - (receiptDialogRows.some(row => !derivedManualReceipt(row)) ? 0 : 1)" class="px-4 py-12 text-center text-slate-400">{{ receiptEntryMode === 'MANUAL' ? '所选订单暂无待收纸品' : '没有找到匹配的送货明细' }}</td></tr>
            </tbody>
            <tfoot class="receipt-review-totals border-t border-slate-200 bg-slate-50 text-sm">
              <tr><td :colspan="(manualReceiptDialogSelection ? 12 : 11) - (receiptDialogRows.some(row => !derivedManualReceipt(row)) ? 0 : 1)" class="px-4 py-3"><div class="flex flex-wrap items-center gap-x-6 gap-y-2 tabular-nums"><strong>本次合计</strong><span>送货 <strong>{{ receiptTotalLabel('delivered') }}</strong></span><span v-if="receiptDialogRows.some(row => !derivedManualReceipt(row))">实收 <strong>{{ receiptTotalLabel('received') }}</strong></span><span class="text-red-600">不可用 <strong>{{ receiptTotalLabel('unusable') }}</strong></span><span class="text-teal-700">实收入库 <strong>{{ receiptTotalLabel('effective') }}</strong></span></div></td></tr>
            </tfoot>
          </table>
        </div>
      </div>
        </template>
      </div>
        <div v-if="!blockedManualReceiptOrders.length" class="flex shrink-0 flex-wrap items-center justify-between gap-3 border-t border-slate-200 bg-white px-4 py-3 sm:px-5">
          <div class="min-w-0 basis-full sm:basis-0 sm:flex-1">
            <CartonSplitReceiptReview v-if="hasReceiptSplits && currentReceipt?.status !== 'POSTED'" :factory="selectedFactoryId" :lines="splitReceiptLines" @update:confirmation="splitReceiptConfirmation = $event" />
            <p v-if="usesWarehouseReceipt" class="text-xs leading-5 text-amber-700">仓库记录价待供应商核实。确认入库后可在收料历史按送货单核对。</p>
            <p class="text-xs leading-5 text-slate-500">核对数量、单价和仓位后确认入库；填错可在历史台账冲销。</p>
            <div
              v-if="receiptFeedbackMessage"
              data-testid="receipt-save-feedback"
              role="alert"
              aria-live="polite"
              class="mt-2 flex items-start gap-2 rounded-lg border px-3 py-2 text-sm font-semibold leading-5"
              :class="receiptFeedbackTone === 'error' ? 'border-red-200 bg-red-50 text-red-700' : 'border-amber-200 bg-amber-50 text-amber-800'"
            >
              <AlertTriangle class="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
              <span>{{ receiptFeedbackMessage }}</span>
            </div>
          </div>
          <div class="flex w-full flex-wrap justify-end gap-2 sm:w-auto">
            <DialogClose as-child><button type="button" class="h-9 rounded-lg border border-slate-200 px-3 text-sm font-semibold text-slate-600">{{ receiptEntryMode === 'UNORDERED' ? '返回收料入库' : receiptEntryMode === 'MANUAL' ? '返回待收订单' : '返回导入结果' }}</button></DialogClose>
            <button v-if="!currentReceipt" type="button" :disabled="selectedReceiptLines.length === 0 || savingReceipt || hasReceiptSplits" class="inline-flex h-9 items-center gap-2 rounded-lg border border-teal-300 bg-white px-4 text-[12px] font-bold text-teal-700 disabled:cursor-not-allowed disabled:opacity-50" @click="saveReceiptFeedback">
              <CheckCircle2 class="size-4" />{{ savingReceipt ? '正在入库…' : '确认入库' }}
            </button>
            <button v-else type="button" :disabled="currentReceipt.status !== 'PENDING_CONFIRMATION' || confirmingReceipt || hasReceiptSplits" class="inline-flex h-9 items-center gap-2 rounded-lg bg-teal-700 px-4 text-[12px] font-bold text-white disabled:cursor-not-allowed disabled:opacity-50" @click="confirmCurrentReceipt">
              <ShieldCheck class="size-4" />{{ receiptConfirmButtonLabel }}
            </button>
          </div>
        </div>
    </DialogContent>
  </DialogRoot>
</template>

<style scoped>
.receipt-document-fields > label,
.receipt-document-fields input {
  min-width: 0;
}
.receipt-document-fields input {
  height: 2.5rem;
}
.receipt-review-table,
.receipt-review-table tbody,
.receipt-review-totals,
.receipt-review-totals tr,
.receipt-review-totals td {
  display: block;
  width: 100%;
}
.receipt-review-table { position: relative; }
.receipt-review-table thead { top: 0; left: 0; }
.receipt-review-row {
  position: relative;
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0.875rem 1rem;
  padding: 1rem;
}
.receipt-review-row > td {
  min-width: 0;
  align-self: start;
  overflow-wrap: anywhere;
}
.receipt-review-row > td[data-label]::before {
  display: block;
  margin-bottom: 0.375rem;
  color: #64748b;
  font-size: 0.75rem;
  font-weight: 600;
  line-height: 1rem;
  text-align: left;
  content: attr(data-label);
}
.receipt-paper-select {
  position: absolute;
  top: 1rem;
  left: 1rem;
}
.receipt-paper-identity,
.receipt-paper-material,
.receipt-source {
  grid-column: 1 / -1;
}
.receipt-paper-identity { order: 0; }
.has-paper-selection .receipt-paper-identity { padding-left: 1.75rem; }
.receipt-paper-material { order: 1; }
.receipt-source { order: 2; }
.receipt-delivered { order: 3; }
.receipt-price { order: 4; }
.receipt-actual { order: 5; }
.receipt-damaged { order: 6; }
.receipt-rejected { order: 7; }
.receipt-unusable { order: 8; }
.receipt-effective {
  order: 9;
  grid-column: 1 / -1;
  border-top: 1px solid #e2e8f0;
  padding-top: 0.75rem;
}
.receipt-review-row > td > input,
.receipt-price > div,
.receipt-paper-identity > div,
.receipt-paper-material > div {
  width: 100%;
  min-width: 0;
}
.receipt-review-row input:not([type='checkbox']),
.receipt-review-row select {
  min-width: 0;
  max-width: 100%;
  height: 2.25rem;
  font-size: 0.875rem;
}
.receipt-price > div { text-align: left; }
.receipt-location :deep(.min-w-64),
.receipt-location :deep(.min-w-40) { min-width: 0; }
.receipt-location :deep(.min-w-40) { flex: 1; }
.receipt-location :deep(input[aria-label='分仓入库数量']) { flex: 0 0 5rem; }
.receipt-location :deep(input[aria-label='仓库及仓位']) { font-size: 0.875rem; }
@media (min-width: 640px) {
  .receipt-review-row { grid-template-columns: repeat(3, minmax(0, 1fr)); }
  .receipt-paper-identity { grid-column: span 2; }
  .receipt-paper-material { grid-column: span 1; }
  .receipt-source { grid-column: 1 / -1; }
  .receipt-effective { grid-column: span 1; }
  .receipt-effective {
    border-top: 1px solid #e2e8f0;
    padding-top: 0.75rem;
  }
}
@media (min-width: 1024px) {
  .receipt-review-row { grid-template-columns: repeat(14, minmax(0, 1fr)); }
  .receipt-paper-identity { grid-column: span 4; }
  .receipt-paper-material { grid-column: span 7; }
  .receipt-source { grid-column: span 2; order: 3; }
  .receipt-effective { grid-column: span 1; order: 4; border-top: 0; padding-top: 0; }
  .receipt-delivered { grid-column: span 2; order: 5; }
  .derived-manual-quantity .receipt-delivered { grid-column: span 4; }
  .receipt-price { grid-column: span 4; order: 6; }
  .receipt-actual { grid-column: span 2; order: 7; }
  .receipt-damaged { grid-column: span 2; order: 8; }
  .receipt-rejected { grid-column: span 2; order: 9; }
  .receipt-unusable { grid-column: span 2; order: 10; }
}
</style>
