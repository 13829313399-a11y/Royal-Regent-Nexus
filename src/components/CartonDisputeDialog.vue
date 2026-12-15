<script setup lang="ts">
import { computed, ref } from 'vue'
import CartonOrderDetailDialog from './CartonOrderDetailDialog.vue'
import CartonDisputeRecord from './CartonDisputeRecord.vue'
import type { MonthlyDispute, MonthlySettlementLine } from '@/api/cartonSupplierSettlement'

const props = defineProps<{
  review?: MonthlyDispute
  context: string
  currency: string
  rows: MonthlySettlementLine[]
  available: Set<string>
  busy: boolean
  blocked: boolean
  error: string
}>()
const emit = defineEmits<{
  close: []
  locate: [key?: string]
  send: [text: string, keys: string[]]
  restore: [event: Event]
}>()
const selected = ref<string[]>([])
const scope = ref<'lines' | 'month'>(props.rows.length ? 'lines' : 'month')
const query = ref('')
const note = ref('')
const filtered = computed(() => {
  const q = query.value.trim().toLowerCase()
  return !q ? props.rows : props.rows.filter(row =>
    [row.document_no, row.item_no, row.specification, row.contract_no, row.customer_name].some(t => t?.toLowerCase().includes(q)))
})
const keySet = computed(() => new Set(selected.value))
const quantity = (value: string) => Number(value).toLocaleString('zh-CN', { maximumFractionDigits: 4 })
const price = (value: string | null) => value === null ? '待核价' :
  Number(value).toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 6 })
const ready = computed(() => !props.blocked && (props.review || (
  Array.from(note.value.trim()).length >= 4 && (scope.value === 'month' || selected.value.length > 0 && selected.value.length <= 2000))))
const firstAvailable = computed(() => props.review?.lines.find(l => props.available.has(l.source_key))?.source_key)
function send() {
  if (!ready.value) return
  emit('send', note.value.trim(), props.review || scope.value === 'month' ? [] : selected.value.slice())
}
</script>

<template>
  <CartonOrderDetailDialog compact :title="review ? '确认前，请复核这笔异议' : '提出对账异议'" :description="context"
    :busy="busy" :close-label="review ? '取消确认' : '取消异议'" @close="emit('close')" @close-auto-focus="emit('restore', $event)">
    <fieldset class="min-w-0 space-y-3 text-sm text-slate-800" :disabled="busy">
      <template v-if="review">
        <CartonDisputeRecord :record="review" :currency="currency" :available="available" review @locate="emit('locate', $event)" />
        <p class="text-xs leading-relaxed text-slate-600">如有差错，请先更正原单，核对更新后的金额。若双方已核实当前账单无误，可直接重新确认，无需补交沟通记录。另一方仍需确认新版。</p>
        <label v-if="review.version" class="block text-xs font-semibold">核对说明（选填，双方可见）
          <textarea v-model="note" maxlength="2000" rows="2" class="mt-1.5 block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-normal" placeholder="填写实际核对结果，如有更正请说明依据" />
        </label>
      </template>
      <template v-else>
        <div class="flex flex-wrap items-center gap-x-5 gap-y-2">
          <label class="flex items-center gap-2 font-medium"><input v-model="scope" type="radio" value="lines" class="size-4 accent-teal-700" :disabled="!rows.length">指定明细</label>
          <label class="flex items-center gap-2 font-medium"><input v-model="scope" type="radio" value="month" class="size-4 accent-teal-700">整月账单</label>
          <span v-if="scope === 'lines'" class="ml-auto text-xs font-medium text-teal-800" role="status">已选 {{ selected.length }} 条</span>
        </div>
        <div v-if="scope === 'lines'" class="overflow-hidden rounded-lg border border-slate-200">
          <input v-model="query" type="search" aria-label="搜索异议明细" class="block w-full border-b border-slate-200 bg-slate-50 px-3 py-2 text-sm" placeholder="搜索单号、货号、规格、合同或客户">
          <div class="max-h-[min(32dvh,16rem)] divide-y divide-slate-100 overflow-auto">
            <p v-if="!filtered.length" class="p-4 text-center text-xs text-slate-500">未找到明细，请换个关键词。已勾选的明细仍保留。</p>
            <label v-for="row in filtered" :key="row.source_key"
              class="flex cursor-pointer items-center gap-3 px-3 py-2 text-xs leading-relaxed hover:bg-teal-50/60"
              :class="{ 'bg-teal-50': keySet.has(row.source_key) }">
              <input v-model="selected" type="checkbox" class="size-4 shrink-0 accent-teal-700" :value="row.source_key">
              <span class="min-w-0 flex-1 [overflow-wrap:anywhere]">
                <strong>{{ row.document_no || '无单号' }}</strong> · {{ row.kind === 'RETURN' ? '退货' : row.kind === 'RETURN_REFUND' ? '退款' : '送货' }}
                <span class="block text-slate-600">{{ [row.item_no, row.packaging_type, row.specification, row.customer_name, row.contract_no].filter(Boolean).join(' · ') }}</span>
              </span>
              <span class="max-w-[40%] text-right tabular-nums [overflow-wrap:anywhere]">
                <strong>{{ row.amount == null ? '待核价' : (row.kind === 'RETURN' && Number(row.amount) > 0 ? '−' : '') + row.amount }}</strong>
                <span v-if="row.kind !== 'RETURN_REFUND'" class="block text-slate-600">{{ quantity(row.quantity) }} {{ row.unit }} × {{ price(row.unit_price) }}</span>
              </span>
            </label>
          </div>
          <p v-if="selected.length > 2000" role="alert" class="px-3 py-1 text-xs text-amber-900">一次最多选择 2000 条，整月问题请选择整月账单。</p>
        </div>
        <label class="block text-xs font-semibold">异议原因（至少 4 字，双方可见）
          <textarea v-model="note" maxlength="2000" rows="3" class="mt-1.5 block w-full rounded-lg border border-slate-300 px-3 py-2 text-sm font-normal"
            :placeholder="scope === 'lines' ? '请说明哪里有出入，例如约定单价 4.50 元，账上为 4.60 元' : '请说明整月差异，例如本月有一笔退货未抵扣'" />
        </label>
        <p class="text-xs leading-relaxed text-slate-600">提交后本版不能完成签认，双方核实后需重新确认全月账单。已在线下沟通，可直接关闭，无需提交。</p>
      </template>
      <p v-if="error" role="alert" class="text-sm text-red-700">{{ error }}</p>
    </fieldset>
    <template #footer>
      <button v-if="review" type="button" class="carton-workspace-button" :disabled="busy" @click="emit('locate', firstAvailable)">前往核对</button>
      <button type="button" class="carton-workspace-button carton-button-primary" :disabled="!ready" @click="send">{{ busy ? '正在提交…' : review ? '已核实，确认全月对账' : '提交异议' }}</button>
    </template>
  </CartonOrderDetailDialog>
</template>
