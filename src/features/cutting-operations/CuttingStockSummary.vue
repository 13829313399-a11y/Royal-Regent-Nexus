<script setup lang="ts">
import { computed, inject, nextTick, ref, useId, watch } from 'vue'
import { routeLocationKey, routerKey } from 'vue-router'
import SectionPanel from '@/components/common/SectionPanel.vue'
import { Button } from '@/components/ui/button'
import { businessDay, workspaceApi } from './workspaceApi'
import { readInventoryOrderView, readOrderStockFilters, readStockFilters, replaceStockLocation, stockInventoryLocation, type StockFilters } from './location'
import { watchCuttingWorkspace } from './workspaceRefresh'
import { displayQuantity } from './quantityMath'
import { useStockRead } from './stockRead'
import CuttingStockLink from './CuttingStockLink.vue'

const props=withDefaults(defineProps<{active?:boolean;selectedMaterial?:string}>(),{active:true})
const emit=defineEmits<{preview:[selection:{key:string;day:string}|undefined];reselect:[]}>()
const searchId=`cutting-stock-${useId()}`
const route=inject(routeLocationKey,undefined), router=inject(routerKey,undefined)
const search=ref<HTMLInputElement>()
const panel=ref<InstanceType<typeof SectionPanel>>()
const linked=()=>readStockFilters(route?.query)
const applied=ref(linked()), query=ref(applied.value.q)
const compact=ref(false)
function sameFilters(left:StockFilters,right:StockFilters){
  return left.q===right.q&&left.page===right.page&&left.positive_only===right.positive_only
}
function searchStock(event:Event){
  return read({...applied.value,q:query.value.trim(),page:1},event)
}
function togglePositive(event:MouseEvent){
  const target:StockFilters={q:applied.value.q,page:1}
  if(!applied.value.positive_only)target.positive_only=true
  return read(target,event)
}
const sampleCode=import.meta.env.VITE_CUTTING_ACCEPTANCE_RELEASE?.trim()
  ? import.meta.env.VITE_CUTTING_ACCEPTANCE_STOCK_SAMPLE_CODE?.trim() : ''
const cards=computed(()=>result.value?.data.filter(row=>!sampleCode||applied.value.q||row.code!==sampleCode)??[])

const {result,readAt,failed,busy,error,retryButton,read,cancel}=useStockRead(async (target:StockFilters)=>{
  let value=await workspaceApi.stockInventory(target)
  if(target.page>1&&!value.data.length){target={...target,page:1};value=await workspaceApi.stockInventory(target)}
  return {target,value}
}, target=>{
  applied.value=target
  replaceStockLocation(router,current=>{
    if(!props.active||!result.value||!sameFilters(target,applied.value))return
    const selection=readInventoryOrderView(current)
    if(current.view&&!selection?.material)return
    const orders=selection?.material?readOrderStockFilters(current,selection.day??businessDay()):undefined
    return stockInventoryLocation(target,selection?.material,orders)
  })
},()=>panel.value?.focusTitle())
watch([cards,result],([rows,loaded])=>{
  const first=rows.find(row=>Number(row.total_quantity)>0)??rows[0]
  emit('preview',first&&loaded?{key:first.key,day:loaded.day}:undefined)
},{immediate:true})
function focusSearch(){search.value?.focus()}
defineExpose({focusSearch})
function materialLocation(key:string,day:string){
  if(route&&readInventoryOrderView(route.query)?.material===key)return route.fullPath
  return stockInventoryLocation(applied.value,key,{q:'',execution:'',day,page:1})
}
function onSelect(key:string){
  if(readInventoryOrderView(route?.query)?.material===key)emit('reselect')
}
function clear(){query.value='';void read({q:'',page:1});search.value?.focus()}
watch([()=>props.active,()=>JSON.stringify(linked())],async([active],previous)=>{
  const wasActive=previous?.[0]
  if(!active){cancel();return}
  const target=linked()
  const same=sameFilters(target,applied.value)
  if(!same||!wasActive)query.value=target.q
  if(!same||!wasActive)void read(target)
  if(wasActive===false){await nextTick();if(document.activeElement===document.body)search.value?.focus()}
},{immediate:true})
watchCuttingWorkspace(()=>{if(props.active)void read(applied.value)})
</script>

<template>
  <div class="cutting-overview">
    <SectionPanel ref="panel" title="物料余料" class="cutting-content-panel cutting-stock-overview">
      <template #action>
        <span v-if="result" class="cutting-muted">截至 {{result.day}}</span>
      </template>
      <form class="order-toolbar cutting-compact-query" aria-label="查询物料库存" @submit.prevent="searchStock">
        <label :for="searchId"><span class="sr-only">物料编码／名称</span><input :id="searchId" ref="search" name="stock_material_q" v-model="query" maxlength="80" placeholder="输入物料编码或名称" /></label>
        <Button :disabled="busy">查询库存</Button>
        <Button v-if="query||applied.q||applied.positive_only" type="button" variant="outline" :disabled="busy" @click="clear">清除筛选</Button>
      </form>
      <div class="cutting-stock-display-options">
        <Button type="button" variant="outline" size="sm" :disabled="busy" :aria-pressed="!!applied.positive_only" @click="togglePositive">有余料</Button>
        <Button type="button" variant="outline" size="sm" :aria-pressed="compact" @click="compact=!compact">紧凑列表</Button>
      </div>
      <p v-if="readAt" class="cutting-muted">{{applied.q?'物料 '+applied.q:'全部物料'}}<span v-if="applied.positive_only"> · 有余料</span> · 取数时间 {{readAt}}（北京时间）</p>
      <p v-if="query!==applied.q" class="cutting-muted" role="status">筛选有未查询的修改。</p>
      <p v-if="busy" role="status">正在核对本厂和外发库存…</p>
      <p v-if="error" role="alert">{{result?'读取失败，仍显示上次结果。':''}}{{error}}</p>
      <button v-if="failed" ref="retryButton" type="button" class="cutting-detail-link" :aria-disabled="busy" @click="!busy&&read(failed,$event)">按原条件重试</button>
      <div v-if="cards.length" class="cutting-stock-cards" :class="{'cutting-stock-cards-compact':compact}" aria-label="本厂与外发物料余额">
        <article v-for="row in cards" :key="row.key" class="cutting-stock-card" :class="{'cutting-stock-selected':selectedMaterial===row.key}">
          <header><h3>{{row.name}}</h3><p class="cutting-muted">{{[row.code,row.spec===row.name?'':row.spec,row.color].filter(Boolean).join(' · ')}}</p></header>
          <footer>
            <dl class="cutting-stock-places">
              <div><dt>本厂现场</dt><dd>{{displayQuantity(row.internal_quantity)}}&nbsp;<small>{{row.unit}}</small></dd></div>
              <div class="cutting-stock-external"><dt>外发在外</dt><dd>{{displayQuantity(row.outsourced_quantity)}}&nbsp;<small>{{row.unit}}</small></dd></div>
              <div><dt>合计</dt><dd>{{displayQuantity(row.total_quantity)}}&nbsp;<small>{{row.unit}}</small></dd></div>
            </dl>
            <CuttingStockLink class="cutting-detail-link" :to="materialLocation(row.key,result!.day)"
              :aria-current="selectedMaterial===row.key?'true':undefined" :aria-label="`查看订单明细 ${row.name} ${row.code}（${row.unit}）`"
              @follow="onSelect(row.key)">查看订单明细 <span aria-hidden="true">→</span></CuttingStockLink>
          </footer>
        </article>
      </div>
      <details v-if="cards.length" class="cutting-stock-basis"><summary>余额口径</summary><p class="cutting-muted">账面余料为已签收量扣除退仓、正常耗用和损耗后的数量。</p></details>
      <p v-if="result&&!cards.length" class="cutting-no-records">{{applied.q||applied.positive_only?'当前筛选无匹配物料。':'本页暂无可展示的物料。'}}</p>
      <nav v-if="result&&result.total>result.page_size" class="order-pagination" aria-label="物料库存总览分页">
        <span>第 {{result.page}} 页<template v-if="!sampleCode||applied.q"> · 共 {{result.total}} 种</template></span>
        <Button variant="outline" :disabled="busy||result.page<=1" @click="read({...applied,page:result.page-1},$event)">上一页</Button>
        <Button variant="outline" :disabled="busy||result.page*result.page_size>=result.total" @click="read({...applied,page:result.page+1},$event)">下一页</Button>
      </nav>
    </SectionPanel>
  </div>
</template>
