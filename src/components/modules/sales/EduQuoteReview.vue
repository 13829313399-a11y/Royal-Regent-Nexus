<script setup lang="ts">
import { computed } from 'vue'
import { eduRoutes } from '@/features/internal-quote/eduPricing'
import SectionPanel from '@/components/common/SectionPanel.vue'
import {
  eduBuckets,
  eduIssue,
  eduTotals,
  type EduQuote,
} from '@/lib/customerPriceConverters/edu'

const props = defineProps<{ quote: EduQuote; disabled: boolean }>()
const issue = computed(() => eduIssue(props.quote))
const totals = computed(() => eduTotals(props.quote))
const fields = [
  ['item', '货号及品名'],
  ['description', '产品说明'],
  ['packing', '包装方式（BOM）'],
  ['units', '装箱数'],
  ['color', '彩盒尺寸（inch）'],
  ['carton', '外箱尺寸（inch）'],
  ['attn', '收件人'],
  ['from', '发件人'],
  ['rev', '版本'],
  ['weightNote', '胶料重量说明'],
  ['packingNote', '总表包装说明'],
  ['freight', '运费说明'],
  ['payment', '付款条款'],
  ['material1', '料型 1'],
  ['price1', '料价 1（HK$/lb）'],
  ['material2', '料型 2'],
  ['price2', '料价 2（HK$/lb）'],
  ['supply', '物料供应说明'],
] as const
</script>
<template>
  <SectionPanel
    title="EDU 报客核对"
    subtitle="按港币核对 BOM 成本和盐田三档报价，并检查总表将列出的产品资料。"
  >
    <fieldset
      :disabled="disabled"
      class="space-y-4"
      @input="quote.confirmed = false"
    >
      <p class="break-words text-sm text-slate-600">
        当前包装 · {{ quote.sourceFileName }} · 装箱 {{ quote.fields.units || '待核' }}。
        运费按本方案装箱分摊，三档差额会随包装和倍率变化。
      </p>
      <div class="grid gap-2 sm:grid-cols-3">
        <div
          v-for="(route, i) in eduRoutes"
          :key="route.key"
          class="rounded-lg bg-teal-50 px-4 py-3"
        >
          <span class="text-sm text-teal-800">{{ route.moq / 1000 }}K · {{ route.name }}</span
          ><strong class="block text-lg tabular-nums"
            >HK$ {{ quote.prices[i]?.toFixed(2) }}</strong
          >
          <p v-if="quote.transport" class="text-xs tabular-nums text-slate-600">
            单件运费 {{ quote.transport[i]?.freight?.toFixed(4) ?? '原表未提供' }}
            <span v-if="quote.transport[i]?.lift != null" class="block">吊柜费 {{ quote.transport[i]?.lift?.toFixed(4) }}</span>
          </p>
          <p v-if="i < 2 && quote.prices.length === 3" class="text-xs tabular-nums text-slate-600">
            较 10K {{ (quote.prices[i]! - quote.prices[2]!).toFixed(2) }} HKD
          </p>
        </div>
      </div>
      <dl class="grid grid-cols-2 gap-2 text-sm sm:grid-cols-4">
        <div v-for="(label, key) in eduBuckets" :key="key">
          <dt class="text-slate-600">{{ label }}</dt>
          <dd>{{ totals[key].toFixed(4) }}</dd>
        </div>
        <div>
          <dt>成本小计</dt>
          <dd class="font-semibold">{{ quote.base.toFixed(4) }}</dd>
        </div>
      </dl>
      <label
        v-for="(line, index) in quote.costs.filter((c) => c.review)"
        :key="index"
        class="flex flex-wrap items-center gap-2 text-sm"
      >
        <span>{{ line.label }} · HK$ {{ line.amount.toFixed(4) }}</span>
        <select
          v-model="line.bucket"
          class="rounded border p-1"
          @change="quote.confirmed = false"
        >
          <option value="">选择归类</option>
          <option v-for="(label, key) in eduBuckets" :key="key" :value="key">
            {{ label }}
          </option>
        </select>
      </label>
      <div class="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
        <label
          v-for="[key, label] in fields"
          :key="key"
          class="grid gap-1 text-sm"
          >{{ label
          }}<input
            v-model="quote.fields[key]"
            class="min-w-0 rounded border border-slate-300 p-2"
        /></label>
        <label class="grid gap-1 text-sm"
          >报价日期<input
            v-model="quote.date"
            type="date"
            class="rounded border p-2"
        /></label>
        <label class="grid gap-1 text-sm"
          >外箱 CBM<input
            v-model.number="quote.cbm"
            type="number"
            step="any"
            min="0"
            class="rounded border p-2"
        /></label>
      </div>
      <label class="flex items-center gap-2 text-sm"
        ><input v-model="quote.supplied" type="checkbox" />使用 EDU
        客供物料说明区</label
      >
    </fieldset>
    <p v-if="issue" class="mt-3 text-sm text-amber-800" role="status">
      {{ issue }}
    </p>
    <label class="mt-4 flex items-center gap-2 text-sm font-medium"
      ><input
        v-model="quote.confirmed"
        type="checkbox"
        :disabled="disabled || !!issue"
      />已核对 BOM、三档报价及总表资料</label
    >
  </SectionPanel>
</template>
