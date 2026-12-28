<script setup lang="ts">
import { isCartonSite } from '@/features/carton-procurement/cartonSites'
import { computed, ref } from 'vue'
import CartonOrderDetailDialog from './CartonOrderDetailDialog.vue'
import { scheduleAmount } from '@/features/carton-procurement/schedulePurchaseCheck'
import type { ScheduleSummaryRow } from '@/features/carton-procurement/scheduleSummary'

const props = defineProps<{ row: ScheduleSummaryRow; busy: boolean }>()
const emit = defineEmits<{ linked: [event: MouseEvent] }>()
const detail = ref<'mother' | 'note' | 'date' | null>(null)
let opener: HTMLElement | null = null
const motherLabel = computed(() => {
  const stock = props.row.mother_hint?.stock ?? []
  if (stock.length && stock.every(line => Number(line.balance) === 0)) return '母单已购（库存0）'
  const remaining = stock.filter(line => Number(line.balance) > 0)
  if (remaining.length !== 1) return remaining.length ? '母单有余' : '核母单'
  const line = remaining[0]!
  const unit = /箱/.test(line.packaging_type) && ['个', '箱'].includes(line.unit) ? '箱' : line.unit
  return `母单余 ${scheduleAmount(line.balance)} ${unit}`
})
const statusText = computed(() => {
  const { row } = props
  if (row.date_lost) return '原来有交期，新表交期读不出'
  if (row.after_order_change) return '下单后排期有变化，先核对'
  if (row.label === '排期有新变动待核') return row.manual_ordered ? '排期有变化，先核对' : '排期有变化'
  if (row.label === '待核对并确认下单') return '已有采购单，等确认'
  if (row.label === '前版有效行 · 等待核实冲突') return '新版有冲突，先核对'
  if (row.label === '取消数量待核') return '排期取消了，先核对剩余数量'
  if (row.label === '退单待核对') return '排期已退，核对原采购单'
  return row.label.replace('缺少订单身份', '原表缺合同号、货号或 SO／PO，不能确认这单')
    .replace('缺少有效数量', '原表没有有效数量，先核对')
    .replace('同批重号', '同一份排期有重号，先核对')
})
const lostDate = computed(() => props.row.changes.find(change => change.field === '客户交期'))
const statusHelp = computed(() => props.row.label === '取消数量待核'
  ? '先核对取消后是否还有需求。原表更正为零并补导后，未下单记录自动归历史。'
  : props.row.label)

function open(kind: NonNullable<typeof detail.value>, event: MouseEvent) {
  opener = event.currentTarget as HTMLElement
  detail.value = kind
}
function restoreFocus(event: Event) {
  if (opener?.isConnected) {
    event.preventDefault()
    opener.focus()
  }
  opener = null
}
</script>

<template>
  <div class="min-w-0 space-y-0.5">
    <div class="flex min-w-0 flex-wrap items-center gap-x-1 gap-y-0.5">
      <button v-if="row.date_lost" type="button" aria-haspopup="dialog" title="查看原有效日期和新版原文"
        class="min-w-0 text-left font-semibold leading-4 text-amber-900 underline decoration-dotted underline-offset-2 focus-visible:outline focus-visible:outline-teal-700"
        @click="open('date', $event)">{{ statusText }}</button>
      <span v-else class="min-w-0 line-clamp-2 font-semibold leading-4"
        :class="row.after_order_change ? 'text-red-700' : row.queue === 'ATTENTION' ? 'text-amber-900' : 'text-slate-700'"
        :title="statusHelp">{{ statusText }}</span>
      <span v-if="row.paused" class="shrink-0 rounded bg-amber-100 px-1 py-0.5 text-amber-950" title="暂停 · 下单前核实">暂停</span>
      <button v-if="row.mother_hint" type="button" aria-haspopup="dialog" :title="motherLabel + ' · 查看母单明细'"
        class="min-h-6 min-w-0 max-w-[48%] shrink-0 truncate rounded bg-amber-100 px-1.5 py-0.5 font-medium text-amber-950 underline decoration-dotted underline-offset-2 hover:bg-amber-200 focus-visible:outline focus-visible:outline-teal-700"
        @click="open('mother', $event)">{{ motherLabel }}</button>
      <span v-if="row.manual_ordered && (isCartonSite(row.factory_id) ? row.label !== '线下已订' : row.queue === 'ATTENTION')"
        class="shrink-0 rounded bg-teal-50 px-1 py-0.5 text-teal-800" title="人工标记，不生成采购单">
        {{ isCartonSite(row.factory_id) ? '线下已订' : '已标下单' }}
      </span>
    </div>
    <button v-if="row.orders.length" type="button"
      class="flex min-w-0 max-w-full items-center gap-1 whitespace-nowrap text-left font-semibold leading-4 text-teal-800 hover:underline"
      :title="row.orders.map(order => order.order_no).join('、')" :aria-haspopup="row.orders.length > 1 ? 'dialog' : undefined"
      :disabled="busy" @click="emit('linked', $event)">
      <span class="shrink-0">{{ isCartonSite(row.factory_id) ? '采购单' : '原单' }}</span>
      <span class="min-w-0 truncate">{{ row.orders[0]?.order_no }}</span>
      <span v-if="row.orders.length > 1" class="shrink-0">等 {{ row.orders.length }} 张</span>
    </button>
    <button v-else-if="row.note?.trim()" type="button" aria-haspopup="dialog" :title="row.note"
      class="block w-full min-w-0 truncate text-left leading-4 text-slate-600 hover:text-teal-800 hover:underline"
      @click="open('note', $event)">备注 {{ row.note }}</button>
  </div>

  <Teleport v-if="detail" to="body">
    <CartonOrderDetailDialog narrow
      :title="detail === 'mother' ? '母单明细' : detail === 'date' ? '有效交期丢失待核' : '原表备注'"
      :description="detail === 'mother' ? '下单前核对同合同、同货号的库存与采购。' : detail === 'date' ? '对照原有效日期和新版原文。' : '查看当前排期的原始记录。'"
      @close="detail = null" @close-auto-focus="restoreFocus">
      <template v-if="detail === 'mother' && row.mother_hint">
        <p class="text-sm text-slate-800">母单合同 {{ row.mother_hint.contract_no }} · 原采购单 {{ row.mother_hint.order_no }}</p>
        <p v-if="row.mother_hint.initial_product_quantity != null" class="text-sm text-slate-700">
          原采购产品数量 {{ scheduleAmount(row.mother_hint.initial_product_quantity) }}（首发）
        </p>
        <p v-if="row.mother_hint.initial_product_quantity == null || row.mother_hint.initial_product_quantity !== row.mother_hint.product_order_quantity"
          class="text-sm text-slate-700">
          采购单当前产品数量 {{ row.mother_hint.product_order_quantity != null ? scheduleAmount(row.mother_hint.product_order_quantity) : '未记录' }}
          <span v-if="row.mother_hint.initial_product_quantity == null" class="text-slate-500"> · 首发数量未证实</span>
        </p>
        <ul v-if="row.mother_hint.stock.length" class="space-y-2 text-sm text-slate-700">
          <li v-for="stock in row.mother_hint.stock" :key="`${stock.packaging_type}/${stock.unit}`">
            {{ stock.packaging_type }}（{{ stock.unit }}）入库 {{ scheduleAmount(stock.inbound) }} · 出库 {{ scheduleAmount(stock.outbound) }} · 净结存 {{ scheduleAmount(stock.balance) }}
            <span v-if="stock.opening && Number(stock.opening)"> · 期初 {{ scheduleAmount(stock.opening) }}</span>
          </li>
        </ul>
        <p v-else class="text-sm text-slate-600">未查到该母单的库存流水</p>
      </template>
      <dl v-else-if="detail === 'date' && lostDate" class="space-y-1 text-sm text-slate-800">
        <dt class="font-semibold">{{ lostDate.field }}</dt>
        <dd>原有效日期 {{ lostDate.before }}</dd>
        <dd class="whitespace-pre-wrap break-words">新版原文 {{ lostDate.after }}</dd>
      </dl>
      <p v-else class="whitespace-pre-wrap break-words text-sm text-slate-800">{{ row.note }}</p>
    </CartonOrderDetailDialog>
  </Teleport>
</template>
