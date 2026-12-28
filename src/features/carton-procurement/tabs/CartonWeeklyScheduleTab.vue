<script setup lang="ts">
import { isCartonSite } from '@/features/carton-procurement/cartonSites'
import { onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import CartonOrderDetailDialog from '@/components/CartonOrderDetailDialog.vue'
import { scheduleScopeErrors } from '@/api/cartonScheduleCoverage'
import CartonHuakangBScheduleDialog from '@/components/CartonHuakangBScheduleDialog.vue'
import { downloadHuakangBArchive } from '@/api/cartonHuakangBSchedule'
import { getApiErrorMessageAsync } from '@/lib/http'
import CartonScheduleSummary from '@/components/CartonScheduleSummary.vue'
import CartonScheduleWithdrawControl from '@/components/CartonScheduleWithdrawControl.vue'
import { downloadSyncedSchedule } from '@/features/carton-procurement/scheduleSummary'
import CartonScheduleHistoryDownload from '@/components/CartonScheduleHistoryDownload.vue'
import CartonScheduleImportScope from '@/components/CartonScheduleImportScope.vue'
import { Files, FileSpreadsheet, ShieldCheck, Upload } from '@lucide/vue'
import type { CartonImportBatchResponse } from '@/api/cartonProcurement'
import type { WeeklyScheduleTabModel } from '@/views/CartonProcurementView.vue'

const props = defineProps<{ model: WeeklyScheduleTabModel }>()
const {
  scheduleMarkViewer, previewScheduleMarks, scheduleSendBusy, invalidateScheduleSend, openSummarySend, canSendSummary,
  cartonNavigationMessage, route, leaveLegacyScheduleLink, showScheduleSummary, verifiedScheduleDraft, showOrderModal,
  singleScheduleDraftBusy, openVerifiedScheduleDraftSource, discardVerifiedScheduleDraft,
  specialViewerKey, selectedFactoryId, summaryActions, canReadRegularCarton, canAdjustSummary,
  scheduleSummaryLocation, summaryRevision, summaryInitialCustomer, globalSearch,
  summarySearchSubmit, canWorkSummary, canMarkSummary, scheduleBatchBusy,
  canIssuePurchaseOrders, savedScheduleDraft, scheduleNeedsVerification,
  savedSingleScheduleDraft, resumeScheduleOrderDraft, resumeScheduleBatch, openScheduleSource,
  weeklyCheckMode, importWeeklyFile, weeklyImportCustomerCode, importingWeekly, apiConnected, refreshHuakangBSchedule,
  canUndoScheduleImport, weeklyImportCustomers, weeklyImportCustomer, weeklyImportScope,
  inspectionAdvanceDays, handleInspectionFile,
  importingInspection, triggerInspectionImport, selectedInspectionFileName,
  scheduleHistoryError, importDetailError, scheduleHistoryLoading,
  importDetailLoading, pagedInspectionChecks, toneClass, visibleInspectionChecks,
  inspectionPage, inspectionPageCount, latestScheduleHint, historyTotal, historyType,
  historyTypeOptions, historyCustomer, historyCustomerOptions, historyStatus,
  historyStatusOptions, historyDateFrom, historyDateTo, historyDateInvalid,
  historyCustomerOptionsError, refreshHistoryCustomerOptions, historyItems, historyTypeLabel,
  historyReviewCount, historyAsOf, openHistoryBatch, undoingImport, scheduleWithdrawTarget,
  undoImportTarget, undoImportReason, historyLoading, historyError, historyPage,
  goHistoryPage, historyPageCount, HISTORY_PAGE_SIZE, elements,
} = props.model

function canUndoHistoryRow(batch: CartonImportBatchResponse) {
  return !isCartonSite(selectedFactoryId.value) || batch.parse_summary.history_access === 'OWN'
}

function historyAccessLabel(batch: CartonImportBatchResponse) {
  switch (batch.parse_summary.history_access) {
    case 'BUSINESS': return '业务同步 · 不可撤销'
    case 'CORRECTION': return '已审核纠错 · 保留原始记录'
    case 'OTHER': return '他人上传 · 不可撤销'
    case 'OWN': return batch.import_type === 'WEEKLY_SCHEDULE' && !batch.schedule_withdraw
      ? '本人上传 · 当前岗位不可撤销' : '本人上传'
    default: return '来源待核实 · 不可撤销'
  }
}

const importOpen = ref(false)
const huakangBOpen = ref(false)
const archiveError = ref('')
const downloading = shallowRef<{ id: string; kind: 'original' | 'archive-heyuan'; controller: AbortController }>()
function resetDownload() {
  downloading.value?.controller.abort()
  downloading.value = undefined
  archiveError.value = ''
}
watch([specialViewerKey, selectedFactoryId, showScheduleSummary, weeklyCheckMode, historyItems], resetDownload, { flush: 'sync' })
onBeforeUnmount(resetDownload)

function downloadMode(batch: CartonImportBatchResponse) {
  if (batch.factory_id !== selectedFactoryId.value || batch.import_type !== 'WEEKLY_SCHEDULE') return
  const summary = batch.parse_summary
  if (isCartonSite(batch.factory_id) && summary.synced_download && summary.history_access === 'BUSINESS'
    && batch.status !== 'REJECTED' && !summary.huakang_b_archive) return 'SYNCED'
  if (batch.factory_id === 'huakang-b') return summary.huakang_b_archive ? summary.archive_download : undefined
}

async function downloadArchive(batch: CartonImportBatchResponse, kind: 'original' | 'archive-heyuan') {
  const mode = downloadMode(batch)
  if (!mode || downloading.value || !apiConnected.value || batch.status === 'REJECTED') return
  if (kind !== 'original' && mode !== 'JP') return
  const { huakang_b_archive: digest } = batch.parse_summary
  const controller = new AbortController()
  downloading.value = { id: batch.id, kind, controller }
  archiveError.value = ''
  try {
    if (mode === 'SYNCED') {
      await downloadSyncedSchedule(batch.factory_id, batch.id, controller.signal)
    } else if (selectedFactoryId.value === 'huakang-b' && digest) {
      await downloadHuakangBArchive(batch.id, digest, batch.original_filename, kind, controller.signal)
    }
  } catch (error) {
    const message = await getApiErrorMessageAsync(error)
    if (!controller.signal.aborted) archiveError.value = batch.original_filename + ' · ' + message
  } finally {
    if (downloading.value?.controller === controller) downloading.value = undefined
  }
}
const importError = ref('')
const importFile = shallowRef<File>()
const importLauncher = ref<HTMLButtonElement>()
function openImport() {
  importFile.value = undefined
  importError.value = ''
  importOpen.value = true
}
function chooseImportFile(event: Event) {
  importFile.value = (event.target as HTMLInputElement).files?.[0]
  importError.value = ''
}
async function confirmImport() {
  if (!importFile.value) return
  const outcome = await importWeeklyFile(importFile.value)
  if (!importOpen.value) return
  if (outcome === true) importOpen.value = false
  if (typeof outcome === 'string') importError.value = outcome
}
function restoreImportFocus(event: Event) {
  if (!importLauncher.value?.isConnected) return
  event.preventDefault()
  importLauncher.value.focus()
}
watch(weeklyImportCustomerCode, () => { importFile.value = undefined; importError.value = '' }, { flush: 'sync' })
watch([specialViewerKey, selectedFactoryId, showScheduleSummary], () => { importOpen.value = false; huakangBOpen.value = false })
</script>

<template>
  <section class="space-y-4">
    <p v-if="['missing', 'overview'].includes(String(route.query.schedule_view || ''))" role="status" class="rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900">
      原缺行核实与覆盖总览入口已关闭，可在核对历史查证原批次。
      <button class="ml-2 underline" @click="leaveLegacyScheduleLink('HISTORY')">查核对历史</button>
      <button class="ml-2 underline" @click="leaveLegacyScheduleLink('ORDER_GAP')">看当前汇总</button>
    </p>
    <section v-if="showScheduleSummary && verifiedScheduleDraft?.sourceUnavailable && !showOrderModal"
      aria-label="已核实的单笔排期草稿" class="space-y-2 rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-xs text-amber-950">
      <p v-if="verifiedScheduleDraft.deleted">原采购单已删除，可查台账历史并放弃本机草稿。</p>
      <p v-else>已核实原提交未建单，原排期暂不能继续。请查看原行，或放弃这份本机草稿后从当前排期重新办理。</p>
      <div class="flex flex-wrap gap-2">
        <button type="button" class="carton-workspace-button" :disabled="singleScheduleDraftBusy" @click="openVerifiedScheduleDraftSource">查看草稿原行</button>
        <button type="button" class="carton-workspace-button" :disabled="singleScheduleDraftBusy" @click="discardVerifiedScheduleDraft()">放弃这份排期草稿</button>
      </div>
    </section>
    <CartonScheduleSummary v-if="showScheduleSummary" :key="specialViewerKey" :factory-id="selectedFactoryId"
      :actions="summaryActions" :can-read-orders="canReadRegularCarton" :can-adjust="canAdjustSummary" :location="scheduleSummaryLocation" :revision="summaryRevision" :initial-customer="summaryInitialCustomer" :initial-search="globalSearch" :search-submit="summarySearchSubmit" :can-work="canWorkSummary" :can-mark="canMarkSummary"
      :live-paused="!!cartonNavigationMessage"
      :action-busy="summaryActions.busy.value || summaryActions.dialogOpen.value || scheduleBatchBusy || singleScheduleDraftBusy || !!scheduleSendBusy"
      :mark-viewer="scheduleMarkViewer" :can-send="canSendSummary"
      @preview-marks="previewScheduleMarks" @send="openSummarySend" @page-change="invalidateScheduleSend"
      :draft-label="canIssuePurchaseOrders && (savedScheduleDraft || scheduleNeedsVerification) ? (scheduleNeedsVerification ? '核对原提交结果' : '继续上次草稿') : undefined"
      :single-draft-label="canIssuePurchaseOrders && savedSingleScheduleDraft?.submission ? '核实单笔排期提交' : undefined"
      :single-draft-busy="singleScheduleDraftBusy" @resume-single="resumeScheduleOrderDraft"
      @resume="resumeScheduleBatch($event)" @source="openScheduleSource" @order="summaryActions.order"
      @batch="summaryActions.batch" @bulk-mark="summaryActions.bulkMark" @clear-search="globalSearch = ''" @mark="summaryActions.mark" @review="summaryActions.review" @bulk-review="summaryActions.bulkReview" @manual-mark="summaryActions.openManualMark" @candidates="summaryActions.openCandidates" @linked="summaryActions.linked">
      <template #actions>
        <button v-if="canUndoScheduleImport && selectedFactoryId === 'huakang-b'" type="button" class="carton-workspace-button"
          :disabled="!apiConnected" aria-haspopup="dialog" title="补导华康 B 多客排期" @click="huakangBOpen = true">
          <Files class="size-4" aria-hidden="true" />补导多客排期
        </button>
        <button v-if="canUndoScheduleImport" ref="importLauncher" type="button" class="carton-workspace-button"
          :disabled="!apiConnected || importingWeekly" aria-haspopup="dialog" @click="openImport">
          <FileSpreadsheet class="size-4" aria-hidden="true" />补导排期
        </button>
      </template>
    </CartonScheduleSummary>

    <CartonHuakangBScheduleDialog v-if="huakangBOpen" origin="warehouse"
      @close="huakangBOpen = false" @imported="refreshHuakangBSchedule" />

    <CartonOrderDetailDialog v-if="importOpen" title="补导排期" close-label="关闭补导排期" compact :busy="importingWeekly"
      description="用业务排期文件补齐本厂记录。" @close="importOpen = false" @close-auto-focus="restoreImportFocus">
      <form id="carton-weekly-import" data-testid="warehouse-schedule-import" class="space-y-4" @submit.prevent="confirmImport">
        <label class="block space-y-1 text-sm font-semibold text-slate-800">
          <span>① 选客户</span>
          <select v-model="weeklyImportCustomerCode" required aria-label="业务排期导入客户" :disabled="importingWeekly"
            class="block h-10 w-full rounded-lg border border-slate-200 bg-white px-3 text-xs">
            <option value="">请选择基础客户</option>
            <option v-for="client in weeklyImportCustomers" :key="client.customer_code" :value="client.customer_code">{{ client.customer_name }}</option>
          </select>
        </label>
        <label class="block space-y-1 text-sm font-semibold text-slate-800">
          <span>② 选排期文件</span>
          <input :key="weeklyImportCustomerCode" type="file" accept=".xlsx,.xls" required aria-label="选择每周排期文件"
            :disabled="!weeklyImportCustomer || importingWeekly" class="block w-full text-xs file:mr-3 file:h-10 file:rounded-lg file:border file:border-slate-200 file:bg-white file:px-3 file:font-semibold disabled:opacity-50"
            @change="chooseImportFile">
        </label>
        <div class="text-sm font-semibold text-slate-800">③ 确认导入
          <CartonScheduleImportScope v-model="weeklyImportScope" :disabled="importingWeekly" />
        </div>
        <p v-if="importError" role="alert" class="text-sm font-medium text-red-800">{{ importError }}</p>
      </form>
      <template #footer>
        <button type="submit" form="carton-weekly-import" class="carton-workspace-button carton-button-primary"
          :disabled="importingWeekly || !apiConnected || !canUndoScheduleImport || !weeklyImportCustomer || !importFile || scheduleScopeErrors(weeklyImportScope).length > 0">
          {{ importingWeekly ? '正在导入…' : '确认导入' }}
        </button>
      </template>
    </CartonOrderDetailDialog>

    <template v-if="weeklyCheckMode === 'INSPECTION_REMINDER'">
    <div class="grid gap-4 xl:grid-cols-[1fr_360px]">
      <article class="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
        <div class="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h2 class="font-bold text-slate-950">下周查货合同交期提醒</h2>
            <p class="mt-1 text-[11px] text-slate-500">以验货期第一天倒推最迟交货日；已完成收料的订单不会催交。</p>
          </div>
          <div class="flex flex-wrap items-end gap-2">
            <label class="space-y-1">
              <span class="block text-[10px] font-bold text-slate-500">提前交货天数</span>
              <input v-model.number="inspectionAdvanceDays" aria-label="提前交货天数" type="number" min="0" max="30" class="h-9 w-24 rounded-lg border border-slate-200 bg-white px-3 text-right font-semibold outline-none focus:border-blue-500">
            </label>
            <input :ref="elements.inspectionFileInput" type="file" accept=".xlsx,.xls" class="hidden" aria-label="选择下周查货合同文件" @change="handleInspectionFile">
            <button
              type="button"
              :disabled="importingInspection"
              class="inline-flex h-9 items-center gap-2 rounded-lg bg-blue-700 px-3 text-[12px] font-bold text-white transition hover:bg-blue-800 disabled:cursor-not-allowed disabled:opacity-60"
              @click="triggerInspectionImport"
            >
              <Upload class="size-4" />{{ importingInspection ? '正在计算提醒…' : '导入下周查货合同' }}
            </button>
          </div>
        </div>
        <p v-if="selectedInspectionFileName" class="mt-2 text-[10px] text-slate-500">当前文件：<span class="font-semibold text-slate-700">{{ selectedInspectionFileName }}</span> · 提前 {{ inspectionAdvanceDays }} 天</p>
      </article>
      <article class="rounded-xl border border-amber-200 bg-amber-50 p-4 text-amber-900 shadow-sm">
        <div class="flex gap-2 font-bold"><ShieldCheck class="size-4 shrink-0" />提醒计算规则</div>
        <p class="mt-2 text-[11px] leading-5">最迟交货日＝验货开始日－提前天数；只生成纸箱部提醒。</p>
      </article>
    </div>
    <p v-if="weeklyCheckMode === 'INSPECTION_REMINDER' && (scheduleHistoryError || importDetailError)" role="alert"
      class="rounded-lg bg-amber-50 px-4 py-3 text-sm text-amber-900">{{ scheduleHistoryError || importDetailError }}</p>
    <p v-else-if="weeklyCheckMode === 'INSPECTION_REMINDER' && (scheduleHistoryLoading || importDetailLoading)" role="status"
      class="px-4 py-3 text-sm text-slate-600">正在读取查货提醒…</p>
    <div v-else-if="weeklyCheckMode === 'INSPECTION_REMINDER'" class="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
      <div class="overflow-x-auto carton-table-wrap">
        <table class="min-w-[1260px] w-full text-left carton-table-fit">
          <thead class="bg-slate-50 text-[10px] font-bold text-slate-500">
            <tr><th class="px-4 py-3">Reference / PO.NO</th><th class="px-4 py-3">客户 / 产品</th><th class="px-4 py-3">货号</th><th class="px-4 py-3">验货期</th><th class="px-4 py-3">最迟交货日</th><th class="px-4 py-3 text-center">提前天数</th><th class="px-4 py-3">提醒状态</th><th class="px-4 py-3">关联订单</th><th class="px-4 py-3">处理建议</th></tr>
          </thead>
          <tbody class="divide-y divide-slate-100">
            <tr v-for="row in pagedInspectionChecks" :key="row.id" class="hover:bg-slate-50/80">
              <td data-label="Reference / PO.NO" class="px-4 py-3"><div class="font-semibold">{{ row.reference }}</div><div class="mt-0.5 text-[10px] text-slate-500">{{ row.poNumbers }}</div></td>
              <td data-label="客户 / 产品" class="px-4 py-3"><div class="font-semibold">{{ row.customer }}</div><div class="mt-0.5 text-[10px] text-slate-500">{{ row.productName }}</div></td>
              <td data-label="货号" class="px-4 py-3 font-mono font-semibold">{{ row.itemNo }}</td>
              <td data-label="验货期" class="px-4 py-3 font-semibold">{{ row.inspectionWindow }}</td>
              <td data-label="最迟交货日" class="px-4 py-3 font-mono font-bold" :class="row.reminderStatus === 'OVERDUE' ? 'text-red-700' : 'text-slate-900'">{{ row.requiredDeliveryDate || '待补充' }}</td>
              <td data-label="提前天数" class="px-4 py-3 text-center tabular-nums">{{ row.advanceDays }} 天</td>
              <td data-label="提醒状态" class="px-4 py-3"><span class="rounded-full px-2 py-0.5 text-[10px] font-bold ring-1 ring-inset" :class="toneClass(row.tone)">{{ row.result }}</span></td>
              <td data-label="关联订单" class="px-4 py-3 font-mono text-[11px]">{{ row.linkedOrder }}</td>
              <td data-label="处理建议" class="max-w-[300px] px-4 py-3 text-[11px] leading-5 text-slate-500">{{ row.suggestion }}</td>
            </tr>
            <tr v-if="visibleInspectionChecks.length === 0"><td colspan="9" class="px-4 py-12 text-center text-slate-400">请导入下周查货合同，系统将计算最迟交货日和提醒状态</td></tr>
          </tbody>
        </table>
      </div>
    </div>
  <nav v-if="weeklyCheckMode === 'INSPECTION_REMINDER'" aria-label="查货分页" class="flex justify-end gap-3 text-xs">
    <span>{{ visibleInspectionChecks.length }} 条 · 第 {{ inspectionPage }} / {{ inspectionPageCount }} 页</span>
    <button :disabled="inspectionPage <= 1" @click="inspectionPage--">上一页</button>
    <button :disabled="inspectionPage >= inspectionPageCount" @click="inspectionPage++">下一页</button>
  </nav>
    </template>
    <template v-else-if="weeklyCheckMode === 'HISTORY'">
      <article class="rounded-xl border border-teal-200 bg-white p-4 shadow-sm">
        <header class="flex flex-wrap items-center justify-between gap-3">
          <div class="flex items-center gap-2">
            <h2 class="text-base font-bold text-slate-950">核对历史</h2>
            <span class="rounded-full bg-slate-100 px-2.5 py-1 text-[11px] leading-4 tabular-nums text-slate-600">{{ historyTotal }} 个批次</span>
          </div>
          <CartonScheduleHistoryDownload :key="specialViewerKey" :factory-id="selectedFactoryId" class="sm:[&>button]:min-w-[7.5rem]" />
        </header>
        <p v-if="isCartonSite(selectedFactoryId)" class="mt-1 text-[11px] text-slate-500">业务同步的排期不可撤销。仅可撤销本人在仓库上传且符合条件的批次，撤销后保留原记录。</p>
        <p v-else class="mt-1 text-[11px] text-slate-500">每次导入及核对结果均由后端保存。查看结果会恢复该批次当时的明细，撤销后原记录仍保留。</p>
        <p class="mt-1 text-[11px] font-semibold text-teal-800" data-testid="latest-schedule-hint">{{ latestScheduleHint }}</p>
        <div class="mt-3 flex flex-wrap items-end gap-3 text-xs">
          <label class="space-y-1"><span class="block text-[10px] font-bold text-slate-500">类型</span><select v-model="historyType" aria-label="核对历史类型" class="h-9 rounded-lg border border-slate-200 bg-white px-3 text-xs"><option v-for="option in historyTypeOptions" :key="option.id" :value="option.id">{{ option.label }}</option></select></label>
          <label class="space-y-1"><span class="block text-[10px] font-bold text-slate-500">客户</span><select v-model="historyCustomer" aria-label="核对历史客户" class="h-9 min-w-32 rounded-lg border border-slate-200 bg-white px-3 text-xs"><option v-for="customer in historyCustomerOptions" :key="customer.code" :value="customer.code">{{ customer.label }}</option></select></label>
          <label class="space-y-1"><span class="block text-[10px] font-bold text-slate-500">状态</span><select v-model="historyStatus" aria-label="核对历史状态" class="h-9 rounded-lg border border-slate-200 bg-white px-3 text-xs"><option v-for="option in historyStatusOptions" :key="option.id" :value="option.id">{{ option.label }}</option></select></label>
          <label class="space-y-1"><span class="block text-[10px] font-bold text-slate-500">开始日期</span><input v-model="historyDateFrom" aria-label="核对历史开始日期" type="date" class="h-9 rounded-lg border border-slate-200 bg-white px-2 text-xs"></label>
          <label class="space-y-1"><span class="block text-[10px] font-bold text-slate-500">结束日期</span><input v-model="historyDateTo" aria-label="核对历史结束日期" type="date" :min="historyDateFrom || undefined" class="h-9 rounded-lg border border-slate-200 bg-white px-2 text-xs"></label>
        </div>
        <p v-if="historyDateInvalid" role="alert" class="mt-2 text-xs text-red-700">结束日期不能早于开始日期。</p>
      </article>
      <p v-if="historyCustomerOptionsError" role="status" class="px-4 text-xs text-amber-800">历史客户列表暂时无法加载。<button type="button" class="ml-2 underline" @click="refreshHistoryCustomerOptions">重试客户列表</button></p>
      <p v-if="archiveError" role="alert" class="text-sm text-red-800">{{ archiveError }}</p>
      <article class="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm" :ref="elements.scheduleHistoryList" aria-label="核对历史批次" tabindex="-1">
        <div v-if="historyItems.length" class="divide-y divide-slate-100">
          <div v-for="batch in historyItems" :key="batch.id" class="flex flex-col gap-y-2 px-4 py-3 lg:grid lg:grid-cols-[minmax(0,1fr)_auto_auto_auto] lg:items-center lg:gap-y-0">
            <div class="min-w-0">
              <div class="flex flex-wrap items-center gap-2">
                <span class="rounded px-1.5 py-0.5 text-[10px] font-bold" :class="batch.import_type === 'INSPECTION_SCHEDULE' ? 'bg-blue-50 text-blue-800' : 'bg-teal-50 text-teal-800'">{{ historyTypeLabel(batch.import_type) }}</span>
                <span class="truncate text-[12px] font-semibold text-slate-900">{{ batch.original_filename }}</span>
                <span v-if="batch.status === 'REJECTED'" class="text-[10px] font-bold text-slate-500">已整批撤销</span>
                <span v-else-if="isCartonSite(selectedFactoryId)" class="text-[11px] font-medium text-slate-600">
                  {{ historyAccessLabel(batch) }}
                </span>
              </div>
              <div class="mt-0.5 text-[10px] text-slate-500">{{ batch.parse_summary.schedule_customer?.customer_name || '未绑定客户' }} · {{ (batch.created_at || '').replace('T', ' ').slice(0, 16) || '历史时间待补充' }} · {{ batch.imported_by_name || '历史操作人' }} · {{ batch.parse_summary.row_count ?? 0 }} 行<span v-if="historyReviewCount(batch) !== null"> · 导入时待人工确认 {{ historyReviewCount(batch) }}</span> · 排期版本 {{ historyAsOf(batch) }}<span v-if="batch.parse_summary.sheet_warning_count"> · 未识别附页 {{ batch.parse_summary.sheet_warning_count }} 项</span></div>
              <div v-if="batch.parse_summary.intake_check" class="mt-1 flex flex-wrap gap-x-2 gap-y-1 text-[11px] text-slate-600">
                <span>按现规则初核 · 待下单区 {{ batch.parse_summary.intake_check.pending }} 行</span>
                <span v-if="batch.parse_summary.intake_check.supplements" class="font-semibold text-teal-800">含补充合同 {{ batch.parse_summary.intake_check.supplements }} 行</span>
                <span>基础资料通过 {{ batch.parse_summary.intake_check.complete }} 行</span>
                <span v-for="(count, reason) in batch.parse_summary.intake_check.issues" :key="reason" class="text-amber-800">{{ reason }} {{ count }} 行</span>
              </div>
              <details v-if="batch.parse_summary.supplement_report?.length" class="mt-1 text-xs text-amber-800">
                <summary class="cursor-pointer font-semibold">补导未替换 {{ batch.parse_summary.supplement_report.length }} 行 · 查看原因</summary>
                <ul class="mt-1 max-h-40 overflow-auto">
                  <li v-for="(issue, index) in batch.parse_summary.supplement_report" :key="index">
                    <span v-if="issue.row">{{ issue.sheet }} 第 {{ issue.row }} 行 · </span>{{ issue.reason }}
                  </li>
                </ul>
              </details>
              <p v-if="batch.status !== 'REJECTED' && batch.parse_summary.history_access === 'BUSINESS' && batch.import_type === 'WEEKLY_SCHEDULE'"
                class="mt-1 break-all text-xs text-slate-600">
                <span v-if="downloadMode(batch) === 'SYNCED'">按本批业务原表核对，含未进入汇总的排期行。</span>
                <span v-else-if="downloadMode(batch) === 'UNIFIED'" class="font-medium text-teal-800"> 原表已是统一格式</span>
                <span v-else-if="!downloadMode(batch)">本批没有可下载的业务原表。点「查看结果」核对仓库收到的内容。</span>
                <span v-if="batch.parse_summary.download_scope_pending && downloadMode(batch)" class="block text-amber-800">旧批次将在下载时核对整表归属，无法确认时请联系仓库主管。</span>
              </p>
            </div>
            <div role="group" :aria-label="`批次操作 ${batch.original_filename}`" class="flex min-w-0 flex-wrap items-center justify-end gap-2 lg:contents">
              <template v-if="batch.status !== 'REJECTED'">
                <CartonScheduleWithdrawControl v-if="batch.import_type === 'WEEKLY_SCHEDULE' && canUndoHistoryRow(batch)" :batch="batch" :busy="undoingImport || !apiConnected"
                  @preview="value => scheduleWithdrawTarget = value" />
                <button v-else-if="batch.import_type === 'INSPECTION_SCHEDULE' && canUndoScheduleImport && canUndoHistoryRow(batch)" type="button"
                  :disabled="undoingImport || !apiConnected" :aria-label="`撤销本次导入 ${batch.original_filename}`"
                  class="carton-workspace-button carton-history-action !border-rose-200 !text-rose-800 hover:!bg-rose-50 lg:col-start-2"
                  @click="undoImportTarget = batch; undoImportReason = '本次导入文件有误'">撤销本次导入</button>
                <div v-if="downloadMode(batch)" class="flex flex-wrap justify-end gap-y-2 max-lg:gap-x-2 lg:col-start-3 lg:row-span-2 lg:row-start-1">
                  <button type="button" class="carton-workspace-button carton-history-action !border-teal-300 !bg-teal-50 !text-teal-900"
                    :disabled="!!downloading || !apiConnected" @click="downloadArchive(batch, 'original')">
                    {{ downloading?.id === batch.id && downloading.kind === 'original' ? '正在下载…'
                      : downloadMode(batch) === 'SYNCED' ? '下载同步排期' : downloadMode(batch) === 'ORIGINAL' ? '下载混客原件' : '下载业务原表' }}
                  </button>
                  <button v-if="downloadMode(batch) === 'JP'" type="button"
                    class="carton-workspace-button carton-history-action" :disabled="!!downloading || !apiConnected"
                    @click="downloadArchive(batch, 'archive-heyuan')">{{ downloading?.id === batch.id && downloading.kind === 'archive-heyuan' ? '正在生成…' : '下载河源统一表' }}</button>
                </div>
                <button type="button" class="carton-workspace-button carton-history-action lg:col-start-4" @click="openHistoryBatch(batch)">查看结果</button>
              </template>
              <button v-else type="button" class="carton-workspace-button carton-history-action lg:col-start-4" @click="openHistoryBatch(batch)">查看已撤销批次</button>
            </div>
          </div>
        </div>
        <p v-else-if="!historyLoading && !historyError" class="px-4 py-8 text-center text-[11px] text-slate-400">没有符合条件的核对历史</p>
        <p v-if="historyError" role="alert" class="p-3 text-xs text-red-700">{{ historyError }}</p>
        <p v-if="historyLoading" class="p-3 text-xs text-slate-500">正在读取核对记录…</p>
        <div class="flex items-center justify-end gap-3 border-t p-3 text-xs">
          <button type="button" :disabled="historyLoading || historyPage <= 1" @click="goHistoryPage(historyPage - 1)">上一页</button>
          <span>第 {{ historyPage }} / {{ historyPageCount }} 页 · 每页 {{ HISTORY_PAGE_SIZE }} 条</span>
          <button type="button" :disabled="historyLoading || historyPage >= historyPageCount" @click="goHistoryPage(historyPage + 1)">下一页</button>
        </div>
      </article>
    </template>
  </section>
</template>

<style scoped>
/* Optional controls grow leftwards from the stable result action. */
:deep(.carton-history-action) {
  min-width: 6.25rem;
}
@media (min-width: 64rem) {
  :deep(.carton-history-action) {
    grid-row: 1 / span 2;
    margin-inline-start: .5rem;
  }
}
@media (max-width: 39.999rem) {
  :deep(.carton-history-action) {
    min-width: 5.625rem;
    padding-inline: .5rem;
  }
}
</style>
