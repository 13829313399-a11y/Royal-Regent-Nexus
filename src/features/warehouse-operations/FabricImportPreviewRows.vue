<script setup lang="ts">
import type { ImportAction, PurchaseFacts, PurchasePreviewRow } from '@/api/fabricProcurement'
import { fabricCustomerLabel } from './fabricDisplay'

defineProps<{
  rows: PurchasePreviewRow[]
  disabled?: boolean
  labels: Partial<Record<keyof PurchaseFacts, string>>
  show: (value: unknown) => string
  fact: (field: string, value: unknown) => string
}>()
const selected = defineModel<Record<string, string>>({ required: true })
const actions: Record<Exclude<ImportAction, 'ALL'>, string> = {
  NEW: '新增', UPDATE: '更新', UNCHANGED: '内容相同', BLOCKED: '待核对', EXCLUDED: '已排除',
}
function confirm(key: string, value: string) {
  const choices = { ...selected.value }
  if (value) choices[key] = value
  else delete choices[key]
  selected.value = choices
}
</script>

<template>
  <div class="warehouse-table-scroll fabric-preview-rows" role="region" aria-label="采购导入核对明细" tabindex="0">
    <table>
      <thead><tr><th>核对结果 / 来源</th><th>采购单 / 往来方 / 客户</th><th>物料 / 放产</th><th>数量 / 原价</th><th>复期与核对</th></tr></thead>
      <tbody>
        <tr v-for="row in rows" :key="row.row_key" :data-action="row.action">
          <td data-label="来源"><strong>{{ actions[row.action] }}</strong><small>{{ row.sheet }} 第 {{ row.row_number }} 行</small></td>
          <td data-label="原单与客户">
            <strong>{{ row.facts.order_no || '单号待核对' }}</strong><small>{{ row.facts.supplier }}</small>
            <small>客户 · {{ fabricCustomerLabel(row.facts.customer_name) }}<template v-if="row.facts.customer_basis"> · {{ row.facts.customer_basis }}</template></small>
            <label v-if="row.customer_suggestions?.length && row.action !== 'EXCLUDED' && row.action !== 'BLOCKED'" class="customer-confirm">
              核对货号建议
              <select :aria-label="'确认 ' + row.sheet + ' 第 ' + row.row_number + ' 行客户'" :disabled="disabled" :value="selected[row.row_key] ?? ''" @change="confirm(row.row_key, ($event.target as HTMLSelectElement).value)">
                <option value="">暂不填写</option><option v-for="customer in row.customer_suggestions" :key="customer" :value="customer">{{ customer }}</option>
              </select>
            </label>
          </td>
          <td data-label="物料与放产">{{ row.facts.material_code }}<small>{{ row.facts.material_name }}</small><small v-if="row.facts.production_no || row.facts.style_no">{{ [row.facts.production_no, row.facts.style_no].filter(Boolean).join(' · ') }}</small></td>
          <td data-label="数量与原价">
            <template v-if="row.facts.source_category === 'RETURN'">退货 {{ show(row.facts.return_quantity) }} {{ row.facts.unit }}<small>{{ [row.facts.return_no, row.facts.return_date, row.facts.return_reason].filter(Boolean).join(' · ') }}</small></template>
            <template v-else>订货 {{ show(row.facts.ordered_quantity) }} {{ row.facts.unit }}<small>采购已回 {{ show(row.facts.reported_received_quantity) }}</small><small>参考单价 {{ show(row.facts.unit_price) }} {{ row.facts.currency || 'CNY' }}</small></template>
          </td>
          <td data-label="复期与核对">
            <p v-if="row.facts.second_reply_date || row.facts.supplier_reply_date">复期 {{ row.facts.second_reply_date || row.facts.supplier_reply_date }}</p>
            <p v-if="row.facts.second_reply || row.facts.supplier_reply">{{ row.facts.second_reply_note || row.facts.second_reply || row.facts.supplier_reply_note || row.facts.supplier_reply }}</p>
            <p v-for="problem in row.errors" :key="problem" class="preview-issue">{{ problem }}</p>
            <p v-if="row.exclusion">{{ row.exclusion }}</p>
            <p v-for="warning in row.warnings" :key="warning">{{ warning }}</p>
            <p v-for="field in row.changes" :key="field">{{ labels[field as keyof PurchaseFacts] || field }}：{{ fact(field, row.previous?.[field as keyof PurchaseFacts]) }} → {{ fact(field, row.facts[field as keyof PurchaseFacts]) }}</p>
          </td>
        </tr>
      </tbody>
    </table>
  </div>
</template>

<style scoped>
.fabric-preview-rows td { vertical-align: top; overflow-wrap: anywhere; }
.fabric-preview-rows td:last-child { min-width: 15ch; }
.fabric-preview-rows small { display: block; margin-top: 2px; color: var(--muted-foreground); }
.fabric-preview-rows p { margin: 0 0 4px; font-size: .8125rem; }
.preview-issue { color: var(--destructive); }
.customer-confirm { display: grid; gap: 4px; padding: 6px 8px; margin-top: 4px; border-radius: 6px; background: #fffbeb; color: #78350f; font-size: .8125rem; }
.customer-confirm select { min-height: 32px; border: 1px solid #d6a966; padding: 4px; border-radius: 4px; background: var(--card); color: var(--foreground); }
@media (max-width: 639px) {
  .fabric-preview-rows table { display: block; min-width: 0; }
  .fabric-preview-rows thead { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }
  .fabric-preview-rows tbody { display: grid; gap: 10px; padding: 8px; }
  .fabric-preview-rows tr { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); border: 1px solid var(--border); border-radius: 8px; }
  .fabric-preview-rows td { display: block; min-width: 0; border: 0; }
  .fabric-preview-rows td:last-child { grid-column: 1 / -1; }
  .fabric-preview-rows td::before { content: attr(data-label); display: block; color: var(--muted-foreground); font-size: .75rem; }
  .customer-confirm select { min-height: 44px; }
}
</style>
