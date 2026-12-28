<script setup lang="ts">
import { watchCuttingWorkspace } from './workspaceRefresh'
import { computed, inject, nextTick, onBeforeUnmount, onMounted, ref, useId, watch } from 'vue'
import { RouterLink, routeLocationKey } from 'vue-router'
import { Button } from '@/components/ui/button'
import SectionPanel from '@/components/common/SectionPanel.vue'
import StatusPill from '@/components/common/StatusPill.vue'
import CuttingMetrics from './CuttingMetrics.vue'
import CuttingSubnav from './CuttingSubnav.vue'
import CuttingVisualCard from './CuttingVisualCard.vue'
import CuttingOrderProgress from './CuttingOrderProgress.vue'
import { workspaceApi,businessDay,type TaskView,type WorkOrder,type TaskRow } from './workspaceApi'
import { CUTTING_BASE, CUTTING_FACTORY } from './navigation'
import { ArrowRightLeft, Bell, CheckCircle2, Filter, Search, TriangleAlert } from '@lucide/vue'
import { getAuthenticationGeneration } from '@/lib/authenticationGeneration'
import CuttingReportBatch from './CuttingReportBatch.vue'
import { batchItems, orderBlock, remaining, reasonLabel, missingReport, pendingReadiness, waitingAcceptance, stalePlan, planReasons, type BatchKind, type BatchItem } from './workbenchTasks'
import type { TaskHandling, ReportKind } from './reportingApi'
import { errorMessage } from './api'
import { cuttingDestination, cuttingQueryDay, reportingTaskFilters, sameTaskFilters, type TaskFilters, workbenchOrigin, workbenchTaskPage } from './location'
const props=defineProps<{reporting?:boolean;cards?:boolean;actionable?:boolean;permissions?:string[];workbenchOrder?:string;direct?:boolean}>()
const canWriteReport=computed(()=>props.permissions?.includes('report_write')??false)
const canHandOver=computed(()=>props.permissions?.includes('handover_write')??false)
const canWritePlan=computed(()=>props.permissions?.includes('plan_write')??false)
const emit=defineEmits<{ handle:[target:TaskHandling]; plan:[event:MouseEvent,row:{line_id:string}]; order:[event:MouseEvent,row:{line_id:string}]; batched:[kind:BatchKind,count:number,day:string]; 'reading-query': []; 'loaded-query': [filters: TaskFilters, lineId: unknown, rows: TaskView['data'], page:number] }>()
const filterId=`cutting-tasks-${useId()}`
const route=inject(routeLocationKey,undefined)
const linkedFilters=computed<TaskFilters>(() => {
  const query=route?.query.factory==='huakang-c'?route.query:{}
  return props.reporting?reportingTaskFilters(query,businessDay()):
    {day:cuttingQueryDay(query.day)??businessDay(),q:'',execution:'',scope:'daily'}
})
const initial=linkedFilters.value
const day=ref(initial.day),query=ref(initial.q),execution=ref(initial.execution)
type TaskQuery=TaskFilters & {page:number}
const result=ref<TaskView>(),busy=ref(false),error=ref(''),applied=ref<TaskQuery>()
const failedQuery=ref<TaskQuery>()
const readingTarget=ref<TaskQuery & {retry:boolean}>(),pageNotice=ref('')
const actionStats=ref<TaskView['stats']>()
const taskBoard=ref<HTMLElement>()
const baseFilters=computed<TaskFilters>(()=>applied.value??linkedFilters.value)
const scope=computed(()=>readingTarget.value?.scope??baseFilters.value.scope)
const actionViews:Record<string,{label:string;empty:string}>={
  unreported:{label:props.direct?'待填报任务':'待填数任务',empty:props.direct?'当前筛选没有待填报任务。':'当前筛选没有待填数任务。'},
  handover:{label:'待交接任务',empty:'当前筛选没有待交接任务。'},
  acceptance:{label:'待验收任务',empty:'当前筛选没有待验收任务。'},
  abnormal:{label:'异常任务',empty:'当前筛选没有异常任务。'},
}
const actionView=computed(()=>props.actionable?actionViews[scope.value]:undefined)
const retryButtonId=`${filterId}-retry`, resultPager=ref<HTMLElement>()
const retryFocusCleanups=new Set<()=>void>()
const unapplied=computed(()=>day.value!==baseFilters.value.day||query.value!==baseFilters.value.q||execution.value!==baseFilters.value.execution)
let generation=0,alive=true
const tabs=computed(()=>props.reporting?[
  {id:'daily',label:'每日任务'},...(props.direct?[{id:'orders',label:'全部订单'}]:[]),{id:'unreported',label:'待填任务'},{id:'handover',label:'待交接'},{id:'acceptance',label:'待验收'},{id:'abnormal',label:'异常待办'},{id:'reported',label:props.direct?'已填报':'已填报任务'},
]:[{id:'daily',label:'当日生产任务'},{id:'abnormal',label:'异常任务'},{id:'reported',label:'已填报'}])
const visibleTabs=computed(()=>props.actionable?tabs.value.filter(item=>['daily','orders','reported'].includes(item.id)):tabs.value)
const viewLabel=(value:string)=>tabs.value.find(tab=>tab.id===value)?.label??value
const targetLabel=(value:TaskQuery)=>`${value.day}；订单号／货号 ${value.q||'全部'}；执行方 ${value.execution==='internal'?'本厂':value.execution==='outsourced'?'外发':'本厂与外发'}；${viewLabel(value.scope)}，第 ${value.page} 页`
const metrics=computed(()=>{const s=result.value?.stats;return props.reporting?[
  {label:'当日应报任务',value:s?.tasks??'—',unit:'项'},
  {label:'计划内已填报',value:s?.reported??'—',unit:'项'},
  {label:'未填报任务',value:s?.unreported??'—',unit:'项'},
]:[
  {label:'当日生产任务',value:s?.tasks??'—',unit:'项'},
  {label:'当日计划',value:s?.planned??'—',unit:'套'},
  {label:'合格完成',value:s?.completed??'—',unit:'套'},
  {label:'已交接',value:s?.handed??'—',unit:'套'},
]})
const exceptionPreview=computed(()=>result.value?.data.filter(row=>row.reasons.length).slice(0,3)??[])
const origin=computed(()=>props.workbenchOrder!==undefined&&applied.value ? workbenchOrigin(applied.value,props.workbenchOrder) : {})
function reportDestination(row:TaskView['data'][number]){
  const date=result.value?.day??day.value
  const target=cuttingDestination(row.line_id,date.slice(0,7),'reporting',row.daily_document_id?'report':'task',row.daily_document_id??row.task_id)
  return {...target,query:{...target.query,...origin.value,day:date,task_day:date,...(canWriteReport.value&&!row.reported
    ? {quick_report:'1'}
    : {reporting_view:'records'})}}
}
function exceptionLink(row:TaskView['data'][number],reason:string) {
  const date=(reason===missingReport&&row.missing_day)||result.value?.day||day.value
  if(reason===missingReport && date===result.value?.day && !canWriteReport.value)return reportDestination(row)
  if(reason===pendingReadiness){
    const target=cuttingDestination(row.line_id,date.slice(0,7),'planning')
    return {...target,query:{...target.query,...origin.value,day:date,plan_action:'readiness'}}
  }
  const isReport=reason==='外发收回待验收'||reason==='已结束业务日未填报'
  const target=cuttingDestination(row.line_id,date.slice(0,7),isReport?'reporting':'planning','task',row.task_id)
  return {...target,query:{...target.query,...origin.value,day:date,...(isReport?{task_day:date,reporting_view:reason==='外发收回待验收'?'external':'records'}:{})}}
}
const exceptionLabels:Record<string,string>={'外发收回待验收':'收回与验收',[missingReport]:'补填当日日报','计划依据已变更':'复核计划','计划已逾期未完成':'核对逾期计划',[pendingReadiness]:'核定执行条件'}
function exceptionLabel(reason:string,fallback=reason){
  if(reason===missingReport&&!canWriteReport.value)return '查看日报'
  if((reason===pendingReadiness||reason===stalePlan)&&!canWritePlan.value)return '查看排期'
  if(reason===waitingAcceptance&&!canCheckExternal.value)return '查看外发记录'
  return exceptionLabels[reason]??fallback
}
const canCheckExternal=computed(()=>props.permissions?.includes('acceptance_write')??false)
function handle(row:TaskView['data'][number],kind:ReportKind){
  if (busy.value || !result.value) return
  emit('handle',{row,day:result.value.day,kind})
}
function makeUp(row:TaskRow){
  if(!row.missing_day || busy.value) return
  // Never carry today's document or plan into an earlier missing business date.
  emit('handle',{row:{...row,reported:false,daily_document_id:null,handover_draft_id:null,planned:0,next_plan_day:null},day:row.missing_day,kind:'daily'})
}
function prioritizeHandover(row:TaskRow){
  return canHandOver.value && remaining(row)>0 &&
    !(scope.value==='abnormal'&&currentMissing(row)&&canWriteReport.value) &&
    (scope.value==='handover'||row.reported||!row.planned||row.finished_early||row.historical)
}
function currentMissing(row:TaskRow){
  return row.reasons.includes(missingReport) && (!row.missing_day || row.missing_day===result.value?.day)
}
function orderAction(event:MouseEvent,order:WorkOrder){
  if(busy.value||!result.value)return
  if(orderBlock(order)){
    if(order.stale||!order.has_bom)emit('plan',event,order)
    else emit('order',event,order)
  }else if(canWriteReport.value&&!order.task_rows.length){
    emit('handle',{row:order,kind:'daily',day:result.value.day})
  }
}
function dailyLabel(row:TaskView['data'][number]){
  return hasReportDraft(row) ? '继续填报' : currentMissing(row) ? '补填日报' : '填报产量'
}
function readOnlyReportAction(row:TaskView['data'][number]){
  return !canWriteReport.value && !row.historical && !row.reasons.includes(waitingAcceptance)
    && (row.reported || !row.reasons.includes(stalePlan))
}
function showCumulative(row:TaskView['data'][number]){
  return props.actionable && (row.finished_early || row.planned===0) && row.target_sets>0
}
function hasReportDraft(row:TaskView['data'][number]){
  return !row.reported && Boolean(row.daily_document_id)
}
function taskDetail(row:TaskView['data'][number]){
  const date=result.value?.day??day.value
  const target=cuttingDestination(row.line_id,date.slice(0,7),'reporting','task',row.task_id)
  return {...target,query:{...target.query,...origin.value,day:date,task_day:date}}
}
function taskAction(row:TaskView['data'][number]){
  if(row.reasons.includes(waitingAcceptance))return {label:canCheckExternal.value?'处理外发验收':'查看外发记录',to:exceptionLink(row,waitingAcceptance)}
  if(!row.reported&&row.reasons.includes(stalePlan))return {label:exceptionLabel(stalePlan),to:exceptionLink(row,stalePlan)}
  if(row.historical)return {label:'查看任务记录',to:taskDetail(row)}
  return {label:row.reported?'查看台账':canWriteReport.value?'填数':'查看日报',to:reportDestination(row)}
}
const batch=ref<{kind:BatchKind;day:string;execution:string;rows:BatchItem[]}>()
const loadingBatch=ref<BatchKind>()
const batchMessage=ref('')
let batchRead=0
function canBatch(kind:BatchKind) {
  return props.direct && (kind==='daily'?canWriteReport.value:canHandOver.value)
}
async function openBatch(kind:BatchKind) {
  if(!canBatch(kind)||busy.value||loadingBatch.value||batch.value||!applied.value||!result.value||unapplied.value)return
  const {day:date,q,execution,scope,page}=applied.value
  const today=businessDay()
  const request={day:date>today?today:date,q,execution,scope:kind==='daily'?'orders':'handover',page:1}
  const auth=getAuthenticationGeneration(),ticket=++batchRead
  const current=()=>alive&&ticket===batchRead&&auth===getAuthenticationGeneration()&&canBatch(kind)&&!unapplied.value
  loadingBatch.value=kind
  batchMessage.value=''
  try {
    // Above two pages, ask the operator to pick a page explicitly instead of silently dropping orders.
    const first=await workspaceApi.tasks(request)
    if(!current())return
    if(first.total>100&&scope!==request.scope){
      batchMessage.value='匹配超过 100 项，请筛选订单，或进入「'+(kind==='daily'?'全部订单':'待交接')+'」按页办理。'
      return
    }
    const items:BatchItem[]=[]
    const pages=first.total>100?[page]:Array.from({length:Math.max(1,Math.ceil(first.total/first.page_size))},(_,i)=>i+1)
    for(const n of pages){
      const view=n===1?first:await workspaceApi.tasks({...request,page:n})
      if(!current())return
      if(view.day!==request.day||view.page!==n||view.total!==first.total)throw new Error('任务已变化，请刷新后重试。')
      items.push(...batchItems(view,kind))
    }
    if(!items.length){
      batchMessage.value=kind==='daily'?'没有可批量报产的订单。已报、草稿和按裁片核套的任务请单独办理。':
        first.total?'待交接任务已有草稿或需核对，请单独办理。':'当前没有待交接的合格产量。'
      return
    }
    batch.value={kind,day:request.day,execution,rows:items}
  } catch(e) {
    if(!current())return
    batchMessage.value=errorMessage(e)
    if([401,403].includes((e as {response?:{status:number}}).response?.status??0))window.dispatchEvent(new Event('cutting-authorization-recheck'))
  } finally {if(ticket===batchRead)loadingBatch.value=undefined}
}
function batchDone(count:number) {
  if(!batch.value)return
  emit('batched',batch.value.kind,count,batch.value.day)
  batch.value=undefined
}
function showHandover(date:string) {
  day.value=date
  void read({...baseFilters.value,day:date,scope:'handover',page:1})
}
const filterOpen=ref(false)
const pending=computed(()=>actionStats.value?.pending_tasks)
const reminder=computed(()=> {
  if (failedQuery.value||error.value||pending.value==null) return 'unknown'
  if (actionStats.value?.abnormal) return 'warning'
  return pending.value>0?'pending':'clear'
})
function openDay(value:string){
  const date=cuttingQueryDay(value)
  if(busy.value||!date)return
  day.value=date
  void read({...baseFilters.value,day:date,page:1})
}
defineExpose({showHandover,day,busy,openDay,load})
function load(page=applied.value?.page??1){return read({...baseFilters.value,page})}
function queryTasks(){return read({day:day.value,q:query.value,execution:execution.value,scope:baseFilters.value.scope,page:1})}
function openRecentDay(offset: 0 | -1) {
  if (busy.value) return
  // Shift the Beijing calendar date without depending on the device's time zone.
  const date = new Date(businessDay())
  date.setUTCDate(date.getUTCDate() + offset)
  const targetDay = date.toISOString().slice(0, 10)
  day.value = targetDay
  void read({ ...baseFilters.value, day: targetDay, page: 1 })
}
async function read(request:TaskQuery, focusOrigin?: Element | null, retry=false){
  batchRead++
  loadingBatch.value=undefined
  batchMessage.value=''
  // A refresh of the same page must not remove the counts, links or focused cards.
  const refreshing = result.value && applied.value && request.page === applied.value.page &&
    sameTaskFilters(request, applied.value)
  if (!refreshing) {
    result.value = undefined
    if(props.direct && (!applied.value||request.q!==applied.value.q||request.day!==applied.value.day||request.execution!==applied.value.execution))actionStats.value=undefined
    emit('reading-query')
  }
  let target={...request}
  const lineId=route?.query.line_id
  const ticket=++generation;busy.value=true;error.value='';pageNotice.value=''
  if(!retry)failedQuery.value=undefined
  readingTarget.value={...target,retry}
  let restoreFocus=!!focusOrigin
  const cancelFocus=()=>{restoreFocus=false}
  const focusMoved=(event:FocusEvent)=>{if((event.target as HTMLElement)?.id!==retryButtonId)cancelFocus()}
  const tabPressed=(event:KeyboardEvent)=>{if(event.key==='Tab')cancelFocus()}
  const cleanupFocus=()=>{
    document.removeEventListener('focusin',focusMoved)
    document.removeEventListener('pointerdown',cancelFocus)
    document.removeEventListener('keydown',tabPressed)
    retryFocusCleanups.delete(cleanupFocus)
  }
  if(restoreFocus){
    document.addEventListener('focusin',focusMoved)
    document.addEventListener('pointerdown',cancelFocus)
    document.addEventListener('keydown',tabPressed)
    retryFocusCleanups.add(cleanupFocus)
    void nextTick(()=>{
      if(alive&&ticket===generation&&busy.value&&restoreFocus&&document.activeElement===document.body){
        document.getElementById(retryButtonId)?.focus()
      }
    })
  }
  try{
    let value=await workspaceApi.tasks(target)
    if(!alive||ticket!==generation)return
    if(target.page>Math.max(1, Math.ceil(value.total/value.page_size))){
      pageNotice.value=`原第 ${target.page} 页已超出当前任务范围，正在按原条件读取第 1 页。`
      target={...target,page:1};readingTarget.value={...target,retry}
      value=await workspaceApi.tasks(target)
      if(!alive||ticket!==generation)return
      pageNotice.value=`原第 ${request.page} 页已超出当前任务范围，已按原条件返回第 1 页。`
    }
    applied.value={...target}
    result.value=value
    actionStats.value=value.stats
    failedQuery.value=undefined
    emit('loaded-query',{day:target.day,q:target.q,execution:target.execution,scope:target.scope},lineId,value.data,target.page)
  }
  catch(e){if(alive&&ticket===generation){
    if (refreshing) {
      result.value = undefined
      emit('reading-query')
    }
    if(props.direct)actionStats.value=undefined
    error.value=errorMessage(e)
    const status=(e as {response?:{status:number}}).response?.status
    if(status!==401&&status!==403){
      failedQuery.value={...target}
      if(target.page!==request.page)pageNotice.value=`原第 ${request.page} 页已超出当前任务范围，第 1 页读取未完成，可按原条件重试。`
    }else { pageNotice.value='';failedQuery.value=undefined;applied.value=undefined;actionStats.value=undefined }
  }}
  finally{
    if(alive&&ticket===generation){
      busy.value=false;readingTarget.value=undefined
      if(restoreFocus)await nextTick()
    }
    cleanupFocus()
    if(restoreFocus&&alive&&ticket===generation&&
       (document.activeElement?.id===retryButtonId||document.activeElement===document.body)){
      const target=result.value?resultPager.value:failedQuery.value?document.getElementById(retryButtonId):undefined
      target?.focus()
    }
  }
}
function retry(event: MouseEvent){
  if(!failedQuery.value||busy.value)return
  const origin=document.activeElement===event.currentTarget?document.activeElement:undefined
  void read({...failedQuery.value},origin,true)
}
function change(value:string){
  const filters={...baseFilters.value,scope:value,page:1}
  if(value==='orders' && filters.day>businessDay()){
    filters.day=businessDay()
    day.value=filters.day
  }
  void read(filters)
}
function changeActionScope(value:string){
  if(!busy.value)change(props.direct&&scope.value===value?'daily':value)
}
function returnToDaily(event:MouseEvent){
  const restoreFocus=event.currentTarget===document.activeElement
  change('daily')
  if(!restoreFocus)return
  void nextTick(()=>{
    if(scope.value==='daily'&&document.activeElement===document.body){
      taskBoard.value?.querySelector<HTMLButtonElement>('.cutting-subnav button[aria-pressed="true"]')?.focus()
    }
  })
}
function resetFilters(){query.value='';execution.value='';void read({...baseFilters.value,q:'',execution:'',page:1})}
const workbenchTitle=ref<HTMLElement>()
onMounted(()=>{
  if(props.workbenchOrder!==undefined && route?.hash==='#cutting-workbench-tasks' && document.activeElement===document.body){
    workbenchTitle.value?.focus()
  }
  void load(props.workbenchOrder!==undefined&&route?.query.task_scope!=='history'?workbenchTaskPage(route?.query.task_page):1)
})
watch(linkedFilters,(value,previous)=>{
  if(sameTaskFilters(value,previous))return
  const current=applied.value??previous
  const next=props.reporting?value:{...current,day:value.day}
  if(readingTarget.value ? sameTaskFilters(next,readingTarget.value) : result.value&&sameTaskFilters(next,current))return
  if(next.day!==current.day)day.value=next.day
  if(next.q!==current.q)query.value=next.q
  if(next.execution!==current.execution)execution.value=next.execution
  void read({...next,page:1})
})
onBeforeUnmount(()=>{alive=false;generation++;for(const cleanup of retryFocusCleanups)cleanup()})
watchCuttingWorkspace(()=>void load())
</script>
<template>
  <div ref="taskBoard" class="cutting-overview" :class="{'cutting-task-cards':cards,'cutting-task-actionable':actionable}">
    <header v-if="actionable" class="cutting-task-head">
      <div v-if="direct" class="reminder" :data-state="reminder">
        <h2 ref="workbenchTitle" id="cutting-workbench-tasks" tabindex="-1">
          <span class="reminder-icon"><component :is="reminder==='clear'?CheckCircle2:reminder==='warning'?TriangleAlert:Bell" :size="20" aria-hidden="true" /></span>
          待办提醒 <span class="reminder-count" aria-live="polite">{{reminder==='unknown'?'—':pending}} 项</span>
        </h2>
        <div v-if="direct&&(canWriteReport||canHandOver)" class="batch-tools">
          <Button v-if="canHandOver" size="sm" type="button" variant="outline" aria-haspopup="dialog" :disabled="busy||!result||unapplied||actionStats?.waiting_handover===0" :aria-disabled="loadingBatch?true:undefined" @click="openBatch('handover')">批量交接</Button>
          <Button v-if="canWriteReport" size="sm" type="button" aria-haspopup="dialog" :disabled="busy||!result||unapplied" :aria-disabled="loadingBatch?true:undefined" @click="openBatch('daily')">批量报产</Button>
          <span v-if="unapplied" class="cutting-muted">请先查询新条件</span>
          <span v-else-if="loadingBatch" role="status">正在核对可办理任务…</span>
          <span v-else-if="result&&result.total>100&&['orders','handover'].includes(scope)" class="cutting-muted">当前页办理</span>
          <span v-if="batchMessage" role="alert">{{batchMessage}}</span>
        </div>
      </div>
      <h2 v-else ref="workbenchTitle" tabindex="-1">当日任务</h2>
      <div class="cutting-task-actions" :class="{'with-handover':direct}">
        <button type="button" :aria-pressed="scope==='unreported'" :aria-disabled="busy" @click="changeActionScope('unreported')">{{direct?'待填报':'待填数'}} <strong>{{actionStats?.unreported??'—'}}</strong></button>
        <button v-if="direct" type="button" :aria-pressed="scope==='handover'" :aria-disabled="busy" @click="changeActionScope('handover')">待交接 <strong>{{actionStats?.waiting_handover??'—'}}</strong></button>
        <button type="button" :aria-pressed="scope==='acceptance'" :aria-disabled="busy" @click="changeActionScope('acceptance')">待验收 <strong>{{actionStats?.waiting_acceptance??'—'}}</strong></button>
        <button type="button" :class="{'attention-count':direct&&actionStats?.abnormal}" :aria-pressed="scope==='abnormal'" :aria-disabled="busy" @click="changeActionScope('abnormal')"><span class="alert-label"><TriangleAlert v-if="direct" :size="16" aria-hidden="true" />异常</span> <strong>{{actionStats?.abnormal??'—'}}</strong></button>
      </div>
      <div v-if="direct&&result?.stats.abnormal" role="status" class="work-alert">
        <TriangleAlert aria-hidden="true" :size="16"/>
        <span><strong v-if="result.stats.abnormal_orders">{{result.stats.abnormal_orders}} 笔订单 · </strong>{{result.stats.abnormal}} 项异常待处理</span>
        <button v-if="scope!=='abnormal'" class="cutting-detail-link" type="button" :disabled="busy" @click="change('abnormal')">查看异常</button>
      </div>
      <div v-if="direct&&result?.stats.order_changes" class="work-alert">
        <TriangleAlert aria-hidden="true" :size="16"/><span>订单变更待确认 · {{result.stats.order_changes}} 笔</span>
        <RouterLink class="cutting-detail-link" :to="{path:CUTTING_BASE+'/reporting',query:{factory:CUTTING_FACTORY,changes_only:'1',q:baseFilters.q||undefined,day:baseFilters.day,...origin}}">核对变更</RouterLink>
      </div>
    </header>
    <component v-if="!direct" :is="actionable?'details':'div'" class="cutting-review-filters" :class="{'cutting-task-filter':actionable}">
      <summary v-if="actionable">筛选任务 <span>{{unapplied?'有未应用的筛选':applied?.day??day}}</span></summary>
      <form class="order-toolbar" @submit.prevent="queryTasks">
        <label :for="`${filterId}-day`">业务日期<input :id="`${filterId}-day`" v-model="day" name="day" type="date" required /></label>
        <label :for="`${filterId}-order`">订单号／货号<input :id="`${filterId}-order`" v-model="query" name="q" maxlength="80" placeholder="查询全部匹配订单" /></label>
        <label :for="`${filterId}-execution`">执行方<select :id="`${filterId}-execution`" v-model="execution" name="execution"><option value="">本厂与外发</option><option value="internal">本厂</option><option value="outsourced">外发</option></select></label>
        <div class="cutting-task-filter-actions">
          <Button type="button" size="sm" variant="outline" :disabled="busy" @click="openRecentDay(0)">今天</Button>
          <Button type="button" size="sm" variant="outline" :disabled="busy" @click="openRecentDay(-1)">昨天</Button>
          <Button type="submit" :disabled="busy">查询</Button>
          <Button type="button" variant="outline" :disabled="busy" @click="load()">刷新当前结果</Button>
          <Button type="button" variant="outline" :disabled="busy" @click="resetFilters">清除订单／执行方筛选</Button>
        </div>
      </form>
      <p v-if="applied && (!actionable || unapplied || failedQuery)" class="cutting-muted">上次成功查询：{{cards?`${applied.day} · ${applied.q||'全部订单'} · ${viewLabel(applied.scope)}`:targetLabel(applied)}}。</p>
      <p v-if="unapplied" class="cutting-muted" role="status">{{failedQuery?'当前输入尚未成功应用。':'筛选有未查询的修改。'}}</p>
    </component>
    <div v-if="cards&&!direct" class="cutting-task-summary"><span>当日计划 <strong>{{result?.stats.planned??'—'}}</strong> 套</span><span>当日合格 <strong>{{result?.stats.completed??'—'}}</strong> 套</span><span>计划内已报 <strong>{{result?.stats.reported??'—'}}／{{result?.stats.tasks??'—'}}</strong> 项</span></div>
    <CuttingMetrics v-else-if="!cards" :items="metrics" />
    <CuttingReportBatch v-if="batch" v-bind="batch" @dismiss="batch=undefined" @handled="batchDone" />
    <SectionPanel v-if="!reporting && result" title="异常任务" :subtitle="`${result.day} · ${result.stats.abnormal} 项待处理，同一任务仅计一次`" class="cutting-content-panel cutting-exception-panel">
      <template v-if="result.stats.abnormal && scope!=='abnormal'" #action>
        <Button variant="outline" @click="change('abnormal')">查看全部异常</Button>
      </template>
      <p v-if="!result.stats.abnormal" class="cutting-muted">当前查询条件下暂无待处理异常。</p>
      <template v-else>
        <p class="cutting-muted">{{exceptionPreview.length?'本页最多显示 3 项异常，可在任务列表中查看全部。':'本页暂无异常，可切换到异常任务或翻页查看。'}}</p>
        <ul v-if="exceptionPreview.length" class="cutting-review-grid">
          <li v-for="row in exceptionPreview" :key="row.line_id+row.task_id" class="cutting-review-card">
            <strong>{{row.order_no}} · {{row.task_name}}</strong>
            <span class="cutting-muted">{{row.customer}} · {{row.item_no}} · {{row.resource_name}}</span>
            <div class="cutting-master-actions">
              <Button v-for="reason in row.reasons" :key="reason" as-child size="sm" variant="outline"><RouterLink :to="exceptionLink(row,reason)">{{exceptionLabel(reason)}}</RouterLink></Button>
            </div>
          </li>
        </ul>
      </template>
    </SectionPanel>
    <component :is="cards?'section':SectionPanel" :title="cards?undefined:reporting?'当日任务':'生产任务列表'" class="cutting-content-panel" :class="{'cutting-task-list-flat':cards}">
      <h2 v-if="cards&&!actionable" class="cutting-task-list-title">当日任务</h2>
      <div v-if="cards&&reporting&&result?.stats.order_changes"><slot name="order-changes" :count="result.stats.order_changes" :query="applied?.q??''" /></div>
      <template v-if="reporting && result?.stats.order_changes" #action>
        <slot name="order-changes" :count="result.stats.order_changes" :query="applied?.q??''" />
      </template>
      <div v-if="direct" class="execution-tools">
        <CuttingSubnav :model-value="actionView?'daily':scope" :items="visibleTabs" @update:model-value="change" />
        <form class="task-search" role="search" @submit.prevent="queryTasks">
          <label class="sr-only" :for="`${filterId}-order`">订单号／货号</label>
          <input :id="`${filterId}-order`" v-model="query" name="q" type="search" maxlength="80" placeholder="订单号 / 货号" />
          <button type="submit" :disabled="busy" aria-label="查询订单任务"><Search :size="16" aria-hidden="true"/></button>
          <Button size="sm" variant="outline" type="button" :aria-expanded="filterOpen" :aria-controls="filterId" @click="filterOpen=!filterOpen">
            <Filter :size="15" aria-hidden="true" />筛选{{baseFilters.execution?' · '+(baseFilters.execution==='internal'?'本厂':'外发'):''}}
          </Button>
        </form>
        <form v-show="filterOpen" :id="filterId" class="task-extra" @submit.prevent="queryTasks">
          <label :for="`${filterId}-execution`">执行方</label>
          <select :id="`${filterId}-execution`" name="execution" v-model="execution">
            <option value="">本厂与外发</option><option value="internal">本厂</option><option value="outsourced">外发</option>
          </select>
          <Button type="button" size="sm" variant="outline" :disabled="busy" @click="openRecentDay(0)">今天</Button>
          <Button type="button" size="sm" variant="outline" :disabled="busy" @click="openRecentDay(-1)">昨天</Button>
          <Button type="submit" size="sm" :disabled="busy">查询</Button>
          <Button type="button" size="sm" variant="outline" :disabled="busy" @click="resetFilters">清除筛选</Button>
        </form>
        <p v-if="unapplied || failedQuery" class="cutting-muted" role="status">
          {{failedQuery?'当前条件查询失败。':'筛选有未查询的修改。'}}<template v-if="applied">上次成功查询：{{applied.day}} · {{applied.q||'全部订单'}} · {{viewLabel(applied.scope)}}。</template>
        </p>
      </div>
      <CuttingSubnav v-else :model-value="scope" :items="visibleTabs" @update:model-value="change" />
      <div v-if="actionView" class="task-action-view">
        <p role="status">{{actionView.label}}<span v-if="result"> · {{result.total}} 项</span></p>
        <Button type="button" variant="outline" size="sm" :disabled="busy" @click="returnToDaily">返回每日任务</Button>
      </div>
      <p v-if="busy" role="status" :class="{ 'sr-only': !!result }">{{readingTarget?.retry?`正在按原条件重试：${targetLabel(readingTarget)}。`:'正在核对有效计划与生产实绩…'}}</p>
      <p v-if="pageNotice" class="cutting-muted" role="status">{{pageNotice}}</p>
      <div v-if="error||(readingTarget?.retry&&failedQuery)">
        <p v-show="error" role="alert">{{error}}</p>
        <Button v-if="failedQuery" :id="retryButtonId" type="button" variant="outline" :aria-disabled="busy" @click="retry">按原条件重试（第 {{readingTarget?.page??failedQuery.page}} 页）</Button>
      </div>
      <p v-if="failedQuery&&!busy" class="cutting-muted">重试目标：{{targetLabel(failedQuery)}}。保留尚未查询的新输入，重试不提交业务记录。</p>
      <div v-if="direct && scope==='orders'" class="work-orders">
        <article v-for="order in result?.orders" :key="order.line_id" class="work-order">
          <header>
            <button type="button" class="cutting-detail-link" @click="emit('order',$event,order)" aria-haspopup="dialog">{{order.order_no}}</button>
            <span>{{order.customer}} · {{order.item_no}}</span>
            <span class="work-state" :class="{started:order.started_on}">
              {{orderBlock(order) || (order.started_on ? (order.target_sets && order.completed>=order.target_sets ? '已完成' : '已开工') : '未开工')}}
            </span>
          </header>
          <div class="work-summary">
            <span>{{order.product_name || order.item_no}}</span>
            <span v-if="!order.target_sets">{{order.quantity}} {{order.unit}}</span>
          </div>
          <CuttingOrderProgress v-if="order.target_sets || order.completed" :completed="order.completed" :target="order.target_sets" :handed="order.handed" />
          <div v-if="order.unhanded&&(!canHandOver||orderBlock(order)||!order.task_rows.length)" class="work-balance">待交接 {{order.unhanded}} 套</div>
          <div v-if="order.reasons?.length" class="work-alert">
            <TriangleAlert aria-hidden="true" :size="16"/><span>{{order.reasons.join(' · ')}}</span>
            <button v-if="!orderBlock(order)&&order.reasons.some(reason=>planReasons.includes(reason))" type="button" class="cutting-detail-link" :disabled="busy" aria-haspopup="dialog" @click="emit('plan',$event,order)">{{canWritePlan?'核对排期':'查看排期'}}</button>
          </div>
          <div v-if="orderBlock(order)||!order.task_rows.length" class="work-line">
            <span>{{order.scheduled?'已排期':'未排期'}}</span>
            <Button v-if="orderBlock(order)||canWriteReport" type="button" size="sm" :variant="orderBlock(order)?'outline':'default'"
              :disabled="busy" aria-haspopup="dialog" @click="orderAction($event,order)">
              {{!orderBlock(order)?'填报产量':!order.needs_receipt&&!order.has_bom&&permissions?.includes('bom_write')?'关联 BOM':order.stale&&canWritePlan?'复核计划':'查看订单'}}
            </Button>
          </div>
          <template v-else>
            <div v-for="row in order.task_rows" :key="row.task_id" class="work-line">
              <span>{{row.execution==='internal'?'本厂':'外发'}} · {{row.resource_name}}<template v-if="order.task_rows.length>1"> · {{row.task_name}} ({{row.completed}}/{{row.target_sets}})</template>
                <small v-if="row.pending_receipt">待下道签收 {{row.pending_receipt}} 套</small>
                <small>{{order.started_on?'开工 '+order.started_on:row.planned?'当日计划 '+row.planned+' 套':row.next_plan_day?'下次计划 '+row.next_plan_day:order.scheduled?'已排期':'未排期'}}</small>
              </span>
              <div class="task-operations">
                <Button v-if="canHandOver && remaining(row)>0" type="button" size="sm" :disabled="busy" aria-haspopup="dialog" @click="handle(row,'handover')">{{row.handover_draft_id?'继续交接':'交接'}} {{remaining(row)}} 套</Button>
                <Button v-if="canWriteReport && row.missing_day && !currentMissing(row) && !row.historical" type="button" size="sm" variant="outline" :disabled="busy" aria-haspopup="dialog" @click="makeUp(row)">补填 {{row.missing_day}}</Button>
                <RouterLink v-if="row.reported" class="cutting-detail-link" :to="reportDestination(row)">查看台账</RouterLink>
                <Button v-else-if="canWriteReport && !row.historical && !row.finished_early && (row.daily_document_id || row.completed<row.target_sets)" type="button"
                  size="sm" :variant="canHandOver&&remaining(row)>0?'outline':'default'" :disabled="busy" aria-haspopup="dialog" @click="handle(row,'daily')">{{dailyLabel(row)}}</Button>
                <Button v-if="row.execution==='outsourced' && permissions?.includes('return_write')" type="button" variant="outline" size="sm" :disabled="busy" aria-haspopup="dialog" @click="handle(row,'return')">外发收回</Button>
                <Button v-if="row.reasons.includes(waitingAcceptance)&&canCheckExternal" type="button" size="sm" :disabled="busy" aria-haspopup="dialog" @click="handle(row,'accept')">处理外发验收</Button>
              </div>
            </div>
          </template>
        </article>
      </div>
      <div v-else-if="cards" class="cutting-visual-grid">
        <CuttingVisualCard v-for="row in result?.data" :key="row.line_id+row.task_id" :title="row.task_name" :eyebrow="`${row.order_no} · ${row.customer} · ${row.item_no}`" :status="row.reasons.length?row.reasons.join(' · '):row.finished_early?'提前完成':row.reported?'已填报':'待填报'" :value="direct?undefined:showCumulative(row)?row.completed+' / '+row.target_sets:row.day_completed+' / '+row.planned" :unit="showCumulative(row)?'套 · 累计合格／任务目标':'套 · 当日合格／计划'" :progress="direct?undefined:showCumulative(row)?row.completed/row.target_sets*100:row.planned>0?row.day_completed/row.planned*100:undefined" :to="taskDetail(row)" :hide-detail="direct || (actionable&&readOnlyReportAction(row))">
          <template v-if="direct" #title>
            <span>{{row.item_no}} {{row.order_progress?.product_name?.replace(row.item_no,'').trim() || row.task_name}}</span>
            <span v-if="!row.historical" class="execution-tag" :class="{due:!row.reported&&!row.finished_early}">
              {{row.finished_early?'提前完成':row.reported?(row.planned?'已填报':'计划外报产'):hasReportDraft(row)?'草稿':row.planned?'待填报':'计划外'}}
            </span>
          </template>
          <template v-if="direct" #beforeHeader>
            <div v-if="row.reasons.length||hasReportDraft(row)" class="work-alert task-alert">
              <span v-if="hasReportDraft(row)" class="cutting-task-warning">日报草稿未生效</span>
              <span v-for="reason in row.reasons" :key="reason" class="cutting-task-warning">{{reasonLabel(reason,row)}}</span>
              <button v-if="canWriteReport&&row.missing_day&&!currentMissing(row)&&!row.historical" type="button" class="cutting-detail-link" :disabled="busy" aria-haspopup="dialog" @click="makeUp(row)">补填 {{row.missing_day}}</button>
              <button v-if="row.reasons.some(reason=>planReasons.includes(reason))" type="button" class="cutting-detail-link"
                aria-haspopup="dialog" :disabled="busy" @click="emit('plan',$event,row)">{{canWritePlan?exceptionLabel(row.reasons.find(reason=>planReasons.includes(reason))!):'查看排期'}}</button>
              <Button v-if="row.reasons.includes(waitingAcceptance)&&canCheckExternal" type="button" size="sm" variant="outline" aria-haspopup="dialog" :disabled="busy" @click="handle(row,'accept')">处理外发验收</Button>
              <RouterLink v-else-if="row.reasons.includes(waitingAcceptance)" class="cutting-detail-link" :to="exceptionLink(row,waitingAcceptance)">查看外发记录</RouterLink>
            </div>
          </template>
          <template v-if="direct" #eyebrow>
            {{row.customer}} · <button type="button" class="cutting-detail-link order-link" aria-haspopup="dialog" @click="emit('order',$event,row)">{{row.order_no}}</button>
            · {{row.execution==='internal'?'本厂':'外发'}} · {{row.resource_name}}
            <span v-if="row.order_progress?.requested_ship_date" class="ship-day"> · 交期 {{row.order_progress.requested_ship_date}}</span>
          </template>
          <template v-if="direct">
            <div v-if="row.historical || row.execution==='outsourced' || row.task_name && row.task_name!==row.resource_name+'裁剪'&&row.order_progress?.product_name" class="task-resource">
              <strong v-if="row.historical">历史任务 · </strong>{{row.task_name}}
              <span v-if="row.execution==='outsourced'"> · 收回 {{row.returned}}／验收 {{row.accepted}} 套</span>
            </div>
            <div class="task-figures">
              <dl><dt>当日计划</dt><dd>{{row.planned}} 套</dd></dl>
              <dl><dt>当日合格</dt><dd>{{row.day_completed}} 套</dd></dl>
              <dl><dt>当日已交接</dt><dd>{{row.day_handed}} 套</dd></dl>
              <CuttingOrderProgress v-if="row.order_progress" :completed="row.order_progress.completed" :target="row.order_progress.target_sets" />
              <span v-else class="cutting-muted">整单进度暂不可用</span>
            </div>
            <p v-if="!row.order_progress || row.order_progress.target_sets!==row.target_sets || row.order_progress.completed!==row.completed">
              本任务累计合格 {{row.completed}} / {{row.target_sets}} 套
            </p>
            <p v-if="row.pending_receipt" class="work-balance">待下道签收 {{row.pending_receipt}} 套</p>
            <p v-if="!canHandOver&&remaining(row)>0" class="work-balance">待交接 {{remaining(row)}} 套</p>
          </template>
          <template v-else>
            <p><strong v-if="row.historical">历史任务 · </strong>{{row.resource_name}} · {{row.execution==='internal'?'本厂':'外发'}}<span v-if="!showCumulative(row)"> · 累计完成 {{row.completed}}／{{row.target_sets}} 套</span></p>
            <p class="cutting-muted">当日已交接 {{row.day_handed}} 套<span v-if="row.execution==='outsourced'"> · 收回 {{row.returned}}／验收 {{row.accepted}} 套</span></p>
          </template>
          <template #headingAction>
            <div v-if="direct" class="task-operations">
              <RouterLink v-if="row.reported" class="cutting-detail-link" :to="reportDestination(row)">查看台账</RouterLink>
              <Button v-else-if="canWriteReport&&!row.finished_early&&!row.historical&&!row.reasons.includes(stalePlan)&&(!prioritizeHandover(row)||row.planned||row.completed<row.target_sets)"
                type="button" size="sm" :variant="prioritizeHandover(row)?'outline':'default'" :disabled="busy" aria-haspopup="dialog" @click="handle(row,'daily')">{{dailyLabel(row)}}</Button>
              <RouterLink v-else-if="!row.finished_early&&!prioritizeHandover(row)" class="cutting-detail-link" :to="row.historical?taskDetail(row):reportDestination(row)">{{row.historical?'查看任务记录':'查看日报'}}</RouterLink>
              <Button v-if="canHandOver&&remaining(row)>0" type="button" size="sm" :variant="prioritizeHandover(row)?'default':'outline'" :disabled="busy" aria-haspopup="dialog" @click="handle(row,'handover')">
                <ArrowRightLeft :size="16" aria-hidden="true"/>{{row.handover_draft_id?'继续交接':'交接'}} {{remaining(row)}} 套
              </Button>
              <Button v-if="row.execution==='outsourced'&&permissions?.includes('return_write')" variant="outline" size="sm" type="button" aria-haspopup="dialog" :disabled="busy" @click="handle(row,'return')">外发收回</Button>
            </div>
            <RouterLink v-else class="cutting-card-action" :to="actionable?taskAction(row).to:reportDestination(row)">{{actionable?taskAction(row).label:row.reported?'查看台账':canWriteReport?'填数／办理':'查看日报'}}</RouterLink></template>
          <div v-if="!direct&&(row.reasons.length||(actionable&&hasReportDraft(row)))" class="cutting-task-reasons">
            <span v-if="actionable&&hasReportDraft(row)" class="cutting-task-warning">日报草稿未生效</span>
            <template v-if="actionable">
              <template v-for="reason in row.reasons" :key="reason">
                <template v-if="reason===missingReport&&readOnlyReportAction(row)">
                  <span v-if="!hasReportDraft(row)" class="cutting-task-warning">当日未填报</span>
                </template>
                <RouterLink v-else :to="exceptionLink(row,reason)" class="cutting-detail-link" :title="reason">{{exceptionLabel(reason)}}</RouterLink>
              </template>
            </template>
            <p v-else class="cutting-muted">{{row.reasons.join(' · ')}}</p>
          </div>
        </CuttingVisualCard>
      </div>
      <div v-else class="cutting-table-scroll" tabindex="0" role="region" aria-label="生产任务列表"><table>
        <thead><tr><th>客户／订单</th><th>货号／任务</th><th>执行方</th><th>当日计划</th><th>合格完成</th><th>已交接</th><th>填报状态</th><th>异常与核对</th><th>操作</th></tr></thead>
        <tbody><tr v-for="row in result?.data" :key="row.line_id+row.task_id">
          <td>{{row.customer}}<br />{{row.order_no}}</td><td>{{row.item_no}}<br />{{row.task_name}}</td>
          <td>{{row.resource_name}}<br />{{row.execution==='internal'?'本厂':'外发'}}</td>
          <td>{{row.planned}} 套</td><td>{{row.day_completed}} 套</td><td>{{row.day_handed}} 套</td>
          <td><StatusPill :label="row.finished_early?'提前完成':row.reported?'已填报':row.planned?'未填报':'计划外实绩'" compact /></td>
          <td><p v-for="reason in row.reasons" :key="reason">{{reason}}</p><span v-if="!row.reasons.length">—</span></td>
          <td><div class="cutting-master-actions">
            <Button as-child size="sm" variant="outline"><RouterLink :to="canWriteReport?taskDetail(row):reportDestination(row)">{{canWriteReport?'填数／查看':'查看日报'}}</RouterLink></Button>
            <Button v-for="reason in row.reasons" :key="reason" as-child size="sm" variant="outline"><RouterLink :to="exceptionLink(row,reason)">{{exceptionLabel(reason,'处理异常')}}</RouterLink></Button>
          </div></td>
        </tr></tbody>
      </table></div>
      <p v-if="result&&!result.total" class="cutting-no-records">{{scope==='orders'?'当前筛选范围暂无订单。':scope==='reported'?'所选日期和筛选条件下暂无已生效的报产记录。':actionView?.empty??'当前筛选范围暂无任务。可换一个业务日期，或切换任务视图。'}}</p>
      <nav v-if="result" class="order-pagination" aria-label="生产任务分页"><span ref="resultPager" tabindex="-1" aria-live="polite" class="task-result-page">第 {{result.page}} 页 · 共 {{result.total}} {{scope==='orders'?'笔':'项'}}</span><template v-if="result.total"><Button variant="outline" :disabled="busy||result.page<=1" @click="load(result.page-1)">上一页</Button><Button variant="outline" :disabled="busy||result.page*result.page_size>=result.total" @click="load(result.page+1)">下一页</Button></template></nav>
    </component>
  </div>
</template>
<style scoped>
.task-resource { font-size:13px; color:var(--muted-foreground); }
.reminder,.reminder h2,.reminder-icon,.alert-label,.execution-tools,.task-search,.task-extra { display:flex; align-items:center; gap:8px; }
.reminder { justify-content:space-between; flex-wrap:wrap; border-radius:9px; padding:10px 14px; background:var(--muted); }
.reminder[data-state=pending] { background:linear-gradient(105deg,#ffb52e,#ffdf67); color:#2e1902; --reminder-badge:#af3900; }
.reminder[data-state=clear] { background:#d9f6e9; color:#07503a; --reminder-badge:#056b53; }
.reminder[data-state=warning] { background:#ffe1df; color:#8e1818; --reminder-badge:#b62323; }
.reminder .reminder-icon,.reminder .reminder-count { background:var(--reminder-badge,var(--primary)); color:white; padding:4px 9px; border-radius:6px; font-size:14px; }
.reminder .reminder-icon { padding:7px; border-radius:8px; }
.cutting-task-actions.with-handover { grid-template-columns:repeat(4,minmax(0,1fr)); }
.reminder .batch-tools { color:var(--foreground); }
.reminder .batch-tools span { color:var(--reminder-ink,#331d0a); }
.reminder[data-state=unknown] { --reminder-ink:var(--foreground); }
.execution-tools { flex-wrap:wrap; justify-content:space-between; padding-block:4px; border-bottom:1px solid var(--border); }
.execution-tools .cutting-subnav { flex-wrap:wrap; border:0; }
.execution-tools > p { flex-basis:100%; }
.task-search { min-width:0; flex:0 1 340px; }
.task-search input { min-width:0; flex:1; padding:7px 8px; border:1px solid var(--border); border-radius:0 7px 7px 0; border-inline-start:0; }
.task-search button[type=submit] { order:-1; display:grid; place-items:center; height:36px; width:34px; border:1px solid var(--border); border-inline-end:0; border-radius:7px 0 0 7px; margin-right:-8px; color:var(--muted-foreground); cursor:pointer; }
.task-search input,.task-extra select { height:36px; background:var(--card); font-size:14px; }
.task-extra { flex:1 1 100%; padding-block:6px; justify-content:flex-end; flex-wrap:wrap; }
.task-extra select { width:auto; border:1px solid var(--border); border-radius:6px; padding:4px; }
.task-figures { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)) minmax(0,2.5fr); align-items:center; padding:10px 0; background:var(--muted); border-radius:8px; }
.task-figures > * { min-width:0; padding:0 clamp(8px,1.5vw,22px); }
.task-figures > * + * { border-inline-start:1px solid var(--border); }
.task-figures dt { font-size:13px; color:var(--muted-foreground); }
.task-figures dd { margin:0; font-size:19px; font-weight:700; font-variant-numeric:tabular-nums; }
.work-order .order-progress { margin-block:8px; }
.order-link { text-decoration:underline; text-underline-offset:3px; }
.ship-day { white-space:nowrap; }
.execution-tag { display:inline-flex; font-size:12px; line-height:1.5; border-radius:5px; color:var(--primary); background:var(--accent); padding:2px 7px; }
.execution-tag.due { background:#ffe7ab; color:#773703; }
@media(max-width:680px){
  .task-figures { grid-template-columns:repeat(3,minmax(0,1fr)); row-gap:8px; }
  .task-figures > :last-child { grid-column:1/-1; border:0; }
  .task-figures dd { font-size:16px; }
  .task-figures dt { font-size:12px; }
  .task-search { flex:1 1 100%; }
  .task-extra { justify-content:flex-start; }
  .reminder { padding:8px; }
}
.work-alert,.batch-tools { display:flex; flex-wrap:wrap; gap:6px 10px; align-items:center; font-size:13px; }
.cutting-task-actions button.attention-count, .cutting-task-actions button.attention-count strong { color:var(--cutting-attention-ink); }
.cutting-task-actions button.attention-count { background:var(--cutting-attention-surface); }
.work-alert { border-inline-start:3px solid currentColor; border-radius:6px; padding:6px 10px; color:var(--cutting-attention-ink); background:var(--cutting-attention-surface); }
.work-alert span { flex:1 1 130px; overflow-wrap:anywhere; }
.work-alert.task-alert { align-items:center; padding-block:4px; }
.work-alert.task-alert .cutting-task-warning { flex:1 1 130px; color:inherit; font-weight:600; }
.work-alert.task-alert .cutting-detail-link { min-height:32px; }
.work-order .work-alert { margin-top:6px; }
.work-balance { font-weight:600; color:var(--primary); }
.batch-tools button { min-height:34px; }
.batch-tools button[aria-disabled=true] { opacity:.65; cursor:wait; }
@media(max-width:540px){ .cutting-task-actions.with-handover { grid-template-columns:repeat(2,minmax(0,1fr)); } }
.work-orders { display:grid; gap:8px; margin-block:8px; }
.work-order { min-width:0; padding:10px 12px; border:1px solid var(--border); border-radius:10px; background:var(--card); font-size:13px; overflow-wrap:anywhere; }
.work-order > header, .work-summary, .work-line { display:flex; flex-wrap:wrap; align-items:center; gap:4px 10px; }
.work-order > header, .work-line, .work-line small { color:var(--muted-foreground); }
.work-order .cutting-detail-link { padding:0; min-height:24px; font-variant-numeric:tabular-nums; }
.work-state { margin-inline-start:auto; }
.work-state.started, .work-summary strong { color:var(--primary); }
.work-summary, .work-line { justify-content:space-between; margin-top:5px; }
.work-summary > span:first-child { font-weight:600; font-size:14px; }
.work-line { border-top:1px solid var(--border); padding-top:6px; }
.work-line > span { flex:1 1 130px; }
.work-line small { display:block; font-size:12px; }

.task-operations { display:flex; align-items:center; flex-wrap:wrap; gap:8px }
.task-operations:empty { display:none }
.task-operations + .cutting-task-reasons { border-top:1px solid var(--border); padding-top:8px }
.task-action-view { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px; margin-block: 8px; }
.task-action-view p { font-weight: 600; }
.task-result-page:focus-visible { outline: 2px solid var(--primary); outline-offset: 3px; border-radius: 2px; }
button[aria-disabled='true'] { opacity: .55; cursor: not-allowed; }
</style>
