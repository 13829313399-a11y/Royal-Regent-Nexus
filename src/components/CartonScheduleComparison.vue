<script setup lang="ts">
import { computed } from 'vue'
import type { CartonOrderResponse } from '@/api/cartonProcurement'
import type { ScheduleComparison } from '@/api/cartonSpecialRequests'
import { difference, display } from '@/features/carton-procurement/scheduleDifference'
import { formatBusinessDateTime } from '@/lib/dateTime'

const props = defineProps<{ comparison: ScheduleComparison; order?: CartonOrderResponse | null }>()
type Difference = ScheduleComparison['groups'][number]['fields'][number]
const timing = {
  at_creation: '下单时已有差异',
  schedule_changed: '下单后排期有变更',
  order_changed: '下单后订单有修改',
}
function timingLabel(field: Difference) {
  return field.timing.map(key => timing[key]).join(' · ') || '差异时间待核实'
}
const fields = computed(() => props.comparison.groups.flatMap(group => group.fields))
const commonTiming = computed(() => {
  const kinds = new Set(fields.value.map(timingLabel))
  return kinds.size === 1 ? timingLabel(fields.value[0]!) : ''
})

</script>

<template>
  <div class="space-y-2.5 text-slate-700">
    <div class="flex flex-wrap items-center gap-x-3 gap-y-1">
      <h3 class="text-sm font-bold text-slate-900">排期差异<span v-if="fields.length"> · {{ fields.length }} 项</span></h3>
      <span v-if="commonTiming" class="font-semibold text-amber-800">{{ commonTiming }}</span>
      <span v-if="comparison.label !== '与排期有差异'" class="text-slate-600">{{ comparison.label }}</span>
    </div>
    <div v-for="(group, index) in comparison.groups" :key="index" class="space-y-2">
      <table v-if="group.fields.length" class="w-full table-fixed text-left tabular-nums">
        <thead class="bg-slate-50 text-slate-600">
          <tr><th scope="col">差异项目</th><th scope="col">最新排期</th><th scope="col">当前订单</th><th scope="col">差异</th></tr>
        </thead>
        <tbody>
          <tr v-for="item in group.fields" :key="item.field" class="border-b border-slate-200">
            <th scope="row">{{ item.field === 'quantity' ? '产品订单数量' : '客户要求交期' }}
              <span v-if="!commonTiming" class="block text-xs font-normal text-slate-600">{{ timingLabel(item) }}</span>
            </th>
            <td class="scheduled">{{ display(item, item.schedule) }}</td>
            <td class="ordered font-semibold text-slate-900">{{ display(item, item.order) }}</td>
            <td class="delta font-bold text-amber-900"><span class="inline-block rounded-md bg-amber-100 px-2 py-1">{{ difference(item) }}</span></td>
          </tr>
        </tbody>
      </table>
      <p v-if="group.changes.length" class="font-medium text-amber-900">排期待核对项　{{ group.changes.join('、') }}</p>
      <div class="flex flex-wrap gap-x-5 gap-y-1 text-slate-600">
        <span>排期导入　{{ formatBusinessDateTime(group.imported_at) }}<template v-if="group.sheet && group.row"> · {{ group.sheet }} 第 {{ group.row }} 行</template></span>
        <span v-if="order && index === 0">订单创建　{{ formatBusinessDateTime(order.created_at) }}<template v-if="order.created_by_name"> · {{ order.created_by_name }}</template></span>
      </div>
    </div>
  </div>
</template>

<style scoped>
th, td { padding: 0.45rem 0.5rem; overflow-wrap: anywhere; }
@media (max-width: 540px) {
  thead { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }
  table, tbody { display: block; }
  tbody tr {
    display: grid;
    grid-template-columns: 1fr auto;
    align-items: center;
    gap: 0.35rem;
    padding-block: 0.5rem;
    border-top: 1px solid #e2e8f0;
  }
  th, td { padding: 0; }
  .delta { grid-area: 1 / 2; }
  .scheduled, .ordered { grid-column: 1 / -1; display: flex; justify-content: space-between; gap: 0.5rem; }
  .scheduled::before, .ordered::before { flex: none; font-weight: 400; color: #475569; }
  .scheduled::before { content: '最新排期'; }
  .ordered::before { content: '当前订单'; }
}
</style>
