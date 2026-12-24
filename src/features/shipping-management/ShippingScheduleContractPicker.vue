<script setup lang="ts">
import { computed, ref, shallowRef, watch } from 'vue'
import { listScheduleRows, type ShippingScheduleRow } from '@/api/shippingMail'
import { Dialog, DialogContent, DialogDescription, DialogTitle, DialogTrigger } from '@/components/ui/dialog'
import { getApiErrorMessage } from '@/lib/http'
import { visibleRowKey } from './mailScheduleChoice'

const props = defineProps<{ factoryId: string; mailContract: string; disabled: boolean }>()
const emit = defineEmits<{ select: [rows: ShippingScheduleRow[]] }>()
const open = ref(false)
const loading = ref(false)
const error = ref('')
const rows = shallowRef<ShippingScheduleRow[]>([])
const query = ref('')
const page = ref(1)
const pageSize = 25
// Keep individual schedule rows, including split deliveries with identical codes.
const selected = shallowRef<ShippingScheduleRow[]>([])
const contract = computed(() => selected.value[0]?.contract_no.trim() || '')
const missing = new Set(['', '/', '／', '-', '—', '未填合同号'])
const duplicates = computed(() => {
  const seen = new Set<string>()
  const repeated = new Set<string>()
  for (const row of rows.value) {
    const key = visibleRowKey(row)
    if (seen.has(key)) repeated.add(key)
    seen.add(key)
  }
  return repeated
})
const duplicate = (row: ShippingScheduleRow) => duplicates.value.has(visibleRowKey(row))
const hasCode = (row: ShippingScheduleRow) => !missing.has(row.product_code?.trim() || '')
const canUse = (row: ShippingScheduleRow) => hasCode(row) && !duplicate(row)
const sameContract = (row: ShippingScheduleRow) => row.contract_no.trim() === contract.value
const normalize = (s: string) => (s || '').normalize('NFKC').toLowerCase().replace(/\s+/g, '')
const filtered = computed(() => {
  const key = normalize(query.value)
  if (!key) return rows.value
  return rows.value.filter(row => [row.contract_no, row.product_code, row.customer, row.customer_po, row.product_name, row.so_number, row.sales_order_no]
    .some(field => normalize(field).includes(key)))
})
const pages = computed(() => Math.max(1, Math.ceil(filtered.value.length / pageSize)))
const visible = computed(() => filtered.value.slice((page.value - 1) * pageSize, page.value * pageSize))
const group = computed(() => {
  const first = selected.value[0]
  if (!first?.customer || selected.value.some(row => row.customer !== first.customer)) return []
  const candidates = visible.value.filter(row => sameContract(row) && row.customer === first.customer && canUse(row))
  // If one PO repeats the same SKU, each batch needs an explicit check.
  const keys = new Set(candidates.map(row => JSON.stringify([row.product_code.trim(), row.customer_po?.trim()])))
  return keys.size === candidates.length ? candidates : []
})
const groupRemaining = computed(() => group.value.filter(row => !selected.value.includes(row)))
watch(query, () => { page.value = 1 })

let request = 0
async function load() {
  const current = ++request
  const site = props.factoryId
  loading.value = true
  error.value = ''
  try {
    const result = await listScheduleRows(site)
    if (current !== request || site !== props.factoryId) return
    rows.value = result.rows.filter(row => !missing.has(row.contract_no?.trim() || ''))
  } catch (e) {
    if (current === request) error.value = '读取工厂排单失败，' + getApiErrorMessage(e)
  } finally {
    if (current === request) loading.value = false
  }
}
watch(open, active => {
  request++
  rows.value = []
  selected.value = []
  query.value = ''
  page.value = 1
  if (active) void load()
})
watch(() => props.factoryId, () => { open.value = false })

function toggle(row: ShippingScheduleRow) {
  if (!canUse(row) || (contract.value && !sameContract(row))) return
  selected.value = selected.value.includes(row)
    ? selected.value.filter(item => item !== row)
    : [...selected.value, row]
}
function confirm() {
  if (props.disabled || !selected.value.length) return
  const checked = new Set(selected.value)
  emit('select', rows.value.filter(row => checked.has(row)))
  open.value = false
}
</script>

<template>
  <Dialog v-model:open="open">
    <DialogTrigger as-child>
      <button type="button" :disabled="disabled" class="h-8 shrink-0 rounded-md border border-emerald-300 bg-white px-2 text-[11px] font-semibold text-emerald-800 hover:bg-emerald-50 disabled:opacity-50">从排单选择</button>
    </DialogTrigger>
    <DialogContent class="flex max-h-[90dvh] max-w-4xl flex-col gap-3 bg-white p-4 text-xs sm:p-5">
      <DialogTitle class="text-emerald-950">从工厂货期排单选择合同</DialogTitle>
      <DialogDescription class="text-xs">
        邮件原合同号 {{ mailContract || '未识别' }}。可勾选同一合同的多行明细，导入时将替换本次制单的货物明细。
      </DialogDescription>
      <input v-model="query" type="search" aria-label="搜索工厂排单" placeholder="搜索合同号、备案货号、客户、PO、品名或 SO"
        class="h-9 w-full shrink-0 rounded-md border border-slate-200 px-3 outline-none focus:border-emerald-500 focus:ring-2 focus:ring-emerald-100">
      <div v-if="loading" class="py-6 text-center text-slate-600" role="status">正在读取工厂排单…</div>
      <div v-else-if="error" class="py-6 text-center text-rose-700" role="alert">
        {{ error }} <button type="button" class="ml-2 underline" @click="load">重试</button>
      </div>
      <p v-else-if="!filtered.length" class="py-6 text-center text-slate-600" role="status">
        {{ query ? '没有符合的排单，请更换关键词。' : '当前厂区没有可选合同。' }}
      </p>
      <template v-else>
        <div :key="page + ':' + query" class="min-h-0 overflow-auto rounded-lg border border-emerald-100">
          <table class="w-full min-w-[690px] text-left text-[11px]">
            <thead class="sticky top-0 bg-emerald-50 text-emerald-950">
              <tr><th class="p-2">合同号 / SO</th><th>备案货号 / 品名</th><th>客户 / PO</th><th>走货期 / 港口</th><th class="pr-2 text-right">数量 / 箱数</th></tr>
            </thead>
            <tbody class="divide-y divide-slate-100">
              <tr v-for="(row, index) in visible" :key="index" class="hover:bg-emerald-50/50" :class="{ 'bg-emerald-50': selected.includes(row) }">
                <td class="max-w-64 break-words p-2 font-semibold text-emerald-900">
                  <label class="flex cursor-pointer items-center gap-2">
                    <input type="checkbox" :checked="selected.includes(row)" :disabled="!canUse(row) || (!!contract && !sameContract(row))"
                      :aria-label="['选择', row.contract_no, row.product_code, row.customer_po, row.customer, row.requested_ship_date || row.planned_ship_date, row.so_number || row.sales_order_no, row.port, row.quantity].filter(Boolean).join(' ')"
                      class="shrink-0 accent-emerald-700" @change="toggle(row)">
                    {{ row.contract_no }}
                  </label>
                  <p class="ml-5 font-normal text-slate-500">{{ row.so_number || row.sales_order_no || '—' }}</p>
                  <p v-if="duplicate(row)" class="ml-5 font-normal text-amber-700">资料相同，请在原排单核对</p>
                </td>
                <td class="max-w-48 break-words py-1.5 pr-2">
                  <span v-if="hasCode(row)">{{ row.product_code }}</span><span v-else class="text-amber-700">缺少备案货号</span>
                  <p class="truncate text-slate-500" :title="row.product_name">{{ row.product_name }}</p>
                </td>
                <td class="max-w-44 break-words pr-2">{{ row.customer || '—' }}<p class="text-slate-500">{{ row.customer_po || '—' }}</p></td>
                <td class="pr-2"><span class="whitespace-nowrap">{{ row.requested_ship_date || row.planned_ship_date || '—' }}</span><p class="text-slate-500">{{ row.port || '—' }}</p></td>
                <td class="pr-2 text-right tabular-nums">{{ row.quantity ?? '—' }} / {{ row.cartons ?? '—' }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <div class="flex items-center justify-end gap-3 text-slate-600">
          <span class="mr-auto">共 {{ filtered.length }} 行</span>
          <button type="button" :disabled="page === 1" class="disabled:opacity-40" @click="page--">上一页</button>
          {{ page }} / {{ pages }}
          <button type="button" :disabled="page === pages" class="disabled:opacity-40" @click="page++">下一页</button>
        </div>
      </template>
      <div class="flex flex-wrap items-center gap-2 border-t border-slate-100 pt-3">
        <div v-if="contract" class="flex flex-wrap items-center gap-2 text-emerald-900">
          <span role="status">{{ contract }} · 已选 {{ selected.length }} 行</span>
          <button v-if="groupRemaining.length" type="button" class="underline" @click="selected = [...selected, ...groupRemaining]">全选本页同合同同客户（{{ group.length }} 行）</button>
          <button type="button" class="text-slate-600 underline" @click="selected = []">清空选择</button>
        </div>
        <button type="button" class="ml-auto h-8 rounded-md border border-slate-200 px-3" @click="open = false">取消</button>
        <button type="button" class="h-8 rounded-md bg-emerald-700 px-3 font-semibold text-white hover:bg-emerald-800 disabled:opacity-40"
          :disabled="!selected.length || disabled" @click="confirm">使用所选合同</button>
      </div>
    </DialogContent>
  </Dialog>
</template>
