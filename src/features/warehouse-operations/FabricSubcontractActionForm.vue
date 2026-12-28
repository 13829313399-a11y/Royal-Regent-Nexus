<script setup lang="ts">
import { departmentLinks, useReasonNames, uniqueNames, useRecipients } from './fabricCatalog'
import { computed, ref, watch, useId } from 'vue'
import { fabricCustomerLabel, fabricQuantity } from './fabricDisplay'
import { Button } from '@/components/ui/button'
import { actionLabels, stageLabels, warehouseDay, batchLabel, subcontractReturnable, type RawAllocation, type Stage, type SubOrder, type SubPackage, type SubWorkspace } from '@/api/fabricSubcontract'
import { engineeringRolls, remaining, sendableSubcontractInputs, subcontractNeedsSupply } from './operations'
import { isPrice, isRollCount, pricePattern, rollsPattern } from './fabricSubcontractPrices'
import { receiptQuantity } from './receiptQuantities'
import WarehouseLocationPicker from './WarehouseLocationPicker.vue'
import FabricSubcontractReceiptAllocation from './FabricSubcontractReceiptAllocation.vue'
import FabricSubcontractPackaging from './FabricSubcontractPackaging.vue'

const props = defineProps<{ data: SubWorkspace; order: SubOrder; stage: Stage; original?: string; locked: boolean }>()
const emit = defineEmits<{ save: [path: string, body: Record<string, unknown>]; cancel: [] }>()
const listId = useId()
const { units, people } = useRecipients(() => props.stage === 'ISSUE')
const past = computed(() => departmentLinks(props.data.orders))
const departmentNames = computed(() => uniqueNames([...units.value, ...past.value.map(e => e.department)]))
const destinations = computed(() => {
  const linked = past.value.filter(e => !recipient.value || e.department === recipient.value)
  const other = people.value.filter(name => !units.value.includes(name) && !past.value.some(e => e.destination === name))
  const prefix = recipient.value.replace(/部$/, '')
  const related = prefix ? other.filter(name => name.startsWith(prefix)) : []
  return uniqueNames([...linked.map(e => e.destination), ...related, ...other])
})
const pages: Record<string, string> = { RAW_RETURN:'raw', REWORK:'rework', CLOSE:'close', VOID:'sub_void' }
const { names: reasons } = useReasonNames(() => pages[props.stage] ?? '')
const target = ref(''), qty = ref(''), date = ref(warehouseDay()), voucher = ref(''), location = ref('')
const lot = ref(''), roll = ref(''), recipient = ref(''), destination = ref(''), reason = ref('')
const allocations = ref<RawAllocation[]>([]), packaging = ref<SubPackage[]>([]), reworkId = ref('')
const weighted = ref(false), billingQuantity = ref(''), responsibility = ref(''), repairPrice = ref(''), feeReason = ref('')
const countNow = ref(true), differentQuantity = ref(false), countedQty = ref('')
const immediateReceipt = computed(() => props.stage === 'DELIVER' && countNow.value)
const receiptFields = computed(() => props.stage === 'RECEIVE' || immediateReceipt.value)
const needsWarehouse = computed(() => receiptFields.value || props.stage === 'RAW_RETURN')
const receivedQuantity = computed(() => differentQuantity.value ? countedQty.value : qty.value)
const quantityPattern = '[0-9]{1,12}(?:[.][0-9]{1,6})?'
const validQuantity = new RegExp('^' + quantityPattern + '$')
const shortOutputs = computed(() => props.order.outputs.filter(line => Number(line.outstanding) > 0))
const pendingLoss = computed(() => props.order.loss_approvals?.some(item => item.status === 'PENDING'))
const remainingRaw = computed(() => props.order.events.some(row => !row.voided
  && (row.kind === 'REWORK' && Number(row.remaining) > 0
    || row.kind === 'SEND' && Number(row.unallocated) > 0
      && (props.order.trace_attribution || props.order.events.some(event => !event.voided && event.allocations?.length)))))
const normalLoss = ref(false)
const needsLossApproval = computed(() => shortOutputs.value.length > 0 || remainingRaw.value || normalLoss.value)
const pendingCount = computed(() => props.order.outputs.some(line => Number(line.uncounted) > 0))
const targetEvent = computed(() => props.order.events.find(event => event.id === target.value))
const batchFields = computed(() => receiptFields.value || (props.stage === 'RAW_RETURN' && !!targetEvent.value?.cutover))
const earliestDay = computed(() => props.stage === 'CLOSE' ? props.order.events.reduce(
  (day, event) => event.business_date > day ? event.business_date : day, props.order.business_date)
  : targetEvent.value?.business_date ?? props.order.business_date)
const closeBlocked = computed(() => props.stage === 'CLOSE' && (!!props.order.closure ||
  pendingLoss.value || pendingCount.value || (needsLossApproval.value && !reason.value)))
const countError = computed(() => {
  if (!immediateReceipt.value || !differentQuantity.value || !validQuantity.test(countedQty.value) || !validQuantity.test(qty.value)) return ''
  if (Number(countedQty.value) === 0) return '实收为零时，请选「先记到货」。'
  if (remaining(qty.value, countedQty.value).startsWith('-')) return '实收数量超过本次送货数量，请核对。'
  return ''
})
const picking = computed(() => props.stage === 'SEND' && !!props.order.requirements)
const requirement = computed(() => picking.value ? props.order.requirements?.find(m => m.id === props.original) : undefined)
const choices = computed<{ id: string; label: string; max: string; unit: string; hint?: string }[]>(() => {
  const o = props.order
  switch (props.stage) {
    case 'CLOSE': case 'SOURCE': return [{ id:o.id, label:o.id, max:'', unit:'' }]
    case 'SELECT': case 'ADD_INPUT': return []
    case 'SEND': {
      if (!subcontractNeedsSupply(o)) return []
      const rolls = picking.value ? engineeringRolls(o, props.data.stock, props.original)
        : sendableSubcontractInputs(o.inputs, props.data.stock)
      return rolls.map(({batch, max}) => ({
        id:batch.id, max, unit:batch.unit,
        label: picking.value ? [batch.roll_no && '卷 ' + batch.roll_no, batch.lot && '缸 ' + batch.lot,
          batch.location, '可用 ' + fabricQuantity(batch.available!) + ' ' + batch.unit].filter(Boolean).join(' · ') : batchLabel(batch),
      }))
    }
    case 'RAW_RETURN': return o.events.filter(e => e.kind === 'SEND' && !e.voided && Number(subcontractReturnable(e)) > 0)
      .map(e => ({ id:e.id, label:[e.voucher, e.batch ? batchLabel(e.batch) : e.item_name, e.business_date].join(' · '),
        max:subcontractReturnable(e)!, unit:e.unit }))
    case 'REWORK': return (o.rework_batches ?? []).filter(b => Number(b.rework_limit) > 0)
      .map(b => ({ id:b.id, label:[batchLabel({...b, available:undefined}), '现存 '+b.available+' '+b.unit,
        b.quality_status === 'HOLD' ? '暂停出库' : b.quality_status === 'REJECTED' ? '不合格' : ''].filter(Boolean).join(' · '),
        max:b.rework_limit, unit:b.unit, hint:Number(remaining(b.available, b.rework_limit)) > 0
          ? `现存 ${fabricQuantity(b.available)} ${b.unit} · 最多可退厂 ${fabricQuantity(b.rework_limit)} ${b.unit}` : undefined }))
    case 'DELIVER': return o.outputs.filter(r => Number(r.undelivered)>0).map(r => ({id:r.id, label:r.item_code+' · '+r.item_name, max:r.undelivered, unit:r.unit}))
    case 'ISSUE': return o.batches.map(b => ({id:b.id, label:batchLabel(b), max:b.available!, unit:b.unit}))
    case 'RECEIVE': case 'SIGN': return o.events.filter(e => e.kind === (props.stage === 'RECEIVE' ? 'DELIVER' : 'SEND') && !e.voided && Number(e.remaining)>0)
      .map(e => ({id:e.id, label:e.voucher+' · '+e.item_name+' · '+e.business_date, max:e.remaining!, unit:e.unit}))
    case 'VOID': return o.events.filter(e => !e.voided && !e.cutover && !['SELECT','VOID','SOURCE'].includes(e.kind) && (!o.closure || e.kind === 'CLOSE' || e.kind === 'ISSUE')).map(e => ({id:e.id, label:stageLabels[e.kind]+' · '+e.voucher+' · '+e.item_name, max:e.quantity, unit:e.unit}))
  }
})
const fixed = computed(() => !picking.value && !!props.original && ['SEND','ISSUE','RECEIVE','DELIVER'].includes(props.stage))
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
const actual = computed(() => immediateReceipt.value ? receivedQuantity.value : qty.value)
const tracedReceipt = computed(() => receiptFields.value && (props.order.fee_version || props.order.process === '贴合') && props.order.trace_attribution !== false && !!output.value)
const repairReceipts = computed(() => receiptFields.value && !tracedReceipt.value && output.value
  ? props.order.events.filter(event => event.kind === 'REWORK' && !event.voided && event.output_id === output.value?.id
    && event.business_date <= date.value && Number(event.remaining) > 0) : [])
const matchedRepair = computed(() => props.order.events.find(event => event.kind === 'REWORK' && event.id === reworkId.value))
const billRolls = computed(() => receiptFields.value && output.value?.pricing?.unit === '匹' &&
  !(matchedRepair.value?.rework_unit_price != null && Number(matchedRepair.value.rework_unit_price) === 0))
const repairTerms = computed(() => props.stage === 'REWORK' && !!props.order.fee_version)
const feeReady = computed(() => (!billRolls.value || isRollCount(billingQuantity.value)) &&
  (!repairTerms.value || (!!responsibility.value
    && (responsibility.value !== 'SHARED' || !!repairPrice.value)
    && (!repairPrice.value || (isPrice(repairPrice.value) && !!feeReason.value)))))
const receiptCustomer = computed(() => {
  if (reworkId.value) return fabricCustomerLabel(repairReceipts.value.find(e => e.id === reworkId.value)?.batch?.customer_name)
  // The current owner can differ from the one at the selected business date.
  if (props.order.events.some(e => e.business_date > date.value &&
    ['SEND', 'RAW_RETURN', 'CUTOVER_RAW_RETURN', 'VOID'].includes(e.kind))) return '按点收日的净发原料确定'
  return fabricCustomerLabel(props.order.customer_name)
})
const mayPack = computed(() => props.order.process === '捆条' &&
  (props.stage === 'SEND' ? chosen.value?.unit === '码' : receiptFields.value && output.value?.unit === '码'))
const allocationError = computed(() => {
  if (!tracedReceipt.value || reworkId.value || weighted.value || !allocations.value.length || !receiptQuantity(actual.value)) return ''
  if (allocations.value.some(row => !receiptQuantity(row.quantity) || receiptQuantity(row.output_quantity) === undefined))
    return '请填写已选原料的实际投入与成品分摊数量。'
  const total = allocations.value.reduce((sum, row) => sum + (receiptQuantity(row.output_quantity) ?? 0n), 0n)
  return total === receiptQuantity(actual.value) ? '' : '成品分摊合计须等于本次实收数量。'
})
const locationCategory = computed(() => props.stage === 'RAW_RETURN'
  ? targetEvent.value?.batch?.material_category || props.order.inputs.find(line => line.id === targetEvent.value?.target_id)?.material_category || ''
  : output.value?.material_category)
const previouslyCounted = computed(() => props.stage === 'RECEIVE' && props.order.events.some(event =>
  event.kind === 'RECEIVE' && event.target_id === target.value && !event.voided))
watch(() => [props.stage, props.original], () => {
  target.value = picking.value ? '' : props.original || choices.value[0]?.id || ''
}, { immediate:true })
watch(target, () => {
  qty.value = props.stage === 'SEND' && (fixed.value || picking.value) ? chosen.value?.max ?? '' : ''; countedQty.value=''; differentQuantity.value=false; location.value=''; lot.value=''; roll.value=''
  allocations.value=[]; packaging.value=[]; reworkId.value=''; weighted.value=false; billingQuantity.value=''
  responsibility.value=''; repairPrice.value=''; feeReason.value=''
  if (props.stage === 'RECEIVE') {
    const delivery = props.order.events.find(event => event.id === target.value)
    voucher.value = previouslyCounted.value ? '' : delivery?.voucher || ''
  }
}, { immediate:true })
const targetLabel: Record<Stage,string> = { SELECT:'库存批次', ADD_INPUT:'已选原料批次', SEND:'计划原料批次', RAW_RETURN:'原料实发凭证', REWORK:'返工回仓批次', SIGN:'原料实发凭证', DELIVER:'计划产物', RECEIVE:'送达批次', ISSUE:'可领回仓批次', VOID:'原凭证', SOURCE:'当前委外单', CLOSE:'当前委外单' }
const quantityLabels: Partial<Record<Stage,string>> = { SELECT:'计划用量', SEND:'本次实发', ISSUE:'本次领用', ADD_INPUT:'追加计划量', RAW_RETURN:'退回数量', REWORK:'退厂返工数量', DELIVER:'送货数量', RECEIVE:'本次实收' }
const voucherLabels: Partial<Record<Stage,string>> = { RAW_RETURN:'退料凭证号', REWORK:'退修凭证号', ISSUE:'部门来单号', SOURCE:'来源单号', DELIVER:'送货单号', RECEIVE:'本次点收凭证号' }
const planPreview = computed(() => {
  if (props.stage !== 'SEND' || !chosen.value) return ''
  const line = requirement.value ?? props.order.inputs.find(row => row.id === target.value)
  if (!line) return ''
  const amount = (n: string) => fabricQuantity(n) + ' ' + line.unit
  const entered = validQuantity.test(qty.value) && !quantityError.value
  const due = remaining(line.planned, line.net_sent ?? ('sent' in line ? line.sent : '0'))
  if (!entered) return '计划待发 ' + amount(due)
  const left = remaining(due, qty.value)
  return '本次发 ' + amount(qty.value) + (Number(left) > 0 ? '，发后还待发 ' + amount(left) : '，发后本项用料发完。')
})
const validNewAction = computed(() => {
  if (fixed.value && !chosen.value) return false
  if (props.stage === 'SEND') {
    return validQuantity.test(qty.value) && Number(qty.value) > 0 && !!date.value && !!voucher.value
  }
  if (props.stage === 'ISSUE') return !!recipient.value && !!destination.value && !!date.value
    && !!voucher.value && validQuantity.test(qty.value) && Number(qty.value) > 0
  if (!['RAW_RETURN','REWORK'].includes(props.stage)) return true
  return validQuantity.test(qty.value) && !!date.value && !!voucher.value
    && (props.stage !== 'REWORK' || !!reason.value)
})
function submit() {
  if (!chosen.value || props.locked || closeBlocked.value || countError.value || quantityError.value || allocationError.value
    || !validNewAction.value || !feeReady.value || (needsWarehouse.value && !location.value)
    || (batchFields.value && locationCategory.value === 'FABRIC' && !lot.value)) return
  emit('save', '/orders/'+props.order.id+'/actions', {kind:immediateReceipt.value ? 'DELIVER_AND_RECEIVE' : props.stage, target_id:target.value,
    ...(immediateReceipt.value ? {received_quantity:receivedQuantity.value} : {}),
    quantity:['VOID','SOURCE','CLOSE'].includes(props.stage) ? null : qty.value, business_date:date.value, voucher:voucher.value,
    location_id:needsWarehouse.value ? location.value : '', lot:batchFields.value ? lot.value : '', roll_no:batchFields.value ? roll.value : '',
    recipient:recipient.value, destination:destination.value, reason:reason.value,
    ...(props.stage === 'CLOSE' && normalLoss.value ? { normal_loss:true } : {}),
    ...(props.stage === 'CLOSE' && needsLossApproval.value && !props.data.can_approve_loss ? { approval_action: 'SUBMIT' } : {}),
    ...(receiptFields.value && reworkId.value ? { rework_id: reworkId.value } : {}),
    ...(tracedReceipt.value && !reworkId.value && weighted.value ? { same_material_weighted:true } : {}),
    ...(tracedReceipt.value && !reworkId.value && !weighted.value && allocations.value.length ? { allocations: allocations.value } : {}),
    ...(billRolls.value ? { billing_quantity:billingQuantity.value } : {}),
    ...(repairTerms.value ? { responsibility:responsibility.value,
      ...(repairPrice.value ? { rework_unit_price:repairPrice.value, fee_reason:feeReason.value } : {}) } : {}),
    ...(mayPack.value && packaging.value.length ? { packaging: packaging.value } : {})})
}
</script>
<template>
  <form class="sub-card sub-action" @submit.prevent="submit">
    <header class="sub-head"><h3>{{ actionLabels[stage] }}</h3><Button type="button" variant="ghost" :disabled="locked" @click="emit('cancel')">收起</Button></header>
    <fieldset :disabled="locked">
      <div v-if="requirement" class="sub-readback">
        <div><small>工程单 {{ order.source_no }} · {{ requirement.item_code }}</small><strong>{{ requirement.item_name }}</strong>
          <small v-if="chosen">{{ chosen.label }}</small></div>
        <div><small>本料号待发</small><strong>{{ fabricQuantity(remaining(requirement.planned, requirement.net_sent)) }} {{ requirement.unit }}</strong></div>
      </div>
      <div v-else-if="fixed" class="sub-readback">
        <div><small>{{ targetLabel[stage] }}</small><strong>{{ chosen?.label || '原明细已变化，请关闭后重新选择。' }}</strong></div>
        <div v-if="chosen?.max"><small>{{ stage === 'SEND' ? '当前可发' : stage === 'ISSUE' ? '可领用' : stage === 'RECEIVE' ? '待点收' : '尚未送回' }}</small>
          <strong>{{ fabricQuantity(chosen.max) }} {{ chosen.unit }}</strong></div>
      </div>
      <div class="sub-grid">
      <label v-if="stage !== 'CLOSE' && !fixed">{{ picking ? '库存卷（仅显示匹配原料）' : targetLabel[stage] }}<select v-model="target" :title="chosen?.label" required><option value="">请选择</option><option v-for="c in choices" :value="c.id" :key="c.id">{{ c.label }}</option></select></label>
      <label v-if="!['CLOSE','VOID','SOURCE'].includes(stage)">{{ quantityLabels[stage] || '本次数量' }}{{ chosen ? '（'+chosen.unit+'）' : '' }}<input v-model="qty" type="text" inputmode="decimal" :pattern="quantityPattern" :aria-invalid="!!quantityError" required /><small v-if="chosen?.max && !fixed">{{ chosen.hint ?? `本次最多 ${fabricQuantity(chosen.max)} ${chosen.unit}` }}</small><button v-if="(fixed || picking) && chosen?.max" class="use-limit" type="button" @click="qty=chosen.max">{{ stage === 'SEND' ? '按可发' : stage === 'ISSUE' ? '全部领用' : stage === 'RECEIVE' ? '全部点收' : '全部送回' }}</button></label>
      <label>{{ stage === 'CLOSE' ? '结单日期' : '业务日期' }}<input v-model="date" type="date" required :min="earliestDay" :max="warehouseDay()" /></label>
      <label v-if="!['SELECT','ADD_INPUT','CLOSE'].includes(stage)">{{ voucherLabels[stage] || '凭证号' }}<input v-model.trim="voucher" :placeholder="stage === 'SEND' ? '请填写发料凭证号' : '必填'" maxlength="128" required /><small v-if="previouslyCounted">此批已点收过，请填写本次点收凭证。</small></label>
      <label v-if="stage === 'RAW_RETURN'">退回原因（选填）<input v-model.trim="reason" :list="listId + '-reasons'" placeholder="可手填，选常用原因后用逗号补充" maxlength="255" /></label>
      <label v-if="stage === 'REWORK'">退修原因（必填）<input v-model.trim="reason" :list="listId + '-reasons'" placeholder="可手填，选常用原因后用逗号补充" required maxlength="255" /></label>
      <label v-if="stage === 'CLOSE'">{{ needsLossApproval ? '损耗或少回原因' : '结单备注（选填）' }}<input v-model.trim="reason" :list="listId + '-reasons'" placeholder="可手填，选常用原因后用逗号补充" :required="needsLossApproval" maxlength="255" /></label>
      <template v-if="stage === 'ISSUE'"><label>领料部门<input v-model.trim="recipient" :list="listId + '-departments'" placeholder="选择部门或手填" autocomplete="off" required maxlength="128" /></label><label>实际去向<input v-model.trim="destination" :list="listId + '-teams'" placeholder="选择班组或手填" autocomplete="off" required maxlength="128" /></label></template>
      <label v-if="stage === 'VOID'">更正原因<input v-model.trim="reason" :list="listId + '-reasons'" placeholder="可手填，选常用原因后用逗号补充" required maxlength="255" /></label>
    </div>
    <datalist :id="listId + '-departments'"><option v-for="row in departmentNames" :key="row" :value="row" /></datalist>
    <datalist :id="listId + '-teams'"><option v-for="row in destinations" :key="row" :value="row" /></datalist>
    <datalist :id="listId + '-reasons'"><option v-for="row in reasons" :key="row" :value="row" /></datalist>
    <template v-if="stage === 'CLOSE'">
      <label v-if="order.fee_version && order.process === '捆条'" class="sub-checks">
        <input v-model="normalLoss" type="checkbox" />按实耗确认正常损耗，由本结案账期合格品均摊
      </label>
      <p v-if="normalLoss" class="sub-note">需原点收已记录实耗。同料同单位才均摊，不重算已锁账期；贴合按实际多项材料分别登记。</p>
      <p v-if="pendingCount" class="sub-note" role="status">还有已到货的布待点收，请核对到货和实收数量后再结单。</p>
      <p v-else-if="pendingLoss" class="sub-note" role="status">待审批期间保留原欠料。</p>
      <ul v-else-if="shortOutputs.length"><li v-for="line in shortOutputs" :key="line.id">{{ line.item_name }} · 应回 {{ fabricQuantity(line.planned) }} {{ line.unit }}，实收 {{ fabricQuantity(line.received) }} {{ line.unit }}，确认余下 {{ fabricQuantity(line.outstanding) }} {{ line.unit }} 不再追收。</li></ul>
    </template>
    <fieldset v-if="stage === 'DELIVER'" class="sub-receipt-options"><legend>本次怎么收</legend>
      <div class="sub-checks"><label><input v-model="countNow" type="radio" name="count-timing" :value="true" />当场点收</label>
        <label><input v-model="countNow" type="radio" name="count-timing" :value="false" />先记到货</label></div>
    </fieldset>
    <template v-if="needsWarehouse">
      <div class="sub-grid sub-receipt-fields">
        <div><span>回仓仓位</span><WarehouseLocationPicker :key="target" v-model="location" :locations="data.locations" :category="locationCategory" label="回仓仓位" /></div>
        <label v-if="batchFields">批次 / 缸号{{ locationCategory === 'FABRIC' ? '' : '（选填）' }}<input v-model.trim="lot" :required="locationCategory === 'FABRIC'" maxlength="128" /></label>
        <label v-if="batchFields">卷号（选填）<input v-model.trim="roll" maxlength="128" /></label>
        <p v-if="receiptFields && !tracedReceipt" class="sub-customer" aria-live="polite"><span>客户名称</span><strong>{{ receiptCustomer }}</strong></p>
      </div>
      <div v-if="immediateReceipt" class="sub-checks"><label><input v-model="differentQuantity" type="checkbox" />实收与送货数量不同</label></div>
      <div v-if="immediateReceipt && differentQuantity" class="sub-grid sub-counted-qty">
        <label>实际点收数量{{ chosen ? '（'+chosen.unit+'）' : '' }}<input v-model="countedQty" type="text" inputmode="decimal" :pattern="quantityPattern" required :aria-invalid="!!countError" /></label>
      </div>
      <p v-if="countError" role="alert" class="sub-error">{{ countError }}</p>
    </template>
    <label v-if="tracedReceipt && order.fee_version && !reworkId" class="sub-checks">
      <input v-model="weighted" type="checkbox" />无法逐卷核对，按本单同料剩余投入加权（原料与实收同单位）
    </label>
    <p v-if="tracedReceipt && weighted" class="sub-note">不跨单、料号或单位。输入实耗与产物数量不同，请取消加权，按原发料逐项分摊。</p>
    <FabricSubcontractReceiptAllocation v-if="tracedReceipt && output && !weighted" v-model:allocations="allocations" v-model:rework="reworkId"
      :order="order" :output="output" :quantity="actual" :business-date="date" />
    <label v-if="repairReceipts.length">回修来源<select v-model="reworkId">
      <option value="">按原计划点收</option>
      <option v-for="event in repairReceipts" :key="event.id" :value="event.id">{{ event.voucher }} · 待回 {{ fabricQuantity(event.remaining) }} {{ event.unit }}</option>
    </select></label>
    <label v-if="billRolls">本次实际计费匹数<input v-model.trim="billingQuantity" inputmode="numeric" :pattern="rollsPattern" required /></label>
    <div v-if="repairTerms" class="sub-grid">
      <label>退修责任方<select v-model="responsibility" required>
        <option value="">请选择</option><option value="PROCESSOR">加工厂（默认免费）</option>
        <option value="US">我方（默认原锁价）</option><option value="SHARED">双方协商</option>
      </select></label>
      <label>协商返工单价<input v-model.trim="repairPrice" inputmode="decimal" :pattern="pricePattern" :required="responsibility === 'SHARED'" /></label>
      <label v-if="repairPrice">协商依据<input v-model.trim="feeReason" maxlength="255" required /></label>
    </div>
    <FabricSubcontractPackaging v-if="mayPack" v-model="packaging" />
    <p v-if="!choices.length" role="status" class="sub-note">本单暂时没有可办理这一步的明细。</p>
    <p v-if="stage === 'VOID' && targetEvent && ['ADD_INPUT','RAW_RETURN','CUTOVER_RAW_RETURN','REWORK'].includes(targetEvent.kind)" class="sub-note">整笔更正 {{ stageLabels[targetEvent.kind] }} {{ fabricQuantity(targetEvent.quantity) }} {{ targetEvent.unit }}</p>
    <p v-if="quantityError" role="alert" class="sub-error">{{ quantityError }}</p>
    <p v-if="allocationError" role="alert" class="sub-error">{{ allocationError }}</p>
    <p v-if="planPreview" class="sub-note" role="status">{{ planPreview }}</p>
    <footer><Button type="submit" :disabled="!chosen || !!closeBlocked || !!countError || !!quantityError || !!allocationError || !validNewAction || !feeReady || (needsWarehouse && !location)">{{ receiptFields ? '确认入库' : stage === 'DELIVER' ? '确认到货，稍后点收' : stage === 'CLOSE' ? needsLossApproval ? data.can_approve_loss ? '确认损耗结案' : '提交损耗结案审批' : '确认结单' : stage === 'VOID' && !data.can_correct ? '提交更正审批' : stage === 'SEND' ? '确认发料' : '确认'+actionLabels[stage] }}</Button>
      <small v-if="immediateReceipt && validQuantity.test(receivedQuantity) && !countError">本次入库 {{ receivedQuantity }} {{ chosen?.unit }}</small>
      <small v-if="stage === 'DELIVER' && !countNow">仅登记送货数量，点收后再入库。</small>
    </footer></fieldset>
  </form>
</template>
