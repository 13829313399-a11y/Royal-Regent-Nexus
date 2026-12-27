<script setup lang="ts">
import { computed } from 'vue'
import type { WarehouseDocument } from '@/api/warehouseOperations'
import WarehouseProgressAxis from '@/features/warehouse-foundation/WarehouseProgressAxis.vue'
import { pendingHandoffQuantity, semiOperationLabel, remaining } from './operations'
import { semiVoucher } from './semiPresentation'

const props = defineProps<{
  row: WarehouseDocument
  task?: WarehouseDocument
  stillDefective?: string
  showTaskTotals?: boolean
}>()
const kind = computed(() => props.row.kind)
const processing = computed(() => kind.value === 'PROCESS_SEND')
const packaging = computed(() => kind.value === 'PACK_SEND')
const storage = computed(() => props.row.batch_snapshot)
const unit = computed(() => props.row.data.unit || storage.value?.unit || '')
const pending = computed(() => pendingHandoffQuantity(props.row))
const pendingOutput = computed(() => processing.value && Number(props.row.task_pending_output_quantity ?? '0') > 0)
const received = computed(() => (processing.value ? props.row.returned_quantity : props.row.received_quantity))
const dueDate = computed(() => (processing.value ? props.task?.data.due_date : props.row.data.due_date))
const processState = computed(() => props.row.data.process_state || storage.value?.process_state)
const returnedNormally = computed(() =>
  processing.value ? props.row.raw_returned_quantity : props.row.returned_quantity,
)
const rowLabel = () => (props.row.closed ? '差异结案' : props.row.reversed ? '交接已冲销' : '交接结清')
const labels = computed(() =>
  processing.value
    ? ['加工计划 / 发出', '原料发出与核销', '成品回仓']
    : packaging.value
      ? [
          '发出交接',
          Number(returnedNormally.value) > 0 ? (Number(received.value) > 0 ? '签收与退回' : '未签退回') : '包装签收',
          pending.value ? '交接余量' : rowLabel(),
        ]
      : ['登记送修', '返修回仓', '送修结案'],
)
const steps = computed(() => {
  if (props.row.reversed) return labels.value.map((label) => ({ label, state: 'waiting' as const }))
  const hasReceipt = Number(received.value || '0') > 0
  const secondStarted = processing.value
    ? Number(props.row.consumed_quantity) > 0 || Number(returnedNormally.value) > 0
    : hasReceipt || (packaging.value && Number(returnedNormally.value) > 0)
  // A partial movement is not a completed step. Task-level output is independent
  // of this individual dispatch, and a closed difference is not a physical return.
  const second = pending.value
    ? 'current'
    : secondStarted || props.row.closed || props.row.handoff_closed
      ? 'complete'
      : 'waiting'
  const third =
    pending.value || pendingOutput.value
      ? secondStarted || !pending.value
        ? 'current'
        : 'waiting'
      : processing.value && !hasReceipt && !props.row.handoff_closed
        ? 'waiting'
        : 'complete'
  return [
    { label: labels.value[0]!, state: 'complete' },
    { label: labels.value[1]!, state: second },
    { label: labels.value[2]!, state: third },
  ] as const
})
</script>

<template>
  <WarehouseProgressAxis
    :label="`${semiOperationLabel(row.kind)} ${row.data.production_no || row.data.item_name}`"
    :steps="steps"
  >
    <template #identity>
      <strong>{{ row.data.counterparty || '未填写往来方' }}</strong>
      <span>{{
        [
          row.data.production_no || task?.data.production_no || storage?.production_no,
          row.data.item_name || storage?.item_name,
        ]
          .filter(Boolean)
          .join(' · ')
      }}</span>
      <small v-if="processing && task"
        >{{
          task.data.task_origin === 'EXTERNAL'
            ? '委外'
            : task.data.task_origin === 'INTERNAL'
              ? '内部加工'
              : '历史类型待核'
        }}
        · 任务 {{ semiVoucher(task.data.source_no) || task.business_date }}</small
      >
      <small v-if="processing"
        >{{ processState || '未填发出状态' }} → {{ task?.data.process_state || '目标状态待核对' }}</small
      >
      <small v-else-if="processState || row.data.item_code">{{
        [row.data.item_code, processState].filter(Boolean).join(' · ')
      }}</small>
      <small v-if="semiVoucher(row.data.source_no)">{{
        [semiVoucher(row.data.source_no), row.data.source_line].filter(Boolean).join(' / ')
      }}</small>
      <small v-if="row.reversed">已冲销，原单保留</small>
    </template>
    <template #step-0>
      <strong v-if="processing && task && showTaskTotals"
        >整单计划产出 {{ task.data.quantity }} {{ task.data.unit }}</strong
      >
      <strong v-else-if="processing && task">本次发出 {{ row.data.quantity }} {{ unit }}</strong>
      <strong v-else>{{ row.data.quantity }} {{ unit }}</strong>
      <small v-if="row.data.opening_carry"
        >期初承接 ·
        {{ row.data.carry_source_date ? '原单 ' + row.data.carry_source_date : '截至 ' + row.business_date }}</small
      >
      <small v-else>{{ row.business_date }}</small>
      <small v-if="dueDate">应回 {{ dueDate }}</small>
    </template>
    <template #step-1>
      <template v-if="processing">
        <strong>发出 {{ row.data.quantity }} {{ unit }}</strong>
        <small>已核销 {{ row.consumed_quantity || '0' }} {{ unit }}</small>
        <small v-if="Number(returnedNormally) > 0">原物料退回 {{ returnedNormally }} {{ unit }}</small>
        <small v-if="pending">待核销投入 {{ pending }} {{ unit }}</small
        ><small v-else-if="Number(row.input_settled_difference) > 0"
          >已结投入差 {{ row.input_settled_difference }} {{ unit }}（去向未知）</small
        ><small v-else>投入已核清</small>
      </template>
      <template v-else>
        <strong>{{ packaging ? '已签收' : '已回仓' }} {{ received || '0' }} {{ unit }}</strong>
        <small v-if="packaging && Number(returnedNormally) > 0">未签退回 {{ returnedNormally }} {{ unit }}</small>
      </template>
    </template>
    <template #step-2>
      <template v-if="processing">
        <strong v-if="task?.data.unit"
          >{{ row.data.opening_carry ? '截止后本原发续回' : '本次发出已回' }} {{ received || '0' }}
          {{ task.data.unit }}</strong
        >
        <small v-else-if="Number(received) > 0">已回 {{ received }}（产出单位待核对）</small>
        <small v-else>暂无回仓</small>
        <small v-if="row.data.opening_carry">截止前产出按整单原证，未猜分摊到原发。</small
        ><small v-if="showTaskTotals && task">整单已回 {{ task.received_quantity || '0' }} {{ task.data.unit }}</small
        ><small v-if="showTaskTotals && pendingOutput"
          >任务待回 {{ row.task_pending_output_quantity }} {{ task?.data.unit }}</small
        ><small v-if="showTaskTotals && Number(row.task_settled_output_difference) > 0"
          >任务已结产出差 {{ row.task_settled_output_difference }} {{ task?.data.unit }}</small
        ><small v-if="row.handoff_closed">加工任务已结案</small>
      </template>
      <small v-else-if="!row.reversed && row.closed"
        >{{ packaging ? '差异结案' : '少回结案' }} {{ row.closed_quantity || '0' }} {{ unit }}</small
      >
      <strong v-else-if="pending">{{ packaging ? '待签' : '在修' }} {{ pending }} {{ unit }}</strong>
      <small v-else-if="!row.reversed">{{ packaging ? '交接数量已结清' : '已全部回仓' }}</small>
    </template>
    <template #actions><slot name="actions" /></template>
    <template
      v-if="!row.reversed && ((packaging && Number(row.defect_returned_quantity) > 0) || Number(stillDefective) > 0)"
      #branch
    >
      <strong v-if="packaging"
        >已签收不良退回 {{ row.defect_returned_quantity }} {{ unit }} · 净签
        {{ remaining(row.received_quantity || '0', row.defect_returned_quantity || '0') }} {{ unit }}</strong
      >
      <strong v-else>返修回仓仍不良 {{ stillDefective }} {{ unit }}</strong>
    </template>
  </WarehouseProgressAxis>
</template>
