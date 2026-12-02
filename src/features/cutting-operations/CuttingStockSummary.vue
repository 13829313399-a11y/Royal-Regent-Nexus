<script setup lang="ts">
import { nextTick, onBeforeUnmount, ref, useId, watch } from 'vue'
import { RouterLink } from 'vue-router'
import SectionPanel from '@/components/common/SectionPanel.vue'
import { Button } from '@/components/ui/button'
import { workspaceApi, type StockInventoryView } from './workspaceApi'
import { cuttingInventoryDestination } from './location'
import { errorMessage } from './api'
import { watchCuttingWorkspace } from './workspaceRefresh'
import { displayQuantity } from './quantityMath'

const props=withDefaults(defineProps<{active?:boolean}>(),{active:true})
const searchId=`cutting-stock-${useId()}`
const search=ref<HTMLInputElement>()
const query=ref('')
const applied=ref({q:'',page:1})
const result=ref<StockInventoryView>()
const failed=ref<typeof applied.value>()
const busy=ref(false), error=ref('')
let generation=0

async function read(target:typeof applied.value){
  const request=++generation
  busy.value=true;error.value='';result.value=undefined;failed.value=undefined
  try {
    const value=await workspaceApi.stockInventory(target)
    if(request===generation){result.value=value;applied.value=target}
  } catch(e) {
    if(request===generation){error.value=errorMessage(e);failed.value=target}
  } finally {if(request===generation)busy.value=false}
}
function clear(){query.value='';void read({q:'',page:1});search.value?.focus()}
watch(()=>props.active,async(active,previous)=>{
  if(!active){generation++;busy.value=false;return}
  void read(applied.value)
  if(previous===false){await nextTick();if(document.activeElement===document.body)search.value?.focus()}
},{immediate:true})
watchCuttingWorkspace(()=>{if(props.active)void read(applied.value)})
onBeforeUnmount(()=>{generation++})
</script>

<template>
  <div class="cutting-overview">
    <div class="cutting-review-filters">
      <form class="order-toolbar" @submit.prevent="read({q:query,page:1})">
        <label :for="searchId">物料编码／名称<input :id="searchId" ref="search" name="stock_material_q" v-model="query" maxlength="80" /></label>
        <Button :disabled="busy">查询库存</Button>
        <Button v-if="query||applied.q" type="button" variant="outline" :disabled="busy" @click="clear">清除筛选</Button>
      </form>
      <p v-if="query!==applied.q" class="cutting-muted" role="status">筛选有未查询的修改。</p>
    </div>
    <SectionPanel title="物料库存总览" class="cutting-content-panel">
      <p class="cutting-muted">全部订单<span v-if="result"> · 截至 {{result.day}}</span></p>
      <p v-if="busy" role="status">正在核对本厂和外发库存…</p>
      <p v-if="error" role="alert">{{error}}</p>
      <Button v-if="failed" type="button" variant="outline" @click="read(failed)">按原条件重试</Button>
      <div v-if="result?.data.length" class="cutting-stock-cards" aria-label="本厂与外发物料余额">
        <article v-for="row in result.data" :key="row.key" class="cutting-stock-card">
          <header><h3>{{row.name}}</h3><p class="cutting-muted">{{[row.code,row.spec,row.color].filter(Boolean).join(' · ')}}</p></header>
          <dl class="cutting-stock-places">
            <div :class="{'is-zero':displayQuantity(row.internal_quantity)==='0'}"><dt>本厂现场</dt><dd>{{displayQuantity(row.internal_quantity)}} <small>{{row.unit}}</small></dd></div>
            <div class="cutting-stock-external" :class="{'is-zero':displayQuantity(row.outsourced_quantity)==='0'}"><dt>外发在外</dt><dd>{{displayQuantity(row.outsourced_quantity)}} <small>{{row.unit}}</small></dd></div>
          </dl>
          <footer><span>合计 <strong>{{displayQuantity(row.total_quantity)}}</strong> {{row.unit}}</span>
            <Button as-child variant="outline"><RouterLink :to="cuttingInventoryDestination('orders',result.day,row.key)" :aria-label="`查看订单明细 ${row.name} ${row.code}（${row.unit}）`">查看订单明细 <span aria-hidden="true">→</span></RouterLink></Button>
          </footer>
        </article>
      </div>
      <details v-if="result?.data.length" class="cutting-stock-basis"><summary>余额口径</summary><p class="cutting-muted">账面余料为已签收量扣除退仓、正常耗用和损耗后的数量。</p></details>
      <p v-if="result&&!result.data.length" class="cutting-no-records">{{applied.q?'当前筛选无匹配物料。':'暂无裁床关联库存记录。'}}</p>
      <nav v-if="result&&result.total>result.page_size" class="order-pagination" aria-label="物料库存总览分页">
        <span>第 {{result.page}} 页 · 共 {{result.total}} 种</span>
        <Button variant="outline" :disabled="busy||result.page<=1" @click="read({...applied,page:result.page-1})">上一页</Button>
        <Button variant="outline" :disabled="busy||result.page*result.page_size>=result.total" @click="read({...applied,page:result.page+1})">下一页</Button>
      </nav>
    </SectionPanel>
  </div>
</template>
