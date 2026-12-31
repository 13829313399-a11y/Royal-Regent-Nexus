<script setup lang="ts">
import { computed, ref } from 'vue'
import { Search } from '@lucide/vue'
import { displayStatusMeta, QA_FACTORY_LABEL, testTypeDefinition } from './catalog'
import type { QaEngineeringTest } from './types'

const props = defineProps<{ records: QaEngineeringTest[] }>()
const selected = defineModel<Set<string>>({ required: true })
const query = ref('')
const month = ref('')
const showSelected = ref(false)

const entries = computed(() => props.records.filter(row => !row.disabled).map(row => {
  const doc = row.epReport?.documentName || row.documentName
  const title = doc || row.sample.name
  const info = [row.id, row.reportNo, doc && row.sample.name, row.sample.sku, row.sample.customer]
    .filter(Boolean).join(' · ')
  const type = testTypeDefinition(row.type).shortName
  const factory = QA_FACTORY_LABEL[row.sample.factoryId]
  const category = [factory, row.stage, type !== row.stage && type].filter(Boolean).join(' · ')
  return {
    row, title, info, category,
    search: [title, info, category, row.requestNo, row.createdAt].join(' ').toLowerCase(),
  }
}).sort((a, b) => b.row.createdAt.localeCompare(a.row.createdAt)))

const months = computed(() => [...new Set(entries.value.map(item => item.row.createdAt.slice(0, 7)))])
const matches = computed(() => {
  const needle = query.value.trim().toLowerCase().replace(/\.xlsx$/, '')
  return entries.value.filter(({ row, search }) => showSelected.value
    ? selected.value.has(row.id)
    : row.createdAt.startsWith(month.value) && search.includes(needle))
})
const checkedCount = computed(() => matches.value.filter(item => selected.value.has(item.row.id)).length)

function toggleAll(checked: boolean) {
  const next = new Set(selected.value)
  for (const { row } of matches.value) {
    if (checked) next.add(row.id)
    else next.delete(row.id)
  }
  selected.value = next
}
</script>

<template>
  <div class="grid min-h-0 gap-3">
    <div v-if="!showSelected" class="flex gap-2">
      <label class="qae-field relative flex-1">
        <Search class="pointer-events-none absolute left-2.5 top-3 size-4 text-slate-500" aria-hidden="true" />
        <input v-model="query" class="pl-8!" type="search" aria-label="搜索测试单和报告"
          placeholder="搜文档、单号、货号、客户">
      </label>
      <label class="qae-field shrink-0">
        <select v-model="month" aria-label="筛选创建年月">
          <option value="">全部年月</option>
          <option v-for="value in months" :key="value" :value="value">{{ value }}</option>
        </select>
      </label>
    </div>
    <div class="overflow-hidden rounded-lg border border-slate-200">
      <div class="flex items-center justify-between gap-2 border-b border-slate-200 bg-slate-50 px-3 py-2 text-xs">
        <label class="flex cursor-pointer items-center gap-2">
          <input type="checkbox" :checked="!!matches.length && checkedCount === matches.length"
            :indeterminate="checkedCount > 0 && checkedCount < matches.length"
            :disabled="!matches.length" aria-label="全选当前结果"
            @change="toggleAll(($event.target as HTMLInputElement).checked)">
          全选当前结果（{{ matches.length }}）
        </label>
        <button type="button" class="font-medium text-teal-800 hover:underline"
          :aria-pressed="showSelected" @click="showSelected = !showSelected">
          {{ showSelected ? '返回列表' : '只看已选' }}
        </button>
      </div>
      <div class="max-h-[min(38dvh,340px)] overflow-y-auto" role="group" aria-label="可导出的测试单和报告">
        <label v-for="{ row, title, info, category } in matches" :key="row.id"
          class="flex cursor-pointer items-start gap-2 border-b border-slate-100 px-3 py-2.5 last:border-0 hover:bg-slate-50 has-checked:bg-teal-50">
          <input v-model="selected" class="mt-0.5" type="checkbox" :value="row.id" :aria-label="'选择 ' + row.id + ' ' + title">
          <span class="min-w-0 flex-1 break-all">
            <span class="block text-sm font-semibold leading-5 text-slate-900">{{ title }}</span>
            <span class="mt-0.5 block text-xs leading-5 text-slate-600">{{ info }}</span>
            <span class="block text-xs leading-5 text-slate-500">{{ category }} · {{ displayStatusMeta(row).label }}</span>
          </span>
          <time class="shrink-0 text-xs leading-5 tabular-nums text-slate-600">{{ row.createdAt }}</time>
        </label>
        <p v-if="!matches.length" class="px-3 py-7 text-center text-sm text-slate-500">
          {{ showSelected ? '尚未勾选测试单或报告' : entries.length ? '没有匹配的记录，请调整搜索或年月。' : '当前模块暂无可导出的测试单或报告。' }}
        </p>
      </div>
    </div>
  </div>
</template>

<style scoped>
input[type="checkbox"] { width: 16px; height: 16px; flex-shrink: 0; accent-color: #0f766e; }
</style>
