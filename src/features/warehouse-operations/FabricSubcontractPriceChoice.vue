<script setup lang="ts">
import { computed, watch } from 'vue'
import type { Quote } from '@/api/fabricSubcontract'
import { newChoice, quoteFor, pricePattern, rollsPattern, type PriceChoice } from './fabricSubcontractPrices'

const props = defineProps<{ rows: Quote[]; supplement?: boolean }>()
const choice = defineModel<PriceChoice>({ required: true })
const quote = computed(() => quoteFor(props.rows, choice.value))
// A negotiated price only applies to the selected quote.
watch(() => quote.value?.id, () => {
  choice.value = { ...newChoice(), quote_id: quote.value?.id ?? '' }
})
</script>

<template>
  <div class="price-choice">
    <p v-if="!rows.length" role="status">
      <strong>待核价</strong> · {{ supplement ? '请先在加工报价表补录适用原下单日的报价。' : '无适用报价，可先开单收发，确认对账前须补价。' }}
    </p>
    <label v-if="rows.length > 1">选择适用报价
      <select v-model="choice.quote_id" required>
        <option value="">有多条报价，请选择</option>
        <option v-for="q in rows" :key="q.id" :value="q.id">
          {{ q.item_code }} {{ q.specification }} · {{ q.unit_price }} 元/{{ q.unit }} · 最低 {{ q.minimum }} 元 · {{ q.effective_date }}
        </option>
      </select>
    </label>
    <template v-if="quote">
      <div class="quote">
        <div><strong>含税 {{ quote.unit_price }} 元/{{ quote.unit }}</strong>　最低 {{ quote.minimum }} 元
          <small>{{ quote.effective_date }} 生效　{{ quote.basis }}</small>
        </div>
        <label v-if="quote.unit === '匹'">预计计费匹数
          <input v-model.trim="choice.billing_quantity" inputmode="numeric" :pattern="rollsPattern" required />
        </label>
        <label class="override"><input type="checkbox" v-model="choice.temporary" />仅本单调价</label>
      </div>
      <div v-if="choice.temporary" class="sub-grid">
        <label>本单含税价（元/{{ quote.unit }}）<input v-model.trim="choice.override_price" inputmode="decimal" :pattern="pricePattern" required /></label>
        <label>调价原因<input v-model.trim="choice.price_reason" maxlength="255" required /></label>
      </div>
    </template>
  </div>
</template>

<style scoped>
.price-choice { display: grid; min-width: 0; gap: .7rem; font-size: .88rem; overflow-wrap: anywhere; }
.price-choice p strong { color: var(--color-amber-800); }
.quote { display: flex; flex-wrap: wrap; align-items: center; gap: .6rem 1rem; }
.quote > div { flex: 1 1 15rem; min-width: 0; }
.quote label:not(.override) { max-width: 10rem; }
.quote label.override { display: flex; align-items: center; gap: .45rem; min-height: 2.5rem; cursor: pointer; }
</style>
