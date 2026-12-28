<script setup lang="ts">
import CuttingDetailDialog from './CuttingDetailDialog.vue'
import { inject, nextTick, onBeforeUnmount, onMounted, ref, useId } from 'vue'
import { onBeforeRouteLeave, routeLocationKey, routerKey, type LocationQueryRaw } from 'vue-router'
import PageHeader from '@/components/common/PageHeader.vue'
import SectionPanel from '@/components/common/SectionPanel.vue'
import { Button } from '@/components/ui/button'
import { cuttingApi, errorMessage, type Access } from './api'
import { ordersApi, type CuttingOrder } from './ordersApi'
import CuttingMaterialUsage from './CuttingMaterialUsage.vue'
import type { CuttingWorkspace } from './navigation'
import { orderProductName } from './orderDisplay'
import { useCuttingLocation, type CostSubview } from './location'
import { businessDay } from './workspaceApi'
import { closingCostQueryKey } from './closingPresentation'
import { trackReadFocus } from './readFocus'
import CuttingLocationNotice from './CuttingLocationNotice.vue'
import CuttingCostOverview from './CuttingCostOverview.vue'
import CuttingSubnav from './CuttingSubnav.vue'
const filterId=`cutting-cost-orders-${useId()}`
// Editable search text is applied only by an explicit query.
const appliedQuery=ref('')
const costView=ref<CostSubview>('orders')
const costTabs=[{id:'orders',label:'订单费用'},{id:'issues',label:'耗用与原批次'},{id:'allocation',label:'完工与在制归属'},{id:'pending',label:'待计价与核对'},{id:'history',label:'成本变更历史'}]
async function setCostView(value:string){
  if(loading.value||!costTabs.some(tab=>tab.id===value)||!discard())return false
  if(value==='orders')showDialog.value=false
  costView.value=value as CostSubview
  await persistLocation()
  return true
}
async function changeCostView(event:Event){
  const select=event.target as HTMLSelectElement
  if(!await setCostView(select.value))select.value=costView.value
}
const costOverview = ref<InstanceType<typeof CuttingCostOverview>>()
async function returnToCostList(event: MouseEvent) {
  const focus = trackReadFocus(event)
  try {
    const returned = await setCostView('orders')
    await nextTick()
    if (returned && alive && costView.value === 'orders' && focus?.finish()) {
      costOverview.value?.focusList()
    }
  } finally {
    focus?.cancel()
  }
}
const route=inject(routeLocationKey,undefined),router=inject(routerKey,undefined)
const persistParent=inject(closingCostQueryKey,undefined)
const presentationPaths=new Set<string>()
const detailTitle=ref<HTMLElement>(),chooser=ref<HTMLDetailsElement>()
const showDialog=ref(false)
let detailFocus:ReturnType<typeof trackReadFocus>
async function persistLocation(){
  if(!router||!route)return
  const month=typeof route.query.month==='string'&&/^\d{4}-(0[1-9]|1[0-2])$/.test(route.query.month)?route.query.month:businessDay().slice(0,7)
  const query:LocationQueryRaw={...route.query,view:'costs',cost_view:costView.value,month}
  if(selected.value){
    if(query.line_id!==selected.value.line_id){delete query.focus_kind;delete query.focus_id}
    query.line_id=selected.value.line_id
  }else delete query.line_id
  const target=router.resolve({path:route.path,query,hash:route.hash}).fullPath
  if(target===route.fullPath)return
  presentationPaths.add(target)
  try{if(persistParent)await persistParent(query);else await router.replace({path:route.path,query,hash:route.hash})}
  finally{presentationPaths.delete(target)}
}
function focusDetail(){
  detailTitle.value?.focus({preventScroll:true})
}
function failRead(e:unknown){
  error.value=errorMessage(e)
  const status=(e as {response?:{status?:number}}).response?.status
  if(status===401||status===403){selected.value=undefined;rows.value=[];access.value=undefined;window.dispatchEvent(new Event('cutting-authorization-recheck'))}
}
async function openCost(lineId:string){
  if(!discard())return
  detailFocus?.cancel();const focus=detailFocus=trackReadFocus(undefined,true)
  const ticket=++generation;loading.value=true;error.value=''
  try{const order=await ordersApi.read(lineId);if(alive&&ticket===generation){showDialog.value=focus?.finish()??true;selected.value=order;costView.value='issues';if(chooser.value)chooser.value.open=false;await persistLocation()}}
  catch(e){focus?.cancel();if(alive&&ticket===generation)failRead(e)}
  finally{
    if(alive&&ticket===generation){loading.value=false;await nextTick()}
    if(showDialog.value&&alive&&ticket===generation&&!error.value)focusDetail()
  }
}
defineProps<{workspace:CuttingWorkspace;embedded?:boolean}>()
const access=ref<Access>(),rows=ref<CuttingOrder[]>([]),selected=ref<CuttingOrder>(),query=ref(''),page=ref(1),total=ref(0),loading=ref(false),error=ref('')
const editor=ref<InstanceType<typeof CuttingMaterialUsage>>()
let alive=true,generation=0
function discard(){return editor.value?.discard()??true}
defineExpose({discard})
onBeforeRouteLeave(discard)
const location=useCuttingLocation(discard,()=>{if(route&&presentationPaths.has(route.fullPath))return;void load(1,true,true)},path=>presentationPaths.has(path))
onBeforeUnmount(()=>{alive=false;generation++;detailFocus?.cancel()})
async function load(nextPage=page.value,navigation=false,followLocation=false,apply=false){
  if(!navigation&&!discard())return
  detailFocus?.cancel()
  if(apply){appliedQuery.value=query.value;nextPage=1}
  const ticket=++generation;selected.value=undefined;rows.value=[];loading.value=true;error.value=''
  try{const rights=await cuttingApi.access();if(!alive||ticket!==generation)return;access.value=rights
    if(!rights.enabled||!rights.usage_schema_ready||!rights.permissions.includes('cost_read')){rows.value=[];return}
    const target=followLocation?location.value:undefined
    if(target){const order=await ordersApi.read(target.lineId);if(alive&&ticket===generation){rows.value=[order];total.value=1;page.value=1;selected.value=order;costView.value=target.costView??'issues'}return}
    const result=await ordersApi.list(nextPage,appliedQuery.value);if(alive&&ticket===generation){rows.value=result.data;page.value=result.page;total.value=result.total}
  }catch(e){if(alive&&ticket===generation){rows.value=[];failRead(e)}}finally{if(alive&&ticket===generation)loading.value=false}
}
async function select(order:CuttingOrder,event:MouseEvent){
  if(loading.value||!discard())return
  detailFocus?.cancel();const focus=detailFocus=trackReadFocus(event)
  showDialog.value=true;selected.value=order;if(chooser.value)chooser.value.open=false
  await persistLocation();await nextTick()
  if(focus?.finish()&&alive)focusDetail()
}
onMounted(()=>void load(1,false,true))
</script>
<template>
  <section class="cutting-page cutting-review-page cutting-master" :class="{'cutting-embedded':embedded}">
    <CuttingLocationNotice :location="location" :selected-id="selected?.line_id" />
    <PageHeader v-if="!embedded" :title="workspace.title" />
    <p v-else class="cutting-muted">当前累计材料费用；历史月份金额请在月结总览核对，已锁月份以冻结版本为准。</p>
    <p v-if="error" role="alert" class="cutting-error">{{error}}</p><p v-if="loading" role="status">正在读取费用工作区…</p>
    <p v-if="access&&!access.enabled" class="cutting-notice">实际材料费用尚未启用，当前不能录入或计价。</p>
    <p v-else-if="access&&!access.usage_schema_ready" class="cutting-notice">P3b 需先完成 0156 显式迁移，当前未接通，不以零费用代替未知。</p>
    <p v-else-if="access&&!access.permissions.includes('cost_read')" class="cutting-notice">查看材料费用需单独授予成本查询权限；生产耗用可在物料工作区按已有耗用权限登记。</p>
    <template v-else-if="access?.enabled&&access.usage_schema_ready">
      <CuttingCostOverview v-show="costView==='orders'||showDialog" ref="costOverview" @open="openCost"><template v-if="embedded&&costView==='orders'" #filters><label :for="`${filterId}-overview-view`">费用明细视图<select :id="`${filterId}-overview-view`" name="cost_view" :disabled="loading" :value="costView" @change="changeCostView"><option v-for="tab in costTabs" :key="tab.id" :value="tab.id">{{tab.label}}</option></select></label></template></CuttingCostOverview>
      <CuttingDetailDialog :inline="!showDialog || costView==='orders' || !selected" title="物料费用" @close="setCostView('orders')">
    <CuttingSubnav v-if="!embedded" :model-value="costView" @update:model-value="setCostView" :items="costTabs" label="物料费用工作视图" />
    <div v-else-if="costView!=='orders'" class="cutting-cost-detail-toolbar">
      <Button type="button" size="sm" variant="outline" :disabled="loading" @click="returnToCostList">返回费用列表</Button>
      <label class="cutting-cost-view-selector" :for="`${filterId}-view`">费用明细视图<select :id="`${filterId}-view`" name="cost_view" :disabled="loading" :value="costView" @change="changeCostView"><option v-for="tab in costTabs" :key="tab.id" :value="tab.id">{{tab.label}}</option></select></label>
    </div>
      <section v-if="selected&&costView!=='orders'" class="cutting-master-line cutting-cost-selected">
        <h2 ref="detailTitle" tabindex="-1">当前费用核对订单</h2>
        <p>{{selected.snapshot.reference_no}} · {{selected.snapshot.product_no}}</p>
        <p>{{ selected.snapshot.customer_name }} · {{ orderProductName(selected.snapshot) }}</p>
      </section>
      <details ref="chooser" v-show="costView!=='orders'" :open="!selected" class="cutting-comparison">
      <summary>选择／切换费用核对订单</summary>
      <SectionPanel title="选择费用核对订单" class="cutting-content-panel">
        <form class="order-toolbar" @submit.prevent="load(1,false,false,true)"><label :for="`${filterId}-query`">订单号／货号<input :id="`${filterId}-query`" v-model="query" name="order_q" maxlength="80" /></label><Button type="submit" variant="outline" :disabled="loading">查询／刷新</Button></form>
        <div class="cutting-table-scroll" role="region" aria-label="费用订单，可横向滚动" tabindex="0"><table class="cutting-directory-table cost-orders"><thead><tr><th>客户</th><th>生产／订单号</th><th>货号</th><th>货名</th><th>操作</th></tr></thead><tbody><tr v-for="order in rows" :key="order.line_id"><td>{{order.snapshot.customer_name}}</td><td>{{order.snapshot.reference_no}}</td><td>{{order.snapshot.product_no}}</td><td class="cutting-order-product-name">{{ orderProductName(order.snapshot) }}</td><td><Button size="sm" variant="outline" :disabled="loading" @click="select(order,$event)">查看耗用与费用</Button></td></tr></tbody></table></div>
        <p v-if="!rows.length&&!loading&&!error" class="cutting-no-records">{{appliedQuery?'当前筛选无匹配订单，请清除筛选后查看。':'暂无已下发裁床订单。'}}<Button v-if="appliedQuery" variant="outline" @click="query='';load(1,false,false,true)">清除筛选</Button></p>
        <nav class="order-pagination" aria-label="费用订单分页"><span>第 {{page}} 页 · 共 {{total}} 条</span><Button variant="outline" :disabled="loading||page<=1" @click="load(page-1)">上一页</Button><Button variant="outline" :disabled="loading||page*50>=total" @click="load(page+1)">下一页</Button></nav>
      </SectionPanel>
      </details>
      <CuttingMaterialUsage v-if="selected?.current" ref="editor" :key="selected.line_id" :line-id="selected.line_id" :permissions="access.permissions" with-costs :view="costView" />
      <p v-else-if="selected" class="cutting-notice">请先签收订单并完成工程及领料依据。</p>
      </CuttingDetailDialog>
    </template>
  </section>
</template>
