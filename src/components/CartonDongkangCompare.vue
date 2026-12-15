<script setup lang="ts">
import { computed, onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import { FileSpreadsheet, RefreshCw } from '@lucide/vue'
import { compareDongkang, type Comparison, type ComparedNote, type MatchState } from '@/api/cartonDongkang'
import type { MonthlyReconciliation, MonthlySettlementLine } from '@/api/cartonSupplierSettlement'
import { getApiErrorMessage } from '@/lib/http'

const props = defineProps<{ ledger: MonthlyReconciliation | null; disabled: boolean; factoryName: string }>()
const emit = defineEmits<{ reload: []; receipt: [line: MonthlySettlementLine, event: Event] }>()
const picker = ref<HTMLInputElement>()
const selected = shallowRef<File[]>([])
const result = shallowRef<Comparison>()
const pending = ref(false)
const error = ref('')
const mode = ref<'issues' | 'all'>('issues')
const search = ref('')
const limit = ref(40)
let controller: AbortController | undefined
const labels: Record<MatchState, string> = {
  MATCH: '金额一致', NO_RECEIPT: '本月未找到收料', NO_BILL: '东康表未列', UNPRICED: '待核价',
  REVIEW: '凭证待核实', DIFFERENT: '金额不符',
}
const money = (v: string | null) => v === null ? '待核价' : Number(v).toLocaleString('zh-CN', {
  minimumFractionDigits: 2, maximumFractionDigits: 2,
})
const sign = (v: string) => (Number(v) > 0 ? '+' : '') + money(v)
const issues = computed(() => result.value?.rows.filter(r => r.status !== 'MATCH') || [])
const noReceipts = computed(() => result.value?.rows.every(row => row.status === 'NO_RECEIPT'))
const rows = computed(() => (mode.value === 'issues' ? issues.value : result.value?.rows || [])
  .filter(r => r.number.toLowerCase().includes(search.value.trim().toLowerCase())))
const byKey = computed(() => new Map(props.ledger?.lines.map(line => [line.source_key, line])))
function sources(row: ComparedNote) {
  const refs = new Map<string, MonthlySettlementLine>()
  for (const key of row.sources) {
    const line = byKey.value.get(key)
    if (line?.reference?.kind === 'RECEIPT') refs.set(line.reference.id, line)
  }
  return Array.from(refs.values())
}
function reset() {
  controller?.abort()
  selected.value = []; result.value = undefined; pending.value = false
  error.value = ''; search.value = ''; limit.value = 40
}
function select(event: Event) {
  const input = event.target as HTMLInputElement
  if (!input.files?.length) return
  reset()
  selected.value = Array.from(input.files)
  input.value = ''
  void compare()
}
async function compare() {
  const ledger = props.ledger
  if (!ledger || !selected.value.length || props.disabled) return
  controller?.abort()
  const current = new AbortController()
  controller = current
  pending.value = true; result.value = undefined; error.value = ''
  try {
    const data = await compareDongkang(ledger.factory_id, ledger.period, ledger.currency, selected.value, current.signal)
    if (current.signal.aborted) return
    if (data.factory_id !== ledger.factory_id || data.period !== ledger.period || data.currency !== ledger.currency
      || data.source_fingerprint !== ledger.source_fingerprint) {
      error.value = '本月账目已更新，请点“重新核对”读取最新收料。'
      return
    }
    result.value = data
    mode.value = issues.value.length ? 'issues' : 'all'
    limit.value = 40; search.value = ''
  } catch (cause) {
    if (!current.signal.aborted) error.value = getApiErrorMessage(cause)
  } finally { if (!current.signal.aborted) pending.value = false }
}
watch([mode, search], () => { limit.value = 40 })
watch(() => props.ledger, ledger => {
  controller?.abort(); result.value = undefined; pending.value = false
  if (ledger && selected.value.length) void compare()
})
onBeforeUnmount(() => controller?.abort())
</script>

<template>
  <section class="dk border-y border-teal-200 bg-teal-50/50 text-xs" aria-label="东康 Excel 核对">
    <div class="flex flex-wrap items-center gap-3 px-4 py-3">
      <FileSpreadsheet class="size-5 shrink-0 text-teal-700" aria-hidden="true" />
      <div class="min-w-0 flex-1 basis-56">
        <h2 class="text-sm font-semibold text-slate-950">东康月结单核对</h2>
        <p class="mt-1 text-slate-600">{{ factoryName }} · {{ ledger?.period }} 全厂送货款，按送货单编号核对。可多选同月分单，仅读取对账页。</p>
      </div>
      <input ref="picker" type="file" multiple accept=".xls,.xlsx" hidden aria-label="选择东康月结单" @change="select">
      <button v-if="selected.length" type="button" class="carton-workspace-button" @click="reset">清除文件</button>
      <button v-if="selected.length" type="button" class="carton-workspace-button inline-flex items-center gap-1"
        :disabled="pending || disabled || !ledger" @click="emit('reload')"><RefreshCw class="size-3.5" aria-hidden="true" />重新核对</button>
      <button type="button" class="carton-workspace-button carton-button-primary" :disabled="disabled || !ledger || pending"
        @click="picker?.click()">{{ selected.length ? '更换账单' : '选择东康 Excel' }}</button>
    </div>
    <p v-if="pending" role="status" class="px-4 pb-3">正在逐单核对 {{ selected.length }} 份账单…</p>
    <p v-if="error" role="alert" class="break-words px-4 pb-3 text-red-800">{{ error }}</p>
    <template v-if="result">
      <div class="mx-4 grid grid-cols-1 gap-3 border-y border-teal-200 py-3 sm:grid-cols-3">
        <div>东康货款 · {{ result.files.length }} 份<strong>{{ money(result.gross) }}</strong></div>
        <div>本月验收货款<strong>{{ money(result.inbound) }}</strong></div>
        <div>货款差额 · 东康减验收（元）<strong :class="result.difference === null || Number(result.difference) ? 'text-amber-800' : 'text-teal-800'">{{ noReceipts ? '暂无收料可比' : result.difference === null ? '待核价' : sign(result.difference) }}</strong></div>
      </div>
      <div class="space-y-1 px-4 py-3 leading-5 text-slate-700">
        <p v-if="noReceipts" role="status" class="font-semibold text-amber-900">本厂当月没有验收记录。请先核实厂区、月份和收料历史，暂不能判断东康多收或少收。</p>
        <div v-for="(file, i) in result.files" :key="i" class="break-all">
          <b>{{ i+1 }} · {{ file.filename }}</b>　{{ file.count }} 单 · 货款 {{ money(file.gross) }} 元
          <span v-for="fee in file.deductions" :key="fee.row" class="text-amber-900">　{{ fee.label }} {{ money(fee.amount) }} 元</span>
          <span v-if="file.deductions.length">　扣后 {{ money(file.net) }} 元</span>
        </div>
        <p v-if="Number(result.deducted)">合计扣费 {{ money(result.deducted) }} 元，东康表列净额 {{ money(result.net) }} 元。扣费单列核实，不改入库价。</p>
        <p>只比送货款，重量单位为公斤。退货和退款另核。请核实分批、跨月或未列单据，核对结果不会自动改账。</p>
      </div>
      <div class="flex flex-wrap items-center gap-2 border-t border-teal-100 bg-white px-4 py-2">
        <button type="button" class="carton-workspace-button" :aria-pressed="mode==='issues'" @click="mode='issues'">待核对 {{ issues.length }}</button>
        <button type="button" class="carton-workspace-button" :aria-pressed="mode==='all'" @click="mode='all'">全部 {{ result.rows.length }}</button>
        <input v-model="search" class="min-w-0 rounded-md border bg-white px-3 py-2" type="search" aria-label="按送货单号筛选核对结果" placeholder="查送货单号">
        <span role="status" class="ml-auto font-semibold text-teal-800">{{ result.rows.length - issues.length }} 单金额一致</span>
      </div>
      <div class="max-h-[26rem] overflow-auto bg-white" tabindex="0" aria-label="账单差异明细">
        <table class="w-full text-left tabular-nums">
          <thead class="sticky top-0 bg-slate-100 text-slate-700"><tr>
            <th>送货单号 / 来源</th><th>核对结果</th><th>送货日 / 验收日</th><th>东康金额</th><th>验收金额</th><th>差额</th><th>核查</th>
          </tr></thead>
          <tbody>
            <tr v-for="row in rows.slice(0,limit)" :key="row.number" class="border-b border-slate-100 hover:bg-teal-50/40">
              <td><b class="font-mono">{{ row.number }}</b><small v-if="row.bill">第 {{ row.bill.file+1 }} 份 · 第 {{ row.bill.row }} 行<span v-if="row.bill.weight != null"> · {{ row.bill.weight }} kg</span></small></td>
              <td><b :class="row.status === 'MATCH' ? 'text-teal-800' : 'text-amber-800'">{{ labels[row.status] }}</b>
                <small v-if="row.issues.length" class="max-w-60 whitespace-normal">{{ row.issues.join('、') }}</small></td>
              <td>{{ row.bill?.date || '—' }}<small>{{ row.accepted.join('、') || '—' }}</small></td>
              <td>{{ row.bill ? money(row.bill.amount) : '—' }}</td>
              <td>{{ row.sources.length ? money(row.amount) : '—' }}</td>
              <td :class="{ 'font-bold text-amber-800': Number(row.difference) }">{{ row.difference === null ? '—' : sign(row.difference) }}</td>
              <td><span v-if="!row.sources.length" class="text-slate-600">查收料历史及跨月</span>
                <button v-for="(line,i) in sources(row)" :key="line.source_key" type="button" :disabled="disabled" class="mr-2 text-teal-800 underline underline-offset-2"
                  @click="emit('receipt',line,$event)">原收料单{{ sources(row).length>1 ? i+1 : '' }}</button></td>
            </tr>
          </tbody>
        </table>
        <p v-if="!rows.length" class="p-4 text-center text-slate-600">{{ search ? '未找到对应送货单' : '当前没有待核对的送货单' }}</p>
        <button v-if="rows.length>limit" type="button" class="carton-workspace-button m-2" @click="limit+=40">显示更多</button>
      </div>
    </template>
  </section>
</template>

<style scoped>
.dk { min-width:0; color:var(--color-slate-800); }
.dk strong { display:block; margin-top:4px; font-size:1.25rem; font-variant-numeric:tabular-nums; overflow-wrap:anywhere; }
.dk small { display:block; font-size:11px; margin-top:4px; color:var(--color-slate-600); }
.dk :is(th,td) { padding:10px 14px; white-space:nowrap; }
.dk :is(th,td):nth-child(n+4):nth-child(-n+6) { text-align:right; }
.dk button[aria-pressed="true"] { color:white; background:var(--color-teal-800); }
.dk :focus-visible { outline:2px solid var(--color-teal-700); outline-offset:2px; }
</style>
