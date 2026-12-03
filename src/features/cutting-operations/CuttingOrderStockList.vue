<script setup lang="ts">
import { computed, inject, nextTick, onBeforeUnmount, onMounted, ref, useId, watch } from 'vue'
import { RouterLink, routeLocationKey, routerKey } from 'vue-router'
import SectionPanel from '@/components/common/SectionPanel.vue'
import { Button } from '@/components/ui/button'
import CuttingInventoryOrderCard from './CuttingInventoryOrderCard.vue'
import { businessDay, workspaceApi, type InventoryOrderBalance, type InventoryView } from './workspaceApi'
import { readOrderStockFilters, readStockFilters, stockInventoryLocation, type OrderStockFilters } from './location'
import { displayQuantity } from './quantityMath'
import { errorMessage } from './api'
import { trackReadFocus } from './readFocus'
import { watchCuttingWorkspace } from './workspaceRefresh'
import { stockReadDenied, useStockRead } from './stockRead'

const props=defineProps<{material:string;day?:string;active:boolean}>()
const emit=defineEmits<{open:[lineId:string,issueId:string]}>()
const id=`cutting-order-stock-${useId()}`
const panel=ref<InstanceType<typeof SectionPanel>>()
const route=inject(routeLocationKey,undefined), router=inject(routerKey,undefined)
const home=computed(()=>readStockFilters(route?.query))
const linked=()=>readOrderStockFilters(route?.query,props.day??businessDay())
type ReadTarget=OrderStockFilters&{material:string}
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
  const to=stockInventoryLocation(home.value,target.material,target)
  if(props.active&&!route?.query.line_id&&router?.resolve(to).fullPath!==route?.fullPath)void router?.replace(to)
},()=>panel.value?.focusTitle())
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
watch([()=>props.active,()=>props.material,()=>JSON.stringify(linked())],async([active,material],previous)=>{
  const filters=linked()
  const target={...filters,material}
  const last=applied.value
  const same=last.material===material&&last.q===target.q&&last.execution===target.execution&&last.day===target.day&&last.page===target.page
  if(material!==applied.value.material){clear();closeDetail()}
  if(!active){cancel();closeDetail();return}
  if(same&&previous?.[0])return
  if(!same||!previous?.[0])draft.value=filters
  const origin=document.activeElement
  const focus=origin?.closest('.cutting-stock-cards,.cutting-stock-return')?trackReadFocus(undefined,true):undefined
  void read(target)
  await nextTick()
  const restore=focus?.finish()||(origin===document.body&&document.activeElement===document.body)
  if(restore&&props.active&&props.material===material)panel.value?.focusTitle()
},{immediate:true})
watchCuttingWorkspace(()=>{if(props.active)void currentPage()})
onMounted(()=>window.addEventListener('auth-session-boundary-changed',closeDetail))
onBeforeUnmount(()=>{window.removeEventListener('auth-session-boundary-changed',closeDetail);detailGeneration++})
</script>

<template>
  <div class="cutting-overview cutting-order-stock">
    <RouterLink class="cutting-detail-link" :to="stockInventoryLocation(home)">← 返回库存台账</RouterLink>
    <header class="cutting-order-stock-header">
      <div><h2>{{result?.material?.name??'物料库存'}}</h2><p class="cutting-muted"><template v-if="materialDescription">{{materialDescription}} · </template>截至 {{result?.day??applied.day}}</p></div>
      <dl v-if="result?.material" class="cutting-order-stock-totals" aria-label="当前查询的账面余料">
        <div><dt>本厂现场</dt><dd>{{displayQuantity(result.internal_quantity)}} <small>{{result.material.unit}}</small></dd></div>
        <div class="cutting-stock-external"><dt>外发在外</dt><dd>{{displayQuantity(result.outsourced_quantity)}} <small>{{result.material.unit}}</small></dd></div>
        <div><dt>合计</dt><dd>{{displayQuantity(result.total_quantity)}} <small>{{result.material.unit}}</small></dd></div>
      </dl>
    </header>
    <SectionPanel ref="panel" title="订单库存明细" subtitle="按余料量从多到少 · 余料比例＝账面余料 ÷ 已签收量" class="cutting-content-panel cutting-order-stock-panel">
      <template #action>
        <form class="cutting-order-stock-filters" @submit.prevent="query($event)">
          <label :for="`${id}-q`"><span class="sr-only">订单号／货号／加工厂</span><input :id="`${id}-q`" v-model="draft.q" name="stock_order_q" maxlength="80" placeholder="订单号／货号／加工厂" /></label>
          <label :for="`${id}-execution`"><span class="sr-only">保管范围</span><select :id="`${id}-execution`" v-model="draft.execution" name="stock_execution"><option value="">本厂与外发</option><option value="internal">本厂现场</option><option value="outsourced">外发在外</option></select></label>
          <label :for="`${id}-day`"><span class="sr-only">截至业务日期</span><input :id="`${id}-day`" v-model="draft.day" name="stock_order_day" type="date" required :max="businessDay()" /></label>
          <Button :disabled="busy">查询</Button>
        </form>
      </template>
      <p v-if="unapplied" role="status" class="cutting-muted">筛选有未查询的修改。</p>
      <p v-if="result" class="cutting-muted">订单 {{applied.q||'全部'}} · {{applied.execution==='internal'?'本厂现场':applied.execution==='outsourced'?'外发在外':'本厂与外发'}} · 取数时间 {{readAt}}（北京时间）</p>
      <p v-if="busy" role="status">正在核对订单的已签收量和账面余料…</p>
      <p v-if="error" role="alert">{{result?'读取失败，仍显示上次结果。':''}}{{error}}</p>
      <button v-if="failed" ref="retryButton" type="button" class="cutting-detail-link" :aria-disabled="busy" @click="!busy&&read(failed,$event)">按原条件重试</button>
      <div v-if="result?.data.length" class="cutting-order-stock-table-wrap" role="region" aria-label="按订单查看余料" tabindex="0">
        <table class="cutting-order-stock-table" aria-label="订单库存与余料比例">
          <thead><tr><th scope="col">订单号</th><th scope="col">存放位置</th><th scope="col" aria-sort="descending">余料／已签收 <span aria-hidden="true">↓</span></th><th scope="col">余料比例</th><th scope="col">操作</th></tr></thead>
          <tbody>
            <template v-for="row in result.data" :key="row.line_id">
              <tr class="cutting-order-stock-record">
                <th scope="row">{{row.order_no}}<small v-if="row.item_no" class="cutting-muted">{{row.item_no}}</small></th>
                <td><div v-for="location in row.locations" :key="`${location.execution}-${location.name}`" class="cutting-order-stock-location" :class="{'cutting-stock-external':location.execution==='outsourced'}"><strong>{{location.execution==='outsourced'?'外发在外':'本厂现场'}}</strong> <small>{{location.name}}</small></div></td>
                <td class="cutting-order-stock-quantity"><span class="cutting-order-stock-mobile-label">余料／已签收</span><strong>{{displayQuantity(row.remaining_quantity)}}</strong>／{{displayQuantity(row.received_quantity)}} {{result.material?.unit}}</td>
                <td><div class="cutting-order-stock-progress" :class="{'cutting-stock-external':row.locations.every(place=>place.execution==='outsourced')}">
                  <progress v-if="row.remaining_percent!==null" :value="Number(row.remaining_percent)" max="100" :aria-label="`${row.order_no} 余料比例`" :aria-valuetext="percentLabel(row)" />
                  <span :class="{'cutting-muted':row.remaining_percent===null}">{{percentLabel(row)}}</span>
                </div></td>
                <td><button type="button" class="cutting-detail-link" :aria-expanded="expanded===row.line_id" :aria-controls="expanded===row.line_id?`${id}-evidence`:undefined"
                  :aria-label="`${expanded===row.line_id?'收起库存明细':'查看库存明细'} ${row.order_no}`" @click="toggleDetail(row.line_id)">{{expanded===row.line_id?'收起库存明细':'查看库存明细'}} <span aria-hidden="true">{{expanded===row.line_id?'↑':'→'}}</span></button></td>
              </tr>
              <tr v-if="expanded===row.line_id"><td colspan="5" class="cutting-order-stock-evidence">
                <section :id="`${id}-evidence`" :aria-label="`${row.order_no} 单据与批次`">
                  <p v-if="detailBusy" role="status">正在读取原单和批次…</p><p v-if="detailError" role="alert">{{detailError}}</p>
                  <Button v-if="detailError" type="button" variant="outline" @click="readDetail(row.line_id,detailPage)">重试库存明细</Button>
                  <p v-if="detail&&!detail.data.length" class="cutting-muted">该订单在当前筛选范围内暂无可查看的明细。</p>
                  <div v-if="detail?.data.length" class="cutting-visual-grid"><CuttingInventoryOrderCard v-for="item in detail.data" :key="item.issue_id" :row="item" :day="detail.day??applied.day" @open="(line,issue)=>emit('open',line,issue)" /></div>
                  <nav v-if="detail&&detail.total>detail.page_size" class="order-pagination" aria-label="单据与批次分页">
                    <Button variant="outline" :disabled="detail.page<=1" @click="readDetail(row.line_id,detail.page-1)">上一页明细</Button>
                    <Button variant="outline" :disabled="detail.page*detail.page_size>=detail.total" @click="readDetail(row.line_id,detail.page+1)">下一页明细</Button>
                  </nav>
                </section>
              </td></tr>
            </template>
          </tbody>
        </table>
      </div>
      <p v-if="result&&!result.total" class="cutting-no-records">当前筛选无匹配订单。<Button v-if="applied.q||applied.execution" type="button" variant="outline" @click="clearFilters">清除筛选</Button></p>
      <nav v-if="result?.total" class="order-pagination" aria-label="订单库存分页">
        <span>共 {{result.total}} 笔订单 · 第 {{result.page}} 页 · 每页 {{result.page_size}} 笔</span>
        <Button v-if="result.total>result.page_size" variant="outline" :disabled="busy||result.page<=1" @click="currentPage(result.page-1,$event)">上一页</Button>
        <Button v-if="result.total>result.page_size" variant="outline" :disabled="busy||result.page*result.page_size>=result.total" @click="currentPage(result.page+1,$event)">下一页</Button>
      </nav>
    </SectionPanel>
  </div>
</template>
