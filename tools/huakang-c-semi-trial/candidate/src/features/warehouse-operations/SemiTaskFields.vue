<script setup lang="ts">
import { watch } from 'vue'
import { Button } from '@/components/ui/button'
import type { WarehouseDocument, WarehouseDocumentInput } from '@/api/warehouseOperations'
import type { SemiMasterRecord } from '@/api/semiMaster'
import { semiVoucher } from './semiPresentation'
import SemiMasterChoice from './SemiMasterChoice.vue'

const draft = defineModel<WarehouseDocumentInput>({ required: true })
const props=defineProps<{ releases: WarehouseDocument[]; products: SemiMasterRecord[]; units: SemiMasterRecord[];
  states: SemiMasterRecord[]; partners: SemiMasterRecord[]; canAdd: boolean; disabled: boolean; linked: boolean }>()
watch(()=>draft.value.task_origin,kind=>{if(kind==='EXTERNAL'){draft.value.semi_processor_id='';draft.value.counterparty='';draft.value.planned_inputs=[{item_code:'',process_state:'',unit:'',quantity:''}]}else{draft.value.semi_processor_id='';delete draft.value.planned_inputs;draft.value.counterparty=''}})
function pickProcessor(){draft.value.counterparty=props.partners.find(p=>p.id===draft.value.semi_processor_id)?.name||''}
watch(()=>[draft.value.task_origin,draft.value.counterparty,props.partners],()=>{
 if(draft.value.task_origin!=='INTERNAL'||draft.value.semi_processor_id||!draft.value.counterparty)return
 const matches=props.partners.filter(p=>p.partner_type==='INTERNAL_WORKSHOP'&&p.name===draft.value.counterparty)
 if(matches.length===1)draft.value.semi_processor_id=matches[0]!.id
},{deep:true})
const emit = defineEmits<{ release: []; editLine: []; add: [kind: SemiMasterRecord['kind']]; product: [record: SemiMasterRecord] }>()
</script>

<template>
  <fieldset class="warehouse-operation-fields semi-task-fields" :disabled="disabled">
    <label>加工类型<select v-model="draft.task_origin" required aria-label="加工类型"><option :value="undefined">请选择</option><option value="INTERNAL">内部加工</option><option value="EXTERNAL">外发原单</option></select></label>
    <label v-if="releases.length || draft.task_origin==='EXTERNAL'" class="semi-task-release">关联放产明细{{ draft.task_origin==='EXTERNAL' ? '（必填）' : '（选填）' }}
      <select v-model="draft.release_id" aria-label="关联放产明细" :required="draft.task_origin==='EXTERNAL'" :disabled="linked" @change="emit('release')">
        <option value="">独立加工任务</option>
        <option v-for="row in releases" :key="row.id" :value="row.id">{{ row.data.production_no }} · {{ row.data.part }} · {{ row.data.label_code || '无布标' }} · {{ semiVoucher(row.data.source_no) || '原放产单' }} / {{ row.data.source_line }}</option>
      </select>
    </label>
    <label>业务日期<input v-model="draft.business_date" type="date" required aria-label="业务日期" /></label>
    <label>加工单 / 来源单号<input v-model.trim="draft.source_no" required maxlength="128" aria-label="来源单号" /></label>
    <label v-if="draft.task_origin==='EXTERNAL'">外发加工方<select v-model="draft.semi_processor_id" required aria-label="外发加工方" @change="pickProcessor"><option value="">请选择</option><option v-for="party in partners.filter(p=>p.partner_type==='EXTERNAL_PROCESSOR')" :key="party.id" :value="party.id">{{ party.code }} · {{ party.name }}</option></select></label>
    <label v-else>内部加工方<select v-model="draft.semi_processor_id" required aria-label="往来单位" @change="pickProcessor"><option value="">请选择内部加工方</option><option v-for="party in partners.filter(p=>p.partner_type==='INTERNAL_WORKSHOP')" :key="party.id" :value="party.id">{{party.code}} · {{party.name}}</option></select><Button v-if="canAdd" variant="outline" type="button" @click="emit('add', 'PARTNER')">新增往来单位</Button><small v-if="draft.counterparty&&!draft.semi_processor_id">放产资料建议：{{draft.counterparty}}，请先选择已建档的内部加工方身份。</small></label>
    <SemiMasterChoice v-model="draft.item_code" label="产品编码" accessible-label="物料产品编码" :options="products" :can-add="canAdd" by-code required @add="emit('add', 'PRODUCT')" @picked="emit('product', $event)" />
    <label>产出名称规格<input v-model.trim="draft.item_name" required maxlength="255" aria-label="名称规格" /></label>
    <SemiMasterChoice v-model="draft.process_state" label="计划产出加工状态" accessible-label="加工状态" :options="states" :can-add="canAdd" :maxlength="64" required @add="emit('add', 'PROCESS_STATE')" />
    <SemiMasterChoice v-model="draft.unit" label="原单位" :options="units" :can-add="canAdd" :maxlength="32" required @add="emit('add', 'UNIT')" />
    <label>计划产出数量<input v-model.trim="draft.quantity" inputmode="decimal" required aria-label="本次数量" /></label>
    <label>加工工序 / 返工说明<input v-model.trim="draft.purpose" required maxlength="255" aria-label="用途工序" /></label>
    <label>要求回期{{ draft.task_origin==='EXTERNAL'?'（必填）':'（选填）' }}<input v-model="draft.due_date" type="date" :required="draft.task_origin==='EXTERNAL'" aria-label="要求回货日期" /></label>
    <template v-if="draft.task_origin==='EXTERNAL'">
      <label>原单来源行<input v-model.trim="draft.source_line" required aria-label="外发原单行号" /></label>
      <label>原单版本<input v-model.trim="draft.source_version" required aria-label="外发原单版本" /></label>
      <div class="semi-task-release"><h3>原料计划（原单位，不扣库存）</h3>
        <div v-for="(line,index) in draft.planned_inputs" :key="index" class="warehouse-operation-fields semi-task-fields">
          <label>原料码<input v-model.trim="line.item_code" required :aria-label="'投入原料码'+(index+1)" /></label>
          <label>原料加工状态<input v-model.trim="line.process_state" required :aria-label="'投入状态'+(index+1)" /></label>
          <label>原单位<input v-model.trim="line.unit" required :aria-label="'投入单位'+(index+1)" /></label>
          <label>计划量<input v-model.trim="line.quantity" inputmode="decimal" required :aria-label="'投入计划量'+(index+1)" /></label>
          <Button type="button" variant="outline" :disabled="(draft.planned_inputs?.length||0)<=1" @click="draft.planned_inputs?.splice(index,1)">移除</Button>
        </div>
        <Button type="button" variant="outline" @click="draft.planned_inputs?.push({item_code:'',process_state:'',unit:'',quantity:''})">增加原料明细</Button>
      </div>
    </template>
    <details class="semi-task-more">
      <summary>更多资料</summary>
      <div>
        <label v-if="draft.task_origin!=='EXTERNAL'">纸单行号<input v-model.trim="draft.source_line" required maxlength="128" aria-label="纸单行号" @input="emit('editLine')" /></label>
        <label v-if="!draft.release_id">生产 / 放产单号（选填）<input v-model.trim="draft.production_no" maxlength="128" aria-label="生产放产单号" /></label>
        <label class="semi-task-notes">业务依据 / 备注（选填）<textarea v-model.trim="draft.reason" maxlength="1000" rows="2" aria-label="业务依据" /></label>
      </div>
    </details>
  </fieldset>
</template>

<style scoped>
.warehouse-operation-fields.semi-task-fields, .semi-task-more > div { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 14px 16px; }
.semi-task-fields { border: 0; }
.semi-task-release, .semi-task-more, .semi-task-notes { grid-column: 1 / -1; }
.semi-task-fields label { display: grid; align-content: start; gap: 6px; font-size: 13px; }
.semi-task-fields label > :is(input, select, textarea) {
  min-width: 0; min-height: 40px; padding: 6px 10px; border: 1px solid var(--input); border-radius: var(--radius);
  color: var(--foreground); background: var(--card);
}
.semi-task-fields label > :is(input, select, textarea):focus-visible { outline: 2px solid var(--ring); outline-offset: 1px; }
.semi-task-more { border-top: 1px solid var(--border); padding-top: 8px; }
.semi-task-more summary { width: fit-content; min-height: 30px; cursor: pointer; color: var(--primary); font-size: 13px; }
.semi-task-more > div { margin-top: 8px; }
@media (max-width: 760px) {
  .warehouse-operation-fields.semi-task-fields, .semi-task-more > div { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 480px) {
  .warehouse-operation-fields.semi-task-fields, .semi-task-more > div { grid-template-columns: minmax(0, 1fr); }
}
</style>
