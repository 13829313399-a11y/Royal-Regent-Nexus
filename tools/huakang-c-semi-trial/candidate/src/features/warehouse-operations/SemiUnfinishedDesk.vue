<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'
import { Button } from '@/components/ui/button'
import { http,getApiErrorMessage } from '@/lib/http'
import type { WarehouseDocument } from '@/api/warehouseOperations'
import { warehouseRequestId } from './requestIdentity'
import { shanghaiToday } from './semiInventorySetup'
import { semiVoucher } from './semiPresentation'
import { operationLabels } from './operations'
import { useSemiCommandScope, uncertainSemiCommand } from './semiCommandScope'
type Kind='PROCESS_OUT'|'REWORK_OUT'|'PACK_WAIT'|'UNSETTLED_FEE'
type Row={evidence_id:string;kind:Kind;source_no:string;source_line:string;source_date:string;cutoff:string;quantity:string;unit:string;reason:string;status:'PENDING_VERIFY'|'VOID';original_id:string;original_kind:string;actor_name:string;void_reason?:string;verification?:string;verification_notes?:string[];current_verification?:string;current_verification_notes?:string[]}
type Draft={factory_id:'huakang-c';request_id:string;kind:Kind;source_no:string;source_line:string;source_date:string;cutoff:string;quantity:string;unit:string;reason:string;original_id:string}
const endpoint='/warehouse-operations/semi/inventory-setup/unfinished'
const labels:Record<Kind,string>={PROCESS_OUT:'加工在外',REWORK_OUT:'返修在外',PACK_WAIT:'包装待签',UNSETTLED_FEE:'未结费用（参考）'}
type VoidDraft={factory_id:'huakang-c';request_id:string;evidence_id:string;reason:string}
const scope=useSemiCommandScope<Draft|VoidDraft>('semi-unfinished-pending-huakang-c')
const rows=ref<Row[]>([]),docs=ref<WarehouseDocument[]>([]),correct=ref(false),error=ref(''),busy=ref(false)
const draft=ref<Draft>(),frozen=ref<Draft>(),voidTarget=ref<Row>(),voidReason=ref(''),voidRequest=ref('')
const filter=ref<Kind|''>('')
const frozenVoid=ref<VoidDraft>()
const editKey='semi-unfinished-edit-huakang-c'
type Edit={owner:string;draft?:Draft;voidId?:string;voidReason?:string;voidRequest?:string}
let editingRestore=false
function readEdit():Edit|undefined{try{const value=JSON.parse(sessionStorage.getItem(editKey)||'null');return value?.owner?value:undefined}catch{return undefined}}
function clearEdit(){try{sessionStorage.removeItem(editKey)}catch{}}
function discardForeignEdit(){
 const owner=scope.owner.value,edit=readEdit()
 // This component may not be mounted while accounts change. Check the
 // persisted owner on the first mount as well as subsequent identity changes;
 // an unconfirmed/logged-out session must not erase a same-account draft.
 if(owner&&edit&&edit.owner!==owner)clearEdit()
}
watch(scope.owner,discardForeignEdit,{immediate:true,flush:'sync'})
function saveEdit(){
 if(editingRestore||!scope.ready.value||!scope.owner.value||scope.pending.value)return
 if(draft.value||voidTarget.value){
  try{sessionStorage.setItem(editKey,JSON.stringify({owner:scope.owner.value,draft:draft.value,voidId:voidTarget.value?.evidence_id,voidReason:voidReason.value,voidRequest:voidRequest.value}))}catch{}
 }
}
watch([draft,voidTarget,voidReason,voidRequest],saveEdit,{deep:true})
const editing= computed(()=>!!draft.value||!!voidTarget.value)
function cancelEdit(){
 if(busy.value||frozen.value||frozenVoid.value)return
 draft.value=undefined;voidTarget.value=undefined;voidReason.value='';clearEdit()
}
let loadEpoch=0
function restore(){
 discardForeignEdit()
 const saved=scope.pending.value
 if(!correct.value)return
 if(!saved){
  const edit=readEdit();if(!edit||edit.owner!==scope.owner.value)return
  editingRestore=true
  if(edit.draft)draft.value={...edit.draft}
  if(edit.voidId){voidTarget.value=rows.value.find(r=>r.evidence_id===edit.voidId&&r.status==='PENDING_VERIFY');voidReason.value=edit.voidReason||'';voidRequest.value=edit.voidRequest||''}
  editingRestore=false;return
 }
 if(saved.action==='save'&&'kind' in saved.payload){draft.value={...saved.payload};frozen.value=saved.payload}
 if(saved.action==='void'&&'evidence_id' in saved.payload){
   const command=saved.payload;voidTarget.value=rows.value.find(r=>r.evidence_id===command.evidence_id);if(voidTarget.value){voidReason.value=command.reason;voidRequest.value=command.request_id;frozenVoid.value=command}
 }
 error.value='原提交结果未明，请核对原件或用原内容重试。'
}
const visible=computed(()=>rows.value.filter(r=>!filter.value||r.kind===filter.value))
const choices=computed(()=>docs.value.filter(r=>!r.reversed&&draft.value&&({PROCESS_OUT:['TASK','PROCESS_SEND'],REWORK_OUT:['REWORK_SEND'],PACK_WAIT:['PACK_SEND'],UNSETTLED_FEE:['TASK','PROCESS_RETURN']}[draft.value.kind]).includes(r.kind)))
async function load(){
 const ticket=scope.readTicket(),epoch=++loadEpoch
 try{
  const result=(await http.get(endpoint,{params:{factory_id:'huakang-c'}})).data
  if(!scope.validRead(ticket)||epoch!==loadEpoch)return
  if(!Array.isArray(result?.rows)||!result?.permissions)throw new Error('未完清册响应不完整，请刷新核对')
  rows.value=result.rows;correct.value=result.permissions.correct===true
  if(!correct.value){draft.value=undefined;voidTarget.value=undefined;frozen.value=undefined;frozenVoid.value=undefined}
  const resultDocs=Array.isArray(result.original_options)?result.original_options:[]
  if(scope.validRead(ticket)&&epoch===loadEpoch){docs.value=resultDocs;if(!draft.value&&!voidTarget.value)restore()}
 }catch(e){if(scope.validRead(ticket)&&epoch===loadEpoch){correct.value=false;error.value=getApiErrorMessage(e)}}
}
watch(scope.identity,()=>{loadEpoch++;editingRestore=true;rows.value=[];docs.value=[];correct.value=false;busy.value=false;draft.value=undefined;voidTarget.value=undefined;frozen.value=undefined;frozenVoid.value=undefined;error.value='';discardForeignEdit();editingRestore=false;if(scope.ready.value)void load()})
onMounted(load)
function begin(){if(!correct.value||scope.pending.value||busy.value||editing.value)return;draft.value={factory_id:'huakang-c',request_id:warehouseRequestId(),kind:'PROCESS_OUT',source_no:'',source_line:'',source_date:shanghaiToday(),cutoff:shanghaiToday(),quantity:'',unit:'',reason:'',original_id:''};frozen.value=undefined}
async function save(){
 if(!draft.value||!correct.value||busy.value)return
 const payload=frozen.value||{...draft.value};const ticket=scope.start('save',payload);if(!ticket)return
 busy.value=true;error.value=''
 try{await http.post(endpoint,payload);if(scope.valid(ticket)){scope.finish(ticket);draft.value=undefined;frozen.value=undefined;clearEdit();await load()}}
 catch(e){if(scope.valid(ticket)){frozen.value=uncertainSemiCommand(e)?payload:undefined;if(!frozen.value)scope.finish(ticket);error.value=frozen.value?'结果未明，请用原内容重试。':getApiErrorMessage(e)}}
 finally{if(scope.valid(ticket)||!scope.pending.value)busy.value=false}
}
function startVoid(row:Row){if(!correct.value||scope.pending.value||busy.value||editing.value)return;voidTarget.value=row;voidReason.value='';voidRequest.value=warehouseRequestId();frozenVoid.value=undefined}
async function revoke(){
 if(!voidTarget.value||!voidReason.value.trim()||busy.value||!correct.value)return
 const payload=frozenVoid.value||{factory_id:'huakang-c' as const,request_id:voidRequest.value,evidence_id:voidTarget.value.evidence_id,reason:voidReason.value.trim()}
 const ticket=scope.start('void',payload);if(!ticket)return
 busy.value=true;error.value=''
 try{await http.post(endpoint+'/void',payload);if(scope.valid(ticket)){scope.finish(ticket);voidTarget.value=undefined;frozenVoid.value=undefined;clearEdit();await load()}}
 catch(e){if(scope.valid(ticket)){frozenVoid.value=uncertainSemiCommand(e)?payload:undefined;if(!frozenVoid.value)scope.finish(ticket);error.value=frozenVoid.value?'结果未明，请用原内容重试。':getApiErrorMessage(e)}}
 finally{if(scope.valid(ticket)||!scope.pending.value)busy.value=false}
}
function link(row:Row){const section=row.kind==='PACK_WAIT'?'inventory':row.kind==='REWORK_OUT'?'exceptions':'receipts';const view=row.kind==='PACK_WAIT'?'packaging':row.kind==='REWORK_OUT'?'rework':'processing';return {path:'/modules/pmc-warehouse/semi-finished-warehouse/'+section,query:{factory:'huakang-c',view,record:row.original_id}}}
</script>
<template>
 <section class="semi-setup-card unfinished" aria-label="未完业务清册">
  <div class="warehouse-table-heading"><div><h3>未完业务清册（待核）</h3><p>承接旧单据线索，不增加实物、首收、加工费或签收。无可核原件的记录只能待核，不会转正。</p></div><Button v-if="correct" :disabled="!!scope.pending.value||editing||busy" @click="begin">登记未完清册</Button></div>
  <div class="semi-setup-toolbar"><label>类型<select v-model="filter" aria-label="未完清册类型"><option value="">全部</option><option v-for="(text,key) in labels" :key="key" :value="key">{{text}}</option></select></label><Button variant="outline" @click="load">刷新清册</Button></div>
  <p v-if="error" role="alert" class="fabric-row-error">{{error}}</p>
  <form v-if="draft" class="unfinished-form" @submit.prevent="save">
   <label>承接类型<select v-model="draft.kind" aria-label="承接类型" :disabled="busy||!!frozen" @change="draft.original_id=''"><option v-for="(text,key) in labels" :value="key" :key="key">{{text}}</option></select></label>
   <label>原单号<input v-model.trim="draft.source_no" required aria-label="清册原单号" :disabled="busy||!!frozen"/></label>
   <label>原单行<input v-model.trim="draft.source_line" required aria-label="清册原单行" :disabled="busy||!!frozen"/></label>
   <label>原单业务日<input type="date" v-model="draft.source_date" required aria-label="清册原单日期" :disabled="busy||!!frozen"/></label>
   <label>截止日<input type="date" v-model="draft.cutoff" required aria-label="清册截止日" :disabled="busy||!!frozen"/></label>
   <label>待核数量或金额参考<input v-model.trim="draft.quantity" required inputmode="decimal" aria-label="清册待核数量" :disabled="busy||!!frozen"/></label>
   <label>原清册单位<input v-model.trim="draft.unit" required aria-label="清册原单位" :disabled="busy||!!frozen"/></label>
   <label>关联可查原业务（选填）<select v-model="draft.original_id" aria-label="清册原业务" :disabled="busy||!!frozen"><option value="">未查实，待核</option><option v-for="r in choices" :key="r.id" :value="r.id">{{operationLabels[r.kind]}} · {{semiVoucher(r.data.source_no)||r.business_date}} / {{r.data.source_line||'未登记行号'}} · {{r.data.item_code}} {{r.data.quantity}} {{r.data.unit}}</option></select></label>
   <label class="unfinished-wide">原件依据 / 待核说明<textarea v-model.trim="draft.reason" required aria-label="清册依据" :disabled="busy||!!frozen"/></label>
   <div class="unfinished-wide"><Button type="button" variant="outline" :disabled="busy||!!frozen" @click="cancelEdit">取消</Button> <Button type="submit" :disabled="busy">{{frozen?'用原内容重试':'保存待核清册（不入实物或费用账）'}}</Button></div>
  </form>
  <div v-if="visible.length" class="warehouse-table-scroll"><table class="warehouse-records-table"><thead><tr><th>类型</th><th>原单 / 日期</th><th>截止日</th><th>原单位待核量</th><th>依据 / 状态</th><th>操作</th></tr></thead><tbody>
   <tr v-for="r in visible" :key="r.evidence_id"><td>{{labels[r.kind]}}</td><td>{{r.source_no}} / {{r.source_line}}<small>{{r.source_date}}</small></td><td>{{r.cutoff}}</td><td>{{r.quantity}} {{r.unit}}</td><td>{{r.status==='VOID'?'已作废':r.current_verification==='MISMATCH'?'待核差异':'待核'}}<small>{{r.reason}} {{r.void_reason}}</small><small v-for="(note,index) in r.current_verification_notes" :key="index">{{note}}</small></td><td><RouterLink v-if="r.original_id" :to="link(r)" class="semi-source-link">原业务 ↗</RouterLink><span v-else>原业务待核</span><Button v-if="correct&&r.status==='PENDING_VERIFY'" :disabled="!!scope.pending.value||editing||busy" size="sm" variant="outline" @click="startVoid(r)">作废清册</Button></td></tr>
  </tbody></table></div><p v-else class="semi-setup-empty">暂无符合条件的未完清册。</p>
  <div v-if="voidTarget" class="unfinished-form"><label>作废 {{labels[voidTarget.kind]}} · {{voidTarget.source_no}} / {{voidTarget.source_line}} 的清册（不影响实物）<input v-model.trim="voidReason" aria-label="清册作废原因" :disabled="busy||!!frozenVoid"/></label><Button :disabled="busy||!voidReason" @click="revoke">{{frozenVoid?'用原内容重试':'确认作废'}}</Button><Button variant="outline" :disabled="busy||!!frozenVoid" @click="cancelEdit">取消</Button></div>
 </section>
</template>
<style scoped>
.unfinished-form{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;padding:12px 20px}
.unfinished-form label{display:grid;gap:5px}
.unfinished-form :is(input,select,textarea){min-width:0;border:1px solid var(--border);border-radius:6px;padding:8px;background:var(--card)}
.unfinished-wide{grid-column:1/-1}
@media(max-width:700px){.unfinished-form{grid-template-columns:minmax(0,1fr)}}
</style>
