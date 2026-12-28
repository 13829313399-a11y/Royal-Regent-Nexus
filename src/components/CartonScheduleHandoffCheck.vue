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
    customer_name: string; contract_no: string | null; item_no: string; source_reference: string; customer_po: string | null
    quantity: number | string | null; customer_due_date: string | null; reason: string; status: Category; order_type: string | null
  }>
}

interface DailyCheck {
  status: 'PENDING' | 'FAILED' | 'SUCCESS'
  checked_at?: string
  counts?: Result['counts']
}
const daily = shallowRef<DailyCheck>()
const expanded = ref(false)
const busy = ref(false)
const result = shallowRef<Result>()
const error = ref('')
const search = ref('')
const status = ref<Filter>('ISSUES')
const size = 20
let active: AbortController | undefined
let applied = ''

function close() {
  active?.abort()
  active = undefined
  expanded.value = busy.value = false
  search.value = error.value = applied = ''
  status.value = 'ISSUES'
  result.value = undefined
}
watch(() => props.factoryId, async (factory, _, onCleanup) => {
  close()
  daily.value = undefined
  const controller = new AbortController()
  onCleanup(() => controller.abort())
  try {
    const { data } = await http.get<DailyCheck>('/carton-procurement/schedule-summary/handoff-status', {
      params: { factory_id: factory }, signal: controller.signal,
    })
    if (!controller.signal.aborted) daily.value = data
  } catch {
    // No ledger permission or no snapshot. Keep the existing on-demand comparison available.
  }
}, { immediate: true, flush: 'sync' })
onBeforeUnmount(close)

async function check(offset = 0) {
  active?.abort()
  const controller = new AbortController()
  active = controller
  if (offset === 0) applied = search.value.trim()
  busy.value = expanded.value = true
  result.value = undefined
  error.value = ''
  try {
    const { data } = await http.get<Result>('/carton-procurement/schedule-summary/handoff-check', {
      params: { factory_id: props.factoryId, status: status.value, offset, limit: size, search: applied },
      signal: controller.signal,
    })
    if (!controller.signal.aborted) result.value = data
  } catch (e) {
    if (!controller.signal.aborted) {
      error.value = (e as { response?: { status?: number } })?.response?.status === 403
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
      <button type="button" class="carton-workspace-button" :aria-expanded="expanded" @click="expanded ? close() : check()">
        <ClipboardCheck class="size-4" aria-hidden="true" />{{ expanded ? '收起核对' : '核对业务收件' }}
      </button>
      <span v-if="!expanded && daily?.status === 'FAILED'" role="status" class="text-amber-800">
        {{ daily.checked_at?.slice(5, 16).replace('T', ' ') }} 自动核对未完成，可点「核对业务收件」重查。
      </span>
      <span v-else-if="!expanded && daily?.counts" role="status" class="leading-5"
        :class="daily.counts.MISSING || daily.counts.CHECK ? 'text-amber-800' : 'text-slate-500'">
        {{ daily.checked_at?.slice(5, 16).replace('T', ' ') }} 自动核对 · 未查到收件 {{ daily.counts.MISSING }} 行 ·
        需核对 {{ daily.counts.CHECK }} 行 · 仅仓库导入 {{ daily.counts.WAREHOUSE }} 行 · 仅历史 {{ daily.counts.HISTORY }} 行
      </span>
      <span v-else class="text-[11px] leading-5 text-slate-500">对照本厂业务未走完订单与当前排期。仅核对，不补单。</span>
    </div>
    <template v-if="expanded">
      <form class="mt-2 flex flex-wrap items-center gap-2" @submit.prevent="check()">
        <select v-model="status" aria-label="收件核对结果" class="h-9 rounded-lg border border-slate-200 bg-white px-2" @change="check()">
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
        <p role="status" class="mt-3 flex flex-wrap gap-x-4 gap-y-1 font-semibold tabular-nums">
          <span>本厂未走完 {{ result.scanned }} 行</span>
          <span v-for="(text, key) in categories" :key="key" :class="key === 'OK' ? 'text-teal-800' : result.counts[key] ? 'text-amber-800' : 'text-slate-500'">
            {{ text }} {{ result.counts[key] }}
          </span>
        </p>
        <p class="mt-1 text-[11px] leading-5 text-slate-500">未查到收件时，先核对原表、客户绑定和原采购单。数量或交期不一致时，联系业务确认。</p>
        <ul class="mt-2 divide-y divide-slate-100 border-y border-slate-100">
          <li v-for="(row, index) in result.items" :key="index"
            class="grid gap-2 break-all py-2 leading-5 md:grid-cols-[1.2fr_1fr_1fr_1.4fr]">
            <div><strong>{{ row.customer_name }} · {{ row.contract_no || '缺合同' }}</strong><div>{{ row.item_no || '缺货号' }} · {{ row.order_type || '未填类型' }}</div></div>
            <div>SO {{ row.source_reference || '—' }}<div>PO {{ row.customer_po || '—' }}</div></div>
            <div>数量 {{ row.quantity == null ? '—' : Number(row.quantity) }}<div>走货 {{ row.customer_due_date || '—' }}</div></div>
            <div :class="row.status === 'OK' ? 'text-teal-800' : 'text-amber-800'">{{ row.reason }}</div>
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
