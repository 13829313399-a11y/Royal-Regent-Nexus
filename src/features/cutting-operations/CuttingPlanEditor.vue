<script setup lang="ts">
import { Button } from '@/components/ui/button'
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { cuttingApi, errorMessage, type BomData, type MasterRecord, type ResourceData } from './api'
import CuttingDailyPlanTools from './CuttingDailyPlanTools.vue'
import type { OrderData } from './ordersApi'
import type { PlanTaskInput } from './planning'
import { materialApi, type PlanSupply, type SupplyStatus } from './materialsApi'
import { displayQuantity } from './quantityMath'
const props = defineProps<{ data: OrderData; lineId?: string; version?:number }>()
const receiptSnapshot = defineModel<string>('receiptSnapshot', {default:''})
const supply = ref<PlanSupply>(), receiptError = ref(''), receiptsLoading = ref(false)
let receiptGeneration = 0
const tasks = defineModel<PlanTaskInput[]>({ required: true })
const removedTaskReasons = defineModel<Record<string, string>>('removedTaskReasons', { default: () => ({}) })
const resourceCache = ref<Record<string, MasterRecord>>({})
const missingOriginalTasks = computed(() => {
  const originals = new Map([...(props.data.planning?.published?.tasks ?? []),...(props.data.planning?.draft?.tasks ?? [])].map(t=>[t.task_id,t]))
  return [...originals.values()].filter(t=>!tasks.value.some(n=>n.task_id===t.task_id) && (t.prerequisite_required || t.prerequisite_date || t.actual_prerequisite_date) && !props.data.planning?.draft?.removed_task_reasons?.[t.task_id])
})
const query = ref(''), resources = ref<MasterRecord[]>([]), page = ref(1), total = ref(0), error = ref(''), busy = ref(false)
let alive = true, generation = 0
onBeforeUnmount(() => { alive = false; generation++;receiptGeneration++ })
watch(query, () => { generation++; resources.value = []; busy.value = false; error.value = '' }, { flush: 'sync' })
const inputs=computed(()=>tasks.value.map(({task_id,resource_id,target_sets,date_basis})=>({
  task_id,resource_id,target_sets,date_basis:date_basis??'estimated'
})))
const checks = computed(()=>{
  const results=supply.value?.tasks
  if(!results)return []
  if(!tasks.value.length)return [{key:'order',name:'订单',target:props.data.target_sets,status:results.order}]
  return tasks.value.map(task=>({key:task.task_id,name:task.name,target:task.target_sets,status:results[task.task_id]}))
})
function gaps(status:SupplyStatus){
  return status.rows.filter(row=>Number(row.shortage)>0)
}
async function loadReceipts(){
  const ticket=++receiptGeneration
  receiptSnapshot.value=''
  supply.value=undefined
  receiptError.value=''
  receiptsLoading.value=false
  if(!props.lineId||!props.version)return
  if(inputs.value.some(t=>!Number.isInteger(t.target_sets)||t.target_sets<1)){
    receiptError.value='请填写有效的任务目标套数。'
    return
  }
  receiptsLoading.value=true
  try{
    const result=await materialApi.planSupply(props.lineId,props.version,inputs.value)
    if(!alive||ticket!==receiptGeneration)return
    supply.value=result
    receiptSnapshot.value=result.snapshot
  }catch(e){
    if(alive&&ticket===receiptGeneration)receiptError.value=errorMessage(e)
  }finally{
    if(alive&&ticket===receiptGeneration)receiptsLoading.value=false
  }
}
watch([()=>props.lineId,()=>props.version,inputs],()=>void loadReceipts(),{immediate:true})
async function search(next = 1) {
  const request = ++generation; busy.value = true; error.value = ''
  try {
    const result = await cuttingApi.list('resource', next, query.value)
    if (!alive || request !== generation) return
    resources.value = result.data.filter(r => r.status === 'active'); total.value = result.total; page.value = next
    for (const r of resources.value) resourceCache.value[`${r.id}:${r.version}`] = r
  } catch (e) { if (alive && request === generation) error.value = errorMessage(e) }
  finally { if (alive && request === generation) busy.value = false }
}
function add(resource: MasterRecord) {
  if (tasks.value.reduce((sum, t) => sum + Number(t.target_sets), 0) >= (props.data.target_sets ?? 0)) { error.value = '订单目标已全部分配，请先调整原任务数量'; return }
  tasks.value.push({ task_id: crypto.randomUUID(), name: `${resource.data.name}裁剪`, resource_id: resource.id,
    resource_version: resource.version, date_basis: supply.value?.direct||supply.value?.tasks.order?.ready?'actual':'estimated', preparation_workdays: (resource.data as ResourceData).preparation_workdays ?? 3, resource_change_basis:'', prerequisite_required: false, prerequisite_change_reason: '', actual_prerequisite_date: null, actual_prerequisite_reference: '', target_sets: Math.max(1, (props.data.target_sets ?? 1) - tasks.value.reduce((sum, t) => sum + Number(t.target_sets), 0)),
    materials: (props.data.bom?.data as BomData).requirements.flatMap((r, row) => r.required_for_cutting ? [{ row, expected_date: props.data.batches.filter(b => b.row === row).map(b => b.expected_date).sort().at(-1) ?? null }] : []),
    readiness_basis: '', actual_issue_date: null, actual_issue_reference: '', prerequisite_date: null, prerequisite_basis: '', days: [] })
}
function remove(index: number) {
  const task = tasks.value[index]!
  const old = (props.data.planning?.draft ?? props.data.planning?.published)?.tasks.find(t => t.task_id === task.task_id)
  if (old && (old.prerequisite_required || old.prerequisite_date || old.actual_prerequisite_date)) {
    const reason = window.prompt('移除有前置工序要求的原任务，请填写取消依据（至少4字）。更换执行方可直接使用下方替换按钮。')?.trim()
    if (!reason || reason.length < 4) { error.value = '取消依据不足，任务保留'; return }
    removedTaskReasons.value[task.task_id] = reason
  } else if (!window.confirm('移除此草稿任务及其日计划？已保存历史仍保留。')) return
  tasks.value.splice(index, 1)
}
function replaceResource(task: PlanTaskInput, resource: MasterRecord) {
  task.resource_id = resource.id; task.resource_version = resource.version
  // Keep task identity, prerequisite requirements, targets and original daily draft.
  // Actual evidence for the previous executor must be checked again.
  task.date_basis = supply.value?.direct ? 'actual' : 'estimated'; task.actual_issue_date = null; task.actual_issue_reference = ''
  task.material_receipt_ids = []
  task.resource_change_basis = ''
  task.actual_prerequisite_date = null; task.actual_prerequisite_reference = ''
}
function resourceFor(task: PlanTaskInput) {
  return resourceCache.value[`${task.resource_id}:${task.resource_version}`] ?? [props.data.planning?.draft, props.data.planning?.published].flatMap(p => p?.tasks ?? []).find(t => t.resource_id === task.resource_id && t.resource_version === task.resource_version)?.resource
}
function calendarFor(task: PlanTaskInput) {
  const resource = resourceFor(task)
  return resource ? (resource.data as ResourceData).calendar ?? null : undefined
}
function executorChanged(task: PlanTaskInput) {
  return [props.data.planning?.draft,props.data.planning?.published].some(p => p?.tasks.some(t => t.task_id === task.task_id && t.resource_id !== task.resource_id))
}
function materialName(row: number) {
  const requirement = (props.data.bom?.data as BomData).requirements[row]
  return requirement ? props.data.bom?.material_references?.[`${requirement.material_id}:${requirement.material_version}`]?.name ?? `物料行 ${row+1}` : '原物料行已失效'
}
</script>
<template>
  <section class="plan-editor">
    <section v-if="lineId" class="supply" aria-label="裁剪物料核算">
      <header><h4>物料核算 · 订单 {{ data.target_sets }} 套</h4>
        <Button type="button" variant="outline" size="sm" :disabled="receiptsLoading" @click="loadReceipts">刷新核算</Button>
      </header>
      <p v-if="receiptsLoading" role="status">正在核对签收和退仓记录…</p>
      <p v-if="receiptError" role="alert">{{receiptError}}</p>
      <article v-for="check in checks" :key="check.key">
        <template v-if="check.status">
          <div class="supply-result" role="status">
            <strong :class="{short:!check.status.ready}">{{check.status.ready?'已齐料':'未齐料'}}</strong>
            <b>{{check.name}} · 可支持 {{check.status.supported}} / {{check.target}} 套</b>
            <span>自动关联 {{check.status.ids.length}} 笔签收<template v-if="check.status.date"> · 实际领料 {{check.status.date}}</template></span>
          </div>
          <p v-if="!check.status.ready">请补齐签收或调整任务套数。按采购交期可提前预排。</p>
          <details :open="!check.status.ready">
            <summary>{{check.status.ready?'查看 '+check.status.rows.length+' 行必需料':'缺料 '+gaps(check.status).length+' 行'}}</summary>
            <div class="supply-line supply-head"><span>物料</span><span>应需</span><span>可用签收</span><span>缺口</span></div>
            <div v-for="line in check.status.ready?check.status.rows:gaps(check.status)" :key="line.row" class="supply-line">
              <span>{{line.row+1}} · {{materialName(line.row)}}（{{line.unit}}）</span>
              <span>{{displayQuantity(line.required)}}</span><span>{{displayQuantity(line.available)}}</span>
              <b :class="{short:Number(line.shortage)>0}">{{displayQuantity(line.shortage)}}</b>
            </div>
          </details>
        </template>
      </article>
      <p v-if="tasks.length>1">可用签收已扣退仓，按实际核定优先、同类任务从上到下分配。</p>
    </section>
    <div class="plan-tools"><label>执行方编码／名称 <input v-model="query" maxlength="80" /></label><Button variant="outline" type="button" :disabled="busy" @click="search()">查本厂／外发资源</Button>
      <Button variant="outline" type="button" :disabled="busy || page <= 1" @click="search(page-1)">资源上一页</Button><Button variant="outline" type="button" :disabled="busy || page*50 >= total" @click="search(page+1)">资源下一页</Button>
    </div>
    <p v-if="error" role="alert">{{ error }}</p>
    <div class="plan-tools"><Button variant="outline" v-for="r in resources" :key="r.id" type="button" :disabled="receiptsLoading||!!receiptError" @click="add(r)">增加任务：{{ r.code }} · {{ r.data.name }} V{{ r.version }}</Button></div>
    <div class="plan-tools"><Button variant="outline" v-for="r in resources.filter(r => tasks.some(t => t.resource_id === r.id && t.resource_version !== r.version))" :key="r.id" type="button" @click="tasks.filter(t => t.resource_id === r.id).forEach(t => { t.resource_version = r.version })">采用 {{ r.data.name }} 最新资料／日历 V{{ r.version }}</Button></div>
    <p v-if="!tasks.length">先选择有效执行方，建立本厂或外发任务。</p>
    <label v-for="old in missingOriginalTasks" :key="old.task_id">取消原任务「{{ old.name }}」及前置要求的依据 <input v-model="removedTaskReasons[old.task_id]" required minlength="4" maxlength="500" /></label>
    <article v-for="(task, index) in tasks" :key="task.task_id" class="plan-task">
      <h4>执行任务 {{ index+1 }}</h4><label>任务名称 <input v-model="task.name" required maxlength="120" /></label>
      <p>执行方：{{ resourceFor(task)?.data.name ?? '请查询当前资料' }} · V{{ task.resource_version }}；更换执行方保留任务及前置要求，实际凭据须重新核对。</p>
      <div class="plan-tools"><Button variant="outline" v-for="r in resources" :key="r.id" type="button" :disabled="r.id === task.resource_id && r.version === task.resource_version" @click="replaceResource(task,r)">替换为：{{ r.data.name }} V{{ r.version }}</Button></div>
      <label>任务目标套数 <input v-model.number="task.target_sets" type="number" min="1" max="1000000000" step="1" required /></label>
      <label>计划日期依据 <select v-model="task.date_basis"><option value="estimated">提前预排（采购预计交期）</option><option value="actual">实际核定（实际领料与就绪）</option></select></label>
      <label>供数准备工作日 <input v-model.number="task.preparation_workdays" type="number" min="0" max="365" step="1" required /></label>
      <p>3 个工作日为默认建议，可按任务缩短或延长。大于 0 时就绪当天不计；0 天可在就绪当日供数，若为休息日顺延至下一工作日。提前预排与实际核定均采用本任务设置。</p>
      <template v-if="task.date_basis==='estimated'">
      <h4>当前裁剪必需料预计日期</h4>
      <p>按采购交期提前预排，预计到料不计入实际签收。</p>
      <ul><li v-for="b in data.batches" :key="`${b.row}-${b.purchase_reference}-${b.expected_date}`">采购需求行 {{ b.row+1 }}：{{ b.expected_date }} · {{ b.quantity }} · {{ b.purchase_reference }}</li></ul>
      <label v-for="material in task.materials" :key="material.row">{{ material.row+1 }} · {{ materialName(material.row) }} <input :value="material.expected_date ?? ''" type="date" @input="material.expected_date = ($event.target as HTMLInputElement).value || null" /></label>
      </template>
      <label v-if="executorChanged(task)">更换执行方后的实际凭据复核依据 <input v-model="task.resource_change_basis" maxlength="500" :required="!!(supply?.tasks[task.task_id]?.date || task.actual_prerequisite_date)" placeholder="填写该执行方的领料／前置凭据核对依据" /></label>
      <label><input v-model="task.prerequisite_required" type="checkbox" />本任务需要贴合／捆条等前置工序</label>
      <label v-if="!task.prerequisite_required">取消原前置工序的核对依据（原任务有要求时必填） <input v-model="task.prerequisite_change_reason" maxlength="500" /></label>
      <label>贴合／捆条等前置工序预计就绪 <input :value="task.prerequisite_date ?? ''" type="date" @input="task.prerequisite_date = ($event.target as HTMLInputElement).value || null" /></label>
      <label>前置工序说明 <input v-model="task.prerequisite_basis" maxlength="500" /></label>
      <template v-if="task.date_basis === 'actual'">
        <label>前置工序实际就绪日期 <input :value="task.actual_prerequisite_date ?? ''" type="date" @input="task.actual_prerequisite_date = ($event.target as HTMLInputElement).value || null" /></label>
        <label>前置工序实际就绪凭据 <input v-model="task.actual_prerequisite_reference" maxlength="500" :required="!!task.actual_prerequisite_date" /></label>
        <p>原计划涉及贴合／捆条等前置工序时，须补齐实际就绪凭据。核定日变化后请调整下方日计划，发布后保留原基准及历史。</p>
      </template>
      <h4>每日计划供数（完整套数）</h4>
      <CuttingDailyPlanTools :task="task" :calendar="calendarFor(task)" :sources="tasks" />
      <div v-for="(day, i) in task.days" :key="i" class="plan-tools"><label>生产日期 <input v-model="day.day" type="date" required /></label><label>计划套数 <input v-model.number="day.sets" type="number" min="1" max="1000000000" step="1" required /></label><Button variant="outline" type="button" @click="task.days.splice(i, 1)">移除此日</Button></div>
      <div class="plan-tools"><Button variant="outline" type="button" @click="task.days.push({ day: '', sets: 1 })">增加日计划</Button><Button variant="outline" type="button" @click="remove(index)">移除任务</Button></div>
      <p>只有当前裁剪必需料参与最早供数推算，其他辅料仍在采购交期区跟进。日历、工作日及数量由服务端核对；保存后查看计算完成期。未排足显示“计划未排完”。</p>
    </article>
  </section>
</template>
<style scoped>
.supply {border:1px solid var(--border);border-radius:var(--radius);padding:12px 16px;min-width:0;overflow-wrap:anywhere}
.supply header,.supply-result {display:flex;align-items:center;flex-wrap:wrap;gap:6px 14px}
.supply header {justify-content:space-between}
.supply article {margin-top:8px}
.supply-result strong {padding:4px 10px;border-radius:6px;background:var(--accent);color:var(--primary)}
.supply .short {color:var(--destructive)}
.supply-result strong.short {background:color-mix(in srgb,var(--destructive) 8%,var(--card))}
.supply-result span,.supply p,.supply-head {color:var(--muted-foreground);font-size:13px}
.supply p,.supply details {margin-top:8px}
.supply summary {cursor:pointer;font-size:14px;font-weight:600}
.supply-line {display:grid;grid-template-columns:2fr repeat(3,minmax(72px,0.55fr));gap:8px;align-items:center;padding:7px 0;border-bottom:1px solid var(--border);font-size:13px;font-variant-numeric:tabular-nums}
.supply-line>:not(:first-child){text-align:right}
@media(max-width:600px){
 .supply{padding:10px}
 .supply-line {grid-template-columns:repeat(3,minmax(0,1fr))}
 .supply-line>:first-child {grid-column:1/-1}
 .supply-head>:first-child {display:none}
 .supply-line>:not(:first-child){text-align:left}
}
.plan-task { border: 1px solid var(--border); padding: 16px; border-radius: var(--radius); margin-top: 16px; display: grid; gap: 16px; min-width: 0; }
.plan-tools { display: flex; align-items: end; flex-wrap: wrap; gap: 12px; margin: 12px 0; }
</style>
