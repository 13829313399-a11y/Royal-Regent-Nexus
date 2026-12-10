<script setup lang="ts">
import { computed, nextTick, ref, shallowRef, watch } from 'vue'
import CartonOrderDetailDialog from '@/components/CartonOrderDetailDialog.vue'
import CartonScheduleFoldedMembers from '@/components/CartonScheduleFoldedMembers.vue'
import type { ScheduleSourcePoint } from '@/features/carton-procurement/scheduleSummary'
import { cartonProcurementApi, type CartonImportBatchResponse } from '@/api/cartonProcurement'
import { getApiErrorMessage } from '@/lib/http'

const props = defineProps<{ factoryId: string; batchId: string; sheet?: string; row?: number; folded?: ScheduleSourcePoint['folded'] }>()
const emit = defineEmits<{ close: []; source: [point: ScheduleSourcePoint] }>()
const batch = shallowRef<CartonImportBatchResponse | null>(null)
const loading = ref(true), error = ref(''), retry = ref(0)
const focusRow = ref<HTMLElement | null>(null)
const sheet = ref('')
const page = ref(0)
const pageSize = 50
const sections: Record<string, string> = { PENDING: '待下单', CANCELLED: '退单', SHIPPED: '已走货' }
const rows = computed(() => batch.value?.parse_summary.rows ?? [])
const sheets = computed(() => Array.from(new Set(rows.value.map(row => row.source_sheet || ''))))
const sheetRows = computed(() => rows.value.filter(row => (row.source_sheet || '') === sheet.value))
const shown = computed(() => sheetRows.value.slice(page.value * pageSize, (page.value + 1) * pageSize))
const target = computed(() => props.sheet === sheet.value && props.row != null
  ? sheetRows.value.findIndex(item => item.source_row === props.row) : -1)

watch([() => props.factoryId, () => props.batchId, retry], async ([factory, id], _, onCleanup) => {
  let current = true
  onCleanup(() => { current = false })
  batch.value = null; error.value = ''; loading.value = true
  try {
    const result = await cartonProcurementApi.importDetail(factory, id)
    if (!current) return
    batch.value = result
    sheet.value = props.sheet ?? sheets.value[0] ?? ''
    page.value = target.value >= 0 ? Math.floor(target.value / pageSize) : 0
    loading.value = false
    await nextTick()
    if (current) {
      focusRow.value?.focus()
      focusRow.value?.scrollIntoView?.({ block: 'nearest' })
    }
  } catch (cause) {
    if (current) error.value = getApiErrorMessage(cause)
  } finally {
    if (current) loading.value = false
  }
}, { immediate: true })
</script>

<template>
  <CartonOrderDetailDialog :title="batch?.original_filename || '历史排期批次'" close-label="关闭历史排期"
    :description="batch?.status === 'REJECTED' ? '已撤销 · 只读解析证据' : '单份历史批次 · 原表解析明细'" @close="emit('close')">
    <p v-if="loading" role="status" class="text-sm text-slate-600">正在读取历史排期…</p>
    <p v-else-if="error" role="alert" class="text-sm text-amber-900">{{ error }} <button type="button" class="underline" @click="retry++">重试</button></p>
    <template v-else>
      <div class="flex flex-wrap items-center justify-between gap-2 text-xs">
        <label class="flex items-center gap-2">原表页
          <select v-model="sheet" class="rounded border border-slate-300 px-2 py-1" @change="page = 0">
            <option v-for="name in sheets" :key="name" :value="name">{{ name || '未保留表页' }}</option>
          </select>
        </label>
        <strong v-if="props.sheet && props.row != null" class="text-teal-800">{{ props.sheet }} · 第 {{ props.row }} 行</strong>
        <CartonScheduleFoldedMembers v-if="folded && props.sheet && props.row != null" :factory-id="factoryId"
          :representative="{ batch_id: batchId, source_sheet: props.sheet, source_row: props.row }"
          :version="folded.version" :count="folded.count" @source="emit('source', $event)" />
      </div>
      <p v-if="props.sheet === sheet && props.row != null && target < 0" role="status" class="text-xs text-amber-900">这条来源坐标在保存的解析明细中找不到。</p>
      <p v-if="!shown.length" class="text-sm text-slate-500">这份批次没有可读的解析行。</p>
      <p v-if="batch?.parse_summary.sheet_warning_count" class="text-sm text-amber-900">
        未识别业务附页 {{ batch.parse_summary.sheet_warning_count }} 项
      </p>
      <p v-for="warning in batch?.parse_summary.warnings ?? []" :key="warning" class="text-xs text-slate-600">{{ warning }}</p>
      <div v-if="shown.length" class="overflow-x-auto rounded-lg border border-slate-200">
        <table class="w-full min-w-[680px] text-left text-xs">
          <thead class="bg-slate-50 text-slate-600"><tr>
            <th scope="col" class="px-3 py-2">原表行</th><th scope="col" class="px-3 py-2">合同</th><th scope="col" class="px-3 py-2">货号</th><th scope="col" class="px-3 py-2">分区 / 订单类型</th>
            <th scope="col" class="px-3 py-2">SO / 客户 PO</th><th scope="col" class="px-3 py-2">数量 / 装箱</th><th scope="col" class="px-3 py-2">走货期</th>
          </tr></thead>
          <tbody class="divide-y divide-slate-100">
            <tr v-for="(item, index) in shown" :key="page * pageSize + index"
              :ref="el => { if (page * pageSize + index === target) focusRow = el as HTMLElement | null }"
              :tabindex="page * pageSize + index === target ? -1 : undefined"
              :class="page * pageSize + index === target ? 'bg-teal-100 outline-teal-800 focus-visible:outline' : ''">
              <td class="px-3 py-2">{{ item.source_row ?? '—' }}</td><td class="px-3 py-2">{{ item.contract_no || item.reference || '—' }}</td>
              <td class="px-3 py-2">{{ item.item_no || '—' }}</td><td class="px-3 py-2">{{ sections[item.schedule_section || ''] || item.field_notes?.schedule_section || '未保留分区' }} / {{ item.order_type || item.field_notes?.order_type || '未留存类型' }}
                <p v-if="item.source_inspection_window || item.inspection_window" class="mt-1 text-slate-600">
                  验货期 {{ item.source_inspection_window || item.inspection_window }}
                </p>
                <p v-else-if="item.field_notes?.inspection_window" class="mt-1 text-slate-600">{{ item.field_notes.inspection_window }}</p>
                <p v-if="item.field_notes?.customer_due_date" class="mt-1 text-slate-600">{{ item.field_notes.customer_due_date }}</p></td>
              <td class="px-3 py-2">{{ item.source_reference || '—' }} / {{ item.customer_po || '—' }}</td>
              <td class="px-3 py-2">{{ item.quantity ?? '—' }} / {{ item.carton_rule || '—' }}</td><td class="px-3 py-2">{{ item.source_customer_due_date || item.customer_due_date || '—' }}
                <p v-if="item.note" class="mt-1 text-slate-700">原表备注 {{ item.note }}</p></td>
            </tr>
          </tbody>
        </table>
      </div>
      <nav v-if="sheetRows.length > pageSize" class="flex items-center justify-end gap-2 text-xs" aria-label="原表分页">
        <button type="button" class="carton-workspace-button" :disabled="page === 0" @click="page--">上一页</button>
        <span>{{ page + 1 }} / {{ Math.ceil(sheetRows.length / pageSize) }}</span>
        <button type="button" class="carton-workspace-button" :disabled="(page + 1) * pageSize >= sheetRows.length" @click="page++">下一页</button>
      </nav>
    </template>
  </CartonOrderDetailDialog>
</template>
