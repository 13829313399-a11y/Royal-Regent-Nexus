<script setup lang="ts">
import { watchCuttingWorkspace } from './workspaceRefresh'
import {onBeforeUnmount,ref,watch} from 'vue'
import {workspaceApi,type PlanningView} from './workspaceApi'
import {errorMessage} from './api'
import CuttingMetrics from './CuttingMetrics.vue'
import {Button} from '@/components/ui/button'
const props=defineProps<{query:string;status:string;planStatus?:string;refresh?:number}>()
const result=ref<PlanningView>(),error=ref(''),busy=ref(false)
let generation=0,alive=true
async function load(){const ticket=++generation;error.value='';busy.value=true
  try{const value=await workspaceApi.planning({include_stock:false,q:props.query,status:props.status||undefined,plan_status:props.planStatus||undefined});if(alive&&ticket===generation)result.value=value}
  catch(e){if(alive&&ticket===generation){result.value=undefined;error.value=errorMessage(e)}}finally{if(alive&&ticket===generation)busy.value=false}}
watch(() => [props.query, props.status, props.planStatus, props.refresh] as const, (filters, previous) => {
  if (!previous || filters.slice(0, 3).some((filter, index) => filter !== previous[index])) result.value = undefined
  void load()
}, {immediate:true})
onBeforeUnmount(()=>{alive=false;generation++})
watchCuttingWorkspace(()=>void load())
</script>
<template>
  <div class="cutting-overview">
    <CuttingMetrics :items="[
      {label:'总订单数量',value:result?.stats.total??'—',unit:'笔'},
      {label:'已排期订单数量',value:result?.stats.scheduled??'—',unit:'笔',hint:`部分排期 ${result?.stats.partial??'—'} 笔`},
      {label:'未排期订单数量',value:result?.stats.unscheduled??'—',unit:'笔'},
      {label:'待复核',value:result?.stats.review??'—',unit:'笔'},
    ]" />
    <p v-if="busy" role="status" :class="{ 'sr-only': !!result }">正在核对排期统计…</p><p v-if="error" role="alert">{{error}} <Button variant="outline" size="sm" @click="load">重试统计</Button></p>
  </div>
</template>
