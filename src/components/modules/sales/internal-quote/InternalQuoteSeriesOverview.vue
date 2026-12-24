<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ArrowUpRight, ChevronDown, ChevronRight, ClipboardCheck, Columns2, RefreshCw, SlidersHorizontal, X } from '@lucide/vue'
import { internalQuoteApi, type ApiInternalQuoteSeriesRow as Row } from '@/api/internalQuote'
import { quoteRegionLabel } from '@/features/internal-quote/priceInputs'
import { getApiErrorMessage } from '@/lib/http'
import type { InternalQuoteBatchProduct } from '@/types/internalQuoteDesk'

const props = defineProps<{
  quoteId: string
  batchNo: string
  factoryName: string
  products: InternalQuoteBatchProduct[]
  canPrice: boolean
  readOnly?: boolean
  directOutput: boolean
  refreshProducts: () => Promise<InternalQuoteBatchProduct[] | undefined>
}>()
const emit = defineEmits<{
  close: []
  open: [id: string]
  locate: [id: string, section: string]
  tool: [mode: 'pricing' | 'compare' | 'check']
}>()
const dialog = ref<HTMLDialogElement>()
const rows = ref<Row[]>([])
const loading = ref(false)
const error = ref('')
const expanded = ref(new Set<string>())
const labels = { all: '全部', pending: '待处理', over: '超目标', met: '达标', unknown: '无可比目标' }
type Filter = keyof typeof labels
const filter = ref<Filter>('all')
const region = ref('')
const quantity = new Intl.NumberFormat('zh-CN')
const amount = new Intl.NumberFormat('zh-CN', { minimumFractionDigits: 4, maximumFractionDigits: 4 })
const multiplier = new Intl.NumberFormat('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 8 })
const partLabels = { main: '主体', accessory: '配件', packaging: '包装' }
const regions = computed(() => [...new Set(rows.value.map(row => row.region_code))])
const hasBoth = computed(() => regions.value.includes('indonesia') && regions.value.includes('mainland'))
const inRegion = computed(() => rows.value.filter(row => !region.value || (row.region_code || 'none') === region.value))
const visible = computed(() => inRegion.value.filter(row => filter.value === 'all' || status(row) === filter.value))
const counts = computed(() => {
  const result = { all: inRegion.value.length, pending: 0, over: 0, met: 0, unknown: 0 }
  for (const row of inRegion.value) result[status(row)]++
  return result
})

function status(row: Row) {
  if (row.archived || row.blockers.length || row.cost_hkd == null || row.quote_usd == null) return 'pending'
  if (row.difference_usd == null) return 'unknown'
  return Number(row.difference_usd) > 0 ? 'over' : 'met'
}
function money(value: string | null, signed = false) {
  if (value == null || !value.trim() || !Number.isFinite(Number(value))) return '—'
  return (signed && Number(value) > 0 ? '+' : '') + amount.format(Number(value))
}
function targetNote(row: Row) {
  if (!row.target_text || row.target_text === '无') return '未提供'
  if (row.target_usd == null) return '原文 ' + row.target_text
  return /^USD\s/i.test(row.target_text) ? '' : row.target_text
}
function issueLabel(row: Row) {
  if (row.archived) return '已归档'
  const first = row.blockers[0]
  if (!first) return '待核对'
  if (row.blockers.length > 1) return '待处理 ' + row.blockers.length + ' 项'
  if (first.state === 'freight') return '运费待确认'
  if (first.state === 'empty') return first.section_name + '未填'
  return first.section_name + '待核对'
}
function toggle(id: string) {
  if (expanded.value.has(id)) expanded.value.delete(id)
  else expanded.value.add(id)
}
function isExpanded(row: Row) {
  return expanded.value.has(row.quote_id)
}
function changeFilter(next: Filter) {
  filter.value = next
  if (next === 'pending') expanded.value = new Set(rows.value.filter(row => row.blockers.length).map(row => row.quote_id))
}

let generation = 0
async function refresh() {
  const requested = props.quoteId
  const job = ++generation
  loading.value = true
  error.value = ''
  rows.value = []
  try {
    const result = await internalQuoteApi.seriesOverview(requested)
    if (job !== generation) return
    if (!result.length || !result.some(row => row.quote_id === requested)) throw new Error('未读取到当前款，请重新打开报价。')
    // The tools below use the batch list for version selection and optimistic locking.
    const matches = (list?: InternalQuoteBatchProduct[]) => list?.length === result.length
      && result.every((row, i) => list[i]?.quoteId === row.quote_id && list[i]?.headerRevision === row.header_revision)
    if (!matches(props.products)) {
      const current = await props.refreshProducts()
      if (job !== generation) return
      if (!matches(current)) throw new Error('系列中的产品或版本已变更，请刷新后重试。')
    }
    rows.value = result
    if (!regions.value.some(code => (code || 'none') === region.value)) region.value = ''
    if (filter.value === 'pending') changeFilter('pending')
  } catch (cause) {
    if (job === generation) error.value = cause instanceof Error && !('response' in cause) ? cause.message : getApiErrorMessage(cause)
  } finally {
    if (job === generation) loading.value = false
  }
}
watch(() => props.quoteId, () => {
  filter.value = 'all'
  region.value = ''
  expanded.value.clear()
  void refresh()
})
onMounted(() => {
  if (dialog.value?.showModal) dialog.value.showModal()
  else dialog.value?.setAttribute('open', '')
  void refresh()
})
onBeforeUnmount(() => { ++generation; dialog.value?.close?.() })
defineExpose({ refresh, rows })
</script>

<template>
  <dialog ref="dialog" class="series-overview" aria-labelledby="series-title" @cancel.prevent="emit('close')">
    <header>
      <div class="heading">
        <h2 id="series-title">系列报价总览</h2>
        <p>{{ batchNo }} · {{ factoryName }} · 当前方案组已保存版本</p>
      </div>
      <div class="actions">
        <button v-if="hasBoth" type="button" @click="emit('tool', 'compare')"><Columns2 />双地区对比</button>
        <button v-if="canPrice" type="button" :disabled="!rows.some(row => !row.frozen && !row.archived)" @click="emit('tool', 'pricing')"><SlidersHorizontal />批量调价</button>
        <button v-if="directOutput" type="button" class="primary" :disabled="!rows.length" @click="emit('tool', 'check')"><ClipboardCheck />输出前检查</button>
      </div>
      <button type="button" class="icon" aria-label="关闭系列报价总览" @click="emit('close')"><X /></button>
    </header>
    <div class="filters">
      <div role="group" aria-label="按核对结果筛选">
        <button v-for="(label, key) in labels" :key="key" type="button" :aria-pressed="key === filter" :class="key"
          @click="changeFilter(key)">{{ label }}<b>{{ loading || error ? '—' : counts[key] }}</b></button>
      </div>
      <div class="tools">
        <select v-model="region" aria-label="按地区筛选">
          <option value="">全部地区</option>
          <option v-for="code in regions" :key="code" :value="code || 'none'">{{ quoteRegionLabel(code) }}</option>
        </select>
        <button type="button" :disabled="loading" @click="refresh"><RefreshCw />刷新</button>
      </div>
    </div>
    <div v-if="loading" class="notice" role="status">正在读取已保存的核价和部门进度…</div>
    <div v-else-if="error" class="notice" role="alert">{{ error }}<button type="button" @click="refresh">重新读取</button></div>
    <div v-else-if="!visible.length" class="notice" role="status">
      没有符合条件的产品。<button type="button" @click="filter = 'all'; region = ''">清除筛选</button>
    </div>
    <div v-else class="sheet" tabindex="0" role="region" aria-label="各款报价和待处理项目">
      <table>
        <thead><tr>
          <th scope="col">产品 / 方案版本</th><th scope="col">地区</th><th scope="col">数量</th>
          <th scope="col">成本 <small>HKD</small></th><th scope="col">出厂报价 <small>USD</small></th>
          <th scope="col">客人目标 <small>USD</small></th><th scope="col">差额 <small>USD</small></th><th scope="col">核对结果</th>
        </tr></thead>
        <tbody v-for="row in visible" :key="row.quote_id" :class="{ current: row.quote_id === quoteId }">
          <tr class="product">
            <th scope="row">
              <button type="button" class="name" :aria-label="'打开第 ' + row.position + ' 款 ' + row.product_name + ' ' + quoteRegionLabel(row.region_code)"
                @click="emit('open', row.quote_id)"><span>{{ row.position }}. {{ row.product_name }}</span><ArrowUpRight /></button>
              <small><strong v-if="row.quote_id === quoteId">当前 · </strong>{{ row.customer }} · {{ row.scenario_name }} {{ row.version_label }}</small>
              <button v-if="row.parts.length" type="button" class="disclosure" :aria-expanded="isExpanded(row)" @click="toggle(row.quote_id)">
                <ChevronDown v-if="isExpanded(row)" /><ChevronRight v-else />分项成本与倍率
              </button>
            </th>
            <td>{{ quoteRegionLabel(row.region_code) }}<small v-if="row.frozen">已冻结</small></td>
            <td>{{ quantity.format(row.qty) }}</td>
            <td>{{ money(row.cost_hkd) }}</td>
            <td class="price">{{ money(row.quote_usd) }}</td>
            <td>{{ money(row.target_usd) }}<small v-if="targetNote(row)" class="target">{{ targetNote(row) }}</small></td>
            <td :class="status(row)">{{ money(row.difference_usd, true) }}</td>
            <td>
              <button v-if="row.blockers.length" type="button" class="disclosure pending" :aria-expanded="isExpanded(row)" @click="toggle(row.quote_id)">
                {{ issueLabel(row) }}<ChevronDown v-if="isExpanded(row)" /><ChevronRight v-else />
              </button>
              <span v-else :class="['result', status(row)]">{{ labels[status(row)] }}</span>
            </td>
          </tr>
          <tr v-if="isExpanded(row) && (row.blockers.length || row.parts.length)" class="detail">
            <td colspan="8">
              <ul v-if="row.blockers.length">
                <li v-for="(issue, i) in row.blockers" :key="i">
                  <b>{{ issue.section_name }}</b><span>{{ issue.reason }}</span>
                  <button type="button" @click="emit('locate', row.quote_id, issue.section_code)">{{ readOnly || row.archived || row.frozen ? '查看详情' : '前往处理' }}<ArrowUpRight /></button>
                </li>
              </ul>
              <section v-else :aria-label="row.product_name + '分项成本与倍率'">
                <div v-for="(part, index) in row.parts" :key="index" class="part">
                  <span>{{ partLabels[part.kind] }}</span><b>{{ part.name }}</b>
                  <span>成本 <strong>{{ money(part.cost_hkd) }}</strong> HKD</span>
                  <span>倍率 <strong>×{{ multiplier.format(Number(part.markup)) }}</strong></span>
                </div>
                <small>包装成本单列，附加税仅计入核价基数。各分项按已保存倍率核算。</small>
              </section>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <footer>
      <span aria-live="polite">{{ loading || error ? '—' : visible.length + ' / ' + rows.length + ' 款' }}</span>
      <p>每件出厂报价按本款汇率换算。差额 = 报价 − 目标，正数表示超目标。点击产品名打开报价。<span class="scroll-note">左右滑动查看全部列。</span></p>
    </footer>
  </dialog>
</template>

<style scoped>
:global(html:has(.series-overview[open])) { overflow: hidden }
.series-overview {
  width: min(1160px, 96vw);
  max-width: 96vw;
  max-height: 92dvh;
  margin: auto;
  padding: 0;
  border: 0;
  border-radius: 16px;
  background: white;
  color: #12243a;
  box-shadow: 0 24px 96px #0f172a45;
  font-size: 13px;
  font-variant-numeric: tabular-nums;
}
.series-overview[open] { display: flex; flex-direction: column }
.series-overview::backdrop { background: #10233980 }
header, .filters, .actions, .filters > div, footer, button, .notice { display: flex; align-items: center; gap: 8px }
header { padding: 18px 22px; gap: 14px; border-bottom: 1px solid #dfE7ef }
.heading { flex: 1; min-width: 0; overflow-wrap: anywhere }
h2 { margin: 0 0 4px; font-size: 21px; font-weight: 800; letter-spacing: -.02em }
p, small { display: block; margin: 0; color: #51647b; font-size: 12px; line-height: 1.55; font-weight: 500 }
button, select { padding: 7px 11px; background: white; min-height: 34px; border-radius: 8px; border: 1px solid #cedae5; color: #30445c; font: inherit; font-weight: 650 }
button { justify-content: center; gap: 5px; cursor: pointer }
button:hover:not(:disabled) { background: #edf8f6; color: #115e59; border-color: #7ccac1 }
button:disabled { cursor: default; opacity: .55 }
button:focus-visible, select:focus-visible, .sheet:focus-visible { outline: 2px solid #0f766e; outline-offset: -2px }
button.primary { background: #0f766e; border-color: #0f766e; color: white }
button.icon { border-color: transparent; padding: 7px }
svg { width: 16px; height: 16px; flex: none }
.filters { justify-content: space-between; padding: 12px 22px; flex-wrap: wrap }
.filters > div { flex-wrap: wrap; gap: 5px }
.filters [role=group] button { border-color: transparent; padding: 6px 9px }
.filters [aria-pressed=true] { background: #e6f7f4; color: #105c56; box-shadow: inset 0 0 0 1px #81cdc4 }
.filters b { font-size: 14px; margin-left: 3px }
.sheet { overflow: auto; min-height: 0; overscroll-behavior: contain; border-block: 1px solid #dbe4ed }
table { width: 100%; min-width: 945px; border-collapse: separate; border-spacing: 0 }
th, td { padding: 13px 12px; text-align: right; vertical-align: middle; border-bottom: 1px solid #e4eaf0; white-space: nowrap }
thead th { position: sticky; top: 0; z-index: 2; background: #f1f5f9; color: #425368; font-size: 12px; font-weight: 750 }
thead small { display: inline; font-size: 11px }
th:first-child, tr.product > th { position: sticky; left: 0; text-align: left; padding-left: 22px; min-width: 190px; max-width: 265px; white-space: normal; overflow-wrap: anywhere }
thead th:first-child { z-index: 3 }
td:last-child, th:last-child { padding-right: 22px }
tbody:last-child tr:last-child > * { border-bottom: 0 }
.product > * { background: white }
.current .product > * { background: #f0fbf9 }
.current .product th { box-shadow: inset 3px 0 #0f766e }
.product:hover > * { background: #f4f9fc }
.price { font-weight: 750 }
.name, .disclosure, li button { border: 0; padding: 2px 0; min-height: 26px; color: #0d6b64; background: transparent; font-size: 12px }
.name { font-size: 14px; font-weight: 750; text-align: left; justify-content: flex-start }
.name:hover { text-decoration: underline }
.target { max-width: 135px; margin-left: auto; white-space: normal; overflow-wrap: anywhere }
.over { color: #b42318 }
.met { color: #087058 }
.pending { color: #92400e }
.unknown { color: #52647a }
.result, td .pending { font-size: 12px; font-weight: 700; border-radius: 6px; padding: 5px 9px; margin-left: auto }
.result.over { background: #fff0ee }
.result.met { background: #e6f8f1 }
td .pending { background: #fff5de }
.detail td { padding: 8px 22px; background: #f7fafc; white-space: normal; text-align: left }
ul { list-style: none; margin: 0; padding: 0 }
li, .part { display: grid; align-items: center; gap: 12px; border-bottom: 1px solid #e1e9f1; padding: 7px 0; overflow-wrap: anywhere }
li { grid-template-columns: 86px 1fr auto }
li:last-child, .part:last-of-type { border-bottom: 0 }
.part { grid-template-columns: 72px minmax(100px, 1fr) 200px 120px; color: #475569 }
.part strong, .part b { color: #12243a }
.notice { padding: 52px 20px; justify-content: center; flex-wrap: wrap; color: #56677b }
.notice[role=alert] { color: #a22e17 }
.scroll-note { display: none }
@media (max-width: 1000px) {
  .scroll-note { display: inline; color: #0d6b64; font-weight: 700 }
}
footer { padding: 12px 22px; gap: 18px; justify-content: space-between; background: #fafcfe }
footer span { font-weight: 750; white-space: nowrap }
@media (max-width: 840px) {
  header { flex-wrap: wrap; padding: 12px; gap: 8px }
  .actions { order: 3; width: 100%; flex-wrap: wrap }
  .filters { padding: 8px 12px }
  .filters [role=group] button { padding: 3px 6px }
  .actions button, .filters button, select { font-size: 12px; padding: 6px 8px }
  .sheet { min-height: 125px }
  footer p { font-size: 11px }
  th:first-child, tr.product > th { min-width: 145px; width: 145px; max-width: 145px; padding-left: 12px; border-right: 1px solid #e2e8f0 }
  .detail td { padding-inline: 12px }
  .detail ul, .detail section { position: sticky; left: 12px; width: calc(96vw - 38px) }
  li { grid-template-columns: 58px 1fr auto; gap: 6px }
  .part { grid-template-columns: 1fr auto; gap: 4px }
  .part b { text-align: right }
  footer { padding: 8px 12px; gap: 8px }
}
@media (max-height: 520px) {
  .series-overview[open] { display: block; overflow-y: auto }
  .sheet { max-height: 60dvh }
}
</style>
