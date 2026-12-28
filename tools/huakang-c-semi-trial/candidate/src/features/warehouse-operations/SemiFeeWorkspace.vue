<script setup lang="ts">
import { computed,ref,watch,onBeforeUnmount } from 'vue'
import { RouterLink } from 'vue-router'
import { ReceiptText } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import WarehouseDetailDialog from '@/features/warehouse-foundation/WarehouseDetailDialog.vue'
import { semiFeesApi as api,type FeeReport,type FeeLine,type FeeAction,type FeeCommand } from '@/api/semiFees'
import { semiMasterApi,type SemiMasterRecord } from '@/api/semiMaster'
import { getApiErrorMessage } from '@/lib/http'
import { useAuthStore } from '@/stores/auth'
import { useSemiCommandScope,uncertainSemiCommand } from './semiCommandScope'
import { warehouseRequestId } from './requestIdentity'
import { shanghaiToday } from './semiInventorySetup'
const props=defineProps<{mode?:'quotes'|'report';taskId?:string;month?:string;archiveVersion?:string}>()
const auth=useAuthStore()
const scope=useSemiCommandScope<FeeCommand>('semi-fees-pending-huakang-c')
const can=(key:string)=>auth.can?.('semi_operations:'+key,'huakang-c','pmc-warehouse')
const mayRead=computed(()=>can('read')&&(can('master')||can('correct')))
const archiveReadOnly=computed(()=>!!props.archiveVersion||report.value?.archive_status==='ARCHIVED'||report.value?.archive_status==='LEGACY_NO_SNAPSHOT')
const mayMaintain=computed(()=>mayRead.value&&can('master')&&!archiveReadOnly.value)
const mayConfirm=computed(()=>mayRead.value&&can('correct')&&!archiveReadOnly.value)
const expanded=ref(!!props.taskId),report=ref<FeeReport>(),parties=ref<SemiMasterRecord[]>([])
const processor=ref(''),from=ref(''),to=ref(''),error=ref(''),status=ref(''),loading=ref(false),busy=ref(false)
const draft=ref<FeeCommand>(),showEvents=ref(false)
const pending=computed(()=>scope.pending.value?.payload)
const rows=computed(()=>(report.value?.rows??[]).filter(r=>!props.taskId||r.task_id===props.taskId))
const actionNames:Record<FeeAction,string>={QUOTE:'新增生效报价',PRICE:'补核单价',CONFIRM:'确认应付',UNCONFIRM:'撤销确认',DEDUCTION:'登记赔偿扣款',VOID_DEDUCTION:'作废赔偿扣款',FREE_REWORK:'明确免费返修'}
const eventLabels:Record<string,string>={SEMI_FEE_QUOTE:'生效报价',SEMI_FEE_PRICE:'补核单价',SEMI_FEE_CONFIRM:'确认应付',SEMI_FEE_UNCONFIRM:'撤销确认',SEMI_FEE_DEDUCTION:'登记赔偿扣款',SEMI_FEE_VOID_DEDUCTION:'作废赔偿扣款',SEMI_FEE_FREE_REWORK:'明确免费返修'}
const kindLabels:Record<string,string>={NORMAL:'实际点收加工费',REWORK:'返修费用',REVERSAL:'原点收/返修冲销',DEDUCTION:'赔偿扣款',DEDUCTION_REVERSAL:'赔偿作废反向'}
const filters=()=>({processor_id:processor.value,date_from:from.value,date_to:to.value,...(props.month?{month:props.month,archive_version:props.archiveVersion||''}:{}),...(props.taskId?{task_id:props.taskId}:{})})
let epoch=0
async function load(){
 const ticket=++epoch,identity=scope.readTicket()
 if(!mayRead.value||!expanded.value){report.value=undefined;return}
 loading.value=true;error.value='';report.value=undefined
 try{
   const [data,master]=await Promise.all([api.view(filters()),semiMasterApi.catalog()])
   if(ticket!==epoch||!scope.validRead(identity))return
   report.value=data;parties.value=master.records.filter(r=>r.kind==='PARTNER'&&r.partner_type==='EXTERNAL_PROCESSOR'&&r.status==='ACTIVE')
 }catch(e){if(ticket===epoch&&scope.validRead(identity))error.value=getApiErrorMessage(e)}
 finally{if(ticket===epoch)loading.value=false}
}
watch([processor,from,to,()=>props.month,()=>props.archiveVersion,()=>props.taskId],()=>{if(expanded.value)void load()})
watch(scope.identity,()=>{epoch++;draft.value=undefined;busy.value=false;report.value=undefined;parties.value=[];error.value='';status.value='';loading.value=false;processor.value='';from.value='';to.value='';if(mayRead.value&&expanded.value)void load()},{flush:'sync'})
onBeforeUnmount(()=>epoch++)
if(expanded.value&&mayRead.value)void load()
function toggle(){expanded.value=!expanded.value;if(expanded.value)void load();else {epoch++;report.value=undefined;error.value='';status.value=''}}
function start(action:FeeAction,row?:FeeLine){
 if(!report.value||pending.value||busy.value||draft.value)return
 if((['CONFIRM','UNCONFIRM','VOID_DEDUCTION'].includes(action)?!mayConfirm.value:!mayMaintain.value))return
 draft.value={factory_id:'huakang-c',request_id:warehouseRequestId(),expected_revision:report.value.revision,action,
   business_date:shanghaiToday(),target_id:row?.id,task_id:props.taskId||row?.task_id,processor_id:processor.value||'',item_code:'',process_state:'',unit:'',purpose:'',
   source_no:'',amount:'',free:false,reason:''}
}
function resume(){if(pending.value&&!busy.value)draft.value={...pending.value}}
function close(){if(!busy.value)draft.value=undefined}
async function submit(){
 const command=pending.value||draft.value
 if(!command||busy.value)return
 if((['CONFIRM','UNCONFIRM','VOID_DEDUCTION'].includes(command.action)?!mayConfirm.value:!mayMaintain.value))return
 const ticket=scope.start(command.action,{...command});if(!ticket)return
 busy.value=true;error.value='';status.value=''
 try{await api.submit(command);if(scope.valid(ticket)){scope.finish(ticket);draft.value=undefined;status.value='费用凭证已登记，实物数量未改变。';await load()}}
 catch(e){if(scope.valid(ticket)){if(!uncertainSemiCommand(e))scope.finish(ticket);error.value=uncertainSemiCommand(e)?'原请求结果未明，请查当前费用证据并使用同一请求重试。':getApiErrorMessage(e)}}
 finally{if(scope.validRead(ticket)||!scope.pending.value)busy.value=false}
}
async function download(){
 if(!report.value||loading.value)return
 const ticket=scope.readTicket(),version=report.value.revision,query=filters()
 try{const file=await api.download(query,version);if(!scope.validRead(ticket)||report.value?.revision!==version||JSON.stringify(query)!==JSON.stringify(filters()))return
  const url=URL.createObjectURL(file),a=document.createElement('a');a.href=url;a.download='半成品加工费用.xlsx';a.click();setTimeout(()=>URL.revokeObjectURL(url),5000)
 }catch(e){if(scope.validRead(ticket))error.value=getApiErrorMessage(e)}
}
function label(row:FeeLine){
 if(row.kind==='REVERSAL')return row.amount===null?'已冲销反向（原未核价，不计费）':'已冲销反向'
 if(row.kind==='DEDUCTION_REVERSAL')return '已作废反向'
 if(row.reversed)return row.amount===null?'原单已冲销（不计待核）':'原单已冲销 / 作废'
 return row.amount===null?'待核价':row.confirmed?'已确认应付（未付款）':'待确认'
}
const qualityLabels:Record<string,string>={PENDING_INSPECTION:'点收时待检（非合格）',QUALIFIED:'点收时合格',HOLD:'点收时暂停',REJECTED:'点收时不合格'}
function amountText(row:FeeLine){return row.amount??(row.reversed||row.kind==='REVERSAL'?'原未核价，不计费':'待核价')}
function rateText(row:FeeLine){return row.rate??(row.kind==='DEDUCTION'||row.kind==='DEDUCTION_REVERSAL'?'—':row.reversed||row.kind==='REVERSAL'?'原未核价':'待核价')}
const activeDraft=computed(()=>pending.value||draft.value)
</script>
<template>
 <section v-if="mayRead" class="semi-fees">
  <header><div><strong>{{mode==='quotes'?'加工厂报价表':'加工费用与应付核对'}}</strong><p>金额独立于数量账；按实际点收原单位计费，待检不等于合格，确认不代表付款。</p></div><Button variant="outline" :aria-expanded="expanded" @click="toggle">{{expanded?'收起':'查看'+(mode==='quotes'?'报价':'加工费用')}}</Button></header>
  <template v-if="expanded">
   <div class="fee-filters">
     <label>加工方<select v-model="processor"><option value="">全部加工方</option><option v-for="p in parties" :key="p.id" :value="p.id">{{p.code}} · {{p.name}}</option></select></label>
     <template v-if="mode!=='quotes'&&!month"><label>起始日期<input v-model="from" type="date" /></label><label>截止日期<input v-model="to" type="date" /></label></template>
     <div class="fee-actions"><Button variant="outline" :disabled="loading||busy" @click="load">刷新核对</Button><Button v-if="mode!=='quotes'" variant="outline" :disabled="!report||loading||report.archive_status==='LEGACY_NO_SNAPSHOT'" @click="download">导出费用明细</Button><Button v-if="mayMaintain&&mode==='quotes'" :disabled="!report||!!pending||!!draft" @click="start('QUOTE')">新增生效报价</Button><Button v-if="mayMaintain&&mode!=='quotes'" :disabled="!report||!!pending||!!draft" @click="start('DEDUCTION')">赔偿扣款</Button></div>
   </div>
   <p v-if="pending" role="status">原费用请求结果未明：{{actionNames[pending.action]}} · {{pending.business_date}}。不会自动提交。<Button size="sm" variant="outline" :disabled="busy" @click="resume">查看原提交 / 重试</Button></p>
   <p v-if="status" role="status">{{status}}</p><p v-if="error" role="alert" class="fee-error">{{error}}</p><p v-if="loading" role="status">读取费用记录…</p>
   <template v-if="report">
    <p v-if="report.archive_status==='ARCHIVED'" role="status">{{report.archive_current?'当前有效':'历史'}}费用签时原件 · {{report.month}} · {{report.archive_version?.slice(0,8)}}；金额不可修改。</p>
    <p v-else-if="report.archive_status==='LEGACY_NO_SNAPSHOT'" role="alert">旧锁无加工费用签时原件，不能重算冒充。数量原件照常查阅。</p>
    <div v-if="mode!=='quotes'&&report.archive_status!=='LEGACY_NO_SNAPSHOT'" class="fee-summary"><span>加工费净额 <b>{{report.processing_amount??report.known_signed_amount}} 元</b></span><span>赔偿扣款净额 <b>{{report.deduction_amount??'—'}} 元</b></span><span>合计净额 <b>{{report.known_signed_amount}} 元</b></span><span>待核价 <b>{{report.pending_count}} 笔</b></span><span>已确认应付 <b>{{report.confirmed_payable}} 元</b></span></div>
    <div class="fee-table" tabindex="0" role="region" :aria-label="mode==='quotes'?'加工报价':'加工费用明细'">
     <table v-if="mode==='quotes'"><thead><tr><th>加工方 / 生效日</th><th>产品 / 工序</th><th>单位</th><th>人民币单价</th><th>依据</th></tr></thead>
      <tbody><tr v-for="q in report.quotes.filter(q=>!processor||q.processor_id===processor)" :key="q.id"><td>{{q.processor}}<small>{{q.effective_date}}</small></td><td>{{q.item_code}} · {{q.process_state}} · {{q.purpose}}</td><td>{{q.unit}}</td><td class="fee-number">{{q.amount}}<small v-if="q.free">明确免费</small></td><td>{{q.reason}}<small>按实际点收（待检不等于合格）</small></td></tr></tbody>
     </table>
     <table v-else><thead><tr><th>原单 / 业务日</th><th>加工方 / 凭证</th><th>费用项目</th><th>数量</th><th>单价</th><th>金额 CNY</th><th>状态 / 依据</th><th>操作</th></tr></thead><tbody>
      <tr v-for="line in rows" :key="line.id"><td><RouterLink :to="{path:'/modules/pmc-warehouse/semi-finished-warehouse/receipts',query:{factory:'huakang-c',view:'processing',processing_lane:'tasks',record:line.task_id}}">{{line.task_no||'未记录原号'}}</RouterLink><small>{{line.business_date}} · {{line.item_code}}</small></td><td>{{line.processor}}<small>{{line.source_no}} / {{line.source_line}}</small></td><td>{{kindLabels[line.kind]||line.kind}}</td><td class="fee-number">{{line.quantity}} {{line.unit}}</td><td class="fee-number">{{rateText(line)}}<small v-if="line.free">明确免费</small></td><td class="fee-number">{{amountText(line)}}</td><td>{{label(line)}}<small>{{line.pricing_basis||'历史计费依据未记录'}}</small><small v-if="line.quality_status">{{qualityLabels[line.quality_status]||line.quality_status}}</small><small>{{line.price_basis}}</small></td><td class="fee-row-actions"><template v-if="!line.reversed&&line.kind!=='REVERSAL'&&line.kind!=='DEDUCTION_REVERSAL'">
       <Button v-if="mayMaintain&&line.rate===null&&line.kind==='NORMAL'" size="sm" variant="outline" :disabled="!!pending||!!draft" @click="start('PRICE',line)">补核单价</Button>
       <Button v-if="mayMaintain&&line.kind==='REWORK'&&line.amount===null" size="sm" variant="outline" :disabled="!!pending||!!draft" @click="start('FREE_REWORK',line)">明确免费返修</Button><Button v-if="mayConfirm&&!line.confirmed&&line.amount!==null" size="sm" variant="outline" :disabled="!!pending||!!draft" @click="start('CONFIRM',line)">确认应付</Button>
       <Button v-if="mayConfirm&&line.confirmed" size="sm" variant="outline" :disabled="!!pending||!!draft" @click="start('UNCONFIRM',line)">撤销确认</Button>
       <Button v-if="mayConfirm&&line.kind==='DEDUCTION'&&!line.confirmed" size="sm" variant="outline" :disabled="!!pending||!!draft" @click="start('VOID_DEDUCTION',line)">作废</Button>
       </template></td></tr></tbody></table>
     <p v-if="mode==='quotes'?!report.quotes.length:!rows.length" class="fee-empty">暂无匹配费用凭证。无报价的点收不会按零元确认。</p>
    </div>
    <details v-if="report.events.length"><summary>费用操作记录</summary><p v-for="e in report.events" :key="e.id">{{e.business_date}} · {{e.actor_name}} · {{eventLabels[e.kind]||'历史费用操作'}} · {{e.evidence.reason}}</p></details>
   </template>
  </template>
  <WarehouseDetailDialog v-if="draft" :title="actionNames[draft.action]" :icon="ReceiptText" close-label="关闭费用处理" @close="close">
    <form id="semi-fee-command" class="fee-form" @submit.prevent="submit">
      <p>此操作只记录费用，不改变库存，不付款。实际点收不是 QC 合格确认；本轮不设最低费或未定计费政策。</p>
      <fieldset :disabled="!!pending||busy"><label>业务日 / 报价生效日<input v-model="draft.business_date" type="date" required /></label>
       <template v-if="draft.action==='QUOTE'"><label>加工方<select v-model="draft.processor_id" required><option value="">选择加工方</option><option v-for="p in parties" :key="p.id" :value="p.id">{{p.code}} · {{p.name}}</option></select></label><label>产出编码<input v-model="draft.item_code" required /></label><label>产出加工状态<input v-model="draft.process_state" required /></label><label>产出原单位<input v-model="draft.unit" required /></label><label>工序<input v-model="draft.purpose" required /></label></template>
       <template v-if="draft.action==='DEDUCTION'"><label>委外原单<select v-model="draft.task_id" required><option value="">选择原单</option><option v-for="t in report?.tasks.filter(t=>!t.reversed)||[]" :key="t.id" :value="t.id">{{t.source_no}} / {{t.processor}} / {{t.item_code}}</option></select></label><label>独立赔偿凭证号<input v-model="draft.source_no" required /></label></template>
       <template v-if="['QUOTE','PRICE','DEDUCTION','FREE_REWORK'].includes(draft.action)"><label>{{draft.action==='DEDUCTION'?'扣款金额（人民币）':'每产出原单位人民币单价'}}<input v-model="draft.amount" inputmode="decimal" :readonly="draft.action==='FREE_REWORK'" required /></label><label v-if="draft.action!=='DEDUCTION'" class="fee-check"><input v-model="draft.free" type="checkbox" @change="draft.free?draft.amount='0':draft.amount=''" />明确免费（零价）</label></template>
       <p v-if="draft.target_id">原凭证：{{report?.rows.find(r=>r.id===draft?.target_id)?.source_no||'原行待核对'}} · {{report?.rows.find(r=>r.id===draft?.target_id)?.amount??'待核价'}} 元</p>
       <label>依据 / 原因<textarea v-model="draft.reason" required /></label>
      </fieldset><p v-if="error" role="alert" class="fee-error">{{error}}</p>
    </form>
    <template #actions><Button variant="outline" :disabled="busy" @click="close">取消 / 返回核对</Button><Button form="semi-fee-command" type="submit" :disabled="busy||!activeDraft">{{pending?'按原请求重试':actionNames[draft.action]}}</Button></template>
  </WarehouseDetailDialog>
 </section>
</template>
<style scoped>
.semi-fees{margin:12px 24px;border:1px solid var(--border);border-radius:9px;padding:12px;font-size:13px;min-width:0}.semi-fees header,.fee-filters,.fee-summary{display:flex;flex-wrap:wrap;align-items:center;gap:10px;justify-content:space-between}.semi-fees header p,.fee-table small{font-size:12px;color:var(--muted-foreground);display:block;overflow-wrap:anywhere}.fee-filters{justify-content:flex-start;margin:12px 0}.fee-filters label,.fee-form label{display:grid;gap:4px;min-width:0}.fee-filters input,.fee-filters select,.fee-form input,.fee-form select,.fee-form textarea{border:1px solid var(--border);border-radius:5px;padding:7px;min-width:0;background:var(--card)}.fee-actions{display:flex;gap:8px;flex-wrap:wrap;margin-left:auto}.fee-summary{background:var(--muted);border-radius:6px;padding:9px;margin:8px 0;justify-content:flex-start}.fee-summary b{color:var(--primary);font-variant-numeric:tabular-nums}.fee-table{overflow:auto;max-width:100%}.fee-table table{border-collapse:collapse;width:100%;min-width:700px}.fee-table th,.fee-table td{padding:8px;border-bottom:1px solid var(--border);vertical-align:top;text-align:left}.fee-table th{background:var(--muted);white-space:nowrap}.fee-table a{color:var(--primary);text-decoration:underline;overflow-wrap:anywhere}.fee-table .fee-number{text-align:right;white-space:nowrap}.fee-row-actions{white-space:nowrap}.fee-form fieldset{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;border:0;margin:12px 0}.fee-form textarea{min-height:70px}.fee-form .fee-check{display:flex;align-items:center}.fee-error{color:var(--destructive);overflow-wrap:anywhere}.fee-empty{padding:12px;color:var(--muted-foreground)}.semi-fees details{padding:8px;color:var(--muted-foreground)}@media(max-width:760px){.semi-fees{margin:12px}.fee-filters label{flex:1 1 130px}.fee-actions{margin-left:0}.fee-form fieldset{grid-template-columns:1fr}}
</style>
