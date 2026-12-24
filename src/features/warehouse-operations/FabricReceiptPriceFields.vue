<script setup lang="ts">
import { computed, ref, useId } from 'vue'
import { Button } from '@/components/ui/button'
import { receiptAmount, receiptQuantity, type ReceiptValuationSplit } from './receiptQuantities'
import { purchasePriceText } from './purchasePrice'
import type { FabricCurrency } from '@/api/fabricSources'
const props = defineProps<{ quantity?: string; segments?: ReceiptValuationSplit; unit: string; reference?: string | null; label?: string; purchaseLinked?: boolean; referenceCurrency?: FabricCurrency; customerSupply?: boolean; defaultPrice?: string; fromPrior?: boolean }>()
const price = defineModel<string>('price', { required: true })
const expanded = ref(false)
const panelId = useId()
const hasPrice = computed(() => !!price.value.trim())
const foreignQuote = computed(() => !!props.reference && !!props.referenceCurrency && props.referenceCurrency !== 'CNY')
const showFields = computed(() => !props.purchaseLinked || props.customerSupply || expanded.value || hasPrice.value || !!props.defaultPrice || foreignQuote.value)
const referenceText = computed(() => props.reference?.trim() ? purchasePriceText(props.reference, props.unit, props.referenceCurrency) : '待补价')
const amount = computed(() => props.segments === 'unavailable' ? undefined : receiptAmount(props.segments?.priced ?? props.quantity ?? '', price.value))
const priceSource = computed(() => props.fromPrior ? '前批确认价' : '采购单价')
const usingDefault = computed(() => props.defaultPrice === price.value.trim())
const amountText = computed(() => {
  if (props.customerSupply) return '0.00 CNY'
  if (!hasPrice.value) return props.defaultPrice ? '待填写人民币单价' : '待核价'
  if (receiptQuantity(price.value) === undefined) return '请核对单价'
  if (props.segments === 'unavailable') return '请核对计价数量'
  return amount.value === undefined ? '待填写实点数量' : amount.value + ' CNY'
})
</script>
<template>
  <section class="receipt-price" :aria-label="`${label || ''}入库价格`">
    <div v-if="customerSupply" class="receipt-price-status"><strong>客供物料金额为 0</strong><span>备注单价可供后续核对。</span></div>
    <div v-else-if="purchaseLinked" class="receipt-price-status">
      <strong v-if="defaultPrice && usingDefault">已带入{{ priceSource }}</strong>
      <strong v-else-if="hasPrice">本次使用手填人民币单价</strong>
      <strong v-else-if="defaultPrice">请恢复或填写本次入库单价</strong>
      <strong v-else>入库单价待核对，留空将记为待核价</strong>
      <span>采购单价 {{ referenceText }}</span>
      <Button v-if="defaultPrice && !usingDefault" variant="outline" size="sm" type="button" @click="price = defaultPrice">恢复{{ priceSource }}</Button>
      <Button v-else-if="!defaultPrice && !foreignQuote" variant="outline" size="sm" type="button" :aria-expanded="showFields" :aria-controls="panelId"
        :disabled="hasPrice" :title="hasPrice ? '清空手填单价后可收起' : undefined" @click="expanded = !expanded">
        {{ showFields ? '收起本次入库单价' : '补充本次入库单价' }}
      </Button>
    </div>
    <p v-if="segments === 'unavailable'" role="status">采购数量超出预览精度，请核对原采购单。入库金额按原始数量计算。</p>
    <dl v-else-if="segments" class="receipt-price-quantities" :aria-label="`${label || ''}本次计价分段`">
      <div><dt>本次净实收</dt><dd>{{ quantity }} {{ unit }}</dd></div>
      <div><dt>计价段</dt><dd>{{ segments.priced }} {{ unit }}</dd></div>
      <div><dt>免费段</dt><dd>{{ segments.free }} {{ unit }}</dd></div>
    </dl>
    <div v-show="showFields" :id="panelId" class="receipt-price-fields">
    <label>{{ customerSupply ? '备注单价' : '本次入库单价' }}（每 {{ unit }}）<input v-model="price" :aria-label="`${label || ''}${customerSupply ? '备注单价' : '入库单价'}`" inputmode="decimal" :placeholder="defaultPrice && !customerSupply ? '请输入单价' : '选填，留空为未记录'" maxlength="32" /></label>
    <label>币种<input :aria-label="`${label || ''}入库币种`" readonly value="人民币 CNY" /></label>
    <div class="receipt-price-amount"><span>本次金额合计</span><strong aria-live="polite">{{ amountText }}</strong><small v-if="!customerSupply">{{ segments ? '计价段' : '实收合计' }} × 单价，整项四舍五入至两位小数</small></div>
    <p v-if="foreignQuote && !customerSupply" role="note">外币报价仅供核对。入库请确认人民币单价，月结时再折算外币。</p>
    <p v-if="hasPrice && receiptQuantity(price) === undefined" role="note">请填写非负单价，最多 6 位小数。</p>
    </div>
  </section>
</template>
<style scoped>
.receipt-price-status{display:flex;align-items:center;gap:7px 14px;flex-wrap:wrap;padding:8px 12px;border:1px solid var(--border);border-radius:8px;font-size:12px;color:var(--muted-foreground)}
.receipt-price-status strong{font-weight:600;color:var(--foreground)}
.receipt-price-status button{margin-inline-start:auto}
.receipt-price-reference strong{color:#334155;font-variant-numeric:tabular-nums}
.receipt-price-quantities{display:flex;flex-wrap:wrap;gap:8px 22px;margin:8px 0 0;padding:9px 12px;border-inline-start:2px solid var(--primary);background:var(--muted);border-radius:0 6px 6px 0}
.receipt-price-quantities dt{color:var(--muted-foreground);font-size:12px}
.receipt-price-quantities dd{margin:2px 0 0;color:var(--foreground);font-size:14px;font-weight:600;font-variant-numeric:tabular-nums}
.receipt-price-fields{display:grid;grid-template-columns:1fr 1fr 1.5fr;align-items:start;gap:16px;padding:16px;background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;margin:16px 0}.receipt-price-amount{display:flex;flex-direction:column;gap:7px;font-size:12px;color:#64748b}.receipt-price-amount strong{font-size:16px;color:#0f766e;font-variant-numeric:tabular-nums}.receipt-price-amount small{font-size:11px}.receipt-price-fields p{grid-column:1/-1;font-size:11px;line-height:1.6;color:#64748b;margin:0}@media(max-width:650px){.receipt-price-fields{grid-template-columns:1fr}.receipt-price-fields p{grid-column:auto}}
</style>
