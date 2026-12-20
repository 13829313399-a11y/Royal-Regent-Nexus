<script setup lang="ts">
import { computed, nextTick, ref, useId } from 'vue'
import { RouterLink, type RouteLocationRaw } from 'vue-router'
import { ArrowUpRight, ChartNoAxesCombined } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import { getApiErrorMessage } from '@/lib/http'
import { fabricDashboardApi, type BudgetCurrency, type BudgetSave, type FabricDashboardSummary, type FabricReceiptBudget } from '@/api/fabricDashboard'
import { warehouseRequestId } from './requestIdentity'
import { fabricQuantity } from './fabricDisplay'

const props = defineProps<{ summary?: FabricDashboardSummary; error?: string; closing: RouteLocationRaw }>()
const emit = defineEmits<{ saved: [budget: FabricReceiptBudget]; refresh: [] }>()
const heading = useId(), feedback = useId()
const editButton = ref<InstanceType<typeof Button>>(), input = ref<HTMLInputElement>()
const editing = ref(false), saving = ref(false), saveError = ref(''), notice = ref('')
const amount = ref(''), currency = ref<BudgetCurrency>('CNY')
const draftMonth = ref(''), draftRevision = ref(0)
let request: BudgetSave | undefined
const currencies = { CNY: '人民币 CNY', HKD: '港币 HKD', USD: '美元 USD' } as const
const budget = computed(() => props.summary?.budget)
const currentRevision = computed(() => budget.value?.revision ?? 0)
const currentMonth = computed(() => props.summary?.month)
const stale = computed(() => currentMonth.value !== draftMonth.value || currentRevision.value !== draftRevision.value)
const spent = computed(() => props.summary?.budget_spent ?? props.summary?.receipts.priced.find(row => row.currency === budget.value?.currency)?.amount ?? '0.00')
function cents(amount: string) {
  const [whole, fraction = ''] = amount.replace(/^-/, '').split('.')
  const value = BigInt(whole!) * 100n + BigInt(fraction.padEnd(2, '0'))
  return amount.startsWith('-') ? -value : value
}
const receivedCents = computed(() => cents(spent.value))
const budgetCents = computed(() => budget.value ? cents(budget.value.amount) : 0n)
const percent = computed(() => budgetCents.value > 0n ? Number(receivedCents.value * 1000n / budgetCents.value) / 10 : 0)
const level = computed(() => {
  const spent = receivedCents.value, limit = budgetCents.value
  if (spent > limit) return '超预算'
  if (spent === limit) return '已用完预算'
  return spent * 10n >= limit * 9n ? '接近预算' : '预算以内'
})
const percentage = computed(() => new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 1 }).format(percent.value))
const amountIsValid = computed(() => /^[0-9]{1,12}(\.[0-9]{1,2})?$/.test(amount.value.trim()) && Number(amount.value) > 0)

function useCurrentRevision() {
  if (currentMonth.value !== draftMonth.value) return
  draftRevision.value = currentRevision.value
  request = undefined
  saveError.value = ''
  void nextTick(() => input.value?.focus())
}
async function open() {
  if (!props.summary?.can_manage_budget) return
  editing.value = true
  draftMonth.value = props.summary.month
  draftRevision.value = currentRevision.value
  amount.value = budget.value?.amount ?? ''
  currency.value = budget.value?.currency ?? 'CNY'
  request = undefined
  saveError.value = ''; notice.value = ''
  await nextTick()
  input.value?.focus()
}
async function close() {
  editing.value = false
  await nextTick()
  const button = editButton.value?.$el as HTMLButtonElement | undefined
  button?.focus()
}
async function save() {
  if (saving.value || stale.value || !props.summary?.can_manage_budget || !amountIsValid.value) return
  const value = amount.value.trim()
  if (!request || request.amount !== value || request.currency !== currency.value ||
      request.expected_revision !== draftRevision.value || request.month !== draftMonth.value) {
    request = { month: draftMonth.value, amount: value, currency: currency.value,
      expected_revision: draftRevision.value, request_id: warehouseRequestId() }
  }
  saving.value = true
  saveError.value = ''
  try {
    emit('saved', await fabricDashboardApi.saveBudget(request))
    notice.value = '本月预算已保存。'
    await close()
  } catch (error) {
    saveError.value = getApiErrorMessage(error)
    if ((error as { response?: { status?: number } }).response?.status === 409) emit('refresh')
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <section class="receipt-budget" :aria-labelledby="heading">
    <header>
      <div><ChartNoAxesCombined :size="17" aria-hidden="true" /><h3 :id="heading">本月入库预算进度</h3></div>
      <RouterLink :to="closing">{{ summary?.formal_period && summary.can_manage_budget ? '月结参数' : '月结对账' }} <ArrowUpRight :size="14" aria-hidden="true" /></RouterLink>
    </header>
    <p v-if="error" role="alert" class="budget-error">预算进度未能读取。{{ error }}</p>
    <p v-else-if="!summary" role="status" class="budget-note">正在读取入库预算进度…</p>
    <template v-else>
      <div class="budget-summary">
      <p class="budget-note">{{ summary.month }} · {{ summary.formal_period ? '按归属账期 · 已排除换货补回' : '按实际收货日 · 原币参考' }}</p>
      <p v-if="budget && summary.budget_rate_missing" class="budget-note">预算 {{ fabricQuantity(budget.amount) }} {{ budget.currency }}，请在月结参数填写对应汇率后查看进度。</p>
      <div v-else-if="budget" class="budget-meter" :data-level="level">
        <div class="budget-meter-label">
          <span><strong>{{ fabricQuantity(spent) }}</strong> / {{ fabricQuantity(budget.amount) }} {{ budget.currency }}</span>
          <b>{{ percentage }}% · {{ level }}</b>
        </div>
        <div class="budget-track" role="progressbar" aria-label="入库预算使用进度" :aria-valuenow="Math.max(0, Math.min(100, percent))" :aria-valuetext="percentage + '% · ' + level" aria-valuemin="0" aria-valuemax="100">
          <span :style="{ width: Math.max(0, Math.min(100, percent)) + '%' }" />
        </div>
      </div>
      <p v-else class="budget-no-setting">{{ summary.budget_ready ? '本月预算尚未设置' : '入库预算维护待升级' }}</p>
      <dl class="budget-amounts">
        <div>
          <dt>已核价新采购实收</dt>
          <dd v-if="!summary.receipts.priced.length">暂无</dd>
          <dd v-for="row in summary.receipts.priced" :key="row.currency">{{ fabricQuantity(row.amount) }} {{ row.currency }}</dd>
        </div>
        <div>
          <dt>待核价</dt><dd>{{ summary.receipts.unpriced_count }} 笔</dd>
          <dd v-for="row in summary.receipts.unpriced" :key="row.unit">{{ fabricQuantity(row.quantity) }} {{ row.unit }}</dd>
        </div>
      </dl>
      </div>
      <p v-if="notice" class="budget-notice" role="status">{{ notice }}</p>
      <Button v-if="!summary.formal_period && summary.can_manage_budget && !editing" ref="editButton" type="button" variant="outline" size="sm" @click="open">{{ budget ? '调整本月预算' : '设置本月预算' }}</Button>
      <form v-if="summary.can_manage_budget && editing" class="budget-form" aria-label="维护本月预算" @submit.prevent="save" @keydown.esc.stop.prevent="!saving && close()">
        <fieldset :disabled="saving">
          <label>月度预算金额<input ref="input" v-model="amount" inputmode="decimal" maxlength="15" required :aria-describedby="saveError || stale ? feedback : undefined" /></label>
          <label>预算币种<select v-model="currency"><option v-for="(label, code) in currencies" :key="code" :value="code">{{ label }}</option></select></label>
        </fieldset>
        <p v-if="saveError || stale" :id="feedback" class="budget-error" role="alert">{{ saveError || (currentMonth === draftMonth ? '预算已变化，请核对上方已保存的金额。' : '业务月份已变化，请重新打开本月预算。') }}</p>
        <div class="budget-actions">
          <Button type="button" variant="outline" size="sm" :disabled="saving" @click="close">取消</Button>
          <Button v-if="stale && currentMonth === draftMonth" type="button" variant="outline" size="sm" :disabled="saving" @click="useCurrentRevision">已核对，继续编辑</Button>
          <Button type="submit" size="sm" :disabled="saving || stale || !amountIsValid">{{ saving ? '正在保存…' : '保存预算' }}</Button>
        </div>
      </form>
    </template>
  </section>
</template>

<style scoped>
.receipt-budget { min-width: 0; padding: 7px 12px; border: 1px solid var(--border); border-radius: 12px; background: var(--card); }
.receipt-budget header, .receipt-budget header div, .receipt-budget header a, .budget-meter-label, .budget-actions { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
.receipt-budget header, .budget-meter-label { justify-content: space-between; }
.receipt-budget h3 { font-size: 15px; font-weight: 650; }
.receipt-budget header svg, .receipt-budget header a, .budget-notice { color: var(--primary); }
.receipt-budget header a { min-height: 28px; font-size: 12px; font-weight: 600; }
.receipt-budget header a:hover { text-decoration: underline; }
.budget-note { color: var(--muted-foreground); margin: 0; font-size: 12px; }
.budget-no-setting { font-weight: 600; }
.budget-error { color: var(--destructive); }
.budget-meter { --budget-tone: var(--primary); }
.budget-meter[data-level="接近预算"] { --budget-tone: #a4520a; }
.budget-meter:is([data-level="超预算"], [data-level="已用完预算"]) { --budget-tone: var(--destructive); }
.budget-meter-label { font-variant-numeric: tabular-nums; }
.budget-meter-label strong { font-size: 16px; }
.budget-meter-label b { color: var(--budget-tone); font-size: 12px; }
.budget-track { height: 6px; margin-top: 4px; border-radius: 99px; overflow: hidden; background: var(--muted); }
.budget-track span { display: block; height: 100%; background: var(--budget-tone); transition: width 160ms ease; }
.budget-summary { display: grid; align-items: center; gap: 8px 16px; }
.budget-amounts { display: flex; flex-wrap: wrap; gap: 4px 14px; font-variant-numeric: tabular-nums; }
.budget-amounts dt { display: inline-block; margin-right: 6px; color: var(--muted-foreground); font-size: 12px; }
.budget-amounts dd { display: inline-block; margin-right: 6px; font-size: 12px; white-space: nowrap; }
@media (min-width: 960px) {
  .budget-summary { grid-template-columns: max-content minmax(220px, 1fr) max-content; }
}
.budget-form fieldset { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
.budget-form label { display: grid; min-width: 0; gap: 4px; font-size: 12px; }
.budget-form :is(input, select) { width: 100%; min-height: 36px; padding: 5px 8px; border: 1px solid var(--input); border-radius: 7px; background: var(--background); }
.budget-form :is(input, select):focus-visible, .receipt-budget a:focus-visible { outline: 2px solid var(--ring); outline-offset: 2px; }
.budget-actions { justify-content: flex-end; margin-top: 8px; }
.budget-notice, .budget-error { margin: 6px 0; font-size: 12px; }
@media (max-width: 639px) {
  .receipt-budget header a, .receipt-budget :is(input, select, button) { min-height: 44px; }
}
@media (prefers-reduced-motion: reduce) {
  .budget-track span { transition: none; }
}
</style>
