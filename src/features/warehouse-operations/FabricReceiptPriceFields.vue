<script setup lang="ts">
import { computed, ref, useId } from 'vue'
import { Button } from '@/components/ui/button'
import type { ReceiptPriceInput } from '@/api/fabricReceiving'
import { receiptAmount, type ReceiptValuationSplit } from './receiptQuantities'
import { purchasePriceText } from './purchasePrice'
import type { FabricCurrency } from '@/api/fabricSources'
const props = defineProps<{ quantity?: string; segments?: ReceiptValuationSplit; unit: string; reference?: string | null; label?: string; purchaseLinked?: boolean; referenceCurrency?: FabricCurrency; customerSupply?: boolean; defaultPrice?: { unitPrice: string; currency: NonNullable<ReceiptPriceInput['currency']> }; fromPrior?: boolean }>()
const price = defineModel<string>('price', { required: true })
const currency = defineModel<NonNullable<ReceiptPriceInput['currency']>>('currency', { required: true })
const expanded = ref(false)
const panelId = useId()
const hasPrice = computed(() => !!price.value.trim())
const showFields = computed(() => !props.purchaseLinked || props.customerSupply || expanded.value || hasPrice.value || !!props.defaultPrice?.unitPrice)
const referenceText = computed(() => props.reference?.trim() ? purchasePriceText(props.reference, props.unit, props.referenceCurrency) : '待补价')
const amount = computed(() => receiptAmount(props.segments?.priced ?? props.quantity ?? '', price.value))
const priceSource = computed(() => props.fromPrior ? '前批确认价' : '采购单价')
const usingDefault = computed(() => props.defaultPrice?.unitPrice === price.value.trim() && props.defaultPrice.currency === currency.value)

function restorePrice() {
  if (!props.defaultPrice?.unitPrice) return
  price.value = props.defaultPrice.unitPrice
  currency.value = props.defaultPrice.currency
}
</script>
<template>
  <section class="receipt-price" :aria-label="`${label || ''}入库价格`">
    <div v-if="customerSupply" class="receipt-price-status"><strong>客供物料金额为 0</strong><span>备注单价可供后续核对。</span></div>
    <div v-else-if="purchaseLinked" class="receipt-price-status">
      <strong v-if="defaultPrice?.unitPrice && usingDefault">已带入{{ priceSource }}</strong>
      <strong v-else-if="hasPrice">本次使用手填单价，请核对单价和币种</strong>
      <strong v-else-if="defaultPrice?.unitPrice">请恢复或填写本次入库单价</strong>
      <strong v-else>入库单价待核对，留空将记为待核价</strong>
      <span>采购单价 {{ referenceText }}</span>
      <Button v-if="defaultPrice?.unitPrice && !usingDefault" variant="outline" size="sm" type="button" @click="restorePrice">恢复{{ priceSource }}</Button>
      <Button v-else-if="!defaultPrice?.unitPrice" variant="outline" size="sm" type="button" :aria-expanded="showFields" :aria-controls="panelId"
        :disabled="hasPrice" :title="hasPrice ? '清空手填单价后可收起' : undefined" @click="expanded = !expanded">
        {{ showFields ? '收起本次入库单价' : '补充本次入库单价' }}
      </Button>
    </div>
    <dl v-if="segments" class="receipt-price-quantities" :aria-label="`${label || ''}本次计价分段`">
      <div><dt>本次净实收</dt><dd>{{ quantity }} {{ unit }}</dd></div>
      <div><dt>计价段</dt><dd>{{ segments.priced }} {{ unit }}</dd></div>
      <div><dt>免费段</dt><dd>{{ segments.free }} {{ unit }}</dd></div>
    </dl>
    <div v-show="showFields" :id="panelId" class="receipt-price-fields">
    <label>{{ customerSupply ? '备注单价' : '本次入库单价' }}（每 {{ unit }}）<input v-model="price" :aria-label="`${label || ''}${customerSupply ? '备注单价' : '入库单价'}`" inputmode="decimal" :placeholder="defaultPrice?.unitPrice && !customerSupply ? '请输入单价' : '选填，留空为未记录'" maxlength="32" /></label>
    <label>币种<select v-model="currency" :aria-label="`${label || ''}入库币种`"><option value="">请选择</option><option value="CNY">人民币 CNY</option><option value="HKD">港币 HKD</option><option value="USD">美元 USD</option><option value="EUR">欧元 EUR</option></select></label>
    <div class="receipt-price-amount"><span>本次金额合计</span><strong>{{ customerSupply ? `0.00 ${currency || 'CNY'}` : price.trim() && currency && amount !== undefined ? `${amount} ${currency}` : '待填写单价与币种' }}</strong><small v-if="!customerSupply">{{ segments ? '计价段' : '实收合计' }} × 单价，整项四舍五入至两位小数</small></div>
    <p v-if="purchaseLinked && !customerSupply && referenceCurrency && currency && referenceCurrency !== currency" role="note">本次入库与采购币种不同，请核对。系统不会自动换算。</p>
    <p v-if="price.trim() && (amount === undefined || !currency)" role="note">请填写有效单价并选择币种；不同计价单位需先核对，不自动换算。</p>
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
