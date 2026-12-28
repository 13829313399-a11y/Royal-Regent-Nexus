<script setup lang="ts">
import { watchCuttingWorkspace } from './workspaceRefresh'
import { computed,nextTick,onBeforeUnmount,ref,useId,watch } from 'vue'
import { RouterLink } from 'vue-router'
import SectionPanel from '@/components/common/SectionPanel.vue'
import { Button } from '@/components/ui/button'
import CuttingInventoryOrderCard from './CuttingInventoryOrderCard.vue'
import { businessDay,workspaceApi,type InventoryView } from './workspaceApi'
import { cuttingInventoryDestination } from './location'
import { errorMessage } from './api'
import { trackReadFocus } from './readFocus'
const emit=defineEmits<{open:[lineId:string,issueId:string]}>()
const props=withDefaults(defineProps<{active?:boolean;linked?:{material?:string;day?:string}}>(),{active:true})
const filterId=`cutting-inventory-${useId()}`
const result=ref<InventoryView>(),query=ref(''),execution=ref(''),busy=ref(false),error=ref('')
const panel=ref<InstanceType<typeof SectionPanel>>()
const cutoff=ref(props.linked?.day??businessDay())
const applied=ref({q:'',execution:'',day:cutoff.value})
type Query={q:string;execution:string;page:number;view:'orders';day:string;material?:string}
const failedQuery=ref<Query>()
const unapplied=computed(()=>query.value!==applied.value.q||execution.value!==applied.value.execution||cutoff.value!==applied.value.day)
const materialLabel=computed(()=>result.value?.material
  ? [result.value.material.code,result.value.material.name,result.value.material.spec,result.value.material.color,result.value.material.unit].filter(Boolean).join(' · ')
  : '已按所选物料筛选')
let generation=0,alive=true
async function load(page=1,apply=false,background=false){
  if(apply){applied.value={q:query.value,execution:execution.value,day:cutoff.value};page=1}
  await read({...applied.value,page,view:'orders',...(props.linked?.material?{material:props.linked.material}:{})},background)
}
async function read(request:Query,background=false){
  const ticket=++generation;busy.value=true;error.value='';failedQuery.value=undefined
  if(!background)result.value=undefined
  try{const value=await workspaceApi.inventory(request);if(alive&&ticket===generation)result.value=value}
  catch(e){if(alive&&ticket===generation){result.value=undefined;error.value=errorMessage(e);failedQuery.value={...request}}}finally{if(alive&&ticket===generation)busy.value=false}}
function retry(){if(failedQuery.value&&!busy.value)void read({...failedQuery.value})}
function clearFilters(){query.value='';execution.value='';cutoff.value=applied.value.day;void load(1,true)}
watch(()=>[props.active,props.linked?.material,props.linked?.day] as const,async([active,material,day],previous)=>{
  if (material!==previous?.[1] || day!==previous?.[2]) {
    const date=day??businessDay()
    cutoff.value=date
    if(material){
      query.value='';execution.value=''
      applied.value={q:'',execution:'',day:date}
    } else applied.value={...applied.value,day:date}
  }
  if (!active) {generation++;busy.value=false;return}
  const start=document.activeElement
  const focus=material&&start?.closest('.cutting-stock-cards')?trackReadFocus(undefined,true):undefined
  void load()
  if (material) {
    await nextTick()
    const restore=focus?.finish()||(start===document.body&&document.activeElement===document.body)
    if(restore&&props.active&&props.linked?.material===material)panel.value?.focusTitle()
  }
},{immediate:true})
onBeforeUnmount(()=>{alive=false;generation++})
watchCuttingWorkspace(()=>{if(props.active)void load(1,false,true)})
</script>
<template>
  <div class="cutting-overview">
    <div class="cutting-review-filters">
      <form class="order-toolbar" @submit.prevent="load(1,true)">
        <label :for="`${filterId}-query`">订单号／货号<input :id="`${filterId}-query`" name="order_q" v-model="query" maxlength="80" /></label>
        <label :for="`${filterId}-day`">截至业务日期<input :id="`${filterId}-day`" name="inventory_day" v-model="cutoff" type="date" required :max="businessDay()" /></label>
        <label :for="`${filterId}-execution`">保管范围<select :id="`${filterId}-execution`" name="execution" v-model="execution"><option value="">本厂与外发</option><option value="internal">本厂现场</option><option value="outsourced">外发在外</option></select></label>
        <Button :disabled="busy">查询汇总</Button>
      </form>
      <p v-if="unapplied || failedQuery" class="cutting-muted">当前查询条件：订单号／货号 {{applied.q||'全部'}}；保管范围 {{applied.execution==='internal'?'本厂现场':applied.execution==='outsourced'?'外发在外':'本厂与外发'}}；截至 {{result?.day??applied.day}}。</p>
      <p v-if="unapplied" role="status" class="cutting-muted">筛选有未查询的修改。</p>
    </div>
    <SectionPanel ref="panel" title="订单领用汇总" class="cutting-content-panel">
      <template v-if="linked" #action><Button as-child variant="outline"><RouterLink :to="cuttingInventoryDestination()">返回库存台账</RouterLink></Button></template>
      <p v-if="linked?.material" class="cutting-stock-drilldown">{{materialLabel}} <RouterLink class="cutting-detail-link" :to="cuttingInventoryDestination('orders',applied.day)">查看全部物料</RouterLink></p>
      <p v-if="busy" role="status" :class="{ 'sr-only': !!result }">正在核对申请、实发、签收与可退量…</p><p v-if="error" role="alert">{{error}}</p>
      <Button v-if="failedQuery" variant="outline" :disabled="busy" @click="retry">按原条件重试（第 {{failedQuery.page}} 页）</Button>
        <div v-if="result&&Object.keys(result.units).length" class="cutting-inventory-unit-summary" aria-label="按单位汇总">
          <p v-for="(value,unit) in result.units" :key="unit"><strong>{{unit}}</strong> · 申请 {{value.requested_quantity??'—'}} · 实发 {{value.issued_quantity??'—'}} · 签收 {{value.received_quantity??'—'}} · 可退 {{value.returnable_quantity??'—'}} · 账面余料 {{value.remaining_quantity}}</p>
        </div>
        <div class="cutting-visual-grid">
          <CuttingInventoryOrderCard v-for="row in result?.data" :key="`${result?.day??applied.day}-${row.issue_id}`"
            :row="row" :day="result?.day??applied.day" :order-first="!!linked?.material" @open="(line,issue)=>emit('open',line,issue)" />
        </div>
      <p v-if="result&&!result.total" class="cutting-no-records">
        截至所选业务日期，{{applied.q||applied.execution||linked?.material?'当前筛选暂无领料申请。可调整日期或筛选后再查。':'暂无领料申请。'}}
        <Button v-if="applied.q||applied.execution" variant="outline" :disabled="busy" @click="clearFilters">清除筛选</Button>
      </p>
      <nav v-if="result" class="order-pagination" aria-label="订单领用汇总分页"><span>第 {{result.page}} 页 · 共 {{result.total}} 组</span><template v-if="result.total>result.page_size"><Button variant="outline" :disabled="busy||result.page<=1" @click="load(result.page-1)">上一页</Button><Button variant="outline" :disabled="busy||result.page*result.page_size>=result.total" @click="load(result.page+1)">下一页</Button></template></nav>
    </SectionPanel>
  </div>
</template>
