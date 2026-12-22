<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Truck } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import WarehouseDetailDialog from '@/features/warehouse-foundation/WarehouseDetailDialog.vue'
import { warehouseOperationsApi as api, type WarehouseDocument, type WarehouseDocumentInput, type WarehouseOperationsWorkspace } from '@/api/warehouseOperations'
import { getApiErrorMessage } from '@/lib/http'
import { warehouseRequestId } from './requestIdentity'
import { shanghaiToday } from './semiInventorySetup'
import { remaining } from './operations'
import { semiVoucher } from './semiPresentation'
import { useSemiCommandScope, uncertainSemiCommand } from './semiCommandScope'
const props=defineProps<{workspace:WarehouseOperationsWorkspace;visibleTaskIds?:string[]}>()
const emit=defineEmits<{saved:[]}>()
const tasks=computed(()=>props.workspace.documents.filter(r=>r.kind==='TASK'&&!r.reversed&&r.data.task_origin==='EXTERNAL'))
const displayedTasks=computed(()=>props.visibleTaskIds?tasks.value.filter(t=>props.visibleTaskIds!.includes(t.id)):tasks.value)
const arrivals=(task:WarehouseDocument)=>props.workspace.documents.filter(r=>r.kind==='PROCESS_ARRIVAL'&&!r.reversed&&r.data.task_id===task.id)
const sends=(task:WarehouseDocument)=>props.workspace.documents.filter(r=>r.kind==='PROCESS_SEND'&&!r.reversed&&r.data.task_id===task.id)
const scope=useSemiCommandScope<WarehouseDocumentInput>('semi-outside-pending-huakang-c')
const canOperate=computed(()=>props.workspace.permissions.operate&&scope.ready.value)
const mode=ref<'arrival'|'point'>(),task=ref<WarehouseDocument>(),arrival=ref<WarehouseDocument>()
const date=ref(shanghaiToday()),paper=ref(''),line=ref(''),qty=ref(''),location=ref(''),lot=ref('')
const allocations=ref<{send_id:string;consumed_quantity:string;output_quantity:string}[]>([])
const busy=ref(false),error=ref(''),frozen=ref<WarehouseDocumentInput>()
const reviewing=ref(false),reviewResult=ref(''),showPendingSummary=ref(false)
function restore(){
 const saved=scope.pending.value
 if(!saved||reviewing.value||busy.value)return
 showPendingSummary.value=true
 if(!canOperate.value)return
 const p=saved.payload,t=tasks.value.find(row=>row.id===p.task_id)
 if(!t||t.closed||(p.kind==='PROCESS_RETURN'&&!arrivals(t).some(row=>row.id===p.arrival_id))){error.value='原任务或到厂记录已变化，先核对原请求，不可直接重发。';return}
 task.value=t;mode.value=p.kind==='PROCESS_ARRIVAL'?'arrival':'point'
 arrival.value=arrivals(t).find(row=>row.id===p.arrival_id)
 date.value=p.business_date;paper.value=p.source_no;line.value=p.source_line;qty.value=p.quantity;location.value=p.location_id||'';lot.value=p.lot||''
 allocations.value=(p.processing_allocations||[]).map(row=>({...row}));frozen.value=p
 error.value='原提交结果未明，请核对原单或用原内容重试。'
}
watch([scope.identity,canOperate],()=>{busy.value=false;mode.value=undefined;task.value=undefined;arrival.value=undefined;frozen.value=undefined;error.value='';restore()},{immediate:true})
watch(()=>props.workspace.revision,()=>{if(!mode.value)restore()})
function begin(t:WarehouseDocument,a?:WarehouseDocument) {
  if(!canOperate.value||busy.value||reviewing.value||frozen.value||scope.pending.value)return
  reviewResult.value='';showPendingSummary.value=false
  task.value=t;arrival.value=a;mode.value=a?'point':'arrival';date.value=shanghaiToday();paper.value='';line.value='';qty.value='';location.value='';lot.value='';error.value=''
  allocations.value=sends(t).map(row=>({send_id:row.id,consumed_quantity:'',output_quantity:''}))
}
function close(){if(!busy.value&&!reviewing.value){mode.value=undefined;task.value=undefined}}
function sendRow(id:string){return props.workspace.documents.find(r=>r.id===id)}
async function readCurrent(){
 const saved=scope.pending.value;if(!saved||reviewing.value||busy.value)return
 const ticket=scope.readTicket();reviewing.value=true;reviewResult.value=''
 try{
  const current=await api.workspace('semi')
  if(!scope.validRead(ticket)||scope.pending.value?.payload.request_id!==saved.payload.request_id)return
  const same=current.documents.find(r=>r.data.request_id===saved.payload.request_id)
  const original=current.documents.find(r=>r.id===saved.payload.task_id)
  reviewResult.value=same?'已查到原请求对应业务凭证：'+(semiVoucher(same.data.source_no)||same.business_date):'当前账未查到该请求对应凭证（不代表确认未执行）。'
  if(!original||original.reversed||original.closed)reviewResult.value+=' 原任务已变化，不能直接重办。'
  if(saved.payload.arrival_id&&!current.documents.some(r=>r.id===saved.payload.arrival_id&&!r.reversed))reviewResult.value+=' 原到厂凭证已变化。'
 }catch(e){if(scope.validRead(ticket))reviewResult.value=getApiErrorMessage(e)}finally{if(scope.validRead(ticket))reviewing.value=false}
}
async function resolveCurrent(){
 const saved=scope.pending.value
 if(!saved||reviewing.value||busy.value||!window.confirm('确认核对原请求？若已执行保留原凭证；若未执行则封存该请求号，阻止迟到写入，不新增收发。'))return
 const ticket=scope.start(saved.action,saved.payload);if(!ticket)return
 reviewing.value=true
 try{
  const result=await api.recover('semi',saved.payload)
  if(scope.valid(ticket)){scope.finish(ticket);reviewResult.value=result.state==='committed'?'原请求已经办理，未重复记账。':'原请求确认未执行且已封存，不会迟到记账。';frozen.value=undefined;showPendingSummary.value=false;mode.value=undefined;task.value=undefined;emit('saved')}
 }catch(e){if(scope.valid(ticket))reviewResult.value=getApiErrorMessage(e)}
 finally{if(scope.validRead(ticket)||!scope.pending.value)reviewing.value=false}
}
watch(scope.identity,()=>{reviewing.value=false;reviewResult.value='';showPendingSummary.value=false})
async function submit(){
 if(!task.value||!mode.value||busy.value||reviewing.value||!canOperate.value)return
 const t=task.value,loc=(props.workspace.locations || []).find(row=>row.id===location.value)
 const used=allocations.value.filter(row=>row.consumed_quantity!==''||row.output_quantity!=='').map(row=>({...row,consumed_quantity:row.consumed_quantity||'0',output_quantity:row.output_quantity||'0'}))
 const payload:WarehouseDocumentInput=frozen.value??{factory_id:'huakang-c',request_id:warehouseRequestId(),expected_revision:props.workspace.revision,
  kind:mode.value==='arrival'?'PROCESS_ARRIVAL':'PROCESS_RETURN',source_system:'MANUAL',source_no:paper.value.trim(),source_line:line.value.trim(),source_version:'',
  business_date:date.value,item_code:t.data.item_code,item_name:t.data.item_name,unit:t.data.unit,process_state:t.data.process_state,material_category:'FABRIC',
  location:loc?.label||'',location_id:loc?.id||'',lot:lot.value,roll_no:'',quantity:qty.value,consumed_quantity:'',counterparty:t.data.counterparty,
  production_no:'',purpose:t.data.purpose,due_date:null,batch_id:'',original_id:mode.value==='point'?(used[0]?.send_id||''):'',task_id:t.id,
  quality_status:'PENDING_INSPECTION',responsible_person:'',reason:'沿外发原单实际登记',allocations:[],
  ...(mode.value==='point'?{arrival_id:arrival.value?.id,processing_allocations:used}:{})}
 const ticket=scope.start(mode.value,payload);if(!ticket)return
 busy.value=true;error.value=''
 try{await api.post('semi',payload);if(scope.valid(ticket)){scope.finish(ticket);reviewResult.value=frozen.value?'原请求已经办理，未重复记账。':'';frozen.value=undefined;showPendingSummary.value=false;mode.value=undefined;emit('saved')}}
 catch(e){if(scope.valid(ticket)){frozen.value=uncertainSemiCommand(e)?payload:undefined;if(!frozen.value)scope.finish(ticket);error.value=frozen.value?'结果未明，请用原内容重试。':getApiErrorMessage(e)}}
 finally{if(scope.valid(ticket)||!scope.pending.value)busy.value=false}
}
</script>
<template>
 <section v-if="displayedTasks.length||scope.pending.value||reviewResult" class="semi-outside-desk" aria-label="外发原单与到厂点收">
  <div class="warehouse-table-heading"><div><h3>外发原单与到厂点收</h3><p>送达只记录待点收，实际点收才入库；原投入按每笔发出核销。</p></div></div>
  <div v-if="scope.pending.value||reviewResult" class="outside-recovery" role="status">
  <p v-if="scope.pending.value">原外发请求结果未明：{{scope.pending.value.payload.source_no}} / {{scope.pending.value.payload.source_line}}。不自动重发。</p><p v-if="reviewResult">{{reviewResult}}</p>
  <Button v-if="scope.pending.value" variant="outline" size="sm" :disabled="reviewing||busy" @click="readCurrent">只读核对原请求与当前账</Button>
  <Button v-if="scope.pending.value" variant="outline" size="sm" :disabled="reviewing||busy" @click="resolveCurrent">确认核对并安全结束原请求</Button>
  <Button v-if="scope.pending.value&&!mode" variant="outline" size="sm" :disabled="reviewing||busy" @click="restore">查看原提交内容</Button>
  <div v-if="scope.pending.value&&showPendingSummary" class="outside-recovery-summary"><strong>原提交内容（只读）</strong><p>{{scope.pending.value.payload.kind==='PROCESS_ARRIVAL'?'登记到厂':'实际点收'}} · {{scope.pending.value.payload.source_no}} / {{scope.pending.value.payload.source_line}} · {{scope.pending.value.payload.business_date}}</p><p>{{scope.pending.value.payload.item_code}} · {{scope.pending.value.payload.quantity}} {{scope.pending.value.payload.unit}}</p><p v-for="(line,i) in scope.pending.value.payload.processing_allocations" :key="line.send_id">原发 {{i+1}}：{{semiVoucher(sendRow(line.send_id)?.data.source_no)||'当前原发待核'}} / {{sendRow(line.send_id)?.data.source_line||'—'}} · 核销 {{line.consumed_quantity}} {{sendRow(line.send_id)?.data.unit||''}} · 产出 {{line.output_quantity}} {{scope.pending.value.payload.unit}}</p></div>
 </div>
 <article v-for="t in displayedTasks" :key="t.id" class="outside-task">
   <div><strong>{{ semiVoucher(t.data.source_no) }} / {{ t.data.source_line }} · {{ t.data.source_version }}</strong><small>{{ t.data.processor_snapshot?.code }} · {{ t.data.counterparty }} · 放产 {{t.data.production_no}} · {{t.data.purpose}}</small><p>计划产出 {{t.data.item_code}} {{t.data.quantity}} {{t.data.unit}} · 已点 {{t.received_quantity||'0'}} {{t.data.unit}} · 应回 {{t.data.due_date}}</p>
   <small v-for="raw in t.data.planned_inputs" :key="[raw.item_code,raw.process_state,raw.unit].join('/')">投入 {{raw.item_code}} · {{raw.process_state}} · {{raw.quantity}} {{raw.unit}}</small></div>
   <Button v-if="canOperate&&!t.closed&&sends(t).length" :disabled="!!scope.pending.value||Number(t.data.quantity)<=arrivals(t).reduce((sum,row)=>sum+Number(row.data.quantity),0)" size="sm" @click="begin(t)">登记到厂</Button>
   <div v-for="a in arrivals(t)" :key="a.id" class="outside-arrival"><span>{{semiVoucher(a.data.source_no)}} / {{a.data.source_line}} · 到厂 {{a.data.quantity}} {{a.data.unit}} · 待点收 {{remaining(a.data.quantity,a.received_quantity)}} {{a.data.unit}}</span><Button v-if="canOperate&&!t.closed&&Number(remaining(a.data.quantity,a.received_quantity))>0" :disabled="!!scope.pending.value" size="sm" @click="begin(t,a)">实际点收</Button></div>
  </article>
 </section>
 <WarehouseDetailDialog v-if="mode&&task" :title="mode==='arrival'?'登记外发到厂':'外发实际点收'" :description="task.data.source_no+' · '+task.data.item_code+' '+task.data.unit"  :icon="Truck" close-label="关闭外发操作" @close="close">
  <form id="semi-outside-command" class="outside-form" @submit.prevent="submit">
   <p v-if="arrival" class="outside-alloc">原到厂 {{semiVoucher(arrival.data.source_no)}} / {{arrival.data.source_line}} · 待点收 {{remaining(arrival.data.quantity,arrival.received_quantity)}} {{task.data.unit}}</p>
   <label>业务日期<input v-model="date" type="date" required :disabled="busy||!!frozen" aria-label="外发业务日期"/></label>
   <label>本次凭证号<input v-model.trim="paper" required :disabled="busy||!!frozen" aria-label="外发本次凭证号"/></label>
   <label>凭证行号<input v-model.trim="line" required :disabled="busy||!!frozen" aria-label="外发凭证行号"/></label>
   <label>{{mode==='arrival'?'到厂数量':'实际点收量'}}（{{task.data.unit}}）<input v-model.trim="qty" required inputmode="decimal" :disabled="busy||!!frozen" aria-label="外发本次数量"/></label>
   <template v-if="mode==='point'">
    <label>入库仓位<select v-model="location" required :disabled="busy||!!frozen" aria-label="外发入库仓位"><option value="">请选择</option><option v-for="place in (workspace.locations || []).filter(p=>p.status==='ACTIVE')" :key="place.id" :value="place.id">{{place.label}}</option></select></label>
    <label>批号（选填）<input v-model.trim="lot" :disabled="busy||!!frozen"/></label>
    <div class="outside-alloc" v-for="(row,index) in allocations" :key="row.send_id"><strong>{{semiVoucher(sendRow(row.send_id)?.data.source_no) || '原发出单'}} / {{sendRow(row.send_id)?.data.source_line||'未登记行号'}} · {{sendRow(row.send_id)?.business_date}} · 登记序 {{sendRow(row.send_id)?.sequence}} · {{sendRow(row.send_id)?.data.item_code}} · {{sendRow(row.send_id)?.data.unit}}</strong><small>待核销 {{sendRow(row.send_id)?.input_pending_quantity||'0'}} {{sendRow(row.send_id)?.data.unit}}</small>
     <label>原投入核销<input v-model.trim="row.consumed_quantity" inputmode="decimal" :aria-label="'原发核销量'+(index+1)" :disabled="busy||!!frozen"/></label>
     <label>本次产出分配（{{task.data.unit}}）<input v-model.trim="row.output_quantity" inputmode="decimal" :aria-label="'原发产出分配'+(index+1)" :disabled="busy||!!frozen"/></label>
    </div>
   </template>
   <p v-if="error" role="alert" class="fabric-row-error">{{error}}</p>
   <div v-if="frozen" class="outside-alloc"><p v-if="reviewResult">{{reviewResult}}</p><Button type="button" variant="outline" :disabled="reviewing||busy" @click="readCurrent">只读核对原请求与当前账</Button><Button type="button" variant="outline" :disabled="reviewing||busy" @click="resolveCurrent">确认核对并安全结束原请求</Button><Button type="button" variant="outline" :disabled="busy||reviewing" @click="close">返回原单列表（保留原请求）</Button></div>
  </form>
  <template #actions><Button type="submit" form="semi-outside-command" :disabled="busy||reviewing">{{frozen?'用原内容重试':mode==='arrival'?'确认到厂（不入库）':'确认实际点收（一次入库）'}}</Button></template>
 </WarehouseDetailDialog>
</template>
<style scoped>
.semi-outside-desk{margin:12px 20px;border:1px solid var(--border);border-radius:12px}
.outside-task{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:8px;padding:12px;border-top:1px solid var(--border)}
.outside-recovery{padding:12px;display:flex;gap:8px;flex-wrap:wrap}.outside-recovery p{width:100%}.outside-task small,.outside-alloc small{display:block;color:var(--muted-foreground)}
.outside-arrival{grid-column:1/-1;display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;border-top:1px dashed var(--border);padding-top:8px}
.outside-form,.outside-alloc{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
.outside-form label{display:grid;gap:4px}
.outside-form input,.outside-form select{border:1px solid var(--border);border-radius:6px;min-width:0;min-height:40px;padding:7px}
.outside-alloc{grid-column:1/-1;border:1px solid var(--border);padding:10px;border-radius:8px}
.outside-alloc strong,.outside-alloc small{grid-column:1/-1}
@media(max-width:650px){.outside-form,.outside-alloc,.outside-task{grid-template-columns:minmax(0,1fr)}}
</style>
