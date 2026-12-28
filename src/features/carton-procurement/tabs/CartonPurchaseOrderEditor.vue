<script setup lang="ts">
import { masterDueRules } from '@/api/cartonMaster'
import { outerCount } from '@/features/carton-procurement/packagingMatch'
import { reusableQuantityRule } from '@/features/carton-procurement/paperQuantity'
import { showPaperWeightInputs } from '@/features/carton-procurement/paperCatalog'
import { CARTON_REASON_PRESETS } from '@/features/carton-procurement/reasonPresets'
import CartonOrderMainFields from '@/components/CartonOrderMainFields.vue'
import CartonOrderPaperSection from '@/components/CartonOrderPaperSection.vue'
import CartonOrderQuantityField from '@/components/CartonOrderQuantityField.vue'
import CartonOrderNoteField from '@/components/CartonOrderNoteField.vue'
import CartonSchedulePurchaseCheck from '@/components/CartonSchedulePurchaseCheck.vue'
import CartonOrderPaperEditor from '@/components/CartonOrderPaperEditor.vue'
import CartonPaperWeightFields from '@/components/CartonPaperWeightFields.vue'
import CartonOrderEditorForm from '@/components/CartonOrderEditorForm.vue'
import CartonReasonQuickPicks from '@/components/CartonReasonQuickPicks.vue'
import CartonQuantityRuleInput from '@/components/CartonQuantityRuleInput.vue'
import CartonMasterOrderAssist from '@/components/CartonMasterOrderAssist.vue'
import CartonNumberRuleHint from '@/components/CartonNumberRuleHint.vue'
import CartonMasterLookup from '@/components/CartonMasterLookup.vue'
import CartonCustomerPicker from '@/components/CartonCustomerPicker.vue'
import type { PurchaseOrderEditorModel } from '@/views/CartonProcurementView.vue'

const props = defineProps<{ model: PurchaseOrderEditorModel }>()
const {
  showOrderModal, editingOrderNo, specialEditor, savingOrder, singleScheduleDraftBusy,
  supplierOrderSource, apiConnected, canCreateSpecial, canIssuePurchaseOrders,
  waitingScheduleDraftChoice, frozenScheduleSubmission, scheduleRetryVerified,
  orderCreateLabel, createLocalOrder, closeOrderForm, orderFeedbackMessage, orderDraftNotice,
  orderDraftStorageError, orderDraftStatus, hasStoredOrderDraft, resumeNewOrderDraft,
  savedSingleScheduleDraft, clearNewOrderDraft, verifiedScheduleDraft,
  openVerifiedScheduleDraftSource, discardVerifiedScheduleDraft, scheduleOrderSource,
  scheduleDuplicateCandidates, scheduleOtherPoCandidates, orderForm, copiedOrderNo,
  editingOrderStructureLocked, editorKind, orderEditorKinds, orderEditorKindLocked,
  switchNewOrderKind, orderDraftCustomerQuery, orderCustomers, customerRecords, masterLoaded,
  masterWorkspace, responsibilityLoading, responsibilityError, createOrderCustomer,
  refreshResponsibilities, orderMasterRules, applyMaster, packScoped, chosenMaster, showHistoryItemSuggestions,
  historyItemSuggestionsLoading, historyItemSuggestions, historyItemSuggestionsError,
  applyHistoryItemSuggestion, historyItemMatchLabel, formatMonthDay,
  selectedHistoryItemSource, editingOrderRecord, orderDueDateManual, orderLeadDays,
  dateOffsetIso, orderSafetyLeadWarning, workshops, masterError, addOrderMaterialLine,
  suggestOrderQuantityMode, orderPackagingOptions, paperQualitySuggestions,
  specificationSuggestions, orderUnitOptions, newPaperDimensionUnit, removeOrderMaterialLine,
  orderFormDemands, manualOrderQuantity, restoreOrderQuantity, orderFormQuantityLines,
  orderChangeReason, purchaseCheckGeneration, confirmSchedulePurchase, elements,
} = props.model
</script>

<template>
  <div v-if="showOrderModal" data-testid="order-form-overlay" class="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/45 p-4">
    <CartonOrderEditorForm :title="editingOrderNo ? '修改纸箱合同订单 ' + editingOrderNo : '新建纸箱订单'" :description="editingOrderNo ? '待发送且尚未确认的订单可以修订，保存后生成新版本并保留原因。' : specialEditor ? '创建后可在订单台账复核并确认锁定。' : '先创建为待发送订单；复核无误后再从台账发给供应商。'" :busy="savingOrder || singleScheduleDraftBusy" :disabled="Boolean(supplierOrderSource?.createdOrderNo)" :submit-disabled="!apiConnected || !(specialEditor ? canCreateSpecial : canIssuePurchaseOrders)" :close-label="editingOrderNo ? '关闭修改订单' : '关闭新建订单'" :back-label="editingOrderNo ? '返回' : '保存草稿并离开'" :submit-label="waitingScheduleDraftChoice ? '到排期汇总继续草稿' : frozenScheduleSubmission ? (scheduleRetryVerified ? '按原提交资料重试' : '核实原提交') : supplierOrderSource?.createdOrderNo ? '继续办理已保存订单' : editingOrderNo ? '保存订单修订' : orderCreateLabel" @submit="createLocalOrder()" @close="closeOrderForm">
        <section v-if="supplierOrderSource" aria-label="送货单补建订单来源" class="rounded-xl border border-teal-200 bg-teal-50 p-4 text-xs leading-6 text-teal-900">
          <strong>补录正单 · 原送货单 {{ supplierOrderSource.deliveryNoteNo }}</strong>
          <p>填写整张订单的全部纸品和总需求，可新增本次未送的纸品。本次送货只作为核对参考，产品数量不反推，总需求不自动按送货量填写。</p>
          <p v-for="paper in supplierOrderSource.papers" :key="paper.id">本次已送：{{ paper.packaging_type }} · {{ paper.paper_quality }} · {{ paper.specification }} · {{ paper.quantity }} {{ paper.unit }}</p>
          <p v-if="supplierOrderSource.createdOrderNo" class="font-semibold">订单 {{ supplierOrderSource.createdOrderNo }} 已保存；继续办理原单，不再新建。当前显示保存时的资料，修改请在订单台账办理。清空本机草稿不会删除已创建订单。</p>
          <p v-else>保存后先复核并确认锁定，再选择本次送货对应纸品关联，最后沿原送货单核实入库。日期请填写实际下单和交期，不按上传日期补猜。</p>
        </section>
        <div v-if="!editingOrderNo" data-testid="order-draft-status" class="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-blue-200 bg-blue-50 px-3 py-2 text-[11px] leading-5 text-blue-800">
          <p v-if="orderDraftNotice" role="status" class="font-semibold text-teal-700">{{ orderDraftNotice }}</p>
          <p :role="orderDraftStorageError ? 'alert' : 'status'" :class="orderDraftStorageError ? 'font-semibold text-red-700' : ''">{{ orderDraftStorageError || orderDraftStatus || '填写内容会自动保存为本机草稿，按当前账号和厂区分别保留；草稿尚未创建订单。' }}</p>
          <button v-if="hasStoredOrderDraft && !editingOrderNo && !supplierOrderSource?.createdOrderNo" type="button" :disabled="savingOrder" aria-label="继续上次新建订单草稿" class="shrink-0 rounded border border-teal-200 bg-white px-2 py-1 font-semibold text-teal-700 disabled:opacity-40" @click="resumeNewOrderDraft">继续上次草稿</button>
          <button type="button" :disabled="savingOrder || frozenScheduleSubmission || (waitingScheduleDraftChoice && Boolean(savedSingleScheduleDraft?.submission))" aria-label="清空新建订单草稿" class="shrink-0 rounded border border-blue-200 bg-white px-2 py-1 font-semibold disabled:opacity-40" @click="clearNewOrderDraft">清空草稿</button>
        </div>
        <div v-if="frozenScheduleSubmission && verifiedScheduleDraft" aria-label="已核实的单笔排期草稿" class="flex flex-wrap gap-2">
          <p v-if="verifiedScheduleDraft.deleted" class="w-full text-xs text-amber-900">原采购单已删除，可查台账历史并放弃本机草稿。</p>
          <button type="button" class="carton-workspace-button" :disabled="savingOrder || singleScheduleDraftBusy" @click="openVerifiedScheduleDraftSource">查看草稿原行</button>
          <button type="button" class="carton-workspace-button" :disabled="savingOrder || singleScheduleDraftBusy" @click="discardVerifiedScheduleDraft()">放弃这份排期草稿</button>
          <button v-if="!verifiedScheduleDraft.sourceUnavailable" type="button" class="carton-workspace-button"
            :disabled="savingOrder || singleScheduleDraftBusy" @click="discardVerifiedScheduleDraft(true)">放弃原提交并更正</button>
        </div>
        <div v-if="scheduleOrderSource" class="rounded-lg border border-teal-200 bg-teal-50 px-3 py-2 text-[11px] leading-5 text-teal-800"><p>排期来源文件 {{ scheduleOrderSource.filename }} · {{ scheduleOrderSource.row.source_sheet }} 第 {{ scheduleOrderSource.row.source_row }} 行。已带入下单资料，请补齐纸质、规格并核对后保存。</p><p v-if="scheduleOrderSource.row.schedule_identity_duplicate" class="font-bold text-amber-800">合同、货号和 SO#/Reference 在本批次重复，请核实是否为分批需求，确认前暂停下单订单。</p><p v-if="scheduleOrderSource.row.legacy_match_stale" class="font-bold text-amber-800">此旧批次的历史匹配不能直接证明该 SO 已下单，请核对原订单；重新导入原文件可刷新结果。</p><p v-if="scheduleDuplicateCandidates(scheduleOrderSource.row).length" class="font-bold text-amber-800">已有同 SO 候选订单：{{ scheduleDuplicateCandidates(scheduleOrderSource.row).map(order => order.order_no).join('、') }}。请核实是否需要再建一张订单。</p><p v-if="scheduleOtherPoCandidates(scheduleOrderSource.row).length" class="font-bold text-amber-800">同合同货号已有其他 PO 或未填 PO 的订单：{{ scheduleOtherPoCandidates(scheduleOrderSource.row).map(order => order.order_no).join('、') }}。请确认不是同一需求。</p><p v-if="scheduleOrderSource.row.order_type?.trim() === '加单'" aria-label="业务排期加单提示" class="font-bold text-amber-800">原表将这笔需求列为加单。</p><p v-if="!orderForm.customerCode" class="font-bold text-amber-800">原表客户尚未匹配本厂客户资料，请先选择正确客户。</p><p v-if="scheduleOrderSource.row.date_review_required" class="font-bold text-amber-800">原表日期需要人工确认：{{ scheduleOrderSource.row.source_customer_due_date || scheduleOrderSource.row.source_inspection_window }}，请填写完整交期。</p></div>
        <p v-if="copiedOrderNo" class="rounded-lg border border-teal-200 bg-teal-50 px-3 py-2 text-[11px] leading-5 text-teal-800">复制自订单 {{ copiedOrderNo }}，已带入 {{ orderForm.materials.length }} 条纸品资料。请核对本次合同、客户 PO、数量和纸品信息，并重新选择交期；保存后生成新的待发送订单。</p>
        <div v-if="editingOrderStructureLocked" class="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-[11px] font-semibold text-amber-800">该订单已确认锁定或发生正式收料，不能再保存修改。</div>
        <fieldset class="min-w-0 space-y-5" :disabled="frozenScheduleSubmission || waitingScheduleDraftChoice">
  <CartonOrderMainFields :kind="editorKind" :kind-choices="orderEditorKinds" :type-locked="orderEditorKindLocked || orderEditorKinds.length === 1" hide-date @update:kind="switchNewOrderKind"><template #customer><CartonCustomerPicker :optional="specialEditor" v-model="orderForm.customerCode" v-model:search-text="orderDraftCustomerQuery" :customers="orderCustomers" :known-customers="customerRecords" :can-create="apiConnected && masterLoaded && masterWorkspace.can_manage && !responsibilityLoading && !responsibilityError" :disabled="editingOrderStructureLocked" @create="createOrderCustomer" @refresh="refreshResponsibilities" /></template>


            <label class="block space-y-1.5"><span class="text-[11px] font-bold text-slate-600">客户 PO（选填）</span><input v-model="orderForm.customerPo" aria-label="客户 PO" maxlength="128" :disabled="editingOrderStructureLocked" placeholder="同合同同货号时，用客户 PO 区分" class="h-10 w-full rounded-lg border border-slate-200 px-3 outline-none focus:border-teal-500 disabled:bg-slate-50"><CartonNumberRuleHint v-if="masterLoaded && orderForm.customerCode && orderForm.customerPo" :rule="orderMasterRules.customer_po_rule" :value="orderForm.customerPo" label="客户 PO" /><span v-else class="block text-[9px] text-slate-400">选填；格式规则可在基础资料按客户设置</span></label>
            <CartonMasterLookup :records="masterLoaded ? masterWorkspace.records : []" :customer="orderForm.customerCode" :query="orderForm.contractNo" field="contract" :disabled="editingOrderStructureLocked || !masterLoaded" @select="orderForm.contractNo = $event.code"><label class="space-y-1.5"><span class="text-[11px] font-bold text-slate-600">{{ specialEditor ? '合同号（选填）' : '合同号 *' }}</span><input v-model="orderForm.contractNo" aria-label="合同号" :disabled="editingOrderStructureLocked" placeholder="例如 SC700145365" class="h-10 w-full rounded-lg border border-slate-200 px-3 outline-none focus:border-teal-500 disabled:bg-slate-50 disabled:text-slate-500"></label><template #hint><CartonNumberRuleHint v-if="masterLoaded && orderForm.customerCode" :rule="masterDueRules(masterWorkspace.records, orderForm.customerCode).contract_rule" :value="orderForm.contractNo" label="合同号" /><span v-else class="mt-1.5 block text-[9px] text-slate-400">支持中英文、数字及 - _ . / # ( ) + &</span></template></CartonMasterLookup>
            <div class="relative space-y-1.5">
              <CartonMasterLookup :records="masterLoaded ? masterWorkspace.records : []" :customer="orderForm.customerCode" :query="orderForm.itemNo" field="item" :scoped="packScoped" :amount="outerCount(orderForm.materials.map(l=>({packaging_type:l.packagingType,usage_quantity:l.unitsPerCarton,quantity_rule:l.quantityRule})))" :disabled="editingOrderStructureLocked || !masterLoaded" @select="applyMaster($event)"><label class="block space-y-1.5"><span class="text-[11px] font-bold text-slate-600">{{ specialEditor ? '货号（选填）' : '货号 *' }}</span><input v-model="orderForm.itemNo" aria-label="货号" :disabled="editingOrderStructureLocked" autocomplete="off" placeholder="例如 203302044" class="h-10 w-full rounded-lg border border-slate-200 px-3 outline-none focus:border-teal-500 disabled:bg-slate-50 disabled:text-slate-500" @focus="showHistoryItemSuggestions = historyItemSuggestionsLoading || historyItemSuggestions.length > 0" @keydown.esc="showHistoryItemSuggestions = false"></label><template #hint><CartonNumberRuleHint v-if="masterLoaded && orderForm.customerCode" :rule="masterDueRules(masterWorkspace.records, orderForm.customerCode).item_rule" :value="orderForm.itemNo" label="货号" /></template></CartonMasterLookup>
              <p v-if="historyItemSuggestionsError" role="alert" class="text-xs text-red-700">{{ historyItemSuggestionsError }}</p>
              <div v-if="!masterLoaded && showHistoryItemSuggestions && (historyItemSuggestionsLoading || historyItemSuggestions.length > 0)" class="absolute left-0 top-[60px] z-30 max-h-80 w-[min(42rem,90vw)] overflow-y-auto rounded-xl border border-teal-200 bg-white p-1.5 shadow-2xl" aria-label="历史货号候选">
                <div v-if="historyItemSuggestionsLoading" class="px-3 py-3 text-[11px] font-semibold text-slate-500">正在查找近似历史货号…</div>
                <button v-for="suggestion in historyItemSuggestions" :key="`${suggestion.customer_code}-${suggestion.item_no}`" type="button" :aria-label="`复用历史货号 ${suggestion.item_no} ${suggestion.customer_name}`" class="block w-full rounded-lg px-3 py-2.5 text-left hover:bg-teal-50" @mousedown.prevent="applyHistoryItemSuggestion(suggestion)">
                  <span class="flex flex-wrap items-center gap-2"><span class="font-mono text-[12px] font-bold text-slate-950">{{ suggestion.item_no }}</span><span class="rounded-full bg-teal-50 px-2 py-0.5 text-[9px] font-bold text-teal-700">{{ historyItemMatchLabel(suggestion.match_type) }}</span><span class="text-[11px] font-semibold text-slate-700">{{ suggestion.product_name || '未记录产品名称' }}</span></span>
                  <span class="mt-1 block text-[10px] text-slate-500">{{ suggestion.customer_name }} · 最近 {{ suggestion.latest_order_no }} / {{ formatMonthDay(suggestion.latest_order_date) }} · {{ suggestion.lines.length }} 条纸品 · 历史 {{ suggestion.order_count }} 单</span>
                  <span class="mt-1 block truncate text-[10px] text-slate-400">{{ suggestion.lines.map((line) => `${line.packaging_type} ${line.paper_quality} ${line.specification}`).join('；') }}</span>
                </button>
              </div>
              <span v-if="selectedHistoryItemSource" class="block text-[9px] font-semibold text-teal-700">已复用 {{ selectedHistoryItemSource.latest_order_no }}；本次合同、数量和日期仍需单独填写</span><span v-else class="block text-[9px] text-slate-400">输入货号后，可在下方选择本客户的基础资料；不同配置请逐项核对</span>
            </div>
            <CartonMasterLookup :records="masterLoaded ? masterWorkspace.records : []" :customer="orderForm.customerCode" :query="orderForm.productName" field="product" :scoped="packScoped" :disabled="editingOrderStructureLocked || !masterLoaded || packScoped" @select="applyMaster($event)"><label class="space-y-1.5"><span class="text-[11px] font-bold text-slate-600">{{ specialEditor ? '产品名称（选填）' : '产品名称 *' }}</span><input v-model="orderForm.productName" aria-label="产品名称" :disabled="editingOrderStructureLocked" placeholder="例如 仿真消防车" class="h-10 w-full rounded-lg border border-slate-200 px-3 outline-none focus:border-teal-500 disabled:bg-slate-50 disabled:text-slate-500"></label></CartonMasterLookup>
            <label class="space-y-1.5"><span class="text-[11px] font-bold text-slate-600">产品订单数量{{ orderForm.quantityBasis === 'EXPLICIT' ? '（选填）' : ' *' }}</span><input v-model.number="orderForm.orderQuantity" aria-label="订单数量" type="number" min="1" placeholder="请填写实际数量" :disabled="editingOrderStructureLocked" class="h-10 w-full rounded-lg border border-slate-200 px-3 outline-none focus:border-teal-500 disabled:bg-slate-50 disabled:text-slate-500"></label>
            <div class="grid gap-4 sm:col-span-2 sm:grid-cols-3">
              <label class="space-y-1.5"><span class="text-[11px] font-bold text-slate-600">下单日期</span><input v-model="orderForm.orderDate" aria-label="下单日期" type="date" :disabled="editingOrderStructureLocked" class="h-10 w-full rounded-lg border border-slate-200 px-3 outline-none focus:border-teal-500 disabled:bg-slate-50 disabled:text-slate-500"></label>
              <label class="space-y-1.5"><span class="text-[11px] font-bold text-slate-600">{{ specialEditor ? '客户交期（选填）' : '客户交期 *' }}</span><input v-model="orderForm.customerDueDate" aria-label="客户交期" type="date" :min="orderForm.orderDate || undefined" class="h-10 w-full rounded-lg border border-blue-200 px-3 outline-none focus:border-blue-500"><span v-if="editingOrderRecord && !editingOrderRecord.customer_due_date && !orderForm.customerDueDate" class="block text-[9px] text-slate-400">历史订单未记录，可在本次修改时补充</span></label>
              <label class="space-y-1.5"><span class="text-[11px] font-bold text-slate-600">{{ specialEditor ? '计划交期 *' : orderForm.quantityBasis === 'EXPLICIT' ? supplierOrderSource ? '计划交期（请核实）' : '计划交期（原表）' : '计划交期' }}</span><input v-model="orderForm.dueDate" aria-label="计划交期" type="date" :required="specialEditor" :disabled="editingOrderStructureLocked" class="h-10 w-full rounded-lg border border-teal-200 bg-white px-3 font-semibold text-teal-800 outline-none focus:border-teal-500 disabled:bg-slate-50 disabled:text-slate-500" @input="orderForm.quantityBasis === 'EXPLICIT' || (orderDueDateManual = true)"><span class="block text-[9px] text-slate-500">{{ specialEditor ? '请填写本单纸品的计划交期' : orderForm.quantityBasis === 'EXPLICIT' ? supplierOrderSource ? '按原订单实际计划填写，不用送货日期代替' : '保留原表计划，不自动覆盖' : orderDueDateManual ? `已手动调整；默认按客户交期减 ${orderLeadDays} 个自然日` : `默认按客户交期减 ${orderLeadDays} 个自然日，可手动改` }}</span></label>
              <button v-if="!editingOrderNo && !orderForm.customerDueDate && orderMasterRules.customer_days != null" type="button" class="text-left text-xs text-teal-700 sm:col-span-3" @click="orderForm.customerDueDate = dateOffsetIso(orderForm.orderDate, orderMasterRules.customer_days)">采纳建议客户交期 {{ dateOffsetIso(orderForm.orderDate, orderMasterRules.customer_days) }}（请先核对客户要求）</button>
              <p v-if="orderSafetyLeadWarning" role="alert" class="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-[10px] font-semibold text-red-700 sm:col-span-3">{{ orderSafetyLeadWarning }}</p>
              <div class="flex flex-wrap items-center gap-2 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-800 sm:col-span-3">
                <label class="flex items-center gap-2 font-bold"><input v-model="orderForm.rush" type="checkbox" aria-label="急单" class="size-4 rounded border-red-300">急单（供应商优先处理）</label>
                <input v-if="orderForm.rush" v-model="orderForm.rushReason" maxlength="80" aria-label="急单原因" placeholder="原因（选填），例如客户临时确认、来不及提前下单" class="h-8 min-w-[14rem] flex-1 rounded border border-red-200 bg-white px-2 text-xs font-normal text-slate-700">
                <span v-if="orderForm.rush" class="text-[10px] text-red-700">加急只提醒供应商优先处理，不改变计划交期；供应商确认收到后本厂可见。</span>
              </div>
            </div>
          <template v-if="specialEditor">
            <label class="space-y-1.5 text-xs">提报人（选填）<input v-model="orderForm.requesterName" aria-label="提报人" maxlength="128" :disabled="editingOrderStructureLocked" class="h-10 w-full rounded-lg border px-3"></label>
            <label class="space-y-1.5 text-xs">使用车间（选填）<select v-model="orderForm.workshopId" aria-label="使用车间" :disabled="editingOrderStructureLocked" class="h-10 w-full rounded-lg border px-3"><option value="">未填写</option><option v-for="place in workshops" :key="place.id" :value="place.id">{{ place.code }}</option></select></label>
          </template>
          </CartonOrderMainFields>

        <div v-if="responsibilityLoading || responsibilityError || !orderCustomers.length" class="text-xs">
          <p v-if="responsibilityLoading" role="status" class="text-slate-500">正在核对客户授权…</p>
          <p v-else-if="responsibilityError" role="alert" class="text-red-700">客户责任范围读取失败：{{ responsibilityError }}；请重新点选客户后重试。</p>
          <p v-else-if="!orderCustomers.length" class="text-amber-700">当前没有可操作客户，请联系负责人或主管核对；获授权后重新点选客户即可更新。</p>
        </div>
        <CartonMasterOrderAssist :scoped="packScoped" :selected-id="chosenMaster?.id" :can-manage="masterWorkspace.can_manage" :action="orderForm.masterConfigAction" @action="orderForm.masterConfigAction = $event" v-if="masterLoaded && orderForm.quantityBasis !== 'EXPLICIT'" :records="masterWorkspace.records" :customer="orderForm.customerCode" :item="orderForm.itemNo" :contract="orderForm.contractNo" :product="orderForm.productName" :disabled="editingOrderStructureLocked" :lines="orderForm.materials.map(l => ({ packaging_type: l.packagingType, paper_quality: l.paperQuality, specification: l.specification, dimension_unit: l.dimensionUnit, unit: l.unit, usage_quantity: l.quantityRule?.mode === 'PER_CARTON' ? null : l.unitsPerCarton, quantity_rule: reusableQuantityRule(l.quantityRule), net_weight_kg: l.netWeight == null || l.netWeight === '' ? null : l.netWeight, gross_weight_kg: l.grossWeight == null || l.grossWeight === '' ? null : l.grossWeight }))" @select="applyMaster" />
        <p v-else-if="masterError" class="text-xs text-amber-700">基础资料暂未读到，可稍后刷新；{{ masterError }}</p>
  <CartonOrderPaperSection :disabled="editingOrderStructureLocked" :guidance="editingOrderNo ? '尺寸单位按每条纸品分别保存；更正单位保留规格数字，不做数值换算。' : '优先带出基础资料的规格和单位；本单可逐项选择尺寸单位，规格数字不会自动换算。'" @add="addOrderMaterialLine"><template #help><p class="mt-0.5 text-[10px] text-slate-500">{{ orderForm.quantityBasis === 'EXPLICIT' ? supplierOrderSource ? '逐项填写整张订单的纸品总需求；可补齐其他纸品，每箱个数和产品数量选填。本次送货只关联对应纸品，未送数量仍待收。' : '按历史纸品需求数量登记；每箱个数选填，不用反推产品数量。缺失纸质、规格可先保存，确认锁定前须补齐。' : '默认自动计算，数量可直接修改；手动数量会保留，点击“恢复自动”重新计算。' }}</p></template><CartonOrderPaperEditor v-for="(material, index) in orderForm.materials" :key="material.id" :index="index" process-notes :note-source="material" v-model:process-note="material.processNote" v-model:packaging="material.packagingType" v-model:quality="material.paperQuality" v-model:specification="material.specification" :format-order-specification="!editingOrderNo" v-model:dimension="material.dimensionUnit" v-model:unit="material.unit" :packaging-options="orderPackagingOptions" :quality-options="paperQualitySuggestions" :specification-options="specificationSuggestions" :unit-options="orderUnitOptions" :preferred-unit="newPaperDimensionUnit" dimension-editable allow-millimeters :disabled="editingOrderStructureLocked" @update:packaging="suggestOrderQuantityMode(material, index)" @remove="removeOrderMaterialLine(index)">
              <template #basis>                  <label v-if="material.quantityRule?.mode !== 'PER_CARTON'" class="min-w-0 space-y-1.5"><span class="block whitespace-nowrap text-[11px] font-bold leading-4 text-slate-500">{{ orderForm.quantityBasis === 'EXPLICIT' ? '装箱数（选填）' : '每箱装产品数 *' }}</span><input v-model.number="material.unitsPerCarton" :aria-label="`每箱个数 ${index + 1}`" type="number" min="0.00000001" step="any" :disabled="editingOrderStructureLocked" class="h-9 w-full rounded-lg border border-slate-200 bg-white px-2 text-right outline-none focus:border-teal-500 disabled:bg-slate-100"></label>
                <div v-else class="min-w-0 space-y-1.5"><span class="block text-[11px] font-bold leading-4 text-slate-500">配套方式</span><div class="flex h-9 items-center text-xs text-slate-500">按箱配套</div></div>
  </template>
              <template #quantity><CartonOrderQuantityField :index="index" :disabled="editingOrderStructureLocked" :calculated="orderForm.quantityBasis !== 'EXPLICIT'" :manual="material.quantityRule?.manual_quantity != null" :model-value="orderForm.quantityBasis === 'EXPLICIT' ? material.requiredQuantity : material.quantityRule?.manual_quantity ?? orderFormDemands[index]?.actual" @update:model-value="value => orderForm.quantityBasis === 'EXPLICIT' ? material.requiredQuantity = Number(value) : manualOrderQuantity(material, value)" @restore="restoreOrderQuantity(material)" /></template>
              <div v-if="orderForm.quantityBasis !== 'EXPLICIT'" class="space-y-2 border-t border-slate-200/70 pt-3"><CartonQuantityRuleInput v-model="material.quantityRule" :lines="orderFormQuantityLines" :index="index" :disabled="editingOrderStructureLocked" /><p v-if="orderFormDemands[index]?.error" role="alert" class="text-xs text-red-700">{{ orderFormDemands[index]?.error }}</p><p v-else-if="material.quantityRule?.manual_quantity != null" class="text-xs text-slate-500">自动参考 {{ orderFormDemands[index]?.automatic }} {{ material.unit }}，本次按手动数量下单。</p></div>
              <CartonPaperWeightFields v-if="showPaperWeightInputs(material.packagingType, material.quantityRule?.mode)" :net="material.netWeight" :gross="material.grossWeight" :index="index" :disabled="editingOrderStructureLocked" @update:net="material.netWeight = $event ?? ''" @update:gross="material.grossWeight = $event ?? ''" />
            </CartonOrderPaperEditor>
            <p class="text-xs text-slate-500">纸箱净重为每箱货物不含包装的重量，毛重为含包装的整箱重量，单位 kg；两项选填，毛重不得小于净重。卡类及按箱配套纸品无需填写重量；选择货号包装资料可带入，保存后不随基础资料修改。</p>
          </CartonOrderPaperSection>
        <datalist id="carton-paper-quality-history"><option v-for="value in paperQualitySuggestions" :key="value" :value="value" /></datalist>
        <datalist id="carton-specification-history"><option v-for="value in specificationSuggestions" :key="value" :value="value" /></datalist>

        <CartonOrderNoteField v-model="orderForm.note" />
        <div v-if="editingOrderNo" class="space-y-1.5">
          <label class="block text-[11px] font-bold text-slate-600">修改原因（选填）</label>
          <CartonReasonQuickPicks v-model="orderChangeReason" :options="CARTON_REASON_PRESETS.orderModify" :disabled="savingOrder" />
          <textarea v-model="orderChangeReason" aria-label="订单修改原因" rows="2" maxlength="500" placeholder="可点选上方常见理由，或自行补充说明（选填）" class="w-full rounded-lg border border-amber-200 bg-amber-50/60 px-3 py-2 outline-none focus:border-amber-500"></textarea>
        </div>
        </fieldset>
      <template #feedback><p v-if="orderFeedbackMessage" :ref="elements.orderFeedbackElement" data-testid="order-save-feedback" role="alert" aria-live="polite" class="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs font-semibold leading-5 text-red-700">{{ orderFeedbackMessage }}</p><p v-else class="text-[10px] text-slate-500">{{ editingOrderNo ? '保存后版本号递增并写入修改原因。' : '创建后仍可修改、追加或取消；必须另行“确认订单并锁定”后才允许入库。' }}</p></template>
    </CartonOrderEditorForm>
    <CartonSchedulePurchaseCheck v-if="purchaseCheckGeneration !== null && scheduleOrderSource" :sources="[scheduleOrderSource.row]"
      @close="purchaseCheckGeneration = null" @confirm="confirmSchedulePurchase" />
  </div>
</template>
