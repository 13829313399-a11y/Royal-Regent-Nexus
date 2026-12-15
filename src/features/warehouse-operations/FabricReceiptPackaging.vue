<script setup lang="ts">
import { computed, useId } from 'vue'
import type { ReceiptPackagingInput } from '@/api/fabricReceiving'
import type { ReceiptRow } from './receiptQuantities'
import { packagingPreview, validReceiptPackaging } from './receiptPackaging'

const props = defineProps<{
  rows: ReceiptRow[]
  locations: { id: string; label: string }[]
  unit: string
  disabled?: boolean
  label?: string
}>()
const draft = defineModel<ReceiptPackagingInput>({ required: true })
const id = useId()
const groups = computed(() => packagingPreview(props.rows, draft.value.standard_quantity))
const labels = computed(() => new Map(props.locations.map(row => [row.id, row.label])))
const invalid = computed(() => !validReceiptPackaging(draft.value, 'FABRIC'))
</script>

<template>
  <details class="receipt-packaging">
    <summary>交接包装（选填）</summary>
    <div class="receipt-packaging-controls">
      <label>整捆标准（{{ unit || '原单位' }}/捆）
        <input v-model.trim="draft.standard_quantity" inputmode="decimal" maxlength="32" placeholder="例如 20"
          :aria-label="`${label || ''}整捆标准`" :aria-invalid="invalid" :aria-describedby="invalid ? id : undefined" :disabled="disabled" />
      </label>
      <label>包装备注（选填）
        <input v-model.trim="draft.note" maxlength="1000" placeholder="实际包法不同可说明"
          :aria-label="`${label || ''}包装备注`" :disabled="disabled" />
      </label>
    </div>
    <p v-if="invalid" :id="id" class="fabric-intake-error" role="alert">整捆标准须为大于零的数字，最多六位小数。</p>
    <p class="receipt-packaging-hint">按各缸、各仓位的实点量计算。此参考随原收货保存，净入库量仍按可用实物计算。</p>
    <ul v-if="groups.length" class="receipt-packaging-preview" aria-label="交接包装预览" aria-live="polite">
      <li v-for="group in groups" :key="group.key">
        <strong>缸号 {{ group.lot }} · {{ labels.get(group.location) || group.location }}</strong>
        <span>实点 {{ group.counted }} {{ unit }} · {{ group.whole }} 整捆（每捆 {{ draft.standard_quantity }} {{ unit }}）<template v-if="group.tail"> · 1 尾捆 {{ group.tail }} {{ unit }}</template></span>
      </li>
    </ul>
  </details>
</template>

<style scoped>
.receipt-packaging { margin: 12px 0; padding: 10px 12px; border: 1px solid var(--border); border-radius: 8px; background: var(--card); font-size: 13px; }
.receipt-packaging summary { font-weight: 600; cursor: pointer; }
.receipt-packaging-controls { display: grid; grid-template-columns: minmax(120px, .42fr) minmax(0, 1fr); gap: 12px; margin-top: 12px; }
.receipt-packaging-controls label { display: grid; gap: 6px; }
.receipt-packaging-controls input { min-width: 0; }
.receipt-packaging-hint { margin-top: 8px; color: var(--muted-foreground); }
.receipt-packaging-preview { display: grid; gap: 6px; margin: 8px 0 0; }
.receipt-packaging-preview li { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 12px; }
.receipt-packaging-preview li span { font-variant-numeric: tabular-nums; }
@media (max-width: 640px) { .receipt-packaging-controls { grid-template-columns: minmax(0, 1fr); } }
</style>
