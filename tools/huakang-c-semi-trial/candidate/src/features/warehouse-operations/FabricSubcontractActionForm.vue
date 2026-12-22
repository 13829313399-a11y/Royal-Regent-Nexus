<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { fabricCustomerLabel, fabricQuantity } from './fabricDisplay'
import { Button } from '@/components/ui/button'
import { actionLabels, stageLabels, warehouseDay, batchLabel, type Stage, type SubOrder, type SubWorkspace } from '@/api/fabricSubcontract'
import { remaining, sendableSubcontractInputs } from './operations'
import WarehouseLocationPicker from './WarehouseLocationPicker.vue'

const props = defineProps<{ data: SubWorkspace; order: SubOrder; stage: Stage; original?: string; locked: boolean }>()
const emit = defineEmits<{ save: [path: string, body: Record<string, unknown>]; cancel: [] }>()
const target = ref(''), qty = ref(''), date = ref(warehouseDay()), voucher = ref(''), location = ref('')
const lot = ref(''), roll = ref(''), recipient = ref(''), destination = ref(''), reason = ref('')
const countNow = ref(true), differentQuantity = ref(false), countedQty = ref('')
const immediateReceipt = computed(() => props.stage === 'DELIVER' && countNow.value)
const receiptFields = computed(() => props.stage === 'RECEIVE' || immediateReceipt.value)
const needsWarehouse = computed(() => receiptFields.value || props.stage === 'RAW_RETURN')
const receivedQuantity = computed(() => differentQuantity.value ? countedQty.value : qty.value)
const quantityPattern = '[0-9]{1,12}(?:[.][0-9]{1,6})?'
const validQuantity = new RegExp('^' + quantityPattern + '$')
const shortOutputs = computed(() => props.order.outputs.filter(line => Number(line.outstanding) > 0))
const pendingCount = computed(() => props.order.outputs.some(line => Number(line.uncounted) > 0))
const targetEvent = computed(() => props.order.events.find(event => event.id === target.value))
const earliestDay = computed(() => props.stage === 'CLOSE' ? props.order.events.reduce(
  (day, event) => event.business_date > day ? event.business_date : day, props.order.business_date)
  : targetEvent.value?.business_date ?? props.order.business_date)
const closeBlocked = computed(() => props.stage === 'CLOSE' && (!!props.order.closure ||
  pendingCount.value || (shortOutputs.value.length > 0 && !reason.value)))
const countError = computed(() => {
  if (!immediateReceipt.value || !differentQuantity.value || !validQuantity.test(countedQty.value) || !validQuantity.test(qty.value)) return ''
  if (Number(countedQty.value) === 0) return '实收为零时，请选「先记到货」。'
  if (remaining(qty.value, countedQty.value).startsWith('-')) return '实收数量超过本次送货数量，请核对。'
  return ''
})
const choices = computed<{ id: string; label: string; max: string; unit: string; hint?: string }[]>(() => {
  const o = props.order
  switch (props.stage) {
    case 'CLOSE': case 'SOURCE': return [{ id:o.id, label:o.id, max:'', unit:'' }]
    case 'SELECT': return props.data.stock.filter(b => !o.inputs.some(i => i.id === b.id)).map(b => ({id:b.id, label:batchLabel(b), max:'', unit:b.unit}))
    case 'ADD_INPUT': return o.inputs.map(b => ({ id:b.id, label:batchLabel(b), max:'', unit:b.unit }))
    case 'SEND': return sendableSubcontractInputs(o.inputs, props.data.stock).map(({batch, max}) => ({id:batch.id, label:batchLabel(batch), max, unit:batch.unit}))
    case 'RAW_RETURN': return o.events.filter(e => e.kind === 'SEND' && !e.voided && Number(e.returnable) > 0)
      .map(e => ({ id:e.id, label:[e.voucher, e.batch ? batchLabel(e.batch) : e.item_name, e.business_date].join(' · '), max:e.returnable!, unit:e.unit }))
    case 'REWORK': return (o.rework_batches ?? []).filter(b => Number(b.rework_limit) > 0)
      .map(b => ({ id:b.id, label:[batchLabel({...b, available:undefined}), '现存 '+b.available+' '+b.unit,
        b.quality_status === 'HOLD' ? '暂停出库' : b.quality_status === 'REJECTED' ? '不合格' : ''].filter(Boolean).join(' · '),
        max:b.rework_limit, unit:b.unit, hint:Number(remaining(b.available, b.rework_limit)) > 0
          ? `现存 ${fabricQuantity(b.available)} ${b.unit} · 最多可退厂 ${fabricQuantity(b.rework_limit)} ${b.unit}` : undefined }))
    case 'DELIVER': return o.outputs.filter(r => Number(r.undelivered)>0).map(r => ({id:r.id, label:r.item_code+' · '+r.item_name, max:r.undelivered, unit:r.unit}))
    case 'ISSUE': return o.batches.map(b => ({id:b.id, label:batchLabel(b), max:b.available!, unit:b.unit}))
    case 'RECEIVE': case 'SIGN': return o.events.filter(e => e.kind === (props.stage === 'RECEIVE' ? 'DELIVER' : 'SEND') && !e.voided && Number(e.remaining)>0)
      .map(e => ({id:e.id, label:e.voucher+' · '+e.item_name+' · '+e.business_date, max:e.remaining!, unit:e.unit}))
    case 'VOID': return o.events.filter(e => !e.voided && !['SELECT','VOID','SOURCE'].includes(e.kind) && (!o.closure || e.kind === 'CLOSE' || e.kind === 'ISSUE')).map(e => ({id:e.id, label:stageLabels[e.kind]+' · '+e.voucher+' · '+e.item_name, max:e.quantity, unit:e.unit}))
  }
})
const chosen = computed(() => choices.value.find(v => v.id === target.value))
const quantityError = computed(() => {
  if (!validQuantity.test(qty.value)) return ''
  if (Number(qty.value) === 0) return '本次数量必须大于零。'
  if (!chosen.value?.max || !remaining(chosen.value.max, qty.value).startsWith('-')) return ''
  if (props.stage === 'SEND') return '发料数量超过该批当前可发量。'
  if (props.stage === 'RAW_RETURN') return '退回数量超过该笔实发的可退量。'
  if (props.stage === 'REWORK') return '超过该批最多可退厂数量。盘盈不计入可退厂上限。'
  return '本次数量超过该明细可办理的余量。'
})
const output = computed(() => {
  const outputId = props.stage === 'DELIVER' ? target.value : props.order.events.find(e => e.id === target.value)?.target_id
  return props.order.outputs.find(row => row.id === outputId)
})
const locationCategory = computed(() => props.stage === 'RAW_RETURN'
  ? targetEvent.value?.batch?.material_category || props.order.inputs.find(line => line.id === targetEvent.value?.target_id)?.material_category || ''
  : output.value?.material_category)
const previouslyCounted = computed(() => props.stage === 'RECEIVE' && props.order.events.some(event =>
  event.kind === 'RECEIVE' && event.target_id === target.value && !event.voided))
watch(() => [props.stage,props.original], () => {target.value=props.original || choices.value[0]?.id || ''}, { immediate:true })
watch(target, () => {
  qty.value=''; countedQty.value=''; differentQuantity.value=false; location.value=''; lot.value=''; roll.value=''
  if (props.stage === 'RECEIVE') {
    const delivery = props.order.events.find(event => event.id === target.value)
    voucher.value = previouslyCounted.value ? '' : delivery?.voucher || ''
  }
}, { immediate:true })
const targetLabel: Record<Stage,string> = { SELECT:'库存批次', ADD_INPUT:'已选原料批次', SEND:'计划原料批次', RAW_RETURN:'原料实发凭证', REWORK:'返工回仓批次', SIGN:'原料实发凭证', DELIVER:'计划产物', RECEIVE:'送达批次', ISSUE:'可领回仓批次', VOID:'原凭证', SOURCE:'当前委外单', CLOSE:'当前委外单' }
const quantityLabels: Partial<Record<Stage,string>> = { ADD_INPUT:'追加计划量', RAW_RETURN:'退回数量', REWORK:'退厂返工数量', DELIVER:'送货数量', RECEIVE:'本次实收' }
const voucherLabels: Partial<Record<Stage,string>> = { RAW_RETURN:'退料凭证号', REWORK:'退修凭证号', ISSUE:'部门来单号', SOURCE:'来源单号', DELIVER:'送货单号', RECEIVE:'本次点收凭证号' }
const validNewAction = computed(() => {
  if (!['ADD_INPUT','RAW_RETURN','REWORK'].includes(props.stage)) return true
  return validQuantity.test(qty.value) && !!date.value && (props.stage === 'ADD_INPUT' || !!voucher.value)
    && (props.stage !== 'REWORK' || !!reason.value)
})
function submit() {
  if (!chosen.value || props.locked || closeBlocked.value || countError.value || quantityError.value || !validNewAction.value || (needsWarehouse.value && !location.value)) return
  emit('save', '/orders/'+props.order.id+'/actions', {kind:immediateReceipt.value ? 'DELIVER_AND_RECEIVE' : props.stage, target_id:target.value,
    ...(immediateReceipt.value ? {received_quantity:receivedQuantity.value} : {}),
    quantity:['VOID','SOURCE','CLOSE'].includes(props.stage) ? null : qty.value, business_date:date.value, voucher:voucher.value,
    location_id:needsWarehouse.value ? location.value : '', lot:receiptFields.value ? lot.value : '', roll_no:receiptFields.value ? roll.value : '',
    recipient:recipient.value, destination:destination.value, reason:reason.value})
}
</script>
<template>
  <form class="sub-card sub-action" @submit.prevent="submit">
    <header class="sub-head"><h3>{{ actionLabels[stage] }}</h3><Button type="button" variant="ghost" :disabled="locked" @click="emit('cancel')">收起</Button></header>
    <fieldset :disabled="locked"><div class="sub-grid">
      <label v-if="stage !== 'CLOSE'">{{ targetLabel[stage] }}<select v-model="target" required><option value="">请选择</option><option v-for="c in choices" :value="c.id" :key="c.id">{{ c.label }}</option></select></label>
      <label v-if="!['CLOSE','VOID','SOURCE'].includes(stage)">{{ quantityLabels[stage] || '本次数量' }}{{ chosen ? '（'+chosen.unit+'）' : '' }}<input v-model="qty" type="text" inputmode="decimal" :pattern="quantityPattern" :aria-invalid="!!quantityError" required /><small v-if="chosen?.max">{{ chosen.hint ?? `本次最多 ${fabricQuantity(chosen.max)} ${chosen.unit}` }}</small></label>
      <label>{{ stage === 'CLOSE' ? '结单日期' : '业务日期' }}<input v-model="date" type="date" required :min="earliestDay" :max="warehouseDay()" /></label>
      <label v-if="!['SELECT','ADD_INPUT','CLOSE'].includes(stage)">{{ voucherLabels[stage] || '凭证号' }}<input v-model.trim="voucher" maxlength="128" required /><small v-if="previouslyCounted">此批已点收过，请填写本次点收凭证。</small></label>
      <label v-if="stage === 'ADD_INPUT' || stage === 'RAW_RETURN'">{{ stage === 'ADD_INPUT' ? '追加原因（选填）' : '退回原因（选填）' }}<input v-model.trim="reason" maxlength="255" /></label>
      <label v-if="stage === 'REWORK'">退修原因（必填）<input v-model.trim="reason" required maxlength="255" /></label>
      <label v-if="stage === 'CLOSE'">{{ shortOutputs.length ? '少回原因' : '结单备注（选填）' }}<input v-model.trim="reason" :required="shortOutputs.length > 0" maxlength="255" /></label>
      <template v-if="stage === 'ISSUE'"><label>领料部门<input v-model.trim="recipient" required maxlength="128" /></label><label>实际去向<input v-model.trim="destination" required maxlength="128" /></label></template>
      <label v-if="stage === 'VOID'">更正原因<input v-model.trim="reason" required maxlength="255" /></label>
    </div>
    <template v-if="stage === 'CLOSE'">
      <p v-if="pendingCount" class="sub-note" role="status">还有已到货的布待点收，请核对到货和实收数量后再结单。</p>
      <ul v-else-if="shortOutputs.length"><li v-for="line in shortOutputs" :key="line.id">{{ line.item_name }} · 应回 {{ fabricQuantity(line.planned) }} {{ line.unit }}，实收 {{ fabricQuantity(line.received) }} {{ line.unit }}，确认余下 {{ fabricQuantity(line.outstanding) }} {{ line.unit }} 不再追收。</li></ul>
    </template>
    <fieldset v-if="stage === 'DELIVER'" class="sub-receipt-options"><legend>本次怎么收</legend>
      <div class="sub-checks"><label><input v-model="countNow" type="radio" name="count-timing" :value="true" />当场点收</label>
        <label><input v-model="countNow" type="radio" name="count-timing" :value="false" />先记到货</label></div>
    </fieldset>
    <template v-if="needsWarehouse">
      <div class="sub-grid sub-receipt-fields">
        <div><span>回仓仓位</span><WarehouseLocationPicker :key="target" v-model="location" :locations="data.locations" :category="locationCategory" label="回仓仓位" /></div>
        <label v-if="receiptFields">批次 / 缸号{{ output?.material_category === 'FABRIC' ? '' : '（选填）' }}<input v-model.trim="lot" :required="output?.material_category === 'FABRIC'" maxlength="128" /></label>
        <label v-if="receiptFields">卷号（选填）<input v-model.trim="roll" maxlength="128" /></label>
        <p v-if="receiptFields">客户名称 · {{ fabricCustomerLabel(order.customer_name) }}</p>
      </div>
      <div v-if="immediateReceipt" class="sub-checks"><label><input v-model="differentQuantity" type="checkbox" />实收与送货数量不同</label></div>
      <div v-if="immediateReceipt && differentQuantity" class="sub-grid sub-counted-qty">
        <label>实际点收数量{{ chosen ? '（'+chosen.unit+'）' : '' }}<input v-model="countedQty" type="text" inputmode="decimal" :pattern="quantityPattern" required :aria-invalid="!!countError" /></label>
      </div>
      <p v-if="countError" role="alert" class="sub-error">{{ countError }}</p>
    </template>
    <p v-if="!choices.length" role="status" class="sub-note">本单暂时没有可办理这一步的明细。</p>
    <p v-if="stage === 'VOID' && targetEvent && ['ADD_INPUT','RAW_RETURN','REWORK'].includes(targetEvent.kind)" class="sub-note">整笔更正 {{ stageLabels[targetEvent.kind] }} {{ fabricQuantity(targetEvent.quantity) }} {{ targetEvent.unit }}</p>
    <p v-if="quantityError" role="alert" class="sub-error">{{ quantityError }}</p>
    <footer><Button type="submit" :disabled="!chosen || !!closeBlocked || !!countError || !!quantityError || !validNewAction || (needsWarehouse && !location)">{{ receiptFields ? '确认入库' : stage === 'DELIVER' ? '确认到货，稍后点收' : stage === 'CLOSE' ? '确认结单' : '确认'+actionLabels[stage] }}</Button>
      <small v-if="immediateReceipt && validQuantity.test(receivedQuantity) && !countError">本次入库 {{ receivedQuantity }} {{ chosen?.unit }}</small>
      <small v-if="stage === 'DELIVER' && !countNow">仅登记送货数量，点收后再入库。</small>
    </footer></fieldset>
  </form>
</template>
