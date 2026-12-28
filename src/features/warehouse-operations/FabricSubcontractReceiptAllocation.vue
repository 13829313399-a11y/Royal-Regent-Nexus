<script setup lang="ts">
import { computed } from 'vue'
import { fabricCustomerLabel, fabricQuantity } from './fabricDisplay'
import { quantityText, receiptQuantity } from './receiptQuantities'
import type { OrderEvent, Output, RawAllocation, SubOrder } from '@/api/fabricSubcontract'

const props = defineProps<{ order: SubOrder; output: Output; quantity: string; businessDate: string }>()
const allocations = defineModel<RawAllocation[]>('allocations', { required: true })
const rework = defineModel<string>('rework', { required: true })
const sources = computed(() => props.order.events.filter(event => event.kind === 'SEND' && !event.voided
  && event.business_date <= props.businessDate && Number(event.unallocated) > 0))
const repaired = computed(() => props.order.events.filter(event => event.kind === 'REWORK' && !event.voided
  && event.output_id === props.output.id && event.business_date <= props.businessDate && Number(event.remaining) > 0))
const chosen = computed(() => new Map(allocations.value.map(row => [row.send_id, row])))
const assigned = computed(() => allocations.value.reduce((sum, item) => sum + (receiptQuantity(item.output_quantity) ?? 0n), 0n))
const total = computed(() => receiptQuantity(props.quantity) ?? 0n)
const auto = computed(() => !allocations.value.length && sources.value.length === 1
  && sources.value[0]!.unit === props.output.unit && total.value <= (receiptQuantity(sources.value[0]!.unallocated ?? '') ?? 0n))
function update(event: OrderEvent, field: 'quantity' | 'output_quantity', value: string) {
  const row = { ...(chosen.value.get(event.id) ?? { send_id: event.id, quantity: '', output_quantity: '' }), [field]: value.trim() }
  allocations.value = [...allocations.value.filter(item => item.send_id !== event.id), row].filter(item => item.quantity || item.output_quantity)
}
</script>

<template>
  <section class="sub-origin-review" aria-label="贴合回仓原料与成品分摊">
    <div class="sub-origin-header">
      <div><small>原料编号</small><strong>{{ sources.map(row => row.raw_source?.item_code || row.batch?.item_code).filter(Boolean).join('、') || '沿原退修或历史凭证' }}</strong></div>
      <div><small>回仓成品编号</small><strong>{{ output.item_code }} · {{ output.item_name }}</strong></div>
    </div>
    <label v-if="repaired.length || rework">回仓性质
      <select v-model="rework" aria-label="回仓性质">
        <option value="">本次新加工回仓</option>
        <option v-for="row in repaired" :key="row.id" :value="row.id">原退修 {{ row.voucher }} · 待回 {{ fabricQuantity(row.remaining) }} {{ row.unit }}</option>
      </select>
    </label>
    <p v-if="rework" role="status">按原退修凭证的客户和原料计价成本恢复。</p>
    <template v-else-if="sources.length">
      <div class="sub-origin-summary">
        <strong>本次原料投入</strong>
        <span v-if="auto">可从唯一原发料按实收 {{ fabricQuantity(quantity) }} {{ output.unit }} 分摊</span>
        <span v-else>成品已分摊 {{ quantityText(assigned) }} / {{ fabricQuantity(quantity) }} {{ output.unit }}</span>
      </div>
      <div class="sub-origin-sources">
        <div v-for="(event, index) in sources" :key="event.id" class="sub-origin-source">
          <div><strong>{{ event.raw_source?.item_code || event.batch?.item_code }} · {{ fabricCustomerLabel(event.raw_source?.customer_name) }}</strong>
            <small>{{ event.voucher }} · {{ event.batch?.lot }} {{ event.batch?.roll_no }} · 可分摊 {{ fabricQuantity(event.unallocated) }} {{ event.unit }}</small></div>
          <label>实际投入（{{ event.unit }}）
            <input :value="chosen.get(event.id)?.quantity || ''" :aria-label="`原发料 ${index+1} 实际投入`" inputmode="decimal"
              @input="update(event, 'quantity', ($event.target as HTMLInputElement).value)" />
          </label>
          <label>成品归属（{{ output.unit }}）
            <input :value="chosen.get(event.id)?.output_quantity || ''" :aria-label="`原发料 ${index+1} 成品归属`" inputmode="decimal"
              @input="update(event, 'output_quantity', ($event.target as HTMLInputElement).value)" />
          </label>
        </div>
      </div>
    </template>
  </section>
</template>

<style scoped>
.sub-origin-review{display:grid;gap:10px;border:1px solid var(--border);border-radius:9px;padding:12px}
.sub-origin-header{display:grid;grid-template-columns:1fr 1fr;gap:12px;padding:1px 0 10px;border-bottom:1px solid var(--border)}
.sub-origin-header > div{display:grid;gap:4px}.sub-origin-header strong,.sub-origin-source strong{overflow-wrap:anywhere}
.sub-origin-header small,.sub-origin-source small{color:var(--muted-foreground)}.sub-origin-source small{display:block}
.sub-origin-summary{display:flex;align-items:baseline;justify-content:space-between;gap:8px;flex-wrap:wrap}
.sub-origin-summary span{color:var(--muted-foreground);font-size:13px}
.sub-origin-sources{display:grid;gap:6px}.sub-origin-source{display:grid;grid-template-columns:minmax(0,2fr) minmax(0,1fr) minmax(0,1fr);gap:10px;align-items:end;padding:8px;background:var(--muted);border-radius:6px}
@media (max-width:640px){.sub-origin-source{grid-template-columns:1fr 1fr}.sub-origin-source>div{grid-column:1/-1}.sub-origin-source input,.sub-origin-review select{min-height:44px}}
</style>
