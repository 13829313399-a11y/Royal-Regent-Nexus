<script setup lang="ts">
import { computed, inject, nextTick, onBeforeUnmount, onMounted, ref, useId } from 'vue'
import { routeLocationKey, routerKey, RouterLink, type LocationQueryRaw } from 'vue-router'
import { LayoutDashboard } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import CuttingTaskBoard from './CuttingTaskBoard.vue'
import CuttingReportingPage from './CuttingReportingPage.vue'
import type { TaskHandling } from './reportingApi'
import CuttingOrdersPage from './CuttingOrdersPage.vue'
import CuttingVisualCard from './CuttingVisualCard.vue'
import CuttingProductionSummary from './CuttingProductionSummary.vue'
import CuttingWorkViews from './CuttingWorkViews.vue'
import { cuttingApi, errorMessage, type Access } from './api'
import { workspaceApi, businessDay, type PlanningView, type TaskRow, type OrderAttention } from './workspaceApi'
import { cuttingDestination, cuttingQueryDay, readScheduleKeyword, scheduleBuckets, type ScheduleBucket, type TaskFilters, type TaskListPosition, workbenchOrigin, taskReportDestination, workbenchTaskPage, workbenchOrderQuery } from './location'
import { useOrderReadiness } from './useOrderReadiness'
import { orderProductName } from './orderDisplay'
import { watchCuttingWorkspace } from './workspaceRefresh'
import { CUTTING_BASE, CUTTING_FACTORY, CUTTING_WORKSPACES } from './navigation'
import { closingReadTime } from './closingPresentation'
import { requestScheduleHeadingFocus, takeScheduleReturnFocus, trackReadFocus } from './readFocus'
import { getAuthenticationGeneration } from '@/lib/authenticationGeneration'
import { ordersApi, type CuttingOrder } from './ordersApi'
import { useMediaQuery } from '@/composables/useMediaQuery'
const route=inject(routeLocationKey,undefined)
const router=inject(routerKey,undefined)
const workbenchPath=route?.path
const appliedTaskDay=ref<string>()
const narrow=useMediaQuery('(max-width: 1023px)')
let firstTasksLoaded=false,pendingReturnCard:HTMLAnchorElement|undefined
const day=computed(()=>appliedTaskDay.value??cuttingQueryDay(route?.query.task_query_day)??cuttingQueryDay(route?.query.task_day)??cuttingQueryDay(route?.query.day)??businessDay())
let locationUpdate=Promise.resolve()
function replaceWorkbenchQuery(update:(query:LocationQueryRaw)=>void){
  if(!router)return
  locationUpdate=locationUpdate.catch(()=>{}).then(async()=>{
    const current=router.currentRoute.value
    if(!alive||current.path!==workbenchPath||current.query.factory!==CUTTING_FACTORY)return
    const query:LocationQueryRaw={...current.query}
    update(query)
    const target={path:current.path,query,hash:current.hash}
    if(router.resolve(target).fullPath!==current.fullPath)await router.replace(target)
  })
}
const taskBoard=ref<InstanceType<typeof CuttingTaskBoard>>()
const attention=ref(new Map<string,OrderAttention>())
let attentionGeneration=0
const attentionError=ref(false)
async function setAttention(rows:OrderAttention[],filters?:TaskFilters) {
  const id=++attentionGeneration
  attentionError.value=false
  if(filters&&(filters.q||filters.execution)){
    // Progress cards have their own search, independent of the task filter and its page.
    attention.value.clear()
    try{
      const view=await workspaceApi.tasks({day:filters.day,scope:'daily',page:1,q:'',execution:''})
      if(!alive||id!==attentionGeneration)return
      rows=view.attention??[]
    }catch{
      if(alive&&id===attentionGeneration)attentionError.value=true
      return
    }
  }
  attention.value=new Map(rows.map(row=>[row.line_id,row]))
}
function openAttention(row:CuttingOrder,scope:'abnormal'|'handover') {
  taskBoard.value?.showAttention(String(row.snapshot.reference_no??''),scope)
}
const taskRows=ref<TaskRow[]>([])
const taskPosition=ref<TaskListPosition>()
function taskLoaded(filters:TaskFilters, _id:unknown, rows:TaskRow[], page:number){
  taskPosition.value={...filters,page}
  taskRows.value=rows
  appliedTaskDay.value=filters.day
  if(!firstTasksLoaded){
    firstTasksLoaded=true
    if(pendingReturnCard)revealReturnCard(pendingReturnCard)
    pendingReturnCard=undefined
  }
  replaceWorkbenchQuery(query=>{
    Object.assign(query,{task_page:page>1?String(page):undefined,day:filters.day,task_q:filters.q||undefined,task_execution:filters.execution||undefined,task_scope:filters.scope==='daily'?undefined:filters.scope})
    delete query.task_day
    delete query.task_query_day
  })
}
const id=`cutting-workbench-${useId()}`
const result=ref<PlanningView>(),access=ref<Access>(),error=ref(''),busy=ref(false)
const query=ref(readScheduleKeyword(route?.query)||workbenchOrderQuery(route?.query.workbench_q)),applied=ref(query.value)
const readAt=ref(''),failedTarget=ref<string>(),retryButton=ref<HTMLButtonElement>(),resultTitle=ref<HTMLElement>()
const summaryCards=ref<HTMLElement>()
let returnFocus:ReturnType<typeof takeScheduleReturnFocus>
function revealReturnCard(card:HTMLAnchorElement){
  void nextTick(()=>requestAnimationFrame(()=>{
    if(!alive||document.activeElement!==card)return
    const scroller=card.closest('.cutting-main')?.getBoundingClientRect()
    const rect=card.getBoundingClientRect()
    if(rect.top<Math.max(0,scroller?.top??0)||rect.bottom>Math.min(window.innerHeight,scroller?.bottom??window.innerHeight)){
      card.scrollIntoView?.({block:'center',inline:'nearest',behavior:'instant'})
    }
  }))
}
function orderGroup(bucket:ScheduleBucket){
  return {path:`${CUTTING_BASE}/planning`,query:{factory:CUTTING_FACTORY,day:day.value,
    schedule_bucket:bucket,schedule_q:applied.value||undefined}}
}
async function openOrderGroup(bucket:ScheduleBucket,event:MouseEvent){
  if(!router||event.defaultPrevented||event.button!==0||event.ctrlKey||event.metaKey||event.altKey||event.shiftKey)return
  event.preventDefault()
  const target=orderGroup(bucket)
  const path=router.resolve(target).fullPath
  const cancelFocus=event.detail===0?requestScheduleHeadingFocus(router,path,event):undefined
  try{
    await locationUpdate
    if(!alive||router.currentRoute.value.path!==workbenchPath){cancelFocus?.();return}
    const failure=await router.push(target)
    if(failure||router.currentRoute.value.fullPath!==path)cancelFocus?.()
  }catch(error){cancelFocus?.();throw error}
}
let generation=0,alive=true
let readFocus:ReturnType<typeof trackReadFocus>
const planningWorkspace = CUTTING_WORKSPACES.find(item => item.path === 'planning')!
const previewOrder = ref<CuttingOrder>()
let detailRequest=0
const handling=ref<TaskHandling>()
const handlingNotice=ref('')
const nextHandover=ref<{target:TaskHandling;quantity:number}>()
const batchHandoverDay=ref('')
function clearNotice(){
  handlingNotice.value=''
  nextHandover.value=undefined
  batchHandoverDay.value=''
}
const reviewPlan=ref(false)
function handleTask(target:TaskHandling){
  detailRequest++
  detailPending.value=false
  detailError.value=''
  clearNotice()
  handling.value=target
}
const reportRevisions=ref<Record<string,number>>({})
function batched(kind:'daily'|'handover',count:number,date:string) {
  clearNotice()
  handlingNotice.value=date+' · '+(kind==='daily'?'批量报产':'批量交接')+'已生效，共 '+count+' 项。'
  for(const row of result.value?.data.slice(0,3)??[]) {
    reportRevisions.value[row.line_id]=(reportRevisions.value[row.line_id]??0)+1
  }
  if(kind==='daily' && access.value?.permissions.includes('handover_write'))batchHandoverDay.value=date
}
function handled(message:string,lineId:string,next?:TaskHandling,quantity?:number){
  clearNotice()
  if(next&&quantity)nextHandover.value={target:next,quantity}
  reportRevisions.value[lineId]=(reportRevisions.value[lineId]??0)+1
  handlingNotice.value=message
  handling.value=undefined
}
const detailPending=ref(false),detailError=ref('')
async function showOrder(event:MouseEvent,row:Pick<CuttingOrder,'line_id'>,review=false) {
  if(event.defaultPrevented || event.button!==0 || event.ctrlKey || event.shiftKey || event.altKey || event.metaKey)return
  event.preventDefault()
  reviewPlan.value=review
  const id=++detailRequest
  const focus=trackReadFocus(event)
  detailError.value=''
  detailPending.value=true
  try {
    const order=await ordersApi.read(row.line_id)
    if(alive && id===detailRequest && order.line_id===row.line_id && (focus?.finish()??true))previewOrder.value=order
  } catch(e) {
    if(alive && id===detailRequest) {
      detailError.value=errorMessage(e)
      const status=(e as {response?:{status?:number}}).response?.status
      if(status===401||status===403)window.dispatchEvent(new Event('cutting-authorization-recheck'))
    }
  } finally {
    focus?.cancel()
    if(alive&&id===detailRequest)detailPending.value=false
  }
}
const orderHandling = useOrderReadiness(() => result.value?.data.slice(0, 3) ?? [], () => !!access.value?.permissions.includes('plan_write'))
function clearSession(){reportRevisions.value={};handling.value=undefined;clearNotice();setAttention([]);detailRequest++;detailPending.value=false;detailError.value='';previewOrder.value=undefined;taskRows.value=[];generation++;readFocus?.cancel();returnFocus?.focus.cancel();pendingReturnCard=undefined;result.value=undefined;access.value=undefined;readAt.value='';failedTarget.value=undefined;error.value='';busy.value=false}
const origin=computed(()=>workbenchOrigin(taskPosition.value??{day:day.value,q:'',execution:'',scope:'daily',page:workbenchTaskPage(route?.query.task_page)},applied.value))
function orderDetail(row:CuttingOrder){
  const target=cuttingDestination(row.line_id,day.value.slice(0,7),'planning')
  return {...target,query:{...target.query,...origin.value,day:day.value,task_day:day.value}}
}
const orderTaskLinks=computed(()=>{
  const tasksByOrder=new Map<string,TaskRow[]>()
  if(!access.value?.permissions.includes('report_write'))return new Map<string,ReturnType<typeof taskReportDestination> & {row:TaskRow}>()
  for(const row of taskRows.value){
    if(!row.planned||row.finished_early||row.historical||row.reasons.includes('计划依据已变更'))continue
    const tasks=tasksByOrder.get(row.line_id)??[]
    tasks.push(row)
    tasksByOrder.set(row.line_id,tasks)
  }
  return new Map(Array.from(tasksByOrder).filter(([,tasks])=>tasks.length===1).map(([id,[task]])=>{
    const target=taskReportDestination(task,day.value,true)
    return [id,{...target,query:{...target.query,...origin.value},row:task!}] as const
  }))
})
function orderAction(row:CuttingOrder){
  if(row.needs_receipt)return '核对订单变更'
  if(row.planning_summary?.published_stale)return '复核排期依据'
  return row.planning_summary?.published_version?'查看排期与进度':'查看排期条件'
}
async function load(apply=false,event?:Event,retry=false){
  readFocus?.cancel();const focus=readFocus=trackReadFocus(event)
  const target=retry?failedTarget.value??applied.value:apply?query.value:applied.value,ticket=++generation
  const auth=getAuthenticationGeneration()
  const current=()=>alive&&ticket===generation&&auth===getAuthenticationGeneration()
  busy.value=true;error.value=''
  try{
    const rights=await cuttingApi.access();if(!current())return
    access.value=rights
    if(!rights.enabled||!rights.orders_schema_ready||!rights.permissions.includes('read')){result.value=undefined;readAt.value='';failedTarget.value=undefined;return}
    const value=await workspaceApi.planning({page:1,q:target})
    if(current()){
      result.value=value;applied.value=target;readAt.value=new Date().toISOString();failedTarget.value=undefined
      replaceWorkbenchQuery(query=>{
        if ('workbench_q' in query) {
          query.workbench_q=target||undefined
          delete query.schedule_q
        } else query.schedule_q=target||undefined
      })
    }
  }catch(e){if(current()){error.value=errorMessage(e)
    const status=(e as {response?:{status?:number}}).response?.status
    if(status===401||status===403){result.value=undefined;readAt.value='';failedTarget.value=undefined;access.value=undefined;window.dispatchEvent(new Event('cutting-authorization-recheck'))}
    else failedTarget.value=target
  }}
  finally{
    if(current()){busy.value=false;await nextTick()}
    if(returnFocus&&current()){
      const {bucket,focus}=returnFocus
      returnFocus=undefined
      if(focus.finish()&&result.value){
        const card=summaryCards.value?.querySelector<HTMLAnchorElement>(`[data-schedule-bucket="${bucket}"]`)
        card?.focus({preventScroll:narrow.value})
        if(card&&narrow.value){
          if(!firstTasksLoaded)pendingReturnCard=card
          revealReturnCard(card)
        }
      }
    }
    if(focus?.finish()&&current()){
      if(failedTarget.value!==undefined)retryButton.value?.focus()
      else if(retry&&result.value)resultTitle.value?.focus()
    }
  }
}
onMounted(()=>{
  if(router&&route)returnFocus=takeScheduleReturnFocus(router,route.fullPath)
  window.addEventListener('auth-session-boundary-changed',clearSession)
  void load()
})
onBeforeUnmount(()=>{alive=false;generation++;readFocus?.cancel();returnFocus?.focus.cancel();window.removeEventListener('auth-session-boundary-changed',clearSession)})
watchCuttingWorkspace(()=>void load())
</script>
<template>
  <section class="cutting-page cutting-review-page cutting-workbench">
    <header class="cutting-workspace-heading">
      <LayoutDashboard aria-hidden="true" />
      <h1 data-route-motion-anchor>生产工作台</h1>
      <span class="cutting-muted">业务日期 {{day}}</span>
    </header>
    <CuttingWorkViews active="daily" :task-origin="origin" />
    <div v-if="failedTarget!==undefined||error" class="cutting-error">
      <p v-if="error" role="alert">{{result?'刷新失败，仍显示上次结果，请检查连接后重试。':error}}</p>
      <p v-if="failedTarget!==undefined" class="cutting-muted">{{busy?'正在按原条件重试':'重试目标'}}：订单／货号 {{failedTarget||'全部'}}。</p>
      <button v-if="failedTarget!==undefined" ref="retryButton" type="button" class="cutting-detail-link" :disabled="busy" @click="load(false,$event,true)">按原条件重试订单进度</button>
    </div>
    <p v-if="access&&!access.enabled" class="cutting-notice">生产工作台尚未启用，请联系授权负责人。</p>
    <template v-if="access?.enabled&&access.orders_schema_ready">
      <p v-if="detailPending" role="status">正在读取订单…</p><p v-if="detailError" role="alert">{{detailError}}</p>
      <div v-if="handlingNotice" role="status" class="cutting-notice report-receipt">
        <span>{{handlingNotice}}</span>
        <Button v-if="nextHandover&&access.permissions.includes('handover_write')" type="button" size="sm" aria-haspopup="dialog" @click="handleTask(nextHandover.target)">立即交接 {{nextHandover.quantity}} 套</Button>
        <Button v-else-if="batchHandoverDay&&access.permissions.includes('handover_write')" type="button" size="sm" variant="outline" @click="taskBoard?.showHandover(batchHandoverDay);clearNotice()">查看待交接</Button>
        <button type="button" class="cutting-detail-link" @click="clearNotice">关闭</button>
      </div>
      <CuttingReportingPage v-if="handling" :direct="handling" @dismiss="handling=undefined" @handled="handled" />
      <CuttingOrdersPage v-if="previewOrder" :workspace="planningWorkspace" :preview="{order:previewOrder,rights:access,origin,day,reviewPlan}"
        @dismiss="previewOrder=undefined" @changed="load()" />
      <div class="cutting-workbench-body">
      <CuttingTaskBoard ref="taskBoard" cards reporting actionable direct @attention="setAttention" @batched="batched" @handle="handleTask" @order="(event,row)=>showOrder(event,row)" @plan="(event,row)=>showOrder(event,row,true)" :permissions="access.permissions" :workbench-order="applied" @reading-query="taskRows=[]" @loaded-query="taskLoaded" />
      <section aria-labelledby="cutting-order-progress" class="cutting-workbench-orders cutting-workbench-panel">
        <h2 id="cutting-order-progress" ref="resultTitle" tabindex="-1" class="cutting-workbench-panel-title">订单进度</h2>
        <nav ref="summaryCards" class="cutting-workbench-summary" aria-label="订单排期汇总">
          <RouterLink v-for="(label,bucket) in scheduleBuckets" :key="bucket" :to="orderGroup(bucket)" custom v-slot="{href}">
            <a :href="href" :data-schedule-bucket="bucket" :class="{'cutting-workbench-pending':bucket==='unscheduled'}" @click="openOrderGroup(bucket,$event)">
            <span>{{label}}</span>
            <span class="cutting-workbench-amount">{{result?.stats[bucket==='all'?'total':bucket]??'—'}} <small>笔</small></span>
            </a>
          </RouterLink>
        </nav>
        <div class="cutting-card-section-heading"><form class="order-toolbar" @submit.prevent="load(true,$event)"><label :for="id">订单／货号<input :id="id" v-model="query" name="workbench_order_q" maxlength="80" /></label><Button type="submit" :disabled="busy">查询订单</Button></form><RouterLink class="cutting-detail-link" :to="{path:`${CUTTING_BASE}/planning`,query:{factory:CUTTING_FACTORY}}">订单总台账 →</RouterLink></div>
        <p v-if="busy" role="status" :class="{ 'sr-only': !!result && failedTarget===undefined && query===applied }">{{result?'正在刷新订单进度，仍显示上次结果…':'正在读取订单进度…'}}</p>
        <p v-if="readAt" class="cutting-muted" :class="{ 'sr-only':failedTarget===undefined && query===applied && !applied }">已应用：订单／货号 {{applied||'全部'}} · 取数时间：<time :datetime="readAt">{{closingReadTime(readAt)}}</time></p>
        <p v-if="query!==applied" role="status" class="cutting-muted">订单筛选尚未应用。</p>
        <p v-if="attentionError" role="alert">订单提醒暂不可用，请刷新任务。</p>
        <div class="cutting-visual-grid">
          <CuttingVisualCard v-for="row in result?.data.slice(0,3)" :key="row.line_id" :title="String(row.snapshot.reference_no??'未填写订单号')" :status="orderHandling(row).status" hide-detail>
            <template #title><button type="button" aria-haspopup="dialog" class="cutting-detail-link order-no" @click="showOrder($event,row)">{{row.snapshot.reference_no??'查看订单'}}</button></template>
            <p class="cutting-order-card-product"><strong>货号 {{row.snapshot.product_no??'—'}}</strong> <span v-if="row.snapshot.customer_name" class="cutting-muted">· {{row.snapshot.customer_name}}</span> <span class="cutting-muted">· {{orderProductName(row.snapshot)}} · 订单数量 {{row.snapshot.quantity??'—'}} {{row.snapshot.order_unit??'原单单位'}}</span></p>
            <CuttingProductionSummary v-if="access.reporting_schema_ready&&row.current" :line-id="row.line_id" :as-of="day" :revision="reportRevisions[row.line_id]" compact />
            <p v-else class="cutting-muted">生产实绩暂不可用</p>
            <div v-if="attention.has(row.line_id)" class="order-attention">
              <button type="button" v-if="attention.get(row.line_id)?.reasons.length" class="cutting-detail-link order-warning" @click="openAttention(row,'abnormal')">异常 · {{attention.get(row.line_id)?.reasons.join(' · ')}} →</button>
              <button type="button" v-if="attention.get(row.line_id)?.unhanded" class="cutting-detail-link" @click="openAttention(row,'handover')">查看待交接 →</button>
            </div>
            <p v-if="orderHandling(row).todo" class="cutting-card-todo"><strong>待办</strong> {{orderHandling(row).todo}}</p>
            <template #action>
              <RouterLink v-if="orderTaskLinks.has(row.line_id)" custom :to="orderTaskLinks.get(row.line_id)!" v-slot="{href}">
                <a class="cutting-card-action" :href="href" aria-haspopup="dialog" @click.exact.prevent="handleTask({row:orderTaskLinks.get(row.line_id)!.row,day,kind:'daily'})">填数／办理</a>
              </RouterLink>
              <RouterLink :to="orderDetail(row)" custom v-slot="{href}">
                <a :href="href" class="cutting-detail-link" aria-haspopup="dialog" @click="showOrder($event,row)">{{orderAction(row)}} <span aria-hidden="true">→</span></a>
              </RouterLink>
            </template>
          </CuttingVisualCard>
        </div>
        <p v-if="result&&!result.data.length" class="cutting-no-records">{{applied?'当前筛选无匹配订单，请清除筛选后查询。':'暂无已下发裁床订单。'}}</p>
      </section>
      </div>
    </template>
  </section>
</template>
<style scoped>
.cutting-workbench { --cutting-attention-ink: #864509; --cutting-attention-surface: #fff3db; }
:global(.dark .cutting-workbench) { --cutting-attention-ink:#ffda96; --cutting-attention-surface:#402d16; }
.report-receipt, .order-attention { display:flex; align-items:center; gap:6px 12px; flex-wrap:wrap; }
.report-receipt > span { margin-inline-end:auto; }
.order-no { font-size:inherit; font-weight:inherit; padding:0; overflow-wrap:anywhere; }
.order-warning { color:var(--cutting-attention-ink); background:var(--cutting-attention-surface); padding:4px 8px; border-radius:6px; text-align:start; }
</style>
