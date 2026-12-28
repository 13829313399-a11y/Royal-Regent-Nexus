<script setup lang="ts">
import CuttingDetailDialog from './CuttingDetailDialog.vue'
import { computed, inject, nextTick, onBeforeUnmount, onMounted, ref, useId, watch } from 'vue'
import { routeLocationKey, routerKey } from 'vue-router'
import SectionPanel from '@/components/common/SectionPanel.vue'
import { Button } from '@/components/ui/button'
import CuttingInventoryOrderCard from './CuttingInventoryOrderCard.vue'
import CuttingStockLink from './CuttingStockLink.vue'
import { businessDay, workspaceApi, type InventoryOrderBalance, type InventoryView } from './workspaceApi'
import { navigateStockLocation, readInventoryOrderView, readOrderStockFilters, readStockFilters, replaceStockLocation, stockInventoryLocation, type OrderStockFilters } from './location'
import { displayQuantity } from './quantityMath'
import { errorMessage } from './api'
import { trackReadFocus } from './readFocus'
import { watchCuttingWorkspace } from './workspaceRefresh'
import { stockReadDenied, useStockRead } from './stockRead'

const props=defineProps<{material:string;day?:string;active:boolean;preview?:boolean}>()
const emit=defineEmits<{open:[lineId:string,issueId:string,material:string,filters:OrderStockFilters];returnToStock:[]}>()
const id=`cutting-order-stock-${useId()}`
const panel=ref<InstanceType<typeof SectionPanel>>()
function focusTitle(){
  panel.value?.focusTitle({preventScroll:true})
}
function returnToStock(){
  closeDetail()
  navigateStockLocation(router, () => stockInventoryLocation(home.value))
}
defineExpose({focusTitle})
const route=inject(routeLocationKey,undefined), router=inject(routerKey,undefined)
const home=computed(()=>readStockFilters(route?.query))
const linked=()=>readOrderStockFilters(route?.query,props.day??businessDay())
type ReadTarget=OrderStockFilters&{material:string}
function sameTarget(left:ReadTarget,right:ReadTarget){
  return left.material===right.material&&left.q===right.q&&left.execution===right.execution&&left.day===right.day&&left.page===right.page
}
const applied=ref<ReadTarget>({...linked(),material:props.material})
const draft=ref({...linked()})
const expanded=ref<string>(), detail=ref<InventoryView>(), detailBusy=ref(false), detailError=ref(''), detailPage=ref(1)
let detailGeneration=0

const unapplied=computed(()=>draft.value.q!==applied.value.q||draft.value.execution!==applied.value.execution||draft.value.day!==applied.value.day)
const materialDescription=computed(()=>{
  const item=result.value?.material
  return item?[item.code,item.spec,item.color].filter(Boolean).join(' · '):''
})

function closeDetail(){detailGeneration++;expanded.value=undefined;detail.value=undefined;detailError.value='';detailBusy.value=false}
const {result,readAt,failed,busy,error,retryButton,read,cancel,clear}=useStockRead(async (target:ReadTarget)=>{
  let value=await workspaceApi.orderStockBalances(target)
  if(target.page>1&&!value.data.length){target={...target,page:1};value=await workspaceApi.orderStockBalances(target)}
  return {target,value}
},target=>{
  closeDetail()
  applied.value=target
  if(props.preview&&!target.q&&!target.execution&&target.day===props.day&&target.page===1)return
  replaceStockLocation(router,current=>{
    if(!props.active||!result.value||props.material!==target.material||!sameTarget(applied.value,target))return
    const selection=readInventoryOrderView(current)
    if(current.view&&selection?.material!==target.material)return
    return stockInventoryLocation(readStockFilters(current),target.material,target)
  })
},focusTitle)
function currentPage(page=applied.value.page,event?:Event){return read({...applied.value,page},event)}
function query(event?:Event){return read({...draft.value,q:draft.value.q.trim(),page:1,material:props.material},event)}
function clearFilters(){draft.value={q:'',execution:'',day:applied.value.day,page:1};void query()}

async function readDetail(lineId:string,page=1){
  const request=++detailGeneration
  expanded.value=lineId;detailPage.value=page;detail.value=undefined;detailBusy.value=true;detailError.value=''
  try {
    const {q,execution,day,material}=applied.value
    const value=await workspaceApi.inventory({q,execution,day,material,view:'orders',line_id:lineId,page})
    if(request===detailGeneration)detail.value=value
  } catch(e) {
    if(request===detailGeneration){
      if(stockReadDenied(e)){clear();closeDetail();window.dispatchEvent(new Event('cutting-authorization-recheck'))}
      else detailError.value=errorMessage(e)
    }
  } finally {if(request===detailGeneration)detailBusy.value=false}
}
function toggleDetail(lineId:string){
  if(expanded.value===lineId)closeDetail()
  else void readDetail(lineId)
}

function percentLabel(row:InventoryOrderBalance){
  if(row.remaining_percent===null)return '未签收'
  const ratio=displayQuantity(row.remaining_percent)
  return ratio==='0'&&displayQuantity(row.remaining_quantity)!=='0'?'<0.1%':`${ratio}%`
}
watch([()=>props.active,()=>props.material,()=>JSON.stringify(linked()),()=>props.preview],async([active,material,,preview],previous)=>{
  const previousPreview=previous?.[3]
  const filters=linked()
  const target={...filters,material}
  const last=applied.value
  const changedMaterial=previous?.[1]!==undefined&&previous[1]!==material
  const returnToPreview=previousPreview===false&&preview
  const same=sameTarget(last,target)
  if(changedMaterial||returnToPreview){clear();closeDetail()}
  if(!active){cancel();closeDetail();return}
  const origin=document.activeElement
  const fromLink=!preview&&(changedMaterial||!same||previousPreview||!previous?.[0])&&origin?.closest('.cutting-stock-cards,.cutting-stock-return')
  const focus=fromLink?trackReadFocus(undefined,true):undefined
  if(changedMaterial||returnToPreview||!same||!previous?.[0]){
    draft.value=filters
    void read(target)
  }
  await nextTick()
  const restore=focus?.finish()||(!preview&&!previous?.[0]&&origin===document.body&&document.activeElement===document.body)
  if(restore&&props.active&&props.material===material)focusTitle()
},{immediate:true})
watchCuttingWorkspace(()=>{
  if(!props.active)return
  if(applied.value.material===props.material)void currentPage()
  else void read({...linked(),material:props.material})
})
onMounted(()=>window.addEventListener('auth-session-boundary-changed',closeDetail))
onBeforeUnmount(()=>{window.removeEventListener('auth-session-boundary-changed',closeDetail);detailGeneration++})
</script>

<template>
  <div class="cutting-overview cutting-order-stock">
    <CuttingDetailDialog :inline="!active || preview" title="物料对应订单" :subtitle="result?.material?.name" @close="returnToStock">
    <SectionPanel ref="panel" title="订单余料" class="cutting-content-panel cutting-order-stock-panel">
      <template #action>
        <div class="cutting-order-stock-actions">
          <span v-if="result" class="cutting-muted">{{result.total}} 笔订单</span>
          <CuttingStockLink v-if="!preview" class="cutting-detail-link" :to="stockInventoryLocation(home)" @follow="emit('returnToStock')">← 返回库存台账</CuttingStockLink>
        </div>
      </template>
      <header v-if="result?.material" class="cutting-order-stock-header cutting-stock-context">
        <div><h3>{{result.material.name}}</h3><p class="cutting-muted">{{materialDescription}} · 截至 {{result.day}}</p></div>
        <div class="cutting-order-stock-subtotal"><p class="cutting-muted">当前筛选合计</p><p class="cutting-stock-total">{{displayQuantity(result.total_quantity)}} <small>{{result.material.unit}}</small></p></div>
      </header>
      <p class="cutting-muted">余料比例＝账面余料 ÷ 已签收量</p>
      <details class="cutting-stock-basis">
        <summary>筛选订单</summary>
        <form class="cutting-order-stock-filters" aria-label="查询订单余料" @submit.prevent="query($event)">
          <label :for="`${id}-q`">订单号／货号／加工厂<input :id="`${id}-q`" v-model="draft.q" name="stock_order_q" maxlength="80" /></label>
          <label :for="`${id}-execution`">保管范围<select :id="`${id}-execution`" v-model="draft.execution" name="stock_execution"><option value="">本厂与外发</option><option value="internal">本厂现场</option><option value="outsourced">外发在外</option></select></label>
          <label :for="`${id}-day`">截至业务日期<input :id="`${id}-day`" v-model="draft.day" name="stock_order_day" type="date" required :max="businessDay()" /></label>
          <Button :disabled="busy">查询</Button>
        </form>
      </details>
      <p v-if="unapplied" role="status" class="cutting-muted">筛选有未查询的修改。</p>
      <p v-if="result" class="cutting-muted">订单 {{applied.q||'全部'}} · {{applied.execution==='internal'?'本厂现场':applied.execution==='outsourced'?'外发在外':'本厂与外发'}} · 取数时间 {{readAt}}（北京时间）</p>
      <p v-if="busy" role="status">正在核对订单的已签收量和账面余料…</p>
      <p v-if="error" role="alert">{{result?'读取失败，仍显示上次结果。':''}}{{error}}</p>
      <button v-if="failed" ref="retryButton" type="button" class="cutting-detail-link" :aria-disabled="busy" @click="!busy&&read(failed,$event)">按原条件重试</button>
      <div v-if="result?.data.length" class="cutting-order-stock-table-wrap" role="region" aria-label="按订单查看余料" tabindex="0">
        <table class="cutting-order-stock-table" aria-label="订单库存与余料比例">
          <thead><tr><th scope="col">订单号与存放位置</th><th scope="col" aria-sort="descending">余料与签收量</th><th scope="col">操作</th></tr></thead>
          <tbody>
            <template v-for="row in result.data" :key="row.line_id">
              <tr class="cutting-order-stock-record">
                <th scope="row">{{row.order_no}}<small v-if="row.item_no" class="cutting-muted">货号 {{row.item_no}}</small>
                  <small v-for="location in row.locations" :key="`${location.execution}-${location.name}`" :class="{'cutting-stock-external':location.execution==='outsourced'}">{{location.execution==='outsourced'?'外发在外':'本厂现场'}} · {{location.name}}</small>
                </th>
                <td>
                  <div class="cutting-order-stock-progress" :class="{'cutting-stock-external':row.locations.length&&row.locations.every(place=>place.execution==='outsourced')}">
                    <strong>余料 {{displayQuantity(row.remaining_quantity)}} {{result.material?.unit}}</strong>
                    <span :class="{'cutting-muted':row.remaining_percent===null}">{{percentLabel(row)}}</span>
                    <progress v-if="row.remaining_percent!==null" :value="Number(row.remaining_percent)" max="100" :aria-label="`${row.order_no} 余料比例`" :aria-valuetext="percentLabel(row)" />
                  </div>
                  <small class="cutting-muted">已签收 {{displayQuantity(row.received_quantity)}} {{result.material?.unit}}</small>
                </td>
                <td><button type="button" class="cutting-detail-link" :aria-expanded="expanded===row.line_id" :aria-controls="expanded===row.line_id?`${id}-evidence`:undefined"
                  :aria-label="`${expanded===row.line_id?'收起库存明细':'查看库存明细'} ${row.order_no}`" @click="toggleDetail(row.line_id)">{{expanded===row.line_id?'收起库存明细':'查看库存明细'}} <span aria-hidden="true">{{expanded===row.line_id?'↑':'→'}}</span></button></td>
              </tr>
              <tr v-if="expanded===row.line_id"><td colspan="3" style="padding:0;border:0">
                <CuttingDetailDialog v-if="active" :title="row.order_no + ' · 库存明细'" @close="closeDetail">
                <section :id="`${id}-evidence`" :aria-label="`${row.order_no} 单据与批次`">
                  <p v-if="detailBusy" role="status">正在读取原单和批次…</p><p v-if="detailError" role="alert">{{detailError}}</p>
                  <Button v-if="detailError" type="button" variant="outline" @click="readDetail(row.line_id,detailPage)">重试库存明细</Button>
                  <p v-if="detail&&!detail.data.length" class="cutting-muted">该订单在当前筛选范围内暂无可查看的明细。</p>
                  <div v-if="detail?.data.length" class="cutting-visual-grid"><CuttingInventoryOrderCard v-for="item in detail.data" :key="item.issue_id" :row="item" :day="detail.day??applied.day" @open="(line,issue)=>emit('open',line,issue,applied.material,applied)" /></div>
                  <nav v-if="detail&&detail.total>detail.page_size" class="order-pagination" aria-label="单据与批次分页">
                    <Button variant="outline" :disabled="detail.page<=1" @click="readDetail(row.line_id,detail.page-1)">上一页明细</Button>
                    <Button variant="outline" :disabled="detail.page*detail.page_size>=detail.total" @click="readDetail(row.line_id,detail.page+1)">下一页明细</Button>
                  </nav>
                </section>
                </CuttingDetailDialog>
              </td></tr>
            </template>
          </tbody>
        </table>
      </div>
      <p v-if="result&&!result.total" class="cutting-no-records">当前筛选无匹配订单。<Button v-if="applied.q||applied.execution" type="button" variant="outline" @click="clearFilters">清除筛选</Button></p>
      <nav v-if="result?.total" class="order-pagination" aria-label="订单库存分页">
        <span>按余料从多到少 · 第 {{result.page}} 页 · 共 {{result.total}} 笔</span>
        <Button v-if="result.total>result.page_size" variant="outline" :disabled="busy||result.page<=1" @click="currentPage(result.page-1,$event)">上一页</Button>
        <Button v-if="result.total>result.page_size" variant="outline" :disabled="busy||result.page*result.page_size>=result.total" @click="currentPage(result.page+1,$event)">下一页</Button>
      </nav>
    </SectionPanel>
    </CuttingDetailDialog>
  </div>
</template>
