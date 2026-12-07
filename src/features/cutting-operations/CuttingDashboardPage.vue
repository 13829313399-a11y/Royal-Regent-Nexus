<script setup lang="ts">
import { computed, inject, nextTick, onBeforeUnmount, onMounted, ref, useId } from 'vue'
import { routeLocationKey, routerKey, RouterLink, type LocationQueryRaw } from 'vue-router'
import { ChevronRight } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import CuttingTaskBoard from './CuttingTaskBoard.vue'
import CuttingVisualCard from './CuttingVisualCard.vue'
import CuttingProductionSummary from './CuttingProductionSummary.vue'
import CuttingWorkViews from './CuttingWorkViews.vue'
import { cuttingApi, errorMessage, type Access } from './api'
import { workspaceApi, businessDay, type PlanningView } from './workspaceApi'
import { cuttingDestination, cuttingQueryDay, scheduleBuckets, type ScheduleBucket, type TaskFilters } from './location'
import { orderProductName } from './orderDisplay'
import { watchCuttingWorkspace } from './workspaceRefresh'
import { CUTTING_BASE, CUTTING_FACTORY } from './navigation'
import { closingReadTime } from './closingPresentation'
import { trackReadFocus } from './readFocus'
import { getAuthenticationGeneration } from '@/lib/authenticationGeneration'
import type { CuttingOrder } from './ordersApi'
const route=inject(routeLocationKey,undefined)
const router=inject(routerKey,undefined)
const appliedTaskDay=ref<string>()
const day=computed(()=>appliedTaskDay.value??cuttingQueryDay(route?.query.day)??businessDay())
function taskLoaded(filters:TaskFilters){
  appliedTaskDay.value=filters.day
  if(!router||!route)return
  const query:LocationQueryRaw={...route.query,day:filters.day,task_q:filters.q||undefined,task_execution:filters.execution||undefined,task_scope:filters.scope==='daily'?undefined:filters.scope}
  delete query.task_day;delete query.task_query_day
  const target={path:route.path,query}
  if(router.resolve(target).fullPath!==route.fullPath)void router.replace(target)
}
const id=`cutting-workbench-${useId()}`
const result=ref<PlanningView>(),access=ref<Access>(),error=ref(''),busy=ref(false),query=ref(''),applied=ref('')
const readAt=ref(''),failedTarget=ref<string>(),retryButton=ref<HTMLButtonElement>(),resultTitle=ref<HTMLElement>()
function orderGroup(bucket:ScheduleBucket){
  return {path:`${CUTTING_BASE}/planning`,query:{factory:CUTTING_FACTORY,day:day.value,
    schedule_bucket:bucket,schedule_q:applied.value||undefined}}
}
let generation=0,alive=true
let readFocus:ReturnType<typeof trackReadFocus>
function clearSession(){generation++;readFocus?.cancel();result.value=undefined;access.value=undefined;readAt.value='';failedTarget.value=undefined;error.value='';busy.value=false}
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
    if(current()){result.value=value;applied.value=target;readAt.value=new Date().toISOString();failedTarget.value=undefined}
  }catch(e){if(current()){error.value=errorMessage(e)
    const status=(e as {response?:{status?:number}}).response?.status
    if(status===401||status===403){result.value=undefined;readAt.value='';failedTarget.value=undefined;access.value=undefined;window.dispatchEvent(new Event('cutting-authorization-recheck'))}
    else failedTarget.value=target
  }}
  finally{
    if(current()){busy.value=false;await nextTick()}
    if(focus?.finish()&&current()){
      if(failedTarget.value!==undefined)retryButton.value?.focus()
      else if(retry&&result.value)resultTitle.value?.focus()
    }
  }
}
onMounted(()=>{window.addEventListener('auth-session-boundary-changed',clearSession);void load()})
onBeforeUnmount(()=>{alive=false;generation++;readFocus?.cancel();window.removeEventListener('auth-session-boundary-changed',clearSession)})
watchCuttingWorkspace(()=>void load())
</script>
<template>
  <section class="cutting-page cutting-review-page cutting-workbench">
    <header class="cutting-page-heading"><div><h1>生产工作台</h1><p>订单进度、生产排期与每日记录，一处办理。</p></div></header>
    <CuttingWorkViews active="daily" />
    <div v-if="failedTarget!==undefined||error" class="cutting-error">
      <p v-if="error" role="alert">{{result?'刷新失败，仍显示上次结果，请检查连接后重试。':error}}</p>
      <p v-if="failedTarget!==undefined" class="cutting-muted">{{busy?'正在按原条件重试':'重试目标'}}：订单／货号 {{failedTarget||'全部'}}。</p>
      <button v-if="failedTarget!==undefined" ref="retryButton" type="button" class="cutting-detail-link" :disabled="busy" @click="load(false,$event,true)">按原条件重试订单进度</button>
    </div>
    <p v-if="access&&!access.enabled" class="cutting-notice">生产工作台尚未启用，请联系授权负责人。</p>
    <template v-if="access?.enabled&&access.orders_schema_ready">
      <div class="cutting-workbench-body">
      <CuttingTaskBoard cards reporting actionable @loaded-query="taskLoaded" />
      <section aria-label="订单进度" class="cutting-workbench-orders">
        <nav class="cutting-workbench-summary" aria-label="订单排期汇总">
          <RouterLink v-for="(label,bucket) in scheduleBuckets" :key="bucket" :to="orderGroup(bucket)"
            :class="{'cutting-workbench-pending':bucket==='unscheduled'}">
            <span>{{label}}</span>
            <span class="cutting-workbench-amount">{{result?.stats[bucket==='all'?'total':bucket]??'—'}} <small>笔</small></span>
            <ChevronRight :size="15" aria-hidden="true" />
          </RouterLink>
        </nav>
        <div class="cutting-card-section-heading"><h2 ref="resultTitle" tabindex="-1">订单进度</h2><form class="order-toolbar" @submit.prevent="load(true,$event)"><label :for="id">订单／货号<input :id="id" v-model="query" name="workbench_order_q" maxlength="80" /></label><Button type="submit" :disabled="busy">查询订单</Button></form><RouterLink class="cutting-detail-link" :to="{path:`${CUTTING_BASE}/planning`,query:{factory:CUTTING_FACTORY}}">全部订单 →</RouterLink></div>
        <p v-if="busy" role="status">{{result?'正在刷新订单进度，仍显示上次结果…':'正在读取订单进度…'}}</p>
        <p v-if="readAt" class="cutting-muted">已应用：订单／货号 {{applied||'全部'}} · 取数时间：<time :datetime="readAt">{{closingReadTime(readAt)}}</time></p>
        <p v-if="query!==applied" role="status" class="cutting-muted">订单筛选尚未应用。</p>
        <div class="cutting-visual-grid">
          <CuttingVisualCard v-for="row in result?.data.slice(0,3)" :key="row.line_id" :title="String(row.snapshot.reference_no??'未填写订单号')" :eyebrow="`${row.snapshot.customer_name??''} · ${orderProductName(row.snapshot)}`" :status="row.needs_receipt?'待确认':row.planning_summary?.published_stale?'排期待复核':row.planning_summary?.published_version?'计划已发布':'待排期'" :detail-label="orderAction(row)" :to="{...cuttingDestination(row.line_id,day.slice(0,7),'planning'),query:{...cuttingDestination(row.line_id,day.slice(0,7),'planning').query,day,task_day:day}}">
            <p>订单 {{row.snapshot.quantity??'—'}} {{row.snapshot.order_unit??'原单单位'}} · 工程目标 {{row.current?.data.target_sets??'待核定'}} <span v-if="row.current?.data.target_sets!=null">套</span></p>
            <CuttingProductionSummary v-if="access.reporting_schema_ready&&row.current" :line-id="row.line_id" :as-of="day" compact />
          </CuttingVisualCard>
        </div>
        <p v-if="result&&!result.data.length" class="cutting-no-records">{{applied?'当前筛选无匹配订单，请清除筛选后查询。':'暂无已下发裁床订单。'}}</p>
      </section>
      </div>
    </template>
  </section>
</template>
