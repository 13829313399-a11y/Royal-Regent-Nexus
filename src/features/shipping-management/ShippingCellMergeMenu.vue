<script setup lang="ts">
import { computed, onDeactivated, ref, watch } from 'vue'
import { TableCellsMerge } from '@lucide/vue'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import type { BulkTruckLine, LoadingHeader, LoadingLine } from '@/api/shippingMail'
import { cellValue, rangeLabel, sharedLabels, type CabinetCell, type CellRange, type CellSelection, type SharedField } from './cabinetCellMerges'

const props = defineProps<{
  field: SharedField
  lines: (LoadingLine | BulkTruckLine)[]
  cells: CabinetCell[]
  header?: LoadingHeader
}>()
const emit = defineEmits<{ change: [selection: CellSelection | CellRange] }>()
const label = computed(() => sharedLabels[props.field])
const open = ref(false)
const checked = ref<number[]>([])
const keep = ref('')
const rows = computed(() => props.lines.map((line, index) => ({
  index, code: line.filingCode, value: cellValue(line, props.field, props.cells[index]!, props.header),
})))
const groups = computed(() => props.cells.filter((cell, i) => cell.first === i && cell.first !== cell.last))
const range = computed(() => {
  if (checked.value.length < 2) return
  const first = Math.min(...checked.value)
  const last = Math.max(...checked.value)
  if (last - first + 1 === checked.value.length) return { first, last }
})
const values = computed(() => [...new Set(checked.value.map(i => rows.value[i]?.value || '').filter(Boolean))])
const overlapping = computed(() => {
  const r = range.value
  return r && groups.value.some(g => g.first <= r.last && g.last >= r.first && (g.first < r.first || g.last > r.last))
})
const sameGroup = computed(() => groups.value.some(g => g.first === range.value?.first && g.last === range.value?.last))
const canMerge = computed(() => !!range.value && !sameGroup.value && (values.value.length < 2 || values.value.includes(keep.value)))
watch(values, () => { keep.value = '' })
watch(() => props.lines.map(line => line.id), () => { open.value = false })
onDeactivated(() => { open.value = false })

function toggle(next: boolean) {
  checked.value = []
  open.value = next
}

function merge() {
  if (!range.value || !canMerge.value) return
  emit('change', { ...range.value, value: keep.value || values.value[0] || '' })
  toggle(false)
}
</script>

<template>
  <Popover :open="open" @update:open="toggle">
    <PopoverTrigger as-child>
      <button type="button" :aria-label="`合并${label}单元格`" :title="`合并或拆分${label}单元格`"
        class="ml-1.5 inline-flex h-5 items-center gap-0.5 rounded border border-emerald-200 bg-white px-1 align-middle text-[10px] font-medium text-emerald-800 hover:bg-emerald-100 focus-visible:outline-emerald-600">
        <TableCellsMerge class="size-3" aria-hidden="true" />合并
      </button>
    </PopoverTrigger>
    <PopoverContent :aria-label="`合并${label}单元格`" align="start" :side-offset="5" :collision-padding="8"
      class="flex w-80 max-w-[calc(100vw-1.5rem)] max-h-[min(80vh,var(--reka-popover-content-available-height))] flex-col gap-2 overflow-y-auto rounded-lg border-emerald-100 bg-white p-3 text-xs text-slate-700">
      <div class="flex items-center justify-between gap-2">
        <strong class="text-sm text-emerald-950">合并{{ label }}</strong>
        <button v-if="lines.length > 1" type="button" class="rounded px-1.5 py-1 text-emerald-800 hover:bg-emerald-50"
          @click="checked = checked.length === lines.length ? [] : rows.map(row => row.index)">
          {{ checked.length === lines.length ? '清空选择' : '全选' }}
        </button>
      </div>
      <p v-if="lines.length < 2">
        至少需要两行明细才能合并。<template v-if="header">请点表格下方的「添加明细」，空白分隔行不计入。</template>
      </p>
      <template v-else>
        <p class="text-slate-500">勾选连续的明细行，合并后共用一个{{ label }}。</p>
        <div class="min-h-16 max-h-56 divide-y divide-emerald-50 overflow-y-auto rounded-md border border-emerald-100">
          <label v-for="row in rows" :key="row.index"
            class="grid cursor-pointer grid-cols-[auto_auto_minmax(0,1fr)] items-center gap-2 px-2 py-1.5 hover:bg-emerald-50 has-checked:bg-emerald-50">
            <input v-model="checked" type="checkbox" :value="row.index" :aria-label="`选择第${row.index + 1}行${label}`"
              class="size-3.5 accent-emerald-700">
            <span class="tabular-nums">第{{ row.index + 1 }}行</span>
            <span class="flex min-w-0 items-center justify-between gap-2">
              <span class="truncate font-medium text-slate-900" :title="row.value">{{ row.value || '空白' }}</span>
              <span v-if="row.code" class="max-w-1/2 truncate text-[10px] text-slate-500" :title="row.code">{{ row.code }}</span>
            </span>
          </label>
        </div>
        <p v-if="checked.length > 1 && !range" role="alert" class="text-amber-800">请选择连续的行，不同组可分别合并。</p>
        <p v-else-if="sameGroup" class="text-slate-500">所选行已合并。</p>
        <template v-else-if="range">
          <p v-if="overlapping" class="text-amber-800">原合并组将拆开，选区外的行保留原值。</p>
          <label v-if="values.length > 1" class="block text-amber-900">
            内容不同，请选择要保留的{{ label }}
            <select v-model="keep" :aria-label="`保留的${label}`" class="mt-1 h-8 w-full rounded border border-amber-300 bg-white px-1.5">
              <option disabled value="">请选择</option>
              <option v-for="value in values" :key="value" :value="value">{{ value }}</option>
            </select>
          </label>
          <p v-else class="shrink-0 truncate text-emerald-800" :title="values[0]">{{ rangeLabel(range) }}{{ values[0] ? '共用「' + values[0] + '」' : '合并后可填写' }}</p>
        </template>
        <div v-if="groups.length" class="flex max-h-16 shrink-0 flex-wrap items-center gap-1.5 overflow-y-auto">
          <button v-for="group in groups" :key="group.first" type="button" class="rounded border border-slate-200 px-2 py-1 hover:bg-slate-50"
            @click="emit('change', group); toggle(false)">拆分{{ rangeLabel(group) }}</button>
        </div>
      </template>
      <div class="sticky bottom-0 flex shrink-0 items-center justify-end gap-2 border-t border-emerald-50 bg-white pt-2">
        <button type="button" class="rounded px-2 py-1.5 hover:bg-slate-100" @click="toggle(false)">取消</button>
        <button v-if="lines.length > 1" type="button" :disabled="!canMerge" class="rounded bg-emerald-700 px-3 py-1.5 font-medium text-white hover:bg-emerald-800 disabled:opacity-40"
          @click="merge">合并所选</button>
      </div>
    </PopoverContent>
  </Popover>
</template>
