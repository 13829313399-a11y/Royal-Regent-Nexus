<script setup lang="ts">
import { computed, shallowRef, ref, useId, watch } from 'vue'
import { useRoute, useRouter, onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router'
import { ClipboardList, Info, FileText } from '@lucide/vue'
import StatusPill from '@/components/common/StatusPill.vue'
import { Button } from '@/components/ui/button'
import DateRangeFilter from '@/components/DateRangeFilter.vue'
import CartonSelectionSummary from '@/components/CartonSelectionSummary.vue'
import type { DateRange } from 'reka-ui'
import FabricProcurementWorkspace from './FabricProcurementWorkspace.vue'
import FabricReceivingHelp from './FabricReceivingHelp.vue'
import FabricDashboard from './FabricDashboard.vue'
import FabricApprovalsWorkspace from './FabricApprovalsWorkspace.vue'
import SemiDashboard from './SemiDashboard.vue'
import FabricReceivingRecords from './FabricReceivingRecords.vue'
import FabricReasons from './FabricReasons.vue'
import FabricReferenceWorkspace from './FabricReferenceWorkspace.vue'
import FabricMasterWorkspace from './FabricMasterWorkspace.vue'
import SemiMasterWorkspace from './SemiMasterWorkspace.vue'
import FabricSourcePlaceholder from './FabricSourcePlaceholder.vue'
import FabricMonthlyWorkspace from './FabricMonthlyWorkspace.vue'
import FabricSpoolMonthly from './FabricSpoolMonthly.vue'
import FabricMonthClose from './FabricMonthClose.vue'
import FabricCustomerInventory from './FabricCustomerInventory.vue'
import FabricOrderSummary from './FabricOrderSummary.vue'
import FabricInventorySetup from './FabricInventorySetup.vue'
import FabricCutover from './FabricCutover.vue'
import FabricCutoverReturn from './FabricCutoverReturn.vue'
import FabricActivityLog from './FabricActivityLog.vue'
import FabricSubcontractWorkspace from './FabricSubcontractWorkspace.vue'
import FabricSpoolWorkspace from './FabricSpoolWorkspace.vue'
import SemiOperationsWorkspace from './SemiOperationsWorkspace.vue'
import WarehouseOperationsWorkspace from './WarehouseOperationsWorkspace.vue'
import { redirectSemiView } from './routes'
import { operationsView } from './operations'
import WarehouseDocumentPreview from '@/features/warehouse-foundation/WarehouseDocumentPreview.vue'
import SemiReleaseImport from './SemiReleaseImport.vue'
import SemiOpeningInventory from './SemiOpeningInventory.vue'
import SemiStocktake from './SemiStocktake.vue'
import SemiClosingWorkspace from './SemiClosingWorkspace.vue'
import type { SemiClosingView } from '@/api/semiClosing'
import { warehouseDocumentSpec, type WarehousePreviewKind } from './documentPreviews'
import { useAuthStore } from '@/stores/auth'
import { fabricInitializationAccess, initializationViews, FABRIC_RECORD_KIND_BY_VIEW, warehousePath, type WarehouseWorkspace, type WarehouseSection, type WarehouseView } from './navigation'

const props = defineProps<{ warehouse: WarehouseWorkspace; section: WarehouseSection; rememberedView?: string }>()
const emit = defineEmits<{ viewChange: [path: string, view: string] }>()
const route = useRoute()
const router = useRouter()
const mobileViewId = 'warehouse-view-' + useId()
const dates = shallowRef<DateRange>({ start: undefined, end: undefined })
const auth = useAuthStore()
const semi = computed(() => props.warehouse.id === 'semi-finished-warehouse')
const inventoryPage = computed(() => props.section.path === 'inventory')
const fabricInventory = computed(() => inventoryPage.value && !semi.value)
const setupAccess = computed(() => fabricInventory.value ? fabricInitializationAccess(auth) : [])
const setupViews = computed(() => props.section.views.filter(v => setupAccess.value.includes(v.id)))
const setupRequested = computed(() => {
  const id = route.query.view ?? props.rememberedView
  return fabricInventory.value && typeof id === 'string' && initializationViews.includes(id) ? id : ''
})
const restrictedSetup = computed(() => !!setupRequested.value && !setupAccess.value.includes(setupRequested.value))
const traceOnly = computed(() => {
  if (!restrictedSetup.value || !auth.can('fabric_operations:read', 'huakang-c', 'pmc-warehouse')) return false
  const record = setupRequested.value === 'opening' ? route.query.opening : route.query.cutover_batch
  return typeof record === 'string' && !!record.trim()
})
const currentView = computed(() => {
  const isSemi = props.warehouse.id === 'semi-finished-warehouse'
  const requestedId = route.query.view === undefined && !(isSemi && props.section.path === 'receipts') ? props.rememberedView : route.query.view
  const id = props.warehouse.id === 'fabric-warehouse' && props.section.path === 'inventory' && typeof requestedId === 'string' && FABRIC_RECORD_KIND_BY_VIEW[requestedId] ? 'movements' : requestedId
  const fallback = props.warehouse.id === 'fabric-warehouse' && props.section.path === 'receipts'
    ? props.section.views.find(view => view.id === 'pending')! : props.section.views[0]!
  if (restrictedSetup.value && !traceOnly.value) return fallback
  return props.section.views.find(view => view.id === id) ?? fallback
})
watch(() => traceOnly.value ? 'stock' : currentView.value.id,
  id => emit('viewChange', warehousePath(props.warehouse, props.section.path), id), { immediate: true })
watch(() => restrictedSetup.value && !traceOnly.value && route.query.view, denied => {
  if (denied) void router.replace({ path: route.path, query: { factory: route.query.factory, view: 'stock' } })
}, { immediate: true })
function selectView(view: WarehouseView) {
  const fabricReceiptLocation = fabricReceipts.value && (route.query.order_no || route.query.tracking || route.query.purchase_status)
  if (currentView.value.id === view.id && !route.query.source && !route.query.receipt && !route.query.purchase_id && !fabricReceiptLocation &&
      !(fabricInventory.value && route.query.receipt_stock)) return
  return router.push({ path: route.path, query: { ...route.query, view: view.id,
    source: undefined, receipt: undefined, purchase_id: undefined, subcontract_id: undefined, cutover_batch: undefined,
    ...(fabricReceipts.value ? { order_no: undefined, tracking: undefined, purchase_status: undefined } : {}),
    ...(fabricInventory.value ? { count: undefined, opening: undefined, cutover_resume: undefined, cutover_page: undefined, cutover_filter: undefined, kind: undefined, record: undefined, raw_return_from: undefined, subcontract_scope: undefined, subcontract_record: undefined, receipt_stock: undefined } : {}),
    ...(semi.value ? { record: undefined, release: undefined, receipt_progress: undefined, followup: undefined,
      processing_lane: undefined, packaging_lane: undefined, rework_lane: undefined, holds_lane: undefined, batch: undefined, kind: undefined,
      count: undefined, return_month: undefined, check_open: undefined, master_ids: undefined, master_unresolved: undefined,
      master_lane: undefined, quote_factory:undefined, reconcile_lane:undefined, fee_processor:undefined, fee_status:undefined,
      fee_source:undefined, fee_from:undefined, opening_lane:undefined, carry_status:undefined, review_lane:undefined, count_status:undefined, task_focus: undefined, task_pending: undefined, fee_task: undefined, fee_open: undefined } : {}),
  } })
}
async function selectMobileView(event: Event) {
  const select = event.target as HTMLSelectElement
  const view = props.section.views.find(item => item.id === select.value)
  try { if (view) await selectView(view) }
  finally { select.value = mobileActive.value }
}
watch(() => route.fullPath, () => {
  if (!semi.value || route.path !== warehousePath(props.warehouse, props.section.path)) return
  const redirect = redirectSemiView(props.section.path, route)
  if (redirect) void router.replace(redirect)
  else if (props.section.path === 'exceptions' && route.query.view === 'missing') {
    void router.replace({ path: route.path, query: { ...route.query, view: 'differences' } })
  }
}, { immediate: true })
const liveOperations = computed(() => operationsView(semi.value ? 'semi' : 'fabric', props.section.path, currentView.value.id))
const approvalMode = computed(() => {
  const mode = route.query.fabric_approval_mode
  return !semi.value && props.section.path === 'overview' && (mode === 'review' || mode === 'mine' || mode === 'audit') ? mode : undefined
})
const releaseImport = computed(() => semi.value && props.section.path === 'receipts' && currentView.value.id === 'import-review')
const fabricActivity = computed(() => !semi.value && props.section.path === 'activity')
const fabricExceptions = computed(() => !semi.value && props.section.path === 'exceptions')
const masterGroups = [
  { label: '物料资料', ids: ['items', 'units'] },
  { label: '往来单位', ids: ['partners', 'processors', 'customers'] },
  { label: '仓储资料', ids: ['locations', 'recipients'] },
  { label: '业务设置', ids: ['reasons'] },
]
const group = computed(() => masterGroups.find(g => g.ids.includes(currentView.value.id)))
const childViews = computed(() => (group.value?.ids ?? []).flatMap(id => props.section.views.filter(item => item.id === id)))
const setupActive = computed(() => setupAccess.value.includes(currentView.value.id))
const inventoryViews = computed(() => {
  const regular = props.section.views.filter(v => !initializationViews.includes(v.id))
  const first = setupViews.value[0]
  // Re-selecting the active group keeps the current child and its work in progress.
  if (first) regular.push({ ...(setupActive.value ? currentView.value : first), title: '初始化管理' })
  return regular
})
const mobileViews = computed(() => fabricInventory.value ? inventoryViews.value : props.section.views)
const mobileActive = computed(() => traceOnly.value ? '' : currentView.value.id)
const navigationViews = computed(() => !masterMode.value ? mobileViews.value : masterGroups.flatMap(g => {
  const item = props.section.views.find(v => v.id === g.ids[0])
  return item ? [{ ...item, title: g.label }] : []
}))
function navigationActive(id: string) { return masterMode.value ? group.value?.ids[0] === id : currentView.value.id === id }
const fabricReceipts = computed(() => !semi.value && props.section.path === 'receipts')
const masterMode = computed(() => !semi.value && props.section.path === 'master')
const monthlyView = computed(() => !semi.value && props.section.path === 'closing' && ['monthly', 'reconciliation', 'recipients'].includes(currentView.value.id) ? currentView.value.id as 'monthly' | 'reconciliation' | 'recipients' : undefined)
const fabricClosing = computed(() => !semi.value && props.section.path === 'closing')
const semiClosing = computed(() => semi.value && props.section.path === 'closing' ? currentView.value.id as SemiClosingView : undefined)
const fabricClosingRecords = computed(() => !semi.value && props.section.path === 'closing' && currentView.value.id === 'records')
const semiLocations = computed(() => semi.value && props.section.path === 'master')
const sourcePlaceholder = computed(() => fabricReceipts.value && currentView.value.id === 'procurement-interface' ? 'interface' : undefined)
const previewKind = ref<WarehousePreviewKind>()
const preview = ref<InstanceType<typeof WarehouseDocumentPreview>>()
const previewSpec = computed(() => warehouseDocumentSpec(semi.value, previewKind.value ?? 'receipt'))
function leavePreview() {
  return !preview.value?.hasChanges() || window.confirm('当前填写仅用于预览，离开后将清空。确定离开？')
}
onBeforeRouteLeave(leavePreview)
onBeforeRouteUpdate(leavePreview)
watch(() => route.fullPath, () => { previewKind.value = undefined })
const previewActions = computed<{ kind: WarehousePreviewKind; label: string }[]>(() => {
  if (semi.value && props.section.path === 'overview') return [{ kind: 'receipt', label: '预览收料单' }, { kind: 'issue', label: '预览发料单' }, { kind: 'stock', label: '预览库存详情' }]
  if (props.section.path === 'receipts') return [{ kind: 'receipt', label: '预览收料单' }]
  if (props.section.path === 'inventory') return [{ kind: 'stock', label: '预览库存详情' }, { kind: 'issue', label: '预览发料单' }]
  return []
})
const procurementMode = computed(() => {
  if (semi.value) return undefined
  if (props.section.path === 'receipts' && currentView.value.id === 'pending') return 'pending'
  if (props.section.path === 'receipts' && currentView.value.id === 'import-review') {
    return route.query.source === 'all' ? 'orders' : route.query.source === 'returned' ? 'returned' : 'import'
  }
  return undefined
})
const receivingMode = computed(() => {
  if (semi.value) return undefined
  if (props.section.path === 'receipts' && currentView.value.id === 'history') return 'receipts'
  if (props.section.path === 'inventory' && currentView.value.id === 'stock') return 'stock'
  if (props.section.path === 'inventory' && currentView.value.id === 'movements') return 'movements'
  return undefined
})
const filters = computed(() => {
  const id = currentView.value.id
  switch (props.section.path) {
    case 'orders': return id === 'demand' ? ['合同号', '物料', '跟进状态'] : id === 'purchases' ? ['供应商', semi.value ? '配件' : '物料', '到货状态'] : ['加工方', '工序', '办理状态']
    case 'receipts': return id === 'import-review' ? ['来源', '校验状态', '核对状态'] : [semi.value ? '加工方 / 供应商' : '供应商', '来源单据', id === 'history' || id === 'processing-returns' ? '质量状态' : '办理状态']
    case 'inventory': {
      if (id === 'processing') return ['加工方', '加工工序', '办理状态']
      if (id === 'packaging') return ['包装车间', '加工状态', '交接状态']
      if (id === 'pending-issues') return ['领用方', '用途', '办理状态']
      if (id === 'issues') return ['领料方', '仓位', '用途']
      if (id === 'returns') return ['退回方', '仓位', '质量状态']
      if (id === 'movements') return ['业务类型', '仓库 / 仓位', '经办人']
      return ['仓库', '仓位', id === 'stocktake' ? '盘点状态' : semi.value ? '加工状态' : '质量状态']
    }
    case 'exceptions': return ['异常类型', '责任人', '处理状态']
    case 'closing': return ['核对月份', '往来单位', '核对状态']
    case 'master': return ['资料类型', '启用状态']
    case 'activity': return ['操作人', '业务类型', '操作']
    default: return []
  }
})
const inventoryDates: Record<string, string> = { stock: '最近入库日期', 'pending-issues': '要求发料日期', issues: '发料日期', processing: '要求回期', packaging: '交接日期', summary: '统计期间', movements: '业务日期', returns: '退料日期', transfers: '移库日期', stocktake: '盘点日期' }
const dateLabel = computed(() => {
  switch (props.section.path) {
    case 'orders': return currentView.value.id === 'demand' ? '要求用料日期' : semi.value && currentView.value.id !== 'purchases' ? '要求回货日期' : '约定到货日期'
    case 'receipts': return currentView.value.id === 'import-review' ? '导入日期' : currentView.value.id === 'pending' ? '预计到货 / 回货日期' : '收货日期'
    case 'inventory': return inventoryDates[currentView.value.id]
    case 'exceptions': return '登记日期'
    case 'activity': return '操作日期'
    default: return undefined
  }
})
</script>

<template>
  <section class="warehouse-page" :class="{ 'fabric-receipts-page': fabricReceipts, 'fabric-master-page': masterMode, 'warehouse-inventory-page': inventoryPage, 'fabric-inventory-page': fabricInventory || fabricExceptions || fabricClosing }">
    <FabricCutoverReturn v-if="!semi && currentView.id !== 'cutover'" />
    <FabricApprovalsWorkspace v-if="approvalMode" :mode="approvalMode" />
    <FabricDashboard v-else-if="!semi && section.path === 'overview'" />
    <SemiDashboard v-else-if="section.path === 'overview'" />
    <template v-else>
    <h1 v-if="semi || fabricReceipts || masterMode || inventoryPage || fabricExceptions || fabricActivity || fabricClosing" class="sr-only">{{ section.title }}</h1>
    <header v-else class="warehouse-heading">
      <div><p class="warehouse-eyebrow">华康 C / {{ warehouse.title }}</p><h1>{{ section.title }}</h1><p>{{ section.description }}</p></div>
      <StatusPill :label="releaseImport ? '放产导入' : monthlyView ? '数量对账已接入' : masterMode || semiLocations ? '基础资料已启用' : sourcePlaceholder ? '入口预留 · 待接入' : liveOperations ? '收发与交接' : procurementMode || receivingMode ? '采购来源与实际入库已接入' : '待建设'" :tone="releaseImport || monthlyView || liveOperations || procurementMode || receivingMode || masterMode || semiLocations ? 'teal' : 'amber'" />
    </header>
    <div v-if="!semi && !fabricClosing && !fabricReceipts && !masterMode && !semiLocations && !liveOperations && !monthlyView && !['subcontract', 'spools', 'order-summary', 'opening', 'stocktake', 'count-reviews', 'cutover'].includes(currentView.id)" class="warehouse-notice" role="note"><Info :size="18" aria-hidden="true" /><p>{{ semi ? '加工任务、实收、加工发回和包装交接可在对应栏目登记。当前栏目尚待建设。' : '采购实收、出库、退料和调仓分别留痕。数量汇总、期初库存与盘点已开放；计价和正式月结确认尚待建设。' }}</p></div>

    <details v-if="!semi && previewActions.length && !fabricReceipts && !inventoryPage" class="fabric-receiving-help"><summary><FileText :size="17" />查看单据字段样式</summary><div class="fabric-receiving-help-content"><p>样式预览只用于查看字段；实际登记请使用下方业务操作。</p><Button v-for="action in previewActions" :key="action.kind" variant="outline" size="sm" @click="previewKind = action.kind">{{ action.label }}</Button></div></details>

    <section class="warehouse-panel" :class="{ 'fabric-receipts-panel': fabricReceipts, 'fabric-master-panel': masterMode }" :aria-label="section.title">
      <div :class="{ 'semi-page-navigation':semi&&section.views.length>1, 'fabric-receipts-navigation': fabricReceipts || masterMode || fabricInventory || fabricExceptions || fabricClosing, 'fabric-inventory-navigation': fabricInventory || fabricExceptions || fabricClosing }">
      <div v-if="section.views.length > 1" class="warehouse-tabs" role="group" aria-label="业务分区">
        <button v-for="item in navigationViews" :key="item.id" type="button" :aria-pressed="navigationActive(item.id)" @click="selectView(item)">{{ item.title }}</button>
      </div>
      <label v-if="section.views.length > 1" class="warehouse-mobile-view">当前业务分区<select :id="mobileViewId" name="warehouse_view" :value="currentView.id" aria-label="选择业务分区" @change="selectMobileView"><option v-for="item in navigationViews" :key="item.id" :value="item.id">{{ item.title }}</option></select></label>
      <FabricReceivingHelp v-if="fabricReceipts && procurementMode !== 'pending'" :actions="previewActions" @preview="previewKind = $event" />
      <details v-if="fabricClosing && currentView.id !== 'spool-monthly'" class="fabric-receiving-help"><summary><Info :size="15" />对账说明</summary><div class="fabric-receiving-help-content"><strong>按归属账期交账</strong><p>收发数量汇总看全貌，供应商收料和领用方发料分别核对；不同单位不相加。采购实收归入手动，车间退料扣减净发料，冲销按更正发生月份扣回。</p><p>期初库存、盘点和调仓不计入供应商进货或车间领料；库存结余到库存管理查看。参考价格保留原单依据，不计算应付金额。</p><p>月底交账提供客户金额、库存状态更新和按实际区间的供应商明细。主管可预览截账影响、锁月或填因解锁。</p></div></details>
      <details v-if="fabricExceptions" class="fabric-receiving-help">
        <summary><Info :size="15" />处理说明</summary>
        <div v-if="currentView.id === 'count-reviews'" class="fabric-receiving-help-content">
          <strong>这里只复核已入账的盘差</strong>
          <p>待审差异请回库存盘点原单审批。已入账的差异可在这里查原单、记录复核结论，复核不再调整库存。</p>
        </div>
        <div v-else class="fabric-receiving-help-content"><strong>按原业务核对，再办理更正</strong><p>录错入库数量或仓位，到「收料入库 → 入库记录」冲销；录错出库，到「库存管理 → 收发记录」找原出库单。冲销需填写原因，原单仍保留。</p><p>正常分批到货继续在待收料追货，车间退料在库存管理办理。物料缺资料到基础资料补齐。质量问题由 QC 负责，本页可查看历史受限批次，调仓不会解除限制。</p><p>短收、超收、责任分派与处理关闭的独立异常流程尚未接入。</p></div></details>
      <details v-if="masterMode" class="fabric-receiving-help"><summary><Info :size="15" />资料说明</summary><div class="fabric-receiving-help-content"><strong>基础资料已启用 · 先满足仓库收发</strong><p>有权限的人员可维护物料、计量单位、供应商、加工厂和仓位。客户名称取自历史单据，仓储资料可查领用部门与去向，业务设置可维护常用原因和分类，并按使用次数核对原单。办理业务时可以补充填写。</p><p>物料先确认编码、名称、分类和库存单位；规格、颜色、材质按已确认资料补充。供应商固定编号用于送货识别、专用入口和收料对账。单位换算只保存有依据的资料，不自动换算收发数量。</p><p>后续衔接工程和采购资料时，应沿用已有编号及对应关系，避免重复建档。导入候选须人工确认后启用，历史单据保留当时资料。</p></div></details>
      </div>
      <div :class="{ 'semi-page-content':semi, 'fabric-receipts-content': fabricReceipts, 'fabric-master-content': masterMode, 'fabric-inventory-content': fabricInventory || fabricExceptions || fabricClosing }">
      <nav v-if="masterMode && childViews.length > 1" class="catalog-children" :class="{ 'location-tabs': currentView.id === 'locations' }" aria-label="资料类别">
        <button v-for="item in childViews" :key="item.id" type="button" :aria-pressed="item.id === currentView.id" @click="selectView(item)">{{ item.title }}</button>
      </nav>
      <nav v-if="setupActive && setupViews.length > 1" class="catalog-children setup-children" aria-label="初始化管理">
        <button v-for="item in setupViews" :key="item.id" type="button" :aria-pressed="item.id === currentView.id" @click="selectView(item)">{{ item.title }}</button>
      </nav>
      <FabricSubcontractWorkspace v-if="fabricInventory && currentView.id === 'subcontract'" mode="orders" />
      <FabricSpoolWorkspace v-else-if="fabricInventory && currentView.id === 'spools'" factory-id="huakang-c" />
      <FabricSubcontractWorkspace v-else-if="masterMode && currentView.id === 'processors'" mode="processors" />
      <FabricActivityLog v-else-if="fabricActivity" />
      <FabricCutover v-else-if="fabricInventory && currentView.id === 'cutover'" :key="String(traceOnly)" :trace-only="traceOnly" />
      <FabricInventorySetup v-else-if="fabricExceptions && currentView.id === 'count-reviews'" mode="stocktake" reviews-only />
      <FabricInventorySetup v-else-if="fabricInventory && (currentView.id === 'opening' || currentView.id === 'stocktake')" :key="currentView.id + traceOnly" :trace-only="traceOnly" :mode="currentView.id" />
      <FabricOrderSummary v-else-if="!semi && section.path === 'inventory' && currentView.id === 'order-summary'" />
      <SemiReleaseImport v-else-if="releaseImport" />
      <SemiOpeningInventory v-else-if="semi && inventoryPage && currentView.id === 'opening'" />
      <SemiStocktake v-else-if="semi && inventoryPage && currentView.id === 'stocktake'" />
      <SemiClosingWorkspace v-else-if="semiClosing" :view="semiClosing" />
      <SemiOperationsWorkspace v-else-if="semi && liveOperations" warehouse="semi" :section="section.path" :view="currentView.id" :title="currentView.title" :description="currentView.description" />
      <WarehouseOperationsWorkspace v-else-if="liveOperations" warehouse="fabric" :section="section.path" :view="currentView.id" :title="currentView.title" :description="currentView.description" />
      <FabricProcurementWorkspace v-else-if="procurementMode" :mode="procurementMode" :tracking="typeof route.query.tracking === 'string' ? route.query.tracking : undefined" :order-no="typeof route.query.order_no === 'string' ? route.query.order_no : undefined" :purchase-id="typeof route.query.purchase_id === 'string' ? route.query.purchase_id : undefined">
        <template #help><FabricReceivingHelp compact :actions="previewActions" @preview="previewKind = $event" /></template>
      </FabricProcurementWorkspace>
      <FabricReceivingRecords v-else-if="receivingMode" :mode="receivingMode" />
      <FabricReasons v-else-if="masterMode && currentView.id === 'reasons'" />
      <FabricReferenceWorkspace v-else-if="masterMode && ['customers','recipients'].includes(currentView.id)" :key="currentView.id" :view="currentView.id" />
      <SemiMasterWorkspace v-else-if="semiLocations" :view="currentView.id" /><FabricMasterWorkspace v-else-if="masterMode" :view="currentView.id" />
      <FabricSourcePlaceholder v-else-if="sourcePlaceholder" :mode="sourcePlaceholder" />
      <FabricMonthlyWorkspace v-else-if="monthlyView" :view="monthlyView" />
      <FabricSpoolMonthly v-else-if="fabricClosing && currentView.id === 'spool-monthly'" />
      <FabricCustomerInventory v-else-if="fabricClosing && currentView.id === 'customer-inventory'" />
      <FabricMonthClose v-else-if="fabricClosingRecords" />
      <template v-else>
      <div class="warehouse-table-heading"><div><h2>{{ currentView.title }}</h2><p>{{ currentView.description }}</p></div></div>
      <div v-if="section.path !== 'overview'" class="warehouse-list-toolbar">
        <p class="warehouse-toolbar-note">筛选与操作预览 · 接通业务数据后可用</p>
        <fieldset class="warehouse-filter-fields" disabled aria-label="筛选预览，业务数据待接入">
          <label v-if="!fabricClosingRecords" class="warehouse-keyword">查找记录<input type="search" :placeholder="semi ? '单据 / 生产单 / 产品款式' : '单据 / 放产单 / 物料编码'" :aria-label="`${currentView.title}关键字筛选`" /></label>
          <label v-for="filter in filters" :key="filter">{{ filter }}<select :aria-label="`${currentView.title}${filter}筛选`"><option>全部{{ filter }}</option></select></label>
          <div v-if="dateLabel" class="warehouse-date-filter"><span>{{ dateLabel }}</span><DateRangeFilter v-model="dates" :label="`${currentView.title}日期范围`" /></div>
          <label>排序<select :aria-label="`${currentView.title}排序`"><option>默认顺序</option><option>编号顺序</option><option v-if="dateLabel">日期由早到晚</option><option v-if="dateLabel">日期由晚到早</option></select></label>
          <Button variant="outline" size="sm" disabled>清空筛选</Button>
        </fieldset>
        <div class="warehouse-actions"><Button v-for="action in currentView.actions" :key="action" variant="outline" size="sm" disabled :title="`${action}待接入业务功能`">{{ action }}</Button></div>
        <CartonSelectionSummary :rows="[]" :visible-ids="[]" />
      </div>
      <div class="warehouse-table-scroll" tabindex="0" role="region" :aria-label="`${currentView.title}字段预览，可横向滚动`">
        <table><caption class="sr-only">{{ currentView.title }}字段预览，非实际业务记录</caption><thead><tr><th v-for="column in currentView.columns" :key="column" scope="col">{{ column }}</th></tr></thead><tbody /></table>
      </div>
      <div class="warehouse-empty" role="status"><ClipboardList :size="30" aria-hidden="true" /><h3>{{ currentView.title }}待接入</h3><p>接通业务数据后，在这里查看和办理。当前没有加载记录，不代表实际数量为零。</p></div>
      <footer v-if="section.path !== 'overview'" class="warehouse-list-footer"><span>业务记录未接入 · 分页待开放</span><div><Button variant="outline" size="sm" disabled>上一页</Button><Button variant="outline" size="sm" disabled>下一页</Button></div></footer>
      </template>
      </div>
    </section>
    <p v-if="!semi && !fabricReceipts && !inventoryPage && !fabricExceptions && !fabricClosing" class="warehouse-footnote">{{ warehouse.title }}独立管理收发和库存 · 来源单据贯穿订单、收料、发料与对账</p>
    </template>
    <WarehouseDocumentPreview v-if="previewKind" :key="`${warehouse.id}:${previewKind}`" ref="preview" :spec="previewSpec" :warehouse-title="warehouse.title" @close="previewKind = undefined" />
  </section>
</template>

<style scoped>
.catalog-children { display:flex; flex-wrap:wrap; gap:4px; border-bottom:1px solid var(--border); margin-bottom:16px; }
.catalog-children.location-tabs { margin-bottom:0; }
.catalog-children button { padding:8px 14px 10px; color:var(--muted-foreground); border-bottom:2px solid transparent; font-size:14px; }
.catalog-children button:hover,.catalog-children button[aria-pressed=true] { color:var(--primary); border-color:currentColor; font-weight:600; }
.setup-children { padding: 8px 12px 0; margin-bottom: 0; }
@media(max-width:700px){.catalog-children:not(.setup-children) { display:none; }}
</style>
