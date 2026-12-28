<script setup lang="ts">
import { computed, ref } from 'vue'
import { Button } from '@/components/ui/button'
import { warehouseDay, type Output, type SubOrder, type SubWorkspace } from '@/api/fabricSubcontract'
import FabricSubcontractPriceChoice from './FabricSubcontractPriceChoice.vue'
import { applicableQuotes, choiceReady, isRollCount, newChoice, priceSelection, quoteFor, rollsPattern } from './fabricSubcontractPrices'

const props = defineProps<{ order: SubOrder; data: SubWorkspace; locked: boolean }>()
const emit = defineEmits<{ save: [path: string, body: Record<string, unknown>] }>()
const target = ref('')
const date = ref(warehouseDay())
const choice = ref(newChoice())
const counts = ref<Record<string, string>>({})
const selected = computed(() => props.order.outputs.find(row => row.id === target.value && !row.pricing))
const quotes = computed(() => applicableQuotes(props.data.quotes, props.order.processor.id,
  props.order.process, props.order.business_date, selected.value, selected.value?.specification || ''))
const byRoll = computed(() => quoteFor(quotes.value, choice.value)?.unit === '匹')
const chargeable = computed(() => (props.order.fee_lines ?? []).filter(row => {
  if (row.output_id !== selected.value?.id || row.kind === 'MINIMUM') return false
  const receipt = props.order.events.find(event => event.stock_id === row.receipt_id && event.kind === 'RECEIVE')
  const repair = props.order.events.find(event => event.id === receipt?.rework_id)
  return !repair || row.unit_price == null || Number(row.unit_price) !== 0
}))
const ready = computed(() => !!selected.value && !!quotes.value.length && !!date.value &&
  date.value >= props.order.business_date && date.value <= warehouseDay() && choiceReady(quotes.value, choice.value) &&
  (!byRoll.value || chargeable.value.every(row => isRollCount(counts.value[row.id] || ''))))
function start(row: Output) {
  target.value = row.id
  date.value = warehouseDay()
  choice.value = newChoice()
  counts.value = {}
}
function submit() {
  if (!ready.value || props.locked || !props.data.can_operate) return
  emit('save', '/orders/'+props.order.id+'/price', { output_id:target.value, business_date:date.value,
    ...priceSelection(quotes.value, choice.value),
    receipt_quantities:byRoll.value ? Object.fromEntries(chargeable.value.map(r => [r.id, counts.value[r.id]])) : {} })
}
const labels = { NORMAL:'正常加工', MINIMUM:'最低消费补差', REWORK:'返工' }
</script>

<template>
  <section class="sub-card" aria-label="本单加工费">
    <h3>本单加工费</h3>
    <p>下单锁定含税报价，实收后计费。这里的金额不是库存原布成本，也不是付款。</p>
    <section v-if="order.order_costs?.length" class="sub-readback" aria-label="整单实收成本">
      <div v-for="cost in order.order_costs" :key="cost.output_id">
        <strong>{{ cost.item_name }} · 整单实收 {{ cost.quantity }} {{ cost.unit }}</strong>
        <small v-if="cost.pending">含未核金额，均价待核</small>
        <small v-else>总成本 {{ Object.entries(cost.totals).map(([currency, amount]) => currency+' '+amount).join(' / ') }}
          <template v-if="cost.average != null"> · 整单均价 {{ cost.average }} {{ cost.currency }}/{{ cost.unit }}</template></small>
        <small>包含已领用的原回仓量，不等于当前库存；不倒改已锁账期。</small>
      </div>
    </section>
    <ul class="sub-history">
      <li v-for="row in order.outputs" :key="row.id">
        <strong>{{ row.item_name }}<template v-if="row.article_no"> · {{ row.article_no }}</template></strong>
        <p v-if="row.pricing">含税 {{ row.pricing.unit_price }} 元/{{ row.pricing.unit }}，最低 {{ row.pricing.minimum }} 元
          <template v-if="row.pricing.price_reason"> · 本单调价原因：{{ row.pricing.price_reason }}</template></p>
        <template v-else><p>待核价，可按原单收发和领用，不按零元确认对账。</p>
          <Button v-if="data.can_operate" variant="outline" :disabled="locked" @click="start(row)">补核加工价</Button></template>
      </li>
    </ul>
    <form v-if="selected && data.can_operate" class="sub-grid" @submit.prevent="submit">
      <fieldset :disabled="locked">
        <h4>补核：{{ selected.item_name }}</h4>
        <label>核价业务日期<input v-model="date" type="date" :min="order.business_date" :max="warehouseDay()" required /></label>
        <FabricSubcontractPriceChoice :key="selected.id" v-model="choice" :rows="quotes" supplement />
        <label v-for="r in byRoll ? chargeable : []" :key="r.id">
          {{ r.business_date }} · {{ r.voucher }} · {{ r.physical_quantity }} {{ r.physical_unit }}，实计匹数
          <input v-model.trim="counts[r.id]" inputmode="numeric" :pattern="rollsPattern" required />
        </label>
        <Button type="button" variant="outline" @click="target=''">取消</Button>
        <Button type="submit" :disabled="!ready || locked">确认核价</Button>
      </fieldset>
    </form>
    <div v-if="order.fee_lines?.length" class="sub-table">
      <table><thead><tr><th>日期 / 原凭证</th><th>费用项目</th><th>实收</th><th>计费数量</th><th>本笔金额（元）</th></tr></thead>
        <tbody><tr v-for="r in order.fee_lines" :key="r.id">
          <td>{{ r.business_date }} · {{ r.voucher }}</td><td>{{ labels[r.kind] }}</td>
          <td>{{ r.physical_quantity }} {{ r.physical_unit }}</td><td>{{ r.quantity ?? '待核' }} {{ r.unit }}</td>
          <td>{{ r.amount ?? '待核价' }}</td></tr></tbody></table>
    </div>
    <p v-else>还没有有效点收费用。</p>
  </section>
</template>
