<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, useId } from 'vue'
import { Button } from '@/components/ui/button'
import { ChevronRight, X } from '@lucide/vue'
import { errorMessage } from './api'
import { materialApi, type WarehouseMaterial } from './materialsApi'
import type { CuttingOrder } from './ordersApi'
import { businessDay } from './workspaceApi'
import { displayQuantity } from './quantityMath'
import { checkPick, directApi, pendingBatches, groupsOf, type Batch, type Pick, type Preview, type Result } from './directRequests'

const props=defineProps<{owner?:string; readOnly?:boolean}>()
const owner=props.owner
const emit=defineEmits<{submitted:[result:Result]}>()
const modal=ref<HTMLDialogElement>(), heading=useId()
const preview=ref<Preview>(), orders=ref<Batch['orders']>([]), picks=ref<Pick[]>([])
const date=ref(''), reason=ref(''), error=ref(''), warning=ref('')
const needsLogin=ref(false), loading=ref(false), sending=ref(false), pending=ref<Batch>()
const mapping=ref<Pick>(), search=ref(''), candidates=ref<WarehouseMaterial[]>([])
const searchError=ref(''), searching=ref(false)
let readId=0, searchId=0, edited=false
const groups=computed(()=>groupsOf(picks.value))
// Show validation problems without closing the row while the user is typing.
function vRevealError(el:HTMLDetailsElement, {value,oldValue}:{value:unknown;oldValue:unknown}) {
  if(value && !oldValue) el.open=true
}
const selected=computed(()=>picks.value.filter(line=>line.included))
const count=computed(()=>new Set(selected.value.map(l=>l.line_id)).size)
const itemCount=computed(()=>groups.value.filter(g=>g.count).length)
const invalid=computed(()=>!selected.value.length||selected.value.length>600||groups.value.some(g=>g.error)||
  !date.value||date.value>businessDay())
const complete=computed(()=>picks.value.filter(l=>!/[1-9]/.test(l.remaining)).length)
const locked=computed(()=>sending.value||!!pending.value)
function markEdited(){edited=true}
function unload(e:BeforeUnloadEvent){
  if(edited||locked.value){e.preventDefault();e.returnValue=''}
}
function close(force=false){
  if(!force&&(locked.value||(edited&&!window.confirm('放弃本次领料申请的修改？'))))return false
  ++readId; ++searchId; edited=false
  if(modal.value?.open)modal.value.close()
  window.removeEventListener('beforeunload',unload)
  mapping.value=undefined; preview.value=undefined; picks.value=[]
  return true
}
onMounted(()=>{
  const saved=owner&&pendingBatches.get(owner)
  if(!saved)return
  pending.value=saved
  orders.value=saved.orders
  error.value='上次申请结果尚未确认，请先核对原操作。'
  modal.value?.showModal()
  window.addEventListener('beforeunload',unload)
})
function clearPending(){
  if(owner&&pendingBatches.get(owner)?.operation_id===pending.value?.operation_id)pendingBatches.delete(owner)
  pending.value=undefined
}
onBeforeUnmount(()=>close(true))
function open(rows:CuttingOrder[]){
  if(props.readOnly||!rows.length||locked.value||modal.value?.open)return
  orders.value=rows.map(o=>({line_id:o.line_id,version:o.current!.version}))
  date.value=businessDay();reason.value=''
  warning.value=rows.some(o=>o.stock_check?.state==='short')?'存在采购缺口，申请前请核对可领数量。':
    rows.some(o=>o.stock_check?.lines.some(l=>l.pending_inspection))?'涉及待检批次，仓库发料前需复核。':''
  modal.value?.showModal()
  window.addEventListener('beforeunload',unload)
  void load()
}
defineExpose({open,discard:()=>!modal.value?.open||close()})
async function load(){
  if(locked.value||edited&&!window.confirm('重新汇总将还原数量和物料对应，继续吗？'))return
  const ticket=++readId
  ++searchId; mapping.value=undefined; edited=false
  loading.value=true;needsLogin.value=false;error.value='';preview.value=undefined;picks.value=[]
  try{
    const data=await directApi.preview(orders.value)
    if(ticket!==readId)return
    preview.value=data
    picks.value=data.lines.map(l=>({...l,quantity:displayQuantity(l.remaining),chosen:l.warehouse,basis:'',included:/[1-9]/.test(l.remaining)}))
  }catch(e){
    if(ticket===readId){
      needsLogin.value=(e as {response?:{status:number}}).response?.status===401
      error.value=errorMessage(e)
    }
  }
  finally{if(ticket===readId)loading.value=false}
}
async function lookup(line:Pick){
  if(mapping.value!==line){search.value=line.code;mapping.value=line}
  const ticket=++searchId
  candidates.value=[];searchError.value='';searching.value=true
  try{
    const data=await materialApi.catalog(search.value)
    if(ticket!==searchId)return
    candidates.value=data.items.filter(m=>m.unit===line.unit&&(m.category==='FABRIC')===line.fabric)
    if(!candidates.value.length)searchError.value='没有同类同单位的候选，请换编码或名称查询。'
  }catch(e){if(ticket===searchId)searchError.value=errorMessage(e)}
  finally{if(ticket===searchId)searching.value=false}
}
function choose(m:WarehouseMaterial){
  if(!mapping.value)return
  mapping.value.chosen=m;mapping.value.basis='';mapping.value=undefined;edited=true
}
function toggle(lines:Pick[],value:boolean){
  for(const row of lines)if(/[1-9]/.test(row.remaining))row.included=value
  edited=true
}
async function send(recover=false){
  if(sending.value||(!recover&&props.readOnly))return
  const retry=!!pending.value
  if(!pending.value){
    if(invalid.value||!preview.value||recover)return
    pending.value={factory_id:'huakang-c',operation_id:crypto.randomUUID(),orders:orders.value,
      expected_version:preview.value.revision,fingerprint:preview.value.fingerprint,
      business_date:date.value,due_date:null,reason:reason.value.trim()||'按已关联 BOM 核对订单领料',
      parts:selected.value.map(r=>({line_id:r.line_id,row:r.row,material_id:r.chosen!.id,
        material_revision:r.chosen!.revision,quantity:r.quantity,mapping_basis:r.basis.trim()}))}
  }
  const ticket=readId
  const original=pending.value
  if(owner)pendingBatches.set(owner,original)
  sending.value=true; error.value=''
  try{
    const response=recover?await directApi.recover(original):{state:'committed' as const,result:await directApi.submit(original)}
    if(ticket!==readId)return
    clearPending()
    if(response.state==='abandoned'&&!preview.value){close(true);window.alert('已核实原申请未执行，可重新选择订单。');return}
    if(response.state==='abandoned'){error.value='已停止未执行的申请，请核对后再提交。';return}
    close(true);emit('submitted',response.result)
  }catch(e){
    if(ticket!==readId)return
    const status=(e as {response?:{status:number}}).response?.status
    if(!retry&&!recover&&status&&[401,403,404,409,422].includes(status))clearPending()
    needsLogin.value=status===401
    if(status===401||status===403){preview.value=undefined;picks.value=[];mapping.value=undefined}
    error.value=errorMessage(e)+(pending.value?' 提交结果未确认，请核对原操作。':'')
  }finally{sending.value=false}
}
</script>

<template>
  <dialog ref="modal" class="direct-modal" :aria-labelledby="heading" @cancel.prevent="close()">
    <header><h3 :id="heading">核对领料申请</h3><span>已选 {{orders.length}} 款</span>
      <Button variant="ghost" size="sm" :disabled="locked" aria-label="关闭申请" @click="close()"><X /></Button>
    </header>
    <div class="direct-scroll"><fieldset :disabled="locked" @input="markEdited">
      <p v-if="loading" role="status">正在核对订单、BOM 和已申请数量…</p>
      <template v-else-if="preview">
        <div class="fields">
          <label>申请日期<input name="direct_date" v-model="date" type="date" :max="businessDay()" required /></label>
          <label>备注<input name="direct_reason" v-model="reason" maxlength="500" placeholder="按已关联 BOM 核对订单领料" /></label>
        </div>
        <p class="hint">相同仓库物料按版本和单位汇总，展开可改各单数量。申请不扣库存。<strong v-if="warning">{{warning}}</strong></p>
        <p v-if="complete" class="hint">{{complete}} 行已足额申请，不重复提交。</p>
        <div v-for="g in groups" :key="g.key" class="group" :class="{shared:g.lines.length>1}">
          <input type="checkbox" name="material_group" :aria-label="'整组选择 '+(g.label?.code||g.lines[0]?.code)" :checked="!!g.count&&g.lines.every(l=>l.included||!/[1-9]/.test(l.remaining))"
            :indeterminate="!!g.count&&g.lines.some(l=>!l.included&&/[1-9]/.test(l.remaining))" :disabled="g.lines.every(l=>!/[1-9]/.test(l.remaining))"
            @change="toggle(g.lines,($event.target as HTMLInputElement).checked)" />
          <details v-reveal-error="g.error">
            <summary>
              <ChevronRight aria-hidden="true" :size="17"/>
              <span><b>{{g.label?.code||g.lines[0]?.code}}</b>　{{g.label?.name||g.lines[0]?.name}}
                <small v-if="g.label">{{g.label.spec===g.label.name?'':g.label.spec}} {{g.label.color}} V{{g.label.revision}}</small>
              </span>
              <span>{{g.lines.length}} 行</span>
              <strong :class="{problem:g.error}">{{g.error||g.total+' '+g.lines[0]?.unit}}</strong>
            </summary>
            <div v-for="row in g.lines" :key="row.line_id+'-'+row.row" class="part">
              <label><input type="checkbox" name="source_row" v-model="row.included" :disabled="!/[1-9]/.test(row.remaining)" />{{row.product_no}} · {{row.order_no}}</label>
              <span>BOM V{{row.bom_version}} 第 {{row.row+1}} 行 · {{row.stage}}</span>
              <span>理论 {{displayQuantity(row.theoretical)}}　已申请 {{displayQuantity(row.applied)}}</span>
              <label>本次<input name="part_quantity" :aria-label="row.product_no+' 第'+(row.row+1)+'行申请量'" v-model.trim="row.quantity" :disabled="!row.included" maxlength="19" inputmode="decimal"/>{{row.unit}}</label>
              <strong v-if="row.included&&checkPick(row)" class="problem">{{checkPick(row)}}</strong>
              <template v-if="!row.warehouse&&row.included">
                <span>原料 {{row.code}} · {{row.name}}</span>
                <Button variant="outline" size="sm" @click="lookup(row)">对应仓库物料</Button>
                <label v-if="row.chosen">核对依据<input name="mapping_basis" v-model="row.basis" maxlength="500" placeholder="至少 4 个字"/></label>
                <div v-if="mapping===row" class="match">
                  <input name="direct_search" v-model="search" aria-label="查仓库物料" maxlength="80" @keydown.enter.prevent="lookup(row)"/>
                  <Button size="sm" @click="lookup(row)">查询</Button>
                  <span v-if="searching">查询中…</span><span v-if="searchError" role="alert">{{searchError}}</span>
                  <button class="candidate" v-for="m in candidates" :key="m.id" @click="choose(m)">{{m.code}} · {{m.name}} · {{m.spec}} {{m.color}} / {{m.unit}} V{{m.revision}}</button>
                </div>
              </template>
            </div>
          </details>
        </div>
      </template>
    </fieldset></div>
    <footer>
      <p v-if="error" role="alert" class="problem">{{error}} <a v-if="needsLogin" href="/login" target="_blank" rel="noopener">重新登录</a></p>
      <p v-if="selected.length>600" role="alert">每次最多 600 行，请分批勾选。</p>
      <p v-if="date>businessDay()" role="alert">申请日期不能晚于今天。</p>
      <span v-if="preview" aria-live="polite">{{count}} 款 · {{selected.length}} 行 → <b>{{itemCount}} 种物料</b></span>
      <Button v-if="!pending" variant="outline" :disabled="loading" @click="load">重新汇总</Button>
      <Button v-if="pending&&!sending" variant="outline" @click="send(true)">核对结果／停止未执行申请</Button>
      <Button v-if="!readOnly" :disabled="sending||loading||(!pending&&invalid)" @click="send()">{{sending?'正在提交…':pending?'重试原申请':'确认提交领料申请'}}</Button>
    </footer>
  </dialog>
</template>
<style scoped>
.direct-modal{margin:auto;width:min(1020px,96vw);max-width:none;max-height:94dvh;padding:0;border-radius:16px;border:1px solid var(--border);background:var(--card);color:var(--foreground);box-shadow:0 24px 80px #00242b40;font-variant-numeric:tabular-nums}
.direct-modal[open]{display:flex;flex-direction:column}
.direct-modal::backdrop{background:rgb(9 30 42 / 45%)}
header,footer,.part,.match,label{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
header,footer{padding:14px 20px;flex:none}
header{border-bottom:1px solid var(--border)}
header h3{font-size:19px;font-weight:650}
header span,.hint,small{color:var(--muted-foreground)}
header button{margin-left:auto}
.direct-scroll{overflow:auto;overscroll-behavior:contain;min-height:0;flex:1 1 auto}
fieldset{padding:16px 20px;min-width:0;margin:0;border:0}
footer{position:relative;background:var(--card)}
.fields{display:grid;grid-template-columns:minmax(160px,1fr) 2fr;gap:14px}
.fields label{display:grid;gap:4px}
input:not([type=checkbox]){border:1px solid var(--border);border-radius:7px;background:var(--background);padding:7px 9px;min-width:0;max-width:100%}
input[type=checkbox]{width:17px;height:17px;accent-color:var(--primary);cursor:pointer}
.hint{font-size:13px;margin:12px 0}
.hint strong{color:var(--foreground);margin-left:4px}
.problem{color:var(--destructive)}
.group{display:grid;grid-template-columns:20px minmax(0,1fr);gap:10px;border-top:1px solid var(--border);padding:0 6px}
.shared{background:color-mix(in srgb,var(--primary) 5%,var(--card))}
.shared summary span:last-of-type{color:var(--primary)}
.group>input{margin-top:18px}
summary{display:grid;grid-template-columns:18px minmax(0,1fr) 64px minmax(125px,21%);gap:8px;align-items:center;list-style:none;cursor:pointer;padding:9px 0;min-height:54px;overflow-wrap:anywhere}
summary::-webkit-details-marker{display:none}
details[open] summary svg{transform:rotate(90deg)}
summary strong,footer b,.candidate{color:var(--primary)}
summary strong,summary span:last-of-type{text-align:right}
small{margin-left:10px;font-size:12px;font-weight:400}
.part{background:var(--muted);border-radius:8px;margin-bottom:6px;padding:9px 12px;justify-content:space-between;font-size:13px;overflow-wrap:anywhere}
.part label{flex-direction:row}
.part input[inputmode]{width:108px;text-align:right}
.match,.candidate,footer p{width:100%}
.candidate{text-align:left;cursor:pointer}
footer{border-top:1px solid var(--border);justify-content:flex-end}
footer span{margin-right:auto}
:focus-visible{outline:2px solid var(--ring);outline-offset:2px}
@media(max-width:760px){
  header,footer,fieldset{padding:10px 12px}
  .fields{grid-template-columns:1fr}
  summary{grid-template-columns:16px minmax(0,1fr);gap:4px}
  summary span:last-of-type,summary strong{grid-column:2;text-align:left}
  footer{font-size:13px;gap:6px}
  footer span{width:100%}
  footer :deep(button){font-size:12px;padding-inline:7px}
}
</style>
