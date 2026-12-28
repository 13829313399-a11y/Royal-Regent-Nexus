<script setup lang="ts">
import { getActivePinia } from 'pinia'
import { useAuthStore } from '@/stores/auth'
import type { workbenchOrigin } from './location'
import CuttingDetailDialog from './CuttingDetailDialog.vue'
import { useOrderReadiness } from './useOrderReadiness'
import { workflowLabels as statusLabels } from './orderHandling'
import CuttingCoverage from './CuttingCoverage.vue'
import PageHeader from '@/components/common/PageHeader.vue'
import { computed, inject, nextTick, onBeforeUnmount, onMounted, ref, useId, watch } from 'vue'
import { onBeforeRouteLeave, routeLocationKey, routerKey, RouterLink, type RouteLocationRaw } from 'vue-router'
import { ChevronLeft, ChevronRight, ClipboardList, Search } from '@lucide/vue'
import SectionPanel from '@/components/common/SectionPanel.vue'
import StatusPill from '@/components/common/StatusPill.vue'
import { Button } from '@/components/ui/button'
import { cuttingApi, errorMessage, type Access, type BomData, type MasterRecord, type Command } from './api'
import { orderSets, matchEvidence, recommendBom } from './bomRecommendation'
import { ordersApi, type CuttingOrder, type OrderAction, type OrderCommand, type OrderRevision, type EtaBatch, type DemandInput } from './ordersApi'
import { CUTTING_BASE, CUTTING_FACTORY, type CuttingWorkspace } from './navigation'
import CuttingPlanEditor from './CuttingPlanEditor.vue'
import CuttingPlanSummary from './CuttingPlanSummary.vue'
import CuttingPlanDiff from './CuttingPlanDiff.vue'
import CuttingDirectRequests from './CuttingDirectRequests.vue'
import { eligible, type Result as DirectResult } from './directRequests'
import CuttingMaterialRequests from './CuttingMaterialRequests.vue'
import CuttingMaterialUsage from './CuttingMaterialUsage.vue'
import CuttingProductionSummary from './CuttingProductionSummary.vue'
import { taskInput, type PlanTaskInput } from './planning'
import { orderHistoryTime, orderProductName, orderStyleCategory } from './orderDisplay'
import { cuttingDestination, cuttingQueryDay, navigateStockLocation, readCuttingLocation, readInventoryOrderView, readOrderStockFilters, readScheduleBucket, readScheduleKeyword, readStockFilters, scheduleBuckets, type ScheduleBucket, stockInventoryLocation, useCuttingLocation, workbenchReturn, type CuttingLocation } from './location'
import { businessDay } from './workspaceApi'
import CuttingLocationNotice from './CuttingLocationNotice.vue'
import CuttingPlanningMetrics from './CuttingPlanningMetrics.vue'
import CuttingInventory from './CuttingInventory.vue'
import CuttingStockSummary from './CuttingStockSummary.vue'
import CuttingStockLink from './CuttingStockLink.vue'
import CuttingOrderStockList from './CuttingOrderStockList.vue'
import CuttingActivityPage from './CuttingActivityPage.vue'
import CuttingSubnav from './CuttingSubnav.vue'
import CuttingWorkViews from './CuttingWorkViews.vue'
import CuttingScheduleImport from './CuttingScheduleImport.vue'
import CuttingOrderReceipt from './CuttingOrderReceipt.vue'
import CuttingPurchaseReplyEvidence from './CuttingPurchaseReplyEvidence.vue'
import CuttingPurchaseSourcePicker from './CuttingPurchaseSourcePicker.vue'
import CuttingPurchaseProgress from './CuttingPurchaseProgress.vue'
import CuttingPurchaseSourceReference from './CuttingPurchaseSourceReference.vue'
import { requestScheduleHeadingFocus, takeScheduleHeadingFocus, trackFocus, trackReadFocus, watchScheduleReturnFocus, takeScheduleReturnFocus } from './readFocus'

const props=defineProps<{ workspace: CuttingWorkspace; preview?: { order: CuttingOrder; rights: Access; origin: ReturnType<typeof workbenchOrigin>; day:string; reviewPlan?:boolean } }>()
const emit=defineEmits<{ 'planning-query-applied':[keyword:string]; dismiss:[]; changed:[] }>()
const route=inject(routeLocationKey,undefined)
const router=inject(routerKey,undefined)
const returnToTasks=computed(()=>props.workspace.path==='planning'?workbenchReturn(route?.query):undefined)
const filterId=`cutting-orders-${useId()}`
const editorId = (name: string, row?: number) => `${filterId}-editor-${name}${row === undefined ? '' : `-${row}`}`
const linkedInventory=computed(()=>props.workspace.path==='materials'?readInventoryOrderView(route?.query):undefined)
const stockHome=computed(()=>stockInventoryLocation(readStockFilters(route?.query)))
const stockPreview=ref<{key:string;day:string}>()
const stockSummary=ref<InstanceType<typeof CuttingStockSummary>>()
const orderStock=ref<InstanceType<typeof CuttingOrderStockList>>()
const stockOrderList=computed(()=>{
  const target=linkedInventory.value
  if(target?.material)return stockInventoryLocation(readStockFilters(route?.query),target.material,readOrderStockFilters(route?.query,target.day??businessDay()))
})
const stockReturn=computed(()=>stockOrderList.value&&route?.query&&readCuttingLocation(route.query)?.kind==='issue'?stockOrderList.value:undefined)
const materialsView=ref(stockReturn.value?'usage':linkedInventory.value&&!linkedInventory.value.material?'orders':'inventory')
const stockMaterial=computed(()=>linkedInventory.value?.material??stockPreview.value?.key)
const stockDay=computed(()=>linkedInventory.value?.material?linkedInventory.value.day??businessDay():stockPreview.value?.day)
watch([linkedInventory,()=>!!stockReturn.value],([orders,issue],[previous])=>{
  if(orders||previous)materialsView.value=issue?'usage':orders&&!orders.material?'orders':'inventory'
})
function changeMaterialsView(view:string){
  if(view===materialsView.value)return
  if(view==='inventory'&&linkedInventory.value&&router){navigateStockLocation(router,()=>stockHome.value);return}
  if(view==='orders'&&router){
    const ledger=()=>({...stockHome.value,query:{...stockHome.value.query,view:'orders'}})
    if(router.resolve(ledger()).fullPath!==route?.fullPath){navigateStockLocation(router,ledger);return}
  }
  materialsView.value=view
}
const manualLocation=ref<CuttingLocation>()
const previousMaterialsView=ref<string>()
const appliedQuery=ref(''),appliedStatus=ref(''),appliedPlanStatus=ref(''),summaryRefresh=ref(0)
const materialTabs=[{id:'inventory',label:'库存台账'},{id:'orders',label:'订单领用汇总'},{id:'movements',label:'收发记录'},{id:'requests',label:'领料申请'},{id:'usage',label:'耗用与余料'},{id:'eta',label:'采购交期'}]
async function openMaterial(lineId:string,issueId:string){
  if(!discard())return
  const ticket=++generation;loading.value=true;error.value=''
  try{const row=await ordersApi.read(lineId);if(alive&&ticket===generation){
    selected.value=row;action.value=null;history.value=[];historyTotal.value=0;historyGeneration++;searchGeneration++
    previousMaterialsView.value=materialsView.value;detailOpen.value=true;manualLocation.value={lineId,...(issueId?{kind:'issue' as const,id:issueId}:{})};materialsView.value='usage'
  }}
  catch(e){if(alive&&ticket===generation)error.value=errorMessage(e)}
  finally{if(alive&&ticket===generation)loading.value=false}
}
const materialEditor = ref<InstanceType<typeof CuttingMaterialRequests>>()
const scheduleImporter = ref<InstanceType<typeof CuttingScheduleImport>>()
const usageEditor = ref<InstanceType<typeof CuttingMaterialUsage>>()
const materialEditing=ref(false),usageEditing=ref(false)
const access = ref<Access | null>(null), loading = ref(true), saving = ref(false), needsLogin = ref(false)
const error = ref(''), notice = ref(''), query = ref(''), page = ref(1), total = ref(0)
const readFailureStatus=ref<number>()
const statusFilter = ref('')
const planStatusFilter = ref('')
const planStatusLabels: Record<string,string> = { unplanned:'未排',partial:'部分排期',published:'已发布',pending_actual:'待实际核定',review:'待复核' }
const scheduleBucket=computed(()=>props.workspace.path==='planning'?readScheduleBucket(route?.query)?.bucket:undefined)
const scheduleKeyword=computed(()=>readScheduleKeyword(route?.query))
const returnedSearch=ref<{path:string;keyword:string}>()
const planningReturnKeyword=computed(()=>returnedSearch.value?.path===route?.fullPath?returnedSearch.value?.keyword:undefined)
const scopeTitle=computed(()=>scheduleBucket.value?(`${scheduleBuckets[scheduleBucket.value]}${scheduleBucket.value==='all'?'':'订单'}明细`):'')
const ledgerTitle=computed(()=>props.workspace.path==='materials'?(materialsView.value==='eta'?'采购交期':'选择领用订单'):scopeTitle.value||'订单总台账')
const ledgerPanel=ref<InstanceType<typeof SectionPanel>>()
const orderPanel=ref<InstanceType<typeof SectionPanel>>()
let readFocus:ReturnType<typeof trackReadFocus>
let stopReturnFocus:ReturnType<typeof watchScheduleReturnFocus>|undefined
const withoutFilters=computed(()=>({path:`${CUTTING_BASE}/planning`,query:{factory:CUTTING_FACTORY,day:cuttingQueryDay(route?.query.day)}}))
const withoutScheduleScope=computed(()=>({...withoutFilters.value,query:{...withoutFilters.value.query,
  schedule_q:appliedQuery.value||undefined,schedule_status:appliedStatus.value||undefined,schedule_plan_status:appliedPlanStatus.value||undefined}}))
const rows = ref<CuttingOrder[]>([]), selected = ref<CuttingOrder | null>(null)
const action = ref<OrderAction | null>(null), reason = ref(''), targetSets = ref<number | ''>(''), quantityBasis = ref('')
const bomMatchBasis = ref('')
const manualBom = ref<MasterRecord | null>(null), bomQuery = ref(''), bomRows = ref<MasterRecord[]>([])
const suggestion = ref<MasterRecord | null>(null)
const manualSearch = ref(false)
const searching = ref(false)
const chosenBom = computed(() => manualBom.value ?? suggestion.value)
const sourceOrder = computed(() => data.value?.order ?? selected.value?.snapshot ?? {})
const suggestedSets = computed(() => orderSets(sourceOrder.value))
const sameSets = computed(() => suggestedSets.value !== null && targetSets.value === suggestedSets.value)
const match = computed(() => chosenBom.value ? matchEvidence(sourceOrder.value, chosenBom.value) : '')
const needsMapping = computed(() => chosenBom.value && !match.value &&
  ((chosenBom.value.data as BomData).item_no !== sourceOrder.value.product_no || chosenBom.value.code.startsWith('KD-')))
const adjustBasis = ref(false)
const needsBasis = computed(() => !sameSets.value || adjustBasis.value || !!data.value?.bom)
const orderHandling = useOrderReadiness(() => rows.value, () => !!access.value?.permissions.includes('plan_write'))
const planMode = computed(() => action.value === 'plan' || action.value === 'plan-publish')
const plannedSets = computed(() => planTasks.value.reduce((sum,t) => sum + t.days.reduce((n,d) => n + (d.day ? Number(d.sets || 0) : 0),0),0))
const detailOpen = ref(false)
const focusedView = ref<'progress' | 'published'>()
const formId = editorId('order-form')
const detailHeading = computed(() => {
  if (focusedView.value === 'progress') return '领料进度'
  if (focusedView.value === 'published') return '已发布排期'
  if (action.value === 'plan') return '安排排期'
  if (action.value === 'plan-publish') return '核对发布计划'
  if (props.workspace.path === 'planning') return '订单详情'
  return materialTabs.find(tab => tab.id === materialsView.value)?.label ?? '物料详情'
})
type LedgerAction = {
  label: string
  kind: OrderAction | 'request' | 'progress' | 'published' | 'usage'
}
function nextAction(row: CuttingOrder, ready: boolean): LedgerAction | undefined {
  const order = row.current?.data
  const planning = props.workspace.path === 'planning'
  const workflow = row.workflow_status
  if (!planning && !requestTab.value && materialsView.value !== 'eta') {
    if (materialsView.value === 'usage' && order && access.value?.usage_schema_ready)
      return { kind: 'usage', label: '核对耗用' }
    return
  }
  if (row.needs_receipt) {
    if (planning && can('order_receive')) return { kind: 'receive', label: row.snapshot.status === 'cancelled'
      ? '签收取消通知' : row.current ? '确认变更' : '签收订单' }
    return
  }
  if (!order || workflow === 'awaiting_receipt' || workflow === 'cancelled_receipt') return
  if (order.purchase_reconciliation_required || workflow === 'reconciliation') {
    if (order.purchase_reconciliation_required && can('requisition_reconcile'))
      return { kind: 'reconcile', label: '核对旧需求' }
    return
  }
  if (row.snapshot.status !== 'active' || workflow === 'cancelled') return

  if (requestTab.value) {
    if (row.stock_check?.has_material_activity) return { kind: 'progress', label: '查看领料进度' }
    if (requestView.value && eligible(row)) return { kind: 'request', label: '申请领料' }
    return
  }
  const canReply = can('eta_write') && order.requisition?.lines.some(line => line.purchase_mode !== 'no_purchase')
  if (!planning || workflow === 'awaiting_reply' || workflow === 'partial_reply') {
    if (canReply) return { kind: 'eta', label: '回复交期' }
    return
  }
  if (!order.bom || workflow === 'awaiting_bom') {
    if (can('bom_write') && !order.requisition) return { kind: 'bom', label: '关联 BOM' }
    return
  }

  const { draft, published } = order.planning ?? {}
  const summary = row.planning_summary
  if (draft && can('plan_write')) return { kind: 'plan', label: summary?.draft_stale ? '复核草稿' : '继续编制' }
  if (draft?.tasks.some(task => task.days.length) && can('plan_publish') && !summary?.draft_stale)
    return { kind: 'plan-publish', label: '核对发布' }
  if (published && published.publication_kind !== 'task_only') {
    if (summary?.published_stale && can('plan_write')) return { kind: 'plan', label: '复核排期' }
    return { kind: 'published', label: '查看排期' }
  }
  if (ready || order.requisition || workflow === 'no_purchase' || workflow === 'complete_reply') {
    if (can('plan_write')) return { kind: 'plan', label: '安排排期' }
    return
  }
  if (row.stock_check?.has_material_activity) return { kind: 'progress', label: '查看领料进度' }
  if (row.stock_check?.state === 'short' && can('requisition_submit'))
    return { kind: 'requisition', label: '确认采购缺口' }
  if (can('material_request') && eligible(row)) return { kind: 'request', label: '申请领料' }
}

function performAction(row: CuttingOrder, next: LedgerAction) {
  if (blocked.value) return
  if (next.kind === 'request') {
    if (can('material_request') && eligible(row)) directEditor.value?.open([row])
    return
  }
  if (!select(row)) return
  if (next.kind === 'progress' || next.kind === 'published') {
    focusedView.value = next.kind
    return
  }
  if (next.kind !== 'usage') edit(next.kind, next.kind === 'requisition')
}
function chooseVersion(record: MasterRecord) {
  searchGeneration++
  manualBom.value = record
  bomMatchBasis.value = ''
  manualSearch.value = false
}
function switchBom() {
  manualSearch.value = true
  manualBom.value = null
  suggestion.value = null
  bomMatchBasis.value = ''
  void nextTick(() => document.getElementById(editorId('bom_query'))?.focus())
}
const bomPage = ref(1), bomTotal = ref(0), versionPage = ref(1), versionTotal = ref(0), versionId = ref(''), versions = ref<MasterRecord[]>([])
const demands = ref<DemandInput[]>([]), batches = ref<EtaBatch[]>([])
const batchKeys = new WeakMap<EtaBatch, number>()
let nextBatchKey = 0
function batchKey(batch: EtaBatch) {
  let key = batchKeys.get(batch)
  if (key === undefined) { key = nextBatchKey++; batchKeys.set(batch, key) }
  return key
}
const disposition = ref<'' | 'not_ordered' | 'cancelled_or_reallocated'>(''), evidence = ref(''), allHandled = ref(false)
const reconcileValidationShown = ref(false)
const bomWindow = ref<HTMLDialogElement>()
let bomTrigger: HTMLElement | null = null
watch(() => action.value === 'bom' && !needsLogin.value, async open => {
  if (open) {
    bomTrigger = document.activeElement instanceof HTMLElement ? document.activeElement : null
    await nextTick()
    if (action.value !== 'bom' || needsLogin.value) return
    const dialog = bomWindow.value
    if (dialog && !dialog.open) dialog.showModal?.()
    orderEditor.value?.querySelector('h3')?.focus({preventScroll:true})
  } else {
    bomWindow.value?.close?.()
    const line = selected.value?.line_id
    const source = bomTrigger
    await nextTick()
    if (!alive || action.value || !line) return
    const back = source?.isConnected && source !== document.body ? source : document.getElementById(editorId('view-' + line))
    back?.focus({preventScroll:true})
  }
})
const orderEditor = ref<HTMLFormElement>()
const history = ref<OrderRevision[]>([]), historyPage = ref(1), historyTotal = ref(0)
const pending = ref<{ id: string; action: OrderAction; body: OrderCommand } | null>(null), uncertain = ref(false)
const receiptSnapshot = ref('')
const planTasks = ref<PlanTaskInput[]>([])
const removedTaskReasons = ref<Record<string,string>>({})
const baseline = ref('')
const snapshot = () => JSON.stringify([reason.value, targetSets.value, quantityBasis.value, bomMatchBasis.value, manualBom.value, adjustBasis.value, demands.value, batches.value, disposition.value, evidence.value, allHandled.value, planTasks.value,removedTaskReasons.value])
const dirty = computed(() => !!action.value && snapshot() !== baseline.value)
const available = computed(() => access.value?.enabled && access.value?.orders_schema_ready)
const data = computed(() => selected.value?.current?.data)
const unlinkCount = computed(() => {
  const draftLinks = new Map<string, number>()
  const key = (batch: EtaBatch) => JSON.stringify([batch.row, batch.purchase_reference.trim(), batch.supplier.trim(), batch.purchase_source?.id])
  for (const batch of batches.value) {
    if (!batch.purchase_source) continue
    const identity = key(batch)
    draftLinks.set(identity, (draftLinks.get(identity) ?? 0) + 1)
  }
  let removed = 0
  for (const batch of data.value?.batches ?? []) {
    if (!batch.purchase_source) continue
    const identity = key(batch)
    const available = draftLinks.get(identity) ?? 0
    if (available) draftLinks.set(identity, available - 1)
    else removed++
  }
  return removed
})
const unlinkMessage = computed(() => `本次保存会解除 ${unlinkCount.value} 条原采购明细关联。历史版本仍可查询。`)
const hasPurchaseEvidence = computed(() => {
  const original = selected.value?.pending_purchase
  return original?.has_purchase_evidence ?? !!original?.batches.length
})
const receiveLabel = computed(() => selected.value?.current ? '确认订单变更' : '签收订单版本')
const publishedPlan = computed(() => data.value?.planning?.published)
const singlePublishedTask = computed(() => publishedPlan.value?.tasks.length === 1 ? publishedPlan.value.tasks[0] : undefined)
const adjustingPlan = computed(() => (action.value === 'plan' || action.value === 'plan-publish') && !!data.value?.planning?.published)
const stockCheck = computed(() => selected.value?.stock_check)
const enough = computed(() => stockCheck.value?.state === 'ready')
const confirmGap = ref(false)
const publishLabel = '发布生产预排'
const requirements = computed(() => (data.value?.bom?.data as BomData | undefined)?.requirements ?? [])
const writable = computed(() => selected.value && !selected.value.needs_receipt && selected.value.snapshot.status === 'active')
const can = (permission: string) => access.value?.permissions.includes(permission) ?? false
const labels: Record<OrderAction, string> = { receive: '签收订单版本', bom: '工程关联 BOM', requisition: '人工核定用料', eta: '采购回复分批交期', withdraw: '工程申请撤回／修订', reconcile: '采购核对旧需求', plan: '编制任务与日计划', 'plan-publish': '发布生产预排' }
const planningStatusLabels = {
  pending_confirmation: '待确认',
  pending_engineering: '未建采购需求',
  pending_procurement: '待采购处理',
  procurement_ready: '已回复／无需采购',
  cancelled: statusLabels.cancelled,
}
function knownFilter(value:unknown,options:Record<string,string>){
  return typeof value==='string'&&Object.hasOwn(options,value)?value:''
}
watch([scheduleBucket,scheduleKeyword,()=>route?.query.schedule_status,()=>route?.query.schedule_plan_status],([_bucket,keyword,status,planStatus])=>{
  if(props.workspace.path!=='planning')return
  query.value=appliedQuery.value=keyword
  statusFilter.value=appliedStatus.value=knownFilter(status,planningStatusLabels)
  planStatusFilter.value=appliedPlanStatus.value=knownFilter(planStatus,planStatusLabels)
  page.value=1
},{immediate:true,flush:'sync'})
let alive = true, generation = 0, searchGeneration = 0, historyGeneration = 0
const directEditor=ref<InstanceType<typeof CuttingDirectRequests>>()
const auth=getActivePinia()?useAuthStore():undefined
const requestOwner=computed(()=>{
  const user=auth?.currentUser
  return user?JSON.stringify(['huakang-c',user.id,user.identity?.employment_epoch,user.identity?.primary_assignment?.id]):''
})
const requestTab=computed(()=>props.workspace.path==='materials'&&materialsView.value==='requests')
const requestView=computed(()=>requestTab.value&&can('material_request'))
const pickIds=ref<string[]>([])
const candidates=computed(()=>rows.value.filter(eligible))
const picked=computed(()=>candidates.value.filter(row=>pickIds.value.includes(row.line_id)))
const blocked=computed(()=>loading.value||saving.value||!!pending.value||!!action.value||usageEditing.value||materialEditing.value)
watch([rows,materialsView],()=>{pickIds.value=[]})
async function submitted(result:DirectResult){
  notice.value='已向布料仓提交 '+result.groups.length+' 种物料，共 '+result.ids.length+' 条订单明细。可点「查看领料进度」跟进实发和签收。'
  pickIds.value=[]
  await load(page.value,false,!!location.value)
}
function discard() {
  if (directEditor.value && !directEditor.value.discard()) return false
  if (scheduleImporter.value && !scheduleImporter.value.discard()) return false
  if (usageEditor.value && !usageEditor.value.discard()) return false
  if (materialEditor.value && !materialEditor.value.discard()) return false
  if (saving.value || pending.value) { error.value = '保存结果尚未确认，请先重试原操作。'; return false }
  return !dirty.value || window.confirm('有尚未保存的内容，离开将放弃这些内容。确定继续？')
}
onBeforeRouteLeave(discard)
const location = useCuttingLocation(discard, () => { if (!props.preview) void load(1, true, true) }, undefined,
  props.workspace.path==='materials'?()=>JSON.stringify(route?readCuttingLocation(route.query):undefined):undefined)
const readinessDay=computed(()=>props.workspace.path==='planning'&&route?.query.plan_action==='readiness'&&!location.value?.kind
  ?location.value?.day:undefined)
function beforeUnload(e: BeforeUnloadEvent) { if (dirty.value || pending.value || saving.value) { e.preventDefault(); e.returnValue = '' } }
onMounted(() => {
  if(router&&props.workspace.path==='planning')stopReturnFocus=watchScheduleReturnFocus(router)
  window.addEventListener('beforeunload', beforeUnload)
  if (props.preview) {
    access.value=props.preview.rights
    loading.value=false
    rows.value=[props.preview.order]
    select(props.preview.order)
    if (props.preview.reviewPlan && writable.value && data.value?.bom && !data.value.purchase_reconciliation_required && can('plan_write')) edit('plan')
    else if (props.preview.reviewPlan && writable.value && data.value && !data.value.bom && !data.value.requisition && can('bom_write')) edit('bom')
    return
  }
  void load(1, false, true)
})
onBeforeUnmount(() => { alive = false; generation++; readFocus?.cancel(); stopReturnFocus?.(); searchGeneration++; historyGeneration++; window.removeEventListener('beforeunload', beforeUnload) })
watch(bomQuery, () => { searchGeneration++; bomRows.value = []; versions.value = []; versionId.value = '' }, { flush: 'sync' })

async function load(nextPage = page.value, navigation = false, followLocation = false, apply = false, actionFocus?:ReturnType<typeof trackReadFocus>) {
  if (!navigation && !discard()) return
  readFocus?.cancel()
  const target=followLocation?location.value:undefined
  const focusOrder=Boolean(target&&readinessDay.value)
  const back=followLocation&&router&&route&&props.workspace.path==='planning'?takeScheduleReturnFocus(router,route.fullPath):undefined
  const focus=readFocus=actionFocus??(followLocation&&props.workspace.path==='planning'&&router&&route?takeScheduleHeadingFocus(router,route.fullPath):undefined)
    ??(focusOrder?trackFocus():undefined)
  let focusResult=false
  if(apply){appliedQuery.value=query.value;appliedStatus.value=statusFilter.value;appliedPlanStatus.value=planStatusFilter.value;nextPage=1}
  summaryRefresh.value++
  const request = ++generation
  manualLocation.value=undefined
  focusedView.value=undefined
  detailOpen.value=false
  previousMaterialsView.value=undefined
  selected.value = null; action.value = null; history.value = []; rows.value = []; historyGeneration++; searchGeneration++
  loading.value = true; error.value = ''; readFailureStatus.value=undefined
  try {
    const rights = await cuttingApi.access()
    if (!alive || request !== generation) return
    access.value = rights
    if (!available.value) return
    if (target) {
      const order = await ordersApi.read(target.lineId)
      if (!alive || request !== generation) return
      rows.value = [order]; total.value = 1; page.value = 1; selected.value = order
      focusResult=focusOrder&&order.line_id===target.lineId
      if(props.workspace.path==='materials')materialsView.value=target.kind==='usage'||target.kind==='issue'?'usage':'requests'
      return
    }
    const filters = [nextPage, appliedQuery.value, appliedStatus.value, appliedPlanStatus.value] as const
    const result = scheduleBucket.value
      ? await ordersApi.list(...filters, false, scheduleBucket.value)
      : await ordersApi.list(...filters)
    if (!alive || request !== generation) return
    rows.value = result.data; total.value = result.total; page.value = nextPage
    focusResult=true
    if(props.workspace.path==='planning'&&route){
      returnedSearch.value={path:route.fullPath,keyword:filters[1]}
      emit('planning-query-applied',filters[1])
    }
  } catch (e) { if (alive && request === generation) { error.value = errorMessage(e); readFailureStatus.value=(e as {response?:{status?:number}}).response?.status; access.value = null } }
  finally {
    if (alive && request === generation) loading.value = false
    if(back){
      await nextTick()
      if(back.focus.finish()&&focusResult&&alive&&request===generation){
        document.querySelector<HTMLAnchorElement>('[data-schedule-bucket="'+back.bucket+'"]')?.focus()
      }
    }
    if(focus){
      if(focusResult)await nextTick()
      if(focus.finish()&&focusResult&&alive&&request===generation){
        if(focusOrder){
          const heading=orderPanel.value?.focusTitle({preventScroll:true})
          heading?.scrollIntoView?.({block:'center',inline:'nearest',behavior:'instant'})
        }else ledgerPanel.value?.focusTitle()
      }
    }
  }
}
async function navigateToClearedLedger(target:RouteLocationRaw,event:MouseEvent){
  if(!router)return
  const path=router.resolve(target).fullPath
  const cancelFocus=requestScheduleHeadingFocus(router,path,event)
  try{
    const failure=await router.push(target)
    if(failure||router.currentRoute.value.fullPath!==path)cancelFocus?.()
  }catch(error){cancelFocus?.();throw error}
}
function selectScheduleGroup(event:MouseEvent,bucket:ScheduleBucket){
  const target={...withoutScheduleScope.value,query:{...withoutScheduleScope.value.query,schedule_bucket:bucket}}
  if(router?.resolve(target).fullPath===route?.fullPath){ledgerPanel.value?.focusTitle();return}
  void navigateToClearedLedger(target,event)
}
function clearPlanningRange(event:MouseEvent){
  if(!router||event.defaultPrevented||event.button!==0||event.ctrlKey||event.metaKey||event.altKey||event.shiftKey)return
  event.preventDefault()
  void navigateToClearedLedger(withoutScheduleScope.value,event)
}
function clearAllPlanningFilters(event:MouseEvent){
  if(router&&(scheduleBucket.value||scheduleKeyword.value||route?.query.schedule_status||route?.query.schedule_plan_status)){
    void navigateToClearedLedger(withoutFilters.value,event)
  }else if(discard()){
    query.value=statusFilter.value=planStatusFilter.value=''
    void load(1,true,false,true,trackReadFocus(event))
  }
}
function openStockIssue(lineId:string,issueId:string,material:string,filters:ReturnType<typeof readOrderStockFilters>){
  if(!router){void openMaterial(lineId,issueId);return}
  navigateStockLocation(router,current=>{
    const list=stockInventoryLocation(readStockFilters(current),material,filters)
    return {...list,query:{...list.query,line_id:lineId,focus_kind:'issue',focus_id:issueId}}
  })
}
function returnToOrder() {
  if (!selected.value || !discard()) return
  const button=document.getElementById(editorId('view-' + selected.value.line_id))
  if (props.preview) emit('dismiss')
  if (previousMaterialsView.value) {
    materialsView.value=previousMaterialsView.value
    previousMaterialsView.value=undefined
  }
  const source = detailTrigger
  detailTrigger = undefined
  action.value=null
  historyGeneration++
  searchGeneration++
  focusedView.value=undefined
  detailOpen.value=false
  selected.value=null
  manualLocation.value=undefined
  error.value=''
  void nextTick(() => {
    if (!alive || selected.value) return
    const target = source?.isConnected ? source : button
    if (target?.isConnected) target.focus({ preventScroll:true })
    else ledgerPanel.value?.focusTitle({preventScroll:true})
  })
}
function select(row: CuttingOrder) {
  if (!discard()) return
  detailTrigger = document.activeElement instanceof HTMLElement && document.activeElement.closest('.order-ledger-table')
    ? document.activeElement : undefined
  focusedView.value = undefined
  detailOpen.value = true
  selected.value = row; action.value = null; history.value = []; historyTotal.value = 0; historyGeneration++; searchGeneration++
  notice.value = ''; error.value = ''
  if (requestTab.value && row.current) {
    void nextTick(() => {
      if (alive && requestTab.value && selected.value?.line_id === row.line_id) materialEditor.value?.focusDetails()
    })
    return true
  }
  if (props.workspace.path !== 'planning' && !requestTab.value) return true
  void nextTick(() => {
    if (!alive || focusedView.value || action.value || selected.value?.line_id !== row.line_id) return
    const heading = orderPanel.value?.focusTitle({ preventScroll: true })
  })
  return true
}
let detailTrigger: HTMLElement | undefined
function edit(next: OrderAction, gap = false) {
  if (!discard()) return
  const previousFocus = document.activeElement
  const lineId = selected.value?.line_id
  if (next === 'plan' || next === 'plan-publish') detailOpen.value=true
  error.value = ''
  confirmGap.value = next === 'requisition' && gap && stockCheck.value?.state === 'short'
  searchGeneration++; action.value = next; reason.value = ''; manualBom.value = null; suggestion.value = null; manualSearch.value = false; adjustBasis.value = false; versionId.value = ''; bomQuery.value = ''; bomRows.value = []; versions.value = []
  removedTaskReasons.value = {}
  if ((next === 'plan-publish' || next === 'plan') && data.value?.planning?.published) reason.value = data.value.planning.draft?.adjustment_reason ?? ''
  targetSets.value = data.value?.target_sets ?? suggestedSets.value ?? ''
  quantityBasis.value = data.value?.quantity_basis ?? ''
  bomMatchBasis.value = ''
  if (next === 'bom') {
    const sku = String(sourceOrder.value.product_no ?? '').trim()
    // Search the family as well as the suffix since Kingdee uses both "/" and "-".
    bomQuery.value = (sku.match(/^([A-Za-z0-9]{3,})-[^-]+$/)?.[1] ?? sku).slice(0, 80)
    manualSearch.value = !!data.value?.bom
    void searchBoms(1, !data.value?.bom)
  }
  demands.value = requirements.value.map((_, row) => ({ row, quantity: '', purchase_mode: 'purchase', no_purchase_reason: '' }))
  disposition.value = ''; evidence.value = ''; allHandled.value = false; reconcileValidationShown.value = false
  batches.value = structuredClone(data.value?.batches ? JSON.parse(JSON.stringify(data.value.batches)) : [])
  receiptSnapshot.value = ''
  const first = data.value?.unplanned_task
  const started = first && first.dispatch_id === data.value?.dispatch_id && first.bom_id === data.value?.bom?.id
    && first.bom_version === data.value?.bom?.version && first.target_sets === data.value?.target_sets
  planTasks.value = (data.value?.planning?.draft ?? data.value?.planning?.published)?.tasks.map(taskInput)
    ?? (started ? [taskInput(first)] : [])
  if (next==='plan' && started && !planTasks.value.some(t=>t.task_id===first.task_id)) {
    const same = planTasks.value.filter(t=>t.resource_id===first.resource_id)
    if(same.length===1) same[0]!.task_id=first.task_id
  }
  if (next === 'plan' && (data.value?.planning?.draft ? selected.value?.planning_summary?.draft_stale : selected.value?.planning_summary?.published_stale)) {
    // Revalidate estimates against the latest BOM; never carry an old row-index mapping into a new BOM silently.
    for (const task of planTasks.value) {
      task.materials = requirements.value.flatMap((r, row) => r.required_for_cutting ? [{ row, expected_date: null }] : [])
      task.date_basis = 'estimated'; task.actual_prerequisite_date = null; task.actual_prerequisite_reference = ''; task.actual_issue_date = null; task.actual_issue_reference = ''; task.material_receipt_ids = []; task.readiness_basis = ''; task.prerequisite_date = null; task.prerequisite_basis = ''
    }
    notice.value = '旧计划依据已变更：保留任务和日计划，预计物料及前置条件须重新核对填写，签收记录自动刷新。'
  }
  baseline.value = snapshot()
  void nextTick(() => {
    if (!alive || action.value !== next || selected.value?.line_id !== lineId ||
        (document.activeElement !== previousFocus && document.activeElement !== document.body)) return
    const editor = orderEditor.value
    const firstField = editor?.querySelector<HTMLElement>('input:not([type="hidden"]):not(:disabled), select:not(:disabled), textarea:not(:disabled)')
    if (next !== 'bom') (planMode.value ? editor?.querySelector('h3') : firstField ?? editor?.querySelector('h3'))?.focus({preventScroll:planMode.value})
    if (planMode.value) editor?.closest('.cut-detail-body')?.scrollTo?.(0,0)
  })
}
function cancel() {
  if (!discard() || !action.value) return
  const closingBom = action.value === 'bom'
  const trigger = editorId(`open-${action.value}`)
  const lineId = selected.value?.line_id
  const previousFocus = document.activeElement
  action.value = null; searchGeneration++
  if (closingBom) return
  void nextTick(() => {
    if (alive && !action.value && selected.value?.line_id === lineId &&
        (document.activeElement === previousFocus || document.activeElement === document.body)) {
      document.getElementById(trigger)?.focus()
    }
  })
}
async function searchBoms(nextPage = 1, recommend = false) {
  const request = ++searchGeneration
  bomRows.value = []; versions.value = []; versionId.value = ''; bomTotal.value = 0
  searching.value = true
  error.value = ''
  try {
    const result = await cuttingApi.list('bom', nextPage, bomQuery.value)
    if (!alive || request !== searchGeneration || action.value !== 'bom') return
    bomRows.value = result.data; bomPage.value = nextPage; bomTotal.value = result.total
    if (recommend) suggestion.value = recommendBom(sourceOrder.value, result.data, result.total)
  } catch (e) {
    if (alive && request === searchGeneration) error.value = errorMessage(e)
  } finally {
    if (alive && request === searchGeneration) {
      searching.value = false
      manualSearch.value = !chosenBom.value
    }
  }
}
async function loadVersions(id: string, nextPage = 1) {
  const request = ++searchGeneration
  versions.value = []
  try {
    const result = await cuttingApi.versions(id, nextPage)
    if (!alive || request !== searchGeneration || action.value !== 'bom') return
    versions.value = result.data.filter(r => r.status === 'published'); versionId.value = id
    versionPage.value = nextPage; versionTotal.value = result.total
  } catch (e) { if (alive && request === searchGeneration) error.value = errorMessage(e) }
}
async function loadHistory(nextPage = 1) {
  if (!selected.value) return
  const id = selected.value.line_id, request = ++historyGeneration
  try {
    const result = await ordersApi.history(id, nextPage)
    if (!alive || request !== historyGeneration || selected.value?.line_id !== id) return
    history.value = result.data; historyPage.value = nextPage; historyTotal.value = result.total
  } catch (e) { if (alive && request === historyGeneration) error.value = errorMessage(e) }
}
function makeCommand(): OrderCommand | null {
  const common: Command = { factory_id: CUTTING_FACTORY, operation_id: crypto.randomUUID(), expected_version: selected.value?.current?.version ?? 0, reason: reason.value }
  const tasks = action.value === 'plan' ? planTasks.value : data.value?.planning?.draft?.tasks ?? []
  if (enough.value && (action.value === 'plan' || action.value === 'plan-publish') &&
      (!tasks.some(t => t.days.length) || tasks.some(t => t.days.length && t.date_basis === 'estimated'))) {
    Object.assign(common, { stock_check: stockCheck.value!.token })
  }
  if (action.value === 'plan') {
    if (!receiptSnapshot.value) { error.value = '请先完成物料核算，再确认保存。'; return null }
    const inputs = planTasks.value.map(task => ({ ...task, actual_issue_date:null, actual_issue_reference:'',
      material_receipt_ids:[], readiness_basis:'' }))
    return { ...common, receipt_snapshot:receiptSnapshot.value, tasks: JSON.parse(JSON.stringify(inputs)), removed_task_reasons: {...removedTaskReasons.value} }
  }
  if (action.value === 'plan-publish' && data.value?.planning?.draft) return { ...common, draft_version: data.value.planning.draft.version }
  if (action.value === 'receive') return { ...common, dispatch_id: selected.value!.dispatch_id }
  if (action.value === 'bom' && chosenBom.value) {
    const bom = chosenBom.value
    const sets = Number(targetSets.value)
    const basis = needsBasis.value ? quantityBasis.value.trim() : `工程确认原单 ${sourceOrder.value.quantity} 按套计，1:1 核定 ${sets} 套`
    const mapping = needsMapping.value ? bomMatchBasis.value.trim() : match.value
    if (!Number.isSafeInteger(sets) || sets < 1 || sets > 1e9 || !basis || (needsMapping.value && !mapping) || (data.value?.bom && !reason.value.trim())) {
      error.value = '请核对目标套数并补齐所需依据。'
      return null
    }
    return { ...common, bom_id: bom.id, bom_version: bom.version, target_sets: sets,
      quantity_basis: basis, bom_match_basis: mapping,
      reason: data.value?.bom ? reason.value.trim() : `工程确认关联 ${bom.code} V${bom.version}，目标 ${sets} 套` }
  }
  if (action.value === 'requisition' && confirmGap.value) {
    const check = stockCheck.value
    if (!check || check.state !== 'short' || !check.token) return null
    return { ...common, stock_check: check.token, reason: '工程核对本单库存覆盖量，按缺口提交采购需求',
      lines: check.lines.map((line): DemandInput => line.gap === '0'
        ? { row: line.row, quantity: '0', purchase_mode: 'no_purchase', no_purchase_reason: '本单用量已覆盖' }
        : { row: line.row, quantity: line.gap!, purchase_mode: 'purchase', no_purchase_reason: '' }) }
  }
  if (action.value === 'requisition') return { ...common, lines: JSON.parse(JSON.stringify(demands.value)) }
  if (action.value === 'eta' && data.value?.requisition) return {
    ...common, requisition_version: data.value.requisition.version,
    batches: batches.value.map(({purchase_source, ...batch}) => purchase_source
      ? { ...batch, purchase_source: { id: purchase_source.id, revision: purchase_source.revision } } : batch),
  }
  if (action.value === 'withdraw' && data.value?.requisition) return { ...common, requisition_version: data.value.requisition.version }
  if (action.value === 'reconcile' && selected.value?.pending_purchase?.requisition) {
    if (!disposition.value || (hasPurchaseEvidence.value && disposition.value === 'not_ordered')) {
      error.value = '请选择适用的旧采购处理结果。'
      return null
    }
    return { ...common, requisition_version: selected.value.pending_purchase.requisition.version, disposition: disposition.value, evidence: evidence.value, all_handled: allHandled.value }
  }
  error.value = '请明确选择一个已发布 BOM 版本。'; return null
}
function submitOrder(event: Event) {
  const review = (event as SubmitEvent).submitter?.getAttribute('value') === 'review'
  void save(review)
}
async function save(review = false) {
  if (saving.value) return
  if (action.value === 'reconcile') reconcileValidationShown.value = true
  if (!pending.value) {
    if (!selected.value || !action.value) return
    if (action.value === 'eta' && unlinkCount.value && !window.confirm(`${unlinkMessage.value} 是否继续保存？`)) return
    const body = makeCommand(); if (!body) return
    pending.value = { id: selected.value.line_id, action: action.value, body }; uncertain.value = false
  }
  saving.value = true; error.value = ''
  try {
    const submittedAction = pending.value.action
    const result = await ordersApi.command(pending.value.id, pending.value.action, pending.value.body)
    if (!alive) return
    selected.value = result; rows.value = rows.value.map(r => r.line_id === result.line_id ? result : r)
    pending.value = null; uncertain.value = false; needsLogin.value = false; action.value = null
    history.value = []; historyGeneration++; notice.value = '已保存，版本及操作依据已留存。'
    summaryRefresh.value++
    if (props.preview) emit('changed')
    if (submittedAction === 'plan') {
      notice.value = '排期草稿已保存，尚未发布。'
      if (review === true && can('plan_publish') && !result.planning_summary?.draft_stale &&
          result.current?.data.planning?.draft?.tasks.some(task => task.days.length)) {
        saving.value = false
        edit('plan-publish')
        return
      }
    } else if (submittedAction === 'plan-publish') notice.value = '计划已发布。'
    if (!props.preview && (appliedStatus.value || appliedPlanStatus.value || scheduleBucket.value)) {
      saving.value = false
      await load()
    }
  } catch (e) {
    if (!alive) return
    const status = (e as { response?: { status?: number } }).response?.status
    error.value = errorMessage(e)
    if (status === 401) needsLogin.value = true
    else if (status && status >= 400 && status < 500) needsLogin.value = false
    if (!status || status >= 500 || status === 408) uncertain.value = true
    // A definitive 401 also keeps a retry entry: business forms are hidden until login.
    if (!uncertain.value && status && status >= 400 && status < 500 && status !== 408 && status !== 401) pending.value = null
  } finally { saving.value = false }
}
async function recover() {
  if (!pending.value || saving.value) return
  saving.value = true; error.value = ''
  try {
    const result = await ordersApi.recover(pending.value.id, pending.value.action, pending.value.body)
    if (!alive) return
    pending.value = null; uncertain.value = false; needsLogin.value = false
    if (result.state === 'committed') {
      action.value = null; saving.value = false
      if (props.preview) { emit('changed');emit('dismiss');return }
      await load()
      notice.value = '已核实原操作成功，已刷新最新订单，请重新选择查看。'
    } else notice.value = '已核实原操作未执行并停止，迟到请求也不会执行。草稿已保留，可修改后重新保存。'
  } catch (e) {
    if (alive) { error.value = errorMessage(e); if ((e as { response?: { status?: number } }).response?.status === 401) needsLogin.value = true }
  } finally { saving.value = false }
}
function purchaseModeChanged(row: DemandInput) { row.quantity = row.purchase_mode === 'no_purchase' ? '0' : ''; row.no_purchase_reason = '' }
function addBatch() { const first = data.value?.requisition?.lines.find(r => r.purchase_mode !== 'no_purchase'); if (first) batches.value.push({ row: first.row, quantity: '', expected_date: '', supplier: '', purchase_reference: '' }) }
function materialName(index: number) {
  const r = requirements.value[index]
  return r ? data.value?.bom?.material_references?.[`${r.material_id}:${r.material_version}`]?.name ?? r.material_id : ''
}
const ledgerRows = computed(() => rows.value.map(row => {
  const { status, todo, ready } = orderHandling(row)
  const next = nextAction(row, ready)
  const states = row.planning_summary?.states ?? []
  // A task-only publication has no daily schedule. Don't show the generic
  // 'published / pending actual' hints as two competing next actions.
  const taskOnly = row.current?.data.planning?.published?.publication_kind === 'task_only'
  const progress = states.filter(s => !taskOnly || s === 'unplanned' || s === 'review').map(s => planStatusLabels[s])
  return { row, status, next, note: [...progress, next ? '' : todo].filter(Boolean).join(' · ') }
}))
const selectedHandling = computed(() => selected.value && orderHandling(selected.value))
</script>

<template>
  <section v-if="!available && !preview" class="cutting-page">
    <PageHeader :title="workspace.title">
      <template v-if="returnToTasks" #actions><Button as-child variant="outline"><RouterLink :to="returnToTasks">返回原任务列表</RouterLink></Button></template>
    </PageHeader>
    <p v-if="loading" role="status">正在读取订单并核验裁床接单权限…</p>
    <div v-else-if="error" class="cutting-notice" role="alert">
      <div><p>{{readFailureStatus===401?'登录已失效，请重新登录。':readFailureStatus===403?'当前账号无权读取裁床订单，请联系授权负责人。':'订单读取失败，请重试。'}}</p><p>{{error}}</p>
        <Button type="button" variant="outline" @click="load(1,false,true)">{{readFailureStatus===401||readFailureStatus===403?'重新核验权限':'重新读取订单'}}</Button>
        <a v-if="readFailureStatus===401" href="/login" target="_blank" rel="noopener">重新登录</a>
      </div>
    </div>
    <p v-else-if="access&&!access.enabled" class="cutting-notice">裁床订单模块尚未启用，请联系系统负责人。</p>
    <p v-else class="cutting-notice">裁床订单结构尚未就绪，请先完成显式迁移；当前不读取或录入业务数据。</p>
  </section>
  <section v-else class="cutting-page cutting-review-page orders-page" :class="{'cutting-stock-workspace':workspace.path==='materials'&&materialsView==='inventory'}">
    <template v-if="!preview">
    <CuttingWorkViews v-if="workspace.path==='planning'" active="planning" :planning-keyword="planningReturnKeyword" />
    <p v-if="readinessDay&&selected&&selected.line_id===location?.lineId" class="cutting-notice" role="status">
      订单 {{ selected.snapshot.reference_no }} · 任务业务日期 <time :datetime="readinessDay">{{ readinessDay }}</time>
    </p>
    <CuttingLocationNotice v-else :location="manualLocation??location" :selected-id="selected?.line_id" />
    <PageHeader :title="workspace.title">
      <template v-if="returnToTasks" #actions><Button as-child variant="outline"><RouterLink :to="returnToTasks">返回原任务列表</RouterLink></Button></template>
    </PageHeader>
    <CuttingSubnav v-if="workspace.path==='materials'" :model-value="materialsView" :items="materialTabs" label="物料库存工作视图" @update:model-value="changeMaterialsView" />
    </template>
    <template v-if="!detailOpen || needsLogin">
    <p v-if="error" role="alert">{{ error }}</p><p v-if="notice" role="status">{{ notice }}</p>
    <p v-if="needsLogin" role="alert">登录已失效，请在新标签页重新登录后重试。<a href="/login" target="_blank" rel="noopener">重新登录</a></p>
    <Button variant="outline" v-if="pending" :disabled="saving" @click="save()">{{ saving ? '正在保存…' : '重试原操作' }}</Button>
    <Button variant="outline" v-if="pending" :disabled="saving" @click="recover">核对保存结果／停止未执行操作</Button>
    </template>
    <template v-if="!needsLogin">
      <template v-if="workspace.path==='materials'">
        <CuttingStockLink v-if="materialsView==='usage'&&stockReturn" class="cutting-detail-link cutting-stock-return" :to="stockReturn">← 返回订单库存明细</CuttingStockLink>
        <div v-show="materialsView==='inventory'" class="cutting-stock-split">
          <CuttingStockSummary ref="stockSummary" :active="materialsView==='inventory'" :selected-material="stockMaterial"
            @preview="stockPreview=$event" @reselect="orderStock?.focusTitle()" />
          <CuttingOrderStockList v-if="stockMaterial" ref="orderStock" :active="materialsView==='inventory'"
            :material="stockMaterial" :day="stockDay" :preview="!linkedInventory?.material"
            @open="openStockIssue" @return-to-stock="stockSummary?.focusSearch()" />
          <SectionPanel v-else title="订单余料" class="cutting-content-panel cutting-order-stock-panel">
            <p class="cutting-muted">选择物料后查看对应订单的余料。</p>
          </SectionPanel>
        </div>
        <CuttingInventory v-if="!linkedInventory?.material" v-show="materialsView==='orders'"
          :active="materialsView==='orders'" :linked="linkedInventory" @open="openMaterial" />
      </template>
      <CuttingActivityPage v-if="workspace.path==='materials'&&materialsView==='movements'" embedded initial-source="warehouse" />
      <div v-show="workspace.path!=='materials'||!['inventory','orders','movements'].includes(materialsView)" class="cutting-overview">
      <template v-if="!preview">
      <CuttingPlanningMetrics v-if="workspace.path==='planning'" :query="appliedQuery" :status="appliedStatus"
        :plan-status="appliedPlanStatus" :refresh="summaryRefresh" :bucket="scheduleBucket" :day="cuttingQueryDay(route?.query.day)"
        @select="selectScheduleGroup" />
      <div v-if="workspace.path==='planning'&&(scheduleBucket||appliedQuery||appliedStatus||appliedPlanStatus)" class="cutting-schedule-scope">
        <p v-if="scheduleBucket">统计范围 <strong>{{scheduleBuckets[scheduleBucket]}}</strong></p>
        <RouterLink v-if="scheduleBucket" :to="withoutScheduleScope" custom v-slot="{href}">
          <a class="cutting-detail-link" :href="href" @click="clearPlanningRange">清除排期范围</a>
        </RouterLink>
        <button type="button" class="cutting-detail-link" @click="clearAllPlanningFilters">清除全部筛选</button>
      </div>
      <div class="cutting-review-filters">
        <form class="order-toolbar order-filters" @submit.prevent="load(1,false,false,true)">
          <label class="order-filter-field" :for="`${filterId}-query`">
            <span>订单号／货号</span>
            <input :id="`${filterId}-query`" name="order_q" v-model="query" class="order-filter-control" maxlength="80" placeholder="输入订单号或货号" />
          </label>
          <label class="order-filter-field" :for="`${filterId}-status`">
            <span>办理状态</span>
            <select :id="`${filterId}-status`" name="status" v-model="statusFilter" class="order-filter-control" aria-label="办理状态筛选">
              <option value="">全部状态</option>
              <option v-for="(label, value) in (workspace.path === 'planning' ? planningStatusLabels : statusLabels)" :key="value" :value="value">{{ label }}</option>
            </select>
          </label>
          <label v-if="workspace.path === 'planning'" class="order-filter-field" :for="`${filterId}-plan-status`">
            <span>排期状态</span>
            <select :id="`${filterId}-plan-status`" name="plan_status" v-model="planStatusFilter" class="order-filter-control" aria-label="排期状态筛选">
              <option value="">全部排期</option>
              <option v-for="(label,value) in planStatusLabels" :key="value" :value="value">{{ label }}</option>
            </select>
          </label>
          <Button type="submit" class="order-query-button" :disabled="loading || saving || !!pending">
            <Search aria-hidden="true" />查询／刷新
          </Button>
        </form>
      </div>
      <CuttingScheduleImport v-if="workspace.path==='planning'&&!scheduleBucket&&can('order_receive')" ref="scheduleImporter" @imported="load(1,false,false)" />
      <SectionPanel ref="ledgerPanel" class="order-ledger min-w-0" :title="ledgerTitle">
        <div v-if="requestView" class="direct-tools">
          <span>已选 <b>{{picked.length}}</b> 款 · {{picked.reduce((n,r)=>n+(r.current?.data.target_sets??0),0)}} 套</span>
          <Button :disabled="blocked||!picked.length" @click="directEditor?.open(picked)">汇总并申请领料</Button>
        </div>
        <CuttingDirectRequests v-if="requestTab || (workspace.path==='planning' && can('material_request'))" :key="requestOwner" :owner="requestOwner" :read-only="!can('material_request')" ref="directEditor" @submitted="submitted" />
        <div class="order-ledger-grid">
          <div class="cutting-table-scroll" role="region" :aria-label="`${scopeTitle||'订单总台账'}，可横向滚动`" tabindex="0">
            <table class="order-ledger-table" :aria-busy="loading">
              <caption class="sr-only">{{ workspace.path === 'materials' ? '采购交期' : ledgerTitle }}</caption>
              <thead>
                <tr>
                  <th v-if="requestView" class="select-order" scope="col"><input name="select_orders" type="checkbox" aria-label="全选本页可申请订单"
                    :disabled="blocked||!candidates.length" :checked="!!picked.length&&picked.length===candidates.length"
                    :indeterminate="!!picked.length&&picked.length<candidates.length"
                    @change="pickIds=($event.target as HTMLInputElement).checked?candidates.map(r=>r.line_id):[]" /></th>
                  <th scope="col" class="order-customer">客户</th>
                  <th scope="col" class="order-reference">订单号</th>
                  <th scope="col" class="order-product">货号</th>
                  <th scope="col" class="order-name">货名</th>
                  <th scope="col" class="order-number">订单数量</th>
                  <th scope="col" class="order-status">办理状态</th>
                  <th scope="col" class="order-actions">操作</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="{ row, status, note, next } in ledgerRows" :key="row.line_id">
                  <td v-if="requestView" class="select-order"><input name="selected_orders" type="checkbox" v-model="pickIds" :value="row.line_id"
                    :aria-label="'选择领料订单 '+row.snapshot.reference_no+' '+row.snapshot.product_no" :disabled="blocked||!eligible(row)" /></td>
                  <td>{{ row.snapshot.customer_name }}</td>
                  <td class="tabular-nums">
                    <button type="button" :id="editorId('view-' + row.line_id)" class="order-detail-link"
                      aria-haspopup="dialog" :aria-label="'查看订单详情 ' + (row.snapshot.reference_no || row.snapshot.product_no || row.line_id)"
                      :disabled="saving || !!pending" @click="select(row)">{{ row.snapshot.reference_no || '订单详情' }}</button>
                  </td>
                  <td>{{ row.snapshot.product_no }}</td>
                  <td class="cutting-order-product-name">{{ orderProductName(row.snapshot) }}</td>
                  <td class="order-number tabular-nums">{{ row.snapshot.quantity }}</td>
                  <td><StatusPill :label="status" compact /><p v-if="workspace.path === 'planning' && note" class="order-cell-note">{{ note }}</p><p v-if="row.expected_date_passed" class="order-cell-note">预计日期已过，实收待核实</p></td>
                  <td class="order-actions">
                    <Button v-if="next" size="sm" type="button" aria-haspopup="dialog"
                      :variant="next.kind==='progress'||next.kind==='published'?'outline':'default'"
                      :disabled="blocked" @click="performAction(row,next)">{{ next.label }}</Button>
                    <span v-else class="cutting-muted" aria-label="无待办操作">—</span>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
          <div v-if="!rows.length" class="order-ledger-empty" role="status">
            <ClipboardList :size="28" aria-hidden="true" />
            <p class="order-empty-title">{{ loading ? '正在读取订单…' : '暂无订单记录' }}</p>
            <p>{{ loading ? '请稍候，正在获取订单台账。' : scheduleBucket||appliedQuery||appliedStatus||appliedPlanStatus ? '当前筛选无匹配订单。' : '暂无已下发订单，请由华康C业务在订单中心选择裁床部下发。' }}</p>
            <Button v-if="workspace.path!=='planning'&&!loading&&(appliedQuery||appliedStatus||appliedPlanStatus)" type="button" variant="outline" @click="query='';statusFilter='';planStatusFilter='';load(1,false,false,true)">清除筛选</Button>
          </div>
        </div>
        <nav class="order-pagination" aria-label="订单分页">
          <p class="tabular-nums" aria-live="polite">第 {{ page }} 页 · 共 {{ total }} 条</p>
          <div class="order-pagination-actions">
            <Button type="button" variant="outline" size="sm" :disabled="page <= 1 || loading" @click="load(page-1)"><ChevronLeft aria-hidden="true" />上一页</Button>
            <Button type="button" variant="outline" size="sm" :disabled="page*50 >= total || loading" @click="load(page+1)">下一页<ChevronRight aria-hidden="true" /></Button>
          </div>
        </nav>
      </SectionPanel>
      </template>
      <CuttingDetailDialog v-if="selected" :inline="!detailOpen" :title="detailHeading"
        :subtitle="[selected.snapshot.customer_name,selected.snapshot.reference_no,selected.snapshot.product_no,orderProductName(selected.snapshot)].filter(Boolean).join(' · ')"
        :busy="saving || !!pending" @close="returnToOrder">
        <div v-if="detailOpen && (error || notice || pending)" class="detail-feedback">
          <p v-if="error" role="alert">{{error}}</p><p v-if="notice" role="status">{{notice}}</p>
          <template v-if="pending && !saving">
            <Button type="button" variant="outline" @click="save()">重试原操作</Button>
            <Button type="button" variant="outline" @click="recover">核对保存结果／停止未执行操作</Button>
          </template>
        </div>
      <CuttingMaterialRequests v-if="(workspace.path === 'materials' || focusedView==='progress') && selected.current" v-show="materialsView!=='usage'&&materialsView!=='eta'" ref="materialEditor" :key="selected.line_id" @back="returnToOrder" :order="selected" :permissions="access?.permissions ?? []" :blocked="saving || !!pending || !!action || usageEditing" @changed="rows=rows.slice()" @editing="materialEditing=$event" @refreshed="r => { if(selected?.line_id===r.line_id){selected=r;rows=rows.map(old=>old.line_id===r.line_id?r:old)} }" />
        <CuttingPlanSummary v-if="focusedView==='published' && publishedPlan" :plan="publishedPlan"
          title="当前发布计划" :stale="selected.planning_summary?.published_stale" />
        <template v-if="!focusedView">
        <template v-if="!planMode">
    <SectionPanel v-if="selected?.snapshot.intake_kind==='cutting-schedule-v1'" title="业务排期来源" class="cutting-content-panel">
      <p>排期直接导入：{{selected.snapshot.intake_file_name}} · {{selected.snapshot.intake_sheet}} 第 {{selected.snapshot.intake_row}} 行 · 来源 V{{selected.source_version}}</p>
      <p><span v-if="selected.snapshot.order_unit">原订单单位 {{selected.snapshot.order_unit}}。 </span>目标套数由工程按 BOM 明确核定。</p>
      <details><summary>批次与原文件指纹</summary><p style="overflow-wrap:anywhere">{{selected.snapshot.intake_batch}}<br>{{selected.snapshot.intake_sha256}}</p></details>
    </SectionPanel>
      <SectionPanel v-if="workspace.path==='planning' && selected" :title="detailOpen ? undefined : '当前订单排期摘要'" class="cutting-content-panel order-facts">
        <dl class="cutting-review-grid cutting-review-facts">
          <div><dt>关联 BOM</dt><dd>{{ data?.bom ? `${data.bom.code} V${data.bom.version}` : '待关联' }}</dd>
            <dd v-if="data?.bom && (data.bom.data as BomData).engineering_source">
              <RouterLink class="underline" :to="{ path: '/modules/production/cutting/master', query: { factory: CUTTING_FACTORY, master_id: data.bom.id, master_version: data.bom.version } }">追溯工程 BOM V{{ (data.bom.data as BomData).engineering_source?.version }}</RouterLink>
            </dd>
          </div>
          <div><dt>发布计划</dt><dd>{{ publishedPlan ? `V${publishedPlan.version}${selected.planning_summary?.published_stale ? ' · 待复核' : ''}` : '未发布' }}</dd></div>
          <div v-if="publishedPlan"><dt>预计供数</dt><dd>{{ singlePublishedTask?.estimated_supply_date ?? (publishedPlan && !singlePublishedTask ? '按任务核对' : '待核定') }}</dd></div>
          <div v-if="publishedPlan"><dt>实际领料</dt><dd>{{ singlePublishedTask?.actual_issue_date ?? (publishedPlan && !singlePublishedTask ? '按任务核对' : '待核定') }}</dd></div>
          <div v-if="publishedPlan"><dt>计划完成</dt><dd>{{ singlePublishedTask?.completion_date ?? (publishedPlan && !singlePublishedTask ? '按任务核对' : '未排完') }}</dd></div>
          <div><dt>目标数量</dt><dd>{{data?.target_sets ? data.target_sets+' 套' : '待确认'}}</dd></div>
          <div><dt>交期</dt><dd>{{selected.snapshot.requested_ship_date || '未指定'}}</dd></div>
        </dl>
      </SectionPanel>
        </template>
        <div v-if="workspace.path === 'planning' && !planMode" class="order-material-link">
        <div class="order-toolbar">
          <Button as-child variant="outline"><RouterLink :to="cuttingDestination(selected.line_id, location?.month ?? '', 'materials')">前往物料库存办理领料</RouterLink></Button>
        </div>
        </div>
      <CuttingMaterialUsage v-if="workspace.path==='materials'&&selected?.current&&access?.usage_schema_ready" v-show="materialsView==='usage'" ref="usageEditor" :key="`usage-${selected.line_id}`" :line-id="selected.line_id" :permissions="access.permissions" :blocked="saving||!!pending||!!action||materialEditing" @editing="usageEditing=$event" />
        <SectionPanel ref="orderPanel" class="cutting-content-panel" :class="{'plan-panel':planMode}" :title="planMode ? undefined : `${selected.snapshot.reference_no} · ${selected.snapshot.product_no}`">
        <template v-if="!planMode">
        <p v-if="!detailOpen || orderStyleCategory(selected.snapshot)">货名：{{ orderProductName(selected.snapshot) }}<span v-if="orderStyleCategory(selected.snapshot)"> · 款式分类：{{ orderStyleCategory(selected.snapshot) }}</span></p>
        <p>{{ selectedHandling?.status }} · 裁床记录 V{{ selected.current?.version ?? 0 }}<span v-if="selectedHandling?.todo"> · 待办 {{ selectedHandling.todo }}</span></p>
        <details v-if="selected.current?.data.receipt?.mode === 'note_only'">
          <summary>已接收备注对照</summary>
          <CuttingOrderReceipt :receipt="selected.current.data.receipt" :record-version="selected.current.version" />
        </details>
        <p v-if="selected.snapshot.status === 'cancelled'" role="alert">来源订单已取消，仅可签收取消通知及核对旧采购需求。</p>
        <div v-if="selected.needs_receipt" class="cutting-notice">
          <div v-if="selected.current">
            <p>订单变更待确认 · 已接 V{{ data?.receipt?.source_version ?? data?.order.version ?? '—' }} → 待确认 V{{ selected.source_version }}</p>
            <p v-if="data?.order.quantity!==selected.snapshot.quantity">订单数量 {{ data?.order.quantity ?? '—' }} → {{ selected.snapshot.quantity ?? '—' }}</p>
            <p v-if="data?.order.requested_ship_date!==selected.snapshot.requested_ship_date">交期 {{ data?.order.requested_ship_date ?? '—' }} → {{ selected.snapshot.requested_ship_date ?? '—' }}</p>
            <p v-if="selected.snapshot.change_reason">变更说明 {{ selected.snapshot.change_reason }}</p>
            <p>确认后需重新核对 BOM 和需求。原采购单及计划依据保留，已有采购需求须先核对。</p>
          </div>
          <p v-else>此订单尚未接单，请先确认下发版本。</p>
        </div>
        <p v-if="data?.purchase_reconciliation_required" role="alert">原需求待采购核对，期间不能继续回复交期或重新提交。核对整张旧需求的采购处置后，工程可修订并重新提交。</p>
        <p v-if="data?.reconciliation_request">核对原因：{{ data.reconciliation_request.reason }}</p>
        <p v-if="data?.reconciliation">采购已核对需求 V{{ data.reconciliation.requisition_version }}：{{ data.reconciliation.evidence }}。此次记录不自动撤销外部采购单。</p>
        <details v-if="selected.pending_purchase"><summary>查看待核对的原需求 V{{ selected.pending_purchase.requisition?.version }}</summary>
          <p>原订单：{{ selected.pending_purchase.order.reference_no }} · 数量 {{ selected.pending_purchase.order.quantity }} · BOM {{ selected.pending_purchase.bom?.code }} V{{ selected.pending_purchase.bom?.version }}</p>
          <ul><li v-for="r in selected.pending_purchase.requisition?.lines" :key="r.row">{{ r.row+1 }} · {{ r.material.name }} / {{ r.stage }} · {{ r.quantity }} {{ r.unit }} <span v-if="r.purchase_mode === 'no_purchase'">本次不采购：{{ r.no_purchase_reason }}</span></li></ul>
          <CuttingPurchaseReplyEvidence :purchase="selected.pending_purchase" :can-open="access?.can_read_purchase" />
        </details>
        <details v-if="data?.bom"><summary>用量与换算依据</summary><p>已关联 {{ data.bom.code }} V{{ data.bom.version }} · 裁床目标 {{ data.target_sets }} 套 · 数量依据：{{ data.quantity_basis }}</p></details>
        <CuttingCoverage v-if="stockCheck && action === 'requisition'" :check="stockCheck" />
        <div class="order-toolbar" v-if="!action">
          <template v-if="workspace.path === 'planning' && writable && data?.bom && !data.purchase_reconciliation_required">
            <Button v-if="can('plan_write')" :id="editorId('open-plan')" @click="edit('plan')">编制任务与日计划</Button>
            <Button variant="outline" v-if="can('plan_publish') && data.planning?.draft?.tasks.some(t=>t.days.length)" :id="editorId('open-plan-publish')" :disabled="selected.planning_summary?.draft_stale" @click="edit('plan-publish')">{{publishLabel}}</Button>
          </template>
          <Button variant="outline" v-if="selected.needs_receipt && can('order_receive')" :id="editorId('open-receive')" @click="edit('receive')">{{ receiveLabel }}</Button>
          <Button variant="outline" v-if="writable && !data?.requisition && can('bom_write')" :id="editorId('open-bom')" @click="edit('bom')">工程关联 BOM</Button>
          <template v-if="writable && data?.bom && !data.requisition && !data.purchase_reconciliation_required && can('requisition_submit')">
            <Button v-if="stockCheck?.state === 'short'" @click="edit('requisition', true)">核对采购缺口</Button>
            <Button :variant="stockCheck ? 'ghost' : 'outline'" :id="editorId('open-requisition')" @click="edit('requisition')">人工核定用料</Button>
          </template>
          <Button variant="outline" v-if="writable && data?.requisition && !data.purchase_reconciliation_required && can('eta_write') && data.requisition.lines.some(r => r.purchase_mode !== 'no_purchase')" :id="editorId('open-eta')" @click="edit('eta')">采购回复分批交期</Button>
          <Button variant="outline" v-if="writable && data?.requisition && !data.purchase_reconciliation_required && can('requisition_submit')" :id="editorId('open-withdraw')" @click="edit('withdraw')">工程申请撤回／修订</Button>
          <Button variant="outline" v-if="!selected.needs_receipt && data?.purchase_reconciliation_required && can('requisition_reconcile')" :id="editorId('open-reconcile')" @click="edit('reconcile')">采购核对旧需求</Button>
        </div>
        <details v-if="stockCheck && !action" :open="stockCheck.state !== 'ready'"><summary>核对仓库库存与采购缺口</summary>
          <CuttingCoverage :check="stockCheck" />
        </details>
        <div v-if="data?.requisition" class="cutting-table-scroll"><table><caption>需求版本 V{{ data.requisition.version }}；无交期批次表示尚待回复</caption><thead><tr><th>需求行／物料</th><th>阶段／部件</th><th>裁剪必需</th><th>理论净用量</th><th>工程需求量</th><th>已回复／待回复</th><th>预计交期批次</th></tr></thead><tbody>
          <tr v-for="r in data.requisition.lines" :key="r.row"><td>{{ r.row + 1 }} · {{ r.material.code }} {{ r.material.name }}</td><td>{{ r.stage }} / {{ r.part_codes.join('、') }}</td><td>{{ r.required_for_cutting ? '是' : '否' }}</td><td>{{ r.theoretical_quantity }} {{ r.unit }}</td><td>{{ r.quantity }} {{ r.unit }}<p v-if="r.purchase_mode === 'no_purchase'">本次不采购：{{ r.no_purchase_reason }}</p></td><td>{{ r.replied_quantity }} / {{ r.awaiting_reply_quantity }} {{ r.unit }}</td><td><p v-for="(b, i) in data.batches.filter(b => b.row === r.row)" :key="i">{{ b.expected_date }} / {{ b.quantity }} {{ r.unit }} / {{ b.supplier }} / {{ b.purchase_reference }}</p><span v-if="r.purchase_mode === 'no_purchase'">无需采购交期</span><span v-else-if="!data.batches.some(b => b.row === r.row)">待回复</span></td></tr>
        </tbody></table></div>
        <CuttingPurchaseProgress v-if="writable && data && !data.purchase_reconciliation_required && data.batches.some(b => b.purchase_source)"
          :key="`${selected.line_id}-${selected.current?.version}`" :order-id="selected.line_id" />
        <template v-if="workspace.path === 'planning' && data?.planning">
          <CuttingProductionSummary v-if="access?.reporting_schema_ready && selected.current" :key="selected.current.version" :line-id="selected.line_id" :origin="preview?.origin" :as-of="preview?.day ?? location?.day" :month="preview?.day.slice(0,7) ?? location?.month" :task-day="preview?.day ?? location?.taskDay" />
          <CuttingPlanSummary v-if="data.planning.published" :plan="data.planning.published" title="当前发布计划" :stale="selected.planning_summary?.published_stale" />
          <CuttingPlanSummary v-if="data.planning.draft" :plan="data.planning.draft" title="待发布草稿" draft :stale="selected.planning_summary?.draft_stale" />
          <details v-if="data.planning.baseline"><summary>首次基准计划</summary><CuttingPlanSummary :plan="data.planning.baseline" title="首次基准" /></details>
        </template>
        </template>
        <div v-else class="plan-context">
          <span>目标 <b>{{ data?.target_sets }} 套</b></span>
          <span>交期 <b>{{ selected.snapshot.requested_ship_date || '未指定' }}</b></span>
          <span>BOM {{ data?.bom?.code }} V{{ data?.bom?.version }}</span>
          <span v-if="data?.planning?.published">已发布 V{{data.planning.published.version}}</span>
        </div>
        <component :is="action === 'bom' ? 'dialog' : 'div'" v-if="action" ref="bomWindow"
          :class="{ 'bom-window': action === 'bom' }" :aria-label="action === 'bom' ? '工程关联 BOM' : undefined"
          @cancel.prevent="cancel">
        <form ref="orderEditor" :id="formId" :class="{'plan-form':planMode}" class="order-form" @submit.prevent="submitOrder" @invalid.capture="action === 'reconcile' && (reconcileValidationShown = true)">
          <h3  :class="{'sr-only':planMode}" tabindex="-1">{{ action==='plan-publish'?publishLabel:action==='receive'?receiveLabel:confirmGap?'确认采购缺口':labels[action] }}</h3>
          <fieldset :disabled="saving || !!pending">
            <CuttingPlanEditor v-if="action === 'plan' && data" v-model="planTasks" v-model:receipt-snapshot="receiptSnapshot" :version="selected.current?.version" v-model:removed-task-reasons="removedTaskReasons" :data="data" :line-id="selected.line_id" />
            <CuttingPlanDiff v-if="adjustingPlan && data?.planning?.published" :previous="data.planning.published" :tasks="action === 'plan' ? planTasks : data.planning.draft?.tasks ?? []" :removed-reasons="action === 'plan' ? removedTaskReasons : data.planning.draft?.removed_task_reasons" />
            <template v-if="action === 'plan-publish' && data?.planning?.draft">
              <p>将发布草稿 V{{data.planning.draft.version}}，保留首次基准和历史版本。预排不代表允许实际开工。</p>
              <div v-for="task in data.planning.draft.tasks" :key="task.task_id" class="publish-review">
                <strong>{{task.resource?.data.name || task.name}} · {{task.target_sets}} 套</strong>
                <span>{{task.date_basis==='actual'?'实际核定':'提前预排'}} · {{task.days.length}} 天</span>
                <p v-for="day in task.days" :key="day.day">{{day.day}}　{{day.sets}} 套</p>
                <p v-if="!task.days.length">尚未安排日期</p>
              </div>
              <details><summary>核对草稿与供数依据</summary>
                <CuttingPlanSummary :plan="data.planning.draft" title="待发布草稿" draft :stale="selected.planning_summary?.draft_stale" />
                <CuttingCoverage v-if="stockCheck" :check="stockCheck" />
              </details>
            </template>
            <template v-if="action === 'bom'">
              <div class="bom-choice" role="status">
                <div>
                  <span>{{ selected.snapshot.reference_no }} · {{ selected.snapshot.product_no }} · {{ orderProductName(selected.snapshot) }}</span>
                  <template v-if="chosenBom">
                    <strong>{{ manualBom ? '已选择' : '推荐' }} · {{ chosenBom.code }} V{{ chosenBom.version }}</strong>
                    <span>{{ chosenBom.data.name }} · {{ (chosenBom.data as BomData).style }} / {{ (chosenBom.data as BomData).color }}</span>
                    <small>{{ match || '请核对成品和版本' }}。确认后固定此版本。</small>
                  </template>
                  <strong v-else>{{ searching ? '正在查找已发布 BOM…' : '请手动选择发布版本' }}</strong>
                </div>
                <Button v-if="chosenBom" variant="outline" type="button" @click="switchBom">改选 BOM</Button>
              </div>
              <div v-if="manualSearch">
                <div class="order-toolbar"><label>BOM 编码／货号／名称／款式／颜色
                  <input :id="editorId('bom_query')" name="bom_query" v-model="bomQuery" maxlength="80" @keydown.enter.prevent="searchBoms()" />
                </label><Button variant="outline" type="button" @click="searchBoms()">查找 BOM</Button></div>
                <p v-if="!searching && !bomRows.length">未找到可选结果，请更换关键词查找。</p>
                <ul class="bom-options"><li v-for="b in bomRows" :key="b.id">
                  <span>{{ b.code }} · {{ b.data.name }}</span>
                  <Button v-if="b.status === 'published'" type="button" size="sm" @click="chooseVersion(b)">选择 V{{ b.version }}</Button>
                  <Button variant="outline" type="button" size="sm" @click="loadVersions(b.id)">查看发布版本</Button>
                </li></ul>
                <div v-if="bomTotal > 50" class="order-toolbar"><Button variant="outline" type="button" :disabled="bomPage <= 1" @click="searchBoms(bomPage-1)">BOM 上一页</Button><Button variant="outline" type="button" :disabled="bomPage*50 >= bomTotal" @click="searchBoms(bomPage+1)">BOM 下一页</Button></div>
                <ul class="bom-options"><li v-for="b in versions" :key="b.version"><span>{{ b.code }} V{{ b.version }} · {{ b.data.name }} · {{ (b.data as BomData).item_no }} · {{ (b.data as BomData).style }} / {{ (b.data as BomData).color }}<template v-if="(b.data as BomData).engineering_source"> · 工程来源 V{{ (b.data as BomData).engineering_source?.version }}</template></span> <Button variant="outline" type="button" @click="chooseVersion(b)">选择此发布版</Button></li></ul>
                <p v-if="versionId && !versions.length">此页没有发布版本。</p>
                <div v-if="versionId && versionTotal > 50" class="order-toolbar"><Button variant="outline" type="button" :disabled="versionPage <= 1" @click="loadVersions(versionId, versionPage-1)">版本上一页</Button><Button variant="outline" type="button" :disabled="versionPage*50 >= versionTotal" @click="loadVersions(versionId, versionPage+1)">版本下一页</Button></div>
              </div>
              <div class="bom-quantity">
                <span>订单数量 <strong>{{ sourceOrder.quantity }} {{ sourceOrder.order_unit }}</strong></span>
                <label>裁床目标套数 <input :id="editorId('target_sets')" name="target_sets" v-model.number="targetSets" type="number" min="1" max="1000000000" step="1" required /></label>
                <Button v-if="sameSets && !data?.bom" variant="ghost" type="button" @click="adjustBasis = !adjustBasis">{{ adjustBasis ? '按订单套数' : '填写换算依据' }}</Button>
              </div>
              <label v-if="needsBasis">数量口径／换算依据 <textarea :id="editorId('quantity_basis')" name="quantity_basis" v-model="quantityBasis" rows="2" maxlength="500" required placeholder="请说明原单数量如何折算成套" /></label>
              <label v-if="needsMapping">BOM 对应依据 <textarea :id="editorId('bom_match_basis')" name="bom_match_basis" v-model="bomMatchBasis" rows="2" maxlength="500" required placeholder="未能核对完整货号和款色，请说明对应关系" /></label>
              <p v-if="!needsBasis" class="cutting-muted">按原单 1:1 折算为套。</p>
            </template>
            <template v-if="confirmGap && stockCheck">
              <p>仅将以下缺口交给采购回复交期。确认后保留本次用量依据。</p>
              <ul><li v-for="line in stockCheck.lines.filter(r => Number(r.gap) > 0)" :key="line.row">
                {{ line.code }} · {{ line.name }} · <strong>{{ line.gap }} {{ line.unit }}</strong>
              </li></ul>
            </template>
            <template v-else-if="action === 'requisition'">
              <p>逐行核定正式需求量。理论净用量不包含损耗，也未抵扣库存；请在提交依据中说明差异。</p>
              <div v-for="(r, i) in requirements" :key="i" class="demand-row">
                <p>{{ i+1 }} · {{ materialName(i) }} / {{ r.stage }} / {{ r.part_codes.join('、') }} · {{ r.required_for_cutting ? '裁剪必需' : '非当前必需' }} · 每套 {{ r.quantity_per_set }} {{ r.unit }}</p>
                <label>本次采购方式 <select :id="editorId('purchase_mode',i)" :name="`lines[${i}].purchase_mode`" v-model="demands[i]!.purchase_mode" :aria-label="`采购方式${i+1}`" @change="purchaseModeChanged(demands[i]!)"><option value="purchase">需要采购</option><option value="no_purchase">本次不采购</option></select></label>
                <label>需求数量 <input :id="editorId('demand_quantity',i)" :name="`lines[${i}].quantity`" v-model="demands[i]!.quantity" :readonly="demands[i]!.purchase_mode === 'no_purchase'" inputmode="decimal" required :aria-label="`需求数量${i+1}`" /> {{ r.unit }}</label>
                <label v-if="demands[i]!.purchase_mode === 'no_purchase'">不采购原因 <input :id="editorId('no_purchase_reason',i)" :name="`lines[${i}].no_purchase_reason`" v-model="demands[i]!.no_purchase_reason" maxlength="500" required :aria-label="`不采购原因${i+1}`" /></label>
              </div><p>“本次不采购”只说明采购安排，不代表已有库存、可用或到料。</p>
            </template>
            <template v-if="action === 'eta'">
              <p>保存将形成新的完整交期版本；未覆盖数量仍待回复。删除批次只修订预计交期，不撤销采购单。</p>
              <div v-for="(b, i) in batches" :key="batchKey(b)" class="eta-row">
                <label>需求行 <select :id="editorId('batch_row',i)" :name="`batches[${i}].row`" v-model.number="b.row"><option v-for="r in data?.requisition?.lines.filter(r => r.purchase_mode !== 'no_purchase')" :key="r.row" :value="r.row">{{ r.row+1 }} · {{ r.material.code }} {{ r.material.name }} / {{ r.stage }} / {{ r.part_codes.join('、') }} / {{ r.unit }}</option></select></label>
                <label>批次数量 <input :id="editorId('batch_quantity',i)" :name="`batches[${i}].quantity`" v-model="b.quantity" inputmode="decimal" required /></label>
                <label>预计到料 <input :id="editorId('expected_date',i)" :name="`batches[${i}].expected_date`" v-model="b.expected_date" type="date" required /></label>
                <label>供应商 <input :id="editorId('supplier',i)" :name="`batches[${i}].supplier`" v-model="b.supplier" maxlength="255" required /></label>
                <label>采购来源单号 <input :id="editorId('purchase_reference',i)" :name="`batches[${i}].purchase_reference`" v-model="b.purchase_reference" maxlength="128" required /></label>
                <CuttingPurchaseSourcePicker v-if="access?.can_link_purchase || b.purchase_source" v-model:source="b.purchase_source" :order-id="selected.line_id"
                  :row="b.row" :reference="b.purchase_reference" :supplier="b.supplier"
                  :field-id="editorId('purchase_source',i)" :field-name="`batches[${i}].purchase_source`" :can-search="!!access?.can_link_purchase" :can-open="access?.can_read_purchase" />
                <Button variant="outline" type="button" @click="batches.splice(i, 1)">移除此批次</Button>
              </div><Button variant="outline" type="button" @click="addBatch">增加交期批次</Button>
              <p v-if="unlinkCount" class="cutting-notice" role="status">{{ unlinkMessage }} 如需保留，请重新选择原明细。</p>
            </template>
            <p v-if="action === 'withdraw'">申请后暂停原需求交期办理。无论是否填写过交期，都须由采购确认旧需求处置；核对完成后可修订数量、BOM 并重新提交。</p>
            <template v-if="action === 'reconcile'">
              <p v-if="selected.pending_purchase?.requisition">本次核对原需求 V{{ selected.pending_purchase.requisition.version }}</p>
              <label :for="editorId('disposition')">旧采购处理结果
                <select :id="editorId('disposition')" name="disposition" v-model="disposition" required :aria-invalid="reconcileValidationShown && (!disposition || (hasPurchaseEvidence && disposition === 'not_ordered'))" :aria-describedby="hasPurchaseEvidence ? editorId('disposition-help') : undefined">
                  <option value="" disabled>请选择核对结果</option>
                  <option value="not_ordered" :disabled="hasPurchaseEvidence">已核实整张旧需求尚未采购</option>
                  <option value="cancelled_or_reallocated">旧采购已取消／转用并完成核对</option>
                </select>
              </label>
              <p v-if="hasPurchaseEvidence" :id="editorId('disposition-help')" class="cutting-notice">原需求已有采购交期记录，不能选择「尚未采购」。请核对取消或转用凭据后，再选择处理结果。</p>
              <details v-if="hasPurchaseEvidence && selected.pending_purchase">
                <summary>查看原交期凭据<span v-if="selected.pending_purchase.requisition"> · 原需求 V{{ selected.pending_purchase.requisition.version }}</span></summary>
                <CuttingPurchaseReplyEvidence :purchase="selected.pending_purchase" :can-open="access?.can_read_purchase" />
              </details>
              <label>处置依据 <textarea :id="editorId('evidence')" name="evidence" v-model="evidence" minlength="4" maxlength="500" required :aria-invalid="reconcileValidationShown && evidence.length < 4" placeholder="注明核对人、原采购单号、取消／转用凭据及数量；不得遗留未处理承诺量" /></label>
              <label><input :id="editorId('all_handled')" name="all_handled" v-model="allHandled" type="checkbox" required :aria-invalid="reconcileValidationShown && !allHandled" />确认整张旧需求均已核对处置，没有未处理采购承诺；此处不会自动操作外部采购单。</label>
            </template>
            <label v-if="adjustingPlan" :for="editorId('reason')">已发布计划调整原因 <textarea :id="editorId('reason')" name="reason" v-model="reason" maxlength="500" required /></label>
            <p v-if="adjustingPlan">调整后生成新版本，原计划保留。</p>
            <label v-else-if="action !== 'plan' && action !== 'plan-publish' && !confirmGap && (action !== 'bom' || data?.bom)" :for="editorId('reason')">{{ action === 'bom' ? '变更原因' : '本次操作依据' }} <textarea :id="editorId('reason')" name="reason" v-model="reason" maxlength="500" required :aria-invalid="action === 'reconcile' ? reconcileValidationShown && !reason : undefined" /></label>
          </fieldset>
            <div v-if="!planMode || !detailOpen" class="order-links">
              <p v-if="action === 'bom' && error" role="alert">{{ error }}</p>
              <template v-if="action === 'bom' && pending && !saving">
                <Button type="button" variant="outline" @click="save()">重试原操作</Button>
                <Button type="button" variant="outline" @click="recover">核对保存结果／停止未执行操作</Button>
              </template>
              <Button type="submit" :disabled="saving || !!pending || (action==='plan' && !receiptSnapshot) || (action === 'bom' && !chosenBom)">{{ action === 'bom' ? (targetSets ? '确认关联 ' + targetSets + ' 套' : '确认关联') : confirmGap ? '确认提交缺口' : action === 'plan' ? '保存草稿' : action === 'plan-publish' ? '确认发布' : '确认保存' }}</Button>
              <Button variant="outline" type="button" :disabled="saving || !!pending" @click="cancel">取消编辑</Button>
            </div>
        </form>
        </component>
        <template v-if="!planMode">
        <div class="order-toolbar"><Button variant="outline" :disabled="!selected.current" @click="loadHistory()">查看历史版本</Button><template v-if="historyTotal"><Button variant="outline" :disabled="historyPage <= 1" @click="loadHistory(historyPage-1)">历史上一页</Button><span>{{ historyPage }} / {{ Math.ceil(historyTotal/50) }}</span><Button variant="outline" :disabled="historyPage*50 >= historyTotal" @click="loadHistory(historyPage+1)">历史下一页</Button></template></div>
        <details v-for="r in history" :key="r.version"><summary>V{{ r.version }} · <time :datetime="r.created_at">{{ orderHistoryTime(r.created_at) }}</time> · {{ r.actor_id==='system:cutting-auto-receipt'?'系统':r.actor_id }} · {{ r.reason }}</summary>
          <CuttingOrderReceipt v-if="r.data.receipt?.mode === 'note_only'" :receipt="r.data.receipt" :record-version="r.version" />
          <p>订单：{{ r.data.order.reference_no }} / {{ r.data.order.product_no }} · 订单数量 {{ r.data.order.quantity }} · {{ r.data.order.status === 'cancelled' ? '已取消' : '有效' }}</p>
          <p>货名：{{ orderProductName(r.data.order) }}<span v-if="orderStyleCategory(r.data.order)"> · 款式分类：{{ orderStyleCategory(r.data.order) }}</span></p>
          <p>BOM：{{ r.data.bom ? `${r.data.bom.code} V${r.data.bom.version}` : '未关联' }} · 目标 {{ r.data.target_sets ?? '待确认' }} 套 · {{ r.data.quantity_basis }} · {{ r.data.bom_match_basis }}</p>
          <p v-if="r.data.bom && (r.data.bom.data as BomData).engineering_source">
            <RouterLink class="underline" :to="{ path: '/modules/production/cutting/master', query: { factory: CUTTING_FACTORY, master_id: r.data.bom.id, master_version: r.data.bom.version } }">追溯工程 BOM V{{ (r.data.bom.data as BomData).engineering_source?.version }}</RouterLink>
          </p>
          <CuttingPlanSummary v-if="r.data.planning?.published" :plan="r.data.planning.published" title="该版本发布计划" />
          <CuttingPlanSummary v-if="r.data.planning?.draft" :plan="r.data.planning.draft" title="该版本计划草稿" draft />
          <p v-if="r.data.purchase_reconciliation_required">旧采购需求待核对</p>
          <p v-if="r.data.reconciliation_request">申请依据：{{ r.data.reconciliation_request.reason }}</p><p v-if="r.data.reconciliation">需求 V{{ r.data.reconciliation.requisition_version }} 采购核对依据：{{ r.data.reconciliation.evidence }}</p>
          <ul><li v-for="line in r.data.requisition?.lines" :key="line.row">{{ line.row+1 }} · {{ line.material.name }} / {{ line.stage }} · 需求 {{ line.quantity }} {{ line.unit }}<span v-if="line.purchase_mode === 'no_purchase'"> · 本次不采购：{{ line.no_purchase_reason }}</span></li></ul>
          <ul><li v-for="(batch, i) in r.data.batches" :key="i">需求行 {{ batch.row+1 }} · {{ batch.expected_date }} / {{ batch.quantity }} / {{ batch.supplier }} / {{ batch.purchase_reference }}
            <CuttingPurchaseSourceReference v-if="batch.purchase_source" :source="batch.purchase_source" :can-open="access?.can_read_purchase" />
          </li></ul>
        </details>
        </template>
        </SectionPanel>
        </template>
        <template v-if="planMode && detailOpen" #footer>
          <span v-if="action==='plan'" class="plan-tally" aria-live="polite">已排 <b>{{plannedSets}}</b> / {{data?.target_sets}} 套</span>
          <Button type="button" variant="ghost" :disabled="saving || !!pending" @click="cancel">取消编辑</Button>
          <Button v-if="action==='plan'" type="submit" :form="formId" variant="outline" :disabled="saving || !!pending || !receiptSnapshot || !planTasks.length">保存草稿</Button>
          <Button v-if="action==='plan' && can('plan_publish')" type="submit" :form="formId" value="review"
            :disabled="saving || !!pending || !receiptSnapshot || !plannedSets || planTasks.some(t=>t.days.some(d=>!d.day))">保存并核对发布</Button>
          <Button v-if="action==='plan-publish' && can('plan_publish')" type="submit" :form="formId"
            :disabled="saving || !!pending || selected.planning_summary?.draft_stale">确认发布</Button>
        </template>
      </CuttingDetailDialog>
      </div>
    </template>
  </section>
</template>

<style scoped>
.order-material-link .order-toolbar{margin:0}
.order-facts .cutting-review-grid{grid-template-columns:repeat(auto-fit,minmax(min(100%,170px),1fr))}
.order-facts > :deep(div.p-4){padding:12px}
.orders-page :deep(.cut-detail-body .order-toolbar){margin-block:4px}
.detail-feedback{position:sticky;top:0;z-index:3;background:var(--card);padding:6px 0}
.plan-panel{border:none;box-shadow:none;padding:0}
.plan-panel > :deep(div.p-4){padding:0}
.plan-context,.publish-review{display:flex;align-items:center;gap:6px 18px;flex-wrap:wrap;color:var(--muted-foreground);font-size:14px}
.plan-context b,.publish-review strong{color:var(--foreground)}
.publish-review{padding:12px 14px;background:var(--muted);border-radius:10px}
.publish-review p{flex-basis:100%;color:var(--foreground);font-variant-numeric:tabular-nums}
.plan-tally{margin-right:auto;font-size:14px;font-variant-numeric:tabular-nums}
.plan-tally b{color:var(--primary)}
.order-form.plan-form{margin:10px 0 0;padding:0;border:none}
@media(max-width:600px){.plan-tally{width:100%}.orders-page :deep(.cut-detail-footer button){padding-inline:8px;font-size:13px}}
.direct-tools {display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;margin-bottom:12px}
.direct-tools b {color:var(--primary)}
.order-ledger-table .select-order {width:42px;text-align:center}
.select-order input {width:17px;height:17px;accent-color:var(--primary);vertical-align:middle}
.order-ledger-table tr:has(.select-order input:checked) td {background:color-mix(in srgb,var(--primary) 7%,var(--card))}
.order-toolbar { display: flex; align-items: end; flex-wrap: wrap; gap: .75rem; margin: 1rem 0; }
.order-filters { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 180px), 1fr)); align-items: end; gap: 12px; margin: 0; }
.order-filter-field { display: flex; flex-direction: column; gap: 6px; min-width: 0; font-size: 14px; line-height: 20px; font-weight: 500; }
.order-filter-control { width: 100%; min-width: 0; height: 36px; border: 1px solid var(--input); border-radius: var(--radius); padding: 6px 10px; background: var(--card); color: var(--foreground); font-size: 14px; font-weight: 400; }
.order-filter-control::placeholder { color: var(--muted-foreground); }
.order-query-button { justify-self: start; }
.order-ledger-grid { container: ledger / inline-size; overflow: hidden; border: 1px solid var(--border); border-radius: var(--radius); }
.order-ledger-table { table-layout: fixed; min-width: 810px; line-height: 20px; }
.order-ledger-table:has(.select-order) { min-width: 852px; }
.order-ledger-table th.order-actions { background: var(--muted); }
.order-ledger-table .order-actions { position: sticky; right: 0; z-index: 1; }
.order-ledger-table td.order-actions { background: var(--card); }
.order-ledger-table tbody tr:hover td.order-actions { background: var(--muted); }
.order-ledger-table td.cutting-order-product-name { min-width: 0; max-width: none; }
.order-ledger-table tbody tr { height: 61px; }
.order-ledger-table tbody tr:hover { background: var(--muted); }
.order-cell-note { margin-top: 4px; color: var(--muted-foreground); font-size: 12px; line-height: 18px; }
.order-ledger-empty { display: flex; flex-direction: column; align-items: center; gap: 8px; padding: 36px 20px; text-align: center; color: var(--muted-foreground); font-size: 14px; line-height: 22px; }
.order-empty-title { color: var(--foreground); font-weight: 600; }
.order-pagination { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 12px; margin-top: 16px; color: var(--muted-foreground); font-size: 13px; }
.order-pagination-actions { display: flex; align-items: center; gap: 8px; }
@media (max-width: 639px) {
  .order-filter-control { height: 44px; }
  .order-ledger :deep([data-slot='button']) { min-height: 44px; }
  .order-query-button { width: 100%; }
}
.order-form { border-top: 1px solid var(--border); margin-top: 1rem; padding-top: 1rem; }
.order-form fieldset { min-width:0; border: 0; display: grid; gap: 1rem; padding: 0; }
.order-links, .bom-quantity, .bom-choice, .bom-options li { display:flex; flex-wrap:wrap; align-items:center; gap:8px; }
.bom-choice { background:var(--muted); border-radius:var(--radius); padding:14px 16px; border-inline-start:4px solid var(--primary); }
.bom-choice > div { display:grid; gap:5px; flex:1 1 300px; overflow-wrap:anywhere; }
.bom-choice strong { font-size:17px; color:var(--primary); }
.bom-choice small { color:var(--muted-foreground); }
.bom-quantity { gap:16px; }
.bom-quantity label { display:flex; flex-direction:row; align-items:center; gap:10px; flex-wrap:wrap; }
.bom-quantity input { max-width:140px; }
.bom-options li { border-bottom:1px solid var(--border); padding:8px 0; }
.bom-options span { flex:1 1 240px; overflow-wrap:anywhere; }
.eta-row { display: flex; flex-wrap: wrap; gap: .75rem; padding: .75rem; background: var(--muted); }
pre { max-height: 24rem; overflow: auto; white-space: pre-wrap; word-break: break-word; }
.bom-window {
  width:min(700px, calc(100vw - 24px)); max-width:none; max-height:92dvh; padding:0;
  margin:auto; border:1px solid var(--border); border-radius:18px;
  color:var(--foreground); background:var(--card); box-shadow:0 25px 80px #00242b40;
}
.bom-window::backdrop { background:rgb(9 30 42 / 45%); }
.bom-window .order-form { display:grid; grid-template-rows:auto minmax(0,1fr) auto; max-height:90dvh; margin:0; padding:0; border:0; }
.bom-window h3 { padding:16px 20px; border-bottom:1px solid var(--border); font-size:18px; font-weight:650; }
.bom-window .order-form fieldset { overflow:auto; overscroll-behavior:contain; padding:16px 20px; gap:14px; }
.bom-window .order-links { border-top:1px solid var(--border); padding:12px 20px; justify-content:flex-end; }
.bom-window .order-links p { flex-basis:100%; }
.bom-window .order-toolbar { margin:0 0 10px; }
.bom-window .order-toolbar label { flex:1 1 220px; min-width:0; }
.bom-window .bom-options { max-height:30dvh; overflow:auto; }
.bom-window .bom-choice { align-items:center; }
.bom-window .bom-choice > div { min-width:0; }
.bom-window :is(input,textarea) { width:100%; min-width:0; }
.order-detail-link {
  color: var(--primary); font-weight: 600; text-decoration: underline; text-underline-offset: 3px;
  cursor: pointer; padding-block: 6px; min-height: 36px; max-width: 100%; overflow-wrap: anywhere;
}
.order-detail-link:hover { text-decoration-thickness: 2px; }
.order-detail-link:focus-visible { outline: 2px solid var(--ring); outline-offset: 2px; border-radius: 4px; }
.order-ledger-table .order-actions :deep(button) { font-size: 13px; padding-inline: 8px; }
@container ledger (max-width: 1150px) {
  .order-ledger-table { --cutting-cell-space: 9px 8px; }
  .order-ledger-table .order-reference { width: max(132px, 14cqi); }
  .order-ledger-table .order-status { width: max(134px, 14cqi); }
  .order-ledger-table th.order-actions { width: max(134px, 14cqi); }
  .order-ledger-table .order-name { width: max(144px, 14cqi); }
  .order-ledger-table .order-actions :deep(button) { padding-inline: 6px; }
}
@media(max-width:639px) {
  .bom-window .order-form fieldset { padding:12px; }
  .bom-window .order-links { padding:10px; }
  .bom-window h3 { padding:12px; }
}
@container ledger (max-width: 809px) {
  .order-ledger-table { min-width: 756px; }
  .order-ledger-table:has(.select-order) { min-width: 798px; }
  .order-ledger-table th.order-actions { width: 112px; }
  .order-ledger-table .order-actions { box-shadow: -1px 0 var(--border); }
  .order-detail-link { min-height: 44px; }
}
</style>
