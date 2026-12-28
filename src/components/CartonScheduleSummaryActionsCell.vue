<script setup lang="ts">
import { computed } from 'vue'
import type { ScheduleSummaryRow } from '@/features/carton-procurement/scheduleSummary'

const props = defineProps<{
  row: ScheduleSummaryRow; canBatch: boolean; canOrder: boolean; canMark: boolean; canReview: boolean; busy: boolean
  canSend: boolean; canEditMark?: boolean; canInspectCandidates?: boolean
}>()
const emit = defineEmits<{
  pick: [event: MouseEvent]; order: []; mark: []; review: [event: MouseEvent]; source: []; linked: [event: MouseEvent]
  send: []; manualMark: [event: MouseEvent]; candidates: [event: MouseEvent]
}>()
const action = 'inline-flex h-7 shrink-0 items-center justify-center whitespace-nowrap rounded-md px-2 text-xs font-semibold disabled:opacity-45'
const primary = 'min-w-[5rem] bg-teal-700 text-white hover:bg-teal-800'
const secondary = 'border border-slate-200 bg-white text-slate-700 hover:border-teal-300 hover:bg-slate-50'
const checkSource = computed(() => {
  const { row } = props
  return Boolean(row.source_sheet && row.source_row && !props.canOrder && !props.canMark &&
    ((row.queue === 'ATTENTION' && !row.orders.length) || /缺少|重号|取消数量待核|等待核实冲突/.test(row.label)))
})
const markIsPrimary = computed(() => !props.canOrder && !props.canInspectCandidates && props.row.manual_mark_action !== 'CORRECT')
const blockedLabel = computed(() => {
  const label = props.row.label
  if (label === '前版有效行 · 等待核实冲突') return '先核对新版排期'
  if (label.includes('未绑定客户')) return '先绑定原表客户'
  if (label.includes('缺少订单身份')) return '先补原表合同/货号'
  if (label.includes('订单类型')) return '先补原表类型'
  if (label.includes('重号')) return '先核实重号'
  if (label === '取消数量待核') return '核对取消余量，修正后补导原表'
  if (label.includes('数量')) return '先核实数量'
  if (label.includes('交期') && label.includes('确认')) return '先核实交期'
  return '仅可查看'
})
</script>

<template>
  <div class="flex flex-wrap items-center justify-end gap-1.5 whitespace-nowrap" data-schedule-row-actions>
    <slot />
    <button v-if="canOrder && canBatch" type="button" :class="[action, secondary]" :disabled="busy"
      @click="emit('pick', $event)">同货号批下（{{ row.same_item_batch_count }}）</button>
    <button v-if="row.orders.length" type="button" :class="[action, secondary]" :disabled="busy"
      :aria-haspopup="row.orders.length > 1 ? 'dialog' : undefined"
      @click="emit('linked', $event)">查看原单{{ row.orders.length > 1 ? '（' + row.orders.length + '）' : '' }}</button>
    <button v-else-if="checkSource && row.queue === 'ORDERED' && !canEditMark" type="button" :class="[action, secondary]"
      :disabled="busy" @click="emit('source')">查看原行</button>
    <button v-if="canEditMark && row.manual_mark_action === 'REVOKE'" type="button" :class="[action, secondary]" :disabled="busy"
      @click="emit('manualMark', $event)">撤销已下单标记</button>
    <button v-else-if="!canReview && canMark" type="button" :class="[action, markIsPrimary ? primary : secondary]"
      :data-primary-action="markIsPrimary ? '' : undefined"
      title="仅记录线下已买，不生成线上采购单" :disabled="busy" @click="emit('mark')">标记已下单</button>

    <button v-if="canSend" type="button" :class="[action, primary]" :disabled="busy"
      :aria-label="'发送排期订单 ' + row.contract_no + ' 给供应商'" @click="emit('send')">发给供应商</button>
    <button v-if="canInspectCandidates" type="button" :class="[action, primary]" :disabled="busy" data-primary-action
      aria-haspopup="dialog" @click="emit('candidates', $event)">核对候选原单</button>
    <button v-else-if="canReview" type="button" :class="[action, primary]" :disabled="busy" data-primary-action
      @click="emit('review', $event)">确认已核对</button>
    <button v-else-if="canOrder" type="button" :class="[action, primary]" :disabled="busy" data-primary-action
      @click="emit('order')">去下单</button>
    <button v-else-if="canEditMark && row.manual_mark_action === 'CORRECT'" type="button" :class="[action, primary]"
      :disabled="busy" data-primary-action aria-haspopup="dialog" @click="emit('manualMark', $event)">复核已下单标记</button>
    <button v-else-if="checkSource && row.queue !== 'ORDERED'"
      type="button" :class="[action, primary]" :title="blockedLabel" :disabled="busy" data-primary-action @click="emit('source')">核对原表</button>
  </div>
</template>
