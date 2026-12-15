<script setup lang="ts">
import { computed } from 'vue'
import { ChevronRight } from '@lucide/vue'
import type { MonthlyDispute } from '@/api/cartonSupplierSettlement'

const props = defineProps<{ record: MonthlyDispute; currency: string; available: Set<string>; review?: boolean; result?: string }>()
defineEmits<{ locate: [key?: string] }>()

type Line = MonthlyDispute['lines'][number]
type Values = NonNullable<Line['after']>
const labels = {
  RECEIPT: { document: '送货单', effect: '计入货款' },
  RETURN: { document: '退货单', effect: '退货扣减' },
  RETURN_REFUND: { document: '现金退款凭证', effect: '现金退款加回' },
}
const currencyLabel = computed(() => props.currency === 'CNY' ? '元' : ' ' + props.currency)
const compareLabel = computed(() => props.record.next_version ? '第 ' + props.record.next_version + ' 版' : '当前')
const hasComparison = computed(() => Boolean(props.record.version || props.record.next_version || props.review))
const money = new Intl.NumberFormat('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 6 })
const units = new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 4 })
const amount = (value: string | null) => value == null ? '待核实' : money.format(Number(value)) + currencyLabel.value
// Compare unrounded ledger values. Different decimal padding alone is not a change.
const normalized = (value: string | null) => value?.replace(/(\.\d*?)0+$/, '$1').replace(/\.$/, '')
const netChange = computed(() => {
  const { net, next_net } = props.record
  if (net == null || next_net == null) return '金额待核实'
  return normalized(net) === normalized(next_net) ? '金额未变' : '金额有变化'
})
const quantity = (value: string | null, unit?: string) =>
  value == null ? '数量待核实' : units.format(Number(value)) + (unit ? ' ' + unit : '')
const originalLabel = computed(() => props.record.version ? '第 ' + props.record.version + ' 版' : '原记录')
const documents = computed(() => {
  const counts = new Map<string, number>()
  const positions = new Map<string, number>()
  for (const row of props.record.lines) counts.set(row.document_no, (counts.get(row.document_no) ?? 0) + 1)
  return props.record.lines.map(line => {
    const no = line.document_no
    const index = (positions.get(no) ?? 0) + 1
    positions.set(no, index)
    const suffix = (counts.get(no) ?? 0) > 1 ? ' · ' + [line.item_no, '#' + index].filter(Boolean).join(' ') : ''
    return { line, label: (no || '无单号') + suffix }
  })
})
const changes = computed(() => {
  const rows: { key: string; label: string; before: string; after: string }[] = []
  if (!hasComparison.value) return rows
  for (const { line, label } of documents.value) {
    const after = line.after
    const effect = labels[line.kind].effect
    if (!after) {
      rows.push({ key: line.source_key, label: label + ' · ' + effect, before: amount(line.amount), after: compareLabel.value + '已无此行' })
      continue
    }
    const compare = (field: keyof Values, name: string, format = amount) => {
      if (normalized(line[field]) !== normalized(after[field])) {
        rows.push({ key: line.source_key, label: label + ' · ' + name, before: format(line[field]), after: format(after[field]) })
      }
    }
    if (line.kind !== 'RETURN_REFUND') {
      compare('quantity', '数量', value => quantity(value, line.unit))
      compare('unit_price', '单价')
    }
    compare('amount', effect)
  }
  return rows
})
const party = computed(() => props.record.party === 'INTERNAL' ? '仓库' : '东康')
const subject = computed(() => {
  const first = changes.value[0]
  if (!first) return props.record.reason || '整月对账'
  const count = new Set(changes.value.map(row => row.key)).size
  const more = count > 1 ? ' 等 ' + count + ' 行' : ''
  return first.label + ' ' + first.before + ' → ' + first.after + more
})
const netSummary = computed(() => {
  const { net, next_net } = props.record
  if (netChange.value !== '金额有变化') return netChange.value
  return '应结 ' + amount(net) + ' → ' + amount(next_net)
})
</script>

<template>
  <component :is="review ? 'div' : 'details'" class="group/record min-w-0">
    <summary v-if="!review" class="flex cursor-pointer list-none flex-wrap items-center gap-x-3 gap-y-1 rounded text-xs text-slate-700 hover:text-teal-800 focus-visible:outline focus-visible:outline-2 focus-visible:outline-teal-700">
      <span class="flex items-center gap-1 font-semibold text-slate-900">
        <ChevronRight aria-hidden="true" class="size-4 text-teal-700 group-open/record:rotate-90" />
        {{ party }}提出异议
      </span>
      <span class="min-w-0 flex-1 basis-48 truncate" :title="subject">{{ subject }}</span>
      <span v-if="hasComparison" class="tabular-nums">{{ netSummary }}</span>
      <strong class="text-teal-800">{{ result || (record.version ? '待重新核对' : '早期记录') }}</strong>
    </summary>
    <article :class="{ 'mt-3': !review }" class="min-w-0 space-y-2 break-words text-xs leading-relaxed text-slate-700 [overflow-wrap:anywhere]">
      <div class="flex flex-wrap items-center gap-x-3 gap-y-1">
        <strong class="text-slate-900">{{ record.version ? '第 ' + record.version + ' 版' : '早期记录' }} · {{ party }}提出异议</strong>
        <span class="text-slate-500">{{ record.at?.replace('T', ' ').slice(0, 16) }}</span>
      </div>
      <div class="flex flex-wrap items-baseline gap-x-3 gap-y-1 rounded-lg bg-amber-50 px-3 py-2 text-amber-950">
        <strong>提出的问题</strong>
        <p class="min-w-0 flex-1 basis-60 whitespace-pre-wrap text-sm leading-relaxed">{{ record.reason }}</p>
      </div>
      <div v-if="documents.length" class="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <strong class="text-slate-900">涉及单据</strong>
        <div class="flex min-w-0 flex-1 basis-60 flex-wrap items-center gap-x-4 gap-y-1">
          <template v-for="{ line, label } in documents" :key="line.source_key">
            <button v-if="available.has(line.source_key)" type="button"
              class="min-w-0 rounded py-1 font-semibold text-teal-800 underline underline-offset-4 hover:text-teal-950 focus-visible:outline focus-visible:outline-2 focus-visible:outline-teal-700"
              :aria-label="'查看本月原行 · ' + labels[line.kind].document + ' ' + label"
              @click="$emit('locate', line.source_key)">{{ label }}</button>
            <span v-else>{{ label }}（当前月账已无此行）</span>
          </template>
        </div>
      </div>
      <div v-else class="flex flex-wrap items-center gap-2">
        <strong>核对范围</strong><span>整月对账，未指定单据</span>
        <button v-if="!review" type="button" class="carton-workspace-button" @click="$emit('locate')">查看本月明细</button>
      </div>
      <div v-if="changes.length" class="max-h-64 max-w-2xl overflow-auto rounded-lg border border-slate-200">
        <table class="w-full text-left text-xs tabular-nums">
          <thead class="sticky top-0 bg-slate-50 text-slate-600">
            <tr>
              <th scope="col" class="px-3 py-2">变更项目</th>
              <th scope="col" class="px-3 py-2 text-right">{{ originalLabel }}</th>
              <th scope="col" class="px-3 py-2 text-right">{{ compareLabel }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in changes" :key="row.label" class="border-t border-slate-100">
              <th scope="row" class="px-3 py-2 font-medium">{{ row.label }}</th>
              <td class="px-3 py-2 text-right">{{ row.before }}</td>
              <td class="px-3 py-2 text-right font-semibold text-teal-800">{{ row.after }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <div class="flex flex-wrap items-baseline gap-x-3 gap-y-1 tabular-nums">
        <strong class="text-slate-900">全月应结</strong>
        <span>{{ originalLabel }} {{ amount(record.net) }}</span>
        <template v-if="hasComparison">
          <span aria-hidden="true">→</span>
          <strong class="text-sm text-slate-900">{{ compareLabel }} {{ amount(record.next_net) }}</strong>
          <span>{{ netChange }}</span>
          <span v-if="record.version && record.changed" class="text-amber-800">月账依据有变化，请核对明细</span>
        </template>
        <span v-else>早期记录未关联新版</span>
      </div>
      <div v-if="result || (record.version && !record.next_version)" class="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <strong class="text-slate-900">处理结果</strong>
        <span>{{ result ? compareLabel + ' · ' + result : '待重新核对' }}</span>
      </div>
      <div v-if="record.review_note || (!review && record.next_version)" class="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <strong class="text-slate-900">核对说明</strong>
        <p class="min-w-0 flex-1 basis-60 whitespace-pre-wrap">{{ record.review_note || '未填写' }}</p>
      </div>
      <component :is="review ? 'details' : 'div'" v-if="documents.length" class="text-slate-600">
        <summary v-if="review" class="w-fit cursor-pointer py-1 font-medium text-teal-800">查看原始明细（{{ documents.length }}）</summary>
        <strong v-else class="text-slate-900">原始明细（{{ documents.length }}）</strong>
        <ul class="mt-1 max-h-56 divide-y divide-slate-200 overflow-auto rounded-lg border border-slate-200 bg-white">
          <li v-for="{ line, label } in documents" :key="line.source_key" class="flex flex-wrap items-baseline gap-x-4 gap-y-1 px-3 py-2 tabular-nums">
            <strong class="text-slate-900">{{ labels[line.kind].document }} {{ label }}</strong>
            <span>{{ [line.item_no, line.packaging_type, line.specification].filter(Boolean).join(' · ') }}</span>
            <span v-if="line.kind !== 'RETURN_REFUND'">{{ quantity(line.quantity, line.unit) }} · 单价 {{ amount(line.unit_price) }}</span>
            <strong :class="line.kind === 'RETURN' ? 'text-rose-800' : 'text-slate-900'">{{ labels[line.kind].effect }} {{ amount(line.amount) }}</strong>
          </li>
        </ul>
      </component>
    </article>
  </component>
</template>
