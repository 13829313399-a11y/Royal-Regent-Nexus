<script setup lang="ts">
import { computed } from 'vue'
import type { ScheduleSummaryRow } from '@/features/carton-procurement/scheduleSummary'

const props = defineProps<{
  row: ScheduleSummaryRow; canBatch: boolean; canOrder: boolean; canMark: boolean; canReview: boolean; canSend: boolean; busy: boolean
}>()
const emit = defineEmits<{ pick: [event: MouseEvent]; order: []; send: []; mark: []; review: []; source: []; linked: [event: MouseEvent] }>()
const action = 'inline-flex h-7 shrink-0 items-center justify-center whitespace-nowrap rounded-md px-2 text-xs font-semibold disabled:opacity-45'
const primary = 'bg-teal-700 text-white hover:bg-teal-800'
const secondary = 'border border-slate-200 bg-white text-slate-700 hover:border-teal-300 hover:bg-slate-50'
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
  <div class="flex flex-nowrap items-center justify-end gap-1.5 whitespace-nowrap">
    <button v-if="canReview" type="button" :class="[action, primary]" :disabled="busy" @click="emit('review')">确认已核对</button>
    <template v-else-if="canOrder">
      <button v-if="canBatch" type="button"
        :class="[action, 'border border-teal-200 bg-teal-50/70 text-teal-800 hover:bg-teal-100']"
        :disabled="busy" @click="emit('pick', $event)">同货号批下（{{ row.same_item_batch_count }}）</button>
      <button type="button" :class="[action, primary, 'w-[54px]']" :disabled="busy" @click="emit('order')">下单</button>
    </template>
    <button v-else-if="row.orders.length" type="button" :class="[action, secondary]" :disabled="busy"
      :aria-haspopup="row.orders.length > 1 ? 'dialog' : undefined"
      @click="emit('linked', $event)">查看原单{{ row.orders.length > 1 ? `（${row.orders.length}）` : '' }}</button>
    <button v-else-if="!canMark && row.source_sheet && row.source_row && ((row.queue === 'ATTENTION' && !row.label.includes('订单类型')) || row.label === '取消数量待核' || row.label.includes('缺少合同号'))"
      type="button" :class="[action, secondary]" :title="blockedLabel" :disabled="busy" @click="emit('source')">
      {{ row.queue === 'ORDERED' ? '查看原行' : row.label === '取消数量待核' ? '核对取消数量' : '核对原表' }}
    </button>
    <span v-else-if="!canMark" class="whitespace-nowrap text-xs text-slate-400">{{ blockedLabel }}</span>
    <button v-if="canSend" type="button" :class="[action, primary]" :disabled="busy"
      :aria-label="'发送排期订单 ' + row.contract_no + ' 给供应商'" @click="emit('send')">发给供应商</button>
    <button v-if="!canReview && canMark" type="button" :class="[action, secondary, 'w-[82px]']"
      :disabled="busy" @click="emit('mark')">标记已下单</button>
    <span v-else-if="!canReview && canOrder" aria-hidden="true" class="w-[82px] shrink-0" />
  </div>
</template>
