<script setup lang="ts">
import { inject } from 'vue'
import { RouterLink, routeLocationKey } from 'vue-router'
import { carryWorkbenchOrigin, scheduleWorkbenchQuery, workbenchReturn, type workbenchOrigin } from './location'
import { CUTTING_BASE, CUTTING_FACTORY } from './navigation'
const props=defineProps<{ active:'daily'|'planning'|'history';planningKeyword?:string;taskOrigin?:ReturnType<typeof workbenchOrigin> }>()
const views=[{id:'daily',path:'dashboard',label:'生产执行'},{id:'planning',path:'planning',label:'订单与排期'},{id:'history',path:'reporting',label:'生产台账'}]
const route=inject(routeLocationKey,undefined)
function target(view:typeof views[number]) {
  if(view.id==='daily'){
    const original=workbenchReturn(route?.query)
    if(original)return original
    if(route?.path===`${CUTTING_BASE}/dashboard`)return route.fullPath
  }
  const query:Record<string,string>={factory:CUTTING_FACTORY}
  for(const key of ['day','task_day','month','line_id','focus_kind','focus_id','task_query_day','task_q','task_execution','task_scope']){
    const value=route?.query[key]
    if(typeof value==='string')query[key]=value
  }
  if(view.id==='daily'){
    query.day=query.task_day??query.day??''
    for(const key of ['line_id','focus_kind','focus_id','task_query_day','month'])delete query[key]
    if(!query.day)delete query.day
    if(route?.path===`${CUTTING_BASE}/planning`)Object.assign(query,scheduleWorkbenchQuery(route.query,props.planningKeyword))
  }
  if(view.id==='planning' && route?.path===CUTTING_BASE+'/dashboard'){
    const keyword=route.query.schedule_q??route.query.workbench_q
    if(typeof keyword==='string'&&keyword)query.schedule_q=keyword
  }
  if(view.id==='history')query.reporting_view='records'
  const origin = view.id==='history' && props.taskOrigin ? props.taskOrigin : carryWorkbenchOrigin(route?.query)
  return {path:`${CUTTING_BASE}/${view.path}`,query:{...query,...origin}}
}
</script>
<template>
  <nav class="cutting-work-views" aria-label="生产工作台视图"><RouterLink v-for="view in views" :key="view.id" :to="target(view)" :aria-current="active===view.id?'page':undefined">{{view.label}}</RouterLink></nav>
</template>
