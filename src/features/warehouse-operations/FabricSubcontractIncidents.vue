<script setup lang="ts">
import { computed, ref } from 'vue'
import { Button } from '@/components/ui/button'
import { warehouseDay, type SubOrder } from '@/api/fabricSubcontract'

const props = defineProps<{ order:SubOrder; locked:boolean; writable:boolean; correctable:boolean }>()
const emit = defineEmits<{ save:[path:string, body:Record<string, unknown>] }>()
const open = ref(false), output = ref(''), day = ref(warehouseDay()), voucher = ref('')
const reason = ref(''), disposition = ref(''), deduction = ref(''), replacement = ref(''), extra = ref('')
const quantity = ref(''), repair = ref(''), correction = ref(''), correctionReason = ref('')
const responsibility = ref(''), handling = ref<'DEDUCTION'|'REMAKE'|'LOSS'>('DEDUCTION')
const materialSide = ref<'US'|'PROCESSOR'>('PROCESSOR')
const supplies = ref<Record<string,string>>({})
const money = '(?:0|[1-9][0-9]{0,17})(?:[.][0-9]{1,2})?'
const numeric = (value:string) => new RegExp('^'+money+'$').test(value)
const returns = computed(() => props.order.events.filter(row => row.kind === 'REWORK' && !row.voided &&
  row.output_id === output.value && row.business_date <= day.value))
const selectedSupplies = computed(() => (props.order.requirements ?? []).filter(row => supplies.value[row.id])
  .map(row => ({material_id:row.id, quantity:supplies.value[row.id]})))
const pays = computed(() => Number(deduction.value) > 0)
const eligible = computed(() => props.writable && !props.locked && !!output.value && !!voucher.value &&
  !!responsibility.value && !!reason.value && !!disposition.value && day.value >= props.order.business_date &&
  day.value <= warehouseDay() && (!deduction.value || numeric(deduction.value)) &&
  (handling.value === 'DEDUCTION' ? pays.value || !!replacement.value : !!quantity.value) &&
  (handling.value !== 'REMAKE' || ((!extra.value || numeric(extra.value)) &&
    (materialSide.value === 'PROCESSOR' || !!selectedSupplies.value.length))))
function submit() {
  if (!eligible.value) return
  emit('save','/incidents', {order_id:props.order.id, output_id:output.value, business_date:day.value,
    voucher:voucher.value, reason:reason.value, responsibility:responsibility.value, handling:handling.value,
    rework_id:repair.value, ...(handling.value !== 'DEDUCTION' ? {quantity:quantity.value} : {}),
    supplier:handling.value === 'REMAKE' ? materialSide.value : 'NONE',
    supplies:handling.value === 'REMAKE' && materialSide.value === 'US' ? selectedSupplies.value : [],
    disposition:disposition.value, compensation:pays.value ? replacement.value ? 'BOTH' : 'MONEY' :
      replacement.value ? 'MATERIAL' : 'NONE', deduction:deduction.value || '0',
    replacement:replacement.value, extra:handling.value === 'REMAKE' ? extra.value || '0' : '0'})
  open.value = false
}
function cancelIncident() {
  if (!props.correctable || props.locked || !correction.value || !correctionReason.value) return
  emit('save','/incidents/void',{incident_id:correction.value,reason:correctionReason.value})
  correction.value = ''; correctionReason.value = ''
}
const kinds = { DEDUCTION:'赔偿', REMAKE:'重做', LOSS:'损坏记录' }
</script>

<template>
  <section class="sub-card" aria-label="损坏重做与赔偿">
    <header class="sub-head"><div><h3>损坏、重做与赔偿</h3><p>先核对原单。这里只记协商与处理，不替代仓库实际收发或付款。</p></div>
      <Button v-if="writable" type="button" variant="outline" :disabled="locked" @click="open=!open">{{ open ? '收起' : '登记处理' }}</Button></header>
    <form v-if="open && writable" @submit.prevent="submit">
      <fieldset class="sub-grid" :disabled="locked">
        <label>处理方式<select v-model="handling">
          <option value="DEDUCTION">单列赔偿</option><option v-if="!order.closure" value="REMAKE">重做</option>
          <option v-if="!order.closure" value="LOSS">损坏记录</option></select></label>
        <label>原单产物<select v-model="output" required @change="repair=''">
          <option value="">请选择</option><option v-for="line in order.outputs" :key="line.id" :value="line.id">{{ line.item_name }} {{ line.article_no }}</option>
        </select></label>
        <label>原退修凭证（在厂损坏可不选）<select v-model="repair">
          <option value="">无 / 尚未入库</option>
          <option v-for="row in returns" :key="row.id" :value="row.id">{{ row.voucher }} · {{ row.business_date }}</option>
        </select></label>
        <label>实际日期<input v-model="day" type="date" :min="order.business_date" :max="warehouseDay()" required @change="repair=''" /></label>
        <label>协商凭证号<input v-model.trim="voucher" maxlength="128" required /></label>
        <label>责任方<select v-model="responsibility" required><option value="">请选择</option>
          <option value="PROCESSOR">加工厂</option><option value="US">我方</option><option value="SHARED">双方</option></select></label>
        <label v-if="handling !== 'DEDUCTION'">损坏实物数量<input v-model.trim="quantity" inputmode="decimal" required /></label>
        <label v-if="handling === 'REMAKE'">重做供料方<select v-model="materialSide">
          <option value="PROCESSOR">加工厂自购（不记库收发）</option><option value="US">我方按原工程用料补发</option></select></label>
        <template v-if="handling === 'REMAKE' && materialSide === 'US'">
          <label v-for="line in order.requirements" :key="line.id">{{ line.item_name }}补料上限（{{ line.unit }}）
            <input v-model.trim="supplies[line.id]" inputmode="decimal" /></label>
        </template>
        <label>赔偿扣款（元，选填）<input v-model.trim="deduction" inputmode="decimal" :pattern="money" /></label>
        <label>赔料约定（选填，不入库）<input v-model.trim="replacement" maxlength="255" /></label>
        <label v-if="handling === 'REMAKE'">约定额外重做费（元，选填）<input v-model.trim="extra" inputmode="decimal" :pattern="money" /></label>
        <label>具体原因<input v-model.trim="reason" maxlength="255" required /></label>
        <label>双方处理约定<input v-model.trim="disposition" maxlength="255" required /></label>
        <Button type="submit" :disabled="!eligible">保存处理记录</Button>
      </fieldset>
    </form>
    <ul v-if="order.incidents?.length" class="sub-history">
      <li v-for="row in order.incidents" :key="row.id"><strong>{{ kinds[row.handling] }} · {{ row.voucher }}</strong>
        <p>{{ row.business_date }} · {{ row.reason }} · {{ row.disposition }}</p>
        <p>赔偿扣款 {{ row.deduction }} 元 · 额外重做费 {{ row.extra }} 元<template v-if="row.quantity"> · 实物 {{ row.quantity }} {{ row.unit }}</template></p>
        <Button v-if="correctable" type="button" variant="outline" :disabled="locked" @click="correction=row.id; correctionReason=''">更正此记录</Button></li>
    </ul>
    <form v-if="correction && correctable" @submit.prevent="cancelIncident">
      <fieldset class="sub-grid" :disabled="locked">
        <label>更正原因<input v-model.trim="correctionReason" required maxlength="255" /></label>
        <Button type="button" variant="outline" @click="correction=''">取消</Button>
        <Button type="submit" :disabled="locked || !correctionReason">确认更正</Button>
      </fieldset>
    </form>
  </section>
</template>
