<script setup lang="ts">
import { fabricQuantity } from './fabricDisplay'
import { computed } from 'vue'
import type { Output, SubOrder } from '@/api/fabricSubcontract'
import WarehouseProgressAxis from '@/features/warehouse-foundation/WarehouseProgressAxis.vue'
import { remaining, subcontractDispatched, sumQuantities } from './operations'

const props = defineProps<{ order: SubOrder; output: Output; restrictedReceiptIds?: ReadonlySet<string> }>()
const positive = (quantity?: string) => Number(quantity) > 0
const netSent = (input: SubOrder['inputs'][number]) => input.net_sent ?? input.sent
const dispatched = computed(() => subcontractDispatched(props.order))
const rawPending = computed(() => props.order.requirements
  ? props.order.requirements.some(line => positive(remaining(line.planned, line.net_sent)))
  : props.order.inputs.some(input => input.cutover_raw_outside === undefined && positive(remaining(input.planned, netSent(input)))))
const rawStatus = computed(() => {
  const { inputs, events } = props.order
  if (props.order.requirements) {
    if (props.order.requirements.every(line => !positive(line.net_sent))) return '按单待发'
    if (rawPending.value) return '原料部分发出'
  } else if (!inputs.length) return '待选原料'
  else if (inputs.every(input => input.cutover_raw_outside !== undefined)) {
    return inputs.some(input => positive(netSent(input))) ? '切账承接原料' : '切账原料已全退'
  }
  if (!props.order.requirements && inputs.every(input => !positive(netSent(input)))) return '已选料，待发出'
  if (rawPending.value) return '原料部分发出'
  const shipments = events.filter(event => event.kind === 'SEND' && !event.voided)
  return shipments.length && shipments.every(event => Number(event.remaining) === 0)
    ? '原料已发齐 · 厂已签收'
    : '原料已发齐'
})
const rawReturns = computed(() => {
  const byUnit = new Map<string, string[]>()
  for (const { returned, unit } of props.order.inputs) {
    if (returned && positive(returned)) {
      const quantities = byUnit.get(unit) ?? []
      quantities.push(returned)
      byUnit.set(unit, quantities)
    }
  }
  return [...byUnit].map(([unit, quantities]) => `${sumQuantities(quantities)} ${unit}`).join('、')
})

const receivedInFull = computed(() => Number(props.output.outstanding) === 0 && Number(props.output.uncounted) === 0)
const matchingOutputs = computed(() => props.order.outputs.filter(line =>
  line.item_name === props.output.item_name && line.unit === props.output.unit))
const stockMovements = computed(() => props.order.other_movements.filter(movement => !movement.reversed &&
  movement.unit === props.output.unit &&
  (props.order.outputs.length === 1 || movement.item_name === props.output.item_name)))
const ambiguousIssue = computed(() => matchingOutputs.value.length > 1 &&
  stockMovements.value.some(movement => movement.kind === 'ISSUE'))
const issued = computed(() => {
  const { order, output } = props
  const onOrder = order.events.filter(event => event.kind === 'ISSUE' && !event.voided &&
    event.output_id === output.id && event.unit === output.unit)
  const inStock = matchingOutputs.value.length > 1 ? [] : stockMovements.value.filter(movement => movement.kind === 'ISSUE')
  return sumQuantities([...onOrder, ...inStock].map(movement => movement.quantity))
})
const returned = computed(() => matchingOutputs.value.length > 1 ? '0' :
  sumQuantities(stockMovements.value.filter(movement => movement.kind === 'RETURN').map(movement => movement.quantity)))
const receipts = computed(() => props.order.events.filter(event =>
  event.kind === 'RECEIVE' && !event.voided && event.output_id === props.output.id))
const hasRestrictedStock = computed(() =>
  receipts.value.some(event => event.stock_id && props.restrictedReceiptIds?.has(event.stock_id)) ||
  [...props.order.batches, ...(props.order.rework_batches ?? [])].some(batch =>
    batch.output_id === props.output.id && positive(batch.available) &&
    (batch.quality_status === 'HOLD' || batch.quality_status === 'REJECTED')))
const checkingStock = computed(() => !props.restrictedReceiptIds && !hasRestrictedStock.value &&
  !positive(props.output.available) && positive(props.output.reworked) && (props.order.closure || receivedInFull.value))

const steps = computed(() => {
  const { order, output } = props
  const startedReceiving = order.outputs.some(line => positive(line.delivered) || positive(line.received)) ||
    order.events.some(event => !event.voided && (event.kind === 'DELIVER' || event.kind === 'RECEIVE'))
  const first = !order.closure && rawPending.value && !startedReceiving ? 'current' : 'complete'
  const second = order.closure || receivedInFull.value ? 'complete' : first === 'complete' ? 'current' : 'waiting'
  const hasReceived = positive(output.received) || receipts.value.length > 0
  const third = positive(output.available) ? 'current' :
    hasReceived && second === 'complete' && !hasRestrictedStock.value && !checkingStock.value ? 'complete' : 'waiting'
  return [
    { label: '下单应回', state: first },
    { label: '回仓实收', state: second },
    { label: '仓内领出', state: third },
  ] as const
})
</script>

<template>
  <slot v-if="$slots.summary" name="summary" :issued="issued" :returned="returned" :ambiguous="ambiguousIssue"
    :restricted="hasRestrictedStock" :checking="checkingStock" />
  <WarehouseProgressAxis v-else class="sub-product-axis" :label="output.item_name + '委外进度'" :steps="steps">
    <template #identity>
      <slot name="identity">
        <strong>{{ output.item_name }}</strong>
        <small>{{ output.item_code }} · {{ output.unit }}<template v-if="output.article_no"> · 货号 {{ output.article_no }}</template></small>
        <small v-if="order.fee_version && !output.pricing" class="sub-pending-count">待核价</small>
      </slot>
    </template>
    <template #step-0>
      <strong>{{ fabricQuantity(output.planned) }} {{ output.unit }}</strong>
      <small>{{ rawStatus }}</small>
      <small v-if="rawReturns">原料已退 {{ rawReturns }}</small>
    </template>
    <template #step-1>
      <strong>{{ fabricQuantity(output.received) }} {{ output.unit }}</strong>
      <small v-if="order.closure">已结单 · <template v-if="positive(output.closed_shortfall)">结单少回 {{ fabricQuantity(output.closed_shortfall) }} {{ output.unit }}</template><template v-else>已收齐</template></small>
      <small v-else-if="receivedInFull">已收齐</small>
      <small v-else>
        <span v-if="positive(output.uncounted)" class="sub-pending-count">待点收 {{ fabricQuantity(output.uncounted) }} {{ output.unit }}</span>
        <template v-if="!dispatched && positive(output.undelivered)">厂欠 0 {{ output.unit }}</template>
        <template v-else-if="positive(output.undelivered)">{{ positive(output.uncounted) ? ' · ' : '' }}厂欠 {{ fabricQuantity(output.undelivered) }} {{ output.unit }}</template>
      </small>
    </template>
    <template #step-2>
      <strong>{{ issued }} {{ output.unit }}</strong>
      <small>仓内可领 {{ fabricQuantity(output.available) }} {{ output.unit }}</small>
      <small v-if="ambiguousIssue">含裁床/台账领用，见流水</small>
      <small v-if="positive(returned)">车间已退 {{ returned }} {{ output.unit }}</small>
      <small v-if="!positive(output.available) && hasRestrictedStock">有暂停 / 不合格库存</small>
      <small v-else-if="checkingStock">批次状态待核对</small>
    </template>
    <template v-if="$slots.actions" #actions><slot name="actions" /></template>
    <template v-if="positive(output.reworked)" #branch>退厂返工 {{ fabricQuantity(output.reworked) }} {{ output.unit }}</template>
  </WarehouseProgressAxis>
</template>
