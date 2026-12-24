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
import { workspaceApi,businessDay,type TaskView } from './workspaceApi'
import { errorMessage } from './api'
import { cuttingDestination, cuttingQueryDay, reportingTaskFilters, sameTaskFilters, type TaskFilters, workbenchOrigin, workbenchTaskPage } from './location'
const props=defineProps<{reporting?:boolean;cards?:boolean;actionable?:boolean;permissions?:string[];workbenchOrder?:string}>()
const canWriteReport=computed(()=>props.permissions?.includes('report_write')??false)
const canWritePlan=computed(()=>props.permissions?.includes('plan_write')??false)
const emit=defineEmits<{ 'loaded-query': [filters: TaskFilters, lineId: unknown, rows: TaskView['data'], page:number]; 'reading-query': [] }>()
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
  unreported:{label:'待填数任务',empty:'当前筛选没有待填数任务。'},
  acceptance:{label:'待验收任务',empty:'当前筛选没有待验收任务。'},
  abnormal:{label:'异常任务',empty:'当前筛选没有异常任务。'},
}
const actionView=computed(()=>props.actionable?actionViews[scope.value]:undefined)
const retryButtonId=`${filterId}-retry`, resultPager=ref<HTMLElement>()
const retryFocusCleanups=new Set<()=>void>()
const unapplied=computed(()=>day.value!==baseFilters.value.day||query.value!==baseFilters.value.q||execution.value!==baseFilters.value.execution)
let generation=0,alive=true
const tabs=computed(()=>props.reporting?[
  {id:'daily',label:'每日任务'},{id:'unreported',label:'待填任务'},{id:'acceptance',label:'待验收'},{id:'abnormal',label:'异常待办'},{id:'reported',label:'已填报任务'},{id:'history',label:'计划外与历史实绩'},
]:[{id:'daily',label:'当日生产任务'},{id:'abnormal',label:'异常任务'},{id:'history',label:'历史与计划外实绩'}])
const visibleTabs=computed(()=>props.actionable?tabs.value.filter(item=>['daily','reported','history'].includes(item.id)):tabs.value)
const viewLabel=(value:string)=>tabs.value.find(tab=>tab.id===value)?.label??value
const targetLabel=(value:TaskQuery)=>`${value.day}；订单号／货号 ${value.q||'全部'}；执行方 ${value.execution==='internal'?'本厂':value.execution==='outsourced'?'外发':'本厂与外发'}；${viewLabel(value.scope)}，第 ${value.page} 页`
const metrics=computed(()=>{const s=result.value?.stats;return props.reporting?[
  {label:'当日应报任务',value:s?.tasks??'—',unit:'项'},
  {label:'已填报任务',value:s?.reported??'—',unit:'项',hint:'已有生效日报，包含明确填零'},
  {label:'未填报任务',value:s?.unreported??'—',unit:'项',hint:'保存草稿不计入已填报'},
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
  return {...target,query:{...target.query,...origin.value,day:date,task_day:date,...(canWriteReport.value
    ? {quick_report:'1',quick_reported:row.reported?'1':undefined}
    : {reporting_view:'records'})}}
}
function exceptionLink(row:TaskView['data'][number],reason:string) {
  const date=result.value?.day??day.value
  if(reason===missingReport&&!canWriteReport.value)return reportDestination(row)
  if(reason===pendingReadiness){
    const target=cuttingDestination(row.line_id,date.slice(0,7),'planning')
    return {...target,query:{...target.query,...origin.value,day:date,plan_action:'readiness'}}
  }
  const isReport=reason==='外发收回待验收'||reason==='已结束业务日未填报'
  const target=cuttingDestination(row.line_id,date.slice(0,7),isReport?'reporting':'planning','task',row.task_id)
  return {...target,query:{...target.query,...origin.value,day:date,...(isReport?{task_day:date,reporting_view:reason==='外发收回待验收'?'external':'records'}:{})}}
}
const pendingReadiness='物料及前置条件待实际核定'
const missingReport='已结束业务日未填报'
const exceptionLabels:Record<string,string>={'外发收回待验收':'收回与验收',[missingReport]:'补填当日日报','计划依据已变更':'复核计划','计划已逾期未完成':'核对逾期计划',[pendingReadiness]:'核定执行条件'}
function exceptionLabel(reason:string,fallback=reason){
  if(reason===missingReport&&!canWriteReport.value)return '查看日报'
  if((reason===pendingReadiness||reason===stalePlan)&&!canWritePlan.value)return '查看排期'
  if(reason===waitingAcceptance&&!canCheckExternal.value)return '查看外发记录'
  return exceptionLabels[reason]??fallback
}
const waitingAcceptance='外发收回待验收'
const stalePlan='计划依据已变更'
const canCheckExternal=computed(()=>props.permissions?.includes('acceptance_write')??false)
function readOnlyReportAction(row:TaskView['data'][number]){
  return !canWriteReport.value && !row.historical && !row.reasons.includes(waitingAcceptance)
    && (row.reported || !row.reasons.includes(stalePlan))
}
function showCumulative(row:TaskView['data'][number]){
  return props.actionable && (scope.value==='abnormal'||scope.value==='acceptance') && row.planned===0 && row.target_sets>0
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
  return {label:canWriteReport.value?(row.reported?'查看／更正日报':'填数'):'查看日报',to:reportDestination(row)}
}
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
  emit('reading-query')
  let target={...request}
  const lineId=route?.query.line_id
  const ticket=++generation;busy.value=true;error.value='';pageNotice.value='';result.value=undefined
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
    if(target.page>Math.max(1,Math.ceil(value.total/value.page_size))){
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
function change(value:string){void read({...baseFilters.value,scope:value,page:1})}
function changeActionScope(value:string){
  if(!busy.value)change(value)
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
  void load(props.workbenchOrder!==undefined?workbenchTaskPage(route?.query.task_page):1)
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
      <h2 ref="workbenchTitle" :id="workbenchOrder!==undefined?'cutting-workbench-tasks':undefined" tabindex="-1">当日任务</h2>
      <div class="cutting-task-actions">
        <button type="button" :aria-pressed="scope==='unreported'" :aria-disabled="busy" @click="changeActionScope('unreported')">待填数 <strong>{{actionStats?.unreported??'—'}}</strong></button>
        <button type="button" :aria-pressed="scope==='acceptance'" :aria-disabled="busy" @click="changeActionScope('acceptance')">待验收 <strong>{{actionStats?.waiting_acceptance??'—'}}</strong></button>
        <button type="button" :aria-pressed="scope==='abnormal'" :aria-disabled="busy" @click="changeActionScope('abnormal')">异常 <strong>{{actionStats?.abnormal??'—'}}</strong></button>
      </div>
    </header>
    <component :is="actionable?'details':'div'" class="cutting-review-filters" :class="{'cutting-task-filter':actionable}">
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
      <p v-if="applied" class="cutting-muted">上次成功查询：{{cards?`${applied.day} · ${applied.q||'全部订单'} · ${viewLabel(applied.scope)}`:targetLabel(applied)}}。</p>
      <p v-if="unapplied" class="cutting-muted" role="status">{{failedQuery?'当前输入尚未成功应用。':'筛选有未查询的修改。'}}切换任务视图、翻页及刷新沿用已应用筛选。</p>
    </component>
    <div v-if="cards" class="cutting-task-summary"><span>当日计划 <strong>{{result?.stats.planned??'—'}}</strong> 套</span><span>合格 <strong>{{result?.stats.completed??'—'}}</strong> 套</span><span>已报 <strong>{{result?.stats.reported??'—'}}／{{result?.stats.tasks??'—'}}</strong> 项</span></div>
    <CuttingMetrics v-else :items="metrics" />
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
      <CuttingSubnav :model-value="scope" :items="visibleTabs" @update:model-value="change" />
      <div v-if="actionView" class="task-action-view">
        <p role="status">{{actionView.label}}<span v-if="result"> · {{result.total}} 项</span></p>
        <Button type="button" variant="outline" size="sm" :disabled="busy" @click="returnToDaily">返回每日任务</Button>
      </div>
      <p v-if="busy" role="status">{{readingTarget?.retry?`正在按原条件重试：${targetLabel(readingTarget)}。`:'正在核对有效计划与生产实绩…'}}</p>
      <p v-if="pageNotice" class="cutting-muted" role="status">{{pageNotice}}</p>
      <div v-if="error||(readingTarget?.retry&&failedQuery)">
        <p v-show="error" role="alert">{{error}}</p>
        <Button v-if="failedQuery" :id="retryButtonId" type="button" variant="outline" :aria-disabled="busy" @click="retry">按原条件重试（第 {{readingTarget?.page??failedQuery.page}} 页）</Button>
      </div>
      <p v-if="failedQuery&&!busy" class="cutting-muted">重试目标：{{targetLabel(failedQuery)}}。保留尚未查询的新输入，重试不提交业务记录。</p>
      <details v-if="cards" class="cutting-task-definition"><summary>统计口径</summary><p class="cutting-muted">应报任务以当日有效发布日计划为准；外厂自报不计合格完成。实收条件待核定不直接判为缺料。</p></details>
      <p v-else class="cutting-muted">应报任务以当日有效发布日计划为准；外厂自报不计合格完成。实收条件待核定不直接判为缺料。</p>
      <div v-if="cards" class="cutting-visual-grid">
        <CuttingVisualCard v-for="row in result?.data" :key="row.line_id+row.task_id" :title="row.task_name" :eyebrow="`${row.order_no} · ${row.customer} · ${row.item_no}`" :status="row.reasons.length?row.reasons.join(' · '):row.reported?'已填报':'待填报'" :value="showCumulative(row)?row.completed+' / '+row.target_sets:row.day_completed+' / '+row.planned" :unit="showCumulative(row)?'套 · 累计合格／任务目标':'套 · 当日合格／计划'" :progress="row.planned>0?row.day_completed/row.planned*100:undefined" :to="taskDetail(row)" :hide-detail="actionable&&readOnlyReportAction(row)">
          <p>{{row.resource_name}} · {{row.execution==='internal'?'本厂':'外发'}}<span v-if="!showCumulative(row)"> · 累计完成 {{row.completed}}／{{row.target_sets}} 套</span></p>
          <p class="cutting-muted">当日已交接 {{row.day_handed}} 套<span v-if="row.execution==='outsourced'"> · 收回 {{row.returned}}／验收 {{row.accepted}} 套</span></p>
          <template #headingAction><RouterLink class="cutting-card-action" :to="actionable?taskAction(row).to:reportDestination(row)">{{actionable?taskAction(row).label:canWriteReport?'填数／办理':'查看日报'}}</RouterLink></template>
          <div v-if="row.reasons.length||(actionable&&hasReportDraft(row))" class="cutting-task-reasons">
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
          <td><StatusPill :label="row.reported?'已填报':row.planned?'未填报':'计划外实绩'" compact /></td>
          <td><p v-for="reason in row.reasons" :key="reason">{{reason}}</p><span v-if="!row.reasons.length">—</span></td>
          <td><div class="cutting-master-actions">
            <Button as-child size="sm" variant="outline"><RouterLink :to="canWriteReport?taskDetail(row):reportDestination(row)">{{canWriteReport?'填数／查看':'查看日报'}}</RouterLink></Button>
            <Button v-for="reason in row.reasons" :key="reason" as-child size="sm" variant="outline"><RouterLink :to="exceptionLink(row,reason)">{{exceptionLabel(reason,'处理异常')}}</RouterLink></Button>
          </div></td>
        </tr></tbody>
      </table></div>
      <p v-if="result&&!result.total" class="cutting-no-records">{{actionView?.empty??'当前筛选范围暂无任务。可换一个业务日期，或切换任务视图。'}}</p>
      <nav v-if="result" class="order-pagination" aria-label="生产任务分页"><span ref="resultPager" tabindex="-1" aria-live="polite" class="task-result-page">第 {{result.page}} 页 · 共 {{result.total}} 项</span><template v-if="result.total"><Button variant="outline" :disabled="busy||result.page<=1" @click="load(result.page-1)">上一页</Button><Button variant="outline" :disabled="busy||result.page*50>=result.total" @click="load(result.page+1)">下一页</Button></template></nav>
    </component>
  </div>
</template>
<style scoped>
.task-action-view { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px; margin-block: 8px; }
.task-action-view p { font-weight: 600; }
.task-result-page:focus-visible { outline: 2px solid var(--primary); outline-offset: 3px; border-radius: 2px; }
button[aria-disabled='true'] { opacity: .55; cursor: not-allowed; }
</style>
