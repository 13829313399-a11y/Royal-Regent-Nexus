<script setup lang="ts">
import CuttingDetailDialog from './CuttingDetailDialog.vue'
import StatusPill from '@/components/common/StatusPill.vue'
import SectionPanel from '@/components/common/SectionPanel.vue'
import { RefreshCw, Search } from '@lucide/vue'
import CuttingLedgerTable from './CuttingLedgerTable.vue'
import CuttingCorrections from './CuttingCorrections.vue'
import { Button } from '@/components/ui/button'
import { Drawer, DrawerContent, DrawerTitle, DrawerDescription } from '@/components/ui/drawer'
import { computed, inject, nextTick, onBeforeUnmount, onMounted, ref, useId } from 'vue'
import { RouterLink, onBeforeRouteLeave, routerKey, type LocationQueryRaw } from 'vue-router'
import { cuttingApi, errorMessage, type Access, type MasterRecord } from './api'
import { ordersApi, type CuttingOrder } from './ordersApi'
import { reportingApi, reportLabels, reportPermission, type ProductionInput, type ProductionView, type ReportAction, type ReportCommand, type ReportDocument, type ReportTask, type ReportKind, type TaskHandling } from './reportingApi'
import { CUTTING_BASE, CUTTING_FACTORY } from './navigation'
import type { ReportStatus, LedgerStatus } from './ordersApi'
import { orderProductName } from './orderDisplay'
import { carryWorkbenchOrigin, cuttingDestination, cuttingQueryDay, reportingTaskFilters, sameTaskFilters, useCuttingLocation, workbenchReturn, type ReportingView, type TaskFilters } from './location'
import { businessDay, type TaskRow } from './workspaceApi'
import CuttingLocationNotice from './CuttingLocationNotice.vue'
import CuttingHistoryPager from './CuttingHistoryPager.vue'
import CuttingTaskBoard from './CuttingTaskBoard.vue'
import CuttingSubnav from './CuttingSubnav.vue'
import CuttingWorkViews from './CuttingWorkViews.vue'
import CuttingPiecePaste from './CuttingPiecePaste.vue'
import CuttingOrderReceipt from './CuttingOrderReceipt.vue'
defineOptions({inheritAttrs:false})
const props=defineProps<{direct?:TaskHandling}>()
const emit=defineEmits<{ dismiss:[]; handled:[message:string,lineId:string,next?:TaskHandling,quantity?:number] }>()
const futurePlan=!!props.direct && props.direct.day>today()
const actualDay=ref(futurePlan?today():props.direct?.day??'')
const initial=!!props.direct && 'task_rows' in props.direct.row
const directRow=computed(()=>props.direct && 'task_id' in props.direct.row ? props.direct.row : undefined)
const isHandover=computed(()=>entry.value?.kind==='handover'&&!decision.value)
const firstTask=ref<ReportTask>()
const resources=ref<MasterRecord[]>([])
const resourceId=ref('')
const initialResource=computed(()=>resources.value.find(row=>row.id===resourceId.value))
const directTitle=computed(()=>{
  const target=props.direct
  if(!target)return '生产台账'
  if(target.kind==='daily')return originalRecord.value?'更正日报':editingExisting.value?'继续填报':'填报产量'
  return reportLabels[target.kind]
})
const formId = `cutting-reporting-${useId()}`
const fieldId = (name: string) => `${formId}-${name}`
const partField = (code: string, quantity: 'good' | 'rejected' | 'scrap') =>
  `part_${quantity}_${encodeURIComponent(code)}`

// Editable search text is applied only by an explicit query.
const appliedQuery=ref('')
const reportingView=ref<ReportingView>('records')
const recordOpen = ref(false)
const correctionsOpen=ref(false)
const ledgerChanged=ref(false)
const reportStatus=ref<ReportStatus>('unfinished')
const reportCounts=ref<Record<LedgerStatus,number>>()
const filters=[{id:'unfinished',label:'全部'},{id:'unreported',label:'未报产'},{id:'in_progress',label:'生产中'},{id:'awaiting_handover',label:'待交接'}] as const
const ledgers=[{id:'unfinished',label:'未完成订单'},{id:'completed',label:'已完成订单'}] as const
type Ledger = typeof ledgers[number]['id']
const activeLedger=computed<Ledger>(()=>reportStatus.value==='completed'?'completed':'unfinished')
const defaultStatus=computed(()=>changesOnly.value?'all':activeLedger.value)
const savedViews=new Map<Ledger,{text:string;keyword:string;status:ReportStatus;page:number}>()
function switchLedger(next:Ledger){
  if(ordersLoading.value||loading.value||activeLedger.value===next)return
  savedViews.set(activeLedger.value,{text:query.value,keyword:appliedQuery.value,status:reportStatus.value,page:page.value})
  const saved=savedViews.get(next)
  query.value=saved?.text??''
  appliedQuery.value=saved?.keyword??''
  reportStatus.value=saved?.status??next
  rows.value=[]
  reportCounts.value=undefined
  ordersLoaded.value=false
  void loadOrders(saved?.page??1)
}
function filterReports(status:ReportStatus){
  if(ordersLoading.value||loading.value)return
  reportStatus.value=status
  rows.value=[]
  ordersLoaded.value=false
  void loadOrders(1,true)
}
function closeRecord(){
  if(!discard())return
  entry.value=null
  decision.value=null
  recordOpen.value=false
  correctionsOpen.value=false
  if(ledgerChanged.value && orderListOpen.value)void loadOrders(page.value)
  ledgerChanged.value=false
  if(router){
    const query={...router.currentRoute.value.query}
    for(const key of ['line_id','focus_kind','focus_id','quick_report','quick_reported'])delete query[key]
    void replacePresentationQuery(query)
  }
  selected.value=null
  result.value=null
}
const orderListOpen=ref(false)
const changesOnly=ref(false), ordersLoading=ref(false), ordersLoaded=ref(false), ordersError=ref('')
const ordersPageNotice=ref('')
type OrdersTarget={ page:number; keyword:string; changesOnly:boolean; reportStatus:ReportStatus }
const failedOrdersTarget=ref<OrdersTarget>(), readingOrdersTarget=ref<OrdersTarget>()
const retryingOrders=ref(false)
const taskBoardDay=ref('')
let ordersGeneration=0
const reportingTabs=[{id:'records',label:'生产明细'},{id:'corrections',label:'更正记录'},{id:'tasks',label:'任务查询'},{id:'parts',label:'裁片配套'},{id:'external',label:'外发收回与验收'},{id:'handover',label:'交接与抽查'}]
function changeReportingView(value:string){
  correctionsOpen.value=value==='corrections'
  if(correctionsOpen.value)return
  // Switching views retains the mounted editor and its pending command.
  reportingView.value=value as ReportingView
  if(selected.value&&result.value)void persistOrderLocation(selected.value.line_id,result.value.as_of)
}

const access=ref<Access|null>(null), rows=ref<CuttingOrder[]>([]), selected=ref<CuttingOrder|null>(null), result=ref<ProductionView|null>(null)
const loading=ref(false), saving=ref(false), error=ref(''), notice=ref(''), needsLogin=ref(false)
const locationError = ref('')
const page=ref(1), total=ref(0), query=ref(''), asOf=ref('')
const entry=ref<ProductionInput|null>(null), documentId=ref(''), reason=ref(''), editingExisting=ref(false)
const decision=ref<ReportAction|null>(null), baseline=ref(''), frozenParts=ref<ReportTask['parts']>([])
const pending=ref<{id:string;action:ReportAction;body:ReportCommand;statisticsDate:string}|null>(null), uncertain=ref(false)
let alive=true, generation=0
const available=computed(()=>access.value?.enabled && access.value.orders_schema_ready && access.value.reporting_schema_ready)
const can=(permission:string)=>!!access.value?.permissions.includes(permission)
const dailyNote=ref(''), noteOpen=ref(false), noteInvalid=ref(false)
const noteField=ref<HTMLTextAreaElement>()
const stateSnapshot=()=>JSON.stringify([entry.value,reason.value,resourceId.value,dailyNote.value])
const unappliedPieces = ref(false)
const dirty=computed(()=>!!entry.value && (unappliedPieces.value || stateSnapshot()!==baseline.value))
const task=computed(()=>firstTask.value??result.value?.tasks.find(t=>t.task_id===entry.value?.task_id))
const quickDrawer=computed(()=>!props.direct&&!recordOpen.value&&router?.currentRoute.value.query.quick_report==='1')
const originalRecord=computed(()=>result.value?.documents.find(doc=>doc.document_id===documentId.value)?.posted)
const dailyCheck=computed(()=>{
  const e=entry.value, current=task.value
  if(!e || !current || e.kind!=='daily' || decision.value)return null
  const original=originalRecord.value?.data
  // A correction uses the production conditions frozen on that report.
  const basis=original?.context??current
  const supply=basis.actual_supply
  const unverified=!!basis.actual_review_pending || !supply
  const hasOutput=e.sets>0 || e.rejected>0 || e.scrap>0 || e.parts.some(p=>p.good>0||p.rejected>0||p.scrap>0)
  const early=!unverified && supply && e.day && e.day<supply && hasOutput
  const total=(current.reported_sets??current.balance?.produced??0)-(original?.entry.sets??0)+Number(e.sets)
  const excess=total-(original?.context.task_target??current.target_sets)
  const hints:string[]=[]
  if(unverified)hints.push(initial||current.unplanned?'未排期，领料情况未核定':'领料或前置条件未核定')
  if(excess>0)hints.push(`累计 ${total} 套，超出目标 ${excess} 套`)
  const exceptional=hints.length>0
  const label=original?(exceptional?'更正及异常说明':'更正原因'):exceptional?'异常说明':'备注（选填）'
  return {early:early?supply:null,hint:hints.join(' · '),exceptional,required:exceptional||!!original,label}
})
function resetDailyNote(note=''){
  dailyNote.value=note
  noteOpen.value=!!note
  noteInvalid.value=false
}
async function showNote(){
  noteOpen.value=true
  await nextTick()
  noteField.value?.focus()
}
const newReportsBlocked=computed(()=>!!selected.value?.needs_receipt||selected.value?.snapshot.status==='cancelled'||!!selected.value?.planning_summary?.published_stale)
const kindsFor=(t:ReportTask|undefined,mode:ProductionInput['mode'])=>Object.entries(reportLabels).filter(([kind])=>
  can(reportPermission(kind as ReportKind)) && (kind!=='daily'||!t?.historical) &&
  (!newReportsBlocked.value||kind!=='daily'&&!!t?.settlement_context) &&
  (kind!=='match'||mode==='parts') && (!['return','accept'].includes(kind)||(t?.settlement_context?.execution??t?.execution)==='outsourced'))
const kindOptions=computed(()=>kindsFor(task.value,entry.value?.mode||'sets'))
const noAction=ref('')
const unhanded=computed(()=>Math.max(0,(task.value?.balance?.completed??0)-(task.value?.balance?.handed??0)))
const summary=computed(()=>result.value?.summary)
const orderTitle = computed(() => {
  if (!selected.value || !result.value) return '生产记录'
  const snapshot = selected.value.snapshot
  const product = orderProductName(snapshot)
  return product === '未填写' ? String(snapshot.reference_no ?? '生产记录') : product
})
const statisticsDatePending=computed(()=>!!result.value && asOf.value!==result.value.as_of)
const clone=<T,>(value:T):T=>JSON.parse(JSON.stringify(value)) as T
function discard() {
  if(saving.value||pending.value){error.value='请先核对原操作结果，再离开或切换。';return false}
  return !dirty.value||window.confirm('有未保存的填数或更正内容，确定放弃？')
}
onBeforeRouteLeave(discard)
const router = inject(routerKey, undefined)
const presentationPaths = new Set<string>()
const location = useCuttingLocation(discard, () => {
  if (props.direct) return
  if (router && presentationPaths.delete(router.currentRoute.value.fullPath)) return
  void loadWorkspace()
}, path=>presentationPaths.has(path))
const originalTaskDay=computed(()=>location.value?.taskDay || location.value?.day ||
  taskBoardDay.value || cuttingQueryDay(router?.currentRoute.value.query.day))
const workbenchDestination=computed(()=>workbenchReturn(router?.currentRoute.value.query))
const ordersDestination=computed(()=>workbenchDestination.value??({path:`${CUTTING_BASE}/dashboard`,query:{
  factory:CUTTING_FACTORY, ...(originalTaskDay.value?{day:originalTaskDay.value}:{})
}}))
const returnTaskLabel=computed(()=>workbenchDestination.value?'返回原任务列表':'返回生产执行')
const planningDestination = computed(() => {
  const lineId = selected.value?.line_id ?? ''
  const month = location.value?.lineId === lineId ? location.value.month : undefined
  const target=cuttingDestination(lineId, month ?? '', 'planning')
  return {...target,query:{...target.query,...carryWorkbenchOrigin(router?.currentRoute.value.query),...(result.value?.as_of?{day:result.value.as_of}:{}),...(originalTaskDay.value?{task_day:originalTaskDay.value}:{})}}
})

async function persistOrderLocation(lineId: string, day: string, taskDay=originalTaskDay.value) {
  if (!router) return
  const route = router.currentRoute.value
  const query: LocationQueryRaw = { ...route.query, line_id: lineId, day }
  if (location.value?.lineId !== lineId) {
    for (const key of ['month', 'focus_kind', 'focus_id', 'task_query_day', 'task_q', 'task_execution', 'task_scope']) delete query[key]
  }
  if(recordOpen.value){delete query.quick_report;delete query.quick_reported}
  if(taskDay)query.task_day=taskDay
  if(reportingView.value==='records')delete query.reporting_view
  else query.reporting_view=reportingView.value
  await replacePresentationQuery(query)
}
async function replacePresentationQuery(query: LocationQueryRaw) {
  if (!router) return
  const route = router.currentRoute.value
  const destination = { path: route.path, query, hash: route.hash }
  const target = router.resolve(destination).fullPath
  if (target === route.fullPath || presentationPaths.has(target)) return
  presentationPaths.add(target)
  try {
    const failure = await router.replace(destination)
    if (failure) presentationPaths.delete(target)
  } catch {
    presentationPaths.delete(target)
  }
}
function taskQueryLoaded(filters: TaskFilters, lineId: unknown) {
  const route = router?.currentRoute.value
  if (!route || route.query.factory !== CUTTING_FACTORY || route.query.line_id !== lineId) return
  taskBoardDay.value = filters.day
  if (reportingView.value !== 'tasks' || (lineId && (selected.value?.line_id !== lineId || !result.value))) return
  if (sameTaskFilters(filters, reportingTaskFilters(route.query, businessDay()))) return
  const query: LocationQueryRaw = { ...route.query }
  if (lineId) query.task_query_day = filters.day
  else {
    query.day = filters.day
    delete query.task_query_day
  }
  query.task_q = filters.q || undefined
  query.task_execution = filters.execution || undefined
  query.task_scope = filters.scope === 'daily' ? undefined : filters.scope
  void replacePresentationQuery(query)
}
function beforeUnload(e:BeforeUnloadEvent){if(dirty.value||pending.value||saving.value){e.preventDefault();e.returnValue=''}}
onMounted(()=>{window.addEventListener('beforeunload',beforeUnload);void loadWorkspace()})
onBeforeUnmount(()=>{alive=false;generation++;ordersGeneration++;window.removeEventListener('beforeunload',beforeUnload)})
function fail(e:unknown){error.value=errorMessage(e);if((e as {response?:{status?:number}}).response?.status===401)needsLogin.value=true}
async function loadDirect(target:TaskHandling, request:number){
  const {row,kind}=target
  const day=actualDay.value
  noAction.value=''
  if(!can(reportPermission(kind))) { error.value='当前账号没有此项办理权限。';return }
  const order=await ordersApi.read(row.line_id)
  if(!alive||request!==generation)return
  if(!order.current||order.line_id!==row.line_id){error.value='订单已变更，请刷新任务。';return}
  if('task_rows' in row){
    const data=order.current.data
    if(order.needs_receipt || order.snapshot.status==='cancelled' || !data.bom || !('parts' in data.bom.data)
       || !data.target_sets || data.purchase_reconciliation_required || data.planning?.published || data.unplanned_task){
      error.value='订单或生产任务已变化，请刷新全部订单后核对。';return
    }
    const response=await reportingApi.read(row.line_id,day,1,order.current.version)
    if(!alive||request!==generation)return
    if(response.line_id!==row.line_id || response.version!==order.current.version || response.as_of!==day || response.tasks.some(t=>!t.historical)){
      error.value='订单在读取期间已更新，请重新读取。';return
    }
    const choices:MasterRecord[]=[]
    for(let page=1;;page++){
      const list=await cuttingApi.list('resource',page)
      if(!alive||request!==generation)return
      choices.push(...list.data.filter(r=>r.status==='active' && r.kind==='resource' && r.factory_id===CUTTING_FACTORY))
      if(!list.data.length||!list.page_size||page*list.page_size>=list.total)break
    }
    if(!choices.length){error.value='暂无有效裁床资源，请在基础资料中维护执行方。';return}
    resources.value=choices
    resourceId.value=choices.length===1?choices[0]!.id:''
    selected.value=order
    result.value=response
    asOf.value=day
    firstTask.value={task_id:crypto.randomUUID(),name:'未排期报产',execution:'internal',mode:null,
      plan_version:response.version,target_sets:data.target_sets,parts:data.bom.data.parts,historical:false,balance:null,unplanned:true}
    start(firstTask.value,'daily')
    return
  }
  const pinned=futurePlan?undefined:(kind==='daily'?row.daily_document_id:kind==='handover'?row.handover_draft_id:undefined)??undefined
  const response=!pinned && kind==='daily'
    ? await reportingApi.read(row.line_id,day,1,undefined,undefined,row.task_id)
    : await reportingApi.read(row.line_id,day,1,undefined,pinned)
  if(!alive||request!==generation)return
  const t=response.tasks.find(item=>item.task_id===row.task_id)
  if(response.version!==order.current.version){error.value='订单在读取期间已更新，请重新读取任务。';return}
  if(!t||response.line_id!==row.line_id||response.as_of!==day){
    error.value='未找到对应日期的任务，请刷新后重试。';return
  }
  selected.value=order
  result.value=response
  asOf.value=response.as_of
  // Downstream drafts also pin the reporting mode. Do not create one before production.
  if(kind!=='daily'){
    const b=t.balance
    if(!t.mode||!b) noAction.value='本任务尚无生效产量，请先提交产量。'
    else if(kind==='handover'&&b.completed<=b.handed)
      noAction.value=b.matchable>0?'暂无可交接套数，请先在生产台账办理裁片配套。':'可交接 0 套。请核对合格完成和已交接数量。'
    else if(kind==='return'&&b.claimed<=b.returned) noAction.value='暂无可收回数量，请核对外发报数和收回记录。'
    else if(kind==='accept'&&b.returned<=b.accepted+b.rejected) noAction.value='暂无待验收数量，请核对外发收回记录。'
    if(noAction.value)return
  }
  if(kind==='handover'){
    const draft=response.documents.find(d=>{
      const e=d.draft?.data.entry
      return !d.voided && (!pinned||d.document_id===pinned) && e?.kind==='handover' && e.task_id===t.task_id && e.day===day
    })
    if(draft?.posted){noAction.value='有交接更正草稿，请在生产台账核对原单。';return}
    if(draft){edit(draft);return}
    if(pinned){error.value='交接草稿已变更，请刷新任务。';return}
  }
  if(kind==='daily'){
    const original=pinned ?? response.daily_document_id
    const doc=response.documents.find(d=>{
      const e=(d.draft??d.posted)?.data.entry
      return !d.voided && (!original || d.document_id===original) && e?.kind==='daily' && e.task_id===t.task_id && e.day===day
    })
    // A new posting may have arrived while the production card was open.
    if(doc?.posted){error.value='该日报已生效，请在生产台账核对或更正原记录。';return}
    if(doc){edit(doc);return}
    if(original||(!futurePlan&&row.reported)){error.value='原日报已变更，请刷新任务或在生产台账核对原记录。';return}
    if(futurePlan && (t.balance?.completed??0)>=t.target_sets){noAction.value='任务已完成，可办理交接。';return}
  }
  if((t.historical&&!t.settlement_context)||!kindsFor(t,t.mode||'sets').some(([k])=>k===kind)){
    error.value='当前任务状态不支持此项操作，请核对订单和排期。';return
  }
  start(t,kind)
}

function changeActualDay(event:Event){
  const input=event.target as HTMLInputElement
  if(!input.value || input.value>today() || input.value===actualDay.value || !discard()){
    input.value=actualDay.value
    return
  }
  actualDay.value=input.value
  firstTask.value=undefined
  resourceId.value=''
  reason.value=''
  documentId.value=''
  editingExisting.value=false
  unappliedPieces.value=false
  noAction.value=''
  void loadWorkspace()
}
async function loadWorkspace(){
  const request=++generation;loading.value=true;error.value='';locationError.value='';selected.value=null;result.value=null;entry.value=null;asOf.value=''
  recordOpen.value=false
  correctionsOpen.value=false;ledgerChanged.value=false
  reportCounts.value=undefined;reportStatus.value='unfinished';changesOnly.value=false
  savedViews.clear();query.value='';appliedQuery.value='';page.value=1
  orderListOpen.value=false;ordersGeneration++;ordersLoading.value=false;ordersLoaded.value=false;rows.value=[]
  ordersError.value='';ordersPageNotice.value='';failedOrdersTarget.value=undefined;readingOrdersTarget.value=undefined;retryingOrders.value=false
  let locatingOrder = false
  try{
    const rights=await cuttingApi.access();if(!alive||request!==generation)return
    access.value=rights;needsLogin.value=false;if(!available.value)return
    if(props.direct){await loadDirect(props.direct,request);return}
    const target=location.value
    if(target){
      locatingOrder = true
      reportingView.value = target.reportingView ?? 'records'
      const order=await ordersApi.read(target.lineId);if(!alive||request!==generation)return
      if (!order.current) {
        locationError.value = '关联订单尚未签收，请先在排期区核对。'
        return
      }
      await select(order);return
    }
    reportingView.value=router?.currentRoute.value.query.reporting_view==='tasks'?'tasks':'records'
    if(reportingView.value==='records'){
      const params=router?.currentRoute.value.query
      if(params?.changes_only==='1')void showOrders(true,typeof params.q==='string'?params.q:'')
      else {orderListOpen.value=true;void loadOrders(1)}
    }
  }catch(e){
    if (alive && request === generation) {
      if (locatingOrder && (e as { response?: { status?: number } }).response?.status !== 401) {
        locationError.value = errorMessage(e)
      } else {
        access.value = null
        fail(e)
      }
    }
  }
  finally{if(alive&&request===generation)loading.value=false}
}
function orderTargetLabel(target:OrdersTarget){
  const label=ledgers.find(item=>item.id===target.reportStatus)?.label ?? filters.find(item=>item.id===target.reportStatus)?.label
  return `${target.changesOnly?'待确认订单':label??'全部订单'} · 订单／货号 ${target.keyword||'全部'} · 第 ${target.page} 页`
}
function loadOrders(nextPage=1,apply=false){
  if(apply&&appliedQuery.value!==query.value){
    reportCounts.value=undefined
    appliedQuery.value=query.value
    rows.value=[];ordersLoaded.value=false
  }
  return readOrders({page:nextPage,keyword:appliedQuery.value,changesOnly:changesOnly.value,reportStatus:reportStatus.value})
}
async function readOrders(requested:OrdersTarget, retry=false, focusOrigin?:Element|null){
  let target=requested
  const request=++ordersGeneration
  ordersLoading.value=true;ordersError.value='';ordersPageNotice.value=''
  readingOrdersTarget.value=target;retryingOrders.value=retry
  if(!retry)failedOrdersTarget.value=undefined
  try{
    let response=await ordersApi.list(target.page,target.keyword,'','',target.changesOnly,undefined,target.reportStatus)
    if(!alive||request!==ordersGeneration)return
    if(target.page>Math.max(1,Math.ceil(response.total/response.page_size))){
      target={...target,page:1};readingOrdersTarget.value=target
      ordersPageNotice.value=`原第 ${requested.page} 页超出范围，正在按原条件读取第 1 页。`
      response=await ordersApi.list(target.page,target.keyword,'','',target.changesOnly,undefined,target.reportStatus)
      if(!alive||request!==ordersGeneration)return
      ordersPageNotice.value=`原第 ${requested.page} 页超出范围，已按原条件返回第 1 页。`
    }
    reportCounts.value=response.ledger_counts
    rows.value=response.data;total.value=response.total;page.value=response.page;ordersLoaded.value=true
    failedOrdersTarget.value=undefined
  }catch(e){
    if(alive&&request===ordersGeneration){
      ordersError.value=errorMessage(e)
      const status=(e as {response?:{status?:number}}).response?.status
      if(status===401||status===403){
        rows.value=[];total.value=0;ordersLoaded.value=false;reportCounts.value=undefined;failedOrdersTarget.value=undefined
        if(status===401)needsLogin.value=true
        if(status===403)window.dispatchEvent(new Event('cutting-authorization-recheck'))
      }else{
        failedOrdersTarget.value=target
        if(target.page!==requested.page)ordersPageNotice.value=`原第 ${requested.page} 页超出范围，第 1 页读取未完成。`
      }
    }
  }finally{
    if(alive&&request===ordersGeneration){
      ordersLoading.value=false;readingOrdersTarget.value=undefined;retryingOrders.value=false
      if(focusOrigin&&document.activeElement===focusOrigin){
        await nextTick()
        if(alive&&request===ordersGeneration&&orderListOpen.value&&
           (document.activeElement===focusOrigin||document.activeElement===document.body)){
          document.getElementById(fieldId(failedOrdersTarget.value?'orders_retry':'orders_pager'))?.focus()
        }
      }
    }
  }
}
function turnOrdersPage(nextPage:number,event:MouseEvent){
  if(loading.value||ordersLoading.value||ordersError.value)return
  void readOrders({page:nextPage,keyword:appliedQuery.value,changesOnly:changesOnly.value,reportStatus:reportStatus.value},false,
    document.activeElement===event.currentTarget?document.activeElement:undefined)
}
function retryOrders(event:MouseEvent){
  if(ordersLoading.value||!failedOrdersTarget.value)return
  void readOrders(failedOrdersTarget.value,true,document.activeElement===event.currentTarget?document.activeElement:undefined)
}
async function showOrders(onlyChanges=false,keyword=''){
  const newScope=changesOnly.value!==onlyChanges||onlyChanges&&keyword!==appliedQuery.value
  changesOnly.value=onlyChanges
  if(newScope){savedViews.clear();reportCounts.value=undefined;reportStatus.value=onlyChanges?'all':'unfinished';query.value=keyword;appliedQuery.value=keyword;rows.value=[];ordersLoaded.value=false}
  orderListOpen.value=true
  void loadOrders(newScope||onlyChanges?1:page.value)
  await nextTick()
  if(alive&&orderListOpen.value)document.getElementById(fieldId('order_query'))?.focus({preventScroll:!onlyChanges})
}
function closeOrders(){
  if(loading.value||!selected.value&&reportingView.value==='records')return
  orderListOpen.value=false
  void nextTick(()=>document.getElementById(fieldId('orders_toggle'))?.focus({preventScroll:true}))
}
async function select(row: CuttingOrder, intent: 'select' | 'statistics' | 'recover' = 'select') {
  if(!discard())return
  const refreshStatistics = intent === 'statistics'
  const target = location.value
  const sameOrder = selected.value?.line_id === row.line_id
  const targetDay = target?.lineId === row.line_id ? target.day : undefined
  const day = refreshStatistics ? (asOf.value || undefined) : ((sameOrder ? result.value?.as_of : undefined) ?? targetDay)
  if (!sameOrder) asOf.value = ''
  const request=++generation;selected.value=row;entry.value=null;error.value='';notice.value='';loading.value=true
  if (!refreshStatistics) result.value = null
  try {
    const documentId = target?.lineId === row.line_id && target.kind === 'report' ? target.id : undefined
    const response = target?.kind==='task' && target.lineId===row.line_id && intent==='select'
      ? await reportingApi.read(row.line_id,day,1,undefined,undefined,target.id)
      : await reportingApi.read(row.line_id, day, 1, undefined, documentId)
    if (!alive || request !== generation) return
    result.value = response
    if(intent==='select'&&!orderListOpen.value&&router?.currentRoute.value.query.quick_report==='1'&&target?.id){
      const directDoc=target.kind==='report'?response.documents.find(doc=>doc.document_id===target.id):undefined
      const directEntry=directDoc&&(directDoc.draft??directDoc.posted)?.data.entry
      const matchingTask=response.tasks.find(item=>item.task_id===(directEntry?.task_id??(target.kind==='task'?target.id:undefined)))
      if(matchingTask){
        const existing=directDoc??response.documents.find(doc=>!doc.voided&&(doc.draft??doc.posted)?.data.entry.kind==='daily'&&(doc.draft??doc.posted)?.data.entry.task_id===matchingTask.task_id&&(doc.draft??doc.posted)?.data.entry.day===response.as_of)
        if(existing&&can(reportPermission('daily')))edit(existing)
        else if(can(reportPermission('daily'))&&router.currentRoute.value.query.quick_reported==='1')notice.value='该任务当日已有日报，请定位原记录后更正，不能另建重复日报。'
        else start(matchingTask)
      }
    }
    if (intent !== 'recover') asOf.value = response.as_of
    needsLogin.value = false
    if (refreshStatistics) {
      await persistOrderLocation(row.line_id, response.as_of)
    }
    return true
  } catch (e) {
    if (alive && request === generation) {
      fail(e)
      const status = (e as { response?: { status?: number } }).response?.status
      if (status === 401 || status === 403 || status === 404) result.value = null
    }
  } finally {
    if (alive && request === generation) loading.value = false
  }
}
async function openOrder(row: CuttingOrder) {
  const taskDay=(reportingView.value==='tasks'?taskBoardDay.value:'')||originalTaskDay.value||businessDay()
  if (await select(row) && selected.value?.line_id === row.line_id && result.value) {
    correctionsOpen.value=false
    recordOpen.value = true
    if (reportingView.value === 'tasks') reportingView.value='records'
    if(alive&&selected.value?.line_id===row.line_id&&result.value)await persistOrderLocation(row.line_id,result.value.as_of,taskDay)
  }
}

async function historyPage(next:number){
  if(!selected.value||!result.value||loading.value||saving.value||pending.value)return
  const request=++generation;loading.value=true;error.value=''
  try{
    const response=await reportingApi.read(selected.value.line_id,result.value.as_of,next,result.value.version)
    if(alive&&request===generation)result.value=response
  }catch(e){
    if(alive&&request===generation){
      fail(e)
      const status=(e as {response?:{status?:number}}).response?.status
      if(status===401||status===403){result.value=null;entry.value=null}
    }
  }finally{if(alive&&request===generation)loading.value=false}
}
function today(){return new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Shanghai',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date())}
function start(t:ReportTask, requested?:ReportKind){
  if(!discard())return
  const mode=t.mode||(reportingView.value==='parts'?'parts':'sets')
  const preferred=requested??(t.historical||reportingView.value==='handover'?'handover':reportingView.value==='external'?(can('return_write')?'return':'accept'):'daily')
  const options=kindsFor(t,mode)
  const kind=(options.find(([key])=>key===preferred)||options[0])?.[0] as ReportKind|undefined
  if(!kind || (requested && kind!==requested))return
  entry.value={task_id:t.task_id,plan_version:t.plan_version,day:result.value?.as_of||today(),mode,kind,sets:0,rejected:0,scrap:0,parts:[],evidence:'',exception_reason:''}
  frozenParts.value=clone(t.parts);documentId.value=crypto.randomUUID();reason.value='';editingExisting.value=false;decision.value=null
  resetDailyNote()
  normalize()
  if(props.direct&&kind==='handover')entry.value.sets=unhanded.value
  baseline.value=stateSnapshot()
}
function edit(doc:ReportDocument, action:ReportAction|null=null){
  if(!discard())return
  const source=action==='discard'?doc.draft:action?doc.posted:(doc.draft||doc.posted)
  if(!source)return
  entry.value=clone(source.data.entry);frozenParts.value=clone(source.data.context.parts);documentId.value=doc.document_id
  const draft=!action && source.data.entry.kind==='daily' ? doc.draft : null
  resetDailyNote(draft ? (doc.posted ? draft.reason : draft.data.entry.exception_reason || draft.data.entry.evidence) : '')
  reason.value='';editingExisting.value=true;decision.value=action;baseline.value=stateSnapshot()
}
function normalize(){
  if(!entry.value)return
  const e=entry.value
  if(!editingExisting.value&&!kindOptions.value.some(([kind])=>kind===e.kind)){
    const first=kindOptions.value[0]?.[0] as ReportKind|undefined
    if(first)e.kind=first
  }
  const settlement=task.value?.settlement_context
  if(!editingExisting.value && task.value){
    e.plan_version=e.kind!=='daily'&&settlement?settlement.plan_version:task.value.plan_version
    frozenParts.value=clone(e.kind!=='daily'&&settlement?settlement.parts:task.value.parts)
  }
  if(e.kind!=='handover' && e.handover_exception){
    delete e.handover_exception
    e.exception_reason=''
  }
  e.sets=0;e.rejected=0;e.scrap=0
  e.parts=e.kind==='daily'&&e.mode==='parts'?frozenParts.value.map(p=>({code:p.code,good:0,rejected:0,scrap:0})):[]
}
function cancel(){
  if(!discard())return
  entry.value=null
  decision.value=null
  if(props.direct)emit('dismiss')
}
function completed(action:ReportAction,response?:ProductionView,submitted?:ProductionInput){
  if(!props.direct)return
  const {row}=props.direct
  const t=response?.tasks.find(t=>t.task_id===submitted?.task_id)
  const balance=t?.balance
  const quantity=(balance?.completed??0)-(balance?.handed??0)
  const text=row.order_no+' · '+actualDay.value+' · '+directTitle.value+(action==='save'?'已保存草稿，未计入实绩。':submitted?.kind==='handover'?'已发出，待下道签收。':'已提交生效。')
  if(action==='post' && (submitted?.kind==='daily'||submitted?.kind==='accept') && t && quantity>0 && can('handover_write')){
    const taskRow:TaskRow='task_id' in row ? row : {
      line_id:row.line_id,customer:row.customer,item_no:row.item_no,order_no:row.order_no,
      task_id:t.task_id,task_name:t.name,resource_name:initialResource.value?.data.name??'',execution:t.execution,
      planned:0,reported:true,has_fact:true,day_completed:response!.summary.day_completed,day_handed:response!.summary.day_handed,
      completed:balance!.completed,handed:balance!.handed,target_sets:t.target_sets,returned:balance!.returned,
      accepted:balance!.accepted,historical:t.historical,reasons:[]
    }
    emit('handled',text,row.line_id,{row:taskRow,day:actualDay.value,kind:'handover'},quantity)
  } else emit('handled',text,row.line_id)
}
async function submit(action:ReportAction){
  if(saving.value || unappliedPieces.value)return
  if(!pending.value){
    if(!selected.value||!result.value||!entry.value)return
    if(!can(action==='review'?'report_review':reportPermission(entry.value.kind))){error.value='没有此业务类型的操作权限。';return}
    let first:ReportCommand['initial_resource']
    if(initial){
      const resource=initialResource.value
      if(!resource||action!=='post'){error.value='请选择执行方后提交产量。';return}
      const e=entry.value
      if(!(e.sets+e.rejected+e.scrap>0 || e.parts.some(p=>p.good+p.rejected+p.scrap>0))){
        error.value='首次开工请填写实际产量。';return
      }
      first={id:resource.id,version:resource.version}
    }
    const submitted=clone(entry.value)
    let actionReason=reason.value.trim()
    const check=dailyCheck.value
    if(check){
      const note=dailyNote.value.trim()
      if(check.required && !note){noteInvalid.value=true;await showNote();return}
      actionReason=originalRecord.value?note:''
      if(!originalRecord.value && !check.exceptional)submitted.evidence=note
      submitted.exception_reason=check.exceptional?note:''
    }else if(isHandover.value){
      if(!Number.isInteger(submitted.sets)||submitted.sets<=0||(props.direct&&submitted.sets>unhanded.value)){
        error.value='交接数量须为正整数且不能超过可交接套数。';return
      }
      if(originalRecord.value){
        if(!actionReason){error.value='请填写更正原因。';return}
      }else{
        actionReason=''
        if(submitted.handover_exception&&!submitted.exception_reason.trim()){error.value='请填写异常原因。';return}
        if(!submitted.handover_exception)submitted.exception_reason=''
      }
    }else if(!actionReason){error.value='请填写本次提交、更正或抽查说明。';return}
    pending.value={id:selected.value.line_id,action,statisticsDate:result.value.as_of,body:{factory_id:CUTTING_FACTORY,operation_id:crypto.randomUUID(),expected_version:result.value.version,
      document_id:documentId.value,reason:actionReason,...(first?{initial_resource:first}:{}),...(action==='save'||action==='post'?{entry:submitted}:{})}}
    uncertain.value=false
  }
  generation++;loading.value=false;saving.value=true;error.value=''
  try{
    const operation = pending.value
    const response = await reportingApi.command(operation.id, operation.action, operation.body, operation.statisticsDate)
    if (!alive) return
    result.value=response;pending.value=null;uncertain.value=false;needsLogin.value=false;entry.value=null;decision.value=null
    ledgerChanged.value=true
    completed(operation.action,response,operation.body.entry)
    notice.value='操作已保存。生效记录计入实绩，草稿不计产量；原版本可在历史中查看。'
  }catch(e){if(!alive)return;fail(e);const status=(e as {response?:{status?:number}}).response?.status
    if(status&&status>=400&&status<500&&status!==401)needsLogin.value=false
    if(!status||status>=500||status===408)uncertain.value=true
    if(!uncertain.value&&status&&status>=400&&status<500&&status!==401&&status!==408)pending.value=null
  }finally{saving.value=false}
}
async function recover(){
  if(!pending.value||saving.value)return
  saving.value=true;error.value=''
  try{
    const originalAction=pending.value.action
    const answer=await reportingApi.recover(pending.value.id,pending.value.action,pending.value.body);if(!alive)return
    pending.value=null;uncertain.value=false;needsLogin.value=false
    if(answer.state==='committed'){
      entry.value=null;decision.value=null;saving.value=false
      if(props.direct){completed(originalAction);return}
      ledgerChanged.value=true
      if(selected.value)await select(selected.value, 'recover')
      if (alive) notice.value = result.value ? '已核实原操作成功，已重新读取原截止日期的实绩。' : '已核实原操作成功，请重新读取实绩。'
    }
    else notice.value='已确认原操作未执行并停止；草稿保留，可修改后重新提交。'
  }catch(e){if(alive)fail(e)}finally{saving.value=false}
}
const effectiveEntry=(d:ReportDocument)=>(d.posted||d.draft||d.history[0])!.data.entry
</script>

<template>
  <CuttingDetailDialog :inline="!direct" :title="directTitle" :busy="saving||!!pending" compact
    :subtitle="direct ? [direct.row.order_no,direct.row.item_no,directRow?.task_name??'未排期',futurePlan?`计划 ${direct.day}`:direct.day].join(' · ') : undefined" @close="cancel">
  <section class="cutting-master reporting-page" :class="direct?'direct-report':'cutting-page cutting-review-page'">
    <template v-if="!direct">
    <CuttingLocationNotice :location="location" :selected-id="result?selected?.line_id:undefined" />
    <CuttingWorkViews active="history" />
    <header class="ledger-heading">
      <h1>生产台账</h1>
      <div v-if="orderListOpen&&!changesOnly" class="ledger-switch" role="group" aria-label="订单完成状态">
        <button v-for="item in ledgers" :key="item.id" type="button" :aria-pressed="activeLedger===item.id"
          :aria-disabled="ordersLoading||loading" @click="switchLedger(item.id)">
          {{item.label}} <strong v-if="reportCounts&&!appliedQuery">{{reportCounts[item.id]}}</strong>
        </button>
      </div>
      <template v-if="available&&!needsLogin&&!locationError">
        <Button v-if="orderListOpen" type="button" variant="ghost" :disabled="ordersLoading||saving||!!pending" @click="loadOrders(page)">
          <RefreshCw :size="16" aria-hidden="true"/>刷新
        </Button>
        <Button v-else :id="fieldId('orders_toggle')" type="button" @click="showOrders()">选择生产订单</Button>
      </template>
    </header>
    </template>
    <template v-if="!recordOpen || needsLogin || !available">
    <p v-if="error" role="alert" class="cutting-error">{{ error }}</p><p v-if="notice" role="status">{{ notice }}</p>
    <p v-if="loading" role="status">正在读取生产记录…</p>
    <label v-if="futurePlan && available && !needsLogin" class="actual-production-day">实际业务日期
      <input name="actual_day" type="date" :value="actualDay" :max="today()" required
        :disabled="loading||saving||!!pending" @change="changeActualDay" />
    </label>
    <p v-if="direct&&noAction" class="cutting-notice" role="status">{{noAction}}</p>
    <Button v-if="direct&&noAction" type="button" variant="outline" @click="cancel">返回生产执行</Button>
    <Button v-if="direct&&error&&!entry&&!loading&&!needsLogin&&!pending" variant="outline" @click="loadWorkspace">重新读取任务</Button>
    <div v-if="needsLogin"><p>登录已失效，填报内容暂时隐藏。请在新标签页重新登录，再重试或核对原操作。</p><a href="/login" target="_blank" rel="noopener">重新登录</a></div>
    <div v-if="pending" class="cutting-master-actions"><Button variant="outline" :disabled="saving" @click="submit(pending.action)">重试原操作</Button><Button variant="outline" :disabled="saving" @click="recover">核对保存结果／停止未执行操作</Button></div>
    </template>
    <p v-if="!loading&&access&&!available&&!needsLogin">生产台账尚未启用。请联系管理员核对裁床填报权限。</p>
    <SectionPanel v-if="locationError" title="无法定位关联订单" class="cutting-content-panel">
      <p role="alert" class="cutting-error">{{ locationError }}</p>
      <template #action><Button as-child variant="outline"><RouterLink :to="ordersDestination">{{returnTaskLabel}}</RouterLink></Button></template>
    </SectionPanel>
    <template v-else-if="available&&!needsLogin">
      <div class="report-workspace">
        <section v-if="!direct" :id="fieldId('orders')" v-show="orderListOpen" aria-label="生产台账订单" class="cutting-panel report-orders" @keydown.esc.stop="closeOrders">
          <div v-if="changesOnly||(!recordOpen&&((selected&&result)||reportingView==='tasks'))" class="cutting-master-actions">
            <template v-if="changesOnly"><strong>订单变更待确认</strong><Button variant="outline" @click="showOrders()">查看全部订单</Button></template>
            <Button v-if="selected||reportingView==='tasks'" variant="outline" @click="closeOrders">收起</Button>
          </div>
          <div class="report-orders-body">
            <div class="ledger-tools">
              <div v-if="!changesOnly&&activeLedger==='unfinished'" class="ledger-filters" role="group" aria-label="报产状态">
                <button v-for="item in filters" :key="item.id" type="button" :aria-pressed="reportStatus===item.id"
                  :aria-disabled="ordersLoading||loading" @click="filterReports(item.id)">{{item.label}} <strong>{{reportCounts?.[item.id] ?? '—'}}</strong></button>
              </div>
              <form class="report-order-filter" role="search" @submit.prevent="!loading&&loadOrders(1,true)">
                <label :for="fieldId('order_query')">
                  <Search :size="16" aria-hidden="true"/>
                  <input :id="fieldId('order_query')" name="order_query" v-model="query" type="search" placeholder="订单号 / 货号" aria-label="订单号 / 货号" maxlength="80" />
                </label>
                <Button type="submit" :disabled="ordersLoading||loading">查询</Button>
              </form>
            </div>
          <p v-if="readingOrdersTarget" role="status">{{retryingOrders?'正在重试':'正在读取'}}{{orderTargetLabel(readingOrdersTarget)}}…</p>
          <p v-if="ordersPageNotice" role="status" class="cutting-muted">{{ordersPageNotice}}</p>
          <div v-if="ordersError || (retryingOrders&&failedOrdersTarget)" class="cutting-error">
            <p v-if="ordersError" role="alert">{{ordersError}} <span v-if="failedOrdersTarget">读取目标：{{orderTargetLabel(failedOrdersTarget)}}。</span></p>
            <Button v-if="failedOrdersTarget" :id="fieldId('orders_retry')" variant="outline" :aria-disabled="ordersLoading" @click="retryOrders">按原条件重试</Button>
          </div>
          <p v-if="ordersLoaded&&(ordersLoading||ordersError)" role="status" class="cutting-muted">当前显示上次成功读取的第 {{page}} 页，共 {{total}} 条。{{ordersError?'本次读取失败，重试成功后更新。':'正在读取新结果。'}}</p>
          <CuttingLedgerTable v-if="rows.length" :rows="rows" :selected-id="selected?.line_id"
            :disabled="saving||!!pending||ordersLoading||!!ordersError" @open="openOrder" />
          <p v-if="!rows.length&&ordersLoaded&&!ordersLoading&&!ordersError" class="cutting-no-records">{{total?'当前页未读取到订单，请重新查询。':appliedQuery||reportStatus!==defaultStatus?'当前筛选范围无匹配订单。':changesOnly?'当前没有待确认的订单变更。':activeLedger==='completed'?'暂无已完成订单。':'暂无未完成订单。'}}<Button v-if="appliedQuery||reportStatus!==defaultStatus" variant="outline" @click="query='';filterReports(defaultStatus)">清除筛选</Button></p>
          <nav v-if="ordersLoaded" class="cutting-pagination" aria-label="生产台账订单分页">
            <span :id="fieldId('orders_pager')" tabindex="-1" aria-live="polite">第 {{ page }} 页 · 共 {{ total }} 条</span>
            <div class="cutting-master-actions">
              <Button variant="outline" :disabled="page<=1" :aria-disabled="page<=1||ordersLoading||!!ordersError" @click="turnOrdersPage(page-1,$event)">上一页</Button>
              <Button variant="outline" :disabled="page*50>=total" :aria-disabled="page*50>=total||ordersLoading||!!ordersError" @click="turnOrdersPage(page+1,$event)">下一页</Button>
            </div>
          </nav>
          </div>
        </section>
        <CuttingDetailDialog :inline="!recordOpen" title="生产记录" :subtitle="[selected?.snapshot.reference_no,orderTitle].filter(Boolean).join(' · ')" :busy="saving || !!pending || loading" @close="closeRecord">
          <template v-if="recordOpen">
    <p v-if="error" role="alert" class="cutting-error">{{ error }}</p><p v-if="notice" role="status">{{ notice }}</p>
    <p v-if="loading" role="status">正在读取生产记录…</p>
    <div v-if="needsLogin"><p>登录已失效，填报内容暂时隐藏。请在新标签页重新登录，再重试或核对原操作。</p><a href="/login" target="_blank" rel="noopener">重新登录</a></div>
    <div v-if="pending" class="cutting-master-actions"><Button variant="outline" :disabled="saving" @click="submit(pending.action)">重试原操作</Button><Button variant="outline" :disabled="saving" @click="recover">核对保存结果／停止未执行操作</Button></div>
          </template>
        <CuttingSubnav v-if="selected&&!direct" :model-value="correctionsOpen?'corrections':reportingView" :items="reportingTabs" label="生产台账工作视图" @update:model-value="changeReportingView" />
        <CuttingCorrections v-if="correctionsOpen&&result&&selected" :line-id="selected.line_id" :version="result.version" />
        <CuttingTaskBoard v-if="!direct&&reportingView==='tasks'" v-show="!correctionsOpen" cards reporting :permissions="access?.permissions" @loaded-query="taskQueryLoaded">
          <template #order-changes="{ count, query: keyword }"><Button variant="outline" size="sm" @click="showOrders(true,keyword)"><StatusPill :label="`订单变更待确认 · ${count} 笔`" tone="amber" compact /></Button></template>
        </CuttingTaskBoard>
        <SectionPanel v-if="direct?entry:(!orderListOpen||selected)" v-show="!correctionsOpen&&(reportingView!=='tasks'||!!entry||!!pending)" class="cutting-content-panel report-main" :title="direct?directRow?.resource_name??'首次报产':orderTitle">
          <template v-if="!direct&&selected&&result" #action><div class="cutting-master-actions"><Button as-child variant="outline"><RouterLink :to="ordersDestination">{{returnTaskLabel}}</RouterLink></Button><Button as-child variant="outline"><RouterLink :to="planningDestination">返回该订单排期</RouterLink></Button></div></template>
          <div v-if="!direct&&selected&&result&&summary" class="report-detail">
            <p class="report-order-meta">{{ selected.snapshot.reference_no }} · 货号 {{ selected.snapshot.product_no }}</p>
            <details v-if="selected.current?.data.receipt?.mode==='note_only'" class="report-order-evidence">
              <summary>已接收备注对照</summary>
              <CuttingOrderReceipt :receipt="selected.current.data.receipt" :record-version="selected.current.version" />
            </details>
            <p v-if="selected.needs_receipt" class="cutting-notice">订单变更待裁床确认。可追溯原记录，请先在生产排期确认新版本，再按有效计划填写新日报。</p>
            <p v-else-if="selected.planning_summary?.published_stale" class="cutting-notice">计划依据已变更。请在生产排期复核并重新发布，再填写新日报。</p>
        <form class="report-statistics-filter" @submit.prevent="select(selected!, 'statistics')"><label :for="fieldId('statistics_date')">统计截至日期<input :id="fieldId('statistics_date')" name="statistics_date" v-model="asOf" type="date" :max="today()" :disabled="loading||saving||!!pending" /></label><Button variant="outline" :disabled="loading||saving||!!pending">刷新统计</Button></form>
        <p v-if="statisticsDatePending" role="status">日期尚未应用。当前统计及新填报的默认日期仍为 {{ result.as_of }}。</p>
            <dl class="report-totals">
              <div><dt>订单总套数</dt><dd>{{ summary.order_sets ?? '待核定' }} <small v-if="summary.order_sets!=null">套</small></dd></div>
              <div><dt>合格完成</dt><dd>{{ summary.completed }} <small>套</small></dd></div>
              <div><dt>实际交数</dt><dd>{{ summary.actual_delivery }} <small>套</small></dd></div>
              <div><dt>未完成</dt><dd>{{ summary.remaining ?? '待核定' }} <small v-if="summary.remaining!=null">套</small></dd></div>
            </dl>
            <details class="report-statistics-details">
              <summary>统计明细</summary>
              <p>截至 {{ result.as_of }}</p>
              <p>当日完成／交接 {{ summary.day_completed }}／{{ summary.day_handed }} 套 · 待交接 {{ summary.completed_unhanded }} 套 · 累计计划差额（交接−计划）{{ summary.plan_difference }} 套</p>
              <div class="cutting-table-scroll" tabindex="0" role="region" aria-label="月度汇总，可横向滚动"><table><thead><tr><th>月份</th><th>计划</th><th>完成</th><th>交接</th></tr></thead><tbody><tr v-for="(m,month) in summary.months" :key="month"><td>{{ month }}</td><td>{{ m.planned }}</td><td>{{ m.completed }}</td><td>{{ m.handed }}</td></tr></tbody></table></div>
            </details>
          </div>
          <p v-if="!direct&&!orderListOpen&&!result&&reportingView!=='tasks'&&!loading&&!error" class="cutting-no-records">请选择生产订单，查看任务与生产记录。</p>
          <div v-if="selected&&result" v-show="reportingView!=='tasks'||!!entry||!!pending" class="report-detail">
        <details v-if="!direct" class="task-history" :open="reportingView!=='records'">
        <summary>执行任务与补录</summary>
        <p v-if="reportingView==='parts'">仅列按裁片核套或尚未确定报数方式的任务；已固定直接报套的任务不能改用裁片核套。</p>
        <div v-for="t in result.tasks" v-show="(reportingView!=='external'||(t.settlement_context?.execution??t.execution)==='outsourced')&&(reportingView!=='parts'||t.mode!=='sets')" :key="t.task_id" :data-cutting-task="t.task_id" class="cutting-master-line">
          <div class="report-task-heading">
            <div>
              <h4>{{ t.name }} · {{ t.execution==='internal'?'本厂':'外发' }} <StatusPill :label="t.mode==='parts'?'按裁片核套':t.mode==='sets'?'直接报完整套数':'首次填报时确定'" compact /></h4>
              <p>{{ t.historical?'历史任务':t.unplanned?'未排期报产':'计划 V'+t.plan_version }} · 目标 {{ t.target_sets }} 套</p>
            </div>
            <Button v-if="(!t.historical||t.settlement_context)&&kindsFor(t,t.mode||'sets').length" :disabled="loading||saving||!!pending" @click="start(t)">{{ t.historical?'办理历史余额':'填报此任务' }}</Button>
          </div>
          <p v-if="t.settlement_context">以下实绩余额归属：{{ t.settlement_context.resource_name }} · {{ t.settlement_context.execution==='outsourced'?'外发':'本厂' }} · 冻结 BOM V{{ t.settlement_context.bom_version }}<template v-if="!t.settlement_context.unplanned">／计划 V{{ t.settlement_context.plan_version }}</template>。计划变更不转移原执行方的数量。</p>
          <div class="report-task-balance">
            <span>合格完成 <strong>{{ t.balance?.completed ?? 0 }}</strong> 套</span>
            <span>已交接 <strong>{{ t.balance?.handed ?? 0 }}</strong> 套</span>
            <span v-if="t.mode!=='sets'">可新增核套 <strong>{{ t.balance?.matchable ?? 0 }}</strong> 套</span>
            <template v-if="t.mode==='parts'">
              <span v-for="p in (t.settlement_context?.parts??t.parts)" :key="p.code">{{ p.name }}余 <strong>{{ t.balance?.loose[p.code]??0 }}</strong> 片（不良 {{ t.balance?.part_rejected[p.code]??0 }}／报废 {{ t.balance?.part_scrap[p.code]??0 }}）</span>
            </template>
          </div>
          <p v-if="(t.settlement_context?.execution??t.execution)==='outsourced'">外厂报称 {{ t.balance?.claimed ?? 0 }} · 实收 {{ t.balance?.returned ?? 0 }} · 验收合格 {{ t.balance?.accepted ?? 0 }} · 不合格 {{ t.balance?.rejected ?? 0 }} · 待验 {{ (t.balance?.returned??0)-(t.balance?.accepted??0)-(t.balance?.rejected??0) }}</p>
        </div>
        <p v-if="!result.tasks.length">暂无已发布任务，请先在排期页发布任务与日计划。</p>
        </details>
        <template v-if="direct&&entry">
          <p v-if="originalRecord" class="cutting-notice">原日报 V{{originalRecord.version}} · 更正保留原版本。</p>
          <p v-if="entry.kind==='handover'" class="handover-balance">可交接 {{unhanded}} 套
            <Button v-if="unhanded" type="button" size="sm" variant="outline" :disabled="saving||!!pending" @click="entry.sets=unhanded">全部交接</Button>
          </p>
          <p v-if="entry.kind==='accept'">待验收 {{(task?.balance?.returned??0)-(task?.balance?.accepted??0)-(task?.balance?.rejected??0)}} 套</p>
          <p v-if="entry.kind==='daily'&&directRow">{{futurePlan?'原计划 '+directRow.planned+' 套':directRow.planned?'当日计划 '+directRow.planned+' 套':directRow.missing_day===entry.day?'补填 '+entry.day:directRow.next_plan_day?'下次计划 '+directRow.next_plan_day:'当日无排期'}} · 任务目标 {{task?.target_sets}} 套 · {{directRow.execution==='outsourced'?'外厂报数':'本厂裁剪'}}</p>
          <p v-if="initial">订单目标 {{task?.target_sets}} 套</p>
          <p v-if="entry.kind==='return'">可收回 {{(task?.balance?.claimed??0)-(task?.balance?.returned??0)}} 套</p>
        </template>
        <component :is="quickDrawer?Drawer:'div'" :open="!!entry" @update:open="(open:boolean)=>{if(!open)cancel()}">
        <component :is="quickDrawer?DrawerContent:'div'" v-if="entry" class="cutting-report-editor" :class="{'cutting-report-drawer cutting-master':quickDrawer}" overlay-class="cutting-report-drawer-overlay">
        <template v-if="quickDrawer"><DrawerTitle>填数与记录更正</DrawerTitle><DrawerDescription>{{selected.snapshot.reference_no}} · {{task?.name}} · {{entry.day}}</DrawerDescription><p v-if="originalRecord" class="cutting-notice">原记录 V{{originalRecord.version}} · {{reportLabels[originalRecord.data.entry.kind]}} · 原套数 {{originalRecord.data.entry.sets}}；更正保留原版本。</p><p v-if="error" role="alert" class="cutting-error">{{error}}</p></template>
        <form class="cutting-master-form report-form" @submit.prevent="submit(decision||'post')">
          <h3 v-if="!direct">{{ decision==='review'?'主管抽查':decision==='void'?'作废生效记录':decision==='discard'?'放弃已保存草稿':editingExisting?'编辑／更正原记录':'新增生产记录' }}</h3>
          <fieldset :disabled="saving||!!pending">
            <template v-if="!decision">
              <label v-if="initial">实际执行方
                <select v-model="resourceId" name="initial_resource" required>
                  <option value="" disabled>请选择本厂或外发资源</option>
                  <option v-for="r in resources" :key="r.id" :value="r.id">{{'execution' in r.data && r.data.execution==='outsourced'?'外发':'本厂'}} · {{r.data.name}}</option>
                </select>
              </label>
              <div class="cutting-master-fields"><label v-if="!futurePlan" :for="fieldId('business_day')">生产／业务日期<input :id="fieldId('business_day')" name="business_day" v-model="entry.day" :readonly="!!direct" type="date" :max="today()" required /></label><label v-if="!direct||entry.kind==='daily'" :for="fieldId('report_mode')">报数方式<select :id="fieldId('report_mode')" name="report_mode" v-model="entry.mode" :disabled="editingExisting||!!task?.mode" @change="normalize"><option value="sets">直接报完整套数</option><option value="parts">按裁片核套</option></select></label><label v-if="!direct" :for="fieldId('report_kind')">业务类型<select :id="fieldId('report_kind')" name="report_kind" v-model="entry.kind" :disabled="editingExisting" @change="normalize"><option v-for="[key,label] in kindOptions" :key="key" :value="key">{{ label }}</option></select></label></div>
              <p v-if="initial" class="cutting-muted">首次提交非零产量即开工。</p>
              <CuttingPiecePaste v-if="entry.kind==='daily' && entry.mode==='parts' && entry.parts.length" :key="documentId" :pieces="entry.parts" :day="entry.day" @pending="unappliedPieces = $event" @apply="entry.parts = $event" />
              <div v-if="entry.kind==='daily'&&entry.mode==='parts'" class="cutting-table-scroll" tabindex="0" role="region" aria-label="业务明细，可横向滚动"><table><thead><tr><th>部件／每套片数</th><th>合格新增片数</th><th>不良片数</th><th>报废片数</th></tr></thead><tbody><tr v-for="p in entry.parts" :key="p.code"><td>{{ p.code }} · {{ frozenParts.find(r=>r.code===p.code)?.name }} / {{ frozenParts.find(r=>r.code===p.code)?.pieces_per_set }}</td><td><input :id="fieldId(partField(p.code, 'good'))" :name="partField(p.code, 'good')" v-model.number="p.good" :aria-label="p.code+'合格片数'" type="number" min="0" max="1000000000" step="1" required /></td><td><input :id="fieldId(partField(p.code, 'rejected'))" :name="partField(p.code, 'rejected')" v-model.number="p.rejected" :aria-label="p.code+'不良片数'" type="number" min="0" max="1000000000" step="1" required /></td><td><input :id="fieldId(partField(p.code, 'scrap'))" :name="partField(p.code, 'scrap')" v-model.number="p.scrap" :aria-label="p.code+'报废片数'" type="number" min="0" max="1000000000" step="1" required /></td></tr></tbody></table></div>
              <div v-else class="cutting-master-fields"><label :for="fieldId('sets')">{{ entry.kind==='accept'?'验收合格套数':'本次套数' }}<input :id="fieldId('sets')" name="sets" v-model.number="entry.sets" type="number" min="0" max="1000000000" step="1" required /></label><label v-if="entry.kind==='daily'||entry.kind==='accept'" :for="fieldId('rejected_sets')">{{entry.kind==='accept'?'验收不合格套数':'不良套数'}}<input :id="fieldId('rejected_sets')" name="rejected_sets" v-model.number="entry.rejected" type="number" min="0" max="1000000000" step="1" required /></label><label v-if="entry.kind==='daily'" :for="fieldId('scrap_sets')">报废套数<input :id="fieldId('scrap_sets')" name="scrap_sets" v-model.number="entry.scrap" type="number" min="0" max="1000000000" step="1" required /></label></div>
              <p v-if="entry.kind==='match'">当前可配 {{ task?.balance?.matchable??0 }} 套；按冻结 BOM 配比消耗散片，重复核套会被拦截。</p>
              <template v-if="dailyCheck">
                <div class="daily-note-bar" aria-live="polite">
                  <span v-if="dailyCheck.early" class="early-supply">提前供数 · 核定 {{dailyCheck.early}} · 自动记录</span>
                  <span v-if="dailyCheck.hint" :id="fieldId('daily_hint')">{{dailyCheck.hint}}</span>
                  <button v-if="!dailyCheck.required && !noteOpen" type="button" class="cutting-detail-link" @click="showNote">添加备注</button>
                </div>
                <label v-if="dailyCheck.required||noteOpen" :for="fieldId('daily_note')">{{dailyCheck.label}}
                  <textarea ref="noteField" :id="fieldId('daily_note')" name="daily_note" rows="2" maxlength="500" v-model="dailyNote"
                    :required="dailyCheck.required" :aria-invalid="noteInvalid&&dailyCheck.required"
                    :aria-describedby="dailyCheck.hint?fieldId('daily_hint'):undefined" @input="noteOpen=true;noteInvalid=false" />
                  <span v-if="noteInvalid&&dailyCheck.required" role="alert">请填写{{dailyCheck.label}}</span>
                </label>
              </template>
              <template v-else-if="isHandover">
                <label v-if="originalRecord" :for="fieldId('reason')">更正原因
                  <textarea :id="fieldId('reason')" name="reason" v-model="reason" rows="2" maxlength="500" required />
                </label>
                <template v-else>
                  <label class="handover-exception"><input type="checkbox" name="handover_exception" v-model="entry.handover_exception">异常交接</label>
                  <label v-if="entry.handover_exception" :for="fieldId('exception_reason')">异常原因
                    <textarea :id="fieldId('exception_reason')" name="exception_reason" v-model="entry.exception_reason" rows="2" maxlength="500" required />
                  </label>
                </template>
                <p v-if="entry.evidence" class="cutting-muted">原交接备注 · {{entry.evidence}}</p>
              </template>
              <template v-else>
                <label :for="fieldId('evidence')">现场依据／核套人／收回验收凭据<textarea :id="fieldId('evidence')" name="evidence" v-model="entry.evidence" maxlength="500" required /></label>
                <label v-if="!direct" :for="fieldId('exception_reason')">超产、提前供数或未核定的说明<textarea :id="fieldId('exception_reason')" name="exception_reason" v-model="entry.exception_reason" maxlength="500" /></label>
              </template>
            </template>
            <p v-else>原业务：{{ reportLabels[entry.kind] }}，{{ entry.day }}，{{ entry.sets }} 套。操作保留原记录及全部版本。</p>
            <label v-if="!dailyCheck&&!isHandover" :for="fieldId('reason')">本次提交／更正／抽查说明<textarea :id="fieldId('reason')" name="reason" v-model="reason" maxlength="500" required /></label>
            <p v-if="unappliedPieces" role="status">请先校验并应用粘贴内容，或清空后继续。</p>
            <div class="cutting-master-actions"><Button variant="outline" v-if="!initial&&!decision&&can(reportPermission(entry.kind))" type="button" :disabled="unappliedPieces" @click="submit('save')">保存草稿</Button><Button v-if="can(decision==='review'?'report_review':reportPermission(entry.kind))" type="submit" :disabled="unappliedPieces">{{ decision?'确认操作':isHandover?(originalRecord?'确认更正':'确认交接 '+(entry.sets||0)+' 套'):'提交生效' }}</Button><Button variant="outline" type="button" @click="cancel">取消编辑</Button><Button v-if="quickDrawer&&workbenchDestination" as-child variant="outline"><RouterLink :to="workbenchDestination">{{returnTaskLabel}}</RouterLink></Button></div>
          </fieldset>
        </form>
        </component></component>
        <template v-if="!direct">
        <h3>日报与业务记录 · 全部日期</h3>
        <CuttingHistoryPager v-if="result.history_pagination" :value="result.history_pagination" :busy="loading||saving||!!pending" @page="historyPage" />
        <p v-if="!result.documents.length" class="cutting-no-records">暂无生产记录。</p>
        <div v-else class="report-record-list">
          <div class="report-record-row report-record-header" aria-hidden="true"><span>业务日期</span><span>记录类型</span><span>数量</span><span>状态</span><span></span></div>
          <details v-for="doc in result.documents" :key="doc.document_id" :data-cutting-report="doc.document_id">
            <summary class="report-record-row">
              <span>{{ effectiveEntry(doc).day }}</span>
              <span>{{ reportLabels[effectiveEntry(doc).kind] }}</span>
              <span>{{ effectiveEntry(doc).mode==='parts'&&effectiveEntry(doc).kind==='daily'?'裁片明细':effectiveEntry(doc).sets+' 套' }}</span>
              <StatusPill :label="doc.voided?'已作废':doc.posted?.data.handover_status==='pending_receipt'?'待签收':doc.posted?'已生效':'未生效'" compact />
              <span class="report-record-expand">详情</span>
            </summary>
            <div class="report-record-detail">
              <p v-if="doc.posted?.data.sent_by">交接人 · {{doc.posted.data.sent_by.name}}（{{doc.posted.data.sent_by.username}}）</p>
              <p v-if="doc.posted?.data.entry.handover_exception">异常原因 · {{doc.posted.data.entry.exception_reason}}</p>
              <p>{{ (doc.posted||doc.draft||doc.history[0])?.data.context.task_name }} · {{ doc.review?'主管已抽查':'尚未抽查' }}<template v-if="doc.draft"> · 有草稿</template></p>
              <div v-if="effectiveEntry(doc).kind==='daily'&&effectiveEntry(doc).mode==='parts'&&effectiveEntry(doc).parts.length" class="cutting-report-quantity">
                <p>{{doc.voided?'作废记录数量':doc.posted?'生效裁片数量':'草稿裁片数量（未计入实绩）'}}</p>
                <div class="cutting-table-scroll" role="region" aria-label="原日报裁片数量" tabindex="0">
                  <table>
                    <thead><tr><th scope="col">部件</th><th scope="col">合格</th><th scope="col">不良</th><th scope="col">报废</th></tr></thead>
                    <tbody><tr v-for="piece in effectiveEntry(doc).parts" :key="piece.code">
                      <th scope="row">{{piece.code}}</th><td>{{piece.good}} 片</td><td>{{piece.rejected}} 片</td><td>{{piece.scrap}} 片</td>
                    </tr></tbody>
                  </table>
                </div>
              </div>
          <div class="cutting-master-actions" v-if="!doc.voided"><template v-if="can(reportPermission(effectiveEntry(doc).kind))"><Button variant="outline" :disabled="loading||saving||!!pending" @click="edit(doc)">编辑／更正</Button><Button variant="outline" v-if="doc.draft" :disabled="loading||saving||!!pending" @click="edit(doc,'discard')">放弃草稿</Button><Button variant="outline" v-if="doc.posted" :disabled="loading||saving||!!pending" @click="edit(doc,'void')">作废</Button></template><Button variant="outline" v-if="doc.posted&&can('report_review')" :disabled="loading||saving||!!pending" @click="edit(doc,'review')">主管抽查</Button></div>
          <details><summary>版本与操作依据</summary><article v-for="event in doc.history" :key="event.id"><p>V{{ event.version }} · {{ {save:'保存草稿',post:'提交生效',void:'作废',review:'主管抽查',discard:'放弃草稿'}[event.action] }} · {{ event.actor_id }} · {{ event.created_at }}</p><p>{{ [...new Set([event.reason, event.data.entry.evidence, event.data.entry.exception_reason].filter(Boolean))].join(' · ') }}</p><p v-if="event.data.early_supply" class="early-supply">提前供数 · 核定 {{event.data.early_supply}} · 实际 {{event.data.entry.day}}</p><p>{{ event.data.entry.day }} · {{ event.data.entry.sets }} 套／不良 {{ event.data.entry.rejected }}／报废 {{ event.data.entry.scrap }} · BOM V{{ event.data.context.bom_version }} · {{ event.data.context.resource_name }}</p><p v-for="p in event.data.entry.parts" :key="p.code">{{ p.code }}：合格 {{ p.good }}／不良 {{ p.rejected }}／报废 {{ p.scrap }} 片</p></article></details>
            </div>
          </details>
        </div>
          </template>
          </div>
        </SectionPanel>
        </CuttingDetailDialog>
      </div>
    </template>
  </section>
  </CuttingDetailDialog>
</template>

<style scoped>
.actual-production-day { display:flex; align-items:center; gap:10px; flex-wrap:wrap; }
.actual-production-day input { max-width: 12rem; }
.direct-report { display:grid; gap:10px; min-width:0 }
.direct-report .report-form fieldset { min-width:0; gap:10px }
.direct-report .cutting-master-fields { margin:0; gap:8px; grid-template-columns:repeat(auto-fit,minmax(min(100%,150px),1fr)) }
.direct-report .report-form textarea { min-height:56px }
.daily-note-bar { display:flex; gap:4px 12px; flex-wrap:wrap; align-items:center; font-size:13px; color:var(--muted-foreground) }
.daily-note-bar:empty { display:none }
.daily-note-bar .cutting-detail-link { min-height:28px; padding:0; margin-left:auto }
.early-supply { color:var(--primary) }
.report-form [role="alert"] { color:var(--destructive) }
.direct-report .report-form p { margin:0 }
.direct-report .report-main { margin:0; box-shadow:none; border:none }
.report-form label.handover-exception { display:flex; align-items:center; gap:8px; width:fit-content; cursor:pointer; }
.report-form .handover-exception input { width:16px; height:16px; min-height:0; accent-color:var(--primary); }
.handover-balance { display:flex; gap:12px; align-items:center; flex-wrap:wrap; font-weight:600; color:var(--primary) }
.task-history summary { cursor:pointer; color:var(--primary); font-weight:600 }
.task-history[open] { display:grid; gap:10px }
.report-workspace {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 14px;
}
.report-orders, .report-main, .report-detail { min-width: 0; }
.report-orders-body { display:flex; flex-direction:column; gap:14px }
.report-detail { display: flex; flex-direction: column; gap: 12px; }
.report-order-filter, .report-statistics-filter, .report-task-heading {
  display: flex;
  align-items: end;
  flex-wrap: wrap;
  gap: 10px;
}
.report-order-filter [data-slot='button'],
.report-statistics-filter [data-slot='button'] { align-self: end; }
.report-statistics-filter label { flex-direction: row; align-items: center; gap: 10px; }
.report-statistics-filter input { width: auto; min-width: 140px; }
 .ledger-heading,.ledger-tools,.ledger-filters { display:flex; align-items:center; gap:10px; flex-wrap:wrap }
.ledger-heading h1 { font-size:clamp(20px,2vw,26px); line-height:1.4; font-weight:700 }
.ledger-heading > button { margin-left:auto; color:var(--primary) }
.ledger-switch { display:flex; gap:4px; padding:3px; border-radius:10px; border:1px solid var(--border); background:var(--card); margin-inline-start:8px }
.ledger-switch button { display:inline-flex; align-items:center; justify-content:center; gap:8px; padding:6px 14px; min-height:34px; font-weight:600; color:var(--muted-foreground); border-radius:7px; cursor:pointer }
.ledger-switch strong { font-variant-numeric:tabular-nums; min-width:1.5em; background:var(--muted); border-radius:12px; padding:0 6px; font-size:13px }
.ledger-switch button:hover { color:var(--primary); background:var(--accent) }
.ledger-switch button[aria-pressed=true] { background:var(--primary); color:var(--primary-foreground) }
.ledger-switch button[aria-pressed=true] strong { background:color-mix(in srgb,currentColor 18%,transparent) }
@media(max-width:640px){
  .ledger-switch { order:1; width:100%; margin:0 }
  .ledger-switch button { flex:1; padding-inline:4px }
}
.ledger-tools { justify-content:space-between }
.ledger-tools form:only-child { margin-left:auto }
.report-orders { padding:clamp(10px,1.35vw,20px) }
.ledger-filters { gap:6px }
.ledger-filters button { display:inline-flex; align-items:center; gap:6px; min-height:36px; padding:5px 12px; border:1px solid var(--border); border-radius:9px; font-size:14px; cursor:pointer; font-variant-numeric:tabular-nums }
.ledger-filters button[aria-pressed=true],.ledger-filters button:hover { color:var(--primary); background:var(--accent); border-color:color-mix(in srgb,var(--primary) 22%,var(--border)); font-weight:600 }
.report-order-filter { flex:0 1 360px; flex-wrap:nowrap; align-items:center }
.report-order-filter label { position:relative; flex:1; min-width:0 }
.report-order-filter label svg { position:absolute; left:11px; top:50%; transform:translateY(-50%); color:var(--muted-foreground); pointer-events:none }
.report-order-filter input[type=search] { width:100%; padding-left:34px; min-width:0 }
@media(max-width:640px){
  .ledger-filters { width:100%; display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:4px }
  .ledger-filters button { justify-content:center; gap:4px; padding-inline:2px; font-size:13px }
  @media(max-width:370px){ .ledger-filters { grid-template-columns:repeat(2,minmax(0,1fr)) } }
  .report-order-filter { flex-basis:100% }
}
.report-order-evidence summary { padding-block: 4px; color: var(--primary); }
.report-order-evidence[open] > p { margin-top: 2px; }
.cutting-pagination span[tabindex]:focus-visible { outline: 2px solid var(--primary); outline-offset: 3px; border-radius: 2px; }
.report-orders button[aria-disabled='true']:not(:disabled) { opacity: .55; cursor: not-allowed; }
 .report-order-meta, .report-record-detail p, .report-statistics-details p { color: var(--muted-foreground); }
.report-totals {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  margin: 0;
  border: 1px solid var(--border);
  border-radius: var(--radius);
}
.report-totals div { padding: 10px 14px; }
.report-totals div + div { border-inline-start: 1px solid var(--border); }
.report-totals dt { color: var(--muted-foreground); font-size: 13px; }
.report-totals dd { margin: 0; font-size: 26px; font-weight: 650; font-variant-numeric: tabular-nums; }
.report-totals small { font-size: 13px; }
.report-totals div:nth-child(2) dd { color: var(--primary); }
.report-task-heading { justify-content: space-between; align-items: start; }
.report-task-heading h4 { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
.report-task-balance {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 16px;
  margin-top: 10px;
  padding: 8px 12px;
  border-radius: var(--radius);
  background: var(--muted);
}
.report-record-list { border: 1px solid var(--border); border-radius: var(--radius); }
.report-record-row {
  display: grid;
  grid-template-columns: minmax(90px, 1.1fr) minmax(0, 1.4fr) minmax(0, 1fr) minmax(0, 1fr) auto;
  gap: 8px;
  align-items: center;
  justify-items: start;
  padding: 10px 12px;
}
.report-record-row::-webkit-details-marker { display: none; }
.report-record-header { background: var(--muted); font-size: 13px; font-weight: 600; }
.report-record-list > details { border-top: 1px solid var(--border); }
.report-record-expand { color: var(--primary); white-space: nowrap; }
.report-record-detail { padding: 0 12px 12px; }
.report-form fieldset { display: flex; flex-direction: column; gap: 14px; }
.reporting-page article { padding: 12px; border-bottom: 1px solid var(--border); overflow-wrap: anywhere; }
.reporting-page td input { width: 100px; }
.reporting-page p { font-size: 13px; line-height: 1.7; }

@media (max-width: 640px) {
  .report-totals { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .report-totals div:nth-child(3) { border-inline-start: 0; }
  .report-totals div:nth-child(n+3) { border-top: 1px solid var(--border); }
  .report-record-row { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .report-record-header { display: none; }
  .report-record-expand { grid-column: 1 / -1; }
}
</style>
