<script lang="ts">
export interface ScheduleBatchPickerRow {
  id: string
  contract: string
  customerPo: string
  businessSo: string
  orderType: string
  quantity: number
  packing: string
  inspection: string
  shipping: string
  insideFilters: boolean
}
</script>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import CartonOrderDetailDialog from '@/components/CartonOrderDetailDialog.vue'
import { Button } from '@/components/ui/button'
import { matchesScheduleBatchSearch, SCHEDULE_BATCH_LIMIT } from '@/features/carton-procurement/scheduleBatch'

const props = defineProps<{
  customer: string
  item: string
  rows: ScheduleBatchPickerRow[]
  excluded: ReadonlyMap<string, number>
  anchorId: string
  canReturn: boolean
  replacesSelection: boolean
  unavailable: boolean
  error: string
}>()
const emit = defineEmits<{ close: []; back: []; next: [ids: string[]]; closeAutoFocus: [event: Event] }>()

const picked = ref(new Set(props.anchorId ? [props.anchorId] : []))
const query = ref('')
const sort = ref<'SOURCE' | 'SHIPPING'>('SOURCE')
const pageSize = 12
const anchorIndex = props.rows.findIndex(row => row.id === props.anchorId)
const page = ref(anchorIndex < 0 ? 1 : Math.floor(anchorIndex / pageSize) + 1)
const limitMessage = ref('')
const numberFormat = new Intl.NumberFormat('zh-CN')
const insideRows = computed(() => props.rows.filter(row => row.insideFilters))
const excludedCount = computed(() => [...props.excluded.values()].reduce((sum, count) => sum + count, 0))
const selectedRows = computed(() => props.rows.filter(row => picked.value.has(row.id)))
const selectionChanged = computed(() => selectedRows.value.length !== picked.value.size)
const canContinue = computed(() => !props.unavailable && !selectionChanged.value
  && picked.value.size > 0 && picked.value.size <= SCHEDULE_BATCH_LIMIT)
const matched = computed(() => {
  const rows = props.rows.filter(row => matchesScheduleBatchSearch(query.value, row.contract, row.customerPo, row.businessSo))
  return sort.value === 'SOURCE' ? rows : rows.sort((left, right) => left.shipping.localeCompare(right.shipping))
})
const pageCount = computed(() => Math.max(1, Math.ceil(matched.value.length / pageSize)))
const pageRows = computed(() => matched.value.slice((page.value - 1) * pageSize, page.value * pageSize))
watch([query, sort], () => { page.value = 1 }, { flush: 'sync' })
watch(pageCount, count => { page.value = Math.min(page.value, count) })

function setSelection(rows: ScheduleBatchPickerRow[]) {
  const anchor = rows.find(row => row.id === props.anchorId)
  const order = anchor ? [anchor, ...rows.filter(row => row.id !== anchor.id)] : rows
  picked.value = new Set(order.slice(0, SCHEDULE_BATCH_LIMIT).map(row => row.id))
  limitMessage.value = order.length > SCHEDULE_BATCH_LIMIT
    ? `已勾选 ${SCHEDULE_BATCH_LIMIT} 条，本次其余 ${order.length - SCHEDULE_BATCH_LIMIT} 条请分批办理。` : ''
}

function toggle(id: string, event: Event) {
  const checkbox = event.currentTarget as HTMLInputElement
  if (checkbox.checked && picked.value.size >= SCHEDULE_BATCH_LIMIT) {
    checkbox.checked = false
    limitMessage.value = `本批已选满 ${SCHEDULE_BATCH_LIMIT} 条，请先取消一条或分批办理。`
    return
  }
  if (checkbox.checked) picked.value.add(id)
  else picked.value.delete(id)
  limitMessage.value = ''
}

function next() {
  if (canContinue.value) emit('next', selectedRows.value.map(row => row.id))
}
</script>

<template>
  <CartonOrderDetailDialog title="选择同货号排期" :description="`${customer} · 货号 ${item}`" close-label="关闭同货号排期选择"
    @close="emit('close')" @close-auto-focus="event => emit('closeAutoFocus', event)">
    <div class="space-y-4">
      <div class="flex flex-wrap items-start justify-between gap-3 rounded-xl border border-teal-100 bg-teal-50/70 px-4 py-3">
        <div class="space-y-1 text-xs leading-relaxed text-slate-700">
          <p class="text-sm font-semibold text-slate-900">可下单 {{ rows.length }} 条<span class="ml-3 text-xs font-medium text-teal-800">筛选内 {{ insideRows.length }} 条</span></p>
          <p v-if="excludedCount">已排除 {{ excludedCount }} 条 · {{ [...excluded].map(([reason, count]) => `${reason}（${count} 条）`).join('；') }}</p>
          <p v-if="replacesSelection" class="font-semibold text-amber-800">确认下一步后将替换主表当前选择。取消会保留主表勾选。</p>
          <p v-if="rows.length > SCHEDULE_BATCH_LIMIT" class="text-amber-800">每批最多 {{ SCHEDULE_BATCH_LIMIT }} 条，其余排期请分批办理。</p>
        </div>
        <Button v-if="canReturn" type="button" size="sm" variant="outline" @click="emit('back')">返回分组列表</Button>
      </div>

      <div class="flex flex-wrap items-end justify-between gap-3">
        <div class="flex flex-wrap items-end gap-2">
          <label class="grid gap-1 text-xs font-medium text-slate-700">查找排期
            <input v-model="query" type="search" placeholder="合同号、客户单号或业务单号" class="h-9 w-60 max-w-full rounded-lg border border-input bg-white px-3 text-sm font-normal">
          </label>
          <label class="grid gap-1 text-xs font-medium text-slate-700">排序
            <select v-model="sort" class="h-9 rounded-lg border border-input bg-white px-3 text-sm font-normal">
              <option value="SOURCE">原排期顺序</option>
              <option value="SHIPPING">按客户走货期从近到远</option>
            </select>
          </label>
        </div>
        <div class="flex flex-wrap gap-2" aria-label="排期勾选快捷操作">
          <Button type="button" size="sm" variant="outline" :disabled="!rows.length" @click="setSelection(rows)">全选（最多 {{ SCHEDULE_BATCH_LIMIT }} 条）</Button>
          <Button v-if="insideRows.length < rows.length" type="button" size="sm" variant="outline" @click="setSelection(insideRows)">仅勾筛选内</Button>
          <Button type="button" size="sm" variant="outline" :disabled="!picked.size" @click="setSelection([])">清空</Button>
        </div>
      </div>

      <div class="overflow-x-auto rounded-xl border border-slate-200">
        <table aria-label="同货号可下单排期" class="w-full min-w-[48rem] table-fixed text-left text-xs text-slate-800">
          <thead class="bg-slate-100 font-semibold text-slate-700">
            <tr>
              <th scope="col" class="w-12 px-3 py-2.5">勾选</th>
              <th scope="col" class="w-[18%] px-3 py-2.5">合同号</th>
              <th scope="col" class="w-[13%] px-3 py-2.5">客户单号</th>
              <th scope="col" class="w-[14%] px-3 py-2.5">业务单号</th>
              <th scope="col" class="w-[8%] px-3 py-2.5">类型</th>
              <th scope="col" class="w-[8%] whitespace-nowrap px-3 py-2.5 text-right">产品数量</th>
              <th scope="col" class="w-[8%] whitespace-nowrap px-3 py-2.5 text-right">装箱数</th>
              <th scope="col" class="w-[12%] px-3 py-2.5">验货期</th>
              <th scope="col" class="w-[13%] whitespace-nowrap px-3 py-2.5">客户走货期</th>
            </tr>
          </thead>
          <tbody class="divide-y divide-slate-100">
            <tr v-for="row in pageRows" :key="row.id" :class="row.id === anchorId ? 'bg-teal-50' : picked.has(row.id) ? 'bg-teal-50/40' : 'bg-white'">
              <td class="px-3 py-2.5"><input type="checkbox" :aria-label="`勾选排期 ${row.contract}${row.customerPo ? ` · ${row.customerPo}` : ''}${row.businessSo ? ` · ${row.businessSo}` : ''}`"
                :checked="picked.has(row.id)" class="size-4 accent-teal-700" @change="event => toggle(row.id, event)"></td>
              <td class="break-all px-3 py-2.5">
                <span class="font-semibold">{{ row.contract }}</span>
                <div v-if="row.id === anchorId || !row.insideFilters" class="mt-1 flex flex-wrap gap-1">
                  <span v-if="row.id === anchorId" class="rounded bg-teal-100 px-1.5 py-0.5 font-bold text-teal-900">当前点入</span>
                  <span v-if="!row.insideFilters" class="rounded bg-slate-100 px-1.5 py-0.5 text-slate-600">筛选外</span>
                </div>
              </td>
              <td class="break-all px-3 py-2.5">{{ row.customerPo || '—' }}</td>
              <td class="break-all px-3 py-2.5">{{ row.businessSo || '—' }}</td>
              <td class="px-3 py-2.5"><span v-if="row.orderType" class="inline-block break-all rounded bg-slate-100 px-1.5 py-0.5 font-medium">{{ row.orderType }}</span><span v-else>—</span></td>
              <td class="break-all px-3 py-2.5 text-right tabular-nums">{{ numberFormat.format(row.quantity) }}</td>
              <td class="break-all px-3 py-2.5 text-right tabular-nums">{{ row.packing }}</td>
              <td class="break-all px-3 py-2.5 tabular-nums">{{ row.inspection || '—' }}</td>
              <td class="whitespace-nowrap px-3 py-2.5 tabular-nums">{{ row.shipping }}</td>
            </tr>
            <tr v-if="!pageRows.length"><td colspan="9" class="px-3 py-6 text-center text-slate-600">{{ query.trim() ? '没有符合查找条件的排期。' : '当前没有可下单排期。' }}</td></tr>
          </tbody>
        </table>
      </div>

      <div class="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-600">
        <p role="status">已选 {{ picked.size }} 条<span v-if="limitMessage" class="ml-2 text-amber-800">{{ limitMessage }}</span></p>
        <nav v-if="pageCount > 1" aria-label="选单排期分页" class="flex items-center gap-2">
          <Button type="button" size="sm" variant="outline" :disabled="page === 1" @click="page--">上一页</Button>
          <span>{{ page }} / {{ pageCount }} 页</span>
          <Button type="button" size="sm" variant="outline" :disabled="page >= pageCount" @click="page++">下一页</Button>
        </nav>
      </div>
      <p v-if="error" role="alert" class="text-xs text-amber-800">{{ error }}</p>
      <p v-else-if="unavailable" role="alert" class="text-xs text-amber-800">当前无法继续批下。请先恢复连接、等待读取或核对原提交结果。</p>
      <p v-else-if="selectionChanged" role="alert" class="text-xs text-amber-800">所选排期有变化，请清空或重新勾选后再继续。</p>
    </div>
    <template #footer>
      <Button type="button" :disabled="!canContinue" @click="next">下一步，去填纸箱资料（已选 {{ picked.size }} 条）</Button>
    </template>
  </CartonOrderDetailDialog>
</template>
