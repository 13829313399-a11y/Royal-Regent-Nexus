<script setup lang="ts">
import { computed, inject, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { routeLocationKey, routerKey, type LocationQueryRaw } from 'vue-router'
import { RefreshCw } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import CuttingTaskBoard from './CuttingTaskBoard.vue'
import CuttingReportingPage from './CuttingReportingPage.vue'
import type { TaskHandling } from './reportingApi'
import CuttingOrdersPage from './CuttingOrdersPage.vue'
import CuttingWorkViews from './CuttingWorkViews.vue'
import { cuttingApi, errorMessage, type Access } from './api'
import { businessDay, type TaskRow } from './workspaceApi'
import { cuttingQueryDay, readScheduleKeyword, type TaskFilters, type TaskListPosition, workbenchOrigin, workbenchTaskPage, workbenchOrderQuery } from './location'
import { watchCuttingWorkspace } from './workspaceRefresh'
import { CUTTING_FACTORY, CUTTING_WORKSPACES } from './navigation'
import { trackReadFocus } from './readFocus'
import { getAuthenticationGeneration } from '@/lib/authenticationGeneration'
import { ordersApi, type CuttingOrder } from './ordersApi'
const route=inject(routeLocationKey,undefined)
const router=inject(routerKey,undefined)
const workbenchPath=route?.path
const appliedTaskDay=ref<string>()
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
const taskPosition=ref<TaskListPosition>()
function taskLoaded(filters:TaskFilters, _id:unknown, _rows:TaskRow[], page:number){
  taskPosition.value={...filters,page}
  appliedTaskDay.value=filters.day
  replaceWorkbenchQuery(query=>{
    Object.assign(query,{task_page:page>1?String(page):undefined,day:filters.day,task_q:filters.q||undefined,task_execution:filters.execution||undefined,task_scope:filters.scope==='daily'?undefined:filters.scope})
    delete query.task_day
    delete query.task_query_day
  })
}
const access=ref<Access>(),error=ref(''),busy=ref(false)
const applied=computed(()=>readScheduleKeyword(route?.query)||workbenchOrderQuery(route?.query.workbench_q))
let generation=0,alive=true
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
function batched(kind:'daily'|'handover',count:number,date:string) {
  clearNotice()
  handlingNotice.value=date+' · '+(kind==='daily'?'批量报产已生效':'批量交接已发出，待下道签收')+'，共 '+count+' 项。'
  if(kind==='daily' && access.value?.permissions.includes('handover_write'))batchHandoverDay.value=date
}
function handled(message:string,_lineId:string,next?:TaskHandling,quantity?:number){
  clearNotice()
  if(next&&quantity)nextHandover.value={target:next,quantity}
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
function clearSession(){
  generation++
  detailRequest++
  handling.value=previewOrder.value=access.value=undefined
  clearNotice()
  detailPending.value=busy.value=false
  detailError.value=error.value=''
  taskPosition.value=undefined
  appliedTaskDay.value=undefined
}
const origin=computed(()=>workbenchOrigin(taskPosition.value??{day:day.value,q:'',execution:'',scope:'daily',page:workbenchTaskPage(route?.query.task_page)},applied.value))
function changeDay(event:Event){
  const input=event.target as HTMLInputElement
  const board=taskBoard.value
  if(!board)return
  board.openDay(input.value)
  input.value=board.day
}
async function load(event?:Event){
  const ticket=++generation,auth=getAuthenticationGeneration()
  const current=()=>alive&&ticket===generation&&auth===getAuthenticationGeneration()
  const focus=trackReadFocus(event)
  busy.value=true
  error.value=''
  try{
    const rights=await cuttingApi.access()
    if(current())access.value=rights
  }catch(e){
    if(!current())return
    error.value=errorMessage(e)
    const status=(e as {response?:{status?:number}}).response?.status
    if(status===401||status===403){
      access.value=undefined
      window.dispatchEvent(new Event('cutting-authorization-recheck'))
    }
  }finally{
    if(current()){busy.value=false;await nextTick()}
    if(focus?.finish()&&current())document.getElementById(error.value?'retry-workbench':'cutting-workbench-tasks')?.focus()
  }
}
onMounted(()=>{
  window.addEventListener('auth-session-boundary-changed',clearSession)
  void load()
})
onBeforeUnmount(()=>{alive=false;generation++;window.removeEventListener('auth-session-boundary-changed',clearSession)})
watchCuttingWorkspace(()=>void load())
</script>
<template>
  <section class="cutting-page cutting-review-page cutting-workbench">
    <header class="execution-heading">
      <h1 class="sr-only" data-route-motion-anchor>生产工作台</h1>
      <CuttingWorkViews active="daily" :task-origin="origin" />
      <div v-if="taskBoard" class="execution-date">
        <input aria-label="业务日期" type="date" :value="taskBoard.day" :disabled="taskBoard.busy"
          @change="changeDay($event)" />
        <Button size="sm" variant="outline" type="button" :disabled="taskBoard.busy" @click="taskBoard?.load()">
          <RefreshCw aria-hidden="true" :size="15" />刷新
        </Button>
      </div>
    </header>
    <div v-if="error" class="cutting-error">
      <p role="alert">{{error}}</p>
      <button id="retry-workbench" type="button" class="cutting-detail-link" :disabled="busy" @click="load($event)">重试加载工作台</button>
    </div>
    <p v-if="access&&!access.enabled" class="cutting-notice">生产工作台尚未启用，请联系授权负责人。</p>
    <p v-else-if="access&&(!access.orders_schema_ready||!access.permissions.includes('read'))" class="cutting-notice">当前无法查看生产任务。</p>
    <template v-else-if="access">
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
      <CuttingTaskBoard ref="taskBoard" cards reporting actionable direct @batched="batched" @handle="handleTask" @order="(event,row)=>showOrder(event,row)" @plan="(event,row)=>showOrder(event,row,true)" :permissions="access.permissions" :workbench-order="applied" @loaded-query="taskLoaded" />
      </div>
    </template>
  </section>
</template>
<style scoped>
.execution-heading,.execution-date { display:flex; align-items:center; gap:8px; }
.execution-heading { flex-wrap:wrap; border-bottom:1px solid var(--border); padding-bottom:2px; }
.execution-heading :deep(.cutting-work-views) { border:0; }
.execution-date { margin-inline-start:auto; }
.execution-date input { font-size:14px; padding:5px 10px; min-height:34px; width:auto; color:var(--foreground); background:var(--card); border:1px solid var(--border); border-radius:8px; }
.cutting-workbench-body { padding:clamp(8px,1vw,16px); background:var(--card); border:1px solid var(--border); border-radius:14px; }
@media(max-width:680px){.execution-date { margin-inline-start:0; padding-bottom:6px; }}

.cutting-workbench { --cutting-attention-ink:#864509; --cutting-attention-surface:#fff3db; }
:global(.dark .cutting-workbench) { --cutting-attention-ink:#ffda96; --cutting-attention-surface:#402d16; }
.report-receipt { display:flex; align-items:center; gap:6px 12px; flex-wrap:wrap; }
.report-receipt > span { margin-inline-end:auto; }
</style>
