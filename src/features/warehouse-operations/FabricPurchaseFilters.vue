<script setup lang="ts">
import FabricClearFilters from './FabricClearFilters.vue'
import { computed, ref, shallowRef, useId, watch } from 'vue'
import type { DateRange } from 'reka-ui'
import DateRangeFilter from '@/components/DateRangeFilter.vue'
import { Button } from '@/components/ui/button'
import { sourceLabels, usageLabels } from './fabricSourceLabels'
import type { PurchaseFilters, PurchaseView, TrackingSummary } from '@/api/fabricProcurement'
const props = defineProps<{ busy: boolean; hasFilters: boolean; pending: boolean; summary?: TrackingSummary; headerSearch?: boolean; options?: { suppliers: string[]; units: string[]; imports?: { id: string; name: string }[] } }>()
const filters = defineModel<PurchaseFilters>({ required: true })
const view = defineModel<PurchaseView>('view', { required: true })
const search = defineModel<string>('search', { required: true })
const emit = defineEmits<{ query: []; clear: []; sourceChange: [] }>()
const calendarRange = shallowRef<DateRange>({ start: undefined, end: undefined })
const dates = computed({ get: () => calendarRange.value, set: (value: DateRange) => {
  calendarRange.value = value; filters.value.promise_from = value.start?.toString() ?? ''; filters.value.promise_to = value.end?.toString() ?? ''; emit('query')
} })
const followUpOptions = [
  { value: 'OUTSTANDING', label: '全部未齐料', count: 'outstanding' },
  { value: 'DUE_TODAY', label: '今天到期', count: 'due_today' },
  { value: 'AWAITING_DATE', label: '待供应商复期', count: 'awaiting_date' },
  { value: 'QUANTITY_REVIEW', label: '起始数量待核对', count: 'quantity_review' },
  { value: 'CHANGED', label: '订单变更未读', count: 'changed' },
  { value: 'NOT_ARRIVED', label: '尚未收料 / 数量待核对', count: 'not_arrived' },
  { value: 'PARTIAL', label: '部分到货，仍有欠料', count: 'partial' },
] as const
const fromQuickFilter = computed(() => view.value === 'ARRIVAL_REVIEW' || view.value === 'OVERDUE')
const moreFilters = ref(false)
const extraId = useId()
const extraFilterCount = computed(() => [
  props.pending && view.value !== 'OUTSTANDING' && !fromQuickFilter.value,
  filters.value.source_type,
  filters.value.usage,
  filters.value.source_category,
  filters.value.promise_from || filters.value.promise_to,
  filters.value.sort && filters.value.sort !== 'OVERDUE',
  filters.value.category,
  filters.value.unit,
  filters.value.quantity_review,
  filters.value.import_batch,
].filter(Boolean).length)
watch(() => [filters.value.promise_from, filters.value.promise_to], ([from, to]) => { if (!from && !to) calendarRange.value = { start: undefined, end: undefined } })
watch(() => filters.value.unit, unit => { if (!unit && filters.value.sort?.startsWith('QUANTITY')) filters.value.sort = 'OVERDUE' })
</script>
<template>
  <form class="fabric-purchase-filters fabric-filter-surface" @submit.prevent="emit('query')">
    <div v-if="!headerSearch" class="fabric-filter-grid mb-3">
      <label>查找采购明细<input v-model="search" type="search" maxlength="128" placeholder="采购单 / 生产单 / 款号 / 物料 / 供应商" aria-label="查找采购明细" /></label>
    </div>
    <fieldset :disabled="busy" class="fabric-filter-grid purchase-quick-filters">
      <slot name="quick" />
      <select class="purchase-supplier-filter" v-model="filters.supplier" aria-label="供应商筛选" @change="emit('query')"><option value="">全部供应商</option><option v-for="supplier in options?.suppliers" :key="supplier">{{ supplier }}</option></select>
      <Button type="button" variant="outline" :aria-expanded="moreFilters" :aria-controls="extraId" @click="moreFilters = !moreFilters">
        {{ moreFilters ? '收起筛选' : '更多筛选' }}<span v-if="extraFilterCount">（{{ extraFilterCount }}）</span>
      </Button>
      <Button type="submit" variant="outline">刷新</Button>
      <FabricClearFilters :disabled="!hasFilters" @click="emit('clear')" />
      <slot name="context" />
      <slot name="actions" />
    </fieldset>
    <fieldset v-show="moreFilters" :id="extraId" :disabled="busy" class="purchase-extra-grid" aria-label="更多采购筛选">
      <label v-if="pending">跟进范围
        <select v-model="view" aria-label="待收料跟进范围" @change="emit('query')">
          <option v-if="fromQuickFilter" :value="view" disabled>当前由快捷筛选控制</option>
          <option v-for="entry in followUpOptions" :key="entry.value" :value="entry.value">{{ entry.label }}<template v-if="summary?.[entry.count] != null">（{{ summary[entry.count] }}）</template></option>
        </select>
      </label>
      <label>物料来源
        <select v-model="filters.source_type" aria-label="物料来源" @change="emit('sourceChange')">
          <option value="">全部来源</option><option v-for="(label, value) in sourceLabels" :key="value" :value="value">{{ label }}</option>
        </select>
      </label>
      <label>用途
        <select v-model="filters.usage" aria-label="采购用途" @change="emit('sourceChange')">
          <option value="">全部用途</option><option v-for="(label, value) in usageLabels" :key="value" :value="value">{{ label }}</option>
        </select>
      </label>
      <label>采购类型<select v-model="filters.source_category" aria-label="采购类型筛选" @change="emit('query')"><option value="">全部类型</option><option value="PURCHASE">正常采购</option><option value="SUPPLEMENT">补数</option></select></label>
      <label>物料分类<select v-model="filters.category" aria-label="物料分类筛选" @change="emit('query')"><option value="">全部分类</option><option value="FABRIC">布料</option><option value="ACCESSORY">辅料</option><option value="THREAD">线</option><option value="UNCLASSIFIED">未分类</option></select></label>
      <label>单位<select v-model="filters.unit" aria-label="采购单位筛选" @change="emit('query')"><option value="">全部单位</option><option v-for="unit in options?.units" :key="unit">{{ unit }}</option></select></label>
      <div class="fabric-filter-calendar" role="group" aria-label="供应商复期范围"><span>复期范围</span><DateRangeFilter v-model="dates" label="选择供应商复期范围" /></div>
      <label>数量核对<select v-model="filters.quantity_review" aria-label="数量核对筛选" @change="emit('query')"><option value="">全部数量状态</option><option value="REVIEW">待核对</option><option value="KNOWN">已明确</option></select></label>
      <label>导入批次<select v-model="filters.import_batch" aria-label="导入批次筛选" @change="emit('query')"><option value="">全部有效导入</option><option v-for="batch in options?.imports" :key="batch.id" :value="batch.id">{{ batch.name }}</option></select></label>
      <label>排序<select v-model="filters.sort" aria-label="采购明细排序" @change="emit('query')"><option value="OVERDUE">逾期最长优先</option><option value="PROMISE">复期由早到晚</option><option value="ORDER">采购单号</option><option value="SUPPLIER">供应商名称</option><option value="UPDATED">最近更新</option><option value="QUANTITY_ASC" :disabled="!filters.unit">待收数量从少到多（同单位）</option><option value="QUANTITY_DESC" :disabled="!filters.unit">待收数量从多到少（同单位）</option></select></label>
    </fieldset>
  </form>
</template>
