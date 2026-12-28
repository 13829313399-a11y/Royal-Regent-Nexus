<script setup lang="ts">
import { useId } from 'vue'
import type { HandoverLine } from '@/api/materialHandover'
import { priceLabels, type PriceEdit, type selectReceiptPrice, type previewReceipt } from './receiptPrice'

const props = defineProps<{
  line: HandoverLine
  pricing: ReturnType<typeof selectReceiptPrice> & { preview: ReturnType<typeof previewReceipt> }
}>()
const emit = defineEmits<{ edit: [value: PriceEdit] }>()
const name = useId()
function update(patch: Partial<PriceEdit>) {
  emit('edit', { ...props.pricing.current, ...patch })
}
</script>

<template>
  <fieldset class="intake">
    <legend>本次入库单价（人民币）</legend>
    <div class="price-row">
      <label v-for="option in pricing.options" :key="option.source">
        <input type="radio" :name="name" :value="option.source" :checked="pricing.current.source === option.source"
          @change="update({ source: option.source })" />
        {{ priceLabels[option.source] }} <strong>{{ option.unit_price }} {{ option.currency }}/{{ line.unit }}</strong>
      </label>
      <label>
        <input type="radio" :name="name" value="MANUAL" :checked="pricing.current.source === 'MANUAL'"
          @change="update({ source: 'MANUAL' })" />手填单价
      </label>
      <label v-if="!pricing.options.length">
        <input type="radio" :name="name" value="" :checked="!pricing.current.source" @change="update({ source: '' })" />待核价
      </label>
      <div v-if="pricing.current.source === 'MANUAL'" class="edit-price">
        <input inputmode="decimal" maxlength="19" :aria-label="line.id + '手填入库单价'" :placeholder="'每' + line.unit + '单价'"
          :aria-invalid="pricing.invalid" :value="pricing.current.manual" @input="update({ manual: ($event.target as HTMLInputElement).value })" />
        CNY /{{ line.unit }}
      </div>
      <output aria-live="polite">本次金额 <strong>{{ pricing.preview?.amount !== undefined
        ? pricing.preview.amount + ' ' + pricing.choice?.currency : pricing.choice ? '—' : '待核价' }}</strong></output>
    </div>
    <small v-if="pricing.invalid" role="alert">请填写非负单价，最多 6 位小数。</small>
    <small v-if="pricing.preview?.unavailable" role="status">采购数量超出可预览的精度或范围，请核对原采购单。入库金额按原始数量计算。</small>
    <small v-if="line.unit_price && !pricing.options.some(p => p.source === 'DELIVERY')">
      送货价 {{ line.unit_price }} {{ line.currency || '币种未注明' }}/{{ line.price_unit || '单位未注明' }} 仅供核对，请按实收单位确认人民币单价。
    </small>
    <small v-if="pricing.preview && pricing.preview.free !== '0'">其中 {{ pricing.preview.free }} {{ line.unit }} 超出订购量，按免费计算。</small>
  </fieldset>
</template>

<style scoped>
.intake { min-width: 0; margin: 0; padding: 0; border: 0; color: var(--foreground); font-size: 13px; }
legend { padding: 0; font-weight: 600; }
.price-row,.edit-price,.price-row label,output { display: flex; align-items: center; gap: 6px; }
.price-row { margin-top: 6px; gap: 6px 16px; flex-wrap: wrap; }
.price-row label { min-height: 32px; cursor: pointer; flex-wrap: wrap; }
.price-row label:has(:checked),output strong { color: var(--primary); }
.price-row input[type=radio] { accent-color: var(--primary); width: 16px; height: 16px; margin: 0; }
.edit-price input { background: var(--card); border: 1px solid var(--border); border-radius: 6px; padding: 6px 8px; min-width: 0; }
.edit-price input { width: 132px; }
.edit-price { min-width: 0; white-space: nowrap; }
output { margin-left: auto; overflow-wrap: anywhere; }
strong { font-variant-numeric: tabular-nums; }
output strong { font-size: 16px; }
small { display: block; font-size: 13px; color: #854d0e; margin-top: 4px; }
.intake :focus-visible { outline: 2px solid var(--ring); outline-offset: 2px; }
@media (max-width: 660px) {
  .price-row { align-items: stretch; flex-direction: column; gap: 2px; }
  .price-row label,.edit-price input { min-height: 44px; }
  .price-row input[type=radio] { flex: 0 0 18px; height: 18px; }
  output { margin: 6px 0 0; justify-content: space-between; }
}
</style>
