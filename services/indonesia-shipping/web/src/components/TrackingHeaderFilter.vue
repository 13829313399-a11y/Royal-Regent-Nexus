<script setup lang="ts">
import { computed, ref } from 'vue'
import { ListFilter } from '@lucide/vue'
import { PopoverRoot, PopoverTrigger, PopoverPortal, PopoverContent, PopoverClose } from 'reka-ui'
import {
  trackingRangeActive,
  type MaterialTrackingFilters,
  type TrackingRangeField,
} from '../utils/materialTrackingFilters'
import {
  clearTrackingColumn,
  type MultipleField,
  type TrackingColumn,
  type trackingOptions,
} from '../features/material-alerts/TrackingColumns'

const props = defineProps<{
  column: TrackingColumn
  filters: MaterialTrackingFilters
  options: ReturnType<typeof trackingOptions>
}>()
const emit = defineEmits<{ change: [value: MaterialTrackingFilters] }>()
const search = ref<Partial<Record<MultipleField, string>>>({})
const dates = computed(() =>
  props.column.date === 'accepted'
    ? props.filters.columns?.acceptedRange
    : [props.filters.dueFrom, props.filters.dueTo],
)
const ranges = computed(() => props.filters.columns?.ranges)
const active = computed(() => {
  const { column, filters } = props
  return !!(
    (column.text && filters.columns?.[column.text[0]]?.trim()) ||
    (column.date && dates.value?.some(Boolean)) ||
    column.choices?.some(([field]) => filters[field]?.length) ||
    column.numbers?.some(([field]) => trackingRangeActive(ranges.value?.[field]))
  )
})
function reset() {
  search.value = {}
  emit('change', clearTrackingColumn(props.filters, props.column))
}
function toggle(field: MultipleField, option: string) {
  const values = new Set(props.filters[field])
  if (values.has(option)) values.delete(option)
  else values.add(option)
  emit('change', { ...props.filters, [field]: [...values] })
}
function visible(field: MultipleField) {
  const query = search.value[field]?.trim().toLowerCase()
  return props.options[field].filter((o) => !query || o.label.toLowerCase().includes(query))
}
function inputValue(event: Event) {
  return (event.target as HTMLInputElement).value
}
function setText(value: string) {
  if (props.column.text)
    emit('change', { ...props.filters, columns: { ...props.filters.columns, [props.column.text[0]]: value } })
}
function setDate(index: 0 | 1, value: string) {
  const range: [string, string] = [dates.value?.[0] || '', dates.value?.[1] || '']
  range[index] = value
  if (props.column.date === 'accepted') {
    emit('change', {
      ...props.filters,
      columns: { ...props.filters.columns, acceptedRange: range.some(Boolean) ? range : undefined },
    })
  } else emit('change', { ...props.filters, dueFrom: range[0], dueTo: range[1] })
}
function updateRange(field: TrackingRangeField, key: 'min' | 'max', event: Event) {
  const input = event.target as HTMLInputElement
  const amount = input.valueAsNumber
  const value = Number.isFinite(amount)
    ? Math.max(0, Math.min(field === 'completion' ? 100 : Infinity, amount))
    : undefined
  if (value != null && value !== amount) input.value = String(value)
  const range = { ...ranges.value?.[field], [key]: value }
  emit('change', {
    ...props.filters,
    columns: { ...props.filters.columns, ranges: { ...ranges.value, [field]: range } },
  })
}
</script>

<template>
  <PopoverRoot>
    <PopoverTrigger
      class="column-filter"
      :class="{ 'has-filter': active }"
      :aria-label="column.title + '筛选'"
      :aria-pressed="active"
    >
      {{ column.title }} <ListFilter :size="15" />
    </PopoverTrigger>
    <PopoverPortal>
      <PopoverContent
        class="filter-options tracking-popover"
        align="start"
        :collision-padding="12"
        :side-offset="5"
        :aria-label="column.title + '筛选'"
      >
        <strong>{{ column.title }}筛选</strong>
        <input
          v-if="column.text"
          type="search"
          :aria-label="'筛选' + column.text[1]"
          :placeholder="column.text[1]"
          :value="filters.columns?.[column.text[0]]"
          @input="setText(inputValue($event))"
        />
        <fieldset v-for="[field, label] in column.choices" :key="field">
          <legend>{{ label }}</legend>
          <input
            v-if="field !== 'risks'"
            v-model="search[field]"
            type="search"
            :aria-label="'搜索' + label"
            placeholder="搜索选项"
          />
          <div class="tracking-choices">
            <label v-for="option in visible(field)" :key="option.value">
              <input
                type="checkbox"
                :checked="filters[field]?.includes(option.value)"
                @change="toggle(field, option.value)"
              />
              {{ option.label }}
            </label>
            <span v-if="!visible(field).length">无匹配选项</span>
          </div>
        </fieldset>
        <template v-if="column.date">
          <label v-for="index in [0, 1] as const" :key="index">
            {{ index ? '至' : '从' }}
            <input
              type="date"
              :aria-label="column.title + (index ? '结束日期' : '开始日期')"
              :value="dates?.[index]"
              @change="setDate(index, inputValue($event))"
            />
          </label>
          <small v-if="dates?.[0] && dates[1] && dates[0] > dates[1]" role="alert">开始日期不能晚于结束日期</small>
        </template>
        <fieldset v-for="[field, label] in column.numbers" :key="field">
          <legend>{{ label }}</legend>
          <div class="tracking-range">
            <input
              v-for="bound in ['min', 'max'] as const"
              :key="bound"
              type="number"
              min="0"
              :max="field === 'completion' ? 100 : undefined"
              step="any"
              :placeholder="bound === 'min' ? '最小值' : '最大值'"
              :aria-label="label + (bound === 'min' ? '最小值' : '最大值')"
              :value="ranges?.[field]?.[bound]"
              @input="updateRange(field, bound, $event)"
            />
          </div>
          <small v-if="(ranges?.[field]?.min ?? 0) > (ranges?.[field]?.max ?? Infinity)" role="alert"
            >最小值不能大于最大值</small
          >
        </fieldset>
        <div class="tracking-range">
          <button type="button" @click="reset">重置本列</button>
          <PopoverClose>完成</PopoverClose>
        </div>
      </PopoverContent>
    </PopoverPortal>
  </PopoverRoot>
</template>

<style scoped>
.has-filter {
  color: #1560c0;
  font-weight: 700;
}
.tracking-popover {
  min-width: 0;
  width: min(310px, calc(100vw - 24px));
  max-width: none;
  max-height: min(75vh, 540px);
  gap: 12px;
}
.tracking-popover fieldset {
  min-width: 0;
  border: 0;
  margin: 0;
  padding: 0;
}
.tracking-popover legend {
  margin-bottom: 4px;
}
.tracking-choices {
  max-height: 126px;
  overflow: auto;
  display: grid;
  gap: 5px;
  margin-top: 4px;
}
.tracking-range {
  display: flex;
  justify-content: space-between;
  gap: 6px;
}
.tracking-popover input:not([type='checkbox']) {
  min-width: 0;
  flex: 1;
  border: 1px solid var(--sea-line);
  border-radius: 5px;
  padding: 5px 8px;
}
.tracking-popover small {
  color: #ae3341;
}
</style>
