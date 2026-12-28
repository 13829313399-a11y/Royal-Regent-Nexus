<script setup lang="ts">
import { watchCuttingWorkspace } from './workspaceRefresh'
import {onBeforeUnmount,ref,watch} from 'vue'
import {workspaceApi,type PlanningView} from './workspaceApi'
import {errorMessage} from './api'
import { RouterLink } from 'vue-router'
import { scheduleBuckets, type ScheduleBucket } from './location'
import { CUTTING_BASE, CUTTING_FACTORY } from './navigation'
import { trackReadFocus } from './readFocus'
import { getAuthenticationGeneration } from '@/lib/authenticationGeneration'
import {Button} from '@/components/ui/button'
const props=defineProps<{query:string;status:string;planStatus?:string;refresh?:number;bucket?:ScheduleBucket;day?:string}>()
const emit=defineEmits<{select:[event:MouseEvent,bucket:ScheduleBucket]}>()
const result=ref<PlanningView>(),error=ref(''),busy=ref(false)
const summary=ref<HTMLElement>()
let generation=0,alive=true
function target(bucket:ScheduleBucket){
  return {path:CUTTING_BASE+'/planning',query:{factory:CUTTING_FACTORY,day:props.day,schedule_bucket:bucket,
    schedule_q:props.query||undefined,schedule_status:props.status||undefined,schedule_plan_status:props.planStatus||undefined}}
}
function select(event:MouseEvent,bucket:ScheduleBucket){
  if(event.defaultPrevented||event.button!==0||event.ctrlKey||event.shiftKey||event.altKey||event.metaKey)return
  event.preventDefault()
  emit('select',event,bucket)
}
function clear(){
  generation++
  result.value=undefined
  error.value=''
  busy.value=false
}
window.addEventListener('auth-session-boundary-changed',clear)
async function load(event?:MouseEvent){
  const ticket=++generation,auth=getAuthenticationGeneration()
  const current=()=>alive&&ticket===generation&&auth===getAuthenticationGeneration()
  const focus=trackReadFocus(event)
  busy.value=true
  if(!event)error.value=''
  try{
    const value=await workspaceApi.planning({include_stock:false,q:props.query,status:props.status||undefined,plan_status:props.planStatus||undefined})
    if(current()){result.value=value;error.value=''}
  }catch(e){
    if(!current())return
    const status=(e as {response?:{status?:number}}).response?.status
    if(status===401||status===403){
      clear()
      window.dispatchEvent(new Event('cutting-authorization-recheck'))
    }else error.value=errorMessage(e)
  }finally{
    if(current())busy.value=false
    if(focus?.finish()&&current()&&!error.value)summary.value?.focus()
  }
}
watch(() => [props.query, props.status, props.planStatus, props.refresh] as const, (filters, previous) => {
  if (!previous || filters.slice(0, 3).some((filter, index) => filter !== previous[index])) result.value = undefined
  void load()
}, {immediate:true})
onBeforeUnmount(()=>{alive=false;clear();window.removeEventListener('auth-session-boundary-changed',clear)})
watchCuttingWorkspace(()=>void load())
</script>
<template>
  <div>
    <nav ref="summary" class="cutting-workbench-summary" tabindex="-1" aria-label="订单排期汇总">
      <RouterLink v-for="(label,key) in scheduleBuckets" :key="key" :to="target(key)" custom v-slot="{href}">
        <a :href="href" :data-schedule-bucket="key" :aria-current="bucket===key?'true':undefined" @click="select($event,key)">
          <span>{{label}}</span>
          <span class="cutting-workbench-amount">{{result?.stats[key==='all'?'total':key]??'—'}} <small>笔</small></span>
        </a>
      </RouterLink>
    </nav>
    <p v-if="result?.stats.review" class="cutting-muted">已发布排期待复核 {{result.stats.review}} 笔</p>
    <p v-if="busy" role="status" :class="{ 'sr-only': !!result }">正在核对排期统计…</p>
    <p v-if="error" role="alert">{{result?'统计刷新失败，仍显示上次结果。':''}}{{error}}
      <Button variant="outline" size="sm" :disabled="busy" @click="load">重试统计</Button>
    </p>
  </div>
</template>
