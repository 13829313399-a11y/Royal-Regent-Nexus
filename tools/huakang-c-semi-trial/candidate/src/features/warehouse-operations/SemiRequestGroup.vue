<script setup lang="ts">
import { computed,ref,watch } from 'vue'
import { PackageCheck } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import WarehouseDetailDialog from '@/features/warehouse-foundation/WarehouseDetailDialog.vue'
import { warehouseOperationsApi as api,type WarehouseOperationsWorkspace,type WarehouseBulkIssue,type WarehouseDocument } from '@/api/warehouseOperations'
import { remaining,hasUnissuedRemainder } from './operations'
import { semiVoucher,semiMatches,semiDocumentSearch } from './semiPresentation'
import { shanghaiToday } from './semiInventorySetup'
import { warehouseRequestId } from './requestIdentity'
import { getApiErrorMessage } from '@/lib/http'
import { useSemiCommandScope,uncertainSemiCommand } from './semiCommandScope'
const props=defineProps<{workspace:WarehouseOperationsWorkspace;search:string}>()
const emit=defineEmits<{saved:[]}>()
const scope=useSemiCommandScope<WarehouseBulkIssue>('semi-request-group-huakang-c')
const requests=computed(()=>props.workspace.documents.filter(r=>r.kind==='REQUEST'&&hasUnissuedRemainder(r)&&!!r.data.production_no))
const groups=computed(()=>[...new Set(requests.value.map(r=>r.data.production_no))].map(no=>({no,rows:requests.value.filter(r=>r.data.production_no===no)})).filter(g=>g.rows.length>1&&g.rows.some(r=>semiMatches(semiDocumentSearch(r),props.search))))
const order=ref(''),open=ref(false),date=ref(shanghaiToday()),reason=ref(''),error=ref(''),busy=ref(false)
const lines=ref<{original_id:string;batch_id:string;quantity:string;counterparty:string}[]>([])
const pending=computed(()=>scope.pending.value?.payload)
const mayOperate=computed(()=>props.workspace.permissions.operate&&scope.ready.value)
const req=(id:string)=>props.workspace.documents.find(r=>r.id===id)
function choices(row?:WarehouseDocument){return row?props.workspace.stock.filter(b=>Number(b.available_quantity)>0&&b.item_code===row.data.item_code&&b.unit===row.data.unit&&b.process_state===row.data.process_state&&(b.production_no||'')===(row.data.production_no||'')):[]}
function begin(no:string){if(!mayOperate.value||busy.value||pending.value)return;order.value=no;lines.value=requests.value.filter(r=>r.data.production_no===no).map(r=>({original_id:r.id,batch_id:'',quantity:'',counterparty:r.data.counterparty}));date.value=shanghaiToday();reason.value='';error.value='';open.value=true}
function resume(){if(!pending.value)return;const p=pending.value;date.value=p.business_date;reason.value=p.reason;lines.value=p.items.map(i=>({original_id:i.original_id||'',batch_id:i.batch_id,quantity:i.quantity,counterparty:i.counterparty}));order.value=req(lines.value[0]?.original_id||'')?.data.production_no||'原申请待核';open.value=true}
function close(){if(!busy.value)open.value=false}
watch(scope.identity,()=>{lines.value=[];open.value=false;busy.value=false;error.value='';order.value=''})
async function save(){
 if(!mayOperate.value||busy.value)return
 const filled=lines.value.filter(l=>l.batch_id||l.quantity)
 if(!pending.value&&(filled.length<2||filled.some(l=>!l.batch_id||!(Number(l.quantity)>0)))){error.value='配套至少选择两行并填写合规批次和实际数量。单行请从原申请办理。';return}
 const p=pending.value??{factory_id:'huakang-c' as const,request_id:warehouseRequestId(),expected_revision:props.workspace.revision,business_date:date.value,reason:reason.value,counterparty:filled[0]?.counterparty||'',items:filled}
 const ticket=scope.start('group',p);if(!ticket)return
 busy.value=true;error.value=''
 try{await api.bulkIssue('semi',p);if(scope.valid(ticket)){scope.finish(ticket);open.value=false;emit('saved')}}
 catch(e){if(scope.valid(ticket)){if(!uncertainSemiCommand(e))scope.finish(ticket);error.value=uncertainSemiCommand(e)?'原配套发料结果未明，只能按原请求核对重试。':getApiErrorMessage(e)}}
 finally{if(scope.validRead(ticket)||!scope.pending.value)busy.value=false}
}
</script>
<template>
 <div v-if="(mayOperate&&groups.length)||pending" class="semi-request-group">
  <label v-if="groups.length">同生产单配套<select v-model="order"><option value="">请选择生产单</option><option v-for="g in groups" :key="g.no" :value="g.no">{{g.no}}（{{g.rows.length}} 笔待发）</option></select></label>
  <Button v-if="mayOperate&&groups.length" variant="outline" :disabled="!order||!!pending||open" @click="begin(order)">同单配套发料</Button>
  <p v-if="pending" role="status">原配套请求结果未明，不能新建或自动重发。<Button variant="outline" size="sm" @click="resume">查看原请求 / 重试</Button></p>
  <WarehouseDetailDialog v-if="open" :title="'同单配套发料 · '+order" :icon="PackageCheck" close-label="关闭配套发料" wide @close="close">
   <form id="semi-request-group" @submit.prevent="save">
    <p>每行沿原申请核对待发，仅选择归属同一生产单的库存；归属未明或跨单批次不可默认借用。任一行被拒，整批不入账。</p>
    <fieldset :disabled="busy||!!pending"><label>实际业务日期<input type="date" v-model="date" required /></label>
     <div v-for="(line,i) in lines" :key="line.original_id" class="semi-group-line">
      <div><strong>{{semiVoucher(req(line.original_id)?.data.source_no)||'原申请待核'}} / {{req(line.original_id)?.data.source_line}}</strong><small>{{req(line.original_id)?.data.item_code}} · {{req(line.original_id)?.data.item_name}} · {{req(line.original_id)?.data.process_state}} · {{line.counterparty}}</small><small v-if="req(line.original_id)">待发 {{remaining(req(line.original_id)!.data.quantity,req(line.original_id)!.issued_quantity)}} {{req(line.original_id)?.data.unit}}</small></div>
      <label>合规库存<select v-model="line.batch_id" :aria-label="'配套批次'+(i+1)"><option value="">不办理本行</option><option v-for="b in choices(req(line.original_id))" :key="b.id" :value="b.id">{{b.production_no||'生产单归属未明'}} / {{b.location_label||b.location}} / {{b.lot}} / {{semiVoucher(b.source_no)}} / 可发{{b.available_quantity}} {{b.unit}}</option></select><small v-if="!choices(req(line.original_id)).length">暂无合规可发批次</small></label>
      <label>实际发出<input v-model="line.quantity" inputmode="decimal" :aria-label="'配套实发'+(i+1)" /></label>
     </div>
     <label>备注<input v-model="reason" /></label>
    </fieldset>
    <p v-if="error" role="alert">{{error}}</p>
   </form>
   <template #actions><Button variant="outline" @click="close" :disabled="busy">返回核对</Button><Button form="semi-request-group" type="submit" :disabled="busy||!mayOperate">{{pending?'按原请求重试':'确认配套实发'}}</Button></template>
  </WarehouseDetailDialog>
 </div>
</template>
<style scoped>
.semi-request-group{display:flex;gap:8px;align-items:center;flex-wrap:wrap;padding:8px 24px;font-size:13px}.semi-request-group label{display:flex;gap:8px;align-items:center}select,input{min-width:0;max-width:100%;border:1px solid var(--border);border-radius:5px;padding:7px;background:var(--card)}.semi-group-line{display:grid;grid-template-columns:minmax(150px,1fr) minmax(130px,1fr) minmax(70px,110px);gap:10px;border-bottom:1px solid var(--border);padding:10px 0}.semi-group-line label{display:grid;gap:4px}.semi-group-line small{display:block;color:var(--muted-foreground);overflow-wrap:anywhere}fieldset{padding:8px 0;border:0}@media(max-width:760px){.semi-request-group{padding-inline:16px}.semi-group-line{grid-template-columns:1fr}}
</style>
