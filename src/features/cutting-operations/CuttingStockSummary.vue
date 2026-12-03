<script setup lang="ts">
import { computed, inject, nextTick, ref, useId, watch } from 'vue'
import { RouterLink, routeLocationKey, routerKey } from 'vue-router'
import SectionPanel from '@/components/common/SectionPanel.vue'
import { Button } from '@/components/ui/button'
import { workspaceApi } from './workspaceApi'
import { readStockFilters, stockInventoryLocation, type StockFilters } from './location'
import { watchCuttingWorkspace } from './workspaceRefresh'
import { displayQuantity } from './quantityMath'
import { useStockRead } from './stockRead'

const props=withDefaults(defineProps<{active?:boolean}>(),{active:true})
const searchId=`cutting-stock-${useId()}`
const route=inject(routeLocationKey,undefined), router=inject(routerKey,undefined)
const search=ref<HTMLInputElement>()
const panel=ref<InstanceType<typeof SectionPanel>>()
const linked=()=>readStockFilters(route?.query)
const applied=ref(linked()), query=ref(applied.value.q)
const sampleCode=import.meta.env.VITE_CUTTING_ACCEPTANCE_RELEASE?.trim()
  ? import.meta.env.VITE_CUTTING_ACCEPTANCE_STOCK_SAMPLE_CODE?.trim() : ''
const cards=computed(()=>result.value?.data.filter(row=>!sampleCode||applied.value.q||row.code!==sampleCode)??[])

const {result,readAt,failed,busy,error,retryButton,read,cancel}=useStockRead(async (target:StockFilters)=>{
  let value=await workspaceApi.stockInventory(target)
  if(target.page>1&&!value.data.length){target={...target,page:1};value=await workspaceApi.stockInventory(target)}
  return {target,value}
}, target=>{
  applied.value=target
  if(route?.query.factory==='huakang-c'&&!route.query.line_id&&!route.query.view){
    const to=stockInventoryLocation(target)
    if(router?.resolve(to).fullPath!==route.fullPath)void router?.replace(to)
  }
},()=>panel.value?.focusTitle())
function clear(){query.value='';void read({q:'',page:1});search.value?.focus()}
watch([()=>props.active,()=>JSON.stringify(linked())],async([active],previous)=>{
  const wasActive=previous?.[0]
  if(!active){cancel();return}
  const target=linked()
  const same=target.q===applied.value.q&&target.page===applied.value.page
  if(!same||!wasActive)query.value=target.q
  if(!same||!wasActive)void read(target)
  if(wasActive===false){await nextTick();if(document.activeElement===document.body)search.value?.focus()}
},{immediate:true})
watchCuttingWorkspace(()=>{if(props.active)void read(applied.value)})
</script>

<template>
  <div class="cutting-overview">
    <div class="cutting-review-filters">
      <form class="order-toolbar" @submit.prevent="read({q:query.trim(),page:1},$event)">
        <label :for="searchId">物料编码／名称<input :id="searchId" ref="search" name="stock_material_q" v-model="query" maxlength="80" /></label>
        <Button :disabled="busy">查询库存</Button>
        <Button v-if="query||applied.q" type="button" variant="outline" :disabled="busy" @click="clear">清除筛选</Button>
      </form>
      <p v-if="query!==applied.q" class="cutting-muted" role="status">筛选有未查询的修改。</p>
    </div>
    <SectionPanel ref="panel" title="物料库存总览" class="cutting-content-panel">
      <p class="cutting-muted">全部订单<span v-if="result"> · 截至 {{result.day}} · 物料 {{applied.q||'全部'}}</span><span v-if="readAt"> · 取数时间 {{readAt}}（北京时间）</span></p>
      <p v-if="busy" role="status">正在核对本厂和外发库存…</p>
      <p v-if="error" role="alert">{{result?'读取失败，仍显示上次结果。':''}}{{error}}</p>
      <button v-if="failed" ref="retryButton" type="button" class="cutting-detail-link" :aria-disabled="busy" @click="!busy&&read(failed,$event)">按原条件重试</button>
      <div v-if="cards.length" class="cutting-stock-cards" aria-label="本厂与外发物料余额">
        <article v-for="row in cards" :key="row.key" class="cutting-stock-card">
          <header><h3>{{row.name}}</h3><p class="cutting-muted">{{[row.code,row.spec,row.color].filter(Boolean).join(' · ')}}</p></header>
          <dl class="cutting-stock-places">
            <div :class="{'is-zero':displayQuantity(row.internal_quantity)==='0'}"><dt>本厂现场</dt><dd>{{displayQuantity(row.internal_quantity)}} <small>{{row.unit}}</small></dd></div>
            <div class="cutting-stock-external" :class="{'is-zero':displayQuantity(row.outsourced_quantity)==='0'}"><dt>外发在外</dt><dd>{{displayQuantity(row.outsourced_quantity)}} <small>{{row.unit}}</small></dd></div>
          </dl>
          <footer><span>合计 <strong>{{displayQuantity(row.total_quantity)}}</strong> {{row.unit}}</span>
            <Button as-child variant="outline"><RouterLink :to="stockInventoryLocation(applied,row.key,{q:'',execution:'',day:result!.day,page:1})" :aria-label="`查看订单明细 ${row.name} ${row.code}（${row.unit}）`">查看订单明细 <span aria-hidden="true">→</span></RouterLink></Button>
          </footer>
        </article>
      </div>
      <details v-if="cards.length" class="cutting-stock-basis"><summary>余额口径</summary><p class="cutting-muted">账面余料为已签收量扣除退仓、正常耗用和损耗后的数量。</p></details>
      <p v-if="result&&!cards.length" class="cutting-no-records">{{applied.q?'当前筛选无匹配物料。':'本页暂无可展示的物料。'}}</p>
      <nav v-if="result&&result.total>result.page_size" class="order-pagination" aria-label="物料库存总览分页">
        <span>第 {{result.page}} 页<template v-if="!sampleCode||applied.q"> · 共 {{result.total}} 种</template></span>
        <Button variant="outline" :disabled="busy||result.page<=1" @click="read({...applied,page:result.page-1},$event)">上一页</Button>
        <Button variant="outline" :disabled="busy||result.page*result.page_size>=result.total" @click="read({...applied,page:result.page+1},$event)">下一页</Button>
      </nav>
    </SectionPanel>
  </div>
</template>
