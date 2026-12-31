<script setup lang="ts">
import { onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import { ClipboardCheck } from '@lucide/vue'
import { getApiErrorMessage, http } from '@/lib/http'

const props = defineProps<{ factoryId: string }>()
const categories = { OK: '相符', MISSING: '未查到收件', WAREHOUSE: '仅仓库导入', CHECK: '需核对', HISTORY: '仅历史' }
type Category = keyof typeof categories
type Filter = Category | 'ALL' | 'ISSUES'
interface Result {
  scanned: number
  counts: Record<Category, number>
  total: number
  offset: number
  items: Array<{
    source_sheet?: string; source_row?: number; received_at?: string; customer_name: string; contract_no: string | null; item_no: string; source_reference: string; customer_po: string | null
    quantity: number | string | null; customer_due_date: string | null; reason: string; status: Category; order_type: string | null
  }>
}

type Source = 'WAREHOUSE' | 'LEDGER'
const source = ref<Source>('WAREHOUSE')
const excludeIndonesia = ref(false)
const start = ref('')
const end = ref('')
const expanded = ref(false)
const busy = ref(false)
const result = shallowRef<Result>()
const error = ref('')
const search = ref('')
const status = ref<Filter>('ISSUES')
const size = 20
let active: AbortController | undefined
let applied = { search: '', start: '', end: '' }

function close() {
  active?.abort()
  active = undefined
  expanded.value = busy.value = excludeIndonesia.value = false
  search.value = error.value = start.value = end.value = ''
  status.value = 'ISSUES'
  result.value = undefined
}
watch(() => props.factoryId, close, { flush: 'sync' })
onBeforeUnmount(close)

function toggle(next: Source) {
  if (expanded.value && source.value === next) return close()
  source.value = next
  status.value = 'ISSUES'
  check()
}

async function check(offset = 0) {
  active?.abort()
  const controller = new AbortController()
  active = controller
  if (offset === 0) applied = { search: search.value.trim(), start: start.value, end: end.value }
  busy.value = expanded.value = true
  result.value = undefined
  error.value = ''
  try {
    const { data } = await http.get<Result>('/carton-procurement/schedule-summary/handoff-check', {
      params: { factory_id: props.factoryId, status: status.value, offset, limit: size, source: source.value,
        exclude_indonesia: source.value === 'LEDGER' && excludeIndonesia.value,
        search: applied.search, start: applied.start || undefined, end: applied.end || undefined },
      signal: controller.signal,
    })
    if (!controller.signal.aborted) result.value = data
  } catch (e) {
    if (!controller.signal.aborted) {
      error.value = (e as { response?: { status?: number } })?.response?.status === 403 && source.value === 'LEDGER'
        ? '逐单核对需要本厂业务台账读取权限。仍可在下方查看仓库已收到的批次。'
        : '未能完成核对。' + getApiErrorMessage(e)
    }
  } finally {
    if (active === controller) { active = undefined; busy.value = false }
  }
}
</script>

<template>
  <section aria-label="业务收件核对" class="mt-3 border-t border-slate-100 pt-3 text-xs text-slate-700">
    <div class="flex flex-wrap items-center gap-2">
      <button type="button" class="carton-workspace-button" :aria-expanded="expanded && source === 'WAREHOUSE'" @click="toggle('WAREHOUSE')">
        <ClipboardCheck class="size-4" aria-hidden="true" />{{ expanded && source === 'WAREHOUSE' ? '收起异常' : '收件异常' }}
      </button>
      <button type="button" class="carton-workspace-button" :aria-expanded="expanded && source === 'LEDGER'" @click="toggle('LEDGER')">
        {{ expanded && source === 'LEDGER' ? '收起核对' : '核对业务收件' }}
      </button>
      <span class="leading-5 text-slate-600">仅供核对，不补单、不下单。</span>
    </div>
    <template v-if="expanded">
      <p class="mt-3 font-semibold leading-5 text-teal-900">{{ source === 'WAREHOUSE' ? '收件异常 · 已收到，因订单类型未进入常规采购清单' : '核对业务收件 · 对照筛选范围内未走完订单与排期，需业务台账读取权限' }}</p>
      <form class="mt-2 flex flex-wrap items-end gap-2" @submit.prevent="check()">
        <label class="grid min-w-0 gap-1">客户交期从<input v-model="start" type="date" :max="end || undefined" class="h-9 min-w-0 rounded-lg border border-slate-200 px-2" /></label>
        <label class="grid min-w-0 gap-1">到<input v-model="end" type="date" :min="start || undefined" class="h-9 min-w-0 rounded-lg border border-slate-200 px-2" /></label>
        <label v-if="source === 'LEDGER'" class="flex h-9 items-center gap-1">
          <input type="checkbox" v-model="excludeIndonesia" @change="check()" />排除 Jakks 印尼模板
        </label>
        <select v-if="source === 'LEDGER'" v-model="status" aria-label="收件核对结果" class="h-9 rounded-lg border border-slate-200 bg-white px-2" @change="check()">
          <option value="ISSUES">全部异常</option>
          <option value="ALL">全部结果</option>
          <option v-for="(text, key) in categories" :key="key" :value="key">{{ text }}</option>
        </select>
        <input v-model="search" type="search" aria-label="搜索收件核对" maxlength="200" placeholder="客户、合同、货号、SO 或 PO"
          class="h-9 w-56 min-w-0 max-w-full rounded-lg border border-slate-200 px-3" />
        <button type="submit" class="carton-workspace-button" :disabled="busy">重新核对</button>
      </form>
      <p v-if="busy" role="status" class="mt-2">正在逐单核对本厂排期…</p>
      <p v-if="error" role="alert" class="mt-2 text-amber-800">{{ error }}</p>
      <template v-if="result">
        <p v-if="source === 'LEDGER'" role="status" class="mt-3 flex flex-wrap gap-x-4 gap-y-1 font-semibold tabular-nums">
          <span>筛选范围内未走完 {{ result.scanned }} 行</span>
          <span v-for="(text, key) in categories" :key="key" :class="key === 'OK' ? 'text-teal-800' : result.counts[key] ? 'text-amber-800' : 'text-slate-500'">
            {{ text }} {{ result.counts[key] }}
          </span>
        </p>
        <p v-if="source === 'LEDGER'" class="mt-1 text-[11px] leading-5 text-slate-500">未查到收件时，先核对原表、客户绑定和原采购单。数量或交期不一致时，联系业务确认。</p>
        <p v-else role="status" class="mt-3 font-semibold">匹配 {{ result.total }} 行 · 请先查原表及已有采购单</p>
        <p v-if="!result.items.length" class="mt-2">当前筛选没有匹配记录</p>
        <ul v-else class="mt-2 divide-y divide-slate-100 border-y border-slate-100">
          <li v-for="(row, index) in result.items" :key="index"
            class="grid gap-2 break-all py-2 leading-5 md:grid-cols-[1.2fr_1fr_1fr_1.4fr]">
            <div><strong>{{ row.customer_name }} · {{ row.contract_no || '缺合同' }}</strong><div>{{ row.item_no || '缺货号' }} · {{ row.order_type || '未填类型' }}</div></div>
            <div>SO {{ row.source_reference || '—' }}<div>PO {{ row.customer_po || '—' }}</div></div>
            <div>数量 {{ row.quantity == null ? '—' : Number(row.quantity) }}<div>走货 {{ row.customer_due_date || '—' }}</div></div>
            <div :class="row.status === 'OK' ? 'text-teal-800' : 'text-amber-800'">{{ row.reason }}
              <div v-if="row.received_at" class="text-slate-600">{{ row.received_at }} · {{ row.source_sheet }} 第 {{ row.source_row }} 行</div>
            </div>
          </li>
        </ul>
        <div class="mt-2 flex flex-wrap items-center justify-end gap-2">
          <span class="mr-auto">筛选结果 {{ result.total }} 行</span>
          <button type="button" class="carton-workspace-button" :disabled="!result.offset" @click="check(result.offset - size)">上一页</button>
          <span>{{ result.offset / size + 1 }} / {{ Math.max(1, Math.ceil(result.total / size)) }}</span>
          <button type="button" class="carton-workspace-button" :disabled="result.offset + size >= result.total" @click="check(result.offset + size)">下一页</button>
        </div>
      </template>
    </template>
  </section>
</template>
