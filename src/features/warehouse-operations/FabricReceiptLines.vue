<script setup lang="ts">
import { computed } from 'vue'
import { Button } from '@/components/ui/button'
import { materialCategoryLabels, type MaterialCategory } from '@/api/fabricReceiving'
import WarehouseLocationPicker from './WarehouseLocationPicker.vue'
import { quantityText, receiptCountFields, receiptNetQuantity, receiptQuantity, receiptRowTotal, type ReceiptRow } from './receiptQuantities'

const props = defineProps<{
  rows: ReceiptRow[]
  locations: { id: string; label: string; status?: string; category?: string }[]
  category: MaterialCategory | ''
  unit: string
  item?: number
  disabled?: boolean
  retainUnavailable?: boolean
  atLimit: boolean
}>()
const emit = defineEmits<{ add: [sameLot?: ReceiptRow]; remove: [key: number] }>()
const anomalies = receiptCountFields.slice(1)
const totals = computed(() => receiptRowTotal(props.rows))
const fabric = computed(() => props.category === 'FABRIC')
const invalid = computed(() => props.rows.some(row => row.counted_quantity && receiptNetQuantity(row) === undefined))
const quantityLabel = (index: number, field: string) => props.item ? `物料${props.item}明细${index + 1}${field}` : `第${index + 1}项${field}`
function accepted(row: ReceiptRow) {
  const value = receiptNetQuantity(row)
  return value === undefined ? '—' : quantityText(value)
}
</script>

<template>
  <section class="receipt-lines">
    <div class="fabric-intake-section-heading">
      <h3>收货明细</h3>
      <Button variant="outline" size="sm" type="button" :disabled="atLimit" @click="emit('add')">＋ 增加明细</Button>
    </div>
    <div class="receipt-lines-guide">
      <span>左侧必填 · Tab 连续填写</span>
      <span v-if="category">仓位限{{ materialCategoryLabels[category] }}分区</span>
      <span class="receipt-lines-guide-optional">选填 / 异常 · 默认 0，正常收货可跳过</span>
    </div>
    <div class="receipt-lines-wrap" role="region" aria-label="逐卷收货明细">
      <table class="fabric-intake-table receipt-lines-table" :class="{ 'receipt-lines-fabric': fabric }">
        <thead><tr>
          <th scope="col" class="fabric-intake-index">序号</th>
          <th scope="col">实点数量 <span>*</span></th>
          <th v-if="fabric" scope="col">缸号 <span>*</span></th>
          <th scope="col">仓位 <span>*</span></th>
          <th v-if="fabric" scope="col" class="receipt-lines-optional receipt-lines-divider">卷号（选填）</th>
          <th v-for="(field, index) in anomalies" :key="field.key" scope="col" class="receipt-lines-optional receipt-lines-number" :class="{ 'receipt-lines-divider': !fabric && index === 0 }">{{ field.label.replace(/数量$/, '') }}</th>
          <th scope="col" class="receipt-lines-net">入库数量</th>
          <th scope="col" class="receipt-lines-actions">操作</th>
        </tr></thead>
        <tbody><tr v-for="(row, index) in rows" :key="row.key">
          <td class="fabric-intake-index">{{ index + 1 }}</td>
          <td data-label="实点数量 *"><input v-model="row.counted_quantity" :aria-label="quantityLabel(index, '实点数量')" inputmode="decimal" maxlength="32" placeholder="现场实点" required /></td>
          <td v-if="fabric" data-label="缸号 *"><input v-model="row.dye_lot" :aria-label="quantityLabel(index, '缸号')" placeholder="染色批次号" maxlength="128" required /></td>
          <td data-label="仓位 *"><WarehouseLocationPicker v-model="row.location_id" :locations="locations" :category="category" :disabled="disabled" :label="quantityLabel(index, '仓位')" :retain-unavailable="retainUnavailable" short-help hide-zone-hint /></td>
          <td v-if="fabric" data-label="卷号（选填）" class="receipt-lines-optional receipt-lines-divider"><input v-model="row.roll_no" :aria-label="quantityLabel(index, '卷号')" placeholder="单卷编号" maxlength="128" /></td>
          <td v-for="(field, fieldIndex) in anomalies" :key="field.key" :data-label="field.label.replace(/数量$/, '')" class="receipt-lines-optional receipt-lines-number"
            :class="{ 'receipt-lines-divider': !fabric && fieldIndex === 0, 'receipt-lines-nonzero': (receiptQuantity(row[field.key]) ?? 0n) > 0n }">
            <input v-model="row[field.key]" :aria-label="quantityLabel(index, field.label)" inputmode="decimal" maxlength="32" placeholder="0" @blur="row[field.key] ||= '0'" />
          </td>
          <td data-label="入库数量" class="receipt-lines-net"><output :aria-label="quantityLabel(index, '入库数量')">{{ accepted(row) }}</output></td>
          <td class="receipt-lines-actions">
            <Button v-if="fabric" variant="outline" size="sm" type="button" :disabled="atLimit" :aria-label="quantityLabel(index, '同缸新增一卷')" @click="emit('add', row)">同缸新增一卷</Button>
            <Button v-if="rows.length > 1" variant="ghost" size="sm" type="button" :aria-label="`移除${quantityLabel(index, '')}`" @click="emit('remove', row.key)">移除</Button>
          </td>
        </tr></tbody>
      </table>
    </div>
    <p v-if="invalid" class="fabric-intake-error" role="alert">数量须非负、最多六位小数；不可用合计不得超过实点。</p>
    <div class="receipt-lines-summary" aria-label="本次数量汇总" aria-live="polite">
      <span>共 {{ rows.length }} 项明细 · 实点合计 {{ totals.counted ?? '—' }} {{ unit }} · <strong>净入库合计 {{ totals.accepted ?? '—' }} {{ unit }}</strong></span>
      <span v-if="(receiptQuantity(totals.returned ?? '') ?? 0n) > 0n" class="receipt-lines-return">当场退供应商 {{ totals.returned }} {{ unit }}（破损 {{ totals.damaged }} / 拒收 {{ totals.rejected }} / 其他 {{ totals.other }}）</span>
    </div>
  </section>
</template>

<style scoped>
.receipt-lines-guide,.receipt-lines-summary { display:flex; align-items:center; flex-wrap:wrap; gap:6px 14px; font-size:12px; color:var(--muted-foreground); }
.receipt-lines-guide { margin-bottom:8px; }
.receipt-lines-guide-optional,.receipt-lines-return { margin-inline-start:auto; }
.receipt-lines-guide-optional { border-inline-start:1px dashed var(--border); padding-inline-start:12px; }
.receipt-lines-wrap { border:1px solid var(--border); border-radius:8px; overflow:auto; }
.receipt-lines-table th,.receipt-lines-table td { padding:8px 7px; }
.receipt-lines-table th.fabric-intake-index { width:46px; }
.receipt-lines-table th.receipt-lines-number { width:80px; white-space:nowrap; }
.receipt-lines-table th.receipt-lines-net { width:78px; }
.receipt-lines-table th.receipt-lines-actions { width:72px; }
.receipt-lines-fabric th.receipt-lines-actions { width:157px; }
.receipt-lines-table td.receipt-lines-optional { background:color-mix(in srgb,var(--muted) 64%,var(--card)); }
.receipt-lines-table .receipt-lines-divider { border-inline-start:1px dashed var(--border); }
.receipt-lines-number :deep(input) { text-align:end; color:var(--muted-foreground); font-variant-numeric:tabular-nums; }
.receipt-lines-table .receipt-lines-nonzero input { color:#9a3412; background:#fff7ed; font-weight:600; }
.receipt-lines-net output { display:block; padding:8px 0; font-weight:650; color:var(--primary); font-variant-numeric:tabular-nums; }
.receipt-lines-actions { text-align:end; white-space:nowrap; }
.receipt-lines-actions button:last-child { margin-inline-end:0; }
.receipt-lines-actions button { font-size:12px; padding-inline:7px; min-height:34px; }
.receipt-lines-summary { justify-content:space-between; padding:10px 0 0; font-variant-numeric:tabular-nums; }
.receipt-lines-summary strong { color:var(--primary); }
.receipt-lines-return { color:#9a3412; font-weight:600; }
@media (min-width:701px) {
  .receipt-lines-table { min-width:650px; }
  .receipt-lines-fabric { min-width:875px; }
}
@media (max-width:700px) {
  .receipt-lines-guide-optional,.receipt-lines-return { margin-inline-start:0; }
  .receipt-lines-guide-optional { border:0; padding:0; }
  .receipt-lines-table td { padding:0; }
  .receipt-lines-table .receipt-lines-optional { padding:5px; border-radius:5px; }
  .receipt-lines-table .receipt-lines-divider { border:0; }
  .receipt-lines-actions { align-self:end; }
}
</style>
