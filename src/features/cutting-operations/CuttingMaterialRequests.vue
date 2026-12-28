<script setup lang="ts">
import { computed, inject, nextTick, onBeforeUnmount, ref, useId, watch } from 'vue'
import { onBeforeRouteLeave, routeLocationKey } from 'vue-router'
import SectionPanel from '@/components/common/SectionPanel.vue'
import StatusPill from '@/components/common/StatusPill.vue'
import { Button } from '@/components/ui/button'
import { errorMessage, type BomData } from './api'
import type { CuttingOrder } from './ordersApi'
import { ordersApi } from './ordersApi'
import { materialApi, type MaterialLedger, type MaterialCommand, type MaterialAction, type WarehouseMaterial } from './materialsApi'
import { operationLabels, remaining, sumQuantities } from '@/features/warehouse-operations/operations'
import type { WarehouseOperationKind } from '@/api/warehouseOperations'
import { displayQuantity, multiplyQuantity, subtractQuantities } from './quantityMath'
import { fabricRecord, fabricRollStock, requestExtra, requestRemainder } from '@/features/warehouse-operations/fabricRollIssue'
const props = defineProps<{ order: CuttingOrder; permissions: string[]; blocked?: boolean }>()
const emit = defineEmits<{ refreshed: [order: CuttingOrder]; editing:[value:boolean]; back:[]; changed:[] }>()
const instanceId = useId()
const route = inject(routeLocationKey, undefined)
const focusRoot = ref<HTMLElement>()
const focusId = computed(() => route?.query.focus_kind === 'warehouse' && typeof route.query.focus_id === 'string'
  ? route.query.focus_id : '')
const fieldId = (name: string) => `cutting-material-${instanceId}-${name}`
const refreshedOrder = ref<CuttingOrder>()
const currentOrder = computed(() => refreshedOrder.value ?? props.order)
const productionDispatchId = (order: CuttingOrder) => order.current?.data.dispatch_id ?? order.dispatch_id
const refreshComparison = ref(''), refreshConfirmed = ref(true)
const ledger=ref<MaterialLedger>(), loading=ref(false), saving=ref(false), error=ref(''), notice=ref(''), needsLogin=ref(false)
watch([ledger, focusId, focusRoot], async () => {
  if (!ledger.value || !focusId.value || !focusRoot.value) return
  await nextTick()
  const row = [...(focusRoot.value?.querySelectorAll<HTMLElement>('[data-cutting-warehouse]') ?? [])]
    .find(node => node.dataset.cuttingWarehouse === focusId.value)
  row?.scrollIntoView?.({ block: 'center' })
}, { flush: 'post' })
const uncertain=ref(false)
const mode=ref<MaterialAction>(), draft=ref<MaterialCommand>(), baseline=ref(''), pending=ref<{id:string;action:MaterialAction;body:MaterialCommand}>()
const query=ref(''), materials=ref<WarehouseMaterial[]>([]), materialId=ref(''), materialPage=ref(1), materialTotal=ref(0), searching=ref(false)
let alive=true, generation=0, searchGeneration=0
const plan=computed(()=>currentOrder.value.current?.data.planning?.published)
const bom=computed(()=>currentOrder.value.current?.data.bom?.data as BomData|undefined)
const quantityUnit=computed(()=>{
  if(mode.value==='request')return bom.value?.requirements[draft.value?.row??0]?.unit??''
  if(mode.value==='receive')return ledger.value?.requests.find(r=>r.issues.some(i=>i.id===draft.value?.original_id))?.unit??''
  return ''
})
const detailPanel=ref<InstanceType<typeof SectionPanel>>()
const receiptLayer=ref<HTMLElement>()
const receiptQuantity=ref<HTMLInputElement>()
const deliveries=computed(()=> (ledger.value?.requests ?? []).flatMap(request=>
  request.issues.filter(issue=>!issue.reversed).map(issue=>({
    request, issue, left:displayQuantity(remaining(issue.quantity,issue.received_quantity))
  }))
))
const awaiting=computed(()=>deliveries.value.filter(row=>Number(row.left)>0))
function summarize(rows:Array<{request:{unit:string};left:string}>){
  const units=new Map<string,string[]>()
  for(const {request,left} of rows){
    const values=units.get(request.unit)??[]
    values.push(left)
    units.set(request.unit,values)
  }
  return Array.from(units,([unit,values])=>sumQuantities(values)+' '+unit).join(' · ')
}
const waitingTotal=computed(()=>summarize(awaiting.value))
const selectedIssues=ref<string[]>([])
const selectedRows=computed(()=>awaiting.value.filter(row=>selectedIssues.value.includes(row.issue.id)))
const allSelected=computed(()=>!!awaiting.value.length&&selectedRows.value.length===awaiting.value.length)
function toggleAll(){
  selectedIssues.value=allSelected.value?[]:awaiting.value.map(row=>row.issue.id)
}
const batchRows=computed(()=>{
  const available=new Map(awaiting.value.map(row=>[row.issue.id,row]))
  return (draft.value?.lines??[]).map(line=>{
    const row=available.get(line.original_id)
    const value=line.quantity
    let problem=''
    if(!row?.request.unit)problem='已不可签收，请取消后重选'
    else if(!validQuantity(value))problem='请输入正数，最多 6 位小数'
    else if(exceeds(value,row.left))problem='超过待签收量'
    else if(draft.value!.business_date<row.issue.date)problem='日期早于出库日'
    return {line,row,problem}
  })
})
const batchInvalid=computed(()=>batchRows.value.some(item=>item.problem))
const batchTotal=computed(()=>batchInvalid.value?'请核对标红行':summarize(batchRows.value.map(({row,line})=>({
  request:row!.request,left:line.quantity
}))))
function validQuantity(value:string){
  const match=/^(\d+)(?:\.(\d{1,6}))?$/.exec(value)
  return !!match&&/[1-9]/.test(value)&&match[1]!.replace(/^0+/,'').length<=12
}
function exceeds(value:string,left:string){
  const rest=subtractQuantities(left,value.replace(/^0+(?=\d)/,''))
  return rest===undefined||rest.startsWith('-')
}
const currentReceipt=computed(()=>mode.value==='receive'
  ?awaiting.value.find(row=>row.issue.id===draft.value?.original_id):undefined)

function focusDetails(){
  const heading=detailPanel.value?.focusTitle({preventScroll:true})
  heading?.scrollIntoView?.({block:'start',inline:'nearest'})
}
let receiptTrigger:HTMLElement|undefined
function receive(id:string|null,event:MouseEvent){
  if(!can('material_receive')||props.blocked||loading.value||saving.value||pending.value)return
  const row=awaiting.value.find(r=>r.issue.id===id)
  if(id===null?(!selectedRows.value.length||selectedRows.value.length>300):!row)return
  if(!begin('receive',id??'')||!draft.value)return
  receiptTrigger=event.currentTarget as HTMLElement
  if(row)draft.value.quantity=row.left
  else{
    delete draft.value.original_id
    delete draft.value.quantity
    draft.value.lines=selectedRows.value.map(({issue,left})=>({original_id:issue.id,quantity:left}))
  }
  baseline.value=JSON.stringify([draft.value,materialId.value])
  void nextTick(()=>{
    if(!alive||mode.value!=='receive')return
    const modal=receiptLayer.value as HTMLDialogElement
    if(!modal.open)modal.showModal?.()
    const first=receiptQuantity.value??modal.querySelector<HTMLInputElement>('input[inputmode="decimal"]')
    first?.focus({preventScroll:true})
    first?.select()
  })
}
watch(mode,(action,previous)=>{
  if(previous!=='receive'||action==='receive')return
  const modal=receiptLayer.value as HTMLDialogElement|undefined
  if(modal?.open)modal.close()
  const back=receiptTrigger
  receiptTrigger=undefined
  void nextTick(()=>{
    if(!alive||loading.value||saving.value||mode.value)return
    if(back?.isConnected)back.focus({preventScroll:true})
    else focusDetails()
  })
},{flush:'sync'})
const selectedMaterial=computed(()=>materials.value.find(m=>m.id===materialId.value))
const unitMismatch=computed(()=>mode.value==='request'&&selectedMaterial.value&&quantityUnit.value&&selectedMaterial.value.unit!==quantityUnit.value
  ?`仓库物料单位为“${selectedMaterial.value.unit}”，与 BOM 单位“${quantityUnit.value}”不一致。请重新选择同单位物料；不会自动换算或修改仓库库存单位。`:'')
watch(()=>[mode.value,quantityUnit.value] as const,([action,unit],[previousAction,previousUnit])=>{
  if(action==='request'&&previousAction==='request'&&unit!==previousUnit&&draft.value?.quantity){
    draft.value.quantity=''
    notice.value=`BOM 单位已由“${previousUnit||'未提供'}”更新为“${unit||'未提供'}”，原数量已清空，请按新单位重新填写。`
  }
})
const can=(permission:string)=>props.permissions.includes(permission)
const canRequest=computed(()=>can('material_request')&&!!plan.value&&!currentOrder.value.needs_receipt&&currentOrder.value.snapshot.status==='active'&&!currentOrder.value.planning_summary?.published_stale)
const dirty=computed(()=>!!draft.value&&JSON.stringify([draft.value,materialId.value])!==baseline.value)
watch(()=>!!draft.value||!!pending.value||saving.value,value=>emit('editing',value))
function canLeave(){ if(saving.value||pending.value){error.value='领料操作结果未确认，请重试或核对原操作。';return false} return !dirty.value||window.confirm('领料表单尚未保存，确定放弃本次填写？') }
function discard(){if(!canLeave())return false;draft.value=undefined;mode.value=undefined;searchGeneration++;searching.value=false;return true}
defineExpose({canLeave,discard,focusDetails})
onBeforeRouteLeave(canLeave)
function beforeUnload(e:BeforeUnloadEvent){if(dirty.value||pending.value||saving.value){e.preventDefault();e.returnValue=''}}
window.addEventListener('beforeunload',beforeUnload)
onBeforeUnmount(()=>{alive=false;generation++;searchGeneration++;window.removeEventListener('beforeunload',beforeUnload);emit('editing',false)})
const today=()=>new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Shanghai',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date())
function fail(e:unknown){
  const response=(e as {response?:{status:number;data?:{detail?:unknown}}}).response
  const detail=response?.data?.detail
  error.value=response?.status===422&&Array.isArray(detail)
    ?detail.map((issue:{loc?:unknown[];msg?:string})=>Array.isArray(issue.loc)&&issue.loc.at(-1)==='quantity'
      ?'数量须大于 0，整数最多 12 位，小数最多 6 位。'
      :`${issue.loc?.join('.')??''}：${issue.msg??'请核对填写内容'}`).join('；')
    :errorMessage(e)
  const status=response?.status;if(status===401)needsLogin.value=true;else if(status&&status>=400&&status<500)needsLogin.value=false;if(status===403)window.dispatchEvent(new Event('cutting-authorization-recheck'))
}
async function load(){const ticket=++generation;loading.value=true;error.value='';try{const value=await materialApi.read(props.order.line_id);if(alive&&ticket===generation){ledger.value=value;selectedIssues.value=selectedRows.value.map(row=>row.issue.id);needsLogin.value=false;return true}}catch(e){if(alive&&ticket===generation)fail(e)}finally{if(alive&&ticket===generation)loading.value=false}}
watch(()=>props.order.line_id,()=>{selectedIssues.value=[];refreshedOrder.value=undefined;ledger.value=undefined;draft.value=undefined;mode.value=undefined;materials.value=[];refreshComparison.value='';void load()},{immediate:true})
watch(()=>props.order,()=>{refreshedOrder.value=undefined})
watch(query,()=>{searchGeneration++;materials.value=[];materialId.value='';searching.value=false})
async function search(page=1){const ticket=++searchGeneration;searching.value=true;error.value='';materialId.value='';try{const result=await materialApi.catalog(query.value,page);if(alive&&ticket===searchGeneration){materials.value=result.items;materialPage.value=page;materialTotal.value=result.total}}catch(e){if(alive&&ticket===searchGeneration)fail(e)}finally{if(alive&&ticket===searchGeneration)searching.value=false}}
function begin(action:MaterialAction,originalId=''){if(!ledger.value||!canLeave())return;mode.value=action;materialId.value='';refreshComparison.value='';refreshConfirmed.value=true;draft.value={factory_id:'huakang-c',operation_id:crypto.randomUUID(),expected_version:action==='request'?(currentOrder.value.current?.version??0):ledger.value.revision,reason:'',business_date:today(),...(action==='request'?{task_id:plan.value?.tasks[0]?.task_id??'',plan_version:plan.value?.version,row:0,quantity:'',mapping_basis:'',due_date:null}:{original_id:originalId,...(action==='receive'?{quantity:''}:{})})};baseline.value=JSON.stringify([draft.value,materialId.value]);error.value='';notice.value='';return true}
function cancel(){discard()}
async function resumeLogin(){if(saving.value||pending.value)return;if(await load()){notice.value='已恢复读取，填写内容保留；请核对当前权限、订单及仓库版本后再提交。'}}
function reuse(id:string){if(begin('reuse',id)&&draft.value)draft.value.plan_version=plan.value?.version}
const needsReuse=(r:MaterialLedger['requests'][number])=>r.context.scope!=='order'&&!r.closed&&/^[\d.]+$/.test(remaining(r.quantity,r.issued_quantity))&&/[1-9]/.test(remaining(r.quantity,r.issued_quantity))&&!!plan.value&&(r.accepted_plan_version??r.context.plan_version)!==plan.value.version
const projectedRequest = computed(()=>{
  if(mode.value!=='request'||!draft.value||!/^\d+(\.\d{1,6})?$/.test(draft.value.quantity??''))return null
  const task=plan.value?.tasks.find(t=>t.task_id===draft.value?.task_id), row=draft.value.row
  const requirement=row===undefined?undefined:bom.value?.requirements[row]
  if(!task||!requirement)return null
  const group=ledger.value?.totals?.find(t=>t.dispatch_id===productionDispatchId(currentOrder.value)&&t.bom_id===currentOrder.value.current?.data.bom?.id&&t.bom_version===currentOrder.value.current?.data.bom?.version&&t.task_id===task.task_id&&t.resource_id===task.resource_id&&t.resource_version===task.resource_version&&t.row===row)
  const theoretical=multiplyQuantity(requirement.quantity_per_set,task.target_sets)
  if(theoretical===undefined)return null
  const total=sumQuantities([group?.effective_requested_quantity??'0',draft.value.quantity!])
  return {total,theoretical,unit:requirement.unit,exceeds:remaining(theoretical,total).startsWith('-')}
})

async function refreshDraft(){
  if(saving.value||loading.value||pending.value||!draft.value||props.blocked)return
  const original=draft.value
  if(mode.value!=='request'){
    if(await load()&&alive&&draft.value===original){original.expected_version=ledger.value!.revision;original.operation_id=crypto.randomUUID();notice.value='填写内容已保留，请重新核对实发、签收及退仓数量后确认提交。'}
    return
  }
  const ticket=++generation, id=props.order.line_id, before=currentOrder.value
  loading.value=true;error.value=''
  try {
    const [latest, latestLedger]=await Promise.all([ordersApi.read(id),materialApi.read(id)])
    if(!alive||ticket!==generation||draft.value!==original||props.order.line_id!==id)return
    const oldBom=before.current?.data.bom, nextBom=latest.current?.data.bom
    const nextPlan=latest.current?.data.planning?.published
    const oldTask=before.current?.data.planning?.published?.tasks.find(t=>t.task_id===original.task_id)
    const nextTask=nextPlan?.tasks.find(t=>t.task_id===original.task_id)
    const identityChanged=productionDispatchId(before)!==productionDispatchId(latest)||oldBom?.id!==nextBom?.id||oldBom?.version!==nextBom?.version||oldTask?.resource_id!==nextTask?.resource_id||oldTask?.resource_version!==nextTask?.resource_version
    refreshedOrder.value=latest;ledger.value=latestLedger
    refreshComparison.value=`订单 V${original.expected_version} → V${latest.current?.version??0}；发布计划 V${original.plan_version??'无'} → V${nextPlan?.version??'无'}；BOM V${oldBom?.version??'无'} → V${nextBom?.version??'无'}。${identityChanged?'订单、BOM或执行方已变化，请重新选择仓库物料并核对对应依据。':'数量、用途及物料映射已保留，请核对最新任务、累计领料与物料版本。'}`
    if(identityChanged)materialId.value=''
    if(!nextTask)original.task_id=''
    original.plan_version=nextPlan?.version;original.expected_version=latest.current?.version??0;original.operation_id=crypto.randomUUID()
    refreshConfirmed.value=false;needsLogin.value=false
    emit('refreshed',latest)
  } catch(e){if(alive&&ticket===generation&&draft.value===original)fail(e)}
  finally{if(alive&&ticket===generation)loading.value=false}
}
async function save(){if(saving.value||loading.value||props.blocked)return;if(!pending.value){if(!draft.value||!mode.value)return;if(mode.value==='request'&&(!refreshConfirmed.value||!canRequest.value)){error.value='请先核对最新订单、计划及物料对应，并确认刷新后的内容。';return}
    if(mode.value==='receive'&&draft.value.lines){
      if(!can('material_receive')||!batchRows.value.length||batchInvalid.value){error.value='请核对签收权限及各行数量。';return}
    }else if(mode.value==='request'||mode.value==='receive'){
      const value=draft.value.quantity??''
      if(!validQuantity(value)){error.value='数量须大于 0，整数最多 12 位，小数最多 6 位。';return}
      if(mode.value==='receive'){
        if(!currentReceipt.value||!can('material_receive')){error.value='该实发已不可签收，请取消后刷新核对。';return}
        if(exceeds(value,currentReceipt.value.left)){error.value='本次签收数量不能超过待签收量。';return}
      }
      if(!quantityUnit.value){error.value='物料单位缺失，请刷新并核对 BOM 或原实发记录。';return}
      if(unitMismatch.value){error.value=unitMismatch.value;return}
    }
    const body=JSON.parse(JSON.stringify(draft.value)) as MaterialCommand;if(body.due_date==='')body.due_date=null;if(mode.value==='request'){const material=selectedMaterial.value;if(!material){error.value='请选择经核对的仓库物料';return}body.material_id=material.id;body.material_revision=material.revision}uncertain.value=false;pending.value={id:props.order.line_id,action:mode.value,body}}
  saving.value=true;error.value=''
  try{
    const signing=pending.value.action==='receive'
    const signed=pending.value.body.lines?batchRows.value.length+' 笔，共 '+batchTotal.value:signing?pending.value.body.quantity+' '+quantityUnit.value:''
    await materialApi.post(pending.value.id,pending.value.action,pending.value.body)
    if(!alive)return
    emit('changed')
    if(signing)selectedIssues.value=[]
    pending.value=undefined;draft.value=undefined;mode.value=undefined
    notice.value=signing?'已签收 '+signed+'。':'操作已保存。申请不扣库存，签收不重复入库。'
    if(signing)ledger.value=undefined
    await load()
    if(signing&&alive)focusDetails()
  }
  catch(e){if(!alive)return;fail(e);const status=(e as {response?:{status:number}}).response?.status;if(!status||status>=500||status===408)uncertain.value=true;if(!uncertain.value&&status&&status>=400&&status<500&&status!==401&&status!==408)pending.value=undefined}
  finally{saving.value=false}
}
async function recover(){if(!pending.value||saving.value)return;saving.value=true;try{const result=await materialApi.recover(pending.value.id,pending.value.action,pending.value.body);if(!alive)return;pending.value=undefined;needsLogin.value=false;if(result.state==='committed'){emit('changed');if(mode.value==='receive'){ledger.value=undefined;selectedIssues.value=[]};draft.value=undefined;mode.value=undefined;notice.value='原操作已成功，已刷新回传结果。'}else{if(draft.value)draft.value.operation_id=crypto.randomUUID();notice.value='原操作已核实未执行，填写内容保留，可核对后重新提交。'}await load();if(alive&&result.state==='committed')focusDetails()}catch(e){if(alive)fail(e)}finally{saving.value=false}}
const titles:Record<MaterialAction,string>={request:'历史任务补领',receive:'登记分批签收',void:'撤销签收记录',close:'关闭未发余量',reuse:'确认领料申请续用'}
</script>
<template>
  <SectionPanel ref="detailPanel" title="领料申请与布料仓回传" class="cutting-content-panel receipt-panel"
    :subtitle="[order.snapshot.product_no,order.snapshot.reference_no].filter(Boolean).join(' · ')">
    <template #action>
      <div class="cutting-master-actions">
        <Button variant="outline" size="sm" :disabled="loading||saving||!!pending||!!draft||blocked" @click="load">刷新领料回传</Button>
        <Button variant="ghost" size="sm" :disabled="saving||!!pending" @click="emit('back')">返回订单列表</Button>
      </div>
    </template>
    <component :is="mode==='receive'?'dialog':'div'" ref="receiptLayer" class="receipt-layer" :class="{'batch-dialog':draft?.lines}"
      :aria-labelledby="mode==='receive'?fieldId('receipt-title'):undefined" @cancel.prevent="cancel">
      <template v-if="mode==='receive'">
        <h3 :id="fieldId('receipt-title')" class="receipt-title">{{draft?.lines?'批量签收布料':'签收布料'}}
          <small v-if="draft?.lines&&!needsLogin">{{order.snapshot.product_no}} · {{order.snapshot.reference_no}}</small>
        </h3>
        <p v-if="!needsLogin" class="signed-by">签收人
          <template v-if="ledger?.receiver"><strong>{{ledger.receiver.name}}</strong>（{{ledger.receiver.username}}） · {{ledger.receiver.department}} · {{ledger.receiver.role}}</template>
          <template v-else>按当前登录账号自动记录</template>
        </p>
        <div v-if="currentReceipt&&!needsLogin" class="receipt-context">
          <strong>{{currentReceipt.request.item_name}} · {{currentReceipt.request.item_code}}</strong>
          <span>{{order.snapshot.product_no}} · {{currentReceipt.request.context.order_no}} · {{currentReceipt.issue.date}}</span>
          <span>仓位 {{currentReceipt.issue.location || '—'}} · 缸号 {{currentReceipt.issue.lot || '—'}} · 卷号 {{currentReceipt.issue.roll_no || '—'}}</span>
          <span>出库单 {{currentReceipt.issue.id}}</span>
          <strong>实发 {{currentReceipt.issue.quantity}} · 已签收 {{currentReceipt.issue.received_quantity}} · 待签收 {{currentReceipt.left}} {{currentReceipt.request.unit}}</strong>
        </div>
        <p v-else-if="!needsLogin&&!draft?.lines" role="alert">本笔已无待签收余量，请取消后核对实发记录。</p>
        <Button v-if="needsLogin&&!pending" variant="outline" @click="cancel">取消领料编辑</Button>
      </template>

    <p v-if="error" :id="fieldId('error')" role="alert">{{error}}</p><p v-if="notice" role="status">{{notice}}</p><p v-if="loading" role="status">正在读取仓库回传…</p>
    <p v-if="needsLogin" role="alert">登录已失效，表单暂时隐藏。请重新登录后核对原操作。<a href="/login" target="_blank" rel="noopener">重新登录</a><Button v-if="!pending" variant="outline" :disabled="loading||saving||blocked" @click="resumeLogin">重新登录后继续／刷新</Button></p>
    <div v-if="pending" class="cutting-master-actions"><Button :disabled="saving||blocked" @click="save">重试领料原操作</Button><Button variant="outline" :disabled="saving" @click="recover">核对领料保存结果／停止未执行操作</Button></div>
    <template v-if="!needsLogin">
      <div v-if="mode!=='receive'" class="cutting-master-actions"><Button v-if="can('material_request')&&plan?.tasks.some(t=>t.days.length)&&ledger?.requests.length&&!ledger.requests.some(r=>r.context.scope==='order')" :disabled="!canRequest||!ledger||saving||!!pending||blocked" @click="begin('request')">历史任务补领</Button></div>
      <p v-if="mode!=='receive'&&!can('material_request')">当前账号无领料申请权限。</p>
      <form v-if="draft&&mode" class="order-form" @submit.prevent="save">
        <h3 v-if="mode!=='receive'">{{titles[mode]}}</h3><Button type="button" :variant="mode==='receive'?'ghost':'outline'" :class="{'receipt-refresh':mode==='receive'}" :disabled="loading||saving||!!pending||blocked" @click="refreshDraft">{{mode==='request'?'保留填写并刷新订单／计划':'保留填写并刷新仓库版本'}}</Button>
        <p v-if="mode==='request'&&refreshComparison" role="status">{{refreshComparison}}</p>
        <fieldset :disabled="loading||saving||!!pending||blocked" class="material-fields">
          <label v-if="mode==='request'&&refreshComparison" :for="fieldId('refresh-confirm')"><input :id="fieldId('refresh-confirm')" name="refresh_confirmed" v-model="refreshConfirmed" type="checkbox" required />已核对刷新后的订单、计划、物料映射与累计领料</label>
          <template v-if="mode==='request'">
            <div class="cutting-master-fields"><label :for="fieldId('task')">执行任务<select :id="fieldId('task')" name="task_id" v-model="draft.task_id" required><option value="">请选择当前任务</option><option v-for="t in plan?.tasks" :key="t.task_id" :value="t.task_id">{{t.name}} · {{t.resource.data.name}} · {{t.target_sets}}套</option></select></label><label :for="fieldId('row')">BOM 物料行<select :id="fieldId('row')" name="bom_row" v-model.number="draft.row" required><option v-for="(r,i) in bom?.requirements" :key="i" :value="i">{{i+1}} · {{currentOrder.current?.data.bom?.material_references?.[`${r.material_id}:${r.material_version}`]?.name}} · {{r.stage}} / {{r.unit}}</option></select></label></div>
            <div class="cutting-master-toolbar"><label :for="fieldId('query')">查询仓库物料<input :id="fieldId('query')" name="warehouse_material_query" v-model="query" maxlength="80" /></label><Button type="button" variant="outline" :disabled="searching" @click="search()">查询物料映射</Button><Button type="button" variant="outline" :disabled="searching||materialPage<=1" @click="search(materialPage-1)">物料上一页</Button><Button type="button" variant="outline" :disabled="searching||materialPage*50>=materialTotal" @click="search(materialPage+1)">物料下一页</Button></div>
            <label :for="fieldId('warehouse-material')">仓库物料版本<select :id="fieldId('warehouse-material')" name="warehouse_material_id" :aria-invalid="!!unitMismatch" :aria-describedby="unitMismatch?fieldId('unit-mismatch'):undefined" v-model="materialId" required><option value="">请选择并核对编码、规格、颜色和单位</option><option v-for="m in materials" :key="m.id" :value="m.id">{{m.code}} · {{m.name}} · {{m.spec}} / {{m.color}} / {{m.unit}} · V{{m.revision}}</option></select></label>
            <p v-if="unitMismatch" :id="fieldId('unit-mismatch')" role="alert">{{unitMismatch}}</p>
            <label :for="fieldId('mapping-basis')">物料对应依据<textarea :id="fieldId('mapping-basis')" name="mapping_basis" v-model="draft.mapping_basis" minlength="4" maxlength="500" required placeholder="核对 BOM 物料与仓库编码、规格、颜色及原单位；不自动换算" /></label>

            <p v-if="projectedRequest" :role="projectedRequest.exceeds?'alert':'status'">包含本次后的有效申请合计 {{projectedRequest.total}} {{projectedRequest.unit}}；当前任务 BOM 理论量 {{projectedRequest.theoretical}} {{projectedRequest.unit}}。{{projectedRequest.exceeds?'超过理论用量，请在申请依据中说明补领或批次差异；不自动阻止有依据的申请。':'理论量仅供核对，不代表实际耗用或可用库存。'}}</p>
          </template>
          <label :class="{'sr-only':mode==='receive'}" v-if="mode==='request'||(mode==='receive'&&!draft.lines)" :for="fieldId('unit')">{{mode==='request'?'物料单位（自动取 BOM）':'物料单位（原实发单）'}}<input :id="fieldId('unit')" :tabindex="mode==='receive'?-1:undefined" name="material_unit" :value="quantityUnit" readonly :aria-describedby="fieldId('unit-help')" /></label>
          <p :class="{'sr-only':mode==='receive'}" v-if="mode==='request'||(mode==='receive'&&!draft.lines)" :id="fieldId('unit-help')">{{mode==='request'?'申请单位随所选 BOM 物料行更新；单位变化后需重新填写数量，不自动换算或修改仓库单位。':'签收按原实发单单位登记，不随当前 BOM 变化。'}}</p>
          <div class="cutting-master-fields"><label :for="fieldId('business-date')">{{mode==='receive'?'实际签收日期':'业务日期'}}<input :id="fieldId('business-date')" name="business_date" v-model="draft.business_date" type="date" :max="today()" required /></label><label v-if="mode==='request'||(mode==='receive'&&!draft.lines)" :for="fieldId('quantity')">{{mode==='request'?'本次申请数量':'本次签收数量'}}（{{quantityUnit||'待核对单位'}}）<input :id="fieldId('quantity')" ref="receiptQuantity" name="quantity" :aria-invalid="error.startsWith('数量须')||undefined" :aria-describedby="error.startsWith('数量须')?fieldId('error'):undefined" v-model="draft.quantity" inputmode="decimal" required /></label>
            <label v-if="draft.lines" :for="fieldId('batch-note')">备注（选填）<input :id="fieldId('batch-note')" name="reason" v-model="draft.reason" maxlength="500" placeholder="本批签收备注" /></label>
          </div>
          <div v-if="draft.lines" class="batch-list" role="group" aria-label="逐笔核对实际签收量">
            <div class="batch-line batch-head" aria-hidden="true"><span>物料 / 编码</span><span>仓位 · 缸号 / 卷号</span><span>待签收</span><span>本次签收数量</span></div>
            <div v-for="({row,line,problem},index) in batchRows" :key="line.original_id" class="batch-line">
              <template v-if="row">
                <div><b>{{row.request.item_name}}</b><small>{{row.request.item_code}} · {{row.issue.date}}</small></div>
                <div>{{row.issue.location}} · {{row.issue.lot}}<small>{{row.issue.roll_no}} · {{row.issue.id}}</small></div>
                <strong>待收 {{row.left}} {{row.request.unit}}</strong>
                <label :for="fieldId('amount-'+index)">
                  <span class="sr-only">{{row.request.item_code}} {{row.issue.id}} 本次签收数量（{{row.request.unit}}）</span>
                  <input :id="fieldId('amount-'+index)" :name="'quantity-'+index" v-model="line.quantity" inputmode="decimal" required
                    :aria-invalid="!!problem" :aria-describedby="problem?fieldId('problem-'+index):undefined" />
                  <small v-if="problem" :id="fieldId('problem-'+index)" role="alert">{{problem}}</small>
                </label>
              </template>
              <p v-else role="alert">出库单 {{line.original_id}} {{problem}}</p>
            </div>
          </div>
          <p v-if="mode==='reuse'">核对后续用至发布计划 V{{draft.plan_version}}。仅日期等非实质调整可续用；原申请及历次确认均保留，BOM、执行方或任务总量变化须重新申请。</p><p v-if="mode==='close'">仅关闭尚未发出的余量，已出库、签收及退料记录保留。补领需重新申请。</p><p v-if="mode==='void'">撤销保留原签收记录；原出库有有效退料时须先核对或冲销退料，才能撤销。请同步复核已经据此调整的生产计划。</p>
          <label v-if="!draft.lines" :for="fieldId('reason')">{{mode==='request'?'申请数量／批次用途依据':mode==='receive'?'备注（选填）':'操作原因'}}<textarea :id="fieldId('reason')" :placeholder="mode==='receive'?'如有差异可在此说明':undefined" name="reason" v-model="draft.reason" :required="mode!=='receive'" maxlength="500" /></label>
          <div class="cutting-master-actions" :class="{'sign-actions':mode==='receive'}">
            <strong v-if="draft.lines" aria-live="polite">{{batchRows.length}} 笔 · {{batchTotal}}</strong>
            <Button type="submit" :disabled="!!unitMismatch||(mode==='receive'&&(!can('material_receive')||(draft.lines?batchInvalid:!currentReceipt)))">{{draft.lines?'确认批量签收':mode==='receive'?'确认签收':'确认领料操作'}}</Button><Button type="button" variant="outline" @click="cancel">取消领料编辑</Button></div>
        </fieldset>
      </form>
    </template>
    </component>
    <template v-if="!needsLogin">
      <section v-if="ledger?.requests.length" class="receipt-queue" aria-label="订单布料签收">
        <div class="receipt-banner" aria-live="polite">
          <h3>待签收 <b>{{awaiting.length}}</b> 笔</h3>
          <strong v-if="waitingTotal">{{waitingTotal}}</strong>
          <span>实发 {{deliveries.length}} 笔 · 已签完 {{deliveries.length-awaiting.length}} 笔</span>
        </div>
        <p v-if="!deliveries.length" class="cutting-muted">暂无有效实发。布料仓发料后，请刷新领料回传。</p>
        <p v-else-if="!awaiting.length" role="status">当前实发已全部签收。</p>
        <template v-else>
          <p v-if="!can('material_receive')" class="cutting-muted">当前账号仅可查看，签收需裁床签收权限。</p>
          <div v-else class="receipt-tools">
            <label><input type="checkbox" :checked="allSelected" :indeterminate="!!selectedRows.length&&!allSelected" :disabled="loading||saving||!!pending||blocked" @change="toggleAll" />全选待签收</label>
            <span>已选 {{selectedRows.length}} 笔</span>
            <span v-if="selectedRows.length>300" role="alert">每次最多签收 300 笔</span>
            <Button size="sm" :disabled="!selectedRows.length||selectedRows.length>300||loading||saving||!!pending||blocked" @click="receive(null,$event)">批量签收</Button>
          </div>
          <div class="receipt-row receipt-head" aria-hidden="true">
            <span>物料名称 / 编码</span><span>仓位 / 缸号 / 卷号</span><span>实发</span><span>已签收</span><span>待签收</span><span>操作</span>
          </div>
          <div class="receipt-row" v-for="{request:r,issue,left} in awaiting" :key="issue.id">
            <div class="issue-name"><input v-if="can('material_receive')" v-model="selectedIssues" :value="issue.id" type="checkbox"
              :disabled="loading||saving||!!pending||blocked" :aria-label="'选择出库单 '+r.item_code+' '+issue.id" />
              <div><strong>{{r.item_name}}</strong><small>{{r.item_code}} · BOM 第 {{r.context.row+1}} 行</small></div></div>
            <div>{{issue.location || '未注明仓位'}}<small>{{issue.lot || '—'}} / {{issue.roll_no || '—'}}</small></div>
            <span><i>实发 </i>{{displayQuantity(issue.quantity)}} {{r.unit}}</span>
            <span><i>已签收 </i>{{displayQuantity(issue.received_quantity)}} {{r.unit}}</span>
            <strong class="receipt-left"><i>待签收 </i>{{left}} {{r.unit}}</strong>
            <Button v-if="can('material_receive')" size="sm" :aria-label="'签收布料 '+r.item_code+' '+issue.id"
              :disabled="loading||saving||!!pending||blocked" @click="receive(issue.id,$event)">签收布料</Button>
            <span v-else>只读</span>
          </div>
        </template>
      </section>
      <h3 v-if="ledger?.requests.length" class="font-semibold">领料申请与实发记录</h3>
      <p v-if="ledger&&!ledger.requests.length&&!loading" class="cutting-no-records">暂无领料申请。</p>
      <div v-if="ledger?.totals?.length" class="cutting-table-scroll" tabindex="0" role="region" aria-label="任务物料累计领料"><table><caption>按原订单、BOM、任务、执行方版本及物料行分别累计；关闭的未发余量不计有效申请，退仓不重新开放申请。</caption><thead><tr><th>任务／物料行</th><th>冻结理论量</th><th>历史／有效申请</th><th>已发／未发</th><th>签收／退仓／净签收</th><th>核对提示</th></tr></thead><tbody><tr v-for="(t,i) in ledger.totals" :key="i"><td>{{t.task_name}} · BOM V{{t.bom_version}}<br />{{t.row+1}} · {{t.material_name}}（{{t.unit}}）</td><td>{{t.theoretical_quantity??'待核对'}}<br />{{t.basis_plan_version?'原计划 V'+t.basis_plan_version:'订单领料'}} · {{t.basis_target_sets??'待核对'}}套</td><td>{{t.requested_quantity}} / {{t.effective_requested_quantity}}</td><td>{{t.issued_quantity}} / {{t.outstanding_quantity}}</td><td>{{t.received_quantity}} / {{t.returned_quantity}} / {{t.net_received_quantity}}</td><td>{{t.exceeds_theoretical?'有效申请超出冻结理论量，请核对补领依据':'按批次用途核对；非耗用或库存余额'}}</td></tr></tbody></table></div>
      <div ref="focusRoot">
      <article v-for="r in ledger?.requests" :key="r.id" :data-cutting-warehouse="r.id" class="cutting-master-line">
        <div class="cutting-master-actions"><h3>{{r.item_code}} · {{r.item_name}}</h3><StatusPill :label="r.closed?'未发余量已关闭':requestExtra(r.quantity,r.issued_quantity)!=='0'?'已超发':requestRemainder(r.quantity,r.issued_quantity)==='0'?'已全部发料':'待发／部分发料'" /></div>
        <p v-if="r.context.scope==='order'">订单领料 · BOM V{{r.context.bom_version}} 第 {{r.context.row+1}} 行 · 本批同料申请 {{r.context.group_quantity}} {{r.unit}}</p>
        <p v-else>{{r.context.task_name}} · {{r.context.resource_name}}（{{r.context.execution==='internal'?'本厂':'外发'}}） · 发布计划V{{r.context.plan_version}}／BOM V{{r.context.bom_version}}</p>
        <p>申请 {{r.quantity}} {{r.unit}} · 已发 {{r.issued_quantity}} · {{r.closed?'已关闭余量':'待发'}} {{requestRemainder(r.quantity,r.issued_quantity)}}<template v-if="requestExtra(r.quantity,r.issued_quantity)!=='0'"> · 超发 {{requestExtra(r.quantity,r.issued_quantity)}}</template> · {{r.date}}</p><p>需料日期：{{r.due_date||'未指定'}} · 当前确认计划 V{{r.accepted_plan_version??r.context.plan_version}}</p><p>申请号：<RouterLink :to="fabricRecord(r.id,true)">{{r.id}}</RouterLink> · {{r.reason}}</p>
        <details><summary>物料映射与冻结依据</summary><p>裁床：{{r.context.cutting_material.code}} · {{r.context.cutting_material.name}} / {{r.context.cutting_material.specification}} / {{r.context.cutting_material.color}}；仓库：{{r.context.warehouse_material.code}} · {{r.context.warehouse_material.name}} / {{r.context.warehouse_material.spec}} / {{r.context.warehouse_material.color}} / {{r.context.warehouse_material.unit}} · V{{r.context.warehouse_material.revision}}。{{r.context.mapping_basis}}</p></details>
        <p v-if="!r.closed&&Number(remaining(r.quantity,r.issued_quantity))>0&&needsReuse(r)" role="status">发布计划已变化，继续发料前需核对续用；实质变更请关闭余量后重新申请。<Button v-if="can('material_request')" variant="outline" :disabled="!canRequest||saving||!!pending||blocked" @click="reuse(r.id)">核对计划续用</Button></p><p v-if="r.closed">关闭原因：{{r.close_reason}}</p><Button v-else-if="can('material_request')&&Number(remaining(r.quantity,r.issued_quantity))>0" variant="outline" :disabled="saving||!!pending||blocked" @click="begin('close',r.id)">关闭未发余量</Button>
        <div class="cutting-table-scroll" tabindex="0" role="region" aria-label="实发与签收明细，可横向滚动"><table><thead><tr><th>出库单／日期</th><th>仓位／缸号／卷号</th><th>实发</th><th>已签收</th><th>已退仓</th><th>操作</th></tr></thead><tbody><tr v-for="issue in r.issues" :key="issue.id" :data-cutting-issue="issue.id" :data-cutting-warehouse="issue.id"><td><RouterLink :to="fabricRecord(issue.id)">{{issue.id}}</RouterLink><br />{{issue.date}} <span v-if="issue.reversed">已冲销</span></td><td>{{issue.location}} / {{issue.lot}} / {{issue.roll_no}} <RouterLink v-if="issue.batch_id" :to="fabricRollStock(issue.batch_id)">原卷</RouterLink></td><td>{{issue.quantity}} {{r.unit}}</td><td>{{issue.received_quantity}}</td><td>{{issue.returned_quantity}}</td><td><Button v-if="!issue.reversed&&can('material_receive')&&Number(remaining(issue.quantity,issue.received_quantity))>0" size="sm" variant="outline" :disabled="saving||!!pending||blocked" @click="receive(issue.id,$event)">分批签收</Button></td></tr></tbody></table></div>
        <details :open="r.receipts.some(item=>item.id===focusId)"><summary>签收历史与实际领料日期</summary><p v-if="!r.receipts.length">尚无签收，不以仓库出库日替代实际领料日。</p><div v-for="receipt in r.receipts" :key="receipt.id" :data-cutting-warehouse="receipt.id" class="cutting-master-line"><p>{{receipt.date}} · {{receipt.quantity}} {{r.unit}} · {{receipt.reversed?'已撤销':'有效签收'}} · {{receipt.actor}}</p><p>{{receipt.id}} · {{receipt.reason}} · <RouterLink :to="fabricRecord(receipt.original_id)">原实发单</RouterLink></p><Button v-if="!receipt.reversed&&can('material_receive')" size="sm" variant="outline" :disabled="saving||!!pending||blocked" @click="begin('void',receipt.id)">撤销签收</Button></div></details>
        <details :open="r.history?.some(item=>item.id===focusId && !['ISSUE','REQUEST','CUTTING_RECEIPT'].includes(item.kind))"><summary>完整操作追溯</summary><div class="cutting-table-scroll" tabindex="0" role="region" aria-label="领料操作追溯"><table><thead><tr><th>操作／业务日期</th><th>单号／关联单</th><th>数量</th><th>经办人／登记时间</th><th>依据与原因</th></tr></thead><tbody><tr v-for="event in r.history" :key="event.id" :data-cutting-warehouse="event.id"><td>{{operationLabels[event.kind as WarehouseOperationKind]||event.kind}} · {{event.date}}<span v-if="event.reversed">（已撤销／冲销）</span></td><td><RouterLink v-if="['RETURN','CORRECTION'].includes(event.kind)" :to="fabricRecord(event.id)">{{event.id}}</RouterLink><template v-else>{{event.id}}</template><br />{{event.original_id||'—'}}</td><td>{{event.quantity||'—'}} {{event.quantity?r.unit:''}}<span v-if="event.plan_version">计划 V{{event.plan_version}}</span></td><td>{{event.actor}}<br />{{event.occurred_at}}</td><td>{{event.reason||'—'}}</td></tr></tbody></table></div></details>
      </article>
      </div>
    </template>
  </SectionPanel>
</template>
<style scoped>
.material-fields{display:grid;gap:16px;min-width:0}
.material-fields h3{margin-bottom:12px}
.receipt-panel :deep(h2){scroll-margin-top:24px}
.receipt-panel :deep(h2:focus){outline:none;color:var(--primary)}
.receipt-layer:not(dialog){display:contents}
dialog.receipt-layer{margin:auto;width:min(550px,95vw);max-height:94dvh;overflow:auto;overscroll-behavior:contain;padding:22px;border:1px solid var(--border);border-radius:16px;background:var(--card);color:var(--foreground);box-shadow:0 22px 70px #07293d35}
dialog.receipt-layer::backdrop{background:rgb(9 30 42 / 45%)}
.receipt-title{font-size:19px;font-weight:700}
.receipt-title small,.signed-by,.receipt-tools span{font-size:13px;color:var(--muted-foreground);font-weight:400}
.receipt-title small{margin-left:10px}
.signed-by{margin:6px 0;overflow-wrap:anywhere}
.signed-by strong{margin-left:6px;color:var(--foreground)}
.receipt-tools,.receipt-tools label,.issue-name{display:flex;align-items:center;gap:10px}
.receipt-tools{flex-wrap:wrap;padding:0 0 10px;font-size:14px}
.receipt-tools label{cursor:pointer}
.receipt-tools button{margin-left:auto}
.receipt-queue input[type=checkbox]{width:18px;height:18px;flex:none;accent-color:var(--primary);cursor:pointer}
dialog.batch-dialog{width:min(960px,96vw);font-variant-numeric:tabular-nums}
.batch-list{max-height:clamp(160px,calc(88dvh - 300px),58dvh);overflow:auto;border:1px solid var(--border);border-radius:10px}
.batch-line{display:grid;grid-template-columns:1.2fr 1fr 112px 130px;align-items:center;gap:12px;padding:10px 12px;font-size:13px;line-height:1.4;overflow-wrap:anywhere}
.batch-line+.batch-line{border-top:1px solid var(--border)}
.batch-line small{display:block;color:var(--muted-foreground);font-size:12px}
.batch-line strong,.sign-actions strong{color:var(--primary)}
.batch-line input{width:100%;text-align:right;min-width:0}
.batch-line input[aria-invalid=true]{border-color:var(--destructive)}
.batch-line [role=alert]{margin:0;color:var(--destructive)}
.batch-head{position:sticky;top:0;background:var(--muted);color:var(--muted-foreground);font-weight:600;z-index:1}
.sign-actions{position:sticky;bottom:0;background:var(--card);padding:6px 0;flex-wrap:wrap}
.sign-actions strong{margin-right:auto}
@media(max-width:760px){
 .batch-line{grid-template-columns:1fr 110px;gap:4px 10px}
 .batch-line>div{grid-column:1/-1}
 .batch-line>div:nth-child(2){font-size:12px}
 .batch-head{display:none}
 .sign-actions strong{flex-basis:100%}
}
.receipt-context{display:grid;gap:4px;padding:12px 14px;margin:12px 0;border-radius:10px;background:var(--accent);color:var(--accent-foreground);font-size:13px;overflow-wrap:anywhere}
.receipt-context strong{font-size:15px}
dialog .material-fields{gap:12px;border:0;padding:0;margin:0}
dialog .cutting-master-fields{margin:0}
dialog .receipt-refresh{padding:4px 0;font-size:12px;height:auto;color:var(--muted-foreground)}
dialog textarea{min-height:60px;resize:vertical}
dialog .cutting-master-actions{justify-content:flex-end}
.receipt-layer [role=alert]{color:var(--destructive);margin:10px 0}
.receipt-queue{font-variant-numeric:tabular-nums;overflow-wrap:anywhere}
.receipt-banner{display:flex;align-items:baseline;gap:6px 18px;flex-wrap:wrap;margin-bottom:12px}
.receipt-banner h3{font-weight:700;font-size:17px}
.receipt-banner b{font-size:22px;color:var(--primary)}
.receipt-banner strong,.receipt-left{color:var(--primary)}
.receipt-banner span{font-size:13px;color:var(--muted-foreground);margin-left:auto}
.receipt-row{display:grid;grid-template-columns:minmax(0,1.45fr) minmax(0,1.1fr) repeat(3,minmax(70px,.45fr)) 94px;align-items:center;gap:14px;padding:10px 14px;border-bottom:1px solid var(--border);font-size:14px;line-height:1.45}
.receipt-row small{display:block;color:var(--muted-foreground);font-size:12px;margin-top:2px}
.receipt-row i{display:none;font-style:normal}
.receipt-row>:nth-child(n+3){text-align:right}
.receipt-row>:last-child{text-align:center}
.receipt-head{font-weight:600;background:var(--muted);border-radius:10px 10px 0 0;color:var(--muted-foreground)}
.receipt-row:not(.receipt-head):hover{background:var(--accent)}
@media(max-width:960px){
 .receipt-head{display:none}
 .receipt-row:not(.receipt-head){grid-template-columns:repeat(3,minmax(0,1fr)) auto;gap:8px;padding:12px 0}
 .receipt-row>div{grid-column:1/-1}
 .receipt-row>div:nth-child(2){font-size:12px;color:var(--muted-foreground)}
 .receipt-row>div:nth-child(2) small{display:inline;margin-left:8px}
 .receipt-row i{display:block;color:var(--muted-foreground);font-size:12px}
 .receipt-row>:nth-child(n+3){text-align:left}
 .receipt-banner span{margin-left:0}
}
@media(max-width:500px){
 dialog.receipt-layer{padding:14px}
 .receipt-row:not(.receipt-head){grid-template-columns:repeat(3,minmax(0,1fr))}
 .receipt-row>:last-child{grid-column:1/-1;text-align:center}
}
</style>
